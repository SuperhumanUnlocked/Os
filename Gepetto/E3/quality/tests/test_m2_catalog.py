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
    MemberDerivation,
    MemberRole,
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


# --- BL-138 AP-3c WO-3: the consumer members -------------------------------
#
# The audit measured every bounded Family against import analysis: a Family that
# claims DERIVABLE_COMPLETE or EXPLICIT over a module its callers import, while
# its members name only its own suite, plans T1 and leaves those callers
# unexercised. These are the M2 instances. Pinned as an exact map so a member
# silently leaving is a failure and not a quiet regression, the same shape
# `test_capability_catalog.py` uses for the library surfaces.
WIRING_MEMBERS = {
    "m2.action_vocabulary": (
        "Gepetto/EC/contracts/tests/test_capability_manifest.py",
    ),
    "m2.result_wire_contracts": (
        "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
        "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
        "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
        "Gepetto/EC/file_service/tests/test_mcp_delete.py",
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
        "Gepetto/M2/flow/tests/test_operation_router_poll.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_surface_projection.py",
        "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
    ),
    "m2.sessions": (
        "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
    ),
    "m2.governance_bundle": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
        "Gepetto/M2/tests/test_profiles_api.py",
    ),
    "m2.correlation": (
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
    ),
    "m2.execute_dto": (
        "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
    ),
    # The first entry predates AP-3c (WO-9); the other four are the repair.
    "m2.result_store_durability": (
        "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
    ),
    # The first two predate AP-3c (WO-9); the third is the repair.
    "m2.worker_policy_actions": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
    ),
    # These two predate AP-3c entirely (WO-9) and are listed so the map is the
    # whole wiring surface of `catalog_m2.py`, not just this AP's additions.
    "m2.component_journey": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
    ),
    "m2.config_dynamic_endpoint": (
        "Gepetto/EC/bootstrap/tests/test_ports.py",
    ),
}

# The measured direct consumer set of every module the repair touches: each test
# file that imports the module. Asserted by name, so a consumer dropping out of
# a bounded plan fails here.
CONSUMED_MODULES = {
    "Gepetto/M2/flow/routed_results.py": (
        "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
        "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
        "Gepetto/M2/flow/tests/test_wire_renderers.py",
    ),
    "Gepetto/M2/flow/operation_result.py": (
        "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
        "Gepetto/EC/file_service/tests/test_mcp_delete.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
        "Gepetto/M2/flow/tests/test_operation_result.py",
        "Gepetto/M2/flow/tests/test_operation_router_poll.py",
    ),
    "Gepetto/M2/flow/wire_renderers.py": (
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_wire_renderers.py",
    ),
    "Gepetto/M2/flow/wire_result.py": (
        "Gepetto/M2/flow/tests/test_surface_projection.py",
        "Gepetto/M2/flow/tests/test_wire_result.py",
    ),
    "Gepetto/M2/flow/action_registry.py": (
        "Gepetto/EC/contracts/tests/test_capability_manifest.py",
        "Gepetto/M2/flow/tests/test_action_registry.py",
    ),
    "Gepetto/M2/dtos/ui/execute.py": (
        "Gepetto/M2/tests/test_bl064_execute_contract.py",
        "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
    ),
    "Gepetto/M2/correlation_contract.py": (
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
    ),
    "Gepetto/M2/flow/stores/sqlite_result_store.py": (
        "Gepetto/M2/flow/stores/tests/test_sqlite_result_store.py",
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
        "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
        "Gepetto/M2/tests/test_bl063_lock_contracts.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
    ),
    "Gepetto/M2/flow/stores/pending_store.py": (
        "Gepetto/M2/flow/stores/tests/test_pending_retention.py",
        "Gepetto/M2/flow/stores/tests/test_sqlite_pending_store.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    "Gepetto/M2/policy/governance_bundle.py": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
        "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
        "Gepetto/M2/tests/test_profiles_api.py",
    ),
    "Gepetto/M2/policy/worker_policy.py": (
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
    ),
}

# Direct proof already complete before AP-3c; named so the `KEEP` is a decision
# on the record rather than an omission.
UNCHANGED_BY_THE_REPAIR = {
    "Gepetto/M2/flow/confirmation_hub.py": "m2.confirmation_lifecycle",
    "Gepetto/M2/flow/validation_outcome.py": "m2.validation_outcome",
}


def bound_selectors(catalog: EvidenceCatalog, plan) -> set[str]:
    """The evidence selectors a plan actually binds."""
    return {
        reference.member_id.removeprefix("pytest:").removeprefix("pytest-elevated:")
        for batch in plan.batches for reference in batch.members
    }


def runs(selectors: set[str], consumer: str) -> bool:
    """Does some bound selector execute this consumer file?

    File, `file::Class` and directory selectors are the three shapes M2 members
    use, so path containment decides it. The measured proof over real
    `--collect-only` node ids lives in
    `test_capability_catalog.py::TestConsumedApiRestoresItsConsumers`; this is
    the cheap pin that keeps `test_m2_catalog.py` a pure planning test.
    """
    return any(
        selector.split("::", 1)[0] == consumer or consumer.startswith(selector + "/")
        for selector in selectors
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


class TestM2ConsumerMembers:
    """BL-138 AP-3c WO-3. What a bounded M2 plan owes the callers of the module
    it bounds."""

    def test_the_wiring_surface_is_exactly_the_measured_consumer_set(self, catalog):
        actual = {
            family.id: tuple(sorted(
                member.id.removeprefix("pytest:")
                for member in family.members
                if member.role is MemberRole.WIRING
            ))
            for family in catalog.families
            if family.id in M2_FAMILY_IDS
            and any(member.role is MemberRole.WIRING for member in family.members)
        }
        assert actual == {
            family_id: tuple(sorted(selectors))
            for family_id, selectors in WIRING_MEMBERS.items()
        }

    def test_a_consumer_member_is_wiring_and_independent_never_an_oracle(self, catalog):
        """A suite that consumes an M2 module proves the module still serves its
        caller. Calling it an ORACLE of the M2 property would overstate what it
        checks -- the rule `_m2_family` is built around."""
        for family_id, selectors in WIRING_MEMBERS.items():
            family = catalog.family(family_id)
            for selector in selectors:
                member = next(
                    m for m in family.members if m.id == f"pytest:{selector}"
                )
                assert member.role is MemberRole.WIRING, (family_id, selector)
                assert member.derivation is MemberDerivation.INDEPENDENT
                assert member.required
                assert member.deselected_markers == ()
                assert Path(selector.split("::", 1)[0]).exists(), selector

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_a_bounded_module_runs_every_direct_consumer(self, catalog, module):
        """The finding, inverted. Measured on `fd1739a0`, before the repair:
        `routed_results.py` T1 96n ran 1 of 5, `dtos/ui/execute.py` T1 15n ran 1
        of 4, `policy/governance_bundle.py` T1 42n ran 2 of 5."""
        plan = plan_development(changeset(catalog, entry(module)), catalog)
        selectors = bound_selectors(catalog, plan)
        missing = [c for c in CONSUMED_MODULES[module] if not runs(selectors, c)]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_the_repair_kept_the_plan_bounded(self, catalog, module):
        """The other half of the trade, and why these are members rather than a
        library-surface Family in `catalog_shared.py`: restoring the consumers
        must not hand back the GLOBAL cost. A Family was measured as the
        alternative for `m2.result_wire_contracts` -- T2 GLOBAL, 5/5 direct,
        13/13 transitive -- and rejected: only S1 is crossed, and its consumers
        enumerate."""
        plan = plan_development(changeset(catalog, entry(module)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert [batch.provider for batch in plan.batches] == ["pytest"]
        assert plan.reasons == ()

    @pytest.mark.parametrize("module", sorted(UNCHANGED_BY_THE_REPAIR))
    def test_a_family_whose_direct_proof_was_already_complete_gained_nothing(
        self, catalog, module
    ):
        """`KEEP`, on the record. Both already ran every test that names their
        module; the audit's residue for them is transitive only, and that is the
        boundary question AP-3d decides, not a member one."""
        family_id = UNCHANGED_BY_THE_REPAIR[module]
        plan = plan_development(changeset(catalog, entry(module)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (family_id,)
        assert not any(
            member.role is MemberRole.WIRING
            for member in catalog.family(family_id).members
        )

    def test_the_repair_moved_neither_the_boundary_nor_service_py(self, catalog):
        """The fence. WO-3 is members only: `M2.complete` is AP-3d's decision,
        and `service.py` -- five Families and the 20-file consumer set -- must
        plan exactly what it did before."""
        assert catalog.boundary("M2").complete is False
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/service.py")), catalog
        )
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, plan)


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
        # 18 since BL-138 AP-3c WO-2 (three S1-owned library-surface Families).
        assert len(boundary.blocking_family_ids) == 18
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
