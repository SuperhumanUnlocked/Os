# ---
# Header_Standard: "V1.4"
# Title: "Governance Diagnostic Field Sets - SSoT"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.GovernanceDiagnostics"
# FilePath: "Gepetto/EC/contracts/governance_diagnostics.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Single source for the governance diagnostic field sets shared by the S5
#   worker strip and the M2 surface projection. Stdlib-only leaf, imported by
#   both consumers so the audit/functional split never drifts across copies.
# DocID: "bl069-governance-diagnostics-ssot-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Governance diagnostic field sets — the single source of truth (BL-069 AP-11).

Two sets, related by a deliberate subset invariant:

- `S1_GOVERNANCE_WRAPPER_FIELDS` — the governance wrapper S1 injects onto every
  response (resolved_path, client_workspace_root, requested_path_kind,
  approval_mode, approval_outcome, client_id). The S5 worker strips exactly
  these from the LLM-facing body (the inverse of the S1 injection).

- `AUDIT_DIAGNOSTIC_KEYS` — the wrapper PLUS `race_after_access_check`. These
  are the keys the M2 surface projection drops from the default requester body
  (audit surface), restored only under debug.

Invariant: `S1_GOVERNANCE_WRAPPER_FIELDS ⊆ AUDIT_DIAGNOSTIC_KEYS` (holds by
construction below — AUDIT is the union of WRAPPER and the extra audit key).

`edit_details` is **excluded by design** from both sets: it is functional
per-edit dry-run correction feedback the model needs, not audit. Everything in
the `diagnostics` dict that is NOT in `AUDIT_DIAGNOSTIC_KEYS` is functional and
always survives. This leaf is the contract; it imports nothing (no service, no
M2) so both consumers can depend on it without a cycle.
"""

S1_GOVERNANCE_WRAPPER_FIELDS = frozenset({
    "resolved_path",
    "client_workspace_root",
    "requested_path_kind",
    "approval_mode",
    "approval_outcome",
    "client_id",
})

AUDIT_DIAGNOSTIC_KEYS = S1_GOVERNANCE_WRAPPER_FIELDS | {"race_after_access_check"}
