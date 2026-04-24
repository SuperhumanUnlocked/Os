# ---
# Header_Standard: "V1.4"
# Title: "Access Service Policy Engine"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.PolicyEngine"
# FilePath: "Gepetto/M2/policy/policy_engine.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Evaluates filesystem access requests against zone-based policies.
#   Consumes Client snapshots from MKStore (BL-046 Slice 1 C-1), reading
#   policy_role for zone lookup and read/write_auto_approve for
#   require_confirmation elevation.
# Version: "2.0.0"
# DocID: "acc1000004e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Models"
# DependsOn: []
# Changelog:
#   - v2.0.0: BL-046 Slice 1 C-1 — MKStore-backed, policy_role lookup,
#     3-way return with require_confirmation elevation, client.confirmation
#     5-way strings removed, append collapses into write
#   - v1.1.1: Case-insensitive zone matching for Windows filesystem compatibility
#   - v1.1.0: Added action mapping for granular read operations (list, read_preview, read_tail, read_range)
# ---

"""
Policy Engine for Access Service (BL-046 Slice 1 C-1)

Purpose: Evaluates (client_id, action, path) → "allow" | "deny" | "require_confirmation"
Data sources: zones.yaml (zone policies), MKStore (typed Client snapshots)
Matching: Longest-prefix path match with priority tie-breaking (case-insensitive)
Error Handling: Returns "deny" on any lookup failure

Decision flow:
  1. Map granular action → policy action ("read" | "write")
     Unknown action → deny.
  2. Load client via MKStore.
     Unknown client | unoccupied slot (display_name NULL)
     | unclassified slot (policy_role NULL) → deny.
  3. Match path against zones (longest-prefix + priority, case-insensitive).
     No matching zone → deny.
  4. Look up zone_decision = zone.policies[client.policy_role][policy_action].
     Missing entry → deny.
  5. Apply require_confirmation elevation:
     zone_decision == "allow"                → allow
     zone_decision == "deny"                 → deny
     zone_decision == "require_confirmation" + client has the relevant
        auto_approve flag True               → allow
     zone_decision == "require_confirmation" + flag False
                                             → require_confirmation

Note on client.confirmation (5-way YAML strings — always/auto/require/never):
  Removed in C-1. Confirmation state now lives in MKStore as two Booleans
  (read_auto_approve, write_auto_approve), populated by A-8 migration.

Note on `append` action:
  Collapses into "write" (Mirko design lock). zones.yaml `append:` cells
  become dead configuration — Slice-2 cleanup, not C-1.

Note on 3-way return:
  "require_confirmation" preserves zone-side expressivity (zones.yaml may
  state that an action needs Confirmation even when the client has no
  auto-approve flag). Today's AccessService.check_access does not yet map
  this to pending_confirmation for read actions — that is C-2/C-3 debt.
  The behaviour remains bit-compatible with pre-C-1 because check_access
  gates reads via read_auto_approve before the PolicyEngine call.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from Gepetto.MK.governance.models import Client
from Gepetto.MK.governance.store import MKStore

logger = logging.getLogger(__name__)


# Granular action → policy action mapping.
# Two policy actions only: "read" and "write". Append collapses into write
# per Mirko's C-1 scope decision (see module docstring).
_ACTION_MAP: Dict[str, str] = {
    # Read family
    "read":           "read",
    "read_preview":   "read",
    "read_tail":      "read",
    "read_range":     "read",
    "list":           "read",
    "tree":           "read",
    "search_content": "read",
    # Write family (append now collapses here)
    "write":          "write",
    "edit":           "write",
    "append":         "write",
    "delete":         "write",
}


class PolicyEngine:
    """Evaluates access policies against zones (YAML) and MKStore clients."""

    def __init__(self, zones: List[Dict], mk_store: MKStore, workspace_root: str):
        """Initialize policy engine.

        Args:
            zones: Zone definitions from zones.yaml (``policies`` dict per zone).
            mk_store: Typed reader over MK/governance.db (BL-046 Slice 1 C-1).
            workspace_root: Absolute path to workspace root.
        """
        # Stable sort: priority DESC, then prefix-length DESC. Same key as v1.x.
        self.zones = sorted(
            zones, key=lambda z: (-z.get("priority", 0), -len(z["path_prefix"]))
        )
        self._mk_store = mk_store
        self.workspace_root = workspace_root

    def evaluate(self, client_id: str, action: str, path: str) -> str:
        """Evaluate an access request.

        Args:
            client_id: Slot ID (e.g. ``external_1``, ``internal_2``) or —
                during the C-2/C-3 transition window — a legacy client key.
                Unknown values resolve to "deny" via MKStore.
            action: Granular action (see ``_ACTION_MAP`` for the accepted set).
            path: Path relative to ``workspace_root`` (back- or forward-slashed).

        Returns:
            One of ``"allow"``, ``"deny"``, ``"require_confirmation"``.
        """
        # 1) Action mapping — unknown action denies loudly.
        policy_action = _ACTION_MAP.get(action)
        if policy_action is None:
            logger.warning(
                "Unknown action '%s' for client '%s' on path '%s'. Denying. "
                "Valid actions: %s",
                action, client_id, path, sorted(_ACTION_MAP.keys()),
            )
            return "deny"

        # 2) Client lookup — NULL guards are terminal.
        client: Optional[Client] = self._mk_store.get_client(client_id)
        if client is None:
            return "deny"
        if client.display_name is None:
            # Unoccupied slot — a reserved row carries no identity.
            return "deny"
        if client.policy_role is None:
            # Unclassified slot — no zone key to look up.
            return "deny"

        # 3) Zone match.
        normalized_path = path.replace("\\", "/").strip("/")
        zone = self._match_zone(normalized_path)
        if zone is None:
            return "deny"

        # 4) Zone-policy lookup keyed by policy_role (not client_type).
        zone_policies = zone.get("policies", {})
        role_policies = zone_policies.get(client.policy_role, {})
        zone_decision = role_policies.get(policy_action, "deny")

        # 5) Apply elevation for require_confirmation.
        return self._apply_elevation(zone_decision, policy_action, client)

    def _match_zone(self, path: str) -> Optional[Dict]:
        """Match ``path`` against zones using longest-prefix + priority.

        Windows-style case-insensitive match (zones and paths lowercased).
        An empty prefix matches anything (catch-all zone).
        """
        path_lower = path.lower()
        for zone in self.zones:
            prefix = zone["path_prefix"].replace("\\", "/").strip("/")
            if not prefix:
                return zone  # default / catch-all
            prefix_lower = prefix.lower()
            if path_lower == prefix_lower or path_lower.startswith(prefix_lower + "/"):
                return zone
        return None

    @staticmethod
    def _apply_elevation(zone_decision: str, policy_action: str, client: Client) -> str:
        """Elevate ``require_confirmation`` to ``allow`` when the client's
        relevant auto-approve flag is set; otherwise preserve it.

        Rationale: zones.yaml encodes Confirmation intent per (zone, role).
        When an operator explicitly grants auto-approval to a client (the
        UI toggle in the Governance Panel), that grant overrides the zone's
        Confirmation requirement — and only then. Without the grant, the
        Confirmation requirement survives and propagates to the caller,
        preserving zone-side expressivity.
        """
        if zone_decision == "allow":
            return "allow"
        if zone_decision == "deny":
            return "deny"
        if zone_decision == "require_confirmation":
            if policy_action == "read" and client.read_auto_approve:
                return "allow"
            if policy_action == "write" and client.write_auto_approve:
                return "allow"
            return "require_confirmation"
        # Unknown zone value — deny, don't leak ambiguity.
        logger.warning(
            "Unknown zone_decision '%s' for action '%s', client '%s'. Denying.",
            zone_decision, policy_action, client.client_id,
        )
        return "deny"

    def get_zone_for_path(self, path: str) -> Optional[Dict]:
        """Return the matching zone for ``path`` (debug/testing helper)."""
        normalized_path = path.replace("\\", "/").strip("/")
        return self._match_zone(normalized_path)
