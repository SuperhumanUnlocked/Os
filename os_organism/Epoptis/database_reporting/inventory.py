"""Inventory and identity of the own instance's databases (BL-194 AP B1-1).

``take_inventory(environment_id, machine_config=...)`` answers, for the
instance whose code is running:

* the *target binding* -- environment id, source root and source identity,
  state root, release id and store generation id where they exist;
* one *subject* per store the persistence registry declares
  (``db_registry.DEFAULT_DB_REGISTRY``), with its owner, engine, canonical
  path, physical file identity when present, declaration identity and
  applicability;
* every other database candidate found by a bounded, non-recursive
  discovery, the exclusions applied (each with its reason), the deviations
  found and the coverage limits.

What is expected comes from ``db_registry`` and ``state_root`` only; this
module keeps no list of roles, owners or paths of its own. Physical identity
is ``os.lstat`` metadata: no database is opened (no ``sqlite3`` connection),
no database byte is read, and nothing is written anywhere. The only process
started is ``git`` in a development tree, read-only (``--no-optional-locks``),
for the source identity.

Refusals (``InventoryRefused``) come before any directory of the state root is
listed: an environment id the machine file does not bind to this code's root,
a foreign or aliased root, a reparse point on a directory the discovery would
list, an inactive release, a frozen or incomplete store generation. A
persistence seam that cannot be imported or resolved is an
``InventoryFailure`` -- never an empty or conforming inventory.

``verify_binding(inventory)`` re-applies the same binding checks to an issued
inventory, for the acquisition and the backup evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
import weakref
from dataclasses import dataclass, fields, is_dataclass
from enum import Enum, StrEnum
from pathlib import Path
from typing import Any, Mapping, Optional

#: The engine of every store the persistence framework manages: ``_db`` opens
#: each one with ``sqlite3``. A candidate the registry does not declare gets no
#: engine: it is never opened, so its engine is not asserted.
ENGINE_SQLITE = "sqlite"
#: File suffixes that make an entry a database candidate (case-insensitive).
DATABASE_SUFFIXES: tuple[str, ...] = (".db", ".sqlite", ".sqlite3")

_REPARSE_POINT = 0x400                      # FILE_ATTRIBUTE_REPARSE_POINT
_GIT_TIMEOUT_S = 60
_SOURCE_SCHEME = b"gepetto.database-reporting.source/1\n"
_DECLARATION_SCHEME = "gepetto.database-reporting.declaration/1"


# ==========================================================================
# Vocabulary
# ==========================================================================


class TargetKind(StrEnum):
    PRODUCTION = "production"          # the active release (production_identity)
    DEVELOPMENT = "development"        # a development checkout (dev_checkout_refusal is None)


class Classification(StrEnum):
    EXPECTED_PRESENT = "expected_present"
    EXPECTED_MISSING = "expected_missing"
    UNKNOWN = "unknown"                # unreadable, unbound or not a regular file
    UNDECLARED = "undeclared"          # a candidate no DbSpec declares


class Applicability(StrEnum):
    BOOT_GATED = "boot_gated"          # DbSpec.boot_gate: the boot waits on it
    ON_DEMAND = "on_demand"            # boot_gate=False: created on first use


class ExclusionReason(StrEnum):
    BASE_STORE_ADJUNCT = "base_store_adjunct"          # store_generation.is_base_store
    GENERATION_RECORD = "generation_record"            # generation.json
    INACTIVE_GENERATION = "inactive_generation"        # another generation, or none is active
    INACTIVE_BASE_STORE = "inactive_base_store"        # base role dir while a generation is active
    SUBDIRECTORY_NOT_SCANNED = "subdirectory_not_scanned"
    NOT_A_DATABASE = "not_a_database"                  # no database suffix


class DeviationCode(StrEnum):
    UNDECLARED_DATABASE = "undeclared_database"
    REPARSE_POINT = "reparse_point"                    # never followed
    UNREADABLE = "unreadable"
    UNEXPECTED_TYPE = "unexpected_type"                # a directory where a file belongs, or the reverse
    ALIAS = "alias"                                    # two candidates, one physical file
    ROLE_CONFLICT = "role_conflict"                    # one physical file, two declared roles
    IDENTITY_CONFLICT = "identity_conflict"            # one file id, differing size or mtime
    GENERATION_STORE_MISSING = "generation_store_missing"  # a COMPLETE generation lacks a store file


class RefusalCode(StrEnum):
    MACHINE_CONFIG = "MACHINE_CONFIG"
    UNKNOWN_ENVIRONMENT = "UNKNOWN_ENVIRONMENT"
    FOREIGN_ROOT = "FOREIGN_ROOT"
    ALIAS = "ALIAS"
    REPARSE_ESCAPE = "REPARSE_ESCAPE"
    RELEASE_MANIFEST = "RELEASE_MANIFEST"
    NOT_ACTIVE_RELEASE = "NOT_ACTIVE_RELEASE"
    NOT_A_CHECKOUT = "NOT_A_CHECKOUT"
    STATE_ROOT_UNBOUND = "STATE_ROOT_UNBOUND"
    FOREIGN_STATE_ROOT = "FOREIGN_STATE_ROOT"
    PRODUCTIVE_STATE = "PRODUCTIVE_STATE"
    PRODUCTIVE_MARKER_INVALID = "PRODUCTIVE_MARKER_INVALID"
    GENERATION_FROZEN = "GENERATION_FROZEN"
    GENERATION_INCOMPLETE = "GENERATION_INCOMPLETE"
    DECLARED_PATH_FOREIGN = "DECLARED_PATH_FOREIGN"
    SOURCE_UNIDENTIFIED = "SOURCE_UNIDENTIFIED"
    #: ``verify_binding``: every check passes, but they bind another target
    #: than the inventory names (or the inventory is not one this process issued).
    BINDING_CHANGED = "BINDING_CHANGED"


class InventoryRefused(RuntimeError):
    """The own instance cannot be bound: nothing of its state was listed.

    ``roles``: the stores the refusal concerns, set only by ``verify_binding``
    when nothing but those stores' declared paths changed; ``None`` concerns
    every store.
    """

    def __init__(self, code: RefusalCode, detail: str, roles: Optional[frozenset[str]] = None) -> None:
        super().__init__(f"{code.value}: {detail}")
        self.code = code
        self.detail = detail
        self.roles = roles


class InventoryFailure(RuntimeError):
    """The persistence seam is unavailable: there is no inventory at all."""


# ==========================================================================
# Result shapes
# ==========================================================================


@dataclass(frozen=True)
class SourceIdentity:
    """Who the running code is.

    A release (``kind`` "release"): its manifest's commit, tag and digests;
    ``content_digest`` is the manifest's ``tree_digest`` and ``dirty`` is
    ``None``. A development tree (``kind`` "development"): ``commit`` is HEAD,
    ``dirty`` whether the tree differs from it, and ``content_digest`` binds
    the exact content -- HEAD, the full binary diff of the tree against HEAD
    and every untracked, non-ignored file's sha256 -- never a clean HEAD the
    tree does not have.
    """

    kind: str
    commit: str
    content_digest: str
    dirty: Optional[bool] = None
    tag: Optional[str] = None
    source_digest: Optional[str] = None
    tree_digest: Optional[str] = None
    lock_digest: Optional[str] = None


@dataclass(frozen=True)
class TargetBinding:
    environment_id: str
    kind: TargetKind
    source_root: Path
    source: SourceIdentity
    state_root: Path
    #: The store area the subjects live in: the own generation directory, or
    #: the state root itself.
    active_store_root: Path
    release_id: Optional[str]
    generation_id: Optional[str]
    productive_marker: Optional[Path]


@dataclass(frozen=True)
class PhysicalIdentity:
    """``os.lstat`` of the file: volume serial and file index identify it."""

    volume: int
    file_id: int
    size: int
    modified_ns: int
    links: int


@dataclass(frozen=True)
class DeclarationIdentity:
    """What the registry declares for a store, and a digest of it.

    Code-relative paths are relative to the checkout that holds
    ``os_organism/persistence``. ``expected_version`` is the highest migration on
    disk (``db_registry.expected_version``, a directory listing); ``problem``
    says why it could not be read.
    """

    name: str
    db_role: str
    schema_owner: str
    boot_gate: bool
    expected_version: Optional[int]
    migrations_dir: Optional[str]
    seeds_dir: Optional[str]
    manifest_path: Optional[str]
    baseline_path: Optional[str]
    digest: str
    problem: Optional[str] = None


@dataclass(frozen=True)
class Subject:
    role: Optional[str]
    owner: Optional[str]
    engine: Optional[str]
    canonical_path: Path
    classification: Classification
    physical: Optional[PhysicalIdentity]
    declaration: Optional[DeclarationIdentity]
    applicability: Optional[Applicability]
    aliases: tuple[Path, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class Exclusion:
    path: Path
    reason: ExclusionReason
    detail: str


@dataclass(frozen=True)
class Deviation:
    code: DeviationCode
    paths: tuple[Path, ...]
    detail: str


@dataclass(frozen=True)
class Coverage:
    scanned: tuple[Path, ...]
    suffixes: tuple[str, ...]
    limits: tuple[str, ...]


@dataclass(frozen=True)
class Inventory:
    binding: TargetBinding
    subjects: tuple[Subject, ...]
    exclusions: tuple[Exclusion, ...]
    deviations: tuple[Deviation, ...]
    coverage: Coverage

    def to_dict(self) -> dict[str, Any]:
        """JSON-ready: paths as strings, enums as their values."""
        return _plain(self)


def _plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    return value


# ==========================================================================
# Entry point
# ==========================================================================


def take_inventory(environment_id: str, *, machine_config: str | Path) -> Inventory:
    """The inventory of the own instance, bound as ``environment_id``.

    ``machine_config`` is the machine file whose ``roots`` object binds
    environment ids to roots (the Observer's ``observer.local.json``). Raises
    ``InventoryRefused`` or ``InventoryFailure`` (module docstring).
    """
    seam = _Seam.load()
    roots = environment_roots(machine_config)
    plan = _bind(environment_id, roots, seam)
    result = _discover(plan, seam)
    _ISSUED[id(result)] = result
    _MACHINE[id(result)] = Path(machine_config)
    weakref.finalize(result, _MACHINE.pop, id(result), None)
    return result


# Inventories this process produced through ``take_inventory``. The
# acquisition seam opens only subjects of one of these, so no caller-built
# Inventory (or path) reaches a database.
_ISSUED: "weakref.WeakValueDictionary[int, Inventory]" = weakref.WeakValueDictionary()
# The machine file each one was bound from, for ``verify_binding``.
_MACHINE: dict[int, Path] = {}


def issued(inventory: object) -> bool:
    """True iff ``inventory`` is one ``take_inventory`` returned in this process."""
    # By identity: an equal, separately built Inventory is not issued.
    return isinstance(inventory, Inventory) and _ISSUED.get(id(inventory)) is inventory


def verify_binding(inventory: Inventory) -> None:
    """Re-apply ``take_inventory``'s binding checks to an issued inventory.

    The same code path as the inventory itself (``_checked``): the machine
    file it was bound from is read again, and own root, active release, state
    root, productive marker, store generation, freeze record, COMPLETE record
    and every declared store path are checked again. Returns ``None`` iff all
    still pass and still bind what ``inventory`` names. Raises the
    ``InventoryRefused`` of the check that now refuses, ``BINDING_CHANGED``
    when they pass but bind something else (with ``roles`` when only those
    stores' declared paths changed), or ``InventoryFailure``. Lists no
    state directory and reads no database. The development source content
    (``SourceIdentity.content_digest``) is not recomputed: it is the code's
    identity, not part of the binding; a release's manifest identity is.
    """
    machine = _MACHINE.get(id(inventory)) if issued(inventory) else None
    if machine is None:
        raise InventoryRefused(RefusalCode.BINDING_CHANGED, "not an inventory take_inventory issued")
    binding = inventory.binding
    seam = _Seam.load()
    checked = _checked(binding.environment_id, environment_roots(machine), seam)
    changed = [
        name for name, then, now in (
            ("kind", binding.kind, checked.kind),
            ("source root", _key(binding.source_root), _key(checked.own)),
            ("state root", _key(binding.state_root), _key(checked.state)),
            ("active store root", _key(binding.active_store_root), _key(checked.active)),
            ("release", binding.release_id, checked.release.root.name if checked.release is not None else None),
            ("generation", binding.generation_id, checked.generation),
            ("productive marker", binding.productive_marker and _key(binding.productive_marker),
             checked.marker and _key(checked.marker.path)),
        ) if then != now
    ]
    if checked.release is not None and _release_source(checked.release) != binding.source:
        changed.append("release manifest identity")
    named = {s.role: _key(s.canonical_path) for s in inventory.subjects
             if s.declaration is not None and s.classification is not Classification.UNDECLARED}
    moved = [item.spec.db_role for item in checked.expected
             if item.spec is not None and named.get(item.spec.db_role) != _key(item.spec.db_path)]
    if changed or moved:
        raise InventoryRefused(
            RefusalCode.BINDING_CHANGED,
            f"{binding.environment_id!r} no longer binds what the inventory names: "
            + ", ".join(changed + [f"declared path of {role}" for role in moved]),
            roles=None if changed else frozenset(moved),
        )


def environment_roots(machine_config: str | Path) -> dict[str, Path]:
    """The machine file's ``roots``: environment id -> root. Only that key is read.

    A ``null`` root is an environment that does not exist on this machine, as
    the Observer's configuration (its launcher passes that file) declares it:
    it is left out, so binding it is ``UNKNOWN_ENVIRONMENT``.
    """
    path = Path(machine_config)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise InventoryRefused(RefusalCode.MACHINE_CONFIG, f"{path} is unreadable ({error})") from error
    roots = data.get("roots") if isinstance(data, dict) else None
    if (not isinstance(roots, dict) or not roots
            or not all(isinstance(k, str) and k and (v is None or (isinstance(v, str) and v))
                       for k, v in roots.items())):
        raise InventoryRefused(
            RefusalCode.MACHINE_CONFIG,
            f"{path}: 'roots' must be a non-empty object of environment id -> root path or null",
        )
    return {key: Path(value) for key, value in roots.items() if value is not None}


# ==========================================================================
# The persistence seam
# ==========================================================================


@dataclass(frozen=True)
class _Seam:
    state_root: Any
    db_registry: Any
    store_generation: Any

    @classmethod
    def load(cls) -> "_Seam":
        try:
            from os_organism.persistence import (
                db_registry,
                state_root,
                store_generation,
            )
        except Exception as error:
            raise InventoryFailure(
                f"the persistence seam could not be imported ({type(error).__name__}: {error}); "
                "no inventory is produced"
            ) from error
        return cls(state_root=state_root, db_registry=db_registry, store_generation=store_generation)


# ==========================================================================
# Binding: every refusal happens here, before any state directory is listed
# ==========================================================================


@dataclass(frozen=True)
class _Expected:
    role: str
    spec: Any                       # DbSpec, or None when unbound
    problem: Optional[str]          # why the spec could not be resolved


@dataclass(frozen=True)
class _Checked:
    """What the binding checks established, before the source is identified."""

    kind: TargetKind
    own: Path
    state: Path
    active: Path
    release: Any                    # ReleaseIdentity, or None in a development tree
    generation: Optional[str]
    marker: Any                     # ProductiveMarker, or None
    expected: tuple[_Expected, ...]
    generations_dir: Optional[Path]


@dataclass(frozen=True)
class _Plan:
    binding: TargetBinding
    expected: tuple[_Expected, ...]
    generations_dir: Optional[Path]  # listed only when a generation is active


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _below(path: str | Path, root: str | Path) -> Optional[list[str]]:
    """The components of ``path`` below ``root`` (case-insensitive), or ``None``."""
    text, base = os.path.abspath(path), os.path.abspath(root)
    if os.path.normcase(text) == os.path.normcase(base):
        return []
    prefix = base if base.endswith(os.sep) else base + os.sep
    if not os.path.normcase(text).startswith(os.path.normcase(prefix)):
        return None
    return text[len(prefix):].split(os.sep)


def _is_reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT) or stat.S_ISLNK(info.st_mode)


def _bind(environment_id: str, roots: Mapping[str, Path], seam: _Seam) -> _Plan:
    checked = _checked(environment_id, roots, seam)
    release, marker = checked.release, checked.marker
    source = _release_source(release) if release is not None else _development_source(checked.own)
    binding = TargetBinding(
        environment_id=environment_id,
        kind=checked.kind,
        source_root=checked.own,
        source=source,
        state_root=checked.state,
        active_store_root=checked.active,
        release_id=release.root.name if release is not None else None,
        generation_id=checked.generation,
        productive_marker=marker.path if marker is not None else None,
    )
    return _Plan(binding=binding, expected=checked.expected, generations_dir=checked.generations_dir)


def _checked(environment_id: str, roots: Mapping[str, Path], seam: _Seam) -> _Checked:
    """Every binding check (``take_inventory`` and ``verify_binding`` alike)."""
    sr, generations = seam.state_root, seam.store_generation
    own = Path(sr.release_manifest_path().parent)          # resolved code root

    if environment_id not in roots:
        raise InventoryRefused(
            RefusalCode.UNKNOWN_ENVIRONMENT,
            f"{environment_id!r} is not bound by the machine file (known: {sorted(roots)})",
        )
    bound = roots[environment_id]
    if not bound.is_absolute():
        raise InventoryRefused(RefusalCode.FOREIGN_ROOT, f"{environment_id!r} is bound to a relative path {bound}")
    try:
        bound_real = bound.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise InventoryRefused(
            RefusalCode.FOREIGN_ROOT, f"{environment_id!r} is bound to {bound}, which does not resolve ({error})",
        ) from error
    if _key(bound_real) != _key(own):
        raise InventoryRefused(
            RefusalCode.FOREIGN_ROOT,
            f"{environment_id!r} is bound to {bound} ({bound_real}), not to this code's root {own}",
        )

    try:
        release = sr.release_identity()
    except sr.ReleaseManifestError as error:
        raise InventoryRefused(RefusalCode.RELEASE_MANIFEST, str(error)) from error
    if release is not None:
        kind = TargetKind.PRODUCTION
        if sr.production_identity() is None:
            raise InventoryRefused(
                RefusalCode.NOT_ACTIVE_RELEASE,
                f"{own} carries a release manifest but is not the active production release",
            )
    else:
        kind = TargetKind.DEVELOPMENT
        why = sr.dev_checkout_refusal()
        if why is not None:
            raise InventoryRefused(RefusalCode.NOT_A_CHECKOUT, why)
        # A release is bound through its ``current`` pointer by design; a
        # development tree is bound by its own spelling, never through a link.
        if _key(bound) != _key(bound_real):
            raise InventoryRefused(
                RefusalCode.ALIAS, f"{environment_id!r} reaches {own} through another spelling: {bound}",
            )

    try:
        ambient = Path(sr.resolve_state_root())
        configured = Path(sr.resolve_state_root(bundle_root=own / "os_organism"))
    except Exception as error:
        raise InventoryRefused(RefusalCode.STATE_ROOT_UNBOUND, f"the state root does not resolve ({error})") from error
    if _key(ambient) != _key(configured):
        raise InventoryRefused(
            RefusalCode.FOREIGN_STATE_ROOT,
            f"the process resolves the state root {ambient}, but this code's own bundle {own / 'os_organism'} "
            f"configures {configured}",
        )
    state = Path(os.path.abspath(ambient))
    try:
        state_real = state.resolve()
    except (OSError, RuntimeError) as error:
        raise InventoryRefused(RefusalCode.ALIAS, f"the state root {state} does not resolve ({error})") from error
    if _key(state_real) != _key(state):
        raise InventoryRefused(
            RefusalCode.ALIAS, f"the state root {state} is reached through a reparse point or alias ({state_real})",
        )

    # A marker is found on a path's ancestors, so probe a path below the root.
    marker = sr.productive_marker(state / generations.GENERATIONS_DIR_NAME)
    if kind is TargetKind.DEVELOPMENT:
        if marker is not None:
            raise InventoryRefused(
                RefusalCode.PRODUCTIVE_STATE,
                f"the state root {state} lies under a productive state root ({marker.path}); "
                "a development tree has no productive state of its own",
            )
        if _below(state, own) is None:
            raise InventoryRefused(
                RefusalCode.FOREIGN_STATE_ROOT,
                f"the state root {state} lies outside this development tree {own}",
            )
    elif marker is not None:
        if not marker.valid:
            raise InventoryRefused(
                RefusalCode.PRODUCTIVE_MARKER_INVALID, f"{marker.path} is {marker.detail}",
            )
        if _key(marker.path.parent) != _key(state):
            raise InventoryRefused(
                RefusalCode.FOREIGN_STATE_ROOT,
                f"the productive marker {marker.path} belongs to another root than the state root {state}",
            )

    generation = sr.generation_id()
    active = state
    generations_dir: Optional[Path] = None
    if generation is not None:
        if kind is not TargetKind.PRODUCTION:
            raise InventoryRefused(
                RefusalCode.FOREIGN_STATE_ROOT, f"a development tree resolved the store generation {generation!r}",
            )
        active = Path(sr.generation_dir(generation))
        frozen = generations.freeze_problem(generations.freeze_record_path(release.root, generation))
        if frozen is not None:
            raise InventoryRefused(RefusalCode.GENERATION_FROZEN, f"store generation {generation!r}: {frozen}")
        # The record only: a store file missing from a COMPLETE generation is a
        # per-store finding (expected_missing plus a deviation), not a refusal.
        problem = generations.complete_record_problem(active, release_id=generation, commit=release.commit)
        if problem is not None:
            raise InventoryRefused(
                RefusalCode.GENERATION_INCOMPLETE,
                f"store generation {generation!r} has no valid COMPLETE record: {problem}",
            )
        generations_dir = state / generations.GENERATIONS_DIR_NAME

    expected = tuple(_expected(role, seam.db_registry) for role in seam.db_registry.DEFAULT_DB_REGISTRY)
    for item in expected:
        if item.spec is None:
            continue
        parts = _below(item.spec.db_path, active)
        if parts is None or len(parts) != 2:
            raise InventoryRefused(
                RefusalCode.DECLARED_PATH_FOREIGN,
                f"the registry declares {item.role} at {item.spec.db_path}, which is not "
                f"<role directory>/<file> of the active store area {active}",
            )

    # No directory the discovery lists may be a reparse point: it would carry
    # the discovery out of the state root.
    to_list = [state, *([generations_dir, active] if generations_dir is not None else [])]
    to_list += [Path(item.spec.db_path).parent for item in expected if item.spec is not None]
    for directory in to_list:
        try:
            info = os.lstat(directory)
        except FileNotFoundError:
            continue
        except OSError:
            continue                    # reported as unreadable when listed
        if _is_reparse(info):
            raise InventoryRefused(
                RefusalCode.REPARSE_ESCAPE, f"{directory} is a reparse point; the discovery never follows one",
            )

    return _Checked(kind=kind, own=own, state=state, active=active, release=release, generation=generation,
                    marker=marker, expected=expected, generations_dir=generations_dir)


def _expected(role: str, registry: Any) -> _Expected:
    try:
        return _Expected(role=role, spec=registry.DEFAULT_DB_REGISTRY[role], problem=None)
    except Exception as error:
        return _Expected(role=role, spec=None, problem=f"{type(error).__name__}: {error}")


def _release_source(release: Any) -> SourceIdentity:
    return SourceIdentity(
        kind="release",
        commit=release.commit,
        content_digest=release.tree_digest,
        tag=release.tag,
        source_digest=release.source_digest,
        tree_digest=release.tree_digest,
        lock_digest=release.lock_digest,
    )


def _git(root: Path, *args: str) -> bytes:
    command = ["git", "-C", str(root), "--no-optional-locks", *args]
    try:
        done = subprocess.run(command, capture_output=True, timeout=_GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise InventoryRefused(RefusalCode.SOURCE_UNIDENTIFIED, f"git {args[0]} did not run ({error})") from error
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()
        raise InventoryRefused(
            RefusalCode.SOURCE_UNIDENTIFIED, f"git {args[0]} exited {done.returncode}: {message}",
        )
    return done.stdout


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _own_git_dir(root: Path) -> Path:
    """The repository ``root`` itself names: ``.git`` or its ``gitdir:`` file."""
    entry = root / ".git"
    if entry.is_dir():
        return entry.resolve()
    try:
        text = entry.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as error:
        raise InventoryRefused(RefusalCode.SOURCE_UNIDENTIFIED, f"{entry} is unreadable ({error})") from error
    if not text.startswith("gitdir:"):
        raise InventoryRefused(RefusalCode.SOURCE_UNIDENTIFIED, f"{entry} is neither a directory nor a gitdir file")
    named = Path(text[len("gitdir:"):].strip())
    return (named if named.is_absolute() else root / named).resolve()


def _development_source(root: Path) -> SourceIdentity:
    """HEAD, plus everything the tree's content differs from it by.

    Git is asked only after it is shown to read this tree's own repository: an
    inherited ``GIT_DIR`` or ``GIT_WORK_TREE`` would otherwise bind the
    identity of another one.
    """
    toplevel = _git(root, "rev-parse", "--show-toplevel").decode("utf-8", "replace").strip()
    git_dir = _git(root, "rev-parse", "--absolute-git-dir").decode("utf-8", "replace").strip()
    if _key(toplevel) != _key(root) or _key(Path(git_dir).resolve()) != _key(_own_git_dir(root)):
        raise InventoryRefused(
            RefusalCode.SOURCE_UNIDENTIFIED,
            f"git reads the work tree {toplevel} and repository {git_dir}, not this tree {root} and its own "
            "repository",
        )
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    delta = _git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-color", "HEAD", "--")
    listed = _git(root, "ls-files", "-z", "--others", "--exclude-standard")
    untracked = sorted(name for name in listed.decode("utf-8", "surrogateescape").split("\0") if name)
    digest = hashlib.sha256(_SOURCE_SCHEME)
    digest.update(head.encode("ascii") + b"\n")
    digest.update(hashlib.sha256(delta).hexdigest().encode("ascii") + b"\n")
    for name in untracked:
        try:
            if _is_database_name(name):
                # Bound by metadata: no database byte is read, wherever it lies.
                info = os.lstat(root / name)
                file_digest = f"meta:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"
            else:
                file_digest = _file_sha256(root / name)
        except OSError as error:
            raise InventoryRefused(
                RefusalCode.SOURCE_UNIDENTIFIED, f"untracked file {name} is unreadable ({error})",
            ) from error
        digest.update(name.encode("utf-8", "surrogateescape") + b"\0" + file_digest.encode("ascii") + b"\n")
    return SourceIdentity(
        kind="development",
        commit=head,
        content_digest="sha256:" + digest.hexdigest(),
        dirty=bool(delta) or bool(untracked),
    )


# ==========================================================================
# Discovery: bounded, non-recursive, metadata only
# ==========================================================================


@dataclass(frozen=True)
class _Entry:
    name: str
    path: Path
    info: Optional[os.stat_result]
    error: Optional[str]


def _list(directory: Path) -> tuple[list[_Entry], Optional[str]]:
    """The entries of ``directory`` with their ``lstat``, or why it cannot be listed."""
    try:
        with os.scandir(directory) as found:
            names = sorted((entry.name, entry.path) for entry in found)
    except OSError as error:
        return [], f"{directory} cannot be listed ({error})"
    entries = []
    for name, path in names:
        try:
            entries.append(_Entry(name, Path(path), os.lstat(path), None))
        except OSError as error:
            entries.append(_Entry(name, Path(path), None, str(error)))
    return entries, None


def _physical(info: os.stat_result) -> PhysicalIdentity:
    return PhysicalIdentity(
        volume=info.st_dev, file_id=info.st_ino, size=info.st_size,
        modified_ns=info.st_mtime_ns, links=info.st_nlink,
    )


def _is_database_name(name: str) -> bool:
    return name.lower().endswith(DATABASE_SUFFIXES)


def _relative(path: Optional[Path], anchor: Path) -> Optional[str]:
    if path is None:
        return None
    parts = _below(path, anchor)
    return "/".join(parts) if parts is not None else str(path)


def _declaration(spec: Any, registry: Any) -> DeclarationIdentity:
    anchor = Path(registry.__file__).resolve().parents[2]
    try:
        version, problem = registry.expected_version(spec), None
    except Exception as error:
        version, problem = None, f"{type(error).__name__}: {error}"
    body = {
        "scheme": _DECLARATION_SCHEME,
        "name": spec.name, "db_role": spec.db_role, "schema_owner": spec.schema_owner,
        "boot_gate": spec.boot_gate, "expected_version": version,
        "migrations_dir": _relative(spec.migrations_dir, anchor),
        "seeds_dir": _relative(spec.seeds_dir, anchor),
        "manifest_path": _relative(spec.manifest_path, anchor),
        "baseline_path": _relative(spec.baseline_path, anchor),
    }
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
    return DeclarationIdentity(
        name=spec.name, db_role=spec.db_role, schema_owner=spec.schema_owner, boot_gate=spec.boot_gate,
        expected_version=version, migrations_dir=body["migrations_dir"], seeds_dir=body["seeds_dir"],
        manifest_path=body["manifest_path"], baseline_path=body["baseline_path"],
        digest="sha256:" + digest, problem=problem,
    )


class _Collector:
    def __init__(self) -> None:
        self.subjects: list[Subject] = []
        self.exclusions: list[Exclusion] = []
        self.deviations: list[Deviation] = []
        self.scanned: list[Path] = []
        self.unscanned: list[Path] = []

    def exclude(self, path: Path, reason: ExclusionReason, detail: str) -> None:
        self.exclusions.append(Exclusion(path, reason, detail))
        if reason is ExclusionReason.SUBDIRECTORY_NOT_SCANNED:
            self.unscanned.append(path)

    def deviate(self, code: DeviationCode, paths: tuple[Path, ...], detail: str) -> None:
        self.deviations.append(Deviation(code, paths, detail))

    def irregular(self, entry: _Entry) -> bool:
        """Record a reparse point or an uninspectable entry; True if it was one."""
        if entry.info is None:
            self.deviate(DeviationCode.UNREADABLE, (entry.path,), f"not inspectable ({entry.error})")
            if _is_database_name(entry.name):
                self.undeclared(entry, Classification.UNKNOWN, f"not inspectable ({entry.error})")
            return True
        if _is_reparse(entry.info):
            self.deviate(DeviationCode.REPARSE_POINT, (entry.path,), "a reparse point; not followed")
            if _is_database_name(entry.name):
                self.undeclared(entry, Classification.UNKNOWN, "a reparse point; not followed")
            return True
        return False

    def undeclared(self, entry: _Entry, classification: Classification = Classification.UNDECLARED,
                   detail: str = "a database candidate no registry entry declares") -> None:
        physical = None
        if classification is Classification.UNDECLARED:
            physical = _physical(entry.info)
            self.deviate(DeviationCode.UNDECLARED_DATABASE, (entry.path,), detail)
        self.subjects.append(Subject(
            role=None, owner=None, engine=None, canonical_path=entry.path, classification=classification,
            physical=physical, declaration=None, applicability=None, detail=detail,
        ))

    def other(self, entry: _Entry) -> None:
        """An entry with no declared meaning in the directory being listed."""
        if self.irregular(entry):
            return
        if stat.S_ISDIR(entry.info.st_mode):
            self.exclude(entry.path, ExclusionReason.SUBDIRECTORY_NOT_SCANNED,
                         "not declared by any owner; the discovery is non-recursive")
        elif _is_database_name(entry.name):
            self.undeclared(entry)
        else:
            self.exclude(entry.path, ExclusionReason.NOT_A_DATABASE,
                         f"no database suffix ({', '.join(DATABASE_SUFFIXES)})")


def _discover(plan: _Plan, seam: _Seam) -> Inventory:
    binding, generations = plan.binding, seam.store_generation
    state, active = binding.state_root, binding.active_store_root
    out = _Collector()
    role_dirs = {_key(Path(e.spec.db_path).parent): e for e in plan.expected if e.spec is not None}

    # The state root, one level.
    entries, problem = _list(state)
    out.scanned.append(state)
    if problem is not None:
        out.deviate(DeviationCode.UNREADABLE, (state,), problem)
    for entry in entries:
        if _key(entry.path) in role_dirs and _key(active) == _key(state):
            continue                                    # listed below as a role directory
        is_dir = entry.info is not None and not _is_reparse(entry.info) and stat.S_ISDIR(entry.info.st_mode)
        if is_dir and entry.name.lower() == generations.GENERATIONS_DIR_NAME:
            if plan.generations_dir is None:
                out.exclude(entry.path, ExclusionReason.INACTIVE_GENERATION,
                            "this code has no store generation; none of them is its store")
            continue                                    # else listed below
        if (is_dir and binding.generation_id is not None
                and entry.name.lower() in generations.GENERATION_ROLES):
            out.exclude(entry.path, ExclusionReason.INACTIVE_BASE_STORE,
                        f"base {entry.name} store; this release keeps it in store generation "
                        f"{binding.generation_id!r}")
            continue
        out.other(entry)

    # The generations directory and the own generation, one level each.
    if plan.generations_dir is not None:
        entries, problem = _list(plan.generations_dir)
        out.scanned.append(plan.generations_dir)
        if problem is not None:
            out.deviate(DeviationCode.UNREADABLE, (plan.generations_dir,), problem)
        for entry in entries:
            if _key(entry.path) == _key(active):
                continue
            if entry.info is not None and not _is_reparse(entry.info) and stat.S_ISDIR(entry.info.st_mode):
                out.exclude(entry.path, ExclusionReason.INACTIVE_GENERATION,
                            f"store generation {entry.name!r} is not this release's ({binding.generation_id!r})")
                continue
            out.other(entry)
        entries, problem = _list(active)
        out.scanned.append(active)
        if problem is not None:
            out.deviate(DeviationCode.UNREADABLE, (active,), problem)
        for entry in entries:
            if _key(entry.path) in role_dirs:
                continue
            if entry.name.lower() == generations.GENERATION_FILE_NAME:
                out.exclude(entry.path, ExclusionReason.GENERATION_RECORD, "the generation's own record")
                continue
            out.other(entry)

    # The live role directories, one level each, in registry order.
    expected_subjects: list[tuple[Subject, Optional[_Entry]]] = []
    for item in plan.expected:
        subject, entry = _role(item, seam, out)
        if binding.generation_id is not None and subject.classification is Classification.EXPECTED_MISSING:
            out.deviate(DeviationCode.GENERATION_STORE_MISSING, (subject.canonical_path,),
                        f"store generation {binding.generation_id!r} has a COMPLETE record but no "
                        f"{subject.canonical_path.name}")
        expected_subjects.append((subject, entry))

    subjects = _merge(expected_subjects, out)
    limits = (
        "non-recursive: the state root, the active generation and each live role directory are listed one "
        "level deep; subdirectories are named, never entered",
        f"a candidate is an entry ending in {', '.join(DATABASE_SUFFIXES)}; other files are not candidates",
        "metadata only: no database is opened or read, so the engine of an undeclared candidate is not "
        "asserted and a present file is not proved to be a database",
        "reparse points are reported and never followed",
        "directories of the state root that hold no declared store (shared store roles, operator "
        "folders) are named, not entered",
    )
    return Inventory(
        binding=binding,
        subjects=tuple(subjects),
        exclusions=tuple(out.exclusions),
        deviations=tuple(out.deviations),
        coverage=Coverage(scanned=tuple(out.scanned), suffixes=DATABASE_SUFFIXES,
                          limits=limits + tuple(f"not entered: {p}" for p in out.unscanned)),
    )


def _role(item: _Expected, seam: _Seam, out: _Collector) -> tuple[Subject, Optional[_Entry]]:
    """The subject of one declared store, after listing its role directory."""
    if item.spec is None:
        return Subject(
            role=item.role, owner=None, engine=ENGINE_SQLITE, canonical_path=Path(item.role),
            classification=Classification.UNKNOWN, physical=None, declaration=None, applicability=None,
            detail=f"the registry entry does not resolve ({item.problem})",
        ), None
    spec = item.spec
    path = Path(os.path.abspath(spec.db_path))
    directory = path.parent

    def subject(classification: Classification, detail: str,
                physical: Optional[PhysicalIdentity] = None) -> Subject:
        return Subject(
            role=spec.db_role, owner=spec.schema_owner, engine=ENGINE_SQLITE, canonical_path=path,
            classification=classification, physical=physical,
            declaration=_declaration(spec, seam.db_registry),
            applicability=Applicability.BOOT_GATED if spec.boot_gate else Applicability.ON_DEMAND,
            detail=detail,
        )

    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        return subject(Classification.EXPECTED_MISSING, f"the role directory {directory} does not exist"), None
    except OSError as error:
        out.deviate(DeviationCode.UNREADABLE, (directory,), f"not inspectable ({error})")
        return subject(Classification.UNKNOWN, f"the role directory is not inspectable ({error})"), None
    if not stat.S_ISDIR(info.st_mode):
        out.deviate(DeviationCode.UNEXPECTED_TYPE, (directory,), "the role directory is not a directory")
        return subject(Classification.UNKNOWN, "the role directory is not a directory"), None

    entries, problem = _list(directory)
    out.scanned.append(directory)
    if problem is not None:
        out.deviate(DeviationCode.UNREADABLE, (directory,), problem)
        return subject(Classification.UNKNOWN, problem), None

    found: Optional[_Entry] = None
    result: Optional[Subject] = None
    for entry in entries:
        if os.path.normcase(entry.name) == os.path.normcase(path.name):
            if entry.info is None:
                out.deviate(DeviationCode.UNREADABLE, (entry.path,), f"not inspectable ({entry.error})")
                result = subject(Classification.UNKNOWN, f"not inspectable ({entry.error})")
            elif _is_reparse(entry.info):
                out.deviate(DeviationCode.REPARSE_POINT, (entry.path,), "a reparse point; not followed")
                result = subject(Classification.UNKNOWN, "the store entry is a reparse point; not followed")
            elif not stat.S_ISREG(entry.info.st_mode):
                out.deviate(DeviationCode.UNEXPECTED_TYPE, (entry.path,), "the store entry is not a regular file")
                result = subject(Classification.UNKNOWN, "the store entry is not a regular file")
            else:
                found = entry
                result = subject(Classification.EXPECTED_PRESENT, "present", _physical(entry.info))
            continue
        if seam.store_generation.is_base_store(spec.db_role, [entry.name]):
            out.exclude(entry.path, ExclusionReason.BASE_STORE_ADJUNCT,
                        f"declared part of the {spec.db_role} store (store_generation.is_base_store): "
                        "SQLite sidecar, snapshots, backups, payloads or recovery marker")
            continue
        out.other(entry)
    if result is None:
        result = subject(Classification.EXPECTED_MISSING, f"{path.name} is not in {directory}")
    return result, found


def _merge(expected: list[tuple[Subject, Optional[_Entry]]], out: _Collector) -> list[Subject]:
    """One subject per physical file; aliases and conflicts become deviations."""
    ordered = [subject for subject, _ in expected] + out.subjects
    groups: dict[tuple[int, int], list[int]] = {}
    for index, subject in enumerate(ordered):
        if subject.physical is not None and subject.physical.file_id:
            groups.setdefault((subject.physical.volume, subject.physical.file_id), []).append(index)
    dropped: set[int] = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        group = [ordered[i] for i in members]
        paths = tuple(s.canonical_path for s in group)
        if len({(s.physical.size, s.physical.modified_ns) for s in group}) > 1:
            out.deviate(DeviationCode.IDENTITY_CONFLICT, paths,
                        "one file id with differing size or modification time")
        roles = {s.role for s in group if s.role is not None}
        if len(roles) > 1:
            out.deviate(DeviationCode.ROLE_CONFLICT, paths,
                        f"one physical file is declared as {sorted(roles)}")
            continue
        keep = members[0]
        ordered[keep] = _with_aliases(ordered[keep], tuple(ordered[i].canonical_path for i in members[1:]))
        dropped.update(members[1:])
        out.deviate(DeviationCode.ALIAS, paths, "two candidates are one physical file; counted as one subject")
    kept = [s for i, s in enumerate(ordered) if i not in dropped]
    if dropped:
        # An undeclared candidate folded into a declared store is no longer undeclared.
        folded = {_key(ordered[i].canonical_path) for i in dropped}
        out.deviations[:] = [
            d for d in out.deviations
            if not (d.code is DeviationCode.UNDECLARED_DATABASE and _key(d.paths[0]) in folded)
        ]
    return kept


def _with_aliases(subject: Subject, aliases: tuple[Path, ...]) -> Subject:
    return Subject(
        role=subject.role, owner=subject.owner, engine=subject.engine, canonical_path=subject.canonical_path,
        classification=subject.classification, physical=subject.physical, declaration=subject.declaration,
        applicability=subject.applicability, aliases=subject.aliases + aliases, detail=subject.detail,
    )
