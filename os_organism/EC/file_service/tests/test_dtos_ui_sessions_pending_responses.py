"""Tests for the S1 pending response wrapper DTOs.

The four top-level wrappers are the DTO discipline-hook surface for
the four /ops/pending/* endpoints. PendingRequestDetailDTO is a new
item DTO necessary because ConfirmationHub.get_request returns a
different shape than ConfirmationHub.get_pending_requests \u2014 the
Detail form has hash + bytes fields, the List form has preview.

extra="forbid" applies to all five DTOs: domain-zu-DTO drift (e.g. a
new field appearing in ConfirmationHub.get_request's return dict)
raises rather than silently dropping or echoing.
"""

import pytest
from pydantic import ValidationError

from os_organism.EC.file_service.dtos.ui.sessions import (
    PendingDetailResponse,
    PendingListResponse,
    PendingOperationResultDTO,
    PendingRejectRequest,
    PendingRequestDetailDTO,
    PendingRequestDTO,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.ui_dto_response_shape.oracle"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring.file_service"),
]


def _list_item_payload() -> dict:
    """IST-shape of a single ConfirmationHub.get_pending_requests() item."""
    return {
        "request_id": "req_8f3a2c91",
        "status": "pending",
        "client_id": "external_1",
        "action": "write",
        "path": "workspace/notes/draft.md",
        "created_at": "2026-05-10T14:22:11.482000+00:00",
        "expires_at": "2026-05-10T14:32:11.482000+00:00",
        "preview": "# Draft\n\nFirst paragraph...",
    }


def _detail_payload() -> dict:
    """IST-shape of ConfirmationHub.get_request()'s return dict."""
    return {
        "request_id": "req_8f3a2c91",
        "current_status": "pending",
        "client_id": "external_1",
        "action": "write",
        "path": "workspace/notes/draft.md",
        "payload_hash": "sha256:abc123def456",
        "target_pre_hash": "sha256:000000000000",
        "created_at": "2026-05-10T14:22:11.482000+00:00",
        "expires_at": "2026-05-10T14:32:11.482000+00:00",
        "payload_bytes": 1024,
    }


# ============================================================================
# PendingRequestDetailDTO \u2014 new item DTO
# ============================================================================


class TestPendingRequestDetailDTO:

    @pytest.mark.tier_b
    def test_construction_from_ist_payload(self):
        dto = PendingRequestDetailDTO(**_detail_payload())
        assert dto.request_id == "req_8f3a2c91"
        assert dto.payload_hash == "sha256:abc123def456"
        assert dto.target_pre_hash == "sha256:000000000000"
        assert dto.payload_bytes == 1024

    @pytest.mark.parametrize(
        "build, attrs",
        [
            # Delete records carry no payload — payload_hash must accept None.
            # The detail DTO was too strict (payload_hash: str) and 500'd on
            # every delete detail GET, which the worker poll then read as a
            # timeout.
            (lambda: PendingRequestDetailDTO(**{**_detail_payload(), "payload_hash": None}),
             ("payload_hash",)),
            # Required-nullable: key must be present, value may be None.
            (lambda: PendingRequestDetailDTO(**{**_detail_payload(), "target_pre_hash": None}),
             ("target_pre_hash",)),
            # Optional outcome fields default to None when not provided in
            # payload. Note: the *endpoint* populates ``outcome="pending"`` for
            # pending records (the Hub reports current state honestly). At the
            # DTO level all outcome fields remain Optional and default to None
            # when omitted, so the model accepts both shapes.
            (lambda: PendingRequestDetailDTO(**_detail_payload()),
             ("outcome", "failure_class", "reason", "resolved_by", "resolved_at")),
            # PendingRejectRequest: reason is Optional, defaults to None.
            (lambda: PendingRejectRequest(), ("reason",)),
        ],
        ids=[
            "payload_hash_can_be_none",
            "target_pre_hash_can_be_none",
            "outcome_fields_absent_in_pending_phase",
            "empty_body",
        ],
    )
    def test_payload_hash_can_be_none(self, build, attrs):
        dto = build()
        for attr in attrs:
            assert getattr(dto, attr) is None, attr

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "dto_cls, kwargs_sets",
        [
            # Key must be present - absence is a validation error.
            (PendingRequestDetailDTO, [
                {k: v for k, v in _detail_payload().items() if k != "target_pre_hash"},
            ]),
            # `count` is required (not optional). Pin-test against silent drift.
            (PendingListResponse, [dict(status="success", pending_requests=[])]),
            # operation, outcome, request_id must all be present.
            (PendingOperationResultDTO, [
                dict(operation="approve", outcome="executed"),
                dict(outcome="executed", request_id="r1"),
                dict(operation="approve", request_id="r1"),
            ]),
        ],
        ids=["target_pre_hash_required", "count_required", "pflicht_fields_required"],
    )
    def test_target_pre_hash_required(self, dto_cls, kwargs_sets):
        for kwargs in kwargs_sets:
            with pytest.raises(ValidationError):
                dto_cls(**kwargs)

    @pytest.mark.tier_b
    def test_status_accepts_any_string(self):
        """current_status is a PendingStatus Literal.

        ``current_status: PendingStatus`` mirrors
        :class:`PendingOperationResultDTO`. The Literal narrows the wire
        contract — only valid DB statuses are accepted.
        """
        for status_val in ("pending", "approved", "rejected", "expired", "executed", "failed"):
            payload = _detail_payload()
            payload["current_status"] = status_val
            dto = PendingRequestDetailDTO(**payload)
            assert dto.current_status == status_val

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "dto_cls, kwargs",
        [
            # PendingStatus Literal rejects strings outside the DB-status enum.
            (PendingRequestDetailDTO, {**_detail_payload(), "current_status": "unknown_status"}),
            (PendingListResponse, dict(status="error", count=0, pending_requests=[])),
        ],
        ids=["status_rejects_unknown_value", "status_must_be_success"],
    )
    def test_status_rejects_unknown_value(self, dto_cls, kwargs):
        with pytest.raises(ValidationError):
            dto_cls(**kwargs)

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "overrides, expected, resolved_at_set",
        [
            # Terminal rejected: outcome + resolved_by/_at + reason populate;
            # failure_class stays None for rejected (only set on failed).
            ({
                "current_status": "rejected",
                "outcome": "rejected",
                "reason": "operator declined",
                "resolved_by": "admin_alice",
                "resolved_at": "2026-05-10T14:25:00.000000+00:00",
            }, {
                "outcome": "rejected",
                "reason": "operator declined",
                "resolved_by": "admin_alice",
                "failure_class": None,
            }, True),
            # Terminal failed: outcome + failure_class + reason populate.
            ({
                "current_status": "failed",
                "outcome": "failed",
                "failure_class": "integrity",
                "reason": "payload hash mismatch",
                "resolved_by": "admin_bob",
                "resolved_at": "2026-05-10T14:30:00.000000+00:00",
            }, {
                "outcome": "failed",
                "failure_class": "integrity",
                "reason": "payload hash mismatch",
            }, False),
        ],
        ids=[
            "outcome_fields_populated_terminal_rejected",
            "outcome_fields_populated_terminal_failed",
        ],
    )
    def test_outcome_fields_populated_terminal_rejected(
        self, overrides, expected, resolved_at_set,
    ):
        dto = PendingRequestDetailDTO(**{**_detail_payload(), **overrides})
        for attr, value in expected.items():
            if value is None:
                assert getattr(dto, attr) is None, attr
            else:
                assert getattr(dto, attr) == value, attr
        if resolved_at_set:
            assert dto.resolved_at is not None

    @pytest.mark.tier_b
    def test_failure_class_rejects_unknown(self):
        """FailureClass Literal narrows to {domain, integrity}."""
        payload = _detail_payload()
        payload["failure_class"] = "system"
        with pytest.raises(ValidationError):
            PendingRequestDetailDTO(**payload)

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "dto_cls, make_kwargs",
        [
            # Domain-zu-DTO drift fence.
            (PendingRequestDetailDTO,
             lambda: {**_detail_payload(), "new_field_added_later": "drift"}),
            (PendingListResponse, lambda: dict(
                status="success",
                count=0,
                pending_requests=[],
                rogue="drift",
            )),
            # the detail item is built outside the raises block.
            (PendingDetailResponse, lambda: dict(
                status="success",
                request=PendingRequestDetailDTO(**_detail_payload()),
                rogue="drift",
            )),
            # extra=forbid: drift-guard against Hub adding silent fields.
            (PendingOperationResultDTO, lambda: dict(
                operation="approve",
                outcome="executed",
                request_id="r1",
                rogue="drift",
            )),
            # correlation_id is NOT in this DTO: lives in X-Request-ID
            # response header, not in body. extra=forbid rejects it.
            (PendingOperationResultDTO, lambda: dict(
                operation="approve",
                outcome="executed",
                request_id="r1",
                correlation_id="corr-abc",
            )),
            # message is NOT in this DTO: display strings are UI concern.
            # extra=forbid rejects it.
            (PendingOperationResultDTO, lambda: dict(
                operation="approve",
                outcome="executed",
                request_id="r1",
                message="Approved",
            )),
            # extra=forbid: drift-guard against UI sending extra fields.
            (PendingRejectRequest, lambda: dict(reason="r", rogue="drift")),
        ],
        ids=[
            "extra_field_rejected",
            "TestPendingListResponse_extra_field_rejected",
            "TestPendingDetailResponse_extra_field_rejected",
            "TestPendingOperationResultDTO_extra_field_rejected",
            "no_correlation_id_field",
            "no_message_field",
            "TestPendingRejectRequest_extra_field_rejected",
        ],
    )
    def test_extra_field_rejected(self, dto_cls, make_kwargs):
        kwargs = make_kwargs()
        with pytest.raises(ValidationError):
            dto_cls(**kwargs)

    @pytest.mark.tier_b
    def test_preview_field_accepted(self):
        """Reversed at BL-084 AP-3 (WO-3-B M4), deliberately.

        The Detail-vs-List separation this used to pin ("preview is a
        List-only field") held while the two forms served different readers.
        This IS the pre-approval detail an operator reads, and requiring them
        to fetch a second shape to see the thing they are approving is not a
        separation worth keeping. The drift fence above is untouched: extra
        keys are still rejected, `preview` is simply declared now.
        """
        payload = _detail_payload()
        payload["preview"] = "--- a/notes.md +++ b/notes.md"
        dto = PendingRequestDetailDTO(**payload)
        assert dto.preview == "--- a/notes.md +++ b/notes.md"

    @pytest.mark.tier_b
    def test_preview_truncation_is_reported_beside_the_preview(self):
        """A cut projection has to say so. AP-2 computed this flag and handed
        it to the requester only, so the operator deciding on the preview was
        the one reader who could not see that it had been cut."""
        payload = _detail_payload()
        payload["preview"] = "--- a/notes.md"
        payload["preview_truncated"] = True
        assert PendingRequestDetailDTO(**payload).preview_truncated is True

    @pytest.mark.tier_b
    def test_a_single_path_request_needs_none_of_the_move_fields(self):
        """Omitting them is how a write says "no second endpoint"."""
        dto = PendingRequestDetailDTO(**_detail_payload())
        assert dto.destination_path is None
        assert dto.overwrite is None
        assert dto.destination_was_present is None
        assert dto.preview is None
        assert dto.preview_truncated is None

    @pytest.mark.tier_b
    def test_a_move_detail_carries_both_endpoints(self):
        payload = _detail_payload()
        payload.update({
            "action": "move",
            "path": "workspace/notes/draft.md",
            "payload_hash": None,
            "target_pre_hash": None,
            "payload_bytes": 0,
            "destination_path": "workspace/notes/final.md",
            "overwrite": True,
            "destination_was_present": True,
        })
        dto = PendingRequestDetailDTO(**payload)
        assert dto.path == "workspace/notes/draft.md"
        assert dto.destination_path == "workspace/notes/final.md"
        assert dto.destination_was_present is True
        # A Move stages no payload and reads no bytes, so both hashes stay
        # NULL by design -- the detail form must accept that, not require it.
        assert dto.payload_hash is None and dto.target_pre_hash is None


# ============================================================================
# PendingListResponse \u2014 GET /ops/pending
# ============================================================================


@pytest.mark.tier_b
class TestPendingListResponse:

    def test_construction_with_requests(self):
        item = PendingRequestDTO(**_list_item_payload())
        resp = PendingListResponse(
            status="success",
            count=1,
            pending_requests=[item],
        )
        assert resp.count == 1
        assert resp.pending_requests[0].request_id == "req_8f3a2c91"

    def test_empty_list_with_zero_count(self):
        resp = PendingListResponse(status="success", count=0, pending_requests=[])
        assert resp.count == 0
        assert resp.pending_requests == []


# ============================================================================
# PendingDetailResponse \u2014 GET /ops/pending/{request_id}
# ============================================================================


@pytest.mark.tier_b
class TestPendingDetailResponse:

    def test_construction_from_detail_dto(self):
        detail = PendingRequestDetailDTO(**_detail_payload())
        resp = PendingDetailResponse(status="success", request=detail)
        assert resp.request.request_id == "req_8f3a2c91"
        assert resp.request.payload_bytes == 1024

    def test_request_field_carries_detail_shape(self):
        """Pin-test: `request` must serialize with hash + bytes fields, and
        since BL-084 AP-3 with the preview and both Move endpoints too -- the
        operator decides from this body."""
        detail = PendingRequestDetailDTO(**_detail_payload())
        resp = PendingDetailResponse(status="success", request=detail)
        dumped = resp.model_dump()
        for field in (
            "payload_hash", "target_pre_hash", "payload_bytes",
            "preview", "preview_truncated",
            "destination_path", "overwrite", "destination_was_present",
        ):
            assert field in dumped["request"], field


# ============================================================================
# PendingOperationResultDTO \u2014 POST .../approve, POST .../reject
# ============================================================================
#
# Mirror of OperationResult on the HTTP boundary. Field discipline:
# Pflicht=operation+outcome+request_id, everything else Optional (consistent
# with OperationResult.as_dict() filter). No correlation_id (header-only). No
# message (display strings are UI concern).


@pytest.mark.tier_b
class TestPendingOperationResultDTO:

    def test_minimal_construction(self):
        """Only Pflicht fields: operation + outcome + request_id."""
        resp = PendingOperationResultDTO(
            operation="approve",
            outcome="executed",
            request_id="req_8f3a2c91",
        )
        assert resp.operation == "approve"
        assert resp.outcome == "executed"
        assert resp.request_id == "req_8f3a2c91"
        assert resp.current_status is None
        assert resp.resolved_by is None

    def test_full_construction(self):
        """All fields populated \u2014 typical post-approval shape."""
        resp = PendingOperationResultDTO(
            operation="approve",
            outcome="executed",
            request_id="req_8f3a2c91",
            current_status="executed",
            resolved_by="internal_0",
            resolved_at="2026-05-24T14:30:00+00:00",
            reason=None,
            failure_class=None,
            details={"bytes_written": 1024},
        )
        assert resp.resolved_by == "internal_0"
        # datetime parsing from ISO 8601 string (Pydantic v2 native)
        assert resp.resolved_at is not None
        assert resp.resolved_at.year == 2026
        assert resp.details == {"bytes_written": 1024}

    @pytest.mark.parametrize(
        "kwargs, expected",
        [
            # failed outcome with failure_class - typical 422 / 200 path.
            (dict(
                operation="approve",
                outcome="failed",
                request_id="req_1",
                current_status="failed",
                reason="Payload hash mismatch",
                failure_class="integrity",
            ), {"outcome": "failed", "failure_class": "integrity"}),
            # not_pending outcome with resolved_by/at - typical 409 path.
            (dict(
                operation="approve",
                outcome="not_pending",
                request_id="req_1",
                current_status="rejected",
                resolved_by="internal_1",
                resolved_at="2026-05-24T14:29:50+00:00",
            ), {"outcome": "not_pending", "current_status": "rejected",
                "resolved_by": "internal_1"}),
        ],
        ids=["failure_shape", "race_lost_shape"],
    )
    def test_failure_shape(self, kwargs, expected):
        resp = PendingOperationResultDTO(**kwargs)
        for attr, value in expected.items():
            assert getattr(resp, attr) == value, attr

    @pytest.mark.parametrize(
        "kwargs",
        [
            # OperationOutcome Literal: arbitrary strings rejected.
            dict(operation="approve", outcome="banana", request_id="r1"),
            # OperationName Literal: arbitrary strings rejected.
            dict(operation="frobnicate", outcome="executed", request_id="r1"),
        ],
        ids=["invalid_outcome_rejected", "invalid_operation_rejected"],
    )
    def test_invalid_outcome_rejected(self, kwargs):
        with pytest.raises(ValidationError):
            PendingOperationResultDTO(**kwargs)

    def test_construction_from_operation_result_as_dict(self):
        """DTO construction from OperationResult.as_dict() output.

        Verifies the contract: endpoints do PendingOperationResultDTO(**result.as_dict())
        and this works for any OperationResult shape (minimal, productive, failure, race).
        """
        from datetime import datetime, timezone

        from os_organism.M2.flow.operation_result import OperationResult

        result = OperationResult(
            operation="approve",
            outcome="executed",
            request_id="req_1",
            current_status="executed",
            resolved_by="internal_0",
            resolved_at=datetime(2026, 5, 24, 14, 30, tzinfo=timezone.utc),
            details={"bytes_written": 256},
        )
        dto = PendingOperationResultDTO(**result.as_dict())
        assert dto.outcome == "executed"
        assert dto.resolved_by == "internal_0"
        assert dto.details == {"bytes_written": 256}


# ============================================================================
# PendingRejectRequest \u2014 optional body for POST .../reject
# ============================================================================


@pytest.mark.tier_b
class TestPendingRejectRequest:

    def test_with_reason(self):
        body = PendingRejectRequest(reason="Stale draft")
        assert body.reason == "Stale draft"
