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


@pytest.mark.parametrize("trial", [True, False])
def test_bound_reader(monkeypatch, trial):
    data = OWNER if trial else dict(OWNER, namespace="productive", session=None, bundle=None)
    def request(owner):
        return json.dumps(dict(owner=owner, nonce="1"*64, resume=False))

    raw = request(data)
    stamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    fields = [data["instance"], "running", *([""]*9), "labels" + ("++++" if trial else "++"), "/vllm_test",
              *(json.dumps(data[k]) if data[k] else "" for k in ("profile", "revision", "session", "bundle")),
              stamp, "0"]
    monkeypatch.setattr(agent_info, "_identity_fields", lambda: dict(device_id="device", client_id="client"))
    monkeypatch.setattr(local, "sys", SimpleNamespace(platform="linux"))
    calls = []

    def inspect(*args, **kw):
        calls.append(args)
        return "|".join(fields)

    monkeypatch.setattr(local.docker, "_local", inspect)
    with pytest.raises(ValueError):
        local.inspect(api.Owner(**dict(data, revision="f"*64)))

    async def run():
        state = SimpleNamespace()
        readers = []
        started, stopped = asyncio.Event(), asyncio.Event()

        async def follow(owner, journal):
            readers.append(owner)
            journal.feed(b"loading shards 2/15\n")
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        monkeypatch.setattr(local, "follow", follow)
        async with asyncio.timeout(5):
            await api.snapshot(state, raw)
            await started.wait()
            a, b = await asyncio.gather(api.snapshot(state, raw), api.snapshot(state, raw))
            assert a["started"] == stamp and a["sequence"] < b["sequence"]
            assert b["events"][0]["count"] == [2, 15]
            with pytest.raises(ValueError):
                await api.snapshot(state, request(dict(data, attempt="1"*64)))
            fields[1] = "exited"
            await stopped.wait()
            assert (await api.snapshot(state, raw))["exited"]
            assert len(readers) == 1 and all(args[-1] == data["instance"] for args in calls)
            await api.close(state)
            assert state.startup is None
            with pytest.raises(ValueError):
                await api.snapshot(state, json.dumps(dict(owner=data, nonce="2"*64, resume=True)))

    asyncio.run(run())


def test_log_cap_kills_and_reaps(monkeypatch):
    async def run():
        calls = []
        child = SimpleNamespace(returncode=None, stdout=SimpleNamespace())

        async def spawn(*args, **kwargs):
            calls.append(args)
            return child

        async def read(n):
            return b"x"*n

        async def reap():
            calls.append("reaped")

        child.stdout.read, child.communicate, child.kill = read, reap, lambda: calls.append("killed")
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        monkeypatch.setattr(local, "_LIMIT", 4096)
        j = local.Journal()
        j.stamp = "stamp"
        await local.follow(api.Owner(**OWNER), j)
        assert calls[0][-6:] == ("--since", "stamp", "--tail", "2048", "--follow", OWNER["instance"])
        assert calls[1:] == ["killed", "reaped"] and j.lost and not j.partial

    asyncio.run(run())
