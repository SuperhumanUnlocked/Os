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
    SystemPermissionDTO,
    SystemPolicyDTO,
    WorkspaceRootChangePreviewDTO,
    WorkspaceRootChangePreviewResponse,
    WorkspaceRootChangeResponse,
    WorkspaceRootChangeResult,
    session_ttl_text,
)

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.gepetto_proof("s1.ui_dto_response_shape.oracle"),
]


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


def _policy() -> SystemPolicyDTO:
    return SystemPolicyDTO(
        available=True,
        reason=None,
        permissions=[SystemPermissionDTO(
            cluster="observer_control", holder="internal_0", channel="http",
            kinds={"configure_schedule": "auto", "request_scan": "auto"},
        )],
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

    @pytest.mark.parametrize(
        "build, attr",
        [
            # A revoke echoes the pair without a mode.
            (lambda: GrantChangeEcho(cluster="file_access", kind="read"), "mode"),
            # old_root is None on first-time set.
            (lambda: WorkspaceRootChangeResult(**{**_result_payload(), "old_root": None}),
             "old_root"),
            (lambda: WorkspaceRootChangeResult(**{**_result_payload(), "correlation_id": None}),
             "correlation_id"),
            (lambda: GovernanceGrantUpdateResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="read", mode="auto"),
                grants=_GRANTS,
            ), "pending_remaining_manual"),
        ],
        ids=[
            "mode_defaults_to_none",
            "old_root_can_be_none",
            "correlation_id_can_be_none",
            "pending_remaining_defaults_to_none",
        ],
    )
    def test_mode_defaults_to_none(self, build, attr):
        assert getattr(build(), attr) is None

    @pytest.mark.parametrize(
        "build",
        [
            lambda: GrantChangeEcho(cluster="file_access"),
            lambda: GovernanceClientListResponse(
                status="success", clients=[], session_ttl=_TTL, system_policy=_policy()
            ),
            # The UI fills the grant-mode explanation from session_ttl; a
            # response without it is a contract break, not a degraded success.
            lambda: GovernanceClientListResponse(
                status="success", clients=[], grant_vocabulary=_vocabulary(),
                system_policy=_policy(),
            ),
            # BL-194 B0-3: the UI shows the system policy state from this field
            # alone; a response without it is a contract break.
            lambda: GovernanceClientListResponse(
                status="success", clients=[], grant_vocabulary=_vocabulary(), session_ttl=_TTL
            ),
            lambda: GovernanceGrantRevokeResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write"),
                grants={},
            ),
        ],
        ids=[
            "pair_is_required",
            "grant_vocabulary_is_required",
            "session_ttl_is_required",
            "system_policy_is_required",
            "revoked_is_required",
        ],
    )
    def test_pair_is_required(self, build):
        with pytest.raises(ValidationError):
            build()

    @pytest.mark.parametrize(
        "build",
        [
            lambda: GrantChangeEcho(cluster="file_access", kind="read", rogue_field="should_fail"),
            lambda: GrantVocabularyDTO(clusters={}, modes=[], rogue="drift"),
            # Domain-to-DTO drift fence: an unknown field in the result payload raises.
            lambda: WorkspaceRootChangeResult(
                **{**_result_payload(), "new_field_added_later": "drift"}
            ),
            lambda: GovernanceClientListResponse(
                status="success",
                clients=[],
                grant_vocabulary=_vocabulary(),
                session_ttl=_TTL,
                system_policy=_policy(),
                rogue="drift",
            ),
            lambda: GovernanceGrantUpdateResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="read", mode="auto"),
                grants=_GRANTS,
                rogue="drift",
            ),
            lambda: GovernanceGrantRevokeResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write"),
                revoked=False,
                grants={},
                rogue="drift",
            ),
            lambda: WorkspaceRootChangeResponse(
                status="success",
                slot_id="external_1",
                result=WorkspaceRootChangeResult(**_result_payload()),
                rogue="drift",
            ),
            lambda: WorkspaceRootChangePreviewResponse(
                status="success",
                slot_id="external_1",
                preview=_preview_dto(),
                rogue="drift",
            ),
        ],
        ids=[
            "extra_field_rejected",
            "TestGrantVocabularyDTO_extra_field_rejected",
            "TestWorkspaceRootChangeResult_extra_field_rejected",
            "TestGovernanceClientListResponse_extra_field_rejected",
            "TestGovernanceGrantUpdateResponse_extra_field_rejected",
            "TestGovernanceGrantRevokeResponse_extra_field_rejected",
            "TestWorkspaceRootChangeResponse_extra_field_rejected",
            "TestWorkspaceRootChangePreviewResponse_extra_field_rejected",
        ],
    )
    def test_extra_field_rejected(self, build):
        with pytest.raises(ValidationError):
            build()


class TestGrantVocabularyDTO:
    """What can be granted: declared clusters -> kinds, and the modes."""

    def test_construction(self):
        vocab = _vocabulary()
        assert vocab.clusters == {"file_access": ["read", "write"]}
        assert vocab.modes == ["auto", "session", "confirmation"]

    def test_examples_validate(self):
        for example in GrantVocabularyDTO.model_config["json_schema_extra"]["examples"]:
            GrantVocabularyDTO.model_validate(example)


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

    @pytest.mark.parametrize(
        "build",
        [
            # 'success' is the outer envelope value; inner result must reject it.
            lambda: WorkspaceRootChangeResult(**{**_result_payload(), "status": "success"}),
            lambda: GovernanceClientListResponse(
                status="error", clients=[], grant_vocabulary=_vocabulary(),
                session_ttl=_TTL, system_policy=_policy(),
            ),
        ],
        ids=["status_invalid_rejected", "status_must_be_success"],
    )
    def test_status_invalid_rejected(self, build):
        with pytest.raises(ValidationError):
            build()


class TestGovernanceClientListResponse:
    """GET /ops/clients response wrapper. status='success', clients[] of
    GovernanceClientDTO, plus the grant vocabulary."""

    def test_construction_with_clients_list(self):
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1"), _client_dto("external_2")],
            grant_vocabulary=_vocabulary(),
            session_ttl=_TTL, system_policy=_policy(),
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
            session_ttl=_TTL, system_policy=_policy(),
        )
        assert resp.clients == []

    def test_is_bound_serialised_in_dump(self):
        """GovernanceClientDTO.is_bound (computed_field) propagates through the list response in model_dump()."""
        resp = GovernanceClientListResponse(
            status="success",
            clients=[_client_dto("external_1", bound=True), _client_dto("external_3", bound=False)],
            grant_vocabulary=_vocabulary(),
            session_ttl=_TTL, system_policy=_policy(),
        )
        dumped = resp.model_dump()
        assert dumped["clients"][0]["is_bound"] is True
        assert dumped["clients"][1]["is_bound"] is False
        # is_bound is a computed_field, so it surfaces in the DTO's own
        # model_dump() (plain @property would not).
        dto_dumped = resp.clients[0].model_dump()
        assert "is_bound" in dto_dumped, (
            "is_bound missing from model_dump() — computed_field decorator "
            "may have been lost. UI contract broken."
        )
        assert dto_dumped["is_bound"] is True

    def test_session_ttl_serialised_in_dump(self):
        resp = GovernanceClientListResponse(
            status="success", clients=[], grant_vocabulary=_vocabulary(),
            session_ttl=_TTL, system_policy=_policy(),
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

    @pytest.mark.parametrize(
        "build, expected_dump",
        [
            (lambda: GovernanceGrantUpdateResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write", mode="auto"),
                grants=_GRANTS,
                pending_remaining_manual=2,
            ), {
                "status": "success",
                "slot_id": "internal_2",
                "updated": {"cluster": "file_access", "kind": "write", "mode": "auto"},
                "grants": _GRANTS,
                "pending_remaining_manual": 2,
            }),
            # DELETE /ops/clients/{slot_id}/grants/{cluster}/{kind} response wrapper.
            (lambda: GovernanceGrantRevokeResponse(
                status="success",
                slot_id="internal_2",
                updated=GrantChangeEcho(cluster="file_access", kind="write"),
                revoked=True,
                grants={"file_access": {"read": "session"}},
            ), {
                "status": "success",
                "slot_id": "internal_2",
                "updated": {"cluster": "file_access", "kind": "write", "mode": None},
                "revoked": True,
                "grants": {"file_access": {"read": "session"}},
            }),
        ],
        ids=[
            "construction_and_dump_shape",
            "TestGovernanceGrantRevokeResponse_construction_and_dump_shape",
        ],
    )
    def test_construction_and_dump_shape(self, build, expected_dump):
        assert build().model_dump() == expected_dump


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
        # result is a nested object (not flattened): body['result']['status'] / ['correlation_id'].
        dumped = resp.model_dump()
        assert "result" in dumped
        assert isinstance(dumped["result"], dict)
        assert dumped["result"]["status"] == "ok"
        assert dumped["result"]["correlation_id"] == "corr-test-123"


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


class TestSystemPolicyDTO:
    """BL-194 B0-3: the gate's system policy state on GET /ops/clients.
    Fail closed in the shape itself: unavailable names its reason and lists
    no permission; available carries no reason."""

    def test_construction_and_dump(self):
        resp = GovernanceClientListResponse(
            status="success", clients=[], grant_vocabulary=_vocabulary(),
            session_ttl=_TTL, system_policy=_policy(),
        )
        assert resp.model_dump()["system_policy"] == {
            "available": True,
            "reason": None,
            "permissions": [{
                "cluster": "observer_control", "holder": "internal_0", "channel": "http",
                "kinds": {"configure_schedule": "auto", "request_scan": "auto"},
            }],
        }

    def test_examples_validate(self):
        for model in (SystemPermissionDTO, SystemPolicyDTO):
            for example in model.model_config["json_schema_extra"]["examples"]:
                assert model.model_validate(example).model_dump() == example

    def test_unavailable_with_its_reason_and_no_permission(self):
        policy = SystemPolicyDTO(available=False, reason="the store has no code_declared_system_permissions()",
                                 permissions=[])
        assert policy.model_dump() == {"available": False, "permissions": [],
                                       "reason": "the store has no code_declared_system_permissions()"}

    @pytest.mark.parametrize(
        "build",
        [
            lambda: SystemPolicyDTO(available=False, reason="unreadable", permissions=_policy().permissions),
            lambda: SystemPolicyDTO(available=False, reason=None, permissions=[]),
            lambda: SystemPolicyDTO(available=False, reason="", permissions=[]),
            lambda: SystemPolicyDTO(available=True, reason="stray", permissions=[]),
            lambda: SystemPolicyDTO(available=True, permissions=[]),
            lambda: SystemPolicyDTO(available=True, reason=None, permissions=[], rogue="drift"),
            lambda: SystemPermissionDTO(cluster="c", holder="h", channel="http", kinds={}, rogue="drift"),
            lambda: SystemPermissionDTO(cluster="c", holder="h", kinds={"k": "auto"}),
        ],
        ids=[
            "unavailable_lists_no_permission",
            "unavailable_names_its_reason",
            "unavailable_reason_not_empty",
            "available_carries_no_reason",
            "reason_is_required",
            "TestSystemPolicyDTO_extra_field_rejected",
            "TestSystemPermissionDTO_extra_field_rejected",
            "channel_is_required",
        ],
    )
    def test_rejected(self, build):
        with pytest.raises(ValidationError):
            build()
