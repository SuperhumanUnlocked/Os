# ---
# Header_Standard: "V1.4"
# Title: "S5 Execution Profiles Loader"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ExecutionProfiles"
# FilePath: "Gepetto/EC/workerbee/execution_profiles.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Loads S5-owned execution profiles from YAML. Each profile defines
#   HOW to talk to a specific LLM (parser, flags, quirks). Linked to
#   MK governance profiles by profile key. Missing profile at preflight
#   → profile_not_found error.
# DocID: "wb-execprofiles-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pyyaml@6.0.1"
# ---

"""
Execution Profiles Loader (WP 3.1 §3.4)

S5 owns execution profiles — the technical details of how to talk to
each LLM model (parser, vLLM flags, quirks). These are separate from
MK governance profiles (what the model is ALLOWED to do).

Linked by profile key: governance key must match execution key.
Missing match → profile_not_found at preflight.

No MK approval needed for execution tuning (parser, flags).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


# ============================================================================
# Data Model
# ============================================================================


@dataclass(frozen=True)
class ExecutionProfile:
    """Technical execution config for a specific LLM model."""
    profile_key: str
    parser: str
    fc_capability: str
    vllm_flags: list[str]
    reasoning_parser: str | None = None
    chat_template: str | None = None
    quantization: str | None = None
    dtype: str | None = None
    kv_cache_dtype: str | None = None
    quirks: list[str] = field(default_factory=list)


# ============================================================================
# Loader
# ============================================================================


# Default YAML path: profiles/execution_profiles.yaml relative to this file
_DEFAULT_YAML = Path(__file__).parent / "profiles" / "execution_profiles.yaml"


def load_execution_profiles(
    yaml_path: Path | None = None,
) -> dict[str, ExecutionProfile]:
    """
    Load execution profiles from YAML.

    Args:
        yaml_path: Path to YAML file. Defaults to bundled profiles.

    Returns:
        Dict of profile_key → ExecutionProfile.

    Raises:
        FileNotFoundError: If YAML file does not exist.
        ValueError: If YAML is malformed or missing required fields.
    """
    path = yaml_path or _DEFAULT_YAML
    if not path.exists():
        raise FileNotFoundError(f"Execution profiles not found: {path}")

    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    if not isinstance(raw, dict) or "execution_profiles" not in raw:
        raise ValueError(
            f"Invalid execution profiles YAML: missing 'execution_profiles' key"
        )

    profiles_raw = raw["execution_profiles"]
    if not isinstance(profiles_raw, dict):
        raise ValueError("execution_profiles must be a mapping")

    result: dict[str, ExecutionProfile] = {}
    for key, data in profiles_raw.items():
        if not isinstance(data, dict):
            raise ValueError(f"Profile '{key}' must be a mapping")

        # Required fields
        for req in ("parser", "fc_capability"):
            if req not in data:
                raise ValueError(f"Profile '{key}' missing required field: {req}")

        result[key] = ExecutionProfile(
            profile_key=key,
            parser=data["parser"],
            fc_capability=data["fc_capability"],
            vllm_flags=data.get("vllm_flags", []),
            reasoning_parser=data.get("reasoning_parser"),
            chat_template=data.get("chat_template"),
            quantization=data.get("quantization"),
            dtype=data.get("dtype"),
            kv_cache_dtype=data.get("kv_cache_dtype"),
            quirks=data.get("quirks", []),
        )

    return result


def get_execution_profile(
    profile_key: str,
    profiles: dict[str, ExecutionProfile] | None = None,
) -> ExecutionProfile:
    """
    Get a single execution profile by key.

    Args:
        profile_key: The profile key (must match governance profile key).
        profiles: Pre-loaded profiles dict. If None, loads from default YAML.

    Returns:
        The matching ExecutionProfile.

    Raises:
        KeyError: If profile_key not found (→ profile_not_found at preflight).
    """
    if profiles is None:
        profiles = load_execution_profiles()

    if profile_key not in profiles:
        available = sorted(profiles.keys())
        raise KeyError(
            f"Execution profile '{profile_key}' not found. "
            f"Available: {available}"
        )

    return profiles[profile_key]
