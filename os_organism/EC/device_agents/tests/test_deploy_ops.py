import datetime
import io
import subprocess
import tarfile

import pytest

from os_organism.EC.device_agents.app import __version__
from os_organism.EC.device_agents.deploy import binding as binding_mod
from os_organism.EC.device_agents.deploy import build, ops
from os_organism.EC.device_agents.deploy.__main__ import main as deploy_main
from os_organism.EC.device_agents.deploy.binding import Binding

from ._release_fixture import CLIENT_ID, write_release

MANIFEST = {
    "platform": "linux", "target_type": "dgx_spark",
    "agent": {"bind_host": "0.0.0.0", "port": 8000},
    "layout": {"agent_root": "/opt/os_organism/device-agent", "profiles_root": "/opt/os_organism/profiles"},
}


def _binding():
    return Binding(
        name="spark", target_type="dgx_spark", host="spark-1", ssh_user="gep",
        service_user="svc", service_group="grp", client_id="internal_2",
        agent_id="a_i2", device_id="dev-xyz", device_name="spark-1",
        uv_bin="/home/gepetto/.local/bin/uv", defaults_applied=[],
    )


def _cp(rc, stdout=None):
    return subprocess.CompletedProcess([], rc, stdout=stdout, stderr=None)


class _Runner:
    """Records (argv, kwargs); returns queued results, else default rc=0/stdout=None
    (mimics an uncaptured subprocess.run)."""

    def __init__(self, results=None):
        self.calls = []
        self.results = results or []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        i = len(self.calls) - 1
        return self.results[i] if i < len(self.results) else _cp(0)

    def argvs(self):
        return [c[0] for c in self.calls]


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("bundle") / "b.tar.gz"
    build.build_bundle(
        "dgx_spark", out,
        profiles_dir=write_release(tmp_path_factory.mktemp("release")),
        client_id=CLIENT_ID,
        today=datetime.date(2026, 7, 11),
    )
    return out



@pytest.fixture
def locks(tmp_path):
    """Device deploy-lock directory under `tmp_path`.

    Passed EXPLICITLY to every `ops` entry these tests call. The production
    default is `<active state root>/deploy-locks`, so a call that omits it
    writes a lock file into the operator's live state directory -- which is
    exactly what happened once during BL-152 AP-3B before this fixture
    existed. `TestLocksAreAlwaysRedirected` makes omitting it a test failure.
    """
    return tmp_path / "deploy-locks"


# === deploy ===

def test_changed_profile_id_refused_before_transfer(bundle, locks, tmp_path):
    changed = tmp_path / "changed.tar.gz"
    _, original = ops.read_bundle_ids(bundle)
    with tarfile.open(bundle) as source, tarfile.open(changed, "w:gz") as dest:
        for item in source:
            data = source.extractfile(item).read()
            if item.name == "profiles/profile-manifest.json":
                data = data.replace(original.encode(), b"0" * 64)
            dest.addfile(item, io.BytesIO(data))
    runner = _Runner()
    assert ops.deploy(_binding(), MANIFEST, changed, runner=runner, locks_dir=locks) == 10
    assert not runner.calls


def test_deploy_command_construction(bundle, locks):
    runner = _Runner(results=[_cp(0), _cp(0, "ok")])  # scp, activate
    ops.deploy(_binding(), MANIFEST, bundle, timeout=123, runner=runner,
               locks_dir=locks)

    scp_argv, _ = runner.calls[0]
    assert scp_argv[0] == "scp" and "BatchMode=yes" in scp_argv
    assert scp_argv[-1] == f"gep@spark-1:{bundle.name}"

    ssh_argv, ssh_kw = runner.calls[1]
    assert ssh_argv[0] == "ssh" and "BatchMode=yes" in ssh_argv and "-t" not in ssh_argv
    remote = ssh_argv[-1]
    assert "activate.sh" in remote
    assert "--agent-root /opt/os_organism/device-agent" in remote
    assert "--profiles-root /opt/os_organism/profiles" in remote
    assert "--service os-device-agent" in remote
    assert "--port 8000" in remote
    # The two ids travel separately and neither mentions the other's part:
    # --release-id names the agent, --bundle-id the profile content.
    release_id, profile_bundle_id = ops.read_bundle_ids(bundle)
    assert release_id == f"agent-{__version__}-" + release_id.rsplit("-", 1)[1]
    assert "profiles" not in release_id
    assert f"--release-id {release_id}" in remote
    assert f"--bundle-id {profile_bundle_id}" in remote
    assert len(profile_bundle_id) == 64
    assert "--uv-bin /home/gepetto/.local/bin/uv" in remote
    assert ssh_kw.get("timeout") == 123
    assert ssh_kw.get("capture_output") is True


@pytest.mark.parametrize("rc,status", [
    (0, "OK"), (10, "VALIDATION_FAILED"), (11, "INTEGRITY_CONFLICT"),
    (12, "DEPLOYMENT_BUSY"), (13, "FIRST_ACTIVATION_FAILED"),
    (14, "ACTIVATION_FAILED_ROLLED_BACK"), (15, "ROLLBACK_FAILED"),
])
def test_deploy_exit_code_mapping(bundle, capsys, locks, rc, status):
    runner = _Runner(results=[_cp(0), _cp(rc, "done")])
    got = ops.deploy(_binding(), MANIFEST, bundle, runner=runner, locks_dir=locks)
    assert got == rc
    assert f"status: {status}" in capsys.readouterr().out


def test_deploy_unchanged_token(bundle, capsys, locks):
    runner = _Runner(results=[_cp(0), _cp(0, "UNCHANGED\n")])
    assert ops.deploy(
        _binding(), MANIFEST, bundle, runner=runner, locks_dir=locks) == 0
    assert "status: UNCHANGED" in capsys.readouterr().out


def test_deploy_scp_failure_short_circuits(bundle, capsys, locks):
    runner = _Runner(results=[_cp(255)])  # scp fails (stdout None), activate never runs
    assert ops.deploy(
        _binding(), MANIFEST, bundle, runner=runner, locks_dir=locks) == 255
    assert len(runner.calls) == 1


# === bootstrap ===

def test_bootstrap_sequence_and_interactivity(bundle, capsys, locks):
    runner = _Runner()
    rc = ops.bootstrap(_binding(), MANIFEST, bundle, runner=runner,
                       locks_dir=locks)
    assert rc == 0

    argvs = runner.argvs()
    ssh_calls = [a for a in argvs if a[0] == "ssh"]
    scp_calls = [a for a in argvs if a[0] == "scp"]

    # 10 ops: s1 ssh, s2 ssh, s3 scp+ssh (identity), s3b scp+ssh (agent.env), s4 scp+ssh (unit), s5 scp+ssh
    assert len(runner.calls) == 10
    assert len(ssh_calls) == 6 and len(scp_calls) == 4

    # every ssh is interactive; no scp uses BatchMode (password prompts allowed)
    assert all("-t" in a for a in ssh_calls)
    assert all("BatchMode=yes" not in a for a in scp_calls)

    # step 2 creates AND chowns both roots: activate.sh runs as the service user
    # and cannot create a profiles root under root-owned /opt/os_organism.
    # step 3 identity; step 4 unit install; step 5 activate
    assert any(
        "sudo mkdir -p /opt/os_organism/device-agent/releases" in a[-1]
        and "/opt/os_organism/profiles/releases" in a[-1]
        and "chown -R svc:grp /opt/os_organism/device-agent /opt/os_organism/profiles" in a[-1]
        for a in ssh_calls
    )
    assert any("/opt/os_organism/device-agent/config/identity.json" in a[-1] for a in ssh_calls)
    assert any(
        "/etc/systemd/system/os-device-agent.service" in a[-1]
        and "daemon-reload" in a[-1] and "enable os-device-agent" in a[-1]
        for a in ssh_calls
    )
    assert any("activate.sh" in a[-1] for a in ssh_calls)

    # provisioning scp destinations
    assert any(a[-1] == "gep@spark-1:~/.os_organism-identity.json" for a in scp_calls)
    assert any(a[-1] == "gep@spark-1:~/.os_organism-unit.service" for a in scp_calls)
    assert any(a[-1] == "gep@spark-1:~/.os_organism-agent.env" for a in scp_calls)

    # agent.env is seeded only-if-absent (must not clobber an active asyncio fallback)
    assert any(
        "test -f /opt/os_organism/device-agent/config/agent.env ||" in a[-1]
        and "cp ~/.os_organism-agent.env /opt/os_organism/device-agent/config/agent.env" in a[-1]
        for a in ssh_calls
    )

    # echo-before-run: step headers + a "+ " announce per executed command
    out = capsys.readouterr().out
    for n in range(1, 6):
        assert f"step {n}:" in out
    assert out.count("+ ") >= len(runner.calls)

    # the identity file is scp'd from a local temp; the sudo-cp targets config
    assert any("cp ~/.os_organism-identity.json /opt/os_organism/device-agent/config/identity.json"
               in a[-1] for a in ssh_calls)


# === CLI wiring (no ssh) ===

def _as_production(monkeypatch):
    """Past the D1 gate (BL-168 AC2), so a case reaches what comes after it."""
    from os_organism.EC.device_agents.deploy import __main__ as deploy_cli

    monkeypatch.setattr(deploy_cli, "production_refusal", lambda: None)


@pytest.mark.parametrize("command", ["deploy", "bootstrap"])
def test_cli_deploy_binding_error_exit(tmp_path, monkeypatch, capsys, command):
    _as_production(monkeypatch)
    monkeypatch.setattr(binding_mod, "_DEFAULT_BINDING_PATH", tmp_path / "absent.yaml")
    rc = deploy_main([command, "--target", "spark", "--bundle", str(tmp_path / "x.tar.gz")])
    assert rc == 3
    assert "binding error" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [
    ["deploy", "--target", "spark", "--bundle", "x.tar.gz"],
    ["deploy-profiles", "--target", "spark", "--release", "release-dir"],
    ["bootstrap", "--target", "spark", "--bundle", "x.tar.gz"],
], ids=["deploy", "deploy-profiles", "bootstrap"])
def test_cli_off_production_refuses_before_the_binding_or_any_transport(
    monkeypatch, capsys, argv
):
    """BL-168 AC2 (F162-35), call order: the real predicate answers for this
    checkout -- a dev lane is never production -- and the binding read, every
    ops entry and the process spawner are tripwires."""
    touched: list[str] = []

    def tripwire(name):
        def _hit(*_a, **_k):
            touched.append(name)
            raise AssertionError(f"{name} reached before the D1 gate")
        return _hit

    from os_organism.EC.device_agents.deploy import __main__ as deploy_cli

    monkeypatch.setattr(deploy_cli, "load_binding", tripwire("binding read"))
    for name in ("deploy", "deploy_profiles", "bootstrap"):
        monkeypatch.setattr(ops, name, tripwire(f"ops.{name}"))
    monkeypatch.setattr(subprocess, "run", tripwire("subprocess.run"))
    monkeypatch.setattr(subprocess, "Popen", tripwire("subprocess.Popen"))

    assert deploy_main(argv) == 3
    assert touched == []
    assert "refused: NOT_PRODUCTION_ROOT" in capsys.readouterr().err
