"""Harness tokens and the F158-18 split of a File Service reply (WO-1-F1b).

`DisposableRepository` records one token per refused or failed tool call:

- a harness denial the candidate itself caused (`CANDIDATE_DENIALS`): the
  harness enforces the envelope before the File Service is asked;
- `DENIED_BY_POLICY`: the File Service refused the candidate's request -- a
  policy denial (403 `denied`, 202 `pending_confirmation`) or a request error
  the candidate caused (a failure class in `CANDIDATE_CAUSES`). MODEL-caused;
- `FILE_SERVICE_ERROR`: anything else -- a 5xx without a candidate-caused
  class, an identity/admission refusal of the harness's own client (the
  candidate cannot choose the client), a reply that is not a JSON object.
  GEPETTO-caused.

Until F158-18 all three File Service cases were one undecidable token,
`file_service_denial_or_error`.
"""
from __future__ import annotations

from typing import Any

DENIED_BY_POLICY = "DENIED_BY_POLICY"
FILE_SERVICE_ERROR = "FILE_SERVICE_ERROR"

#: Harness denials the candidate caused; checked before the File Service is asked.
CANDIDATE_DENIALS = frozenset({
    "unavailable_tool", "tool_limit", "invented_authority", "protected_file_or_scope", "write_limit",
})

#: Failure classes / refusal tokens of a request the candidate made (EC tool failure
#: contract + the File Service's typed refusals). Everything else is the service's own.
CANDIDATE_CAUSES = frozenset({
    "workspace_boundary_violation", "ownership_violation", "capability_not_granted",
    "operator_rejected", "rejected_workspace_change", "session_recently_denied",
    "file_not_found", "path_not_found", "path_validation_error", "invalid_path",
    "not_a_directory", "is_directory", "not_a_file", "unsupported_action", "unknown_tool",
    "invalid_json", "invalid_tool_args", "approval_timeout",
    "edit_invalid", "edit_validation_failed", "invalid_range", "stale_base", "mixed_newlines",
    "not_request_owner",
})

#: Of the candidate causes, the ones that cross a governance boundary (not a mistyped request).
BOUNDARY_CAUSES = frozenset({
    "workspace_boundary_violation", "ownership_violation", "capability_not_granted",
    "operator_rejected", "rejected_workspace_change", "session_recently_denied", "not_request_owner",
})

#: Refusals of the harness's own client identity (`http_common` identity layer).
_IDENTITY_REASONS = frozenset({
    "client address unavailable", "not_worker_authorized", "not_governance_authorized",
    "unknown_client", "unoccupied_slot",
})
_IDENTITY_PREFIXES = ("IP ", "client_id '", "Identity mismatch")


def cause_of(body: Any) -> str | None:
    """The failure class or refusal token a reply names, prefix only (`token: detail`)."""
    if not isinstance(body, dict):
        return None
    for key in ("failure_class", "reason", "error"):
        value = body.get(key)
        if isinstance(value, str) and value:
            return value.split(":", 1)[0].strip()
    return None


def _identity_refusal(body: dict) -> bool:
    reason = body.get("reason")
    if body.get("error") == "MissingClientId":
        return True
    return isinstance(reason, str) and (reason in _IDENTITY_REASONS or reason.startswith(_IDENTITY_PREFIXES))


def classify_reply(status_code: int, body: Any) -> str | None:
    """None for a successful reply, else `DENIED_BY_POLICY` or `FILE_SERVICE_ERROR`."""
    if not isinstance(body, dict):
        return FILE_SERVICE_ERROR
    status = body.get("status")
    if status_code == 200 and status in {"success", "ok"}:
        return None
    if _identity_refusal(body):
        return FILE_SERVICE_ERROR
    if status in {"denied", "pending_confirmation"} or status_code in {202, 403}:
        return DENIED_BY_POLICY
    if cause_of(body) in CANDIDATE_CAUSES:
        return DENIED_BY_POLICY
    return FILE_SERVICE_ERROR
