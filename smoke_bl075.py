"""
BL-075 live smoke harness — governed loop control end-state (AP-6).

Proves the BL-075 behavior that the pytest suite is blind to (the worker loop
runs over real HTTP). Real S1 (real boundary denials, real decode), scripted
deterministic LLM, preflight stubbed. Five live checks in two classes:

  Semantic-Stop
    1. boundary  — same_failure_class budget stops the BL-060 burn an
                   interleaved success cannot reset; the legacy (loop_control
                   OFF) path is blind to it and burns to max_turns.
    3. transient — repeated s1_unavailable runs to the transient budget, then
                   stops. (Budget exhaustion — server-side backoff execution is
                   deferred per AP-4; this proves the cap, not retry/backoff.)

  Regression (what the TurnDegenerationTracker owns — NOT loop_control)
    4a. identical_success — same successful read N times -> identical_signature.
    4b. empty_turns       — N turns with no tool call and no answer -> empty_turns.

  Task-terminal short-circuit (terminal_scope=task, turn-1 stop) is DEFERRED from
  the live harness — see the [2] comment block in main(). It is unit-covered, and
  its live wire is already exercised by scenario 1 (same S1 mapper). Re-activate
  with the recipe in that block when a real production case appears.

Run (S1 must be live on :8100, client internal_2 must have a readable root):
    cd D:\\Lab
    $env:PYTHONPATH = "D:\\Lab"
    .\\Gepetto\\venv\\Scripts\\python.exe smoke_bl075.py
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from Gepetto.EC.workerbee import worker_loop as wl
from Gepetto.EC.workerbee.preflight import PreflightResult
from Gepetto.EC.workerbee.result_envelope import (
    BootstrapSlots,
    GovernanceBundle,
    Limits,
    LoopPolicy,
    Permissions,
    ProfileInfo,
    Termination,
    TurnDegeneration,
    WorkerTaskRequest,
)

S1_URL = "http://127.0.0.1:8100"
DEAD_S1_URL = "http://127.0.0.1:59999"          # closed port -> ConnectError -> s1_unavailable
WP_PATH = Path("Gepetto/MK/policies/worker_policy.yaml")
SELF = "smoke_bl075.py"                          # a guaranteed in-root, readable file

READ_TOOLS = ["access_read_preview", "access_list", "access_read_range"]


# ----------------------------------------------------------------------------
# Bundle + harness plumbing
# ----------------------------------------------------------------------------


def _load_failure_class_actions() -> dict:
    data = yaml.safe_load(WP_PATH.read_text(encoding="utf-8"))
    return data["worker_policy"]["loop_policy"]["failure_class_actions"]


def _bundle(failure_class_actions: dict, *, max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="smoke-model", runtime="stub",
            model_id="smoke-model", capabilities=["chat", "worker"],
            context_limit=32768, max_tokens=1024, temperature=0.0,
        ),
        permissions=Permissions(allowed_tools=READ_TOOLS, denied_tools=[]),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
        loop_policy=LoopPolicy(
            reason_map={},
            failure_class_actions=failure_class_actions,
            turn_degeneration=TurnDegeneration(),     # defaults: 3 identical / 2 empty
        ),
    )


def _tool_turn(n: int, name: str, args: dict) -> dict:
    return {"choices": [{
        "finish_reason": "tool_calls",
        "message": {"role": "assistant", "content": "",
                    "tool_calls": [{"id": f"tc_{n}",
                                    "function": {"name": name, "arguments": json.dumps(args)}}]},
    }]}


def _empty_turn() -> dict:
    # No tool_calls, finish_reason neither 'stop' nor 'length' -> worker Case-4 (empty turn).
    return {"choices": [{"finish_reason": "content_filter",
                         "message": {"role": "assistant", "content": ""}}]}


def _scripted(step):
    """Wrap a step(n)->response generator into a wl.call_llm replacement."""
    state = {"n": 0}

    def fake_call_llm(*, messages, tools, vllm_base_url, model_id, temperature, max_tokens):
        n = state["n"]
        state["n"] += 1
        return step(n)

    return fake_call_llm


def _run(label, *, failure_class_actions, step, s1_base_url=S1_URL,
         client_id=None, max_turns=15):
    # client_id overrides wl.ACCESS_CLIENT_ID for the call window (the re-activation
    # hook for the deferred task-terminal check — see [2] in main()).
    wl.call_llm = _scripted(step)
    wl.run_preflight = lambda **kw: PreflightResult(passed=True, checks=[], workspace_root=None)

    saved_client = wl.ACCESS_CLIENT_ID
    if client_id is not None:
        wl.ACCESS_CLIENT_ID = client_id
    try:
        request = WorkerTaskRequest(
            task="Read the referenced files.", model_id="smoke-model",
            governance_bundle=_bundle(failure_class_actions, max_turns=max_turns),
            bootstrap=BootstrapSlots(),
        )
        result = wl.run_worker_task(
            request=request, s1_base_url=s1_base_url,
            vllm_base_url="http://stub", execution_profiles=None,
        )
    finally:
        wl.ACCESS_CLIENT_ID = saved_client

    print(f"  [{label:16}] termination={result.termination!r}  "
          f"turns={result.total_turns}  tool_calls={result.total_tool_calls}")
    print(f"  {'':18} error={result.error!r}")
    return result


# ----------------------------------------------------------------------------
# Scripted models (one per scenario)
# ----------------------------------------------------------------------------


def _step_boundary(n: int) -> dict:
    """Even turn: out-of-root read (workspace_boundary_violation, varied path).
    Odd turn: a successful in-root read with a VARIED signature (varied 'lines')
    so the legacy tracker cannot catch it via identical_signature — only the
    semantic same_failure_class budget can stop this loop."""
    if n % 2 == 0:
        return _tool_turn(n, "access_read_preview", {"path": f"../../../escape_{n}.txt"})
    return _tool_turn(n, "access_read_preview", {"path": SELF, "lines": 2 + n})


def _step_single_read(n: int) -> dict:
    """One in-root read per turn (same call). Used by transient (dead port makes
    every call s1_unavailable) and by the deferred task-terminal recipe."""
    return _tool_turn(n, "access_read_preview", {"path": SELF})


def _step_identical_success(n: int) -> dict:
    """The same successful read every turn -> identical_signature degeneration."""
    return _tool_turn(n, "access_read_preview", {"path": SELF})


def _step_empty(n: int) -> dict:
    return _empty_turn()


# ----------------------------------------------------------------------------
# Scenarios
# ----------------------------------------------------------------------------


def main():
    fca = _load_failure_class_actions()
    verdicts: list[tuple[str, bool, str]] = []

    print("=== BL-075 governed loop-control live smoke ===")
    print(f"S1: {S1_URL}   (must be live; internal_2 must have a readable workspace_root)\n")

    # --- Class A: Semantic-Stop -------------------------------------------------
    print("[1] boundary — same_failure_class vs legacy blindness")
    empty = _run("1a legacy-off", failure_class_actions={}, step=_step_boundary)
    full = _run("1b loop-control", failure_class_actions=fca, step=_step_boundary)
    v1a = empty.termination == Termination.MAX_TURNS.value
    v1b = full.termination == Termination.TERMINAL_DENIAL_LOOP.value and full.total_turns <= 4
    verdicts.append(("1a legacy burns to max_turns (boundary loop invisible to tracker)",
                     v1a, f"got {empty.termination}"))
    verdicts.append(("1b loop_control stops at boundary budget (no reset by success)",
                     v1b, f"got {full.termination} @ {full.total_turns} turns"))

    # --- [2] task-terminal short-circuit — DEFERRED from the live harness -------
    # terminal_scope=task stops the task at turn 1, BEFORE any budget counting.
    # Deferred per sigma-Pivot: the trigger (client_root_unverifiable) needs a
    # rare prod precondition — an occupied client whose set, validated
    # workspace_root goes missing on disk afterwards — which is expensive to
    # stage and yields low marginal value here because:
    #   - the path is unit-covered end-to-end: test_loop_control
    #     .test_reject_family_stops_immediately (whole reject family incl.
    #     ownership_violation) + test_tool_decode (workspace_root_invalid ->
    #     client_root_unverifiable, rejected, task) + test_result_envelope
    #     (terminal_scope=TASK), and
    #   - its live wire is already exercised by scenario [1]: workspace_root_invalid
    #     comes from the SAME S1 mapper (access_service._resolution_error_reason),
    #     the sibling branch to the boundary token that [1] decodes live. Only the
    #     local terminal_scope=task conditional stays live-unproven, and that is a
    #     trivial unit-tested branch with no wire dependency.
    # NOTE: an unknown client_id does NOT reach this path — check_access step 0a
    #     rejects it as unknown_client (-> decode 'unknown') before root
    #     resolution; null root -> no_workspace_assigned. Neither is task-terminal.
    # Re-activate live when a real prod case appears:
    #   1. Occupy a client slot (display_name set).
    #   2. PUT /ops/clients/{slot}/workspace_root -> a temp dir (passes validation).
    #   3. Delete that temp dir on disk.
    #   4. _run("2 task-terminal", failure_class_actions=fca, step=_step_single_read,
    #          client_id="<that slot>")
    #      Expect: read -> 0b root_missing -> "workspace_root_invalid" ->
    #      client_root_unverifiable -> task_terminal_denial @ turn 1.

    print("\n[3] transient — s1_unavailable runs to the transient budget, then stops")
    tr = _run("3 transient", failure_class_actions=fca, step=_step_single_read,
              s1_base_url=DEAD_S1_URL, max_turns=15)
    v3 = tr.termination == Termination.TERMINAL_DENIAL_LOOP.value and tr.total_turns <= 4
    verdicts.append(("3 transient budget exhaustion stops the loop (backoff exec deferred)",
                     v3, f"got {tr.termination} @ {tr.total_turns} turns"))

    # --- Class B: Regression (turn_degeneration owns these) ---------------------
    print("\n[4a] regression — identical successful call -> identical_signature")
    ids = _run("4a identical", failure_class_actions=fca, step=_step_identical_success)
    v4a = ids.termination == Termination.STAGNATION.value and "identical" in (ids.error or "")
    verdicts.append(("4a identical successful read -> STAGNATION (identical_signature)",
                     v4a, f"got {ids.termination}: {ids.error}"))

    print("\n[4b] regression — empty turns -> empty_turns")
    emt = _run("4b empty", failure_class_actions=fca, step=_step_empty)
    v4b = emt.termination == Termination.STAGNATION.value and "empty" in (emt.error or "")
    verdicts.append(("4b empty turns -> STAGNATION (empty_turns)",
                     v4b, f"got {emt.termination}: {emt.error}"))

    # --- Verdict matrix ---------------------------------------------------------
    print("\n--- verdict matrix ---")
    all_ok = True
    for name, ok, detail in verdicts:
        all_ok = all_ok and ok
        mark = "PASS" if ok else "FAIL"
        print(f"  [{mark}] {name}" + ("" if ok else f"   ({detail})"))

    print("\nOK — loop control + degeneration behave as governed."
          if all_ok else
          "\nCHECK — see FAILs above (is S1 up? internal_2 root readable?).")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
