# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L4 Warm Prefill Evaluator"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.L4WarmPrefill"
# FilePath: "Gepetto/E3/llmac/l4_warm_prefill.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The warm-prefill instrument: device agreement against the real descriptor and observation,
#   a two-criterion verdict on whether the declared workload ran, and a deterministic summary
#   derived from the raw trials without replacing them. No threshold, no ranking, no judge.
# Version: "0.1.0"
# DocID: "e3-llmac-l4-warm-prefill-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L4WarmMeasurementV1", "Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""Two criteria, and that is the whole verdict: no measured trial visibly failed, and every one
ended the way the declared workload ends. There is no performance criterion because there is no
threshold -- a warm measurement is a per-combination fact, and a number that decided PASS here
would turn one device's capability into a grade.

Everything else that can go wrong is a refusal, not a FAIL. A device that disagrees with its own
descriptor or observation, two measured trials whose prompts tokenized differently, a runtime
claiming it hit the token cap while reporting fewer tokens: none of these say anything about the
candidate, and scoring them would charge the candidate for the instrument.

`finish_reason` is read as SCHEMA here, and the reasoning is this task's rather than borrowed.
The declared workload runs to the token cap, so `length` is what completion looks like and an
early `stop` means the candidate produced a smaller workload than the one being measured -- a
statement about the shape of what came back, which is what SCHEMA names. The L2 pack reads the
same field as API_PROTOCOL because there an unexpected finish meant nothing arrived at all; here
something arrived and it was the wrong size.

A visible error is API_PROTOCOL and never STREAMING. Telling a broken stream from a rejected
request would mean reading the error text, and this instrument does not parse it: the text is
retained as evidence for a reader, and the class stays at the one claim the record supports.

`attribute` is the only path to a summary. Device agreement is proven first, the verdict second,
and the numbers are derived only for a PASS -- so no caller can reach an aggregate without having
passed the gate that says the aggregate is about the device it claims.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import l4_warm_measurement_v1 as wm
from Gepetto.E3.llmac.ledger import descriptor as device
from Gepetto.E3.llmac.validity import ASSESSMENT_OUTCOMES, FAILURE_CLASSES

TASK_WARM_PREFILL = "L4_WARM_PREFILL"
TASK_KINDS = (TASK_WARM_PREFILL,)

OUTCOME_PASS = "PASS"
OUTCOME_FAIL = "FAIL"
OUTCOMES = (OUTCOME_FAIL, OUTCOME_PASS)

FAIL_API_PROTOCOL = "API_PROTOCOL"
FAIL_SCHEMA = "SCHEMA"

EXPECTATION_FIELDS = ("task_kind", "expected_finish_reason", "expected_output_tokens")

CRITERIA = ("no_visible_error", "finish_reason")

RESULT_FIELDS = ("task_kind", "outcome", "failure_class", "findings", "schema_version")
FINDING_FIELDS = ("criterion", "verdict", "detail")

# Derived per trial, never carried by the record: each is an exact function of the raw
# readings, so a stored copy could only ever disagree with them.
DERIVED_TRIAL_FIELDS = (
    "inter_token_latency_s",
    "decode_tokens_per_s",
    "end_to_end_tokens_per_s",
)

# What a distribution is reported over. Raw first, derived after.
DISTRIBUTION_METRICS = (
    "ttft_s",
    "end_to_end_s",
    "input_tokens",
    "output_tokens",
    "peak_accelerator_memory_bytes",
    "steady_accelerator_memory_bytes",
    "host_memory_bytes",
) + DERIVED_TRIAL_FIELDS

# min, lower median, max -- every reported value is one a trial actually produced. A mean would
# report a number no trial measured, and W3 asks for distributions rather than means anyway.
DISTRIBUTION_STATISTICS = ("min", "median", "max")


class WarmPrefillError(ValueError):
    """The record, the expectation or the device binding cannot be scored. Never a verdict."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WarmPrefillError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """The declared workload. The device is never here: it is per-run, this is per-task."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(EXPECTATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in EXPECTATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["task_kind"] in TASK_KINDS,
        f"{label}.task_kind must be one of {TASK_KINDS}, got {block['task_kind']!r}",
    )
    _require(
        isinstance(block["expected_finish_reason"], str)
        and bool(block["expected_finish_reason"].strip()),
        f"{label}.expected_finish_reason must be a non-empty string",
    )
    _require(
        type(block["expected_output_tokens"]) is int and block["expected_output_tokens"] > 0,
        f"{label}.expected_output_tokens must be a positive integer, got "
        f"{block['expected_output_tokens']!r}",
    )
    return block


def _observe(record):
    """The measurement contract is the only way in. Its refusal becomes ours, cause intact."""
    try:
        return wm.validate(record)
    except wm.L4WarmMeasurementError as exc:
        raise WarmPrefillError(str(exc)) from exc


def _gate_refusal(gate) -> str:
    """The gate's own refusal, with its axes carried through rather than restated."""
    detail = gate.refusal or "the descriptor gate refused the pair"
    if not gate.mismatches:
        return detail
    axes = "; ".join(
        f"{entry.axis}: descriptor expects {entry.expected!r}, observation reads {entry.observed!r}"
        for entry in gate.mismatches
    )
    return f"{detail} ({axes})"


def require_device_agreement(record, *, descriptor, observation) -> dict:
    """The record's declared device against the artifacts it claims to have been measured on.

    Two questions, in order. First, are these the artifacts the record names: the digests are
    recomputed rather than trusted, so a record cannot name a device it never matched. Second,
    do the two artifacts agree with each other -- and that answer is the descriptor gate's, not
    this module's. Axis comparison and the descriptor's observation binding are already defined
    there, and a second copy here would be a second set of rules for one question.

    The binding ref's frozen digest stays the catalog's to check: whether the descriptor is
    authorized is a different question from whether it describes this observation.
    """
    block = _observe(record)["measurement_device"]
    try:
        gate = device.gate_check(descriptor, observation)
    except device.DescriptorError as exc:
        raise WarmPrefillError(f"the supplied device artifacts are not usable: {exc}") from exc

    entry_id, entry_version, _frozen = wm.parse_device_binding_ref(
        block["device_descriptor_binding_ref"]
    )
    _require(
        entry_id == descriptor["device_descriptor_id"]
        and entry_version == descriptor["entry_version"],
        f"the record binds descriptor {entry_id}@{entry_version} and the supplied descriptor is "
        f"{descriptor['device_descriptor_id']}@{descriptor['entry_version']}",
    )
    _require(
        block["descriptor_digest"] == gate.descriptor_digest,
        f"the record names descriptor digest {block['descriptor_digest'][:12]}, the supplied "
        f"descriptor hashes to {gate.descriptor_digest[:12]}",
    )
    _require(
        block["observation_digest"] == gate.observation_digest,
        f"the record names observation digest {block['observation_digest'][:12]}, the supplied "
        f"observation hashes to {gate.observation_digest[:12]}",
    )
    for source, name in ((descriptor, "descriptor"), (observation, "observation")):
        _require(
            source["device_id"] == block["device_id"],
            f"the record was measured on {block['device_id']!r} and the supplied {name} "
            f"describes {source['device_id']!r}",
        )
    # Last, because the two above answer whether this is even the pair the record named.
    _require(gate.passed, f"the descriptor gate refused this pair: {_gate_refusal(gate)}")
    return block


def _require_one_workload(trials) -> None:
    """Two prompts that tokenized differently are two workloads, and never one measurement."""
    counted = [trial for trial in trials if trial["input_tokens"] is not None]
    distinct = sorted({trial["input_tokens"] for trial in counted})
    _require(
        len(distinct) <= 1,
        f"the measured trials report {distinct} input tokens; trials that did not measure the "
        f"same input are not trials of one workload",
    )


def _require_consistent_budget(trials, expectation) -> None:
    wanted_finish = expectation["expected_finish_reason"]
    wanted_tokens = expectation["expected_output_tokens"]
    for trial in trials:
        if trial["finish_reason"] != wanted_finish:
            continue
        _require(
            trial["output_tokens"] == wanted_tokens,
            f"trial {trial['trial_index']} reports finish {wanted_finish!r} with "
            f"{trial['output_tokens']} output tokens against a declared budget of "
            f"{wanted_tokens}; a runtime that says it reached the cap and did not emit it has "
            f"contradicted itself, and neither reading can be attributed to the candidate",
        )


def _finding(criterion, verdict, detail=""):
    return {"criterion": criterion, "verdict": verdict, "detail": detail}


def _result(task_kind, findings, failure_class, record):
    outcome = OUTCOME_FAIL if failure_class else OUTCOME_PASS
    assert outcome in ASSESSMENT_OUTCOMES
    assert failure_class is None or failure_class in FAILURE_CLASSES
    return {
        "task_kind": task_kind,
        "outcome": outcome,
        "failure_class": failure_class,
        "findings": findings,
        "schema_version": record[wm.SCHEMA_FIELD],
    }


def evaluate(record, expectation) -> dict:
    """One raw `l4_warm_measurement@v1` record against one task expectation."""
    block = _observe(record)
    exp = validate_expectation(expectation)
    kind = block["task_kind"]
    _require(
        kind in TASK_KINDS, f"record.task_kind must be one of {TASK_KINDS}, got {kind!r}"
    )
    _require(
        kind == exp["task_kind"],
        f"the record names task {kind!r} and the expectation names {exp['task_kind']!r}; "
        f"an expectation is never applied to another task's record",
    )

    trials = block["measured_trials"]
    # Ahead of every candidate criterion: a record whose trials are not one workload, or whose
    # own accounting contradicts itself, states nothing about the candidate.
    _require_one_workload(trials)
    _require_consistent_budget(trials, exp)

    findings = []

    failed = [trial for trial in trials if trial["visible_error"] is not None]
    if failed:
        first = failed[0]
        findings.append(
            _finding(
                "no_visible_error",
                OUTCOME_FAIL,
                f"trial {first['trial_index']} failed visibly: {first['visible_error']}",
            )
        )
        return _result(kind, findings, FAIL_API_PROTOCOL, block)
    findings.append(_finding("no_visible_error", OUTCOME_PASS))

    wanted = exp["expected_finish_reason"]
    off = next((trial for trial in trials if trial["finish_reason"] != wanted), None)
    if off is not None:
        findings.append(
            _finding(
                "finish_reason",
                OUTCOME_FAIL,
                f"trial {off['trial_index']} expected {wanted!r}, got "
                f"{off['finish_reason']!r} after {off['output_tokens']} output token(s)",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, block)
    findings.append(_finding("finish_reason", OUTCOME_PASS))
    return _result(kind, findings, None, block)


# ==========================================================================
# Derivation -- deterministic, and never a replacement for the raw readings
# ==========================================================================


def derive_trial(trial: dict) -> dict:
    """The three rates a warm trial implies. Exact functions of readings the trial carries."""
    output_tokens = trial["output_tokens"]
    _require(
        trial["visible_error"] is None and output_tokens is not None,
        f"trial {trial['trial_index']} measured nothing and has no rate to derive",
    )
    decode_window = trial["end_to_end_s"] - trial["ttft_s"]
    if output_tokens > 1:
        # The mean gap between consecutive tokens IS the decode window over the gaps, so this
        # is the measured value rather than an estimate of it.
        latency = decode_window / (output_tokens - 1)
        decode_rate = (output_tokens - 1) / decode_window
    else:
        latency = None
        decode_rate = None
    return {
        "trial_index": trial["trial_index"],
        "inter_token_latency_s": latency,
        "decode_tokens_per_s": decode_rate,
        "end_to_end_tokens_per_s": output_tokens / trial["end_to_end_s"],
    }


def _distribution(values: list):
    """min, lower median and max. Every one is a value some trial actually produced."""
    present = sorted(value for value in values if value is not None)
    if not present:
        return None
    return {
        "min": present[0],
        "median": present[(len(present) - 1) // 2],
        "max": present[-1],
    }


def summarize(record) -> dict:
    """Derived warm measurement. Carries the raw trials verbatim; nothing is replaced."""
    block = _observe(record)
    trials = block["measured_trials"]
    failed = [trial["trial_index"] for trial in trials if trial["visible_error"] is not None]
    _require(
        not failed,
        f"trial(s) {failed} failed visibly and measured no timing; a distribution over a "
        f"measurement that did not happen would be a number about nothing",
    )
    derived = [derive_trial(trial) for trial in trials]
    readings = {name: [trial[name] for trial in trials] for name in wm.MEASURED_FIELDS}
    readings.update({name: [entry[name] for entry in derived] for name in DERIVED_TRIAL_FIELDS})
    return {
        "measurement_phase": block["measurement_phase"],
        "measurement_device": dict(block["measurement_device"]),
        "warmup_trial_count": len(block["warmup_trials"]),
        "measured_trial_count": len(trials),
        # Verbatim, beside the summary and never behind it.
        "measured_trials": [dict(trial) for trial in trials],
        "derived_per_trial": derived,
        "distribution": {
            name: _distribution(readings[name]) for name in DISTRIBUTION_METRICS
        },
    }


def attribute(record, expectation, *, descriptor, observation) -> dict:
    """The one path to an attributable warm measurement.

    Device agreement is proven first, the verdict second, and the summary exists only for a
    PASS -- so no caller reaches an aggregate without having passed the gate that says which
    device the aggregate is about, or over a run that did not measure the declared workload.
    """
    require_device_agreement(record, descriptor=descriptor, observation=observation)
    result = evaluate(record, expectation)
    return {
        "result": result,
        "measurement": summarize(record) if result["outcome"] == OUTCOME_PASS else None,
    }
