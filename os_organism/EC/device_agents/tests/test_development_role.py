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
def test_development_startup_and_read_only_surface(tmp_path, monkeypatch, mixed):
    root = tmp_path / "development"
    cwd = root / "device-agent/current"
    identity = root / "device-agent/config/identity.json"
    identity.parent.mkdir(parents=True)
    identity.write_text(json.dumps(dict(client_id="internal_2")))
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
    monkeypatch.setattr(module, "CapabilityStore", lambda: pytest.fail("unexpected store access"))
    monkeypatch.setattr(module.host_facts, "start_reading", lambda: pytest.fail("unexpected worker"))
    monkeypatch.setattr(resolver, "runtime_state", lambda: RuntimeState(
        occupancy="FREE", live_complete=True, trial={"state": "EMPTY"}, ollama="INACTIVE"))
    with TestClient(module.app) as client:
        assert client.get("/health").json()["version"] == __version__
        assert client.get("/info").json()["client_id"] == "internal_2"
        reply = client.get("/runtime/v2/state")
        assert (reply.headers.get("X-Os-Startup") == "1") is mixed
        assert client.get("/runtime/v2/startup").status_code == (409 if mixed else 404)
        state = reply.json()
        assert state["trial"]["state"] == "EMPTY"
        assert {k for k, v in state["operations"].items() if v} == ({"workload", "trial"} if mixed else set())
        assert {r.path for r in module.app.routes if r.path.startswith("/runtime/v2/trial")} == (
            {"/runtime/v2/trial", "/runtime/v2/trial/guard"} if mixed else set())
        for route in ("/runtime/v2/heavy/start", "/runtime/v2/heavy/stop", "/runtime/v2/ollama/start",
                      "/runtime/ollama/stop", "/exec-script", "/resolve", "/report-failure"):
            assert client.post(route).status_code == 404
    for key in paths:
        with monkeypatch.context() as override:
            override.setenv(key, str(tmp_path))
            with pytest.raises(RuntimeError, match="Development layout"), TestClient(module.app):
                pass
