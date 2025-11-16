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
    
    Multi-level ENV discovery (priority order):
    1. OS environment variables (highest priority)
    2. .env.local / .env in gateway/config/
    3. .env.local / .env in Gepetto/
    4. .env.local / .env in project root (D:\ai)
    
    Returns:
        dict: Configuration with validated values
        
    Raises:
        ValueError: If GATEWAY_HMAC_SECRET is missing or too short
    """
    # Build search paths (global → specific)
    cfg_dir = Path(__file__).resolve().parent           # gateway/config
    gateway_dir = cfg_dir.parent                        # gateway
    system_dir = gateway_dir.parent                     # System
    gepetto_dir = system_dir.parent                     # Gepetto
    repo_root = gepetto_dir.parent                      # D:\ai
    
    search_bases = [repo_root, gepetto_dir, gateway_dir]
    env = {}
    
    # Load .env files (global → specific, later overrides earlier)
    for base in search_bases:
        for filename in (".env", ".env.local"):
            filepath = base / filename
            if not filepath.exists():
                continue
            
            try:
                for line in filepath.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    env[key.strip()] = value.strip()
            except Exception:
                # Skip malformed .env files silently
                pass
    
    # OS environment overrides everything
    env.update(os.environ)
    
    # Extract secret with fallback to legacy names
    secret = env.get("GATEWAY_HMAC_SECRET") or env.get("SECRET")
    
    # Hard validation: Secret must be at least 32 characters
    if not secret or len(secret) < 32:
        raise ValueError(
            "GATEWAY_HMAC_SECRET must be set and at least 32 characters long. "
            "Current length: {}".format(len(secret) if secret else 0)
        )
    
    return {
        "PORT": int(env.get("GATEWAY_PORT") or env.get("PORT") or "8082"),
        "SECRET": secret.encode("utf-8"),
        "WORKER_URL": env.get("GATEWAY_WORKERBEE_URL") or env.get("WORKER_URL") or "http://127.0.0.1:8083",
        "CORDIS_URL": env.get("GATEWAY_CORDIS_URL") or env.get("CORDIS_URL") or "http://127.0.0.1:8081",
        "POLICY_PATH": env.get("GATEWAY_TRUST_POLICY_PATH") or env.get("POLICY_PATH") or "Gepetto/System/gateway/config/trust_policy.json",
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
