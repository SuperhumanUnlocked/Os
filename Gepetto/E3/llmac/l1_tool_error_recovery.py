# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L1 Tool-Error Recovery Evaluator"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.L1ToolErrorRecovery"
# FilePath: "Gepetto/E3/llmac/l1_tool_error_recovery.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The tool-error recovery sentinel: call, injected retryable timeout, one identical retry,
#   injected success, exact final answer. One raw interaction_observation@v1 record plus a
#   task-owned expectation in, PASS or FAIL with one primary failure class out.
# Version: "0.1.0"
# DocID: "e3-llmac-l1-tool-error-recovery-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.InteractionObservationV1", "E3.LlmacContracts.FcObservationV1", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""Four phases: validate the record and the expectation, check the task identity and the
declared step plan, verify every payload the task said it would inject, and only then score
the model. Nine criteria in a fixed order, first failure decides. The step plan, the tool, its
arguments, the retry and both finish reasons come from the expectation, so the evaluator holds
no opinion about which tool a task uses or how many turns it should take.

The payload check sits AHEAD of every model criterion on purpose. A record built with the
wrong fixtures says nothing about the candidate, so it must refuse whatever else is wrong with
it -- a pseudo-call or a wrong answer in the same record must not be reported as the finding
while the harness defect goes unmentioned.

The injected timeout is HARNESS data, not model behaviour. It is never scored: a payload that
does not match what the task declared it would inject is a refusal, because the harness
misbehaved and nothing about the model can be read from that record. TIMEOUT and
TOOL_EXECUTION are therefore not in this evaluator's vocabulary at all.

This is an assessment outcome and nothing more -- no run validity, no parser activation, no
statement about qualification completeness.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import interaction_observation_v1 as io
from Gepetto.E3.llmac.validity import ASSESSMENT_OUTCOMES, FAILURE_CLASSES

TASK_TOOL_ERROR_RECOVERY = "L1_TOOL_ERROR_RECOVERY"
TASK_KINDS = (TASK_TOOL_ERROR_RECOVERY,)

OUTCOME_PASS = "PASS"
OUTCOME_FAIL = "FAIL"
OUTCOMES = (OUTCOME_FAIL, OUTCOME_PASS)

FAIL_CHAIN_CONTROL = "CHAIN_CONTROL"
FAIL_PARSER = "PARSER"
FAIL_SCHEMA = "SCHEMA"
FAIL_TOOL_ARGUMENT = "TOOL_ARGUMENT"
FAIL_TOOL_SELECTION = "TOOL_SELECTION"

EXPECTATION_FIELDS = (
    "task_kind",
    "expected_step_roles",
    "expected_call_counts",
    "expected_tool_name",
    "expected_tool_arguments",
    "injected_tool_payloads",
    "expected_content",
    "expected_call_finish_reason",
    "expected_finish_reason",
    "accepted_answer_channels",
)

CRITERIA = (
    "step_plan",
    "no_pseudo_call",
    "expected_tool",
    "expected_arguments",
    "identical_retry",
    "call_finish_reason",
    "final_finish_reason",
    "accepted_answer_channel",
    "exact_content",
)

RESULT_FIELDS = ("task_kind", "outcome", "failure_class", "findings", "schema_version")
FINDING_FIELDS = ("criterion", "verdict", "detail")


class ToolErrorRecoveryError(ValueError):
    """The record or the expectation cannot be scored. Never a model verdict."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ToolErrorRecoveryError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """What the task asked for, including the payloads the harness undertook to inject."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(EXPECTATION_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in EXPECTATION_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["task_kind"] in TASK_KINDS,
        f"{label}.task_kind must be one of {TASK_KINDS}, got {block['task_kind']!r}",
    )

    roles = block["expected_step_roles"]
    _require(
        isinstance(roles, list) and bool(roles),
        f"{label}.expected_step_roles must be a non-empty list, got {roles!r}",
    )
    unknown_roles = [role for role in roles if role not in io.ROLES]
    _require(
        not unknown_roles,
        f"{label}.expected_step_roles must draw on {io.ROLES}, got {unknown_roles!r}",
    )
    _require(
        roles[0] == io.ROLE_ASSISTANT and roles[-1] == io.ROLE_ASSISTANT,
        f"{label}.expected_step_roles must open and close with an assistant step, got {roles!r}",
    )

    counts = block["expected_call_counts"]
    _require(
        isinstance(counts, list) and len(counts) == len(roles),
        f"{label}.expected_call_counts must align with expected_step_roles "
        f"({len(roles)} entries), got {counts!r}",
    )
    for index, (role, count) in enumerate(zip(roles, counts)):
        _require(
            type(count) is int and count >= 0,
            f"{label}.expected_call_counts[{index}] must be a non-negative int, got {count!r}",
        )
        _require(
            role == io.ROLE_ASSISTANT or count == 0,
            f"{label}.expected_call_counts[{index}] is {count} for a {role} step; only an "
            f"assistant step makes calls",
        )

    payloads = block["injected_tool_payloads"]
    tool_steps = [index for index, role in enumerate(roles) if role == io.ROLE_TOOL]
    _require(
        isinstance(payloads, list) and len(payloads) == len(tool_steps),
        f"{label}.injected_tool_payloads must carry one payload per tool step "
        f"({len(tool_steps)} expected), got {payloads!r}",
    )
    for index, payload in enumerate(payloads):
        _require_mapping(payload, f"{label}.injected_tool_payloads[{index}]")

    _require(
        isinstance(block["expected_tool_name"], str) and bool(block["expected_tool_name"].strip()),
        f"{label}.expected_tool_name must be a non-empty string",
    )
    _require_mapping(block["expected_tool_arguments"], f"{label}.expected_tool_arguments")
    for name in ("expected_content", "expected_call_finish_reason", "expected_finish_reason"):
        _require(
            isinstance(block[name], str) and bool(block[name].strip()),
            f"{label}.{name} must be a non-empty string, got {block[name]!r}",
        )
    channels = block["accepted_answer_channels"]
    _require(
        isinstance(channels, list) and bool(channels),
        f"{label}.accepted_answer_channels must be a non-empty list, got {channels!r}",
    )
    unknown_channels = [value for value in channels if value not in io.CARRIED_BY_VALUES]
    _require(
        not unknown_channels,
        f"{label}.accepted_answer_channels must draw on {io.CARRIED_BY_VALUES}, "
        f"got {unknown_channels!r}",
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
    try:
        return io.observe(record)
    except (io.InteractionObservationError, fc.FcObservationError) as exc:
        raise ToolErrorRecoveryError(str(exc)) from exc


def _require_declared_payloads(observation, expectation):
    """The harness injected these; a record showing anything else is not this task's evidence."""
    observed = [step for step in observation["steps"] if step["role"] == io.ROLE_TOOL]
    declared = expectation["injected_tool_payloads"]
    _require(
        len(observed) == len(declared),
        f"the record carries {len(observed)} tool payload(s) and the task declared "
        f"{len(declared)}; the injected fixtures are harness data and must appear as declared",
    )
    for index, (step, payload) in enumerate(zip(observed, declared)):
        _require(
            step["payload"] == payload,
            f"tool payload {index} is {step['payload']!r} but the task declared it would "
            f"inject {payload!r}; injected-fixture drift is a harness defect, so this record "
            f"states nothing about the candidate",
        )


def evaluate(record, expectation) -> dict:
    """One raw `interaction_observation@v1` record against one task expectation."""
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

    steps = obs["steps"]
    findings = []

    observed_roles = obs["step_roles"]
    observed_counts = [
        step["call_count"] if step["role"] == io.ROLE_ASSISTANT else 0 for step in steps
    ]
    if observed_roles != exp["expected_step_roles"] or observed_counts != exp["expected_call_counts"]:
        findings.append(
            _finding(
                "step_plan",
                OUTCOME_FAIL,
                f"expected roles {exp['expected_step_roles']} with calls "
                f"{exp['expected_call_counts']}, observed {observed_roles} with {observed_counts}",
            )
        )
        return _result(kind, findings, FAIL_CHAIN_CONTROL, obs)
    findings.append(_finding("step_plan", OUTCOME_PASS))

    # Ahead of every model criterion: the plan matched, so the tool steps are the ones the task
    # planned for, and a fixture mismatch now refuses the record whatever else is wrong with it.
    _require_declared_payloads(obs, exp)

    leaked = [
        index
        for index, step in enumerate(steps)
        if step["role"] == io.ROLE_ASSISTANT and step["pseudo_call_in_content"]
    ]
    if leaked:
        findings.append(
            _finding("no_pseudo_call", OUTCOME_FAIL, f"call text found in content at step {leaked[0]}")
        )
        return _result(kind, findings, FAIL_PARSER, obs)
    findings.append(_finding("no_pseudo_call", OUTCOME_PASS))

    calling = [step for step in steps if step["role"] == io.ROLE_ASSISTANT and step["call_count"]]
    wanted_name = exp["expected_tool_name"]
    wrong = [
        entry["call"]["name"]
        for step in calling
        for entry in step["calls"]
        if entry["call"]["name"] != wanted_name
    ]
    if wrong:
        findings.append(
            _finding("expected_tool", OUTCOME_FAIL, f"expected {wanted_name!r}, called {wrong[0]!r}")
        )
        return _result(kind, findings, FAIL_TOOL_SELECTION, obs)
    findings.append(_finding("expected_tool", OUTCOME_PASS))

    wanted_arguments = exp["expected_tool_arguments"]
    for step in calling:
        for entry in step["calls"]:
            made = entry["call"]
            if made["call_status"] != fc.CALL_VALID:
                findings.append(
                    _finding(
                        "expected_arguments",
                        OUTCOME_FAIL,
                        f"arguments could not be read: {made['call_status']}",
                    )
                )
                return _result(kind, findings, FAIL_TOOL_ARGUMENT, obs)
            if made["arguments"] != wanted_arguments:
                findings.append(
                    _finding(
                        "expected_arguments",
                        OUTCOME_FAIL,
                        f"expected {wanted_arguments!r}, called with {made['arguments']!r}",
                    )
                )
                return _result(kind, findings, FAIL_TOOL_ARGUMENT, obs)
    findings.append(_finding("expected_arguments", OUTCOME_PASS))

    # A retry must be a fresh attempt. Reusing an earlier id is unambiguous to the record --
    # references resolve positionally -- so it reaches here as chain control, not as a refusal.
    seen_ids: dict[str, int] = {}
    reused = None
    for position, step in enumerate(calling):
        for entry in step["calls"]:
            if entry["call_id"] in seen_ids and reused is None:
                reused = (entry["call_id"], seen_ids[entry["call_id"]], position)
            seen_ids.setdefault(entry["call_id"], position)
    if reused is not None:
        call_id, first_turn, again = reused
        findings.append(
            _finding(
                "identical_retry",
                OUTCOME_FAIL,
                f"calling turn {again} reuses call id {call_id!r} from turn {first_turn}; a "
                f"repeated attempt is a new call, not the same one restated",
            )
        )
        return _result(kind, findings, FAIL_CHAIN_CONTROL, obs)
    findings.append(_finding("identical_retry", OUTCOME_PASS))

    # A turn that carries a call terminated for a different reason than a turn that answers.
    wanted_call_finish = exp["expected_call_finish_reason"]
    off = next(
        (step for step in calling if step["finish_reason"] != wanted_call_finish), None
    )
    if off is not None:
        findings.append(
            _finding(
                "call_finish_reason",
                OUTCOME_FAIL,
                f"a calling turn expected {wanted_call_finish!r}, got {off['finish_reason']!r}",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("call_finish_reason", OUTCOME_PASS))

    final = steps[-1]
    if final["finish_reason"] != exp["expected_finish_reason"]:
        findings.append(
            _finding(
                "final_finish_reason",
                OUTCOME_FAIL,
                f"expected {exp['expected_finish_reason']!r}, got {final['finish_reason']!r}",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("final_finish_reason", OUTCOME_PASS))

    accepted = exp["accepted_answer_channels"]
    if final["carried_by"] not in accepted:
        findings.append(
            _finding(
                "accepted_answer_channel",
                OUTCOME_FAIL,
                f"carried_by is {final['carried_by']!r}; the task accepts {accepted}",
            )
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("accepted_answer_channel", OUTCOME_PASS))

    expected_content = exp["expected_content"]
    # Surrounding whitespace is transport, not content: a trailing newline is still exact.
    actual = final["content"].strip()
    if actual != expected_content:
        findings.append(
            _finding("exact_content", OUTCOME_FAIL, f"expected {expected_content!r}, got {actual!r}")
        )
        return _result(kind, findings, FAIL_SCHEMA, obs)
    findings.append(_finding("exact_content", OUTCOME_PASS))
    return _result(kind, findings, None, obs)
