"""Offline handover through CLI, durable journal and Device dispatch."""

import hashlib
import io
import json
import shutil
import tarfile
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_organism.EC.device_agents.app.core.models import RuntimeState
from os_organism.EC.device_agents.deploy import __main__ as cli
from os_organism.EC.device_agents.deploy import _development as dev
from os_organism.EC.device_agents.deploy import _trial, binding, build, single_flight
from os_organism.EC.device_agents.deploy import _window as host
from os_organism.EC.device_agents.deploy import _window_admission as admission
from os_organism.EC.device_agents.deploy import _window_device as device

from . import test_build as fixtures

installed_trial = fixtures.installed_trial
productive_install = fixtures.productive_install
trial = fixtures.trial
local_assets = fixtures.local_assets
_OBSERVE = device.observe
_PAYLOAD = _trial._payload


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
                ("rev-parse", "--abbrev-ref", "HEAD"): s.branch,
                ("rev-parse", "HEAD"): s.commit, ("status", "--porcelain"): s.dirty,
                ("rev-parse", "--show-toplevel"): str(lane), ("symbolic-ref", "--short", "HEAD"): s.branch,
                ("rev-parse", "--symbolic-full-name", "@{u}"): "refs/remotes/origin/" + s.branch,
                ("rev-parse", "HEAD", "@{u}"): "\n".join([s.commit] * 2)}[tuple(args)]

    s.commit = approval["source"]
    s.attempt = approval["attempt"]
    monkeypatch.setattr(admission.git_read, "make_git_runner", lambda _: git)
    monkeypatch.setattr(build, "make_git_runner", lambda _: git)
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

    def services(account, failed=None, *, evidence=None):
        if evidence is not None:
            evidence.update(unrelated_jobs=0, queue="0"*64)
        if getattr(s, "exit", None):
            device.require(failed and device.terminal(s.exit, failed) and not s.residual, "uncertain exit")
        elif failed:
            raise device.Refusal("missing exit")
        return [(s.pid, s.invocation, policy) if s.state == target else (0, "", policy)
                for target, policy in zip(("PRODUCTION", "DEVELOPMENT"), s.original["units"])]

    def control(argv, **kwargs):
        assert s.locked
        assert kwargs["stdin"] == 42
        assert argv[:3] == ["/usr/bin/sudo", "-n", "/usr/bin/systemctl"]
        s.actions.append(argv[3:])
        s.state = ("PRODUCTION" if argv[4] == device.PROD_UNIT else "DEVELOPMENT") if argv[3] == "start" else "DOWN"
        if s.state == "DEVELOPMENT":
            s.pid += 1
            s.invocation = f"{s.pid:032x}"
            s.exit = None
            s.started = time.monotonic_ns() // 1000
            if hasattr(s, "root") and Path((s.root / "device-agent/current").read_text()).name == s.failed:
                s.state = "DOWN"
                s.exit = dict(ActiveState="failed", SubState="failed", MainPID="0", Result="exit-code",
                              ExecMainPID=str(s.pid), InvocationID=s.invocation, ExecMainCode="1", ExecMainStatus="1",
                              ExecMainStartTimestampMonotonic=str(s.started),
                              ExecMainExitTimestampMonotonic=str(time.monotonic_ns() // 1000))
                if s.fault == "disconnect":
                    raise ConnectionError
                if s.fault == "stale":
                    s.exit["ExecMainStartTimestampMonotonic"] = "1"
                s.residual = s.fault == "residual"

    monkeypatch.setattr(device, "observe", observe)
    monkeypatch.setattr(device, "no_development", lambda: not s.residual)
    monkeypatch.setattr(device, "services", services)
    monkeypatch.setattr(device, "installation", lambda *_: s.original)
    monkeypatch.setattr(device, "get", lambda _: {})
    monkeypatch.setattr(device, "subprocess", SimpleNamespace(run=control, DEVNULL=-1))

    class Wire:
        async def send(self, frame, *extra):
            value = json.loads(frame)
            if extra:
                self.request["candidate"] = value
                raw = extra[0][:-1] if s.partial else extra[0]
                self.answer = dev.change(self.request, self.answer, "stage", 42, raw)
            elif isinstance(value, dict):
                self.request = value
                self.answer = device.observe(value)
            elif value == "stage":
                return
            elif value in ("activate", "drain"):
                self.answer = dev.change(self.request, self.answer, value, 42)
                if s.lost:
                    raise ConnectionError
            elif value == "confirm":
                self.answer = device.observe(self.request)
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
        actual = cli.main(["window", action, "--attempt", s.attempt, *opts])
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


@pytest.mark.parametrize("key", ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"])
@pytest.mark.parametrize("value", ["", "redirect"])
def test_git_override_refused_before_contact(spark, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    assert spark.run(code=16)["blockers"] == ["redirected Git"]
    assert not spark.contacts


def test_provisioning_requires_its_own_marker(spark, monkeypatch):
    nested = spark.provision.parent / "nested"
    nested.mkdir()
    shutil.copyfile(spark.provision, nested / spark.provision.name)
    shutil.copytree(spark.locks, nested / spark.locks.name)
    monkeypatch.setattr(admission, "_STATE", nested)
    assert spark.run(code=16)["blockers"] == ["unverified provisioning root"]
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


def test_unverified_services_prevent_docker_probe(monkeypatch):
    monkeypatch.setattr(device, "command", lambda *_: "bad job")
    monkeypatch.setattr(device, "installed_survey", lambda: pytest.fail("unverified Docker"))
    assert "malformed systemd job" in device.observe({"account": "fixture"})["blockers"]


_BOOT = ("plymouth-quit-wait.service setvtrgb.service system-getty.slice serial-getty@ttyS0.service "
         "getty.target systemd-update-utmp-runlevel.service multi-user.target graphical.target").split()


def _systemd(jobs, changes=None):
    def probe(_, operation, *args):
        if operation == "list-jobs":
            return "\n".join(jobs)
        assert operation == "show"
        names = args[3:]
        if not names:
            return f"SystemState=starting\nNJobs={len(jobs)}"
        records = []
        for name in names:
            docker = name.startswith("docker.")
            running = name == _BOOT[0]
            props = dict(Id=name, Names=name, LoadState="loaded", NeedDaemonReload="no",
                         Job="0" if docker else next(j.split()[0] for j in jobs if j.split()[1] == name),
                         ActiveState="active" if docker else "activating" if running else "inactive",
                         SubState="running" if docker else "start" if running else "dead")
            if not docker:
                props.update(FragmentPath="/usr/lib/systemd/system/" + name, DropInPaths="",
                             Requires="", Wants="", BindsTo="", PartOf="", Requisite="", Conflicts="shutdown.target", ConflictedBy="", BoundBy="", RequiredBy="", ConsistsOf="",
                             PropagatesStopTo="", PropagatesReloadTo="", FailureAction="none", SuccessAction="none",
                             StartLimitAction="none", JobTimeoutAction="none", OnFailure="", OnSuccess="", Triggers="")
                if name.endswith(".service"):
                    binary = "/usr/bin/" + name.split(".")[0].split("@")[0]
                    props["ExecStart"] = "{ path=" + binary + " ; argv[]=" + binary + " ; ... }"
            props.update((changes or {}).get(name, {}))
            records.append("\n".join(f"{k}={v}" for k, v in props.items()))
        return "\n\n".join(records)

    return probe


def test_standalone_job_proof_and_transport(monkeypatch, tmp_path):
    import subprocess

    from os_organism.EC.device_agents.deploy import _handoff, _window_trial

    build._copy_activation_tooling(tmp_path)
    standalone = SimpleNamespace(__package__=None, __name__="archived")
    exec((tmp_path / "_window_device.py").read_bytes(), vars(standalone))
    jobs = [f"{n} {name} start " + ("waiting" if n > 1 else "running") for n, name in enumerate(_BOOT, 1)]
    standalone.command = _systemd(jobs)
    assert len(standalone.check_jobs()) == 8
    jobs.append("99 printer.service start waiting")
    standalone.check_jobs()
    for name in ("docker.socket", "containerd.service", "ollama.service", "os-device-agent.service",
                 "os-device-agent-dev.service", "reboot.target", "vllm-worker.service"):
        standalone.command = _systemd([*jobs, f"100 {name} start waiting"])
        with pytest.raises(standalone.Refusal):
            standalone.check_jobs()
    for unit, change in [
        ("docker.socket", dict(ActiveState="inactive")), ("docker.service", dict(SubState="dead")),
        (_BOOT[0], dict(Job="42")), (_BOOT[1], dict(NeedDaemonReload="yes")),
        (_BOOT[0], dict(Names=_BOOT[0] + " ollama.service")), (_BOOT[0], dict(ExecStart="/bin/sh")),
        (_BOOT[0], dict(Conflicts="docker.service")), (_BOOT[0], dict(SuccessAction="reboot")),
        (_BOOT[1], dict(Requires="os-device-agent.service")), (_BOOT[1], dict(OnFailure="poweroff.target")), (_BOOT[1], dict(Id="other.service")),
        (_BOOT[1], dict(PropagatesStopTo="os-device-agent-dev.service")),
    ]:
        standalone.command = _systemd(jobs, {unit: change})
        with pytest.raises(standalone.Refusal):
            standalone.check_jobs()
    for row in ("99 other.service start waiting", "100 printer.service start running", "1 short", "100 ... x y"):
        standalone.command = _systemd([*jobs, row])
        with pytest.raises(standalone.Refusal):
            standalone.check_jobs()

    def race(*args):
        result = _systemd(jobs)(*args)
        if args[-1] == "printer.service":
            jobs.pop()
        return result

    standalone.command = lambda *_: (_ for _ in ()).throw(OSError())
    with pytest.raises(standalone.Refusal, match="unavailable"):
        standalone.check_jobs()
    standalone.command = race
    with pytest.raises(standalone.Refusal, match="changed"):
        standalone.check_jobs()
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(host._trial_ssh, "_transport", lambda argv: argv)
    machine = SimpleNamespace(ssh_user="fixture", host="fixture.invalid")
    for argv in (host.channel(machine), _handoff.channel(machine), _window_trial._argv(machine, 8199)):
        assert len(subprocess.list2cmdline(argv).encode("utf-16-le")) < 64000
        assert len(argv[-1].encode()) < 131072


def test_process_listener_and_jobs_must_agree(monkeypatch):
    prod = (123, "id", ["hash", "group", 8000])
    dev = (0, "", ["hash", "group", 8001])
    monkeypatch.setattr(device, "unit", lambda name, _: prod if name == device.PROD_UNIT else dev)
    monkeypatch.setattr(device, "check_workers", lambda _: None)
    replies = {device.CTL: _systemd([]), "/usr/bin/ss": "LISTEN 0 4 0.0.0.0:8000 *:* users:((uvicorn,pid=123,fd=4))"}
    monkeypatch.setattr(device, "command", lambda exe, *args: replies[exe](exe, *args) if exe == device.CTL else replies[exe])
    assert device.services("user") == (prod, dev)
    replies[device.CTL] = _systemd(["10 graphical.target start waiting"],
                                   {"graphical.target": dict(Wants="docker.service")})
    replies["/usr/bin/ss"] = ""
    down = (0, "", ["hash", "group", 8000])
    monkeypatch.setattr(device, "unit", lambda name, _: down if name == device.PROD_UNIT else dev)
    assert device.services("user") == (down, dev)
    monkeypatch.setattr(device, "installation", lambda *_: {})
    monkeypatch.setattr(device, "installed_survey", lambda: dict(
        version=2, operations=RuntimeState().operations, trial=dict(state="ASSIGNED", session_id="private"),
        occupancy="FREE", live_complete=True, live=[], ollama="INACTIVE"))
    monkeypatch.setattr(device.development, "boot_id", lambda: "boot")
    facts = device.observe({"account": "fixture"})
    assert facts["inventory"]["trial"] == "ASSIGNED" and facts["inventory"]["occupancy"] == "FREE"
    assert "Production slot not proven EMPTY" in facts["blockers"] and "private" not in json.dumps(facts)
    assert host.report(facts, facts["blockers"])["facts"]["unrelated_jobs"] == 1
    replies[device.CTL] = _systemd(["pending"])
    with pytest.raises(ValueError):
        device.services("user")
    replies[device.CTL] = _systemd([])
    monkeypatch.setattr(device, "unit", lambda name, _: prod if name == device.PROD_UNIT else dev)
    replies["/usr/bin/ss"] = "LISTEN 0 4 0.0.0.0:8000 *:* users:((uvicorn,pid=999,fd=4))"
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


@pytest.fixture
def window(spark, tmp_path, monkeypatch):
    """Real archive, filesystem audit, protocol decisions and journal. No native I/O."""
    root = tmp_path / "dev"
    root.mkdir()
    spark.root = root
    spark.partial = False
    spark.failed = None
    spark.fault = None
    spark.stages = []
    machine = binding.list_bindings(spark.provision)["internal_2"]
    spark.original["units"][1][0] = dev.unit_hash(machine)
    monkeypatch.setattr(dev, "ROOT", root)
    monkeypatch.setattr(dev, "boot_id", lambda: spark.boot)
    monkeypatch.setattr(device, "observe", _OBSERVE)
    monkeypatch.setattr(device, "no_development", lambda: not any(root.iterdir()))
    monkeypatch.setattr(_trial, "_payload", _PAYLOAD)
    monkeypatch.setattr(dev, "points_to", lambda link, target: link.read_text() == str(target))
    monkeypatch.setattr(dev, "interpreter", lambda *_: None)

    def show(*args):
        assert args[:4] == (device.CTL, "show", "--all", device.DEV_UNIT + ".service")
        data = spark.exit or dict(ActiveState="active", SubState="running", MainPID=spark.pid,
                                  ExecMainPID=spark.pid, InvocationID=spark.invocation,
                                  ExecMainStartTimestampMonotonic=spark.started)
        text = "\n".join(f"{k}={v}" for k, v in data.items())
        if spark.fault == "replaced":
            spark.exit["InvocationID"] = "e" * 32
        return text

    monkeypatch.setattr(device, "command", show)

    def native(argv, *, cwd, env, stdin, pass_fds, **kwargs):
        assert spark.locked and stdin == 42 and pass_fds == (42,) and spark.state == "DOWN"
        assert env["HOME"] == str(root / "home") and env["TMPDIR"] == str(root / "tmp")
        assert env["UV_PYTHON_INSTALL_DIR"] == str(root / "python") and env["UV_LINK_MODE"] == "copy"
        assert argv[argv.index("--service") + 1] == device.DEV_UNIT and argv[argv.index("--port") + 1] == "8001"
        assert argv[argv.index("--agent-root") + 1] == str(root / "device-agent")
        mode = argv[argv.index("--mode") + 1].removeprefix("window-")
        scratch = cwd
        assert env["UV_PYTHON"] == (scratch / "agent/.python-version").read_text().strip()
        item = json.loads((scratch / "agent/release-manifest.json").read_bytes())
        item = dict(release=item["release_id"], version=item["agent"]["version"],
                    bundle_version=json.loads((scratch / "profiles/profile-manifest.json").read_bytes())["bundle_version"])
        manifest = json.loads((scratch / "profiles/profile-manifest.json").read_bytes())
        item.update(bundle=manifest["profile_bundle_id"], count=len(manifest["entries"]))
        assert argv[argv.index("--bundle-id")+1] == item["bundle"]
        for part, release in (("device-agent", item["release"]), ("profiles", item["bundle"])):
            target = root / part / "releases" / release
            if mode == "stage":
                if not target.exists():
                    shutil.copytree(scratch / ("agent" if part == "device-agent" else part), target)
                if part == "device-agent":
                    (target / "venv").mkdir()
                    (target / "venv/python").write_bytes(b"private")
                    (root / part / ".deploy.lock").touch()
                    spark.stages.append(item)
            else:
                (root / part / mode).write_text(str(target))

    monkeypatch.setattr(dev, "subprocess", SimpleNamespace(run=native, DEVNULL=-1))

    def state():
        assert not spark.locked
        return RuntimeState(occupancy="FREE", live_complete=True, trial={"state": "EMPTY"},
                            ollama="INACTIVE").model_dump(mode="json")

    def get(route, *, development=False):
        assert not spark.locked
        if not development:
            return {"/health": dict(status="healthy", version="1.0.29"), "/info": spark.original["info"],
                    "/runtime/v2/state": state()}[route]
        assert spark.state == "DEVELOPMENT"
        current = Path((root / "device-agent/current").read_text())
        item = next(i for i in spark.stages if i["release"] == current.name)
        info = json.loads((root / "device-agent/config/identity.json").read_bytes())
        info.update(platform="linux", target_type="dgx_spark", agent_version=item["version"],
                    release_id=item["release"], profile_bundle_version=item["bundle_version"], profile_bundle_id=item["bundle"])
        if spark.fault in ("foreign", "rollback"):
            info["device_id"] = "other"
        health = dict(status="healthy", version=item["version"], specs_count=item["count"])
        survey = state()
        return {"/health": health, "/info": info, "/runtime/v2/state": survey}[route]

    monkeypatch.setattr(device, "get", get)
    monkeypatch.setattr(device, "installed_survey", state)
    return spark


def test_archive_rejects_wrong_pin_and_link_before_extraction(window):
    auth = admission.admit(window.attempt)
    item, raw = dev.prepare(auth)
    with pytest.raises(device.Refusal, match="pins"):
        dev.archive(raw, dict(item, python="3.0.0"))
    with pytest.raises(device.Refusal, match="tooling"):
        dev.archive(raw, dict(item, **{"activate.sh": "0" * 64}))
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as bundle:
        member = tarfile.TarInfo("agent/app")
        member.type = tarfile.SYMTYPE
        member.linkname = "../../outside"
        bundle.addfile(member)
    with pytest.raises(device.Refusal, match="unsafe archive"):
        dev.archive(stream.getvalue(), dict(item, archive=dev.sha(stream.getvalue())))
    assert not any(window.root.iterdir())


def test_stage_activate_reentry_and_return(window):
    w = window
    w.run("open")
    assert w.run("stage")["phase"] == "STAGED"
    assert not (w.root / "device-agent/current").exists() and w.state == "DOWN"
    assert w.run("activate")["phase"] == "DEVELOPMENT"
    w.run("activate")
    w.run("drain")
    w.run("activate")
    w.run("drain")
    w.run("activate", 16)
    assert w.run("close")["phase"] == "CLOSED"
    assert len(w.stages) == 1
    assert w.actions == [["stop", device.PROD_UNIT], ["start", device.DEV_UNIT], ["stop", device.DEV_UNIT],
                         ["start", device.DEV_UNIT], ["stop", device.DEV_UNIT], ["start", device.PROD_UNIT]]
    assert not (w.locks / "window.internal_2.json").exists()


@pytest.mark.parametrize("fault", ["partial", "lock", "extra", "foreign", "interrupted", "failed", "trial"])
def test_development_refuses_uncertain_return(window, fault):
    w = window
    w.run("open")
    if fault == "partial":
        w.partial = True
        w.run("stage", 16)
        assert not any(w.root.iterdir())
    else:
        w.run("stage")
        base = w.root / "device-agent/releases" / w.stages[0]["release"]
        if fault in ("lock", "extra"):
            (base / ("uv.lock" if fault == "lock" else "extra")).write_bytes(b"bad")
        elif fault == "failed":
            w.failed = base.name
            w.run("activate", 16)
            assert w.state == "DOWN"
        else:
            w.lost = fault == "interrupted"
            w.run("activate", 16 if w.lost else 0)
            if fault == "foreign":
                w.invocation = "b" * 32
            if fault == "trial":
                (w.root / "device-agent/config/heavy").mkdir()
    assert w.run(code=16)["phase"] == "RECOVERY"
    w.run("close", 16, proof="invalid")
    assert ["start", device.PROD_UNIT] not in w.actions
    if fault != "failed":
        assert ["stop", device.DEV_UNIT] not in w.actions


@pytest.fixture
def reopened(window):
    w = window
    for action in ("open", "stage", "activate", "drain", "close"):
        w.run(action)
    w.commit, w.attempt = "2" * 40, "b" * 32
    w.approval.update(source=w.commit, attempt=w.attempt)
    (w.home / "reservation.json").write_bytes(host.encode(w.approval))
    w.run("open")
    return w


def test_host_only_commit_reuses_verified_generation(reopened):
    w = reopened
    path = w.home / "window.internal_2.json"
    original = json.loads(path.read_bytes())["store"]
    before = dev.seal(w.root)
    assert w.run("stage")["generation"]["source"] == "1" * 40
    assert w.run("activate")["phase"] == "DEVELOPMENT"
    record = json.loads(path.read_bytes())
    assert record["owner"] == w.approval and record["candidate"]["source"] == w.commit
    assert record["store"] == original and dev.seal(w.root) == before and len(w.stages) == 1
    w.run("drain")
    w.run("close")


def test_same_release_tooling_conflict_preserves_open(reopened, tmp_path, monkeypatch):
    w = reopened
    deploy = tmp_path / "deploy"
    for name in ("templates", "remote"):
        shutil.copytree(build._DA_ROOT / "deploy" / name, deploy / name)
    shutil.copyfile(build._DA_ROOT / "deploy/_window_device.py", deploy / "_window_device.py")
    shutil.copyfile(deploy / "_window_device.py", deploy / "remote/_window_device.py")
    tool = deploy / "remote/activate.sh"
    tool.write_bytes(tool.read_bytes() + b"\n# changed\n")
    monkeypatch.setattr(dev, "__file__", str(deploy / "_development.py"))
    for name in ("uv.lock", ".python-version"):
        shutil.copyfile(build._DA_ROOT / name, tmp_path / name)
    monkeypatch.setattr(build, "_copy_activation_tooling",
                        lambda target: [shutil.copyfile(deploy / "remote" / n, target / n) for n in dev.TOOLS])
    before = dev.seal(w.root)
    assert w.run("stage", 16)["phase"] == "OPEN"
    assert w.run("activate", 16)["phase"] == "OPEN"
    assert dev.seal(w.root) == before and len(w.stages) == 1
    w.run("drain")
    w.run("close")


@pytest.mark.parametrize("fault", [None, "disconnect", "residual", "replaced", "stale", "foreign", "rollback"])
def test_failed_upgrade_verifies_live_rollback(reopened, tmp_path, monkeypatch, fault):
    w = reopened
    previous = w.stages[0]["release"]
    source = tmp_path / "source"
    for name in ("app", "targets", "deploy/remote"):
        shutil.copytree(build._DA_ROOT / name, source / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("uv.lock", "pyproject.toml", ".python-version"):
        shutil.copyfile(build._DA_ROOT / name, source / name)
    shutil.copyfile(build._DA_ROOT / "deploy/_window_device.py", source / "deploy/_window_device.py")
    (source / "app/revision.py").write_text("revision = 2")
    monkeypatch.setattr(build, "_DA_ROOT", source)
    monkeypatch.setattr(_trial, "_ROOT", source)
    w.run("stage")
    w.fault = fault
    candidate = w.stages[-1]["release"]
    w.failed = candidate if fault != "foreign" else None
    calls = len(w.actions)
    if fault:
        assert w.run("activate", 16)["phase"] == "RECOVERY"
        assert w.run(code=16)["phase"] == "RECOVERY"
        assert w.actions[calls:] == [["start", device.DEV_UNIT]] * (2 if fault == "rollback" else 1)
        expected = previous if fault == "rollback" else candidate
        assert Path((w.root / "device-agent/current").read_text()).name == expected
        return
    assert w.run("activate", 16)["phase"] == "ROLLED_BACK"
    assert Path((w.root / "device-agent/current").read_text()).name == previous
    assert w.run()["phase"] == "DEVELOPMENT"
    assert w.actions[calls:] == [["start", device.DEV_UNIT], ["start", device.DEV_UNIT]]
    w.run("drain")
    w.run("close")


def test_window_ports_and_dispatch_fence(monkeypatch):
    from os_organism.EC.device_agents.app.core import _window as bridge
    from os_organism.EC.device_agents.deploy import _window_trial as pl

    cid = "f"*64
    agent = "LISTEN 0 0 127.0.0.1:8001 *:* users:pid=45,"
    model = "LISTEN 0 0 0.0.0.0:8199 *:* cgroup:/system.slice/docker-" + cid + ".scope"
    direct = "ESTAB 0 0 127.0.0.1:8199 127.0.0.1:32000"
    reverse = "ESTAB 0 0 127.0.0.1:32000 127.0.0.1:8199 users:pid=99,"
    assert bridge._ports([agent, model, direct, reverse], 8199, 45, cid, 99, connected=True)
    for lines in ([agent, model, direct], [agent, model, direct, reverse.replace("99,", "98,")],
                  [agent, model.replace(cid, "d"*64)], [agent, model, agent],
                  [agent, model, agent.replace("8001", "8000")], [agent.replace("45", "90")]):
        with pytest.raises(PermissionError):
            bridge._ports(lines, 8199, 45, cid, 99)
    rows = "127.0.0.1,18001,22,Listen,0,0.0.0.0\n127.0.0.1,18199,22,Listen,0,0.0.0.0"
    monkeypatch.setattr(pl, "subprocess", SimpleNamespace(check_output=lambda *a, **kw: rows))
    pl._ports(22)
    for pid in (None, 23):
        with pytest.raises(device.Refusal):
            pl._ports(pid)
    request = direct.replace(":8199", ":8001")
    source = reverse.replace(":8199", ":8001")
    assert bridge._ports([agent, model, request, source], 8199, 45, cid, 99, request_peer=32000)
    for peer in (32001, 0):
        with pytest.raises(PermissionError):
            bridge._ports([agent, model, request, source], 8199, 45, cid, 99, request_peer=peer)


def test_active_channel_loss_and_recovery(window, installed_trial, productive_install, tmp_path, monkeypatch):
    import asyncio

    from os_organism.EC.device_agents.app.core import _productive
    from os_organism.EC.device_agents.deploy import _window_trial as pl
    from os_organism.EC.registry import generator
    from os_organism.EC.registry.store import RegistryStore

    w = window
    w.run("open")
    with pytest.raises(device.Refusal):
        pl.Window(w.attempt)
    productive_install[4]["name"] = "vllm_one"
    candidate = installed_trial[-1]["A"]
    files = json.loads(candidate["raw"])["files"]
    flat = tmp_path / "flat"
    for name, value in files.items():
        if name.endswith(".json") or name == "one.yaml":
            (flat / ("canonical.yaml" if name == "one.yaml" else name)).write_bytes(value.encode())
    (flat / "vllm_one_start.sh").write_bytes(_productive.STUB)
    bundle = build.compute_profile_bundle_id(flat)
    profiles = [p.stem for p in flat.glob("*.yaml") if not p.name.endswith(".llmargs.yaml")]
    assert len(profiles) == 7
    db = admission._LANE / "private.db"
    with RegistryStore(db, create=True) as store:
        store.connection.execute("CREATE TABLE runtime_instances(runtime_profile_id TEXT)")
    monkeypatch.setattr(admission.state_root, "registry_db_path", lambda: db)

    def generate(rows, directory, **kwargs):
        assert kwargs["productive_composition"] and kwargs["client_id"] == "internal_2"
        shutil.copytree(flat, directory, dirs_exist_ok=True)
        return SimpleNamespace(refusals=[], generated_profiles=profiles, profile_bundle_id=bundle,
                               files=[SimpleNamespace(content=_productive.STUB.decode())])

    monkeypatch.setattr(generator, "generate_client_release", generate)
    monkeypatch.setattr(pl, "_ports", lambda pid=None, **kwargs: None)
    monkeypatch.setattr(dev, "drained", lambda item: None)
    pins = dict(port=8199, package=dev.sha(candidate["raw"].encode()), launch=dev.sha(host.encode(candidate["launch"])))
    expected = dict(request=dict(profile_bundle_id=bundle), expected_profiles=dict.fromkeys(profiles, "b"*64))
    data = dict(reservation=dev.sha(host.encode(w.approval)), trial=pins, manifest=[], expected=expected)
    descriptor = w.home / ("v2-" + w.attempt + ".json")
    host.save(descriptor, data)
    assert w.run("stage")["phase"] == "STAGED"
    assert w.run("activate")["phase"] == "DEVELOPMENT"
    assert w.stages[-1]["bundle"] == bundle
    current = pl.Window(w.attempt)
    argv = pl._argv(current.machine, current.port)
    assert argv.count("-L") == 2 and "127.0.0.1:18199:127.0.0.1:8199" in argv
    assert "/opt/os_organism-dev/device-agent/current/venv/bin/python" in argv[-1]
    assert "-L" not in pl._argv(current.machine, None)
    from os_organism.EC.device_agents.app.core import _window as bridge

    monkeypatch.setattr(bridge, "_environment", lambda *args: None)
    monkeypatch.setattr(bridge, "signal", SimpleNamespace(alarm=lambda _: None))
    monkeypatch.setattr(bridge.inventory, "DEVELOPMENT", True)
    monkeypatch.setattr(device, "connected", lambda: None)
    frames = []
    monkeypatch.setattr(bridge, "_frame", lambda limit: frames.pop(0))

    def authorize(raw):
        request = json.loads(raw)
        prev = request["previous"]
        former = dict(generation=prev["generation"], session=prev["session"]) if prev and prev["session"] else None
        frames.append(host.encode(dict(authorize=request, former=former)))

    monkeypatch.setattr(bridge, "_send", authorize)

    def change(op=None, previous=None):
        assign = op == "assign"
        package = candidate["raw"].encode() if assign else None
        order = pl._trial_cli._order(current, op, previous, [], candidate["launch"] if assign else None, package)
        frames.extend(_trial._header(current, order if op else b""))
        if op:
            frames.append(package or b"")
        return bridge._slot(device, current.proof, 77)

    empty = change("initialize")
    assert empty["state"] == "EMPTY" and change() == empty
    slot = change("assign", empty)
    assert slot == change() and slot["bundle"] == pins["package"]
    with pytest.raises(PermissionError):
        change("assign", empty)
    effects = []
    cid = "d"*64

    class Wire:
        process = SimpleNamespace(pid=123, returncode=None)

        async def send(self, raw):
            self.action = json.loads(raw)
            if self.action == "b"*32:
                effects.append("start")

        async def receive(self, _):
            if self.action == "b"*32:
                raise TimeoutError
            if self.action["op"] == "start":
                return host.encode(dict(confirm="b"*32))
            return host.encode(dict(predecessor=current.trust, instance=cid if effects else None, listening=False))

    @asynccontextmanager
    async def channel(self, mode):
        assert mode == "runtime"
        yield Wire()

    monkeypatch.setattr(pl.Window, "connection", channel)

    class Client:
        def __init__(self, **options):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        def build_request(self, method, url, **options):
            assert method == "POST" and url == current.url + "/runtime/v2/heavy/start"
            return options

        async def send(self, options):
            stream = SimpleNamespace(get_extra_info=lambda _: SimpleNamespace(getpeername=lambda: ("127.0.0.1", 18001)))
            await options["extensions"]["trace"]("connection.connect_tcp.complete", {"return_value": stream})
            await asyncio.Event().wait()

    monkeypatch.setattr(pl.httpx2, "AsyncClient", Client)

    async def run():
        with pytest.raises(TimeoutError):
            async with current.runtime(slot):
                await current.request("start", body={})
        assert current.marker.exists()
        with pytest.raises(device.Refusal):
            pl.drained(current.auth)
        for recover in (True, False):
            with pytest.raises(device.Refusal):
                async with pl.Window(w.attempt).runtime(slot, recover=recover):
                    pytest.fail("replayed unknown effect")
        with pytest.raises(device.Refusal):
            async with pl.Window(w.attempt).runtime(slot, recover=True, instance="f"*64):
                pytest.fail("foreign receipt")
        async with pl.Window(w.attempt).runtime(slot, recover=True, instance=cid):
            pass
        assert effects == ["start"] and not current.marker.exists()
        host.save(descriptor, dict(data, reservation="0"*64))
        with pytest.raises(device.Refusal):
            pl.Window(w.attempt)

    asyncio.run(run())
    assert change("clear", slot)["state"] == "EMPTY"
    assert w.run("drain")["drain"] == dict(trial="EMPTY", occupancy="FREE", tunnels=0, writers=0, listeners=0)
    w.run("close")


@pytest.mark.parametrize("fault", ["delay", "lost", "parent", "http"])
def test_delayed_window_arm_never_dispatches(fault, monkeypatch):
    import os
    import sys

    from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner

    monkeypatch.setattr(runner.inventory, "DEVELOPMENT", True)
    monkeypatch.setattr(runner.guard, "now", lambda: 100)
    monkeypatch.setattr(runner, "_http_connected", lambda _: fault != "http")
    poller = SimpleNamespace(register=lambda *args: None, poll=lambda _: fault == "lost")
    monkeypatch.setitem(sys.modules, "select", SimpleNamespace(poll=lambda: poller, POLLIN=1, POLLERR=2,
                                                              POLLHUP=4, POLLRDHUP=8))
    monkeypatch.setattr(runner, "socket", SimpleNamespace(AF_UNIX=1, SOCK_DGRAM=2, socket=lambda *args:
                        SimpleNamespace(bind=lambda addr: None)))
    state = SimpleNamespace(policy=dict(grace_seconds=0), record=SimpleNamespace(trigger=None, operation="1"*32),
                            deadline=5000, next_sample=101, sample=lambda: None, publish=lambda: None,
                            window=(33, os.getppid() + (fault == "parent"), 100 if fault == "delay" else 101, 31001))
    pool = SimpleNamespace(submit=lambda *a: pytest.fail("late launch"))
    with pytest.raises(PermissionError, match="expired"):
        runner._Watch.arm(state, pool, [], ())
    assert state.record.phase == "aborted"


@pytest.mark.parametrize("fault", ["production", "boot", "replaced", "job"])
def test_active_window_rechecks_service(fault, monkeypatch):
    from os_organism.EC.device_agents.app.core import _window as bridge

    monkeypatch.setattr(bridge.inventory, "DEVELOPMENT", True)
    monkeypatch.setattr(bridge.inventory, "_AGENT", device.DEV)
    monkeypatch.setattr(dev, "boot_id", lambda: "old" if fault == "boot" else "boot")
    monkeypatch.setattr(device, "command", _systemd(["job"] if fault == "job" else []))
    monkeypatch.setattr(device, "unit", lambda name, account: (
        (int(fault == "production"), "", []) if name == device.PROD_UNIT else
        (4, "new" if fault == "replaced" else "same", ["hash"])))
    with pytest.raises(device.Refusal if fault == "job" else PermissionError):
        bridge._environment(device, dict(item=dict(unit="hash"), account="test", boot="boot", process=[4, "same"]))


def test_attributed_guard_overlap(tmp_path, monkeypatch):
    import asyncio
    import os

    from os_organism.EC.device_agents.deploy import _window_trial as pl

    host = "127.0.0.1"
    pid = os.getpid()
    listeners = [f"{host},{port},22,Listen,0,0.0.0.0" for port in (18001, 18199)]

    def pair(source, port):
        return [f"{host},{source},{pid},Established,{port},{host}",
                f"{host},{port},22,Established,{source},{host}"]

    def sock(source, port):
        return SimpleNamespace(getsockname=lambda: (host, source), getpeername=lambda: (host, port))

    rows = listeners + pair(51001, 18199)
    monkeypatch.setattr(pl, "subprocess", SimpleNamespace(check_output=lambda *a, **kw: "\n".join(rows)))
    w = object.__new__(pl.Window)
    w.check = lambda: None
    w.wire = SimpleNamespace(process=SimpleNamespace(pid=22, returncode=None))
    w.pending, w.marker = tmp_path / "pending", tmp_path / "channel"
    w.decision = {"effect": None}
    w.marker.write_bytes(pl.encode(w.decision))
    w.model_socket = sock(51001, 18199)
    w.guard_socket = w.guard_connecting = None

    async def check():
        await w._channel_check()
        async with w.guard_request() as trace:
            rows.extend(pair(51002, 18001))
            checking = asyncio.create_task(w._channel_check())
            await asyncio.sleep(0)
            assert not checking.done()
            stream = SimpleNamespace(get_extra_info=lambda key: sock(51002, 18001))
            await trace("connection.connect_tcp.complete", {"return_value": stream})
            await checking
            async with w.progress_request() as progress:
                rows.extend(pair(51006, 18001))
                stream = SimpleNamespace(get_extra_info=lambda key: sock(51006, 18001))
                await progress("connection.connect_tcp.complete", {"return_value": stream})
                await w._channel_check()
                rows.pop()
                with pytest.raises(device.Refusal):
                    await w._channel_check()
                rows.pop()
            valid = rows.copy()
            for invalid in (valid[:-1], valid + pair(51003, 18001), valid + pair(51004, 18199),
                            valid + listeners[:1], valid[1:], valid[:-2] + pair(51005, 18001),
                            [line.replace(f",{pid},Established", ",99999,Established") for line in valid],
                            [line.replace(",22,Listen", ",23,Listen") for line in valid],
                            [line.replace("Established", "CloseWait") for line in valid],
                            [line.replace(f",18001,{host}", ",18001,127.0.0.2") for line in valid]):
                rows[:] = invalid
                with pytest.raises(device.Refusal):
                    await w._channel_check()
            rows[:] = valid
        with pytest.raises(device.Refusal):
            await w._channel_check()
        del rows[-2:]
        await w._channel_check()
        w.model_socket = None
        with pytest.raises(device.Refusal):
            await w._channel_check()
        with pytest.raises(device.Refusal):
            pl._ports()

    asyncio.run(check())


@pytest.mark.parametrize("fault", [None, "crossed", "stale", "disconnect", "contended", "generation", "ollama", "productive"])
def test_running_service_stop_confirmation(monkeypatch, fault):
    import os
    import select
    import subprocess
    from dataclasses import make_dataclass
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from os_organism.EC.device_agents.app.core import _window as bridge
    from os_organism.EC.device_agents.app.main import app

    identity = "d"*64
    bundle = "b"*64
    body = dict(namespace="trial", profile_id="one", candidate_session_id="c"*64,
                candidate_bundle_id=bundle, expected_instance_id=identity)
    path = "/runtime/v2/heavy/stop"
    key = "1"*32
    action = dict(op="stop", key=key, path=path, body=body, instance=identity, slot=dict(bundle=bundle))
    if fault in ("ollama", "productive"):
        body = {} if fault == "ollama" else dict(namespace="productive", profile_id="one", expected_instance_id=identity)
        path = "/runtime/ollama/stop" if fault == "ollama" else path
        action.update(body=body, path=path, slot=dict(bundle=None),
                      instance=None if fault == "ollama" else identity)
    if fault == "crossed":
        action["body"] = dict(body, expected_instance_id="e"*64)
    proof = dict(item=dict(code=bridge._sha(b"code")), process=[os.getpid(), "invocation"],
                 trial=dict(package=bundle, port=8199))
    channel = MagicMock()
    channel.__enter__.return_value = channel
    sockets = MagicMock()
    sockets.socket.return_value.__enter__.return_value.accept.return_value = channel, None
    monkeypatch.setattr(bridge, "socket", sockets)
    monkeypatch.setattr(bridge, "_pid", lambda _: 52)
    monkeypatch.setattr(bridge, "Path", lambda p: SimpleNamespace(
        read_text=lambda: "sshd" if p.endswith("/comm") else "52 (bridge) S 99"))
    monkeypatch.setattr(bridge.inventory, "DEVELOPMENT", True)
    frames = []

    def receive(size):
        sent = json.loads(channel.sendall.call_args.args[0])
        if "confirm" not in sent:
            assert sent == dict(body=body, path=path, key=key, peer=31001)
            return host.encode(dict(proof=proof, action=action, parent=99))
        frames.append(sent)
        if fault == "disconnect":
            raise ConnectionError
        return host.encode(dict(confirm="stale") if fault == "stale" else sent)

    channel.recv.side_effect = receive
    held = []

    @contextmanager
    def exclusive(_):
        if fault == "contended" or held:
            raise FileExistsError
        held.append(9)
        try:
            yield 9
        finally:
            held.pop()

    @contextmanager
    def deployment():
        def check():
            assert held == [9]

        check.pass_fds = (7, 8)
        check.agent_manifest = b"changed" if fault == "generation" else b"code"
        slot = make_dataclass("Slot", ["bundle"])(action["slot"]["bundle"])
        release = (Path("fixtures"), [dict(profile_id="one", spec="spec", stop_script="stop")],
                   {"spec": "profile: {}"}, b"profiles")
        yield SimpleNamespace(summary=lambda: slot), release, check

    monkeypatch.setattr(bridge, "_exclusive", exclusive)
    monkeypatch.setattr(bridge.inventory, "_deployment", deployment)
    lines = (f"LISTEN 0 0 127.0.0.1:8001 *:* users:pid={os.getpid()},\n"
             "ESTAB 0 0 127.0.0.1:8001 127.0.0.1:31001\n"
             "ESTAB 0 0 127.0.0.1:31001 127.0.0.1:8001 users:pid=99,")
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: lines)
    original = select.select
    monkeypatch.setattr(select, "select", lambda r, *a: ([], [], []) if r == [channel] else original(r, *a))
    effects = []
    linux = bridge.resolver.linux

    def dispatch(cid, profile, session, candidate, check):
        check.window()
        with pytest.raises(FileExistsError), exclusive(None):
            pytest.fail("deployment entered")
        effects.append((cid, check.pass_fds))

    monkeypatch.setattr(linux, "stop_trial", dispatch)
    if fault == "ollama":
        monkeypatch.setattr(linux, "observe_state", lambda: SimpleNamespace(
            live_complete=True, live=[], occupancy="OLLAMA"))
        monkeypatch.setattr(bridge.resolver.service_manager, "stop_service",
                            lambda name, stdin: effects.append((name, stdin)) or SimpleNamespace(returncode=0))
    if fault == "productive":
        monkeypatch.setattr(bridge.resolver.spec_loader, "_validate_spec",
                            lambda *args: dict(qualified=dict(container_name="vllm_one")))
        monkeypatch.setattr(linux, "named_container", lambda _: identity)
        monkeypatch.setattr(linux, "verify_owned", lambda *args: None)
        monkeypatch.setattr(linux, "removal_confirmed", lambda *args: bool(effects))
        monkeypatch.setattr(linux, "mediated_command", lambda *args, owned: owned)
        monkeypatch.setattr(bridge.resolver, "_PROCESS", lambda cmd, **kw:
                            effects.append((cmd, kw["pass_fds"])) or SimpleNamespace(returncode=0, stdout=b""))
    client = TestClient(app, client=("127.0.0.1", 31001))
    response = client.post(path, json=body, headers={"X-Os-Window": key})
    assert not held
    if fault == "ollama":
        assert response.json()["success"] and effects == [("ollama", 9)] and len(frames) == 1
    elif fault and fault != "productive":
        assert not response.is_success and not effects
    else:
        assert response.json() == dict(outcome="OFF", instance_id=identity)
        assert len(frames) == 1 and effects == [(identity, (7, 8, 9))]
        assert json.loads(channel.sendall.call_args.args[0]) == {"done": True}
