"""
On-target bundle verifier: manifest sha256 and membership checks, min-agent and
uv-version gates, health polling and the profiles-only activation probes,
stdlib only.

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

# Probe outcome that is neither pass nor fail: the agent could not be asked, or
# answered without the field the probe needs. activate.sh turns this into
# ACTIVATION_UNVERIFIED rather than into a rollback-worthy failure -- "I could
# not check" and "I checked and it is wrong" are different facts, and a caller
# that conflates them either rolls back a good release or keeps a bad one.
EXIT_UNVERIFIABLE = 3


# === sha256 verification ===

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_part(part_dir, manifest_path, exact=False) -> list:
    """Recompute sha256 of every file listed in `manifest_path` under `part_dir`.
    Returns an error list ([] == valid). The manifest is never in its own file
    list, so it is self-excluded.

    With ``exact=True`` the check also runs the other way: any file present under
    `part_dir` and absent from the manifest is an error, named individually. The
    listed-only walk cannot see an extra file, so without this a profile set that
    gained a stray artefact verifies clean and the device runs something the
    manifest never described.
    """
    part_dir = Path(part_dir)
    manifest_path = Path(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors = []
    listed = set()
    folded = set()
    profiles = manifest_path.name == PROFILE_MANIFEST_NAME and "profile_bundle_id" in data
    exact = exact or profiles
    flat = {}
    for entry in data.get("files", []):
        name = entry["path"]
        if (name.casefold() in folded or "\\" in name or ":" in name
                or any(part in ("", ".", "..") for part in name.split("/"))):
            errors.append("unsafe or duplicate file: " + name)
            continue
        folded.add(name.casefold())
        listed.add(entry["path"])
        target = part_dir / entry["path"]
        if target.is_symlink() or not target.is_file() or not target.resolve().is_relative_to(part_dir.resolve()):
            errors.append("missing file: " + entry["path"])
            continue
        if profiles:
            if (len(Path(name).parts) != 2 or Path(name).parts[0] not in {"scripts", "specs"}
                    or target.name.casefold() in flat or target.stat().st_size > 32 << 20):
                errors.append("invalid profile member: " + name)
                continue
            flat[target.name.casefold()] = target
        actual = sha256_file(target)
        if actual != entry["sha256"]:
            errors.append(
                "sha256 mismatch for %s: expected %s, got %s"
                % (entry["path"], entry["sha256"], actual)
            )
    if profiles and not errors:
        digest = hashlib.sha256()
        for target in sorted(flat.values(), key=lambda item: item.name):
            for part in (target.name.encode(), target.read_bytes()):
                digest.update(len(part).to_bytes(8, "big"))
                digest.update(part)
        if digest.hexdigest() != data["profile_bundle_id"]:
            errors.append("wrong profile bundle identity")
    if exact:
        for path in sorted(part_dir.rglob("*")):
            if path.is_symlink():
                errors.append("linked member: " + str(path))
                continue
            if not path.is_file() or path == manifest_path:
                continue
            relative = path.relative_to(part_dir).as_posix()
            # The manifest is self-excluded wherever it sits inside the part.
            if relative == manifest_path.name:
                continue
            if relative not in listed:
                errors.append("unlisted file: " + relative)
    return errors


def verify_bundle(bundle_dir, profiles_only=False, exact=False) -> list:
    """Verify an extracted bundle. Both parts by default; with
    ``profiles_only`` the profiles part alone, which is what a profiles-only
    bundle carries -- it has no agent/ to verify."""
    b = Path(bundle_dir)
    errors = verify_part(
        b / "profiles", b / "profiles" / PROFILE_MANIFEST_NAME, exact=exact
    )
    if profiles_only:
        return errors
    return verify_part(
        b / "agent", b / "agent" / RELEASE_MANIFEST_NAME, exact=exact
    ) + errors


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


def installed_agent_version(release_manifest_path) -> str:
    """Agent version from an INSTALLED release manifest.

    A profiles-only bundle carries no agent part, so the version the min-agent
    gate must compare against is the one already on the device -- not one read
    out of the incoming payload, which in that mode does not exist.
    """
    path = Path(release_manifest_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError("cannot read installed release manifest %s: %s" % (path, e)) from e
    except ValueError as e:
        raise ValueError("malformed installed release manifest %s: %s" % (path, e)) from e
    version = (data.get("agent") or {}).get("version")
    if not version:
        raise ValueError("no agent.version in installed release manifest %s" % (path,))
    return version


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


# === activation probes (profiles-only mode) ===
#
# Both probes ask the LIVE agent whether the flip actually took effect. They are
# deliberately tri-state: pass, fail, or "could not establish". A profiles-only
# activation performs no restart, so a probe that cannot reach the agent says
# nothing about the flip -- and rolling back on that would be acting on absence
# of evidence.


def _http_json(url, payload=None, timeout=5, opener=None):
    """GET (payload None) or POST JSON, returning the decoded body.

    Raises on transport/HTTP/decode failure; callers classify. `opener` is
    injectable so tests never open a socket.
    """
    import urllib.request

    if opener is None:
        opener = urllib.request.urlopen
    if payload is None:
        request = url
    else:
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with opener(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_info_bundle(url, expected_id, timeout, interval=2.0, opener=None):
    """Poll /info until profile_bundle_id equals `expected_id`.

    Returns 0 on match, 1 on a mismatch that persisted to the deadline, and
    EXIT_UNVERIFIABLE when the agent never answered or answers without the
    field at all. The last case is an agent too old to report it (the field
    arrives with 1.0.8); refusing to guess is the point.
    """
    deadline = time.monotonic() + timeout
    saw_response = False
    saw_field = False
    while True:
        try:
            body = _http_json(url, timeout=5, opener=opener)
        except Exception:
            body = None
        if isinstance(body, dict):
            saw_response = True
            if "profile_bundle_id" in body:
                saw_field = True
                if body.get("profile_bundle_id") == expected_id:
                    return 0
        if time.monotonic() >= deadline:
            break
        time.sleep(interval)
    if not saw_response or not saw_field:
        return EXIT_UNVERIFIABLE
    return 1


def resolve_check(url, profile_id, timeout=10, opener=None):
    """POST /resolve for one profile; require a validated result.

    Returns 0 when the agent validated the profile, 1 when it answered that it
    did not, and EXIT_UNVERIFIABLE when it could not be asked -- an unreachable
    agent is not evidence that the profile is bad.
    """
    try:
        body = _http_json(
            url, payload={"profile_id": profile_id, "overrides": {}},
            timeout=timeout, opener=opener,
        )
    except Exception as e:
        print("resolve-check %s: unverifiable: %s" % (profile_id, e), file=sys.stderr)
        return EXIT_UNVERIFIABLE
    if not isinstance(body, dict):
        print("resolve-check %s: unverifiable: non-object body" % (profile_id,), file=sys.stderr)
        return EXIT_UNVERIFIABLE
    if body.get("validated") is True:
        return 0
    print(
        "resolve-check %s: not validated: %s"
        % (profile_id, body.get("errors") or body),
        file=sys.stderr,
    )
    return 1


# === CLI (set_defaults leaf dispatch) ===

def _cmd_verify(args) -> int:
    errors = verify_bundle(args.bundle, profiles_only=args.profiles, exact=args.profiles)
    for e in errors:
        print(e, file=sys.stderr)
    return 0 if not errors else 1


def _cmd_verify_part(args) -> int:
    errors = verify_part(args.dir, args.manifest, exact=args.exact)
    for e in errors:
        print(e, file=sys.stderr)
    return 0 if not errors else 1


def _cmd_check_version(args) -> int:
    try:
        agent_version = args.agent_version
        if agent_version is None:
            agent_version = installed_agent_version(args.installed)
        ok = check_version(args.bundle, agent_version)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0 if ok else 1


def _cmd_wait_info_bundle(args) -> int:
    return wait_info_bundle(args.url, args.bundle_id, args.timeout)


def _cmd_resolve_check(args) -> int:
    return resolve_check(args.url, args.profile_id)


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
    p_verify.add_argument("--profiles", action="store_true",
                          help="Verify the profiles part only, with exact membership "
                               "(a profiles-only bundle has no agent part).")
    p_verify.set_defaults(func=_cmd_verify)

    p_part = subs.add_parser("verify-part", help="sha256-verify one dir against a manifest file.")
    p_part.add_argument("--dir", required=True)
    p_part.add_argument("--manifest", required=True, help="Path to the manifest JSON.")
    p_part.add_argument("--exact", action="store_true",
                        help="Also fail on any file under --dir the manifest does not list.")
    p_part.set_defaults(func=_cmd_verify_part)

    p_ver = subs.add_parser("check-version", help="Gate: agent-version >= bundle min_agent_version.")
    p_ver.add_argument("--bundle", required=True)
    group = p_ver.add_mutually_exclusive_group(required=True)
    group.add_argument("--agent-version", dest="agent_version", default=None)
    group.add_argument("--installed", default=None,
                       help="Path to the INSTALLED release-manifest.json; the agent "
                            "version is read from it (profiles-only mode ships none).")
    p_ver.set_defaults(func=_cmd_check_version)

    p_info = subs.add_parser(
        "wait-info-bundle",
        help="Poll /info until profile_bundle_id matches (exit 3 = unverifiable).",
    )
    p_info.add_argument("--url", required=True)
    p_info.add_argument("--bundle-id", dest="bundle_id", required=True)
    p_info.add_argument("--timeout", type=float, required=True)
    p_info.set_defaults(func=_cmd_wait_info_bundle)

    p_resolve = subs.add_parser(
        "resolve-check",
        help="POST /resolve for one profile; require validated (exit 3 = unverifiable).",
    )
    p_resolve.add_argument("--url", required=True)
    p_resolve.add_argument("--profile-id", dest="profile_id", required=True)
    p_resolve.set_defaults(func=_cmd_resolve_check)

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
