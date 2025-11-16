"""
---
Header_Standard: "V1.4"
Title: "Policy Router - Trust Enforcement & Model Allowlist"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Router"
FilePath: "Gepetto/System/gateway/policy/router.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Policy enforcement: trust level validation, model allowlist checking, and request routing decisions."
DocID: "wp4s2-policy-router"
Visibility: "Visible"
Calls: ["Gepetto.Security.Gateway.Policy"]
DependsOn: []
---
"""

"""Policy router for trust enforcement and model allowlist.

Provides:
- Trust level validation
- Model allowlist checking
- Policy-based routing decisions
- PolicyRef integration (hot-reload ready)

Example:
    from policy.router import enforce_trust, allowed_model
    
    # Check trust level (reads from PolicyRef)
    ok, error_code = enforce_trust(request, "claude", 3)
    if not ok:
        return JSONResponse({"error": error_code}, status_code=403)
    
    # Check model allowlist (reads from PolicyRef)
    if not allowed_model("qwen2.5:32b", "claude", 3):
        return JSONResponse({"error": "MODEL_BLOCKED"}, status_code=403)
"""

from typing import Dict, Tuple, List

__version__ = "1.0.0"

__all__ = ["enforce_trust", "allowed_model", "check_escalation"]


def enforce_trust(
    request: Dict,
    client_id: str,
    trust_level: int
) -> Tuple[bool, str]:
    """Enforce trust level policies on request (PolicyRef-backed).
    
    Validates that the request is allowed based on client's trust level
    and policy settings. Checks escalation permissions if requested.
    
    Args:
        request: Request payload dict (may contain "escalate": true)
        client_id: Client identifier
        trust_level: Client's trust level (1-5)
        
    Returns:
        (allowed, error_code)
        If allowed=False, error_code is one of:
        - "TRUST_LEVEL_TOO_LOW" - Level < minimum required
        - "ESCALATION_NOT_ALLOWED" - Escalation requested but not permitted
        - "POLICY_VIOLATION" - Generic policy violation
    """
    from Gepetto.System.gateway.policy.helpers import get_active_policy
    
    # Check minimum trust level (currently all levels allowed for local queries)
    if trust_level < 1 or trust_level > 5:
        return False, "TRUST_LEVEL_TOO_LOW"
    
    # Check escalation permission if requested
    if request.get("escalate", False):
        policy = get_active_policy()
        escalation_ok = check_escalation(client_id, trust_level, policy)
        if not escalation_ok:
            return False, "ESCALATION_NOT_ALLOWED"
    
    return True, ""


def check_escalation(client_id: str, trust_level: int, policy: Dict) -> bool:
    """Check if client is allowed to escalate to external LLMs.
    
    Args:
        client_id: Client identifier
        trust_level: Client's trust level
        policy: Loaded policy dict
        
    Returns:
        True if escalation allowed, False otherwise
    """
    # Escalation requires trust level >= 3
    if trust_level < 3:
        return False
    
    # Check client-specific setting
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    
    escalation_allowed = client_cfg.get("escalation_allowed", False)
    
    return escalation_allowed


def allowed_model(
    model: str,
    client_id: str,
    trust_level: int
) -> bool:
    """Check if model is allowed for client (PolicyRef-backed).
    
    Models are whitelisted per client in trust_policy.json.
    Empty allowlist means no models allowed.
    
    Args:
        model: Model name (e.g., "qwen2.5:7b-instruct")
        client_id: Client identifier
        trust_level: Client's trust level (unused, kept for future extensions)
        
    Returns:
        True if model allowed, False otherwise
        
    Example:
        >>> allowed_model("qwen2.5:7b-instruct", "claude", 3)
        True
        >>> allowed_model("qwen2.5:32b", "claude", 3)
        False
    """
    from Gepetto.System.gateway.policy import get_allowed_models
    from Gepetto.System.gateway.policy.helpers import get_active_policy
    
    policy = get_active_policy()
    allowed_models_list = get_allowed_models(policy, client_id)
    
    # Empty list = deny all
    if not allowed_models_list:
        return False
    
    # Wildcard support: "*" allows all models
    if "*" in allowed_models_list:
        return True
    
    return model in allowed_models_list


def get_model_allowlist(client_id: str) -> List[str]:
    """Get full allowlist for client (for error messages) from PolicyRef.
    
    Args:
        client_id: Client identifier
        
    Returns:
        List of allowed model names
    """
    from Gepetto.System.gateway.policy import get_allowed_models
    from Gepetto.System.gateway.policy.helpers import get_active_policy
    
    policy = get_active_policy()
    return get_allowed_models(policy, client_id)
