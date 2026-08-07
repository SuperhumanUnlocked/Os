# ---
# Header_Standard: "V1.4"
# Title: "Schema Facet Meta-Model"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.FacetModel"
# FilePath: "Gepetto/EC/contracts/facet_model.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Static, versioned meta-model of the SEMANTIC facets a catalog parameter
#   schema may express. One Facet record per facet: semantic name, the dialect
#   keyword(s) that spell it, facet class (declarative_only | enforced), and a
#   per-projection (MCP / worker) representation-rule + intentional-omission
#   slot. Closed set at MODEL_VERSION 1.0 -- future ToolSets extend it
#   EXPLICITLY (new facet record + version bump), never by tolerating an
#   unknown keyword. Replaces the hardcoded 7-keyword allow-set that
#   capability_manifest._assert_schema_profile used to carry; that validator now
#   checks catalog schemas against PROFILE_KEYWORDS here. Self-validates at
#   import (fail-closed). stdlib-only leaf: imports no Gepetto module (D4).
# DocID: "bl122-facet-model-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Semantic facet meta-model for catalog parameter schemas.

A catalog parameter schema is a JSON-Schema *dialect fragment*. This module is
the model of what such a fragment is ALLOWED to say, expressed one level above
the dialect: in facets.

Facet vs keyword
----------------
A **facet** is a semantic property of a parameter ("this value may be null").
A **keyword** is the dialect token that spells it (``nullable``). Facet names
here are deliberately SEMANTIC, not dialect spellings -- ``allows_null``, not
``nullable`` -- so a later dialect change re-spells ``Facet.keywords`` without
renaming the concept, and so a facet may be spelled by SEVERAL keywords
(``numeric_bounds`` covers ``minimum``/``maximum``/the two exclusive forms).

Facet class
-----------
``ENFORCED`` = some live projection turns the facet into runtime behaviour.
``DECLARATIVE_ONLY`` = the facet reaches the model as prose/schema text and
nothing validates against it. This is a statement about the SCHEMA path only.
Numeric bounds are the sharp case: per-call numeric limits ARE enforced today,
but by the adapter against ``bounds.py`` constants -- NOT derived from a schema
``minimum``/``maximum``, which no catalog schema even carries (the live limits
sit in ``description`` prose, e.g. "max: 500"). Schema-wise the facet is
therefore ``DECLARATIVE_ONLY``. Relocating those constraint VALUES onto the
facet is AP-2's job, not this model's.

Projection slots
----------------
Each facet carries one ``ProjectionRule`` per projection in ``PROJECTIONS``
(``mcp``, ``worker``): ``representation`` (how that projection renders the
facet) and ``intentional_omission`` (why that projection deliberately drops
it). Both are ``UNSPECIFIED`` across the board at v1 -- the slots are the
deliverable here, the rules are AP-7's, which iterates ``FACETS`` x
``PROJECTIONS`` table-driven. An empty ``intentional_omission`` means "no
omission recorded", NOT "represented"; the two slots are independent.

Structural keys
---------------
``type`` and ``properties`` are NOT facets. They are the fragment's structural
skeleton -- the node's shape and its recursion points -- not properties OF a
value. They are admitted by ``PROFILE_KEYWORDS`` via ``STRUCTURAL_KEYWORDS``
and carry no facet record.

Closure
-------
The set is CLOSED at ``MODEL_VERSION``. An unknown keyword in a catalog schema
is a typo or an undeclared extension; either way it raises. Widening the
profile means adding a ``Facet`` record and bumping ``MODEL_VERSION`` -- there
is no permissive path.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

# Bump on ANY change to the facet set, a facet's keywords, or its class.
# Filling a projection slot (AP-7) is additive and does not require a bump.
MODEL_VERSION = "1.0"

# Empty projection slot. Distinct from a filled rule; never None, so callers
# iterating the table always get a string.
UNSPECIFIED = ""

# The projections a facet may be represented on. Ordered; AP-7 iterates this.
PROJECTIONS: tuple[str, ...] = ("mcp", "worker")


class FacetClass(Enum):
    """Whether a facet drives runtime behaviour or is declaration only."""

    # Reaches the model as schema/prose text; nothing validates against it.
    DECLARATIVE_ONLY = "declarative_only"
    # A live projection turns it into runtime behaviour (signature shape,
    # required-ness, element typing).
    ENFORCED = "enforced"


@dataclass(frozen=True, slots=True)
class ProjectionRule:
    """How one projection handles one facet.

    `representation`: how the facet is rendered on that projection.
    `intentional_omission`: why that projection deliberately drops it.
    Both UNSPECIFIED at v1 -- an empty `intentional_omission` records NO
    omission, it does not assert the facet is represented.
    """

    representation: str = UNSPECIFIED
    intentional_omission: str = UNSPECIFIED


@dataclass(frozen=True, slots=True)
class Facet:
    """One semantic facet: its dialect spelling(s), class, projection slots."""

    name: str
    # The dialect keyword(s) that spell this facet. >1 when the facet is a
    # family (numeric_bounds). Every keyword is unique across the whole model.
    keywords: tuple[str, ...]
    facet_class: FacetClass
    summary: str
    mcp: ProjectionRule = ProjectionRule()
    worker: ProjectionRule = ProjectionRule()

    def projection(self, name: str) -> ProjectionRule:
        """The rule slot for one projection. Unknown projection -> ValueError."""
        if name not in PROJECTIONS:
            raise ValueError(f"unknown projection {name!r}; expected one of {list(PROJECTIONS)}")
        return self.mcp if name == "mcp" else self.worker


# Structural skeleton keys -- node shape and recursion points, not facets.
# `properties` is a recursion point (its KEYS are identifiers, not keywords);
# `items` IS a facet (it says something about the value) and also recurses.
STRUCTURAL_KEYWORDS: frozenset[str] = frozenset({"type", "properties"})


# --- the closed facet set (v1) ---------------------------------------------
#
# Order is presentation order for AP-7's table. Classes reflect the SCHEMA path
# only (see module docstring on numeric_bounds).
FACETS: tuple[Facet, ...] = (
    Facet(
        name="description",
        keywords=("description",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Human/model-facing prose for the parameter.",
    ),
    Facet(
        name="required",
        keywords=("required",),
        facet_class=FacetClass.ENFORCED,
        summary="Names of the sibling properties that must be present.",
    ),
    Facet(
        name="default",
        keywords=("default",),
        facet_class=FacetClass.ENFORCED,
        summary="Value applied when an optional parameter is omitted.",
    ),
    Facet(
        name="enum",
        keywords=("enum",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Closed set of permitted values.",
    ),
    Facet(
        name="const",
        keywords=("const",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="The single permitted value.",
    ),
    Facet(
        name="items",
        keywords=("items",),
        facet_class=FacetClass.ENFORCED,
        summary="Element schema of an array-typed value.",
    ),
    Facet(
        name="numeric_bounds",
        keywords=("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Lower/upper limits on a numeric value (inclusive or exclusive).",
    ),
    Facet(
        name="string_length_bounds",
        keywords=("minLength", "maxLength"),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Lower/upper limits on a string value's length.",
    ),
    Facet(
        name="pattern",
        keywords=("pattern",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Regular expression a string value must match.",
    ),
    Facet(
        name="format",
        keywords=("format",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Named value format (date-time, uri, ...).",
    ),
    Facet(
        # SEMANTIC name; `nullable` is merely this dialect's spelling.
        name="allows_null",
        keywords=("nullable",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Whether null is a permitted value.",
    ),
    Facet(
        name="examples",
        keywords=("examples",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Sample values, illustrative only.",
    ),
)


def _build_indexes() -> tuple[dict[str, Facet], dict[str, Facet]]:
    """Index FACETS by name and by keyword, asserting model self-consistency.

    Runs at import: a malformed model is a hard import failure, never a
    silently degraded profile.
    """
    by_name: dict[str, Facet] = {}
    by_keyword: dict[str, Facet] = {}
    for f in FACETS:
        if not f.name or not f.name.strip():
            raise ValueError(f"facet model: blank facet name in {f!r}")
        if f.name in by_name:
            raise ValueError(f"facet model: duplicate facet name {f.name!r}")
        if not f.keywords:
            raise ValueError(f"facet model: facet {f.name!r} declares no keywords")
        if not isinstance(f.facet_class, FacetClass):
            raise ValueError(f"facet model: facet {f.name!r} has a non-FacetClass class")
        for projection in PROJECTIONS:
            # Also proves .projection() is total over PROJECTIONS.
            if not isinstance(f.projection(projection), ProjectionRule):
                raise ValueError(
                    f"facet model: facet {f.name!r} has no {projection!r} projection slot"
                )
        for kw in f.keywords:
            if not kw or not kw.strip():
                raise ValueError(f"facet model: blank keyword on facet {f.name!r}")
            if kw in by_keyword:
                raise ValueError(
                    f"facet model: keyword {kw!r} claimed by both "
                    f"{by_keyword[kw].name!r} and {f.name!r}"
                )
            if kw in STRUCTURAL_KEYWORDS:
                raise ValueError(
                    f"facet model: keyword {kw!r} on facet {f.name!r} collides with a "
                    "structural key"
                )
            by_keyword[kw] = f
        by_name[f.name] = f
    return by_name, by_keyword


FACET_BY_NAME, KEYWORD_TO_FACET = _build_indexes()

# Every key a catalog schema node may carry: facet spellings + structure.
PROFILE_KEYWORDS: frozenset[str] = frozenset(KEYWORD_TO_FACET) | STRUCTURAL_KEYWORDS

# Facet names, in model order.
FACET_NAMES: tuple[str, ...] = tuple(f.name for f in FACETS)


def facet(name: str) -> Facet:
    """The Facet record for a SEMANTIC facet name. Unknown name -> ValueError.

    Fail-closed lookup: callers naming a facet (AP-7 tables, tests) get a hard
    error rather than a None they might treat as "not applicable". Note this
    takes a facet NAME -- `facet("nullable")` raises; use `facet("allows_null")`.
    """
    try:
        return FACET_BY_NAME[name]
    except KeyError:
        raise ValueError(
            f"unknown facet {name!r}; the v{MODEL_VERSION} facet set is "
            f"{list(FACET_NAMES)}"
        ) from None


def facet_for_keyword(keyword: str) -> Facet | None:
    """The facet a dialect keyword spells, or None for structural/unknown keys."""
    return KEYWORD_TO_FACET.get(keyword)


def unknown_keywords(keys: object) -> tuple[str, ...]:
    """Sorted keys outside the profile. Empty tuple = the node conforms."""
    return tuple(sorted(set(keys) - PROFILE_KEYWORDS))  # type: ignore[operator]


def profile_description() -> str:
    """One-line profile description for validator error messages."""
    return (
        f"facet meta-model v{MODEL_VERSION} "
        f"(facets: {list(FACET_NAMES)}; structural: {sorted(STRUCTURAL_KEYWORDS)})"
    )
