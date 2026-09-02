# ---
# Header_Standard: "V1.4"
# Title: "E3 M2 Evidence Catalog Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.M2CatalogTests"
# FilePath: "Gepetto/E3/quality/tests/test_m2_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Frozen twenty-Family M2 catalog proofs for ownership, evidence, containment, planning, and deterministic identity."
# DocID: "bl118-e3-m2-catalog-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Adversarial proofs for the frozen M² evidence catalog."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    M2_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    ExecutionContext,
    GateLevel,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    representative_catalog,
    serialize,
)
from Gepetto.E3.quality.tests import assert_global_substitution_shape

EXPECTED_M2_IDS = (
    "m2.action_vocabulary",
    "m2.routing",
    "m2.batch_preflight",
    "m2.poll_projection",
    "m2.confirmation_lifecycle",
    "m2.result_wire_contracts",
    "m2.sessions",
    "m2.displaced_s1_evidence",
    "m2.governance_bundle",
    "m2.s2_forwarding",
    "m2.s5_forwarding",
    "m2.component_journey",
    "m2.caller_gate",
    "m2.correlation",
    "m2.result_capture",
    "m2.execute_dto",
    "m2.profile_dto",
    "m2.config_dynamic_endpoint",
    "m2.discovery",
    "m2.thin_boundary_sentinel",
    "m2.result_store_durability",
    "m2.validation_outcome",
    "m2.worker_policy_actions",
    "m2.instance_selection",
)


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return representative_catalog(context())


def entry(
    path: str,
    *,
    kind: ChangeKind = ChangeKind.MODIFIED,
    old_path: str | None = None,
) -> SnapshotEntry:
    deleted = kind is ChangeKind.DELETED
    return SnapshotEntry(
        path=path,
        area=SnapshotArea.WORKTREE,
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:m2",
        head_identity="head:m2",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


def complete_m2_boundary(catalog: EvidenceCatalog) -> EvidenceCatalog:
    return EvidenceCatalog(
        catalog.schema_version,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == "M2" else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
    )


class TestM2Families:
    def test_exact_frozen_twenty_family_set_and_semantic_owners(self, catalog):
        # Twenty until BL-138 AP-3b WO-9 closed the ownership gap with four
        # more: 119 of M2's 634 collected nodes were claimed by no required
        # member. Gap closure only -- the boundary is still `complete=False`.
        assert M2_FAMILY_IDS == EXPECTED_M2_IDS
        assert len(M2_FAMILY_IDS) == len(set(M2_FAMILY_IDS)) == 24
        assert all(catalog.family(family_id).owner == "M2" for family_id in M2_FAMILY_IDS)
        assert {family.owner for family in catalog.families} == {"S1", "M2", "E3", "EC.Bootstrap", "EC.Registry", "EC.Router", "Gepetto.Config", "EC.WorkerBee", "EC.DeviceAgents", "MK", "EC.Contracts"}

    def test_every_required_member_resolves_to_existing_evidence(self, catalog):
        for family_id in M2_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.property
            assert family.triggers
            required = tuple(member for member in family.members if member.required)
            assert required
            for member in required:
                assert member.provider == "pytest"
                selector = member.id.removeprefix("pytest:")
                evidence_path = selector.split("::", 1)[0]
                # File, directory, or `<file>::<test>` node id -- the same three
                # shapes `test_devinfra_catalog.py` accepts for the scoped
                # Families. `is_file` until BL-138 AP-3b WO-9, when
                # `m2.result_store_durability` took the whole
                # `flow/stores/tests` directory as one member so a store test
                # added later is covered without a catalog edit.
                assert Path(evidence_path).exists(), (family.id, member.id)

    def test_displaced_s1_evidence_retains_m2_ownership(self, catalog):
        family = catalog.family("m2.displaced_s1_evidence")
        assert family.owner == "M2"
        assert any("Gepetto/EC/file_service/" in trigger for trigger in family.triggers)
        assert all(
            "Gepetto/EC/file_service/" in member.id
            for member in family.members if member.required
        )

    def test_m2_boundary_is_incomplete_and_contains_every_m2_owned_family(self, catalog):
        boundary = catalog.boundary("M2")
        assert boundary is not None
        assert boundary.complete is False
        assert boundary.path_prefixes == ("Gepetto/M2/",)
        assert boundary.blocking_family_ids == tuple(sorted(
            family.id for family in catalog.families if family.owner == "M2"
        ))
        assert set(M2_FAMILY_IDS).issubset(boundary.blocking_family_ids)
        assert boundary.peer_family_ids == ()


class TestM2Planning:
    def test_bounded_complete_change_selects_exact_family(self, catalog):
        plan = plan_development(changeset(
            catalog, entry("Gepetto/M2/flow/action_registry.py")
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("m2.action_vocabulary",)
        assert plan.reasons == ()

    def test_two_bounded_families_select_exact_union(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py"),
            entry("Gepetto/M2/caller_gate.py"),
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("m2.action_vocabulary", "m2.caller_gate")
        refs = {
            (reference.family_id, reference.member_id)
            for batch in plan.batches for reference in batch.members
        }
        assert {family_id for family_id, _ in refs} == set(plan.family_ids)

    def test_incomplete_relation_broadens_to_global_full_pytest(self, catalog):
        path = "Gepetto/M2/flow/operation_router.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.INCOMPLETE_EDGE, path),
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, plan)

    def test_owner_containment_requires_complete_m2_boundary(self, catalog):
        path = "Gepetto/M2/legacy_internal.py"
        incomplete = plan_development(changeset(catalog, entry(path)), catalog)
        assert incomplete.requested_gate is GateLevel.T2
        assert set(incomplete.family_ids) == {family.id for family in catalog.families}
        assert {batch.provider for batch in incomplete.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, incomplete)

        complete = complete_m2_boundary(catalog)
        contained = plan_development(changeset(complete, entry(path)), complete)
        assert contained.requested_gate is GateLevel.T2
        assert set(contained.family_ids) == set(complete.boundary("M2").blocking_family_ids)
        assert {batch.provider for batch in contained.batches} == {"pytest"}

    def test_unmapped_and_structural_m2_additions_fail_closed(self, catalog):
        unmapped_path = "Gepetto/M2/new_module.py"
        unmapped = plan_development(changeset(catalog, entry(unmapped_path)), catalog)
        assert unmapped.requested_gate is GateLevel.T2
        assert {batch.provider for batch in unmapped.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, unmapped)
        assert tuple(reason.code for reason in unmapped.reasons) == (ReasonCode.INCOMPLETE_EDGE,)

        structural_path = "Gepetto/M2/flow/new_provider.py"
        structural = plan_development(changeset(
            catalog, entry(structural_path, kind=ChangeKind.ADDED)
        ), catalog)
        assert structural.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in structural.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
        assert {batch.provider for batch in structural.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, structural)

    def test_delete_and_rename_of_mapped_surfaces_remain_covered(self, catalog):
        deleted = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py", kind=ChangeKind.DELETED),
        ), catalog)
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == ("m2.action_vocabulary",)

        renamed = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/M2/flow/tests/test_action_registry.py",
                kind=ChangeKind.RENAMED,
                old_path="Gepetto/M2/flow/action_registry.py",
            ),
        ), catalog)
        assert renamed.requested_gate is GateLevel.T1
        assert renamed.family_ids == ("m2.action_vocabulary",)


class TestM2CatalogInvariants:
    def test_s1_boundary_does_not_regress(self, catalog):
        boundary = catalog.boundary("S1")
        assert boundary.complete is False
        assert len(boundary.blocking_family_ids) == 15
        assert boundary.blocking_family_ids == tuple(sorted(
            family.id for family in catalog.families if family.owner == "S1"
        ))
        assert not set(M2_FAMILY_IDS).intersection(boundary.blocking_family_ids)

    def test_reordered_catalog_and_changeset_preserve_catalog_and_plan_identity(self, catalog):
        reordered = EvidenceCatalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
        )
        assert serialize(reordered) == serialize(catalog)
        assert reordered.digest == catalog.digest
        forward = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py"),
            entry("Gepetto/M2/caller_gate.py"),
        ), catalog)
        reverse = plan_development(changeset(
            reordered,
            entry("Gepetto/M2/caller_gate.py"),
            entry("Gepetto/M2/flow/action_registry.py"),
        ), reordered)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_m2_metadata_mutation_changes_catalog_and_plan_identity(self, catalog):
        target = catalog.family("m2.action_vocabulary")
        mutated_family = replace(target, property=target.property + " Mutated.")
        mutated = EvidenceCatalog(
            catalog.schema_version,
            tuple(mutated_family if family.id == target.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
        )
        assert mutated.digest != catalog.digest
        path = "Gepetto/M2/flow/action_registry.py"
        assert plan_development(changeset(catalog, entry(path)), catalog).plan_digest != (
            plan_development(changeset(mutated, entry(path)), mutated).plan_digest
        )

    def test_duplicate_family_and_unknown_boundary_reference_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family"):
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
            )

        boundaries = tuple(
            replace(
                boundary,
                blocking_family_ids=boundary.blocking_family_ids + ("m2.unknown",),
            ) if boundary.owner == "M2" else boundary
            for boundary in catalog.owner_boundaries
        )
        with pytest.raises(ContractError, match="unknown Families"):
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families,
                catalog.provider_contexts,
                boundaries,
                catalog.irrelevant_surfaces,
            )
