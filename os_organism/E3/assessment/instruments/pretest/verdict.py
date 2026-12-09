"""The PRETEST verdict: deterministic rules over the engine's facts, then D9.

No judge, no sampling threshold, no score (BL-158 WO-1-C2). A check is PASS,
FAIL, UNAVAILABLE or TIMEOUT with typed observations; observations that are not
failures (`EMPTY_COMPLETION_UNDER_CAP`, F161-t; `TTFT_UNAVAILABLE`;
`VERSION_ENDPOINT_ABSENT`; `REASONING_NOT_EXERCISED`; `OUTPUT_TOKENS_UNAVAILABLE`;
`CONFIRMED_AFTER_REPEAT`; `TIMEOUT_REPEATED`, WO-5-A) ride along on a PASS and are never a scored 0. Since
WO-1-C2b the outcome consumes the D9 attribution: see `evaluate_pretest`. Since
BL-158 WO-3-B a `COMPLETION_CAP_REACHED` is followed by its kind,
`REASONING_EXHAUSTED` or `ANSWER_TRUNCATED` (`diagnostics.cap_kind`).

Moved here from `scoring.py` (BL-158 WO-1-C2b); `scoring.evaluate_task` and
`scoring.attribute_observation` keep only the dispatch seams.
"""
from __future__ import annotations

import json
from typing import Any, Mapping

from ...contracts import AssessmentResult, AssessmentTask
from ...records import CompletionCapKind, EvaluationStatus, FailureOrigin, TaskEvaluation, completion_cap_kind
from ...scoring import AssessmentEvaluationError, _semantic

#: Checks that touch only the runtime (no generation): a PASS is the runtime's.
_PRETEST_RUNTIME_ONLY = frozenset({"P1", "P9"})
#: FAIL observations whose attribution is not the default INDETERMINATE.
#: RUNTIME_CONFIG observations are GEPETTO through their origin.
_PRETEST_ATTRIBUTION = {
    "TOOL_CALL_WRONG": "MODEL",                # a parsed call: the parser worked, the model chose wrong
    "TOOL_ARGUMENTS_UNPARSEABLE": "COUPLED",   # the model's syntax and the parser's acceptance together
    "TOOL_CALL_AS_TEXT": "COUPLED",            # P5b: a call written as text in the assessment's regime
}


#: WO-3-B: the typed observation a COMPLETION_CAP_REACHED carries -- where the cap was hit.
CAP_KIND_OBSERVATIONS = {kind.value.upper(): kind for kind in CompletionCapKind}


def _cap_kind_note(reply: Any) -> str:
    """`REASONING_EXHAUSTED` or `ANSWER_TRUNCATED` for one capped reply."""
    reply = reply if isinstance(reply, Mapping) else {}
    return completion_cap_kind(content=reply.get("content"), reasoning=reply.get("reasoning")).value.upper()


def _reply_failure(reply: Mapping[str, Any], *, expect: str = "stop") -> tuple[str, ...] | None:
    """The shared verdict on one chat reply: rejected, capped or wrong finish.
    A cap also names its kind (`_cap_kind_note`) as a second observation."""
    if not isinstance(reply, Mapping):
        return "REPLY_MISSING", FailureOrigin.HARNESS
    if reply.get("rejected"):
        return "REQUEST_REJECTED", FailureOrigin.RUNTIME_CONFIG
    finish = reply.get("finish_reason")
    if finish == expect:
        return None
    if finish == "length":
        return "COMPLETION_CAP_REACHED", FailureOrigin.COMPLETION_CAP, _cap_kind_note(reply)
    return "UNEXPECTED_FINISH_REASON", FailureOrigin.RUNTIME_CONFIG


def _pretest_verdict(task: AssessmentTask, facts: Mapping[str, Any]) -> tuple[bool, list[str], FailureOrigin | None]:
    """`(passed, typed observations, failure origin)` for one check's facts."""
    check = task.assets["check"]
    expected = task.expected or {}
    notes: list[str] = []

    def fail(code: str, origin: FailureOrigin, *more: str) -> tuple[bool, list[str], FailureOrigin]:
        return False, notes + [code, *more], origin

    if "binding_error" in facts and check != "P1":
        return fail("SERVED_MODEL_MISMATCH", FailureOrigin.RUNTIME_CONFIG)
    if check == "P1":
        if facts.get("version_endpoint") == "ABSENT":
            notes.append("VERSION_ENDPOINT_ABSENT")
        elif facts.get("version_endpoint") != "ANSWERED":
            return fail("VERSION_ENDPOINT_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        if not facts.get("bound_model"):
            return fail("SERVED_MODEL_MISMATCH", FailureOrigin.RUNTIME_CONFIG)
        return True, notes, None
    if check == "P2":
        reply = facts.get("reply")
        failed = _reply_failure(reply)
        if failed:
            return fail(*failed)
        if not str(reply.get("content") or "").strip():
            return fail("EMPTY_CONTENT_AT_STOP", FailureOrigin.MODEL)
        return True, notes, None
    if check == "P3":
        replies = facts.get("replies") or []
        for reply in replies:
            failed = _reply_failure(reply)
            if failed:
                return fail(*failed)
        if len(replies) != expected.get("turns") or any(
                expected["token"] not in str(reply.get("content") or "") for reply in replies):
            return fail("SYSTEM_INSTRUCTION_NOT_HONOURED", FailureOrigin.MODEL)
        return True, notes, None
    if check == "P4":
        reply = facts.get("reply")
        failed = _reply_failure(reply)
        if failed:
            return fail(*failed)
        content = str(reply.get("content") or "")
        if any(marker in content for marker in expected.get("leak_markers", ())):
            return fail("REASONING_LEAKED", FailureOrigin.RUNTIME_CONFIG)
        if facts.get("declared"):
            if not reply.get("reasoning_field"):
                notes.append("REASONING_NOT_EXERCISED")
        elif reply.get("reasoning_field"):
            return fail("UNDECLARED_REASONING_FIELD", FailureOrigin.RUNTIME_CONFIG)
        return True, notes, None
    if check == "P5b":
        if not facts.get("declared"):
            return fail("TOOL_PARSER_UNDECLARED", FailureOrigin.RUNTIME_CONFIG)
        first = facts.get("first")
        if not isinstance(first, Mapping) or first.get("rejected"):
            return fail("REQUEST_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        calls = first.get("tool_calls") or []
        if not calls:
            content = str(first.get("content") or "")
            if any(marker in content for marker in expected.get("syntax_markers", ())):
                # The call is there, as text: the model's syntax and the parser together.
                return fail("TOOL_CALL_AS_TEXT", FailureOrigin.MODEL)
            if first.get("finish_reason") == "length":
                return fail("COMPLETION_CAP_REACHED", FailureOrigin.COMPLETION_CAP, _cap_kind_note(first))
            return fail("NO_TOOL_CALL", FailureOrigin.MODEL)
        if first.get("finish_reason") != expected["first_finish_reason"]:
            return fail("FINISH_REASON_NOT_TOOL_CALLS", FailureOrigin.RUNTIME_CONFIG)
        parsed = []
        for call in calls:
            try:
                arguments = json.loads(call.get("arguments") or "") if isinstance(call.get("arguments"), str) \
                    else call.get("arguments")
            except ValueError:
                arguments = None
            if not isinstance(arguments, Mapping):
                return fail("TOOL_ARGUMENTS_UNPARSEABLE", FailureOrigin.MODEL)
            if call.get("name") not in expected["tools"]:
                return fail("TOOL_CALL_WRONG", FailureOrigin.MODEL)
            parsed.append((call.get("name"), dict(arguments)))
        want = expected["expected_call"]
        if parsed[0] != (want["tool"], dict(want["arguments"])):
            notes.append("TOOL_CALL_NOT_EXPECTED")   # a parsed call is the PASS; which one is an observation
        return True, notes, None
    if check == "P5a":
        if not facts.get("declared"):
            return fail("TOOL_PARSER_UNDECLARED", FailureOrigin.RUNTIME_CONFIG)
        first = facts.get("first")
        if not isinstance(first, Mapping) or first.get("rejected"):
            return fail("REQUEST_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        calls = first.get("tool_calls") or []
        if not calls:
            content = str(first.get("content") or "")
            if any(marker in content for marker in expected.get("syntax_markers", ())):
                return fail("TOOL_CALL_UNPARSED", FailureOrigin.RUNTIME_CONFIG)
            if first.get("finish_reason") == "length":
                return fail("COMPLETION_CAP_REACHED", FailureOrigin.COMPLETION_CAP, _cap_kind_note(first))
            return fail("NO_TOOL_CALL", FailureOrigin.MODEL)
        if first.get("finish_reason") != expected["first_finish_reason"]:
            return fail("FINISH_REASON_NOT_TOOL_CALLS", FailureOrigin.RUNTIME_CONFIG)
        call = calls[0]
        try:
            arguments = json.loads(call.get("arguments") or "") if isinstance(call.get("arguments"), str) \
                else call.get("arguments")
        except ValueError:
            arguments = None
        if not isinstance(arguments, Mapping):
            return fail("TOOL_ARGUMENTS_UNPARSEABLE", FailureOrigin.MODEL)
        if call.get("name") != expected["tool"] or dict(arguments) != dict(expected["arguments"]):
            return fail("TOOL_CALL_WRONG", FailureOrigin.MODEL)
        final = facts.get("final")
        failed = _reply_failure(final, expect=expected["final_finish_reason"])
        if failed:
            return fail(*failed)
        if expected["final_contains"] not in str(final.get("content") or "").lower():
            return fail("TOOL_RESULT_NOT_USED", FailureOrigin.MODEL)
        return True, notes, None
    if check == "P6":
        stop, cap = facts.get("stop"), facts.get("cap")
        failed = _reply_failure(stop, expect=expected["stop"]["finish_reason"])
        if failed:
            return fail(*failed)
        # F158-67 (WO-6-E): not honoured = the text runs on past the (first) stop string. vLLM
        # matches `stop` on every channel and truncates only the text; a parser that reads token
        # ids (Harmony / openai_gptoss) keeps the stop string at the end of its field, which passes.
        absent = expected["stop"]["absent"]
        for text in (str(stop.get("content") or ""), str(stop.get("reasoning") or "")):
            at = text.find(absent)
            if at != -1 and text[at + len(absent):].strip():
                return fail("STOP_NOT_HONOURED", FailureOrigin.RUNTIME_CONFIG)
        if not isinstance(cap, Mapping) or cap.get("rejected"):
            return fail("REQUEST_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        if cap.get("finish_reason") != expected["cap"]["finish_reason"]:
            return fail("CAP_NOT_ENFORCED", FailureOrigin.RUNTIME_CONFIG)
        if not str(cap.get("content") or "").strip():
            notes.append("EMPTY_COMPLETION_UNDER_CAP")   # F161-t: an observation, never a scored 0
        return True, notes, None
    if check == "P7":
        reply = facts.get("reply")
        if isinstance(reply, Mapping) and reply.get("rejected"):
            return fail("CONTEXT_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        failed = _reply_failure(reply)
        if failed:
            return fail(*failed)
        if expected["contains"] not in str(reply.get("content") or ""):
            return fail("CONTEXT_FACT_NOT_RECALLED", FailureOrigin.MODEL)
        return True, notes, None
    if check == "P8":
        if facts.get("rejected"):
            return fail("REQUEST_REJECTED", FailureOrigin.RUNTIME_CONFIG)
        if facts.get("finish_reason") not in expected["finish_reason"]:
            return fail("UNEXPECTED_FINISH_REASON", FailureOrigin.RUNTIME_CONFIG)
        if not facts.get("ttft_observed"):
            notes.append("TTFT_UNAVAILABLE")
        if facts.get("output_tokens") is None:
            notes.append("OUTPUT_TOKENS_UNAVAILABLE")
        if not facts.get("output_tokens") and not str(facts.get("content") or "").strip():
            return fail("NO_OUTPUT_OBSERVED", FailureOrigin.RUNTIME_CONFIG)
        return True, notes, None
    if check == "P9":
        status = facts.get("status")
        if not isinstance(status, int) or not 400 <= status < 500:
            return fail("PROTOCOL_ACCEPTED_INVALID_REQUEST", FailureOrigin.RUNTIME_CONFIG)
        if not facts.get("error_object"):
            return fail("PROTOCOL_ERROR_NOT_JSON", FailureOrigin.RUNTIME_CONFIG)
        return True, notes, None
    raise AssessmentEvaluationError(f"unknown PRETEST check {check!r}")


# ---------------------------------------------------------------------------
# The PRETEST verdict consumes D9 (BL-158 WO-1-C2b, PL ruling D3/D9/D16)
# ---------------------------------------------------------------------------
#
# A check's outcome follows the attribution of what went wrong, so a stochastic
# model miss never reads as technical non-viability:
# - GEPETTO (runtime_config, protocol, 5xx/OOM, unreachable): FAIL, the stage stops.
# - P3/P5a/P5b/P7 only, MODEL | COUPLED | INDETERMINATE: one bounded confirmation
#   repeat first. PASS on the repeat is PASS + CONFIRMED_AFTER_REPEAT; a repeat
#   that fails again decides by its own attribution: GEPETTO, MODEL or COUPLED
#   FAIL, INDETERMINATE is UNAVAILABLE (PRETEST_INCOMPLETE). No repeat possible
#   inside the stage deadline: CONFIRMATION_NOT_RUN, UNAVAILABLE.
# - P1/P2/P4/P6/P8/P9: no repeat. A completion cap stays UNAVAILABLE; any
#   other non-GEPETTO miss stays FAIL with its attribution (as in WO-1-C2).
# - A timeout is INDETERMINATE (BL-158 WO-5-A, F158-60): on P3/P5a/P5b/P7 a long
#   sampled reply can spend the check's limit, so it gets the same one confirmation
#   repeat, recorded as `TIMEOUT_REPEATED`; a repeat that times out again is TIMEOUT.
#   Elsewhere a timeout stays TIMEOUT, never repeated.

#: Provisional: the final count is an AP-2/AP-5 calibration output. Deliberately
#: not in the plan contract, so calibrating it moves no identity.
PRETEST_CONFIRMATION_REPEATS = 1
#: The sampling-sensitive checks: their outcome depends on what the model writes.
CONFIRMATION_CHECKS = frozenset({"P3", "P5a", "P5b", "P7"})
#: F158-60: the observation of a check whose first attempt timed out and was repeated.
TIMEOUT_REPEATED = "TIMEOUT_REPEATED"
_GEPETTO_ORIGINS = (FailureOrigin.HARNESS, FailureOrigin.TRANSPORT_RUNTIME, FailureOrigin.RUNTIME_CONFIG)


def _judge(task: AssessmentTask, facts: Mapping[str, Any], failure: Any) -> dict[str, Any]:
    """One attempt: `{passed, observations, origin, timeout, attribution, rule}`."""
    check = task.assets["check"]
    if failure is not None:
        if not isinstance(failure, Mapping) or failure.get("origin") not in {
                FailureOrigin.TRANSPORT_RUNTIME.value, FailureOrigin.HARNESS.value}:
            raise AssessmentEvaluationError("semantic failure taxonomy is malformed")
        timeout = bool(failure.get("timeout"))
        return {"passed": False, "observations": [facts.get("transport") or "TRANSPORT_FAILURE"],
                "origin": FailureOrigin(failure["origin"]), "timeout": timeout,
                "attribution": "INDETERMINATE" if timeout else "GEPETTO",
                "rule": "timeout" if timeout else "gepetto_origin", "message": failure.get("message")}
    passed, notes, origin = _pretest_verdict(task, facts)
    if passed:
        owner = "GEPETTO" if check in _PRETEST_RUNTIME_ONLY else "COUPLED"
        return {"passed": True, "observations": notes, "origin": None, "timeout": False,
                "attribution": owner, "rule": "pretest_pass"}
    if origin in _GEPETTO_ORIGINS:
        attribution, rule = "GEPETTO", "gepetto_origin"
    elif origin is FailureOrigin.COMPLETION_CAP:
        attribution, rule = "COUPLED", "completion_cap"
    else:
        attribution = next((_PRETEST_ATTRIBUTION[code] for code in notes if code in _PRETEST_ATTRIBUTION),
                           "INDETERMINATE")
        rule = "pretest_observation"
    return {"passed": False, "observations": notes, "origin": origin, "timeout": False,
            "attribution": attribution, "rule": rule}


def needs_confirmation(task: AssessmentTask, facts: Mapping[str, Any], failure: Any) -> bool:
    """Whether this attempt may only become a verdict after a confirmation repeat."""
    if task.assets.get("check") not in CONFIRMATION_CHECKS:
        return False
    judged = _judge(task, facts, failure)
    # A timeout is INDETERMINATE, so it is repeated too (F158-60); a GEPETTO fault never is.
    return not judged["passed"] and judged["attribution"] != "GEPETTO"


def _attempts(semantic: Mapping[str, Any], pretest: Mapping[str, Any]) -> list[dict[str, Any]]:
    attempts = pretest.get("attempts")
    if attempts:
        return [dict(item) for item in attempts]
    # A one-attempt record (WO-1-C2 shape): the facts and the semantic failure.
    return [{"facts": pretest.get("facts") or {}, "failure": semantic.get("failure")}]


def evaluate_pretest(task: AssessmentTask, result: AssessmentResult) -> TaskEvaluation:
    """THE PRETEST evaluation. `diagnostics.outcome` is the row's outcome
    (PASS | FAIL | UNAVAILABLE | TIMEOUT); `attribution`/`rule` its D9."""
    semantic = _semantic(result)
    pretest = semantic.get("pretest")
    if not isinstance(pretest, Mapping) or pretest.get("check") != task.assets.get("check"):
        raise AssessmentEvaluationError("PRETEST result lacks its check's facts")
    check = task.assets["check"]
    attempts = _attempts(semantic, pretest)
    judged = [_judge(task, item.get("facts") or {}, item.get("failure")) for item in attempts]
    first, final = judged[0], judged[-1]
    notes = list(final["observations"])
    if first["timeout"] and len(judged) > 1:
        notes.append(TIMEOUT_REPEATED)
    if final["passed"]:
        outcome = "PASS"
        if len(judged) > 1:
            notes.append("CONFIRMED_AFTER_REPEAT")
    elif final["timeout"]:
        outcome = "TIMEOUT"
        if check in CONFIRMATION_CHECKS and len(judged) == 1:
            notes.append("CONFIRMATION_NOT_RUN")   # the stage deadline left no room for the repeat
    elif final["attribution"] == "GEPETTO":
        outcome = "FAIL"
    elif check in CONFIRMATION_CHECKS:
        if len(judged) == 1:
            notes.append("CONFIRMATION_NOT_RUN")
            final = final | {"attribution": "INDETERMINATE", "rule": "confirmation_not_run"}
            outcome = "UNAVAILABLE"
        else:
            outcome = "UNAVAILABLE" if final["attribution"] == "INDETERMINATE" else "FAIL"
    else:
        outcome = "UNAVAILABLE" if final["origin"] is FailureOrigin.COMPLETION_CAP else "FAIL"
    diagnostics = {"check": check, "observations": notes, "outcome": outcome,
                   "attribution": final["attribution"], "rule": final["rule"], "attempts": len(judged),
                   "timeout": final["timeout"]}
    capped = next((CAP_KIND_OBSERVATIONS[code] for code in notes if code in CAP_KIND_OBSERVATIONS), None)
    if capped is not None:
        diagnostics["cap_kind"] = capped.value
    if len(judged) > 1:
        diagnostics["first_attempt"] = {"observations": first["observations"], "attribution": first["attribution"]}
    if "message" in final:
        diagnostics |= {"execution_failure": True, "message": final["message"]}
    return TaskEvaluation.create(
        subject_identity=result.subject_identity, task_identity=task.task_identity,
        result_identity=result.result_identity,
        status=EvaluationStatus.PASS if outcome == "PASS" else EvaluationStatus.FAIL,
        failure_origin=None if outcome == "PASS" else final["origin"],
        diagnostics=diagnostics)


def attribute_pretest(task: AssessmentTask, evaluation: TaskEvaluation, verdict) -> dict[str, Any]:
    """D9 for a PRETEST row: the verdict already decided it (`evaluate_pretest`)."""
    diagnostics = evaluation.diagnostics
    return verdict(diagnostics["attribution"], diagnostics["rule"], evaluation.failure_origin,
                   check=task.assets["check"], observations=list(diagnostics.get("observations") or ()))
