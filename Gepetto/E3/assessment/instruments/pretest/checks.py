"""The PRETEST pack P1-P9: fixed, private, repo-owned task definitions.

P5 is two checks since BL-158 WO-2-C (F158-44): P5a, the bare round trip
(parser presence: one tool, no system message), and P5b, one request in the
assessment's own tool regime (Worker system prompt and user turn, full tool set
with Inspect's strict schema rewrite, one history turn).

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
    # P5a: parser presence -- one tool, no system message (the template's default tool prompt).
    # 15 s, not P5's 20 s (WO-2-C); P5b 30 s; the stage is 180 s (PL ruling DP13).
    ("P5a", "tool-roundtrip", 15,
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


#: P5b's task: the next step after a listing that is already in the history.
_P5B_TASK = "Read README.md in the workspace root and report its first line."
#: P5b's one history turn: the Worker's own listing call and a fixed File Service listing.
_P5B_LISTING = ('{"directories":[{"name":"dispatch","path":"dispatch"},{"name":"tests","path":"tests"}],'
                '"files":[{"name":"README.md","path":"README.md","size":512,"type":"file"},'
                '{"name":"pyproject.toml","path":"pyproject.toml","size":256,"type":"file"}]}')


def inspect_wire_tools(tools: list) -> list[dict]:
    """`tools` exactly as Inspect's vLLM provider sends them (`OpenAICompatibleAPI.tools_to_openai`).

    The `ToolParams` dump without the extended validation fields
    (`minimum`, `maximum`, `minLength`, ...), then `strict: true`: the schema
    rewrite every assessment tool request carries.
    """
    import json

    from inspect_ai.model._openai import openai_chat_tools
    from inspect_ai.tool import ToolInfo, ToolParams
    from inspect_ai.util._json import JSON_SCHEMA_EXTENDED_FIELDS

    infos = [ToolInfo(name=tool["function"]["name"], description=tool["function"]["description"],
                      parameters=ToolParams.model_validate(tool["function"]["parameters"])) for tool in tools]
    wire = json.loads(json.dumps(openai_chat_tools(infos, exclude=JSON_SCHEMA_EXTENDED_FIELDS)))
    for tool in wire:
        tool["function"]["strict"] = True
    return wire


def _p5b_check() -> tuple:
    """P5b: the assessment's own tool regime (BL-158 WO-2-C, F158-44).

    The production Worker system prompt and user turn (`inventory.worker_request_messages`),
    the full Worker tool set with Inspect's strict schema rewrite and one history
    turn (a parsed `access_list` call and its result). PASS needs a parsed
    `tool_calls` object; a call written as text is the regime's failure, not the parser's absence.
    """
    import json

    from ...inventory import method_v2_envelope, worker_request_messages

    envelope = method_v2_envelope()
    names = [tool["function"]["name"] for tool in envelope["tools"]]
    history = [{"role": "assistant", "content": None,
                "tool_calls": [{"id": "call_pretest_list", "type": "function",
                                "function": {"name": "access_list", "arguments": json.dumps({"path": "."})}}]},
               {"role": "tool", "tool_call_id": "call_pretest_list", "content": _P5B_LISTING}]
    markers = [*PRETEST_TOOL_SYNTAX_MARKERS[:5],
               *(form.format(name) for name in names for form in ("{}(", '"name": "{}"', '"name":"{}"'))]
    return ("P5b", "tool-call-worker", 30,
            {"messages": worker_request_messages(envelope, _P5B_TASK) + history,
             "tools": inspect_wire_tools(envelope["tools"])},
            {"tools": names, "first_finish_reason": "tool_calls", "syntax_markers": markers,
             "expected_call": {"tool": "access_read", "arguments": {"path": "README.md"}}})


def pretest_tasks() -> tuple[AssessmentTask, ...]:
    """The PRETEST pack, one task per check, in run order. Deterministic identities."""
    checks = list(_PRETEST_CHECKS)
    checks.insert(next(i for i, check in enumerate(checks) if check[0] == "P5a") + 1, _p5b_check())
    return tuple(
        AssessmentTask.create(
            task_id=f"pretest-{check.lower()}-{name}", task_version="1.0.0",
            dimension="operational_performance_resilience",
            inputs=inputs,
            assets={"engine": "pretest", "check": check, "time_limit_seconds": seconds, "primary_role": "PRETEST"},
            expected=expected,
        )
        for check, name, seconds, inputs, expected in checks
    )
