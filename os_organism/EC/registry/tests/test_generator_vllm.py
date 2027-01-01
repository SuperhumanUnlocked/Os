"""
Generator tests.

The two properties worth the most here:

  * **Determinism.** Same row, same bytes — asserted by generating twice
    into different directories and comparing. Without it `profile_revision`
    is a claim about the row that the artefacts do not honour.
  * **Verification against the REAL contract.** The Specs are checked with
    the Device Agent's own ``_validate_spec`` and its resolver, not with a
    local restatement of the rules. A local copy would prove only that the
    generator agrees with itself.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace as _replace
from pathlib import Path

import pytest
import yaml

import os_organism.EC.registry.generator.vllm  # noqa: F401 - registers the emitter
from os_organism.EC.device_agents.app.core import resolver as agent_resolver
from os_organism.EC.device_agents.app.core.spec_loader import _validate_spec
from os_organism.EC.registry.generator import (
    GenerationError,
    generate_client_release,
    verify_specs,
)
from os_organism.EC.registry.generator.core import DOCKER_CLI_UNAVAILABLE
from os_organism.EC.registry.generator.tensorrt import (
    build_start_script as _trt_start_script,
)
from os_organism.EC.registry.generator.vllm import QUANTIZATION_FLAG, build_start_script
from os_organism.EC.registry.models import RuntimeInstance

TS = "2026-09-06T00:00:00+00:00"

_CLI_FLAGS = json.dumps({
    "runtime": {"enable_auto_tool_choice": True, "trust_remote_code": True},
    "container": {
        "env_names": ["TIKTOKEN_RS_CACHE_DIR"],
        "mounts": {"hf_cache": "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"},
    },
})


def _row(**kw) -> RuntimeInstance:
    """A complete vLLM row — every emitter-required field populated."""
    base = dict(
        runtime_profile_id="vllm-qwen32b-fp4",
        model_id="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        container_name="vllm_qwen32b",
        container_image="bl052/vllm:26.07-xgrammar0.2.1",
        runtime_version="26.07",
        port=8101,
        context_max_technical=40960,
        context_ui_max=40960,
        kv_cache_budget_max_technical=0.9,
        kv_cache_budget_ui_max=0.85,
        kv_cache_budget_default=0.85,
        kv_cache_dtype="fp8",
        kv_cache_dtype_allowed='["auto", "fp8"]',
        dtype="bfloat16",
        quantization="modelopt_nvfp4",
        tool_parser="hermes",
        reasoning_parser="qwen3",
        model_revision="16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
        served_model_name="bl052-qwen32b",
        cli_flags=_CLI_FLAGS,
    )
    base.update(kw)
    # The lifecycle-script columns follow the container name unless a case
    # states otherwise: a row whose `start_script` does not name what the
    # emitter writes is not generatable, and every case that
    # overrides `container_name` means the row to stay valid.
    base.setdefault("start_script", f"{base['container_name']}_start.sh")
    base.setdefault("stop_script", "vllm_stop.sh")
    return RuntimeInstance(**base)


def _spec(out_dir: Path, name="vllm-qwen32b-fp4.yaml") -> dict:
    return yaml.safe_load((out_dir / name).read_text(encoding="utf-8"))


def _family_rows(family: str) -> list[RuntimeInstance]:
    """Complete rows of one runtime family; TensorRT-LLM's live in its own test module."""
    if family == "vllm":
        return [_row()]
    from os_organism.EC.registry.tests.test_generator_tensorrt import _gptoss, _qwen

    return [_qwen(), _gptoss()]


# =====================================================================
# Determinism
# =====================================================================

class TestDeterminism:

    @pytest.mark.parametrize("family", ["vllm", "tensorrt"])
    def test_two_runs_produce_identical_bytes(self, tmp_path, family):
        """Same row in, same bytes out — including file order and content —
        and every Spec records the revision its start script carries."""
        a, b = tmp_path / "a", tmp_path / "b"
        rows = _family_rows(family)
        generate_client_release(rows, a)
        generate_client_release(rows, b)
        names = sorted(p.name for p in a.iterdir())
        assert names == sorted(p.name for p in b.iterdir())
        for name in names:
            assert (a / name).read_bytes() == (b / name).read_bytes(), name
        specs = [_spec(a, f"{row.runtime_profile_id}.yaml") for row in rows]
        for spec in specs:
            revision = spec["metadata"]["profile_revision"]
            assert len(revision) == 64
            assert revision in (a / spec["exec_template"]["script_name"]).read_text(encoding="utf-8")

    def test_changing_a_generator_relevant_field_changes_the_bytes(self, tmp_path):
        """If the revision moves, the artefacts must move with it — otherwise
        the revision describes a row nobody can see in the release."""
        a, b = tmp_path / "a", tmp_path / "b"
        generate_client_release([_row()], a)
        generate_client_release([_row(dtype="float16")], b)
        assert (a / "vllm-qwen32b-fp4.yaml").read_bytes() != (
            b / "vllm-qwen32b-fp4.yaml"
        ).read_bytes()
        assert (a / "vllm_qwen32b_start.sh").read_bytes() != (
            b / "vllm_qwen32b_start.sh"
        ).read_bytes()

    def test_no_timestamp_leaks_into_the_output(self, tmp_path):
        """A generation timestamp would make every run differ and would make
        determinism untestable."""
        generate_client_release([_row()], tmp_path)
        for path in tmp_path.iterdir():
            text = path.read_text(encoding="utf-8")
            assert "2026-09" not in text
            assert TS not in text


# =====================================================================
# Refusal
# =====================================================================

class TestRefusal:

    @pytest.mark.parametrize("field", [
        "kv_cache_budget_default", "context_ui_max", "kv_cache_budget_ui_max",
        "container_name", "container_image", "port", "dtype",
        "kv_cache_dtype", "tool_parser", "reasoning_parser",
    ])
    def test_null_required_field_refuses_by_name(self, tmp_path, field):
        result = generate_client_release([_row(**{field: None})], tmp_path)
        assert not result.ok
        refusal = result.refusals[0]
        assert refusal.code == "REQUIRED_FIELD_NULL"
        assert field in refusal.missing_fields
        assert refusal.runtime_profile_id == "vllm-qwen32b-fp4"

    def test_a_refusal_writes_no_partial_file(self, tmp_path):
        generate_client_release([_row(kv_cache_budget_default=None)], tmp_path)
        assert not list(tmp_path.glob("*")) or not any(tmp_path.iterdir())

    def test_the_dev_state_refuses_on_the_missing_operator_default(self, tmp_path):
        """`kv_cache_budget_default` is AP-5's ruling and is NULL on every dev
        row. Generation must refuse rather than substitute a ceiling as a
        default — a tested ceiling is not a default ruling."""
        result = generate_client_release([_row(kv_cache_budget_default=None)], tmp_path)
        assert result.refusals[0].missing_fields == ("kv_cache_budget_default",)

    def test_optional_fields_may_be_null(self, tmp_path):
        """quantization, model_revision and served_model_name simply omit
        their flags; they must not block a release."""
        result = generate_client_release([_row(
            quantization=None, model_revision=None, served_model_name=None,
        )], tmp_path)
        assert result.ok
        script = (tmp_path / "vllm_qwen32b_start.sh").read_text(encoding="utf-8")
        assert "--quantization" not in script
        assert "--revision" not in script
        assert "--served-model-name" not in script

    def test_a_false_boolean_flag_refuses(self, tmp_path):
        """No evidenced vLLM launch carries one, and 'omit' vs '--no-<flag>'
        is not evidenced. Guessing is what BL-052 forbids."""
        flags = json.dumps({"runtime": {"prefix_caching": False}})
        result = generate_client_release([_row(cli_flags=flags)], tmp_path)
        assert not result.ok
        assert result.refusals[0].code == "EMITTER_REFUSED"

    def test_unknown_quantization_token_refuses(self, tmp_path):
        """A token outside the lookup still refuses. Intake never lets a
        non-canonical token reach a row, so this guards the emitter alone."""
        result = generate_client_release(
            [_row(quantization="invented_quantization")], tmp_path,
        )
        assert not result.ok
        assert "no evidenced vLLM flag projection" in result.refusals[0].detail


class TestCollision:

    def test_two_profiles_sharing_a_container_name_fail_the_whole_set(
        self, tmp_path
    ):
        """One start script silently overwriting another is not partially
        correct — the operator cannot see which half survived."""
        rows = [
            _row(),
            _row(runtime_profile_id="vllm-other", model_id="nvidia/Other"),
        ]
        with pytest.raises(GenerationError, match="collision"):
            generate_client_release(rows, tmp_path)
        assert not any(tmp_path.iterdir())

    def test_distinct_container_names_do_not_collide(self, tmp_path):
        rows = [
            _row(),
            _row(runtime_profile_id="vllm-other", container_name="vllm_other"),
        ]
        result = generate_client_release(rows, tmp_path)
        assert result.ok
        assert len(result.generated_profiles) == 2
        # One family stop script, not one per profile.
        assert (tmp_path / "vllm_stop.sh").exists()


# =====================================================================
# Spec content
# =====================================================================

class TestSpecContent:

    def test_spec_fields_come_from_the_canonical_columns(self, tmp_path):
        generate_client_release([_row()], tmp_path)
        spec = _spec(tmp_path)
        assert spec["profile"]["id"] == "vllm-qwen32b-fp4"
        assert spec["profile"]["aliases"] == ["vllm-qwen32b-fp4"]
        assert spec["profile"]["port"] == 8101
        assert spec["defaults"] == {"kv_cache_budget": 0.85}
        assert spec["qualified"]["max_context"] == 40960
        assert spec["qualified"]["parser"] == "hermes"
        assert spec["qualified"]["kv_cache_dtype"] == "fp8"
        assert spec["overridables"] == ["kv_cache_budget"]
        assert spec["constraints"]["kv_cache_budget"]["base_range"]["max"] == 0.85
        assert spec["exec_template"]["script_name"] == "vllm_qwen32b_start.sh"
        assert spec["exec_template"]["argv"] == [
            "{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}",
        ]

    def test_context_ceiling_is_the_ui_max_not_the_technical_one(self, tmp_path):
        """The Spec states the operator ceiling; the technical ceiling is a
        different fact and must not leak into it."""
        generate_client_release(
            [_row(context_max_technical=131072, context_ui_max=40960)], tmp_path,
        )
        assert _spec(tmp_path)["qualified"]["max_context"] == 40960

    def test_exec_template_carries_no_env(self, tmp_path):
        """`exec_template.env` is forbidden by the Device-Spec contract."""
        generate_client_release([_row()], tmp_path)
        assert "env" not in _spec(tmp_path)["exec_template"]


# =====================================================================
# Start script
# =====================================================================

class TestStartScript:

    def test_argv_is_positional_in_the_documented_order(self, tmp_path):
        generate_client_release([_row()], tmp_path)
        script = (tmp_path / "vllm_qwen32b_start.sh").read_text(encoding="utf-8")
        assert 'KV_CACHE_BUDGET="${1:?' in script
        assert 'MAX_CONTEXT="${2:?' in script
        assert 'KV_CACHE_DTYPE="${3:?' in script

    @pytest.mark.parametrize("token,expected", [
        # Not a transformation: modelopt_nvfp4 projects to `modelopt` while
        # modelopt_fp4 projects to itself. No rule derives one from the other.
        ("modelopt_fp4", "--quantization modelopt_fp4"),
        ("modelopt_nvfp4", "--quantization modelopt"),
        # Self-describing checkpoints emit no flag.
        ("mxfp4", None),
        ("fp8_checkpoint", None),
        ("compressed_tensors_nvfp4", None),
        ("modelopt_mixed", None),
    ])
    def test_quantization_uses_the_evidenced_lookup(self, token, expected):
        from os_organism.EC.registry.launch_schema import CANONICAL_QUANTIZATIONS

        unknown = set(QUANTIZATION_FLAG) - set(CANONICAL_QUANTIZATIONS)
        assert not unknown, f"lookup names non-canonical token(s): {unknown}"
        script = build_start_script(_row(quantization=token))
        if expected is None:
            assert "--quantization" not in script
        else:
            assert expected in script

    def test_explicit_absence_parser_omits_the_flag(self):
        """'none' is the evidenced 'uses no parser' token, distinct from
        NULL, and it means no flag rather than `--reasoning-parser none`."""
        script = build_start_script(_row(reasoning_parser="none"))
        assert "--reasoning-parser" not in script
        assert "--tool-call-parser hermes" in script

    def test_runtime_flags_render_bools_bare_and_scalars_with_a_value(self):
        flags = json.dumps({"runtime": {
            "trust_remote_code": True, "max_num_seqs": 4, "load_format": "auto", "gpu_util": 0.9,
        }})
        script = build_start_script(_row(cli_flags=flags))
        assert "--trust-remote-code" in script
        # A plain token renders unquoted, as before shell quoting.
        assert "--max-num-seqs 4" in script
        assert "--load-format auto" in script and "--gpu-util 0.9" in script

    @pytest.mark.parametrize("family, reaches", [
        ("vllm", ['--volume "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"',
                  "--env TIKTOKEN_RS_CACHE_DIR"]),
        ("tensorrt", ['--volume "/home/gepetto/trtllm/tiktoken-cache:/tiktoken-cache"',
                      "--env TIKTOKEN_RS_CACHE_DIR", "--env HF_TOKEN"]),
    ])
    def test_the_docker_frame_is_family_common(self, tmp_path, family, reaches):
        """`scripts.docker_frame` serves both families: mounts and env names
        reach docker; one bind stated under two keys is emitted once (a target
        common frame and a profile's own evidence can name one bind under
        different keys, and two identical --volume lines read like two
        different facts); and every generated script is valid shell."""
        row = _family_rows(family)[-1]
        script = (build_start_script if family == "vllm" else _trt_start_script)(row)
        for token in reaches:
            assert token in script

        hf = "/home/gepetto/trtllm/hf-cache:/root/.cache/huggingface"
        flags = json.loads(row.cli_flags)
        flags["container"] = {"mounts": {"hf_cache": hf, "cache": hf}}
        twice = (build_start_script if family == "vllm" else _trt_start_script)(
            _replace(row, cli_flags=json.dumps(flags)))
        assert twice.count(f'--volume "{hf}"') == 1

        if shutil.which("bash") is None:
            return
        # Syntax-check via stdin, never by path: `bash` on this host may be the
        # WSL shim, which cannot read a Windows path. RAW BYTES, not text:
        # `text=True` would re-encode LF as CRLF and bash would reject it.
        generate_client_release(_family_rows(family), tmp_path)
        scripts = sorted(tmp_path.glob("*.sh"))
        assert scripts
        for path in scripts:
            proc = subprocess.run([shutil.which("bash"), "-n"], input=path.read_bytes(), capture_output=True)
            assert proc.returncode == 0, f"{path.name}: {proc.stderr.decode()}"

    # --- container.env ---------------------------------------------------

    def test_container_env_reaches_docker_with_its_value(self):
        """WO-5-A E3: a bare `--env NAME` forwards nothing when no device sets
        the variable. The valued form is what makes the fact reach the run."""
        flags = json.dumps({"container": {
            "env": {"TIKTOKEN_RS_CACHE_DIR": "/tiktoken-cache"},
        }})
        script = build_start_script(_row(cli_flags=flags))
        assert "--env TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache" in script

    @pytest.mark.parametrize("name, value, rendered", [
        ("OPTS", "a b;rm -rf /", "--env OPTS='a b;rm -rf /'"),
        ("MSG", "it's", """--env MSG='it'"'"'s'"""),
    ])
    def test_an_env_value_is_shell_quoted(self, name, value, rendered):
        flags = json.dumps({"container": {"env": {name: value}}})
        assert rendered in build_start_script(_row(cli_flags=flags))

    def test_env_and_env_names_both_render_in_one_run(self):
        flags = json.dumps({"container": {
            "env": {"CACHE_DIR": "/c"},
            "env_names": ["PASSTHROUGH_VAR"],
        }})
        script = build_start_script(_row(cli_flags=flags))
        assert "--env CACHE_DIR=/c" in script
        assert "--env PASSTHROUGH_VAR \\" in script

    def test_a_family_env_name_is_never_emitted_twice(self):
        """HF_TOKEN is the family mechanism; a row naming it again must not
        produce a second, contradictory projection."""
        flags = json.dumps({"container": {"env_names": ["HF_TOKEN"]}})
        script = build_start_script(_row(cli_flags=flags))
        assert script.count("--env HF_TOKEN") == 1

    def test_distinct_binds_are_both_emitted(self):
        """Dedupe is on the spec, not a blanket one-mount rule."""
        flags = json.dumps({"container": {"mounts": {
            "hf_cache": "/a:/root/.cache",
            "tiktoken": "/b:/tiktoken-cache",
        }}})
        script = build_start_script(_row(cli_flags=flags))
        assert '--volume "/a:/root/.cache"' in script
        assert '--volume "/b:/tiktoken-cache"' in script

    def test_secret_values_are_sourced_never_inlined(self):
        script = build_start_script(_row())
        assert ".config/os_organism/secrets.env" in script
        assert "--env HF_TOKEN" in script
        # The forwarding form carries no value.
        assert "HF_TOKEN=" not in script.split("secrets.env")[-1]
        # A missing secrets file refuses unless HF_TOKEN already arrives from
        # the environment: `--env HF_TOKEN` must never launch with nothing.
        branch = script.split('elif [ -z "${HF_TOKEN:-}" ]; then', 1)[1].split("\nfi", 1)[0]
        assert "exit 1" in branch

    def test_labels_bind_the_container_to_the_revision(self):
        """WO-2-C's lesson: every fact recoverable two weeks later came from
        `docker inspect`; every fact lost came from a file."""
        script = build_start_script(_row())
        assert '--label "gepetto.profile_id=$PROFILE_ID"' in script
        assert '--label "gepetto.profile_revision=$PROFILE_REVISION"' in script
        # The run manifest carries the richer record beside the binding.
        assert "/tmp/gepetto_run_${CONTAINER_NAME}.json" in script
        assert '"profile_revision"' in script

    def test_container_is_not_auto_removed(self):
        """No `--rm`: the container must survive its own exit or the argv is
        unrecoverable after a failure."""
        script = build_start_script(_row())
        assert "--rm" not in script

    def test_scripts_use_lf_newlines(self, tmp_path):
        """The scripts run on Linux; a CRLF from a Windows executor breaks the
        shebang there, not here."""
        generate_client_release([_row()], tmp_path)
        raw = (tmp_path / "vllm_qwen32b_start.sh").read_bytes()
        assert b"\r\n" not in raw


# =====================================================================
# Verification against the real Device-Agent contract
# =====================================================================

@pytest.mark.os_organism_proof("ec_device_agents.target_launch_contract.wiring.registry")
class TestVerifySpecs:

    def test_generated_specs_pass_the_agents_own_validator(self, tmp_path):
        rows = [_row(), _row(
            runtime_profile_id="vllm-nemotron-nano30b",
            model_id="nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8",
            container_name="vllm_nemotron_nano30b",
            tool_parser="qwen3_coder", reasoning_parser="nemotron_v3",
            quantization="fp8_checkpoint", context_ui_max=262144,
        )]
        generate_client_release(rows, tmp_path)
        checks = verify_specs(tmp_path)
        assert len(checks) == 2
        assert all(c.valid for c in checks), [c.error for c in checks]

    def test_resolver_dry_run_yields_the_declared_argv(self, tmp_path):
        """The resolver builds argv only from `exec_template.argv` over the
        Spec's own facts, so this proves the template references nothing the
        Spec fails to state."""
        generate_client_release([_row()], tmp_path)
        check = verify_specs(tmp_path)[0]
        assert check.argv == ("0.85", "40960", "fp8")
        assert check.script_name == "vllm_qwen32b_start.sh"

    def test_the_default_budget_survives_its_own_constraints(self, tmp_path):
        """defaults.kv_cache_budget must sit inside the constraint range the
        same Spec declares — otherwise the resolver clamps or aborts on a
        Spec the generator called complete."""
        generate_client_release(
            [_row(kv_cache_budget_default=0.85, kv_cache_budget_ui_max=0.85)],
            tmp_path,
        )
        check = verify_specs(tmp_path)[0]
        assert check.valid, check.error
        assert check.argv[0] == "0.85"

    @pytest.mark.parametrize("shortfall", [0.05, 0.5, 1.0])
    def test_a_schema_valid_budget_below_its_own_floor_is_a_resolver_refusal(
        self, tmp_path, shortfall,
    ):
        """The schema check does not look at the default's value; only the
        resolver measures it against the floor the same Spec declares. A budget
        under that floor must come back as the resolver's refusal, not as a
        valid Spec."""
        generate_client_release([_row()], tmp_path)
        target = tmp_path / "vllm-qwen32b-fp4.yaml"
        spec = yaml.safe_load(target.read_text(encoding="utf-8"))
        floor = spec["constraints"]["kv_cache_budget"]["base_range"]["min"]
        spec["defaults"]["kv_cache_budget"] = round(floor - shortfall, 2)
        target.write_text(yaml.safe_dump(spec), encoding="utf-8")

        _validate_spec(yaml.safe_load(target.read_text(encoding="utf-8")), "vllm-qwen32b-fp4")
        check = verify_specs(tmp_path)[0]
        assert check.valid is False
        assert check.error.startswith("resolver rejected:"), check.error
        assert "BELOW_MIN[kv_cache_budget]:" in check.error

    def test_a_hand_broken_spec_is_reported_not_ignored(self, tmp_path):
        generate_client_release([_row()], tmp_path)
        target = tmp_path / "vllm-qwen32b-fp4.yaml"
        spec = yaml.safe_load(target.read_text(encoding="utf-8"))
        del spec["qualified"]["dtype"]
        target.write_text(yaml.safe_dump(spec), encoding="utf-8")
        check = verify_specs(tmp_path)[0]
        assert not check.valid
        assert "dtype" in check.error


class TestRuntimeFlagArgvRoundtrip:
    """BL-157 AP-3B: every non-boolean `cli_flags.runtime` value reaches the
    runtime as exactly the one argv element the row states.

    Proven by EXECUTING the generated serve line's argument expansion, not by
    comparing strings: `vllm` is replaced by a shell function that prints each
    argument it receives, NUL-separated, and the received argv is compared with
    the row. Stdin, raw bytes, for the reasons in the shell-validity test above.
    """

    VALUES = {
        "spaced": "two words",
        "quoted": "it's \"quoted\"",
        "dollar": "$HOME `id` $(id)",
        "backslash": r"C:\path\to\x \n",
        "speculative_config": '{"draft":{"tensor_parallel_size":1},"method":"mtp","num_speculative_tokens":3}',
        # BL-158 WO-7-B (DP59): Build Card §6.1.1's `--default-chat-template-kwargs`
        "default_chat_template_kwargs": '{"preserve_thinking":false,"reasoning_effort":"medium"}',
        "glob": "*.json ?",
        "number": 4,
        "fraction": 0.9,
    }

    @pytest.mark.skipif(shutil.which("bash") is None, reason="bash unavailable")
    def test_the_executed_argv_equals_the_row(self):
        flags = json.dumps({"runtime": {**self.VALUES, "enable_auto_tool_choice": True}})
        script = build_start_script(_row(cli_flags=flags))
        serve = script[script.index("vllm serve"):].split("\n\n", 1)[0]
        probe = (
            "set -e\n"
            "vllm() { for a in \"$@\"; do printf '%s\\0' \"$a\"; done; }\n"
            "KV_CACHE_BUDGET=0.85 MAX_CONTEXT=40960 KV_CACHE_DTYPE=fp8\n"
            f"{serve}\n"
        )
        proc = subprocess.run([shutil.which("bash")], input=probe.encode("utf-8"), capture_output=True)
        assert proc.returncode == 0, proc.stderr.decode()
        argv = proc.stdout.decode("utf-8").split("\0")[:-1]
        assert argv[0] == "serve"
        for name, value in self.VALUES.items():
            flag = "--" + name.replace("_", "-")
            assert argv[argv.index(flag) + 1] == str(value), flag
        # A true boolean stays a bare flag: the next element is another flag.
        position = argv.index("--enable-auto-tool-choice")
        assert position == len(argv) - 1 or argv[position + 1].startswith("--")
        assert json.loads(argv[argv.index("--speculative-config") + 1])["num_speculative_tokens"] == 3


# =====================================================================
# F157-07: "no docker CLI" is one run fact, "image not pulled" an image fact
# =====================================================================

@pytest.mark.tier_b
class TestDockerCliAvailability:

    def _two_spec_release(self, tmp_path) -> Path:
        generate_client_release([
            _row(),
            _row(runtime_profile_id="vllm-other", container_name="vllm_other",
                 container_image="bl052/vllm:26.08-other", port=8102,
                 served_model_name="bl052-other"),
        ], tmp_path)
        return tmp_path

    def _messages(self, caplog) -> list[str]:
        return [record.getMessage() for record in caplog.records]

    def test_no_docker_cli_is_reported_once_per_run_not_per_image(
        self, tmp_path, monkeypatch, caplog,
    ):
        """The MainHost case: docker lives in WSL, not on the Windows PATH."""
        out = self._two_spec_release(tmp_path)
        monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)
        original = agent_resolver.DockerInspector

        with caplog.at_level("DEBUG"):
            checks = verify_specs(out)

        assert [c.valid for c in checks] == [True, True]
        messages = self._messages(caplog)
        assert messages.count(DOCKER_CLI_UNAVAILABLE % "docker") == 1
        assert not [m for m in messages if "could not be executed" in m]
        assert not [m for m in messages if "Cannot resolve digest" in m]
        assert agent_resolver.DockerInspector is original, "the swap is scoped to the run"

    def test_an_image_not_present_locally_is_still_reported_per_image(
        self, tmp_path, monkeypatch, caplog,
    ):
        """With a docker CLI the probe swaps nothing: an image docker does not
        have is the inspector's own per-image answer, and stays so."""
        out = self._two_spec_release(tmp_path)
        monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/" + name)
        issued: list[list[str]] = []

        def runner(cmd, **kwargs):
            issued.append(cmd)
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="No such image")

        real = agent_resolver.DockerInspector

        class _ImageAbsent(real):
            def __init__(self, *args, **kwargs):
                kwargs.setdefault("runner", runner)
                super().__init__(*args, **kwargs)

        monkeypatch.setattr(agent_resolver, "DockerInspector", _ImageAbsent)

        with caplog.at_level("DEBUG"):
            checks = verify_specs(out)

        assert [c.valid for c in checks] == [True, True]
        messages = self._messages(caplog)
        assert not [m for m in messages if "is not available on this host" in m]
        not_pulled = sorted(m for m in messages if "Cannot resolve digest" in m)
        assert len(not_pulled) == 2
        assert "bl052/vllm:26.07-xgrammar0.2.1" in not_pulled[0] + not_pulled[1]
        assert "bl052/vllm:26.08-other" in not_pulled[0] + not_pulled[1]
        assert issued, "non-vacuity: docker was really asked"

def test_malformed_launch_json_refuses_before_release_rendering(tmp_path):
    row = _row(cli_flags='{"composition":')
    with pytest.raises(GenerationError, match="CLI_FLAGS_SHAPE_ERROR"):
        build_start_script(row)
    result = generate_client_release([row], tmp_path, local_composition=True)
    assert [refusal.code for refusal in result.refusals] == ["CLI_FLAGS_SHAPE"]
    assert not result.files
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["image_entrypoint", "explicit_serve"])
def test_composed_writer_admission(tmp_path, monkeypatch, mode):
    from types import SimpleNamespace

    from os_organism.EC.device_agents.app.core import profile_inventory as inv
    from os_organism.EC.device_agents.app.core._trial_memory import _plan
    from os_organism.EC.device_agents.app.platform.linux import _trial_runner
    from os_organism.EC.device_agents.tests.test_build import _trial_memory
    from os_organism.EC.registry.generator.vllm import build_spec
    from os_organism.EC.registry.launch_schema import (
        CliFlagsShapeError,
        composed_memory_plan,
        validate_cli_flags,
    )

    agent = tmp_path / "agent"
    (agent / "config").mkdir(parents=True)
    monkeypatch.setattr(inv, "_AGENT", agent)
    monkeypatch.setattr(agent_resolver.linux, "_trial_invocation", lambda *a, **kw: (None, None))
    source = tmp_path / "model"
    source.mkdir()
    image = "repo:26.12@sha256:" + "a"*64
    digest = "sha256:" + "b"*64
    upstream = mode == "explicit_serve"
    kind = "cache" if upstream else "model_view"
    policy = dict(version=1, memory=_trial_memory(262144))
    composition = dict(version=1, invocation=dict(mode=mode, serve_locator=None if upstream else "/model",
                                                  revision_flag="include" if upstream else "omit"),
                       assets=[dict(kind=kind, mount_key="data", manifest_sha256=digest)], resource_policy=policy)
    facts = dict(total_mib=120*1024 + 512, available_mib=105*1024, explicit_gmu_millis=800)
    limits = _plan(policy, **facts)
    assert limits == composed_memory_plan(policy, **facts) and limits["explicit_reserve_warning"]
    for evaluate in (_plan, composed_memory_plan):
        with pytest.raises(ValueError, match="insufficient available"):
            evaluate(policy, **dict(facts, available_mib=105*1024-1))
    argv = ["0.80", "262144", "fp8"]
    mtp = dict(method="mtp", num_speculative_tokens=3)

    def launch(key="speculative_config", value=mtp, *, trial=False, extra_flag=None, **env):
        if upstream:
            env["HF_HOME"] = "/model"
        container = dict(mounts={"data": "/weights:/model:ro"}, env=env)
        raw = json.dumps(value)
        runtime = dict(max_num_seqs=1, load_format="safetensors", safetensors_load_strategy="lazy",
                       speculative_config=json.dumps(mtp))
        runtime[key] = raw
        flags = json.dumps(dict(composition=composition, container=container, runtime=runtime))
        validate_cli_flags(flags)
        row = _row(container_image=image, cli_flags=flags, runtime_version="26.12", model_id="fixture/Qwen-27B",
                   context_ui_max=262144, context_max_technical=262144)
        spec = _validate_spec(build_spec(row), row.runtime_profile_id)
        proof = dict(container=container, upstream=(row.model_id, row.model_revision),
                     bindings=[["data", kind, digest, str(source), True, [str(source)], 1]])
        if extra_flag:
            spec["qualified"]["fixed_flags"].append(extra_flag)
        _, values, serve = agent_resolver._trial_composition(spec, proof, image, argv)
        assert serve[serve.index("--" + key.replace("_", "-")) + 1] == raw
        owner = SimpleNamespace(display_name=row.runtime_profile_id, revision=spec["metadata"]["profile_revision"])
        if trial:
            owner.session, owner.bundle = "session", "bundle"
        scratch = _trial_runner._check_limits(spec, argv, policy, limits)
        cmd = _trial_runner._composed(owner, spec, proof, image, serve, values, limits, "fixture", scratch)
        assert "/weights:/model:ro" in cmd and cmd[cmd.index(image)+1:] == serve
        assert serve[serve.index("--safetensors-load-strategy")+1] == "lazy"
        assert serve[-6:] == ["--gpu-memory-utilization", "0.80", "--max-model-len", "262144", "--kv-cache-dtype", "fp8"]
        assert {v for v in cmd if v.startswith(("HF_", "TRANSFORMERS_"))} == {f"{k}={v}" for k, v in env.items()}
        assert cmd[cmd.index("--memory")+1] == cmd[cmd.index("--memory-swap")+1] == str(101 << 30)
        if "--mount" in cmd:
            assert "--tmpfs" not in cmd
            return cmd[cmd.index("--mount") + 1]
        # The fractional budget consumes 409 MiB of the nominal five GiB slack.
        assert cmd[cmd.index("--tmpfs")+1].endswith(f",size={(5*1024 - 409) << 20}")
        return None

    both = dict(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    for trial in (False, True):
        base = launch(trial=trial)
        assert base and ("trial-" if trial else "productive-") in base
        for legacy in (both, *({k: v} for k, v in both.items())):
            assert launch(trial=trial, **legacy) == base
        assert launch(trial=trial, **dict(both, TRANSFORMERS_OFFLINE="true")) is None
        assert launch("compilation_config", dict(backend="example.CustomBackend"), trial=trial, **both) is None
        with pytest.raises(CliFlagsShapeError):
            launch(trial=trial, hf_hub_offline="1", **both)

    for key in ("kv_cache_memory_bytes", "num_gpu_blocks_override"):
        with pytest.raises(CliFlagsShapeError, match="independently owned"):
            launch(key, 1024)
        with pytest.raises(ValueError, match="unbound Trial resource policy"):
            launch(extra_flag="--" + key.replace("_", "-") + " 1024")
        with pytest.raises(ValueError, match="unbound Trial resource policy"):
            launch(extra_flag=f"--{key}=1024")

    ordinary = launch("compilation_config", dict(level=3))
    assert ordinary and launch("compilation_config", dict(backend="inductor", cudagraph_capture_sizes=[1, 4])) == ordinary
    assert launch("speculative_config", dict(method="mtp", num_speculative_tokens=3,
                                             draft=dict(tensor_parallel_size=1))) == ordinary
    for key, extension in [
        ("compilation_config", dict(backend="example.CustomBackend")),
        ("compilation_config", dict(inductor_compile_config=dict(backend="example.CustomBackend"))),
        ("compilation_config", dict(level={"extension": "unknown"})),
        ("speculative_config", dict(method="mtp", draft=dict(worker="example.Worker"))),
        ("speculative_config", dict(method="external")),
        ("default_chat_template_kwargs", dict(extra=[dict(backend="example.CustomBackend")])),
    ]:
        assert launch(key, extension) is None
        with pytest.raises(CliFlagsShapeError, match="reserved runtime cache"):
            launch(key, dict(extension, nested=[{"cache-dir": "/other"}]))
