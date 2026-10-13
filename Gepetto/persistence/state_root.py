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

Only ``resolve_state_root`` reads config; every other function here is a pure
join on its result, so the layout below is one fact per path and cannot drift
between a database and the backups beside it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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
_REGISTRY_DIR_NAME = "registry"
_REGISTRY_DB_NAME = "registry.db"
_BACKUPS_DIR_NAME = "backups"
_SNAPSHOTS_DIR_NAME = "snapshots"
_BINDING_FILE_NAME = "deployment_targets.yaml"

# Memoized resolution, keyed by the bundle_root argument. A process resolves
# the config once: ``RegistryStore()`` is constructed at 11 sites and re-reading
# runtime.json per construction would make config I/O a per-store cost. ``None``
# (the ordinary case: resolve BundleRoot by marker) is its own key, so an
# explicit bundle_root in a test never returns the ambient answer or poisons it.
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
    ``<BundleRoot>/var/data/<role>``. A pure join -- nothing is created.
    """
    if role not in STORE_ROLES:
        raise ValueError(
            f"unknown store role {role!r}; expected one of {sorted(STORE_ROLES)}"
        )
    return resolve_state_root(bundle_root=bundle_root) / role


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
    """Who the running code is, read from its release manifest."""

    root: Path
    tag: str
    commit: str
    source_digest: str
    tree_digest: str
    lock_digest: str


def _code_root() -> Path:
    """The directory holding the ``Gepetto`` package this module runs from.

    Anchored on ``__file__`` and nothing else. ``config.loader`` resolves
    BundleRoot through ``GEPETTO_ROOT`` first, and an environment variable
    must never be what makes a root productive -- so the release root is the
    executing code's own location, not the configured bundle's.
    """
    return Path(__file__).resolve().parents[2]


def release_identity(*, root: Optional[Path] = None) -> Optional[ReleaseIdentity]:
    """The release identity of ``root`` (default: the executing code's root).

    ``None`` when there is no ``release.json`` -- a development checkout.
    Raises ``ReleaseManifestError`` when the file exists but is unreadable,
    not JSON, or not manifest v1 (wrong ``schema_version``, a missing or extra
    key, an empty identity field). ``root`` is a test seam; production passes
    nothing.
    """
    base = (_code_root() if root is None else Path(root)).resolve()
    manifest = base / _RELEASE_MANIFEST_NAME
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
    if not isinstance(data, dict):
        raise ReleaseManifestError(manifest, "not a JSON object")

    missing = sorted(_RELEASE_KEYS - data.keys())
    extra = sorted(data.keys() - _RELEASE_KEYS)
    if missing or extra:
        parts = []
        if missing:
            parts.append(f"missing keys {missing}")
        if extra:
            parts.append(f"unknown keys {extra}")
        raise ReleaseManifestError(manifest, "; ".join(parts))
    version = data["schema_version"]
    if type(version) is not int or version != _RELEASE_SCHEMA_VERSION:
        raise ReleaseManifestError(
            manifest,
            f"schema_version {version!r}, expected {_RELEASE_SCHEMA_VERSION}",
        )
    for key in _IDENTITY_KEYS:
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            raise ReleaseManifestError(manifest, f"{key} must be a non-empty string")
    return ReleaseIdentity(root=base, **{key: data[key] for key in _IDENTITY_KEYS})


def _inside_vcs_tree(root: Path) -> bool:
    """True iff ``root`` or any ancestor holds a ``.git`` entry (file or dir).

    Filesystem only, no git subprocess: a ``.git`` FILE is how a linked
    worktree or a submodule marks itself, and either form means a branch
    switch or ``git clean`` can rewrite the tree this code runs from.
    """
    return any((p / ".git").exists() for p in (root, *root.parents))


def production_identity(
    *, root: Optional[Path] = None, bundle_root: Optional[Path] = None
) -> Optional[ReleaseIdentity]:
    """The release identity iff this is a production root, else ``None``.

    Production means all three: a valid release manifest beside the executing
    code, no ``.git`` entry at or above that root, and a state root that lies
    outside it. Fail-closed: a damaged manifest or an unresolvable state root
    answers ``None`` (not production, therefore refuse) -- the boot is where a
    damaged manifest stops the host (R-3), not a device-mutating call.

    No environment variable takes part: the root is the code's own location
    (``root`` is a test seam), and ``bundle_root`` only selects the config the
    state root is resolved from.
    """
    try:
        ident = release_identity(root=root)
    except ReleaseManifestError:
        return None
    if ident is None or _inside_vcs_tree(ident.root):
        return None
    try:
        state = resolve_state_root(bundle_root=bundle_root).resolve()
    except Exception:
        return None
    if state.is_relative_to(ident.root):
        return None
    return ident


def is_production_root(
    *, root: Optional[Path] = None, bundle_root: Optional[Path] = None
) -> bool:
    """The production predicate remote-mutating operations gate on.

    See ``production_identity``. The only grant of production authority:
    no ENV, no git, no override reaches it (``--allow-dev-root`` bypasses the
    gate at the caller; it never makes this answer True).
    """
    return production_identity(root=root, bundle_root=bundle_root) is not None
