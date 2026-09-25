# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Result Projection Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ToolResult"
# FilePath: "Gepetto/EC/workerbee/tests/test_tool_result_projection.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for the pure tool-result projection: lean LLM projection,
#   governance-wrapper stripping, compact error message + retryable hint, and
#   the single-file read affordance (content-as-data, line-metadata survival,
#   pre-truncation governance stripping).
# DocID: "wb-test-toolresult-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResult"
# DependsOn:
#   - "pip:pytest"
# ---

import json

from Gepetto.EC.contracts.governance_diagnostics import GovernanceWrapper
from Gepetto.EC.workerbee.tool_result_projection import (
    _GOVERNANCE_DIAGNOSTIC_FIELDS,
    envelope_to_result,
    lean_error_message,
    llm_tool_content,
    success_envelope_from_200,
)

# ============================================================================
# LLM-Facing Payload Projection
# ============================================================================


class TestLLMToolContentProjection:
    """Lean LLM projection keeps status + payload, drops telemetry."""

    def test_success_keeps_status_and_data_only(self):
        full = {
            "status": "success", "trace_ref": "toolcall-0001",
            "data": "file contents", "processing_stage": "raw",
            "original_chars": 13, "delivered_chars": 13,
        }
        assert llm_tool_content(full) == {"status": "success", "data": "file contents"}

    def test_error_keeps_status_type_message(self):
        full = {
            "status": "error", "trace_ref": "toolcall-0002",
            "error_type": "tool_timeout", "message": "timed out",
        }
        assert llm_tool_content(full) == {
            "status": "error", "error_type": "tool_timeout", "message": "timed out",
            "retryable": True,
        }

    def test_rejected_keeps_status_message(self):
        full = {
            "status": "rejected", "trace_ref": "toolcall-0003",
            "message": "Write rejected: operator_rejected",
        }
        assert llm_tool_content(full) == {
            "status": "rejected", "message": "Write rejected: operator_rejected",
            "retryable": False,
        }


# ============================================================================
# Governance-Wrapper Stripping (LLM body) + Reject Messages
# ============================================================================


class TestGovernanceFieldStripping:
    """S1 governance diagnostics are stripped from the LLM body; the full
    result keeps them for telemetry/log."""

    _GOV = {
        "resolved_path": "D:\\Lab\\a.txt",
        "client_workspace_root": "D:\\Lab",
        "requested_path_kind": "relative",
        "approval_mode": "auto",
        "approval_outcome": "approved",
        "client_id": "external_1",
    }

    def test_denylist_is_exactly_the_governance_wrapper(self):
        # The worker strips exactly the GovernanceWrapper SSoT.
        # Membership is pinned at the leaf (test_governance_diagnostics); here
        # we assert the worker sources that SSoT, not a divergent local copy.
        assert set(_GOVERNANCE_DIAGNOSTIC_FIELDS) == set(
            GovernanceWrapper.field_names()
        )

    def test_strips_governance_fields_keeps_tool_payload(self):
        body = {**self._GOV, "entries": ["a.txt", "b.txt"]}
        full = {"status": "success", "trace_ref": "tc-1", "data": json.dumps(body)}
        cleaned = json.loads(llm_tool_content(full)["data"])
        assert cleaned == {"entries": ["a.txt", "b.txt"]}

    def test_full_result_data_not_mutated(self):
        original = json.dumps({**self._GOV, "entries": ["a.txt"]})
        full = {"status": "success", "trace_ref": "tc-2", "data": original}
        llm_tool_content(full)
        assert full["data"] == original  # log keeps the wrapper

    def test_non_json_data_passes_through(self):
        full = {"status": "success", "trace_ref": "tc-3", "data": "plain file contents"}
        assert llm_tool_content(full)["data"] == "plain file contents"

    def test_json_without_governance_fields_unchanged(self):
        body = {"entries": ["a.txt"], "count": 1}
        full = {"status": "success", "trace_ref": "tc-4", "data": json.dumps(body)}
        assert json.loads(llm_tool_content(full)["data"]) == body


# ============================================================================
# Option-2: Compact error message + structured retryable hint
# ============================================================================


class TestLeanErrorMessageAndRetryable:
    """The model gets a compact error message (no governance soup) plus a
    structured retryable hint so it stops retrying terminal rejects."""

    def test_error_message_extracts_reason_drops_governance(self):
        body = json.dumps({
            "status": "denied", "reason": "zone_denied",
            "approval_mode": "workflow", "approval_outcome": "denied",
            "client_id": "internal_2", "resolved_path": "D:\\Lab\\x",
        })
        assert lean_error_message(f"HTTP 403: {body}") == "HTTP 403: zone_denied"

    def test_error_message_strips_governance_when_no_reason(self):
        body = json.dumps({
            "status": "denied", "approval_outcome": "denied", "client_id": "internal_2",
        })
        msg = lean_error_message(f"HTTP 403: {body}")
        assert "approval_outcome" not in msg
        assert "client_id" not in msg
        assert "denied" in msg

    def test_error_message_plain_passes_through(self):
        assert lean_error_message("Tool call timed out after 15s") == "Tool call timed out after 15s"

    def test_error_message_none_passes_through(self):
        assert lean_error_message(None) is None

    def test_error_message_unparseable_body_passes_through(self):
        # Truncated/garbled JSON must not throw — message passes through.
        assert lean_error_message("HTTP 500: {not valid json") == "HTTP 500: {not valid json"

    def test_reject_is_not_retryable(self):
        full = {"status": "rejected", "trace_ref": "tc-r", "message": "Rejected."}
        assert llm_tool_content(full)["retryable"] is False

    def test_timeout_error_is_retryable(self):
        full = {"status": "error", "trace_ref": "tc-t",
                "error_type": "tool_timeout", "message": "timed out"}
        assert llm_tool_content(full)["retryable"] is True

    def test_http_error_is_not_retryable(self):
        full = {"status": "error", "trace_ref": "tc-h",
                "error_type": "tool_http_error", "message": "HTTP 403: denied"}
        assert llm_tool_content(full)["retryable"] is False

    def test_success_has_no_retryable(self):
        full = {"status": "success", "trace_ref": "tc-s", "data": "ok"}
        assert "retryable" not in llm_tool_content(full)

    def test_governance_soup_never_reaches_model_on_error(self):
        # The smoke regression: a read error carried approval_mode/outcome into
        # the model context, which the model then confabulated over. Guard: the
        # projected message is clean of every governance field.
        body = json.dumps({
            "reason": "zone_denied", "approval_mode": "workflow",
            "approval_outcome": "denied", "client_id": "internal_2",
            "resolved_path": "D:\\Lab\\x", "client_workspace_root": "D:\\Lab",
            "requested_path_kind": "relative",
        })
        full = {"status": "error", "trace_ref": "tc-g",
                "error_type": "tool_http_error", "message": f"HTTP 403: {body}"}
        projected = llm_tool_content(full)["message"]
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in projected


    def test_typed_failure_fields_project_to_model(self):
        # The decode layer's typed fields must reach the model projection so it
        # sees the real cause + remediation, not just a raw HTTP string.
        full = {
            "status": "error", "trace_ref": "tc-tf",
            "error_type": "tool_http_error",
            "message": "HTTP 403: workspace_boundary_violation: ../etc",
            "outcome": "denied",
            "failure_class": "workspace_boundary_violation",
            "terminal_scope": "call",
            "remediation": "Use a path inside the workspace root.",
        }
        lean = llm_tool_content(full)
        assert lean["outcome"] == "denied"
        assert lean["failure_class"] == "workspace_boundary_violation"
        assert lean["terminal_scope"] == "call"
        assert lean["remediation"] == "Use a path inside the workspace root."

    def test_no_budget_state_in_projection(self):
        # The projection must not leak strike counts the model
        # could game.
        full = {
            "status": "error", "trace_ref": "tc-nb",
            "failure_class": "workspace_boundary_violation",
            "outcome": "denied", "terminal_scope": "call",
        }
        lean = llm_tool_content(full)
        assert not any("budget" in k for k in lean)


# ============================================================================
# AP-A5: Read affordance (single-file reads)
# ============================================================================


class TestReadAffordance:
    """Single-file reads project content as model data; S1 line metadata
    survives worker char-truncation as envelope fields; non-read JSON is
    governance-stripped before truncation (no broken JSON for the model)."""

    _GOV = {
        "resolved_path": "D:\\Lab\\f.txt", "client_workspace_root": "d:\\Lab",
        "requested_path_kind": "relative", "approval_mode": "auto",
        "approval_outcome": "approved", "client_id": "external_1",
    }

    def _read_body(self, content, lines_returned, total_lines, events=None):
        """An S1 read body; a reduced read carries `reduction.events`."""
        body = {
            "status": "success", "content": content,
            "lines_returned": lines_returned, "total_lines": total_lines,
            **self._GOV,
        }
        if events:
            body["reduction"] = {"events": events}
        return json.dumps(body)

    @staticmethod
    def _lines(delivered, available, limit=None):
        return [{"stage": "tool", "reason": "line_window", "unit": "lines",
                 "limit": limit or delivered, "delivered": delivered,
                 "available": available}]

    def test_single_read_data_is_content_not_json(self):
        env = success_envelope_from_200(
            self._read_body("line1\nline2\n", 2, 2), "access_read", "tc-r1", 12000)
        assert env.data == "line1\nline2\n"
        assert env.lines_returned == 2
        assert env.total_lines == 2
        assert env.line_truncated is False
        assert env.content_char_truncated is False

    def test_line_window_read_gets_guidance_from_its_event(self):
        env = success_envelope_from_200(
            self._read_body("first lines", 80, 410,
                            events=self._lines(80, 410)),
            "access_read_preview", "tc-r2", 12000)
        assert env.line_truncated is True
        assert env.total_lines == 410
        assert env.continuation_hint == (
            "Showing the first 80 of 410 lines. Continue with access_read_range "
            "from line 81."
        )
        assert env.content_char_truncated is False

    def test_char_cut_gives_no_line_offset(self):
        # The tool returned 80 lines but the worker char-cut the shown content:
        # "continue at line 81" would point past what the model saw.
        env = success_envelope_from_200(
            self._read_body("x" * 1000, 80, 410,
                            events=self._lines(80, 410)),
            "access_read_range", "tc-r3", 600)
        assert env.content_char_truncated is True
        assert "from line" not in env.continuation_hint   # no invented offset
        assert "smaller line range" in env.continuation_hint
        assert env.lines_returned == 80   # S1 line metadata still survives
        assert env.total_lines == 410

    def test_read_tail_line_window(self):
        env = success_envelope_from_200(
            self._read_body("tail content", 20, 32,
                            events=self._lines(20, 32)),
            "access_read_tail", "tc-r4", 12000)
        assert env.continuation_hint == (
            "Showing the last 20 of 32 lines. Lines 1-12 precede them; read "
            "them with access_read_range."
        )

    def test_char_cut_whole_file_read_gets_rangeless_hint(self):
        # access_read (whole-file) has no line-range param, so the
        # char-cut hint must NOT tell the model to read a smaller line range
        # (that looped a weak worker); it redirects to a bounded read tool.
        env = success_envelope_from_200(
            self._read_body("x" * 1000, 1, 1),
            "access_read", "tc-r-ap6", 600)
        assert env.content_char_truncated is True
        assert "smaller line range" not in env.continuation_hint
        assert "access_read_range" in env.continuation_hint
        # Range-capable read keeps the line-range wording (unchanged path).
        env_range = success_envelope_from_200(
            self._read_body("x" * 1000, 80, 410, events=self._lines(80, 410)),
            "access_read_range", "tc-r-ap6b", 600)
        assert "smaller line range" in env_range.continuation_hint

    def test_non_read_tool_with_read_shape_not_treated_as_read(self):
        # Right shape, wrong tool name -> the name guard sends it to the
        # whole-body path; it is not read as a file.
        body = json.dumps({"status": "success", "content": "x",
                           "lines_returned": 1, "total_lines": 1})
        env = success_envelope_from_200(body, "access_list", "tc-r5", 12000)
        assert env.lines_returned is None
        assert json.loads(env.data)["content"] == "x"

    def test_read_without_line_metadata_lifts_no_line_fields(self):
        # Right tool name, no line metadata -> content is still the data, but
        # there are no line fields to lift.
        body = json.dumps({"status": "success", "content": "x", **self._GOV})
        env = success_envelope_from_200(body, "access_read", "tc-r6", 12000)
        assert env.lines_returned is None
        assert env.data == "x"

    def test_non_read_json_governance_stripped_before_truncation(self):
        body = json.dumps({"status": "success", "entries": ["a.txt", "b.txt"], **self._GOV})
        env = success_envelope_from_200(body, "access_list", "tc-r7", 12000)
        parsed = json.loads(env.data)
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in parsed
        assert parsed["entries"] == ["a.txt", "b.txt"]

    def test_read_governance_not_in_content(self):
        env = success_envelope_from_200(
            self._read_body("pure file text", 1, 1), "access_read", "tc-r8", 12000)
        assert env.data == "pure file text"
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in env.data

    def test_projection_includes_read_fields(self):
        byte_cut = [{"stage": "tool", "reason": "byte_limit", "unit": "bytes",
                     "limit": 1, "delivered": 1, "available": 9}]
        env = success_envelope_from_200(
            self._read_body("c", 80, 410, events=byte_cut),
            "access_read", "tc-r9", 12000)
        lean = llm_tool_content(envelope_to_result(env))
        assert lean["data"] == "c"
        assert lean["lines_returned"] == 80
        assert lean["total_lines"] == 410
        assert lean["line_truncated"] is True
        assert lean["continuation_hint"] == (
            "Content was cut at the byte limit (1 of 9 bytes kept). Use "
            "access_read_range or access_read_preview to read a bounded section."
        )
        assert "reduction" not in lean

    def test_truncated_read_gives_model_text_not_broken_json(self):
        # The model-facing data for a truncated read is file text, never a
        # half-parsed JSON string (the pre-A5 failure mode).
        env = success_envelope_from_200(
            self._read_body("y" * 2000, 50, 50), "access_read", "tc-r10", 600)
        data = llm_tool_content(envelope_to_result(env))["data"]
        assert data.startswith("y")
        assert not data.lstrip().startswith("{")
