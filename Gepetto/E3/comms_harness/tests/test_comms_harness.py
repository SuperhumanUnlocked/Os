# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness.Tests"
# FilePath: "Gepetto/E3/comms_harness/tests/test_comms_harness.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   T1 guards for the BL-123 measurement harness: the three section 2.5
#   serialization anchors reproduce exactly, both diff hazard rules are
#   enforced, capture is complete (four static worker segments + the MCP wire),
#   and the workspace-root literal still mirrors worker_loop.py.
# DocID: "gepetto-e3-commsharness-tests-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
#   - "Gepetto.E3.CommsHarness.Measure"
#   - "Gepetto.E3.CommsHarness.Diff"
#   - "Gepetto.E3.CommsHarness.Tokenize"
# DependsOn:
#   - "pip:pytest"
# ---

"""Tests for the E3 comms harness.

The anchors are the point of the suite: the figures this tree serves, reproduced
end-to-end through the live code paths. If one moves without a WO declaring it,
either the payload changed or the harness stopped mirroring it -- both findings.
The frozen section 2.5 ceiling is asserted separately and never rebased.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from Gepetto.E3.comms_harness import capture as capture_mod
from Gepetto.E3.comms_harness import diff as diff_mod
from Gepetto.E3.comms_harness import measure as measure_mod
from Gepetto.E3.comms_harness import tokenize as tokenize_mod

WORKER_LOOP_PATH = (
    capture_mod.REPO_ROOT / "Gepetto" / "EC" / "workerbee" / "worker_loop.py"
)

# What this tree serves today, rebased at BL-123 AP-4a (prompt correction +
# D10 unification) and again at BL-077 AP-7.1 (access_find states its new
# case-insensitive matching: worker +158 B, MCP +125 B; see measure.py for the
# declared reason). Exact-match: an undeclared payload move still fails the gate.
ANCHOR_MCP_REPO_PROJECTION = 6766
ANCHOR_MCP_FULL_WIRE = 8515
ANCHOR_WORKER_TOOLS_BLOCK = 6784

# Concept section 2.5, frozen. D1 makes these the BL byte ceiling; they never
# move, so an AP-5 measurement stays comparable to the AP-2 baseline.
CEILING_MCP_REPO_PROJECTION = 6806
CEILING_MCP_FULL_WIRE = 8555
CEILING_WORKER_TOOLS_BLOCK = 7038


@pytest.fixture(scope="module")
def captured() -> dict:
    """One capture for the whole module -- registration is not cheap."""
    return capture_mod.capture(
        workspace_root=str(capture_mod.REPO_ROOT),
        capture_date="2026-08-08",
    )


@pytest.fixture(scope="module")
def measured(captured: dict) -> dict:
    return measure_mod.measure(captured)


def _segment(measurement: dict, channel: str, segment: str) -> dict:
    for entry in measurement["segments"]:
        if entry["channel"] == channel and entry["segment"] == segment:
            return entry
    raise AssertionError(f"missing segment {channel}.{segment}")


# ============================================================================
# Serialization anchors -- the three section 2.5 figures, exact
# ============================================================================


class TestSerializationAnchors:
    def test_mcp_repo_projection_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "mcp", "repo_projection")["bytes"] == (
            ANCHOR_MCP_REPO_PROJECTION
        )

    def test_mcp_full_wire_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "mcp", "full_wire")["bytes"] == ANCHOR_MCP_FULL_WIRE

    def test_worker_tools_block_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "worker", "tools_block")["bytes"] == (
            ANCHOR_WORKER_TOOLS_BLOCK
        )

    def test_all_three_anchors_verify_exact(self, measured: dict) -> None:
        assert measure_mod.anchor_failures(measured) == []
        assert all(rec["exact"] for rec in measured["anchor_verification"].values())

    def test_anchor_table_matches_the_asserted_figures(self) -> None:
        # The table `measure` verifies against and the figures this suite
        # asserts are the same three numbers, so neither can drift alone.
        assert measure_mod.BASELINE_ANCHORS == {
            ("mcp", "repo_projection"): ANCHOR_MCP_REPO_PROJECTION,
            ("mcp", "full_wire"): ANCHOR_MCP_FULL_WIRE,
            ("worker", "tools_block"): ANCHOR_WORKER_TOOLS_BLOCK,
        }

    def test_section_2_5_ceiling_is_frozen(self) -> None:
        # D1: the pre-condensation figures are the BL ceiling and must not be
        # rebased with the anchors — AP-5 compares against these, not against
        # whatever the tree happened to serve last.
        assert measure_mod.SECTION_2_5_CEILING == {
            ("mcp", "repo_projection"): 6806,
            ("mcp", "full_wire"): 8555,
            ("worker", "tools_block"): 7038,
        }

    def test_every_static_channel_is_at_or_under_the_ceiling(
        self, measured: dict
    ) -> None:
        """The D1 acceptance test, run on every gate."""
        for (channel, segment), ceiling in measure_mod.SECTION_2_5_CEILING.items():
            actual = _segment(measured, channel, segment)["bytes"]
            assert actual <= ceiling, (
                f"{channel}.{segment} = {actual} B exceeds the section 2.5 "
                f"ceiling of {ceiling} B"
            )


class TestFrozenMethod:
    def test_structured_bytes_are_key_order_independent(self) -> None:
        # sort_keys is what makes the method reproducible across builds.
        assert measure_mod.json_bytes({"b": 1, "a": 2}) == measure_mod.json_bytes(
            {"a": 2, "b": 1}
        )

    def test_structured_serialization_has_no_whitespace(self) -> None:
        assert measure_mod.canonical_json({"a": 1, "b": [2, 3]}) == '{"a":1,"b":[2,3]}'

    def test_structured_serialization_escapes_non_ascii(self) -> None:
        # ensure_ascii is part of the frozen method: a non-ASCII char costs its
        # \uXXXX escape, exactly as schema_fingerprint counts it.
        assert measure_mod.json_bytes({"k": "é"}) == len('{"k":"\\u00e9"}')

    def test_prose_bytes_are_utf8_not_characters(self) -> None:
        assert measure_mod.prose_bytes("é") == 2

    def test_prose_list_bytes_sum_without_separator(self) -> None:
        segment = {"kind": capture_mod.KIND_PROSE_LIST, "content": ["ab", "cde"]}
        assert measure_mod.segment_bytes(segment) == 5

    def test_unknown_kind_is_refused(self) -> None:
        with pytest.raises(ValueError, match="unknown segment kind"):
            measure_mod.segment_bytes({"kind": "guess", "content": "x"})


class TestAnnotationsMarginalSplit:
    def test_split_parts_sum_to_the_block_total(self, measured: dict) -> None:
        split = measured["annotations_split"]
        assert split["title_null_share"] + split["remaining_keys"] == (
            split["block_total"]
        )

    def test_block_total_is_the_wire_minus_repo_projection(self, measured: dict) -> None:
        assert measured["annotations_split"]["block_total"] == (
            ANCHOR_MCP_FULL_WIRE - ANCHOR_MCP_REPO_PROJECTION
        )

    def test_title_share_is_the_all_null_title_keys(self, measured: dict) -> None:
        # 15 tools x len('"title":null,') -- every title is null (D7), so the
        # share is pure key overhead and nothing is lost by omitting it.
        assert measured["annotations_split"]["title_null_share"] == 15 * len(
            '"title":null,'
        )

    def test_split_is_absent_when_the_wire_segment_is(self, captured: dict) -> None:
        stripped = copy.deepcopy(captured)
        stripped["segments"] = [
            s for s in stripped["segments"] if s["segment"] != "full_wire"
        ]
        assert measure_mod.measure(stripped)["annotations_split"] is None


# ============================================================================
# Capture completeness
# ============================================================================


class TestCaptureCompleteness:
    def test_all_four_static_worker_segments_present(self, captured: dict) -> None:
        worker = [s["segment"] for s in captured["segments"] if s["channel"] == "worker"]
        assert worker == list(capture_mod.WORKER_STATIC_SEGMENTS)

    def test_mcp_wire_segment_present(self, captured: dict) -> None:
        mcp = {s["segment"] for s in captured["segments"] if s["channel"] == "mcp"}
        assert capture_mod.MCP_WIRE_SEGMENT in mcp

    def test_no_segment_is_empty(self, captured: dict) -> None:
        for segment in captured["segments"]:
            assert segment["content"], f"{segment['channel']}.{segment['segment']} is empty"

    def test_every_segment_declares_a_known_kind(self, captured: dict) -> None:
        known = {
            capture_mod.KIND_PROSE,
            capture_mod.KIND_PROSE_LIST,
            capture_mod.KIND_JSON,
        }
        assert {s["kind"] for s in captured["segments"]} <= known

    def test_capture_is_json_serializable(self, captured: dict) -> None:
        # The CLI writes this out; a non-serializable value must fail here, not
        # after a Spark round trip.
        assert json.loads(json.dumps(captured)) == captured

    def test_meta_records_the_provenance(self, captured: dict) -> None:
        meta = captured["meta"]
        assert meta["capture_date"] == "2026-08-08"
        assert meta["client_id"] == capture_mod.DEFAULT_CLIENT_ID
        assert meta["workspace_root"] == str(capture_mod.REPO_ROOT)
        assert meta["workspace_root_source"] == "explicit"
        assert "git_sha" in meta

    def test_capture_is_deterministic(self) -> None:
        first = capture_mod.capture(workspace_root="/ws", capture_date="2026-08-08")
        second = capture_mod.capture(workspace_root="/ws", capture_date="2026-08-08")
        assert first == second


class TestCaptureMirrorsLiveCodePaths:
    def test_workspace_root_line_mirrors_worker_loop(self) -> None:
        """The harness literal is pinned to worker_loop.py:189.

        This is the one place capture holds model-facing text rather than
        calling for it, so the mirror is asserted rather than trusted.
        """
        source = WORKER_LOOP_PATH.read_text(encoding="utf-8")
        match = re.search(r'workspace_info = f"((?:[^"\\]|\\.)*)"', source)
        assert match, "worker_loop.py no longer assembles workspace_info as an f-string"
        live = match.group(1).encode("utf-8").decode("unicode_escape")
        assert live == capture_mod._WORKSPACE_ROOT_TEMPLATE

    def test_workspace_root_default_comes_from_governance_not_a_constant(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """AP-2f: the captured root must be the one a live run receives.

        S1 answers a worker-self /health with the client's MK-governance root,
        so the harness resolves the same value from the same store. The repo
        root survives only as a fallback for an unprovisioned machine.
        """
        monkeypatch.setattr(
            capture_mod, "governance_workspace_root", lambda _cid: r"D:\Gov_Root"
        )
        assert capture_mod.resolve_workspace_root("internal_2") == (
            r"D:\Gov_Root",
            "mk_governance",
        )

    def test_workspace_root_falls_back_to_the_repo_root(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            capture_mod, "governance_workspace_root", lambda _cid: None
        )
        assert capture_mod.resolve_workspace_root("internal_2") == (
            str(capture_mod.REPO_ROOT),
            "repo_root_fallback",
        )

    def test_governance_read_is_soft_when_the_db_is_absent(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # No provisioned governance DB must not break a capture.
        monkeypatch.setattr(capture_mod, "_GOVERNANCE_DB", tmp_path / "nope.db")
        assert capture_mod.governance_workspace_root("internal_2") is None

    def test_tools_block_uses_the_live_whitelist_not_a_hardcode(
        self, captured: dict
    ) -> None:
        from Gepetto.M2.policy.worker_policy import evaluate_permissions
        from Gepetto.M2.service import load_worker_policy

        allowed = evaluate_permissions(
            load_worker_policy(), client_id=capture_mod.DEFAULT_CLIENT_ID
        ).allowed_tools
        tools = next(
            s for s in captured["segments"] if s["segment"] == "tools_block"
        )["content"]
        # Membership comes from the policy whitelist; ORDER comes from the
        # catalog, because format_openai_tools iterates the canonical dict and
        # filters it. Both are the live projection's, neither is the harness's.
        names = [t["function"]["name"] for t in tools]
        assert sorted(names) == sorted(allowed)
        assert len(names) == 14

    def test_prose_segments_come_from_the_policy_loader(self, captured: dict) -> None:
        from Gepetto.M2.service import load_worker_instructions

        instructions = load_worker_instructions()
        by_name = {s["segment"]: s["content"] for s in captured["segments"]}
        assert by_name["system_prompt"] == instructions["system_prompt"]
        assert by_name["codebase_overview"] == instructions["codebase_overview"]

    def test_repo_projection_is_the_servers_own_projection(self, captured: dict) -> None:
        from Gepetto.EC.file_service.adapters.mcp_adapter import tools_list_projection

        expected = tools_list_projection(capture_mod.build_mcp_server())
        captured_projection = next(
            s for s in captured["segments"] if s["segment"] == "repo_projection"
        )["content"]
        assert captured_projection == expected

    def test_full_wire_is_the_repo_projection_plus_annotations(
        self, captured: dict
    ) -> None:
        by_name = {s["segment"]: s["content"] for s in captured["segments"]}
        wire, repo = by_name["full_wire"], by_name["repo_projection"]
        assert [{k: v for k, v in e.items() if k != "annotations"} for e in wire] == repo
        assert all(set(e["annotations"]) == set(capture_mod._ANNOTATION_KEYS) for e in wire)

    def test_param_descriptions_are_the_34_sweep(self, measured: dict) -> None:
        # The hazard population, fixed at capture time so no consumer can pick
        # the 32-item one by accident.
        assert _segment(measured, "catalog", "param_descriptions")["count"] == 34


# ============================================================================
# Diff hazard rules
# ============================================================================


def _measurement(**overrides) -> dict:
    """A minimal well-formed measurement, mutated per test."""
    base = {
        "meta": {"git_sha": "abc123"},
        "segments": [
            {"channel": "mcp", "segment": "repo_projection", "kind": "json", "bytes": 6806},
            {"channel": "mcp", "segment": "full_wire", "kind": "json", "bytes": 8555},
            {"channel": "worker", "segment": "tools_block", "kind": "json", "bytes": 7038},
            {
                "channel": "catalog",
                "segment": "param_descriptions",
                "kind": "prose_list",
                "bytes": 1375,
                "count": 34,
            },
        ],
        "channel_payload_bytes": {"worker": 11569, "mcp": 8555},
        "annotations_split": {
            "block_total": 1749,
            "title_null_share": 195,
            "remaining_keys": 1554,
        },
    }
    base.update(overrides)
    return base


class TestDiffHazardRules:
    def test_missing_annotations_inclusive_wire_is_refused(self) -> None:
        broken = _measurement()
        broken["segments"] = [
            s for s in broken["segments"] if s["segment"] != "full_wire"
        ]
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1"):
            diff_mod.diff(broken, _measurement())

    def test_a_repo_projection_only_measurement_is_refused(self) -> None:
        # The exact mistake H1 exists for: comparing 6 806 as if it were the wire.
        broken = _measurement()
        broken["segments"] = [
            s for s in broken["segments"] if s["segment"] == "repo_projection"
        ]
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1"):
            diff_mod.diff(_measurement(), broken)

    def test_the_32_item_param_sweep_is_refused(self) -> None:
        broken = _measurement()
        for segment in broken["segments"]:
            if segment["segment"] == "param_descriptions":
                segment["count"] = 32
                segment["bytes"] = 1301
        with pytest.raises(diff_mod.HazardRuleViolation, match="H2"):
            diff_mod.diff(_measurement(), broken)

    def test_any_other_param_population_is_refused(self) -> None:
        broken = _measurement()
        for segment in broken["segments"]:
            if segment["segment"] == "param_descriptions":
                segment["count"] = 35
        with pytest.raises(diff_mod.HazardRuleViolation, match="H2"):
            diff_mod.diff(_measurement(), broken)

    def test_the_wire_figure_is_always_reported(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["mcp_wire_bytes"]["baseline"] == 8555
        assert result["mcp_wire_bytes"]["candidate"] == 8555
        assert result["channels"]["mcp"]["baseline"] == 8555

    def test_hazard_rules_are_named_in_the_output(self) -> None:
        rules = diff_mod.diff(_measurement(), _measurement())["meta"]["hazard_rules"]
        assert rules["H1_mcp_figure"] == "mcp.full_wire (annotations-inclusive)"
        assert "34" in rules["H2_param_descriptions"]


class TestDiffVerdict:
    def test_identical_measurements_hold_the_ceiling_at_zero_delta(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["ceiling"]["held"] is True
        assert result["ceiling"]["breached_channels"] == []
        assert all(rec["delta"] == 0 for rec in result["channels"].values())

    def test_a_shrunk_channel_holds_the_ceiling(self) -> None:
        candidate = _measurement()
        candidate["channel_payload_bytes"] = {"worker": 10000, "mcp": 8555}
        result = diff_mod.diff(_measurement(), candidate)
        assert result["ceiling"]["held"] is True
        assert result["channels"]["worker"]["delta"] == -1569

    def test_a_grown_channel_breaches_the_ceiling(self) -> None:
        candidate = _measurement()
        candidate["channel_payload_bytes"] = {"worker": 11570, "mcp": 8555}
        result = diff_mod.diff(_measurement(), candidate)
        assert result["ceiling"]["held"] is False
        assert result["ceiling"]["breached_channels"] == ["worker"]

    def test_per_segment_deltas_are_reported(self) -> None:
        candidate = _measurement()
        for segment in candidate["segments"]:
            if segment["segment"] == "tools_block":
                segment["bytes"] = 6038
        result = diff_mod.diff(_measurement(), candidate)
        tools = next(s for s in result["segments"] if s["segment"] == "tools_block")
        assert tools["delta"] == -1000
        assert tools["pct"] == pytest.approx(-14.21, abs=0.01)

    def test_a_segment_only_one_side_has_yields_a_null_delta(self) -> None:
        candidate = _measurement()
        candidate["segments"].append(
            {"channel": "worker", "segment": "new_thing", "kind": "prose", "bytes": 10}
        )
        result = diff_mod.diff(_measurement(), candidate)
        added = next(s for s in result["segments"] if s["segment"] == "new_thing")
        assert added == {
            "channel": "worker",
            "segment": "new_thing",
            "baseline": None,
            "candidate": 10,
            "delta": None,
            "pct": None,
        }

    def test_both_annotation_splits_are_carried_through(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["annotations_split"]["baseline"]["block_total"] == 1749
        assert result["annotations_split"]["candidate"]["block_total"] == 1749


# ============================================================================
# Tokenize -- importable without the optional libraries
# ============================================================================


class TestTokenizeIsLazy:
    def test_module_imports_without_transformers(self) -> None:
        # The Windows lane has neither transformers nor tokenizers installed.
        # Importing (and collecting) this module must not need them.
        assert tokenize_mod.TOKENS_SCHEMA_VERSION == 1

    def test_module_scope_does_not_import_the_optional_libraries(self) -> None:
        source = Path(tokenize_mod.__file__).read_text(encoding="utf-8")
        top_level = [
            line
            for line in source.splitlines()
            if re.match(r"^(import|from)\s+(transformers|tokenizers)\b", line)
        ]
        assert top_level == [], f"optional libraries imported at module scope: {top_level}"

    def test_a_missing_tokenizer_dir_is_a_clean_stop(self, tmp_path: Path) -> None:
        with pytest.raises(tokenize_mod.TokenizerUnavailable, match="not a directory"):
            tokenize_mod.load_tokenizer(tmp_path / "nope")

    def test_segment_text_matches_the_frozen_serialization(self, captured: dict) -> None:
        # Bytes and tokens must describe the same string, or their ratio is
        # meaningless.
        tools = next(s for s in captured["segments"] if s["segment"] == "tools_block")
        text = tokenize_mod.segment_text(tools)
        assert len(text.encode("utf-8")) == measure_mod.segment_bytes(tools)

    def test_segment_text_covers_every_captured_kind(self, captured: dict) -> None:
        for segment in captured["segments"]:
            assert isinstance(tokenize_mod.segment_text(segment), str)


# ============================================================================
# CLI wiring
# ============================================================================


class TestCommandLine:
    def test_capture_measure_diff_round_trip(self, tmp_path: Path) -> None:
        segments = tmp_path / "segments.json"
        measurement = tmp_path / "measurement.json"
        diff_out = tmp_path / "diff.json"

        assert capture_mod.main(["--out", str(segments)]) == 0
        assert measure_mod.main(["--segments", str(segments), "--out", str(measurement)]) == 0
        assert (
            diff_mod.main(
                [
                    "--baseline",
                    str(measurement),
                    "--candidate",
                    str(measurement),
                    "--out",
                    str(diff_out),
                ]
            )
            == 0
        )

        result = json.loads(diff_out.read_text(encoding="utf-8"))
        assert result["ceiling"]["held"] is True
        assert result["mcp_wire_bytes"]["baseline"] == ANCHOR_MCP_FULL_WIRE

    def test_measure_stops_on_an_anchor_mismatch(self, tmp_path: Path) -> None:
        payload = capture_mod.capture(workspace_root="/ws", capture_date="2026-08-08")
        for segment in payload["segments"]:
            if segment["segment"] == "tools_block":
                segment["content"] = segment["content"][:2]
        segments = tmp_path / "drifted.json"
        segments.write_text(json.dumps(payload), encoding="utf-8")

        assert measure_mod.main(["--segments", str(segments)]) == 2
        assert measure_mod.main(["--segments", str(segments), "--no-verify-anchors"]) == 0

    def test_diff_exits_nonzero_on_a_breached_ceiling(self, tmp_path: Path) -> None:
        baseline = tmp_path / "base.json"
        candidate = tmp_path / "cand.json"
        baseline.write_text(json.dumps(_measurement()), encoding="utf-8")
        grown = _measurement()
        grown["channel_payload_bytes"] = {"worker": 99999, "mcp": 8555}
        candidate.write_text(json.dumps(grown), encoding="utf-8")

        assert diff_mod.main(["--baseline", str(baseline), "--candidate", str(candidate)]) == 1

    def test_diff_exits_two_on_a_hazard_violation(self, tmp_path: Path) -> None:
        baseline = tmp_path / "base.json"
        candidate = tmp_path / "cand.json"
        baseline.write_text(json.dumps(_measurement()), encoding="utf-8")
        broken = _measurement()
        broken["segments"] = [
            s for s in broken["segments"] if s["segment"] != "full_wire"
        ]
        candidate.write_text(json.dumps(broken), encoding="utf-8")

        assert diff_mod.main(["--baseline", str(baseline), "--candidate", str(candidate)]) == 2
