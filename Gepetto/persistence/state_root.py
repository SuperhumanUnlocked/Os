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

import subprocess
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
# Externality predicate
# ==========================================================================


def _git_toplevel(path: Path) -> Optional[Path]:
    """Worktree root containing ``path``, or ``None`` if it is not in one.

    ``--show-toplevel`` rather than a ``.git`` walk, so a linked worktree and a
    submodule answer the same way ``git`` itself would.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    top = completed.stdout.strip()
    if not top:
        return None
    try:
        return Path(top).resolve()
    except OSError:
        return None


def _common_git_dir(worktree: Path) -> Optional[str]:
    """Shared git directory of ``worktree`` -- identity of the *repository*.

    ``None`` on any failure. The caller compares two of these and treats an
    equal result as "same repository", so a double failure lands on the
    refusing side rather than declaring an unknown root external.
    """
    try:
        completed = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "--path-format=absolute",
             "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    top = completed.stdout.strip()
    if not top:
        return None
    try:
        return str(Path(top).resolve())
    except OSError:
        return None


def is_external_state_root(*, bundle_root: Optional[Path] = None) -> bool:
    """True iff the resolved state root lies outside every worktree of this repo.

    The predicate a remote-mutating operation gates on: writing to a state root
    that sits *inside* a checkout means an operator's ``git clean`` or branch
    switch is a data-loss event, so those operations stay fail-closed until the
    root is genuinely external.

    Conservative by design -- every uncertainty answers ``False`` (not external,
    therefore refuse). A root that does not exist yet is judged by its nearest
    existing ancestor: the directory a first write would create it under is the
    honest subject of the question, and answering ``True`` for an absent path
    would let the fail-closed gate open on a typo.
    """
    try:
        root = resolve_state_root(bundle_root=bundle_root).resolve()
    except Exception:
        return False

    # The repo this code is checked out in. If that cannot be determined there
    # is no containment question to answer safely -> refuse.
    repo_root = _git_toplevel(Path(__file__).resolve().parent)
    if repo_root is None:
        return False

    probe = root
    while not probe.exists():
        parent = probe.parent
        if parent == probe:
            return False
        probe = parent

    root_worktree = _git_toplevel(probe)
    if root_worktree is None:
        # Outside version control entirely -- the productive case.
        return True

    # Inside *a* worktree. External only if it is some other repository, judged
    # by the common git directory: linked worktrees of this repo share it while
    # holding different toplevels, so comparing toplevels alone would call a
    # sibling worktree of this same repo "external".
    return _common_git_dir(root_worktree) != _common_git_dir(repo_root)
