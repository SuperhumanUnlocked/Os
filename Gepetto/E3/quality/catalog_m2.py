# ---
# Header_Standard: "V1.4"
# Title: "M2 Evidence Families"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityM2Catalog"
# FilePath: "Gepetto/E3/quality/catalog_m2.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The M2-owned Family set, lifted verbatim out of catalog.py so every domain lives in its own module."
# DocID: "bl138-e3-m2-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""The M2 Family set.

Moved here by BL-138 AP-3.2 WO-2 with no semantic change; see catalog_s1.py
for why, and test_m2_catalog.py::TestModuleSplit for the proof.
"""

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


M2_FAMILY_IDS: tuple[str, ...] = (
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
)



def _pytest_member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(f"pytest:{selector}", PYTEST_PROVIDER, role, derivation)



def _family(
    family_id: str,
    property: str,
    owner: str,
    category: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
    *,
    fallback: str,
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
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )



def _m2_family(
    family_id: str,
    property: str,
    category: str,
    triggers: tuple[str, ...],
    evidence: tuple[str, ...],
    edge_quality: EdgeQuality,
) -> EvidenceFamily:
    return _family(
        family_id,
        property,
        "M2",
        category,
        triggers,
        edge_quality,
        tuple(_pytest_member(selector) for selector in evidence),
        fallback="OWNER:M2",
    )



def m2_families() -> tuple[EvidenceFamily, ...]:
    return (
        _m2_family(
            "m2.action_vocabulary",
            "M2 maintains one closed action vocabulary and classification for routable file operations.",
            "action_vocabulary",
            (
                "Gepetto/M2/flow/action_registry.py",
                "Gepetto/M2/flow/tests/test_action_registry.py",
            ),
            ("Gepetto/M2/flow/tests/test_action_registry.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.routing",
            "M2 routes reads, writes, polls, and unsupported operations to the correct fail-closed outcome.",
            "routing",
            (
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/M2/flow/tests/test_operation_router_write.py",
                "Gepetto/M2/flow/tests/test_operation_router_skeleton.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/M2/flow/tests/test_operation_router_write.py",
                "Gepetto/M2/flow/tests/test_operation_router_skeleton.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.batch_preflight",
            "M2 validates every batch item before dispatch and preserves whole-read batch constraints.",
            "batch_preflight",
            (
                "Gepetto/M2/flow/operation_params.py",
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
            ),
            ("Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.poll_projection",
            "M2 poll routing and surface projection preserve ownership, continuation, and terminal outcomes.",
            "poll_projection",
            (
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/surface_projection.py",
                "Gepetto/M2/flow/tests/test_operation_router_poll.py",
                "Gepetto/M2/flow/tests/test_surface_projection.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_router_poll.py",
                "Gepetto/M2/flow/tests/test_surface_projection.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.confirmation_lifecycle",
            "M2 confirmation requests transition deterministically through pending, execution, rejection, and expiry.",
            "confirmation_lifecycle",
            (
                "Gepetto/M2/flow/confirmation_hub.py",
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
            ),
            ("Gepetto/M2/flow/tests/test_confirmation_hub.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.result_wire_contracts",
            "M2 result models and wire renderers preserve outcomes, issues, signals, diagnostics, and metadata.",
            "result_wire_contracts",
            (
                "Gepetto/M2/flow/operation_result.py",
                "Gepetto/M2/flow/routed_results.py",
                "Gepetto/M2/flow/wire_result.py",
                "Gepetto/M2/flow/wire_renderers.py",
                "Gepetto/M2/flow/tests/test_operation_result.py",
                "Gepetto/M2/flow/tests/test_wire_result.py",
                "Gepetto/M2/flow/tests/test_wire_renderers.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_result.py",
                "Gepetto/M2/flow/tests/test_wire_result.py",
                "Gepetto/M2/flow/tests/test_wire_renderers.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.sessions",
            "M2 session and request stores preserve creation, approval, denial, expiry, refresh, and revocation semantics.",
            "sessions",
            (
                "Gepetto/M2/identity/session_manager.py",
                "Gepetto/M2/identity/stores/session_request_store.py",
                "Gepetto/M2/identity/stores/session_store.py",
                "Gepetto/M2/identity/stores/sqlite_session_request_store.py",
                "Gepetto/M2/identity/stores/sqlite_session_store.py",
                "Gepetto/M2/identity/tests/test_session_manager.py",
                "Gepetto/M2/identity/tests/test_session_request_store.py",
            ),
            (
                "Gepetto/M2/identity/tests/test_session_manager.py",
                "Gepetto/M2/identity/tests/test_session_request_store.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.displaced_s1_evidence",
            "S1-located identity, authorization, and approval evidence continues to protect M2 enforcement semantics.",
            "displaced_s1_evidence",
            (
                "Gepetto/EC/file_service/identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            (
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.governance_bundle",
            "M2 assembles the governed worker profile, permissions, limits, and loop policy without bootstrap leakage.",
            "governance_bundle",
            (
                "Gepetto/M2/policy/governance_bundle.py",
                "Gepetto/M2/tests/test_governance_bundle.py",
            ),
            ("Gepetto/M2/tests/test_governance_bundle.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.s2_forwarding",
            "M2 forwards chat requests and message history to S2 with bounded transport-failure projection.",
            "s2_forwarding",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/tests/test_ap10_m2_routing.py",
                "Gepetto/M2/tests/test_messages_passthrough.py",
            ),
            (
                "Gepetto/M2/tests/test_ap10_m2_routing.py",
                "Gepetto/M2/tests/test_messages_passthrough.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.s5_forwarding",
            "M2 forwards worker execution to S5 with governance, endpoint, bootstrap, and transport semantics intact.",
            "s5_forwarding",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_execution_router.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
            ),
            (
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_execution_router.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.component_journey",
            "The M2 execute component journey preserves routing, governance, response, and unavailable-state behavior.",
            "component_journey",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
            ),
            ("Gepetto/M2/tests/test_m2_execution_integration.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.caller_gate",
            "M2 UI execution and result endpoints fail closed unless effective origin and governed caller binding agree.",
            "caller_gate",
            (
                "Gepetto/M2/caller_gate.py",
                "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
            ),
            ("Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.correlation",
            "M2 requires canonical correlation identity and preserves it across execute and result boundaries.",
            "correlation",
            (
                "Gepetto/M2/correlation_contract.py",
                "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
            ),
            (
                "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.result_capture",
            "M2 capture hooks persist exactly one terminal result for the governed correlation and caller slot.",
            "result_capture",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
            ),
            ("Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.execute_dto",
            "M2 execute DTOs expose a discriminated, fail-closed UI response and error contract.",
            "execute_dto",
            (
                "Gepetto/M2/dtos/ui/execute.py",
                "Gepetto/M2/tests/test_bl064_execute_contract.py",
            ),
            ("Gepetto/M2/tests/test_bl064_execute_contract.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.profile_dto",
            "M2 profile DTOs preserve unified runtime and governed worker profile shapes.",
            "profile_dto",
            (
                "Gepetto/M2/dtos/ui/profiles.py",
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                "Gepetto/M2/tests/test_profiles_api.py",
            ),
            (
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                "Gepetto/M2/tests/test_profiles_api.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.config_dynamic_endpoint",
            "M2 configuration and dynamic endpoint resolution obey precedence, normalization, and deterministic selection.",
            "config_dynamic_endpoint",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_service_config.py",
            ),
            (
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_service_config.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.discovery",
            "M2 worker discovery filters runtime capability and carries governed worker metadata without legacy sources.",
            "discovery",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_worker_discovery.py",
            ),
            ("Gepetto/M2/tests/test_worker_discovery.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.thin_boundary_sentinel",
            "M2 boundaries remain thin and do not import worker execution internals across the orchestration seam.",
            "thin_boundary_sentinel",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/policy/governance_bundle.py",
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_execution_router.py",
            ),
            ("Gepetto/M2/tests/test_execution_router.py::TestThinRouterBoundary",),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
    )

