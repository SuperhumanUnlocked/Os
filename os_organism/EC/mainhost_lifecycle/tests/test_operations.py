from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from os_organism.EC.bootstrap.capture import TransitionRecord
from os_organism.EC.bootstrap.facts import SERVICE_FACTS, fact_for, managed_identities
from os_organism.EC.bootstrap.observations import CampaignObservations
from os_organism.EC.bootstrap.planning import CampaignCause, CampaignVerdict
from os_organism.EC.bootstrap.ports import owner_signature
from os_organism.EC.bootstrap.report import CampaignReport
from os_organism.EC.bootstrap.tests.support import (
    ACCESS_PORT,
    CADDY_PORT,
    EPOPTIS_PORT,
    EPOPTIS_RECEIPT,
    INSTALLATION,
    M2_PORT,
    ROUTER_PORT,
    WORKERBEE_PORT,
    evidence,
    free,
    listening,
    make_config,
    make_context,
)
from os_organism.EC.mainhost_lifecycle.guard import LOCK_FILENAME, LifecycleGuard
from os_organism.EC.mainhost_lifecycle.models import LifecycleState, LifecycleVerb
from os_organism.EC.mainhost_lifecycle import operations as operations_mod
from os_organism.EC.mainhost_lifecycle.operations import (
    HEAVY_UNCHANGED,
    ExitClass,
    MainHostOperations,
    _default_start_campaign,
)
from os_organism.EC.mainhost_lifecycle.win_process import (
    ResourceProof,
    StopHooks,
    StopKind,
    StopResult,
)

pytestmark = pytest.mark.os_organism_proof("ec_bootstrap.start_decision_core.wiring")

MANAGED = managed_identities()
PORTS = {
    "access": ACCESS_PORT,
    "router": ROUTER_PORT,
    "workerbee": WORKERBEE_PORT,
    "m2": M2_PORT,
    "caddy": CADDY_PORT,
    "epoptis": EPOPTIS_PORT,
}


def _sig(identity: str) -> str:
    return owner_signature(fact_for(identity), make_context())


def _owned_command(signature: str) -> str:
    """A command line of the synthetic lane `D:\\repo` carrying ``signature``
    (BL-205 E-18: owned images resolve inside the installation)."""
    if signature.startswith("-m "):
        return rf'"D:\repo\.venv\Scripts\python.exe" {signature}'
    if signature == "caddy.exe":  # E-21: its known tree place
        return r'"D:\repo\os_organism\EC\caddy\runtime\caddy.exe" run'
    return rf'"D:\repo\bin\{signature}" run'  # the Observer: owned by receipt


def observations(*, present=(), foreign=(), missing_evidence=()):
    present = set(present)
    foreign = set(foreign)
    missing_evidence = set(missing_evidence)
    ports = {}
    ev = {}
    for identity, port in PORTS.items():
        if identity in foreign:
            ports[port] = listening(port, r"C:\other\not-us.exe", pid=9)
        elif identity in present:
            ports[port] = listening(
                port,
                _owned_command(_sig(identity)),
                pid=1000 + port,
                receipt=EPOPTIS_RECEIPT if identity == "epoptis" else None,
            )
            if identity not in missing_evidence:
                ev[identity] = evidence(identity, True)
        else:
            ports[port] = free(port)
    return CampaignObservations(ports=ports, evidence=ev)


def all_free():
    return observations()


def ready_report(scope, *, verdict=CampaignVerdict.READY, cause=CampaignCause.NONE, detail="started"):
    outcome = "READY" if verdict is not CampaignVerdict.FAILED else "STARTUP_FAILURE"
    if cause is CampaignCause.CONFLICT:
        outcome = "CONFLICT"
    return CampaignReport(
        verdict=verdict,
        cause=cause,
        detail=detail,
        transitions=tuple(
            TransitionRecord(
                identity=identity,
                display_name=identity,
                outcome=outcome,
                detail=detail,
                cause="" if verdict is CampaignVerdict.READY else outcome,
            )
            for identity in scope
        ),
    )


class RecordingStart:
    def __init__(self, report=None):
        self.calls: list[dict] = []
        self.report = report

    def __call__(self, progress=None, *, facts=None, lock=None):
        ids = tuple(item.identity for item in facts or ())
        self.calls.append(
            {
                "facts": ids,
                "lock_held": lock is not None and lock.held is not None,
                "lock": lock,
            }
        )
        if self.report is not None:
            return self.report
        return ready_report(ids or MANAGED)


class RecordingStop:
    def __init__(self, *, fail_ports=()):
        self.calls: list[tuple[int, str]] = []
        self.fail_ports = set(fail_ports)

    def __call__(self, port, signature, **kwargs):
        self.calls.append((port, signature))
        if port in self.fail_ports:
            return StopResult(ok=False, kind=StopKind.FAILED, reason="stop failed", port=port)
        return StopResult(ok=True, kind=StopKind.GRACEFUL, reason="stopped", port=port)


class RecordingCommandStop:
    """Fake `stop_with_command`: the declared stop command's STOP path."""

    def __init__(self, *, ok=True):
        self.calls: list[tuple[int, str, tuple[str, ...]]] = []
        self.ok = ok

    def __call__(self, port, signature, command, **kwargs):
        self.calls.append((port, signature, tuple(command)))
        if not self.ok:
            return StopResult(
                ok=False,
                kind=StopKind.FAILED,
                reason="stop command exited 5: not ended within 30 s",
                port=port,
                command_exit=5,
            )
        return StopResult(
            ok=True,
            kind=StopKind.ALREADY_ABSENT,
            reason="stop command exited 4",
            port=port,
            command_exit=4,
        )


def engine(
    tmp_path,
    *,
    observe=None,
    start=None,
    stop=None,
    reuse=None,
    config=None,
    guard_factory=None,
    command_stop=None,
):
    return MainHostOperations(
        logs_dir=tmp_path,
        load_config=lambda: (config if config is not None else make_config(), ""),
        observe=observe or (lambda context, facts=None: all_free()),
        start_campaign=start or RecordingStart(),
        stop_leaf=stop or RecordingStop(),
        stop_with_command=command_stop or RecordingCommandStop(),
        prove_reuse=reuse or (lambda port, host="127.0.0.1": ResourceProof(port, True, "ok")),
        guard_factory=guard_factory,
        installation=INSTALLATION,
    )


class TestOneOperationApi:
    def test_run_owns_all_four_verbs(self, tmp_path):
        start = RecordingStart()
        ops = engine(tmp_path, start=start)
        for verb in ("STATUS", "START", "STOP", "RESTART"):
            result = ops.run(verb, ("access",))
            assert result.verb is LifecycleVerb[verb]
            assert result.scope == ("access",)
            assert HEAVY_UNCHANGED in result.warnings

    def test_unknown_verb_is_usage(self, tmp_path):
        result = engine(tmp_path).run("kill")
        assert result.exit_class is ExitClass.USAGE
        assert result.exit_code == 2

    def test_unknown_service_id_fails_closed(self, tmp_path):
        start = RecordingStart()
        stop = RecordingStop()
        result = engine(tmp_path, start=start, stop=stop).run("STOP", ("heavy",))
        assert result.exit_class is ExitClass.USAGE
        assert start.calls == []
        assert stop.calls == []

    @pytest.mark.tier_b
    def test_default_start_seam_is_bootstrap_run_campaign(self):
        assert "run_campaign" in inspect.getsource(_default_start_campaign)


class TestStatusReadonly:
    def test_status_does_not_start_stop_or_acquire(self, tmp_path):
        start = RecordingStart()
        stop = RecordingStop()
        reuse_calls = []

        def prove(port, host="127.0.0.1"):
            reuse_calls.append(port)
            return ResourceProof(port, True, "ok")

        result = engine(tmp_path, start=start, stop=stop, reuse=prove).status()
        assert result.verb is LifecycleVerb.STATUS
        assert result.steps == ("OBSERVE",)
        assert start.calls == []
        assert stop.calls == []
        assert reuse_calls == []
        assert not (tmp_path / LOCK_FILENAME).exists()
        assert all(item.state is LifecycleState.STOPPED for item in result.services)
        assert result.exit_class is ExitClass.SUCCESS

    def test_status_projects_ready_stopped_blocked_conflict_unknown(self, tmp_path):
        # Access missing evidence is BLOCKED; Caddy's own Workbench-root
        # evidence succeeds independently, so Caddy is READY.
        ops = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(
                present=("access", "caddy", "workerbee"),
                foreign=("router",),
                missing_evidence=("access",),
            ),
        )
        result = ops.status()
        by_id = {item.service_id: item.state for item in result.services}
        assert by_id["workerbee"] is LifecycleState.READY
        assert by_id["access"] is LifecycleState.BLOCKED
        assert by_id["caddy"] is LifecycleState.READY
        assert by_id["router"] is LifecycleState.CONFLICT
        assert by_id["m2"] is LifecycleState.STOPPED
        assert result.exit_class is ExitClass.FAILED
        assert all(
            item.state.value in {"READY", "STOPPED", "BLOCKED", "CONFLICT", "UNKNOWN"}
            for item in result.services
        )

    def test_status_blocked_without_conflict_is_degraded(self, tmp_path):
        # Caddy's own root evidence is missing; Access is not in scope.
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(
                present=("caddy",), missing_evidence=("caddy",),
            ),
        ).status(("caddy",))
        assert result.services[0].state is LifecycleState.BLOCKED
        assert result.exit_class is ExitClass.DEGRADED
        assert result.exit_code == 3


class TestStop:
    def test_absent_is_convergent_stopped_without_leaf_stop(self, tmp_path):
        stop = RecordingStop()
        result = engine(tmp_path, stop=stop).stop()
        assert result.ok
        assert result.exit_class is ExitClass.SUCCESS
        assert all(item.state is LifecycleState.STOPPED for item in result.services)
        assert all(item.cause == "ALREADY_ABSENT" for item in result.services)
        assert stop.calls == []

    def test_expected_live_uses_stop_leaf_in_reverse_inventory_order(self, tmp_path):
        stop = RecordingStop()
        command_stop = RecordingCommandStop()
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(present=MANAGED),
            stop=stop,
            command_stop=command_stop,
        ).stop()
        assert result.ok
        # A fact that declares a stop command goes through that path instead.
        generic = [i for i in MANAGED if not fact_for(i).lifecycle.stop_command]
        assert [port for port, _sig in stop.calls] == [PORTS[identity] for identity in reversed(generic)]
        assert [port for port, _sig, _cmd in command_stop.calls] == [EPOPTIS_PORT]
        assert all(item.state is LifecycleState.STOPPED for item in result.services)

    def test_partial_scope_stop_order_is_inventory_reverse(self, tmp_path):
        stop = RecordingStop()
        engine(
            tmp_path,
            observe=lambda context, facts=None: observations(present=("access", "caddy")),
            stop=stop,
        ).stop(("access", "caddy"))
        assert [port for port, _sig in stop.calls] == [CADDY_PORT, ACCESS_PORT]

    def test_foreign_ownership_refuses_and_does_not_stop(self, tmp_path):
        stop = RecordingStop()
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(foreign=("router",)),
            stop=stop,
        ).stop()
        assert not result.ok
        assert stop.calls == []
        assert any(item.state is LifecycleState.CONFLICT for item in result.services)

    def test_unobserved_port_is_unknown_and_refuses(self, tmp_path):
        stop = RecordingStop()
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: CampaignObservations(
                ports={ACCESS_PORT: free(ACCESS_PORT)}
            ),
            stop=stop,
        ).stop()
        assert not result.ok
        assert stop.calls == []
        assert any(item.state is LifecycleState.UNKNOWN for item in result.services)

    def test_malformed_lock_fails_closed(self, tmp_path):
        (tmp_path / LOCK_FILENAME).write_text("{not-json", encoding="utf-8")
        stop = RecordingStop()
        result = engine(tmp_path, stop=stop).stop()
        assert not result.ok
        assert result.cause == "UNKNOWN_LOCK_OWNER"
        assert stop.calls == []

    def test_live_holder_is_busy(self, tmp_path):
        path = tmp_path / LOCK_FILENAME
        holder = LifecycleGuard(
            path,
            pid=111,
            is_live=lambda pid: pid == 111,
            start_marker="1.0",
            read_marker=lambda pid: "1.0",
        )
        assert holder.acquire("other", verb="START").acquired
        stop = RecordingStop()
        result = engine(
            tmp_path,
            stop=stop,
            guard_factory=lambda lock_path: LifecycleGuard(
                lock_path,
                pid=222,
                is_live=lambda pid: pid == 111,
                start_marker="2.0",
                read_marker=lambda pid: "1.0" if pid == 111 else "2.0",
            ),
        ).stop()
        assert result.cause == "BUSY"
        assert stop.calls == []

    def test_reclaimed_lock_reobserves_before_stop(self, tmp_path):
        path = tmp_path / LOCK_FILENAME
        stale = LifecycleGuard(path, pid=9999, is_live=lambda pid: False, start_marker="1.0")
        assert stale.acquire("dead", verb="STOP").acquired
        log = []

        def observe(context, facts=None):
            log.append("OBSERVE")
            return all_free()

        def stop_leaf(port, signature, **kwargs):
            log.append("STOP")
            return StopResult(ok=True, kind=StopKind.GRACEFUL, reason="stopped", port=port)

        result = engine(tmp_path, observe=observe, stop=stop_leaf).stop(("access",))
        assert result.reclaimed
        assert result.ok
        assert log == ["OBSERVE"]

    def test_stop_releases_the_guard(self, tmp_path):
        engine(tmp_path).stop()
        assert not (tmp_path / LOCK_FILENAME).exists()


class TestRestartFences:
    def test_restart_is_stop_then_observe_then_start_under_one_guard(self, tmp_path):
        log = []
        batches = [observations(present=("access",)), all_free()]
        calls = {"n": 0}

        def observe(context, facts=None):
            log.append("OBSERVE")
            batch = batches[min(calls["n"], 1)]
            calls["n"] += 1
            return batch

        def stop_leaf(port, signature, **kwargs):
            log.append("STOP")
            return StopResult(ok=True, kind=StopKind.GRACEFUL, reason="stopped", port=port)

        start = RecordingStart()

        def start_campaign(progress=None, *, facts=None, lock=None):
            log.append("START")
            return start(progress, facts=facts, lock=lock)

        result = engine(
            tmp_path,
            observe=observe,
            stop=stop_leaf,
            start=start_campaign,
        ).restart(("access",))
        assert log == ["OBSERVE", "STOP", "OBSERVE", "START"]
        assert result.steps == ("OBSERVE", "STOP", "OBSERVE", "START")
        assert result.ok
        assert start.calls[0]["lock_held"] is True
        assert start.calls[0]["facts"] == ("access",)

    def test_failed_stop_never_starts(self, tmp_path):
        log = []

        def stop_leaf(port, signature, **kwargs):
            log.append("STOP")
            return StopResult(ok=False, kind=StopKind.FAILED, reason="still alive", port=port)

        def start_campaign(progress=None, *, facts=None, lock=None):
            log.append("START")
            return ready_report(("access",))

        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(present=("access",)),
            stop=stop_leaf,
            start=start_campaign,
        ).restart(("access",))
        assert "START" not in log
        assert result.steps == ("OBSERVE", "STOP")
        assert result.cause == "STOP_FAILED"
        assert result.exit_class is ExitClass.FAILED

    def test_foreign_capture_after_stop_never_starts(self, tmp_path):
        batches = [observations(present=("access",)), observations(foreign=("access",))]
        n = {"i": 0}

        def observe(context, facts=None):
            batch = batches[min(n["i"], 1)]
            n["i"] += 1
            return batch

        start_calls = []

        def start_campaign(progress=None, *, facts=None, lock=None):
            start_calls.append(True)
            return ready_report(("access",))

        result = engine(
            tmp_path,
            observe=observe,
            start=start_campaign,
        ).restart(("access",))
        assert start_calls == []
        assert result.steps == ("OBSERVE", "STOP", "OBSERVE")
        assert result.cause == "CONFLICT"
        assert result.exit_class is ExitClass.FAILED

    def test_unreusable_resource_never_starts(self, tmp_path):
        start_calls = []

        def start_campaign(progress=None, *, facts=None, lock=None):
            start_calls.append(True)
            return ready_report(("access",))

        result = engine(
            tmp_path,
            observe=lambda context, facts=None: all_free(),
            start=start_campaign,
            reuse=lambda port, host="127.0.0.1": ResourceProof(port, False, "TIME_WAIT"),
        ).restart(("access",))
        assert start_calls == []
        assert result.cause == "RESOURCE"
        assert result.steps == ("OBSERVE", "STOP", "OBSERVE")


class TestStartReusesCampaign:
    def test_start_calls_bootstrap_campaign_without_preholding_the_lock(self, tmp_path):
        start = RecordingStart()
        result = engine(tmp_path, start=start).start()
        assert len(start.calls) == 1
        assert start.calls[0]["facts"] == MANAGED
        assert start.calls[0]["lock_held"] is False
        assert result.steps == ("START",)
        assert result.ok

    def test_per_service_start_passes_inventory_facts_slice(self, tmp_path):
        start = RecordingStart()
        engine(tmp_path, start=start).start(("m2", "access"))
        assert start.calls[0]["facts"] == ("access", "m2")

    def test_start_maps_campaign_conflict_without_redeciding(self, tmp_path):
        start = RecordingStart(
            ready_report(
                ("access",),
                verdict=CampaignVerdict.FAILED,
                cause=CampaignCause.CONFLICT,
                detail="foreign owner",
            )
        )
        result = engine(tmp_path, start=start).start(("access",))
        assert result.services[0].state is LifecycleState.CONFLICT
        assert result.exit_class is ExitClass.FAILED
        assert result.cause == "CONFLICT"

    @pytest.mark.tier_b
    def test_operations_do_not_fork_the_start_pipeline(self):
        # Neither STATUS nor any verb reaches the START preflight surfaces.
        source = Path(operations_mod.__file__).read_text(encoding="utf-8")
        assert "WindowsTerminalSpawner" not in source
        assert "export_env" not in source
        assert "run_preflight" not in source
        assert "default_persistence" not in source
        assert "collect_persistence" not in source
        assert "observe_environment" not in source


@pytest.mark.tier_b
class TestHeavyUnchanged:
    def test_operations_do_not_import_or_stop_heavy(self):
        source = Path(operations_mod.__file__).read_text(encoding="utf-8")
        assert "runtime_manager" not in source
        assert "release_host_work" not in source
        assert "os_organism.EC.router" not in source
        assert "heavy" not in MANAGED

    def test_every_result_states_heavy_is_unchanged(self, tmp_path):
        result = engine(tmp_path).stop(("access",))
        assert result.heavy_unchanged is True
        assert HEAVY_UNCHANGED in result.warnings


@pytest.mark.tier_b
class TestOperationReport:
    def test_render_includes_verb_state_evidence_and_heavy_statement(self, tmp_path):
        from os_organism.EC.mainhost_lifecycle.models import PresenceState
        from os_organism.EC.mainhost_lifecycle.report import render_operation

        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(present=("access",)),
        ).status(("access",))
        text = render_operation(result)
        assert "STATUS" in text
        assert "access" in text
        assert PresenceState.ALIVE.value in text or "READY" in text
        assert HEAVY_UNCHANGED in text
        assert "window-close" not in text
        assert "No lifecycle authority exists" not in text
        assert result.exit_code == result.exit_class.exit_code


# BL-162 WO-1b: the lock dir follows paths.logs_dir; without a config it is the
# bootstrap crash-log dir, never the checkout.


def test_the_lock_dir_is_the_configs_logs_dir(tmp_path):
    from os_organism.EC.bootstrap.tests.support import make_config

    config = make_config()
    assert MainHostOperations()._lock_dir(config) == Path(config.paths.logs_dir).resolve()


def test_without_a_config_the_lock_dir_is_the_crash_log_dir(tmp_path, monkeypatch):
    from os_organism.EC.bootstrap.__main__ import crash_log_dir

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    lock_dir = MainHostOperations()._lock_dir(None)
    assert lock_dir == crash_log_dir() == tmp_path.resolve() / "Gepetto" / "log"
    checkout = Path(operations_mod.__file__).resolve().parents[3]
    assert checkout not in lock_dir.parents


# --- BL-192 AP-8 WO-8-D: an isolated member never holds the others ---------
#
# Failure mechanisms these tables catch: an isolated member's foreign or
# unverifiable port refusing the whole STOP/RESTART (the others wrongly
# refused), its stop command run against a foreign owner, its failed stop
# failing the others or holding their START, and a clean exit hiding it.

ISOLATED = tuple(i for i in MANAGED if fact_for(i).lifecycle.isolated)
HELD = tuple(i for i in MANAGED if i not in ISOLATED)


def _isolated_unobserved():
    batch = observations(present=HELD)
    ports = {port: item for port, item in batch.ports.items() if port not in {PORTS[i] for i in ISOLATED}}
    return CampaignObservations(ports=ports, evidence=batch.evidence)


_STOP_ROWS = {
    # id: (scope, observation, command ok, exit, generic stop ports, command calls, isolated state, isolated cause)
    "full-isolated-foreign": (
        (), lambda: observations(present=HELD, foreign=ISOLATED), True,
        ExitClass.DEGRADED, tuple(reversed(HELD)), 0, LifecycleState.CONFLICT, "UNTOUCHED",
    ),
    "full-isolated-unobserved": (
        (), _isolated_unobserved, True,
        ExitClass.DEGRADED, tuple(reversed(HELD)), 0, LifecycleState.UNKNOWN, "UNTOUCHED",
    ),
    "full-isolated-not-stopped": (
        (), lambda: observations(present=MANAGED), False,
        ExitClass.DEGRADED, tuple(reversed(HELD)), 1, LifecycleState.FAILED, "FAILED",
    ),
    "full-isolated-stopped": (
        (), lambda: observations(present=MANAGED), True,
        ExitClass.SUCCESS, tuple(reversed(HELD)), 1, LifecycleState.STOPPED, "ALREADY_ABSENT",
    ),
    "targeted-isolated-foreign": (
        ISOLATED, lambda: observations(foreign=ISOLATED), True,
        ExitClass.DEGRADED, (), 0, LifecycleState.CONFLICT, "UNTOUCHED",
    ),
    "targeted-isolated-not-stopped": (
        ISOLATED, lambda: observations(present=ISOLATED), False,
        ExitClass.DEGRADED, (), 1, LifecycleState.FAILED, "FAILED",
    ),
    "targeted-isolated-absent-runs-command-once": (
        ISOLATED, lambda: observations(), True,
        ExitClass.SUCCESS, (), 1, LifecycleState.STOPPED, "ALREADY_ABSENT",
    ),
}


class TestIsolatedStop:
    @pytest.mark.parametrize("row", list(_STOP_ROWS), ids=list(_STOP_ROWS))
    def test_isolated_member_is_reported_and_never_holds_the_others(self, tmp_path, row):
        scope, batch, command_ok, exit_class, generic, commands, state, cause = _STOP_ROWS[row]
        stop = RecordingStop()
        command_stop = RecordingCommandStop(ok=command_ok)
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: batch(),
            stop=stop,
            command_stop=command_stop,
        ).stop(scope)
        by_id = {item.service_id: item for item in result.services}
        assert result.exit_class is exit_class
        assert result.exit_code == exit_class.exit_code
        assert [port for port, _sig in stop.calls] == [PORTS[i] for i in generic]
        assert len(command_stop.calls) == commands
        for identity in generic:
            assert by_id[identity].state is LifecycleState.STOPPED
        for identity in ISOLATED:
            assert by_id[identity].state is state
            assert by_id[identity].cause == cause
        if exit_class is ExitClass.DEGRADED:
            assert result.cause == operations_mod.ISOLATED_NOT_STOPPED
            assert all(identity in result.detail for identity in ISOLATED)
        if not command_ok:
            assert "close its pane" in result.detail

    def test_a_held_member_failure_still_fails_the_stop(self, tmp_path):
        # The five keep today's rule: their refusal wins over an isolated problem.
        stop = RecordingStop()
        command_stop = RecordingCommandStop()
        result = engine(
            tmp_path,
            observe=lambda context, facts=None: observations(foreign=(HELD[0], *ISOLATED)),
            stop=stop,
            command_stop=command_stop,
        ).stop()
        assert result.exit_class is ExitClass.FAILED
        assert result.cause == "REFUSED"
        assert stop.calls == [] and command_stop.calls == []


def _two(first, second):
    calls = {"n": 0}

    def observe(context, facts=None):
        batch = first if calls["n"] == 0 else second
        calls["n"] += 1
        return batch()

    return observe


def _reuse_except(ports):
    return lambda port, host="127.0.0.1": ResourceProof(port, port not in ports, "held" if port in ports else "ok")


_RESTART_ROWS = {
    # id: (scope, observe, command ok, reuse)
    "isolated-not-stopped-and-still-present": (
        (), _two(lambda: observations(present=MANAGED), lambda: observations(present=ISOLATED)), False, None,
    ),
    "isolated-foreign-before-and-after": (
        (), _two(lambda: observations(present=HELD, foreign=ISOLATED), lambda: observations(foreign=ISOLATED)), True, None,
    ),
    "isolated-port-not-reusable": (
        (), _two(lambda: observations(present=MANAGED), lambda: observations()), True,
        _reuse_except({PORTS[i] for i in ISOLATED}),
    ),
    "targeted-isolated-not-stopped": (
        ISOLATED, _two(lambda: observations(present=ISOLATED), lambda: observations(present=ISOLATED)), False, None,
    ),
}


class TestIsolatedRestart:
    @pytest.mark.parametrize("row", list(_RESTART_ROWS), ids=list(_RESTART_ROWS))
    def test_isolated_member_never_holds_the_start_of_the_others(self, tmp_path, row):
        scope, observe, command_ok, reuse = _RESTART_ROWS[row]
        start = RecordingStart()
        result = engine(
            tmp_path,
            observe=observe,
            start=start,
            reuse=reuse,
            command_stop=RecordingCommandStop(ok=command_ok),
        ).restart(scope)
        expected = scope or MANAGED
        assert [call["facts"] for call in start.calls] == [tuple(expected)]
        assert start.calls[0]["lock_held"] is True
        assert result.steps == ("OBSERVE", "STOP", "OBSERVE", "START")
        if row == "isolated-port-not-reusable":
            # STOP was clean; START decides the isolated member's port alone.
            assert result.exit_class is ExitClass.SUCCESS
        else:
            # START found every member READY, but the isolated one was not stopped.
            assert result.exit_class is ExitClass.DEGRADED
            assert result.cause == operations_mod.ISOLATED_NOT_STOPPED
            assert any(i in warning for warning in result.warnings for i in ISOLATED)


def test_stop_judges_ownership_with_this_machines_evidence(tmp_path):
    """BL-205 E-18/E-19: STOP's ownership evidence (resolved images, the lane
    Observer's receipt) comes from `bootstrap.probes`; without it a lane
    Observer is never owned. Test seams the caller supplies are kept."""
    from os_organism.EC.bootstrap import probes

    hooks = engine(tmp_path)._stop_hooks()
    assert hooks.image_of is probes.image_facts
    assert hooks.receipt_of is probes.membership_receipt
    seam = StopHooks(is_live=lambda pid: True)
    kept = MainHostOperations(stop_hooks=seam)._stop_hooks()
    assert kept.is_live is seam.is_live and kept.image_of is probes.image_facts
