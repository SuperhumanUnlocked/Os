"""The offline inventory view: one JSON snapshot, no network (BL-207 AP-1a, D5).

``report.py --inventory`` routes here. It is the second view of the same
collection the regular report makes, built from the same observation objects —
``probes.probe``, ``constraints.resolve_all`` / ``evaluate_declared``,
``consumers.scan`` — and from nothing that reaches a network. No upstream is
asked, no report cache is opened, nothing is written anywhere except the
neutral child cwd every observed-environment child runs in
(``probes.observed_envelope``). The caller keeps the exact stdout bytes, with
their SHA-256, outside every observed root; there is no output switch and no
store.

What one snapshot holds (``InventorySnapshot`` v1):

* ``scope`` — the observed root, its origin (checkout with its commit, or a
  release with its manifest identity), the host profile and time, and the
  binding every evidence input was checked against.
* ``subjects`` — every manifest row's local observation (installation,
  declaration, consumers; ``update`` only from a captured regular report of
  the same binding, marked historical; ``update.offer`` is the winget outcome
  UPDATE_AVAILABLE, NO_UPDATE_OFFERED or UNKNOWN, null for other sources); the
  host consumers of G8 (ssh through PATH and at its fixed path, scp, wsl), each resolved by its own consumer's
  mode; and the native prerequisites
  of G9 as ``tools/Invoke-RustProvision.ps1 -Action Verify`` reports them.
* ``links`` — the manifest's manager_ref edges; the Node.js chain carries
  whether its installation's ownership was verified (OD1). Then the package
  links of every observed environment (``package_links``, D3), whose packages
  are ``nodes``: graph endpoints, not subjects.
* ``gaps`` — every missing, invalid or conflicting piece of evidence, with its
  scope. A gap makes the snapshot partial (exit 5); verified absence and a
  BLOCKED provisioner item are results, not gaps.

**Owner boundary.** An owner's answer — Verify text, a captured regular report —
is normalized once, here, to ``owner, binding, observed_at, items, failures``.
A live owner capture runs a verified executable with fixed arguments in the
child envelope under the owner's timeout; a response is capped at 8 MiB, and a
truncated, ambiguous or rebound one is rejected whole rather than read in
part. Evidence files are data: they are parsed, never executed, and a payload
is accepted only for the same binding, a matching digest and its own capture
time. Raw environments and credentials are never copied into the snapshot.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .adapters import BUNDLED_KIND, CARGO_WORLD_CLASS, OFFER_UNKNOWN, winget_offer
from .cargo_world import CargoOrigin, CargoWorldError
from .cargo_world import observe as observe_cargo_world
from .constraints import cited_path, constraint_state, evaluate_declared, resolve_all
from .consumers import scan as scan_consumers
from .declarations import enumerate_declarations
from .manifest import Manifest, load_manifest
from .package_links import (
    UNRESOLVED,
    Observations,
    collect_package_links,
    read_uv_sources,
)
from .probes import (
    CONSUMER_FIXED,
    CONSUMER_PATH,
    PROBE_PARSE_FAILED,
    PROBE_TIMEOUT_SEC,
    decode_console,
    default_roots,
    observed_envelope,
    path_candidates,
    probe,
    resolve_consumer,
    resolve_tokens,
    run_argv_bytes,
    trusted_pwsh,
)
from .runtimes import observe_governed_runtimes, read_identity
from .worlds import (
    ORIGIN_DEV_CHECKOUT,
    ORIGIN_RELEASE,
    RELEASE_MANIFEST_NAME,
    UNKNOWN,
    UV_WORLD_CLASS,
    UvWorldObserver,
    WorldState,
    classify_origin,
    installed_distributions,
    observed_package,
    read_uv_lock_summary,
    site_packages,
)

SCHEMA_VERSION = 1
EXIT_COMPLETE = 0
EXIT_PARTIAL = 5
#: The largest owner response or evidence file read at all.
OWNER_RESPONSE_CAP = 8 * 1024 * 1024
#: Verify asks rustup, rustc, six tools and vswhere; well inside five minutes.
RUST_VERIFY_TIMEOUT_SEC = 300
#: The provisioner's `#Requires -Version`, within the one supported major.
VERIFY_PWSH_FLOOR = (7, 4)

MODULE_DIR = Path(__file__).resolve().parent
_COMMIT = re.compile(r"[0-9a-f]{40}")
_HEX64 = re.compile(r"[0-9a-f]{64}")

INSTALLATION_STATUSES = ("present", "absent", "blocked", "failed", "not-observed")


class InventoryInvariantError(Exception):
    """The snapshot contradicts itself; it is not emitted (exit 3)."""


@dataclass
class Gap:
    code: str
    reason: str
    subject: str | None = None
    scope: str = "repository"

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "reason": self.reason, "subject": self.subject, "scope": self.scope}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _same_path(left: str | Path | None, right: str | Path | None) -> bool:
    if left is None or right is None:
        return False
    return os.path.normcase(os.path.abspath(str(left))) == os.path.normcase(os.path.abspath(str(right)))


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# ==========================================================================
# scope
# ==========================================================================


def observe_scope(root: Path, package: str | None, gaps: list[Gap]) -> dict[str, Any]:
    """The observed root, its origin and identity; never another root's."""
    origin = classify_origin(root, root)
    repository: dict[str, Any] = {
        "root": str(root),
        "origin": origin.kind,
        "origin_reason": origin.reason,
        "package": package,
        "revision": None,
        "release": None,
    }
    if origin.kind == ORIGIN_DEV_CHECKOUT:
        ran, out, err, rc, problem = run_argv_bytes(
            ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "--verify", "HEAD^{commit}"],
            envelope=observed_envelope(),
        )
        text = out.decode("utf-8", errors="replace").strip()
        if ran and rc == 0 and _COMMIT.fullmatch(text):
            repository["revision"] = text
        else:
            detail = problem or err.decode("utf-8", errors="replace").strip() or text
            gaps.append(Gap("revision-unresolved", f"git rev-parse HEAD in {root}: {detail}", scope="repository"))
    elif origin.kind == ORIGIN_RELEASE:
        data = json.loads((root / RELEASE_MANIFEST_NAME).read_text(encoding="utf-8"))
        repository["revision"] = data["commit"]
        repository["release"] = {
            "tag": data["tag"],
            "commit": data["commit"],
            "tree_digest": data["tree_digest"],
            "schema_version": data["schema_version"],
        }
    else:
        gaps.append(Gap("origin-unknown", origin.reason, scope="repository"))
    return {
        "repository": repository,
        "environment": origin.kind,
        "profile": {"system": platform.system(), "machine": platform.machine(), "host": platform.node()},
        "observed_at": _now(),
    }


def scope_binding(scope: dict[str, Any]) -> dict[str, Any]:
    """What an evidence input must name to be read for this scope."""
    repository = scope["repository"]
    return {"repo_root": repository["root"], "revision": repository["revision"]}


# ==========================================================================
# manifest rows: the regular report's local observations, no upstream
# ==========================================================================


def _absent(error: str | None) -> bool:
    return bool(error) and (
        error.startswith("binary not found") or error.startswith("FileNotFoundError")
    )


def _installation(row: dict[str, Any], roots: dict[str, str]) -> tuple[dict[str, Any], str | None]:
    """The row's own probe; returns the installation block and a gap reason."""
    check = row["version_check"]
    declared_bin = check.get("bin") or check.get("path")
    resolved_bin = resolve_tokens(declared_bin, roots)
    location = resolve_tokens(row.get("install_location"), roots)
    block: dict[str, Any] = {
        "status": "not-observed",
        "version": None,
        "location": location,
        "location_exists": bool(location) and "%" not in location and Path(location).exists(),
        "probe": {"strategy": check["strategy"], "declared": declared_bin, "resolved": resolved_bin},
        "error": None,
        "observed_at": _now(),
    }
    if resolved_bin and "%" in resolved_bin:
        block["error"] = f"path token not expanded on this run: {resolved_bin}"
        return block, None
    result = probe(row, roots)
    if result.executable is not None:
        block["probe"].update(executable=result.executable, trust=result.trust)
    if result.ok:
        block["status"], block["version"] = "present", result.value
        return block, None
    block["error"] = result.error
    if result.failure_kind != PROBE_PARSE_FAILED and _absent(result.error):
        block["status"] = "absent"
        return block, None
    block["status"] = "failed"
    return block, result.error


def manifest_subjects(
    manifest: Manifest, roots: dict[str, str], root: Path, package: str | None, gaps: list[Gap]
) -> list[dict[str, Any]]:
    consumer_facts = scan_consumers(manifest.rows, root, package)
    package_root = None if package is None else root / package
    out: list[dict[str, Any]] = []
    for row in manifest.rows:
        subject_id = f"row:{row['id']}"
        installation, problem = _installation(row, roots)
        if problem is not None:
            gaps.append(Gap("installation-unreadable", problem, subject_id, "host"))
        declared = resolve_all(row, root, package_root)
        verdict, reasons = evaluate_declared(installation["version"], declared)
        facts = consumer_facts[row["id"]]
        out.append(
            {
                "id": subject_id,
                "kind": "manifest-row",
                "row_id": row["id"],
                "class": row["class"],
                "acquisition_kind": row["acquisition_kind"],
                "manager_ref": row["manager_ref"],
                "applicability": "unbound" if installation["error"] and "not expanded" in installation["error"]
                else "applicable",
                "consumer": {
                    "count": facts.consumer_count,
                    "edges": facts.consumer_edges,
                    "on_boot_path": facts.on_boot_path,
                    "on_deploy_path": facts.on_deploy_path,
                    "on_pm_access_path": facts.on_pm_access_path,
                },
                "evidence": {"manifest": f"{manifest.path.name}#{row['id']}"},
                "declaration": {
                    "constraints": [
                        {"source": c.source, "field": c.field, "value": c.value, "resolved": c.resolved, "note": c.note,
                         "state": constraint_state(c)}
                        for c in declared
                    ],
                    "comparison_declared": verdict,
                    "reasons": reasons,
                },
                "lock": None,
                "installation": installation,
                "update": {
                    "status": "not-observed",
                    "reason": "offline inventory: no upstream is queried",
                    "offer": OFFER_UNKNOWN if str(row["latest_source"]).startswith("winget:") else None,
                },
                "provenance": {
                    "installation": "live probe (probes.probe)",
                    "declaration": "repository files read on this run",
                    "consumer": "repository scan on this run",
                },
            }
        )
    return out


# ==========================================================================
# links and installation ownership (OD1)
# ==========================================================================


def _stem(binary: str) -> str:
    name = Path(binary).name
    return name.rsplit(".", 1)[0] if "." in name else name


def ownership(row: dict[str, Any], roots: dict[str, str]) -> dict[str, Any]:
    """Whether the bare name a consumer starts resolves to the probed installation.

    setup.ps1 runs ``node --version`` and the reporter's own children resolve
    ``npm`` through PATH; the rows read the setup-managed installation by its
    absolute path. They describe one installation only when PATH leads to that
    same file. Anything else — another copy first on PATH, or none — leaves the
    ownership unverified; it is never resolved in favour of either side.
    """
    declared = resolve_tokens(row["version_check"].get("bin"), roots) or ""
    name = _stem(declared)
    candidates = path_candidates(name)
    first = candidates[0] if candidates else None
    verified = first is not None and _same_path(first, declared) and Path(declared).is_file()
    if verified:
        reason = f"PATH resolves {name!r} to the probed installation"
    elif first is None:
        reason = f"no PATH entry answers {name!r}; the probed installation is not what a bare {name!r} starts"
    else:
        reason = f"PATH resolves {name!r} to {first}, not the probed {declared}"
    return {"name": name, "declared": declared, "path_first": first, "path_candidates": list(candidates),
            "verified": verified, "reason": reason}


def manifest_links(
    manifest: Manifest, roots: dict[str, str], subjects: dict[str, dict[str, Any]], gaps: list[Gap]
) -> list[dict[str, Any]]:
    by_id = manifest.by_id
    # A bundled row and the row it is bundled in form one installation (OD1).
    chain = {r["id"] for r in manifest.rows if r["acquisition_kind"] == BUNDLED_KIND}
    chain |= {by_id[i]["manager_ref"] for i in list(chain) if by_id[i]["manager_ref"]}
    checks: dict[str, dict[str, Any]] = {}
    for row_id in sorted(chain):
        checks[row_id] = ownership(by_id[row_id], roots)
        subjects[f"row:{row_id}"]["ownership"] = checks[row_id]
        if not checks[row_id]["verified"]:
            gaps.append(Gap("ownership-unverified", checks[row_id]["reason"], f"row:{row_id}", "host"))
    links: list[dict[str, Any]] = []
    for row in manifest.rows:
        parent = row["manager_ref"]
        if parent is None:
            continue
        involved = [checks[i] for i in (row["id"], parent) if i in checks]
        links.append(
            {
                "from": f"row:{row['id']}",
                "to": f"row:{parent}",
                "kind": "bundled-in" if row["acquisition_kind"] == BUNDLED_KIND else "managed-by",
                "source": "dependency_manifest.yaml manager_ref",
                "installation_verified": all(c["verified"] for c in involved) if involved else None,
            }
        )
    return links


# ==========================================================================
# host consumers (G8)
# ==========================================================================


@dataclass(frozen=True)
class HostConsumer:
    subject: str
    name: str
    mode: str
    consumer: str
    call_site: str
    applicability: str
    establishes: str
    identity_args: tuple[str, ...] | None = None
    identity_regex: str | None = None
    fixed: str | None = None


#: The host tools Product code starts, each as its consumer resolves it. The
#: call site is located by content in the observed tree, so a tree without the
#: consumer states that instead of a requirement it does not have.
HOST_CONSUMERS: tuple[HostConsumer, ...] = (
    HostConsumer(
        "ssh", "ssh", CONSUMER_PATH, "os_organism/EC/device_agents/deploy/ops.py", 'argv = ["ssh"]',
        "conditional: device deploy and bootstrap (ops.py::_ssh_argv)",
        "the ssh client a bare `ssh` starts and its identity (`ssh -V`); no connection is made",
        ("-V",), r"^(OpenSSH_[^,\s]+)",
    ),
    HostConsumer(
        "ssh-fixed", "ssh.exe", CONSUMER_FIXED, "os_organism/EC/device_agents/deploy/_trial_ssh.py",
        '/ "System32/OpenSSH/ssh.exe"',
        "conditional: device Trial channel (_trial_ssh.py::_argv)",
        "the Windows OpenSSH client the Trial channel starts by its fixed system path, and its identity "
        "(`ssh -V`); PATH is not consulted and no connection is made",
        ("-V",), r"^(OpenSSH_[^,\s]+)", fixed=r"%SYSTEMROOT%\System32\OpenSSH\ssh.exe",
    ),
    HostConsumer(
        "scp", "scp", CONSUMER_PATH, "os_organism/EC/device_agents/deploy/ops.py", 'argv = ["scp"]',
        "conditional: device deploy (ops.py::_scp_argv)",
        "presence of the scp a bare `scp` starts; resolved on its own, since an ssh client does not imply it",
    ),
    HostConsumer(
        "wsl", "wsl.exe", CONSUMER_PATH, "os_organism/E3/assessment/oracle_runtime.py", '"wsl.exe", "-d"',
        "conditional: Assessment oracle runtime (oracle_runtime.py)",
        "the WSL platform's presence and host version only; no distribution, guest or usable oracle is "
        "established and none is started",
        ("--version",), r"^WSL[^:\n]*:\s*(\d+(?:\.\d+)+)",
    ),
)


def _call_sites(path: Path, needle: str) -> int:
    try:
        return path.read_text(encoding="utf-8").count(needle)
    except (OSError, UnicodeDecodeError):
        return 0


def host_consumer_subject(
    spec: HostConsumer, root: Path, package: str | None, roots: dict[str, str], gaps: list[Gap]
) -> dict[str, Any]:
    subject_id = f"host:{spec.subject}"
    source = cited_path(spec.consumer, root, None if package is None else root / package)
    sites = _call_sites(source, spec.call_site)
    entry: dict[str, Any] = {
        "id": subject_id,
        "kind": "host-consumer",
        "consumer": {"source": spec.consumer, "call_site": spec.call_site, "occurrences": sites},
        "applicability": spec.applicability if sites else "consumer-absent",
        "establishes": spec.establishes,
        "evidence": {"consumer": f"{spec.consumer} ({spec.call_site!r})"},
        "declaration": None,
        "lock": None,
        "installation": {"status": "not-observed", "resolution": None, "identity": None, "observed_at": _now()},
        "update": None,
        "provenance": {"installation": "live resolution in this inventory process", "consumer": "repository file read"},
    }
    if not sites:
        return entry
    resolution = resolve_consumer(spec.name, spec.mode, spec.fixed, roots)
    installation = entry["installation"]
    installation["resolution"] = resolution.to_dict()
    if spec.mode == CONSUMER_PATH:
        installation["resolution"]["note"] = (
            "resolved through this inventory process's PATH; the consumer resolves through its own launch PATH"
        )
    if resolution.resolved is None:
        installation["status"] = "absent"
        return entry
    installation["status"] = "present"
    if spec.identity_args is None:
        return entry
    ran, out, err, rc, problem = run_argv_bytes(
        [resolution.resolved, *spec.identity_args], timeout=PROBE_TIMEOUT_SEC, envelope=observed_envelope()
    )
    text = (decode_console(out) + decode_console(err)).strip()
    match = re.search(spec.identity_regex or "", text, flags=re.MULTILINE) if ran else None
    if not ran or rc != 0 or match is None:
        installation["status"] = "failed"
        head = text.splitlines()[:1]
        reason = problem or f"{spec.name} {' '.join(spec.identity_args)} exited {rc}; output starts {head!r}"
        installation["error"] = reason
        gaps.append(Gap("identity-unreadable", reason, subject_id, "host"))
        return entry
    installation["identity"] = match.group(1)
    return entry


# ==========================================================================
# owner: tools/Invoke-RustProvision.ps1 -Action Verify (G9)
# ==========================================================================

RUST_PROVISION_OWNER = "rust-provision"
DEPENDENCY_REPORT_OWNER = "dependency-report"
RUST_PROVISIONER = "tools/Invoke-RustProvision.ps1"
RUST_PINS = "tools/rust/tool-pins.toml"
#: The ITEM line's fields in the order the provisioner writes them
#: (``Write-Rows``). A delimiter that occurs twice makes the line ambiguous.
ITEM_FIELDS = ("ITEM", "RESULT", "PATH", "FOUND", "EXPECTED", "OWNER", "REASON")
_ITEM_RESULTS = ("PASS", "BLOCKED")
_EXIT_PASS, _EXIT_BLOCKED = 0, 2


@dataclass
class OwnerResult:
    owner: str
    binding: dict[str, Any]
    observed_at: str
    capture: str
    items: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "owner": self.owner,
            "binding": self.binding,
            "observed_at": self.observed_at,
            "capture": self.capture,
            "item_count": len(self.items),
            "failures": list(self.failures),
        }


def expected_rust_items(pins: Path) -> list[str]:
    """The ITEM names Verify writes for these pins, in its order (``Get-State``)."""
    document = tomllib.loads(pins.read_text(encoding="utf-8"))
    toolchain = document["toolchain"]
    version, target = toolchain["version"], toolchain["target"]
    items = ["rustup", f"toolchain:{version}-{target}", f"target:{target}"]
    items += [f"component:{name}" for name in toolchain["components"]]
    items += [f"tool:{crate}" for crate in document.get("tool", {})]
    items += ["msvc:cl", "msvc:link", "sdk:windows"]
    return items


def parse_item_line(line: str) -> tuple[dict[str, str | None] | None, str | None]:
    """One ITEM line by its ordered delimiters; spaces inside values survive."""
    if not line.startswith("ITEM="):
        return None, f"not an ITEM line: {line[:80]!r}"
    positions = [0]
    for name in ITEM_FIELDS[1:]:
        delimiter = f" {name}="
        count = line.count(delimiter)
        if count != 1:
            return None, f"field {name} occurs {count} times in {line[:120]!r}; the line is ambiguous"
        positions.append(line.index(delimiter))
    if positions != sorted(positions):
        return None, f"fields out of order in {line[:120]!r}"
    values: dict[str, str | None] = {}
    for index, name in enumerate(ITEM_FIELDS):
        start = positions[index] + (len(name) + 1 if index == 0 else len(name) + 2)
        end = positions[index + 1] if index + 1 < len(positions) else len(line)
        value = line[start:end]
        values[name.lower()] = None if value == "-" else value
    if values["result"] not in _ITEM_RESULTS:
        return None, f"RESULT {values['result']!r} is not one of {list(_ITEM_RESULTS)}"
    if not values["item"]:
        return None, "ITEM has no name"
    return values, None


def normalize_rust_verify(
    text: str, exit_code: int, root: Path, observed_at: str, capture: str
) -> OwnerResult:
    """Verify's text as owner facts, or the reasons it cannot be read at all.

    The whole response is rejected on any failure: a reader that kept the lines
    it understood would turn a truncated or ambiguous answer into a complete-
    looking one.
    """
    pins = root / RUST_PINS
    binding: dict[str, Any] = {"pins": str(pins), "pins_sha256": None, "homes": None}
    result = OwnerResult(RUST_PROVISION_OWNER, binding, observed_at, capture)
    failures = result.failures
    try:
        binding["pins_sha256"] = _sha256(pins.read_bytes())
        expected = expected_rust_items(pins)
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        failures.append(f"pin file unreadable: {type(exc).__name__}: {exc}")
        return result

    lines = [line.rstrip("\r") for line in text.splitlines() if line.strip()]
    if len(lines) < 2 or not lines[-2].startswith("RESULT=") or not lines[-1].startswith("EXIT_CODE="):
        failures.append("response does not end with RESULT= and EXIT_CODE=: truncated or not a Verify answer")
        return result
    terminal, code_line = lines[-2][len("RESULT="):], lines[-1][len("EXIT_CODE="):]
    pins_lines = [line for line in lines if line.startswith("PINS=")]
    homes_lines = [line for line in lines if line.startswith("HOMES=")]
    refused = [line for line in lines if line.startswith("REFUSED:")]
    item_lines = [line for line in lines if line.startswith("ITEM=")]
    known = len(pins_lines) + len(homes_lines) + len(refused) + len(item_lines) + 2
    if known != len(lines):
        failures.append(f"{len(lines) - known} unexpected line(s) in a Verify answer")
    if sum(line.startswith("RESULT=") for line in lines) != 1 or sum(
        line.startswith("EXIT_CODE=") for line in lines
    ) != 1:
        failures.append("RESULT= or EXIT_CODE= occurs more than once")

    if len(pins_lines) != 1:
        failures.append(f"{len(pins_lines)} PINS= lines, expected 1")
    else:
        match = re.fullmatch(r"PINS=(.+) SHA256=([0-9a-f]{64})", pins_lines[0])
        if match is None:
            failures.append(f"PINS= line unreadable: {pins_lines[0][:120]!r}")
        elif not _same_path(match.group(1), pins) or match.group(2) != binding["pins_sha256"]:
            failures.append(
                f"binding changed: Verify read {match.group(1)} with SHA256 {match.group(2)}, "
                f"the observed root's pins are {pins} with SHA256 {binding['pins_sha256']}"
            )
    if len(homes_lines) == 1:
        binding["homes"] = homes_lines[0][len("HOMES="):]
    elif not refused:
        failures.append(f"{len(homes_lines)} HOMES= lines, expected 1")

    for line in refused:
        failures.append(f"Verify refused: {line[len('REFUSED:'):].strip()}")

    parsed: list[dict[str, str | None]] = []
    for line in item_lines:
        values, problem = parse_item_line(line)
        if problem is not None:
            failures.append(problem)
        else:
            parsed.append(values)
    names = [str(v["item"]) for v in parsed]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    missing = [n for n in expected if n not in names]
    extra = sorted(set(names) - set(expected))
    if duplicates:
        failures.append(f"items reported more than once: {duplicates}")
    if missing and not refused:
        failures.append(f"expected items not reported: {missing}")
    if extra:
        failures.append(f"items the pins do not define: {extra}")

    try:
        stated_code = int(code_line)
    except ValueError:
        stated_code = None
    all_pass = bool(parsed) and all(v["result"] == "PASS" for v in parsed) and not refused
    consistent = (
        stated_code == exit_code
        and ((terminal == "PASS" and exit_code == _EXIT_PASS and all_pass)
             or (terminal == "BLOCKED" and exit_code == _EXIT_BLOCKED and not all_pass))
    )
    if not consistent:
        failures.append(
            f"terminal result inconsistent: RESULT={terminal} EXIT_CODE={code_line}, process exit {exit_code}, "
            f"items {'all PASS' if all_pass else 'not all PASS'}"
        )
    if not failures:
        result.items = parsed
    return result


def _pwsh_for_verify() -> tuple[dict[str, Any], str | None]:
    """The shell Verify may run in, as binding facts, and what forbids it.

    Origin first (``probes.trusted_pwsh``, the regular probe's decision), then
    the version: only an identified executable is asked for it. An untrusted
    executable and an identified one of the wrong version are different answers.
    """
    decision = trusted_pwsh()
    shell: dict[str, Any] = {
        "shell": decision.path, "shell_origin": decision.origin, "shell_version": None, "shell_reason": decision.reason,
    }
    if decision.path is None:
        return shell, decision.reason
    ran, out, err, _rc, problem = run_argv_bytes(
        [decision.path, "--version"], timeout=PROBE_TIMEOUT_SEC, envelope=observed_envelope())
    text = decode_console(out).strip()
    match = re.match(r"PowerShell ((\d+)\.(\d+)\.\d+\S*)", text)
    if match is None:
        said = problem if not ran else (text or decode_console(err).strip())[:120]
        return shell, f"PowerShell version unreadable: {decision.path} is trusted but --version answered {said!r}"
    shell["shell_version"] = match.group(1)
    major, minor = int(match.group(2)), int(match.group(3))
    if major != VERIFY_PWSH_FLOOR[0] or minor < VERIFY_PWSH_FLOOR[1]:
        return shell, (f"PowerShell version insufficient: {decision.path} is trusted but {match.group(1)}; "
                       f"Verify needs {VERIFY_PWSH_FLOOR[0]}.{VERIFY_PWSH_FLOOR[1]} or later within major "
                       f"{VERIFY_PWSH_FLOOR[0]}")
    return shell, None


def capture_rust_verify(root: Path) -> OwnerResult | None:
    """A live Verify of the observed root's provisioner, read-only by its own contract."""
    provisioner = root / RUST_PROVISIONER
    if not provisioner.is_file():
        return None
    observed_at = _now()
    shell, refusal = _pwsh_for_verify()

    def rejected(failure: str) -> OwnerResult:
        return OwnerResult(RUST_PROVISION_OWNER, shell, observed_at, "live", failures=[failure])

    if refusal is not None:
        return rejected(refusal)
    argv = [shell["shell"], "-NoProfile", "-NonInteractive", "-File", str(provisioner),
            "-RepoRoot", str(root), "-Action", "Verify"]
    ran, out, _err, rc, problem = run_argv_bytes(argv, timeout=RUST_VERIFY_TIMEOUT_SEC, envelope=observed_envelope())
    if not ran:
        return rejected(str(problem))
    if len(out) > OWNER_RESPONSE_CAP:
        return rejected(f"response of {len(out)} bytes exceeds {OWNER_RESPONSE_CAP}")
    result = normalize_rust_verify(decode_console(out), rc, root, observed_at, "live")
    result.binding.update(shell)
    return result


def rust_subjects(result: OwnerResult) -> list[dict[str, Any]]:
    out = []
    for item in result.items:
        name = str(item["item"])
        native = name.startswith(("msvc:", "sdk:"))
        out.append(
            {
                "id": f"{RUST_PROVISION_OWNER}:{name}",
                "kind": "native-prerequisite" if native else "rust-toolchain-item",
                "consumer": {"source": RUST_PROVISIONER, "for": "Rust builds of the Epoptis Observer and tools/rust/seed"},
                "applicability": "applicable",
                "evidence": {"owner": RUST_PROVISION_OWNER, "item": name},
                "declaration": {"expected": item["expected"], "pins": RUST_PINS},
                "lock": None,
                "installation": {
                    "status": "present" if item["result"] == "PASS" else "blocked",
                    "result": item["result"],
                    "path": item["path"],
                    "found": item["found"],
                    "owner": item["owner"],
                    "reason": item["reason"],
                    "observed_at": result.observed_at,
                },
                "update": None,
                "provenance": {"installation": f"{RUST_PROVISION_OWNER} Verify ({result.capture})"},
            }
        )
    return out


# ==========================================================================
# dependency environments (AP-1b): the five Product worlds
# ==========================================================================

#: The local Device Agents world is this host's copy; the deployed Device is
#: BL-133's and is never inferred from it.
_LOCAL_ONLY = {"device-agents": "this host's world only; the deployed Device is not observed here (BL-133)"}
CARGO_INSTALLATION_NOTE = (
    "a Cargo.lock records resolved crates only: the tools it builds are the cargo-tool rows and compiled "
    "artifacts are not observed, so no installation is inferred from the lock"
)


def _world_checks_gaps(subject_id: str, state: WorldState, scope: str, gaps: list[Gap]) -> None:
    for check in state.checks:
        if check.verdict == UNKNOWN:
            gaps.append(Gap("world-check-unobserved", f"{check.check}: {check.detail}", subject_id, scope))


def uv_world_facts(world_root: Path, state: WorldState, runtime: dict[str, Any] | None) -> dict[str, Any]:
    """Declaration, lock and installation of one uv world, from the shared readers.

    Used for the Product worlds here and, unchanged, for the DevInfra checkout
    capture, so both environments are attributed by one reader set.
    """
    declarations = enumerate_declarations(world_root)
    lock = read_uv_lock_summary(world_root)
    lock["currency"] = state.lock_currency.to_dict()
    packages_dir = site_packages(world_root / ".venv")
    installed = installed_distributions(packages_dir) if packages_dir is not None else None
    if state.venv_python is None:
        status = "absent"
    elif state.environment.verdict == UNKNOWN:
        status = "failed"
    else:
        status = "present"
    return {
        "declaration": {
            "source": str(world_root / "pyproject.toml"),
            "groups": sorted({d.group for d in declarations if d.group}),
            "entries": [asdict(d) for d in declarations],
        },
        "lock": lock,
        "installation": {
            "status": status,
            "venv_python": state.venv_python,
            "origin": state.environment_origin,
            "environment": state.environment.to_dict(),
            "interpreter": state.interpreter_conformity.to_dict(),
            "runtime": runtime,
            "packages": installed,
            "observed_at": _now(),
        },
    }


def uv_world_subject(
    row: dict[str, Any], world_root: Path, observer: Any, runtime: dict[str, Any] | None, gaps: list[Gap]
) -> dict[str, Any]:
    world_id = row.get("world_id") or row["id"]
    subject_id = f"world:{world_id}"
    entry: dict[str, Any] = {
        "id": subject_id,
        "kind": "uv-world",
        "row_id": row["id"],
        "environment": f"product:{world_id}",
        "applicability": _LOCAL_ONLY.get(world_id, "applicable"),
        "consumer": {"world_id": world_id, "world_root": str(world_root)},
        "evidence": {"manifest": f"dependency_manifest.yaml#{row['id']}", "world_root": str(world_root)},
        "declaration": None,
        "lock": None,
        "installation": {"status": "absent", "observed_at": _now()},
        "update": None,
        "provenance": {
            "declaration": "declarations.enumerate_declarations on this run",
            "lock": "uv.lock read on this run; currency by worlds.check_lock_currency (uv export --locked)",
            "installation": "worlds.UvWorldObserver.observe (uv tree --frozen projection, site-packages metadata) "
                            "and runtimes.observe_governed_runtimes",
        },
    }
    state = observer.observe(world_id, world_root)
    if not state.world_root_exists:
        entry["applicability"] = "absent-in-observed-root"
        entry["installation"]["reason"] = f"project root does not exist: {world_root}"
        return entry
    entry.update(uv_world_facts(world_root, state, runtime))
    lock = entry["lock"]
    if lock["error"] is not None or not lock["present"]:
        gaps.append(Gap("world-lock-unreadable", lock["error"] or f"no uv.lock under {world_root}", subject_id,
                        entry["environment"]))
    if state.venv_python is not None:
        _world_checks_gaps(subject_id, state, entry["environment"], gaps)
    return entry


def cargo_world_subject(row: dict[str, Any], world_root: Path, root: Path, gaps: list[Gap]) -> dict[str, Any]:
    subject_id = f"world:{row['id']}"
    entry: dict[str, Any] = {
        "id": subject_id,
        "kind": "cargo-world",
        "row_id": row["id"],
        "environment": f"product:{row['id']}",
        "applicability": "applicable",
        "consumer": {"world_root": str(world_root)},
        "evidence": {"manifest": f"dependency_manifest.yaml#{row['id']}", "world_root": str(world_root)},
        "declaration": None,
        "lock": None,
        "installation": {"status": "not-observed", "reason": CARGO_INSTALLATION_NOTE, "observed_at": _now()},
        "update": None,
        "provenance": {"declaration": "cargo_world.observe on this run", "lock": "cargo_world.observe on this run"},
    }
    if not world_root.is_dir():
        # An absent project is a stated result, never an empty world.
        entry["applicability"] = "absent-in-observed-root"
        entry["installation"] = {"status": "absent", "reason": f"project directory does not exist: {world_root}",
                                 "observed_at": _now()}
        return entry
    root_origin = classify_origin(root, root)
    try:
        state = observe_cargo_world(world_root, CargoOrigin(root_origin.kind,
                                                            {"reason": root_origin.reason, **root_origin.evidence}))
    except CargoWorldError as exc:
        # A malformed project is a gap naming the file; it is not absent.
        entry["installation"] = {"status": "failed", "fault": {"file": exc.file, "reason": exc.reason},
                                 "observed_at": _now()}
        gaps.append(Gap("world-unreadable", str(exc), subject_id, entry["environment"]))
        return entry
    data = state.to_dict()
    entry["declaration"] = {"source": str(world_root / "Cargo.toml"), "manifest_sha256": data["manifest_sha256"],
                            "package_name": data["package_name"], "toolchain": data["toolchain"],
                            "direct": data["direct"]}
    entry["lock"] = {"path": str(world_root / "Cargo.lock"), **data["lock"], "package_count": len(data["locked"]),
                     "packages": data["locked"]}
    return entry


def environment_subjects(
    manifest: Manifest, roots: dict[str, str], root: Path, observer: Any, identity_reader: Any, gaps: list[Gap]
) -> list[dict[str, Any]]:
    """One subject per Product world row, each attributed to its own root."""
    runtimes = {r["row_id"]: r for r in observe_governed_runtimes(manifest.rows, roots, root, identity_reader)}
    out: list[dict[str, Any]] = []
    for row in manifest.rows:
        if row["class"] not in (UV_WORLD_CLASS, CARGO_WORLD_CLASS):
            continue
        location = resolve_tokens(row.get("install_location"), roots)
        if not location or "%" in location:
            subject_id = f"world:{row.get('world_id') or row['id']}"
            out.append({"id": subject_id, "kind": row["class"], "row_id": row["id"], "environment": None,
                        "applicability": "unbound", "consumer": None, "evidence": {}, "declaration": None,
                        "lock": None, "installation": {"status": "not-observed", "observed_at": _now()},
                        "update": None, "provenance": {}})
            gaps.append(Gap("world-root-unbound", f"install_location not expanded on this run: {location}",
                            subject_id, "repository"))
            continue
        if row["class"] == UV_WORLD_CLASS:
            out.append(uv_world_subject(row, Path(location), observer, runtimes.get(row["id"]), gaps))
        else:
            out.append(cargo_world_subject(row, Path(location), root, gaps))
    return out


# ==========================================================================
# owner evidence of the other environments: DevInfra checkout and export,
# Assessment Oracle and judge (AP-1b E1, AP-1c, F207-06/07/08)
# ==========================================================================

DEVINFRA_CHECKOUT_OWNER = "devinfra-checkout"
DEVINFRA_EXPORT_OWNER = "devinfra-export"
#: E3/assessment/dependency_evidence.py OWNER and JUDGE_OWNER, restated: Epoptis imports no E³ code.
ASSESSMENT_ORACLE_OWNER = "assessment-oracle"
ASSESSMENT_JUDGE_OWNER = "assessment-judge"
#: F207-08: every asset of the bound tools/bin/manifest.toml is an activation
#: prerequisite (revisions._activate verifies them all).
EXPECTED_DEVINFRA_ASSETS = ("gitleaks", "osv-scanner", "lychee", "scc", "posix_sh")
DEVINFRA_LAYOUTS = ("os_devinfra", "gepetto_devinfra")
_VERIFIED = "VERIFIED"
_EXPORT_ACTIONS = ("resolve", "status", "resolve")
_CHECKOUT_KEYS = frozenset({"schema_version", "root", "revision", "origin", "world", "facts"})
_EXPORT_KEYS = frozenset({"schema_version", "product_root", "pythonpath", "executing_export", "layouts_found",
                          "verifier", "interpreter", "run_requested", "resolutions", "asset_manifest"})
_ORACLE_KEYS = frozenset({"schema_version", "owner", "binding", "observed_at", "applicability", "environment",
                          "guest", "sandbox", "items", "failures"})
_ORACLE_BINDING_KEYS = frozenset({"profile", "runtime", "sources", "expected"})
_JUDGE_KEYS = frozenset({"schema_version", "owner", "binding", "observed_at", "applicability", "items", "failures"})
_JUDGE_ITEM_KEYS = frozenset({"tool", "executable", "selected", "path", "source", "status", "version", "reason"})
#: The owner's statuses as installation statuses. A stated absence or an
#: unreachable daemon is a result; every other shortfall carries a gap.
_JUDGE_STATUSES = {"unselected": "not-observed", "present": "present", "missing": "absent",
                   "inaccessible": "blocked", "unverified": "failed"}
_DOCKER_STATUSES = {"present": "present", "absent": "absent", "unreachable": "blocked", "unverified": "failed",
                    "not-observed": "not-observed"}


def _resolved(value: Any) -> Path | None:
    if not isinstance(value, (str, Path)) or not str(value):
        return None
    try:
        return Path(value).resolve()
    except (OSError, ValueError):
        return None


def _same_resolved(left: Any, right: Any) -> bool:
    a, b = _resolved(left), _resolved(right)
    return a is not None and b is not None and os.path.normcase(str(a)) == os.path.normcase(str(b))


def _payload_json(evidence: Evidence, keys: frozenset[str]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = json.loads(evidence.payload)
    except ValueError as exc:
        return None, f"payload is not JSON ({exc})"
    if not isinstance(data, dict) or set(data) != keys:
        found = sorted(data) if isinstance(data, dict) else type(data).__name__
        return None, f"payload keys {found} are not exactly {sorted(keys)}"
    if data.get("schema_version") != 1:
        return None, f"payload schema_version {data.get('schema_version')!r} is not supported"
    return data, None


def normalize_devinfra_checkout(evidence: Evidence, gaps: list[Gap]) -> tuple[OwnerResult, list[dict[str, Any]]]:
    """The DevInfra checkout's own uv world, attributed to its own revision (F207-08)."""
    result = OwnerResult(DEVINFRA_CHECKOUT_OWNER, dict(evidence.binding), evidence.captured_at, "captured")
    data, problem = _payload_json(evidence, _CHECKOUT_KEYS)
    if data is None:
        result.failures.append(str(problem))
        return result, []
    if not _same_path(data["root"], evidence.binding["repo_root"]) or data["revision"] != evidence.binding["revision"]:
        result.failures.append(f"binding changed: the payload observed {data['root']} at {data['revision']}, "
                               f"the envelope binds {evidence.binding}")
    world, facts = data["world"], data["facts"]
    if not isinstance(world, dict) or not isinstance(facts, dict) or not _same_path(world.get("world_root"),
                                                                                   data["root"]):
        result.failures.append("the world observed is not the checkout's own root")
    if result.failures:
        return result, []
    subject_id = f"{DEVINFRA_CHECKOUT_OWNER}:world"
    environment = f"devinfra-checkout@{data['revision']}"
    installation = dict(facts.get("installation") or {})
    for check in ("lock_currency", "environment", "interpreter_conformity"):
        entry = world.get(check) or {}
        if installation.get("venv_python") and entry.get("verdict") == UNKNOWN:
            gaps.append(Gap("world-check-unobserved", f"{entry.get('check')}: {entry.get('detail')}", subject_id,
                            environment))
    if installation.get("status") == "failed" and not any(g.subject == subject_id for g in gaps):
        gaps.append(Gap("world-check-unobserved", "environment check failed", subject_id, environment))
    subject = {
        "id": subject_id,
        "kind": "uv-world",
        "environment": environment,
        "applicability": "development scope: the DevInfra checkout's own venv (self-tests, diagnostics); "
                         "not the bound export",
        "consumer": {"root": data["root"], "revision": data["revision"], "origin": data["origin"]},
        "evidence": {"owner": DEVINFRA_CHECKOUT_OWNER, "payload_sha256": evidence.digest},
        "declaration": facts.get("declaration"),
        "lock": facts.get("lock"),
        "installation": installation,
        "update": None,
        "provenance": {"all": f"{DEVINFRA_CHECKOUT_OWNER} capture {evidence.captured_at} (historical)"},
    }
    result.items = [{"item": "world", "link_sources": facts.get("link_sources")}]
    return result, [subject]


def _parse_resolution(entry: Any, action: str, verifier: str, product_root: str, run_requested: bool,
                      failures: list[str]) -> dict[str, Any] | None:
    if not isinstance(entry, dict) or set(entry) != {"action", "argv", "rc", "stdout", "stderr"}:
        failures.append(f"{action}: resolution record malformed")
        return None
    argv = entry["argv"]
    if entry["action"] != action or not isinstance(argv, list) or len(argv) < 6:
        failures.append(f"{action}: unexpected record {entry.get('action')!r}")
        return None
    expected_tail = [action, "--repo-root"]
    if (argv[1:3] != ["-I", "-B"] or not _same_resolved(argv[3], verifier) or argv[4:6] != expected_tail
            or not _same_resolved(argv[6] if len(argv) > 6 else None, product_root)):
        failures.append(f"{action}: not `python -I -B <verifier> {action} --repo-root <product root>`: {argv}")
        return None
    extra = argv[7:]
    wanted = ["--require-run"] if run_requested and action == "resolve" else []
    if extra != wanted:
        failures.append(f"{action}: arguments {extra} where {wanted} was required")
        return None
    if entry["rc"] != 0:
        failures.append(f"{action} exited {entry['rc']}: {str(entry['stderr']).strip()[:200]}")
        return None
    try:
        value = json.loads(entry["stdout"])
    except (TypeError, ValueError):
        failures.append(f"{action}: answer is not JSON")
        return None
    if not isinstance(value, dict):
        failures.append(f"{action}: answer is not an object")
        return None
    return value


def _asset_manifest(data: dict[str, Any], export: Path | None, failures: list[str]) -> list[dict[str, Any]]:
    manifest = data["asset_manifest"]
    if not isinstance(manifest, dict) or set(manifest) != {"path", "sha256", "text"}:
        failures.append("asset manifest record malformed")
        return []
    text = manifest["text"]
    if not isinstance(text, str) or _sha256(text.encode("utf-8")) != manifest["sha256"]:
        failures.append("asset manifest digest does not match its text")
        return []
    if export is None or not _same_resolved(manifest["path"], str(export / "tools" / "bin" / "manifest.toml")):
        failures.append(f"asset manifest {manifest['path']} is not the executing export's tools/bin/manifest.toml")
        return []
    try:
        entries = tomllib.loads(text)["binary"]
        assets = [{"name": e["name"], "version": e.get("version"), "exe": e["exe"],
                   "sha256": e["sha256"]} for e in entries]
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        failures.append(f"asset manifest unreadable: {type(exc).__name__}: {exc}")
        return []
    names = [a["name"] for a in assets]
    if len(set(names)) != len(names):
        failures.append(f"asset manifest names an asset twice: {names}")
        return []
    return assets


def normalize_devinfra_export(
    evidence: Evidence, root: Path, gaps: list[Gap]
) -> tuple[OwnerResult, list[dict[str, Any]]]:
    """The E1 route: the executing export, both resolutions and status, held against each other.

    A malformed capture is rejected whole. A well-formed one whose identities
    disagree, or whose export or asset store is not VERIFIED, keeps every
    identity it names and leaves each asset unverified: a failed group check
    confirms no member. Verified means group verification of the whole asset
    set by ``status`` (``resolve_binaries``), never a per-asset execution.
    """
    result = OwnerResult(DEVINFRA_EXPORT_OWNER, dict(evidence.binding), evidence.captured_at, "captured")
    failures = result.failures
    data, problem = _payload_json(evidence, _EXPORT_KEYS)
    if data is None:
        failures.append(str(problem))
        return result, []
    product_root = data["product_root"]
    if not _same_resolved(product_root, root):
        failures.append(f"the capture ran for {product_root}, not the observed root {root}")
    pythonpath = data["pythonpath"]
    export = _resolved(data["executing_export"])
    if (not isinstance(pythonpath, list) or len(pythonpath) < 2 or not _same_resolved(pythonpath[0], root)
            or not _same_resolved(pythonpath[1], data["executing_export"])):
        failures.append(f"PYTHONPATH {pythonpath} is not the product root followed by the executing export")
    layouts = data["layouts_found"]
    if not isinstance(layouts, list) or len(layouts) != 1 or layouts[0] not in DEVINFRA_LAYOUTS:
        failures.append(f"package layout {layouts} is not exactly one of {list(DEVINFRA_LAYOUTS)}")
    elif export is None or not _same_resolved(data["verifier"], str(export / layouts[0] / "revisions.py")):
        failures.append(f"verifier {data['verifier']} is not the export's {layouts[0]}/revisions.py")
    resolutions = data["resolutions"]
    if failures or not isinstance(resolutions, list) or len(resolutions) != len(_EXPORT_ACTIONS):
        if not failures:
            failures.append(f"expected the {list(_EXPORT_ACTIONS)} records")
        return result, []
    answers = [_parse_resolution(entry, action, data["verifier"], product_root, bool(data["run_requested"]),
                                 failures)
               for entry, action in zip(resolutions, _EXPORT_ACTIONS, strict=True)]
    assets = _asset_manifest(data, export, failures)
    if failures:
        return result, []
    first, status, second = answers
    assert first is not None and status is not None and second is not None

    divergence: list[str] = []
    if first != second:
        divergence.append("the two resolutions differ")
    for label, answer in (("first", first), ("second", second)):
        binding = answer.get("binding") or {}
        if not _same_resolved(answer.get("export"), data["executing_export"]):
            divergence.append(f"{label} resolve selected {answer.get('export')}, the executing export is "
                              f"{data['executing_export']}")
        if not _same_resolved(binding.get("source_root"), status.get("source_root")):
            divergence.append(f"{label} resolve source {binding.get('source_root')} differs from the activation's "
                              f"{status.get('source_root')}")
        if binding.get("revision") != status.get("activated_revision"):
            divergence.append(f"{label} resolve revision {binding.get('revision')} differs from the activated "
                              f"{status.get('activated_revision')}")
        if binding.get("export_identity") != status.get("export_identity"):
            divergence.append(f"{label} resolve export identity differs from the verified activation's")
        if answer.get("binaries") != {}:
            divergence.append(f"{label} resolve resolved binaries {answer.get('binaries')}; none were asked for")
    for state in ("export_state", "binary_store_state"):
        if status.get(state) != _VERIFIED:
            divergence.append(f"status {state} is {status.get(state)!r}: {status.get('reason')}")
    verified = not divergence
    identities = {"executing_export": data["executing_export"], "layout": layouts[0], "resolve": first,
                  "status": status, "second_resolve": second if second != first else "identical to resolve"}
    environment = f"devinfra-export@{status.get('activated_revision')}"
    subjects: list[dict[str, Any]] = [{
        "id": DEVINFRA_EXPORT_OWNER,
        "kind": "devinfra-export",
        "environment": environment,
        "applicability": "development scope: the verified selected export lane tooling executes",
        "consumer": {"launcher": "tools/lane-exec.ps1", "product_root": product_root},
        "evidence": {"owner": DEVINFRA_EXPORT_OWNER, "payload_sha256": evidence.digest},
        "declaration": None,
        "lock": None,
        "installation": {"status": "present" if verified else "failed", "verified": verified,
                         "identities": identities, "divergence": divergence, "observed_at": evidence.captured_at},
        "update": None,
        "provenance": {"installation": f"revisions.py resolve/status/resolve via lane-exec -Gate NoTest, "
                                       f"{evidence.captured_at} (historical)"},
    }]
    if divergence:
        gaps.append(Gap("devinfra-export-divergent", "; ".join(divergence), DEVINFRA_EXPORT_OWNER, environment))
    declared = {a["name"] for a in assets}
    for asset in assets:
        subject_id = f"devinfra-asset:{asset['name']}"
        subjects.append({
            "id": subject_id,
            "kind": "devinfra-asset",
            "environment": environment,
            "applicability": "activation prerequisite of the bound export (F207-08)",
            "consumer": {"manifest": "tools/bin/manifest.toml", "export": data["executing_export"]},
            "evidence": {"owner": DEVINFRA_EXPORT_OWNER, "manifest_sha256": data["asset_manifest"]["sha256"]},
            "declaration": {"version": asset["version"], "exe": asset["exe"], "asset_sha256": asset["sha256"]},
            "lock": None,
            "installation": {"status": "present" if verified else "not-observed",
                             "verification": "group: status verified the whole asset set (resolve_binaries)"
                             if verified else "unverified: the group check did not verify",
                             "observed_at": evidence.captured_at},
            "update": None,
            "provenance": {"installation": f"{DEVINFRA_EXPORT_OWNER} status binary_store_state"},
        })
        if not verified:
            gaps.append(Gap("asset-unverified", "the export's asset set was not verified as a group", subject_id,
                            environment))
    for name in EXPECTED_DEVINFRA_ASSETS:
        if name not in declared:
            subject_id = f"devinfra-asset:{name}"
            subjects.append({
                "id": subject_id, "kind": "devinfra-asset", "environment": environment,
                "applicability": "expected activation prerequisite (F207-08)", "consumer": None,
                "evidence": {"owner": DEVINFRA_EXPORT_OWNER}, "declaration": None, "lock": None,
                "installation": {"status": "absent", "observed_at": evidence.captured_at},
                "update": None, "provenance": {},
            })
            gaps.append(Gap("asset-undeclared", f"the bound tools/bin/manifest.toml declares no {name}", subject_id,
                            environment))
    result.items = [{"item": a["name"]} for a in assets]
    return result, subjects


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def normalize_oracle(evidence: Evidence, gaps: list[Gap]) -> tuple[OwnerResult, list[dict[str, Any]]]:
    """The Assessment Oracle's guest interpreter and distributions (F207-07)."""
    result = OwnerResult(ASSESSMENT_ORACLE_OWNER, dict(evidence.binding), evidence.captured_at, "captured")
    data, problem = _payload_json(evidence, _ORACLE_KEYS)
    if data is None:
        result.failures.append(str(problem))
        return result, []
    binding = data["binding"]
    if data["owner"] != ASSESSMENT_ORACLE_OWNER or not isinstance(binding, dict) or set(binding) != _ORACLE_BINDING_KEYS:
        result.failures.append("not an assessment-oracle answer of schema 1")
        return result, []
    if _iso(data["observed_at"]) != _iso(evidence.captured_at):
        result.failures.append(f"captured_at differs from the answer's own observed_at {data['observed_at']!r}")
        return result, []
    items, failures = data["items"], data["failures"]
    if not isinstance(items, list) or not isinstance(failures, list) or not all(isinstance(f, str) for f in failures):
        result.failures.append("items or failures malformed")
        return result, []
    names = [_canonical(str(i.get("name"))) for i in items if isinstance(i, dict)]
    if len(names) != len(items) or len(set(names)) != len(names):
        result.failures.append("a distribution is named twice or malformed: the answer is ambiguous")
        return result, []
    inapplicable = str(data["applicability"]).startswith("inapplicable")
    problem = _sandbox_problem(data["sandbox"], inapplicable)
    if problem is not None:
        result.failures.append(problem)
        return result, []
    result.binding = {**result.binding, "oracle": binding}
    runtime, expected = binding["runtime"], binding["expected"]
    environment = f"oracle:{runtime.get('distro')}:{runtime.get('python')}"
    observed = data["environment"]
    interpreter_id = "oracle:interpreter"
    python_version = observed.get("python_version") if isinstance(observed, dict) else None
    status = "not-observed" if inapplicable else ("failed" if failures else "present")
    subjects: list[dict[str, Any]] = [{
        "id": interpreter_id,
        "kind": "oracle-interpreter",
        "environment": environment,
        "applicability": data["applicability"] + f" (profile {binding['profile']})",
        "consumer": {"owner": "E3/assessment/oracle_runtime.py::resolve_oracle_runtime", "sources": binding["sources"]},
        "evidence": {"owner": ASSESSMENT_ORACLE_OWNER, "payload_sha256": evidence.digest},
        "declaration": {"expected_python_version": expected.get("python_version"), "source": expected.get("source")},
        "lock": None,
        "installation": {"status": status, "identity": observed, "guest": data["guest"],
                         "comparison_declared": None if python_version is None else
                         ("conforms" if python_version == expected.get("python_version") else "violates"),
                         "failures": failures, "observed_at": evidence.captured_at},
        "update": None,
        "provenance": {"installation": f"{ASSESSMENT_ORACLE_OWNER} capture {evidence.captured_at} (historical)"},
    }]
    for failure in failures:
        gaps.append(Gap("oracle-unobserved", failure, interpreter_id, environment))
    for item in items:
        name = _canonical(str(item["name"]))
        pinned = expected.get("inspect_ai_version") if name == "inspect-ai" else None
        subjects.append({
            "id": f"oracle:dist:{name}",
            "kind": "oracle-distribution",
            "environment": environment,
            "applicability": "applicable",
            "consumer": {"interpreter": interpreter_id},
            "evidence": {"owner": ASSESSMENT_ORACLE_OWNER, "payload_sha256": evidence.digest},
            "declaration": None if pinned is None else {"expected": pinned, "source": expected.get("source")},
            "lock": None,
            "installation": {"status": "present", "version": item.get("version"),
                             "requires_dist": item.get("requires_dist"),
                             "comparison_declared": None if pinned is None else
                             ("conforms" if item.get("version") == pinned else "violates"),
                             "observed_at": evidence.captured_at},
            "update": None,
            "provenance": {"installation": "importlib.metadata under the configured guest interpreter"},
        })
    subjects.extend(_sandbox_subjects(data, evidence, environment, inapplicable, gaps))
    result.items = [{"item": n} for n in names]
    return result, subjects


def _sandbox_problem(sandbox: Any, inapplicable: bool) -> str | None:
    """Why the answer's `sandbox` is not readable; None is a guest that was asked nothing."""
    if sandbox is None:
        return None
    if inapplicable:
        return "an inapplicable profile answered sandbox evidence"
    if not isinstance(sandbox, dict) or set(sandbox) != {"client", "server", "image"}:
        return "sandbox malformed"
    for name, keys in (("client", {"status", "version", "reason"}), ("server", {"status", "version", "reason"}),
                       ("image", {"declared", "status", "image_id", "repo_digests", "reason"})):
        part = sandbox[name]
        if not isinstance(part, dict) or set(part) != keys or part["status"] not in _DOCKER_STATUSES:
            return f"sandbox {name} malformed"
        identified = part["image_id"] and isinstance(part["repo_digests"], list) if name == "image" \
            else isinstance(part["version"], str)
        if bool(identified) != (part["status"] == "present"):
            return f"sandbox {name} is {part['status']} but {'carries' if identified else 'lacks'} an identity"
    if sandbox["image"]["status"] in ("present", "absent") and sandbox["server"]["status"] != "present":
        return "image evidence without a daemon that answered"
    return None


def _image_comparison(declared: Any, digests: list[Any]) -> str:
    """The pinned `<repo>@<digest>` against RepoDigests; the image ID never stands in for a digest."""
    if declared in digests:
        return "conforms"
    repository, _, digest = str(declared).partition("@")
    held = [str(d).partition("@") for d in digests]
    if any(d == digest for _r, _at, d in held):
        return "violates: wrong repository"
    if any(r == repository for r, _at, _d in held):
        return "violates: digest mismatch"
    return "violates: neither the repository nor the digest is held"


def _sandbox_subjects(data: dict[str, Any], evidence: Evidence, environment: str, inapplicable: bool,
                      gaps: list[Gap]) -> list[dict[str, Any]]:
    """The guest's Docker client, daemon and sandbox image (F207-07), each on its own evidence."""
    unasked = {"status": "not-observed", "version": None, "image_id": None, "repo_digests": None, "declared": None,
               "reason": "the profile runs no sandbox" if inapplicable else "the guest was asked nothing"}
    sandbox = data["sandbox"] or {"client": unasked, "server": unasked, "image": unasked}
    subjects = []
    for name, subject_id, kind in (("client", "oracle:docker-client", "oracle-docker"),
                                   ("server", "oracle:docker-daemon", "oracle-docker"),
                                   ("image", "oracle:sandbox-image", "oracle-sandbox-image")):
        part = sandbox[name]
        status = _DOCKER_STATUSES[part["status"]]
        installation = {"status": status, "owner_status": part["status"], "reason": part["reason"],
                        "observed_at": evidence.captured_at}
        declaration = None
        if name == "image":
            installation |= {"image_id": part["image_id"], "repo_digests": part["repo_digests"],
                             "comparison_declared": _image_comparison(part["declared"], part["repo_digests"])
                             if status == "present" else None}
            if part["declared"] is not None:
                declaration = {"image": part["declared"],
                               "source": "E3/assessment/instruments/sandbox/compose.yaml image"}
        else:
            installation["version"] = part["version"]
        if status in ("failed", "not-observed") and not inapplicable:
            gaps.append(Gap("sandbox-unobserved", f"{name}: {part['reason']}", subject_id, environment))
        subjects.append({
            "id": subject_id, "kind": kind, "environment": environment, "applicability": data["applicability"],
            "consumer": {"owner": "E3/assessment/oracle_runtime.py::OracleRuntime.tool_command"},
            "evidence": {"owner": ASSESSMENT_ORACLE_OWNER, "payload_sha256": evidence.digest},
            "declaration": declaration, "lock": None, "installation": installation, "update": None,
            "provenance": {"installation": f"{ASSESSMENT_ORACLE_OWNER} capture {evidence.captured_at} (historical)"},
        })
    return subjects


def normalize_judge(evidence: Evidence, gaps: list[Gap]) -> tuple[OwnerResult, list[dict[str, Any]]]:
    """The agent CLI the run's judge selection starts (F207-06); an unselected one is inapplicable."""
    result = OwnerResult(ASSESSMENT_JUDGE_OWNER, dict(evidence.binding), evidence.captured_at, "captured")
    data, problem = _payload_json(evidence, _JUDGE_KEYS)
    if data is None:
        result.failures.append(str(problem))
        return result, []
    binding, items = data["binding"], data["items"]
    if data["owner"] != ASSESSMENT_JUDGE_OWNER or not isinstance(binding, dict) or set(binding) != {"judge"}:
        result.failures.append("not an assessment-judge answer of schema 1")
    elif _iso(data["observed_at"]) != _iso(evidence.captured_at):
        result.failures.append(f"captured_at differs from the answer's own observed_at {data['observed_at']!r}")
    elif data["failures"] != [] or not isinstance(items, list) or not items or not all(
            isinstance(i, dict) and set(i) == _JUDGE_ITEM_KEYS and isinstance(i["tool"], str)
            and i["status"] in _JUDGE_STATUSES for i in items):
        result.failures.append("items or failures malformed")
    elif len({i["tool"] for i in items}) != len(items):
        result.failures.append("a judge tool is named twice: the answer is ambiguous")
    else:
        for item in items:
            selected = item["tool"] == binding["judge"]
            if item["selected"] is not selected or (item["status"] == "unselected") is selected \
                    or isinstance(item["version"], str) != (item["status"] == "present"):
                result.failures.append(f"{item['tool']}: status {item['status']} contradicts the selection "
                                       f"{binding['judge']!r} or its version {item['version']!r}")
        if str(data["applicability"]).startswith("inapplicable") is any(i["selected"] is True for i in items):
            result.failures.append("applicability contradicts the selection")
    if result.failures:
        return result, []
    result.binding = {**result.binding, "judge": binding["judge"]}
    subjects = []
    for item in items:
        subject_id = f"judge:{item['tool']}"
        status = _JUDGE_STATUSES[item["status"]]
        if status in ("failed", "blocked"):
            gaps.append(Gap("judge-cli-unverified", f"{item['status']}: {item['reason']}", subject_id, "host"))
        subjects.append({
            "id": subject_id, "kind": "judge-cli", "environment": "host",
            "applicability": f"applicable: the run's judge is agent-cli:{item['tool']}" if item["selected"]
            else f"inapplicable: the run's judge selection is {binding['judge']}",
            "consumer": {"owner": "E3/assessment/instruments/judge/agent_cli.py::select_executable",
                         "executable": item["executable"]},
            "evidence": {"owner": ASSESSMENT_JUDGE_OWNER, "payload_sha256": evidence.digest},
            "declaration": None, "lock": None,
            "installation": {"status": status, "owner_status": item["status"], "version": item["version"],
                             "path": item["path"], "source": item["source"], "reason": item["reason"],
                             "note": "resolved through the capture's PATH; the judge resolves through its own "
                                     "launch PATH" if item["source"] == "PATH" else None,
                             "observed_at": evidence.captured_at},
            "update": None,
            "provenance": {"installation": f"{ASSESSMENT_JUDGE_OWNER} capture {evidence.captured_at} (historical)"},
        })
    result.items = [{"item": i["tool"]} for i in items]
    return result, subjects


#: Where an owner's evidence is missing, its environment is unobserved, never
#: assumed: one placeholder subject per owner carries the gap.
_OWNER_PLACEHOLDERS = {
    DEVINFRA_CHECKOUT_OWNER: (f"{DEVINFRA_CHECKOUT_OWNER}:world", "uv-world"),
    DEVINFRA_EXPORT_OWNER: (DEVINFRA_EXPORT_OWNER, "devinfra-export"),
    ASSESSMENT_ORACLE_OWNER: ("oracle:interpreter", "oracle-interpreter"),
    ASSESSMENT_JUDGE_OWNER: ("judge", "judge-cli"),
}
_DEVINFRA_OWNERS = frozenset({DEVINFRA_CHECKOUT_OWNER, DEVINFRA_EXPORT_OWNER})


def _placeholder(owner: str, applicability: str) -> dict[str, Any]:
    subject_id, kind = _OWNER_PLACEHOLDERS[owner]
    return {"id": subject_id, "kind": kind, "environment": None, "applicability": applicability,
            "consumer": None, "evidence": {"owner": owner}, "declaration": None, "lock": None,
            "installation": {"status": "not-observed", "observed_at": _now()}, "update": None, "provenance": {}}


def devinfra_link(subjects: dict[str, dict[str, Any]], gaps: list[Gap]) -> list[dict[str, Any]]:
    """Checkout and export attributed separately; the link states whether they agree."""
    checkout = subjects.get(f"{DEVINFRA_CHECKOUT_OWNER}:world")
    export = subjects.get(DEVINFRA_EXPORT_OWNER)
    if not checkout or not export or not checkout.get("consumer") or not export["installation"].get("identities"):
        return []
    status = export["installation"]["identities"]["status"]
    source_agrees = _same_resolved(checkout["consumer"]["root"], status.get("source_root"))
    if not source_agrees:
        gaps.append(Gap("devinfra-source-mismatch",
                        f"the checkout {checkout['consumer']['root']} is not the export's source root "
                        f"{status.get('source_root')}", DEVINFRA_EXPORT_OWNER, "devinfra"))
    return [{"from": DEVINFRA_EXPORT_OWNER, "to": checkout["id"], "kind": "exported-from-source",
             "source": "devinfra-export status source_root",
             "source_root_agrees": source_agrees,
             "revision_agrees": checkout["consumer"]["revision"] == status.get("activated_revision"),
             "checkout_revision": checkout["consumer"]["revision"],
             "export_revision": status.get("activated_revision")}]


# ==========================================================================
# evidence inputs (--evidence FILE)
# ==========================================================================

_ENVELOPE_KEYS = frozenset({"owner", "binding", "captured_at", "payload_sha256", "payload"})
_SUPPORTED_OWNERS = {RUST_PROVISION_OWNER: {"exit_code"}, DEPENDENCY_REPORT_OWNER: set(),
                     DEVINFRA_CHECKOUT_OWNER: set(), DEVINFRA_EXPORT_OWNER: set(), ASSESSMENT_ORACLE_OWNER: set(),
                     ASSESSMENT_JUDGE_OWNER: set()}
#: Owners whose evidence describes another checkout than the observed root.
#: Their binding names that checkout and its revision, never the observed one.
_FOREIGN_BINDING_OWNERS = frozenset({DEVINFRA_CHECKOUT_OWNER})
_REPORT_VERSION = ("BL-121", "AP-4c")


@dataclass
class Evidence:
    path: str
    owner: str
    binding: dict[str, Any]
    captured_at: str
    payload: str
    digest: str
    extra: dict[str, Any]


def _iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def load_evidence(path: Path, binding: dict[str, Any]) -> tuple[Evidence | None, str | None]:
    """One evidence envelope, checked before any of its payload is read."""
    try:
        size = path.stat().st_size
        if size > OWNER_RESPONSE_CAP:
            return None, f"{path}: {size} bytes exceeds {OWNER_RESPONSE_CAP}"
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return None, f"{path}: unreadable as JSON ({type(exc).__name__}: {exc})"
    if not isinstance(document, dict):
        return None, f"{path}: not a JSON object"
    owner = document.get("owner")
    if owner not in _SUPPORTED_OWNERS:
        return None, f"{path}: owner {owner!r} is not supported (supported: {sorted(_SUPPORTED_OWNERS)})"
    allowed = _ENVELOPE_KEYS | _SUPPORTED_OWNERS[owner]
    if set(document) != allowed:
        return None, f"{path}: keys {sorted(document)} are not exactly {sorted(allowed)}"
    payload, digest = document["payload"], document["payload_sha256"]
    if not isinstance(payload, str) or not isinstance(digest, str) or not _HEX64.fullmatch(digest):
        return None, f"{path}: payload must be text and payload_sha256 64 lowercase hex"
    if _sha256(payload.encode("utf-8")) != digest:
        return None, f"{path}: payload digest does not match payload_sha256"
    if _iso(document["captured_at"]) is None:
        return None, f"{path}: captured_at {document['captured_at']!r} is not an ISO time with an offset"
    stated = document["binding"]
    if not isinstance(stated, dict) or set(stated) != set(binding):
        return None, f"{path}: binding must name exactly {sorted(binding)}"
    if owner in _FOREIGN_BINDING_OWNERS:
        if (not isinstance(stated["repo_root"], str) or not Path(stated["repo_root"]).is_absolute()
                or not isinstance(stated["revision"], str) or not _COMMIT.fullmatch(stated["revision"])):
            return None, f"{path}: binding must name an absolute checkout root and its 40-hex revision"
        if _same_path(stated["repo_root"], binding["repo_root"]):
            return None, f"{path}: {owner} evidence names the observed root itself; it attributes another checkout"
    elif not _same_path(stated["repo_root"], binding["repo_root"]) or stated["revision"] != binding["revision"]:
        return None, f"{path}: binding {stated} is not this scope's {binding}; evidence of another binding is not reused"
    extra = {key: document[key] for key in _SUPPORTED_OWNERS[owner]}
    return Evidence(str(path), owner, stated, document["captured_at"], payload, digest, extra), None


def apply_captured_report(
    evidence: Evidence, root: Path, subjects: dict[str, dict[str, Any]]
) -> str | None:
    """Historical update facts from a captured regular report of this binding."""
    try:
        report = json.loads(evidence.payload)
        run = report["run"]
        observations = report["observations"]
        observed_root = run["observed_roots"]["%OS_ORGANISM_OS_ROOT%"]["path"]
    except (ValueError, KeyError, TypeError) as exc:
        return f"{evidence.path}: not a regular report ({type(exc).__name__}: {exc})"
    if (run.get("bl"), run.get("ap")) != _REPORT_VERSION:
        return f"{evidence.path}: report version {run.get('bl')}/{run.get('ap')} is not supported"
    if _iso(run.get("generated_at")) != _iso(evidence.captured_at):
        return f"{evidence.path}: captured_at differs from the report's own generated_at {run.get('generated_at')!r}"
    if not _same_path(observed_root, root):
        return f"{evidence.path}: the report observed {observed_root}, not {root}"
    for observation in observations:
        subject = subjects.get(f"row:{observation.get('id')}")
        if subject is None:
            continue
        subject["update"] = {
            "status": "captured",
            "historical": True,
            "captured_at": evidence.captured_at,
            "source": f"{DEPENDENCY_REPORT_OWNER} {evidence.digest}",
            "latest_observed_version": observation.get("latest_observed_version"),
            "latest_release_date": observation.get("latest_release_date"),
            "comparison_upstream": observation.get("comparison_upstream"),
            "observation_status": observation.get("observation_status"),
            "upstream_note": observation.get("upstream_note"),
            "upstream_error": observation.get("upstream_error"),
            "offer": winget_offer(observation.get("upstream_note")),
        }
    return None


# ==========================================================================
# the snapshot
# ==========================================================================


def _check_invariants(snapshot: dict[str, Any]) -> None:
    ids = [s["id"] for s in snapshot["subjects"]]
    if len(ids) != len(set(ids)):
        raise InventoryInvariantError("a subject id occurs twice")
    known = set(ids)
    nodes = [n["id"] for n in snapshot["nodes"]]
    if len(nodes) != len(set(nodes)) or known & set(nodes):
        raise InventoryInvariantError("a package node id occurs twice or names a subject")
    endpoints = known | set(nodes)
    for subject in snapshot["subjects"]:
        status = subject["installation"]["status"]
        if status not in INSTALLATION_STATUSES:
            raise InventoryInvariantError(f"{subject['id']}: installation status {status!r} is undeclared")
        if status == "failed" and not any(g["subject"] == subject["id"] for g in snapshot["gaps"]):
            raise InventoryInvariantError(f"{subject['id']}: a failed observation carries no gap")
    for gap in snapshot["gaps"]:
        if gap["subject"] is not None and gap["subject"] not in known:
            raise InventoryInvariantError(f"gap names unknown subject {gap['subject']!r}")
    for link in snapshot["links"]:
        if link["to"] is None and link["from"] in endpoints and link.get("resolution") in UNRESOLVED:
            continue  # a stated reference no single recorded package answers
        if link["from"] not in endpoints or link["to"] not in endpoints:
            raise InventoryInvariantError(f"link {link['from']} -> {link['to']} names an unknown subject")


def collect_inventory(
    manifest_path: Path | None = None,
    repo_root: Path | None = None,
    tools_root: Path | None = None,
    instance_root: Path | None = None,
    evidence_files: tuple[Path, ...] = (),
    world_observer: Any = None,
    identity_reader: Any = None,
) -> tuple[dict[str, Any], int]:
    """Build the snapshot and its exit code (0 complete, 5 partial).

    ``world_observer`` and ``identity_reader`` default to the regular report's
    (``UvWorldObserver``, ``runtimes.read_identity``); they are injectable so
    the offline suite spawns neither uv nor an interpreter.

    Raises ``ManifestError`` (exit 2) and :class:`InventoryInvariantError`
    (exit 3); both mean no snapshot is emitted.
    """
    root = Path(repo_root) if repo_root else MODULE_DIR.parent.parent.parent
    manifest = load_manifest(Path(manifest_path) if manifest_path else MODULE_DIR / "dependency_manifest.yaml")
    package = observed_package(root)
    roots = default_roots(root, tools_root=tools_root, instance_root=instance_root, package=package)
    gaps: list[Gap] = []

    scope = observe_scope(root, package, gaps)
    binding = scope_binding(scope)
    scope["binding"] = binding

    subjects = manifest_subjects(manifest, roots, root, package, gaps)
    by_id = {s["id"]: s for s in subjects}
    links = manifest_links(manifest, roots, by_id, gaps)
    subjects.extend(host_consumer_subject(spec, root, package, roots, gaps) for spec in HOST_CONSUMERS)
    subjects.extend(environment_subjects(
        manifest, roots, root, world_observer if world_observer is not None else UvWorldObserver(origin_root=root),
        identity_reader if identity_reader is not None else read_identity, gaps,
    ))

    sealed = scope["environment"] == ORIGIN_RELEASE
    evidence_entries: list[dict[str, Any]] = []
    captured_rust: OwnerResult | None = None
    owner_results: dict[str, OwnerResult] = {}
    owner_subjects: list[dict[str, Any]] = []
    for path in evidence_files:
        evidence, problem = load_evidence(Path(path), binding)
        if evidence is None:
            gaps.append(Gap("evidence-rejected", str(problem), scope="evidence"))
            evidence_entries.append({"path": str(path), "accepted": False, "reason": problem})
            continue
        if evidence.owner in _OWNER_PLACEHOLDERS:
            entry = {"path": evidence.path, "owner": evidence.owner, "binding": evidence.binding,
                     "captured_at": evidence.captured_at, "payload_sha256": evidence.digest}
            if sealed and evidence.owner in _DEVINFRA_OWNERS:
                # A sealed release runs no lane tooling: DevInfra evidence does not apply to it.
                evidence_entries.append({**entry, "accepted": False, "applicability": "inapplicable",
                                         "reason": "DevInfra evidence is inapplicable to a sealed-release inventory"})
                continue
            if evidence.owner in owner_results:
                problem = f"{evidence.path}: a second {evidence.owner} envelope; one capture per owner is read"
                gaps.append(Gap("evidence-rejected", problem, scope="evidence"))
                evidence_entries.append({**entry, "accepted": False, "reason": problem})
                continue
            if evidence.owner == DEVINFRA_CHECKOUT_OWNER:
                owner_result, produced = normalize_devinfra_checkout(evidence, gaps)
            elif evidence.owner == DEVINFRA_EXPORT_OWNER:
                owner_result, produced = normalize_devinfra_export(evidence, root, gaps)
            elif evidence.owner == ASSESSMENT_ORACLE_OWNER:
                owner_result, produced = normalize_oracle(evidence, gaps)
            else:
                owner_result, produced = normalize_judge(evidence, gaps)
            owner_results[evidence.owner] = owner_result
            for failure in owner_result.failures:
                gaps.append(Gap("owner-response-rejected", f"{evidence.owner}: {failure}", scope="evidence"))
            owner_subjects.extend(produced)
            evidence_entries.append({**entry, "accepted": not owner_result.failures,
                                     "reason": "; ".join(owner_result.failures) or None})
            continue
        if evidence.owner == RUST_PROVISION_OWNER:
            exit_code = evidence.extra.get("exit_code")
            if not isinstance(exit_code, int) or isinstance(exit_code, bool):
                problem = f"{evidence.path}: exit_code must be an integer"
            else:
                captured_rust = normalize_rust_verify(evidence.payload, exit_code, root, evidence.captured_at,
                                                      "captured")
        else:
            problem = apply_captured_report(evidence, root, by_id)
        if problem is not None:
            gaps.append(Gap("evidence-rejected", problem, scope="evidence"))
        evidence_entries.append({
            "path": evidence.path, "owner": evidence.owner, "binding": evidence.binding,
            "captured_at": evidence.captured_at, "payload_sha256": evidence.digest,
            "accepted": problem is None, "reason": problem,
        })

    owners: list[dict[str, Any]] = []
    rust = captured_rust
    if rust is None:
        rust = capture_rust_verify(root)
    if rust is not None:
        owners.append(rust.to_dict())
        for failure in rust.failures:
            gaps.append(Gap("owner-response-rejected", f"{RUST_PROVISION_OWNER}: {failure}", scope="host"))
        subjects.extend(rust_subjects(rust))

    for owner in _OWNER_PLACEHOLDERS:
        result = owner_results.get(owner)
        if result is not None:
            owners.append(result.to_dict())
            if not result.failures:
                continue
        if sealed and owner in _DEVINFRA_OWNERS:
            owner_subjects.append(_placeholder(owner, "inapplicable: a sealed release runs no lane tooling"))
            continue
        subject = _placeholder(owner, "applicable; unobserved")
        owner_subjects.append(subject)
        if result is None:
            gaps.append(Gap("owner-evidence-absent",
                            f"no {owner} evidence was supplied; its environment is not observed by this view",
                            subject["id"], "evidence"))
        else:
            gaps.append(Gap("owner-evidence-rejected", f"the {owner} capture was rejected", subject["id"],
                            "evidence"))
    subjects.extend(owner_subjects)
    links.extend(devinfra_link({s["id"]: s for s in owner_subjects}, gaps))
    checkout = owner_results.get(DEVINFRA_CHECKOUT_OWNER)
    packages = collect_package_links(
        scope,
        Observations(manifest.rows, roots, {s["id"]: s for s in subjects},
                     checkout.items[0]["link_sources"] if checkout is not None and checkout.items else None),
        observed_envelope().cwd.parent,
    )
    links.extend(packages["links"])
    gaps.extend(Gap(**gap) for gap in packages["gaps"])

    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "scope": scope,
        "subjects": subjects,
        "links": links,
        "nodes": packages["nodes"],
        "owners": owners,
        "evidence": evidence_entries,
        "gaps": [g.to_dict() for g in gaps],
        "completeness": {
            "status": "partial" if gaps else "complete",
            "gap_count": len(gaps),
            "note": (
                "complete means every check this offline view takes was taken; it never implies AP-1f coverage, "
                "and no upstream was queried"
            ),
        },
    }
    _check_invariants(snapshot)
    return snapshot, EXIT_PARTIAL if gaps else EXIT_COMPLETE


# ==========================================================================
# owner captures (AP-1b/c): the evidence the inventory itself never takes
# ==========================================================================
#
#   python -m os_organism.Epoptis.dependency_reporting.inventory capture <owner> ... --out FILE
#
# Each writes one evidence envelope to FILE, outside every observed root, and
# nothing else. The inventory reads such envelopes as data (--evidence); it
# never starts lane tooling, never reads another lane's checkout and never
# calls WSL.

CAPTURE_TIMEOUT_SEC = 300
#: The export's revisions.py verifies the whole export and its asset store.
EXPORT_VERIFIER_TIMEOUT_SEC = 240


class CaptureError(Exception):
    """A capture refused before producing evidence (exit 2)."""


def _git_revision(root: Path) -> str | None:
    ran, out, _err, rc, _problem = run_argv_bytes(
        ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "--verify", "HEAD^{commit}"],
        envelope=observed_envelope(),
    )
    text = out.decode("utf-8", errors="replace").strip()
    return text if ran and rc == 0 and _COMMIT.fullmatch(text) else None


def _checkout(root: Path) -> str:
    origin = classify_origin(root, root)
    if origin.kind != ORIGIN_DEV_CHECKOUT:
        raise CaptureError(f"{root} is not a development checkout ({origin.kind}: {origin.reason})")
    revision = _git_revision(root)
    if revision is None:
        raise CaptureError(f"git rev-parse HEAD failed in {root}")
    return revision


def capture_devinfra_checkout(root: Path, observer: Any = None, identity_reader: Any = read_identity
                              ) -> tuple[dict[str, Any], str]:
    """The DevInfra checkout's own uv world, read only by the shared uv readers.

    ``uv tree --frozen`` and ``uv export --locked``, offline, no downloads, no
    environment creation or sync (``worlds.assert_noninterfering``); the
    interpreter is asked who it is in the bytecode-free child envelope.
    """
    root = root.resolve()
    revision = _checkout(root)
    state = (observer or UvWorldObserver(origin_root=root)).observe("devinfra", root)
    runtime: dict[str, Any] | None = None
    if state.venv_python is not None:
        identity, status, error = identity_reader(Path(state.venv_python))
        runtime = {"interpreter_path": state.venv_python, "identity": identity, "observation_status": status,
                   "observation_error": error}
    facts = uv_world_facts(root, state, runtime)
    facts["link_sources"] = read_uv_sources(root, state.venv_python, state.environment_origin)
    payload = {"schema_version": 1, "root": str(root), "revision": revision,
               "origin": classify_origin(root, root).to_dict(), "world": state.to_dict(), "facts": facts}
    return {"repo_root": str(root), "revision": revision}, json.dumps(payload, sort_keys=True)


def capture_devinfra_export(root: Path, import_path: list[str] | None = None) -> tuple[dict[str, Any], str]:
    """The E1 route, from inside ``tools/lane-exec.ps1 -Gate NoTest``.

    The launcher's PYTHONPATH is the product root followed by the verified
    export; it is read as this interpreter's effective import path
    (``sys.path`` after its leading script entry), never from the process
    environment, which this module does not read (``config/env_registry.py``:
    the package's one wholesale environment read is ``probes.ChildEnvelope``).
    That export's own ``revisions.py`` is run by absolute path under
    this (canonical) interpreter with ``-I -B``: ``resolve``, ``status``,
    ``resolve``, each captured apart from the launcher's output. Nothing is
    updated, acquired or activated.
    """
    import subprocess
    import sys

    root = root.resolve()
    revision = _checkout(root)
    # sys.path[0] is the script entry (-m: the cwd); PYTHONPATH's entries follow it in order.
    pythonpath = list(sys.path[1:3] if import_path is None else import_path)
    if not pythonpath or not _same_resolved(pythonpath[0], root):
        raise CaptureError(f"import path {pythonpath} does not start with {root}: run under tools/lane-exec.ps1")
    if len(pythonpath) < 2:
        raise CaptureError("the import path names no export after the product root")
    export = Path(pythonpath[1]).resolve()
    layouts = [name for name in DEVINFRA_LAYOUTS if (export / name / "__init__.py").is_file()]
    verifier = export / layouts[0] / "revisions.py" if len(layouts) == 1 else None
    ran, out, _err, rc, _problem = run_argv_bytes(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        envelope=observed_envelope(),
    )
    if not ran or rc != 0:
        raise CaptureError(f"git common directory of {root} unreadable")
    run_requested = (Path(out.decode("utf-8").strip()) / "gepetto-run-state.json").exists()
    child_env = {k: v for k, v in observed_envelope().environment().items() if not k.startswith("GIT_")}
    resolutions: list[dict[str, Any]] = []
    if verifier is not None:
        for action in _EXPORT_ACTIONS:
            argv = [sys.executable, "-I", "-B", str(verifier), action, "--repo-root", str(root)]
            if run_requested and action == "resolve":
                argv.append("--require-run")
            try:
                child = subprocess.run(argv, capture_output=True, timeout=EXPORT_VERIFIER_TIMEOUT_SEC, env=child_env,
                                       check=False)
            except (OSError, subprocess.SubprocessError) as exc:
                raise CaptureError(f"{action}: {type(exc).__name__}: {exc}") from exc
            if len(child.stdout) > OWNER_RESPONSE_CAP:
                raise CaptureError(f"{action}: answer exceeds {OWNER_RESPONSE_CAP} bytes")
            resolutions.append({"action": action, "argv": argv, "rc": child.returncode,
                                "stdout": child.stdout.decode("utf-8", errors="replace"),
                                "stderr": child.stderr.decode("utf-8", errors="replace")[-2000:]})
    manifest_path = export / "tools" / "bin" / "manifest.toml"
    try:
        text = manifest_path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CaptureError(f"asset manifest unreadable: {exc}") from exc
    payload = {"schema_version": 1, "product_root": str(root), "pythonpath": pythonpath,
               "executing_export": str(export), "layouts_found": layouts,
               "verifier": str(verifier) if verifier else None, "interpreter": sys.executable,
               "run_requested": run_requested, "resolutions": resolutions,
               "asset_manifest": {"path": str(manifest_path), "sha256": _sha256(text.encode("utf-8")), "text": text}}
    return {"repo_root": str(root), "revision": revision}, json.dumps(payload, sort_keys=True)


def capture_assessment(root: Path, arguments: list[str]) -> tuple[dict[str, Any], str, str]:
    """The Assessment handoff: E³'s owner module under the Assessment interpreter of this root."""
    import subprocess

    root = root.resolve()
    revision = _checkout(root)
    package = observed_package(root)
    if package is None:
        raise CaptureError(f"no product package under {root}")
    python = root / package / "E3" / "assessment" / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = root / package / "E3" / "assessment" / ".venv" / "bin" / "python"
    if not python.is_file():
        raise CaptureError(f"no Assessment interpreter under {root / package / 'E3' / 'assessment' / '.venv'}")
    argv = [str(python), "-B", "-m", f"{package}.E3.assessment.dependency_evidence", *arguments]
    # The envelope's environment (oracle overrides kept, PYTHONPATH replaced by this root).
    env = {**observed_envelope().environment(), "PYTHONPATH": str(root)}
    try:
        child = subprocess.run(argv, capture_output=True, cwd=root, env=env, timeout=CAPTURE_TIMEOUT_SEC, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CaptureError(f"{type(exc).__name__}: {exc}") from exc
    if child.returncode != 0 or len(child.stdout) > OWNER_RESPONSE_CAP:
        raise CaptureError(f"dependency_evidence exited {child.returncode}: "
                           f"{child.stderr.decode('utf-8', errors='replace').strip()[-300:]}")
    text = child.stdout.decode("utf-8").strip()
    try:
        observed_at = json.loads(text)["observed_at"]
    except (ValueError, KeyError, TypeError) as exc:
        raise CaptureError(f"dependency_evidence answered no observed_at: {exc}") from exc
    return {"repo_root": str(root), "revision": revision}, text, observed_at


def write_envelope(out: Path, owner: str, binding: dict[str, Any], payload: str, captured_at: str,
                   observed: tuple[Path, ...]) -> None:
    target = out.resolve()
    for root in observed:
        if target.is_relative_to(root.resolve()):
            raise CaptureError(f"--out {target} lies inside the observed root {root}")
    document = {"owner": owner, "binding": binding, "captured_at": captured_at,
                "payload_sha256": _sha256(payload.encode("utf-8")), "payload": payload}
    target.write_text(json.dumps(document, sort_keys=True), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m os_organism.Epoptis.dependency_reporting.inventory",
                                     description="Capture one owner evidence envelope for --inventory --evidence.")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture")
    owners = capture.add_subparsers(dest="owner", required=True)
    checkout = owners.add_parser(DEVINFRA_CHECKOUT_OWNER)
    checkout.add_argument("--devinfra-root", type=Path, required=True)
    export = owners.add_parser(DEVINFRA_EXPORT_OWNER)
    export.add_argument("--repo-root", type=Path, required=True)
    oracle = owners.add_parser(ASSESSMENT_ORACLE_OWNER)
    oracle.add_argument("--repo-root", type=Path, required=True)
    oracle.add_argument("--profile", required=True)
    oracle.add_argument("--start-guest", action="store_true",
                        help="A guest start is expressly authorized for this capture.")
    judge = owners.add_parser(ASSESSMENT_JUDGE_OWNER)
    judge.add_argument("--repo-root", type=Path, required=True)
    judge.add_argument("--judge", required=True, help="The run's --judge selection, or 'none' for an unjudged run.")
    for sub in (checkout, export, oracle, judge):
        sub.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.owner == DEVINFRA_CHECKOUT_OWNER:
            started = _now()
            binding, payload = capture_devinfra_checkout(args.devinfra_root)
            write_envelope(args.out, args.owner, binding, payload, started, (args.devinfra_root,))
        elif args.owner == DEVINFRA_EXPORT_OWNER:
            started = _now()
            binding, payload = capture_devinfra_export(args.repo_root)
            write_envelope(args.out, args.owner, binding, payload, started, (args.repo_root,))
        else:
            if args.owner == ASSESSMENT_ORACLE_OWNER:
                arguments = ["--profile", args.profile, *(["--start-guest"] if args.start_guest else [])]
            else:
                arguments = ["--judge", args.judge]
            binding, payload, started = capture_assessment(args.repo_root, arguments)
            write_envelope(args.out, args.owner, binding, payload, started, (args.repo_root,))
    except CaptureError as exc:
        print(f"CAPTURE REFUSED: {exc}", file=sys.stderr)
        return 2
    print(f"{args.owner} evidence written: {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
