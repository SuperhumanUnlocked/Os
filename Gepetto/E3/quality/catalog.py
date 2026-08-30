# ---
# Header_Standard: "V1.4"
# Title: "Development Quality Representative Catalog"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityCatalog"
# FilePath: "Gepetto/E3/quality/catalog.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validated deterministic Stage-2 catalog composing S1, M2, E3 Development-Infrastructure, Assessment, and Cross-Domain evidence mappings."
# DocID: "bl118-quality-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityContracts"]
# DependsOn: []
# ---

"""Complete Stage-2 S1, M2, E3 DevInfra/Assessment, and Cross-Domain catalog."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Self

from .catalog_bootstrap import (
    BOOTSTRAP_OWNER,
    BOOTSTRAP_PREFIX,
    bootstrap_families,
)
from .catalog_devinfra import (
    DEV_INFRA_FAMILY_IDS,
    ELEVATED_PYTEST_PROVIDER,
    devinfra_families,
)
from .catalog_scoped import SCOPED_FAMILY_IDS, scoped_families
from .catalog_shared import (
    CROSS_DOMAIN_FAMILY_IDS,
    POWERSHELL_SMOKE_PROVIDER,
    cross_domain_families,
)
from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    MemberDerivation,
    MemberRole,
    PrivilegeLevel,
    catalog_digest,
    require_reachable_marker_exempt_evidence,
)
from .identity import ContractError, require_schema, require_text, strict_object

PYTEST_PROVIDER = "pytest"
FULL_PYTEST_PROVIDER = "full_pytest"


@dataclass(frozen=True, slots=True)
class ProviderContext:
    provider: str
    required_context: ExecutionContext

    def __post_init__(self) -> None:
        require_text(self.provider, field="provider_context.provider")
        if not isinstance(self.required_context, ExecutionContext):
            raise ContractError("provider_context.required_context must be ExecutionContext")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "required_context": self.required_context.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=("provider", "required_context"),
            contract="ProviderContext",
        )
        return cls(
            require_text(item["provider"], field="provider_context.provider"),
            ExecutionContext.from_dict(item["required_context"]),
        )


@dataclass(frozen=True, slots=True)
class OwnerBoundary:
    owner: str
    path_prefixes: tuple[str, ...]
    blocking_family_ids: tuple[str, ...]
    peer_family_ids: tuple[str, ...]
    complete: bool

    def __post_init__(self) -> None:
        require_text(self.owner, field="owner_boundary.owner")
        if type(self.complete) is not bool:
            raise ContractError("owner_boundary.complete must be a boolean")
        for field in ("path_prefixes", "blocking_family_ids"):
            values = getattr(self, field)
            if not values or not isinstance(values, tuple) or not all(
                isinstance(value, str) and value for value in values
            ):
                raise ContractError(f"owner_boundary.{field} must be a non-empty tuple")
            if len(values) != len(set(values)):
                raise ContractError(f"owner_boundary.{field} contains duplicates")
            object.__setattr__(self, field, tuple(sorted(values)))
        if not isinstance(self.peer_family_ids, tuple) or not all(
            isinstance(value, str) and value for value in self.peer_family_ids
        ):
            raise ContractError("owner_boundary.peer_family_ids must be a tuple of strings")
        if len(self.peer_family_ids) != len(set(self.peer_family_ids)):
            raise ContractError("owner_boundary.peer_family_ids contains duplicates")
        object.__setattr__(self, "peer_family_ids", tuple(sorted(self.peer_family_ids)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocking_family_ids": list(self.blocking_family_ids),
            "complete": self.complete,
            "owner": self.owner,
            "path_prefixes": list(self.path_prefixes),
            "peer_family_ids": list(self.peer_family_ids),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "owner", "path_prefixes", "blocking_family_ids", "peer_family_ids", "complete",
            ),
            contract="OwnerBoundary",
        )
        for field in ("path_prefixes", "blocking_family_ids", "peer_family_ids"):
            if not isinstance(item[field], list):
                raise ContractError(f"owner_boundary.{field} must be an array")
        return cls(
            require_text(item["owner"], field="owner_boundary.owner"),
            tuple(item["path_prefixes"]),
            tuple(item["blocking_family_ids"]),
            tuple(item["peer_family_ids"]),
            item["complete"],
        )


@dataclass(frozen=True, slots=True)
class EvidenceCatalog:
    schema_version: int
    families: tuple[EvidenceFamily, ...]
    provider_contexts: tuple[ProviderContext, ...]
    owner_boundaries: tuple[OwnerBoundary, ...]
    irrelevant_surfaces: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="EvidenceCatalog")
        if not self.families or not isinstance(self.families, tuple) or not all(
            isinstance(family, EvidenceFamily) for family in self.families
        ):
            raise ContractError("catalog.families must be a non-empty tuple of EvidenceFamily")
        family_ids = tuple(family.id for family in self.families)
        if len(family_ids) != len(set(family_ids)):
            raise ContractError("catalog contains duplicate Family IDs")
        object.__setattr__(self, "families", tuple(sorted(self.families, key=lambda item: item.id)))

        if not self.provider_contexts or not isinstance(self.provider_contexts, tuple) or not all(
            isinstance(item, ProviderContext) for item in self.provider_contexts
        ):
            raise ContractError("catalog.provider_contexts must be a non-empty tuple")
        providers = tuple(item.provider for item in self.provider_contexts)
        if len(providers) != len(set(providers)):
            raise ContractError("catalog contains duplicate provider contexts")
        object.__setattr__(
            self, "provider_contexts", tuple(sorted(self.provider_contexts, key=lambda item: item.provider))
        )
        missing_providers = sorted({
            member.provider for family in self.families for member in family.members
        } - set(providers))
        if missing_providers:
            raise ContractError(f"catalog has no context for providers {missing_providers}")

        require_reachable_marker_exempt_evidence(self.families)

        if not isinstance(self.owner_boundaries, tuple) or not all(
            isinstance(item, OwnerBoundary) for item in self.owner_boundaries
        ):
            raise ContractError("catalog.owner_boundaries must be a tuple of OwnerBoundary")
        owners = tuple(item.owner for item in self.owner_boundaries)
        if len(owners) != len(set(owners)):
            raise ContractError("catalog contains duplicate owner boundaries")
        object.__setattr__(
            self, "owner_boundaries", tuple(sorted(self.owner_boundaries, key=lambda item: item.owner))
        )
        prefix_authority: dict[str, str] = {}
        for boundary in self.owner_boundaries:
            for prefix in boundary.path_prefixes:
                prior = prefix_authority.setdefault(prefix, boundary.owner)
                if prior != boundary.owner:
                    raise ContractError(
                        f"owner path prefix {prefix!r} has duplicate authority: {prior!r}, {boundary.owner!r}"
                    )
        known_ids = set(family_ids)
        for boundary in self.owner_boundaries:
            referenced = set(boundary.blocking_family_ids) | set(boundary.peer_family_ids)
            unknown = sorted(referenced - known_ids)
            if unknown:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} references unknown Families {unknown}"
                )
            wrong_owner = sorted(
                family_id for family_id in boundary.blocking_family_ids
                if self.family(family_id).owner != boundary.owner
            )
            if wrong_owner:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} blocks foreign Families {wrong_owner}"
                )
            nonblocking = sorted(
                family_id for family_id in boundary.blocking_family_ids
                if not any(member.required for member in self.family(family_id).members)
            )
            if nonblocking:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} blocks Families without "
                    f"required evidence {nonblocking}"
                )

        if not isinstance(self.irrelevant_surfaces, tuple) or not all(
            isinstance(path, str) and path for path in self.irrelevant_surfaces
        ):
            raise ContractError("catalog.irrelevant_surfaces must be a tuple of strings")
        if len(self.irrelevant_surfaces) != len(set(self.irrelevant_surfaces)):
            raise ContractError("catalog.irrelevant_surfaces contains duplicates")
        object.__setattr__(self, "irrelevant_surfaces", tuple(sorted(self.irrelevant_surfaces)))

    def family(self, family_id: str) -> EvidenceFamily:
        for family in self.families:
            if family.id == family_id:
                return family
        raise ContractError(f"unknown Family ID {family_id!r}")

    def provider_context(self, provider: str) -> ExecutionContext:
        for item in self.provider_contexts:
            if item.provider == provider:
                return item.required_context
        raise ContractError(f"unknown provider {provider!r}")

    def boundary(self, owner: str) -> OwnerBoundary | None:
        return next((item for item in self.owner_boundaries if item.owner == owner), None)

    def owner_for_path(self, path: str) -> str | None:
        matches = [
            (len(prefix), boundary.owner)
            for boundary in self.owner_boundaries
            for prefix in boundary.path_prefixes
            if path.startswith(prefix)
        ]
        return max(matches)[1] if matches else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "families": [family.to_dict() for family in self.families],
            "irrelevant_surfaces": list(self.irrelevant_surfaces),
            "owner_boundaries": [item.to_dict() for item in self.owner_boundaries],
            "provider_contexts": [item.to_dict() for item in self.provider_contexts],
            "schema_version": self.schema_version,
        }

    @property
    def digest(self) -> str:
        return catalog_digest(self.to_dict())

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "families", "provider_contexts",
                "owner_boundaries", "irrelevant_surfaces",
            ),
            contract="EvidenceCatalog",
        )
        for field in ("families", "provider_contexts", "owner_boundaries", "irrelevant_surfaces"):
            if not isinstance(item[field], list):
                raise ContractError(f"catalog.{field} must be an array")
        return cls(
            require_schema(item["schema_version"], contract="EvidenceCatalog"),
            tuple(EvidenceFamily.from_dict(value) for value in item["families"]),
            tuple(ProviderContext.from_dict(value) for value in item["provider_contexts"]),
            tuple(OwnerBoundary.from_dict(value) for value in item["owner_boundaries"]),
            tuple(item["irrelevant_surfaces"]),
        )


S1_FAMILY_IDS: tuple[str, ...] = (
    "s1.workspace_path_containment",
    "s1.file_io_search_resource_bounds",
    "shared.input_bound_parity",
    "s1.http_projection",
    "s1.mcp_projection",
    "m2.identity_binding",
    "governance.ops_authorization",
    "governance.session_approval_poll",
    "s1.workspace_root_isolation",
    "s1.pending_write_integrity",
    "s1.persistence_bootstrap",
    "s1.ui_dto_response_shape",
    "shared.tool_catalog_contract",
)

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


def _m2_families() -> tuple[EvidenceFamily, ...]:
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


def _assessment_families() -> tuple[EvidenceFamily, ...]:
    """Map the closed V1 Assessment contract surface to its local oracle."""
    contract_tests = "Gepetto/E3/assessment/tests/test_contracts.py"
    return (
        _family(
            "assessment.contracts",
            "Assessment V1 subjects, tasks, and results remain closed, deterministic, and exactly identity-bound.",
            "E3",
            "assessment_contracts",
            (
                "Gepetto/E3/assessment/__init__.py",
                "Gepetto/E3/assessment/contracts.py",
                contract_tests,
            ),
            EdgeQuality.EXPLICIT,
            (_pytest_member(contract_tests),),
            fallback="OWNER:E3",
        ),
    )


def representative_catalog(required_context: ExecutionContext) -> EvidenceCatalog:
    """Return the complete Stage-2 S1, M2, E3, and cross-domain catalog."""
    families = (
        _family(
            "s1.workspace_path_containment",
            "S1 path resolution keeps requested resources inside the bound workspace root.",
            "S1",
            "workspace_containment",
            (
                "Gepetto/EC/file_service/path_resolver.py",
                "Gepetto/EC/file_service/tests/test_path_resolver.py",
            ),
            EdgeQuality.EXPLICIT,
            (_pytest_member("Gepetto/EC/file_service/tests/test_path_resolver.py"),),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.file_io_search_resource_bounds",
            "S1 file operations and search enforce content, result, path, and resource bounds.",
            "S1",
            "file_io_resources",
            (
                "Gepetto/EC/file_service/bounds.py",
                "Gepetto/EC/file_service/file_ops.py",
                "Gepetto/EC/file_service/tests/test_bounds.py",
                "Gepetto/EC/file_service/tests/test_file_ops.py",
                "Gepetto/EC/file_service/tests/test_mcp_search_content.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_file_ops.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_bounds.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_search_content.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "shared.input_bound_parity",
            "Canonical file-operation input bounds agree across declarations and runtime seams.",
            "S1",
            "input_bound_parity",
            (
                "Gepetto/EC/contracts/domains/fileops.py",
                "Gepetto/EC/contracts/tests/test_domain_fileops.py",
                "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/contracts/tests/test_domain_fileops.py"),
                _pytest_member("Gepetto/EC/contracts/tests/test_runtime_alignment.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "s1.http_projection",
            "S1 HTTP routes preserve file-operation request, response, and failure semantics.",
            "S1",
            "http_projection",
            (
                "Gepetto/EC/file_service/adapters/http_adapter.py",
                "Gepetto/EC/file_service/adapters/http_common.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_fileops.py",
                "Gepetto/EC/file_service/tests/test_http_adapter.py",
            ),
            EdgeQuality.EXPLICIT,
            (_pytest_member("Gepetto/EC/file_service/tests/test_http_adapter.py"),),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.mcp_projection",
            "S1 MCP tools preserve file-operation inputs, outputs, errors, and write dispatch.",
            "S1",
            "mcp_projection",
            (
                "Gepetto/EC/file_service/adapters/mcp_adapter.py",
                "Gepetto/EC/file_service/tests/test_mcp_reads.py",
                "Gepetto/EC/file_service/tests/test_mcp_writes.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_reads.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_writes.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "m2.identity_binding",
            "Process-anchor and IP bindings resolve an S1 request to the governed M2 client identity.",
            "M2",
            "identity_binding",
            (
                "Gepetto/EC/file_service/identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_client_settings.py",
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_identity_resolver.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_client_settings.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "governance.ops_authorization",
            "Governance settings and operations authorize S1 actions and preserve denial semantics.",
            "M2",
            "governance_authorization",
            (
                "Gepetto/EC/file_service/tests/test_client_settings.py",
                "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_ops_authz.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_denied_failure_class.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "governance.session_approval_poll",
            "Session requests, approvals, denials, revocation, and poll outcomes form one governed lifecycle.",
            "M2",
            "session_approval_lifecycle",
            (
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_ops_sessions_wire.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_governance.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "s1.workspace_root_isolation",
            "Concurrent clients retain isolated workspace roots across S1 request handling.",
            "S1",
            "workspace_root_isolation",
            (
                "Gepetto/EC/file_service/adapters/http_deps.py",
                "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
            ),
            EdgeQuality.EXPLICIT,
            (_pytest_member("Gepetto/EC/file_service/tests/test_workspace_root_per_client.py"),),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.pending_write_integrity",
            "Pending and automatic writes preserve pre-hash, staged content, and final-file integrity.",
            "S1",
            "pending_write_integrity",
            (
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py",
                "Gepetto/EC/file_service/pending_maintenance.py",
                "Gepetto/EC/file_service/tests/test_mcp_edit.py",
                "Gepetto/EC/file_service/tests/test_write_executor.py",
                "Gepetto/EC/file_service/write_executor.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_write_executor.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_edit.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.persistence_bootstrap",
            "S1 persistence bootstrap and startup maintenance produce a usable current schema.",
            "S1",
            "persistence_bootstrap",
            (
                "Gepetto/EC/file_service/migrations/001_initial_schema.sql",
                "Gepetto/EC/file_service/migrations/002_pending_writes.sql",
                "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py",
                "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_persistence_bootstrap.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_startup_maintenance.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.ui_dto_response_shape",
            "S1 UI-facing governance and session DTOs reject drift and preserve response shapes.",
            "S1",
            "ui_dto_contract",
            (
                "Gepetto/EC/file_service/dtos/ui/governance.py",
                "Gepetto/EC/file_service/dtos/ui/sessions.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "shared.tool_catalog_contract",
            "Capability manifest, MCP schema, and dispatch surfaces agree with canonical tool declarations.",
            "S1",
            "capability_dispatch_parity",
            (
                "Gepetto/EC/contracts/capability_manifest.py",
                "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                "Gepetto/EC/contracts/tests/test_capability_manifest.py",
                "Gepetto/EC/contracts/tool_catalog.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/contracts/tests/test_capability_manifest.py"),
                _pytest_member(
                    "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                    MemberRole.NON_VACUITY,
                ),
            ),
            fallback="GLOBAL",
            non_vacuity_required=True,
        ),
    )
    m2_families = _m2_families()
    dev_families = devinfra_families()
    assessment_families = _assessment_families()
    directory_scoped = scoped_families()
    shared_families = cross_domain_families()
    ec_bootstrap_families = bootstrap_families()
    all_families = (
        families + m2_families + dev_families + assessment_families
        + directory_scoped + shared_families + ec_bootstrap_families
    )
    blocking_families = tuple(
        family for family in all_families
        if any(member.required for member in family.members)
    )
    s1_blocking = tuple(family.id for family in blocking_families if family.owner == "S1")
    m2_blocking = tuple(family.id for family in blocking_families if family.owner == "M2")
    e3_blocking = tuple(family.id for family in blocking_families if family.owner == "E3")
    bootstrap_blocking = tuple(
        family.id for family in blocking_families if family.owner == BOOTSTRAP_OWNER
    )
    return EvidenceCatalog(
        schema_version=SCHEMA_VERSION,
        families=all_families,
        provider_contexts=(
            ProviderContext(PYTEST_PROVIDER, required_context),
            ProviderContext(FULL_PYTEST_PROVIDER, required_context),
            ProviderContext(
                ELEVATED_PYTEST_PROVIDER,
                replace(required_context, privilege=PrivilegeLevel.ELEVATED),
            ),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, required_context),
        ),
        owner_boundaries=(
            OwnerBoundary(
                "S1", ("Gepetto/EC/file_service/",),
                s1_blocking, (), False,
            ),
            OwnerBoundary(
                "M2", ("Gepetto/M2/",),
                m2_blocking, (), False,
            ),
            OwnerBoundary(
                "E3", ("Gepetto/E3/assessment/", "Gepetto/E3/devtools/", "tools/"),
                e3_blocking, (), False,
            ),
            # complete=True, and unlike its three neighbours that claim is
            # provable: the Family's trigger is the whole prefix and its member
            # selects the whole module, so every path this boundary owns is
            # both mapped and executed by construction. The partition proof
            # lives in tests/test_bootstrap_catalog.py and fails if that ever
            # stops being true.
            OwnerBoundary(
                BOOTSTRAP_OWNER, (BOOTSTRAP_PREFIX,),
                bootstrap_blocking, (), True,
            ),
        ),
        irrelevant_surfaces=("Gepetto/EC/file_service/README.md",),
    )
