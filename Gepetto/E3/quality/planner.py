# ---
# Header_Standard: "V1.4"
# Title: "Development Evidence Planner"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityPlanner"
# FilePath: "Gepetto/E3/quality/planner.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Deterministic fail-closed development planner for bounded T1, owner-contained T2, and global T2 evidence selection."
# DocID: "bl118-quality-planner-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""Deterministic development-only Evidence Planner."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER, EvidenceCatalog
from .catalog_devinfra import (
    DECLARED_DOCUMENTATION, DOCUMENTATION_CONSUMERS, DOCUMENTATION_ORACLE_FAMILIES,
    ELEVATED_PYTEST_PROVIDER,
)
from .contracts import (
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidencePlan,
    GateLevel,
    MemberRef,
    MemberRole,
    ObservationScope,
    PlanLifecycle,
    PlanReason,
    ProviderBatch,
    ReasonCode,
    member_is_bound,
    trigger_matches,
    selector_path,
)
from .identity import ContractError, digest_payload

_GLOBAL_TEST_INFRA = frozenset({
    "pyproject.toml", "pytest.ini", "conftest.py", ".gitignore", ".gitattributes",
})
_STRUCTURAL_COMPONENTS = frozenset({
    "adapter", "adapters", "contract", "contracts", "provider", "providers",
    "route", "routes",
})

# D26 conservative sweep, the fail-closed core of provenance. Provenance decides
# what to skip by trusting Family triggers; these are exactly the changes that can
# make that trust wrong. A catalog change can move a trigger, and a change to the
# machinery below can change what a trigger means, so both force every Family that
# carries marker-exempt evidence to count as TRIGGERED and pay full price.
_CATALOG_MODULE = "Gepetto/E3/quality/catalog"
_SWEEP_FORCING_REASONS = frozenset({ReasonCode.CATALOG_CHANGE})
_SWEEP_FORCING_PATHS = frozenset({
    "Gepetto/E3/quality/contracts.py",
    "Gepetto/E3/quality/execution.py",
    "Gepetto/E3/quality/integration.py",
    "Gepetto/E3/quality/planner.py",
})


@dataclass(frozen=True, slots=True)
class _Surface:
    path: str
    kind: ChangeKind
    introduced: bool

    def sort_key(self) -> tuple[str, str, bool]:
        return (self.path, self.kind.value, self.introduced)


def _optional_diagnostic_only(family: EvidenceFamily) -> bool:
    """Explicit non-blocking diagnostics are not an evidence-bearing mapping."""
    return bool(family.members) and all(
        not member.required and member.role is MemberRole.DIAGNOSTIC
        for member in family.members
    )


def _surfaces(changeset: ChangeSet) -> tuple[_Surface, ...]:
    surfaces: dict[tuple[str, str, bool], _Surface] = {}
    for entry in changeset.entries:
        current = _Surface(
            entry.path,
            entry.kind,
            entry.kind in (ChangeKind.ADDED, ChangeKind.RENAMED, ChangeKind.UNTRACKED),
        )
        surfaces[current.sort_key()] = current
        if entry.old_path is not None:
            old = _Surface(entry.old_path, ChangeKind.DELETED, False)
            surfaces[old.sort_key()] = old
    return tuple(sorted(surfaces.values(), key=lambda item: item.sort_key()))


def _exact_trigger(trigger: str, path: str) -> bool:
    return not trigger.endswith("/**") and trigger == path


def documentation_only(catalog: EvidenceCatalog, path: str) -> bool:
    """Positive prose declaration shared by planning and completeness proofs."""
    return (
        path in DECLARED_DOCUMENTATION
        and path not in DOCUMENTATION_ORACLE_FAMILIES
        and path not in catalog.machine_consumed_documents
    )


def _document_oracle(catalog: EvidenceCatalog, path: str) -> str | None:
    family_id = DOCUMENTATION_ORACLE_FAMILIES.get(path)
    if family_id is None:
        return None
    consumer = dict(DOCUMENTATION_CONSUMERS).get(path)
    family = catalog.family(family_id)
    required = tuple(member for member in family.members if member.required)
    if (
        path not in catalog.machine_consumed_documents
        or path in DECLARED_DOCUMENTATION
        or path in catalog.irrelevant_surfaces
        or consumer is None
        or path not in family.triggers
        or family.edge_quality not in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
        or len(required) != 1
        or required[0].id != f"pytest:{consumer}"
        or required[0].provider != PYTEST_PROVIDER
        or required[0].role is not MemberRole.ORACLE
    ):
        raise ContractError(f"validated document {path!r} has no exact dedicated oracle")
    return family_id


def _scoped_conftest(catalog: EvidenceCatalog, path: str) -> set[str] | None:
    """Derive the complete affected pytest set; opaque/ancestor selectors broaden.

    Families remain indivisible, preserving the existing plan/member contract.
    Complete ownership is required; this does not infer ownership from test names.
    """
    if not path.endswith("/conftest.py"):
        return None
    directory = path.rsplit("/", 1)[0]
    owner = catalog.owner_for_path(path)
    boundary = catalog.boundary(owner) if owner is not None else None
    if boundary is None or not boundary.complete:
        return None
    affected = set()
    for family in catalog.families:
        for member in family.members:
            if not member.required or member.provider not in ("pytest", "pytest_elevated"):
                continue
            prefix = "pytest:" if member.provider == "pytest" else "pytest-elevated:"
            if not member.id.startswith(prefix):
                return None
            selector = selector_path(member.id)
            if (
                not selector or selector.startswith(("/", "-"))
                or any(part in ("", ".", "..") for part in selector.split("/"))
                or any(char in selector for char in "\\:*?[]")
            ):
                return None
            if directory.startswith(selector + "/"):
                return None
            if selector == directory or selector.startswith(directory + "/"):
                if (
                    family.owner != owner
                    or catalog.owner_for_path(selector + "/") != owner
                    or family.id not in boundary.blocking_family_ids
                ):
                    return None
                affected.add(family.id)
    # An explicit consumer outside the derived subtree is evidence against
    # containment; do not discard it merely because the filename is conftest.
    if any(
        family.id not in affected and path in family.triggers
        for family in catalog.families
    ):
        return None
    return affected or None


def _contained_conftest_owner(catalog: EvidenceCatalog, path: str) -> str | None:
    """The complete owner a nested conftest the scoped derivation left is contained by.

    BL-147 AP-1. A conftest acts on the tests under its own directory, so a
    complete owner whose boundary holds that whole directory already executes
    every node the file can reach: completeness is exactly the promise that
    nothing collected under the prefix is unowned. Before this rule such a
    conftest went GLOBAL by filename alone -- measured, `Gepetto/M2/tests/
    conftest.py` swept 96 Families under a boundary proven complete.

    Fail-closed on everything else: the root conftest (no directory), a
    directory under no owner or an incomplete one, another owner's prefix
    nested inside the directory, and a Family outside the owner's blocking set
    that names the file -- each leaves the surface to `_special_global_reason`.
    """
    if not path.endswith("/conftest.py"):
        return None
    if _special_global_reason(path) is not ReasonCode.GLOBAL_TEST_INFRA_CHANGE:
        return None
    owner = catalog.owner_for_path(path)
    boundary = catalog.boundary(owner) if owner is not None else None
    if boundary is None or not boundary.complete:
        return None
    directory = path.rsplit("/", 1)[0] + "/"
    if any(
        other.owner != owner and prefix.startswith(directory)
        for other in catalog.owner_boundaries
        for prefix in other.path_prefixes
    ):
        return None
    if any(
        family.id not in boundary.blocking_family_ids
        and any(trigger_matches(trigger, path) for trigger in family.triggers)
        for family in catalog.families
    ):
        return None
    return owner


def _bounds_surface(family: "EvidenceFamily", path: str) -> bool:
    """Whether this Family's match ANSWERS the mapping question for `path`.

    An exact or `<prefix>/**` trigger is a statement about a place, so a Family
    carrying one maps the surface and the planner may stop looking. A `**/<glob>`
    trigger is a statement about a KIND of file wherever it lives; it adds a
    Family that has something to prove, and settles nothing about ownership.
    """
    return any(
        trigger_matches(trigger, path) and not trigger.startswith("**/")
        for trigger in family.triggers
    )


def _structural(path: str) -> bool:
    if path.startswith("Gepetto/E3/quality/"):
        return True
    components = path.split("/")
    stem = components[-1].removesuffix(".py").lower()
    return bool(
        _STRUCTURAL_COMPONENTS.intersection(component.lower() for component in components)
        or stem.endswith(("_adapter", "_contract", "_provider", "_route"))
        or stem.startswith(("adapter_", "contract_", "provider_", "route_"))
    )


# --- BL-147 AP-4 R2: the declared reason precedence ---------------------------
#
# Several reasons can match one surface. The plan records exactly one of them as
# the surface's primary reason (AC5) -- the highest in this table -- and the rest
# as `EvidencePlan.secondary_reasons`, which are diagnostic and move nothing. The
# order is data, not the order of the `if`s in `plan_development`: the loop
# collects every reason a surface earns and `resolve_primary` alone decides.
#
# Each code carries the plan shape it produces. Every GLOBAL code precedes every
# code that can produce anything else, which is what makes a secondary reason
# shape-free BY CONSTRUCTION rather than by care: whenever a lower code loses, the
# winner is already GLOBAL, and GLOBAL subsumes containment. `_rank_table`
# refuses a table that breaks this, and the tests prove the table both ways.

SHAPE_GLOBAL = "GLOBAL"
SHAPE_CONTAINMENT_OR_GLOBAL = "CONTAINMENT_OR_GLOBAL"
SHAPE_OMISSION = "OMISSION"

#: Highest precedence first. Specific-to-general: what the catalog itself or the
#: planning machinery changed, then what a declaration names as global, then what
#: is structurally new, then what nothing owns, then containment.
REASON_PRECEDENCE: tuple[tuple[ReasonCode, str], ...] = (
    (ReasonCode.CATALOG_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.SHARED_GLOBAL_SURFACE, SHAPE_GLOBAL),
    (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.STRUCTURAL_EXPANSION, SHAPE_GLOBAL),
    (ReasonCode.UNKNOWN_SEMANTIC_OWNER, SHAPE_GLOBAL),
    (ReasonCode.UNMAPPED_CHANGED_PATH, SHAPE_GLOBAL),
    (ReasonCode.INCOMPLETE_EDGE, SHAPE_CONTAINMENT_OR_GLOBAL),
    # T3 only, and never on a path: its surface is the omitted Family's id.
    (ReasonCode.DEVINFRA_ONLY_OMITTED, SHAPE_OMISSION),
)


def _rank_table(table: tuple[tuple[ReasonCode, str], ...]) -> dict[ReasonCode, int]:
    codes = [code for code, _ in table]
    if len(codes) != len(set(codes)) or set(codes) != set(ReasonCode):
        raise ContractError("reason precedence must rank every ReasonCode exactly once")
    shapes = [shape for _, shape in table]
    if any(shape not in (SHAPE_GLOBAL, SHAPE_CONTAINMENT_OR_GLOBAL, SHAPE_OMISSION) for shape in shapes):
        raise ContractError("reason precedence names an unknown plan shape")
    first_other = next(i for i, shape in enumerate(shapes) if shape != SHAPE_GLOBAL)
    if SHAPE_GLOBAL in shapes[first_other:]:
        raise ContractError(
            "reason precedence ranks a non-GLOBAL code above a GLOBAL one; a "
            "secondary reason could then change the plan shape"
        )
    return {code: rank for rank, code in enumerate(codes)}


_REASON_RANK = _rank_table(REASON_PRECEDENCE)


def resolve_primary(codes: Iterable[ReasonCode]) -> tuple[ReasonCode, tuple[ReasonCode, ...]]:
    """The primary reason and the secondaries, highest first, by the table alone."""
    ordered = sorted(set(codes), key=_REASON_RANK.__getitem__)
    if not ordered:
        raise ContractError("no reason to resolve")
    return ordered[0], tuple(ordered[1:])


@dataclass(frozen=True, slots=True)
class _Candidate:
    """One reason a surface earned, and the effect it has if it is primary.

    `owner` None is the GLOBAL fallback; a name is containment by that owner
    (which still broadens to GLOBAL after the loop if its boundary is incomplete).
    """

    code: ReasonCode
    owner: str | None = None


# --- BL-147 AP-4 R3: the classes of `Gepetto/E3/quality/**` -----------------
#
# Until AP-4 any path under the quality package was SHARED_GLOBAL_SURFACE before
# a trigger was read, so every AP of BL-147 planned GLOBAL for editing a test.
# GLOBAL is now kept for what changes gate semantics: the planning/execution
# machinery and the catalog. Tests and the two documents are bounded to the
# Families that name them. `worlds.py` feeds the catalog digest, so it is
# bounded only while the digest provably did not move. Anything else under the
# package -- a new module, or one not classified here -- stays GLOBAL.

QUALITY_ROOT = "Gepetto/E3/quality/"
QUALITY_TESTS_ROOT = "Gepetto/E3/quality/tests/"
CATALOG_MAP_PATH = "Gepetto/E3/quality/CATALOG_MAP.md"
#: The oracle that pins the catalog digest (`tests/catalog_map.py` renders it
#: into CATALOG_MAP.md; `tests/test_catalog_map.py` refuses any difference).
DIGEST_PIN_ORACLE = "Gepetto/E3/quality/tests/test_catalog_map.py"

QUALITY_CATALOG = "CATALOG"
QUALITY_MACHINERY = "MACHINERY"
QUALITY_BOUNDED = "BOUNDED"
QUALITY_DIGEST_BOUND = "DIGEST_BOUND"
QUALITY_UNKNOWN = "UNKNOWN"

_QUALITY_BOUNDED_DOCUMENTS = frozenset({
    "Gepetto/E3/quality/FACT_SHEET.md", CATALOG_MAP_PATH,
})
#: Modules that feed the catalog digest without being the catalog: bounded while
#: the digest is unchanged, CATALOG_CHANGE when it moved.
_QUALITY_DIGEST_FEEDING = frozenset({"Gepetto/E3/quality/worlds.py"})


def _catalog_module(path: str) -> bool:
    return path.startswith(_CATALOG_MODULE) and (
        path == f"{_CATALOG_MODULE}.py"
        or path.startswith(f"{_CATALOG_MODULE}/")
        or path.startswith(f"{_CATALOG_MODULE}_")
    )


def quality_surface_class(path: str) -> str | None:
    """R3's class for a path under the quality package; None outside it."""
    if not path.startswith(QUALITY_ROOT):
        return None
    if _catalog_module(path):
        return QUALITY_CATALOG
    if path in _SWEEP_FORCING_PATHS:
        return QUALITY_MACHINERY
    if path.startswith(QUALITY_TESTS_ROOT) and not path.endswith("/conftest.py"):
        return QUALITY_BOUNDED
    if path in _QUALITY_BOUNDED_DOCUMENTS:
        return QUALITY_BOUNDED
    if path in _QUALITY_DIGEST_FEEDING:
        return QUALITY_DIGEST_BOUND
    return QUALITY_UNKNOWN


def _special_global_reasons(path: str) -> tuple[ReasonCode, ...]:
    """Every path-declared GLOBAL reason for `path`, highest first."""
    # `CATALOG_CHANGE` named one file, from when the catalog was one file.
    # It has been `catalog.py` plus `catalog_devinfra`/`catalog_scoped`/
    # `catalog_shared` for several APs, and those modules are where Family
    # triggers and marker declarations actually live -- so an edit to them was
    # reported as an ordinary shared-surface change. Harmless while every GLOBAL
    # plan swept everything; not harmless once D26 lets a plan skip evidence on
    # the strength of a trigger, because the file that defines the trigger would
    # be the one change that never forces the sweep.
    codes = []
    quality = quality_surface_class(path)
    if quality == QUALITY_CATALOG:
        codes.append(ReasonCode.CATALOG_CHANGE)
    elif quality in (QUALITY_MACHINERY, QUALITY_UNKNOWN):
        codes.append(ReasonCode.SHARED_GLOBAL_SURFACE)
    if path in _GLOBAL_TEST_INFRA or path.endswith("/conftest.py"):
        codes.append(ReasonCode.GLOBAL_TEST_INFRA_CHANGE)
    return tuple(sorted(codes, key=_REASON_RANK.__getitem__))


def _special_global_reason(path: str) -> ReasonCode | None:
    """The primary path-declared GLOBAL reason, if any."""
    codes = _special_global_reasons(path)
    return codes[0] if codes else None


def _member_covers(family: EvidenceFamily, path: str) -> bool:
    """Whether a required pytest member of `family` executes the file at `path`."""
    for member in family.members:
        if not member.required or not member.id.startswith(("pytest:", "pytest-elevated:")):
            continue
        selector = selector_path(member.id)
        if path == selector or path.startswith(selector + "/"):
            return True
    return False


def _quality_bounded(
    catalog: EvidenceCatalog, surface: _Surface, changed_paths: frozenset[str],
    triggered: set[str],
) -> tuple[list[_Candidate], list[EvidenceFamily]]:
    """R3: a bounded quality surface selects the quality Families naming it.

    Named means a trigger matching the path or a required member executing it.
    Their declared edge is deliberately not consulted: `dev.quality_engine_core`
    and `dev.quality_catalog` declare INCOMPLETE/GLOBAL because the machinery and
    the catalog can change what every trigger means, and those two paths keep
    their GLOBAL through `_special_global_reasons`. For a test module or
    `worlds.py` the Families that name it are the evidence that bounds it.

    Fail-closed: nothing naming it is SHARED_GLOBAL_SURFACE; a digest-feeding
    module whose digest may have moved -- CATALOG_MAP.md changed beside it, or no
    selected member runs the digest pin -- is CATALOG_CHANGE; a new file keeps
    the STRUCTURAL_EXPANSION rule every other surface has.
    """
    path = surface.path
    families = [
        family for family in catalog.families
        if any(trigger_matches(trigger, path) for trigger in family.triggers)
        or (
            _member_covers(family, path)
            and any(
                member_is_bound(member, family_triggered=family.id in triggered)
                for member in family.members
            )
        )
    ]
    if not families:
        return [_Candidate(ReasonCode.SHARED_GLOBAL_SURFACE)], []
    if quality_surface_class(path) == QUALITY_DIGEST_BOUND and (
        CATALOG_MAP_PATH in changed_paths
        or not any(_member_covers(family, DIGEST_PIN_ORACLE) for family in families)
    ):
        return [_Candidate(ReasonCode.CATALOG_CHANGE)], []
    introduced_complete = any(
        family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
        and any(_exact_trigger(trigger, path) for trigger in family.triggers)
        for family in families
    )
    if surface.introduced and _structural(path) and not introduced_complete:
        return [_Candidate(ReasonCode.STRUCTURAL_EXPANSION)], []
    return [], families


def supplemental_only_family_ids(
    catalog: EvidenceCatalog, changeset: ChangeSet
) -> frozenset[str]:
    """Families this changeset selects WITHOUT touching a surface they map.

    A `**/<glob>` trigger adds a Family that has something to prove about a kind
    of file; it says nothing about where that file belongs. The ownership ratchet
    is the case that matters: it triggers on every `test_*.py` in the repository,
    so without this a product candidate touching its own test module would be
    read as reaching devinfra and could never omit anything -- which is nearly
    every real candidate, and would make 6.7 dead letter.

    Selected and executed all the same. Only the question "which categories does
    this candidate reach" excludes them, because that question is about surfaces.
    """
    surfaces = _surfaces(changeset)
    supplemental = set()
    for family in catalog.families:
        matched = [
            surface for surface in surfaces
            if surface.path not in catalog.irrelevant_surfaces
            and any(trigger_matches(trigger, surface.path) for trigger in family.triggers)
        ]
        if matched and not any(
            _bounds_surface(family, surface.path) for surface in matched
        ):
            supplemental.add(family.id)
    return frozenset(supplemental)


def omissible_family_ids(
    catalog: EvidenceCatalog, reached_family_ids: "frozenset[str] | set[str] | tuple[str, ...]"
) -> tuple[str, ...]:
    """The Families `master.md` 6.7 permits a candidate to omit. Fail-closed.

    6.7 lets T3 drop devinfra-only supplemental evidence when the candidate
    reaches neither devinfra nor a cross-category dependency. Three conditions,
    all necessary, and every one of them a refusal rather than a permission:

    1. **The candidate reaches product only.** Measured from what the change
       actually selected, not from the paths: a path that triggers no Family
       broadens to GLOBAL and selects all of them, so an unmapped or shared
       surface puts devinfra back in the reached set and no omission survives.
       There is deliberately no path-to-category map -- categories live on
       Families, and a surface no Family claims is exactly the surface whose
       category is unknown.
    2. **The Family is `devinfra` and its observation scope is `BOUNDED`.**
       The declaration is refutable by `tests/test_evidence_category.py`,
       never granted by it. An oracle that observes the whole repository is
       not devinfra-only, regardless of its imports.
    3. **Full pytest can narrow every required selector.** Plain pytest
       members qualify. An elevated duplicate of an ordinary selector also
       qualifies: a product-only reach does not select this devinfra Family or
       its elevated batch, and deselecting the shared selector removes the
       remaining ordinary execution. Unpaired elevated and other providers
       remain ineligible. Selector overlap with retained evidence is checked
       independently below; no privilege evidence is substituted or transferred.
    """
    reached = {
        catalog.family(family_id).evidence_category for family_id in reached_family_ids
    }
    # Fail closed on an EMPTY reach as firmly as on a devinfra one. A candidate
    # that reaches no Family has not been shown to be product-only -- it has been
    # shown to be unclassified, which 6.7 treats as `cross`. Measured the hard
    # way: while `.txt` counted as documentation, a drill candidate consisting of
    # one `.txt` file skipped every surface, reached nothing, and was read as
    # product-only.
    if not reached or reached - {EvidenceCategory.PRODUCT}:
        return ()
    return eligible_for_omission(catalog)


def eligible_for_omission(catalog: EvidenceCatalog) -> tuple[str, ...]:
    """Closure and selector-narrowing checks, independent of any candidate.

    Split out for `validate_integration_plan`: the validator holds a plan, not a
    changeset, so it cannot recompute what the candidate reached -- but it can
    and must recompute whether each Family the plan claims to have omitted was
    ever eligible to be. Without that, a forged plan could omit anything and the
    policy batch would still validate.
    """
    candidates = {
        family.id for family in catalog.families
        if family.evidence_category is EvidenceCategory.DEVINFRA
        and family.observation_scope is ObservationScope.BOUNDED
        and _full_pytest_can_narrow(family)
    }
    return _narrowable(catalog, candidates)


def _full_pytest_can_narrow(family: EvidenceFamily) -> bool:
    """Allow an unreached elevated duplicate only when its ordinary selector leaves too."""
    required = tuple(member for member in family.members if member.required)
    # Supplemental matches are excluded from product reach but still execute.
    # A paired elevated member therefore needs surface-bound triggers; otherwise
    # its separate batch could remain after Full pytest deselects the selector.
    if any(member.provider != PYTEST_PROVIDER for member in required) and any(
        trigger.startswith("**/") for trigger in family.triggers
    ):
        return False
    ordinary = {
        member.id.partition(":")[2] for member in required
        if member.provider == PYTEST_PROVIDER
    }
    return all(
        member.provider == PYTEST_PROVIDER
        or (
            member.provider == ELEVATED_PYTEST_PROVIDER
            and member.id.partition(":")[2] in ordinary
        )
        for member in required
    )


def _selectors(catalog: EvidenceCatalog, family_ids: "set[str]") -> dict[str, set[str]]:
    return {
        family_id: {
            member.id.partition(":")[2]
            for member in catalog.family(family_id).members if member.required
        }
        for family_id in family_ids
    }


def _overlaps(one: str, other: str) -> bool:
    """Whether two pytest selectors can pick up the same node.

    `--deselect` matches by node-id prefix, so a file selector swallows every
    node selector inside that file. Symmetric on purpose: it does not matter
    which side is broader, only that deselecting one would remove the other.
    """
    return (
        one == other
        or one.startswith(other + "::") or other.startswith(one + "::")
        or one.startswith(other + "/") or other.startswith(one + "/")
    )


def _narrowable(catalog: EvidenceCatalog, candidates: "set[str]") -> tuple[str, ...]:
    """The candidates whose omission can actually be executed, by fixed point.

    6.7 allows an omission only if the invocation narrows correspondingly, and
    the narrowing is `--deselect` over the omitted members' selectors. A selector
    matches by prefix, so deselecting a Family that names a whole file also
    removes any node inside that file which a RETAINED Family still binds --
    leaving that Family claimed and unexecuted. Measured on this catalog before
    the rule existed: omitting `dev.lifecycle_drill_surface` deleted nine nodes
    of `test_lifecycle_drills.py` belonging to `dev.master_guard_hooks` and
    `dev.dependency_surface_preflight`, both `cross` and both retained.
    Unnarrowable therefore means no omission, per 6.7, and the Family stays.

    A fixed point rather than one pass because dropping a Family moves it into
    the retained set, which can make a second Family unnarrowable in turn.
    """
    omitted = set(candidates)
    while True:
        retained = {
            selector
            for family_id, selectors in _selectors(
                catalog, {family.id for family in catalog.families} - omitted
            ).items()
            for selector in selectors
        }
        blocked = {
            family_id
            for family_id, selectors in _selectors(catalog, omitted).items()
            if any(
                _overlaps(selector, other)
                for selector in selectors for other in retained
            )
        }
        if not blocked:
            return tuple(sorted(omitted))
        omitted -= blocked


def _batch_id(
    provider: str,
    references: tuple[MemberRef, ...],
    context: object,
    deselected: tuple[str, ...] = (),
) -> str:
    # BL-138 AP-10 WO-B. The narrowing enters the identity only when there IS
    # one. A batch that deselects nothing is the batch that existed before this
    # WO, and giving it a new id would move every batch id in the catalog for a
    # field it does not use. When a narrowing exists it is identity-bearing: two
    # batches binding the same members but running different amounts of evidence
    # are not the same batch, and a receipt must not be reusable across them.
    payload = {
        "context": context.to_dict(),
        "members": [reference.to_dict() for reference in references],
        "provider": provider,
    }
    if deselected:
        payload["deselected"] = list(deselected)
    identity = digest_payload("provider-batch-selection-v1", payload)
    return f"batch:{identity.partition(':')[2][:20]}"


def _batches(
    catalog: EvidenceCatalog,
    family_ids: set[str],
    triggered_family_ids: set[str],
    *,
    full_pytest_substitution: bool,
) -> tuple[ProviderBatch, ...]:
    grouped: dict[tuple[str, bytes], list[MemberRef]] = {}
    contexts: dict[tuple[str, bytes], object] = {}
    for family_id in sorted(family_ids):
        family = catalog.family(family_id)
        triggered = family_id in triggered_family_ids
        for member in sorted(family.members, key=lambda item: item.id):
            # D26. A Family the GLOBAL fallback swept in was not pointed at by
            # anything; its marker-exempt evidence is therefore not claimed by
            # this plan at all -- not executed and not attested. Skipping it here
            # is what makes the claim and the execution the same set. Every other
            # member is bound exactly as before.
            if not member_is_bound(member, family_triggered=triggered):
                continue
            # D24. Substitution is a superset argument: the full run is allowed
            # to stand in for a member because it executes that member too. A
            # member whose marker the full run deselects breaks that argument --
            # the superset no longer contains it -- so it is exempted and stays
            # an ordinary pytest batch that really runs it. Never silently folded
            # in: the difference between GLOBAL costing one full run and GLOBAL
            # costing one full run plus a small standard batch is the difference
            # between attesting and pretending.
            substitutable = (
                member.provider == PYTEST_PROVIDER and not member.deselected_markers
            )
            provider = (
                FULL_PYTEST_PROVIDER
                if full_pytest_substitution and substitutable
                else member.provider
            )
            context = catalog.provider_context(provider)
            context_key = digest_payload("execution-context-v1", context.to_dict()).encode("ascii")
            key = (provider, context_key)
            grouped.setdefault(key, []).append(MemberRef(family.id, member.id))
            contexts[key] = context

    batches = []
    for key in sorted(grouped):
        provider = key[0]
        references = tuple(sorted(
            set(grouped[key]), key=lambda item: (item.family_id, item.member_id)
        ))
        context = contexts[key]
        batches.append(ProviderBatch(
            schema_version=1,
            id=_batch_id(provider, references, context),
            provider=provider,
            members=references,
            required_context=context,
        ))
    return tuple(sorted(batches, key=lambda item: item.id))


def plan_development(changeset: ChangeSet, catalog: EvidenceCatalog) -> EvidencePlan:
    """Plan bounded T1 or fail-closed T2 evidence; never emit development T3."""
    if not isinstance(changeset, ChangeSet):
        raise ContractError("planner requires a ChangeSet")
    if not isinstance(catalog, EvidenceCatalog):
        raise ContractError("planner requires a validated EvidenceCatalog")
    if changeset.catalog_digest != catalog.digest:
        raise ContractError("ChangeSet catalog_digest does not match planning catalog content")

    selected: set[str] = set()
    affected_owners: set[str] = set()
    reasons: set[PlanReason] = set()
    global_fallback = False

    surfaces = _surfaces(changeset)
    # Provenance is measured against the raw changed paths, deliberately outside
    # the selection loop below: that loop short-circuits on globally-broadening
    # surfaces before it ever looks at a trigger, and a path that broadens the
    # gate can still be the very path a Family names. `Gepetto/E3/quality/
    # execution.py` is exactly that -- SHARED_GLOBAL_SURFACE and a trigger of
    # dev.gate_evidence_verified.
    triggered: set[str] = {
        family.id
        for family in catalog.families
        for surface in surfaces
        if surface.path not in catalog.irrelevant_surfaces
        and not documentation_only(catalog, surface.path)
        and any(trigger_matches(trigger, surface.path) for trigger in family.triggers)
    }

    changed_paths = frozenset(surface.path for surface in surfaces)
    secondary: set[PlanReason] = set()
    for surface in surfaces:
        # Pre-emptive classifications. Each is a proof about the surface, not a
        # reason to broaden, so none of them enters the precedence competition:
        # a validated document's oracle, a declared irrelevance or prose file,
        # a conftest whose affected pytest set is derived, and a conftest whose
        # directory a complete owner holds entirely. The last one is what
        # GLOBAL_TEST_INFRA_CHANGE means by its absence -- "a conftest not
        # proven contained" -- which is why it is decided before that code is.
        oracle = _document_oracle(catalog, surface.path)
        if oracle is not None:
            selected.add(oracle)
            triggered.add(oracle)
            continue
        if surface.path in catalog.irrelevant_surfaces:
            continue
        # Explicit prose declarations precede broad infrastructure triggers.
        if documentation_only(catalog, surface.path):
            continue

        if surface.path.endswith("/conftest.py"):
            scoped = _scoped_conftest(catalog, surface.path)
            if scoped is not None:
                selected.update(scoped)
                triggered.update(scoped)
                continue
            contained = _contained_conftest_owner(catalog, surface.path)
            if contained is not None:
                affected_owners.add(contained)
                reasons.add(PlanReason(ReasonCode.INCOMPLETE_EDGE, surface.path))
                continue

        # R2. From here every rule adds the reasons it finds to `candidates`
        # and the Families it would select to `selections`; nothing decides
        # until `resolve_primary` has seen them all.
        special = _special_global_reasons(surface.path)
        candidates = [_Candidate(code) for code in special]
        selections: list[EvidenceFamily] = []

        if not special and quality_surface_class(surface.path) in (
            QUALITY_BOUNDED, QUALITY_DIGEST_BOUND,
        ):
            found, selections = _quality_bounded(catalog, surface, changed_paths, triggered)
            candidates.extend(found)
        else:
            matching = tuple(
                family for family in catalog.families
                if any(trigger_matches(trigger, surface.path) for trigger in family.triggers)
            )
            # BL-138 AP-10 WO-B. A `**/<glob>` trigger says "this Family has
            # something to prove about any file named like that", NOT "this Family
            # maps this path". The distinction is load-bearing: without it the
            # ownership ratchet, whose trigger matches every `test_*.py` in the
            # repository, would answer the mapping question for all of them and
            # DISPLACE the owner's evidence. Measured before the split existed:
            # `Gepetto/M2/tests/test_profiles.py` planned `['dev.ownership_ratchet']`
            # alone, having silently dropped the M2 containment it used to get.
            #
            # Supplemental Families are therefore selected on their own merits and
            # then stood down: the surface carries on to its real owner exactly as if
            # they had not matched.
            supplemental = tuple(
                family for family in matching
                if not _bounds_surface(family, surface.path)
            )
            bounding = tuple(family for family in matching if family not in supplemental)

            def _account(family: EvidenceFamily) -> _Candidate | None:
                """None when the Family's edge bounds the surface; else why not."""
                if family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE):
                    return None
                if family.owner == "Shared" or family.fallback == "GLOBAL":
                    return _Candidate(ReasonCode.SHARED_GLOBAL_SURFACE)
                boundary = catalog.boundary(family.owner)
                if boundary is None:
                    return _Candidate(ReasonCode.UNKNOWN_SEMANTIC_OWNER)
                if boundary.complete:
                    return _Candidate(ReasonCode.INCOMPLETE_EDGE, family.owner)
                return _Candidate(ReasonCode.INCOMPLETE_EDGE)

            for family in supplemental:
                found = _account(family)
                if found is None:
                    selections.append(family)
                else:
                    candidates.append(found)

            if bounding:
                introduced_complete = any(
                    family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
                    and any(_exact_trigger(trigger, surface.path) for trigger in family.triggers)
                    for family in bounding
                )
                structural = (
                    surface.introduced and _structural(surface.path) and not introduced_complete
                )
                if structural:
                    candidates.append(_Candidate(ReasonCode.STRUCTURAL_EXPANSION))
                for family in bounding:
                    found = _account(family)
                    if found is not None:
                        candidates.append(found)
                    elif not structural:
                        # A structural expansion sweeps; its bounding Families
                        # still report why they could not bound, never select.
                        selections.append(family)
            else:
                owner = catalog.owner_for_path(surface.path)
                if surface.introduced and _structural(surface.path):
                    candidates.append(_Candidate(ReasonCode.STRUCTURAL_EXPANSION))
                if owner is not None:
                    candidates.append(_Candidate(ReasonCode.INCOMPLETE_EDGE, owner))
                else:
                    candidates.append(_Candidate(ReasonCode.UNMAPPED_CHANGED_PATH))

        if special:
            # A path-declared GLOBAL surface selects nothing on its own account;
            # its trigger matches above only report, as secondaries.
            selections = []
        for family in selections:
            if not _optional_diagnostic_only(family) and not any(
                member_is_bound(member, family_triggered=True) for member in family.members
            ):
                raise ContractError(f"mapping {surface.path!r} selects zero executable members in {family.id!r}")
            selected.add(family.id)

        if candidates:
            primary, others = resolve_primary(candidate.code for candidate in candidates)
            reasons.add(PlanReason(primary, surface.path))
            secondary.update(PlanReason(code, surface.path) for code in others)
            # Only the primary acts. The table guarantees a losing code never
            # outranks GLOBAL, so this is the shape the union of effects had.
            for candidate in candidates:
                if candidate.code is not primary:
                    continue
                if candidate.owner is None:
                    global_fallback = True
                else:
                    affected_owners.add(candidate.owner)

    if not global_fallback and affected_owners:
        for owner in sorted(affected_owners):
            boundary = catalog.boundary(owner)
            if boundary is None or not boundary.complete:
                global_fallback = True
                break

    # The conservative sweep. Reason- and path-based, evaluated once the reasons
    # are known: if the catalog or the planning machinery itself moved, no trigger
    # is trustworthy enough to skip on, so every Family carrying marker-exempt
    # evidence counts as TRIGGERED and its matrix runs.
    if any(reason.code in _SWEEP_FORCING_REASONS for reason in reasons) or any(
        surface.path in _SWEEP_FORCING_PATHS for surface in surfaces
    ):
        triggered |= {
            family.id for family in catalog.families
            if any(member.required and member.deselected_markers for member in family.members)
        }

    if global_fallback:
        selected = {family.id for family in catalog.families}
        level = GateLevel.T2
    elif affected_owners:
        for owner in sorted(affected_owners):
            boundary = catalog.boundary(owner)
            if boundary is None or not boundary.complete:
                raise ContractError(f"known owner {owner!r} has no complete containment boundary")
            if not any(
                member_is_bound(member, family_triggered=family_id in triggered)
                for family_id in boundary.blocking_family_ids
                for member in catalog.family(family_id).members
            ):
                raise ContractError(f"owner mapping {owner!r} selects zero executable members")
            selected.update(boundary.blocking_family_ids)
            selected.update(boundary.peer_family_ids)
        level = GateLevel.T2
    else:
        level = GateLevel.T1

    triggered &= selected
    batches = _batches(catalog, selected, triggered, full_pytest_substitution=global_fallback)
    if not batches and not (
        level is GateLevel.T1 and selected
        and all(_optional_diagnostic_only(catalog.family(family_id)) for family_id in selected)
    ) and any(
        surface.path not in catalog.irrelevant_surfaces
        and not documentation_only(catalog, surface.path)
        for surface in surfaces
    ):
        raise ContractError("non-documentation mapping selects zero executable members")
    return EvidencePlan.create(
        requested_gate=level,
        lifecycle=PlanLifecycle.DEVELOPMENT,
        source_identity=changeset.development_identity,
        catalog_digest=catalog.digest,
        family_ids=tuple(sorted(selected)),
        triggered_family_ids=tuple(sorted(triggered)),
        reasons=tuple(sorted(reasons, key=lambda item: item.sort_key())),
        batches=batches,
        secondary_reasons=tuple(sorted(secondary, key=lambda item: item.sort_key())),
    )
