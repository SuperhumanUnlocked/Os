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
