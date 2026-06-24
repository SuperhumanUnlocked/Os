# ---
# Header_Standard: "V1.4"
# Title: "S5 Semantic Loop Control Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.LoopControl"
# FilePath: "Gepetto/EC/workerbee/tests/test_loop_control.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for semantic loop control (AP-4): policy parsing/validation
#   (strict load, completeness vs canonical_terminal_scope), the three budgets,
#   success-resilience of same_failure_class (BL-060 core), partial reset of
#   same_call_signature, task-terminal immediate stop, and the real-yaml guard.
# DocID: "wb-test-loopcontrol-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.LoopControl"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pyyaml@6.0"
# ---

"""Tests for the semantic loop controller (AP-4)."""

from pathlib import Path

import pytest
import yaml

from Gepetto.EC.workerbee.loop_control import (
    BudgetKind,
    LoopControlState,
)
from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    TerminalScope,
    canonical_terminal_scope,
)
from Gepetto.EC.workerbee.result_envelope import Termination


# ============================================================================
# Helpers
# ============================================================================


def _full_policy() -> dict:
    """A complete, valid failure_class_actions covering every non-task class —
    boundary on same_failure_class N=2, transient on transient N=3, everything
    else on same_call_signature N=3, unknown N=1."""
    policy: dict = {
        FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value:
            {"retry": {"allowed": False, "kind": "none"},
             "budget": {"kind": "same_failure_class", "n": 2}},
        FailureClass.UNKNOWN.value:
            {"retry": {"allowed": False, "kind": "none"},
             "budget": {"kind": "same_failure_class", "n": 1}},
    }
    transient = {
        FailureClass.S1_UNAVAILABLE.value, FailureClass.HUB_UNAVAILABLE.value,
        FailureClass.LIMITS_UNAVAILABLE.value, FailureClass.HASH_UNAVAILABLE.value,
        FailureClass.TOOL_TIMEOUT.value,
    }
    for fc in FailureClass:
        if canonical_terminal_scope(fc.value) == TerminalScope.TASK.value:
            continue
        if fc.value in policy:
            continue
        if fc.value in transient:
            policy[fc.value] = {"retry": {"allowed": True, "kind": "backoff", "backoff_ms": 500},
                                "budget": {"kind": "transient", "n": 3}}
        else:
            policy[fc.value] = {"retry": {"allowed": True, "kind": "immediate", "max_attempts": 3},
                                "budget": {"kind": "same_call_signature", "n": 3}}
    return policy


def _fail(state, failure_class, *, signature="t({})", scope=None):
    scope = scope or canonical_terminal_scope(failure_class)
    return state.record_tool_result(
        failure_class=failure_class, terminal_scope=scope,
        call_signature=signature, is_success=False,
    )


def _ok(state, signature="t({})"):
    return state.record_tool_result(
        failure_class=None, terminal_scope=None,
        call_signature=signature, is_success=True,
    )


# ============================================================================
# Policy validation
# ============================================================================


def test_empty_policy_disables_control():
    state = LoopControlState.from_policy({})
    # Even repeated boundary failures never abort when ungoverned.
    for _ in range(10):
        d = _fail(state, FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value, signature="x")
        assert not d.should_abort


def test_full_policy_enables():
    state = LoopControlState.from_policy(_full_policy())
    assert state._enabled is True


def test_invalid_budget_kind_raises():
    p = _full_policy()
    p[FailureClass.INVALID_PATH.value]["budget"]["kind"] = "banana"
    with pytest.raises(ValueError, match="budget.kind"):
        LoopControlState.from_policy(p)


def test_nonpositive_n_raises():
    p = _full_policy()
    p[FailureClass.INVALID_PATH.value]["budget"]["n"] = 0
    with pytest.raises(ValueError, match="budget.n"):
        LoopControlState.from_policy(p)


def test_invalid_retry_kind_raises():
    p = _full_policy()
    p[FailureClass.S1_UNAVAILABLE.value]["retry"]["kind"] = "teleport"
    with pytest.raises(ValueError, match="retry.kind"):
        LoopControlState.from_policy(p)


def test_incomplete_policy_raises():
    p = _full_policy()
    del p[FailureClass.FILE_NOT_FOUND.value]
    with pytest.raises(ValueError, match="incomplete"):
        LoopControlState.from_policy(p)


# ============================================================================
# Budgets
# ============================================================================


def test_boundary_same_failure_class_aborts_at_n():
    """BL-060 core: two boundary denials with *different* signatures still hit
    the same_failure_class cap — varied paths cannot escape."""
    state = LoopControlState.from_policy(_full_policy())
    d1 = _fail(state, FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value, signature="read(/a)")
    assert not d1.should_abort
    d2 = _fail(state, FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value, signature="read(/b)")
    assert d2.should_abort
    assert d2.termination == Termination.TERMINAL_DENIAL_LOOP.value
    assert d2.failure_class == FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value


def test_same_failure_class_not_reset_by_success():
    """An interleaved success must NOT rescue the boundary budget."""
    state = LoopControlState.from_policy(_full_policy())
    _fail(state, FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value, signature="read(/a)")
    _ok(state, signature="read(/c)")
    d = _fail(state, FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value, signature="read(/b)")
    assert d.should_abort


def test_same_call_signature_aborts_at_n():
    state = LoopControlState.from_policy(_full_policy())
    sig = "read(/missing)"
    assert not _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig).should_abort
    assert not _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig).should_abort
    d = _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig)
    assert d.should_abort
    assert d.termination == Termination.TERMINAL_DENIAL_LOOP.value


def test_same_call_signature_partial_reset_on_success():
    """A successful call on the signature clears its counter (partial reset)."""
    state = LoopControlState.from_policy(_full_policy())
    sig = "read(/missing)"
    _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig)
    _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig)
    _ok(state, signature=sig)  # clears the counter
    # Needs three fresh failures again to abort.
    assert not _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig).should_abort
    assert not _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig).should_abort
    assert _fail(state, FailureClass.FILE_NOT_FOUND.value, signature=sig).should_abort


def test_transient_aborts_at_n():
    state = LoopControlState.from_policy(_full_policy())
    for _ in range(2):
        assert not _fail(state, FailureClass.S1_UNAVAILABLE.value, signature="any").should_abort
    d = _fail(state, FailureClass.S1_UNAVAILABLE.value, signature="any")
    assert d.should_abort
    assert d.termination == Termination.TERMINAL_DENIAL_LOOP.value


def test_task_terminal_stops_immediately():
    state = LoopControlState.from_policy(_full_policy())
    d = state.record_tool_result(
        failure_class=FailureClass.CLIENT_ROOT_UNVERIFIABLE.value,
        terminal_scope=TerminalScope.TASK.value,
        call_signature="read(/x)", is_success=False,
    )
    assert d.should_abort
    assert d.termination == Termination.TASK_TERMINAL_DENIAL.value


@pytest.mark.parametrize("fc", [
    FailureClass.OPERATOR_REJECTED.value,
    FailureClass.OWNERSHIP_VIOLATION.value,
])
def test_reject_family_stops_immediately(fc):
    """Reject-family and ownership_violation are task-terminal: loop control
    short-circuits to TASK_TERMINAL_DENIAL with no budget counting, even though
    these classes are deliberately absent from failure_class_actions (AP-5)."""
    state = LoopControlState.from_policy(_full_policy())
    d = state.record_tool_result(
        failure_class=fc,
        terminal_scope=TerminalScope.TASK.value,
        call_signature="write(/x)", is_success=False,
    )
    assert d.should_abort
    assert d.termination == Termination.TASK_TERMINAL_DENIAL.value
    assert d.failure_class == fc


def test_approval_timeout_is_task_terminal_not_unknown_loop():
    """BL-075 repair: an approval timeout stops the task via APPROVAL_TIMEOUT
    (task-terminal, TASK_TERMINAL_DENIAL, no budget counting) -- NOT the `unknown`
    sentinel that previously mis-fired the n=1 same_failure_class budget as a loop
    abort. _fail derives terminal_scope from the real projection, so this also
    pins canonical_terminal_scope(approval_timeout) == task. The class is
    deliberately absent from failure_class_actions (task classes are exempt from
    the completeness guard)."""
    state = LoopControlState.from_policy(_full_policy())
    d = _fail(state, FailureClass.APPROVAL_TIMEOUT.value, signature="read(/x)")
    assert d.should_abort
    assert d.termination == Termination.TASK_TERMINAL_DENIAL.value
    assert d.failure_class == FailureClass.APPROVAL_TIMEOUT.value


def test_untyped_error_is_ignored():
    """An error without a failure_class (raw timeout / bad JSON args) is left to
    the legacy tracker — loop control does not abort on it."""
    state = LoopControlState.from_policy(_full_policy())
    d = state.record_tool_result(
        failure_class=None, terminal_scope=None,
        call_signature="t({})", is_success=False,
    )
    assert not d.should_abort


# ============================================================================
# Real-policy guard — the shipped worker_policy.yaml must pass from_policy
# ============================================================================


def test_real_worker_policy_is_complete_and_valid():
    yaml_path = (
        Path(__file__).resolve().parents[3]
        / "MK" / "policies" / "worker_policy.yaml"
    )
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    fca = data["worker_policy"]["loop_policy"]["failure_class_actions"]
    state = LoopControlState.from_policy(fca)  # raises if incomplete/malformed
    assert state._enabled is True
    # AP-5 write-domain budgets ship in the real policy.
    assert state._actions["write_failed"].budget_kind == "same_call_signature"
    assert state._actions["write_failed"].budget_n == 2
    assert state._actions["write_integrity_error"].budget_n == 3


# ============================================================================
# invalid_tool_args (HTTP 422) -- recoverable, capped, never the n=1 sentinel
# ============================================================================


def test_invalid_tool_args_recoverable_then_capped():
    """BL-064: a single 422 (invalid_tool_args) must NOT terminate the task --
    the model can retry with corrected args. Identical wrong-arg repeats are
    capped at the same_call_signature budget (n=3), never the unknown n=1
    sentinel."""
    state = LoopControlState.from_policy(_full_policy())
    fc = FailureClass.INVALID_TOOL_ARGS.value
    sig = "read_range(/f, start_line, end_line)"
    assert not _fail(state, fc, signature=sig).should_abort   # 1st survives
    assert not _fail(state, fc, signature=sig).should_abort   # 2nd survives
    d = _fail(state, fc, signature=sig)                        # 3rd caps
    assert d.should_abort
    assert d.termination == Termination.TERMINAL_DENIAL_LOOP.value


def test_invalid_tool_args_corrected_signature_not_capped():
    """A corrected call (different signature) does not inherit the wrong call's
    strikes -- self-correction is not penalized."""
    state = LoopControlState.from_policy(_full_policy())
    fc = FailureClass.INVALID_TOOL_ARGS.value
    _fail(state, fc, signature="read_range(/f, wrong)")
    _fail(state, fc, signature="read_range(/f, wrong)")
    assert not _fail(state, fc, signature="read_range(/f, fixed)").should_abort
