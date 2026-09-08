# ---
# Header_Standard: "V1.4"
# Title: "Productive State Root — resolver, single derivation, externality"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_state_root.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Created_Date: "2026-09-06"
# Status: "Active"
# Summary: >
#   Proves the BL-050 AP-3 state-root contract: paths.data_dir is the one
#   derivation (relative under BundleRoot, absolute as given), it is memoized
#   with an explicit reset, the two former registry-path derivations now agree,
#   importing a domain module still reads no config, and the fail-closed
#   externality predicate answers both cases.
# DocID: "bl050-ap3-state-root-tests-001"
# Visibility: "Visible"
# ---
"""Productive-State-Root — the tests that hold the single derivation in place.

The defect this replaces: `EC/registry/store` and `persistence/db_registry`
each derived the registry database path from their own `__file__`, so the two
could disagree and neither could be pointed anywhere but inside the source
tree. `test_both_former_derivations_agree` is the one that would have failed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.persistence import state_root as sr


@pytest.fixture(autouse=True)
def _clean_cache():
    """The resolver memoizes per process; every test starts and leaves empty.

    Teardown matters as much as setup: a test that resolved a scratch bundle
    must not leave that answer visible to the next test in the session.
    """
    sr.reset_state_root_cache()
    yield
    sr.reset_state_root_cache()


def _scratch_bundle(tmp_path: Path, data_dir: str) -> Path:
    """A minimal-but-real BundleRoot whose `paths.data_dir` is `data_dir`.

    Built from the committed `runtime.json` rather than a hand-written literal,
    so the fixture cannot drift out of the config contract: a new required
    domain breaks this the same day it lands, not later and elsewhere.
    """
    source = Path(__file__).resolve().parents[2] / "config" / "runtime.json"
    doc = json.loads(source.read_text(encoding="utf-8"))
    doc["paths"]["data_dir"] = data_dir

    bundle = tmp_path / "bundle"
    (bundle / "config").mkdir(parents=True)
    (bundle / "config" / "runtime.json").write_text(
        json.dumps(doc), encoding="utf-8"
    )
    return bundle


class TestResolution:
    def test_a_relative_data_dir_resolves_under_the_bundle_root(self, tmp_path):
        bundle = _scratch_bundle(tmp_path, "var/data")
        assert sr.resolve_state_root(bundle_root=bundle) == bundle / "var" / "data"

    def test_an_absolute_data_dir_is_taken_as_given(self, tmp_path):
        """The productive shape: a root outside every worktree, used verbatim."""
        external = tmp_path / "productive" / "state"
        bundle = _scratch_bundle(tmp_path, external.as_posix())
        assert sr.resolve_state_root(bundle_root=bundle) == external

    def test_the_root_need_not_exist_to_resolve(self, tmp_path):
        """Resolution is a path computation, not a probe — first boot resolves
        the root it is about to create."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        root = sr.resolve_state_root(bundle_root=bundle)
        assert not root.exists()

    def test_an_unresolvable_config_raises_rather_than_defaulting(self, tmp_path):
        """No silent fallback: the only fallback available would be the
        code-relative location this module exists to remove, and taking it
        would put live state back in the source tree without saying so.

        The config layer's own named error is asserted, so a future change that
        swallows it into something generic is a failure here."""
        from Gepetto.config.errors import ConfigSourceError

        with pytest.raises(ConfigSourceError):
            sr.resolve_state_root(bundle_root=tmp_path / "no-bundle-here")


class TestMemoization:
    def test_the_config_is_read_once_per_key(self, tmp_path, monkeypatch):
        """`RegistryStore()` is constructed at 11 sites; re-reading runtime.json
        per construction would make config I/O a per-store cost."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        from Gepetto.config import loader

        calls = []
        real = loader.load_config

        def counting(*args, **kwargs):
            calls.append(kwargs.get("bundle_root"))
            return real(*args, **kwargs)

        monkeypatch.setattr(loader, "load_config", counting)

        first = sr.resolve_state_root(bundle_root=bundle)
        second = sr.resolve_state_root(bundle_root=bundle)
        assert first == second
        assert len(calls) == 1

    def test_reset_makes_the_next_call_read_config_again(self, tmp_path, monkeypatch):
        bundle = _scratch_bundle(tmp_path, "var/data")
        from Gepetto.config import loader

        calls = []
        real = loader.load_config
        monkeypatch.setattr(
            loader, "load_config",
            lambda *a, **k: (calls.append(1), real(*a, **k))[1],
        )

        sr.resolve_state_root(bundle_root=bundle)
        sr.reset_state_root_cache()
        sr.resolve_state_root(bundle_root=bundle)
        assert len(calls) == 2

    def test_an_explicit_bundle_root_neither_reads_nor_poisons_the_ambient_answer(
        self, tmp_path
    ):
        """Separate cache keys. A test resolving a scratch bundle must not hand
        its answer to production code that asked for the ambient one."""
        scratch = _scratch_bundle(tmp_path, "var/data")
        scratch_root = sr.resolve_state_root(bundle_root=scratch)
        ambient = sr.resolve_state_root()
        assert scratch_root != ambient
        assert sr.resolve_state_root(bundle_root=scratch) == scratch_root


class TestDerivedLayout:
    def test_every_path_hangs_off_the_one_root(self, tmp_path):
        bundle = _scratch_bundle(tmp_path, "var/data")
        root = sr.resolve_state_root(bundle_root=bundle)
        kw = {"bundle_root": bundle}

        assert sr.registry_dir(**kw) == root / "registry"
        assert sr.registry_db_path(**kw) == root / "registry" / "registry.db"
        assert sr.registry_backups_dir(**kw) == root / "registry" / "backups"
        assert sr.registry_snapshots_dir(**kw) == root / "registry" / "snapshots"
        assert sr.deployment_binding_path(**kw) == root / "deployment_targets.yaml"

    def test_the_backups_and_snapshots_sit_beside_the_database(self, tmp_path):
        """The property `tooling` and `snapshot_producer` rely on: both derive
        their directory as `db_path.parent / <name>`, so this equality is what
        makes that derivation land on the configured root rather than merely
        near it."""
        bundle = _scratch_bundle(tmp_path, "var/data")
        kw = {"bundle_root": bundle}
        db_parent = sr.registry_db_path(**kw).parent
        assert sr.registry_backups_dir(**kw) == db_parent / "backups"
        assert sr.registry_snapshots_dir(**kw) == db_parent / "snapshots"

    def test_the_live_tooling_derivation_lands_on_the_declared_backups_dir(self):
        """`tooling._backup_dir` is the real function, asserted rather than
        re-implemented. It deliberately derives from the store it was handed
        (BL-138 AP-X-3-FIX) so a test on a tmp_path DB isolates itself; that
        stays true, and for a store on the configured database it must land
        exactly on `registry_backups_dir()`.

        A stub carrying only `db_path`, because that is all `_backup_dir`
        reads — constructing a real `RegistryStore` on the live path would
        create the database and its WAL as a side effect of a proof about
        directory naming.
        """
        from types import SimpleNamespace

        from Gepetto.EC.registry import tooling

        store = SimpleNamespace(db_path=sr.registry_db_path())
        assert tooling._backup_dir(store) == sr.registry_backups_dir()


class TestSingleDerivation:
    """BL-050 AP-3's whole point: one answer, not two that happen to match."""

    def test_both_former_derivations_agree(self):
        from Gepetto.EC.registry.store import RegistryStore
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

        expected = sr.registry_db_path()
        assert DEFAULT_DB_REGISTRY["registry"].db_path == expected

        # The store's default, read the way `RegistryStore()` reads it — through
        # the override slot, which is None outside a redirecting fixture.
        import Gepetto.EC.registry.store as store_mod
        assert store_mod._DEFAULT_DB_PATH is None
        assert RegistryStore.__init__.__globals__["registry_db_path"]() == expected

    def test_the_store_default_slot_still_redirects(self, tmp_path, monkeypatch):
        """The slot the registry conftest and two Router modules patch. If this
        stopped working those suites would silently write to the operator's
        live database instead of failing."""
        from Gepetto.EC.registry.store import RegistryStore

        redirect = tmp_path / "redirected" / "registry.db"
        monkeypatch.setattr(
            "Gepetto.EC.registry.store._DEFAULT_DB_PATH", redirect
        )
        with RegistryStore() as store:
            assert store.db_path == redirect

    def test_the_registry_spec_carries_code_relative_members_unchanged(self):
        """Only `db_path` is live state. `migrations_dir`, `manifest_path` and
        `baseline_path` are source artifacts and must still travel with the
        checkout, not with the state root."""
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

        spec = DEFAULT_DB_REGISTRY["registry"]
        repo_root = Path(__file__).resolve().parents[3]
        for member in (spec.migrations_dir, spec.manifest_path, spec.baseline_path):
            assert member is not None
            assert repo_root in member.parents

    def test_the_other_specs_are_untouched(self):
        """Fence: governance and access keep their code-relative live state."""
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY

        assert DEFAULT_DB_REGISTRY["governance"].db_path.name == "governance.db"
        assert DEFAULT_DB_REGISTRY["access"].db_path.name == "access.db"
        for name in ("governance", "access"):
            assert "var" not in DEFAULT_DB_REGISTRY[name].db_path.parts

    def test_the_registry_mapping_still_behaves_like_the_dict_it_replaced(self):
        from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY as reg

        assert sorted(reg) == ["access", "governance", "registry"]
        assert len(reg) == 3
        assert "registry" in reg and "nope" not in reg
        assert reg["registry"] is reg["registry"]      # cached, so replace() is stable
        assert {name for name, _ in reg.items()} == set(reg)
        with pytest.raises(KeyError):
            reg["nope"]


class TestImportDiscipline:
    """`db_registry` is the import-light seam every EC/MK domain pulls in, and
    `store` is imported by Router and M². Neither may turn `import` into a
    config read — the resolution is lazy precisely so it can be redirected."""

    @pytest.mark.parametrize(
        "module",
        ["Gepetto.persistence.db_registry", "Gepetto.EC.registry.store"],
    )
    def test_importing_the_module_does_not_import_config(self, module):
        # A subprocess, because the config loader is certainly already imported
        # in this one — an in-process check would be vacuous.
        code = (
            f"import importlib, sys; importlib.import_module({module!r}); "
            "print('Gepetto.config.loader' in sys.modules)"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True,
            cwd=str(Path(__file__).resolve().parents[3]),
            timeout=120,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "False", (
            f"{module} pulled the config loader in at import time"
        )


class TestExternality:
    """The fail-closed predicate WO-3-B2 gates remote mutation on.

    Conservative in one direction only: every uncertainty answers False, so a
    misresolved root refuses the operation rather than writing into a checkout
    where `git clean` or a branch switch would destroy it.
    """

    def test_a_root_inside_this_worktree_is_not_external(self, tmp_path):
        """The dev case: `paths.data_dir` left at the committed `var/data`.

        The state root under test is this repository's own `Gepetto/var/data`,
        which is inside the worktree this file is checked out in — so the
        predicate must refuse. The *config* is a scratch bundle carrying that
        path, deliberately: reading the ambient `runtime.local.json` instead
        would make this assertion a fact about the operator's machine rather
        than about the code, and it failed exactly that way on the productive
        MainHost of BL-050 AP-5 (WO-5-B1 Finding C, ruling C in WO-5-B2). The
        four cases below already build their configs this way; this one was
        the outlier.
        """
        in_repo = Path(sr.__file__).resolve().parents[1] / "var" / "data"
        bundle = _scratch_bundle(tmp_path, in_repo.as_posix())
        assert sr.is_external_state_root(bundle_root=bundle) is False

    def test_a_root_outside_every_worktree_is_external(self, tmp_path):
        """The productive case: an absolute data_dir under no repository."""
        external = tmp_path / "productive-state"
        external.mkdir()
        bundle = _scratch_bundle(tmp_path, external.as_posix())
        assert sr.is_external_state_root(bundle_root=bundle) is True

    def test_a_root_inside_some_other_repository_is_external(self, tmp_path):
        """Containment is judged against THIS repo, not against version control
        in general — a state root that lives in an unrelated checkout is still
        outside the tree a Gepetto branch switch would disturb."""
        other = tmp_path / "other-repo"
        other.mkdir()
        init = subprocess.run(
            ["git", "init", "-q", str(other)],
            capture_output=True, text=True, timeout=30,
        )
        if init.returncode != 0:
            pytest.skip("git unavailable")
        state = other / "state"
        state.mkdir()
        bundle = _scratch_bundle(tmp_path, state.as_posix())
        assert sr.is_external_state_root(bundle_root=bundle) is True

    def test_an_unresolvable_root_refuses(self, tmp_path):
        """Fail-closed: no config, no permission."""
        assert sr.is_external_state_root(bundle_root=tmp_path / "absent") is False

    def test_an_absent_root_is_judged_by_its_nearest_existing_ancestor(self, tmp_path):
        """A root that does not exist yet is a real productive state: first
        boot creates it. Answering by the directory it would be created under
        keeps the gate from opening on a path that is merely absent — here the
        ancestor is outside any repo, so the honest answer is external."""
        bundle = _scratch_bundle(tmp_path, (tmp_path / "not" / "yet").as_posix())
        assert sr.is_external_state_root(bundle_root=bundle) is True
