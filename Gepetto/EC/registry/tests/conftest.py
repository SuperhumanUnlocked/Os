# ---
# Header_Standard: "V1.4"
# Title: "Registry test fixtures — live-state write boundary"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests.Conftest"
# FilePath: "Gepetto/EC/registry/tests/conftest.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Package-wide autouse redirect of the registry default DB path into
#   tmp_path, so no test reaches the operator's live EC/registry/data tree —
#   neither the database nor the backups derived from it.
# DocID: "bl138-registry-tests-conftest-001"
# Visibility: "Visible"
# ---

"""Registry test fixtures — the live-state write boundary."""

import pytest


@pytest.fixture(autouse=True)
def _redirect_registry_default_db(tmp_path, monkeypatch):
    """BL-138 AP-4, reshaped by AP-X-3-FIX. Keep the package off live state.

    A test that constructs `RegistryStore()` — or drives the CLI without
    `--db`, which is the same thing one call deeper — resolves
    `store._DEFAULT_DB_PATH` and lands in the operator's real
    `Gepetto/EC/registry/data/`. Redirecting that one name moves the whole
    default chain into tmp_path.

    The chain now includes the backups: `tooling._auto_export` derives its
    directory from the store it was handed (`db_path.parent / "backups"`),
    so a test on a tmp_path DB is isolated by construction and a test on the
    default DB is isolated by this fixture. Before AP-X-3-FIX the backup
    directory was a module-level constant resolved from the *code* location,
    which no store path could redirect — this fixture patched that constant
    instead, and covered the backups without covering the DB beside them.

    Measured by `Gepetto/E3/tests/test_write_boundary.py` before any of this
    existed: a full-scope run created three live files —
    `TestDeleteInstance::test_delete_existing`,
    `TestExportImport::test_import_roundtrip` and
    `TestEdgeCases::test_export_then_import_preserves_all_fields` in
    `test_cli.py`. Nothing was rewritten or removed; the damage was file
    creation in a directory the operator restores from.

    Autouse and package-wide, because the invariant is "no test writes
    outside its tmp_path" — a per-module opt-in cannot carry that.
    """
    monkeypatch.setattr(
        "Gepetto.EC.registry.store._DEFAULT_DB_PATH",
        tmp_path / "default-registry-data" / "registry.db",
    )
