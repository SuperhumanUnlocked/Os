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
#   T1 guards for the BL-123 measurement harness: the serialization anchors
#   reproduce exactly, the frozen content ceiling gates content and nothing
#   else, the real FastMCP-3 wire is pinned as the framework itself serializes
#   it (sparse annotations, _meta, no invented keys), every diff hazard rule is
#   enforced, capture is complete (four static worker segments + three MCP
#   views), and the workspace-root literal still mirrors worker_loop.py.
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

Two budgets (BL-132 AP-6, SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET): the ceiling
gates `mcp.content`, the Gepetto-controlled tool contract. The framework's own
structure -- sparse annotations, `_meta`, root `additionalProperties` -- is
pinned field by field as an observation, so a FastMCP release that changes it
is a visible finding rather than a failed content gate.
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
# Rebased again at BL-132 AP-6: standalone FastMCP 3 emits a root
# `additionalProperties: false` per tool (accepted as MCP projection truth,
# +435 B) and a `_meta.fastmcp.tags` block (+480 B), while its annotations block
# is SPARSE (1059 B, no null keys) where the SDK-bundled FastMCP 1 harness model
# materialized all five (1749 B). Reshaped at AP-6 WO-4 under the PL policy
# SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET: three MCP views, one of them gated.
# Rebased at BL-150 R1 (FastMCP 3 -> 4): the wire gained a top-level `title` per
# tool, +370 B, and NOTHING else moved -- content and repo_projection are both
# unchanged. PL ruling 2026-09-14 accepted the titles as framework structure
# rather than suppressing them, so they are attributed, not gated.
ANCHOR_MCP_CONTENT = 6766
ANCHOR_MCP_REPO_PROJECTION = 7201
ANCHOR_MCP_WIRE = 9110
ANCHOR_WORKER_TOOLS_BLOCK = 6784

# The framework structure between the gated content and the real wire, by field.
STRUCTURE_TOTAL = 2344
STRUCTURE_ANNOTATIONS = 1059
STRUCTURE_META = 480
STRUCTURE_ADDITIONAL_PROPERTIES = 435
STRUCTURE_TITLE = 370

# Concept section 2.5, frozen. D1 makes these the BL byte ceiling; they never
# move, so an AP-5 measurement stays comparable to the AP-2 baseline. The MCP
# figure is the section 2.5 number UNCHANGED, re-pointed at the content view:
# under FastMCP 1 the projection carried no framework keys, so 6806 was already
# a pure content figure.
CEILING_MCP_CONTENT = 6806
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
# Serialization anchors -- what this tree serves today, exact
# ============================================================================


class TestSerializationAnchors:
    def test_mcp_content_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "mcp", "content")["bytes"] == ANCHOR_MCP_CONTENT

    def test_mcp_repo_projection_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "mcp", "repo_projection")["bytes"] == (
            ANCHOR_MCP_REPO_PROJECTION
        )

    def test_mcp_wire_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "mcp", "wire")["bytes"] == ANCHOR_MCP_WIRE

    def test_worker_tools_block_matches_the_anchor(self, measured: dict) -> None:
        assert _segment(measured, "worker", "tools_block")["bytes"] == (
            ANCHOR_WORKER_TOOLS_BLOCK
        )

    def test_all_anchors_verify_exact(self, measured: dict) -> None:
        assert measure_mod.anchor_failures(measured) == []
        assert all(rec["exact"] for rec in measured["anchor_verification"].values())

    def test_anchor_table_matches_the_asserted_figures(self) -> None:
        # The table `measure` verifies against and the figures this suite
        # asserts are the same numbers, so neither can drift alone.
        assert measure_mod.BASELINE_ANCHORS == {
            ("mcp", "content"): ANCHOR_MCP_CONTENT,
            ("mcp", "repo_projection"): ANCHOR_MCP_REPO_PROJECTION,
            ("mcp", "wire"): ANCHOR_MCP_WIRE,
            ("worker", "tools_block"): ANCHOR_WORKER_TOOLS_BLOCK,
        }

    def test_section_2_5_ceiling_is_frozen(self) -> None:
        # D1: the pre-condensation figures are the BL ceiling and must not be
        # rebased with the anchors — AP-5 compares against these, not against
        # whatever the tree happened to serve last. The MCP number is section
        # 2.5's own 6806, re-pointed at the content view, NOT rebased.
        assert measure_mod.SECTION_2_5_CEILING == {
            ("mcp", "content"): 6806,
            ("worker", "tools_block"): 7038,
        }

    def test_the_ceiling_gates_content_and_never_the_wire(self) -> None:
        # BL-132 AP-6 policy SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET. The wire and
        # the canonical projection carry framework structure no Gepetto source
        # authors; putting either under the ceiling would fail a content gate on
        # a framework release.
        gated = {segment for _channel, segment in measure_mod.SECTION_2_5_CEILING}
        assert "wire" not in gated
        assert "repo_projection" not in gated
        assert measure_mod.PAYLOAD_SEGMENTS["mcp"] == ("content",)

    def test_the_historical_fastmcp1_figures_are_preserved_verbatim(self) -> None:
        # Old BL-123 evidence stays readable in its own terms. These are a
        # record of a framework this tree no longer runs, never a gate.
        assert measure_mod.SECTION_2_5_HISTORICAL_FASTMCP1 == {
            "repo_projection": 6806,
            "annotations_inclusive_wire": 8555,
            "worker_tools_block": 7038,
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

    def test_content_still_has_its_bl_077_headroom(self, measured: dict) -> None:
        # The migration cost 225 B of framework structure and moved no text at
        # all: content is still the BL-077 AP-7.1 figure, 40 B under the frozen
        # ceiling. If this drifts, a content WO moved something.
        content = _segment(measured, "mcp", "content")["bytes"]
        assert CEILING_MCP_CONTENT - content == 40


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


class TestFrameworkStructure:
    def test_structure_is_the_wire_minus_the_content(self, measured: dict) -> None:
        assert measured["mcp_framework_structure"]["total"] == (
            ANCHOR_MCP_WIRE - ANCHOR_MCP_CONTENT
        )
        assert measured["mcp_framework_structure"]["total"] == STRUCTURE_TOTAL

    def test_every_structure_byte_is_attributed_to_a_named_field(
        self, measured: dict
    ) -> None:
        # `unattributed` is the tripwire: it is 0 while every framework field on
        # the wire is one this table names, and becomes a finding the moment
        # FastMCP emits something new. It must never be silently absorbed.
        structure = measured["mcp_framework_structure"]
        assert structure["unattributed"] == 0
        assert structure["annotations"] == STRUCTURE_ANNOTATIONS
        assert structure["_meta"] == STRUCTURE_META
        assert structure["additionalProperties"] == STRUCTURE_ADDITIONAL_PROPERTIES
        assert structure["title"] == STRUCTURE_TITLE
        named = sum(v for k, v in structure.items() if k not in ("total", "unattributed"))
        assert named == structure["total"]

    def test_additional_properties_costs_exactly_its_literal(
        self, measured: dict
    ) -> None:
        # 15 tools x '"additionalProperties":false,'. KEPT on the wire by PL
        # ruling; excluded from content because no Gepetto source authors it.
        assert measured["mcp_framework_structure"]["additionalProperties"] == 15 * len(
            '"additionalProperties":false,'
        )

    def test_meta_costs_exactly_its_literal(self, measured: dict) -> None:
        # 15 tools x ',"_meta":{"fastmcp":{"tags":[]}}' -- an empty tag list on
        # every tool. Observed cost, not stripped (PL ruling); reported as a
        # BL-132 finding rather than optimized here.
        assert measured["mcp_framework_structure"]["_meta"] == 15 * len(
            ',"_meta":{"fastmcp":{"tags":[]}}'
        )

    def test_wire_bytes_are_reported_beside_the_gated_figure(
        self, measured: dict
    ) -> None:
        assert measured["mcp_wire_bytes"] == ANCHOR_MCP_WIRE
        assert measured["channel_payload_bytes"]["mcp"] == ANCHOR_MCP_CONTENT

    def test_structure_is_absent_when_the_wire_segment_is(self, captured: dict) -> None:
        stripped = copy.deepcopy(captured)
        stripped["segments"] = [
            s for s in stripped["segments"] if s["segment"] != "wire"
        ]
        assert measure_mod.measure(stripped)["mcp_framework_structure"] is None


# ============================================================================
# Capture completeness
# ============================================================================


class TestCaptureCompleteness:
    def test_all_four_static_worker_segments_present(self, captured: dict) -> None:
        worker = [s["segment"] for s in captured["segments"] if s["channel"] == "worker"]
        assert worker == list(capture_mod.WORKER_STATIC_SEGMENTS)

    def test_every_mcp_view_is_captured(self, captured: dict) -> None:
        mcp = {s["segment"] for s in captured["segments"] if s["channel"] == "mcp"}
        assert mcp == set(capture_mod.MCP_SEGMENTS)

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

    def test_the_wire_is_what_fastmcp_itself_serializes(self, captured: dict) -> None:
        # The wire view must come out of the framework's own conversion, not out
        # of a hand-assembled model of it. This is the pin that broke under
        # FastMCP 3 before AP-6 WO-4: the old synthetic view invented 690 B of
        # null annotation keys and omitted 480 B of _meta.
        tools = capture_mod.build_mcp_server()
        expected = [
            tool.to_mcp_tool().model_dump(
                by_alias=True, exclude_none=True, mode="json"
            )
            for tool in sorted(tools, key=lambda t: t.name)
        ]
        wire = next(
            s for s in captured["segments"] if s["segment"] == "wire"
        )["content"]
        assert wire == expected

    def test_the_wire_annotations_are_sparse_never_null_padded(
        self, captured: dict
    ) -> None:
        # FastMCP 3 omits an unset hint entirely (`exclude_none`). A key that is
        # not on the real wire must never appear in a measurement -- least of
        # all `title`, which the catalog never sets and which the pre-WO-4
        # harness materialized as null on all 15 tools.
        wire = next(
            s for s in captured["segments"] if s["segment"] == "wire"
        )["content"]
        read_only = {"readOnlyHint", "openWorldHint"}
        write = read_only | {"destructiveHint", "idempotentHint"}
        for entry in wire:
            annotations = entry["annotations"]
            assert None not in annotations.values()
            assert "title" not in annotations
            assert set(annotations) in (read_only, write)
        assert sum(len(e["annotations"]) == 4 for e in wire) == 4

    def test_the_wire_carries_the_framework_meta_block(self, captured: dict) -> None:
        # Observed, not stripped (PL ruling). Every tool carries it and every
        # tag list is empty -- the reported overhead finding.
        wire = next(
            s for s in captured["segments"] if s["segment"] == "wire"
        )["content"]
        assert all(e["_meta"] == {"fastmcp": {"tags": []}} for e in wire)

    def test_content_is_a_strict_sub_view_of_the_real_wire(
        self, captured: dict
    ) -> None:
        # The gated figure must be derived from what the server actually sends,
        # so a content number can never describe a payload nobody serves.
        by_name = {s["segment"]: s["content"] for s in captured["segments"]}
        content, wire = by_name["content"], by_name["wire"]
        assert [e["name"] for e in content] == [e["name"] for e in wire]
        for got, served in zip(content, wire, strict=True):
            assert set(got) == set(capture_mod._CONTENT_WIRE_KEYS)
            assert got["name"] == served["name"]
            assert got["description"] == served["description"]
            assert got["inputSchema"] == {
                k: v
                for k, v in served["inputSchema"].items()
                if k not in capture_mod._FRAMEWORK_SCHEMA_KEYS
            }

    def test_content_excludes_the_framework_schema_key_the_wire_keeps(
        self, captured: dict
    ) -> None:
        by_name = {s["segment"]: s["content"] for s in captured["segments"]}
        assert all(
            e["inputSchema"]["additionalProperties"] is False for e in by_name["wire"]
        )
        assert all(
            "additionalProperties" not in e["inputSchema"]
            for e in by_name["content"]
        )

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
            {"channel": "mcp", "segment": "content", "kind": "json", "bytes": 6766},
            {"channel": "mcp", "segment": "repo_projection", "kind": "json", "bytes": 7201},
            {"channel": "mcp", "segment": "wire", "kind": "json", "bytes": 9110},
            {"channel": "worker", "segment": "tools_block", "kind": "json", "bytes": 7038},
            {
                "channel": "catalog",
                "segment": "param_descriptions",
                "kind": "prose_list",
                "bytes": 1375,
                "count": 34,
            },
        ],
        "channel_payload_bytes": {"worker": 11569, "mcp": 6766},
        "mcp_wire_bytes": 9110,
        "mcp_framework_structure": {
            "total": 2344,
            "annotations": 1059,
            "_meta": 480,
            "title": 370,
            "additionalProperties": 435,
            "unattributed": 0,
        },
    }
    base.update(overrides)
    return base


class TestDiffHazardRules:
    def test_a_measurement_without_the_gated_content_is_refused(self) -> None:
        broken = _measurement()
        broken["segments"] = [
            s for s in broken["segments"] if s["segment"] != "content"
        ]
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1"):
            diff_mod.diff(broken, _measurement())

    def test_a_measurement_without_real_wire_evidence_is_refused(self) -> None:
        # H1b: content is a sub-view of the wire. Without the wire nothing shows
        # the content figure came off a payload a server actually sends.
        broken = _measurement()
        broken["segments"] = [s for s in broken["segments"] if s["segment"] != "wire"]
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1b"):
            diff_mod.diff(_measurement(), broken)

    @pytest.mark.parametrize("bad", [None, "6766", -1, True])
    def test_a_malformed_content_figure_is_refused(self, bad) -> None:
        # Fail closed: a null byte count must never be read as "no change".
        broken = _measurement()
        for segment in broken["segments"]:
            if segment["segment"] == "content":
                segment["bytes"] = bad
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1"):
            diff_mod.diff(_measurement(), broken)

    def test_a_malformed_wire_figure_is_refused(self) -> None:
        broken = _measurement()
        for segment in broken["segments"]:
            if segment["segment"] == "wire":
                segment["bytes"] = None
        with pytest.raises(diff_mod.HazardRuleViolation, match="H1b"):
            diff_mod.diff(_measurement(), broken)

    def test_a_repo_projection_only_measurement_is_refused(self) -> None:
        # The exact mistake H1 exists for: comparing the canonical projection
        # (7 201 B, framework structure included) as if it were the content.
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

    def test_content_wire_and_structure_are_reported_separately(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["mcp_content_bytes"]["baseline"] == 6766
        assert result["mcp_wire_bytes"]["baseline"] == 9110
        assert result["mcp_framework_structure_bytes"]["baseline"] == 2344
        # The gated channel figure is the content, never the wire.
        assert result["channels"]["mcp"]["baseline"] == 6766

    def test_hazard_rules_are_named_in_the_output(self) -> None:
        rules = diff_mod.diff(_measurement(), _measurement())["meta"]["hazard_rules"]
        assert rules["H1_mcp_gated_figure"] == "mcp.content (Gepetto-controlled content)"
        assert rules["H1b_mcp_wire_evidence"] == "mcp.wire (real tools/list payload)"
        assert "34" in rules["H2_param_descriptions"]


class TestDiffVerdict:
    def test_identical_measurements_hold_the_ceiling_at_zero_delta(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["ceiling"]["held"] is True
        assert result["ceiling"]["breached_channels"] == []
        assert all(rec["delta"] == 0 for rec in result["channels"].values())

    def test_a_shrunk_channel_holds_the_ceiling(self) -> None:
        candidate = _measurement()
        candidate["channel_payload_bytes"] = {"worker": 10000, "mcp": 6766}
        result = diff_mod.diff(_measurement(), candidate)
        assert result["ceiling"]["held"] is True
        assert result["channels"]["worker"]["delta"] == -1569

    def test_a_grown_channel_breaches_the_ceiling(self) -> None:
        candidate = _measurement()
        candidate["channel_payload_bytes"] = {"worker": 11570, "mcp": 6766}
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

    def test_both_framework_structures_are_carried_through(self) -> None:
        result = diff_mod.diff(_measurement(), _measurement())
        assert result["mcp_framework_structure"]["baseline"]["total"] == 2344
        assert result["mcp_framework_structure"]["candidate"]["total"] == 2344

    def test_framework_only_growth_is_not_a_content_regression(self) -> None:
        # The case the whole policy exists for: a FastMCP release adds a
        # protocol field, the wire grows, no Gepetto text moved. This must be
        # visible and must NOT breach the ceiling.
        # Synthetic: +160 B of framework growth on top of whatever the current
        # anchor is. The absolutes track the anchor (BL-150 R1: wire 9110,
        # structure 2344); the +160 delta the assertions below check is the
        # scenario and does not move.
        candidate = _measurement()
        for segment in candidate["segments"]:
            if segment["segment"] == "wire":
                segment["bytes"] = ANCHOR_MCP_WIRE + 160
        candidate["mcp_wire_bytes"] = ANCHOR_MCP_WIRE + 160
        candidate["mcp_framework_structure"] = {
            **candidate["mcp_framework_structure"],
            "total": STRUCTURE_TOTAL + 160,
            "unattributed": 160,
        }
        result = diff_mod.diff(_measurement(), candidate)
        assert result["ceiling"]["held"] is True
        assert result["ceiling"]["breached_channels"] == []
        assert result["framework_only_growth"] is True
        assert result["mcp_wire_bytes"]["delta"] == 160
        assert result["mcp_framework_structure_bytes"]["delta"] == 160
        assert result["mcp_content_bytes"]["delta"] == 0

    def test_content_growth_breaches_even_when_the_wire_shrinks(self) -> None:
        candidate = _measurement()
        for segment in candidate["segments"]:
            if segment["segment"] == "content":
                segment["bytes"] = 6800
            if segment["segment"] == "wire":
                segment["bytes"] = 8000
        candidate["channel_payload_bytes"] = {"worker": 11569, "mcp": 6800}
        result = diff_mod.diff(_measurement(), candidate)
        assert result["ceiling"]["held"] is False
        assert result["ceiling"]["breached_channels"] == ["mcp"]
        assert result["framework_only_growth"] is False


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
        assert result["mcp_wire_bytes"]["baseline"] == ANCHOR_MCP_WIRE
        assert result["mcp_content_bytes"]["baseline"] == ANCHOR_MCP_CONTENT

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
        grown["channel_payload_bytes"] = {"worker": 99999, "mcp": 6766}
        candidate.write_text(json.dumps(grown), encoding="utf-8")

        assert diff_mod.main(["--baseline", str(baseline), "--candidate", str(candidate)]) == 1

    def test_diff_exits_two_on_a_hazard_violation(self, tmp_path: Path) -> None:
        baseline = tmp_path / "base.json"
        candidate = tmp_path / "cand.json"
        baseline.write_text(json.dumps(_measurement()), encoding="utf-8")
        broken = _measurement()
        broken["segments"] = [
            s for s in broken["segments"] if s["segment"] != "wire"
        ]
        candidate.write_text(json.dumps(broken), encoding="utf-8")

        assert diff_mod.main(["--baseline", str(baseline), "--candidate", str(candidate)]) == 2
