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
#   - "pip:httpx@0.27.0"
# ---

"""
LLM Client

One outbound call to the Worker-LLM via OpenAI-compatible chat/completions.
Returns the raw response dict (with a ``_wall_clock_ms`` stamp) on success, or
an ``{'error': True, 'message', 'wall_clock_ms'}`` dict on any failure. Pure of
the worker loop: imports only httpx/time, so it can be exercised in isolation.
"""

from __future__ import annotations

import time
from typing import Any, Callable

import httpx

# Timeouts
LLM_REQUEST_TIMEOUT = 600  # seconds — large models (32B+) with high max_tokens need time

# Injectable transport seam. Production callers use the httpx default; tests pass
# a fake as the post_fn argument instead of monkey-patching the module global.
PostFn = Callable[..., httpx.Response]


def call_llm(
    messages: list[dict],
    tools: list[dict],
    vllm_base_url: str,
    model_id: str,
    temperature: float,
    max_tokens: int,
    *,
    post_fn: PostFn = httpx.post,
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
            return {
                "error": True,
                "message": f"HTTP {resp.status_code}: {resp.text[:500]}",
                "wall_clock_ms": elapsed_ms,
            }
        data = resp.json()
        data["_wall_clock_ms"] = elapsed_ms
        return data
    except httpx.TimeoutException:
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
