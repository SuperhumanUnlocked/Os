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
#   Performs longest-prefix path matching and combines zone + client policies.
#   Supports granular actions (list, read_preview, read_tail, read_range).
# Version: "1.1.1"
# DocID: "acc1000004e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# Changelog:
#   - v1.1.1: Case-insensitive zone matching for Windows filesystem compatibility
#   - v1.1.0: Added action mapping for granular read operations (list, read_preview, read_tail, read_range)
# ---

"""
Policy Engine for Access Service

Purpose: Evaluates (client_id, action, path) → allow/deny/require_confirmation
Dependencies: zones.yaml, clients.yaml for policy definitions
Matching: Longest prefix match with priority tie-breaking (case-insensitive)
Error Handling: Returns "deny" on errors, logs issues

Policy Resolution:
1. Resolve client_id → client_type (external, local_remote, admin)
2. Match path against zones (longest prefix, highest priority)
3. Get zone policy for client_type + action
4. Combine with client confirmation policy
5. Return: "allow", "deny", "require_confirmation"

Example:
  evaluate("claude_desktop", "write", "workspace/Status.md")
  → Zone: workspace_status
  → Zone Policy: external.write = deny
  → Client Policy: write = always (overrides)
  → Result: "deny" (zone policy is more restrictive)
"""

from typing import Dict, List, Optional
import os
import logging

logger = logging.getLogger(__name__)


class PolicyEngine:
    """
    Evaluates access policies based on zones and client configuration
    """
    
    def __init__(self, zones: List[Dict], clients: Dict, workspace_root: str):
        """
        Initialize policy engine
        
        Args:
            zones: List of zone definitions from zones.yaml
            clients: Client definitions from clients.yaml
            workspace_root: Absolute path to workspace root
        """
        self.zones = sorted(zones, key=lambda z: (-z.get('priority', 0), -len(z['path_prefix'])))
        self.clients = clients
        self.workspace_root = workspace_root
    
    def evaluate(self, client_id: str, action: str, path: str) -> str:
        """
        Evaluate access request
        
        Args:
            client_id: Client identifier
            action: Action type (granular: "list", "read_preview", "read_tail", "read_range", "write", "append")
            path: Relative path from workspace_root
            
        Returns:
            "allow", "deny", or "require_confirmation"
        """
        # ACTION MAPPING (granular actions -> policy actions)
        # Maps specific read operations to generic "read" for policy matching
        action_map = {
            "read_preview": "read",
            "read_tail": "read",
            "read_range": "read",
            "list": "read",       # list is also data disclosure
            "tree": "read",       # recursive directory listing
            "search_content": "read",  # grep-like content search
            "read": "read",       # backward compat
            "write": "write",
            "append": "append",
            "edit": "write",
            "delete": "write"
        }
        
        policy_action = action_map.get(action)
        
        if policy_action is None:
            # Unknown action -> DENY + LOG
            logger.warning(
                f"Unknown action '{action}' for client '{client_id}' on path '{path}'. "
                f"Denying access. Valid actions: {list(action_map.keys())}"
            )
            return "deny"
        
        # Get client configuration
        client = self.clients.get(client_id)
        if not client:
            return "deny"  # Unknown client
        
        client_type = client.get('type', 'external')
        
        # Normalize path (remove leading/trailing slashes, convert backslashes)
        normalized_path = path.replace('\\', '/').strip('/')
        
        # Match zone
        zone = self._match_zone(normalized_path)
        if not zone:
            return "deny"  # No matching zone
        
        # Get zone policy for client type (using MAPPED policy action)
        zone_policies = zone.get('policies', {})
        client_zone_policy = zone_policies.get(client_type, {})
        
        zone_decision = client_zone_policy.get(policy_action, 'deny')
        
        # Get client confirmation policy (using MAPPED policy action)
        client_confirmation = client.get('confirmation', {})
        client_decision = client_confirmation.get(policy_action, 'auto')
        
        # Combine policies (most restrictive wins)
        return self._combine_policies(zone_decision, client_decision)
    
    def _match_zone(self, path: str) -> Optional[Dict]:
        """
        Match path against zones (longest prefix, highest priority).
        Case-insensitive matching for Windows filesystem compatibility.
        
        Args:
            path: Normalized relative path
            
        Returns:
            Matching zone dict or None
        """
        path_lower = path.lower()
        for zone in self.zones:
            prefix = zone['path_prefix'].replace('\\', '/').strip('/')
            
            # Empty prefix matches everything (default zone)
            if not prefix:
                return zone
            
            # Case-insensitive check (Windows paths are case-insensitive)
            prefix_lower = prefix.lower()
            if path_lower == prefix_lower or path_lower.startswith(prefix_lower + '/'):
                return zone
        
        return None
    
    def _combine_policies(self, zone_decision: str, client_decision: str) -> str:
        """
        Combine zone and client policies (most restrictive wins)
        
        Args:
            zone_decision: Decision from zone policy
            client_decision: Decision from client confirmation policy
            
        Returns:
            Combined decision: "allow", "deny", or "require_confirmation"
        """
        # Map client confirmation to policy decision
        client_map = {
            'auto': 'allow',
            'always': 'require_confirmation',
            'require': 'require_confirmation',
            'never': 'deny'
        }
        
        client_policy = client_map.get(client_decision, 'deny')
        
        # Priority: deny > require_confirmation > allow
        if zone_decision == 'deny' or client_policy == 'deny':
            return 'deny'
        
        if zone_decision == 'require_confirmation' or client_policy == 'require_confirmation':
            return 'require_confirmation'
        
        return 'allow'
    
    def get_zone_for_path(self, path: str) -> Optional[Dict]:
        """
        Get matching zone for path (for debugging/testing)
        
        Args:
            path: Relative path from workspace_root
            
        Returns:
            Zone dict or None
        """
        normalized_path = path.replace('\\', '/').strip('/')
        return self._match_zone(normalized_path)
