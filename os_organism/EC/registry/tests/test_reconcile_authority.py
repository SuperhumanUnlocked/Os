"""
The reconcile authority guard.

One rule, tested at three depths: the pure path predicate, the composition
that consumes it, and the command paths an operator actually runs.

Why the rule exists, stated once so the tests below are readable as a set:
a reconciliation deploys what a Registry says, so the Registry it read has
to be the one this host is run from. `NOT_PRODUCTION_ROOT`
(`profiles/reconcile.py`) does not answer that — it asks what the
RUNNING ROOT is, never where the ROWS came from — and on a production
release root it therefore cannot fire for a temp database.
During WO-1B that gap published a one-profile bundle built from a pytest
fixture onto the production device.

None of these tests touch the productive state root and none may reach a device.
The authoritative branch is exercised by redirecting `registry_db_path` at
a tmp file (`make_authoritative`), never by pointing at the real one.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import yaml

from os_organism.EC.profiles.contracts import ClientSyncStatus, ProfileSyncStatus
from os_organism.EC.registry import cli
from os_organism.EC.registry.cli import main
from os_organism.EC.registry.store import (
    NOT_STATE_ROOT_REGISTRY,
    RegistryStore,
    is_state_root_registry,
)
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.EC.registry.tests._reconcile_probe import deploy_seam as _deploy_seam
from os_organism.EC.registry.tests._reconcile_probe import make_authoritative
from os_organism.EC.registry.tests._reconcile_probe import (
    quiet_deploy_seam as _quiet_deploy_seam,
)
from os_organism.MK.governance.testing import scratch_governance_beside

# Fixtures bind by presence in this namespace. A plain module, not a
# conftest: `planner.py:236` broadens any `/conftest.py` change to GLOBAL.
# Bound by assignment, not import, so the fixture parameters below do not
# shadow an unused import (ruff F811).
deploy_seam = _deploy_seam
quiet_deploy_seam = _quiet_deploy_seam


@pytest.fixture(scope="module")
def registry_template(tmp_path_factory):
    """The head schema, migrated once for this module and copied per test."""
    template = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(template)
    pristine = template.read_bytes()
    yield template
    assert template.read_bytes() == pristine, "a test wrote to the shared registry template"


@pytest.fixture(autouse=True)
def _migrate_from_template(registry_template, monkeypatch):
    """Every `apply_registry_migrations` in this module copies the template.

    A path that already holds a database still goes through the real runner,
    which keeps the helper's idempotent contract for a second call.
    """
    migrate = apply_registry_migrations

    def copy_or_migrate(db_path):
        db_path = Path(db_path)
        if db_path.exists():
            migrate(db_path)
            return
        sidecars = sorted(p.name for p in registry_template.parent.iterdir() if p != registry_template)
        assert not sidecars, f"registry template has sidecars: {sidecars}"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_template, db_path)

    monkeypatch.setattr(f"{__name__}.apply_registry_migrations", copy_or_migrate)


@pytest.fixture
def authoritative_db(tmp_path, monkeypatch):
    """A tmp Registry that answers as the active state root's Registry."""
    path = tmp_path / "state-root" / "registry" / "registry.db"
    path.parent.mkdir(parents=True)
    apply_registry_migrations(path)
    make_authoritative(monkeypatch, path)
    return path


@pytest.fixture
def scratch_db(tmp_path):
    """An ordinary temp Registry — what every test and experiment uses."""
    path = tmp_path / "scratch" / "registry.db"
    path.parent.mkdir(parents=True)
    apply_registry_migrations(path)
    return path


def _payload(**kw) -> dict:
    base = {
        "runtime_profile_id": "vllm-auth",
        "model_id": "nvidia/Qwen3-32B-NVFP4",
        "runtime": "vllm",
        "device": "spark",
        "client_id": "internal_2",
        "container_name": "vllm_auth",
        "container_image": "bl052/vllm:26.07",
        # A row whose script columns do not name what the emitter writes is
        # not generatable; these tests are about the reconcile
        # authority, so the row has to be one that would generate.
        "start_script": "vllm_auth_start.sh",
        "stop_script": "vllm_stop.sh",
        "port": 8299,
        "dtype": "bfloat16",
        "kv_cache_dtype": "fp8",
        "tool_parser": "hermes",
        "reasoning_parser": "qwen3",
        "context_ui_max": 40960,
        "context_max_technical": 40960,
        "kv_cache_budget_default": 0.85,
        "kv_cache_budget_ui_max": 0.85,
        "kv_cache_budget_max_technical": 0.9,
        "cli_flags": {"runtime": {"trust_remote_code": True}},
    }
    base.update(kw)
    return base


def _file(tmp_path, payload) -> str:
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return str(path)


def _intake(db, source, *extra) -> int:
    return main([
        "--db", str(db), "--governance-db", str(scratch_governance_beside(db)), "intake", str(source), "--created-via", "assessment",
        *extra,
    ])


# =====================================================================
# The predicate
# =====================================================================

class TestIsStateRootRegistry:
    """One file, however it is spelled, is one answer."""

    @pytest.mark.parametrize("spelling", ["exact", "case", "dot-segment", "parent-traversal", "relative"])
    def test_one_file_however_spelled_is_authoritative(self, authoritative_db, monkeypatch, spelling):
        """Case: `os.path.normcase` is the platform's own rule, a no-op on POSIX,
        where two spellings really are two files. Relative: the spelling an
        operator gets by `cd`-ing to the directory."""
        if spelling == "exact":
            assert is_state_root_registry(authoritative_db) is True
        elif spelling == "case":
            shouted = str(authoritative_db).upper()
            expected = os.path.normcase(shouted) == os.path.normcase(str(authoritative_db))
            assert is_state_root_registry(shouted) is expected
        elif spelling == "dot-segment":
            assert is_state_root_registry(authoritative_db.parent / "." / authoritative_db.name) is True
        elif spelling == "parent-traversal":
            assert is_state_root_registry(
                authoritative_db.parent / ".." / "registry" / authoritative_db.name
            ) is True
        else:
            monkeypatch.chdir(authoritative_db.parent)
            assert is_state_root_registry(authoritative_db.name) is True
            assert is_state_root_registry(f".{os.sep}{authoritative_db.name}") is True

    def test_a_sibling_file_is_not_authoritative(self, authoritative_db):
        assert is_state_root_registry(
            authoritative_db.parent / "registry.backup.db"
        ) is False

    def test_a_copy_elsewhere_is_not_authoritative(self, authoritative_db, tmp_path):
        copy = tmp_path / "copy.db"
        shutil.copyfile(authoritative_db, copy)
        assert is_state_root_registry(copy) is False

    def test_a_temp_database_is_not_authoritative(self, scratch_db):
        assert is_state_root_registry(scratch_db) is False

    def test_an_unresolvable_state_root_fails_closed(self, monkeypatch, scratch_db):
        """A wrong False costs a convergence an operator can re-run. A wrong
        True costs an unrelated database published to a device."""
        def explode(**_):
            raise RuntimeError("no config")

        monkeypatch.setattr(
            "os_organism.EC.registry.store.registry_db_path", explode
        )
        assert is_state_root_registry(scratch_db) is False

    def test_the_default_path_test_slot_does_not_confer_authority(
        self, monkeypatch, scratch_db,
    ):
        """`_DEFAULT_DB_PATH` is a test seam — no production code sets it.
        If it granted authority, every suite that redirects it would re-arm
        the exact hazard this guard removes."""
        monkeypatch.setattr(
            "os_organism.EC.registry.store._DEFAULT_DB_PATH", scratch_db
        )
        assert is_state_root_registry(scratch_db) is False


# =====================================================================
# The composition
# =====================================================================

@pytest.mark.os_organism_proof("ec_profiles.desired_release_convergence.wiring.registry_write_hook")
class TestHookSelection:

    def test_the_authoritative_registry_gets_the_real_hook(
        self, authoritative_db, monkeypatch,
    ):
        built = {}

        def fake_factory(*, store, bindings_loader, **kwargs):
            built["yes"] = True
            return lambda change: None

        monkeypatch.setattr(cli, "make_reconcile_hook", fake_factory)
        with RegistryStore(authoritative_db) as store:
            cli._reconcile_hook_for(store)
        assert built == {"yes": True}

    def test_any_other_registry_gets_the_skipping_hook(
        self, scratch_db, monkeypatch,
    ):
        def fake_factory(*, store, bindings_loader, **kwargs):
            raise AssertionError("the real hook must not be built")

        monkeypatch.setattr(cli, "make_reconcile_hook", fake_factory)
        with RegistryStore(scratch_db) as store:
            hook = cli._reconcile_hook_for(store)

        class _Change:
            profile_ids = ("vllm-auth",)
            clients = frozenset({"internal_2"})

        result = hook(_Change())
        # TYPED since BL-152 AP-3B: the reason is a member of the status set,
        # per client, not a token a caller has to find at the front of a
        # message. DEGRADED for the same reason NOT_PRODUCTION_ROOT is: the
        # guard held, and nothing on any device moved.
        assert dict(result.per_client) == {
            "internal_2": ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
        }
        assert result.status is ProfileSyncStatus.DEGRADED
        assert NOT_STATE_ROOT_REGISTRY in result.message

    @pytest.mark.tier_b
    def test_the_skip_names_the_database_it_refused(self, scratch_db):
        with RegistryStore(scratch_db) as store:
            hook = cli._reconcile_hook_for(store)

        class _Change:
            profile_ids = ("x",)
            clients = frozenset()

        assert str(scratch_db) in hook(_Change()).message


# =====================================================================
# End to end, through the commands an operator runs
# =====================================================================

class TestAuthoritativeRegistryStillConverges:
    """The guard must not have broken the case it exists to allow.

    The real factory, the real reconciler and real release generation all
    run; only the deploy port is intercepted, so reaching it is the proof
    that nothing upstream was disabled.
    """

    def test_intake_converges(self, authoritative_db, tmp_path, quiet_deploy_seam):
        assert _intake(authoritative_db, _file(tmp_path, _payload())) == 0
        assert quiet_deploy_seam.reached
        assert quiet_deploy_seam.hosts == ("host.invalid.probe-must-never-resolve",)

    def test_no_reconcile_still_defers_on_the_authoritative_registry(
        self, authoritative_db, tmp_path, quiet_deploy_seam,
    ):
        assert _intake(
            authoritative_db, _file(tmp_path, _payload()), "--no-reconcile",
        ) == 0
        assert not quiet_deploy_seam.reached


class TestNonAuthoritativeRegistryIsSkipped:
    """`deploy_seam` RAISES if reached, so these assert the guard held even
    though the real hook factory is in place and no `--no-reconcile` is
    passed anywhere."""

    def test_the_write_persists(self, scratch_db, tmp_path, deploy_seam):
        assert _intake(scratch_db, _file(tmp_path, _payload())) == 0
        with RegistryStore(scratch_db) as store:
            assert store.get_instance("vllm-auth") is not None

    @pytest.mark.tier_b
    def test_the_reason_is_reported(self, scratch_db, tmp_path, deploy_seam, capsys):
        _intake(scratch_db, _file(tmp_path, _payload()))
        out = capsys.readouterr().out
        assert NOT_STATE_ROOT_REGISTRY in out
        assert "reconcile --all" in out

    @pytest.mark.parametrize("shape, command", [
        ("scratch", "intake"),
        ("copy", "intake"),
        ("alternate-root", "intake"),
        ("scratch", "update-instance"),
        ("scratch", "delete-instance"),
    ])
    def test_every_writer_on_a_foreign_registry_is_skipped_by_name(
        self, request, tmp_path, deploy_seam, capsys, shape, command,
    ):
        """Nothing reaches the deploy port, and the skip says it was this
        guard. The deploy port alone cannot prove that: the production-root
        refusal stops it too, so only the named reason shows the row-authority
        rule held.

        Copy: the most plausible accident, an operator copies the real
        database aside and works on the copy. Alternate root: same filename,
        same layout, different root -- the shape a second state root or a
        restored backup tree has."""
        if shape == "scratch":
            db = request.getfixturevalue("scratch_db")
        elif shape == "copy":
            db = tmp_path / "registry.copy.db"
            shutil.copyfile(request.getfixturevalue("authoritative_db"), db)
        else:
            db = tmp_path / "other-root" / "registry" / "registry.db"
            db.parent.mkdir(parents=True)
            apply_registry_migrations(db)
        assert _intake(db, _file(tmp_path, _payload())) == 0
        if command != "intake":
            capsys.readouterr()
            extra = ["--kv-cache-budget-default", "0.5"] if command == "update-instance" else []
            assert main([
                "--db", str(db), "--governance-db", str(scratch_governance_beside(db)), command, "vllm-auth",
                *extra,
            ]) == 0
        assert NOT_STATE_ROOT_REGISTRY in capsys.readouterr().out
        assert not deploy_seam.reached
        with RegistryStore(db) as store:
            assert (store.get_instance("vllm-auth") is None) is (command == "delete-instance")


class TestTheGuardCoversEverySanctionedWriter:

    def test_every_writer_composes_through_the_guard(self):
        """`_write_tooling` is the single productive write composition,
        so guarding it there covers add-instance, intake,
        update-instance, delete-instance, import, import-baseline and
        ingest-manifest at once. Stated as a test so a future command that
        builds its own tooling is visible."""
        import inspect

        source = inspect.getsource(cli)
        assert source.count("make_reconcile_hook(") == 1, (
            "a second hook construction bypasses _reconcile_hook_for"
        )
        assert "_reconcile_hook_for(store)" in source
        # BL-168 D1: the override no longer reaches the composition at all.
        assert "allow_dev_root" not in source
