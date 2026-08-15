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
#   method, verified against the BL-123 section 2.5 baseline anchors on every
#   run. Also emits the annotations marginal split (block total, title:null
#   share, remaining keys). A mismatched anchor stops the run; the method never
#   moves to fit a figure.
# DocID: "gepetto-e3-commsharness-measure-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
# DependsOn: []
# ---

"""Byte measurement for the BL-123 communication budget.

The frozen method (concept section 2.5, identical to `schema_fingerprint()` at
`mcp_adapter.py:1024-1026`):

  structured content   len(json.dumps(obj, sort_keys=True,
                                      separators=(",", ":"),
                                      ensure_ascii=True).encode("utf-8"))
  prose content        len(s.encode("utf-8"))

The method is the contract, not the figures. It is verified once per run
against three baseline anchors; a mismatch is a STOP -- report it and find what
moved in the payload. Never adjust the method to reproduce an anchor.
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
    MCP_WIRE_SEGMENT,
    WORKER_STATIC_SEGMENTS,
)

MEASUREMENT_SCHEMA_VERSION = 1

# The CURRENT declared figures the harness verifies itself against, and the
# historical section 2.5 ceiling it must never exceed. Two tables, deliberately:
#
#   BASELINE_ANCHORS  what this tree serves today. Exact-match, so a payload
#                     change that nobody declared, or a harness that stopped
#                     mirroring the assembly, still stops the run.
#   SECTION_2_5_CEILING  the frozen pre-condensation figures. D1 makes these a
#                     ceiling for the whole BL; they never move, so AP-5 stays
#                     comparable to AP-2.
#
# Rebased at BL-123 AP-3 (deletion wave), AP-4a (D10
# unification). Rebase this table ONLY with a WO that changes model-facing
# text, and record the reason.
#
# Rebased at BL-077 AP-7.1 (WO: three quick fixes). Reason: access_find changed
# behaviour -- it now matches case-insensitively -- and the model cannot infer a
# fold from a glob, so the worker text and the `pattern` param both had to state
# it. Growth is one declared sentence on each channel: worker +158 B, MCP +125 B
# (the MCP projection dropped "Returns matching relative paths." under the D10
# reduction rule, so it grew less than the worker text). All three figures stay
# under SECTION_2_5_CEILING, which did not move -- but MCP headroom is now only
# 40 B, so the next model-facing addition on that channel needs a byte budget
# checked in advance.
BASELINE_ANCHORS: dict[tuple[str, str], int] = {
    (CHANNEL_MCP, "repo_projection"): 6766,
    (CHANNEL_MCP, MCP_WIRE_SEGMENT): 8515,
    (CHANNEL_WORKER, "tools_block"): 6784,
}

# Concept section 2.5, live-verified 2026-08-08. Frozen: the BL byte ceiling.
SECTION_2_5_CEILING: dict[tuple[str, str], int] = {
    (CHANNEL_MCP, "repo_projection"): 6806,
    (CHANNEL_MCP, MCP_WIRE_SEGMENT): 8555,
    (CHANNEL_WORKER, "tools_block"): 7038,
}

# What a channel actually puts on the wire, so totals never double-count.
# `mcp.repo_projection` is a SUB-VIEW of `mcp.full_wire`, not an addend --
# BL-123 reports the annotations-inclusive figure (hazard rule, section 2.5).
# The catalog channel is a content source, not a wire: per-item figures only.
PAYLOAD_SEGMENTS: dict[str, tuple[str, ...]] = {
    CHANNEL_WORKER: WORKER_STATIC_SEGMENTS,
    CHANNEL_MCP: (MCP_WIRE_SEGMENT,),
}

# The annotations key whose marginal cost D7 docks as a projection follow-up.
_TITLE_KEY = "title"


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
# Annotations marginal split (D7 dock)
# ============================================================================


def _without_title(wire: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same wire object with `annotations.title` dropped from every tool."""
    stripped: list[dict[str, Any]] = []
    for entry in wire:
        annotations = entry.get("annotations")
        if isinstance(annotations, dict):
            annotations = {k: v for k, v in annotations.items() if k != _TITLE_KEY}
        stripped.append({**entry, "annotations": annotations})
    return stripped


def annotations_split(
    repo_projection: list[dict[str, Any]],
    full_wire: list[dict[str, Any]],
) -> dict[str, int]:
    """The three figures D7 docks for the null-omission follow-up.

    block_total       what the annotations block costs over the bare projection
    title_null_share  what the all-null `title` keys cost inside that block
    remaining_keys    the four behavioural hint keys -- the irreducible part

    Each is a marginal: the cost of removing exactly that part from the wire,
    measured by the frozen method. They sum to block_total by construction.
    """
    wire = json_bytes(full_wire)
    block_total = wire - json_bytes(repo_projection)
    title_null_share = wire - json_bytes(_without_title(full_wire))
    return {
        "block_total": block_total,
        "title_null_share": title_null_share,
        "remaining_keys": block_total - title_null_share,
    }


# ============================================================================
# Measurement
# ============================================================================


def _by_key(segments: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(s["channel"], s["segment"]): s for s in segments}


def verify_anchors(measured: dict[tuple[str, str], int]) -> dict[str, dict[str, Any]]:
    """Check the three section 2.5 anchors. Returns the verification record."""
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

    split = None
    repo = indexed.get((CHANNEL_MCP, "repo_projection"))
    wire = indexed.get((CHANNEL_MCP, MCP_WIRE_SEGMENT))
    if repo is not None and wire is not None:
        split = annotations_split(repo["content"], wire["content"])

    return {
        "meta": {
            **capture_payload.get("meta", {}),
            "measurement_schema_version": MEASUREMENT_SCHEMA_VERSION,
            "method": {
                "structured": 'len(json.dumps(obj, sort_keys=True, separators=(",",":"), ensure_ascii=True).encode("utf-8"))',
                "prose": 'len(s.encode("utf-8"))',
                "source": "BL-123 concept section 2.5",
            },
        },
        "segments": measured_segments,
        "channel_payload_bytes": channel_payload_bytes,
        "annotations_split": split,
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
