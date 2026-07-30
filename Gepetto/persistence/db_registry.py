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

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from Gepetto.persistence.runner import MigrationError, MigrationRunner

# db_registry.py -> persistence -> Gepetto -> D:\Lab (= repo root).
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


_DEFAULT_DB_REGISTRY: dict[str, DbSpec] = {
    "registry": DbSpec(
        name="registry",
        db_path=(
            _REPO_ROOT / "Gepetto" / "EC" / "registry"
            / "data" / "registry.db"
        ),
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
    ),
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
    "llmac": DbSpec(
        name="llmac",
        db_path=(
            _REPO_ROOT / "Gepetto" / "E3" / "llmac"
            / "data" / "llmac.db"
        ),
        migrations_dir=(
            _REPO_ROOT / "Gepetto" / "E3" / "llmac" / "migrations"
        ),
        seeds_dir=None,
        db_role="llmac_ledger",
        schema_owner="E3",
        manifest_path=(
            _REPO_ROOT / "Gepetto" / "E3" / "llmac"
            / "classification_manifest.yaml"
        ),
        # backups/, never seeds/: the baseline is a backup artifact of an
        # append-only ledger, not curated content to reseed a fresh DB from.
        baseline_path=(
            _REPO_ROOT / "Gepetto" / "E3" / "llmac" / "backups"
            / "llmac_baseline.json"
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
