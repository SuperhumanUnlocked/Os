# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness Measure"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness.Measure"
# FilePath: "Gepetto/E3/comms_harness/measure.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Byte accounting over a captured segments JSON by one frozen serialization
#   method, verified against the baseline anchors on every run. Gates
#   Gepetto-controlled content against its channel budget -- a governed
#   per-tool growth formula on both channels since R6; reports FastMCP
#   framework structure and the real tools/list total as non-gating
#   observations. A mismatched anchor stops the run; the method never moves to
#   fit a figure.
# DocID: "gepetto-e3-commsharness-measure-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
# DependsOn: []
# ---

"""Byte measurement for the BL-123 communication budget.

The frozen method (concept section 2.5, identical to `schema_fingerprint()` in
`mcp_adapter.py`):

  structured content   len(json.dumps(obj, sort_keys=True,
                                      separators=(",", ":"),
                                      ensure_ascii=True).encode("utf-8"))
  prose content        len(s.encode("utf-8"))

The method is the contract, not the figures. It is verified once per run
against the baseline anchors; a mismatch is a STOP -- report it and find what
moved in the payload. Never adjust the method to reproduce an anchor.

An anchor is OBSERVED TRUTH (PL R1, 2026-09-15): it records what the tree
serves and rebases with the commit that changes it. A CEILING is the budget
decision, and only it can refuse growth. Conflating the two is what made a
single authorized tool look like a governance breach in BL-084 WO-1-B.

Two budgets, one wire (BL-132 AP-6, PL policy SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET):

  GATED     `mcp.content` and the worker segments, against SECTION_2_5_CEILING
            -- both now governed growth budgets (R3' and R6).
            This is the Gepetto-controlled tool contract -- the only thing a
            content WO can move, and the only thing BL-123 exists to guard.
  OBSERVED  framework structure (`mcp_framework_structure`) and the real
            `tools/list` total (`mcp_wire_bytes`). Reported per field, never
            gated: no Gepetto source authors them, so their growth is a fact to
            record, not a content regression to fail on.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from Gepetto.E3.comms_harness.capture import (
    CHANNEL_MCP,
    CHANNEL_WORKER,
    KIND_JSON,
    KIND_PROSE,
    KIND_PROSE_LIST,
    MCP_CONTENT_SEGMENT,
    MCP_REPO_PROJECTION_SEGMENT,
    MCP_WIRE_SEGMENT,
    WORKER_STATIC_SEGMENTS,
)

MEASUREMENT_SCHEMA_VERSION = 1

# The CURRENT declared figures the harness verifies itself against, and the
# budget each gated channel must stay under. Two tables, deliberately:
#
#   BASELINE_ANCHORS  what this tree serves today, across all three MCP views.
#                     Exact-match, so a payload change that nobody declared, or
#                     a harness that stopped mirroring the assembly, still stops
#                     the run.
#   SECTION_2_5_CEILING  the budget each channel is gated on. BOTH rows are
#                     governed growth budgets since R6 (the worker row was
#                     frozen under R2 until then); each derivation sits at the
#                     table.
#
# Rebased at BL-123 AP-3 (deletion wave), AP-4a (D10 unification). Rebase this
# table ONLY with a WO that changes model-facing text, and record the reason.
#
# Rebased at BL-077 AP-7.1 (WO: three quick fixes). Reason: access_find changed
# behaviour -- it now matches case-insensitively -- and the model cannot infer a
# fold from a glob, so the worker text and the `pattern` param both had to state
# it. Growth is one declared sentence on each channel: worker +158 B, MCP +125 B
# (the MCP projection dropped "Returns matching relative paths." under the D10
# reduction rule, so it grew less than the worker text). All figures stay under
# SECTION_2_5_CEILING, which did not move -- but MCP content headroom is now
# only 40 B, so the next model-facing addition on that channel needs a byte
# budget checked in advance.
#
# Rebased at BL-132 AP-6 (MCP presentation boundary: SDK-bundled FastMCP 1 ->
# standalone FastMCP 3), and the MCP rows RESHAPED at AP-6 WO-4 under the PL
# policy SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET. What the migration actually did,
# measured against the real stdio wire (WO-3):
#
#   content    6806 -> 6766  (-40)   no model-facing text moved at all; this is
#                                    still the BL-077 AP-7.1 figure
#   structure  1749 -> 1974  (+225)  annotations 1059 + additionalProperties 435
#                                    + _meta 480
#   real wire  8555 -> 8740  (+185)  = -40 + 225
#
# The pre-WO-4 anchor `mcp.full_wire = 8950` measured an object no server has
# ever sent: it invented 690 B of null annotation keys FastMCP 3 omits and
# dropped the 480 B of `_meta` it emits. That segment is retired, not rebased.
#
# The apparent ceiling breach was entirely structural. Content never regressed,
# so the ceiling gates content and only content from here on.
#
# Rebased again at FastMCP 3 -> 4, and the same way -- structure moved, content
# did not:
#
#   content    6766 -> 6766  (+0)
#   repo proj  7201 -> 7201  (+0)
#   structure  1974 -> 2344  (+370)  annotations 1059 + additionalProperties 435
#                                    + _meta 480 + title 370
#   real wire  8740 -> 9110  (+370)
#
# REASON, recorded at the anchor: FastMCP 4 top-level tool title, 15
# deterministic display titles derived from canonical names (BL-150 R1).
# The derivation is FastMCP's, not ours, so a later release changing it must
# fail loudly rather than drift: test_mcp_manifest_pilot.py
# ::test_wire_title_is_the_humanized_canonical_name pins the rule on all 15.
# Ruling D14 accepted the titles rather than suppressing them, which is why
# they are attributed here and why D6 title suppression in the adapter still
# governs inputSchema only.
# Rebased at BL-084 AP-1 (WO-1-C). Reason: the MCP channel gained one tool,
# access_edit_range -- a stale-safe line-range edit, authorized by the BL-084
# concept. Under the PL ruling of 2026-09-15 (R1) anchors are OBSERVED TRUTH:
# they rebase mechanically with the commit that changes content, and carry no
# budget meaning of their own. The budget question is the ceiling below.
#
#   content          6766 -> 7604  (+838)  the new tool's authored contract
#   repo_projection  7201 -> 8068  (+867)
#   wire             9110 -> 10142 (+1032) content + its framework structure
#   tools_block      6784 -> 6784  (unchanged)
#
# Rebased again at BL-084 AP-3 (WO-3-C), where the BL finishes what it
# authorized: access_move joins the MCP channel, and BOTH new tools are granted
# the WORKER channel under PL R7. Every row moves, including the one that has
# not moved all BL:
#
#   content          7604 -> 8321  (+717)  access_move's authored contract
#   repo_projection  8068 -> 8814  (+746)
#   wire            10142 -> 11047 (+905)  content + its framework structure
#   tools_block      6784 -> 8399  (+1615) BOTH tools, first time on this channel
#
# The tools_block row is the one to read twice. It stayed flat through AP-1 and
# AP-2 because the worker grant was withheld -- the catalog cannot widen a
# governed surface on its own -- so this is the whole BL's worker cost arriving
# in one commit, against the ceiling R6 raised for exactly it.
#
# Rebased at BL-128 AP-4 (WO-4-B, D11/D13): access_search_content.file_pattern
# now states its case policy ("matched case-insensitively, " = 28 B), served on
# both channels. No tool, schema shape or ceiling moved:
#
#   content          8321 -> 8349  (+28)
#   repo_projection  8814 -> 8842  (+28)
#   wire            11047 -> 11075 (+28)
#   tools_block      8399 -> 8427  (+28)
#
# Rebased at BL-128 AP-7 (WO-7-B, D13): the MCP-only access_tree
# exclude_patterns default gained ".venv" (+8 B, `,".venv"`). The worker channel
# does not expose that parameter, so tools_block did not move:
#
#   content          8349 -> 8357  (+8)
#   repo_projection  8842 -> 8850  (+8)
#   wire            11075 -> 11083 (+8)
#   tools_block      8427 -> 8427  (+0)
BASELINE_ANCHORS: dict[tuple[str, str], int] = {
    (CHANNEL_MCP, MCP_CONTENT_SEGMENT): 8357,
    (CHANNEL_MCP, MCP_REPO_PROJECTION_SEGMENT): 8850,
    (CHANNEL_MCP, MCP_WIRE_SEGMENT): 11083,
    (CHANNEL_WORKER, "tools_block"): 8427,
}

# Concept section 2.5, live-verified 2026-08-08, superseded for the MCP row by
# the PL ruling of 2026-09-15 (below). The 6806 figure did not change meaning --
# it is still the pure-content base, and is still the section 2.5 number -- but
# it is now the BASE of a growth formula rather than the ceiling itself.
#
# Under SDK-bundled FastMCP 1 the projection carried no framework keys at all,
# so 6806 was already a pure content figure; that is why it survives as the base
# unmoved and AP-5 stays comparable to AP-2.
#
# The section 2.5 wire figure (8555) is NOT a gate. It was measured against a
# framework this tree no longer runs, and its structural component moved for
# reasons no Gepetto source controls. It is preserved as history below.
#
# --- the two ceilings now answer two different questions (PL, 2026-09-15) ----
#
# BL-123 froze one figure per channel and called both "the ceiling". BL-084
# showed that conflated two unlike budgets: adding ONE authorized tool breached
# the MCP row while the worker row still had 254 B spare. The replacement
# ruling splits them by what each is actually protecting.
#
#   R2  worker.tools_block = HARD CONSUMER-CAPACITY budget. Stays 7038 B. It
#       bounds what a worker's context can carry, so raising it needs consumer
#       evidence and its own ruling -- not a WO that happens to want the room.
#
#   R6  (2026-09-15, SUPERSEDES R2) worker.tools_block = GOVERNED GROWTH
#       budget, the same shape as R3'. The "hard" label is withdrawn, and the
#       consumer evidence R2 asked for is what withdrew it: WO-3-A M8 traced
#       7038 to the pre-condensation tools block measured on 2026-08-08 and
#       found no consumer derivation behind it anywhere in the tree, then
#       measured the consumer it was supposed to be protecting -- a 32 768
#       token worker context, of which the tools block is 4.6 % today and
#       6.5 % with both BL-084 tools granted. A budget defended as capacity
#       was bounding 6.5 % of it.
#
#           ceiling = WORKER_TOOLS_BLOCK_BASE + PER_TOOL_ALLOWANCE * (granted)
#
#       BL-084 grants two (access_edit_range, access_move), so this BL's
#       ceiling is 7038 + 850*2 = 8738 B. The base is the frozen R2 figure,
#       unmoved: as on the MCP row, growth is granted per authorized tool and
#       never by rebasing the floor.
#
#   R3' mcp.content = GOVERNED GROWTH budget, not a frozen figure. A concept
#       that authorizes new MCP tools buys room for them, and nothing else:
#
#           ceiling = MCP_CONTENT_BASE + PER_TOOL_ALLOWANCE * (authorized tools)
#
#       BL-084 authorizes two (access_edit_range, access_move), so this BL's
#       ceiling is 6806 + 850*2 = 8506 B. The base is the BL-123 section 2.5
#       figure, unmoved: growth is granted per authorized tool, never by
#       rebasing the floor everything else is measured against.
#
#       The allowance is 850 B, corrected from the 600 B first proposed. BL-084
#       measured why: a six-parameter tool costs 472 B of STRUCTURE -- parameter
#       names, types, a declared length bound, the required list -- before a
#       word of description is written. A 600 B allowance left 128 B for a tool
#       description and six parameter descriptions together, so it did not bound
#       verbosity, it bounded arity. 850 B leaves room for a documented tool of
#       this shape while still refusing a verbose one.
#
# The formula is expressed, not pre-computed, so the next BL states its own
# tool count rather than inheriting a number whose derivation has gone quiet.
MCP_CONTENT_BASE = 6806
WORKER_TOOLS_BLOCK_BASE = 7038
PER_TOOL_ALLOWANCE = 850
BL_084_AUTHORIZED_MCP_TOOLS = 2
# The worker count is stated separately from the MCP one on purpose. They are
# equal today only because BL-084 ended up granting both tools on both
# channels; a BL that authorizes an MCP tool without a worker grant (which is
# exactly what AP-1 did, for a whole BL) must not silently buy worker room.
BL_084_GRANTED_WORKER_TOOLS = 2

SECTION_2_5_CEILING: dict[tuple[str, str], int] = {
    (CHANNEL_MCP, MCP_CONTENT_SEGMENT): (
        MCP_CONTENT_BASE + PER_TOOL_ALLOWANCE * BL_084_AUTHORIZED_MCP_TOOLS
    ),
    (CHANNEL_WORKER, "tools_block"): (
        WORKER_TOOLS_BLOCK_BASE + PER_TOOL_ALLOWANCE * BL_084_GRANTED_WORKER_TOOLS
    ),
}

# Historical record, never a gate: the section 2.5 figures exactly as BL-123
# froze them on 2026-08-08 under SDK-bundled FastMCP 1. Kept so the old
# measurements stay readable in their own terms; a FastMCP-3 measurement is not
# comparable to the wire row and must not be diffed against it.
SECTION_2_5_HISTORICAL_FASTMCP1: dict[str, int] = {
    "repo_projection": 6806,
    "annotations_inclusive_wire": 8555,
    "worker_tools_block": 7038,
}

# What each channel is GATED on, so totals never double-count. The MCP channel
# is gated on `content` alone: `repo_projection` and `wire` are super-views that
# carry framework structure no Gepetto source authors. The catalog channel is a
# content source, not a wire: per-item figures only.
PAYLOAD_SEGMENTS: dict[str, tuple[str, ...]] = {
    CHANNEL_WORKER: WORKER_STATIC_SEGMENTS,
    CHANNEL_MCP: (MCP_CONTENT_SEGMENT,),
}

# Top-level `tools/list` keys FastMCP owns, and the root inputSchema key it
# emits, each reported as its own structure line.
# `title` is framework-owned like the other two -- nothing in this repository
# declares it -- so it is attributed, not gated. See the anchor block above.
_STRUCTURE_TOP_LEVEL_KEYS: tuple[str, ...] = ("annotations", "_meta", "title")
_STRUCTURE_SCHEMA_KEYS: tuple[str, ...] = ("additionalProperties",)


class AnchorMismatch(Exception):
    """A baseline anchor did not reproduce. Stop and report; do not re-tune."""


# ============================================================================
# The frozen method
# ============================================================================


def canonical_json(obj: Any) -> str:
    """The one serialization BL-123 measures structured content in."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def json_bytes(obj: Any) -> int:
    return len(canonical_json(obj).encode("utf-8"))


def prose_bytes(text: str) -> int:
    return len(text.encode("utf-8"))


def segment_bytes(segment: dict[str, Any]) -> int:
    """Bytes for one captured segment, dispatched on its declared kind."""
    kind, content = segment["kind"], segment["content"]
    if kind == KIND_PROSE:
        return prose_bytes(content)
    if kind == KIND_PROSE_LIST:
        return sum(prose_bytes(s) for s in content)
    if kind == KIND_JSON:
        return json_bytes(content)
    raise ValueError(f"unknown segment kind: {kind!r}")


# ============================================================================
# Framework structure accounting (non-gating observation)
# ============================================================================


def _without_top_level(wire: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """The wire with one top-level key dropped from every tool."""
    return [{k: v for k, v in entry.items() if k != key} for entry in wire]


def _without_schema_key(wire: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """The wire with one ROOT inputSchema key dropped from every tool."""
    stripped: list[dict[str, Any]] = []
    for entry in wire:
        schema = entry.get("inputSchema")
        if isinstance(schema, dict):
            schema = {k: v for k, v in schema.items() if k != key}
        stripped.append({**entry, "inputSchema": schema})
    return stripped


def framework_structure(
    content: list[dict[str, Any]],
    wire: list[dict[str, Any]],
) -> dict[str, int]:
    """What the framework adds to the Gepetto contract, by field.

    `total` is the whole gap between the gated content view and the real wire.
    Every other key is a marginal: the cost of removing exactly that field from
    the wire, by the frozen method. The named marginals sum to `total`, so
    `unattributed` is 0 while the structure is fully understood -- and becomes
    a nonzero finding the moment FastMCP emits a field this table does not name.

    Nothing here is gated. Framework structure is observed, per the BL-132 AP-6
    PL policy SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET.
    """
    wire_bytes = json_bytes(wire)
    figures = {"total": wire_bytes - json_bytes(content)}
    for key in _STRUCTURE_TOP_LEVEL_KEYS:
        figures[key] = wire_bytes - json_bytes(_without_top_level(wire, key))
    for key in _STRUCTURE_SCHEMA_KEYS:
        figures[key] = wire_bytes - json_bytes(_without_schema_key(wire, key))
    named = sum(v for k, v in figures.items() if k != "total")
    figures["unattributed"] = figures["total"] - named
    return figures


# ============================================================================
# Measurement
# ============================================================================


def _by_key(segments: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(s["channel"], s["segment"]): s for s in segments}


def verify_anchors(measured: dict[tuple[str, str], int]) -> dict[str, dict[str, Any]]:
    """Check every declared baseline anchor. Returns the verification record."""
    report: dict[str, dict[str, Any]] = {}
    for key, expected in BASELINE_ANCHORS.items():
        actual = measured.get(key)
        report[f"{key[0]}.{key[1]}"] = {
            "expected": expected,
            "actual": actual,
            "exact": actual == expected,
        }
    return report


def measure(capture_payload: dict[str, Any]) -> dict[str, Any]:
    """Measure a capture. Anchor verification is recorded, never enforced here
    -- `main` decides whether a mismatch stops the run, so tests and callers can
    still inspect a drifted measurement."""
    segments = capture_payload["segments"]
    indexed = _by_key(segments)
    sizes = {key: segment_bytes(seg) for key, seg in indexed.items()}

    measured_segments = [
        {
            "channel": seg["channel"],
            "segment": seg["segment"],
            "kind": seg["kind"],
            "bytes": sizes[(seg["channel"], seg["segment"])],
            **(
                {"count": len(seg["content"])}
                if seg["kind"] == KIND_PROSE_LIST
                else {}
            ),
        }
        for seg in segments
    ]

    channel_payload_bytes = {
        channel: sum(sizes[(channel, name)] for name in names)
        for channel, names in PAYLOAD_SEGMENTS.items()
        if all((channel, name) in sizes for name in names)
    }

    structure = None
    content = indexed.get((CHANNEL_MCP, MCP_CONTENT_SEGMENT))
    wire = indexed.get((CHANNEL_MCP, MCP_WIRE_SEGMENT))
    if content is not None and wire is not None:
        structure = framework_structure(content["content"], wire["content"])

    return {
        "meta": {
            **capture_payload.get("meta", {}),
            "measurement_schema_version": MEASUREMENT_SCHEMA_VERSION,
            "method": {
                "structured": 'len(json.dumps(obj, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode("utf-8"))',
                "prose": 'len(s.encode("utf-8"))',
                "source": "BL-123 concept section 2.5",
            },
            "budget_policy": (
                "SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET (BL-132 AP-6): the "
                "section 2.5 ceiling gates mcp.content only; framework "
                "structure and the real wire total are observed, never gated."
            ),
        },
        "segments": measured_segments,
        # GATED: content only, per PAYLOAD_SEGMENTS.
        "channel_payload_bytes": channel_payload_bytes,
        # OBSERVED, non-gating.
        "mcp_framework_structure": structure,
        "mcp_wire_bytes": sizes.get((CHANNEL_MCP, MCP_WIRE_SEGMENT)),
        "anchor_verification": verify_anchors(sizes),
    }


def anchor_failures(measurement: dict[str, Any]) -> list[str]:
    """Human-readable lines for every anchor that did not reproduce."""
    lines: list[str] = []
    for name, rec in measurement["anchor_verification"].items():
        if rec["exact"]:
            continue
        if rec["actual"] is None:
            lines.append(
                f"{name}: expected {rec['expected']} B, segment MISSING from capture"
            )
        else:
            delta = rec["actual"] - rec["expected"]
            lines.append(
                f"{name}: expected {rec['expected']} B, measured {rec['actual']} B "
                f"(delta {delta:+})"
            )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.comms_harness.measure",
        description="Byte accounting over a captured segments JSON.",
    )
    parser.add_argument(
        "--segments",
        type=Path,
        required=True,
        help="segments JSON produced by capture",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="write the measurement JSON here (default: stdout)",
    )
    parser.add_argument(
        "--no-verify-anchors",
        action="store_true",
        help=(
            "record the anchor check but do not stop on a mismatch; for "
            "post-condensation captures, where the anchors are expected to move"
        ),
    )
    args = parser.parse_args(argv)

    capture_payload = json.loads(args.segments.read_text(encoding="utf-8"))
    measurement = measure(capture_payload)

    failures = anchor_failures(measurement)
    if failures and not args.no_verify_anchors:
        sys.stderr.write(
            "STOP -- baseline anchor mismatch (BL-123 concept section 2.5):\n"
            + "".join(f"  {line}\n" for line in failures)
            + "The serialization method is frozen and must NOT be adjusted to fit.\n"
            "Investigate what moved in the payload, or pass --no-verify-anchors\n"
            "if this is a deliberately post-condensation capture.\n"
        )
        return 2

    text = json.dumps(measurement, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
