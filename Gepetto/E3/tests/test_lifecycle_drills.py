# ---
# Header_Standard: "V1.4"
# Title: "Lane Lifecycle Guard Drills"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.LifecycleDrills"
# FilePath: "Gepetto/E3/tests/test_lifecycle_drills.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Drives tools/dev-lanes.ps1 against disposable repositories to prove the D14
#   target-integrity gate, the post-fetch dependency-surface base, and the D12
#   hook self-test mode -- including that every blocked run mutates nothing.
# DocID: "bl129-lifecycle-drills-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.DrillHarness"]
# DependsOn: ["pytest"]
# ---

"""Drills for the BL-129 mutation-free guard additions."""

from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.E3.tests.drill_harness import (
    DEFAULT_BRANCH,
    HOOKS_PATH,
    DrillRepo,
    Upstream,
    build_drill_repo,
    requires_git,
    requires_powershell,
)

pytestmark = [requires_git, requires_powershell]

EXIT_OK = 0
EXIT_BLOCKED = 1

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"


def _output(result) -> str:
    return result.stdout + result.stderr


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root with a clean, correctly wired target and return branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(TARGET)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _prepare(repo: DrillRepo, *, branch: str = TARGET):
    return repo.run_dev_lanes(
        "prepare", "-Branch", branch,
        "-EvidencePlanPath", str(repo.base / "drill-plan.json"),
        "-ExecutionOwner", "EX1",
    )


def _snapshot(repo: DrillRepo) -> dict[str, str]:
    """Baseline taken past the fetch prepare performs itself (dev-lanes.ps1:623).

    The fetch is a declared mutation of `prepare` and precedes the gate; taking the
    baseline after it is what makes the comparison a statement about the gate.
    """
    repo.fetch()
    return repo.snapshot_refs()


def _assert_no_mutation(repo: DrillRepo, before: dict[str, str]) -> None:
    """A blocked guard run must leave every ref, HEAD and the worktree untouched."""
    after = repo.snapshot_refs()
    assert after == before, {
        key: (before.get(key), after.get(key))
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    }


# --- (a) stale target -----------------------------------------------------

def test_stale_target_blocks_naming_the_target_and_the_sync_command(lane: DrillRepo) -> None:
    lane.advance_origin(DEFAULT_BRANCH, commits=2)
    # The return branch must stay fresh, or return-branch freshness -- which runs
    # after the gate -- would be the thing under test instead.
    lane.git(lane.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", RETURN_BRANCH)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' does not contain {ORIGIN_MASTER} "
        f"(2 commit(s) missing) - SYNC REQUIRED"
    ) in text
    assert f"Operator command (master.md 2.10.6, in the worktree holding '{TARGET}'):" in text
    assert (
        f"git fetch origin ; git merge --no-ff --no-commit {ORIGIN_MASTER} ; "
        "git commit --no-edit ; git push"
    ) in text
    _assert_no_mutation(lane, before)


# --- (b) behind own upstream ----------------------------------------------

def test_target_behind_its_own_upstream_blocks(lane: DrillRepo) -> None:
    lane.advance_origin(TARGET, commits=2)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' is not level with 'origin/{TARGET}' (ahead 0, behind 2)"
    ) in text
    assert f"Operator command: git -C {lane.root} fetch origin {TARGET}:{TARGET}" in text
    _assert_no_mutation(lane, before)


# --- (c) wrong upstream ---------------------------------------------------

def test_target_tracking_origin_master_blocks(tmp_path: Path) -> None:
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    # No own commit: the pre-existing preflight check counts commits ahead of the
    # upstream, so a lane that is also ahead would block before the gate is reached.
    repo.lane_branch(TARGET, upstream=Upstream.MASTER, commits=0)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    before = _snapshot(repo)

    result = _prepare(repo)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' tracks '{ORIGIN_MASTER}'; expected 'origin/{TARGET}'"
    ) in text
    assert (
        f"Operator command: git -C {repo.root} branch "
        f"--set-upstream-to=origin/{TARGET} {TARGET}"
    ) in text
    _assert_no_mutation(repo, before)


# --- (d) unresolvable target ----------------------------------------------

def test_unresolvable_target_blocks_with_its_own_cause(lane: DrillRepo) -> None:
    before = _snapshot(lane)

    result = _prepare(lane, branch="Lane1_Feature_BL000_Absent")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        "[BLOCK] target branch 'Lane1_Feature_BL000_Absent' does not resolve to a local branch"
    ) in text
    # The old text sent the operator at the upstream instead of the missing branch.
    assert "has no upstream" not in text
    _assert_no_mutation(lane, before)


# --- (e) clean target passes ----------------------------------------------

def test_clean_target_passes_the_gate_and_control_moves_on(lane: DrillRepo) -> None:
    result = _prepare(lane)
    text = _output(result)

    assert f"[*] target integrity ({TARGET})" in text
    assert f"[OK] target upstream: origin/{TARGET}" in text
    assert f"[OK] target level with origin/{TARGET} (ahead 0, behind 0)" in text
    assert f"[OK] target contains {ORIGIN_MASTER}" in text
    assert "[BLOCK] target" not in text
    # Proof that control left the gate: the next step is return-branch freshness.
    assert f"[*] classify return branch against {ORIGIN_MASTER}" in text


# --- (f) dependency surface no longer decided on a stale local master ------

def _stale_local_master_with_dependency_move(repo: DrillRepo) -> None:
    """origin/master gains a dependency-contract commit; local master stays behind."""
    side = repo._ensure_side()
    repo.git(side, "switch", "-C", DEFAULT_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    (side / "pyproject.toml").write_text(
        '[project]\nname = "drill-lane-root"\nversion = "0"\ndependencies = ["packaging"]\n',
        encoding="utf-8",
    )
    repo.git(side, "add", "-A")
    repo.git(side, "commit", "-m", "master moves a dependency contract",
             env_extra={"GIT_AUTHOR_DATE": "1767300000 +0000",
                        "GIT_COMMITTER_DATE": "1767300000 +0000"})
    repo.git(side, "push", "origin", DEFAULT_BRANCH)
    repo.fetch()


def test_dependency_moved_by_master_is_not_charged_to_the_target(lane: DrillRepo) -> None:
    _stale_local_master_with_dependency_move(lane)
    # The lane syncs, so it carries master's dependency commit but authored none.
    lane.git(lane.root, "switch", TARGET)
    lane.git(lane.root, "merge", "--no-ff", "--no-edit", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", TARGET)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    lane.git(lane.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", RETURN_BRANCH)

    # The discriminator: the retired base still attributes the file to the lane.
    stale = lane.out(lane.root, "diff", "--name-only", f"{DEFAULT_BRANCH}..{TARGET}")
    assert "pyproject.toml" in stale.splitlines()

    result = lane.run_dev_lanes("preflight", "-Branch", TARGET)
    text = _output(result)

    assert f"[OK] dependency surface CLEAN ({ORIGIN_MASTER}..{TARGET})" in text
    assert "UNDECLARED_DEPENDENCY_MAINTENANCE" not in text
    assert result.returncode == EXIT_OK, text


def test_target_authored_dependency_change_is_still_detected(lane: DrillRepo) -> None:
    _stale_local_master_with_dependency_move(lane)
    lane.git(lane.root, "switch", TARGET)
    lane.write("pyproject.toml", '[project]\nname = "drill-lane-root"\nversion = "0.0.1"\n')
    lane.commit("target edits its own dependency contract")
    lane.git(lane.root, "push", "origin", TARGET)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] UNDECLARED_DEPENDENCY_MAINTENANCE on {ORIGIN_MASTER}..{TARGET} "
        "(use a Lane<n>_Maintenance_... branch)"
    ) in text
    _assert_no_mutation(lane, before)


# --- (g) hook self-test writes nothing ------------------------------------

def test_hook_self_test_writes_no_audit_log_on_master_with_break_glass(lane: DrillRepo) -> None:
    audit = lane.common_dir / "gepetto-master-guard.audit.log"
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    assert not audit.exists()

    result = lane.run_dev_lanes(
        "preflight", "-Branch", TARGET,
        env_extra={
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "drill",
        },
    )
    text = _output(result)

    assert "[OK] master guards active (.githooks, self-test mode)" in text
    assert not audit.exists(), audit.read_text(encoding="utf-8", errors="replace")


def test_the_same_conditions_do_write_when_the_hook_runs_for_real(lane: DrillRepo) -> None:
    """Non-vacuity: without the self-test marker the audit path is genuinely live."""
    audit = lane.common_dir / "gepetto-master-guard.audit.log"
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    lane.write("audited.txt", "audited\n")
    lane.git(lane.root, "add", "-A")

    committed = lane.git(
        lane.root, "commit", "-m", "break-glass commit on master", check=False,
        env_extra={
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "drill non-vacuity",
            "GIT_AUTHOR_DATE": "1767400000 +0000",
            "GIT_COMMITTER_DATE": "1767400000 +0000",
        },
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr
    assert audit.is_file()
    assert "hook=prepare-commit-msg" in audit.read_text(encoding="utf-8")


# --- (h) real enforcement still fires -------------------------------------

def test_direct_master_commit_is_still_blocked_by_the_real_hook(lane: DrillRepo) -> None:
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    tip = lane.sha(DEFAULT_BRANCH)
    lane.write("forbidden.txt", "direct commit\n")
    lane.git(lane.root, "add", "-A")

    blocked = lane.git(lane.root, "commit", "-m", "direct master commit", check=False)
    text = blocked.stdout + blocked.stderr

    assert blocked.returncode != 0, text
    assert "BLOCK: direct master commit; only the prepared merge source is allowed" in text
    assert lane.sha(DEFAULT_BRANCH) == tip


def test_hook_self_test_mode_is_wired_into_both_hooks(lane: DrillRepo) -> None:
    for name in ("prepare-commit-msg", "pre-push"):
        source = (lane.root / HOOKS_PATH / name).read_text(encoding="utf-8")
        assert 'if [ "${GEPETTO_HOOK_SELFTEST:-}" = 1 ]; then' in source
        # The marker must be reported before any policy branch or audit write.
        marker = source.index("GEPETTO_HOOK_SELFTEST ok")
        assert marker < source.index("audit_break_glass()")
