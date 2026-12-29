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
nothing is spawned. A third shape of the same silence (F191-12): a netstat or
process query that could not run answered exactly like an idle port or a
foreign owner; it now travels as an observation not made, and every consumer
refuses on it. The remaining classes here are the belts: even if a future
classifier bug plans `START` against a live service again, the campaign must
classify rather than crash.

Nothing here spawns a service or touches the live stack; the one socket opened
is this process's own, on an ephemeral port.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess

import pytest

from os_organism.EC.bootstrap import probes
from os_organism.EC.bootstrap.campaign import apply, internal_failure
from os_organism.EC.bootstrap.capture import CaptureStore
from os_organism.EC.bootstrap.lock import CampaignLock
from os_organism.EC.bootstrap.observations import CampaignObservations
from os_organism.EC.bootstrap.planning import (
    BlockReason,
    CampaignCause,
    CampaignVerdict,
    PlanAction,
    plan,
)
from os_organism.EC.bootstrap.tests.support import make_config, passing_preflight
from os_organism.EC.bootstrap.tests.test_campaign import (
    PORTS,
    RecordingSpawner,
    runtime_for,
    start_plan,
)
from os_organism.EC.mainhost_lifecycle.models import LifecycleState
from os_organism.EC.mainhost_lifecycle.operations import ExitClass, MainHostOperations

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

    monkeypatch.setattr("os_organism.EC.bootstrap.campaign.CaptureStore", factory)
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
    @pytest.mark.parametrize("shell", ["pwsh", "powershell"])
    def test_identity_round_trips_through_shell_bytes(self, monkeypatch, shell):
        executable = shutil.which(shell)
        if not executable:
            pytest.skip(f"{shell} unavailable")
        # Supply one synthetic CIM object. Exercise the actual shell writer
        # and Python reader without querying or logging the machine's processes.
        path = r"C:\Á東京\agent.exe"
        command = f'"{path}"\t--label=🪐\r\nnext\t'
        created = 133500000000000000
        fixture = (
            "function Get-CimInstance { [pscustomobject]@{ProcessId=4242; ParentProcessId=42; "
            f"CreationDate=[datetime]::FromFileTimeUtc({created}); ExecutablePath='{path}'; "
            f"CommandLine='{command}'" + "} }; "
        )
        run = subprocess.run

        def shell_run(argv, **kwargs):
            return run([*argv[:-1], fixture + argv[-1]], **kwargs)

        monkeypatch.setattr(probes.shutil, "which", lambda name: executable if name == shell else None)
        monkeypatch.setattr(probes.subprocess, "run", shell_run)
        assert probes._process_table.__wrapped__() == (
            {4242: command}, {4242: 42}, "", {4242: path}, {4242: created},
        )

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

    @WINDOWS_ONLY
    def test_creation_times_and_executables_resolve(self):
        """BL-205 E-21 reads both columns from the one live query."""
        started = probes._creation_map()
        assert started.get(os.getpid(), 0) > 0
        assert started[os.getpid()] >= started.get(probes._parent_map()[os.getpid()], 0) > 0
        assert probes._executable_map().get(os.getpid(), "").lower().endswith("python.exe")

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
# S4 -- the ancestor chain the process table exists to make walkable
# --------------------------------------------------------------------------- #

@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.oracle.parent_chain")
class TestProcessAncestry:
    """The chain contract, provable without asking this host anything.

    `_process_observation` is the half of the process table that owner matching
    actually consumes: a pid on its own never matches a service signature,
    because the uv trampoline puts the signature on an *ancestor*. The walk was
    running live all along -- `observe_ports` calls it for every listener -- but
    the only assertion it had was on the pid it started from, so a walk that
    returned nothing would have read exactly like a walk that found nothing.
    """

    @staticmethod
    def _tables(monkeypatch, lines, parents, executables=None, started=None):
        monkeypatch.setattr(probes, "_command_lines", lambda: lines)
        monkeypatch.setattr(probes, "_parent_map", lambda: parents)
        monkeypatch.setattr(probes, "_executable_map", lambda: executables or {})
        monkeypatch.setattr(probes, "_creation_map", lambda: started or {})

    @pytest.mark.parametrize(("started", "linked"), [
        ({10: 200, 11: 100}, True),
        ({10: 200, 11: 200}, True),
        ({10: 100, 11: 200}, False),  # a younger "parent": a reused pid
        ({10: 200}, False),           # parent start unknown
        ({}, False),
    ], ids=["older", "same-tick", "younger-reused-pid", "parent-unknown", "none"])
    def test_the_parent_is_evidence_only_with_a_proven_relation(self, monkeypatch, started, linked):
        """BL-205 E-21: holder -> direct parent is proven by pid link plus start
        order; otherwise the parent's image is withheld and proves nothing."""
        self._tables(
            monkeypatch, {10: "child", 11: "launcher"}, {10: 11},
            {10: r"C:\base\python.exe", 11: r"C:\lane\.venv\Scripts\python.exe"}, started,
        )
        observation = probes._process_observation(10)
        assert (observation.parent_image is not None) is linked
        assert observation.ancestor_command_lines == ("launcher",)

    def test_the_chain_is_parent_first(self, monkeypatch):
        self._tables(
            monkeypatch,
            {10: "child", 11: "parent", 12: "grandparent"},
            {10: 11, 11: 12},
        )
        observation = probes._process_observation(10)
        assert observation.command_line == "child"
        assert observation.ancestor_command_lines == ("parent", "grandparent")

    def test_an_unnamed_ancestor_does_not_stop_the_walk(self, monkeypatch):
        # A pid whose command line the table could not read must not truncate
        # the chain. The direct parent keeps its place even unnamed (BL-205
        # E-18: ownership is proven on the holder or its direct parent only).
        self._tables(
            monkeypatch,
            {10: "child", 11: "", 12: "grandparent"},
            {10: 11, 11: 12},
        )
        observation = probes._process_observation(10)
        assert observation.ancestor_command_lines == ("", "grandparent")

    def test_a_parent_cycle_terminates(self, monkeypatch):
        # Windows reuses pids, so a stale table can name a cycle. Terminating is
        # the property; a hang here would hang every campaign.
        self._tables(monkeypatch, {10: "a", 11: "b"}, {10: 11, 11: 10})
        observation = probes._process_observation(10)
        assert set(observation.ancestor_command_lines) <= {"a", "b"}
        assert len(observation.ancestor_command_lines) <= 2

    def test_an_empty_table_yields_an_empty_observation(self, monkeypatch):
        # The BL-085 state, asserted rather than assumed: with no table there is
        # no command line and no ancestry, which is why owner matching became
        # impossible and every live managed port read as FOREIGN_CONFLICT.
        self._tables(monkeypatch, {}, {})
        observation = probes._process_observation(10)
        assert observation.command_line == ""
        assert observation.ancestor_command_lines == ()

    def test_a_pid_missing_from_the_parent_map_has_no_ancestors(self, monkeypatch):
        self._tables(monkeypatch, {10: "orphan"}, {})
        observation = probes._process_observation(10)
        assert observation.command_line == "orphan"
        assert observation.ancestor_command_lines == ()


@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.non_vacuity.parent_chain")
class TestProcessAncestryLive:
    """The same walk, against this machine's real process tree.

    The class above proves the shape against tables it was handed. This one is
    the non-vacuity half: it proves the walk is fed by the live CIM query and
    that the query still yields something to walk. An empty or mis-split table
    passes every assertion above and fails every assertion below.
    """

    @WINDOWS_ONLY
    def test_this_process_has_a_real_named_ancestor_chain(self):
        observation = probes._process_observation(os.getpid())
        assert "python" in observation.command_line.lower()
        chain = observation.ancestor_command_lines
        assert chain, "this process has no ancestors; the parent map is empty"
        # Only the direct parent may stay unnamed (`_process_observation` keeps
        # its place for `ports.judge_owner`); every further hop must be named.
        assert all(line.strip() for line in chain[1:]), "the chain kept an unnamed ancestor"

    @WINDOWS_ONLY
    def test_the_first_hop_is_the_live_parent(self):
        """Pins hop 1 to the table rather than re-walking it.

        Re-deriving the whole chain from the same two dicts would agree with
        itself no matter what they contained. One hop, read independently, is
        the assertion an empty table cannot survive.
        """
        parent_pid = probes._parent_map().get(os.getpid())
        assert parent_pid, "no parent pid for this process"
        parent_line = probes._command_lines().get(parent_pid, "")
        chain = probes._process_observation(os.getpid()).ancestor_command_lines
        assert chain, "the chain lost the live parent"
        # An unreadable parent keeps its place as "": a grandparent in hop 1
        # would be judged as the holder's parent.
        assert chain[0] == parent_line, "hop 1 is not the live parent"

    @WINDOWS_ONLY
    def test_every_ancestor_came_from_the_live_table(self):
        known = set(probes._command_lines().values())
        chain = probes._process_observation(os.getpid()).ancestor_command_lines
        # "" is the unreadable direct parent's placeholder, not a command line.
        assert {line for line in chain if line} <= known, "the chain invented a command line"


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
        from os_organism.EC.bootstrap.report import render

        def explode():
            raise RuntimeError("boom")

        runtime = runtime_for(tmp_path)
        runtime.persistence = explode
        text = render(apply(start_plan(), runtime))

        assert "RuntimeError: boom" in text
        assert "Traceback (most recent call last)" not in text
        assert "File \"" not in text

    @pytest.mark.tier_b
    def test_the_full_traceback_goes_to_the_log(self, tmp_path):
        def explode():
            raise RuntimeError("boom")

        runtime = runtime_for(tmp_path)
        runtime.persistence = explode
        apply(start_plan(), runtime)

        log = (tmp_path / "bootstrap" / "campaign.log").read_text()
        assert "Traceback (most recent call last)" in log

    @pytest.mark.tier_b
    def test_internal_failure_survives_a_runtime_it_cannot_use(self):
        """The reduced form, for a failure that happened before a runtime existed."""
        report = internal_failure(ValueError("no config"), stage="start")
        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.INTERNAL
        assert "ValueError: no config" in report.detail


@pytest.mark.tier_b
class TestOperatorEntryNeverShowsATraceback:
    def test_a_failing_campaign_prints_a_report_and_exits_one(self):
        import io

        from os_organism.EC.bootstrap import __main__ as cli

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


# --------------------------------------------------------------------------- #
# F191-12 -- an observation that could not be made is not "nothing there"
# --------------------------------------------------------------------------- #

_NETSTAT_OK = (
    "\nActive Connections\n\n"
    "  Proto  Local Address          Foreign Address        State           PID\n"
    f"  TCP    127.0.0.1:{PORTS['access']}         0.0.0.0:0              LISTENING       4242\n"
).encode("ascii")


def _fault_netstat_not_executable(argv):
    raise FileNotFoundError(2, "The system cannot find the file specified")


def _fault_netstat_exit(argv):
    return subprocess.CompletedProcess(argv, 1, b"", b"The requested operation requires elevation.\n")


def _fault_process_query(argv):
    if argv[0] == "netstat":
        return subprocess.CompletedProcess(argv, 0, _NETSTAT_OK, b"")
    return subprocess.CompletedProcess(argv, 1, b"", b"Get-CimInstance: Access denied\n")


class TestAnObservationNotMadeRefuses:
    """F191-12: netstat that could not run read as "no listener", and a process
    table that could not be read made every listener foreign. Both answers
    reached STOP and START as a normal port state: STOP saw every service
    ABSENT and reported the scope STOPPED without stopping anything; START
    would spawn onto ports nobody looked at.

    The real probes run against a faked OS answer, and the real consumers
    decide on what they return: the start plan refuses, STOP refuses without
    a stop call, STATUS reports UNKNOWN -- each naming the failed read.
    """

    @pytest.fixture(autouse=True)
    def _fresh_process_table(self):
        # The table is cached for the process; a faked failure must not leak.
        probes._process_table.cache_clear()
        yield
        probes._process_table.cache_clear()

    @pytest.mark.parametrize("tool", ["netstat", "cim"])
    @pytest.mark.parametrize("fault", ["missing", "invalid", "truncated", "missing-stderr"])
    def test_bad_stream_never_yields_partial_evidence(self, monkeypatch, tool, fault):
        def run(argv, **kwargs):
            assert not kwargs.get("text") and not kwargs.get("encoding")
            tcp = argv[0] == "netstat"
            stdout = _NETSTAT_OK if tcp else b"4242\t42\t123\tprivate\tsecret\0\0"
            stderr = b""
            if tcp == (tool == "netstat"):
                if fault == "missing":
                    stdout = None
                elif fault == "missing-stderr":
                    stderr = None
                elif fault == "invalid":
                    stdout = stdout.replace(b"LISTENING" if tcp else b"secret", b"\x81")
                else:
                    stdout = stdout + b"TCP 127.0.0.1:80" if tcp else stdout[:-1]
            return subprocess.CompletedProcess(argv, 0, stdout, stderr)

        monkeypatch.setattr(probes.subprocess, "run", run)
        monkeypatch.setattr(probes.shutil, "which", lambda name: "pwsh")
        port = PORTS["access"]
        observed = probes.observe_ports([port])[port]
        if tool == "netstat":
            assert observed.unobserved and not observed.listeners
        else:
            listener, = observed.listeners
            assert listener.pid == 4242 and listener.owner_unknown
            assert "secret" not in listener.owner_unknown
            assert not listener.command_line and not listener.ancestor_command_lines
            assert not any((listener.image, listener.parent_image, listener.receipt))
            assert probes._process_table() == ({}, {}, listener.owner_unknown, {}, {})

    @pytest.mark.parametrize(
        "fault,reason,block",
        [
            pytest.param(_fault_netstat_not_executable,
                         "the TCP table (netstat) could not be run: FileNotFoundError",
                         BlockReason.PORT_UNOBSERVED, id="netstat-not-executable"),
            pytest.param(_fault_netstat_exit,
                         "the TCP table (netstat) exited 1 (The requested operation requires elevation.)",
                         BlockReason.PORT_UNOBSERVED, id="netstat-non-zero-exit"),
            pytest.param(_fault_process_query,
                         "the process table (Win32_Process) exited 1 (Get-CimInstance: Access denied)",
                         BlockReason.OWNER_UNKNOWN, id="process-query-failing"),
        ],
    )
    def test_start_stop_and_status_refuse_naming_the_failed_read(
        self, monkeypatch, tmp_path, fault, reason, block
    ):
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **kwargs: fault(argv))
        monkeypatch.setattr(probes.shutil, "which", lambda name: "pwsh")

        def observe(context=None, facts=None):
            return CampaignObservations(ports=probes.observe_ports(sorted(PORTS.values())))

        start = plan(preflight=passing_preflight(), observations=observe())
        access = start.for_service("access")
        assert start.verdict is CampaignVerdict.FAILED
        assert access.action is PlanAction.BLOCKED and access.reason is block
        assert reason in access.detail

        stops: list[int] = []
        ops = MainHostOperations(
            logs_dir=tmp_path,
            load_config=lambda: (make_config(), ""),
            observe=observe,
            stop_leaf=lambda port, signature, **kwargs: stops.append(port),
        )
        stopped = ops.stop()
        assert stopped.exit_class is ExitClass.FAILED and stopped.cause == "REFUSED"
        assert stops == []
        assert "access is UNKNOWN and forbids mutation" in stopped.detail
        assert reason in stopped.detail

        status = ops.status(("access",))
        assert status.exit_class is ExitClass.FAILED and status.cause == "UNKNOWN"
        assert status.services[0].state is LifecycleState.UNKNOWN
        assert reason in status.services[0].detail

    @pytest.mark.parametrize(
        "fault,reason",
        [
            pytest.param(_fault_netstat_exit,
                         "the TCP table (netstat) exited 1 (The requested operation requires elevation.)",
                         id="netstat-non-zero-exit"),
            pytest.param(_fault_process_query,
                         "the process table (Win32_Process) exited 1 (Get-CimInstance: Access denied)",
                         id="process-query-failing"),
        ],
    )
    def test_restart_refuses_before_its_stop_and_its_start(self, monkeypatch, tmp_path, fault, reason):
        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **kwargs: fault(argv))
        monkeypatch.setattr(probes.shutil, "which", lambda name: "pwsh")
        stops: list[int] = []
        starts: list[dict] = []
        ops = MainHostOperations(
            logs_dir=tmp_path,
            load_config=lambda: (make_config(), ""),
            observe=lambda context=None, facts=None: CampaignObservations(
                ports=probes.observe_ports(sorted(PORTS.values()))
            ),
            stop_leaf=lambda port, signature, **kwargs: stops.append(port),
            start_campaign=lambda *args, **kwargs: starts.append(kwargs),
        )
        restarted = ops.restart()
        assert restarted.exit_class is ExitClass.FAILED and restarted.cause == "REFUSED"
        assert restarted.exit_code == 1
        assert stops == [] and starts == []
        assert "access is UNKNOWN and forbids mutation" in restarted.detail
        assert reason in restarted.detail

    @pytest.mark.parametrize(
        "fault,reason",
        [
            pytest.param(_fault_netstat_not_executable,
                         "the TCP table (netstat) could not be run: FileNotFoundError",
                         id="netstat-not-executable"),
            pytest.param(_fault_netstat_exit,
                         "the TCP table (netstat) exited 1 (The requested operation requires elevation.)",
                         id="netstat-non-zero-exit"),
        ],
    )
    def test_the_start_entry_spawns_nothing_and_exits_one(self, monkeypatch, tmp_path, fault, reason):
        """`os start` through the bootstrap entry (`main`) and
        MainHostOperations.start: the real observe -> plan -> apply chain on
        the faulted probes; only configuration, preflight and the OS spawn
        are the test's (a passing preflight, a recording spawner)."""
        import io

        from os_organism.EC.bootstrap import __main__ as cli

        monkeypatch.setattr(probes.subprocess, "run", lambda argv, **kwargs: fault(argv))
        monkeypatch.setattr(probes.shutil, "which", lambda name: "pwsh")
        spawner = RecordingSpawner()

        def campaign(progress=None, *, facts=None, lock=None):
            preflight = passing_preflight()
            start = plan(preflight=preflight, observations=cli.observe(preflight.context, facts), facts=facts)
            return apply(start, runtime_for(tmp_path, spawner=spawner, lock=lock), facts=facts)

        out, err = io.StringIO(), io.StringIO()
        code = cli.main(["start"], stdout=out, stderr=err, campaign=campaign, open_ui=lambda: "")
        text = out.getvalue()
        assert code == cli.EXIT_FAILED, text + err.getvalue()
        assert spawner.calls == [], "a start spawned onto ports nobody observed"
        assert "FAILED(BLOCKED)" in text
        assert reason in text
