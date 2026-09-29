# ---
# Header_Standard: "V1.4"
# Title: "Wire Renderer Mapping Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Tests.WireRenderers"
# FilePath: "Gepetto/M2/flow/tests/test_wire_renderers.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for lossless read/poll RoutedResult to WireResult mapping.
# DocID: "bl069-wire-renderers-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.WireRenderers"
#   - "Gepetto.M2.Flow.RoutedResults"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.contracts.tool_failure_contract import issue_code_and_class
from Gepetto.M2.flow.routed_results import RoutedPollResult, RoutedReadResult
from Gepetto.M2.flow.wire_renderers import poll_to_wire, read_to_wire

READ_ISSUE_CASES = (
    ("denied", "path_validation_error", "path_validation_error"),
    ("denied", "file_not_found", "file_not_found"),
    ("denied", "not_a_directory", "not_a_directory"),
    ("denied", "is_directory", "is_directory"),
    ("error", "action_param_mismatch", None),
    ("error", "unsupported_action", "read_multi_deferred"),
    ("error", "s1_unavailable", None),
    ("error", "unexpected_pending_on_read", None),
    ("error", "access_decision_error", None),
    ("error", "limits_unavailable", None),
    ("error", "edit_validation_failed", "no unique match"),
    ("error", "edit_invalid", "binary file"),
    ("error", "operation_failed", None),
)

POLL_ISSUE_CASES = (
    ("error", "ownership_violation", None),
    ("error", "hub_unavailable", None),
    ("error", "s1_unavailable", None),
    ("error", "operation_failed", None),
    ("error", "domain", "executor rejected request"),
)


def _expected_message(failure_class: str | None, reason: str | None) -> str:
    return reason or str(failure_class).replace("_", " ")


@pytest.mark.parametrize(("outcome", "failure_class", "reason"), READ_ISSUE_CASES)
def test_read_issue_mapping_is_lossless(
    outcome: str,
    failure_class: str | None,
    reason: str | None,
) -> None:
    routed = RoutedReadResult(
        outcome=outcome,
        failure_class=failure_class,
        reason=reason,
        diagnostics={"client_id": "external_1"},
        meta={"source": "read"},
    )

    wire = read_to_wire(routed)

    assert wire.outcome == outcome
    assert wire.data is None
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == routed.meta
    assert wire.signals == ()
    assert wire.issue is not None
    # Block B: issue.code is dot-namespaced, issue.class is the coarse taxonomy
    # value; the raw failure_class is preserved on WireResult.failure_class.
    expected_code, expected_class = issue_code_and_class(failure_class or reason)
    assert wire.issue.code == expected_code
    assert wire.issue.category == expected_class
    assert wire.issue.message == _expected_message(failure_class, reason)
    assert wire.failure_class == (failure_class or reason)



def test_read_denied_reason_without_failure_class_stays_issue_less() -> None:
    routed = RoutedReadResult(outcome="denied", reason="unknown_action")

    wire = read_to_wire(routed)

    assert wire.outcome == "denied"
    assert wire.issue is None
    assert wire.meta == {"reason": "unknown_action"}

def test_read_success_mapping_preserves_data_diagnostics_and_meta() -> None:
    routed = RoutedReadResult(
        outcome="success",
        data={"content": "abc", "reduction": {"events": [
            {"stage": "tool", "reason": "byte_limit"}]}},
        diagnostics={"client_workspace_root": "D:/Lab"},
        meta={"request_id": "read-1"},
    )

    wire = read_to_wire(routed)

    assert wire.outcome == "success"
    assert wire.data == routed.data
    assert wire.issue is None
    assert wire.signals == ()
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == routed.meta


def test_read_session_required_preserves_reason_diagnostics_and_meta() -> None:
    routed = RoutedReadResult(
        outcome="session_required",
        reason="approval_required",
        diagnostics={"approval_mode": "manual"},
        meta={"request_id": "session:external_1"},
    )

    wire = read_to_wire(routed)

    assert wire.outcome == "session_required"
    assert wire.issue is None
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == {
        "request_id": "session:external_1",
        "reason": "approval_required",
    }


@pytest.mark.parametrize(("outcome", "failure_class", "reason"), POLL_ISSUE_CASES)
def test_poll_error_mapping_is_lossless(
    outcome: str,
    failure_class: str | None,
    reason: str | None,
) -> None:
    routed = RoutedPollResult(
        outcome=outcome,
        failure_class=failure_class,
        reason=reason,
        diagnostics={"client_id": "external_1"},
        meta={"source": "poll"},
    )

    wire = poll_to_wire(routed)

    assert wire.outcome == outcome
    assert wire.data is None
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == routed.meta
    assert wire.signals == ()
    assert wire.issue is not None
    expected_code, expected_class = issue_code_and_class(failure_class or reason)
    assert wire.issue.code == expected_code
    assert wire.issue.category == expected_class
    assert wire.failure_class == (failure_class or reason)
    assert wire.issue.message == _expected_message(failure_class, reason)


def test_poll_groundless_denied_maps_without_issue() -> None:
    routed = RoutedPollResult(outcome="denied")

    wire = poll_to_wire(routed)

    assert wire.outcome == "denied"
    assert wire.issue is None
    assert wire.diagnostics == {}
    assert wire.meta == {}
    assert wire.to_wire("model_compact") == {"outcome": "denied"}


@pytest.mark.parametrize(
    ("routed", "expected_meta"),
    (
        (
            RoutedPollResult(
                outcome="approved",
                meta={"repeat_original_call": True, "approved_at": "2026-06-30T10:00:00"},
            ),
            {"repeat_original_call": True, "approved_at": "2026-06-30T10:00:00"},
        ),
        (
            RoutedPollResult(
                outcome="session_required",
                meta={"requested_at": "2026-06-30T09:00:00", "reason": "manual"},
            ),
            {"requested_at": "2026-06-30T09:00:00", "reason": "manual"},
        ),
        (
            RoutedPollResult(outcome="pending_confirmation"),
            {},
        ),
        (
            RoutedPollResult(outcome="expired"),
            {},
        ),
    ),
)
def test_poll_terminal_non_issue_outcomes_preserve_meta_and_reason(
    routed: RoutedPollResult,
    expected_meta: dict[str, object],
) -> None:
    wire = poll_to_wire(routed)

    assert wire.outcome == routed.outcome
    assert wire.issue is None
    assert wire.data is None
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == expected_meta


def test_poll_rejected_produces_issue_from_reason() -> None:
    """Hub-rejected poll: reason "operator_rejected" projects to code
    approval.rejected + coarse class approval; the raw failure_class
    ("operator_rejected", from failure_class-or-reason) is preserved on
    WireResult.failure_class. Reason carried structurally, not via the
    meta.reason fallback."""
    routed = RoutedPollResult(outcome="rejected", reason="operator_rejected")

    wire = poll_to_wire(routed)

    assert wire.outcome == "rejected"
    assert wire.issue is not None
    assert wire.issue.code == "approval.rejected"
    assert wire.issue.category == "approval"
    assert wire.issue.message == "operator_rejected"
    assert wire.failure_class == "operator_rejected"
    assert wire.meta == {}


def test_read_session_pending_approval_emits_signal() -> None:
    """session-pending-approval reason routes to the Signals axis (a
    continuation signal, not a failure); outcome stays session_required,
    no issue."""
    routed = RoutedReadResult(
        outcome="session_required",
        reason="no_active_session_pending_approval",
        meta={"request_created": True},
    )

    wire = read_to_wire(routed)

    assert wire.outcome == "session_required"
    assert wire.issue is None
    assert len(wire.signals) == 1
    signal = wire.signals[0]
    assert signal.code == "session.pending_approval"
    assert signal.continuation == (
        "Poll access_poll with this request_id until approved or denied."
    )
    assert signal.message
    # Its to_wire shape carries code + message + continuation.
    assert set(signal.to_wire()) == {"code", "message", "continuation"}


def test_poll_success_preserves_data() -> None:
    routed = RoutedPollResult(
        outcome="success",
        data={
            "operation": "execute",
            "outcome": "executed",
            "request_id": "req-1",
        },
        diagnostics={"client_id": "external_1"},
    )

    wire = poll_to_wire(routed)

    assert wire.outcome == "success"
    assert wire.data == routed.data
    assert wire.issue is None
    assert wire.diagnostics == routed.diagnostics
    assert wire.meta == {}


def test_model_compact_key_sets_for_mapped_results() -> None:
    success = read_to_wire(
        RoutedReadResult(
            outcome="success",
            data={"content": "abc"},
            diagnostics={"client_id": "external_1"},
            meta={"debug": True},
        )
    ).to_wire("model_compact")
    error = read_to_wire(
        RoutedReadResult(
            outcome="error",
            failure_class="operation_failed",
            diagnostics={"client_id": "external_1"},
            meta={"debug": True},
        )
    ).to_wire("model_compact")
    pending = poll_to_wire(
        RoutedPollResult(
            outcome="pending_confirmation",
            diagnostics={"client_id": "external_1"},
            meta={"request_id": "req-1"},
        )
    ).to_wire("model_compact")

    assert set(success) == {"outcome", "data"}
    assert set(error) == {"outcome", "issue"}
    assert set(pending) == {"outcome"}
    assert "diagnostics" not in success
    assert "meta" not in success


def test_operator_detail_key_sets_for_mapped_results() -> None:
    body = read_to_wire(
        RoutedReadResult(
            outcome="error",
            failure_class="operation_failed",
            diagnostics={"client_id": "external_1"},
            meta={"debug": True},
        )
    ).to_wire("operator_detail")

    assert set(body) == {"outcome", "issue", "diagnostics", "meta"}
    assert body["diagnostics"] == {"client_id": "external_1"}
    assert body["meta"] == {"debug": True}


def test_error_without_failure_class_or_reason_still_stresses_invariant() -> None:
    with pytest.raises(ValueError, match="error result requires failure_class or reason"):
        read_to_wire(RoutedReadResult(outcome="error"))



def test_read_success_mapping_carries_reduction_unchanged() -> None:
    """BL-128 AP-2: M2 routes the EC reduction facts as opaque data -- no
    re-key, no copy into another axis, no interpretation."""
    reduction = {"events": [{"stage": "tool", "reason": "entry_limit",
                             "unit": "entries", "limit": 2, "delivered": 2}]}
    routed = RoutedReadResult(
        outcome="success",
        data={"tree": [], "entry_count": 2, "reduction": reduction},
    )

    wire = read_to_wire(routed)

    assert wire.data["reduction"] == reduction
    assert routed.as_dict()["data"]["reduction"] == reduction
    assert wire.signals == ()
    assert wire.issue is None
