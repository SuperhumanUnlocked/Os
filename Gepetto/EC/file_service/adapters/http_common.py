# ---
# Header_Standard: "V1.4"
# Title: "HTTP Common Utilities"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.HttpCommon"
# FilePath: "Gepetto/EC/file_service/adapters/http_common.py"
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

    # BL-051 AP-10.5b F6/F7: resolver diagnostics so HTTP callers can
    # distinguish file-not-found-because-deleted from
    # file-not-found-because-root-changed without re-running the resolver.
    # Identity-only failures above the resolver leave these fields None
    # in the AccessDecision; we only emit them when set.
    if decision.resolved_path is not None:
        response["resolved_path"] = decision.resolved_path
    if decision.client_workspace_root is not None:
        response["client_workspace_root"] = decision.client_workspace_root
    if decision.requested_path_kind is not None:
        response["requested_path_kind"] = decision.requested_path_kind

    # BL-051 AP-10.5b F1: approval-axis fields. AccessDecision is the
    # single source of truth (Option I). HTTP forwards verbatim; the
    # decision_to_http mapper does not interpret reason strings.
    if decision.approval_mode is not None:
        response["approval_mode"] = decision.approval_mode
    if decision.approval_outcome is not None:
        response["approval_outcome"] = decision.approval_outcome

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


def diagnostics_dict(decision: 'AccessDecision') -> dict:
    """
    Extract the 6 diagnostic fields from an AccessDecision as a dict
    suitable for **-spreading into a success-path response.

    BL-051 AP-10.5b F1 + F6/F7: success responses (HTTP 200, MCP
    success) are built manually by individual endpoints/handlers. To
    keep diagnostic propagation consistent with decision_to_http (which
    handles non-success responses and already emits client_id), this
    helper returns the same fields in the same `is not None`-guarded
    form (client_id is required on AccessDecision and therefore always
    set).

    Both the HTTP success-path endpoints in http_endpoints_fileops.py
    and the MCP adapter in mcp_adapter.py call this helper so the
    diagnostic fields appear identically across all response
    surfaces.

    Args:
        decision: AccessDecision dataclass from check_access().

    Returns:
        Dict with up to 6 keys:
          - client_id               (always set; required dataclass field)
          - resolved_path           (only if not None)
          - client_workspace_root   (only if not None)
          - requested_path_kind     (only if not None)
          - approval_mode           (only if not None)
          - approval_outcome        (only if not None)
        Caller spreads with **diagnostics_dict(decision) into the
        response dict.
    """
    out: dict = {"client_id": decision.client_id}
    if decision.resolved_path is not None:
        out["resolved_path"] = decision.resolved_path
    if decision.client_workspace_root is not None:
        out["client_workspace_root"] = decision.client_workspace_root
    if decision.requested_path_kind is not None:
        out["requested_path_kind"] = decision.requested_path_kind
    if decision.approval_mode is not None:
        out["approval_mode"] = decision.approval_mode
    if decision.approval_outcome is not None:
        out["approval_outcome"] = decision.approval_outcome
    return out


# ============================================
# Ops Helpers (Phase 2.6)
# ============================================

def normalize_path(path: str) -> str:
    """
    Segment-based canonical path normalization for Ops responses.
    
    Rules:
    - Must be relative (no leading /)
    - No absolute paths
    - No drive letters (C:, D:, etc.)
    - No '..' segments (path traversal)
    - Forward slashes only (PurePosixPath)
    
    Raises:
        ValueError: If path violates any rule
    """
    from pathlib import PurePosixPath
    
    # Check for drive letters (Windows absolute)
    if len(path) >= 2 and path[1] == ':':
        raise ValueError(f"Drive letters not allowed: {path}")
    
    # Check for absolute path
    if path.startswith('/') or path.startswith('\\'):
        raise ValueError(f"Absolute paths not allowed: {path}")
    
    # Normalize with PurePosixPath (segment-based)
    try:
        normalized = PurePosixPath(path)
    except Exception as e:
        raise ValueError(f"Invalid path: {path} ({e})")
    
    # Check for '..' in segments (traversal)
    if '..' in normalized.parts:
        raise ValueError(f"Path traversal not allowed: {path}")
    
    # Return as string (forward slashes only)
    return str(normalized)


def extract_and_validate_ops_client(request: Request) -> tuple[Optional[str], Optional['JSONResponse']]:
    """
    Extract client_id for Ops endpoints (Header-only, NO body).
    Validates IP binding AND governance authorization (BL-046 Slice 1 C-3).
    
    Three-layer authorization:
      Layer 1: Header extraction (X-Access-Client-Id or X-Client-Id)
      Layer 2: IP binding (validate_client_id_for_ip against ip_client_binding)
      Layer 3: Governance authorization (MKStore.governance_authorized) [C-3]
    
    Layer 3 applies to ALL /ops/* routes via this single helper:
      - /ops/clients/*   (EC/file_service)
      - /ops/pending/*   (M2/flow, includes approve/reject)
      - /ops/workspace/* (M2/boundary)
      - /ops/sessions/*  (M2/identity)
    
    Failure modes (all 403):
      - unknown_client          : client_id not present in MK/governance.db
      - unoccupied_slot         : slot exists but display_name IS NULL
      - not_governance_authorized: occupied slot but governance_authorized=0
    
    DB-level errors (FileNotFoundError, sqlite3 errors) propagate -> FastAPI 500.
    This is intentional fail-closed: a governance DB outage must alarm the
    operator, not be masked as a benign 403. See Tracker DR-5.
    
    Args:
        request: FastAPI request
    
    Returns:
        tuple: (client_id, error_response)
        - If valid: (client_id, None)
        - If error: (None, JSONResponse)
    
    ChatGPT Correction: Ops endpoints use NO body client_id (security).
    """
    from fastapi.responses import JSONResponse
    
    # Layer 1: Extract from header only (no body fallback for Ops)
    # Tolerant to both X-Access-Client-Id (canonical) and X-Client-Id (legacy/UI)
    client_id = (
        request.headers.get("X-Access-Client-Id")
        or request.headers.get("X-Client-Id")
    )
    
    if not client_id:
        return None, JSONResponse(
            {"status": "error", "error": "MissingClientId",
             "message": "X-Access-Client-Id header required"},
            status_code=400
        )
    
    # Layer 2: Validate IP binding
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)
    
    # Layer 3: Governance authorization (BL-046 Slice 1 C-3, Q3-B).
    # MKStore is the single source of truth for who may operate /ops/*.
    svc = request.app.state.access_service
    client = svc.mk_store.get_client(client_id)
    
    if client is None:
        return None, JSONResponse(
            {"status": "denied", "reason": "unknown_client"},
            status_code=403
        )
    if client.display_name is None:
        return None, JSONResponse(
            {"status": "denied", "reason": "unoccupied_slot"},
            status_code=403
        )
    if not client.governance_authorized:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_governance_authorized"},
            status_code=403
        )
    
    return client_id, None


def check_actor_non_identity(
    approving_client_id: str,
    requesting_client_id: str,
) -> Optional['JSONResponse']:
    """
    Enforce Actor≠Actor governance invariant: a client may not approve
    or reject its own request.
    
    BL-046 Slice 1 C-3 (Q3-B / DR-4): Renamed from check_ops_authorization
    and stripped to its essence. The previous version conflated two
    distinct concepts:
    
      1. Ops authorization ("may this client perform Ops?")
         → now lives in extract_and_validate_ops_client (Layer 3,
           MKStore.governance_authorized)
      2. Actor non-identity ("may this client approve its own request?")
         → stays here, separate, irreducible
    
    Splitting them clarifies the security model: authorization decides
    *who* may call Ops at all; this invariant decides *what* an authorized
    actor may not do.
    
    Args:
        approving_client_id:  Client performing approve/reject
        requesting_client_id: Client who created the request
    
    Returns:
        None if invariant holds, JSONResponse(403) if violated.
    
    Governance Invariant: Requesting client ≠ Approving client.
    """
    from fastapi.responses import JSONResponse
    
    if approving_client_id == requesting_client_id:
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Cannot approve own request (Actor≠Actor invariant)"},
            status_code=403
        )
    
    return None  # Invariant holds
