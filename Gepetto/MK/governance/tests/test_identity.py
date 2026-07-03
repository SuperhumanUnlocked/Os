# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Identity Contract Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_identity.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the BL-062 AP-1 identity/topology contract: enum surfaces,
#   the IdentityResolution coupling invariant, client_id-format /
#   binding_value / kind-consistency validators, and the atomic-create
#   invariant (accept + every reject path -> correct IdentityFailure).
# DocID: "bca6510a090000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Identity"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.MK.governance.identity``."""
from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from Gepetto.MK.governance.identity import (
    CLIENT_ID_PATTERN,
    BindingKind,
    BindingSpec,
    BindingStatus,
    ClientKind,
    IdentityFailure,
    IdentityResolution,
    LifecycleStatus,
    Outcome,
    ResolvedFrom,
    check_atomic_create_invariant,
    is_valid_binding_value,
    kind_binding_consistent,
    parse_client_kind,
    validate_client_id_format,
    validate_kind_binding_consistency,
    validate_prefix_matches_kind,
)


# ==========================================================================
# Enum surfaces — every member present with its wire value
# ==========================================================================


def test_client_kind_members():
    assert {k.value for k in ClientKind} == {"internal", "external"}


def test_binding_kind_only_active_modes():
    # Reserved signed_token / hmac must NOT be members (comment-only seam).
    assert {b.value for b in BindingKind} == {"ip_allowlist", "process_anchor"}
    assert not hasattr(BindingKind, "SIGNED_TOKEN")
    assert not hasattr(BindingKind, "HMAC")
    for reserved in ("signed_token", "hmac"):
        with pytest.raises(ValueError):
            BindingKind(reserved)


def test_identity_failure_members():
    assert {f.value for f in IdentityFailure} == {
        "UNKNOWN_CLIENT",
        "INACTIVE_CLIENT",
        "KIND_MISMATCH",
        "MISSING_BINDING",
        "BINDING_MISMATCH",
        "INVALID_CLIENT_ID_FORMAT",
        "BOOTSTRAP_PROTECTED",
    }


def test_binding_status_members():
    assert {s.value for s in BindingStatus} == {"bound", "unbound", "mismatch"}


def test_resolved_from_members():
    assert {r.value for r in ResolvedFrom} == {"header_ip", "process_env"}


def test_outcome_members():
    assert {o.value for o in Outcome} == {"resolved", "failed"}


def test_lifecycle_status_members():
    assert {s.value for s in LifecycleStatus} == {"active", "inactive"}


# ==========================================================================
# IdentityResolution — construction + coupling invariant + frozen
# ==========================================================================


def test_resolution_resolved_constructor():
    r = IdentityResolution.resolved(
        client_id="internal_2",
        client_kind=ClientKind.INTERNAL,
        binding_kind=BindingKind.IP_ALLOWLIST,
        resolved_from=ResolvedFrom.HEADER_IP,
    )
    assert r.outcome is Outcome.RESOLVED
    assert r.failure is None
    assert r.binding_status is BindingStatus.BOUND


def test_resolution_failed_constructor():
    r = IdentityResolution.failed(
        IdentityFailure.BINDING_MISMATCH,
        client_id="internal_2",
        client_kind=ClientKind.INTERNAL,
    )
    assert r.outcome is Outcome.FAILED
    assert r.failure is IdentityFailure.BINDING_MISMATCH


def test_resolution_resolved_with_failure_rejected():
    with pytest.raises(ValueError):
        IdentityResolution(
            client_id="internal_2",
            client_kind=ClientKind.INTERNAL,
            binding_kind=BindingKind.IP_ALLOWLIST,
            binding_status=BindingStatus.BOUND,
            resolved_from=ResolvedFrom.HEADER_IP,
            outcome=Outcome.RESOLVED,
            failure=IdentityFailure.UNKNOWN_CLIENT,
        )


def test_resolution_failed_without_failure_rejected():
    with pytest.raises(ValueError):
        IdentityResolution(
            client_id="internal_2",
            client_kind=None,
            binding_kind=None,
            binding_status=None,
            resolved_from=None,
            outcome=Outcome.FAILED,
            failure=None,
        )


def test_resolution_is_frozen():
    r = IdentityResolution.failed(
        IdentityFailure.UNKNOWN_CLIENT, client_id="internal_9"
    )
    with pytest.raises(FrozenInstanceError):
        r.client_id = "external_1"  # type: ignore[misc]


# ==========================================================================
# client_id format
# ==========================================================================


@pytest.mark.parametrize(
    "client_id",
    ["internal_2", "external_1", "internal_0", "internal_proart",
     "external_claude_desktop", "internal_2_a"],
)
def test_client_id_format_valid(client_id):
    assert validate_client_id_format(client_id) is None


@pytest.mark.parametrize(
    "client_id",
    [
        "Internal_2",       # uppercase prefix
        "internal-2",       # hyphen
        "worker_2",         # bad prefix
        "internal_",        # empty tail
        "internal_2 ",      # trailing space
        "external_A",       # uppercase in tail
        "internal2",        # missing underscore
        "",                 # empty
        "_internal_2",      # leading underscore
    ],
)
def test_client_id_format_invalid(client_id):
    assert (
        validate_client_id_format(client_id)
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )


def test_client_id_pattern_exported():
    assert CLIENT_ID_PATTERN == r"^(internal|external)_[a-z0-9_]+$"


# ==========================================================================
# parse_client_kind + prefix<->kind consistency
# ==========================================================================


def test_parse_client_kind():
    assert parse_client_kind("internal_2") is ClientKind.INTERNAL
    assert parse_client_kind("external_1") is ClientKind.EXTERNAL
    assert parse_client_kind("bogus") is None


def test_prefix_matches_kind_ok():
    assert validate_prefix_matches_kind("internal_2", ClientKind.INTERNAL) is None
    assert validate_prefix_matches_kind("external_1", ClientKind.EXTERNAL) is None


def test_prefix_mismatch_is_format_failure():
    # prefix != declared kind -> INVALID_CLIENT_ID_FORMAT (concept 7)
    assert (
        validate_prefix_matches_kind("internal_2", ClientKind.EXTERNAL)
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )


def test_prefix_malformed_is_format_failure():
    assert (
        validate_prefix_matches_kind("nope", ClientKind.INTERNAL)
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )


# ==========================================================================
# binding_value validation
# ==========================================================================


@pytest.mark.parametrize(
    "value",
    ["192.168.50.197", "127.0.0.1", "::1", "192.168.50.0/24",
     "2001:db8::/32", "10.0.0.0/8"],
)
def test_ip_allowlist_value_valid(value):
    # bare IP (live internal_2) and CIDR both accepted
    assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is True


@pytest.mark.parametrize(
    "value",
    [
        "not-an-ip", "", "999.1.1.1", "192.168.50.197/999", "hello",
        "256.256.256.256",
        # BL-062 AP-3: strict=True rejects CIDRs with host bits set.
        "192.168.50.197/24", "10.0.0.5/8", "2001:db8::1/32",
    ],
)
def test_ip_allowlist_value_invalid(value):
    assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is False


def test_ip_allowlist_clean_cidr_still_valid():
    # strict=True still accepts networks whose host bits are zero.
    for value in ("192.168.50.0/24", "10.0.0.0/8", "2001:db8::/32"):
        assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is True


@pytest.mark.parametrize(
    "value",
    ["claude_desktop_anchor", "anchor.v1", "A-B_c.123", "~tilde!"],
)
def test_process_anchor_value_valid(value):
    assert is_valid_binding_value(BindingKind.PROCESS_ANCHOR, value) is True


@pytest.mark.parametrize(
    "value",
    ["", "has space", "unicode_ü", "line\nbreak", "\ttab"],
)
def test_process_anchor_value_invalid(value):
    assert is_valid_binding_value(BindingKind.PROCESS_ANCHOR, value) is False


# ==========================================================================
# kind <-> binding consistency
# ==========================================================================


def test_kind_binding_consistent_matrix():
    assert kind_binding_consistent(ClientKind.INTERNAL, BindingKind.IP_ALLOWLIST)
    assert kind_binding_consistent(ClientKind.EXTERNAL, BindingKind.PROCESS_ANCHOR)
    assert not kind_binding_consistent(ClientKind.INTERNAL, BindingKind.PROCESS_ANCHOR)
    assert not kind_binding_consistent(ClientKind.EXTERNAL, BindingKind.IP_ALLOWLIST)


def test_kind_binding_consistency_validator():
    assert (
        validate_kind_binding_consistency(
            ClientKind.INTERNAL, BindingKind.IP_ALLOWLIST
        )
        is None
    )
    assert (
        validate_kind_binding_consistency(
            ClientKind.INTERNAL, BindingKind.PROCESS_ANCHOR
        )
        is IdentityFailure.KIND_MISMATCH
    )
    assert (
        validate_kind_binding_consistency(
            ClientKind.EXTERNAL, BindingKind.IP_ALLOWLIST
        )
        is IdentityFailure.KIND_MISMATCH
    )


# ==========================================================================
# atomic-create invariant
# ==========================================================================


def test_atomic_create_accept_internal():
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.INTERNAL,
            [BindingSpec(BindingKind.IP_ALLOWLIST, "192.168.50.197")],
        )
        is None
    )


def test_atomic_create_accept_internal_multi_binding():
    # live internal_2: two IP bindings (loopback + Spark-LAN)
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.INTERNAL,
            [
                BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1"),
                BindingSpec(BindingKind.IP_ALLOWLIST, "192.168.50.197"),
            ],
        )
        is None
    )


def test_atomic_create_accept_external():
    assert (
        check_atomic_create_invariant(
            "external_claude_desktop",
            ClientKind.EXTERNAL,
            [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor123")],
        )
        is None
    )


def test_atomic_create_reject_no_bindings():
    assert (
        check_atomic_create_invariant("internal_2", ClientKind.INTERNAL, [])
        is IdentityFailure.MISSING_BINDING
    )


def test_atomic_create_reject_only_inactive_binding():
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.INTERNAL,
            [
                BindingSpec(
                    BindingKind.IP_ALLOWLIST,
                    "127.0.0.1",
                    status=LifecycleStatus.INACTIVE,
                )
            ],
        )
        is IdentityFailure.MISSING_BINDING
    )


def test_atomic_create_reject_invalid_binding_value():
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.INTERNAL,
            [BindingSpec(BindingKind.IP_ALLOWLIST, "not-an-ip")],
        )
        is IdentityFailure.MISSING_BINDING
    )


def test_atomic_create_reject_kind_mismatch():
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.INTERNAL,
            [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor")],
        )
        is IdentityFailure.KIND_MISMATCH
    )


def test_atomic_create_reject_bad_format():
    assert (
        check_atomic_create_invariant(
            "bad-id",
            ClientKind.INTERNAL,
            [BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1")],
        )
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )


def test_atomic_create_reject_prefix_kind_mismatch():
    assert (
        check_atomic_create_invariant(
            "internal_2",
            ClientKind.EXTERNAL,
            [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor")],
        )
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )
