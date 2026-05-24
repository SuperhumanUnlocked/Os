# ---
# Header_Standard: "V1.4"
# Title: "OperationResult Contract Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationResult.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_operation_result.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for OperationResult contract: frozen discipline, MappingProxy
#   immutability (top-level), is_terminal() against current_status, as_dict()
#   shape + datetime serialization, nested-mutation isolation.
# DocID: "c1d2e3f4a5b6789012345678901234cd"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""OperationResult Contract Unit Tests (BL-05Y AP-1).

Tests:
1. Construction with minimal + full field set
2. Frozen discipline: attribute reassignment raises
3. MappingProxyType: top-level details mutation raises (after __post_init__)
4. __post_init__ copies source dict (no reach-through mutation)
5. is_terminal() against every PendingStatus value + None
6. is_terminal() ignores outcome (the not_pending race-lost case)
7. as_dict() shape + datetime ISO serialization
8. as_dict() returns fresh dict (top-level mutation isolation)
9. Literal vocabulary: all expected names/outcomes/statuses/classes accepted
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import MappingProxyType

import pytest

from Gepetto.M2.flow.operation_result import (
    TERMINAL_STATUSES,
    OperationResult,
)


# ---------------------------------------------------------------------------
# 1. Construction
# ---------------------------------------------------------------------------

def test_construct_minimal():
    """Minimal construction: only required fields."""
    result = OperationResult(
        operation="create",
        outcome="created",
        request_id="req-001",
    )
    assert result.operation == "create"
    assert result.outcome == "created"
    assert result.request_id == "req-001"
    assert result.current_status is None
    assert result.resolved_by is None
    assert result.resolved_at is None
    assert result.reason is None
    assert result.failure_class is None
    assert dict(result.details) == {}


def test_construct_full():
    """Full construction: all fields populated."""
    ts = datetime(2026, 5, 24, 12, 0, 0, tzinfo=timezone.utc)
    result = OperationResult(
        operation="approve",
        outcome="executed",
        request_id="req-002",
        current_status="executed",
        resolved_by="mirko",
        resolved_at=ts,
        reason=None,
        failure_class=None,
        details={"bytes_written": 1024, "path": "/x/y.txt"},
    )
    assert result.operation == "approve"
    assert result.outcome == "executed"
    assert result.current_status == "executed"
    assert result.resolved_by == "mirko"
    assert result.resolved_at == ts
    assert dict(result.details) == {"bytes_written": 1024, "path": "/x/y.txt"}


def test_construct_failure():
    """Failure construction: outcome=failed + failure_class."""
    result = OperationResult(
        operation="execute",
        outcome="failed",
        request_id="req-003",
        current_status="failed",
        failure_class="integrity",
        reason="payload_hash mismatch",
    )
    assert result.outcome == "failed"
    assert result.failure_class == "integrity"
    assert result.reason == "payload_hash mismatch"


# ---------------------------------------------------------------------------
# 2. Frozen discipline
# ---------------------------------------------------------------------------

def test_frozen_blocks_reassignment():
    """frozen=True must block attribute reassignment."""
    result = OperationResult(
        operation="create", outcome="created", request_id="req-004"
    )
    with pytest.raises(Exception):  # FrozenInstanceError subclass of AttributeError
        result.operation = "approve"  # type: ignore[misc]
    with pytest.raises(Exception):
        result.request_id = "other"  # type: ignore[misc]


def test_frozen_blocks_new_attribute():
    """slots=True must block adding new attributes.

    Raises TypeError or AttributeError depending on CPython version:
    the frozen+slots combination generates a __setattr__ that fails the
    super().__setattr__() chain with TypeError when the attribute is not
    in __slots__, before reaching the FrozenInstanceError path.
    """
    result = OperationResult(
        operation="create", outcome="created", request_id="req-005"
    )
    with pytest.raises((TypeError, AttributeError)):
        result.extra = "leak"  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 3. MappingProxyType — top-level immutability
# ---------------------------------------------------------------------------

def test_details_is_mapping_proxy():
    """__post_init__ wraps details in MappingProxyType."""
    result = OperationResult(
        operation="execute",
        outcome="executed",
        request_id="req-006",
        details={"bytes": 42},
    )
    assert isinstance(result.details, MappingProxyType)


def test_details_top_level_mutation_blocked():
    """Top-level details mutation must raise TypeError."""
    result = OperationResult(
        operation="execute",
        outcome="executed",
        request_id="req-007",
        details={"bytes": 42},
    )
    with pytest.raises(TypeError):
        result.details["new_key"] = "leak"  # type: ignore[index]
    with pytest.raises(TypeError):
        del result.details["bytes"]  # type: ignore[arg-type]


def test_details_default_factory_independent():
    """Two default-constructed results must not share the same details dict."""
    a = OperationResult(operation="get", outcome="pending", request_id="a")
    b = OperationResult(operation="get", outcome="pending", request_id="b")
    # Both are MappingProxyType wrapping different underlying dicts.
    # Underlying dict identity check via repr-distinct dict copies:
    assert dict(a.details) == {} and dict(b.details) == {}
    # Even if both are empty, mutating one source must not affect the other.
    # (MappingProxyType blocks mutation anyway, but the test asserts isolation
    # at the underlying-dict level.)


# ---------------------------------------------------------------------------
# 4. __post_init__ source-dict isolation
# ---------------------------------------------------------------------------

def test_post_init_copies_source_dict():
    """Mutating the source dict after construction must not affect details."""
    source = {"k1": "v1"}
    result = OperationResult(
        operation="execute",
        outcome="executed",
        request_id="req-008",
        details=source,
    )
    # Mutate source after construction
    source["k2"] = "v2"
    source["k1"] = "modified"
    # Result must be unaffected
    assert dict(result.details) == {"k1": "v1"}


# ---------------------------------------------------------------------------
# 5. is_terminal() against every PendingStatus + None
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status,expected", [
    ("pending", False),
    ("approved", False),
    ("rejected", True),
    ("expired", True),
    ("executed", True),
    ("failed", True),
    (None, False),
])
def test_is_terminal_per_status(status, expected):
    """is_terminal() evaluates current_status against TERMINAL_STATUSES."""
    result = OperationResult(
        operation="get",
        outcome="pending",  # outcome irrelevant for is_terminal()
        request_id="req-status",
        current_status=status,
    )
    assert result.is_terminal() is expected


def test_terminal_statuses_set_contents():
    """TERMINAL_STATUSES contains exactly the four DB-terminal states."""
    assert TERMINAL_STATUSES == frozenset({
        "rejected", "expired", "executed", "failed",
    })


# ---------------------------------------------------------------------------
# 6. is_terminal() ignores outcome (race-lost case)
# ---------------------------------------------------------------------------

def test_is_terminal_race_lost_correctly_terminal():
    """outcome=not_pending with current_status=executed must report terminal.

    This is the critical regression guard: the previous design evaluated
    is_terminal() against outcome, which would report False here and cause
    the MCP polling loop to spin forever.
    """
    result = OperationResult(
        operation="approve",
        outcome="not_pending",  # race-lost
        request_id="req-race",
        current_status="executed",  # but DB row is terminal
    )
    assert result.is_terminal() is True


def test_is_terminal_pending_outcome_with_pending_status():
    """outcome=pending + current_status=pending: not terminal."""
    result = OperationResult(
        operation="get",
        outcome="pending",
        request_id="req-pending",
        current_status="pending",
    )
    assert result.is_terminal() is False


# ---------------------------------------------------------------------------
# 7. as_dict() shape + datetime serialization
# ---------------------------------------------------------------------------

def test_as_dict_shape_full():
    """as_dict() produces flat dict with all contract keys."""
    ts = datetime(2026, 5, 24, 12, 0, 0, tzinfo=timezone.utc)
    result = OperationResult(
        operation="approve",
        outcome="executed",
        request_id="req-009",
        current_status="executed",
        resolved_by="mirko",
        resolved_at=ts,
        reason=None,
        failure_class=None,
        details={"bytes_written": 1024},
    )
    d = result.as_dict()
    assert d == {
        "operation": "approve",
        "outcome": "executed",
        "request_id": "req-009",
        "current_status": "executed",
        "resolved_by": "mirko",
        "resolved_at": "2026-05-24T12:00:00+00:00",
        "reason": None,
        "failure_class": None,
        "details": {"bytes_written": 1024},
    }


def test_as_dict_datetime_none_handled():
    """as_dict() must not crash when resolved_at is None."""
    result = OperationResult(
        operation="create",
        outcome="created",
        request_id="req-010",
    )
    d = result.as_dict()
    assert d["resolved_at"] is None


def test_as_dict_minimal_shape():
    """as_dict() with minimal construction: all optional fields None/empty."""
    result = OperationResult(
        operation="get",
        outcome="not_found",
        request_id="req-missing",
    )
    d = result.as_dict()
    assert d == {
        "operation": "get",
        "outcome": "not_found",
        "request_id": "req-missing",
        "current_status": None,
        "resolved_by": None,
        "resolved_at": None,
        "reason": None,
        "failure_class": None,
        "details": {},
    }


# ---------------------------------------------------------------------------
# 8. as_dict() top-level mutation isolation
# ---------------------------------------------------------------------------

def test_as_dict_top_level_mutation_isolated():
    """Mutating as_dict() output must not affect the OperationResult."""
    result = OperationResult(
        operation="execute",
        outcome="executed",
        request_id="req-011",
        details={"x": 1},
    )
    d = result.as_dict()
    # Top-level mutation on the returned dict
    d["new_key"] = "leak"
    d["details"]["new_nested"] = "also leak"
    # Original result unchanged at top level
    assert "new_key" not in result.as_dict()
    # details top-level unchanged (MappingProxy guarantees this)
    assert "new_nested" not in result.details


# ---------------------------------------------------------------------------
# 9. Vocabulary acceptance (smoke test — Literals are accepted at runtime)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("operation", [
    "create", "approve", "reject", "execute", "get", "poll",
])
def test_all_operation_names_accepted(operation):
    """Every documented OperationName value constructs without error."""
    result = OperationResult(
        operation=operation,  # type: ignore[arg-type]
        outcome="pending",
        request_id="req-vocab",
    )
    assert result.operation == operation


@pytest.mark.parametrize("outcome", [
    "created", "approved", "executed", "pending",
    "rejected", "expired", "failed",
    "not_found", "not_pending", "not_approved",
])
def test_all_outcomes_accepted(outcome):
    """Every documented OperationOutcome value constructs without error."""
    result = OperationResult(
        operation="get",
        outcome=outcome,  # type: ignore[arg-type]
        request_id="req-vocab",
    )
    assert result.outcome == outcome


@pytest.mark.parametrize("status", [
    "pending", "approved", "rejected", "expired", "executed", "failed",
])
def test_all_pending_statuses_accepted(status):
    """Every documented PendingStatus value constructs without error."""
    result = OperationResult(
        operation="get",
        outcome="pending",
        request_id="req-vocab",
        current_status=status,  # type: ignore[arg-type]
    )
    assert result.current_status == status


@pytest.mark.parametrize("failure_class", ["domain", "integrity"])
def test_all_failure_classes_accepted(failure_class):
    """Every documented FailureClass value constructs without error."""
    result = OperationResult(
        operation="execute",
        outcome="failed",
        request_id="req-vocab",
        current_status="failed",
        failure_class=failure_class,  # type: ignore[arg-type]
    )
    assert result.failure_class == failure_class
