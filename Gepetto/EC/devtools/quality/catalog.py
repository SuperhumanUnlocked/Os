# ---
# Header_Standard: "V1.4"
# Title: "Development Quality Representative Catalog"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.EC.DevQuality.Catalog"
# FilePath: "Gepetto/EC/devtools/quality/catalog.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validated deterministic planner catalog and a three-Family real seed for S1, development infrastructure, and shared contract evidence."
# DocID: "bl118-quality-catalog-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.DevQuality.Contracts"]
# DependsOn: []
# ---

"""Validated catalog metadata and the deliberately small AP-2a seed."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Self

from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    MemberDerivation,
    MemberRole,
    catalog_digest,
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


def representative_catalog(required_context: ExecutionContext) -> EvidenceCatalog:
    """Return only the three real AP-2a pattern Families."""
    s1 = EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id="s1.workspace_path_containment",
        property="S1 path resolution keeps requested resources inside the bound workspace root.",
        owner="S1",
        category="governance_authorization",
        triggers=(
            "Gepetto/EC/file_service/path_resolver.py",
            "Gepetto/EC/file_service/tests/test_path_resolver.py",
        ),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback="OWNER:S1",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(EvidenceMember(
            "pytest:path_resolver_oracle", PYTEST_PROVIDER, MemberRole.ORACLE,
            MemberDerivation.INDEPENDENT,
        ),),
    )
    dev = EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id="dev.lane_provenance",
        property="Development commands execute from the assigned lane and canonical package origin.",
        owner="DevelopmentInfrastructure",
        category="execution_process_integrity",
        triggers=(
            "Gepetto/EC/devtools/provenance.py",
            "Gepetto/EC/devtools/tests/test_provenance.py",
        ),
        edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
        fallback="OWNER:DevelopmentInfrastructure",
        semantic_proof_required=True,
        non_vacuity_required=False,
        members=(EvidenceMember(
            "pytest:lane_provenance_oracle", PYTEST_PROVIDER, MemberRole.ORACLE,
            MemberDerivation.INDEPENDENT,
        ),),
    )
    shared = EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id="shared.tool_catalog_contract",
        property="Canonical tool declarations remain valid across producer and consumer projections.",
        owner="Shared",
        category="contract_parity",
        triggers=(
            "Gepetto/EC/contracts/tests/test_tool_catalog.py",
            "Gepetto/EC/contracts/tool_catalog.py",
        ),
        edge_quality=EdgeQuality.INCOMPLETE,
        fallback="GLOBAL",
        semantic_proof_required=True,
        non_vacuity_required=True,
        members=(
            EvidenceMember(
                "pytest:tool_catalog_oracle", PYTEST_PROVIDER, MemberRole.ORACLE,
                MemberDerivation.INDEPENDENT,
            ),
            EvidenceMember(
                "pytest:tool_catalog_non_vacuity", PYTEST_PROVIDER, MemberRole.NON_VACUITY,
                MemberDerivation.INDEPENDENT,
            ),
        ),
    )
    return EvidenceCatalog(
        schema_version=SCHEMA_VERSION,
        families=(s1, dev, shared),
        provider_contexts=(
            ProviderContext(PYTEST_PROVIDER, required_context),
            ProviderContext(FULL_PYTEST_PROVIDER, required_context),
        ),
        owner_boundaries=(
            OwnerBoundary(
                "S1", ("Gepetto/EC/file_service/",),
                (s1.id,), (shared.id,), False,
            ),
            OwnerBoundary(
                "DevelopmentInfrastructure", ("Gepetto/EC/devtools/",),
                (dev.id,), (shared.id,), False,
            ),
        ),
        irrelevant_surfaces=("Gepetto/EC/file_service/README.md",),
    )
