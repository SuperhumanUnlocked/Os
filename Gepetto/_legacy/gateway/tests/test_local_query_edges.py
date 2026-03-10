"""
---
Header_Standard: "V1.4"
Title: "Local Query Edge Cases Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.LocalQueryEdges"
FilePath: "Gepetto/System/gateway/tests/test_local_query_edges.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Unit tests for /v1/local/query edge cases (invalid JSON, service not ready)"
DocID: "gw-test-query-edges-001"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.API"]
DependsOn: ["pip:pytest@7.4.0", "pip:fastapi@0.104.1"]
---

Purpose: Test /v1/local/query edge cases and error handling
Run: pytest Gepetto/System/gateway/tests/test_local_query_edges.py -v
"""

import json
from fastapi.testclient import TestClient
from Gepetto.System.gateway.api.server import app, budget_manager, redaction_patterns_compiled


def _auth_headers(**kw):
    base = {
        "X-Client-Id": "test",
        "X-Api-Key": "any",               # allowlist/verify is mocked below if needed
        "X-Timestamp": "2099-01-01T00:00:00Z",
        "X-Nonce": "abc",
        "X-Signature": "sig",             # signature check will be mocked if you want
        "X-Trust-Level": "2",
    }
    base.update(kw)
    return base


def test_invalid_json_audited(monkeypatch):
    # Ensure service ready
    monkeypatch.setattr("Gepetto.System.gateway.api.server.budget_manager", object())
    monkeypatch.setattr("Gepetto.System.gateway.api.server.redaction_patterns_compiled", object())
    # Bypass auth to focus on JSON
    monkeypatch.setattr("Gepetto.System.gateway.api.server._require_auth", lambda *a, **k: None)

    c = TestClient(app)
    r = c.post("/v1/local/query", data="}{", headers=_auth_headers())
    assert r.status_code == 400
    assert r.json()["detail"] == "INVALID_JSON"


def test_service_not_ready_503(monkeypatch):
    monkeypatch.setattr("Gepetto.System.gateway.api.server.budget_manager", None)
    monkeypatch.setattr("Gepetto.System.gateway.api.server.redaction_patterns_compiled", None)

    c = TestClient(app)
    r = c.post("/v1/local/query", json={"model": "x"}, headers=_auth_headers())
    assert r.status_code == 503
    assert r.json()["detail"] == "SERVICE_NOT_READY"
