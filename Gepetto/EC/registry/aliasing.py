# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Aliasing Utilities"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/aliasing.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Aliasing utilities: model_alias resolution, runtime normalization, quant suffix derivation (BL-032 shared by migrate_bl032.py + store.sync_ollama_instances)."
# DocID: "a0b1c2d3e4f5678901234567890abcde"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 Registry — Aliasing Utilities.

Shared module for model_alias resolution, runtime name normalization, and
quantization suffix derivation. Consumed by:

  - migrate_bl032.py (one-shot migration)
  - store.sync_ollama_instances (runtime sync) — but NOTE: store consumes
    MODEL_ALIAS_OVERRIDES + normalize_runtime directly, NOT
    resolve_model_alias. See resolve_model_alias docstring for rationale.

Extracted from migrate_bl032.py in BL-032 AP-a2 Block 1a to prevent drift
between the one-shot migration and the runtime sync path.
"""
from __future__ import annotations

import logging
import re


logger = logging.getLogger(__name__)


# =====================================================================
# MODEL_ALIAS_OVERRIDES — Normative curator map (Design §Anlage A)
# =====================================================================
# Maps model_handle → model_alias for all 22 live-DB profiles
# (Chat-2 inspection, 2026-04-18). Primary source for alias derivation
# in migration; RUNTIME consumers (sync_ollama_instances) check this map
# directly and fail-closed on unknown handles.
#
# Convention: Major version is preserved in model_alias (Qwen 2.5 ≠ Qwen 3,
# Llama 3.1 ≠ 3.3 ≠ 4). Prevents semantic mixing of generations under one
# UI grouping key.
MODEL_ALIAS_OVERRIDES: dict[str, str] = {
    # Ollama (6) — chat-only runtimes.
    "deepseek-coder-v2:16b":                       "dscoderv216b",
    "deepseek-r1:32b":                             "dsr132b",
    "deepseek-r1:70b":                             "dsr170b",
    "qwen2.5:32b":                                 "qwen2532b",
    "qwen2.5:72b-instruct":                        "qwen2572b",
    "qwen3-coder:30b":                             "qwen3coder30b",

    # TensorRT (6).
    "openai/gpt-oss-120b":                         "gptoss120b",
    "nvidia/Llama-4-Scout-17B-16E-Instruct-FP4":   "llama4scout17b",
    "nvidia/Llama-3.3-70B-Instruct-FP4":           "llama3370b",
    "nvidia/Phi-4-reasoning-plus-FP4":             "phi4reasoning",
    "nvidia/Qwen3-30B-A3B-FP4":                    "qwen330ba3b",
    "nvidia/Qwen3-32B-FP4":                        "qwen332b",

    # vLLM (10) — gpt-oss-120b shared above (same handle, different runtime).
    "openai/gpt-oss-20b":                          "gptoss20b",
    "nvidia/Llama-3.3-70B-Instruct-NVFP4":         "llama3370b",
    "nvidia/Llama-3.1-8B-Instruct-NVFP4":          "llama318b",
    "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8":   "nemotron3nano30b",
    "nvidia/Phi-4-reasoning-plus-NVFP4":           "phi4reasoning",
    "nvidia/Qwen3-14B-NVFP4":                      "qwen314b",
    "nvidia/Qwen3-32B-NVFP4":                      "qwen332b",
    "nvidia/Qwen3-8B-NVFP4":                       "qwen38b",  # collision → 4-level
    "nvidia/Qwen3-8B-FP8":                         "qwen38b",  # collision → 4-level
}


# =====================================================================
# RUNTIME_ALIAS_MAP — One-shot runtime-name alignment
# =====================================================================
# Background: the legacy runtime_instances.runtime column used 'tensorrt',
# but every other artifact (legacy PKs like 'trt-qwen32b-fp4', Shell-Script
# filenames, Design §Anlage A) uses 'trt'. AP-a2 aligns the DB on the
# dominant convention. Applied to both profiles.runtime and to the
# second-level segment of profile_alias.
RUNTIME_ALIAS_MAP: dict[str, str] = {
    "tensorrt": "trt",
}


# =====================================================================
# Alias derivation functions
# =====================================================================


def derive_model_alias_heuristic(handle: str) -> str:
    """Fallback heuristic per Design v1.2.1 §4.3.

    Used ONLY when handle is absent from MODEL_ALIAS_OVERRIDES. The
    override map is primary for all 22 live-DB entries; this heuristic
    covers future clean HF-style names.

    Convention: Major version is preserved (Qwen3 → 'qwen3', not 'qwen').
    Quantization suffixes are stripped from the end of the name.
    Separators (-, ., :) are removed, result is lowercased.
    """
    name = handle.split("/")[-1]
    # Strip quantization suffix at end of name, case-insensitive.
    name = re.sub(
        r"-(NVFP4|FP8|FP4|W8A8|GPTQ|AWQ|Q\d_K_M|native)\Z",
        "",
        name,
        flags=re.I,
    )
    # Lowercase + strip separators (hyphens, dots, colons).
    name = name.replace("-", "").replace(".", "").replace(":", "").lower()
    return name


def resolve_model_alias(handle: str) -> str:
    """Override map first, heuristic as fallback with warning.

    Callers in ONE-SHOT / MIGRATION contexts should use this function:
    they either have a fully-known handle set (migrate_bl032.py) or they
    intentionally want heuristic aliasing.

    Callers in RUNTIME contexts (store.sync_ollama_instances, S2/router
    refresh) should NOT use this function — they should check against
    MODEL_ALIAS_OVERRIDES directly and handle unknown handles with their
    own policy (e.g. fail-closed + skip). See BL-032 WP §8 Q2.
    """
    if handle in MODEL_ALIAS_OVERRIDES:
        return MODEL_ALIAS_OVERRIDES[handle]
    heuristic_alias = derive_model_alias_heuristic(handle)
    logger.warning(
        "[aliasing] Unknown model_handle %r — using heuristic alias %r. "
        "Consider adding an entry to MODEL_ALIAS_OVERRIDES in aliasing.py "
        "(see WP_BL-032_Design.md Anlage A for convention).",
        handle, heuristic_alias,
    )
    return heuristic_alias


def quant_suffix_from_quantization(quantization: str | None) -> str | None:
    """Extract a lowercase 4th-level suffix for colliding aliases.

    Examples: 'NVFP4' → 'nvfp4', 'FP8' → 'fp8'.
    Returns None for non-quantized rows (Ollama native, NULL).
    """
    if not quantization:
        return None
    if quantization.lower() == "native":
        return None
    suffix = re.sub(r"[^a-z0-9]", "", quantization.lower())
    return suffix or None


def normalize_runtime(runtime: str) -> str:
    """Map legacy runtime values to the canonical project convention.

    Currently maps 'tensorrt' → 'trt'. All other inputs pass through.
    See RUNTIME_ALIAS_MAP for the full mapping.
    """
    return RUNTIME_ALIAS_MAP.get(runtime, runtime)
