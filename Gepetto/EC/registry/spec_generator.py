# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Spec Generator"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/spec_generator.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Generate Agent Spec YAML files from Registry DB (BL-032 AP-b5): device-scoped, schema-v2, aliases-normalized."
# DocID: "a1b2c3d4e5f6789012345678901abcd1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml@6.0"]
# ---
"""
S0 Spec Generator (BL-032 AP-b5).

Generates one YAML file per profile with `runtime_instance.agent_spec != NULL`.

Schema-v2 assembly:
  - Identity + technical config    <- Profile (model_handle, container_image,
                                     port, runtime, runtime_version)
  - Runtime state                  <- RuntimeInstance
  - Full spec (defaults, constraints,
    exec_template.argv/env, expansion,
    metadata, schema_version)      <- RuntimeInstance.agent_spec JSON
  - exec_template.script_name      <- Filesystem scan (Option 4b,
                                     "script-is-truth" principle)
  - aliases                        <- Normalized to [profile_alias]
                                     (BL-043 follow-up: field may be
                                     removed entirely after Agent
                                     compatibility is re-confirmed)

The Spark Agent reads the emitted YAML via spec_loader.py unchanged -
this module does not touch Agent-side code (per WP section 9 scope boundary).

Filenames are derived from profile_alias directly:
    local2.vllm.qwen332b  ->  local2.vllm.qwen332b.yaml

Usage (standalone):
    from Gepetto.EC.registry.spec_generator import generate_specs_for_device
    results = generate_specs_for_device(store, "local2", output_dir, script_dir)

Usage (via admin CLI):
    python -m Gepetto.EC.registry.admin generate-specs --device local2
    python -m Gepetto.EC.registry.admin generate-specs --all
    python -m Gepetto.EC.registry.admin generate-specs --device local2 --output <path>
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.sync_parser import (
    SyncError,
    is_profile_script,
    parse_profile_script,
)

logger = logging.getLogger(__name__)


# =====================================================================
# Result types
# =====================================================================


@dataclass(frozen=True)
class SpecResult:
    """Result of generating a single spec file.

    On success: `filename` is set, `error` is None.
    On failure: `error` carries the reason; `filename` may still be set
    if the failure was post-filename-derivation (e.g., write error).
    """

    profile_alias: str
    filename: str
    success: bool
    error: Optional[str] = None


# =====================================================================
# Public API
# =====================================================================


def _derive_filename(profile_alias: str) -> str:
    """Derive the YAML filename from profile_alias.

    After BL-032: filename stem == profile_alias (no more PK vs filename
    mismatch, no more alias fallback needed in the Agent).
    """
    return f"{profile_alias}.yaml"


def _scan_script_names(script_dir: Path) -> dict[str, str]:
    """Scan script_dir and return {profile_alias: script_filename}.

    Uses sync_parser to reliably extract the profile_alias from each
    start-script's metadata block (same contract as AP-b3 sync-profiles).
    Scripts without a block or with a parse error are silently skipped -
    they are generator-input, not generator-output.

    Option 4b rationale: "script-is-truth". The YAML's
    exec_template.script_name is always in sync with the actual filename
    on disk, because we derive it from the filesystem at generation time
    rather than caching it in the DB.
    """
    result: dict[str, str] = {}
    for path in sorted(script_dir.glob("*.sh")):
        if not is_profile_script(path):
            continue
        try:
            meta = parse_profile_script(path)
        except SyncError:
            # Malformed scripts are the province of sync-profiles, not us.
            continue
        if meta is None:
            continue
        result[meta.profile_alias] = path.name
    return result


def _build_spec_dict(
    inst: InstanceWithProfile,
    script_name: Optional[str],
) -> dict[str, Any]:
    """Build the YAML-bound spec dict for one instance.

    Assembly sources (by section):
      profile.*               <- InstanceWithProfile columns (identity + tech)
      profile.aliases         <- Normalized: [profile_alias] only
      schema_version          <- agent_spec.schema_version
      defaults                <- agent_spec.defaults
      overridables            <- agent_spec.overridables
      constraints             <- agent_spec.constraints
      exec_template.argv+env  <- agent_spec.exec_template
      exec_template.script_name <- filesystem scan (None if not found)
      expansion               <- agent_spec.expansion
      metadata                <- agent_spec.metadata

    Raises ValueError if agent_spec is absent - the caller is expected
    to filter these out beforehand.
    """
    spec_data = inst.agent_spec_dict
    if spec_data is None:
        raise ValueError(
            f"Instance {inst.profile_alias!r} has no agent_spec"
        )

    # --- profile section (from InstanceWithProfile columns) ---
    profile: dict[str, Any] = {
        "id": inst.profile_alias,
        # BL-032 AP-b5: aliases is normalized to [profile_alias].
        # Legacy IDs like "vllm-qwen32b-fp4" are intentionally dropped.
        # See BL-043 for the open question of whether the field should
        # be removed entirely in a future cleanup.
        "aliases": [inst.profile_alias],
        "runtime": inst.runtime,
    }
    if inst.runtime_version:
        profile["runtime_version"] = inst.runtime_version
    profile["model"] = inst.model_handle
    if inst.container_image:
        profile["image"] = inst.container_image
    if inst.port is not None:
        profile["port"] = inst.port

    # --- exec_template: merge agent_spec template with filesystem-derived
    #     script_name (Option 4b) ---
    exec_tmpl = dict(spec_data.get("exec_template", {}))
    if script_name is not None:
        exec_tmpl["script_name"] = script_name

    # --- assemble final spec (section order = agent-compatible layout) ---
    spec: dict[str, Any] = {
        "schema_version": spec_data.get("schema_version", "1.1"),
        "profile": profile,
    }
    # Optional top-level sections: include only if present in agent_spec.
    for key in ("defaults", "overridables", "constraints"):
        if spec_data.get(key) is not None:
            spec[key] = spec_data[key]
    if exec_tmpl:
        spec["exec_template"] = exec_tmpl
    for key in ("expansion", "metadata"):
        if spec_data.get(key) is not None:
            spec[key] = spec_data[key]

    return spec


def _spec_to_yaml(spec: dict[str, Any], profile_alias: str) -> str:
    """Render spec dict to YAML with a human-friendly header comment."""
    profile = spec.get("profile", {})
    header = (
        f"# Profile Spec: {profile_alias}\n"
        f"# Schema Version: {spec.get('schema_version', '1.1')}\n"
        f"# Generated from S0 Registry (BL-032)\n"
        f"# Description: {profile.get('runtime', 'unknown')} runtime "
        f"for {profile.get('model', 'unknown')}\n"
        "\n"
    )
    body = yaml.dump(
        spec,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
        width=120,
    )
    return header + body


def generate_spec_for_instance(
    inst: InstanceWithProfile,
    script_name: Optional[str],
) -> tuple[str, str]:
    """Pure function: (filename, yaml_content) for one instance.

    No filesystem writes. Caller is expected to have already filtered
    out instances without agent_spec.
    """
    spec_dict = _build_spec_dict(inst, script_name)
    filename = _derive_filename(inst.profile_alias)
    content = _spec_to_yaml(spec_dict, inst.profile_alias)
    return filename, content


def generate_specs_for_device(
    store: RegistryStore,
    device_id: str,
    output_dir: Path,
    script_dir: Optional[Path] = None,
) -> list[SpecResult]:
    """Generate Agent Spec YAMLs for all Heavy profiles on one device.

    Only profiles with a non-NULL `agent_spec` produce output. Ollama
    profiles (agent_spec=NULL by design) are silently skipped.

    Args:
        store:        Open RegistryStore
        device_id:    Device to scope generation to
        output_dir:   Target directory (created if missing)
        script_dir:   Optional - if given, scanned for start-scripts to
                      populate exec_template.script_name. When None,
                      generated YAMLs omit script_name (will break Agent;
                      only useful for tests that don't exercise Agent).

    Returns:
        list[SpecResult] - one per emitted profile (or attempted emission).
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    # Filesystem-derived script-name map (Option 4b).
    script_map: dict[str, str] = {}
    if script_dir is not None and script_dir.is_dir():
        script_map = _scan_script_names(script_dir)

    instances = store.list_instances_with_profiles_for_device(device_id)
    results: list[SpecResult] = []

    for inst in instances:
        if inst.agent_spec is None:
            # Ollama / uncontrolled runtimes - not our concern.
            continue

        filename = _derive_filename(inst.profile_alias)
        try:
            script_name = script_map.get(inst.profile_alias)  # may be None
            _, content = generate_spec_for_instance(inst, script_name)
        except Exception as e:
            results.append(SpecResult(
                profile_alias=inst.profile_alias,
                filename=filename,
                success=False,
                error=f"assembly failed: {e}",
            ))
            logger.error("Failed to assemble %s: %s", inst.profile_alias, e)
            continue

        out_path = output_dir / filename
        try:
            out_path.write_text(content, encoding="utf-8")
        except OSError as e:
            results.append(SpecResult(
                profile_alias=inst.profile_alias,
                filename=filename,
                success=False,
                error=f"write failed: {e}",
            ))
            logger.error("Failed to write %s: %s", filename, e)
            continue

        results.append(SpecResult(
            profile_alias=inst.profile_alias,
            filename=filename,
            success=True,
        ))
        logger.info("Generated: %s", filename)

    return results
