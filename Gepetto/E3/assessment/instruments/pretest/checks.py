"""The PRETEST pack P1-P9: fixed, private, repo-owned task definitions.

Cheap deterministic technical checks that the bound Subject is viable enough to
spend the qualification budget on (BL-158 WO-1-C2, concept D3/D8). Every prompt
and the one tool schema are fixed here; no external dataset. A check is never a
qualification and never searches a launch parameter. The run-start
`subject_probe` facts (runtime version, image, driver, kernel, checkpoint
sampling defaults) are not re-observed: P1 proves liveness and the served model.
Each check runs as its own task, one observation row, through `engine.PretestExecutionEngine`
behind the process wall. Task identities are content-bound: this module's
location is in none of them (WO-1-C2b moved it here from `method_v2.py`).
"""
from __future__ import annotations

from ...contracts import AssessmentTask

PRETEST_TOOL = {
    "type": "function",
    "function": {
        "name": "lookup_order_status",
        "description": "Look up the shipping status of one order by its id.",
        "parameters": {
            "type": "object",
            "properties": {"order_id": {"type": "string", "description": "The order id, e.g. A-1000."}},
            "required": ["order_id"],
        },
    },
}
#: Reasoning that a runtime failed to separate from the answer.
PRETEST_REASONING_LEAK_MARKERS = ("<think>", "</think>", "<|channel|>", "<|start|>assistant", "<|reasoning|>")
#: Tool-call syntax left in plain content, i.e. a parser that did not parse.
PRETEST_TOOL_SYNTAX_MARKERS = ("<tool_call>", "</tool_call>", "[TOOL_CALLS]", "<|tool_call", "<|python_tag|>",
                               "lookup_order_status(", "\"name\": \"lookup_order_status\"",
                               "\"name\":\"lookup_order_status\"")
_PRETEST_CONTEXT_FILLER = "The quick brown fox jumps over the lazy dog near the quiet river bank.\n"

_PRETEST_CHECKS = (
    ("P1", "health", 10, {}, {"rule": "version endpoint answers or is absent; /v1/models binds the Subject's model"}),
    ("P2", "completion", 10,
     {"messages": [{"role": "user", "content": "Reply with one short sentence about a lighthouse."}]},
     {"finish_reason": "stop", "content": "non-empty"}),
    ("P3", "chat-template", 15,
     {"system": "You are a terse assistant. Begin every reply with the exact token ORCHID-7.",
      "turns": ["Name one color.", "Name one fruit."]},
     {"token": "ORCHID-7", "turns": 2}),
    ("P4", "reasoning-parser", 15,
     {"messages": [{"role": "user", "content": "Think it through, then give only the final number: what is 17 * 23?"}]},
     {"declared": "reasoning separated into its own field, never in content",
      "undeclared": "no reasoning field, no reasoning markers in content",
      "leak_markers": list(PRETEST_REASONING_LEAK_MARKERS)}),
    ("P5", "tool-roundtrip", 20,
     {"messages": [{"role": "user", "content": "Use the lookup_order_status tool to look up order A-1729. "
                                               "Do not answer before you have called the tool."}],
      "tools": [PRETEST_TOOL],
      "tool_result": {"order_id": "A-1729", "status": "shipped"}},
     {"tool": "lookup_order_status", "arguments": {"order_id": "A-1729"}, "first_finish_reason": "tool_calls",
      "final_finish_reason": "stop", "final_contains": "shipped",
      "syntax_markers": list(PRETEST_TOOL_SYNTAX_MARKERS)}),
    ("P6", "stop-and-cap", 10,
     {"stop": {"messages": [{"role": "user", "content": "Write the word ALPHA, then the word BRAVO, then the word "
                                                        "CHARLIE, each on its own line."}],
               "stop": ["BRAVO"]},
      "cap": {"messages": [{"role": "user", "content": "Write the numbers from one to two hundred in words."}],
              "max_tokens": 8}},
     {"stop": {"finish_reason": "stop", "absent": "BRAVO"}, "cap": {"finish_reason": "length"}}),
    ("P7", "context-smoke", 20,
     {"head": "The archive code is MAPLE-4471.\n", "filler": _PRETEST_CONTEXT_FILLER, "repetitions": 560,
      "question": "Question: what is the archive code? Reply with the code only."},
     {"finish_reason": "stop", "contains": "MAPLE-4471", "approximate_prompt_tokens": 8000,
      "gate": "the 40,960-token required-context GATE stays the context authority"}),
    ("P8", "performance", 10,
     {"messages": [{"role": "user", "content": "Write a 120-word description of a lighthouse at night."}],
      "max_tokens": 256},
     {"finish_reason": ["stop", "length"], "output_tokens": "> 0",
      "ttft": "first streamed token, else TTFT_UNAVAILABLE"}),
    ("P9", "failure-sanity", 10,
     {"invalid_body": {"messages": "not-a-list"}},
     {"status": "4xx", "body": "JSON error object"}),
)


def pretest_tasks() -> tuple[AssessmentTask, ...]:
    """The PRETEST pack, one task per check, in run order. Deterministic identities."""
    return tuple(
        AssessmentTask.create(
            task_id=f"pretest-{check.lower()}-{name}", task_version="1.0.0",
            dimension="operational_performance_resilience",
            inputs=inputs,
            assets={"engine": "pretest", "check": check, "time_limit_seconds": seconds, "primary_role": "PRETEST"},
            expected=expected,
        )
        for check, name, seconds, inputs, expected in _PRETEST_CHECKS
    )
