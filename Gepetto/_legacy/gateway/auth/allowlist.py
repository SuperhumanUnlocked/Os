"""
---
Header_Standard: "V1.4"
Title: "Client Allowlist Validation"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Auth.Allowlist"
FilePath: "Gepetto/System/gateway/auth/allowlist.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Client-ID and API-Key validation against trust policy allowlist."
DocID: "gw-auth-allowlist-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""
Purpose: Validate client identity and optional API keys against trust_policy.json
Run: Called from api/server.py before routing authenticated requests
Dependencies: hashlib (Python stdlib)
Error handling: Returns False for unknown clients or invalid keys, never raises
"""

import hashlib


def is_allowed(client_id: str, policy: dict) -> bool:
    """
    Check if client_id exists in trust policy allowlist.
    
    Args:
        client_id: Client identifier from X-Client-Id header
        policy: Loaded trust_policy.json dict
        
    Returns:
        True if client is in allowlist, False otherwise
    """
    # Primary: 'clients' (canonical), fallback: 'external_clients' (legacy)
    clients = policy.get("clients") or policy.get("external_clients") or {}
    return client_id in clients


def verify_api_key(client_id: str, api_key: str | None, policy: dict) -> bool:
    """
    Verify API key hash if policy requires it for this client.
    
    Args:
        client_id: Client identifier from X-Client-Id header
        api_key: Optional API key from X-Api-Key header
        policy: Loaded trust_policy.json dict
        
    Returns:
        True if API key is valid or not required, False if invalid
        
    Note:
        Policy format for api_key_hash: "sha256:<hex>" or just "<hex>"
    """
    # Primary: 'clients' (canonical), fallback: 'external_clients' (legacy)
    clients = policy.get("clients") or policy.get("external_clients") or {}
    entry = clients.get(client_id, {})
    target_hash = entry.get("api_key_hash")
    
    # No API key required for this client
    if not target_hash:
        return True
    
    # Compute SHA256 of provided key
    provided_hash = hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()
    
    # Strip optional "sha256:" prefix from target
    if ":" in target_hash:
        target_hash = target_hash.split(":", 1)[-1]
    
    return provided_hash == target_hash
