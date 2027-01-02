"""Offline D14 proof, using the installed Agent and synthetic storage only."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from os_organism.EC.device_agents.app import cache as cli
from os_organism.EC.device_agents.app.core import _runtime_cache as cache
from os_organism.EC.device_agents.app.core import profile_inventory as inv
from os_organism.EC.device_agents.app.platform.linux import _startup
from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner
from os_organism.EC.device_agents.deploy._window_trial import Window

from .test_build import productive_install  # noqa: F401


@pytest.fixture
def launch(tmp_path, monkeypatch):
    agent = tmp_path / "agent"
    (agent / "config").mkdir(parents=True)
    monkeypatch.setattr(inv, "_AGENT", agent)
    source = tmp_path / "weights"
    source.mkdir()

    def make(*, device="one", namespace="trial", image="a", model="first", overlay=None,
             dest="/model", extra=(), env=None, directory=False, scratch_bytes=1 << 30):
        spec = dict(profile=dict(image="repo@sha256:" + image*64, model=model))
        bindings = [["data", "model_view", "a"*64, str(source), True, [str(source)], 1]]
        mounts = {"data": f"/weights:{dest}:ro"}
        if overlay:
            bindings.append(["code", "overlay", overlay*64, str(source), directory, [str(source)], 1])
            mounts["code"] = "/patch:/worker.py:ro"
        proof = dict(container=dict(mounts=mounts), bindings=bindings)
        variables = {} if env is None else env
        frame = cache.frame(device, namespace, spec, proof, variables, [model, *extra], scratch_bytes)
        assert variables["VLLM_CACHE_ROOT"].startswith(cache.TARGET)
        assert len(set(variables.values())) == len(variables)
        return frame
    return make


def test_cache_writer_boundary(launch, tmp_path, monkeypatch):
    first = launch()
    assert first[0] == "--mount"
    assert launch(env={"VLLM_GDN_DECODE_KERNEL": "triton"},
                  extra=["--compilation-config", '{"level":3}', "--distributed-executor-backend", "mp"]) == first
    assert launch(extra=['--compilation_config={"backend":"example.CustomBackend"}'])[0] == "--tmpfs"
    assert launch(model="second", extra=["--max-model-len", "2048", "--gpu-memory-utilization", "0.75",
                                         "--speculative-config", '{"method":"mtp"}']) == first
    assert len({tuple(frame) for frame in (first, launch(namespace="productive"), launch(device="two"),
                                            launch(image="b"), launch(overlay="c"), launch(overlay="d"))}) == 6
    for kwargs in (dict(extra=["--trust-remote-code"]), dict(overlay="c", directory=True),
                   dict(extra=["--worker-cls", "foreign"]), dict(env={"VLLM_PLUGINS": "foreign"})):
        assert launch(**kwargs)[0] == "--tmpfs"
    for invalid in (None, False, True, 0, -1, 1.5):
        with pytest.raises(ValueError, match="private cache allowance"):
            launch(env={"HF_HUB_OFFLINE": "true"}, scratch_bytes=invalid)
    dev = tmp_path / "development"
    (dev / "config").mkdir(parents=True)
    monkeypatch.setattr(inv, "_AGENT", dev)
    assert launch() != first and str(dev) in launch()[1]


@pytest.mark.parametrize("kwargs", [
    dict(env={"VLLM_CACHE_ROOT": "/other"}), dict(env={"triton_cache_dir": "/other"}),
    dict(env={"HF_HOME": "/other"}), dict(env={"TORCH_HOME": "/other"}),
    dict(env={"FLASHINFER_WORKSPACE_BASE": "/other"}), dict(dest=cache.TARGET + "/overlap"),
    dict(extra=["--speculative-config", '{"method":"mtp","draft":{"cache.path":"/other"}}']),
    dict(dest="/a/../os-runtime-cache"), dict(extra=["--compilation-config", '{"cache_dir":"/other"}']),
])
def test_cache_collision(launch, kwargs):
    with pytest.raises(ValueError):
        launch(**kwargs)
    assert not cache.root().exists()


def test_image_redirects():
    for env, volumes in [(["TORCH_HOME=/else"], None), ([], {cache.TARGET + "/vllm": {}})]:
        with pytest.raises(ValueError):
            cache.image_paths(env, volumes)


def test_native_tokenizer_defaults(launch):
    first, rs = "TIKTOKEN_CACHE_DIR", "TIKTOKEN_RS_CACHE_DIR"
    defaults = [first + "=/native/one", rs + "=/native/two"]
    mounts = ["/input/model", "/opt/nvidia"]
    for env in (defaults[:1], defaults[1:], defaults, [first + "=/same", rs + "=/same"]):
        assert cache.image_paths(env, None, mounts) == sorted(pair.split("=")[0] for pair in env)
    assert cache.image_paths(["PATH=/usr/bin", "LANG=C"], None) == []
    assert launch(env={rs: "/approved"}) == launch()
    for key in (first, rs.lower()):
        with pytest.raises(ValueError):
            launch(env={key: "/unapproved"})
    for key in (first, rs):
        for value in ("", "/", "relative", "/a/../b", "/a/.", "/a/", "//a", "/a//b", "/a:b",
                      "/a\\b", "/a\n", "/proc/self/root/a", "/dev/fd/1", "/sys/kernel", cache.TARGET,
                      cache.TARGET + "/sub", "/input", "/input/model", "/input/model/sub", "/opt/nvidia/hooks",
                      "/declared", "/declared/volume/child"):
            with pytest.raises(ValueError):
                cache.image_paths([key + "=" + value], {"/declared/volume": {}}, mounts)
        for env in ([key.lower() + "=/safe"], defaults + [key + "=/safe"], [key + "_OTHER_CACHE_DIR=/safe"]):
            with pytest.raises(ValueError):
                cache.image_paths(env, None)
    assert cache.image_paths([rs + "=/input/model"], None, mounts, overrides=[rs + "=/safe"]) == [rs]
    for args in ([rs + "=/input"], [rs], [rs + "=/a", rs + "=/b"], [first + "=/safe"], [rs.lower() + "=/a"]):
        with pytest.raises(ValueError):
            cache.image_paths(defaults, None, mounts, overrides=args)


def test_disk_at_dispatch(launch, monkeypatch):
    cmd = launch()
    process = MagicMock()
    monkeypatch.setattr(runner, "subprocess", process)
    process.run.side_effect = OSError()
    with pytest.raises(OSError):
        runner._launch(cmd, ())
    assert process.run.call_count == 1
    journal = _startup.Journal()
    journal.feed(b"corrupt triton cache discarded\n")
    assert journal.warning and not journal.fatal and process.run.call_count == 1


def test_disk_destination_through_launch_transport(launch, tmp_path, monkeypatch):
    import select

    from .test_trial_guard import OWNER

    machine = SimpleNamespace(ssh_user="fixture", host="fixture.invalid")
    window = SimpleNamespace(machine=machine, port=8199, proof={}, trust="test", check=lambda: None)
    remote = MagicMock(returncode=0)
    remote.stdin.drain = AsyncMock()
    remote.wait = AsyncMock(return_value=0)
    ssh = AsyncMock(return_value=remote)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", ssh)
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(runner.docker, "_local", lambda *args: json.dumps(OWNER["launched"][0]) + "\n" + json.dumps(
        {"Env": ["TIKTOKEN_CACHE_DIR=/native", "TIKTOKEN_RS_CACHE_DIR=/native"]}) + "\n")
    monkeypatch.setattr(runner.guard, "now", lambda: 1000)
    monkeypatch.setattr(inv, "_DEV_ROOT", tmp_path / "dev")
    (inv._DEV_ROOT / "tmp").mkdir(parents=True)
    usage = MagicMock()
    monkeypatch.setattr(cache.shutil, "disk_usage", usage)
    process = MagicMock()
    monkeypatch.setattr(runner, "subprocess", process)
    pipe = MagicMock()
    pipe.dup.return_value = 11
    pipe.getpid.return_value = pipe.getppid.return_value = 42
    monkeypatch.setattr(runner, "socket", MagicMock())
    monkeypatch.setattr(runner.guard, "memory", lambda: (100 << 20, 30 << 20))
    limits = dict(watchdog=dict(poll_seconds=1, grace_seconds=0, consecutive_samples=2,
                                available_floor_gib=6, free_floor_gib=2, free_available_ceiling_gib=10))
    poll = MagicMock()
    poll.poll.return_value.poll.return_value = []
    monkeypatch.setattr(runner, "os", pipe)
    monkeypatch.setattr(runner, "_http_connected", lambda peer: peer == 31001)

    def authorize():
        return 12, 31001, runner.guard.now() + 5000

    def child(*args, stdin, stderr, pass_fds, **options):
        assert stderr == process.DEVNULL
        assert pass_fds == ((7, 8, 11) if inv.DEVELOPMENT else (7, 8))
        command, locks, policy, owned, deadline, *channel = json.load(stdin)
        assert not any("TIKTOKEN" in arg for arg in command)
        watch = runner._Watch(policy, owned, "f"*32, deadline)
        watch.window = channel[0] if channel else None
        pool = MagicMock()
        try:
            with patch.dict("sys.modules", select=poll):
                watch.arm(pool, command, locks)
        except cache.Refused:
            pool.submit.assert_not_called()
            assert runner.guard.read().phase == "aborted"
            pipe.read.return_value = b""
        else:
            pool.submit.assert_called_once_with(runner._launch, command, locks)
            pipe.read.return_value = b"a"*64 + b"\n"
        return MagicMock()
    process.Popen.side_effect = child

    def observe(agent, dev, minimum, warning):
        monkeypatch.setattr(inv, "_AGENT", agent)
        monkeypatch.setattr(inv, "DEVELOPMENT", dev)
        (agent / "config").mkdir(parents=True, exist_ok=True)
        (agent / "config/agent.env").write_text(f"OS_CACHE_MIN_GIB={minimum}\nOS_CACHE_WARN_GIB={warning}")
        cmd = [*launch(), OWNER["launched"][0], "sensitive-value"]
        path = agent / "cache/last-admission.json"
        for free, status in [((warning << 30)+1, "ok"), (warning << 30, "warning-low-space"),
                             (minimum << 30, "warning-low-space"), ((minimum << 30)-1, "refused-low-space"),
                             (None, "refused-unknown-space")]:
            usage.side_effect = OSError("sensitive-error") if free is None else None
            usage.return_value = SimpleNamespace(free=free)
            with patch.object(select, "select", return_value=([1], [], [])):
                if status.startswith("refused"):
                    with pytest.raises(ValueError, match="receipt"):
                        runner._guarded(cmd, (7, 8), limits, OWNER, expected=(None, None), window=authorize)
                else:
                    assert runner._guarded(cmd, (7, 8), limits, OWNER, expected=(None, None), window=authorize) == "a"*64
            raw = path.read_bytes()
            assert len(raw) <= 512 and b"sensitive" not in raw
            record = json.loads(raw)
            assert record["installation"] == ("development" if dev else "production")
            assert record["status"] == status and record["available_bytes"] == free
            assert record["limits"] == dict(OS_CACHE_MIN_GIB=minimum, OS_CACHE_WARN_GIB=warning)
            assert str(usage.call_args.args[0]) in cmd[1]
        pending = path.with_suffix(".pending")
        pending.write_bytes(b"interrupted")
        usage.side_effect = None
        usage.return_value = SimpleNamespace(free=warning << 30)
        with pytest.raises(cache.Refused, match="diagnostic unavailable"):
            cache.admit(cmd)
        assert path.read_bytes() == raw and pending.read_bytes() == b"interrupted"
        return path

    async def run():
        remote.stdout = asyncio.StreamReader()
        remote.stdout.feed_data((6).to_bytes(4, "big") + b'"test"')
        remote.stdout.feed_eof()
        prod = observe(inv._AGENT, False, 50, 100)
        before = prod.read_bytes()
        async with Window.connection(window, "runtime"):
            assert ssh.call_args.kwargs["stderr"] == asyncio.subprocess.DEVNULL
            observe(inv._DEV_ROOT / "device-agent", True, 10, 25)
        assert prod.read_bytes() == before
        remote.stdin.write.assert_called_once()
        remote.stdin.close.assert_called_once()
        remote.wait.assert_awaited_once()
        assert pipe.close.call_count == 8 and process.Popen.call_count == 10

    asyncio.run(run())


def test_selected_limits_and_interrupted_write(launch, monkeypatch):
    monkeypatch.setenv("OS_CACHE_MIN_GIB", "1")
    assert cache.limits() == dict(OS_CACHE_MIN_GIB=50, OS_CACHE_WARN_GIB=100)
    config = inv._AGENT / "config/agent.env"
    for data in ("OS_CACHE_WARN_GIB=50", "OS_CACHE_MIN_GIB=0", "OS_CACHE_MIN_GIB=bad",
                 "OS_CACHE_MIN_GIB=2\nOS_CACHE_MIN_GIB=2"):
        config.write_text(data)
        with pytest.raises(ValueError):
            launch()
    config.write_text("OS_ORGANISM_LOOP=auto\nOS_CACHE_MIN_GIB=20\nOS_CACHE_WARN_GIB=30")
    assert cache.limits() == dict(OS_CACHE_MIN_GIB=20, OS_CACHE_WARN_GIB=30)
    launch()
    entries = next(cache.root().iterdir()) / "entries"
    (entries / "triton").write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        launch()
    (entries / "triton").unlink()
    marker = entries / ".agent-write"
    marker.write_bytes(b"interrupted")
    with pytest.raises(FileExistsError):
        launch()
    assert marker.read_bytes() == b"interrupted"


@pytest.mark.usefixtures("productive_install")
def test_reset_exclusion_drift_and_retention(monkeypatch):
    path = cache.root() / cache._key("one", "trial", "repo@sha256:" + "a"*64, [])
    cache._prepare(path)
    member = path / "entries/compiled"
    member.write_bytes(b"code")
    monkeypatch.setattr(cli.container_inspector, "_container_names", lambda: {})
    busy = False
    monkeypatch.setattr(inv, "_observe_device", lambda q: inv._Occupancy(q, True, busy, False, False))
    key = path.name
    preview = cli.maintain(key)
    assert preview["caches"][key]["bytes"] == 4
    assert cli.maintain()["candidates"] == [key]
    with inv._deployment(), pytest.raises(FileExistsError):
        cli.maintain(key, preview["token"])
    busy = True
    assert cli.maintain()["candidates"] == []
    with pytest.raises(PermissionError):
        cli.maintain(key, preview["token"])
    busy = False
    pending = inv._AGENT / "config/heavy/.writer"
    pending.mkdir()
    with pytest.raises(ValueError):
        cli.maintain(key, preview["token"])
    pending.rmdir()
    member.write_bytes(b"changed")
    with pytest.raises(PermissionError):
        cli.maintain(key, preview["token"])
    alias = member.parent / "alias"
    alias.hardlink_to(member)
    with pytest.raises(ValueError):
        cli.maintain(key)
    alias.unlink()
    token = cli.maintain(key)["token"]
    with monkeypatch.context() as patch:
        observe = inv._observe_device
        def race(q):
            member.write_bytes(b"changed during survey")
            return observe(q)
        patch.setattr(inv, "_observe_device", race)
        with pytest.raises(PermissionError):
            cli.maintain(key, token)
    member.write_bytes(b"changed")
    token = cli.maintain(key)["token"]
    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", MagicMock(side_effect=OSError()))
        with pytest.raises(OSError):
            cli.maintain(key, token)
    assert member.read_bytes() == b"changed"
    result = cli.maintain(key, token)
    assert (Path(result["retained"]) / "entries" / member.name).read_bytes() == b"changed"
    assert not path.exists() and not cli.maintain()["candidates"]


def test_retained_and_assigned_references(monkeypatch, tmp_path):
    import json
    import os

    base = tmp_path / "profiles"
    releases = base / "releases"
    releases.mkdir(parents=True)
    monkeypatch.setattr(inv, "_PROFILES", base)
    for name in ("current", "previous", "older"):
        path = releases / name
        path.mkdir()
        if name != "older":
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(str(path), str(base / name))
            else:
                (base / name).symlink_to(path, target_is_directory=True)
    image = "repo@sha256:" + "a"*64
    spec = json.dumps(dict(profile=dict(image=image), metadata=dict(composition={})))
    monkeypatch.setattr(inv, "_profile_bundle", lambda path: (
        path, [dict(spec="spec", profile_id=path.name)], {"spec": spec}, b"manifest"))
    monkeypatch.setattr(inv, "_read_trial", lambda *_: ((), SimpleNamespace(state="ASSIGNED")))
    summary = SimpleNamespace(image=image, bundle="bundle", display_name="candidate")
    slot = SimpleNamespace(root=tmp_path, _snapshot=lambda: (summary, dict(asset_counts={})))
    refs, _ = cli._references(slot)
    assert sorted((role, name) for roles, _, name in refs["productive", "a"*64] for role in roles) == [
        ("current", "current"), ("previous", "previous"), ("retained", "older")]
    assert refs["trial", "a"*64][0][-1] == "candidate"
    (base / "previous").rename(tmp_path / "old-link")
    (base / "previous").mkdir()
    with pytest.raises(ValueError):
        cli._references(slot)


def test_ownership_and_mount_aliases(launch, monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "_mounts", lambda: [(cache.root(), tmp_path / "alias")])
    with pytest.raises(ValueError, match="aliased"):
        launch()
    with monkeypatch.context() as patch:
        patch.setattr(cache, "os", SimpleNamespace(name="posix", geteuid=lambda: 77))
        for uid, mode in [(91, 0o700), (77, 0o777)]:
            with pytest.raises(PermissionError):
                cache._owned(SimpleNamespace(st_uid=uid, st_mode=mode))
