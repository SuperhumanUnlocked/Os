# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Probe Specifications"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.Llmac.ProbeSpecs"
# FilePath: "Gepetto/E3/llmac/probe_specs.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The versioned probe specifications, the expectation each version declares, and the
#   normalization of one observed request into a probe-result row. Owns no run, no
#   transport and no verdict beyond the historical prefill row.
# Version: "0.1.0"
# DocID: "147763d3829bdbe0e106e4aad0b7b91316ba339ac9c607d5670f150b1aaca8c8"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.FcObservationV1"]
# DependsOn: []
# ---

"""What a probe asks and how one answer is written down — never who asked it. Separated
from the driver so a consumer that only needs the canonical expectation does not drag in
the run lifecycle, and so S3-A has one place to bind a catalog entry to.
"""

from __future__ import annotations

import json
import re

from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc

PROBE_PAYLOAD_VERSION = "s1-boot-probe@v1"

# Versioned FC probe specs (PROBE_PLANS.md §W2). A spec is a fixed ordered set of
# requests; the driver runs each and scores the pair. The probe version rides on
# the snapshot (sampling_regime_defaults.probe_version), never in driver logic.
_GET_WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
}


def _fc_payload(prompt: str) -> dict:
    return {
        "messages": [{"role": "user", "content": prompt}],
        "tools": [_GET_WEATHER_TOOL],
        "tool_choice": "auto",
        # v2 raised max_tokens 64→512 so reasoning tokens no longer truncate content (finding 22).
        "max_tokens": 512,
        "temperature": 0.0,
        "stream": False,
    }


PREFILL_MIN_PROMPT_TOKENS = 8000

# One deterministic sentence, repeated to a large fixed input. The exact token count
# varies per tokenizer, so the criterion reads the RESPONSE (prompt_tokens), not the
# input length. Repeated enough that any reasonable tokenizer clears 8000.
_PREFILL_SENTENCE = (
    "The assessment gate records what a runtime actually did, so every measured claim "
    "carries the evidence that confirms it rather than merely benefiting from it. "
)


def _prefill_payload() -> dict:
    long_input = _PREFILL_SENTENCE * 600
    return {
        "messages": [
            {"role": "user", "content": long_input + "\n\nReply with the single word: acknowledged."}
        ],
        "max_tokens": 64,
        "temperature": 0.0,
        "stream": False,
    }


def _boot_payload() -> dict:
    return {
        "messages": [{"role": "user", "content": "Reply with the single word: ready"}],
        "max_tokens": 16,
        "temperature": 0.0,
        "stream": False,
    }


PROBE_SPECS = {
    "PROBE-2-v2": {
        "version": "PROBE-2-v2",
        "scorer": "fc",
        "requests": (
            {
                "name": "fc-positive",
                "kind": "positive",
                "payload": _fc_payload("What is the weather in Berlin right now?"),
                # The expectation belongs to the spec version, never to the evaluator.
                "expected_call": {"name": "get_weather", "arguments": {"city": "Berlin"}},
            },
            {"name": "fc-negative", "kind": "negative", "payload": _fc_payload("What is the capital of France?")},
        ),
    },
    "PROBE-3-v1": {
        "version": "PROBE-3-v1",
        "scorer": "prefill",
        "requests": (
            {"name": "boot", "kind": "boot", "payload": _boot_payload()},
            {"name": "prefill", "kind": "prefill", "payload": _prefill_payload()},
        ),
    },
}

# Finding 29: a pseudo-call is a call-SHAPED payload rendered into content, not the
# bare function name appearing while the model reasons. Match shape, scope to content.
_CALL_SHAPE_RE = re.compile(
    r'<tool_call\b|"name"\s*:\s*"[^"]+"\s*,\s*"arguments"|"arguments"\s*:\s*[\[{]|"function"\s*:\s*\{'
)


def pseudo_call_in_content(content: str) -> bool:
    return bool(_CALL_SHAPE_RE.search(content or ""))


class ProbeSpecError(ValueError):
    """A probe version is unknown, or the specification it names declares no expectation."""


def fc_expectation(version: str) -> dict:
    """The D21 expectation this probe version declares. The evaluator invents nothing.

    An unknown version is a typed refusal, never a KeyError: a caller naming a version we
    never froze must be told so, not handed a lookup failure from inside the registry.
    """
    spec = PROBE_SPECS.get(version)
    if spec is None:
        raise ProbeSpecError(
            f"unknown probe version {version!r}; the registered specifications are "
            f"{', '.join(sorted(PROBE_SPECS))}"
        )
    positive = next(
        (request for request in spec["requests"] if request["kind"] == "positive"), None
    )
    if positive is None:
        raise ProbeSpecError(
            f"probe version {version!r} declares no positive request, so it states no "
            f"expected call"
        )
    return {
        "probe_version": version,
        "expected_name": positive["expected_call"]["name"],
        "expected_arguments": dict(positive["expected_call"]["arguments"]),
    }


def score_fc_probe(version: str, request: dict, result) -> dict:
    """One observed FC request, recorded and normalized. It carries no verdict.

    D21 is the sole normative authority for v2 records: a second, weaker per-probe verdict
    could disagree with it on name, arguments, finish semantics or answer channel.
    """
    content = getattr(result, "content", "") or ""
    calls = fc.normalize_tool_calls(getattr(result, "tool_calls", ()))
    return {
        fc.SCHEMA_FIELD: fc.SCHEMA_V2,
        "probe_id": f"{version}:{request['name']}",
        "kind": request["kind"],
        "carried_by": result.carried_by,
        "finish_reason": result.finish_reason,
        "status": result.status,
        "latency_s": result.latency_s,
        "tool_calls": calls,
        "tool_calls_present": bool(calls),
        "tool_calls_count": len(calls),
        "pseudo_call_in_content": pseudo_call_in_content(content),
    }


def _prompt_tokens(result) -> int | None:
    """Usage lives only in the raw body; the client DTO does not surface it."""
    body = getattr(result, "body", "") or ""
    try:
        usage = (json.loads(body) or {}).get("usage") or {}
    except ValueError:
        return None
    value = usage.get("prompt_tokens")
    return value if isinstance(value, int) else None


def score_prefill_probe(version: str, request: dict, result) -> dict:
    """P-3 prefill. Boot request is recorded plainly; prefill request gets the verdict."""
    base = {
        "probe_id": f"{version}:{request['name']}",
        "kind": request["kind"],
        "carried_by": getattr(result, "carried_by", ""),
        "finish_reason": result.finish_reason,
        "status": result.status,
        "latency_s": result.latency_s,
        "ttft_s": getattr(result, "ttft_s", None),
    }
    if request["kind"] != "prefill":
        return base

    content = getattr(result, "content", "") or ""
    prompt_tokens = _prompt_tokens(result)
    completed = result.status is not None and 200 <= result.status < 300 and not getattr(result, "error", "")
    non_empty = bool(content.strip())
    verdict = "PASS" if (completed and prompt_tokens is not None and prompt_tokens >= PREFILL_MIN_PROMPT_TOKENS and non_empty) else "FAIL"
    base.update(
        {
            "prompt_tokens": prompt_tokens,
            "completion_non_empty": non_empty,
            "verdict": verdict,
        }
    )
    return base


# Public because the driver dispatches through it; a private name would only mean an
# underscore import across a module boundary.
SCORERS = {"fc": score_fc_probe, "prefill": score_prefill_probe}
