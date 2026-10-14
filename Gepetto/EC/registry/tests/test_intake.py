"""
Intake tests.

The property this module exists to hold is **refuse and write nothing**.
Every refusal case asserts the same two facts — the row count did not move
and the database file's bytes did not change — because "it printed an
error" is not the same claim as "the Registry is untouched", and the
second one is what the command promises.

Reconciliation is no longer prevented by test infrastructure. WO-1C put
the guarantee in production code — a Registry that is not the active state
root's cannot converge a device (`store.is_state_root_registry`) — so the
fixtures imported below only OBSERVE it. `deploy_seam` is the assertion
that it held: it leaves the real hook factory and the real reconciler in
place and fails if anything reaches the deploy port.
"""
from __future__ import annotations

import json

import pytest
import yaml

from Gepetto.EC.registry.cli import _UPDATE_FIELD_BY_ARG, main
from Gepetto.EC.registry.generator.core import _EMITTERS
from Gepetto.EC.registry.generator.tensorrt import TensorrtEmitter
from Gepetto.EC.registry.generator.vllm import VllmEmitter
from Gepetto.EC.registry.intake import (
    IntakeFileError,
    load_intake_file,
    plan_intake,
)
from Gepetto.EC.registry.launch_schema import FIELD_UNITS, intake_writable
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import (
    NOT_STATE_ROOT_REGISTRY,
    RegistryStore,
)
from Gepetto.EC.registry.test_support import apply_registry_migrations

# Fixtures are bound by their presence in this module's namespace. A plain
# helper module rather than a conftest: `planner.py:236` broadens any
# `/conftest.py` change to T2 GLOBAL.
from Gepetto.EC.registry.tests._reconcile_probe import (  # noqa: F401
    deploy_seam,
    reconcile_hook,
)
from Gepetto.EC.registry.tests._reconcile_probe import make_authoritative
from Gepetto.MK.governance.testing import scratch_governance_beside

TS = "2026-09-06T00:00:00+00:00"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "intake.db"
    apply_registry_migrations(path)
    return path


def _apply_script_names(payload: dict, stop: str) -> None:
    """Complete the two lifecycle-script keys unless the case states them.

    A file whose `start_script` does not name what the emitter writes is
    refused, so a complete payload carries them — and a case that
    renames the container, or drops a key to assert the refusal, still says
    exactly what it means.
    """
    container = payload.get("container_name")
    if container is not None:
        payload.setdefault("start_script", f"{container}_start.sh")
    payload.setdefault("stop_script", stop)


def _vllm_payload(**kw) -> dict:
    """A complete vLLM launch-parameter file: every emitter-required field."""
    base = {
        "runtime_profile_id": "vllm-intake",
        "model_id": "nvidia/Qwen3-32B-NVFP4",
        "runtime": "vllm",
        "device": "spark",
        "client_id": "internal_2",
        "container_name": "vllm_intake",
        "container_image": "bl052/vllm:26.07-xgrammar0.2.1",
        "port": 8199,
        "dtype": "bfloat16",
        "kv_cache_dtype": "fp8",
        "kv_cache_dtype_allowed": ["auto", "fp8"],
        "tool_parser": "hermes",
        "reasoning_parser": "qwen3",
        "served_model_name": "bl052-qwen32b",
        "quantization": "modelopt_nvfp4",
        "context_ui_max": 40960,
        "context_max_technical": 40960,
        "kv_cache_budget_default": 0.85,
        "kv_cache_budget_ui_max": 0.85,
        "kv_cache_budget_max_technical": 0.9,
        "cli_flags": {
            "runtime": {"enable_auto_tool_choice": True, "trust_remote_code": True},
        },
    }
    base.update(kw)
    _apply_script_names(base, "vllm_stop.sh")
    return base


def _trt_payload(**kw) -> dict:
    """A complete TensorRT file — the nested required fact included."""
    base = {
        "runtime_profile_id": "trt-intake",
        "model_id": "nvidia/Qwen3-30B-A3B-FP4",
        "runtime": "tensorrt",
        "device": "spark",
        "client_id": "internal_2",
        "container_name": "trt_intake",
        "container_image": "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25",
        "port": 8198,
        "tool_parser": "qwen3",
        "reasoning_parser": "qwen3",
        "quantization": "modelopt_nvfp4",
        "context_ui_max": 40960,
        "context_max_technical": 40960,
        "kv_cache_budget_default": 0.8,
        "kv_cache_budget_ui_max": 0.8,
        "kv_cache_budget_max_technical": 0.8,
        "cli_flags": {
            "runtime": {
                "max_batch_size": 1,
                "max_num_tokens": 40960,
                "trust_remote_code": True,
            },
        },
    }
    base.update(kw)
    _apply_script_names(base, "trt_stop.sh")
    return base


def _write(tmp_path, payload, name="profile.yaml") -> str:
    path = tmp_path / name
    if path.suffix == ".json":
        path.write_text(json.dumps(payload), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(payload), encoding="utf-8")
    return str(path)


def _intake(db_path, source, *extra) -> int:
    return main([
        "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "intake", str(source),
        "--created-via", "assessment", *extra,
    ])


def _fingerprint(db_path) -> tuple[int, bytes]:
    """Row count and the database file's bytes — the write-nothing proof."""
    with RegistryStore(db_path) as store:
        count = store.count_instances()
    return count, db_path.read_bytes()


# =====================================================================
# Accept path
# =====================================================================

class TestAcceptPath:

    def test_a_complete_vllm_file_becomes_a_row(self, db_path, tmp_path):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        with RegistryStore(db_path) as store:
            row = store.get_instance("vllm-intake")
        assert row.runtime == "vllm"
        assert row.port == 8199
        assert row.dtype == "bfloat16"
        assert row.created_via == "assessment"

    def test_a_complete_tensorrt_file_becomes_a_row(self, db_path, tmp_path):
        assert _intake(db_path, _write(tmp_path, _trt_payload())) == 0
        with RegistryStore(db_path) as store:
            row = store.get_instance("trt-intake")
        assert row.runtime == "tensorrt"
        assert json.loads(row.cli_flags)["runtime"]["max_batch_size"] == 1

    def test_the_accepted_row_is_generatable(self, db_path, tmp_path):
        """The point of the whole command: what lands in the table is a row
        the emitter has already agreed it can read."""
        from Gepetto.EC.registry.generator import check_generatable

        _intake(db_path, _write(tmp_path, _trt_payload()))
        with RegistryStore(db_path) as store:
            row = store.get_instance("trt-intake")
        assert check_generatable(row) == []

    def test_structural_columns_are_stored_as_canonical_json(self, db_path, tmp_path):
        """The file states cli_flags as an object; the column holds a string
        with sorted keys, so the same facts in a different order produce the
        same `profile_revision`."""
        a, b = tmp_path / "a", tmp_path / "b"
        a.mkdir(), b.mkdir()
        _intake(db_path, _write(a, _vllm_payload(cli_flags={
            "runtime": {"trust_remote_code": True, "enable_auto_tool_choice": True},
        })))
        _intake(db_path, _write(b, _vllm_payload(
            runtime_profile_id="vllm-intake-2",
            container_name="vllm_intake_2",
            port=8200,
            cli_flags={
                "runtime": {"enable_auto_tool_choice": True, "trust_remote_code": True},
            },
        )))
        with RegistryStore(db_path) as store:
            one = store.get_instance("vllm-intake")
            two = store.get_instance("vllm-intake-2")
        assert one.cli_flags == two.cli_flags
        assert isinstance(one.cli_flags, str)

    def test_a_json_file_is_accepted_too(self, db_path, tmp_path):
        source = _write(tmp_path, _vllm_payload(), name="profile.json")
        assert _intake(db_path, source) == 0

    @pytest.mark.parametrize("marker", ["assessment", "admin_bootstrap"])
    def test_created_via_comes_from_the_flag(self, db_path, tmp_path, marker):
        source = _write(tmp_path, _vllm_payload())
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "intake", source, "--created-via", marker,
        ]) == 0
        with RegistryStore(db_path) as store:
            assert store.get_instance("vllm-intake").created_via == marker

    def test_created_via_is_required(self, db_path, tmp_path):
        """argparse refuses before the command runs — provenance is never
        defaulted into a row."""
        source = _write(tmp_path, _vllm_payload())
        with pytest.raises(SystemExit) as exc:
            main(["--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "intake", source])
        assert exc.value.code == 2

    def test_stamped_columns_are_filled_by_the_command(self, db_path, tmp_path):
        _intake(db_path, _write(tmp_path, _vllm_payload()))
        with RegistryStore(db_path) as store:
            row = store.get_instance("vllm-intake")
        assert row.registered_at and row.last_updated and row.created_at


# =====================================================================
# Refusal matrix
# =====================================================================

class TestRefusalMatrix:
    """Every refusal proves the same two things: non-zero exit, and a
    Registry that did not move."""

    def _refuses(self, db_path, tmp_path, payload, *extra):
        before = _fingerprint(db_path)
        rc = _intake(db_path, _write(tmp_path, payload), *extra)
        assert rc != 0
        assert _fingerprint(db_path) == before, "intake wrote something"
        return rc

    @pytest.mark.parametrize("field", VllmEmitter.required_fields)
    def test_a_missing_vllm_required_field_refuses(self, db_path, tmp_path, field, capsys):
        payload = _vllm_payload()
        payload.pop(field)
        self._refuses(db_path, tmp_path, payload)
        assert field in capsys.readouterr().err

    @pytest.mark.parametrize(
        "field",
        [n for n in TensorrtEmitter.required_fields if "." not in n],
    )
    def test_a_missing_tensorrt_required_field_refuses(self, db_path, tmp_path, field, capsys):
        payload = _trt_payload()
        payload.pop(field)
        self._refuses(db_path, tmp_path, payload)
        assert field in capsys.readouterr().err

    @pytest.mark.parametrize("column", ["start_script", "stop_script"])
    def test_a_missing_lifecycle_script_refuses(
        self, db_path, tmp_path, column, capsys,
    ):
        """F152-14. Without this the file is accepted, the row deploys, the
        listing says DEPLOYED — and the Router then refuses the start."""
        payload = _vllm_payload()
        payload.pop(column)
        self._refuses(db_path, tmp_path, payload)
        err = capsys.readouterr().err
        assert column in err
        # Its own code: an empty column is a per-host provisioning gap, and
        # `EC.profiles` classifies it differently from a wrong name.
        assert "SCRIPT_NAME_NULL" in err

    def test_a_stale_start_script_refuses_and_names_the_expected_file(
        self, db_path, tmp_path, capsys,
    ):
        """The case a NULL check alone would have missed: the column is
        filled, and filled with the name the container had BEFORE it was
        renamed. The refusal has to carry the name to write instead, because
        that string is the operator's whole next action."""
        payload = _vllm_payload(start_script="vllm_former_name_start.sh")
        self._refuses(db_path, tmp_path, payload)
        err = capsys.readouterr().err
        assert "start_script" in err
        assert "vllm_intake_start.sh" in err

    def test_renaming_the_container_alone_refuses(
        self, db_path, tmp_path, capsys,
    ):
        """The same defect from the other side: editing `container_name` and
        forgetting the scripts is the ordinary way a good row goes stale."""
        payload = _vllm_payload(container_name="vllm_renamed")
        payload["start_script"] = "vllm_intake_start.sh"
        self._refuses(db_path, tmp_path, payload)
        assert "vllm_renamed_start.sh" in capsys.readouterr().err

    def test_a_missing_nested_required_fact_refuses_by_its_dotted_name(
        self, db_path, tmp_path, capsys,
    ):
        payload = _trt_payload()
        del payload["cli_flags"]["runtime"]["max_batch_size"]
        self._refuses(db_path, tmp_path, payload)
        assert "cli_flags.runtime.max_batch_size" in capsys.readouterr().err

    def test_a_value_out_of_range_refuses(self, db_path, tmp_path, capsys):
        self._refuses(db_path, tmp_path, _vllm_payload(kv_cache_budget_default=1.5))
        err = capsys.readouterr().err
        assert "kv_cache_budget_default" in err and "OUT_OF_RANGE" in err

    def test_a_context_on_the_fraction_scale_refuses(self, db_path, tmp_path, capsys):
        """The unit confusion FIELD_UNITS exists for."""
        self._refuses(db_path, tmp_path, _vllm_payload(context_ui_max=0.85))
        assert "context_ui_max" in capsys.readouterr().err

    def test_an_ordering_violation_refuses(self, db_path, tmp_path, capsys):
        self._refuses(db_path, tmp_path, _vllm_payload(
            kv_cache_budget_default=0.9, kv_cache_budget_ui_max=0.85,
        ))
        assert "ORDER_VIOLATION" in capsys.readouterr().err

    def test_an_unknown_key_refuses(self, db_path, tmp_path, capsys):
        self._refuses(db_path, tmp_path, _vllm_payload(prt=8199))
        err = capsys.readouterr().err
        assert "prt" in err and "UNKNOWN_KEY" in err

    @pytest.mark.parametrize("column", [
        "runtime_status", "created_via", "last_updated",
    ])
    def test_a_non_writable_key_refuses_with_its_reason(
        self, db_path, tmp_path, column, capsys,
    ):
        self._refuses(db_path, tmp_path, _vllm_payload(**{column: "x"}))
        err = capsys.readouterr().err
        assert column in err and "NOT_WRITABLE" in err

    @pytest.mark.parametrize("column", [
        "max_context_ui_value", "max_context_ui_min",
        "kv_cache_budget_ui_value", "kv_cache_budget_ui_min",
        "kv_cache_dtype_ui_value",
    ])
    def test_a_column_dropped_by_012_refuses_as_unknown(
        self, db_path, tmp_path, column, capsys,
    ):
        """These five were NOT_WRITABLE until migration 012 dropped them, and
        the refusal changed class with the drop: a closed column is a ruling,
        a dropped one is not a column at all. An operator carrying a manifest
        written before the drop should read the second answer, not the first
        — and either way the row is not written.
        """
        self._refuses(db_path, tmp_path, _vllm_payload(**{column: "x"}))
        err = capsys.readouterr().err
        assert column in err and "UNKNOWN_KEY" in err
        assert "NOT_WRITABLE" not in err

    def test_a_non_canonical_value_refuses_and_names_the_canonical_set(
        self, db_path, tmp_path, capsys,
    ):
        """Campaign P19: intake never rewrites. The manifest spelling is
        refused with the canonical spelling shown, not silently mapped."""
        self._refuses(db_path, tmp_path, _vllm_payload(quantization="ModelOpt_NVFP4"))
        err = capsys.readouterr().err
        assert "NOT_CANONICAL" in err and "modelopt_nvfp4" in err

    def test_an_unsupported_runtime_refuses(self, db_path, tmp_path, capsys):
        """`sglang` is a canonical family with no emitter — a row that could
        never generate does not enter the table."""
        self._refuses(db_path, tmp_path, _vllm_payload(runtime="sglang"))
        assert "UNSUPPORTED_RUNTIME" in capsys.readouterr().err

    def test_a_duplicate_profile_id_refuses(self, db_path, tmp_path, capsys):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        second = tmp_path / "again"
        second.mkdir()
        before = _fingerprint(db_path)
        assert _intake(db_path, _write(second, _vllm_payload())) != 0
        assert _fingerprint(db_path) == before
        err = capsys.readouterr().err
        assert "DUPLICATE_PROFILE_ID" in err and "intake-update" in err

    def test_a_missing_identity_column_refuses(self, db_path, tmp_path, capsys):
        payload = _vllm_payload()
        del payload["client_id"]
        self._refuses(db_path, tmp_path, payload)
        assert "MISSING_REQUIRED_KEY" in capsys.readouterr().err

    def test_every_problem_is_reported_in_one_pass(self, db_path, tmp_path, capsys):
        """Four distinct faults, one run. An operator correcting a
        hand-written file otherwise pays one round trip per mistake."""
        payload = _vllm_payload(
            prt=8199, created_via="migration", quantization="ModelOpt_NVFP4",
        )
        del payload["port"]
        self._refuses(db_path, tmp_path, payload)
        err = capsys.readouterr().err
        assert "prt" in err
        assert "created_via" in err
        assert "quantization" in err
        assert "port" in err
        assert "Nothing was written." in err

    def test_a_typo_names_both_the_bad_key_and_the_field_it_failed_to_supply(
        self, db_path, tmp_path, capsys,
    ):
        payload = _vllm_payload(prt=8199)
        del payload["port"]
        self._refuses(db_path, tmp_path, payload)
        err = capsys.readouterr().err
        assert "prt: UNKNOWN_KEY" in err
        assert "port: REQUIRED_FIELD_NULL" in err


class TestFileShape:

    def test_a_list_is_not_an_intake_file(self, tmp_path):
        path = tmp_path / "rows.yaml"
        path.write_text("- a: 1\n", encoding="utf-8")
        with pytest.raises(IntakeFileError):
            load_intake_file(path)

    def test_an_empty_file_is_refused(self, tmp_path):
        path = tmp_path / "empty.yaml"
        path.write_text("", encoding="utf-8")
        with pytest.raises(IntakeFileError):
            load_intake_file(path)

    def test_an_unparseable_file_refuses_without_writing(self, db_path, tmp_path, capsys):
        path = tmp_path / "broken.json"
        path.write_text("{not json", encoding="utf-8")
        before = _fingerprint(db_path)
        assert _intake(db_path, path) != 0
        assert _fingerprint(db_path) == before
        assert "Nothing was written." in capsys.readouterr().err

    def test_a_missing_file_refuses_without_writing(self, db_path, tmp_path):
        before = _fingerprint(db_path)
        assert _intake(db_path, tmp_path / "nope.yaml") != 0
        assert _fingerprint(db_path) == before


# =====================================================================
# Reconcile hook discipline
# =====================================================================

class TestReconcileHook:
    """The hook DECISION, observed through the factory spy.

    These tests make `db_path` authoritative first, because otherwise the
    WO-1C guard answers before the factory is ever consulted and every
    count would be zero for the wrong reason.
    """

    @pytest.fixture(autouse=True)
    def _authoritative(self, monkeypatch, db_path):
        make_authoritative(monkeypatch, db_path)

    def test_the_hook_fires_once_on_success(self, db_path, tmp_path, reconcile_hook):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        assert reconcile_hook.calls == 1
        assert reconcile_hook.profile_ids == ("vllm-intake",)

    def test_the_hook_never_fires_on_a_refusal(self, db_path, tmp_path, reconcile_hook):
        payload = _vllm_payload()
        del payload["port"]
        assert _intake(db_path, _write(tmp_path, payload)) != 0
        assert reconcile_hook.calls == 0

    def test_the_hook_never_fires_on_a_duplicate(self, db_path, tmp_path, reconcile_hook):
        _intake(db_path, _write(tmp_path, _vllm_payload()))
        second = tmp_path / "again"
        second.mkdir()
        assert _intake(db_path, _write(second, _vllm_payload())) != 0
        assert reconcile_hook.calls == 1, "only the first, successful intake"

    def test_no_reconcile_is_honoured(self, db_path, tmp_path, reconcile_hook):
        """The write still commits; only the convergence is deferred."""
        assert _intake(
            db_path, _write(tmp_path, _vllm_payload()), "--no-reconcile",
        ) == 0
        assert reconcile_hook.calls == 0
        with RegistryStore(db_path) as store:
            assert store.get_instance("vllm-intake") is not None


class TestATempRegistryNeverConverges:
    """WO-1C, F152-01A. The property the incident cost us.

    No `--no-reconcile` anywhere in this class, and no fake hook factory:
    the real composition runs and `deploy_seam` fails the test if anything
    reaches the deploy port. `db_path` is an ordinary tmp database, which
    is exactly what every test and every scratch experiment uses.
    """

    def test_intake_commits_and_contacts_nothing(
        self, db_path, tmp_path, deploy_seam, capsys,
    ):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        assert not deploy_seam.reached
        with RegistryStore(db_path) as store:
            assert store.get_instance("vllm-intake") is not None
        assert NOT_STATE_ROOT_REGISTRY in capsys.readouterr().out

    def test_add_instance_commits_and_contacts_nothing(self, db_path, deploy_seam):
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "add-instance", "vllm-probe", "model/x", "vllm",
            "--client-id", "internal_2", "--container-name", "vllm_probe",
            "--image", "img:1", "--port", "8299",
            "--tool-parser", "hermes", "--reasoning-parser", "qwen3",
        ]) == 0
        assert not deploy_seam.reached

    def test_update_instance_commits_and_contacts_nothing(
        self, db_path, tmp_path, deploy_seam,
    ):
        """A complete, generatable row updated on a generator-relevant
        column — the exact shape that owed reconciliation and published a
        bundle to the device during WO-1B."""
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "update-instance", "vllm-intake",
            "--kv-cache-budget-default", "0.5",
        ]) == 0
        assert not deploy_seam.reached
        with RegistryStore(db_path) as store:
            assert store.get_instance("vllm-intake").kv_cache_budget_default == 0.5

    def test_the_skip_is_reported_not_silent(self, db_path, tmp_path, deploy_seam, capsys):
        """A withheld convergence has to be visible. Silence here is
        indistinguishable from `--no-reconcile`, which is a different fact:
        there, the operator asked."""
        _intake(db_path, _write(tmp_path, _vllm_payload()))
        out = capsys.readouterr().out
        # The per-client line carries the TYPED reason; the
        # aggregate is DEGRADED because the guard held rather than failed.
        assert NOT_STATE_ROOT_REGISTRY in out
        assert "DEGRADED" in out
        assert "reconcile --all" in out


# =====================================================================
# update-instance: the two missing launch flags
# =====================================================================

class TestUpdateInstanceLaunchFlags:
    """Both columns were updatable in the store all along; only the
    operator-facing flag was missing. Proven through the real parser."""

    def _seed(self, db_path, tmp_path):
        assert _intake(
            db_path, _write(tmp_path, _vllm_payload()), "--no-reconcile",
        ) == 0

    def test_dtype_round_trips(self, db_path, tmp_path):
        self._seed(db_path, tmp_path)
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "update-instance", "vllm-intake",
            "--dtype", "float16", "--no-reconcile",
        ]) == 0
        with RegistryStore(db_path) as store:
            assert store.get_instance("vllm-intake").dtype == "float16"

    def test_model_revision_round_trips(self, db_path, tmp_path):
        self._seed(db_path, tmp_path)
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "update-instance", "vllm-intake",
            "--model-revision", "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
            "--no-reconcile",
        ]) == 0
        with RegistryStore(db_path) as store:
            row = store.get_instance("vllm-intake")
        assert row.model_revision == "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c"

    def test_both_in_one_patch(self, db_path, tmp_path):
        self._seed(db_path, tmp_path)
        assert main([
            "--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "update-instance", "vllm-intake",
            "--dtype", "float16", "--model-revision", "abc123",
            "--no-reconcile",
        ]) == 0
        with RegistryStore(db_path) as store:
            row = store.get_instance("vllm-intake")
        assert (row.dtype, row.model_revision) == ("float16", "abc123")

    def test_every_mapped_arg_exists_on_the_parser(self):
        """Guards the dest->column table against a rename on either side: an
        entry whose dest no longer exists would silently stop patching."""
        from Gepetto.EC.registry.cli import build_parser

        parsed = build_parser().parse_args(["update-instance", "x"])
        missing = [arg for arg in _UPDATE_FIELD_BY_ARG if not hasattr(parsed, arg)]
        assert missing == []

    def test_every_mapped_column_is_really_a_column(self):
        columns = set(RuntimeInstance.__dataclass_fields__)
        assert set(_UPDATE_FIELD_BY_ARG.values()) <= columns


# =====================================================================
# Every emitter-required field has a writer
# =====================================================================

CLI_WRITABLE_COLUMNS = frozenset(_UPDATE_FIELD_BY_ARG.values())


def _checked_fields(runtime: str) -> list[str]:
    """Every field the completeness authority reads for ``runtime``.

    `required_fields` plus the lifecycle-script columns the emitter derives
    and compares. Both halves come from the emitter itself, so a
    field that enters either one enrols itself in the coverage below; a
    hand-listed set would be complete only until the next emitter change.
    """
    emitter = _EMITTERS[runtime]
    probe = _vllm_probe_row() if runtime == "vllm" else _trt_probe_row()
    return [*emitter.required_fields, *emitter.lifecycle_scripts(probe)]


def _vllm_probe_row() -> RuntimeInstance:
    return plan_intake(
        _vllm_payload(), created_via="assessment", now=TS
    ).candidate


def _trt_probe_row() -> RuntimeInstance:
    return plan_intake(
        _trt_payload(), created_via="assessment", now=TS
    ).candidate


class TestEveryRequiredFieldHasAWriter:
    """The chain this AP exists to close.

    A field an emitter cannot launch without, that no sanctioned writer can
    set, is a row the Registry can never be brought to generate — the
    operator's only remaining move is a hand-written UPDATE against the
    live database, which is the practice BL-152 is replacing.

    Driven from `_EMITTERS` so a future required field enrols itself. A
    hand-listed set would be complete only until the next emitter change,
    which is exactly when it matters.
    """

    @pytest.mark.parametrize("runtime", sorted(_EMITTERS))
    def test_each_checked_field_has_a_declared_unit(self, runtime):
        missing = [
            name for name in _checked_fields(runtime) if name not in FIELD_UNITS
        ]
        assert missing == [], f"{runtime}: no FIELD_UNITS entry for {missing}"

    @pytest.mark.parametrize("runtime", sorted(_EMITTERS))
    def test_each_checked_field_has_a_sanctioned_writer(self, runtime):
        """A nested fact is written through the column that carries it:
        `cli_flags.runtime.max_batch_size` is reachable because `cli_flags`
        is intake-writable and `--cli-flags` exists."""
        unwritable = []
        for name in _checked_fields(runtime):
            root = name.split(".")[0]
            if not (intake_writable(root) or root in CLI_WRITABLE_COLUMNS):
                unwritable.append(name)
        assert unwritable == [], (
            f"{runtime} checks {unwritable}, which no intake key and no CLI "
            "flag can set"
        )

    @pytest.mark.parametrize("runtime", sorted(_EMITTERS))
    def test_the_lifecycle_script_columns_are_inside_the_checked_set(
        self, runtime
    ):
        """Non-vacuity of the two tests above for F152-14: they would still
        pass if `lifecycle_scripts` silently returned nothing, and an emitter
        whose columns are never checked is exactly the defect this closes."""
        assert {"start_script", "stop_script"} <= set(_checked_fields(runtime))

    def test_the_emitters_are_actually_registered(self):
        """The two tests above pass vacuously against an empty table."""
        assert set(_EMITTERS) >= {"vllm", "tensorrt"}

    def test_intake_alone_can_supply_every_checked_field(self):
        """Stronger than the disjunction above, and the claim MUST 1 makes:
        a single intake file is enough — no follow-up update-instance is
        needed to make a row generatable."""
        not_intakeable = sorted(
            name for runtime in _EMITTERS
            for name in _checked_fields(runtime)
            if not intake_writable(name.split(".")[0])
        )
        assert not_intakeable == []


# =====================================================================
# plan_intake purity
# =====================================================================

class TestPlanIntakeIsStoreFree:

    def test_it_decides_without_a_database(self):
        """The candidate is judged in memory; the command owns the
        transaction. Never persist-then-check."""
        plan = plan_intake(_vllm_payload(), created_via="assessment", now=TS)
        assert plan.ok
        assert isinstance(plan.candidate, RuntimeInstance)
        assert plan.candidate.created_via == "assessment"

    def test_a_refusing_plan_carries_no_candidate(self):
        payload = _vllm_payload()
        del payload["port"]
        plan = plan_intake(payload, created_via="assessment", now=TS)
        assert not plan.ok
        assert plan.candidate is None
        assert [r.field for r in plan.refusals] == ["port"]

    def test_the_file_cannot_claim_its_own_provenance(self):
        plan = plan_intake(
            _vllm_payload(created_via="migration"),
            created_via="assessment", now=TS,
        )
        assert [(r.field, r.code) for r in plan.refusals] == [
            ("created_via", "NOT_WRITABLE"),
        ]


# =====================================================================
# Governed update (BL-157 AP-3B): intake-update
# =====================================================================

def _intake_update(db_path, source, *extra) -> int:
    return main(["--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "intake-update", str(source), *extra])


def _row(db_path, profile_id="vllm-intake"):
    with RegistryStore(db_path) as store:
        return store.get_instance(profile_id)


class TestGovernedUpdate:
    """An existing row + a stated change -> a complete candidate -> the SAME
    checks as a create -> one write, or nothing."""

    @pytest.fixture
    def created(self, db_path, tmp_path):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        return _row(db_path)

    def _update(self, db_path, tmp_path, change, name="update.yaml"):
        return _intake_update(db_path, _write(tmp_path, {"runtime_profile_id": "vllm-intake", **change}, name))

    def test_a_change_is_written_and_provenance_is_untouched(self, db_path, tmp_path, created, capsys):
        from Gepetto.EC.registry.launch_schema import profile_revision

        capsys.readouterr()
        assert self._update(db_path, tmp_path, {
            "default_temperature": 0.2, "context_ui_max": 32768, "quantization": None,
            "cli_flags": {"runtime": {"speculative_config": '{"method":"mtp","n":3}'}},
        }) == 0
        after = _row(db_path)
        assert (after.default_temperature, after.context_ui_max, after.quantization) == (0.2, 32768, None)
        assert json.loads(after.cli_flags) == {"runtime": {"speculative_config": '{"method":"mtp","n":3}'}}
        assert (after.created_via, after.created_by, after.created_at, after.registered_at) == (
            created.created_via, created.created_by, created.created_at, created.registered_at)
        assert after.last_updated != created.last_updated
        out = capsys.readouterr().out
        assert "Updated (intake): vllm-intake" in out
        assert f"profile_revision: {profile_revision(after)}" in out
        assert profile_revision(after) != profile_revision(created)

    def test_the_same_values_are_unchanged_and_write_nothing(self, db_path, tmp_path, created, capsys):
        before = _fingerprint(db_path)
        capsys.readouterr()
        assert self._update(db_path, tmp_path, {"default_temperature": None, "port": 8199}) == 0
        assert _fingerprint(db_path) == before
        assert "Unchanged: vllm-intake" in capsys.readouterr().out

    @pytest.mark.parametrize("change", [
        {"model_id": "nvidia/Other"},
        {"runtime": "tensorrt"},
        {"device": "proart"},
    ])
    def test_an_identity_change_is_refused(self, db_path, tmp_path, created, capsys, change):
        before = _fingerprint(db_path)
        assert self._update(db_path, tmp_path, change) == 1
        assert _fingerprint(db_path) == before
        assert "IDENTITY_CHANGE" in capsys.readouterr().err

    @pytest.mark.parametrize("change,code", [
        ({"kv_cache_budget_default": 85}, "OUT_OF_RANGE"),
        ({"context_ui_max": 50000}, "ORDER_VIOLATION"),
        ({"quantization": "NVFP4"}, "NOT_CANONICAL"),
        ({"container_name": "vllm_renamed"}, "SCRIPT_NAME_MISMATCH"),
        ({"dtype": None}, "REQUIRED_FIELD_NULL"),
        ({"created_via": "migration"}, "NOT_WRITABLE"),
    ])
    def test_the_create_checks_refuse_an_update(self, db_path, tmp_path, created, capsys, change, code):
        before = _fingerprint(db_path)
        assert self._update(db_path, tmp_path, change) == 1
        assert _fingerprint(db_path) == before
        assert code in capsys.readouterr().err

    def test_an_absent_profile_is_refused(self, db_path, tmp_path, capsys):
        assert self._update(db_path, tmp_path, {"default_temperature": 0.2}) == 1
        assert "PROFILE_NOT_FOUND" in capsys.readouterr().err

    def test_plan_update_keeps_what_intake_may_not_write(self):
        existing = plan_intake(_vllm_payload(), created_via="assessment", now=TS).candidate
        from Gepetto.EC.registry.intake import plan_update

        plan = plan_update(existing, {"runtime_profile_id": "vllm-intake", "default_max_tokens": 2048},
                           now="2026-10-05T00:00:00+00:00")
        assert plan.ok, plan.refusals
        assert plan.candidate.default_max_tokens == 2048
        assert (plan.candidate.created_via, plan.candidate.registered_at, plan.candidate.runtime_status) == (
            "assessment", TS, existing.runtime_status)
        assert plan.candidate.last_updated == "2026-10-05T00:00:00+00:00"


# =====================================================================
# container_name collision (F152-23)
# =====================================================================

class TestContainerNameCollision:
    """Two profiles, one container: refused before any write, classified."""

    def test_a_create_reusing_a_container_name_is_refused(self, db_path, tmp_path, capsys):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        before = _fingerprint(db_path)
        other = tmp_path / "other"
        other.mkdir()
        assert _intake(db_path, _write(other, _vllm_payload(
            runtime_profile_id="vllm-other", model_id="nvidia/Other"))) == 1
        assert _fingerprint(db_path) == before
        assert "CONTAINER_NAME_COLLISION" in capsys.readouterr().err

    def test_an_update_taking_another_profiles_container_name_is_refused(self, db_path, tmp_path, capsys):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        other = tmp_path / "other"
        other.mkdir()
        assert _intake(db_path, _write(other, _vllm_payload(
            runtime_profile_id="vllm-other", model_id="nvidia/Other", container_name="vllm_other"))) == 0
        before = _fingerprint(db_path)
        capsys.readouterr()
        assert _intake_update(db_path, _write(other, {
            "runtime_profile_id": "vllm-other", "container_name": "vllm_intake",
            "start_script": "vllm_intake_start.sh"}, "update.yaml")) == 1
        assert _fingerprint(db_path) == before
        assert "CONTAINER_NAME_COLLISION" in capsys.readouterr().err

    def test_the_tooling_writers_refuse_it_too(self, db_path):
        from Gepetto.EC.registry.tooling import (
            ContainerNameCollisionError,
            RegistryTooling,
        )

        first = plan_intake(_vllm_payload(), created_via="assessment", now=TS).candidate
        second = plan_intake(_vllm_payload(runtime_profile_id="vllm-other", model_id="nvidia/Other",
                                           container_name="vllm_other"),
                             created_via="assessment", now=TS).candidate
        with RegistryStore(db_path) as store:
            tooling = RegistryTooling(store)
            tooling.add_instance(first)
            clash = plan_intake(_vllm_payload(runtime_profile_id="vllm-clash", model_id="nvidia/Clash"),
                                created_via="assessment", now=TS).candidate
            with pytest.raises(ContainerNameCollisionError) as caught:
                tooling.add_instance(clash)
            assert caught.value.code == "CONTAINER_NAME_COLLISION"
            tooling.add_instance(second)
            with pytest.raises(ContainerNameCollisionError):
                tooling.update_instance("vllm-other", container_name="vllm_intake")
            # Keeping one's own name is not a collision.
            assert tooling.update_instance("vllm-intake", container_name="vllm_intake")
            assert store.count_instances() == 2

    @pytest.mark.parametrize("clear_first", [True, False])
    def test_a_bulk_import_with_a_collision_writes_nothing(self, db_path, clear_first):
        """O-3: `import` and `import-baseline` both go through
        `import_instances`, which refuses before the backup, clear or insert.
        (`container_name` is seedable-local, so a baseline file cannot carry
        one; the shared batch check is the guard for both paths.)"""
        from Gepetto.EC.registry.tooling import (
            ContainerNameCollisionError,
            RegistryTooling,
        )

        first = plan_intake(_vllm_payload(), created_via="assessment", now=TS).candidate
        clash = plan_intake(_vllm_payload(runtime_profile_id="vllm-clash", model_id="nvidia/Clash"),
                            created_via="assessment", now=TS).candidate
        keep = plan_intake(_vllm_payload(runtime_profile_id="vllm-keep", model_id="nvidia/Keep",
                                         container_name="vllm_keep"), created_via="assessment", now=TS).candidate
        with RegistryStore(db_path) as store:
            RegistryTooling(store).add_instance(keep)
        before = _fingerprint(db_path)
        with RegistryStore(db_path) as store:
            with pytest.raises(ContainerNameCollisionError) as caught:
                RegistryTooling(store).import_instances([first, clash], clear_first=clear_first)
        assert caught.value.code == "CONTAINER_NAME_COLLISION"
        assert _fingerprint(db_path) == before
        assert not (db_path.parent / "backups").exists() or not list(
            (db_path.parent / "backups").glob("*pre_import*"))

    def test_the_import_command_refuses_a_colliding_snapshot(self, db_path, tmp_path, capsys):
        first = plan_intake(_vllm_payload(), created_via="assessment", now=TS).candidate
        clash = plan_intake(_vllm_payload(runtime_profile_id="vllm-clash", model_id="nvidia/Clash"),
                            created_via="assessment", now=TS).candidate
        from Gepetto.EC.registry.tooling import _instance_to_dict

        source = tmp_path / "snapshot.json"
        source.write_text(json.dumps({"instances": [_instance_to_dict(first), _instance_to_dict(clash)]}),
                          encoding="utf-8")
        before = _fingerprint(db_path)
        assert main(["--db", str(db_path), "--governance-db", str(scratch_governance_beside(db_path)), "import", "--source", str(source)]) == 1
        assert _fingerprint(db_path) == before
        assert "CONTAINER_NAME_COLLISION" in capsys.readouterr().err


# =====================================================================
# chat_template: an in-image file of a digest-pinned image (BL-157 AP-4-pre)
# =====================================================================

PINNED = "nvcr.io/nvidia/vllm@sha256:" + "5" * 64
IN_IMAGE = "/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja"
HF_MOUNT = {"mounts": {"hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"}}


class TestChatTemplateIntake:
    """F152-11 opened for its first qualified consumer: intake admits the
    template only as a path inside a digest-pinned image, the vLLM emitter
    renders it, and the revision digests it when stated."""

    def _refuses_with(self, db_path, tmp_path, capsys, code, **changes):
        before = _fingerprint(db_path)
        assert _intake(db_path, _write(tmp_path, _vllm_payload(**changes))) != 0
        assert _fingerprint(db_path) == before
        err = capsys.readouterr().err
        assert "chat_template" in err and code in err

    def test_an_in_image_template_of_a_pinned_image_becomes_a_flag(self, db_path, tmp_path):
        from Gepetto.EC.registry.generator.vllm import build_spec, build_start_script

        payload = _vllm_payload(container_image=PINNED, chat_template=IN_IMAGE,
                                cli_flags={"container": HF_MOUNT, "runtime": {"enable_auto_tool_choice": True}})
        assert _intake(db_path, _write(tmp_path, payload)) == 0
        row = _row(db_path)
        assert row.chat_template == IN_IMAGE
        serve = build_start_script(row)[build_start_script(row).index("vllm serve"):]
        assert f"--chat-template {IN_IMAGE}" in serve
        assert f"--chat-template={IN_IMAGE}" in build_spec(row)["qualified"]["fixed_flags"]

    @pytest.mark.parametrize("template", [
        "templates/llama4.jinja", r"C:\templates\llama4.jinja", "/opt/../etc/llama4.jinja",
        "/opt/with space.jinja",
    ])
    def test_a_relative_or_host_shaped_path_is_not_in_the_image(self, db_path, tmp_path, capsys, template):
        self._refuses_with(db_path, tmp_path, capsys, "CHAT_TEMPLATE_NOT_IN_IMAGE",
                           container_image=PINNED, chat_template=template)

    def test_a_template_under_a_mount_target_is_a_host_file(self, db_path, tmp_path, capsys):
        self._refuses_with(db_path, tmp_path, capsys, "CHAT_TEMPLATE_MOUNTED",
                           container_image=PINNED,
                           chat_template="/root/.cache/huggingface/templates/llama4.jinja",
                           cli_flags={"container": HF_MOUNT})

    def test_an_unpinned_image_cannot_identify_its_template(self, db_path, tmp_path, capsys):
        self._refuses_with(db_path, tmp_path, capsys, "CHAT_TEMPLATE_IMAGE_NOT_PINNED",
                           chat_template=IN_IMAGE)

    def test_intake_update_applies_the_same_rule(self, db_path, tmp_path, capsys):
        assert _intake(db_path, _write(tmp_path, _vllm_payload())) == 0
        before = _fingerprint(db_path)
        update = tmp_path / "update.json"
        update.write_text(json.dumps({"runtime_profile_id": "vllm-intake", "chat_template": IN_IMAGE}),
                          encoding="utf-8")
        assert _intake_update(db_path, str(update)) != 0
        assert _fingerprint(db_path) == before
        assert "CHAT_TEMPLATE_IMAGE_NOT_PINNED" in capsys.readouterr().err

    def test_a_tensorrt_row_refuses_a_template_it_would_not_render(self, db_path, tmp_path, capsys):
        before = _fingerprint(db_path)
        payload = _trt_payload(container_image="nvcr.io/nvidia/tensorrt-llm/release@sha256:" + "6" * 64,
                               chat_template=IN_IMAGE)
        assert _intake(db_path, _write(tmp_path, payload)) != 0
        assert _fingerprint(db_path) == before
        assert "EMITTER_REFUSED" in capsys.readouterr().err

    def test_a_tag_at_digest_reference_is_accepted_and_rendered_verbatim(self, db_path, tmp_path):
        """BL-157 AP-4-pre R1: `<repo>:<tag>@<digest>` is a docker reference
        (`name [":" tag] ["@" digest]`). Intake, the chat_template pin and both
        generated artefacts carry it verbatim; nothing parses it."""
        from Gepetto.EC.registry.generator.vllm import build_spec, build_start_script

        tagged = "nvcr.io/nvidia/vllm:26.09-py3@sha256:" + "5" * 64
        payload = _vllm_payload(container_image=tagged, chat_template=IN_IMAGE)
        assert _intake(db_path, _write(tmp_path, payload)) == 0
        row = _row(db_path)
        assert row.container_image == tagged and row.runtime_release == "vLLM 26.09-py3"
        assert f'IMAGE="{tagged}"' in build_start_script(row)
        assert build_spec(row)["profile"]["image"] == tagged
