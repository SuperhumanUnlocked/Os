"""Host-side refusals that a receiver-only fixture cannot detect."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest

from os_organism.EC.device_agents.deploy import _trial as ec
from os_organism.EC.device_agents.deploy import _trial_ssh as wire


@pytest.fixture
def authority(monkeypatch, tmp_path):
    machine = ec.binding.Binding("spark", "dgx_spark", "spark-509a.local", "operator",
                                 "operator", "operator", "client", "agent", "device", "name", "/uv")
    monkeypatch.setattr(ec.binding, "production_refusal", lambda: None)
    monkeypatch.setattr(ec.binding, "list_bindings", lambda: {"client": machine})
    monkeypatch.setattr(ec.single_flight, "_DEFAULT_LOCKS_DIR", tmp_path / "locks")
    monkeypatch.setattr(ec, "_payload", lambda: "d" * 64)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path))
    monkeypatch.setenv("OS_ORGANISM_SPARK_ENDPOINT", "http://spark-509a.local:8000")
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh/known_hosts").write_text("fixture key")
    monkeypatch.setattr(ec, "channel", lambda *_: pytest.fail("unexpected contact"))
    return ec._authority()


def test_admission_precedes_binding_and_contact(authority, monkeypatch):
    machine = authority.machine
    with monkeypatch.context() as patch:
        patch.setattr(ec.binding, "list_bindings", lambda: pytest.fail("binding before admission"))
        patch.setattr(ec.binding, "production_refusal", lambda: "unmarked")
        with pytest.raises(PermissionError, match="unmarked"):
            ec.transition(b"")
    other = replace(machine, client_id="other", device_id="other", host=machine.host.upper())
    with monkeypatch.context() as patch:
        patch.setattr(ec.binding, "list_bindings", lambda: {"client": machine, "other": other})
        with pytest.raises(PermissionError, match="one deployment"):
            ec.readback()
    with monkeypatch.context() as patch:
        patch.setenv("OS_ORGANISM_SPARK_ENDPOINT", "http://spark-509a:8000")
        with pytest.raises(PermissionError, match="one deployment"):
            ec.readback()
    cmd = dict(operation="initialize", target=authority.target, release=authority.release,
               previous=None, changed=[], bundle=None, launch=None)
    for wrong in (dict(target=dict(authority.target, device_id="foreign")),
                  dict(release=authority.release[:12] + "0" * 52)):
        with pytest.raises(PermissionError, match="target or payload"):
            ec.transition(ec._canonical(cmd | wrong))
    with pytest.raises(ValueError, match="package"):
        ec.transition(ec._canonical(dict(cmd, operation="assign", launch={}, bundle="b" * 64,
                                         previous=asdict(ec.TrialSummary("local", "trial", "a" * 64,
                                                                          "EMPTY", None, None)))), b"tampered")


@pytest.mark.parametrize("phase", ["prepare", "commit"])
@pytest.mark.parametrize("fault", ["phase", "nonce", "target", "release", "order", "previous",
                                   "proposal", "authority", "duplicate"])
def test_trial_authorization_refuses_drift(authority, monkeypatch, phase, fault):
    command = ec._canonical(dict(operation="initialize", target=authority.target, release=authority.release,
                                 previous=None, changed=[], bundle=None, launch=None))
    sent = []

    class Stream:
        async def send(self, *frames):
            sent.append(frames)

        async def receive(self, timeout):
            current = "prepare" if len(sent) == 1 else "commit"
            deployment = dict(target=authority.target, release=authority.release, order=ec._sha(command))
            proposed = asdict(ec.TrialSummary("local", "trial", "b" * 64, "EMPTY", None, None))
            challenge = dict(phase=current, nonce=("a" if current == "prepare" else "b") * 64,
                             deployment=deployment, previous=None, proposed=proposed)
            if current == phase:
                if fault == "authority":
                    monkeypatch.setattr(ec.binding, "production_refusal", lambda: "no longer active")
                elif fault == "proposal":
                    if phase == "prepare":
                        proposed["session"] = "f" * 64
                    else:
                        proposed["generation"] = "f" * 64
                elif fault == "duplicate":
                    return b'{"nonce":"duplicate",' + ec._canonical(challenge)[1:]
                elif fault in deployment:
                    deployment[fault] = "e" * 64
                elif fault == "nonce":
                    challenge["nonce"] = "a" * 64 if phase == "commit" else "bad"
                else:
                    challenge[fault] = "stale"
            return ec._canonical(challenge)

    @asynccontextmanager
    async def open_stream(machine):
        yield Stream()

    monkeypatch.setattr(ec, "channel", open_stream)
    with pytest.raises((ValueError, PermissionError)):
        ec.transition(command)
    assert len(sent) == (1 if phase == "prepare" else 2)
    assert not authority.unresolved()


def test_trial_transport_limits_and_cleanup(monkeypatch):
    async def exercise():
        stream = asyncio.StreamReader()
        process = SimpleNamespace(stdout=stream, stdin=SimpleNamespace(close=lambda: None), returncode=None)

        def kill():
            process.returncode = -1
            stream.feed_eof()

        async def wait():
            return process.returncode

        async def spawn(*args, **kwargs):
            return process

        process.kill = kill
        process.wait = wait
        monkeypatch.setattr(wire, "_argv", lambda _: ["ssh", "fixture.invalid", "bridge"])
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        with pytest.raises(ValueError, match="oversized"):
            async with wire._transport(["ssh", "fixture.invalid", "x"*32000]):
                pytest.fail("oversized bridge dispatched")
        with pytest.raises(TimeoutError):
            async with wire.channel(None) as conn:
                await conn.receive(0)
        assert process.returncode == -1
        process.stdout = asyncio.StreamReader()
        process.stdout.feed_data((65537).to_bytes(4, "big"))
        with pytest.raises(ValueError, match="length"):
            await wire._Channel(process).receive()

    asyncio.run(exercise())
