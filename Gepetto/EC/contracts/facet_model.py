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
Facet class is a CONTRACT classification, not a description of current wiring.
``ENFORCED`` = conformance must PROVE C=P=R for this facet: the constraint the
Catalog declares, the Projection emits, and the Runtime rejects on must be the
same constraint. A projection that silently drops an enforced facet, or a
runtime that enforces a different value than the catalog declares, is a
conformance failure -- not a gap to be documented. ``DECLARATIVE_ONLY`` = the
facet informs the model but nothing is required to prove agreement on it.

That an enforced facet is not yet wired end-to-end is a BACKLOG item, never a
reason to reclassify it. Numeric bounds are the case in point: the per-call
limits are enforced today by the adapter against the values in
``contracts.domains.fileops``, while the catalog still carries them as
``description`` prose ("max: 500"). The facet is ``ENFORCED`` because C=P=R is
what the contract owes; closing the remaining catalog-side leg is AP-3's job.

Per-facet rationale:

- ``default`` -- ENFORCED. The value a caller gets when they omit the
  parameter; catalog and runtime disagreeing changes observed behaviour.
- ``enum`` / ``const`` -- ENFORCED. Closed value sets; a runtime accepting a
  value the catalog excluded (or vice versa) is a contract breach.
- ``numeric_bounds`` / ``string_length_bounds`` / ``array_length_bounds`` --
  ENFORCED. Per-call input limits; the reject/accept boundary must be one
  number, declared once. The three are separate facets because they bound
  different things (a value, a string's length, an array's element count) and
  the dialect spells each differently -- collapsing them would make a
  declaration ambiguous about what it constrains.
- ``pattern`` -- ENFORCED. A value-admissibility rule like the bounds facets.
- ``allows_null`` -- ENFORCED. Null-admissibility is a typing decision the
  runtime acts on; a projection dropping it changes what calls succeed.
- ``description`` / ``examples`` -- DECLARATIVE_ONLY. Prose and illustration.
  They steer the model; nothing rejects a call over them.
- ``format`` -- DECLARATIVE_ONLY. A named annotation (``uri``, ``date-time``)
  this profile does not attach validation to. Promote it the day a runtime
  rejects on it.
- ``required`` / ``items`` -- DECLARATIVE_ONLY as FACETS, because they are
  structural: required-ness is the presence/absence of a signature parameter
  and ``items`` is the element type, so pydantic and the function signature
  enforce them inherently, ahead of any facet-level conformance check. They
  need no C=P=R proof of their own -- a projection cannot emit them wrongly
  and still produce a callable signature. This is a statement about WHERE
  enforcement lives, not a claim that they are unenforced.

``STRUCTURAL_KEYWORDS`` (``type``, ``properties``) is a different axis: those
are not facets at all. ``required``/``items`` ARE facets whose enforcement
happens to be structural.

Projection slots
----------------
Each facet carries one ``ProjectionRule`` per projection in ``PROJECTIONS``
(``mcp``, ``worker``): ``representation`` (how that projection renders the
facet) and ``intentional_omission`` (why that projection deliberately drops
it). The two slots are independent -- an empty ``intentional_omission`` means
"no omission recorded", NOT "represented".

The slots are FILLED as of BL-122 AP-4 and are the DECLARED TRUTH about the
projections: ``emitted_facets(p)`` and ``omitted_facets(p)`` read them, and
conformance tests assert the code matches. Editing a slot is a claim about
behaviour -- change the projection first, then the slot.

Every facet is now accounted for on both projections: seven carry a
``representation`` and five record an ``intentional_omission``. The omissions
all cite the same conservative rule (concept section 3): a projection emits
only facets some catalog schema actually declares, so an unexercised facet
cannot silently ship a wrong wire form. ``string_length_bounds`` is the
boundary case -- its mechanism is implemented and generic but no catalog
schema declares one, so it holds a ``representation`` describing a path that
is real but currently unexercised.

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
# 1.1 (BL-122 AP-2): facet classes restated as CONTRACT classifications
# (ENFORCED = conformance must prove C=P=R). Facet set and keywords unchanged.
# 1.2 (BL-122 AP-3): + array_length_bounds (minItems/maxItems, ENFORCED), the
# facet AP-2 recorded PATHS_LEN as needing. Closed set is now 13.
MODEL_VERSION = "1.2"

# Empty projection slot. Distinct from a filled rule; never None, so callers
# iterating the table always get a string.
UNSPECIFIED = ""

# The projections a facet may be represented on. Ordered; AP-7 iterates this.
PROJECTIONS: tuple[str, ...] = ("mcp", "worker")


class FacetClass(Enum):
    """Contract classification of a facet -- see the module docstring.

    A CONTRACT statement, not a report on current wiring: an ENFORCED facet
    that is not yet wired end-to-end is a backlog item, not a reclassification.
    """

    # Informs the model; no C=P=R agreement is owed on it.
    DECLARATIVE_ONLY = "declarative_only"
    # Conformance must prove Catalog = Projection = Runtime for this facet.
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
# Order is presentation order for AP-7's table. Classes are CONTRACT
# classifications (ENFORCED = conformance must prove C=P=R) -- see the
# module docstring for the per-facet rationale.
FACETS: tuple[Facet, ...] = (
    Facet(
        name="description",
        keywords=("description",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Human/model-facing prose for the parameter.",
        mcp=ProjectionRule(
            representation="Field(description=...) on the param annotation; "
            "pydantic emits it as the property's `description`."
        ),
        worker=ProjectionRule(
            representation="copied verbatim to the property's `description`."
        ),
    ),
    Facet(
        name="required",
        keywords=("required",),
        # Structural: required-ness IS the presence of a signature parameter.
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Names of the sibling properties that must be present.",
        mcp=ProjectionRule(
            representation="the signature parameter carries no default; pydantic "
            "lists it in the schema root's `required` array (omitted entirely "
            "when every param is optional)."
        ),
        worker=ProjectionRule(
            representation="the catalog's `required` list is copied to "
            "parameters.required."
        ),
    ),
    Facet(
        name="default",
        keywords=("default",),
        facet_class=FacetClass.ENFORCED,
        summary="Value applied when an optional parameter is omitted.",
        mcp=ProjectionRule(
            representation="bound as the signature parameter's default; pydantic "
            "emits it as the property's `default`."
        ),
        worker=ProjectionRule(representation="copied to the property's `default`."),
    ),
    Facet(
        name="enum",
        keywords=("enum",),
        facet_class=FacetClass.ENFORCED,
        summary="Closed set of permitted values.",
        mcp=ProjectionRule(
            representation="Literal[...] annotation built from the declared "
            "values; pydantic emits `enum` alongside the inferred `type`."
        ),
        worker=ProjectionRule(representation="copied to the property's `enum`."),
    ),
    Facet(
        name="const",
        keywords=("const",),
        facet_class=FacetClass.ENFORCED,
        summary="The single permitted value.",
        mcp=ProjectionRule(
            intentional_omission="not emitted: no catalog schema declares it "
            "(C=0). Conservative rule, concept section 3 -- a projection emits "
            "only facets in live use, so an unused facet cannot silently ship a "
            "wrong wire form."
        ),
        worker=ProjectionRule(
            intentional_omission="not emitted: C=0, same conservative rule."
        ),
    ),
    Facet(
        name="items",
        keywords=("items",),
        # Structural: the element type IS the annotation pydantic builds from.
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Element schema of an array-typed value.",
        mcp=ProjectionRule(
            representation="list[str] annotation for scalar arrays (pydantic "
            "derives `items`); for the one object array (access_edit.edits) an "
            "explicit WithJsonSchema carries the catalog item schema inline, "
            "because Field cannot express per-element properties."
        ),
        worker=ProjectionRule(
            representation="copied verbatim to the property's `items`."
        ),
    ),
    Facet(
        name="numeric_bounds",
        keywords=("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"),
        facet_class=FacetClass.ENFORCED,
        summary="Lower/upper limits on a numeric value (inclusive or exclusive).",
        mcp=ProjectionRule(
            representation="Field(ge=, le=) -> `minimum`/`maximum`. The exclusive "
            "spellings are unused (C=0): no catalog schema declares one.",
        ),
        worker=ProjectionRule(
            representation="`minimum`/`maximum` copied. Exclusive spellings "
            "unused (C=0)."
        ),
    ),
    Facet(
        name="string_length_bounds",
        keywords=("minLength", "maxLength"),
        facet_class=FacetClass.ENFORCED,
        summary="Lower/upper limits on a string value's length.",
        mcp=ProjectionRule(
            representation="Field(min_length=, max_length=) on a str param -> "
            "`minLength`/`maxLength`. Mechanism implemented and generic, but "
            "unexercised: no catalog schema declares one today (C=0)."
        ),
        worker=ProjectionRule(
            representation="`minLength`/`maxLength` copied. Implemented but "
            "unexercised (C=0)."
        ),
    ),
    Facet(
        # Distinct from string_length_bounds: JSON Schema spells array length
        # minItems/maxItems, and both target dialects carry it natively.
        name="array_length_bounds",
        keywords=("minItems", "maxItems"),
        facet_class=FacetClass.ENFORCED,
        summary="Lower/upper limits on how many elements an array carries.",
        mcp=ProjectionRule(
            representation="Field(min_length=, max_length=) on a list param -- "
            "pydantic spells collection length `minItems`/`maxItems` in JSON "
            "Schema even though the Field kwargs are named *_length."
        ),
        worker=ProjectionRule(
            representation="`minItems`/`maxItems` copied."
        ),
    ),
    Facet(
        name="pattern",
        keywords=("pattern",),
        facet_class=FacetClass.ENFORCED,
        summary="Regular expression a string value must match.",
        mcp=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
        worker=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
    ),
    Facet(
        name="format",
        keywords=("format",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Named value format (date-time, uri, ...).",
        mcp=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
        worker=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
    ),
    Facet(
        # SEMANTIC name; `nullable` is merely this dialect's spelling.
        name="allows_null",
        keywords=("nullable",),
        facet_class=FacetClass.ENFORCED,
        summary="Whether null is a permitted value.",
        mcp=ProjectionRule(
            intentional_omission="not emitted: C=0. Also dialect-divergent -- "
            "JSON Schema 2020-12 spells nullability as a type union, not a "
            "`nullable` key, so emitting it needs a deliberate mapping decision "
            "rather than a copy."
        ),
        worker=ProjectionRule(
            intentional_omission="not emitted: C=0, and Draft-07 has the same "
            "type-union divergence."
        ),
    ),
    Facet(
        name="examples",
        keywords=("examples",),
        facet_class=FacetClass.DECLARATIVE_ONLY,
        summary="Sample values, illustrative only.",
        mcp=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
        worker=ProjectionRule(
            intentional_omission="not emitted: C=0, conservative rule."
        ),
    ),
)


def emitted_facets(projection: str) -> tuple[str, ...]:
    """Facet names this projection represents, in model order.

    Derived from the slots, so the declared truth and any consumer stay in
    step: a facet is emitted iff its rule slot carries a representation.
    """
    return tuple(
        f.name for f in FACETS if f.projection(projection).representation != UNSPECIFIED
    )


def omitted_facets(projection: str) -> tuple[str, ...]:
    """Facet names this projection deliberately does not represent."""
    return tuple(
        f.name
        for f in FACETS
        if f.projection(projection).intentional_omission != UNSPECIFIED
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
