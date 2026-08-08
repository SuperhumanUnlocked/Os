# ---
# Header_Standard: "V1.4"
# Title: "E3 Cross-Domain Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.CrossDomainCatalog"
# FilePath: "Gepetto/E3/quality/catalog_shared.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Frozen eight-Family Stage-2 cross-domain evidence mapping with architectural semantic ownership and honest evidence roles."
# DocID: "bl118-e3-cross-domain-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""Frozen Stage-2 cross-domain evidence Families."""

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
POWERSHELL_SMOKE_PROVIDER = "powershell_smoke"

CROSS_DOMAIN_FAMILY_IDS: tuple[str, ...] = (
    "cross.tool_catalog",
    "cross.capability_manifest",
    "cross.action_parameter_parity",
    "cross.adapter_parity",
    "cross.failure_vocabulary",
    "cross.governance_diagnostics",
    "cross.ui_dto_discipline",
    "cross.target_smoke",
)


def _member(
    selector: str,
    role: MemberRole,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(
        f"pytest:{selector}", PYTEST_PROVIDER, role, derivation
    )


def _family(
    family_id: str,
    property: str,
    owner: str,
    category: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
    *,
    semantic_proof_required: bool = True,
    non_vacuity_required: bool = False,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner=owner,
        category=category,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=("GLOBAL" if edge_quality is EdgeQuality.INCOMPLETE else f"OWNER:{owner}"),
        semantic_proof_required=semantic_proof_required,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )


def cross_domain_families() -> tuple[EvidenceFamily, ...]:
    """Build the frozen AP-2e Families deterministically."""
    return (
        _family(
            "cross.tool_catalog",
            "S1 tool names and channel membership agree across canonical declarations and worker/MCP consumers.",
            "S1",
            "tool_catalog",
            (
                "Gepetto/EC/contracts/tool_catalog.py",
                "Gepetto/EC/contracts/tests/test_tool_catalog.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_catalog.py::TestWorkerProjection",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestAllToolNames",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.capability_manifest",
            "S1 capability declarations retain tool, action, parameter, facet, and dispatch meaning across projections.",
            "S1",
            "capability_manifest",
            (
                "Gepetto/EC/contracts/capability_manifest.py",
                "Gepetto/EC/contracts/tests/test_capability_manifest.py",
                "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_access_read_behavioral_parity_success_and_error",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::TestWriteApproveThroughSeam",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_capability_manifest.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.action_parameter_parity",
            "M2 action vocabulary and parameter contracts agree with canonical declarations and runtime request seams.",
            "M2",
            "action_parameter_parity",
            (
                "Gepetto/EC/contracts/facet_model.py",
                "Gepetto/EC/contracts/tests/test_conformance_matrix.py",
                "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_conformance_matrix.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_conformance_matrix.py::test_matrix_is_non_trivial",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.adapter_parity",
            "S1 MCP, HTTP, and worker adapter inventories preserve declared exposure and route topology.",
            "S1",
            "adapter_parity",
            (
                "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                "Gepetto/EC/file_service/adapters/mcp_adapter.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_fileops.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                "Gepetto/EC/file_service/tests/test_http_adapter.py",
                "Gepetto/EC/file_service/tests/test_mcp_reads.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_reads.py::TestMCPReads",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.failure_vocabulary",
            "M2 failure classes, issue codes, remediation, and projection policy remain total and fail closed across S1 and worker seams.",
            "M2",
            "failure_vocabulary",
            (
                "Gepetto/EC/contracts/tool_failure_contract.py",
                "Gepetto/EC/contracts/tests/test_tool_failure_contract.py",
                "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py",
                "Gepetto/EC/workerbee/tests/test_tool_result_projection.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_pins_rulings",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_total_over_enum",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_result_projection.py::TestLeanErrorMessageAndRetryable",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_success_body_is_untouched",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.governance_diagnostics",
            "M2 governance diagnostics are retained for audit/debug seams and excluded from default model-facing payloads.",
            "M2",
            "governance_diagnostics",
            (
                "Gepetto/EC/contracts/governance_diagnostics.py",
                "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                "Gepetto/EC/workerbee/tests/test_tool_result_projection.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestFieldSetMembership",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPResponseDiagnostics",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestSSoTConsumersUseTheDto",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPGovernanceInit",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.ui_dto_discipline",
            "M2 orchestration-facing UI DTOs preserve required fields, types, examples, and domain separation across producer peers.",
            "M2",
            "ui_dto_discipline",
            (
                "Gepetto/M2/dtos/ui/profiles.py",
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                "Gepetto/EC/router/tests/test_dtos_ui.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestWorkerModelDTOConstruction",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/router/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestPublicImports",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.target_smoke",
            "Configured Workbench targets expose the declared health endpoints; reachability is diagnostic only.",
            "E3",
            "target_smoke",
            ("Gepetto/smoke_test.ps1",),
            EdgeQuality.INCOMPLETE,
            (EvidenceMember(
                "powershell:Gepetto/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
                MemberRole.DIAGNOSTIC,
                MemberDerivation.INDEPENDENT,
                required=False,
            ),),
            semantic_proof_required=False,
        ),
    )
