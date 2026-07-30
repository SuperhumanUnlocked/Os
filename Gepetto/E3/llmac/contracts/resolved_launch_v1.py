# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Resolved Launch Descriptor v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ResolvedLaunchV1"
# FilePath: "Gepetto/E3/llmac/contracts/resolved_launch_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Resolved Launch Descriptor v1: the device-bound, renderer-produced launch description
#   a Profile Record projects into. Carries resolved_launch_hash over its own content and
#   binds back to profile_record_id, startup_profile_hash and the runtime image digest,
#   plus the optional process-bind pair a renderer needs and no endpoint can supply and the
#   optional container surface a script projector needs and no argv can carry.
# Version: "0.1.0"
# DocID: "01ffcfa18e34bf8254e66bc3c2a168ff6a609312ff3202e46d42f7b4a44b9cf8"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.Applicability", "E3.LlmacContracts.SubjectPrimitives", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Everything a start needs that a Profile Record deliberately does not carry: physical
device, resolved host paths, endpoint, image tag, renderer pin. A host path or endpoint
change therefore moves `resolved_launch_hash` while `startup_profile_hash` stays put.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from Gepetto.E3.llmac.contracts import artifact_binding_v1 as ab
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.applicability import ApplicabilityError, validate_sha256_digest
from Gepetto.E3.llmac.contracts.subject_primitives import (
    TRT_DUAL_IDENTITY_FIELDS,
    PrimitiveValidationError,
    validate_device_id,
    validate_environment_names,
)
from Gepetto.E3.llmac.identity import (
    SERVED_MODEL_NAME_RULE,
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
    validate_served_model_name,
)


class ResolvedLaunchError(ValueError):
    pass


RESOLVED_LAUNCH_SCHEMA_VERSION = 1
RESOLVED_LAUNCH_HASH_FIELD = "resolved_launch_hash"
RESOLVED_LAUNCH_RULE = "llmac-resolved-launch@v1"

RESOLVED_LAUNCH_FIELDS = (
    "resolved_launch_schema_version",
    "profile_record_id",
    "startup_profile_hash",
    "renderer",
    "device_binding",
    "runtime_identity",
    "entrypoint_argv",
    "command_argv",
    "environment",
    "mounts",
    "resource_limits",
    "endpoint",
    "derived_api_identity",
    "resolved_artifact_bindings",
    "generated_artifact_refs",
    RESOLVED_LAUNCH_HASH_FIELD,
)

# Optional by contract and omitted when absent, never serialized as null: a record written
# before this pair existed keeps its digest, and one written with it hashes both halves.
BIND_FIELDS = ("bind_host", "bind_port")
# The device-bound container facts a start needs and no rendered argv can carry. Same
# omit-absent rule as the bind pair, but each field stands alone rather than as a set.
CONTAINER_SURFACE_FIELDS = (
    "container_name",
    "network_mode",
    "ipc_mode",
    "gpu_request",
    "ulimits",
    "publish_map",
    "secrets_source_path",
)
OPTIONAL_FIELDS = BIND_FIELDS + CONTAINER_SURFACE_FIELDS

BARE_ID_FIELDS = ("profile_record_id", "startup_profile_hash")
ARGV_FIELDS = ("entrypoint_argv", "command_argv")

RENDERER_FIELDS = ("renderer_id", "renderer_version", "renderer_code_digest")
DEVICE_BINDING_FIELDS = ("device_id", "device_descriptor_ref")
RUNTIME_IDENTITY_FIELDS = ("image_tag", "image_digest", "runtime_version", "trt_dual_identity")
ENVIRONMENT_FIELDS = ("literal_values", "resolved_binding_values", "secret_refs")
ENVIRONMENT_VALUE_MAPS = ("literal_values", "resolved_binding_values")
MOUNT_FIELDS = ("source_path", "target", "mode")
# Owned by the binding contract, which this module already depends on. An alias rather than a
# copy: a mount and the binding it resolves are compared field for field, so the wider of two
# vocabularies would let a descriptor state a mode its own Profile could not.
MOUNT_MODES = ab.MOUNT_MODES
ULIMIT_FIELDS = ("soft", "hard")
PUBLISH_FIELDS = ("host_port", "container_port")
API_IDENTITY_FIELDS = ("rule", "served_model_name")
# The role is what binds an output back to the structured input it came from. Without it a
# cross-check can only count, and counting cannot tell a substitution from a match.
ARTIFACT_REF_FIELDS = ("artifact_role", "artifact_ref", "sha256")
# The Profile binding plus the one field only a device can supply. artifact_role stays on
# the Profile side: the descriptor resolves a placement, it does not restate a taxonomy.
RESOLVED_BINDING_FIELDS = ("artifact_ref", "source_path", "content_sha256", "container_target", "mode")
IMMUTABLE_BINDING_FIELDS = ("content_sha256", "container_target", "mode")

TRT_FAMILY = "trtllm"
URL_SCHEMES = ("http", "https")
PORT_MAX = 65535
# Port 0 means "whatever the kernel hands out", which is not a stated bind, so a declared
# bind port starts at 1 where an endpoint's may be 0.
BIND_PORT_MIN = 1

NETWORK_MODE_BRIDGE = "bridge"
NETWORK_MODE_HOST = "host"
NETWORK_MODES = (NETWORK_MODE_BRIDGE, NETWORK_MODE_HOST)
IPC_MODES = ("host",)
GPU_REQUESTS = ("all",)
ULIMIT_NAMES = ("memlock", "stack")
ULIMIT_UNLIMITED = -1
HOME_PREFIX = "~"

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
# The name a docker run, a stop script and a run manifest path all key on. Narrower than
# docker's own grammar because every real device name is already this shape.
_CONTAINER_NAME_RE = re.compile(r"\A[a-z][a-z0-9_]*\Z")
# Non-executable by construction: no whitespace, quotes, '=', or shell metacharacters.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
_DRIVE_ABSOLUTE_RE = re.compile(r"\A[A-Za-z]:[\\/]")
_HOST_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9._+-]+\Z")
_PATH_SPLIT_RE = re.compile(r"[\\/]")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ResolvedLaunchError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_fields_with_optional(block: dict, required: tuple, optional: tuple, label: str) -> None:
    """Same two refusals as the exact form; an optional name is admitted but never demanded."""
    unknown = sorted(set(block) - set(required) - set(optional))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in required if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_token(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value)),
        f"{label} must be a strict token, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_reference(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_REFERENCE_RE.fullmatch(value)),
        f"{label} must be a strict non-executable reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_digest(value: object, label: str) -> str:
    try:
        return validate_sha256_digest(value, label)
    except ApplicabilityError as exc:
        raise ResolvedLaunchError(str(exc)) from exc


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise ResolvedLaunchError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise ResolvedLaunchError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_canonical_mapping(value: object, label: str) -> dict:
    """Open by contract: interior belongs to the renderer, canonical form does not."""
    block = _require_mapping(value, label)
    _require_canonical(block, label)
    return block


def validate_renderer(value: object) -> dict:
    """The rendering code is pinned, so a re-render with changed code is a different launch."""
    block = _require_mapping(value, "renderer")
    _require_exact_fields(block, RENDERER_FIELDS, "renderer")
    _require_token(block["renderer_id"], "renderer.renderer_id")
    _require_token(block["renderer_version"], "renderer.renderer_version")
    _require_digest(block["renderer_code_digest"], "renderer.renderer_code_digest")
    return block


def validate_device_binding(value: object) -> dict:
    block = _require_mapping(value, "device_binding")
    _require_exact_fields(block, DEVICE_BINDING_FIELDS, "device_binding")
    try:
        validate_device_id(block["device_id"])
    except PrimitiveValidationError as exc:
        raise ResolvedLaunchError(f"device_binding.device_id is invalid: {exc}") from exc
    _require_reference(block["device_descriptor_ref"], "device_binding.device_descriptor_ref")
    return block


def _validate_trt_dual_identity(value: object) -> object:
    label = "runtime_identity.trt_dual_identity"
    if value is None:
        return None
    block = _require_mapping(value, label)
    _require_exact_fields(block, TRT_DUAL_IDENTITY_FIELDS, label)
    for name in TRT_DUAL_IDENTITY_FIELDS:
        _require_token(block[name], f"{label}.{name}")
    return block


def validate_runtime_identity(value: object) -> dict:
    """Tag and digest both: the tag is what an operator reads, the digest is what runs."""
    block = _require_mapping(value, "runtime_identity")
    _require_exact_fields(block, RUNTIME_IDENTITY_FIELDS, "runtime_identity")
    _require_reference(block["image_tag"], "runtime_identity.image_tag")
    _require_digest(block["image_digest"], "runtime_identity.image_digest")
    _require_token(block["runtime_version"], "runtime_identity.runtime_version")
    _validate_trt_dual_identity(block["trt_dual_identity"])
    return block


def validate_argv(value: object, label: str) -> list:
    _require(
        isinstance(value, list),
        f"{label} must be an ordered array of arguments, never a shell command string; "
        f"got {type(value).__name__}",
    )
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_text(entry, f"{label}[{index}]")
    return value  # type: ignore[return-value]


def validate_environment(value: object) -> dict:
    """Bindings are resolved to values here; secrets never are — they have no value field."""
    block = _require_mapping(value, "environment")
    _require_exact_fields(block, ENVIRONMENT_FIELDS, "environment")
    name_sets = {}
    for field in ENVIRONMENT_FIELDS:
        mapping = _require_mapping(block[field], f"environment.{field}")
        try:
            validate_environment_names(sorted(mapping))
        except PrimitiveValidationError as exc:
            raise ResolvedLaunchError(f"environment.{field} name is invalid: {exc}") from exc
        name_sets[field] = set(mapping)
        for name in sorted(mapping):
            label = f"environment.{field}[{name}]"
            if field in ENVIRONMENT_VALUE_MAPS:
                _require(
                    isinstance(mapping[name], str),
                    f"{label} must be a string, got {type(mapping[name]).__name__}",
                )
            else:
                _require_reference(mapping[name], label)

    fields = sorted(name_sets)
    for index, left in enumerate(fields):
        for right in fields[index + 1:]:
            overlap = sorted(name_sets[left] & name_sets[right])
            _require(
                not overlap,
                f"environment.{left} and .{right} share name(s): {', '.join(overlap)}",
            )
    return block


def validate_host_path(value: object, label: str) -> str:
    """Absolute on the device's own host grammar; the host OS is a device fact, not ours."""
    text = _require_text(value, label)
    _require(not any(char.isspace() for char in text), f"{label} must not contain whitespace: {text!r}")
    drive = bool(_DRIVE_ABSOLUTE_RE.match(text))
    _require(
        drive or text.startswith("/"),
        f"{label} must be an absolute host path, got {text!r}",
    )
    for segment in _PATH_SPLIT_RE.split(text[2:] if drive else text)[1:]:
        _require(segment not in (".", ".."), f"{label} must not contain a '.' or '..' segment: {text!r}")
        _require(bool(segment), f"{label} must not contain an empty path segment: {text!r}")
        _require(
            bool(_HOST_SEGMENT_RE.fullmatch(segment)),
            f"{label} segment {segment!r} contains disallowed characters",
        )
    return text


def _mount_order(mount: dict) -> tuple:
    return (mount["target"], mount["source_path"], mount["mode"])


def validate_mounts(value: object) -> list:
    _require(isinstance(value, list), "mounts must be a list")
    keys = []
    for index, mount in enumerate(value):  # type: ignore[arg-type]
        label = f"mounts[{index}]"
        block = _require_mapping(mount, label)
        _require_exact_fields(block, MOUNT_FIELDS, label)
        validate_host_path(block["source_path"], f"{label}.source_path")
        try:
            pf.validate_mount_target(block["target"], f"{label}.target")
        except pf.ProfileContractError as exc:
            raise ResolvedLaunchError(str(exc)) from exc
        _require(
            block["mode"] in MOUNT_MODES,
            f"{label}.mode must be one of {MOUNT_MODES}, got {block['mode']!r}; the earlier "
            f"free-token form is deliberately narrowed, and a projector needs the closed set",
        )
        keys.append(_mount_order(block))
    _require(len(set(keys)) == len(keys), "mounts must not repeat a mount")
    _require(keys == sorted(keys), "mounts must be sorted")
    return value  # type: ignore[return-value]


def _require_port(parsed, label: str) -> None:
    """The URL parser owns authority syntax. An empty trailing ':' is the one malformed
    netloc it reports as no-port rather than as an error, so that case is named here.
    """
    problem = f"{label} port must be a decimal 0..{PORT_MAX}, got {parsed.netloc!r}"
    _require(not parsed.netloc.endswith(":"), problem)
    try:
        parsed.port  # parsing is the check; the value itself is not ours to keep
    except ValueError as exc:
        raise ResolvedLaunchError(problem) from exc


def validate_endpoint(value: object, label: str = "endpoint") -> str:
    """An omitted port is legal; a present one must be a real port."""
    text = _require_text(value, label)
    _require_reference(text, label)
    parsed = urlsplit(text)
    _require(parsed.scheme in URL_SCHEMES, f"{label} must use http or https, got {text!r}")
    _require(bool(parsed.hostname), f"{label} must name a host, got {text!r}")
    _require_port(parsed, label)
    return text


def validate_bind(block: dict) -> dict | None:
    """The process-bind origin, or nothing. Endpoint host and port are reachability data —
    bind 0.0.0.0 is served on endpoint 127.0.0.1 — so neither is derived from the other.
    """
    present = [name for name in BIND_FIELDS if name in block]
    _require(
        len(present) in (0, len(BIND_FIELDS)),
        f"{' and '.join(BIND_FIELDS)} are stated together or not at all; got only "
        f"{', '.join(present)}",
    )
    if not present:
        return None
    host = _require_text(block["bind_host"], "bind_host")
    _require(
        bool(_HOST_SEGMENT_RE.fullmatch(host)),
        f"bind_host must be a bare host or address, got {host!r}",
    )
    port = block["bind_port"]
    _require(
        isinstance(port, int) and not isinstance(port, bool) and BIND_PORT_MIN <= port <= PORT_MAX,
        f"bind_port must be an int in {BIND_PORT_MIN}..{PORT_MAX}, got {port!r}",
    )
    return {name: block[name] for name in BIND_FIELDS}


def _validate_ulimits(value: object) -> dict:
    """Both halves are stated. Docker writes one number when they agree, but that collapse is
    an emission rule a projector owns, not a fact the record is allowed to lose.
    """
    block = _require_mapping(value, "ulimits")
    unknown = sorted(set(block) - set(ULIMIT_NAMES))
    _require(not unknown, f"ulimits has unknown name(s): {', '.join(unknown)}; names are {ULIMIT_NAMES}")
    for name in sorted(block):
        label = f"ulimits[{name}]"
        entry = _require_mapping(block[name], label)
        _require_exact_fields(entry, ULIMIT_FIELDS, label)
        for field in ULIMIT_FIELDS:
            limit = entry[field]
            _require(
                isinstance(limit, int)
                and not isinstance(limit, bool)
                and (limit == ULIMIT_UNLIMITED or limit > 0),
                f"{label}.{field} must be a positive int or {ULIMIT_UNLIMITED} for unlimited, "
                f"got {limit!r}",
            )
    return block


def _publish_order(entry: dict) -> tuple:
    return (entry["host_port"], entry["container_port"])


def _validate_publish_map(value: object) -> list:
    """Sorted and unique for the same reason every other list here is: authoring order would
    otherwise reach the hash, and two mappings on one host port cannot both start."""
    _require(isinstance(value, list), "publish_map must be a list")
    keys = []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        label = f"publish_map[{index}]"
        block = _require_mapping(entry, label)
        _require_exact_fields(block, PUBLISH_FIELDS, label)
        for field in PUBLISH_FIELDS:
            port = block[field]
            _require(
                isinstance(port, int)
                and not isinstance(port, bool)
                and BIND_PORT_MIN <= port <= PORT_MAX,
                f"{label}.{field} must be an int in {BIND_PORT_MIN}..{PORT_MAX}, got {port!r}",
            )
        keys.append(_publish_order(block))
    _require(len(set(keys)) == len(keys), "publish_map must not repeat a mapping")
    hosts = [host for host, _container in keys]
    _require(
        len(set(hosts)) == len(hosts),
        "publish_map must not publish two container ports on one host_port",
    )
    _require(keys == sorted(keys), "publish_map must be sorted by (host_port, container_port)")
    return value  # type: ignore[return-value]


def _validate_secrets_source_path(value: object) -> str:
    """POSIX only, and `~` stays unexpanded: the home it names is the device's, not ours."""
    label = "secrets_source_path"
    text = _require_text(value, label)
    _require("\\" not in text, f"{label} must use POSIX separators, got {text!r}")
    _require(not any(char.isspace() for char in text), f"{label} must not contain whitespace: {text!r}")
    body = text[len(HOME_PREFIX):] if text.startswith(HOME_PREFIX) else text
    _require(
        body.startswith("/"),
        f"{label} must be an absolute or {HOME_PREFIX!r}-prefixed POSIX path, got {text!r}",
    )
    validate_host_path(body, label)
    return text


def validate_container_surface(block: dict) -> dict:
    """The container facts a rendered argv cannot carry, each stated alone or not at all —
    unlike the bind pair, whose halves are meaningless apart. Returns the present subset.

    Uniqueness of container_name is deliberately not checked: no authority in reach can say
    what else holds the name, and the cleanup prologue that resolves a collision is
    destructive, so the refusal belongs where a device is actually known.
    """
    present = {name: block[name] for name in CONTAINER_SURFACE_FIELDS if name in block}
    if "container_name" in present:
        name = present["container_name"]
        _require(
            isinstance(name, str) and bool(_CONTAINER_NAME_RE.fullmatch(name)),
            f"container_name must be a lowercase identifier matching "
            f"{_CONTAINER_NAME_RE.pattern}, got {name!r}",
        )
    if "network_mode" in present:
        _require(
            present["network_mode"] in NETWORK_MODES,
            f"network_mode must be one of {NETWORK_MODES}, got {present['network_mode']!r}",
        )
    if "ipc_mode" in present:
        _require(
            present["ipc_mode"] in IPC_MODES,
            f"ipc_mode must be one of {IPC_MODES}, got {present['ipc_mode']!r}",
        )
    if "gpu_request" in present:
        _require(
            present["gpu_request"] in GPU_REQUESTS,
            f"gpu_request must be one of {GPU_REQUESTS}, got {present['gpu_request']!r}",
        )
    if "ulimits" in present:
        _validate_ulimits(present["ulimits"])
    if "secrets_source_path" in present:
        _validate_secrets_source_path(present["secrets_source_path"])
    if "publish_map" in present:
        _validate_publish_map(present["publish_map"])
        # Under host networking the container already holds the port, so a published mapping
        # would be a second and contradicting statement about the same port.
        _require(
            present.get("network_mode") == NETWORK_MODE_BRIDGE,
            f"publish_map is stated only under network_mode {NETWORK_MODE_BRIDGE!r}, but "
            f"network_mode is {present.get('network_mode')!r}",
        )
    return present


def validate_derived_api_identity(value: object) -> dict:
    block = _require_mapping(value, "derived_api_identity")
    _require_exact_fields(block, API_IDENTITY_FIELDS, "derived_api_identity")
    _require(
        block["rule"] == SERVED_MODEL_NAME_RULE,
        f"derived_api_identity.rule must be {SERVED_MODEL_NAME_RULE!r}, got {block['rule']!r}",
    )
    try:
        validate_served_model_name(block["served_model_name"], label="derived_api_identity.served_model_name")
    except IdValidationError as exc:
        raise ResolvedLaunchError(str(exc)) from exc
    return block


def validate_generated_artifact_refs(value: object) -> list:
    """Role, reference and digest — a rendered artifact's bytes live outside the descriptor."""
    _require(isinstance(value, list), "generated_artifact_refs must be a list")
    roles, refs, keys = [], [], []
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        label = f"generated_artifact_refs[{index}]"
        block = _require_mapping(entry, label)
        _require_exact_fields(block, ARTIFACT_REF_FIELDS, label)
        _require(
            block["artifact_role"] in ab.GENERATED_ARTIFACT_ROLES,
            f"{label}.artifact_role must be one of {ab.GENERATED_ARTIFACT_ROLES}, "
            f"got {block['artifact_role']!r}",
        )
        _require_reference(block["artifact_ref"], f"{label}.artifact_ref")
        _require_digest(block["sha256"], f"{label}.sha256")
        roles.append(block["artifact_role"])
        refs.append(block["artifact_ref"])
        keys.append((block["artifact_role"], block["artifact_ref"]))
    _require(len(set(roles)) == len(roles), "generated_artifact_refs must not repeat an artifact_role")
    _require(len(set(refs)) == len(refs), "generated_artifact_refs must not repeat an artifact_ref")
    _require(keys == sorted(keys), "generated_artifact_refs must be sorted by (artifact_role, artifact_ref)")
    return value  # type: ignore[return-value]


def validate_resolved_artifact_bindings(value: object, mounts: list) -> list:
    """Structure only. Whether it projects the Profile's bindings is settled against a
    supplied Profile, since a descriptor alone has nothing to be exact about."""
    _require(isinstance(value, list), "resolved_artifact_bindings must be a list")
    refs, keys = [], []
    mounted_sources = {mount["source_path"] for mount in mounts}
    mounted_targets = {mount["target"] for mount in mounts}
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        label = f"resolved_artifact_bindings[{index}]"
        block = _require_mapping(entry, label)
        _require_exact_fields(block, RESOLVED_BINDING_FIELDS, label)
        _require_reference(block["artifact_ref"], f"{label}.artifact_ref")
        validate_host_path(block["source_path"], f"{label}.source_path")
        _require_digest(block["content_sha256"], f"{label}.content_sha256")
        try:
            ab.validate_container_target(block["container_target"], f"{label}.container_target")
        except ab.ArtifactBindingError as exc:
            raise ResolvedLaunchError(str(exc)) from exc
        # Checked here and not only against a supplied Profile: a descriptor validated alone
        # would otherwise still be able to state a mode no projector has a vocabulary for.
        _require(
            block["mode"] in MOUNT_MODES,
            f"{label}.mode must be one of {MOUNT_MODES}, got {block['mode']!r}; the earlier "
            f"free-token form is deliberately narrowed, and a projector needs the closed set",
        )
        # A digested artifact that is also an ordinary mount would be pinned on one path and
        # free on the other, and the free one wins at run time.
        _require(
            block["source_path"] not in mounted_sources,
            f"{label}.source_path {block['source_path']!r} is also an ordinary mount source",
        )
        _require(
            block["container_target"] not in mounted_targets,
            f"{label}.container_target {block['container_target']!r} is also an ordinary mount target",
        )
        refs.append(block["artifact_ref"])
        keys.append((block["artifact_ref"], block["container_target"]))
    _require(len(set(refs)) == len(refs), "resolved_artifact_bindings must not repeat an artifact_ref")
    targets = [target for _ref, target in keys]
    _require(
        len(set(targets)) == len(targets),
        "resolved_artifact_bindings must not resolve two artifacts onto one container_target",
    )
    _require(keys == sorted(keys), "resolved_artifact_bindings must be sorted by artifact_ref")
    return value  # type: ignore[return-value]


def _cross_check_artifact_bindings(descriptor: dict, technical_config: dict) -> None:
    """Exact projection: same refs, same immutable fields, nothing added or dropped."""
    stated = {entry["artifact_ref"]: entry for entry in descriptor["resolved_artifact_bindings"]}
    declared = {entry["artifact_ref"]: entry for entry in technical_config["artifact_bindings"]}
    missing = sorted(set(declared) - set(stated))
    _require(
        not missing,
        f"resolved_artifact_bindings does not resolve Profile binding(s): {', '.join(missing)}",
    )
    extra = sorted(set(stated) - set(declared))
    _require(
        not extra,
        f"resolved_artifact_bindings resolves artifact(s) the Profile does not bind: "
        f"{', '.join(extra)}",
    )
    for ref in sorted(declared):
        for field in IMMUTABLE_BINDING_FIELDS:
            _require(
                stated[ref][field] == declared[ref][field],
                f"resolved_artifact_bindings[{ref}].{field} does not match the Profile "
                f"binding: descriptor {stated[ref][field]!r}, profile {declared[ref][field]!r}",
            )


def _cross_check_generated_artifacts(descriptor: dict, technical_config: dict) -> None:
    """Exact by role. The role is the only honest link back to the structured input; nothing
    is inferred from a filename, a renderer id, or a position in either list."""
    declared = {entry["artifact_role"] for entry in technical_config["generated_artifact_inputs"]}
    rendered = {entry["artifact_role"] for entry in descriptor["generated_artifact_refs"]}
    unrendered = sorted(declared - rendered)
    _require(
        not unrendered,
        f"generated_artifact_refs renders no artifact for declared renderer input role(s): "
        f"{', '.join(unrendered)}",
    )
    unbacked = sorted(rendered - declared)
    _require(
        not unbacked,
        f"generated_artifact_refs carries role(s) the Profile declares no renderer input for: "
        f"{', '.join(unbacked)}; a generated artifact without a structured input has no "
        f"stated origin",
    )


def resolved_launch_content(descriptor: dict) -> dict:
    return {key: value for key, value in descriptor.items() if key != RESOLVED_LAUNCH_HASH_FIELD}


def compute_resolved_launch_hash(descriptor: dict) -> str:
    """Rule llmac-resolved-launch@v1: the whole descriptor except its own digest."""
    return sha256_id(resolved_launch_content(descriptor))


def _reproduce_profile_bindings(profile: object) -> dict:
    """A supplied profile states its own ids; stating them is not evidence of holding them.

    Structure and both digests are recomputed here. Evidence-dependent authorization is not
    rerun — that belongs to the corpus-carrying Profile validation, not to a launch check.
    """
    block = _require_mapping(profile, "profile")
    _require_exact_fields(block, pf.PROFILE_FIELDS, "profile")
    _require(
        type(block["profile_schema_version"]) is int
        and block["profile_schema_version"] == pf.PROFILE_SCHEMA_VERSION,
        f"profile has unsupported profile_schema_version: {block['profile_schema_version']!r}",
    )
    try:
        config = pf.validate_technical_config(block["technical_config"])
    except pf.ProfileContractError as exc:
        raise ResolvedLaunchError(f"profile {exc}") from exc

    computed_hash = pf.startup_profile_hash(config)
    _require(
        block[pf.STARTUP_HASH_FIELD] == computed_hash,
        f"profile {pf.STARTUP_HASH_FIELD} does not reproduce from its technical_config: "
        f"stated {block[pf.STARTUP_HASH_FIELD]!r}, computed {computed_hash!r}",
    )
    try:
        computed_id = pf.compute_profile_record_id(block)
    except CanonicalizationError as exc:
        raise ResolvedLaunchError(f"profile is not canonicalizable: {exc}") from exc
    _require(
        block[pf.PROFILE_RECORD_ID_FIELD] == computed_id,
        f"profile {pf.PROFILE_RECORD_ID_FIELD} does not reproduce from its content: "
        f"stated {block[pf.PROFILE_RECORD_ID_FIELD]!r}, computed {computed_id!r}",
    )
    return block


def _cross_check_profile(descriptor: dict, profile: object) -> dict:
    """The descriptor claims to render one profile; the claim is checked, never assumed."""
    block = _reproduce_profile_bindings(profile)
    for field in BARE_ID_FIELDS:
        _require(
            descriptor[field] == block.get(field),
            f"{field} does not match the supplied Profile Record: descriptor "
            f"{descriptor[field]!r}, profile {block.get(field)!r}",
        )
    runtime = block["technical_config"]["runtime"]
    _require(
        descriptor["runtime_identity"]["image_digest"] == runtime["image_digest"],
        "runtime_identity.image_digest does not match the Profile Record: descriptor "
        f"{descriptor['runtime_identity']['image_digest']!r}, profile {runtime['image_digest']!r}",
    )
    dual = descriptor["runtime_identity"]["trt_dual_identity"]
    _require(
        (dual is not None) == (runtime["family"] == TRT_FAMILY),
        f"runtime_identity.trt_dual_identity must be present exactly for a {TRT_FAMILY} "
        f"profile; runtime family is {runtime['family']!r} and dual identity is "
        f"{'present' if dual is not None else 'null'}",
    )
    _cross_check_artifact_bindings(descriptor, block["technical_config"])
    _cross_check_generated_artifacts(descriptor, block["technical_config"])
    return block


def validate_resolved_launch(descriptor: object, profile: object = None) -> dict:
    """Structural validation of one Resolved Launch Descriptor. Raises on the first breach."""
    block = _require_mapping(descriptor, "resolved_launch")
    _require_fields_with_optional(block, RESOLVED_LAUNCH_FIELDS, OPTIONAL_FIELDS, "resolved_launch")
    _require_canonical(block, "resolved_launch")
    _require(
        type(block["resolved_launch_schema_version"]) is int
        and block["resolved_launch_schema_version"] == RESOLVED_LAUNCH_SCHEMA_VERSION,
        f"unsupported resolved_launch_schema_version: {block['resolved_launch_schema_version']!r}",
    )
    for field in BARE_ID_FIELDS:
        _require_bare_id(block[field], field)
    validate_renderer(block["renderer"])
    validate_device_binding(block["device_binding"])
    validate_runtime_identity(block["runtime_identity"])
    for field in ARGV_FIELDS:
        validate_argv(block[field], field)
    validate_environment(block["environment"])
    validate_mounts(block["mounts"])
    _require_canonical_mapping(block["resource_limits"], "resource_limits")
    validate_endpoint(block["endpoint"])
    validate_bind(block)
    validate_container_surface(block)
    validate_derived_api_identity(block["derived_api_identity"])
    validate_resolved_artifact_bindings(block["resolved_artifact_bindings"], block["mounts"])
    validate_generated_artifact_refs(block["generated_artifact_refs"])
    if profile is not None:
        _cross_check_profile(block, profile)

    stated = block[RESOLVED_LAUNCH_HASH_FIELD]
    _require_bare_id(stated, RESOLVED_LAUNCH_HASH_FIELD)
    computed = compute_resolved_launch_hash(block)
    _require(
        stated == computed,
        f"{RESOLVED_LAUNCH_HASH_FIELD} does not reproduce from the descriptor content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return block
