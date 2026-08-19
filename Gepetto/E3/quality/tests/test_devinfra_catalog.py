# ---
# Header_Standard: "V1.4"
# Title: "E3 Development-Infrastructure Evidence Catalog Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.DevInfraCatalogTests"
# FilePath: "Gepetto/E3/quality/tests/test_devinfra_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Frozen ten-Family DevInfra catalog proofs for ownership, context isolation, containment, identity, and refactor stability."
# DocID: "bl118-e3-devinfra-catalog-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Adversarial proofs for the frozen E3 Development-Infrastructure catalog."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    DEV_INFRA_FAMILY_IDS,
    SCOPED_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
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

EXPECTED_IDS = (
    "dev.lane_provenance",
    "dev.shell_python_identity",
    "dev.gate_declaration",
    "dev.basetemp_privilege_isolation",
    "dev.child_sequencing",
    "dev.dependency_surface_preflight",
    "dev.environment_mutation",
    "dev.integration_candidate_state_machine",
    "dev.gate_evidence_verified",
    "dev.mutation_sentinel",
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
        area=(
            SnapshotArea.UNTRACKED if kind is ChangeKind.UNTRACKED
            else SnapshotArea.WORKTREE
        ),
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:devinfra",
        head_identity="head:devinfra",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


def complete_e3_boundary(catalog: EvidenceCatalog) -> EvidenceCatalog:
    return EvidenceCatalog(
        catalog.schema_version,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == "E3" else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
    )


class TestDevInfraFamilies:
    def test_exact_frozen_ten_family_set_and_e3_ownership(self, catalog):
        assert DEV_INFRA_FAMILY_IDS == EXPECTED_IDS
        assert len(DEV_INFRA_FAMILY_IDS) == len(set(DEV_INFRA_FAMILY_IDS)) == 10
        assert all(catalog.family(family_id).owner == "E3" for family_id in EXPECTED_IDS)
        assert {family.owner for family in catalog.families} == {"S1", "M2", "E3"}

    def test_every_required_member_resolves_to_current_evidence(self, catalog):
        for family_id in DEV_INFRA_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.property and family.triggers
            for member in (member for member in family.members if member.required):
                selector = member.id.split(":", 1)[1]
                assert Path(selector.split("::", 1)[0]).is_file(), (family.id, member.id)

    def test_only_basetemp_evidence_requires_elevated_context(self, catalog):
        elevated = [
            (family.id, member)
            for family in catalog.families
            for member in family.members
            if member.provider == "pytest_elevated"
        ]
        assert [(family_id, member.id) for family_id, member in elevated] == [(
            "dev.basetemp_privilege_isolation",
            "pytest-elevated:Gepetto/E3/devtools/tests/test_lane_exec.py::TestBasetempOwnership",
        )]
        assert catalog.provider_context("pytest_elevated").privilege is PrivilegeLevel.ELEVATED
        assert catalog.provider_context("pytest").privilege is PrivilegeLevel.STANDARD

    def test_standard_only_evidence_stays_on_standard_provider(self, catalog):
        for family_id in DEV_INFRA_FAMILY_IDS:
            family = catalog.family(family_id)
            if family_id == "dev.basetemp_privilege_isolation":
                continue
            assert {member.provider for member in family.members if member.required} == {"pytest"}
        standard = catalog.family("dev.basetemp_privilege_isolation").members
        assert sum(member.provider == "pytest" for member in standard) == 2

    def test_gate_declaration_and_verified_evidence_are_distinct(self, catalog):
        declaration = catalog.family("dev.gate_declaration")
        verified = catalog.family("dev.gate_evidence_verified")
        assert declaration.id != verified.id
        assert declaration.property != verified.property
        assert declaration.category == "gate_declaration"
        assert verified.category == "gate_evidence_verified"
        assert declaration.members != verified.members

    def test_mutation_sentinel_covers_post_evidence_dirty_state(self, catalog):
        family = catalog.family("dev.mutation_sentinel")
        assert family.owner == "E3"
        assert "after evidence invalidates verification" in family.property
        assert family.triggers == (
            "Gepetto/E3/devtools/tests/test_dev_lanes.py", "tools/dev-lanes.ps1"
        )
        assert family.members[0].id.endswith("test_dev_lanes.py::TestVerifyGuards")


class TestDevInfraPlanning:
    def test_bounded_complete_change_selects_exact_family(self, catalog):
        path = "Gepetto/E3/devtools/provenance.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("dev.lane_provenance",)
        assert plan.reasons == ()

    def test_lane_wrapper_change_selects_exact_complete_union_and_contexts(self, catalog):
        plan = plan_development(changeset(catalog, entry("tools/lane-exec.ps1")), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (
            "dev.basetemp_privilege_isolation",
            "dev.child_sequencing",
            "dev.gate_declaration",
            "dev.shell_python_identity",
        )
        assert {batch.provider for batch in plan.batches} == {"pytest", "pytest_elevated"}

    def test_incomplete_unknown_and_structural_impact_broaden_safely(self, catalog):
        incomplete_path = "Gepetto/E3/devtools/dep_surface.py"
        incomplete = plan_development(changeset(catalog, entry(incomplete_path)), catalog)
        assert incomplete.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in incomplete.reasons) == (ReasonCode.INCOMPLETE_EDGE,)

        unknown_path = "Gepetto/E3/devtools/new_guard.py"
        unknown = plan_development(changeset(catalog, entry(unknown_path)), catalog)
        assert unknown.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in unknown.reasons) == (ReasonCode.INCOMPLETE_EDGE,)

        structural_path = "tools/provider/new_tool.ps1"
        structural = plan_development(changeset(
            catalog, entry(structural_path, kind=ChangeKind.ADDED)
        ), catalog)
        assert structural.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in structural.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
        for plan in (incomplete, unknown, structural):
            assert {batch.provider for batch in plan.batches} == {
                "full_pytest", "pytest_elevated"
            }

    def test_owner_containment_requires_complete_e3_boundary(self, catalog):
        path = "tools/legacy_helper.ps1"
        global_plan = plan_development(changeset(catalog, entry(path)), catalog)
        assert global_plan.requested_gate is GateLevel.T2
        assert set(global_plan.family_ids) == {family.id for family in catalog.families}

        complete = complete_e3_boundary(catalog)
        contained = plan_development(changeset(complete, entry(path)), complete)
        assert contained.requested_gate is GateLevel.T2
        assert set(contained.family_ids) == set(complete.boundary("E3").blocking_family_ids)
        assert {batch.provider for batch in contained.batches} == {
            "pytest", "pytest_elevated"
        }
        assert not any(batch.provider == "full_pytest" for batch in contained.batches)


class TestAssessmentContractMapping:
    def test_assessment_contract_family_is_explicit_and_locally_owned(self, catalog):
        family = catalog.family("assessment.contracts")
        assert family.owner == "E3"
        assert family.edge_quality.value == "EXPLICIT"
        assert family.triggers == (
            "Gepetto/E3/assessment/__init__.py",
            "Gepetto/E3/assessment/contracts.py",
            "Gepetto/E3/assessment/tests/test_contracts.py",
        )
        assert tuple(member.id for member in family.members) == (
            "pytest:Gepetto/E3/assessment/tests/test_contracts.py",
        )

    def test_known_assessment_contract_surface_is_bounded_t1(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/E3/assessment/__init__.py", kind=ChangeKind.ADDED),
            entry("Gepetto/E3/assessment/contracts.py", kind=ChangeKind.ADDED),
            entry(
                "Gepetto/E3/assessment/tests/test_contracts.py",
                kind=ChangeKind.ADDED,
            ),
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("assessment.contracts",)
        assert plan.reasons == ()
        assert len(plan.batches) == 1
        assert plan.batches[0].provider == "pytest"

    def test_unproved_future_assessment_file_still_escalates(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/E3/assessment/runner.py", kind=ChangeKind.ADDED),
        ), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.INCOMPLETE_EDGE,
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated"
        }


class TestDevInfraCatalogInvariants:
    def test_e3_boundary_is_incomplete_and_s1_m2_boundaries_do_not_regress(self, catalog):
        e3 = catalog.boundary("E3")
        assert e3.complete is False
        assert e3.path_prefixes == (
            "Gepetto/E3/assessment/", "Gepetto/E3/devtools/", "tools/"
        )
        assert e3.blocking_family_ids == tuple(sorted(
            DEV_INFRA_FAMILY_IDS + ("assessment.contracts",) + SCOPED_FAMILY_IDS
        ))
        assert catalog.boundary("S1").complete is False
        assert len(catalog.boundary("S1").blocking_family_ids) == 13
        assert catalog.boundary("M2").complete is False
        assert len(catalog.boundary("M2").blocking_family_ids) == 27

    def test_catalog_refactor_preserves_public_shape_and_hygiene(self, catalog):
        provenance = catalog.family("dev.lane_provenance")
        assert provenance.category == "execution_process_integrity"
        assert provenance.triggers == (
            "Gepetto/E3/devtools/provenance.py",
            "Gepetto/E3/devtools/tests/test_provenance.py",
        )
        assert len(Path("Gepetto/E3/quality/catalog.py").read_text(encoding="utf-8").splitlines()) < 1000

    def test_reordered_catalog_and_changeset_preserve_identity(self, catalog):
        reordered = EvidenceCatalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
        )
        assert serialize(reordered) == serialize(catalog)
        path = "Gepetto/E3/devtools/provenance.py"
        forward = plan_development(changeset(catalog, entry(path)), catalog)
        reverse = plan_development(changeset(reordered, entry(path)), reordered)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_invalid_family_and_e3_boundary_references_fail_closed(self, catalog):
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
                blocking_family_ids=boundary.blocking_family_ids + ("dev.unknown",),
            ) if boundary.owner == "E3" else boundary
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


class TestLiveDeselectionInteraction:
    """D21. `full_pytest` deselects the `live` marker, so a required member that
    is live-marked would be silently dropped from a substituted run.

    Measured on this tree (AP-4b): that case does NOT fail closed at runtime --
    the batch still exits 0 because thousands of other tests pass, and the
    deselected member is attested PASS without ever executing. Escalated for PL.
    Until the provider learns to notice, the invariant is held HERE: no required
    member may be live-marked, and this test goes red the day one is.
    """

    @staticmethod
    def collect(*arguments: str) -> set[str]:
        """Node ids pytest would select, via a real collect-only run."""
        completed = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q",
             "-p", "no:cacheprovider", *arguments],
            cwd=str(Path(__file__).resolve().parents[4]),
            capture_output=True, text=True, check=False,
            env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[4])},
        )
        return {
            line.strip() for line in completed.stdout.splitlines()
            if "::" in line and not line.startswith(" ")
        }

    def test_no_required_member_is_live_marked(self, catalog):
        """The invariant the runtime cannot yet enforce.

        Every required pytest member is resolved against the set of live-marked
        tests. A member naming a live test -- or a whole file whose tests are all
        live -- would be deselected inside `full_pytest` and attested anyway.
        """
        live = self.collect("Gepetto", "-m", "live")
        assert live, "the live marker must still select something, or this proves nothing"
        live_files = {node.split("::")[0] for node in live}

        offenders = []
        for family in catalog.families:
            for member in family.members:
                if not member.required or member.provider != "pytest":
                    continue
                selector = member.id.removeprefix("pytest:")
                path, separator, _ = selector.partition("::")
                if separator and selector in live:
                    offenders.append((family.id, selector, "names a live test"))
                elif not separator and path in live_files:
                    # The file is a member and holds live tests: the member still
                    # runs, but its evidence is quietly thinner than it looks.
                    remaining = self.collect(path, "-m", "not live")
                    if not remaining:
                        offenders.append((family.id, selector, "all tests live"))
        assert offenders == [], offenders

    def test_no_required_member_names_a_file_that_holds_live_tests(self, catalog):
        """D22-b closed the last one.

        AP-4b measured `epoptis.dependency_reporting` naming `test_world_state.py`
        whole while three of its tests were deselected -- the receipt credited
        more than the run produced. A file-level member of a mixed module is
        exactly that defect, so none may exist.
        """
        live_files = {node.split("::")[0] for node in self.collect("Gepetto", "-m", "live")}
        file_members = {
            member.id.removeprefix("pytest:")
            for family in catalog.families for member in family.members
            if member.required and member.provider == "pytest"
            and "::" not in member.id.removeprefix("pytest:")
        }
        assert sorted(file_members & live_files) == []

    def test_the_mixed_module_attests_exactly_what_it_executes(self, catalog):
        """The D22-b property, measured rather than counted.

        The family's selectors for the mixed module must resolve to precisely the
        tests that survive `-m "not live"` -- no more (nothing attested that was
        dropped) and no fewer (no offline evidence quietly abandoned).
        """
        module = "Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py"
        selectors = [
            member.id.removeprefix("pytest:")
            for member in catalog.family("epoptis.dependency_reporting").members
            if member.id.removeprefix("pytest:").startswith(module)
        ]
        assert selectors, "the mixed module must still be covered"

        selected = self.collect(*selectors)
        offline = self.collect(module, "-m", "not live")
        live = self.collect(module, "-m", "live")

        assert live, "this module must still hold live tests, or the proof is empty"
        assert selected == offline
        assert selected & live == set()
        # The arithmetic the WO asks for, derived rather than hardcoded.
        assert len(selected) == len(self.collect(module)) - len(live)


class TestDirectoryScopedFamilies:
    def test_every_scoped_family_is_registered_as_derivable_complete_e3_evidence(self, catalog):
        for family_id in SCOPED_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.owner == "E3"
            assert family.fallback == "OWNER:E3"
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE
            assert family.semantic_proof_required is True
            required = tuple(member for member in family.members if member.required)
            assert required
            for member in required:
                assert member.provider == "pytest"
                # Selectors are file, directory, or `<file>::<test>` node ids.
                assert Path(member.id.removeprefix("pytest:").partition("::")[0]).exists()

    def test_drill_family_selects_its_whole_directory(self, catalog):
        members = catalog.family("dev.lifecycle_drill_surface").members
        assert [member.id for member in members] == ["pytest:Gepetto/E3/tests"]
        assert Path("Gepetto/E3/tests").is_dir()

    def test_hook_family_names_live_hook_drills_and_nothing_else(self, catalog):
        family = catalog.family("dev.master_guard_hooks")
        assert family.triggers == (".githooks/**",)
        module = Path("Gepetto/E3/tests/test_lifecycle_drills.py")
        defined = {
            line.partition("(")[0].removeprefix("def ")
            for line in module.read_text(encoding="utf-8").splitlines()
            if line.startswith("def ")
        }
        selected = []
        for member in family.members:
            path, separator, node = member.id.removeprefix("pytest:").partition("::")
            # A node id that no longer resolves would silently select nothing and the
            # gate would pass vacuously, so the function must be proven present.
            assert separator == "::", member.id
            assert Path(path) == module
            assert node in defined, node
            selected.append(node)
        # Exactly the AP-2 hook drills: the target-integrity and dependency-surface
        # drills in the same module prove nothing about hook behaviour.
        assert selected == [
            "test_hook_self_test_writes_no_audit_log_on_master_with_break_glass",
            "test_the_same_conditions_do_write_when_the_hook_runs_for_real",
            "test_direct_master_commit_is_still_blocked_by_the_real_hook",
            "test_hook_self_test_mode_is_wired_into_both_hooks",
        ]

    def test_hook_family_covers_every_hook_in_the_directory(self, catalog):
        triggers = tuple(catalog.family("dev.master_guard_hooks").triggers)
        hooks = sorted(
            path.as_posix() for path in Path(".githooks").iterdir() if path.is_file()
        )
        assert ".githooks/pre-push" in hooks and ".githooks/prepare-commit-msg" in hooks
        for path in hooks + [".githooks/pre-commit", ".githooks/nested/hook"]:
            assert any(
                trigger.endswith("/**") and path.startswith(trigger[:-2])
                for trigger in triggers
            ), path

    def test_reporting_family_enumerates_modules_and_excludes_the_live_smoke(self, catalog):
        """Module-level for the files that are wholly offline, node-level for the
        one that is not (D22-b). Every selector still resolves to a real file."""
        selectors = [
            member.id.removeprefix("pytest:")
            for member in catalog.family("epoptis.dependency_reporting").members
        ]
        directory = Path("Gepetto/Epoptis/dependency_reporting/tests")
        assert all(Path(selector.partition("::")[0]).is_file() for selector in selectors)
        # The host smoke is wholly live, so it is named nowhere at all.
        assert not any(
            selector.startswith(f"{directory.as_posix()}/test_live_smoke.py")
            for selector in selectors
        )
        # Every offline module in the directory is covered, at one granularity
        # or the other, and no module is missed.
        covered = {selector.partition("::")[0] for selector in selectors}
        offline_modules = {
            path.as_posix() for path in directory.glob("test_*.py")
            if path.name != "test_live_smoke.py"
        }
        assert covered == offline_modules
        # Only the mixed module is broken down; the rest stay module-level.
        mixed = f"{directory.as_posix()}/test_world_state.py"
        assert {s for s in selectors if "::" in s} == {
            s for s in selectors if s.startswith(mixed + "::")
        }
        assert mixed not in selectors, "the mixed module must not also be named whole"

    def test_glob_triggers_reach_paths_that_do_not_exist_yet(self, catalog):
        expected = {
            "Gepetto/E3/tests/drill_harness.py": "dev.lifecycle_drill_surface",
            "Gepetto/E3/tests/nested/test_future_drill.py": "dev.lifecycle_drill_surface",
            ".githooks/pre-commit": "dev.master_guard_hooks",
            ".githooks/nested/helper.sh": "dev.master_guard_hooks",
            "Gepetto/Epoptis/dependency_reporting/observe.py": "epoptis.dependency_reporting",
            "Gepetto/Epoptis/dependency_reporting/tests/test_future.py":
                "epoptis.dependency_reporting",
        }
        for path, family_id in expected.items():
            matched = {
                family.id for family in catalog.families
                if any(
                    trigger.endswith("/**") and path.startswith(trigger[:-2])
                    for trigger in family.triggers
                )
            }
            assert matched == {family_id}, path

    def test_neighbouring_surfaces_stay_outside_the_globs(self, catalog):
        for path in (
            "Gepetto/E3/devtools/tests/test_dev_lanes.py",
            "Gepetto/E3/testsuite/test_x.py",
            "Gepetto/Epoptis/other_module/thing.py",
            ".github/workflows/ci.yml",
            ".githooks.disabled/pre-push",
        ):
            assert not any(
                trigger.endswith("/**") and path.startswith(trigger[:-2])
                for family in catalog.families
                for trigger in family.triggers
                if family.id in SCOPED_FAMILY_IDS
            ), path

    @pytest.mark.parametrize(
        ("path", "family_id"),
        [
            ("Gepetto/E3/tests/test_drill_harness.py", "dev.lifecycle_drill_surface"),
            ("Gepetto/E3/tests/nested/test_future_drill.py", "dev.lifecycle_drill_surface"),
            (".githooks/pre-push", "dev.master_guard_hooks"),
            (".githooks/prepare-commit-msg", "dev.master_guard_hooks"),
            (".githooks/pre-commit", "dev.master_guard_hooks"),
            ("Gepetto/Epoptis/dependency_reporting/observe.py", "epoptis.dependency_reporting"),
            (
                "Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py",
                "epoptis.dependency_reporting",
            ),
        ],
    )
    @pytest.mark.parametrize("kind", [ChangeKind.MODIFIED, ChangeKind.UNTRACKED])
    def test_scoped_change_derives_bounded_t1(self, catalog, path, family_id, kind):
        plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (family_id,)
        assert plan.reasons == ()
        assert len(plan.batches) == 1
        batch = plan.batches[0]
        assert batch.provider == "pytest"
        assert batch.required_context.privilege is PrivilegeLevel.STANDARD

    def test_a_hooks_only_changeset_is_bounded_t1_with_no_unmapped_path(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry(".githooks/pre-push"),
            entry(".githooks/prepare-commit-msg"),
            entry(".githooks/pre-commit", kind=ChangeKind.UNTRACKED),
        ), catalog)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("dev.master_guard_hooks",)
        assert plan.reasons == ()
        assert len(plan.batches) == 1
        assert plan.batches[0].provider == "pytest"
        assert len(plan.batches[0].members) == 4

    def test_hooks_plus_an_incomplete_owner_surface_still_broadens_to_global(self, catalog):
        # The hook Family removes UNMAPPED_CHANGED_PATH, but it cannot make T1 reachable
        # for a changeset that also touches tools/: dev-lanes.ps1 only carries INCOMPLETE
        # Families, and E3's boundary is declared incomplete, so that path alone is GLOBAL.
        plan = plan_development(changeset(
            catalog,
            entry(".githooks/pre-push"),
            entry("tools/dev-lanes.ps1"),
        ), catalog)
        assert plan.requested_gate is GateLevel.T2
        assert [(reason.code, reason.affected_surface) for reason in plan.reasons] == [
            (ReasonCode.INCOMPLETE_EDGE, "tools/dev-lanes.ps1"),
        ]
        assert plan.family_ids == tuple(sorted(family.id for family in catalog.families))
        assert "dev.master_guard_hooks" in plan.family_ids

    def test_introduced_structural_path_still_broadens_under_a_glob_trigger(self, catalog):
        # A glob can never satisfy the planner's introduced-completeness check, which
        # demands an exact trigger. New drill directories must therefore avoid the
        # structural token set (contracts/providers/adapters/routes) or pay GLOBAL.
        path = "Gepetto/E3/tests/contracts/test_new_shape.py"
        plan = plan_development(
            changeset(catalog, entry(path, kind=ChangeKind.UNTRACKED)), catalog
        )
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
