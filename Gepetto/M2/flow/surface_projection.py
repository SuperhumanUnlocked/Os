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


# AP-7 audit suppression. The audit/functional split is AUDIT_DIAGNOSTIC_KEYS
# (the 6 S1 governance wrapper fields + race_after_access_check), sourced from
# the EC/contracts SSoT (BL-069 AP-11) — the same set the worker strips, plus
# the race marker. These are operator/debug surface, dropped from the default
# requester body. Every OTHER diagnostics key is functional (e.g. edit_details
# — per-edit dry-run correction feedback the model needs) and ALWAYS survives.
# `meta` is a separate, always-functional field and is never gated here.
_AUDIT_DIAGNOSTIC_KEYS = AUDIT_DIAGNOSTIC_KEYS


def filter_diagnostics(
    diagnostics: dict[str, Any] | None,
    include_audit: bool,
) -> dict[str, Any]:
    """Return the diagnostics keys to flatten onto a requester body (AP-7).

    include_audit=True keeps everything. include_audit=False drops the audit
    keys (_AUDIT_DIAGNOSTIC_KEYS) but preserves functional keys (e.g.
    edit_details). The single source of the audit/functional split, shared by
    the read/poll projection and the write-path renderers.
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
    """Project to the MCP/HTTP read-write status-keyed body idiom.

    `diagnostics` audit keys are dropped on the default body (AP-7); functional
    diagnostics keys and `meta` (poll/pending contract) always stay.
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

    `diagnostics` gating mirrors project_status_body (AP-7): audit keys dropped
    by default, functional keys kept. `meta` (functional) is never gated.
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
        # Legacy failure_class stays the RAW value (BL-083 AP-4 Block B): it now
        # lives on WireResult.failure_class, decoupled from issue.category, which
        # carries the coarse issue.class. This keeps the flattened wire's
        # failure_class byte-for-byte unchanged while the Issue DTO gains the
        # dot-namespaced code + coarse class.
        if wire.failure_class is not None:
            body["failure_class"] = wire.failure_class
        body["reason"] = wire.issue.message
    elif wire.meta and "reason" in wire.meta:
        body["reason"] = wire.meta["reason"]
