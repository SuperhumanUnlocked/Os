"""Observed state of a uv world.

A world used to be one manifest row whose only reading was a ``file_read`` of
``.python-version`` — the same file its own ``declared_constraints`` cited. That
row could not disagree with itself, so it always conformed, and neither package
state nor environment state was looked at. This module replaces that with three
observations that can each come out badly on their own:

``lock-currency``
    Is ``uv.lock`` still current for ``pyproject.toml``? Asked with
    ``uv export --locked``, whose exit code *is* the answer.

``environment``
    Do the packages installed in the world's ``.venv`` match what the frozen
    lock projects for this interpreter, this platform and this world's active
    dependency groups? Set-compared four ways: match, mismatch, missing,
    extraneous. Extraneous is reported, never dropped — a package nothing asked
    for is exactly the shape the 2026-08-16 incident left behind.

``interpreter-conformity``
    Does ``.python-version`` agree with the interpreter that actually runs the
    world's environment? The executed interpreter is the observation;
    ``pyvenv.cfg`` is corroboration, and when the two disagree that disagreement
    is itself reported rather than silently resolved in favour of one of them.

**The expected set is uv's answer, not ours.** ``uv tree --frozen --format json``
projects the lockfile for the concrete world, resolving environment markers
against the target interpreter and honouring the world's default dependency
groups. Nothing here re-resolves anything: names and versions are read out of
uv's own resolution, and the group names the projection ran against are read out
of uv's own ``roots``. A second resolver would be a second source of truth, and
BL-121 exists because there is meant to be one.

**Which groups is a question about origin, never about contents.**
A development checkout is synced with its default groups; a materialized release
is synced ``--no-dev``. The projection follows the evidence of how the observed
environment was MADE — a ``.git`` entry, or a manifest-v1 ``release.json`` whose
``lock_digest`` names the very lock being projected — and never what happens to
be installed, because deriving the expectation from the population it is checked
against would let any environment conform to itself. No evidence, or evidence
that contradicts itself, is ``unknown`` with the reason; the lock-currency and
interpreter checks do not depend on the origin and run either way.

**Non-interference is enforced, not intended.** Every uv argv this module builds
passes :func:`assert_noninterfering` before it can be spawned. On 2026-08-16 a
bare ``uv run`` reconciled the project environment against a drifted pin and
deleted roughly a third of the canonical ``.venv``. uv does that *before* Python
starts, so the check cannot live in the reporter's runtime — it has to live in
the construction of the command. An argv that could sync, lock, upgrade, refresh
or write a file raises rather than runs.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from .adapters import STATUS_OK, STATUS_PARSE_FAILED, STATUS_SOURCE_UNAVAILABLE
from .probes import observed_envelope, run_argv

# --------------------------------------------------------------------------
# check identity and verdict vocabulary
# --------------------------------------------------------------------------

# The manifest class whose rows carry a world_state block. Named here so the
# reporter tests one constant rather than a string literal per call site.
UV_WORLD_CLASS = "uv-world"

CHECK_LOCK_CURRENCY = "lock-currency"
CHECK_ENVIRONMENT = "environment"
CHECK_INTERPRETER = "interpreter-conformity"

WORLD_CHECKS = (CHECK_LOCK_CURRENCY, CHECK_ENVIRONMENT, CHECK_INTERPRETER)

# Deliberately the vocabulary comparison_declared already uses. These are
# conformity verdicts — a declaration and an observation either agree or they do
# not — so inventing a parallel set of words would have created two spellings of
# the same judgement for a reader to reconcile.
CONFORMS = "conforms"
VIOLATES = "violates"
UNKNOWN = "unknown"

WORLD_VERDICTS = (CONFORMS, VIOLATES, UNKNOWN)

# Corroboration is a third thing and needs its own word: it says whether a
# secondary witness backs the primary observation, not whether the world is
# healthy. `contradicted` is a finding about the evidence, not about the world.
CORROBORATION_AGREES = "agrees"
CORROBORATION_CONTRADICTED = "contradicted"
CORROBORATION_UNAVAILABLE = "unavailable"

UV_TIMEOUT_SEC = 300


# --------------------------------------------------------------------------
# the non-interference guard
# --------------------------------------------------------------------------


class NonInterferenceError(RuntimeError):
    """A uv argv was built that could change what it was asked to observe.

    Raised at construction time, before the process is spawned. It is a defect
    in this module, never a condition of the host, so it is not degraded to an
    observation status the way a failed lookup is — a reporter that quietly
    downgraded its own guard breach would be reporting the wrong thing.
    """


# uv verbs this module may use. An allowlist rather than a blocklist: a
# blocklist has to anticipate every future uv verb, and the failure mode of
# missing one is that the reporter mutates the environment it observes.
UV_ALLOWED_VERBS = frozenset({"export", "tree"})

# Flags that make an otherwise read-only verb write something — to the lock, to
# the network's idea of "latest", or to a file on disk.
UV_FORBIDDEN_FLAGS = frozenset(
    {
        "-U",
        "--upgrade",
        "--upgrade-package",
        "--upgrade-group",
        "--refresh",
        "--refresh-package",
        "--outdated",
        "-o",
        "--output-file",
    }
)

# Required on every uv call. --offline holds the local-observation fence (AP-4c
# owns no upstream comparison); --no-python-downloads stops uv from acquiring an
# interpreter to satisfy a pin, which would be the reporter fixing the very
# drift it exists to report.
UV_REQUIRED_FLAGS = ("--offline", "--no-python-downloads")

# Exactly one must be present. --frozen reads the lock as it stands;
# --locked asserts it would not change. Neither may rewrite it.
UV_LOCK_MODES = ("--frozen", "--locked")


def assert_noninterfering(argv: list[str]) -> None:
    """Refuse any uv argv that could reconcile, resolve or write.

    Applies to EVERY uv subprocess this package issues, not only to the startup
    path — the startup path was merely where the damage happened first.
    """
    if not argv or Path(argv[0]).stem.lower() != "uv":
        raise NonInterferenceError(f"not a uv command: {argv!r}")
    if len(argv) < 2 or argv[1] not in UV_ALLOWED_VERBS:
        raise NonInterferenceError(
            f"uv verb {argv[1:2]!r} is not in the observation allowlist {sorted(UV_ALLOWED_VERBS)}"
        )
    for flag in argv[2:]:
        if flag in UV_FORBIDDEN_FLAGS:
            raise NonInterferenceError(f"uv flag {flag!r} can change what it observes")
    modes = [m for m in UV_LOCK_MODES if m in argv]
    if len(modes) != 1:
        raise NonInterferenceError(f"exactly one of {UV_LOCK_MODES} is required; got {modes}")
    missing = [f for f in UV_REQUIRED_FLAGS if f not in argv]
    if missing:
        raise NonInterferenceError(f"uv argv is missing required non-interference flags: {missing}")


def run_uv(argv: list[str], timeout: int = UV_TIMEOUT_SEC) -> tuple[bool, str, int]:
    """Guarded uv spawn. The guard runs first, every time, with no bypass."""
    assert_noninterfering(argv)
    return run_argv(argv, timeout=timeout, envelope=observed_envelope())


# --------------------------------------------------------------------------
# result types
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class WorldCheck:
    """One of the three world observations, standing on its own.

    ``verdict`` answers the check. ``observation_status`` answers whether the
    check could be taken at all — the same separation the row level already
    makes, so an unknown here always states why it is unknown.
    """

    check: str
    verdict: str
    observation_status: str
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class WorldState:
    world_id: str
    world_root: str
    world_root_exists: bool
    venv_python: str | None
    projection_command: list[str]
    projection_groups: list[str]
    projection_schema: str | None
    lock_currency: WorldCheck
    environment: WorldCheck
    interpreter_conformity: WorldCheck
    # How the environment was made, as evidenced on disk. An absent world
    # root is an origin of kind `unknown` saying so (F205-30: the Observer's
    # collector requires the object). None only from the null observer, which
    # runs in the offline suite and never feeds a collector.
    environment_origin: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        return out

    @property
    def checks(self) -> tuple[WorldCheck, WorldCheck, WorldCheck]:
        return (self.lock_currency, self.environment, self.interpreter_conformity)


# --------------------------------------------------------------------------
# environment layout
# --------------------------------------------------------------------------


def venv_python(venv_dir: Path) -> Path | None:
    """The interpreter of a virtual environment, on either platform layout."""
    for rel in ("Scripts/python.exe", "bin/python3", "bin/python"):
        candidate = venv_dir / rel
        if candidate.is_file():
            return candidate
    return None


def site_packages(venv_dir: Path) -> Path | None:
    windows = venv_dir / "Lib" / "site-packages"
    if windows.is_dir():
        return windows
    for candidate in sorted((venv_dir / "lib").glob("python*/site-packages")):
        if candidate.is_dir():
            return candidate
    return None


_HEADER = re.compile(r"^(Name|Version):\s*(.+?)\s*$", re.MULTILINE)


def installed_distributions(site_packages_dir: Path) -> dict[str, str]:
    """What is installed, read straight off the environment's own metadata.

    A filesystem read rather than a uv or pip subprocess, and that is the point:
    the one thing this observation must never do is invoke something that could
    reconcile the environment while measuring it. ``*.dist-info/METADATA`` is
    what installers write and what ``importlib.metadata`` itself reads, so this
    is the same answer by a shorter and inert path.
    """
    found: dict[str, str] = {}
    for dist_info in sorted(site_packages_dir.glob("*.dist-info")):
        metadata = dist_info / "METADATA"
        try:
            text = metadata.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Only the header block; a Description body can contain anything.
        head = text.split("\n\n", 1)[0]
        fields: dict[str, str] = {}
        for key, value in _HEADER.findall(head):
            fields.setdefault(key, value)
        name, version = fields.get("Name"), fields.get("Version")
        if name and version:
            found[canonicalize_name(name)] = version
    return found


# --------------------------------------------------------------------------
# version comparison
# --------------------------------------------------------------------------


def versions_equal(left: str | None, right: str | None) -> bool:
    """PEP 440 equality, falling back to literal text when either side is not.

    Normalisation matters here: a lock saying ``0.4.6`` and a dist-info saying
    ``0.4.6.post0`` are different, while ``1.0`` and ``1.0.0`` are the same
    version written two ways. Only ``packaging`` knows which is which.
    """
    if left is None or right is None:
        return False
    try:
        return Version(left) == Version(right)
    except InvalidVersion:
        return left.strip() == right.strip()


def _release(value: str | None) -> tuple[int, ...] | None:
    if not value:
        return None
    try:
        return Version(value).release
    except InvalidVersion:
        return None


def pin_satisfied(pin: str | None, actual: str | None) -> bool | None:
    """Does ``actual`` match the pin, allowing a pin to be less specific?

    ``.python-version`` may hold ``3.14`` or ``3.14.7``; a two-part pin is
    satisfied by any micro of that minor. Returns None when either side could
    not be read as a version at all, so "cannot tell" never becomes "no".
    """
    pin_release, actual_release = _release(pin), _release(actual)
    if pin_release is None or actual_release is None:
        return None
    return actual_release[: len(pin_release)] == pin_release


# --------------------------------------------------------------------------
# check 1 — lock currency
# --------------------------------------------------------------------------


def read_uv_lock(world_root: Path) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """One read of ``uv.lock``: its document, the digest of the same bytes, and why it is unreadable."""
    try:
        raw = (world_root / "uv.lock").read_bytes()
        document = tomllib.loads(raw.decode("utf-8"))
        entries = document.get("package", [])
        if not isinstance(entries, list) or not all(isinstance(e, dict) and isinstance(e.get("name"), str)
                                                    for e in entries):
            raise ValueError("[[package]] entries without a name")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, ValueError) as exc:
        return None, None, f"uv.lock unreadable: {type(exc).__name__}: {exc}"
    return document, hashlib.sha256(raw).hexdigest(), None


def read_uv_lock_summary(world_root: Path) -> dict[str, Any]:
    """What a world's ``uv.lock`` holds, read as data: its digest and entries.

    The entries are the lock's ``[[package]]`` tables as ``name``/``version``/
    source kind. They record a resolution, not an installation: what is
    installed is the environment check's answer, never inferred from here
    (BL-207 AP-1b). An absent lock and an unreadable one are kept apart.
    """
    path = world_root / "uv.lock"
    summary: dict[str, Any] = {"path": str(path), "present": path.is_file(), "sha256": None,
                               "lock_version": None, "package_count": None, "packages": None, "error": None}
    if not summary["present"]:
        return summary
    document, digest, error = read_uv_lock(world_root)
    if document is None:
        summary["error"] = error
        return summary
    entries = document.get("package", [])
    summary["sha256"] = digest
    summary["lock_version"] = document.get("version")
    summary["package_count"] = len(entries)
    summary["packages"] = [
        {"name": entry["name"], "version": entry.get("version"),
         "source": next(iter(entry["source"]), None) if isinstance(entry.get("source"), dict) else None}
        for entry in entries
    ]
    return summary


def _base_argv(verb: str, world_root: Path, python: Path | None, lock_mode: str) -> list[str]:
    argv = ["uv", verb, lock_mode, *UV_REQUIRED_FLAGS, "--project", str(world_root)]
    if python is not None:
        argv += ["--python", str(python)]
    return argv


def check_lock_currency(world_root: Path, python: Path | None) -> WorldCheck:
    """Is ``uv.lock`` current for ``pyproject.toml``?

    ``uv export --locked`` asserts the lock would not change and exits non-zero
    when it would. The exit code is the verdict, so the answer never depends on
    uv's human-facing wording. The exported requirements go nowhere — only the
    exit status is read.

    ``uv lock --check`` answers the same question and is deliberately not used:
    ``uv lock`` is a forbidden verb for this work order in every form, flags
    included, and a read-only verb carrying a read-only assertion holds the same
    line without the ban needing an exception written into it.

    ONE LIMIT, STATED RATHER THAN HIDDEN. ``--locked`` makes uv re-derive the
    lock in memory to compare it, and this call is ``--offline``. A lock that IS
    current needs no registry and exits 0 offline — verified on the root and
    device-agent worlds and on the fixture. A lock that is NOT current may fail
    while *explaining itself* in terms of the unavailable registry rather than
    the requirement that moved.
    So the exit code is trustworthy as a verdict and uv's prose is not
    necessarily the reason; both are reported, and the detail says so instead of
    presenting uv's message as the cause.
    """
    argv = _base_argv("export", world_root, python, "--locked") + [
        "--format",
        "requirements.txt",
        "--no-hashes",
        "--no-header",
        "--no-annotate",
        "--no-emit-project",
    ]
    ran, text, rc = run_uv(argv)
    evidence: dict[str, Any] = {"command": argv, "exit_code": rc}
    if not ran:
        return WorldCheck(
            CHECK_LOCK_CURRENCY,
            UNKNOWN,
            STATUS_SOURCE_UNAVAILABLE,
            f"uv could not be run: {text}",
            evidence,
        )
    if rc == 0:
        return WorldCheck(
            CHECK_LOCK_CURRENCY,
            CONFORMS,
            STATUS_OK,
            "uv export --locked exit 0: uv.lock is current for pyproject.toml",
            evidence,
        )
    evidence["uv_output"] = text.strip()
    return WorldCheck(
        CHECK_LOCK_CURRENCY,
        VIOLATES,
        STATUS_OK,
        f"uv export --locked exit {rc}: uv could not assert uv.lock unchanged for pyproject.toml, "
        "so the lock is not current. This run is offline, so uv's own explanation (in evidence.uv_output) "
        "may name the unreachable registry rather than the requirement that moved — the exit code is the "
        "verdict, that text is not.",
        evidence,
    )


def _last_meaningful_line(text: str) -> str:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else "(no output)"


# --------------------------------------------------------------------------
# environment origin — which projection the environment was built against
# --------------------------------------------------------------------------

ORIGIN_DEV_CHECKOUT = "dev-checkout"
ORIGIN_RELEASE = "materialized-release"
ORIGIN_UNKNOWN = "unknown"

# The release manifest `tools/release/materialize.ps1` writes beside a
# release's code, read with the rules of `persistence.release_manifest`
# (BL-205): v1 (layout `Gepetto`), or v2 with a `package` from the layout table
# that the release's file listing confirms. A deliberately local copy: Epoptis
# imports neither persistence nor config (P7, PL ruling b), and
# `persistence.state_root` stays the only authority on what a release IS. The
# copy keeps those rules exactly; change both together.
RELEASE_MANIFEST_NAME = "release.json"
RELEASE_LAYOUTS = {"Gepetto": "GEPETTO_", "os_organism": "OS_ORGANISM_"}
# The closed v1 key set, as materialize.ps1 writes it (TestReleaseSyncContractPin).
_RELEASE_KEYS = frozenset(
    {
        "schema_version", "tag", "commit", "source_digest", "tree_digest",
        "lock_digest", "python", "uv_version", "materializer_version", "caddy",
        "venv_digest", "rehearsal", "materialized_at",
    }
)
_RELEASE_SCHEMA_KEYS = {1: _RELEASE_KEYS, 2: _RELEASE_KEYS | {"package"}}
_RELEASE_TEXT_KEYS = ("tag", "commit", "python", "uv_version", "materializer_version")
_RELEASE_DIGEST_KEYS = ("source_digest", "tree_digest", "lock_digest", "venv_digest")
_RELEASE_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_RELEASE_HEX64 = re.compile(r"[0-9a-f]{64}")
_RELEASE_COMMIT = re.compile(r"[0-9a-f]{40}")

# The sync contract of the release manifest. Every release is built by
# materialize.ps1 step 4, `uv sync --frozen --no-dev`, unchanged since the commit
# that introduced manifest v1 (5276ab79); test_world_state pins the materializer
# to it. v2 changes only the layout, not the sync (the contract text keeps the
# v1 wording observer reports carry). These are the uv flags that
# make the projection ask the question that sync answered.
RELEASE_PROJECTION_FLAGS = ("--no-dev",)
# uv's meaning of each projection flag, as the dependency group it excludes.
_FLAG_EXCLUDES = {"--no-dev": "dev"}
RELEASE_SYNC_CONTRACT = "uv sync --frozen --no-dev (tools/release/materialize.ps1 step 4, manifest v1)"


@dataclass(frozen=True)
class EnvironmentOrigin:
    """How the observed environment was made, and the evidence that says so."""

    kind: str
    projection_flags: tuple[str, ...]
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "projection_flags": list(self.projection_flags),
            "reason": self.reason,
            "evidence": dict(self.evidence),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EnvironmentOrigin:
        return cls(data["kind"], tuple(data["projection_flags"]), data["reason"], dict(data.get("evidence") or {}))

    @property
    def excluded_groups(self) -> tuple[str, ...]:
        """Dependency groups the origin's sync contract left out of the environment.

        Read off the same uv flags the projection runs with, so the declarations
        axis and the environment axis cannot disagree about what was synced.
        """
        return tuple(_FLAG_EXCLUDES[flag] for flag in self.projection_flags if flag in _FLAG_EXCLUDES)


def _vcs_marker(root: Path) -> Path | None:
    """The nearest ``.git`` entry (file or directory) at or above ``root``.

    A ``.git`` FILE is how a linked worktree marks itself, so both forms count.
    Filesystem only — no git subprocess runs against an observed root.
    """
    for candidate in (root, *root.parents):
        marker = candidate / ".git"
        if marker.exists():
            return marker
    return None


def _file_digest(path: Path) -> str | None:
    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _release_manifest_problem(data: Any) -> str | None:
    """The first way ``data`` is not an accepted manifest (the rules of
    ``persistence.release_manifest.manifest_problem``), or ``None``."""
    if not isinstance(data, dict):
        return "not a JSON object"
    if "schema_version" not in data:
        return "missing keys ['schema_version']"
    version = data["schema_version"]
    if type(version) is not int or version not in _RELEASE_SCHEMA_KEYS:
        return f"schema_version {version!r}, expected one of {sorted(_RELEASE_SCHEMA_KEYS)}"
    expected = _RELEASE_SCHEMA_KEYS[version]
    missing, extra = sorted(expected - data.keys()), sorted(data.keys() - expected)
    if missing or extra:
        parts = ([f"missing keys {missing}"] if missing else []) + ([f"unknown keys {extra}"] if extra else [])
        return f"schema_version {version}: " + "; ".join(parts)
    for key in _RELEASE_TEXT_KEYS:
        if not isinstance(data[key], str) or not data[key].strip():
            return f"{key} must be a non-empty string, got {data[key]!r}"
    if not _RELEASE_COMMIT.fullmatch(data["commit"]):
        return f"commit must be 40 lowercase hex (the full commit sha), got {data['commit']!r}"
    for key in _RELEASE_DIGEST_KEYS:
        if not isinstance(data[key], str) or not _RELEASE_DIGEST.fullmatch(data[key]):
            return f"{key} must match sha256:<64 lowercase hex>, got {data[key]!r}"
    if type(data["rehearsal"]) is not bool:
        return f"rehearsal must be a boolean, got {data['rehearsal']!r}"
    caddy = data["caddy"]
    if not isinstance(caddy, dict) or set(caddy) != {"version", "sha256"}:
        return f"caddy must be an object with exactly ['sha256', 'version'], got {caddy!r}"
    if not isinstance(caddy["version"], str) or not caddy["version"].strip():
        return f"caddy.version must be a non-empty string, got {caddy['version']!r}"
    if not isinstance(caddy["sha256"], str) or not _RELEASE_HEX64.fullmatch(caddy["sha256"]):
        return f"caddy.sha256 must be 64 lowercase hex, got {caddy['sha256']!r}"
    stamp = data["materialized_at"]
    if not isinstance(stamp, str) or not stamp.strip():
        return f"materialized_at must be an ISO-8601 string, got {stamp!r}"
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return f"materialized_at {stamp!r} is not ISO-8601"
    if version >= 2 and (not isinstance(data["package"], str) or data["package"] not in RELEASE_LAYOUTS):
        return f"package {data['package']!r} is not a known layout, expected one of {sorted(RELEASE_LAYOUTS)}"
    return None


def _release_layout_problem(root: Path, package: str) -> str | None:
    """``None`` when ``root``'s file listing lists ``<package>/__init__.py``
    (``persistence.release_manifest.layout_listing_problem``)."""
    entry = f"{package}/__init__.py"
    try:
        lines = (root / _RELEASE_INVENTORY_NAME).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return f"package {package!r}: {_RELEASE_INVENTORY_NAME} unreadable ({type(exc).__name__})"
    if entry not in {line.split("  ", 1)[1] for line in lines if "  " in line}:
        return f"package {package!r}: {entry} is not listed in {_RELEASE_INVENTORY_NAME}"
    return None


def classify_origin(origin_root: Path, world_root: Path) -> EnvironmentOrigin:
    """Which projection the environment under ``world_root`` was built against.

    ``origin_root`` is the observation target — the root that would carry a
    release's ``release.json`` or a checkout's ``.git``. Four outcomes:

    * ``release.json`` that is an accepted manifest (v1, or v2 whose package
      the release's file listing confirms), no ``.git`` at or above, its
      ``lock_digest`` equal to the observed ``uv.lock``, and the world is the
      root world → materialized release, projected ``--no-dev``. The same for
      the nested Assessment world when the release inventory, matching
      ``tree_digest``, lists its markers and they exist (``_nested_release_world``).
    * a ``.git`` entry and no ``release.json`` → development checkout, default
      groups (the shape every lane is synced with).
    * both markers, a manifest that is not accepted, a ``lock_digest`` naming another
      lock, or a release world the materializer never synced → ``unknown``.
    * neither marker → ``unknown``: nothing evidences how the environment was made.

    Nothing installed is consulted — the population is what the projection is
    compared against, so it cannot also be what selects the projection.
    """
    root = Path(origin_root).resolve()
    world = Path(world_root).resolve()
    manifest = root / RELEASE_MANIFEST_NAME
    vcs = _vcs_marker(root)
    has_manifest = manifest.is_file()
    evidence: dict[str, Any] = {
        "origin_root": str(root),
        "release_manifest": str(manifest) if has_manifest else None,
        "vcs_marker": str(vcs) if vcs else None,
    }

    def unknown(reason: str) -> EnvironmentOrigin:
        return EnvironmentOrigin(ORIGIN_UNKNOWN, (), reason, evidence)

    if not has_manifest:
        if vcs is None:
            return unknown(
                f"neither {RELEASE_MANIFEST_NAME} nor a .git entry at or above {root}: "
                "nothing evidences how this environment was made"
            )
        return EnvironmentOrigin(
            ORIGIN_DEV_CHECKOUT,
            (),
            f"{vcs} and no {RELEASE_MANIFEST_NAME}: a development checkout, synced with its default groups",
            evidence,
        )

    if vcs is not None:
        return unknown(
            f"contradictory: {manifest} marks a release root while {vcs} marks a checkout"
        )
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return unknown(f"{manifest} is unreadable as JSON ({exc})")
    problem = _release_manifest_problem(data)
    if problem is None and data["schema_version"] != 1:
        problem = _release_layout_problem(root, data["package"])
    if problem is not None:
        return unknown(f"{manifest} is not an accepted release manifest: {problem}")
    evidence.update(
        {
            "manifest_schema": data["schema_version"],
            "package": data.get("package", "Gepetto"),
            "tag": data["tag"],
            "materializer_version": data["materializer_version"],
            "rehearsal": data["rehearsal"],
            "lock_digest": data["lock_digest"],
            "sync_contract": RELEASE_SYNC_CONTRACT,
        }
    )
    observed_lock = _file_digest(root / "uv.lock")
    evidence["observed_lock_digest"] = observed_lock
    if observed_lock != data["lock_digest"]:
        return unknown(
            f"contradictory: {RELEASE_MANIFEST_NAME} lock_digest {data['lock_digest']} does not describe "
            f"the uv.lock under {root} ({observed_lock or 'absent'})"
        )
    if world != root:
        return _nested_release_world(root, world, data, evidence, unknown)
    return EnvironmentOrigin(
        ORIGIN_RELEASE,
        RELEASE_PROJECTION_FLAGS,
        f"release {data['tag']} (manifest v{data['schema_version']}, materializer "
        f"{data['materializer_version'][:12]}): synced by {RELEASE_SYNC_CONTRACT}",
        evidence,
    )


# The one nested world a release syncs (materialize.ps1 step 5b, same flags as
# step 4), and the inventory entries that evidence it. They are read from the
# inventory and checked for presence only: verifying the tree is the release
# tools' job, and this reading grants nothing.
_RELEASE_INVENTORY_NAME = "release.files.sha256"
#: The Assessment world below the release's code package; the package is the
#: one that release's manifest states (v1 -> ``Gepetto``, v2 -> ``package``),
#: never this code's own: the observed release may be of the other layout
#: (BL-205 WO-2-E).
_ASSESSMENT_WORLD = ("E3", "assessment")
_ASSESSMENT_MARKERS = ("uv.lock", ".python-version", ".venv/pyvenv.cfg", ".venv/Scripts/python.exe")


def _release_package(data: dict[str, Any]) -> str:
    """The code package an accepted manifest states (v1 -> ``Gepetto``)."""
    return data.get("package", "Gepetto")  # v1's closed key set has no package: layout Gepetto


#: The code package this Reporter runs from. A tree without a release manifest
#: is a checkout, and a checkout carries the package of its own code (BL-205).
OWN_PACKAGE = __name__.split(".", 1)[0]


def observed_package(root: Path) -> str | None:
    """The code package of the tree under ``root``, from its validated layout.

    No ``release.json``: a checkout, :data:`OWN_PACKAGE`. An accepted manifest
    (v1, or v2 whose package the release's file listing confirms; the rules of
    :func:`classify_origin`): the package it states. A manifest that is
    unreadable or not accepted: ``None`` -- the tree states no layout, and every
    package-relative location of it stays unresolved rather than guessed.
    """
    manifest = Path(root) / RELEASE_MANIFEST_NAME
    if not manifest.exists():
        return OWN_PACKAGE
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if _release_manifest_problem(data) is not None:
        return None
    package = _release_package(data)
    if data["schema_version"] != 1 and _release_layout_problem(Path(root), package) is not None:
        return None
    return package


def _nested_release_world(root: Path, world: Path, data: dict[str, Any], evidence: dict[str, Any],
                          unknown: Callable[[str], EnvironmentOrigin]) -> EnvironmentOrigin:
    """A nested world under a valid release root: the Assessment world, when the
    release's own inventory (bound by ``tree_digest``) lists its markers and they exist."""
    assessment = (_release_package(data), *_ASSESSMENT_WORLD)
    if world != root.joinpath(*assessment):
        return unknown(
            f"{RELEASE_MANIFEST_NAME} evidences only the root environment ({RELEASE_SYNC_CONTRACT}); "
            f"no release evidence states how an environment under {world} was made"
        )
    inventory = root / _RELEASE_INVENTORY_NAME
    try:
        raw = inventory.read_bytes()
        lines = raw.decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return unknown(f"the release inventory {inventory} is missing or unreadable ({type(exc).__name__}); "
                       "nothing evidences the Assessment environment")
    observed = "sha256:" + hashlib.sha256(raw).hexdigest()
    evidence["observed_tree_digest"] = observed
    if observed != data["tree_digest"]:
        return unknown(f"contradictory: the release inventory digest {observed} differs from "
                       f"{RELEASE_MANIFEST_NAME} tree_digest {data['tree_digest']}")
    listed = {line.split("  ", 1)[1] for line in lines if "  " in line}
    markers = ["/".join((*assessment, marker)) for marker in _ASSESSMENT_MARKERS]
    unlisted = [marker for marker in markers if marker not in listed]
    absent = [marker for marker in markers if not (root / marker).is_file()]
    if unlisted and set(unlisted) <= set(absent):
        return unknown(f"the Assessment venv is missing from this release: {unlisted} neither in "
                       f"{_RELEASE_INVENTORY_NAME} nor present (a release materialized without the Assessment environment)")
    if unlisted:
        return unknown(f"Assessment markers not listed in {_RELEASE_INVENTORY_NAME}: {unlisted}")
    if absent:
        return unknown(f"Assessment markers listed in {_RELEASE_INVENTORY_NAME} but missing on disk: {absent}")
    evidence.update({"tree_digest": data["tree_digest"], "inventory_entries": len(listed),
                     "assessment_markers": markers})
    return EnvironmentOrigin(
        ORIGIN_RELEASE,
        RELEASE_PROJECTION_FLAGS,
        f"release {data['tag']} (manifest v{data['schema_version']}, materializer "
        f"{data['materializer_version'][:12]}): Assessment environment "
        f"synced --no-dev beside the root (materialize.ps1 step 5b), listed in its tree_digest-bound inventory",
        evidence,
    )


def unknown_origin_environment(origin: EnvironmentOrigin) -> WorldCheck:
    """The environment check when no projection can honestly be chosen."""
    return WorldCheck(
        CHECK_ENVIRONMENT,
        UNKNOWN,
        STATUS_SOURCE_UNAVAILABLE,
        f"no expected set: the environment's origin is not evidenced — {origin.reason}",
        {"environment_origin": origin.to_dict()},
    )


# --------------------------------------------------------------------------
# check 2 — environment against the uv-native projection
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Projection:
    packages: dict[str, str]
    groups: list[str]
    schema: str | None
    command: list[str]
    error: str | None = None
    failure_kind: str | None = None
    duplicates: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TreePayload:
    """uv's own tree document for one world, or why there is none."""

    document: dict[str, Any] | None
    command: list[str]
    error: str | None = None
    failure_kind: str | None = None


def read_tree_payload(world_root: Path, python: Path | None, group_flags: tuple[str, ...] = ()) -> TreePayload:
    """Run the guarded ``uv tree`` once and return its document unprojected.

    Shared by the flat projection below and by ``package_links``, which needs
    the edges that projection drops.
    """
    argv = _base_argv("tree", world_root, python, "--frozen") + [
        *group_flags,
        "--preview-features",
        "json-output",
        "--format",
        "json",
    ]
    ran, text, rc = run_uv(argv)
    if not ran or rc != 0:
        return TreePayload(None, argv, _last_meaningful_line(text), STATUS_SOURCE_UNAVAILABLE)
    try:
        return TreePayload(extract_tree_json(text), argv)
    except ValueError as exc:
        return TreePayload(None, argv, f"uv tree JSON unreadable: {exc}", STATUS_PARSE_FAILED)


def project_expected(
    world_root: Path, python: Path | None, group_flags: tuple[str, ...] = ()
) -> Projection:
    """uv's own projection of the frozen lock for this world.

    ``uv tree`` walks the locked resolution with the target interpreter's marker
    environment applied — a package locked only for Linux, or only for PyPy, is
    simply not in the answer — and it includes the world's default dependency
    groups, less whatever ``group_flags`` removes: the origin's sync contract
    (``--no-dev`` for a materialized release), passed to uv rather than applied
    here, so uv stays the only resolver. The JSON form is used because the text form is a rendering, and
    parsing a rendering to recover data uv already has is how a second, worse
    resolver gets written by accident.

    The JSON schema is uv-declared experimental. Its version is carried into the
    report rather than assumed, so a silent schema change surfaces as a stated
    fact instead of as a wrong package set.
    """
    tree = read_tree_payload(world_root, python, group_flags)
    payload, argv = tree.document, tree.command
    if payload is None:
        return Projection({}, [], None, argv, error=tree.error, failure_kind=tree.failure_kind)

    try:
        resolution = payload["resolution"]
        roots = payload.get("roots", [])
        schema = (payload.get("schema") or {}).get("version")
    except (KeyError, TypeError, AttributeError) as exc:
        return Projection({}, [], None, argv, error=f"uv tree JSON shape unexpected: {exc}", failure_kind=STATUS_PARSE_FAILED)

    packages: dict[str, str] = {}
    duplicates: list[str] = []
    for node in resolution.values():
        if not isinstance(node, dict):
            continue
        name, version = node.get("name"), node.get("version")
        source = node.get("source")
        if not name or not version:
            continue
        # `virtual` is the project itself and its per-group pseudo-packages.
        # They are declaration structure, not installable content, and counting
        # them would report the project as missing from its own environment.
        if isinstance(source, dict) and "virtual" in source:
            continue
        key = canonicalize_name(name)
        # Extras produce several nodes for one distribution (`pkg` and
        # `pkg[extra]`). They collapse to one installed distribution, so they
        # collapse here too — but a genuine version disagreement must not.
        if key in packages and not versions_equal(packages[key], version):
            duplicates.append(f"{key}: {packages[key]} and {version}")
        packages[key] = version

    groups: list[str] = []
    for root in roots:
        head = str(root.get("id", "")).split("==", 1)[0]
        if ":" in head:
            group = head.split(":", 1)[1]
            if group and group not in groups:
                groups.append(group)
    return Projection(packages, sorted(groups), schema, argv, duplicates=duplicates)


def extract_tree_json(text: str) -> dict[str, Any]:
    """Pull uv's JSON document out of merged stdout and stderr.

    uv writes interpreter discovery to stderr and the document to stdout, and
    :func:`run_argv` merges the two streams — so the chatter can land before the
    document, after it, or both, and which one happens is not stable between
    runs. Slicing from the first ``{`` handles a preamble and nothing else; the
    device-agent world produced a *trailing* line and turned a healthy
    observation into ``parse-failed``.

    So each ``{`` is tried in turn and the first one that decodes into a
    document carrying ``resolution`` wins. Requiring that key is what keeps a
    stray brace inside an error message from being mistaken for the answer.
    """
    decoder = json.JSONDecoder()
    index = text.find("{")
    while index >= 0:
        try:
            payload, _end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and "resolution" in payload:
            return payload
        index = text.find("{", index + 1)
    raise ValueError("no uv tree document (an object carrying 'resolution') in uv output")


@dataclass(frozen=True)
class SetComparison:
    match: list[dict[str, str]]
    mismatch: list[dict[str, str]]
    missing: list[dict[str, str]]
    extraneous: list[dict[str, str]]

    @property
    def diverges(self) -> bool:
        return bool(self.mismatch or self.missing or self.extraneous)


def compare_populations(expected: dict[str, str], installed: dict[str, str]) -> SetComparison:
    """The four-way set comparison, with nothing dropped.

    ``expected ∩ installed`` splits into match and mismatch, ``expected −
    installed`` is missing, and ``installed − expected`` is extraneous.
    Extraneous is the one that is easy to leave out because it is usually
    harmless — and it is the exact shape a half-completed reconciliation leaves
    behind, so it is reported like the others.
    """
    both = sorted(set(expected) & set(installed))
    match = [{"name": n, "version": installed[n]} for n in both if versions_equal(expected[n], installed[n])]
    mismatch = [
        {"name": n, "expected": expected[n], "installed": installed[n]}
        for n in both
        if not versions_equal(expected[n], installed[n])
    ]
    missing = [{"name": n, "expected": expected[n]} for n in sorted(set(expected) - set(installed))]
    extraneous = [{"name": n, "installed": installed[n]} for n in sorted(set(installed) - set(expected))]
    return SetComparison(match, mismatch, missing, extraneous)


def check_environment(
    world_root: Path, venv_dir: Path, projection: Projection, origin: EnvironmentOrigin | None = None
) -> WorldCheck:
    evidence: dict[str, Any] = {
        "environment_origin": origin.to_dict() if origin else None,
        "projection_command": projection.command,
        "projection_groups": projection.groups,
        "projection_schema": projection.schema,
        "site_packages": None,
        "expected_count": len(projection.packages),
        "installed_count": 0,
        "match": [],
        "mismatch": [],
        "missing": [],
        "extraneous": [],
    }
    if projection.error is not None:
        evidence["projection_error"] = projection.error
        return WorldCheck(
            CHECK_ENVIRONMENT,
            UNKNOWN,
            projection.failure_kind or STATUS_SOURCE_UNAVAILABLE,
            f"no expected set: {projection.error}",
            evidence,
        )

    packages_dir = site_packages(venv_dir)
    if packages_dir is None:
        return WorldCheck(
            CHECK_ENVIRONMENT,
            UNKNOWN,
            STATUS_SOURCE_UNAVAILABLE,
            f"no site-packages under {venv_dir}: it has no environment to compare against",
            evidence,
        )

    installed = installed_distributions(packages_dir)
    comparison = compare_populations(projection.packages, installed)
    evidence.update(
        {
            "site_packages": str(packages_dir),
            "installed_count": len(installed),
            "match": comparison.match,
            "mismatch": comparison.mismatch,
            "missing": comparison.missing,
            "extraneous": comparison.extraneous,
        }
    )
    if projection.duplicates:
        evidence["projection_duplicates"] = projection.duplicates

    groups = ", ".join(projection.groups) or "(none)"
    origin_note = f" (origin {origin.kind})" if origin is not None else ""
    if not comparison.diverges:
        return WorldCheck(
            CHECK_ENVIRONMENT,
            CONFORMS,
            STATUS_OK,
            f"{len(comparison.match)}/{len(projection.packages)} packages match the frozen-lock projection "
            f"for groups [{groups}]{origin_note}; nothing missing, nothing extraneous",
            evidence,
        )
    return WorldCheck(
        CHECK_ENVIRONMENT,
        VIOLATES,
        STATUS_OK,
        f"projection for groups [{groups}]{origin_note} expects {len(projection.packages)}, "
        f"environment has {len(installed)}: "
        f"{len(comparison.mismatch)} mismatched, {len(comparison.missing)} missing, "
        f"{len(comparison.extraneous)} extraneous",
        evidence,
    )


# --------------------------------------------------------------------------
# check 3 — interpreter conformity
# --------------------------------------------------------------------------

_PYVENV_VERSION = re.compile(r"^(?:version_info|version)\s*=\s*(\d+\.\d+(?:\.\d+)?)", re.MULTILINE)


def read_pyvenv_version(venv_dir: Path) -> str | None:
    try:
        text = (venv_dir / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return None
    match = _PYVENV_VERSION.search(text)
    return match.group(1) if match else None


def read_pin(world_root: Path) -> str | None:
    try:
        text = (world_root / ".python-version").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def executed_interpreter_version(python: Path) -> tuple[str | None, str]:
    """Ask the interpreter itself. Nothing else can answer this question."""
    ran, text, rc = run_argv(
        [str(python), "-c", "import platform;print(platform.python_version())"],
        timeout=120,
        envelope=observed_envelope(),
    )
    if not ran or rc != 0:
        return None, _last_meaningful_line(text)
    match = re.search(r"(\d+\.\d+\.\d+\S*)", text)
    if not match:
        return None, f"unreadable interpreter version output: {text.strip()!r}"
    return match.group(1), "ok"


def check_interpreter_conformity(world_root: Path, venv_dir: Path, python: Path | None) -> WorldCheck:
    """``.python-version`` against the interpreter that actually runs the world.

    Two witnesses are read and both are reported. The executed interpreter is
    the observation — it is what code in this world will actually run under.
    ``pyvenv.cfg`` records what the environment was *created* with, which is a
    different fact and can legitimately fall behind after an in-place upgrade of
    the base interpreter. When the two disagree, neither is corrected in favour
    of the other: the disagreement is a finding in its own right, because it
    means a file the environment publishes about itself is now wrong.
    """
    pin = read_pin(world_root)
    cfg_version = read_pyvenv_version(venv_dir)
    evidence: dict[str, Any] = {
        "declared_pin": pin,
        "declared_pin_source": str(world_root / ".python-version"),
        "environment_interpreter": None,
        "environment_interpreter_source": str(python) if python else None,
        "pyvenv_cfg_version": cfg_version,
        "pyvenv_cfg_source": str(venv_dir / "pyvenv.cfg"),
        "corroboration": CORROBORATION_UNAVAILABLE,
        "contradiction": None,
    }

    if python is None:
        return WorldCheck(
            CHECK_INTERPRETER,
            UNKNOWN,
            STATUS_SOURCE_UNAVAILABLE,
            f"no interpreter under {venv_dir}: the environment cannot be asked what it runs",
            evidence,
        )

    running, note = executed_interpreter_version(python)
    evidence["environment_interpreter"] = running
    if running is None:
        return WorldCheck(
            CHECK_INTERPRETER,
            UNKNOWN,
            STATUS_PARSE_FAILED if "unreadable" in note else STATUS_SOURCE_UNAVAILABLE,
            f"the environment's interpreter could not report its version: {note}",
            evidence,
        )

    if cfg_version is None:
        evidence["corroboration"] = CORROBORATION_UNAVAILABLE
    elif pin_satisfied(cfg_version, running) or versions_equal(cfg_version, running):
        evidence["corroboration"] = CORROBORATION_AGREES
    else:
        evidence["corroboration"] = CORROBORATION_CONTRADICTED
        evidence["contradiction"] = (
            f"pyvenv.cfg records {cfg_version} but the environment's interpreter runs {running}; "
            "the environment was created with one interpreter and its base has moved since"
        )

    if pin is None:
        return WorldCheck(
            CHECK_INTERPRETER,
            UNKNOWN,
            STATUS_SOURCE_UNAVAILABLE,
            f"no .python-version in {world_root}: nothing declares what this environment's interpreter should be",
            evidence,
        )

    satisfied = pin_satisfied(pin, running)
    if satisfied is None:
        return WorldCheck(
            CHECK_INTERPRETER,
            UNKNOWN,
            STATUS_PARSE_FAILED,
            f"pin {pin!r} or interpreter {running!r} is not a readable version",
            evidence,
        )
    if satisfied:
        detail = f".python-version pins {pin}; the environment's interpreter runs {running}"
    else:
        detail = f".python-version pins {pin} but the environment's interpreter runs {running}"
    if evidence["contradiction"]:
        detail = f"{detail}. Corroboration contradicted: {evidence['contradiction']}"
    return WorldCheck(
        CHECK_INTERPRETER,
        CONFORMS if satisfied else VIOLATES,
        STATUS_OK,
        detail,
        evidence,
    )


# --------------------------------------------------------------------------
# the observer
# --------------------------------------------------------------------------


class UvWorldObserver:
    """Takes all three observations for one world.

    ``origin_root`` is the observation target whose ``release.json`` / ``.git``
    evidence selects the projection (:func:`classify_origin`); without one, the
    world root is its own origin root.
    """

    def __init__(self, origin_root: Path | None = None) -> None:
        self.origin_root = origin_root

    def observe(self, world_id: str, world_root: Path) -> WorldState:
        venv_dir = world_root / ".venv"
        python = venv_python(venv_dir)

        if not world_root.is_dir():
            reason = f"project root does not exist: {world_root}"
            absent = lambda check: WorldCheck(  # noqa: E731 - three identical degradations, one shape
                check,
                UNKNOWN,
                STATUS_SOURCE_UNAVAILABLE,
                reason,
            )
            return WorldState(
                world_id=world_id,
                world_root=str(world_root),
                world_root_exists=False,
                venv_python=None,
                projection_command=[],
                projection_groups=[],
                projection_schema=None,
                lock_currency=absent(CHECK_LOCK_CURRENCY),
                environment=absent(CHECK_ENVIRONMENT),
                interpreter_conformity=absent(CHECK_INTERPRETER),
                # Nothing on disk to classify: unknown, and why (F205-30).
                environment_origin=EnvironmentOrigin(ORIGIN_UNKNOWN, (), reason).to_dict(),
            )

        origin = classify_origin(self.origin_root if self.origin_root is not None else world_root, world_root)
        lock = check_lock_currency(world_root, python)
        # The projection is taken from the FROZEN lock whatever the currency
        # verdict was. A stale lock is still the lock the environment was built
        # from, so it is still the honest expectation to compare against — and
        # skipping the comparison would let one bad check hide two others.
        # An unevidenced origin is the one case with no projection: any group
        # set chosen without evidence would be a guess dressed as an expectation.
        projection: Projection | None = None
        if origin.kind == ORIGIN_UNKNOWN:
            environment = unknown_origin_environment(origin)
        else:
            projection = project_expected(world_root, python, origin.projection_flags)
            environment = check_environment(world_root, venv_dir, projection, origin)
        interpreter = check_interpreter_conformity(world_root, venv_dir, python)

        return WorldState(
            world_id=world_id,
            world_root=str(world_root),
            world_root_exists=True,
            venv_python=str(python) if python else None,
            projection_command=projection.command if projection else [],
            projection_groups=projection.groups if projection else [],
            projection_schema=projection.schema if projection else None,
            lock_currency=lock,
            environment=environment,
            interpreter_conformity=interpreter,
            environment_origin=origin.to_dict(),
        )


class NullWorldObserver:
    """Declines to observe, and says so in every check.

    Used by the offline unit suite, which must not spawn uv at all. It produces
    three honest unknowns rather than three silent conformances, so a test that
    forgets to install the real observer cannot pass by accident.
    """

    REASON = "environment observation was not performed on this run"

    def observe(self, world_id: str, world_root: Path) -> WorldState:
        skipped = lambda check: WorldCheck(  # noqa: E731
            check, UNKNOWN, STATUS_SOURCE_UNAVAILABLE, self.REASON
        )
        return WorldState(
            world_id=world_id,
            world_root=str(world_root),
            world_root_exists=Path(world_root).is_dir(),
            venv_python=None,
            projection_command=[],
            projection_groups=[],
            projection_schema=None,
            lock_currency=skipped(CHECK_LOCK_CURRENCY),
            environment=skipped(CHECK_ENVIRONMENT),
            interpreter_conformity=skipped(CHECK_INTERPRETER),
        )
