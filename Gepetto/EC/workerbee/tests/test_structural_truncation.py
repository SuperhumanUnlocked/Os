# ---
# Header_Standard: "V1.4"
# Title: "S5 Structural Tool-Result Truncation Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.StructuralTruncation"
# FilePath: "Gepetto/EC/workerbee/tests/test_structural_truncation.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   AP-4t regression guards. Pins the 30B-B1 failure shut: an oversized tool
#   body is cut structurally, never as a serialized string, so the envelope
#   stays parseable, the tool's completeness metadata survives, and the model
#   receives raw_truncated / original_chars / delivered_chars plus a notice
#   rendered from them.
# DocID: "wb-test-structural-truncation-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolResultProjection"
# DependsOn:
#   - "pip:pytest"
# ---

"""Structural truncation of tool results (BL-123 AP-4t).

The defect these tests close, from the AP-2 baseline: a 26 401-char
`access_tree` body was cut at 12 000 chars of *serialized JSON*. Because every
list-shaped tool body places its completeness metadata AFTER the list, the cut
deleted exactly the fields saying whether the result was complete, and handed
the model a JSON fragment that terminated mid-token yet read like a finished
listing. The model concluded the missing entries did not exist -- the correct
reading of that payload, which is why it was classified a taught falsehood
rather than a model error.
"""

from __future__ import annotations

import json

import pytest

from Gepetto.EC.workerbee.result_envelope import ProcessingStage
from Gepetto.EC.workerbee.tool_result_projection import (
    _MAX_RESULTS_CEILING,
    envelope_to_result,
    fit_payload_to_budget,
    llm_tool_content,
    render_incomplete_notice,
    success_envelope_from_200,
)

BUDGET = 12000


def _tree_body(nodes: int) -> str:
    """An access_tree body shaped exactly like file_ops.directory_tree returns:
    the big list FIRST, the completeness scalars LAST."""
    return json.dumps({
        "path": ".",
        "tree": [
            {"name": f"entry_{i:04d}", "path": f"dir/entry_{i:04d}", "type": "file",
             "size": 1024 + i}
            for i in range(nodes)
        ],
        "entry_count": nodes,
        "max_depth": 3,
        "max_entries": 1000,
    }, ensure_ascii=False)


@pytest.fixture(scope="module")
def b1_body() -> str:
    """A tree body in the 30B-B1 size class (>26 000 chars)."""
    body = _tree_body(330)
    assert len(body) > 26000, f"fixture too small: {len(body)}"
    return body


# ============================================================================
# The 30B-B1 regression
# ============================================================================


class TestB1Regression:
    def test_budget_is_respected(self, b1_body: str) -> None:
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        assert len(env.data) <= BUDGET

    def test_delivered_payload_is_still_valid_json(self, b1_body: str) -> None:
        """The heart of it: the old cut produced a fragment ending mid-token."""
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        parsed = json.loads(env.data)          # would raise on the old shape
        assert isinstance(parsed, dict)

    def test_completeness_metadata_survives_the_cut(self, b1_body: str) -> None:
        """These four scalars sit AFTER the list in the real body, so the old
        char cut deleted every one of them."""
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        parsed = json.loads(env.data)
        assert parsed["entry_count"] == 330
        assert parsed["max_depth"] == 3
        assert parsed["max_entries"] == 1000

    def test_the_payload_list_is_what_shrank(self, b1_body: str) -> None:
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        parsed = json.loads(env.data)
        assert 0 < len(parsed["tree"]) < 330
        # Surviving nodes are whole objects, not a truncated last element.
        for node in parsed["tree"]:
            assert set(node) == {"name", "path", "type", "size"}

    def test_the_count_disagreeing_with_the_list_is_the_signal(
        self, b1_body: str
    ) -> None:
        """entry_count still says 330 while the list is shorter. That mismatch
        is machine-detectable; the old shape offered nothing to compare."""
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        parsed = json.loads(env.data)
        assert parsed["entry_count"] > len(parsed["tree"])

    def test_stage_and_counts_are_recorded(self, b1_body: str) -> None:
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        assert env.processing_stage == ProcessingStage.RAW_TRUNCATED.value
        assert env.original_chars == len(b1_body)
        assert env.delivered_chars == len(env.data)
        assert env.delivered_chars < env.original_chars

    def test_the_model_sees_the_structured_signal_and_the_notice(
        self, b1_body: str
    ) -> None:
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        lean = llm_tool_content(envelope_to_result(env))

        assert lean["raw_truncated"] is True
        assert lean["original_chars"] == len(b1_body)
        assert lean["delivered_chars"] == len(env.data)
        assert lean["notice"] == render_incomplete_notice(
            lean["delivered_chars"], lean["original_chars"]
        )
        # ...and the payload it sees is still parseable.
        json.loads(lean["data"])

    def test_no_notice_text_is_embedded_in_the_payload(self, b1_body: str) -> None:
        """The old path appended '[NOTICE: Result truncated ...]' INTO data,
        which is what made the payload unparseable."""
        env = success_envelope_from_200(b1_body, "access_tree", "tc-1", BUDGET)
        assert "NOTICE" not in env.data
        assert "truncated from" not in env.data


# ============================================================================
# The notice is a projection, not a second truth
# ============================================================================


class TestNoticeIsRenderedFromTheFields:
    def test_exact_wording(self) -> None:
        assert render_incomplete_notice(12000, 26401) == (
            "Result incomplete: 12000 of 26401 chars delivered. "
            "Narrow the scope and fetch again."
        )

    def test_it_carries_no_epistemic_clause(self) -> None:
        """Absence semantics belong to the system prompt; the notice is
        action-only, so the two cannot drift into contradicting each other."""
        text = render_incomplete_notice(1, 2).lower()
        for banned in ("prove", "proof", "absence", "does not exist", "missing"):
            assert banned not in text

    def test_the_notice_tracks_the_fields(self) -> None:
        """Change the numbers, the sentence changes -- it is derived, not stored."""
        assert render_incomplete_notice(5, 9) != render_incomplete_notice(6, 9)

    def test_absent_when_nothing_was_cut(self) -> None:
        small = json.dumps({"path": ".", "files": [], "total_items": 0})
        env = success_envelope_from_200(small, "access_list", "tc-2", BUDGET)
        lean = llm_tool_content(envelope_to_result(env))
        assert "notice" not in lean
        assert "raw_truncated" not in lean
        assert env.processing_stage == ProcessingStage.RAW.value


# ============================================================================
# Per-tool payload validity
# ============================================================================


def _search_capped_body(max_results: int) -> dict:
    """An access_search_content body shaped exactly like
    file_ops.search_content returns it on a cut: exactly max_results matches in
    the producer's own match shape, and -- because the producer never counts
    past its cap -- total_matches None with total_matches_known False. Since
    BL-128 AP-2 the cut is also recorded as the producer's `reduction` event,
    which is what the Worker reads."""
    matches = [
        {"path": f"pkg/mod_{i:03d}.py", "line_number": i + 1,
         "line_content": f"    needle = resolve_{i}(context)",
         "context_before": [f"def handler_{i}(context):", "    # lookup"],
         "context_after": ["    return needle", ""]}
        for i in range(max_results)
    ]
    return {
        "path": ".", "query": "needle", "matches": matches,
        "match_count": max_results, "files_searched": 50, "files_skipped": 2,
        "total_matches": None, "total_matches_known": False,
        "reduction": {"events": [{
            "stage": "tool", "reason": "result_limit", "unit": "matches",
            "limit": max_results, "delivered": max_results,
        }]},
    }


_TOOL_BODIES = {
    "access_tree": {
        "path": ".", "tree": [{"name": f"n{i}", "path": f"p{i}", "type": "file",
                               "size": i} for i in range(400)],
        "entry_count": 400, "max_depth": 3, "max_entries": 1000,
    },
    "access_find": {
        "path": ".", "pattern": "*.py", "type": "any",
        "matches": [f"some/dir/file_{i:04d}.py" for i in range(700)],
        "match_count": 700,
        "reduction": {"events": [{"stage": "tool", "reason": "result_limit",
                                  "unit": "matches", "limit": 100,
                                  "delivered": 700}]},
        "scanned_entries": 1000,
    },
    "access_search_content": _search_capped_body(_MAX_RESULTS_CEILING),
    "access_list": {
        "path": ".",
        "files": [{"name": f"f{i}.py", "path": f"f{i}.py", "type": "file",
                   "size": i} for i in range(300)],
        "directories": [{"name": f"d{i}", "path": f"d{i}", "type": "directory"}
                        for i in range(200)],
        "total_items": 500,
    },
    "access_read_multi": {
        "status": "success",
        "results": [{"path": f"f{i}.py", "status": "success",
                     "content": "line\n" * 20} for i in range(120)],
        "total_requested": 120, "total_success": 120,
    },
}


@pytest.mark.parametrize("tool", sorted(_TOOL_BODIES))
class TestPerToolValidity:
    def test_body_fits_and_stays_valid_json(self, tool: str) -> None:
        body = json.dumps(_TOOL_BODIES[tool], ensure_ascii=False)
        assert len(body) > BUDGET, f"{tool} fixture is not over budget"
        env = success_envelope_from_200(body, tool, "tc", BUDGET)
        assert len(env.data) <= BUDGET
        json.loads(env.data)

    def test_every_scalar_field_survives(self, tool: str) -> None:
        original = _TOOL_BODIES[tool]
        body = json.dumps(original, ensure_ascii=False)
        parsed = json.loads(success_envelope_from_200(body, tool, "tc", BUDGET).data)
        for key, value in original.items():
            if isinstance(value, list):
                continue
            if key == "reduction":
                # Consumed by the Worker, never forwarded (BL-128 AP-3).
                assert key not in parsed
                continue
            assert parsed[key] == value, f"{tool}.{key} lost in the cut"


# ============================================================================
# A truncated search in the producer's real shape drives its continuation hint
# ============================================================================


class TestTruncatedSearchContinuation:
    """The producer never counts past its cap, so a cut search arrives with
    total_matches None. That real body -- not a known-total fixture it cannot
    emit -- must yield the hint, and the hint must not advise raising a
    max_results that is already at its ceiling."""

    def test_below_the_ceiling_advises_raising_max_results(self) -> None:
        body = json.dumps(_search_capped_body(20), ensure_ascii=False)
        env = success_envelope_from_200(body, "access_search_content", "tc", BUDGET)
        assert env.continuation_hint == (
            "Showing 20 matches; the result cap was reached and more exist. "
            "Raise max_results, or narrow path or file_pattern, to see the rest."
        )

    def test_at_the_ceiling_advises_narrowing_only(self) -> None:
        """The ceiling body is also over the Worker budget, so the chain is
        tool result_limit + Worker structural cut: the tool's count is stated
        as RETURNED and the visible share is stated separately."""
        ceiling = _MAX_RESULTS_CEILING
        body = json.dumps(_search_capped_body(ceiling), ensure_ascii=False)
        env = success_envelope_from_200(body, "access_search_content", "tc", BUDGET)
        assert env.processing_stage == ProcessingStage.RAW_TRUNCATED.value
        visible = len(json.loads(env.data)["matches"])
        assert env.continuation_hint == (
            f"Returned {ceiling} matches; the result cap was reached and more "
            "exist, and max_results is already at its maximum. Narrow path, "
            "file_pattern, or query to see the rest. "
            f"Only {visible} of the {ceiling} returned matches fit the result "
            "limit and are shown."
        )
        assert "raise" not in env.continuation_hint.lower()


# ============================================================================
# fit_payload_to_budget directly
# ============================================================================


class TestFitPayloadToBudget:
    def test_under_budget_is_returned_byte_identical(self) -> None:
        body = json.dumps({"a": 1, "items": [1, 2, 3]})
        assert fit_payload_to_budget(body, 10_000) == body

    def test_every_payload_list_shrinks_by_the_same_fraction(self) -> None:
        """One keep-fraction across all lists, not widest-first.

        access_list carries `files` AND `directories`; a widest-first rule
        emptied one and left the other whole, so the model saw an unbalanced
        sample of a directory it was told to explore.
        """
        parsed = json.loads(fit_payload_to_budget(json.dumps({
            "alpha": [f"a{i}" for i in range(300)],
            "beta": [f"b{i}" for i in range(300)],
        }), 2000))
        assert len(parsed["alpha"]) == len(parsed["beta"])
        assert 0 < len(parsed["alpha"]) < 300

    def test_a_small_list_beside_a_large_one_keeps_a_representative(self) -> None:
        """Proportional rounding would zero the small list; the floor stops it
        reading as 'this field is empty' instead of 'shortened'."""
        parsed = json.loads(fit_payload_to_budget(json.dumps({
            "small": ["x"] * 5,
            "huge": ["y" * 50] * 400,
        }), 2000))
        assert len(parsed["small"]) >= 1
        assert len(parsed["huge"]) < 400

    def test_unparseable_body_is_returned_unchanged(self) -> None:
        # No structure to shrink -- and cutting the string is the thing this
        # function exists to prevent, so it must not "fall back" to that.
        assert fit_payload_to_budget("not json at all", 4) == "not json at all"

    def test_non_dict_json_is_returned_unchanged(self) -> None:
        assert fit_payload_to_budget("[1, 2, 3]", 2) == "[1, 2, 3]"

    def test_scalar_only_body_over_budget_stays_valid(self) -> None:
        """Nothing to drop: a valid envelope slightly over budget beats a
        broken one, because validity is the guarantee the model depends on."""
        body = json.dumps({"note": "z" * 500})
        out = fit_payload_to_budget(body, 100)
        assert json.loads(out)["note"] == "z" * 500

    def test_result_is_always_parseable_across_budgets(self) -> None:
        body = json.dumps({
            "matches": [f"path/to/file_{i}.py" for i in range(500)],
            "match_count": 500,
            "complete": False,
        })
        for budget in (200, 1000, 5000, 20_000):
            parsed = json.loads(fit_payload_to_budget(body, budget))
            assert parsed["match_count"] == 500
            assert parsed["complete"] is False


# ============================================================================
# Single-file reads: content is the payload
# ============================================================================


class TestSingleFileReads:
    def _read_body(self, chars: int) -> str:
        return json.dumps({
            "content": "x" * chars,
            "lines_returned": 10,
            "total_lines": 10,
        })

    def test_content_is_cut_without_an_embedded_notice(self) -> None:
        env = success_envelope_from_200(
            self._read_body(20_000), "access_read", "tc", BUDGET
        )
        assert len(env.data) == BUDGET
        assert "NOTICE" not in env.data
        assert env.processing_stage == ProcessingStage.RAW_TRUNCATED.value

    def test_line_metadata_and_hint_survive(self) -> None:
        env = success_envelope_from_200(
            self._read_body(20_000), "access_read", "tc", BUDGET
        )
        lean = llm_tool_content(envelope_to_result(env))
        assert lean["total_lines"] == 10
        assert lean["content_char_truncated"] is True
        assert "access_read_range" in lean["continuation_hint"]
        assert lean["raw_truncated"] is True
        assert lean["notice"].startswith("Result incomplete:")

    def test_small_read_is_untouched(self) -> None:
        env = success_envelope_from_200(
            self._read_body(100), "access_read", "tc", BUDGET
        )
        assert env.data == "x" * 100
        assert env.processing_stage == ProcessingStage.RAW.value
