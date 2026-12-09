"""The S5 worker hop must not block the M2 event loop."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from os_organism.M2 import service
from os_organism.M2.dtos.ui.execute import ExecuteWorkerResultDTO
from os_organism.M2.service import ExecuteRequest, execute

pytestmark = [
    pytest.mark.os_organism_proof("m2.execute_dto.wiring"),
    pytest.mark.os_organism_proof("m2.result_store_durability.oracle"),
]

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
