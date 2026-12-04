"""
Productive-State-Root -- the single derivation of where live state lives.

Before BL-050 AP-3 two independent derivations named the same registry
database: ``EC/registry/store._DEFAULT_DB_PATH`` (``__file__``-relative) and
``persistence/db_registry._DEFAULT_DB_REGISTRY["registry"].db_path``
(repo-root-relative, resolved at import). Both pointed *inside the source
tree*, so live operator state and checked-out code shared a directory and a
productive deployment could not put its database anywhere else.

Everything here derives from ``paths.data_dir`` in the runtime config, which
``config.loader`` already normalizes: relative values resolve under BundleRoot
(dev/test -> ``<BundleRoot>/var/data``), absolute values are taken as given
(a productive ``runtime.local.json`` points outside every worktree).

Import discipline: ``config`` is imported *inside* ``resolve_state_root`` and
nowhere else. ``store.py`` and ``db_registry.py`` import this module at module
scope, so that import must stay free of the config machinery -- the resolution
happens on first use, not on first import.

Only ``resolve_state_root`` reads config; every path below is a join on its
result, so the layout is one fact per path and cannot drift between a
database and the backups beside it.

Store generations: code from a *capable* release tree (it carries
``tools/release/store-generations.v1``, ``store_generation.tree_is_capable``)
whose state root is marked keeps the four ``GENERATION_ROLES`` in its own
generation, ``<state root>/generations/<release id>/<role>``; ``store_dir``
resolves there and ``admit_state_path`` admits only that generation. The
format, the capability test and the base-store list are defined once, in
``store_generation``. A tree without the capability file, a rehearsal, a
development checkout and an unmarked state root resolve and admit exactly as
before: ``<state root>/<role>`` -- except that the active production release
is refused its own configured state root while that root is absent or has no
valid marker of its own (``productive_root_problem``,
``UNMARKED_PRODUCTION_ROOT``, BL-203 F203-08).
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional

from Gepetto.persistence import store_generation as _generation
from Gepetto.persistence.store_generation import GENERATION_ROLES

# Layout under the state root. Named once, joined below -- each store
# subdirectory holds its database (or its files) and everything derived from
# it, so a deployment that relocates the root moves the whole set together.
#
# The closed set of store roles. ``store_dir`` refuses anything else: a typo'd
# role would otherwise mint a fresh, empty directory beside the real one and a
# reader would find "no state" instead of an error.
STORE_ROLES: frozenset[str] = frozenset({
    "registry", "governance", "access", "assessment",
    "log", "epoptis", "dist", "deploy-locks",
})
# The roles a capable release keeps in its own generation; the others stay
# shared at the root (``store_generation.GENERATION_ROLES``).
if not GENERATION_ROLES <= STORE_ROLES:
    raise RuntimeError("store_generation.GENERATION_ROLES must be store roles")
_REGISTRY_DIR_NAME = "registry"
_REGISTRY_DB_NAME = "registry.db"
_BACKUPS_DIR_NAME = "backups"
_SNAPSHOTS_DIR_NAME = "snapshots"
#: Public names of the two directory names above (BL-194 AP B1-3: a reader of
#: the owner-defined snapshot and backup locations), unchanged values.
BACKUPS_DIR_NAME = _BACKUPS_DIR_NAME
SNAPSHOTS_DIR_NAME = _SNAPSHOTS_DIR_NAME
_BINDING_FILE_NAME = "deployment_targets.yaml"

# Memoized resolution, keyed by the bundle_root argument. A process resolves
# the config once: ``RegistryStore()`` is constructed at many production sites,
# and re-reading runtime.json per construction would make config I/O a
# per-store cost. ``None`` (the ordinary case: resolve BundleRoot by marker) is
# its own key, so an explicit bundle_root in a test never returns the ambient
# answer or poisons it.
_CACHE: dict[Optional[str], Path] = {}


def resolve_state_root(*, bundle_root: Optional[Path] = None) -> Path:
    """The configured live-state root -- ``paths.data_dir``, absolute.

    Lazy (config is read on first call, never at import) and memoized per
    process. ``bundle_root`` is forwarded to ``load_config`` and is the seam
    tests use to resolve against a scratch bundle; use
    ``reset_state_root_cache`` to drop what a previous call memoized.

    Raises whatever ``load_config`` raises -- a state root that cannot be
    resolved is not defaultable, because the only fallback would be the
    code-relative location this module exists to remove.
    """
    key = None if bundle_root is None else str(Path(bundle_root))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    # Imported here, not at module scope: ``store.py`` and ``db_registry.py``
    # import this module eagerly and must not pull config in with it.
    from Gepetto.config.loader import load_config

    root = Path(load_config(bundle_root=bundle_root).paths.data_dir)
    _CACHE[key] = root
    return root


def reset_state_root_cache() -> None:
    """Drop the memoized resolution(s).

    For tests that change the config underneath a live process (a scratch
    BundleRoot, a patched ``runtime.local.json``). Production never calls it:
    the state root does not move while a process runs.
    """
    _CACHE.clear()


def store_dir(role: str, *, bundle_root: Optional[Path] = None) -> Path:
    """The directory of one store role under the state root.

    ``role`` must be one of ``STORE_ROLES``; anything else raises
    ``ValueError``. Dev (``data_dir`` left at ``var/data``) lands on
    ``<BundleRoot>/var/data/<role>``. A generation role of code that has a
    generation id (``generation_id``) lands on
    ``<state root>/generations/<id>/<role>``; every other case on
    ``<state root>/<role>``. Nothing is created.
    """
    if role not in STORE_ROLES:
        raise ValueError(
            f"unknown store role {role!r}; expected one of {sorted(STORE_ROLES)}"
        )
    if role in GENERATION_ROLES:
        gid = generation_id(bundle_root=bundle_root)
        if gid is not None:
            return generation_dir(gid, bundle_root=bundle_root) / role
    return resolve_state_root(bundle_root=bundle_root) / role


def generation_id(*, bundle_root: Optional[Path] = None) -> Optional[str]:
    """This code's store generation id, or ``None`` when it has none.

    The id is the executing release's directory name
    (``ReleaseIdentity.root.name``), given only when all three hold: the code
    has a valid, non-rehearsal release identity; its tree is capable
    (``store_generation.tree_is_capable``); and the state root of
    ``bundle_root`` is marked (a marker at or above it, valid or not). A
    development checkout, a damaged manifest, a rehearsal, a tree without the
    capability file and an unmarked root have none.

    Not production-gated: an inactive release resolves its own generation
    too, and ``admit_state_path`` refuses it. Not cached -- the manifest, the
    capability file and the marker are read on every call.
    """
    ident = _generation_identity(bundle_root=bundle_root)
    return None if ident is None else ident.root.name


def _generation_identity(*, bundle_root: Optional[Path] = None) -> Optional[ReleaseIdentity]:
    """The identity ``generation_id`` names, or ``None`` (see there)."""
    try:
        ident = release_identity()
    except ReleaseManifestError:
        return None
    if ident is None or ident.rehearsal:
        return None
    if not _generation.tree_is_capable(ident.root):
        return None
    state = resolve_state_root(bundle_root=bundle_root)
    # A marker is found on a path's ancestors, so probe a path below the root.
    if productive_marker(state / _generation.GENERATIONS_DIR_NAME) is None:
        return None
    return ident


def generation_dir(release_id: str, *, bundle_root: Optional[Path] = None) -> Path:
    """``<state root>/generations/<release_id>`` -- a join, nothing is created.

    Raises ``ValueError`` for an id that is not a single directory name.
    """
    problem = _generation.release_id_problem(release_id)
    if problem is not None:
        raise ValueError(problem)
    return (resolve_state_root(bundle_root=bundle_root)
            / _generation.GENERATIONS_DIR_NAME / release_id)


def logs_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Service log directory under the state root."""
    return store_dir("log", bundle_root=bundle_root)


def epoptis_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Epoptis state directory under the state root."""
    return store_dir("epoptis", bundle_root=bundle_root)


def dist_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Distribution artefact directory under the state root."""
    return store_dir("dist", bundle_root=bundle_root)


def registry_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Directory holding the registry database and everything derived from it."""
    return store_dir(_REGISTRY_DIR_NAME, bundle_root=bundle_root)


def registry_db_path(*, bundle_root: Optional[Path] = None) -> Path:
    """The registry database -- the one answer both former derivations give."""
    return registry_dir(bundle_root=bundle_root) / _REGISTRY_DB_NAME


def registry_backups_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Pre-destructive JSON export directory for the registry."""
    return registry_dir(bundle_root=bundle_root) / _BACKUPS_DIR_NAME


def registry_snapshots_dir(*, bundle_root: Optional[Path] = None) -> Path:
    """Validated curation-snapshot directory for the registry."""
    return registry_dir(bundle_root=bundle_root) / _SNAPSHOTS_DIR_NAME


def deployment_binding_path(*, bundle_root: Optional[Path] = None) -> Path:
    """Machine-local deployment binding file.

    Lives under the state root rather than beside the device-agent code: it is
    operator state (hosts, users, provisioned ids), not a source artifact, and
    it was the last live file still resolved from ``__file__``.
    """
    return resolve_state_root(bundle_root=bundle_root) / _BINDING_FILE_NAME


# ==========================================================================
# Release identity and the production predicate (BL-162 AP-2)
# ==========================================================================

# The manifest a materialized release carries beside its code: ``<root>/
# release.json``, where ``<root>`` is the directory holding the ``Gepetto``
# package. Written by the materializer (AP-3); only read here.
_RELEASE_MANIFEST_NAME = "release.json"
_RELEASE_SCHEMA_VERSION = 1

# Manifest v1 is a closed key set. An extra key is a schema mismatch, not a
# tolerated addition: a materializer that writes something new says so by
# bumping ``schema_version``, and a reader that skipped unknown keys could not
# tell a newer release from a corrupted one.
_RELEASE_KEYS: frozenset[str] = frozenset({
    "schema_version", "tag", "commit", "source_digest", "tree_digest",
    "lock_digest", "python", "uv_version", "materializer_version", "caddy",
    "venv_digest", "rehearsal", "materialized_at",
})
# The identity reads these, after ``schema_version``; the rest is provenance.
_IDENTITY_KEYS = ("tag", "commit", "source_digest", "tree_digest", "lock_digest")
# Value rules of manifest v1 (concept v1.3 §3.2), checked in full: a manifest
# is either structurally v1 or it is no identity at all.
_TEXT_KEYS = ("tag", "commit", "python", "uv_version", "materializer_version")
_DIGEST_KEYS = ("source_digest", "tree_digest", "lock_digest", "venv_digest")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
# The full object name of the tagged commit, never an abbreviation: a short sha
# is ambiguous by construction and names no commit on its own (BL-162 WO-3-B1).
_COMMIT = re.compile(r"[0-9a-f]{40}")
_CADDY_KEYS: frozenset[str] = frozenset({"version", "sha256"})


class ReleaseManifestError(RuntimeError):
    """A ``release.json`` exists but cannot be read as manifest v1.

    Never "not a release": a root that carries a manifest IS one, and a
    damaged manifest on it is a fault the boot must stop on (R-3), not a
    reason to fall back to the dev reading.
    """

    def __init__(self, path: Path, detail: str) -> None:
        super().__init__(f"release manifest {path}: {detail}")
        self.path = path
        self.detail = detail


@dataclass(frozen=True)
class ReleaseIdentity:
    """Who the running code is, read from its release manifest.

    ``rehearsal`` is carried so status and activation can read a rehearsal
    release; it never makes a root productive (``production_identity``).
    """

    root: Path
    tag: str
    commit: str
    source_digest: str
    tree_digest: str
    lock_digest: str
    rehearsal: bool


# Fixed once, at import: a process is the code it was started from, so a
# ``current`` switched while it runs cannot change which release it is.
_CODE_ROOT = Path(__file__).resolve().parents[2]


def _code_root() -> Path:
    """The directory holding the ``Gepetto`` package this module runs from.

    Anchored on ``__file__`` and nothing else, and fixed at import
    (``_CODE_ROOT``). ``config.loader`` resolves BundleRoot through
    ``GEPETTO_ROOT`` first, and an environment variable must never be what
    makes a root productive -- so the release root is the executing code's own
    location, not the configured bundle's. A function, so tests point it at a
    scratch release.
    """
    return _CODE_ROOT


def release_identity(*, root: Optional[Path] = None) -> Optional[ReleaseIdentity]:
    """The release identity of ``root`` (default: the executing code's root).

    ``None`` when there is no ``release.json`` -- a development checkout.
    Raises ``ReleaseManifestError`` when the file exists but is unreadable,
    not JSON, or not structurally manifest v1 (``_validate_manifest``).
    ``root`` is a test seam; production passes nothing.
    """
    manifest = release_manifest_path(root=root)
    base = manifest.parent
    try:
        raw = manifest.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise ReleaseManifestError(manifest, f"unreadable ({error})") from error
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise ReleaseManifestError(manifest, f"not valid JSON ({error})") from error
    problem = _validate_manifest(data)
    if problem is not None:
        raise ReleaseManifestError(manifest, problem)
    return ReleaseIdentity(
        root=base,
        rehearsal=data["rehearsal"],
        **{key: data[key] for key in _IDENTITY_KEYS},
    )


def release_manifest_path(*, root: Optional[Path] = None) -> Path:
    """Where the release manifest of ``root`` (default: this code) would be."""
    base = (_code_root() if root is None else Path(root)).resolve()
    return base / _RELEASE_MANIFEST_NAME


def _validate_manifest(data: object) -> Optional[str]:
    """The first way ``data`` is not manifest v1, or ``None`` when it is.

    Full structural validation: the closed key set, then every value's type
    and shape. Partial checking is how a hand-edited or truncated manifest
    would pass as an identity, so nothing here is optional.
    """
    if not isinstance(data, dict):
        return "not a JSON object"
    missing = sorted(_RELEASE_KEYS - data.keys())
    extra = sorted(data.keys() - _RELEASE_KEYS)
    if missing or extra:
        parts = []
        if missing:
            parts.append(f"missing keys {missing}")
        if extra:
            parts.append(f"unknown keys {extra}")
        return "; ".join(parts)
    version = data["schema_version"]
    if type(version) is not int or version != _RELEASE_SCHEMA_VERSION:
        return f"schema_version {version!r}, expected {_RELEASE_SCHEMA_VERSION}"
    for key in _TEXT_KEYS:
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            return f"{key} must be a non-empty string"
    if not _COMMIT.fullmatch(data["commit"]):
        return "commit must be 40 lowercase hex (the full commit sha)"
    for key in _DIGEST_KEYS:
        value = data[key]
        if not isinstance(value, str) or not _DIGEST.fullmatch(value):
            return f"{key} must match sha256:<64 lowercase hex>"
    if type(data["rehearsal"]) is not bool:
        return "rehearsal must be a boolean"
    caddy = data["caddy"]
    if not isinstance(caddy, dict) or set(caddy) != _CADDY_KEYS:
        return f"caddy must be an object with exactly {sorted(_CADDY_KEYS)}"
    if not isinstance(caddy["version"], str) or not caddy["version"].strip():
        return "caddy.version must be a non-empty string"
    if not isinstance(caddy["sha256"], str) or not _HEX64.fullmatch(caddy["sha256"]):
        return "caddy.sha256 must be 64 lowercase hex"
    stamp = data["materialized_at"]
    if not isinstance(stamp, str) or not stamp.strip():
        return "materialized_at must be an ISO-8601 string"
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return f"materialized_at {stamp!r} is not ISO-8601"
    return None


def _inside_vcs_tree(root: Path) -> bool:
    """True iff ``root`` or any ancestor holds a ``.git`` entry (file or dir).

    Filesystem only, no git subprocess: a ``.git`` FILE is how a linked
    worktree or a submodule marks itself, and either form means a branch
    switch or ``git clean`` can rewrite the tree this code runs from.
    """
    return any((p / ".git").exists() for p in (root, *root.parents))


# Active-release rule (D1): a ProdRoot runs the release its ``current``
# junction names. The materialized layout is ``<ProdRoot>\releases\<id>``, so
# the pointer of a release root sits two levels above it, beside ``releases``.
_CURRENT_LINK_NAME = "current"


def _is_active_release(root: Path) -> bool:
    """True iff ``<root>/../../current`` resolves to ``root`` (already resolved).

    Fail-closed: a missing ``current``, one whose target is gone, a reparse
    loop, or a pointer at any other directory is not the active release.
    Filesystem only -- no environment, config or caller says otherwise.
    """
    try:
        current = (root.parent.parent / _CURRENT_LINK_NAME).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    return current == root


def production_identity(
    *, root: Optional[Path] = None, bundle_root: Optional[Path] = None
) -> Optional[ReleaseIdentity]:
    """The release identity iff this is a production root, else ``None``.

    Production means all five: a valid release manifest beside the executing
    code that is not a rehearsal, no ``.git`` entry at or above that root, the
    root is the active release of its ProdRoot (``<root>/../../current``
    resolves to it, D1), and a state root that lies outside it. An inactive
    release -- materialized, switched away from, or reached by its
    ``releases/<id>`` path while ``current`` names another -- is not
    production. Fail-closed: a damaged manifest, a missing or broken
    ``current`` or an unresolvable state root answers ``None`` (not
    production, therefore refuse) -- the boot is where a damaged manifest
    stops the host (R-3), not a device-mutating call.

    No environment variable takes part: the root is the code's own location
    (``root`` is a test seam), and ``bundle_root`` only selects the config the
    state root is resolved from.
    """
    ident = _active_release_identity(root)
    if ident is None:
        return None
    try:
        state = resolve_state_root(bundle_root=bundle_root).resolve()
    except Exception:
        return None
    if state.is_relative_to(ident.root):
        return None
    return ident


def _active_release_identity(root: Optional[Path]) -> Optional[ReleaseIdentity]:
    """The first four conditions of ``production_identity`` (all but the state root).

    The identity iff the code at ``root`` carries a valid manifest that is not
    a rehearsal, has no ``.git`` at or above it and is the active release of
    its ProdRoot; ``None`` otherwise (fail closed, as there).
    """
    try:
        ident = release_identity(root=root)
    except ReleaseManifestError:
        return None
    if ident is None or ident.rehearsal or _inside_vcs_tree(ident.root):
        return None
    if not _is_active_release(ident.root):
        return None
    return ident


def is_production_root(
    *, root: Optional[Path] = None, bundle_root: Optional[Path] = None
) -> bool:
    """The production predicate remote-mutating operations gate on.

    See ``production_identity``. The only grant of production authority:
    no ENV, no git, no override reaches it, and no caller bypasses it
    (``--allow-dev-root`` is accepted and has no effect).
    """
    return production_identity(root=root, bundle_root=bundle_root) is not None


def dev_checkout_refusal(*, root: Optional[Path] = None) -> Optional[str]:
    """Why ``root`` (default: this code) may NOT write into its source tree.

    ``None`` only for a provable development checkout: a ``.git`` entry at or
    above the root AND no ``release.json`` beside the code. A separate
    question from ``is_production_root``: a root that is not production is not
    thereby a checkout, and a negative production verdict grants nothing.
    Any manifest -- valid, damaged or rehearsal -- marks a release root.
    """
    manifest = release_manifest_path(root=root)
    base = manifest.parent
    if manifest.exists():
        return f"{base} carries {_RELEASE_MANIFEST_NAME} (a release root, not a checkout)"
    if not _inside_vcs_tree(base):
        return f"{base} has no .git at or above it (not a development checkout)"
    return None


# ==========================================================================
# Productive-state-root marker
# ==========================================================================

# A file the operator places at the root of a productive state root (e.g.
# ``D:\Gepetto_State\gepetto-productive-state-root.json``). It classifies the
# directory tree below it as productive state and grants nothing: release
# authority stays with ``production_identity``. Nothing in the code creates it.
PRODUCTIVE_MARKER_NAME = "gepetto-productive-state-root.json"
# The whole valid content, as a closed object:
#   {"kind": "gepetto.productive-state-root", "schema_version": 1}
_MARKER_KIND = "gepetto.productive-state-root"
_MARKER_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ProductiveMarker:
    """A productive-state-root marker found above a path.

    Its presence is the verdict: ``valid`` and ``detail`` only describe the
    file, because an unreadable or malformed marker still marks its root as
    productive (fail closed).
    """

    path: Path
    valid: bool
    detail: str


def _marker_problem(marker: Path) -> Optional[str]:
    """Why ``marker`` is not a valid marker, or ``None`` when it is."""
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return f"unreadable ({error})"
    if not isinstance(data, dict) or set(data) != {"kind", "schema_version"}:
        return "not an object with exactly the keys kind, schema_version"
    if data["kind"] != _MARKER_KIND:
        return f"kind {data['kind']!r}, expected {_MARKER_KIND!r}"
    version = data["schema_version"]
    if type(version) is not int or version != _MARKER_SCHEMA_VERSION:
        return f"schema_version {version!r}, expected {_MARKER_SCHEMA_VERSION}"
    return None


def productive_marker(path: str | Path) -> Optional[ProductiveMarker]:
    """The productive-state-root marker on the ancestor path of ``path``.

    ``path`` is a store file or directory (it need not exist). The walk covers
    the ancestors of its canonical, junction-resolved spelling and of its
    absolute spelling, so neither an instance configuration, an explicit path
    nor a junction alias reaches a marked root unseen. ``None`` means no marker
    was found -- a classification, never proof that a root is not productive.

    Fail closed: a path that cannot be resolved, or an ancestor whose marker
    entry cannot be inspected, answers an invalid marker. Not cached -- a
    marker placed while a process runs counts from the next call on.
    """
    given = Path(os.path.abspath(path))
    try:
        canonical = given.resolve()
    except (OSError, RuntimeError) as error:
        return ProductiveMarker(given, False, f"path not resolvable ({error})")
    seen: set[str] = set()
    for spelling in (canonical, given):
        for directory in spelling.parents:
            key = os.path.normcase(str(directory))
            if key in seen:
                continue
            seen.add(key)
            marker = directory / PRODUCTIVE_MARKER_NAME
            try:
                os.lstat(marker)
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError as error:
                return ProductiveMarker(marker, False, f"not inspectable ({error})")
            problem = _marker_problem(marker)
            return ProductiveMarker(marker, problem is None, problem or "valid")
    return None


def productive_root_problem(
    *, root: Optional[Path] = None, bundle_root: Optional[Path] = None
) -> Optional[str]:
    """Why the active production release may NOT use its configured state root.

    BL-203 F203-08: the one answer to "may production use its state root".
    ``None`` unless this code is the active production release
    (``production_identity``): a development checkout, a rehearsal, an
    inactive release and a state root inside the code tree are never judged
    here and keep their behaviour. For the active release, the reason, naming
    the root, when the configured state root (``resolve_state_root``):

    * cannot be resolved -- the judgement itself failed, so it refuses;
    * is not an existing directory;
    * has no marker file of its OWN (``<root>/PRODUCTIVE_MARKER_NAME``; a
      marker on an ancestor does not count);
    * has its own marker, but that marker is invalid.

    ``None`` for a valid own marker. Nothing is created; not cached.
    ``root`` and ``bundle_root`` are the seams of ``production_identity``.
    """
    ident = _active_release_identity(root)
    if ident is None:
        return None
    try:
        configured = resolve_state_root(bundle_root=bundle_root)
        state = configured.resolve()
    except Exception as error:  # noqa: BLE001 - fail closed: refuse, never pass
        return (f"the configured state root cannot be resolved "
                f"({type(error).__name__}: {error})")
    if state.is_relative_to(ident.root):
        return None                             # not production (see there)
    try:
        if not stat.S_ISDIR(os.stat(state).st_mode):
            return f"the configured state root {state} is not a directory"
    except (FileNotFoundError, NotADirectoryError):
        return f"the configured state root {state} does not exist"
    except OSError as error:
        return f"the configured state root {state} cannot be inspected ({error})"
    marker = state / PRODUCTIVE_MARKER_NAME
    try:
        os.lstat(marker)
    except (FileNotFoundError, NotADirectoryError):
        return (f"the configured state root {state} carries no "
                f"{PRODUCTIVE_MARKER_NAME} of its own (a marker on an ancestor "
                "does not count)")
    except OSError as error:
        return f"the marker {marker} of the configured state root cannot be inspected ({error})"
    problem = _marker_problem(marker)
    if problem is not None:
        return f"the marker {marker} of the configured state root is invalid: {problem}"
    return None


# ==========================================================================
# Marked-state admission
# ==========================================================================

# The refusal code every productive-state guard reports, so an operator and a
# caller see one contract whichever layer refused.
NOT_PRODUCTION_ROOT = "NOT_PRODUCTION_ROOT"
STORE_MISSING = "STORE_MISSING"
# Refusals of the active release on its own marked root, store generations
# only (``GenerationRefused``): its generation is frozen or not complete, or
# the path belongs to another generation or to a base store.
GENERATION_FROZEN = "GENERATION_FROZEN"
GENERATION_INCOMPLETE = "GENERATION_INCOMPLETE"
FOREIGN_GENERATION = "FOREIGN_GENERATION"
# The active release on its own configured state root while that root is
# absent or carries no valid marker of its own (``productive_root_problem``):
# production never treats its own state root as development state (F203-08).
UNMARKED_PRODUCTION_ROOT = "UNMARKED_PRODUCTION_ROOT"


# Operator wording for a productive store, the one source for persistence and
# every domain store (they all import this module already). A productive store
# is migrated only by a release and never created by a migration; an unmarked
# (lane, test) store keeps its `migrate up` advice at each call site.

#: An outdated (or newer) productive store: only a release migrates it.
PRODUCTIVE_RELEASE_INSTRUCTION = (
    "pending migrations of a productive store run only inside a release: "
    "gepetto.cmd release <tag> (Core/Runbook.md, Release with one command)"
)


def productive_missing_command(db: str, *, recovery_arm: bool) -> str:
    """The operator command for a missing productive store of role ``db``.

    ``recovery_arm``: the role has a snapshot or seed arm (registry,
    governance) and ``recover`` rebuilds it; otherwise (access, assessment) the
    operator restores a named snapshot.
    """
    if recovery_arm:
        return f"python -m Gepetto.persistence recover --db {db}"
    return f"python -m Gepetto.persistence restore --db {db} --snapshot <path>"


def productive_missing_hint(db: str, *, recovery_arm: bool) -> str:
    """``<what to do>: <command>`` for a missing productive store of role ``db``."""
    how = "recover it" if recovery_arm else "this role has no recovery arm; restore a named snapshot"
    return f"{how}: {productive_missing_command(db, recovery_arm=recovery_arm)}"


class MarkedStateReason(str, Enum):
    """Which admission condition a marked path failed."""

    INVALID_MARKER = "invalid_marker"
    NOT_PRODUCTION = "not_production"
    FOREIGN_ROOT = "foreign_root"
    # Store generations (``GenerationRefused``), each its own code.
    GENERATION_FROZEN = "generation_frozen"
    GENERATION_INCOMPLETE = "generation_incomplete"
    FOREIGN_GENERATION = "foreign_generation"
    # No marker above the path, but it lies in the active release's own
    # configured state root, which is not admitted (``UnmarkedProductionRoot``).
    UNMARKED_PRODUCTION_ROOT = "unmarked_production_root"


class MarkedStateError(RuntimeError):
    """A store path under a marked productive state root cannot be opened.

    ``code`` is the machine contract; ``path`` is the store file asked for and
    ``marker`` the marker that classified it.
    """

    code: str = NOT_PRODUCTION_ROOT

    def __init__(self, path: Path, marker: ProductiveMarker, detail: str) -> None:
        super().__init__(f"{self.code}: {path}: {detail}")
        self.path = path
        self.marker = marker
        self.detail = detail


class MarkedStateRefused(MarkedStateError):
    """This code may not open productive state at ``path`` at all."""

    code = NOT_PRODUCTION_ROOT

    def __init__(
        self, path: Path, marker: ProductiveMarker, reason: MarkedStateReason,
        detail: str,
    ) -> None:
        super().__init__(path, marker, detail)
        self.reason = reason


_GENERATION_CODES = {
    MarkedStateReason.GENERATION_FROZEN: GENERATION_FROZEN,
    MarkedStateReason.GENERATION_INCOMPLETE: GENERATION_INCOMPLETE,
    MarkedStateReason.FOREIGN_GENERATION: FOREIGN_GENERATION,
}


class GenerationRefused(MarkedStateRefused):
    """The active release may not open ``path`` under its store-generation rules.

    A ``MarkedStateRefused`` so every existing catch still refuses; ``code``
    is the reason's own (``GENERATION_FROZEN``, ``GENERATION_INCOMPLETE``,
    ``FOREIGN_GENERATION``), never ``NOT_PRODUCTION_ROOT``.
    """

    def __init__(
        self, path: Path, marker: ProductiveMarker, reason: MarkedStateReason,
        detail: str,
    ) -> None:
        self.code = _GENERATION_CODES[reason]
        super().__init__(path, marker, reason, detail)


class UnmarkedProductionRoot(MarkedStateRefused):
    """The active release asked for a path in its own configured state root,
    and that root is absent or has no valid marker of its own.

    A ``MarkedStateRefused`` so every existing catch still refuses; ``code`` is
    ``UNMARKED_PRODUCTION_ROOT``. No marker classified the path, so ``marker``
    names the marker file the root lacks (``valid`` False, ``detail`` the
    problem); ``root`` is the configured state root (``None`` when it could not
    be resolved) and ``problem`` is ``productive_root_problem``'s answer.
    """

    code = UNMARKED_PRODUCTION_ROOT

    def __init__(self, path: Path, root: Optional[Path], problem: str) -> None:
        where = path if root is None else root / PRODUCTIVE_MARKER_NAME
        super().__init__(
            path, ProductiveMarker(where, False, problem),
            MarkedStateReason.UNMARKED_PRODUCTION_ROOT,
            f"lies in the configured state root {root if root is not None else '(unresolved)'} "
            f"of the active production release, which is not admitted: {problem}. "
            "Production never treats its own state root as development state: "
            f"the operator places a valid {PRODUCTIVE_MARKER_NAME} at that root "
            "(or points paths.data_dir at the marked root)",
        )
        self.root = root
        self.problem = problem


class MarkedStoreMissing(MarkedStateError):
    """Admitted productive state, but the store file does not exist.

    An absent productive store is a lost store, not an empty one: an ordinary
    open never creates it (provisioning is an explicit operation).
    """

    code = STORE_MISSING


def admit_state_path(path: str | Path) -> Optional[ProductiveMarker]:
    """Admit ``path`` for an ordinary store open, or raise ``MarkedStateRefused``.

    ``None``: no marker above ``path`` -- dev/test state, opened as before. A
    returned marker: productive state this code may open, never create.

    One exception to ``None`` (BL-203 F203-08): when this code is the active
    production release and its configured state root is absent or has no
    valid marker of its own (``productive_root_problem``), a path inside that
    root is refused with ``UnmarkedProductionRoot`` (``UNMARKED_PRODUCTION_ROOT``)
    instead of being treated as development state. A failure while judging
    refuses too. Paths outside the configured root, and all code that is not
    the active release, are unchanged.

    A marked path is admitted only when all three hold: the marker is valid,
    this code is the active production release (``is_production_root``), and
    the marked root is the state root this release is configured for -- a
    rehearsal's or any other marked root is foreign even to production code.

    Code with a generation id (``generation_id``: a capable tree) is then held
    to its own generation (``GenerationRefused``, each its own code):

    * a path in its own generation: admitted only if that generation has no
      freeze record (else ``GENERATION_FROZEN``) and is valid and COMPLETE
      (``store_generation.validity_problem``, else ``GENERATION_INCOMPLETE``);
    * a path in another generation, or a base store of a generation role
      (``store_generation.is_base_store``): ``FOREIGN_GENERATION``;
    * any other path (shared roles, operator files): admitted as before.

    Code without a generation id is admitted as before generations existed.

    Build admission (``_admit_build``): code that is not the active release
    is admitted ONLY to paths inside its own generation while that
    generation is BUILDING and a ``generation_build.BuildContext`` is open in
    this process, re-checked at every admission. Every other path of such
    code is refused as before (``NOT_PRODUCTION_ROOT``).

    Marker, ``current``, manifest, capability file, generation record and
    freeze record are re-read on every call, so a marker placed or a release
    switched while a process runs counts from the next open. No environment
    variable, flag or argument changes the verdict.
    """
    given = Path(path)
    marker = productive_marker(given)
    if marker is None:
        _refuse_unmarked_production_root(given)
        return None
    if not marker.valid:
        raise MarkedStateRefused(
            given, marker, MarkedStateReason.INVALID_MARKER,
            f"under a productive state root whose marker is {marker.detail} "
            f"({marker.path}); an invalid marker still protects its root",
        )
    if not is_production_root():
        why = _admit_build(given, marker)
        if why is None:
            return marker
        raise MarkedStateRefused(
            given, marker, MarkedStateReason.NOT_PRODUCTION,
            f"lies under a productive state root ({marker.path}) and this "
            f"code is not the active production release{why}",
        )
    try:
        configured = resolve_state_root().resolve()
        marked = marker.path.parent.resolve()
    except (OSError, RuntimeError) as error:
        raise MarkedStateRefused(
            given, marker, MarkedStateReason.FOREIGN_ROOT,
            f"state root not resolvable ({error})",
        ) from error
    if os.path.normcase(str(configured)) != os.path.normcase(str(marked)):
        raise MarkedStateRefused(
            given, marker, MarkedStateReason.FOREIGN_ROOT,
            f"lies under the productive state root {marked}, not under this "
            f"release's configured state root {configured}",
        )
    _admit_generation(given, marker, configured)
    return marker


def _refuse_unmarked_production_root(given: Path) -> None:
    """The F203-08 arm of ``admit_state_path`` for a path with no marker above it.

    Returns (``admit_state_path`` then answers ``None``, as before) unless
    ``productive_root_problem`` names a problem AND ``given`` lies inside the
    configured state root, in its resolved or absolute spelling, measured
    against the root's configured or resolved spelling. Then, or when placing
    ``given`` against the root fails, raises ``UnmarkedProductionRoot``.
    """
    # Outside the catch-all: code that is not the active release must never be
    # refused because an unrelated error was raised; ``productive_root_problem``
    # answers every failure of its own judgement as a problem.
    problem = productive_root_problem()
    if problem is None:
        return
    root: Optional[Path] = None
    try:
        root = resolve_state_root()
        absolute = Path(os.path.abspath(given))
        paths = (absolute, absolute.resolve())
        roots = (Path(os.path.abspath(root)), root.resolve())
        if all(_below(p, r) is None for p in paths for r in roots):
            return                              # outside the state root: unchanged
    except Exception as error:  # noqa: BLE001 - a failed judgement refuses, never passes
        problem = (f"the admission of {given} could not be judged "
                   f"({type(error).__name__}: {error})")
    raise UnmarkedProductionRoot(given, root, problem)


_BUILD_MODULE = "Gepetto.persistence.generation_build"


def _admit_build(given: Path, marker: ProductiveMarker) -> Optional[str]:
    """Build admission for code that is not the active release.

    ``None`` admits ``given``: a build context (``generation_build``) is open
    in this process, its ``recheck()`` passes now, the marked root is the
    configured state root, ``given`` lies inside the context's target -- this
    release's own generation, in both its resolved and its absolute spelling
    -- and that generation is BUILDING (``store_generation.building_problem``)
    and not frozen. Otherwise the text that ``admit_state_path`` appends to
    its refusal: empty without a context (the message is as before), else why.

    The context is looked up in ``sys.modules``, never imported: a process
    that did not open one has none, and this module stays free of the
    migration-admission import graph.
    """
    module = sys.modules.get(_BUILD_MODULE)
    context = module.open_context() if module is not None else None
    if context is None:
        return ""
    try:
        context.recheck()
    except MarkedStateError as error:
        return f"; build admission: the build context no longer holds ({error})"
    try:
        configured = resolve_state_root().resolve()
        marked = marker.path.parent.resolve()
    except (OSError, RuntimeError) as error:
        return f"; build admission: state root not resolvable ({error})"
    if os.path.normcase(str(configured)) != os.path.normcase(str(marked)):
        return f"; build admission: {marked} is not the configured state root {configured}"
    target = context.target
    absolute = Path(os.path.abspath(given))
    try:
        resolved = absolute.resolve()
    except (OSError, RuntimeError) as error:
        return f"; build admission: path not resolvable ({error})"
    if any(not _below(spelling, target) for spelling in (resolved, absolute)):
        return f"; build admission: only paths inside {target} are admitted"
    gid, commit = context.identity.root.name, context.identity.commit
    frozen = _generation.freeze_problem(_generation.freeze_record_path(context.identity.root, gid))
    if frozen is not None:
        return f"; build admission: the generation is frozen: {frozen}"
    problem = _generation.building_problem(target, release_id=gid, commit=commit)
    if problem is not None:
        return f"; build admission: {target} is not BUILDING: {problem}"
    return None


def _below(path: Path, root: Path) -> Optional[list[str]]:
    """The components of ``path`` below ``root`` (case-insensitive), or ``None``."""
    text, base = str(path), str(root)
    prefix = base if base.endswith(os.sep) else base + os.sep
    if os.path.normcase(text) == os.path.normcase(base):
        return []
    if not os.path.normcase(text).startswith(os.path.normcase(prefix)):
        return None
    return text[len(prefix):].split(os.sep)


def _admit_generation(given: Path, marker: ProductiveMarker, state: Path) -> None:
    """The store-generation rules of ``admit_state_path`` (see there).

    ``state`` is the resolved, configured state root the marker sits on.
    Returns when ``given`` is admitted, raises ``GenerationRefused`` otherwise.
    """
    ident = _generation_identity()
    if ident is None:
        return                                  # not capable: as before
    gid = ident.root.name
    own = state / _generation.GENERATIONS_DIR_NAME / gid
    absolute = Path(os.path.abspath(given))
    spellings = [absolute]
    try:
        spellings.insert(0, absolute.resolve())
    except (OSError, RuntimeError):
        pass
    parts = next((p for p in (_below(s, state) for s in spellings) if p is not None), None)
    if parts is None:
        raise GenerationRefused(
            given, marker, MarkedStateReason.FOREIGN_GENERATION,
            f"cannot be placed below the state root {state}; this release "
            f"opens only its own store generation {own}",
        )
    if not parts:
        return                                  # the root itself: no store
    head = parts[0].lower()
    if head == _generation.GENERATIONS_DIR_NAME:
        if len(parts) < 2 or os.path.normcase(parts[1]) != os.path.normcase(gid):
            where = (f"the store generation {parts[1]!r}" if len(parts) >= 2
                     else "the generations directory itself")
            raise GenerationRefused(
                given, marker, MarkedStateReason.FOREIGN_GENERATION,
                f"lies in {where}, not in this release's store generation {own}",
            )
        frozen = _generation.freeze_problem(
            _generation.freeze_record_path(ident.root, gid))
        if frozen is not None:
            raise GenerationRefused(
                given, marker, MarkedStateReason.GENERATION_FROZEN,
                f"this release's store generation {own} is frozen: {frozen}",
            )
        problem = _generation.validity_problem(own, release_id=gid, commit=ident.commit)
        if problem is not None:
            raise GenerationRefused(
                given, marker, MarkedStateReason.GENERATION_INCOMPLETE,
                f"this release's store generation {own} is not valid and "
                f"COMPLETE: {problem}",
            )
        return
    if head in GENERATION_ROLES and _generation.is_base_store(head, parts[1:]):
        raise GenerationRefused(
            given, marker, MarkedStateReason.FOREIGN_GENERATION,
            f"is part of the base {head} store under {state / parts[0]}; this "
            f"release keeps {head} in its store generation {own}",
        )
