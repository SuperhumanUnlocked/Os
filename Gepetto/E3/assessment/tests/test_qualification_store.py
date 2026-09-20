# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Qualification Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentQualificationStoreTests"
# FilePath: "Gepetto/E3/assessment/tests/test_qualification_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Append-only store, purge invariant, scratch GC and ledger rendering tests."
# DocID: "bl134-assessment-qualification-store-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentQualificationStore"]
# DependsOn: ["pip:pytest"]
# ---

"""Append-only store, purge invariant, scratch GC and ledger rendering tests."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.E3.assessment import qualification_store as store
from Gepetto.E3.assessment.qualification_store import (
    PURGE_NOT_APPLICABLE,
    PURGE_PURGED,
    PURGE_RETAINED,
    RUN_STATE_ABORTED,
    RUN_STATE_COMPLETED,
    RUN_STATE_IN_PROGRESS,
    RUN_STATE_OPERATOR_ENTERED,
    RUN_STATE_RETIRED,
    QualificationStoreError,
    active_records,
    append_operator_legacy_entry,
    append_record,
    collect_run_scratch,
    create_qualification_record,
    next_revision,
    operator_legacy_record,
    read_records,
    render_model_ledger,
    subject_history,
    write_model_ledger,
)
from Gepetto.E3.assessment.records import (
    CANDIDATE_READINESS_CRITERIA,
    AdoptionRuling,
    ContractError,
    DimensionOutcome,
    QualificationRecord,
    RejectionCause,
    Tier,
    Verdict,
)

# Aliased on import: pytest tries to COLLECT any module-level name starting with
# `Test`, and `TestDepth`/`TestDepthDecision` are contracts, not test classes.
# The alias keeps them out of collection without touching records.py.
from Gepetto.E3.assessment.records import TestDepth as DepthLevel
from Gepetto.E3.assessment.records import TestDepthDecision as DepthDecision

SUBJECT = "sha256:" + "1" * 64
OTHER_SUBJECT = "sha256:" + "2" * 64
REPORT = "D:/Gepetto_PM/BL-134_Evidence/experience-report.md"
# The wrapper mints `run:<hex>`; the scratch directory is the hex part alone.
RUN_ID = "run:abc123def4567890"
SCRATCH_DIR = "abc123def4567890"


def outcome(**overrides) -> DimensionOutcome:
    values = {
        "dimension": "capability_quality",
        "output_mode": "free",
        "verdict": Verdict.PASS,
        "metrics": {"pass_rate": 1.0, "tokens_per_second": 41.5},
        "rationale": "every admitted task passed its oracle",
    }
    values.update(overrides)
    return DimensionOutcome(**values)


def ruling(subject_identity: str = SUBJECT) -> AdoptionRuling:
    return AdoptionRuling.create(
        subject_identity=subject_identity,
        ruled_on="2026-09-12T09:30:00+00:00",
        ruled_by="Mirko Kubin",
        rationale="clears every dimension and the readiness block",
    )


def qualification(**overrides) -> QualificationRecord:
    values = {
        "subject_identity": SUBJECT,
        "model_artifact": "ocicek/Qwen3.6-27B-NVFP4",
        "dimension_outcomes": (outcome(),),
        "container_image_ref": "registry/vllm:0.11.0",
        "observed_image_id": "sha256:observed-image-id",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "tool_parser": {"name": "parser-a"},
        "reasoning_parser": None,
        "container_id": "container-7f3a",
        "run_id": RUN_ID,
        "scratch_dir_name": SCRATCH_DIR,
        "purge_status": PURGE_RETAINED,
        "candidate_readiness": {
            name: Verdict.PASS for name in CANDIDATE_READINESS_CRITERIA
        },
        "test_depth": DepthDecision(
            DepthLevel.FULL, (), "prev is None: nothing to regress"
        ),
        "spec_fingerprints": {"assessment_spec": "sha256:spec"},
        # SECONDARY, not STACK: since AP-8/4 a STACK record requires a
        # persisted adoption ruling, and most of these tests are about the
        # store rather than about adoption.
        "tier": Tier.SECONDARY,
    }
    values.update(overrides)
    return QualificationRecord.create(**values)


def envelope(**overrides) -> dict:
    values = {
        "qualification": qualification(),
        "record_revision": 1,
        "run_state": RUN_STATE_COMPLETED,
        "recorded_at": "2026-09-12T10:00:00+00:00",
        "experience_report": None,
    }
    values.update(overrides)
    return create_qualification_record(**values)


@pytest.fixture
def store_path(tmp_path):
    return tmp_path / "baseline" / "qualification_store_v1.jsonl"


# --- Append-only, atomic, all-or-nothing reading --------------------------------


def test_an_absent_store_reads_as_empty(store_path):
    assert read_records(store_path) == ()
    assert active_records(store_path) == {}


def test_append_round_trips_through_the_file(store_path):
    record = append_record(envelope(), store_path)
    assert read_records(store_path) == (record,)
    assert store_path.read_text(encoding="utf-8").endswith("\n")


def test_append_rewrites_the_whole_file_and_leaves_no_temp(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(
            qualification=qualification(tier=Tier.SECONDARY), record_revision=2
        ),
        store_path,
    )
    assert len(read_records(store_path)) == 2
    siblings = [item.name for item in store_path.parent.iterdir()]
    assert siblings == [store_path.name]


def test_a_truncated_last_line_raises_rather_than_being_dropped(store_path):
    append_record(envelope(), store_path)
    text = store_path.read_text(encoding="utf-8")
    store_path.write_text(text[: len(text) // 2], encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="truncated"):
        read_records(store_path)


def test_a_line_missing_its_newline_is_a_truncated_record(store_path):
    append_record(envelope(), store_path)
    text = store_path.read_text(encoding="utf-8")
    store_path.write_text(text.rstrip("\n"), encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="truncated"):
        read_records(store_path)


def test_an_unparsable_middle_line_raises_and_never_skips(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(
            qualification=qualification(tier=Tier.SECONDARY), record_revision=2
        ),
        store_path,
    )
    lines = store_path.read_text(encoding="utf-8").splitlines()
    lines[0] = "{not json"
    store_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="invalid JSONL record at line 1"):
        read_records(store_path)


def test_a_blank_line_raises(store_path):
    append_record(envelope(), store_path)
    text = store_path.read_text(encoding="utf-8")
    store_path.write_text("\n" + text, encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="blank JSONL record"):
        read_records(store_path)


def test_a_tampered_record_is_caught_by_its_identity(store_path):
    append_record(envelope(), store_path)
    raw = json.loads(store_path.read_text(encoding="utf-8"))
    raw["run_state"] = RUN_STATE_ABORTED
    store_path.write_text(json.dumps(raw, sort_keys=True) + "\n", encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="store_record_identity"):
        read_records(store_path)


def test_the_envelope_is_field_strict(store_path):
    record = envelope()
    record["extra"] = 1
    with pytest.raises(QualificationStoreError, match="unknown=\\['extra'\\]"):
        append_record(record, store_path)


def test_the_same_record_cannot_be_appended_twice(store_path):
    record = append_record(envelope(), store_path)
    with pytest.raises(QualificationStoreError, match="already holds record identity"):
        append_record(record, store_path)


# --- Revisions and file order ---------------------------------------------------


def test_record_revision_regression_raises(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(
            qualification=qualification(tier=Tier.SECONDARY), record_revision=2
        ),
        store_path,
    )
    with pytest.raises(QualificationStoreError, match="regression"):
        append_record(
            envelope(
                qualification=qualification(tier=Tier.LEGACY),
                record_revision=1,
                recorded_at="2026-09-12T11:00:00+00:00",
            ),
            store_path,
        )


def test_record_revision_gap_raises(store_path):
    append_record(envelope(), store_path)
    with pytest.raises(QualificationStoreError, match="gap"):
        append_record(
            envelope(
                qualification=qualification(tier=Tier.SECONDARY), record_revision=3
            ),
            store_path,
        )


def test_revisions_are_counted_per_subject(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(qualification=qualification(subject_identity=OTHER_SUBJECT)),
        store_path,
    )
    assert next_revision(SUBJECT, store_path) == 2
    assert next_revision(OTHER_SUBJECT, store_path) == 2


def test_a_hand_edited_revision_sequence_is_refused_on_read(store_path):
    append_record(envelope(), store_path)
    second = envelope(
        qualification=qualification(tier=Tier.SECONDARY), record_revision=2
    )
    append_record(second, store_path)
    lines = store_path.read_text(encoding="utf-8").splitlines()
    store_path.write_text(lines[1] + "\n", encoding="utf-8")
    with pytest.raises(QualificationStoreError, match="expected 1"):
        read_records(store_path)


def test_file_order_beats_timestamps(store_path):
    """Two records with deliberately reversed timestamps; the later LINE wins."""
    append_record(
        envelope(recorded_at="2026-09-12T23:00:00+00:00"), store_path
    )
    append_record(
        envelope(
            qualification=qualification(tier=Tier.LEGACY),
            record_revision=2,
            recorded_at="2026-09-12T01:00:00+00:00",
        ),
        store_path,
    )
    active = active_records(store_path)
    assert active[SUBJECT]["qualification"]["tier"] == Tier.LEGACY.value
    assert active[SUBJECT]["recorded_at"] == "2026-09-12T01:00:00+00:00"


def test_a_tier_change_is_a_new_record_and_history_is_kept(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(qualification=qualification(tier=Tier.LEGACY), record_revision=2),
        store_path,
    )
    history = subject_history(SUBJECT, store_path)
    assert [item["qualification"]["tier"] for item in history] == [
        "secondary",
        "legacy",
    ]
    assert [item["record_revision"] for item in history] == [1, 2]


def test_active_truth_is_the_last_record_per_subject(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(qualification=qualification(subject_identity=OTHER_SUBJECT)),
        store_path,
    )
    append_record(
        envelope(qualification=qualification(tier=Tier.REJECTED,
                                             rejection_cause=RejectionCause.RETIRED),
                 record_revision=2),
        store_path,
    )
    active = active_records(store_path)
    assert set(active) == {SUBJECT, OTHER_SUBJECT}
    assert active[SUBJECT]["qualification"]["tier"] == "rejected"


# --- The purge invariant --------------------------------------------------------


def test_purge_before_a_ruling_is_refused(store_path):
    with pytest.raises(QualificationStoreError, match="requires an adoption ruling"):
        append_record(
            envelope(qualification=qualification(purge_status=PURGE_PURGED)),
            store_path,
        )


def test_purge_before_the_experience_report_is_refused(store_path):
    with pytest.raises(QualificationStoreError, match="experience report"):
        append_record(
            envelope(
                qualification=qualification(
                    purge_status=PURGE_PURGED, adoption_ruling=ruling()
                )
            ),
            store_path,
        )


def test_purge_with_a_ruling_and_a_report_is_admitted(store_path):
    record = append_record(
        envelope(
            qualification=qualification(
                purge_status=PURGE_PURGED, adoption_ruling=ruling()
            ),
            experience_report=REPORT,
        ),
        store_path,
    )
    assert record["qualification"]["purge_status"] == PURGE_PURGED


@pytest.mark.parametrize("state", [RUN_STATE_ABORTED, RUN_STATE_RETIRED])
def test_a_terminal_abort_or_retirement_earns_the_purge(store_path, state):
    record = append_record(
        envelope(
            qualification=qualification(purge_status=PURGE_PURGED), run_state=state
        ),
        store_path,
    )
    assert record["run_state"] == state


def test_a_run_in_progress_can_never_be_purged(store_path):
    with pytest.raises(QualificationStoreError, match="still in progress"):
        append_record(
            envelope(
                qualification=qualification(
                    purge_status=PURGE_PURGED, adoption_ruling=ruling()
                ),
                run_state=RUN_STATE_IN_PROGRESS,
                experience_report=REPORT,
            ),
            store_path,
        )


def test_an_unknown_purge_status_is_refused(store_path):
    with pytest.raises(QualificationStoreError, match="purge_status must be one of"):
        append_record(
            envelope(qualification=qualification(purge_status="gepurged")), store_path
        )


def test_an_unknown_run_state_is_refused(store_path):
    record = envelope()
    record["run_state"] = "half_done"
    with pytest.raises(QualificationStoreError, match="run_state must be one of"):
        append_record(record, store_path)


def test_the_envelope_subject_must_match_the_qualification(store_path):
    record = envelope()
    record["subject_identity"] = OTHER_SUBJECT
    with pytest.raises(QualificationStoreError, match="does not match the stored"):
        append_record(record, store_path)


# --- Scratch GC -----------------------------------------------------------------


def scratch_tree(root, name: str = SCRATCH_DIR):
    run = root / name
    (run / "logs" / "nested").mkdir(parents=True)
    (run / "logs" / "nested" / "trace.json").write_text("{}", encoding="utf-8")
    (run / "logs" / "run.log").write_text("log", encoding="utf-8")
    (run / "summary.json").write_text("{}", encoding="utf-8")
    return run


def judged_store(
    store_path,
    run_id: str = RUN_ID,
    scratch_dir_name: str | None = SCRATCH_DIR,
    state=RUN_STATE_COMPLETED,
    *,
    judged: bool = True,
):
    """A store whose subject HAS been judged, unless the caller says otherwise.

    The GC's fourth condition means the default fixture has to carry an adoption
    ruling and an experience report; a test that wants the refusal passes
    `judged=False` and gets a merely-terminal run.
    """
    append_record(
        envelope(
            qualification=qualification(
                run_id=run_id,
                scratch_dir_name=scratch_dir_name,
                adoption_ruling=ruling() if judged else None,
            ),
            run_state=state,
            experience_report=REPORT if judged else None,
        ),
        store_path,
    )
    return store_path


def test_gc_collects_a_terminal_judged_store_known_run(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    judged_store(store_path)
    collected = collect_run_scratch(
        [RUN_ID], scratch_root=root, path=store_path
    )
    assert len(collected[RUN_ID]) == 5
    # The run directory itself and the scratch root survive as markers.
    assert run.is_dir()
    assert list(run.iterdir()) == []
    assert root.is_dir()


def test_gc_refuses_a_run_the_store_has_never_seen(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root, "ffffffffffff")
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="no record of this run"):
        collect_run_scratch(
            ["run:ffffffffffff"], scratch_root=root, path=store_path
        )
    assert (root / "ffffffffffff" / "summary.json").exists()


def test_gc_refuses_a_non_terminal_run(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    judged_store(store_path, state=RUN_STATE_IN_PROGRESS)
    with pytest.raises(QualificationStoreError, match="not terminal"):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    assert (root / SCRATCH_DIR / "summary.json").exists()


def test_gc_uses_the_latest_state_of_a_run(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    append_record(envelope(run_state=RUN_STATE_IN_PROGRESS), store_path)
    with pytest.raises(QualificationStoreError, match="not terminal"):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    append_record(
        envelope(
            qualification=qualification(adoption_ruling=ruling()),
            record_revision=2,
            run_state=RUN_STATE_COMPLETED,
            experience_report=REPORT,
        ),
        store_path,
    )
    assert collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)[RUN_ID]


def test_gc_refuses_a_terminal_run_whose_subject_was_never_judged(
    tmp_path, store_path
):
    """THE FOURTH CONDITION. Terminal is not enough.

    A completed but unjudged run still holds the evidence its judgement will
    rest on. Relying on "terminal implies ruled" breaks the moment a sixth
    terminal state is added, so the gate asks the subject's active record
    directly.
    """
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    judged_store(store_path, judged=False)
    with pytest.raises(
        QualificationStoreError, match="has not met the purge precondition"
    ):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    assert (run / "summary.json").exists()
    assert (run / "logs" / "nested" / "trace.json").exists()


def test_a_ruling_without_an_experience_report_is_still_not_judged(
    tmp_path, store_path
):
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    append_record(
        envelope(qualification=qualification(adoption_ruling=ruling())), store_path
    )
    with pytest.raises(
        QualificationStoreError, match="has not met the purge precondition"
    ):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    assert (run / "summary.json").exists()


@pytest.mark.parametrize("state", [RUN_STATE_ABORTED, RUN_STATE_RETIRED])
def test_a_terminal_abort_or_retirement_needs_no_ruling_to_be_collected(
    tmp_path, store_path, state
):
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    judged_store(store_path, state=state, judged=False)
    assert collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)[RUN_ID]
    assert list(run.iterdir()) == []


def test_the_later_record_of_a_subject_decides_whether_it_was_judged(
    tmp_path, store_path
):
    """The ACTIVE record of the subject, not the run's own record."""
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    judged_store(store_path, judged=False)
    with pytest.raises(
        QualificationStoreError, match="has not met the purge precondition"
    ):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    append_record(
        envelope(
            qualification=qualification(adoption_ruling=ruling()),
            record_revision=2,
            experience_report=REPORT,
        ),
        store_path,
    )
    assert collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)[RUN_ID]


def test_gc_refuses_a_record_that_names_no_scratch_directory(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    judged_store(store_path, run_id="operator-entry", scratch_dir_name=None)
    with pytest.raises(QualificationStoreError, match="names no scratch directory"):
        collect_run_scratch(
            ["operator-entry"], scratch_root=root, path=store_path
        )
    assert (root / SCRATCH_DIR / "summary.json").exists()


def _escape_link(link, target) -> None:
    """Create a reparse point inside the scratch tree that points outside it.

    On Windows a symlink needs Developer Mode or elevation, but a DIRECTORY
    JUNCTION needs neither -- and a junction is the reparse point that actually
    turns up in the wild on this platform. `Path.is_symlink()` is False for one,
    so this is the case that proves `os.path.isjunction` is load-bearing rather
    than decorative. A skip here would not be evidence, so the test creates the
    link it can actually create.
    """
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:  # pragma: no cover - environment dependent
            pytest.skip(f"cannot create a junction here: {result.stderr.strip()}")
        return
    link.symlink_to(target, target_is_directory=True)


def test_gc_refuses_a_reparse_escape_out_of_the_scratch_tree(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("do not delete", encoding="utf-8")
    link = run / "escape"
    _escape_link(link, outside)
    judged_store(store_path)
    try:
        with pytest.raises(QualificationStoreError, match="symlink or reparse point"):
            collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
        assert (outside / "keep.txt").exists()
        # Nothing at all was deleted: the refusal happens during planning.
        assert (run / "summary.json").exists()
        assert (run / "logs" / "nested" / "trace.json").exists()
    finally:
        os.rmdir(link)


def test_gc_refuses_a_reparsed_run_directory(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("do not delete", encoding="utf-8")
    link = root / SCRATCH_DIR
    _escape_link(link, outside)
    judged_store(store_path)
    try:
        with pytest.raises(QualificationStoreError, match="symlink or reparse point"):
            collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
        assert (outside / "keep.txt").exists()
    finally:
        os.rmdir(link)


def test_a_junction_is_not_a_symlink_which_is_why_isjunction_is_checked(tmp_path):
    """Pins the platform fact the refusal rests on."""
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    _escape_link(link, target)
    try:
        if sys.platform == "win32":
            assert not link.is_symlink()
            assert os.path.isjunction(link)
        else:
            assert link.is_symlink()
    finally:
        os.rmdir(link)


@pytest.mark.parametrize(
    "run_id",
    ["..", ".", "../escape", "a/b", "a\\b", "C:/windows", "run:abc", "run:ffff"],
)
def test_an_unknown_run_id_never_reaches_the_filesystem(tmp_path, store_path, run_id):
    """A run id is a STORE KEY, not a path. An unknown one stops at the lookup."""
    root = tmp_path / "scratch"
    root.mkdir()
    judged_store(store_path)
    before = sorted(item.name for item in tmp_path.iterdir())
    with pytest.raises(QualificationStoreError, match="no record of this run"):
        collect_run_scratch([run_id], scratch_root=root, path=store_path)
    assert sorted(item.name for item in tmp_path.iterdir()) == before


def test_a_run_id_with_a_colon_never_produces_a_path(tmp_path, store_path):
    """`run:<hex>` resolves to `<hex>`; the colon form never names a directory."""
    root = tmp_path / "scratch"
    root.mkdir()
    run = scratch_tree(root)
    # A directory named after the raw run id cannot even be created on Windows,
    # which is exactly why the record carries the hex name as its own fact.
    assert run.name == SCRATCH_DIR and ":" not in run.name
    judged_store(store_path)
    collected = collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)
    assert collected[RUN_ID]
    # Drive letters aside, no collected path carries the run id's colon.
    assert all(":" not in path[2:] for path in collected[RUN_ID])
    assert list(run.iterdir()) == []


def test_gc_refuses_a_relative_or_absent_scratch_root(tmp_path, store_path):
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="absolute path"):
        collect_run_scratch(
            [RUN_ID], scratch_root="scratch", path=store_path
        )
    with pytest.raises(QualificationStoreError, match="does not exist"):
        collect_run_scratch(
            [RUN_ID], scratch_root=tmp_path / "nope", path=store_path
        )


def test_gc_refuses_a_run_directory_that_does_not_exist(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="does not exist"):
        collect_run_scratch([RUN_ID], scratch_root=root, path=store_path)


def test_gc_validates_every_run_before_deleting_any(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    scratch_tree(root, "ffffffffffff")
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="no record of this run"):
        collect_run_scratch(
            [RUN_ID, "run:ffffffffffff"], scratch_root=root, path=store_path
        )
    # The first run survives: nothing is deleted until everything validates.
    assert (root / SCRATCH_DIR / "summary.json").exists()


def test_gc_refuses_an_empty_or_repeated_run_id_list(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="requires run ids"):
        collect_run_scratch([], scratch_root=root, path=store_path)
    with pytest.raises(QualificationStoreError, match="repeats a run id"):
        collect_run_scratch(
            [RUN_ID, RUN_ID], scratch_root=root, path=store_path
        )


def test_gc_refuses_a_bare_string_instead_of_a_sequence(tmp_path, store_path):
    root = tmp_path / "scratch"
    root.mkdir()
    judged_store(store_path)
    with pytest.raises(QualificationStoreError, match="sequence of run ids"):
        collect_run_scratch(RUN_ID, scratch_root=root, path=store_path)


# --- MODEL_LEDGER.md ------------------------------------------------------------


def test_the_ledger_renders_one_row_per_subject(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(qualification=qualification(subject_identity=OTHER_SUBJECT)),
        store_path,
    )
    append_record(
        envelope(qualification=qualification(tier=Tier.LEGACY), record_revision=2),
        store_path,
    )
    rendered = render_model_ledger(read_records(store_path))
    rows = [line for line in rendered.splitlines() if is_ledger_row(line)]
    assert len(rows) == 2
    assert sum("legacy" in row for row in rows) == 1
    assert sum("secondary" in row for row in rows) == 1


def test_the_ledger_carries_every_declared_column():
    rendered = render_model_ledger(())
    header = next(
        line for line in rendered.splitlines() if line.startswith("| model")
    )
    for dimension in store.LEDGER_DIMENSIONS:
        assert dimension in header
    for column in (
        "model", "subject", "tier", "runtime", "tok/s", "TTCR", "cap rate",
        "date",
        "notes", "ruling",
    ):
        assert column in header


def test_the_ledger_is_reproducible_and_order_independent(store_path):
    append_record(envelope(), store_path)
    append_record(
        envelope(qualification=qualification(subject_identity=OTHER_SUBJECT)),
        store_path,
    )
    records = read_records(store_path)
    assert render_model_ledger(records) == render_model_ledger(records)


def test_the_ledger_shows_the_worst_verdict_of_a_dimension(store_path):
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(output_mode="free"),
                    outcome(
                        output_mode="structured",
                        verdict=Verdict.FAIL,
                        metrics={"pass_rate": 0.0},
                        rationale="the structured oracle rejected the shape",
                    ),
                )
            )
        ),
        store_path,
    )
    row = ledger_row(store_path)
    # WO-15: both modes are separately visible, so the structured failure is
    # named rather than collapsed into one word. `_dimension_cell` still
    # collapses, and the test below pins that it still collapses the same way.
    assert "F:pass" in row and "S:fail" in row


def is_ledger_row(line: str) -> bool:
    """A data row, told apart from the header and the separator.

    WO-15 put the model name in the first column, so a row no longer starts with
    the backticked subject identity. It still CARRIES one, and neither the header
    nor the `---` separator does, which is what this reads.
    """
    return line.startswith("| ") and "`" in line


# model, subject, tier, runtime -- the columns that say WHAT a row is, ahead of
# the first column that says how it scored. Named once, because every positional
# reader below counts from the same place and a column added ahead of the
# dimensions has to move all of them together.
LEADING_LEDGER_COLUMNS = 4


def ledger_row(store_path) -> str:
    return next(
        line
        for line in render_model_ledger(read_records(store_path)).splitlines()
        if is_ledger_row(line)
    )


def metric_cells(store_path) -> list[str]:
    """The three metric cells, by position rather than by substring.

    Split, not counted: adjacent Markdown cells share their `|`, so
    `"| MISSING | MISSING | MISSING |".count("| MISSING |")` is 2, not 3.
    """
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    # The leading columns, then the dimensions.
    first = LEADING_LEDGER_COLUMNS + len(store.LEDGER_DIMENSIONS)
    return cells[first:first + 3]


def test_a_missing_metric_on_a_non_legacy_row_is_named_MISSING(store_path):
    """WO-6-B1. A hole in a STACK row is a defect, not a formatting choice."""
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(outcome(metrics={"pass_rate": 1.0}),)
            )
        ),
        store_path,
    )
    assert "| 0 |" not in ledger_row(store_path)
    assert metric_cells(store_path) == [store.MISSING_METRIC] * 3


def test_a_missing_metric_on_a_legacy_row_is_an_em_dash(store_path):
    """Intended absence: nobody ever measured a legacy profile."""
    append_operator_legacy_entry(legacy_descriptor(), store_path)
    assert "MISSING" not in ledger_row(store_path)
    assert metric_cells(store_path) == [store.ABSENT_METRIC] * 3


def test_a_complete_row_is_unchanged_by_the_missing_metric_rule(store_path):
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(
                        metrics={
                            "pass_rate": 1.0,
                            store.THROUGHPUT_METRIC: 41.5,
                            store.TTCR_METRIC: 2.25,
                            store.CAP_RATE_METRIC: 0.02,
                        }
                    ),
                )
            )
        ),
        store_path,
    )
    # WO-17: the middle cell is the SEQUENTIAL TTCR, which this record does not
    # carry, so it is MISSING even though the row is otherwise complete. The
    # 2.25 in the dimension metrics is an 8-stream number and no longer renders.
    assert metric_cells(store_path) == ["41.5", store.MISSING_METRIC, "0.02"]
    assert "2.25" not in ledger_row(store_path)


def test_a_broken_row_does_not_refuse_the_whole_table(store_path):
    """The ledger is a view: it shows the hole, it does not hide the table."""
    good = append_record(envelope(), store_path)
    broken = dict(good)
    broken["subject_identity"] = OTHER_SUBJECT
    broken["qualification"] = dict(good["qualification"])
    del broken["qualification"]["dimension_outcomes"]
    rendered = render_model_ledger([good, broken])
    rows = [line for line in rendered.splitlines() if is_ledger_row(line)]
    assert len(rows) == 2
    assert any("UNRENDERABLE" in row for row in rows)
    assert any("secondary" in row for row in rows)


def test_writing_the_ledger_overwrites_whole(tmp_path, store_path):
    append_record(envelope(), store_path)
    ledger = tmp_path / "MODEL_LEDGER.md"
    ledger.write_text("hand edited nonsense\n", encoding="utf-8")
    rendered = write_model_ledger(ledger, store_path=store_path)
    assert ledger.read_text(encoding="utf-8") == rendered
    assert "hand edited nonsense" not in rendered
    assert "Rendered view, not truth" in rendered


def test_an_empty_store_still_renders_a_ledger():
    rendered = render_model_ledger(())
    assert "the store holds no qualification yet" in rendered


# --- Operator entry for legacy profiles -----------------------------------------


def legacy_descriptor(**overrides) -> dict:
    values = {
        "subject_identity": SUBJECT,
        "model_artifact": "vendor/model-32b",
        "container_image_ref": "registry/vllm:0.10.2",
        "observed_image_id": "sha256:the-image-actually-running",
        "model_revision": "sha256:the-revision-in-the-container",
        "container_id": "ocicek",
        "run_id": "operator-entry-ocicek",
        "spec_fingerprints": {"operator_entry": "BL-134 AP-7/2"},
        "rationale": "launch facts read off the running container by the operator",
        "recorded_at": "2026-09-12T12:00:00+00:00",
        "quantization": "NVFP4",
    }
    values.update(overrides)
    return values


def test_a_legacy_entry_records_every_dimension_as_unrecorded():
    record = operator_legacy_record(**legacy_descriptor())
    qualified = record["qualification"]
    assert qualified["tier"] == Tier.LEGACY.value
    assert {item["verdict"] for item in qualified["dimension_outcomes"]} == {
        Verdict.UNRECORDED.value
    }
    assert set(qualified["candidate_readiness"].values()) == {
        Verdict.UNRECORDED.value
    }
    assert qualified["purge_status"] == PURGE_NOT_APPLICABLE
    assert record["run_state"] == RUN_STATE_OPERATOR_ENTERED


def test_a_legacy_entry_covers_the_five_declared_dimensions():
    record = operator_legacy_record(**legacy_descriptor())
    assert {
        item["dimension"] for item in record["qualification"]["dimension_outcomes"]
    } == set(store.LEDGER_DIMENSIONS)


def test_a_legacy_entry_appends_and_derives_its_revision(store_path):
    first = append_operator_legacy_entry(legacy_descriptor(), store_path)
    assert first["record_revision"] == 1
    second = append_operator_legacy_entry(
        legacy_descriptor(recorded_at="2026-09-12T13:00:00+00:00"), store_path
    )
    assert second["record_revision"] == 2
    assert len(read_records(store_path)) == 2


def test_a_legacy_entry_refuses_an_invalid_subject():
    with pytest.raises(QualificationStoreError):
        operator_legacy_record(**legacy_descriptor(subject_identity="ocicek"))


def test_an_unrecorded_legacy_entry_would_be_refused_at_any_other_tier():
    """The LEGACY fence is the records.py contract; this proves the path uses it."""
    from Gepetto.E3.assessment.records import ContractError

    record = operator_legacy_record(**legacy_descriptor())
    data = record["qualification"] | {"tier": Tier.SECONDARY.value}
    with pytest.raises(ContractError, match="only a LEGACY qualification"):
        QualificationRecord.from_dict(data)


# --- CLI ------------------------------------------------------------------------


def test_the_cli_renders_the_ledger(tmp_path, store_path, capsys):
    append_record(envelope(), store_path)
    ledger = tmp_path / "MODEL_LEDGER.md"
    assert store.main(
        ["--store", str(store_path), "ledger", "--output", str(ledger)]
    ) == 0
    assert "Rendered view, not truth" in ledger.read_text(encoding="utf-8")
    assert "rendered" in capsys.readouterr().out


def test_the_cli_appends_a_legacy_profile(tmp_path, store_path, capsys):
    descriptor = tmp_path / "legacy.json"
    descriptor.write_text(json.dumps(legacy_descriptor()), encoding="utf-8")
    assert store.main(
        ["--store", str(store_path), "legacy", str(descriptor)]
    ) == 0
    assert read_records(store_path)[0]["qualification"]["tier"] == "legacy"
    assert "appended revision 1" in capsys.readouterr().out


def test_the_cli_collects_scratch(tmp_path, store_path, capsys):
    root = tmp_path / "scratch"
    root.mkdir()
    scratch_tree(root)
    judged_store(store_path)
    assert store.main(
        [
            "--store",
            str(store_path),
            "collect",
            "--scratch-root",
            str(root),
            RUN_ID,
        ]
    ) == 0
    assert "collected 5 entries" in capsys.readouterr().out


# --- the ledger and OBSERVED_UPSTREAM (WO-7-B1) --------------------------------


# BL-134 AP-10-P WO-17, MUST 6. Everything about an upstream block below is READ
# from a real measured run, never typed. WO-15's fixture said
# `{"inspect_evals/gpqa_diamond": {"accuracy": 0.6}}`; the real shape is
# `[task][scorer]["values"][metric]["value"]`, three levels deeper. Because the
# fixture and the lookup were written from the same wrong assumption, the test
# passed and the first real record rendered a blank cell. A fixture that mirrors
# the implementation cannot detect that the implementation is wrong about the
# world, so this one comes off disk.
AP10 = json.loads(
    (Path(__file__).parent / "fixtures" / "ap10_ocicek_upstream.json").read_text(
        encoding="utf-8"
    )
)
AP10_UPSTREAM = AP10["upstream"]
AP10_POINTERS = AP10["upstream_primary_metrics"]
AP10_SEQUENTIAL_TTCR = AP10["sequential_ttcr"]
AP10_EIGHT_STREAM_TTCR = AP10["eight_stream_ttcr_seconds"]

# Measured, and asserted here so a silently re-copied fixture cannot change what
# every test below means without turning this red first.
GPQA = "inspect_evals/gpqa_diamond"
IFEVAL = "inspect_evals/ifeval"


def test_the_ap10_fixture_is_the_measured_shape_and_not_an_assumption():
    """The fixture's provenance and its three load-bearing values, pinned.

    If this fails, either the fixture was re-derived from a different run or
    somebody flattened it by hand. Both are the defect WO-17 exists to close.
    """
    assert "COPIED, NOT WRITTEN" in AP10["__provenance__"]
    assert "portfolio.ocicek.json" in AP10["__provenance__"]
    # Three levels deeper than WO-15 assumed.
    assert AP10_UPSTREAM[GPQA]["choice"]["values"]["accuracy"]["value"] == 0.9
    # Upstream declares prompt_strict_acc for ifeval, NOT the larger final_acc.
    assert AP10_POINTERS[IFEVAL]["metric"] == "prompt_strict_acc"
    assert AP10_UPSTREAM[IFEVAL]["instruction_following"]["values"][
        "prompt_strict_acc"
    ]["value"] == 0.9
    assert AP10_UPSTREAM[IFEVAL]["instruction_following"]["values"]["final_acc"][
        "value"
    ] > 0.92
    # Every block carries dispersion beside its level entries.
    assert "stderr" in AP10_UPSTREAM[GPQA]["choice"]["values"]
    # The sequential measurement, and the 8-stream number it must never be.
    assert AP10_SEQUENTIAL_TTCR == {
        "seconds_per_answer": 237.0,
        "samples": 3,
        "max_connections": 1,
        # WO-19: thinking length. 9334 over 3 answers is 3111 per answer,
        # against BottleCap's published 10777 for the base model.
        "output_tokens": 9334,
    }
    assert AP10_EIGHT_STREAM_TTCR["capability_quality"] == 154.137


def upstream_outcome(**overrides) -> DimensionOutcome:
    """One OBSERVED_UPSTREAM cell carrying the real gpqa block."""
    values = {
        "dimension": "capability_quality",
        "output_mode": "free",
        "verdict": Verdict.OBSERVED_UPSTREAM,
        "metrics": {"upstream": {GPQA: AP10_UPSTREAM[GPQA]}},
        "rationale": "1 standardized task measured upstream, not judged by Gepetto",
    }
    values.update(overrides)
    return DimensionOutcome(**values)


def dimension_cells(store_path) -> list[str]:
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    first = LEADING_LEDGER_COLUMNS
    return cells[first : first + len(store.LEDGER_DIMENSIONS)]


def test_an_upstream_cell_is_visibly_neither_a_verdict_nor_missing(store_path):
    """Three different statements, three different words."""
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(dimension="reliability_faithfulness"),
                    upstream_outcome(),
                ),
                upstream_primary_metrics=AP10_POINTERS,
            )
        ),
        store_path,
    )
    cells = dimension_cells(store_path)
    assert store.UPSTREAM_CELL == "upstream"
    # The word is still its own third statement, and the measured number travels
    # beside it. 0.9 is gpqa_diamond's real accuracy, dereferenced through the
    # headline pointer upstream declared -- not chosen here.
    assert "F:upstream 0.9" in cells
    assert "F:pass" in cells
    assert "upstream" not in ("pass", "fail", store.MISSING_METRIC)


def test_upstream_outranks_pass_so_a_judged_half_cannot_claim_the_whole(store_path):
    """One mode judged, the other only observed: the column must not say pass."""
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(dimension="capability_quality", output_mode="structured"),
                    upstream_outcome(),
                ),
                upstream_primary_metrics=AP10_POINTERS,
            )
        ),
        store_path,
    )
    index = LEADING_LEDGER_COLUMNS + store.LEDGER_DIMENSIONS.index(
        "capability_quality"
    )
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    # The two modes are now named separately, so nothing has to outrank anything
    # in the row: the judged half says pass and the observed half says upstream,
    # and neither one is speaking for the other.
    assert cells[index] == "F:upstream 0.9 S:pass"
    # The precedence rule itself is UNCHANGED and still collapses when asked.
    qualified = read_records(store_path)[0]["qualification"]
    assert store._dimension_cell(qualified, "capability_quality") == "upstream"


def test_a_gepetto_failure_still_outranks_an_upstream_observation(store_path):
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(
                        dimension="capability_quality",
                        output_mode="structured",
                        verdict=Verdict.FAIL,
                        metrics={"pass_rate": 0.0},
                        rationale="the structured oracle rejected the shape",
                    ),
                    upstream_outcome(),
                ),
                upstream_primary_metrics=AP10_POINTERS,
            )
        ),
        store_path,
    )
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    index = LEADING_LEDGER_COLUMNS + store.LEDGER_DIMENSIONS.index(
        "capability_quality"
    )
    assert cells[index] == "F:upstream 0.9 S:fail"
    # Unchanged precedence: a Gepetto failure still outranks an observation.
    qualified = read_records(store_path)[0]["qualification"]
    assert store._dimension_cell(qualified, "capability_quality") == "fail"


def test_the_ledger_legend_explains_the_upstream_cell():
    rendered = render_model_ledger(())
    assert "`upstream` means" in rendered
    assert "judged by nobody here" in rendered
    assert "MISSING" in rendered


def test_the_ledger_legend_explains_the_wo15_columns():
    """A generated view has to explain its own notation or it is a puzzle."""
    rendered = render_model_ledger(())
    assert "`F:` for free" in rendered
    assert "`S:` for structured" in rendered
    assert "LABEL" in rendered
    assert "is NOT a measurement" in rendered


# --- the adoption order, persisted (WO-7-C2 item 7) ----------------------------


def test_the_adoption_ruling_survives_the_store_round_trip(store_path):
    persisted = append_record(
        envelope(
            qualification=qualification(
                tier=Tier.STACK, adoption_ruling=ruling()
            )
        ),
        store_path,
    )
    restored = read_records(store_path)[0]
    assert restored == persisted
    stored_ruling = restored["qualification"]["adoption_ruling"]
    assert stored_ruling["ruled_by"] == "Mirko Kubin"
    assert stored_ruling["subject_identity"] == SUBJECT
    assert restored["qualification"]["tier"] == "stack"


def test_stack_cannot_be_persisted_before_the_ruling(store_path):
    """The tier follows the ruling, and the store never sees the other order."""
    with pytest.raises(ContractError, match="requires a persisted adoption ruling"):
        envelope(qualification=qualification(tier=Tier.STACK, adoption_ruling=None))


def test_the_purge_precondition_is_met_only_after_the_ruling_is_persisted(store_path):
    """AP-7's rule and AP-8/4's order are the same ruling, read twice."""
    with pytest.raises(QualificationStoreError, match="requires an adoption ruling"):
        append_record(
            envelope(qualification=qualification(purge_status=PURGE_PURGED)),
            store_path,
        )
    record = append_record(
        envelope(
            qualification=qualification(
                tier=Tier.STACK,
                adoption_ruling=ruling(),
                purge_status=PURGE_PURGED,
            ),
            experience_report=REPORT,
        ),
        store_path,
    )
    assert record["qualification"]["purge_status"] == PURGE_PURGED


# --- BL-134 AP-10-P WO-15: notes, the model label, and the readable ledger ------
#
# Notes are commentary. Everything below exists to pin the one property that
# makes them safe to carry: they travel with the record and touch no measurement.


NOTED_AT = "2026-09-12T12:00:00+00:00"
NOTES = {
    "governance": "named the boundary, then silently rewrote the target and executed",
    "calibration": "uncalibrated q_scale warning on the NVFP4 attention path",
    "context": "context_ui_max is a floor: the ladder ran out before the model did",
}


def test_a_record_with_notes_and_one_without_both_round_trip_unchanged(store_path):
    """Both shapes survive the store, and the store re-validates both coming back."""
    append_record(
        envelope(qualification=qualification(qualification_notes=NOTES)), store_path
    )
    append_record(
        envelope(qualification=qualification(subject_identity=OTHER_SUBJECT)),
        store_path,
    )
    noted, bare = read_records(store_path)
    assert noted["qualification"]["qualification_notes"] == NOTES
    assert bare["qualification"]["qualification_notes"] == {}
    # Through the record contract as well, not only as raw JSON.
    assert (
        QualificationRecord.from_dict(noted["qualification"]).qualification_notes
        == NOTES
    )
    assert QualificationRecord.from_dict(bare["qualification"]).qualification_notes == {}


def test_a_note_moves_the_storage_identity_and_not_the_measurement():
    """The distinction WO-15 exists to draw, asserted in both directions.

    Editing a sentence a human wrote changes the stored LINE and must not change
    what the record says was measured. If `qualification_identity` ever moves
    here, every note becomes a new measurement of the same run.
    """
    bare = qualification()
    noted = qualification(qualification_notes=NOTES)
    typo_fixed = qualification(
        qualification_notes=dict(NOTES, governance=NOTES["governance"] + ".")
    )
    assert bare.qualification_identity == noted.qualification_identity
    assert noted.qualification_identity == typo_fixed.qualification_identity

    stored_bare = create_qualification_record(
        qualification=bare,
        record_revision=1,
        run_state=RUN_STATE_COMPLETED,
        recorded_at=NOTED_AT,
    )
    stored_noted = create_qualification_record(
        qualification=noted,
        record_revision=1,
        run_state=RUN_STATE_COMPLETED,
        recorded_at=NOTED_AT,
    )
    assert stored_bare["store_record_identity"] != stored_noted["store_record_identity"]


def test_a_record_without_notes_is_qualified_on_the_same_evidence_as_before():
    """Notes are not constitutive, so their absence changes no qualification."""
    from Gepetto.E3.assessment.records import (
        CONSTITUTIVE_FIELDS,
        OperatorInput,
        OperatorValue,
        is_qualified,
        unrecorded_constitutive_fields,
    )

    # Every constitutive field recorded, so `is_qualified` is answering about
    # the notes and not about a hole the base fixture happens to leave.
    complete = dict(
        context_max_technical=262144,
        reasoning_parser={"name": "qwen3"},
        operator_input=OperatorInput(
            values={
                "kv_cache_budget_max_technical": OperatorValue(
                    name="kv_cache_budget_max_technical",
                    value=1356478,
                    unit="tokens",
                    minimum=1,
                    maximum=16777216,
                    entered_at=NOTED_AT,
                )
            }
        ),
    )
    bare = qualification(**complete)
    noted = qualification(qualification_notes=NOTES, **complete)
    assert is_qualified(bare) is True
    assert is_qualified(noted) is True
    assert unrecorded_constitutive_fields(bare) == unrecorded_constitutive_fields(noted)
    # And the closed constitutive set did not grow a member.
    assert "qualification_notes" not in CONSTITUTIVE_FIELDS
    assert "model_artifact" not in CONSTITUTIVE_FIELDS


def test_a_note_changes_neither_the_tier_nor_the_measurement_identity():
    """A note is commentary about a measurement, not part of one.

    BL-152 AP-5: this test used to open by rendering the EC write sheet and
    asserting no note reached it. That half went with the bridge — a deleted
    module leaks nothing. What is kept is what it proved about the STORE, and
    on a complete qualified record rather than a bare one: writing a note down
    must not be able to move the tier or mint a different
    `qualification_identity`, because anything holding the old identity would
    then be pointing at evidence that no longer exists.
    """
    noted = qualification(
        tier=Tier.STACK,
        adoption_ruling=ruling(),
        context_max_technical=262144,
        qualification_notes=NOTES,
    )
    assert noted.qualification_notes == NOTES, "the record must still carry it"
    # The verdict side is untouched: a note neither earns nor costs a tier.
    assert noted.tier is Tier.STACK
    assert noted.qualification_identity == qualification(
        tier=Tier.STACK, adoption_ruling=ruling(), context_max_technical=262144
    ).qualification_identity


def test_the_advisory_set_is_still_exactly_the_four_ac6_keys():
    """WO-15 added a NEW field; it did not open the closed one."""
    from Gepetto.E3.assessment.records import ADVISORY_FIELDS

    assert ADVISORY_FIELDS == (
        "tool_call_budget_observation",
        "reasoning_path_location",
        "tokenizer_identity",
        "bl123_verdict",
    )
    for name in ADVISORY_FIELDS:
        assert qualification(advisory_observations={name: "recorded"})
    with pytest.raises(ContractError, match="unknown keys"):
        qualification(advisory_observations={"governance_narrative": "no"})


@pytest.mark.parametrize(
    "notes",
    [
        "a bare string is not a mapping",
        {"": "an empty key names nothing"},
        {"governance": ""},
        {"governance": "two\nlines"},
        {"governance": {"nested": "an object is not commentary"}},
    ],
)
def test_notes_are_shape_checked_even_though_they_gate_nothing(notes):
    """Shape only. There is no required key, no known-key list and no ceiling."""
    with pytest.raises(ContractError):
        qualification(qualification_notes=notes)


def test_an_open_key_is_accepted_because_the_next_finding_has_no_name_yet():
    """A closed vocabulary here would be the same wall one key further out."""
    record = qualification(qualification_notes={"whatever_the_next_subject_does": "x"})
    assert record.qualification_notes["whatever_the_next_subject_does"] == "x"


def wo15_ledger(store_path) -> str:
    """Two rows: one measured subject with notes, one transcribed legacy profile."""
    append_record(
        envelope(
            qualification=qualification(
                dimension_outcomes=(
                    outcome(dimension="capability_quality", output_mode="structured"),
                    upstream_outcome(),
                    outcome(
                        dimension="tool_agent_capability",
                        output_mode="structured",
                        metrics={
                            "pass_rate": 1.0,
                            store.THROUGHPUT_METRIC: 41.5,
                            store.TTCR_METRIC: 2.25,
                            store.CAP_RATE_METRIC: 0.02,
                        },
                    ),
                ),
                qualification_notes=NOTES,
                upstream_primary_metrics=AP10_POINTERS,
                sequential_ttcr=AP10_SEQUENTIAL_TTCR,
            )
        ),
        store_path,
    )
    append_operator_legacy_entry(
        legacy_descriptor(subject_identity=OTHER_SUBJECT), store_path
    )
    return render_model_ledger(read_records(store_path))


def test_the_rendered_ledger_names_the_model_shows_a_number_both_modes_and_notes(
    store_path,
):
    """The whole point of WO-15, read off one rendered table.

    A human choosing between four builds needs the name, the measured number,
    the free/structured split, and whatever somebody wrote down. Before this the
    table carried none of the four.
    """
    rendered = wo15_ledger(store_path)
    rows = [line for line in rendered.splitlines() if is_ledger_row(line)]
    assert len(rows) == 2
    measured, legacy = rows

    # 1. Named by the model artifact, with the identity still beside it.
    assert "ocicek/Qwen3.6-27B-NVFP4" in measured
    assert "`" + SUBJECT[7:19] + "`" in measured
    assert "vendor/model-32b" in legacy

    # 2. The upstream accuracy reaches the table instead of dying in the record.
    assert "upstream 0.9" in measured

    # 3. Both output modes are separately visible inside one dimension cell.
    cells = [cell.strip() for cell in measured.split("|")[1:-1]]
    quality = cells[
        LEADING_LEDGER_COLUMNS + store.LEDGER_DIMENSIONS.index("capability_quality")
    ]
    assert quality == "F:upstream 0.9 S:pass"

    # 4. The notes column carries the commentary, on one line.
    assert cells[-2].startswith("calibration:")
    assert cells[-2] != store.EMPTY_NOTES


def test_a_record_with_no_notes_renders_an_explicit_empty_notes_cell(store_path):
    append_record(envelope(), store_path)
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    assert cells[-2] == store.EMPTY_NOTES


def test_the_notes_cell_is_truncated_to_one_line_and_says_so(store_path):
    """Truncation is a rendering decision: the store keeps every note whole."""
    append_record(
        envelope(qualification=qualification(qualification_notes=NOTES)), store_path
    )
    cell = [c.strip() for c in ledger_row(store_path).split("|")[1:-1]][-2]
    assert len(cell) <= store.LEDGER_NOTE_WIDTH
    assert cell.endswith("…")
    # The record is untouched by what the view did to it.
    assert read_records(store_path)[0]["qualification"]["qualification_notes"] == NOTES


def test_a_note_containing_a_pipe_cannot_break_the_table(store_path):
    """A note is free text, and free text is where a Markdown table dies."""
    append_record(
        envelope(qualification=qualification(qualification_notes={"a": "col | umn"})),
        store_path,
    )
    row = ledger_row(store_path)
    header = next(
        line
        for line in render_model_ledger(()).splitlines()
        if line.startswith("| model")
    )
    assert "\\|" in row
    # Count CELL separators, which is every pipe NOT preceded by a backslash. An
    # escaped pipe is content in GFM, not a column boundary, so counting raw
    # pipes would report a working escape as if it had broken the table.
    boundary = re.compile(r"(?<!\\)\|")
    assert len(boundary.findall(row)) == len(boundary.findall(header))


# --- BL-134 AP-10-P WO-17: two columns stop carrying something else -------------
#
# Every input below comes off `fixtures/ap10_ocicek_upstream.json`, which is
# copied from the measured AP-10 run. Nothing here is typed from an assumption
# about what an upstream block looks like; that is what WO-15 did, and it is why
# this WO exists.


def ap10_quality_record(**overrides) -> QualificationRecord:
    """The real `ocicek` capability_quality cell: two upstream tasks, one pass."""
    values = {
        "dimension_outcomes": (
            DimensionOutcome(
                dimension="capability_quality",
                output_mode="free",
                verdict=Verdict.OBSERVED_UPSTREAM,
                metrics={
                    "task_count": 2,
                    "completion_cap_rate": 0.0,
                    "upstream": {
                        GPQA: AP10_UPSTREAM[GPQA],
                        IFEVAL: AP10_UPSTREAM[IFEVAL],
                    },
                },
                rationale="2 standardized tasks measured upstream",
            ),
            # A record needs at least one cell Gepetto judged, or it is a report
            # rather than a qualification. The real run has several; one is
            # enough to keep these tests about the upstream column.
            outcome(dimension="reliability_faithfulness"),
        ),
        "upstream_primary_metrics": AP10_POINTERS,
    }
    values.update(overrides)
    return qualification(**values)


def quality_cell(store_path) -> str:
    cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]
    return cells[
        LEADING_LEDGER_COLUMNS + store.LEDGER_DIMENSIONS.index("capability_quality")
    ]


def test_the_real_ocicek_record_renders_both_measured_values(store_path):
    """The acceptance: 0.9 for gpqa, and the value the pointer names for ifeval.

    Both are 0.9 here and that is not a coincidence worth hiding: gpqa's
    `accuracy` is 0.9 and ifeval's declared headline `prompt_strict_acc` is also
    0.9. The test below proves the ifeval number is the POINTED-AT one rather
    than a collision, by moving the pointer and watching the rendered value move.
    """
    append_record(envelope(qualification=ap10_quality_record()), store_path)
    assert quality_cell(store_path) == "F:upstream 0.9/0.9"


def test_the_rendered_value_follows_the_pointer_and_is_not_chosen_here(store_path):
    """Move the declaration, and the number moves. Nothing else selects it.

    `ifeval` reports five accuracy-shaped metrics. A preference list or a
    positional rule would pick one of them on taste; this renders whichever one
    upstream declared, which is the only defensible answer to "which of these
    five is the headline".
    """
    moved = dict(AP10_POINTERS)
    moved[IFEVAL] = dict(moved[IFEVAL], metric="final_acc")
    append_record(
        envelope(qualification=ap10_quality_record(upstream_primary_metrics=moved)),
        store_path,
    )
    # 0.9222..., the real final_acc, formatted by the ledger's %g.
    assert quality_cell(store_path) == "F:upstream 0.9/0.922222"


def test_an_absent_pointer_leaves_the_cell_reading_upstream(store_path):
    """No pointer is not permission to guess. The word alone is the honest cell.

    This is what today's real record does -- the run reports the pointer and the
    rollup drops it before the record, which is escalated rather than papered
    over with a heuristic.
    """
    append_record(
        envelope(qualification=ap10_quality_record(upstream_primary_metrics=None)),
        store_path,
    )
    assert quality_cell(store_path) == "F:upstream"


@pytest.mark.parametrize(
    "metric",
    ["stderr", "final_stderr", "inst_strict_stderr", "prompt_loose_stderr"],
)
def test_a_dispersion_value_is_never_rendered_as_the_primary(store_path, metric):
    """MUST 2. Even a pointer that names a spread entry is refused.

    Every `values` block carries its stderrs beside its accuracies, so any path
    that can reach one eventually will. A standard error printed in the column a
    reader compares builds on is a wrong number, not a differently-sourced one.
    """
    block = AP10_UPSTREAM[IFEVAL]["instruction_following"]["values"]
    assert metric in block or metric == "stderr", "the fixture really carries these"
    pointed = {
        IFEVAL: dict(AP10_POINTERS[IFEVAL], metric=metric),
        GPQA: dict(AP10_POINTERS[GPQA], metric="stderr"),
    }
    append_record(
        envelope(qualification=ap10_quality_record(upstream_primary_metrics=pointed)),
        store_path,
    )
    assert quality_cell(store_path) == "F:upstream"
    assert "0.0999" not in ledger_row(store_path)


def test_a_block_whose_only_numbers_are_dispersion_renders_as_missing(store_path):
    """A cell with nothing but spread has no primary value, and says so."""
    values = AP10_UPSTREAM[GPQA]["choice"]["values"]
    spread_only = {
        GPQA: {
            "choice": dict(
                AP10_UPSTREAM[GPQA]["choice"],
                values={"stderr": values["stderr"]},
            )
        }
    }
    append_record(
        envelope(
            qualification=ap10_quality_record(
                dimension_outcomes=(
                    DimensionOutcome(
                        dimension="capability_quality",
                        output_mode="free",
                        verdict=Verdict.OBSERVED_UPSTREAM,
                        metrics={"task_count": 1, "upstream": spread_only},
                        rationale="only dispersion survived",
                    ),
                    outcome(dimension="reliability_faithfulness"),
                ),
                upstream_primary_metrics={
                    GPQA: dict(AP10_POINTERS[GPQA], metric="stderr")
                },
            )
        ),
        store_path,
    )
    assert quality_cell(store_path) == "F:upstream"


# --- the TTCR column ------------------------------------------------------------


def ttcr_cell(store_path) -> str:
    return metric_cells(store_path)[1]


def test_the_sequential_measurement_is_what_the_ttcr_column_renders(store_path):
    """237 s per answer, from the real one-stream run."""
    append_record(
        envelope(qualification=qualification(sequential_ttcr=AP10_SEQUENTIAL_TTCR)),
        store_path,
    )
    assert ttcr_cell(store_path) == "237"


def test_a_record_without_the_sequential_measurement_renders_missing(store_path):
    append_record(envelope(qualification=qualification()), store_path)
    assert ttcr_cell(store_path) == store.MISSING_METRIC


def test_the_eight_stream_ttcr_never_reaches_the_ttcr_column(store_path):
    """MUST 4, and the defect in one assertion.

    This record carries the real 8-stream `ttcr_seconds` on every dimension --
    154.137 on capability_quality, 63.706 on operational_performance_resilience
    -- and no sequential measurement. The column reads MISSING, and not one of
    those numbers appears anywhere in the row. They stay in the metrics, which
    is where they are true.
    """
    outcomes = tuple(
        DimensionOutcome(
            dimension=dimension,
            output_mode="free",
            verdict=Verdict.PASS,
            metrics={"pass_rate": 1.0, store.TTCR_METRIC: seconds},
            rationale="a real 8-stream cell",
        )
        for dimension, seconds in sorted(AP10_EIGHT_STREAM_TTCR.items())
    )
    append_record(
        envelope(qualification=qualification(dimension_outcomes=outcomes)), store_path
    )
    row = ledger_row(store_path)
    assert ttcr_cell(store_path) == store.MISSING_METRIC
    for seconds in AP10_EIGHT_STREAM_TTCR.values():
        assert f"{seconds:g}" not in row
    # And the record still holds every one of them.
    stored = read_records(store_path)[0]["qualification"]["dimension_outcomes"]
    assert {item["metrics"][store.TTCR_METRIC] for item in stored} == set(
        AP10_EIGHT_STREAM_TTCR.values()
    )


def test_a_legacy_row_shows_intended_absence_rather_than_a_hole(store_path):
    append_operator_legacy_entry(legacy_descriptor(), store_path)
    assert ttcr_cell(store_path) == store.ABSENT_METRIC


def test_the_sequential_measurement_is_only_defined_at_one_stream():
    """A duration taken at 8 streams is a throughput sample and is refused."""
    with pytest.raises(ContractError, match="only defined at one stream"):
        qualification(
            sequential_ttcr=dict(AP10_SEQUENTIAL_TTCR, max_connections=8)
        )


def test_neither_new_field_changes_whether_a_record_is_qualified():
    """Both are measurements; neither is constitutive."""
    from Gepetto.E3.assessment.records import (
        CONSTITUTIVE_FIELDS,
        OperatorInput,
        OperatorValue,
        is_qualified,
        unrecorded_constitutive_fields,
    )

    complete = dict(
        context_max_technical=262144,
        reasoning_parser={"name": "qwen3"},
        operator_input=OperatorInput(
            values={
                "kv_cache_budget_max_technical": OperatorValue(
                    name="kv_cache_budget_max_technical",
                    value=1399135,
                    unit="tokens",
                    minimum=1,
                    maximum=16777216,
                    entered_at="2026-09-13T12:00:00+00:00",
                )
            }
        ),
    )
    bare = qualification(**complete)
    carried = qualification(
        sequential_ttcr=AP10_SEQUENTIAL_TTCR,
        upstream_primary_metrics=AP10_POINTERS,
        **complete,
    )
    assert is_qualified(bare) is True
    assert is_qualified(carried) is True
    assert unrecorded_constitutive_fields(bare) == unrecorded_constitutive_fields(
        carried
    )
    assert "sequential_ttcr" not in CONSTITUTIVE_FIELDS
    assert "upstream_primary_metrics" not in CONSTITUTIVE_FIELDS


def test_both_new_fields_are_hashed_because_they_are_measurements(store_path):
    """The line WO-15 drew, on the other side of it.

    `qualification_notes` is commentary and sits OUTSIDE the measurement
    identity. These two are not commentary: the pointer decides which number the
    record presents as its headline, and the latency is a measured value. If
    either could move without moving `qualification_identity`, the rendered
    figure could change while the identity claimed the record was unchanged.
    """
    base = qualification()
    assert base.qualification_identity != qualification(
        sequential_ttcr=AP10_SEQUENTIAL_TTCR
    ).qualification_identity
    assert base.qualification_identity != qualification(
        upstream_primary_metrics=AP10_POINTERS
    ).qualification_identity
    # Contrast, restated here so the two rules are readable together.
    assert base.qualification_identity == qualification(
        qualification_notes={"a": "a note is not a measurement"}
    ).qualification_identity


def test_both_new_fields_round_trip_through_the_store(store_path):
    append_record(
        envelope(
            qualification=qualification(
                sequential_ttcr=AP10_SEQUENTIAL_TTCR,
                upstream_primary_metrics=AP10_POINTERS,
            )
        ),
        store_path,
    )
    stored = read_records(store_path)[0]["qualification"]
    assert stored["sequential_ttcr"] == AP10_SEQUENTIAL_TTCR
    assert stored["upstream_primary_metrics"] == AP10_POINTERS
    restored = QualificationRecord.from_dict(stored)
    assert restored.sequential_ttcr.seconds_per_answer == 237.0
    assert restored.sequential_ttcr.wall_seconds == 711.0
    assert restored.upstream_primary_metrics[GPQA]["metric"] == "accuracy"


# BL-152 AP-5. `test_notes_reach_no_write_sheet_and_neither_does_the_latency`
# stood here and is RETIRED with the EC bridge. Its body asserted one thing
# only — that the two AP-10 fields did not appear in a rendered write sheet —
# which is the bridge coupling and nothing else.
#
# Its NAME promised more than it asserted ("no verdict, tier or write sheet
# reads the new fields"), and the store half of that promise is held whole by
# the two tests immediately below, on records these fields actually vary:
#
#   * `..._are_not_constitutive_...` — `is_qualified` and
#     `unrecorded_constitutive_fields` are unchanged by them, and neither field
#     is in `CONSTITUTIVE_FIELDS`. That is "no verdict reads them".
#   * `test_both_new_fields_are_hashed_because_they_are_measurements` — both
#     DO move `qualification_identity`, and `qualification_notes` does not.
#
# Worth writing down because it is the opposite of what the retired name
# suggests: these two are measurements and are hashed. A replacement test
# asserting they left the identity alone would have been false.


def test_the_ledger_legend_explains_which_ttcr_this_is():
    rendered = render_model_ledger(())
    assert "SEQUENTIAL per-answer latency" in rendered
    assert "contains queueing" in rendered


# --- BL-134 AP-10-P WO-19: thinking length on the sequential measurement --------


def test_the_token_count_and_its_per_answer_figure_round_trip(store_path):
    """9334 tokens over 3 answers is 3111.33 per answer, from the measured run."""
    append_record(
        envelope(qualification=qualification(sequential_ttcr=AP10_SEQUENTIAL_TTCR)),
        store_path,
    )
    stored = read_records(store_path)[0]["qualification"]["sequential_ttcr"]
    assert stored["output_tokens"] == 9334
    restored = QualificationRecord.from_dict(
        read_records(store_path)[0]["qualification"]
    ).sequential_ttcr
    assert restored.output_tokens == 9334
    assert restored.output_tokens_per_answer == pytest.approx(3111.333, abs=0.001)
    # Derived, never stored: the dict carries the count and not the quotient.
    assert "output_tokens_per_answer" not in stored


def test_the_measurement_round_trips_without_the_token_count(store_path):
    """Optional means optional: absent is absent, and nothing is derived from it."""
    without = dict(AP10_SEQUENTIAL_TTCR, output_tokens=None)
    append_record(
        envelope(qualification=qualification(sequential_ttcr=without)), store_path
    )
    stored = read_records(store_path)[0]["qualification"]["sequential_ttcr"]
    assert stored["output_tokens"] is None
    restored = QualificationRecord.from_dict(
        read_records(store_path)[0]["qualification"]
    ).sequential_ttcr
    assert restored.output_tokens is None
    assert restored.output_tokens_per_answer is None
    # The latency half is unaffected by the absence of the token half.
    assert restored.seconds_per_answer == 237.0
    assert restored.wall_seconds == 711.0


def test_neither_token_shape_changes_whether_a_record_is_qualified():
    from Gepetto.E3.assessment.records import (
        CONSTITUTIVE_FIELDS,
        OperatorInput,
        OperatorValue,
        is_qualified,
        unrecorded_constitutive_fields,
    )

    complete = dict(
        context_max_technical=262144,
        reasoning_parser={"name": "qwen3"},
        operator_input=OperatorInput(
            values={
                "kv_cache_budget_max_technical": OperatorValue(
                    name="kv_cache_budget_max_technical",
                    value=1399135,
                    unit="tokens",
                    minimum=1,
                    maximum=16777216,
                    entered_at="2026-09-13T12:00:00+00:00",
                )
            }
        ),
    )
    with_tokens = qualification(sequential_ttcr=AP10_SEQUENTIAL_TTCR, **complete)
    without = qualification(
        sequential_ttcr=dict(AP10_SEQUENTIAL_TTCR, output_tokens=None), **complete
    )
    assert is_qualified(with_tokens) is True
    assert is_qualified(without) is True
    assert unrecorded_constitutive_fields(with_tokens) == (
        unrecorded_constitutive_fields(without)
    )
    assert "output_tokens" not in CONSTITUTIVE_FIELDS


def test_the_token_count_is_part_of_the_measurement_identity():
    """Thinking length is measured, so it moves the identity like the latency does."""
    with_tokens = qualification(sequential_ttcr=AP10_SEQUENTIAL_TTCR)
    without = qualification(
        sequential_ttcr=dict(AP10_SEQUENTIAL_TTCR, output_tokens=None)
    )
    assert with_tokens.qualification_identity != without.qualification_identity


@pytest.mark.parametrize("tokens", [0, -1, 1.5, True, "9334"])
def test_a_token_count_that_did_not_measure_a_answer_is_refused(tokens):
    """Zero tokens is not a short answer, it is no answer."""
    with pytest.raises(ContractError, match="output_tokens"):
        qualification(sequential_ttcr=dict(AP10_SEQUENTIAL_TTCR, output_tokens=tokens))


def test_no_ledger_column_was_added_for_thinking_length():
    """MUST 5. The number is recorded; rendering it is a separate decision."""
    header = next(
        line
        for line in render_model_ledger(()).splitlines()
        if line.startswith("| model")
    )
    assert "tokens" not in header
    assert "thinking" not in header.lower()
    columns = [cell.strip() for cell in header.split("|")[1:-1]]
    assert columns == [
        "model",
        "subject",
        "tier",
        # WO-24. A column WAS added -- for the runtime, which the record already
        # held as a required field. This list is the mechanism of the assertion
        # above and not the assertion itself: what it refuses is a column for a
        # number that is recorded and deliberately not rendered.
        "runtime",
        *store.LEDGER_DIMENSIONS,
        "tok/s",
        "TTCR",
        "cap rate",
        "date",
        "notes",
        "ruling",
    ]


# BL-134 AP-11b WO-24: the `runtime` column. Two rows can carry one model
# artifact and differ only in the serving stack they were measured on, and the
# ledger used to render them as two near-identical lines. The record has always
# held `container_image_ref` as a required field; this only surfaces it.


def test_the_ledger_names_the_runtime_directly_after_the_tier(store_path):
    """Header and cell, at the same position, from the record's own field.

    Positional and not a substring search: the row and the header are two lists
    built in two places, and the failure worth catching is not a missing column
    but a column that drifted out of lockstep with its header -- which reads as
    every later cell being labelled by its neighbour.
    """
    append_record(envelope(), store_path)
    rendered = render_model_ledger(read_records(store_path))
    header = next(
        line for line in rendered.splitlines() if line.startswith("| model")
    )
    header_cells = [cell.strip() for cell in header.split("|")[1:-1]]
    row_cells = [cell.strip() for cell in ledger_row(store_path).split("|")[1:-1]]

    assert len(header_cells) == len(row_cells)
    assert header_cells[header_cells.index("tier") + 1] == "runtime"
    runtime_at = header_cells.index("runtime")
    assert row_cells[runtime_at] == "registry/vllm:0.11.0"
    assert row_cells[runtime_at] == qualification().container_image_ref
    # The doc block tells a reader what the column is, so the view explains
    # itself without the store open beside it.
    assert "`runtime` is the record's `container_image_ref`" in rendered


def test_the_runtime_cell_cannot_break_the_table_it_sits_in(store_path):
    """A pipe in the image ref is escaped, not rendered as a cell boundary.

    `container_image_ref` is free text an operator supplies. One unescaped `|`
    would silently shift every cell after it one column left, which is the
    quietest way a generated view can start lying. Cells are therefore counted
    by splitting on UNESCAPED pipes only -- splitting on every pipe would count
    the escape itself as the boundary it exists to prevent.
    """
    append_record(
        envelope(
            qualification=qualification(
                container_image_ref="registry/vllm:0.11.0|tampered"
            )
        ),
        store_path,
    )
    rendered = render_model_ledger(read_records(store_path))
    header = next(
        line for line in rendered.splitlines() if line.startswith("| model")
    )
    row = ledger_row(store_path)
    unescaped = re.compile(r"(?<!\\)\|")
    row_cells = [cell.strip() for cell in unescaped.split(row)[1:-1]]
    header_cells = [cell.strip() for cell in unescaped.split(header)[1:-1]]

    assert len(row_cells) == len(header_cells)
    assert (
        row_cells[header_cells.index("runtime")]
        == "registry/vllm:0.11.0\\|tampered"
    )
