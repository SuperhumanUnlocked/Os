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
  the same binding, marked historical); the host consumers of G8 (ssh, scp,
  wsl), each resolved by its own consumer's mode; and the native prerequisites
  of G9 as ``tools/Invoke-RustProvision.ps1 -Action Verify`` reports them.
* ``links`` — the manifest's manager_ref edges; the Node.js chain carries
  whether its installation's ownership was verified (OD1).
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
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .adapters import BUNDLED_KIND
from .constraints import cited_path, evaluate_declared, resolve_all
from .consumers import scan as scan_consumers
from .manifest import Manifest, load_manifest
from .probes import (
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
)
from .worlds import (
    ORIGIN_DEV_CHECKOUT,
    ORIGIN_RELEASE,
    RELEASE_MANIFEST_NAME,
    classify_origin,
    observed_package,
)

SCHEMA_VERSION = 1
EXIT_COMPLETE = 0
EXIT_PARTIAL = 5
#: The largest owner response or evidence file read at all.
OWNER_RESPONSE_CAP = 8 * 1024 * 1024
#: Verify asks rustup, rustc, six tools and vswhere; well inside five minutes.
RUST_VERIFY_TIMEOUT_SEC = 300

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
                        {"source": c.source, "field": c.field, "value": c.value, "resolved": c.resolved, "note": c.note}
                        for c in declared
                    ],
                    "comparison_declared": verdict,
                    "reasons": reasons,
                },
                "lock": None,
                "installation": installation,
                "update": {"status": "not-observed", "reason": "offline inventory: no upstream is queried"},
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


def _trusted_pwsh(root: Path) -> tuple[str | None, str]:
    candidates = path_candidates("pwsh")
    if not candidates:
        return None, "no PATH entry answers 'pwsh'"
    first = Path(candidates[0]).resolve()
    if first.is_relative_to(Path(root).resolve()):
        return None, f"pwsh resolves inside the observed root ({first}); an observed tree never supplies the shell"
    return str(candidates[0]), "first PATH entry that answers 'pwsh', outside the observed root"


def capture_rust_verify(root: Path) -> tuple[OwnerResult | None, str | None]:
    """A live Verify of the observed root's provisioner, read-only by its own contract."""
    provisioner = root / RUST_PROVISIONER
    if not provisioner.is_file():
        return None, None
    pwsh, why = _trusted_pwsh(root)
    observed_at = _now()
    if pwsh is None:
        return OwnerResult(RUST_PROVISION_OWNER, {}, observed_at, "live", failures=[why]), None
    argv = [pwsh, "-NoProfile", "-NonInteractive", "-File", str(provisioner),
            "-RepoRoot", str(root), "-Action", "Verify"]
    ran, out, _err, rc, problem = run_argv_bytes(argv, timeout=RUST_VERIFY_TIMEOUT_SEC, envelope=observed_envelope())
    if not ran:
        return OwnerResult(RUST_PROVISION_OWNER, {}, observed_at, "live", failures=[str(problem)]), None
    if len(out) > OWNER_RESPONSE_CAP:
        return OwnerResult(RUST_PROVISION_OWNER, {}, observed_at, "live",
                           failures=[f"response of {len(out)} bytes exceeds {OWNER_RESPONSE_CAP}"]), None
    result = normalize_rust_verify(decode_console(out), rc, root, observed_at, "live")
    result.binding["shell"] = pwsh
    return result, why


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
# evidence inputs (--evidence FILE)
# ==========================================================================

_ENVELOPE_KEYS = frozenset({"owner", "binding", "captured_at", "payload_sha256", "payload"})
_SUPPORTED_OWNERS = {RUST_PROVISION_OWNER: {"exit_code"}, DEPENDENCY_REPORT_OWNER: set()}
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
    if not _same_path(stated["repo_root"], binding["repo_root"]) or stated["revision"] != binding["revision"]:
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
        if link["from"] not in known or link["to"] not in known:
            raise InventoryInvariantError(f"link {link['from']} -> {link['to']} names an unknown subject")


def collect_inventory(
    manifest_path: Path | None = None,
    repo_root: Path | None = None,
    tools_root: Path | None = None,
    instance_root: Path | None = None,
    evidence_files: tuple[Path, ...] = (),
) -> tuple[dict[str, Any], int]:
    """Build the snapshot and its exit code (0 complete, 5 partial).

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

    evidence_entries: list[dict[str, Any]] = []
    captured_rust: OwnerResult | None = None
    for path in evidence_files:
        evidence, problem = load_evidence(Path(path), binding)
        if evidence is None:
            gaps.append(Gap("evidence-rejected", str(problem), scope="evidence"))
            evidence_entries.append({"path": str(path), "accepted": False, "reason": problem})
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
        rust, _why = capture_rust_verify(root)
    if rust is not None:
        owners.append(rust.to_dict())
        for failure in rust.failures:
            gaps.append(Gap("owner-response-rejected", f"{RUST_PROVISION_OWNER}: {failure}", scope="host"))
        subjects.extend(rust_subjects(rust))

    snapshot = {
        "schema_version": SCHEMA_VERSION,
        "scope": scope,
        "subjects": subjects,
        "links": links,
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
