# ---
# Header_Standard: "V1.4"
# Title: "M2 Worker Discovery Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.WorkerDiscovery"
# FilePath: "Gepetto/M2/tests/test_worker_discovery.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for M2 /api/worker/models discovery endpoint (WP 3.4x).
#   Verifies governance entries, S5 readiness, response structure.
# DocID: "m2-test-discovery-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
# ---

"""
Tests for WP 3.4x — Worker Discovery API

Testing checklist coverage:
  #29  Worker Discovery: returns governance entries + S5 readiness
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.M2.service import app


# ============================================================================
# Fixtures
# ============================================================================

WORKER_GOVERNANCE = {
    "nvidia/Qwen3-8B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
    "nvidia/Qwen3-32B-FP4": {
        "status": "supported",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
}


@pytest.fixture
def client():
    app.state.worker_governance = WORKER_GOVERNANCE
    app.state.worker_policy = {}
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    return TestClient(app)


# ============================================================================
# Discovery with S5 online
# ============================================================================


class TestDiscoveryS5Online:

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_returns_all_governance_entries(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        model_ids = [m["model_id"] for m in data]
        assert "nvidia/Qwen3-8B-FP4" in model_ids
        assert "nvidia/Qwen3-32B-FP4" in model_ids

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_ready_when_s5_online(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        qwen8b = next(m for m in data if m["model_id"] == "nvidia/Qwen3-8B-FP4")
        assert qwen8b["worker_ready"] is True
        assert qwen8b["status"] == "recommended"
        assert qwen8b["max_tokens"] == 4096

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_response_structure(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        for model in data:
            assert "model_id" in model
            assert "status" in model
            assert "max_tokens" in model
            assert "worker_ready" in model
            assert "temperature" in model
            assert "context_limit" in model

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_governance_values_passed_through(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        qwen8b = next(m for m in data if m["model_id"] == "nvidia/Qwen3-8B-FP4")
        assert qwen8b["max_tokens"] == 4096
        assert qwen8b["temperature"] == 0
        assert qwen8b["context_limit"] == 32768


# ============================================================================
# Discovery with S5 offline
# ============================================================================


class TestDiscoveryS5Offline:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_worker_not_ready_when_s5_down(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        for model in data:
            assert model["worker_ready"] is False


# ============================================================================
# Edge cases
# ============================================================================


class TestDiscoveryEdgeCases:

    def test_empty_governance(self, client):
        app.state.worker_governance = {}
        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        assert resp.json() == []
