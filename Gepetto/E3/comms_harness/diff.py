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
#   ceiling. The verdict is a content verdict; framework structure and the real
#   tools/list total are reported beside it, never gated. Hazard rules are
#   enforced, not documented: the MCP figure is always the Gepetto-controlled
#   content view, the real wire must be present as evidence, and parameter
#   descriptions are always the declared full sweep including mcp_extra_params.
# DocID: "gepetto-e3-commsharness-diff-v1"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.E3.CommsHarness.Capture"
#   - "Gepetto.E3.CommsHarness.Measure"
# DependsOn: []
# ---

"""Measurement diff for the BL-123 byte ceiling.

Acceptance (concept section "BL Acceptance"): the Gepetto-controlled content
must not exceed the section 2.5 baseline. This module answers that question and
refuses to answer it from a mis-shaped measurement.

The verdict is a CONTENT verdict (BL-132 AP-6, PL policy
SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET). Framework structure and the real
`tools/list` total are diffed and reported beside it, never gated on: a
framework that starts emitting a new protocol field has not regressed any text
this repo authors, and must not be able to fail a content gate.

Hazard rules, all enforced as hard errors -- fail closed, never compare a
measurement whose shape makes the comparison meaningless:

  H1  The MCP channel is gated on `mcp.content` -- the Gepetto-controlled
      contract data (6 806 B ceiling, 6 766 B served). Both measurements must
      carry it, as a usable integer.

  H1b The real wire (`mcp.wire`) must be present in both measurements as
      evidence. Content is a sub-view of the wire; without the wire there is
      nothing proving the content figure came off a real payload, and the
      structure delta cannot be computed at all.

  H2  Parameter descriptions are the declared full sweep INCLUDING
      `mcp_extra_params` (1 375 B at baseline). The parameters-only sweep is a
      different population and is not comparable to the baseline; a
      measurement carrying it is rejected rather than silently compared.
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
    MCP_CONTENT_SEGMENT,
    MCP_WIRE_SEGMENT,
)

DIFF_SCHEMA_VERSION = 2

# H2: the only comparable parameter-description population.
PARAM_DESCRIPTIONS_SEGMENT = "param_descriptions"
# 34 -> 40 at BL-084 AP-1 (WO-1-C): access_edit_range declares six parameters.
# 40 -> 44 at BL-084 AP-3 (WO-3-C): access_move declares four.
# H2 refuses a CHANGED population as a diff input, so this figure rebases with
# the content that changed it -- exactly like an anchor (PL R1), and for the
# same reason: it records what the sweep is, it does not decide what it may be.
PARAM_DESCRIPTIONS_REQUIRED_COUNT = 44
PARAM_DESCRIPTIONS_SWEEP_COUNT = 36


class HazardRuleViolation(Exception):
    """A measurement is not in a shape BL-123 permits comparing."""


def _index(measurement: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {(s["channel"], s["segment"]): s for s in measurement["segments"]}


def _usable_bytes(
    indexed: dict[tuple[str, str], dict[str, Any]],
    segment: str,
    label: str,
    rule: str,
    why: str,
) -> int:
    """The segment's byte figure, or a hazard violation. Fails closed.

    Missing and malformed are the same failure here: a diff that silently
    treated `bytes: null` as "no change" would report a green content verdict
    off a measurement that never measured the content.
    """
    record = indexed.get((CHANNEL_MCP, segment))
    if record is None:
        raise HazardRuleViolation(
            f"{label}: hazard rule {rule} -- no '{CHANNEL_MCP}.{segment}' segment. {why}"
        )
    value = record.get("bytes")
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise HazardRuleViolation(
            f"{label}: hazard rule {rule} -- '{CHANNEL_MCP}.{segment}' carries "
            f"bytes={value!r}, not a byte count. {why}"
        )
    return value


def enforce_hazard_rules(measurement: dict[str, Any], label: str) -> None:
    """Reject a measurement the hazard rules make uncomparable. Raises or returns."""
    indexed = _index(measurement)

    # H1 -- the gated content figure must exist and be usable.
    _usable_bytes(
        indexed,
        MCP_CONTENT_SEGMENT,
        label,
        "H1",
        "The MCP channel is gated on the Gepetto-controlled content view; "
        "there is nothing to rule on without it.",
    )

    # H1b -- the real wire must be present as evidence.
    _usable_bytes(
        indexed,
        MCP_WIRE_SEGMENT,
        label,
        "H1b",
        "The real tools/list payload is the evidence the content figure is a "
        "sub-view of; without it the framework-structure delta is not computable.",
    )

    # H2 -- parameter descriptions must be the declared full sweep.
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

    # The byte ceiling: no GATED channel payload may grow. For MCP that is the
    # content view alone (measure.PAYLOAD_SEGMENTS), so framework structure
    # cannot reach this verdict.
    breaches = [
        channel
        for channel, rec in channels.items()
        if rec["delta"] is not None and rec["delta"] > 0
    ]

    content_delta = _delta(
        base_idx[(CHANNEL_MCP, MCP_CONTENT_SEGMENT)]["bytes"],
        cand_idx[(CHANNEL_MCP, MCP_CONTENT_SEGMENT)]["bytes"],
    )
    wire_delta = _delta(
        base_idx[(CHANNEL_MCP, MCP_WIRE_SEGMENT)]["bytes"],
        cand_idx[(CHANNEL_MCP, MCP_WIRE_SEGMENT)]["bytes"],
    )
    base_structure = (baseline.get("mcp_framework_structure") or {}).get("total")
    cand_structure = (candidate.get("mcp_framework_structure") or {}).get("total")
    structure_delta = _delta(base_structure, cand_structure)

    return {
        "meta": {
            "diff_schema_version": DIFF_SCHEMA_VERSION,
            "baseline_git_sha": baseline.get("meta", {}).get("git_sha"),
            "candidate_git_sha": candidate.get("meta", {}).get("git_sha"),
            "budget_policy": "SEPARATE_CONTENT_AND_FRAMEWORK_BUDGET (BL-132 AP-6)",
            "hazard_rules": {
                "H1_mcp_gated_figure": f"{CHANNEL_MCP}.{MCP_CONTENT_SEGMENT} (Gepetto-controlled content)",
                "H1b_mcp_wire_evidence": f"{CHANNEL_MCP}.{MCP_WIRE_SEGMENT} (real tools/list payload)",
                "H2_param_descriptions": (
                    f"{PARAM_DESCRIPTIONS_REQUIRED_COUNT}-item sweep including mcp_extra_params"
                ),
            },
        },
        # GATED. Reported at the top level so no consumer can read the MCP
        # verdict off anything but the content view.
        "mcp_content_bytes": content_delta,
        # OBSERVED, never gated: what the framework adds on top of that content,
        # and what actually goes on the wire.
        "mcp_framework_structure_bytes": structure_delta,
        "mcp_wire_bytes": wire_delta,
        "mcp_framework_structure": {
            "baseline": baseline.get("mcp_framework_structure"),
            "candidate": candidate.get("mcp_framework_structure"),
        },
        # True when the wire grew but the content did not: a framework fact,
        # explicitly NOT a content regression, and never a breach.
        "framework_only_growth": bool(
            wire_delta["delta"] is not None
            and wire_delta["delta"] > 0
            and content_delta["delta"] is not None
            and content_delta["delta"] <= 0
        ),
        "channels": channels,
        "segments": segments,
        "ceiling": {
            "held": not breaches,
            "breached_channels": breaches,
            "gates": "Gepetto-controlled content only; framework structure is observed",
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
