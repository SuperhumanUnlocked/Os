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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Shared utilities for HTTP adapter and routers.
#   Avoids circular imports between adapter and endpoint modules.
# Version: "1.0.0"
# DocID: "f6a789012345678901abcdef12345678"
# Visibility: "Visible"
# DependsOn:
#   - "pip:fastapi@0.138.2"
# ---

"""Shared HTTP helpers for the adapter and routers: client-id identity
(extract / IP-binding / ops-gates) and the OperationResult /
Routed*Result → HTTP status+body renderers. Extracted to avoid circular
imports between adapter and endpoint modules.
"""

from fastapi import Request
from typing import TYPE_CHECKING, Optional

from Gepetto.EC.file_service.identity_resolver import resolve_identity
from Gepetto.MK.governance.identity import Outcome, ResolvedFrom
from Gepetto.M2.flow.surface_projection import (
    filter_diagnostics,
    project_poll_body,
    project_status_body,
)
from Gepetto.M2.flow.wire_renderers import poll_to_wire, read_to_wire

if TYPE_CHECKING:
    from Gepetto.M2.flow.operation_result import OperationResult
    from Gepetto.M2.flow.routed_results import (
        RoutedPollResult,
        RoutedReadResult,
        RoutedWriteResult,
    )


def extract_client_id(request: Request, body_client_id: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
    """Resolve client_id, header-first (X-Access-Client-Id canonical /
    X-Client-Id legacy) with body fallback. Both present and differing →
    identity-mismatch error. Returns (client_id, None) or (None, error_dict).
    """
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
    """Layer 2: resolve client_id against its client_bindings for the request IP.

    BL-062 AP-4: sourced from governance.db (the durable SoT), NOT service.yaml.
    Internal clients must present a request IP matching an active ip_allowlist
    binding (exact or CIDR); resolution also rejects unknown/inactive/kind-
    mismatched identities. Fail-closed: any non-RESOLVED outcome is a denial.
    Returns an error dict on denial, None if resolved.
    """
    mk_store = request.app.state.access_service.mk_store
    client_ip = request.state.client_ip

    resolution = resolve_identity(
        mk_store,
        client_id=client_id,
        presented_value=client_ip,
        resolved_from=ResolvedFrom.HEADER_IP,
    )
    if resolution.outcome is Outcome.RESOLVED:
        return None  # Valid

    return {
        "status": "denied",
        "reason": (
            f"client_id '{client_id}' not resolved for IP {client_ip} "
            f"({resolution.failure.value})"
        ),
    }


def operation_result_http_status(result: 'OperationResult') -> int:
    """Map an OperationResult to its HTTP status — SSOT for the mutation
    endpoints (approve/reject) so the mapping never forks into parallel
    if/elif chains. System errors (DB/disk/OS) never reach here; they
    propagate as exceptions → HTTP 500 at the endpoint. A 'failed' outcome
    without a valid failure_class raises (Hub-contract violation).
    """
    outcome = result.outcome

    if outcome in ("executed", "approved", "rejected", "expired"):
        return 200
    if outcome in ("created", "pending"):
        return 202
    if outcome in ("not_pending", "not_approved"):
        return 409
    if outcome == "not_found":
        return 404
    if outcome == "failed":
        if result.failure_class == "integrity":
            return 422
        if result.failure_class == "domain":
            return 200
        raise ValueError(
            f"OperationResult(request_id={result.request_id!r}) has "
            f"outcome='failed' without a valid failure_class "
            f"(got {result.failure_class!r}). Hub contract violation — "
            f"failed must carry failure_class per concept §3 TQ-1."
        )

    raise ValueError(
        f"Unknown OperationResult.outcome {outcome!r} — not in TQ-2 table. "
        f"Update operation_result_http_status() if OperationOutcome literal "
        f"was extended."
    )


# ============================================
# Routed*Result → HTTP Renderers
# ============================================

# Failure-class → HTTP status. Shared by the read + write renderers; the
# failure-class vocabulary is identical across route_read / route_write
# (operation_router._FC_*). Anything not listed falls to 500 — a router
# failure_class without a mapping is an internal error, never a silent
# 200 OK.
_ROUTED_ERROR_STATUS = {
    "edit_invalid": 422,
    "edit_validation_failed": 422,
    "s1_unavailable": 503,
    "limits_unavailable": 503,
    "hub_unavailable": 503,
    "hash_unavailable": 503,
    "unsupported_action": 400,
}


def _routed_error_to_http(routed, include_audit: bool = False) -> tuple[int, dict]:
    """Map a Routed*Result with outcome='error' to (status_code, body).

    Used by routed_write_to_http (write-error path). Status from
    _ROUTED_ERROR_STATUS (default 500). The body surfaces failure_class +
    reason; diagnostics are audit surface (AP-7) — flattened only when
    include_audit is True (HTTP requester body omits them by default).
    edit_validation_failed carries per-edit details in
    diagnostics['edit_details'] (set by the router), surfaced only under audit.
    """
    failure_class = routed.failure_class
    status_code = _ROUTED_ERROR_STATUS.get(failure_class, 500)
    body: dict = {"status": "error"}
    if routed.reason is not None:
        body["reason"] = routed.reason
    if failure_class is not None:
        body["failure_class"] = failure_class
    body.update(filter_diagnostics(routed.diagnostics, include_audit))
    return status_code, body


def routed_read_to_http(routed: 'RoutedReadResult') -> tuple[int, dict]:
    """Render a RoutedReadResult to (status_code, body).

    outcome is the primary discriminator:
      - success            → 200, data + diagnostics flattened
      - denied             → 403, reason verbatim (binary denied +
                             anti-enumeration: the not_found-family is
                             denied, not 404; exact reason stays in body)
      - session_required   → 202, read mirror of write pending_confirmation
      - error              → shared failure-class mapper
    """
    outcome = routed.outcome
    wire = read_to_wire(routed)
    body = project_status_body(wire)
    if outcome == "success":
        return 200, body
    if outcome == "denied":
        return 403, body
    if outcome == "session_required":
        return 202, body
    # outcome == "error"
    status_code = _ROUTED_ERROR_STATUS.get(routed.failure_class, 500)
    return status_code, body


def routed_read_multi_entry_to_http(routed: 'RoutedReadResult', path: str) -> dict:
    """Render one read_multi per-path entry via the single-read projection."""
    body = project_status_body(read_to_wire(routed))
    body.setdefault("path", path)
    return body


def routed_write_to_http(
    routed: 'RoutedWriteResult',
    include_audit: bool = False,
) -> tuple[int, dict]:
    """Render a RoutedWriteResult to (status_code, body).

    Symmetric to routed_read_to_http. `data`, `request_id` and the functional
    `meta` (request_id/expires_in_minutes/target_pre_hash) are always present;
    `diagnostics` is audit surface (AP-7) flattened only when include_audit is
    True. The HTTP requester body omits diagnostics by default (no HTTP debug
    surface).
      - success              → 200, data (+ diagnostics under audit)
      - pending_confirmation → 202, request_id + pending meta (+ diagnostics
                               under audit). HTTP does not run the MCP fast-path
                               poll loop; the client polls /ops/pending.
      - denied               → 403, reason verbatim
      - error                → shared failure-class mapper
    """
    outcome = routed.outcome
    if outcome == "success":
        body: dict = {"status": "success"}
        body.update(routed.data or {})
        body.update(filter_diagnostics(routed.diagnostics, include_audit))
        return 200, body
    if outcome == "pending_confirmation":
        body = {"status": "pending_confirmation"}
        if routed.request_id is not None:
            body["request_id"] = routed.request_id
        body.update(routed.data or {})
        if routed.meta:
            body["meta"] = dict(routed.meta)
        body.update(filter_diagnostics(routed.diagnostics, include_audit))
        return 202, body
    if outcome == "denied":
        body = {"status": "denied"}
        if routed.reason is not None:
            body["reason"] = routed.reason
        body.update(filter_diagnostics(routed.diagnostics, include_audit))
        return 403, body
    # outcome == "error"
    return _routed_error_to_http(routed, include_audit)


# Poll error-outcome -> HTTP status for the worker poll surface. Default 500.
_POLL_ERROR_STATUS: dict[str, int] = {
    # Anti-IDOR: foreign owner and unknown anchor both collapse to
    # ownership_violation upstream (route_poll), indistinguishable from outside.
    "ownership_violation": 403,
    "s1_unavailable": 503,  # transient store/backend failure
}


def routed_poll_to_http(routed: 'RoutedPollResult') -> tuple[int, dict]:
    """Render a RoutedPollResult to (status_code, body) for the worker poll
    surface (GET /ops/sessions/self/poll).

    The worker discriminates on ``outcome`` in the body, so every non-error
    poll state is a 200 -- the poll request itself succeeded; the governance
    state (approved / session_required / denied / rejected / expired) lives in
    the body. Only true poll errors carry a non-200: ownership_violation -> 403
    (Anti-IDOR), s1_unavailable -> 503 (transient), anything else -> 500.
    """
    outcome = routed.outcome
    wire = poll_to_wire(routed)
    body = project_poll_body(wire)
    if outcome == "error":
        status_code = _POLL_ERROR_STATUS.get(routed.failure_class, 500)
        return status_code, body
    return 200, body


def normalize_path(path: str) -> str:
    """Canonicalise a relative path; raise ValueError on violations
    (absolute path, drive letter, '..' traversal). Returns forward-slash
    form (PurePosixPath).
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
    """Header-only client_id gate for all /ops/* routes (no body fallback).

    Layers: header → IP binding → MKStore.governance_authorized. Denials
    (403): unknown_client, unoccupied_slot (display_name NULL),
    not_governance_authorized; missing header → 400. DB errors propagate as
    500 — fail-closed, a governance-DB outage must alarm, not mask as 403.
    Returns (client_id, None) or (None, JSONResponse).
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
    
    # Layer 3: Governance authorization.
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


def extract_and_validate_worker_self_read(
    request: Request,
    owner_client_id: Optional[str],
) -> tuple[Optional[str], Optional['JSONResponse']]:
    """Header-only gate for the worker self-read on GET /ops/pending/{id}.

    Layers: header → IP binding → MKStore.worker_authorized → owner-match.
    Capability-based (any worker_authorized carrier, no hardcoded ids).
    Owner-match is anti-spoof: owner_client_id is the server-persisted
    request owner (hub.get_request(id).details['client_id']), never
    wire-supplied; unknown id → None → fails. Anti-IDOR: the handler
    discards this error and falls back to the governance gate, so unknown
    and foreign ids return an identical denial.
    Returns (client_id, None) or (None, JSONResponse).
    """
    from fastapi.responses import JSONResponse

    # Layer 1: Header only (no body fallback for Ops)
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

    # Layer 3: Worker capability. MKStore is the single source of truth.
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
    if not client.worker_authorized:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_worker_authorized"},
            status_code=403
        )

    # Layer 4: Owner-match against the server-persisted owner (Anti-Spoof).
    if owner_client_id is None or owner_client_id != client_id:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_request_owner"},
            status_code=403
        )

    return client_id, None


def extract_and_validate_worker_self(
    request: Request,
) -> tuple[Optional[str], Optional['JSONResponse']]:
    """Header-only gate for a worker acting on its OWN session-scoped resource
    (GET /ops/sessions/self/poll). Layers: header -> IP binding ->
    worker_authorized. Deliberately has NO owner-match layer: the polled
    resource is derived server-side as ``session:<authenticated_client_id>``,
    so 'self' is structural -- there is no wire-supplied target to spoof, and a
    worker can only ever poll its own session. This is the worker-self exception
    to the otherwise governance-gated /ops/sessions/* surface (operator
    management). Distinct from extract_and_validate_worker_self_read, which is
    bound to a ConfirmationHub record owner.
    Returns (client_id, None) or (None, JSONResponse).
    """
    from fastapi.responses import JSONResponse

    # Layer 1: Header only (no body fallback for Ops).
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

    # Layer 2: IP binding.
    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)

    # Layer 3: Worker capability (MKStore is the single source of truth).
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
    if not client.worker_authorized:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_worker_authorized"},
            status_code=403
        )

    return client_id, None


def check_actor_non_identity(
    approving_client_id: str,
    requesting_client_id: str,
) -> Optional['JSONResponse']:
    """Enforce the Actor≠Actor invariant: a client may not approve or reject
    its own request — orthogonal to ops-authorization (which gates who may
    call /ops at all). Returns None if the invariant holds, JSONResponse(403)
    if violated.
    """
    from fastapi.responses import JSONResponse
    
    if approving_client_id == requesting_client_id:
        return JSONResponse(
            {"status": "denied", "error": "Forbidden",
             "reason": "Cannot approve own request (Actor≠Actor invariant)"},
            status_code=403
        )
    
    return None  # Invariant holds
