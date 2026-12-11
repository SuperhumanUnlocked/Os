"""Contract tests for S1 UI DTOs.

Drift fails the test rather than silently breaking the UI contract.
"""

from typing import Dict, get_type_hints

import pytest
from pydantic import ValidationError

from os_organism.EC.file_service.dtos.ui import (
    ActiveSessionDTO,
    GovernanceClientDTO,
    PendingRequestDTO,
    WorkspaceRootChangePreviewDTO,
)

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("s1.ui_dto_response_shape.oracle"),
    pytest.mark.os_organism_proof("cross.ui_dto_discipline.wiring.file_service"),
    pytest.mark.os_organism_proof("cross.ui_endpoint_dto_discipline.wiring.file_service"),
]


def _examples(dto_cls) -> list[dict]:
    schema_extra = dto_cls.model_config.get("json_schema_extra", {})
    return schema_extra.get("examples", [])


def _declared_examples(dto_cls) -> list[dict]:
    """Direct read of the declared examples (KeyError if none are declared)."""
    return dto_cls.model_config["json_schema_extra"]["examples"]


_GOVERNANCE_CLIENT_INPUT_FIELDS = {
    "client_id",
    "display_name",
    "client_type",
    "visible_in_ui",
    "grants",
    "workspace_root",
}

_WORKSPACE_ROOT_PREVIEW_FIELDS = {
    "current_root",
    "proposed_root",
    "would_invalidate_active_session",
    "affected_session_ids",
    "would_invalidate_session_request",
    "would_invalidate_pending_writes",
    "affected_pending_request_ids",
}

# PendingRequestDTO fields. Migrated ONCE at BL-084 AP-3 (WO-3-B), for two
# reasons that arrived together and had to land in one edit:
#   Move   `path` still holds the target of a single-path action and the
#          SOURCE of a Move; destination_path / overwrite /
#          destination_was_present carry the second endpoint, and an
#          operator cannot approve a Move without seeing them.
#   AP-2   `preview_truncated` existed but reached only the requester, so
#          the operator was shown a possibly-cut preview with nothing
#          saying so.
# All four are Optional and default to None, so every existing producer
# and every stored row from before the change stays valid.
_PENDING_REQUEST_FIELDS = {
    "request_id",
    "status",
    "client_id",
    "action",
    "path",
    "created_at",
    "expires_at",
    "preview",
    "preview_truncated",
    "destination_path",
    "overwrite",
    "destination_was_present",
}

_ACTIVE_SESSION_FIELDS = {
    "session_id",
    "client_id",
    "workspace_root_revision",
    "started_at",
    "last_activity",
    "expires_at",
}


def _types_governance_client(hints):
    assert hints["client_id"] is str
    assert hints["client_type"] is str
    assert hints["grants"] == Dict[str, Dict[str, str]]
    # display_name and workspace_root are Optional[str]: None must be admissible.
    assert type(None) in hints["display_name"].__args__
    assert type(None) in hints["workspace_root"].__args__


def _types_workspace_root_preview(hints):
    assert hints["proposed_root"] is str
    assert hints["would_invalidate_active_session"] is bool
    assert hints["would_invalidate_session_request"] is bool
    assert hints["would_invalidate_pending_writes"] is bool
    # current_root is Optional[str]
    assert type(None) in hints["current_root"].__args__
    for list_field in ("affected_session_ids", "affected_pending_request_ids"):
        origin = getattr(hints[list_field], "__origin__", None)
        assert origin is list, f"{list_field} must be List[str]"


def _types_pending_request(hints):
    for required_str in (
        "request_id", "status", "client_id", "action", "path",
        "created_at", "expires_at",
    ):
        assert hints[required_str] is str, f"{required_str} must be str"
    # preview is Optional[str]
    assert type(None) in hints["preview"].__args__


def _types_active_session(hints):
    assert hints["session_id"] is str
    assert hints["client_id"] is str
    assert hints["workspace_root_revision"] is int
    assert hints["started_at"] is str
    assert hints["last_activity"] is str
    assert hints["expires_at"] is str


class TestGovernanceClientDTO:
    """Contract for the curated UI projection of an MK Governance client."""

    @pytest.mark.parametrize(
        "dto_cls, expected_fields",
        [
            (GovernanceClientDTO, _GOVERNANCE_CLIENT_INPUT_FIELDS),
            (WorkspaceRootChangePreviewDTO, _WORKSPACE_ROOT_PREVIEW_FIELDS),
            (PendingRequestDTO, _PENDING_REQUEST_FIELDS),
            (ActiveSessionDTO, _ACTIVE_SESSION_FIELDS),
        ],
        ids=[
            "input_fields_match_contract",
            "TestWorkspaceRootChangePreviewDTO_fields_match_contract",
            "TestPendingRequestDTO_fields_match_contract",
            "TestActiveSessionDTO_fields_match_contract",
        ],
    )
    def test_input_fields_match_contract(self, dto_cls, expected_fields):
        assert set(dto_cls.model_fields.keys()) == expected_fields

    @pytest.mark.parametrize(
        "dto_cls, check",
        [
            (GovernanceClientDTO, _types_governance_client),
            (WorkspaceRootChangePreviewDTO, _types_workspace_root_preview),
            (PendingRequestDTO, _types_pending_request),
            (ActiveSessionDTO, _types_active_session),
        ],
        ids=[
            "field_types",
            "TestWorkspaceRootChangePreviewDTO_field_types",
            "TestPendingRequestDTO_field_types",
            "TestActiveSessionDTO_field_types",
        ],
    )
    def test_field_types(self, dto_cls, check):
        check(get_type_hints(dto_cls))

    def test_minimal_construction(self):
        dto = GovernanceClientDTO(
            client_id="external_1",
            display_name="Claude (MCP)",
            client_type="external",
            visible_in_ui=True,
            grants={"file_access": {"read": "auto", "write": "confirmation"}},
            workspace_root="D:\\Lab",
        )
        assert dto.client_id == "external_1"
        assert dto.is_bound is True

    def test_is_bound_false_when_display_name_none(self):
        dto = GovernanceClientDTO(
            client_id="external_3",
            display_name=None,
            client_type="external",
            visible_in_ui=True,
            grants={"file_access": {"read": "session", "write": "confirmation"}},
            workspace_root=None,
        )
        assert dto.is_bound is False

    def test_is_bound_appears_in_model_dump_json(self):
        """JSON serialization variant of the same contract assertion."""
        dto = GovernanceClientDTO(
            client_id="external_3",
            display_name=None,
            client_type="external",
            visible_in_ui=True,
            grants={"file_access": {"read": "session", "write": "confirmation"}},
            workspace_root=None,
        )
        json_str = dto.model_dump_json()
        assert "is_bound" in json_str
        assert "false" in json_str

    def test_visible_in_ui_appears_in_model_dump(self):
        """visible_in_ui surfaces in model_dump(); UI panel filters hidden slots.

        Hidden slots include system clients (e.g. internal_0 Gepetto UI) and
        inactive placeholders. is_bound is orthogonal: a hidden slot may still
        carry a display_name.
        """
        dto = GovernanceClientDTO(
            client_id="internal_0",
            display_name="Gepetto UI",
            client_type="internal",
            visible_in_ui=False,
            grants={"file_access": {"read": "auto", "write": "confirmation"}},
            workspace_root="D:\\Lab",
        )
        dumped = dto.model_dump()
        assert "visible_in_ui" in dumped
        assert dumped["visible_in_ui"] is False
        assert dumped["is_bound"] is True

    def test_visible_in_ui_orthogonal_to_is_bound(self):
        """visible_in_ui and is_bound are independent flags.

        Four corners of the matrix:
          (bound,   visible)   → operator-configurable client
          (bound,   hidden)    → system client / placeholder
          (unbound, visible)   → adoptable empty slot
          (unbound, hidden)    → reserved slot, not adoptable via UI
        """
        cases = [
            ("external_1", "Claude", True,  True),
            ("internal_0", "Gepetto UI", False, True),
            ("external_3", None, True,  False),
            ("internal_3", None, False, False),
        ]
        for slot, name, visible, expected_bound in cases:
            dto = GovernanceClientDTO(
                client_id=slot,
                display_name=name,
                client_type="external" if slot.startswith("external") else "internal",
                visible_in_ui=visible,
                grants={"file_access": {"read": "session", "write": "confirmation"}},
                workspace_root=None,
            )
            assert dto.visible_in_ui is visible, slot
            assert dto.is_bound is expected_bound, slot

    @pytest.mark.parametrize(
        "dto_cls, get_examples, require_nonempty, strip_is_bound",
        [
            (GovernanceClientDTO, _examples, True, True),
            (WorkspaceRootChangePreviewDTO, _examples, True, False),
            (PendingRequestDTO, _declared_examples, False, False),
            (PendingRequestDTO, _examples, True, False),
            (ActiveSessionDTO, _examples, True, False),
        ],
        ids=[
            "examples_validate_against_schema",
            "TestWorkspaceRootChangePreviewDTO_examples_validate_against_schema",
            "TestPendingRequestDTO_every_declared_example_validates",
            "TestPendingRequestDTO_examples_validate_against_schema",
            "TestActiveSessionDTO_examples_validate_against_schema",
        ],
    )
    def test_examples_validate_against_schema(
        self, dto_cls, get_examples, require_nonempty, strip_is_bound,
    ):
        """All json_schema_extra examples round-trip through model_validate.

        (PendingRequestDTO: the schema examples are what an API consumer reads
        first; a Move example that did not validate would document a shape
        nothing serves.)"""
        examples = get_examples(dto_cls)
        if require_nonempty:
            assert len(examples) >= 1, "DTO must ship at least one example"
        for example in examples:
            if not strip_is_bound:
                dto_cls.model_validate(example)
                continue
            # is_bound is computed, not input: strip before re-validating.
            input_only = {k: v for k, v in example.items() if k != "is_bound"}
            dto = dto_cls.model_validate(input_only)
            assert dto.is_bound == example["is_bound"], (
                f"Example claims is_bound={example['is_bound']} but the "
                f"derived value is {dto.is_bound} — example is inconsistent."
            )


class TestWorkspaceRootChangePreviewDTO:
    """Contract for the workspace-root preview response."""

    @pytest.mark.parametrize(
        "fields",
        [
            # Identity preview: current == proposed, nothing affected.
            dict(
                current_root="D:\\Lab",
                proposed_root="D:\\Lab",
                would_invalidate_active_session=False,
                affected_session_ids=[],
                would_invalidate_session_request=False,
                would_invalidate_pending_writes=False,
                affected_pending_request_ids=[],
            ),
            dict(
                current_root="D:\\Lab",
                proposed_root="D:\\Projects\\os_organism",
                would_invalidate_active_session=True,
                affected_session_ids=["sess_a", "sess_b"],
                would_invalidate_session_request=True,
                would_invalidate_pending_writes=True,
                affected_pending_request_ids=["req_x", "req_y", "req_z"],
            ),
        ],
        ids=["construction_no_change", "construction_with_invalidation"],
    )
    def test_construction_no_change(self, fields):
        dto = WorkspaceRootChangePreviewDTO(**fields)
        assert dto.would_invalidate_active_session is fields["would_invalidate_active_session"]
        assert dto.affected_session_ids == fields["affected_session_ids"]
        assert dto.would_invalidate_session_request is fields["would_invalidate_session_request"]
        assert dto.would_invalidate_pending_writes is fields["would_invalidate_pending_writes"]
        assert dto.affected_pending_request_ids == fields["affected_pending_request_ids"]

    def test_pending_writes_flag_independent_of_pending_list(self):
        """Flag and list are independent inputs; the DTO trusts the caller for consistency.

        The boolean is not a computed field. Apply-side enforces consistency;
        this test pins that the DTO itself does not silently derive one from the other.
        """
        # DTO structurally accepts an inconsistent (flag=True, list=[]) combination.
        dto = WorkspaceRootChangePreviewDTO(
            current_root="D:\\Lab",
            proposed_root="D:\\Other",
            would_invalidate_active_session=False,
            affected_session_ids=[],
            would_invalidate_session_request=False,
            would_invalidate_pending_writes=True,
            affected_pending_request_ids=[],
        )
        assert dto.would_invalidate_pending_writes is True
        assert dto.affected_pending_request_ids == []


class TestPendingRequestDTO:
    """Pending-write-request UI projection. Source: ``ConfirmationHub.get_pending_requests`` (os_organism/M2/flow/confirmation_hub.py)."""

    def test_a_single_path_request_needs_none_of_the_move_fields(self):
        """The migration must not make every existing producer say "not a
        move" out loud: omitting them is how a write says it."""
        dto = PendingRequestDTO(
            request_id="req_abc123",
            status="pending",
            client_id="external_1",
            action="write",
            path="workspace/notes/draft.md",
            created_at="2026-05-03T14:22:11.482000+00:00",
            expires_at="2026-05-03T14:32:11.482000+00:00",
            preview="# Draft",
        )
        assert dto.destination_path is None
        assert dto.overwrite is None
        assert dto.destination_was_present is None
        assert dto.preview_truncated is None

    def test_a_move_carries_both_endpoints_and_the_replace_intent(self):
        dto = PendingRequestDTO(
            request_id="req_move01",
            status="pending",
            client_id="external_1",
            action="move",
            path="workspace/notes/draft.md",
            created_at="2026-05-03T14:22:11.482000+00:00",
            expires_at="2026-05-03T14:32:11.482000+00:00",
            preview=None,
            destination_path="workspace/notes/final.md",
            overwrite=True,
            destination_was_present=True,
        )
        assert dto.path == "workspace/notes/draft.md"
        assert dto.destination_path == "workspace/notes/final.md"
        assert dto.destination_was_present is True

    @pytest.mark.parametrize(
        "fields",
        [
            dict(
                request_id="req_abc123",
                status="pending",
                client_id="external_1",
                action="write",
                path="workspace/notes/draft.md",
                created_at="2026-05-03T14:22:11.482000+00:00",
                expires_at="2026-05-03T14:32:11.482000+00:00",
                preview="# Draft",
            ),
            # Delete actions carry no payload preview.
            dict(
                request_id="req_xyz789",
                status="pending",
                client_id="external_2",
                action="delete",
                path="workspace/old/obsolete.txt",
                created_at="2026-05-03T14:25:03.119000+00:00",
                expires_at="2026-05-03T14:35:03.119000+00:00",
                preview=None,
            ),
        ],
        ids=["construction_with_preview", "construction_without_preview"],
    )
    def test_construction_with_preview(self, fields):
        dto = PendingRequestDTO(**fields)
        if fields["preview"] is None:
            assert dto.preview is None
        else:
            assert dto.preview == fields["preview"]

    def test_missing_required_field_raises(self):
        with pytest.raises(ValidationError):
            PendingRequestDTO(
                request_id="req_abc123",
                status="pending",
                action="write",
                path="workspace/notes/draft.md",
                created_at="2026-05-03T14:22:11.482000+00:00",
                expires_at="2026-05-03T14:32:11.482000+00:00",
                preview=None,
            )


class TestActiveSessionDTO:
    """Active-session UI projection. Source: ``SessionData.to_dict`` (os_organism/M2/identity/stores/session_store.py)."""

    def test_construction(self):
        dto = ActiveSessionDTO(
            session_id="sess_abc123",
            client_id="external_1",
            workspace_root_revision=7,
            started_at="2026-05-03T13:18:42.001000+00:00",
            last_activity="2026-05-03T14:22:11.482000+00:00",
            expires_at="2026-05-03T15:18:42.001000+00:00",
        )
        assert dto.workspace_root_revision == 7

    def test_revision_must_be_int(self):
        """workspace_root_revision is an int; strings raise ValidationError."""
        with pytest.raises(ValidationError):
            ActiveSessionDTO(
                session_id="sess_abc123",
                client_id="external_1",
                workspace_root_revision="seven",  # type: ignore[arg-type]
                started_at="2026-05-03T13:18:42.001000+00:00",
                last_activity="2026-05-03T14:22:11.482000+00:00",
                expires_at="2026-05-03T15:18:42.001000+00:00",
            )
