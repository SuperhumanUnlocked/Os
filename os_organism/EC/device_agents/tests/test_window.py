"""Offline handover through CLI, durable journal and Device dispatch."""

import hashlib
import json
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_organism.EC.device_agents.app.core.models import RuntimeState
from os_organism.EC.device_agents.deploy import __main__ as cli
from os_organism.EC.device_agents.deploy import _trial, binding, single_flight
from os_organism.EC.device_agents.deploy import _window as host
from os_organism.EC.device_agents.deploy import _window_admission as admission
from os_organism.EC.device_agents.deploy import _window_device as device


@pytest.fixture
def spark(tmp_path, monkeypatch, capsys):
    home, state, lane = (tmp_path / name for name in ("window", "production", "lane"))
    for directory in (home, state, lane, state / "deploy-locks", tmp_path / ".ssh"):
        directory.mkdir()
    for name, path in (("_ROOT", lane), ("_LANE", lane), ("_STATE", state), ("_HOME", home)):
        monkeypatch.setattr(admission, name, path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (state / admission.state_root.PRODUCTIVE_MARKER_NAME).write_text(
        '{"kind":"gepetto.productive-state-root","schema_version":1}')
    provision = state / "deployment_targets.yaml"
    provision.write_text(json.dumps(dict(spark=dict(target_type="dgx_spark", host="host", ssh_user="user",
                                                   client_id="internal_2", agent_id="agent", device_id="device",
                                                   device_name="name", uv_bin="/uv"))))
    locks = state / "deploy-locks"
    single_flight.lock_path_for("user@host", override=locks).touch()
    trust = tmp_path / ".ssh/known_hosts"
    trust.write_bytes(b"fixture key")
    approval = dict(lane=2, attempt="a" * 32, source="1" * 40, machine="2" * 32, endpoint="http://host:8000",
                    device_id="device", binding=hashlib.sha256(provision.read_bytes()).hexdigest(),
                    trust=hashlib.sha256(trust.read_bytes()).hexdigest(), payload="3" * 64, bundle="4" * 64,
                    code="5" * 64, profiles="6" * 64, unit="7" * 64, environment="8" * 64)
    (home / "reservation.json").write_bytes(host.encode(approval))
    original = {k: approval[k] for k in ("machine", "payload", "code", "profiles", "environment")}
    original.update(info=dict(device_id="device", client_id="internal_2", profile_bundle_id=approval["bundle"]),
                    units=[[approval["unit"], "user", 8000], ["9" * 64, "user", 8001]])
    s = SimpleNamespace(state="PRODUCTION", boot="11111111-1111-1111-1111-111111111111", actions=[], lost=False,
                        original=original, locks=locks, home=home, trust=trust, provision=provision, approval=approval,
                        branch=admission._BRANCH, dirty="", pid=123, invocation="a" * 32, contacts=0,
                        inventory=dict(trial="EMPTY", occupancy="FREE", ollama="INACTIVE", complete=True, live=0),
                        blockers=[], residual=False)

    def git(args):
        return {("--no-optional-locks", "status", "--porcelain", "--untracked-files=all"): s.dirty,
                ("rev-parse", "--show-toplevel"): str(lane), ("symbolic-ref", "--short", "HEAD"): s.branch,
                ("rev-parse", "--symbolic-full-name", "@{u}"): "refs/remotes/origin/" + s.branch,
                ("rev-parse", "HEAD", "@{u}"): "\n".join(["1" * 40] * 2)}[tuple(args)]

    monkeypatch.setattr(admission.git_read, "make_git_runner", lambda _: git)
    monkeypatch.setattr(binding, "production_refusal", lambda: "NOT_PRODUCTION_ROOT")
    monkeypatch.setattr(_trial, "_payload", lambda: "f" * 64)
    s.locked = False

    @contextmanager
    def activation_lock():
        s.locked = True
        try:
            yield
        finally:
            s.locked = False

    monkeypatch.setattr(device, "activation_lock", activation_lock)
    monkeypatch.setattr(device, "connected", lambda: None)

    def observe(request):
        assert not s.locked
        assert request["payload"] == "3" * 64
        return dict(state=s.state, boot=s.boot, original=s.original, inventory=s.inventory, blockers=s.blockers,
                    development="UNBOUND" if s.residual or s.state == "DEVELOPMENT" else "ABSENT",
                    process=[0, ""] if s.state == "DOWN" else [s.pid, s.invocation])

    def services(account):
        return [(s.pid, s.invocation, []) if s.state == target else (0, "", [])
                for target in ("PRODUCTION", "DEVELOPMENT")]

    def control(argv, **kwargs):
        assert s.locked
        assert kwargs["stdin"] == 42
        assert argv[:3] == ["/usr/bin/sudo", "-n", "/usr/bin/systemctl"]
        s.actions.append(argv[3:])
        s.state = "PRODUCTION" if argv[3] == "start" else "DOWN"

    monkeypatch.setattr(device, "observe", observe)
    monkeypatch.setattr(device, "no_development", lambda: not s.residual)
    monkeypatch.setattr(device, "services", services)
    monkeypatch.setattr(device, "installation", lambda *_: s.original)
    monkeypatch.setattr(device, "get", lambda _: {})
    monkeypatch.setattr(device, "subprocess", SimpleNamespace(run=control, DEVNULL=-1))

    class Wire:
        async def send(self, frame):
            value = json.loads(frame)
            if isinstance(value, dict):
                self.request = value
                self.answer = observe(value)
            elif value == "confirm":
                self.answer = observe(self.request)
            elif value != "observe":
                self.answer = device.transition(self.request, self.answer, value, 42)
                if s.lost:
                    raise ConnectionError

        async def receive(self, **kwargs):
            return host.encode(self.answer)

    @asynccontextmanager
    async def channel(machine):
        s.contacts += 1
        yield Wire()

    monkeypatch.setattr(host, "channel", channel)

    def run(action="status", code=0, *, drained=True, proof=None):
        opts = []
        if action != "status":
            opts = ["--predecessor", proof or run(code=16 if action == "recover" else 0)["predecessor"]]
            if drained:
                opts.append("--drained")
        actual = cli.main(["window", action, "--attempt", "a" * 32, *opts])
        output = capsys.readouterr().out
        assert actual == code, output
        if output.startswith("{"):
            return json.loads(output)

    s.run = run
    return s


@pytest.mark.parametrize("fault", ["branch", "dirty", "source", "binding", "trust", "attempt", "duplicate"])
def test_window_authority_precedes_contact(spark, fault):
    if fault == "branch":
        spark.branch = "master"
    elif fault == "dirty":
        spark.dirty = " M deploy/_window.py"
    elif fault == "trust":
        spark.trust.write_bytes(b"other key")
    elif fault in ("binding", "duplicate"):
        doc = json.loads(spark.provision.read_bytes())
        if fault == "duplicate":
            doc["other"] = dict(doc["spark"], client_id="another")
        else:
            doc["spark"]["device_id"] = "other"
        spark.provision.write_bytes(host.encode(doc))
        spark.approval["binding"] = hashlib.sha256(spark.provision.read_bytes()).hexdigest()
    else:
        spark.approval[fault] = "b" * len(spark.approval[fault])
    (spark.home / "reservation.json").write_bytes(host.encode(spark.approval))
    assert spark.run(code=16)["blockers"]
    assert not spark.contacts


def test_foreign_or_replaced_development_never_adopted(spark):
    spark.run("open")
    proof = spark.run()["predecessor"]
    spark.state = "DEVELOPMENT"
    for pid in (123, 456):
        spark.pid = pid
        spark.invocation = "c" * 32 if pid == 123 else "d" * 32
        assert spark.run(code=16)["predecessor"] is None
        for action in ("recover", "drain", "close"):
            spark.run(action, 16, proof=proof)
    spark.state = "DOWN"
    spark.residual = True
    assert spark.run(code=16)["facts"]["development"] == "UNBOUND"
    spark.run("drain", 16, proof=proof)
    assert spark.actions == [["stop", "os-device-agent"]]


def test_expired_observation(spark, monkeypatch):
    proof = spark.run()["predecessor"]
    monkeypatch.setattr(host, "time", SimpleNamespace(time=lambda: int(proof[:10]) + 121))
    spark.run("open", 16, proof=proof)
    assert not spark.actions


def test_exclusive_window(spark):
    assert spark.run("open")["phase"] == "OPEN"
    spark.run("close", 16)
    assert spark.run("drain")["phase"] == "DRAINED"
    assert spark.run("close")["phase"] == "CLOSED"
    assert spark.actions == [["stop", "os-device-agent"], ["start", "os-device-agent"]]


def test_alias_pending_and_stale_predecessor(spark):
    proof = spark.run()["predecessor"]
    with single_flight._hold("window.internal_2", spark.home):
        spark.run("open", 17, proof=proof)
    spark.invocation = "b" * 32
    spark.run("open", 16, proof=proof)
    spark.run("open", 16, drained=False)
    (spark.locks / "trial.pending").touch()
    assert "pending Trial transaction" in spark.run(code=16)["blockers"]
    spark.run("open", 16, proof=proof)
    assert not spark.actions


@pytest.mark.parametrize("lost", ["open", "close"])
def test_disconnect_never_replays(spark, lost):
    if lost == "close":
        spark.run("open")
        spark.run("drain")
    spark.lost = True
    spark.run(lost, 16)
    spark.lost = False
    proof = spark.run(code=16)["predecessor"]
    spark.run(lost, 16, proof=proof)
    assert spark.run("recover")["phase"] == ("CLOSED" if lost == "close" else "DRAINED")
    assert len(spark.actions) == (2 if lost == "close" else 1)


def test_boot_return_requires_original_production(spark):
    spark.run("open")
    spark.boot = spark.boot.replace("1", "3")
    spark.state = "PRODUCTION"
    spark.original["profiles"] = "other"
    assert "original Production evidence changed" in spark.run(code=16)["blockers"]
    spark.original["profiles"] = spark.approval["profiles"]
    assert spark.run("recover")["phase"] == "CLOSED"
    assert spark.actions == [["stop", "os-device-agent"]]


def test_lost_dispatch_channel_requires_reconciliation(spark, monkeypatch):
    def disconnected():
        raise TimeoutError

    monkeypatch.setattr(device, "connected", disconnected)
    spark.run("open", 16)
    assert spark.run("recover")["phase"] == "CLOSED"
    assert not spark.actions


def test_partial_observation_keeps_independent_slot_facts(monkeypatch):
    def busy(_):
        raise device.Refusal("pending jobs")

    monkeypatch.setattr(device, "services", busy)
    monkeypatch.setattr(device, "installation", lambda *_: {})
    monkeypatch.setattr(device, "installed_survey", lambda: dict(
        version=2, operations=RuntimeState().operations, trial=dict(state="ASSIGNED", session_id="private"),
        occupancy="FREE", live_complete=True, live=[], ollama="INACTIVE"))
    facts = device.observe({"account": "fixture"})
    assert facts["inventory"]["trial"] == "ASSIGNED" and facts["inventory"]["occupancy"] == "FREE"
    assert "pending jobs" in facts["blockers"] and "Production slot not proven EMPTY" in facts["blockers"]
    assert "private" not in json.dumps(facts)


def test_process_listener_and_jobs_must_agree(monkeypatch):
    prod = (123, "id", ["hash", "group", 8000])
    dev = (0, "", ["hash", "group", 8001])
    monkeypatch.setattr(device, "unit", lambda name, _: prod if name == device.PROD_UNIT else dev)
    monkeypatch.setattr(device, "check_workers", lambda _: None)
    replies = {device.CTL: "", "/usr/bin/ss": "LISTEN 0 4 0.0.0.0:8000 *:* users:((uvicorn,pid=123,fd=4))"}
    monkeypatch.setattr(device, "command", lambda exe, *_: replies[exe])
    assert device.services("user") == (prod, dev)
    replies[device.CTL] = "pending"
    with pytest.raises(ValueError):
        device.services("user")
    replies[device.CTL] = ""
    replies["/usr/bin/ss"] = replies["/usr/bin/ss"].replace("123", "999")
    with pytest.raises(ValueError):
        device.services("user")


@pytest.mark.parametrize("fault", ["identity", "operations", "live_complete", "trial", "ollama", "occupancy"])
def test_responder_must_prove_vacancy(monkeypatch, fault):
    state = RuntimeState(occupancy="FREE", live_complete=True, trial={"state": "EMPTY"},
                         ollama="INACTIVE").model_dump(mode="json")
    info = {"device_id": "expected"}
    replies = {"/health": dict(status="healthy", version="1.0.29"), "/info": dict(info),
               "/runtime/v2/state": state}
    monkeypatch.setattr(device, "get", replies.__getitem__)
    device.responder(info, {})
    if fault == "identity":
        replies["/info"]["device_id"] = "other"
    else:
        state[fault] = {"operations": {}, "live_complete": False, "trial": {"state": "ASSIGNED"},
                        "ollama": "ACTIVE", "occupancy": "PENDING"}[fault]
    with pytest.raises(ValueError):
        device.responder(info, {})


@pytest.mark.parametrize(("trial", "occupancy"), [("ASSIGNED", "FREE"), ("EMPTY", "PRODUCTIVE"),
                                                  ("UNKNOWN", "UNKNOWN")])
def test_status_preserves_blocked_inventory(spark, trial, occupancy):
    spark.inventory.update(trial=trial, occupancy=occupancy)
    spark.blockers.append("Production slot not proven EMPTY" if trial != "EMPTY" else "Device not FREE")
    result = spark.run(code=16)
    assert result["facts"]["inventory"] == spark.inventory
    assert result["blockers"] == spark.blockers and result["predecessor"] is None
    assert not (spark.home / "window.internal_2.json").exists()
