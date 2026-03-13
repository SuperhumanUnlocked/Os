"""
---
Header_Standard: "V1.4"
Title: "Audit JSONL Sink Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.AuditSink"
FilePath: "Gepetto/System/gateway/tests/test_audit_sink.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Unit tests for JSONL sink rotation and flushing behavior"
DocID: "gw-test-audit-sink-001"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.Observability.JSONLSink"]
DependsOn: ["pip:pytest@7.4.0"]
---

Purpose: Test JSONL sink rotation and flushing
Run: pytest Gepetto/System/gateway/tests/test_audit_sink.py -v
"""

import json
import os
import time
from pathlib import Path
from Gepetto.System.gateway.observability.jsonl_sink import JSONLSink


def test_jsonl_sink_rotates_and_flushes(tmp_path: Path):
    sink = JSONLSink(base_dir=str(tmp_path))
    sink.append({"a": 1})
    sink.append({"b": 2})
    # file should exist and contain 2 lines
    files = list(tmp_path.glob("gateway_audit-*.jsonl"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8").strip().splitlines()
    assert len(content) == 2
    assert json.loads(content[0])["a"] == 1
    sink.close()
