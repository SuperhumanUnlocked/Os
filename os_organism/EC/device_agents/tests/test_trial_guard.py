"""Offline D10 tests. Futures model clients that can complete after caller loss."""

from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from os_organism.EC.device_agents.app.core import profile_inventory as inventory
from os_organism.EC.device_agents.app.core import resolver
from os_organism.EC.device_agents.app.platform.linux import _trial_guard as guard
from os_organism.EC.device_agents.app.platform.linux import _trial_runner as runner

CID = "a" * 64
TRIAL = ("b" * 64, "c" * 64)
OWNER = dict(name="vllm_one", profile="one", trial=TRIAL, launched=("sha256:" + "d"*64, "e"*64))
SAFE = (12 << 20, 4 << 20)
LOW = (5 << 20, 3 << 20)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    root = tmp_path / "config" / "heavy"
    root.mkdir(parents=True)
    (tmp_path / ".deploy.lock").touch()
    (root / ".guard").touch()
    monkeypatch.setattr(inventory, "_AGENT", tmp_path)
    clock = MagicMock(return_value=1000)
    monkeypatch.setattr(guard, "now", clock)
    monkeypatch.setattr(guard, "memory", MagicMock(return_value=SAFE))
    alive = MagicMock(return_value=True)
    real_alive = guard._alive
    monkeypatch.setattr(guard, "_alive", alive)
    monkeypatch.setattr(runner, "socket", MagicMock())
    pipe = MagicMock()
    monkeypatch.setattr(runner, "os", pipe)
    monkeypatch.setattr(runner.docker, "_local", MagicMock(side_effect=AssertionError("unexpected Docker")))
    policy = dict(poll_seconds=1, grace_seconds=0, consecutive_samples=2, available_floor_gib=6,
                  free_floor_gib=2, free_available_ceiling_gib=10)
    limits = dict(memory_bytes=123, memory_swap_bytes=123, watchdog=policy)
    watch = runner._Watch(limits, OWNER, "f"*32, 121000)
    pool = MagicMock()
    pool.submit.side_effect = lambda *_: Future()

    def step(ms=1000):
        clock.return_value += ms
        return watch.advance(pool)

    return SimpleNamespace(watch=watch, step=step, clock=clock, pipe=pipe, alive=alive,
                           real_alive=real_alive, pool=pool, policy=policy, root=root, limits=limits)


@pytest.mark.parametrize("failure", ["reading", "grace", "record", "pressure", "disk"])
def test_no_dispatch_before_arming(rig, monkeypatch, failure):
    if failure == "reading":
        guard.memory.side_effect = OSError
    elif failure == "disk":
        monkeypatch.setattr(runner.cache, "admit", MagicMock(side_effect=runner.cache.Refused))
    elif failure == "grace":
        rig.policy["grace_seconds"] = 1
    elif failure == "record":
        monkeypatch.setattr(guard, "save", MagicMock(side_effect=OSError))
    else:
        rig.policy["consecutive_samples"] = 1
        guard.memory.return_value = LOW
    with pytest.raises(ValueError):
        rig.watch.arm(rig.pool, ["docker"], [7, 8])
    rig.pool.submit.assert_not_called()
    if failure == "disk":
        assert guard.read().phase == "aborted"


def test_pending_pressure_late_receipt_and_blocked_stop(rig):
    watch = rig.watch
    guard.memory.return_value = LOW
    watch.arm(rig.pool, ["docker"], [7, 8])
    assert guard.read().samples == 1
    rig.step()
    assert guard.read().trigger == "pressure" and watch.stop is None
    guard.memory.return_value = SAFE
    rig.step()
    watch.launch.set_result(CID)
    rig.step()
    assert rig.pool.submit.call_args_list[1].args[:3] == (runner._intervene, CID, OWNER)
    watch.attempted.set()
    rig.step()
    rig.step()
    record = guard.read()
    assert record.samples == 6 and record.intervention == "attempted" and record.intervention_ms
    watch.stop.set_exception(TimeoutError())
    rig.step()
    assert guard.read().intervention == "unresolved"
    assert guard.read().phase == "unresolved" and guard.read().trigger == "pressure"
    assert rig.pool.submit.call_count == 3  # no replay of run, inspect or stop
    rig.pipe.write.assert_not_called()
    watch.probe.set_result("exited")
    assert not rig.step()
    assert guard.read().phase == "exited"


def test_supervisor_loop_samples_through_real_worker_stalls(rig, monkeypatch):
    """Advance only the control clock. Unblock each worker from a later sample."""
    from threading import Event

    launch, inspect, stop = Event(), Event(), Event()
    armed = Event()
    live = MagicMock()
    monkeypatch.setattr(runner, "socket", live)
    monkeypatch.setattr(runner, "time", SimpleNamespace(sleep=lambda seconds: tick([])))
    samples = []

    def receipt(command, locks):
        assert samples and guard.read().samples == 1
        armed.set()
        assert launch.wait(5)
        return CID

    def observe(*args):
        assert inspect.wait(5)
        return "exited"

    def intervene(identity, owned, attempted):
        assert identity == CID and owned == OWNER
        attempted.set()
        assert stop.wait(5)

    def sample():
        samples.append(rig.clock())
        return LOW if len(samples) in (3, 4) else SAFE

    def tick(tasks, **kwargs):
        count = len(samples)
        assert count < 12
        if count == 1:
            assert armed.wait(5)
        if count == 2:
            launch.set()
        if count == 6:
            stop.set()
        if count == 7:
            inspect.set()
        if count in (2, 6, 7):
            from concurrent.futures import FIRST_COMPLETED, wait

            done, _ = wait(tasks, timeout=5, return_when=FIRST_COMPLETED)
            assert done
            for future in done:
                future.result()
        rig.clock.return_value += 1000

    monkeypatch.setattr(guard, "memory", sample)
    monkeypatch.setattr(runner, "wait", tick)
    monkeypatch.setattr(runner, "_launch", receipt)
    monkeypatch.setattr(runner, "_observe", observe)
    monkeypatch.setattr(runner, "_intervene", intervene)
    runner._supervise(["docker"], [7, 8], rig.limits, dict(OWNER), 121000)
    assert samples == list(range(1000, 9000, 1000))
    record = guard.read()
    assert record.trigger == "pressure" and record.trigger_available_kib == LOW[0]
    assert record.intervention == "acknowledged" and record.phase == "exited"
    rig.pipe.write.assert_not_called()


def _running(rig):
    rig.watch.arm(rig.pool, ["docker"], [7, 8])
    rig.watch.launch.set_result(CID)
    rig.step(0)
    rig.pipe.write.assert_not_called()
    rig.step()
    rig.watch.probe.set_result("guarded")
    rig.step(0)
    rig.pipe.write.assert_called_once_with(1, (CID + "\n").encode())
    rig.step()


@pytest.mark.parametrize("fault", ["reading", "pressure", "progress"])
def test_independent_sampler_during_blocked_inspection(rig, fault):
    _running(rig)
    assert rig.watch.probe and not rig.watch.probe.done()
    guard.require_progress(CID, TRIAL, rig.policy)
    if fault == "reading":
        guard.memory.side_effect = OSError
        rig.step()
    elif fault == "pressure":
        guard.memory.return_value = LOW
        rig.step()
        rig.step()
    else:
        rig.step(2000)
    assert guard.read().trigger == fault
    assert rig.watch.stop and not rig.watch.stop.done()
    with pytest.raises(ValueError):
        guard.require_progress(CID, TRIAL, rig.policy)


def test_guard_evidence_and_restart_admission(rig):
    from fastapi.testclient import TestClient

    from os_organism.EC.device_agents.app.main import app

    client = TestClient(app)
    path = "/runtime/v2/trial/guard"
    assert client.get(path).status_code == 424
    _running(rig)
    data = client.get(path)
    assert data.headers["cache-control"] == "no-store"
    assert data.json()["fresh"] and data.json()["guard"]["instance_id"] == CID
    for identity, trial in [("0"*64, TRIAL), (CID, TRIAL[::-1])]:
        with pytest.raises(ValueError):
            guard.require_progress(identity, trial, rig.policy)
    rig.clock.return_value += 2000
    assert not client.get(path).json()["fresh"]
    with pytest.raises(ValueError):
        guard.require_progress(CID, TRIAL, rig.policy)
    slot = SimpleNamespace(root=rig.root, _require_free=MagicMock())

    def admit():
        resolver._admit(slot, MagicMock(), MagicMock())

    with pytest.raises(PermissionError):
        admit()  # stale but live operation
    rig.alive.return_value = False
    rig.clock.return_value -= 1000
    with pytest.raises(ValueError):
        guard.require_progress(CID, TRIAL, rig.policy)
    guard.memory.return_value = LOW
    with pytest.raises(PermissionError):
        admit()
    guard.memory.return_value = SAFE
    slot._require_free.side_effect = inventory.OccupancyUnresolved
    with pytest.raises(inventory.OccupancyUnresolved):
        admit()
    assert guard.read().phase != "recovered"
    slot._require_free.side_effect = None
    admit()
    assert guard.read().phase == "recovered"


@pytest.mark.parametrize("fault", ["parent", "dispatch", "progress", "ownership", "caps"])
def test_fault_before_started(rig, fault):
    watch = rig.watch
    watch.arm(rig.pool, ["docker"], [7, 8])
    if fault == "dispatch":
        for _ in range(120):
            rig.step()
        assert guard.read().trigger == "dispatch" and watch.stop is None
    watch.launch.set_result(CID)
    rig.step()
    if fault == "parent":
        rig.pipe.write.side_effect = BrokenPipeError()
    watch.probe.set_result(fault if fault in ("ownership", "caps") else "guarded")
    rig.step(2000 if fault == "progress" else 1000)
    rig.step()
    assert guard.read().trigger == fault and watch.stop
    assert not guard.evidence().fresh


@pytest.mark.parametrize("fault", ["reused", "alias", "foreign", "none"])
def test_stop_requires_fresh_full_ownership(rig, monkeypatch, fault):
    names = {CID: OWNER["name"]}
    latest = {"0"*64: OWNER["name"]} if fault == "reused" else dict(names)
    if fault == "alias":
        latest["0"*64] = CID
    monkeypatch.setattr(runner.docker, "_container_names", MagicMock(side_effect=[names, latest]))
    verify = MagicMock(side_effect=runner.docker.OwnershipConflict if fault == "foreign" else None)
    monkeypatch.setattr(runner.docker, "verify_owned", verify)
    local = runner.docker._local
    if fault == "none":
        local.side_effect = None
        local.return_value = CID + "\n"
        runner._intervene(CID, OWNER, rig.watch.attempted)
        assert local.call_args.args == ("stop", CID)
        assert local.call_args.kwargs["timeout"] == 120 and len(set(local.call_args.kwargs["pass_fds"])) == 2
    else:
        with pytest.raises(runner.docker.OwnershipConflict):
            runner._intervene(CID, OWNER, rig.watch.attempted)
        local.assert_not_called()
    verify.assert_called_once_with(CID, **OWNER)


def test_caller_timeout_does_not_cancel_late_client(rig, monkeypatch):
    import select

    process = MagicMock()
    monkeypatch.setattr(runner, "subprocess", process)
    monkeypatch.setattr(select, "select", MagicMock(return_value=([], [], [])))
    monkeypatch.setattr(runner.docker, "_image_config", lambda _: {})
    with pytest.raises(TimeoutError):
        runner._guarded(["docker", OWNER["launched"][0]], (7, 8), rig.limits, OWNER, expected=(None, None))
    assert select.select.call_args.args[-1] == 120
    assert process.Popen.call_args.kwargs["pass_fds"] == (7, 8)
    assert process.Popen.call_args.kwargs["start_new_session"]
    process.Popen.return_value.kill.assert_not_called()
    process.Popen.return_value.terminate.assert_not_called()
    rig.pipe.close.assert_not_called()

    def late(cmd, **kwargs):
        assert kwargs["pass_fds"] == (7, 8)
        rig.pipe.close.assert_not_called()
        return SimpleNamespace(stdout=(CID + "\n").encode())

    process.run.side_effect = late
    assert runner._launch(["docker"], (7, 8)) == CID
    assert [call.args[0] for call in rig.pipe.close.call_args_list] == [7, 8]
    for raw in (b"", CID.encode(), (CID + "\nextra").encode()):
        with pytest.raises(ValueError):
            runner._receipt(raw)


@pytest.mark.parametrize("failure", [ValueError("missing detached Docker receipt"), OSError("client lost")])
def test_unknown_launch_keeps_sampling_without_identity(rig, failure):
    watch = rig.watch
    watch.arm(rig.pool, ["docker"], [7, 8])
    watch.launch.set_exception(failure)
    assert rig.step()
    guard.memory.return_value = LOW
    assert rig.step() and rig.step()
    record = guard.read()
    assert record.phase == "unresolved" and record.trigger == "dispatch"
    assert record.samples == 4 and record.available_kib == LOW[0]
    assert record.instance_id is None and watch.counts[0] == 2
    rig.pool.submit.assert_called_once()
    rig.pipe.write.assert_not_called()
    rig.alive.return_value = False
    with pytest.raises(PermissionError):
        guard.require_recovery()


def test_publication_loss_revokes_freshness_without_releasing_operation(rig, monkeypatch):
    bound = {guard.address(rig.watch.record.operation)}

    def endpoint(*args):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.bind.side_effect = bound.add
        sock.close.side_effect = lambda: bound.discard(sock.bind.call_args.args[0])

        def connect(address):
            if address not in bound:
                raise ConnectionRefusedError

        sock.connect.side_effect = connect
        return sock

    monkeypatch.setattr(guard, "socket", runner.socket)
    runner.socket.socket.side_effect = endpoint
    monkeypatch.setattr(guard, "_alive", rig.real_alive)
    _running(rig)
    guard.require_progress(CID, TRIAL, rig.policy)
    monkeypatch.setattr(guard, "save", MagicMock(side_effect=OSError))
    rig.step()
    assert rig.watch.record.trigger == "record"
    assert guard.read().phase == "guarded" and guard._alive(guard.read())
    assert not guard.evidence().fresh
    with pytest.raises(ValueError):
        guard.require_progress(CID, TRIAL, rig.policy)
    with pytest.raises(PermissionError):
        guard.require_recovery()


@pytest.mark.parametrize("fault", ["timeout", "contention", "reused", "issued"])
def test_first_stop_after_transient_ownership_failure(rig, monkeypatch, fault):
    _running(rig)
    watch = rig.watch
    names = {CID: OWNER["name"]}
    listing = MagicMock(return_value=names)
    monkeypatch.setattr(runner.docker, "_container_names", listing)
    verify = MagicMock(side_effect=None if fault == "issued" else TimeoutError)
    monkeypatch.setattr(runner.docker, "verify_owned", verify)
    local = runner.docker._local
    local.side_effect = TimeoutError if fault == "issued" else None
    local.return_value = CID + "\n"

    def complete():
        future = watch.stop
        try:
            runner._intervene(CID, OWNER, watch.attempted)
        except Exception as exc:
            future.set_exception(exc)
        else:
            future.set_result(None)
        rig.step(0)

    watch.trip("pressure")
    rig.step(0)
    if fault == "contention":
        watch.stop.set_exception(FileExistsError())
        rig.step(0)
        verify.side_effect = None
    else:
        complete()
    assert watch.stop is None
    watch.probe.set_result("guarded")
    rig.step(999)
    assert watch.stop is None
    rig.step(1)
    if fault != "issued":
        local.assert_not_called()
        assert watch.stop is not None
        verify.side_effect = None
        if fault == "reused":
            listing.return_value = {"0"*64: OWNER["name"]}
        complete()
    rig.step(1000)
    assert watch.stop is None
    if fault == "reused":
        local.assert_not_called()
    else:
        assert local.call_count == 1 and local.call_args.args == ("stop", CID)
        assert len(set(local.call_args.kwargs["pass_fds"])) == 2
    assert guard.read().intervention == ("unresolved" if fault in ("issued", "reused") else "acknowledged")


@pytest.mark.parametrize("refused", [False, True])
def test_trial_estimate_never_consumes_recovery(rig, monkeypatch, refused):
    from contextlib import nullcontext

    _running(rig)
    rig.alive.return_value = False
    original = guard._path().read_bytes()
    slot = SimpleNamespace(root=rig.root, _require_free=MagicMock())
    check = MagicMock(agent_manifest='{"agent_payload_id":"release"}')
    deployment = slot, [None]*3 + ['{"client_id":"client"}'], check
    monkeypatch.setattr(inventory, "_deployment", lambda: nullcontext(deployment))
    spec = {"metadata": {"composition": {}}, "qualified": {"container_name": OWNER["name"]}}
    material = ([None]*6 + [spec], ["0.7"], {})
    monkeypatch.setattr(resolver, "_trial_material", lambda *_: material)
    monkeypatch.setattr(resolver.linux, "_trial_memory_facts", lambda: {})
    plan = MagicMock(return_value={"explicit_reserve_warning": False}, side_effect=ValueError if refused else None)
    monkeypatch.setattr(resolver, "_plan", plan)
    with pytest.raises(ValueError) if refused else nullcontext():
        resolver._precheck_trial(profile="one", revision="rev", session=TRIAL[0], bundle=TRIAL[1])
    plan.assert_called_once()
    assert guard._path().read_bytes() == original
    guard.memory.return_value = LOW
    monkeypatch.setattr(resolver, "_state", lambda _: {})
    monkeypatch.setattr(resolver, "_PROCESS", MagicMock())
    monkeypatch.setattr(resolver, "_trial_description", lambda *_: {"start": {}})
    request = MagicMock()
    request.model_dump.return_value = {}
    with pytest.raises(PermissionError, match="pressure"):
        resolver._admit_trial(("one", "rev", *TRIAL), request)
    with pytest.raises(PermissionError, match="pressure"):
        resolver.start_ollama()
    resolver._PROCESS.assert_not_called()

    request.profile_bundle_id = "bundle"
    request.profile_revision = "rev"
    request.effective = {}
    spec = dict(profile={"image": "image"}, metadata={"profile_revision": "rev"})
    resolved = MagicMock()
    resolved.effective_launch.exec.script_name = "script"
    resolved.effective_launch.preview.effective = {}
    monkeypatch.setattr(resolver, "ResolveRequest", MagicMock())
    monkeypatch.setattr(resolver, "_resolve_spec", MagicMock(return_value=resolved))
    monkeypatch.setattr(resolver, "_check_capabilities", MagicMock())
    monkeypatch.setattr(resolver.linux, "local_image", lambda _: ("image", []))
    monkeypatch.setattr(resolver.linux, "named_container", lambda _: None)
    dispatch = MagicMock()
    with pytest.raises(PermissionError, match="pressure"):
        resolver._start(request, rig.root / "bundle", "script", spec, OWNER["name"], slot, check, dispatch)
    dispatch.assert_not_called()
    assert guard._path().read_bytes() == original

    # Even a real start can lose headroom between its survey and dispatch.
    guard.memory.side_effect = [SAFE, LOW]
    monkeypatch.setattr(resolver.linux, "inactive_trial", lambda *_: None)
    monkeypatch.setattr(runner, "dispatch", dispatch)
    plan.side_effect = None
    with pytest.raises(PermissionError, match="pressure"):
        resolver._admit_trial(("one", "rev", *TRIAL), request)
    dispatch.assert_not_called()
    assert guard._path().read_bytes() == original


def test_cancelled_before_worker_entry_proves_non_dispatch(rig):
    rig.watch.arm(rig.pool, ["docker"], [7, 8])
    assert rig.watch.launch.cancel()
    assert not rig.step()
    assert guard.read().phase == "aborted"
    rig.alive.return_value = False
    guard.require_recovery()
    assert guard.read().phase == "recovered"


def test_repeated_inspect_timeouts_are_bounded(rig):
    _running(rig)
    rig.watch.trip("pressure")
    rig.step(0)
    for _ in range(3):
        rig.watch.stop.set_exception(runner.subprocess.TimeoutExpired("inspect", 5))
        rig.step(0)
        assert rig.watch.stop is None
        rig.step()
    assert rig.watch.stop is None and guard.read().intervention == "unresolved"
    assert not rig.watch.attempted.is_set()
    assert rig.step()
