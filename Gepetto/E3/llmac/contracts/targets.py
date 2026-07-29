# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Target Definitions"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.Targets"
# FilePath: "Gepetto/E3/llmac/contracts/targets.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Target Definitions: one shared naming registry for evidence and profile records.
#   A target says WHAT is being asserted about, its value contract, whether its evidence
#   binds to a first-class technical_config field or a free profile parameter, which
#   surface a free parameter renders onto, and the per-target render metadata a runtime
#   strategy needs where the family convention alone is not enough.
# Version: "0.1.0"
# DocID: "4ced4cec4d4c1b842e8779ddef75ce9f1e114415ec6efcde2889ba02d8773550"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""A target says WHAT is being asserted about. The registry is a frozen tuple built at
import time — pure lookup, no mutation, no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType


class TargetContractError(ValueError):
    pass


KINDS = (
    "RUNTIME_PARAMETER",
    "MODEL_CONFIG",
    "CAPABILITY",
    "SUPPORT",
    "DEFECT",
    "LINEAGE",
    "BEHAVIOR",
    "IDENTITY",
    "DOCUMENTATION",
)

PROFILE_DESTINATIONS = ("RUNTIME_PARAMETER", "FIRST_CLASS_FIELD", "EVIDENCE_ONLY")

# A first-class field is represented once in technical_config and never again as a free
# parameter; semantic_role is the only bridge from a runtime-native key to that field.
FIRST_CLASS_FIELDS = MappingProxyType({
    "context_cap": "technical_config.context_cap",
    "tensor_parallel_size": "technical_config.parallelism.tensor_parallel_size",
    "backend": "technical_config.backend",
    "execution_mode": "technical_config.execution_mode",
})
SEMANTIC_ROLES = tuple(FIRST_CLASS_FIELDS)

# Where a free parameter reaches the runtime. The renderer lives in W6; this says which
# surface it must render onto, so one knob cannot arrive as both a flag and a variable.
RENDER_ARGV = "ARGV"
RENDER_ENVIRONMENT = "ENVIRONMENT"
RENDER_GENERATED_ARTIFACT = "GENERATED_ARTIFACT"
RENDER_TARGETS = (RENDER_ARGV, RENDER_ENVIRONMENT, RENDER_GENERATED_ARTIFACT)

# How an argv boolean reaches the command line. Absent from technical_config renders nothing
# under every mode — "unset" and "explicitly false" are different claims, not one.
BOOLEAN_OMIT_IF_FALSE = "OMIT_IF_FALSE"
BOOLEAN_PAIRED_FLAGS = "PAIRED_FLAGS"
BOOLEAN_WITH_VALUE = "WITH_VALUE"
BOOLEAN_RENDERS = (BOOLEAN_OMIT_IF_FALSE, BOOLEAN_PAIRED_FLAGS, BOOLEAN_WITH_VALUE)
BOOLEAN_RENDER_DEFAULT = BOOLEAN_OMIT_IF_FALSE
BOOLEAN_VALUE_CONTRACT = "BOOLEAN"

# What shape a claim value for this target may take. Closed: an open shape would let the
# same target carry a number in one record and prose in the next.
VALUE_CONTRACTS = ("FRACTION", "POSITIVE_INT", "IDENTIFIER", "IDENTIFIER_SET", "BOOLEAN", "STRUCTURED")

# List-shaped contracts. A runtime that reports two quantization formats must not be
# flattened into one token, so the shape is fixed at definition time.
LIST_VALUE_CONTRACTS = ("IDENTIFIER_SET",)

FREE_PROFILE_DESTINATION = "RUNTIME_PARAMETER"

_KEY_RE = re.compile(r"\A[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\Z")
_ENVIRONMENT_NAME_RE = re.compile(r"\A[A-Z][A-Z0-9_]*\Z")
# A declared token is copied onto a command line verbatim, so it may only ever be a flag.
_FLAG_TOKEN_RE = re.compile(r"\A--[a-z0-9][a-z0-9._-]*\Z")

# Spellings that are refused with a pointer rather than a bare "unknown key". Refused, never
# resolved — an accepted alias would be a second name for one target.
REJECTED_ALIASES = MappingProxyType({
    "gmu": "vllm.gpu_memory_utilization",
    "vllm.gmu": "vllm.gpu_memory_utilization",
    "vllm.gpu_mem_util": "vllm.gpu_memory_utilization",
    "vllm.max_len": "vllm.max_model_len",
    "vllm.context_cap": "vllm.max_model_len",
    "trtllm.kv_frac": "trtllm.kv_cache_free_gpu_memory_fraction",
    "trtllm.free_gpu_memory_fraction": "trtllm.kv_cache_free_gpu_memory_fraction",
    "sglang.mem_frac": "sglang.mem_fraction_static",
    "sglang.max_model_len": "sglang.context_length",
})


@dataclass(frozen=True)
class TargetDefinition:
    """Immutable. A changed meaning is a new key, never an edited definition."""

    key: str
    kind: str
    native_name: str | None
    semantic_role: str | None
    profile_destination: str
    value_contract: str
    render_target: str | None = None
    environment_name: str | None = None
    flag_token_override: str | None = None
    boolean_render: str | None = None
    negative_flag_token: str | None = None

    def __post_init__(self) -> None:
        _require(bool(_KEY_RE.fullmatch(self.key)), f"target key must be lowercase <namespace>.<name>, got {self.key!r}")
        _require(self.kind in KINDS, f"target {self.key}: kind must be one of {KINDS}, got {self.kind!r}")
        _require(
            self.profile_destination in PROFILE_DESTINATIONS,
            f"target {self.key}: profile_destination must be one of {PROFILE_DESTINATIONS}, "
            f"got {self.profile_destination!r}",
        )
        _require(
            self.value_contract in VALUE_CONTRACTS,
            f"target {self.key}: value_contract must be one of {VALUE_CONTRACTS}, got {self.value_contract!r}",
        )
        if self.semantic_role is not None:
            _require(
                self.semantic_role in SEMANTIC_ROLES,
                f"target {self.key}: semantic_role must be one of {SEMANTIC_ROLES}, got {self.semantic_role!r}",
            )
        # Biconditional: a first-class destination is unreachable without a role to bind it to,
        # and a role with any other destination would place the same fact in two spots.
        _require(
            (self.semantic_role is not None) == (self.profile_destination == "FIRST_CLASS_FIELD"),
            f"target {self.key}: semantic_role and FIRST_CLASS_FIELD must be set together, "
            f"got role={self.semantic_role!r} destination={self.profile_destination!r}",
        )
        # Biconditional again: only a free parameter is rendered, and a rendered thing that
        # is not a free parameter would name a surface nobody writes to.
        _require(
            (self.render_target is not None) == (self.profile_destination == FREE_PROFILE_DESTINATION),
            f"target {self.key}: render_target and {FREE_PROFILE_DESTINATION} must be set together, "
            f"got render_target={self.render_target!r} destination={self.profile_destination!r}",
        )
        if self.render_target is not None:
            _require(
                self.render_target in RENDER_TARGETS,
                f"target {self.key}: render_target must be one of {RENDER_TARGETS}, "
                f"got {self.render_target!r}",
            )
        _require(
            (self.environment_name is not None) == (self.render_target == RENDER_ENVIRONMENT),
            f"target {self.key}: environment_name is set exactly for render_target "
            f"{RENDER_ENVIRONMENT}, got environment_name={self.environment_name!r} "
            f"render_target={self.render_target!r}",
        )
        if self.environment_name is not None:
            _require(
                bool(_ENVIRONMENT_NAME_RE.fullmatch(self.environment_name)),
                f"target {self.key}: environment_name must be an upper-case variable name, "
                f"got {self.environment_name!r}",
            )
        if self.kind == "RUNTIME_PARAMETER":
            # An environment parameter has no flag; its runtime-native name is the variable.
            _require(
                bool(self.native_name) != (self.render_target == RENDER_ENVIRONMENT),
                f"target {self.key}: a RUNTIME_PARAMETER carries either a native flag name or "
                f"an environment_name, never both and never neither",
            )
        if self.native_name is not None:
            _require(
                self.key.endswith("." + self.native_name),
                f"target {self.key}: native_name {self.native_name!r} must be the key's own name part",
            )
        # An override names one argv token, so it is meaningless on any other surface; the
        # family convention a strategy owns covers every target that does not declare one.
        if self.flag_token_override is not None:
            _require(
                self.render_target == RENDER_ARGV,
                f"target {self.key}: flag_token_override is legal only on a {RENDER_ARGV} "
                f"target, got render_target={self.render_target!r}",
            )
            _require(
                bool(_FLAG_TOKEN_RE.fullmatch(self.flag_token_override)),
                f"target {self.key}: flag_token_override must be a '--' flag token, "
                f"got {self.flag_token_override!r}",
            )
        if self.boolean_render is not None:
            _require(
                self.boolean_render in BOOLEAN_RENDERS,
                f"target {self.key}: boolean_render must be one of {BOOLEAN_RENDERS}, "
                f"got {self.boolean_render!r}",
            )
            _require(
                self.value_contract == BOOLEAN_VALUE_CONTRACT and self.render_target == RENDER_ARGV,
                f"target {self.key}: boolean_render is legal only on a "
                f"{BOOLEAN_VALUE_CONTRACT} {RENDER_ARGV} target, got value_contract="
                f"{self.value_contract!r} render_target={self.render_target!r}",
            )
        # Biconditional: a paired form with no negative token cannot render false, and a
        # negative token under any other form names a flag nothing would ever emit.
        _require(
            (self.negative_flag_token is not None) == (self.boolean_render == BOOLEAN_PAIRED_FLAGS),
            f"target {self.key}: negative_flag_token is set exactly for boolean_render "
            f"{BOOLEAN_PAIRED_FLAGS}, got negative_flag_token={self.negative_flag_token!r} "
            f"boolean_render={self.boolean_render!r}",
        )
        if self.negative_flag_token is not None:
            _require(
                bool(_FLAG_TOKEN_RE.fullmatch(self.negative_flag_token)),
                f"target {self.key}: negative_flag_token must be a '--' flag token, "
                f"got {self.negative_flag_token!r}",
            )

    @property
    def effective_boolean_render(self) -> str | None:
        """The default lives here, not in each strategy: an undeclared argv boolean is
        OMIT_IF_FALSE, and a target that is not an argv boolean renders no boolean at all."""
        if self.value_contract != BOOLEAN_VALUE_CONTRACT or self.render_target != RENDER_ARGV:
            return None
        return self.boolean_render or BOOLEAN_RENDER_DEFAULT

    @property
    def first_class_field(self) -> str | None:
        """The technical_config path this target's evidence binds to, if any."""
        return None if self.semantic_role is None else FIRST_CLASS_FIELDS[self.semantic_role]

    @property
    def is_list_valued(self) -> bool:
        """A sorted, unique, non-empty list of identifiers; element validation is a later slice."""
        return self.value_contract in LIST_VALUE_CONTRACTS


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TargetContractError(message)


_DEFINITIONS = (
    TargetDefinition("vllm.gpu_memory_utilization", "RUNTIME_PARAMETER", "gpu_memory_utilization", None, "RUNTIME_PARAMETER", "FRACTION", render_target=RENDER_ARGV),
    TargetDefinition("vllm.max_model_len", "RUNTIME_PARAMETER", "max_model_len", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("vllm.max_num_batched_tokens", "RUNTIME_PARAMETER", "max_num_batched_tokens", None, "RUNTIME_PARAMETER", "POSITIVE_INT", render_target=RENDER_ARGV),
    TargetDefinition("vllm.quantization", "RUNTIME_PARAMETER", "quantization", None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ARGV),
    TargetDefinition("vllm.async_scheduling", "RUNTIME_PARAMETER", "async_scheduling", None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ARGV),
    TargetDefinition("vllm.dtype", "RUNTIME_PARAMETER", "dtype", None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ARGV),
    TargetDefinition("vllm.kv_cache_dtype", "RUNTIME_PARAMETER", "kv_cache_dtype", None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ARGV),
    TargetDefinition("vllm.max_num_seqs", "RUNTIME_PARAMETER", "max_num_seqs", None, "RUNTIME_PARAMETER", "POSITIVE_INT", render_target=RENDER_ARGV),
    TargetDefinition("vllm.enable_chunked_prefill", "RUNTIME_PARAMETER", "enable_chunked_prefill", None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ARGV),
    TargetDefinition("vllm.mamba_ssm_cache_dtype", "RUNTIME_PARAMETER", "mamba_ssm_cache_dtype", None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ARGV),
    TargetDefinition("vllm.speculative_config", "RUNTIME_PARAMETER", "speculative_config", None, "RUNTIME_PARAMETER", "STRUCTURED", render_target=RENDER_ARGV),
    TargetDefinition("vllm.limit_mm_per_prompt", "RUNTIME_PARAMETER", "limit_mm_per_prompt", None, "RUNTIME_PARAMETER", "STRUCTURED", render_target=RENDER_ARGV),
    TargetDefinition("vllm.trust_remote_code", "RUNTIME_PARAMETER", "trust_remote_code", None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ARGV),
    TargetDefinition("vllm.nvfp4_gemm_backend", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ENVIRONMENT, environment_name="VLLM_NVFP4_GEMM_BACKEND"),
    TargetDefinition("vllm.use_v2_model_runner", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ENVIRONMENT, environment_name="VLLM_USE_V2_MODEL_RUNNER"),
    TargetDefinition("vllm.use_flashinfer_moe_fp4", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ENVIRONMENT, environment_name="VLLM_USE_FLASHINFER_MOE_FP4"),
    TargetDefinition("vllm.flashinfer_allreduce_backend", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER", render_target=RENDER_ENVIRONMENT, environment_name="VLLM_FLASHINFER_ALLREDUCE_BACKEND"),
    TargetDefinition("vllm.allow_long_max_model_len", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "BOOLEAN", render_target=RENDER_ENVIRONMENT, environment_name="VLLM_ALLOW_LONG_MAX_MODEL_LEN"),
    # trtllm-serve spells the flag without the kv_cache_config prefix the registry key keeps,
    # so the family convention alone would emit a flag the binary does not accept.
    TargetDefinition("trtllm.kv_cache_free_gpu_memory_fraction", "RUNTIME_PARAMETER", "kv_cache_free_gpu_memory_fraction", None, "RUNTIME_PARAMETER", "FRACTION", render_target=RENDER_ARGV, flag_token_override="--free_gpu_memory_fraction"),
    TargetDefinition("trtllm.max_seq_len", "RUNTIME_PARAMETER", "max_seq_len", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("sglang.mem_fraction_static", "RUNTIME_PARAMETER", "mem_fraction_static", None, "RUNTIME_PARAMETER", "FRACTION", render_target=RENDER_ARGV),
    TargetDefinition("sglang.context_length", "RUNTIME_PARAMETER", "context_length", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("runtime.support_status", "SUPPORT", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.known_issue", "DEFECT", None, None, "EVIDENCE_ONLY", "STRUCTURED"),
    TargetDefinition("runtime.quantization_detection", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER_SET"),
    TargetDefinition("model.lineage", "LINEAGE", None, None, "EVIDENCE_ONLY", "STRUCTURED"),
    TargetDefinition("model.quantization_algorithm", "MODEL_CONFIG", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("model_config.quant_algo", "MODEL_CONFIG", "quant_algo", None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("tool_call.carried_by", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    # Retired as a support for a profile axis but never removed: sealed v1 records carry it,
    # and reaching a new axis from it takes a Derived Assertion on that axis.
    TargetDefinition("runtime.parser_activation", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.reasoning_parser_activation", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.tool_call_parser_activation", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.backend_activation", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
)

def _build_registry(definitions):
    registry: dict[str, TargetDefinition] = {}
    for definition in definitions:
        seen = registry.get(definition.key)
        if seen is not None:
            detail = "the same definition twice" if seen == definition else f"a conflicting definition: {seen!r} vs {definition!r}"
            raise TargetContractError(f"duplicate target key {definition.key!r} — {detail}")
        registry[definition.key] = definition
    return MappingProxyType(registry)


def _build_environment_owners(definitions):
    """One variable, one owner — two parameters writing one name is unrenderable."""
    owners: dict[str, str] = {}
    for definition in definitions:
        if definition.environment_name is None:
            continue
        seen = owners.get(definition.environment_name)
        if seen is not None:
            raise TargetContractError(
                f"environment variable {definition.environment_name!r} is claimed by both "
                f"{seen!r} and {definition.key!r}"
            )
        owners[definition.environment_name] = definition.key
    return MappingProxyType(owners)


_REGISTRY = _build_registry(_DEFINITIONS)
_ENVIRONMENT_OWNERS = _build_environment_owners(_DEFINITIONS)


def validate_key(key: object) -> str:
    """Grammar plus alias refusal. Says nothing about whether the key is registered."""
    if not isinstance(key, str):
        raise TargetContractError(f"target key must be str, got {type(key).__name__}")
    canonical = REJECTED_ALIASES.get(key)
    if canonical is not None:
        raise TargetContractError(
            f"target key {key!r} is a rejected alias; use the runtime-native key {canonical!r}"
        )
    _require(bool(_KEY_RE.fullmatch(key)), f"target key must be lowercase <namespace>.<name>, got {key!r}")
    return key


def keys() -> tuple[str, ...]:
    return tuple(_REGISTRY)


def definitions() -> tuple[TargetDefinition, ...]:
    return _DEFINITIONS


def is_registered(key: object) -> bool:
    return isinstance(key, str) and key in _REGISTRY


def definition(key: object) -> TargetDefinition:
    """The one lookup. Unknown keys raise rather than resolving to anything."""
    validate_key(key)
    found = _REGISTRY.get(key)  # type: ignore[arg-type]
    if found is None:
        raise TargetContractError(f"unknown target key: {key!r}")
    return found


def first_class_field(key: object) -> str | None:
    return definition(key).first_class_field


def environment_owner(name: object) -> str | None:
    """Which registered parameter owns this environment variable, or None if it is free."""
    return _ENVIRONMENT_OWNERS.get(name) if isinstance(name, str) else None


def environment_names() -> tuple[str, ...]:
    return tuple(sorted(_ENVIRONMENT_OWNERS))


def require_free_profile_parameter(key: object) -> TargetDefinition:
    found = definition(key)
    if found.profile_destination == "FIRST_CLASS_FIELD":
        raise TargetContractError(
            f"target {found.key!r} carries semantic_role {found.semantic_role!r} and belongs to "
            f"{found.first_class_field}; it may not also be a free profile parameter"
        )
    if found.profile_destination != FREE_PROFILE_DESTINATION:
        raise TargetContractError(
            f"target {found.key!r} has profile_destination {found.profile_destination!r}; "
            f"only {FREE_PROFILE_DESTINATION} targets may be free profile parameters"
        )
    return found
