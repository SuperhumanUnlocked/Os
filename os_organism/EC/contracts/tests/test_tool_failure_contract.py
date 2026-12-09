"""Contract tests: denied-reason map helpers + canonical remediation projection."""

from __future__ import annotations

import pytest

from os_organism.EC.contracts.tool_failure_contract import (
    _ISSUE_TAXONOMY,
    _REMEDIATION,
    D7_NONCOMPLIANT_CLASSES,
    D7_REMEDIATION_CONSTRAINT,
    FAILURE_PROJECTIONS,
    MCP_PROJECTION,
    WORKER_PROJECTION,
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_remediation,
    canonical_terminal_scope,
    failure_class_for_denied_reason,
    failure_emission_policy,
    issue_code_and_class,
    issue_code_for,
    reason_key,
    remediation_for,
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

# A prefixed reason normalizes before lookup. identity/Gate-0a reasons are owned
# by BL-062, not classified here. A reason token may differ from its class value
# ('session_request_recently_denied' -> 'session_recently_denied').
_DENIED_REASON_CLASSES = [
    ("file_not_found", FailureClass.FILE_NOT_FOUND.value),
    ("outside_client_root", FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value),
    ("workspace_boundary_violation: detail", FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value),
    ("not_a_file", FailureClass.NOT_A_FILE.value),
    ("path_not_found", FailureClass.PATH_NOT_FOUND.value),
    ("session_request_recently_denied", FailureClass.SESSION_RECENTLY_DENIED.value),
    ("unknown_action", None),
    ("unknown_client", None),
    (None, None),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("reason", "expected"), _DENIED_REASON_CLASSES)
def test_failure_class_for_denied_reason(reason, expected) -> None:
    assert failure_class_for_denied_reason(reason) == expected


# --- Canonical remediation projection ---


# --- Issue-code taxonomy ---


@pytest.mark.os_organism_proof("cross.failure_vocabulary.oracle.contracts")
def test_issue_code_and_class_pins_rulings() -> None:
    """The dot-namespaced issue.code + coarse issue.class per the rulings."""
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
    unmapped _FC_ router constants land here by design."""
    assert issue_code_and_class("operation_failed") == ("system.operation_failed", "system")
    assert issue_code_and_class("action_param_mismatch") == ("system.action_param_mismatch", "system")
    assert issue_code_and_class("unexpected_pending_on_read") == ("system.unexpected_pending_on_read", "system")
    assert issue_code_and_class("totally_unknown_xyz") == ("system.totally_unknown_xyz", "system")


@pytest.mark.os_organism_proof("cross.failure_vocabulary.wiring.contracts")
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


def test_every_failure_class_has_a_specific_remediation() -> None:
    """AP-6 acceptance: the UNKNOWN sentinel is unreachable for a KNOWN class.

    Before AP-6, path_not_found / not_a_file / session_recently_denied were
    absent from the map and silently served the UNKNOWN text -- three real
    causes wearing a "something unexpected happened" label.
    """
    sentinel = _REMEDIATION[FailureClass.UNKNOWN.value]
    for fc in FailureClass:
        assert fc.value in _REMEDIATION, f"{fc.value}: no specific remediation"
        if fc is not FailureClass.UNKNOWN:
            assert canonical_remediation(fc.value) != sentinel, (
                f"{fc.value} serves the UNKNOWN sentinel text"
            )


# --- D7 constraint: never name another tool, never request a follow-up call --
#
# Phrases that point the model AWAY from correcting this call. "the tool
# arguments" / "the tool call" are deliberately absent: they refer to THIS
# call and are compliant.
_D7_OFF_CALL_PHRASES = (
    "another tool", "directory tool", "file tool", "available tools",
    "a tool that", "use one of",
    "list the directory", "re-read", "reread", "read the file",
    "verify the target", "before reading",
)

# The quarantine, now EMPTY: AP-6 listed seven pre-existing violations rather
# than reword them under time pressure; BL-123 AP-3 rewrote all seven, so every
# string in the taxonomy now satisfies D7 and the two ratchets below cover the
# whole set with no exemptions left.
#
# The list lives in the CONTRACT, not here: per the PL addendum (option C) it
# is also the MCP no-remediation list, so it drives behaviour and cannot be a
# test-local opinion. The ratchet below holds its two meanings together.
_D7_KNOWN_VIOLATIONS = D7_NONCOMPLIANT_CLASSES


def test_d7_quarantine_is_empty_and_shrink_only() -> None:
    """D6 ratchet: the quarantine may lose members, never gain them.

    It is empty as of AP-3. Pinning the value (not just "is a subset") is what
    makes a re-added exemption a test failure rather than a quiet regression:
    a future string that needs quarantining is a contract decision, not an
    edit someone can slip in beside the string it excuses.
    """
    assert D7_NONCOMPLIANT_CLASSES == frozenset()


def test_no_new_remediation_violates_d7() -> None:
    """Ratchet: any string outside the quarantine must satisfy D7."""
    for fc in FailureClass:
        if fc.value in _D7_KNOWN_VIOLATIONS:
            continue
        text = canonical_remediation(fc.value).lower()
        for phrase in _D7_OFF_CALL_PHRASES:
            assert phrase not in text, (
                f"{fc.value} violates D7 ({phrase!r}): remediation must describe "
                "only correcting this call, never another tool or a follow-up"
            )


# --- per-projection emission policy (AP-6 T1) -------------------------------


# One row per projection. The MCP suppression list IS the D7 quarantine object
# (option C): rewording a string to comply and removing it there switches its
# MCP remediation on with no other edit. issue.code is never suppressed -- option
# C withholds prose, not the machine layer; the worker keys budgets on
# failure_class and consumes no code, and its wire ships every class's string.
_EMISSION_POLICIES = [
    pytest.param(MCP_PROJECTION, True, D7_NONCOMPLIANT_CLASSES, id="mcp"),
    pytest.param(WORKER_PROJECTION, False, frozenset(), id="worker"),
]


@pytest.mark.tier_b
@pytest.mark.parametrize(("projection", "emits_issue_code", "suppressed"), _EMISSION_POLICIES)
def test_emission_follows_the_declared_policy(projection, emits_issue_code, suppressed) -> None:
    assert {row.values[0] for row in _EMISSION_POLICIES} == set(FAILURE_PROJECTIONS)
    policy = failure_emission_policy(projection)
    assert policy.projection == projection
    assert policy.emit_failure_class, "failure_class is the universal key"
    assert policy.remediation_constraint == D7_REMEDIATION_CONSTRAINT
    assert policy.note.strip()
    assert policy.emit_remediation
    assert policy.emit_issue_code is emits_issue_code
    if suppressed is D7_NONCOMPLIANT_CLASSES:
        assert policy.remediation_suppressed_classes is suppressed
    else:
        assert policy.remediation_suppressed_classes == suppressed
    for fc in FailureClass:
        expected = None if fc.value in suppressed else canonical_remediation(fc.value)
        assert remediation_for(projection, fc.value) == expected, fc.value
        code = issue_code_and_class(fc.value)[0] if emits_issue_code else None
        assert issue_code_for(projection, fc.value) == code, fc.value


def test_policy_lookup_is_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown failure projection"):
        failure_emission_policy("http")


def test_flipping_the_policy_changes_emission(monkeypatch) -> None:
    """AP-6 acceptance: emission is policy-DRIVEN, not policy-shaped.

    Flip both switches off and the helpers stop emitting -- proving the
    renderers read the declaration rather than merely agreeing with it.
    """
    import dataclasses

    from os_organism.EC.contracts import tool_failure_contract as tfc

    fc = FailureClass.PATH_NOT_FOUND.value  # D7-compliant, so normally emitted
    assert remediation_for(MCP_PROJECTION, fc) is not None
    assert issue_code_for(MCP_PROJECTION, fc) is not None

    off = dataclasses.replace(
        failure_emission_policy(MCP_PROJECTION),
        emit_issue_code=False,
        emit_remediation=False,
    )
    monkeypatch.setitem(tfc._FAILURE_EMISSION_POLICY, MCP_PROJECTION, off)

    assert remediation_for(MCP_PROJECTION, fc) is None
    assert issue_code_for(MCP_PROJECTION, fc) is None
    # The other projection is unaffected -- policies are independent.
    assert remediation_for(WORKER_PROJECTION, fc) is not None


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


# Stale-safe edit-surface reasons (BL-084 AP-1 M6)


def test_edit_surface_reasons_are_explicitly_projected() -> None:
    """Without these entries the three tokens would still resolve -- to the
    ('system.<token>', 'system') fallback, filing a stale base and a bad line
    range under 'system' and hiding both from the families consumers branch on.
    """
    assert issue_code_and_class("stale_base") == ("file.stale_base", "write")
    assert issue_code_and_class("invalid_range") == ("file.invalid_range", "input")
    assert issue_code_and_class("mixed_newlines") == ("file.mixed_newlines", "target")


def test_edit_surface_reasons_are_keyed_from_the_domain_declaration() -> None:
    """Keyed by identity, not re-typed: the token has one source."""
    from os_organism.EC.contracts.domains import fileops

    for reason in fileops.EDIT_FAILURE_REASONS:
        code, klass = issue_code_and_class(reason.name)
        assert code != f"system.{reason.name}", (
            f"{reason.name} fell through to the fallback"
        )
        assert klass != "system"


def test_every_declared_reason_has_an_explicit_taxonomy_row() -> None:
    """The general form of the assertion above, which the Move reasons need in
    a different spelling.

    `unsupported_platform` classifies to exactly what the fallback would
    produce -- a host condition no call can correct IS a system issue -- so
    "differs from the fallback" cannot be the test for it. Declared MEMBERSHIP
    can: a token nobody classified is absent from the table, whatever its value
    would have been.
    """
    from os_organism.EC.contracts.domains import fileops

    for reason in fileops.FAILURE_REASONS:
        assert reason.name in _ISSUE_TAXONOMY, (
            f"{reason.name} has no declared issue code"
        )


def test_move_reasons_have_their_own_remediation() -> None:
    """Without these the eleven tokens would serve the UNKNOWN sentinel, which
    tells a caller not to repeat the call -- the opposite of the truth for a
    destination_exists a caller fixes by choosing another name."""
    from os_organism.EC.contracts.domains import fileops

    sentinel = canonical_remediation(FailureClass.UNKNOWN.value)
    for reason in fileops.MOVE_FAILURE_REASONS:
        text = canonical_remediation(reason.name)
        assert text != sentinel, f"{reason.name} serves the sentinel"
        assert text.isascii()


def test_edit_surface_reasons_did_not_enter_the_closed_taxonomy() -> None:
    """They are tokens, not classes. A new FailureClass member would oblige
    MK's worker_policy.yaml to cover it (LoopControlState.from_policy), which
    is a governance change this contract cannot make on its own."""
    from os_organism.EC.contracts.domains import fileops

    class_values = {fc.value for fc in FailureClass}
    for reason in fileops.FAILURE_REASONS:
        assert reason.name not in class_values


# BL-165 AP-3 (OD3): the capability gate's grant refusal


def test_capability_not_granted_is_a_task_terminal_denial() -> None:
    fc = FailureClass.CAPABILITY_NOT_GRANTED.value
    assert fc == "capability_not_granted"
    assert canonical_outcome(fc) == Outcome.DENIED.value
    assert canonical_terminal_scope(fc) == TerminalScope.TASK.value
    assert "Stop and report" in canonical_remediation(fc)
    assert issue_code_and_class(fc) == ("access.capability_not_granted", "access")


@pytest.mark.parametrize("reason", ["cluster_not_granted", "cluster_not_granted: file_access/write"])
def test_cluster_not_granted_maps_to_capability_not_granted(reason) -> None:
    assert failure_class_for_denied_reason(reason) == FailureClass.CAPABILITY_NOT_GRANTED.value
