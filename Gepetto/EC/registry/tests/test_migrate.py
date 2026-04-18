# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Migration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_migrate.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for migration tool: runtimes.yaml + Agent Specs → Registry DB."
# DocID: "a6b7c8d9e0f1234567890123456a0123"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0", "pip:pyyaml@6.0"]
# ---
"""
Tests for the migration tool and bootstrap check.

Categories:
  1. Model metadata extraction (~15)
  2. Spec loading (~10)
  3. Full migration (~25)
  4. Bootstrap check (~15)
  5. Edge cases (~10)
"""
import json
from pathlib import Path

import pytest
import yaml

pytest.skip(
    "BL-032 AP-c7: legacy migrate.py is superseded by migrate_bl032.py. "
    "The legacy module will be removed in Chat 2c/c7; its tests stay skipped until then.",
    allow_module_level=True,
)

from Gepetto.EC.registry.bootstrap import check_registry
from Gepetto.EC.registry.migrate import (
    _build_agent_spec_json,
    _extract_model_metadata,
    _extract_ollama_metadata,
    load_agent_specs,
    migrate,
)
from Gepetto.EC.registry.store import RegistryStore


# =====================================================================
# Fixtures: minimal runtimes.yaml and spec files
# =====================================================================

_MINIMAL_RUNTIMES = {
    "version": 1,
    "runtimes": {
        "ollama": {
            "type": "always_on",
            "endpoint": "http://127.0.0.1:11434",
            "health_url": "http://127.0.0.1:11434/api/tags",
            "models": [
                {"id": "qwen2.5:32b", "display": "Qwen 2.5 32B"},
                {"id": "deepseek-r1:32b", "display": "DeepSeek R1 32B"},
            ],
        },
        "heavy": {
            "type": "exclusive_slot",
            "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 60},
            "profiles": [
                {
                    "id": "vllm-qwen8b-fp4",
                    "runtime": "vllm",
                    "display": "vLLM | Qwen3 8B | FP4",
                    "model_name": "nvidia/Qwen3-8B-FP4",
                    "endpoint": "http://127.0.0.1:8001",
                    "health_url": "http://127.0.0.1:8001/v1/models",
                    "container_name": "vllm_qwen8b",
                    "start_script": "vllm_qwen8b_start.sh",
                    "stop_script": "vllm_stop.sh",
                    "max_seq_len": 32768,
                    "warmup": {"prompt": "Hi", "max_tokens": 8, "timeout_sec": 30},
                    "capabilities": {"openai_chat": True, "tools": True},
                },
                {
                    "id": "trt-qwen32b-fp4",
                    "runtime": "tensorrt",
                    "display": "TRT | Qwen3 32B | FP4",
                    "model_name": "nvidia/Qwen3-32B-FP4",
                    "endpoint": "http://127.0.0.1:8002",
                    "health_url": "http://127.0.0.1:8002/v1/models",
                    "container_name": "trt_qwen32b",
                    "start_script": "trt_qwen32b_start.sh",
                    "stop_script": "trt_stop.sh",
                    "max_seq_len": 32768,
                    "warmup": {"prompt": "Hi", "max_tokens": 8, "timeout_sec": 30},
                    "capabilities": {"openai_chat": True, "tools": False},
                },
                {
                    "id": "vllm-qwen32b-fp4",
                    "runtime": "vllm",
                    "display": "vLLM | Qwen3 32B | FP4",
                    "model_name": "nvidia/Qwen3-32B-FP4",
                    "endpoint": "http://127.0.0.1:8001",
                    "health_url": "http://127.0.0.1:8001/v1/models",
                    "container_name": "vllm_qwen32b",
                    "start_script": "vllm_qwen32b_start.sh",
                    "stop_script": "vllm_stop.sh",
                    "max_seq_len": 32768,
                    "warmup": {"prompt": "Hi", "max_tokens": 8, "timeout_sec": 30},
                    "capabilities": {"openai_chat": True, "tools": True},
                },
            ],
        },
    },
}


_MINIMAL_SPEC = {
    "schema_version": "1.1",
    "profile": {
        "id": "vllm_qwen8b",
        "aliases": ["vllm-qwen8b-fp4"],
        "runtime": "vllm",
        "runtime_version": "26.02",
        "model": "nvidia/Qwen3-8B-FP4",
        "image": "nvcr.io/nvidia/vllm:26.02-py3",
        "port": 8001,
    },
    "defaults": {"kv_cache_budget": 0.85, "max_context": 32768},
    "overridables": ["kv_cache_budget", "max_context"],
    "constraints": {
        "kv_cache_budget": {"type": "numeric", "base_range": {"min": 0.5, "max": 0.95}},
    },
    "exec_template": {
        "script_name": "vllm_qwen8b_start.sh",
        "argv": ["{kv_cache_budget}", "{max_context}"],
        "env": {"HF_TOKEN": "${HF_TOKEN}"},
    },
    "expansion": {"vllm": {"gpu_memory_utilization": "{kv_cache_budget}"}},
    "metadata": {"vram_estimate": "~84 GB", "role": "Worker Fast"},
}

_TRT_SPEC = {
    "schema_version": "1.1",
    "profile": {
        "id": "trt_qwen32b",
        "aliases": ["trt-qwen32b-fp4"],
        "runtime": "tensorrt",
        "runtime_version": "1.3.0rc7",
        "model": "nvidia/Qwen3-32B-FP4",
        "image": "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc7",
        "port": 8002,
    },
    "defaults": {"kv_cache_budget": 0.25, "max_context": 32768},
    "overridables": ["kv_cache_budget", "max_context"],
    "constraints": {},
    "exec_template": {
        "script_name": "trt_qwen32b_start.sh",
        "argv": ["{kv_cache_budget}", "{max_context}"],
    },
    "expansion": {},
    "metadata": {"vram_estimate": "~27 GB", "role": "Worker Heavy"},
}


@pytest.fixture
def runtimes_file(tmp_path):
    p = tmp_path / "runtimes.yaml"
    p.write_text(yaml.dump(_MINIMAL_RUNTIMES), encoding="utf-8")
    return p


@pytest.fixture
def specs_dir(tmp_path):
    d = tmp_path / "specs"
    d.mkdir()
    (d / "vllm_qwen8b.yaml").write_text(yaml.dump(_MINIMAL_SPEC), encoding="utf-8")
    (d / "trt_qwen32b.yaml").write_text(yaml.dump(_TRT_SPEC), encoding="utf-8")
    return d


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "data" / "registry.db"


# =====================================================================
# 1. Model Metadata Extraction
# =====================================================================

class TestModelMetadata:
    def test_qwen_32b_fp4(self):
        r = _extract_model_metadata("nvidia/Qwen3-32B-FP4")
        assert r["model_family"] == "Qwen3"  # Qwen3 is a distinct family from Qwen2.5
        assert r["parameter_count"] == "32B"
        assert r["quantization"] == "FP4"

    def test_qwen_8b_fp8(self):
        r = _extract_model_metadata("nvidia/Qwen3-8B-FP8")
        assert r["parameter_count"] == "8B"
        assert r["quantization"] == "FP8"

    def test_llama_70b(self):
        r = _extract_model_metadata("nvidia/Llama-3.3-70B-Instruct-FP4")
        assert r["model_family"] == "Llama"
        assert r["parameter_count"] == "70B"
        assert r["quantization"] == "FP4"

    def test_nemotron(self):
        r = _extract_model_metadata("nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8")
        assert r["parameter_count"] == "30B"
        assert r["quantization"] == "FP8"

    def test_phi4(self):
        r = _extract_model_metadata("nvidia/Phi-4-reasoning-plus-FP4")
        assert r["model_family"] == "Phi"
        assert r["quantization"] == "FP4"

    def test_gptoss_120b(self):
        r = _extract_model_metadata("openai/gpt-oss-120b")
        assert r["parameter_count"] == "120B"

    def test_gptoss_20b(self):
        r = _extract_model_metadata("openai/gpt-oss-20b")
        assert r["parameter_count"] == "20B"

    def test_qwen_14b_nvfp4(self):
        r = _extract_model_metadata("nvidia/Qwen3-14B-NVFP4")
        assert r["parameter_count"] == "14B"
        assert r["quantization"] == "NVFP4"

    def test_llama4_scout(self):
        r = _extract_model_metadata("nvidia/Llama-4-Scout-17B-16E-Instruct-FP4")
        assert r["parameter_count"] == "17B"
        assert r["quantization"] == "FP4"

    def test_qwen30b_moe(self):
        r = _extract_model_metadata("nvidia/Qwen3-30B-A3B-FP4")
        assert r["parameter_count"] == "30B"
        assert r["quantization"] == "FP4"


class TestOllamaMetadata:
    def test_qwen25_32b(self):
        r = _extract_ollama_metadata("qwen2.5:32b")
        assert r["parameter_count"] == "32B"
        assert r["model_family"] is not None

    def test_deepseek_r1_70b(self):
        r = _extract_ollama_metadata("deepseek-r1:70b")
        assert r["parameter_count"] == "70B"

    def test_deepseek_coder_16b(self):
        r = _extract_ollama_metadata("deepseek-coder-v2:16b")
        assert r["parameter_count"] == "16B"

    def test_qwen25_72b_instruct(self):
        r = _extract_ollama_metadata("qwen2.5:72b-instruct")
        assert r["parameter_count"] == "72B"

    def test_no_size_tag(self):
        r = _extract_ollama_metadata("some-model")
        assert r["parameter_count"] is None


# =====================================================================
# 2. Spec Loading
# =====================================================================

class TestSpecLoading:
    def test_load_specs(self, specs_dir):
        specs = load_agent_specs(specs_dir)
        # Indexed by profile.id AND aliases
        assert "vllm_qwen8b" in specs
        assert "vllm-qwen8b-fp4" in specs
        assert "trt_qwen32b" in specs
        assert "trt-qwen32b-fp4" in specs

    def test_load_empty_dir(self, tmp_path):
        d = tmp_path / "empty"
        d.mkdir()
        assert load_agent_specs(d) == {}

    def test_load_nonexistent_dir(self, tmp_path):
        assert load_agent_specs(tmp_path / "nope") == {}

    def test_spec_data_structure(self, specs_dir):
        specs = load_agent_specs(specs_dir)
        data = specs["vllm-qwen8b-fp4"]
        assert "profile" in data
        assert "defaults" in data
        assert data["profile"]["id"] == "vllm_qwen8b"

    def test_build_agent_spec_json(self):
        result = json.loads(_build_agent_spec_json(_MINIMAL_SPEC))
        assert result["schema_version"] == "1.1"
        assert result["aliases"] == ["vllm-qwen8b-fp4"]
        assert result["defaults"]["kv_cache_budget"] == 0.85
        assert "script_name" not in result["exec_template"]
        assert result["exec_template"]["argv"] == ["{kv_cache_budget}", "{max_context}"]

    def test_spec_excludes_script_name(self):
        """exec_template.script_name must NOT be in agent_spec (single source: instance row)."""
        result = json.loads(_build_agent_spec_json(_MINIMAL_SPEC))
        assert "script_name" not in result.get("exec_template", {})


# =====================================================================
# 3. Full Migration
# =====================================================================

class TestMigration:
    def test_migrate_creates_models(self, runtimes_file, specs_dir, db_path):
        counts = migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        # 3 unique models: Qwen3-8B-FP4, Qwen3-32B-FP4, qwen2.5:32b, deepseek-r1:32b
        assert store.count_models() == 4
        store.close()

    def test_migrate_creates_instances(self, runtimes_file, specs_dir, db_path):
        counts = migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        # 3 heavy + 2 ollama = 5 instances
        assert store.count_instances() == 5
        store.close()

    def test_migrate_counts(self, runtimes_file, specs_dir, db_path):
        counts = migrate(runtimes_file, specs_dir, db_path)
        assert counts["models"] == 4
        assert counts["instances"] == 5

    def test_model_deduplication(self, runtimes_file, specs_dir, db_path):
        """Qwen3-32B-FP4 appears in both vllm and trt profiles → 1 model row."""
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        insts = store.list_instances_for_model("nvidia/Qwen3-32B-FP4")
        assert len(insts) == 2  # vllm + trt
        store.close()

    def test_heavy_instance_fields(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen8b-fp4")
        assert inst is not None
        assert inst.runtime == "vllm"
        assert inst.device == "spark"
        assert inst.endpoint == "http://127.0.0.1:8001"
        assert inst.container_name == "vllm_qwen8b"
        assert inst.start_script == "vllm_qwen8b_start.sh"
        assert inst.max_seq_len == 32768
        assert inst.runtime_status == "idle"
        store.close()

    def test_ollama_instance_fields(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("ollama-qwen2.5:32b")
        assert inst is not None
        assert inst.runtime == "ollama"
        assert inst.endpoint is None
        assert inst.agent_spec is None
        store.close()

    def test_spec_matched(self, runtimes_file, specs_dir, db_path):
        """vllm-qwen8b-fp4 should have agent_spec from matching YAML."""
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen8b-fp4")
        assert inst.agent_spec is not None
        spec = inst.agent_spec_dict
        assert spec["schema_version"] == "1.1"
        assert spec["defaults"]["kv_cache_budget"] == 0.85
        store.close()

    def test_spec_with_container_image(self, runtimes_file, specs_dir, db_path):
        """Container image comes from spec, not runtimes.yaml."""
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen8b-fp4")
        assert inst.container_image == "nvcr.io/nvidia/vllm:26.02-py3"
        assert inst.runtime_version == "26.02"
        store.close()

    def test_trt_spec_matched(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("trt-qwen32b-fp4")
        assert inst.agent_spec is not None
        assert inst.container_image == "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc7"
        store.close()

    def test_unmatched_spec_still_migrates(self, runtimes_file, specs_dir, db_path):
        """vllm-qwen32b-fp4 has no spec file in test fixtures → migrates without spec."""
        counts = migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst is not None
        assert inst.agent_spec is None
        assert counts["specs_missing"] >= 1
        store.close()

    def test_capabilities_json(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen8b-fp4")
        caps = inst.capabilities_dict
        assert caps["openai_chat"] is True
        assert caps["tools"] is True
        store.close()

    def test_port_extracted_from_endpoint(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        assert store.get_instance("vllm-qwen8b-fp4").port == 8001
        assert store.get_instance("trt-qwen32b-fp4").port == 8002
        store.close()

    def test_dry_run_no_db(self, runtimes_file, specs_dir, db_path):
        counts = migrate(runtimes_file, specs_dir, db_path, dry_run=True)
        assert counts["models"] == 4
        assert counts["instances"] == 5
        assert not db_path.exists()

    def test_nonempty_db_rejects(self, runtimes_file, specs_dir, db_path):
        """Migration refuses to run on a non-empty DB."""
        migrate(runtimes_file, specs_dir, db_path)
        with pytest.raises(SystemExit):
            migrate(runtimes_file, specs_dir, db_path)

    def test_joined_query_after_migrate(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        joined = store.list_instances_with_models()
        assert len(joined) == 5
        for j in joined:
            assert j.display_name  # model display_name populated
        store.close()

    def test_warmup_fields(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        store = RegistryStore(db_path)
        inst = store.get_instance("vllm-qwen8b-fp4")
        assert inst.warmup_prompt == "Hi"
        assert inst.warmup_max_tokens == 8
        assert inst.warmup_timeout_sec == 30
        store.close()


# =====================================================================
# 4. Bootstrap Check
# =====================================================================

class TestBootstrap:
    def test_missing_db_fails(self, tmp_path):
        assert check_registry(tmp_path / "nope.db") is False

    def test_empty_db_fails(self, db_path):
        store = RegistryStore(db_path)
        store.close()
        assert check_registry(db_path) is False

    def test_populated_db_passes(self, runtimes_file, specs_dir, db_path):
        migrate(runtimes_file, specs_dir, db_path)
        assert check_registry(db_path) is True

    def test_only_models_no_instances_fails(self, db_path):
        store = RegistryStore(db_path)
        from Gepetto.EC.registry.models import Model
        store.add_model(Model(
            model_id="test/model",
            display_name="Test",
            registered_at="2026-01-01T00:00:00+00:00",
        ))
        store.close()
        assert check_registry(db_path) is False


# =====================================================================
# 5. Edge Cases
# =====================================================================

class TestMigrationEdgeCases:
    def test_empty_runtimes(self, tmp_path, specs_dir):
        rt = tmp_path / "empty.yaml"
        rt.write_text(yaml.dump({"version": 1, "runtimes": {}}), encoding="utf-8")
        db = tmp_path / "data" / "test.db"
        counts = migrate(rt, specs_dir, db, dry_run=True)
        assert counts["models"] == 0
        assert counts["instances"] == 0

    def test_no_ollama_section(self, tmp_path, specs_dir):
        data = {"version": 1, "runtimes": {"heavy": _MINIMAL_RUNTIMES["runtimes"]["heavy"]}}
        rt = tmp_path / "no_ollama.yaml"
        rt.write_text(yaml.dump(data), encoding="utf-8")
        db = tmp_path / "data" / "test.db"
        counts = migrate(rt, specs_dir, db)
        assert counts["instances"] == 3  # only heavy

    def test_no_heavy_section(self, tmp_path, specs_dir):
        data = {"version": 1, "runtimes": {"ollama": _MINIMAL_RUNTIMES["runtimes"]["ollama"]}}
        rt = tmp_path / "no_heavy.yaml"
        rt.write_text(yaml.dump(data), encoding="utf-8")
        db = tmp_path / "data" / "test.db"
        counts = migrate(rt, specs_dir, db)
        assert counts["instances"] == 2  # only ollama
