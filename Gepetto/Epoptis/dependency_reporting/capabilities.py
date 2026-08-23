# ---
# Header_Standard: "V1.4"
# Title: "Embedded Runtime Capability Observation"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Capabilities"
# FilePath: "Gepetto/Epoptis/dependency_reporting/capabilities.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Generic registry and probe for capabilities that arrive bundled inside a runtime rather than through a manager: repository evidence gate, in-runtime version reading, and conformity against the floors the consuming code itself declares."
# DocID: "0087daf6abc8c01037ca6af789591926"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Capabilities that nobody installs.

A manifest row exists because something was *acquired* — a manager fetched it, a
human dropped it, an installer ran. SQLite was never acquired: it arrives inside
the Python runtime, has no upstream channel of its own, and cannot move without
the interpreter moving. It is therefore not a dependency row and is not modelled
as one; the manifest schema would have to grow an acquisition kind meaning "none,
it came with something else" to hold it, and that is a governed schema change
this AP does not make.

What it *is* is a management class: ``runtime-bundled``. This module observes
that class generically. SQLite is the first entry in :data:`REGISTRY`, not a
branch anywhere in the code.

Three rules shape everything here.

**Positive evidence first, probe second.** A capability is observed only where
the repository proves it is used. No import edge, no observation — and the probe
is never even run, so a report cannot grow a version reading for something
nothing consumes. The absence is reported as ``none-found``, never as "unused":
this module greps a fixed file set, so a negative result is the limit of the
search, not a fact about the system.

**The version is read inside the governed runtime.** Never from the host. That is
not a formality on this machine: the host interpreter and the uv-managed one ship
*different* SQLite builds, so a host reading would be a confident wrong answer.
The capability is asked of each governed interpreter separately, and every
reading carries the interpreter it came from.

**The floor comes from the code, not from this file.** A capability's minimum
version is whatever the consuming code actually enforces. It is extracted from
the comparison that code writes against the capability's own ``*_version_info``
attribute — literal tuple or named constant — so a floor that moves in M2 moves
here on the next run without anyone editing a registry entry.

Data never becomes code. The registry names a module and two attributes as
identifiers, they are validated as identifiers before use, and the probe imports
them through :func:`importlib.import_module` in an argv-list subprocess with
``shell=False`` — the same discipline :mod:`.probes` holds for manifest rows.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from .adapters import STATUS_OK, STATUS_PARSE_FAILED, STATUS_SOURCE_UNAVAILABLE
from .consumers import EXCLUDED_DIR_PARTS
from .probes import run_argv
from .worlds import CONFORMS, UNKNOWN, VIOLATES

# The management class this module observes. A manifest row's ``class`` says what
# KIND of thing it is; this says how it is managed — and the answer for everything
# here is "not independently". A constant because the report prints it and the
# tests assert on it.
MANAGEMENT_CLASS = "runtime-bundled"

# What provides the capability. One provider kind exists today; it is a field
# rather than an assumption so a capability bundled by something other than the
# Python runtime does not need this module rewritten to be added.
PROVIDER_PYTHON_RUNTIME = "python-runtime"

# Evidence gate outcomes.
EVIDENCE_POSITIVE = "positive"
EVIDENCE_NONE = "none-found"

# Floor extraction outcomes. The third exists because "the code checks a version
# but we could not read which one" is a weaker statement than "the code declares
# no floor", and collapsing them would overstate one of the two.
FLOOR_DECLARED = "declared"
FLOOR_ABSENT = "no-floor-declared"
FLOOR_UNPARSED = "version-dependent-usage-without-parsable-floor"

CAPABILITY_TIMEOUT_SEC = 120

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")

# The probe prints exactly one marked line. Merged stdout/stderr means a runtime
# that warns on import would otherwise hand us prose with JSON somewhere inside.
SENTINEL = "@@EPOPTIS-CAPABILITY@@"

_COMPARISON = r"(?:<=|>=|<|>|==)"


class RegistryError(ValueError):
    """A registry entry names something that is not an identifier.

    Fatal at construction by design. The whole safety argument of this module is
    that registry data is inert; an entry that could carry punctuation into the
    probe source would end that argument, so it is rejected before anything runs.
    """


@dataclass(frozen=True)
class EmbeddedCapability:
    """One capability that ships inside a runtime.

    ``module`` / ``version_attr`` / ``version_info_attr`` are the probe. They are
    also the floor extractor: its patterns are built from ``version_info_attr``,
    which is why a second capability needs no new regexes.
    """

    capability_id: str
    title: str
    provider_kind: str
    module: str
    version_attr: str
    version_info_attr: str
    version_scheme: str
    # Import forms that count as a consumer edge. Anchored to the module name, so
    # they say "this file uses the capability", not "this file mentions it".
    import_patterns: tuple[str, ...]
    evidence_suffixes: tuple[str, ...] = (".py",)
    note: str = ""

    def __post_init__(self) -> None:
        for label, value in (
            ("module", self.module),
            ("version_attr", self.version_attr),
            ("version_info_attr", self.version_info_attr),
        ):
            if not _IDENTIFIER.match(value):
                raise RegistryError(
                    f"capability {self.capability_id!r}: {label} {value!r} is not a dotted identifier; "
                    "registry data may never carry anything else into the probe"
                )


REGISTRY: tuple[EmbeddedCapability, ...] = (
    EmbeddedCapability(
        capability_id="sqlite",
        title="SQLite, bundled in the CPython runtime behind the sqlite3 module",
        provider_kind=PROVIDER_PYTHON_RUNTIME,
        module="sqlite3",
        version_attr="sqlite_version",
        version_info_attr="sqlite_version_info",
        version_scheme="semver",
        # Anchored with ``[ \t]*``, not ``\s*``, for the reason given at
        # ``_tuple_assignment``: a newline-swallowing anchor cites the wrong line.
        import_patterns=(
            r"^[ \t]*import\s+sqlite3\b",
            r"^[ \t]*from\s+sqlite3\s+import\b",
        ),
        note=(
            "Registered because the repository proves the dependency: productive sqlite3 consumers in "
            "Persistence, MK Governance, M2 and Registry, and M2's flow stores refuse to construct below a "
            "declared floor. The floor is read from that code, never from this entry."
        ),
    ),
)


@dataclass(frozen=True)
class EvidenceSite:
    """One place in the repository that proves something, quoted verbatim.

    The quote is the durable half. Line numbers are regenerated on every run and
    are a convenience for jumping to the site; the snippet is what a reader can
    still verify after the file has moved.
    """

    path: str
    line: int
    snippet: str

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "line": self.line, "snippet": self.snippet}


@dataclass
class CapabilityEvidence:
    capability_id: str
    status: str = EVIDENCE_NONE
    consumer_files: list[str] = field(default_factory=list)
    consumer_sites: list[EvidenceSite] = field(default_factory=list)
    contract_sites: list[dict[str, Any]] = field(default_factory=list)
    declared_floor: str | None = None
    floor_status: str = FLOOR_ABSENT
    scanned_suffixes: tuple[str, ...] = (".py",)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "consumer_count": len(self.consumer_files),
            "consumer_files": self.consumer_files,
            "consumer_sites": [s.to_dict() for s in self.consumer_sites],
            "contract_sites": self.contract_sites,
            "declared_floor": self.declared_floor,
            "floor_status": self.floor_status,
            "scanned_suffixes": list(self.scanned_suffixes),
            "search_limit": (
                "positive evidence only: files under the repository root with these suffixes, minus caches, "
                "vendored trees and the reporter itself. A capability absent from this list was not seen by "
                "these criteria — that is not a claim that nothing uses it."
            ),
        }


@dataclass(frozen=True)
class CapabilityReading:
    """What one governed runtime answered when it was asked."""

    version: str | None
    version_info: list[int] | None
    module_origin: str | None
    bundled_with_runtime: bool | None
    observation_status: str
    error: str | None = None


# --------------------------------------------------------------------------
# evidence
# --------------------------------------------------------------------------


def _floor_patterns(capability: EmbeddedCapability) -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    """Built from the capability's own attribute name. No per-capability regex.

    Three shapes, because that is how the comparison is actually written: the
    attribute against a literal tuple, the attribute against a named constant,
    and the named constant against the attribute with the operands reversed.
    """
    attr = re.escape(capability.version_info_attr)
    literal = re.compile(rf"{attr}\s*{_COMPARISON}\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?(?:,\s*(\d+)\s*)?\)")
    named = re.compile(rf"{attr}\s*{_COMPARISON}\s*([A-Za-z_]\w*)")
    reversed_named = re.compile(rf"([A-Za-z_]\w*)\s*{_COMPARISON}\s*(?:\w+\.)?{attr}\b")
    return literal, named, reversed_named


def _tuple_assignment(name: str) -> re.Pattern[str]:
    # ``[ \t]*`` rather than ``\s*``: ``\s`` matches a newline, so an anchored
    # ``^\s*`` happily starts the match on the blank line ABOVE the assignment and
    # then reports that line as the site. An anchor that points one line off is
    # the kind of provenance defect this BL is elsewhere busy repairing.
    return re.compile(
        rf"^[ \t]*{re.escape(name)}\s*(?::[^=]+)?=\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?(?:,\s*(\d+)\s*)?\)",
        re.MULTILINE,
    )


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _version_from_groups(groups: tuple[str | None, ...]) -> str:
    parts = [g for g in groups if g is not None]
    while len(parts) < 3:
        parts.append("0")
    return ".".join(parts[:3])


def _is_excluded(path: Path, repo_root: Path, self_dir: Path) -> bool:
    if path == self_dir or self_dir in path.parents:
        return True
    return any(part in EXCLUDED_DIR_PARTS for part in path.relative_to(repo_root).parts)


def scan_evidence(
    repo_root: Path, capabilities: tuple[EmbeddedCapability, ...] = REGISTRY
) -> dict[str, CapabilityEvidence]:
    """One walk of the repository, answering the evidence question for every capability.

    Two different questions are asked of each file and kept apart. *Consumer
    evidence* — does this file import the capability — is what admits the
    capability to observation at all. *Contract evidence* — does this file branch
    on the capability's version — is what supplies the floor. A file can carry the
    first without the second, and the floor is then honestly absent rather than
    invented.

    Deliberately a separate walk from :func:`.consumers.scan`. That one counts
    name mentions across every text file to answer "what breaks if this is
    missing"; this one needs import edges and version comparisons in Python
    source. Sharing one grep would force each question to accept the other's
    criteria.
    """
    evidence = {
        c.capability_id: CapabilityEvidence(c.capability_id, scanned_suffixes=c.evidence_suffixes)
        for c in capabilities
    }
    compiled = {
        c.capability_id: ([re.compile(p, re.MULTILINE) for p in c.import_patterns], _floor_patterns(c))
        for c in capabilities
    }
    wanted = {c.capability_id: {s.lower() for s in c.evidence_suffixes} for c in capabilities}
    suffixes = set().union(*wanted.values()) if wanted else set()
    self_dir = repo_root / "Gepetto" / "Epoptis" / "dependency_reporting"

    for path in repo_root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        if _is_excluded(path, repo_root, self_dir):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = path.relative_to(repo_root).as_posix()
        for capability in capabilities:
            if path.suffix.lower() not in wanted[capability.capability_id]:
                continue
            imports, floors = compiled[capability.capability_id]
            _attribute_file(evidence[capability.capability_id], rel, text, imports, floors)

    for record in evidence.values():
        record.consumer_files = sorted(set(record.consumer_files))
        record.consumer_sites = sorted(record.consumer_sites, key=lambda s: (s.path, s.line))
        record.contract_sites = sorted(record.contract_sites, key=lambda s: (s["path"], s["line"]))
        record.status = EVIDENCE_POSITIVE if record.consumer_files else EVIDENCE_NONE
        _settle_floor(record)
    return evidence


def _attribute_file(
    record: CapabilityEvidence,
    rel: str,
    text: str,
    imports: list[re.Pattern[str]],
    floors: tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]],
) -> None:
    for pattern in imports:
        match = pattern.search(text)
        if match:
            record.consumer_files.append(rel)
            record.consumer_sites.append(EvidenceSite(rel, _line_of(text, match.start()), match.group(0).strip()))
            break

    literal, named, reversed_named = floors
    for match in literal.finditer(text):
        record.contract_sites.append(
            {
                "path": rel,
                "line": _line_of(text, match.start()),
                "snippet": match.group(0).strip(),
                "floor_form": "literal-tuple",
                "constant": None,
                "constant_source": None,
                "declared_floor": _version_from_groups(match.groups()),
            }
        )
    for pattern, form in ((named, "named-constant"), (reversed_named, "named-constant-reversed")):
        for match in pattern.finditer(text):
            name = match.group(1)
            assignment = _tuple_assignment(name).search(text)
            record.contract_sites.append(
                {
                    "path": rel,
                    "line": _line_of(text, match.start()),
                    "snippet": match.group(0).strip(),
                    "floor_form": form,
                    "constant": name,
                    "constant_source": f"{rel}:{_line_of(text, assignment.start())}" if assignment else None,
                    "declared_floor": _version_from_groups(assignment.groups()) if assignment else None,
                }
            )


def _settle_floor(record: CapabilityEvidence) -> None:
    """The binding floor is the highest one any consumer declares.

    Highest, not first: a floor is a refusal to run below a version, so two
    consumers with different floors leave the system bound by the stricter one. A
    site whose floor could not be read never lowers the answer — it downgrades the
    *status* instead, so an unreadable floor cannot pass as no floor.
    """
    parsed: list[tuple[Version, str]] = []
    unparsed = False
    for site in record.contract_sites:
        declared = site.get("declared_floor")
        if not declared:
            unparsed = True
            continue
        try:
            parsed.append((Version(declared), declared))
        except InvalidVersion:
            unparsed = True

    if parsed:
        record.declared_floor = max(parsed, key=lambda item: item[0])[1]
        record.floor_status = FLOOR_DECLARED
    elif record.contract_sites or unparsed:
        record.floor_status = FLOOR_UNPARSED
    else:
        record.floor_status = FLOOR_ABSENT


# --------------------------------------------------------------------------
# the in-runtime probe
# --------------------------------------------------------------------------


def probe_source(capability: EmbeddedCapability) -> str:
    """The program the governed interpreter runs to describe its own capability.

    Built only from identifiers the registry validated at construction, handed to
    :func:`importlib.import_module` rather than pasted into an import statement,
    and printed as JSON behind a sentinel so a chatty runtime cannot be mistaken
    for the answer.

    ``bundled_with_runtime`` is computed inside the runtime rather than inferred
    afterwards, because only the interpreter knows where its own standard library
    is. It is the claim that makes ``runtime-bundled`` an observation instead of a
    label: a module resolved out of site-packages would be an ordinary installed
    package that happens to share a name.
    """
    return (
        "import importlib, json, os, sysconfig\n"
        f"m = importlib.import_module({capability.module!r})\n"
        f"v = getattr(m, {capability.version_attr!r}, None)\n"
        f"i = getattr(m, {capability.version_info_attr!r}, None)\n"
        "o = getattr(m, '__file__', None)\n"
        "stdlib = sysconfig.get_paths().get('stdlib')\n"
        "def under(child, parent):\n"
        "    if not child or not parent:\n"
        "        return None\n"
        "    child = os.path.normcase(os.path.abspath(child))\n"
        "    parent = os.path.normcase(os.path.abspath(parent))\n"
        "    return child.startswith(parent + os.sep)\n"
        "payload = {\n"
        f"    'module': {capability.module!r},\n"
        "    'version': None if v is None else str(v),\n"
        "    'version_info': None if i is None else [int(p) for p in tuple(i)[:3]],\n"
        "    'module_origin': o,\n"
        "    'stdlib_path': stdlib,\n"
        "    'bundled_with_runtime': True if o is None else under(o, stdlib),\n"
        "}\n"
        f"print({SENTINEL!r} + json.dumps(payload))"
    )


def read_capability(interpreter: str, capability: EmbeddedCapability) -> CapabilityReading:
    """Ask one governed interpreter what it bundles. No host fallback, ever.

    If the interpreter cannot answer, the reading is unknown and says why. It is
    never filled in from the reporter's own runtime: the reporter runs in the root
    world, and answering for a second world with the first world's numbers is
    exactly the substitution this observation exists to remove.
    """
    ran, text, rc = run_argv([interpreter, "-c", probe_source(capability)], timeout=CAPABILITY_TIMEOUT_SEC)
    if not ran:
        return CapabilityReading(None, None, None, None, STATUS_SOURCE_UNAVAILABLE, text.strip())

    marked = [line for line in text.splitlines() if SENTINEL in line]
    if not marked:
        detail = text.strip().splitlines()[-1] if text.strip() else "no output"
        status = STATUS_SOURCE_UNAVAILABLE if rc != 0 else STATUS_PARSE_FAILED
        return CapabilityReading(
            None, None, None, None, status, f"the interpreter produced no capability line (exit {rc}): {detail}"
        )
    try:
        payload = json.loads(marked[-1].split(SENTINEL, 1)[1])
    except json.JSONDecodeError as exc:
        return CapabilityReading(None, None, None, None, STATUS_PARSE_FAILED, f"unreadable capability line: {exc}")

    version = payload.get("version")
    if not version:
        return CapabilityReading(
            None,
            payload.get("version_info"),
            payload.get("module_origin"),
            payload.get("bundled_with_runtime"),
            STATUS_PARSE_FAILED,
            f"{capability.module}.{capability.version_attr} is absent from this runtime",
        )
    return CapabilityReading(
        str(version),
        payload.get("version_info"),
        payload.get("module_origin"),
        payload.get("bundled_with_runtime"),
        STATUS_OK,
    )


# --------------------------------------------------------------------------
# conformity
# --------------------------------------------------------------------------


def conformity(observed: str | None, floor: str | None) -> tuple[str, str]:
    """Observed version against the floor the consuming code declares.

    A verdict, not advice: it says whether the runtime satisfies what the code
    already refuses to run below, which is the same kind of statement the three
    world checks make. Nothing here says a version ought to change.
    """
    if floor is None:
        return UNKNOWN, "no consumer declares a floor for this capability; there is nothing to conform to"
    if observed is None:
        return UNKNOWN, f"the runtime did not report a version; the declared floor {floor} could not be applied"
    try:
        left, right = Version(observed), Version(floor)
    except InvalidVersion:
        return UNKNOWN, f"observed {observed!r} or declared floor {floor!r} is not an orderable version"
    if left >= right:
        return CONFORMS, f"runtime provides {observed}; consumers declare a floor of {floor}"
    return VIOLATES, f"runtime provides {observed} but consumers refuse to run below {floor}"


def observe_capability(
    capability: EmbeddedCapability,
    evidence: CapabilityEvidence,
    runtimes: list[dict[str, Any]],
    reader: Any = read_capability,
) -> dict[str, Any]:
    """One capability, its evidence, and one reading per governed runtime.

    The evidence gate is enforced here and only here: with no positive evidence
    the runtimes are never asked, and the entry states that the probe was not run
    rather than reporting an absent version as a failure to read one.
    """
    entry: dict[str, Any] = {
        "capability_id": capability.capability_id,
        "title": capability.title,
        "management_class": MANAGEMENT_CLASS,
        "provider_kind": capability.provider_kind,
        "provider_module": capability.module,
        "version_scheme": capability.version_scheme,
        "version_source": f"{capability.module}.{capability.version_attr}",
        "registry_note": capability.note,
        "evidence": evidence.to_dict(),
        "runtime_observations": [],
    }

    if evidence.status != EVIDENCE_POSITIVE:
        entry["probe_performed"] = False
        entry["probe_skipped_reason"] = (
            "no positive consumer evidence in the repository; a runtime-bundled capability is observed only "
            "where the code proves it is used"
        )
        return entry

    entry["probe_performed"] = True
    entry["probe_skipped_reason"] = None
    for runtime in runtimes:
        interpreter = runtime.get("interpreter_path")
        if not interpreter:
            entry["runtime_observations"].append(
                {
                    "world_id": runtime.get("world_id"),
                    "interpreter_path": None,
                    "runtime_version": runtime.get("interpreter_version"),
                    "version": None,
                    "version_info": None,
                    "module_origin": None,
                    "bundled_with_runtime": None,
                    "declared_floor": evidence.declared_floor,
                    "contract_conformity": UNKNOWN,
                    "conformity_detail": "this world has no resolvable interpreter to ask",
                    "observation_status": STATUS_SOURCE_UNAVAILABLE,
                    "error": runtime.get("observation_error") or "no interpreter under this world's environment",
                }
            )
            continue

        reading = reader(interpreter, capability)
        verdict, detail = conformity(reading.version, evidence.declared_floor)
        entry["runtime_observations"].append(
            {
                "world_id": runtime.get("world_id"),
                "interpreter_path": interpreter,
                "runtime_version": runtime.get("interpreter_version"),
                "version": reading.version,
                "version_info": reading.version_info,
                "module_origin": reading.module_origin,
                "bundled_with_runtime": reading.bundled_with_runtime,
                "declared_floor": evidence.declared_floor,
                "contract_conformity": verdict,
                "conformity_detail": detail,
                "observation_status": reading.observation_status,
                "error": reading.error,
            }
        )
    return entry
