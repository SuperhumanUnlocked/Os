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


def bound_marker_exempt_members(catalog: Any, plan: Any) -> set[tuple[str, str]]:
    """The marker-exempt members this plan actually claims.

    D26. Provenance narrows the D24 set to the Families a changed path pointed at
    (or that the conservative sweep forced). Everything else is unclaimed: not
    executed, not attested, and absent from the plan entirely.
    """
    return {
        (family_id, member.id)
        for family_id in plan.family_ids
        if plan.triggered(family_id)
        for member in catalog.family(family_id).members
        if member.required and member.deselected_markers
    }


def assert_global_substitution_shape(catalog: Any, plan: Any) -> None:
    """A GLOBAL plan substitutes everything it may, executes what it may not, and
    claims nothing it does neither.

    One Full-pytest batch stands in for every absorbable pytest member; the
    elevated provider keeps its own context; and the ordinary pytest batch, if
    there is one, carries precisely the marker-exempt members of TRIGGERED
    Families -- no more (nothing escaped substitution that should have been
    absorbed) and no fewer (nothing claimed was folded into a run that would have
    dropped it). When nothing was triggered there is no such batch at all.
    """
    exempt = marker_exempt_members(catalog)
    bound_exempt = bound_marker_exempt_members(catalog, plan)
    by_provider: dict[str, set[tuple[str, str]]] = {}
    for batch in plan.batches:
        assert batch.provider not in by_provider, f"duplicate {batch.provider} batch"
        by_provider[batch.provider] = {
            (reference.family_id, reference.member_id) for reference in batch.members
        }
    expected_providers = {"full_pytest", "pytest_elevated"} | (
        {"pytest"} if bound_exempt else set()
    )
    assert expected_providers <= set(by_provider), (
        sorted(by_provider), sorted(expected_providers)
    )
    assert by_provider.get("pytest", set()) == bound_exempt
    assert by_provider["full_pytest"] & exempt == set()
