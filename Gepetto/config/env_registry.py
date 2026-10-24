"""Governed registry of production runtime environment access."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Callable

CONFIG_FINGERPRINT_ENV = "GEPETTO_CONFIG_FINGERPRINT"

# The instance directory holding the machine-local sources (runtime.local.json,
# client_topology.local.json) when they live outside the bundle. Not a config
# value but a source LOCATION, like GEPETTO_ROOT; validated like GEPETTO_UI_ROOT
# (absolute only) by `config.loader.resolve_instance_dir`, its only reader.
INSTANCE_DIR_ENV = "GEPETTO_INSTANCE_DIR"


class EnvReason(StrEnum):
    SOURCE_OVERRIDE = "SOURCE_OVERRIDE"
    SNAPSHOT_TRANSPORT = "SNAPSHOT_TRANSPORT"
    PROCESS_BOUNDARY = "PROCESS_BOUNDARY"
    HOST_INTEGRATION = "HOST_INTEGRATION"


@dataclass(frozen=True, slots=True)
class SourceOverride:
    config_path: str
    cast: Callable[[str], object]
    empty_as_unset: bool = False
    absolute_only: bool = False


SOURCE_OVERRIDES: dict[str, SourceOverride] = {
    "GEPETTO_ACCESS_HOST": SourceOverride("services.access.host", str),
    "GEPETTO_ACCESS_PORT": SourceOverride("services.access.port", int),
    "GEPETTO_ROUTER_HOST": SourceOverride("services.router.host", str),
    "GEPETTO_ROUTER_PORT": SourceOverride("services.router.port", int),
    "GEPETTO_CADDY_HOST": SourceOverride("services.caddy.host", str),
    "GEPETTO_CADDY_PORT": SourceOverride("services.caddy.port", int),
    "GEPETTO_M2_HOST": SourceOverride("services.m2.host", str),
    "GEPETTO_M2_PORT": SourceOverride("services.m2.port", int),
    "GEPETTO_WORKERBEE_HOST": SourceOverride("services.workerbee.host", str),
    "GEPETTO_WORKERBEE_PORT": SourceOverride("services.workerbee.port", int),
    "GEPETTO_SPARK_ENDPOINT": SourceOverride("spark.endpoint", str),
    "GEPETTO_UI_ROOT": SourceOverride(
        "paths.ui_root", str, absolute_only=True
    ),
}


# Direct ENV reads outside canonical source assembly, each retained as a named
# boundary with the reason it survives. The architecture guard binds variable AND
# file, so a new read -- or the same read copied into another module -- fails.
DIRECT_ENV_REGISTRY: dict[tuple[str, str], EnvReason] = {
    ("Gepetto/config/loader.py", "GEPETTO_ROOT"): EnvReason.SOURCE_OVERRIDE,
    ("Gepetto/config/loader.py", INSTANCE_DIR_ENV): EnvReason.SOURCE_OVERRIDE,
    ("Gepetto/config/loader.py", CONFIG_FINGERPRINT_ENV): EnvReason.SNAPSHOT_TRANSPORT,
    ("Gepetto/EC/bootstrap/campaign.py", "*"): EnvReason.SNAPSHOT_TRANSPORT,
    ("Gepetto/EC/bootstrap/spawn.py", "*"): EnvReason.PROCESS_BOUNDARY,
    # BL-162 GM-3: the crash-log dir when config itself failed to load -- by
    # definition no config can carry it.
    ("Gepetto/EC/bootstrap/__main__.py", "LOCALAPPDATA"): EnvReason.HOST_INTEGRATION,
    ("Gepetto/M2/caller_gate.py", "GEPETTO_CADDY_HOST"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/router/config/loader.py", "ROUTER_*"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/bounds.py", "GEPETTO_FIND_MAX_SCANNED_ENTRIES"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/bounds.py", "GEPETTO_READ_BYTE_CEILING"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/bounds.py", "GEPETTO_BATCH_BYTE_CEILING"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/adapters/mcp_adapter.py", "GEPETTO_MCP_DEBUG"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/adapters/mcp_adapter.py", "ACCESS_ADAPTER_ANCHOR"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/file_service/adapters/mcp_adapter.py", "ACCESS_CLIENT_ID"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/device_agents/app/api/runtime.py", "GEPETTO_SCRIPTS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/device_agents/app/api/runtime.py", "OLLAMA_BASE_URL"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/device_agents/app/core/agent_info.py", "GEPETTO_SCRIPTS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/device_agents/app/core/agent_info.py", "GEPETTO_IDENTITY_FILE"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/EC/device_agents/app/core/spec_loader.py", "GEPETTO_SPECS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/Epoptis/dependency_reporting/adapters.py", "GITHUB_TOKEN"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/Epoptis/dependency_reporting/adapters.py", "WINGET_DISABLE_INTERACTIVITY"): EnvReason.HOST_INTEGRATION,
    # The observed-environment child envelope inherits the parent environment
    # minus the removed Python/uv variables (`ChildEnvelope.environment`).
    ("Gepetto/Epoptis/dependency_reporting/probes.py", "*"): EnvReason.PROCESS_BOUNDARY,
    ("Gepetto/Epoptis/dependency_reporting/probes.py", "GEPETTO_PM_HOME"): EnvReason.HOST_INTEGRATION,
    ("Gepetto/Epoptis/dependency_reporting/probes.py", "USERPROFILE"): EnvReason.HOST_INTEGRATION,
    ("Gepetto/Epoptis/dependency_reporting/probes.py", "ProgramFiles"): EnvReason.HOST_INTEGRATION,
    ("Gepetto/Epoptis/dependency_reporting/probes.py", "SystemRoot"): EnvReason.HOST_INTEGRATION,
}


# Product proof records (Amendment v0.3) for the properties this registry is
# the data of; the shape `EC/contracts/proof_records.py` loads. A pure literal:
# the root proof-register validator reads it as data instead of importing it,
# so this module gains no new consumer.
PROOFS = (
    {"proof_id": "config.env.direct_reads_registered",
     "property": "Every direct runtime-environment read in production code is registered here with its reason, and "
                 "a dynamic read happens only in canonical source assembly.",
     "owner": "Gepetto.Config", "world": "root", "proposed_roles": ("ORACLE",),
     "evidence_associations": (
         "Gepetto/config/tests/test_env_architecture.py::test_every_direct_production_env_read_is_registered",)},
    {"proof_id": "config.precedence",
     "property": "Environment beats local beats default for every service key, the exported ENV keys land in config, "
                 "and an unreachable config layer is a named failure; consumers read through the resolver.",
     "owner": "Gepetto.Config", "world": "root", "proposed_roles": ("ORACLE", "WIRING", "NON_VACUITY"),
     "evidence_associations": (
         "Gepetto/config/tests/test_loader.py::TestLoadConfig",
         "Gepetto/config/tests/test_loader.py::TestServiceEnvOverrides",
         "Gepetto/M2/tests/test_service_config.py::TestEnvOverride",
         "Gepetto/EC/router/tests/test_config_loader.py::test_router_bind_host_comes_from_gepetto_config",
         "Gepetto/EC/router/tests/test_config_loader.py::test_unreachable_config_layer_is_a_named_failure")},
    {"proof_id": "config.connectivity.guard_modules_live",
     "property": "Every admitted connectivity guard module still exists.",
     "owner": "Gepetto.Config", "world": "root", "proposed_roles": ("NON_VACUITY",),
     "evidence_associations": (
         "Gepetto/config/tests/test_connectivity.py::test_every_admitted_guard_module_still_exists",)},
)
