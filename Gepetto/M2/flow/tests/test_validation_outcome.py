# ---
# Header_Standard: "V1.4"
# Title: "ValidationOutcome Contract Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ValidationOutcome.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_validation_outcome.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for ValidationOutcome contract: frozen discipline, slots
#   protection, MappingProxy immutability (top-level), __post_init__ source-
#   dict isolation, `ok` property semantics, Literal vocabulary acceptance.
# DocID: "e5f6a7b8c9d0123456789012abcdef45"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""ValidationOutcome Contract Unit Tests (BL-05Y AP-2a).

Tests:
1. Construction with minimal + full field set + failure-shape
2. Frozen discipline: attribute reassignment raises
3. slots discipline: new attribute raises
4. MappingProxyType: top-level details mutation raises
5. __post_init__ copies source dict (no reach-through mutation)
6. `ok` property: True iff status == "ok"
7. Literal vocabulary: all expected statuses + failure_classes accepted
"""

from __future__ import annotations

from types import MappingProxyType

import pytest

from Gepetto.M2.flow.validation_outcome import ValidationOutcome


# ---------------------------------------------------------------------------
# 1. Construction
# ---------------------------------------------------------------------------

def test_construct_ok_minimal():
    """Minimal ok-construction: only status."""
    outcome = ValidationOutcome(status="ok")
    assert outcome.status == "ok"
    assert outcome.failure_class is None
    assert outcome.reason is None
    assert dict(outcome.details) == {}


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


# ---------------------------------------------------------------------------
# 2. Frozen discipline
# ---------------------------------------------------------------------------

def test_frozen_blocks_reassignment():
    """frozen=True must block attribute reassignment."""
    outcome = ValidationOutcome(status="ok")
    with pytest.raises(Exception):  # FrozenInstanceError subclass
        outcome.status = "payload_modified"  # type: ignore[misc]
    with pytest.raises(Exception):
        outcome.failure_class = "domain"  # type: ignore[misc]


def test_frozen_blocks_new_attribute():
    """slots=True must block adding new attributes.

    Raises TypeError or AttributeError (same as OperationResult — depends on
    CPython version: frozen+slots may surface either depending on which
    layer rejects first).
    """
    outcome = ValidationOutcome(status="ok")
    with pytest.raises((TypeError, AttributeError)):
        outcome.extra = "leak"  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 3. MappingProxyType — top-level immutability
# ---------------------------------------------------------------------------

def test_details_is_mapping_proxy():
    """__post_init__ wraps details in MappingProxyType."""
    outcome = ValidationOutcome(
        status="payload_modified",
        failure_class="integrity",
        details={"expected": "sha256:a"},
    )
    assert isinstance(outcome.details, MappingProxyType)


def test_details_top_level_mutation_blocked():
    """Top-level details mutation must raise TypeError."""
    outcome = ValidationOutcome(
        status="payload_modified",
        failure_class="integrity",
        details={"k": "v"},
    )
    with pytest.raises(TypeError):
        outcome.details["new"] = "leak"  # type: ignore[index]
    with pytest.raises(TypeError):
        del outcome.details["k"]  # type: ignore[arg-type]


def test_details_default_factory_independent():
    """Two default-constructed outcomes must not share state."""
    a = ValidationOutcome(status="ok")
    b = ValidationOutcome(status="ok")
    assert dict(a.details) == {} and dict(b.details) == {}


# ---------------------------------------------------------------------------
# 4. __post_init__ source-dict isolation
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 5. `ok` property semantics
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 6. Literal vocabulary acceptance
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", [
    "ok", "payload_modified", "target_modified", "path_invalid",
])
def test_all_validation_statuses_accepted(status):
    """Every documented ValidationStatus value constructs without error."""
    outcome = ValidationOutcome(status=status)  # type: ignore[arg-type]
    assert outcome.status == status


@pytest.mark.parametrize("failure_class", ["domain", "integrity"])
def test_all_failure_classes_accepted(failure_class):
    """Every documented ValidationFailureClass value constructs without error."""
    outcome = ValidationOutcome(
        status="payload_modified",
        failure_class=failure_class,  # type: ignore[arg-type]
    )
    assert outcome.failure_class == failure_class


def test_failure_class_none_for_ok():
    """Convention: failure_class is None for ok status. Not enforced by
    type system but documented in §5.1 — test guards the convention."""
    outcome = ValidationOutcome(status="ok")
    assert outcome.failure_class is None
