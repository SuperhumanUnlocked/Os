# ---
# Header_Standard: "V1.4"
# Title: "GovernanceWrapper DTO - Governance Diagnostic Field Set SSoT"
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
#   Typed GovernanceWrapper DTO whose field list IS the single source of truth
#   for the governance diagnostics S1 injects onto every response. Replaces the
#   BL-069 AP-11 stringly-typed frozensets (S1_GOVERNANCE_WRAPPER_FIELDS truth-
#   anchor retired). The audit key set is derived from the DTO so it can never
#   drift from the wrapper's fields. Stdlib-only leaf; imported by the S5 worker
#   strip and the M2 surface projection with no cycle.
# DocID: "bl069-governance-diagnostics-ssot-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""GovernanceWrapper DTO — the governance diagnostic SSoT (BL-062 AP-5).

S1 injects a fixed governance wrapper onto every response `diagnostics` dict:
`resolved_path`, `client_workspace_root`, `requested_path_kind`, `approval_mode`,
`approval_outcome`, `client_id`. This module makes that set a **typed DTO** whose
field list is the single source of truth, retiring the BL-069 AP-11
`S1_GOVERNANCE_WRAPPER_FIELDS` frozenset (the hand-maintained truth-anchor).

Two derived consumers, related by a deliberate subset invariant:

- The **S5 worker** strips exactly `GovernanceWrapper.field_names()` from the
  LLM-facing body (the inverse of the S1 injection) — these are operator/adapter
  surface, never LLM context. `resolved_path` is in the set, so the resolved
  absolute path never leaks into the worker's LLM body.
- `AUDIT_DIAGNOSTIC_KEYS` — the wrapper fields PLUS `race_after_access_check` —
  is what the M2 surface projection drops from the default requester body (audit
  surface, restored under debug). Derived from the DTO, so it is by construction
  a strict superset of the wrapper and can never drift.

`edit_details` is **excluded by design** from both sets: it is functional
per-edit dry-run correction feedback the model needs, not audit. Everything in
`diagnostics` NOT in `AUDIT_DIAGNOSTIC_KEYS` is functional and always survives.

Field VALUES are typed enums (BL-086, completing the BL-062 AP-5 deferral):
`requested_path_kind` / `approval_mode` / `approval_outcome` are
`Optional[<Enum>]` from `governance_vocab` (plain Enum, isolated from the
colliding vocabularies). Producers pass enum members; `to_diagnostics` is the
sole `.value` chokepoint that re-emits the exact wire literals — the wire form
is unchanged. `None` (approval axis / resolver never ran) is a legal field
state, distinct from `ApprovalMode.NONE`.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Optional

from Gepetto.EC.contracts.governance_vocab import (
    ApprovalMode,
    ApprovalOutcome,
    RequestedPathKind,
)

# Audit-only marker: dropped from the default requester body but NOT part of the
# governance wrapper (the worker does not strip it — it is not S1-injected onto
# the tool body, it is an M2/router audit signal). Kept standalone, outside the
# DTO, exactly as before.
_RACE_AUDIT_KEY = "race_after_access_check"


@dataclass(frozen=True)
class GovernanceWrapper:
    """The 6 governance-diagnostic fields S1 injects onto every response.

    The field list is the SSoT: `field_names()` replaces the retired
    `S1_GOVERNANCE_WRAPPER_FIELDS` frozenset, and `AUDIT_DIAGNOSTIC_KEYS` is
    derived from it. Adding/removing a wrapper field is a deliberate edit to this
    dataclass; the leaf guard test pins the membership.
    """

    resolved_path: Optional[str] = None
    client_workspace_root: Optional[str] = None
    requested_path_kind: Optional[RequestedPathKind] = None
    approval_mode: Optional[ApprovalMode] = None
    approval_outcome: Optional[ApprovalOutcome] = None
    client_id: Optional[str] = None

    @classmethod
    def field_names(cls) -> frozenset[str]:
        """The wrapper key set — the SSoT the worker strips and AUDIT derives from."""
        return frozenset(f.name for f in fields(cls))

    @classmethod
    def from_decision(cls, decision: Any) -> "GovernanceWrapper":
        """Build from an ``AccessDecision`` (duck-typed to avoid an EC→file_service
        contract-layer import). ``client_id`` is optional on the decision."""
        return cls(
            resolved_path=decision.resolved_path,
            client_workspace_root=decision.client_workspace_root,
            requested_path_kind=decision.requested_path_kind,
            approval_mode=decision.approval_mode,
            approval_outcome=decision.approval_outcome,
            client_id=getattr(decision, "client_id", None),
        )

    def to_diagnostics(self) -> dict[str, Any]:
        """Emit the adapter-consumable diagnostics dict.

        The five base fields are always present (even when None, matching the
        prior builder); ``client_id`` is emitted only when set, so an absent
        client_id does not surface a null key (behaviour preserved from the
        retired ``_diagnostics_from_decision``).

        **This is the sole governance-vocabulary `.value` chokepoint (BL-086
        D5).** The three enum-typed fields are converted to their wire literal
        here and nowhere else; producers pass enum members, this projection
        re-emits the exact current strings. ``None`` (approval axis / resolver
        never ran) stays ``None`` — it is not a member and must not become one.
        """
        out: dict[str, Any] = {
            "resolved_path": self.resolved_path,
            "client_workspace_root": self.client_workspace_root,
            "requested_path_kind": (
                self.requested_path_kind.value
                if self.requested_path_kind is not None else None
            ),
            "approval_mode": (
                self.approval_mode.value
                if self.approval_mode is not None else None
            ),
            "approval_outcome": (
                self.approval_outcome.value
                if self.approval_outcome is not None else None
            ),
        }
        if self.client_id is not None:
            out["client_id"] = self.client_id
        return out


# Audit key set = wrapper fields + the standalone race marker. Derived from the
# DTO (the SSoT) so it is always a strict superset of the wrapper and can never
# drift from it. This is the set the M2 projection drops from the default body.
AUDIT_DIAGNOSTIC_KEYS: frozenset[str] = (
    GovernanceWrapper.field_names() | {_RACE_AUDIT_KEY}
)
