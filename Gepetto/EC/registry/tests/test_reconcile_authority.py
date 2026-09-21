# ---
# Header_Standard: "V1.4"
# Title: "Reconcile Authority Guard Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_reconcile_authority.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Only the Registry of the active state root may converge a device: path identity, hook selection, and the end-to-end skip."
# DocID: "bl152-ap1-reconcile-authority-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "pip:pyyaml"]
# ---
"""
The reconcile authority guard (BL-152 AP-1 WO-1C, F152-01A).

One rule, tested at three depths: the pure path predicate, the composition
that consumes it, and the command paths an operator actually runs.

Why the rule exists, stated once so the tests below are readable as a set:
a reconciliation deploys what a Registry says, so the Registry it read has
to be the one this host is run from. `ROOT_NOT_EXTERNAL`
(`profiles/reconcile.py:279`) does not answer that — it asks where the
STATE ROOT is, never where the ROWS came from — and on any host with a
real external state root it therefore cannot fire for a temp database.
During WO-1B that gap published a one-profile bundle built from a pytest
fixture onto the production device.

None of these tests touch `D:\\Gepetto_State` and none may reach a device.
The authoritative branch is exercised by redirecting `registry_db_path` at
a tmp file (`make_authoritative`), never by pointing at the real one.
"""
from __future__ import annotations

import os
import shutil

import pytest
import yaml

from Gepetto.EC.profiles.contracts import ClientSyncStatus, ProfileSyncStatus
from Gepetto.EC.registry import cli
from Gepetto.EC.registry.cli import main
from Gepetto.EC.registry.store import (
    NOT_STATE_ROOT_REGISTRY,
    RegistryStore,
    is_state_root_registry,
)
from Gepetto.EC.registry.test_support import apply_registry_migrations

# Fixtures bind by presence in this namespace. A plain module, not a
# conftest: `planner.py:236` broadens any `/conftest.py` change to GLOBAL.
from Gepetto.EC.registry.tests._reconcile_probe import (  # noqa: F401
    deploy_seam,
    quiet_deploy_seam,
)
from Gepetto.EC.registry.tests._reconcile_probe import make_authoritative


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
        # not generatable (F152-14); these tests are about the reconcile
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
        "--db", str(db), "intake", str(source), "--created-via", "assessment",
        *extra,
    ])


# =====================================================================
# The predicate
# =====================================================================

class TestIsStateRootRegistry:
    """One file, however it is spelled, is one answer."""

    def test_the_exact_path_is_authoritative(self, authoritative_db):
        assert is_state_root_registry(authoritative_db) is True

    def test_case_differences_do_not_matter_on_windows(self, authoritative_db):
        """`os.path.normcase` is the platform's own rule: a no-op on POSIX,
        where two spellings really are two files."""
        shouted = str(authoritative_db).upper()
        expected = os.path.normcase(shouted) == os.path.normcase(str(authoritative_db))
        assert is_state_root_registry(shouted) is expected

    def test_a_dot_segment_resolves_to_the_same_file(self, authoritative_db):
        assert is_state_root_registry(
            authoritative_db.parent / "." / authoritative_db.name
        ) is True

    def test_a_parent_traversal_resolves_to_the_same_file(self, authoritative_db):
        assert is_state_root_registry(
            authoritative_db.parent / ".." / "registry" / authoritative_db.name
        ) is True

    def test_a_relative_path_resolves_to_the_same_file(
        self, authoritative_db, monkeypatch,
    ):
        """The spelling an operator gets by `cd`-ing to the directory."""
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
            "Gepetto.EC.registry.store.registry_db_path", explode
        )
        assert is_state_root_registry(scratch_db) is False

    def test_the_default_path_test_slot_does_not_confer_authority(
        self, monkeypatch, scratch_db,
    ):
        """`_DEFAULT_DB_PATH` is a test seam — no production code sets it.
        If it granted authority, every suite that redirects it would re-arm
        the exact hazard this guard removes."""
        monkeypatch.setattr(
            "Gepetto.EC.registry.store._DEFAULT_DB_PATH", scratch_db
        )
        assert is_state_root_registry(scratch_db) is False


# =====================================================================
# The composition
# =====================================================================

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
            cli._reconcile_hook_for(store, allow_dev_root=False)
        assert built == {"yes": True}

    def test_any_other_registry_gets_the_skipping_hook(
        self, scratch_db, monkeypatch,
    ):
        def fake_factory(*, store, bindings_loader, **kwargs):
            raise AssertionError("the real hook must not be built")

        monkeypatch.setattr(cli, "make_reconcile_hook", fake_factory)
        with RegistryStore(scratch_db) as store:
            hook = cli._reconcile_hook_for(store, allow_dev_root=False)

        class _Change:
            profile_ids = ("vllm-auth",)
            clients = frozenset({"internal_2"})

        result = hook(_Change())
        # TYPED since BL-152 AP-3B: the reason is a member of the status set,
        # per client, not a token a caller has to find at the front of a
        # message. DEGRADED for the same reason ROOT_NOT_EXTERNAL is: the
        # guard held, and nothing on any device moved.
        assert dict(result.per_client) == {
            "internal_2": ClientSyncStatus.NOT_STATE_ROOT_REGISTRY
        }
        assert result.status is ProfileSyncStatus.DEGRADED
        assert NOT_STATE_ROOT_REGISTRY in result.message

    def test_the_skip_names_the_database_it_refused(self, scratch_db):
        with RegistryStore(scratch_db) as store:
            hook = cli._reconcile_hook_for(store, allow_dev_root=False)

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

    def test_nothing_reaches_the_deploy_port(self, scratch_db, tmp_path, deploy_seam):
        _intake(scratch_db, _file(tmp_path, _payload()))
        assert not deploy_seam.reached

    def test_the_reason_is_reported(self, scratch_db, tmp_path, deploy_seam, capsys):
        _intake(scratch_db, _file(tmp_path, _payload()))
        out = capsys.readouterr().out
        assert NOT_STATE_ROOT_REGISTRY in out
        assert "reconcile --all" in out

    def test_a_copied_registry_is_skipped(
        self, authoritative_db, tmp_path, deploy_seam,
    ):
        """The most plausible accident: an operator copies the real database
        aside and works on the copy."""
        copy = tmp_path / "registry.copy.db"
        shutil.copyfile(authoritative_db, copy)
        assert _intake(copy, _file(tmp_path, _payload())) == 0
        assert not deploy_seam.reached
        with RegistryStore(copy) as store:
            assert store.get_instance("vllm-auth") is not None

    def test_an_alternate_root_is_skipped(self, tmp_path, deploy_seam):
        """Same filename, same layout, different root — the shape a second
        state root or a restored backup tree has."""
        alt = tmp_path / "other-root" / "registry" / "registry.db"
        alt.parent.mkdir(parents=True)
        apply_registry_migrations(alt)
        assert _intake(alt, _file(tmp_path, _payload())) == 0
        assert not deploy_seam.reached

    def test_update_instance_is_skipped(self, scratch_db, tmp_path, deploy_seam):
        _intake(scratch_db, _file(tmp_path, _payload()))
        assert main([
            "--db", str(scratch_db), "update-instance", "vllm-auth",
            "--kv-cache-budget-default", "0.5",
        ]) == 0
        assert not deploy_seam.reached

    def test_delete_instance_is_skipped(self, scratch_db, tmp_path, deploy_seam):
        _intake(scratch_db, _file(tmp_path, _payload()))
        assert main([
            "--db", str(scratch_db), "delete-instance", "vllm-auth",
        ]) == 0
        assert not deploy_seam.reached


class TestTheGuardCoversEverySanctionedWriter:

    def test_every_writer_composes_through_the_guard(self):
        """`_write_tooling` is the single productive write composition
        (ruling R20), so guarding it there covers add-instance, intake,
        update-instance, delete-instance, import, import-baseline and
        ingest-manifest at once. Stated as a test so a future command that
        builds its own tooling is visible."""
        import inspect

        source = inspect.getsource(cli)
        assert source.count("make_reconcile_hook(") == 1, (
            "a second hook construction bypasses _reconcile_hook_for"
        )
        assert "_reconcile_hook_for(store, allow_dev_root=allow_dev_root)" in source
