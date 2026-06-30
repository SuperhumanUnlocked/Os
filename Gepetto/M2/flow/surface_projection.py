# ---
# Header_Standard: "V1.4"
# Title: "Surface Projection - WireResult to Adapter Bodies"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.SurfaceProjection"
# FilePath: "Gepetto/M2/flow/surface_projection.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Deterministic projection from neutral WireResult DTOs back to the
#   existing adapter body idioms: status-keyed read/write-style bodies
#   and outcome-keyed poll bodies.
# DocID: "bl069-surface-projection-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.WireResult"
# DependsOn: []
# ---

"""Project neutral WireResult DTOs into existing adapter body idioms."""

from __future__ import annotations

from typing import Any

from Gepetto.M2.flow.wire_result import WireResult


def project_status_body(wire: WireResult) -> dict[str, Any]:
    """Project to the MCP/HTTP read-write status-keyed body idiom."""
    body: dict[str, Any] = {"status": wire.outcome}
    if wire.data is not None:
        body.update(wire.data)
    _project_issue_or_reason(wire, body)
    if wire.signals:
        body["signals"] = [signal.to_wire() for signal in wire.signals]
    if wire.meta:
        body["meta"] = dict(wire.meta)
    if wire.diagnostics is not None:
        body.update(wire.diagnostics)
    return body


def project_poll_body(wire: WireResult) -> dict[str, Any]:
    """Project to the HTTP poll outcome-keyed body idiom."""
    body: dict[str, Any] = {"outcome": wire.outcome}
    _project_issue_or_reason(wire, body)
    if wire.signals:
        body["signals"] = [signal.to_wire() for signal in wire.signals]
    if wire.meta:
        body["meta"] = dict(wire.meta)
    if wire.data is not None:
        body["data"] = wire.data
    if wire.diagnostics is not None:
        body.update(wire.diagnostics)
    return body


def _project_issue_or_reason(
    wire: WireResult,
    body: dict[str, Any],
) -> None:
    if wire.issue is not None:
        body["failure_class"] = wire.issue.category
        body["reason"] = wire.issue.message
    elif wire.meta and "reason" in wire.meta:
        body["reason"] = wire.meta["reason"]
