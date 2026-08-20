# ---
# Header_Standard: "V1.4"
# Title: "Run Control State Drills"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.ControlStateDrills"
# FilePath: "Gepetto/E3/tests/test_control_state_drills.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Drives tools/dev-lanes.ps1 against disposable repositories to prove the AP-5
#   control state: atomic create-new acquisition under contention, the one-active
#   invariant, archival of terminal runs, the named legacy-lock migration, D5
#   state-hash binding, the D16 abort contract, the D8 result block on every
#   terminal path, and the D6 owner check behind `recover lock`.
# DocID: "bl129-control-state-drills-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.DrillHarness"]
# DependsOn: ["pytest", "psutil"]
# ---

"""Drills for the BL-129 discriminated run control state."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from Gepetto.E3.tests.drill_harness import (
    CONTROL_STATE_ARCHIVE_DIRNAME,
    DEFAULT_BRANCH,
    DrillRepo,
    OwnerIdentity,
    build_drill_repo,
    current_owner,
    foreign_owner,
    requires_git,
    requires_powershell,
)

# D26/E2. The drill tree measures 409.7 s standalone: every case here builds a
# throwaway repository and drives tools/dev-lanes.ps1 through a real PowerShell
# child, exactly as the dev-lanes matrix does. Same production cost, same marker.
# Module-level and tree-wide, because dev.lifecycle_drill_surface binds this
# directory as one member -- a tree where only some modules carried the marker
# would be a member the substituting run executes in part and attests in whole.
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_ILLEGAL = 2

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"


# --- shared plumbing -------------------------------------------------------

def _output(result) -> str:
    return result.stdout + result.stderr


def _result_block(result) -> dict[str, str]:
    """The D8 block, parsed the way an orchestrator is supposed to parse it.

    Exactly one block per run is part of the contract, so two would be a finding
    rather than something to tolerate.
    """
    block: dict[str, str] = {}
    seen = 0
    for line in _output(result).splitlines():
        key, separator, value = line.partition("=")
        if not separator or key not in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
            continue
        if key == "RESULT":
            seen += 1
        block[key] = value.strip()
    assert seen == 1, f"expected exactly one RESULT line, saw {seen}"
    return block


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root with a clean, correctly wired target and return branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(TARGET)
    repo.git(
        repo.root, "switch", "-c", RETURN_BRANCH, "--no-track",
        f"refs/remotes/{ORIGIN_MASTER}",
    )
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _prepare(repo: DrillRepo, *, branch: str = TARGET, plan: str = "drill-plan.json"):
    return repo.run_dev_lanes(
        "prepare", "-Branch", branch,
        "-EvidencePlanPath", str(repo.base / plan),
        "-ExecutionOwner", "EX1",
    )


def _verify(repo: DrillRepo, *, bundle: str = "drill-bundle.json"):
    return repo.run_dev_lanes(
        "verify",
        "-EvidenceBundlePath", str(repo.base / bundle),
        "-ExecutionOwner", "EX1",
    )


def _state(repo: DrillRepo) -> dict | None:
    return repo.read_control_state()


def _out_of_band_commit(repo: DrillRepo, ref: str) -> str:
    """A real commit written straight onto a ref, with no worktree involved.

    That is precisely what "out of band" means here: something moved a ref the
    run had already bound to, and the run did not do it.
    """
    tree = repo.out(repo.root, "rev-parse", f"{ref}^{{tree}}")
    parent = repo.sha(ref)
    created = repo.out(
        repo.root, "commit-tree", tree, "-p", parent, "-m", "out-of-band move",
    ).strip()
    repo.git(repo.root, "update-ref", ref, created)
    return created


def _dead_pid() -> int:
    """A pid on this host that is provably not running any more."""
    finished = subprocess.Popen(
        [sys.executable, "-c", "pass"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    finished.wait(timeout=60)
    try:
        import psutil
    except ImportError:  # pragma: no cover - psutil is a harness dependency
        return finished.pid
    assert not psutil.pid_exists(finished.pid), "pid was recycled immediately"
    return finished.pid


# --- (a) acquisition ------------------------------------------------------

def test_concurrent_acquirers_produce_exactly_one_run(lane: DrillRepo) -> None:
    """D3 atomic create-new: three racing `prepare` runs, one lane.

    This is the property a rewrite cannot have. Whichever of the three wins, the
    other two must find the slot taken -- by the exclusive create itself or by
    the phase gate a moment later, both of which are refusals -- and the file
    that exists at the end must belong to the one process that reported PASS.
    """
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(
            lambda index: _prepare(lane, plan=f"drill-plan-{index}.json"), range(3),
        ))

    blocks = [_result_block(result) for result in results]
    winners = [
        block for block, result in zip(blocks, results)
        if result.returncode == EXIT_OK
    ]
    assert len(winners) == 1, [
        (block["RESULT"], block["EXIT_CODE"]) for block in blocks
    ]
    assert all(block["RESULT"] != "ERROR" for block in blocks), blocks

    state = _state(lane)
    assert state is not None
    assert state["run_id"] == winners[0]["RUN_ID"]
    assert state["operation_kind"] == "integrate"
    assert state["phase"] == "INTEGRATING"


def test_a_second_run_cannot_start_while_one_is_active(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)

    again = _prepare(lane, plan="drill-plan-2.json")

    assert again.returncode == EXIT_ILLEGAL, _output(again)
    assert "illegal phase" in _output(again)
    assert _state(lane) == before


def test_the_common_block_is_exactly_the_declared_shape(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    state = _state(lane)
    assert state is not None

    assert set(state) == {
        "schema_version", "run_id", "operation_kind", "phase", "owner",
        "state_hashes", "timestamps", "integrate",
    }
    assert set(state["owner"]) == {"pid", "host", "process_start_time"}
    assert set(state["state_hashes"]) == {
        "head", "target_tip", "return_tip", "origin_master", "index_state",
    }
    # The discriminated half hangs off the kind's own key, so a later kind adds
    # a sibling instead of reshaping anything above it. AP-8 added the four fields
    # the orchestration needs; `prepare` writes them too (as null/'prepare'), so
    # the shape does not depend on which entry point opened the run.
    assert set(state["integrate"]) == {
        "lane", "branch", "return_branch", "candidate", "plan", "policy", "batches",
        "entry", "execution_owner", "payload_root", "bundle",
    }
    assert state["integrate"]["entry"] == "prepare"
    assert state["integrate"]["bundle"] is None
    assert state["owner"]["host"] == current_owner().host
    assert state["state_hashes"]["index_state"] == "MERGING"


def test_the_run_state_lives_in_the_git_common_dir_and_the_payload_does_not(
    lane: DrillRepo,
) -> None:
    """Only control data goes into the git dir; the payload goes to -OutputRoot."""
    root = lane.base / "payload-root"
    result = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET, "-OutputRoot", str(root), "-ExecutionOwner", "EX1",
    )
    assert result.returncode == EXIT_OK, _output(result)

    state = _state(lane)
    assert state is not None
    plan_path = Path(state["integrate"]["plan"]["path"])
    assert plan_path.is_file()
    assert root in plan_path.parents
    assert lane.root not in plan_path.parents
    assert [entry.name for entry in lane.common_dir.glob("gepetto-*")] == [
        "gepetto-run-state.json"
    ]


def test_a_plan_inside_the_worktree_is_refused(lane: DrillRepo) -> None:
    """_external_output: evidence never lands inside the tree it attests to."""
    result = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET,
        "-EvidencePlanPath", str(lane.root / "inside-plan.json"),
        "-ExecutionOwner", "EX1",
    )

    assert result.returncode == EXIT_ILLEGAL, _output(result)
    assert "must be outside the source worktree" in _output(result)
    assert _state(lane) is None


def test_a_terminal_run_is_archived_out_of_the_active_slot(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    run_id = _state(lane)["run_id"]

    aborted = lane.run_dev_lanes("abort")

    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert _state(lane) is None
    archive = lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME
    closed = [json.loads(path.read_text(encoding="utf-8")) for path in archive.iterdir()]
    assert [(entry["run_id"], entry["phase"]) for entry in closed] == [(run_id, "ABORTED")]


# --- (b) the pre-BL-129 lock ----------------------------------------------

@pytest.mark.parametrize("command", ["prepare", "abort", "verify"])
def test_a_legacy_lock_is_never_silently_ignored(lane: DrillRepo, command: str) -> None:
    legacy = lane.write_legacy_lock(branch=TARGET, return_branch=RETURN_BRANCH)
    before = lane.snapshot_refs()

    if command == "prepare":
        result = _prepare(lane)
    elif command == "verify":
        result = _verify(lane)
    else:
        result = lane.run_dev_lanes(command)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "legacy integration lock present" in text
    assert "recover lock" in text
    assert legacy.is_file(), "a refusal must not consume the lock it refused over"
    assert _state(lane) is None
    assert lane.snapshot_refs() == before


def test_recover_lock_migrates_a_legacy_lock_and_names_what_it_re_derived(
    lane: DrillRepo,
) -> None:
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    legacy = lane.write_legacy_lock(
        branch=TARGET, return_branch=RETURN_BRANCH, phase="INTEGRATING",
    )

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert not legacy.exists()
    assert (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).is_dir()
    # D5: what the legacy file never recorded is re-derived, and SAID, not adopted.
    assert "RE-DERIVED from live Git" in text
    for field in ("HEAD", "TARGET_TIP", "RETURN_TIP", "ORIGIN_MASTER", "INDEX_STATE"):
        assert f"MIGRATED_{field}:" in text

    state = _state(lane)
    assert state is not None
    assert state["operation_kind"] == "integrate"
    assert state["phase"] == "INTEGRATING"
    assert state["integrate"]["branch"] == TARGET
    assert state["integrate"]["return_branch"] == RETURN_BRANCH
    assert state["state_hashes"]["return_tip"] == lane.sha(f"refs/heads/{RETURN_BRANCH}")


def test_a_legacy_lock_beside_an_active_run_is_refused_not_merged(
    lane: DrillRepo,
) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)
    lane.write_legacy_lock(branch=TARGET, return_branch=RETURN_BRANCH)

    result = lane.run_dev_lanes("recover", "lock", "-Apply")

    assert result.returncode == EXIT_BLOCKED, _output(result)
    assert "Two runs cannot be active" in _output(result)
    assert _state(lane) == before


# --- (c) D5 state-hash binding --------------------------------------------

@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("target", f"refs/heads/{TARGET} moved since the run recorded it"),
        ("head", "HEAD moved since the run recorded it"),
    ],
)
def test_out_of_band_movement_blocks_the_continuing_step(
    lane: DrillRepo, ref: str, expected: str
) -> None:
    """The exit from a diverged state is `abort` or `recover`, never adoption."""
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)

    if ref == "target":
        _out_of_band_commit(lane, f"refs/heads/{TARGET}")
    else:
        # The master guard legitimately refuses this commit; disabling hooks for
        # this one call is what makes it OUT of band rather than part of the run.
        lane.git(
            lane.root, "-c", "core.hooksPath=no-such-hooks", "commit", "--no-edit",
        )

    result = _verify(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken" in text
    assert expected in text
    assert "never adopted" in text
    # The run is untouched apart from the timestamp-free comparison it just did.
    assert _state(lane) == before


def test_a_binding_that_holds_lets_the_step_continue(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK

    result = _verify(lane)
    text = _output(result)

    assert "state-hash binding holds" in text
    # The bundle is deliberately absent: this drill is about the binding, and the
    # run must reach evidence validation to prove the binding did not stop it.
    assert "T3 evidence bundle not found" in text
    assert result.returncode == EXIT_BLOCKED
    assert _state(lane)["phase"] == "INTEGRATING"


# --- (d) D16 abort --------------------------------------------------------

def test_abort_mid_merge_leaves_a_proven_clean_worktree_at_the_pre_run_sha(
    lane: DrillRepo,
) -> None:
    pre_run = lane.sha(f"refs/heads/{RETURN_BRANCH}")
    assert _prepare(lane).returncode == EXIT_OK
    assert _state(lane)["state_hashes"]["return_tip"] == pre_run
    assert (lane.common_dir / "MERGE_HEAD").is_file(), "the drill needs a real open merge"

    result = lane.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "merge aborted" in text
    assert f"return branch verified at pre-run SHA {pre_run}" in text
    assert not (lane.common_dir / "MERGE_HEAD").exists()
    assert lane.checked_out == RETURN_BRANCH
    assert lane.sha(f"refs/heads/{RETURN_BRANCH}") == pre_run
    assert lane.out(lane.root, "status", "--porcelain") == ""
    assert _state(lane) is None


def test_abort_that_cannot_prove_the_restore_blocks_and_keeps_the_run(
    lane: DrillRepo,
) -> None:
    """Abort is not journal deletion. Without the proof it is only a claim, and a
    claim must not be allowed to close the run that would let anyone check it."""
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)
    moved = _out_of_band_commit(lane, f"refs/heads/{RETURN_BRANCH}")

    result = lane.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "abort could not PROVE the pre-run state was restored" in text
    assert moved in text
    assert before["state_hashes"]["return_tip"] in text
    assert "Control state retained for recovery" in text
    assert _state(lane) == before
    assert not (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).exists()


# --- (e) D8 result contract ------------------------------------------------

def test_every_terminal_path_of_prepare_and_abort_emits_the_block(
    lane: DrillRepo,
) -> None:
    """PASS, BLOCKED and ERROR, on the two commands the WO names.

    The ERROR case is what the block exists for: before D8 an unexpected
    exception and a refusal were both exit 1, and the last thing on screen was a
    stack trace nobody could parse. The exit code is deliberately unchanged --
    RESULT is the field that separates them.
    """
    idle = lane.run_dev_lanes("abort")
    assert _result_block(idle) == {
        "RESULT": "BLOCKED", "EXIT_CODE": str(EXIT_ILLEGAL),
        "RUN_ID": _result_block(idle)["RUN_ID"], "RECEIPT_PATH": "",
    }
    assert _result_block(idle)["RUN_ID"].startswith("run:")

    prepared = _prepare(lane)
    passing = _result_block(prepared)
    assert prepared.returncode == EXIT_OK, _output(prepared)
    assert passing["RESULT"] == "PASS"
    assert passing["EXIT_CODE"] == str(EXIT_OK)
    assert passing["RECEIPT_PATH"] == ""
    # Once a run exists the block names the RUN, not the invocation: correlating
    # the operator's several commands into one run is the whole point.
    assert passing["RUN_ID"] == _state(lane)["run_id"]

    blocked = _prepare(lane, plan="drill-plan-2.json")
    assert _result_block(blocked)["RESULT"] == "BLOCKED"
    assert _result_block(blocked)["EXIT_CODE"] == str(EXIT_ILLEGAL)

    # An unexpected filesystem condition on the archive path: nothing the tool
    # tests for, which is exactly why it must still be reported as a result.
    (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).write_text("not a dir", encoding="utf-8")
    crashed = lane.run_dev_lanes("abort")
    block = _result_block(crashed)
    assert block["RESULT"] == "ERROR", _output(crashed)
    assert block["EXIT_CODE"] == str(EXIT_BLOCKED)
    assert block["RUN_ID"] == _state(lane)["run_id"]
    assert "unexpected controller failure" in _output(crashed)


def test_a_stateless_command_still_carries_a_correlatable_run_id(
    lane: DrillRepo,
) -> None:
    first = _result_block(lane.run_dev_lanes("status"))
    second = _result_block(lane.run_dev_lanes("status"))

    assert first["RESULT"] == "PASS"
    assert first["RUN_ID"].startswith("run:")
    assert first["RUN_ID"] != second["RUN_ID"], "a minted id identifies the invocation"


# --- (f) D6 recover lock ---------------------------------------------------

def _idle_state(repo: DrillRepo, owner: OwnerIdentity, **kwargs):
    return repo.write_integrate_state(
        branch=TARGET, return_branch=RETURN_BRANCH, owner=owner, **kwargs
    )


def test_recover_refuses_while_the_recorded_owner_is_running(lane: DrillRepo) -> None:
    _idle_state(lane, current_owner())

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "the recorded owner is still running" in text
    assert "as recorded" in text


def test_a_recycled_pid_is_not_the_owner(lane: DrillRepo) -> None:
    """The false positive D6 exists to refuse.

    The recorded pid IS running -- it is this very process -- so a check that
    stopped at the pid would report the owner alive and refuse recovery forever.
    The start time is what proves the recorded process is gone.
    """
    mine = current_owner()
    recycled = OwnerIdentity(mine.pid, mine.host, "2020-01-01T00:00:00.000Z")
    _idle_state(lane, recycled)

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "its pid was reused" in text
    assert "owner proven gone" in text
    assert _state(lane)["owner"]["pid"] != mine.pid


def test_a_dead_owner_hands_the_lock_over(lane: DrillRepo) -> None:
    mine = current_owner()
    _idle_state(lane, OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time))

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "owner proven gone" in text
    # Windows may hand the pid to another process between the fixture proving it
    # dead and the controller looking: under a parallel gate this tree spawns
    # hundreds of short-lived processes. When that happens D6 proves the same
    # thing through the start time instead, which is the branch the recycled-pid
    # case above pins deliberately. Either proof satisfies this drill's claim --
    # the recorded owner is gone -- and neither of them is elapsed time.
    assert ("is not running" in text) or ("its pid was reused" in text), text


@pytest.mark.parametrize(
    ("owner_factory", "expected"),
    [
        (lambda: foreign_owner(), "liveness is not inspectable from"),
        (
            lambda: OwnerIdentity(current_owner().pid, current_owner().host, "whenever"),
            "is unreadable, so pid",
        ),
    ],
    ids=["foreign-host", "unreadable-start-time"],
)
def test_an_unprovable_owner_is_a_refusal_not_a_default(
    lane: DrillRepo, owner_factory, expected: str
) -> None:
    _idle_state(lane, owner_factory())

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "cannot be PROVEN gone" in text
    assert expected in text
    assert "Elapsed time is never evidence here" in text


def test_a_dead_owner_with_unexpected_git_residue_is_still_refused(
    lane: DrillRepo,
) -> None:
    """The owner check is half the proof; the repository is the other half."""
    mine = current_owner()
    _idle_state(
        lane,
        OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
        hash_overrides={"index_state": "MERGING"},
    )

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "live merge/index state 'CLEAN' is not the 'MERGING'" in text
    assert "never adopted" in text
