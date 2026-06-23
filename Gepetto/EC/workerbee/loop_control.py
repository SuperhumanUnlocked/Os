# ---
# Header_Standard: "V1.4"
# Title: "S5 Semantic Loop Control"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.LoopControl"
# FilePath: "Gepetto/EC/workerbee/loop_control.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Server-authoritative semantic loop control (BL-075 AP-4). Per-task in-memory
#   budgets keyed on the typed failure_class, evaluated before the legacy
#   degeneration check. Closes the BL-060 burn: same_failure_class budget is not
#   reset by an interleaved success, so varied paths that hit the same boundary
#   class cannot escape the cap. Policy comes governed from worker_policy.yaml
#   (failure_class_actions); reset semantics are structural per BudgetKind, never
#   a governance knob.
# DocID: "wb-loopcontrol-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
# DependsOn: []
# ---

"""
Semantic Loop Control (BL-075 AP-4)

The worker drives three budgets, one in-memory LoopControlState per task:

  - same_failure_class : counts failures of the same canonical failure_class,
    NOT reset by an interleaved success. This is the BL-060 fix — a model that
    varies the path but keeps hitting workspace_boundary_violation is capped.
  - same_call_signature: counts failures of the same tool+args signature;
    a success on that signature clears its counter (partial reset).
  - transient          : counts transient failures (s1_unavailable, timeout)
    per class; not healed by an arbitrary unrelated success.

Which budget a class uses, and N, are governed (worker_policy.yaml). The reset
semantics above are STRUCTURAL per BudgetKind (code-invariant) — governance
never decides what a budget means, only N and the retry mechanic.

terminal_scope ordering (caller contract): task-terminal results stop the task
immediately (turn 1, no budget counting); call/none results go through the
budgets; only then does the turn-degeneration tracker run.

retry: the governed retry directive is parsed and validated here (a malformed
retry.kind fails config load) and carried on FailureClassAction, but server-side
backoff *execution* is deferred to a follow-up — the budgets already cap loops.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from enum import Enum

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    RetryKind,
    TerminalScope,
    canonical_terminal_scope,
)
from Gepetto.EC.workerbee.result_envelope import (
    RetryPolicy,
    Termination,
)

logger = logging.getLogger(__name__)


# ============================================================================
# Budget taxonomy (structural — reset semantics live here, not in governance)
# ============================================================================


class BudgetKind(str, Enum):
    """Which counter a failure_class is charged against. The reset rule is a
    fixed property of the kind, never a YAML field:
      - same_failure_class : never reset by success (BL-060 core)
      - same_call_signature: success on the signature clears it (partial)
      - transient          : not healed by an arbitrary success
    """
    SAME_FAILURE_CLASS = "same_failure_class"
    SAME_CALL_SIGNATURE = "same_call_signature"
    TRANSIENT = "transient"


_VALID_BUDGET_KINDS: frozenset[str] = frozenset(k.value for k in BudgetKind)
_VALID_RETRY_KINDS: frozenset[str] = frozenset(k.value for k in RetryKind)


@dataclass(frozen=True)
class FailureClassAction:
    """Governed action for one failure_class: which budget + N, plus the retry
    directive. retry is validated and carried; its server-side execution is a
    deferred follow-up (budgets cap loops on their own)."""
    budget_kind: str
    budget_n: int
    retry: RetryPolicy


@dataclass(frozen=True)
class LoopControlDecision:
    """Outcome of recording one tool result. should_abort drives a terminal
    WorkerResult; termination is the Termination value to report."""
    should_abort: bool
    termination: str | None = None
    failure_class: str | None = None
    detail: str | None = None


_NO_ABORT = LoopControlDecision(should_abort=False)


# ============================================================================
# Policy parsing + validation (strict at load)
# ============================================================================


def _parse_and_validate(raw: dict) -> dict[str, FailureClassAction]:
    """Parse failure_class_actions into typed actions. Strict: a malformed
    entry raises (fail fast, not silent), and the table must cover every
    non-task FailureClass member (completeness against canonical_terminal_scope)
    so a forgotten class is a loud config error, not a silent runtime downgrade.
    """
    if not isinstance(raw, dict):
        raise ValueError("failure_class_actions must be a mapping")

    actions: dict[str, FailureClassAction] = {}
    for fc, spec in raw.items():
        if not isinstance(spec, dict):
            raise ValueError(f"failure_class_actions[{fc!r}] must be a mapping")
        budget = spec.get("budget", {})
        kind = budget.get("kind")
        n = budget.get("n")
        if kind not in _VALID_BUDGET_KINDS:
            raise ValueError(f"invalid budget.kind {kind!r} for {fc!r}")
        if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
            raise ValueError(f"budget.n must be a positive int for {fc!r}, got {n!r}")

        retry_spec = spec.get("retry", {})
        rkind = retry_spec.get("kind", RetryKind.NONE.value)
        if rkind not in _VALID_RETRY_KINDS:
            raise ValueError(f"invalid retry.kind {rkind!r} for {fc!r}")
        retry = RetryPolicy(
            allowed=bool(retry_spec.get("allowed", False)),
            kind=rkind,
            max_attempts=retry_spec.get("max_attempts"),
            backoff_ms=retry_spec.get("backoff_ms"),
        )
        actions[fc] = FailureClassAction(budget_kind=kind, budget_n=n, retry=retry)

    missing = sorted(
        fc.value for fc in FailureClass
        if canonical_terminal_scope(fc.value) != TerminalScope.TASK.value
        and fc.value not in actions
    )
    if missing:
        raise ValueError(
            f"failure_class_actions is incomplete; missing non-task classes: {missing}"
        )
    return actions


# ============================================================================
# Loop Control State
# ============================================================================


class LoopControlState:
    """Per-task semantic loop control. One instance per worker task; in-memory,
    mutable counters, no serialization (sigma-pivot — no persistence until a
    concrete consumer needs it)."""

    def __init__(self, actions: dict[str, FailureClassAction], enabled: bool):
        self._actions = actions
        self._enabled = enabled
        self._same_failure_class_counts: dict[str, int] = {}
        self._same_call_signature_counts: dict[str, int] = {}
        self._transient_counts: dict[str, int] = {}

    @classmethod
    def from_policy(cls, failure_class_actions: dict | None) -> "LoopControlState":
        """Build from the governed failure_class_actions. An empty/absent policy
        disables semantic control (turn-degeneration-tracker-only behavior — the
        pre-AP-4 status quo); a non-empty policy is validated for completeness
        and enables full enforcement."""
        if not failure_class_actions:
            return cls(actions={}, enabled=False)
        return cls(actions=_parse_and_validate(failure_class_actions), enabled=True)

    @staticmethod
    def call_signature(tool_name: str, arguments: dict | None) -> str:
        """Deterministic tool+args signature (the same_call_signature axis,
        without failure_class — the class axis lives in same_failure_class)."""
        args_str = json.dumps(arguments, sort_keys=True, ensure_ascii=False) if arguments else "{}"
        return f"{tool_name}({args_str})"

    def record_tool_result(
        self,
        *,
        failure_class: str | None,
        terminal_scope: str | None,
        call_signature: str,
        is_success: bool,
    ) -> LoopControlDecision:
        """Record one tool result and decide whether to abort. Ordering:
        success first (partial reset), then task-terminal (immediate stop),
        then the class's budget. Untyped errors (no failure_class — e.g. a raw
        timeout or invalid-JSON-args) are left to the legacy tracker."""
        if not self._enabled:
            return _NO_ABORT

        if is_success:
            # Partial reset: a working call clears its signature counter. The
            # same_failure_class and transient counters are deliberately NOT
            # reset by success (BL-060 core).
            self._same_call_signature_counts.pop(call_signature, None)
            return _NO_ABORT

        if not failure_class:
            return _NO_ABORT  # untyped error — legacy tracker owns it

        if terminal_scope == TerminalScope.TASK.value:
            return LoopControlDecision(
                should_abort=True,
                termination=Termination.TASK_TERMINAL_DENIAL.value,
                failure_class=failure_class,
                detail=f"task-terminal denial ({failure_class})",
            )

        # Completeness guarantees every non-task class is listed; the unknown
        # entry is the fail-closed home for any class that slips through.
        action = self._actions.get(failure_class) or self._actions[FailureClass.UNKNOWN.value]
        kind = action.budget_kind

        if kind == BudgetKind.SAME_FAILURE_CLASS.value:
            count = self._same_failure_class_counts.get(failure_class, 0) + 1
            self._same_failure_class_counts[failure_class] = count
        elif kind == BudgetKind.SAME_CALL_SIGNATURE.value:
            count = self._same_call_signature_counts.get(call_signature, 0) + 1
            self._same_call_signature_counts[call_signature] = count
        else:  # transient
            count = self._transient_counts.get(failure_class, 0) + 1
            self._transient_counts[failure_class] = count

        if count >= action.budget_n:
            return LoopControlDecision(
                should_abort=True,
                termination=Termination.TERMINAL_DENIAL_LOOP.value,
                failure_class=failure_class,
                detail=f"{kind} budget exhausted for {failure_class} ({count}/{action.budget_n})",
            )
        return _NO_ABORT
