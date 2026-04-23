# ---
# Header_Standard: "V1.4"
# Title: "S5 Execution Profiles Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ExecutionProfiles"
# FilePath: "Gepetto/EC/workerbee/tests/test_execution_profiles.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for execution profiles: YAML loading, validation,
#   missing profile handling, default path resolution, frozen dataclass.
# DocID: "wb-test-execprofiles-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ExecutionProfiles"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.4 — Execution Profiles

Testing checklist coverage:
  #11  Execution Profile loads from YAML — all fields populated
  #12  Missing execution profile → preflight error (profile_not_found)
  + validation errors, frozen immutability, default YAML path
"""

from pathlib import Path

import pytest
import yaml

from Gepetto.EC.workerbee.execution_profiles import (
    ExecutionProfile,
    get_execution_profile,
    load_execution_profiles,
)


# Path to the bundled YAML
BUNDLED_YAML = Path(__file__).parent.parent / "profiles" / "execution_profiles.yaml"


# ============================================================================
# Test #11: Execution Profile loads from YAML
# ============================================================================


class TestLoadProfiles:
    """Profiles load correctly from bundled YAML."""

    def test_bundled_yaml_exists(self):
        assert BUNDLED_YAML.exists(), f"Bundled YAML missing: {BUNDLED_YAML}"

    def test_loads_all_profiles(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        assert len(profiles) >= 1
        assert isinstance(profiles, dict)

    def test_qwen3_8b_fp4_fields(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        p = profiles["nvidia/Qwen3-8B-NVFP4"]
        assert p.model_id == "nvidia/Qwen3-8B-NVFP4"
        assert p.parser == "hermes"
        assert p.fc_capability == "native"
        assert isinstance(p.vllm_flags, list)
        assert len(p.vllm_flags) > 0
        assert p.quantization == "modelopt"
        assert p.dtype == "bfloat16"
        assert p.kv_cache_dtype == "fp8"

    def test_quirks_populated(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        p = profiles["nvidia/Qwen3-8B-NVFP4"]
        assert isinstance(p.quirks, list)
        assert len(p.quirks) > 0
        assert any("think_block" in q for q in p.quirks)

    def test_nemotron_uses_different_parser(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        p = profiles["nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8"]
        assert p.parser == "qwen3_coder"

    def test_all_profiles_have_required_fields(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        for key, p in profiles.items():
            assert p.model_id == key
            assert p.parser, f"{key} missing parser"
            assert p.fc_capability, f"{key} missing fc_capability"
            assert isinstance(p.vllm_flags, list), f"{key} vllm_flags not a list"

    def test_default_path_loads(self):
        """load_execution_profiles() without args uses bundled YAML."""
        profiles = load_execution_profiles()
        assert len(profiles) >= 1


# ============================================================================
# Test #12: Missing execution profile → profile_not_found
# ============================================================================


class TestMissingProfile:
    """Missing profile key raises KeyError (→ profile_not_found)."""

    def test_unknown_key_raises(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        with pytest.raises(KeyError, match="nonexistent_model"):
            get_execution_profile("nonexistent_model", profiles)

    def test_error_lists_available(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        with pytest.raises(KeyError, match="Available"):
            get_execution_profile("bogus", profiles)

    def test_get_valid_profile(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        p = get_execution_profile("nvidia/Qwen3-8B-NVFP4", profiles)
        assert p.model_id == "nvidia/Qwen3-8B-NVFP4"

    def test_get_without_preloaded(self):
        """get_execution_profile loads from default YAML if no dict given."""
        p = get_execution_profile("nvidia/Qwen3-8B-NVFP4")
        assert p.parser == "hermes"


# ============================================================================
# Validation errors
# ============================================================================


class TestValidation:
    """Malformed YAML produces clear errors."""

    def test_missing_file(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            load_execution_profiles(tmp_path / "nonexistent.yaml")

    def test_missing_root_key(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        bad.write_text("something_else:\n  foo: bar\n")
        with pytest.raises(ValueError, match="missing 'execution_profiles'"):
            load_execution_profiles(bad)

    def test_missing_required_field(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        content = {
            "execution_profiles": {
                "test_model": {
                    "parser": "hermes",
                    # missing fc_capability
                }
            }
        }
        bad.write_text(yaml.dump(content))
        with pytest.raises(ValueError, match="fc_capability"):
            load_execution_profiles(bad)

    def test_profile_not_a_mapping(self, tmp_path):
        bad = tmp_path / "bad.yaml"
        content = {"execution_profiles": {"test_model": "just_a_string"}}
        bad.write_text(yaml.dump(content))
        with pytest.raises(ValueError, match="must be a mapping"):
            load_execution_profiles(bad)


# ============================================================================
# Frozen immutability
# ============================================================================


class TestFrozen:
    """ExecutionProfile is frozen."""

    def test_immutable(self):
        profiles = load_execution_profiles(BUNDLED_YAML)
        p = profiles["nvidia/Qwen3-8B-NVFP4"]
        with pytest.raises(AttributeError):
            p.parser = "modified"
