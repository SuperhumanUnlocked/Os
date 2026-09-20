# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Data Models"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/models.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unified RuntimeInstance dataclass for S0 Registry."
# DocID: "b1c2d3e4f5a6789012345678901bcdef"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 Registry Data Models — the unified RuntimeInstance dataclass for the
runtime_instances table (60 columns).

Lifecycle states (canonical): OFF, LOADING, RUNNING, ERROR.
Lowercase values are forbidden.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional


class RegistrySemanticError(ValueError):
    """Named sanitized failure for invalid Registry-owned semantic fields."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"REGISTRY_SEMANTIC_ERROR[{field}]: {reason}")


@dataclass(frozen=True, kw_only=True)
class RuntimeInstance:
    """Single source of truth for a runtime profile row.

    PK: runtime_profile_id. Frozen by design — mutations to runtime_status
    happen at the SQL layer (see RegistryStore.update_status), the dataclass
    is a read-only snapshot of DB state.

    Field count matches runtime_instances live schema (60 columns);
    asserted against store._INSTANCE_COLUMNS by the intake writability test.
    """

    # --- Identity -----------------------------------------------------
    runtime_profile_id: str                 # PK, e.g. "vllm-qwen32b-fp4"
    model_id: str                           # denormalized handle (no SQL FK after Phase 5)
    runtime: str                            # "vllm" | "tensorrt" | "ollama" | "sglang"
    device: str                             # "spark" | "proart" | ...
    last_updated: str                       # ISO timestamp
    registered_at: str                      # ISO timestamp

    # --- Provider Binding (NOT NULL since Phase 5 / Migration 005) ---
    client_id: str                          # FK → MK clients.client_id (cross-DB, validated in tooling). Required field.

    # --- Container ----------------------------------------------------
    container_image: Optional[str] = None
    container_name: Optional[str] = None
    runtime_version: Optional[str] = None

    # --- Network ------------------------------------------------------
    endpoint: Optional[str] = None
    health_url: Optional[str] = None
    port: Optional[int] = None

    # --- Lifecycle scripts --------------------------------------------
    start_script: Optional[str] = None
    stop_script: Optional[str] = None

    # --- Capabilities -------------------------------------------------
    # The context ceiling is context_ui_max, below. `max_seq_len` was
    # retained here through AP-2 for backup round-trip and was dropped in
    # migration 011 once it had no reader left (BL-050 AP-X). Downstream
    # DTOs that still carry the NAME -- Router ProfileConfig.max_seq_len,
    # M2 UnifiedProfileDTO.max_seq_len -- are fed from context_ui_max and
    # are UI contracts, not this table's.
    capabilities: str = "{}"                # JSON string
    worker_capable: bool = False

    # --- Canonical launch schema (BL-050 AP-2, migration 010) ---------
    # NULL means UNRECORDED: BL-052 persisted no authoritative evidence
    # for this field on this row, and it must not be inferred from legacy
    # defaults. The parser columns additionally accept the token 'none',
    # which positively states "evidenced to use no parser" — a different
    # fact from UNRECORDED. Token sets live in launch_schema.py.
    #
    # tool_parser replaces the dropped single-slot fc_parser: the frozen
    # manifest carries two orthogonal parser facts per profile, and they
    # genuinely differ (e.g. tool 'hermes' with reasoning 'qwen3').
    model_revision: Optional[str] = None    # artefact revision, evidence identity
    dtype: Optional[str] = None             # compute dtype, e.g. "bfloat16"
    tool_parser: Optional[str] = None       # ∈ launch_schema.PARSER_TOKENS
    reasoning_parser: Optional[str] = None  # ∈ launch_schema.PARSER_TOKENS
    chat_template: Optional[str] = None     # in-container template path
    served_model_name: Optional[str] = None # name the runtime serves under

    # --- KV-cache + Profile-Start -------------------------------------
    # *_max_technical / *_ui_max are bounds (Assessment-Center-written);
    # kv_cache_budget_ui_max is the read-only RuntimeLaunch operator ceiling.
    # *_ui_value / *_ui_min are RETAINED LEGACY columns only: their S2/operator
    # writer is retired, RuntimeLaunch neither reads nor writes them, and they
    # survive so a full Registry backup still round-trips. Historic cap relation:
    # *_ui_min ≤ *_ui_value ≤ *_ui_max ≤ *_max_technical.
    context_max_technical: Optional[int] = None
    context_ui_max: Optional[int] = None
    max_context_ui_value: Optional[int] = None
    max_context_ui_min: Optional[int] = None
    kv_cache_budget_max_technical: Optional[float] = None
    kv_cache_budget_ui_max: Optional[float] = None
    # The operator DEFAULT — the value a launch uses when nothing is
    # overridden (Agent Spec `defaults.kv_cache_budget`). Distinct from
    # both ceilings above: a tested ceiling is not a default ruling.
    kv_cache_budget_default: Optional[float] = None
    kv_cache_budget_ui_value: Optional[float] = None
    kv_cache_budget_ui_min: Optional[float] = None
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: str = "[]"      # JSON array string
    kv_cache_dtype_ui_value: Optional[str] = None  # ∈ kv_cache_dtype_allowed

    # --- Worker Governance --------------------------------------------
    worker_status: Optional[str] = None     # recommended|supported|experimental|paused
    default_max_tokens: Optional[int] = None
    default_temperature: Optional[float] = None
    worker_context_limit: Optional[int] = None     # authoritative cap
    worker_context_ui_value: Optional[int] = None  # ≤ worker_context_limit

    # --- Runtime extras -----------------------------------------------
    cli_flags: str = "{}"                   # JSON object string
    quirks: str = "{}"                      # JSON object string

    # --- Sedcard (denormalized from former models table) --------------
    model_display_name: Optional[str] = None
    model_family: Optional[str] = None
    parameter_count: Optional[str] = None
    quantization: Optional[str] = None
    training_language: Optional[str] = None
    strengths: Optional[str] = None         # JSON array string when populated
    reasoning_depth: Optional[str] = None
    notes: Optional[str] = None
    work_quality: Optional[float] = None
    response_time_avg: Optional[float] = None

    # --- Warmup -------------------------------------------------------
    warmup_prompt: str = "Hi"
    warmup_max_tokens: int = 8
    warmup_timeout_sec: int = 30

    # --- Runtime state (mutated via SQL only, see update_status) ------
    # Canonical states: OFF | LOADING | RUNNING | ERROR.
    # Lowercase values are forbidden.
    runtime_status: str = "OFF"
    runtime_status_since: Optional[str] = None  # ISO timestamp

    # --- Provenance ---------------------------------------------------
    created_via: str = "migration"          # assessment|admin_bootstrap|admin_hotfix|migration
    created_by: Optional[str] = None
    created_at: Optional[str] = None

    @property
    def capabilities_dict(self) -> dict[str, Any]:
        """Return Registry-owned capability flags as a validated mapping."""
        if not self.capabilities:
            return {}
        try:
            value = json.loads(self.capabilities)
        except (json.JSONDecodeError, TypeError):
            raise RegistrySemanticError(
                "capabilities", "must be a JSON object of boolean flags"
            ) from None
        if not isinstance(value, dict) or any(
            not isinstance(key, str) or not isinstance(flag, bool)
            for key, flag in value.items()
        ):
            raise RegistrySemanticError(
                "capabilities", "must be a JSON object of boolean flags"
            )
        return value

    @property
    def cli_flags_dict(self) -> dict[str, Any]:
        """Parse cli_flags JSON to dict. Empty string treated as {}."""
        return json.loads(self.cli_flags) if self.cli_flags else {}

    @property
    def quirks_dict(self) -> dict[str, Any]:
        """Parse quirks JSON to dict. Empty string treated as {}."""
        return json.loads(self.quirks) if self.quirks else {}

    @property
    def kv_cache_dtype_allowed_list(self) -> list[str]:
        """Parse kv_cache_dtype_allowed JSON array to list. Empty string → []."""
        return json.loads(self.kv_cache_dtype_allowed) if self.kv_cache_dtype_allowed else []

    @property
    def profile_display(self) -> str:
        """Composed profile label for logs/debug.

        UI presents model_display_name in stage 3; this composed string is for
        log lines and admin tooling. Falls back to runtime_profile_id when
        model_display_name is missing (e.g. on freshly-bootstrapped rows).
        """
        if self.model_display_name:
            return f"{self.model_display_name} on {self.device} ({self.runtime})"
        return f"{self.runtime_profile_id} on {self.device} ({self.runtime})"
