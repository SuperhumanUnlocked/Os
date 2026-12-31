"""
Canonical EC launch vocabulary — the single definition of the token sets
that describe how a Model x Runtime profile is launched, plus the
deterministic revision digest over the launch-relevant profile fields.

Why this module exists:
  Before BL-050 AP-2 the same launch fact was spelled three different
  ways — once in the Registry column, once in the hand-written Agent
  Spec, once in the BL-052 evidence manifest. Each spelling was defined
  at its point of use, so nothing could tell a rename from a real
  disagreement. Every token set below is defined exactly once, here, and
  imported by every writer and validator.

Scope boundary:
  Vocabulary and digest only. This module emits nothing — no YAML, no
  scripts, no Registry writes. The emitters are BL-050 AP-2 WO-2-B2 and
  import from here.

NULL vs 'none':
  Throughout the canonical launch columns, SQL NULL means UNRECORDED:
  BL-052 has not persisted authoritative evidence for that field, and it
  must not be inferred from legacy defaults (manifest rule L18). The
  parser columns additionally carry the token ``none``, which is the
  positive statement that the profile is evidenced to use no parser.
  Those are different facts and are deliberately not collapsed.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Iterable, Optional

import yaml

from os_organism.config.yaml_strict import strict_safe_load

# ======================================================================
# Reading a launch fact off a candidate row
# ======================================================================


def resolve_field(row: Any, name: str) -> Any:
    """Read a launch fact from ``row`` by its declared name.

    ``port`` is a column; ``cli_flags.runtime.max_batch_size`` is a fact
    living inside one. Both are things a launch is parameterised by, so both
    have to be expressible as a name — otherwise a nested fact could only be
    reached by the code that happens to know the JSON layout, and every such
    reader would spell the traversal for itself.

    This is the single definition. It lives here rather than in the generator
    because the name it resolves is this module's vocabulary: the generator
    reads a launch fact, the unit table validates one, and an intake path
    writes one, and all three have to agree on what the name points at.

    ``row`` may be an object with attributes (a ``RuntimeInstance``) or a
    mapping (a candidate row that is not a Registry row yet). An absent name,
    an unparseable JSON column and a path that runs off the end of the
    document all read as ``None`` — UNRECORDED — because at this level they
    are the same fact: the row does not state it. Deciding whether that is
    acceptable belongs to the caller, which is the whole point of keeping the
    reader free of policy.
    """
    head, _, rest = name.partition(".")
    value = row.get(head) if isinstance(row, Mapping) else getattr(row, head, None)
    if not rest:
        return value
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            return None
    for key in rest.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
        if value is None:
            return None
    return value


# ======================================================================
# Parser tokens (one allowlist, both parser columns)
# ======================================================================

# tool_parser and reasoning_parser share one allowlist because a token is
# a parser name, not a slot name: 'qwen3' is the reasoning parser of one
# profile and the tool parser of another (BL-052 manifest L262-263). Two
# lists would have to be kept identical by hand for no gain.
#
# Membership rules:
#   * NULL (absent) is always allowed and means UNRECORDED.
#   * 'none' is the explicit-absence token: evidenced to use no parser.
#   * 'runtime_native_harmony' is retained: GPT-OSS reasoning/tool
#     handling is runtime-native and the manifest is explicit that no
#     external parser flag may be invented for it. It is a real
#     evidenced value, not a placeholder.
#   * Any other non-NULL token is rejected.
#
# Sources: BL-052 frozen launch manifest tool_parser/reasoning_parser
# values (incl. the Llama-4-Scout qualification candidate), plus the
# tokens carried by the retired fc_parser column so no historic operator
# value becomes unspellable.
PARSER_TOKENS: frozenset[str] = frozenset({
    # explicit absence / runtime-native
    "none",
    "runtime_native_harmony",
    # manifest-evidenced
    "openai",
    "openai_gptoss",
    "hermes",
    "llama3_json",
    "llama4_pythonic",
    "qwen3",
    "qwen3_coder",
    "nemotron_v3",
    # retained from the dropped fc_parser allowlist
    "qwen3_xml",
    "mistral",
    "pythonic",
})


class LaunchVocabularyError(ValueError):
    """Named sanitized failure for a token outside a canonical set."""

    def __init__(self, field: str, value: object, allowed: Iterable[str]) -> None:
        super().__init__(
            f"LAUNCH_VOCABULARY_ERROR[{field}]: {value!r} is not canonical; "
            f"allowed: {sorted(allowed)}"
        )


def validate_parser_token(field: str, value: str | None) -> str | None:
    """Return ``value`` unchanged if it is a canonical parser token.

    ``None`` passes through as UNRECORDED. Any other non-member raises.
    No case-folding: a token differing only in case is a different token
    and is rejected, so a spelling drift cannot be silently absorbed.
    """
    if value is None:
        return None
    if value not in PARSER_TOKENS:
        raise LaunchVocabularyError(field, value, PARSER_TOKENS)
    return value


# ======================================================================
# Quantization tokens
# ======================================================================

# The canonical spelling of each quantization scheme. Lowercase snake
# case is the house spelling; the mapping below is what makes that
# choice lossless rather than a rename.
CANONICAL_QUANTIZATIONS: frozenset[str] = frozenset({
    "mxfp4",
    "modelopt_fp4",
    "modelopt_nvfp4",
    "fp8_checkpoint",
    "compressed_tensors_nvfp4",
    # BL-158 WO-7-B (DP59): ModelOpt MIXED_PRECISION (hf_quant_config), as vLLM
    # resolves e.g. nvidia/Qwen3.8-27B-NVFP4; self-describing, informational only.
    "modelopt_mixed",
})

# Explicit, literal ingest mapping from the BL-052 manifest spellings to
# the canonical set. Every key is a token that actually appears in the
# frozen manifest; there is no case-folding and no pattern matching, so
# a manifest token that is not listed here is rejected rather than
# guessed. Adding a scheme is a deliberate edit of this table.
#
# Identity entries are listed explicitly (not synthesised) so that the
# table reads as the complete set of accepted inputs.
QUANTIZATION_INGEST_MAP: dict[str, str] = {
    # manifest model.quantization, six retained + candidate profiles
    "MXFP4": "mxfp4",
    "ModelOpt_NVFP4": "modelopt_nvfp4",
    "modelopt_nvfp4": "modelopt_nvfp4",
    "modelopt_fp4": "modelopt_fp4",
    "FP8_checkpoint": "fp8_checkpoint",
    # Llama-4-Scout qualification candidate (manifest L282)
    "compressed_tensors_NVFP4": "compressed_tensors_nvfp4",
    # BL-158 WO-7-B: the canonical spelling itself (vLLM's `quantization=modelopt_mixed`)
    "modelopt_mixed": "modelopt_mixed",
}


def canonical_quantization(value: str | None) -> str | None:
    """Map a manifest quantization token to its canonical spelling.

    ``None`` passes through as UNRECORDED. An unmapped token raises
    rather than being passed through or case-folded: the legacy Registry
    and Agent-Spec spellings ('FP4', 'NVFP4', 'FP8', 'modelopt', 'nvfp4')
    are ambiguous against this set — 'FP4' alone cannot decide between
    modelopt_fp4 and modelopt_nvfp4 — and resolving them by inference is
    exactly what manifest rule L18 forbids.
    """
    if value is None:
        return None
    try:
        return QUANTIZATION_INGEST_MAP[value]
    except KeyError:
        raise LaunchVocabularyError(
            "quantization", value, QUANTIZATION_INGEST_MAP
        ) from None


# ======================================================================
# Runtime family tokens
# ======================================================================

# The Registry column keeps 'tensorrt'; the manifest says 'tensorrt_llm'.
# The column spelling is load-bearing across the Router, the device
# agents and the Agent Specs, so the manifest spelling is normalised on
# ingest rather than the column being renamed.
RUNTIME_FAMILIES: frozenset[str] = frozenset({
    "vllm", "tensorrt", "ollama", "sglang",
})

RUNTIME_FAMILY_INGEST_MAP: dict[str, str] = {
    "tensorrt_llm": "tensorrt",
}


def canonical_runtime_family(value: str | None) -> str | None:
    """Normalise a manifest runtime family to the Registry spelling.

    ``None`` passes through. A value already in ``RUNTIME_FAMILIES`` is
    returned unchanged; a mapped alias is translated; anything else
    raises. No case-folding.
    """
    if value is None:
        return None
    if value in RUNTIME_FAMILIES:
        return value
    mapped = RUNTIME_FAMILY_INGEST_MAP.get(value)
    if mapped is None:
        raise LaunchVocabularyError(
            "runtime",
            value,
            set(RUNTIME_FAMILIES) | set(RUNTIME_FAMILY_INGEST_MAP),
        )
    return mapped


# ======================================================================
# Generator-relevant profile fields + revision digest
# ======================================================================

# The exact set of RuntimeInstance fields that are semantic launch
# input: change one and the generated Agent Spec or start invocation
# changes. Defined once here and consumed by profile_revision() and by
# the WO-2-B2 emitters, so "what the generator reads" has one answer.
#
# Deliberately EXCLUDED, and why:
#   * runtime_status, runtime_status_since, last_updated, registered_at
#       -- lifecycle/state. A profile does not become a different
#          profile because its runtime stopped.
#   * created_via, created_by, created_at -- provenance.
#   * model_display_name, model_family, parameter_count,
#     training_language, strengths, reasoning_depth, notes,
#     work_quality, response_time_avg -- sedcard: how a model is
#     DESCRIBED, not how it is launched.
#
# quantization is INCLUDED. It is stored in the
# sedcard block for historical reasons, but it is not a description: it
# is `qualified.quantization` in the Agent Spec and reaches the command
# line as the vLLM --quantization flag, so two rows differing only in
# quantization generate different artefacts. Classifying it by its
# storage neighbourhood rather than its meaning made a corrected token
# invisible to the revision, which is precisely the case the digest
# exists to catch. Membership follows the field's role, not its column
# block.
#   * max_context_ui_value, max_context_ui_min, kv_cache_budget_ui_value,
#     kv_cache_budget_ui_min, kv_cache_dtype_ui_value -- retired legacy UI
#     columns, DROPPED in migration 012. Listed here as
#     history, for the same reason max_seq_len is: their absence from this
#     set is why they could be dropped without moving a single
#     profile_revision, and the AP-6 tests assert exactly that.
#   * max_seq_len -- superseded as the context source by context_ui_max
#      and DROPPED in migration 011. Listed here
#     as history: this set is why it could be dropped at all -- nothing
#     read it, so nothing digested it, so removing it moves no revision.
#   * chat_template -- REMOVED at BL-050 AP-5 WO-5-B0 M4 while no emitter
#     read it. Since BL-157 AP-4-pre the vLLM emitter projects it
#     (--chat-template), and it is digested again -- but as an OPTIONAL
#     field (OPTIONAL_GENERATOR_RELEVANT_FIELDS below), only when the row
#     states one. A row without a template generates exactly the bytes it
#     generated under v3, so its digest must not move either.
#   * worker_capable, worker_status, default_max_tokens,
#     default_temperature, worker_context_limit, worker_context_ui_value
#       -- Router/worker governance, not launch input. `capabilities` stood
#     here too until migration 013 dropped it (BL-157 AP-5, F157-05); it was
#     never digested, so dropping it moves no profile_revision.
#   * client_id -- provider binding.
#   * endpoint, health_url -- projections of port for the Router; the
#     launch itself is parameterised by port.
#   * warmup_* -- post-launch health probe, not a launch argument.
GENERATOR_RELEVANT_PROFILE_FIELDS: frozenset[str] = frozenset({
    # identity of the thing being launched
    "runtime_profile_id",
    "model_id",
    "model_revision",
    "runtime",
    "device",
    # container + version
    "container_image",
    "container_name",
    "runtime_version",
    "port",
    # lifecycle scripts
    "start_script",
    "stop_script",
    # canonical launch facts
    "dtype",
    # Stored in the sedcard block, but a launch fact: qualified.quantization
    # in the Agent Spec, --quantization on the vLLM command line.
    "quantization",
    "tool_parser",
    "reasoning_parser",
    "served_model_name",
    # context ceilings
    "context_max_technical",
    "context_ui_max",
    # kv-cache budget: two ceilings + the operator default
    "kv_cache_budget_max_technical",
    "kv_cache_budget_ui_max",
    "kv_cache_budget_default",
    "kv_cache_dtype",
    "kv_cache_dtype_allowed",
    # runtime extras that reach the command line
    "cli_flags",
    "quirks",
})

# Bumped when GENERATOR_RELEVANT_PROFILE_FIELDS changes shape. It is part
# of the digested document, so widening the field set invalidates every
# previously computed revision instead of silently returning the same
# digest for a now-different contract. Narrowing it invalidates them too,
# and must: v2 and v3 read the same row differently, so they are not
# allowed to agree on a digest.
#   v2 -> v3: chat_template removed.
REVISION_SCHEMA_TAG = "bl050.ap2.v3"

# Generator-relevant facts that are digested ONLY WHEN STATED (BL-157
# AP-4-pre, F152-11 opened for its first qualified consumer). The revision
# answers "would the generated artefacts differ?": a NULL here emits no flag,
# so a row without the fact generates the same bytes as before and keeps its
# v3 digest; a stated value emits a flag and moves the digest. That is why
# the schema tag does not move -- no row's v3 document changes meaning.
# Kept out of GENERATOR_RELEVANT_PROFILE_FIELDS on purpose: that set also
# drives the manifest ingest's resolution worklist and FIELD_UNITS, where a
# NULL template is not a gap -- it is the stock template.
OPTIONAL_GENERATOR_RELEVANT_FIELDS: frozenset[str] = frozenset({"chat_template"})


def profile_revision(instance: Any) -> str:
    """Deterministic digest over exactly the generator-relevant fields.

    Two instances that agree on every field in
    ``GENERATOR_RELEVANT_PROFILE_FIELDS`` produce the same digest;
    changing any one of them produces a different digest. Fields outside
    that set — lifecycle, provenance, descriptive sedcard, legacy UI —
    do not move it, which is the point: the revision answers "would the
    generated artefacts differ?", not "was the row touched?". Membership
    follows a field's role, not the column block it is stored in: that is
    why quantization, a sedcard-stored column that reaches the command
    line, counts and model_display_name does not.

    Serialization is canonical JSON (sorted keys, no insignificant
    whitespace, ASCII-escaped) so the digest is stable across processes
    and platforms. No ``default=`` coercion: an unexpected value type
    raises here rather than being stringified into a digest that quietly
    conflates 1 and "1".
    """
    payload = {
        name: getattr(instance, name)
        for name in GENERATOR_RELEVANT_PROFILE_FIELDS
    }
    payload.update({
        name: getattr(instance, name)
        for name in OPTIONAL_GENERATOR_RELEVANT_FIELDS
        if getattr(instance, name, None) is not None
    })
    document = {"schema": REVISION_SCHEMA_TAG, "fields": payload}
    encoded = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# ======================================================================
# cli_flags shape
# ======================================================================

# cli_flags carries two structurally different kinds of launch fact, and
# flattening them into one namespace lost that distinction (WO-2-B2 wrote
# `mounts.external_tiktoken_cache` beside `max_batch_size` as if they were
# the same kind of thing). They are not:
#
#   runtime   -- tokens that reach the serve command line. Manifest key
#                names verbatim, so a flag reads back as the fact it came
#                from.
#   container -- how the container is built around that command: which
#                paths are bound in, which environment variables are set.
#                Mechanical launch configuration, never CLI flags.
#
# The container namespace carries environment facts in two shapes, and the
# split is about SECRECY, not convenience:
#
#   env_names -- a NAME whose value the Registry must never hold. Projected
#                as a bare `--env NAME`, so docker forwards whatever the
#                device's environment already holds. This is how a
#                credential reaches a container without being recorded.
#   env       -- a NAME=VALUE pair whose value is not a secret and IS the
#                launch fact (`TIKTOKEN_RS_CACHE_DIR=/tiktoken-cache`
#                points at a bind mount; it is anatomy, not a credential).
#                Projected as `--env NAME=value`.
#
# A name may appear in exactly one of them. Both projections at once would
# emit `--env NAME` and `--env NAME=value` for the same variable, and which
# one docker keeps is an ordering accident, not a decision.
#
# Empty namespaces are omitted; a profile with neither is `{}`.
CLI_FLAGS_NAMESPACES: frozenset[str] = frozenset({"runtime", "container", "composition"})
CLI_FLAGS_CONTAINER_KEYS: frozenset[str] = frozenset({"env", "env_names", "mounts"})

# Environment variable names whose VALUE would be a secret. Only names are
# ever recorded, but a name alone is enough to point at a credential, and
# recording one invites the next change to record its value beside it.
#
# Matching is SEGMENT-wise, not substring: the name
# is split on underscores and a segment must EQUAL a marker. A substring test
# rejected `TIKTOKEN_RS_CACHE_DIR` — a real, non-secret launch fact — because
# "TIKTOKEN" contains "TOKEN". Segments keep `HF_TOKEN`, `MY_API_KEY` and
# `DB_PASS` rejected while letting a word that merely spells a marker inside
# it through.
SECRET_NAME_MARKERS: frozenset[str] = frozenset({
    "TOKEN", "SECRET", "KEY", "PASSWORD", "PASS", "CREDENTIAL",
})


class CliFlagsShapeError(ValueError):
    """Named sanitized failure for a cli_flags payload of the wrong shape."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"CLI_FLAGS_SHAPE_ERROR: {reason}")


def is_secret_name(name: str) -> bool:
    """True when an environment variable name names a credential.

    Segment-wise: ``HF_TOKEN`` -> {HF, TOKEN} is rejected;
    ``TIKTOKEN_RS_CACHE_DIR`` -> {TIKTOKEN, RS, CACHE, DIR} is not, because no
    segment equals a marker. Case-insensitive.
    """
    segments = {segment for segment in name.upper().split("_") if segment}
    return bool(segments & SECRET_NAME_MARKERS)


def load_launch_yaml(text: str) -> Any:
    """Use explicit launch facts. YAML aliases can hide conflicting declarations."""
    if any(isinstance(token, yaml.tokens.AnchorToken | yaml.tokens.AliasToken) for token in yaml.scan(text)):
        raise yaml.YAMLError("anchors and aliases are unsupported in launch files")
    return strict_safe_load(text)


def load_launch_json(value: str) -> Any:
    """Decode launch input without silently overriding duplicate facts."""
    def unique(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise CliFlagsShapeError("duplicate JSON key")
            result[key] = item
        return result

    def reject_constant(_):
        raise CliFlagsShapeError("non-finite JSON number")

    return json.loads(value, object_pairs_hook=unique, parse_constant=reject_constant)


def _closed(value: Any, keys: set[str], field: str) -> None:
    if not isinstance(value, dict) or set(value) != keys:
        raise CliFlagsShapeError(f"{field} requires exactly {sorted(keys)}")


def _absolute_bind_path(path: Any) -> bool:
    return (
        isinstance(path, str) and re.fullmatch(r"/[A-Za-z0-9._+/-]+", path) is not None
        and all(part not in {"", ".", ".."} for part in path[1:].split("/"))
    )


def _resource_policy(policy: Any) -> None:
    _closed(policy, {"version", "memory"}, "resource_policy")
    if type(policy["version"]) is not int or policy["version"] != 1:
        raise CliFlagsShapeError("unsupported resource policy version")
    memory = policy["memory"]
    _closed(memory, {
        "auto_reserve_gib", "auto_kv_target_gib", "fixed_estimate_mib", "min_kv_mib",
        "cgroup_slack_gib", "cgroup_host_reserve_gib", "admission_extra_gib", "watchdog",
        "context_tokens", "max_sequences",
    }, "resource_policy.memory")
    watchdog = memory["watchdog"]
    _closed(watchdog, {
        "poll_seconds", "grace_seconds", "consecutive_samples",
        "available_floor_gib", "free_floor_gib", "free_available_ceiling_gib",
    }, "resource_policy.memory.watchdog")
    for key, number in {**memory, **watchdog}.items():
        if key == "watchdog":
            continue
        limit = 1048576 if key.endswith(("_mib", "_tokens")) else 65536
        minimum = 0 if key == "grace_seconds" else 1
        if type(number) is not int or not minimum <= number <= limit:
            raise CliFlagsShapeError(f"invalid resource_policy.{key} threshold")
    if watchdog["grace_seconds"] != 0:
        raise CliFlagsShapeError("protected composition requires zero grace")
    if not (
        memory["auto_reserve_gib"] == 26
        and 16 <= memory["cgroup_host_reserve_gib"] <= 26
        and memory["admission_extra_gib"] >= 4
        and 1024 * memory["auto_kv_target_gib"] >= memory["min_kv_mib"]
        and watchdog["free_floor_gib"] < watchdog["available_floor_gib"] < watchdog["free_available_ceiling_gib"]
    ):
        raise CliFlagsShapeError("resource thresholds conflict")


# Compare the entire wire word. This excludes duplicate keys, noncanonical
# spellings and Python's equality between booleans and integers.
_ENGRAM_ARGUMENTS = frozenset({
    '{"cpu_offload":false}', '{"cpu_offload":true}',
    '{"checkpoint_mapped":true}', '{"disk_offload":true}',
})


def _legacy_overlay(container, composition):
    """Use validated read-only destinations, independent of local asset names."""
    mounts = container["mounts"]
    assets = composition["assets"]
    overlays = {mounts[a["mount_key"]].split(":")[1] for a in assets if a["kind"] == "overlay"}
    quant = [mounts[a["mount_key"]].split(":")[1] for a in assets if a["kind"] == "ple"]
    root = "/usr/local/lib/python3.12/dist-packages/vllm"
    return overlays == {
        root + "/v1/ple_offload/worker.py",
        root + "/models/qwen3_8_flash_next/nvidia/ple_layer.py",
        root + "/v1/ple_offload/connector.py",
    } and quant == [container["env"].get("VLLM_PLE_QUANT_DIR")]


def _validate_ple_sources(runtime, container, composition):
    selected = "engram_config" in runtime
    for key in runtime:
        normalized = key.lower().replace("-", "_")
        if ("engram" in normalized or normalized.startswith("ple_") or normalized in {
                "host_file_gather", "checkpoint_mapped", "disk_offload", "cpu_offload"}):
            if key != "engram_config" or not composition:
                raise CliFlagsShapeError("PLE requires composed runtime.engram_config")
    for name in [*(container.get("env") or {}), *(container.get("env_names") or [])]:
        upper = name.upper()
        legacy = (name == "VLLM_PLE_CPU_OFFLOAD" and not selected
                  and (container.get("env") or {}).get(name) == "1"
                  and name not in (container.get("env_names") or [])
                  and composition and _legacy_overlay(container, composition))
        if ("ENGRAM" in upper or upper in {"VLLM_CONFIG", "VLLM_CONFIG_FILE"}
                or upper.endswith(("HOST_FILE_GATHER", "CHECKPOINT_MAPPED", "DISK_OFFLOAD",
                                   "PLE_OFFLOAD", "PLE_STORAGE", "PLE_PLACEMENT"))
                or upper.endswith("CPU_OFFLOAD") and not legacy):
            raise CliFlagsShapeError("competing PLE environment selector")


def _validate_composition(value: Any, container: dict, runtime: dict) -> None:
    _closed(value, {"version", "invocation", "assets", "resource_policy"}, "composition")
    if type(value["version"]) is not int or value["version"] != 1:
        raise CliFlagsShapeError("unsupported composition version")
    invocation = value["invocation"]
    _closed(invocation, {"mode", "serve_locator", "revision_flag"}, "composition.invocation")
    mode, locator, revision = (invocation[key] for key in ("mode", "serve_locator", "revision_flag"))
    if mode not in ("image_entrypoint", "explicit_serve"):
        raise CliFlagsShapeError("unsupported invocation mode")
    if locator is None and revision != "include":
        raise CliFlagsShapeError("upstream invocation requires revision applicability")
    if locator is not None and (not _absolute_bind_path(locator) or revision != "omit"):
        raise CliFlagsShapeError("local serve locator requires a safe absolute path and omitted revision flag")
    env = container.get("env") or {}
    names = [*env, *(container.get("env_names") or [])]
    reserved = {"HOME", "TMP", "TEMP", "TMPDIR", "PYTHONPATH", "PYTHONHOME", "LD_PRELOAD",
                "LD_LIBRARY_PATH", "FLASHINFER_WORKSPACE_BASE", "FLASHINFER_JIT_DIR", "TRITON_HOME",
                "TRITON_DUMP_DIR", "TRITON_OVERRIDE_DIR", "TORCH_HOME", "TORCH_EXTENSIONS_DIR",
                "VLLM_CONFIG_ROOT"}
    if (len(set(name.upper() for name in names)) != len(names)
            or any(name.upper() in reserved or "CACHE" in name.upper() and name != "TIKTOKEN_RS_CACHE_DIR"
                   for name in names)
            or any("/os-runtime-cache" in value for value in env.values())):
        raise CliFlagsShapeError("reserved runtime cache environment")
    mounts = container.get("mounts") or {}
    targets = {}
    for key, spec in mounts.items():
        parts = spec.split(":")
        if len(parts) != 3 or parts[2] != "ro" or not all(_absolute_bind_path(x) for x in parts[:2]):
            raise CliFlagsShapeError("composed mounts require safe absolute host and target paths and :ro")
        target = parts[1]
        if target == "/os-runtime-cache" or target.startswith("/os-runtime-cache/"):
            raise CliFlagsShapeError("reserved runtime cache mount")
        if any(target == old or target.startswith(old + "/") or old.startswith(target + "/") for old in targets.values()):
            raise CliFlagsShapeError("composed mount destinations overlap")
        targets[key] = target

    assets = value["assets"]
    if not isinstance(assets, list) or not assets:
        raise CliFlagsShapeError("composition.assets requires mount references")
    seen = set()
    model_target = None
    for asset in assets:
        _closed(asset, {"mount_key", "kind", "manifest_sha256"}, "composition asset")
        key, kind, digest = asset["mount_key"], asset["kind"], asset["manifest_sha256"]
        if not isinstance(key, str) or key not in targets or key in seen:
            raise CliFlagsShapeError("asset mount key is unknown or repeated")
        if kind not in ("model_view", "ple", "overlay", "mtp", "config", "cache"):
            raise CliFlagsShapeError("unknown asset kind")
        if not isinstance(digest, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
            raise CliFlagsShapeError("invalid asset manifest SHA256")
        if kind == "model_view":
            if model_target is not None:
                raise CliFlagsShapeError("multiple model_view mounts")
            model_target = targets[key]
        seen.add(key)
    if model_target != locator or seen != set(mounts):
        raise CliFlagsShapeError("all mounts must be manifest-bound and locator must match model_view")
    if locator is None:
        env = container.get("env") or {}
        redirects = {"HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE",
                     "PYTORCH_TRANSFORMERS_CACHE", "PYTORCH_PRETRAINED_BERT_CACHE"}
        if (not any(asset["kind"] == "cache" and targets[asset["mount_key"]] == env.get("HF_HOME")
                    for asset in assets) or redirects.intersection(env)
                or (redirects | {"HF_HOME"}).intersection(container.get("env_names") or [])):
            raise CliFlagsShapeError("upstream invocation requires an unambiguous HF_HOME cache mount")
    runtime_fields = {
        "distributed_executor_backend", "max_num_seqs", "max_num_batched_tokens",
        "mamba_ssm_cache_dtype", "load_format", "safetensors_load_strategy",
        "enable_chunked_prefill", "speculative_config", "enable_auto_tool_choice",
        "compilation_config", "default_chat_template_kwargs", "generation_config",
        "language_model_only", "engram_config",
    }
    for key, item in runtime.items():
        if key not in runtime_fields:
            raise CliFlagsShapeError("unsupported or independently owned composed runtime flag")
        if item is None or item is False or (type(item) is float and not math.isfinite(item)):
            raise CliFlagsShapeError("unsupported composed runtime flag value")
        if isinstance(item, str) and (not item or item.startswith("--engram") or any(ord(c) < 32 for c in item)):
            raise CliFlagsShapeError("unsupported composed runtime flag string")
        if key == "engram_config":
            if not isinstance(item, str) or item not in _ENGRAM_ARGUMENTS:
                raise CliFlagsShapeError("invalid canonical engram_config selector")
        elif key in {"speculative_config", "compilation_config", "default_chat_template_kwargs"}:
            try:
                structured = load_launch_json(item)
            except (TypeError, ValueError):
                raise CliFlagsShapeError(f"{key} requires a JSON object argument") from None
            normalized = json.dumps(structured, ensure_ascii=False).lower().replace("-", "_")
            if key != "default_chat_template_kwargs" and re.search(
                    r"/os_runtime_cache|cache_?(dir|path|root)|workspace_?(base|dir)|debug_dump_path", normalized):
                raise CliFlagsShapeError("reserved runtime cache argument")
            if not isinstance(structured, dict) or not structured:
                raise CliFlagsShapeError(f"{key} requires a non-empty JSON object argument")
        elif key in {"max_num_seqs", "max_num_batched_tokens"}:
            if type(item) is not int or item < 1:
                raise CliFlagsShapeError(f"{key} requires a positive integer")
        elif key in {"enable_auto_tool_choice", "enable_chunked_prefill", "language_model_only"}:
            if item is not True:
                raise CliFlagsShapeError(f"{key} must be true when stated")
        elif not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_.+-]+", item):
            raise CliFlagsShapeError(f"{key} requires a single token")
    _resource_policy(value["resource_policy"])


def composed_memory_plan(policy: dict, *, total_mib: int, available_mib: int,
                         explicit_gmu_millis: int | None) -> dict:
    """Evaluate the stated plan against supplied facts, without reading the host."""
    _resource_policy(policy)
    memory = policy["memory"]
    if any(type(n) is not int or n <= 0 for n in (total_mib, available_mib)) or available_mib > total_mib:
        raise CliFlagsShapeError("invalid host memory facts")
    fixed = memory["fixed_estimate_mib"]
    auto_ceiling = total_mib - 1024 * memory["auto_reserve_gib"]
    auto_target = fixed + max(memory["min_kv_mib"], 1024 * memory["auto_kv_target_gib"])
    if explicit_gmu_millis is None:
        gmu = 1000 * min(auto_target, auto_ceiling) // total_mib
    else:
        if type(explicit_gmu_millis) is not int or not 0 < explicit_gmu_millis <= 1000:
            raise CliFlagsShapeError("invalid explicit GMU")
        gmu = explicit_gmu_millis
    budget = total_mib * gmu // 1000
    if budget - fixed < memory["min_kv_mib"]:
        raise CliFlagsShapeError("insufficient KV budget")
    cap_gib = budget // 1024 + memory["cgroup_slack_gib"]
    if cap_gib > total_mib // 1024 - memory["cgroup_host_reserve_gib"]:
        raise CliFlagsShapeError("cgroup cap exceeds host ceiling")
    if available_mib < 1024 * (cap_gib + memory["admission_extra_gib"]):
        raise CliFlagsShapeError("insufficient available memory for admission")
    cap = cap_gib * (1 << 30)
    return {
        "gmu_millis": gmu, "estimated_kv_mib": budget - fixed,
        "explicit_reserve_warning": explicit_gmu_millis is not None and budget > auto_ceiling,
        "memory_bytes": cap, "memory_swap_bytes": cap, "watchdog": dict(memory["watchdog"]),
    }


def composition_for_row(row: Any) -> dict | None:
    """Recheck coherence with the whole row before writing or rendering."""
    get = row.get if isinstance(row, Mapping) else lambda key: getattr(row, key, None)
    raw = get("cli_flags")
    if raw is None:
        return None
    flags = parse_cli_flags(raw)
    if "composition" not in flags:
        runtime, container = flags.get("runtime"), flags.get("container")
        _validate_ple_sources(runtime if isinstance(runtime, dict) else {},
                              container if isinstance(container, dict) else {}, None)
        return None
    _validate_flag_namespaces(flags)
    return _bound_composition(get, flags)


def _bound_composition(get, flags: dict) -> dict | None:
    """Check row-level constraints after namespace validation."""
    composition = flags.get("composition")
    if composition is not None:
        if get("runtime") != "vllm":
            raise CliFlagsShapeError("composition is supported only by vLLM")
        image = get("container_image")
        if not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9._:/+-]+@sha256:[0-9a-f]{64}", image):
            raise CliFlagsShapeError("composition requires an immutable repository image")
        revision = get("model_revision")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision):
            raise CliFlagsShapeError("composition requires an immutable upstream revision")
        model = get("model_id")
        if not isinstance(model, str) or not model.strip() or model != model.strip():
            raise CliFlagsShapeError("composition requires a bound upstream model")
        memory = composition["resource_policy"]["memory"]
        if (
            type(get("context_ui_max")) is not int
            or memory["context_tokens"] != get("context_ui_max")
            or memory["max_sequences"] != flags.get("runtime", {}).get("max_num_seqs")
        ):
            raise CliFlagsShapeError("memory policy does not bind the context and sequence limits")
    return composition


def validate_composition_update(current: Any, fields: Mapping[str, Any]) -> None:
    """Require a coherent full replacement or an explicit clear."""
    prior_raw = getattr(current, "cli_flags", None)
    if prior_raw is None:
        return
    next_raw = fields.get("cli_flags", prior_raw)
    try:
        prior = parse_cli_flags(prior_raw)
    except CliFlagsShapeError:
        if next_raw == prior_raw:
            return  # The merged candidate reports the same invalid value.
        raise
    if "composition" not in prior or next_raw is None:
        return  # An explicit null clears the whole column.
    candidate = next_raw
    if next_raw == prior_raw:
        candidate = prior
    elif isinstance(next_raw, str):
        try:
            candidate = parse_cli_flags(next_raw)
        except CliFlagsShapeError:
            return  # The merged candidate reports the invalid replacement.
    if not isinstance(candidate, dict) or "composition" not in candidate:
        raise CliFlagsShapeError("an update must preserve or replace composition, or explicitly clear cli_flags")
    if candidate["composition"] != prior["composition"]:
        return  # The complete replacement is validated by the row validator.
    if candidate.get("container") != prior.get("container") or any(
        key in fields and fields[key] != getattr(current, key, None)
        for key in ("device", "runtime", "runtime_version", "model_id", "model_revision", "container_image")
    ):
        raise CliFlagsShapeError("changed asset or image binding requires a new composition")


def validate_cli_flags(value: str | None) -> str | None:
    """Validate a cli_flags JSON string against the launch namespace contract.

    ``None`` passes through. Anything else must parse to a JSON object whose
    keys are a subset of {runtime, container, composition}; ``container`` may carry only
    ``env_names`` (a list of non-secret names, forwarded value-less),
    ``env`` (a mapping of non-secret NAME -> value, disjoint from
    ``env_names``) and ``mounts`` (a mapping of name -> "host:container[:ro]").
    Returns the value unchanged.

    The shape is enforced rather than merely documented because cli_flags is
    a free-form JSON column: without this, the next writer's flat key would
    be accepted and the namespaces would quietly stop meaning anything.
    """
    if value is None:
        return None
    _validate_flag_namespaces(parse_cli_flags(value))
    return value


def parse_cli_flags(value: str) -> dict:
    """Read a stored launch object with named structural errors."""
    try:
        parsed = load_launch_json(value)
    except CliFlagsShapeError:
        raise
    except (TypeError, ValueError):
        raise CliFlagsShapeError("must be parseable JSON") from None
    if not isinstance(parsed, dict):
        raise CliFlagsShapeError("must be a JSON object")
    return parsed


def _validate_flag_namespaces(parsed: dict) -> None:
    unknown = set(parsed) - CLI_FLAGS_NAMESPACES
    if unknown:
        raise CliFlagsShapeError(
            f"unknown namespace(s) {sorted(unknown)}; allowed: "
            f"{sorted(CLI_FLAGS_NAMESPACES)}"
        )

    runtime = parsed.get("runtime")
    if runtime is not None:
        if not isinstance(runtime, dict):
            raise CliFlagsShapeError("'runtime' must be a JSON object")
        if not runtime:
            raise CliFlagsShapeError("'runtime' must be omitted when empty")
        for key, item in runtime.items():
            if isinstance(item, (dict, list)):
                raise CliFlagsShapeError(
                    f"runtime.{key} must be a scalar; nested structure belongs "
                    "in its own namespace"
                )

    container = parsed.get("container")
    if container is not None:
        if not isinstance(container, dict):
            raise CliFlagsShapeError("'container' must be a JSON object")
        if not container:
            raise CliFlagsShapeError("'container' must be omitted when empty")
        unknown_container = set(container) - CLI_FLAGS_CONTAINER_KEYS
        if unknown_container:
            raise CliFlagsShapeError(
                f"unknown container key(s) {sorted(unknown_container)}; allowed: "
                f"{sorted(CLI_FLAGS_CONTAINER_KEYS)}"
            )
        env_names = container.get("env_names")
        if env_names is not None:
            if not isinstance(env_names, list) or not all(
                isinstance(name, str) for name in env_names
            ):
                raise CliFlagsShapeError("container.env_names must be a list of names")
            secrets = sorted(name for name in env_names if is_secret_name(name))
            if secrets:
                raise CliFlagsShapeError(
                    f"container.env_names names a credential: {secrets}. Only "
                    "non-secret variable names may be recorded."
                )
        env = container.get("env")
        if env is not None:
            if not isinstance(env, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in env.items()
            ):
                raise CliFlagsShapeError("container.env must map NAME -> value, both strings")
            # Stricter than env_names, and deliberately so: this shape holds
            # the VALUE. A secret name here is not a dropped fact, it is a
            # credential in the Registry, so it fails the write rather than
            # being filtered on the way past.
            secrets = sorted(name for name in env if is_secret_name(name))
            if secrets:
                raise CliFlagsShapeError(
                    f"container.env names a credential: {secrets}. A secret's "
                    "name and value are excluded from both env shapes."
                )
            both = sorted(set(env) & set(env_names or []))
            if both:
                raise CliFlagsShapeError(
                    f"container.env and container.env_names both name {both}; a "
                    "variable is forwarded (env_names) or valued (env), never both"
                )
        mounts = container.get("mounts")
        if mounts is not None:
            if not isinstance(mounts, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in mounts.items()
            ):
                raise CliFlagsShapeError(
                    "container.mounts must map name -> 'host:container[:ro]'"
                )
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in [*(env_names or []), *(env or {})]):
            raise CliFlagsShapeError("invalid container environment name")
        if len(set(env_names or [])) != len(env_names or []):
            raise CliFlagsShapeError("repeated container environment name")
    if "composition" in parsed:
        if any(key in parsed and parsed[key] is None for key in ("runtime", "container")):
            raise CliFlagsShapeError("null launch namespaces must be omitted")
        env = (container or {}).get("env") or {}
        if any(ord(character) < 32 for item in env.values() for character in item):
            raise CliFlagsShapeError("control character in composed environment")
        _validate_composition(parsed["composition"], container or {}, runtime or {})
    _validate_ple_sources(runtime or {}, container or {}, parsed.get("composition"))


# ======================================================================
# Launch field units, ranges and ordering
# ======================================================================

# What a launch column's value MEANS, declared beside the column rather
# than inferred at each point of use.
#
# The case this exists for is a unit confusion that reads as a plausible
# number in both directions: `kv_cache_budget_*` are GPU-memory FRACTIONS
# (0.85 -> `--gpu-memory-utilization 0.85`, vllm.py) and `context_*` are
# TOKEN COUNTS (40960 -> `--max-model-len 40960`). Both are "the size of
# the cache" in operator speech and neither column name says which scale
# it is on, so 0.85 written into a context column and 40960 written into
# a budget column are both accepted by SQLite, both survive to the command
# line, and both fail on the device. A declared unit is what lets an
# intake path reject them at the boundary.
#
# Scope: a column is a LAUNCH column exactly when it is generator-relevant
# -- when changing it changes the generated artefacts. That is already
# decided, once, by GENERATOR_RELEVANT_PROFILE_FIELDS, so this table is
# keyed by that set rather than by a second hand-maintained list that
# could disagree with it. Nested launch facts living inside a JSON column
# (`cli_flags.runtime.max_batch_size`) are keyed by the same dotted name
# an emitter's `required_fields` uses, so a required field and its unit
# are always spelled identically.

FIELD_UNIT_NAMES: frozenset[str] = frozenset({
    # numeric
    "fraction",          # dimensionless share of a device resource, 0 < x <= 1
    "tokens",            # a context length, counted in model tokens
    "sequences",         # concurrent sequences (batch width)
    "tcp_port",          # TCP port number
    # textual
    "identifier",        # free-form name/path/tag; no canonical token set
    "vocabulary_token",  # member of a canonical token set declared above
    "json_object",       # a JSON object, stored as a string
    "json_array",        # a JSON array, stored as a string
})


@dataclass(frozen=True)
class FieldUnit:
    """The declared type, unit and admissible range of one launch field."""

    python_type: tuple[type, ...]
    unit: str
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    # True for the fractions: 0 is not a share, it is "no memory at all",
    # which no launch means. `>` rather than `>=` is the difference between
    # a budget column that can hold a launchable value and one that can
    # hold a value the runtime rejects.
    exclusive_minimum: bool = False
    tokens: Optional[frozenset[str]] = None
    note: str = ""

    def __post_init__(self) -> None:
        if self.unit not in FIELD_UNIT_NAMES:
            raise LaunchVocabularyError("unit", self.unit, FIELD_UNIT_NAMES)


_FRACTION = FieldUnit(
    python_type=(int, float), unit="fraction",
    minimum=0.0, maximum=1.0, exclusive_minimum=True,
    note="share of device memory; 0 < x <= 1",
)
_TOKENS = FieldUnit(
    python_type=(int,), unit="tokens", minimum=1,
    note="context length in model tokens; int >= 1",
)
_IDENTIFIER = FieldUnit(python_type=(str,), unit="identifier")
_JSON_OBJECT = FieldUnit(python_type=(str,), unit="json_object")


FIELD_UNITS: dict[str, FieldUnit] = {
    # --- identity of the thing being launched -------------------------
    "runtime_profile_id": _IDENTIFIER,
    "model_id": _IDENTIFIER,
    "model_revision": _IDENTIFIER,
    "runtime": FieldUnit(
        python_type=(str,), unit="vocabulary_token", tokens=RUNTIME_FAMILIES,
    ),
    "device": _IDENTIFIER,
    # --- container + version ------------------------------------------
    "container_image": _IDENTIFIER,
    "container_name": _IDENTIFIER,
    "runtime_version": _IDENTIFIER,
    "port": FieldUnit(
        python_type=(int,), unit="tcp_port", minimum=1, maximum=65535,
    ),
    # --- lifecycle scripts --------------------------------------------
    "start_script": _IDENTIFIER,
    "stop_script": _IDENTIFIER,
    # --- canonical launch facts ---------------------------------------
    "dtype": _IDENTIFIER,
    "quantization": FieldUnit(
        python_type=(str,), unit="vocabulary_token",
        tokens=CANONICAL_QUANTIZATIONS,
        note="canonical spelling only; ingest maps via canonical_quantization",
    ),
    "tool_parser": FieldUnit(
        python_type=(str,), unit="vocabulary_token", tokens=PARSER_TOKENS,
    ),
    "reasoning_parser": FieldUnit(
        python_type=(str,), unit="vocabulary_token", tokens=PARSER_TOKENS,
    ),
    "served_model_name": _IDENTIFIER,
    # --- context ceilings (TOKENS) ------------------------------------
    "context_max_technical": _TOKENS,
    "context_ui_max": _TOKENS,
    # --- kv-cache budget (FRACTIONS) ----------------------------------
    "kv_cache_budget_max_technical": _FRACTION,
    "kv_cache_budget_ui_max": _FRACTION,
    "kv_cache_budget_default": _FRACTION,
    # kv_cache_dtype has no global allowlist: the admissible set is
    # per-row, in kv_cache_dtype_allowed. Declared as an identifier rather
    # than given an invented global token set.
    "kv_cache_dtype": _IDENTIFIER,
    "kv_cache_dtype_allowed": FieldUnit(
        python_type=(str,), unit="json_array",
    ),
    # --- runtime extras that reach the command line -------------------
    "cli_flags": _JSON_OBJECT,
    "quirks": _JSON_OBJECT,
    # --- nested launch facts (dotted, as an emitter spells them) ------
    "cli_flags.runtime.max_batch_size": FieldUnit(
        python_type=(int,), unit="sequences", minimum=1,
        note="TensorRT batch width; the Spec's qualified.batch_size",
    ),
}


# (lower, upper): lower <= upper. Applied only when BOTH sides are
# present, because a missing side is UNRECORDED, not zero -- treating an
# absent ceiling as 0 would refuse every row that has not been fully
# assessed yet, which is most of them.
#
# The chain is written as adjacent pairs rather than one three-way rule so
# a violation names the two columns that actually disagree; a single
# "default <= ui_max <= max_technical" check reports the whole chain and
# leaves the operator to work out which end is wrong.
FIELD_ORDERING_RULES: tuple[tuple[str, str], ...] = (
    ("kv_cache_budget_default", "kv_cache_budget_ui_max"),
    ("kv_cache_budget_ui_max", "kv_cache_budget_max_technical"),
    ("context_ui_max", "context_max_technical"),
)


@dataclass(frozen=True)
class FieldViolation:
    """One launch field whose PRESENT value is not admissible."""

    field: str
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.field}: {self.code} - {self.detail}"


def _is_number(value: Any) -> bool:
    """A bool is not a number here.

    ``isinstance(True, int)`` is True, so without this a ``True`` written
    into ``port`` would validate as the port 1. A boolean in a numeric
    launch column is a wrong-type defect and has to read as one.
    """
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _type_names(spec: FieldUnit) -> str:
    return "|".join(item.__name__ for item in spec.python_type)


def _check_range(name: str, value: Any, spec: FieldUnit) -> list[FieldViolation]:
    if spec.minimum is not None:
        too_low = (
            value <= spec.minimum if spec.exclusive_minimum
            else value < spec.minimum
        )
        if too_low:
            bound = ">" if spec.exclusive_minimum else ">="
            return [FieldViolation(
                name, "OUT_OF_RANGE",
                f"{value!r} is not {bound} {spec.minimum} ({spec.unit})",
            )]
    if spec.maximum is not None and value > spec.maximum:
        return [FieldViolation(
            name, "OUT_OF_RANGE",
            f"{value!r} is not <= {spec.maximum} ({spec.unit})",
        )]
    return []


def _check_json(name: str, value: str, spec: FieldUnit) -> list[FieldViolation]:
    """Check the outer shape of non-launch JSON fields."""
    try:
        parsed = json.loads(value)
    except ValueError:
        return [FieldViolation(name, "MALFORMED_JSON", "must be parseable JSON")]
    wanted = dict if spec.unit == "json_object" else list
    if not isinstance(parsed, wanted):
        return [FieldViolation(
            name, "MALFORMED_JSON",
            f"must be a JSON {wanted.__name__}, got {type(parsed).__name__}",
        )]
    return []


def _check_value(name: str, value: Any, spec: FieldUnit) -> list[FieldViolation]:
    if isinstance(value, bool) and bool not in spec.python_type:
        return [FieldViolation(
            name, "WRONG_TYPE",
            f"expected {spec.unit} ({_type_names(spec)}), got bool {value!r}",
        )]
    if not isinstance(value, spec.python_type):
        return [FieldViolation(
            name, "WRONG_TYPE",
            f"expected {spec.unit} ({_type_names(spec)}), got "
            f"{type(value).__name__} {value!r}",
        )]
    if spec.tokens is not None and value not in spec.tokens:
        return [FieldViolation(
            name, "NOT_CANONICAL",
            f"{value!r} is not a canonical {name}; allowed: {sorted(spec.tokens)}",
        )]
    if spec.unit in ("json_object", "json_array"):
        return _check_json(name, value, spec)
    if _is_number(value):
        return _check_range(name, value, spec)
    return []


# ======================================================================
# chat_template: a file inside the pinned image (F152-11, BL-157 AP-4-pre)
# ======================================================================

# The governed form of a chat template is a path INSIDE the container image,
# and its identity is the image's: only a digest-pinned image makes the
# path name one fixed file. A host file mounted into the container is a
# second artefact with no identity here (BL-167 scope), so a template under
# any `cli_flags.container.mounts` target is refused, as is a relative or
# host-shaped path. The path becomes one argv word, so it is restricted to
# characters that need no quoting.
CHAT_TEMPLATE_PATH = re.compile(r"^/(?:[A-Za-z0-9._+-]+/)*[A-Za-z0-9._+-]+$")
IMAGE_DIGEST_PIN = re.compile(r"@sha256:[0-9a-f]{64}$")
CHAT_TEMPLATE_NOT_IN_IMAGE = "CHAT_TEMPLATE_NOT_IN_IMAGE"
CHAT_TEMPLATE_MOUNTED = "CHAT_TEMPLATE_MOUNTED"
CHAT_TEMPLATE_IMAGE_NOT_PINNED = "CHAT_TEMPLATE_IMAGE_NOT_PINNED"


def _mount_targets(row: Any) -> list[str]:
    mounts = resolve_field(row, "cli_flags.container.mounts")
    if not isinstance(mounts, Mapping):
        return []
    targets = []
    for spec in mounts.values():
        parts = str(spec).split(":")
        if len(parts) >= 2 and parts[1].startswith("/"):
            targets.append(parts[1].rstrip("/") or "/")
    return targets


def chat_template_violations(row: Any) -> list[FieldViolation]:
    """Why ``row``'s stated chat_template is not a governed in-image file.

    Empty when the row states none (the stock template) or when the value is
    an absolute in-image path, outside every mount target, of a
    digest-pinned ``container_image``. Shared by intake (through
    ``validate_launch_fields``), the vLLM emitter and the Assessment
    projection, so there is one rule.
    """
    value = resolve_field(row, "chat_template")
    if value is None:
        return []
    if (not isinstance(value, str) or not CHAT_TEMPLATE_PATH.fullmatch(value)
            or ".." in value.split("/")):
        return [FieldViolation(
            "chat_template", CHAT_TEMPLATE_NOT_IN_IMAGE,
            f"{value!r} is not an absolute path inside the container image "
            "(e.g. /opt/vllm/vllm-src/examples/<template>.jinja)",
        )]
    violations = []
    for target in _mount_targets(row):
        if value == target or value.startswith(target.rstrip("/") + "/"):
            violations.append(FieldViolation(
                "chat_template", CHAT_TEMPLATE_MOUNTED,
                f"{value!r} lies under the mount target {target!r}: a mounted "
                "template is a host file, not part of the image (BL-167)",
            ))
            break
    image = resolve_field(row, "container_image")
    if not isinstance(image, str) or not IMAGE_DIGEST_PIN.search(image):
        violations.append(FieldViolation(
            "chat_template", CHAT_TEMPLATE_IMAGE_NOT_PINNED,
            f"container_image {image!r} is not digest-pinned (<repo>@sha256:<64 hex>); "
            "an in-image template is identified only by the image digest",
        ))
    return violations


def validate_launch_fields(row: Any) -> list[FieldViolation]:
    """Check every PRESENT launch field of ``row`` against FIELD_UNITS.

    ``row`` is a CANDIDATE: a ``RuntimeInstance``, or a mapping that is not
    a Registry row yet. Returns every violation found, in a stable order --
    not the first one. An intake path shows an operator what is wrong with
    the row they submitted, and a function that stops at the first problem
    turns one fix into one round trip each.

    ABSENCE IS NOT A VIOLATION. A NULL launch field is UNRECORDED
    (manifest rule L18), and whether a given absence blocks anything is a
    question about a specific emitter, not about the schema -- it is
    answered by ``generator.check_generatable``, which names the emitter
    that cannot proceed without it. This function answers the other half:
    of the values the row DOES state, which are not admissible. Keeping
    them apart is what lets a row be told "this number is on the wrong
    scale" without also being told which runtime it fails to launch.

    An empty list means every stated value is well-typed, in range,
    canonical where a token set exists, and consistent with the ordering
    rules.
    """
    violations: list[FieldViolation] = []
    flag_fields: dict[str, Any] = {"cli_flags": None}
    for name in sorted(FIELD_UNITS):
        fields = flag_fields if name.startswith("cli_flags.") else row
        value = resolve_field(fields, name)
        if value is None:
            continue
        if name == "cli_flags" and isinstance(value, str):
            try:
                flags = parse_cli_flags(value)
                flag_fields["cli_flags"] = flags
                _validate_flag_namespaces(flags)
                get = row.get if isinstance(row, Mapping) else lambda key: getattr(row, key, None)
                _bound_composition(get, flags)
            except CliFlagsShapeError as error:
                violations.append(FieldViolation(name, "CLI_FLAGS_SHAPE", str(error)))
        else:
            violations.extend(_check_value(name, value, FIELD_UNITS[name]))

    already_bad = {violation.field for violation in violations}
    for lower, upper in FIELD_ORDERING_RULES:
        if lower in already_bad or upper in already_bad:
            # One side is already reported as wrong-typed or out of range.
            # Comparing it would either raise or produce a second, derived
            # complaint about a value the operator is already fixing.
            continue
        low_value = resolve_field(row, lower)
        high_value = resolve_field(row, upper)
        if low_value is None or high_value is None:
            continue
        if not (_is_number(low_value) and _is_number(high_value)):
            continue
        if low_value > high_value:
            violations.append(FieldViolation(
                lower, "ORDER_VIOLATION",
                f"{lower}={low_value!r} exceeds {upper}={high_value!r}",
            ))
    violations.extend(chat_template_violations({
        "chat_template": resolve_field(row, "chat_template"),
        "container_image": resolve_field(row, "container_image"),
        **flag_fields,
    }))
    return violations


# ======================================================================
# Intake writability
# ======================================================================

# Which runtime_instances columns an intake path may set, as a POSITIVE
# allowlist. A denylist would silently admit every column added after it
# was written -- and the columns that must stay closed are exactly the
# ones whose whole value is that nobody outside their owner writes them,
# so "a new column defaults to writable" is the wrong default in precisely
# the cases that matter.
#
# The union of this set and INTAKE_NOT_WRITABLE must be the complete
# column list. That is asserted by a test against store._INSTANCE_COLUMNS
# rather than by importing it: launch_schema is a leaf module (stdlib
# imports only) and taking a dependency on the store to hold a
# classification would invert the direction the rest of the package imports
# in. The test is the
# coupling, and it fails on an unclassified column.

INTAKE_WRITABLE_COLUMNS: frozenset[str] = frozenset({
    # Identity
    "runtime_profile_id", "model_id", "runtime", "device",
    # Provider binding
    "client_id",
    # Container
    "container_image", "container_name", "runtime_version",
    # Network
    "endpoint", "health_url", "port",
    # Lifecycle scripts
    "start_script", "stop_script",
    # Capabilities (`capabilities` itself dropped in migration 013)
    "worker_capable",
    # Canonical launch schema
    "model_revision", "dtype", "tool_parser", "reasoning_parser",
    "served_model_name",
    # In-image template path (F152-11 opened, BL-157 AP-4-pre); admitted
    # only through `chat_template_violations`.
    "chat_template",
    # Context + kv-cache: the bounds and the operator default. Their
    # *_ui_value / *_ui_min siblings are retired and are NOT here.
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_budget_default",
    "kv_cache_dtype", "kv_cache_dtype_allowed",
    # Worker governance
    "worker_status", "default_max_tokens", "default_temperature",
    "worker_context_limit", "worker_context_ui_value",
    # Runtime extras
    "cli_flags", "quirks",
    # Sedcard
    "model_display_name", "model_family", "parameter_count", "quantization",
    "training_language", "strengths", "reasoning_depth", "notes",
    "work_quality", "response_time_avg",
    # Warmup
    "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
})

# Closed to intake, each with the owner that does write it. A reason is
# carried rather than a bare set so a refusal can say WHY, which is the
# difference between "not allowed" and "the value you want is written over
# there".
INTAKE_NOT_WRITABLE: dict[str, str] = {
    # Lifecycle -- owned by update_status(), which moves the state and its
    # timestamp together. An intake able to set either could claim a
    # runtime is RUNNING without anything having started.
    "runtime_status": "lifecycle; written by RegistryStore.update_status",
    "runtime_status_since": "lifecycle; written by RegistryStore.update_status",
    # Row bookkeeping -- the store stamps these. A caller-supplied
    # last_updated is a row that can lie about its own freshness.
    "registered_at": "row bookkeeping; immutable, stamped at insert",
    "last_updated": "row bookkeeping; stamped by the store on every write",
    # Provenance -- the record of who created the row. Intake is one of
    # the things being recorded, so it does not write the record.
    "created_via": "provenance; stamped by the writing path",
    "created_by": "provenance; stamped by the writing path",
    "created_at": "provenance; stamped at insert",
    # The five retired legacy UI columns stood here until BL-152 AP-6. They
    # are not classified any more because they are not columns any more:
    # migration 012 dropped them, and `intake_writable` raises on a name
    # this module has not classified — which is the right answer for a
    # column that no longer exists.
    #
    # `chat_template` stood here as DORMANT (F152-11, PL 2026-09-20) until
    # its first qualified consumer: since BL-157 AP-4-pre it is writable,
    # the vLLM emitter reads it and the revision digests it when stated,
    # all in one change, and `chat_template_violations` admits only an
    # in-image path of a digest-pinned image.
}


def intake_writable(column: str) -> bool:
    """True when an intake path may set ``column``.

    Raises on a column this module has not classified, rather than
    returning False: an unknown column is a schema change nobody has made a
    ruling on, and defaulting it to read-only would let that change land
    looking deliberate.
    """
    if column in INTAKE_WRITABLE_COLUMNS:
        return True
    if column in INTAKE_NOT_WRITABLE:
        return False
    raise LaunchVocabularyError(
        "intake_writable", column,
        set(INTAKE_WRITABLE_COLUMNS) | set(INTAKE_NOT_WRITABLE),
    )


# ======================================================================
# container_name uniqueness
# ======================================================================

# Two rows naming the same container would generate two start scripts that
# `docker rm -f` each other's container, and the derived script names
# collide in a release. That is a property of a SET of rows, so it cannot be
# a column constraint here; it is one rule, read by every write boundary
# (intake create/update and the tooling writers) before anything is written.
CONTAINER_NAME_COLLISION = "CONTAINER_NAME_COLLISION"


def container_name_collisions(
    runtime_profile_id: str, container_name: Optional[str], rows: Iterable[Any],
) -> tuple[str, ...]:
    """The OTHER profiles in ``rows`` that already use ``container_name``.

    ``None`` (UNRECORDED) collides with nothing. The row itself is never its
    own collision, so an update that keeps its name is not refused.
    """
    if container_name is None:
        return ()
    return tuple(sorted(
        row.runtime_profile_id for row in rows
        if row.runtime_profile_id != runtime_profile_id
        and row.container_name == container_name
    ))
