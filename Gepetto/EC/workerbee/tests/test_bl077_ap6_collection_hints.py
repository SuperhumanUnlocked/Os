# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-result projection registry and reduction guidance"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl077Ap6CollectionHints"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl077_ap6_collection_hints.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Tests for the one projection registry (BL-128 AP-3, superseding the BL-077
#   AP-6 Pattern-A/Pattern-B split): membership is the key set; guidance is
#   built from the producer's reduction events and the Worker's own; every
#   entry advises only parameters its
#   tool exposes, in Catalog range (the AP-1 search ceiling kept); the budget
#   counts tool data only; and the model sees guidance, never `reduction`.
# DocID: "s5-test-bl077-ap6-hints-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResultProjection"
# DependsOn:
#   - "pip:pytest"
# ---

"""The Worker projection registry and its event-driven guidance (BL-128 AP-3)."""

import json
import re

import pytest

from Gepetto.EC.workerbee.tool_result_projection import (
    _MAX_DEPTH_CEILING,
    _MAX_RESULTS_CEILING,
    PROJECTED_TOOLS,
    envelope_to_result,
    llm_tool_content,
    success_envelope_from_200,
)

BUDGET = 12000


def _ev(reason, unit=None, limit=None, delivered=None, available=None, stage="tool"):
    event = {"stage": stage, "reason": reason}
    for key, value in (("unit", unit), ("limit", limit),
                       ("delivered", delivered), ("available", available)):
        if value is not None:
            event[key] = value
    return event


def _with(body, *events):
    """A producer body carrying `events` as its reduction."""
    body = dict(body)
    if events:
        body["reduction"] = {"events": list(events)}
    return body


def _search(n=50, limit=None):
    return {"path": ".", "query": "def ", "matches": [], "match_count": n,
            "files_searched": 12, "files_skipped": 0}


def _tree(entry_count=500, max_depth=5):
    return {"path": ".", "tree": [], "entry_count": entry_count,
            "max_depth": max_depth, "max_entries": 500}


def _find(n=100, scanned=4210):
    return {"path": ".", "pattern": "*.py", "type": "file", "matches": [],
            "match_count": n, "scanned_entries": scanned}


def _list(returned=200, total=1875):
    return {"path": ".", "files": [], "directories": [],
            "total_items": total, "returned_items": returned}


def _read(content="line one\nline two\n", lines=2, total=42):
    return {"content": content, "lines_returned": lines, "total_lines": total}


def _project(body, tool, budget=BUDGET):
    return success_envelope_from_200(json.dumps(body), tool, "toolcall-0001", budget)


def _hint(body, tool, budget=BUDGET):
    return _project(body, tool, budget).continuation_hint


def _model_sees(body, tool, budget=BUDGET):
    return llm_tool_content(envelope_to_result(_project(body, tool, budget)))


# ============================================================================
# D3 -- one registry; membership is the key set
# ============================================================================


class TestRegistry:

    def test_membership_is_exactly_the_nine_read_tools(self):
        assert PROJECTED_TOOLS == frozenset({
            "access_read", "access_read_preview", "access_read_tail",
            "access_read_range", "access_read_multi", "access_list",
            "access_search_content", "access_tree", "access_find",
        })

    @pytest.mark.parametrize("tool", ["access_stat", "no_such_tool"])
    def test_a_tool_outside_the_registry_gets_no_guidance_and_its_body_untouched(self, tool):
        body = _with(_list(), _ev("entry_limit", "entries", 200, 200, 1875))
        env = _project(body, tool)
        assert env.continuation_hint is None
        assert json.loads(env.data) == body

    @pytest.mark.parametrize("reduction", [
        {"events": [{"stage": "tool", "reason": "cut"}]},
        {"events": [{"stage": "tool"}]},
        {"events": "result_limit"},
        ["not", "an", "object"],
    ])
    def test_a_malformed_chain_is_not_read_in_part(self, reduction):
        body = dict(_search(), reduction=reduction)
        assert _hint(body, "access_search_content") is None


# ============================================================================
# D4 -- one guidance test per entry, reduced and not reduced
# ============================================================================


class TestGuidancePerEntry:

    def test_list(self):
        body = _with(_list(), _ev("entry_limit", "entries", 200, 200, 1875))
        assert _hint(body, "access_list") == (
            "Showing 200 of 1875 entries; the listing was capped. List a "
            "subdirectory to see the rest."
        )

    def test_search_below_the_max_results_ceiling(self):
        body = _with(_search(50), _ev("result_limit", "matches", 50, 50))
        assert _hint(body, "access_search_content") == (
            "Showing 50 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest."
        )

    def test_search_at_the_max_results_ceiling(self):
        """AP-1 kept: the event's limit is the effective max_results."""
        ceiling = _MAX_RESULTS_CEILING
        body = _with(_search(ceiling),
                     _ev("result_limit", "matches", ceiling, ceiling))
        hint = _hint(body, "access_search_content")
        assert hint == (
            f"Showing {ceiling} matches; the result cap was reached and more "
            "exist, and max_results is already at its maximum. Narrow path, "
            "file_pattern, or query to see the rest."
        )
        assert "raise" not in hint.lower()

    def test_tree_entry_limit(self):
        body = _with(_tree(), _ev("entry_limit", "entries", 500, 500))
        assert _hint(body, "access_tree") == (
            "Tree truncated at 500 entries (entry limit 500). Lower max_depth, "
            "or run access_tree on a subdirectory, to see a complete view."
        )

    def test_tree_entry_limit_at_the_depth_floor_does_not_advise_lowering(self):
        body = _with(_tree(max_depth=0), _ev("entry_limit", "entries", 500, 500))
        hint = _hint(body, "access_tree")
        assert "Lower max_depth" not in hint
        assert "subdirectory" in hint

    def test_tree_depth_limit_below_the_ceiling(self):
        body = _with(_tree(max_depth=2), _ev("depth_limit", "depth", 2))
        assert _hint(body, "access_tree") == (
            "Directories at depth limit 2 have contents that were not listed. "
            "Raise max_depth, or run access_tree on a subdirectory, to see "
            "deeper levels."
        )

    def test_tree_depth_limit_at_the_ceiling(self):
        top = _MAX_DEPTH_CEILING
        body = _with(_tree(max_depth=top), _ev("depth_limit", "depth", top))
        hint = _hint(body, "access_tree")
        assert "Raise max_depth" not in hint
        assert "already at its maximum" in hint

    def test_tree_never_advises_a_parameter_it_does_not_expose(self):
        body = _with(_tree(), _ev("entry_limit", "entries", 500, 500))
        assert "max_entries" not in _hint(body, "access_tree")

    def test_find_result_limit(self):
        body = _with(_find(50), _ev("result_limit", "matches", 50, 50))
        assert _hint(body, "access_find") == (
            "Find stopped at 50 matches (result limit). Raise max_results, or "
            "narrow path or pattern, to see the rest."
        )

    def test_find_result_limit_at_the_ceiling(self):
        ceiling = _MAX_RESULTS_CEILING
        body = _with(_find(ceiling), _ev("result_limit", "matches", ceiling, ceiling))
        hint = _hint(body, "access_find")
        assert "Raise max_results" not in hint
        assert "already at its maximum" in hint

    def test_find_scan_ceiling(self):
        body = _with(_find(3), _ev("scan_ceiling", "entries", 1000, 1000))
        assert _hint(body, "access_find") == (
            "Find stopped after scanning 1000 entries (scan ceiling). Narrow "
            "path so fewer entries must be scanned."
        )

    def test_find_depth_limit_is_a_fact_not_a_parameter(self):
        body = _with(_find(3), _ev("depth_limit", "depth", 10))
        hint = _hint(body, "access_find")
        assert hint == (
            "Directories below depth 10 were not searched; that depth limit is "
            "fixed. Run access_find on a subdirectory to search below it."
        )
        assert "max_depth" not in hint

    def test_preview_line_window_names_the_next_line(self):
        body = _with(_read(lines=80, total=410),
                     _ev("line_window", "lines", 80, 80, 410))
        assert _hint(body, "access_read_preview") == (
            "Showing the first 80 of 410 lines. Continue with access_read_range "
            "from line 81."
        )

    def test_tail_line_window_names_what_precedes(self):
        body = _with(_read(lines=20, total=32),
                     _ev("line_window", "lines", 20, 20, 32))
        assert _hint(body, "access_read_tail") == (
            "Showing the last 20 of 32 lines. Lines 1-12 precede them; read them "
            "with access_read_range."
        )

    def test_range_line_window_invents_no_offset(self):
        """The body does not carry the requested start, so no line number is
        named -- the model knows what it asked for."""
        body = _with(_read(lines=4, total=100),
                     _ev("line_window", "lines", 4, 4, 10))
        assert _hint(body, "access_read_range") == (
            "The line limit returned 4 of the 10 existing lines in the requested "
            "range. Request the remaining lines with another access_read_range "
            "call."
        )

    def test_whole_read_byte_limit_points_at_the_bounded_tools(self):
        body = _with(_read(), _ev("byte_limit", "bytes", 10, 10, 40))
        assert _hint(body, "access_read") == (
            "Content was cut at the byte limit (10 of 40 bytes kept). Use "
            "access_read_range or access_read_preview to read a bounded section."
        )

    @pytest.mark.parametrize("tool,body", [
        ("access_read", _read()),
        ("access_read_preview", _read()),
        ("access_read_tail", _read()),
        ("access_read_range", _read()),
        ("access_list", _list(returned=3, total=3)),
        ("access_search_content", _search(3)),
        ("access_tree", _tree(3)),
        ("access_find", _find(3)),
    ])
    def test_an_unreduced_result_gets_no_guidance(self, tool, body):
        """A complete answer is not decorated with a caveat."""
        assert _hint(body, tool) is None


# ============================================================================
# D4 -- the whole chain decides, never the last event
# ============================================================================


class TestWholeChain:

    def test_tree_entry_and_depth_together_point_only_at_a_subdirectory(self):
        """Raising max_depth would spend the already-met entry cap sooner, and
        lowering it would hide the depth that was cut -- so neither is advised."""
        body = _with(_tree(), _ev("depth_limit", "depth", 5),
                     _ev("entry_limit", "entries", 500, 500))
        hint = _hint(body, "access_tree")
        assert hint == (
            "Directories at depth limit 5 have contents that were not listed. "
            "Tree truncated at 500 entries (entry limit 500). Run access_tree "
            "on a subdirectory to see a complete view."
        )

    def test_find_states_every_cut_in_order(self):
        body = _with(_find(), _ev("depth_limit", "depth", 10),
                     _ev("result_limit", "matches", 100, 100))
        hint = _hint(body, "access_find")
        assert hint.index("not searched") < hint.index("result limit")

    def test_preview_line_and_byte_cut_gives_no_offset(self):
        """The byte cap ended the text inside the window, so 'from line 81'
        would point past what the model saw."""
        body = _with(_read(lines=80, total=410),
                     _ev("line_window", "lines", 80, 80, 410),
                     _ev("byte_limit", "bytes", 20, 20, 900))
        hint = _hint(body, "access_read_preview")
        assert hint == (
            "Showing the first 80 of 410 lines. Content was cut at the byte "
            "limit (20 of 900 bytes kept). Read a smaller line range with "
            "access_read_range to see the rest."
        )

    def test_tool_and_worker_event_on_a_read(self):
        body = _with(_read(content="x" * 1000, lines=80, total=410),
                     _ev("line_window", "lines", 80, 80, 410))
        env = _project(body, "access_read_preview", budget=600)
        assert [e["stage"] for e in env.reduction_events] == ["tool", "worker"]
        assert env.reduction_events[1] == _ev(
            "worker_char_budget", "chars", 600, 600, 1000, stage="worker",
        )
        # BL-128 AP-5: returned and visible in one sentence (live AP-X-2 case 9
        # read "Showing the first ..." while far fewer lines were visible). The
        # content has no line break, so no line is fully visible: no offset.
        assert env.continuation_hint == (
            "Returned the first 80 of 410 lines; only 600 of 1000 chars are "
            "shown. Read a smaller line range with access_read_range to see the "
            "rest."
        )

    def test_tool_and_worker_event_on_a_collection(self):
        """Presentation never implies the tool's count equals what is shown."""
        body = _with(dict(_search(40), matches=[{"path": f"m{i}.py", "line": "x" * 80}
                                                for i in range(40)]),
                     _ev("result_limit", "matches", 40, 40))
        env = _project(body, "access_search_content", budget=1500)
        visible = len(json.loads(env.data)["matches"])
        assert 0 < visible < 40
        assert [e["reason"] for e in env.reduction_events] == [
            "result_limit", "worker_structural_budget",
        ]
        assert env.continuation_hint == (
            "Returned 40 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest. "
            f"Only {visible} of the 40 returned matches fit the result limit and "
            "are shown."
        )

    def test_a_worker_cut_of_an_unreduced_collection_is_still_stated(self):
        body = dict(_list(returned=300, total=300),
                    files=[{"name": f"f{i}.py", "size": i} for i in range(300)])
        env = _project(body, "access_list", budget=1500)
        visible = len(json.loads(env.data)["files"])
        assert env.continuation_hint == (
            f"Only {visible} of the 300 returned entries fit the result limit "
            "and are shown."
        )


# ============================================================================
# D6 -- the budget counts tool data only
# ============================================================================


class TestBudget:

    def test_reduction_metadata_is_not_counted_against_the_budget(self):
        """Tool data just under budget stays whole even though the body with
        its reduction object would not fit."""
        base = dict(_search(1), matches=["m" * 100])
        base_len = len(json.dumps(base))
        events = [_ev("result_limit", "matches", 1, 1)] * 20
        body = dict(base, reduction={"events": events})
        assert len(json.dumps(body)) > base_len + 200
        env = _project(body, "access_search_content", budget=base_len + 10)
        assert env.processing_stage == "raw"
        assert env.original_chars == base_len
        assert [e["stage"] for e in env.reduction_events] == ["tool"] * 20

    def test_no_worker_event_without_a_real_removal(self):
        """Scalars alone over budget: nothing can be removed, so nothing was
        cut -- the body is handed over whole, with no Worker event."""
        body = dict(_list(returned=0, total=0), note="z" * 500)
        env = _project(body, "access_list", budget=100)
        assert env.processing_stage == "raw"
        assert env.reduction_events is None
        assert env.continuation_hint is None

    def test_a_worker_event_follows_the_tool_events(self):
        body = _with(dict(_search(40), matches=["m" * 100] * 40),
                     _ev("result_limit", "matches", 40, 40))
        env = _project(body, "access_search_content", budget=1000)
        head, tail = env.reduction_events
        assert head == _ev("result_limit", "matches", 40, 40)
        assert tail["stage"] == "worker"
        assert tail["reason"] == "worker_structural_budget"
        assert tail["limit"] == 1000
        assert tail["delivered"] == len(env.data)


# ============================================================================
# The model sees guidance, never `reduction`
# ============================================================================


_REDUCED = [
    ("access_read", _with(_read(), _ev("byte_limit", "bytes", 10, 10, 40))),
    ("access_read_preview", _with(_read(), _ev("line_window", "lines", 2, 2, 42))),
    ("access_read_tail", _with(_read(), _ev("line_window", "lines", 2, 2, 42))),
    ("access_read_range", _with(_read(), _ev("line_window", "lines", 2, 2, 9))),
    ("access_list", _with(_list(), _ev("entry_limit", "entries", 200, 200, 1875))),
    ("access_search_content", _with(_search(), _ev("result_limit", "matches", 50, 50))),
    ("access_tree", _with(_tree(), _ev("entry_limit", "entries", 500, 500))),
    ("access_find", _with(_find(), _ev("result_limit", "matches", 100, 100))),
]


class TestModelView:

    @pytest.mark.parametrize("tool,body", _REDUCED)
    def test_reduction_is_consumed_not_forwarded(self, tool, body):
        seen = _model_sees(body, tool)
        assert "reduction" not in seen
        assert "reduction" not in seen["data"]
        assert seen["continuation_hint"]

    @pytest.mark.parametrize("tool,body", _REDUCED[:4])
    def test_read_keys_are_unchanged(self, tool, body):
        seen = _model_sees(body, tool)
        assert seen["line_truncated"] is True
        assert seen["content_char_truncated"] is False
        assert seen["data"] == body["content"]

    def test_a_structural_cut_keeps_its_model_keys(self):
        body = _with(dict(_search(40), matches=["m" * 100] * 40),
                     _ev("result_limit", "matches", 40, 40))
        seen = _model_sees(body, "access_search_content", budget=1000)
        assert seen["raw_truncated"] is True
        assert seen["notice"].startswith("Result incomplete:")
        assert "reduction" not in seen["data"]

    def test_guidance_reaches_the_model_for_collections(self):
        """The defect this closes: a collection's hint used to be built on the
        envelope and dropped by envelope_to_result, so it never arrived."""
        tool, body = _REDUCED[5]
        assert _model_sees(body, tool)["continuation_hint"] == _hint(body, tool)


# ============================================================================
# access_read_multi -- per-entry chains, one aggregate line
# ============================================================================


def _multi(*entries):
    return {"status": "success", "results": list(entries),
            "total_requested": len(entries), "total_success": len(entries)}


def _entry(path, *events, content="text\n"):
    item = {"status": "success", "path": path, "content": content,
            "lines_returned": 1, "total_lines": 1}
    return _with(item, *events)


class TestReadMulti:

    def test_reduced_entries_are_named_once_with_the_strategy(self):
        body = _multi(
            _entry("a.txt", _ev("line_window", "lines", 80, 80, 410)),
            _entry("b.txt"),
            _entry("c.log", _ev("byte_limit", "bytes", 20, 20, 900)),
        )
        seen = _model_sees(body, "access_read_multi")
        assert seen["continuation_hint"] == (
            "Partly read: a.txt (80 of 410 lines); c.log (cut at the byte "
            "limit). Read the rest of each with access_read_range or "
            "access_read_preview."
        )

    def test_every_entry_reduction_is_consumed_not_forwarded(self):
        body = _multi(_entry("a.txt", _ev("line_window", "lines", 2, 2, 9)),
                      _entry("b.txt"))
        seen = _model_sees(body, "access_read_multi")
        assert "reduction" not in seen
        results = json.loads(seen["data"])["results"]
        assert all("reduction" not in item for item in results)
        assert [item["path"] for item in results] == ["a.txt", "b.txt"]

    def test_an_unreduced_batch_is_forwarded_byte_for_byte(self):
        body = _multi(_entry("a.txt"), _entry("b.txt"))
        seen = _model_sees(body, "access_read_multi")
        assert "continuation_hint" not in seen
        assert seen["data"] == json.dumps(body)

    def test_entry_chains_then_the_worker_cut(self):
        body = _multi(*[_entry(f"f{i}.txt", _ev("line_window", "lines", 1, 1, 5),
                               content="x" * 200) for i in range(20)])
        env = _project(body, "access_read_multi", budget=1500)
        reasons = [e["reason"] for e in env.reduction_events]
        assert reasons == ["line_window"] * 20 + ["worker_structural_budget"]
        visible = len(json.loads(env.data)["results"])
        assert env.continuation_hint.endswith(
            f"Only {visible} of the 20 returned files fit the result limit and "
            "are shown."
        )

    def test_the_aggregate_line_is_bounded(self):
        """Guidance is outside the tool-data budget, so it may not grow with
        the batch: five paths are named, the rest are counted."""
        body = _multi(*[_entry(f"dir/file_{i:02d}.txt",
                               _ev("line_window", "lines", 1, 1, 5))
                        for i in range(50)])
        hint = _model_sees(body, "access_read_multi")["continuation_hint"]
        assert "file_04.txt" in hint
        assert "file_05.txt" not in hint
        assert "and 45 more files" in hint

    def test_an_entry_the_worker_dropped_is_marked_not_shown(self):
        """A named entry whose result did not survive the budget must not read
        as partly VISIBLE: its returned count is marked as not shown."""
        body = _multi(*[_entry(f"f{i}.txt", _ev("line_window", "lines", 1, 1, 5),
                               content="x" * 200) for i in range(5)])
        env = _project(body, "access_read_multi", budget=800)
        kept = {r["path"] for r in json.loads(env.data)["results"]}
        assert 0 < len(kept) < 5
        hint = llm_tool_content(envelope_to_result(env))["continuation_hint"]
        for i in range(5):
            label = "1 of 5 lines" if f"f{i}.txt" in kept else "1 of 5 lines, returned but not shown"
            assert f"f{i}.txt ({label})" in hint


# ============================================================================
# BL-128 AP-5 (D6) -- a Worker cut after a tool reduction: returned AND visible
# ============================================================================


def _numbered(n, width=40, start=1):
    """n file lines, each ending in '\\n', numbered from `start`."""
    return "".join(f"line {i:04d} {'w' * width}\n" for i in range(start, start + n))


def _last_full_line(content, budget, first=1):
    """Independent oracle: the last line whose text is complete in the prefix."""
    shown = content[:budget]
    complete = shown.count("\n") + (1 if content[budget] == "\n" else 0)
    return first + complete - 1


class TestChainAwareReadGuidance:
    """MUST 1: after a worker_char_budget event the read guidance states the
    returned lines and the visible chars in ONE sentence, names the last fully
    visible line only when exact, and continues from the visible end."""

    def test_preview_states_returned_and_visible_and_continues_from_the_visible_end(self):
        content = _numbered(500)
        body = _with(_read(content=content, lines=500, total=1000),
                     _ev("line_window", "lines", 500, 500, 1000))
        seen = _model_sees(body, "access_read_preview")
        last = _last_full_line(content, BUDGET)
        assert last < 500
        assert seen["continuation_hint"] == (
            f"Returned the first 500 of 1000 lines; only {BUDGET} of {len(content)} "
            f"chars are shown (through line {last}). Continue with "
            f"access_read_range from line {last + 1}."
        )
        # The oracle agrees with what the model actually received.
        assert seen["data"].split("\n")[last - 1].startswith(f"line {last:04d}")

    def test_a_line_whose_terminator_was_the_first_char_cut_is_fully_visible(self):
        line = "abcdefghi\n"                       # 10 chars per line
        content = line * 50
        body = _with(_read(content=content, lines=50, total=90),
                     _ev("line_window", "lines", 50, 50, 90))
        hint = _hint(body, "access_read_preview", budget=39)   # cut right before a '\n'
        assert "(through line 4)" in hint
        assert hint.endswith("Continue with access_read_range from line 5.")

    def test_no_fully_visible_line_means_no_line_number_and_no_offset(self):
        body = _with(_read(content="x" * 5000 + "\n", lines=1, total=3),
                     _ev("line_window", "lines", 1, 1, 3))
        hint = _hint(body, "access_read_preview", budget=100)
        assert "through line" not in hint
        assert "from line" not in hint
        assert hint.endswith("Read a smaller line range with access_read_range to see the rest.")

    def test_tail_names_both_unseen_stretches(self):
        content = _numbered(80, width=200, start=921)
        body = _with(_read(content=content, lines=80, total=1000),
                     _ev("line_window", "lines", 80, 80, 1000))
        hint = _hint(body, "access_read_tail")
        last = _last_full_line(content, BUDGET, first=921)
        assert hint == (
            f"Returned the last 80 of 1000 lines; only {BUDGET} of {len(content)} "
            f"chars are shown (through line {last}). Read lines {last + 1}-1000 "
            "with access_read_range; lines 1-920 precede them."
        )

    def test_range_start_is_not_on_the_body_so_no_line_number_is_invented(self):
        content = _numbered(500, start=101)
        body = _with(_read(content=content, lines=500, total=900),
                     _ev("line_window", "lines", 500, 500, 600))
        hint = _hint(body, "access_read_range")
        assert hint == (
            "The line limit returned 500 of the 600 existing lines in the "
            f"requested range; only {BUDGET} of {len(content)} chars are shown. "
            "Read a smaller line range with access_read_range to see the rest."
        )

    def test_whole_read_with_byte_and_worker_cut_keeps_chain_order(self):
        content = _numbered(400)
        body = _with(_read(content=content, lines=700, total=700),
                     _ev("byte_limit", "bytes", 20000, len(content), 40000))
        hint = _hint(body, "access_read")
        last = _last_full_line(content, BUDGET)
        assert hint == (
            f"Returned 700 of 700 lines; content was cut at the byte limit "
            f"({len(content)} of 40000 bytes kept); only {BUDGET} of {len(content)} "
            f"chars are shown (through line {last}). Continue with "
            f"access_read_range from line {last + 1}."
        )

    def test_a_worker_cut_alone_still_states_returned_and_visible(self):
        content = _numbered(300)
        hint = _hint(_read(content=content, lines=300, total=300), "access_read")
        last = _last_full_line(content, BUDGET)
        assert hint == (
            f"Returned 300 of 300 lines; only {BUDGET} of {len(content)} chars are "
            f"shown (through line {last}). Continue with access_read_range from "
            f"line {last + 1}."
        )

    @pytest.mark.parametrize("tool", ["access_read_preview", "access_read_tail"])
    def test_showing_is_never_said_after_a_worker_cut(self, tool):
        body = _with(_read(content=_numbered(500), lines=500, total=1000),
                     _ev("line_window", "lines", 500, 500, 1000))
        assert "Showing" not in _hint(body, tool)


class TestChainAwareStructuralGuidance:
    """MUST 2: a worker_structural_budget cut of a tree names counts (entries
    kept / entries returned) and a dropped directory as the subtree target;
    the bare 'Part of this result was cut' sentence is gone."""

    @staticmethod
    def _live_tree():
        """The AP-X-2 O-1 shape: a small directory before one holding the rest."""
        inner = {"name": "inner", "path": "t/a_sub/inner", "type": "directory"}
        many = [{"name": f"f{i:04d}.txt", "path": f"t/z_many/f{i:04d}.txt",
                 "type": "file", "size": 1} for i in range(997)]
        tree = [
            {"name": "a_sub", "path": "t/a_sub", "type": "directory", "children": [inner]},
            {"name": "z_many", "path": "t/z_many", "type": "directory", "children": many},
        ]
        return _with({"path": "t", "tree": tree, "entry_count": 1000,
                      "max_depth": 1, "max_entries": 1000},
                     _ev("depth_limit", "depth", 1),
                     _ev("entry_limit", "entries", 1000, 1000))

    def test_a_dropped_directory_is_named_with_counts(self):
        seen = _model_sees(self._live_tree(), "access_tree")
        assert json.loads(seen["data"])["tree"][0]["path"] == "t/a_sub"
        assert seen["continuation_hint"] == (
            "Directories at depth limit 1 have contents that were not listed. "
            "Tree truncated at 1000 returned entries (entry limit 1000). Run "
            "access_tree on a subdirectory to see a complete view. Only 2 of the "
            "1000 returned entries fit the result limit and are shown. Not shown: "
            "t/z_many; run access_tree on that subdirectory to see its entries."
        )

    def test_files_dropped_are_counted_without_a_subtree_target(self):
        tree = [{"name": f"f{i:04d}.txt", "path": f"t/f{i:04d}.txt",
                 "type": "file", "size": 1} for i in range(1000)]
        env = _project({"path": "t", "tree": tree, "entry_count": 1000,
                        "max_depth": 1, "max_entries": 1000}, "access_tree")
        visible = len(json.loads(env.data)["tree"])
        assert 0 < visible < 1000
        assert env.continuation_hint == (
            f"Only {visible} of the 1000 returned entries fit the result limit "
            "and are shown."
        )

    def test_without_an_item_count_the_worker_measure_is_still_stated(self):
        tree = [{"name": f"f{i:04d}.txt", "path": f"t/f{i:04d}.txt",
                 "type": "file", "size": 1} for i in range(1000)]
        env = _project({"path": "t", "tree": tree}, "access_tree")
        w = env.reduction_events[-1]
        assert env.continuation_hint == (
            "Part of this result was cut to fit the result limit "
            f"({w['delivered']} of {w['available']} chars shown)."
        )

    def test_the_bare_sentence_never_appears(self):
        assert not _model_sees(self._live_tree(), "access_tree")[
            "continuation_hint"
        ].endswith("Part of this result was cut to fit the result limit.")


def _cut_case(tool):
    """For each registry entry: a body whose chain is [tool event, Worker
    event], and the count the TOOL returned (in the guidance's own unit)."""
    rows = [{"path": f"p/m{i:03d}.py", "line_number": i, "line_content": "x" * 120}
            for i in range(100)]
    if tool == "access_read":
        content = _numbered(400)
        return (_with(_read(content=content, lines=400, total=400),
                      _ev("byte_limit", "bytes", 20000, len(content), 40000)), 400)
    if tool in ("access_read_preview", "access_read_tail"):
        return (_with(_read(content=_numbered(500, width=60), lines=500, total=1000),
                      _ev("line_window", "lines", 500, 500, 1000)), 500)
    if tool == "access_read_range":
        return (_with(_read(content=_numbered(500, width=60), lines=500, total=1000),
                      _ev("line_window", "lines", 500, 500, 700)), 500)
    if tool == "access_list":
        files = [{"name": f"f{i:03d}.py", "path": f"f{i:03d}.py", "type": "file",
                  "size": i} for i in range(300)]
        return (_with(dict(_list(returned=300, total=900), files=files),
                      _ev("entry_limit", "entries", 300, 300, 900)), 300)
    if tool == "access_search_content":
        return (_with(dict(_search(100), matches=rows),
                      _ev("result_limit", "matches", 50, 100)), 100)
    if tool == "access_find":
        return (_with(dict(_find(n=300), matches=[f"deep/{'d' * 40}/file_{i:04d}.py" for i in range(300)]),
                      _ev("result_limit", "matches", 50, 300)), 300)
    if tool == "access_tree":
        return (TestChainAwareStructuralGuidance._live_tree(), 1000)
    if tool == "access_read_multi":
        return (_multi(*[_entry(f"f{i:02d}.txt", _ev("line_window", "lines", 1, 1, 5),
                                content="x" * 400) for i in range(60)]), 60)
    raise AssertionError(f"no cut case for {tool}")


def _sentences(text):
    return [s for s in re.split(r"(?<=\.) ", text) if s]


class TestReturnedCountNeverStandsAlone:
    """MUST 3: for every registry entry and a [tool event, Worker event] chain,
    no sentence states the tool-returned count as shown, and the returned and
    visible counts stand together in one sentence -- through the model view."""

    @pytest.mark.parametrize("tool", sorted(PROJECTED_TOOLS))
    def test_every_entry(self, tool):
        body, returned = _cut_case(tool)
        env = _project(body, tool)
        assert [e["stage"] for e in env.reduction_events][-1] == "worker"
        assert env.reduction_events[0]["stage"] == "tool"
        worker = env.reduction_events[-1]
        if worker["reason"] == "worker_char_budget":
            visible = worker["delivered"]
        elif tool == "access_tree":
            visible = 2
        else:
            data = json.loads(env.data)
            visible = sum(len(v) for v in data.values() if isinstance(v, list))
        hint = llm_tool_content(envelope_to_result(env))["continuation_hint"]
        assert "reduction" not in json.dumps(llm_tool_content(envelope_to_result(env)))
        n, v = re.compile(rf"\b{returned}\b"), re.compile(rf"\b{visible}\b")
        with_n = [s for s in _sentences(hint) if n.search(s)]
        assert with_n, hint
        assert all("Showing" not in s for s in with_n), hint
        assert any(v.search(s) for s in with_n), hint

