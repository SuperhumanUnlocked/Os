# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-077 AP-5 Assistant Message Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl077Ap5AssistantContract"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl077_ap5_assistant_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the BL-077 AP-5 assistant message contract: one shared normaliser
#   for both append sites, substitute tool-call ids formed before the assistant
#   message and reaching both messages, the guaranteed id/function.name/
#   function.arguments field set, structural absence of positional matching,
#   field-set symmetry between the two paths, Case 4 dropping unexecuted tool
#   calls with a WARNING, unchanged degeneration accounting and abort ordering,
#   and (BL-077 AP-7.1) finish_reason=="stop"-with-tool_calls no longer
#   reporting FINAL_ANSWER: it falls through to Case 4 and the loop continues.
# DocID: "s5-test-bl077-ap5-assistant-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
# DependsOn:
#   - "pip:pytest"
# ---

"""One shape for an assistant turn in the history (BL-077 AP-5)."""

import ast
import copy
import inspect
import json
import textwrap
from unittest.mock import patch

import pytest

from Gepetto.EC.workerbee.worker_loop import (
    assistant_history_message,
    has_substance,
    normalise_tool_calls,
    run_worker_task,
)

from .test_bl077_ap4a_ceiling import _request
from .test_worker_loop import _exec_success, _llm_stop_response, _preflight_pass


def _tool_call_response(*calls, finish_reason="tool_calls", content=""):
    """A provider response whose tool_calls are exactly `calls` (raw dicts)."""
    return {
        "choices": [{
            "message": {"content": content, "tool_calls": list(calls)},
            "finish_reason": finish_reason,
        }],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }


def _raw_call(name="access_list", args=None, tc_id="tc_provider_1", **extra):
    call = {"function": {"name": name, "arguments": json.dumps(args or {})}}
    if tc_id is not _OMIT:
        call["id"] = tc_id
    call.update(extra)
    return call


class _Omit:
    pass


_OMIT = _Omit()


def _plain_response(content, finish_reason="", tool_calls=None):
    """A Case 4 response: finish_reason outside the three handled values."""
    return {
        "choices": [{
            "message": {"content": content, "tool_calls": tool_calls or []},
            "finish_reason": finish_reason,
        }],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }


def _run(responses, *, exec_result=None, request=None):
    """Drive the loop and return (result, history_snapshots).

    The loop mutates one messages list in place, so a plain mock would show
    every call the *final* array. Each snapshot is deep-copied at call time.
    """
    snapshots: list[list[dict]] = []
    queue = list(responses)

    def _call(**kwargs):
        snapshots.append(copy.deepcopy(kwargs["messages"]))
        return queue.pop(0) if queue else _llm_stop_response("done")

    with patch("Gepetto.EC.workerbee.worker_loop.run_preflight",
               return_value=_preflight_pass()), \
         patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call",
               return_value=exec_result or _exec_success()), \
         patch("Gepetto.EC.workerbee.worker_loop.call_llm", side_effect=_call):
        result = run_worker_task(request or _request(), "http://s1", "http://v")
    return result, snapshots


def _assistants(history):
    return [m for m in history if m.get("role") == "assistant"]


def _tools(history):
    return [m for m in history if m.get("role") == "tool"]


# ============================================================================
# The substitute id reaches both messages (FACT 1/2 — the defect)
# ============================================================================


class TestSubstituteIdReachesBothMessages:

    def test_an_id_less_provider_call_still_pairs(self):
        """Before AP-5 the id was invented after the assistant message had been
        appended: the assistant message carried no id while the tool message
        referenced a key that appeared nowhere else in the conversation."""
        _, snaps = _run([
            _tool_call_response(_raw_call(tc_id=_OMIT)),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        assistant = _assistants(history)[0]
        tool = _tools(history)[0]
        assert assistant["tool_calls"][0]["id"] == tool["tool_call_id"]
        assert assistant["tool_calls"][0]["id"]  # and it is not empty

    def test_a_null_id_is_substituted_too(self):
        """`get("id", default)` returned the explicit null; `or` does not."""
        _, snaps = _run([
            _tool_call_response(_raw_call(tc_id=None)),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        assistant_id = _assistants(history)[0]["tool_calls"][0]["id"]
        assert assistant_id is not None
        assert assistant_id == _tools(history)[0]["tool_call_id"]

    def test_a_provider_id_is_used_verbatim_on_both_sides(self):
        _, snaps = _run([
            _tool_call_response(_raw_call(tc_id="call_abc123")),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        assert _assistants(history)[0]["tool_calls"][0]["id"] == "call_abc123"
        assert _tools(history)[0]["tool_call_id"] == "call_abc123"

    def test_several_id_less_calls_in_one_turn_stay_distinct_and_paired(self):
        """One turn may append several tool messages; each must answer its own
        call."""
        _, snaps = _run([
            _tool_call_response(
                _raw_call(name="access_list", tc_id=_OMIT),
                _raw_call(name="access_tree", tc_id=_OMIT),
                _raw_call(name="access_list", tc_id=_OMIT),
            ),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        call_ids = [c["id"] for c in _assistants(history)[0]["tool_calls"]]
        tool_ids = [m["tool_call_id"] for m in _tools(history)]
        assert len(set(call_ids)) == 3          # distinct
        assert call_ids == tool_ids             # and paired in order of issue

    def test_mixed_provider_and_substitute_ids_all_pair(self):
        _, snaps = _run([
            _tool_call_response(
                _raw_call(tc_id="call_real"),
                _raw_call(tc_id=_OMIT),
            ),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        call_ids = [c["id"] for c in _assistants(history)[0]["tool_calls"]]
        assert call_ids[0] == "call_real"
        assert call_ids[1] != "call_real"
        assert call_ids == [m["tool_call_id"] for m in _tools(history)]

    def test_substitute_ids_keep_the_established_numbering(self):
        """The value is the same one the executor derived before AP-5, so a
        trace read against an older run still lines up."""
        assert normalise_tool_calls(
            [{}, {}], turn=3, call_offset=7,
        ) == [
            {"id": "tc_3_7", "type": "function",
             "function": {"name": "unknown", "arguments": "{}"}},
            {"id": "tc_3_8", "type": "function",
             "function": {"name": "unknown", "arguments": "{}"}},
        ]


# ============================================================================
# The guaranteed field set
# ============================================================================


class TestNormalisedFieldSet:

    def test_every_entry_carries_id_name_and_arguments(self):
        got = normalise_tool_calls([{}], turn=1, call_offset=0)[0]
        assert got["id"]
        assert got["function"]["name"] == "unknown"
        assert got["function"]["arguments"] == "{}"

    def test_a_missing_function_object_does_not_raise(self):
        got = normalise_tool_calls([{"id": "x"}], turn=1, call_offset=0)[0]
        assert got["function"] == {"name": "unknown", "arguments": "{}"}

    def test_a_null_function_object_does_not_raise(self):
        got = normalise_tool_calls(
            [{"id": "x", "function": None}], turn=1, call_offset=0
        )[0]
        assert got["function"]["name"] == "unknown"

    def test_type_is_stated_not_passed_through(self):
        """Every entry here is a function call by construction; the request-side
        contract is ours to state, not a provider key to echo."""
        got = normalise_tool_calls(
            [{"id": "x", "type": "something_else"}], turn=1, call_offset=0
        )[0]
        assert got["type"] == "function"

    def test_unvalidated_provider_keys_are_not_admitted(self):
        """Symmetry, not preservation: the history is a request payload, and
        nothing validates that a volunteered response key is legal on the way
        back in."""
        got = normalise_tool_calls(
            [{"id": "x", "index": 0, "vendor_extra": {"a": 1}}],
            turn=1, call_offset=0,
        )[0]
        assert set(got) == {"id", "type", "function"}
        assert set(got["function"]) == {"name", "arguments"}


# ============================================================================
# Symmetry — one shape, both paths
# ============================================================================


class TestSymmetry:

    def test_both_paths_admit_the_same_field_set(self):
        _, tool_snaps = _run([
            _tool_call_response(_raw_call()),
            _llm_stop_response("done"),
        ])
        _, plain_snaps = _run([
            _plain_response("thinking out loud"),
            _llm_stop_response("done"),
        ])

        from_case1 = _assistants(tool_snaps[-1])[0]
        from_case4 = _assistants(plain_snaps[-1])[0]

        assert set(from_case1) == {"role", "content", "tool_calls"}
        assert set(from_case4) == {"role", "content"}
        # The difference is exactly the tool_calls key, nothing else.
        assert set(from_case1) - set(from_case4) == {"tool_calls"}

    def test_case_1_no_longer_carries_provider_residue(self):
        """The raw dict used to go straight into the history, re-sending every
        volunteered key on every subsequent turn."""
        response = _tool_call_response(_raw_call())
        response["choices"][0]["message"]["reasoning_content"] = "r" * 2128
        _, snaps = _run([response, _llm_stop_response("done")])

        assistant = _assistants(snaps[-1])[0]
        assert "reasoning_content" not in assistant
        assert set(assistant) == {"role", "content", "tool_calls"}

    def test_content_is_carried_verbatim_including_think_blocks(self):
        """A think block is content. AP-5 normalises shape, not reasoning."""
        block = "<think>step one</think>the answer"
        _, snaps = _run([_plain_response(block), _llm_stop_response("done")])
        assert _assistants(snaps[-1])[0]["content"] == block

    def test_tool_call_turn_carries_its_content_too(self):
        _, snaps = _run([
            _tool_call_response(_raw_call(), content="<think>plan</think>"),
            _llm_stop_response("done"),
        ])
        assert _assistants(snaps[-1])[0]["content"] == "<think>plan</think>"

    def test_empty_tool_calls_are_omitted_not_sent_as_a_list(self):
        assert "tool_calls" not in assistant_history_message("hi")
        assert "tool_calls" not in assistant_history_message("hi", [])


# ============================================================================
# The substance predicate
# ============================================================================


class TestSubstancePredicate:

    @pytest.mark.parametrize("content", ["", "   ", "\n", "\t\n  \r\n"])
    def test_whitespace_only_is_not_substance(self, content):
        assert has_substance(content) is False

    @pytest.mark.parametrize("content", [
        "answer", "  answer  ", "<think>only reasoning</think>", "0", "."
    ])
    def test_anything_visible_is_substance(self, content):
        assert has_substance(content) is True

    def test_a_lone_newline_is_no_longer_appended(self):
        """`if content:` admitted it: a message costing framing tokens and a
        degeneration slot while contributing nothing."""
        _, snaps = _run([_plain_response("\n"), _llm_stop_response("done")])
        assert _assistants(snaps[-1]) == []

    def test_a_think_block_alone_is_still_appended(self):
        """The predicate normalises whitespace; it does not filter reasoning."""
        _, snaps = _run([
            _plain_response("<think>reasoning</think>"),
            _llm_stop_response("done"),
        ])
        assert len(_assistants(snaps[-1])) == 1


# ============================================================================
# Case 4 — unexecuted tool calls
# ============================================================================


class TestCase4ToolCalls:

    def test_unexecuted_calls_are_not_appended(self):
        """They were never dispatched: an unanswered call in the history tells
        the next turn that work was started and abandoned."""
        _, snaps = _run([
            _plain_response("still thinking", tool_calls=[_raw_call()]),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        assert _tools(history) == []
        assert "tool_calls" not in _assistants(history)[0]

    def test_their_presence_is_logged_with_turn_and_finish_reason(self, caplog):
        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            _run([
                _plain_response("x", finish_reason="content_filter",
                                tool_calls=[_raw_call(), _raw_call()]),
                _llm_stop_response("done"),
            ])

        warnings = [m for m in caplog.messages if "unexecuted tool call" in m]
        assert len(warnings) == 1
        assert "Turn 1" in warnings[0]
        assert "2 unexecuted" in warnings[0]
        assert "content_filter" in warnings[0]

    def test_no_warning_when_there_are_none(self, caplog):
        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            _run([_plain_response("x"), _llm_stop_response("done")])
        assert not [m for m in caplog.messages if "unexecuted tool call" in m]

    def test_no_tool_call_was_executed(self):
        result, _ = _run([
            _plain_response("x", tool_calls=[_raw_call()]),
            _llm_stop_response("done"),
        ])
        assert result.total_tool_calls == 0
        assert result.tool_call_log == []


# ============================================================================
# Degeneration accounting and abort ordering unchanged
# ============================================================================


class TestDegenerationUnchanged:

    def test_both_calls_run_unconditionally_and_ahead_of_the_guard(self):
        """A whitespace-only turn is no longer appended, but it must still be
        recorded as an empty turn -- otherwise the predicate would silently buy
        the model extra turns before stagnation trips."""
        result, _ = _run([
            _plain_response("\n"),
            _plain_response("\n"),
            _plain_response("\n"),
        ])
        # max_empty_turns defaults to 2 -> stagnation on the second.
        assert result.termination == "stagnation"
        assert result.total_turns == 2

    def test_substantive_empty_turns_still_stagnate(self):
        result, _ = _run([
            _plain_response("hmm"),
            _plain_response("hmm"),
            _plain_response("hmm"),
        ])
        assert result.termination == "stagnation"
        assert result.total_turns == 2

    def test_the_ordering_is_structural(self):
        """record_empty_turn and check both precede the append guard in the
        Case 4 branch, unconditionally."""
        tree = _loop_ast()
        case4 = _case4_branch(tree)
        body = [ast.unparse(n) for n in case4.body]

        assert body[0] == "degeneration.record_empty_turn()"
        assert body[1] == "stag = degeneration.check()"
        # ...and neither sits inside a condition.
        assert not isinstance(case4.body[0], ast.If)
        assert not isinstance(case4.body[1], ast.If)
        # The append guard comes after both.
        guards = [i for i, n in enumerate(case4.body)
                  if isinstance(n, ast.If) and "has_substance" in ast.unparse(n.test)]
        assert guards and guards[0] > 1


# ============================================================================
# finish_reason == "stop" with tool_calls — no false success (BL-077 AP-7.1)
#
# AP-5 pinned the old behaviour ("still FINAL_ANSWER, nothing executed") and
# said repairing it was not its business. AP-7.1 is that repair. The guard
# gained one conjunct -- `and not tool_calls` -- so the contradictory shape no
# longer reports a completed task; it falls through to Case 4, whose machinery
# for undispatched calls already existed and is exercised above.
# ============================================================================


def _stop_with_calls(*calls, content="here is the answer"):
    """A "stop" that nevertheless carries tool calls -- the contradiction."""
    return _tool_call_response(
        *(calls or (_raw_call(),)), finish_reason="stop", content=content,
    )


class TestStopWithToolCallsIsNotAFinalAnswer:

    def test_the_contradictory_turn_is_never_published_as_the_answer(self):
        """The core correction: a "stop" carrying undispatched calls must not
        announce a completed task. Reporting FINAL_ANSWER there would publish a
        final answer while silently discarding the work the model asked for.

        The assertion is on the *turn*, not the run: falling through to Case 4
        is a continuation, so a later turn may still answer legitimately (see
        test_the_loop_continues_rather_than_terminating). What must never
        happen is turn 1's content becoming the final answer."""
        result, _ = _run([_stop_with_calls()])

        assert result.final_answer != "here is the answer"
        assert result.total_turns > 1

    def test_executes_no_tool(self):
        """Case 2 never dispatched these calls and Case 4 does not either."""
        result, _ = _run([_stop_with_calls()])

        assert result.total_tool_calls == 0
        assert result.tool_call_log == []

    def test_appends_no_assistant_call_entry(self):
        """An unanswered call in the history would leave a tool_call_id no tool
        message will ever reference."""
        _, snaps = _run([_stop_with_calls()])
        history = snaps[-1]

        assert _tools(history) == []
        assert all("tool_calls" not in m for m in _assistants(history))

    def test_the_case4_warning_fires_carrying_stop(self, caplog):
        """The arrival is said out loud, and the log names the finish_reason
        that produced it -- now legitimately 'stop'."""
        with caplog.at_level("WARNING", logger="Gepetto.EC.workerbee.worker_loop"):
            _run([_stop_with_calls(_raw_call(), _raw_call())])

        warnings = [m for m in caplog.messages if "unexecuted tool call" in m]
        assert len(warnings) == 1
        assert "Turn 1" in warnings[0]
        assert "2 unexecuted" in warnings[0]
        assert "'stop'" in warnings[0]

    def test_the_loop_continues_rather_than_terminating(self):
        """Case 4 is a continuation, not an exit: the next turn is reached and
        gets to answer. Proven by the turn count and by a second call arriving
        at the LLM -- one snapshot per call, so two snapshots means turn 2 ran."""
        result, snaps = _run([
            _stop_with_calls(),
            _llm_stop_response("the real answer"),
        ])

        assert len(snaps) == 2
        assert result.total_turns == 2
        assert result.termination == "final_answer"
        assert result.final_answer == "the real answer"

    def test_ordinary_stop_without_tool_calls_is_untouched(self):
        """The guard must not disturb the overwhelmingly common shape: a stop
        with `tool_calls: []` is still a final answer on turn 1."""
        result, _ = _run([_llm_stop_response("done")])

        assert result.termination == "final_answer"
        assert result.final_answer == "done"
        assert result.total_turns == 1


# ============================================================================
# Structural: one shared normaliser, no positional matching
# ============================================================================


def _loop_ast() -> ast.Module:
    return ast.parse(textwrap.dedent(inspect.getsource(run_worker_task)))


def _loop_source_without_comments() -> str:
    """ast.unparse drops comments and docstring formatting, so what remains is
    code only -- no comment can satisfy or defeat these assertions."""
    return ast.unparse(_loop_ast())


def _nodes(tree, kind):
    return [n for n in ast.walk(tree) if isinstance(n, kind)]


def _case4_branch(tree) -> ast.If:
    """The Case 1 If whose orelse chain ends in the Case 4 else block."""
    top = [
        n for n in _nodes(tree, ast.If)
        if ast.unparse(n.test) == "finish_reason == 'tool_calls' and tool_calls"
    ]
    assert len(top) == 1
    node = top[0]
    while node.orelse and len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
        node = node.orelse[0]
    assert node.orelse, "Case 4 else block not found"
    return _Block(node.orelse)


class _Block:
    """A bare statement list presented as something with `.body`."""

    def __init__(self, body):
        self.body = body

    def _walk(self):
        for stmt in self.body:
            yield from ast.walk(stmt)


class TestOneSharedNormaliser:

    def test_both_append_sites_call_the_shared_builder(self):
        src = _loop_source_without_comments()
        assert src.count("assistant_history_message(") == 2

    def test_no_branch_reconstructs_an_assistant_message(self):
        """The rebuilt literal at the empty-turn site is gone, and the raw
        provider dict is no longer appended either."""
        src = _loop_source_without_comments()
        assert "{'role': 'assistant'" not in src
        assert '{"role": "assistant"' not in src
        assert "messages.append(message)" not in src

    def test_ids_are_formed_before_the_assistant_message_is_appended(self):
        """Ordering is the whole defect. Assert it on the statement sequence,
        not on a comment claiming it."""
        src = _loop_source_without_comments()
        normalise_at = src.index("normalise_tool_calls(")
        append_at = src.index("messages.append(assistant_history_message(content, normalised_calls))")
        assert normalise_at < append_at


class TestNoPositionalMatching:

    def test_the_loop_never_subscripts_a_tool_call_list(self):
        src = _loop_source_without_comments()
        for forbidden in ("tool_calls[", "normalised_calls["):
            assert forbidden not in src

    def test_the_loop_never_zips_or_enumerates(self):
        """Pairing is by id, read off each dict -- never by position."""
        src = _loop_source_without_comments()
        assert "zip(" not in src
        assert "enumerate(" not in src

    def test_structurally_no_subscript_of_a_call_list(self):
        subscripts = [
            n for n in _nodes(_loop_ast(), ast.Subscript)
            if isinstance(n.value, ast.Name)
            and n.value.id in {"tool_calls", "normalised_calls"}
        ]
        assert subscripts == []

    def test_the_tool_id_is_read_off_the_call_not_computed_at_the_site(self):
        src = _loop_source_without_comments()
        assert "tc_id = tc['id']" in src
        # The old late-substitution form is gone.
        assert "tc.get('id'," not in src
        assert 'f"tc_{turn}_{total_tool_calls}"' not in src
        assert "f'tc_{turn}_{total_tool_calls}'" not in src
