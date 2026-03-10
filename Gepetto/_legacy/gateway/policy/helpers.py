"""
---
Header_Standard: "V1.4"
Title: "Policy Helper Functions"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.PolicyHelpers"
FilePath: "Gepetto/System/gateway/policy/helpers.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Central policy access helpers with error handling for PolicyRef integration"
DocID: "gw-policy-helpers-001"
Visibility: "Visible"
Calls: ["Gepetto.Gateway.PolicyRef"]
DependsOn: []
---

Policy Helper Functions

Provides centralized policy access with proper error handling.
All policy reads should go through get_active_policy() to ensure
consistent error behavior across the gateway.
"""

import logging
from Gepetto.System.gateway.policy.policy_ref import is_ready, get_policy_ref
from Gepetto.System.gateway.policy.schema import Policy

logger = logging.getLogger(__name__)


class PolicyNotReadyError(RuntimeError):
    """Raised when policy is accessed before hot-reload initialization."""
    pass


def get_active_policy() -> Policy:
    """
    Get the current active policy from PolicyRef.
    
    Returns:
        Policy: Current policy object
        
    Raises:
        PolicyNotReadyError: If policy not yet loaded by watcher
        
    Usage:
        policy = get_active_policy()
        trust_level = policy.trust_levels.get(client_id, 1)
    """
    if not is_ready():
        logger.error("Policy access attempted before watcher initialization")
        raise PolicyNotReadyError(
            "Policy not ready - watcher not initialized or first load failed"
        )
    
    policy = get_policy_ref().get()
    logger.debug(f"Policy accessed: revision={policy.revision}, version={policy.version}")
    return policy
