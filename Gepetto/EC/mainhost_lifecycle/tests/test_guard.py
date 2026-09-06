# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Guard Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.Guard"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_guard.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Single mutation guard: live BUSY, stale PID reclaim, PID-reuse reclaim,
#   malformed/unverifiable UNKNOWN_LOCK_OWNER with no reclaim, and the claim
#   carrying operation identity, verb, scope, pid and creation marker.
# DocID: "ec-mainhost-lifecycle-test-guard-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Guard"]
# DependsOn: ["pip:pytest"]
# ---

from __future__ import annotations

import json

import pytest

from Gepetto.EC.bootstrap.facts import managed_identities
from Gepetto.EC.bootstrap.lock import CampaignLock as BootstrapCampaignLock
from Gepetto.EC.bootstrap.lock import LOCK_FILENAME as BOOTSTRAP_LOCK_FILENAME
from Gepetto.EC.mainhost_lifecycle.guard import (
    LOCK_FILENAME,
    CampaignLock,
    GuardReason,
    HolderVerdict,
    LifecycleGuard,
    LockHolder,
    classify_holder,
    process_start_marker,
)


def guard(
    tmp_path,
    *,
    pid=1000,
    live=frozenset(),
    marker="held-marker",
    current_marker=None,
):
    current = marker if current_marker is None else current_marker
    return LifecycleGuard(
        tmp_path / LOCK_FILENAME,
        pid=pid,
        is_live=lambda value: value in live,
        now=lambda: "2026-09-06T00:00:00+00:00",
        host="testhost",
        start_marker=marker,
        read_marker=lambda _pid: current,
    )


class TestSingleGuardPath:
    def test_the_lock_filename_is_unchanged(self):
        assert LOCK_FILENAME == "bootstrap-campaign.lock"
        assert BOOTSTRAP_LOCK_FILENAME == LOCK_FILENAME

    def test_bootstrap_campaign_lock_is_the_lifecycle_guard(self):
        assert BootstrapCampaignLock is LifecycleGuard
        assert CampaignLock is LifecycleGuard


class TestClaimShape:
    def test_acquire_records_operation_verb_scope_pid_and_marker(self, tmp_path):
        scope = managed_identities()
        outcome = guard(tmp_path).acquire(
            "op:1", verb="START", scope=scope
        )
        assert outcome.acquired
        payload = json.loads((tmp_path / LOCK_FILENAME).read_text(encoding="utf-8"))
        assert payload["run_id"] == "op:1"
        assert payload["verb"] == "START"
        assert payload["scope"] == list(scope)
        assert payload["pid"] == 1000
        assert payload["start_marker"] == "held-marker"

    def test_holder_round_trips_the_claim(self):
        holder = LockHolder(
            7, "op:x", "2026-09-06T00:00:00+00:00", "h", "py", "m1", "STOP", ("access",)
        )
        assert LockHolder.from_dict(holder.to_dict()) == holder
        assert holder.operation_id == "op:x"

    @pytest.mark.parametrize("payload", [None, [], "text", {}, {"pid": "abc"}])
    def test_unusable_payloads_yield_no_holder(self, payload):
        assert LockHolder.from_dict(payload) is None

    def test_a_legacy_start_holder_without_verb_still_parses(self):
        holder = LockHolder.from_dict(
            {"pid": 1, "run_id": "campaign:old", "start_marker": "m"}
        )
        assert holder is not None
        assert holder.verb == "START"
        assert holder.scope == ()


class TestAcquireRelease:
    def test_acquire_on_a_clean_directory(self, tmp_path):
        outcome = guard(tmp_path).acquire("op:a")
        assert outcome.acquired
        assert outcome.reason is GuardReason.ACQUIRED
        assert not outcome.reclaimed
        assert outcome.holder is not None
        assert outcome.cleared_stale is None

    def test_release_removes_the_file(self, tmp_path):
        subject = guard(tmp_path)
        subject.acquire("op:a")
        assert subject.release() is True
        assert not (tmp_path / LOCK_FILENAME).exists()

    def test_release_without_acquire_is_a_no_op(self, tmp_path):
        assert guard(tmp_path).release() is False

    def test_a_released_lock_can_be_reacquired(self, tmp_path):
        first = guard(tmp_path)
        first.acquire("op:a")
        first.release()
        assert guard(tmp_path, pid=2000).acquire("op:b").acquired


class TestLiveHolder:
    def test_a_live_matching_holder_is_busy(self, tmp_path):
        assert guard(tmp_path, pid=1000).acquire("op:first").acquired
        outcome = guard(tmp_path, pid=2000, live=frozenset({1000})).acquire("op:second")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.BUSY
        assert outcome.holder is not None
        assert outcome.holder.pid == 1000
        assert "live" in outcome.detail

    def test_a_busy_acquire_leaves_the_holder_untouched(self, tmp_path):
        first = guard(tmp_path, pid=1000)
        first.acquire("op:first")
        before = (tmp_path / LOCK_FILENAME).read_text(encoding="utf-8")
        guard(tmp_path, pid=2000, live=frozenset({1000})).acquire("op:second")
        assert (tmp_path / LOCK_FILENAME).read_text(encoding="utf-8") == before

    def test_a_refused_caller_cannot_release_the_holders_lock(self, tmp_path):
        guard(tmp_path, pid=1000).acquire("op:first")
        refused = guard(tmp_path, pid=2000, live=frozenset({1000}))
        refused.acquire("op:second")
        assert refused.release() is False
        assert (tmp_path / LOCK_FILENAME).exists()


class TestStaleReclaim:
    def test_a_dead_holder_is_reclaimed(self, tmp_path):
        guard(tmp_path, pid=1000).acquire("op:crashed")
        outcome = guard(tmp_path, pid=2000).acquire("op:next")
        assert outcome.acquired
        assert outcome.reason is GuardReason.RECLAIMED
        assert outcome.reclaimed
        assert outcome.cleared_stale is not None
        assert outcome.cleared_stale.pid == 1000

    def test_reclaim_is_reported_not_silent(self, tmp_path):
        guard(tmp_path, pid=1000).acquire("op:crashed")
        outcome = guard(tmp_path, pid=2000).acquire("op:next")
        assert "stale" in outcome.detail

    def test_the_new_holder_owns_the_file_after_reclaim(self, tmp_path):
        guard(tmp_path, pid=1000).acquire("op:crashed")
        guard(tmp_path, pid=2000).acquire("op:next")
        payload = json.loads((tmp_path / LOCK_FILENAME).read_text(encoding="utf-8"))
        assert payload["pid"] == 2000
        assert payload["run_id"] == "op:next"


class TestPidReuse:
    def test_a_live_pid_with_a_mismatched_marker_is_reclaimed(self, tmp_path):
        path = tmp_path / LOCK_FILENAME
        path.write_text(
            json.dumps(
                LockHolder(
                    1000, "op:ancient", "then", start_marker="ancient"
                ).to_dict()
            ),
            encoding="utf-8",
        )
        outcome = LifecycleGuard(
            path,
            pid=2000,
            is_live=lambda pid: True,
            now=lambda: "now",
            start_marker="current",
            read_marker=lambda pid: "current",
        ).acquire("op:new")
        assert outcome.acquired
        assert outcome.reason is GuardReason.RECLAIMED
        assert outcome.cleared_stale is not None
        assert outcome.cleared_stale.run_id == "op:ancient"

    def test_classify_mismatch_is_stale_not_unknown(self):
        holder = LockHolder(4242, "op:old", "then", start_marker="111")
        assert (
            classify_holder(holder, lambda pid: True, lambda pid: "222")
            is HolderVerdict.STALE
        )

    def test_classify_matching_marker_is_live(self):
        holder = LockHolder(4242, "op:same", "then", start_marker="111")
        assert (
            classify_holder(holder, lambda pid: True, lambda pid: "111")
            is HolderVerdict.LIVE
        )

    def test_a_dead_pid_is_stale_regardless_of_the_marker(self):
        holder = LockHolder(4242, "op:old", "then", start_marker="111")
        assert (
            classify_holder(holder, lambda pid: False, lambda pid: "111")
            is HolderVerdict.STALE
        )


class TestUnknownLockOwner:
    def test_a_corrupt_lockfile_is_not_reclaimed(self, tmp_path):
        (tmp_path / LOCK_FILENAME).write_text("{not json", encoding="utf-8")
        outcome = guard(tmp_path).acquire("op:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert "UNKNOWN_LOCK_OWNER" in outcome.detail
        assert (tmp_path / LOCK_FILENAME).read_text(encoding="utf-8") == "{not json"

    def test_a_lockfile_missing_required_fields_is_not_reclaimed(self, tmp_path):
        (tmp_path / LOCK_FILENAME).write_text('{"host": "x"}', encoding="utf-8")
        outcome = guard(tmp_path).acquire("op:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert (tmp_path / LOCK_FILENAME).exists()

    def test_an_empty_lockfile_is_not_reclaimed(self, tmp_path):
        (tmp_path / LOCK_FILENAME).write_text("", encoding="utf-8")
        outcome = guard(tmp_path).acquire("op:a")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER

    def test_a_live_holder_without_a_marker_is_unknown(self, tmp_path):
        path = tmp_path / LOCK_FILENAME
        path.write_text(
            json.dumps(LockHolder(1000, "op:old", "then").to_dict()),
            encoding="utf-8",
        )
        outcome = LifecycleGuard(
            path, pid=2000, is_live=lambda pid: True, start_marker="m"
        ).acquire("op:new")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "op:old"

    def test_an_unmeasurable_current_marker_is_unknown(self, tmp_path):
        path = tmp_path / LOCK_FILENAME
        path.write_text(
            json.dumps(
                LockHolder(1000, "op:old", "then", start_marker="111").to_dict()
            ),
            encoding="utf-8",
        )
        outcome = LifecycleGuard(
            path,
            pid=2000,
            is_live=lambda pid: True,
            start_marker="m",
            read_marker=lambda pid: "",
        ).acquire("op:new")
        assert not outcome.acquired
        assert outcome.reason is GuardReason.UNKNOWN_LOCK_OWNER
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "op:old"

    def test_classify_missing_marker_on_a_live_pid_is_unknown(self):
        holder = LockHolder(4242, "op:old", "then")
        assert (
            classify_holder(holder, lambda pid: True, lambda pid: "now")
            is HolderVerdict.UNKNOWN
        )

    def test_classify_unmeasurable_current_marker_is_unknown(self):
        holder = LockHolder(4242, "op:old", "then", start_marker="111")
        assert (
            classify_holder(holder, lambda pid: True, lambda pid: "")
            is HolderVerdict.UNKNOWN
        )


class TestWindowsMarker:
    def test_this_process_has_a_marker_on_windows(self):
        import os
        import sys

        if sys.platform != "win32":
            pytest.skip("start markers stay a Windows-only measurement")
        assert process_start_marker(os.getpid())
