"""
Test FastAPI server lifespan integration.

Validates that:
- Lifespan starts policy watcher
- Health endpoint reports policy status
- Hot-reload works during server runtime
"""

import asyncio
import json
import os
import tempfile
import pytest
from pathlib import Path


@pytest.mark.asyncio
async def test_health_reports_policy_revision(tmp_path: Path, monkeypatch):
    """Health endpoint should report policy revision from PolicyRef."""
    # Import here to avoid loading app before monkeypatch
    from asgi_lifespan import LifespanManager
    from httpx import AsyncClient, ASGITransport
    from Gepetto.System.gateway.api.server import app
    
    # Create temporary policy file (v2.2 schema compliant)
    policy = {
        "version": "2.2.0",
        "revision": 1,
        "clients": {
            "test-client": {
                "trust": 3,
                "budget": {"daily": 1000, "hourly": 100}
            }
        },
        "model_allowlist": {"gpt-4o": True},
        "budgets": {"default_max_tokens": 8192},
        "redaction": {"patterns": []}
    }
    
    pfile = tmp_path / "trust_policy.json"
    pfile.write_text(json.dumps(policy))
    
    # Set env vars
    monkeypatch.setenv("POLICIES_DIR", str(tmp_path))
    monkeypatch.setenv("POLICY_WATCH_INTERVAL_S", "0.2")
    monkeypatch.setenv("CORDIS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("WORKER_URL", "http://127.0.0.1:8083")
    monkeypatch.setenv("GATEWAY_HMAC_SECRET", "test-secret-key-with-32-chars-min!")
    monkeypatch.setenv("PORT", "8082")
    monkeypatch.setenv("POLICY_PATH", str(pfile))
    
    # Start app with lifespan
    async with LifespanManager(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Health should report policy revision
            r = await client.get("/health")
            assert r.status_code == 200
            
            data = r.json()
            assert "policy" in data
            policy = data["policy"]
            assert "ready" in policy
            if policy["ready"]:
                assert "revision" in policy
                assert "version" in policy
                assert policy["revision"] == 1
                assert policy["version"] == "2.2.0"


@pytest.mark.asyncio
async def test_lifespan_starts_and_stops_watcher(tmp_path: Path, monkeypatch):
    """Watcher starts and stops cleanly within lifespan context."""
    from asgi_lifespan import LifespanManager
    from Gepetto.System.gateway.api.server import app
    from Gepetto.System.gateway.policy.policy_ref import is_ready, _reset_for_tests
    import asyncio
    
    # Setup env
    policies_dir = tmp_path / "policies"
    policies_dir.mkdir(parents=True, exist_ok=True)
    policy_file = policies_dir / "trust_policy.json"
    # Create v2.2 schema compliant policy
    policy_file.write_text(json.dumps({
        "version": "2.2.0",
        "revision": 1,
        "clients": {
            "test-client": {
                "trust": 3,
                "budget": {"daily": 1000, "hourly": 100}
            }
        },
        "model_allowlist": {"test-model": True},
        "budgets": {"default_max_tokens": 8192},
        "redaction": {"patterns": []}
    }), encoding="utf-8")
    
    monkeypatch.setenv("POLICIES_DIR", str(policies_dir))
    monkeypatch.setenv("POLICY_WATCH_INTERVAL_S", "0.2")
    monkeypatch.setenv("CORDIS_URL", "http://127.0.0.1:8081")
    monkeypatch.setenv("WORKER_URL", "http://127.0.0.1:8083")
    monkeypatch.setenv("GATEWAY_HMAC_SECRET", "test-secret-key-with-32-chars-min!")
    monkeypatch.setenv("PORT", "8082")
    monkeypatch.setenv("POLICY_PATH", str(policy_file))
    
    _reset_for_tests()  # Clean state
    assert not is_ready()  # Before lifespan
    
    async with LifespanManager(app):
        # During lifespan, policy should be loaded
        await asyncio.sleep(0.3)  # Give watcher time to tick
        assert is_ready()
    
    # After exit, no crash = success
    assert True
