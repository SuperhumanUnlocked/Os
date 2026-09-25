# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-077 AP-6 Pattern-B truncation visibility"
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
#   Tests for BL-077 AP-6: every Pattern-B (collection) truncation reaches the
#   model as an actionable sentence carried in continuation_hint, detected by
#   shape plus tool-name guard; each tool's own detail is used rather than one
#   generic line; untruncated results gain no message; and Pattern A behaviour
#   is unchanged.
# DocID: "s5-test-bl077-ap6-hints-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResultProjection"
# DependsOn:
#   - "pip:pytest"
# ---

"""Pattern-B truncation becomes model-visible (BL-077 AP-6)."""

import json

import pytest

from Gepetto.EC.workerbee.tool_result_projection import (
    _COLLECTION_TOOLS,
    _SEARCH_MAX_RESULTS_CEILING,
    collection_continuation_hint,
    is_find_result,
    is_list_result,
    is_search_result,
    is_single_read_result,
    is_tree_result,
    llm_tool_content,
    success_envelope_from_200,
)

BUDGET = 12000


def _search(truncated=True, match_count=50):
    """Producer truth (file_ops.search_content): a truncated search never
    counts past its cap, so its total is unknown; a complete one knows it."""
    return {
        "path": ".", "query": "def ", "matches": [],
        "match_count": match_count, "files_searched": 12, "files_skipped": 0,
        "truncated": truncated, "has_more": truncated,
        "total_matches": None if truncated else match_count,
        "total_matches_known": not truncated,
    }


def _tree(truncated=True, entry_count=500, max_depth=5, max_entries=500):
    return {
        "path": ".", "tree": {}, "entry_count": entry_count,
        "truncated": truncated, "max_depth": max_depth,
        "max_entries": max_entries,
    }


def _find(truncated=True, reason="max_results", match_count=100, scanned=4210):
    return {
        "path": ".", "pattern": "*.py", "type": "file", "matches": [],
        "match_count": match_count,
        "truncated": truncated, "truncated_reason": reason if truncated else None,
        "scanned_entries": scanned,
    }


def _list(truncated=True, returned=200, total=1875):
    return {
        "path": ".", "files": [], "directories": [],
        "total_items": total, "returned_items": returned,
        "truncated": truncated,
    }


def _project(payload, tool_name, budget=BUDGET):
    return success_envelope_from_200(
        json.dumps(payload), tool_name, "toolcall-0001", budget
    )


# ============================================================================
# The four sentences, verbatim
# ============================================================================


class TestSentences:

    def test_search_below_the_max_results_ceiling(self):
        assert collection_continuation_hint(
            _search(), "access_search_content"
        ) == (
            "Showing 50 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest."
        )

    def test_search_at_the_max_results_ceiling(self):
        ceiling = _SEARCH_MAX_RESULTS_CEILING
        assert collection_continuation_hint(
            _search(match_count=ceiling), "access_search_content"
        ) == (
            f"Showing {ceiling} matches; the result cap was reached and more "
            "exist, and max_results is already at its maximum. Narrow path, "
            "file_pattern, or query to see the rest."
        )

    def test_tree(self):
        assert collection_continuation_hint(_tree(), "access_tree") == (
            "Tree truncated at 500 entries (depth limit 5, entry limit 500). "
            "Lower max_depth, or run access_tree on a subdirectory, to see a "
            "complete view."
        )

    def test_find_hit_the_result_limit(self):
        assert collection_continuation_hint(_find(), "access_find") == (
            "Find stopped at 100 matches (result limit) after scanning 4210 "
            "entries. Raise max_results, or narrow path or pattern, to see the "
            "rest."
        )

    def test_find_hit_the_depth_limit(self):
        assert collection_continuation_hint(
            _find(reason="max_depth"), "access_find"
        ) == (
            "Find stopped at 100 matches (depth limit) after scanning 4210 "
            "entries. Narrow path to search a shallower subtree."
        )

    def test_find_hit_the_scan_ceiling(self):
        assert collection_continuation_hint(
            _find(reason="scan_ceiling"), "access_find"
        ) == (
            "Find stopped at 100 matches (scan ceiling) after scanning 4210 "
            "entries. Narrow path or pattern so fewer entries must be scanned."
        )

    def test_find_with_an_unrecognised_reason_still_says_something_useful(self):
        hint = collection_continuation_hint(
            _find(reason="some_new_limit"), "access_find"
        )
        assert "some_new_limit" in hint
        assert "Narrow path or pattern" in hint

    def test_list(self):
        assert collection_continuation_hint(_list(), "access_list") == (
            "Showing 200 of 1875 entries; the listing was capped. "
            "List a subdirectory to see the rest."
        )


class TestSentencesAreActionable:
    """Each names what was cut and what to do next -- and advises only
    parameters the tool actually exposes to the model."""

    @pytest.mark.parametrize("payload,tool", [
        (_search(), "access_search_content"),
        (_tree(), "access_tree"),
        (_find(), "access_find"),
        (_list(), "access_list"),
    ])
    def test_every_sentence_names_a_next_action(self, payload, tool):
        hint = collection_continuation_hint(payload, tool)
        assert hint
        assert any(verb in hint for verb in ("Raise", "Lower", "Narrow", "List", "run"))

    @pytest.mark.parametrize("payload,tool,number", [
        (_search(), "access_search_content", "50"),
        (_tree(), "access_tree", "500"),
        (_find(), "access_find", "4210"),
        (_list(), "access_list", "1875"),
    ])
    def test_every_sentence_carries_the_tool_s_own_numbers(
        self, payload, tool, number
    ):
        """Not flattened to one generic line: each uses the detail its tool
        already carried."""
        assert number in collection_continuation_hint(payload, tool)

    def test_tree_does_not_advise_raising_a_parameter_it_cannot_set(self):
        """access_tree exposes max_depth but NOT max_entries."""
        hint = collection_continuation_hint(_tree(), "access_tree")
        assert "Raise max_entries" not in hint
        assert "Lower max_depth" in hint

    def test_list_does_not_advise_a_limit_parameter(self):
        """access_list exposes only `path`; the cap is governance-set."""
        hint = collection_continuation_hint(_list(), "access_list")
        assert "max_" not in hint
        assert "subdirectory" in hint

    def test_the_four_sentences_are_distinct(self):
        hints = {
            collection_continuation_hint(_search(), "access_search_content"),
            collection_continuation_hint(_tree(), "access_tree"),
            collection_continuation_hint(_find(), "access_find"),
            collection_continuation_hint(_list(), "access_list"),
        }
        assert len(hints) == 4


# ============================================================================
# An untruncated result gains no message
# ============================================================================


class TestUntruncatedIsSilent:

    @pytest.mark.parametrize("payload,tool", [
        (_search(truncated=False), "access_search_content"),
        (_tree(truncated=False), "access_tree"),
        (_find(truncated=False), "access_find"),
        (_list(truncated=False), "access_list"),
    ])
    def test_no_hint_when_complete(self, payload, tool):
        assert collection_continuation_hint(payload, tool) is None

    @pytest.mark.parametrize("payload,tool", [
        (_search(truncated=False), "access_search_content"),
        (_list(truncated=False), "access_list"),
    ])
    def test_the_envelope_carries_no_hint_either(self, payload, tool):
        assert _project(payload, tool).continuation_hint is None


# ============================================================================
# Shape + name guard, as Pattern A does. No name-only dispatch.
# ============================================================================


class TestDetection:

    def test_the_guarded_name_set(self):
        assert _COLLECTION_TOOLS == frozenset({
            "access_search_content", "access_tree", "access_find", "access_list",
        })

    @pytest.mark.parametrize("payload,tool", [
        (_search(), "access_search_content"),
        (_tree(), "access_tree"),
        (_find(), "access_find"),
        (_list(), "access_list"),
    ])
    def test_right_shape_wrong_name_is_no_hint(self, payload, tool):
        """No shape-only dispatch: another tool's body that happens to carry
        these field names is not read as this tool's truncation."""
        for other in _COLLECTION_TOOLS - {tool}:
            assert collection_continuation_hint(payload, other) is None
        assert collection_continuation_hint(payload, "access_stat") is None
        assert collection_continuation_hint(payload, "access_read") is None

    @pytest.mark.parametrize("tool", sorted(_COLLECTION_TOOLS))
    def test_right_name_wrong_shape_is_no_hint(self, tool):
        """No name-only dispatch either: the name alone does not license a
        sentence built from fields that are not there."""
        assert collection_continuation_hint({"truncated": True}, tool) is None
        assert collection_continuation_hint({}, tool) is None
        assert collection_continuation_hint(None, tool) is None
        assert collection_continuation_hint("not a dict", tool) is None

    def test_a_non_boolean_truncated_is_not_a_shape_match(self):
        payload = _search()
        payload["truncated"] = "yes"
        assert collection_continuation_hint(payload, "access_search_content") is None

    def test_a_truncated_search_with_an_unknown_total_is_a_shape_match(self):
        """The body the producer actually emits on a cut."""
        assert is_search_result(_search()) is True

    def test_a_truncated_search_claiming_a_known_total_is_not_a_shape_match(self):
        """The producer cannot emit it: a cut search never counts its total."""
        payload = _search()
        payload["total_matches"] = 873
        payload["total_matches_known"] = True
        assert is_search_result(payload) is False
        assert collection_continuation_hint(payload, "access_search_content") is None

    def test_a_known_search_total_that_is_not_an_integer_is_not_a_shape_match(self):
        payload = _search(truncated=False)
        payload["total_matches"] = None
        assert is_search_result(payload) is False
        payload["total_matches"] = "50"
        assert is_search_result(payload) is False

    def test_an_unknown_search_total_that_carries_a_number_is_not_a_shape_match(self):
        payload = _search()
        payload["total_matches"] = 873
        assert is_search_result(payload) is False

    def test_a_non_integer_count_is_not_a_shape_match(self):
        payload = _list()
        payload["total_items"] = "1875"
        assert collection_continuation_hint(payload, "access_list") is None

    @pytest.mark.parametrize("predicate,good,bad", [
        (is_search_result, _search(), _tree()),
        (is_tree_result, _tree(), _search()),
        (is_find_result, _find(), _tree()),
        (is_list_result, _list(), _search()),
    ])
    def test_each_shape_predicate_rejects_the_others(self, predicate, good, bad):
        assert predicate(good) is True
        assert predicate(bad) is False

    def test_a_collection_body_is_not_a_single_read_body(self):
        """The two families must not be confusable in either direction."""
        for payload in (_search(), _tree(), _find(), _list()):
            assert is_single_read_result(payload) is False


# ============================================================================
# The sentence reaches the model
# ============================================================================


class TestReachesTheModel:

    @pytest.mark.parametrize("payload,tool", [
        (_search(), "access_search_content"),
        (_tree(), "access_tree"),
        (_find(), "access_find"),
        (_list(), "access_list"),
    ])
    def test_hint_survives_into_the_llm_projection(self, payload, tool):
        """Same field Pattern A uses, so the model meets one affordance."""
        envelope = _project(payload, tool)
        assert envelope.continuation_hint

        lean = llm_tool_content(
            {"status": "success", "data": envelope.data,
             "continuation_hint": envelope.continuation_hint}
        )
        assert lean["continuation_hint"] == envelope.continuation_hint

    def test_hint_survives_a_structural_payload_cut(self):
        """A big collection is shrunk to fit the result budget; the sentence
        explaining the tool's OWN cut must not be lost in the worker's."""
        payload = _search()
        payload["matches"] = [{"line": i, "text": "x" * 200} for i in range(400)]
        envelope = _project(payload, "access_search_content", budget=2000)

        assert envelope.processing_stage == "raw_truncated"
        assert envelope.continuation_hint == (
            "Showing 50 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest."
        )

    def test_an_untruncated_collection_projects_no_hint_to_the_model(self):
        envelope = _project(_list(truncated=False), "access_list")
        lean = llm_tool_content(
            {"status": "success", "data": envelope.data,
             "continuation_hint": envelope.continuation_hint}
        )
        assert "continuation_hint" not in lean


# ============================================================================
# Pattern A is unchanged
# ============================================================================


def _read_body(truncated=True, marker="[... 40 more lines, use access_read_range for continuation]"):
    return {
        "content": "line one\nline two\n",
        "lines_returned": 2,
        "total_lines": 42,
        "truncated": truncated,
        "truncation_marker": marker,
    }


class TestPatternAUnchanged:

    def test_single_read_still_lifts_line_metadata(self):
        envelope = _project(_read_body(), "access_read_range")
        assert envelope.lines_returned == 2
        assert envelope.total_lines == 42
        assert envelope.line_truncated is True

    def test_single_read_marker_is_still_the_hint(self):
        envelope = _project(_read_body(), "access_read_range")
        assert envelope.continuation_hint == (
            "[... 40 more lines, use access_read_range for continuation]"
        )

    def test_rangeless_read_still_gets_the_rangeless_hint_on_a_char_cut(self):
        body = _read_body()
        body["content"] = "x" * 5000
        envelope = success_envelope_from_200(
            json.dumps(body), "access_read", "toolcall-0001", 100
        )
        assert "access_read_range or access_read_preview" in envelope.continuation_hint
        assert envelope.content_char_truncated is True

    def test_range_capable_read_still_gets_the_range_hint_on_a_char_cut(self):
        body = _read_body()
        body["content"] = "x" * 5000
        envelope = success_envelope_from_200(
            json.dumps(body), "access_read_range", "toolcall-0001", 100
        )
        assert "read a smaller line range" in envelope.continuation_hint

    def test_an_untruncated_read_keeps_its_none_marker(self):
        envelope = _project(_read_body(truncated=False, marker=None), "access_read")
        assert envelope.continuation_hint is None
        assert envelope.line_truncated is False

    def test_a_read_tool_never_takes_the_collection_path(self):
        for tool in ("access_read", "access_read_preview",
                     "access_read_range", "access_read_tail"):
            assert collection_continuation_hint(_read_body(), tool) is None
