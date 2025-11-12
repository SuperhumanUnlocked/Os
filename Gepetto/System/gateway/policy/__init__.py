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
from typing import Dict, Any, Optional

__version__ = "1.0.0"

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


def get_client_config(policy: Dict[str, Any], client_id: str) -> Dict[str, Any]:
    """Get merged config for a client (client-specific + defaults).
    
    Args:
        policy: Loaded policy dict
        client_id: Client identifier (e.g., 'claude', 'chatgpt')
        
    Returns:
        Merged configuration with fallbacks applied
    """
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    defaults = policy.get("defaults", {})
    trust_level = str(client_cfg.get("trust_level", 1))
    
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


def get_hourly_limit(policy: Dict[str, Any], client_id: str) -> int:
    """Get hourly token limit with fallback chain."""
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override
    if "hourly_token_limit" in client_cfg:
        return int(client_cfg["hourly_token_limit"])
    
    # Level-based default
    defaults = policy.get("defaults", {})
    level_limits = defaults.get("hourly_token_limit_by_level", {})
    trust_level = str(client_cfg.get("trust_level", 1))
    
    return int(level_limits.get(trust_level, 500))


def get_daily_limit(policy: Dict[str, Any], client_id: str) -> int:
    """Get daily token limit with fallback chain."""
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override
    if "daily_budget_tokens" in client_cfg:
        return int(client_cfg["daily_budget_tokens"])
    
    # Level-based default
    defaults = policy.get("defaults", {})
    level_limits = defaults.get("daily_token_limit_by_level", {})
    trust_level = str(client_cfg.get("trust_level", 1))
    
    return int(level_limits.get(trust_level, 8000))


def get_max_tokens_per_request(policy: Dict[str, Any], client_id: str) -> int:
    """Get max tokens per request with fallback chain."""
    clients = policy.get("external_clients", {})
    client_cfg = clients.get(client_id, {})
    
    # Client-specific override
    if "max_tokens_per_request" in client_cfg:
        return int(client_cfg["max_tokens_per_request"])
    
    # Level-based default
    defaults = policy.get("defaults", {})
    level_limits = defaults.get("max_tokens_per_request_by_level", {})
    trust_level = str(client_cfg.get("trust_level", 1))
    
    return int(level_limits.get(trust_level, 1000))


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
