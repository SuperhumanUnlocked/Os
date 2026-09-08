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
# Summary: "Agent Spec YAML serialisation helpers; generation entry points live in registry/generator/."
# DocID: "a1b2c3d4e5f6789012345678901abcd1"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml"]
# ---
"""
S0 Spec serialisation helpers — Registry → Agent Spec YAML.

Reactivated by BL-050 AP-2 WO-2-B3: the generation entry points now live in
``Gepetto/EC/registry/generator/`` (``generate_client_release``,
``verify_specs``), which imports ``_derive_filename`` and ``_spec_to_yaml``
from here so the filename rule and the YAML rendering have one home. The
former NotImplementedError stubs are gone — leaving them would point at a
reactivation that has happened.

``_build_reference_index`` / ``_compare_specs`` / ``_truncate`` and the
result dataclasses remain for comparing a generated release against a
reference tree.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml


logger = logging.getLogger(__name__)


@dataclass
class SpecResult:
    runtime_profile_id: str
    filename: str
    success: bool
    error: Optional[str] = None


@dataclass
class VerifyResult:
    runtime_profile_id: str
    filename: str
    match: bool
    differences: list[str]


def _spec_to_yaml(spec: dict[str, Any], runtime_profile_id: str) -> str:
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
    """Derive the YAML filename from runtime_profile_id: the Registry PK used
    directly as filename, with a .yaml extension."""
    return runtime_profile_id + ".yaml"


def _build_reference_index(
    reference_dir: Path,
) -> dict[str, tuple[str, dict[str, Any]]]:
    """Build an index of reference specs: key (profile.id or alias) →
    (filename, parsed_data)."""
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
    s = repr(val)
    return s if len(s) <= max_len else s[:max_len] + "..."
