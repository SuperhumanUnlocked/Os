# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Bootstrap Check"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/bootstrap.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Startup check: Registry DB exists, non-empty, backup staleness warning."
# DocID: "f5a6b7c8d9e0123456789012345f0123"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: []
# ---
"""
S0 Registry Bootstrap Check.

Verifies the Registry DB is ready for service consumption:
  1. DB file exists
  2. DB has data (models > 0, instances > 0)
  3. Backup staleness warning (optional)

Usage:
    python -m Gepetto.EC.registry.bootstrap --check
    python -m Gepetto.EC.registry.bootstrap --check --db path/to/registry.db

Exit codes:
    0 = OK (ready for service startup)
    1 = DB missing or empty (run migration first)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH

logger = logging.getLogger(__name__)

# Staleness threshold: warn if no backup newer than this
_STALENESS_HOURS = 24


def check_registry(db_path: Path | None = None) -> bool:
    """Check if Registry DB is ready for service startup.

    Returns True if OK, False if missing/empty.
    Logs warnings for backup staleness.
    """
    if db_path is None:
        db_path = _DEFAULT_DB_PATH

    # 1. DB file exists?
    if not db_path.exists():
        logger.error(
            "Registry DB not found: %s\n"
            "Run: python -m Gepetto.EC.registry.migrate "
            "--runtimes Gepetto/EC/router/config/runtimes.yaml.legacy "
            "--specs D:\\Lab\\Spark\\agent\\specs\\",
            db_path,
        )
        return False

    # 2. DB has data?
    #
    # Post-AP-a2 schema: profiles + runtime_instances (not models + instances).
    # count_models() intentionally returns 0 on v2 DBs (see store.py) — use
    # count_profiles() as the v2 primary-entity check.
    try:
        with RegistryStore(db_path) as store:
            n_profiles = store.count_profiles()
            n_instances = store.count_instances()
            schema_v = store.get_schema_version()
    except Exception as e:
        logger.error("Registry DB corrupt or unreadable: %s — %s", db_path, e)
        return False

    if n_profiles == 0 or n_instances == 0:
        logger.error(
            "Registry DB is empty (profiles=%d, instances=%d). "
            "Run migration first.",
            n_profiles, n_instances,
        )
        return False

    logger.info(
        "Registry OK: %d profiles, %d instances (schema v%d)",
        n_profiles, n_instances, schema_v,
    )

    # 3. Backup staleness warning
    _check_backup_staleness(db_path)

    return True


def _check_backup_staleness(db_path: Path) -> None:
    """Warn if the latest backup is older than threshold."""
    backup_dir = db_path.parent / "backups"
    if not backup_dir.exists():
        logger.warning(
            "No backup directory found at %s. "
            "Backups will be created automatically by the admin CLI.",
            backup_dir,
        )
        return

    backups = sorted(backup_dir.glob("*.json"), reverse=True)
    if not backups:
        logger.warning("No backup files found in %s.", backup_dir)
        return

    latest = backups[0]
    age_hours = (
        datetime.now(timezone.utc).timestamp() - latest.stat().st_mtime
    ) / 3600

    if age_hours > _STALENESS_HOURS:
        logger.warning(
            "Latest backup is %.1f hours old: %s. "
            "Consider running: python -m Gepetto.EC.registry.admin export",
            age_hours, latest.name,
        )
    else:
        logger.info("Latest backup: %s (%.1f hours ago)", latest.name, age_hours)


# =====================================================================
# CLI
# =====================================================================

def main():
    parser = argparse.ArgumentParser(
        description="S0 Registry Bootstrap Check",
    )
    parser.add_argument(
        "--check", action="store_true", required=True,
        help="Run bootstrap check",
    )
    parser.add_argument(
        "--db", type=Path, default=None,
        help="Custom DB path (default: standard location)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    ok = check_registry(args.db)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
