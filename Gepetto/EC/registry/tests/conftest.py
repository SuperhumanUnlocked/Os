# ---
# Header_Standard: "V1.4"
# Title: "Registry test fixtures — backup write boundary"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests.Conftest"
# FilePath: "Gepetto/EC/registry/tests/conftest.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Package-wide autouse redirect of the registry pre-destructive backup
#   directory into tmp_path, so no test writes the operator's live
#   EC/registry/data/backups tree.
# DocID: "bl138-registry-tests-conftest-001"
# Visibility: "Visible"
# ---

"""Registry test fixtures — the backup write boundary."""

import pytest


@pytest.fixture(autouse=True)
def _redirect_registry_backups(tmp_path, monkeypatch):
    """BL-138 AP-4. Keep `_auto_export` off the operator's live backups tree.

    `tooling._BACKUP_DIR` is a module-level constant derived from
    `store._DEFAULT_DB_PATH`, so it resolves CODE-relative and every destructive
    tooling call writes a JSON snapshot into the real
    `Gepetto/EC/registry/data/backups/` unless something redirects it. Two
    modules in this package already did so from their own autouse fixtures
    (`test_import_baseline.py`, `test_tooling_snapshot_hook.py`) — which is
    exactly the shape that let FI-1 hide in M2: per-module cover leaves every
    sibling module uncovered.

    Measured by `Gepetto/E3/tests/test_write_boundary.py` before this fixture
    existed: a full-scope run created three live files —
    `TestDeleteInstance::test_delete_existing`,
    `TestExportImport::test_import_roundtrip` and
    `TestEdgeCases::test_export_then_import_preserves_all_fields` in
    `test_cli.py`. Nothing was rewritten or removed; the damage was file
    creation in a directory the operator restores from.

    Autouse and package-wide, because the invariant is "no test writes outside
    its tmp_path" — a per-module opt-in cannot carry that. The two module-local
    fixtures stay: they are harmless, and removing them would be a change this
    AP has no reason to make.
    """
    monkeypatch.setattr(
        "Gepetto.EC.registry.tooling._BACKUP_DIR", tmp_path / "registry-backups"
    )
