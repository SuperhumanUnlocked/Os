# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Contract Tests (BL-051 AP-3)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUi"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for S1 UI DTOs introduced in BL-051 AP-3.
#   Covers field presence, type stability, computed-field serialization,
#   and the json_schema_extra examples that the UI consumes as the
#   authoritative shape contract.
# Version: "1.0.0"
# DocID: "test-bl051-ap3-dtos-ui-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Contract tests for S1 UI DTOs (BL-051 AP-3).

These tests pin the public shape of each DTO. They check field presence,
type stability, computed-field behaviour, and the example payloads that
ride along in ``json_schema_extra``. Drift in any of these surfaces will
fail the test rather than silently break the UI contract.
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


# ============================================
# Helpers
# ============================================

def _examples(dto_cls) -> list[dict]:
    """Pull the ``json_schema_extra.examples`` list for a DTO class."""
    schema_extra = dto_cls.model_config.get("json_schema_extra", {})
    return schema_extra.get("examples", [])


# ============================================
# GovernanceClientDTO
# ============================================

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
        """Declared input fields are exactly the contract — no drift."""
        assert set(GovernanceClientDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_field_types(self):
        """Type annotations match the AP-3 contract."""
        hints = get_type_hints(GovernanceClientDTO)
        assert hints["client_id"] is str
        assert hints["client_type"] is str
        assert hints["read_auto_approve"] is bool
        assert hints["write_auto_approve"] is bool
        # display_name and workspace_root are Optional[str] — assert nullability.
        # get_type_hints exposes Optional[str] as Union[str, None]; we just
        # check that None is admissible.
        assert type(None) in hints["display_name"].__args__
        assert type(None) in hints["workspace_root"].__args__

    def test_minimal_construction(self):
        """A bound client constructs cleanly."""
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
        """Critical: computed_field MUST surface in serialized output.

        Direct response to ChatGPT review point #3: a plain @property
        would not appear in ``model_dump()`` / ``model_dump_json()``.
        We use @computed_field so the UI sees ``is_bound`` in the JSON.
        """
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
        assert "false" in json_str  # JSON-encoded False

    def test_visible_in_ui_appears_in_model_dump(self):
        """BL-051 AP-10.5b G3: visible_in_ui must surface in serialized output.

        The Frontend filter relies on the field being present in the
        DTO JSON so the governance panel can hide system clients
        (internal_0 Gepetto UI) and inactive placeholders (external_2
        ChatGPT) from the operator-configurable surface.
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
        # is_bound stays orthogonal: the slot has a display name even
        # though it is hidden from the operator UI.
        assert dumped["is_bound"] is True

    def test_visible_in_ui_orthogonal_to_is_bound(self):
        """BL-051 AP-10.5b G3: the two fields are independent flags.

        Four corners of the matrix must all construct without error
        and surface their distinct values:
          (bound,   visible)   → operator-configurable client (Claude, Spark)
          (bound,   hidden)    → system client / placeholder (internal_0, external_2)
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
        """All json_schema_extra examples parse back into the DTO."""
        examples = _examples(GovernanceClientDTO)
        assert len(examples) >= 1, "DTO must ship at least one example"
        for example in examples:
            # Strip the computed field before re-validating: model_validate
            # rejects unknown fields by default; is_bound is computed, not input.
            input_only = {k: v for k, v in example.items() if k != "is_bound"}
            dto = GovernanceClientDTO.model_validate(input_only)
            assert dto.is_bound == example["is_bound"], (
                f"Example claims is_bound={example['is_bound']} but the "
                f"derived value is {dto.is_bound} — example is inconsistent."
            )


# ============================================
# WorkspaceRootChangePreviewDTO
# ============================================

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
        # affected_session_ids and affected_pending_request_ids are List[str]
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
        """Flag and list are independent inputs — caller sets both.

        Per AP-6 design (Mirko + ChatGPT-Pass): the boolean is not a
        computed field. The DTO trusts the caller to set both fields
        consistently. Apply-side enforces consistency; this test pins
        that the DTO itself does not silently derive one from the other.
        """
        # Inconsistent state is structurally accepted (caller's job to keep coherent).
        dto = WorkspaceRootChangePreviewDTO(
            current_root="D:\\Lab",
            proposed_root="D:\\Other",
            would_invalidate_active_session=False,
            affected_session_ids=[],
            would_invalidate_session_request=False,
            would_invalidate_pending_writes=True,
            affected_pending_request_ids=[],  # empty list, but flag True
        )
        # DTO accepts this without complaint — design choice.
        assert dto.would_invalidate_pending_writes is True
        assert dto.affected_pending_request_ids == []

    def test_examples_validate_against_schema(self):
        examples = _examples(WorkspaceRootChangePreviewDTO)
        assert len(examples) >= 1
        for example in examples:
            WorkspaceRootChangePreviewDTO.model_validate(example)


# ============================================
# PendingRequestDTO
# ============================================

class TestPendingRequestDTO:
    """Contract for the pending-write-request UI projection.

    Field shape derived from ``ConfirmationHub.get_pending_requests``
    (``Gepetto/M2/flow/confirmation_hub.py``).
    """

    EXPECTED_FIELDS = {
        "request_id",
        "status",
        "client_id",
        "action",
        "path",
        "created_at",
        "expires_at",
        "preview",
    }

    def test_fields_match_contract(self):
        assert set(PendingRequestDTO.model_fields.keys()) == self.EXPECTED_FIELDS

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
                # client_id missing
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


# ============================================
# ActiveSessionDTO
# ============================================

class TestActiveSessionDTO:
    """Contract for the active-session UI projection.

    Field shape derived from ``SessionData.to_dict``
    (``Gepetto/M2/identity/stores/session_store.py``).
    """

    EXPECTED_FIELDS = {
        "session_id",
        "client_id",
        "workspace_root_revision",
        "started_at",
        "last_activity",
        "expires_at",
        "status",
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
        assert hints["status"] is str

    def test_construction(self):
        dto = ActiveSessionDTO(
            session_id="sess_abc123",
            client_id="external_1",
            workspace_root_revision=7,
            started_at="2026-05-03T13:18:42.001000+00:00",
            last_activity="2026-05-03T14:22:11.482000+00:00",
            expires_at="2026-05-03T15:18:42.001000+00:00",
            status="active",
        )
        assert dto.workspace_root_revision == 7
        assert dto.status == "active"

    def test_revision_must_be_int(self):
        """Revision is an integer counter — strings rejected."""
        with pytest.raises(ValidationError):
            ActiveSessionDTO(
                session_id="sess_abc123",
                client_id="external_1",
                workspace_root_revision="seven",  # type: ignore[arg-type]
                started_at="2026-05-03T13:18:42.001000+00:00",
                last_activity="2026-05-03T14:22:11.482000+00:00",
                expires_at="2026-05-03T15:18:42.001000+00:00",
                status="active",
            )

    def test_examples_validate_against_schema(self):
        examples = _examples(ActiveSessionDTO)
        assert len(examples) >= 1
        for example in examples:
            ActiveSessionDTO.model_validate(example)
