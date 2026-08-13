# ---
# Header_Standard: "V1.4"
# Title: "BL-077 AP-2 — runtime-instance selection tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl077Ap2InstanceSelection"
# FilePath: "Gepetto/M2/tests/test_bl077_ap2_instance_selection.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for M2's runtime-instance selection: canonical RUNNING-first
#   comparison, runtime priority as second criterion, runtime_profile_id as a
#   deterministic third, and the explicit no-RUNNING-instance behaviour
#   (best-available is selected, never refused; the caller distinguishes it via
#   is_running). Includes a regression test pinning that the forbidden lowercase
#   status can never satisfy the running check, and an /execute integration test
#   proving RUNNING-first outranks runtime priority end-to-end.
# DocID: "bl077-ap2-test-selection-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""Selection of the runtime_instances row /execute routes on (BL-077 AP-2)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import VALID_STATUSES
from Gepetto.M2.service import (
    RUNNING_STATUS,
    app as m2_app,
    is_running,
    select_instance,
)

# Canonical UUIDv4 — /execute hard-rejects a missing/non-canonical id.
CANON = "22222222-2222-4222-8222-222222222222"
TS = "2026-08-12T12:00:00+00:00"


def _inst(profile_id: str, runtime: str = "vllm", status: str = "OFF"):
    """The three attributes the selection key reads, and nothing else."""
    return SimpleNamespace(
        runtime_profile_id=profile_id,
        runtime=runtime,
        runtime_status=status,
    )


# ============================================================================
# Canonical status coupling
# ============================================================================


class TestCanonicalStatus:

    def test_running_status_is_a_canonical_value(self):
        """The single source of truth for the value set is the registry store.

        If RUNNING is ever renamed or removed upstream, this fails loudly here
        rather than degrading the first selection criterion to a constant — the
        exact failure mode BL-077 AP-2 repairs.
        """
        assert RUNNING_STATUS in VALID_STATUSES

    def test_lowercase_status_is_never_running(self):
        """Regression: lowercase is forbidden on write and must not match."""
        assert is_running(_inst("p1", status="running")) is False
        assert is_running(_inst("p1", status="RUNNING")) is True

    def test_other_canonical_states_are_not_running(self):
        for status in sorted(VALID_STATUSES - {RUNNING_STATUS}):
            assert is_running(_inst("p1", status=status)) is False


# ============================================================================
# Criterion 1: RUNNING first
# ============================================================================


class TestRunningFirst:

    def test_running_beats_non_running(self):
        chosen = select_instance([
            _inst("a-off", "vllm", "OFF"),
            _inst("b-running", "vllm", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "b-running"

    def test_running_outranks_runtime_priority(self):
        """Criterion 1 dominates criterion 2: a RUNNING tensorrt row wins over
        an OFF vllm row even though vllm has the better runtime priority."""
        chosen = select_instance([
            _inst("a-vllm-off", "vllm", "OFF"),
            _inst("z-trt-running", "tensorrt", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "z-trt-running"

    def test_running_outranks_profile_id_ordering(self):
        """Criterion 1 dominates criterion 3 too — the alphabetically first row
        is not selected when a later one is RUNNING."""
        chosen = select_instance([
            _inst("aaa", "vllm", "LOADING"),
            _inst("zzz", "vllm", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "zzz"

    @pytest.mark.parametrize("non_running", sorted(VALID_STATUSES - {"RUNNING"}))
    def test_running_beats_every_other_canonical_state(self, non_running):
        chosen = select_instance([
            _inst("a-other", "vllm", non_running),
            _inst("b-running", "vllm", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "b-running"


# ============================================================================
# Criterion 2: runtime priority
# ============================================================================


class TestRuntimePriority:

    def test_vllm_before_tensorrt_before_sglang(self):
        chosen = select_instance([
            _inst("c", "sglang", "RUNNING"),
            _inst("b", "tensorrt", "RUNNING"),
            _inst("a", "vllm", "RUNNING"),
        ])
        assert chosen.runtime == "vllm"

    def test_trt_and_tensorrt_share_a_rank(self):
        """Equal priority falls through to the profile-id tie-break."""
        chosen = select_instance([
            _inst("z-trt", "trt", "RUNNING"),
            _inst("a-tensorrt", "tensorrt", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "a-tensorrt"

    def test_unknown_runtime_sorts_last_but_is_selectable(self):
        chosen = select_instance([
            _inst("a-mystery", "some-new-runtime", "RUNNING"),
            _inst("z-vllm", "vllm", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "z-vllm"
        # Still selectable when it is the only candidate.
        solo = select_instance([_inst("a-mystery", "some-new-runtime", "RUNNING")])
        assert solo.runtime_profile_id == "a-mystery"

    def test_priority_applies_among_non_running_rows_too(self):
        chosen = select_instance([
            _inst("a-trt", "tensorrt", "OFF"),
            _inst("z-vllm", "vllm", "OFF"),
        ])
        assert chosen.runtime == "vllm"


# ============================================================================
# Criterion 3: runtime_profile_id, deterministic
# ============================================================================


class TestDeterminism:

    def test_profile_id_breaks_the_tie(self):
        chosen = select_instance([
            _inst("vllm-b", "vllm", "RUNNING"),
            _inst("vllm-a", "vllm", "RUNNING"),
        ])
        assert chosen.runtime_profile_id == "vllm-a"

    def test_same_input_any_order_same_choice(self):
        """Input order must not influence the outcome: the third criterion is a
        unique primary key, so the ordering is total."""
        rows = [
            _inst("vllm-b", "vllm", "OFF"),
            _inst("trt-a", "tensorrt", "RUNNING"),
            _inst("vllm-a", "vllm", "OFF"),
            _inst("sglang-a", "sglang", "RUNNING"),
        ]
        expected = select_instance(rows).runtime_profile_id
        assert expected == "trt-a"
        for rotation in range(len(rows)):
            rotated = rows[rotation:] + rows[:rotation]
            assert select_instance(rotated).runtime_profile_id == expected
        assert select_instance(list(reversed(rows))).runtime_profile_id == expected


# ============================================================================
# No RUNNING instance — explicit, not an accident of sort order
# ============================================================================


class TestNoRunningInstance:

    def test_best_available_is_selected_not_refused(self):
        """Fact 6: OFF/LOADING with nothing running is ordinary. Selection
        returns the best-available row rather than refusing."""
        chosen = select_instance([
            _inst("z-vllm", "vllm", "OFF"),
            _inst("a-trt", "tensorrt", "LOADING"),
        ])
        assert chosen is not None
        assert chosen.runtime_profile_id == "z-vllm"  # runtime priority decides

    def test_caller_can_tell_the_row_is_not_running(self):
        """The contract that makes 'select, do not refuse' safe: the caller — the
        later BL-077 ceiling guard included — can distinguish the case."""
        chosen = select_instance([_inst("a", "vllm", "OFF")])
        assert is_running(chosen) is False

    def test_all_off_is_still_deterministic(self):
        rows = [
            _inst("vllm-b", "vllm", "OFF"),
            _inst("vllm-a", "vllm", "OFF"),
            _inst("trt-a", "tensorrt", "OFF"),
        ]
        assert select_instance(rows).runtime_profile_id == "vllm-a"
        assert select_instance(list(reversed(rows))).runtime_profile_id == "vllm-a"

    def test_empty_list_returns_none(self):
        """Only an empty candidate list yields None; /execute answers 404 before
        selection is reached, so this is a total-function guarantee, not a path."""
        assert select_instance([]) is None


# ============================================================================
# /execute integration — selection reaches the governance bundle
# ============================================================================


WORKER_POLICY_SEL = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {"internal_2": {"allowed_tools": ["access_list"]}},
}


def _worker_row(profile_id: str, runtime: str, status: str) -> RuntimeInstance:
    """A worker-capable row for model nvidia/Qwen3-8B-NVFP4."""
    return RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime=runtime,
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities=json.dumps({"openai_chat": True, "tools": True}),
        runtime_status=status,
        model_display_name=f"Qwen3-8B-NVFP4 ({runtime})",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )


@pytest.fixture
def sel_client():
    m2_app.state.worker_policy = WORKER_POLICY_SEL
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = "http://127.0.0.1:8000"
    return TestClient(m2_app)


def _store_for(instances) -> MagicMock:
    store = MagicMock()
    store.list_instances_for_model.return_value = instances
    store.get_running_heavy_instance.return_value = next(
        (i for i in instances if i.runtime_status == RUNNING_STATUS), None
    )
    return store


class TestSelectionReachesTheBundle:

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("Gepetto.M2.service.forward_to_s5")
    def test_running_row_builds_the_bundle_over_better_priority(
        self, mock_forward, _s5_avail, sel_client
    ):
        """Fact 4: instances[0] feeds the governance bundle for every consumer.
        The RUNNING tensorrt row must win over the OFF vllm row, so the bundle
        describes the configuration that is actually serving."""
        mock_forward.return_value = {
            "termination": "final_answer", "final_answer": "ok",
        }
        store = _store_for([
            _worker_row("vllm-qwen8b", "vllm", "OFF"),
            _worker_row("trt-qwen8b", "tensorrt", "RUNNING"),
        ])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store):
            resp = sel_client.post("/execute", json={
                "message": "hello",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })

        assert resp.status_code == 200
        bundle = mock_forward.call_args.kwargs["bundle"]
        assert bundle["profile"]["runtime"] == "tensorrt"

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("Gepetto.M2.service.forward_to_s5")
    def test_all_off_still_serves_and_warns(
        self, mock_forward, _s5_avail, sel_client, caplog
    ):
        """No RUNNING instance is served, not refused — and the operator is told
        the routed row is not running."""
        mock_forward.return_value = {
            "termination": "final_answer", "final_answer": "ok",
        }
        store = _store_for([
            _worker_row("trt-qwen8b", "tensorrt", "OFF"),
            _worker_row("vllm-qwen8b", "vllm", "LOADING"),
        ])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             caplog.at_level("WARNING", logger="Gepetto.M2.service"):
            resp = sel_client.post("/execute", json={
                "message": "hello",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })

        assert resp.status_code == 200  # existing consumers keep working
        bundle = mock_forward.call_args.kwargs["bundle"]
        assert bundle["profile"]["runtime"] == "vllm"  # priority decided
        assert any("no RUNNING instance" in m for m in caplog.messages)
