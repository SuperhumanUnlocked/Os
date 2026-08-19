"""Tests for E³ development quality contracts and planning."""

from __future__ import annotations

from typing import Any


def marker_exempt_members(catalog: Any) -> set[tuple[str, str]]:
    """Required members no substituting development Full-pytest run may absorb.

    D24. These are the members that declare a marker such a run deselects. They
    are the exact set the planner must keep out of substitution, so every proof
    about a GLOBAL plan's shape can be stated against the catalog rather than
    against a hardcoded list that would rot the moment a marker moves.
    """
    return {
        (family.id, member.id)
        for family in catalog.families
        for member in family.members
        if member.required and member.deselected_markers
    }


def assert_global_substitution_shape(catalog: Any, plan: Any) -> None:
    """A GLOBAL plan substitutes everything it may and executes what it may not.

    One Full-pytest batch stands in for every absorbable pytest member; the
    elevated provider keeps its own context; and the single remaining ordinary
    pytest batch carries precisely the marker-exempt members -- no more (nothing
    escaped substitution that should have been absorbed) and no fewer (nothing
    was absorbed into a run that would have dropped it).
    """
    exempt = marker_exempt_members(catalog)
    by_provider: dict[str, set[tuple[str, str]]] = {}
    for batch in plan.batches:
        assert batch.provider not in by_provider, f"duplicate {batch.provider} batch"
        by_provider[batch.provider] = {
            (reference.family_id, reference.member_id) for reference in batch.members
        }
    expected_providers = {"full_pytest", "pytest_elevated"} | ({"pytest"} if exempt else set())
    assert expected_providers <= set(by_provider), (sorted(by_provider), sorted(expected_providers))
    assert by_provider.get("pytest", set()) == exempt
    assert by_provider["full_pytest"] & exempt == set()
