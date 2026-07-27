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
#   A target says WHAT is being asserted about, its value contract, and whether its
#   evidence binds to a first-class technical_config field or a free profile parameter.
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
    "parser": "technical_config.parser",
    "backend": "technical_config.backend",
    "execution_mode": "technical_config.execution_mode",
})
SEMANTIC_ROLES = tuple(FIRST_CLASS_FIELDS)

# What shape a claim value for this target may take. Closed: an open shape would let the
# same target carry a number in one record and prose in the next.
VALUE_CONTRACTS = ("FRACTION", "POSITIVE_INT", "IDENTIFIER", "IDENTIFIER_SET", "BOOLEAN", "STRUCTURED")

# List-shaped contracts. A runtime that reports two quantization formats must not be
# flattened into one token, so the shape is fixed at definition time.
LIST_VALUE_CONTRACTS = ("IDENTIFIER_SET",)

FREE_PROFILE_DESTINATION = "RUNTIME_PARAMETER"

_KEY_RE = re.compile(r"\A[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\Z")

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
        if self.kind == "RUNTIME_PARAMETER":
            _require(
                bool(self.native_name),
                f"target {self.key}: a RUNTIME_PARAMETER must carry the runtime-native flag name",
            )
        if self.native_name is not None:
            _require(
                self.key.endswith("." + self.native_name),
                f"target {self.key}: native_name {self.native_name!r} must be the key's own name part",
            )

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
    TargetDefinition("vllm.gpu_memory_utilization", "RUNTIME_PARAMETER", "gpu_memory_utilization", None, "RUNTIME_PARAMETER", "FRACTION"),
    TargetDefinition("vllm.max_model_len", "RUNTIME_PARAMETER", "max_model_len", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("vllm.max_num_batched_tokens", "RUNTIME_PARAMETER", "max_num_batched_tokens", None, "RUNTIME_PARAMETER", "POSITIVE_INT"),
    TargetDefinition("vllm.quantization", "RUNTIME_PARAMETER", "quantization", None, "RUNTIME_PARAMETER", "IDENTIFIER"),
    TargetDefinition("trtllm.kv_cache_free_gpu_memory_fraction", "RUNTIME_PARAMETER", "kv_cache_free_gpu_memory_fraction", None, "RUNTIME_PARAMETER", "FRACTION"),
    TargetDefinition("trtllm.max_seq_len", "RUNTIME_PARAMETER", "max_seq_len", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("sglang.mem_fraction_static", "RUNTIME_PARAMETER", "mem_fraction_static", None, "RUNTIME_PARAMETER", "FRACTION"),
    TargetDefinition("sglang.context_length", "RUNTIME_PARAMETER", "context_length", "context_cap", "FIRST_CLASS_FIELD", "POSITIVE_INT"),
    TargetDefinition("runtime.support_status", "SUPPORT", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.known_issue", "DEFECT", None, None, "EVIDENCE_ONLY", "STRUCTURED"),
    TargetDefinition("runtime.quantization_detection", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER_SET"),
    TargetDefinition("model.lineage", "LINEAGE", None, None, "EVIDENCE_ONLY", "STRUCTURED"),
    TargetDefinition("model.quantization_algorithm", "MODEL_CONFIG", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("model_config.quant_algo", "MODEL_CONFIG", "quant_algo", None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("tool_call.carried_by", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
    TargetDefinition("runtime.parser_activation", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER"),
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


_REGISTRY = _build_registry(_DEFINITIONS)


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
