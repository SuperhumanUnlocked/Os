# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L0 Technical Lifecycle Contract v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.L0TechnicalLifecycleV1"
# FilePath: "Gepetto/E3/llmac/contracts/l0_technical_lifecycle_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Closed discriminated shapes for the two remaining L0 tasks: minimum streaming and clean
#   restart. Streaming evidence, stop evidence, a nested startup observation, the task-owned
#   protocol expectation and the task result. Validators and vocabularies only.
# Version: "0.1.0"
# DocID: "e3-llmac-l0-technical-lifecycle-v1-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ResponseObservationV1", "E3.LlmacContracts.L0StartupBindingV1"]
# DependsOn: []
# ---

"""Two tasks, one shape family. Minimum streaming asks whether the transport delivers a visible
answer in pieces and ends; clean restart asks the same after stopping the runtime, starting it
again and stopping it once more.

EVIDENCE, NOT VERDICTS. A stop block records what the stop attempt did -- accepted, absent,
timed out, error text -- and a streaming block records status, counts, terminal event and the
one response that came out. A record may describe complete failure and still be a valid record;
what it may not do is contradict itself, and those contradictions are refusals.

NO DECISION FUNCTION LIVES HERE. The clean-restart score additionally depends on the nested
restart startup being VALID, which is a result this module cannot compute -- the dependency is
declared in `RESTART_SCORING_PRECONDITION` and the decision belongs to AP-6b, as lifecycle
execution belongs to AP-7.
"""

from __future__ import annotations

from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as startup
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro

SCHEMA_FIELD = "l0_technical_lifecycle_observation_schema_version"
SCHEMA_V1 = 1

TASK_MINIMUM_STREAMING = "L0_MINIMUM_STREAMING"
TASK_CLEAN_RESTART = "L0_CLEAN_RESTART"
TASK_KINDS = (TASK_CLEAN_RESTART, TASK_MINIMUM_STREAMING)

OUTCOME_PASS = "PASS"
OUTCOME_FAIL = "FAIL"
OUTCOMES = (OUTCOME_FAIL, OUTCOME_PASS)

# What THIS task may conclude about the candidate. A harness, binding, identity or
# malformed-evidence defect is a refusal or a run invalidity, decided outside this outcome.
FAIL_API_PROTOCOL = "API_PROTOCOL"
FAIL_RUNTIME_START = "RUNTIME_START"
FAIL_STREAMING = "STREAMING"
FAIL_TIMEOUT = "TIMEOUT"
TASK_FAILURE_CLASSES = (FAIL_API_PROTOCOL, FAIL_RUNTIME_START, FAIL_STREAMING, FAIL_TIMEOUT)

# The clean-restart score is only meaningful once the nested startup is known valid; that
# result comes from the L0 startup contract's own evaluator, which is also unwritten.
RESTART_SCORING_PRECONDITION = "RESTART_STARTUP_RESULT_VALID"

STREAMING_FIELDS = (
    "http_status",
    "chunk_count",
    "content_delta_count",
    "terminal_event_seen",
    "transport_error",
    "response",
)
STOP_FIELDS = ("command_accepted", "process_absent", "timed_out", "error")

MINIMUM_STREAMING_FIELDS = (SCHEMA_FIELD, "task_kind", "streaming")
CLEAN_RESTART_FIELDS = (
    SCHEMA_FIELD,
    "task_kind",
    "initial_stop",
    "restart_startup_observation",
    "restart_streaming",
    "final_stop",
)
OBSERVATION_FIELDS_BY_TASK = {
    TASK_MINIMUM_STREAMING: MINIMUM_STREAMING_FIELDS,
    TASK_CLEAN_RESTART: CLEAN_RESTART_FIELDS,
}

# Task-owned: the protocol these two tasks fix for every subject. No manifest value appears
# here -- the clean-restart entry consumes the L0 startup expectation separately.
EXPECTATION_FIELDS = (
    "task_kind",
    "expected_stream",
    "expected_tool_offered",
    "expected_min_content_deltas",
    "expected_terminal_event",
    "expected_non_empty_content",
    "expected_finish_reason",
    "accepted_answer_channels",
)

# The protocol is fixed for both tasks, so these are contract values rather than choices a
# task may restate differently. A transport admission task judges delivery, never wording.
EXPECTED_FINISH_REASON = "stop"
ACCEPTED_ANSWER_CHANNELS = ro.CONTENT_BEARING

# Ordered: evaluation walks these in sequence and stops at the first failure, so a result's
# findings are always an ordered prefix of the tuple for its task.
STREAMING_CRITERIA = (
    "stream_accepted",
    "chunks_received",
    "content_deltas",
    "terminal_event",
    "visible_content",
    "finish_reason",
    "no_tool_call",
)
RESTART_CRITERIA = ("initial_stop", "restart_startup") + STREAMING_CRITERIA + ("final_stop",)
CRITERIA_BY_TASK = {
    TASK_MINIMUM_STREAMING: STREAMING_CRITERIA,
    TASK_CLEAN_RESTART: RESTART_CRITERIA,
}

RESULT_FIELDS = (
    "task_kind",
    "outcome",
    "failure_class",
    "secondary_failure_classes",
    "findings",
)
FINDING_FIELDS = ("criterion", "verdict", "detail")

# Named so a refusal says WHICH boundary was crossed rather than only "unknown field".
FORBIDDEN_RESULT_FIELDS = (
    "run_validity",
    "invalid_reason",
    "invalid_reasons",
    "parser_evidence_path",
    "operational_binding_confirmed",
    "qualification_evidence_complete",
    "qualification_status",
    "candidate_attribution",
)


class L0TechnicalLifecycleError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise L0TechnicalLifecycleError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _closed(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in permitted if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _bool(value: object, label: str) -> None:
    _require(type(value) is bool, f"{label} must be a bool, got {value!r}")


def _count(value: object, label: str) -> int:
    _require(
        type(value) is int and value >= 0,
        f"{label} must be a non-negative int, got {value!r}",
    )
    return value  # type: ignore[return-value]


def validate_stop(value: object, label: str = "stop") -> dict:
    """One stop attempt. A failed stop is evidence; a stop that contradicts itself is not."""
    block = _require_mapping(value, label)
    _closed(block, STOP_FIELDS, label)
    for name in ("command_accepted", "process_absent", "timed_out"):
        _bool(block[name], f"{label}.{name}")
    _require(
        isinstance(block["error"], str),
        f"{label}.error must be a string, got {block['error']!r}",
    )
    _require(
        not block["process_absent"] or block["command_accepted"],
        f"{label} states the process is absent but the stop command was never accepted; "
        f"nothing observed the process leaving",
    )
    _require(
        not block["timed_out"] or bool(block["error"].strip()),
        f"{label} timed out but records no error; a timeout is a failure and says what it was",
    )
    return block


def validate_streaming(value: object, task_kind: str, label: str = "streaming") -> dict:
    """Transport evidence plus the one response it produced. No criterion is applied."""
    block = _require_mapping(value, label)
    _closed(block, STREAMING_FIELDS, label)
    status = block["http_status"]
    _require(
        status is None or (type(status) is int and 100 <= status <= 599),
        f"{label}.http_status must be an HTTP status or null, got {status!r}",
    )
    chunks = _count(block["chunk_count"], f"{label}.chunk_count")
    deltas = _count(block["content_delta_count"], f"{label}.content_delta_count")
    _bool(block["terminal_event_seen"], f"{label}.terminal_event_seen")
    _require(
        isinstance(block["transport_error"], str),
        f"{label}.transport_error must be a string, got {block['transport_error']!r}",
    )
    _require(
        deltas <= chunks,
        f"{label} counts {deltas} content delta(s) in {chunks} chunk(s); a content delta "
        f"arrives inside a chunk, so it cannot outnumber them",
    )
    _require(
        not block["terminal_event_seen"] or chunks > 0,
        f"{label} saw a terminal event in a stream that delivered no chunk at all",
    )
    response = ro.validate(block["response"], f"{label}.response")
    _require(
        response["task_kind"] == task_kind,
        f"{label}.response names task {response['task_kind']!r} inside a {task_kind!r} "
        f"observation; a response is evidence of the task it was produced for",
    )
    return block


def validate_observation(value: object, label: str = "l0_technical_lifecycle_observation") -> dict:
    """Discriminated on `task_kind`: each variant carries exactly its own fields."""
    block = _require_mapping(value, label)
    stated = block.get(SCHEMA_FIELD)
    # Exact int: 1.0 and True both compare equal to 1 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    kind = block.get("task_kind")
    _require(
        kind in TASK_KINDS, f"{label}.task_kind must be one of {TASK_KINDS}, got {kind!r}"
    )
    _closed(block, OBSERVATION_FIELDS_BY_TASK[kind], label)

    if kind == TASK_MINIMUM_STREAMING:
        validate_streaming(block["streaming"], kind, f"{label}.streaming")
        return block

    validate_stop(block["initial_stop"], f"{label}.initial_stop")
    startup.validate_observation(
        block["restart_startup_observation"], f"{label}.restart_startup_observation"
    )
    validate_streaming(block["restart_streaming"], kind, f"{label}.restart_streaming")
    validate_stop(block["final_stop"], f"{label}.final_stop")
    return block


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """Task-owned protocol. Fixed for every subject, so it holds no manifest value."""
    block = _require_mapping(value, label)
    _closed(block, EXPECTATION_FIELDS, label)
    _require(
        block["task_kind"] in TASK_KINDS,
        f"{label}.task_kind must be one of {TASK_KINDS}, got {block['task_kind']!r}",
    )
    for name in ("expected_stream", "expected_terminal_event", "expected_non_empty_content"):
        _bool(block[name], f"{label}.{name}")
    _bool(block["expected_tool_offered"], f"{label}.expected_tool_offered")
    minimum = block["expected_min_content_deltas"]
    _require(
        type(minimum) is int and minimum >= 1,
        f"{label}.expected_min_content_deltas must be at least 1, got {minimum!r}; a stream "
        f"that never delivered content is not a stream that worked",
    )
    _require(
        block["expected_finish_reason"] == EXPECTED_FINISH_REASON,
        f"{label}.expected_finish_reason must be {EXPECTED_FINISH_REASON!r}, "
        f"got {block['expected_finish_reason']!r}; a stream that ended any other way did not "
        f"complete",
    )
    channels = block["accepted_answer_channels"]
    _require(
        isinstance(channels, list),
        f"{label}.accepted_answer_channels must be a list, got {channels!r}",
    )
    _require(
        len(set(channels)) == len(channels),
        f"{label}.accepted_answer_channels lists a channel twice: {channels!r}",
    )
    _require(
        set(channels) == set(ACCEPTED_ANSWER_CHANNELS),
        f"{label}.accepted_answer_channels must be exactly {list(ACCEPTED_ANSWER_CHANNELS)}, "
        f"got {channels!r}; the answer has to reach the content channel, so a reasoning-only "
        f"or empty channel is never admissible here",
    )

    # The protocol is fixed. These two tasks measure the transport, so a streamed request that
    # offered a tool, tolerated an empty answer or accepted a partial stream would be
    # measuring something else.
    _require(
        block["expected_stream"] is True,
        f"{label}.expected_stream must be True; both tasks measure a streamed response",
    )
    _require(
        block["expected_tool_offered"] is False,
        f"{label}.expected_tool_offered must be False; a no-tool request keeps the transport "
        f"the only thing under test",
    )
    _require(
        block["expected_terminal_event"] is True,
        f"{label}.expected_terminal_event must be True; a stream that never terminated was "
        f"never observed to finish",
    )
    _require(
        block["expected_non_empty_content"] is True,
        f"{label}.expected_non_empty_content must be True; a stream that delivered nothing "
        f"visible delivered nothing",
    )
    return block


def validate_result(value: object, label: str = "l0_technical_lifecycle_result") -> dict:
    """The shape AP-6b will emit. A task outcome, never a validity or qualification claim."""
    block = _require_mapping(value, label)
    smuggled = sorted(set(block) & set(FORBIDDEN_RESULT_FIELDS))
    _require(
        not smuggled,
        f"{label} carries field(s) a task result may never state: {', '.join(smuggled)}; "
        f"this outcome says what the candidate did, never whether the run counts as evidence "
        f"and never anything about qualification",
    )
    _closed(block, RESULT_FIELDS, label)
    kind = block["task_kind"]
    _require(
        kind in TASK_KINDS, f"{label}.task_kind must be one of {TASK_KINDS}, got {kind!r}"
    )
    outcome = block["outcome"]
    _require(
        outcome in OUTCOMES, f"{label}.outcome must be one of {OUTCOMES}, got {outcome!r}"
    )

    primary = block["failure_class"]
    _require(
        primary is None or primary in TASK_FAILURE_CLASSES,
        f"{label}.failure_class must be null or one of {TASK_FAILURE_CLASSES}, got {primary!r}",
    )
    _require(
        outcome != OUTCOME_PASS or primary is None,
        f"{label} is {OUTCOME_PASS} and names failure class {primary!r}",
    )
    _require(
        outcome != OUTCOME_FAIL or primary is not None,
        f"{label} is {OUTCOME_FAIL} and names no primary failure class",
    )

    secondary = block["secondary_failure_classes"]
    _require(
        isinstance(secondary, list),
        f"{label}.secondary_failure_classes must be a list, got {secondary!r}",
    )
    outside = [name for name in secondary if name not in TASK_FAILURE_CLASSES]
    _require(
        not outside,
        f"{label}.secondary_failure_classes must draw on {TASK_FAILURE_CLASSES}, got {outside!r}",
    )
    _require(
        len(set(secondary)) == len(secondary),
        f"{label}.secondary_failure_classes lists a class twice: {secondary!r}",
    )
    _require(
        primary not in secondary,
        f"{label} repeats its primary class {primary!r} among the secondary ones",
    )
    _require(
        outcome != OUTCOME_PASS or not secondary,
        f"{label} is {OUTCOME_PASS} and names secondary failure class(es) {secondary!r}",
    )

    findings = block["findings"]
    _require(isinstance(findings, list), f"{label}.findings must be a list")
    admitted = CRITERIA_BY_TASK[kind]
    for index, finding in enumerate(findings):
        entry_label = f"{label}.findings[{index}]"
        entry = _require_mapping(finding, entry_label)
        _closed(entry, FINDING_FIELDS, entry_label)
        _require(
            entry["criterion"] in admitted,
            f"{entry_label}.criterion must be one of {admitted} for a {kind} result, "
            f"got {entry['criterion']!r}",
        )
        _require(
            entry["verdict"] in OUTCOMES,
            f"{entry_label}.verdict must be one of {OUTCOMES}, got {entry['verdict']!r}",
        )
        _require(
            isinstance(entry["detail"], str),
            f"{entry_label}.detail must be a string, got {entry['detail']!r}",
        )

    # `CRITERIA_BY_TASK` is the ordered first-failure sequence: evaluation walks it in order
    # and stops at the first failing criterion. A result therefore shows an ordered PREFIX of
    # it -- never a gap, a repeat, a reordering, or anything after the failure that ended it.
    observed = [entry["criterion"] for entry in findings]
    _require(
        bool(observed),
        f"{label} records no finding at all; every outcome walks at least the first criterion "
        f"of {admitted}",
    )
    _require(
        len(set(observed)) == len(observed),
        f"{label} records a criterion twice: {observed}",
    )
    _require(
        observed == list(admitted[: len(observed)]),
        f"{label} records {observed}, which is not an ordered prefix of {list(admitted)}; "
        f"criteria are walked in order and none is skipped or revisited",
    )

    verdicts = [entry["verdict"] for entry in findings]
    if outcome == OUTCOME_PASS:
        _require(
            len(observed) == len(admitted),
            f"{label} is {OUTCOME_PASS} after {len(observed)} of {len(admitted)} criteria; a "
            f"pass is only known once every criterion has been walked",
        )
        _require(
            all(verdict == OUTCOME_PASS for verdict in verdicts),
            f"{label} is {OUTCOME_PASS} but records verdict(s) {verdicts}",
        )
        return block

    _require(
        verdicts[-1] == OUTCOME_FAIL,
        f"{label} is {OUTCOME_FAIL} but its last finding {observed[-1]!r} passed; evaluation "
        f"stops at the failure that decided the outcome",
    )
    _require(
        all(verdict == OUTCOME_PASS for verdict in verdicts[:-1]),
        f"{label} records a finding after its first failure: {verdicts}",
    )
    return block
