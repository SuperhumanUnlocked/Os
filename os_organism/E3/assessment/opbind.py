"""Operating-point binding probe: one short, identical probe per launch variant (BL-158 WO-3-B).

The pretest phase binds one frozen start set per Build by starting the runtime in
a few variants (MTP k, KV dtype, tool parser, GMU) and running the SAME probe
against each. This module is that probe. It is not a method stage and has no
identity: nothing here enters `plan_identity()`, a task identity or the store.
Its output is one JSON line and one Markdown row per variant for the Build
Card; the binding decision stays the operator's.

Four fixed items, each streamed so TTFT is observable:
- `decode`: a 256-token generation (TTFT, decode tokens/s);
- `reasoning`: one arithmetic item with an exact oracle;
- `tool`: PRETEST P5b's request as it is (the production Worker system prompt,
  user turn and tool set, one history turn) -- parsed `tool_calls` yes/no;
- `context`: one retrieval question in a ~32k-token prompt (`--context-tokens` stages
  it, 32k → 262k, on the frozen variant). The prompt is fitted so its tokens plus
  the item's `max_tokens` stay within the served `max_model_len` (from `/models`)
  minus `CONTEXT_MARGIN`, measured with the runtime's own `/tokenize`; a larger
  request is clamped and the line's `context_fit` says so;
- `multiturn` (only with `--multi-turn`, the `preserve_thinking` canary): turn 2
  resends turn 1 with its reasoning as `reasoning_content` and is answerable only
  from turn 1's answer; turn 2's prompt tokens show whether the template kept it.

Per item: TTFT, decode tokens/s, `tool_calls` parsed, `content` empty,
reasoning vs answer tokens (`records.token_split`), the cap kind
(`records.completion_cap_kind`) and any error. Per variant: MTP acceptance
from the runtime's `/metrics` counters (delta over the probe) and, from a
startup-log excerpt, the attention backend, KV-cache size, weights GiB and the
speculative-decoding lines.

Sampling comes from the Subject file (as the PRETEST engine sends it, plus
`top_k`/`min_p`/`repetition_penalty`); `chat_template_kwargs` per request
come from the flags. Run in the assessment world:
`python -m os_organism.E3.assessment.opbind --subject <file> --endpoint http://spark:8000/v1 --variant B1-mtp2`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .assessment_db import PRODUCTIVE_REFUSALS, admit_paths, refusal_line
from .instruments.pretest.checks import pretest_tasks
from .records import completion_cap_kind, token_split

PROBE_VERSION = "opbind-v1"
#: A Subject-file placeholder the pretest phase has not bound yet: never sent as a value.
UNBOUND = "TO_BIND"
#: The decode item's budget; every other item gets the PRETEST generation budget.
DECODE_MAX_TOKENS = 256
ITEM_MAX_TOKENS = 8192
REASONING_ORACLE = 12673
CONTEXT_CODE = "CEDAR-9182"
#: The context item's default prompt size; `--context-tokens` stages it (32k → 262k).
CONTEXT_TOKENS = 31_500
#: Tokens kept free under the served `max_model_len` besides the context item's `max_tokens`.
CONTEXT_MARGIN = 256
#: Shrink rounds when the runtime's own count of the fitted prompt is still over budget.
_FIT_ROUNDS = 4
#: PRETEST P7's calibration: 560 filler lines ~ 8,000 tokens. An estimate; the record keeps
#: the runtime's real `prompt_tokens`.
_LINES_PER_TOKEN = 560 / 8000
_FILLER = "The quick brown fox jumps over the lazy dog near the quiet river bank.\n"
#: The multi-turn canary (`--multi-turn`): turn 2 is answerable only from turn 1's answer.
_TURN_ONE = "Pick one prime number between 50 and 60 and state it."
_TURN_TWO = "Now double the number you picked. Reply with the result only."
_SAMPLING_KEYS = ("temperature", "top_p", "top_k", "min_p", "seed", "presence_penalty", "frequency_penalty",
                  "repetition_penalty")
_OWNED_FIELDS = frozenset({"model", "messages", "tools", "tool_choice", "stream", "stream_options", "max_tokens"})
_REASONING_KEYS = ("reasoning_content", "reasoning")
#: Prometheus exposes a counter `x` as `x_total`; both spellings are read.
_SPEC_COUNTERS = {"drafts": "vllm:spec_decode_num_drafts", "draft_tokens": "vllm:spec_decode_num_draft_tokens",
                  "accepted_tokens": "vllm:spec_decode_num_accepted_tokens"}
_SPEC_PER_POSITION = "vllm:spec_decode_num_accepted_tokens_per_pos"
_METRIC_LINE = re.compile(r"^(?P<name>[A-Za-z_:][\w:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>\S+)")
#: vLLM v0.29.0 startup log lines (platforms/cuda.py, v1/core/kv_cache_utils.py, v1/worker/gpu_model_runner.py).
_LOG_PATTERNS = {
    "attention_backend": re.compile(r"Using (\S+) attention backend"),
    "kv_cache_tokens": re.compile(r"GPU KV cache size: ([\d,]+) tokens"),
    "max_concurrency": re.compile(r"Maximum concurrency for ([\d,]+) tokens per request: ([\d.]+)x"),
    "weights_gib": re.compile(r"Model loading took ([\d.]+) GiB"),
}
_LOG_SPECULATIVE = re.compile(r"speculative|\bmtp\b|drafter|draft model", re.IGNORECASE)
_LOG_FAILURE = re.compile(r"out of memory|\boom\b|cuda error|Traceback", re.IGNORECASE)


class OpbindError(Exception):
    """The probe cannot run as asked (bad Subject file, endpoint or flag)."""


def urllib_transport(method: str, url: str, *, headers: Mapping[str, str], body: Any,
                     timeout: float, stream: bool) -> tuple[int, Any]:
    """`(status, chunks)`; an HTTP error status is returned, not raised. The probe's own
    client: the PRETEST engine stays PRETEST-only (`tests/test_pretest.py`)."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    try:
        response = urlopen(Request(url, data=data, headers=dict(headers), method=method), timeout=timeout)
    except HTTPError as error:
        return error.code, [error.read()]

    def chunks():
        with response:
            if stream:
                yield from response
            else:
                yield response.read()

    return response.status, chunks()


def _context_lines(tokens: int) -> int:
    return max(2, int(tokens * _LINES_PER_TOKEN))


def _context_prompt(tokens: int, *, lines: int | None = None) -> str:
    lines = _context_lines(tokens) if lines is None else lines
    half = lines // 2
    return (_FILLER * half + f"The vault code is {CONTEXT_CODE}.\n" + _FILLER * (lines - half)
            + "Question: what is the vault code? Reply with the code only.")


def probe_items(*, context_tokens: int = CONTEXT_TOKENS, multi_turn: bool = False) -> list[dict[str, Any]]:
    """The fixed probe, in run order. `tool` is PRETEST P5b's request, unchanged.
    `multi_turn` appends the two-turn canary (prior reasoning resent as `reasoning_content`)."""
    p5b = next(task for task in pretest_tasks() if task.assets["check"] == "P5b")
    items = [
        {"item": "decode", "max_tokens": DECODE_MAX_TOKENS,
         "messages": [{"role": "user", "content": "Write a 200-word description of a lighthouse at night."}]},
        {"item": "reasoning", "max_tokens": ITEM_MAX_TOKENS,
         "messages": [{"role": "user", "content": "A warehouse holds 437 crates with 29 boxes in each crate. "
                                                  "How many boxes are there in total? Think it through, then "
                                                  "give only the final number."}]},
        {"item": "tool", "max_tokens": ITEM_MAX_TOKENS, "messages": list(p5b.inputs["messages"]),
         "tools": list(p5b.inputs["tools"]), "expected_call": dict(p5b.expected["expected_call"]),
         "syntax_markers": list(p5b.expected["syntax_markers"])},
        {"item": "context", "max_tokens": ITEM_MAX_TOKENS, "context_tokens": context_tokens,
         "messages": [{"role": "user", "content": _context_prompt(context_tokens)}]},
    ]
    if multi_turn:
        items.append({"item": "multiturn", "max_tokens": ITEM_MAX_TOKENS,
                      "messages": [{"role": "user", "content": _TURN_ONE}]})
    return items


def prompt_budget(max_tokens: int, *, max_model_len: int) -> int:
    """The fit rule: prompt tokens left under the served `max_model_len` once a completion of
    `max_tokens` and `CONTEXT_MARGIN` are kept free. `qualify --max-tokens` reuses it (WO-4-B)."""
    return max_model_len - max_tokens - CONTEXT_MARGIN


def fit_context(item: Mapping[str, Any], *, max_model_len: int | None,
                count: Callable[[list[dict[str, Any]]], int | None]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The context item sized so its prompt tokens plus its `max_tokens` stay within
    `max_model_len - CONTEXT_MARGIN`, and the facts of that fit. `count(messages)` is the
    runtime's own prompt count (`/tokenize`), or None; the filler estimate alone can overshoot."""
    requested = item["context_tokens"]
    fit: dict[str, Any] = {"requested_tokens": requested, "max_model_len": max_model_len,
                           "margin": CONTEXT_MARGIN, "prompt_budget": None, "measured_prompt_tokens": None,
                           "clamped": False, "note": None}
    if max_model_len is None:
        return dict(item), fit | {"note": "max_model_len not served by /models: prompt size unchecked"}
    budget = prompt_budget(item["max_tokens"], max_model_len=max_model_len)
    fit["prompt_budget"] = budget
    notes = []
    if requested > budget:
        fit["clamped"] = True
        notes.append(f"--context-tokens {requested} clamped to {budget} (max_model_len {max_model_len} - "
                     f"max_tokens {item['max_tokens']} - margin {CONTEXT_MARGIN})")
    target = min(requested, budget)
    lines = _context_lines(target)

    def messages(size: int) -> list[dict[str, Any]]:
        return [{"role": "user", "content": _context_prompt(target, lines=size)}]

    measured = count(messages(lines))
    rounds = 0
    while measured is not None and measured > budget and rounds < _FIT_ROUNDS and lines > 2:
        lines = max(2, min(lines - 1, lines * budget // measured))
        measured = count(messages(lines))
        rounds += 1
    if measured is None:
        notes.append("prompt not measured (/tokenize unavailable): size estimated")
    elif rounds:
        notes.append(f"estimate overshot: shrunk to {measured} measured prompt tokens")
    if measured is not None and measured > budget:
        notes.append(f"measured prompt {measured} still exceeds the budget {budget}")
    fitted = dict(item) | {"context_tokens": target, "messages": messages(lines)}
    return fitted, fit | {"measured_prompt_tokens": measured, "note": "; ".join(notes) or None}


def _tokenize(transport: Callable, root: str, headers: Mapping[str, str], timeout: float, *, model: str,
              kwargs: Mapping[str, Any]) -> Callable[[list[dict[str, Any]]], int | None]:
    """vLLM's `/tokenize` (server root) as a prompt counter: the chat template and its
    kwargs applied as the chat request applies them; None when it cannot count."""
    def count(messages: list[dict[str, Any]]) -> int | None:
        body: dict[str, Any] = {"model": model, "messages": messages, "add_generation_prompt": True}
        if kwargs:
            body["chat_template_kwargs"] = dict(kwargs)
        try:
            status, chunks = transport("POST", root + "/tokenize", headers=headers, body=_plain_json(body),
                                       timeout=timeout, stream=False)
            value = json.loads(b"".join(chunks)).get("count") if status == 200 else None
        except (OSError, ValueError, AttributeError):
            return None
        return value if type(value) is int else None

    return count


def load_subject(path: Path) -> dict[str, Any]:
    """The `subject` object of a Subject file (create or from_dict form)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise OpbindError(f"Subject file {path} is not readable JSON: {error}") from error
    subject = data.get("subject") if isinstance(data, Mapping) else None
    if not isinstance(subject, Mapping):
        raise OpbindError(f"Subject file {path} has no 'subject' object")
    return dict(subject)


def _unbound(value: Any) -> bool:
    return value == UNBOUND or isinstance(value, Mapping) and any(_unbound(item) for item in value.values())


def sampling_from(subject: Mapping[str, Any]) -> dict[str, Any]:
    """The Subject's sampling as request fields: its `extra_body` first, then the declared keys.
    A `TO_BIND` placeholder is unbound, not a value: the field is never sent (`unbound_sampling_fields`)."""
    declared = subject.get("sampling_parameters")
    declared = declared if isinstance(declared, Mapping) else {}
    extra = declared.get("extra_body")
    values = {key: value for key, value in (extra.items() if isinstance(extra, Mapping) else ())
              if key not in _OWNED_FIELDS and not _unbound(value)}
    return values | {key: declared[key] for key in _SAMPLING_KEYS
                     if declared.get(key) is not None and not _unbound(declared[key])}


def unbound_sampling_fields(subject: Mapping[str, Any]) -> list[str]:
    """The Subject's sampling fields still `TO_BIND`, which the probe drops from every request."""
    declared = subject.get("sampling_parameters")
    declared = declared if isinstance(declared, Mapping) else {}
    extra = declared.get("extra_body")
    fields = [f"sampling_parameters.extra_body.{key}"
              for key, value in (extra.items() if isinstance(extra, Mapping) else ()) if _unbound(value)]
    return fields + [f"sampling_parameters.{key}" for key, value in declared.items()
                     if key != "extra_body" and _unbound(value)]


def template_kwargs(*, enable_thinking: bool | None, reasoning_effort: str | None,
                    preserve_thinking: bool | None) -> dict[str, Any]:
    """`chat_template_kwargs` from the flags; an unset flag is not sent (the server default holds)."""
    kwargs = {"enable_thinking": enable_thinking, "reasoning_effort": reasoning_effort,
              "preserve_thinking": preserve_thinking}
    return {key: value for key, value in kwargs.items() if value is not None}


def parse_prometheus(text: str) -> dict[str, float]:
    """The speculative-decoding counters, summed over labels; per position as `<name>{position=k}`."""
    totals: dict[str, float] = {}
    for line in text.splitlines():
        match = _METRIC_LINE.match(line.strip())
        if not match or line.startswith("#"):
            continue
        name = match["name"].removesuffix("_total")
        if not name.startswith("vllm:spec_decode_"):
            continue
        try:
            value = float(match["value"])
        except ValueError:
            continue
        position = re.search(r'position="(\d+)"', match["labels"] or "")
        key = f"{name}{{position={position[1]}}}" if name == _SPEC_PER_POSITION and position else name
        totals[key] = totals.get(key, 0.0) + value
    return totals


def mtp_acceptance(before: Mapping[str, float] | None, after: Mapping[str, float] | None) -> dict[str, Any]:
    """MTP acceptance over the probe: the counter deltas. No counters: speculative decoding is not active."""
    if before is None or after is None:
        return {"available": False, "reason": "METRICS_UNREADABLE"}
    delta = {key: after.get(key, 0.0) - before.get(key, 0.0) for key in after}
    drafts = delta.get(_SPEC_COUNTERS["drafts"])
    if drafts is None:
        return {"available": False, "reason": "NO_SPEC_DECODE_COUNTERS"}
    draft_tokens = delta.get(_SPEC_COUNTERS["draft_tokens"], 0.0)
    accepted = delta.get(_SPEC_COUNTERS["accepted_tokens"], 0.0)
    positions = sorted((int(key.rsplit("=", 1)[1].rstrip("}")), value) for key, value in delta.items()
                       if key.startswith(_SPEC_PER_POSITION + "{"))
    return {
        "available": True, "drafts": int(drafts), "draft_tokens": int(draft_tokens), "accepted_tokens": int(accepted),
        "acceptance_rate": round(accepted / draft_tokens, 4) if draft_tokens else None,
        # Tokens per draft step: the one target token plus the accepted drafts.
        "mean_acceptance_length": round(1 + accepted / drafts, 4) if drafts else None,
        "per_position": [round(value / drafts, 4) if drafts else None for _position, value in positions],
    }


def startup_facts(text: str) -> dict[str, Any]:
    """What the operator greps after every start, from a startup-log excerpt."""
    facts: dict[str, Any] = dict.fromkeys(("attention_backend", "kv_cache_tokens", "max_concurrency",
                                           "weights_gib"))
    for name, pattern in _LOG_PATTERNS.items():
        match = pattern.search(text)
        if not match:
            continue
        if name == "attention_backend":
            facts[name] = match[1]
        elif name == "kv_cache_tokens":
            facts[name] = int(match[1].replace(",", ""))
        elif name == "max_concurrency":
            facts[name] = {"tokens": int(match[1].replace(",", "")), "factor": float(match[2])}
        else:
            facts[name] = float(match[1])
    facts["speculative_lines"] = [line.strip()[:300] for line in text.splitlines() if _LOG_SPECULATIVE.search(line)][:10]
    facts["failure_lines"] = [line.strip()[:300] for line in text.splitlines() if _LOG_FAILURE.search(line)][:10]
    return facts


class _Stream:
    """One streamed chat completion, reduced to the probe's facts."""

    def __init__(self) -> None:
        self.ttft: float | None = None
        self.finish: str | None = None
        self.usage: Mapping[str, Any] | None = None
        self.content: list[str] = []
        self.reasoning: list[str] = []
        self.calls: dict[int, dict[str, str]] = {}
        self.pending = bytearray()
        self.streamed = False

    def feed(self, chunk: bytes, elapsed: float) -> None:
        self.pending.extend(chunk)
        while b"\n" in self.pending:
            line, _sep, rest = bytes(self.pending).partition(b"\n")
            self.pending[:] = rest
            text = line.decode("utf-8", "replace").strip()
            if not text.startswith("data:"):
                continue
            self.streamed = True
            try:
                event = json.loads(text[5:].strip())
            except ValueError:
                continue   # `[DONE]` and keep-alives
            if not isinstance(event, Mapping):
                continue
            if isinstance(event.get("usage"), Mapping):
                self.usage = event["usage"]
            for choice in event.get("choices") or ():
                if isinstance(choice, Mapping):
                    self._delta(choice, elapsed)

    def _delta(self, choice: Mapping[str, Any], elapsed: float) -> None:
        delta = choice.get("delta") if isinstance(choice.get("delta"), Mapping) else {}
        content = str(delta.get("content") or "")
        reasoning = "".join(str(delta.get(key) or "") for key in _REASONING_KEYS)
        calls = delta.get("tool_calls") or ()
        if (content or reasoning or calls) and self.ttft is None:
            self.ttft = elapsed
        self.content.append(content)
        self.reasoning.append(reasoning)
        for call in calls:
            if not isinstance(call, Mapping):
                continue
            slot = self.calls.setdefault(int(call.get("index") or 0), {"name": "", "arguments": ""})
            function = call.get("function") if isinstance(call.get("function"), Mapping) else {}
            slot["name"] += str(function.get("name") or "")
            slot["arguments"] += str(function.get("arguments") or "")
        if choice.get("finish_reason"):
            self.finish = choice["finish_reason"]


def _tool_facts(item: Mapping[str, Any], calls: Sequence[Mapping[str, str]], content: str) -> dict[str, Any]:
    parsed = []
    for call in calls:
        try:
            arguments = json.loads(call["arguments"]) if call["arguments"] else {}
        except ValueError:
            arguments = None
        parsed.append({"name": call["name"], "arguments": arguments})
    want = item["expected_call"]
    return {"tool_calls_parsed": bool(parsed), "tool_calls": parsed,
            "expected_call": bool(parsed) and (parsed[0]["name"], parsed[0]["arguments"]) == (
                want["tool"], dict(want["arguments"])),
            "call_as_text": not parsed and any(marker in content for marker in item["syntax_markers"])}


def _plain_json(value: Any) -> Any:
    """Plain JSON types: the P5b request's messages and tool schemas arrive frozen (`mappingproxy`)."""
    if isinstance(value, Mapping):
        return {key: _plain_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_json(item) for item in value]
    return value


def request_body(item: Mapping[str, Any], *, model: str, sampling: Mapping[str, Any], kwargs: Mapping[str, Any],
                 budget: int | None) -> dict[str, Any]:
    """The streamed chat-completion body of one item, in plain JSON types."""
    body: dict[str, Any] = {**sampling, "model": model, "messages": item["messages"],
                            "max_tokens": item["max_tokens"], "stream": True,
                            "stream_options": {"include_usage": True}}
    if kwargs:
        body["chat_template_kwargs"] = dict(kwargs)
    if budget is not None:
        body["thinking_token_budget"] = budget
    if item.get("tools"):
        body |= {"tools": item["tools"], "tool_choice": "auto"}
    return _plain_json(body)


def run_item(item: Mapping[str, Any], *, endpoint: str, model: str, headers: Mapping[str, str],
             sampling: Mapping[str, Any], kwargs: Mapping[str, Any], budget: int | None, timeout: float,
             transport: Callable, clock: Callable[[], float] = time.monotonic,
             texts: dict[str, str] | None = None) -> dict[str, Any]:
    """One probe item, streamed: its facts, or its error. Never raises for a runtime failure.
    `texts`, when given, receives the reply's `content` and `reasoning` (the multi-turn canary)."""
    body = request_body(item, model=model, sampling=sampling, kwargs=kwargs, budget=budget)
    facts: dict[str, Any] = {"item": item["item"], "error": None}
    stream = _Stream()
    started = clock()
    try:
        status, chunks = transport("POST", endpoint.rstrip("/") + "/chat/completions", headers=headers,
                                   body=body, timeout=timeout, stream=True)
        raw = bytearray()
        for chunk in chunks:
            raw.extend(chunk)
            if status == 200:
                stream.feed(chunk, clock() - started)
    except OSError as error:
        return facts | {"error": f"{type(error).__name__}: {error}"[:500],
                        "wall_seconds": round(clock() - started, 3)}
    wall = clock() - started
    if status != 200:
        return facts | {"error": f"HTTP {status}: {bytes(raw).decode('utf-8', 'replace')[:500]}",
                        "wall_seconds": round(wall, 3)}
    if not stream.streamed:
        return facts | {"error": "NOT_STREAMED: the runtime answered without SSE", "wall_seconds": round(wall, 3)}
    content, reasoning = "".join(stream.content), "".join(stream.reasoning)
    if texts is not None:
        texts.update(content=content, reasoning=reasoning)
    usage = stream.usage or {}
    details = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"),
                                                                   Mapping) else {}
    output = usage.get("completion_tokens")
    tokens_reasoning, tokens_answer = token_split(output, details.get("reasoning_tokens"))
    decode = wall - stream.ttft if stream.ttft is not None else None
    facts |= {
        "finish_reason": stream.finish, "wall_seconds": round(wall, 3),
        "ttft_seconds": round(stream.ttft, 3) if stream.ttft is not None else None,
        "prompt_tokens": usage.get("prompt_tokens"), "output_tokens": output,
        "tokens_reasoning": tokens_reasoning, "tokens_answer": tokens_answer,
        "decode_tokens_per_second": round(output / decode, 2) if type(output) is int and decode else None,
        "content_empty": not content.strip(), "reasoning_chars": len(reasoning),
        "cap_kind": completion_cap_kind(content=content, reasoning=reasoning,
                                        reasoning_tokens=tokens_reasoning).value
        if stream.finish == "length" else None,
        "tool_calls_parsed": bool(stream.calls),
    }
    if item["item"] == "reasoning":
        numbers = re.findall(r"-?\d[\d,]*", content)
        facts["oracle_pass"] = bool(numbers) and int(numbers[-1].replace(",", "")) == REASONING_ORACLE
    elif item["item"] == "context":
        facts["oracle_pass"] = CONTEXT_CODE in content
    elif item["item"] == "tool":
        facts |= _tool_facts(item, [stream.calls[index] for index in sorted(stream.calls)], content)
    elif item["item"] == "multiturn":
        # Turn 2 resends turn 1 with its reasoning; with `preserve_thinking` the template keeps it,
        # so turn 2's prompt grows by it.
        history = [*item["messages"], {"role": "assistant", "content": content, "reasoning_content": reasoning},
                   {"role": "user", "content": _TURN_TWO}]
        second: dict[str, str] = {}
        facts["turn_two"] = run_item({"item": "multiturn-turn-2", "max_tokens": item["max_tokens"],
                                      "messages": history}, endpoint=endpoint, model=model, headers=headers,
                                     sampling=sampling, kwargs=kwargs, budget=budget, timeout=timeout,
                                     transport=transport, clock=clock, texts=second)
        picked = re.findall(r"\b(53|59)\b", content)
        answer = re.findall(r"-?\d+", second.get("content", ""))
        facts["oracle_pass"] = bool(picked) and bool(answer) and int(answer[-1]) == 2 * int(picked[0])
    return facts


def _get(transport: Callable, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, bytes]:
    status, chunks = transport("GET", url, headers=headers, body=None, timeout=timeout, stream=False)
    return status, b"".join(chunks)


def _root(endpoint: str) -> str:
    parts = urlsplit(endpoint)
    if parts.username is not None or parts.password is not None:
        raise OpbindError("--endpoint must not contain userinfo (credentials in the URL)")
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise OpbindError(f"--endpoint is not an http(s) URL: {endpoint}")
    return f"{parts.scheme}://{parts.netloc}"


def _metrics(transport: Callable, root: str, headers: Mapping[str, str], timeout: float) -> dict[str, float] | None:
    try:
        status, raw = _get(transport, root + "/metrics", headers, timeout)
    except OSError:
        return None
    return parse_prometheus(raw.decode("utf-8", "replace")) if status == 200 else None


def run_probe(*, subject: Mapping[str, Any], endpoint: str, variant: str, model: str | None = None,
              api_key: str | None = None, kwargs: Mapping[str, Any] | None = None, budget: int | None = None,
              startup_log: str | None = None, timeout: float = 900.0, transport: Callable | None = None,
              clock: Callable[[], float] = time.monotonic, context_tokens: int = CONTEXT_TOKENS,
              multi_turn: bool = False) -> dict[str, Any]:
    """The whole probe against one started variant: one JSON-ready record."""
    root = _root(endpoint)
    transport = transport or urllib_transport
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    launch = subject.get("effective_launch_parameters") if isinstance(
        subject.get("effective_launch_parameters"), Mapping) else {}
    wanted = model or launch.get("served_model_name") or subject.get("model_artifact")
    record: dict[str, Any] = {"probe": PROBE_VERSION, "variant": variant, "endpoint": endpoint,
                              "model_artifact": subject.get("model_artifact"),
                              "model_revision": subject.get("model_revision"),
                              "chat_template_kwargs": dict(kwargs or {}), "thinking_token_budget": budget,
                              "context_tokens": context_tokens, "context_fit": None,
                              "unbound_fields": unbound_sampling_fields(subject),
                              "served_model": None, "error": None, "items": []}
    try:
        status, raw = _get(transport, endpoint.rstrip("/") + "/models", headers, timeout)
        entries = [entry for entry in (json.loads(raw).get("data") or [])
                   if isinstance(entry, Mapping)] if status == 200 else []
        served = [entry.get("id") for entry in entries]
    except (OSError, ValueError, AttributeError) as error:
        return record | {"error": f"model inventory unreadable: {error}"[:500]}
    if wanted not in served:
        return record | {"error": f"served models {served} do not include {wanted!r}"}
    record["served_model"] = wanted
    before = _metrics(transport, root, headers, timeout)
    sampling = sampling_from(subject)
    limit = next((entry.get("max_model_len") for entry in entries if entry.get("id") == wanted), None)
    limit = limit if type(limit) is int and limit > 0 else None
    for item in probe_items(context_tokens=context_tokens, multi_turn=multi_turn):
        if item["item"] == "context":
            item, record["context_fit"] = fit_context(item, max_model_len=limit, count=_tokenize(
                transport, root, headers, timeout, model=wanted, kwargs=kwargs or {}))
        record["items"].append(run_item(item, endpoint=endpoint, model=wanted, headers=headers, sampling=sampling,
                                        kwargs=kwargs or {}, budget=budget, timeout=timeout,
                                        transport=transport, clock=clock))
    record["mtp"] = mtp_acceptance(before, _metrics(transport, root, headers, timeout))
    record["startup"] = startup_facts(startup_log) if startup_log is not None else None
    return record


def _cell(value: Any) -> str:
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


MARKDOWN_HEADER = ("| Variant | Decode tok/s | TTFT s | Reasoning oracle | Tool calls parsed | "
                   "Context recall (prompt tokens) | Reasoning / answer tokens (reasoning item) | Empty content | "
                   "Cap | MTP acceptance / mean length | Multi-turn (turn-2 prompt tokens) | Attention backend | "
                   "KV tokens | Weights GiB | Errors |\n"
                   "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")


def markdown_row(record: Mapping[str, Any]) -> str:
    """One Build Card §4 row for one variant."""
    items = {item["item"]: item for item in record.get("items") or ()}
    decode, reasoning = items.get("decode", {}), items.get("reasoning", {})
    tool, context = items.get("tool", {}), items.get("context", {})
    mtp = record.get("mtp") or {}
    startup = record.get("startup") or {}
    empties = [name for name, item in items.items() if item.get("content_empty")]
    caps = [f"{name}:{item['cap_kind']}" for name, item in items.items() if item.get("cap_kind")]
    errors = [name for name, item in items.items()
              if item.get("error") or (item.get("turn_two") or {}).get("error")]
    if record.get("error"):
        errors.insert(0, "probe")
    acceptance = (f"{mtp['acceptance_rate']} / {mtp['mean_acceptance_length']}" if mtp.get("available")
                  else "off")
    multi = items.get("multiturn")
    multi_cell = (f"{_cell(multi.get('oracle_pass'))} ({_cell((multi.get('turn_two') or {}).get('prompt_tokens'))})"
                  if multi else None)
    cells = [record.get("variant"), decode.get("decode_tokens_per_second"), decode.get("ttft_seconds"),
             reasoning.get("oracle_pass"), tool.get("tool_calls_parsed"),
             f"{_cell(context.get('oracle_pass'))} ({_cell(context.get('prompt_tokens'))}"
             f"{', clamped' if (record.get('context_fit') or {}).get('clamped') else ''})" if context else None,
             f"{_cell(reasoning.get('tokens_reasoning'))} / {_cell(reasoning.get('tokens_answer'))}",
             ", ".join(empties) or "none", ", ".join(caps) or "none", acceptance, multi_cell,
             startup.get("attention_backend"), startup.get("kv_cache_tokens"), startup.get("weights_gib"),
             ", ".join(errors) or "none"]
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def _flag(value: str | None) -> bool | None:
    if value is None:
        return None
    if value.lower() not in ("true", "false"):
        raise OpbindError(f"expected true or false, got {value!r}")
    return value.lower() == "true"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="opbind", description=__doc__.split("\n\n")[0])
    parser.add_argument("--subject", type=Path, required=True, help="Subject file (sampling, model, revision)")
    parser.add_argument("--endpoint", required=True, help="OpenAI-compatible base URL, e.g. http://spark:8000/v1")
    parser.add_argument("--variant", required=True, help="variant label for the Build Card row, e.g. B1-mtp2")
    parser.add_argument("--model", help="served model name (default: the Subject's served_model_name or artifact)")
    parser.add_argument("--reasoning-effort", choices=("low", "medium", "xhigh"))
    parser.add_argument("--preserve-thinking", metavar="true|false")
    parser.add_argument("--enable-thinking", metavar="true|false")
    parser.add_argument("--thinking-token-budget", type=int,
                        help="per-request vLLM thinking_token_budget: a non-negative integer, or -1 for "
                             "unlimited (the pinned image's own validation)")
    parser.add_argument("--context-tokens", type=int, default=CONTEXT_TOKENS,
                        help="approximate prompt tokens of the context item; fitted to the served "
                             "max_model_len minus the 8192-token completion budget and a margin, a larger "
                             "value is clamped (noted in context_fit)")
    parser.add_argument("--multi-turn", action="store_true",
                        help="add the two-turn canary (turn 1's reasoning resent as reasoning_content)")
    parser.add_argument("--startup-log", type=Path, help="startup log excerpt to read the operator facts from")
    parser.add_argument("--api-key-env", help="environment variable that holds the API key (never the key)")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per request")
    parser.add_argument("--out", type=Path, help="append the JSON line to this file too")
    args = parser.parse_args(argv)
    try:
        # The output is the one path written; it is admitted before the first
        # probe, so a refused target costs no request and leaves no file.
        admit_paths([args.out])
    except PRODUCTIVE_REFUSALS as refusal:
        print(refusal_line("opbind", refusal), file=sys.stderr)
        return 2
    try:
        kwargs = template_kwargs(enable_thinking=_flag(args.enable_thinking), reasoning_effort=args.reasoning_effort,
                                 preserve_thinking=_flag(args.preserve_thinking))
        if args.thinking_token_budget is not None and args.thinking_token_budget < -1:
            raise OpbindError("--thinking-token-budget must be a non-negative integer or -1 for unlimited")
        if args.context_tokens < 1:
            raise OpbindError("--context-tokens must be positive")
        log = args.startup_log.read_text(encoding="utf-8", errors="replace") if args.startup_log else None
        record = run_probe(subject=load_subject(args.subject), endpoint=args.endpoint, variant=args.variant,
                           model=args.model, api_key=os.environ.get(args.api_key_env) if args.api_key_env else None,
                           kwargs=kwargs, budget=args.thinking_token_budget, startup_log=log, timeout=args.timeout,
                           context_tokens=args.context_tokens, multi_turn=args.multi_turn)
    except (OpbindError, OSError) as error:
        print(f"opbind: {error}", file=sys.stderr)
        return 2
    line = json.dumps(record, sort_keys=True)
    print(line)
    print(MARKDOWN_HEADER)
    print(markdown_row(record))
    if args.out:
        with args.out.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    return 1 if record.get("error") or any(item.get("error") for item in record["items"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
