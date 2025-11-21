"""
---
Header_Standard: "V1.4"
Title: "Policy Module - Config Loader & Fallbacks"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Security.Gateway.Policy"
FilePath: "Gepetto/System/gateway/policy/__init__.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Policy config loader with v2.1 backward-compatible fallbacks for trust levels, token limits, and redaction settings."
DocID: "wp4s2-policy-loader"
Visibility: "Visible"
Calls: []
DependsOn: ["pip:pydantic"]
---
"""

"""Policy configuration loader with backward-compatible fallbacks.

Loads trust_policy.json v2.1 and redaction_patterns.json.
Provides fallback logic for missing client-specific settings.
"""

import json
import os
from pathlib import Path
from typing import Dict, Any, Optional, Mapping

__version__ = "1.0.0"


def _get_clients_mapping(policy: Any) -> Mapping[str, Any]:
    """Normalize policy.clients access for both Pydantic and dict formats.
    
    Supports:
    - Pydantic Policy objects with .clients attribute
    - Dict-like policies with ["clients"] or ["external_clients"] keys
    
    Args:
        policy: Policy object (Pydantic) or dict
        
    Returns:
        Mapping of client_id -> client config
        
    Raises:
        TypeError: If policy format unsupported
    """
    # Pydantic Policy object
    if hasattr(policy, "clients") and policy.clients is not None:
        return policy.clients
    
    # Dict-like policy
    if isinstance(policy, Mapping):
        # Try "clients" first (v2.2+), then "external_clients" (legacy)
        clients = policy.get("clients") or policy.get("external_clients")
        if clients is not None:
            return clients
    
    raise TypeError(
        f"Unsupported policy type for clients access: {type(policy).__name__}. "
        "Expected Pydantic Policy object or dict with 'clients' key."
    )

# Module exports
__all__ = [
    "load_policy",
    "load_redaction_patterns",
    "get_client_config",
    "get_hourly_limit",
    "get_daily_limit",
    "get_max_tokens_per_request",
    "get_allowed_models",
    "get_redaction_config"
]


def load_policy(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Load trust_policy.json with validation.
    
    Args:
        config_path: Path to trust_policy.json. If None, uses default location.
        
    Returns:
        Parsed policy dictionary
        
    Raises:
        FileNotFoundError: If config file not found
        ValueError: If JSON invalid or version unsupported
    """
    if config_path is None:
        base = Path(__file__).parent.parent
        config_path = base / "config" / "trust_policy.json"
    
    with open(config_path, 'r', encoding='utf-8') as f:
        policy = json.load(f)
    
    version = policy.get("version")
    if version not in ["2.0", "2.1"]:
        raise ValueError(f"Unsupported policy version: {version}")
    
    return policy


def load_redaction_patterns(patterns_path: Optional[str] = None) -> Dict[str, Any]:
    """Load redaction_patterns.json.
    
    Args:
        patterns_path: Path to patterns file. If None, reads from policy config.
        
    Returns:
        Parsed patterns dictionary
    """
    if patterns_path is None:
        policy = load_policy()
        patterns_file = policy.get("defaults", {}).get("redaction", {}).get("patterns_file")
        if patterns_file:
            base = Path(__file__).parent.parent
            patterns_path = base / patterns_file
        else:
            # Fallback for v2.0 compatibility
            return {"version": "1.0", "patterns": []}
    
    with open(patterns_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def get_client_config(policy: Any, client_id: str) -> Dict[str, Any]:
    """Get merged config for a client (client-specific + defaults).
    
    Args:
        policy: Policy object (Pydantic) or dict
        client_id: Client identifier (e.g., 'claude', 'chatgpt')
        
    Returns:
        Merged configuration with fallbacks applied
    """
    clients = _get_clients_mapping(policy)
    client_cfg = clients.get(client_id, {})
    trust_level = client_cfg.get("trust", client_cfg.get("trust_level", 1))
    
    return {
        "client_id": client_id,
        "trust_level": int(trust_level),
        "hourly_limit": get_hourly_limit(policy, client_id),
        "daily_limit": get_daily_limit(policy, client_id),
        "max_per_request": get_max_tokens_per_request(policy, client_id),
        "allowed_models": get_allowed_models(policy, client_id),
        "redaction_enabled": client_cfg.get("redaction_enabled", True),
        "escalation_allowed": client_cfg.get("escalation_allowed", False)
    }


def get_hourly_limit(policy: Any, client_id: str) -> int:
    """Get hourly token limit with fallback chain (Pydantic/dict compatible)."""
    clients = _get_clients_mapping(policy)
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override: check budget.hourly (Pydantic or dict)
    if hasattr(client_cfg, "budget") and client_cfg.budget is not None:
        return int(client_cfg.budget.get("hourly", 4000))
    elif isinstance(client_cfg, Mapping) and "budget" in client_cfg and "hourly" in client_cfg["budget"]:
        return int(client_cfg["budget"]["hourly"])
    
    # Legacy format: hourly_token_limit
    hourly_limit = getattr(client_cfg, "hourly_token_limit", None) or (client_cfg.get("hourly_token_limit") if isinstance(client_cfg, Mapping) else None)
    if hourly_limit is not None:
        return int(hourly_limit)
    
    # Fallback: budgets.default_max_tokens or hard default
    if hasattr(policy, "budgets"):
        return int(policy.budgets.default_max_tokens or 4000)
    
    defaults = policy.get("defaults", {}) if isinstance(policy, Mapping) else {}
    return int(defaults.get("hourly_token_limit", 4000))


def get_daily_limit(policy: Any, client_id: str) -> int:
    """Get daily token limit with fallback chain (Pydantic/dict compatible)."""
    clients = _get_clients_mapping(policy)
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override: check budget.daily (Pydantic or dict)
    if hasattr(client_cfg, "budget") and client_cfg.budget is not None:
        return int(client_cfg.budget.get("daily", 40000))
    elif isinstance(client_cfg, Mapping) and "budget" in client_cfg and "daily" in client_cfg["budget"]:
        return int(client_cfg["budget"]["daily"])
    
    # Legacy format: daily_budget_tokens
    daily_limit = getattr(client_cfg, "daily_budget_tokens", None) or (client_cfg.get("daily_budget_tokens") if isinstance(client_cfg, Mapping) else None)
    if daily_limit is not None:
        return int(daily_limit)
    
    # Fallback: budgets.default_max_tokens * 10 or hard default
    if hasattr(policy, "budgets"):
        return int((policy.budgets.default_max_tokens or 4000) * 10)
    
    defaults = policy.get("defaults", {}) if isinstance(policy, Mapping) else {}
    return int(defaults.get("daily_token_limit", 40000))


def get_max_tokens_per_request(policy: Any, client_id: str) -> int:
    """Get max tokens per request with fallback chain (Pydantic/dict compatible)."""
    clients = _get_clients_mapping(policy)
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override
    if "max_tokens_per_request" in client_cfg:
        return int(client_cfg["max_tokens_per_request"])
    
    # Fallback: budgets.default_max_tokens or hard default
    if hasattr(policy, "budgets"):
        return int(policy.budgets.default_max_tokens or 8192)
    
    defaults = policy.get("defaults", {}) if isinstance(policy, Mapping) else {}
    return int(defaults.get("max_tokens_per_request", 8192))


def get_allowed_models(policy, client_id: str) -> list:
    """Get allowed models list for client.
    
    Args:
        policy: Policy dict or Policy object
        client_id: Client identifier
        
    Returns:
        List of allowed model strings (only models where value is True)
    """
    # Handle both dict and Policy object
    if hasattr(policy, '__dict__'):
        # Policy object - filter model_allowlist for True values
        if not policy.model_allowlist:
            return []
        return [model for model, allowed in policy.model_allowlist.items() if allowed]
    
    # Legacy dict format
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    
    return client_cfg.get("allowed_models", [])


def get_redaction_config(policy: Dict[str, Any]) -> Dict[str, Any]:
    """Get redaction configuration from policy."""
    defaults = policy.get("defaults", {})
    redaction = defaults.get("redaction", {})
    
    return {
        "enabled": redaction.get("enabled", True),
        "fields": redaction.get("fields", ["prompt", "response"]),
        "soft_cap_bytes": redaction.get("soft_cap_bytes", 65536),
        "truncate_at_bytes": redaction.get("truncate_at_bytes", 262144),
        "patterns_file": redaction.get("patterns_file", "config/redaction_patterns.json")
    }
