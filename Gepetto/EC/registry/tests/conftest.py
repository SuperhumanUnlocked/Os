"""Registry test fixtures — the live-state write boundary."""

import pytest

from Gepetto.persistence import state_root


def pytest_configure(config):
    # Inert until the gate machinery declares it: today no lifecycle deselects
    # `tier_b`, so these tests still run at every level.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


@pytest.fixture(autouse=True)
def _no_live_governance_or_access(tmp_path_factory, monkeypatch):
    """BL-162 F162-23. No test here may reach the live governance/access store.

    The ambient state root is seeded to an EMPTY scratch dir, so a test that
    forgets to pass its scratch governance DB (`--governance-db` /
    `governance_db=`) resolves the DbSpec default into scratch and fails loudly
    with "MK governance DB not found" -- it can never fall through to the
    operator's store. Teardown also fails the test that let anything create a
    governance or access store under that root.
    """
    ambient = tmp_path_factory.mktemp("ambient-state")
    monkeypatch.setitem(state_root._CACHE, None, ambient)
    yield
    created = [role for role in ("governance", "access") if (ambient / role).exists()]
    assert not created, f"a test resolved the default {created} store; pass it explicitly"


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

    Measured by `<gepetto.devinfraRoot>/tests/drills/test_write_boundary.py` before any of this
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
