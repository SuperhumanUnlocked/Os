"""Method-v2 summary files and the one Assessment -> EC intake projection.

No Registry write and no baseline persistence happen here. The projection
(`project_ec_intake`) turns a Subject plus operator placement input into the
mapping EC `plan_intake` reads, or refuses with every classified cause at once.
EC stays the authority on units, required fields and generatability: the
projection only states, field by field, where each qualified fact goes, and
refuses what has no lossless place there.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

from .contracts import AssessmentSubject, ContractError, canonical_json

SUMMARY_NAME = "assessment_summary_v2.json"
#: The run-start provenance snapshot payload, kept beside the summary as evidence
#: so every publish of the scope binds the snapshot the run was taken under.
SNAPSHOT_NAME = "instrument_snapshot.json"


# ---------------------------------------------------------------------------
# Field classes (BL-157 D6)
# ---------------------------------------------------------------------------


class FieldClass(StrEnum):
    #: A tested fact that changes behaviour: mapped losslessly or refused.
    QUALIFIED_BEHAVIOR = "QUALIFIED_BEHAVIOR"
    #: Evidence only: stays in the Assessment store, never becomes an EC field.
    ASSESSMENT_PROVENANCE = "ASSESSMENT_PROVENANCE"
    #: Deployment placement: comes from operator input, never from the Subject.
    EC_PLACEMENT = "EC_PLACEMENT"


class RefusalCause(StrEnum):
    UNREPRESENTABLE_QUANTIZATION = "UNREPRESENTABLE_QUANTIZATION"
    UNREPRESENTABLE_PARSER = "UNREPRESENTABLE_PARSER"
    UNREPRESENTABLE_LAUNCH_PARAMETER = "UNREPRESENTABLE_LAUNCH_PARAMETER"
    #: An object/array launch value under a key that is not a known structured
    #: runtime flag: it would otherwise become a serve flag nobody launched with.
    UNKNOWN_STRUCTURED_LAUNCH_PARAMETER = "UNKNOWN_STRUCTURED_LAUNCH_PARAMETER"
    CONFLICTING_LAUNCH_PARAMETER = "CONFLICTING_LAUNCH_PARAMETER"
    CUSTOM_CHAT_TEMPLATE = "CUSTOM_CHAT_TEMPLATE"
    UNSUPPORTED_SAMPLING = "UNSUPPORTED_SAMPLING"
    MISSING_PLACEMENT = "MISSING_PLACEMENT"
    INVALID_PLACEMENT = "INVALID_PLACEMENT"
    #: The placement's `image_tag` cannot be composed onto the Subject's image:
    #: the identity is not exactly `<repo>@sha256:<64 hex>`, or the tag is not
    #: a docker tag (BL-157 AP-4-pre R1).
    IMAGE_TAG_NOT_COMPOSABLE = "IMAGE_TAG_NOT_COMPOSABLE"
    #: EC's own typed write model refused a projected value.
    EC_VALUE_REFUSED = "EC_VALUE_REFUSED"


#: Every `AssessmentSubject` field, its class and its EC target. A test holds
#: the keys equal to the contract's field list, so a new Subject field cannot
#: exist without a classification.
SUBJECT_FIELDS: Mapping[str, tuple[FieldClass, str]] = MappingProxyType({
    "schema_version": (FieldClass.ASSESSMENT_PROVENANCE, "none: version of the Assessment record"),
    "runtime_profile_id": (FieldClass.QUALIFIED_BEHAVIOR, "runtime_profile_id"),
    "device": (FieldClass.QUALIFIED_BEHAVIOR, "device"),
    "hardware_provenance": (FieldClass.ASSESSMENT_PROVENANCE, "none: which machine was observed"),
    "model_artifact": (FieldClass.QUALIFIED_BEHAVIOR, "model_id"),
    "model_revision": (FieldClass.QUALIFIED_BEHAVIOR, "model_revision"),
    "quantization": (FieldClass.QUALIFIED_BEHAVIOR, "quantization (canonical token or null)"),
    "runtime": (FieldClass.QUALIFIED_BEHAVIOR, "runtime"),
    "runtime_version": (FieldClass.QUALIFIED_BEHAVIOR, "runtime_version"),
    "container_identity": (FieldClass.QUALIFIED_BEHAVIOR, "container_image"),
    "tool_parser": (FieldClass.QUALIFIED_BEHAVIOR, "tool_parser (one token; null -> 'none')"),
    "reasoning_parser": (FieldClass.QUALIFIED_BEHAVIOR, "reasoning_parser (one token; null -> 'none')"),
    "effective_launch_parameters": (FieldClass.QUALIFIED_BEHAVIOR, "per key: LAUNCH_PARAMETERS"),
    "sampling_parameters": (FieldClass.QUALIFIED_BEHAVIOR, "default_temperature, default_max_tokens"),
    "subject_identity": (FieldClass.ASSESSMENT_PROVENANCE, "none: no EC column holds an E3 identity"),
})

#: Launch keys with a named EC column. The context and KV-budget keys reach the
#: command line through the emitter's start argv, filled from these columns, so
#: they never also go into `cli_flags.runtime`. Projected exactly as qualified:
#: the tested value becomes the default and both ceilings.
_CONTEXT_KEY = {"vllm": "max_model_len", "tensorrt": "max_seq_len"}
_KV_BUDGET_KEY = {"vllm": "gpu_memory_utilization", "tensorrt": "free_gpu_memory_fraction"}
_CONTEXT_COLUMNS = ("context_ui_max", "context_max_technical")
_KV_BUDGET_COLUMNS = ("kv_cache_budget_default", "kv_cache_budget_ui_max", "kv_cache_budget_max_technical")
_COLUMN_KEYS = {"dtype": "dtype", "served_model_name": "served_model_name", "kv_cache_dtype": "kv_cache_dtype",
                "chat_template": "chat_template"}
#: Launch keys restating a Subject field: they must agree with the column the
#: Subject field projects to, and the emitter renders that column itself.
_RESTATING_KEYS = {"quantization": "quantization", "tool_call_parser": "tool_parser",
                   "reasoning_parser": "reasoning_parser", "revision": "model_revision", "model": "model_id"}
#: Placement inside a Subject's launch record. Operator input decides it at
#: adoption, so the tested value is not carried over.
_PLACEMENT_KEYS = frozenset({"container_name", "host", "port"})
#: The runtime flags whose value IS a JSON object or array, passed as one
#: canonical JSON argument (PL ruling E-1). Any other object/array launch value
#: is refused: rendered as `--<key> '<json>'` it would be a serve flag the
#: Subject never launched with (WO-4-A G2, e.g. a container environment block).
#: BL-158 WO-7-B (DP59): `default_chat_template_kwargs` (vLLM `--default-chat-template-kwargs`,
#: the server default of the request's `chat_template_kwargs`, Build Card §6.1.1).
STRUCTURED_LAUNCH_PARAMETERS = frozenset({"compilation_config", "default_chat_template_kwargs",
                                          "engram_config", "limit_mm_per_prompt", "speculative_config"})

#: The launch-key table for the FACT_SHEET and the tests: key -> (class, target).
LAUNCH_PARAMETERS: Mapping[str, tuple[FieldClass, str]] = MappingProxyType({
    **{key: (FieldClass.QUALIFIED_BEHAVIOR, f"{', '.join(_CONTEXT_COLUMNS)} ({runtime})")
       for runtime, key in _CONTEXT_KEY.items()},
    **{key: (FieldClass.QUALIFIED_BEHAVIOR, f"{', '.join(_KV_BUDGET_COLUMNS)} ({runtime})")
       for runtime, key in _KV_BUDGET_KEY.items()},
    **{key: (FieldClass.QUALIFIED_BEHAVIOR, column) for key, column in _COLUMN_KEYS.items()},
    **{key: (FieldClass.QUALIFIED_BEHAVIOR, f"must equal {column}") for key, column in _RESTATING_KEYS.items()},
    **{key: (FieldClass.EC_PLACEMENT, "operator placement input") for key in sorted(_PLACEMENT_KEYS)},
    "chat_template": (FieldClass.QUALIFIED_BEHAVIOR,
                      "chat_template: an in-image path of a digest-pinned image (EC chat_template_violations); "
                      "else refused: CUSTOM_CHAT_TEMPLATE"),
    "*": (FieldClass.QUALIFIED_BEHAVIOR,
          "cli_flags.runtime.<key>: scalar verbatim; object/array as one canonical JSON string only for "
          "STRUCTURED_LAUNCH_PARAMETERS, else refused"),
})

#: Request-time sampling the productive Worker sends (`call_llm`), each from
#: its own Registry column. Both are required: a Subject that left one unset ran
#: on the server's default, and the Worker would substitute its own.
SAMPLING_COLUMNS: Mapping[str, str] = MappingProxyType({
    "temperature": "default_temperature", "max_tokens": "default_max_tokens",
})
#: BL-158 WO-7-B (DP59): request sampling the productive path does not send is accepted when the
#: Subject's value IS the server's own default, so not sending it is lossless: the checkpoint's
#: `generation_config` value where it declares one (vLLM serves it under the default
#: `--generation-config auto`), else vLLM's `SamplingParams` default (v0.29.0
#: `sampling_params.py:256-259`). Any other value stays refused (F158-53: per-role knobs -> BL-127).
SERVER_DEFAULT_SAMPLING: Mapping[str, Any] = MappingProxyType({"top_p": 1.0, "top_k": 0})
#: `extra_body` keys with their vLLM default: `thinking_token_budget` -1 validates to None, unlimited
#: (`sampling_params.py:51-71`).
SERVER_DEFAULT_EXTRA_BODY: Mapping[str, Any] = MappingProxyType({"thinking_token_budget": -1})
#: The checkpoints' `generation_config.json` sampling, by (model_artifact, model_revision).
GENERATION_CONFIG_SAMPLING: Mapping[tuple[str, str], Mapping[str, Any]] = MappingProxyType({
    # https://huggingface.co/nvidia/Qwen3.8-27B-NVFP4/raw/482ca0f3832238542f8f5295dde86b5f22711d80/generation_config.json
    ("nvidia/Qwen3.8-27B-NVFP4", "482ca0f3832238542f8f5295dde86b5f22711d80"):
        MappingProxyType({"temperature": 1.0, "top_k": 20, "top_p": 0.95}),
})
#: The profile column the accepted defaults are recorded in (descriptive, not generator-relevant),
#: written only when stated, so an UPDATE never clears an operator's note.
NOTE_COLUMNS: frozenset[str] = frozenset({"notes"})
#: ASCII on purpose: EC's CLI prints the column on a Windows console (cp1252).
SAMPLING_NOTE = "sampling_note = defaults; per-role knobs -> BL-127 (F158-53)"

#: Operator placement input: closed keys, `client_id` required. Which of the
#: others an emitter needs, and the script names it expects, is EC's answer
#: (`check_generatable`), not restated here.
PLACEMENT_KEYS = frozenset({
    "client_id", "container_name", "port", "endpoint", "health_url", "start_script", "stop_script",
})
#: The placement file's one non-column key: the `cli_flags.container` namespace
#: (mounts, env, env_names), e.g. the HF-cache mount a generated start script
#: needs. Placement-owned: the Subject never states it, the projection never
#: derives it, EC validates its shape.
PLACEMENT_CONTAINER = "container"
#: Optional, only for two profiles of one model in different configurations
#: (e.g. MTP K3 / K0), whose derived display names would otherwise collide.
PLACEMENT_DISPLAY_SUFFIX = "display_name_suffix"
#: Optional release tag of a digest-pinned Subject image (R1): the handoff then
#: writes `<repo>:<tag>@<digest>`. The digest stays the binding identity (docker
#: resolves the digest; the tag names the release the operator verified it
#: against, see Assessment FACT_SHEET §8d "Release-tail truth check").
PLACEMENT_IMAGE_TAG = "image_tag"
PLACEMENT_INPUT_KEYS = PLACEMENT_KEYS | {
    PLACEMENT_CONTAINER, PLACEMENT_DISPLAY_SUFFIX, PLACEMENT_IMAGE_TAG, "mount_sources",
}
#: docker's tag grammar (distribution/reference): `[\w][\w.-]{0,127}`.
_IMAGE_TAG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")
_DIGEST_ONLY_IMAGE = re.compile(r"^(?P<repo>[^@\s]+)@(?P<digest>sha256:[0-9a-f]{64})$")


def compose_tagged_image(container_identity: str, tag: str) -> str:
    """`<repo>@<digest>` + tag -> `<repo>:<tag>@<digest>`, or `ContractError`.

    The Subject's identity must be EXACTLY a digest-only reference whose last
    path component carries no tag, and stripping the tag from the result must
    give that identity back byte for byte: the digest stays binding.
    """
    match = _DIGEST_ONLY_IMAGE.fullmatch(container_identity)
    if match is None or ":" in match.group("repo").rsplit("/", 1)[-1]:
        raise ContractError(f"container_identity {container_identity!r} is not exactly <repo>@sha256:<64 hex>")
    if not isinstance(tag, str) or not _IMAGE_TAG.fullmatch(tag):
        raise ContractError(f"image_tag {tag!r} is not a docker tag ([A-Za-z0-9_][A-Za-z0-9_.-]{{0,127}})")
    composed = f"{match.group('repo')}:{tag}@{match.group('digest')}"
    repo_tag, _, digest = composed.partition("@")
    if f"{repo_tag.rpartition(':')[0]}@{digest}" != container_identity:
        raise ContractError(f"{composed!r} does not reduce to the Subject's {container_identity!r}")
    return composed
_DISPLAY_SUFFIX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,31}$")
_HF_REPO = re.compile(r"^([^/\s]+)/([^/\s]+)$")


def derived_display_name(model_artifact: str, suffix: str | None = None) -> str:
    """The profile display name, DERIVED, never typed (PL ruling 2026-10-06).

    `publisher/name` -> `name (publisher)`, the format of the newest
    productive row (`Qwen3.6-27B-NVFP4 (nvidia)`); a suffix goes after the
    name: `name suffix (publisher)`. An artifact that is not `publisher/name`
    (e.g. a local path) gives its last path segment and no publisher.
    """
    match = _HF_REPO.fullmatch(model_artifact.strip())
    name, publisher = (match.group(2), match.group(1)) if match else (
        model_artifact.strip().rstrip("/").rsplit("/", 1)[-1], None)
    if suffix:
        name = f"{name} {suffix}"
    return f"{name} ({publisher})" if publisher else name

#: Every Registry column a projection can state. A column in this set that the
#: payload omits means "absent" (NULL), which is what lets a handoff tell an
#: unchanged profile from one whose projected facts drifted.
PROJECTED_COLUMNS: frozenset[str] = frozenset({
    "runtime_profile_id", "device", "model_id", "model_revision", "runtime", "runtime_version",
    "container_image", "quantization", "tool_parser", "reasoning_parser", "cli_flags",
    # PL ruling 2026-10-06: ALWAYS derived, so an UPDATE re-derives and overwrites it.
    "model_display_name",
    *_CONTEXT_COLUMNS, *_KV_BUDGET_COLUMNS, *_COLUMN_KEYS.values(), *SAMPLING_COLUMNS.values(),
    *PLACEMENT_KEYS,
})
#: Columns derived from the RUN's qualification, not from the Subject (PL ruling
#: 2026-10-06): stated only when the caller passes the run's `role_qualification`
#: (the handoff always does), and then written on CREATE and UPDATE alike.
#: QUALIFIED -> true; NOT_QUALIFIED and INCOMPLETE -> false.
QUALIFICATION_COLUMNS: frozenset[str] = frozenset({"worker_capable"})
# The run's `role_suitability_class` (BL-158 AP-1) has no EC column: the
# projection checks it against the store's closed set and passes it through
# unchanged, so it never alters a projected value, `worker_capable` included.

#: Closed translations of a structured runtime-native parser into its one EC
#: token. GPT-OSS handles tools and reasoning in the runtime (Harmony); EC
#: records exactly that as `runtime_native_harmony`.
_NATIVE_PARSERS = {
    (("implementation", "gpt-oss-harmony"), ("mode", "runtime_native")): "runtime_native_harmony",
}
#: `cli_flags.runtime` values are written unquoted into a bash serve line, so a
#: plain string survives only when it is one shell word with no expansion. A
#: structured launch fact (object or array, e.g. `speculative_config`) is one
#: canonical JSON string instead (PL ruling E-1); quoting it on the command line
#: is the generator's (AP-3B).
_SHELL_WORD = re.compile(r"^[A-Za-z0-9._:/@+=,-]+$")
_FLAG_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class ProjectionRefusal:
    field: str
    cause: RefusalCause
    detail: str

    def __str__(self) -> str:
        return f"{self.field}: {self.cause.value} - {self.detail}"


class ProjectionError(ContractError):
    """The Subject has no lossless EC form; carries every refusal, not the first."""

    def __init__(self, refusals: tuple[ProjectionRefusal, ...]) -> None:
        self.refusals = refusals
        super().__init__("EC projection refused: " + "; ".join(str(item) for item in refusals))


def _plain(value: Any) -> Any:
    return json.loads(canonical_json(value))


def _is_number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _parser(value: Any, *, field: str, tokens: frozenset[str], refusals: list) -> str | None:
    if value is None:
        return "none"  # the Subject's explicit absence: evidenced to run without one
    if all(isinstance(item, str) for item in value.values()):
        if set(value) == {"name"} and value["name"] in tokens:
            return value["name"]
        native = _NATIVE_PARSERS.get(tuple(sorted(value.items())))
        if native is not None:
            return native
    refusals.append(ProjectionRefusal(field, RefusalCause.UNREPRESENTABLE_PARSER,
                                      f"{value!r} is not one EC parser token; options belong in "
                                      "effective_launch_parameters"))
    return None


def _launch(subject: dict, columns: dict, refusals: list) -> dict:
    """Place every launch key. Returns `cli_flags.runtime`; fills `columns`."""
    runtime: dict[str, Any] = {}
    context_key, budget_key = _CONTEXT_KEY.get(subject["runtime"]), _KV_BUDGET_KEY.get(subject["runtime"])
    restated = []
    for key, value in sorted(subject["effective_launch_parameters"].items()):
        field = f"effective_launch_parameters.{key}"
        if key in _PLACEMENT_KEYS or key in {"composition", "container"}:
            continue
        if key in (context_key, budget_key):
            targets = _CONTEXT_COLUMNS if key == context_key else _KV_BUDGET_COLUMNS
            columns.update(dict.fromkeys(targets, value))
        elif key in _COLUMN_KEYS:
            columns[_COLUMN_KEYS[key]] = value
        elif key in _RESTATING_KEYS:
            restated.append((field, _RESTATING_KEYS[key], value))
        elif _FLAG_NAME.fullmatch(key) is None:
            refusals.append(ProjectionRefusal(field, RefusalCause.UNREPRESENTABLE_LAUNCH_PARAMETER,
                                              "a runtime flag name must be lower snake_case"))
        elif key == "engram_config" and not isinstance(value, dict):
            refusals.append(ProjectionRefusal(field, RefusalCause.UNREPRESENTABLE_LAUNCH_PARAMETER,
                                              "engram_config requires a structured object"))
        elif value is True or (type(value) is not bool and _is_number(value)) or (
                isinstance(value, str) and _SHELL_WORD.fullmatch(value)):
            runtime[key] = value
        elif isinstance(value, (dict, list)) and key not in STRUCTURED_LAUNCH_PARAMETERS:
            refusals.append(ProjectionRefusal(field, RefusalCause.UNKNOWN_STRUCTURED_LAUNCH_PARAMETER,
                                              f"not a known structured runtime flag "
                                              f"({sorted(STRUCTURED_LAUNCH_PARAMETERS)}); an object here has "
                                              "no serve-flag meaning"))
        elif isinstance(value, (dict, list)) and value:
            runtime[key] = json.dumps(value, sort_keys=True, separators=(",", ":"))
        else:
            refusals.append(ProjectionRefusal(field, RefusalCause.UNREPRESENTABLE_LAUNCH_PARAMETER,
                                              f"{value!r} has no lossless cli_flags.runtime form (true, a "
                                              "number, one shell word, or a non-empty object/array)"))
    for field, column, value in restated:
        if columns.get(column) != value:
            refusals.append(ProjectionRefusal(field, RefusalCause.CONFLICTING_LAUNCH_PARAMETER,
                                              f"{value!r} disagrees with {column}={columns.get(column)!r}"))
    return runtime


def _server_defaults(subject: dict) -> dict[str, Any]:
    """The sampling the server applies when a request names none (WO-7-B)."""
    defaults = dict(SERVER_DEFAULT_SAMPLING)
    if subject["effective_launch_parameters"].get("generation_config", "auto") == "auto":
        defaults.update(GENERATION_CONFIG_SAMPLING.get((subject["model_artifact"], subject["model_revision"]), {}))
    return defaults


def _sampling(subject: dict, columns: dict, refusals: list) -> None:
    sampling = subject["sampling_parameters"]
    defaults, accepted = _server_defaults(subject), False
    for key in sorted(set(sampling) - set(SAMPLING_COLUMNS)):
        value, field = sampling[key], f"sampling_parameters.{key}"
        if key == "extra_body" and isinstance(value, Mapping) and value and all(
                name in SERVER_DEFAULT_EXTRA_BODY and item == SERVER_DEFAULT_EXTRA_BODY[name]
                and type(item) is type(SERVER_DEFAULT_EXTRA_BODY[name]) for name, item in value.items()):
            accepted = True             # WO-7-B: vLLM's own default, not sending it is lossless
        elif key in defaults and _is_number(value) and value == defaults[key]:
            accepted = True             # WO-7-B: the server's default for this checkpoint
        else:
            refusals.append(ProjectionRefusal(
                field, RefusalCause.UNSUPPORTED_SAMPLING,
                "the productive request path sends only temperature and max_tokens; another key is accepted "
                f"only at the server's default ({dict(defaults)}, extra_body {dict(SERVER_DEFAULT_EXTRA_BODY)})"))
    if accepted:
        columns["notes"] = SAMPLING_NOTE
    for key, column in SAMPLING_COLUMNS.items():
        value = sampling.get(key)
        valid = (_is_number(value) if key == "temperature"
                 else type(value) is int and value >= 1)
        if valid:
            columns[column] = value
        else:
            refusals.append(ProjectionRefusal(
                f"sampling_parameters.{key}", RefusalCause.UNSUPPORTED_SAMPLING,
                "not stated: the run used the server default, the Worker would substitute its own"
                if value is None else f"{value!r} is not a valid {key}"))


def _placement(placement: Any, refusals: list) -> tuple[dict, dict | None]:
    """Placement columns, and the `cli_flags.container` section when stated."""
    if not isinstance(placement, Mapping) or placement.get("client_id") is None:
        refusals.append(ProjectionRefusal("placement.client_id", RefusalCause.MISSING_PLACEMENT,
                                          "operator placement input with a client_id is required"))
        return {}, None
    for key in sorted(set(placement) - PLACEMENT_INPUT_KEYS):
        refusals.append(ProjectionRefusal(f"placement.{key}", RefusalCause.INVALID_PLACEMENT,
                                          f"not a placement key; allowed: {sorted(PLACEMENT_INPUT_KEYS)}"))
    suffix = placement.get(PLACEMENT_DISPLAY_SUFFIX)
    if suffix is not None and (not isinstance(suffix, str) or not _DISPLAY_SUFFIX.fullmatch(suffix)):
        refusals.append(ProjectionRefusal(f"placement.{PLACEMENT_DISPLAY_SUFFIX}", RefusalCause.INVALID_PLACEMENT,
                                          "one short token [A-Za-z0-9._+-], at most 32 characters"))
    container = placement.get(PLACEMENT_CONTAINER)
    if container is not None and (not isinstance(container, Mapping) or not container):
        refusals.append(ProjectionRefusal(f"placement.{PLACEMENT_CONTAINER}", RefusalCause.INVALID_PLACEMENT,
                                          "must be a non-empty object (mounts, env, env_names)"))
        container = None
    columns = {key: value for key, value in placement.items() if key in PLACEMENT_KEYS and value is not None}
    return columns, (_plain(container) if container is not None else None)


def _composed_container(launch: dict, placement: Mapping[str, Any], existing: dict | None) -> dict:
    """Resolve only the host side of qualified read-only destinations."""
    if existing is not None:
        raise ValueError("placement cannot substitute the qualified container")
    qualified = launch.get("container")
    if not isinstance(qualified, dict) or not isinstance(qualified.get("mounts"), dict):
        raise ValueError("composition requires a qualified container with mounts")
    mounts = qualified["mounts"]
    sources = placement.get("mount_sources")
    if not isinstance(sources, Mapping) or sources.keys() != mounts.keys():
        raise ValueError("placement.mount_sources must resolve exactly the qualified mount keys")
    if any(not isinstance(target, str) or target.count(":") != 1 or not target.endswith(":ro")
           for target in mounts.values()):
        raise ValueError("qualified mounts must state only the container destination and :ro")
    if any(not isinstance(path, str) or ":" in path for path in sources.values()):
        raise ValueError("placement mount sources must be absolute host paths")
    return {**qualified, "mounts": {key: f"{sources[key]}:{target}" for key, target in mounts.items()}}


def project_ec_intake(subject: AssessmentSubject, placement: Mapping[str, Any], *,
                      role_qualification: str | None = None,
                      role_suitability_class: str | None = None) -> dict[str, Any]:
    """The EC intake payload for one Subject at one placement, or `ProjectionError`.

    Pure and deterministic: no store, no Registry, no clock, and the same
    input always yields the same payload (`intake_payload_bytes`). `created_via`
    and `now` are the intake caller's, never the payload's.
    `role_suitability_class` is checked, never projected (see
    `QUALIFICATION_COLUMNS`).
    """
    if not isinstance(subject, AssessmentSubject):
        raise ContractError("project_ec_intake requires an AssessmentSubject")
    return project_launch(subject, subject.container_identity, placement,
                          role_qualification=role_qualification, role_suitability_class=role_suitability_class)


def project_launch(value: AssessmentSubject | dict, image: str, placement: Mapping[str, Any], *,
                   role_qualification: str | None = None,
                   role_suitability_class: str | None = None) -> dict[str, Any]:
    """Shared mapping. An intended image is never written into a Subject."""
    from os_organism.EC.registry.launch_schema import (
        CANONICAL_QUANTIZATIONS,
        PARSER_TOKENS,
        chat_template_violations,
    )
    from os_organism.EC.registry.tooling import InstanceWriteModel

    from .assessment_db import ROLE_QUALIFICATION, ROLE_SUITABILITY_CLASSES

    if isinstance(value, AssessmentSubject):
        if image != value.container_identity:
            raise ContractError("a Subject fixes its own image")
        value = _plain(value.to_dict())
    elif role_qualification is not None or role_suitability_class is not None:
        raise ContractError("an intention cannot carry a qualification")
    refusals: list[ProjectionRefusal] = []
    columns: dict[str, Any] = {
        "runtime_profile_id": value["runtime_profile_id"], "device": value["device"],
        "model_id": value["model_artifact"], "model_revision": value["model_revision"],
        "runtime": value["runtime"], "runtime_version": value["runtime_version"],
        "container_image": image,
    }
    quantization = value["quantization"]
    if quantization is not None and quantization not in CANONICAL_QUANTIZATIONS:
        refusals.append(ProjectionRefusal("quantization", RefusalCause.UNREPRESENTABLE_QUANTIZATION,
                                          f"{quantization!r} is not a canonical EC token; allowed: "
                                          f"{sorted(CANONICAL_QUANTIZATIONS)}"))
    else:
        columns["quantization"] = quantization
    for field in ("tool_parser", "reasoning_parser"):
        columns[field] = _parser(value[field], field=field, tokens=PARSER_TOKENS, refusals=refusals)
    runtime_flags = _launch(value, columns, refusals)
    launch = value["effective_launch_parameters"]
    _sampling(value, columns, refusals)
    placed, container = _placement(placement, refusals)
    columns.update(placed)
    try:
        if "composition" in launch:
            if not isinstance(placement, Mapping):
                raise ValueError("composition requires placement")
            container = _composed_container(launch, placement, container)
        elif "container" in launch or (isinstance(placement, Mapping) and "mount_sources" in placement):
            raise ValueError("qualified container and mount sources require composition")
    except ValueError as error:
        refusals.append(ProjectionRefusal("placement", RefusalCause.INVALID_PLACEMENT, str(error)))
    image_tag = placement.get(PLACEMENT_IMAGE_TAG) if isinstance(placement, Mapping) else None
    if image_tag is not None:
        try:
            columns["container_image"] = compose_tagged_image(image, image_tag)
        except ContractError as error:
            refusals.append(ProjectionRefusal(f"placement.{PLACEMENT_IMAGE_TAG}",
                                              RefusalCause.IMAGE_TAG_NOT_COMPOSABLE, str(error)))
    # Derived, never typed (F157-12, PL 2026-10-06): CREATE and UPDATE write it.
    suffix = placement.get(PLACEMENT_DISPLAY_SUFFIX) if isinstance(placement, Mapping) else None
    columns["model_display_name"] = derived_display_name(
        value["model_artifact"], suffix if isinstance(suffix, str) else None)
    # The Worker badge is the run's verdict, never typed (PL 2026-10-06): the
    # Method-v2 QUALIFICATION role (`v2-repository-maintenance`) QUALIFIED ->
    # true; NOT_QUALIFIED and INCOMPLETE -> false, never true.
    if role_qualification is not None:
        if role_qualification not in ROLE_QUALIFICATION:
            raise ContractError(f"unknown role_qualification {role_qualification!r}")
        columns["worker_capable"] = role_qualification == "QUALIFIED"
    if role_suitability_class is not None and role_suitability_class not in ROLE_SUITABILITY_CLASSES:
        raise ContractError(f"unknown role_suitability_class {role_suitability_class!r}")
    # F152-11 opened (BL-157 AP-4-pre): EC's own rule, on the image and the
    # placement's mounts -- an in-image template of a digest-pinned image, or
    # a refusal. A host or mounted template stays refused (BL-167).
    for violation in chat_template_violations({
            "chat_template": columns.get("chat_template"), "container_image": columns["container_image"],
            "cli_flags": {"container": container} if container else None}):
        refusals.append(ProjectionRefusal("effective_launch_parameters.chat_template",
                                          RefusalCause.CUSTOM_CHAT_TEMPLATE,
                                          f"{violation.code}: {violation.detail}"))
    payload = {key: item for key, item in columns.items() if item is not None}
    typed = dict(payload)
    cli_flags = {key: section for key, section in (("runtime", runtime_flags), ("container", container)) if section}
    if "composition" in launch:
        cli_flags["composition"] = launch["composition"]
    if cli_flags:
        payload["cli_flags"] = cli_flags
        typed["cli_flags"] = json.dumps(cli_flags, sort_keys=True)
    try:
        InstanceWriteModel.model_validate(typed, strict=True)
    except ValueError as error:  # pydantic's ValidationError, without importing pydantic
        refusals.extend(ProjectionRefusal(".".join(map(str, item["loc"])), RefusalCause.EC_VALUE_REFUSED,
                                          item["msg"]) for item in error.errors())
    if refusals:
        raise ProjectionError(tuple(refusals))
    return payload


def intake_payload_bytes(payload: Mapping[str, Any]) -> bytes:
    """The canonical bytes of a projected payload: same input, same bytes."""
    return canonical_json(payload)


def read_ec_cli_flags(value: Any) -> dict[str, Any]:
    from os_organism.EC.registry.launch_schema import parse_cli_flags

    return parse_cli_flags(value) if isinstance(value, str) else dict(value or {})


def ec_profile_revision(row: Mapping[str, Any]) -> str:
    """EC's own `profile_revision` of a Registry row given as a mapping (an export row)."""
    from types import SimpleNamespace

    from os_organism.EC.registry.launch_schema import (
        GENERATOR_RELEVANT_PROFILE_FIELDS,
        OPTIONAL_GENERATOR_RELEVANT_FIELDS,
        profile_revision,
    )

    fields = GENERATOR_RELEVANT_PROFILE_FIELDS | OPTIONAL_GENERATOR_RELEVANT_FIELDS
    return profile_revision(SimpleNamespace(**{name: row.get(name) for name in fields}))


def project_benchmark(db_path: str | Path, benchmark_identity: str, placement: Mapping[str, Any]) -> dict[str, Any]:
    """`project_ec_intake` for the Subject of one benchmark, with its qualification (WO-7-B). Reads the store only."""
    from .assessment_db import AssessmentStoreError, read_benchmark, read_subject

    benchmark = read_benchmark(db_path, benchmark_identity)
    if benchmark is None:
        raise AssessmentStoreError(f"no benchmark {benchmark_identity!r}")
    subject = read_subject(db_path, benchmark["subject_identity"])
    return project_ec_intake(subject, placement, role_qualification=benchmark["role_qualification"],
                             role_suitability_class=benchmark.get("role_suitability_class"))


def project_recorded_run(db_path: str | Path, run_identity: str, placement: Mapping[str, Any]) -> dict[str, Any]:
    """`project_ec_intake` for the Subject of one recorded run. Reads the store only."""
    from .assessment_db import AssessmentStoreError, read_run_subject

    subject = read_run_subject(db_path, run_identity)
    if subject is None:
        raise AssessmentStoreError(f"no recorded run {run_identity!r}")
    from .assessment_db import read_run

    run = read_run(db_path, run_identity)
    return project_ec_intake(subject, placement, role_qualification=run["role_qualification"] if run else None,
                             role_suitability_class=run["role_suitability_class"] if run else None)


# ---------------------------------------------------------------------------
# Summary files
# ---------------------------------------------------------------------------


def atomic_json(path: Path, payload: dict) -> None:
    """Publish complete canonical bytes or leave the previous file untouched."""
    data = canonical_json(payload)
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_summary(scope: str | Path) -> dict:
    return json.loads((Path(scope) / SUMMARY_NAME).read_text(encoding="utf-8"))


def render_summary(scope: str | Path) -> str:
    """Human output is a projection of the authoritative file, never parallel truth."""
    summary = read_summary(scope)
    return (f"{summary['method']} {summary['run_id']}: {summary['termination']['reason']}; "
            f"workload={summary['workload_suitability']}, role={summary['role_qualification']}")
