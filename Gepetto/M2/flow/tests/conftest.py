"""M2/flow test configuration: the `tier_b` marker and the access / governance DB templates."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling

# Stands in for the per-test workspace while the governance template is built;
# every copy has it replaced by that test's own workspace.
_PLACEHOLDER_ROOT = Path("C:/placeholder-workspace")


def pytest_configure(config):
    # T1/T2 plans deselect `tier_b` (`-m "not tier_b"`); only the T3 full run
    # and a manual run without `-m` execute these tests.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


def _no_sidecars(db: Path) -> Path:
    leftovers = sorted(p.name for p in db.parent.iterdir() if p != db)
    assert leftovers == [], f"template left sidecars: {leftovers}"
    return db


@pytest.fixture(scope="module")
def access_db_template(tmp_path_factory):
    """``access_db_template(target)`` byte-copies a migrated access.db built once per module."""
    db = tmp_path_factory.mktemp("access_template") / "access.db"
    apply_access_migrations(db)
    _no_sidecars(db)

    def _copy(target: Path) -> Path:
        shutil.copyfile(db, target)
        return target

    return _copy


@pytest.fixture(scope="module")
def governance_template(tmp_path_factory):
    """``governance_template(dest, workspace, activate=[...])`` copies a governance DB
    built once per module and roster into ``dest``, then roots every slot the
    template rooted at the placeholder at ``workspace``. Each test gets its own copy."""
    templates = {}

    def _copy(dest: Path, workspace: Path, *, activate) -> Path:
        key = repr(activate)
        if key not in templates:
            directory = tmp_path_factory.mktemp("governance_template")
            templates[key] = _no_sidecars(provision_test_governance_db(
                directory, default_workspace_root=_PLACEHOLDER_ROOT, activate=activate,
            ))
        target = dest / templates[key].name
        shutil.copyfile(templates[key], target)
        with closing(sqlite3.connect(target)) as conn:
            rooted = [row[0] for row in conn.execute(
                "SELECT client_id FROM clients WHERE workspace_root = ?",
                (str(_PLACEHOLDER_ROOT),),
            )]
        tooling = GovernanceTooling(target)
        for client_id in rooted:
            tooling.set_workspace_root(client_id, str(workspace), actor="test_fixture")
        return target

    return _copy
