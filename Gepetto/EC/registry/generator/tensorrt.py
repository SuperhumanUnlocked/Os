# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry TensorRT-LLM Emitter"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/generator/tensorrt.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "TensorRT-LLM emitter: Agent Spec, start script and derived LlmArgs config from a canonical Registry row."
# DocID: "c9d0e1f2a3b4567890123456789cdef7"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml"]
# ---
"""
TensorRT-LLM emitter — one canonical row -> Spec + start script + config.

The evidenced launches (WO-2-C, `bl052_freeze_containers.docker_inspect.json`)
used TWO shapes for the same family: `trt-gptoss120b` put every LlmArgs value
on argv, `trt-qwen30b-moe-fp4` put four of them in a mounted `--config` YAML
and pinned the revision under a different flag name. Reproducing both shapes
would mean the generator has two answers for one question.

Ruling D7 R8-R12 collapses that to ONE mechanism, and this emitter implements
it:

  * every profile gets a derived `<container_name>.llmargs.yaml` and a
    `--config` pointing at it;
  * `--revision` is the canonical revision flag (`--hf_revision` was the
    other evidenced spelling of the same fact and is not emitted);
  * quantization is never projected — TensorRT-LLM reads it from the
    checkpoint, evidenced by its absence from both frozen argv;
  * parsers use `--tool_parser` / `--reasoning_parser` (underscores, unlike
    vLLM), `runtime_native_harmony` emits nothing at all, and the explicit
    absence token `none` omits the flag.

Argv vs config — the split is not stylistic:
  The three positionals are the Agent's runtime-overridable surface
  (`exec_template.argv`), so `free_gpu_memory_fraction`, `max_seq_len` and
  `max_batch_size` MUST stay on the command line where `$1 $2 $3` can reach
  them. Everything else the row carries goes in the config file. No fact is
  written in both places — a test asserts the two sets are disjoint, because
  a value present twice is a value that will eventually disagree with itself.
"""
from __future__ import annotations

import json
from typing import Any

import yaml

from Gepetto.EC.registry.generator.core import (
    GeneratedFile,
    register_emitter,
    resolve_field,
)
from Gepetto.EC.registry.generator.scripts import (
    SECRETS_ENV_PATH,
    container_block,
    docker_frame,
    run_manifest_block,
    script_header,
    stop_script,
)
from Gepetto.EC.registry.launch_schema import profile_revision
from Gepetto.EC.registry.spec_generator import _derive_filename, _spec_to_yaml

# Where the generated config is mounted inside the container. A fixed path:
# the host-side name is the release's business, the container-side name is
# the launch contract, and pinning it keeps the two from having to agree on
# anything but the mount.
CONFIG_MOUNT_DIR = "/gepetto/profiles"

# cli_flags.runtime keys this family projects onto the COMMAND LINE, so they
# must not also be written into the config.
#   max_batch_size    -> positional $3 (the Agent's overridable surface)
#   trust_remote_code -> bare flag, evidenced on both frozen TRT launches
_ARGV_RUNTIME_KEYS = frozenset({"max_batch_size", "trust_remote_code"})

# Facts the row carries that are NOT launch arguments in either evidenced
# shape. `model_native_max_position_embeddings` is a property OF THE MODEL
# (manifest L253) that WO-2-B2 filed under cli_flags.runtime; it appears in
# neither frozen argv nor the evidenced config carried_keys. Writing it into
# the config would hand trtllm-serve a key it does not define, so it is
# projected nowhere and reported instead of being guessed onto a side.
_NOT_A_LAUNCH_ARG = frozenset({"model_native_max_position_embeddings"})

# Operator range for the sole overridable. As on vLLM, no canonical column
# carries a lower bound or a step. The evidenced TRT budgets are 0.90 and
# 0.80, so 0.5 stays a safe floor; the ceiling is the row's
# kv_cache_budget_ui_max, never a constant.
KV_BUDGET_MIN = 0.5
KV_BUDGET_STEP = 0.05

SPEC_SCHEMA_VERSION = "1.1"

# The family's one stop artefact. Named here and read everywhere, so the
# Spec, the release and the generatability check cannot disagree about what
# the file is called.
STOP_SCRIPT_NAME = "trt_stop.sh"


def start_script_name(row: Any) -> str:
    """The start artefact this emitter produces for ``row``.

    ONE derivation, read by the Spec's `exec_template.script_name`, by the
    emitted file's own path, by its header, and by the generatability check
    that compares the Registry's `start_script` column against it. The Device
    Agent resolves a start by this name and the Router refuses a start when
    the column disagrees with it, so a second spelling anywhere would be a
    profile that deploys and then cannot be launched (F152-14).
    """
    return f"{row.container_name}_start.sh"


# Evidenced 'uses no parser' tokens. `none` is the explicit-absence token;
# `runtime_native_harmony` is GPT-OSS's runtime-native path, for which the
# manifest is explicit that no external parser flag may be invented (L231)
# and whose frozen argv carries no parser flag at all.
_NO_FLAG_PARSERS = frozenset({"none", "runtime_native_harmony"})


def _batch_size(row: Any) -> Any:
    return resolve_field(row, "cli_flags.runtime.max_batch_size")


def _config_values(row: Any) -> dict[str, Any]:
    """The LlmArgs facts that belong in the config file, not on argv."""
    flags = json.loads(row.cli_flags or "{}").get("runtime", {})
    return {
        name: value
        for name, value in flags.items()
        if name not in _ARGV_RUNTIME_KEYS and name not in _NOT_A_LAUNCH_ARG
    }


def build_config(row: Any) -> str:
    """The derived `<container_name>.llmargs.yaml`.

    Sorted keys, no timestamp: the same row must render the same bytes, or
    the release stops being reproducible and `profile_revision` stops being
    a claim anyone can check.
    """
    values = _config_values(row)
    header = (
        f"# LlmArgs config: {row.container_name}\n"
        f"# GENERATED by Gepetto.EC.registry.generator — do not edit by hand.\n"
        f"# profile_id:       {row.runtime_profile_id}\n"
        f"# profile_revision: {profile_revision(row)}\n"
        "# Carries only facts NOT on the start script's command line;\n"
        "# free_gpu_memory_fraction, max_seq_len and max_batch_size stay on\n"
        "# argv because they are the Agent's runtime-overridable surface.\n"
        "\n"
    )
    body = yaml.dump(
        values or {}, default_flow_style=False, sort_keys=True,
        allow_unicode=True, width=120,
    )
    return header + body


def _fixed_flags(row: Any) -> list[str]:
    """The non-argv serve flags, as a human-readable Spec record.

    Documentation only — the resolver builds argv solely from
    `exec_template.argv`. Emitted from the same row fields the script uses,
    so it cannot drift from what actually runs.
    """
    flags = ["--host=0.0.0.0", f"--port={row.port}"]
    if row.model_revision:
        flags.append(f"--revision={row.model_revision}")
    if row.tool_parser and row.tool_parser not in _NO_FLAG_PARSERS:
        flags.append(f"--tool_parser={row.tool_parser}")
    if row.reasoning_parser and row.reasoning_parser not in _NO_FLAG_PARSERS:
        flags.append(f"--reasoning_parser={row.reasoning_parser}")
    if resolve_field(row, "cli_flags.runtime.trust_remote_code"):
        flags.append("--trust_remote_code")
    flags.append(f"--config={CONFIG_MOUNT_DIR}/{row.container_name}.llmargs.yaml")
    # Config-borne facts are not listed here: they are not serve flags.
    return flags


def build_spec(row: Any) -> dict[str, Any]:
    """The Agent Spec dict for one row (field order is the emitted order)."""
    return {
        "schema_version": SPEC_SCHEMA_VERSION,
        "profile": {
            "id": row.runtime_profile_id,
            "aliases": [row.runtime_profile_id],
            "runtime": row.runtime,
            "runtime_version": row.runtime_version,
            "model": row.model_id,
            "image": row.container_image,
            "port": row.port,
        },
        "defaults": {"kv_cache_budget": row.kv_cache_budget_default},
        "qualified": {
            "max_context": row.context_ui_max,
            "container_name": row.container_name,
            "dtype": row.dtype,
            "quantization": row.quantization,
            "parser": row.tool_parser,
            # Non-vLLM specs carry batch_size where vLLM carries
            # kv_cache_dtype (spec_loader L208-210).
            "batch_size": _batch_size(row),
            "fixed_flags": _fixed_flags(row),
        },
        "overridables": ["kv_cache_budget"],
        "constraints": {
            "kv_cache_budget": {
                "type": "numeric",
                "base_range": {
                    "min": KV_BUDGET_MIN,
                    "max": row.kv_cache_budget_ui_max,
                },
                "step": KV_BUDGET_STEP,
            },
        },
        "exec_template": {
            "script_name": start_script_name(row),
            "argv": ["{kv_cache_budget}", "{max_context}", "{batch_size}"],
        },
        "metadata": {"profile_revision": profile_revision(row)},
    }


def build_start_script(row: Any) -> str:
    """The start script for one row. Positional argv: $1 $2 $3."""
    container = container_block(row)
    revision = profile_revision(row)
    config_name = f"{row.container_name}.llmargs.yaml"

    serve = [
        f'trtllm-serve serve "{row.model_id}"',
        "--host 0.0.0.0",
        f"--port {row.port}",
    ]
    if row.model_revision:
        # Canonical revision flag (D7 R10). `--hf_revision` was the other
        # evidenced spelling of this same fact and is deliberately not used.
        serve.append(f"--revision {row.model_revision}")
    serve.extend([
        '--free_gpu_memory_fraction "$KV_CACHE_BUDGET"',
        '--max_seq_len "$MAX_CONTEXT"',
        '--max_batch_size "$BATCH_SIZE"',
    ])
    if row.tool_parser and row.tool_parser not in _NO_FLAG_PARSERS:
        serve.append(f"--tool_parser {row.tool_parser}")
    if row.reasoning_parser and row.reasoning_parser not in _NO_FLAG_PARSERS:
        serve.append(f"--reasoning_parser {row.reasoning_parser}")
    if resolve_field(row, "cli_flags.runtime.trust_remote_code"):
        serve.append("--trust_remote_code")
    # Everything else the row carries goes in the config file and is
    # DELIBERATELY not repeated here — see build_config. A value on both
    # sides is a value that will eventually disagree with itself.
    serve.append(f'--config "{CONFIG_MOUNT_DIR}/{config_name}"')

    lines: list[str] = []
    lines.append(script_header(
        title=start_script_name(row),
        summary=f"TensorRT-LLM bring-up for {row.runtime_profile_id}",
        profile_id=row.runtime_profile_id,
        revision=revision,
        usage=(
            f"./{start_script_name(row)} "
            "<kv_cache_budget> <max_context> <batch_size>"
        ),
    ))
    lines.append("")
    lines.append("# Secrets are sourced, never inlined: the Registry records")
    lines.append("# environment variable NAMES and never their values.")
    lines.append("# shellcheck source=/dev/null")
    lines.append(f'[ -f "{SECRETS_ENV_PATH}" ] && . "{SECRETS_ENV_PATH}"')
    lines.append("")
    lines.append("# The derived LlmArgs config ships beside this script.")
    lines.append('RELEASE_DIR="$(cd "$(dirname "$0")" && pwd)"')
    lines.append(f'CONFIG_FILE="$RELEASE_DIR/{config_name}"')
    lines.append('if [ ! -f "$CONFIG_FILE" ]; then')
    lines.append('  echo "CRITICAL: missing LlmArgs config $CONFIG_FILE" >&2')
    lines.append("  exit 1")
    lines.append("fi")
    lines.append("")
    lines.append(f'CONTAINER_NAME="{row.container_name}"')
    lines.append(f'IMAGE="{row.container_image}"')
    lines.append(f'MODEL="{row.model_id}"')
    lines.append(f'PROFILE_ID="{row.runtime_profile_id}"')
    lines.append(f'PROFILE_REVISION="{revision}"')
    lines.append("")
    lines.append("# Qualified launch argv (all three are required).")
    lines.append('KV_CACHE_BUDGET="${1:?kv_cache_budget argv is required}"')
    lines.append('MAX_CONTEXT="${2:?max_context argv is required}"')
    lines.append('BATCH_SIZE="${3:?batch_size argv is required}"')
    lines.append("")
    lines.append('echo "Starting $CONTAINER_NAME ($PROFILE_ID @ $PROFILE_REVISION)"')
    lines.append("")
    lines.append("# Idempotent cleanup, then wait for the name to be free.")
    lines.append('docker rm -f "$CONTAINER_NAME" 2>/dev/null || true')
    lines.append("for _ in 1 2 3 4 5 6 7 8 9 10; do")
    lines.append("  if ! docker ps -a --format '{{.Names}}' "
                 '| grep -qx "$CONTAINER_NAME"; then')
    lines.append("    break")
    lines.append("  fi")
    lines.append("  sleep 0.5")
    lines.append("done")
    lines.append("if docker ps -a --format '{{.Names}}' "
                 '| grep -qx "$CONTAINER_NAME"; then')
    lines.append('  echo "CRITICAL: container name still present after rm -f" >&2')
    lines.append("  exit 1")
    lines.append("fi")
    lines.append("")
    lines.append("set -e")
    lines.append("")
    lines.extend(run_manifest_block(
        row, revision, runtime="tensorrt",
        third_param="batch_size", third_quoted=False,
    ))
    lines.append("")
    lines.append("docker run \\")
    lines.extend(docker_frame(container))
    lines.append(
        f'  --volume "$CONFIG_FILE:{CONFIG_MOUNT_DIR}/{config_name}:ro" \\'
    )
    lines.append('  "$IMAGE" \\')
    lines.append("  " + " \\\n    ".join(serve))
    lines.append("")
    lines.append('echo "Started $CONTAINER_NAME"')
    lines.append(f'echo "Health: curl http://127.0.0.1:{row.port}/health_generate"')
    lines.append("")
    return "\n".join(lines)


class TensorrtEmitter:
    """Emitter for ``runtime == 'tensorrt'``."""

    runtime = "tensorrt"

    # A NULL in any of these refuses the profile. `max_batch_size` is a
    # nested fact — it is the Spec's `qualified.batch_size` and the third
    # positional, so its absence must refuse by name rather than crash the
    # emitter. Deliberately NOT required: `model_revision` (flag omitted),
    # and `dtype` / `kv_cache_dtype`, whose absence means "let LlmArgs
    # default" — writing the literal `auto` the runtime resolved to would
    # record a runtime default as though it were evidence.
    required_fields = (
        "kv_cache_budget_default",
        "context_ui_max",
        "kv_cache_budget_ui_max",
        "container_name",
        "container_image",
        "port",
        "tool_parser",
        "reasoning_parser",
        "cli_flags.runtime.max_batch_size",
    )

    def emit(self, row: Any) -> list[GeneratedFile]:
        spec = build_spec(row)
        return [
            GeneratedFile(
                path=_derive_filename(row.runtime_profile_id),
                content=_spec_to_yaml(spec, row.runtime_profile_id),
            ),
            GeneratedFile(
                path=f"{row.container_name}.llmargs.yaml",
                content=build_config(row),
            ),
            GeneratedFile(
                path=start_script_name(row),
                content=build_start_script(row),
                executable=True,
            ),
        ]

    def family_files(self) -> list[GeneratedFile]:
        return [GeneratedFile(
            path=STOP_SCRIPT_NAME,
            content=stop_script("trt"),
            executable=True,
        )]

    def lifecycle_scripts(self, row: Any) -> dict[str, str]:
        """The two columns that must name what `emit` and `family_files`
        write. Same expressions, not copies of them (F152-14)."""
        return {
            "start_script": start_script_name(row),
            "stop_script": STOP_SCRIPT_NAME,
        }

    def notes(self, row: Any) -> list[str]:
        """Report facts projected nowhere rather than dropping them silently."""
        flags = json.loads(row.cli_flags or "{}").get("runtime", {})
        return [
            f"{row.runtime_profile_id}: cli_flags.runtime.{name}={flags[name]!r} "
            "projected NOWHERE — a model property, absent from both evidenced "
            "TRT argv and from the evidenced config carried_keys"
            for name in sorted(flags)
            if name in _NOT_A_LAUNCH_ARG
        ]


register_emitter(TensorrtEmitter())
