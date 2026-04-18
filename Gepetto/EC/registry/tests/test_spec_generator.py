# ---
# Header_Standard: "V1.4"
# Title: "S0 Spec Generator Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_spec_generator.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for spec generator: YAML round-trip, verify, edge cases."
# DocID: "c3d4e5f6a7b8901234567890123cdef3"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0", "pip:pyyaml@6.0"]
# ---
"""
Unit tests for S0 Spec Generator.

Categories:
  1. Single spec generation (~10)
  2. Batch generation (~8)
  3. Verify / round-trip (~10)
  4. Edge cases (~5)
"""
import json
import tempfile
from pathlib import Path

import pytest
import yaml

pytest.skip(
    "BL-032 AP-b5: spec_generator.py still uses legacy Model/RuntimeInstance. "
    "Tests will be re-written to schema v2 in AP-b5.",
    allow_module_level=True,
)

from Gepetto.EC.registry.models import Model, RuntimeInstance
from Gepetto.EC.registry.spec_generator import (
    SpecResult,
    VerifyResult,
    _build_spec_dict,
    _derive_filename,
    generate_spec,
    generate_specs,
    verify_specs,
)
from Gepetto.EC.registry.store import RegistryStore


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_spec.db"


@pytest.fixture
def store(db_path):
    s = RegistryStore(db_path)
    yield s
    s.close()


def _make_model(model_id="nvidia/Qwen3-32B-FP4", display="Qwen3-32B-FP4"):
    from datetime import datetime, timezone
    return Model(
        model_id=model_id,
        display_name=display,
        registered_at=datetime.now(timezone.utc).isoformat(),
        model_family="Qwen3",
        parameter_count="32B",
        quantization="FP4",
    )


def _make_agent_spec(
    aliases=None,
    script_name_in_spec=False,
) -> str:
    """Build a representative agent_spec JSON.

    Note: script_name is NOT stored in agent_spec (lives on instance row).
    The flag script_name_in_spec is for testing edge cases.
    """
    spec = {
        "schema_version": "1.1",
        "aliases": aliases or ["vllm-qwen32b-fp4"],
        "defaults": {
            "kv_cache_budget": 0.85,
            "max_context": 32768,
            "kv_cache_dtype": "fp8",
        },
        "overridables": ["kv_cache_budget", "max_context", "kv_cache_dtype"],
        "constraints": {
            "kv_cache_budget": {
                "type": "numeric",
                "base_range": {"min": 0.50, "max": 0.95},
                "step": 0.05,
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
            "health_timeout": 120,
            "tested": "2026-02-05",
        },
    }
    if script_name_in_spec:
        spec["exec_template"]["script_name"] = "should_be_ignored.sh"
    return json.dumps(spec)


def _make_instance(
    profile_id="vllm_qwen32b",
    model_id="nvidia/Qwen3-32B-FP4",
    runtime="vllm",
    with_spec=True,
):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat()
    return RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id=model_id,
        runtime=runtime,
        device="spark",
        last_updated=now,
        registered_at=now,
        container_image="nvcr.io/nvidia/vllm:26.02-py3",
        container_name="vllm_qwen32b",
        runtime_version="26.02",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/v1/models",
        port=8001,
        start_script="vllm_qwen32b_start.sh",
        agent_spec=_make_agent_spec() if with_spec else None,
    )


def _seed_store(store):
    """Seed with 1 model + 2 instances (1 with spec, 1 without)."""
    store.add_model(_make_model())
    store.add_instance(_make_instance(with_spec=True))
    store.add_instance(_make_instance(
        profile_id="ollama-qwen2.5:32b",
        model_id="nvidia/Qwen3-32B-FP4",
        runtime="ollama",
        with_spec=False,
    ))


# =====================================================================
# 1. Single spec generation
# =====================================================================

class TestBuildSpecDict:
    """Tests for _build_spec_dict."""

    def test_basic_structure(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["schema_version"] == "1.1"
        assert spec["profile"]["id"] == "vllm_qwen32b"
        assert spec["profile"]["model"] == "nvidia/Qwen3-32B-FP4"
        assert spec["profile"]["runtime"] == "vllm"
        assert spec["profile"]["image"] == "nvcr.io/nvidia/vllm:26.02-py3"
        assert spec["profile"]["port"] == 8001

    def test_aliases_from_spec(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["profile"]["aliases"] == ["vllm-qwen32b-fp4"]

    def test_exec_template_script_name_from_instance(self):
        """script_name comes from instance.start_script, not agent_spec."""
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["exec_template"]["script_name"] == "vllm_qwen32b_start.sh"
        assert spec["exec_template"]["argv"] == [
            "{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"
        ]

    def test_defaults_included(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["defaults"]["kv_cache_budget"] == 0.85
        assert spec["defaults"]["max_context"] == 32768

    def test_constraints_included(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert "kv_cache_budget" in spec["constraints"]
        assert spec["constraints"]["kv_cache_budget"]["type"] == "numeric"

    def test_expansion_included(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert "vllm" in spec["expansion"]

    def test_metadata_included(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["metadata"]["vram_estimate"] == "~84 GB"

    def test_runtime_version_in_profile(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["profile"]["runtime_version"] == "26.02"

    def test_no_agent_spec_raises(self):
        inst = _make_instance(with_spec=False)
        with pytest.raises(ValueError, match="no agent_spec"):
            _build_spec_dict(inst)

    def test_overridables_included(self):
        inst = _make_instance()
        spec = _build_spec_dict(inst)
        assert spec["overridables"] == [
            "kv_cache_budget", "max_context", "kv_cache_dtype"
        ]


class TestGenerateSpec:
    """Tests for generate_spec (single instance)."""

    def test_returns_filename_and_content(self):
        inst = _make_instance()
        filename, content = generate_spec(inst)
        assert filename == "vllm_qwen32b.yaml"
        assert "schema_version" in content

    def test_yaml_is_parseable(self):
        inst = _make_instance()
        _, content = generate_spec(inst)
        data = yaml.safe_load(content)
        assert data["profile"]["id"] == "vllm_qwen32b"

    def test_header_comment(self):
        inst = _make_instance()
        _, content = generate_spec(inst)
        assert content.startswith("# Profile Spec: vllm_qwen32b")
        assert "Generated from S0 Registry" in content

    def test_roundtrip_yaml_structure(self):
        """Generated YAML, when parsed, contains all spec sections."""
        inst = _make_instance()
        _, content = generate_spec(inst)
        data = yaml.safe_load(content)
        assert "profile" in data
        assert "defaults" in data
        assert "overridables" in data
        assert "constraints" in data
        assert "exec_template" in data
        assert "expansion" in data
        assert "metadata" in data


class TestDeriveFilename:
    """Tests for _derive_filename."""

    def test_hyphen_profile(self):
        assert _derive_filename("vllm-qwen32b-fp4") == "vllm-qwen32b-fp4.yaml"

    def test_underscore_profile(self):
        assert _derive_filename("vllm_qwen32b") == "vllm_qwen32b.yaml"

    def test_trt_profile(self):
        assert _derive_filename("trt-llama70b-fp4") == "trt-llama70b-fp4.yaml"


# =====================================================================
# 2. Batch generation
# =====================================================================

class TestGenerateSpecs:
    """Tests for generate_specs (batch)."""

    def test_generates_only_instances_with_spec(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        results = generate_specs(store, out_dir)
        # Only vllm_qwen32b has a spec; ollama does not
        assert len(results) == 1
        assert results[0].success
        assert results[0].filename == "vllm_qwen32b.yaml"
        assert (out_dir / "vllm_qwen32b.yaml").exists()

    def test_creates_output_dir(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "new" / "nested" / "dir"
        results = generate_specs(store, out_dir)
        assert out_dir.exists()
        assert len(results) == 1

    def test_overwrite_true(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        # Overwrite should succeed
        results = generate_specs(store, out_dir, overwrite=True)
        assert results[0].success

    def test_overwrite_false_blocks(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        results = generate_specs(store, out_dir, overwrite=False)
        assert not results[0].success
        assert "overwrite" in results[0].error.lower()

    def test_empty_db_returns_empty(self, store, tmp_path):
        out_dir = tmp_path / "specs"
        results = generate_specs(store, out_dir)
        assert len(results) == 0

    def test_multiple_instances_with_spec(self, store, tmp_path):
        model = _make_model()
        store.add_model(model)
        store.add_instance(_make_instance(profile_id="vllm_qwen32b"))
        store.add_instance(_make_instance(
            profile_id="trt_qwen32b",
            runtime="tensorrt",
        ))
        out_dir = tmp_path / "specs"
        results = generate_specs(store, out_dir)
        assert len(results) == 2
        assert all(r.success for r in results)

    def test_generated_files_are_valid_yaml(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        for f in out_dir.glob("*.yaml"):
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            assert "profile" in data

    def test_result_includes_profile_id(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        results = generate_specs(store, out_dir)
        assert results[0].runtime_profile_id == "vllm_qwen32b"


# =====================================================================
# 3. Verify / round-trip
# =====================================================================

class TestVerifySpecs:
    """Tests for verify_specs."""

    def test_verify_match_roundtrip(self, store, tmp_path):
        """Generate, then verify against self — should match."""
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        results = verify_specs(store, out_dir)
        assert len(results) == 1
        assert results[0].match
        assert results[0].differences == []

    def test_verify_detects_missing_reference(self, store, tmp_path):
        _seed_store(store)
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()
        results = verify_specs(store, empty_dir)
        assert len(results) == 1
        assert not results[0].match
        assert "No reference spec found" in results[0].differences[0]

    def test_verify_detects_content_difference(self, store, tmp_path):
        """Modify a generated file, verify should detect difference."""
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        # Modify the generated file
        spec_file = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
        data["defaults"]["kv_cache_budget"] = 0.99  # Changed
        spec_file.write_text(yaml.dump(data), encoding="utf-8")
        results = verify_specs(store, out_dir)
        assert not results[0].match
        assert any("defaults" in d for d in results[0].differences)

    def test_verify_ignores_instances_without_spec(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        results = verify_specs(store, out_dir)
        # Only 1 instance has spec
        assert len(results) == 1

    def test_verify_detects_profile_difference(self, store, tmp_path):
        """Different profile.image should be detected at field level."""
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        spec_file = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
        data["profile"]["image"] = "changed:image"
        spec_file.write_text(yaml.dump(data), encoding="utf-8")
        results = verify_specs(store, out_dir)
        assert not results[0].match
        assert any("profile.image" in d for d in results[0].differences)

    def test_verify_detects_constraints_difference(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        spec_file = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
        data["constraints"]["kv_cache_budget"]["step"] = 0.10  # Changed
        spec_file.write_text(yaml.dump(data), encoding="utf-8")
        results = verify_specs(store, out_dir)
        assert not results[0].match

    def test_verify_multiple_specs(self, store, tmp_path):
        model = _make_model()
        store.add_model(model)
        store.add_instance(_make_instance(profile_id="vllm_qwen32b"))
        store.add_instance(_make_instance(
            profile_id="trt_qwen32b", runtime="tensorrt",
        ))
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        results = verify_specs(store, out_dir)
        assert len(results) == 2
        assert all(r.match for r in results)

    def test_verify_schema_version_difference(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        spec_file = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
        data["schema_version"] = "2.0"
        spec_file.write_text(yaml.dump(data), encoding="utf-8")
        results = verify_specs(store, out_dir)
        assert not results[0].match

    def test_verify_expansion_difference(self, store, tmp_path):
        _seed_store(store)
        out_dir = tmp_path / "specs"
        generate_specs(store, out_dir)
        spec_file = out_dir / "vllm_qwen32b.yaml"
        data = yaml.safe_load(spec_file.read_text(encoding="utf-8"))
        data["expansion"]["vllm"]["gpu_memory_utilization"] = "changed"
        spec_file.write_text(yaml.dump(data), encoding="utf-8")
        results = verify_specs(store, out_dir)
        assert not results[0].match


# =====================================================================
# 4. Edge cases
# =====================================================================

class TestSpecEdgeCases:

    def test_no_container_image(self):
        """Instance without container_image should omit it in profile."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        inst = RuntimeInstance(
            runtime_profile_id="test_bare",
            model_id="test/model",
            runtime="vllm",
            device="spark",
            last_updated=now,
            registered_at=now,
            agent_spec=_make_agent_spec(),
        )
        spec = _build_spec_dict(inst)
        assert "image" not in spec["profile"]

    def test_no_port(self):
        """Instance without port should omit it in profile."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        inst = RuntimeInstance(
            runtime_profile_id="test_no_port",
            model_id="test/model",
            runtime="vllm",
            device="spark",
            last_updated=now,
            registered_at=now,
            agent_spec=_make_agent_spec(),
        )
        spec = _build_spec_dict(inst)
        assert "port" not in spec["profile"]

    def test_no_start_script_no_script_name(self):
        """No start_script → no script_name in exec_template."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        inst = RuntimeInstance(
            runtime_profile_id="test_no_script",
            model_id="test/model",
            runtime="vllm",
            device="spark",
            last_updated=now,
            registered_at=now,
            agent_spec=_make_agent_spec(),
        )
        spec = _build_spec_dict(inst)
        assert "script_name" not in spec["exec_template"]

    def test_empty_aliases_not_included(self):
        """Empty aliases list should not appear in profile."""
        spec_json = json.dumps({
            "schema_version": "1.1",
            "aliases": [],
            "defaults": {"k": 1},
            "overridables": [],
            "constraints": {},
            "exec_template": {"argv": []},
            "expansion": {},
            "metadata": {},
        })
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        inst = RuntimeInstance(
            runtime_profile_id="test_empty_aliases",
            model_id="test/model",
            runtime="vllm",
            device="spark",
            last_updated=now,
            registered_at=now,
            agent_spec=spec_json,
        )
        spec = _build_spec_dict(inst)
        assert "aliases" not in spec["profile"]

    def test_minimal_agent_spec(self):
        """Minimal agent_spec with just schema_version should work."""
        spec_json = json.dumps({
            "schema_version": "1.1",
        })
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        inst = RuntimeInstance(
            runtime_profile_id="test_minimal",
            model_id="test/model",
            runtime="vllm",
            device="spark",
            last_updated=now,
            registered_at=now,
            start_script="test_start.sh",
            agent_spec=spec_json,
        )
        spec = _build_spec_dict(inst)
        assert spec["schema_version"] == "1.1"
        assert spec["profile"]["id"] == "test_minimal"
        # Optional sections should be absent
        assert "defaults" not in spec
        assert "constraints" not in spec
