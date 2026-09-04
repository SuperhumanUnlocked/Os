# ---
# Header_Standard: "V1.4"
# Title: "E3 Cross-Domain Evidence Catalog Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.CrossDomainCatalogTests"
# FilePath: "Gepetto/E3/quality/tests/test_cross_domain_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Frozen Stage-2 cross-domain catalog proofs for ownership, roles, fallback, boundaries, and identity, including the library-surface Families."
# DocID: "bl118-e3-cross-domain-catalog-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Adversarial proofs for the frozen Stage-2 cross-domain catalog."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    CROSS_DOMAIN_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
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

EXPECTED_IDS = (
    "cross.tool_catalog",
    "cross.capability_manifest",
    "cross.action_parameter_parity",
    "cross.adapter_parity",
    "cross.failure_vocabulary",
    "cross.governance_diagnostics",
    "cross.ui_dto_discipline",
    "cross.ui_endpoint_dto_discipline",
    "cross.worker_tool_surface",
    "cross.governance_library_surface",
    "cross.contract_declaration_surface",
    "cross.tool_failure_surface",
    "cross.runtime_config_surface",
    "cross.persistence_library_surface",
    "cross.target_smoke",
)

EXPECTED_OWNERS = {
    "cross.tool_catalog": "S1",
    "cross.capability_manifest": "S1",
    "cross.action_parameter_parity": "M2",
    "cross.adapter_parity": "S1",
    "cross.failure_vocabulary": "M2",
    "cross.governance_diagnostics": "M2",
    "cross.ui_dto_discipline": "M2",
    "cross.ui_endpoint_dto_discipline": "M2",
    "cross.worker_tool_surface": "S1",
    "cross.governance_library_surface": "M2",
    "cross.contract_declaration_surface": "S1",
    "cross.tool_failure_surface": "S1",
    "cross.runtime_config_surface": "S1",
    "cross.persistence_library_surface": "S1",
    "cross.target_smoke": "E3",
}

EXPECTED_PROPERTIES = {
    "cross.tool_catalog": "S1 tool names and channel membership agree across canonical declarations and worker/MCP consumers.",
    "cross.capability_manifest": "S1 capability declarations retain tool, action, parameter, facet, and dispatch meaning across projections.",
    "cross.action_parameter_parity": "M2 action vocabulary and parameter contracts agree with canonical declarations and runtime request seams.",
    "cross.adapter_parity": "S1 MCP, HTTP, and worker adapter inventories preserve declared exposure and route topology.",
    "cross.failure_vocabulary": "M2 failure classes, issue codes, remediation, and projection policy remain total and fail closed across S1 and worker seams.",
    "cross.governance_diagnostics": "M2 governance diagnostics are retained for audit/debug seams and excluded from default model-facing payloads.",
    "cross.ui_dto_discipline": "M2 orchestration-facing UI DTOs preserve required fields, types, examples, and domain separation across producer peers.",
    "cross.ui_endpoint_dto_discipline": "Every UI-stable endpoint across S1, the Router and M2 declares a response_model resolving to an allowed dtos.ui DTO.",
    "cross.worker_tool_surface": "The WorkerBee modules consumed outside its boundary keep the tool-catalogue and result-projection contract their consumers read.",
    "cross.governance_library_surface": "The MK governance modules consumed across S1, M2, the Router, persistence and E3 keep the identity, binding and reconstruction contract those consumers read.",
    "cross.contract_declaration_surface": "The declaration modules consumed outside the contracts package keep the vocabulary, domain and package surface their S1, M2, WorkerBee and comms-harness consumers import.",
    "cross.tool_failure_surface": "The failure-contract module consumed outside the contracts package keeps the issue code, failure class, remediation and projection vocabulary its WorkerBee, M2 and S1 consumers read.",
    "cross.runtime_config_surface": "The runtime-configuration modules consumed outside Gepetto/config keep the precedence, schema and environment-key resolution their bootstrap, Router, WorkerBee, M2 and S1 consumers depend on.",
    "cross.persistence_library_surface": "The persistence modules consumed outside Gepetto/persistence keep the database registry, identity, classification, seed and baseline contracts their S1, Registry, M2 and MK consumers depend on.",
    "cross.target_smoke": "Configured Workbench targets expose the declared health endpoints; reachability is diagnostic only.",
}

EXPECTED_INDEPENDENT_ORACLES = {
    "cross.tool_catalog": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
    },
    "cross.capability_manifest": {
        "pytest:Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::TestWriteApproveThroughSeam",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_access_read_behavioral_parity_success_and_error",
    },
    "cross.action_parameter_parity": {
        "pytest:Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
    },
    "cross.adapter_parity": {
        "pytest:Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_reads.py::TestMCPReads",
        "pytest:Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
    },
    "cross.failure_vocabulary": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_pins_rulings",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation",
    },
    "cross.governance_diagnostics": {
        "pytest:Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestFieldSetMembership",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPResponseDiagnostics",
    },
    "cross.ui_dto_discipline": {
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction",
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestWorkerModelDTOConstruction",
    },
    "cross.ui_endpoint_dto_discipline": {
        "pytest:Gepetto/tests/test_dto_discipline.py::test_dto_discipline",
    },
    "cross.worker_tool_surface": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
    },
    "cross.governance_library_surface": {
        "pytest:Gepetto/EC/file_service/tests/test_identity_resolver.py::TestLifecycleAndIdentity",
    },
    "cross.contract_declaration_surface": {
        "pytest:Gepetto/EC/file_service/tests/test_bounds.py::TestBoundsParity",
    },
    "cross.tool_failure_surface": {
        "pytest:Gepetto/EC/workerbee/tests/test_tool_decode.py::test_decoded_from_class_parity_with_wire",
    },
    "cross.runtime_config_surface": {
        "pytest:Gepetto/EC/workerbee/tests/test_config_resolution.py::TestEnvOverride",
    },
    "cross.persistence_library_surface": {
        "pytest:Gepetto/MK/governance/tests/test_persistence_integration.py::TestGovernanceMigration",
    },
}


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
        base_identity="base:cross-domain",
        head_identity="head:cross-domain",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


class TestCrossDomainFamilies:
    def test_exact_frozen_eight_family_set_and_architectural_owners(self, catalog):
        assert CROSS_DOMAIN_FAMILY_IDS == EXPECTED_IDS
        assert len(CROSS_DOMAIN_FAMILY_IDS) == len(set(CROSS_DOMAIN_FAMILY_IDS)) == 15
        assert {
            family_id: catalog.family(family_id).owner
            for family_id in CROSS_DOMAIN_FAMILY_IDS
        } == EXPECTED_OWNERS
        assert set(EXPECTED_OWNERS.values()) == {"S1", "M2", "E3"}
        assert {
            family_id: catalog.family(family_id).property
            for family_id in CROSS_DOMAIN_FAMILY_IDS
        } == EXPECTED_PROPERTIES

    def test_no_cross_domain_pseudo_owner_is_introduced(self, catalog):
        forbidden = {"Shared", "CrossDomain", "Cross-Domain", "DevelopmentInfrastructure"}
        assert not forbidden.intersection(family.owner for family in catalog.families)
        assert {family.owner for family in catalog.families} == {"S1", "M2", "E3", "EC.Bootstrap", "EC.Registry", "EC.Router", "Gepetto.Config", "EC.WorkerBee", "EC.DeviceAgents", "MK", "EC.Contracts"}

    def test_all_required_members_resolve_to_current_evidence(self, catalog):
        for family_id in CROSS_DOMAIN_FAMILY_IDS:
            family = catalog.family(family_id)
            required = tuple(member for member in family.members if member.required)
            if family_id == "cross.target_smoke":
                assert required == ()
                continue
            assert required
            for member in required:
                selector = member.id.split(":", 1)[1]
                parts = selector.split("::")
                evidence_path = Path(parts[0])
                assert evidence_path.is_file(), (family.id, member.id)
                source = evidence_path.read_text(encoding="utf-8")
                for node in parts[1:]:
                    assert re.search(
                        rf"^\s*(?:class|def)\s+{re.escape(node)}\b",
                        source,
                        re.MULTILINE,
                    ), (family.id, member.id, node)

    def test_producer_peer_consumer_roles_remain_distinct(self, catalog):
        for family_id in CROSS_DOMAIN_FAMILY_IDS[:-1]:
            roles = {member.role for member in catalog.family(family_id).members}
            assert MemberRole.ORACLE in roles
            assert MemberRole.WIRING in roles
            assert MemberRole.NON_VACUITY in roles

    def test_self_derived_evidence_is_wiring_never_oracle(self, catalog):
        self_derived = [
            member
            for family_id in CROSS_DOMAIN_FAMILY_IDS
            for member in catalog.family(family_id).members
            if member.derivation is MemberDerivation.SELF_DERIVED
        ]
        assert self_derived
        assert all(member.role is MemberRole.WIRING for member in self_derived)
        assert not any(member.role is MemberRole.ORACLE for member in self_derived)

    def test_each_semantic_family_has_a_genuinely_independent_oracle(self, catalog):
        assert set(EXPECTED_INDEPENDENT_ORACLES) == set(CROSS_DOMAIN_FAMILY_IDS[:-1])
        for family_id, expected_ids in EXPECTED_INDEPENDENT_ORACLES.items():
            oracles = {
                member.id: member
                for member in catalog.family(family_id).members
                if member.role is MemberRole.ORACLE
            }
            assert set(oracles) == expected_ids
            assert all(
                member.derivation is MemberDerivation.INDEPENDENT
                for member in oracles.values()
            )

    def test_adapter_parity_declaration_comparison_is_self_derived_wiring(self, catalog):
        member = next(
            member for member in catalog.family("cross.adapter_parity").members
            if member.id == "pytest:Gepetto/EC/contracts/tests/test_adapter_parity.py"
        )
        assert member.role is MemberRole.WIRING
        assert member.derivation is MemberDerivation.SELF_DERIVED

    def test_target_smoke_remains_diagnostic_only(self, catalog):
        family = catalog.family("cross.target_smoke")
        assert family.owner == "E3"
        assert family.edge_quality is EdgeQuality.INCOMPLETE
        assert family.semantic_proof_required is False
        assert tuple(member.role for member in family.members) == (MemberRole.DIAGNOSTIC,)
        assert family.members[0].required is False
        assert family.members[0].provider == "powershell_smoke"


class TestCrossDomainPlanning:
    def test_incomplete_relation_broadens_globally(self, catalog):
        path = "Gepetto/EC/contracts/tool_catalog.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, plan)
        assert "cross.target_smoke" in plan.family_ids

    def test_bounded_complete_relation_selects_exact_evidence(self, catalog):
        # BL-138 AP-3b wave 2: the path is also inside the `EC.Contracts`
        # capability prefix, so two DERIVABLE_COMPLETE Families match it and both
        # are selected. Still T1 and still exact — the cross-domain oracle is
        # joined by the declaring package's own suite, not replaced by GLOBAL.
        #
        # BL-138 AP-3c WO-2: the subject moved from `tool_failure_contract.py` to
        # `facet_model.py`, because the audit measured nine production modules
        # outside the package importing the former and `cross.tool_failure_surface`
        # now puts it back on the full run (see the test below). `facet_model.py`
        # is the module of the package nothing outside it imports, so it is what
        # a bounded-complete cross-domain relation still looks like.
        path = "Gepetto/EC/contracts/facet_model.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (
            "cross.action_parameter_parity", "ec_contracts.declaration_authority",
        )
        assert {reference.member_id for batch in plan.batches for reference in batch.members} == {
            member.id
            for family_id in plan.family_ids
            for member in catalog.family(family_id).members
            if member.required
        }

    def test_a_consumed_declaration_module_is_no_longer_bounded(self, catalog):
        """The other half of the move above, asserted rather than implied.

        Until AP-3c an edit to `tool_failure_contract.py` planned T1 over the 566
        nodes `cross.failure_vocabulary` and `ec_contracts.declaration_authority`
        name, while 21 of its 24 test consumers — the whole WorkerBee suite among
        them — went unexercised. `cross.tool_failure_surface` is INCOMPLETE with
        a GLOBAL fallback, so the module is back on the full run.
        """
        path = "Gepetto/EC/contracts/tool_failure_contract.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert "cross.tool_failure_surface" in plan.triggered_family_ids
        assert_global_substitution_shape(catalog, plan)

    def test_delete_and_rename_of_complete_relation_remain_covered(self, catalog):
        production = "Gepetto/EC/contracts/facet_model.py"
        evidence = "Gepetto/EC/contracts/tests/test_conformance_matrix.py"
        covered = ("cross.action_parameter_parity", "ec_contracts.declaration_authority")
        deleted = plan_development(changeset(
            catalog, entry(production, kind=ChangeKind.DELETED)
        ), catalog)
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == covered

        renamed = plan_development(changeset(
            catalog,
            entry(evidence, kind=ChangeKind.RENAMED, old_path=production),
        ), catalog)
        assert renamed.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: only the RENAME names a `test_*.py`, so only it
        # picks up the ownership ratchet. The delete above is unchanged, which
        # is the sharpest available statement that the trigger is a basename
        # rule and not a broadening one.
        assert renamed.family_ids == (
            "cross.action_parameter_parity",
            "dev.ownership_ratchet",
            "ec_contracts.declaration_authority",
        )

    def test_structural_cross_domain_addition_fails_closed(self, catalog):
        path = "Gepetto/EC/contracts/provider/new_contract.py"
        plan = plan_development(changeset(
            catalog, entry(path, kind=ChangeKind.ADDED)
        ), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, plan)


class TestCrossDomainCatalogInvariants:
    def test_owner_boundaries_grow_without_completeness_regression(self, catalog):
        s1 = catalog.boundary("S1")
        m2 = catalog.boundary("M2")
        e3 = catalog.boundary("E3")
        # 15 since BL-138 AP-3b WO-7: `cross.contract_declaration_surface` is
        # S1-owned, like the other library-surface Family it is modelled on, so
        # it joins this blocking set. The boundary grew; it did not start
        # claiming completeness, which is what the tuple guards.
        # 18 since BL-138 AP-3c WO-2: `cross.tool_failure_surface`,
        # `cross.runtime_config_surface` and `cross.persistence_library_surface`
        # are S1-owned for the same reason, and join it the same way.
        assert (len(s1.blocking_family_ids), s1.complete) == (18, False)
        # 33 since BL-138 AP-3b WO-9: the four gap-closure Families. The boundary
        # grew by four and stayed incomplete -- promotion was a separate decision
        # (PL ruling 2026-09-02: KEEP), and this tuple is what would have caught
        # it being taken quietly.
        #
        # (34, True) since BL-138 AP-3d, PL ruling E4: it was taken openly, with
        # a measured two-directional partition. The proof is
        # `test_m2_catalog.py::TestM2CompletenessPartition`, and the
        # thirty-fourth Family, `m2.package_surface`, is what closes its mapped
        # half. This tuple still catches the thing it was written for: a
        # boundary that starts claiming completeness without one.
        assert (len(m2.blocking_family_ids), m2.complete) == (34, True)
        # 17 since BL-133 AP-4.7 WO-2: `dev.run_result_contract` took ownership of
        # the D8 block evidence, which until then belonged to no Family at all.
        # (16 since AP-4.5 WO-3, when `persistence.managed_database_lifecycle`
        # joined the E3-owned scoped set.) The invariant this test guards is the
        # second half of the tuple -- a boundary may grow, it may not quietly
        # start claiming completeness it has not earned.
        # 21 since BL-138 AP-3b WO-8: `assessment.evaluation_pipeline` and
        # `e3.comms_harness_capture` in the scoped set, `dev.mirror_parity` in the
        # dev-infra set. The E3 boundary grew by three and stayed incomplete.
        # 23 since BL-138 AP-3c WO-5: `dev.t0_parallel_policy` and
        # `dev.quality_engine_surface` joined the dev-infra set. The boundary grew
        # by two and stayed incomplete.
        # 25 since BL-138 AP-7b: `dev.worktree_mode_observation` (dev-infra) and
        # `epoptis.real_observation_contract` (scoped). Two more, still incomplete
        # -- and deliberately so: neither claims a partition of the E3 tree.
        # 26 since BL-138 AP-10 WO-C: `dev.session_write_boundary` (scoped), split
        # out of `dev.lifecycle_drill_surface`. No evidence entered or left the
        # catalog -- the same nodes are claimed by two Families instead of one, so
        # the boundary grew by one and, again, claims no partition of the E3 tree.
        assert (len(e3.blocking_family_ids), e3.complete) == (26, False)
        assert {
            family_id for family_id, owner in EXPECTED_OWNERS.items() if owner == "S1"
        }.issubset(s1.blocking_family_ids)
        assert {
            family_id for family_id, owner in EXPECTED_OWNERS.items() if owner == "M2"
        }.issubset(m2.blocking_family_ids)
        assert "cross.target_smoke" not in e3.blocking_family_ids
        assert "cross.target_smoke" in {family.id for family in catalog.families}

    def test_owner_boundary_rejects_optional_diagnostic_family_as_blocker(self, catalog):
        e3 = catalog.boundary("E3")
        invalid = replace(
            e3,
            blocking_family_ids=e3.blocking_family_ids + ("cross.target_smoke",),
        )
        with pytest.raises(ContractError, match="without required evidence"):
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families,
                catalog.provider_contexts,
                tuple(invalid if item.owner == "E3" else item for item in catalog.owner_boundaries),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_catalog_ordering_digest_and_plan_identity_are_deterministic(self, catalog):
        reordered = EvidenceCatalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert serialize(reordered) == serialize(catalog)
        path = "Gepetto/EC/contracts/tool_failure_contract.py"
        forward = plan_development(changeset(catalog, entry(path)), catalog)
        reverse = plan_development(changeset(reordered, entry(path)), reordered)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_invalid_and_duplicate_references_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family"):
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
        boundaries = tuple(
            replace(
                boundary,
                blocking_family_ids=boundary.blocking_family_ids + ("cross.unknown",),
            ) if boundary.owner == "S1" else boundary
            for boundary in catalog.owner_boundaries
        )
        with pytest.raises(ContractError, match="unknown Families"):
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families,
                catalog.provider_contexts,
                boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_module_split_preserves_public_api_and_serialized_round_trip(self, catalog):
        assert tuple(catalog.family(family_id).id for family_id in CROSS_DOMAIN_FAMILY_IDS) == (
            CROSS_DOMAIN_FAMILY_IDS
        )
        assert serialize(EvidenceCatalog.from_dict(catalog.to_dict())) == serialize(catalog)
        assert len(Path("Gepetto/E3/quality/catalog.py").read_text(encoding="utf-8").splitlines()) < 1000
