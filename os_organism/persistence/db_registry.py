"""
Persistence DB registry — the neutral, import-light seam that names the managed
databases and resolves their expected schema version.

Holds ``DbSpec``, the default registry, ``expected_version`` (reuses
``discover_migrations`` so its checks apply uniformly), and
``make_auto_snapshot_hook`` — the factory EC/MK domain composition sites import
to build their post-write auto-snapshot hook. Kept free of ``argparse``/``sys``
and of the CLI so importing this module from a domain layer pulls in no command
machinery. The snapshot producer is imported lazily inside the hook, so module
import triggers no snapshot/recovery import.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from os_organism.persistence.runner import MigrationError, MigrationRunner
from os_organism.persistence.state_root import registry_db_path, store_dir

# db_registry.py -> persistence -> os_organism -> repo root.
#
# Still the anchor for the CODE-relative members of every DbSpec —
# migrations_dir, manifest_path, baseline_path and seeds_dir are source
# artifacts that travel with the checkout. Only `db_path` is live state, and
# for every DB it comes from the configured state root instead.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


# ==========================================================================
# DB registry
# ==========================================================================


@dataclass(frozen=True)
class DbSpec:
    """Static description of one managed database.

    Non-obvious semantics:
        db_path        need not exist at CLI-build time -> ``status`` reports
                       ``DB_MISSING``.
        migrations_dir must exist; may be empty -> ``status`` reports a
                       configuration error.
        seeds_dir      ``None`` if the DB has no seeds.
        db_role/schema_owner  authoritative identity stamp (role + owning
                       domain, e.g. ``registry`` / ``EC``).
        manifest_path/baseline_path  ``None`` if the DB has no baseline yet.
        boot_gate      ``False`` for a DB the boot never waits on: ``preflight``
                       and ``status`` observe it (``NOT_BOOT_GATED``) but run no
                       recovery or migration for it. ``status`` counts a non-OK
                       observation in its exit code; ``preflight`` never does.
    """

    name: str
    db_path: Path
    migrations_dir: Path
    seeds_dir: Path | None
    db_role: str
    schema_owner: str
    manifest_path: Path | None = None
    baseline_path: Path | None = None
    boot_gate: bool = True


def db_file_name(role: str) -> str:
    """The file name of ``role``'s database (``<role>.db``). Pure: reads no config.

    For callers that place a scratch copy of a store in a directory they own
    (test fixtures, sandboxes, reconstruction workdirs); the live location is
    always ``DEFAULT_DB_REGISTRY[role].db_path``.
    """
    return f"{role}.db"


# The access store's payload directory, a sibling of access.db in its data dir.
ACCESS_PAYLOAD_DIR_NAME = "pending_payloads"


def access_payload_dir(data_dir: Path) -> Path:
    """The pending-write payload directory inside an access data directory."""
    return Path(data_dir) / ACCESS_PAYLOAD_DIR_NAME


def _store_db_path(role: str) -> Path:
    """``store_dir(role)/<role>.db`` -- the one layout every non-registry DB uses.

    ``store_dir`` decides the directory: ``<state root>/<role>``, or for a
    generation role of code with a store generation
    ``<state root>/generations/<id>/<role>``.
    """
    return store_dir(role) / db_file_name(role)


def _registry_spec(db_path: Path) -> DbSpec:
    return DbSpec(
        name="registry",
        db_path=db_path,
        migrations_dir=(
            _REPO_ROOT / "os_organism" / "EC" / "registry" / "migrations"
        ),
        seeds_dir=None,
        db_role="registry",
        schema_owner="EC",
        manifest_path=(
            _REPO_ROOT / "os_organism" / "EC" / "registry"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "os_organism" / "EC" / "registry" / "seeds"
            / "registry_baseline.json"
        ),
    )


def _governance_spec(db_path: Path) -> DbSpec:
    return DbSpec(
        name="governance",
        db_path=db_path,
        migrations_dir=(
            _REPO_ROOT / "os_organism" / "MK" / "governance" / "migrations"
        ),
        seeds_dir=(
            _REPO_ROOT / "os_organism" / "MK" / "governance" / "seeds"
        ),
        db_role="governance",
        schema_owner="MK",
        manifest_path=(
            _REPO_ROOT / "os_organism" / "MK" / "governance"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "os_organism" / "MK" / "governance" / "seeds"
            / "governance_baseline.json"
        ),
    )


def _access_spec(db_path: Path) -> DbSpec:
    return DbSpec(
        name="access",
        db_path=db_path,
        migrations_dir=(
            _REPO_ROOT / "os_organism" / "EC" / "file_service" / "migrations"
        ),
        seeds_dir=None,
        db_role="access",
        schema_owner="EC",
    )


def _assessment_spec(db_path: Path) -> DbSpec:
    # Registered so snapshot hooks, restore gates and `status` reach it through
    # the same mechanics as every other DB -- but never a boot gate (PL ruling,
    # BL-157): the assessment CLI migrates on first use, the boot never waits
    # on it. No seeds, no baseline.
    return DbSpec(
        name="assessment",
        db_path=db_path,
        migrations_dir=(
            _REPO_ROOT / "os_organism" / "E3" / "assessment" / "migrations"
        ),
        seeds_dir=None,
        db_role="assessment",
        schema_owner="E3",
        boot_gate=False,
    )


# name -> (db_path resolver, spec builder). Every `db_path` is live state on
# the configured root; every other member is code-relative.
_SPEC_SOURCES: dict[str, tuple[Callable[[], Path], Callable[[Path], DbSpec]]] = {
    "registry": (lambda: registry_db_path(), _registry_spec),
    "governance": (lambda: _store_db_path("governance"), _governance_spec),
    "access": (lambda: _store_db_path("access"), _access_spec),
    "assessment": (lambda: _store_db_path("assessment"), _assessment_spec),
}

# Names in registry order. `registry` first as before, so `sorted()`-free
# iteration and the CLI's `--db` choice list keep their previous shape.
_DB_NAMES = tuple(_SPEC_SOURCES)

# Built specs, each cached against the path it was built from (see below).
_SPEC_CACHE: dict[str, tuple[Path, DbSpec]] = {}


def _spec(name: str) -> DbSpec:
    """The DbSpec for ``name``, with ``db_path`` resolved from the state root.

    Built on access rather than at import: resolving the state root reads the
    runtime config, and this module is the import-light seam every EC/MK domain
    pulls in. An import-time constant here would make `import db_registry` a
    config read — and would freeze the answer before a test could redirect it.

    The result is cached against the path it was built from, so repeated access
    returns the same object (call sites `dataclasses.replace` it) while a
    ``reset_state_root_cache`` that genuinely moves the root is still followed.
    """
    resolve, build = _SPEC_SOURCES[name]
    db_path = resolve()
    cached = _SPEC_CACHE.get(name)
    if cached is not None and cached[0] == db_path:
        return cached[1]
    spec = build(db_path)
    _SPEC_CACHE[name] = (db_path, spec)
    return spec


class _DbRegistry(Mapping[str, DbSpec]):
    """Read-only registry of managed databases, every spec resolved lazily.

    A ``Mapping`` rather than a ``dict`` so each spec's ``db_path`` -- which is
    configuration -- is built on access. Every consumer form already in use --
    ``reg[name]``, ``name in reg``, ``sorted(reg)``, ``reg.keys()``,
    passing it whole into ``main(db_registry=...)`` -- works unchanged; the
    only capability withdrawn is mutation, which nothing did.
    """

    __slots__ = ()

    def __getitem__(self, name: str) -> DbSpec:
        if name not in _SPEC_SOURCES:
            raise KeyError(name)
        return _spec(name)

    def __iter__(self):
        return iter(_DB_NAMES)

    def __len__(self) -> int:
        return len(_DB_NAMES)

    def __repr__(self) -> str:
        # Deliberately resolves nothing: a repr in a log line or a
        # debugger must not be the thing that triggers a config read.
        return f"{type(self).__name__}({', '.join(_DB_NAMES)})"


_DEFAULT_DB_REGISTRY: Mapping[str, DbSpec] = _DbRegistry()


# Public alias so tests read the one expected_version source
# (DEFAULT_DB_REGISTRY[name] + expected_version); internal call sites keep
# the _ name.
DEFAULT_DB_REGISTRY = _DEFAULT_DB_REGISTRY


# ==========================================================================
# Shared helpers
# ==========================================================================


def _expected_version(spec: DbSpec) -> int:
    """Highest migration version on disk for ``spec``.

    Reuses ``discover_migrations`` so its checks (format, contiguity,
    duplicates, version >= 1) apply uniformly to CLI and execution.
    Raises ``MigrationError`` if ``migrations_dir`` is missing/empty
    (clean message)/malformed.
    """
    runner = MigrationRunner(spec.db_path, spec.migrations_dir)
    migrations = runner.discover_migrations()
    if not migrations:
        raise MigrationError(
            f"No migrations configured (migrations_dir is empty): "
            f"{spec.migrations_dir}"
        )
    return migrations[-1].version


# Public alias for tests; internal callers keep the _ name.
expected_version = _expected_version


def make_auto_snapshot_hook(role: str, db_path: Path) -> Callable[[str], None]:
    """Build a best-effort ``tag="auto"`` curation snapshot hook for ``role``'s
    DB at ``db_path``, bound to that role's production schema version + L0
    identity. Returns a ``Callable[[str], None]`` a write-facade calls
    post-success with the operation name (e.g. ``"add_instance"``).

    Spec resolution lives here at the composition seam so the EC/MK domain
    facades never import a CLI module — they only receive the hook. The
    snapshot producer is imported lazily inside the hook, so importing this
    module pulls in no snapshot machinery. The hook is a no-op when the role
    has no migrations configured.
    """
    db_path = Path(db_path)
    spec = _DEFAULT_DB_REGISTRY[role]
    try:
        expected = _expected_version(spec)
    except MigrationError:
        return lambda operation: None

    def _hook(operation: str) -> None:
        from os_organism.persistence.snapshot_producer import produce_auto_snapshot

        produce_auto_snapshot(
            db_path=db_path,
            expected_version=expected,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            db_name=spec.name,
            reason=operation,
        )

    return _hook
