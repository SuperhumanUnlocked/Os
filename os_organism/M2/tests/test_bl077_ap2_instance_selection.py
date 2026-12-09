"""Selection of the runtime_instances row /execute routes on."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import VALID_STATUSES
from os_organism.M2.service import (
    RUNNING_STATUS,
    is_running,
    select_instance,
)
from os_organism.M2.service import (
    app as m2_app,
)

pytestmark = [
    pytest.mark.os_organism_proof("m2.instance_selection.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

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

    # The constant's membership in VALID_STATUSES belongs to the registry, its
    # owner; re-asserting it here would test the import, not the coupling. What
    # remains below is is_running BEHAVIOUR, which is M2's.

    def test_lowercase_status_is_never_running(self):
        """Regression: lowercase is forbidden on write and must not match."""
        assert is_running(_inst("p1", status="running")) is False
        assert is_running(_inst("p1", status="RUNNING")) is True

    def test_other_canonical_states_are_not_running(self):
        for status in sorted(VALID_STATUSES - {RUNNING_STATUS}):
            assert is_running(_inst("p1", status=status)) is False
        # A selected non-running row stays distinguishable for the caller, which
        # is what makes 'select, do not refuse' safe.
        assert is_running(select_instance([_inst("a", "vllm", "OFF")])) is False


# ============================================================================
# Criterion 1: RUNNING first
# ============================================================================


class TestRunningFirst:

    @pytest.mark.parametrize("cases", [
        [([_inst("a-off", "vllm", "OFF"), _inst("b-running", "vllm", "RUNNING")],
          "b-running")],
        # Criterion 1 dominates criterion 2: a RUNNING tensorrt row wins over an
        # OFF vllm row even though vllm has the better runtime priority.
        [([_inst("a-vllm-off", "vllm", "OFF"), _inst("z-trt-running", "tensorrt", "RUNNING")],
          "z-trt-running")],
        # Criterion 1 dominates criterion 3 too: the alphabetically first row is
        # not selected when a later one is RUNNING.
        [([_inst("aaa", "vllm", "LOADING"), _inst("zzz", "vllm", "RUNNING")], "zzz")],
        [([_inst("a-other", "vllm", non_running), _inst("b-running", "vllm", "RUNNING")],
          "b-running")
         for non_running in sorted(VALID_STATUSES - {"RUNNING"})],
    ], ids=["running_beats_non_running", "running_outranks_runtime_priority",
            "running_outranks_profile_id_ordering", "running_beats_every_other_canonical_state"])
    def test_running_beats_non_running(self, cases):
        for rows, expected in cases:
            assert select_instance(rows).runtime_profile_id == expected


# ============================================================================
# Criterion 2: runtime priority
# ============================================================================


class TestRuntimePriority:

    @pytest.mark.parametrize("cases", [
        [([_inst("c", "sglang", "RUNNING"), _inst("b", "tensorrt", "RUNNING"),
           _inst("a", "vllm", "RUNNING")], "runtime", "vllm")],
        # Equal priority falls through to the profile-id tie-break.
        [([_inst("z-trt", "trt", "RUNNING"), _inst("a-tensorrt", "tensorrt", "RUNNING")],
          "runtime_profile_id", "a-tensorrt")],
        # An unknown runtime sorts last, but is still selectable when it is the
        # only candidate.
        [([_inst("a-mystery", "some-new-runtime", "RUNNING"), _inst("z-vllm", "vllm", "RUNNING")],
          "runtime_profile_id", "z-vllm"),
         ([_inst("a-mystery", "some-new-runtime", "RUNNING")], "runtime_profile_id", "a-mystery")],
        [([_inst("a-trt", "tensorrt", "OFF"), _inst("z-vllm", "vllm", "OFF")],
          "runtime", "vllm")],
    ], ids=["vllm_before_tensorrt_before_sglang", "trt_and_tensorrt_share_a_rank",
            "unknown_runtime_sorts_last_but_is_selectable",
            "priority_applies_among_non_running_rows_too"])
    def test_trt_and_tensorrt_share_a_rank(self, cases):
        for rows, attr, expected in cases:
            assert getattr(select_instance(rows), attr) == expected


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
    return TestClient(m2_app, base_url="http://127.0.0.1")


def _store_for(instances) -> MagicMock:
    store = MagicMock()
    store.list_instances_for_model.return_value = instances
    store.get_running_heavy_instance.return_value = next(
        (i for i in instances if i.runtime_status == RUNNING_STATUS), None
    )
    return store


class TestSelectionReachesTheBundle:

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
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

        with patch("os_organism.M2.service._get_fresh_store", return_value=store):
            resp = sel_client.post("/execute", json={
                "message": "hello",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })

        assert resp.status_code == 200
        bundle = mock_forward.call_args.kwargs["bundle"]
        assert bundle["profile"]["runtime"] == "tensorrt"

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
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

        with patch("os_organism.M2.service._get_fresh_store", return_value=store), \
             caplog.at_level("WARNING", logger="os_organism.M2.service"):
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
