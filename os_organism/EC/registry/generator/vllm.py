"""
vLLM emitter — one canonical row -> one Agent Spec + one start script.

The argv form is the one BL-052 actually froze, recovered from the surviving
freeze container (`bl052_freeze_containers.docker_inspect.json`):

    vllm serve <model> --host 0.0.0.0 --port <p> --served-model-name <s>
      --dtype <d> --gpu-memory-utilization <f> --max-model-len <n>
      --kv-cache-dtype <k> --tool-call-parser <t> --reasoning-parser <r>

Nothing here is copied from the legacy `*_start.sh` generation: those pin
26.03/rc11 images and 32K defaults that BL-052 superseded, and the manifest's
own rule is that legacy scripts are not authority.

One fact, one source:
  `--trust-remote-code` and `--enable-auto-tool-choice` are NOT hardcoded
  even though they appear in every evidenced launch. They are evidenced
  launch facts and live in `cli_flags.runtime`; emitting them twice — once
  from a template and once from the row — would be two spellings of one
  fact, and the two would eventually disagree.
"""
from __future__ import annotations

from shlex import quote
from typing import Any, Optional

from os_organism.EC.registry.generator.core import (
    GeneratedFile,
    GenerationError,
    register_emitter,
)
from os_organism.EC.registry.generator.scripts import (
    container_block,
    docker_frame,
    run_manifest_block,
    runtime_flags,
    script_header,
    secrets_source_lines,
    stop_script,
)
from os_organism.EC.registry.launch_schema import (
    CliFlagsShapeError,
    chat_template_violations,
    composition_for_row,
    profile_revision,
)
from os_organism.EC.registry.spec_generator import _derive_filename, _spec_to_yaml

# Canonical quantization token -> the value vLLM's --quantization expects.
# None means the scheme is self-describing in the checkpoint and NO flag is
# emitted. This is a lookup, not a transformation: `modelopt_nvfp4` projects
# to `modelopt` while `modelopt_fp4` projects to itself (WO-2-C M4, evidenced
# per profile), so no rule derives one from the other.
QUANTIZATION_FLAG: dict[str, Optional[str]] = {
    "modelopt_fp4": "modelopt_fp4",
    "modelopt_nvfp4": "modelopt",
    "mxfp4": None,
    "fp8_checkpoint": None,
    # Self-describing too: the checkpoint's config.json carries a
    # compressed-tensors quantization_config and vLLM resolves it itself
    # (`quantization=compressed-tensors` in the engine's own config line).
    # Passing a --quantization is not merely redundant but fatal: a start with
    # `--quantization modelopt` exited 1 on "Quantization method specified in
    # the model config (compressed-tensors) does not match" (BL-134 CR2,
    # four NVFP4 compressed-tensors builds on the Spark).
    "compressed_tensors_nvfp4": None,
    # BL-158 WO-7-B (DP59): ModelOpt MIXED_PRECISION -- the checkpoint's
    # hf_quant_config.json carries it and vLLM resolves `modelopt_mixed` itself;
    # the BL-158 Qwen3.8 nvidia launches (Build Card §6.1.1) pass no --quantization.
    "modelopt_mixed": None,
}

# Operator range for the sole overridable. No canonical column carries the
# lower bound or the step, so both are stated here as emitter constants
# rather than being invented per profile. Values are the unanimous precedent
# of the four hand-written vLLM Agent Specs (base_range.min 0.5, step 0.05);
# the ceiling is NOT a constant — it is the row's kv_cache_budget_ui_max.
KV_BUDGET_MIN = 0.5
KV_BUDGET_STEP = 0.05

# The Spec schema the Device Agent's loader and resolver expect.
SPEC_SCHEMA_VERSION = "1.1"

# The family's one stop artefact. Named here and read everywhere, so the
# Spec, the release and the generatability check cannot disagree about what
# the file is called.
STOP_SCRIPT_NAME = "vllm_stop.sh"

# The explicit-absence parser token: evidenced to use no parser, so no flag.
_NO_PARSER = "none"


def start_script_name(row: Any) -> str:
    """The start artefact this emitter produces for ``row``.

    ONE derivation, read by the Spec's `exec_template.script_name`, by the
    emitted file's own path, by its header, and by the generatability check
    that compares the Registry's `start_script` column against it. The Device
    Agent resolves a start by this name and the Router refuses a start when
    the column disagrees with it, so a second spelling anywhere would be a
    profile that deploys and then cannot be launched.
    """
    return f"{row.container_name}_start.sh"


def _runtime_flags(row: Any) -> list[str]:
    """vLLM spells its flags with hyphens; see scripts.runtime_flags."""
    try:
        return runtime_flags(row, kebab_case=True)
    except ValueError as error:
        raise GenerationError(str(error)) from None


def _composition(row: Any) -> dict | None:
    try:
        return composition_for_row(row)
    except CliFlagsShapeError as error:
        raise GenerationError(str(error)) from None


def _composed_fixed_args(row: Any, composition: dict) -> list[str]:
    invocation = composition["invocation"]
    args = [] if invocation["mode"] == "image_entrypoint" else ["vllm", "serve"]
    args.append(quote(invocation["serve_locator"] or row.model_id))
    args.extend(["--host 127.0.0.1", f"--port {int(row.port)}", f"--dtype {quote(row.dtype)}"])
    for flag, value in (
        ("served-model-name", row.served_model_name),
        ("revision", row.model_revision if invocation["revision_flag"] == "include" else None),
        ("tool-call-parser", row.tool_parser),
        ("reasoning-parser", row.reasoning_parser),
        ("chat-template", row.chat_template),
    ):
        if value and value != _NO_PARSER:
            args.append(f"--{flag} {quote(value)}")
    return [*args, *_runtime_flags(row)]


def _composed_preview(row: Any, composition: dict) -> str:
    """Render the planned command with a hard refusal at the script entry."""
    fixed = _composed_fixed_args(row, composition)
    serve = [
        *fixed, '--gpu-memory-utilization "$KV_CACHE_BUDGET"',
        '--max-model-len "$MAX_CONTEXT"', '--kv-cache-dtype "$KV_CACHE_DTYPE"',
    ]
    lines = [
        "#!/usr/bin/env bash",
        f"# profile_revision: {profile_revision(row)}",
        "echo 'COMPOSED_LAUNCH_NOT_ADMITTED: protected assets and Agent admission required' >&2",
        "exit 78",
        "# Planned command for inspection only.",
        f"CONTAINER_NAME={quote(row.container_name)}",
        f"PROFILE_ID={quote(row.runtime_profile_id)}",
        f"PROFILE_REVISION={quote(profile_revision(row))}",
        'KV_CACHE_BUDGET="${1:?kv_cache_budget is required}"',
        'MAX_CONTEXT="${2:?max_context is required}"',
        'KV_CACHE_DTYPE="${3:?kv_cache_dtype is required}"',
    ]
    memory = composition["resource_policy"]["memory"]
    if memory is not None:
        lines.append("# Memory cap must be supplied by verified Device admission.")
    lines.append("docker run " + chr(92))
    lines.extend(docker_frame(container_block(row), forward_family_secrets=False))
    if memory is not None:
        lines.extend(
            f'  --{option} "$ADMITTED_MEMORY_BYTES" ' + chr(92)
            for option in ("memory", "memory-swap")
        )
    lines.append(f"  {quote(row.container_image)} " + chr(92))
    lines.append("  " + (" " + chr(92) + "\n    ").join(serve))
    return "\n".join([*lines, ""])


def _fixed_flags(row: Any) -> list[str]:
    """The non-argv serve flags, as a human-readable Spec record.

    Documentation only — the resolver builds argv solely from
    `exec_template.argv` and never reads this. It is emitted from the same
    row fields the script uses, so it cannot drift from what actually runs.
    """
    flags = [
        "--host=0.0.0.0",
        f"--port={row.port}",
        f"--dtype={row.dtype}",
    ]
    if row.served_model_name:
        flags.append(f"--served-model-name={row.served_model_name}")
    if row.model_revision:
        flags.append(f"--revision={row.model_revision}")
    quant = QUANTIZATION_FLAG.get(row.quantization) if row.quantization else None
    if quant:
        flags.append(f"--quantization={quant}")
    if row.tool_parser and row.tool_parser != _NO_PARSER:
        flags.append(f"--tool-call-parser={row.tool_parser}")
    if row.reasoning_parser and row.reasoning_parser != _NO_PARSER:
        flags.append(f"--reasoning-parser={row.reasoning_parser}")
    if row.chat_template:
        flags.append(f"--chat-template={row.chat_template}")
    flags.extend(_runtime_flags(row))
    return flags


def build_spec(row: Any) -> dict[str, Any]:
    """The Agent Spec dict for one row (field order is the emitted order)."""
    if row.quantization and row.quantization not in QUANTIZATION_FLAG:
        raise GenerationError(
            f"quantization '{row.quantization}' has no evidenced vLLM flag "
            f"projection; known: {sorted(QUANTIZATION_FLAG)}"
        )
    # An in-image template of a digest-pinned image, or nothing: the same
    # rule intake applies, so a row written past intake (e.g. by the manifest
    # ingest) cannot reach a command line with a host or relative path.
    refused = chat_template_violations(row)
    if refused:
        raise GenerationError("; ".join(str(item) for item in refused))
    composition = _composition(row)
    metadata = {"profile_revision": profile_revision(row)}
    if composition is not None:
        metadata.update(composition=composition, activation="refused_pending_device_admission")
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
            "kv_cache_dtype": row.kv_cache_dtype,
            "fixed_flags": _fixed_flags(row) if composition is None else _composed_fixed_args(row, composition),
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
            "argv": ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"],
        },
        "metadata": metadata,
    }


def build_start_script(row: Any) -> str:
    """The start script for one row. Positional argv: $1 $2 $3."""
    composition = _composition(row)
    if composition is not None:
        return _composed_preview(row, composition)
    container = container_block(row)
    revision = profile_revision(row)

    serve = [
        f'vllm serve "{row.model_id}"',
        "--host 0.0.0.0",
        f"--port {row.port}",
    ]
    if row.served_model_name:
        serve.append(f'--served-model-name "{row.served_model_name}"')
    if row.model_revision:
        serve.append(f"--revision {row.model_revision}")
    serve.append(f'--dtype "{row.dtype}"')
    quant = QUANTIZATION_FLAG.get(row.quantization) if row.quantization else None
    if quant:
        serve.append(f"--quantization {quant}")
    serve.extend([
        '--gpu-memory-utilization "$KV_CACHE_BUDGET"',
        '--max-model-len "$MAX_CONTEXT"',
        '--kv-cache-dtype "$KV_CACHE_DTYPE"',
    ])
    if row.tool_parser and row.tool_parser != _NO_PARSER:
        serve.append(f"--tool-call-parser {row.tool_parser}")
    if row.reasoning_parser and row.reasoning_parser != _NO_PARSER:
        serve.append(f"--reasoning-parser {row.reasoning_parser}")
    # BL-157 AP-4-pre (F152-11): a file inside the pinned image; the path is
    # one shell word by construction (`CHAT_TEMPLATE_PATH`).
    if row.chat_template:
        serve.append(f"--chat-template {row.chat_template}")
    serve.extend(_runtime_flags(row))

    lines: list[str] = []
    lines.append(script_header(
        title=start_script_name(row),
        summary=f"vLLM bring-up for {row.runtime_profile_id}",
        profile_id=row.runtime_profile_id,
        revision=revision,
        usage=(
            f"./{start_script_name(row)} "
            "<kv_cache_budget> <max_context> <kv_cache_dtype>"
        ),
    ))
    lines.append("")
    lines.extend(secrets_source_lines())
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
    lines.append('KV_CACHE_DTYPE="${3:?kv_cache_dtype argv is required}"')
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
        row, revision, runtime="vllm",
        third_param="kv_cache_dtype", third_quoted=True,
    ))
    lines.append("")
    lines.append("docker run \\")
    lines.extend(docker_frame(container))
    lines.append('  "$IMAGE" \\')
    lines.append("  " + " \\\n    ".join(serve))
    lines.append("")
    lines.append('echo "Started $CONTAINER_NAME"')
    lines.append(f'echo "Health: curl http://127.0.0.1:{row.port}/v1/models"')
    lines.append("")
    return "\n".join(lines)


class VllmEmitter:
    """Emitter for ``runtime == 'vllm'``."""

    runtime = "vllm"

    # A NULL in any of these refuses the profile. Each is a value the
    # generated artefacts cannot be correct without: the Spec's default and
    # ceiling, the context ceiling, the container identity and image, the
    # port the Agent health-checks, and the three facts that decide which
    # flags the serve line carries. Deliberately NOT required:
    # `quantization` and `model_revision` (their flags are simply omitted
    # when NULL) and `runtime_version` (Spec metadata, not a launch input).
    required_fields = (
        "kv_cache_budget_default",
        "context_ui_max",
        "kv_cache_budget_ui_max",
        "container_name",
        "container_image",
        "port",
        "dtype",
        "kv_cache_dtype",
        "tool_parser",
        "reasoning_parser",
    )

    def emit(self, row: Any) -> list[GeneratedFile]:
        spec = build_spec(row)
        return [
            GeneratedFile(
                path=_derive_filename(row.runtime_profile_id),
                content=_spec_to_yaml(spec, row.runtime_profile_id),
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
            content=stop_script("vllm"),
            executable=True,
        )]

    def lifecycle_scripts(self, row: Any) -> dict[str, str]:
        """The two columns that must name what `emit` and `family_files`
        write. Same expressions, not copies of them."""
        return {
            "start_script": start_script_name(row),
            "stop_script": STOP_SCRIPT_NAME,
        }


register_emitter(VllmEmitter())
