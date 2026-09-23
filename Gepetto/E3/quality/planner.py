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


def _special_global_reason(path: str) -> ReasonCode | None:
    # `CATALOG_CHANGE` named one file, from when the catalog was one file.
    # It has been `catalog.py` plus `catalog_devinfra`/`catalog_scoped`/
    # `catalog_shared` for several APs, and those modules are where Family
    # triggers and marker declarations actually live -- so an edit to them was
    # reported as an ordinary shared-surface change. Harmless while every GLOBAL
    # plan swept everything; not harmless once D26 lets a plan skip evidence on
    # the strength of a trigger, because the file that defines the trigger would
    # be the one change that never forces the sweep.
    if path.startswith(_CATALOG_MODULE) and (
        path == f"{_CATALOG_MODULE}.py"
        or path.startswith(f"{_CATALOG_MODULE}/")
        or path.startswith(f"{_CATALOG_MODULE}_")
    ):
        return ReasonCode.CATALOG_CHANGE
    if path.startswith("Gepetto/E3/quality/"):
        return ReasonCode.SHARED_GLOBAL_SURFACE
    if path in _GLOBAL_TEST_INFRA or path.endswith("/conftest.py"):
        return ReasonCode.GLOBAL_TEST_INFRA_CHANGE
    return None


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

    for surface in surfaces:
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

        special = _special_global_reason(surface.path)
        if special is not None:
            reasons.add(PlanReason(special, surface.path))
            global_fallback = True
            continue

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

        def _account(family: object) -> None:
            """Select the Family, or record why its edge cannot bound anything."""
            nonlocal global_fallback
            if family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE):
                if not _optional_diagnostic_only(family) and not any(
                    member_is_bound(member, family_triggered=True) for member in family.members
                ):
                    raise ContractError(f"mapping {surface.path!r} selects zero executable members in {family.id!r}")
                selected.add(family.id)
                return
            if family.owner == "Shared" or family.fallback == "GLOBAL":
                reasons.add(PlanReason(ReasonCode.SHARED_GLOBAL_SURFACE, surface.path))
                global_fallback = True
                return
            boundary = catalog.boundary(family.owner)
            if boundary is None:
                reasons.add(PlanReason(ReasonCode.UNKNOWN_SEMANTIC_OWNER, surface.path))
                global_fallback = True
            elif boundary.complete:
                affected_owners.add(family.owner)
                reasons.add(PlanReason(ReasonCode.INCOMPLETE_EDGE, surface.path))
            else:
                reasons.add(PlanReason(ReasonCode.INCOMPLETE_EDGE, surface.path))
                global_fallback = True

        for family in supplemental:
            _account(family)

        if bounding:
            introduced_complete = any(
                family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
                and any(_exact_trigger(trigger, surface.path) for trigger in family.triggers)
                for family in bounding
            )
            if surface.introduced and _structural(surface.path) and not introduced_complete:
                reasons.add(PlanReason(ReasonCode.STRUCTURAL_EXPANSION, surface.path))
                global_fallback = True
                continue

            for family in bounding:
                _account(family)
            continue

        owner = catalog.owner_for_path(surface.path)
        if surface.introduced and _structural(surface.path):
            reasons.add(PlanReason(ReasonCode.STRUCTURAL_EXPANSION, surface.path))
            global_fallback = True
        elif owner is not None:
            affected_owners.add(owner)
            reasons.add(PlanReason(ReasonCode.INCOMPLETE_EDGE, surface.path))
        else:
            reasons.add(PlanReason(ReasonCode.UNMAPPED_CHANGED_PATH, surface.path))
            global_fallback = True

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
    )
