# ---
# Header_Standard: "V1.4"
# Title: "E3 Path-Scoped Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.ScopedCatalog"
# FilePath: "Gepetto/E3/quality/catalog_scoped.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "E3-owned evidence Families triggered by a path prefix: the lane-lifecycle drill surface, the repository git-hook surface, and the Epoptis dependency-reporting surface."
# DocID: "bl129-e3-scoped-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""E3-owned Families whose trigger is a path prefix rather than named files."""

from __future__ import annotations

from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
)

PYTEST_PROVIDER = "pytest"

SCOPED_FAMILY_IDS: tuple[str, ...] = (
    "dev.lifecycle_drill_surface",
    "dev.master_guard_hooks",
    "epoptis.dependency_reporting",
)

_REPORTING_TESTS = "Gepetto/Epoptis/dependency_reporting/tests"
_LIFECYCLE_DRILLS = "Gepetto/E3/tests/test_lifecycle_drills.py"


def _member(selector: str) -> EvidenceMember:
    return EvidenceMember(
        f"{PYTEST_PROVIDER}:{selector}",
        PYTEST_PROVIDER,
        MemberRole.ORACLE,
        MemberDerivation.INDEPENDENT,
    )


def _family(
    family_id: str,
    property: str,
    category: str,
    trigger_prefix: str,
    selectors: tuple[str, ...],
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        category=category,
        triggers=(f"{trigger_prefix}/**",),
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback="OWNER:E3",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=tuple(_member(selector) for selector in selectors),
    )


def scoped_families() -> tuple[EvidenceFamily, ...]:
    """Three Families whose trigger is a prefix, with deliberately different evidence shapes.

    The drill Family selects its whole directory, so a drill written later is covered the
    moment it lands -- no catalog edit, therefore no `CATALOG_CHANGE` broadening. The
    reporting Family enumerates its modules instead, because that directory also holds a
    `live`-marked host smoke that must never be pulled into a routine gate: provider argv
    carries no marker deselection, so a directory selector there would run it.

    The hook Family triggers on the whole `.githooks` directory -- a hook added later is
    covered without a catalog edit -- but enumerates node ids, because the drill module it
    draws from also holds the target-integrity and dependency-surface drills, which prove
    nothing about hook behaviour and would triple a hook-only gate for no evidence.

    A prefix trigger can never satisfy the planner's introduced-completeness check, which
    demands an exact trigger. A newly added path that is also structural (an `adapters` /
    `contracts` / `providers` / `routes` component) therefore still broadens to GLOBAL --
    name new directories under these prefixes accordingly.
    """
    return (
        _family(
            "dev.lifecycle_drill_surface",
            "Lane-lifecycle drills reproduce every guarded git state in disposable repositories without touching live lane state.",
            "lifecycle_drill_surface",
            "Gepetto/E3/tests",
            ("Gepetto/E3/tests",),
        ),
        _family(
            "dev.master_guard_hooks",
            "Repository hooks enforce the master guard for real, report activation in self-test mode, and write audit evidence only when they are not self-testing.",
            "master_guard_hooks",
            ".githooks",
            (
                f"{_LIFECYCLE_DRILLS}::test_hook_self_test_writes_no_audit_log_on_master_with_break_glass",
                f"{_LIFECYCLE_DRILLS}::test_the_same_conditions_do_write_when_the_hook_runs_for_real",
                f"{_LIFECYCLE_DRILLS}::test_direct_master_commit_is_still_blocked_by_the_real_hook",
                f"{_LIFECYCLE_DRILLS}::test_hook_self_test_mode_is_wired_into_both_hooks",
            ),
        ),
        _family(
            "epoptis.dependency_reporting",
            "Dependency observation, declaration loading, world state, and rendering stay contract-bound and free of observation interference.",
            "dependency_reporting",
            "Gepetto/Epoptis/dependency_reporting",
            (
                f"{_REPORTING_TESTS}/test_adapters.py",
                f"{_REPORTING_TESTS}/test_declarations.py",
                f"{_REPORTING_TESTS}/test_liveness_and_output.py",
                f"{_REPORTING_TESTS}/test_manifest_loader.py",
                f"{_REPORTING_TESTS}/test_observation.py",
                f"{_REPORTING_TESTS}/test_world_state.py",
            ),
        ),
    )
