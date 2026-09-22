# ---
# Header_Standard: "V1.4"
# Title: "Router Inventory Seam Helpers"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests"
# FilePath: "Gepetto/EC/router/tests/_inventory_seam.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The injected device-inventory reader every suite that drives the START
#   path must supply, plus the row fields that make a fixture row generatable.
#   Since BL-152 AP-3B-2b a start reads the device inventory, so a manager
#   built without this seam would open a socket from a unit test.
# DocID: "router-tests-inventory-seam-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""What a start-path suite has to inject, in one place.

Deliberately NOT a `conftest.py`: the planner classifies any path ending in
`/conftest.py` as global test infrastructure by name, so a conftest here would
plan a GLOBAL sweep for every future edit to these helpers. These are values a
test constructs and imports by name, which is the same arrangement without the
cost — the pattern `device_agents/tests/_release_fixture.py` and
`profiles/tests/_fixtures.py` already set.

Nothing here performs I/O. The readers are coroutines that answer from memory;
they never reach `httpx2`, an agent or a device.
"""

from __future__ import annotations

#: The columns the vLLM emitter needs beyond what the START path itself reads.
#:
#: A fixture row that omits them is refused by `check_generatable`, and since
#: the start is gated on deploy state a row that cannot be generated never
#: reaches the behaviour most of these suites are about. Stated once here so
#: the four suites cannot drift into disagreeing about what a startable row is.
GENERATABLE_FIELDS = {
    "port": 8001,
    "container_image": "nvcr.io/nvidia/vllm:26.07-py3",
    "context_max_technical": 32768,
    "dtype": "bfloat16",
    "kv_cache_budget_default": 0.85,
    "kv_cache_budget_ui_max": 0.95,
    "kv_cache_budget_max_technical": 0.95,
    "kv_cache_dtype": "fp8",
    "kv_cache_dtype_allowed": '["auto", "fp8"]',
    # `none` is evidenced absence, not UNRECORDED: the emitter needs the field
    # decided, and "this profile uses no parser" is a decision.
    "tool_parser": "none",
    "reasoning_parser": "none",
    "worker_status": "supported",
}


def generatable(**overrides) -> dict:
    """`GENERATABLE_FIELDS` with per-row overrides applied.

    Pass `container_name` and the two lifecycle-script columns are derived
    from it, because since F152-14 a row whose `start_script` does not name
    what the emitter writes is refused exactly like a NULL required field —
    and every suite here wants a row that CAN be started. An explicit
    `start_script` / `stop_script` override still wins, which is how a case
    asserts the refusal itself.
    """
    fields = dict(GENERATABLE_FIELDS)
    fields.update(overrides)
    container = fields.get("container_name")
    if container:
        fields.setdefault("start_script", f"{container}_start.sh")
        fields.setdefault("stop_script", "vllm_stop.sh")
    return fields


def deployed_reader(store, *, revision=None, complete=True, extra=()):
    """An inventory reader answering that the seeded rows are on the device.

    Default: every row in `store` is installed at exactly the revision its own
    row describes — DEPLOYED — which is the state a suite testing something
    OTHER than the deploy gate needs in order to get past it.

    `revision` forces a different one (STALE for every row); `complete=False`
    makes the agent's listing incomplete; `extra` adds `(id, revision)` pairs
    for profiles the store does not hold.
    """
    from Gepetto.EC.registry.launch_schema import profile_revision
    from Gepetto.EC.router.core._inventory import (
        InventoryRead,
        InventoryStatus,
        ProfileInventory,
    )

    entries = [
        {
            "profile_id": inst.runtime_profile_id,
            "profile_revision": (
                revision if revision is not None else profile_revision(inst)
            ),
        }
        for inst in store.list_instances()
    ]
    entries += [
        {"profile_id": pid, "profile_revision": rev} for pid, rev in extra
    ]

    async def reader(agent_url, timeout=None):
        return InventoryRead(
            status=InventoryStatus.REPORTED,
            inventory=ProfileInventory(
                profile_bundle_id="b" * 64,
                inventory_complete=complete,
                profiles=entries,
            ),
        )

    return reader


def failing_reader(status):
    """A reader that reports one of the non-REPORTED statuses."""
    from Gepetto.EC.router.core._inventory import InventoryRead

    async def reader(agent_url, timeout=None):
        return InventoryRead(status=status)

    return reader


def unreachable_reader():
    """The seam for a suite that never reaches the gate but must still not be
    able to reach the network if it ever did."""
    from Gepetto.EC.router.core._inventory import InventoryStatus

    return failing_reader(InventoryStatus.AGENT_UNREACHABLE)
