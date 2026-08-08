# ---
# Header_Standard: "V1.4"
# Title: "E3 Comms Harness Diff"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.E3.CommsHarness.Diff"
# FilePath: "Gepetto/E3/comms_harness/diff.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Compares two measurement JSONs per channel and rules on the BL-123 byte
#   ceiling. Two hazard rules are enforced, not documented: the MCP figure is
#   always the annotations-inclusive wire object, and parameter descriptions are
#   always the 34-item sweep including mcp_extra_params, never the 32-sweep.
# DocID: "gepetto-e3-commsharness-diff-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
#   - "Gepetto.E3.CommsHarness.Measure"
# DependsOn: []
# ---

"""Measurement diff for the BL-123 byte ceiling.

Acceptance (concept section "BL Acceptance"): per-channel payload must not
exceed the section 2.5 baseline. This module answers that question and refuses
to answer it from a mis-shaped measurement.

Hazard rules, both enforced as hard errors:

  H1  The MCP channel is reported from `mcp.full_wire` -- the annotations-
      inclusive figure (8 555 B at baseline). The bare repo projection
      (6 806 B) understates the wire by the whole annotations block, and D7
      accepts that block as load rather than condensing it. A measurement
      without the wire segment cannot be diffed.

  H2  Parameter descriptions are the 34-item sweep INCLUDING
      `mcp_extra_params` (1 375 B at baseline). The 32-item parameters-only
      sweep (1 301 B) is a different population and is not comparable to the
      baseline; a measurement carrying it is rejected rather than silently
      compared.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from Gepetto.E3.comms_harness.capture import (
    CHANNEL_CATALOG,
    CHANNEL_MCP,
    MCP_WIRE_SEGMENT,
)

DIFF_SCHEMA_VERSION = 1

# H2: the only comparable parameter-description population.
PARAM_DESCRIPTIONS_SEGMENT = "param_descriptions"
PARAM_DESCRIPTIONS_REQUIRED_COUNT = 34
PARAM_DESCRIPTIONS_SWEEP_COUNT = 32


class HazardRuleViolation(Exception):
    """A measurement is not in a shape BL-123 permits comparing."""


def _index(measurement: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(s["channel"], s["segment"]): s for s in measurement["segments"]}


def enforce_hazard_rules(measurement: dict[str, Any], label: str) -> None:
    """Reject a measurement H1 or H2 makes uncomparable. Raises or returns."""
    indexed = _index(measurement)

    # H1 -- the annotations-inclusive wire figure must exist.
    if (CHANNEL_MCP, MCP_WIRE_SEGMENT) not in indexed:
        raise HazardRuleViolation(
            f"{label}: hazard rule H1 -- no '{CHANNEL_MCP}.{MCP_WIRE_SEGMENT}' segment. "
            "The MCP channel is reported annotations-inclusive; the bare repo "
            "projection understates the wire by the whole annotations block."
        )

    # H2 -- parameter descriptions must be the 34-item sweep.
    params = indexed.get((CHANNEL_CATALOG, PARAM_DESCRIPTIONS_SEGMENT))
    if params is None:
        return
    count = params.get("count")
    if count == PARAM_DESCRIPTIONS_SWEEP_COUNT:
        raise HazardRuleViolation(
            f"{label}: hazard rule H2 -- parameter descriptions counted "
            f"{PARAM_DESCRIPTIONS_SWEEP_COUNT} (parameters-only sweep). The "
            f"section 2.5 baseline counts {PARAM_DESCRIPTIONS_REQUIRED_COUNT} "
            "including mcp_extra_params; the two are not comparable."
        )
    if count != PARAM_DESCRIPTIONS_REQUIRED_COUNT:
        raise HazardRuleViolation(
            f"{label}: hazard rule H2 -- parameter descriptions counted {count}, "
            f"expected {PARAM_DESCRIPTIONS_REQUIRED_COUNT} including "
            "mcp_extra_params. A changed population is a finding, not a diff input."
        )


def _delta(baseline: int | None, candidate: int | None) -> dict[str, Any]:
    if baseline is None or candidate is None:
        return {"baseline": baseline, "candidate": candidate, "delta": None, "pct": None}
    delta = candidate - baseline
    return {
        "baseline": baseline,
        "candidate": candidate,
        "delta": delta,
        "pct": round(100.0 * delta / baseline, 2) if baseline else None,
    }


def diff(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Compare two measurements per channel. Hazard rules run first."""
    enforce_hazard_rules(baseline, "baseline")
    enforce_hazard_rules(candidate, "candidate")

    base_idx, cand_idx = _index(baseline), _index(candidate)
    keys = sorted(set(base_idx) | set(cand_idx))

    segments = [
        {
            "channel": channel,
            "segment": segment,
            **_delta(
                base_idx.get((channel, segment), {}).get("bytes"),
                cand_idx.get((channel, segment), {}).get("bytes"),
            ),
        }
        for channel, segment in keys
    ]

    base_channels = baseline.get("channel_payload_bytes", {})
    cand_channels = candidate.get("channel_payload_bytes", {})
    channels = {
        channel: _delta(base_channels.get(channel), cand_channels.get(channel))
        for channel in sorted(set(base_channels) | set(cand_channels))
    }

    # The byte ceiling: no channel payload may grow.
    breaches = [
        channel
        for channel, rec in channels.items()
        if rec["delta"] is not None and rec["delta"] > 0
    ]

    return {
        "meta": {
            "diff_schema_version": DIFF_SCHEMA_VERSION,
            "baseline_git_sha": baseline.get("meta", {}).get("git_sha"),
            "candidate_git_sha": candidate.get("meta", {}).get("git_sha"),
            "hazard_rules": {
                "H1_mcp_figure": f"{CHANNEL_MCP}.{MCP_WIRE_SEGMENT} (annotations-inclusive)",
                "H2_param_descriptions": (
                    f"{PARAM_DESCRIPTIONS_REQUIRED_COUNT}-item sweep including mcp_extra_params"
                ),
            },
        },
        # H1: reported unconditionally, at the top level, so no consumer can
        # read an MCP figure that is not the wire object.
        "mcp_wire_bytes": _delta(
            base_idx.get((CHANNEL_MCP, MCP_WIRE_SEGMENT), {}).get("bytes"),
            cand_idx.get((CHANNEL_MCP, MCP_WIRE_SEGMENT), {}).get("bytes"),
        ),
        "channels": channels,
        "segments": segments,
        "annotations_split": {
            "baseline": baseline.get("annotations_split"),
            "candidate": candidate.get("annotations_split"),
        },
        "ceiling": {
            "held": not breaches,
            "breached_channels": breaches,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m Gepetto.E3.comms_harness.diff",
        description="Compare two measurement JSONs under the BL-123 hazard rules.",
    )
    parser.add_argument("--baseline", type=Path, required=True, help="baseline measurement JSON")
    parser.add_argument("--candidate", type=Path, required=True, help="candidate measurement JSON")
    parser.add_argument("--out", type=Path, help="write the diff JSON here (default: stdout)")
    args = parser.parse_args(argv)

    try:
        result = diff(
            json.loads(args.baseline.read_text(encoding="utf-8")),
            json.loads(args.candidate.read_text(encoding="utf-8")),
        )
    except HazardRuleViolation as exc:
        sys.stderr.write(f"STOP -- {exc}\n")
        return 2

    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    # A breached ceiling is a real verdict, not a crash: exit 1 so a caller can
    # gate on it without parsing the JSON.
    return 0 if result["ceiling"]["held"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
