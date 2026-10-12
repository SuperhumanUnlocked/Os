"""The PRETEST engine: the OpenAI-compatible protocol client behind the process wall.

The PRETEST pack checks the served runtime's protocol behaviour: finish reasons,
parser output, stop and length handling, streaming (TTFT) and error replies.
Inspect normalises exactly those facts away, so this engine speaks the protocol
itself. It runs behind the same process wall and `ExecutionDeadline` as every
Method-v2 task (`execution._method_worker` is its only caller outside this
package), binds the model through the preflight's own `_parse_model_inventory`
/ `_bind_live_model`, and returns an `AssessmentResult` whose `semantic_evidence`
carries the raw facts `verdict.evaluate_pretest` judges. It records facts only;
it never decides PASS or FAIL -- except that it asks the verdict whether a
sampling-sensitive attempt needs its one confirmation repeat.

Moved here from `inspect_adapter.py` (BL-158 WO-1-C2b).
"""
from __future__ import annotations

import json
import re
import threading
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from ...contracts import AssessmentResult, AssessmentSubject, AssessmentTask
from ...execution import (
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentRecovery,
    ExecutionDeadline,
)
from ...inspect_adapter import (
    _bind_live_model,
    _is_timeout_failure,
    _models_url,
    _parse_model_inventory,
    _plain,
)
from ...records import FailureOrigin

_PRETEST_RESPONSE_LIMIT = 4 * 1024 * 1024
_PRETEST_TEXT_LIMIT = 4000
_PRETEST_SAMPLING_KEYS = ("temperature", "top_p", "seed", "presence_penalty", "frequency_penalty")
#: Every generation check's completion budget (BL-158 WO-3-B, PL ruling): a thinking model
#: spends its reasoning inside it. Not a Subject value and not in any task identity; P6's cap
#: (8) and P8's decode probe (256) keep their own, task-bound budgets.
_PRETEST_GENERATION_MAX_TOKENS = 8192
#: Request fields a Subject's `extra_body` may not replace: the check owns them.
_PRETEST_OWNED_FIELDS = frozenset({"model", "messages", "tools", "tool_choice", "stream", "stream_options",
                                   "max_tokens", "stop"})
# Whole words only: a bare "oom" substring also matches "boom" or "room" (WO-1-C2b).
_PRETEST_OOM = re.compile(r"\b(?:out of memory|cuda error|oom)\b")


class PretestTransportError(Exception):
    """The runtime could not be reached, timed out, or answered as a broken runtime.

    `code` is the typed observation (`UNREACHABLE`, `TIMEOUT`, `RUNTIME_5XX`,
    `RUNTIME_OOM`, `PROTOCOL_INVALID_JSON`): always the runtime's, never the model's.
    """

    def __init__(self, code: str, message: str, *, timeout: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.timeout = timeout


def urllib_transport(method: str, url: str, *, headers: Mapping[str, str], body: Any,
                     timeout: float, stream: bool) -> tuple[int, Any]:
    """`(status, chunks)`: the response body as an iterable of byte chunks
    (lines when streaming). An HTTP error status is returned, not raised."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=data, headers=dict(headers), method=method)
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        return error.code, [error.read(_PRETEST_RESPONSE_LIMIT)]
    except (URLError, OSError, TimeoutError) as error:
        timeout_hit = _is_timeout_failure(error)
        raise PretestTransportError("TIMEOUT" if timeout_hit else "UNREACHABLE",
                                    f"{type(error).__name__}: {error}", timeout=timeout_hit) from error

    def chunks():
        with response:
            if stream:
                yield from response
            else:
                yield response.read(_PRETEST_RESPONSE_LIMIT + 1)

    return response.status, chunks()


def _clip(value: Any) -> Any:
    return value[:_PRETEST_TEXT_LIMIT] if isinstance(value, str) else value


def _public(reply: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in reply.items() if key != "raw_message"}


class _PretestSession:
    """One check's exchanges with the Subject, bounded by the check's own deadline."""

    def __init__(self, subject: AssessmentSubject, target: AssessmentExecutionTarget, transport,
                 clock, expires_at: float) -> None:
        self.subject, self.target, self.transport, self.clock = subject, target, transport, clock
        self.expires_at = expires_at
        self.exchanges: list[dict[str, Any]] = []
        self.walls: list[float] = []
        self.usage: list[Mapping[str, Any]] = []
        self.model: str | None = None
        #: P8's time to first streamed token, or None (WO-1-D1: a metrics key, not a fact).
        self.ttft: float | None = None

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.target.api_key is not None:
            headers["Authorization"] = f"Bearer {self.target.api_key}"
        return headers

    def _drain(self, chunks, on_chunk, started: float) -> bytearray:
        """The response body, read inside the check's own deadline end to end (BL-158 WO-5-C1).

        The transport's `timeout` bounds each socket read, not the whole body: a streamed reply
        that keeps sending (P8) used to run past its limit. The body is read on a reader thread
        and the check waits only until its deadline; a chunk that arrives after it, or a read
        still blocked at it, is the check's TIMEOUT. A reader left blocked ends with its socket
        timeout; nothing it reads afterwards is used.
        """
        collected = bytearray()
        outcome: dict[str, BaseException] = {}

        def pump() -> None:
            try:
                for chunk in chunks:
                    collected.extend(chunk)
                    if on_chunk is not None:
                        on_chunk(chunk, self.clock() - started)
                    if len(collected) > _PRETEST_RESPONSE_LIMIT:
                        raise PretestTransportError("PROTOCOL_INVALID_JSON", "response exceeds the PRETEST limit")
                    if self.clock() > self.expires_at:
                        raise PretestTransportError("TIMEOUT", "PRETEST check deadline exhausted while reading",
                                                    timeout=True)
            except BaseException as error:  # handed to the waiting check below
                outcome["error"] = error

        reader = threading.Thread(target=pump, name="pretest-read", daemon=True)
        reader.start()
        reader.join(max(0.0, self.expires_at - self.clock()))
        if reader.is_alive():
            raise PretestTransportError("TIMEOUT", "PRETEST check deadline exhausted while reading", timeout=True)
        if "error" in outcome:
            raise outcome["error"]
        return collected

    def request(self, method: str, url: str, body: Any = None, *, stream: bool = False,
                on_chunk=None) -> tuple[int, bytes, float]:
        remaining = self.expires_at - self.clock()
        if remaining <= 0:
            raise PretestTransportError("TIMEOUT", "PRETEST check deadline exhausted", timeout=True)
        started = self.clock()
        status, chunks = self.transport(method, url, headers=self._headers(), body=body,
                                        timeout=remaining, stream=stream)
        try:
            collected = self._drain(chunks, on_chunk, started)
        except (OSError, TimeoutError) as error:
            hit = _is_timeout_failure(error)
            raise PretestTransportError("TIMEOUT" if hit else "UNREACHABLE", f"{type(error).__name__}: {error}",
                                        timeout=hit) from error
        wall = self.clock() - started
        self.walls.append(wall)
        self.exchanges.append({"method": method, "path": urlsplit(url).path, "status": status,
                               "wall_seconds": round(wall, 6)})
        if status >= 500:
            text = bytes(collected).decode("utf-8", "replace")
            oom = _PRETEST_OOM.search(text.lower()) is not None
            raise PretestTransportError("RUNTIME_OOM" if oom else "RUNTIME_5XX", f"HTTP {status}: {_clip(text)}")
        return status, bytes(collected), wall

    @staticmethod
    def json_body(raw: bytes) -> Any:
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            return None

    def bind(self) -> str:
        """The served model id, through the preflight's own parser and binding rule."""
        if self.model is None:
            status, raw, _wall = self.request("GET", _models_url(self.target.endpoint))
            if status != 200:
                raise AssessmentExecutionError(f"model inventory returned HTTP {status}")
            bound = _bind_live_model(self.subject, self.target, _parse_model_inventory(raw))
            self.model = bound.provider_model_id
        return self.model

    def sampling(self, **overrides: Any) -> dict[str, Any]:
        """The Subject's own declared sampling, so the check sees what production sends.

        The Subject's `extra_body` (per-request runtime fields such as vLLM's
        `thinking_token_budget` or `chat_template_kwargs`, WO-3-B) is merged as Inspect
        merges it, except the fields the check owns. `max_tokens` is the check's
        (`_PRETEST_GENERATION_MAX_TOKENS` unless the check names its own).
        """
        declared = _plain(self.subject.sampling_parameters)
        declared = declared if isinstance(declared, Mapping) else {}
        extra = declared.get("extra_body")
        values = {key: value for key, value in (extra.items() if isinstance(extra, Mapping) else ())
                  if key not in _PRETEST_OWNED_FIELDS}
        values |= {key: declared[key] for key in _PRETEST_SAMPLING_KEYS if declared.get(key) is not None}
        values["max_tokens"] = _PRETEST_GENERATION_MAX_TOKENS
        return values | overrides

    def chat(self, messages: list, **extra: Any) -> dict[str, Any]:
        """One chat completion, reduced to the facts the scorer reads."""
        body = {"model": self.bind(), "messages": messages, **self.sampling(**extra)}
        status, raw, wall = self.request("POST", self.target.endpoint.rstrip("/") + "/chat/completions", body)
        payload = self.json_body(raw)
        if status != 200:
            error = payload.get("error", payload) if isinstance(payload, Mapping) else None
            message = (error.get("message") if isinstance(error, Mapping) else None) or raw.decode(
                "utf-8", "replace")
            return {"status": status, "rejected": True, "error": _clip(str(message)),
                    "error_is_json": isinstance(payload, Mapping)}
        choices = payload.get("choices") if isinstance(payload, Mapping) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, Mapping) or not isinstance(choice.get("message"), Mapping):
            raise PretestTransportError("PROTOCOL_INVALID_JSON", "chat completion lacks choices[0].message")
        message = choice["message"]
        if isinstance(payload.get("usage"), Mapping):
            self.usage.append(payload["usage"])
        reasoning_key = next((key for key in ("reasoning_content", "reasoning")
                              if isinstance(message.get(key), str) and message[key].strip()), None)
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") if isinstance(call, Mapping) else None
            if isinstance(function, Mapping):
                calls.append({"id": call.get("id"), "name": function.get("name"),
                              "arguments": function.get("arguments")})
        return {"status": status, "rejected": False, "finish_reason": choice.get("finish_reason"),
                "content": _clip(message.get("content") or ""), "reasoning_field": reasoning_key,
                "reasoning": _clip(message.get(reasoning_key) or "") if reasoning_key else "",
                "tool_calls": calls, "wall_seconds": round(wall, 6), "raw_message": message}

    def post(self, body: Mapping[str, Any], **kwargs: Any) -> tuple[int, bytes, float]:
        return self.request("POST", self.target.endpoint.rstrip("/") + "/chat/completions", dict(body), **kwargs)


def _pretest_p1(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    root = urlsplit(session.target.endpoint)
    status, raw, _wall = session.request("GET", f"{root.scheme}://{root.netloc}/version")
    payload = session.json_body(raw)
    answered = (status == 200 and isinstance(payload, Mapping) and isinstance(payload.get("version"), str)
                and bool(payload["version"].strip()))
    facts: dict[str, Any] = {"version_status": status,
                             "version_endpoint": "ANSWERED" if answered else "ABSENT" if status == 404 else "REJECTED"}
    status, raw, _wall = session.request("GET", _models_url(session.target.endpoint))
    facts["models_status"] = status
    facts["model_artifact"] = session.subject.model_artifact
    try:
        inventory = _parse_model_inventory(raw) if status == 200 else {}
        facts["served_models"] = sorted(inventory)
        facts["bound_model"] = _bind_live_model(session.subject, session.target, inventory).provider_model_id
    except AssessmentExecutionError as error:
        facts["bound_model"] = None
        facts["binding_error"] = str(error)
    return facts


def _pretest_p2(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {"reply": _public(session.chat(list(inputs["messages"])))}


def _pretest_p3(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": inputs["system"]}]
    replies = []
    for turn in inputs["turns"]:
        messages.append({"role": "user", "content": turn})
        reply = session.chat(list(messages))
        replies.append(_public(reply))
        if reply["rejected"]:
            break
        messages.append({"role": "assistant", "content": reply["content"]})
    return {"replies": replies}


def _pretest_p4(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    return {"declared": session.subject.reasoning_parser is not None,
            "reply": _public(session.chat(list(inputs["messages"])))}


def _pretest_p5(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    facts: dict[str, Any] = {"declared": session.subject.tool_parser is not None}
    if not facts["declared"]:
        return facts
    messages = list(inputs["messages"])
    tools = list(inputs["tools"])
    first = session.chat(messages, tools=tools, tool_choice="auto")
    facts["first"] = _public(first)
    calls = first.get("tool_calls") or []
    if first["rejected"] or not calls:
        return facts
    call = calls[0]
    call_id = call["id"] or "call_pretest"
    messages = messages + [
        {"role": "assistant", "content": first["content"] or None,
         "tool_calls": [{"id": call_id, "type": "function",
                         "function": {"name": call["name"], "arguments": call["arguments"]}}]},
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(inputs["tool_result"], sort_keys=True)},
    ]
    facts["final"] = _public(session.chat(messages, tools=tools))
    return facts


def _pretest_p5b(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    """One request in the assessment's tool regime; the verdict needs a parsed `tool_calls` object."""
    facts: dict[str, Any] = {"declared": session.subject.tool_parser is not None}
    if not facts["declared"]:
        return facts
    facts["first"] = _public(session.chat(list(inputs["messages"]), tools=list(inputs["tools"]), tool_choice="auto"))
    return facts


def _pretest_p6(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    stop, cap = inputs["stop"], inputs["cap"]
    return {"stop": _public(session.chat(list(stop["messages"]), stop=list(stop["stop"]))),
            "cap": _public(session.chat(list(cap["messages"]), max_tokens=cap["max_tokens"]))}


def _pretest_p7(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    spec = inputs
    prompt = spec["head"] + spec["filler"] * spec["repetitions"] + spec["question"]
    return {"prompt_chars": len(prompt), "reply": _public(session.chat([{"role": "user", "content": prompt}]))}


def _pretest_p8(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    body = {"model": session.bind(), "messages": list(inputs["messages"]),
            **session.sampling(max_tokens=inputs["max_tokens"]),
            "stream": True, "stream_options": {"include_usage": True}}
    seen: dict[str, Any] = {"ttft": None, "finish_reason": None, "usage": None, "text": [], "streamed": False}
    pending = bytearray()

    def on_chunk(chunk: bytes, elapsed: float) -> None:
        pending.extend(chunk)
        while b"\n" in pending:
            line, _sep, rest = bytes(pending).partition(b"\n")
            pending[:] = rest
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("data:"):
                continue
            seen["streamed"] = True
            event = _PretestSession.json_body(text[5:].strip().encode("utf-8"))
            if not isinstance(event, Mapping):
                continue  # `[DONE]` and keep-alives
            if isinstance(event.get("usage"), Mapping):
                seen["usage"] = event["usage"]
            for choice in event.get("choices") or []:
                if not isinstance(choice, Mapping):
                    continue
                delta = choice.get("delta")
                if isinstance(delta, Mapping):
                    piece = "".join(str(delta.get(key) or "") for key in ("content", "reasoning_content", "reasoning"))
                    if piece and seen["ttft"] is None:
                        seen["ttft"] = elapsed
                    seen["text"].append(str(delta.get("content") or ""))
                if choice.get("finish_reason"):
                    seen["finish_reason"] = choice["finish_reason"]

    status, raw, wall = session.post(body, stream=True, on_chunk=on_chunk)
    facts: dict[str, Any] = {"status": status, "wall_seconds": round(wall, 6), "streamed": seen["streamed"]}
    if status != 200:
        facts["rejected"] = True
        return facts
    if not seen["streamed"]:
        # A runtime that ignores `stream` answers with one JSON body: TTFT is not observable.
        payload = _PretestSession.json_body(raw)
        choices = payload.get("choices") if isinstance(payload, Mapping) else None
        choice = choices[0] if isinstance(choices, list) and choices else None
        if not isinstance(choice, Mapping):
            raise PretestTransportError("PROTOCOL_INVALID_JSON", "performance reply is neither SSE nor JSON")
        seen["finish_reason"] = choice.get("finish_reason")
        seen["text"] = [str((choice.get("message") or {}).get("content") or "")]
        seen["usage"] = payload.get("usage") if isinstance(payload.get("usage"), Mapping) else None
    if seen["usage"] is not None:
        session.usage.append(seen["usage"])
    tokens = seen["usage"].get("completion_tokens") if seen["usage"] else None
    tokens = tokens if type(tokens) is int else None
    ttft = seen["ttft"]
    decode = wall - ttft if ttft is not None else wall
    session.ttft = round(ttft, 6) if ttft is not None else None
    facts |= {"rejected": False, "finish_reason": seen["finish_reason"], "content": _clip("".join(seen["text"])),
              "ttft_observed": ttft is not None, "output_tokens": tokens,
              "decode_seconds": round(decode, 6),
              "tokens_per_second": round(tokens / decode, 3) if tokens is not None and decode > 0 else None}
    return facts


def _pretest_p9(session: _PretestSession, inputs: Mapping[str, Any]) -> dict[str, Any]:
    status, raw, _wall = session.post({"model": session.bind(), **inputs["invalid_body"]})
    payload = session.json_body(raw)
    return {"status": status, "error_is_json": isinstance(payload, Mapping),
            "error_object": isinstance(payload, Mapping)
            and any(key in payload for key in ("error", "detail", "message"))}


_PRETEST_RUNNERS = {"P1": _pretest_p1, "P2": _pretest_p2, "P3": _pretest_p3, "P4": _pretest_p4,
                    "P5a": _pretest_p5, "P5b": _pretest_p5b, "P6": _pretest_p6, "P7": _pretest_p7,
                    "P8": _pretest_p8, "P9": _pretest_p9}


class PretestExecutionEngine:
    """Run one PRETEST check against an already served Subject. Records facts only.

    PRETEST-only: the process-wall worker (`execution._method_worker`) is its one
    caller outside this package. A sampling-sensitive check (P3/P5a/P5b/P7) whose first
    attempt is not a runtime failure is confirmed once
    (`verdict.needs_confirmation`, `PRETEST_CONFIRMATION_REPEATS`) inside the same
    stage deadline; both attempts are kept, the first one first.
    """

    def __init__(self, *, transport=None, clock=None, time_factor: Fraction | int = 1) -> None:
        """`time_factor` (BL-158 WO-5-A, F158-60): the run's Subject cost factor; each check's
        own limit is its `time_limit_seconds` × the factor, capped at `PRETEST_TIME_FACTOR_CAP`."""
        import time

        from .checks import PRETEST_TIME_FACTOR_CAP

        self._transport = transport or urllib_transport
        self._clock = clock or time.monotonic
        factor = Fraction(time_factor)
        if factor < 1:
            raise AssessmentExecutionError("the PRETEST time factor is at least 1")
        self.time_factor = min(factor, Fraction(PRETEST_TIME_FACTOR_CAP))

    def validate_target(self, *, subject: AssessmentSubject, target: AssessmentExecutionTarget) -> None:
        if not isinstance(subject, AssessmentSubject):
            raise AssessmentExecutionError("subject must be an AssessmentSubject")
        if not isinstance(target, AssessmentExecutionTarget):
            raise AssessmentExecutionError("target must be an AssessmentExecutionTarget")

    def preflight_target(self, *, subject: AssessmentSubject,
                         target: AssessmentExecutionTarget) -> AssessmentExecutionTarget:
        """No network: liveness and the served model ARE check P1, recorded with evidence."""
        self.validate_target(subject=subject, target=target)
        return target

    def recover_completed(self, **_kwargs: Any) -> AssessmentRecovery | None:
        return None

    def _attempt(self, check: str, subject: AssessmentSubject, target: AssessmentExecutionTarget,
                 inputs: Mapping[str, Any], seconds: float) -> dict[str, Any]:
        """One run of one check, bounded by `seconds`: facts, failure and its exchanges."""
        session = _PretestSession(subject, target, self._transport, self._clock, self._clock() + seconds)
        failure = None
        try:
            facts = _PRETEST_RUNNERS[check](session, inputs)
        except PretestTransportError as error:
            facts = {"transport": error.code}
            failure = {"origin": FailureOrigin.TRANSPORT_RUNTIME.value, "timeout": error.timeout,
                       "message": _clip(str(error))}
        except AssessmentExecutionError as error:
            # The model inventory does not bind the Subject: P1 names it, later checks record it.
            facts = {"binding_error": str(error)}
        return {"facts": facts, "failure": failure, "exchanges": session.exchanges,
                "walls": session.walls, "usage": session.usage, "model": session.model, "ttft": session.ttft}

    def execute(self, *, subject: AssessmentSubject, task: AssessmentTask, target: AssessmentExecutionTarget,
                evidence_dir: Path, deadline: ExecutionDeadline | None = None) -> AssessmentResult:
        from datetime import datetime, timezone
        from uuid import uuid4

        from .verdict import PRETEST_CONFIRMATION_REPEATS, needs_confirmation

        self.validate_target(subject=subject, target=target)
        check = task.assets.get("check")
        if task.assets.get("engine") != "pretest" or check not in _PRETEST_RUNNERS:
            raise AssessmentExecutionError(f"not a PRETEST task: {task.task_id}")
        # F158-60: the check's base limit scaled by the (capped) Subject factor.
        ceiling = float(task.assets["time_limit_seconds"] * self.time_factor)
        # Plain JSON values: the frozen task inputs are sent on the wire.
        inputs = _plain(task.inputs)
        started_at = datetime.now(timezone.utc).isoformat()

        def budget() -> float:
            # Each attempt gets the check's own ceiling, inside the stage deadline the caller passes.
            return min(ceiling, deadline.remaining_seconds()) if deadline is not None else ceiling

        attempts = [self._attempt(check, subject, target, inputs, budget())]
        for _repeat in range(PRETEST_CONFIRMATION_REPEATS):
            if not needs_confirmation(task, attempts[-1]["facts"], attempts[-1]["failure"]):
                break
            try:
                seconds = budget()
            except AssessmentExecutionError:
                break   # the stage deadline is spent: the verdict records CONFIRMATION_NOT_RUN
            attempts.append(self._attempt(check, subject, target, inputs, seconds))

        final = attempts[-1]
        facts = final["facts"]
        if check == "P3" and facts.get("replies"):
            last = facts["replies"][-1]
        elif check == "P8":
            last = facts
        else:
            last = facts.get("final") or facts.get("first") or facts.get("reply") or facts.get("cap") or {}
        usages = [item for attempt in attempts for item in attempt["usage"]]
        walls = [wall for attempt in attempts for wall in attempt["walls"]]
        usage = {name: (sum(int(item.get(key) or 0) for item in usages) if usages else None)
                 for name, key in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                                   ("total_tokens", "total_tokens"))}
        # OpenAI-compatible runtimes report reasoning under completion_tokens_details.
        reasoning = [item["completion_tokens_details"].get("reasoning_tokens") for item in usages
                     if isinstance(item.get("completion_tokens_details"), Mapping)]
        usage["reasoning_tokens"] = (sum(reasoning) if reasoning and all(type(r) is int for r in reasoning)
                                     else None)
        total = round(sum(walls), 6) if walls else None
        working = facts.get("decode_seconds", total) if check == "P8" else total
        ttft = final["ttft"]
        timing = {"total_seconds": total, "working_seconds": working, "ttft_seconds": ttft,
                  # What `working_seconds` (and so tokens/s) measures: only P8 isolates decode.
                  "throughput_kind": "DECODE" if check == "P8" and ttft is not None else "END_TO_END"}
        if ttft is None:
            timing["ttft_reason"] = "NO_STREAMED_TOKEN" if check == "P8" else "NOT_MEASURED_BY_CHECK"
        semantic = {
            "schema_version": 1,
            "assistant_text": last.get("content") if isinstance(last, Mapping) else None,
            "tool_calls": [{"call_id": c.get("id"), "name": c.get("name"), "arguments": c.get("arguments")}
                           for c in (facts.get("first") or {}).get("tool_calls") or []],
            "tool_results": [],
            "stop_reason": last.get("finish_reason") if isinstance(last, Mapping) else None,
            "timing": timing,
            "usage": usage,
            "failure": final["failure"],
            "pretest": {
                "check": check,
                # F158-60: the limit each attempt started from (before the stage deadline's cut).
                "time_limit": {"base_seconds": task.assets["time_limit_seconds"],
                               "factor": {"numerator": self.time_factor.numerator,
                                          "denominator": self.time_factor.denominator},
                               "seconds": ceiling},
                # The first attempt is retained as `facts`; every attempt, in order, under `attempts`.
                "facts": attempts[0]["facts"],
                "exchanges": attempts[0]["exchanges"],
                "attempts": [{"facts": a["facts"], "failure": a["failure"], "exchanges": a["exchanges"]}
                             for a in attempts],
            },
        }
        return AssessmentResult.create(
            subject=subject, task=task, observation={"semantic_evidence": semantic}, output=None,
            run_id="pretest-" + uuid4().hex, started_at=started_at,
            completed_at=datetime.now(timezone.utc).isoformat(),
            provenance={"engine": {"name": "pretest", "protocol": "openai-chat-completions"},
                        "served_model": next((a["model"] for a in attempts if a["model"]), None)},
        )
