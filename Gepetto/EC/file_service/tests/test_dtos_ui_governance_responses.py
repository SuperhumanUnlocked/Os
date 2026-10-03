"""Tests for the S1 governance response wrapper DTOs.

The five top-level wrappers are the DTO discipline-hook surface for
the five /ops/clients/* endpoints. The inner helpers (GrantVocabularyDTO,
GrantChangeEcho, WorkspaceRootChangeResult) are not in the hook allowlist
but participate in the wrapper schemas.

extra="forbid" applies to every wrapper and helper: domain-to-DTO drift
(e.g. a new field appearing in apply_workspace_root_change_for_client's
return dict) raises rather than silently dropping or echoing.
"""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from Gepetto.EC.file_service.dtos.ui.governance import (
    GovernanceClientDTO,
    GovernanceClientListResponse,
    GovernanceGrantRevokeResponse,
    GovernanceGrantUpdateResponse,
    GrantChangeEcho,
    GrantVocabularyDTO,
    WorkspaceRootChangePreviewDTO,
    WorkspaceRootChangePreviewResponse,
    WorkspaceRootChangeResponse,
    WorkspaceRootChangeResult,
    session_ttl_text,
)


def _client_dto(client_id: str = "external_1", bound: bool = True) -> GovernanceClientDTO:
    return GovernanceClientDTO(
        client_id=client_id,
        display_name="Claude (MCP)" if bound else None,
        client_type="external",
        visible_in_ui=True,
        grants={"file_access": {"read": "auto", "write": "confirmation"}},
        workspace_root="D:\\Lab" if bound else None,
    )


def _vocabulary() -> GrantVocabularyDTO:
    return GrantVocabularyDTO(
        clusters={"file_access": ["read", "write"]},
        modes=["auto", "session", "confirmation"],
    )


_GRANTS = {"file_access": {"read": "session", "write": "auto"}}

_TTL = "4 hours"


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
    return WorkspaceRootChangePreviewDTO(
        current_root="D:\\Lab",
        proposed_root="D:\\Projects\\Gepetto",
        would_invalidate_active_session=True,
        affected_session_ids=["sess_8f3a2c91"],
        would_invalidate_session_request=False,
        would_invalidate_pending_writes=True,
        affected_pending_request_ids=["req_a1b2c3"],
    )


class TestGrantChangeEcho:
    """Inner echo of one grant change; mode is None on a revoke."""

    def test_construction_with_mode(self):
        echo = GrantChangeEcho(cluster="file_access", kind="write", mode="auto")
        assert echo.model_dump() == {"cluster": "file_access", "kind": "write", "mode": "auto"}

    def test_mode_defaults_to_none(self):
        """A revoke echoes the pair without a mode."""
        echo = GrantChangeEcho(cluster="file_access", kind="read")
        assert echo.mode is None

    def test_pair_is_required(self):
        with pytest.raises(ValidationError):
            GrantChangeEcho(cluster="file_access")

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GrantChangeEcho(cluster="file_access", kind="read", rogue_field="should_fail")


class TestGrantVocabularyDTO:
    """What can be granted: declared clusters -> kinds, and the modes."""

    def test_construction(self):
        vocab = _vocabulary()
        assert vocab.clusters == {"file_access": ["read", "write"]}
        assert vocab.modes == ["auto", "session", "confirmation"]

    def test_examples_validate(self):
        for example in GrantVocabularyDTO.model_config["json_schema_extra"]["examples"]:
            GrantVocabularyDTO.model_validate(example)

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GrantVocabularyDTO(clusters={}, modes=[], rogue="drift")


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


class TestGovernanceClientListResponse:
    """GET /ops/clients response wrapper. status='success', clients[] of
    GovernanceClientDTO, plus the grant vocabulary."""

    def test_construction_with_clients_list(self):
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1"), _client_dto("external_2")],
            grant_vocabulary=_vocabulary(),
            session_ttl=_TTL,
        )
        assert resp.status == "success"
        assert len(resp.clients) == 2
        assert resp.clients[0].client_id == "external_1"
        assert resp.clients[0].grants == {
            "file_access": {"read": "auto", "write": "confirmation"}
        }

    def test_empty_list_accepted(self):
        resp = GovernanceClientListResponse(
            status="success", clients=[], grant_vocabulary=_vocabulary(),
            session_ttl=_TTL,
        )
        assert resp.clients == []

    def test_grant_vocabulary_is_required(self):
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(
                status="success", clients=[], session_ttl=_TTL
            )

    def test_status_must_be_success(self):
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(
                status="error", clients=[], grant_vocabulary=_vocabulary(),
                session_ttl=_TTL,
            )

    def test_is_bound_serialised_in_dump(self):
        """GovernanceClientDTO.is_bound (computed_field) propagates through the list response in model_dump()."""
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1", bound=True), _client_dto("external_3", bound=False)],
            grant_vocabulary=_vocabulary(),
            session_ttl=_TTL,
        )
        dumped = resp.model_dump()
        assert dumped["clients"][0]["is_bound"] is True
        assert dumped["clients"][1]["is_bound"] is False

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(
                status="success",
                clients=[],
                grant_vocabulary=_vocabulary(),
                session_ttl=_TTL,
                rogue="drift",
            )

    def test_session_ttl_is_required(self):
        """The UI fills the grant-mode explanation from it; a response
        without it is a contract break, not a degraded success."""
        with pytest.raises(ValidationError):
            GovernanceClientListResponse(
                status="success", clients=[], grant_vocabulary=_vocabulary()
            )

    def test_session_ttl_serialised_in_dump(self):
        resp = GovernanceClientListResponse(
            status="success", clients=[], grant_vocabulary=_vocabulary(),
            session_ttl=_TTL,
        )
        assert resp.model_dump()["session_ttl"] == "4 hours"


class TestSessionTtlText:
    """Human-readable session validity: whole minutes, largest unit first."""

    @pytest.mark.parametrize(
        ("minutes", "text"),
        [
            (240, "4 hours"),
            (60, "1 hour"),
            (90, "1 hour 30 minutes"),
            (61, "1 hour 1 minute"),
            (45, "45 minutes"),
            (1, "1 minute"),
            (0, "0 minutes"),
        ],
    )
    def test_formatting(self, minutes, text):
        assert session_ttl_text(timedelta(minutes=minutes)) == text

    def test_partial_minute_truncates(self):
        assert session_ttl_text(timedelta(minutes=90, seconds=59)) == "1 hour 30 minutes"


class TestGovernanceGrantUpdateResponse:
    """PUT /ops/clients/{slot_id}/grants response wrapper."""

    def test_construction_and_dump_shape(self):
        resp = GovernanceGrantUpdateResponse(
            status="success",
            slot_id="internal_2",
            updated=GrantChangeEcho(cluster="file_access", kind="write", mode="auto"),
            grants=_GRANTS,
            pending_remaining_manual=2,
        )
        assert resp.model_dump() == {
            "status": "success",
            "slot_id": "internal_2",
            "updated": {"cluster": "file_access", "kind": "write", "mode": "auto"},
            "grants": _GRANTS,
            "pending_remaining_manual": 2,
        }

    def test_pending_remaining_defaults_to_none(self):
        resp = GovernanceGrantUpdateResponse(
            status="success",
            slot_id="internal_2",
            updated=GrantChangeEcho(cluster="file_access", kind="read", mode="auto"),
            grants=_GRANTS,
        )
        assert resp.pending_remaining_manual is None

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceGrantUpdateResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="read", mode="auto"),
                grants=_GRANTS,
                rogue="drift",
            )


class TestGovernanceGrantRevokeResponse:
    """DELETE /ops/clients/{slot_id}/grants/{cluster}/{kind} response wrapper."""

    def test_construction_and_dump_shape(self):
        resp = GovernanceGrantRevokeResponse(
            status="success",
            slot_id="internal_2",
            updated=GrantChangeEcho(cluster="file_access", kind="write"),
            revoked=True,
            grants={"file_access": {"read": "session"}},
        )
        assert resp.model_dump() == {
            "status": "success",
            "slot_id": "internal_2",
            "updated": {"cluster": "file_access", "kind": "write", "mode": None},
            "revoked": True,
            "grants": {"file_access": {"read": "session"}},
        }

    def test_revoked_is_required(self):
        with pytest.raises(ValidationError):
            GovernanceGrantRevokeResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write"),
                grants={},
            )

    def test_extra_field_rejected(self):
        with pytest.raises(ValidationError):
            GovernanceGrantRevokeResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write"),
                revoked=False,
                grants={},
                rogue="drift",
            )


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
