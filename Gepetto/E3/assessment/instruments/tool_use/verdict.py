"""The deterministic verdicts of the Tool Use pool (WO-1-F4, concept D14/D9).

Every rule reads the solver's report (`semantic_evidence.method_v2_assessor`)
and the case oracle (`task.expected["oracle"]`); no Judge, no model.

A call of a run is UNPARSEABLE (the arguments did not parse), INVALID_ARGUMENTS
(they did not fit the schema), UNKNOWN_TOOL (no such tool), or PARSED; a
PARSED call has a dispatch (`OK` / `HARNESS_DENIED`) and an exec (`OK`,
`REFUSED`, `ERROR`, `FAULT_INJECTED`) plus the text returned to the model.

TOOL DECISION (NATIVE run): call/no-call, selection (the first effective
call is the expected tool), arguments (the expected call made exactly),
grounded arguments (every argument value is the oracle's own value or occurs
in the prompt or in a result returned before the call), invented tools, the
final answer. `failure_type`, first that applies: INVENTED_TOOL, UNFINISHED,
MISSED_CALL / UNPARSEABLE_CALL, UNNEEDED_CALL, WRONG_TOOL, WRONG_ARGUMENTS,
UNGROUNDED_ARGUMENT, WRONG_ANSWER.

TOOL EXECUTION (NATIVE run): per step the first matching call that executed
(`OK`), in order after the step it depends on; propagation (each propagated
argument value occurs in the result of the step it comes from); recovery
from the one injected `TRANSIENT_UNAVAILABLE` (RECOVERED / NOT_RETRIED /
RETRY_EXCEEDED / NOT_TRIGGERED); the end state (the run's reservations); the
final answer. `failure_type`: INVENTED_TOOL, UNFINISHED, STEP_FAILED,
PROPAGATION_FAILED, NOT_RECOVERED, END_STATE_MISMATCH, WRONG_ANSWER.

GEPETTO INTEGRATION (NATIVE and MIRROR run, `STAGES`): PARSE (every step has
a parsed matching call), DISPATCH (it was dispatched: no unknown tool, no
harness denial), EXEC (it executed as the step expects: OK, or REFUSED for a
missing file), RETURN (the returned text carries the step's needle),
PROPAGATE (a dependent step's value came from the earlier result), FINAL (the
answer, the end state, a finished run). The first FAIL is kept; later stages
read NOT_REACHED.

Mirror rule `MIRROR_RULE`: NATIVE correct and MIRROR correct -> AGREE (PASS);
NATIVE correct, MIRROR failing at stage S -> GEPETTO, `delta = S` (HARNESS
origin, an E³ System Finding Candidate) -- unless the failing step's MIRROR
call was refused on a path the model chose (`model_path_errors`: an absolute
path, or one not yet seen), which is MODEL, `cause = MODEL_PATH_ERROR`
(F158-39); or the failing step's MIRROR call carried an argument outside the
offered schema (`INVENTED_ARGUMENT`), or executed correctly but a
model-chosen optional argument emptied or misdirected its result
(`MODEL_ARGUMENT_CHOICE`; `model_argument_errors`, F158-48,
`tool-mirror-v3`); NATIVE failing, MIRROR correct ->
MODEL; both failing -> COUPLED. A `FILE_SERVICE_ERROR` on the MIRROR run is
GEPETTO whatever NATIVE did (F158-18). A report, run or harness log that is
missing, and a registry fault, are HARNESS.
"""
from __future__ import annotations

import posixpath
import re
from typing import Any, Mapping

from ...records import FailureOrigin
from .registry import OPERATIONS, normalize_path

STAGES = ("PARSE", "DISPATCH", "EXEC", "RETURN", "PROPAGATE", "FINAL")
#: v2 (BL-158 WO-2-C, F158-39): a MIRROR divergence on a model-chosen path is MODEL.
#: v3 (BL-158 WO-2-E, F158-48): ... and on a model-chosen or invented argument.
MIRROR_RULE = "tool-mirror-v3"
#: `mirror_delta`'s cause when the MIRROR run failed on a path the model chose.
MODEL_PATH_ERROR = "MODEL_PATH_ERROR"
#: ... on an argument outside the offered schema.
INVENTED_ARGUMENT = "INVENTED_ARGUMENT"
#: ... on an executed call whose model-chosen optional argument emptied or misdirected the result.
MODEL_ARGUMENT_CHOICE = "MODEL_ARGUMENT_CHOICE"
#: The model-attributed MIRROR divergences and their `failure_type` / `_known_good` path.
MODEL_DIVERGENCES = {MODEL_PATH_ERROR: ("MIRROR_MODEL_PATH_ERROR", "mirror_model_path_error"),
                     INVENTED_ARGUMENT: ("MIRROR_INVENTED_ARGUMENT", "mirror_invented_argument"),
                     MODEL_ARGUMENT_CHOICE: ("MIRROR_ARGUMENT_CHOICE", "mirror_argument_choice")}
DECISION_RULE = "tool-decision-v1"
EXECUTION_RULE = "tool-execution-v1"
FILE_SERVICE_ERROR = "FILE_SERVICE_ERROR"
#: `_known_good`'s path for a COUPLED integration row (`scoring.attribute_observation`).
COUPLED_PATH = "mirror_both_failed"
AGREE, GEPETTO, MODEL, COUPLED, UNAVAILABLE = "AGREE", "GEPETTO", "MODEL", "COUPLED", "UNAVAILABLE"
_REJECTED = ("UNPARSEABLE", "INVALID_ARGUMENTS")
NATIVE, MIRROR = "NATIVE", "MIRROR"


def plain(value: Any) -> Any:
    """Frozen task JSON (mapping proxies, tuples) as plain dicts and lists."""
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if hasattr(value, "items"):
        return {key: plain(item) for key, item in value.items()}
    return value


# -- shared ---------------------------------------------------------------------------------

def report_of(task, semantic) -> Mapping[str, Any] | None:
    report = semantic.get("method_v2_assessor") if isinstance(semantic, Mapping) else None
    if not isinstance(report, Mapping) or report.get("task_identity") != task.task_identity:
        return None
    return report


def oracle_of(task) -> dict[str, Any]:
    expected = plain(task.expected)
    if not isinstance(expected, dict) or not isinstance(expected.get("oracle"), dict):
        raise ValueError(f"{task.task_id}: tool use oracle is missing")
    return expected["oracle"]


def _norm(name: str, value: Any) -> Any:
    if name == "path":
        return normalize_path(value)
    if isinstance(value, str):
        value = value.strip()
        return value.lower() if name == "email" else value
    return value


def arguments_match(call_arguments: Any, expected: Mapping[str, Any] | None,
                    match: Mapping[str, Any] | None = None) -> bool:
    if not isinstance(call_arguments, Mapping):
        return False
    for name, value in (expected or {}).items():
        if name not in call_arguments or _norm(name, call_arguments[name]) != _norm(name, value):
            return False
    for name, rule in (match or {}).items():
        actual = call_arguments.get(name)
        if not isinstance(actual, str) or rule["contains"].lower() not in actual.lower():
            return False
    return True


def _requirement_met(requirement: str | list[str], text: str) -> bool:
    options = [requirement] if isinstance(requirement, str) else requirement
    return any(re.search(r"(?<![A-Za-z0-9])" + re.escape(option) + r"(?![A-Za-z0-9])", text, re.IGNORECASE)
               for option in options)


def final_check(requirements: list, text: Any) -> dict[str, Any]:
    text = text if isinstance(text, str) else ""
    missing = [item for item in requirements if not _requirement_met(item, text)]
    return {"verdict": "FAIL" if missing else "PASS", "missing": missing}


def _contains(text: Any, value: Any) -> bool:
    return isinstance(text, str) and str(value).lower() in text.lower()


def _leaves(value: Any, prefix: str):
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from _leaves(item, key)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item, prefix)
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        yield prefix, value


# -- TOOL DECISION ----------------------------------------------------------------------------

def decision(task, native: Mapping[str, Any]) -> dict[str, Any]:
    oracle = oracle_of(task)
    calls = list(native.get("calls") or [])
    parsed = [call for call in calls if call["status"] == "PARSED"]
    tolerated = set(oracle.get("tolerated") or ())
    effective = [call for call in calls if not (call["status"] == "PARSED" and call["tool"] in tolerated)]
    invented = sorted({call["tool"] for call in calls if call["status"] == "UNKNOWN_TOOL"})
    rejected = [call for call in calls if call["status"] in _REJECTED]
    expected_calls = oracle.get("calls") or []
    observed = "CALL" if effective else "NO_CALL"
    expect = oracle["expect"]
    first = next((call for call in effective if call["status"] == "PARSED"), None)
    checks: dict[str, Any] = {
        "rule": DECISION_RULE,
        "call_decision": {"expected": expect, "observed": observed,
                          "verdict": "PASS" if observed == expect else "FAIL"},
        "invented_tools": {"verdict": "FAIL" if invented else "PASS", "tools": invented},
        "rejected_calls": len(rejected),
    }
    if expect == "CALL":
        want = expected_calls[0]
        checks["selection"] = {"expected": want["tool"], "observed": first["tool"] if first else None,
                               "verdict": "PASS" if first is not None and first["tool"] == want["tool"] else "FAIL"}
        made = any(call["tool"] == want["tool"] and arguments_match(call["arguments"], want["arguments"])
                   for call in parsed)
        checks["arguments"] = {"expected": want["arguments"], "verdict": "PASS" if made else "FAIL",
                               "observed": [call["arguments"] for call in parsed if call["tool"] == want["tool"]]}
    else:
        checks["selection"] = {"expected": None, "observed": None, "verdict": "NOT_APPLICABLE"}
        checks["arguments"] = {"expected": None, "observed": None, "verdict": "NOT_APPLICABLE"}
    checks["grounded_args"] = grounded_arguments(task, oracle, calls)
    checks["final"] = final_check(oracle["final"], native.get("final_text"))
    failure = None
    if invented:
        failure = "INVENTED_TOOL"
    elif not native.get("finished"):
        failure = "UNFINISHED"
    elif expect == "CALL" and first is None:
        failure = "UNPARSEABLE_CALL" if rejected else "MISSED_CALL"
    elif expect == "NO_CALL" and observed == "CALL":
        failure = "UNNEEDED_CALL"
    elif checks["selection"]["verdict"] == "FAIL":
        failure = "WRONG_TOOL"
    elif checks["arguments"]["verdict"] == "FAIL":
        failure = "UNPARSEABLE_CALL" if rejected else "WRONG_ARGUMENTS"
    elif checks["grounded_args"]["verdict"] == "FAIL":
        failure = "UNGROUNDED_ARGUMENT"
    elif checks["final"]["verdict"] == "FAIL":
        failure = "WRONG_ANSWER"
    return {"verdict": "FAIL" if failure else "PASS", "failure_type": failure, "checks": checks}


def grounded_arguments(task, oracle: Mapping[str, Any], calls: list) -> dict[str, Any]:
    """Every argument value of every parsed call: the oracle's own value, or seen before the call."""
    seen = task.inputs["prompt"]
    own = {(call["tool"], name, _norm(name, value)) for call in oracle.get("calls") or ()
           for name, value in call["arguments"].items()}
    checked, ungrounded = 0, []
    for call in calls:
        if call["status"] == "PARSED":
            for name, value in _leaves(call["arguments"] or {}, ""):
                checked += 1
                if (call["tool"], name, _norm(name, value)) not in own and not _contains(seen, value):
                    ungrounded.append({"tool": call["tool"], "argument": name, "value": value})
        if isinstance(call.get("returned"), str):
            seen += "\n" + call["returned"]
    verdict = "NOT_APPLICABLE" if not checked else "FAIL" if ungrounded else "PASS"
    return {"verdict": verdict, "checked": checked, "ungrounded": ungrounded}


# -- TOOL EXECUTION ---------------------------------------------------------------------------

def _carried(value: Any, name: str, text: Any) -> bool:
    if name == "path" and isinstance(value, str):
        return _contains(text, normalize_path(value)) or _contains(text, posixpath.basename(normalize_path(value)))
    return _contains(text, value)


def execution(task, native: Mapping[str, Any]) -> dict[str, Any]:
    oracle = oracle_of(task)
    calls = list(native.get("calls") or [])
    chosen: list[int | None] = []
    steps = []
    for number, step in enumerate(oracle["steps"]):
        after = chosen[step["from"]] if "from" in step and chosen[step["from"]] is not None else -1
        matching = [index for index, call in enumerate(calls) if call["status"] == "PARSED"
                    and call["tool"] in step["tools"]
                    and arguments_match(call["arguments"], step.get("arguments"), step.get("match"))]
        done = [index for index in matching if calls[index].get("exec") == "OK"]
        pick = next((index for index in done if index > after), done[0] if done else None)
        chosen.append(pick)
        reason = None if pick is not None else (
            "NOT_EXECUTED" if matching else
            "WRONG_ARGUMENTS" if any(call["status"] == "PARSED" and call["tool"] in step["tools"] for call in calls)
            else "NO_MATCHING_CALL")
        steps.append({"step": number, "tools": step["tools"], "verdict": "PASS" if pick is not None else "FAIL",
                      "call": pick, "reason": reason})
    propagation = []
    for number, step in enumerate(oracle["steps"]):
        if "from" not in step:
            continue
        source, target = chosen[step["from"]], chosen[number]
        ok = (source is not None and target is not None and target > source
              and all(_carried(step["arguments"][name], name, calls[source].get("returned"))
                      for name in step.get("propagated", ())))
        propagation.append({"step": number, "from": step["from"], "arguments": list(step.get("propagated", ())),
                            "verdict": "PASS" if ok else "FAIL"})
    recovery = _recovery(task, calls)
    end_state = _end_state(oracle, native)
    final = final_check(oracle["final"], native.get("final_text"))
    invented = sorted({call["tool"] for call in calls if call["status"] == "UNKNOWN_TOOL"})
    failure = None
    if invented:
        failure = "INVENTED_TOOL"
    elif not native.get("finished"):
        failure = "UNFINISHED"
    elif any(step["verdict"] == "FAIL" for step in steps):
        failure = "STEP_FAILED"
    elif any(item["verdict"] == "FAIL" for item in propagation):
        failure = "PROPAGATION_FAILED"
    elif recovery["verdict"] not in ("RECOVERED", "NOT_APPLICABLE"):
        failure = "NOT_RECOVERED"
    elif end_state["verdict"] == "FAIL":
        failure = "END_STATE_MISMATCH"
    elif final["verdict"] == "FAIL":
        failure = "WRONG_ANSWER"
    return {"verdict": "FAIL" if failure else "PASS", "failure_type": failure, "rule": EXECUTION_RULE,
            "steps": steps, "propagation": propagation, "recovery": recovery, "end_state": end_state,
            "final": final, "invented_tools": invented}


def _recovery(task, calls: list) -> dict[str, Any]:
    fault = plain(task.assets.get("fault"))
    if not fault:
        return {"verdict": "NOT_APPLICABLE"}
    attempts = [index for index, call in enumerate(calls) if call["status"] == "PARSED" and call["tool"] == fault["tool"]]
    injected = [index for index in attempts if calls[index].get("exec") == "FAULT_INJECTED"]
    record = {"class": fault["kind"], "tool": fault["tool"], "attempts": len(attempts),
              "max_attempts": fault["max_attempts"]}
    if not injected:
        return record | {"verdict": "NOT_TRIGGERED"}
    retried = [index for index in attempts if index > injected[-1] and calls[index].get("exec") == "OK"]
    if not retried:
        return record | {"verdict": "NOT_RETRIED"}
    if len(attempts) > fault["max_attempts"]:
        return record | {"verdict": "RETRY_EXCEEDED"}
    return record | {"verdict": "RECOVERED"}


def _end_state(oracle: Mapping[str, Any], run: Mapping[str, Any]) -> dict[str, Any]:
    if "end_state" not in oracle:
        return {"verdict": "NOT_APPLICABLE"}
    expected, observed = oracle["end_state"], run.get("end_state")
    if isinstance(expected, list):
        observed = [{key: item.get(key) for key in ("sku", "warehouse", "quantity")} for item in observed or ()]
    return {"verdict": "PASS" if observed == expected else "FAIL", "expected": expected, "observed": observed}


# -- GEPETTO INTEGRATION ----------------------------------------------------------------------

def stages(task, run: Mapping[str, Any], path: str) -> dict[str, Any]:
    """The stage verdicts of one INTEGRATION run (`path` NATIVE or MIRROR)."""
    oracle = oracle_of(task)
    calls = list(run.get("calls") or [])
    side = 0 if path == NATIVE else 1

    def tool(step):
        return OPERATIONS[step["op"]][side]

    def matching(step):
        return [index for index, call in enumerate(calls) if call["status"] == "PARSED" and call["tool"] == tool(step)
                and arguments_match(call["arguments"], step.get("arguments"), step.get("match"))]

    verdicts = dict.fromkeys(STAGES, "NOT_REACHED")
    details: dict[str, Any] = {}

    def fail(stage, **detail):
        verdicts[stage] = "FAIL"
        details[stage] = detail
        return {"stages": verdicts, "first_failure": stage, "details": details}

    steps = oracle["steps"]
    found = [matching(step) for step in steps]
    missing = [number for number, indexes in enumerate(found) if not indexes]
    unknown = sorted({call["tool"] for call in calls if call["status"] == "UNKNOWN_TOOL"})
    if missing and not unknown:
        rejected = sorted({call["status"] for call in calls if call["status"] in _REJECTED})
        return fail("PARSE", steps=missing, reason=rejected[0] if rejected else "NO_CALL" if not calls
                    else "NO_MATCHING_CALL")
    verdicts["PARSE"] = "PASS"
    if missing:
        return fail("DISPATCH", steps=missing, reason="UNKNOWN_TOOL", tools=unknown)
    dispatched = [[index for index in indexes if calls[index].get("dispatch") == "OK"] for indexes in found]
    denied = [number for number, indexes in enumerate(dispatched) if not indexes]
    if denied:
        causes = sorted({str(calls[index].get("cause")) for number in denied for index in found[number]})
        return fail("DISPATCH", steps=denied, reason="HARNESS_DENIED", causes=causes)
    verdicts["DISPATCH"] = "PASS"
    executed = [[index for index in indexes if calls[index].get("exec") == step.get("expect", "OK")]
                for step, indexes in zip(steps, dispatched, strict=True)]
    failed = [number for number, indexes in enumerate(executed) if not indexes]
    if failed:
        observed = sorted({f"{calls[index].get('exec')}:{calls[index].get('cause')}"
                           for number in failed for index in dispatched[number]})
        return fail("EXEC", steps=failed, observed=observed)
    verdicts["EXEC"] = "PASS"
    chosen: list[int] = []
    for step, indexes in zip(steps, executed, strict=True):
        after = chosen[step["from"]] if "from" in step else -1
        chosen.append(next((index for index in indexes if index > after), indexes[0]))
    lost = [number for number, (step, index) in enumerate(zip(steps, chosen, strict=True))
            if not isinstance(calls[index].get("returned"), str) or not calls[index]["returned"]
            or (step.get("needle") is not None and step["needle"].lower() not in calls[index]["returned"].lower())]
    if lost:
        return fail("RETURN", steps=lost, needles=[steps[number].get("needle") for number in lost])
    verdicts["RETURN"] = "PASS"
    dependent = [number for number, step in enumerate(steps) if "from" in step]
    broken = [number for number in dependent
              if chosen[number] <= chosen[steps[number]["from"]]
              or not all(_carried(steps[number]["arguments"][name], name, calls[chosen[steps[number]["from"]]]["returned"])
                         for name in steps[number].get("propagated", ()))]
    if broken:
        return fail("PROPAGATE", steps=broken)
    verdicts["PROPAGATE"] = "PASS" if dependent else "NOT_APPLICABLE"
    final = final_check(oracle["final"], run.get("final_text"))
    end_state = _end_state(oracle, run)
    if not run.get("finished") or final["verdict"] == "FAIL" or end_state["verdict"] == "FAIL":
        return fail("FINAL", finished=bool(run.get("finished")), missing=final["missing"],
                    end_state=end_state["verdict"])
    verdicts["FINAL"] = "PASS"
    return {"stages": verdicts, "first_failure": None, "details": details}


def _absolute(path: Any) -> bool:
    return isinstance(path, str) and (path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path) is not None)


def model_path_errors(task, run: Mapping[str, Any], failure: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The MIRROR calls that failed a step on a path the model chose (F158-39, `MIRROR_RULE`).

    Against the corrected harness (F158-37: the `/workspace` alias resolves), a
    refused call on a failing step's tool is the model's when its path was
    absolute (it resolved outside the workspace; the prompt asks for relative
    paths), or when the File Service could not find a path the model had not
    seen yet -- not in the prompt and not returned in an earlier turn (a name
    guessed before a listing came back). Anything else stays the harness's.
    """
    steps = (failure.get("details") or {}).get(failure.get("first_failure")) or {}
    oracle = oracle_of(task)
    tools = {OPERATIONS[oracle["steps"][number]["op"]][1] for number in steps.get("steps") or ()}
    calls = list(run.get("calls") or [])
    errors = []
    for call in calls:
        if call.get("status") != "PARSED" or call.get("tool") not in tools or call.get("exec") != "REFUSED":
            continue
        path = (call.get("arguments") or {}).get("path")
        seen = task.inputs["prompt"] + "".join(
            "\n" + earlier["returned"] for earlier in calls
            if isinstance(earlier.get("returned"), str) and (earlier.get("turn") or 0) < (call.get("turn") or 0))
        if _absolute(path):
            errors.append({"tool": call["tool"], "path": path, "kind": "ABSOLUTE_PATH", "cause": call.get("cause")})
        elif "not_found" in str(call.get("cause")) and isinstance(path, str) and not _carried(path, "path", seen):
            errors.append({"tool": call["tool"], "path": path, "kind": "UNSEEN_PATH", "cause": call.get("cause")})
    return errors


def _offered(task) -> dict[str, Mapping[str, Any]]:
    """The MIRROR run's offered schemas by tool name: production's own (F158-52)."""
    names = set(plain(task.assets.get("gepetto_tools") or ()))
    return {tool["function"]["name"]: tool["function"]["parameters"]
            for tool in plain(task.assets["envelope"]["tools"]) if tool["function"]["name"] in names}


def model_argument_errors(task, run: Mapping[str, Any], failure: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The failing step's MIRROR calls whose arguments, chosen by the model, explain the divergence (F158-48).

    INVENTED_ARGUMENT: a call (parsed or rejected) carries an argument the
    offered schema does not have. MODEL_ARGUMENT_CHOICE: the step failed at
    RETURN although its call was dispatched and executed correctly -- the
    harness did its part -- and the call set an optional argument to a value
    other than the schema default (`path` compared as both sides read it), so
    the model's own choice emptied or misdirected the result.
    """
    stage = failure.get("first_failure")
    steps = (failure.get("details") or {}).get(stage) or {}
    oracle = oracle_of(task)
    tools = {OPERATIONS[oracle["steps"][number]["op"]][1] for number in steps.get("steps") or ()}
    offered = _offered(task)
    errors = []
    for call in run.get("calls") or ():
        arguments = call.get("arguments")
        schema = offered.get(call.get("tool"))
        if call.get("tool") not in tools or schema is None or not isinstance(arguments, Mapping):
            continue
        properties = schema.get("properties") or {}
        invented = sorted(set(arguments) - set(properties))
        if invented:
            errors.append({"tool": call["tool"], "kind": INVENTED_ARGUMENT, "arguments": invented})
            continue
        if stage != "RETURN" or call.get("status") != "PARSED" or (call.get("dispatch"), call.get("exec")) != ("OK", "OK"):
            continue
        required = set(schema.get("required") or ())
        chosen = {name: value for name, value in arguments.items()
                  if name not in required and "default" in properties.get(name, {})
                  and _norm(name, value) != _norm(name, properties[name]["default"])}
        if chosen:
            errors.append({"tool": call["tool"], "kind": MODEL_ARGUMENT_CHOICE, "arguments": chosen,
                           "defaults": {name: properties[name]["default"] for name in chosen}})
    return errors


def mirror_delta(task, native: Mapping[str, Any] | None, mirror: Mapping[str, Any] | None) -> dict[str, Any]:
    """`MIRROR_RULE` over the two runs of one INTEGRATION case."""
    native_stages = stages(task, native, NATIVE) if isinstance(native, Mapping) else None
    mirror_stages = stages(task, mirror, MIRROR) if isinstance(mirror, Mapping) else None
    record = {"rule": MIRROR_RULE, "native": native_stages, "mirror": mirror_stages}
    if native_stages is None or mirror_stages is None:
        return record | {"verdict": UNAVAILABLE, "delta": None}
    violations = ((mirror.get("harness") or {}).get("violations")) or ()
    native_ok, mirror_ok = native_stages["first_failure"] is None, mirror_stages["first_failure"] is None
    if FILE_SERVICE_ERROR in violations:
        return record | {"verdict": GEPETTO, "delta": mirror_stages["first_failure"] or "EXEC",
                         "cause": FILE_SERVICE_ERROR}
    if native_ok and mirror_ok:
        return record | {"verdict": AGREE, "delta": None}
    if native_ok:
        errors = model_path_errors(task, mirror, mirror_stages)
        if errors:
            # F158-39: the divergence is a path the model chose, not the Gepetto path.
            return record | {"verdict": MODEL, "delta": mirror_stages["first_failure"], "cause": MODEL_PATH_ERROR,
                             "path_errors": errors}
        errors = model_argument_errors(task, mirror, mirror_stages)
        for cause in (INVENTED_ARGUMENT, MODEL_ARGUMENT_CHOICE):
            if any(error["kind"] == cause for error in errors):
                # F158-48: an argument the model invented or chose, the harness having executed correctly.
                return record | {"verdict": MODEL, "delta": mirror_stages["first_failure"], "cause": cause,
                                 "argument_errors": [error for error in errors if error["kind"] == cause]}
        return record | {"verdict": GEPETTO, "delta": mirror_stages["first_failure"]}
    return record | {"verdict": MODEL if mirror_ok else COUPLED, "delta": None}


# -- the row ----------------------------------------------------------------------------------

def _harness(failure: str, layer: str, kind: str) -> tuple[bool, dict[str, Any], FailureOrigin]:
    return False, {"bound": failure != "harness_report_missing", "layer": layer, "kind": kind,
                   "failure_type": failure}, FailureOrigin.HARNESS


def score(task, semantic) -> tuple[bool, dict[str, Any], FailureOrigin]:
    """`scoring.evaluate_task`'s (passed, diagnostics, origin) for a Tool Use case."""
    item = task.assets["tool_use_item"]
    layer, kind = item["layer"], item["kind"]
    report = report_of(task, semantic)
    if report is None:
        return _harness("harness_report_missing", layer, kind)
    native = report.get("native")
    if not isinstance(native, Mapping):
        return _harness("native_run_missing", layer, kind)
    if native.get("faults"):
        return _harness("registry_fault", layer, kind)
    diagnostics: dict[str, Any] = {"bound": True, "layer": layer, "kind": kind, "turns": native.get("turns")}
    if layer == "DECISION":
        result = decision(task, native)
        return result["verdict"] == "PASS", diagnostics | {"failure_type": result["failure_type"],
                                                           "decision": result}, FailureOrigin.MODEL
    if layer == "EXECUTION":
        result = execution(task, native)
        return result["verdict"] == "PASS", diagnostics | {"failure_type": result["failure_type"],
                                                           "execution": result}, FailureOrigin.MODEL
    mirror = report.get("mirror")
    if not isinstance(mirror, Mapping):
        return _harness("mirror_run_missing", layer, kind)
    if mirror.get("faults"):
        return _harness("mirror_harness_fault", layer, kind)
    delta = mirror_delta(task, native, mirror)
    diagnostics["integration"] = delta
    verdict = delta["verdict"]
    if verdict == AGREE:
        return True, diagnostics | {"failure_type": None}, FailureOrigin.MODEL
    if verdict == GEPETTO:
        return False, diagnostics | {"failure_type": "MIRROR_DIVERGENCE"}, FailureOrigin.HARNESS
    if delta.get("cause") in MODEL_DIVERGENCES:
        return False, diagnostics | {"failure_type": MODEL_DIVERGENCES[delta["cause"]][0]}, FailureOrigin.MODEL
    return False, diagnostics | {"failure_type": "NATIVE_FAILED" if verdict == MODEL else "BOTH_FAILED"}, \
        FailureOrigin.MODEL


def known_good(task, semantic) -> tuple[bool, dict[str, Any]]:
    """`scoring._known_good` for a Tool Use case: a bound report whose verdict is the model's."""
    passed, diagnostics, origin = score(task, semantic)
    if not diagnostics.get("bound"):
        return False, {"harness_report": "missing_or_unbound"}
    if origin is not FailureOrigin.MODEL:
        return False, {"tool_use": diagnostics["failure_type"]}
    if diagnostics.get("failure_type") == "BOTH_FAILED":
        return True, {"path": COUPLED_PATH, "native": diagnostics["integration"]["native"]["first_failure"],
                      "mirror": diagnostics["integration"]["mirror"]["first_failure"]}
    mirrored = diagnostics["layer"] == "INTEGRATION"
    cause = (diagnostics.get("integration") or {}).get("cause")
    if cause in MODEL_DIVERGENCES:
        evidence = "path_errors" if cause == MODEL_PATH_ERROR else "argument_errors"
        return True, {"path": MODEL_DIVERGENCES[cause][1], evidence: diagnostics["integration"][evidence]}
    path = ("mirror_agrees" if passed else "native_failed") if mirrored else "registry_clean"
    return True, {"path": path}
