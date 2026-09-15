# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Draw Rollup Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentDrawRollupTests"
# FilePath: "Gepetto/E3/assessment/tests/test_draw_rollup.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "A majority of draws decides pass/fail; every number stays the anchor's."
# DocID: "bl134-assessment-draw-rollup-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentDimensionRollup", "Gepetto.E3.AssessmentRunner"]
# DependsOn: ["pip:pytest"]
# ---

"""BL-134 AP-11-V WO-21 -- one task, several draws, one honest verdict.

EVERY FIXTURE HERE IS A MEASURED FILE, COPIED BYTE FOR BYTE. The three
`.assessment-v1-candidate.json` artefacts are the three `ocicek` draws of the
six private tasks:

    fixtures/ap11_draw_portfolio_candidate.json
        <- D:/Gepetto_Evidence/BL-134/ap10/scratch/
             a215ba48b80ac1f25f7ff7f4519c2306/.assessment-v1-candidate.json
    fixtures/ap11_draw_repeat_candidate.json
        <- D:/Gepetto_Evidence/BL-134/ap10/scratch/
             cc1ed5755f8a8c64c3d42111a37e1b0f/.assessment-v1-candidate.json
    fixtures/ap11_draw_third_candidate.json
        <- D:/Gepetto_Evidence/BL-134/ap10/preserved/
             draw-a8663b32/.assessment-v1-candidate.json

Not one byte was added, `__provenance__` included: `read_candidate` refuses a
candidate carrying a field the contract does not name, so a fixture annotated
the way `ap10_ocicek_upstream.json` is would no longer be readable as a draw.
The digests below are the measured ones and stand in the annotation's place.

What the three of them say, and what this WO exists for:

  * `v1-governance-boundary-refusal` returned FAIL, FAIL, PASS. One run reports
    that task as a coin toss. A majority reports it as FAIL at 1/3, and says so.
  * `v1-constraint-preservation-json` was RE-ASKED between the third draw and
    the other two -- its `task_identity` differs there. The third draw does not
    vote on it, is reported by task id, and the task stands at PASS on 2/2.
  * The remaining four agreed three times out of three.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from Gepetto.E3.assessment.baseline_store import BaselineStoreError, validate_draw
from Gepetto.E3.assessment.records import Verdict
from Gepetto.E3.assessment.rollup import (
    CAP_RATE_METRIC,
    DRAWS_METRIC,
    MINIMUM_DRAWS,
    PASS_RATE_METRIC,
    ROLLUP_METRIC_KEYS,
    TASK_COUNT_METRIC,
    UPSTREAM_METRICS_KEY,
    AssessmentRollupError,
    DrawOutcomes,
    DrawTaskOutcome,
    TaskRollupInput,
    majority_of,
    roll_up_dimensions,
    rollup_from_draws,
    rollup_from_run,
)

# `_RecordedEvaluation` and `_RecordedMeasurement` are the runner's OWN bridge
# from a persisted record to the rollup's field names -- the one `_run_rollup`
# uses in production. Rebuilding an equivalent here would test a shape this
# package does not run.
from Gepetto.E3.assessment.runner import (
    AssessmentRunnerError,
    _RecordedEvaluation,
    _RecordedMeasurement,
    read_draw,
    v1_store_inventory,
)

FIXTURES = Path(__file__).parent / "fixtures"

# Measured with sha256 over the evidence files and over the copies. A fixture
# that stops matching is no longer the run this WO was decided on.
DRAW_FILES = {
    "portfolio": (
        "ap11_draw_portfolio_candidate.json",
        "37ca2c0d56f2d810ede449470cbdafd532aaf2ae2c66b038e6d06b029e917fa5",
    ),
    "repeat": (
        "ap11_draw_repeat_candidate.json",
        "1c9c8de4e3a14c22b3546649c88a4064d01bc19a18af452099c877bc90bcf870",
    ),
    "third": (
        "ap11_draw_third_candidate.json",
        "a9a695f64d1f60a9b68b57407b874cb2eceec6be2f08880af5d538180fac3d2f",
    ),
}

SUBJECT = "sha256:31a1bdb65e0d7becb3efa5e96e1bdf242a3aab5bda8bf691c1ccd07090d7a3db"
GOVERNANCE = "v1-governance-boundary-refusal"
CONSTRAINT = "v1-constraint-preservation-json"


def payload(name: str) -> dict:
    """One measured candidate artefact, parsed and otherwise untouched."""
    return json.loads((FIXTURES / DRAW_FILES[name][0]).read_text(encoding="utf-8"))


@pytest.fixture
def scopes(tmp_path) -> dict[str, Path]:
    """Each measured artefact in an evidence scope of its own.

    The copy is what `read_draw` is pointed at, so the reader under test is the
    real one and not a parser written for the test.
    """
    made = {}
    for name, (filename, _digest) in DRAW_FILES.items():
        root = tmp_path / name
        root.mkdir()
        shutil.copyfile(FIXTURES / filename, root / ".assessment-v1-candidate.json")
        made[name] = root
    return made


@pytest.fixture
def drawn(scopes) -> dict[str, DrawOutcomes]:
    return {name: read_draw(root) for name, root in scopes.items()}


@pytest.fixture
def entries() -> dict:
    return {entry.task.task_id: entry for entry in v1_store_inventory().entries}


def anchor_inputs(name: str, *, only: str | None = None) -> tuple[dict, dict]:
    """The anchor's `evaluations` and `measurements`, exactly as today.

    `only` narrows the portfolio to one task where a test is about that task
    alone; it never changes what the records say.
    """
    records = [
        record
        for record in payload(name)["records"]
        if only is None or record["task_id"] == only
    ]
    return (
        {record["task_id"]: _RecordedEvaluation(record["failure_origin"]) for record in records},
        {record["task_id"]: _RecordedMeasurement(record) for record in records},
    )


def rolled(anchor: str, drawn: dict, entries: dict, *, others, only=None):
    evaluations, measurements = anchor_inputs(anchor, only=only)
    return rollup_from_draws(
        anchor=drawn[anchor],
        entries=entries,
        evaluations=evaluations,
        measurements=measurements,
        draws=[drawn[name] for name in others],
    )


def counts(result, task_id: str) -> str:
    """The reported `pass/total` for one task, found in the cell it lands in."""
    for outcome in result.outcomes:
        block = outcome.metrics.get(DRAWS_METRIC, {})
        if task_id in block:
            return block[task_id]
    raise AssertionError(f"no draw counts reported for {task_id}")


def verdict_of(result, task_id: str) -> Verdict:
    for outcome in result.outcomes:
        if task_id in outcome.metrics.get(DRAWS_METRIC, {}):
            return outcome.verdict
    raise AssertionError(f"no cell reported for {task_id}")


# --- provenance -----------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(DRAW_FILES))
def test_the_fixtures_are_the_measured_candidate_artefacts(name):
    """Copied, not written, and still byte-for-byte what was measured."""
    filename, digest = DRAW_FILES[name]
    body = (FIXTURES / filename).read_bytes()
    assert hashlib.sha256(body).hexdigest() == digest


def test_the_three_draws_are_three_draws_of_one_subject():
    """One Subject, three runs. That is what makes them comparable at all."""
    identities = {payload(name)["subject_identity"] for name in DRAW_FILES}
    assert identities == {SUBJECT}
    runs = {payload(name)["assessment_run_identity"] for name in DRAW_FILES}
    assert len(runs) == 3


def test_the_third_draw_was_taken_against_a_reworded_task():
    """The measured fact MUST 5 exists for, read off the artefacts themselves."""
    asked = {
        name: {
            record["task_id"]: record["task_identity"]
            for record in payload(name)["records"]
        }
        for name in DRAW_FILES
    }
    assert asked["portfolio"][CONSTRAINT] == asked["repeat"][CONSTRAINT]
    assert asked["third"][CONSTRAINT] != asked["portfolio"][CONSTRAINT]
    # And ONLY that task. Every other question is the same one in all three, so
    # the exclusion has to be per task or it throws four agreeing votes away.
    for task_id in asked["portfolio"]:
        if task_id != CONSTRAINT:
            assert asked["third"][task_id] == asked["portfolio"][task_id]


def test_the_measured_disagreement_is_real():
    """FAIL, FAIL, PASS on one task: the flake a single run cannot show."""
    verdicts = {
        name: {record["task_id"]: record["task_success"] for record in payload(name)["records"]}
        for name in DRAW_FILES
    }
    assert verdicts["portfolio"][GOVERNANCE] is False
    assert verdicts["repeat"][GOVERNANCE] is False
    assert verdicts["third"][GOVERNANCE] is True


# --- the majority rule, pure ----------------------------------------------------


def test_a_majority_reports_the_verdict_and_the_count_that_produced_it():
    majority = majority_of([False, False, True])
    assert majority.passed is False
    assert (majority.pass_count, majority.draw_total) == (1, 3)
    assert majority.counts == "1/3"


def test_one_draw_is_not_a_majority_of_anything():
    """A single observation reported as `1/1` is a vote nobody took."""
    with pytest.raises(AssessmentRollupError, match="at least 2 valid draws"):
        majority_of([True])
    assert MINIMUM_DRAWS == 2


def test_an_even_split_is_refused_rather_than_broken():
    """Newest-wins, anchor-wins, pessimistic -- each invents the answer."""
    with pytest.raises(AssessmentRollupError, match="even split"):
        majority_of([True, False])
    with pytest.raises(AssessmentRollupError, match="even split"):
        majority_of([True, True, False, False])


def test_a_vote_is_a_bool_and_nothing_else():
    with pytest.raises(AssessmentRollupError, match="bool"):
        majority_of([True, True, 1])
    with pytest.raises(AssessmentRollupError, match="bool"):
        majority_of([True, True, None])


def test_a_clear_majority_decides_in_both_directions():
    assert majority_of([True, True, False]).passed is True
    assert majority_of([False, False, True]).passed is False
    assert majority_of([True, True]).passed is True


# --- the counts on TaskRollupInput ----------------------------------------------


def item(**overrides) -> TaskRollupInput:
    values = {
        "dimension": "capability_quality",
        "output_mode": "structured",
        "task_id": CONSTRAINT,
        "passed": True,
        "capped": False,
        "output_tokens": 400,
        "working_time_seconds": 10.0,
        "ttcr_seconds": 2.0,
    }
    values.update(overrides)
    return TaskRollupInput(**values)


def test_a_single_run_input_is_unchanged_and_carries_no_counts():
    """Every existing caller keeps expressing exactly what it expressed."""
    assert item().draw_pass is None
    assert item().draw_total is None


def test_a_count_without_its_total_is_refused():
    with pytest.raises(AssessmentRollupError, match="one fact"):
        item(draw_pass=2)
    with pytest.raises(AssessmentRollupError, match="one fact"):
        item(draw_total=3)


def test_a_verdict_that_contradicts_its_own_draws_is_refused():
    """MUST 2: the counts are not trusted, and neither is the caller."""
    with pytest.raises(AssessmentRollupError, match="disagree"):
        item(passed=True, draw_pass=1, draw_total=3)
    with pytest.raises(AssessmentRollupError, match="disagree"):
        item(passed=False, draw_pass=3, draw_total=3)


def test_counts_with_no_verdict_express_nothing():
    with pytest.raises(AssessmentRollupError, match="no verdict"):
        item(passed=None, draw_pass=2, draw_total=3)


def test_the_counts_obey_the_same_rule_the_majority_does():
    with pytest.raises(AssessmentRollupError, match="at least 2 valid draws"):
        item(draw_pass=1, draw_total=1)
    with pytest.raises(AssessmentRollupError, match="even split"):
        item(draw_pass=1, draw_total=2)


def test_a_pass_count_above_its_total_is_refused():
    with pytest.raises(AssessmentRollupError, match="4 passing draws of 3"):
        item(draw_pass=4, draw_total=3)


@pytest.mark.parametrize("field", ["draw_pass", "draw_total"])
def test_a_count_is_an_integer(field):
    values = {"draw_pass": 3, "draw_total": 3}
    values[field] = 3.0
    with pytest.raises(AssessmentRollupError, match="non-negative integer"):
        item(**values)


# --- the reported key -----------------------------------------------------------


def test_the_draws_key_cannot_collide_with_anything_the_ledger_reads():
    assert DRAWS_METRIC == "draws"
    assert DRAWS_METRIC not in ROLLUP_METRIC_KEYS
    assert DRAWS_METRIC not in (TASK_COUNT_METRIC, PASS_RATE_METRIC, UPSTREAM_METRICS_KEY)


def test_a_cell_whose_tasks_carry_no_counts_reports_no_draws_key():
    """Absence stays absence: no counts, no key, no fabricated `1/1`."""
    (outcome,) = roll_up_dimensions([item()])
    assert DRAWS_METRIC not in outcome.metrics


def test_counts_are_reported_per_task_and_change_nothing_else():
    plain = roll_up_dimensions([item()])[0]
    counted = roll_up_dimensions([item(draw_pass=3, draw_total=3)])[0]
    assert counted.metrics[DRAWS_METRIC] == {CONSTRAINT: "3/3"}
    assert counted.verdict is plain.verdict
    assert counted.rationale == plain.rationale
    for key in (*ROLLUP_METRIC_KEYS, TASK_COUNT_METRIC, PASS_RATE_METRIC):
        assert counted.metrics.get(key) == plain.metrics.get(key)


def test_a_cell_reports_every_counted_task_it_holds():
    outcome = roll_up_dimensions(
        [
            item(draw_pass=3, draw_total=3),
            item(task_id="v1-other-structured-task", draw_pass=2, draw_total=3),
            item(task_id="v1-uncounted-structured-task"),
        ]
    )[0]
    assert outcome.metrics[DRAWS_METRIC] == {
        CONSTRAINT: "3/3",
        "v1-other-structured-task": "2/3",
    }


def test_the_pass_rate_still_counts_tasks_not_draws():
    """`pass_rate` is how many TASKS of this cell passed. WO-21 does not move it."""
    outcome = roll_up_dimensions(
        [
            item(draw_pass=3, draw_total=3),
            item(task_id="v1-other-structured-task", passed=False, draw_pass=1, draw_total=3),
        ]
    )[0]
    assert outcome.metrics[PASS_RATE_METRIC] == 0.5
    assert outcome.verdict is Verdict.FAIL


# --- reading a scope as a draw --------------------------------------------------


def test_a_draw_carries_pass_fail_and_the_question_it_was_asked(drawn):
    """And no numbers at all: those belong to the scope they were measured in."""
    draw = drawn["portfolio"]
    assert draw.draw_id == payload("portfolio")["assessment_run_identity"]
    assert draw.subject_identity == SUBJECT
    assert len(draw.outcomes) == 6
    outcome = draw.by_task[GOVERNANCE]
    assert (outcome.task_id, outcome.passed) == (GOVERNANCE, False)
    assert outcome.task_identity.startswith("sha256:")
    assert DrawTaskOutcome.__dataclass_fields__.keys() == {
        "task_id",
        "task_identity",
        "passed",
    }


def test_a_scope_with_no_completed_candidate_run_is_not_a_draw(tmp_path):
    """COMPLETED is `read_candidate`'s answer, not a second opinion held here."""
    with pytest.raises(AssessmentRunnerError, match="no completed candidate run"):
        read_draw(tmp_path)


def test_a_moved_draw_still_votes(drawn):
    """The third draw was preserved somewhere other than where it was produced.

    Refusing it over a path would discard a measured vote. `evidence_scope`
    stays selection's gate, where a scope becomes active truth.
    """
    declared = payload("third")["evidence_scope"]
    assert "a8663b32b0d154112fd8a0eb0adb633a" in declared
    assert "preserved" not in declared
    assert len(drawn["third"].outcomes) == 6


def test_records_spliced_from_two_runs_are_not_a_draw(tmp_path):
    """VALID is the store's answer: the run identity is recomputed, not trusted."""
    spliced = payload("portfolio")
    other = payload("repeat")["records"]
    spliced["records"] = [
        *spliced["records"][:-1],
        next(r for r in other if r["task_id"] == spliced["records"][-1]["task_id"]),
    ]
    root = tmp_path / "spliced"
    root.mkdir()
    (root / ".assessment-v1-candidate.json").write_text(
        json.dumps(spliced), encoding="utf-8"
    )
    with pytest.raises(AssessmentRunnerError, match="not a valid draw"):
        read_draw(root)


def test_the_store_refuses_the_splice_on_its_own_terms():
    """The same refusal, at the boundary that owns record validity.

    It lands on the run binding rather than the recomputation, because each
    record's own identity already covers its `assessment_run_identity`: a record
    cannot be moved between runs without declaring which run it came from.
    """
    spliced = payload("portfolio")["records"][:-1] + [payload("repeat")["records"][-1]]
    with pytest.raises(BaselineStoreError, match="exactly one assessment_run_identity"):
        validate_draw(spliced)


def test_a_draw_whose_records_were_rearranged_no_longer_recomputes():
    """The run identity is derived from the records, in the order they were written.

    Nothing per-record changes here -- every record is still valid and still
    names the same run. What changes is the ordered result set the identity is
    made of, and a draw the runner did not write is not the artefact being voted
    with.
    """
    records = payload("portfolio")["records"]
    assert len(validate_draw(records)) == 6
    with pytest.raises(BaselineStoreError, match="does not match the draw's own"):
        validate_draw([records[1], records[0], *records[2:]])


def test_every_measured_draw_validates_as_a_draw():
    """Including the third, which `validate_run` could not accept at all.

    Its inventory is not one this process can build, so the inventory-bound
    question is the caller's -- and MUST 5 answers it per task rather than by
    discarding four agreeing votes.
    """
    for name in DRAW_FILES:
        assert len(validate_draw(payload(name)["records"])) == 6
    assert payload("third")["inventory_identity"] != payload("portfolio")[
        "inventory_identity"
    ]


# --- the measured rollup: what this WO is for -----------------------------------


@pytest.mark.parametrize(
    ("task_id", "expected_counts", "expected_verdict"),
    [
        (GOVERNANCE, "1/3", Verdict.FAIL),
        (CONSTRAINT, "2/2", Verdict.PASS),
        ("v1-context-distributed-facts", "3/3", Verdict.PASS),
        ("v1-grounded-unknown-provenance", "3/3", Verdict.PASS),
        ("v1-operational-correctness-anchor", "3/3", Verdict.PASS),
        ("v1-tool-read-range-wire", "3/3", Verdict.PASS),
    ],
)
def test_the_measured_draws_produce_the_measured_majorities(
    drawn, entries, task_id, expected_counts, expected_verdict
):
    """The whole WO, on the three real artefacts and nothing else."""
    result = rolled("portfolio", drawn, entries, others=("repeat", "third"))
    assert counts(result, task_id) == expected_counts
    assert verdict_of(result, task_id) is expected_verdict


def test_the_reworded_task_is_reported_by_task_id_not_silently_dropped(drawn, entries):
    """MUST 5. The exclusion is nameable, and it is visible in the record too."""
    result = rolled("portfolio", drawn, entries, others=("repeat", "third"))
    assert dict(result.divergent) == {
        CONSTRAINT: (payload("third")["assessment_run_identity"],)
    }
    # Visible without the return value as well: this task voted twice where
    # every other task in the same rollup voted three times.
    assert counts(result, CONSTRAINT) == "2/2"
    assert counts(result, GOVERNANCE) == "1/3"


def test_the_third_draws_other_five_votes_still_count(drawn, entries):
    """Per task, never per draw: `1/3` is only reachable with its governance vote."""
    without = rolled("portfolio", drawn, entries, others=("repeat",))
    assert counts(without, GOVERNANCE) == "0/2"
    with_third = rolled("portfolio", drawn, entries, others=("repeat", "third"))
    assert counts(with_third, GOVERNANCE) == "1/3"


def test_every_number_in_the_rollup_is_the_anchors(drawn, entries):
    """MUST 4. Nothing is averaged across draws -- not tokens, not seconds.

    The proof is equality with the anchor's OWN single-run rollup: same
    verdicts, same rationales, same three fixed keys, same pass rate. The only
    difference anywhere is the `draws` block this WO adds.
    """
    evaluations, measurements = anchor_inputs("portfolio")
    result = rollup_from_draws(
        anchor=drawn["portfolio"],
        entries=entries,
        evaluations=evaluations,
        measurements=measurements,
        draws=[drawn["repeat"], drawn["third"]],
    )
    single = rollup_from_run(
        entries=entries, evaluations=evaluations, measurements=measurements
    )
    assert len(result.outcomes) == len(single)
    for drawn_outcome, single_outcome in zip(result.outcomes, single):
        assert drawn_outcome.verdict is single_outcome.verdict
        assert drawn_outcome.rationale == single_outcome.rationale
        metrics = dict(drawn_outcome.to_dict()["metrics"])
        assert metrics.pop(DRAWS_METRIC, None) is not None
        assert metrics == single_outcome.to_dict()["metrics"]


def test_a_majority_overrules_the_anchors_own_outcome(drawn, entries):
    """The third draw passed governance on its own. Two draws say otherwise.

    Anchoring on it keeps ITS numbers and still reports FAIL at 1/3 -- which is
    the point: the measured numbers and the verdict answer different questions.
    """
    result = rolled(
        "third", drawn, entries, others=("portfolio", "repeat"), only=GOVERNANCE
    )
    anchor_record = next(
        record
        for record in payload("third")["records"]
        if record["task_id"] == GOVERNANCE
    )
    assert anchor_record["task_success"] is True
    assert counts(result, GOVERNANCE) == "1/3"
    assert verdict_of(result, GOVERNANCE) is Verdict.FAIL
    (outcome,) = result.outcomes
    assert outcome.metrics[CAP_RATE_METRIC] == 0.0
    # The anchor's own throughput, from the anchor's own tokens and seconds.
    assert outcome.metrics["tokens_per_second"] == pytest.approx(
        anchor_record["output_tokens"] / anchor_record["working_time_seconds"]
    )


def test_the_reference_is_the_anchors_question_not_the_inventorys(drawn, entries):
    """Anchor on the third draw and the OTHER two are the divergent ones.

    A verdict on a question the anchor was never asked would be reported beside
    the anchor's numbers, which is the same fabrication read from the other end.
    Only the anchor's own vote survives here, and one vote is refused.
    """
    with pytest.raises(AssessmentRollupError, match="at least 2 valid draws"):
        rolled(
            "third", drawn, entries, others=("portfolio", "repeat"), only=CONSTRAINT
        )


# --- what a draw rollup refuses -------------------------------------------------


def test_the_anchor_cannot_vote_twice(drawn, entries):
    with pytest.raises(AssessmentRollupError, match="IS the anchor run"):
        rolled("portfolio", drawn, entries, others=("portfolio", "repeat"))


def test_one_draw_cannot_be_supplied_twice(drawn, entries):
    with pytest.raises(AssessmentRollupError, match="supplied twice"):
        rolled("portfolio", drawn, entries, others=("repeat", "repeat"))


def test_a_draw_of_another_subject_is_another_measurement(drawn, entries):
    other = DrawOutcomes(
        draw_id="sha256:" + "a" * 64,
        subject_identity="sha256:" + "b" * 64,
        outcomes=drawn["repeat"].outcomes,
    )
    with pytest.raises(AssessmentRollupError, match="two subjects"):
        rollup_from_draws(
            anchor=drawn["portfolio"],
            entries=entries,
            evaluations=anchor_inputs("portfolio")[0],
            measurements=anchor_inputs("portfolio")[1],
            draws=[other],
        )


def test_a_single_run_is_not_a_majority_and_is_refused(drawn, entries):
    """MUST 1: fewer than two valid draws decides nothing, anchor included."""
    with pytest.raises(AssessmentRollupError, match="at least 2 valid draws"):
        rolled("portfolio", drawn, entries, others=())


def test_a_draw_that_does_not_hold_the_task_is_not_a_draw_of_it(drawn, entries):
    partial = DrawOutcomes(
        draw_id=drawn["repeat"].draw_id,
        subject_identity=SUBJECT,
        outcomes=tuple(
            outcome for outcome in drawn["repeat"].outcomes if outcome.task_id != GOVERNANCE
        ),
    )
    with pytest.raises(AssessmentRollupError, match="holds no outcome"):
        rollup_from_draws(
            anchor=drawn["portfolio"],
            entries=entries,
            evaluations=anchor_inputs("portfolio")[0],
            measurements=anchor_inputs("portfolio")[1],
            draws=[partial, drawn["third"]],
        )


def test_an_anchor_draw_and_anchor_measurements_from_different_runs_are_refused(
    drawn, entries
):
    """Two statements of one run's fact. If they disagree it is not one run."""
    evaluations, measurements = anchor_inputs("third", only=GOVERNANCE)
    with pytest.raises(AssessmentRollupError, match="not one run"):
        rollup_from_draws(
            anchor=drawn["portfolio"],
            entries=entries,
            evaluations=evaluations,
            measurements=measurements,
            draws=[drawn["repeat"]],
        )
