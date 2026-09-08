# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Campaign Lock Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Lock"
# FilePath: "Gepetto/EC/bootstrap/tests/test_lock.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the campaign lock (L1): acquire/release lifecycle, stale
#   detection after a crash, refusal against a live foreign holder, malformed
#   and unverifiable holders as UNKNOWN_LOCK_OWNER without reclaim, and the
#   rule that release never removes a lock that is no longer ours.
# DocID: "ec-bootstrap-test-lock-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Lock"
# DependsOn:
#   - "pip:pytest"
#   - "pip:psutil"
# ---

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys

import psutil
import pytest

from Gepetto.EC.mainhost_lifecycle.guard import (
    CampaignLock,
    GuardReason,
    HolderVerdict,
    LockHolder,
    classify_holder,
    holder_is_live,
    process_is_live,
    process_start_marker,
)
from Gepetto.EC.bootstrap.spawn import NO_WINDOW

# Win32 names, local to this helper: they are a precondition oracle here, never
# a probe. The module under test owns no such binding any more, which is what
# `test_the_temporary_ctypes_probe_is_gone` asserts.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_ACCESS_DENIED = 5


def _open_process_is_denied(pid):
    """Whether Win32 refuses this context a query handle on ``pid``.

    Asked through `ctypes` deliberately. psutil answers almost every question
    about a protected process through fallbacks that never open it -- so
    `psutil.Process(4).exe()` succeeds while `OpenProcess` on the same pid
    returns ERROR_ACCESS_DENIED. Using psutil as the precondition would have
    made the tests below skip on the very machines where the condition holds.

    A precondition, never an assertion: an elevated context legitimately has
    nothing denied, and a skip says so instead of failing.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    kernel32.CloseHandle.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if handle:
        kernel32.CloseHandle(handle)
        return False
    return ctypes.get_last_error() == _ERROR_ACCESS_DENIED


def lock(tmp_path, *, pid=1000, live=frozenset(), marker="test-marker"):
    return CampaignLock(
        tmp_path / "campaign.lock",
        pid=pid,
        is_live=lambda value: value in live,
        now=lambda: "2026-08-30T00:00:00+00:00",
        host="testhost",
        start_marker=marker,
        read_marker=lambda _pid: marker,
    )


class TestAcquireRelease:
    def test_acquire_on_a_clean_directory(self, tmp_path):
        outcome = lock(tmp_path).acquire("campaign:a")
        assert outcome.acquired
        assert outcome.holder is not None
        assert outcome.holder.run_id == "campaign:a"
        assert outcome.cleared_stale is None

    def test_acquire_writes_a_readable_holder(self, tmp_path):
        subject = lock(tmp_path)
        subject.acquire("campaign:a")
        payload = json.loads((tmp_path / "campaign.lock").read_text(encoding="utf-8"))
        assert payload["pid"] == 1000
        assert payload["run_id"] == "campaign:a"
        assert payload["host"] == "testhost"

    def test_release_removes_the_file(self, tmp_path):
        subject = lock(tmp_path)
        subject.acquire("campaign:a")
        assert subject.release() is True
        assert not (tmp_path / "campaign.lock").exists()

    def test_release_without_acquire_is_a_no_op(self, tmp_path):
        assert lock(tmp_path).release() is False

    def test_release_is_idempotent(self, tmp_path):
        subject = lock(tmp_path)
        subject.acquire("campaign:a")
        assert subject.release() is True
        assert subject.release() is False

    def test_held_tracks_the_claim(self, tmp_path):
        subject = lock(tmp_path)
        assert subject.held is None
        subject.acquire("campaign:a")
        assert subject.held is not None and subject.held.run_id == "campaign:a"
        subject.release()
        assert subject.held is None

    def test_a_released_lock_can_be_reacquired(self, tmp_path):
        first = lock(tmp_path)
        first.acquire("campaign:a")
        first.release()
        # L1: after release the next start classifies reality, never the dead
        # lock -- so the lock itself must not obstruct it.
        assert lock(tmp_path, pid=2000).acquire("campaign:b").acquired

    def test_the_parent_directory_is_created(self, tmp_path):
        subject = CampaignLock(tmp_path / "nested" / "deep" / "campaign.lock", pid=1)
        assert subject.acquire("campaign:a").acquired
        subject.release()


class TestConcurrentInvocation:
    def test_a_live_holder_refuses_the_second_campaign(self, tmp_path):
        first = lock(tmp_path, pid=1000)
        assert first.acquire("campaign:first").acquired

        second = lock(tmp_path, pid=2000, live=frozenset({1000}))
        outcome = second.acquire("campaign:second")
        assert not outcome.acquired
        assert outcome.holder is not None
        assert outcome.holder.pid == 1000
        assert "live" in outcome.detail

    def test_the_first_campaign_is_left_untouched(self, tmp_path):
        first = lock(tmp_path, pid=1000)
        first.acquire("campaign:first")
        before = (tmp_path / "campaign.lock").read_text(encoding="utf-8")

        lock(tmp_path, pid=2000, live=frozenset({1000})).acquire("campaign:second")

        # L1: the refused campaign changes nothing at all.
        assert (tmp_path / "campaign.lock").read_text(encoding="utf-8") == before
        assert first.held is not None

    def test_a_refused_campaign_cannot_release_the_holders_lock(self, tmp_path):
        lock(tmp_path, pid=1000).acquire("campaign:first")
        refused = lock(tmp_path, pid=2000, live=frozenset({1000}))
        refused.acquire("campaign:second")
        assert refused.release() is False
        assert (tmp_path / "campaign.lock").exists()

    def test_refusal_detail_names_the_holder_for_the_report(self, tmp_path):
        lock(tmp_path, pid=4242).acquire("campaign:first")
        outcome = lock(tmp_path, pid=1, live=frozenset({4242})).acquire("campaign:second")
        assert "4242" in outcome.detail
        assert "campaign:first" in outcome.detail


class TestStaleDetection:
    def test_a_dead_holder_is_cleared_and_the_lock_acquired(self, tmp_path):
        lock(tmp_path, pid=1000).acquire("campaign:crashed")
        # pid 1000 is not in `live`: the previous campaign died without release.
        outcome = lock(tmp_path, pid=2000).acquire("campaign:next")
        assert outcome.acquired
        assert outcome.cleared_stale is not None
        assert outcome.cleared_stale.pid == 1000
        assert outcome.cleared_stale.run_id == "campaign:crashed"

    def test_clearing_a_stale_lock_is_reported_not_silent(self, tmp_path):
        lock(tmp_path, pid=1000).acquire("campaign:crashed")
        outcome = lock(tmp_path, pid=2000).acquire("campaign:next")
        assert "stale" in outcome.detail

    def test_the_new_holder_owns_the_file_after_clearing(self, tmp_path):
        lock(tmp_path, pid=1000).acquire("campaign:crashed")
        lock(tmp_path, pid=2000).acquire("campaign:next")
        payload = json.loads((tmp_path / "campaign.lock").read_text(encoding="utf-8"))
        assert payload["pid"] == 2000
        assert payload["run_id"] == "campaign:next"

    def test_a_corrupt_lockfile_is_unknown_and_not_reclaimed(self, tmp_path):
        (tmp_path / "campaign.lock").write_text("{not json", encoding="utf-8")
        outcome = lock(tmp_path).acquire("campaign:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert (tmp_path / "campaign.lock").read_text(encoding="utf-8") == "{not json"

    def test_a_lockfile_missing_required_fields_is_unknown_and_not_reclaimed(
        self, tmp_path
    ):
        (tmp_path / "campaign.lock").write_text('{"host": "x"}', encoding="utf-8")
        outcome = lock(tmp_path).acquire("campaign:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert (tmp_path / "campaign.lock").exists()

    def test_an_empty_lockfile_is_unknown_and_not_reclaimed(self, tmp_path):
        (tmp_path / "campaign.lock").write_text("", encoding="utf-8")
        outcome = lock(tmp_path).acquire("campaign:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER

    def test_release_does_not_remove_a_superseded_lock(self, tmp_path):
        # We were declared stale and someone else took the scope. Removing
        # their lock would strand a live campaign.
        subject = lock(tmp_path, pid=1000)
        subject.acquire("campaign:ours")
        (tmp_path / "campaign.lock").write_text(
            json.dumps(LockHolder(2000, "campaign:theirs", "now").to_dict()),
            encoding="utf-8",
        )
        assert subject.release() is False
        assert (tmp_path / "campaign.lock").exists()


class TestHolderContract:
    def test_holder_round_trips(self):
        holder = LockHolder(7, "campaign:x", "2026-08-30T00:00:00+00:00", "h", "py")
        assert LockHolder.from_dict(holder.to_dict()) == holder

    @pytest.mark.parametrize("payload", [None, [], "text", {}, {"pid": "abc"}])
    def test_unusable_payloads_yield_no_holder(self, payload):
        assert LockHolder.from_dict(payload) is None

    def test_read_holder_on_a_missing_file(self, tmp_path):
        assert lock(tmp_path).read_holder() is None


class TestLivenessOracle:
    """A2. The probe must *query* and never signal.

    On Windows CPython maps signal 0 to `CTRL_C_EVENT`, so `os.kill(pid, 0)`
    calls `GenerateConsoleCtrlEvent` and delivers a Ctrl+C to the whole console
    process group. It does not ask whether a process exists -- it interrupts the
    caller's own toolchain. The first version of this module did exactly that
    and killed the session running its test, which is why the no-signal proof
    below is a regression test and not a style preference.

    The Windows answer is now `psutil.pid_exists`. The stdlib `ctypes` binding
    that first repaired this was declared temporary and is asserted gone below;
    the properties it had to hold are unchanged and still proved here.
    """

    def test_the_windows_probe_never_reaches_a_console_signal_api(self, monkeypatch):
        if sys.platform != "win32":
            pytest.skip("the destructive path is Windows-specific")

        calls = []

        def sentinel(*args, **kwargs):
            calls.append(args)
            raise AssertionError(
                "process_is_live called os.kill on Windows: that is "
                "GenerateConsoleCtrlEvent, which Ctrl+C's the caller's console group"
            )

        monkeypatch.setattr(os, "kill", sentinel)
        # Both a live and a dead pid, so neither branch can sneak a signal in.
        process_is_live(os.getpid())
        process_is_live(4_000_000_000)
        assert calls == []

    def test_this_process_is_live(self):
        assert process_is_live(os.getpid()) is True

    def test_a_process_that_has_exited_is_not_live(self):
        # Liveness truth, measured against a real transition rather than a
        # mocked one: spawn, wait for exit, then ask.
        handle = subprocess.Popen(
            [sys.executable, "-c", "pass"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            # No console for a process whose only job is to exit: from a
            # console-less parent this would flash a window per run.
            creationflags=NO_WINDOW,
        )
        pid = handle.pid
        assert process_is_live(pid) is True  # live while it runs
        assert handle.wait(timeout=60) == 0
        # The handle is still open here, so Windows keeps the pid reserved and
        # cannot have reused it: the False below is about exit, not about a
        # vanished record.
        assert process_is_live(pid) is False

    def test_a_non_positive_pid_is_not_live(self):
        assert process_is_live(0) is False
        assert process_is_live(-1) is False

    def test_an_implausible_pid_is_not_live(self):
        # Above the platform maximum, so it cannot collide with a real process.
        assert process_is_live(4_000_000_000) is False

    def test_the_probe_is_side_effect_free_when_repeated(self):
        # A query can be asked a hundred times; a signal cannot.
        assert all(process_is_live(os.getpid()) for _ in range(100))

    def test_a_process_we_may_not_open_is_reported_live(self):
        """Access denied means "exists, and is not ours" -- never "gone".

        This is the one direction L1 cannot afford to get wrong: reading a
        foreign campaign as dead starts a second campaign beside a running one.
        Pid 4 is the Windows kernel `System` process -- always running, and not
        openable by a standard user. The denial is asserted rather than assumed,
        so a context that *can* open it says so instead of silently proving
        nothing.
        """
        if sys.platform != "win32":
            pytest.skip("the access-denied posture is proved per platform")
        if not _open_process_is_denied(4):
            pytest.skip("this context can open pid 4; nothing is denied to prove")
        assert process_is_live(4) is True

    def test_the_posix_branch_keeps_the_inert_signal_probe(self, monkeypatch):
        """The Windows repair must not have moved POSIX semantics.

        Signal 0 really is inert there, and EPERM really does mean "exists, not
        yours". Both are provable from a Windows executor only because the
        module reads `sys.platform` per call rather than at import.
        """
        calls = []

        def fake_kill(pid, signal_number):
            calls.append((pid, signal_number))
            if pid == 777:
                raise PermissionError
            if pid == 888:
                raise ProcessLookupError

        def forbidden(*args, **kwargs):
            raise AssertionError("the POSIX branch consulted psutil")

        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(os, "kill", fake_kill)
        monkeypatch.setattr(psutil, "pid_exists", forbidden)

        assert process_is_live(123) is True  # returned without raising
        assert process_is_live(777) is True  # EPERM: exists, not ours
        assert process_is_live(888) is False  # no such process
        assert process_is_live(0) is False  # guarded before the split
        assert calls == [(123, 0), (777, 0), (888, 0)]

    def test_the_temporary_ctypes_probe_is_gone(self):
        """BL-085's stdlib Win32 binding was explicitly a stopgap.

        Named symbols rather than a grep for "ctypes": what must not survive is
        a second, hand-maintained process seam sitting beside psutil, and each
        of these names *was* that seam.
        """
        import Gepetto.EC.mainhost_lifecycle.guard as module

        for name in (
            "_WINDOWS",
            "_PROCESS_QUERY_LIMITED_INFORMATION",
            "_STILL_ACTIVE",
            "_ERROR_ACCESS_DENIED",
            "_ERROR_INVALID_PARAMETER",
            "_MAX_PID",
            "_FILETIME",
            "_kernel32",
            "_windows_process_is_live",
        ):
            assert not hasattr(module, name), f"{name} survived the promotion"
        assert "ctypes" not in vars(module)


class TestProcessInstanceMarker:
    """A3. Pid alone cannot identify a process across time."""

    def test_this_process_has_a_marker_on_windows(self):
        if sys.platform != "win32":
            pytest.skip("start markers stay a Windows-only measurement")
        assert process_start_marker(os.getpid())

    def test_the_marker_is_stable_for_one_process(self):
        if sys.platform != "win32":
            pytest.skip("start markers stay a Windows-only measurement")
        assert process_start_marker(os.getpid()) == process_start_marker(os.getpid())

    def test_a_marker_is_measurable_for_a_process_we_may_not_open(self):
        """What the psutil promotion widened, pinned so it cannot regress.

        The handle-based form had to answer "cannot tell" for every process
        this user cannot open, which downgraded those locks to a bare pid
        check. Reading the creation time through psutil measures them.
        """
        if sys.platform != "win32":
            pytest.skip("start markers stay a Windows-only measurement")
        # pid 0 is the System Idle Process: denied, but `process_start_marker`
        # refuses every non-positive pid before it ever asks the OS.
        denied = next(
            (pid for pid in psutil.pids() if pid > 0 and _open_process_is_denied(pid)),
            None,
        )
        if denied is None:
            pytest.skip("this context can open every process; nothing to prove")
        assert process_start_marker(denied)

    def test_an_unknown_pid_yields_no_marker(self):
        assert process_start_marker(4_000_000_000) == ""
        assert process_start_marker(0) == ""

    def test_a_reused_pid_is_recognised_as_stale(self, monkeypatch):
        # The failure the marker exists to prevent: the pid is alive, but it is
        # a different process than the one that wrote the lock. Both markers
        # must be measurable for that to be knowable -- see the fallback tests.
        import Gepetto.EC.mainhost_lifecycle.guard as module

        monkeypatch.setattr(module, "process_start_marker", lambda pid: "222")
        holder = LockHolder(4242, "campaign:old", "then", start_marker="111")
        assert holder_is_live(holder, lambda pid: True) is False
        assert (
            classify_holder(holder, lambda pid: True, lambda pid: "222")
            is HolderVerdict.STALE
        )

    def test_a_matching_marker_keeps_the_holder_live(self, monkeypatch):
        import Gepetto.EC.mainhost_lifecycle.guard as module

        monkeypatch.setattr(module, "process_start_marker", lambda pid: "111")
        holder = LockHolder(4242, "campaign:same", "then", start_marker="111")
        assert holder_is_live(holder, lambda pid: True) is True

    def test_a_dead_pid_is_stale_regardless_of_the_marker(self):
        holder = LockHolder(4242, "campaign:old", "then", start_marker="111")
        assert holder_is_live(holder, lambda pid: False) is False

    def test_a_holder_without_a_marker_is_unknown_when_the_pid_is_live(self):
        holder = LockHolder(4242, "campaign:old", "then")
        assert holder_is_live(holder, lambda pid: True) is False
        assert classify_holder(holder, lambda pid: True) is HolderVerdict.UNKNOWN
        assert classify_holder(holder, lambda pid: False) is HolderVerdict.STALE

    def test_an_unmeasurable_current_marker_is_unknown_not_live(self, monkeypatch):
        import Gepetto.EC.mainhost_lifecycle.guard as module

        monkeypatch.setattr(module, "process_start_marker", lambda pid: "")
        holder = LockHolder(4242, "campaign:old", "then", start_marker="111")
        assert holder_is_live(holder, lambda pid: True) is False
        assert classify_holder(holder, lambda pid: True) is HolderVerdict.UNKNOWN

    def test_an_acquired_lock_records_a_marker_on_windows(self, tmp_path):
        if sys.platform != "win32":
            pytest.skip("start markers are measured through the Win32 API")
        subject = CampaignLock(tmp_path / "campaign.lock")
        subject.acquire("campaign:a")
        try:
            payload = json.loads((tmp_path / "campaign.lock").read_text(encoding="utf-8"))
            assert payload["start_marker"]
        finally:
            subject.release()

    def test_a_pid_reused_holder_is_cleared_as_stale_by_acquire(
        self, tmp_path, monkeypatch
    ):
        # End to end: a lock whose pid is live but is a different instance must
        # not block the next campaign.
        import Gepetto.EC.mainhost_lifecycle.guard as module

        monkeypatch.setattr(module, "process_start_marker", lambda pid: "current")
        path = tmp_path / "campaign.lock"
        path.write_text(
            json.dumps(
                LockHolder(1000, "campaign:ancient", "then", start_marker="ancient").to_dict()
            ),
            encoding="utf-8",
        )
        outcome = CampaignLock(
            path, pid=2000, is_live=lambda pid: True, now=lambda: "now"
        ).acquire("campaign:new")
        assert outcome.acquired
        assert outcome.cleared_stale is not None
        assert outcome.cleared_stale.run_id == "campaign:ancient"

    def test_an_unmeasurable_current_marker_refuses_rather_than_races(self):
        # The deliberate asymmetry: when identity cannot be confirmed, a false
        # "live" costs one refused campaign, while a false "stale" would start a
        # second campaign beside a running one. L1 chooses the refusal.
        #
        # The pid is above what psutil can hand to the OS as a C long, so the
        # marker is unmeasurable by construction. A real pid here made the test pass only while the OS
        # happened not to have handed that number out, and invert when it did.
        # The precondition is asserted rather than assumed, so raising the guard
        # breaks this test with its own reason instead of silently.
        unmeasurable_pid = 0xFFFFFFFF + 1
        assert process_start_marker(unmeasurable_pid) == ""
        holder = LockHolder(
            unmeasurable_pid, "campaign:old", "then", start_marker="111"
        )
        assert holder_is_live(holder, lambda pid: True) is False
        assert (
            classify_holder(holder, lambda pid: True) is HolderVerdict.UNKNOWN
        )
