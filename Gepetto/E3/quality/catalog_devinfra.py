# ---
# Header_Standard: "V1.4"
# Title: "E3 Development-Infrastructure Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.DevInfraCatalog"
# FilePath: "Gepetto/E3/quality/catalog_devinfra.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Frozen ten-Family E3 development-process evidence mapping with member-level privilege context classification."
# DocID: "bl118-e3-devinfra-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""Frozen E3-owned Development-Infrastructure evidence Families."""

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
ELEVATED_PYTEST_PROVIDER = "pytest_elevated"

DEV_INFRA_FAMILY_IDS: tuple[str, ...] = (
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


def _member(
    selector: str,
    *,
    provider: str = PYTEST_PROVIDER,
) -> EvidenceMember:
    prefix = "pytest-elevated" if provider == ELEVATED_PYTEST_PROVIDER else "pytest"
    return EvidenceMember(
        f"{prefix}:{selector}",
        provider,
        MemberRole.ORACLE,
        MemberDerivation.INDEPENDENT,
    )


def _family(
    family_id: str,
    property: str,
    category: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        category=category,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback="OWNER:E3",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=members,
    )


def devinfra_families() -> tuple[EvidenceFamily, ...]:
    """Build the frozen AP-2d Families without filesystem-dependent state."""
    lane_exec = "Gepetto/EC/devtools/tests/test_lane_exec.py"
    dev_lanes = "Gepetto/EC/devtools/tests/test_dev_lanes.py"
    return (
        _family(
            "dev.lane_provenance",
            "Development commands execute from the assigned lane and canonical package origin.",
            "execution_process_integrity",
            (
                "Gepetto/EC/devtools/provenance.py",
                "Gepetto/EC/devtools/tests/test_provenance.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member("Gepetto/EC/devtools/tests/test_provenance.py"),),
        ),
        _family(
            "dev.shell_python_identity",
            "The lane wrapper binds canonical Python and a resolved PowerShell 7 child without fallback.",
            "shell_python_identity",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestChildEdition"),
                _member(f"{lane_exec}::TestNoFallback"),
                _member(f"{lane_exec}::TestWrapperContract"),
            ),
        ),
        _family(
            "dev.gate_declaration",
            "Every test execution declares a supported gate and applicable lane before any basetemp or child work.",
            "gate_declaration",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestGateDeclaration"),
                _member(f"{lane_exec}::TestNoTestDeclaration"),
            ),
        ),
        _family(
            "dev.basetemp_privilege_isolation",
            "Gate basetemps are isolated by lane and privilege and cannot be caller-selected or reused dirty.",
            "basetemp_privilege_isolation",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestBasetempOwnership"),
                _member(
                    f"{lane_exec}::TestBasetempOwnership",
                    provider=ELEVATED_PYTEST_PROVIDER,
                ),
                _member(f"{lane_exec}::TestBasetempCollisions"),
            ),
        ),
        _family(
            "dev.child_sequencing",
            "Provenance, interpreter binding, shell resolution, and child execution occur in fail-closed order.",
            "child_sequencing",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.EXPLICIT,
            (_member(
                f"{lane_exec}::TestWrapperContract::test_provenance_failure_blocks_before_shell_resolution"
            ),),
        ),
        _family(
            "dev.dependency_surface_preflight",
            "Dependency-contract changes are detected from the intended branch and require declared maintenance authority.",
            "dependency_surface_preflight",
            (
                "Gepetto/EC/devtools/dep_surface.py",
                "Gepetto/EC/devtools/tests/test_dep_surface.py",
                "tools/dev-lanes.ps1",
                dev_lanes,
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member("Gepetto/EC/devtools/tests/test_dep_surface.py"),
                _member(f"{dev_lanes}::TestPreconditions"),
            ),
        ),
        _family(
            "dev.environment_mutation",
            "Central environment fingerprints detect lock, interpreter configuration, and installed-surface mutation without mutating state.",
            "environment_mutation",
            (
                "Gepetto/EC/devtools/env_guard.py",
                "Gepetto/EC/devtools/tests/test_env_guard.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member("Gepetto/EC/devtools/tests/test_env_guard.py"),),
        ),
        _family(
            "dev.integration_candidate_state_machine",
            "Integration candidates move only through the declared lock, prepare, verify, abort, and release phases.",
            "integration_candidate_state_machine",
            ("tools/dev-lanes.ps1", dev_lanes),
            EdgeQuality.INCOMPLETE,
            (
                _member(f"{dev_lanes}::TestHappyPath"),
                _member(f"{dev_lanes}::TestLockContention"),
                _member(f"{dev_lanes}::TestIllegalPhase"),
                _member(f"{dev_lanes}::TestAbort"),
            ),
        ),
        _family(
            "dev.gate_evidence_verified",
            "VERIFIED is reached only after candidate identity remains stable and declared gate evidence has been accepted.",
            "gate_evidence_verified",
            ("tools/dev-lanes.ps1", dev_lanes),
            EdgeQuality.INCOMPLETE,
            (
                _member(f"{dev_lanes}::TestHappyPath::test_verify_promotes_to_verified"),
                _member(f"{dev_lanes}::TestIllegalPhase::test_verify_without_prepare"),
            ),
        ),
        _family(
            "dev.mutation_sentinel",
            "Tracked, untracked, staged-candidate, and upstream-master mutation after evidence invalidates verification.",
            "mutation_sentinel",
            ("tools/dev-lanes.ps1", dev_lanes),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(f"{dev_lanes}::TestVerifyGuards"),),
        ),
    )
