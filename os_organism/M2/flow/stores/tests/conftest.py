"""M2/flow store test configuration: the access.db template."""

import shutil
from pathlib import Path

import pytest

from os_organism.EC.file_service.test_support import apply_access_migrations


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
