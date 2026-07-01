# ---
# Header_Standard: "V1.4"
# Title: "Tool-Failure Contract Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.ToolFailureContract"
# FilePath: "Gepetto/EC/contracts/tests/test_tool_failure_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Behaviour of the denied-reason map helpers (reason_key,
#   failure_class_for_denied_reason): prefix normalization, mapped lookup,
#   and unmapped/identity -> None. The former membership-bridge test retired
#   (map values are FailureClass members by construction).
# DocID: "bl076-tool-failure-contract-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.ToolFailureContract"
# DependsOn:
#   - "pip:pytest"
# ---

"""Contract tests: denied-reason map helpers (BL-076) + canonical remediation projection (BL-026)."""

from __future__ import annotations

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_remediation,
    canonical_terminal_scope,
    failure_class_for_denied_reason,
    issue_code_and_class,
    reason_key,
)


# --- Reason normalization ---


def test_reason_key_strips_prefix_and_handles_none() -> None:
    assert reason_key("workspace_boundary_violation: /etc/passwd") == (
        "workspace_boundary_violation"
    )
    assert reason_key("file_not_found") == "file_not_found"
    assert reason_key(None) == ""
    assert reason_key("") == ""


# --- failure_class_for_denied_reason: mapped -> value, else None ---


def test_failure_class_for_mapped_reason() -> None:
    assert failure_class_for_denied_reason("file_not_found") == (
        FailureClass.FILE_NOT_FOUND.value
    )
    assert failure_class_for_denied_reason("outside_client_root") == (
        FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value
    )
    # Prefixed reason normalizes before lookup.
    assert failure_class_for_denied_reason(
        "workspace_boundary_violation: detail"
    ) == FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value


def test_failure_class_for_unmapped_reason_is_none() -> None:
    # A denied reason that is conceptually unmappable.
    assert failure_class_for_denied_reason("unknown_action") is None
    # identity/Gate-0a reasons are owned by BL-062, not classified here.
    assert failure_class_for_denied_reason("unknown_client") is None
    assert failure_class_for_denied_reason(None) is None


def test_failure_class_for_ap2_new_reasons() -> None:
    """AP-2: the three newly-mapped denied reasons resolve to their new
    FailureClass members instead of None. Note the reason token
    'session_request_recently_denied' maps to the shorter class value
    'session_recently_denied' (reason token != class value, as with
    workspace_root_invalid -> client_root_unverifiable)."""
    assert failure_class_for_denied_reason("not_a_file") == (
        FailureClass.NOT_A_FILE.value
    )
    assert failure_class_for_denied_reason("path_not_found") == (
        FailureClass.PATH_NOT_FOUND.value
    )
    assert failure_class_for_denied_reason("session_request_recently_denied") == (
        FailureClass.SESSION_RECENTLY_DENIED.value
    )


# --- Canonical remediation projection (BL-026) ---


# --- Issue-code taxonomy (BL-083 AP-4 Block B) ---


def test_issue_code_and_class_pins_rulings() -> None:
    """The dot-namespaced issue.code + coarse issue.class per the AP-4 rulings."""
    assert issue_code_and_class("operator_rejected") == ("approval.rejected", "approval")
    assert issue_code_and_class("session_recently_denied") == ("session.recently_denied", "session")
    assert issue_code_and_class("file_not_found") == ("file.not_found", "not_found")
    assert issue_code_and_class("not_a_file") == ("path.not_file", "target")
    assert issue_code_and_class("path_not_found") == ("path.not_found", "not_found")
    assert issue_code_and_class("approval_timeout") == ("approval.timeout", "approval")
    # Router-local edit-write classes (outside the enum) -- explicit, not fallback.
    assert issue_code_and_class("edit_invalid") == ("file.edit_invalid", "write")
    assert issue_code_and_class("edit_validation_failed") == ("file.edit_validation_failed", "write")
    # ConfirmationHub domain/integrity leak values -- explicit write-family.
    assert issue_code_and_class("domain") == ("file.write_failed", "write")
    assert issue_code_and_class("integrity") == ("file.write_integrity", "write")


def test_issue_code_and_class_fallback_is_system_namespaced() -> None:
    """Unmapped router values (and anything else) fall open to a stable
    ('system.<token>', 'system') -- never empty. operation_failed and the
    unmapped _FC_ router constants land here by design (AP-4 rulings)."""
    assert issue_code_and_class("operation_failed") == ("system.operation_failed", "system")
    assert issue_code_and_class("action_param_mismatch") == ("system.action_param_mismatch", "system")
    assert issue_code_and_class("access_decision_error") == ("system.access_decision_error", "system")
    assert issue_code_and_class("unexpected_pending_on_read") == ("system.unexpected_pending_on_read", "system")
    assert issue_code_and_class("totally_unknown_xyz") == ("system.totally_unknown_xyz", "system")


def test_issue_code_and_class_total_over_enum() -> None:
    """Every FailureClass member resolves to a non-empty dot-namespaced code and
    a non-empty class -- the projection is total (explicit map or fallback)."""
    for fc in FailureClass:
        code, klass = issue_code_and_class(fc.value)
        assert code and "." in code, f"bad code for {fc.value}: {code!r}"
        assert klass, f"empty class for {fc.value}"


def test_canonical_remediation_total_over_taxonomy() -> None:
    """Every FailureClass member resolves to a non-empty ASCII remediation: the
    projection is total over the closed taxonomy, so no class can surface to the
    model without guidance, and both render paths (reject + wire-decode) source
    it (asserted in test_result_envelope / test_tool_decode)."""
    for fc in FailureClass:
        text = canonical_remediation(fc.value)
        assert text, f"no remediation for {fc.value}"
        assert text.isascii(), f"non-ASCII remediation for {fc.value}"


def test_canonical_remediation_unknown_fallback() -> None:
    """An unmapped class string falls back to the UNKNOWN guidance (fail-closed,
    never empty) -- matches the decode layer's UNKNOWN resolution."""
    assert canonical_remediation("not_a_real_class") == (
        canonical_remediation(FailureClass.UNKNOWN.value)
    )


# Heuristic guards (advisory, not proving): keyword scans that catch the
# bug-class that split the old maps -- prose whose retry/path-fix wording
# contradicts the structural projection. Phrase-based, not bare "retry", so
# anti-retry negations ("retrying will not fix") do not false-positive.
_RETRY_DIRECTIVE_PHRASES = (
    "then retry", "and retry", "retry with", "retry once",
    "may succeed on retry", "submit a new request", "new request",
    "try again", "re-issue", "reissue", "resubmit", "re-submit",
)
_PATH_FIX_PHRASES = (
    "valid path", "path inside", "correct the path", "fix the path",
    "well-formed path",
)


def test_task_terminal_remediation_has_no_retry_directive() -> None:
    """A task-terminal failure must not tell the model to retry or submit a new
    request -- the exact drift (terminal scope vs. retry wording) that produced
    the client_root_unverifiable contradiction."""
    for fc in FailureClass:
        if canonical_terminal_scope(fc.value) != TerminalScope.TASK.value:
            continue
        text = canonical_remediation(fc.value).lower()
        for phrase in _RETRY_DIRECTIVE_PHRASES:
            assert phrase not in text, (
                f"{fc.value} remediation directs a retry: {phrase!r}"
            )


def test_reject_family_remediation_has_no_path_fix_directive() -> None:
    """Reject-family failures are governance/root/session refusals, not path
    errors -- the remediation must not nudge the model to fix the path and
    confabulate a path explanation."""
    for fc in FailureClass:
        if canonical_outcome(fc.value) != Outcome.REJECTED.value:
            continue
        text = canonical_remediation(fc.value).lower()
        for phrase in _PATH_FIX_PHRASES:
            assert phrase not in text, (
                f"{fc.value} remediation nudges a path fix: {phrase!r}"
            )
