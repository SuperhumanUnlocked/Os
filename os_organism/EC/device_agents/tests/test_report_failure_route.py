"""POST /report-failure end to end through the route, docker and store displaced.

The real classifier runs on the logs the fake inspector returns, so a row's
verdict comes from the same code path production takes. The fake inspector
records every attribute the route touches: a removal would show up there.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app.api import failure as failure_module
from os_organism.EC.device_agents.app.platform.linux.container_inspector import (
    DockerInspectResult,
)

CONTAINER = "vllm_test"
SPEC = {
    "profile": {"id": "vllm-test", "model": "nvidia/Test-NVFP4"},
    "defaults": {},
    "exec_template": {},
}
NO_VALID_BACKEND = (
    "ValueError: No valid attention backend found for cuda with head_size: 128, "
    "dtype: torch.bfloat16, kv_cache_dtype: bfloat16"
)


class _Inspector:
    def __init__(self, result, logs):
        self._result = result
        self._logs = logs
        self.calls = []

    def inspect(self, name):
        self.calls.append(("inspect", name))
        return self._result

    def logs_head_tail(self, name):
        self.calls.append(("logs_head_tail", name))
        return self._logs, ""

    def __getattr__(self, attr):
        # Anything else the route reaches for (a removal, a restart) is recorded
        # and answered, so a row can assert it never happened.
        def _record(*args, **kwargs):
            self.calls.append((attr, *args))
            return True
        return _record


class _Store:
    def __init__(self):
        self.upserts = []

    def upsert_failure(self, **kwargs):
        self.upserts.append(kwargs)


def _exited(exit_code=1, oom_killed=False, exists=True):
    return DockerInspectResult(
        container_name=CONTAINER, exists=exists, running=False,
        exit_code=exit_code, oom_killed=oom_killed,
        image_id="sha256:" + "b" * 64,
    )


@pytest.mark.parametrize(
    "inspect,logs,expected",
    [
        pytest.param(
            _exited(), NO_VALID_BACKEND,
            {"ok": True, "signature": "NO_ATTENTION_BACKEND", "severity": "HARD",
             "stored": True},
            id="hard-stored-not-removed",
        ),
        pytest.param(
            _exited(), "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB",
            {"ok": True, "signature": "OOM_KILLED", "severity": "SOFT", "stored": True},
            id="soft-stored-not-removed",
        ),
        pytest.param(
            _exited(137), "Killed",
            {"ok": True, "signature": "UNKNOWN_CRASH", "severity": "SOFT", "stored": False},
            id="unknown-crash-not-stored",
        ),
        pytest.param(
            _exited(exists=False), "",
            {"ok": False, "signature": None, "severity": None, "stored": False},
            id="missing-container",
        ),
    ],
)
def test_report_failure(monkeypatch, inspect, logs, expected):
    inspector = _Inspector(inspect, logs)
    store = _Store()
    monkeypatch.setattr(failure_module, "_inspector", inspector)
    monkeypatch.setattr(failure_module, "_store", store)
    monkeypatch.setattr(failure_module, "load_spec", lambda profile_id: SPEC)
    monkeypatch.setattr(failure_module, "_load_run_manifest", lambda name: {"dtype": "bfloat16"})
    app = FastAPI()
    app.include_router(failure_module.router)

    response = TestClient(app).post("/report-failure", json={
        "profile_id": "vllm-test", "container_name": CONTAINER,
        "reason": "HEALTH_TIMEOUT", "effective_argv": [],
    })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is expected["ok"]
    assert body["signature"] == expected["signature"]
    assert body["severity"] == expected["severity"]
    assert body["store_updated"] is expected["stored"]
    assert len(store.upserts) == (1 if expected["stored"] else 0)
    assert body["container_removed"] is False
    assert {call[0] for call in inspector.calls} <= {"inspect", "logs_head_tail"}


@pytest.mark.parametrize("foreign", [True, False])
def test_development_failure_requires_local_launch(monkeypatch, foreign):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from os_organism.EC.device_agents.app.core import _window, profile_inventory
    from os_organism.EC.device_agents.app.main import app
    from os_organism.EC.device_agents.app.platform.linux import (
        container_inspector as linux,
    )

    inspector = _Inspector(_exited(137, oom_killed=True), "Killed")
    store = _Store()
    monkeypatch.setattr(failure_module, "_store", store)
    monkeypatch.setattr(failure_module, "_inspector", inspector)
    monkeypatch.setattr(failure_module, "_load_run_manifest", lambda _: pytest.fail("foreign manifest"))
    monkeypatch.setattr(failure_module, "load_spec", lambda _: dict(SPEC, qualified=dict(container_name=CONTAINER),
                                                                  metadata=dict(profile_revision="a"*64)))
    monkeypatch.setattr(profile_inventory, "DEVELOPMENT", True)
    monkeypatch.setattr(_window, "service", lambda *a: nullcontext())
    monkeypatch.setattr(_window, "bind", lambda *a: None)
    identity = "b"*64
    check = SimpleNamespace(window=lambda: None, instance=identity)
    monkeypatch.setattr(profile_inventory, "_deployment", lambda: nullcontext((None, None, check)))
    monkeypatch.setattr(linux, "named_container", lambda _: identity)

    def verify(*args, **kwargs):
        if foreign:
            raise PermissionError

    monkeypatch.setattr(linux, "verify_owned", verify)
    response = TestClient(app).post("/report-failure", json=dict(profile_id="vllm-test", container_name=CONTAINER,
                                                                 reason="HEALTH_TIMEOUT"))
    if foreign:
        assert response.status_code == 409 and not inspector.calls and not store.upserts
    else:
        assert response.json()["store_updated"] and len(store.upserts) == 1
