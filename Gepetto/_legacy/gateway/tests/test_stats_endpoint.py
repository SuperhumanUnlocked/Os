"""
---
Header_Standard: "V1.4"
Title: "Stats Endpoint Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.Stats"
FilePath: "Gepetto/System/gateway/tests/test_stats_endpoint.py"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Unit tests for /stats endpoint (Prometheus and JSON format)"
DocID: "gw-test-stats-001"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.API"]
DependsOn: ["pip:pytest@7.4.0", "pip:fastapi@0.104.1"]
---

Purpose: Test /stats endpoint Prometheus and JSON export
Run: pytest Gepetto/System/gateway/tests/test_stats_endpoint.py -v
"""

from fastapi.testclient import TestClient
from Gepetto.System.gateway.api.server import app


def test_stats_prometheus_ok():
    c = TestClient(app)
    r = c.get("/stats")
    assert r.status_code == 200
    assert "text/plain" in r.headers["content-type"]
    assert "gateway_requests_total" in r.text or len(r.text) > 0


def test_stats_json_ok():
    c = TestClient(app)
    r = c.get("/stats?format=json")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    data = r.json()
    assert isinstance(data, dict)
