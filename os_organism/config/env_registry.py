"""Governed registry of production runtime environment access."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Callable

CONFIG_FINGERPRINT_ENV = "OS_ORGANISM_CONFIG_FINGERPRINT"

# The instance directory holding the machine-local sources (runtime.local.json,
# client_topology.local.json) when they live outside the bundle. Not a config
# value but a source LOCATION, like OS_ORGANISM_ROOT; validated like OS_ORGANISM_UI_ROOT
# (absolute only) by `config.loader.resolve_instance_dir`, its only reader.
INSTANCE_DIR_ENV = "OS_ORGANISM_INSTANCE_DIR"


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
    "OS_ORGANISM_ACCESS_HOST": SourceOverride("services.access.host", str),
    "OS_ORGANISM_ACCESS_PORT": SourceOverride("services.access.port", int),
    "OS_ORGANISM_ROUTER_HOST": SourceOverride("services.router.host", str),
    "OS_ORGANISM_ROUTER_PORT": SourceOverride("services.router.port", int),
    "OS_ORGANISM_CADDY_HOST": SourceOverride("services.caddy.host", str),
    "OS_ORGANISM_CADDY_PORT": SourceOverride("services.caddy.port", int),
    "OS_ORGANISM_M2_HOST": SourceOverride("services.m2.host", str),
    "OS_ORGANISM_M2_PORT": SourceOverride("services.m2.port", int),
    "OS_ORGANISM_WORKERBEE_HOST": SourceOverride("services.workerbee.host", str),
    "OS_ORGANISM_WORKERBEE_PORT": SourceOverride("services.workerbee.port", int),
    "OS_ORGANISM_SPARK_ENDPOINT": SourceOverride("spark.endpoint", str),
    "OS_ORGANISM_UI_ROOT": SourceOverride(
        "paths.ui_root", str, absolute_only=True
    ),
}


# Direct ENV reads outside canonical source assembly, each retained as a named
# boundary with the reason it survives. The architecture guard binds variable AND
# file, so a new read -- or the same read copied into another module -- fails.
DIRECT_ENV_REGISTRY: dict[tuple[str, str], EnvReason] = {
    ("os_organism/config/loader.py", "OS_ORGANISM_ROOT"): EnvReason.SOURCE_OVERRIDE,
    ("os_organism/config/loader.py", INSTANCE_DIR_ENV): EnvReason.SOURCE_OVERRIDE,
    ("os_organism/config/loader.py", CONFIG_FINGERPRINT_ENV): EnvReason.SNAPSHOT_TRANSPORT,
    ("os_organism/EC/bootstrap/campaign.py", "*"): EnvReason.SNAPSHOT_TRANSPORT,
    ("os_organism/EC/bootstrap/spawn.py", "*"): EnvReason.PROCESS_BOUNDARY,
    # BL-162 GM-3: the crash-log dir when config itself failed to load -- by
    # definition no config can carry it.
    ("os_organism/EC/bootstrap/__main__.py", "LOCALAPPDATA"): EnvReason.HOST_INTEGRATION,
    ("os_organism/M2/caller_gate.py", "OS_ORGANISM_CADDY_HOST"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/router/config/loader.py", "ROUTER_*"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/bounds.py", "OS_ORGANISM_FIND_MAX_SCANNED_ENTRIES"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/bounds.py", "OS_ORGANISM_READ_BYTE_CEILING"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/bounds.py", "OS_ORGANISM_BATCH_BYTE_CEILING"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/adapters/mcp_adapter.py", "OS_ORGANISM_MCP_DEBUG"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/adapters/mcp_adapter.py", "ACCESS_ADAPTER_ANCHOR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/file_service/adapters/mcp_adapter.py", "ACCESS_CLIENT_ID"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/api/runtime.py", "OLLAMA_BASE_URL"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/agent_info.py", "OS_ORGANISM_SCRIPTS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/agent_info.py", "OS_ORGANISM_IDENTITY_FILE"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/profile_inventory.py", "OS_ORGANISM_SPECS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/profile_inventory.py", "OS_ORGANISM_SCRIPTS_DIR"): EnvReason.PROCESS_BOUNDARY,
    # Installed Trial approval supplies the variable names. Only those values are compared across admission.
    ("os_organism/EC/device_agents/app/core/resolver.py", "*"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/spec_loader.py", "OS_ORGANISM_SPECS_DIR"): EnvReason.PROCESS_BOUNDARY,
    # The Development unit supplies fixed private paths checked at Agent startup.
    ("os_organism/EC/device_agents/app/core/_window.py", "HOME"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/core/_window.py", "TMPDIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/main.py", "HOME"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/main.py", "TMPDIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/main.py", "OS_ORGANISM_IDENTITY_FILE"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/main.py", "OS_ORGANISM_SPECS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/app/main.py", "OS_ORGANISM_SCRIPTS_DIR"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/deploy/remote/bundle_verify.py", "*"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/EC/device_agents/deploy/_trial_ssh.py", "SystemRoot"): EnvReason.HOST_INTEGRATION,
    ("os_organism/EC/device_agents/deploy/_window_trial.py", "SystemRoot"): EnvReason.HOST_INTEGRATION,
    # Reject host Git overrides before checking the assigned checkout.
    ("os_organism/EC/device_agents/deploy/_window_admission.py", "GIT_DIR"): EnvReason.HOST_INTEGRATION,
    ("os_organism/EC/device_agents/deploy/_window_admission.py", "GIT_WORK_TREE"): EnvReason.HOST_INTEGRATION,
    ("os_organism/EC/device_agents/deploy/_window_admission.py", "GIT_INDEX_FILE"): EnvReason.HOST_INTEGRATION,
    ("os_organism/EC/device_agents/deploy/_window_admission.py", "GIT_COMMON_DIR"): EnvReason.HOST_INTEGRATION,
    ("os_organism/EC/device_agents/deploy/_window_admission.py", "GIT_OBJECT_DIRECTORY"): EnvReason.HOST_INTEGRATION,
    ("os_organism/Epoptis/dependency_reporting/adapters.py", "GITHUB_TOKEN"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/Epoptis/dependency_reporting/adapters.py", "WINGET_DISABLE_INTERACTIVITY"): EnvReason.HOST_INTEGRATION,
    # The observed-environment child envelope inherits the parent environment
    # minus the removed Python/uv variables (`ChildEnvelope.environment`).
    ("os_organism/Epoptis/dependency_reporting/probes.py", "*"): EnvReason.PROCESS_BOUNDARY,
    ("os_organism/Epoptis/dependency_reporting/probes.py", "OS_PM_HOME"): EnvReason.HOST_INTEGRATION,
    ("os_organism/Epoptis/dependency_reporting/probes.py", "USERPROFILE"): EnvReason.HOST_INTEGRATION,
    ("os_organism/Epoptis/dependency_reporting/probes.py", "ProgramFiles"): EnvReason.HOST_INTEGRATION,
    ("os_organism/Epoptis/dependency_reporting/probes.py", "ProgramFiles(x86)"): EnvReason.HOST_INTEGRATION,
    ("os_organism/Epoptis/dependency_reporting/probes.py", "SystemRoot"): EnvReason.HOST_INTEGRATION,
}
