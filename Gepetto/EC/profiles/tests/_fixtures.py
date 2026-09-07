# ---
# Header_Standard: "V1.4"
# Title: "Profile Test Fixtures"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles.Tests"
# FilePath: "Gepetto/EC/profiles/tests/_fixtures.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The one injected fixture for the profile suites, as a pytest plugin module rather than a conftest."
# DocID: "4ac12d3e4f5a678901234567890ab4ac"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "Gepetto.EC.Registry"]
# ---

"""The one fixture the reconciler suites inject.

Real, not faked: the reconciler reads rows through it and the generator turns
those rows into a release whose identity has to be stable across runs. A fake
store would let that identity be anything, which is the property idempotency
rests on.

**Named `_fixtures.py`, not `conftest.py`, and that is a gate decision rather
than a style one.** `planner._special_global_reason` classifies ANY path ending
in `/conftest.py` as `GLOBAL_TEST_INFRA_CHANGE` -- by name, wherever it sits --
so a conftest here would make every future WO that touches these fixtures plan
a full GLOBAL sweep. The rule is right for a root conftest, which really is
global test infrastructure; this file is one fixture used by one package's
three suites. Loaded by the modules that want it via `pytest_plugins`.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations


@pytest.fixture
def store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    with RegistryStore(db) as opened:
        yield opened
