# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Tests \u2014 Pending Response Wrappers (BL-05Y AP-2b-ii)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUiSessionsPendingResponses"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for the four /ops/pending/* response wrapper DTOs and
#   the new PendingRequestDetailDTO item DTO (BL-05Y AP-2b-ii). Field
#   discipline, extra="forbid" enforcement, Literal validation, and
#   Detail-vs-List shape distinction.
# DocID: "bl05y-ap2bii-test-dtos-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.PendingListResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.PendingDetailResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.PendingApproveResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.PendingRejectResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.PendingRequestDetailDTO"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Tests for the S1 pending response wrapper DTOs (BL-05Y AP-2b-ii).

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

from Gepetto.EC.file_service.dtos.ui.sessions import (
    PendingApproveResponse,
    PendingDetailResponse,
    PendingListResponse,
    PendingRejectResponse,
    PendingRequestDTO,
    PendingRequestDetailDTO,
)


# ============================================================================
# Helpers
# ============================================================================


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
        "status": "pending",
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

    def test_construction_from_ist_payload(self):
        dto = PendingRequestDetailDTO(**_detail_payload())
        assert dto.request_id == "req_8f3a2c91"
        assert dto.payload_hash == "sha256:abc123def456"
        assert dto.target_pre_hash == "sha256:000000000000"
        assert dto.payload_bytes == 1024

    def test_target_pre_hash_can_be_none(self):
        """Required-nullable: key must be present, value may be None."""
        payload = _detail_payload()
        payload["target_pre_hash"] = None
        dto = PendingRequestDetailDTO(**payload)
        assert dto.target_pre_hash is None

    def test_target_pre_hash_required(self):
        """Key must be present \u2014 absence is a validation error."""
        payload = _detail_payload()
        del payload["target_pre_hash"]
        with pytest.raises(ValidationError):
            PendingRequestDetailDTO(**payload)

    def test_status_accepts_any_string(self):
        """Domain status from ConfirmationHub is intentionally not narrowed."""
        for status_val in ("pending", "executed", "rejected", "expired"):
            payload = _detail_payload()
            payload["status"] = status_val
            dto = PendingRequestDetailDTO(**payload)
            assert dto.status == status_val

    def test_extra_field_rejected(self):
        """Domain-zu-DTO drift fence."""
        payload = _detail_payload()
        payload["new_field_added_later"] = "drift"
        with pytest.raises(ValidationError):
            PendingRequestDetailDTO(**payload)

    def test_preview_field_rejected(self):
        """Detail form must NOT carry `preview` (List-only field).
        Pin-test against AP-2b-ii Detail-vs-List separation."""
        payload = _detail_payload()
        payload["preview"] = "should not be here"
        with pytest.raises(ValidationError):
            PendingRequestDetailDTO(**payload)


# ============================================================================
# PendingListResponse \u2014 GET /ops/pending
# ============================================================================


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

    def test_status_must_be_success(self):
        with pytest.raises(ValidationError):
            PendingListResponse(status="error", count=0, pending_requests=[])

    def test_count_required(self):
        """`count` is required (not optional). Pin-test against IST drift D-C."""
        with pytest.raises(ValidationError):
            PendingListResponse(status="success", pending_requests=[])

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            PendingListResponse(
                status="success",
                count=0,
                pending_requests=[],
                rogue="drift",
            )


# ============================================================================
# PendingDetailResponse \u2014 GET /ops/pending/{request_id}
# ============================================================================


class TestPendingDetailResponse:

    def test_construction_from_detail_dto(self):
        detail = PendingRequestDetailDTO(**_detail_payload())
        resp = PendingDetailResponse(status="success", request=detail)
        assert resp.request.request_id == "req_8f3a2c91"
        assert resp.request.payload_bytes == 1024

    def test_request_field_carries_detail_shape(self):
        """Pin-test: `request` must serialize with hash + bytes fields."""
        detail = PendingRequestDetailDTO(**_detail_payload())
        resp = PendingDetailResponse(status="success", request=detail)
        dumped = resp.model_dump()
        assert "payload_hash" in dumped["request"]
        assert "target_pre_hash" in dumped["request"]
        assert "payload_bytes" in dumped["request"]
        assert "preview" not in dumped["request"]

    def test_extra_field_rejected(self):
        detail = PendingRequestDetailDTO(**_detail_payload())
        with pytest.raises(ValidationError):
            PendingDetailResponse(status="success", request=detail, rogue="drift")


# ============================================================================
# PendingApproveResponse \u2014 POST .../approve
# ============================================================================


class TestPendingApproveResponse:

    def test_construction(self):
        resp = PendingApproveResponse(
            status="executed",
            request_id="req_8f3a2c91",
            correlation_id="corr-abc123",
            message="Request approved and executed",
        )
        assert resp.status == "executed"
        assert resp.message == "Request approved and executed"

    def test_status_must_be_executed(self):
        """Domain-specific Literal: \"success\" or other values rejected.
        Pin-test against IST drift D-B."""
        with pytest.raises(ValidationError):
            PendingApproveResponse(
                status="success",
                request_id="r1",
                correlation_id="c1",
                message="m",
            )

    def test_all_fields_required(self):
        """No optional fields \u2014 every key must be present."""
        with pytest.raises(ValidationError):
            PendingApproveResponse(status="executed", request_id="r1")

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            PendingApproveResponse(
                status="executed",
                request_id="r1",
                correlation_id="c1",
                message="m",
                rogue="drift",
            )


# ============================================================================
# PendingRejectResponse \u2014 POST .../reject
# ============================================================================


class TestPendingRejectResponse:

    def test_construction(self):
        resp = PendingRejectResponse(
            status="rejected",
            request_id="req_8f3a2c91",
            correlation_id="corr-abc123",
            message="Request rejected and removed",
        )
        assert resp.status == "rejected"
        assert resp.message == "Request rejected and removed"

    def test_status_must_be_rejected(self):
        """Domain-specific Literal: \"success\"/\"executed\" rejected.
        Pin-test against IST drift D-B."""
        with pytest.raises(ValidationError):
            PendingRejectResponse(
                status="executed",
                request_id="r1",
                correlation_id="c1",
                message="m",
            )

    def test_all_fields_required(self):
        with pytest.raises(ValidationError):
            PendingRejectResponse(status="rejected", request_id="r1")

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            PendingRejectResponse(
                status="rejected",
                request_id="r1",
                correlation_id="c1",
                message="m",
                rogue="drift",
            )
