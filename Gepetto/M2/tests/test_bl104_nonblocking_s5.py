# ---
# Header_Standard: "V1.4"
# Title: "BL-104 S5 worker hop must not block the M2 event loop"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl104NonBlockingS5"
# FilePath: "Gepetto/M2/tests/test_bl104_nonblocking_s5.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Pins the BL-104 invariant: execute() forwards to S5 via a blocking sync
#   httpx2 call wrapped in asyncio.to_thread, so a worker run never freezes the
#   M2 event loop. With S5 mocked to a 0.5s blocking sleep, a concurrent 0.05s
#   coroutine must complete FIRST. Reverting the to_thread wrap (direct blocking
#   call in the async handler) freezes the loop and fails this test.
# DocID: "bl104-test-nonblocking-s5-001"
# Visibility: "Visible"
# ---

"""The S5 worker hop must not block the M2 event loop."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import patch

from Gepetto.M2 import service
from Gepetto.M2.dtos.ui.execute import ExecuteWorkerResultDTO
from Gepetto.M2.service import ExecuteRequest, execute

# Canonical UUIDv4 — /execute now hard-rejects a missing/non-canonical id.
CANON = "11111111-1111-4111-8111-111111111111"


class _FakeStore:
    """Context-manager store returning one running worker-capable instance."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def list_instances_for_model(self, model_id):
        return [
            SimpleNamespace(
                model_id=model_id,
                runtime="vllm",
                runtime_status="RUNNING",
                runtime_profile_id="p1",
            )
        ]


def _blocking_forward(**kwargs):
    # Simulate a long, synchronous S5 worker run (blocks the calling thread).
    time.sleep(0.5)
    return {"termination": "final_answer", "final_answer": "done"}


async def _s5_online(_url):
    return True


async def test_s5_hop_does_not_block_event_loop():
    """A 0.05s coroutine finishes before a 0.5s worker hop => loop stayed free."""
    service.app.state.s5_base_url = "http://fake-s5:8300"
    service.app.state.worker_policy = {}
    service.app.state.worker_instructions = None

    req = ExecuteRequest(message="hi", runtime="vllm", model_id="m1", correlation_id=CANON)
    decision = SimpleNamespace(target="s5", bundle={"profile": {}}, reason="")

    order = []

    async def marker():
        # Far shorter than the worker hop; lands first IFF the loop is not frozen.
        await asyncio.sleep(0.05)
        order.append("marker")

    async def run_execute():
        result = await execute(req)
        order.append("execute")
        return result

    with patch.object(service, "_get_fresh_store", return_value=_FakeStore()), \
         patch.object(service, "check_s5_available", _s5_online), \
         patch.object(service, "decide_route", return_value=decision), \
         patch.object(service, "_resolve_llm_endpoint", return_value=None), \
         patch.object(service, "forward_to_s5", _blocking_forward):
        exec_result, _ = await asyncio.gather(run_execute(), marker())

    # Non-blocking proof: the marker overtook the in-flight worker hop.
    assert order == ["marker", "execute"]
    # Contract unchanged: still a worker DTO with the mocked answer.
    assert isinstance(exec_result, ExecuteWorkerResultDTO)
    assert exec_result.final_answer == "done"
