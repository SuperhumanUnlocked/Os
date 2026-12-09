"""GET /api/worker/models: filter worker_capable=True AND runtime != 'ollama'; worker_ready = S5 reachability.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.M2.service import app

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("m2.discovery.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

TS = "2026-03-22T12:00:00+00:00"


def _ri(
    runtime_profile_id: str,
    model_id: str,
    runtime: str = "vllm",
    worker_capable: bool = True,
    worker_status: str | None = "recommended",
    default_max_tokens: int | None = 4096,
    default_temperature: float | None = 0.0,
    worker_context_limit: int | None = 32768,
    client_id: str = "internal_2",
) -> RuntimeInstance:
    """client_id defaults to internal_2 (Spark slot): Migration 005 enforces NOT NULL."""
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id=client_id,
        endpoint="http://127.0.0.1:8001" if runtime != "ollama" else None,
        worker_capable=worker_capable,
        worker_status=worker_status,
        default_max_tokens=default_max_tokens,
        default_temperature=default_temperature,
        worker_context_limit=worker_context_limit,
    )


WORKER_INSTANCES = [
    _ri("vllm-qwen8b", "nvidia/Qwen3-8B-NVFP4",
        worker_status="recommended", default_max_tokens=4096,
        worker_context_limit=32768),
    _ri("vllm-qwen32b", "nvidia/Qwen3-32B-NVFP4",
        worker_status="supported", default_max_tokens=4096,
        worker_context_limit=32768),
    # Non-worker (chat-only) — must be filtered out
    _ri("trt-llama70b", "nvidia/Llama-3.3-70B-NVFP4",
        runtime="tensorrt", worker_capable=False, worker_status=None),
    # Ollama — must be filtered out (never a worker target), even when flagged
    # worker_capable, so only the runtime filter can exclude it.
    _ri("ollama-qwen25", "qwen2.5:32b",
        runtime="ollama", worker_capable=True, worker_status=None),
]


@pytest.fixture
def client():
    app.state.worker_policy = {}
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    return TestClient(app, base_url="http://127.0.0.1")


def _patched_store(instances: list[RuntimeInstance]) -> MagicMock:
    """Create a context-manager Mock that yields a store with given instances."""
    store = MagicMock()
    store.list_instances.return_value = instances
    cm = MagicMock()
    cm.__enter__ = MagicMock(return_value=store)
    cm.__exit__ = MagicMock(return_value=False)
    return cm


# Discovery with S5 online


class TestDiscoveryS5Online:

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_returns_only_worker_capable_non_ollama(
        self, mock_s5, mock_store_cls, client
    ):
        """Filter: worker_capable=True AND runtime != 'ollama'."""
        mock_s5.return_value = True
        mock_store_cls.return_value = _patched_store(WORKER_INSTANCES)

        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        data = resp.json()

        # 2 worker-capable Heavy instances; the trt non-worker and ollama excluded.
        assert len(data) == 2
        ids = [m["model_id"] for m in data]
        assert "nvidia/Qwen3-8B-NVFP4" in ids
        assert "nvidia/Qwen3-32B-NVFP4" in ids
        assert "nvidia/Llama-3.3-70B-NVFP4" not in ids
        assert "qwen2.5:32b" not in ids

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_response_structure(self, mock_s5, mock_store_cls, client):
        mock_s5.return_value = True
        mock_store_cls.return_value = _patched_store(WORKER_INSTANCES)

        resp = client.get("/api/worker/models")
        data = resp.json()
        for model in data:
            assert set(model.keys()) >= {
                "model_id", "status", "max_tokens", "temperature",
                "context_limit", "worker_ready",
            }

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_governance_values_passed_through(
        self, mock_s5, mock_store_cls, client
    ):
        """Governance fields rendered from RuntimeInstance columns."""
        mock_s5.return_value = True
        mock_store_cls.return_value = _patched_store(WORKER_INSTANCES)

        resp = client.get("/api/worker/models")
        data = resp.json()
        qwen8b = next(m for m in data if m["model_id"] == "nvidia/Qwen3-8B-NVFP4")
        assert qwen8b["status"] == "recommended"
        assert qwen8b["max_tokens"] == 4096
        assert qwen8b["temperature"] == 0
        assert qwen8b["context_limit"] == 32768


# Discovery with S5 offline


class TestDiscoveryS5Offline:

    @pytest.mark.parametrize(
        ("s5_online", "expected_ready"),
        [(False, False), (True, True)],
        ids=["worker_not_ready_when_s5_down", "worker_ready_true_when_s5_online"],
    )
    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_worker_not_ready_when_s5_down(
        self, mock_s5, mock_store_cls, client, s5_online, expected_ready
    ):
        mock_s5.return_value = s5_online
        mock_store_cls.return_value = _patched_store(WORKER_INSTANCES)

        resp = client.get("/api/worker/models")
        data = resp.json()
        # Worker-capable rows show up either way; only worker_ready flips.
        assert len(data) == 2
        for model in data:
            assert model["worker_ready"] is expected_ready


# Edge cases


class TestDiscoveryEdgeCases:

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_empty_registry(self, mock_s5, mock_store_cls, client):
        mock_s5.return_value = True
        mock_store_cls.return_value = _patched_store([])

        resp = client.get("/api/worker/models")
        assert resp.status_code == 200
        assert resp.json() == []

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_only_ollama_in_registry(self, mock_s5, mock_store_cls, client):
        """Ollama never qualifies as worker target."""
        mock_s5.return_value = True
        ollama_only = [
            _ri("ollama-q1", "qwen2.5:7b", runtime="ollama",
                worker_capable=True, worker_status=None),
            _ri("ollama-q2", "qwen2.5:32b", runtime="ollama",
                worker_capable=True, worker_status=None),
        ]
        mock_store_cls.return_value = _patched_store(ollama_only)

        resp = client.get("/api/worker/models")
        assert resp.json() == []

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_only_chat_only_models(self, mock_s5, mock_store_cls, client):
        """worker_capable=False is filtered out even on Heavy runtimes."""
        mock_s5.return_value = True
        chat_only = [
            _ri("trt-x", "nvidia/X", runtime="tensorrt",
                worker_capable=False, worker_status=None),
        ]
        mock_store_cls.return_value = _patched_store(chat_only)

        resp = client.get("/api/worker/models")
        assert resp.json() == []

    @patch("os_organism.M2.service.RegistryStore")
    @patch("os_organism.M2.service.check_s5_available")
    def test_status_unknown_when_worker_status_null(
        self, mock_s5, mock_store_cls, client
    ):
        """NULL worker_status renders as 'unknown' (endpoint default)."""
        mock_s5.return_value = True
        instances = [
            _ri("vllm-x", "nvidia/X", worker_capable=True,
                worker_status=None, default_max_tokens=None,
                worker_context_limit=None),
        ]
        mock_store_cls.return_value = _patched_store(instances)

        resp = client.get("/api/worker/models")
        data = resp.json()
        assert len(data) == 1
        assert data[0]["status"] == "unknown"
        # Endpoint applies default 4096 when default_max_tokens is NULL
        assert data[0]["max_tokens"] == 4096
