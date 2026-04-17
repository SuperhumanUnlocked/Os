# ============================================================================
# Header_Standard: V1.4
# Component: Epoptis.Assessment
# FilePath: Gepetto/Epoptis/assessment/runner.py
# Calls: LLM Runtime (OpenAI-compat), Access Service (S1)
# DependsOn: Epoptis.Assessment.config, .tool_schema, .preflight
# ============================================================================
# Assessment Center — Unified Runner
# ============================================================================
# Ported from D:\Lab\Spike\spike_runner.py (Phase 3 Spike Gate 3.0b)
#
# Provides:
#   1. TraceLogger — JSONL trace per assessment run
#   2. Multi-turn loop — LLM → tool_call → Access Service → LLM → ...
#   3. Tool execution — against Access Service HTTP API
#   4. CLI — --device, --runtime, --model, --test
#
# Assessment modules (infra.py, fc.py, ...) register their assessments
# via the REGISTRY dict in assessments/__init__.py. The runner dispatches.
#
# Usage:
#   cd D:\Lab\Gepetto
#   $env:PYTHONPATH = "D:\Lab"
#
#   # Run single assessment
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.runner \
#       --device proart --runtime vllm \
#       --model RedHatAI/Qwen3-14B-NVFP4 --test FC-1
#
#   # Run category
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.runner \
#       --device proart --runtime vllm \
#       --model RedHatAI/Qwen3-14B-NVFP4 --test FC
#
#   # Run all
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.runner \
#       --device proart --runtime vllm \
#       --model RedHatAI/Qwen3-14B-NVFP4 --test ALL
#
#   # Skip preflight
#   .\venv\Scripts\python.exe -m Gepetto.Epoptis.assessment.runner \
#       --device proart --runtime vllm \
#       --model RedHatAI/Qwen3-14B-NVFP4 --test FC-1 --skip-preflight
# ============================================================================

import sys
import json
import time
import re
import argparse
from datetime import datetime, timezone
from pathlib import Path

import httpx

from Gepetto.Epoptis.assessment.config import (
    get_runtime_config,
    DEVICES,
    MAX_TURNS,
    TEMPERATURE,
    MAX_TOKENS,
    TOOL_RESULT_MAX_CHARS,
    LLM_REQUEST_TIMEOUT,
    TOOL_REQUEST_TIMEOUT,
    ACCESS_CLIENT_ID,
    RESULTS_DIR,
    PROMPTS_DIR,
    LOG_THINK_BLOCKS,
)
from Gepetto.Epoptis.assessment.tool_schema import (
    CANONICAL_TOOLS,
    get_tools_for_assessment,
    get_http_endpoint,
    ASSESSMENT_TOOL_SUBSETS,
)
from Gepetto.Epoptis.assessment.preflight import run_preflight


# ============================================================================
# TraceLogger — JSONL trace per assessment run
# ============================================================================

class TraceLogger:
    """JSONL trace logger — one file per run."""

    def __init__(self, rt_cfg: dict, assessment_id: str):
        model_short = rt_cfg["model_id"].split("/")[-1]
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.run_id = (
            f"{rt_cfg['device']}_{rt_cfg['runtime']}_"
            f"{model_short}_{assessment_id}_{ts}"
        )
        RESULTS_DIR.mkdir(exist_ok=True)
        self.log_path = RESULTS_DIR / f"{self.run_id}.jsonl"
        self.entries = []

        self._write({
            "type": "run_meta",
            "run_id": self.run_id,
            "device": rt_cfg["device"],
            "runtime": rt_cfg["runtime"],
            "model": rt_cfg["model_id"],
            "base_url": rt_cfg["base_url"],
            "assessment_id": assessment_id,
            "fc_parser": rt_cfg.get("fc_parser"),
            "fc_flags": rt_cfg.get("fc_flags", []),
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "max_turns": MAX_TURNS,
            "tools_exposed": ASSESSMENT_TOOL_SUBSETS.get(assessment_id, []),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        })

    def log_turn(self, turn: int, data: dict):
        """Log a single turn."""
        entry = {"type": "turn", "run_id": self.run_id, "turn": turn, **data}
        self._write(entry)
        self.entries.append(entry)

    def log_result(self, data: dict):
        """Log assessment result as final entry."""
        self._write({"type": "result", "run_id": self.run_id, **data})

    def _write(self, obj: dict):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


# ============================================================================
# Think-Block Extraction
# ============================================================================

def extract_think_block(content: str | None) -> tuple[str | None, str | None]:
    """
    Separate <think>...</think> from remaining content.
    Returns (think_content, remaining_content).
    """
    if not content:
        return None, content
    match = re.search(r"<think>(.*?)</think>", content, re.DOTALL)
    if match:
        think = match.group(1).strip()
        remaining = content[:match.start()] + content[match.end():]
        remaining = remaining.strip() or None
        return think, remaining
    return None, content


# ============================================================================
# Tool Result Truncation
# ============================================================================

def truncate_tool_result(
    result_str: str,
    max_chars: int = TOOL_RESULT_MAX_CHARS,
) -> tuple[str, bool]:
    """
    Truncate a tool result string if it exceeds max_chars.
    Returns (possibly_truncated_string, was_truncated).
    """
    if len(result_str) <= max_chars:
        return result_str, False
    truncated = result_str[:max_chars]
    notice = (
        f"\n\n[TRUNCATED: Result was {len(result_str)} chars, "
        f"showing first {max_chars}. Ask for specific subdirectories "
        f"or files instead of broad queries.]"
    )
    return truncated + notice, True


# ============================================================================
# Tool Execution (against Access Service)
# ============================================================================

def execute_tool_call(
    tool_name: str,
    arguments: dict,
    access_url: str,
) -> dict:
    """
    Execute a tool call against the Access Service HTTP API.
    Returns a dict with status, result or error info.
    """
    endpoint, method = get_http_endpoint(tool_name)

    if endpoint is None:
        available = list(CANONICAL_TOOLS.keys())
        return {
            "status": "error",
            "error": "unknown_tool",
            "message": (
                f"Tool '{tool_name}' not found. "
                f"Available tools: {', '.join(available)}"
            ),
        }

    url = f"{access_url}{endpoint}"
    headers = {"X-Access-Client-Id": ACCESS_CLIENT_ID}

    try:
        resp = httpx.post(
            url, json=arguments, headers=headers,
            timeout=TOOL_REQUEST_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            return {
                "status": "error",
                "error": "http_error",
                "http_status": resp.status_code,
                "message": resp.text[:500],
            }
    except httpx.TimeoutException:
        return {
            "status": "error",
            "error": "timeout",
            "message": f"Tool call timed out after {TOOL_REQUEST_TIMEOUT}s",
        }
    except Exception as e:
        return {
            "status": "error",
            "error": "exception",
            "message": str(e)[:500],
        }


# ============================================================================
# LLM Call
# ============================================================================

def call_llm(
    messages: list,
    rt_cfg: dict,
    tools: list | None = None,
    temperature: float = TEMPERATURE,
    max_tokens: int = MAX_TOKENS,
    tool_choice: str = "auto",
) -> dict:
    """
    Call the LLM via OpenAI-compatible chat/completions.
    Returns the raw API response dict, or an error dict with "error": True.

    tool_choice: "auto" (default, requires --enable-auto-tool-choice),
                 "none" (tools in context for token pressure, no calling),
                 "required" (force tool call).
    """
    url = f"{rt_cfg['base_url']}/chat/completions"
    payload = {
        "model": rt_cfg["model_id"],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice

    start = time.time()
    try:
        resp = httpx.post(url, json=payload, timeout=LLM_REQUEST_TIMEOUT)
        elapsed = time.time() - start
        if resp.status_code != 200:
            return {
                "error": True,
                "http_status": resp.status_code,
                "message": resp.text[:500],
                "wall_clock_ms": int(elapsed * 1000),
            }
        data = resp.json()
        data["_wall_clock_ms"] = int(elapsed * 1000)
        return data
    except httpx.TimeoutException:
        return {
            "error": True,
            "message": f"LLM request timed out after {LLM_REQUEST_TIMEOUT}s",
            "wall_clock_ms": int((time.time() - start) * 1000),
        }
    except Exception as e:
        return {
            "error": True,
            "message": str(e)[:500],
            "wall_clock_ms": int((time.time() - start) * 1000),
        }


# ============================================================================
# Token Estimation
# ============================================================================

def estimate_tokens(messages: list) -> int:
    """Rough token estimate: ~4 chars per token."""
    total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return total_chars // 4


# ============================================================================
# Multi-Turn Loop (reusable by FC/CHAT assessments)
# ============================================================================

def run_multi_turn(
    prompt: str,
    rt_cfg: dict,
    logger: TraceLogger,
    tools: list | None = None,
    system_prompt: str | None = None,
    max_turns: int = MAX_TURNS,
) -> dict:
    """
    Execute a multi-turn loop: Prompt → LLM → tool_call → tool_result → ...

    Args:
        prompt: User prompt to start the conversation
        rt_cfg: Runtime config from get_runtime_config()
        logger: TraceLogger instance
        tools: OpenAI-formatted tool list (None = no tools)
        system_prompt: Override system prompt (None = load default)
        max_turns: Override max turns

    Returns:
        {
            "termination": "final_answer" | "max_turns_exceeded" | "llm_error",
            "total_turns": int,
            "total_tool_calls": int,
            "total_wall_clock_ms": int,
            "messages_array_tokens_final": int,
            "final_answer": str | None,
            "final_answer_chars": int,
            "tool_call_log": [{"name": ..., "args": ..., "status": ...}, ...],
        }
    """
    # Load system prompt
    if system_prompt is None:
        sp_path = PROMPTS_DIR / "system_prompt.txt"
        system_prompt = sp_path.read_text(encoding="utf-8").strip()

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]

    access_url = rt_cfg["access_service"]
    total_tool_calls = 0
    total_start = time.time()
    termination = None
    final_answer = None
    tool_call_log = []

    for turn in range(1, max_turns + 1):
        msgs_tokens = estimate_tokens(messages)
        print(f"  Turn {turn} (≈{msgs_tokens} tokens) → LLM...")

        llm_response = call_llm(messages, rt_cfg, tools=tools)

        if llm_response.get("error"):
            print(f"  ❌ LLM error: {llm_response.get('message', '?')[:100]}")
            termination = "llm_error"
            logger.log_turn(turn, {
                "role": "error",
                "error_class": llm_response.get("message", "unknown")[:200],
                "wall_clock_ms": llm_response.get("wall_clock_ms", 0),
                "messages_array_tokens": msgs_tokens,
            })
            break

        wall_ms = llm_response.get("_wall_clock_ms", 0)
        choice = llm_response.get("choices", [{}])[0]
        message = choice.get("message", {})
        finish_reason = choice.get("finish_reason", "")
        usage = llm_response.get("usage", {})
        tool_calls = message.get("tool_calls", [])

        content = message.get("content", "") or ""
        think_content, remaining_content = extract_think_block(content)

        completion_tokens = usage.get("completion_tokens", 0)
        decode_tps = None
        if completion_tokens and wall_ms > 0:
            decode_tps = round(completion_tokens / (wall_ms / 1000), 1)

        # ── Case 1: Tool calls ──
        if finish_reason == "tool_calls" and tool_calls:
            messages.append(message)

            for tc in tool_calls:
                fn = tc.get("function", {})
                tc_id = tc.get("id", f"tc_{turn}_{total_tool_calls}")
                tool_name = fn.get("name", "unknown")
                args_raw = fn.get("arguments", "{}")

                try:
                    args = json.loads(args_raw)
                except json.JSONDecodeError:
                    args = None

                print(f"  🔧 {tool_name}("
                      f"{json.dumps(args, ensure_ascii=False)[:100]})")

                if args is not None:
                    tool_result = execute_tool_call(
                        tool_name, args, access_url,
                    )
                else:
                    tool_result = {
                        "status": "error",
                        "error": "invalid_json",
                        "message": f"Cannot parse: {args_raw[:200]}",
                    }

                result_str = json.dumps(tool_result, ensure_ascii=False)
                result_bytes = len(result_str.encode("utf-8"))
                result_for_llm, was_truncated = truncate_tool_result(result_str)

                trunc = " [TRUNCATED]" if was_truncated else ""
                print(f"    → {tool_result.get('status', '?')} "
                      f"({result_bytes} bytes){trunc}")

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": result_for_llm,
                })

                tool_call_log.append({
                    "turn": turn,
                    "name": tool_name,
                    "args": args,
                    "args_valid": args is not None,
                    "status": tool_result.get("status"),
                    "result_bytes": result_bytes,
                    "truncated": was_truncated,
                })
                total_tool_calls += 1

                logger.log_turn(turn, {
                    "role": "assistant",
                    "finish_reason": finish_reason,
                    "tool_call": {
                        "id": tc_id,
                        "name": tool_name,
                        "arguments": args,
                        "arguments_valid_json": args is not None,
                    },
                    "tool_result_status": tool_result.get("status"),
                    "tool_result_bytes": result_bytes,
                    "tool_result_truncated": was_truncated,
                    "think_block": (think_content[:500]
                                    if think_content else None),
                    "think_block_chars": (len(think_content)
                                          if think_content else 0),
                    "tokens_prompt": usage.get("prompt_tokens"),
                    "tokens_completion": completion_tokens,
                    "messages_array_tokens": msgs_tokens,
                    "wall_clock_ms": wall_ms,
                    "decode_speed_tps": decode_tps,
                })

        # ── Case 2: Final answer ──
        elif finish_reason == "stop":
            final_answer = remaining_content or content
            termination = "final_answer"
            preview = final_answer[:200]
            if len(final_answer) > 200:
                preview += "..."
            print(f"  📝 Final answer ({len(final_answer)} chars): "
                  f"{preview[:80]}")

            logger.log_turn(turn, {
                "role": "assistant",
                "finish_reason": finish_reason,
                "final_answer_chars": len(final_answer),
                "think_block": (think_content[:500]
                                if think_content else None),
                "think_block_chars": (len(think_content)
                                      if think_content else 0),
                "tokens_prompt": usage.get("prompt_tokens"),
                "tokens_completion": completion_tokens,
                "messages_array_tokens": msgs_tokens,
                "wall_clock_ms": wall_ms,
                "decode_speed_tps": decode_tps,
                "termination": "final_answer",
            })
            break

        # ── Case 3: Unexpected ──
        else:
            termination = f"unexpected_{finish_reason}"
            print(f"  ⚠️ Unexpected finish_reason: {finish_reason}")
            logger.log_turn(turn, {
                "role": "assistant",
                "finish_reason": finish_reason,
                "content": content[:500],
                "wall_clock_ms": wall_ms,
                "messages_array_tokens": msgs_tokens,
                "termination": termination,
            })
            break

    else:
        termination = "max_turns_exceeded"
        print(f"  ⚠️ Max turns ({max_turns}) reached.")

    total_ms = int((time.time() - total_start) * 1000)

    summary = {
        "termination": termination,
        "total_turns": turn if termination else max_turns,
        "total_tool_calls": total_tool_calls,
        "total_wall_clock_ms": total_ms,
        "messages_array_tokens_final": estimate_tokens(messages),
        "final_answer": final_answer,
        "final_answer_chars": len(final_answer) if final_answer else 0,
        "tool_call_log": tool_call_log,
    }

    icon = "✅" if termination == "final_answer" else "⚠️"
    print(f"  {icon} {termination}, {total_tool_calls} tool calls, "
          f"{total_ms / 1000:.1f}s")

    return summary


# ============================================================================
# Assessment Registry + Dispatch
# ============================================================================

def get_registry() -> dict:
    """
    Import all assessment modules and build a combined registry.

    Returns:
        {
            "FC-1": {"id": "FC-1", "category": "FC", "description": ...,
                     "run": callable(rt_cfg, logger) -> dict},
            ...
        }
    """
    registry = {}
    # Import from assessments package — each module adds to registry
    try:
        from Gepetto.Epoptis.assessment.assessments import get_all_assessments
        registry = get_all_assessments()
    except ImportError:
        pass
    return registry


def resolve_tests(test_args: list[str], registry: dict) -> list[str]:
    """
    Resolve --test arguments to a list of assessment IDs.

    Supports:
        - "ALL" → all registered assessments
        - "FC" → all assessments in FC category
        - "FC-1" → specific assessment
    """
    if "ALL" in test_args:
        return sorted(registry.keys())

    resolved = []
    categories = {v["category"] for v in registry.values()}

    for arg in test_args:
        if arg in registry:
            resolved.append(arg)
        elif arg in categories:
            # Category match → all assessments in that category
            for aid, adef in sorted(registry.items()):
                if adef["category"] == arg:
                    resolved.append(aid)
        else:
            print(f"⚠️ Unknown test/category: '{arg}'. Skipping.")

    return resolved


# ============================================================================
# CLI Entry Point
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Assessment Center — Unified Runner"
    )
    parser.add_argument(
        "--device", required=True,
        choices=list(DEVICES.keys()),
        help="Target device (proart, spark)",
    )
    parser.add_argument(
        "--runtime", required=True,
        help="Runtime (vllm, ollama, trt)",
    )
    parser.add_argument(
        "--model", required=True,
        help="Model ID (e.g. RedHatAI/Qwen3-14B-NVFP4)",
    )
    parser.add_argument(
        "--test", nargs="+", required=True,
        help="Assessment(s): ID (FC-1), category (FC), or ALL",
    )
    parser.add_argument(
        "--skip-preflight", action="store_true",
        help="Skip preflight checks (use when infra is known-good)",
    )
    args = parser.parse_args()

    rt_cfg = get_runtime_config(args.device, args.runtime, args.model)

    print(f"\n{'═'*60}")
    print(f"  Assessment Center Runner")
    print(f"  Device:  {rt_cfg['device']}")
    print(f"  Runtime: {rt_cfg['runtime']} ({rt_cfg['model_id']})")
    print(f"  LLM:     {rt_cfg['base_url']}")
    print(f"  Tests:   {args.test}")
    print(f"{'═'*60}")

    # ── Preflight ──
    fc_available = True
    if not args.skip_preflight:
        preflight_result = run_preflight(rt_cfg)
        if not preflight_result["infra_ok"]:
            print("\n⛔ Infrastructure preflight failed. Aborting.")
            sys.exit(1)
        fc_available = preflight_result["fc_ok"]

    # ── Load registry ──
    registry = get_registry()
    if not registry:
        print("\n⚠️ No assessments registered yet. "
              "Implement assessment modules in assessments/.")
        sys.exit(1)

    # ── Resolve tests (skip FC if not available) ──
    test_ids = resolve_tests(args.test, registry)
    if not fc_available:
        fc_tests = [t for t in test_ids if registry[t]["category"] == "FC"]
        if fc_tests:
            print(f"\n  ⚠️ Skipping FC tests (model has no FC): {fc_tests}")
            test_ids = [t for t in test_ids if registry[t]["category"] != "FC"]
    if not test_ids:
        available = sorted(registry.keys())
        print(f"\n❌ No matching assessments for {args.test}.")
        print(f"   Available: {available}")
        sys.exit(1)

    print(f"\n  Running {len(test_ids)} assessment(s): {test_ids}")

    # ── Run ──
    results = {}
    for aid in test_ids:
        adef = registry[aid]
        print(f"\n{'─'*60}")
        print(f"  {aid} — {adef['description']}")
        print(f"{'─'*60}")

        logger = TraceLogger(rt_cfg, aid)
        try:
            result = adef["run"](rt_cfg, logger)
            results[aid] = result
            logger.log_result(result)
        except Exception as e:
            err_result = {
                "status": "error",
                "error": str(e),
                "assessment_id": aid,
            }
            results[aid] = err_result
            logger.log_result(err_result)
            print(f"  ❌ Exception: {e}")

        print(f"  📄 Trace: {logger.log_path}")

    # ── Summary ──
    print(f"\n{'═'*60}")
    print(f"  Results Summary")
    print(f"{'═'*60}")
    for aid, r in results.items():
        status = r.get("status", "unknown")
        icon = "✅" if status == "pass" else "❌" if status == "fail" else "⚠️"
        detail = r.get("detail", "")
        print(f"  {icon} {aid}: {status}"
              + (f" — {detail}" if detail else ""))
    print(f"{'═'*60}\n")

    # Exit non-zero if any assessment failed
    any_fail = any(r.get("status") != "pass" for r in results.values())
    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()
