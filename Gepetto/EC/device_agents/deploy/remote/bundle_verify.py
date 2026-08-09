"""
---
Header_Standard: "V1.4"
Title: "On-Device Bundle Verifier"
DocType: "Code"
CodeType: "Tooling"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/remote/bundle_verify.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  On-target verifier: sha256 check of a bundle (or a single part) against its
  manifest, minimal-SemVer min-agent gate, uv-version gate read from the
  bundle's own dependency policy, and health polling. Stdlib only.
DocID: "da-bundle-verify-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---

WHY stdlib-only (deliberate duality with deploy/manifests.py): this runs on the
target BEFORE any venv exists, so it cannot import pydantic/packaging. It
re-implements the minimum (sha256 + dotted-int version compare) the Windows-side
manifests.py does with those libraries. The two must agree on the hash scheme
(sha256, posix-relative paths, manifest self-excluded).
"""

import argparse
import hashlib
import json
import re
import sys
import time
import tomllib
from pathlib import Path

RELEASE_MANIFEST_NAME = "release-manifest.json"
PROFILE_MANIFEST_NAME = "profile-manifest.json"


# === sha256 verification ===

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_part(part_dir, manifest_path) -> list:
    """Recompute sha256 of every file listed in `manifest_path` under `part_dir`.
    Returns an error list ([] == valid). The manifest is never in its own file
    list, so it is self-excluded."""
    part_dir = Path(part_dir)
    data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    errors = []
    for entry in data.get("files", []):
        target = part_dir / entry["path"]
        if not target.is_file():
            errors.append("missing file: " + entry["path"])
            continue
        actual = sha256_file(target)
        if actual != entry["sha256"]:
            errors.append(
                "sha256 mismatch for %s: expected %s, got %s"
                % (entry["path"], entry["sha256"], actual)
            )
    return errors


def verify_bundle(bundle_dir) -> list:
    """Verify both parts of an extracted bundle (agent/ + profiles/)."""
    b = Path(bundle_dir)
    return (
        verify_part(b / "agent", b / "agent" / RELEASE_MANIFEST_NAME)
        + verify_part(b / "profiles", b / "profiles" / PROFILE_MANIFEST_NAME)
    )


# === minimal SemVer (dotted-int tuples; 1.10.0 > 1.9.0) ===

def parse_version(text: str) -> tuple:
    try:
        return tuple(int(p) for p in text.strip().split("."))
    except (ValueError, AttributeError):
        raise ValueError("malformed version: %r" % (text,)) from None


def version_ge(a: str, b: str) -> bool:
    ta, tb = parse_version(a), parse_version(b)
    width = max(len(ta), len(tb))
    ta = ta + (0,) * (width - len(ta))
    tb = tb + (0,) * (width - len(tb))
    return ta >= tb


def check_version(bundle_dir, agent_version: str) -> bool:
    """True iff agent_version >= the bundle's profile-manifest min_agent_version."""
    pm = json.loads(
        (Path(bundle_dir) / "profiles" / PROFILE_MANIFEST_NAME).read_text(encoding="utf-8")
    )
    return version_ge(agent_version, pm["min_agent_version"])


# === uv version gate ===
#
# The uv floor has ONE home: [tool.uv] required-version in the pyproject the
# bundle carries. Nothing here (or in activate.sh) may hold a literal version --
# a bundle is gated by its own policy, not by whatever the gate was built with.
# tomllib is stdlib from 3.11; the device python3 is 3.12.3, so this stays
# inside the stdlib-only rule that governs this module.

# Only a lower bound is interpretable as "minimum". Any other operator states a
# policy this gate cannot honour, so it is refused rather than guessed at.
_REQUIRED_VERSION_RE = re.compile(r">=\s*(\d+\.\d+\.\d+)")
_UV_VERSION_RE = re.compile(r"uv\s+(\d+\.\d+\.\d+)(?:\s|$)")


def parse_required_version(pyproject_path) -> str:
    """Minimum uv version from [tool.uv] required-version. Accepts exactly the
    form ">=MAJOR.MINOR.PATCH". Raises ValueError naming the reason for a
    missing file, a missing key, or any other operator (fail-closed)."""
    path = Path(pyproject_path)
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except OSError as e:
        raise ValueError("cannot read dependency policy at %s: %s" % (path, e)) from e
    except tomllib.TOMLDecodeError as e:
        raise ValueError("malformed TOML at %s: %s" % (path, e)) from e
    spec = data.get("tool", {}).get("uv", {}).get("required-version")
    if spec is None:
        raise ValueError("no [tool.uv] required-version in %s" % (path,))
    if not isinstance(spec, str):
        raise ValueError(
            "[tool.uv] required-version in %s is not a string: %r" % (path, spec)
        )
    match = _REQUIRED_VERSION_RE.fullmatch(spec.strip())
    if match is None:
        raise ValueError(
            'unsupported [tool.uv] required-version %r in %s: this gate accepts '
            'only ">=MAJOR.MINOR.PATCH"' % (spec, path)
        )
    return match.group(1)


def parse_uv_version(output: str) -> str:
    """Version out of a `uv --version` line ("uv 0.12.1 (hash date)")."""
    match = _UV_VERSION_RE.match((output or "").strip())
    if match is None:
        raise ValueError("unreadable uv --version output: %r" % (output,))
    return match.group(1)


def read_uv_version(uv_bin, runner=None) -> str:
    """Version reported by `<uv_bin> --version`. `runner` is injectable
    (defaults to subprocess.run) so tests never spawn a real uv. Raises
    ValueError naming the reason when uv cannot be run or read."""
    if runner is None:
        import subprocess

        def runner(argv):
            return subprocess.run(argv, capture_output=True, text=True, timeout=30)

    try:
        proc = runner([str(uv_bin), "--version"])
    except Exception as e:  # OSError, timeout, anything the runner raises
        raise ValueError("cannot execute %s --version: %s" % (uv_bin, e)) from e
    if proc.returncode != 0:
        raise ValueError(
            "%s --version failed (exit %s): %s"
            % (uv_bin, proc.returncode, (proc.stderr or "").strip())
        )
    return parse_uv_version(proc.stdout)


# === health polling ===

def wait_health(url: str, timeout: float, interval: float = 2.0, opener=None) -> bool:
    """Poll `url` until HTTP 200 or `timeout` seconds elapse. `opener` is
    injectable (defaults to urllib.request.urlopen) so tests avoid real I/O."""
    if opener is None:
        import urllib.request
        opener = urllib.request.urlopen
    deadline = time.monotonic() + timeout
    while True:
        try:
            with opener(url, timeout=5) as resp:
                code = getattr(resp, "status", None)
                if code is None:
                    code = resp.getcode()
                if code == 200:
                    return True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


# === CLI (set_defaults leaf dispatch) ===

def _cmd_verify(args) -> int:
    errors = verify_bundle(args.bundle)
    for e in errors:
        print(e, file=sys.stderr)
    return 0 if not errors else 1


def _cmd_verify_part(args) -> int:
    errors = verify_part(args.dir, args.manifest)
    for e in errors:
        print(e, file=sys.stderr)
    return 0 if not errors else 1


def _cmd_check_version(args) -> int:
    try:
        ok = check_version(args.bundle, args.agent_version)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0 if ok else 1


def _cmd_check_uv_version(args) -> int:
    # Fail-closed: an unreadable policy or an unreadable uv is exit 2, a real
    # version shortfall is exit 1. activate.sh treats both as E_VALIDATION; the
    # split matches check-version and keeps the two causes distinguishable.
    try:
        minimum = parse_required_version(args.pyproject)
        installed = read_uv_version(args.uv_bin)
    except ValueError as e:
        print("uv version gate: %s" % e, file=sys.stderr)
        return 2
    if not version_ge(installed, minimum):
        print(
            "uv version gate: %s is uv %s, below the bundle policy >=%s"
            % (args.uv_bin, installed, minimum),
            file=sys.stderr,
        )
        return 1
    return 0


def _cmd_wait_health(args) -> int:
    return 0 if wait_health(args.url, args.timeout) else 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bundle_verify", description="On-device bundle verifier.")
    subs = parser.add_subparsers(dest="command", required=True)

    p_verify = subs.add_parser("verify", help="sha256-verify an extracted bundle.")
    p_verify.add_argument("--bundle", required=True)
    p_verify.set_defaults(func=_cmd_verify)

    p_part = subs.add_parser("verify-part", help="sha256-verify one dir against a manifest file.")
    p_part.add_argument("--dir", required=True)
    p_part.add_argument("--manifest", required=True, help="Path to the manifest JSON.")
    p_part.set_defaults(func=_cmd_verify_part)

    p_ver = subs.add_parser("check-version", help="Gate: agent-version >= bundle min_agent_version.")
    p_ver.add_argument("--bundle", required=True)
    p_ver.add_argument("--agent-version", dest="agent_version", required=True)
    p_ver.set_defaults(func=_cmd_check_version)

    p_uv = subs.add_parser(
        "check-uv-version",
        help="Gate: installed uv >= the pyproject's [tool.uv] required-version.",
    )
    p_uv.add_argument("--pyproject", required=True, help="Path to the bundle's pyproject.toml.")
    p_uv.add_argument("--uv-bin", dest="uv_bin", required=True)
    p_uv.set_defaults(func=_cmd_check_uv_version)

    p_health = subs.add_parser("wait-health", help="Poll a URL until HTTP 200 or timeout.")
    p_health.add_argument("--url", required=True)
    p_health.add_argument("--timeout", type=float, required=True)
    p_health.set_defaults(func=_cmd_wait_health)

    return parser


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
