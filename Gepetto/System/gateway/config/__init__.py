"""
---
Header_Standard: "V1.4"
Title: "Gateway Configuration Loader"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Config"
FilePath: "Gepetto/System/gateway/config/__init__.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Environment and trust policy configuration loader with validation."
DocID: "gw-config-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""
Purpose: Load and validate environment variables and trust_policy.json
Run: Called once at Gateway startup by api/server.py
Dependencies: os, json, pathlib (Python stdlib)
Error handling: Raises ValueError for missing/invalid configuration
"""

import json
import os
from pathlib import Path


def load_env() -> dict:
    """
    Load and validate Gateway environment configuration.
    
    Returns:
        dict: Configuration with validated values
        
    Raises:
        ValueError: If GATEWAY_HMAC_SECRET is missing or too short
    """
    secret = os.getenv("GATEWAY_HMAC_SECRET")
    
    # Hard validation: Secret must be at least 32 characters
    if not secret or len(secret) < 32:
        raise ValueError(
            "GATEWAY_HMAC_SECRET must be set and at least 32 characters long. "
            "Current length: {}".format(len(secret) if secret else 0)
        )
    
    return {
        "PORT": int(os.getenv("GATEWAY_PORT", "8082")),
        "SECRET": secret.encode("utf-8"),
        "WORKER_URL": os.getenv("GATEWAY_WORKERBEE_URL", "http://127.0.0.1:8083"),
        "CORDIS_URL": os.getenv("GATEWAY_CORDIS_URL", "http://127.0.0.1:8081"),
        "POLICY_PATH": os.getenv(
            "GATEWAY_TRUST_POLICY_PATH",
            "Gepetto/System/gateway/config/trust_policy.json"
        ),
    }


def load_policy(path: str) -> dict:
    """
    Load trust policy from JSON file.
    
    Args:
        path: Path to trust_policy.json (can be relative or absolute)
        
    Returns:
        dict: Parsed trust policy, or default empty policy if file missing
        
    Note:
        Returns {"external_clients": {}} if file doesn't exist
    """
    policy_path = Path(path)
    
    if not policy_path.exists():
        return {"external_clients": {}}
    
    try:
        return json.loads(policy_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in trust_policy.json: {e}")
