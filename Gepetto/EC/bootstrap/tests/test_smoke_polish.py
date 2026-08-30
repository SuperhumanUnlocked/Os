# ---
# Header_Standard: "V1.4"
# Title: "AP-4 Smoke Polish"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.SmokePolish"
# FilePath: "Gepetto/EC/bootstrap/tests/test_smoke_polish.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The concept-v1.4 operational amendments and their WO-3 revisions: a
#   terminally-failed plan is answered without taking the lock, the Workbench UI
#   opens only when the campaign actually started something, the observe phase
#   probes only ports that can use the answer and does so concurrently, each
#   pre-spawn phase announces itself and is timed into the campaign record, and
#   the report is the single exit-code authority.
# DocID: "ec-bootstrap-test-smoke-polish-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Campaign"
#   - "Gepetto.EC.Bootstrap.Main"
# DependsOn:
#   - "pip:pytest"
# ---

"""Evidence for the v1.4 operational amendments (BL-085 AP-4 WO-2 + WO-3).

Each class answers one smoke finding:

* **L1 order** — acquiring the lock first let `FAILED(cause=CONFLICT)` print over
  the top of the real `PREFLIGHT_FAILED`. A plan that already failed mutates
  nothing, so it is answered before the lock is touched.
* **browser parity** — the launcher opened the UI after health success; the new
  path did not, leaving the operator with a `READY` and no way in. WO-3
  narrowed it further: only a campaign that actually started something.
* **observe cost** — five serial 2s evidence probes against ports with no
  listener were the whole fresh-start latency gap (WO-3 D1).
* **progress** — the pre-spawn phases ran silently for seconds, and a start that
  looks hung is indistinguishable from one that is.
* **exit-code authority** — two places answered "what code is this terminal".

No campaign here spawns anything, and the browser seam is injected in every
case: a suite that opened a real window per `READY` would be its own defect.
"""

from __future__ import annotations

import io
import json

import pytest

from Gepetto.EC.bootstrap import __main__ as cli
from Gepetto.EC.bootstrap.campaign import apply
from Gepetto.EC.bootstrap.capture import Progress
from Gepetto.EC.bootstrap.facts import WORKBENCH_UI
from Gepetto.EC.bootstrap.lock import CampaignLock
from Gepetto.EC.bootstrap.plan import CampaignCause, CampaignVerdict, PlanAction
from Gepetto.EC.bootstrap.report import CampaignReport, LivingService
from Gepetto.EC.bootstrap.tests.test_campaign import PORTS, runtime_for, start_plan


def report(
    verdict: CampaignVerdict,
    cause: CampaignCause = CampaignCause.NONE,
    *,
    started_here: bool = True,
) -> CampaignReport:
    """A terminal report. `started_here` decides whether this campaign started
    anything, which is what the browser ruling now turns on."""
    return CampaignReport(
        verdict=verdict, cause=cause, detail=f"synthetic {verdict.value}",
        living=(
            LivingService(
                identity="access", display_name="Access", port=8100,
                started_by_this_campaign=started_here,
            ),
        ),
    )


def drive(verdict: CampaignVerdict, cause=CampaignCause.NONE, *, open_ui=None):
    """Run `start` through main() with both side-effect seams injected."""
    out, err = io.StringIO(), io.StringIO()
    opened: list[str] = []

    def default_open_ui() -> str:
        opened.append("opened")
        return ""

    code = cli.main(
        ["start"], stdout=out, stderr=err,
        campaign=lambda: report(verdict, cause),
        open_ui=open_ui or default_open_ui,
    )
    return code, out.getvalue(), err.getvalue(), opened


# --------------------------------------------------------------------------- #
# M1 -- L1 acquire order
# --------------------------------------------------------------------------- #

class TestTerminalPlanIsAnsweredBeforeTheLock:
    def failed_plan(self, cause=CampaignCause.PREFLIGHT_FAILED):
        return start_plan(
            dict.fromkeys(PORTS, PlanAction.BLOCKED),
            verdict=CampaignVerdict.FAILED,
            cause=cause,
            detail="preflight failed: 2 of 9 checks did not pass",
        )

    def test_no_lock_file_is_created(self, tmp_path):
        """The evidence from the 2026-08-29 smoke, inverted into a guard."""
        lock = CampaignLock(tmp_path / "bootstrap-campaign.lock")
        apply(self.failed_plan(), runtime_for(tmp_path, lock=lock))
        assert not lock.path.exists()

    def test_the_true_cause_survives(self, tmp_path):
        report_ = apply(self.failed_plan(), runtime_for(tmp_path))
        assert report_.cause is CampaignCause.PREFLIGHT_FAILED
        assert "preflight failed" in report_.detail

    def test_a_lock_that_cannot_be_taken_cannot_mask_the_cause(self, tmp_path):
        """The exact masking: a rival lock plus an already-failed plan.

        Before the reorder this reported CONFLICT and sent the operator looking
        for a campaign that had nothing to do with the failure.
        """
        path = tmp_path / "bootstrap-campaign.lock"
        rival = CampaignLock(path, pid=4321, is_live=lambda pid: True)
        assert rival.acquire("run:rival").acquired

        report_ = apply(self.failed_plan(), runtime_for(tmp_path, lock=CampaignLock(path)))

        assert report_.cause is CampaignCause.PREFLIGHT_FAILED
        assert report_.cause is not CampaignCause.CONFLICT

    def test_the_rival_lock_is_left_untouched(self, tmp_path):
        path = tmp_path / "bootstrap-campaign.lock"
        rival = CampaignLock(path, pid=4321, is_live=lambda pid: True)
        rival.acquire("run:rival")
        before = path.read_text()

        apply(self.failed_plan(), runtime_for(tmp_path, lock=CampaignLock(path)))

        assert path.read_text() == before

    def test_an_actionable_plan_still_takes_the_lock_before_mutating(self, tmp_path):
        """The reorder must not have removed the guard it reordered.

        A live rival lock still refuses an actionable plan, and nothing is
        spawned or written on the way.
        """
        path = tmp_path / "bootstrap-campaign.lock"
        CampaignLock(path, pid=4321, is_live=lambda pid: True).acquire("run:rival")

        mutations: list[str] = []
        # The contender must also see the holder as live, or it clears a lock it
        # should be refusing behind and the test proves nothing.
        runtime = runtime_for(tmp_path, lock=CampaignLock(path, is_live=lambda pid: True))
        runtime.persistence = lambda: (mutations.append("db"), (0, ()))[1]

        report_ = apply(start_plan(), runtime)

        assert report_.cause is CampaignCause.CONFLICT
        assert mutations == [], "mutated despite failing to take the lock"


# --------------------------------------------------------------------------- #
# M2 -- browser parity
# --------------------------------------------------------------------------- #

class TestBrowserParity:
    @pytest.mark.parametrize(
        "verdict", [CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE]
    )
    def test_a_successful_terminal_opens_the_ui(self, verdict):
        _, _, _, opened = drive(verdict)
        assert opened == ["opened"]

    def test_a_failed_campaign_does_not_open_the_ui(self):
        _, _, _, opened = drive(CampaignVerdict.FAILED, CampaignCause.BLOCKED)
        assert opened == []

    def test_convergence_does_not_open_the_ui(self, tmp_path):
        """Operator ruling (WO-3 D2), reversing the WO-2 pin.

        A converging operator is already looking at the Workbench; WO-2 opened a
        second window at them for it. The trigger is therefore "did this
        campaign actually start something", not "did it end well".

        Driven from a REAL converged campaign, so the `living` records carry the
        genuine `started_by_this_campaign=False` rather than a hand-built flag.
        """
        converged = apply(
            start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING)),
            runtime_for(tmp_path),
        )
        assert converged.verdict is CampaignVerdict.READY
        assert converged.living, "the converged report names no living service"
        assert not any(item.started_by_this_campaign for item in converged.living)

        opened: list[str] = []
        cli.main(
            ["start"], stdout=io.StringIO(), stderr=io.StringIO(),
            campaign=lambda: converged,
            open_ui=lambda: opened.append("opened") or "",
        )
        assert opened == [], "opened a browser at an operator who already had one"

    def test_a_real_fresh_start_does_open_the_ui(self, tmp_path):
        """The other half of the ruling, from a real campaign that spawned."""
        fresh = apply(start_plan(), runtime_for(tmp_path))
        assert fresh.verdict is CampaignVerdict.READY
        assert any(item.started_by_this_campaign for item in fresh.living)

        opened: list[str] = []
        cli.main(
            ["start"], stdout=io.StringIO(), stderr=io.StringIO(),
            campaign=lambda: fresh,
            open_ui=lambda: opened.append("opened") or "",
        )
        assert opened == ["opened"]

    def test_a_partly_converged_start_still_opens(self, tmp_path):
        """One service started is enough: something new is up to look at."""
        mixed = dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING)
        mixed["m2"] = PlanAction.START
        result = apply(start_plan(mixed), runtime_for(tmp_path))

        assert cli._should_open_ui(result) is True

    def test_a_success_that_started_nothing_never_opens(self):
        """The rule stated directly, for both successful terminals."""
        for verdict in (CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE):
            assert cli._should_open_ui(report(verdict, started_here=False)) is False
            assert cli._should_open_ui(report(verdict, started_here=True)) is True

    def test_the_ui_opens_after_the_report_is_rendered(self):
        """Order matters: a browser stealing focus first hides the verdict."""
        events: list[str] = []
        out = io.StringIO()

        class Recorder(io.StringIO):
            def write(self, text):
                if "Gepetto Workbench bootstrap" in text:
                    events.append("report")
                return super().write(text)

        cli.main(
            ["start"], stdout=Recorder(), stderr=io.StringIO(),
            campaign=lambda: report(CampaignVerdict.READY),
            open_ui=lambda: events.append("browser") or "",
        )
        assert events == ["report", "browser"]
        assert out.getvalue() == ""

    def test_a_browser_that_will_not_open_is_a_warning_not_a_failure(self):
        code, out, err, _ = drive(
            CampaignVerdict.READY, open_ui=lambda: "could not open a browser for http://x/"
        )
        assert code == 0, "a browser failure changed the campaign's exit code"
        assert "could not open a browser" in err
        assert "could not open a browser" not in out

    def test_the_url_is_derived_from_config(self):
        url = cli.workbench_url({"services": {"caddy": {"host": "10.0.0.9", "port": 9999}}})
        assert url == "http://10.0.0.9:9999/"

    def test_no_url_is_hardcoded_in_the_entry(self):
        source = open(cli.__file__, encoding="utf-8").read()
        assert "http://127.0.0.1" not in source
        assert "localhost" not in source

    def test_the_template_lives_with_the_service_facts(self):
        """Cap-B: the entry may not know that the UI is served through Caddy."""
        assert "caddy" in WORKBENCH_UI
        assert "caddy" not in open(cli.__file__, encoding="utf-8").read()

    def test_an_underivable_address_is_a_warning_and_not_a_crash(self):
        assert cli.workbench_url(None) == ""
        assert cli.workbench_url({"services": {}}) == ""

    def test_config_can_switch_the_browser_off(self, monkeypatch):
        """`ui.open_browser` is the legacy `-NoBrowser`, and stays the operator's."""
        monkeypatch.setattr(
            cli.probes, "load_config_safely",
            lambda: ({"ui": {"open_browser": False},
                      "services": {"caddy": {"host": "127.0.0.1", "port": 8080}}}, ""),
        )
        opened: list[str] = []
        monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)

        assert cli.open_workbench_ui() == ""
        assert opened == [], "opened a browser the operator switched off"

    def test_the_real_opener_uses_the_derived_address(self, monkeypatch):
        monkeypatch.setattr(
            cli.probes, "load_config_safely",
            lambda: ({"services": {"caddy": {"host": "127.0.0.1", "port": 8080}}}, ""),
        )
        opened: list[str] = []
        monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)

        assert cli.open_workbench_ui() == ""
        assert opened == ["http://127.0.0.1:8080/"]

    def test_a_raising_browser_is_caught(self, monkeypatch):
        monkeypatch.setattr(
            cli.probes, "load_config_safely",
            lambda: ({"services": {"caddy": {"host": "127.0.0.1", "port": 8080}}}, ""),
        )

        def boom(url):
            raise RuntimeError("no browser here")

        monkeypatch.setattr(cli.webbrowser, "open", boom)
        warning = cli.open_workbench_ui()
        assert "could not open a browser" in warning
        assert "RuntimeError" in warning


# --------------------------------------------------------------------------- #
# M3 -- progress visibility and phase timing
# --------------------------------------------------------------------------- #

class TestProgressVisibility:
    def test_a_progress_recorder_is_silent_without_a_sink(self, tmp_path):
        """Every existing caller and every test stays quiet by default."""
        progress = Progress()
        progress("something happened")
        assert progress.marks and progress.marks[0].name == "something happened"

    def test_each_phase_announces_itself_once(self, tmp_path):
        lines: list[str] = []
        runtime = runtime_for(tmp_path)
        runtime.progress = Progress(announce=lines.append, clock=runtime.clock)

        apply(start_plan(), runtime)

        assert any("lock" in line for line in lines)
        assert any("databases" in line for line in lines)
        assert any("starting 5 service(s)" in line for line in lines)
        assert any("startup evidence" in line for line in lines)
        assert len(lines) == len(set(lines)), f"a phase announced twice: {lines}"

    def test_a_converged_run_says_there_is_nothing_to_start(self, tmp_path):
        lines: list[str] = []
        runtime = runtime_for(tmp_path)
        runtime.progress = Progress(announce=lines.append, clock=runtime.clock)

        apply(start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING)), runtime)

        assert any("nothing to start" in line for line in lines)
        assert not any("startup evidence" in line for line in lines)

    def test_phases_are_timed_into_the_campaign_record(self, tmp_path):
        runtime = runtime_for(tmp_path)
        runtime.progress = Progress(clock=runtime.clock, timestamp=lambda: "2026-08-30T00:00:00Z")

        result = apply(start_plan(), runtime)

        record = json.loads((tmp_path / "bootstrap" / "campaign.json").read_text())
        assert record["phases"], "the campaign record carries no timeline"
        assert [mark["name"] for mark in record["phases"]] == [m.name for m in result.phases]
        for mark in record["phases"]:
            assert set(mark) == {"name", "at", "elapsed"}

    def test_elapsed_is_measured_from_the_first_phase(self, tmp_path):
        runtime = runtime_for(tmp_path)
        runtime.progress = Progress(clock=runtime.clock)
        result = apply(start_plan(), runtime)

        elapsed = [mark.elapsed for mark in result.phases]
        assert elapsed[0] == 0
        assert elapsed == sorted(elapsed), "phase marks are not monotonic"

    def test_the_timeline_also_lands_in_the_transition_log(self, tmp_path):
        runtime = runtime_for(tmp_path)
        runtime.progress = Progress(clock=runtime.clock)
        apply(start_plan(), runtime)

        log = (tmp_path / "bootstrap" / "campaign.log").read_text()
        assert "phase" in log
        assert "checking the databases" in log

    def test_the_operator_entry_prints_phase_lines_to_stdout(self):
        """The whole point: the silent stretch is no longer silent."""
        seen: list[str] = []

        def campaign(progress):
            progress("reading configuration")
            progress("running preflight checks")
            return report(CampaignVerdict.READY)

        out = io.StringIO()
        cli.main(
            ["start"], stdout=out, stderr=io.StringIO(),
            campaign=campaign, open_ui=lambda: seen.append("ui") or "",
        )
        text = out.getvalue()
        assert "[*] reading configuration" in text
        assert "[*] running preflight checks" in text
        assert text.index("[*] reading configuration") < text.index("Gepetto Workbench bootstrap")

    def test_a_campaign_seam_that_takes_no_recorder_still_works(self):
        """The arity check must not run the campaign twice."""
        calls: list[int] = []

        def campaign():
            calls.append(1)
            return report(CampaignVerdict.READY)

        cli.main(
            ["start"], stdout=io.StringIO(), stderr=io.StringIO(),
            campaign=campaign, open_ui=lambda: "",
        )
        assert calls == [1]

    def test_a_typeerror_inside_the_campaign_does_not_rerun_it(self):
        """The trap the signature check exists to avoid."""
        calls: list[int] = []

        def campaign(progress):
            calls.append(1)
            raise TypeError("something inside the campaign, not an arity problem")

        code = cli.main(
            ["start"], stdout=io.StringIO(), stderr=io.StringIO(),
            campaign=campaign, open_ui=lambda: "",
        )
        assert calls == [1], "the campaign ran twice"
        assert code == cli.EXIT_FAILED


# --------------------------------------------------------------------------- #
# WO-3 D1 -- the observe phase must not pay for answers nobody reads
# --------------------------------------------------------------------------- #

class TestObserveCost:
    """Measured cause: `observing ports` was 10.06s fresh against 0.68s
    converged. Not the TIME_WAIT reuse-proofs -- zero of those ran -- but five
    serial `probe_startup_evidence` calls, each burning its full 2s connect
    timeout against a port with nothing behind it.
    """

    def context(self):
        from Gepetto.EC.bootstrap.tests.support import make_config
        config = make_config()
        return {**config, "_repo_root": r"D:\repo", "_bundle_root": r"D:\repo\Gepetto",
                "_interpreter": "py"}

    def observed(self, listening_ports, time_wait_ports=()):
        from Gepetto.EC.bootstrap.observations import (
            PortObservation,
            ProcessObservation,
        )

        def build(ports):
            return {
                port: PortObservation(
                    port=port,
                    listeners=(
                        (ProcessObservation(pid=1, command_line="x"),)
                        if port in listening_ports else ()
                    ),
                    time_wait=1 if port in time_wait_ports else 0,
                )
                for port in ports
            }
        return build

    def run_observe(self, monkeypatch, listening, time_wait=()):
        calls = {"evidence": [], "proof": []}
        context = self.context()

        def fake_observe_ports(ports):
            return self.observed(listening, time_wait)(ports)

        def fake_evidence(fact, ctx, **kw):
            calls["evidence"].append(fact.identity)
            return True, "ok"

        def fake_proof(port, *a, **kw):
            from Gepetto.EC.bootstrap.observations import PortUsabilityProof
            calls["proof"].append(port)
            return PortUsabilityProof(port=port, usable=True)

        monkeypatch.setattr(cli.probes, "observe_ports", fake_observe_ports)
        monkeypatch.setattr(cli.probes, "probe_startup_evidence", fake_evidence)
        monkeypatch.setattr(cli.probes, "prove_port_usable", fake_proof)
        return cli.observe(context), calls

    def test_nothing_listening_costs_no_evidence_probe(self, monkeypatch):
        """The fresh-start case: 10.06s of answers the planner never reads."""
        result, calls = self.run_observe(monkeypatch, listening=set())
        assert calls["evidence"] == []
        assert result.evidence == {}

    def test_a_listening_port_is_still_probed(self, monkeypatch):
        """The short-circuit must not blind the converged case.

        Evidence is what turns OWNED_BY_EXPECTED into ALREADY_RUNNING, and a
        listener is the only way to reach that classification at all.
        """
        _, calls = self.run_observe(monkeypatch, listening={8100, 8000})
        assert set(calls["evidence"]) == {"access", "router"}

    def test_only_the_listening_services_are_probed(self, monkeypatch):
        result, calls = self.run_observe(monkeypatch, listening={8200})
        assert calls["evidence"] == ["m2"]
        assert set(result.evidence) == {"m2"}

    def test_proofs_are_taken_only_for_time_wait_without_a_listener(self, monkeypatch):
        _, calls = self.run_observe(monkeypatch, listening={8100}, time_wait={8100, 8000})
        assert calls["proof"] == [8000], "proved a port that already had a listener"

    def test_the_probes_run_concurrently(self, monkeypatch):
        """Wall time must be one timeout, not the sum of five.

        Each probe sleeps a fixed slice; serial execution would take 5x that,
        and the assertion leaves generous headroom for a loaded machine while
        still failing outright if concurrency is lost.
        """
        import time

        slice_seconds = 0.30
        context = self.context()
        monkeypatch.setattr(
            cli.probes, "observe_ports", lambda ports: self.observed(set(ports))(ports)
        )

        def slow_evidence(fact, ctx, **kw):
            time.sleep(slice_seconds)
            return True, "ok"

        monkeypatch.setattr(cli.probes, "probe_startup_evidence", slow_evidence)

        started = time.monotonic()
        result = cli.observe(context)
        elapsed = time.monotonic() - started

        assert len(result.evidence) == 5
        assert elapsed < slice_seconds * 3, (
            f"{elapsed:.2f}s for 5 x {slice_seconds}s probes; they ran serially"
        )
