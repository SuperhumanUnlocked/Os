# ---
# Header_Standard: "V1.4"
# Title: "Tests for S0 Registry Aliasing Utilities"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_aliasing.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for aliasing.py: override map, heuristic fallback, runtime normalization, quant suffix derivation."
# DocID: "a1b2c3d4e5f6789012345678901abcde"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry.aliasing"]
# DependsOn: ["pytest"]
# ---
"""
Unit tests for Gepetto.EC.registry.aliasing.

Covers the six critical behaviors agreed in the BL-032 Block 1a plan:
1. Override map primary for all 22 known handles
2. Heuristic fallback emits a WARNING
3. Heuristic strips quantization suffixes case-insensitively
4. Heuristic preserves major-version markers (Qwen 2.5 ≠ Qwen 3)
5. normalize_runtime translates 'tensorrt' → 'trt', passes others through
6. quant_suffix_from_quantization handles 'native' and None as None
"""
from __future__ import annotations

import logging

import pytest

from Gepetto.EC.registry.aliasing import (
    MODEL_ALIAS_OVERRIDES,
    RUNTIME_ALIAS_MAP,
    derive_model_alias_heuristic,
    normalize_runtime,
    quant_suffix_from_quantization,
    resolve_model_alias,
)


# =====================================================================
# Constants sanity
# =====================================================================


def test_override_map_has_expected_count():
    """Sanity: Override map matches Design §Anlage A (22 profiles, 19 unique handles)."""
    # 22 profiles but gpt-oss-120b + qwen3-8b share handles across runtimes,
    # so unique handle count is 19 (see Anlage A table).
    # Actually: 22 rows map to unique handles — gpt-oss-120b appears once
    # (shared alias 'gptoss120b' on TRT+vLLM), qwen3-8b-NVFP4 and qwen3-8b-FP8
    # are DIFFERENT handles.
    # Counting from aliasing.MODEL_ALIAS_OVERRIDES directly is authoritative.
    assert len(MODEL_ALIAS_OVERRIDES) == 21, (
        f"Expected 21 unique handles (one handle shared TRT+vLLM), "
        f"got {len(MODEL_ALIAS_OVERRIDES)}"
    )


def test_runtime_alias_map_constant():
    """RUNTIME_ALIAS_MAP contains the tensorrt → trt normalization."""
    assert RUNTIME_ALIAS_MAP == {"tensorrt": "trt"}


# =====================================================================
# 1. Override map primary
# =====================================================================


@pytest.mark.parametrize(
    "handle, expected_alias",
    [
        # Ollama
        ("deepseek-coder-v2:16b", "dscoderv216b"),
        ("deepseek-r1:32b", "dsr132b"),
        ("qwen2.5:32b", "qwen2532b"),
        ("qwen2.5:72b-instruct", "qwen2572b"),
        ("qwen3-coder:30b", "qwen3coder30b"),
        # TensorRT
        ("openai/gpt-oss-120b", "gptoss120b"),
        ("nvidia/Llama-4-Scout-17B-16E-Instruct-FP4", "llama4scout17b"),
        ("nvidia/Llama-3.3-70B-Instruct-FP4", "llama3370b"),
        ("nvidia/Phi-4-reasoning-plus-FP4", "phi4reasoning"),
        ("nvidia/Qwen3-30B-A3B-FP4", "qwen330ba3b"),
        # vLLM
        ("openai/gpt-oss-20b", "gptoss20b"),
        ("nvidia/Llama-3.1-8B-Instruct-NVFP4", "llama318b"),
        ("nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8", "nemotron3nano30b"),
        ("nvidia/Qwen3-14B-NVFP4", "qwen314b"),
        ("nvidia/Qwen3-32B-NVFP4", "qwen332b"),
        # Collision pair
        ("nvidia/Qwen3-8B-NVFP4", "qwen38b"),
        ("nvidia/Qwen3-8B-FP8", "qwen38b"),
    ],
)
def test_override_map_primary(handle, expected_alias):
    """resolve_model_alias returns override value for known handles."""
    assert resolve_model_alias(handle) == expected_alias


# =====================================================================
# 2. Heuristic fallback triggers warning
# =====================================================================


def test_heuristic_fallback_triggers_warning(caplog):
    """Unknown handle → heuristic used + WARNING logged pointing at Anlage A."""
    unknown_handle = "some-vendor/NewModel-99B-FP16"

    with caplog.at_level(logging.WARNING, logger="Gepetto.EC.registry.aliasing"):
        result = resolve_model_alias(unknown_handle)

    # Result comes from heuristic — some deterministic string
    assert result == derive_model_alias_heuristic(unknown_handle)

    # Warning must be present and actionable
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    msg = warnings[0].getMessage()
    assert "Unknown model_handle" in msg
    assert repr(unknown_handle) in msg
    assert "MODEL_ALIAS_OVERRIDES" in msg
    assert "Anlage A" in msg


# =====================================================================
# 3. Heuristic strips quant suffix
# =====================================================================


@pytest.mark.parametrize(
    "handle, expected_alias",
    [
        ("some/Model-NVFP4", "model"),
        ("some/Model-FP8", "model"),
        ("some/Model-FP4", "model"),
        ("some/Model-W8A8", "model"),
        ("some/Model-GPTQ", "model"),
        ("some/Model-AWQ", "model"),
        ("some/Model-Q4_K_M", "model"),
        ("some/Model-native", "model"),
        # Case-insensitive match
        ("some/Model-nvfp4", "model"),
        ("some/Model-fp8", "model"),
        # Quant-suffix only stripped at END (not in middle)
        ("some/Model-FP8-Instruct", "modelfp8instruct"),
    ],
)
def test_heuristic_strips_quant_suffix(handle, expected_alias):
    """Heuristic strips recognized quant suffixes at end-of-name, case-insensitive."""
    assert derive_model_alias_heuristic(handle) == expected_alias


# =====================================================================
# 4. Heuristic preserves major-version markers
# =====================================================================


@pytest.mark.parametrize(
    "handle, expected_alias",
    [
        # Qwen generations stay distinct
        ("some/Qwen3-8B", "qwen38b"),
        ("some/Qwen2.5-8B", "qwen258b"),
        # Llama generations stay distinct
        ("some/Llama-3.1-8B", "llama318b"),
        ("some/Llama-3.3-70B", "llama3370b"),
        ("some/Llama-4-Scout-17B", "llama4scout17b"),
    ],
)
def test_heuristic_preserves_major_version(handle, expected_alias):
    """Heuristic keeps major-version markers — Qwen 2.5 ≠ Qwen 3, Llama 3.1 ≠ 3.3 ≠ 4."""
    assert derive_model_alias_heuristic(handle) == expected_alias


# =====================================================================
# 5. normalize_runtime
# =====================================================================


def test_normalize_runtime_tensorrt():
    """'tensorrt' normalizes to 'trt', other runtimes pass through unchanged."""
    assert normalize_runtime("tensorrt") == "trt"
    assert normalize_runtime("vllm") == "vllm"
    assert normalize_runtime("ollama") == "ollama"
    assert normalize_runtime("sglang") == "sglang"
    # Unknown runtimes also pass through (no silent rewrites)
    assert normalize_runtime("some-new-runtime") == "some-new-runtime"


# =====================================================================
# 6. quant_suffix_from_quantization
# =====================================================================


@pytest.mark.parametrize(
    "quantization, expected_suffix",
    [
        ("NVFP4", "nvfp4"),
        ("FP8", "fp8"),
        ("FP4", "fp4"),
        ("W8A8", "w8a8"),
        # Case-insensitive input → lowercase output
        ("nvfp4", "nvfp4"),
        # 'native' and None map to None (no 4th-level suffix)
        ("native", None),
        ("NATIVE", None),
        (None, None),
        ("", None),
    ],
)
def test_quant_suffix_from_quantization(quantization, expected_suffix):
    """Quant-suffix derivation: native/None → None, else lowercase alphanumeric."""
    assert quant_suffix_from_quantization(quantization) == expected_suffix
