"""MCP failure bodies follow the declared per-projection emission policy."""

from __future__ import annotations

import dataclasses

import pytest

from os_organism.EC.contracts import tool_failure_contract as tfc
from os_organism.EC.contracts.tool_failure_contract import (
    D7_NONCOMPLIANT_CLASSES,
    MCP_PROJECTION,
    FailureClass,
    canonical_remediation,
    failure_emission_policy,
    issue_code_and_class,
)
from os_organism.EC.file_service.adapters.mcp_adapter import MCPAdapter

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("s1.mcp_projection.oracle.refusal"),
]


class _Body:
    """Minimal stand-in for the adapter instance the seam needs."""

    _include_audit = False
    _apply_failure_policy = MCPAdapter._apply_failure_policy


def _apply(body: dict, issue=None) -> dict:
    return _Body()._apply_failure_policy(body, issue)


# --- the two acceptance cases + post-AP-3 per-class layers -------------------
#
# Post-AP-3 no class is quarantined; every class carries both layers.
#
# not_found_body_now_carries_remediation_too: was the option-C showcase:
# file_not_found said "list the directory before reading", so MCP carried the
# machine layer only. BL-123 AP-3 rewrote the string to correct this call's own
# path argument, the quarantine emptied, and the prose layer switched on here
# with no render-path edit. The AP-3/R3b root-discovery cue ("workspace root")
# is the reason this rewrite exists.
#
# formerly_quarantined_class_carries_remediation_on_mcp: was quarantined for
# "Re-read the file..."; AP-3 rewrote it to rebuild the call against current
# content, which corrects THIS call.
#
# clean_class_carries_remediation_on_mcp: INVALID_TOOL_ARGS is D7-compliant.
#
# path_not_found_now_gets_its_specific_remediation: the AP-6 T2 addition, end
# to end: no longer the UNKNOWN sentinel.


@pytest.mark.parametrize(
    ("fc", "body_in", "issue_code", "check_issue_fn", "not_d7", "remediation_cue", "not_unknown"),
    [
        (FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
         {"status": "denied", "reason": "outside_client_root"},
         "path.outside_workspace", True, False, None, False),
        (FailureClass.FILE_NOT_FOUND.value,
         {"status": "error", "reason": "file_not_found: x.py"},
         "file.not_found", False, True, "workspace root", False),
        (FailureClass.WRITE_INTEGRITY_ERROR.value,
         {"status": "error"},
         "file.write_integrity", False, False, None, False),
        (FailureClass.INVALID_TOOL_ARGS.value,
         {"status": "error"},
         "system.invalid_tool_args", False, False, None, False),
        (FailureClass.PATH_NOT_FOUND.value,
         {"status": "error"},
         "path.not_found", False, False, None, True),
    ],
    ids=[
        "denied_body_carries_class_code_and_remediation",
        "not_found_body_now_carries_remediation_too",
        "formerly_quarantined_class_carries_remediation_on_mcp",
        "clean_class_carries_remediation_on_mcp",
        "path_not_found_now_gets_its_specific_remediation",
    ],
)
@pytest.mark.os_organism_proof("cross.failure_vocabulary.oracle.file_service")
def test_denied_body_carries_class_code_and_remediation(
    fc, body_in, issue_code, check_issue_fn, not_d7, remediation_cue, not_unknown,
) -> None:
    if not_d7:
        assert fc not in D7_NONCOMPLIANT_CLASSES
    body = _apply({**body_in, "failure_class": fc})

    assert body["failure_class"] == fc                       # raw, untouched
    if "reason" in body_in:
        assert body["reason"] == body_in["reason"]           # diagnostic, untouched
    assert body["issue_code"] == issue_code
    if check_issue_fn:
        assert issue_code_and_class(fc)[0] == issue_code
    assert body["remediation"] == canonical_remediation(fc)
    if remediation_cue is not None:
        assert remediation_cue in body["remediation"]
    if not_unknown:
        assert body["remediation"] != canonical_remediation(FailureClass.UNKNOWN.value)


@pytest.mark.os_organism_proof("cross.tool_failure_surface.non_vacuity")
def test_mcp_emits_remediation_for_every_class() -> None:
    # Was 7 suppressed / 20 emitted. AP-3 (D6) rewrote all seven, so MCP now
    # carries prose for the full taxonomy.
    emitted, suppressed = [], []
    for fc in FailureClass:
        body = _apply({"status": "error", "failure_class": fc.value})
        (emitted if "remediation" in body else suppressed).append(fc.value)
        # Every class keeps the machine layer regardless.
        assert body["failure_class"] == fc.value
        assert body["issue_code"]
        # The machine layer is total.
        assert "." in body["issue_code"], fc.value
        if fc.value not in D7_NONCOMPLIANT_CLASSES:
            assert body["remediation"], fc.value
    assert set(suppressed) == set(D7_NONCOMPLIANT_CLASSES) == set()
    # 28 after BL-165 WO-3-D1 (+capability_not_granted); 27 after WO-3-E1
    # retired the limits-service transient (no producer: the gate's Permit
    # carries the limits).
    assert len(suppressed) == 0 and len(emitted) == 27


def test_no_off_call_prose_reaches_the_mcp_wire() -> None:
    """The point of option C: the phrases that failed the D7 audit must not
    appear in any MCP failure body."""
    off_call = (
        "another tool", "directory tool", "file tool", "available tools",
        "a tool that", "use one of", "list the directory", "re-read",
        "read the file", "verify the target", "before reading",
    )
    for fc in FailureClass:
        body = _apply({"status": "error", "failure_class": fc.value})
        text = body.get("remediation", "").lower()
        for phrase in off_call:
            assert phrase not in text, f"{fc.value}: {phrase!r} reached the MCP wire"


# --- what must NOT change ---------------------------------------------------


@pytest.mark.os_organism_proof("cross.failure_vocabulary.non_vacuity")
def test_success_body_is_untouched() -> None:
    body = _apply({"status": "success", "content": "hello"})
    assert body == {"status": "success", "content": "hello"}
    assert "issue_code" not in body and "remediation" not in body


def test_body_without_a_failure_class_gains_nothing() -> None:
    """A denied body with no class (identity/Gate-0a) must not be invented one."""
    body = _apply({"status": "denied", "reason": "unknown_client"})
    assert "issue_code" not in body
    assert "remediation" not in body


def test_raw_failure_class_and_reason_are_never_rewritten() -> None:
    for fc in FailureClass:
        original = {"status": "error", "failure_class": fc.value, "reason": "raw detail"}
        body = _apply(dict(original))
        assert body["failure_class"] == original["failure_class"]
        assert body["reason"] == original["reason"]


def test_wire_issue_code_is_reused_not_recomputed() -> None:
    """When the M2 wire renderer already built an Issue, its code is used --
    one taxonomy projection, not two that could disagree."""
    issue = dataclasses.make_dataclass("I", ["code"])(code="file.not_found")
    body = _apply({"status": "error", "failure_class": "file_not_found"}, issue)
    assert body["issue_code"] == "file.not_found"


# --- policy-driven, not policy-shaped ---------------------------------------


def test_flipping_the_mcp_policy_stops_emission(monkeypatch) -> None:
    fc = FailureClass.PATH_NOT_FOUND.value  # D7-compliant, so normally emitted
    assert "remediation" in _apply({"status": "error", "failure_class": fc})

    off = dataclasses.replace(
        failure_emission_policy(MCP_PROJECTION),
        emit_issue_code=False,
        emit_remediation=False,
    )
    monkeypatch.setitem(tfc._FAILURE_EMISSION_POLICY, MCP_PROJECTION, off)

    body = _apply({"status": "error", "failure_class": fc})
    assert "issue_code" not in body
    assert "remediation" not in body
    # The coarse class survives regardless -- it is the control-flow key.
    assert body["failure_class"] == fc


def test_flipping_only_the_code_switch_keeps_remediation(monkeypatch) -> None:
    fc = FailureClass.PATH_NOT_FOUND.value
    off = dataclasses.replace(
        failure_emission_policy(MCP_PROJECTION), emit_issue_code=False
    )
    monkeypatch.setitem(tfc._FAILURE_EMISSION_POLICY, MCP_PROJECTION, off)

    body = _apply({"status": "error", "failure_class": fc})
    assert "issue_code" not in body
    assert body["remediation"] == canonical_remediation(fc)


def test_the_suppression_list_still_drives_emission(monkeypatch) -> None:
    """The coupling that makes rewording cheap, exercised from the live state.

    The list is empty since AP-3, so the old direction (drop a class -> prose
    appears) has nothing to drop. Driving it the other way proves the same
    thing and is the direction a future quarantine would actually use: the
    render path reads the declaration, it does not merely agree with it.
    """
    fc = FailureClass.FILE_NOT_FOUND.value
    assert _apply({"status": "error", "failure_class": fc})["remediation"] == (
        canonical_remediation(fc)
    )

    suppressed = dataclasses.replace(
        failure_emission_policy(MCP_PROJECTION),
        remediation_suppressed_classes=frozenset({fc}),
    )
    monkeypatch.setitem(tfc._FAILURE_EMISSION_POLICY, MCP_PROJECTION, suppressed)

    body = _apply({"status": "error", "failure_class": fc})
    assert "remediation" not in body
    # The machine layer is never what suppression withholds.
    assert body["failure_class"] == fc and body["issue_code"] == "file.not_found"
