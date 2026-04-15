# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/assessments/perf.py
# Calls: LLM Runtime (OpenAI-compat, streaming)
# DependsOn: Epoptis.Assessment.config, Epoptis.Assessment.tool_schema
# ============================================================================
# PERF Assessments — Performance Measurement
# ============================================================================
# These tests MEASURE performance — they don't gate on pass/fail.
# Every completed measurement is "pass" with numeric results.
# Failed measurements (timeout, error) are "fail".
#
# PERF-1: TTFT on short prompt (< 100 token input)
# PERF-3: Decode speed (approximate completion TPS)
# PERF-5: TTFT under tool schema load (all 5 tools in context)
#
# Streaming TTFT methodology (ported from bench_single.py):
#   TTFT_sse  = time to first SSE data event (any, including empty)
#   TTFT_text = time to first non-empty delta.content (user-facing)
#   Both are reported; TTFT_text is the primary metric.
#
# Note on TTFT_text vs reasoning: Models with <think> blocks emit
# reasoning_content before content. TTFT_text measures only visible
# user-facing text (delta.content), not reasoning tokens.
#
# Note on decode TPS: This is an approximate metric based on the
# provider's completion_tokens count (which may include reasoning
# tokens, not just visible output). Suitable for operational
# comparison within the same runtime, not for cross-family benchmarks.
#
# Triangle Review: APPROVED (ChatGPT + Gemini, 2026-04-15)
# ============================================================================

import json
import time

import httpx

from Gepetto.Epoptis.assessment.config import (
    LLM_REQUEST_TIMEOUT,
    TEMPERATURE,
)
from Gepetto.Epoptis.assessment.runner import TraceLogger
from Gepetto.Epoptis.assessment.tool_schema import format_openai_tools


# ────────────────────────────────────────────────────────────
# SSE Streaming Helpers (ported from bench_single.py)
# ────────────────────────────────────────────────────────────

def _stream_completion(
    rt_cfg: dict,
    messages: list,
    max_tokens: int,
    tools: list | None = None,
) -> dict:
    """
    Execute a streaming chat completion and measure timing.

    Returns dict with status, ttft_sse_ms, ttft_text_ms, total_ms,
    completion_tokens, prompt_tokens, decode_tps, finish_reason,
    generated_chars, error.
    """
    url = f"{rt_cfg['base_url']}/chat/completions"
    payload = {
        "model": rt_cfg["model_id"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": TEMPERATURE,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "none"  # Force text response for PERF

    t_start = time.perf_counter()
    ttft_sse = None
    ttft_text = None      # First delta.content (user-facing)
    ttft_reasoning = None  # First delta.reasoning_content (think block)
    finish_reason = None
    generated_text = ""
    prompt_tokens = None
    completion_tokens = None

    try:
        with httpx.stream(
            "POST", url,
            json=payload,
            timeout=LLM_REQUEST_TIMEOUT,
        ) as resp:
            if resp.status_code != 200:
                return {
                    "status": "error",
                    "error": f"HTTP {resp.status_code}",
                    "total_ms": _elapsed_ms(t_start),
                    **_empty_metrics(),
                }

            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break

                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    continue

                # TTFT_sse: first SSE data event
                if ttft_sse is None:
                    ttft_sse = _elapsed_ms(t_start)

                # Usage block (usually final chunk)
                usage = chunk.get("usage")
                if usage:
                    prompt_tokens = usage.get("prompt_tokens")
                    completion_tokens = usage.get("completion_tokens")

                # Content deltas — track content and reasoning separately
                choices = chunk.get("choices", [])
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta", {})

                # User-facing content (primary TTFT metric)
                visible = delta.get("content")
                if visible and ttft_text is None:
                    ttft_text = _elapsed_ms(t_start)
                if visible:
                    generated_text += visible

                # Reasoning content (secondary, for think-block models)
                reasoning = delta.get("reasoning_content")
                if reasoning and ttft_reasoning is None:
                    ttft_reasoning = _elapsed_ms(t_start)

                fr = choice.get("finish_reason")
                if fr:
                    finish_reason = fr

    except httpx.TimeoutException:
        return {
            "status": "error",
            "error": f"Timeout after {LLM_REQUEST_TIMEOUT}s",
            "total_ms": _elapsed_ms(t_start),
            **_empty_metrics(),
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e)[:300],
            "total_ms": _elapsed_ms(t_start),
            **_empty_metrics(),
        }

    total_ms = _elapsed_ms(t_start)

    # Fallbacks
    if ttft_sse is None:
        ttft_sse = total_ms
    if ttft_text is None:
        # If no visible content, fall back to reasoning or total
        ttft_text = ttft_reasoning if ttft_reasoning else total_ms

    # Approximate decode TPS: (completion_tokens - 1) / decode_phase
    # Note: completion_tokens may include reasoning tokens depending
    # on the provider's accounting. This is an operational approximation.
    decode_tps = None
    if completion_tokens and completion_tokens >= 2:
        decode_s = (total_ms - ttft_text) / 1000
        if decode_s > 0.001:
            decode_tps = round((completion_tokens - 1) / decode_s, 1)

    return {
        "status": "ok",
        "ttft_sse_ms": round(ttft_sse, 1),
        "ttft_text_ms": round(ttft_text, 1),
        "ttft_reasoning_ms": (round(ttft_reasoning, 1)
                              if ttft_reasoning else None),
        "total_ms": round(total_ms, 1),
        "completion_tokens": completion_tokens,
        "prompt_tokens": prompt_tokens,
        "decode_tps": decode_tps,
        "finish_reason": finish_reason,
        "generated_chars": len(generated_text),
        "error": "",
    }


def _elapsed_ms(t_start: float) -> float:
    return (time.perf_counter() - t_start) * 1000


def _empty_metrics() -> dict:
    return {
        "ttft_sse_ms": None,
        "ttft_text_ms": None,
        "ttft_reasoning_ms": None,
        "completion_tokens": None,
        "prompt_tokens": None,
        "decode_tps": None,
        "finish_reason": None,
        "generated_chars": 0,
    }


# ────────────────────────────────────────────────────────────
# PERF-1: TTFT Short Prompt
# ────────────────────────────────────────────────────────────
# Measures Time To First Token on a minimal prompt.
# Short input (~30 tokens) → measures pure model startup latency.
#
# Result: Always "pass" if measurement succeeds.
# Key metric: ttft_text_ms
# ────────────────────────────────────────────────────────────

def run_perf_1(rt_cfg: dict, logger: TraceLogger) -> dict:
    messages = [
        {"role": "user", "content": "Antworte mit genau einem Wort: Hallo"},
    ]

    result = _stream_completion(rt_cfg, messages, max_tokens=128)

    logger.log_turn(1, {
        "role": "perf_measurement",
        "check": "ttft_short",
        **result,
    })

    if result["status"] != "ok":
        return {
            "status": "fail",
            "detail": f"Measurement failed: {result['error']}",
        }

    return {
        "status": "pass",
        "detail": (
            f"TTFT: {result['ttft_text_ms']:.0f}ms "
            f"(SSE: {result['ttft_sse_ms']:.0f}ms), "
            f"{result['total_ms']:.0f}ms total"
        ),
        "ttft_text_ms": result["ttft_text_ms"],
        "ttft_sse_ms": result["ttft_sse_ms"],
        "ttft_reasoning_ms": result["ttft_reasoning_ms"],
        "total_ms": result["total_ms"],
        "prompt_tokens": result["prompt_tokens"],
        "completion_tokens": result["completion_tokens"],
    }


# ────────────────────────────────────────────────────────────
# PERF-3: Decode Speed
# ────────────────────────────────────────────────────────────
# Measures approximate decode throughput (tokens/second).
# Uses a structured, deterministic prompt to minimize output
# variability across models.
#
# Note: decode_tps is based on the provider's completion_tokens
# count, which may include reasoning tokens. This is suitable for
# operational comparison within the same runtime, not for absolute
# cross-model benchmarks.
#
# Result: Always "pass" if measurement succeeds.
# Key metric: decode_tps (approximate completion tokens per second)
# ────────────────────────────────────────────────────────────

def run_perf_3(rt_cfg: dict, logger: TraceLogger) -> dict:
    messages = [
        {"role": "user", "content": (
            "Zähle die Zahlen von 1 bis 200 auf, jeweils durch Komma "
            "getrennt. Beginne direkt mit der Aufzählung, kein "
            "einleitender Text."
        )},
    ]

    result = _stream_completion(rt_cfg, messages, max_tokens=768)

    logger.log_turn(1, {
        "role": "perf_measurement",
        "check": "decode_speed",
        **result,
    })

    if result["status"] != "ok":
        return {
            "status": "fail",
            "detail": f"Measurement failed: {result['error']}",
        }

    tps = result["decode_tps"]
    tps_str = f"{tps:.1f}" if tps else "N/A"

    return {
        "status": "pass",
        "detail": (
            f"Decode: ~{tps_str} tok/s, "
            f"{result['completion_tokens']} tokens, "
            f"{result['total_ms']:.0f}ms total"
        ),
        "decode_tps": tps,
        "ttft_text_ms": result["ttft_text_ms"],
        "total_ms": result["total_ms"],
        "completion_tokens": result["completion_tokens"],
        "prompt_tokens": result["prompt_tokens"],
    }


# ────────────────────────────────────────────────────────────
# PERF-5: TTFT Under Tool Schema Load
# ────────────────────────────────────────────────────────────
# Same prompt as PERF-1 but with all 5 tools injected.
# tool_choice="none" forces text response (no tool calls).
# Measures TTFT overhead from tool schema processing.
#
# Compare with PERF-1 to see schema injection cost.
# Tool count is logged for future comparisons if toolset grows.
#
# Result: Always "pass" if measurement succeeds.
# Key metric: ttft_text_ms (vs PERF-1 baseline)
# ────────────────────────────────────────────────────────────

def run_perf_5(rt_cfg: dict, logger: TraceLogger) -> dict:
    tools = format_openai_tools()  # All 5 tools
    messages = [
        {"role": "user", "content": "Antworte mit genau einem Wort: Hallo"},
    ]

    result = _stream_completion(rt_cfg, messages, max_tokens=128, tools=tools)

    logger.log_turn(1, {
        "role": "perf_measurement",
        "check": "ttft_tool_load",
        "tool_count": len(tools),
        **result,
    })

    if result["status"] != "ok":
        return {
            "status": "fail",
            "detail": f"Measurement failed: {result['error']}",
        }

    return {
        "status": "pass",
        "detail": (
            f"TTFT (5 tools): {result['ttft_text_ms']:.0f}ms "
            f"(SSE: {result['ttft_sse_ms']:.0f}ms), "
            f"{result['total_ms']:.0f}ms total, "
            f"{result['prompt_tokens']} prompt tokens"
        ),
        "ttft_text_ms": result["ttft_text_ms"],
        "ttft_sse_ms": result["ttft_sse_ms"],
        "total_ms": result["total_ms"],
        "prompt_tokens": result["prompt_tokens"],
        "completion_tokens": result["completion_tokens"],
        "tool_count": len(tools),
    }


# ────────────────────────────────────────────────────────────
# Registry
# ────────────────────────────────────────────────────────────

ASSESSMENTS = {
    "PERF-1": {
        "id": "PERF-1",
        "category": "PERF",
        "description": "TTFT on short prompt (streaming)",
        "run": run_perf_1,
    },
    "PERF-3": {
        "id": "PERF-3",
        "category": "PERF",
        "description": "Decode speed (approximate completion TPS)",
        "run": run_perf_3,
    },
    "PERF-5": {
        "id": "PERF-5",
        "category": "PERF",
        "description": "TTFT under tool schema load (5 tools)",
        "run": run_perf_5,
    },
}
