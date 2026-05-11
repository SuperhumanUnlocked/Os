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
# Summary: "Generate Agent Spec YAML from Registry DB — pending BL-050 reactivation."
# DocID: "a1b2c3d4e5f6789012345678901abcd1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml@6.0"]
# ---
"""
S0 Spec Generator — Registry → Agent Spec YAML.

The three public functions (generate_spec, generate_specs, verify_specs)
raise NotImplementedError pending BL-050 (Profile Generator) reactivation.
Helper functions (_derive_filename, _spec_to_yaml, _build_reference_index,
_compare_specs, _truncate) and the result dataclasses (SpecResult,
VerifyResult) remain available for reuse.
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
    """Build a spec dictionary from a RuntimeInstance — pending BL-050."""
    raise NotImplementedError(
        "spec_generator._build_spec_dict is pending BL-050 (Profile Generator) "
        "reactivation."
    )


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
    """
    return runtime_profile_id + ".yaml"


# =====================================================================
# Public API
# =====================================================================

def generate_spec(instance: RuntimeInstance) -> tuple[str, str]:
    """Generate YAML content for a single instance — pending BL-050."""
    raise NotImplementedError(
        "spec_generator.generate_spec is pending BL-050 reactivation."
    )


def generate_specs(
    store: RegistryStore,
    output_dir: Path,
    *,
    overwrite: bool = True,
) -> list[SpecResult]:
    """Generate spec YAML files for all instances — pending BL-050."""
    raise NotImplementedError(
        "spec_generator.generate_specs is pending BL-050 reactivation."
    )


def verify_specs(
    store: RegistryStore,
    reference_dir: Path,
) -> list[VerifyResult]:
    """Verify generated specs against reference — pending BL-050."""
    raise NotImplementedError(
        "spec_generator.verify_specs is pending BL-050 reactivation."
    )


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
