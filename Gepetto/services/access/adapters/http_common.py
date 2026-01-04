# ---
# Header_Standard: "V1.4"
# Title: "HTTP Common Utilities"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpCommon"
# FilePath: "Gepetto/services/access/adapters/http_common.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Shared utilities for HTTP adapter and routers.
#   Avoids circular imports between adapter and endpoint modules.
# Version: "1.0.0"
# DocID: "f6a789012345678901abcdef12345678"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.104.1"
# ---

"""
HTTP Common Utilities

Shared functions for HTTP adapter and routers.
Extracted to avoid circular imports between adapter and endpoint modules.

Functions:
- extract_client_id: Header-first, body-fallback extraction
- validate_client_id_for_ip: IP binding validation
- decision_to_http: AccessDecision to HTTP response mapping
"""

from fastapi import Request
from typing import Optional


def extract_client_id(request: Request, body_client_id: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """
    Extract client_id with Header-first, Body-fallback logic.
    
    Priority:
    1. X-Access-Client-Id header (primary)
    2. body.client_id (fallback)
    
    If both present and different: 403 (identity mismatch)
    
    Returns: (client_id, error_response)
    - If valid: (client_id, None)
    - If error: (None, error_dict)
    """
    # Header-first with fallback (tolerant to both header names)
    # Priority: X-Access-Client-Id (canonical) or X-Client-Id (legacy/UI)
    header_client_id = (
        request.headers.get("X-Access-Client-Id")
        or request.headers.get("X-Client-Id")
    )
    
    # Both present but different = mismatch
    if header_client_id and body_client_id and header_client_id != body_client_id:
        return None, {
            "status": "denied",
            "reason": f"Identity mismatch: header='{header_client_id}', body='{body_client_id}'"
        }
    
    # Use header if present, else body
    client_id = header_client_id or body_client_id
    
    if not client_id:
        return None, {
            "status": "error",
            "error": "MissingClientId",
            "message": "client_id required in X-Access-Client-Id header or request body"
        }
    
    return client_id, None


def validate_client_id_for_ip(request: Request, client_id: str) -> Optional[dict]:
    """
    Layer 2: Validate client_id is allowed for this IP.
    Returns error response dict if invalid, None if valid.
    """
    config = request.app.state.config
    client_ip = request.state.client_ip
    
    ip_binding = config["http"].get("ip_client_binding", {})
    allowed_clients = ip_binding.get(client_ip, [])
    
    if client_id not in allowed_clients:
        return {
            "status": "denied",
            "reason": f"client_id '{client_id}' not allowed for IP {client_ip}"
        }
    
    return None  # Valid


def decision_to_http(decision: 'AccessDecision') -> tuple[int, dict]:
    """
    Convert AccessDecision to HTTP response.
    
    Central mapper - single source of truth for HTTP responses.
    Ensures type safety and consistent status code mapping.
    
    Args:
        decision: AccessDecision dataclass from check_access()
    
    Returns:
        tuple: (status_code, response_dict)
    
    ChatGPT Corrections:
    - meta encapsulated (not blind update)
    - session_required → 401 (not 403)
    - expires_at string-safe
    """
    # Base response (safe fields only)
    response = {
        "status": decision.status,
        "client_id": decision.client_id,
        "action": decision.action,
        "path": decision.path
    }
    
    # Add optional fields if present
    if decision.reason:
        response["reason"] = decision.reason
    
    if decision.request_id:
        response["request_id"] = decision.request_id
    
    # Ensure expires_at is string (ISO format)
    if decision.expires_at:
        if isinstance(decision.expires_at, str):
            response["expires_at"] = decision.expires_at
        else:
            # Convert datetime to ISO string
            response["expires_at"] = decision.expires_at.isoformat()
    
    # Encapsulate meta (don't leak internals)
    if decision.meta:
        response["meta"] = decision.meta
    
    # Map status to HTTP code (ChatGPT-corrected)
    status_code_map = {
        "allow": 200,
        "denied": 403,
        "session_required": 401,  # ← Changed from 403 (proper auth semantics)
        "pending_confirmation": 202,
        "error": 500
    }
    
    status_code = status_code_map.get(decision.status, 500)
    
    return status_code, response
