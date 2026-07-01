# ---
# Header_Standard: "V1.4"
# Title: "Wire Result Contract Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Tests.WireResult"
# FilePath: "Gepetto/M2/flow/tests/test_wire_result.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for the neutral WireResult, Issue, and Signal DTO
#   invariants plus compact and operator-detail wire projections.
# DocID: "bl069-wire-result-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.WireResult"
# DependsOn:
#   - "pip:pytest"
# ---

"""WireResult DTO contract tests."""

from __future__ import annotations

import pytest

from Gepetto.M2.flow.wire_result import Issue, Signal, WireResult


OUTCOMES = (
    "success",
    "denied",
    "error",
    "session_required",
    "pending_confirmation",
    "approved",
    "rejected",
    "expired",
)
ISSUE_REQUIRED_OUTCOMES = {"error"}
# AP-4 Part A: "rejected" joins the issue-allowed set (Hub operator refusal
# surfaces a structured Issue). Issue optional, not forced -- like "denied".
ISSUE_ALLOWED_OUTCOMES = {"error", "denied", "rejected"}
NON_ISSUE_OUTCOMES = tuple(outcome for outcome in OUTCOMES if outcome not in ISSUE_ALLOWED_OUTCOMES)


def _issue() -> Issue:
    return Issue(
        code="file.not_found",
        category="file_not_found",
        message="File not found",
    )


def test_each_outcome_obeys_issue_invariant() -> None:
    for outcome in OUTCOMES:
        if outcome in ISSUE_REQUIRED_OUTCOMES:
            result = WireResult(outcome=outcome, issue=_issue())
        else:
            result = WireResult(outcome=outcome)

        assert result.outcome == outcome


def test_issue_required_for_error() -> None:
    with pytest.raises(ValueError, match="issue is required"):
        WireResult(outcome="error")


def test_denied_issue_is_optional() -> None:
    assert WireResult(outcome="denied").issue is None
    assert WireResult(outcome="denied", issue=_issue()).issue == _issue()


@pytest.mark.parametrize("outcome", NON_ISSUE_OUTCOMES)
def test_issue_forbidden_for_non_issue_outcomes(outcome: str) -> None:
    with pytest.raises(ValueError, match="issue is only allowed"):
        WireResult(outcome=outcome, issue=_issue())


def test_issue_and_signal_instances_are_required() -> None:
    with pytest.raises(ValueError, match="issue must be an Issue instance"):
        WireResult(outcome="error", issue="not-an-issue")  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="signals must contain only Signal instances"):
        WireResult(outcome="success", signals=(Signal("result.ok", "ok"), "bad"))  # type: ignore[arg-type]


def test_model_compact_plain_success_omits_none_and_empty_fields() -> None:
    body = WireResult(outcome="success").to_wire("model_compact")

    assert body == {"outcome": "success"}
    assert set(body) == {"outcome"}
    assert "data" not in body
    assert "signals" not in body
    assert "diagnostics" not in body
    assert "meta" not in body


def test_model_compact_success_with_signals() -> None:
    body = WireResult(
        outcome="success",
        data={"content": "abc"},
        signals=(
            Signal(
                code="result.truncated",
                message="Result was truncated",
                continuation="Use read_range for the rest",
            ),
            Signal(code="search.files_skipped", message="Some files were skipped"),
        ),
        diagnostics={"client_id": "external_1"},
        meta={"request_id": "req-1"},
    ).to_wire("model_compact")

    assert set(body) == {"outcome", "data", "signals"}
    assert body["signals"] == [
        {
            "code": "result.truncated",
            "message": "Result was truncated",
            "continuation": "Use read_range for the rest",
        },
        {
            "code": "search.files_skipped",
            "message": "Some files were skipped",
        },
    ]
    assert "diagnostics" not in body
    assert "meta" not in body


@pytest.mark.parametrize("outcome", ("error", "denied"))
def test_model_compact_issue_outcomes_use_class_wire_key(outcome: str) -> None:
    body = WireResult(
        outcome=outcome,
        issue=_issue(),
        diagnostics={"client_id": "external_1"},
        meta={"request_id": "req-1"},
    ).to_wire("model_compact")

    assert set(body) == {"outcome", "issue"}
    assert body["issue"] == {
        "code": "file.not_found",
        "class": "file_not_found",
        "message": "File not found",
    }
    assert "category" not in body["issue"]
    assert "klass" not in body["issue"]
    assert "diagnostics" not in body
    assert "meta" not in body


@pytest.mark.parametrize("outcome", ("session_required", "pending_confirmation"))
def test_model_compact_pending_outcomes(outcome: str) -> None:
    body = WireResult(
        outcome=outcome,
        diagnostics={"approval_mode": "manual"},
        meta={"request_id": "req-1"},
    ).to_wire("model_compact")

    assert body == {"outcome": outcome}
    assert set(body) == {"outcome"}


@pytest.mark.parametrize("profile", ("operator_detail", "debug"))
def test_operator_profiles_include_diagnostics_and_meta(profile: str) -> None:
    body = WireResult(
        outcome="success",
        data={"content": "abc"},
        diagnostics={"client_id": "external_1"},
        meta={"request_id": "req-1"},
    ).to_wire(profile)

    assert set(body) == {"outcome", "data", "diagnostics", "meta"}
    assert body["diagnostics"] == {"client_id": "external_1"}
    assert body["meta"] == {"request_id": "req-1"}
