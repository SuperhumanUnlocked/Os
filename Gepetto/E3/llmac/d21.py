# ---
# Header_Standard: "V1.4"
# Title: "LLMAC D21 Function-Calling Evaluator"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.D21"
# FilePath: "Gepetto/E3/llmac/d21.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The D21 L1 function-calling evaluator: neutral observations plus a versioned probe
#   expectation in, one assessment outcome out. Knows no runtime; a record that cannot
#   answer a criterion yields INDETERMINATE rather than a guess.
# Version: "0.1.0"
# DocID: "4d0b8f37a15e29c6b74f0d3a8e152c9b06d7fa48e1b35c0972d6ea8f41b503c7"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.FcObservationV1", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""Expected name and arguments come from the probe specification; actual ones come only
from persisted v2 observations. There is no third source, so a legacy record can never be
scored PASS on a criterion it never recorded.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.validity import (
    ASSESSMENT_OUTCOMES,
    FAILURE_CLASSES,
    INDETERMINATE_REASONS,
)

OUTCOME_PASS = "PASS"
OUTCOME_FAIL = "FAIL"
OUTCOME_INDETERMINATE = "INDETERMINATE"

REASON_INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"

FAIL_TOOL_SELECTION = "TOOL_SELECTION"
FAIL_TOOL_ARGUMENT = "TOOL_ARGUMENT"
FAIL_PARSER = "PARSER"
FAIL_SCHEMA = "SCHEMA"

FINISH_TOOL_CALLS = "tool_calls"
FINISH_STOP = "stop"

EXPECTATION_FIELDS = ("probe_version", "expected_name", "expected_arguments")

# The D21 pair is exactly these two probes of one version — no duplicate, no extra, no
# missing one. Order of arrival is irrelevant; membership is not.
POSITIVE_SUFFIX = "fc-positive"
NEGATIVE_SUFFIX = "fc-negative"
PAIR_SUFFIXES = (POSITIVE_SUFFIX, NEGATIVE_SUFFIX)


class D21ContractError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise D21ContractError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """What the probe specification asked for. The evaluator invents none of it."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(EXPECTATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in EXPECTATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        isinstance(block["probe_version"], str) and bool(block["probe_version"]),
        f"{label}.probe_version must be a non-empty string",
    )
    _require(
        isinstance(block["expected_name"], str) and bool(block["expected_name"]),
        f"{label}.expected_name must be a non-empty string",
    )
    _require_mapping(block["expected_arguments"], f"{label}.expected_arguments")
    return block


def _finding(criterion, verdict, detail=""):
    return {"criterion": criterion, "verdict": verdict, "detail": detail}


def _arguments_match(expected, actual):
    """Declared arguments must be present and equal; a runtime may add its own defaults."""
    return all(key in actual and actual[key] == value for key, value in expected.items())


def evaluate_positive(observation, expectation):
    """A structured call with the expected name and arguments, no pseudo-call, right finish."""
    findings = []
    if not observation["tool_calls_present"]:
        findings.append(_finding("structured_tool_call", OUTCOME_FAIL, "no structured tool call"))
        return findings, FAIL_TOOL_SELECTION
    findings.append(_finding("structured_tool_call", OUTCOME_PASS))

    if observation["pseudo_call_in_content"]:
        findings.append(_finding("no_pseudo_call", OUTCOME_FAIL, "call text found in content"))
        return findings, FAIL_PARSER
    findings.append(_finding("no_pseudo_call", OUTCOME_PASS))

    if observation["finish_reason"] != FINISH_TOOL_CALLS:
        findings.append(
            _finding("finish_reason", OUTCOME_FAIL, f"expected {FINISH_TOOL_CALLS}, got {observation['finish_reason']!r}")
        )
        return findings, FAIL_SCHEMA
    findings.append(_finding("finish_reason", OUTCOME_PASS))

    if not observation["call_detail_available"]:
        findings.append(
            _finding("expected_call", OUTCOME_INDETERMINATE, "legacy record persists no call name or arguments")
        )
        return findings, None

    calls = observation["tool_calls"]
    named = [call for call in calls if call["name"] == expectation["expected_name"]]
    if not named:
        # A call we could not name and a call to another tool are the same defect here:
        # the runtime did not demonstrably select the tool that was asked for.
        broken = sorted({call["call_status"] for call in calls if call["call_status"] in fc.NAME_DEFECTS})
        offered = ", ".join(sorted(call["name"] for call in calls if call["name"])) or "none"
        detail = (
            f"expected {expectation['expected_name']!r}; unreadable call(s): {', '.join(broken)}"
            if broken
            else f"expected {expectation['expected_name']!r}, called {offered}"
        )
        findings.append(_finding("expected_call", OUTCOME_FAIL, detail))
        return findings, FAIL_TOOL_SELECTION
    findings.append(_finding("expected_call", OUTCOME_PASS))

    readable = [call for call in named if call["call_status"] == fc.CALL_VALID]
    if any(_arguments_match(expectation["expected_arguments"], call["arguments"]) for call in readable):
        findings.append(_finding("expected_arguments", OUTCOME_PASS))
        return findings, None
    defects = sorted({call["call_status"] for call in named if call["call_status"] in fc.ARGUMENT_DEFECTS})
    detail = (
        f"arguments could not be read: {', '.join(defects)}"
        if defects
        else f"expected {expectation['expected_arguments']!r}"
    )
    findings.append(_finding("expected_arguments", OUTCOME_FAIL, detail))
    return findings, FAIL_TOOL_ARGUMENT


def evaluate_negative(observation, _expectation):
    """No call, a clean stop, and an answer that was actually given in some channel."""
    findings = []
    if observation["tool_calls_present"]:
        findings.append(_finding("no_tool_call", OUTCOME_FAIL, "a tool was called for a no-tool prompt"))
        return findings, FAIL_TOOL_SELECTION
    findings.append(_finding("no_tool_call", OUTCOME_PASS))

    if observation["pseudo_call_in_content"]:
        findings.append(_finding("no_pseudo_call", OUTCOME_FAIL, "call text found in content"))
        return findings, FAIL_PARSER
    findings.append(_finding("no_pseudo_call", OUTCOME_PASS))

    if observation["finish_reason"] != FINISH_STOP:
        findings.append(
            _finding("finish_reason", OUTCOME_FAIL, f"expected {FINISH_STOP}, got {observation['finish_reason']!r}")
        )
        return findings, FAIL_SCHEMA
    findings.append(_finding("finish_reason", OUTCOME_PASS))

    if observation["carried_by"] not in fc.CARRIED_BY_ANSWERED:
        findings.append(
            _finding("answer_present", OUTCOME_FAIL, f"carried_by is {observation['carried_by']!r}; nothing was answered")
        )
        return findings, FAIL_SCHEMA
    findings.append(_finding("answer_present", OUTCOME_PASS))
    return findings, None


_EVALUATORS = {fc.KIND_POSITIVE: evaluate_positive, fc.KIND_NEGATIVE: evaluate_negative}


def probe_id_for(expectation, suffix):
    return f"{expectation['probe_version']}:{suffix}"


def kind_of(probe_id, expectation):
    """Derived from the probe id, so a legacy record without `kind` still resolves."""
    for suffix, kind in ((POSITIVE_SUFFIX, fc.KIND_POSITIVE), (NEGATIVE_SUFFIX, fc.KIND_NEGATIVE)):
        if probe_id == probe_id_for(expectation, suffix):
            return kind
    return None


def evaluate_probe(observation, expectation, kind=None):
    """One probe. `kind` may be supplied for a record whose id is not a pair member."""
    _require_mapping(observation, "observation")
    validate_expectation(expectation)
    resolved = kind or kind_of(observation["probe_id"], expectation) or observation.get("kind")
    _require(
        resolved in fc.PROBE_KINDS,
        f"probe kind must be one of {fc.PROBE_KINDS}, got {resolved!r}",
    )
    findings, failure_class = _EVALUATORS[resolved](observation, expectation)
    verdicts = [entry["verdict"] for entry in findings]
    if OUTCOME_FAIL in verdicts:
        outcome, reason = OUTCOME_FAIL, None
    elif OUTCOME_INDETERMINATE in verdicts:
        outcome, reason, failure_class = OUTCOME_INDETERMINATE, REASON_INSUFFICIENT_EVIDENCE, None
    else:
        outcome, reason = OUTCOME_PASS, None
    return {
        "probe_id": observation["probe_id"],
        "kind": resolved,
        "outcome": outcome,
        "failure_class": failure_class,
        "indeterminate_reason": reason,
        "findings": findings,
        "schema_version": observation["schema_version"],
    }


def require_complete_pair(observations, expectation):
    """Exactly one positive and one negative of this probe version, in any input order."""
    validate_expectation(expectation)
    _require(isinstance(observations, (list, tuple)), "observations must be a list")
    wanted = [probe_id_for(expectation, suffix) for suffix in PAIR_SUFFIXES]
    seen = [observation["probe_id"] for observation in observations]

    unknown = sorted({probe_id for probe_id in seen if probe_id not in wanted})
    _require(
        not unknown,
        f"a D21 pair is exactly {wanted}; unexpected probe(s): {', '.join(unknown)}",
    )
    for probe_id in wanted:
        count = seen.count(probe_id)
        _require(count, f"a D21 pair is incomplete without {probe_id}")
        _require(count == 1, f"{probe_id} appears {count} times; a D21 pair holds one of each")
    by_id = {observation["probe_id"]: observation for observation in observations}
    return [by_id[probe_id] for probe_id in wanted]


def evaluate_probe_set(observations, expectation):
    """The D21 verdict for one complete pair: FAIL dominates, then INDETERMINATE, then PASS."""
    ordered = require_complete_pair(observations, expectation)
    results = [
        evaluate_probe(observation, expectation, kind)
        for observation, kind in zip(ordered, (fc.KIND_POSITIVE, fc.KIND_NEGATIVE))
    ]
    outcomes = [entry["outcome"] for entry in results]
    if OUTCOME_FAIL in outcomes:
        failing = next(entry for entry in results if entry["outcome"] == OUTCOME_FAIL)
        outcome, failure_class, reason = OUTCOME_FAIL, failing["failure_class"], None
    elif OUTCOME_INDETERMINATE in outcomes:
        outcome, failure_class, reason = OUTCOME_INDETERMINATE, None, REASON_INSUFFICIENT_EVIDENCE
    else:
        outcome, failure_class, reason = OUTCOME_PASS, None, None
    secondary = sorted({
        entry["failure_class"]
        for entry in results
        if entry["failure_class"] and entry["failure_class"] != failure_class
    })
    assert outcome in ASSESSMENT_OUTCOMES
    assert failure_class is None or failure_class in FAILURE_CLASSES
    assert reason is None or reason in INDETERMINATE_REASONS
    return {
        "outcome": outcome,
        "failure_class": failure_class,
        "secondary_failure_classes": secondary,
        "indeterminate_reason": reason,
        "probe_results": results,
    }
