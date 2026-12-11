"""M2 assembles the bundle at routing time; S5 does NOT call back to M2 for
governance data. Worker-governance fields (worker_status, default_max_tokens,
default_temperature, worker_context_limit) read directly from RuntimeInstance
columns; worker_policy provides limits + loop policy; the tools are the
Worker client's capability projection, handed in per task (BL-165 AP-4)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RUNNING_STATUS

from .worker_policy import evaluate_limits, evaluate_loop_policy

# The Worker's governance slot: the client S5 calls S1 as
# (`workerbee/approval_polling.py` ACCESS_CLIENT_ID) and whose grants its tools
# are projected from.
WORKER_CLIENT_ID = "internal_2"
# The catalog's Worker channel id (`EC.contracts.tool_catalog.WORKER`),
# restated because M2 policy imports no EC module; a test pins the two equal.
WORKER_CHANNEL = "worker"

# Canonical runtime status comes from EC.registry.store, which owns the value
# set and sits below both service and policy — policy cannot import upwards
# (service -> flow.execution_router -> policy.governance_bundle is a cycle).


def resolve_context_limit(s0_instance: RuntimeInstance) -> int | None:
    """Resolve the worker context ceiling from the two registry columns.

    The columns mean different things: worker_context_limit is an explicitly set
    worker budget, context_ui_max is a bounds value. Each therefore stands alone
    when it is the only one present, and neither substitutes for the other:

        both present -> min(worker_context_limit, context_ui_max)
        only worker  -> worker_context_limit
        only bounds  -> context_ui_max
        neither      -> None

    None means "this row states no ceiling"; the caller omits the key rather
    than substituting a constant. A fabricated ceiling is unfalsifiable by
    construction — preflight compares it against the profile's own
    --max-model-len and finds them equal, because both came from the same
    invented number — so the absence must travel instead of being papered over.
    """
    worker_budget = s0_instance.worker_context_limit
    container_ctx = s0_instance.context_ui_max
    if worker_budget and container_ctx:
        return min(worker_budget, container_ctx)
    return worker_budget or container_ctx or None


def assemble_governance_bundle(
    s0_instance: RuntimeInstance,
    worker_policy: dict[str, Any],
    worker_tools: Sequence[str],
) -> dict[str, Any] | None:
    """Returns a dict for the S5 /run body under the "governance_bundle" key.
    s0_instance carries worker-governance fields directly (YAML retired);
    M2 reads only. ``worker_tools`` is the Worker client's projection for this
    task -- the ids of ``resolve_capabilities(WORKER_CLIENT_ID, WORKER_CHANNEL)``
    -- and becomes ``permissions.allowed_tools`` verbatim."""
    limits = evaluate_limits(worker_policy)
    loop_policy = evaluate_loop_policy(worker_policy)

    # context_limit: resolved from the two columns, never invented. Absent when
    # the row states no ceiling — S5's ProfileInfoModel then rejects the bundle
    # (context_limit has no default), which is the intended fail-closed edge.
    effective_context = resolve_context_limit(s0_instance)

    # Semantic capabilities for consumers. Worker eligibility has ONE source,
    # the `worker_capable` column that routing already reads (F152-15); the
    # retired `capabilities.tools` flag could contradict it.
    semantic_caps = ["chat"]
    if s0_instance.worker_capable:
        semantic_caps.append("worker")

    profile: dict[str, Any] = {
        "model_display_name": s0_instance.model_display_name,
        "runtime": s0_instance.runtime,
        "model_id": s0_instance.model_id,
        "capabilities": semantic_caps,
        "max_tokens": s0_instance.default_max_tokens or 4096,
        "temperature": s0_instance.default_temperature if s0_instance.default_temperature is not None else 0,
        "status": s0_instance.worker_status or "supported",
        # --- BL-077 AP-3: additive, diagnostic. Nothing consumes these yet. ---
        # Identity of the row this bundle was built from. Without it a
        # diagnostics record cannot name its own source.
        "runtime_profile_id": s0_instance.runtime_profile_id,
        # The ceiling is context_ui_max, the Assessment-Center-written bound
        # (BL-050 AP-2 R4). The legacy max_seq_len is retained as a column for
        # backup round-trip but has no writer tied to launch evidence, so
        # reading it here would have reported a second, unmaintained ceiling
        # the moment the two diverge. It is launch-conformant only after the
        # lifecycle owner records RUNNING (resolve + exec + health + warmup
        # succeeded), hence the guard.
        "runtime_context_ceiling": (
            s0_instance.context_ui_max
            if s0_instance.runtime_status == RUNNING_STATUS
            else None
        ),
        # Whether the row is running. Since BL-077 AP-2 M2 deliberately returns
        # best-available when nothing is RUNNING, so the bundle must state which
        # of the two it is rather than leaving the consumer to assume.
        "runtime_running": s0_instance.runtime_status == RUNNING_STATUS,
    }
    # Omitted, not defaulted, when the row states no ceiling.
    if effective_context is not None:
        profile["context_limit"] = effective_context

    return {
        "profile": profile,
        "permissions": {
            "allowed_tools": list(worker_tools),
        },
        "limits": {
            "max_turns": limits.max_turns,
            "max_single_tool_result_chars": limits.max_single_tool_result_chars,
        },
        "loop_policy": loop_policy,
    }
