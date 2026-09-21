# ---
# Header_Standard: "V1.4"
# Title: "TensorRT-LLM Client Release Generator Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_generator_tensorrt.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the TensorRT-LLM emitter: one projection per fact, argv/config disjointness, determinism, refusal, real-contract verification."
# DocID: "e9f0a1b2c3d4567890123456789ef017"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "pip:pyyaml"]
# ---
"""
TensorRT-LLM emitter tests.

The property this family exists to pin is **one projection per fact**. The
two frozen BL-052 launches disagreed with each other — one put every LlmArgs
value on argv, the other split four of them into a `--config` YAML and used a
different revision flag — so the emitter has to collapse that to one
mechanism without losing or duplicating a value. `test_argv_and_config_are_disjoint`
is the assertion that matters most here.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

import Gepetto.EC.registry.generator.tensorrt  # noqa: F401 - registers emitter
from Gepetto.EC.registry.generator import generate_client_release, verify_specs
from Gepetto.EC.registry.generator.tensorrt import (
    build_config,
    build_start_script,
)
from Gepetto.EC.registry.models import RuntimeInstance

TS = "2026-09-06T00:00:00+00:00"

# Fixture 1 — trt-qwen30b-moe-fp4 shape: both parsers, MoE via config.
_QWEN_FLAGS = json.dumps({
    "runtime": {
        "max_batch_size": 1,
        "max_num_tokens": 40960,
        "model_native_max_position_embeddings": 40960,
        "moe_expert_parallel_size": 1,
        "trust_remote_code": True,
    },
    "container": {
        "mounts": {"hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"},
    },
})

# Fixture 2 — trt-gptoss120b shape: runtime-native harmony, tiktoken mount+env.
_GPTOSS_FLAGS = json.dumps({
    "runtime": {
        "max_batch_size": 1,
        "max_num_tokens": 131072,
        "trust_remote_code": True,
    },
    "container": {
        "env_names": ["TIKTOKEN_RS_CACHE_DIR"],
        "mounts": {
            "hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface",
            "tiktoken_cache": "/home/gepetto/trtllm/tiktoken-cache:/tiktoken-cache",
        },
    },
})


def _qwen(**kw) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="trt-qwen30b-moe-fp4",
        model_id="nvidia/Qwen3-30B-A3B-FP4",
        runtime="tensorrt",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        container_name="trt_qwen30b",
        container_image="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25.dev2026081200",
        runtime_version="1.3.0rc25.dev2026081200",
        port=8103,
        context_max_technical=40960,
        context_ui_max=40960,
        kv_cache_budget_max_technical=0.8,
        kv_cache_budget_ui_max=0.8,
        kv_cache_budget_default=0.8,
        quantization="modelopt_nvfp4",
        tool_parser="qwen3",
        reasoning_parser="qwen3",
        model_revision="2538ded2a4edb247b4d2b4a8ba24e44bd4c017c3",
        cli_flags=_QWEN_FLAGS,
    )
    base.update(kw)
    # See test_generator_vllm._row: the script columns follow the container
    # name unless a case states otherwise (F152-14).
    base.setdefault("start_script", f"{base['container_name']}_start.sh")
    base.setdefault("stop_script", "trt_stop.sh")
    return RuntimeInstance(**base)


def _gptoss(**kw) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="trt-gptoss120b",
        model_id="openai/gpt-oss-120b",
        runtime="tensorrt",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        container_name="trt_gptoss120b",
        container_image="nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25.dev2026081200",
        runtime_version="1.3.0rc25.dev2026081200",
        port=8102,
        context_max_technical=131072,
        context_ui_max=131072,
        kv_cache_budget_max_technical=0.9,
        kv_cache_budget_ui_max=0.9,
        kv_cache_budget_default=0.9,
        quantization="mxfp4",
        tool_parser="runtime_native_harmony",
        reasoning_parser="runtime_native_harmony",
        model_revision="b5c939de8f754692c1647ca79fbf85e8c1e70f8a",
        cli_flags=_GPTOSS_FLAGS,
    )
    base.update(kw)
    # See test_generator_vllm._row: the script columns follow the container
    # name unless a case states otherwise (F152-14).
    base.setdefault("start_script", f"{base['container_name']}_start.sh")
    base.setdefault("stop_script", "trt_stop.sh")
    return RuntimeInstance(**base)


def _spec(out: Path, name: str) -> dict:
    return yaml.safe_load((out / name).read_text(encoding="utf-8"))


def _config(out: Path, name: str) -> dict:
    return yaml.safe_load((out / name).read_text(encoding="utf-8")) or {}


# =====================================================================
# One projection per fact
# =====================================================================

class TestOneProjectionPerFact:

    def test_argv_and_config_are_disjoint(self, tmp_path):
        """The property the whole emitter exists for. A fact on the command
        line AND in the config is a fact that will eventually disagree with
        itself — and the config silently wins, so the argv would lie."""
        for row in (_qwen(), _gptoss()):
            out = tmp_path / row.container_name
            generate_client_release([row], out)
            script = (out / f"{row.container_name}_start.sh").read_text(
                encoding="utf-8"
            )
            config = _config(out, f"{row.container_name}.llmargs.yaml")
            for key in config:
                assert f"--{key} " not in script, (
                    f"{key} is in the config AND on the argv of "
                    f"{row.runtime_profile_id}"
                )

    def test_the_overridable_three_stay_on_argv(self, tmp_path):
        """`free_gpu_memory_fraction`, `max_seq_len` and `max_batch_size` are
        the Agent's runtime-overridable surface ($1 $2 $3); moving them into
        the config would put them out of the resolver's reach."""
        script = build_start_script(_qwen())
        assert '--free_gpu_memory_fraction "$KV_CACHE_BUDGET"' in script
        assert '--max_seq_len "$MAX_CONTEXT"' in script
        assert '--max_batch_size "$BATCH_SIZE"' in script
        config = yaml.safe_load(build_config(_qwen()).split("\n\n", 1)[1])
        assert "free_gpu_memory_fraction" not in config
        assert "max_seq_len" not in config
        assert "max_batch_size" not in config

    def test_config_carries_the_evidenced_remainder(self, tmp_path):
        """The frozen qwen30b config carried four keys; two of them
        (free_gpu_memory_fraction, max_batch_size) are argv here, so the
        derived config carries exactly the other two."""
        generate_client_release([_qwen()], tmp_path)
        config = _config(tmp_path, "trt_qwen30b.llmargs.yaml")
        assert config == {"max_num_tokens": 40960, "moe_expert_parallel_size": 1}

    def test_a_model_property_is_projected_nowhere_and_reported(self, tmp_path):
        """`model_native_max_position_embeddings` appears in neither frozen
        argv nor the evidenced config carried_keys. Writing it into the
        config would hand trtllm-serve a key it does not define, so it is
        reported rather than guessed onto a side."""
        result = generate_client_release([_qwen()], tmp_path)
        assert result.ok
        config = _config(tmp_path, "trt_qwen30b.llmargs.yaml")
        script = (tmp_path / "trt_qwen30b_start.sh").read_text(encoding="utf-8")
        assert "model_native_max_position_embeddings" not in config
        assert "model_native_max_position_embeddings" not in script
        assert any(
            "model_native_max_position_embeddings" in note
            for note in result.notes
        )


# =====================================================================
# Flag forms
# =====================================================================

class TestFlagForms:

    def test_parsers_use_underscores_not_hyphens(self):
        """TensorRT-LLM's spelling differs from vLLM's; the two are separate
        vocabularies, not a style choice."""
        script = build_start_script(_qwen())
        assert "--tool_parser qwen3" in script
        assert "--reasoning_parser qwen3" in script
        assert "--tool-call-parser" not in script

    def test_runtime_native_harmony_emits_no_parser_flag(self):
        """GPT-OSS handles reasoning and tools natively; the manifest forbids
        inventing an external flag, and the frozen argv carries none."""
        script = build_start_script(_gptoss())
        assert "--tool_parser" not in script
        assert "--reasoning_parser" not in script

    def test_explicit_absence_token_also_omits_the_flag(self):
        script = build_start_script(_qwen(reasoning_parser="none"))
        assert "--reasoning_parser" not in script
        assert "--tool_parser qwen3" in script

    def test_revision_uses_the_canonical_flag_only(self):
        """`--hf_revision` was the other evidenced spelling of the same fact.
        One canonical projection, per ruling D7 R10."""
        script = build_start_script(_qwen())
        assert "--revision 2538ded2a4edb247b4d2b4a8ba24e44bd4c017c3" in script
        assert "--hf_revision" not in script

    def test_revision_omitted_when_null(self):
        assert "--revision" not in build_start_script(_qwen(model_revision=None))

    def test_quantization_is_never_projected(self):
        """TensorRT-LLM reads it from the checkpoint — evidenced by its
        absence from both frozen argv, even for the NVFP4 profile."""
        script = build_start_script(_qwen())
        assert "--quantization" not in script
        assert "modelopt" not in script

    def test_trust_remote_code_only_when_true(self):
        assert "--trust_remote_code" in build_start_script(_qwen())
        flags = json.loads(_QWEN_FLAGS)
        flags["runtime"]["trust_remote_code"] = False
        script = build_start_script(_qwen(cli_flags=json.dumps(flags)))
        assert "--trust_remote_code" not in script

    def test_dtype_and_kv_cache_dtype_are_never_written(self):
        """Both are NULL on the dev TRT rows; the runtime resolved them to
        'auto'. Emitting that literal would record a runtime default as
        though BL-052 had evidenced it."""
        script = build_start_script(_qwen())
        assert "--dtype" not in script
        assert "--kv_cache_dtype" not in script


class TestConfigMount:

    def test_config_is_mounted_from_the_release_directory(self):
        script = build_start_script(_qwen())
        assert 'RELEASE_DIR="$(cd "$(dirname "$0")" && pwd)"' in script
        assert 'CONFIG_FILE="$RELEASE_DIR/trt_qwen30b.llmargs.yaml"' in script
        assert (
            '--volume "$CONFIG_FILE:/gepetto/profiles/trt_qwen30b.llmargs.yaml:ro"'
            in script
        )
        assert '--config "/gepetto/profiles/trt_qwen30b.llmargs.yaml"' in script

    def test_a_missing_config_aborts_before_docker_run(self):
        script = build_start_script(_qwen())
        guard = script.index('if [ ! -f "$CONFIG_FILE" ]')
        assert guard < script.index("docker run")

    def test_trt_gptoss_shape_carries_its_tiktoken_value(self):
        """The live trt-gptoss120b shape after WO-5-B0: the cache dir arrives
        as a value, not as a name whose value nothing supplies."""
        flags = json.dumps({
            "runtime": {"max_batch_size": 1, "trust_remote_code": True},
            "container": {
                "env": {"TIKTOKEN_RS_CACHE_DIR": "/tiktoken-cache"},
                "mounts": {
                    "hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface",
                    "tiktoken_cache": "/home/gepetto/trtllm/tiktoken-cache:/tiktoken-cache",
                },
            },
        })
        script = build_start_script(_gptoss(cli_flags=flags))
        assert "--env TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache" in script
        assert '--volume "/home/gepetto/trtllm/tiktoken-cache:/tiktoken-cache"' in script
        assert "--env HF_TOKEN" in script

    def test_container_env_value_is_shell_quoted(self):
        flags = json.dumps({
            "runtime": {"max_batch_size": 1},
            "container": {"env": {"OPTS": "a b"}},
        })
        script = build_start_script(_gptoss(cli_flags=flags))
        assert "--env OPTS='a b'" in script

    def test_the_same_bind_under_two_keys_is_emitted_once(self):
        hf = "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"
        flags = json.dumps({
            "runtime": {"max_batch_size": 1},
            "container": {"mounts": {"hf_cache": hf, "cache": hf}},
        })
        script = build_start_script(_gptoss(cli_flags=flags))
        assert script.count(f'--volume "{hf}"') == 1

    def test_container_mounts_and_env_names_reach_docker(self):
        script = build_start_script(_gptoss())
        assert '--volume "/home/gepetto/trtllm/tiktoken-cache:/tiktoken-cache"' in script
        assert "--env TIKTOKEN_RS_CACHE_DIR" in script
        assert "--env HF_TOKEN" in script


# =====================================================================
# Spec
# =====================================================================

class TestSpec:

    def test_qualified_carries_batch_size_not_kv_cache_dtype(self, tmp_path):
        """The Agent's own rule for non-vLLM specs (spec_loader L208-210)."""
        generate_client_release([_qwen()], tmp_path)
        qualified = _spec(tmp_path, "trt-qwen30b-moe-fp4.yaml")["qualified"]
        assert qualified["batch_size"] == 1
        assert "kv_cache_dtype" not in qualified

    def test_exec_template_argv_is_the_trt_triple(self, tmp_path):
        generate_client_release([_qwen()], tmp_path)
        spec = _spec(tmp_path, "trt-qwen30b-moe-fp4.yaml")
        assert spec["exec_template"]["argv"] == [
            "{kv_cache_budget}", "{max_context}", "{batch_size}",
        ]
        assert spec["exec_template"]["script_name"] == "trt_qwen30b_start.sh"

    def test_spec_records_the_revision(self, tmp_path):
        generate_client_release([_qwen()], tmp_path)
        spec = _spec(tmp_path, "trt-qwen30b-moe-fp4.yaml")
        assert len(spec["metadata"]["profile_revision"]) == 64


# =====================================================================
# Determinism, refusal, family
# =====================================================================

class TestDeterminism:

    def test_two_runs_produce_identical_bytes(self, tmp_path):
        a, b = tmp_path / "a", tmp_path / "b"
        rows = [_qwen(), _gptoss()]
        generate_client_release(rows, a)
        generate_client_release(rows, b)
        names = sorted(p.name for p in a.iterdir())
        assert names == sorted(p.name for p in b.iterdir())
        for name in names:
            assert (a / name).read_bytes() == (b / name).read_bytes(), name

    def test_config_keys_are_sorted(self, tmp_path):
        body = build_config(_qwen()).split("\n\n", 1)[1]
        keys = [line.split(":")[0] for line in body.splitlines() if line.strip()]
        assert keys == sorted(keys)

    def test_changing_a_relevant_field_changes_every_artefact(self, tmp_path):
        a, b = tmp_path / "a", tmp_path / "b"
        generate_client_release([_qwen()], a)
        generate_client_release([_qwen(context_ui_max=32768)], b)
        for name in ("trt-qwen30b-moe-fp4.yaml", "trt_qwen30b_start.sh",
                     "trt_qwen30b.llmargs.yaml"):
            assert (a / name).read_bytes() != (b / name).read_bytes(), name


class TestRefusal:

    def test_null_nested_batch_size_refuses_by_name(self, tmp_path):
        """`max_batch_size` lives inside cli_flags, not in a column, but it is
        the Spec's batch_size and the third positional — its absence must
        refuse by name, not crash the emitter."""
        flags = json.loads(_QWEN_FLAGS)
        del flags["runtime"]["max_batch_size"]
        result = generate_client_release(
            [_qwen(cli_flags=json.dumps(flags))], tmp_path,
        )
        assert not result.ok
        refusal = result.refusals[0]
        assert refusal.code == "REQUIRED_FIELD_NULL"
        assert "cli_flags.runtime.max_batch_size" in refusal.missing_fields
        assert not any(tmp_path.iterdir())

    @pytest.mark.parametrize("field", [
        "kv_cache_budget_default", "context_ui_max", "kv_cache_budget_ui_max",
        "container_name", "container_image", "port",
        "tool_parser", "reasoning_parser",
    ])
    def test_null_required_column_refuses(self, tmp_path, field):
        result = generate_client_release([_qwen(**{field: None})], tmp_path)
        assert not result.ok
        assert field in result.refusals[0].missing_fields

    def test_dtype_and_kv_cache_dtype_are_optional(self, tmp_path):
        """NULL on every dev TRT row; absence means 'let LlmArgs default'."""
        result = generate_client_release(
            [_qwen(dtype=None, kv_cache_dtype=None)], tmp_path,
        )
        assert result.ok


class TestFamilyFiles:

    def test_one_stop_script_for_the_family(self, tmp_path):
        generate_client_release([_qwen(), _gptoss()], tmp_path)
        assert (tmp_path / "trt_stop.sh").exists()
        assert "${1:?container_name argv is required}" in (
            tmp_path / "trt_stop.sh"
        ).read_text(encoding="utf-8")

    @pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")
    def test_generated_scripts_are_valid_shell(self, tmp_path):
        """Raw bytes on stdin: `bash` here may be the WSL shim, which cannot
        read a Windows path, and `text=True` would re-encode LF as CRLF."""
        generate_client_release([_qwen(), _gptoss()], tmp_path)
        for name in ("trt_qwen30b_start.sh", "trt_gptoss120b_start.sh",
                     "trt_stop.sh"):
            proc = subprocess.run(
                [shutil.which("bash"), "-n"],
                input=(tmp_path / name).read_bytes(),
                capture_output=True,
            )
            assert proc.returncode == 0, f"{name}: {proc.stderr.decode()}"


# =====================================================================
# Verification against the real Device-Agent contract
# =====================================================================

class TestVerifySpecs:

    def test_both_fixtures_verify(self, tmp_path):
        generate_client_release([_qwen(), _gptoss()], tmp_path)
        checks = verify_specs(tmp_path)
        assert len(checks) == 2, [c.filename for c in checks]
        assert all(c.valid for c in checks), [c.error for c in checks]

    def test_resolver_yields_the_declared_trt_argv(self, tmp_path):
        generate_client_release([_qwen()], tmp_path)
        check = verify_specs(tmp_path)[0]
        assert check.argv == ("0.80", "40960", "1")
        assert check.script_name == "trt_qwen30b_start.sh"

    def test_the_derived_config_is_not_mistaken_for_a_spec(self, tmp_path):
        """A release directory holds YAML that is not an Agent Spec; the
        config must be excluded by name, not by being quietly reclassified."""
        generate_client_release([_qwen()], tmp_path)
        assert (tmp_path / "trt_qwen30b.llmargs.yaml").exists()
        assert [c.filename for c in verify_specs(tmp_path)] == [
            "trt-qwen30b-moe-fp4.yaml"
        ]

    def test_mixed_family_release_verifies(self, tmp_path):
        """vLLM and TensorRT-LLM in one release: both stop scripts, both Spec
        shapes, no collision."""
        import Gepetto.EC.registry.generator.vllm  # noqa: F401
        from Gepetto.EC.registry.tests.test_generator_vllm import _row as vllm_row

        generate_client_release([_qwen(), vllm_row()], tmp_path)
        assert (tmp_path / "trt_stop.sh").exists()
        assert (tmp_path / "vllm_stop.sh").exists()
        checks = verify_specs(tmp_path)
        assert len(checks) == 2
        assert all(c.valid for c in checks), [c.error for c in checks]
