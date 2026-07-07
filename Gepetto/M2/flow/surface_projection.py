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

from Gepetto.EC.contracts.governance_diagnostics import AUDIT_DIAGNOSTIC_KEYS
from Gepetto.M2.flow.wire_result import WireResult


# Audit/functional diagnostics split = AUDIT_DIAGNOSTIC_KEYS (6 S1 governance
# wrapper fields + race marker), from the EC/contracts SSoT. Audit keys are
# operator/debug-only and dropped from the default body; every other key (e.g.
# edit_details) is functional and survives. meta is separate and never gated.
_AUDIT_DIAGNOSTIC_KEYS = AUDIT_DIAGNOSTIC_KEYS


def filter_diagnostics(
    diagnostics: dict[str, Any] | None,
    include_audit: bool,
) -> dict[str, Any]:
    """Diagnostics keys to flatten onto a requester body.

    include_audit=False drops audit keys, keeps functional (e.g. edit_details).
    Single source of the split, shared by read/poll projection and the
    write-path renderers.
    """
    if not diagnostics:
        return {}
    if include_audit:
        return dict(diagnostics)
    return {
        k: v for k, v in diagnostics.items() if k not in _AUDIT_DIAGNOSTIC_KEYS
    }


def project_status_body(
    wire: WireResult,
    include_audit: bool = False,
) -> dict[str, Any]:
    """Project to the MCP/HTTP status-keyed body idiom.

    Audit diagnostics dropped by default; functional keys and `meta`
    (poll/pending contract) always stay.
    """
    body: dict[str, Any] = {"status": wire.outcome}
    if wire.data is not None:
        body.update(wire.data)
    _project_issue_or_reason(wire, body)
    if wire.signals:
        body["signals"] = [signal.to_wire() for signal in wire.signals]
    if wire.meta:
        body["meta"] = dict(wire.meta)
    body.update(filter_diagnostics(wire.diagnostics, include_audit))
    return body


def project_poll_body(
    wire: WireResult,
    include_audit: bool = False,
) -> dict[str, Any]:
    """Project to the HTTP poll outcome-keyed body idiom.

    Diagnostics gating mirrors project_status_body; `meta` is never gated.
    """
    body: dict[str, Any] = {"outcome": wire.outcome}
    _project_issue_or_reason(wire, body)
    if wire.signals:
        body["signals"] = [signal.to_wire() for signal in wire.signals]
    if wire.meta:
        body["meta"] = dict(wire.meta)
    if wire.data is not None:
        body["data"] = wire.data
    body.update(filter_diagnostics(wire.diagnostics, include_audit))
    return body


def _project_issue_or_reason(
    wire: WireResult,
    body: dict[str, Any],
) -> None:
    if wire.issue is not None:
        # failure_class stays the RAW value, now on WireResult.failure_class,
        # decoupled from issue.category -- keeps the flattened wire byte-for-byte
        # while Issue gains the dot-namespaced code + coarse class.
        if wire.failure_class is not None:
            body["failure_class"] = wire.failure_class
        body["reason"] = wire.issue.message
    elif wire.meta and "reason" in wire.meta:
        body["reason"] = wire.meta["reason"]
