"""One shape for an assistant turn in the history."""

import ast
import copy
import inspect
import json
import textwrap
from unittest.mock import patch

import pytest

from os_organism.EC.workerbee.worker_loop import (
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


def _stop_with_calls(*calls, content="here is the answer"):
    """A "stop" that nevertheless carries tool calls -- the contradiction."""
    return _tool_call_response(
        *(calls or (_raw_call(),)), finish_reason="stop", content=content,
    )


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

    with patch("os_organism.EC.workerbee.worker_loop.run_preflight",
               return_value=_preflight_pass()), \
         patch("os_organism.EC.workerbee.worker_loop.execute_tool_call",
               return_value=exec_result or _exec_success()), \
         patch("os_organism.EC.workerbee.worker_loop.call_llm", side_effect=_call):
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

    # `expected` holds the provider id per call, or None where the loop must
    # substitute one. A substitute must exist (not empty, not null), be
    # distinct from every other id in the turn, and be the key the matching
    # tool message answers -- in order of issue.
    @pytest.mark.parametrize(
        ("calls", "expected"),
        [
            ([_raw_call(tc_id=_OMIT)], [None]),
            # `get("id", default)` returned the explicit null; `or` does not.
            ([_raw_call(tc_id=None)], [None]),
            ([_raw_call(tc_id="call_abc123")], ["call_abc123"]),
            ([_raw_call(name="access_list", tc_id=_OMIT),
              _raw_call(name="access_tree", tc_id=_OMIT),
              _raw_call(name="access_list", tc_id=_OMIT)],
             [None, None, None]),
            ([_raw_call(tc_id="call_real"), _raw_call(tc_id=_OMIT)],
             ["call_real", None]),
        ],
        ids=[
            "an_id_less_provider_call_still_pairs",
            "a_null_id_is_substituted_too",
            "a_provider_id_is_used_verbatim_on_both_sides",
            "several_id_less_calls_in_one_turn_stay_distinct_and_paired",
            "mixed_provider_and_substitute_ids_all_pair",
        ],
    )
    def test_an_id_less_provider_call_still_pairs(self, calls, expected):
        """Before AP-5 the id was invented after the assistant message had been
        appended: the assistant message carried no id while the tool message
        referenced a key that appeared nowhere else in the conversation."""
        _, snaps = _run([
            _tool_call_response(*calls),
            _llm_stop_response("done"),
        ])
        history = snaps[-1]

        call_ids = [c["id"] for c in _assistants(history)[0]["tool_calls"]]
        tool_ids = [m["tool_call_id"] for m in _tools(history)]
        assert all(call_ids)                            # none empty or null
        assert len(set(call_ids)) == len(expected)      # distinct
        assert call_ids == tool_ids                     # paired in order of issue
        for got, provider_id in zip(call_ids, expected, strict=True):
            if provider_id is not None:
                assert got == provider_id               # verbatim on both sides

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

    # Every entry is a function call by construction: `type` is ours to state,
    # not a provider key to echo, and a missing or null function object
    # degrades to the placeholder instead of raising.
    @pytest.mark.parametrize(
        "raw",
        [
            {},
            {"id": "x"},
            {"id": "x", "function": None},
            {"id": "x", "type": "something_else"},
        ],
        ids=[
            "every_entry_carries_id_name_and_arguments",
            "a_missing_function_object_does_not_raise",
            "a_null_function_object_does_not_raise",
            "type_is_stated_not_passed_through",
        ],
    )
    def test_every_entry_carries_id_name_and_arguments(self, raw):
        got = normalise_tool_calls([raw], turn=1, call_offset=0)[0]
        assert got["id"]
        assert got["type"] == "function"
        assert got["function"] == {"name": "unknown", "arguments": "{}"}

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

    @pytest.mark.parametrize(
        ("responses", "assistant_appended"),
        [
            ([_plain_response("still thinking", tool_calls=[_raw_call()]),
              _llm_stop_response("done")], True),
            # A "stop" carrying calls falls through to Case 4 as well.
            ([_stop_with_calls()], False),
        ],
        ids=[
            "unexecuted_calls_are_not_appended",
            "appends_no_assistant_call_entry",
        ],
    )
    def test_unexecuted_calls_are_not_appended(self, responses, assistant_appended):
        """They were never dispatched: an unanswered call in the history tells
        the next turn that work was started and abandoned, and leaves a
        tool_call_id no tool message will ever reference."""
        _, snaps = _run(responses)
        history = snaps[-1]
        assistants = _assistants(history)

        assert _tools(history) == []
        assert all("tool_calls" not in m for m in assistants)
        if assistant_appended:
            assert assistants

    @pytest.mark.parametrize(
        ("responses", "finish_reason_text"),
        [
            ([_plain_response("x", finish_reason="content_filter",
                              tool_calls=[_raw_call(), _raw_call()]),
              _llm_stop_response("done")], "content_filter"),
            ([_stop_with_calls(_raw_call(), _raw_call())], "'stop'"),
        ],
        ids=[
            "their_presence_is_logged_with_turn_and_finish_reason",
            "the_case4_warning_fires_carrying_stop",
        ],
    )
    def test_their_presence_is_logged_with_turn_and_finish_reason(
        self, caplog, responses, finish_reason_text
    ):
        with caplog.at_level("WARNING", logger="os_organism.EC.workerbee.worker_loop"):
            _run(responses)

        warnings = [m for m in caplog.messages if "unexecuted tool call" in m]
        assert len(warnings) == 1
        assert "Turn 1" in warnings[0]
        assert "2 unexecuted" in warnings[0]
        assert finish_reason_text in warnings[0]

    def test_no_warning_when_there_are_none(self, caplog):
        with caplog.at_level("WARNING", logger="os_organism.EC.workerbee.worker_loop"):
            _run([_plain_response("x"), _llm_stop_response("done")])
        assert not [m for m in caplog.messages if "unexecuted tool call" in m]

    @pytest.mark.parametrize(
        "responses",
        [
            [_plain_response("x", tool_calls=[_raw_call()]),
             _llm_stop_response("done")],
            # Case 2 never dispatched these calls and Case 4 does not either.
            [_stop_with_calls()],
        ],
        ids=["no_tool_call_was_executed", "executes_no_tool"],
    )
    def test_no_tool_call_was_executed(self, responses):
        result, _ = _run(responses)
        assert result.total_tool_calls == 0
        assert result.tool_call_log == []


# ============================================================================
# Degeneration accounting and abort ordering unchanged
# ============================================================================


class TestDegenerationUnchanged:

    @pytest.mark.parametrize(
        "content",
        ["\n", "hmm"],
        ids=[
            "both_calls_run_unconditionally_and_ahead_of_the_guard",
            "substantive_empty_turns_still_stagnate",
        ],
    )
    def test_both_calls_run_unconditionally_and_ahead_of_the_guard(self, content):
        """A whitespace-only turn is no longer appended, but it must still be
        recorded as an empty turn -- otherwise the predicate would silently buy
        the model extra turns before stagnation trips."""
        result, _ = _run([
            _plain_response(content),
            _plain_response(content),
            _plain_response(content),
        ])
        # max_empty_turns defaults to 2 -> stagnation on the second.
        assert result.termination == "stagnation"
        assert result.total_turns == 2


# ============================================================================
# finish_reason == "stop" with tool_calls — no false success (BL-077 AP-7.1)
#
# AP-5 pinned the old behaviour ("still FINAL_ANSWER, nothing executed") and
# said repairing it was not its business. AP-7.1 is that repair. The guard
# gained one conjunct -- `and not tool_calls` -- so the contradictory shape no
# longer reports a completed task; it falls through to Case 4, whose machinery
# for undispatched calls already existed and is exercised above.
# ============================================================================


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
# Structural: no positional matching
# ============================================================================


def _loop_ast() -> ast.Module:
    return ast.parse(textwrap.dedent(inspect.getsource(run_worker_task)))


def _nodes(tree, kind):
    return [n for n in ast.walk(tree) if isinstance(n, kind)]


class TestNoPositionalMatching:

    def test_structurally_no_subscript_of_a_call_list(self):
        subscripts = [
            n for n in _nodes(_loop_ast(), ast.Subscript)
            if isinstance(n.value, ast.Name)
            and n.value.id in {"tool_calls", "normalised_calls"}
        ]
        assert subscripts == []
