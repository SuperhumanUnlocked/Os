"""Synthetic vLLM streams and a fake local daemon only."""
import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from os_organism.EC.device_agents.app.core import _startup as api
from os_organism.EC.device_agents.app.core import agent_info
from os_organism.EC.device_agents.app.platform.linux import _startup as local

OWNER = dict(device="device", client="client", namespace="trial", profile="one", instance="a"*64,
             revision="b"*64, session="c"*64, bundle="d"*64, attempt="e"*64)


def test_worker_passes_and_redaction():
    j = local.Journal()
    j.feed(b"(Worker_TP0 pid=32) PLE loading shards 97/97 token=SECRET\n"
           b"(EngineCore_DP0 pid=51) FastSafe")
    j.feed(b"tensors loading shards 54/97\rLoading shards 55/97\r")
    at = j.activity
    j.feed(b"Loading shards 55/97\rWARNING prefetch disabled ERROR SECRET\n")
    assert j.activity == at and j.warning and not j.fatal
    j.feed(b"loading shards 35/35\rloading shards 1/35\rloading shards 1/35\n"
           b"(EngineCore_DP0 pid=51) Loading shards 2/15\n")
    events = j.snapshot("binding")["events"]
    assert [(e["worker"], e["count"], e["run"]) for e in events] == [
        ("Worker_TP0#32", [97, 97], 1), ("", [1, 35], 2), ("EngineCore_DP0#51", [2, 15], 2)]
    j.feed(b"Draft model loading shards 1/3 2/3\nKV cache allocated\nAutotuning kernels\n"
           b"Capturing CUDA graphs 1/5\nINFO Application startup complete\n")
    events = j.snapshot("binding")["events"]
    assert [e["phase"] for e in events[-5:]] == ["Draft", "KV", "Tuning", "Graphs", "Server"]
    assert events[-5]["count"] is None
    j.feed(b"x"*4096 + b"FATAL secret\n")
    assert not j.fatal
    j.feed(b"CUDA out of memory SECRET\n")
    assert j.fatal and "SECRET" not in json.dumps(j.snapshot("binding"))


@pytest.fixture
def window(monkeypatch):
    from contextlib import nullcontext
    from pathlib import PurePosixPath

    from os_organism.EC.device_agents.app.core import _window as bridge
    from os_organism.EC.device_agents.deploy import _window_device as device

    children = {}
    workers = {}
    current = "/opt/os_organism-dev/device-agent/current"
    uvicorn = current + "/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001"

    class Path(PurePosixPath):
        def read_text(self):
            assert self.name == "cgroup.procs"
            return " ".join(["45", *children]) if self.parent.name == device.DEV_UNIT + ".service" else ""

        def iterdir(self):
            if str(self) == "/proc":
                return [self / pid for pid in ("45", *children, *workers)]
            return []

        def stat(self):
            return SimpleNamespace(st_uid=1)

        def read_bytes(self):
            if self.name == "cmdline":
                pid = self.parent.name
                if pid == "45":
                    return ("python " + uvicorn).replace(" ", "\0").encode()
                return (children | workers)[pid]
            if self.name == "identity.json":
                return b"{}"
            return b"unit"

        def resolve(self, strict):
            return {"/proc/45/exe": Path(current + "/venv/bin/python"),
                    "/proc/45/cwd": Path(current),
                    "/proc/47/exe": Path(current + "/venv/bin/python"),
                    "/proc/47/cwd": Path(current)}.get(str(self), self)

    dev = Path(current).parent
    agent = Path("/opt/os_organism/device-agent")
    monkeypatch.setattr(device, "DEV", dev)
    monkeypatch.setattr(device, "AGENT", agent)
    monkeypatch.setattr(device, "Path", Path)
    monkeypatch.setattr(device, "os", SimpleNamespace(geteuid=lambda: 1))
    monkeypatch.setattr(bridge, "os", SimpleNamespace(getpid=lambda: 70, getppid=lambda: 99))
    monkeypatch.setattr(device.development, "boot_id", lambda: "boot")
    inv = bridge.inventory
    monkeypatch.setattr(inv, "DEVELOPMENT", True)
    monkeypatch.setattr(inv, "_AGENT", dev)
    monkeypatch.setattr(inv, "_agent_release", lambda: b"code")
    monkeypatch.setattr(inv, "_installed_profiles", lambda: [None]*3 + [b"profiles"])
    monkeypatch.setattr(device, "installation", lambda *a, **kw: "original")
    monkeypatch.setattr(device, "get", lambda *a, **kw: dict(
        platform="linux", target_type="dgx_spark", agent_version="version",
        release_id="release", profile_bundle_version=1, profile_bundle_id="bundle"))
    proof = dict(item=dict(unit=device.digest(dev), code=bridge._sha(b"code"), profiles=bridge._sha(b"profiles"),
                           version="version", release="release", bundle_version=1, bundle="bundle"),
                 account="test", boot="boot", process=[45, "same"], original="original", identity={},
                 trial=dict(port=8199), predecessor="before")
    slot = SimpleNamespace(profile_id="one", session_id=OWNER["session"], bundle_id=OWNER["bundle"],
                           model_dump=lambda: {})
    live = SimpleNamespace(**vars(slot), namespace="trial", instance_id=OWNER["instance"])
    state = SimpleNamespace(live_complete=True, ollama="INACTIVE", occupancy="TRIAL", live=[live], trial=slot)
    monkeypatch.setattr(bridge.resolver, "runtime_state", lambda: state)
    monkeypatch.setattr(inv, "state_read", lambda: nullcontext(lambda: slot))
    monkeypatch.setattr(bridge._trial_guard, "require_recovery", lambda **kw: None)
    rows = ["LISTEN 0 0 127.0.0.1:8001 *:* users:pid=45,"]

    def command(*args):
        if args[0] == "/usr/bin/ss":
            return "\n".join(rows)
        name = args[3]
        active = name == device.DEV_UNIT + ".service"
        prod = str(agent) + "/current/venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000"
        fields = dict(Job="", LoadState="loaded", NeedDaemonReload="no", DropInPaths="", ControlPID=0,
                      UnitFileState="disabled" if active else "enabled", Restart="no" if active else "always",
                      User="test", Group="test", WorkingDirectory=current if active else str(agent / "current"),
                      ExecStart="argv[]=" + ("/usr/bin/env -i A=B " + uvicorn if active else prod) + " ;",
                      MainPID=45 if active else 0, InvocationID="same", ControlGroup="/system.slice/" + name,
                      ActiveState="active" if active else "inactive", SubState="running" if active else "dead",
                      FragmentPath="/etc/systemd/system/" + name)
        return "\n".join(f"{k}={v}" for k, v in fields.items())

    monkeypatch.setattr(device, "command", command)
    monkeypatch.setattr(device, "check_jobs", lambda **kw: None)
    from dataclasses import make_dataclass

    from os_organism.EC.device_agents.app.core.models import HeavyResult

    proof["trial"]["package"] = "pkg"
    summary = make_dataclass("Summary", ["bundle"])("pkg")
    monkeypatch.setattr(inv, "TrialSlot", lambda *a, **kw: SimpleNamespace(summary=lambda: summary))
    monkeypatch.setattr(bridge, "_exclusive", lambda _: nullcontext())
    monkeypatch.setattr(bridge, "_v2", lambda *args: None)
    monkeypatch.setattr(bridge, "signal", SimpleNamespace(alarm=lambda _: None))
    state.occupancy, state.live = "FREE", []

    def start(request):
        children["47"] = (current + "/venv/bin/python -B -m app.platform.linux._trial_runner").replace(" ", "\0").encode() + b"\0"
        state.occupancy, state.live = "TRIAL", [live]
        return HeavyResult(outcome="STARTED", instance_id=live.instance_id)

    def stop(request):
        assert request.expected_instance_id == live.instance_id
        state.occupancy, state.live = "FREE", []
        return HeavyResult(outcome="OFF", instance_id=live.instance_id)

    monkeypatch.setattr(bridge.resolver, "start_trial", start)
    monkeypatch.setattr(bridge.resolver, "stop_trial", stop)

    def dispatch(op, **extra):
        body = dict(namespace="trial", profile_id="one", candidate_session_id=slot.session_id,
                    candidate_bundle_id=slot.bundle_id, **extra)
        from fastapi.testclient import TestClient

        from os_organism.EC.device_agents.app.main import app

        monkeypatch.setattr(bridge, "service", lambda *args: nullcontext())
        result = TestClient(app).post("/runtime/v2/heavy/" + op, json=body)
        result.raise_for_status()
        return result.json()

    return SimpleNamespace(children=children, workers=workers, rows=rows, state=state, device=device, dispatch=dispatch,
                           survey=lambda connected=False: bridge._survey(device, proof, dict(connected=connected)))


@pytest.fixture
def engine(monkeypatch):
    import httpx2

    data = SimpleNamespace(probes=asyncio.Queue(), streams=[], requests=[], closed=asyncio.Event(),
                           logs=asyncio.Queue(), consumed=asyncio.Event())
    labels = dict(profile_id="one", profile_revision=OWNER["revision"], candidate_session_id=OWNER["session"],
                  candidate_bundle_id=OWNER["bundle"])
    data.doc = dict(Id=OWNER["instance"], Name="/vllm_test", RestartCount=0,
                    Config=dict(Tty=False, Labels={"gepetto." + k: v for k, v in labels.items()}),
                    State=dict(Status="running", Running=True, Restarting=False,
                               StartedAt=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")))

    class Output(httpx2.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield await data.logs.get()
                data.consumed.set()

        async def aclose(self):
            data.closed.set()

    async def respond(request):
        data.requests.append(request)
        if request.url.path.endswith("/logs"):
            data.streams.append(request)
            return httpx2.Response(200, stream=Output())
        answer = asyncio.get_running_loop().create_future()
        data.probes.put_nowait(answer)
        status = await answer
        return httpx2.Response(status, stream=httpx2.ByteStream(json.dumps(data.doc).encode()))

    def transport(**kwargs):
        assert kwargs == dict(uds="/var/run/docker.sock", trust_env=False)
        return httpx2.MockTransport(respond)

    async def frame(body, stream=1):
        packet = bytes([stream, 0, 0, 0]) + len(body).to_bytes(4) + body
        for part in (packet[:5], packet[5:]):
            data.consumed.clear()
            data.logs.put_nowait(part)
            await data.consumed.wait()

    async def reply(status=200):
        (await data.probes.get()).set_result(status)

    data.frame, data.reply = frame, reply
    monkeypatch.setattr(agent_info, "_identity_fields", lambda: dict(device_id="device", client_id="client"))
    def unexpected(*args, **kwargs):
        pytest.fail("Observation must not create a process")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", unexpected)
    monkeypatch.setattr("subprocess.Popen", unexpected)
    monkeypatch.setattr(local, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(local.httpx2, "AsyncHTTPTransport", transport)
    monkeypatch.setattr(local, "_INTERVAL", 0.01)
    return data


def request(owner=OWNER, resume=False):
    return json.dumps(dict(owner=owner, nonce="1"*64, resume=resume))


def test_window_active_reader(window, engine):
    async def run():
        engine.doc["Config"]["Labels"]["gepetto.installation"] = "development"
        state = SimpleNamespace()
        cid = OWNER["instance"]
        result = window.dispatch("start", device_id="device", client_id="client",
                                 profile_revision=OWNER["revision"], expected_launch="f"*64)
        assert result == dict(outcome="STARTED", instance_id=cid)
        await api.snapshot(state, request())
        await engine.reply()
        await engine.frame(b"loading shards 2/15\n")
        await engine.reply()
        hold = await engine.probes.get()
        a, b = await asyncio.gather(api.snapshot(state, request()), api.snapshot(state, request()))
        assert a["events"][0]["count"] == [2, 15] and b["sequence"] > a["sequence"]
        assert len(engine.streams) == 1 and not engine.closed.is_set()
        assert all(r.method == "GET" and r.url.host == "localhost" and
                   r.url.path in (f"/v1.45/containers/{cid}/json", f"/v1.45/containers/{cid}/logs")
                   for r in engine.requests)
        assert window.survey()["instance"] == cid
        window.rows.append(f"LISTEN 0 0 0.0.0.0:8199 *:* cgroup:/system.slice/docker-{cid}.scope")
        # Guard and progress GETs overlap a connected model warmup and an outstanding inspect.
        for source, dest in [(31001, 8001), (31002, 8001), (31003, 8199)]:
            window.rows.extend([f"ESTAB 0 0 127.0.0.1:{dest} 127.0.0.1:{source}",
                                f"ESTAB 0 0 127.0.0.1:{source} 127.0.0.1:{dest} users:pid=99,"])
        for _ in range(2):
            assert window.survey(True)["listening"]
            await engine.frame(b"loading shards 3/15\n", 2)
        assert (await api.snapshot(state, request()))["events"] == a["events"]
        for group, args in [(window.children, b"extra"), (window.workers, b"docker logs"),
                            (window.workers, b"python -B -m app.platform.linux._trial_runner\0")]:
            group["46"] = args
            with pytest.raises(window.device.Refusal):
                window.survey(True)
            del group["46"]
        del window.rows[2:]
        assert window.dispatch("stop", expected_instance_id=cid) == dict(outcome="OFF", instance_id=cid)
        window.rows.pop()
        with pytest.raises(window.device.Refusal, match="residual service processes"):
            window.survey()
        window.children.pop("47")
        assert window.survey()["instance"] is None
        hold.set_result(404)
        await engine.closed.wait()
        final = await api.snapshot(state, request())
        assert final["exited"] and final["events"] == a["events"]
        await api.close(state)
        assert state.startup is None and not window.survey()["listening"]

    asyncio.run(asyncio.wait_for(run(), 5))


@pytest.mark.parametrize("fault", ["restart", "owner", "stamp", "exit", "cancel", "limit"])
def test_bound_reader(monkeypatch, engine, fault):
    data = dict(OWNER, namespace="productive", session=None, bundle=None)
    labels = engine.doc["Config"]["Labels"]
    del labels["gepetto.candidate_session_id"], labels["gepetto.candidate_bundle_id"]
    if fault == "limit":
        monkeypatch.setattr(local, "_LIMIT", 12)

    async def run():
        state = SimpleNamespace()
        raw = request(data)
        await api.snapshot(state, raw)
        await engine.reply()
        if fault == "limit":
            engine.logs.put_nowait(b"\x01\0\0\0\0\0\0\x06FATAL\n")
            await engine.closed.wait()
            await engine.reply()
            await engine.probes.get()
            assert not (await api.snapshot(state, raw))["fatal"]
            await api.close(state)
            return
        await engine.frame(b"loading shards 1/5\n")
        await engine.reply(503)
        await engine.frame(b"FATAL during gap\n")
        await engine.reply()
        await engine.frame(b"loading shards 2/5\n")
        await engine.reply()
        hold = await engine.probes.get()
        first = await api.snapshot(state, raw)
        assert first["events"][0]["count"] == [2, 5] and not first["fatal"]
        with pytest.raises(ValueError):
            await api.snapshot(state, request(dict(data, attempt="f"*64)))
        await engine.frame(b"FATAL late\n")
        if fault == "cancel":
            await api.close(state)
        else:
            if fault == "restart":
                engine.doc["RestartCount"] = 1
            elif fault == "owner":
                labels["gepetto.profile_revision"] = "f"*64
            elif fault == "stamp":
                engine.doc["State"]["StartedAt"] = "2026-01-01T00:00:01Z"
            else:
                engine.doc["State"].update(Status="exited", Running=False)
            hold.set_result(200)
            await engine.closed.wait()
            last = await api.snapshot(state, raw)
            assert last["lost"] and not last["fatal"] and last["events"] == first["events"]
            assert last["exited"] == (fault == "exit")
            await api.close(state)
        assert engine.closed.is_set() and state.startup is None and len(engine.streams) == 1
        with pytest.raises(ValueError):
            await api.snapshot(state, request(data, resume=True))
        next_owner = dict(data, attempt="f"*64, instance="9"*64)
        other = await api.snapshot(state, request(next_owner))
        assert not other["fatal"] and not other["events"] and other["started"] is None
        if fault == "cancel":
            engine.doc["Id"] = next_owner["instance"]
            await engine.reply()
            await engine.frame(b"loading shards 4/7\n")
            await engine.reply()
            await engine.probes.get()
            with pytest.raises(ValueError):
                await api.snapshot(state, raw)
            fresh = await api.snapshot(state, request(next_owner, resume=True))
            assert fresh["events"][0]["count"] == [4, 7] and not fresh["fatal"]
        await api.close(state)

    asyncio.run(asyncio.wait_for(run(), 5))
