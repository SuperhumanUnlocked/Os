"""Everything about a sweep that can be proven without a GPU — which is where a
bug would later cost one.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from Gepetto.E3.assessment.context_sweep import (
    CONTEXT_TASK_ID,
    MAX_BANDS,
    AssessmentSweepError,
    BandOutcome,
    BandResult,
    ContextBand,
    ContextSweepObservation,
    classify_failure,
    context_bands,
    execution_order,
    non_monotonic,
    run_context_sweep,
    usable_band,
    validate_bands,
)
from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentSubject
from Gepetto.E3.assessment.execution import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    UnboundWorkerError,
)
from Gepetto.E3.assessment.inventory import ContextScaleSpec
from Gepetto.E3.assessment.records import ContractError

ENDPOINT = "http://endpoint/v1"


def subject_values(**overrides):
    values = {
        "runtime_profile_id": "sweep-test",
        "device": "test-device",
        "hardware_provenance": {"device_class": "test"},
        "model_artifact": "vendor/model",
        "model_revision": "revision",
        "quantization": None,
        "runtime": "vllm",
        "runtime_version": "0.11.0",
        "container_identity": "registry/runtime@sha256:digest",
        "tool_parser": None,
        "reasoning_parser": None,
        "effective_launch_parameters": {"max_model_len": 32768},
        "sampling_parameters": {"temperature": 0.0},
    }
    values.update(overrides)
    return values


def subject():
    return AssessmentSubject.create(**subject_values())


def band(scale_id: str, repetitions: int, *, ceiling: bool = False) -> ContextBand:
    return ContextBand(
        spec=ContextScaleSpec.create(
            scale_id=scale_id, distractor_repetitions=repetitions
        ),
        ceiling=ceiling,
    )


def ladder(*specs) -> tuple[ContextBand, ...]:
    return tuple(band(*spec) if isinstance(spec, tuple) else spec for spec in specs)


def result_for(scale_id: str, outcome: BandOutcome, **overrides) -> BandResult:
    values = {
        "scale_id": scale_id,
        "distractor_repetitions": 0,
        "rendered_characters": 100,
        "outcome": outcome,
        "ceiling": False,
    }
    values.update(overrides)
    return BandResult(**values)


# A stand-in tokenizer ratio. Deliberately NOT 1: a band's measured tokens and
# its rendered characters must never be able to pass for each other in a test.
TOKENS_PER_CHARACTER = 0.25


def tokens_for(characters: int) -> int:
    return max(1, int(characters * TOKENS_PER_CHARACTER))


class SweepEngine:
    """A fake engine that answers per band: pass, fail, or a raised error.

    `usage=False` stands for a provider that returned no usage block at all --
    the band ran and produced a result, and there is still no token count to
    read.
    """

    def __init__(self, answers, usage=True):
        self.usage = usage
        self.answers = dict(answers)
        self.execute_calls: list[str] = []
        self.deadlines: list = []
        self.preflight_calls = 0

    def preflight_target(self, *, subject, target):
        self.preflight_calls += 1
        return AssessmentExecutionTarget(
            endpoint=target.endpoint,
            api_key=target.api_key,
            provider_model_id="fake-model",
        )

    def validate_target(self, *, subject, target):
        return None

    def recover_completed(self, *, subject, task, target, evidence_dir):
        return None

    def execute(self, *, subject, task, target, evidence_dir, deadline=None):
        scale_id = task.assets["context_scale"]["scale_id"]
        self.execute_calls.append(scale_id)
        # BL-158 WO-1-F6: every band carries its own deadline (the method process wall).
        self.deadlines.append(deadline)
        answer = self.answers.get(scale_id, "pass")
        if isinstance(answer, Exception):
            raise answer
        evidence_dir = Path(evidence_dir)
        evidence_dir.mkdir(parents=True, exist_ok=True)
        log_path = evidence_dir / f"{scale_id}.json"
        log_path.write_bytes(scale_id.encode())
        identity = f"sha256:{hashlib.sha256(log_path.read_bytes()).hexdigest()}"
        # The context oracle compares the assistant text to `task.expected`.
        text = str(task.expected) if answer == "pass" else "the wrong answer"
        semantic = {
            "schema_version": 1,
            "assistant_text": text,
            "tool_calls": [],
            "stop_reason": "stop",
        }
        if self.usage:
            rendered = task.assets["context_scale"]["rendered_characters"]
            semantic["usage"] = {
                "input_tokens": tokens_for(rendered),
                "output_tokens": 8,
                "total_tokens": tokens_for(rendered) + 8,
            }
        return AssessmentResult.create(
            subject=subject,
            task=task,
            observation={"semantic_evidence": semantic},
            output={},
            run_id=f"sweep-{scale_id}",
            started_at="2026-09-12T10:00:00Z",
            completed_at="2026-09-12T10:00:01Z",
            provenance={
                "engine": {"name": "fake"},
                "log": {"format": "json", "identity": identity, "name": log_path.name},
            },
        )


def forbidden_free(kind) -> bool:
    fields = set(kind.__dataclass_fields__)
    return not fields & {"tier", "rejection_cause", "readiness", "verdict"}


def sweep(tmp_path, bands, answers=None, usage=True, **kwargs):
    return run_context_sweep(
        subject=subject(),
        bands=bands,
        endpoint=ENDPOINT,
        evidence_root=tmp_path / "sweep",
        engine=SweepEngine(answers or {}, usage=usage),
        **kwargs,
    )


# --- declared bands are input, never invention ----------------------------------


def test_the_declared_ladder_is_taken_as_given():
    declared = ladder(("b0", 0), ("b1", 5), ("b2", 20))
    assert validate_bands(declared) == declared


def test_at_most_six_bands():
    assert MAX_BANDS == 6
    too_many = ladder(*[(f"b{index}", index) for index in range(7)])
    with pytest.raises(AssessmentSweepError, match="at most 6 bands"):
        validate_bands(too_many)


def test_an_empty_ladder_is_refused():
    with pytest.raises(AssessmentSweepError, match="at least one declared band"):
        validate_bands([])


def test_a_ladder_that_does_not_ascend_is_refused_rather_than_sorted():
    """Silently reordering an operator's declaration would be an invention."""
    with pytest.raises(AssessmentSweepError, match="ascend strictly"):
        validate_bands(ladder(("b1", 20), ("b0", 5)))


def test_a_repeated_rung_size_is_refused():
    with pytest.raises(AssessmentSweepError, match="ascend strictly"):
        validate_bands(ladder(("b0", 5), ("b1", 5)))


def test_a_repeated_scale_id_is_refused():
    with pytest.raises(AssessmentSweepError, match="repeats a band scale_id"):
        validate_bands(
            (band("same", 0), ContextBand(spec=ContextScaleSpec.create(
                scale_id="same", distractor_repetitions=5)))
        )


def test_bands_are_built_from_plain_operator_data():
    built = context_bands(
        [
            {"scale_id": "b0", "distractor_repetitions": 0},
            {"scale_id": "b1", "distractor_repetitions": 30, "ceiling": True},
        ]
    )
    assert [item.scale_id for item in built] == ["b0", "b1"]
    assert [item.ceiling for item in built] == [False, True]


def test_a_malformed_declaration_is_refused():
    with pytest.raises(AssessmentSweepError, match="missing"):
        context_bands([{"scale_id": "b0"}])


# --- ceiling bands run last -----------------------------------------------------


def test_ceiling_bands_run_last_in_the_execution_order():
    declared = (band("b0", 0), band("mid", 10), band("ceiling", 50, ceiling=True))
    assert [item.scale_id for item in execution_order(declared)] == [
        "b0",
        "mid",
        "ceiling",
    ]


def test_a_ceiling_band_declared_in_the_middle_still_runs_last():
    declared = (band("b0", 0), band("ceiling", 10, ceiling=True), band("b2", 50))
    assert [item.scale_id for item in execution_order(declared)] == [
        "b0",
        "b2",
        "ceiling",
    ]


def test_the_sweep_executes_the_cheap_bands_before_the_ceiling(tmp_path):
    """The cheap answers are on the table before the expensive band is risked."""
    engine = SweepEngine({})
    declared = (band("b0", 0), band("ceiling", 10, ceiling=True), band("b2", 20))
    run_context_sweep(
        subject=subject(),
        bands=declared,
        endpoint=ENDPOINT,
        evidence_root=tmp_path / "sweep",
        engine=engine,
    )
    assert engine.execute_calls == ["b0", "b2", "ceiling"]


def test_the_ladder_keeps_its_declared_order_even_though_execution_did_not(tmp_path):
    declared = (band("b0", 0), band("ceiling", 10, ceiling=True), band("b2", 20))
    observation = sweep(tmp_path, declared)
    assert [item.scale_id for item in observation.bands] == ["b0", "ceiling", "b2"]


def test_every_declared_band_runs_even_after_a_failure(tmp_path):
    engine = SweepEngine({"b1": "fail"})
    declared = ladder(("b0", 0), ("b1", 5), ("b2", 20))
    run_context_sweep(
        subject=subject(),
        bands=declared,
        endpoint=ENDPOINT,
        evidence_root=tmp_path / "sweep",
        engine=engine,
    )
    assert sorted(engine.execute_calls) == ["b0", "b1", "b2"]


# --- the usable band ------------------------------------------------------------


def test_the_usable_band_is_the_contiguous_pass_run_from_below():
    """PASS, PASS, FAIL, PASS -> the second band, never the fourth."""
    results = [
        result_for("b0", BandOutcome.PASS),
        result_for("b1", BandOutcome.PASS),
        result_for("b2", BandOutcome.FAIL),
        result_for("b3", BandOutcome.PASS),
    ]
    assert usable_band(results).scale_id == "b1"


def test_an_isolated_pass_above_a_failure_is_not_usable(tmp_path):
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5), ("b2", 10), ("b3", 20)),
        {"b2": "fail"},
    )
    assert observation.usable_band.scale_id == "b1"
    assert observation.bands[3].outcome is BandOutcome.PASS


def test_no_usable_band_when_the_lowest_fails():
    results = [
        result_for("b0", BandOutcome.FAIL),
        result_for("b1", BandOutcome.PASS),
    ]
    assert usable_band(results) is None


def test_every_band_passing_makes_the_top_band_usable():
    results = [result_for(f"b{index}", BandOutcome.PASS) for index in range(3)]
    assert usable_band(results).scale_id == "b2"


# --- non-monotonic ladders are a finding, not a failure -------------------------


def test_a_pass_above_a_failure_is_recorded_as_a_finding(tmp_path):
    observation = sweep(
        tmp_path, ladder(("b0", 0), ("b1", 5), ("b2", 10)), {"b1": "fail"}
    )
    assert observation.non_monotonic_bands == ("b2",)
    assert observation.monotonic is False
    assert any("non-monotonic ladder" in item for item in observation.findings)


def test_a_non_monotonic_ladder_does_not_raise_and_still_reports_a_usable_band(tmp_path):
    observation = sweep(
        tmp_path, ladder(("b0", 0), ("b1", 5), ("b2", 10)), {"b1": "fail"}
    )
    assert isinstance(observation, ContextSweepObservation)
    assert observation.usable_band.scale_id == "b0"


def test_a_monotonic_ladder_reports_no_finding(tmp_path):
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)))
    assert observation.monotonic is True
    assert observation.non_monotonic_bands == ()
    assert observation.findings == ()


def test_non_monotonic_flags_every_pass_above_the_first_failure():
    results = [
        result_for("b0", BandOutcome.PASS),
        result_for("b1", BandOutcome.FAIL),
        result_for("b2", BandOutcome.PASS),
        result_for("b3", BandOutcome.FAIL),
        result_for("b4", BandOutcome.PASS),
    ]
    assert non_monotonic(results) == ("b2", "b4")


# --- OOM is always a band result ------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "CUDA out of memory",
        "torch.OutOfMemoryError: out of memory",
        "the KV cache is exhausted for this request",
        "insufficient memory to serve the request",
    ],
)
def test_an_out_of_memory_message_is_classified_as_oom(message):
    assert classify_failure(AssessmentExecutionError(message)) is BandOutcome.OOM


def test_an_unrelated_failure_is_an_error_not_an_oom():
    assert classify_failure(AssessmentExecutionError("connection reset")) is (
        BandOutcome.ERROR
    )


def test_an_oom_is_found_down_the_cause_chain():
    inner = RuntimeError("CUDA out of memory")
    outer = AssessmentExecutionError("execution failed")
    outer.__cause__ = inner
    assert classify_failure(outer) is BandOutcome.OOM


def test_an_oom_at_a_band_is_a_band_result_and_the_sweep_continues(tmp_path):
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5), ("b2", 10)),
        {"b1": AssessmentExecutionError("CUDA out of memory")},
    )
    assert observation.bands[1].outcome is BandOutcome.OOM
    assert observation.bands[2].outcome is BandOutcome.PASS
    assert observation.usable_band.scale_id == "b0"
    assert any("ran out of memory" in item for item in observation.findings)


def test_an_oom_at_the_lowest_band_is_still_only_a_band_result(tmp_path):
    """PL ruling: an OOM never becomes a verdict about the subject."""
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5)),
        {"b0": AssessmentExecutionError("CUDA out of memory")},
    )
    assert observation.bands[0].outcome is BandOutcome.OOM
    assert observation.usable_band is None
    assert observation.context_ui_max is None
    assert any("never a subject verdict" in item for item in observation.findings)


def test_a_sweep_never_produces_a_readiness_verdict(tmp_path):
    """RUNTIME_INELIGIBLE was a CR2 verdict of the retired V1 record (BL-157 AP-2)
    and is never derived from a sweep."""
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5)),
        {
            "b0": AssessmentExecutionError("CUDA out of memory"),
            "b1": AssessmentExecutionError("CUDA out of memory"),
        },
    )
    exported = observation.to_dict()
    # No verdict value anywhere, and no field that could hold one.
    assert "runtime_ineligible" not in json.dumps(exported)
    for forbidden in ("tier", "rejection_cause", "readiness", "verdict"):
        assert forbidden not in exported
        assert all(forbidden not in band for band in exported["bands"])
        assert not hasattr(observation, forbidden)
    assert forbidden_free(ContextSweepObservation)
    # The findings SAY the word, because saying it is how the ruling is carried:
    # an OOM is a band result and states outright that it is not a readiness call.
    assert any("says nothing about the subject" in item for item in exported["findings"])


def test_a_non_oom_band_error_is_reported_and_does_not_end_the_sweep(tmp_path):
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5), ("b2", 10)),
        {"b1": AssessmentExecutionError("connection reset by peer")},
    )
    assert observation.bands[1].outcome is BandOutcome.ERROR
    assert observation.bands[2].outcome is BandOutcome.PASS
    assert any("could not be measured" in item for item in observation.findings)


# --- context_ui_max -------------------------------------------------------------


def test_context_ui_max_is_the_usable_bands_measured_tokens(tmp_path):
    """Tokens, from the band's own usage -- never its character count."""
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)))
    usable = observation.usable_band

    assert observation.context_ui_max == usable.prompt_tokens
    assert observation.context_ui_max == tokens_for(usable.rendered_characters)
    # Both sizes are recorded and they are not the same number.
    assert observation.context_ui_max != usable.rendered_characters
    assert usable.rendered_characters > 0

    # A derived property: no constructor field, no setter to abuse.
    assert "context_ui_max" not in ContextSweepObservation.__dataclass_fields__
    with pytest.raises(AttributeError):
        observation.context_ui_max = 999


def test_the_observation_has_no_context_max_technical_at_all(tmp_path):
    """MUST 3. Removed, not renamed: a misleading name that still resolves is worse."""
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)))
    assert not hasattr(observation, "context_max_technical")
    assert not hasattr(ContextSweepObservation, "context_max_technical")
    assert "context_max_technical" not in observation.to_dict()


def test_context_ui_max_grows_with_the_usable_band(tmp_path):
    narrow = sweep(tmp_path / "a", ladder(("b0", 0), ("b1", 5)), {"b1": "fail"})
    wide = sweep(tmp_path / "b", ladder(("b0", 0), ("b1", 5)))
    assert wide.context_ui_max > narrow.context_ui_max


def test_context_ui_max_is_none_when_no_band_holds(tmp_path):
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)), {"b0": "fail"})
    assert observation.context_ui_max is None
    assert observation.to_dict()["context_ui_max"] is None


def test_a_band_without_usage_reports_absence_and_not_zero(tmp_path):
    """The band ran, passed, and still produced no token count to read."""
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)), usage=False)

    assert observation.usable_band is not None
    assert observation.usable_band.outcome is BandOutcome.PASS
    assert all(result.prompt_tokens is None for result in observation.bands)
    assert observation.context_ui_max is None
    assert observation.to_dict()["context_ui_max"] is None
    # And nothing reached for the character count to fill the gap.
    assert observation.usable_band.rendered_characters > 0


def test_a_failed_band_carries_no_token_count(tmp_path):
    observation = sweep(
        tmp_path,
        ladder(("b0", 0), ("b1", 5)),
        {"b1": AssessmentExecutionError("CUDA out of memory")},
    )
    oomed = observation.bands[1]
    assert oomed.outcome is BandOutcome.OOM
    assert oomed.prompt_tokens is None
    assert oomed.rendered_characters > 0


def test_a_band_token_count_is_null_or_positive_never_zero():
    """Zero is not a measurement of a prompt; it is refused at construction."""
    assert result_for("b0", BandOutcome.PASS, prompt_tokens=None).prompt_tokens is None
    assert result_for("b0", BandOutcome.PASS, prompt_tokens=7).prompt_tokens == 7
    for refused in (0, -1, 1.5, True):
        with pytest.raises(ContractError, match="not zero"):
            result_for("b0", BandOutcome.PASS, prompt_tokens=refused)


# --- the observation itself -----------------------------------------------------


def test_the_sweep_scales_only_the_admitted_context_task(tmp_path):
    observation = sweep(tmp_path, ladder(("b0", 0), ("b1", 5)))
    assert CONTEXT_TASK_ID == "v1-context-distributed-facts"
    assert len(observation.bands) == 2
    assert observation.subject_identity == subject().subject_identity


def test_the_sweep_identity_covers_the_band_results(tmp_path):
    first = sweep(tmp_path / "a", ladder(("b0", 0), ("b1", 5)))
    second = sweep(tmp_path / "b", ladder(("b0", 0), ("b1", 5)), {"b1": "fail"})
    assert first.sweep_identity != second.sweep_identity
    assert first.sweep_identity.startswith("sha256:")


def test_the_observation_round_trips_to_plain_json(tmp_path):
    exported = sweep(tmp_path, ladder(("b0", 0), ("b1", 5))).to_dict()
    assert json.loads(json.dumps(exported)) == exported
    assert set(exported) == {
        "bands",
        "context_ui_max",
        "findings",
        "monotonic",
        "non_monotonic_bands",
        "subject_identity",
        "sweep_identity",
        "usable_band",
    }


def test_the_sweep_refuses_a_non_subject():
    with pytest.raises(AssessmentSweepError, match="AssessmentSubject"):
        run_context_sweep(
            subject={"not": "a subject"},
            bands=ladder(("b0", 0)),
            endpoint=ENDPOINT,
            evidence_root="ignored",
            engine=SweepEngine({}),
        )


def test_each_band_gets_its_own_evidence_directory(tmp_path):
    sweep(tmp_path, ladder(("b0", 0), ("b1", 5)))
    root = (tmp_path / "sweep").resolve()
    assert sorted(item.name for item in root.iterdir()) == ["b0", "b1"]


def test_an_unbound_worker_ends_the_sweep_instead_of_becoming_a_band(tmp_path):
    """BL-168 AP-4: a worker not bound to the parent's code is no band result."""
    class Unbound(SweepEngine):
        def execute(self, **kwargs):
            raise UnboundWorkerError("UNBOUND_CHILD: test")

    with pytest.raises(UnboundWorkerError):
        run_context_sweep(subject=subject(), bands=ladder(("b0", 0), ("b1", 5)), endpoint=ENDPOINT,
                          evidence_root=tmp_path / "sweep", engine=Unbound({}))
