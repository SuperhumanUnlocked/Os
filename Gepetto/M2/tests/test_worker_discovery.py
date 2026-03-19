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
#   Unit tests for M2 /api/worker/models discovery endpoint.
#   Verifies capabilities, status, worker_ready derivation,
#   S5 availability impact, and response structure.
# DocID: "m2-test-discovery-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
# ---

"""
Tests for WP 3.1 §3.9 — Worker Discovery API

Testing checklist coverage:
  #29  Worker Discovery: returns capabilities + runtime_status
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.M2.service import app


# ============================================================================
# Fixtures
# ============================================================================

WORKER_MODELS = {
    "qwen3_8b_fp4": {
        "display_name": "Qwen3-8B-FP4 (NVFP4)",
        "runtime": "vllm",
        "model_id": "nvidia/Qwen3-8B-FP4",
        "status": "recommended",
        "capabilities": ["chat", "worker"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0,
    },
    "qwen2_5_32b_ollama": {
        "display_name": "Qwen2.5-32B (Ollama)",
        "runtime": "ollama",
        "model_id": "qwen2.5:32b",
        "status": "supported",
        "capabilities": ["chat"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0.7,
    },
}


@pytest.fixture
def client():
    app.state.worker_models = WORKER_MODELS
    app.state.worker_policy = {}
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    return TestClient(app)


# ============================================================================
# Discovery with S5 online
# ============================================================================


class TestDiscoveryS5Online:

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_returns_all_models(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        keys = [m["profile_key"] for m in data]
        assert "qwen3_8b_fp4" in keys
        assert "qwen2_5_32b_ollama" in keys

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_model_ready(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        worker = next(m for m in data if m["profile_key"] == "qwen3_8b_fp4")
        assert worker["worker_ready"] is True
        assert worker["capabilities"] == ["chat", "worker"]
        assert worker["status"] == "recommended"
        assert worker["device"] == "spark"

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_chat_only_not_worker_ready(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        chat = next(m for m in data if m["profile_key"] == "qwen2_5_32b_ollama")
        assert chat["worker_ready"] is False
        assert chat["capabilities"] == ["chat"]

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_response_structure(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        for model in data:
            assert "profile_key" in model
            assert "display_name" in model
            assert "runtime" in model
            assert "device" in model
            assert "capabilities" in model
            assert "status" in model
            assert "runtime_status" in model
            assert "worker_ready" in model


# ============================================================================
# Discovery with S5 offline
# ============================================================================


class TestDiscoveryS5Offline:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_worker_not_ready_when_s5_down(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        worker = next(m for m in data if m["profile_key"] == "qwen3_8b_fp4")
        assert worker["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_chat_unaffected_by_s5(self, mock_s5, client):
        resp = client.get("/api/worker/models")
        data = resp.json()
        chat = next(m for m in data if m["profile_key"] == "qwen2_5_32b_ollama")
        assert chat["worker_ready"] is False  # chat-only is never worker_ready


# ============================================================================
# Edge cases
# ============================================================================


class TestDiscoveryEdgeCases:

    def test_empty_models(self, client):
        app.state.worker_models = {}
        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        assert resp.json() == []
