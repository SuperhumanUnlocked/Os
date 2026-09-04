# ---
# Header_Standard: "V1.4"
# Title: "Development Evidence Planner Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityPlannerTests"
# FilePath: "Gepetto/E3/quality/tests/test_quality_planner.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Adversarial deterministic T1 selection, owner/global T2 fallback, structural expansion, catalog binding, and lossless batching proofs."
# DocID: "bl118-quality-planner-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Adversarial tests for the deterministic development Evidence Planner."""

from __future__ import annotations

from dataclasses import replace

import pytest

from Gepetto.E3.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    OwnerBoundary,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderContext,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    representative_catalog,
    serialize,
)
from Gepetto.E3.quality.tests import (
    assert_global_substitution_shape,
    marker_exempt_members,
)


def execution_context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
        target_identity=None,
    )


def snapshot_entry(
    path: str,
    *,
    kind: ChangeKind = ChangeKind.MODIFIED,
    area: SnapshotArea = SnapshotArea.WORKTREE,
    old_path: str | None = None,
) -> SnapshotEntry:
    deleted = kind is ChangeKind.DELETED
    return SnapshotEntry(
        path=path,
        area=area,
        kind=kind,
        content_digest=None if deleted else digest_content(f"content:{path}".encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:planner",
        head_identity="head:planner",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return representative_catalog(execution_context())


def reason_pairs(plan):
    return tuple((reason.code, reason.affected_surface) for reason in plan.reasons)


def batches_for(plan, provider: str):
    return tuple(batch for batch in plan.batches if batch.provider == provider)


def with_complete_boundary(catalog: EvidenceCatalog, owner: str) -> EvidenceCatalog:
    return EvidenceCatalog(
        1,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == owner else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


class TestBoundedSelection:
    def test_bounded_mapped_change_is_t1(self, catalog):
        change = changeset(catalog, snapshot_entry("Gepetto/EC/file_service/path_resolver.py"))
        plan = plan_development(change, catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.lifecycle is PlanLifecycle.DEVELOPMENT
        assert plan.family_ids == ("s1.workspace_path_containment",)
        assert plan.reasons == ()
        # BL-138 AP-3c WO-4: the Family gained three WIRING consumers, because a
        # bounded plan over 19 nodes ran 1 of `path_resolver.py`'s 4 direct
        # consumers. The property here is that a bounded plan binds exactly the
        # Family's own members -- no more, and now no fewer.
        assert tuple(
            (ref.family_id, ref.member_id) for batch in plan.batches for ref in batch.members
        ) == tuple(
            ("s1.workspace_path_containment", member.id)
            for member in sorted(
                catalog.family("s1.workspace_path_containment").members,
                key=lambda item: item.id,
            )
        )
        assert len(plan.batches[0].members) == 4

    def test_multiple_bounded_families_form_complete_union_without_duplicates(self, catalog):
        change = changeset(
            catalog,
            snapshot_entry("Gepetto/EC/file_service/path_resolver.py"),
            snapshot_entry("Gepetto/E3/devtools/provenance.py"),
            snapshot_entry("Gepetto/EC/file_service/tests/test_path_resolver.py"),
        )
        plan = plan_development(change, catalog)
        assert plan.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: the third path is a `test_*.py`, so the ownership
        # ratchet joins the union. Still bounded, still no duplicates, which is
        # what this test is for.
        assert plan.family_ids == (
            "dev.lane_provenance", "dev.ownership_ratchet",
            "s1.workspace_path_containment",
        )
        references = [
            (ref.family_id, ref.member_id) for batch in plan.batches for ref in batch.members
        ]
        assert references == [
            ("dev.lane_provenance",
             "pytest:Gepetto/E3/devtools/tests/test_provenance.py"),
            # BL-138 AP-10 WO-B. One member, and it is the ratchet's own oracle:
            # the Family it belongs to proves ownership of collected nodes, so a
            # changeset naming a `test_*.py` binds it too.
            ("dev.ownership_ratchet",
             "pytest:Gepetto/E3/devtools/tests/test_ownership_ratchet.py"),
        ] + [
            ("s1.workspace_path_containment", member.id)
            for member in sorted(
                catalog.family("s1.workspace_path_containment").members,
                key=lambda item: item.id,
            )
        ]
        assert len(references) == len(set(references))
        assert len(plan.batches) == 1

    def test_known_irrelevant_neighbor_selects_no_extra_family(self, catalog):
        plan = plan_development(changeset(
            catalog,
            snapshot_entry("Gepetto/EC/file_service/path_resolver.py"),
            snapshot_entry("Gepetto/EC/file_service/README.md"),
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("s1.workspace_path_containment",)


class TestContainment:
    def test_representative_incomplete_owner_boundary_uses_global_full_pytest(self, catalog):
        path = "Gepetto/EC/file_service/legacy_internal.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert catalog.boundary("S1").complete is False
        full = batches_for(plan, "full_pytest")
        assert len(full) == 1
        assert_global_substitution_shape(catalog, plan)

    def test_custom_complete_owner_boundary_uses_owner_containment_without_full_pytest(
        self, catalog
    ):
        complete = with_complete_boundary(catalog, "S1")
        path = "Gepetto/EC/file_service/legacy_internal.py"
        plan = plan_development(changeset(complete, snapshot_entry(path)), complete)
        assert plan.requested_gate is GateLevel.T2
        boundary = complete.boundary("S1")
        assert plan.family_ids == tuple(sorted(
            boundary.blocking_family_ids + boundary.peer_family_ids
        ))
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert not batches_for(plan, "full_pytest")
        ordinary = batches_for(plan, "pytest")
        assert len(ordinary) == 1
        references = {
            (ref.family_id, ref.member_id) for batch in ordinary for ref in batch.members
        }
        expected = {
            (family_id, member.id)
            for family_id in plan.family_ids
            for member in complete.family(family_id).members
            if member.required and member.provider == "pytest"
        }
        assert references == expected

    def test_unmapped_path_uses_global_fallback(self, catalog):
        path = "Gepetto/new_unknown.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert reason_pairs(plan) == ((ReasonCode.UNMAPPED_CHANGED_PATH, path),)
        assert len(batches_for(plan, "full_pytest")) == 1
        full_references = {
            (ref.family_id, ref.member_id)
            for ref in batches_for(plan, "full_pytest")[0].members
        }
        # D24. Every required pytest member the full run really executes, and
        # only those: a member declaring a marker the run deselects is not a
        # member the run can stand in for, so it is subtracted here and proven
        # present on its own batch instead.
        expected_references = {
            (family.id, member.id)
            for family in catalog.families
            for member in family.members
            if member.required and member.provider == "pytest"
        } - marker_exempt_members(catalog)
        assert full_references == expected_references
        assert_global_substitution_shape(catalog, plan)

    def test_incomplete_shared_surface_uses_global_fallback(self, catalog):
        path = "Gepetto/EC/contracts/tool_catalog.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.SHARED_GLOBAL_SURFACE, path),)
        assert len(batches_for(plan, "full_pytest")) == 1

    def test_unknown_semantic_owner_uses_global_fallback(self, catalog):
        raw = catalog.families[0].to_dict() | {
            "id": "mystery.family",
            "owner": "Mystery",
            "triggers": ["Gepetto/mystery.py"],
            "edge_quality": "INCOMPLETE",
            "fallback": "OWNER:Mystery",
        }
        mystery = EvidenceFamily.from_dict(raw)
        custom = EvidenceCatalog(
            1,
            catalog.families + (mystery,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        path = "Gepetto/mystery.py"
        plan = plan_development(changeset(custom, snapshot_entry(path)), custom)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.UNKNOWN_SEMANTIC_OWNER, path),)
        assert len(batches_for(plan, "full_pytest")) == 1

    @pytest.mark.parametrize(
        ("path", "code"),
        [
            ("pytest.ini", ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
            ("Gepetto/E3/quality/planner.py", ReasonCode.SHARED_GLOBAL_SURFACE),
            ("Gepetto/E3/quality/catalog.py", ReasonCode.CATALOG_CHANGE),
            ("Gepetto/E3/quality/catalog/new.py", ReasonCode.CATALOG_CHANGE),
        ],
    )
    def test_specific_global_surfaces_explain_fallback(self, catalog, path, code):
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((code, path),)
        assert len(batches_for(plan, "full_pytest")) == 1


class TestChangeKindsAndExpansion:
    @pytest.mark.parametrize(
        ("entry", "expected_gate", "expected_reason_surface"),
        [
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.ADDED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.DELETED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.UNTRACKED,
                    area=SnapshotArea.UNTRACKED,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.RENAMED,
                    area=SnapshotArea.INDEX,
                    old_path="Gepetto/EC/file_service/old_resolver.py",
                ),
                GateLevel.T2,
                "Gepetto/EC/file_service/old_resolver.py",
            ),
        ],
    )
    def test_add_delete_rename_and_untracked_are_classified(
        self, catalog, entry, expected_gate, expected_reason_surface
    ):
        plan = plan_development(changeset(catalog, entry), catalog)
        assert plan.requested_gate is expected_gate
        if expected_reason_surface is None:
            assert plan.reasons == ()
        else:
            assert expected_reason_surface in {
                reason.affected_surface for reason in plan.reasons
            }

    def test_structural_expansion_cannot_inherit_parent_completeness(self, catalog):
        path = "Gepetto/EC/file_service/adapters/new_adapter.py"
        plan = plan_development(changeset(catalog, snapshot_entry(
            path, kind=ChangeKind.ADDED, area=SnapshotArea.INDEX,
        )), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.STRUCTURAL_EXPANSION, path),)
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert len(batches_for(plan, "full_pytest")) == 1
        assert_global_substitution_shape(catalog, plan)


class TestDeterminismAndValidation:
    def test_boundary_completeness_round_trips_and_changes_catalog_digest(self, catalog):
        complete = with_complete_boundary(catalog, "S1")
        restored = EvidenceCatalog.from_dict(complete.to_dict())
        assert catalog.boundary("S1").complete is False
        assert restored.boundary("S1").complete is True
        assert catalog.digest != complete.digest
        assert serialize(restored) == serialize(complete)

    def test_reason_order_and_changed_entry_order_are_deterministic(self, catalog):
        first = snapshot_entry("Gepetto/z_unknown.py")
        second = snapshot_entry("pytest.ini")
        forward = plan_development(changeset(catalog, first, second), catalog)
        reverse = plan_development(changeset(catalog, second, first), catalog)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest
        assert reason_pairs(forward) == (
            (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, "pytest.ini"),
            (ReasonCode.UNMAPPED_CHANGED_PATH, "Gepetto/z_unknown.py"),
        )

    def test_reordered_catalog_is_identical(self, catalog):
        reordered = EvidenceCatalog(
            1,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert reordered.digest == catalog.digest
        path = "Gepetto/EC/file_service/path_resolver.py"
        left = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        right = plan_development(changeset(reordered, snapshot_entry(path)), reordered)
        assert serialize(left) == serialize(right)

    def test_catalog_mutation_changes_plan_identity(self, catalog):
        original = catalog.families[0]
        mutated_family = EvidenceFamily.from_dict(
            original.to_dict() | {"property": original.property + " Mutated."}
        )
        mutated = EvidenceCatalog(
            1,
            tuple(mutated_family if family.id == original.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        path = original.triggers[0]
        old_plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog)
        new_plan = plan_development(changeset(mutated, snapshot_entry(path)), mutated)
        assert catalog.digest != mutated.digest
        assert old_plan.plan_digest != new_plan.plan_digest

    def test_catalog_digest_mismatch_fails_closed(self, catalog):
        foreign = representative_catalog(replace(execution_context(), execution_owner="other"))
        change = changeset(catalog, snapshot_entry("Gepetto/E3/devtools/provenance.py"))
        with pytest.raises(ContractError, match="does not match"):
            plan_development(change, foreign)

    def test_global_fallback_without_full_pytest_provider_fails_closed(self, catalog):
        without_full = EvidenceCatalog(
            1,
            catalog.families,
            tuple(
                context for context in catalog.provider_contexts
                if context.provider != "full_pytest"
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        with pytest.raises(ContractError, match="full_pytest"):
            plan_development(
                changeset(without_full, snapshot_entry("Gepetto/unmapped.py")),
                without_full,
            )

    def test_non_pytest_members_remain_separate_during_full_substitution(self, catalog):
        s1 = catalog.family("s1.workspace_path_containment")
        validator = EvidenceMember(
            "python:workspace_validator",
            "python_validator",
            MemberRole.ORACLE,
            MemberDerivation.INDEPENDENT,
        )
        changed_s1 = replace(s1, members=s1.members + (validator,))
        custom = EvidenceCatalog(
            1,
            tuple(changed_s1 if family.id == s1.id else family for family in catalog.families),
            catalog.provider_contexts + (
                ProviderContext("python_validator", execution_context()),
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        plan = plan_development(
            changeset(custom, snapshot_entry("Gepetto/unmapped.py")), custom
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated", "python_validator"
        }
        assert_global_substitution_shape(custom, plan)
        validator_batch = batches_for(plan, "python_validator")[0]
        assert tuple(
            (reference.family_id, reference.member_id)
            for reference in validator_batch.members
        ) == (("s1.workspace_path_containment", "python:workspace_validator"),)

    def test_duplicate_family_ids_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family IDs"):
            EvidenceCatalog(
                1,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_duplicate_owner_path_prefix_authority_fails_closed(self, catalog):
        duplicate = OwnerBoundary(
            "OtherOwner",
            ("Gepetto/EC/file_service/",),
            ("shared.tool_catalog_contract",),
            (),
            True,
        )
        with pytest.raises(ContractError, match="duplicate authority"):
            EvidenceCatalog(
                1,
                catalog.families,
                catalog.provider_contexts,
                catalog.owner_boundaries + (duplicate,),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_unknown_family_metadata_fails_closed(self, catalog):
        raw = catalog.to_dict()
        raw["families"][0]["unexpected"] = True
        with pytest.raises(ContractError, match="unknown"):
            EvidenceCatalog.from_dict(raw)

    def test_development_planner_never_returns_t3(self, catalog):
        paths = (
            "Gepetto/EC/file_service/path_resolver.py",
            "Gepetto/EC/file_service/unknown.py",
            "Gepetto/unmapped.py",
        )
        plans = [
            plan_development(changeset(catalog, snapshot_entry(path)), catalog)
            for path in paths
        ]
        assert {plan.requested_gate for plan in plans} <= {GateLevel.T1, GateLevel.T2}
        assert all(plan.lifecycle is PlanLifecycle.DEVELOPMENT for plan in plans)
