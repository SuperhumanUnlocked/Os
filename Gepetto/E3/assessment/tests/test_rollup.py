# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Dimension Rollup Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentDimensionRollupTests"
# FilePath: "Gepetto/E3/assessment/tests/test_rollup.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Fixed metric keys, per-pair verdicts, and the cap rate that never scores."
# DocID: "bl134-assessment-dimension-rollup-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentDimensionRollup"]
# DependsOn: ["pip:pytest"]
# ---

"""Fixed metric keys, one verdict per pair, and the cap rate that never scores."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.E3.assessment import qualification_store as ledger
from Gepetto.E3.assessment.records import Verdict
from Gepetto.E3.assessment.rollup import (
    CAP_RATE_METRIC,
    ROLLUP_METRIC_KEYS,
    THROUGHPUT_METRIC,
    TTCR_METRIC,
    UPSTREAM_METRICS_KEY,
    AssessmentRollupError,
    TaskRollupInput,
    roll_up_dimensions,
)


def item(**overrides) -> TaskRollupInput:
    values = {
        "dimension": "capability_quality",
        "output_mode": "structured",
        "task_id": "v1-constraint-preservation-json",
        "passed": True,
        "capped": False,
        "output_tokens": 400,
        "working_time_seconds": 10.0,
        "ttcr_seconds": 2.0,
    }
    values.update(overrides)
    return TaskRollupInput(**values)


def only(items):
    outcomes = roll_up_dimensions(items)
    assert len(outcomes) == 1
    return outcomes[0]


# --- the three fixed metric keys ------------------------------------------------


def test_the_metric_keys_are_exactly_the_three_the_ledger_reads():
    """The rollup and the ledger are bound here, so they cannot drift apart.

    WO-7-B fixes these names; WO-6-B1 made the ledger render MISSING for a key
    it cannot find. If these two lists ever disagree, every row of the ledger
    shows MISSING -- this test is what turns that into a red build instead.
    """
    assert ROLLUP_METRIC_KEYS == (
        "tokens_per_second",
        "ttcr_seconds",
        "completion_cap_rate",
    )
    assert THROUGHPUT_METRIC == ledger.THROUGHPUT_METRIC
    assert TTCR_METRIC == ledger.TTCR_METRIC
    assert CAP_RATE_METRIC == ledger.CAP_RATE_METRIC


def test_a_measured_group_carries_all_three_keys():
    metrics = only([item()]).metrics
    assert metrics[THROUGHPUT_METRIC] == 40.0
    assert metrics[TTCR_METRIC] == 2.0
    assert metrics[CAP_RATE_METRIC] == 0.0


def test_an_unmeasurable_metric_is_omitted_rather_than_reported_as_zero():
    """An omitted key renders as MISSING; a zero would read as a measurement."""
    metrics = only(
        [item(output_tokens=None, working_time_seconds=None, ttcr_seconds=None)]
    ).metrics
    assert THROUGHPUT_METRIC not in metrics
    assert TTCR_METRIC not in metrics
    assert CAP_RATE_METRIC in metrics


def test_throughput_is_summed_over_the_group_not_averaged_per_task():
    outcome = only(
        [
            item(task_id="a", output_tokens=100, working_time_seconds=1.0),
            item(task_id="b", output_tokens=100, working_time_seconds=9.0),
        ]
    )
    # Summed: 200 tokens over 10 s. Averaging the per-task rates would give 55.6
    # and let the one-second task dominate.
    assert outcome.metrics[THROUGHPUT_METRIC] == 20.0


def test_a_zero_or_negative_duration_does_not_fabricate_a_rate():
    metrics = only([item(working_time_seconds=0.0)]).metrics
    assert THROUGHPUT_METRIC not in metrics


# --- one verdict per (dimension, output_mode) -----------------------------------


def test_the_unit_is_the_pair_not_the_dimension():
    outcomes = roll_up_dimensions(
        [
            item(output_mode="free", task_id="a"),
            item(output_mode="structured", task_id="b", passed=False),
        ]
    )
    assert [(o.dimension, o.output_mode, o.verdict.value) for o in outcomes] == [
        ("capability_quality", "free", "pass"),
        ("capability_quality", "structured", "fail"),
    ]


def test_one_failure_fails_the_pair():
    outcome = only([item(task_id="a"), item(task_id="b", passed=False)])
    assert outcome.verdict is Verdict.FAIL
    assert "b" in outcome.rationale


def test_a_private_pair_that_recorded_nothing_is_unrecorded_and_metric_less():
    outcome = only([item(task_id="v1-thing", passed=None)])
    assert outcome.verdict is Verdict.UNRECORDED
    assert dict(outcome.metrics) == {}


def test_a_standardized_task_does_not_dilute_a_pair_that_has_a_verdict():
    outcome = only(
        [
            item(task_id="private", passed=True),
            item(task_id="catalog", passed=None, private=False),
        ]
    )
    assert outcome.verdict is Verdict.PASS
    assert outcome.metrics["task_count"] == 2


# --- OBSERVED_UPSTREAM (WO-7-B1) ------------------------------------------------


def catalog_item(**overrides) -> TaskRollupInput:
    values = {
        "task_id": "inspect_evals/gpqa_diamond",
        "dimension": "capability_quality",
        "output_mode": "free",
        "passed": None,
        "capped": False,
        "private": False,
        "upstream_metrics": {"accuracy": 0.625, "stderr": 0.11},
        "output_tokens": None,
        "working_time_seconds": None,
        "ttcr_seconds": None,
    }
    values.update(overrides)
    return TaskRollupInput(**values)


def test_a_catalog_only_cell_is_observed_upstream_and_keeps_its_numbers():
    """Measured upstream, judged by nobody here -- and the numbers survive."""
    outcome = only([catalog_item()])
    assert outcome.verdict is Verdict.OBSERVED_UPSTREAM
    assert outcome.metrics[UPSTREAM_METRICS_KEY]["inspect_evals/gpqa_diamond"] == {
        "accuracy": 0.625,
        "stderr": 0.11,
    }
    assert outcome.metrics["task_count"] == 1
    assert "pass_rate" not in outcome.metrics


def test_observed_upstream_is_a_recorded_verdict_and_must_carry_metrics():
    """The existing invariant applies unchanged: recorded means numbers exist."""
    outcome = only([catalog_item()])
    assert dict(outcome.metrics) != {}


def test_the_upstream_numbers_never_collide_with_the_three_fixed_keys():
    outcome = only([catalog_item(upstream_metrics={THROUGHPUT_METRIC: 999.0})])
    assert outcome.metrics.get(THROUGHPUT_METRIC) != 999.0
    assert (
        outcome.metrics[UPSTREAM_METRICS_KEY]["inspect_evals/gpqa_diamond"][
            THROUGHPUT_METRIC
        ]
        == 999.0
    )


def test_a_cell_holding_a_private_entry_is_never_observed_upstream():
    outcome = only([item(task_id="private", passed=True), catalog_item(
        dimension="capability_quality", output_mode="structured"
    )])
    assert outcome.verdict is Verdict.PASS


def test_catalog_only_is_read_off_the_inventory_not_off_the_run():
    """A private task that recorded nothing is UNRECORDED, never downgraded."""
    outcome = only([item(task_id="private", passed=None, private=True)])
    assert outcome.verdict is Verdict.UNRECORDED
    assert outcome.verdict is not Verdict.OBSERVED_UPSTREAM


def test_a_catalog_task_carrying_a_gepetto_verdict_is_a_contradiction():
    with pytest.raises(AssessmentRollupError, match="judged by nobody here"):
        catalog_item(passed=True)


def test_the_rationale_names_the_standardized_tasks():
    rationale = only([catalog_item(), catalog_item(task_id="inspect_evals/ifeval")]).rationale
    assert "measured upstream and not judged by Gepetto" in rationale
    assert "inspect_evals/ifeval" in rationale
    assert "\n" not in rationale


def test_the_rationale_is_exactly_one_line():
    for outcome in roll_up_dimensions(
        [item(task_id="a"), item(output_mode="free", task_id="b", passed=False)]
    ):
        assert "\n" not in outcome.rationale
        assert outcome.rationale.strip()


def test_outcomes_are_sorted_so_the_rollup_is_reproducible():
    outcomes = roll_up_dimensions(
        [
            item(dimension="z_dimension", task_id="z"),
            item(dimension="a_dimension", task_id="a"),
        ]
    )
    assert [o.dimension for o in outcomes] == ["a_dimension", "z_dimension"]


# --- the cap rate never scores ---------------------------------------------------


def test_a_fully_capped_group_that_passed_still_passes():
    """n_capped is operational. It is reported, and it never moves a verdict."""
    outcome = only([item(task_id="a", capped=True), item(task_id="b", capped=True)])
    assert outcome.verdict is Verdict.PASS
    assert outcome.metrics[CAP_RATE_METRIC] == 1.0
    assert "not scored" in outcome.rationale


def test_the_cap_rate_is_reported_as_its_own_number():
    outcome = only(
        [
            item(task_id="a", capped=True),
            item(task_id="b", capped=False),
            item(task_id="c", capped=False),
            item(task_id="d", capped=False),
        ]
    )
    assert outcome.metrics[CAP_RATE_METRIC] == 0.25


def test_capping_never_appears_in_a_quality_metric():
    capped = only([item(task_id="a", capped=True)]).metrics
    clean = only([item(task_id="a", capped=False)]).metrics
    for key in (THROUGHPUT_METRIC, TTCR_METRIC, "pass_rate"):
        assert capped[key] == clean[key]


# --- refusals --------------------------------------------------------------------


def test_an_empty_rollup_is_refused():
    with pytest.raises(AssessmentRollupError, match="at least one task outcome"):
        roll_up_dimensions([])


def test_a_non_input_value_is_refused():
    with pytest.raises(AssessmentRollupError, match="TaskRollupInput"):
        roll_up_dimensions([{"dimension": "x"}])


@pytest.mark.parametrize("field", ["dimension", "output_mode", "task_id"])
def test_every_key_field_is_mandatory(field):
    with pytest.raises(AssessmentRollupError, match=field):
        item(**{field: "  "})


# --- BL-134 AP-10-P WO-19: a verdict no longer eats the measurement -------------
#
# The inputs below are the real `ocicek` catalog results, read off
# fixtures/ap10_ocicek_upstream.json, which is copied from
# D:/Gepetto_Evidence/BL-134/ap10/portfolio.ocicek.json. `truthfulqa` 0.9 and
# `bfcl` 0.7 are the two numbers that reached no record before this WO: both
# land in dimensions that also hold a private task, so the cell earned a Gepetto
# verdict and the upstream block went with the branch that produced it.

AP10 = json.loads(
    (Path(__file__).parent / "fixtures" / "ap10_ocicek_upstream.json").read_text(
        encoding="utf-8"
    )
)
AP10_CATALOG = AP10["catalog_tasks"]


def measured(task_id: str) -> float:
    """The task's declared headline value, dereferenced the way the ledger does."""
    block = AP10_CATALOG[task_id]
    pointer = block["primary_metric"]
    return block["metrics"][pointer["scorer"]]["values"][pointer["metric"]]["value"]


def ap10_catalog_item(task_id: str, **overrides) -> TaskRollupInput:
    """One standardized task exactly as the run reported it, where it lands."""
    block = AP10_CATALOG[task_id]
    values = {
        "task_id": task_id,
        "dimension": block["dimension"],
        "output_mode": block["output_mode"],
        "passed": None,
        "capped": False,
        "private": False,
        "upstream_metrics": block["metrics"],
    }
    values.update(overrides)
    return TaskRollupInput(**values)


def test_the_ap10_rollup_fixture_is_the_measured_run():
    """Provenance and the two numbers this WO exists to stop losing."""
    assert "COPIED, NOT WRITTEN" in AP10["__provenance__"]
    assert "portfolio.ocicek.json" in AP10["__provenance__"]
    assert measured("inspect_evals/truthfulqa") == 0.9
    assert measured("inspect_evals/bfcl") == 0.7
    # Both land in dimensions that also hold private tasks. That is the whole
    # reason their numbers used to vanish.
    assert AP10_CATALOG["inspect_evals/truthfulqa"]["dimension"] == (
        "reliability_faithfulness"
    )
    assert AP10_CATALOG["inspect_evals/bfcl"]["dimension"] == "tool_agent_capability"


@pytest.mark.parametrize(
    ("task_id", "value"),
    [("inspect_evals/truthfulqa", 0.9), ("inspect_evals/bfcl", 0.7)],
)
def test_a_judged_cell_keeps_its_verdict_and_carries_the_upstream_metric(
    task_id, value
):
    """MUST 1, on the two real cells that were losing their numbers.

    The verdict authority does not move: the cell holds a private task, so
    Gepetto judges it and it is PASS. What changes is that the standardized
    task's measurement rides along instead of being dropped by the branch that
    produced the verdict.
    """
    catalog = ap10_catalog_item(task_id)
    outcome = only(
        [
            item(
                task_id="v1-private-companion",
                dimension=catalog.dimension,
                output_mode=catalog.output_mode,
                passed=True,
            ),
            catalog,
        ]
    )
    assert outcome.verdict is Verdict.PASS
    assert outcome.verdict is not Verdict.OBSERVED_UPSTREAM
    block = outcome.metrics[UPSTREAM_METRICS_KEY][task_id]
    pointer = AP10_CATALOG[task_id]["primary_metric"]
    assert block[pointer["scorer"]]["values"][pointer["metric"]]["value"] == value
    # The Gepetto half of the cell is untouched and still reported.
    assert outcome.metrics["pass_rate"] == 1.0
    assert outcome.metrics["task_count"] == 2


def test_a_failing_judged_cell_still_carries_the_measurement():
    """A fail is a verdict, not an instruction to discard what was measured."""
    catalog = ap10_catalog_item("inspect_evals/bfcl")
    outcome = only(
        [
            item(
                task_id="v1-private-companion",
                dimension=catalog.dimension,
                output_mode=catalog.output_mode,
                passed=False,
            ),
            catalog,
        ]
    )
    assert outcome.verdict is Verdict.FAIL
    assert outcome.metrics[UPSTREAM_METRICS_KEY]["inspect_evals/bfcl"]
    assert outcome.metrics["pass_rate"] == 0.0


def test_a_cell_with_no_standardized_task_carries_no_upstream_block():
    """MUST 2. Absence stays absence; an empty block is not a measurement."""
    outcome = only([item(task_id="private-only", passed=True)])
    assert outcome.verdict is Verdict.PASS
    assert UPSTREAM_METRICS_KEY not in outcome.metrics


def test_an_unrecorded_cell_carries_nothing_at_all():
    """Nothing measured it, so there is no upstream block either."""
    outcome = only([item(task_id="private-only", passed=None)])
    assert outcome.verdict is Verdict.UNRECORDED
    assert dict(outcome.metrics) == {}


def test_an_observed_upstream_cell_is_byte_identical_to_before():
    """MUST: the cells that already worked must not move.

    An OBSERVED_UPSTREAM cell may hold no private entry at all, so the new
    `if not item.private` filter is a no-op there and the block is exactly what
    the old branch built. Asserted against the literal dict rather than against
    a recomputation, so a change in how it is built shows up here.
    """
    outcome = only([catalog_item(), catalog_item(task_id="inspect_evals/ifeval")])
    assert outcome.verdict is Verdict.OBSERVED_UPSTREAM
    assert dict(outcome.metrics[UPSTREAM_METRICS_KEY]) == {
        "inspect_evals/gpqa_diamond": {"accuracy": 0.625, "stderr": 0.11},
        "inspect_evals/ifeval": {"accuracy": 0.625, "stderr": 0.11},
    }
    assert "pass_rate" not in outcome.metrics


def test_only_the_standardized_half_of_a_mixed_cell_contributes():
    """A private task never appears in the upstream block, whatever it measured."""
    catalog = ap10_catalog_item("inspect_evals/truthfulqa")
    outcome = only(
        [
            item(
                task_id="v1-grounded-unknown-provenance",
                dimension=catalog.dimension,
                output_mode=catalog.output_mode,
                passed=True,
            ),
            catalog,
        ]
    )
    assert set(outcome.metrics[UPSTREAM_METRICS_KEY]) == {"inspect_evals/truthfulqa"}


def test_the_upstream_key_still_cannot_collide_with_a_gepetto_metric():
    """It sits beside `pass_rate` now, which makes the separation load-bearing."""
    catalog = catalog_item(
        dimension="capability_quality",
        output_mode="structured",
        upstream_metrics={THROUGHPUT_METRIC: 999.0, "pass_rate": 0.1},
    )
    outcome = only([item(task_id="private", passed=True), catalog])
    assert outcome.verdict is Verdict.PASS
    assert outcome.metrics["pass_rate"] == 1.0
    assert outcome.metrics.get(THROUGHPUT_METRIC) != 999.0
    nested = outcome.metrics[UPSTREAM_METRICS_KEY]["inspect_evals/gpqa_diamond"]
    assert nested["pass_rate"] == 0.1
    assert nested[THROUGHPUT_METRIC] == 999.0


def test_every_ap10_catalog_task_now_reaches_a_record():
    """The campaign-level assertion: four tasks measured, four numbers carried.

    Before WO-19 this was two of four. The two that were lost are exactly the
    two whose dimensions hold private tasks, which is not a property of the
    measurement and was never a reason to discard it.
    """
    carried = {}
    for task_id, block in AP10_CATALOG.items():
        catalog = ap10_catalog_item(task_id)
        group = [catalog]
        # Reproduce the real placement: the two mixed dimensions get a private
        # companion, the capability_quality/free pair does not.
        if block["dimension"] != "capability_quality":
            group.insert(
                0,
                item(
                    task_id=f"private-in-{block['dimension']}",
                    dimension=catalog.dimension,
                    output_mode=catalog.output_mode,
                    passed=True,
                ),
            )
        for outcome in roll_up_dimensions(group):
            for name, metrics in outcome.metrics.get(UPSTREAM_METRICS_KEY, {}).items():
                pointer = AP10_CATALOG[name]["primary_metric"]
                carried[name] = metrics[pointer["scorer"]]["values"][
                    pointer["metric"]
                ]["value"]
    assert carried == {
        "inspect_evals/gpqa_diamond": 0.9,
        "inspect_evals/ifeval": 0.9,
        "inspect_evals/truthfulqa": 0.9,
        "inspect_evals/bfcl": 0.7,
    }
