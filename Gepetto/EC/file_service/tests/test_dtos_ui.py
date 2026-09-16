# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUi"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Contract tests for S1 UI DTOs.
#   Covers field presence, type stability, computed-field serialization,
#   and the json_schema_extra examples that the UI consumes as the
#   authoritative shape contract.
# Version: "1.0.0"
# DocID: "test-bl051-ap3-dtos-ui-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
#   - "pip:pydantic"
# ---

"""Contract tests for S1 UI DTOs.

Drift fails the test rather than silently breaking the UI contract.
"""

from typing import get_type_hints

import pytest
from pydantic import ValidationError

from Gepetto.EC.file_service.dtos.ui import (
    ActiveSessionDTO,
    GovernanceClientDTO,
    PendingRequestDTO,
    WorkspaceRootChangePreviewDTO,
)


def _examples(dto_cls) -> list[dict]:
    schema_extra = dto_cls.model_config.get("json_schema_extra", {})
    return schema_extra.get("examples", [])


class TestGovernanceClientDTO:
    """Contract for the curated UI projection of an MK Governance client."""

    EXPECTED_INPUT_FIELDS = {
        "client_id",
        "display_name",
        "client_type",
        "visible_in_ui",
        "read_auto_approve",
        "write_auto_approve",
        "workspace_root",
    }

    def test_input_fields_match_contract(self):
        assert set(GovernanceClientDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_field_types(self):
        hints = get_type_hints(GovernanceClientDTO)
        assert hints["client_id"] is str
        assert hints["client_type"] is str
        assert hints["read_auto_approve"] is bool
        assert hints["write_auto_approve"] is bool
        # display_name and workspace_root are Optional[str]: None must be admissible.
        assert type(None) in hints["display_name"].__args__
        assert type(None) in hints["workspace_root"].__args__

    def test_minimal_construction(self):
        dto = GovernanceClientDTO(
            client_id="external_1",
            display_name="Claude (MCP)",
            client_type="external",
            visible_in_ui=True,
            read_auto_approve=True,
            write_auto_approve=False,
            workspace_root="D:\\Lab",
        )
        assert dto.client_id == "external_1"

    def test_is_bound_true_when_display_name_present(self):
        dto = GovernanceClientDTO(
            client_id="external_1",
            display_name="Claude (MCP)",
            client_type="external",
            visible_in_ui=True,
            read_auto_approve=True,
            write_auto_approve=False,
            workspace_root="D:\\Lab",
        )
        assert dto.is_bound is True

    def test_is_bound_false_when_display_name_none(self):
        dto = GovernanceClientDTO(
            client_id="external_3",
            display_name=None,
            client_type="external",
            visible_in_ui=True,
            read_auto_approve=False,
            write_auto_approve=False,
            workspace_root=None,
        )
        assert dto.is_bound is False

    def test_is_bound_appears_in_model_dump(self):
        """is_bound is a computed_field, so it surfaces in model_dump() (plain @property would not)."""
        dto = GovernanceClientDTO(
            client_id="external_1",
            display_name="Claude (MCP)",
            client_type="external",
            visible_in_ui=True,
            read_auto_approve=True,
            write_auto_approve=False,
            workspace_root="D:\\Lab",
        )
        dumped = dto.model_dump()
        assert "is_bound" in dumped, (
            "is_bound missing from model_dump() — computed_field decorator "
            "may have been lost. UI contract broken."
        )
        assert dumped["is_bound"] is True

    def test_is_bound_appears_in_model_dump_json(self):
        """JSON serialization variant of the same contract assertion."""
        dto = GovernanceClientDTO(
            client_id="external_3",
            display_name=None,
            client_type="external",
            visible_in_ui=True,
            read_auto_approve=False,
            write_auto_approve=False,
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
            read_auto_approve=True,
            write_auto_approve=False,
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
                read_auto_approve=False,
                write_auto_approve=False,
                workspace_root=None,
            )
            assert dto.visible_in_ui is visible, slot
            assert dto.is_bound is expected_bound, slot

    def test_examples_validate_against_schema(self):
        """All json_schema_extra examples round-trip through model_validate."""
        examples = _examples(GovernanceClientDTO)
        assert len(examples) >= 1, "DTO must ship at least one example"
        for example in examples:
            # is_bound is computed, not input: strip before re-validating.
            input_only = {k: v for k, v in example.items() if k != "is_bound"}
            dto = GovernanceClientDTO.model_validate(input_only)
            assert dto.is_bound == example["is_bound"], (
                f"Example claims is_bound={example['is_bound']} but the "
                f"derived value is {dto.is_bound} — example is inconsistent."
            )


class TestWorkspaceRootChangePreviewDTO:
    """Contract for the workspace-root preview response."""

    EXPECTED_FIELDS = {
        "current_root",
        "proposed_root",
        "would_invalidate_active_session",
        "affected_session_ids",
        "would_invalidate_session_request",
        "would_invalidate_pending_writes",
        "affected_pending_request_ids",
    }

    def test_fields_match_contract(self):
        assert set(WorkspaceRootChangePreviewDTO.model_fields.keys()) == self.EXPECTED_FIELDS

    def test_field_types(self):
        hints = get_type_hints(WorkspaceRootChangePreviewDTO)
        assert hints["proposed_root"] is str
        assert hints["would_invalidate_active_session"] is bool
        assert hints["would_invalidate_session_request"] is bool
        assert hints["would_invalidate_pending_writes"] is bool
        # current_root is Optional[str]
        assert type(None) in hints["current_root"].__args__
        for list_field in ("affected_session_ids", "affected_pending_request_ids"):
            origin = getattr(hints[list_field], "__origin__", None)
            assert origin is list, f"{list_field} must be List[str]"

    def test_construction_no_change(self):
        """Identity preview: current == proposed, nothing affected."""
        dto = WorkspaceRootChangePreviewDTO(
            current_root="D:\\Lab",
            proposed_root="D:\\Lab",
            would_invalidate_active_session=False,
            affected_session_ids=[],
            would_invalidate_session_request=False,
            would_invalidate_pending_writes=False,
            affected_pending_request_ids=[],
        )
        assert dto.would_invalidate_active_session is False
        assert dto.affected_session_ids == []
        assert dto.would_invalidate_session_request is False
        assert dto.would_invalidate_pending_writes is False
        assert dto.affected_pending_request_ids == []

    def test_construction_with_invalidation(self):
        dto = WorkspaceRootChangePreviewDTO(
            current_root="D:\\Lab",
            proposed_root="D:\\Projects\\Gepetto",
            would_invalidate_active_session=True,
            affected_session_ids=["sess_a", "sess_b"],
            would_invalidate_session_request=True,
            would_invalidate_pending_writes=True,
            affected_pending_request_ids=["req_x", "req_y", "req_z"],
        )
        assert dto.would_invalidate_active_session is True
        assert dto.affected_session_ids == ["sess_a", "sess_b"]
        assert dto.would_invalidate_session_request is True
        assert dto.would_invalidate_pending_writes is True
        assert dto.affected_pending_request_ids == ["req_x", "req_y", "req_z"]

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

    def test_examples_validate_against_schema(self):
        examples = _examples(WorkspaceRootChangePreviewDTO)
        assert len(examples) >= 1
        for example in examples:
            WorkspaceRootChangePreviewDTO.model_validate(example)


class TestPendingRequestDTO:
    """Pending-write-request UI projection. Source: ``ConfirmationHub.get_pending_requests`` (Gepetto/M2/flow/confirmation_hub.py)."""

    # Migrated ONCE at BL-084 AP-3 (WO-3-B), for two reasons that arrived
    # together and had to land in one edit:
    #   Move   `path` still holds the target of a single-path action and the
    #          SOURCE of a Move; destination_path / overwrite /
    #          destination_was_present carry the second endpoint, and an
    #          operator cannot approve a Move without seeing them.
    #   AP-2   `preview_truncated` existed but reached only the requester, so
    #          the operator was shown a possibly-cut preview with nothing
    #          saying so.
    # All four are Optional and default to None, so every existing producer
    # and every stored row from before the change stays valid.
    EXPECTED_FIELDS = {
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

    def test_fields_match_contract(self):
        assert set(PendingRequestDTO.model_fields.keys()) == self.EXPECTED_FIELDS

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

    def test_every_declared_example_validates(self):
        """The schema examples are what an API consumer reads first; a Move
        example that did not validate would document a shape nothing serves."""
        for example in PendingRequestDTO.model_config["json_schema_extra"]["examples"]:
            PendingRequestDTO.model_validate(example)

    def test_field_types(self):
        hints = get_type_hints(PendingRequestDTO)
        for required_str in (
            "request_id", "status", "client_id", "action", "path",
            "created_at", "expires_at",
        ):
            assert hints[required_str] is str, f"{required_str} must be str"
        # preview is Optional[str]
        assert type(None) in hints["preview"].__args__

    def test_construction_with_preview(self):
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
        assert dto.preview == "# Draft"

    def test_construction_without_preview(self):
        """Delete actions carry no payload preview."""
        dto = PendingRequestDTO(
            request_id="req_xyz789",
            status="pending",
            client_id="external_2",
            action="delete",
            path="workspace/old/obsolete.txt",
            created_at="2026-05-03T14:25:03.119000+00:00",
            expires_at="2026-05-03T14:35:03.119000+00:00",
            preview=None,
        )
        assert dto.preview is None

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

    def test_examples_validate_against_schema(self):
        examples = _examples(PendingRequestDTO)
        assert len(examples) >= 1
        for example in examples:
            PendingRequestDTO.model_validate(example)


class TestActiveSessionDTO:
    """Active-session UI projection. Source: ``SessionData.to_dict`` (Gepetto/M2/identity/stores/session_store.py)."""

    EXPECTED_FIELDS = {
        "session_id",
        "client_id",
        "workspace_root_revision",
        "started_at",
        "last_activity",
        "expires_at",
    }

    def test_fields_match_contract(self):
        assert set(ActiveSessionDTO.model_fields.keys()) == self.EXPECTED_FIELDS

    def test_field_types(self):
        hints = get_type_hints(ActiveSessionDTO)
        assert hints["session_id"] is str
        assert hints["client_id"] is str
        assert hints["workspace_root_revision"] is int
        assert hints["started_at"] is str
        assert hints["last_activity"] is str
        assert hints["expires_at"] is str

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

    def test_examples_validate_against_schema(self):
        examples = _examples(ActiveSessionDTO)
        assert len(examples) >= 1
        for example in examples:
            ActiveSessionDTO.model_validate(example)
