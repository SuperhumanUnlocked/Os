# ---
# Header_Standard: "V1.4"
# Title: "S0 Spec Generator Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_spec_generator.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for spec_generator (BL-032 AP-b5): schema v2, device-scoped, aliases normalized to [profile_alias], script_name via filesystem scan."
# DocID: "e5f6a7b8c9d012345678901234efab05"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0", "pip:pyyaml@6.0"]
# ---
"""
Unit tests for spec_generator (BL-032 AP-b5).

Covers:
  A. Pure assembly (_derive_filename, _scan_script_names, _build_spec_dict,
     generate_spec_for_instance)
  B. File-writing end-to-end (generate_specs_for_device)
  C. Agent-contract preservation: semantic diff between generator output
     and the pre-BL-032 baseline YAML (ChatGPT Zusatzregel 2)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.registry.models import Device, Profile, RuntimeInstance
from Gepetto.EC.registry.spec_generator import (
    SpecResult,
    _build_spec_dict,
    _derive_filename,
    _scan_script_names,
    generate_spec_for_instance,
    generate_specs_for_device,
)
from Gepetto.EC.registry.store import RegistryStore


# =====================================================================
# Fixtures & helpers
# =====================================================================


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_spec_generator.db"


@pytest.fixture
def store(db_path):
    s = RegistryStore(db_path)
    yield s
    s.close()


@pytest.fixture
def output_dir(tmp_path):
    return tmp_path / "out_specs"


@pytest.fixture
def script_dir(tmp_path):
    """Empty profiles directory (parent name MUST be 'profiles')."""
    d = tmp_path / "profiles"
    d.mkdir()
    return d


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Minimal agent_spec that exercises all optional sections.
_CANONICAL_AGENT_SPEC = {
    "schema_version": "1.1",
    # Legacy aliases intentionally included to prove they are OVERRIDDEN
    # (not merged) by the generator's normalization.
    "aliases": ["vllm-qwen32b-fp4", "old-legacy-id"],
    "defaults": {
        "kv_cache_budget": 0.85,
        "max_context": 32768,
        "kv_cache_dtype": "fp8",
    },
    "overridables": ["kv_cache_budget", "max_context", "kv_cache_dtype"],
    "constraints": {
        "max_context": {
            "type": "values",
            "allowed": [2048, 8192, 32768],
        },
    },
    "exec_template": {
        "argv": ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"],
        "env": {"HF_TOKEN": "${HF_TOKEN}"},
    },
    "expansion": {
        "vllm": {"gpu_memory_utilization": "{kv_cache_budget}"},
    },
    "metadata": {
        "vram_estimate": "~84 GB",
        "role": "Worker Heavy",
    },
}


def _seed_device(store: RegistryStore, device_id: str = "local2") -> None:
    store.add_device(Device(
        device_id=device_id,
        display_name="DGX Spark",
        host="192.168.50.151",
        port=8000,
        type="remote",
        registered_at=_now(),
    ))


def _seed_profile_with_spec(
    store: RegistryStore,
    *,
    profile_alias: str = "local2.vllm.qwen332b",
    device_id: str = "local2",
    model_alias: str = "qwen332b",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    runtime: str = "vllm",
    container_image: str = "nvcr.io/nvidia/vllm:26.03.post1-py3",
    port: int = 8001,
    runtime_version: str = "26.03.post1",
    agent_spec: dict | None = None,
) -> int:
    pid = store.add_profile(Profile(
        profile_id=0,
        profile_alias=profile_alias,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        container_image=container_image,
        port=port,
        registered_at=_now(),
    ))
    spec_json = (
        json.dumps(agent_spec if agent_spec is not None else _CANONICAL_AGENT_SPEC)
    )
    store.add_instance(RuntimeInstance(
        profile_id=pid,
        last_updated=_now(),
        registered_at=_now(),
        runtime_version=runtime_version,
        agent_spec=spec_json,
    ))
    return pid


def _seed_profile_no_spec(
    store: RegistryStore,
    *,
    profile_alias: str = "local2.ollama.qwen2532b",
    model_alias: str = "qwen2532b",
    model_handle: str = "qwen2.5:32b",
    runtime: str = "ollama",
) -> int:
    """Ollama-style: profile with instance but agent_spec=NULL."""
    pid = store.add_profile(Profile(
        profile_id=0,
        profile_alias=profile_alias,
        device_id="local2",
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        port=11434,
        registered_at=_now(),
    ))
    store.add_instance(RuntimeInstance(
        profile_id=pid,
        last_updated=_now(),
        registered_at=_now(),
        agent_spec=None,
    ))
    return pid


def _write_start_script(
    script_dir: Path,
    filename: str,
    *,
    profile_alias: str,
    device_id: str,
    model_alias: str,
    model_handle: str,
    runtime: str,
    container_image: str,
    port: int,
) -> Path:
    """Write a minimal but sync-parser-valid start-script."""
    content = (
        "#!/bin/bash\n"
        "# ┌─ GEPETTO PROFILE METADATA ─\n"
        f"# profile_alias: {profile_alias}\n"
        f"# device_id: {device_id}\n"
        f"# model_alias: {model_alias}\n"
        f"# model_handle: {model_handle}\n"
        f"# runtime: {runtime}\n"
        f"# container_image: {container_image}\n"
        f"# port: {port}\n"
        "# └──\n"
        "\n"
        f'MODEL="{model_handle}"\n'
        f"PORT={port}\n"
    )
    path = script_dir / filename
    path.write_text(content, encoding="utf-8")
    return path


# =====================================================================
# A. Pure assembly
# =====================================================================


class TestDeriveFilename:

    def test_three_segment_alias(self):
        assert _derive_filename("local2.vllm.qwen332b") == "local2.vllm.qwen332b.yaml"

    def test_four_segment_alias(self):
        assert _derive_filename("local2.vllm.qwen38b.fp8") == "local2.vllm.qwen38b.fp8.yaml"


class TestScanScriptNames:

    def test_scans_start_scripts_only(self, script_dir):
        _write_start_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local2.vllm.qwen332b",
            device_id="local2", model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            runtime="vllm",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        (script_dir / "vllm_stop.sh").write_text("#!/bin/bash\necho stop\n")
        (script_dir / "install_profiles.sh").write_text("#!/bin/bash\necho install\n")

        result = _scan_script_names(script_dir)
        assert result == {"local2.vllm.qwen332b": "vllm_qwen32b_start.sh"}

    def test_multiple_scripts(self, script_dir):
        _write_start_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local2.vllm.qwen332b",
            device_id="local2", model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            runtime="vllm",
            container_image="img:v1",
            port=8001,
        )
        _write_start_script(
            script_dir, "trt_qwen32b_start.sh",
            profile_alias="local2.trt.qwen332b",
            device_id="local2", model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            runtime="trt",
            container_image="trt:v1",
            port=8002,
        )
        result = _scan_script_names(script_dir)
        assert result == {
            "local2.vllm.qwen332b": "vllm_qwen32b_start.sh",
            "local2.trt.qwen332b":  "trt_qwen32b_start.sh",
        }

    def test_malformed_script_silently_skipped(self, script_dir):
        """Scripts with parse errors are sync-profiles' concern, not ours."""
        (script_dir / "broken_start.sh").write_text(
            "#!/bin/bash\n# ┌─ GEPETTO PROFILE METADATA ─\n# bad: [\n# └──\nMODEL=\"x\"\nPORT=8001\n",
            encoding="utf-8",
        )
        assert _scan_script_names(script_dir) == {}


class TestBuildSpecDict:

    def test_profile_section_from_instance_columns(self, store):
        _seed_device(store)
        _seed_profile_with_spec(store)
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")
        assert inst is not None

        spec = _build_spec_dict(inst, script_name="vllm_qwen32b_start.sh")

        assert spec["profile"]["id"] == "local2.vllm.qwen332b"
        assert spec["profile"]["runtime"] == "vllm"
        assert spec["profile"]["runtime_version"] == "26.03.post1"
        assert spec["profile"]["model"] == "nvidia/Qwen3-32B-NVFP4"
        assert spec["profile"]["image"] == "nvcr.io/nvidia/vllm:26.03.post1-py3"
        assert spec["profile"]["port"] == 8001

    def test_aliases_normalized_drops_legacy(self, store):
        """Legacy aliases in agent_spec MUST NOT leak into output.

        This is the core AP-b5 contract: aliases -> [profile_alias] only.
        """
        _seed_device(store)
        _seed_profile_with_spec(store)   # Canonical spec carries legacy IDs
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")

        spec = _build_spec_dict(inst, script_name=None)

        assert spec["profile"]["aliases"] == ["local2.vllm.qwen332b"]
        # Defensive: the legacy values from _CANONICAL_AGENT_SPEC must be absent.
        assert "vllm-qwen32b-fp4" not in spec["profile"]["aliases"]
        assert "old-legacy-id" not in spec["profile"]["aliases"]

    def test_exec_template_merges_script_name(self, store):
        _seed_device(store)
        _seed_profile_with_spec(store)
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")

        spec = _build_spec_dict(inst, script_name="vllm_qwen32b_start.sh")

        assert spec["exec_template"]["argv"] == [
            "{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}",
        ]
        assert spec["exec_template"]["env"] == {"HF_TOKEN": "${HF_TOKEN}"}
        assert spec["exec_template"]["script_name"] == "vllm_qwen32b_start.sh"

    def test_exec_template_without_script_name(self, store):
        """script_name=None omits the field (test-only scenario)."""
        _seed_device(store)
        _seed_profile_with_spec(store)
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")

        spec = _build_spec_dict(inst, script_name=None)

        assert "script_name" not in spec["exec_template"]
        assert "argv" in spec["exec_template"]

    def test_passthrough_sections(self, store):
        """defaults / overridables / constraints / expansion / metadata."""
        _seed_device(store)
        _seed_profile_with_spec(store)
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")

        spec = _build_spec_dict(inst, script_name="x_start.sh")

        assert spec["schema_version"] == "1.1"
        assert spec["defaults"]["kv_cache_budget"] == 0.85
        assert spec["overridables"] == [
            "kv_cache_budget", "max_context", "kv_cache_dtype",
        ]
        assert spec["constraints"]["max_context"]["allowed"] == [2048, 8192, 32768]
        assert spec["expansion"]["vllm"]["gpu_memory_utilization"] == "{kv_cache_budget}"
        assert spec["metadata"]["role"] == "Worker Heavy"

    def test_raises_when_agent_spec_missing(self, store):
        _seed_device(store)
        _seed_profile_no_spec(store)
        inst = store.get_instance_with_profile("local2.ollama.qwen2532b")
        with pytest.raises(ValueError, match="no agent_spec"):
            _build_spec_dict(inst, script_name=None)


class TestGenerateSpecForInstance:

    def test_returns_filename_and_valid_yaml_content(self, store):
        _seed_device(store)
        _seed_profile_with_spec(store)
        inst = store.get_instance_with_profile("local2.vllm.qwen332b")

        filename, content = generate_spec_for_instance(
            inst, script_name="vllm_qwen32b_start.sh",
        )

        assert filename == "local2.vllm.qwen332b.yaml"
        assert content.startswith("# Profile Spec: local2.vllm.qwen332b")

        # Parse the YAML body (strip header comments).
        parsed = yaml.safe_load(content)
        assert parsed["profile"]["id"] == "local2.vllm.qwen332b"
        assert parsed["exec_template"]["script_name"] == "vllm_qwen32b_start.sh"


# =====================================================================
# B. End-to-end: generate_specs_for_device
# =====================================================================


class TestGenerateSpecsForDevice:

    def test_writes_one_yaml_per_instance(self, store, output_dir, script_dir):
        _seed_device(store)
        _seed_profile_with_spec(
            store,
            profile_alias="local2.vllm.qwen332b",
            model_alias="qwen332b",
        )
        _seed_profile_with_spec(
            store,
            profile_alias="local2.vllm.qwen314b",
            model_alias="qwen314b",
            model_handle="Qwen/Qwen3-14B",
            port=8002,
        )
        _write_start_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local2.vllm.qwen332b",
            device_id="local2", model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            runtime="vllm",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )
        _write_start_script(
            script_dir, "vllm_qwen14b_start.sh",
            profile_alias="local2.vllm.qwen314b",
            device_id="local2", model_alias="qwen314b",
            model_handle="Qwen/Qwen3-14B",
            runtime="vllm",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8002,
        )

        results = generate_specs_for_device(
            store, "local2", output_dir, script_dir=script_dir,
        )

        assert len(results) == 2
        assert all(r.success for r in results)
        assert {r.filename for r in results} == {
            "local2.vllm.qwen332b.yaml",
            "local2.vllm.qwen314b.yaml",
        }

        # Files actually written.
        assert (output_dir / "local2.vllm.qwen332b.yaml").exists()
        assert (output_dir / "local2.vllm.qwen314b.yaml").exists()

        # Content sanity: script_name wired through.
        qwen32b_parsed = yaml.safe_load(
            (output_dir / "local2.vllm.qwen332b.yaml").read_text()
        )
        assert qwen32b_parsed["exec_template"]["script_name"] == "vllm_qwen32b_start.sh"

    def test_skips_profiles_without_agent_spec(self, store, output_dir, script_dir):
        """Ollama profiles (agent_spec=NULL) produce no YAML file."""
        _seed_device(store)
        _seed_profile_with_spec(store)           # Heavy
        _seed_profile_no_spec(store)             # Ollama

        results = generate_specs_for_device(
            store, "local2", output_dir, script_dir=script_dir,
        )

        assert len(results) == 1
        assert results[0].profile_alias == "local2.vllm.qwen332b"
        assert not (output_dir / "local2.ollama.qwen2532b.yaml").exists()

    def test_empty_device_produces_no_files(self, store, output_dir, script_dir):
        _seed_device(store)    # Device but no profiles
        results = generate_specs_for_device(
            store, "local2", output_dir, script_dir=script_dir,
        )
        assert results == []
        # Output dir is created but empty.
        assert output_dir.is_dir()
        assert list(output_dir.glob("*.yaml")) == []

    def test_missing_script_dir_still_writes_but_without_script_name(
        self, store, output_dir, tmp_path,
    ):
        """script_dir=None (or nonexistent) degrades gracefully."""
        _seed_device(store)
        _seed_profile_with_spec(store)

        results = generate_specs_for_device(
            store, "local2", output_dir, script_dir=None,
        )
        assert len(results) == 1 and results[0].success

        parsed = yaml.safe_load(
            (output_dir / "local2.vllm.qwen332b.yaml").read_text()
        )
        # argv/env are preserved; script_name is absent.
        assert "argv" in parsed["exec_template"]
        assert "script_name" not in parsed["exec_template"]

    def test_device_scoping_ignores_other_devices(self, store, output_dir, script_dir):
        """Profiles on other devices must not leak into this device's output."""
        _seed_device(store, device_id="local2")
        store.add_device(Device(
            device_id="local1",
            display_name="ProArt",
            host="127.0.0.1",
            port=9000,
            type="local",
            registered_at=_now(),
        ))
        _seed_profile_with_spec(
            store, profile_alias="local2.vllm.qwen332b", model_alias="qwen332b",
        )
        _seed_profile_with_spec(
            store,
            profile_alias="local1.vllm.qwen38b",
            device_id="local1",
            model_alias="qwen38b",
            model_handle="Qwen/Qwen3-8B",
            port=9001,
        )

        results = generate_specs_for_device(
            store, "local2", output_dir, script_dir=script_dir,
        )

        aliases = {r.profile_alias for r in results}
        assert aliases == {"local2.vllm.qwen332b"}
        assert not (output_dir / "local1.vllm.qwen38b.yaml").exists()


# =====================================================================
# C. Agent-contract preservation (ChatGPT Zusatzregel 2)
# =====================================================================


class TestAgentContractPreservation:
    """Semantic diff against the pre-BL-032 YAML baseline.

    Ensures the restructured generator still emits YAML that the Spark
    Agent's spec_loader would accept. Expected differences (renamed id,
    normalized aliases) are explicitly whitelisted; all other sections
    must match the legacy baseline.
    """

    def test_semantic_diff_vs_legacy_baseline(self, store, output_dir, script_dir):
        # The legacy baseline spec for vllm-qwen32b-fp4 (extracted from the
        # repo's Spark/agent/specs/vllm-qwen32b-fp4.yaml committed before
        # AP-b5). Only the sections we intend to preserve.
        legacy = {
            "schema_version": "1.1",
            "profile": {
                "id": "vllm-qwen32b-fp4",                      # -> renamed
                "aliases": ["vllm-qwen32b-fp4"],               # -> normalized
                "runtime": "vllm",
                "runtime_version": "26.03.post1",
                "model": "nvidia/Qwen3-32B-NVFP4",
                "image": "nvcr.io/nvidia/vllm:26.03.post1-py3",
                "port": 8001,
            },
            "defaults": {
                "kv_cache_budget": 0.85,
                "max_context": 32768,
                "kv_cache_dtype": "fp8",
            },
            "overridables": ["kv_cache_budget", "max_context", "kv_cache_dtype"],
            "constraints": {
                "max_context": {"type": "values", "allowed": [2048, 8192, 32768]},
            },
            "exec_template": {
                "argv": ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"],
                "env": {"HF_TOKEN": "${HF_TOKEN}"},
                "script_name": "vllm_qwen32b_start.sh",
            },
            "expansion": {"vllm": {"gpu_memory_utilization": "{kv_cache_budget}"}},
            "metadata": {"vram_estimate": "~84 GB", "role": "Worker Heavy"},
        }

        _seed_device(store)
        _seed_profile_with_spec(store)
        _write_start_script(
            script_dir, "vllm_qwen32b_start.sh",
            profile_alias="local2.vllm.qwen332b",
            device_id="local2", model_alias="qwen332b",
            model_handle="nvidia/Qwen3-32B-NVFP4",
            runtime="vllm",
            container_image="nvcr.io/nvidia/vllm:26.03.post1-py3",
            port=8001,
        )

        generate_specs_for_device(store, "local2", output_dir, script_dir=script_dir)
        generated = yaml.safe_load(
            (output_dir / "local2.vllm.qwen332b.yaml").read_text()
        )

        # --- Expected differences (whitelisted) ---
        assert generated["profile"]["id"] == "local2.vllm.qwen332b"
        assert generated["profile"]["aliases"] == ["local2.vllm.qwen332b"]

        # --- Everything else must match structurally ---
        # profile: runtime + tech fields
        for key in ("runtime", "runtime_version", "model", "image", "port"):
            assert generated["profile"][key] == legacy["profile"][key], (
                f"profile.{key} diverged from legacy baseline"
            )

        # Top-level sections
        assert generated["schema_version"] == legacy["schema_version"]
        assert generated["defaults"] == legacy["defaults"]
        assert generated["overridables"] == legacy["overridables"]
        assert generated["constraints"] == legacy["constraints"]
        assert generated["exec_template"] == legacy["exec_template"]
        assert generated["expansion"] == legacy["expansion"]
        assert generated["metadata"] == legacy["metadata"]

    def test_aliases_field_contains_only_profile_alias(
        self, store, output_dir, script_dir,
    ):
        """Explicit lock: no legacy IDs may appear in the aliases list."""
        _seed_device(store)
        _seed_profile_with_spec(store)
        generate_specs_for_device(store, "local2", output_dir, script_dir=script_dir)

        parsed = yaml.safe_load(
            (output_dir / "local2.vllm.qwen332b.yaml").read_text()
        )
        aliases = parsed["profile"]["aliases"]
        assert aliases == ["local2.vllm.qwen332b"]
        # Negative assertions against the known legacy IDs from the fixture.
        assert "vllm-qwen32b-fp4" not in aliases
        assert "old-legacy-id" not in aliases
