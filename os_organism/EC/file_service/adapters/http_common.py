"""Shared HTTP helpers for the adapter and routers: client-id identity
(extract / IP-binding / ops-gates) and the OperationResult /
Routed*Result → HTTP status+body renderers. Extracted to avoid circular
imports between adapter and endpoint modules.
"""

from typing import TYPE_CHECKING, Optional

from fastapi import Request

from os_organism.EC.file_service.identity_resolver import resolve_identity
from os_organism.M2.flow.surface_projection import (
    filter_diagnostics,
    project_poll_body,
    project_status_body,
)
from os_organism.M2.flow.wire_renderers import poll_to_wire, read_to_wire
from os_organism.MK.governance.identity import Outcome, ResolvedFrom, governance_holder

if TYPE_CHECKING:
    from fastapi.responses import JSONResponse

    from os_organism.M2.flow.operation_result import OperationResult
    from os_organism.M2.flow.routed_results import (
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

    if header_client_id and body_client_id and header_client_id != body_client_id:
        return None, {
            "status": "denied",
            "reason": f"Identity mismatch: header='{header_client_id}', body='{body_client_id}'"
        }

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

    Sourced from governance.db (the durable SoT), NOT service.yaml.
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
        return None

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

# Failure class / typed refusal -> HTTP status: the ONE table every renderer
# reads (file routes and the generic capability route alike, F165-07). The
# caller-correctable edit refusals answer as such -- a stale or mixed-newline
# target is a conflict with the file's current state (409), an out-of-file
# range is a bad request value (422). Anything not listed falls to 500: an
# unmapped failure is an internal error, never a silent 200 OK.
REFUSAL_HTTP_STATUS: dict[str, int] = {
    "edit_invalid": 422,
    "edit_validation_failed": 422,
    "invalid_range": 422,
    "stale_base": 409,
    "mixed_newlines": 409,
    "s1_unavailable": 503,
    "hub_unavailable": 503,
    "hash_unavailable": 503,
    "unsupported_action": 400,
}


def refusal_http_status(reason: Optional[str]) -> int:
    """The HTTP status of a routed failure class or typed refusal token."""
    if reason is None:
        return 500
    return REFUSAL_HTTP_STATUS.get(reason, 500)


def _routed_error_to_http(routed, include_audit: bool = False) -> tuple[int, dict]:
    """Map a Routed*Result with outcome='error' to (status_code, body).

    Used by the write and capability renderers. Status from
    refusal_http_status (default 500). The body always carries a `reason`,
    with the MCP default (the failure class, else operation_failed) when the
    router gave none, plus failure_class; diagnostics are audit surface —
    flattened only when include_audit is True (HTTP requester body omits
    them by default). edit_validation_failed carries per-edit details in
    diagnostics['edit_details'] (set by the router), surfaced only under audit.
    """
    failure_class = routed.failure_class
    status_code = refusal_http_status(failure_class)
    body: dict = {"status": "error"}
    body["reason"] = routed.reason or failure_class or "operation_failed"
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
    return refusal_http_status(routed.failure_class), body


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
    `diagnostics` is audit surface flattened only when include_audit is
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


def routed_capability_to_http(routed, include_audit: bool = False) -> tuple[int, dict]:
    """Render a RoutedCapabilityResult (the generic, non-file route) to
    (status_code, body).
      - success → 200, the execution payload (+ diagnostics under audit)
      - denied  → 403, reason verbatim
      - error   → shared failure-class mapper, the same table as the file
                  routes (an executor's typed refusal is keyed by its token;
                  an unmapped one is 500); a carried refusal adds its
                  payload fields
    """
    if routed.outcome == "success":
        body: dict = {"status": "success", **routed.payload}
        body.update(filter_diagnostics(routed.diagnostics, include_audit))
        return 200, body
    if routed.outcome == "denied":
        body = {"status": "denied"}
        if routed.reason is not None:
            body["reason"] = routed.reason
        body.update(filter_diagnostics(routed.diagnostics, include_audit))
        return 403, body
    status_code, body = _routed_error_to_http(routed, include_audit)
    if routed.result is not None:
        body.update(routed.payload)
    return status_code, body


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

    if len(path) >= 2 and path[1] == ':':
        raise ValueError(f"Drive letters not allowed: {path}")

    if path.startswith('/') or path.startswith('\\'):
        raise ValueError(f"Absolute paths not allowed: {path}")

    try:
        normalized = PurePosixPath(path)
    except Exception as e:
        raise ValueError(f"Invalid path: {path} ({e})") from e

    if '..' in normalized.parts:
        raise ValueError(f"Path traversal not allowed: {path}")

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

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)

    # BL-165: identity through the capability gate (unknown_client /
    # unoccupied_slot, today's tokens); the authz flag is read from the
    # snapshot it returns.
    client = request.app.state.operation_router.identity(client_id)
    if getattr(client, "status", None) == "denied":
        return None, JSONResponse(
            {"status": "denied", "reason": client.reason.value},
            status_code=403
        )
    if not governance_holder(client_id) or not client.governance_authorized:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_governance_authorized"},
            status_code=403
        )
    
    return client_id, None


def extract_and_validate_worker_self_read(
    request: Request,
    request_id: str,
) -> tuple[Optional[str], Optional['JSONResponse']]:
    """Header-only gate for the worker self-read on GET /ops/pending/{id}.

    Layers: header → IP binding → gate identity + worker_authorized →
    ``authorize(PollRef)`` (BL-165: ownership against the persisted owner,
    then the originating action's current grant -- the gate, not a hub read
    here). Capability-based (any worker_authorized carrier, no hardcoded
    ids); unknown and foreign ids are one denial. Anti-IDOR: the handler
    discards this error and falls back to the governance gate, so unknown
    and foreign ids return an identical denial.
    Returns (client_id, None) or (None, JSONResponse).
    """
    from fastapi.responses import JSONResponse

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

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)

    # BL-165: identity through the capability gate (unknown_client /
    # unoccupied_slot, today's tokens); the authz flag is read from the
    # snapshot it returns.
    client = request.app.state.operation_router.identity(client_id)
    if getattr(client, "status", None) == "denied":
        return None, JSONResponse(
            {"status": "denied", "reason": client.reason.value},
            status_code=403
        )
    if not client.worker_authorized:
        return None, JSONResponse(
            {"status": "denied", "reason": "not_worker_authorized"},
            status_code=403
        )

    decision = request.app.state.operation_router.authorize_poll(
        client_id, request_id
    )
    if decision.status == "denied":
        reason = (
            "not_request_owner"
            if decision.reason.value == "ownership_violation"
            else decision.reason.value
        )
        return None, JSONResponse(
            {"status": "denied", "reason": reason},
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

    error = validate_client_id_for_ip(request, client_id)
    if error:
        return None, JSONResponse(error, status_code=403)

    # BL-165: identity through the capability gate (unknown_client /
    # unoccupied_slot, today's tokens); the authz flag is read from the
    # snapshot it returns.
    client = request.app.state.operation_router.identity(client_id)
    if getattr(client, "status", None) == "denied":
        return None, JSONResponse(
            {"status": "denied", "reason": client.reason.value},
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

    return None
