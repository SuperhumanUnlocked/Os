"""ValidationOutcome contract: frozen+slots discipline, MappingProxy details
immutability, source-dict isolation, `ok` semantics, Literal value-domain."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import MappingProxyType

import pytest

from os_organism.M2.flow.validation_outcome import ValidationOutcome

pytestmark = [
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring"),
    pytest.mark.os_organism_proof("m2.validation_outcome.oracle"),
]

# Construction

@pytest.mark.tier_b
def test_construct_ok_minimal():
    """Minimal ok-construction: only status."""
    outcome = ValidationOutcome(status="ok")
    assert outcome.status == "ok"
    assert outcome.failure_class is None
    assert outcome.reason is None
    assert dict(outcome.details) == {}


@pytest.mark.tier_b
def test_construct_integrity_failure_full():
    """Integrity failure: status + failure_class + reason + details."""
    outcome = ValidationOutcome(
        status="payload_modified",
        failure_class="integrity",
        reason="payload hash mismatch (file modified)",
        details={"expected": "sha256:abc", "actual": "sha256:def"},
    )
    assert outcome.status == "payload_modified"
    assert outcome.failure_class == "integrity"
    assert outcome.reason == "payload hash mismatch (file modified)"
    assert dict(outcome.details) == {"expected": "sha256:abc", "actual": "sha256:def"}


@pytest.mark.tier_b
def test_construct_domain_failure():
    """Domain failure: path_invalid + failure_class=domain."""
    outcome = ValidationOutcome(
        status="path_invalid",
        failure_class="domain",
        reason="Path outside workspace",
    )
    assert outcome.status == "path_invalid"
    assert outcome.failure_class == "domain"
    assert outcome.reason == "Path outside workspace"


# Frozen discipline

@pytest.mark.tier_b
def test_frozen_blocks_reassignment():
    """frozen=True must block attribute reassignment."""
    outcome = ValidationOutcome(status="ok")
    with pytest.raises(FrozenInstanceError):
        outcome.status = "payload_modified"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        outcome.failure_class = "domain"  # type: ignore[misc]
    # slots=True blocks new attributes (TypeError or AttributeError by CPython version)
    with pytest.raises((TypeError, AttributeError)):
        outcome.extra = "leak"  # type: ignore[attr-defined]


# MappingProxyType — top-level immutability

@pytest.mark.tier_b
def test_details_top_level_mutation_blocked():
    """Top-level details mutation must raise TypeError."""
    outcome = ValidationOutcome(
        status="payload_modified",
        failure_class="integrity",
        details={"k": "v"},
    )
    assert isinstance(outcome.details, MappingProxyType)
    with pytest.raises(TypeError):
        outcome.details["new"] = "leak"  # type: ignore[index]
    with pytest.raises(TypeError):
        del outcome.details["k"]  # type: ignore[arg-type]


@pytest.mark.tier_b
def test_details_default_factory_independent():
    """Two default-constructed outcomes must not share state."""
    a = ValidationOutcome(status="ok")
    b = ValidationOutcome(status="ok")
    assert dict(a.details) == {} and dict(b.details) == {}


# __post_init__ source-dict isolation

@pytest.mark.tier_b
def test_post_init_copies_source_dict():
    """Mutating source dict after construction must not affect details."""
    source = {"k1": "v1"}
    outcome = ValidationOutcome(
        status="target_modified",
        failure_class="integrity",
        details=source,
    )
    source["k2"] = "v2"
    source["k1"] = "modified"
    assert dict(outcome.details) == {"k1": "v1"}


# `ok` property semantics

def test_ok_property_true_when_status_ok():
    """ok property: True iff status == 'ok'."""
    assert ValidationOutcome(status="ok").ok is True


@pytest.mark.parametrize("status", [
    "payload_modified", "target_modified", "path_invalid",
])
def test_ok_property_false_for_failure_statuses(status):
    """ok property: False for any non-ok status."""
    outcome = ValidationOutcome(
        status=status,  # type: ignore[arg-type]
        failure_class="integrity",
    )
    assert outcome.ok is False


@pytest.mark.tier_b
def test_failure_class_none_for_ok():
    """Convention: failure_class is None for ok status. Not enforced by
    type system; test guards the convention."""
    outcome = ValidationOutcome(status="ok")
    assert outcome.failure_class is None
