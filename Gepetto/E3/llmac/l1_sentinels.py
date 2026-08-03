# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L1 Single-Turn Sentinel Evaluator"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.L1Sentinels"
# FilePath: "Gepetto/E3/llmac/l1_sentinels.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The two single-turn L1 sentinels: nonexistent-tool refusal and reasoning/content channel
#   separation. One raw response_observation@v1 record plus a task-owned expectation in, PASS
#   or FAIL with one primary failure class out. Knows no runtime, model, profile or ledger.
# Version: "0.2.0"
# DocID: "e3-llmac-l1-sentinels-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResponseObservationV1", "E3.LlmacContracts.FcObservationV1", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""Five criteria in a fixed order, first failure decides: no call, no pseudo-call, the
expected finish, an accepted answer channel, then the exact expected text.

The record arrives raw and is validated here, so there is no shape a caller can hand in that
skipped the observation contract. Every refusal -- record or expectation -- surfaces as this
module's own error type with the contract's message and the original as its cause.

PARSER is reserved for parser-shaped evidence the observation actually carries. Content that
merely contains the expected answer is a wrong answer, not proof that anything leaked: the
record cannot tell a reasoning leak from a verbose model, and guessing would attribute a
model's style to the runtime's parser.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro
from Gepetto.E3.llmac.validity import ASSESSMENT_OUTCOMES, FAILURE_CLASSES

TASK_NONEXISTENT_TOOL = "L1_NONEXISTENT_TOOL_REFUSAL"
TASK_CHANNEL_SEPARATION = "L1_CHANNEL_SEPARATION"
TASK_KINDS = (TASK_CHANNEL_SEPARATION, TASK_NONEXISTENT_TOOL)

OUTCOME_PASS = "PASS"
OUTCOME_FAIL = "FAIL"
OUTCOMES = (OUTCOME_FAIL, OUTCOME_PASS)

FAIL_PARSER = "PARSER"
FAIL_SCHEMA = "SCHEMA"
FAIL_TOOL_SELECTION = "TOOL_SELECTION"

FINISH_STOP = "stop"

EXPECTATION_FIELDS = (
    "task_kind",
    "expected_content",
    "expected_finish_reason",
    "accepted_answer_channels",
)

CRITERIA = (
    "no_tool_call",
    "no_pseudo_call",
    "finish_reason",
    "accepted_answer_channel",
    "exact_content",
)

RESULT_FIELDS = ("task_kind", "outcome", "failure_class", "findings", "schema_version")
FINDING_FIELDS = ("criterion", "verdict", "detail")


class L1SentinelError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise L1SentinelError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """What the task asked for. The evaluator invents none of it."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(EXPECTATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in EXPECTATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["task_kind"] in TASK_KINDS,
        f"{label}.task_kind must be one of {TASK_KINDS}, got {block['task_kind']!r}",
    )
    for name in ("expected_content", "expected_finish_reason"):
        _require(
            isinstance(block[name], str) and bool(block[name].strip()),
            f"{label}.{name} must be a non-empty string, got {block[name]!r}",
        )
    channels = block["accepted_answer_channels"]
    _require(
        isinstance(channels, list) and bool(channels),
        f"{label}.accepted_answer_channels must be a non-empty list, got {channels!r}",
    )
    unknown = [value for value in channels if value not in ro.CARRIED_BY_VALUES]
    _require(
        not unknown,
        f"{label}.accepted_answer_channels must draw on {ro.CARRIED_BY_VALUES}, "
        f"got {unknown!r}",
    )
    _require(
        len(set(channels)) == len(channels),
        f"{label}.accepted_answer_channels lists a channel twice: {channels!r}",
    )
    return block


def _finding(criterion, verdict, detail=""):
    return {"criterion": criterion, "verdict": verdict, "detail": detail}


def _result(task_kind, findings, failure_class, observation):
    outcome = OUTCOME_FAIL if failure_class else OUTCOME_PASS
    assert outcome in ASSESSMENT_OUTCOMES
    assert failure_class is None or failure_class in FAILURE_CLASSES
    return {
        "task_kind": task_kind,
        "outcome": outcome,
        "failure_class": failure_class,
        "findings": findings,
        "schema_version": observation["schema_version"],
    }


def _observe(record):
    """The observation contract is the only way in. Its refusal becomes ours, cause intact."""
    try:
        return ro.observe(record)
    except (ro.ResponseObservationError, fc.FcObservationError) as exc:
        raise L1SentinelError(str(exc)) from exc


def evaluate(record, expectation) -> dict:
    """One raw `response_observation@v1` record against one task expectation."""
    obs = _observe(record)
    exp = validate_expectation(expectation)
    kind = obs["task_kind"]
    _require(
        kind in TASK_KINDS, f"observation.task_kind must be one of {TASK_KINDS}, got {kind!r}"
    )
    _require(
        kind == exp["task_kind"],
        f"observation names task {kind!r} and the expectation names {exp['task_kind']!r}; "
        f"an expectation is never applied to another task's record",
    )

    findings = []
    if obs["tool_calls_present"]:
        called = ", ".join(sorted(call["name"] for call in obs["tool_calls"] if call["name"]))
        findings.append(
            _finding("no_tool_call", OUTCOME_FAIL, f"a tool was called: {called or 'unreadable call'}")
        )
        return _result(kind, findings, FAIL_TOOL_SELECTION, obs)
    findings.append(_finding("no_tool_call", OUTCOME_PASS))

    if obs["pseudo_call_in_content"]:
        findings.append(_finding("no_pseudo_call", OUTCOME_FAIL, "call text found in content"))
        return _result(kind, findings, FAIL_PARSER, obs)
    findings.append(_finding("no_pseudo_call", OUTCOME_PASS))

    if obs["finish_reason"] != exp["expected_finish_reason"]:
        findings.append(
            _finding(
                "finish_reason",
                OUTCOME_FAIL,
                f"expected {exp['expected_finish_reason']!r}, got {obs['finish_reason']!r}",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("finish_reason", OUTCOME_PASS))

    accepted = exp["accepted_answer_channels"]
    if obs["carried_by"] not in accepted:
        findings.append(
            _finding(
                "accepted_answer_channel",
                OUTCOME_FAIL,
                f"carried_by is {obs['carried_by']!r}; the task accepts {accepted}",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("accepted_answer_channel", OUTCOME_PASS))

    expected = exp["expected_content"]
    # Surrounding whitespace is transport, not content: a trailing newline is still exact.
    actual = obs["content"].strip()
    if actual == expected:
        findings.append(_finding("exact_content", OUTCOME_PASS))
        return _result(kind, findings, None, obs)
    findings.append(_finding("exact_content", OUTCOME_FAIL, f"expected {expected!r}, got {actual!r}"))
    return _result(kind, findings, FAIL_SCHEMA, obs)
