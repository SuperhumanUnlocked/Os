"""Containment contract: the closed reason set, its failure-class split, and the
evidence invariants. Pure in-memory; no filesystem, no live state."""

from __future__ import annotations

import dataclasses

import pytest

from os_organism.EC.contracts.containment import (
    ENDPOINT_REASONS,
    ROOT_REASONS,
    ContainmentEvidence,
    ContainmentReason,
    EndpointEvidence,
    EndpointRole,
    TargetKind,
)
from os_organism.EC.contracts.domains import fileops
from os_organism.EC.contracts.tool_failure_contract import (
    failure_class_for_denied_reason,
)

# The containment facts the access gate emits after a successful precheck
# (BL-165 AP-2, WO-2-A inventory). Gate reasons are deliberately absent.
TEN_TOKENS = {
    "workspace_root_invalid",
    "workspace_root_not_found",
    "workspace_root_not_directory",
    "workspace_boundary_violation",
    "symlink_endpoint",
    "invalid_path",
    "path_not_found",
    "file_not_found",
    "not_a_directory",
    "not_a_file",
}

# Exact split against the existing denied-reason map. A change on either side
# is a contract change and must show up here.
MAPPED = {
    "workspace_root_invalid": "client_root_unverifiable",
    "workspace_boundary_violation": "workspace_boundary_violation",
    "invalid_path": "invalid_path",
    "path_not_found": "path_not_found",
    "file_not_found": "file_not_found",
    "not_a_directory": "not_a_directory",
    "not_a_file": "not_a_file",
}
# Deliberately unmapped: the two root sub-cases surface only as the AccessDecision
# reason today, and symlink_endpoint is a typed fileops FailureReason resolved on
# the declared-reason-token path, not the denied-reason map.
UNMAPPED = {"workspace_root_not_found", "workspace_root_not_directory", "symlink_endpoint"}

GATE_REASONS = {
    "unknown_client", "unoccupied_slot", "no_workspace_assigned", "unknown_action",
    "session_request_recently_denied", "no_active_session_pending_approval",
    "write_auto_approved", "writes_require_confirmation",
    "move_requires_two_path_authorization", "rejected_workspace_change", "s1_unavailable",
}


# Closed set


@pytest.mark.tier_b
def test_reason_values_are_exactly_the_ten_tokens() -> None:
    assert {r.value for r in ContainmentReason} == TEN_TOKENS
    assert len(ContainmentReason) == 10


@pytest.mark.tier_b
def test_reason_values_are_the_wire_text() -> None:
    for reason in ContainmentReason:
        assert reason == reason.value  # str enum: compares equal to its wire token


def test_no_gate_reason_is_a_containment_reason() -> None:
    assert not GATE_REASONS & {r.value for r in ContainmentReason}


def test_root_and_endpoint_reasons_partition_the_set() -> None:
    assert ROOT_REASONS | ENDPOINT_REASONS == set(ContainmentReason)
    assert not ROOT_REASONS & ENDPOINT_REASONS
    assert {r.value for r in ROOT_REASONS} == {
        "workspace_root_invalid", "workspace_root_not_found", "workspace_root_not_directory",
    }


def test_failure_class_split_is_exact() -> None:
    assert set(MAPPED) | UNMAPPED == TEN_TOKENS
    assert not set(MAPPED) & UNMAPPED
    for reason in ContainmentReason:
        mapped = failure_class_for_denied_reason(reason.value)
        if reason.value in MAPPED:
            assert mapped == MAPPED[reason.value], reason
        else:
            assert reason.value in UNMAPPED and mapped is None, reason


def test_symlink_endpoint_is_the_fileops_refusal_token() -> None:
    assert ContainmentReason.SYMLINK_ENDPOINT.value == fileops.SYMLINK_ENDPOINT.name
    assert fileops.SYMLINK_ENDPOINT.name in fileops.FAILURE_REASON_BY_NAME


# Endpoint evidence


def _contained(role: EndpointRole = EndpointRole.TARGET, **overrides) -> EndpointEvidence:
    base = dict(
        role=role,
        requested_path="docs/a.txt",
        resolved_path="/root/docs/a.txt",
        relative_path="docs/a.txt",
        target_kind=TargetKind.FILE,
    )
    base.update(overrides)
    return EndpointEvidence(**base)


def test_contained_endpoint() -> None:
    e = _contained()
    assert e.contained and e.reason is None


def test_contained_endpoint_needs_resolution_facts() -> None:
    for missing in ("resolved_path", "relative_path", "target_kind"):
        with pytest.raises(ValueError):
            _contained(**{missing: None})


def test_uncontained_endpoint_may_name_where_it_escaped() -> None:
    e = EndpointEvidence(
        role=EndpointRole.TARGET,
        requested_path="../outside/x",
        resolved_path="/outside/x",
        reason=ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION,
    )
    assert not e.contained


def test_uncontained_endpoint_has_no_relative_path() -> None:
    with pytest.raises(ValueError):
        EndpointEvidence(
            role=EndpointRole.TARGET, requested_path="x", relative_path="x",
            reason=ContainmentReason.INVALID_PATH,
        )


def test_root_reason_is_refused_on_an_endpoint() -> None:
    with pytest.raises(ValueError, match="root"):
        EndpointEvidence(
            role=EndpointRole.TARGET, requested_path="x",
            reason=ContainmentReason.WORKSPACE_ROOT_NOT_FOUND,
        )


def test_reason_must_be_the_enum_not_its_text() -> None:
    with pytest.raises(ValueError):
        EndpointEvidence(role=EndpointRole.TARGET, requested_path="x", reason="invalid_path")


def test_endpoint_is_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        _contained().reason = ContainmentReason.INVALID_PATH  # type: ignore[misc]


# Operation evidence


def test_single_target_contained() -> None:
    ev = ContainmentEvidence(client_root="/root", endpoints=(_contained(),))
    assert ev.contained and ev.reason is None


def test_move_shape_and_first_failing_endpoint_wins() -> None:
    src = _contained(EndpointRole.SOURCE)
    dst = EndpointEvidence(
        role=EndpointRole.DESTINATION, requested_path="../out",
        reason=ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION,
    )
    ev = ContainmentEvidence(client_root="/root", endpoints=(src, dst))
    assert not ev.contained
    assert ev.reason is ContainmentReason.WORKSPACE_BOUNDARY_VIOLATION


@pytest.mark.tier_b
@pytest.mark.parametrize("roles", [
    (),
    (EndpointRole.SOURCE,),
    (EndpointRole.DESTINATION, EndpointRole.SOURCE),
    (EndpointRole.TARGET, EndpointRole.TARGET),
])
def test_endpoint_shapes_other_than_target_or_source_destination_are_refused(roles) -> None:
    with pytest.raises(ValueError, match="roles"):
        ContainmentEvidence(client_root="/root", endpoints=tuple(_contained(r) for r in roles))


def test_root_fault_carries_no_endpoints() -> None:
    ev = ContainmentEvidence(
        client_root="/root", endpoints=(), root_reason=ContainmentReason.WORKSPACE_ROOT_INVALID,
    )
    assert not ev.contained and ev.reason is ContainmentReason.WORKSPACE_ROOT_INVALID
    with pytest.raises(ValueError, match="endpoints must be"):
        ContainmentEvidence(
            client_root="/root", endpoints=(_contained(),),
            root_reason=ContainmentReason.WORKSPACE_ROOT_INVALID,
        )


def test_root_reason_must_be_a_root_reason() -> None:
    with pytest.raises(ValueError, match="root reasons"):
        ContainmentEvidence(
            client_root="/root", endpoints=(), root_reason=ContainmentReason.FILE_NOT_FOUND,
        )


def test_client_root_is_required() -> None:
    with pytest.raises(ValueError, match="client_root"):
        ContainmentEvidence(client_root="", endpoints=(_contained(),))


def test_contained_is_derived_not_stored() -> None:
    names = {f.name for f in dataclasses.fields(ContainmentEvidence)}
    assert "contained" not in names and "reason" not in names
    assert "contained" not in {f.name for f in dataclasses.fields(EndpointEvidence)}
