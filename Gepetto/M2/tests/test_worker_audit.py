# ---
# Header_Standard: "V1.4"
# Title: "M2 Worker Audit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.WorkerAudit"
# FilePath: "Gepetto/M2/tests/test_worker_audit.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for worker audit event logging (BL-032 AP-c1a).
#   Verifies the post-migration signature: profile_alias as primary key,
#   model_handle as secondary analytics context — both mandatory on every
#   worker event. All other event shapes (timestamps, optional fields,
#   JSONL format, legacy methods) unchanged.
# DocID: "m2-test-workeraudit-002"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.AuditLogger"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for BL-032 AP-c1a — Worker Audit Events

Coverage:
  - Event types: start / complete / error / unavailable / route_chat
  - Both profile_alias and model_handle are required positional on every
    worker event (no model_id legacy)
  - Both keys land in the persisted JSONL entry
  - Optional fields (task_id, termination, totals, error) behave as before
  - JSONL multi-line integrity
  - Existing non-worker methods (log_sync, log_with_context) unchanged
"""

import json

import pytest

from Gepetto.M2.audit_logger import AuditLogger


# ============================================================================
# Fixtures & Constants
# ============================================================================

# Heavy worker-capable profile
HEAVY_ALIAS = "local2.vllm.qwen38b"
HEAVY_HANDLE = "nvidia/Qwen3-8B-NVFP4"

# Ollama chat-only profile
OLLAMA_ALIAS = "local2.ollama.qwen25"
OLLAMA_HANDLE = "qwen2.5:32b"


@pytest.fixture
def audit_logger(tmp_path):
    log_file = tmp_path / "audit.jsonl"
    return AuditLogger(log_file)


def _read_last_entry(logger: AuditLogger) -> dict:
    lines = logger.log_file.read_text(encoding="utf-8").strip().split("\n")
    return json.loads(lines[-1])


def _assert_identity_fields(entry: dict, alias: str, handle: str) -> None:
    """Both identity keys must be present on every worker event (AP-c1a §3.9)."""
    assert entry["profile_alias"] == alias
    assert entry["model_handle"] == handle
    assert "model_id" not in entry  # Legacy key must be gone


# ============================================================================
# Worker event logging — identity migration (BL-032 AP-c1a)
# ============================================================================


class TestWorkerEventLogging:

    def test_execute_start(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-001",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="started",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_start"
        assert entry["correlation_id"] == "corr-001"
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)
        assert entry["result"] == "started"
        assert "timestamp" in entry

    def test_execute_complete(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-002",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="completed",
            task_id="task-abc123",
            termination="final_answer",
            total_turns=3,
            total_tool_calls=5,
            wall_clock_ms=12000,
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_complete"
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)
        assert entry["task_id"] == "task-abc123"
        assert entry["termination"] == "final_answer"
        assert entry["total_turns"] == 3
        assert entry["total_tool_calls"] == 5
        assert entry["wall_clock_ms"] == 12000

    def test_execute_error(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_error",
            correlation_id="corr-003",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="failed",
            error="S5 returned HTTP 500",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_error"
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)
        assert entry["error"] == "S5 returned HTTP 500"

    def test_worker_unavailable(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_unavailable",
            correlation_id="corr-004",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="unavailable",
            error="S5 service not reachable",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_unavailable"
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)
        assert entry["result"] == "unavailable"

    def test_route_chat(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_route_chat",
            correlation_id="corr-005",
            profile_alias=OLLAMA_ALIAS,
            model_handle=OLLAMA_HANDLE,
            result="routed_chat",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_route_chat"
        _assert_identity_fields(entry, OLLAMA_ALIAS, OLLAMA_HANDLE)
        assert entry["result"] == "routed_chat"

    def test_extra_fields(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-006",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="completed",
            processing_stage="raw_truncated",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["processing_stage"] == "raw_truncated"
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)

    def test_optional_fields_absent(self, audit_logger):
        """Optional kwargs must remain absent when not passed.

        profile_alias + model_handle are NOT optional in AP-c1a — they are
        required positional fields on every event, so they DO appear here.
        The absence check targets the genuinely-optional fields.
        """
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-007",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="started",
        )
        entry = _read_last_entry(audit_logger)
        assert "task_id" not in entry
        assert "termination" not in entry
        assert "total_turns" not in entry
        assert "total_tool_calls" not in entry
        assert "wall_clock_ms" not in entry
        assert "error" not in entry
        # Identity keys MUST be present (not in the "optional" bucket)
        _assert_identity_fields(entry, HEAVY_ALIAS, HEAVY_HANDLE)

    def test_jsonl_format(self, audit_logger):
        """Multiple events produce valid JSONL (one JSON per line)."""
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-008",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="started",
        )
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-008",
            profile_alias=HEAVY_ALIAS,
            model_handle=HEAVY_HANDLE,
            result="completed",
        )
        lines = audit_logger.log_file.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2
        for line in lines:
            parsed = json.loads(line)
            assert "event_type" in parsed
            assert parsed["profile_alias"] == HEAVY_ALIAS
            assert parsed["model_handle"] == HEAVY_HANDLE


# ============================================================================
# Missing-identity-field regression guards (BL-032 AP-c1a hard break)
# ============================================================================


class TestIdentityFieldsMandatory:
    """profile_alias + model_handle are BOTH required — the old model_id path
    is intentionally gone. These tests pin the hard break."""

    def test_missing_profile_alias_raises_type_error(self, audit_logger):
        with pytest.raises(TypeError, match="profile_alias"):
            audit_logger.log_worker_event(  # type: ignore[call-arg]
                event_type="worker_execute_start",
                correlation_id="corr-x",
                model_handle=HEAVY_HANDLE,
                result="started",
            )

    def test_missing_model_handle_raises_type_error(self, audit_logger):
        with pytest.raises(TypeError, match="model_handle"):
            audit_logger.log_worker_event(  # type: ignore[call-arg]
                event_type="worker_execute_start",
                correlation_id="corr-x",
                profile_alias=HEAVY_ALIAS,
                result="started",
            )


# ============================================================================
# Existing methods unchanged
# ============================================================================


class TestExistingMethodsUnchanged:

    def test_log_sync_still_works(self, audit_logger):
        audit_logger.log_sync(
            client_id="spark_llm",
            action="write",
            path="Gepetto/test.py",
            result="pending",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["action"] == "write"
        assert entry["client_id"] == "spark_llm"

    def test_log_with_context_still_works(self, audit_logger):
        audit_logger.log_with_context(
            client_id="spark_llm",
            action="read_preview",
            path="Gepetto/test.py",
            result="success",
            client_ip="192.168.50.151",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["action"] == "read_preview"
        assert entry["client_ip"] == "192.168.50.151"
