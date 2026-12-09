from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from os_organism.MK.governance.identity import (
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


@pytest.mark.tier_b
def test_enum_members_and_reserved_binding_kinds():
    assert {k.value for k in ClientKind} == {"internal", "external"}
    assert {b.value for b in BindingKind} == {"ip_allowlist", "process_anchor"}
    assert {f.value for f in IdentityFailure} == {
        "UNKNOWN_CLIENT",
        "INACTIVE_CLIENT",
        "KIND_MISMATCH",
        "MISSING_BINDING",
        "BINDING_MISMATCH",
        "INVALID_CLIENT_ID_FORMAT",
        "BOOTSTRAP_PROTECTED",
    }
    assert {s.value for s in BindingStatus} == {"bound", "unbound", "mismatch"}
    assert {r.value for r in ResolvedFrom} == {"header_ip", "process_env"}
    assert {o.value for o in Outcome} == {"resolved", "failed"}
    assert {s.value for s in LifecycleStatus} == {"active", "inactive"}
    # Reserved signed_token / hmac must NOT be members (comment-only seam).
    for reserved in ("signed_token", "hmac"):
        with pytest.raises(ValueError):
            BindingKind(reserved)


# ==========================================================================
# IdentityResolution — construction + coupling invariant + frozen
# ==========================================================================


@pytest.mark.tier_b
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


@pytest.mark.tier_b
def test_resolution_failed_constructor():
    r = IdentityResolution.failed(
        IdentityFailure.BINDING_MISMATCH,
        client_id="internal_2",
        client_kind=ClientKind.INTERNAL,
    )
    assert r.outcome is Outcome.FAILED
    assert r.failure is IdentityFailure.BINDING_MISMATCH


@pytest.mark.tier_b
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


@pytest.mark.tier_b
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


@pytest.mark.tier_b
def test_resolution_is_frozen():
    r = IdentityResolution.failed(
        IdentityFailure.UNKNOWN_CLIENT, client_id="internal_9"
    )
    with pytest.raises(FrozenInstanceError):
        r.client_id = "external_1"  # type: ignore[misc]


# ==========================================================================
# client_id format
# ==========================================================================


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "client_id",
    ["internal_0", "external_claude_desktop", "internal_2_a"],
)
def test_client_id_format_valid(client_id):
    assert validate_client_id_format(client_id) is None


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "client_id",
    [
        "Internal_2",       # uppercase
        "internal-2",       # separator
        "worker_2",         # bad prefix
        "internal_",        # empty tail
        "internal_2 ",      # whitespace
    ],
)
def test_client_id_format_invalid(client_id):
    assert (
        validate_client_id_format(client_id)
        is IdentityFailure.INVALID_CLIENT_ID_FORMAT
    )


@pytest.mark.tier_b
def test_client_id_pattern_exported():
    assert CLIENT_ID_PATTERN == r"^(internal|external)_[a-z0-9_]+$"


# ==========================================================================
# parse_client_kind + prefix<->kind consistency
# ==========================================================================


@pytest.mark.tier_b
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
    ["192.168.50.197", "::1", "192.168.50.0/24"],
)
def test_ip_allowlist_value_valid(value):
    # bare IP (live internal_2) and CIDR both accepted
    assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is True


@pytest.mark.parametrize(
    "value",
    [
        "not-an-ip", "", "999.1.1.1", "192.168.50.197/999",
        # strict=True rejects CIDRs with host bits set.
        "192.168.50.197/24", "2001:db8::1/32",
    ],
)
def test_ip_allowlist_value_invalid(value):
    assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is False


@pytest.mark.tier_b
def test_ip_allowlist_clean_cidr_still_valid():
    # strict=True still accepts networks whose host bits are zero.
    for value in ("192.168.50.0/24", "10.0.0.0/8", "2001:db8::/32"):
        assert is_valid_binding_value(BindingKind.IP_ALLOWLIST, value) is True


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "value",
    ["claude_desktop_anchor", "~tilde!"],
)
def test_process_anchor_value_valid(value):
    assert is_valid_binding_value(BindingKind.PROCESS_ANCHOR, value) is True


@pytest.mark.tier_b
@pytest.mark.parametrize(
    "value",
    ["", "has space", "line\nbreak"],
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


@pytest.mark.tier_b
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


@pytest.mark.tier_b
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
