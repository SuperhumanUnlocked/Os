# ---
# Header_Standard: "V1.4"
# Title: "E3 S1 Evidence Catalog Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.S1CatalogTests"
# FilePath: "Gepetto/E3/quality/tests/test_s1_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Relocation and frozen thirteen-Family S1 catalog proofs for ownership, selectors, bounded planning, fallback, and deterministic identity."
# DocID: "bl118-e3-s1-catalog-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Adversarial proofs for the E³ cutover and frozen S1 Family mapping."""

from __future__ import annotations

import importlib.util
from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    S1_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceFamily,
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

EXPECTED_OWNERS = {
    "s1.workspace_path_containment": "S1",
    "s1.file_io_search_resource_bounds": "S1",
    "shared.input_bound_parity": "S1",
    "s1.http_projection": "S1",
    "s1.mcp_projection": "S1",
    "m2.identity_binding": "M2",
    "governance.ops_authorization": "M2",
    "governance.session_approval_poll": "M2",
    "s1.workspace_root_isolation": "S1",
    "s1.pending_write_integrity": "S1",
    "s1.persistence_bootstrap": "S1",
    "s1.ui_dto_response_shape": "S1",
    "shared.tool_catalog_contract": "S1",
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
        area=SnapshotArea.INDEX,
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:s1",
        head_identity="head:s1",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


# --- BL-138 AP-3c WO-4: the consumer members --------------------------------
#
# The audit measured every bounded Family against import analysis. These are the
# two S1 instances: a Family bounding a module its callers import, with members
# naming only its own suite. Pinned as an exact map so a member silently leaving
# is a failure, the same shape `test_m2_catalog.py` uses for M2.
WIRING_MEMBERS = {
    "s1.workspace_path_containment": (
        "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_operation_router_write.py",
    ),
    "s1.pending_write_integrity": (
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    # Predates AP-3c; listed so the map is the whole wiring surface of the
    # S1-owned set, not just this AP's additions.
    "shared.tool_catalog_contract": (
        "Gepetto/EC/contracts/tests/test_adapter_parity.py",
        "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
    ),
}

# Each test file that imports the module. Measured, and asserted by name.
CONSUMED_MODULES = {
    "Gepetto/EC/file_service/path_resolver.py": (
        "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
        "Gepetto/EC/file_service/tests/test_path_resolver.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_operation_router_write.py",
    ),
    "Gepetto/EC/file_service/write_executor.py": (
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_write_executor.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    "Gepetto/EC/file_service/pending_maintenance.py": (
        "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
    ),
}


def bound_selectors(plan) -> set[str]:
    return {
        reference.member_id.removeprefix("pytest:").removeprefix("pytest-elevated:")
        for batch in plan.batches for reference in batch.members
    }


def runs(selectors: set[str], consumer: str) -> bool:
    """Does some bound selector execute this consumer file?

    File, `file::Class` and directory selectors are the shapes these members
    use, so path containment decides it. The measured proof over real
    `--collect-only` node ids is
    `test_capability_catalog.py::TestConsumedApiRestoresItsConsumers`; this keeps
    `test_s1_catalog.py` a pure planning test.
    """
    return any(
        selector.split("::", 1)[0] == consumer or consumer.startswith(selector + "/")
        for selector in selectors
    )


class TestS1ConsumerMembers:
    def test_the_wiring_surface_is_exactly_the_measured_consumer_set(self, catalog):
        actual = {
            family.id: tuple(sorted(
                member.id.removeprefix("pytest:")
                for member in family.members
                if member.role is MemberRole.WIRING
            ))
            for family in catalog.families
            if family.owner == "S1" and family.id in S1_FAMILY_IDS
            and any(member.role is MemberRole.WIRING for member in family.members)
        }
        assert actual == {
            family_id: tuple(sorted(selectors))
            for family_id, selectors in WIRING_MEMBERS.items()
        }

    def test_a_consumer_member_is_wiring_and_independent_never_an_oracle(self, catalog):
        for family_id, selectors in WIRING_MEMBERS.items():
            if family_id == "shared.tool_catalog_contract":
                continue  # not an AP-3c addition; its own file already pins it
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
        """Measured on `fd1739a0`, before the repair: `path_resolver.py` T1 19n
        ran 1 of 4 -- the smallest bounded plan in S1 -- `write_executor.py` 1 of
        3, and `pending_maintenance.py` 0 of 1."""
        plan = plan_development(changeset(catalog, entry(module)), catalog)
        selectors = bound_selectors(plan)
        missing = [c for c in CONSUMED_MODULES[module] if not runs(selectors, c)]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_the_repair_kept_the_plan_bounded(self, catalog, module):
        """The other half of the trade: restoring the consumers must not hand
        back the GLOBAL cost these Families exist to avoid."""
        plan = plan_development(changeset(catalog, entry(module)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert [batch.provider for batch in plan.batches] == ["pytest"]
        assert plan.reasons == ()


class TestRelocation:
    @staticmethod
    def _python_implementation(root: Path) -> tuple[Path, ...]:
        """Real package/source artifacts, excluding cache-only runtime residue."""
        if not root.exists():
            return ()
        implementation_suffixes = {".py", ".pyi", ".pyd", ".so"}
        return tuple(sorted(
            path for path in root.rglob("*")
            if path.is_file() and path.suffix.lower() in implementation_suffixes
        ))

    def test_old_ec_quality_package_and_import_are_absent(self):
        old_parts = ("Gepetto", "EC", "devtools", "quality")
        assert self._python_implementation(Path(*old_parts)) == ()
        try:
            old_spec = importlib.util.find_spec(".".join(old_parts))
        except ModuleNotFoundError:
            old_spec = None
        assert old_spec is None

    def test_old_ec_devtools_has_no_python_implementation(self):
        old_parts = ("Gepetto", "EC", "devtools")
        assert self._python_implementation(Path(*old_parts)) == ()
        assert Path("Gepetto", "E3", "quality", "contracts.py").is_file()
        assert importlib.util.find_spec("Gepetto.E3.quality") is not None

    @pytest.mark.parametrize("path", [
        "Gepetto/E3/quality/catalog.py",
        # The catalog is several modules; each of them
        # defines Family triggers and marker declarations, so each is a catalog
        # change. Reporting them as ordinary shared surfaces was harmless while
        # GLOBAL swept everything and is not harmless now that D26 lets a plan
        # skip evidence on the strength of a trigger.
        "Gepetto/E3/quality/catalog_capabilities.py",
        "Gepetto/E3/quality/catalog_devinfra.py",
        "Gepetto/E3/quality/catalog_m2.py",
        "Gepetto/E3/quality/catalog_s1.py",
        "Gepetto/E3/quality/catalog_scoped.py",
        "Gepetto/E3/quality/catalog_shared.py",
        "Gepetto/E3/quality/catalog/new.py",
    ])
    def test_every_catalog_module_is_a_catalog_change(self, catalog, path):
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.CATALOG_CHANGE, path),
        )
        # ...and CATALOG_CHANGE forces the conservative sweep, so every Family
        # carrying marker-exempt evidence is TRIGGERED and really runs.
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest", "pytest_elevated"
        }
        assert_global_substitution_shape(catalog, plan)
        sweep = {
            family.id for family in catalog.families
            if any(m.required and m.deselected_markers for m in family.members)
        }
        assert sweep <= set(plan.triggered_family_ids)
        # BL-138 AP-3c WO-5: the sweep is no longer the whole triggered set. A
        # catalog module IS a change to the evidence engine, and
        # `dev.quality_engine_surface` triggers on the engine's own prefix, so it
        # is claimed here on its own merit rather than by the sweep. Asserted as
        # an exact difference, not tolerated: anything else appearing would mean
        # a Family started matching the catalog modules by accident.
        assert set(plan.triggered_family_ids) - sweep == {"dev.quality_engine_surface"}

    def test_a_neighbouring_quality_module_is_not_a_catalog_change(self, catalog):
        """The prefix rule stops at the catalog: `catalog_devinfra.py` is one,
        `contracts.py` beside it is a shared global surface (and forces the sweep
        for its own reason, as a machinery path)."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/source.py")), catalog
        )
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.SHARED_GLOBAL_SURFACE,
        )


class TestFrozenFamilies:
    def test_exact_thirteen_family_set_uses_only_architecture_owners(self, catalog):
        assert len(S1_FAMILY_IDS) == 13
        assert len(set(S1_FAMILY_IDS)) == 13
        assert {family_id: catalog.family(family_id).owner for family_id in S1_FAMILY_IDS} == (
            EXPECTED_OWNERS
        )
        assert {family.owner for family in catalog.families} == {
            "S1", "M2", "E3", "EC.Bootstrap",
            "EC.Registry", "EC.Router", "Gepetto.Config",
            "EC.WorkerBee", "EC.DeviceAgents", "MK", "EC.Contracts",
        }
        assert catalog.family("m2.identity_binding").owner == "M2"
        assert catalog.family("shared.input_bound_parity").owner == "S1"
        assert catalog.family("governance.ops_authorization").owner == "M2"
        assert catalog.family("governance.session_approval_poll").owner == "M2"
        assert catalog.family("shared.tool_catalog_contract").owner == "S1"

    def test_lane_provenance_is_e3_owned_without_provisional_boundary(self, catalog):
        family = catalog.family("dev.lane_provenance")
        assert family.owner == "E3"
        assert family.category == "execution_process_integrity"
        assert catalog.boundary("E3").complete is False
        assert catalog.boundary("DevelopmentInfrastructure") is None
        assert all(boundary.owner != "DevelopmentInfrastructure" for boundary in catalog.owner_boundaries)
        assert b"DevelopmentInfrastructure" not in serialize(catalog)

    def test_all_required_members_point_to_existing_evidence(self, catalog):
        for family_id in S1_FAMILY_IDS:
            family = catalog.family(family_id)
            for member in family.members:
                if not member.required:
                    continue
                assert member.provider == "pytest"
                assert member.id.startswith("pytest:")
                selector = member.id.removeprefix("pytest:")
                evidence_path = selector.split("::", 1)[0]
                assert Path(evidence_path).is_file(), (family.id, member.id)

    def test_s1_boundary_is_incomplete_and_names_every_s1_owned_family(self, catalog):
        boundary = catalog.boundary("S1")
        expected = tuple(sorted(
            family.id for family in catalog.families if family.owner == "S1"
        ))
        assert boundary.complete is False
        assert boundary.blocking_family_ids == expected
        # 18 since BL-138 AP-3c WO-2: the three library-surface Families are
        # S1-owned, so they join this set. The boundary grew and stayed
        # incomplete, which is the invariant.
        assert len(boundary.blocking_family_ids) == 18
        assert not {
            family_id for family_id in S1_FAMILY_IDS
            if catalog.family(family_id).owner == "M2"
        }.intersection(boundary.blocking_family_ids)
        assert any(
            catalog.family(family_id).edge_quality is EdgeQuality.INCOMPLETE
            for family_id in boundary.blocking_family_ids
        )


class TestS1Planning:
    def test_exact_lane_provenance_trigger_remains_bounded_t1(self, catalog):
        plan = plan_development(changeset(
            catalog, entry("Gepetto/E3/devtools/provenance.py")
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("dev.lane_provenance",)
        assert plan.reasons == ()

    def test_unknown_devtools_surface_fails_closed_to_global_t2(self, catalog):
        path = "Gepetto/E3/devtools/new_quality_helper.py"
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

    def test_bounded_s1_change_selects_only_complete_family(self, catalog):
        plan = plan_development(changeset(
            catalog, entry("Gepetto/EC/file_service/path_resolver.py")
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("s1.workspace_path_containment",)

    def test_two_bounded_s1_families_form_exact_union(self, catalog):
        # The second surface was `adapters/http_common.py` until BL-138 R8 gave
        # `cross.adapter_parity` a trigger on the HTTP adapter modules, which
        # correctly broadens them to GLOBAL. What this case proves is the union,
        # not the HTTP family, so it now pairs containment with pending-write
        # integrity -- two Families that are still bounded.
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/EC/file_service/path_resolver.py"),
            entry("Gepetto/EC/file_service/write_executor.py"),
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (
            "s1.pending_write_integrity", "s1.workspace_path_containment",
        )

    def test_incomplete_s1_relation_broadens_globally(self, catalog):
        path = "Gepetto/EC/file_service/file_ops.py"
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

    def test_owner_containment_requires_complete_s1_boundary(self, catalog):
        path = "Gepetto/EC/file_service/known_owner_neighbor.py"
        incomplete = plan_development(changeset(catalog, entry(path)), catalog)
        assert set(incomplete.family_ids) == {family.id for family in catalog.families}
        complete_catalog = EvidenceCatalog(
            1,
            catalog.families,
            catalog.provider_contexts,
            tuple(
                replace(boundary, complete=True) if boundary.owner == "S1" else boundary
                for boundary in catalog.owner_boundaries
            ),
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        contained = plan_development(
            changeset(complete_catalog, entry(path)), complete_catalog
        )
        boundary = complete_catalog.boundary("S1")
        assert contained.family_ids == tuple(sorted(
            boundary.blocking_family_ids + boundary.peer_family_ids
        ))
        assert {batch.provider for batch in contained.batches} == {"pytest"}

    def test_delete_and_rename_of_mapped_surfaces_remain_covered(self, catalog):
        deleted = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/EC/file_service/path_resolver.py",
                kind=ChangeKind.DELETED,
            ),
        ), catalog)
        # Rename target moved off `adapters/http_common.py` for the same reason
        # as the union case above: BL-138 R8 broadens the HTTP adapter modules.
        renamed = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/EC/file_service/write_executor.py",
                kind=ChangeKind.RENAMED,
                old_path="Gepetto/EC/file_service/path_resolver.py",
            ),
        ), catalog)
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == ("s1.workspace_path_containment",)
        assert renamed.requested_gate is GateLevel.T1
        assert renamed.family_ids == (
            "s1.pending_write_integrity", "s1.workspace_path_containment",
        )


class TestCatalogValidation:
    def test_reordered_catalog_has_identical_bytes_digest_and_plan(self, catalog):
        reordered = EvidenceCatalog(
            1,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert serialize(reordered) == serialize(catalog)
        assert reordered.digest == catalog.digest
        path = "Gepetto/EC/file_service/path_resolver.py"
        assert serialize(plan_development(changeset(catalog, entry(path)), catalog)) == serialize(
            plan_development(changeset(reordered, entry(path)), reordered)
        )

    def test_family_metadata_mutation_changes_catalog_digest(self, catalog):
        original = catalog.family("s1.http_projection")
        mutated = EvidenceFamily.from_dict(
            original.to_dict() | {"property": original.property + " changed"}
        )
        changed = EvidenceCatalog(
            1,
            tuple(mutated if family.id == original.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert changed.digest != catalog.digest

    def test_duplicate_and_unknown_family_references_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family IDs"):
            EvidenceCatalog(
                1,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
        boundary = catalog.boundary("S1")
        unknown = replace(
            boundary,
            blocking_family_ids=boundary.blocking_family_ids + ("s1.unknown",),
        )
        with pytest.raises(ContractError, match="unknown Families"):
            EvidenceCatalog(
                1,
                catalog.families,
                catalog.provider_contexts,
                tuple(unknown if item.owner == "S1" else item for item in catalog.owner_boundaries),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
