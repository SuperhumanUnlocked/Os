"""Offline D14 proof, using the installed Agent and synthetic storage only."""

import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from os_organism.EC.device_agents.app import cache as cli
from os_organism.EC.device_agents.app.core import _runtime_cache as cache
from os_organism.EC.device_agents.app.core import profile_inventory as inv
from os_organism.EC.device_agents.app.platform.linux import _startup
from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner

from .test_build import productive_install  # noqa: F401


@pytest.fixture
def launch(tmp_path, monkeypatch):
    agent = tmp_path / "agent"
    (agent / "config").mkdir(parents=True)
    monkeypatch.setattr(inv, "_AGENT", agent)
    source = tmp_path / "weights"
    source.mkdir()

    def make(*, device="one", namespace="trial", image="a", model="first", overlay=None,
             dest="/model", extra=(), env=None, directory=False):
        spec = dict(profile=dict(image="repo@sha256:" + image*64, model=model))
        bindings = [["data", "model_view", "a"*64, str(source), True, [str(source)], 1]]
        mounts = {"data": f"/weights:{dest}:ro"}
        if overlay:
            bindings.append(["code", "overlay", overlay*64, str(source), directory, [str(source)], 1])
            mounts["code"] = "/patch:/worker.py:ro"
        proof = dict(container=dict(mounts=mounts), bindings=bindings)
        variables = {} if env is None else env
        frame = cache.frame(device, namespace, spec, proof, variables, [model, *extra])
        assert variables["VLLM_CACHE_ROOT"].startswith(cache.TARGET)
        assert len(set(variables.values())) == len(variables)
        return frame
    return make


def test_cache_writer_boundary(launch, tmp_path, monkeypatch):
    first = launch()
    assert first[0] == "--mount"
    assert launch(env={"VLLM_GDN_DECODE_KERNEL": "triton"},
                  extra=["--compilation-config", '{"level":3}', "--distributed-executor-backend", "mp"]) == first
    assert launch(model="second", extra=["--max-model-len", "2048", "--gpu-memory-utilization", "0.75",
                                         "--speculative-config", '{"method":"mtp"}']) == first
    assert len({tuple(frame) for frame in (first, launch(namespace="productive"), launch(device="two"),
                                            launch(image="b"), launch(overlay="c"), launch(overlay="d"))}) == 6
    for kwargs in (dict(extra=["--trust-remote-code"]), dict(overlay="c", directory=True),
                   dict(extra=["--worker-cls", "foreign"]), dict(env={"VLLM_PLUGINS": "foreign"})):
        assert launch(**kwargs)[0] == "--tmpfs"
    dev = tmp_path / "development"
    (dev / "config").mkdir(parents=True)
    monkeypatch.setattr(inv, "_AGENT", dev)
    assert launch() != first and str(dev) in launch()[1]


@pytest.mark.parametrize("kwargs", [
    dict(env={"VLLM_CACHE_ROOT": "/other"}), dict(env={"triton_cache_dir": "/other"}),
    dict(env={"HF_HOME": "/other"}), dict(env={"TORCH_HOME": "/other"}),
    dict(env={"FLASHINFER_WORKSPACE_BASE": "/other"}), dict(dest=cache.TARGET + "/overlap"),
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


def test_disk_at_dispatch(launch, monkeypatch, caplog):
    cmd = launch()
    process = MagicMock()
    process.run.return_value.stdout = b"a"*64 + b"\n"
    monkeypatch.setattr(runner, "subprocess", process)
    usage = MagicMock()
    monkeypatch.setattr(cache.shutil, "disk_usage", usage)
    for free, warning in [((100 << 30)+1, False), (100 << 30, True), (50 << 30, True)]:
        caplog.clear()
        usage.return_value = SimpleNamespace(free=free)
        with caplog.at_level(logging.WARNING):
            cache.admit(cmd)
        assert ("low runtime cache space" in caplog.text) == warning
        assert str(usage.call_args.args[0]) in cmd[1]
    usage.side_effect = [SimpleNamespace(free=(50 << 30)-1), OSError(), SimpleNamespace(free=None)]
    for _ in range(3):
        with pytest.raises(cache.Refused):
            cache.admit(cmd)
    process.run.side_effect = OSError()
    usage.side_effect = None
    with pytest.raises(OSError):
        runner._launch(cmd, ())
    assert process.run.call_count == 1
    journal = _startup.Journal()
    journal.feed(b"corrupt triton cache discarded\n")
    assert journal.warning and not journal.fatal and process.run.call_count == 1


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
