# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Tests \u2014 Governance Response Wrappers"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUiGovernanceResponses"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for the four /ops/clients/* response wrapper DTOs and
#   their two inner helper DTOs. Field discipline,
#   extra="forbid" enforcement, Literal validation, and is_bound
#   propagation through GovernanceClientListResponse.
# DocID: "bl05y-ap2bi-test-dtos-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Dtos.Ui.Governance.GovernanceClientListResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Governance.GovernanceClientUpdateResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Governance.WorkspaceRootChangeResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Governance.WorkspaceRootChangePreviewResponse"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Tests for the S1 governance response wrapper DTOs.

The four top-level wrappers are the DTO discipline-hook surface for
the four /ops/clients/* endpoints. The two inner helpers
(GovernanceClientUpdateEcho, WorkspaceRootChangeResult) are not in the
hook allowlist but participate in the wrapper schemas.

extra="forbid" applies to all six DTOs: domain-to-DTO drift (e.g. a
new field appearing in apply_workspace_root_change_for_client's return
dict) raises rather than silently dropping or echoing.
"""

import pytest
from pydantic import ValidationError

from Gepetto.EC.file_service.dtos.ui.governance import (
    GovernanceClientDTO,
    GovernanceClientListResponse,
    GovernanceClientUpdateEcho,
    GovernanceClientUpdateResponse,
    WorkspaceRootChangePreviewDTO,
    WorkspaceRootChangePreviewResponse,
    WorkspaceRootChangeResponse,
    WorkspaceRootChangeResult,
)


# ============================================================================
# Helpers
# ============================================================================


def _client_dto(client_id: str = "external_1", bound: bool = True) -> GovernanceClientDTO:
    """Build a representative GovernanceClientDTO for use in list wrappers."""
    return GovernanceClientDTO(
        client_id=client_id,
        display_name="Claude (MCP)" if bound else None,
        client_type="external",
        visible_in_ui=True,
        read_auto_approve=True,
        write_auto_approve=False,
        workspace_root="D:\\Lab" if bound else None,
    )


def _result_payload() -> dict:
    """IST-shape of apply_workspace_root_change_for_client's return dict."""
    return {
        "status": "ok",
        "slot_id": "external_1",
        "old_root": "D:\\Lab",
        "new_root": "D:\\Projects\\Gepetto",
        "pending_writes_rejected": 2,
        "session_requests_cleared": 1,
        "sessions_revoked": 1,
        "correlation_id": "corr-test-123",
    }


def _preview_dto() -> WorkspaceRootChangePreviewDTO:
    """Representative preview DTO."""
    return WorkspaceRootChangePreviewDTO(
        current_root="D:\\Lab",
        proposed_root="D:\\Projects\\Gepetto",
        would_invalidate_active_session=True,
        affected_session_ids=["sess_8f3a2c91"],
        would_invalidate_session_request=False,
        would_invalidate_pending_writes=True,
        affected_pending_request_ids=["req_a1b2c3"],
    )


# ============================================================================
# GovernanceClientUpdateEcho \u2014 inner helper
# ============================================================================


class TestGovernanceClientUpdateEcho:
    """Inner echo DTO returned by PUT /ops/clients/{slot_id}; both fields default to None."""

    def test_construction_with_both_fields(self):
        echo = GovernanceClientUpdateEcho(
            read_auto_approve=True,
            write_auto_approve=False,
        )
        assert echo.read_auto_approve is True
        assert echo.write_auto_approve is False

    def test_construction_empty_defaults_to_none(self):
        """Both fields default to None; the endpoint enforces at-least-one upstream."""
        echo = GovernanceClientUpdateEcho()
        assert echo.read_auto_approve is None
        assert echo.write_auto_approve is None

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceClientUpdateEcho(
                read_auto_approve=True,
                rogue_field="should_fail",
            )


# ============================================================================
# WorkspaceRootChangeResult \u2014 inner helper
# ============================================================================


class TestWorkspaceRootChangeResult:
    """Inner result DTO from apply_workspace_root_change_for_client; 8-field payload."""

    def test_construction_from_ist_payload(self):
        """The 8-field payload from AccessService maps 1:1."""
        result = WorkspaceRootChangeResult(**_result_payload())
        assert result.status == "ok"
        assert result.slot_id == "external_1"
        assert result.pending_writes_rejected == 2
        assert result.correlation_id == "corr-test-123"

    def test_status_noop_accepted(self):
        payload = _result_payload()
        payload["status"] = "noop"
        result = WorkspaceRootChangeResult(**payload)
        assert result.status == "noop"

    def test_status_invalid_rejected(self):
        payload = _result_payload()
        # 'success' is the outer envelope value; inner result must reject it.
        payload["status"] = "success"
        with pytest.raises(ValidationError):
            WorkspaceRootChangeResult(**payload)

    def test_old_root_can_be_none(self):
        """old_root is None on first-time set."""
        payload = _result_payload()
        payload["old_root"] = None
        result = WorkspaceRootChangeResult(**payload)
        assert result.old_root is None

    def test_correlation_id_can_be_none(self):
        payload = _result_payload()
        payload["correlation_id"] = None
        result = WorkspaceRootChangeResult(**payload)
        assert result.correlation_id is None

    def test_extra_field_rejected(self):
        """Domain-to-DTO drift fence: an unknown field in the result payload raises."""
        payload = _result_payload()
        payload["new_field_added_later"] = "drift"
        with pytest.raises(ValidationError):
            WorkspaceRootChangeResult(**payload)


# ============================================================================
# GovernanceClientListResponse \u2014 GET /ops/clients
# ============================================================================


class TestGovernanceClientListResponse:
    """GET /ops/clients response wrapper. status='success', clients[] of GovernanceClientDTO."""

    def test_construction_with_clients_list(self):
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1"), _client_dto("external_2")],
        )
        assert resp.status == "success"
        assert len(resp.clients) == 2
        assert resp.clients[0].client_id == "external_1"

    def test_empty_list_accepted(self):
        resp = GovernanceClientListResponse(status="success", clients=[])
        assert resp.clients == []

    def test_status_must_be_success(self):
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(status="error", clients=[])

    def test_is_bound_serialised_in_dump(self):
        """GovernanceClientDTO.is_bound (computed_field) propagates through the list response in model_dump()."""
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1", bound=True), _client_dto("external_3", bound=False)],
        )
        dumped = resp.model_dump()
        assert dumped["clients"][0]["is_bound"] is True
        assert dumped["clients"][1]["is_bound"] is False

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(
                status="success",
                clients=[],
                rogue="drift",
            )


# ============================================================================
# GovernanceClientUpdateResponse \u2014 PUT /ops/clients/{slot_id}
# ============================================================================


class TestGovernanceClientUpdateResponse:
    """PUT /ops/clients/{slot_id} response wrapper. Carries the inner UpdateEcho."""

    def test_construction_with_echo(self):
        resp = GovernanceClientUpdateResponse(
            status="success",
            slot_id="internal_2",
            updated=GovernanceClientUpdateEcho(
                read_auto_approve=True,
                write_auto_approve=True,
            ),
        )
        assert resp.slot_id == "internal_2"
        assert resp.updated.read_auto_approve is True

    def test_updated_dict_shape_in_dump(self):
        """updated serializes as the {read_auto_approve, write_auto_approve} dict (HTTP body shape)."""
        resp = GovernanceClientUpdateResponse(
            status="success",
            slot_id="internal_2",
            updated=GovernanceClientUpdateEcho(
                read_auto_approve=True,
                write_auto_approve=True,
            ),
        )
        dumped = resp.model_dump()
        assert dumped["updated"] == {
            "read_auto_approve": True,
            "write_auto_approve": True,
        }

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceClientUpdateResponse(
                status="success",
                slot_id="internal_2",
                updated=GovernanceClientUpdateEcho(read_auto_approve=True),
                rogue="drift",
            )


# ============================================================================
# WorkspaceRootChangeResponse \u2014 PUT .../workspace_root
# ============================================================================


class TestWorkspaceRootChangeResponse:
    """PUT /ops/clients/{slot_id}/workspace_root response wrapper. Nested WorkspaceRootChangeResult."""

    def test_construction_from_result_payload(self):
        resp = WorkspaceRootChangeResponse(
            status="success",
            slot_id="external_1",
            result=WorkspaceRootChangeResult(**_result_payload()),
        )
        assert resp.slot_id == "external_1"
        assert resp.result.status == "ok"
        assert resp.result.correlation_id == "corr-test-123"

    def test_result_field_is_nested_object(self):
        """result is a nested object (not flattened): body['result']['status'] / ['correlation_id']."""
        resp = WorkspaceRootChangeResponse(
            status="success",
            slot_id="external_1",
            result=WorkspaceRootChangeResult(**_result_payload()),
        )
        dumped = resp.model_dump()
        assert "result" in dumped
        assert isinstance(dumped["result"], dict)
        assert dumped["result"]["status"] == "ok"
        assert dumped["result"]["correlation_id"] == "corr-test-123"

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            WorkspaceRootChangeResponse(
                status="success",
                slot_id="external_1",
                result=WorkspaceRootChangeResult(**_result_payload()),
                rogue="drift",
            )


# ============================================================================
# WorkspaceRootChangePreviewResponse \u2014 POST .../workspace_root/preview
# ============================================================================


class TestWorkspaceRootChangePreviewResponse:
    """POST /ops/clients/{slot_id}/workspace_root/preview response wrapper. Nested 7-field preview."""

    def test_construction_from_preview_dto(self):
        resp = WorkspaceRootChangePreviewResponse(
            status="success",
            slot_id="external_1",
            preview=_preview_dto(),
        )
        assert resp.slot_id == "external_1"
        assert resp.preview.proposed_root == "D:\\Projects\\Gepetto"

    def test_preview_field_is_nested_object_with_seven_fields(self):
        """preview is the nested 7-field DTO: all expected keys present in model_dump()."""
        resp = WorkspaceRootChangePreviewResponse(
            status="success",
            slot_id="external_1",
            preview=_preview_dto(),
        )
        dumped = resp.model_dump()
        assert "preview" in dumped
        for key in (
            "current_root",
            "proposed_root",
            "would_invalidate_active_session",
            "affected_session_ids",
            "would_invalidate_session_request",
            "would_invalidate_pending_writes",
            "affected_pending_request_ids",
        ):
            assert key in dumped["preview"], f"Missing preview field: {key}"

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            WorkspaceRootChangePreviewResponse(
                status="success",
                slot_id="external_1",
                preview=_preview_dto(),
                rogue="drift",
            )
