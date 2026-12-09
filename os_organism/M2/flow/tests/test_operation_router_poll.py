"""Behavioral tests for route_poll (BL-165: the capability gate authorizes
the poll -- ownership, then the originating grant -- and the router renders
the backing store's state). MCP-Adapter fast-path UX is tested separately in
os_organism/EC/file_service/tests/test_mcp_governance.py. Router is non-blocking
so no time.sleep mock is needed. The gate is a stub here; the gate's own
ownership/grant semantics are pinned in
os_organism/M2/policy/tests/test_capability_gate.py.
"""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from os_organism.M2.flow import operation_router as opr
from os_organism.M2.flow.operation_result import OperationResult
from os_organism.M2.policy.capability_gate import (
    SESSION_ANCHOR_PREFIX,
    GateDenial,
    GateReason,
    Permit,
    PollRef,
)

pytestmark = [
    pytest.mark.os_organism_proof("m2.poll_projection.oracle"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring"),
]


def _permit(client_id: str) -> Permit:
    return Permit(
        client_id=client_id, client_type="internal", action="read",
        cluster="file_access", kind="read", mode="session",
        workspace_root="D:/ws", max_lines=0, max_bytes=0,
        approval_mode="session",
    )


class _StubGate:
    """Ownership as the gate decides it (session anchor: the embedded cid;
    hub id: the persisted owner, unknown == foreign), then an optional
    grant denial; otherwise a Permit."""

    def __init__(self, hub: MagicMock, *, grant_denial: GateReason | None = None,
                 raises: Exception | None = None) -> None:
        self._hub = hub
        self._grant_denial = grant_denial
        self._raises = raises
        self.calls: list[Any] = []

    def authorize(self, target: Any) -> Any:
        self.calls.append(target)
        if self._raises is not None:
            raise self._raises
        assert isinstance(target, PollRef)
        if target.request_id.startswith(SESSION_ANCHOR_PREFIX):
            owner = target.request_id[len(SESSION_ANCHOR_PREFIX):]
        else:
            # A store outage propagates, as the real gate's pending read does.
            record = self._hub.get_request(target.request_id)
            owner = (
                record.details.get("client_id")
                if record is not None and record.outcome != "not_found" else None
            )
        if owner != target.requester:
            return GateDenial(GateReason.OWNERSHIP_VIOLATION, target.requester)
        if self._grant_denial is not None:
            return GateDenial(self._grant_denial, target.requester)
        return _permit(target.requester)


def _make_router(
    *,
    session_status_info: dict[str, Any] | None = None,
    session_status_raises: Exception | None = None,
    hub_result: OperationResult | None = None,
    hub_raises: Exception | None = None,
    grant_denial: GateReason | None = None,
    gate_raises: Exception | None = None,
) -> tuple[opr.OperationRouter, MagicMock, MagicMock]:
    """Build a router over a stub gate + mocked session-request store and
    ConfirmationHub. Returns (router, session_request_store, hub).

    session_status_info=None simulates "no row exists"; the hub default
    is a not_found OperationResult so accidental hub-anchor tests fail
    loudly rather than silently dispatching.
    """
    session_requests = MagicMock()
    confirmation_hub = MagicMock()

    if session_status_raises is not None:
        session_requests.check_request_status.side_effect = session_status_raises
    else:
        session_requests.check_request_status.return_value = session_status_info

    if hub_raises is not None:
        confirmation_hub.get_request.side_effect = hub_raises
    else:
        confirmation_hub.get_request.return_value = (
            hub_result
            if hub_result is not None
            else OperationResult(
                operation="get",
                outcome="not_found",
                request_id="unset",
            )
        )

    router = opr.OperationRouter(
        gate=_StubGate(confirmation_hub, grant_denial=grant_denial, raises=gate_raises),
        executor_registry=MagicMock(),
        confirmation_hub=confirmation_hub,
        session_request_store=session_requests,
        channel="mcp",
    )
    return router, session_requests, confirmation_hub


# ---------------------------------------------------------------------------
# Session-anchor branch (request_id == "session:<cid>")
# ---------------------------------------------------------------------------


@pytest.mark.tier_b
def test_route_poll_session_pending_returns_session_required() -> None:
    """Session anchor, store status=pending -> outcome=session_required.

    The store's requested_at / reason payload propagates into
    RoutedPollResult.meta so the consumer can surface request state.
    """
    router, session_requests, hub = _make_router(
        session_status_info={
            "status": "pending",
            "requested_at": "2026-05-26T12:00:00",
            "reason": "no_active_session",
        },
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "session_required"
    assert result.meta["requested_at"] == "2026-05-26T12:00:00"
    assert result.meta["reason"] == "no_active_session"
    # A session anchor never reaches the Hub branch.
    hub.get_request.assert_not_called()
    session_requests.check_request_status.assert_called_once_with("c1")


@pytest.mark.tier_b
def test_route_poll_session_active_returns_approved_with_repeat_flag() -> None:
    """Session anchor, store status=approved -> outcome=approved,
    meta.repeat_original_call=True.

    The flag is the explicit signal that the consumer must re-issue the
    original read tool call (sessions are entitlement tokens, not
    operation caches).
    """
    router, _, _ = _make_router(
        session_status_info={
            "status": "approved",
            "executed_at": "2026-05-26T12:05:00",
        },
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "approved"
    assert result.meta["repeat_original_call"] is True
    assert result.meta["approved_at"] == "2026-05-26T12:05:00"


@pytest.mark.tier_b
def test_route_poll_session_denied_returns_denied() -> None:
    """Session anchor, store status=denied -> outcome=denied."""
    router, _, _ = _make_router(
        session_status_info={"status": "denied"},
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "denied"


@pytest.mark.tier_b
def test_route_poll_session_denied_carries_reason_and_failure_class() -> None:
    """A denied read-session poll is no longer groundless -- it carries a
    non-empty reason and the operator_rejected failure_class (the operator's
    final refusal), so the consumer learns WHY, not just "denied"."""
    router, _, _ = _make_router(
        session_status_info={"status": "denied"},
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "denied"
    assert result.reason == "session_request_denied"
    assert result.reason  # non-empty (the groundless-denied gap fix)
    assert result.failure_class == "operator_rejected"


def test_route_poll_session_unknown_returns_ownership_violation() -> None:
    """Session anchor with no row in the store -> ownership_violation.

    Anti-IDOR: unknown anchor and foreign anchor collapse to the same
    wire outcome. From the caller's view it is indistinguishable whether
    the row does not exist or belongs to someone else.
    """
    router, _, _ = _make_router(session_status_info=None)

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "error"
    assert result.failure_class == "ownership_violation"


def test_route_poll_session_foreign_cid_returns_ownership_violation() -> None:
    """Session anchor with embedded cid != caller -> ownership_violation.

    Anti-IDOR (sibling of the unknown-cid case). The store is never even
    consulted because the gate's owner-check runs first.
    """
    router, session_requests, _ = _make_router(
        # Configure a real row to prove the owner-check short-circuits
        # before the store lookup.
        session_status_info={"status": "approved"},
    )

    result = router.route_poll("c1", "session:other_client")

    assert result.outcome == "error"
    assert result.failure_class == "ownership_violation"
    # Owner-check short-circuits: store is not consulted at all.
    session_requests.check_request_status.assert_not_called()


def test_route_poll_session_store_exception_returns_s1_unavailable() -> None:
    """check_request_status raises -> outcome=error,
    failure_class=s1_unavailable (fail-closed defensive path).

    Symmetric to the route_read / route_write F3 contract: any S1 store
    failure surfaces as s1_unavailable on the routed boundary.
    """
    router, _, _ = _make_router(
        session_status_raises=RuntimeError("simulated S1 outage"),
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "error"
    assert result.failure_class == "s1_unavailable"


# ---------------------------------------------------------------------------
# Hub-anchor branch (request_id == bare UUID)
# ---------------------------------------------------------------------------


@pytest.mark.tier_b
def test_route_poll_hub_pending_returns_pending_confirmation() -> None:
    """Hub anchor, OperationResult.current_status=pending ->
    outcome=pending_confirmation.

    The consumer is expected to keep polling. No payload is surfaced
    while the request is still in flight.
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="pending",
            request_id="req-abc",
            current_status="pending",
            details={"client_id": "c1"},
        ),
    )

    result = router.route_poll("c1", "req-abc")

    assert result.outcome == "pending_confirmation"
    assert result.data is None


@pytest.mark.tier_b
def test_route_poll_hub_executed_returns_success_with_data() -> None:
    """Hub anchor, current_status=executed -> outcome=success,
    data carries the terminal OperationResult as a plain dict.

    The success payload is what the synchronous auto-approve path would
    have returned; the consumer sees the same shape regardless of which
    branch produced it.
    """
    hub_result = OperationResult(
        operation="get",
        outcome="executed",
        request_id="req-exec",
        current_status="executed",
        details={"client_id": "c1"},
    )
    router, _, _ = _make_router(hub_result=hub_result)

    result = router.route_poll("c1", "req-exec")

    assert result.outcome == "success"
    assert result.data is not None
    assert result.data["outcome"] == "executed"
    assert result.data["request_id"] == "req-exec"


@pytest.mark.tier_b
def test_route_poll_hub_mixed_newlines_stays_specific() -> None:
    """A failed hub row with domain + mixed_newlines polls as that token."""
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="failed",
            request_id="req-mixed",
            current_status="failed",
            failure_class="domain",
            reason="mixed_newlines",
            details={"client_id": "c1"},
        ),
    )

    result = router.route_poll("c1", "req-mixed")

    assert result.outcome == "error"
    assert result.failure_class == "mixed_newlines"
    assert result.reason == "mixed_newlines"
    assert result.failure_class not in ("domain", "operation_failed")


@pytest.mark.tier_b
def test_route_poll_hub_domain_sentence_stays_domain() -> None:
    """A coarse domain failure whose reason is a sentence is not retokenized."""
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="failed",
            request_id="req-disk",
            current_status="failed",
            failure_class="domain",
            reason="disk full",
            details={"client_id": "c1"},
        ),
    )

    result = router.route_poll("c1", "req-disk")

    assert result.outcome == "error"
    assert result.failure_class == "domain"
    assert result.reason == "disk full"


@pytest.mark.tier_b
def test_route_poll_hub_rejected_returns_rejected_with_reason() -> None:
    """Hub anchor, current_status=rejected -> outcome=rejected,
    reason propagated verbatim from the Hub.
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="rejected",
            request_id="req-rej",
            current_status="rejected",
            reason="manually_rejected",
            details={"client_id": "c1"},
        ),
    )

    result = router.route_poll("c1", "req-rej")

    assert result.outcome == "rejected"
    assert result.reason == "manually_rejected"


@pytest.mark.tier_b
def test_route_poll_hub_expired_returns_expired() -> None:
    """Hub anchor, current_status=expired -> outcome=expired.

    Terminal but distinct from rejected: the operator never decided,
    the timeout window elapsed. No reason field is required.
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="expired",
            request_id="req-exp",
            current_status="expired",
            details={"client_id": "c1"},
        ),
    )

    result = router.route_poll("c1", "req-exp")

    assert result.outcome == "expired"


def test_route_poll_hub_unknown_returns_ownership_violation() -> None:
    """Hub anchor, OperationResult.outcome=not_found -> ownership_violation.

    Anti-IDOR collapse: a never-existed request_id and a foreign-owned
    request_id produce the same wire outcome. The Hub signals unknown
    via outcome='not_found' (no DB row at all).
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="not_found",
            request_id="req-missing",
        ),
    )

    result = router.route_poll("c1", "req-missing")

    assert result.outcome == "error"
    assert result.failure_class == "ownership_violation"


def test_route_poll_hub_foreign_owner_returns_ownership_violation() -> None:
    """Hub anchor with details.client_id != caller -> ownership_violation.

    Sibling of the unknown-id case. The terminal current_status is
    inspected only after the owner-check passes; here the result must
    not leak any state information beyond ownership_violation.
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="executed",
            request_id="req-other",
            current_status="executed",  # would be success for the owner
            details={"client_id": "other_client"},
        ),
    )

    result = router.route_poll("c1", "req-other")

    assert result.outcome == "error"
    assert result.failure_class == "ownership_violation"
    # The data must NOT leak through on a foreign-owner hit.
    assert result.data is None


def test_route_poll_hub_exception_returns_hub_unavailable() -> None:
    """confirmation_hub.get_request raises -> outcome=error,
    failure_class=hub_unavailable (defensive fail-closed).

    Distinct vocabulary from s1_unavailable: the Hub is an M2-internal
    component, not the S1 AccessService boundary. Triage-relevant.
    """
    router, _, _ = _make_router(
        hub_raises=RuntimeError("simulated hub outage"),
    )

    result = router.route_poll("c1", "req-any")

    assert result.outcome == "error"
    assert result.failure_class == "hub_unavailable"


# ---------------------------------------------------------------------------
# Non-blocking invariant
# ---------------------------------------------------------------------------


def test_route_poll_never_blocks() -> None:
    """route_poll must return in well under 100ms with a mock backend.

    Pins the non-blocking contract: the 5s fast-path lives in the
    MCP-Adapter (transport UX decision), not in the router. The router
    consults the existing backing stores once and returns. If a future
    refactor accidentally re-introduces a time.sleep loop in the router,
    this test catches it.
    """
    router, _, _ = _make_router(
        hub_result=OperationResult(
            operation="get",
            outcome="pending",
            request_id="req-timing",
            current_status="pending",
            details={"client_id": "c1"},
        ),
    )

    # Hit both anchor branches to be thorough; either one staying
    # synchronous is the contract.
    start = time.perf_counter()
    router.route_poll("c1", "req-timing")
    router.route_poll("c1", "session:c1")
    elapsed = time.perf_counter() - start

    # 100ms is generous slack against pytest collection / CI jitter.
    # In practice the call returns in microseconds.
    assert elapsed < 0.1, (
        f"route_poll took {elapsed:.3f}s -- router must be non-blocking"
    )


# ---------------------------------------------------------------------------
# Gate re-entry (BL-165): the poll is authorized before any state is read
# ---------------------------------------------------------------------------


def test_route_poll_authorizes_a_poll_ref_first() -> None:
    """Every poll re-enters the gate with PollRef(requester, request_id)."""
    router, _, _ = _make_router(session_status_info={"status": "approved"})

    router.route_poll("c1", "session:c1")

    assert router.gate.calls == [PollRef("c1", "session:c1")]


def test_route_poll_lost_grant_is_denied_with_its_token() -> None:
    """The owner no longer holds the originating grant -> outcome=denied with
    the gate's token and its failure_class; no state is revealed."""
    router, session_requests, _ = _make_router(
        session_status_info={"status": "approved"},
        grant_denial=GateReason.CLUSTER_NOT_GRANTED,
    )

    result = router.route_poll("c1", "session:c1")

    assert result.outcome == "denied"
    assert result.reason == "cluster_not_granted"
    assert result.failure_class is not None
    session_requests.check_request_status.assert_not_called()


def test_route_poll_gate_exception_is_fail_closed() -> None:
    """The gate itself failing -> s1_unavailable (session) / hub_unavailable
    (hub id), never a state."""
    router, _, _ = _make_router(gate_raises=RuntimeError("store down"))

    assert router.route_poll("c1", "session:c1").failure_class == "s1_unavailable"
    assert router.route_poll("c1", "req-x").failure_class == "hub_unavailable"
