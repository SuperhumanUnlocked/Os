# ---
# Header_Standard: "V1.4"
# Title: "Persistence DB Registry"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/db_registry.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Neutral registry of managed databases (DbSpec, DEFAULT_DB_REGISTRY), the on-disk expected_version resolver, and the auto-snapshot hook factory. Import-light seam so EC/MK domains never import the CLI."
# DocID: "a1b2c3d4e5f67890123456789abc0010"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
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

from Gepetto.persistence.runner import MigrationError, MigrationRunner
from Gepetto.persistence.state_root import registry_db_path

# db_registry.py -> persistence -> Gepetto -> repo root.
#
# Still the anchor for the CODE-relative members of every DbSpec —
# migrations_dir, manifest_path, baseline_path and seeds_dir are source
# artifacts that travel with the checkout. Only `db_path` is live state, and
# for the registry it now comes from the configured state root instead.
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
    """

    name: str
    db_path: Path
    migrations_dir: Path
    seeds_dir: Path | None
    db_role: str
    schema_owner: str
    manifest_path: Path | None = None
    baseline_path: Path | None = None


# Built spec, cached against the path it was built from (see below).
_REGISTRY_SPEC_CACHE: tuple[Path, DbSpec] | None = None


def _registry_spec() -> DbSpec:
    """The registry DbSpec, with ``db_path`` resolved from the state root.

    Built on access rather than at import: resolving the state root reads the
    runtime config, and this module is the import-light seam every EC/MK domain
    pulls in. An import-time constant here would make `import db_registry` a
    config read — and would freeze the answer before a test could redirect it.

    The result is cached against the path it was built from, so repeated access
    returns the same object (call sites `dataclasses.replace` it) while a
    ``reset_state_root_cache`` that genuinely moves the root is still followed.
    """
    global _REGISTRY_SPEC_CACHE
    db_path = registry_db_path()
    if _REGISTRY_SPEC_CACHE is not None and _REGISTRY_SPEC_CACHE[0] == db_path:
        return _REGISTRY_SPEC_CACHE[1]
    spec = DbSpec(
        name="registry",
        db_path=db_path,
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry" / "migrations"
        ),
        seeds_dir=None,
        db_role="registry",
        schema_owner="EC",
        manifest_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry" / "seeds"
            / "registry_baseline.json"
        ),
    )
    _REGISTRY_SPEC_CACHE = (db_path, spec)
    return spec


# The specs whose db_path is NOT yet on the state root. BL-050 AP-3 moved the
# registry only; governance and access keep their code-relative live state and
# are deliberately untouched here (each is its own domain's move to make).
_STATIC_DB_REGISTRY: dict[str, DbSpec] = {
    "governance": DbSpec(
        name="governance",
        db_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance"
            / "data" / "governance.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "migrations"
        ),
        seeds_dir=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "seeds"
        ),
        db_role="governance",
        schema_owner="MK",
        manifest_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance"
            / "classification_manifest.yaml"
        ),
        baseline_path=(
            _REPO_ROOT / "Gepetto" / "MK" / "governance" / "seeds"
            / "governance_baseline.json"
        ),
    ),
    "access": DbSpec(
        name="access",
        db_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "file_service"
            / "data" / "access.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "EC" / "file_service" / "migrations"
        ),
        seeds_dir=None,
        db_role="access",
        schema_owner="EC",
    ),
}

# Names in registry order. `registry` first as before, so `sorted()`-free
# iteration and the CLI's `--db` choice list keep their previous shape.
_DB_NAMES = ("registry", *_STATIC_DB_REGISTRY)


class _DbRegistry(Mapping[str, DbSpec]):
    """Read-only registry of managed databases, ``registry`` resolved lazily.

    A ``Mapping`` rather than a ``dict`` so the one spec whose ``db_path`` is
    configuration (``registry``) is built on access, while the rest stay the
    import-time constants they were. Every consumer form already in use --
    ``reg[name]``, ``name in reg``, ``sorted(reg)``, ``reg.keys()``,
    passing it whole into ``main(db_registry=...)`` -- works unchanged; the
    only capability withdrawn is mutation, which nothing did.
    """

    __slots__ = ()

    def __getitem__(self, name: str) -> DbSpec:
        if name == "registry":
            return _registry_spec()
        return _STATIC_DB_REGISTRY[name]

    def __iter__(self):
        return iter(_DB_NAMES)

    def __len__(self) -> int:
        return len(_DB_NAMES)

    def __repr__(self) -> str:
        # Deliberately does NOT resolve `registry`: a repr in a log line or a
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
        from Gepetto.persistence.snapshot_producer import produce_auto_snapshot

        produce_auto_snapshot(
            db_path=db_path,
            expected_version=expected,
            db_role=spec.db_role,
            schema_owner=spec.schema_owner,
            db_name=spec.name,
            reason=operation,
        )

    return _hook
