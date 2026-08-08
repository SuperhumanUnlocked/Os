# ---
# Header_Standard: "V1.4"
# Title: "E3 Development Quality"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.Quality"
# FilePath: "Gepetto/E3/quality/__init__.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Public E3 contracts, catalog, development and integration planners, source identities, provider execution, and evidence validation."
# DocID: "bl118-e3-quality-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts", "Gepetto.E3.QualityIdentity", "Gepetto.E3.QualityPlanner"]
# DependsOn: []
# ---

"""Development and integration evidence contracts, planning, and validation."""

from .contracts import (
    SCHEMA_VERSION,
    Attestation,
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    EvidencePlan,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRef,
    MemberRole,
    PlanLifecycle,
    PlanReason,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ProviderResult,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    catalog_digest,
    serialize,
)
from .identity import ContractError, digest_content
from .catalog import (
    CROSS_DOMAIN_FAMILY_IDS,
    DEV_INFRA_FAMILY_IDS,
    EvidenceCatalog,
    M2_FAMILY_IDS,
    OwnerBoundary,
    ProviderContext,
    S1_FAMILY_IDS,
    representative_catalog,
)
from .planner import plan_development
from .execution import (
    ExecutionReceipt,
    ProviderInvocation,
    build_provider_invocation,
    execute_plan_batch,
    validate_development_plan,
    validate_plan_satisfaction,
)
from .source import collect_development_changeset, parse_raw_diff
from .integration import (
    IntegrationBundle,
    IntegrationPolicy,
    candidate_fingerprint,
    execute_integration_batch,
    integration_identity,
    plan_integration,
    validate_integration_bundle,
    validate_integration_plan,
)

__all__ = [
    "SCHEMA_VERSION", "Attestation", "ChangeKind", "ChangeSet", "ContractError",
    "CROSS_DOMAIN_FAMILY_IDS", "DEV_INFRA_FAMILY_IDS", "EdgeQuality", "EvidenceCatalog", "EvidenceFamily", "EvidenceMember", "EvidencePlan",
    "ExecutionContext", "ExecutionReceipt", "IntegrationBundle", "IntegrationPolicy",
    "GateLevel", "MemberDerivation", "MemberRef", "MemberRole", "PlanLifecycle",
    "PlanReason", "PrivilegeLevel", "ProviderBatch", "ProviderInvocation", "ProviderOutcome", "ProviderResult",
    "M2_FAMILY_IDS", "OwnerBoundary", "ProviderContext", "ReasonCode", "S1_FAMILY_IDS", "SnapshotArea",
    "SnapshotEntry",
    "build_provider_invocation", "candidate_fingerprint", "catalog_digest",
    "collect_development_changeset", "digest_content", "execute_integration_batch",
    "execute_plan_batch", "integration_identity", "parse_raw_diff", "plan_development",
    "plan_integration",
    "representative_catalog", "serialize", "validate_development_plan",
    "validate_integration_bundle", "validate_integration_plan",
    "validate_plan_satisfaction",
]
