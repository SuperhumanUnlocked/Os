"""M2 governance-bundle input contract."""


import pytest

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RUNNING_STATUS
from os_organism.M2.policy.governance_bundle import (
    assemble_governance_bundle,
    resolve_context_limit,
)

pytestmark = [
    pytest.mark.os_organism_proof("m2.governance_bundle.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

TS = "2026-08-12T12:00:00+00:00"

WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}

# The Worker client's projection for the task (BL-165 AP-4: from MK grants).
WORKER_TOOLS = ["access_list"]


def _instance(
    *,
    worker_context_limit=32768,
    context_ui_max=32768,
    runtime_status=RUNNING_STATUS,
    runtime_profile_id="vllm-qwen8b-fp4",
) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        runtime_status=runtime_status,
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=worker_context_limit,
        context_ui_max=context_ui_max,
    )


def _bundle(instance) -> dict:
    return assemble_governance_bundle(instance, WORKER_POLICY, WORKER_TOOLS)


# ============================================================================
# Canonical status coupling
# ============================================================================


# AP-8 retired this section. Both tests here were consequences of the duplicate
# declaration: one re-asserted registry membership, the other pinned policy's
# spelling to service's. The constant now has a single owner
# (EC.registry.store.RUNNING_STATUS), so the first moved to that owner's tests
# and the second would compare an imported object with itself.


# ============================================================================
# B — the ceiling resolves, it does not invent
# ============================================================================


class TestContextLimitCascade:

    @pytest.mark.parametrize("worker_context_limit,context_ui_max,expected", [
        # Both present: the minimum, whichever side is lower.
        (8192, 32768, 8192),
        (32768, 8192, 8192),
        # A real worker budget stands when the bounds column is empty.
        (8192, None, 8192),
        (None, 16384, 16384),
        (None, None, None),
        # A row that genuinely states 8192 is never widened to an invented 32768.
        (8192, None, 8192),
        # A zero ceiling is not a ceiling; it must not win a min().
        (0, 16384, 16384),
    ], ids=[
        "both_present_takes_the_minimum",
        "both_present_takes_the_minimum_bounds_lower",
        "only_worker_budget_stands_alone",
        "only_bounds_stands_alone",
        "neither_yields_none",
        "no_fabricated_32768_anywhere",
        "zero_is_treated_as_absent",
    ])
    def test_both_present_takes_the_minimum(
        self, worker_context_limit, context_ui_max, expected
    ):
        assert resolve_context_limit(
            _instance(
                worker_context_limit=worker_context_limit,
                context_ui_max=context_ui_max,
            )
        ) == expected


class TestBundleOmitsAbsentCeiling:

    def test_key_present_when_resolvable(self):
        bundle = _bundle(_instance(worker_context_limit=8192, context_ui_max=32768))
        assert bundle["profile"]["context_limit"] == 8192

    def test_key_absent_not_defaulted(self):
        """Absence travels. It is not softened into a number here, so S5's
        ProfileInfoModel can reject it at the fail-closed boundary."""
        bundle = _bundle(_instance(worker_context_limit=None, context_ui_max=None))
        assert "context_limit" not in bundle["profile"]


# ============================================================================
# A — the three additive fields are emitted
# ============================================================================


class TestAdditiveFields:

    def test_runtime_profile_id_names_the_source_row(self):
        bundle = _bundle(_instance(runtime_profile_id="vllm-nemotron-nano30b"))
        assert bundle["profile"]["runtime_profile_id"] == "vllm-nemotron-nano30b"

    @pytest.mark.parametrize("status,expected", [
        ("RUNNING", 32768),
        ("OFF", None),
        ("LOADING", None),
        ("ERROR", None),
    ])
    def test_runtime_context_ceiling_is_running_only(self, status, expected):
        value = _bundle(_instance(runtime_status=status))["profile"][
            "runtime_context_ceiling"
        ]
        assert value == expected

    @pytest.mark.parametrize("status,expected", [
        ("RUNNING", True),
        ("OFF", False),
        ("LOADING", False),
        ("ERROR", False),
        ("running", False),   # forbidden lowercase never reads as running
    ])
    def test_runtime_running_reflects_canonical_status(self, status, expected):
        bundle = _bundle(_instance(runtime_status=status))
        assert bundle["profile"]["runtime_running"] is expected
