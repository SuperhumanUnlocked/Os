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
# Summary: "Generate Agent Spec YAML files from Registry DB data."
# DocID: "a1b2c3d4e5f6789012345678901abcd1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml@6.0"]
# ---
"""
S0 Spec Generator — Registry → Agent Spec YAML.

Generates one YAML file per runtime_instance with agent_spec != NULL.
Data assembly:
  - profile.id, profile.model, profile.runtime, profile.image,
    exec_template.script_name from INSTANCE COLUMNS (single source)
  - defaults, constraints, overridables, expansion, metadata
    from AGENT_SPEC JSON (single source)

The generated YAML is a derived artifact. Spark Agent reads it
via spec_loader.py — no code changes on Spark side.

Usage (standalone):
    from Gepetto.EC.registry.spec_generator import generate_specs
    results = generate_specs(store, output_dir)

Usage (via admin CLI):
    python -m Gepetto.EC.registry.admin generate-specs --output D:\\Lab\\Spark\\agent\\specs\\
"""
from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


# =====================================================================
# Result types
# =====================================================================

@dataclass
class SpecResult:
    """Result of generating a single spec file."""

    runtime_profile_id: str
    filename: str
    success: bool
    error: Optional[str] = None


@dataclass
class VerifyResult:
    """Result of verifying a generated spec against an existing file."""

    runtime_profile_id: str
    filename: str
    match: bool
    differences: list[str]


# =====================================================================
# YAML generation
# =====================================================================

def _build_spec_dict(instance: RuntimeInstance) -> dict[str, Any]:
    """Build a spec dictionary from a RuntimeInstance.

    Assembles the YAML structure from:
      - Instance columns: profile.id, model, runtime, image, port, script_name
      - agent_spec JSON: schema_version, aliases, defaults, overridables,
        constraints, exec_template, expansion, metadata
    """
    spec_data = instance.agent_spec_dict
    if spec_data is None:
        raise ValueError(
            f"Instance '{instance.runtime_profile_id}' has no agent_spec"
        )

    # Profile section: from instance columns + spec aliases
    profile: dict[str, Any] = {
        "id": instance.runtime_profile_id,
    }
    if spec_data.get("aliases"):
        profile["aliases"] = spec_data["aliases"]
    profile["runtime"] = instance.runtime
    if instance.runtime_version:
        profile["runtime_version"] = instance.runtime_version
    profile["model"] = instance.model_id
    if instance.container_image:
        profile["image"] = instance.container_image
    if instance.port is not None:
        profile["port"] = instance.port

    # exec_template: merge script_name from instance column with
    # argv/env from agent_spec (script_name is single-sourced on instance)
    exec_tmpl = dict(spec_data.get("exec_template", {}))
    if instance.start_script:
        exec_tmpl["script_name"] = instance.start_script

    # Build the full spec
    spec: dict[str, Any] = {}
    spec["schema_version"] = spec_data.get("schema_version", "1.1")
    spec["profile"] = profile

    # Optional sections — only include if present
    if spec_data.get("defaults"):
        spec["defaults"] = spec_data["defaults"]

    if spec_data.get("overridables"):
        spec["overridables"] = spec_data["overridables"]

    if spec_data.get("constraints"):
        spec["constraints"] = spec_data["constraints"]

    if exec_tmpl:
        spec["exec_template"] = exec_tmpl

    if spec_data.get("expansion"):
        spec["expansion"] = spec_data["expansion"]

    if spec_data.get("metadata"):
        spec["metadata"] = spec_data["metadata"]

    return spec


def _spec_to_yaml(spec: dict[str, Any], runtime_profile_id: str) -> str:
    """Render a spec dictionary to YAML string with header comment."""
    # Header comment matching existing Spark spec format
    profile = spec.get("profile", {})
    header = (
        f"# Profile Spec: {runtime_profile_id}\n"
        f"# Schema Version: {spec.get('schema_version', '1.1')}\n"
        f"# Generated from S0 Registry\n"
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


def _derive_filename(runtime_profile_id: str) -> str:
    """Derive the YAML filename from runtime_profile_id.

    Convention: Registry PK used directly as filename, .yaml extension.
    Examples:
      vllm-qwen32b-fp4 → vllm-qwen32b-fp4.yaml
      trt-llama70b-fp4 → trt-llama70b-fp4.yaml
      ollama-qwen2.5:32b → ollama-qwen2.5:32b.yaml  (won't be generated, agent_spec=NULL)

    After WP 3.4 harmonization, Registry PK = profile.id = filename stem.
    The old dual-convention (underscores in specs, hyphens in runtimes.yaml)
    is eliminated.
    """
    return runtime_profile_id + ".yaml"


# =====================================================================
# Public API
# =====================================================================

def generate_spec(instance: RuntimeInstance) -> tuple[str, str]:
    """Generate YAML content for a single instance.

    Returns (filename, yaml_content).
    Raises ValueError if instance has no agent_spec.
    """
    spec_dict = _build_spec_dict(instance)
    filename = _derive_filename(instance.runtime_profile_id)
    content = _spec_to_yaml(spec_dict, instance.runtime_profile_id)
    return filename, content


def generate_specs(
    store: RegistryStore,
    output_dir: Path,
    *,
    overwrite: bool = True,
) -> list[SpecResult]:
    """Generate Agent Spec YAML files for all instances with agent_spec.

    Args:
        store: Registry store to read from
        output_dir: Directory to write YAML files to
        overwrite: If True, overwrite existing files (default True)

    Returns:
        List of SpecResult for each instance processed
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    instances = store.list_instances()
    results: list[SpecResult] = []

    for inst in instances:
        if inst.agent_spec is None:
            continue

        try:
            filename, content = generate_spec(inst)
            out_path = output_dir / filename

            if out_path.exists() and not overwrite:
                results.append(SpecResult(
                    runtime_profile_id=inst.runtime_profile_id,
                    filename=filename,
                    success=False,
                    error="File exists (overwrite=False)",
                ))
                continue

            out_path.write_text(content, encoding="utf-8")
            results.append(SpecResult(
                runtime_profile_id=inst.runtime_profile_id,
                filename=filename,
                success=True,
            ))
            logger.info("Generated: %s", filename)
        except Exception as e:
            results.append(SpecResult(
                runtime_profile_id=inst.runtime_profile_id,
                filename=_derive_filename(inst.runtime_profile_id),
                success=False,
                error=str(e),
            ))
            logger.error("Failed to generate %s: %s", inst.runtime_profile_id, e)

    return results


def verify_specs(
    store: RegistryStore,
    reference_dir: Path,
) -> list[VerifyResult]:
    """Compare generated specs against existing reference specs.

    For each instance with agent_spec:
      1. Generate the spec YAML in memory
      2. Find the reference YAML by scanning reference_dir for a file
         whose profile.id or aliases match the runtime_profile_id
      3. Compare the parsed structures (ignoring comments)

    The alias-based matching handles the filename convention mismatch:
    Registry PKs are like 'vllm-qwen32b-fp4' but existing Spark spec
    filenames use 'vllm_qwen32b.yaml' (based on original profile.id).

    Returns list of VerifyResult with match status and differences.
    """
    # Build index: alias/profile.id → (filename, parsed data)
    ref_index = _build_reference_index(reference_dir)

    instances = store.list_instances()
    results: list[VerifyResult] = []

    for inst in instances:
        if inst.agent_spec is None:
            continue

        gen_filename = _derive_filename(inst.runtime_profile_id)

        # Find reference by: runtime_profile_id, or any alias in agent_spec
        ref_match = ref_index.get(inst.runtime_profile_id)
        if not ref_match and inst.agent_spec_dict:
            for alias in inst.agent_spec_dict.get("aliases", []):
                ref_match = ref_index.get(alias)
                if ref_match:
                    break

        if not ref_match:
            results.append(VerifyResult(
                runtime_profile_id=inst.runtime_profile_id,
                filename=gen_filename,
                match=False,
                differences=[
                    f"No reference spec found for '{inst.runtime_profile_id}' "
                    f"in {reference_dir}"
                ],
            ))
            continue

        ref_filename, ref_data = ref_match
        try:
            spec_dict = _build_spec_dict(inst)
            diffs = _compare_specs(spec_dict, ref_data, ref_filename)
            results.append(VerifyResult(
                runtime_profile_id=inst.runtime_profile_id,
                filename=ref_filename,
                match=len(diffs) == 0,
                differences=diffs,
            ))
        except Exception as e:
            results.append(VerifyResult(
                runtime_profile_id=inst.runtime_profile_id,
                filename=ref_filename,
                match=False,
                differences=[f"Error during verification: {e}"],
            ))

    return results


def _build_reference_index(
    reference_dir: Path,
) -> dict[str, tuple[str, dict[str, Any]]]:
    """Build an index of reference specs by profile.id and aliases.

    Returns dict: key (profile.id or alias) → (filename, parsed_data).
    """
    index: dict[str, tuple[str, dict[str, Any]]] = {}
    if not reference_dir.exists():
        return index

    for f in sorted(reference_dir.glob("*.yaml")):
        try:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if not data or "profile" not in data:
                continue
            profile = data["profile"]
            pid = profile.get("id", "")
            aliases = profile.get("aliases", [])
            for key in [pid] + aliases:
                if key:
                    index[key] = (f.name, data)
        except Exception:
            continue

    return index


def _compare_specs(
    generated: dict[str, Any],
    reference: dict[str, Any],
    filename: str,
) -> list[str]:
    """Deep-compare two spec dictionaries. Returns list of differences.

    Compares key sections: profile, defaults, overridables, constraints,
    exec_template, expansion, metadata. Ignores comment differences
    (YAML comments are not preserved in parsed data).

    The 'profile' section is compared field-by-field so that expected
    differences (e.g., profile.id = Registry PK vs original) are
    reported individually rather than masking real data bugs.
    """
    diffs: list[str] = []

    # Profile: field-level comparison (not monolithic)
    gen_profile = generated.get("profile", {})
    ref_profile = reference.get("profile", {})
    all_profile_keys = set(gen_profile) | set(ref_profile)
    for key in sorted(all_profile_keys):
        gv = gen_profile.get(key)
        rv = ref_profile.get(key)
        if gv != rv:
            diffs.append(
                f"{filename}: profile.{key} differs — "
                f"generated={_truncate(gv)} vs reference={_truncate(rv)}"
            )

    # All other sections: monolithic comparison
    sections = [
        "schema_version", "defaults", "overridables",
        "constraints", "exec_template", "expansion", "metadata",
    ]

    for section in sections:
        gen_val = generated.get(section)
        ref_val = reference.get(section)

        if gen_val is None and ref_val is None:
            continue
        if gen_val is None and ref_val is not None:
            diffs.append(f"{filename}: section '{section}' missing in generated")
            continue
        if gen_val is not None and ref_val is None:
            diffs.append(f"{filename}: section '{section}' extra in generated")
            continue

        if gen_val != ref_val:
            diffs.append(
                f"{filename}: section '{section}' differs — "
                f"generated={_truncate(gen_val)} vs reference={_truncate(ref_val)}"
            )

    return diffs


def _truncate(val: Any, max_len: int = 80) -> str:
    """Truncate a value representation for diff messages."""
    s = repr(val)
    return s if len(s) <= max_len else s[:max_len] + "..."
