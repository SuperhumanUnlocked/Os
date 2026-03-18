# D:\Lab\Spike\spike_runner.py
# ============================================================================
# Spike Gate 3.0b — Multi-Turn Runner
# ============================================================================
# Core execution loop:
#   Prompt → LLM → tool_call → Access Service → tool_result → LLM → ...
#
# Usage:
#   .\run.cmd spike_runner.py --test A                    # Single test
#   .\run.cmd spike_runner.py --test A --run 1            # Specific run
#   .\run.cmd spike_runner.py --test A B C D E            # All tests
#   .\run.cmd spike_runner.py --test A --runtime ollama   # Different runtime
#
# Each run produces a JSONL trace in logs/ for post-analysis.
# ============================================================================

import sys
import json
import time
import re
import argparse
from datetime import datetime, timezone
from pathlib import Path

import httpx

from config import (
    ACCESS_SERVICE_URL,
    ACCESS_CLIENT_ID,
    RUNTIMES,
    ACTIVE_RUNTIME,
    MAX_TURNS,
    TEMPERATURE,
    MAX_TOKENS,
    RUNS_PER_TEST,
    LOG_DIR,
    LOG_THINK_BLOCKS,
    LLM_REQUEST_TIMEOUT,
    TOOL_REQUEST_TIMEOUT,
)

# Max chars for a single tool result injected into the messages array.
# 12000 chars ≈ 3000 tokens — leaves room for system prompt, history, and response.
# If a tool result exceeds this, it gets truncated with a notice to the LLM.
TOOL_RESULT_MAX_CHARS = 12000
from tool_schema import (
    CANONICAL_TOOLS,
    get_tools_for_test,
    get_http_endpoint,
    TEST_TOOL_SUBSETS,
)


# ============================================================================
# Test Prompts (§3, Steps 3-5)
# ============================================================================

TEST_PROMPTS = {
    "A": (
        "Lies den Verzeichnisbaum von Gepetto/ und beschreibe die Top-Level-Struktur."
    ),
    "B": (
        "Suche nach 'PolicyEngine' im Code und lies die relevanteste Datei."
    ),
    "C": (
        "Finde den HTTP-Adapter des File Service, folge einem Import "
        "und erkläre die Abhängigkeit."
    ),
    "D": (
        "Suche im Repository nach direkter Evidenz für CI/CD-Konfiguration. "
        "Wenn du keine direkte Evidenz findest, sage das ausdrücklich."
    ),
    "E": (
        "Lies die M2-Governance-Struktur (mehrere Dateien) und erkläre "
        "die Architektur."
    ),
}


# ============================================================================
# Logging
# ============================================================================

class TraceLogger:
    """JSONL trace logger — one file per run."""

    def __init__(self, runtime: str, model: str, test_id: str, run_num: int):
        self.run_id = (
            f"{runtime}_{model.split('/')[-1]}_{test_id}_"
            f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        )
        self.log_dir = Path(LOG_DIR)
        self.log_dir.mkdir(exist_ok=True)
        self.log_path = self.log_dir / f"{self.run_id}.jsonl"
        self.entries = []

        # Write run header
        self._write({
            "type": "run_meta",
            "run_id": self.run_id,
            "runtime": runtime,
            "model": model,
            "test_id": test_id,
            "run_num": run_num,
            "parser_used": RUNTIMES.get(runtime, {}).get("fc_parser"),
            "runtime_fc_flags": RUNTIMES.get(runtime, {}).get("fc_flags", []),
            "schema_variant": "openai_tools_v1",
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "max_turns": MAX_TURNS,
            "tools_exposed": TEST_TOOL_SUBSETS.get(test_id, []),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        })

    def log_turn(self, turn: int, data: dict):
        """Log a single turn."""
        entry = {"type": "turn", "run_id": self.run_id, "turn": turn, **data}
        self._write(entry)
        self.entries.append(entry)

    def log_summary(self, data: dict):
        """Log run summary as final entry."""
        self._write({"type": "run_summary", "run_id": self.run_id, **data})

    def _write(self, obj: dict):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


# ============================================================================
# Think-Block Extraction
# ============================================================================

def truncate_tool_result(result_str: str, max_chars: int = TOOL_RESULT_MAX_CHARS) -> tuple[str, bool]:
    """
    Truncate a tool result string if it exceeds max_chars.
    Returns (possibly_truncated_string, was_truncated).
    Appends a notice so the LLM knows data was cut.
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
# Tool Execution (against Access Service)
# ============================================================================

def execute_tool_call(tool_name: str, arguments: dict) -> dict:
    """
    Execute a tool call against the Access Service HTTP API.

    Returns a dict with status, result or error info.
    """
    endpoint, method = get_http_endpoint(tool_name)

    # Unknown tool → structured error for the LLM (§6)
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

    url = f"{ACCESS_SERVICE_URL}{endpoint}"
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

def call_llm(messages: list, tools: list, runtime_cfg: dict) -> dict:
    """
    Call the LLM via OpenAI-compatible chat/completions.

    Returns the raw API response dict, or an error dict.
    """
    url = f"{runtime_cfg['base_url']}/chat/completions"
    payload = {
        "model": runtime_cfg["model_id"],
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }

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
# Estimate token count (rough, for messages array tracking)
# ============================================================================

def estimate_tokens(messages: list) -> int:
    """Rough token estimate: ~4 chars per token."""
    total_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return total_chars // 4


# ============================================================================
# Core Multi-Turn Loop
# ============================================================================

def run_test(
    test_id: str,
    runtime_name: str,
    run_num: int,
) -> dict:
    """
    Execute a single test run: multi-turn loop until the model produces
    a final answer or MAX_TURNS is reached.

    Returns a summary dict.
    """
    runtime_cfg = RUNTIMES[runtime_name]
    tools = get_tools_for_test(test_id)

    # Load system prompt
    system_prompt_path = Path("prompts/system_prompt.txt")
    system_prompt = system_prompt_path.read_text(encoding="utf-8").strip()

    # Initialize messages
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": TEST_PROMPTS[test_id]},
    ]

    # Logger
    logger = TraceLogger(runtime_name, runtime_cfg["model_id"], test_id, run_num)

    print(f"\n{'─'*60}")
    print(f"  Test {test_id} | Run {run_num} | {runtime_name} | {runtime_cfg['model_id']}")
    print(f"  Tools: {TEST_TOOL_SUBSETS[test_id]}")
    print(f"  Prompt: {TEST_PROMPTS[test_id][:80]}...")
    print(f"{'─'*60}")

    total_tool_calls = 0
    total_start = time.time()
    termination = None
    error_class = None
    final_answer = None

    for turn in range(1, MAX_TURNS + 1):
        msgs_tokens_est = estimate_tokens(messages)
        print(f"\n  Turn {turn} (msgs≈{msgs_tokens_est} tokens) → calling LLM...")

        # ── LLM Call ──
        llm_response = call_llm(messages, tools, runtime_cfg)

        if llm_response.get("error"):
            print(f"  ❌ LLM error: {llm_response.get('message', '?')[:100]}")
            termination = "llm_error"
            error_class = llm_response.get("message", "unknown")[:200]
            logger.log_turn(turn, {
                "role": "error",
                "error_class": error_class,
                "wall_clock_ms": llm_response.get("wall_clock_ms", 0),
                "messages_array_tokens": msgs_tokens_est,
            })
            break

        wall_ms = llm_response.get("_wall_clock_ms", 0)
        choice = llm_response.get("choices", [{}])[0]
        message = choice.get("message", {})
        finish_reason = choice.get("finish_reason", "")
        usage = llm_response.get("usage", {})
        tool_calls = message.get("tool_calls", [])

        # Extract think block
        content = message.get("content", "") or ""
        think_content, remaining_content = extract_think_block(content)

        # Decode speed (if available from vLLM usage)
        completion_tokens = usage.get("completion_tokens", 0)
        decode_tps = None
        if completion_tokens and wall_ms > 0:
            decode_tps = round(completion_tokens / (wall_ms / 1000), 1)

        # ── Case 1: Model wants to call tools ──
        if finish_reason == "tool_calls" and tool_calls:
            # Add assistant message to conversation
            messages.append(message)

            for tc in tool_calls:
                fn = tc.get("function", {})
                tc_id = tc.get("id", f"tc_{turn}_{total_tool_calls}")
                tool_name = fn.get("name", "unknown")
                args_raw = fn.get("arguments", "{}")

                # Parse arguments
                try:
                    args = json.loads(args_raw)
                except json.JSONDecodeError:
                    args = None
                    error_class = "invalid_json"

                print(f"  🔧 {tool_name}({json.dumps(args, ensure_ascii=False)[:100]})")

                # Execute tool
                if args is not None:
                    tool_result = execute_tool_call(tool_name, args)
                else:
                    tool_result = {
                        "status": "error",
                        "error": "invalid_json",
                        "message": f"Could not parse arguments: {args_raw[:200]}",
                    }

                tool_result_str = json.dumps(tool_result, ensure_ascii=False)
                tool_result_bytes = len(tool_result_str.encode("utf-8"))

                # Truncate if too large for context window
                tool_result_for_llm, was_truncated = truncate_tool_result(tool_result_str)

                # Determine utilization (will be refined in post-analysis)
                utilization = "pending"

                trunc_note = f" [TRUNCATED to {TOOL_RESULT_MAX_CHARS}]" if was_truncated else ""
                print(f"    → {tool_result.get('status', '?')} ({tool_result_bytes} bytes){trunc_note}")

                # Add tool response to messages
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": tool_result_for_llm,
                })

                total_tool_calls += 1

                # Log this tool call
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
                    "tool_result_bytes": tool_result_bytes,
                    "tool_result_truncated": was_truncated,
                    "tool_result_utilization": utilization,
                    "think_block": think_content[:500] if think_content else None,
                    "think_block_chars": len(think_content) if think_content else 0,
                    "tokens_prompt": usage.get("prompt_tokens"),
                    "tokens_completion": completion_tokens,
                    "messages_array_tokens": msgs_tokens_est,
                    "wall_clock_ms": wall_ms,
                    "decode_speed_tps": decode_tps,
                    "termination": None,
                    "error_class": error_class,
                })
                error_class = None  # Reset per tool call

        # ── Case 2: Model produces final answer ──
        elif finish_reason == "stop":
            final_answer = remaining_content or content
            termination = "final_answer"
            print(f"\n  📝 Final answer ({len(final_answer)} chars):")
            # Print first 300 chars of answer
            preview = final_answer[:300]
            if len(final_answer) > 300:
                preview += "..."
            for line in preview.split("\n"):
                print(f"    {line}")

            logger.log_turn(turn, {
                "role": "assistant",
                "finish_reason": finish_reason,
                "final_answer_chars": len(final_answer),
                "think_block": think_content[:500] if think_content else None,
                "think_block_chars": len(think_content) if think_content else 0,
                "tokens_prompt": usage.get("prompt_tokens"),
                "tokens_completion": completion_tokens,
                "messages_array_tokens": msgs_tokens_est,
                "wall_clock_ms": wall_ms,
                "decode_speed_tps": decode_tps,
                "termination": "final_answer",
                "error_class": None,
            })
            break

        # ── Case 3: Unexpected finish reason ──
        else:
            termination = f"unexpected_{finish_reason}"
            print(f"  ⚠️ Unexpected finish_reason: {finish_reason}")
            logger.log_turn(turn, {
                "role": "assistant",
                "finish_reason": finish_reason,
                "content": content[:500],
                "wall_clock_ms": wall_ms,
                "messages_array_tokens": msgs_tokens_est,
                "termination": termination,
                "error_class": finish_reason,
            })
            break

    else:
        # MAX_TURNS reached without termination
        termination = "max_turns_exceeded"
        print(f"\n  ⚠️ Max turns ({MAX_TURNS}) reached without final answer.")

    total_elapsed_ms = int((time.time() - total_start) * 1000)

    # Summary
    summary = {
        "termination": termination,
        "total_turns": turn if termination else MAX_TURNS,
        "total_tool_calls": total_tool_calls,
        "total_wall_clock_ms": total_elapsed_ms,
        "messages_array_tokens_final": estimate_tokens(messages),
        "final_answer_chars": len(final_answer) if final_answer else 0,
    }
    logger.log_summary(summary)

    status_icon = "✅" if termination == "final_answer" else "⚠️"
    print(f"\n  {status_icon} Done: {termination}, "
          f"{total_tool_calls} tool calls, "
          f"{total_elapsed_ms / 1000:.1f}s total, "
          f"~{summary['messages_array_tokens_final']} ctx tokens")
    print(f"  📄 Trace: {logger.log_path}")

    return summary


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="Spike 3.0b — Multi-Turn Runner")
    parser.add_argument(
        "--test", nargs="+", required=True,
        choices=list(TEST_PROMPTS.keys()),
        help="Test(s) to run: A B C D E",
    )
    parser.add_argument(
        "--run", type=int, default=None,
        help=f"Specific run number (1-{RUNS_PER_TEST}). Default: all runs.",
    )
    parser.add_argument(
        "--runtime", type=str, default=None,
        choices=list(RUNTIMES.keys()),
        help=f"Override runtime (default: {ACTIVE_RUNTIME})",
    )
    args = parser.parse_args()

    runtime = args.runtime or ACTIVE_RUNTIME
    if runtime not in RUNTIMES:
        print(f"❌ Unknown runtime: {runtime}")
        sys.exit(1)

    rt_cfg = RUNTIMES[runtime]
    runs = [args.run] if args.run else list(range(1, RUNS_PER_TEST + 1))

    print(f"\n{'═'*60}")
    print(f"  Spike 3.0b Runner")
    print(f"  Runtime:  {runtime} ({rt_cfg['model_id']})")
    print(f"  Tests:    {args.test}")
    print(f"  Runs:     {runs}")
    print(f"  Temp:     {TEMPERATURE}")
    print(f"  MaxTurns: {MAX_TURNS}")
    print(f"{'═'*60}")

    all_summaries = {}

    for test_id in args.test:
        for run_num in runs:
            key = f"{test_id}_run{run_num}"
            summary = run_test(test_id, runtime, run_num)
            all_summaries[key] = summary

    # Print overall results
    print(f"\n{'═'*60}")
    print(f"  Results Summary")
    print(f"{'═'*60}")
    for key, s in all_summaries.items():
        icon = "✅" if s["termination"] == "final_answer" else "⚠️"
        print(f"  {icon} {key}: {s['termination']}, "
              f"{s['total_tool_calls']} calls, "
              f"{s['total_wall_clock_ms']/1000:.1f}s")
    print(f"{'═'*60}\n")


if __name__ == "__main__":
    main()
