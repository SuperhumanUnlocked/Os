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
# Status: "Draft"
# Summary: >
#   Unit tests for worker audit event logging: event types,
#   required fields, JSONL format, optional fields.
# DocID: "m2-test-workeraudit-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.AuditLogger"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.3 Step 14 — Worker Audit Events

Testing checklist coverage:
  #30  Audit event logged with processing_stage
"""

import json

import pytest

from Gepetto.M2.audit_logger import AuditLogger


@pytest.fixture
def audit_logger(tmp_path):
    log_file = tmp_path / "audit.jsonl"
    return AuditLogger(log_file)


def _read_last_entry(logger: AuditLogger) -> dict:
    lines = logger.log_file.read_text(encoding="utf-8").strip().split("\n")
    return json.loads(lines[-1])


# ============================================================================
# Worker event logging
# ============================================================================


class TestWorkerEventLogging:

    def test_execute_start(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-001",
            model_profile="qwen3_8b_fp4",
            result="started",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_start"
        assert entry["correlation_id"] == "corr-001"
        assert entry["model_profile"] == "qwen3_8b_fp4"
        assert entry["result"] == "started"
        assert "timestamp" in entry

    def test_execute_complete(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-002",
            model_profile="qwen3_8b_fp4",
            result="completed",
            task_id="task-abc123",
            termination="final_answer",
            total_turns=3,
            total_tool_calls=5,
            wall_clock_ms=12000,
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_complete"
        assert entry["task_id"] == "task-abc123"
        assert entry["termination"] == "final_answer"
        assert entry["total_turns"] == 3
        assert entry["total_tool_calls"] == 5
        assert entry["wall_clock_ms"] == 12000

    def test_execute_error(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_error",
            correlation_id="corr-003",
            model_profile="qwen3_8b_fp4",
            result="failed",
            error="S5 returned HTTP 500",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_execute_error"
        assert entry["error"] == "S5 returned HTTP 500"

    def test_worker_unavailable(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_unavailable",
            correlation_id="corr-004",
            model_profile="qwen3_8b_fp4",
            result="unavailable",
            error="S5 service not reachable",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_unavailable"
        assert entry["result"] == "unavailable"

    def test_route_chat(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_route_chat",
            correlation_id="corr-005",
            model_profile="qwen2_5_32b_ollama",
            result="routed_chat",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["event_type"] == "worker_route_chat"
        assert entry["result"] == "routed_chat"

    def test_extra_fields(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-006",
            model_profile="qwen3_8b_fp4",
            result="completed",
            processing_stage="raw_truncated",
        )
        entry = _read_last_entry(audit_logger)
        assert entry["processing_stage"] == "raw_truncated"

    def test_optional_fields_absent(self, audit_logger):
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-007",
            model_profile="qwen3_8b_fp4",
            result="started",
        )
        entry = _read_last_entry(audit_logger)
        assert "task_id" not in entry
        assert "termination" not in entry
        assert "total_turns" not in entry
        assert "error" not in entry

    def test_jsonl_format(self, audit_logger):
        """Multiple events produce valid JSONL (one JSON per line)."""
        audit_logger.log_worker_event(
            event_type="worker_execute_start",
            correlation_id="corr-008",
            model_profile="test",
            result="started",
        )
        audit_logger.log_worker_event(
            event_type="worker_execute_complete",
            correlation_id="corr-008",
            model_profile="test",
            result="completed",
        )
        lines = audit_logger.log_file.read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2
        for line in lines:
            parsed = json.loads(line)
            assert "event_type" in parsed


# ============================================================================
# Existing methods still work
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
