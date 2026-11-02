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

import hashlib
import shutil

import pytest

from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations

_SIDECARS = ("-wal", "-shm", "-journal")


def pytest_configure(config):
    # T1/T2 plans deselect `tier_b` (`-m "not tier_b"`); only the T3 full run
    # and a manual run without `-m` execute these tests. Registered here rather
    # than in a conftest.py, for the reason the module docstring gives.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


@pytest.fixture(scope="module")
def _registry_template(tmp_path_factory):
    """One migrated Registry per test module; `store` copies its bytes.

    A byte copy is only the same database when nothing lives beside the file,
    so a sidecar left by the migrations refuses the template outright.
    """
    db = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(db)
    leftovers = [s for s in _SIDECARS if db.with_name(db.name + s).exists()]
    assert not leftovers, f"migrations left {leftovers} beside the template"
    return db, hashlib.sha256(db.read_bytes()).hexdigest()


@pytest.fixture
def store(tmp_path, monkeypatch, _registry_template):
    """An open Registry on `tmp_path`, answering as the AUTHORITATIVE one.

    The redirect is not a convenience: since BL-152 AP-3B `reconcile_all`
    refuses outright unless the rows it read are the Registry of the ACTIVE
    state root, and a bare `tmp_path` database is not. Without it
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
    template, digest = _registry_template
    db = tmp_path / "registry.db"
    shutil.copyfile(template, db)
    resolved = db.resolve()
    monkeypatch.setattr(
        "Gepetto.EC.registry.store.registry_db_path", lambda **_: resolved
    )
    with RegistryStore(db) as opened:
        yield opened
    assert hashlib.sha256(template.read_bytes()).hexdigest() == digest, (
        "a test changed the shared Registry template"
    )
