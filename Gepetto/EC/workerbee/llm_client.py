# ---
# Header_Standard: "V1.4"
# Title: "S5 LLM Client"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.LlmClient"
# FilePath: "Gepetto/EC/workerbee/llm_client.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Thin client for the Worker-LLM over the OpenAI-compatible
#   chat/completions surface (vLLM/Ollama). Builds the payload (tool_choice
#   auto), POSTs, and returns the raw API response dict with a wall-clock
#   stamp, or a structured {'error': True, ...} dict on non-200 / timeout /
#   transport fault -- never raises. The post_fn seam lets tests inject a fake
#   instead of patching module globals.
# DocID: "wb-llmclient-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:httpx2"
# ---

"""
LLM Client

One outbound call to the Worker-LLM via OpenAI-compatible chat/completions.
Returns the raw response dict (with a ``_wall_clock_ms`` stamp) on success, or
an ``{'error': True, 'message', 'wall_clock_ms'}`` dict on any failure. Pure of
the worker loop: imports only httpx2/time, so it can be exercised in isolation.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

import httpx2

# Timeouts
LLM_REQUEST_TIMEOUT = 600  # seconds — large models (32B+) with high max_tokens need time

# ---------------------------------------------------------------------------
# Context-overflow extraction (BL-077 AP-4c)
#
# The provider contract lives here, so the worker loop never parses runtime
# error text: it compares structured values it already holds. vLLM is the only
# tool-calling runtime today, and this is the one place its wording is known.
#
# The refused request is also the only place the runtime states its own numbers
# from inside the running process -- on this path `usage` never arrives, so
# `reported_input` is the sole exact input count available.
# ---------------------------------------------------------------------------

# Recognition marker. A malformed-request 400 also exists and must not be told
# as a budget story, so a 400 only becomes a context overflow if the runtime
# actually talks about a context length.
_RE_CONTEXT_MARKER = re.compile(r"context\s+length", re.IGNORECASE)

# Each quantity is extracted independently: a wording change that drops one
# should cost that one number, not the whole attribution.
_RE_REPORTED_INPUT = re.compile(r"(\d+)\s+input\s+tokens", re.IGNORECASE)
_RE_REPORTED_OUTPUT = re.compile(r"(\d+)\s+output\s+tokens", re.IGNORECASE)
_RE_REPORTED_CONTEXT = re.compile(
    r"context\s+length\s+is\s+(?:only\s+)?(\d+)", re.IGNORECASE
)

CONTEXT_OVERFLOW_STATUS = 400


def _first_int(pattern: re.Pattern[str], text: str) -> int | None:
    match = pattern.search(text)
    return int(match.group(1)) if match else None


def extract_context_overflow(status_code: int, text: str) -> dict[str, Any] | None:
    """Pull the runtime's own numbers out of a context-overflow refusal.

    Returns None when this is not a context overflow -- an ordinary malformed
    request, a different status, or a body that never mentions a context length.
    That direction is deliberately conservative: a false negative costs the
    attribution and leaves today's generic error, while a false positive invents
    a breach that never happened and sends the wrong owner after it.

    A recognised overflow returns all three quantities, each independently None
    if that one could not be read. Recognition and extraction are separate
    precisely so a partially-readable message is still known to be a budget
    story -- the caller classifies it `unclassified` rather than losing it.
    """
    if status_code != CONTEXT_OVERFLOW_STATUS:
        return None
    if not _RE_CONTEXT_MARKER.search(text):
        return None
    return {
        "reported_input": _first_int(_RE_REPORTED_INPUT, text),
        "reported_output": _first_int(_RE_REPORTED_OUTPUT, text),
        "reported_context_length": _first_int(_RE_REPORTED_CONTEXT, text),
    }

# Injectable transport seam. Production callers use the httpx2 default; tests pass
# a fake as the post_fn argument instead of monkey-patching the module global.
PostFn = Callable[..., httpx2.Response]


def call_llm(
    messages: list[dict],
    tools: list[dict],
    vllm_base_url: str,
    model_id: str,
    temperature: float,
    max_tokens: int,
    *,
    post_fn: PostFn = httpx2.post,
) -> dict[str, Any]:
    """Call the LLM via OpenAI-compatible chat/completions. Returns the raw API
    response dict, or an error dict with 'error': True."""
    url = f"{vllm_base_url}/chat/completions"
    payload = {
        "model": model_id,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }

    start = time.time()
    try:
        resp = post_fn(url, json=payload, timeout=LLM_REQUEST_TIMEOUT)
        elapsed_ms = int((time.time() - start) * 1000)
        if resp.status_code != 200:
            error: dict[str, Any] = {
                "error": True,
                "message": f"HTTP {resp.status_code}: {resp.text[:500]}",
                "wall_clock_ms": elapsed_ms,
            }
            # Extracted here, never in the loop: the loop stays runtime-agnostic
            # and compares structured values only. Absent for every non-overflow
            # failure, which is what keeps an ordinary 400 an ordinary error.
            overflow = extract_context_overflow(resp.status_code, resp.text)
            if overflow is not None:
                error["context_overflow"] = overflow
            return error
        data = resp.json()
        data["_wall_clock_ms"] = elapsed_ms
        return data
    except httpx2.TimeoutException:
        return {
            "error": True,
            "message": f"LLM timeout after {LLM_REQUEST_TIMEOUT}s",
            "wall_clock_ms": int((time.time() - start) * 1000),
        }
    except Exception as e:
        return {
            "error": True,
            "message": str(e)[:500],
            "wall_clock_ms": int((time.time() - start) * 1000),
        }
