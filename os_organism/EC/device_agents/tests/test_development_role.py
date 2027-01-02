"""Run the Development ASGI lifespan and route table without a real listener."""

import importlib.util
import json

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app import __version__, main
from os_organism.EC.device_agents.app.core import (
    profile_inventory,
    resolver,
    spec_loader,
)
from os_organism.EC.device_agents.app.core.models import RuntimeState


@pytest.mark.parametrize("mixed", [False, True])
def test_development_startup_and_shared_surface(tmp_path, monkeypatch, mixed):
    root = tmp_path / "development"
    cwd = root / "device-agent/current"
    identity = root / "device-agent/config/identity.json"
    identity.parent.mkdir(parents=True)
    identity.write_text(json.dumps(dict(client_id="internal_2", device_id="spark", agent_id="test")))
    specs = root / "profiles/current/specs"
    scripts = specs.parent / "scripts"
    for folder in (cwd, specs, scripts, root / "home", root / "tmp"):
        folder.mkdir(parents=True)
    if mixed:
        (specs / "profile.yaml").touch()
    monkeypatch.chdir(cwd)
    paths = dict(HOME=root / "home", TMPDIR=root / "tmp", OS_ORGANISM_IDENTITY_FILE=identity,
                 OS_ORGANISM_SPECS_DIR=specs, OS_ORGANISM_SCRIPTS_DIR=scripts)
    for key, path in paths.items():
        monkeypatch.setenv(key, str(path))
    monkeypatch.setattr(profile_inventory, "_DEV_ROOT", root)
    monkeypatch.setattr(profile_inventory, "DEVELOPMENT", True)
    monkeypatch.setattr(spec_loader, "SPECS_DIR", specs)
    spec = importlib.util.spec_from_file_location(main.__package__ + ".isolated", main.__file__)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(profile_inventory, "_agent_release", lambda: b"verified")
    monkeypatch.setattr(profile_inventory, "_installed_profiles", lambda: ())
    monkeypatch.setattr(module, "CapabilityStore", lambda: type("Store", (), {
        "purge_false_attention_entries": lambda self: 0})())
    monkeypatch.setattr(module.host_facts, "start_reading", lambda: None)
    monkeypatch.setattr(resolver, "runtime_state", lambda: RuntimeState(
        occupancy="FREE", live_complete=True, trial={"state": "EMPTY"}, ollama="INACTIVE"))
    from os_organism.EC.device_agents.app.platform.linux import _services

    from .test_window import _systemd

    active = {_services.DEV: dict(ActiveState="active", SubState="running")}
    monkeypatch.setattr(_services, "command", _systemd([], active))
    with TestClient(module.app) as client:
        assert client.get("/health").json()["version"] == __version__
        assert client.get("/info").json()["client_id"] == "internal_2"
        reply = client.get("/runtime/v2/state")
        assert reply.headers.get("X-Os-Startup") == "1"
        assert reply.json()["operations"] == RuntimeState().operations and reply.json()["live_complete"]
        with monkeypatch.context() as blocked:
            blocked.setattr(_services, "command", _systemd(["7 docker.socket stop waiting"], active))
            blocked.setattr(resolver, "runtime_state", lambda: pytest.fail("unverified Docker"))
            assert not client.get("/runtime/v2/state").json()["live_complete"]
            blocked.setattr(resolver, "describe_trial", lambda **kw: pytest.fail("unverified Docker"))
            assert client.get("/runtime/v2/trial").status_code == 424
            assert client.get("/runtime/workload/test/observation").json()["presence"] == "INDETERMINATE"
            assert client.get("/runtime/container/test/running").json()["running"] is False
        assert client.get("/openapi.json").json()["paths"] == main.app.openapi()["paths"]
        assert client.get("/runtime/v2/startup").status_code == 409
        assert client.post("/runtime/v2/ollama/start").status_code == 409
        assert client.post("/runtime/ollama/stop").status_code == 409
        assert client.post("/exec-script").status_code == 404
    for key in paths:
        with monkeypatch.context() as override:
            override.setenv(key, str(tmp_path))
            with pytest.raises(RuntimeError, match="Development layout"), TestClient(module.app):
                pass
