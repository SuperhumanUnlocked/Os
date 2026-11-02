"""MK/governance test configuration: the `tier_b` marker and the governance DB templates."""

import shutil

import pytest

from Gepetto.MK.governance.testing import (
    make_test_governance_db,
    provision_test_governance_db,
)
from Gepetto.persistence.db_registry import db_file_name


def pytest_configure(config):
    # T1/T2 plans deselect `tier_b` (`-m "not tier_b"`); only the T3 full run
    # and a manual run without `-m` execute these tests.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


@pytest.fixture(scope="module")
def governance_template(tmp_path_factory):
    """Copy a governance DB built once per module and roster into a test directory.

    ``governance_template(dest)`` copies the seeded DB of
    ``make_test_governance_db``; ``governance_template(dest, clients=[...])``
    copies the bootstrap-only DB of ``provision_test_governance_db`` with
    those clients. Each test gets its own byte copy; the template is never
    handed out.
    """
    templates = {}

    def _copy(dest, *, clients=None):
        key = None if clients is None else tuple(clients)
        if key not in templates:
            directory = tmp_path_factory.mktemp("governance_template")
            if key is None:
                db = make_test_governance_db(directory)
            else:
                db = provision_test_governance_db(directory, clients=key)
            leftovers = sorted(p.name for p in directory.iterdir() if p != db)
            assert leftovers == [], f"template left sidecars: {leftovers}"
            templates[key] = db
        target = dest / db_file_name("governance")
        shutil.copyfile(templates[key], target)
        return target

    return _copy
