"""M2/flow store test configuration: the `tier_b` marker and the access.db template."""

import shutil
from pathlib import Path

import pytest

from Gepetto.EC.file_service.test_support import apply_access_migrations


def pytest_configure(config):
    # T1/T2 plans deselect `tier_b` (`-m "not tier_b"`); only the T3 full run
    # and a manual run without `-m` execute these tests.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


@pytest.fixture(scope="module")
def access_db_template(tmp_path_factory):
    """``access_db_template(target)`` byte-copies a migrated access.db built once per module."""
    db = tmp_path_factory.mktemp("access_template") / "access.db"
    apply_access_migrations(db)
    leftovers = sorted(p.name for p in db.parent.iterdir() if p != db)
    assert leftovers == [], f"template left sidecars: {leftovers}"

    def _copy(target: Path) -> Path:
        shutil.copyfile(db, target)
        return target

    return _copy
