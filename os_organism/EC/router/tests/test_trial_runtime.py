"""In-process Launcher API -> RuntimeManager -> installed generation -> fake daemon."""

import asyncio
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
from os_organism.EC.device_agents.deploy import _window_trial as pl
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


@pytest.mark.parametrize(("kind", "reuse"), [("plain", None), ("A", None), ("A", "replace"), ("A", "window"),
                                              ("plain", "clear"), ("A", "changed")])
def test_assigned_trial(kind, reuse, installed_trial, productive_install, monkeypatch):
    _, _, target, release, candidates = installed_trial
    _, _, _, root, daemon, calls = productive_install
    daemon["name"] = "vllm_one"
    candidate = candidates[kind]
    launch = candidate["launch"]
    development = reuse == "window"
    channel_url = "http://127.0.0.1:18001" if development else URL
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
            assert cmd[3:-1] == ["image", "inspect", "--format", "{{json .Id}}\n{{json .Config}}"]
            raw = json.dumps(cmd[-1]) + '\n{"Entrypoint":["vllm","serve"]}\n'
            return fixtures.subprocess.CompletedProcess(cmd, 0, raw.encode(), b"")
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
    posts, messages, payloads = [], [], []
    fault = None

    async def get(url, path, **kwargs):
        assert url == channel_url
        if path == "/info":
            return dict(target, release_id=release, agent_version="1.0.43", profile_bundle_id="b"*64)
        if development and path.endswith("/guard"):
            stream = SimpleNamespace(get_extra_info=lambda _: SimpleNamespace(getpeername=lambda: ("127.0.0.1", 18001)))
            await kwargs["trace"]("connection.connect_tcp.complete", {"return_value": stream})
        response = agent.get(path)
        response.raise_for_status()
        data = response.json()
        if path.endswith("/trial"):
            data["_protection"] = response.headers["X-Os-Trial-Protection"]
            assert data["_protection"] == ("plain" if kind == "plain" else "d10")
        if development and path.endswith("/state"):
            data["_startup"] = response.headers["X-Os-Startup"] == "1"
        return data

    async def post(url, path, body, **kwargs):
        assert url == URL
        posts.append(body)
        response = agent.post(path, json=body)
        response.raise_for_status()
        if path.endswith("/start"):
            pending = await manager.trial.status()
            assert pending["assignment_detail"].candidate_session_id == body["candidate_session_id"]
            assert pending["pending"] and not pending["ready"]
            if fault == "cancel":
                await heavy.trial_cancel(manager.trial.pending)
            if fault == "lost":
                raise TimeoutError
        return response.json()

    class Connection:
        status = 200

        def __init__(self, host, port, timeout):
            assert (host, port) == (("127.0.0.1", 18199) if development else ("spark.invalid", 8199))
            self.sock = MagicMock()

        def connect(self):
            if fault == "replacement":
                daemon["cid"] = "f"*64

        def request(self, method, path, *args):
            assert self.auto_open is False
            messages.append(path)
            if method == "POST":
                payloads.append(json.loads(args[0]))
                assert payloads[-1]["model"] == model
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
    monkeypatch.setattr(control._cold, "agent_get", get)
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
    class Window:
        url = channel_url
        model = ("127.0.0.1", 18199)
        endpoint = URL
        port = 8199
        listening = True
        item = dict(release=release, version="1.0.43", bundle="b"*64)

        guard_connecting = None
        _agent_request = pl.Window._agent_request
        guard_request = pl.Window.guard_request
        progress_connecting = None
        progress_request = pl.Window.progress_request

        async def _channel_check(self):
            if fault == "disconnect":
                raise PermissionError

        async def request(self, op, **args):
            if op == "survey":
                state = await get(channel_url, "/runtime/v2/state")
                return dict(trial=state["trial"], instance=daemon["cid"])
            return await post(URL, "/runtime/v2/heavy/" + op, args["body"])

    window = Window() if development else None
    if development:
        window.target = target
        snapshots = []

        async def read_startup(url, raw, channel):
            async with channel.progress_request() as trace:
                sock = SimpleNamespace(getpeername=lambda: ("127.0.0.1", 18001))
                stream = SimpleNamespace(get_extra_info=lambda _: sock)
                await trace("connection.connect_tcp.complete", {"return_value": stream})
                response = agent.get("/runtime/v2/startup", headers={"X-Os-Startup": raw})
                result = control._startup.Snapshot.model_validate(response.json())
                snapshots.append((url, json.loads(raw)["owner"]))
                return result

        monkeypatch.setattr(control._startup, "pull", read_startup)
    manager.trial = control.TrialControl(manager, lambda: rows, window=window)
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
        turn = dict(role="user", content="Test")
        chat = dict(instance=instance, model=model, messages=[dict(role="user", content="failed"), turn],
                    max_tokens=4096)
        assert status()["model"] == model
        assert posts[0]["candidate_session_id"] == current["session"] == instance["candidate_session_id"]
        assert messages == ["/v1/models", "/v1/chat/completions"]
        if development:
            assert snapshots and snapshots[0][0] == channel_url
            assert snapshots[0][1]["instance"] == CID and snapshots[0][1]["session"] == current["session"]
            assert window.progress_connecting is None and window.progress_socket is None
            assert ui.post(PATH+"/chat", json=chat).json()["content"] == "Hello"
            manager.trial.ready = None
            ui.portal.call(manager.trial.reconnect)
            assert status()["ready"] and len(posts) == 1
            count = len(messages)
            window.port += 1
            assert ui.post(PATH+"/chat", json=chat).status_code == 409
            window.port -= 1
            fault = "disconnect"
            assert ui.post(PATH+"/chat", json=chat).status_code == 409
            assert len(messages) == count
            fault = None
            assert ui.post(PATH+"/stop", json=instance).json()["outcome"] == "OFF"
            assert posts[-1]["expected_instance_id"] == CID and len(posts) == 2
            assert assign(current, clear=True)["state"] == "EMPTY"
            return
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
            assert ui.post(PATH+"/chat", json=chat).status_code == 409
            old = control.Instance(**instance)
            assert agent.post("/runtime/v2/heavy/stop", json=old.stop()).json() == {
                "outcome": "OFF", "instance_id": CID}
            assert daemon["cid"] == identity and len(posts) == removals + 1
            return
        manager.trial.ready = None
        assert ui.post("/api/heavy/refresh").is_success and status()["ready"]
        assert len(posts) == 1
        for damage in (dict(messages=[turn]*51), dict(messages=[dict(role="system", content="x")]),
                       dict(max_tokens=16385), dict(messages=[dict(role="assistant", content="a"*99999), turn])):
            assert ui.post(PATH+"/chat", json=chat | damage).status_code == 422
        for key in instance:
            changed = instance | {key: "f"*64}
            assert ui.post(PATH+"/chat", json=chat | dict(instance=changed)).status_code == 409
        assert ui.post(PATH+"/chat", json=chat | dict(model="substitute")).status_code == 409
        assert ui.post(PATH+"/chat", json=chat).json() == dict(instance=instance, model=model, content="Hello")
        assert payloads[-1] == dict(model=model, messages=chat["messages"], max_tokens=4096, temperature=0)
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


@pytest.fixture
def trial_control():
    health = SimpleNamespace(timeout_sec=1200, backoff_sec=[5, 10])
    manager = SimpleNamespace(_agent_url=URL, _host_exiting=False,
                              config=SimpleNamespace(runtimes=SimpleNamespace(heavy=SimpleNamespace(
                                  health_defaults=health))))
    return control.TrialControl(manager, lambda: [])


@pytest.mark.parametrize("outcome", ["late", "deadline", "overrun", "warmup", "cancel", "shutdown", "mismatch", "refresh"])
async def test_trial_probe_budget(monkeypatch, outcome, trial_control):
    manager = trial_control.manager
    if outcome == "overrun":
        manager.config.runtimes.heavy.health_defaults.timeout_sec = 73
    loop = asyncio.get_running_loop()
    clock = loop.time
    elapsed = 0
    calls = []
    entered = asyncio.Event()

    async def advance(delay):
        nonlocal elapsed
        assert delay > 0
        elapsed += delay
        if elapsed > 1199:
            await asyncio.Event().wait()

    async def exchange(instance, *, deadline, warmup=False, expected=None):
        nonlocal elapsed
        calls.append((elapsed, warmup))
        if outcome == "overrun" and warmup:
            elapsed += 74
        if outcome in ("cancel", "shutdown"):
            entered.set()
            await asyncio.Event().wait()
        if outcome == "mismatch":
            raise control.v2.Refusal("sensitive")
        if outcome == "warmup" and warmup:
            raise TimeoutError("sensitive")
        if outcome in ("deadline", "refresh") or (outcome == "late" and elapsed < 921):
            raise ConnectionRefusedError
        return {"model": "verified"}

    monkeypatch.setattr(trial_control, "exchange", exchange)
    monkeypatch.setattr(loop, "time", lambda: clock() + elapsed)
    monkeypatch.setattr(control.asyncio, "sleep", advance)
    instance = SimpleNamespace(expected_instance_id=CID)
    operation = asyncio.create_task(trial_control.probe(
        instance, starting=outcome != "refresh", description=None if outcome == "refresh" else {"_protection": "plain"}))
    if outcome in ("cancel", "shutdown"):
        await entered.wait()
        trial_control.cancelled = outcome == "cancel"
        manager._host_exiting = outcome == "shutdown"
        trial_control.cancel_signal.set()
        await operation
        assert not trial_control.ready and len(calls) == 1
    elif outcome == "late":
        await operation
        assert trial_control.ready == instance and 921 <= elapsed < 1200
        assert calls[-2:] == [(elapsed, False), (elapsed, True)]
    else:
        expected = {"overrun": "deadline", "deadline": "deadline", "warmup": "warmup failed", "mismatch": "binding",
                    "refresh": "probe exhausted"}[outcome]
        with pytest.raises(control.ProbeFailure, match=expected) as error:
            await operation
        assert not trial_control.ready and "sensitive" not in str(error.value)
        if outcome == "deadline":
            assert 1199 < elapsed <= 1200
        else:
            assert len(calls) == (2 if outcome in ("warmup", "overrun") else 1)


@pytest.mark.parametrize("fault", ["recover", "replacement", "refresh", "write", "after_post", "response", "invalid", "denied"])
async def test_trial_warmup_dispatch_boundary(monkeypatch, trial_control, fault):
    # Exercise real exchange, including the verification on the connected socket.
    requests, waits = [], []
    detail = dict(model="verified", port=8199, instance_id=CID, _protection="plain")
    target = SimpleNamespace(expected_instance_id=CID)
    connected = False

    async def backoff(delay):
        assert delay > 0 and len(waits) < 4
        waits.append(delay)

    async def verify(instance):
        assert instance == target
        if fault == "denied":
            raise control.httpx2.HTTPStatusError("private", request=MagicMock(),
                                                 response=SimpleNamespace(status_code=403)) from OSError()
        if fault == "invalid":
            raise ValueError("invalid format") from OSError()
        if fault == "recover" and not requests:
            if not waits:
                raise control.httpx2.ConnectError("private") from RuntimeError("lower transport")
            if len(waits) == 1:
                raise control.v2.Refusal("evidence") from control.httpx2.ReadTimeout("private")
        if fault == "after_post" and "POST" in requests:
            raise control.httpx2.ReadTimeout("private")
        if fault in ("recover", "replacement", "refresh") and requests == ["GET"]:
            if connected and len(waits) == (2 if fault == "recover" else 0):
                raise control.httpx2.ConnectError("private") from RuntimeError("lower transport")
            if fault == "replacement" and waits:
                return detail | {"port": 8200}
        return detail

    class Connection:
        status = 200

        def __init__(self, host, port, timeout):
            self.sock = MagicMock()

        def connect(self):
            nonlocal connected
            connected = True

        def request(self, method, *args):
            requests.append(method)
            if method == "POST" and fault == "write":
                raise ConnectionResetError("possibly sent")

        def getresponse(self):
            return self

        def read(self, size):
            if requests[-1] == "GET":
                return b'{"data":[{"id":"verified"}]}'
            if fault == "response":
                return b'{"model":"other","choices":[{"message":{"content":"ok"}}]}'
            return b'{"choices":[{"message":{"content":"ok"}}]}'

        def close(self):
            nonlocal connected
            connected = False

    monkeypatch.setattr(trial_control, "verify", verify)
    monkeypatch.setattr(control.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(control.asyncio, "sleep", backoff)
    probe = trial_control.probe(target, starting=fault != "refresh", description=None if fault == "refresh" else detail)
    if fault == "recover":
        await probe
        assert trial_control.ready == target
        assert requests == ["GET", "GET", "POST"] and waits == [5, 10, 10]
    else:
        warmup = fault in ("write", "after_post", "response", "refresh")
        with pytest.raises(control.ProbeFailure, match="warmup failed" if warmup else "binding"):
            await probe
        assert trial_control.ready is None
        assert waits == ([5] if fault == "replacement" else [])
        if fault in ("invalid", "denied"):
            assert not requests
        else:
            assert requests == (["GET", "POST"] if fault in ("write", "after_post", "response") else ["GET"])


@pytest.mark.parametrize("fault", ["lost", "trip", "foreign", "bundle", "window"])
async def test_cold_guard_interrupts_blocked_warmup(monkeypatch, trial_control, fault):
    instance = control.Instance(device_id="device", client_id="client", profile_id="model",
                                candidate_session_id="a"*64, candidate_bundle_id="b"*64,
                                expected_instance_id=CID)
    warming = asyncio.Event()
    calls = []
    if fault == "window":
        trial_control.window = object.__new__(pl.Window)
        trial_control.window.guard_connecting = None
        trial_control.url = trial_control.window.url

    async def exchange(instance, *, deadline, expected, warmup=False):
        await trial_control.guard.check()
        calls.append(warmup)
        if warmup:
            warming.set()
            await asyncio.Event().wait()
        return expected

    async def tick(delay):
        await warming.wait()

    async def evidence(url, path, **kwargs):
        assert path == "/runtime/v2/trial/guard"
        if fault == "window":
            assert url == "http://127.0.0.1:18001"
            sock = SimpleNamespace(getpeername=lambda: ("127.0.0.1", 18001))
            stream = SimpleNamespace(get_extra_info=lambda key: sock)
            await kwargs["trace"]("connection.connect_tcp.complete", {"return_value": stream})
        if not warming.is_set():
            return dict(fresh=True, guard=dict(
                instance_id=CID, operation="1"*32, phase="guarded", samples=2, poll_seconds=1,
                candidate_session_id="a"*64, candidate_bundle_id="b"*64, trigger=None, intervention="none",
                started_ms=1, sampled_ms=2, updated_ms=2, tripped_ms=None, intervention_ms=None))
        if fault == "lost":
            raise TimeoutError
        return dict(fresh=True, guard=dict(
            instance_id="e"*64 if fault == "foreign" else CID,
            candidate_session_id="a"*64, candidate_bundle_id=("f" if fault == "bundle" else "b")*64,
            trigger="pressure" if fault in ("trip", "window") else None, intervention="none"))

    monkeypatch.setattr(trial_control, "exchange", exchange)
    monkeypatch.setattr(control._cold, "agent_get", evidence)
    monkeypatch.setattr(asyncio, "sleep", tick)
    with pytest.raises(control.ProbeFailure, match="protection unknown"):
        await trial_control.probe(instance, starting=True, description={"model": "unclassified"})
    with pytest.raises(control.ProbeFailure, match="Guard tripped" if fault == "window" else "Guard"):
        await trial_control.probe(instance, starting=True, description={"_protection": "d10"})
    assert calls == [False, True] and trial_control.ready is None


async def test_shared_progress(monkeypatch, trial_control):
    from os_organism.EC.router.core import _startup

    instance = control.Instance(device_id="device", client_id="client", profile_id="model",
                                candidate_session_id="a"*64, candidate_bundle_id="b"*64,
                                expected_instance_id=CID)
    trial_control.pending = "pending"
    trial_control.selection = instance
    state = SimpleNamespace(_startup=True, live_complete=True, occupancy="TRIAL")
    trial_control.progress = _startup.Progress(URL, state, "device", "client", "model", "c"*64, instance)
    assert "Dispatch" in (await trial_control.status())["activity"]
    polls, checks, texts = [], [], []
    warming = asyncio.Event()

    async def exchange(*args, warmup=False, **kwargs):
        if warmup:
            warming.set()
            await asyncio.Future()
        return args

    async def observe():
        checks.append(len(polls))
        live = instance if len(checks) == 1 else instance.model_copy(update={"expected_instance_id": "e"*64})
        return dict(device_id="device", client_id="client"), state, live

    async def pull(url, raw, window):
        await warming.wait()
        polls.append(json.loads(raw))
        i = len(polls)
        if i == 1:
            raise TimeoutError
        if i > 7:
            await asyncio.Future()
        return _startup.Snapshot(
            binding="bad" if i == 3 else hashlib.sha256(raw.encode()).hexdigest(),
            started="2026-12-30T00:00:01Z" if i == 4 else "2026-12-30T00:00:00Z",
            sequence=1 if i == 5 else i, age=3, warning=True, lost=False, exited=i == 7, fatal=True,
            events=[dict(phase="PLE", worker="Worker_TP1", count=[i, 9], run=2)])

    async def tick(delay):
        a, b = await asyncio.gather(trial_control.status(), trial_control.status())
        assert a["activity"] == b["activity"]
        texts.append(a["activity"])

    monkeypatch.setattr(trial_control, "exchange", exchange)
    monkeypatch.setattr(trial_control, "observe", observe)
    monkeypatch.setattr(_startup, "pull", pull)
    monkeypatch.setattr(asyncio, "sleep", tick)
    with pytest.raises(control.ProbeFailure, match="exited or changed"):
        await trial_control.probe(instance, starting=True, description={"_protection": "plain"},
                                  deadline=asyncio.get_running_loop().time() + 3)
    assert checks == [2, 7] and len({p["nonce"] for p in polls}) == 7
    assert all(p["owner"] == polls[0]["owner"] for p in polls) and polls[-1]["resume"]
    assert "stale" in texts[0] and "Warmup" in texts[1] and "warning" in texts[1]
    assert all("stale" in t and "PLE 2/9 pass 2" in t for t in texts[2:5])
    assert "stale" not in texts[5] and "PLE 6/9" in texts[5]


async def test_progress_wire(monkeypatch):
    from os_organism.EC.device_agents.app.core import _startup as api
    from os_organism.EC.router.core import _startup

    armed = asyncio.Event()

    async def reader(owner, journal):
        journal.stamp = "2026-12-30T00:00:00Z"
        journal.feed(b"(Worker_TP0 pid=12) Loading shards 2/15\n")
        armed.set()
        await asyncio.Future()

    monkeypatch.setattr(api, "observe", reader)
    client = _startup.httpx2.AsyncClient
    transport = _startup.httpx2.ASGITransport(app=app)
    monkeypatch.setattr(_startup.httpx2, "AsyncClient", lambda **kw: client(transport=transport, **kw))
    query = dict(owner=dict(attempt="a"*64, device="dev", client="test", namespace="productive",
                            instance=CID, profile="one", revision="b"*64, session=None, bundle=None),
                 nonce="c"*64, resume=False)
    try:
        first = await _startup.pull(URL, json.dumps(query), None)
        await asyncio.wait_for(armed.wait(), 1)
        raw = json.dumps(dict(query, resume=True, nonce="e"*64))
        item = await _startup.pull(URL, raw, None)
        assert item.binding == hashlib.sha256(raw.encode()).hexdigest() and item.sequence > first.sequence
        assert item.events[0].display() == "Worker_TP0#12 Weights 2/15"
    finally:
        await api.close(app.state)


@pytest.mark.asyncio
async def test_full_trial_chat_budget_and_delivery(monkeypatch, caplog):
    import logging

    from os_organism.EC.router.core import _long_chat

    identity = control.Instance(device_id="fixture", client_id="internal_2", profile_id="canonical",
                                candidate_session_id="a"*64, candidate_bundle_id="b"*64, expected_instance_id="c"*64)
    manager = SimpleNamespace(_agent_url="http://localhost", _host_exiting=False, _unresolved=lambda _: None)
    trial = control.TrialControl(manager, None)
    manager.trial = trial
    manager._run_exclusive = lambda _, action: action()
    trial.ready = identity
    trial.verified = dict(model="fixture", runtime="vllm", _context=262144, _protection="d10", port=8199)
    monkeypatch.setattr(heavy, "_get_manager", lambda: manager)

    async def verify(instance):
        assert instance == identity
        return trial.verified

    trial.verify = verify
    calls = []
    count = 253685
    text = "λ" * count

    class Connection:
        status = 200

        def __init__(self, host, port, timeout):
            assert timeout == 120
            self.sock = self

        def connect(self):
            pass

        def settimeout(self, seconds):
            assert seconds == 1800

        def request(self, verb, path, body, headers):
            assert json.loads(body)["messages"][-1]["content"] == text
            calls.append(path)

        def getresponse(self):
            return self

        def read(self, size):
            if calls[-1] == "/tokenize":
                return json.dumps(dict(count=count, max_model_len=262144)).encode()
            return json.dumps(dict(model="fixture", choices=[dict(message=dict(content="answer"), finish_reason="stop")],
                                   usage=dict(prompt_tokens=count, completion_tokens=12, total_tokens=count+12))).encode()

        def close(self):
            pass

    monkeypatch.setattr(control.http.client, "HTTPConnection", Connection)
    caplog.set_level(logging.INFO, logger=_long_chat.__name__)
    message = control.Message(instance=identity, model="fixture", messages=[dict(role="user", content=text)],
                              max_tokens=8192)
    assert (await heavy.trial_chat(message))["content"] == "answer"
    assert calls == ["/tokenize", "/v1/chat/completions"]
    assert "253685" in caplog.text and "answer" not in caplog.text and text not in caplog.text
    count = 262144 - 8192 + 1
    with pytest.raises(Exception, match="409"):
        await heavy.trial_chat(message)
    assert calls[-1] == "/tokenize" and calls.count("/v1/chat/completions") == 1
    assert _long_chat.extended([dict(content="x"*32769), dict(content="next")])
    raw = {"x": "λ" * ((_long_chat.LIMIT - 8) // 2)}
    assert len(_long_chat.encode(raw)) == _long_chat.LIMIT
    with pytest.raises(ValueError):
        _long_chat.encode(dict(x=raw["x"] + "a"))


@pytest.mark.parametrize("case", [*control.Instance.model_fields, "survey", "inference", "loss",
                                  "replacement", "uncertain", "timeout", "after", "connected", "stuck", "drift"])
async def test_busy_stop_fences_reply_and_replacement(monkeypatch, tmp_path, case):
    import threading
    from contextlib import contextmanager

    from fastapi import HTTPException

    config = SimpleNamespace(runtime_target=SimpleNamespace(agent=SimpleNamespace(endpoint=URL)))
    manager = RuntimeManager(config, URL)
    manager.reconcile_control([])
    monkeypatch.setattr(heavy, "_runtime_manager", manager)
    identity = control.Instance(device_id="spark", client_id="internal_2", profile_id="model",
                                candidate_session_id="a"*64, candidate_bundle_id="b"*64, expected_instance_id=CID)
    binding = identity.model_dump(exclude={"expected_instance_id"})
    selection = control.Selection(**binding, profile_revision="e"*64, expected_launch="f"*64,
                                  device="spark", runtime="vllm", runtime_version="1")
    detail = dict(start=selection.start(), device="spark", runtime="vllm", runtime_version="1",
                  model="fixture", container="vllm_one", instance_id=CID, port=8199, _protection="d10", _context=262144)
    slot = dict(state="ASSIGNED", session_id="a"*64, bundle_id="b"*64, profile_id="model",
                profile_revision="e"*64, expected_launch="f"*64)
    window = object.__new__(pl.Window)
    window.endpoint, window.port, window.listening = URL, 8199, True
    window.target = dict(device_id="spark", client_id="internal_2")
    window.item = dict(release="1"*64, version="1.0.51", bundle="2"*64)
    window.failed, window.busy, window.stopped = False, asyncio.Lock(), None
    window.trust, window.slot = "3"*64, slot
    window.marker = tmp_path / "channel.pending"
    window.decision = dict(instance=CID, effect=None, binding=window.trust, slot=slot)
    pl._window.save(window.marker, window.decision)
    entered, release = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    effects, frames = [], []
    live = CID
    active = False
    delayed = case in {"survey", "loss", "timeout", "connected", "stuck"}
    manager.trial = trial = control.TrialControl(manager, lambda: [], window=window)
    trial.ready, trial.verified = identity, detail
    trial.guard = SimpleNamespace(check=AsyncMock())
    guard = trial.guard

    @contextmanager
    def hold():
        nonlocal active
        if window.failed:
            raise PermissionError("lost window")
        assert not active and window.busy.locked()
        active = True
        try:
            yield
        finally:
            active = False

    async def check():
        assert not window.failed and pl.document(window.marker.read_bytes()) == window.decision

    def write(raw):
        assert active and not frames and int.from_bytes(raw[:4], "big") == len(raw) - 4
        frames.append(pl.document(raw[4:]))

    stream = asyncio.StreamReader()

    async def drain():
        nonlocal delayed
        assert active and frames[0]["op"] == "survey"
        raw = pl.encode(dict(predecessor=window.trust, instance=live, listening=bool(live), trial=slot))
        stream.feed_data(len(raw).to_bytes(4, "big"))
        if delayed and (case != "connected" or frames[0]["connected"]):
            delayed = False
            entered.set()
            return
        frames.pop()
        stream.feed_data(raw)

    def finish_frame():
        assert active and window.busy.locked() and manager._operation_lock.locked()
        frame = frames.pop()
        if case == "connected":
            assert frame["connected"] and window.model_socket is connection.sock and not closed.is_set()
        if case == "loss":
            stream.feed_eof()
        else:
            stream.feed_data(pl.encode(dict(predecessor=window.trust, instance=live, listening=True, trial=slot)))

    async def dispatch(action):
        nonlocal live
        assert active and not frames and manager._operation_lock.locked()
        assert action["op"] == "stop" and action["instance"] == live == CID
        effects.append(action["body"])
        window.decision.update(effect="stop")
        pl._window.save(window.marker, window.decision)
        live = "4"*64 if case == "after" else None
        if case == "uncertain":
            raise EOFError
        return dict(outcome="OFF", instance_id=CID)

    async def get(url, path, **kwargs):
        assert url == window.url
        if path == "/info":
            return dict(**window.target, release_id="1"*64, agent_version="1.0.51", profile_bundle_id="2"*64)
        if path == "/runtime/v2/trial":
            return detail
        assert path == "/runtime/v2/state"
        profile = "changed" if case == "drift" and closed.is_set() else "model"
        rows = [dict(namespace="trial", container_name="vllm_one", instance_id=live,
                     profile_id=profile, session_id="a"*64, bundle_id="b"*64)] if live else []
        return dict(version=2, operations=dict(service=["info"], productive=["state"], workload=["workload.observe"],
                                              trial=["trial.describe", "heavy.stop.expected_instance"]),
                    occupancy="TRIAL" if live else "FREE", live=rows, live_complete=True, trial=slot, ollama="INACTIVE")

    window.hold, window._channel_check, window._dispatch = hold, check, dispatch
    writer = SimpleNamespace(write=write, drain=drain)
    window.wire = pl._trial_ssh._Channel(SimpleNamespace(stdin=writer, stdout=stream))
    monkeypatch.setattr(control.v2, "agent_get", get)
    monkeypatch.setattr(control, "agent_get", get)
    if case == "stuck":
        receive = window.wire.receive

        async def stubborn(timeout):
            try:
                return await receive(timeout)
            except asyncio.CancelledError:
                await release.wait()
                raise

        window.wire.receive = stubborn
    closed, late = threading.Event(), threading.Event()

    def request(connection, payload, *, tokenize=False):
        if tokenize:
            return dict(count=253685, max_model_len=262144)
        loop.call_soon_threadsafe(entered.set)
        assert closed.wait(10)
        late.set()
        return dict(model="fixture", choices=[dict(message=dict(content="late"), finish_reason="stop")],
                    usage=dict(prompt_tokens=253685, completion_tokens=1, total_tokens=253686))

    connection = MagicMock()
    connection.sock.shutdown.side_effect = lambda _: closed.set()
    monkeypatch.setattr(control.http.client, "HTTPConnection", lambda *a, **kw: connection)
    monkeypatch.setattr(control, "_request", request)
    message = control.Message(instance=identity, model="fixture", max_tokens=8192,
                              messages=[dict(role="user", content="x"*253685)])
    chat = asyncio.create_task(heavy.trial_chat(message))
    try:
        async with asyncio.timeout(5):
            while not entered.is_set() and not chat.done():
                await asyncio.sleep(0)
        if chat.done():
            await chat
        assert entered.is_set() and manager._operation_lock.locked()
        if case in control.Instance.model_fields:
            wrong = identity.model_copy(update={case: "9"*64})
            with pytest.raises(HTTPException) as refusal:
                await heavy.trial_stop(wrong)
            assert refusal.value.status_code == 409 and not chat.done() and trial.ready == identity
            assert not closed.is_set() and not effects
        if case == "replacement":
            live = "4"*64
        async def compete():
            await manager._chat.done.wait()
            assert not manager._operation_lock.locked()
            assert manager.is_operation_in_progress() and not manager.can_stop()
            assert not (await manager.stop(cancel=True))["ok"]
            with pytest.raises(HTTPException) as conflict:
                await heavy.trial_stop(identity)
            assert conflict.value.status_code == 409

        competitor = asyncio.create_task(compete()) if case == "survey" else None
        stop = asyncio.create_task(heavy.trial_stop(identity))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        if case in {"timeout", "stuck"}:
            clock = loop.time
            monkeypatch.setattr(loop, "time", lambda: clock() + 6)
        elif case in {"survey", "loss", "connected"}:
            finish_frame()
        if case in {"loss", "timeout", "replacement", "uncertain", "after", "stuck", "drift"}:
            with pytest.raises(HTTPException):
                await stop
            assert manager._control_state == control.ControlState.UNRESOLVED and trial.guard is guard
            assert effects == ([identity.stop()] if case in {"uncertain", "after"} else [])
            assert pl.document(window.marker.read_bytes())["effect"] == ("stop" if case == "uncertain" else None)
            if case == "stuck":
                assert not chat.done() and manager._operation_lock.locked() and active
                with pytest.raises(HTTPException):
                    await heavy.trial_stop(identity)
                release.set()
                await asyncio.gather(chat, return_exceptions=True)
                assert not effects and not active
            if case != "drift":
                assert window.failed
        else:
            assert await stop == dict(outcome="OFF", instance_id=CID)
            assert effects == [identity.stop()] and not window.failed and not frames and not live
            assert manager._control_state == control.ControlState.CONTROLLED
            if competitor:
                await competitor
            if case == "connected":
                assert closed.is_set()
            elif case != "survey":
                assert closed.is_set() and await asyncio.to_thread(late.wait, 2)
            assert chat.cancelled()
        assert trial.ready is None
    finally:
        release.set()
        closed.set()
        chat.cancel()
        await asyncio.gather(chat, return_exceptions=True)


@pytest.mark.parametrize("seconds, status", [(121, 200), (1801, 504)])
async def test_heavy_chat_elapsed(monkeypatch, seconds, status):
    from contextlib import asynccontextmanager

    from os_organism.EC.registry import launch_schema

    profile = SimpleNamespace(id="one", model_name="fixture", max_seq_len=262144, runtime="vllm",
                              default_temperature=0, default_max_tokens=8192, endpoint="http://fixture.invalid")
    verify = AsyncMock(return_value=True)
    manager = SimpleNamespace(get_active_profile=lambda: profile, get_instance_id=lambda: CID,
                              get_effective_max_seq_len=lambda: 262144, _read_row=lambda _: None,
                              _readiness_checks=lambda *a: (verify, None), _host_exiting=False,
                              _run_exclusive=lambda _, action: action())
    monkeypatch.setattr(heavy, "_get_manager", lambda: manager)
    monkeypatch.setattr(launch_schema, "profile_revision", lambda _: "e"*64)
    text = "λ" * 253685
    calls = []

    class Transport:
        def __init__(self, **kwargs):
            assert kwargs["timeout"].read == 1800

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        @asynccontextmanager
        async def stream(self, method, url, *, content, headers):
            assert json.loads(content)["messages"][-1]["content"] == text
            calls.append(url)

            async def read():
                if url.endswith("/tokenize"):
                    yield b'{"count":253685,"max_model_len":262144}'
                    return
                loop = asyncio.get_running_loop()
                now = loop.time()
                old = loop.time
                loop.time = lambda: now + seconds
                try:
                    for _ in range(3):
                        await asyncio.sleep(0)
                finally:
                    loop.time = old
                yield json.dumps(dict(model="fixture", choices=[dict(message=dict(content="done"), finish_reason="stop")],
                                      usage=dict(prompt_tokens=253685, completion_tokens=1, total_tokens=253686))).encode()

            yield SimpleNamespace(raise_for_status=lambda: None, aiter_bytes=read)

    monkeypatch.setattr(heavy.httpx2, "AsyncClient", Transport)
    req = heavy.HeavyChatRequest(messages=[dict(role="user", content=text)])
    if status == 504:
        with pytest.raises(heavy.HTTPException) as caught:
            await heavy.chat(req)
        assert caught.value.status_code == status
    else:
        reply = await heavy.chat(req)
        assert reply.content == "done" and reply.tokens["prompt"] == 253685 and not reply.context_trimmed
    assert len(calls) == 2 and manager._chat is None
