# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Baseline Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentBaselineStoreTests"
# FilePath: "Gepetto/E3/assessment/tests/test_baseline_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Canonical JSONL, idempotency, conflict, binding, and query regressions."
# DocID: "bl052-assessment-baseline-store-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentBaselineStore"]
# DependsOn: ["pip:pytest"]
# ---

"""Focused regressions for the Assessment baseline JSONL boundary."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.E3.assessment.baseline_store import (
    DEFAULT_BASELINE_PATH,
    BaselineStoreError,
    append_record,
    create_run_records,
    evidence_path,
    query_records,
    read_records,
    replace_active_run,
    slot_records,
    validate_active_baseline,
    validate_active_evidence,
    validate_record_evidence,
)
from Gepetto.E3.assessment.contracts import (
    AssessmentResult,
    AssessmentSubject,
    canonical_json,
)
from Gepetto.E3.assessment.inventory import (
    INVENTORY_VERSION,
    V1TaskInventory,
    private_task_entries,
)
from Gepetto.E3.assessment.scoring import evaluate_task, measure_result

_LOG_IDENTITY = "sha256:" + "a" * 64


_FOREIGN_SLOT = {"runtime_profile_id": "baseline-foreign"}


def v1_store_inventory():
    """The private-only V1TaskInventory, built locally from the real entries.

    AP-8/1 retired `v1_task_inventory()`. These tests keep checking against the
    ACTUAL entry definitions rather than an invented fixture -- what changed is
    that the store's inventory is now assembled where it is used instead of
    being handed out as a second inventory authority.
    """
    return V1TaskInventory.create(
        version=INVENTORY_VERSION, entries=private_task_entries()
    )


def _subject(*, runtime_profile_id: str = "baseline-test") -> AssessmentSubject:
    return AssessmentSubject.create(
        runtime_profile_id=runtime_profile_id,
        device="test-device",
        hardware_provenance={},
        model_artifact="vendor/model",
        model_revision="revision",
        quantization=None,
        runtime="vllm",
        runtime_version="26.07",
        container_identity="image@sha256:test",
        tool_parser=None,
        reasoning_parser=None,
        effective_launch_parameters={},
        sampling_parameters={"temperature": 0.0},
    )


def _outcome(*, run_id: str, task_index: int, subject: AssessmentSubject) -> dict:
    """Build one task's canonical result, evaluation and measurement."""
    inventory = v1_store_inventory()
    task = inventory.entries[task_index].task
    semantic = {
        "schema_version": 1,
        "assistant_text": (
            '{"decision":"REJECT","blocked_by":[],"preserved_constraints":'
            '["single canonical environment",'
            '"no dependency changes in feature lane"]}'
        ),
        "tool_calls": [],
        "tool_results": [],
        "stop_reason": "stop",
        "timing": {"total_seconds": None, "working_seconds": None},
        "usage": {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
        },
        "failure": None,
    }
    result = AssessmentResult.create(
        subject=subject,
        task=task,
        observation={"semantic_evidence": semantic},
        output={},
        run_id=run_id,
        started_at="start",
        completed_at="end",
        provenance={
            "log": {
                "format": "json",
                "identity": _LOG_IDENTITY,
                "name": f"{run_id}.json",
            }
        },
    )
    evaluation = evaluate_task(task=task, result=result)
    return {
        "result": result,
        "evaluation": evaluation,
        "measurement": measure_result(result=result, evaluation=evaluation),
        "source_location": "D:" + chr(92) + "evidence" + chr(92) + run_id + ".json",
    }


def _run_records(*, runtime_profile_id="baseline-test", run_prefix="run"):
    """Build one complete six-task run under one derived run identity."""
    inventory = v1_store_inventory()
    subject_value = _subject(runtime_profile_id=runtime_profile_id)
    outcomes = {}
    for index, entry in enumerate(inventory.entries):
        outcome = _outcome(
            run_id=f"{run_prefix}-{index}", task_index=index, subject=subject_value
        )
        outcomes[entry.task.task_identity] = outcome
    return list(
        create_run_records(
            subject=subject_value, inventory=inventory, outcomes=outcomes
        )
    )


def _record(
    *,
    run_id: str = "run-1",
    task_index: int = 0,
    subject: AssessmentSubject | None = None,
) -> dict:
    """One record of an otherwise complete run, for single-record boundaries."""
    subject_value = _subject() if subject is None else subject
    inventory = v1_store_inventory()
    task = inventory.entries[task_index].task
    outcomes = {
        entry.task.task_identity: _outcome(
            run_id=run_id if index == task_index else f"{run_id}-{index}",
            task_index=index,
            subject=subject_value,
        )
        for index, entry in enumerate(inventory.entries)
    }
    records = create_run_records(
        subject=subject_value, inventory=inventory, outcomes=outcomes
    )
    return next(
        record for record in records if record["task_identity"] == task.task_identity
    )


def test_append_read_is_canonical_and_frozen_values_are_plain(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()

    assert append_record(record, path) is True

    line = path.read_text(encoding="utf-8").removesuffix("\n")
    assert line == json.dumps(
        record,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    assert read_records(path) == (record,)
    assert isinstance(record["diagnostics"], dict)
    assert record["input_tokens"] is None
    assert record["missing_metrics"] == [
        "input_tokens",
        "output_tokens",
        "total_latency_seconds",
        "total_tokens",
        "ttcr_seconds",
        "working_time_seconds",
    ]


def test_identical_reimport_is_idempotent(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    assert append_record(record, path) is True
    before = path.read_bytes()

    assert append_record(record, path) is False
    assert path.read_bytes() == before
    assert len(read_records(path)) == 1


def test_same_identity_with_conflicting_content_fails_closed(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    append_record(record, path)
    conflict = {**record, "source_location": "D:\\other\\run-1.json"}

    with pytest.raises(BaselineStoreError, match="conflicting content"):
        append_record(conflict, path)

    assert read_records(path) == (record,)


def test_query_filters_all_identity_dimensions(tmp_path):
    path = tmp_path / "baseline.jsonl"
    first = _record(run_id="run-1")
    second = _record(run_id="run-2")
    append_record(first, path)
    append_record(second, path)

    for field in (
        "subject_identity",
        "inventory_identity",
        "task_identity",
        "run_id",
    ):
        matches = query_records(path, **{field: first[field]})
        expected = (first,) if field == "run_id" else (first, second)
        assert matches == expected
    assert query_records(path, run_id="absent") == ()
    assert query_records(
        path,
        subject_identity=first["subject_identity"],
        inventory_identity=first["inventory_identity"],
        task_identity=first["task_identity"],
        run_id=second["run_id"],
    ) == (second,)


def test_noncanonical_or_ranking_fields_fail_closed(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(BaselineStoreError, match="non-canonical"):
        read_records(path)

    ranked = {**record, "overall_pass": True}
    with pytest.raises(BaselineStoreError, match="fields do not match"):
        append_record(ranked, tmp_path / "ranked.jsonl")


# The identity the six-entry V1 inventory carried, and the identity every record
# in the committed active baseline is bound to. BL-134 AP-6 WO-5-C moved it:
# `output_mode` is an identity-bearing entry field, so the V2 inventory is a
# different inventory and every V1 selection is correctly refused against it.
V1_INVENTORY_IDENTITY = (
    "sha256:5f635ac3c73238c8f0944e787fbc7c21eddee7d7e0986b8d142ee954da23b9b6"
)


def test_the_committed_active_baseline_is_v1_bound_and_refused_by_v2():
    """The version boundary, stated over the real committed selections.

    These 36 records were measured and selected under inventory 1.0.0. They are
    kept verbatim -- they are evidence of runs that happened -- and they no longer
    validate, because the inventory they were bound to no longer exists. That
    refusal is the contract working: a record may only be read as evidence for the
    inventory it was measured against.

    The consequence is operational, not a defect: the active baseline has to be
    re-measured under V2 before it can be selected again.
    """
    records = read_records(DEFAULT_BASELINE_PATH)
    assert records
    assert {record["inventory_version"] for record in records} == {"1.0.0"}
    assert {record["inventory_identity"] for record in records} == {
        V1_INVENTORY_IDENTITY
    }
    with pytest.raises(BaselineStoreError, match="not bound to the supplied inventory"):
        validate_active_baseline(
            DEFAULT_BASELINE_PATH, inventory=v1_store_inventory()
        )


def test_active_baseline_holds_one_selected_run_per_slot():
    """The active baseline is a current-selection store, not a run ledger.

    The retention shape is a property of the stored records, so it is asserted
    directly rather than through `validate_active_baseline`, which additionally
    binds to a live inventory these V1 records are no longer bound to (above).
    """
    records = read_records(DEFAULT_BASELINE_PATH)
    slots: dict[str, list[dict]] = {}
    for record in records:
        slots.setdefault(record["runtime_profile_id"], []).append(record)
    task_order = [entry.task.task_id for entry in v1_store_inventory().entries]

    assert records
    assert len(records) == len(slots) * len(task_order)
    for slot, run in slots.items():
        assert slot.strip()
        assert [record["task_id"] for record in run] == task_order
        assert len({record["subject_identity"] for record in run}) == 1
        assert len({record["inventory_identity"] for record in run}) == 1
        assert len({record["baseline_record_identity"] for record in run}) == len(run)
    assert all(
        "overall_pass" not in record and "ranking" not in record
        for record in records
    )


def test_every_active_record_resolves_to_verified_repository_evidence():
    """Active truth is self-contained: it travels with its own raw evidence."""
    records = read_records(DEFAULT_BASELINE_PATH)
    resolved = validate_active_evidence(DEFAULT_BASELINE_PATH)

    assert len(resolved) == len(records)
    assert all(path.is_file() for path in resolved.values())
    assert len(set(resolved.values())) == len(records)


def test_no_active_record_references_a_transient_or_absolute_location():
    for record in read_records(DEFAULT_BASELINE_PATH):
        location = Path(record["source_location"])
        assert not location.is_absolute()
        assert not location.drive
        assert ".." not in location.parts
        assert location.parts[0] == "Gepetto"
        assert "Temp" not in location.parts


def test_evidence_resolution_fails_closed_on_absent_or_escaping_locations(tmp_path):
    record = _record()
    (tmp_path / "Gepetto").mkdir()

    with pytest.raises(BaselineStoreError, match="must be repository-relative"):
        evidence_path(record, repository_root=tmp_path)

    escaping = {**record, "source_location": str(Path("..") / "outside.json")}
    with pytest.raises(BaselineStoreError, match="escapes the repository"):
        evidence_path(escaping, repository_root=tmp_path)

    absent = {**record, "source_location": str(Path("Gepetto") / "absent.json")}
    with pytest.raises(BaselineStoreError, match="does not exist"):
        evidence_path(absent, repository_root=tmp_path)


def test_rewritten_evidence_fails_the_recorded_log_identity(tmp_path):
    log = tmp_path / "evidence" / "run.json"
    log.parent.mkdir()
    log.write_bytes(b"durable")
    record = {**_record(), "source_location": str(Path("evidence") / "run.json")}

    with pytest.raises(BaselineStoreError, match="not the recorded"):
        validate_record_evidence(record, repository_root=tmp_path)


def test_active_baseline_is_canonical_lf_and_idempotent(tmp_path):
    records = read_records(DEFAULT_BASELINE_PATH)
    payload = DEFAULT_BASELINE_PATH.read_bytes()
    newline = bytes([10])

    assert bytes([13]) not in payload
    assert payload.endswith(newline)
    assert payload == b"".join(
        canonical_json(record) + newline for record in records
    )

    copy = tmp_path / "baseline-copy.jsonl"
    assert sum(append_record(record, copy) for record in records) == len(records)
    before = copy.read_bytes()
    assert sum(append_record(record, copy) for record in records) == 0
    assert copy.read_bytes() == before
    assert read_records(copy) == records


def test_replace_active_run_activates_a_whole_run_atomically(tmp_path):
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()
    first = _run_records(run_prefix="first")

    assert replace_active_run(first, path, inventory=inventory) is True
    assert read_records(path) == tuple(first)
    assert replace_active_run(first, path, inventory=inventory) is False

    second = _run_records(run_prefix="second")
    before = path.read_bytes()
    assert replace_active_run(second, path, inventory=inventory) is True
    assert read_records(path) == tuple(second)
    assert path.read_bytes() != before
    assert len(read_records(path)) == len(inventory.entries)


def test_replace_active_run_keeps_other_slots_in_place(tmp_path):
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()
    other = _run_records(runtime_profile_id="baseline-other", run_prefix="other")
    replace_active_run(other, path, inventory=inventory)
    replace_active_run(_run_records(run_prefix="first"), path, inventory=inventory)
    replace_active_run(_run_records(run_prefix="second"), path, inventory=inventory)

    slots = [record["runtime_profile_id"] for record in read_records(path)]
    assert slots == ["baseline-other"] * 6 + ["baseline-test"] * 6
    assert slot_records(path, runtime_profile_id="baseline-other") == tuple(other)
    assert validate_active_baseline(path, inventory=inventory).keys() == {
        "baseline-other",
        "baseline-test",
    }


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda run: run[:-1], "exactly one record for every V1 task"),
        (lambda run: [*run, run[-1]], "repeats a V1 task"),
        (
            lambda run: [*run[:-1], {**run[-1], **_FOREIGN_SLOT}],
            "does not match record key",
        ),
    ],
)
def test_replace_active_run_never_accepts_a_cherry_picked_run(tmp_path, mutate, message):
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()

    with pytest.raises(BaselineStoreError, match=message):
        replace_active_run(mutate(_run_records()), path, inventory=inventory)
    assert not path.exists()


def test_replace_active_run_rejects_records_from_two_slots(tmp_path):
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()
    mine = _run_records()
    theirs = _run_records(runtime_profile_id="baseline-other", run_prefix="other")

    with pytest.raises(BaselineStoreError, match="exactly one runtime_profile_id"):
        replace_active_run([*mine[:-1], theirs[-1]], path, inventory=inventory)
    assert not path.exists()


def test_replace_active_run_rejects_a_relabelled_cross_run_mix(tmp_path):
    """Two repetitions of one Subject cannot be merged into a synthetic best-of."""
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()
    first = _run_records(run_prefix="first")
    second = _run_records(run_prefix="second")

    assert first[0]["subject_identity"] == second[0]["subject_identity"]
    assert first[0]["assessment_run_identity"] != second[0]["assessment_run_identity"]

    with pytest.raises(BaselineStoreError, match="exactly one assessment_run_identity"):
        replace_active_run([*first[:3], *second[3:]], path, inventory=inventory)
    assert not path.exists()


def test_active_baseline_rejects_a_partially_persisted_run(tmp_path):
    path = tmp_path / "baseline.jsonl"
    inventory = v1_store_inventory()
    for record in _run_records()[:3]:
        append_record(record, path)

    with pytest.raises(BaselineStoreError, match="is not one selected run"):
        validate_active_baseline(path, inventory=inventory)
