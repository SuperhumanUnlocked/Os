# ---
# Header_Standard: "V1.4"
# Title: "Schema Facet Meta-Model Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Tests.FacetModel"
# FilePath: "Gepetto/EC/contracts/tests/test_facet_model.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Guards for the static facet meta-model: closure of the v1 facet set,
#   keyword uniqueness, name-vs-spelling separation (allows_null is a facet
#   NAME, nullable is its keyword), PROFILE_KEYWORDS composition, per-facet
#   projection-slot totality over PROJECTIONS, and fail-closed lookup on an
#   unknown facet name / unknown projection. stdlib + pytest only.
# DocID: "bl122-test-facet-model-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Contracts.FacetModel"
# DependsOn:
#   - "pip:pytest"
# ---

"""Closure, self-consistency, and fail-closed lookup for the facet meta-model."""

from __future__ import annotations

import pytest

from Gepetto.EC.contracts import facet_model
from Gepetto.EC.contracts.facet_model import (
    FACET_NAMES,
    FACETS,
    MODEL_VERSION,
    PROFILE_KEYWORDS,
    PROJECTIONS,
    STRUCTURAL_KEYWORDS,
    Facet,
    FacetClass,
    ProjectionRule,
)

# The closed facet set at the current MODEL_VERSION, restated independently of
# FACETS so a silent addition/removal has to be made twice (and thus
# deliberately). array_length_bounds arrived in v1.2 (BL-122 AP-3).
EXPECTED_FACETS = {
    "array_length_bounds",
    "description",
    "required",
    "default",
    "enum",
    "const",
    "items",
    "numeric_bounds",
    "string_length_bounds",
    "pattern",
    "format",
    "allows_null",
    "examples",
}


# Versioning + closure


def test_model_is_versioned() -> None:
    assert MODEL_VERSION
    assert MODEL_VERSION.strip() == MODEL_VERSION


def test_facet_set_is_closed_at_model_version() -> None:
    assert set(FACET_NAMES) == EXPECTED_FACETS
    assert len(FACET_NAMES) == len(FACETS) == len(EXPECTED_FACETS)


def test_facet_names_are_semantic_not_dialect_spellings() -> None:
    """`allows_null` is the facet; `nullable` is merely how the dialect spells it."""
    assert "nullable" not in set(FACET_NAMES)
    assert facet_model.facet("allows_null").keywords == ("nullable",)
    assert facet_model.facet_for_keyword("nullable").name == "allows_null"


# Self-consistency (the import-time _build_indexes invariants, restated)


# Facet class = CONTRACT classification (BL-122 AP-2 ruling).
# ENFORCED means conformance must prove C=P=R, NOT that it is wired today.
EXPECTED_ENFORCED = {
    "default",
    "enum",
    "const",
    "numeric_bounds",
    "string_length_bounds",
    "array_length_bounds",  # v1.2 (BL-122 AP-3)
    "pattern",
    "allows_null",
}
EXPECTED_DECLARATIVE_ONLY = {
    "description",
    "required",  # structural: presence of a signature parameter
    "items",     # structural: the element annotation itself
    "format",
    "examples",
}


def test_facet_classes_match_the_contract_classification() -> None:
    enforced = {f.name for f in FACETS if f.facet_class is FacetClass.ENFORCED}
    declarative = {f.name for f in FACETS if f.facet_class is FacetClass.DECLARATIVE_ONLY}
    assert enforced == EXPECTED_ENFORCED
    assert declarative == EXPECTED_DECLARATIVE_ONLY


def test_class_partition_is_total_and_disjoint() -> None:
    assert not EXPECTED_ENFORCED & EXPECTED_DECLARATIVE_ONLY
    assert EXPECTED_ENFORCED | EXPECTED_DECLARATIVE_ONLY == EXPECTED_FACETS


def test_every_facet_declares_keywords_and_a_class() -> None:
    for f in FACETS:
        assert isinstance(f, Facet)
        assert f.keywords, f"{f.name} declares no keyword"
        assert isinstance(f.facet_class, FacetClass)
        assert f.summary.strip(), f"{f.name} has no summary"


def test_keywords_are_unique_across_facets() -> None:
    seen: dict[str, str] = {}
    for f in FACETS:
        for kw in f.keywords:
            assert kw not in seen, f"{kw!r} claimed by {seen.get(kw)!r} and {f.name!r}"
            seen[kw] = f.name
    assert set(seen) == set(facet_model.KEYWORD_TO_FACET)


def test_length_facets_are_distinct_by_what_they_bound() -> None:
    """String length and array length are separate facets, separate spellings."""
    assert facet_model.facet("string_length_bounds").keywords == ("minLength", "maxLength")
    assert facet_model.facet("array_length_bounds").keywords == ("minItems", "maxItems")
    assert facet_model.facet_for_keyword("maxItems").name == "array_length_bounds"
    assert facet_model.facet_for_keyword("maxLength").name == "string_length_bounds"


def test_structural_keys_are_disjoint_from_facet_keywords() -> None:
    assert not STRUCTURAL_KEYWORDS & set(facet_model.KEYWORD_TO_FACET)
    # `properties` recurses but says nothing about a value; `items` does both,
    # so it is a facet and must NOT be listed as structural.
    assert STRUCTURAL_KEYWORDS == {"type", "properties"}
    assert "items" in facet_model.KEYWORD_TO_FACET


def test_profile_keywords_is_facets_plus_structure() -> None:
    assert PROFILE_KEYWORDS == set(facet_model.KEYWORD_TO_FACET) | STRUCTURAL_KEYWORDS
    # A multi-keyword facet contributes every spelling.
    assert {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"} <= PROFILE_KEYWORDS
    assert {"minItems", "maxItems"} <= PROFILE_KEYWORDS
    # Composition/reference keywords stay outside the profile.
    assert not {"$ref", "anyOf", "oneOf", "allOf", "additionalProperties"} & PROFILE_KEYWORDS


# Projection slots (the table AP-7 iterates)


def test_every_facet_has_a_slot_for_every_projection() -> None:
    assert PROJECTIONS == ("mcp", "worker")
    for f in FACETS:
        for projection in PROJECTIONS:
            assert isinstance(f.projection(projection), ProjectionRule)


# Slot truth as of BL-122 AP-4. Restated independently of the slots so a
# change to what a projection emits must be made deliberately, in two places.
EXPECTED_EMITTED = (
    "description",
    "required",
    "default",
    "enum",
    "items",
    "numeric_bounds",
    "string_length_bounds",
    "array_length_bounds",
)
EXPECTED_OMITTED = ("const", "pattern", "format", "allows_null", "examples")


def test_every_facet_is_accounted_for_on_every_projection() -> None:
    """No slot is silently blank: each facet is either represented or its
    omission is recorded, on BOTH projections."""
    for f in FACETS:
        for projection in PROJECTIONS:
            rule = f.projection(projection)
            represented = rule.representation != facet_model.UNSPECIFIED
            omitted = rule.intentional_omission != facet_model.UNSPECIFIED
            assert represented or omitted, f"{f.name}/{projection}: slot unfilled"
            assert not (represented and omitted), (
                f"{f.name}/{projection}: claims both a representation and an omission"
            )


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_emitted_and_omitted_facets_match_the_declared_split(projection) -> None:
    assert facet_model.emitted_facets(projection) == EXPECTED_EMITTED
    assert facet_model.omitted_facets(projection) == EXPECTED_OMITTED


def test_the_two_projections_agree_on_what_they_emit() -> None:
    """MCP and worker carry the same facet set -- losslessness is symmetric."""
    assert facet_model.emitted_facets("mcp") == facet_model.emitted_facets("worker")


def test_every_omission_states_a_reason() -> None:
    for f in FACETS:
        for projection in PROJECTIONS:
            omission = f.projection(projection).intentional_omission
            if omission:
                assert len(omission) > 20, f"{f.name}/{projection}: reason too thin"


def test_projection_lookup_is_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown projection"):
        FACETS[0].projection("http")


# Fail-closed lookup


def test_facet_lookup_rejects_an_unknown_facet_name() -> None:
    with pytest.raises(ValueError, match="unknown facet"):
        facet_model.facet("bogus_facet")


def test_facet_lookup_rejects_a_dialect_spelling_as_a_facet_name() -> None:
    """`nullable` is a keyword, not a facet name -- looking it up must raise."""
    with pytest.raises(ValueError, match="unknown facet"):
        facet_model.facet("nullable")


def test_facet_for_keyword_returns_none_for_structural_and_unknown_keys() -> None:
    assert facet_model.facet_for_keyword("type") is None
    assert facet_model.facet_for_keyword("anyOf") is None


def test_unknown_keywords_flags_exactly_the_out_of_profile_keys() -> None:
    node = {"type": "string", "description": "p", "anyOf": [], "descriptoin": "typo"}
    assert facet_model.unknown_keywords(node) == ("anyOf", "descriptoin")
    assert facet_model.unknown_keywords({"type": "string", "default": 1}) == ()


def test_profile_description_names_the_version() -> None:
    assert MODEL_VERSION in facet_model.profile_description()
