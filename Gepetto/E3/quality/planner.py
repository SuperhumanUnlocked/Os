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
from .contracts import (
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    EvidencePlan,
    GateLevel,
    MemberRef,
    PlanLifecycle,
    PlanReason,
    ProviderBatch,
    ReasonCode,
)
from .identity import ContractError, digest_payload

_GLOBAL_TEST_INFRA = frozenset({
    ".coveragerc", "pyproject.toml", "pytest.ini",
})
_STRUCTURAL_COMPONENTS = frozenset({
    "adapter", "adapters", "contract", "contracts", "provider", "providers",
    "route", "routes",
})


@dataclass(frozen=True, slots=True)
class _Surface:
    path: str
    kind: ChangeKind
    introduced: bool

    def sort_key(self) -> tuple[str, str, bool]:
        return (self.path, self.kind.value, self.introduced)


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


def _trigger_matches(trigger: str, path: str) -> bool:
    if trigger.endswith("/**"):
        return path.startswith(trigger[:-2])
    return path == trigger


def _exact_trigger(trigger: str, path: str) -> bool:
    return not trigger.endswith("/**") and trigger == path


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
    if (
        path == "Gepetto/E3/quality/catalog.py"
        or path.startswith("Gepetto/E3/quality/catalog/")
    ):
        return ReasonCode.CATALOG_CHANGE
    if path.startswith("Gepetto/E3/quality/"):
        return ReasonCode.SHARED_GLOBAL_SURFACE
    if path in _GLOBAL_TEST_INFRA or path.endswith("/conftest.py"):
        return ReasonCode.GLOBAL_TEST_INFRA_CHANGE
    return None


def _batch_id(provider: str, references: tuple[MemberRef, ...], context: object) -> str:
    identity = digest_payload(
        "provider-batch-selection-v1",
        {
            "context": context.to_dict(),
            "members": [reference.to_dict() for reference in references],
            "provider": provider,
        },
    )
    return f"batch:{identity.partition(':')[2][:20]}"


def _batches(
    catalog: EvidenceCatalog,
    family_ids: set[str],
    *,
    full_pytest_substitution: bool,
) -> tuple[ProviderBatch, ...]:
    grouped: dict[tuple[str, bytes], list[MemberRef]] = {}
    contexts: dict[tuple[str, bytes], object] = {}
    for family_id in sorted(family_ids):
        family = catalog.family(family_id)
        for member in sorted(family.members, key=lambda item: item.id):
            if not member.required:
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

    for surface in _surfaces(changeset):
        if surface.path in catalog.irrelevant_surfaces:
            continue

        special = _special_global_reason(surface.path)
        if special is not None:
            reasons.add(PlanReason(special, surface.path))
            global_fallback = True
            continue

        matching = tuple(
            family for family in catalog.families
            if any(_trigger_matches(trigger, surface.path) for trigger in family.triggers)
        )
        if matching:
            introduced_complete = any(
                family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE)
                and any(_exact_trigger(trigger, surface.path) for trigger in family.triggers)
                for family in matching
            )
            if surface.introduced and _structural(surface.path) and not introduced_complete:
                reasons.add(PlanReason(ReasonCode.STRUCTURAL_EXPANSION, surface.path))
                global_fallback = True
                continue

            for family in matching:
                if family.edge_quality in (EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE):
                    selected.add(family.id)
                    continue
                if family.owner == "Shared" or family.fallback == "GLOBAL":
                    reasons.add(PlanReason(ReasonCode.SHARED_GLOBAL_SURFACE, surface.path))
                    global_fallback = True
                    continue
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

    if global_fallback:
        selected = {family.id for family in catalog.families}
        level = GateLevel.T2
    elif affected_owners:
        for owner in sorted(affected_owners):
            boundary = catalog.boundary(owner)
            if boundary is None or not boundary.complete:
                raise ContractError(f"known owner {owner!r} has no complete containment boundary")
            selected.update(boundary.blocking_family_ids)
            selected.update(boundary.peer_family_ids)
        level = GateLevel.T2
    else:
        level = GateLevel.T1

    return EvidencePlan.create(
        requested_gate=level,
        lifecycle=PlanLifecycle.DEVELOPMENT,
        source_identity=changeset.development_identity,
        catalog_digest=catalog.digest,
        family_ids=tuple(sorted(selected)),
        reasons=tuple(sorted(reasons, key=lambda item: item.sort_key())),
        batches=_batches(
            catalog,
            selected,
            full_pytest_substitution=global_fallback,
        ),
    )
