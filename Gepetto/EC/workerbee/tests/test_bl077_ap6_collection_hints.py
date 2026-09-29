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
#   Since BL-128 AP-6 every body is REAL FileOperations output on a tmp tree.
# DocID: "s5-test-bl077-ap6-hints-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResultProjection"
#   - "Gepetto.EC.FileService.FileOps"
# DependsOn:
#   - "pip:pytest"
# ---

"""The Worker projection registry and its event-driven guidance (BL-128 AP-3).

Every body here is produced by a real ``FileOperations`` call on a tmp tree
(BL-128 AP-6, AC10): a hand-built body can combine fields the producer never
combines -- ``matches: []`` beside ``match_count: 50`` -- and a guidance test on
such a body proves nothing about the system. Where a test needs a Worker cut or
must isolate the tool's own guidance, it varies the Worker BUDGET, never the
body.
"""

import json
import re

import pytest

from Gepetto.EC.file_service import bounds as s1_bounds
from Gepetto.EC.file_service.file_ops import ClientLimits, FileOperations
from Gepetto.EC.file_service.path_resolver import resolve
from Gepetto.EC.workerbee.tool_result_projection import (
    _MAX_DEPTH_CEILING,
    _MAX_RESULTS_CEILING,
    PROJECTED_TOOLS,
    _tool_events,
    envelope_to_result,
    llm_tool_content,
    success_envelope_from_200,
)

BUDGET = 12000
# A Worker budget no fixture here reaches: isolates the tool's own guidance.
WIDE = 10_000_000

_OPS = FileOperations()
_OPEN = ClientLimits(max_lines=0, max_bytes=0)


# ============================================================================
# Real producer bodies
# ============================================================================


def _write(path, text):
    """LF-exact on every host (newline translation would change byte counts)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _numbered(n, width=40, start=1):
    """n file lines, each ending in '\\n', numbered from `start`."""
    return "".join(f"line {i:04d} {'w' * width}\n" for i in range(start, start + n))


def _touch(root, n, *, prefix="f", ext=".txt"):
    for i in range(n):
        _write(root / f"{prefix}{i:04d}{ext}", "x")
    return root


def _s1(result):
    """Real FileOperations output as S1's HTTP projection flattens it: `status`
    plus the result dict. The governance wrapper S1 adds beside it carries no
    producer fact and is stripped by the Worker (test_tool_result_projection)."""
    payload = result.to_dict() if hasattr(result, "to_dict") else dict(result)
    return {"status": "success", **payload}


def _list(root, cap=0):
    return _s1(_OPS.list_directory(resolve(root, "."), ClientLimits(max_lines=cap, max_bytes=0)))


def _search(root, query, max_results):
    return _s1(_OPS.search_content(resolve(root, "."), query, max_results=max_results))


def _tree(root, max_depth=3, max_entries=1000):
    return _s1(_OPS.directory_tree(resolve(root, "."), max_depth=max_depth,
                                   max_entries=max_entries))


def _find(root, pattern, max_results):
    return _s1(_OPS.find(resolve(root, "."), pattern=pattern, type_filter="any",
                         max_results=max_results))


def _read(tool, root, name, limits=_OPEN, *, lines=80, start=1, end=1):
    rp = resolve(root, name)
    if tool == "access_read":
        return _s1(_OPS.read_file(rp, limits))
    if tool == "access_read_preview":
        return _s1(_OPS.read_preview(rp, lines, limits))
    if tool == "access_read_tail":
        return _s1(_OPS.read_tail(rp, lines, limits))
    return _s1(_OPS.read_range(rp, start, end, limits))


def _multi(root, names, lines, limits=_OPEN):
    """access_read_multi has no producer of its own: S1's adapter aggregates one
    real read_preview per path (http_endpoints_fileops.access_read_multi) --
    this is that aggregation over real read_preview results."""
    results = [
        {"status": "success", **_OPS.read_preview(resolve(root, n), lines, limits).to_dict(),
         "path": n}
        for n in names
    ]
    return {"status": "success", "results": results,
            "total_requested": len(names), "total_success": len(results)}


def _events(body):
    return body.get("reduction", {}).get("events", [])


def _project(body, tool, budget=BUDGET):
    return success_envelope_from_200(json.dumps(body), tool, "toolcall-0001", budget)


def _hint(body, tool, budget=BUDGET):
    return _project(body, tool, budget).continuation_hint


def _model_sees(body, tool, budget=BUDGET):
    return llm_tool_content(envelope_to_result(_project(body, tool, budget)))


def _reduced(tool, root):
    """One real reduced body per registry tool (tool-stage events only)."""
    if tool == "access_read":
        _write(root / "f.txt", "0123456789" * 4)
        return _read(tool, root, "f.txt", ClientLimits(max_lines=0, max_bytes=10))
    if tool in ("access_read_preview", "access_read_tail"):
        _write(root / "f.txt", _numbered(42, width=0))
        return _read(tool, root, "f.txt", lines=2)
    if tool == "access_read_range":
        _write(root / "f.txt", _numbered(42, width=0))
        return _read(tool, root, "f.txt", ClientLimits(max_lines=2, max_bytes=0), start=1, end=9)
    if tool == "access_list":
        return _list(_touch(root, 12), cap=5)
    if tool == "access_search_content":
        _write(root / "hits.txt", "needle\n" * 8)
        return _search(root, "needle", 5)
    if tool == "access_tree":
        return _tree(_touch(root, 8), max_entries=5)
    if tool == "access_find":
        return _find(_touch(root, 8, ext=".py"), "*.py", 5)
    _write(root / "a.txt", _numbered(9, width=0))
    _write(root / "b.txt", "one\n")
    return _multi(root, ["a.txt", "b.txt"], lines=2)


def _unreduced(tool, root):
    if tool.startswith("access_read") and tool != "access_read_multi":
        _write(root / "f.txt", "line one\nline two\n")
        return _read(tool, root, "f.txt", start=1, end=2)
    if tool == "access_list":
        return _list(_touch(root, 3))
    if tool == "access_search_content":
        _write(root / "hits.txt", "needle\n" * 3)
        return _search(root, "needle", 20)
    if tool == "access_tree":
        return _tree(_touch(root, 3))
    if tool == "access_find":
        return _find(_touch(root, 3, ext=".py"), "*.py", 20)
    _write(root / "a.txt", "one\n")
    return _multi(root, ["a.txt"], lines=80)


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
    def test_a_tool_outside_the_registry_gets_no_guidance_and_its_body_untouched(
        self, tool, tmp_path,
    ):
        body = _list(_touch(tmp_path, 12), cap=5)
        assert _events(body)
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
        """The parser's own contract, on the `reduction` value alone: the
        producer cannot emit these, so no body carries them (AP-6)."""
        assert _tool_events({"reduction": reduction}) is None


# ============================================================================
# D4 -- one guidance test per entry, reduced and not reduced
# ============================================================================


class TestGuidancePerEntry:

    def test_list(self, tmp_path):
        body = _list(_touch(tmp_path, 12), cap=5)
        assert (body["returned_items"], body["total_items"]) == (5, 12)
        assert _hint(body, "access_list") == (
            "Showing 5 of 12 entries; the listing was capped. List a "
            "subdirectory to see the rest."
        )

    def test_search_below_the_max_results_ceiling(self, tmp_path):
        _write(tmp_path / "hits.txt", "needle\n" * 8)
        body = _search(tmp_path, "needle", 5)
        assert body["total_matches"] is None
        assert _hint(body, "access_search_content") == (
            "Showing 5 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest."
        )

    def test_search_at_the_max_results_ceiling(self, tmp_path):
        """AP-1 kept: the event's limit is the effective max_results."""
        ceiling = _MAX_RESULTS_CEILING
        _write(tmp_path / "hits.txt", "needle\n" * (ceiling + 1))
        body = _search(tmp_path, "needle", ceiling)
        hint = _hint(body, "access_search_content", budget=WIDE)
        assert hint == (
            f"Showing {ceiling} matches; the result cap was reached and more "
            "exist, and max_results is already at its maximum. Narrow path, "
            "file_pattern, or query to see the rest."
        )
        assert "raise" not in hint.lower()

    def test_tree_entry_limit(self, tmp_path):
        body = _tree(_touch(tmp_path, 8), max_entries=5)
        assert _hint(body, "access_tree") == (
            "Tree truncated at 5 entries (entry limit 5). Lower max_depth, "
            "or run access_tree on a subdirectory, to see a complete view."
        )

    def test_tree_entry_limit_at_the_depth_floor_does_not_advise_lowering(self, tmp_path):
        body = _tree(_touch(tmp_path, 8), max_depth=0, max_entries=5)
        hint = _hint(body, "access_tree")
        assert "Lower max_depth" not in hint
        assert "subdirectory" in hint

    def test_tree_depth_limit_below_the_ceiling(self, tmp_path):
        _write(tmp_path / "a" / "b" / "c.txt", "x")
        body = _tree(tmp_path, max_depth=1)
        assert [e["reason"] for e in _events(body)] == ["depth_limit"]
        assert _hint(body, "access_tree") == (
            "Directories at depth limit 1 have contents that were not listed. "
            "Raise max_depth, or run access_tree on a subdirectory, to see "
            "deeper levels."
        )

    def test_tree_depth_limit_at_the_ceiling(self, tmp_path):
        top = _MAX_DEPTH_CEILING
        deep = tmp_path.joinpath(*[f"d{i:02d}" for i in range(top + 2)])
        _write(deep / "f.txt", "x")
        body = _tree(tmp_path, max_depth=top)
        assert _events(body)[0]["limit"] == top
        hint = _hint(body, "access_tree")
        assert "Raise max_depth" not in hint
        assert "already at its maximum" in hint

    def test_tree_never_advises_a_parameter_it_does_not_expose(self, tmp_path):
        body = _tree(_touch(tmp_path, 8), max_entries=5)
        assert "max_entries" not in _hint(body, "access_tree")

    def test_find_result_limit(self, tmp_path):
        body = _find(_touch(tmp_path, 8, ext=".py"), "*.py", 5)
        assert _hint(body, "access_find") == (
            "Find stopped at 5 matches (result limit). Raise max_results, or "
            "narrow path or pattern, to see the rest."
        )

    def test_find_result_limit_at_the_ceiling(self, tmp_path):
        ceiling = _MAX_RESULTS_CEILING
        body = _find(_touch(tmp_path, ceiling + 1, ext=".py"), "*.py", ceiling)
        hint = _hint(body, "access_find", budget=WIDE)
        assert "Raise max_results" not in hint
        assert "already at its maximum" in hint

    def test_find_scan_ceiling(self, tmp_path, monkeypatch):
        monkeypatch.setattr(s1_bounds, "MAX_SCANNED_ENTRIES", 3)
        body = _find(_touch(tmp_path, 6), "*.py", 20)
        assert [e["reason"] for e in _events(body)] == ["scan_ceiling"]
        assert _hint(body, "access_find") == (
            "Find stopped after scanning 3 entries (scan ceiling). Narrow "
            "path so fewer entries must be scanned."
        )

    def test_find_depth_limit_is_a_fact_not_a_parameter(self, tmp_path, monkeypatch):
        monkeypatch.setattr(s1_bounds, "MAX_DEPTH", (0, 0))
        _write(tmp_path / "sub" / "b.py", "x")
        body = _find(tmp_path, "*.py", 20)
        hint = _hint(body, "access_find")
        assert hint == (
            "Directories below depth 0 were not searched; that depth limit is "
            "fixed. Run access_find on a subdirectory to search below it."
        )
        assert "max_depth" not in hint

    def test_preview_line_window_names_the_next_line(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(410, width=0))
        body = _read("access_read_preview", tmp_path, "f.txt", lines=80)
        assert _hint(body, "access_read_preview") == (
            "Showing the first 80 of 410 lines. Continue with access_read_range "
            "from line 81."
        )

    def test_tail_line_window_names_what_precedes(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(32, width=0))
        body = _read("access_read_tail", tmp_path, "f.txt", lines=20)
        assert _hint(body, "access_read_tail") == (
            "Showing the last 20 of 32 lines. Lines 1-12 precede them; read them "
            "with access_read_range."
        )

    def test_range_line_window_invents_no_offset(self, tmp_path):
        """The body does not carry the requested start, so no line number is
        named -- the model knows what it asked for."""
        _write(tmp_path / "f.txt", _numbered(100, width=0))
        body = _read("access_read_range", tmp_path, "f.txt",
                     ClientLimits(max_lines=4, max_bytes=0), start=1, end=10)
        assert _hint(body, "access_read_range") == (
            "The line limit returned 4 of the 10 existing lines in the requested "
            "range. Request the remaining lines with another access_read_range "
            "call."
        )

    def test_whole_read_byte_limit_points_at_the_bounded_tools(self, tmp_path):
        _write(tmp_path / "f.txt", "0123456789" * 4)
        body = _read("access_read", tmp_path, "f.txt", ClientLimits(max_lines=0, max_bytes=10))
        assert _hint(body, "access_read") == (
            "Content was cut at the byte limit (10 of 40 bytes kept). Use "
            "access_read_range or access_read_preview to read a bounded section."
        )

    @pytest.mark.parametrize("tool", sorted(PROJECTED_TOOLS))
    def test_an_unreduced_result_gets_no_guidance(self, tool, tmp_path):
        """A complete answer is not decorated with a caveat."""
        body = _unreduced(tool, tmp_path)
        assert "reduction" not in json.dumps(body)
        assert _hint(body, tool) is None


# ============================================================================
# D4 -- the whole chain decides, never the last event
# ============================================================================


class TestWholeChain:

    def test_tree_entry_and_depth_together_point_only_at_a_subdirectory(self, tmp_path):
        """Raising max_depth would spend the already-met entry cap sooner, and
        lowering it would hide the depth that was cut -- so neither is advised."""
        _write(tmp_path / "a_sub" / "inner" / "deep.txt", "x")
        _touch(tmp_path / "z_many", 10)
        body = _tree(tmp_path, max_depth=1, max_entries=5)
        assert [e["reason"] for e in _events(body)] == ["depth_limit", "entry_limit"]
        assert _hint(body, "access_tree") == (
            "Directories at depth limit 1 have contents that were not listed. "
            "Tree truncated at 5 entries (entry limit 5). Run access_tree "
            "on a subdirectory to see a complete view."
        )

    def test_find_states_every_cut_in_order(self, tmp_path, monkeypatch):
        monkeypatch.setattr(s1_bounds, "MAX_DEPTH", (0, 0))
        _write(tmp_path / "a_dir" / "x.py", "x")
        _touch(tmp_path, 6, prefix="b", ext=".py")
        body = _find(tmp_path, "*.py", 3)
        assert [e["reason"] for e in _events(body)] == ["depth_limit", "result_limit"]
        hint = _hint(body, "access_find")
        assert hint.index("not searched") < hint.index("result limit")

    def test_preview_line_and_byte_cut_gives_no_offset(self, tmp_path):
        """The byte cap ended the text inside the window, so 'from line 81'
        would point past what the model saw."""
        text = _numbered(410, width=0)
        _write(tmp_path / "f.txt", text)
        body = _read("access_read_preview", tmp_path, "f.txt",
                     ClientLimits(max_lines=0, max_bytes=20), lines=80)
        window = len("".join(text.splitlines(keepends=True)[:80]).encode("utf-8"))
        assert _hint(body, "access_read_preview") == (
            "Showing the first 80 of 410 lines. Content was cut at the byte "
            f"limit (20 of {window} bytes kept). Read a smaller line range with "
            "access_read_range to see the rest."
        )

    def test_tool_and_worker_event_on_a_read(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(410))
        body = _read("access_read_preview", tmp_path, "f.txt", lines=80)
        content = body["content"]
        env = _project(body, "access_read_preview", budget=600)
        assert [e["stage"] for e in env.reduction_events] == ["tool", "worker"]
        assert env.reduction_events[1] == {
            "stage": "worker", "reason": "worker_char_budget", "unit": "chars",
            "limit": 600, "delivered": 600, "available": len(content),
        }
        # BL-128 AP-5: returned and visible in one sentence (live AP-X-2 case 9
        # read "Showing the first ..." while far fewer lines were visible).
        last = _last_full_line(content, 600)
        assert env.continuation_hint == (
            f"Returned the first 80 of 410 lines; only 600 of {len(content)} chars "
            f"are shown (through line {last}). Continue with access_read_range "
            f"from line {last + 1}."
        )

    def test_tool_and_worker_event_on_a_collection(self, tmp_path):
        """Presentation never implies the tool's count equals what is shown."""
        _write(tmp_path / "hits.txt", ("needle " + "x" * 80 + "\n") * 60)
        body = _search(tmp_path, "needle", 40)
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

    def test_a_worker_cut_of_an_unreduced_collection_is_still_stated(self, tmp_path):
        body = _list(_touch(tmp_path, 300))
        assert "reduction" not in body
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

    def test_reduction_metadata_is_not_counted_against_the_budget(self, tmp_path):
        """Tool data just under budget stays whole even though the body with
        its reduction object would not fit."""
        _write(tmp_path / "hits.txt", "needle\n" * 3)
        body = _search(tmp_path, "needle", 1)
        tool_data = {k: v for k, v in body.items() if k != "reduction"}
        data_len = len(json.dumps(tool_data, ensure_ascii=False))
        budget = data_len + 10
        assert len(json.dumps(body)) > budget
        env = _project(body, "access_search_content", budget=budget)
        assert env.processing_stage == "raw"
        assert env.original_chars == data_len
        assert [e["stage"] for e in env.reduction_events] == ["tool"]

    def test_no_worker_event_without_a_real_removal(self, tmp_path):
        """Scalars alone over budget: nothing can be removed, so nothing was
        cut -- the body is handed over whole, with no Worker event."""
        (tmp_path / "empty").mkdir()
        body = _list(tmp_path / "empty")
        env = _project(body, "access_list", budget=20)
        assert env.processing_stage == "raw"
        assert env.reduction_events is None
        assert env.continuation_hint is None

    def test_a_worker_event_follows_the_tool_events(self, tmp_path):
        _write(tmp_path / "hits.txt", ("needle " + "m" * 100 + "\n") * 50)
        body = _search(tmp_path, "needle", 40)
        env = _project(body, "access_search_content", budget=1000)
        head, tail = env.reduction_events
        assert head == _events(body)[0]
        assert tail["stage"] == "worker"
        assert tail["reason"] == "worker_structural_budget"
        assert tail["limit"] == 1000
        assert tail["delivered"] == len(env.data)


# ============================================================================
# The model sees guidance, never `reduction`
# ============================================================================


_REDUCED_TOOLS = sorted(PROJECTED_TOOLS - {"access_read_multi"})
_READ_TOOLS = ["access_read", "access_read_preview", "access_read_range", "access_read_tail"]


class TestModelView:

    @pytest.mark.parametrize("tool", _REDUCED_TOOLS)
    def test_reduction_is_consumed_not_forwarded(self, tool, tmp_path):
        body = _reduced(tool, tmp_path)
        assert _events(body)
        seen = _model_sees(body, tool)
        assert "reduction" not in seen
        assert "reduction" not in seen["data"]
        assert seen["continuation_hint"]

    @pytest.mark.parametrize("tool", _READ_TOOLS)
    def test_read_keys_are_unchanged(self, tool, tmp_path):
        body = _reduced(tool, tmp_path)
        seen = _model_sees(body, tool)
        assert seen["line_truncated"] is True
        assert seen["content_char_truncated"] is False
        assert seen["data"] == body["content"]

    def test_a_structural_cut_keeps_its_model_keys(self, tmp_path):
        _write(tmp_path / "hits.txt", ("needle " + "m" * 100 + "\n") * 50)
        body = _search(tmp_path, "needle", 40)
        seen = _model_sees(body, "access_search_content", budget=1000)
        assert seen["raw_truncated"] is True
        assert seen["notice"].startswith("Result incomplete:")
        assert "reduction" not in seen["data"]

    def test_guidance_reaches_the_model_for_collections(self, tmp_path):
        """The defect this closes: a collection's hint used to be built on the
        envelope and dropped by envelope_to_result, so it never arrived."""
        body = _reduced("access_search_content", tmp_path)
        assert _model_sees(body, "access_search_content")["continuation_hint"] == (
            _hint(body, "access_search_content")
        )


# ============================================================================
# access_read_multi -- per-entry chains, one aggregate line
# ============================================================================


class TestReadMulti:

    def test_reduced_entries_are_named_once_with_the_strategy(self, tmp_path):
        _write(tmp_path / "a.txt", _numbered(410, width=0))   # 80 lines = 880 bytes
        _write(tmp_path / "b.txt", "one\n")
        _write(tmp_path / "c.log", "c" * 899 + "\n")          # one 900-byte line
        body = _multi(tmp_path, ["a.txt", "b.txt", "c.log"], lines=80,
                      limits=ClientLimits(max_lines=0, max_bytes=890))
        seen = _model_sees(body, "access_read_multi")
        assert seen["continuation_hint"] == (
            "Partly read: a.txt (80 of 410 lines); c.log (cut at the byte "
            "limit). Read the rest of each with access_read_range or "
            "access_read_preview."
        )

    def test_every_entry_reduction_is_consumed_not_forwarded(self, tmp_path):
        _write(tmp_path / "a.txt", _numbered(9, width=0))
        _write(tmp_path / "b.txt", "one\n")
        body = _multi(tmp_path, ["a.txt", "b.txt"], lines=2)
        seen = _model_sees(body, "access_read_multi")
        assert "reduction" not in seen
        results = json.loads(seen["data"])["results"]
        assert all("reduction" not in item for item in results)
        assert [item["path"] for item in results] == ["a.txt", "b.txt"]

    def test_an_unreduced_batch_is_forwarded_byte_for_byte(self, tmp_path):
        _write(tmp_path / "a.txt", "one\n")
        _write(tmp_path / "b.txt", "two\n")
        body = _multi(tmp_path, ["a.txt", "b.txt"], lines=80)
        seen = _model_sees(body, "access_read_multi")
        assert "continuation_hint" not in seen
        assert seen["data"] == json.dumps(body)

    def test_entry_chains_then_the_worker_cut(self, tmp_path):
        names = [f"f{i:02d}.txt" for i in range(20)]
        for n in names:
            _write(tmp_path / n, ("x" * 200 + "\n") * 5)
        body = _multi(tmp_path, names, lines=1)
        env = _project(body, "access_read_multi", budget=1500)
        reasons = [e["reason"] for e in env.reduction_events]
        assert reasons == ["line_window"] * 20 + ["worker_structural_budget"]
        visible = len(json.loads(env.data)["results"])
        assert env.continuation_hint.endswith(
            f"Only {visible} of the 20 returned files fit the result limit and "
            "are shown."
        )

    def test_the_aggregate_line_is_bounded(self, tmp_path):
        """Guidance is outside the tool-data budget, so it may not grow with
        the batch: five paths are named, the rest are counted."""
        names = [f"dir/file_{i:02d}.txt" for i in range(50)]
        for n in names:
            _write(tmp_path / n, _numbered(5, width=0))
        hint = _model_sees(_multi(tmp_path, names, lines=1), "access_read_multi")[
            "continuation_hint"
        ]
        assert "file_04.txt" in hint
        assert "file_05.txt" not in hint
        assert "and 45 more files" in hint

    def test_an_entry_the_worker_dropped_is_marked_not_shown(self, tmp_path):
        """A named entry whose result did not survive the budget must not read
        as partly VISIBLE: its returned count is marked as not shown."""
        names = [f"f{i}.txt" for i in range(5)]
        for n in names:
            _write(tmp_path / n, ("x" * 200 + "\n") * 5)
        env = _project(_multi(tmp_path, names, lines=1), "access_read_multi", budget=800)
        kept = {r["path"] for r in json.loads(env.data)["results"]}
        assert 0 < len(kept) < 5
        hint = llm_tool_content(envelope_to_result(env))["continuation_hint"]
        for n in names:
            label = "1 of 5 lines" if n in kept else "1 of 5 lines, returned but not shown"
            assert f"{n} ({label})" in hint


# ============================================================================
# BL-128 AP-5 (D6) -- a Worker cut after a tool reduction: returned AND visible
# ============================================================================


def _last_full_line(content, budget, first=1):
    """Independent oracle: the last line whose text is complete in the prefix."""
    shown = content[:budget]
    complete = shown.count("\n") + (1 if content[budget] == "\n" else 0)
    return first + complete - 1


class TestChainAwareReadGuidance:
    """AP-5 MUST 1: after a worker_char_budget event the read guidance states
    the returned lines and the visible chars in ONE sentence, names the last
    fully visible line only when exact, and continues from the visible end."""

    def test_preview_states_returned_and_visible_and_continues_from_the_visible_end(
        self, tmp_path,
    ):
        _write(tmp_path / "f.txt", _numbered(1000))
        body = _read("access_read_preview", tmp_path, "f.txt", lines=500)
        content = body["content"]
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

    def test_a_line_whose_terminator_was_the_first_char_cut_is_fully_visible(self, tmp_path):
        _write(tmp_path / "f.txt", "abcdefghi\n" * 90)          # 10 chars per line
        body = _read("access_read_preview", tmp_path, "f.txt", lines=50)
        hint = _hint(body, "access_read_preview", budget=39)   # cut right before a '\n'
        assert "(through line 4)" in hint
        assert hint.endswith("Continue with access_read_range from line 5.")

    def test_no_fully_visible_line_means_no_line_number_and_no_offset(self, tmp_path):
        _write(tmp_path / "f.txt", "x" * 5000 + "\nb\nc\n")
        body = _read("access_read_preview", tmp_path, "f.txt", lines=1)
        hint = _hint(body, "access_read_preview", budget=100)
        assert "through line" not in hint
        assert "from line" not in hint
        assert hint.endswith("Read a smaller line range with access_read_range to see the rest.")

    def test_tail_names_both_unseen_stretches(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(1000, width=200))
        body = _read("access_read_tail", tmp_path, "f.txt", lines=80)
        content = body["content"]
        last = _last_full_line(content, BUDGET, first=921)
        assert _hint(body, "access_read_tail") == (
            f"Returned the last 80 of 1000 lines; only {BUDGET} of {len(content)} "
            f"chars are shown (through line {last}). Read lines {last + 1}-1000 "
            "with access_read_range; lines 1-920 precede them."
        )

    def test_range_start_is_not_on_the_body_so_no_line_number_is_invented(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(900))
        body = _read("access_read_range", tmp_path, "f.txt",
                     ClientLimits(max_lines=500, max_bytes=0), start=101, end=700)
        assert _hint(body, "access_read_range") == (
            "The line limit returned 500 of the 600 existing lines in the "
            f"requested range; only {BUDGET} of {len(body['content'])} chars are "
            "shown. Read a smaller line range with access_read_range to see the "
            "rest."
        )

    def test_whole_read_with_byte_and_worker_cut_keeps_chain_order(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(700, width=47))    # 58 bytes per line
        body = _read("access_read", tmp_path, "f.txt", ClientLimits(max_lines=0, max_bytes=20000))
        content = body["content"]
        (byte_cut,) = _events(body)
        last = _last_full_line(content, BUDGET)
        assert _hint(body, "access_read") == (
            f"Returned 700 of 700 lines; content was cut at the byte limit "
            f"({byte_cut['delivered']} of {byte_cut['available']} bytes kept); "
            f"only {BUDGET} of {len(content)} chars are shown (through line {last}). "
            f"Continue with access_read_range from line {last + 1}."
        )

    def test_a_worker_cut_alone_still_states_returned_and_visible(self, tmp_path):
        _write(tmp_path / "f.txt", _numbered(300))
        body = _read("access_read", tmp_path, "f.txt")
        assert "reduction" not in body
        content = body["content"]
        last = _last_full_line(content, BUDGET)
        assert _hint(body, "access_read") == (
            f"Returned 300 of 300 lines; only {BUDGET} of {len(content)} chars are "
            f"shown (through line {last}). Continue with access_read_range from "
            f"line {last + 1}."
        )

    @pytest.mark.parametrize("tool", ["access_read_preview", "access_read_tail"])
    def test_showing_is_never_said_after_a_worker_cut(self, tool, tmp_path):
        _write(tmp_path / "f.txt", _numbered(1000))
        body = _read(tool, tmp_path, "f.txt", lines=500)
        assert "Showing" not in _hint(body, tool)


@pytest.fixture(scope="module")
def live_tree_root(tmp_path_factory):
    """The AP-X-2 O-1 shape, real: a small directory sorting before the one
    holding the rest, 1000 eligible entries within max_depth 1 plus one more."""
    root = tmp_path_factory.mktemp("o1_tree")
    _write(root / "a_sub" / "inner" / "deep.txt", "x")
    _touch(root / "z_many", 998)
    return root


@pytest.fixture(scope="module")
def flat_tree_root(tmp_path_factory):
    """Exactly 1000 files: the entry cap is met but nothing is withheld."""
    return _touch(tmp_path_factory.mktemp("flat_tree"), 1000)


class TestChainAwareStructuralGuidance:
    """AP-5 MUST 2: a worker_structural_budget cut of a tree names counts
    (entries kept / entries returned) and a dropped directory as the subtree
    target; the bare 'Part of this result was cut' sentence is gone."""

    def test_a_dropped_directory_is_named_with_counts(self, live_tree_root):
        body = _tree(live_tree_root, max_depth=1)
        assert body["entry_count"] == 1000
        assert [e["reason"] for e in _events(body)] == ["depth_limit", "entry_limit"]
        seen = _model_sees(body, "access_tree")
        assert json.loads(seen["data"])["tree"][0]["path"] == "a_sub"
        assert seen["continuation_hint"] == (
            "Directories at depth limit 1 have contents that were not listed. "
            "Tree truncated at 1000 returned entries (entry limit 1000). Run "
            "access_tree on a subdirectory to see a complete view. Only 2 of the "
            "1000 returned entries fit the result limit and are shown. Not shown: "
            "z_many; run access_tree on that subdirectory to see its entries."
        )

    def test_files_dropped_are_counted_without_a_subtree_target(self, flat_tree_root):
        body = _tree(flat_tree_root, max_depth=1)
        assert "reduction" not in body
        env = _project(body, "access_tree")
        visible = len(json.loads(env.data)["tree"])
        assert 0 < visible < 1000
        assert env.continuation_hint == (
            f"Only {visible} of the 1000 returned entries fit the result limit "
            "and are shown."
        )

    def test_the_bare_sentence_never_appears(self, live_tree_root):
        assert not _model_sees(_tree(live_tree_root, max_depth=1), "access_tree")[
            "continuation_hint"
        ].endswith("Part of this result was cut to fit the result limit.")


CUT_BUDGET = 800


def _cut_case(tool, root):
    """For each registry entry: a REAL body whose chain under CUT_BUDGET is
    [tool event, Worker event], and the count the TOOL returned (in the
    guidance's own unit)."""
    if tool == "access_read":
        _write(root / "f.txt", _numbered(60, width=47))
        return _read(tool, root, "f.txt", ClientLimits(max_lines=0, max_bytes=2500)), 60
    if tool in ("access_read_preview", "access_read_tail"):
        _write(root / "f.txt", _numbered(100))
        return _read(tool, root, "f.txt", lines=50), 50
    if tool == "access_read_range":
        _write(root / "f.txt", _numbered(100))
        return _read(tool, root, "f.txt", ClientLimits(max_lines=50, max_bytes=0),
                     start=1, end=80), 50
    if tool == "access_list":
        return _list(_touch(root, 40), cap=30), 30
    if tool == "access_search_content":
        _write(root / "hits.txt", ("needle " + "x" * 80 + "\n") * 31)
        return _search(root, "needle", 30), 30
    if tool == "access_find":
        return _find(_touch(root, 31, prefix="module_file_", ext=".py"), "*.py", 30), 30
    if tool == "access_tree":
        _write(root / "a_sub" / "inner" / "deep.txt", "x")
        _touch(root / "z_many", 40)
        return _tree(root, max_depth=1, max_entries=30), 30
    names = [f"f{i:02d}.txt" for i in range(12)]
    for n in names:
        _write(root / n, ("x" * 100 + "\n") * 5)
    return _multi(root, names, lines=1), 12


def _sentences(text):
    return [s for s in re.split(r"(?<=\.) ", text) if s]


def _visible_nodes(nodes):
    return sum(1 + _visible_nodes(n.get("children") or []) for n in nodes)


class TestReturnedCountNeverStandsAlone:
    """AP-5 MUST 3: for every registry entry and a [tool event, Worker event]
    chain, no sentence states the tool-returned count as shown, and the
    returned and visible counts stand together in one sentence -- through the
    model view, on real producer bodies (AP-6)."""

    @pytest.mark.parametrize("tool", sorted(PROJECTED_TOOLS))
    def test_every_entry(self, tool, tmp_path):
        body, returned = _cut_case(tool, tmp_path)
        env = _project(body, tool, budget=CUT_BUDGET)
        assert env.reduction_events[0]["stage"] == "tool"
        assert env.reduction_events[-1]["stage"] == "worker"
        worker = env.reduction_events[-1]
        if worker["reason"] == "worker_char_budget":
            visible = worker["delivered"]
        elif tool == "access_tree":
            visible = _visible_nodes(json.loads(env.data)["tree"])
        else:
            data = json.loads(env.data)
            visible = sum(len(v) for v in data.values() if isinstance(v, list))
        seen = llm_tool_content(envelope_to_result(env))
        assert "reduction" not in json.dumps(seen)
        hint = seen["continuation_hint"]
        n, v = re.compile(rf"\b{returned}\b"), re.compile(rf"\b{visible}\b")
        with_n = [s for s in _sentences(hint) if n.search(s)]
        assert with_n, hint
        assert all("Showing" not in s for s in with_n), hint
        assert any(v.search(s) for s in with_n), hint


# ============================================================================
# BL-128 AP-6 -- one real round trip per registry tool
# ============================================================================


def _round_trip_case(tool, root, reduced):
    """(body, the count the tree proves) for a reduced or unreduced real call."""
    if tool == "access_list":
        _touch(root, 9)
        return _list(root, cap=4 if reduced else 0), (4 if reduced else 9)
    if tool == "access_search_content":
        _write(root / "hits.txt", "needle\n" * 6)
        return _search(root, "needle", 4 if reduced else 20), (4 if reduced else 6)
    if tool == "access_tree":
        _touch(root, 6)
        return _tree(root, max_entries=4 if reduced else 1000), (4 if reduced else 6)
    if tool == "access_find":
        _touch(root, 6, ext=".py")
        return _find(root, "*.py", 4 if reduced else 20), (4 if reduced else 6)
    if tool == "access_read_multi":
        _write(root / "a.txt", _numbered(9, width=0))
        _write(root / "b.txt", "one\n")
        return _multi(root, ["a.txt", "b.txt"], lines=3 if reduced else 80), 2
    _write(root / "f.txt", _numbered(9, width=0))
    if tool == "access_read":
        limits = ClientLimits(max_lines=0, max_bytes=30) if reduced else _OPEN
        return _read(tool, root, "f.txt", limits), 9
    if tool == "access_read_range":
        limits = ClientLimits(max_lines=3, max_bytes=0) if reduced else _OPEN
        return _read(tool, root, "f.txt", limits, start=2, end=8), (3 if reduced else 7)
    return _read(tool, root, "f.txt", lines=3 if reduced else 80), (3 if reduced else 9)


_COUNT_OF = {
    "access_list": lambda b: (b["returned_items"], len(b["files"]) + len(b["directories"])),
    "access_search_content": lambda b: (b["match_count"], len(b["matches"])),
    "access_tree": lambda b: (b["entry_count"], _visible_nodes(b["tree"])),
    "access_find": lambda b: (b["match_count"], len(b["matches"])),
    "access_read_multi": lambda b: (b["total_requested"], len(b["results"])),
}


class TestRealRoundTrip:
    """AP-6 MUST 2: tmp tree -> real FileOperations call -> Worker projection ->
    envelope_to_result -> llm_tool_content, per registry tool, reduced and not.
    Counts are checked against the tree itself, and the model never sees
    `reduction`."""

    @pytest.mark.parametrize("reduced", [True, False], ids=["reduced", "unreduced"])
    @pytest.mark.parametrize("tool", sorted(PROJECTED_TOOLS))
    def test_round_trip(self, tool, reduced, tmp_path):
        body, proven = _round_trip_case(tool, tmp_path, reduced)
        seen = llm_tool_content(envelope_to_result(_project(body, tool)))
        assert "reduction" not in json.dumps(seen)
        assert seen["status"] == "success"
        if tool in _COUNT_OF:
            count, listed = _COUNT_OF[tool](json.loads(seen["data"]))
            assert count == listed == proven
        else:
            assert seen["lines_returned"] == proven
            assert seen["data"] == body["content"]
        if reduced:
            assert seen["continuation_hint"]
        else:
            assert "continuation_hint" not in seen
