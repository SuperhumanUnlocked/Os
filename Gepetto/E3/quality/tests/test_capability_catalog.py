# ---
# Header_Standard: "V1.4"
# Title: "EC Capability Boundary Completeness Proofs"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.CapabilityCatalogTests"
# FilePath: "Gepetto/E3/quality/tests/test_capability_catalog.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The independent completeness proofs behind EC.Registry, EC.Router and Gepetto.Config carrying complete=True: a two-directional partition per boundary, the containment demonstration, and the cross-domain DTO oracle guard that had to land with them."
# DocID: "bl138-e3-capability-catalog-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityPlanner"]
# DependsOn: ["pip:pytest"]
# ---

"""Why the three capability boundaries may carry `complete=True`.

Same rule as `test_bootstrap_catalog.py`, applied to three more boundaries: the
promise is never asserted, only proved, and the proof is a **partition in both
directions**, measured rather than declared —

  * nothing owned is unmapped — every git-tracked path under the prefix matches
    a trigger of a Family the boundary blocks on;
  * nothing collected is unowned — every pytest node under the prefix is picked
    up by a required member of one of those Families.

Either half alone is satisfiable by a catalog that lies. Only the conjunction is
completeness.

This file carries one thing the bootstrap proof does not: a guard on the
cross-domain DTO oracle. `Gepetto/tests/test_dto_discipline.py` reads five Router
API modules and lives OUTSIDE every capability prefix, so the directory members
below cannot cover it. Registering `EC.Router` without
`cross.ui_endpoint_dto_discipline` would have turned "executed under GLOBAL but
unattested" into "neither executed nor attested" for every Router API change.
`TestCrossDomainOracleSurvives` is the regression test for exactly that.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.E3.quality import (
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    ExecutionContext,
    GateLevel,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    plan_development,
    representative_catalog,
    trigger_matches,
)
from Gepetto.E3.quality.catalog_capabilities import (
    CAPABILITY_FAMILY_IDS,
    CAPABILITY_PREFIXES,
    CONFIG_OWNER,
    CONFIG_ROOT,
    REGISTRY_OWNER,
    REGISTRY_ROOT,
    ROUTER_OWNER,
    ROUTER_ROOT,
)

REPO_ROOT = Path(__file__).resolve().parents[4]

# owner -> (prefix, module root, a sibling directory that must NOT be claimed)
CAPABILITIES = {
    REGISTRY_OWNER: (CAPABILITY_PREFIXES[REGISTRY_OWNER], REGISTRY_ROOT,
                     "Gepetto/EC/registryctl/thing.py"),
    ROUTER_OWNER: (CAPABILITY_PREFIXES[ROUTER_OWNER], ROUTER_ROOT,
                   "Gepetto/EC/routerkit/thing.py"),
    CONFIG_OWNER: (CAPABILITY_PREFIXES[CONFIG_OWNER], CONFIG_ROOT,
                   "Gepetto/configuration/thing.py"),
}
OWNERS = sorted(CAPABILITIES)

DTO_ORACLE = "Gepetto/tests/test_dto_discipline.py"


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity="wt",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py",
        execution_owner="EX1",
        serialized=False,
    )


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(context())


def collect(root: str) -> set[str]:
    """Every node id pytest collects under one root, measured not parsed."""
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", root],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    nodes = {
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if "::" in line and not line.startswith(" ")
    }
    assert nodes, (
        f"collected no nodes under {root}; the proof would be vacuous.\n"
        f"stdout:\n{completed.stdout[-2000:]}\nstderr:\n{completed.stderr[-2000:]}"
    )
    return nodes


@pytest.fixture(scope="module")
def collected() -> dict[str, set[str]]:
    return {owner: collect(CAPABILITIES[owner][1]) for owner in OWNERS}


def tracked(prefix: str) -> tuple[str, ...]:
    """Git-tracked files under the prefix. Untracked scratch is not a surface."""
    completed = subprocess.run(
        ["git", "ls-files", "--", prefix],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
    )
    return tuple(
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    )


def owner_families(catalog, owner):
    boundary = catalog.boundary(owner)
    return tuple(catalog.family(fid) for fid in boundary.blocking_family_ids)


def selects(selector: str, node: str) -> bool:
    """Whether one catalog selector picks up one collected node id."""
    return (
        node == selector
        or node.startswith(selector + "::")
        or node.startswith(selector + "[")
        or node.startswith(selector + "/")
    )


def plan_for(catalog, paths, kind=ChangeKind.MODIFIED):
    entries = tuple(
        SnapshotEntry(
            path=path, area=SnapshotArea.WORKTREE, kind=kind,
            content_digest="sha256:" + hashlib.sha256(path.encode()).hexdigest(),
            file_mode="100644",
        )
        for path in paths
    )
    return plan_development(
        ChangeSet.create(
            base_identity="base", head_identity="head",
            entries=entries, catalog_digest=catalog.digest,
        ),
        catalog,
    )


class TestBoundaryRegistration:
    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_exists_and_is_declared_complete(self, catalog, owner):
        boundary = catalog.boundary(owner)
        assert boundary is not None
        assert boundary.complete is True

    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_owns_exactly_its_prefix(self, catalog, owner):
        assert catalog.boundary(owner).path_prefixes == (CAPABILITIES[owner][0],)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_prefix_keeps_its_trailing_slash(self, owner):
        # owner_for_path is a plain startswith; without the slash a sibling
        # `Gepetto/EC/routerkit/` would be silently claimed by this owner.
        assert CAPABILITIES[owner][0].endswith("/")

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_sibling_directory_is_not_claimed(self, catalog, owner):
        assert catalog.owner_for_path(CAPABILITIES[owner][2]) != owner

    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_blocks_only_its_own_families(self, catalog, owner):
        for family in owner_families(catalog, owner):
            assert family.owner == owner

    def test_declared_family_ids_match_the_catalog(self, catalog):
        assert tuple(sorted(
            family.id for family in catalog.families
            if family.owner in CAPABILITIES
        )) == CAPABILITY_FAMILY_IDS

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_family_set_is_the_smallest_sufficient_one(self, catalog, owner):
        # One Family, one required member, per capability. A decision, not an
        # accident: the boundary selects its Families together, so splitting
        # would multiply Families without changing one test that executes.
        families = owner_families(catalog, owner)
        assert len(families) == 1
        assert len([m for m in families[0].members if m.required]) == 1


class TestCompletenessPartition:
    """The two-directional proof, per boundary. Neither half alone is enough."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_nothing_owned_is_unmapped(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        triggers = [t for f in owner_families(catalog, owner) for t in f.triggers]
        paths = tracked(prefix)
        assert paths, f"no tracked files under {prefix}; the proof would be vacuous"
        unmapped = [
            path for path in paths
            if not any(trigger_matches(trigger, path) for trigger in triggers)
        ]
        assert unmapped == [], (
            f"{len(unmapped)} path(s) {owner} owns match no Family trigger: {unmapped}"
        )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_nothing_collected_is_unowned(self, catalog, owner, collected):
        selectors = [
            member.id.removeprefix("pytest:").replace("\\", "/")
            for family in owner_families(catalog, owner)
            for member in family.members
            if member.required and member.provider == "pytest"
        ]
        unowned = [
            node for node in sorted(collected[owner])
            if not any(selects(selector, node) for selector in selectors)
        ]
        assert unowned == [], (
            f"{len(unowned)} collected node(s) under {owner} are owned by no "
            f"required member: {unowned[:10]}"
        )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_every_owned_selector_lies_inside_the_boundary(self, catalog, owner):
        # The mirror of the two checks above: evidence that wandered outside the
        # prefix would make the partition true by importing foreign coverage.
        prefix, root, _ = CAPABILITIES[owner]
        for family in owner_families(catalog, owner):
            for member in family.members:
                path = member.id.removeprefix("pytest:").replace("\\", "/")
                assert path == root or path.startswith(prefix)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_collected_set_is_not_trivially_small(self, owner, collected):
        # A partition over an empty or near-empty collection proves nothing.
        # AP-1 measured 244 / 195 / 80; this guards the proof, not the count.
        assert len(collected[owner]) >= 50


class TestStructuralCompleteness:
    """`complete=True` must not decay on the next file added to a capability."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_trigger_is_a_prefix_not_an_enumeration(self, catalog, owner):
        root = CAPABILITIES[owner][1]
        for family in owner_families(catalog, owner):
            assert family.triggers == (f"{root}/**",)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_member_selects_the_module_root(self, catalog, owner):
        root = CAPABILITIES[owner][1]
        selectors = {
            member.id.removeprefix("pytest:")
            for family in owner_families(catalog, owner)
            for member in family.members
        }
        assert selectors == {root}

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_file_added_later_is_mapped_without_a_catalog_edit(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        triggers = [t for f in owner_families(catalog, owner) for t in f.triggers]
        for future in (f"{prefix}later.py", f"{prefix}sub/module.py",
                       f"{prefix}sub/tests/test_module.py"):
            assert any(trigger_matches(trigger, future) for trigger in triggers)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_family_edge_is_derivable_complete(self, catalog, owner):
        for family in owner_families(catalog, owner):
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE

    @pytest.mark.parametrize("owner", OWNERS)
    def test_no_member_carries_undeclared_marker_exemption(self, catalog, owner):
        # None of the three suites has a live/process case. If one is added it
        # must be declared, or a substituting run drops it and still attests it.
        for family in owner_families(catalog, owner):
            for member in family.members:
                assert member.deselected_markers == ()


class TestContainment:
    """The reason these registrations exist."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_modifying_a_capability_source_plans_bounded(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}service.py"])
        assert plan.requested_gate is GateLevel.T1
        assert set(plan.family_ids) <= set(CAPABILITY_FAMILY_IDS)
        assert ReasonCode.UNMAPPED_CHANGED_PATH not in {r.code for r in plan.reasons}

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_bounded_plan_selects_one_ordinary_pytest_batch(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}service.py"])
        assert [batch.provider for batch in plan.batches] == ["pytest"]

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_structurally_named_new_file_still_broadens(self, catalog, owner):
        # The documented, deliberate limit, inherited from the prefix-trigger
        # shape: a prefix cannot satisfy the planner's introduced-completeness
        # check. Fail-closed, and asserted so the limit is known not discovered.
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}adapters/thing_adapter.py"], ChangeKind.ADDED)
        assert plan.requested_gate is GateLevel.T2
        assert ReasonCode.STRUCTURAL_EXPANSION in {r.code for r in plan.reasons}

    def test_capabilities_are_separate_boundaries_not_one_ec_boundary(self, catalog):
        # Containing a Registry change by running the Router suite is the cost
        # this registration exists to remove.
        registry = plan_for(catalog, [f"{CAPABILITY_PREFIXES[REGISTRY_OWNER]}store.py"])
        assert set(registry.family_ids) == {"ec_registry.instance_lifecycle_authority"}


class TestCrossDomainOracleSurvives:
    """BL-138: the regression these boundaries would have caused, guarded."""

    ROUTER_API = [
        "Gepetto/EC/router/api/clients.py",
        "Gepetto/EC/router/api/heavy.py",
        "Gepetto/EC/router/api/ollama.py",
        "Gepetto/EC/router/api/profiles.py",
        "Gepetto/EC/router/api/routes.py",
    ]

    def test_the_oracle_is_owned_and_triggered(self, catalog):
        family = catalog.family("cross.ui_endpoint_dto_discipline")
        selectors = {m.id.removeprefix("pytest:").split("::")[0] for m in family.members}
        assert DTO_ORACLE in selectors
        assert DTO_ORACLE in family.triggers

    @pytest.mark.parametrize("path", ROUTER_API)
    def test_a_router_api_change_still_runs_the_dto_oracle(self, catalog, path):
        plan = plan_for(catalog, [path])
        bound = {
            member.member_id.removeprefix("pytest:").split("::")[0]
            for batch in plan.batches for member in batch.members
        }
        assert DTO_ORACLE in bound, (
            f"{path} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} without the cross-domain DTO oracle"
        )

    def test_every_module_the_oracle_reads_is_a_trigger(self, catalog):
        # The trigger list IS the module list the AST hook parses. If the hook
        # grows a producer and this Family does not, editing that producer stops
        # firing the evidence that proves it.
        source = (REPO_ROOT / DTO_ORACLE).read_text(encoding="utf-8")
        read = set(re.findall(r'"(Gepetto/[A-Za-z0-9_/.\-]+\.py)"', source))
        assert len(read) >= 9, f"only found {sorted(read)}; the guard would be vacuous"
        triggers = set(catalog.family("cross.ui_endpoint_dto_discipline").triggers)
        assert read <= triggers, f"the hook reads modules nothing triggers on: {read - triggers}"

    def test_the_oracle_family_carries_a_non_vacuity_member(self, catalog):
        # UI_STABLE_ENDPOINTS is opt-in, so the oracle passes vacuously for an
        # endpoint nobody added. The table guard is what makes it non-vacuous.
        family = catalog.family("cross.ui_endpoint_dto_discipline")
        assert family.non_vacuity_required is True
        assert any(m.role.value == "non_vacuity" for m in family.members)
