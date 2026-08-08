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
# Summary: "Public E3 contracts, catalog, identity, and deterministic development evidence planner."
# DocID: "bl118-e3-quality-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts", "Gepetto.E3.QualityIdentity", "Gepetto.E3.QualityPlanner"]
# DependsOn: []
# ---

"""Development-only evidence contract and identity foundation."""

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

__all__ = [
    "SCHEMA_VERSION", "Attestation", "ChangeKind", "ChangeSet", "ContractError",
    "CROSS_DOMAIN_FAMILY_IDS", "DEV_INFRA_FAMILY_IDS", "EdgeQuality", "EvidenceCatalog", "EvidenceFamily", "EvidenceMember", "EvidencePlan",
    "ExecutionContext",
    "GateLevel", "MemberDerivation", "MemberRef", "MemberRole", "PlanLifecycle",
    "PlanReason", "PrivilegeLevel", "ProviderBatch", "ProviderOutcome", "ProviderResult",
    "M2_FAMILY_IDS", "OwnerBoundary", "ProviderContext", "ReasonCode", "S1_FAMILY_IDS", "SnapshotArea",
    "SnapshotEntry",
    "catalog_digest", "digest_content", "plan_development", "representative_catalog",
    "serialize",
]
