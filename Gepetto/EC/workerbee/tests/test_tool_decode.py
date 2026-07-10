# ---
# Header_Standard: "V1.4"
# Title: "S5 Tool-Failure Decode Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ToolDecode"
# FilePath: "Gepetto/EC/workerbee/tests/test_tool_decode.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for the anti-corruption decode layer: denied-reason prefix
#   mapping, body-failure_class priority, Hub-token mapping, UNKNOWN fallback,
#   outcome/scope consistency, decode purity, and the separate pre-Epoptis
#   audit side-effect.
# DocID: "wb-test-tooldecode-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ToolDecode"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

import logging

import pytest

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_remediation,
    canonical_terminal_scope,
)
from Gepetto.EC.workerbee.tool_decode import (
    DecodedFailure,
    decode_poll_failure,
    decode_tool_failure,
    decoded_from_class,
    maybe_emit_pre_epoptis_audit,
)


# Denied branch — reason-prefix mapping


@pytest.mark.parametrize("reason,exp_class,exp_outcome,exp_scope", [
    ("workspace_boundary_violation: ../etc/passwd",
     "workspace_boundary_violation", "denied", "call"),
    ("file_not_found", "file_not_found", "error", "call"),
    ("invalid_path: bad path", "invalid_path", "error", "call"),
    ("workspace_root_invalid: root gone",
     "client_root_unverifiable", "rejected", "task"),
    ("outside_client_root", "workspace_boundary_violation", "denied", "call"),
])
def test_decode_denied_reason_prefix(reason, exp_class, exp_outcome, exp_scope):
    decoded = decode_tool_failure(403, {"status": "denied", "reason": reason})
    assert isinstance(decoded, DecodedFailure)
    assert decoded.failure_class == exp_class
    assert decoded.outcome == exp_outcome
    assert decoded.terminal_scope == exp_scope
    assert decoded.remediation  # non-empty guidance


def test_decode_unmapped_reason_is_unknown():
    decoded = decode_tool_failure(403, {"status": "denied", "reason": "brand_new: x"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value
    assert decoded.outcome == Outcome.ERROR.value


def test_decode_missing_reason_is_unknown():
    decoded = decode_tool_failure(403, {"status": "denied"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value


# Error branch — body failure_class wins


def test_decode_prefers_body_failure_class_over_reason():
    decoded = decode_tool_failure(503, {
        "status": "error", "failure_class": "s1_unavailable",
        "reason": "workspace_boundary_violation: x",
    })
    assert decoded.failure_class == FailureClass.S1_UNAVAILABLE.value
    assert decoded.terminal_scope == TerminalScope.NONE.value  # transient


def test_decode_maps_known_hub_token_not_in_enum():
    # edit_invalid is a Hub token without an exact enum home -> mapped, NOT UNKNOWN.
    decoded = decode_tool_failure(422, {"status": "error", "failure_class": "edit_invalid"})
    assert decoded.failure_class == FailureClass.PATH_VALIDATION_ERROR.value
    assert decoded.outcome == Outcome.ERROR.value
    assert decoded.terminal_scope == TerminalScope.CALL.value


def test_decode_unknown_body_failure_class_is_unknown():
    decoded = decode_tool_failure(500, {"status": "error", "failure_class": "totally_new"})
    assert decoded.failure_class == FailureClass.UNKNOWN.value


def test_decode_unknown_failure_class_on_denied_wire_is_unknown():
    """Drift safety net: the denied wire now carries
    failure_class, so an unknown value there (a contract/enum drift slipping past
    the membership guard) routes to UNKNOWN -- a known field with an unknown
    value is a compatibility alarm, not a silent fall-back to reason."""
    decoded = decode_tool_failure(
        403,
        {"status": "denied", "failure_class": "totally_new", "reason": "file_not_found"},
    )
    assert decoded.failure_class == FailureClass.UNKNOWN.value


def test_decode_empty_body_is_unknown():
    assert decode_tool_failure(500, {}).failure_class == FailureClass.UNKNOWN.value


def test_decode_non_dict_body_is_unknown():
    # Robustness: a non-JSON body must not throw.
    assert decode_tool_failure(500, None).failure_class == FailureClass.UNKNOWN.value


# Outcome / scope are always the canonical projection of the class


def test_decoded_outcome_and_scope_are_canonical():
    decoded = decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    assert decoded.outcome == canonical_outcome(decoded.failure_class)
    assert decoded.terminal_scope == canonical_terminal_scope(decoded.failure_class)


# Decode is pure; audit is a separate side-effect


def test_decode_is_pure_no_logging(caplog):
    with caplog.at_level(logging.DEBUG):
        decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    assert caplog.text == ""


def test_audit_fires_on_denial(caplog):
    decoded = decode_tool_failure(403, {"reason": "workspace_boundary_violation: x"})
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-1", tool_name="access_read")
    assert "pre_epoptis_audit" in caplog.text


def test_audit_fires_on_task_terminal(caplog):
    decoded = decode_tool_failure(403, {"reason": "workspace_root_invalid: x"})
    assert decoded.terminal_scope == TerminalScope.TASK.value
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-2", tool_name="access_read")
    assert "pre_epoptis_audit" in caplog.text


def test_audit_silent_on_plain_call_error(caplog):
    decoded = decode_tool_failure(404, {"reason": "file_not_found"})  # error, call
    with caplog.at_level(logging.WARNING):
        maybe_emit_pre_epoptis_audit(decoded, trace_ref="tc-3", tool_name="access_read")
    assert "pre_epoptis_audit" not in caplog.text


# Governed reason_map override


def test_override_maps_new_reason():
    """A governed override maps an S1 reason the code base does not know."""
    decoded = decode_tool_failure(
        403, {"reason": "path_escapes_root: x"},
        reason_map_override={"path_escapes_root": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value},
    )
    assert decoded.failure_class == FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value
    assert decoded.outcome == Outcome.DENIED.value


def test_override_wins_on_conflict():
    """Override takes precedence over the code-level base mapping."""
    decoded = decode_tool_failure(
        403, {"reason": "invalid_path: x"},
        reason_map_override={"invalid_path": FailureClass.NOT_A_DIRECTORY.value},
    )
    assert decoded.failure_class == FailureClass.NOT_A_DIRECTORY.value


def test_override_invalid_target_is_unknown():
    """A governed override pointing outside the closed taxonomy is a
    compatibility alarm, not a silent taxonomy widening."""
    decoded = decode_tool_failure(
        403, {"reason": "weird: x"},
        reason_map_override={"weird": "not_a_real_class"},
    )
    assert decoded.failure_class == FailureClass.UNKNOWN.value


def test_no_override_uses_base():
    """Empty / absent override leaves the code-level base behavior intact."""
    base = decode_tool_failure(403, {"reason": "invalid_path: x"})
    empty = decode_tool_failure(403, {"reason": "invalid_path: x"}, reason_map_override={})
    assert base.failure_class == empty.failure_class == FailureClass.INVALID_PATH.value


# Write-domain Hub tokens — pending-poll failed path


@pytest.mark.parametrize("hub_class,exp_class,exp_outcome,exp_scope", [
    # coarse Hub bucket + sync grab-bag both home to write_failed
    ("domain", "write_failed", "error", "call"),
    ("operation_failed", "write_failed", "error", "call"),
    ("integrity", "write_integrity_error", "error", "call"),
    # already valid members -> verbatim
    ("ownership_violation", "ownership_violation", "rejected", "task"),
    ("s1_unavailable", "s1_unavailable", "error", "none"),
])
def test_decode_write_domain_hub_tokens(hub_class, exp_class, exp_outcome, exp_scope):
    decoded = decode_tool_failure(200, {"failure_class": hub_class, "reason": "x"})
    assert decoded.failure_class == exp_class
    assert decoded.outcome == exp_outcome
    assert decoded.terminal_scope == exp_scope


@pytest.mark.parametrize("reason,exp_class", [
    ("path_validation_error", FailureClass.PATH_VALIDATION_ERROR.value),
    ("is_directory", FailureClass.IS_DIRECTORY.value),
    ("not_a_directory", FailureClass.NOT_A_DIRECTORY.value),
])
def test_decode_sync_write_denied_reasons(reason, exp_class):
    """Sync auto-write races surface as denied + a reason-only body; the
    code-level reason_map now types them instead of collapsing to UNKNOWN."""
    decoded = decode_tool_failure(403, {"status": "denied", "reason": reason})
    assert decoded.failure_class == exp_class
    assert decoded.outcome == Outcome.ERROR.value
    assert decoded.terminal_scope == TerminalScope.CALL.value


# decoded_from_class — body-less path parity


@pytest.mark.parametrize("fc", [
    FailureClass.UNKNOWN_TOOL.value,
    FailureClass.TOOL_TIMEOUT.value,
    FailureClass.INVALID_JSON.value,
    FailureClass.S1_UNAVAILABLE.value,
    FailureClass.UNKNOWN.value,
])
def test_decoded_from_class_projects_canonically(fc):
    d = decoded_from_class(fc)
    assert d.failure_class == fc
    assert d.outcome == canonical_outcome(fc)
    assert d.terminal_scope == canonical_terminal_scope(fc)


def test_decoded_from_class_unknown_class_is_unknown():
    d = decoded_from_class("not_a_real_class")
    assert d.failure_class == FailureClass.UNKNOWN.value


def test_decoded_from_class_parity_with_wire():
    """A body-less code path and a wire path yield identical typing for the
    same class (single SSOT)."""
    wire = decode_tool_failure(503, {"failure_class": "s1_unavailable"})
    codeside = decoded_from_class(FailureClass.S1_UNAVAILABLE.value)
    assert (wire.failure_class, wire.outcome, wire.terminal_scope) == \
           (codeside.failure_class, codeside.outcome, codeside.terminal_scope)


# HTTP 422 -- request-model validation -> invalid_tool_args


def test_decode_422_with_detail_is_invalid_tool_args():
    body = {"detail": [
        {"loc": ["body", "start"], "msg": "Field required"},
        {"loc": ["body", "end"], "msg": "Field required"},
    ]}
    decoded = decode_tool_failure(422, body, None)
    assert decoded.failure_class == FailureClass.INVALID_TOOL_ARGS.value
    assert decoded.outcome == Outcome.ERROR.value
    assert decoded.terminal_scope == TerminalScope.CALL.value
    # The offending fields are the path-contextual message (detail);
    # remediation is the canonical INVALID_TOOL_ARGS guidance.
    assert "start" in decoded.detail
    assert "end" in decoded.detail
    assert decoded.remediation == canonical_remediation(FailureClass.INVALID_TOOL_ARGS.value)


def test_decode_422_without_detail_falls_back_generic():
    decoded = decode_tool_failure(422, {}, None)
    assert decoded.failure_class == FailureClass.INVALID_TOOL_ARGS.value
    assert decoded.remediation == canonical_remediation(FailureClass.INVALID_TOOL_ARGS.value)
    assert decoded.detail  # generic event message


def test_decode_422_never_unknown_even_with_unexpected_body():
    # status discrimination wins over the body-driven UNKNOWN fallback
    decoded = decode_tool_failure(422, {"unexpected": "shape"}, None)
    assert decoded.failure_class == FailureClass.INVALID_TOOL_ARGS.value


def test_decode_non_422_unaffected_by_422_branch():
    # a body-carried failure_class still wins on non-422 statuses
    decoded = decode_tool_failure(403, {"failure_class": "file_not_found"}, None)
    assert decoded.failure_class == FailureClass.FILE_NOT_FOUND.value


def test_decode_422_with_explicit_failure_class_is_not_overridden():
    # A 422 that carries a typed body failure_class is decoded by that class,
    # NOT blanket-reclassified to invalid_tool_args (precedence guard).
    decoded = decode_tool_failure(422, {"failure_class": "file_not_found"}, None)
    assert decoded.failure_class == FailureClass.FILE_NOT_FOUND.value


# Classification / failure_class structural separation


def test_classification_prefers_wire_issue_code_when_present():
    """The fallback chain's most-precise branch: a (consumer-gated) structured
    issue.code on the wire becomes the classification, while failure_class (the
    budget key) stays the raw class. This is the divergence that lets a future
    dot-namespaced issue.code enrich display without moving the budget key."""
    body = {
        "failure_class": "file_not_found",
        "issue": {"code": "file.not_found", "class": "not_found"},
    }
    decoded = decode_tool_failure(403, body, None)
    assert decoded.failure_class == FailureClass.FILE_NOT_FOUND.value  # budget key
    assert decoded.classification == "file.not_found"                  # display


def test_classification_falls_back_to_failure_class_without_issue_code():
    """No issue.code on the wire (today's flattened body) -> classification ==
    failure_class. The two fields coincide until issue.code surfacing is on."""
    decoded = decode_tool_failure(403, {"failure_class": "file_not_found"}, None)
    assert decoded.failure_class == FailureClass.FILE_NOT_FOUND.value
    assert decoded.classification == FailureClass.FILE_NOT_FOUND.value


def test_classification_denied_reason_path_equals_resolved_class():
    """Denied branch mapped via reason prefix: classification == the resolved
    failure_class (no issue.code present)."""
    decoded = decode_tool_failure(403, {"status": "denied", "reason": "file_not_found"})
    assert decoded.failure_class == FailureClass.FILE_NOT_FOUND.value
    assert decoded.classification == FailureClass.FILE_NOT_FOUND.value


def test_classification_422_is_invalid_tool_args():
    """422 path: no wire issue.code/reason, so classification == the resolved
    invalid_tool_args (never the bare UNKNOWN sentinel)."""
    decoded = decode_tool_failure(422, {"detail": [{"loc": ["body", "x"], "msg": "required"}]}, None)
    assert decoded.failure_class == FailureClass.INVALID_TOOL_ARGS.value
    assert decoded.classification == FailureClass.INVALID_TOOL_ARGS.value


def test_classification_bodyless_decoded_from_class_equals_class():
    decoded = decoded_from_class(FailureClass.S1_UNAVAILABLE.value)
    assert decoded.failure_class == FailureClass.S1_UNAVAILABLE.value
    assert decoded.classification == FailureClass.S1_UNAVAILABLE.value


@pytest.mark.parametrize("reason,expected_class", [
    # Classes that carry a worker_policy.yaml loop budget: decode must keep
    # yielding the exact budget key so loop_control charges the right counter.
    ("session_request_recently_denied", "session_recently_denied"),
    ("not_a_file", "not_a_file"),
    ("path_not_found", "path_not_found"),
])
def test_ap2_budget_entries_failure_class_unmoved_by_classification(reason, expected_class):
    """Regression: adding classification must not move the raw failure_class that
    loop_control budget-keys on. The cooldown/target classes still decode to
    their exact budget key; classification rides alongside, never replaces it."""
    decoded = decode_tool_failure(403, {"status": "denied", "reason": reason})
    assert decoded.failure_class == expected_class   # the budget key (loop_control)
    assert decoded.classification == expected_class  # display == class (no issue.code yet)


# decode_poll_failure -- terminal approval-poll status/outcome -> class.
# One helper both pollers delegate to; owns meaning, never poll mechanics.


def test_poll_expired_is_approval_timeout():
    """Row 1 + precedence: outcome==expired wins over any status (here 200) and
    types as approval_timeout, task-terminal -- the write-poller bug fix (was
    UNKNOWN) and the class the read poller already used."""
    decoded = decode_poll_failure(
        status_code=200, body=None, poll_outcome="expired", reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.APPROVAL_TIMEOUT.value
    assert decoded.outcome == Outcome.ERROR.value
    assert decoded.terminal_scope == TerminalScope.TASK.value


def test_poll_expired_precedence_over_403():
    """expired is evaluated before the status ladder: a 403 carrying an expired
    outcome is still approval_timeout, not ownership_violation."""
    decoded = decode_poll_failure(
        status_code=403, body=None, poll_outcome="expired", reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.APPROVAL_TIMEOUT.value


def test_poll_403_is_ownership_violation():
    """Row 2: HTTP 403 -> ownership_violation, task-terminal (reject family)."""
    decoded = decode_poll_failure(
        status_code=403, body=None, poll_outcome=None, reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.OWNERSHIP_VIOLATION.value
    assert decoded.terminal_scope == TerminalScope.TASK.value


def test_poll_403_ignores_body_detail():
    """Row 2 guard: a 403 body carrying a foreign failure_class must NOT leak
    into the result -- the class is forced to ownership_violation regardless."""
    decoded = decode_poll_failure(
        status_code=403,
        body={"failure_class": "file_not_found", "reason": "some/foreign/path"},
        poll_outcome=None,
        reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.OWNERSHIP_VIOLATION.value


def test_poll_409_with_body_class_delegates():
    """Row 3: a 409 that ships a decodable failure_class is decoded by it
    (delegation to the wire funnel), not fail-closed."""
    decoded = decode_poll_failure(
        status_code=409,
        body={"failure_class": "write_integrity_error"},
        poll_outcome=None,
        reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.WRITE_INTEGRITY_ERROR.value


def test_poll_409_without_evidence_is_unknown():
    """Row 4: a 409 with no usable failure evidence fails closed to UNKNOWN --
    the taxonomy has no dedicated race-lost member."""
    decoded = decode_poll_failure(
        status_code=409, body={}, poll_outcome=None, reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.UNKNOWN.value
    # None body is equally evidence-free.
    assert decode_poll_failure(
        status_code=409, body=None, poll_outcome=None, reason_map_override=None,
    ).failure_class == FailureClass.UNKNOWN.value


def test_poll_422_delegates_to_invalid_tool_args():
    """Row 5: HTTP 422 delegates to the funnel, projecting request-model
    validation to invalid_tool_args."""
    decoded = decode_poll_failure(
        status_code=422,
        body={"detail": [{"loc": ["body", "path"], "msg": "Field required"}]},
        poll_outcome=None,
        reason_map_override=None,
    )
    assert decoded.failure_class == FailureClass.INVALID_TOOL_ARGS.value


def test_poll_5xx_is_s1_unavailable():
    """Row 6: a 5xx the poller has already ruled terminal -> s1_unavailable
    (transient class)."""
    for code in (500, 503):
        decoded = decode_poll_failure(
            status_code=code, body=None, poll_outcome=None, reason_map_override=None,
        )
        assert decoded.failure_class == FailureClass.S1_UNAVAILABLE.value


def test_poll_other_status_is_unknown():
    """Row 7: any other unexpected terminal status -> UNKNOWN (fail-closed)."""
    for code in (401, 405, 418):
        decoded = decode_poll_failure(
            status_code=code, body=None, poll_outcome=None, reason_map_override=None,
        )
        assert decoded.failure_class == FailureClass.UNKNOWN.value


def test_poll_422_override_flows_through():
    """reason_map_override reaches the delegated funnel unchanged (409 body path
    is the override-bearing route; here a 409 denied-style body)."""
    decoded = decode_poll_failure(
        status_code=409,
        body={"failure_class": "s1_unavailable"},
        poll_outcome=None,
        reason_map_override={"ignored": "x"},
    )
    assert decoded.failure_class == FailureClass.S1_UNAVAILABLE.value
