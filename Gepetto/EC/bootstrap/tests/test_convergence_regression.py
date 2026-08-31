# ---
# Header_Standard: "V1.4"
# Title: "AP-4 Convergence Regression"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.ConvergenceRegression"
# FilePath: "Gepetto/EC/bootstrap/tests/test_convergence_regression.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The crashed convergence run, link by link: netstat's LISTENING state must be
#   recognised, the process table must actually parse, a converged stack must
#   reach zero capture calls, a log held by a live process must be a classified
#   refusal rather than a crash, and no unexpected exception may ever reach the
#   operator as a traceback.
# DocID: "ec-bootstrap-test-convergence-regression-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Probes"
#   - "Gepetto.EC.Bootstrap.Campaign"
# DependsOn:
#   - "pip:pytest"
# ---

"""Regression evidence for the AP-4 convergence crash.

The operator ran `gepetto.cmd start` against a fully running stack and got a raw
`PermissionError` traceback out of `capture.begin()`, no report and no verdict.

Two silent probe defects, each sufficient on its own to break L2 convergence:

* `observe_ports` matched the TCP state `LISTEN`; Windows `netstat` prints
  **`LISTENING`**. No listener was ever detected, so every managed port looked
  free and a converged service was planned `START`.
* the Win32_Process query separated its columns with `` `t `` inside a
  **single-quoted** PowerShell string, where that is a literal backtick-t and
  not a tab. Every row failed to split, so the process table was always empty --
  which alone makes owner matching impossible.

With both fixed, a live stack plans `ALREADY_RUNNING`/`OWNED_BY_EXPECTED` and
nothing is spawned. The remaining classes here are the belts: even if a future
classifier bug plans `START` against a live service again, the campaign must
classify rather than crash.

Nothing here spawns a service or touches the live stack; the one socket opened
is this process's own, on an ephemeral port.
"""

from __future__ import annotations

import os
import socket

import pytest

from Gepetto.EC.bootstrap import probes
from Gepetto.EC.bootstrap.campaign import apply, internal_failure
from Gepetto.EC.bootstrap.capture import CaptureStore
from Gepetto.EC.bootstrap.lock import CampaignLock
from Gepetto.EC.bootstrap.planning import CampaignCause, CampaignVerdict, PlanAction
from Gepetto.EC.bootstrap.tests.test_campaign import (
    PORTS,
    RecordingSpawner,
    runtime_for,
    start_plan,
)

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="the probe reads Windows netstat/CIM output"
)


class RecordingCapture(CaptureStore):
    """A CaptureStore that remembers whether anything claimed a log.

    `begin()` is the only destructive call in the whole capture surface -- it
    truncates -- so counting it is how "did this campaign touch a log it had no
    business touching" becomes an assertion.
    """

    def __init__(self, logs_dir):
        super().__init__(logs_dir)
        self.begun: list[str] = []

    def begin(self, identity: str):
        self.begun.append(identity)
        return super().begin(identity)


@pytest.fixture
def recording_capture(monkeypatch):
    """Install the recorder as the CaptureStore `apply()` constructs."""
    made: list[RecordingCapture] = []

    def factory(logs_dir):
        store = RecordingCapture(logs_dir)
        made.append(store)
        return store

    monkeypatch.setattr("Gepetto.EC.bootstrap.campaign.CaptureStore", factory)
    return made


# --------------------------------------------------------------------------- #
# root cause 1 -- the TCP state token
# --------------------------------------------------------------------------- #

class TestListenerDetection:
    def test_the_windows_spelling_is_accepted(self):
        assert "LISTENING" in probes._LISTEN_STATES

    @WINDOWS_ONLY
    def test_netstat_really_says_listening_and_not_listen(self):
        """The premise, measured rather than assumed."""
        states = {state for _, state, _ in probes._tcp_rows()}
        assert "LISTENING" in states, f"no LISTENING rows at all; states seen: {states}"
        assert "LISTEN" not in states, "netstat also emits bare LISTEN; revisit the fix"

    @WINDOWS_ONLY
    def test_a_real_listener_is_observed(self):
        """The end-to-end property, against a socket this process owns.

        Before the fix this returned zero listeners for a port that was
        demonstrably listening -- which is what made a live service look free.
        """
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]

            observation = probes.observe_ports([port])[port]

            assert observation.listeners, f":{port} is listening but was observed as free"
            assert observation.listeners[0].pid == os.getpid()


# --------------------------------------------------------------------------- #
# root cause 2 -- the process table
# --------------------------------------------------------------------------- #

class TestProcessTable:
    @WINDOWS_ONLY
    def test_the_table_is_not_empty(self):
        """It parsed to `{}` for every caller, silently, on every machine."""
        assert probes._command_lines(), "process table is empty; the column split failed"

    @WINDOWS_ONLY
    def test_this_process_is_in_the_table_with_a_command_line(self):
        table = probes._command_lines()
        assert os.getpid() in table
        assert "python" in table[os.getpid()].lower()

    @WINDOWS_ONLY
    def test_parents_resolve(self):
        assert probes._parent_map().get(os.getpid())

    def test_the_query_separates_columns_with_a_real_tab(self):
        """A literal backtick-t would never split, which is the defect."""
        source = probes._process_table.__wrapped__.__code__.co_consts
        script = next(
            const for const in source
            if isinstance(const, str) and "Win32_Process" in const
        )
        assert "\t" in script
        assert "`t" not in script


# --------------------------------------------------------------------------- #
# D5.1 -- a converged stack must touch no log at all
# --------------------------------------------------------------------------- #

class TestConvergedStackSpawnsNothing:
    def test_all_already_running_makes_zero_capture_calls(self, tmp_path, recording_capture):
        """The exact shape of the crashed run, had the plan been correct.

        `begin()` truncates. A converged campaign that called it even once would
        be destroying the running services' own logs.
        """
        plan = start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING))
        spawner = RecordingSpawner()

        report = apply(plan, runtime_for(tmp_path, spawner=spawner))

        assert recording_capture[0].begun == [], "a converged campaign claimed a log"
        assert spawner.calls == [], "a converged campaign spawned something"
        assert report.verdict is CampaignVerdict.READY

    def test_a_converged_stack_reports_every_service_as_already_running(self, tmp_path):
        plan = start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING))
        report = apply(plan, runtime_for(tmp_path))
        assert {item.outcome for item in report.transitions} == {"ALREADY_RUNNING"}

    @pytest.mark.parametrize(
        "action",
        [PlanAction.ALREADY_RUNNING, PlanAction.BLOCKED, PlanAction.CONFLICT, PlanAction.WAIT_PORT],
    )
    def test_no_non_start_action_ever_claims_a_log(self, tmp_path, recording_capture, action):
        """Capture is reached only by the one action that spawns."""
        apply(start_plan(dict.fromkeys(PORTS, action)), runtime_for(tmp_path))
        assert recording_capture[0].begun == []


# --------------------------------------------------------------------------- #
# D5.2 -- a log held by a live process
# --------------------------------------------------------------------------- #

class TestHeldLogIsClassifiedNotCrashed:
    def held_log(self, tmp_path, identity: str = "access"):
        """A log that exists and cannot be truncated.

        The smoke's handle was a live child's; reproduced here as a read-only
        file, which raises the identical `PermissionError [Errno 13]` from
        `write_text` and lets the test also prove the content survived.
        """
        path = tmp_path / "bootstrap" / f"{identity}.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("live service output that must not be destroyed\n")
        os.chmod(path, 0o444)
        return path

    def test_the_campaign_classifies_instead_of_raising(self, tmp_path):
        path = self.held_log(tmp_path)
        try:
            report = apply(
                start_plan({"access": PlanAction.START}), runtime_for(tmp_path)
            )
        finally:
            os.chmod(path, 0o644)

        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is not CampaignCause.NONE
        assert "cannot claim the transition log" in report.transitions[0].detail

    def test_the_held_log_is_not_truncated(self, tmp_path):
        """The safety property, not just the absence of a crash."""
        path = self.held_log(tmp_path)
        before = path.read_text()
        try:
            apply(start_plan({"access": PlanAction.START}), runtime_for(tmp_path))
        finally:
            os.chmod(path, 0o644)
        assert path.read_text() == before

    def test_the_service_is_not_spawned_when_its_log_cannot_be_claimed(self, tmp_path):
        path = self.held_log(tmp_path)
        spawner = RecordingSpawner()
        try:
            apply(
                start_plan({"access": PlanAction.START}),
                runtime_for(tmp_path, spawner=spawner),
            )
        finally:
            os.chmod(path, 0o644)
        assert spawner.calls == [], "spawned a service whose log could not be claimed"


# --------------------------------------------------------------------------- #
# D5.3 -- no unexpected exception reaches the operator
# --------------------------------------------------------------------------- #

class TestInternalFailureBoundary:
    def test_an_unexpected_exception_becomes_a_classified_terminal(self, tmp_path):
        def explode():
            raise RuntimeError("the database step exploded")

        runtime = runtime_for(tmp_path)
        runtime.persistence = explode

        report = apply(start_plan(), runtime)

        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.INTERNAL
        assert "RuntimeError: the database step exploded" in report.detail

    def test_the_boundary_releases_the_lock(self, tmp_path):
        def explode():
            raise RuntimeError("boom")

        lock = CampaignLock(tmp_path / "bootstrap-campaign.lock")
        runtime = runtime_for(tmp_path, lock=lock)
        runtime.persistence = explode

        apply(start_plan(), runtime)

        assert not lock.path.exists(), "a crashed campaign left its lock behind"

    def test_the_rendered_report_carries_the_summary_but_no_traceback(self, tmp_path):
        from Gepetto.EC.bootstrap.report import render

        def explode():
            raise RuntimeError("boom")

        runtime = runtime_for(tmp_path)
        runtime.persistence = explode
        text = render(apply(start_plan(), runtime))

        assert "RuntimeError: boom" in text
        assert "Traceback (most recent call last)" not in text
        assert "File \"" not in text

    def test_the_full_traceback_goes_to_the_log(self, tmp_path):
        def explode():
            raise RuntimeError("boom")

        runtime = runtime_for(tmp_path)
        runtime.persistence = explode
        apply(start_plan(), runtime)

        log = (tmp_path / "bootstrap" / "campaign.log").read_text()
        assert "Traceback (most recent call last)" in log

    def test_internal_failure_survives_a_runtime_it_cannot_use(self):
        """The reduced form, for a failure that happened before a runtime existed."""
        report = internal_failure(ValueError("no config"), stage="start")
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.INTERNAL
        assert "ValueError: no config" in report.detail


class TestOperatorEntryNeverShowsATraceback:
    def test_a_failing_campaign_prints_a_report_and_exits_one(self):
        import io

        from Gepetto.EC.bootstrap import __main__ as cli

        def explode():
            raise RuntimeError("probes exploded")

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["start"], stdout=out, stderr=err, campaign=explode)

        assert code == cli.EXIT_FAILED
        assert "RuntimeError: probes exploded" in out.getvalue()
        assert "Traceback (most recent call last)" not in out.getvalue()
        assert err.getvalue() == ""


# --------------------------------------------------------------------------- #
# D4 -- the lock a crashed run leaves behind
# --------------------------------------------------------------------------- #

class TestCrashAbandonedLock:
    def test_a_lock_from_a_dead_campaign_is_cleared(self, tmp_path):
        path = tmp_path / "bootstrap-campaign.lock"
        abandoned = CampaignLock(path, pid=999_999)
        assert abandoned.acquire("run:crashed").acquired

        outcome = CampaignLock(path).acquire("run:next")

        assert outcome.acquired is True
        assert outcome.cleared_stale is not None
        assert outcome.cleared_stale.pid == 999_999

    def test_the_next_campaign_reports_that_it_cleared_one(self, tmp_path):
        path = tmp_path / "bootstrap-campaign.lock"
        CampaignLock(path, pid=999_999).acquire("run:crashed")
        report = apply(
            start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING)),
            runtime_for(tmp_path, lock=CampaignLock(path)),
        )
        assert any("cleared a stale campaign lock" in item for item in report.warnings)
