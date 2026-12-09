from __future__ import annotations

import os
import socket
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import pytest

from os_organism.EC.bootstrap.campaign import (
    OUTCOME_ALREADY_RUNNING,
    OUTCOME_BLOCKED,
    OUTCOME_CONFLICT,
    OUTCOME_NOT_STARTED,
    OUTCOME_READY,
    OUTCOME_STARTUP_FAILURE,
    Runtime,
    apply,
    campaign_outcome,
    child_env,
    export_env,
)
from os_organism.EC.bootstrap.capture import CaptureStore, TransitionRecord
from os_organism.EC.bootstrap.facts import SERVICE_FACTS
from os_organism.EC.bootstrap.lock import CampaignLock
from os_organism.EC.bootstrap.planning import (
    BlockReason,
    CampaignCause,
    CampaignVerdict,
    PlanAction,
    ServicePlan,
    StartPlan,
)
from os_organism.EC.bootstrap.spawn import SpawnResult
from os_organism.EC.bootstrap.tests.support import (
    ACCESS_PORT,
    CADDY_PORT,
    EPOPTIS_PORT,
    M2_PORT,
    ROUTER_PORT,
    WORKERBEE_PORT,
    passing_preflight,
)

PORTS = {
    "access": ACCESS_PORT,
    "router": ROUTER_PORT,
    "workerbee": WORKERBEE_PORT,
    "m2": M2_PORT,
    "caddy": CADDY_PORT,
}
ENV_MAP = {"OS_ORGANISM_CADDY_PORT": "8080", "OS_ORGANISM_ACCESS_HOST": "127.0.0.1"}
# The binary setup.ps1 installs (gitignored; absent on a fresh clone).
_CADDY_BIN = Path(__file__).resolve().parents[2] / "caddy" / "runtime" / "caddy.exe"


# ---------------------------------------------------------------------------
# Injected world
# ---------------------------------------------------------------------------


class RecordingSpawner:
    """Records what apply asked for; answers however the test wants."""

    def __init__(self, *, started=True, per_service=None, fail_detail="spawn refused"):
        self.calls: list[tuple] = []
        self._started = started
        self._per_service = per_service or {}
        self._fail_detail = fail_detail

    def spawn(self, launches):
        self.calls.append(tuple(launches))
        results = []
        for launch in launches:
            ok = self._per_service.get(launch.identity, self._started)
            results.append(
                SpawnResult(
                    launch.identity,
                    ok,
                    "pane started" if ok else self._fail_detail,
                    exit_code=None if ok else 1,
                )
            )
        return tuple(results)

    @property
    def identities(self):
        return [launch.identity for call in self.calls for launch in call]


def runtime_for(
    tmp_path,
    *,
    spawner=None,
    evidence=True,
    persistence_code=0,
    reconcile_code=0,
    reconcile_lines=("{}",),
    environ=None,
    lock=None,
    timeout=1.0,
    start_check=None,
):
    """A fully injected Runtime: no clock, no OS, no terminal, no ports."""
    ticks = iter(range(0, 10_000))

    def probe(fact, context):
        value = evidence(fact) if callable(evidence) else evidence
        return bool(value), f"{fact.identity} evidence={value}"

    return Runtime(
        logs_dir=tmp_path,
        spawner=spawner if spawner is not None else RecordingSpawner(),
        evidence_probe=probe,
        persistence=lambda: (persistence_code, ("db line",)),
        profile_reconcile=lambda: (reconcile_code, tuple(reconcile_lines)),
        environ={} if environ is None else environ,
        clock=lambda: next(ticks),
        sleep=lambda seconds: None,
        lock=lock,
        evidence_timeout=timeout,
        interpreter=r"D:\repo\.venv\Scripts\python.exe",
        run_id="campaign:test",
        start_check=start_check,
    )


def service_plan(identity, action, **overrides):
    fact = next(item for item in SERVICE_FACTS if item.identity == identity)
    payload = {
        "identity": identity,
        "action": action,
        "bootstrap_required": fact.bootstrap_required,
        "detail": f"{identity} {action.value.lower()}",
        "port": PORTS[identity],
    }
    payload.update(overrides)
    return ServicePlan(**payload)


def start_plan(actions=None, *, verdict=CampaignVerdict.PROCEED, cause=CampaignCause.NONE,
               detail="plan detail", env_map=None):
    actions = actions or dict.fromkeys(PORTS, PlanAction.START)
    return StartPlan(
        services=tuple(
            service_plan(identity, action) for identity, action in actions.items()
        ),
        verdict=verdict,
        cause=cause,
        detail=detail,
        preflight=passing_preflight(),
        env_map=ENV_MAP if env_map is None else env_map,
    )


# ---------------------------------------------------------------------------


class TestStepOrder:
    def test_a_full_cold_start_reaches_ready(self, tmp_path):
        report = apply(start_plan(), runtime_for(tmp_path))
        assert report.verdict is CampaignVerdict.READY
        assert report.cause is CampaignCause.NONE

    def test_env_is_exported_before_any_spawn(self, tmp_path):
        # P5: the Caddyfile dereferences OS_ORGANISM_* at process start, so the
        # export must already have happened when the panes open.
        seen = {}
        environ = {}

        class Watcher(RecordingSpawner):
            def spawn(self, launches):
                seen.update(environ)
                return super().spawn(launches)

        apply(start_plan(), runtime_for(tmp_path, spawner=Watcher(), environ=environ))
        assert seen["OS_ORGANISM_CADDY_PORT"] == "8080"

    def test_persistence_runs_before_any_spawn(self, tmp_path):
        order = []
        environ = {}

        class Watcher(RecordingSpawner):
            def spawn(self, launches):
                order.append("spawn")
                return super().spawn(launches)

        runtime = runtime_for(tmp_path, spawner=Watcher(), environ=environ)
        runtime.persistence = lambda: (order.append("persistence") or (0, ()))
        apply(start_plan(), runtime)
        assert order == ["persistence", "spawn"]

    def test_a_failing_persistence_preflight_spawns_nothing(self, tmp_path):
        spawner = RecordingSpawner()
        report = apply(
            start_plan(), runtime_for(tmp_path, spawner=spawner, persistence_code=1)
        )
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.PREFLIGHT_FAILED
        assert spawner.calls == []
        assert all(item.outcome == OUTCOME_NOT_STARTED for item in report.transitions)

    def test_a_failing_persistence_preflight_writes_no_env(self, tmp_path):
        environ = {}
        apply(start_plan(), runtime_for(tmp_path, environ=environ, persistence_code=1))
        assert environ == {}

    def test_only_services_planned_start_are_spawned(self, tmp_path):
        spawner = RecordingSpawner()
        plan = start_plan(
            {
                "access": PlanAction.START,
                "router": PlanAction.ALREADY_RUNNING,
                "workerbee": PlanAction.BLOCKED,
                "m2": PlanAction.CONFLICT,
                "caddy": PlanAction.START,
            }
        )
        apply(plan, runtime_for(tmp_path, spawner=spawner))
        assert sorted(spawner.identities) == ["access", "caddy"]

    def test_all_panes_open_in_one_spawn_call(self, tmp_path):
        spawner = RecordingSpawner()
        apply(start_plan(), runtime_for(tmp_path, spawner=spawner))
        assert len(spawner.calls) == 1

    def test_apply_contains_no_service_name(self):
        # The Cap-B claim: orchestration is generic over facts.
        import pathlib

        source = (
            pathlib.Path(__file__).resolve().parent.parent / "campaign.py"
        ).read_text(encoding="utf-8")
        for name in ("access", "router", "workerbee", "caddy"):
            assert f'"{name}"' not in source
            assert f"'{name}'" not in source


@pytest.mark.tier_b
class TestEnvExport:
    def test_export_writes_every_key_and_returns_what_it_wrote(self):
        environ = {}
        written = export_env({"B": "2", "A": "1"}, environ)
        assert environ == {"A": "1", "B": "2"}
        assert written == {"A": "1", "B": "2"}

    def test_export_invents_nothing_beyond_the_map(self, tmp_path):
        # L3: apply copies the derived map and adds no key of its own.
        environ = {}
        apply(start_plan(env_map={"OS_ORGANISM_UI_ROOT": "D:/ui"}), runtime_for(tmp_path, environ=environ))
        assert set(environ) == {"OS_ORGANISM_UI_ROOT"}

    def test_exported_values_reach_the_pane_launch(self, tmp_path):
        spawner = RecordingSpawner()
        apply(start_plan(), runtime_for(tmp_path, spawner=spawner))
        launch = spawner.calls[0][0]
        assert launch.env["OS_ORGANISM_CADDY_PORT"] == "8080"

    def test_caddy_state_env_reaches_the_caddy_child_only(self, tmp_path):
        """BL-162 AP-3: Caddy's XDG dirs point under the logs dir, on its own
        launch; the bootstrap's environment and every other child stay clean."""
        environ: dict[str, str] = {}
        spawner = RecordingSpawner()
        apply(start_plan(), runtime_for(tmp_path, spawner=spawner, environ=environ))
        launches = {launch.identity: launch for call in spawner.calls for launch in call}
        state = str((tmp_path / "caddy").resolve())
        assert launches["caddy"].env["XDG_CONFIG_HOME"] == state
        assert launches["caddy"].env["XDG_DATA_HOME"] == state
        assert launches["caddy"].env["OS_ORGANISM_CADDY_PORT"] == "8080"
        for identity, launch in launches.items():
            if identity != "caddy":
                assert not {"XDG_CONFIG_HOME", "XDG_DATA_HOME"} & set(launch.env), identity
        assert not {"XDG_CONFIG_HOME", "XDG_DATA_HOME"} & set(environ)

    def test_child_env_copies_the_export_and_leaves_it_untouched(self, tmp_path):
        caddy = next(item for item in SERVICE_FACTS if item.identity == "caddy")
        exported = {"OS_ORGANISM_CADDY_PORT": "8080"}
        env = child_env(caddy, exported, tmp_path)
        assert exported == {"OS_ORGANISM_CADDY_PORT": "8080"}
        assert env == {
            "OS_ORGANISM_CADDY_PORT": "8080",
            "XDG_CONFIG_HOME": str((tmp_path / "caddy").resolve()),
            "XDG_DATA_HOME": str((tmp_path / "caddy").resolve()),
        }
        others = [item for item in SERVICE_FACTS if item.identity != "caddy"]
        assert all(child_env(item, exported, tmp_path) == exported for item in others)

    @pytest.mark.skipif(not _CADDY_BIN.is_file(), reason="the Caddy binary is not installed here")
    def test_the_real_caddy_keeps_its_data_under_the_logs_dir(self, tmp_path):
        """The real binary on a scratch Caddyfile and a free loopback port:
        autosave.json and instance.uuid land in `<logs_dir>\\caddy\\caddy`."""
        caddy = next(item for item in SERVICE_FACTS if item.identity == "caddy")
        before = {key: os.environ.get(key) for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        config = tmp_path / "Caddyfile"
        config.write_text("{\n\tadmin off\n}\n:%d {\n\tbind 127.0.0.1\n\trespond \"ok\"\n}\n" % port,
                          encoding="utf-8")
        logs = tmp_path / "log"
        env = {**os.environ, **child_env(caddy, {}, logs)}
        state = logs / "caddy" / "caddy"
        child = subprocess.Popen(
            [str(_CADDY_BIN), "run", "--config", str(config), "--adapter", "caddyfile"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and not (
                (state / "autosave.json").is_file() and (state / "instance.uuid").is_file()
            ):
                time.sleep(0.1)
        finally:
            child.terminate()  # this test's own child, by handle -- never by image name
            child.wait(timeout=20)
        assert (state / "autosave.json").is_file()
        assert (state / "instance.uuid").is_file()
        assert {key: os.environ.get(key) for key in before} == before

    def test_values_are_stringified(self):
        environ = {}
        export_env({"PORT": 8100}, environ)
        assert environ["PORT"] == "8100"


@pytest.mark.os_organism_proof("ec_mainhost_lifecycle.process_lifecycle_authority.wiring")
class TestCampaignLockLifecycle:
    def test_the_lock_is_released_on_a_successful_campaign(self, tmp_path):
        lock = CampaignLock(tmp_path / "c.lock", pid=1, is_live=lambda p: False)
        apply(start_plan(), runtime_for(tmp_path, lock=lock))
        assert lock.held is None
        assert not (tmp_path / "c.lock").exists()

    def test_the_lock_is_released_on_a_failed_campaign(self, tmp_path):
        # L1: release on EVERY terminal outcome, including reported failures.
        lock = CampaignLock(tmp_path / "c.lock", pid=1, is_live=lambda p: False)
        apply(start_plan(), runtime_for(tmp_path, lock=lock, persistence_code=1))
        assert not (tmp_path / "c.lock").exists()

    def test_the_lock_is_released_when_evidence_fails(self, tmp_path):
        lock = CampaignLock(tmp_path / "c.lock", pid=1, is_live=lambda p: False)
        apply(start_plan(), runtime_for(tmp_path, lock=lock, evidence=False))
        assert not (tmp_path / "c.lock").exists()

    def test_a_concurrent_campaign_is_refused_as_failed_conflict(self, tmp_path):
        holder = CampaignLock(tmp_path / "c.lock", pid=1000, is_live=lambda p: False)
        holder.acquire("campaign:first")

        second = CampaignLock(tmp_path / "c.lock", pid=2000, is_live=lambda p: p == 1000)
        report = apply(start_plan(), runtime_for(tmp_path, lock=second))
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.CONFLICT

    def test_a_refused_campaign_touches_nothing(self, tmp_path):
        holder = CampaignLock(tmp_path / "c.lock", pid=1000, is_live=lambda p: False)
        holder.acquire("campaign:first")
        before = (tmp_path / "c.lock").read_text(encoding="utf-8")

        environ = {}
        spawner = RecordingSpawner()
        second = CampaignLock(tmp_path / "c.lock", pid=2000, is_live=lambda p: p == 1000)
        apply(start_plan(), runtime_for(tmp_path, lock=second, spawner=spawner, environ=environ))

        assert spawner.calls == []          # nothing spawned
        assert environ == {}                # no ENV written
        assert (tmp_path / "c.lock").read_text(encoding="utf-8") == before  # untouched

    def test_a_stale_lock_is_cleared_and_reported_as_a_warning(self, tmp_path):
        crashed = CampaignLock(tmp_path / "c.lock", pid=1000, is_live=lambda p: False)
        crashed.acquire("campaign:crashed")

        fresh = CampaignLock(tmp_path / "c.lock", pid=2000, is_live=lambda p: False)
        report = apply(start_plan(), runtime_for(tmp_path, lock=fresh))
        assert report.verdict is CampaignVerdict.READY
        assert any("stale" in item for item in report.warnings)

    def test_the_lock_detail_reaches_the_report(self, tmp_path):
        report = apply(start_plan(), runtime_for(tmp_path))
        assert "campaign lock acquired" in report.lock_detail

    def test_a_preheld_lock_is_not_reacquired_or_released(self, tmp_path):
        lock = CampaignLock(tmp_path / "c.lock", pid=7, is_live=lambda p: False)
        acquired = lock.acquire("lifecycle:outer", verb="RESTART", scope=("access",))
        assert acquired.acquired
        spawner = RecordingSpawner()
        report = apply(start_plan(), runtime_for(tmp_path, lock=lock, spawner=spawner))
        assert report.verdict is CampaignVerdict.READY
        assert lock.held is not None
        assert (tmp_path / "c.lock").exists()
        assert spawner.calls
        assert "already held" in report.lock_detail
        lock.release()

    def test_a_preheld_lock_still_runs_persistence_and_spawn(self, tmp_path):
        order = []
        lock = CampaignLock(tmp_path / "c.lock", pid=7, is_live=lambda p: False)
        lock.acquire("lifecycle:outer", verb="RESTART")

        class Watcher(RecordingSpawner):
            def spawn(self, launches):
                order.append("spawn")
                return super().spawn(launches)

        runtime = runtime_for(tmp_path, lock=lock, spawner=Watcher())
        runtime.persistence = lambda: (order.append("persistence") or (0, ()))
        apply(start_plan(), runtime)
        assert order == ["persistence", "spawn"]
        assert lock.held is not None
        lock.release()


class TestEvidenceWaits:
    def test_a_service_whose_evidence_never_arrives_is_a_startup_failure(self, tmp_path):
        report = apply(start_plan(), runtime_for(tmp_path, evidence=False))
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.STARTUP_FAILURE
        assert all(
            item.outcome == OUTCOME_STARTUP_FAILURE for item in report.transitions
        )

    def test_the_wait_is_bounded_and_reports_the_budget(self, tmp_path):
        report = apply(start_plan(), runtime_for(tmp_path, evidence=False, timeout=3.0))
        assert "not satisfied within 3s" in report.transitions[0].detail

    def test_a_failed_spawn_is_never_waited_on(self, tmp_path):
        probed = []

        def evidence(fact):
            probed.append(fact.identity)
            return True

        spawner = RecordingSpawner(per_service={"access": False}, fail_detail="wt refused")
        report = apply(
            start_plan({"access": PlanAction.START}),
            runtime_for(tmp_path, spawner=spawner, evidence=evidence),
        )
        assert probed == []
        assert report.transitions[0].outcome == OUTCOME_STARTUP_FAILURE
        assert "wt refused" in report.transitions[0].detail

    def test_caddy_evidence_is_probed_independently_of_access(self, tmp_path):
        probed = []

        def evidence(fact):
            probed.append(fact.identity)
            return fact.identity != "access"

        report = apply(
            start_plan({"access": PlanAction.START, "caddy": PlanAction.START}),
            runtime_for(tmp_path, evidence=evidence),
        )
        caddy = next(item for item in report.transitions if item.identity == "caddy")
        assert caddy.outcome == OUTCOME_READY
        assert "caddy" in probed
        access = next(item for item in report.transitions if item.identity == "access")
        assert access.outcome == OUTCOME_STARTUP_FAILURE

    def test_a_probe_exception_becomes_a_classified_failure(self, tmp_path):
        def evidence(fact):
            raise RuntimeError("probe exploded")

        report = apply(start_plan({"access": PlanAction.START}), runtime_for(tmp_path, evidence=evidence))
        assert "probe exploded" in report.transitions[0].detail
        assert report.transitions[0].outcome == OUTCOME_STARTUP_FAILURE

    def test_an_already_running_service_satisfies_a_proxied_prerequisite(self, tmp_path):
        report = apply(
            start_plan({"access": PlanAction.ALREADY_RUNNING, "caddy": PlanAction.START}),
            runtime_for(tmp_path),
        )
        caddy = next(item for item in report.transitions if item.identity == "caddy")
        assert caddy.outcome == OUTCOME_READY


@pytest.mark.tier_b
class TestCapture:
    def test_a_forced_startup_failure_captures_argv_cause_and_output(self, tmp_path):
        report = apply(
            start_plan({"access": PlanAction.START}),
            runtime_for(tmp_path, evidence=False),
        )
        record = report.transitions[0]
        assert record.cause == OUTCOME_STARTUP_FAILURE
        assert record.argv and "-m" in record.argv
        assert record.log_path.endswith("access.log")
        assert record.output_tail  # the bootstrap's own notes at minimum

    def test_the_transition_log_records_the_argv_and_the_spawn(self, tmp_path):
        apply(start_plan({"access": PlanAction.START}), runtime_for(tmp_path, evidence=False))
        content = CaptureStore(tmp_path).log_path("access").read_text(encoding="utf-8")
        assert "[bootstrap] argv:" in content
        assert "[bootstrap] spawn:" in content
        assert "[bootstrap] evidence:" in content

    def test_a_successful_service_carries_no_output_tail(self, tmp_path):
        report = apply(start_plan({"access": PlanAction.START}), runtime_for(tmp_path))
        assert report.transitions[0].output_tail == ()

    def test_the_campaign_record_is_written(self, tmp_path):
        report = apply(start_plan(), runtime_for(tmp_path))
        assert report.campaign_path.endswith("campaign.json")
        assert (tmp_path / "bootstrap" / "campaign.json").is_file()

    def test_the_pane_seam_reports_no_exit_code_and_the_record_says_so(self, tmp_path):
        report = apply(start_plan({"access": PlanAction.START}), runtime_for(tmp_path, evidence=False))
        assert report.transitions[0].exit_code is None


class TestTerminals:
    def test_ready_when_everything_starts(self, tmp_path):
        assert apply(start_plan(), runtime_for(tmp_path)).verdict is CampaignVerdict.READY

    def test_degraded_usable_when_only_non_required_fail(self, tmp_path):
        # AC9/G10: the legacy monitor tore the whole stack down for this case.
        def evidence(fact):
            return fact.bootstrap_required

        report = apply(start_plan(), runtime_for(tmp_path, evidence=evidence))
        assert report.verdict is CampaignVerdict.DEGRADED_USABLE
        assert report.cause is CampaignCause.NONE
        assert "workerbee" in report.detail and "m2" in report.detail

    def test_failed_startup_when_a_required_service_fails(self, tmp_path):
        def evidence(fact):
            return not fact.bootstrap_required

        report = apply(start_plan(), runtime_for(tmp_path, evidence=evidence))
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.STARTUP_FAILURE

    def test_a_terminal_plan_is_reported_without_spawning(self, tmp_path):
        spawner = RecordingSpawner()
        plan = start_plan(
            {"access": PlanAction.CONFLICT},
            verdict=CampaignVerdict.FAILED,
            cause=CampaignCause.CONFLICT,
            detail="required service(s) in conflict: access",
        )
        report = apply(plan, runtime_for(tmp_path, spawner=spawner))
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.CONFLICT
        assert spawner.calls == []

    def test_no_started_service_is_ever_torn_down(self, tmp_path):
        # D2: there is no teardown path at all. Assert it structurally.
        import pathlib

        source = (
            pathlib.Path(__file__).resolve().parent.parent / "campaign.py"
        ).read_text(encoding="utf-8")
        for forbidden in ("taskkill", "terminate(", "kill(", "Stop-Process"):
            assert forbidden not in source

    def test_a_partial_failure_lists_the_services_left_running(self, tmp_path):
        def evidence(fact):
            return fact.identity != "caddy"

        report = apply(start_plan(), runtime_for(tmp_path, evidence=evidence))
        assert report.verdict is CampaignVerdict.FAILED
        living = {item.identity for item in report.living}
        assert "access" in living and "router" in living
        assert all(item.started_by_this_campaign for item in report.living)


class TestCampaignOutcomeMapping:
    def _records(self, **outcomes):
        return tuple(
            TransitionRecord(identity, identity.title(), outcome, "d")
            for identity, outcome in outcomes.items()
        )

    def test_all_ready_is_ready(self):
        verdict, cause, _ = campaign_outcome(
            self._records(access=OUTCOME_READY, router=OUTCOME_READY, caddy=OUTCOME_READY,
                          workerbee=OUTCOME_READY, m2=OUTCOME_READY)
        )
        assert verdict is CampaignVerdict.READY and cause is CampaignCause.NONE

    def test_already_running_counts_as_up(self):
        verdict, _, _ = campaign_outcome(
            self._records(access=OUTCOME_ALREADY_RUNNING, router=OUTCOME_ALREADY_RUNNING,
                          caddy=OUTCOME_ALREADY_RUNNING, workerbee=OUTCOME_ALREADY_RUNNING,
                          m2=OUTCOME_ALREADY_RUNNING)
        )
        assert verdict is CampaignVerdict.READY

    def test_required_conflict_outranks_required_failure(self):
        verdict, cause, _ = campaign_outcome(
            self._records(access=OUTCOME_CONFLICT, router=OUTCOME_STARTUP_FAILURE,
                          caddy=OUTCOME_READY)
        )
        assert verdict is CampaignVerdict.FAILED and cause is CampaignCause.CONFLICT

    def test_required_startup_failure_outranks_required_blocked(self):
        verdict, cause, _ = campaign_outcome(
            self._records(access=OUTCOME_STARTUP_FAILURE, router=OUTCOME_BLOCKED,
                          caddy=OUTCOME_READY)
        )
        assert verdict is CampaignVerdict.FAILED and cause is CampaignCause.STARTUP_FAILURE

    def test_required_blocked_is_failed_blocked(self):
        verdict, cause, _ = campaign_outcome(
            self._records(access=OUTCOME_BLOCKED, router=OUTCOME_READY, caddy=OUTCOME_READY)
        )
        assert verdict is CampaignVerdict.FAILED and cause is CampaignCause.BLOCKED

    def test_non_required_failure_is_degraded_not_failed(self):
        verdict, cause, detail = campaign_outcome(
            self._records(access=OUTCOME_READY, router=OUTCOME_READY, caddy=OUTCOME_READY,
                          workerbee=OUTCOME_STARTUP_FAILURE, m2=OUTCOME_CONFLICT)
        )
        assert verdict is CampaignVerdict.DEGRADED_USABLE
        assert cause is CampaignCause.NONE
        assert "workerbee" in detail and "m2" in detail

    @pytest.mark.tier_b
    def test_the_terminal_set_is_closed(self, tmp_path):
        # L4: exactly READY | DEGRADED_USABLE | FAILED. PROCEED never appears.
        seen = set()
        for evidence in (True, False, lambda f: f.bootstrap_required):
            seen.add(apply(start_plan(), runtime_for(tmp_path, evidence=evidence)).verdict)
        assert seen == {
            CampaignVerdict.READY,
            CampaignVerdict.FAILED,
            CampaignVerdict.DEGRADED_USABLE,
        }
        assert CampaignVerdict.PROCEED not in seen

    def test_every_failed_outcome_carries_a_cause(self, tmp_path):
        for evidence, code in ((False, 0), (True, 1)):
            report = apply(
                start_plan(), runtime_for(tmp_path, evidence=evidence, persistence_code=code)
            )
            if report.verdict is CampaignVerdict.FAILED:
                assert report.cause is not CampaignCause.NONE


@pytest.mark.tier_b
class TestFactsSliceIsRespected:
    def test_a_custom_slice_drives_the_campaign(self, tmp_path):
        only_access = tuple(item for item in SERVICE_FACTS if item.identity == "access")
        report = apply(
            start_plan({"access": PlanAction.START}),
            runtime_for(tmp_path),
            facts=only_access,
        )
        assert [item.identity for item in report.transitions] == ["access"]

    def test_requiredness_comes_from_the_facts_not_the_plan(self, tmp_path):
        relaxed = tuple(
            replace(item, bootstrap_required=False) for item in SERVICE_FACTS
        )
        verdict, cause, _ = campaign_outcome(
            (TransitionRecord("access", "Access", OUTCOME_STARTUP_FAILURE, "d"),), relaxed
        )
        assert verdict is CampaignVerdict.DEGRADED_USABLE
        assert cause is CampaignCause.NONE


@pytest.mark.tier_b
class TestPlanReasonsSurvive:
    @pytest.mark.parametrize(
        ("action", "outcome"),
        [
            (PlanAction.ALREADY_RUNNING, OUTCOME_ALREADY_RUNNING),
            (PlanAction.BLOCKED, OUTCOME_BLOCKED),
            (PlanAction.CONFLICT, OUTCOME_CONFLICT),
            (PlanAction.WAIT_PORT, OUTCOME_NOT_STARTED),
        ],
    )
    def test_each_non_start_action_maps_to_its_service_outcome(self, tmp_path, action, outcome):
        report = apply(start_plan({"m2": action}), runtime_for(tmp_path))
        assert report.transitions[0].outcome == outcome

    def test_the_plans_block_reason_is_carried_into_the_report(self, tmp_path):
        plan = StartPlan(
            services=(
                service_plan(
                    "m2", PlanAction.BLOCKED, reason=BlockReason.PORT_STILL_UNAVAILABLE
                ),
            ),
            verdict=CampaignVerdict.PROCEED,
            detail="d",
            preflight=passing_preflight(),
            env_map=ENV_MAP,
        )
        report = apply(plan, runtime_for(tmp_path))
        assert report.transitions[0].cause == "PORT_STILL_UNAVAILABLE"


class TestStartCheck:
    """BL-192 AP-8: a declared `launch.start_check` decides before any spawn.

    Failure mechanism guarded: a refused check of the optional Observer must
    skip only that service. Treating it as a campaign stop, or leaving it in
    the one `wt` spawn call, would cost the five Workbench services their
    start or the operator a full evidence timeout for a cause known up front.
    """

    @pytest.mark.parametrize(
        ("check_ok", "verdict", "outcome"),
        [
            pytest.param(False, CampaignVerdict.DEGRADED_USABLE, OUTCOME_BLOCKED, id="refused"),
            pytest.param(True, CampaignVerdict.READY, OUTCOME_READY, id="passes"),
        ],
    )
    def test_only_the_declaring_service_is_checked_and_only_it_is_skipped(
        self, tmp_path, check_ok, verdict, outcome
    ):
        refusal = "[BLOCKED] port 8900: no instance in observer.local.json has this port"
        checks: list[tuple[str, ...]] = []
        probed: list[str] = []

        def check(argv):
            checks.append(argv)
            return check_ok, "[OK] check" if check_ok else refusal

        def evidence(fact):
            probed.append(fact.identity)
            return True

        ports = {**PORTS, "epoptis": EPOPTIS_PORT}
        plan = StartPlan(
            services=tuple(
                ServicePlan(
                    identity=fact.identity,
                    action=PlanAction.START,
                    bootstrap_required=fact.bootstrap_required,
                    detail="free",
                    port=ports[fact.identity],
                )
                for fact in SERVICE_FACTS
            ),
            verdict=CampaignVerdict.PROCEED,
            detail="d",
            preflight=passing_preflight(),
            env_map=ENV_MAP,
        )
        spawner = RecordingSpawner()
        report = apply(
            plan, runtime_for(tmp_path, spawner=spawner, evidence=evidence, start_check=check)
        )

        assert [argv[1:] for argv in checks] == [("check", str(EPOPTIS_PORT), "")]
        assert checks[0][0].endswith("Invoke-Observer.ps1")
        five = [identity for identity in PORTS]
        expected = five if not check_ok else [*five, "epoptis"]
        assert spawner.identities == expected
        assert len(spawner.calls) == 1
        assert probed == expected
        assert report.verdict is verdict
        by_id = {item.identity: item for item in report.transitions}
        assert all(by_id[identity].outcome == OUTCOME_READY for identity in five)
        assert by_id["epoptis"].outcome == outcome
        if not check_ok:
            assert by_id["epoptis"].cause == BlockReason.START_CHECK_REFUSED.value
            assert refusal in by_id["epoptis"].detail
