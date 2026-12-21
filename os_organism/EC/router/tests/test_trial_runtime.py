"""In-process Launcher API -> RuntimeManager -> installed generation -> fake daemon."""

import hashlib
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app.core import profile_inventory as inv
from os_organism.EC.device_agents.app.core import resolver
from os_organism.EC.device_agents.app.core._trial_deploy import _receive
from os_organism.EC.device_agents.app.core.models import LiveHeavy, RuntimeState
from os_organism.EC.device_agents.app.main import app
from os_organism.EC.device_agents.tests import test_build as fixtures
from os_organism.EC.profiles import reconcile
from os_organism.EC.router.api import heavy
from os_organism.EC.router.core import _trial as control
from os_organism.EC.router.core.runtime_manager import RuntimeManager

local_assets = fixtures.local_assets
productive_install = fixtures.productive_install
trial = fixtures.trial
installed_trial = fixtures.installed_trial
URL = "http://spark.invalid:8080"
PATH = "/api/heavy/trial"
CID = "d" * 64


@pytest.mark.parametrize(("kind", "reuse"), [("plain", None), ("A", None), ("A", "replace"),
                                              ("plain", "clear"), ("A", "changed")])
def test_assigned_trial(kind, reuse, installed_trial, productive_install, monkeypatch):
    _, _, target, release, candidates = installed_trial
    _, _, _, root, daemon, calls = productive_install
    daemon["name"] = "vllm_one"
    candidate = candidates[kind]
    launch = candidate["launch"]
    model = "fixture" if kind == "plain" else "/model"
    raw = candidate["raw"].encode()
    bundle = hashlib.sha256(raw).hexdigest()
    encode = inv._canonical
    monkeypatch.setenv("TIKTOKEN_RS_CACHE_DIR", "/cache")
    agent = TestClient(app)
    store = MagicMock()
    store.check_before_launch.return_value.blocked = False
    monkeypatch.setattr(resolver, "CapabilityStore", lambda: store)

    def assign(previous=None, *, clear=False, at_commit=None):
        package = raw if previous and not clear else None
        order = dict(target=target, release=release, previous=previous, changed=[],
                     operation="clear" if clear else "assign" if previous else "initialize",
                     launch=launch if package else None, bundle=bundle if package else None)
        exchange = _receive(encode(target), encode(order), package)
        challenge = next(exchange)
        former = (dict(session=previous["session"], generation=previous["generation"])
                  if previous and previous["session"] else None)
        for phase in ("prepare", "commit"):
            request = json.loads(challenge)
            assert phase == request["phase"]
            if phase == "commit" and at_commit:
                at_commit()
            try:
                challenge = exchange.send(encode(dict(authorize=request, former=former)))
            except StopIteration as done:
                assert phase == "commit"
                return json.loads(done.value)
        pytest.fail("missing commit")

    current = assign(assign())
    probe = resolver.linux._survey_run
    physical = resolver.linux.observe_state
    identity = CID

    def inspect(cmd, **kwargs):
        if cmd[0] == "docker" and cmd[3] == "rm" and reuse:
            assert cmd[4:] == [CID] and len(set(kwargs["pass_fds"])) == 2
            with pytest.raises(FileExistsError), inv._deployment():
                pytest.fail("lost installed exclusion")
            if fault == "false-receipt":
                return fixtures.subprocess.CompletedProcess(cmd, 0, (CID+"\n").encode(), b"")
            result = probe(cmd, **kwargs)
            if fault == "busy-after":
                daemon["unit"] = "ActiveState=active\nSubState=running\nJob="
            return result
        if resolver.linux._STATE_FORMAT in cmd:
            owner = daemon["owner"]
            assert daemon["status"] == "exited"
            labels = "|".join(json.dumps(owner[key]) for key in
                              ("profile", "revision", "candidate_session_id", "candidate_bundle_id"))
            row = f"{cmd[-1]}|exited|false|false|false|0|false|no|runc|false|exposed|labels++++|/vllm_one|{labels}\n"
            return fixtures.subprocess.CompletedProcess(cmd, 0, row.encode(), b"")
        if cmd[-1] == "sha256:" + "c"*64:
            return fixtures.subprocess.CompletedProcess(cmd, 0, b'["vllm","serve"]\nnull\n', b"")
        return probe(cmd, **kwargs)

    def dispatch(cmd, **kwargs):
        assert len(set(kwargs["pass_fds"])) == 2
        labels = dict(candidate_session_id=current["session"], candidate_bundle_id=bundle)
        for k, v in labels.items():
            assert f"gepetto.{k}={v}" in (" ".join(cmd) if kind == "plain" else cmd)
        calls.append(cmd)
        owner = dict(id=identity, name="vllm_one", profile="canonical", revision=launch["revision"],
                     image="sha256:" + "c"*64, **labels)
        daemon.update(cid=identity, name=owner["name"], owner=owner, trial_stop=True)
        return SimpleNamespace(stdout=(identity + "\n").encode())

    def observe():
        if not daemon["cid"] or daemon.get("status") == "exited":
            return physical()
        live = []
        if daemon["cid"]:
            owner = daemon["owner"]
            live.append(LiveHeavy(namespace="trial", container_name=owner["name"], profile_id=owner["profile"],
                                  instance_id=daemon["cid"], session_id=owner["candidate_session_id"],
                                  bundle_id=owner["candidate_bundle_id"]))
        return RuntimeState(occupancy="TRIAL" if live else "FREE", ollama="INACTIVE", live=live, live_complete=True)

    monkeypatch.setattr(resolver.linux, "_survey_run", inspect)
    monkeypatch.setattr(resolver.linux, "observe_state", observe)
    monkeypatch.setattr(resolver._trial_runner, "subprocess", SimpleNamespace(run=dispatch))
    monkeypatch.setattr(reconcile, "load_bindings_or_empty",
                        lambda: {"fixture": SimpleNamespace(host="spark.invalid", **target)})
    posts, messages = [], []
    fault = None

    async def get(url, path, **kwargs):
        assert url == URL
        if path == "/info":
            return target
        response = agent.get(path)
        response.raise_for_status()
        return response.json()

    async def post(url, path, body, **kwargs):
        assert url == URL
        posts.append(body)
        response = agent.post(path, json=body)
        response.raise_for_status()
        if path.endswith("/start"):
            if fault == "cancel":
                await heavy.trial_cancel(manager.trial.pending)
            if fault == "lost":
                raise TimeoutError
        return response.json()

    class Connection:
        status = 200

        def __init__(self, host, port, timeout):
            assert (host, port) == ("spark.invalid", 8199)

        def connect(self):
            if fault == "replacement":
                daemon["cid"] = "f"*64

        def request(self, method, path, *args):
            assert self.auto_open is False
            messages.append(path)
            if method == "POST":
                assert json.loads(args[0])["model"] == model
                self.data = dict(choices=[dict(message=dict(content="Hello"))])
            else:
                self.data = dict(data=[dict(id=model)])

        def getresponse(self):
            return self

        def read(self, size):
            return encode(self.data)

        def close(self):
            pass

    monkeypatch.setattr(control, "http", SimpleNamespace(client=SimpleNamespace(HTTPConnection=Connection)))
    monkeypatch.setattr(control, "agent_get", get)
    monkeypatch.setattr(control.v2, "agent_get", get)
    monkeypatch.setattr(control, "agent_post", post)
    health = SimpleNamespace(timeout_sec=10, backoff_sec=[])
    config = SimpleNamespace(runtime_target=SimpleNamespace(agent=SimpleNamespace(endpoint=URL)),
                             runtimes=SimpleNamespace(heavy=SimpleNamespace(health_defaults=health)))
    manager = RuntimeManager(config, URL, read_ollama=AsyncMock(return_value=SimpleNamespace(active=False)))
    monkeypatch.setattr(manager, "get_profiles", lambda: [])
    monkeypatch.setattr(manager, "_heavy_rows", lambda: [])
    manager.reconcile_control([])
    rows = [dict(device="spark", runtime="vllm", runtime_version="1.2.3",
                 runtime_profile_id="canonical", profile_revision=launch["revision"])]
    manager.trial = control.TrialControl(manager, lambda: rows)
    monkeypatch.setattr(heavy, "_runtime_manager", manager)
    router = FastAPI()
    router.include_router(heavy.router)

    def status():
        for _ in range(200):
            response = ui.get(PATH)
            assert response.status_code == 200
            state = response.json()
            if not state.get("pending"):
                return state
            time.sleep(0.01)
        pytest.fail("operation never settled")

    def begin(selection):
        assert ui.post(PATH+"/start", json=selection).status_code == 202
        return status()

    with TestClient(router) as ui:
        assert resolver.describe_trial()["start"]["candidate_session_id"] == current["session"]
        initial = status()
        assert initial["selection"], initial
        selected = initial["selection"]
        assert selected and selected["candidate_session_id"] == current["session"]
        assert ui.post(PATH+"/start", json=dict(selected, argv=[])).status_code == 422
        current = assign(current)
        assert begin(selected)["problem"] and not posts
        assert ui.post("/api/heavy/refresh").is_success
        selected = status()["selection"]
        state = begin(selected)
        assert state["ready"], (state, posts, calls)
        instance = state["live"]
        assert instance["expected_instance_id"] == CID
        assert posts[0]["candidate_session_id"] == current["session"] == instance["candidate_session_id"]
        assert messages == ["/v1/models", "/v1/chat/completions"]
        if reuse:
            daemon["status"] = "exited"
            vacant = agent.get("/runtime/v2/state").json()
            assert vacant["occupancy"] == "FREE" and vacant["live"] == [] and daemon["cid"] == CID
            if reuse == "replace":
                pointer = root / "candidate_current"
                for change in (dict(policy="always"), dict(profile="unrelated"), dict(revision="0"*64),
                               dict(candidate_session_id="1"*64), dict(candidate_bundle_id="2"*64)):
                    with monkeypatch.context() as patch:
                        patch.setitem(daemon, "owner", daemon["owner"] | change)
                        with pytest.raises(resolver.linux.OwnershipConflict):
                            assign(current)
                with monkeypatch.context() as patch:
                    def substitute():
                        patch.setitem(daemon, "cid", "a"*64)
                        patch.setitem(daemon["owner"], "id", "a"*64)

                    with pytest.raises(PermissionError, match="container changed"):
                        assign(current, at_commit=substitute)
                    assert daemon["cid"] == "a"*64
                with monkeypatch.context() as patch:
                    with pytest.raises(inv.HeavyRefusal):
                        assign(current, at_commit=lambda: patch.setitem(daemon, "status", "running"))
                assert len(calls) == 1 and not daemon["removed"]
                fault = "false-receipt"
                with pytest.raises(PermissionError, match="name reuse refused"):
                    assign(current)
                assert pointer.read_text() == current["generation"] and daemon["cid"] == CID
                fault = None
            if reuse == "clear":
                current = assign(current, clear=True)
                assert not daemon["cid"] and current["state"] == "EMPTY"
            if reuse == "changed":
                # A successful rm alone must not publish a pointer. A fresh
                # survey must catch even idle Ollama after the removal.
                inactive = daemon["unit"]
                fault = "busy-after"
                with pytest.raises(inv.HeavyRefusal):
                    assign(current)
                assert (root / "candidate_current").read_text() == current["generation"]
                assert not daemon["cid"]
                daemon["unit"] = inactive
                fault = None
                assert ui.post("/api/heavy/refresh").is_success
                assert begin(selected)["ready"]
                daemon["status"] = "exited"
                launch = candidates["B"]["launch"]
                raw = candidates["B"]["raw"].encode()
                bundle = hashlib.sha256(raw).hexdigest()
                rows[0]["profile_revision"] = launch["revision"]
            current = assign(current)
            assert current["session"] != instance["candidate_session_id"]
            assert (current["bundle"] != instance["candidate_bundle_id"]) == (reuse == "changed")
            assert ui.post("/api/heavy/refresh").is_success
            fresh = status()
            assert fresh["selection"] and fresh["selection"]["candidate_session_id"] == current["session"], fresh
            assert agent.post("/runtime/v2/heavy/start", json=posts[0]).status_code == 409
            identity = "e"*64
            successor = begin(fresh["selection"])
            assert successor["ready"] and successor["live"]["expected_instance_id"] == identity
            removals = 2 if reuse == "changed" else 1
            assert [c[3:] for c in calls if c[3] in ("stop", "rm")] == [["rm", CID]] * removals
            assert daemon["removed"][-1][1] < daemon["surveys"]
            assert ui.post(PATH+"/stop", json=instance).status_code == 409
            assert ui.post(PATH+"/chat", json=dict(instance=instance, prompt="old")).status_code == 409
            old = control.Instance(**instance)
            assert agent.post("/runtime/v2/heavy/stop", json=old.stop()).json() == {
                "outcome": "OFF", "instance_id": CID}
            assert daemon["cid"] == identity and len(posts) == removals + 1
            return
        manager.trial.ready = None
        assert ui.post("/api/heavy/refresh").is_success and status()["ready"]
        chat = dict(instance=instance, prompt="Test")
        assert ui.post(PATH+"/chat", json=chat).json() == dict(instance=instance, content="Hello")
        fault = "replacement"
        count = len(messages)
        assert ui.post(PATH+"/chat", json=chat).status_code == 409
        assert len(messages) == count
        assert ui.post(PATH+"/stop", json=instance).status_code == 409 and len(posts) == 1
        daemon["cid"] = CID
        fault = None
        assert ui.post(PATH+"/stop", json=instance).json()["outcome"] == "OFF"
        assert posts[-1]["expected_instance_id"] == CID
        fault = "cancel"
        assert begin(selected)["live"] is None and len(posts) == 4
        fault = "lost"
        state = begin(selected)
        assert not state["ready"] and state["problem"] and len(posts) == 5
        rows.clear()
        (root / "candidate_current").write_bytes(b"damaged")
        assert status()["live"] == instance
        assert ui.post(PATH+"/stop", json=instance).json()["outcome"] == "OFF"
        assert not manager.can_start()
        assert not daemon["cid"] and len(posts) == 6
