"""
Tests for Dynamic LLM Endpoint (M2 side).

S5 RunRequest model tests are in EC/workerbee/tests/test_run_request_endpoint.py
(AD-3.8: M2 must not import EC.workerbee).

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

from unittest.mock import MagicMock, patch

import pytest

from os_organism.config.errors import RuntimeEndpointProjectionError
from os_organism.config.models import RuntimeTargetConfig
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import ProductiveRegistryRefused, RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.M2.service import _get_fresh_store, _resolve_llm_endpoint, app, health

pytestmark = [
    pytest.mark.os_organism_proof("m2.config_dynamic_endpoint.oracle"),
    pytest.mark.os_organism_proof("m2.s5_forwarding.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

TS = "2026-03-22T12:00:00+00:00"


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "test.db"
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


def _add_instance(store, pid, model_id, runtime="vllm", endpoint="http://127.0.0.1:8001", **kw):
    """`client_id` defaults to `internal_2` (Spark slot) since Migration 005
    enforces NOT NULL on the column.
    """
    kw.setdefault("client_id", "internal_2")
    store.add_instance(RuntimeInstance(
        runtime_profile_id=pid,
        model_id=model_id,
        runtime=runtime,
        device=kw.pop("device", "spark"),
        endpoint=endpoint,
        last_updated=TS,
        registered_at=TS,
        **kw,
    ))


def _seed(store):
    """Seed: 2 heavy instances (vllm port 8001, trt port 8002), 1 ollama."""
    _add_instance(store, "vllm-qwen32b-nvfp4", "nvidia/Qwen3-32B-NVFP4",
                  runtime="vllm", endpoint="http://127.0.0.1:8001")
    _add_instance(store, "trt-qwen32b-nvfp4", "nvidia/Qwen3-32B-NVFP4",
                  runtime="tensorrt", endpoint="http://127.0.0.1:8002")
    _add_instance(store, "ollama-qwen2.5:32b", "qwen2.5:32b",
                  runtime="ollama", endpoint=None)


def _seed_trailing_slash(store):
    """Seed: 1 vllm instance whose endpoint carries a trailing slash."""
    _add_instance(store, "vllm-test", "test/model",
                  runtime="vllm", endpoint="http://127.0.0.1:8001/")


def _runtime_target(host: str = "192.168.50.151") -> RuntimeTargetConfig:
    return RuntimeTargetConfig(
        endpoint=f"http://{host}:8000",
        health_defaults={"backoff_sec": [1], "timeout_sec": 30},
    )


class TestResolveLlmEndpoint:

    def test_no_running_heavy_returns_none(self, store):
        _seed(store)
        ep = _resolve_llm_endpoint(store, _runtime_target())
        assert ep is None

    def test_no_store_returns_none(self):
        ep = _resolve_llm_endpoint(None)
        assert ep is None

    @pytest.mark.parametrize(
        "seed, pid, host, expected",
        [
            (_seed_trailing_slash, "vllm-test", "192.168.50.151",
             "http://192.168.50.151:8001/v1"),
            (_seed, "vllm-qwen32b-nvfp4", "192.168.50.151",
             "http://192.168.50.151:8001/v1"),
            (_seed, "vllm-qwen32b-nvfp4", "127.0.0.1",
             "http://127.0.0.1:8001/v1"),
            # Registry-owned port 8002 is preserved.
            (_seed, "trt-qwen32b-nvfp4", "192.168.50.151",
             "http://192.168.50.151:8002/v1"),
        ],
        ids=[
            "endpoint_trailing_slash_normalized",
            "running_vllm_projects_target_address",
            "loopback_target_projects_loopback",
            "running_trt_port_preserved",
        ],
    )
    def test_endpoint_trailing_slash_normalized(self, store, seed, pid, host, expected):
        seed(store)
        store.update_status(pid, "LOADING")
        store.update_status(pid, "RUNNING")
        ep = _resolve_llm_endpoint(store, _runtime_target(host))
        assert ep == expected

    def test_multi_active_returns_deterministic_first_by_profile_id(
        self, store,
    ):
        """Data layer allows multiple RUNNING Heavies per device. M² is
        interim single-Heavy routing and resolves via
        get_running_heavy_instance, which returns the first match
        ordered by runtime_profile_id.

        Seed has 'trt-qwen32b-nvfp4' and 'vllm-qwen32b-nvfp4'. After
        both are RUNNING, M² must deterministically pick 'trt-...'
        (alphabetically first) regardless of which one transitioned
        last. Per-client routing is a future architectural step.
        """
        _seed(store)
        store.update_status("vllm-qwen32b-nvfp4", "LOADING")
        store.update_status("vllm-qwen32b-nvfp4", "RUNNING")
        assert _resolve_llm_endpoint(
            store, _runtime_target()
        ) == "http://192.168.50.151:8001/v1"

        # Bring trt RUNNING too. Pre-7-α vllm would have been demoted;
        # post-7-α both stay RUNNING.
        store.update_status("trt-qwen32b-nvfp4", "LOADING")
        store.update_status("trt-qwen32b-nvfp4", "RUNNING")
        assert store.get_instance("vllm-qwen32b-nvfp4").runtime_status == "RUNNING"
        assert store.get_instance("trt-qwen32b-nvfp4").runtime_status == "RUNNING"

        assert _resolve_llm_endpoint(
            store, _runtime_target()
        ) == "http://192.168.50.151:8002/v1"

    def test_exception_returns_none(self, store):
        """Store exception → None (fire-and-forget)."""
        broken_store = MagicMock()
        broken_store.get_running_heavy_instance.side_effect = Exception("DB locked")
        ep = _resolve_llm_endpoint(broken_store)
        assert ep is None

    def test_invalid_registry_endpoint_is_not_target_unavailable(self, store):
        secret = "synthetic-secret-not-a-url"
        _add_instance(
            store, "vllm-invalid", "test/model",
            runtime="vllm", endpoint=secret,
        )
        store.update_status("vllm-invalid", "LOADING")
        store.update_status("vllm-invalid", "RUNNING")

        with pytest.raises(RuntimeEndpointProjectionError) as raised:
            _resolve_llm_endpoint(store, _runtime_target())

        assert secret not in str(raised.value)

    def test_running_instance_no_endpoint_returns_none(self):
        """Running instance with empty endpoint → None."""
        running = RuntimeInstance(
            runtime_profile_id="vllm-test", model_id="test/model",
            runtime="vllm", device="spark", endpoint="",
            runtime_status="RUNNING", client_id="internal_2",
            last_updated=TS, registered_at=TS,
        )
        mock_store = MagicMock()
        mock_store.get_running_heavy_instance.return_value = running
        ep = _resolve_llm_endpoint(mock_store, _runtime_target())
        assert ep is None
        mock_store.get_running_heavy_instance.assert_called_once_with("spark")


@pytest.mark.tier_b
class TestForwardToS5Payload:

    @patch("os_organism.M2.flow.execution_router.httpx2.post")
    def test_payload_includes_llm_endpoint(self, mock_post):
        from os_organism.M2.flow.execution_router import forward_to_s5

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True}
        mock_post.return_value = mock_resp

        forward_to_s5(
            s5_base_url="http://fake:8300",
            task="test",
            model_id="test_profile",
            correlation_id="corr-1",
            bundle={"profile": {}, "permissions": {}, "limits": {}},
            llm_endpoint="http://192.168.50.151:8001/v1",
        )

        call_kwargs = mock_post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
        assert payload["llm_endpoint"] == "http://192.168.50.151:8001/v1"

    @patch("os_organism.M2.flow.execution_router.httpx2.post")
    def test_payload_omits_llm_endpoint_when_none(self, mock_post):
        from os_organism.M2.flow.execution_router import forward_to_s5

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True}
        mock_post.return_value = mock_resp

        forward_to_s5(
            s5_base_url="http://fake:8300",
            task="test",
            model_id="test_profile",
            correlation_id="corr-1",
            bundle={"profile": {}, "permissions": {}, "limits": {}},
            llm_endpoint=None,
        )

        call_kwargs = mock_post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")
        assert "llm_endpoint" not in payload


# BL-168 AP-2b-2 -- `/health` and the per-request opener against real
# RegistryStore refusals. Scratch roots only; the marker is a scratch file.

_MARKER_NAME = "gepetto-productive-state-root.json"
_MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'


def _tree(root):
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*")) if p.is_file()
    }


class TestHealthIsTruthful:
    """200 `healthy` with the count iff the Registry M² routes from is
    readable; otherwise 503 `unhealthy` with the refusal code."""

    @pytest.fixture
    def default_db(self, tmp_path, monkeypatch):
        """Point the default `RegistryStore()` at a scratch path."""
        import sys

        db = tmp_path / "state" / "registry" / "registry.db"
        monkeypatch.setattr(
            sys.modules[RegistryStore.__module__], "_DEFAULT_DB_PATH", db)
        return db

    @staticmethod
    def _get():
        """The `/health` handler's answer as (HTTP status, body text, JSON).
        Called directly: a 200 is the plain dict FastAPI serialises, a refusal
        the explicit 503 response object."""
        import asyncio
        import json
        from types import SimpleNamespace

        answer = asyncio.run(health())
        if isinstance(answer, dict):
            text = json.dumps(answer)
            return SimpleNamespace(status_code=200, text=text, json=lambda: answer)
        text = answer.body.decode("utf-8")
        return SimpleNamespace(
            status_code=answer.status_code, text=text,
            json=lambda: json.loads(text))

    @staticmethod
    def _migrated(db):
        db.parent.mkdir(parents=True, exist_ok=True)
        apply_registry_migrations(db)
        return RegistryStore(db)

    def test_a_reachable_registry_with_zero_workers_is_healthy(self, default_db):
        self._migrated(default_db).close()
        response = self._get()
        assert response.status_code == 200
        assert response.json() == {"status": "healthy", "worker_eligible_count": 0}

    def test_a_reachable_registry_counts_its_worker_eligible_rows(self, default_db):
        store = self._migrated(default_db)
        _add_instance(store, "w1", "m/one", worker_capable=True)
        _add_instance(store, "w2", "m/two", runtime="tensorrt",
                      endpoint="http://127.0.0.1:8002", worker_capable=True)
        _add_instance(store, "o1", "ollama:x", runtime="ollama", endpoint=None,
                      worker_capable=True)  # Ollama never counts
        _add_instance(store, "n1", "m/three", endpoint="http://127.0.0.1:8003",
                      worker_capable=False)
        store.close()
        response = self._get()
        assert response.status_code == 200
        assert response.json() == {"status": "healthy", "worker_eligible_count": 2}

    def test_a_missing_registry_is_unhealthy_and_stays_missing(
        self, default_db, tmp_path, caplog
    ):
        response = self._get()
        assert response.status_code == 503
        assert response.json() == {
            "status": "unhealthy", "worker_eligible_count": None,
            "registry_error": "REGISTRY_MISSING",
        }
        assert str(tmp_path) not in response.text  # no path in the open body
        assert "REGISTRY_MISSING" in caplog.text
        assert not default_db.parent.parent.exists()

    def test_a_marked_productive_root_is_unhealthy_and_untouched(
        self, default_db, caplog
    ):
        """Non-vacuous: the very same DB answers 200 until the marker lands,
        so the 503 is the X2 refusal of this (non-production) code."""
        self._migrated(default_db).close()
        assert self._get().status_code == 200
        state = default_db.parent.parent
        (state / _MARKER_NAME).write_text(_MARKER, encoding="utf-8")
        before = _tree(state)
        response = self._get()
        assert response.status_code == 503
        assert response.json()["registry_error"] == "NOT_PRODUCTION_ROOT"
        assert response.json()["status"] == "unhealthy"
        assert "NOT_PRODUCTION_ROOT" in caplog.text
        assert _tree(state) == before

    @pytest.mark.parametrize("reason", ["GENERATION_FROZEN", "GENERATION_INCOMPLETE", "FOREIGN_GENERATION"])
    def test_a_generation_refusal_keeps_its_own_code(self, default_db, monkeypatch, caplog, reason):
        """The open guard raises a store-generation refusal unchanged;
        /health reports its code, not REGISTRY_UNAVAILABLE."""
        from pathlib import Path

        from os_organism.EC.registry import store as registry_store
        from os_organism.persistence import state_root as sr

        self._migrated(default_db).close()
        marker = sr.ProductiveMarker(default_db.parent.parent / sr.PRODUCTIVE_MARKER_NAME, True, "valid")

        def refused(path):
            raise sr.GenerationRefused(Path(path), marker, sr.MarkedStateReason[reason], "scratch")

        monkeypatch.setattr(registry_store, "admit_state_path", refused)
        response = self._get()
        assert response.status_code == 503
        assert response.json() == {
            "status": "unhealthy", "worker_eligible_count": None, "registry_error": reason,
        }
        assert reason in caplog.text

    def test_any_other_registry_failure_is_unavailable(self, default_db, monkeypatch):
        import sqlite3

        self._migrated(default_db).close()

        def locked(self):
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(RegistryStore, "list_instances", locked)
        response = self._get()
        assert response.status_code == 503
        assert response.json()["registry_error"] == "REGISTRY_UNAVAILABLE"

    def test_the_per_request_opener_names_a_missing_registry(self, default_db, caplog):
        """A missing dev registry: control flow unchanged (None), the warning
        carries the code."""
        assert _get_fresh_store() is None
        assert "Failed to open Registry DB (non-fatal): REGISTRY_MISSING:" in caplog.text

    def test_the_per_request_opener_raises_a_productive_refusal(self, default_db):
        """A registry this code may not open is never worded as "unavailable"."""
        self._migrated(default_db).close()
        (default_db.parent.parent / _MARKER_NAME).write_text(_MARKER, encoding="utf-8")
        with pytest.raises(ProductiveRegistryRefused):
            _get_fresh_store()


def test_openapi_version_is_the_own_release_label():
    """F205-48: the M2 app's OpenAPI `info.version` (what `/openapi.json`
    serves) is the own-release label, not a literal."""
    from os_organism.persistence import state_root

    assert app.openapi()["info"]["version"] == app.version == state_root.release_label()
    assert app.version == "development"  # this suite runs from a proven checkout
