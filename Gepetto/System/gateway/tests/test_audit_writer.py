"""
---
Header_Standard: "V1.4"
Title: "Audit Writer Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.AuditWriter"
FilePath: "Gepetto/System/gateway/tests/test_audit_writer.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Unit tests for audit writer queue and fallback behavior"
DocID: "gw-test-audit-writer-001"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.Observability.Audit"]
DependsOn: ["pip:pytest@7.4.0"]
---

Purpose: Test audit writer with mock client and JSONL fallback
Run: pytest Gepetto/System/gateway/tests/test_audit_writer.py -v
"""

import types
import time
from Gepetto.System.gateway.observability.audit import AuditWriter
from Gepetto.System.gateway.observability.jsonl_sink import JSONLSink
from Gepetto.System.gateway.adapters.audit_client import AuditMeta


class FakeClient:
    def __init__(self, ok=True):
        self.ok = ok
    
    def write_trust_log(self, meta: AuditMeta) -> bool:
        return self.ok


def test_audit_writer_ok(tmp_path):
    sink = JSONLSink(base_dir=str(tmp_path))
    w = AuditWriter(FakeClient(ok=True), sink, queue_size=2)
    w.record(AuditMeta("rid", "cid", 1, "local", "ok", 10))
    time_limit = 1.0
    t0 = time.time()
    while w.queue.qsize() != 0 and time.time() - t0 < time_limit:
        time.sleep(0.05)
    assert w.queue.qsize() == 0
    w.shutdown()


def test_audit_writer_spool_on_failure(tmp_path):
    sink = JSONLSink(base_dir=str(tmp_path))
    w = AuditWriter(FakeClient(ok=False), sink, queue_size=1)
    w.record(AuditMeta("r1", "c", 1, "local", "ok", 10))
    w.record(AuditMeta("r2", "c", 1, "local", "ok", 10))  # trigger drop oldest path
    time.sleep(0.2)
    w.shutdown()
    files = list(tmp_path.glob("gateway_audit-*.jsonl"))
    assert files, "expected JSONL fallback file"
    content = files[0].read_text(encoding="utf-8")
    assert "r1" in content or "r2" in content
