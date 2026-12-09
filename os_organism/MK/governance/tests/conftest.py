"""MK/governance test configuration: the governance DB templates."""

import shutil

import pytest

from os_organism.MK.governance.testing import (
    make_test_governance_db,
    provision_test_governance_db,
)
from os_organism.persistence.db_registry import db_file_name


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
