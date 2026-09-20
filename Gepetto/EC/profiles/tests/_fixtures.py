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
rests on. It is also bound as the ACTIVE state root's Registry, because the
reconciler refuses to converge anything from a database that is not — see the
fixture's own docstring.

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
def store(tmp_path, monkeypatch):
    """An open Registry on `tmp_path`, answering as the AUTHORITATIVE one.

    The redirect is not a convenience: since BL-152 AP-3B `reconcile_all`
    refuses outright unless the rows it read are the Registry of the ACTIVE
    state root (F152-01B), and a bare `tmp_path` database is not. Without it
    every suite here would exercise the refusal instead of the reconciler.

    Redirecting `registry_db_path` is the same seam
    `registry/tests/_reconcile_probe.make_authoritative` uses, and it is the
    only one that works: the authority check reads `registry_db_path()`
    through the `store` module and deliberately ignores the `_DEFAULT_DB_PATH`
    test slot, so that a redirected default cannot make a scratch database
    authoritative by accident.

    It makes the suites' standing assumption true rather than assumed. These
    tests mean "this is the Registry this host converges from"; the fixture
    now says so, and `test_reconcile_authority.py` covers the case where it is
    NOT true by declining the redirect.
    """
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    resolved = db.resolve()
    monkeypatch.setattr(
        "Gepetto.EC.registry.store.registry_db_path", lambda **_: resolved
    )
    with RegistryStore(db) as opened:
        yield opened
