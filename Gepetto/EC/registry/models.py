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
S0 Registry Data Models.

Unified dataclass for the runtime_instances table:
  - RuntimeInstance: identity + provider binding + container + network + lifecycle
    + capabilities + KV-cache (incl. UI-values + UI-mins) + worker governance
    (incl. worker_context_ui_value) + runtime extras + sedcard (denormalized)
    + warmup + state (incl. runtime_status_since) + provenance (56 columns).

Lifecycle states (canonical, BL-051 AP-2): OFF, LOADING, RUNNING, ERROR.
Lowercase values are forbidden; the migration runner canonicalised the
value set in 007_bl051_runtime_ui_values_and_lifecycle.sql.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True, kw_only=True)
class RuntimeInstance:
    """Single source of truth for a runtime profile row.

    PK: runtime_profile_id. Frozen by design — mutations to runtime_status
    happen at the SQL layer (see RegistryStore.update_status), the dataclass
    is a read-only snapshot of DB state.

    Field count matches runtime_instances live schema v4 (49 columns).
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
    max_seq_len: Optional[int] = None
    capabilities: str = "{}"                # JSON string
    worker_capable: bool = False
    # NOTE: fc_parser currently not backfilled, all rows NULL. Required
    # before production worker-FC use. See Catch-Up backlog (BL-05Z).
    fc_parser: Optional[str] = None         # operator-set: hermes | qwen3_xml | ...

    # --- KV-cache + Profile-Start -------------------------------------
    # *_max_technical / *_ui_max are bounds (Assessment-Center-written).
    # *_ui_value / *_ui_min are UI-chosen state (operator-written via S2).
    # Cap relation: *_ui_min ≤ *_ui_value ≤ *_ui_max ≤ *_max_technical.
    context_max_technical: Optional[int] = None
    context_ui_max: Optional[int] = None
    max_context_ui_value: Optional[int] = None     # NEW BL-051 AP-2
    max_context_ui_min: Optional[int] = None       # NEW BL-051 AP-2
    kv_cache_budget_max_technical: Optional[float] = None
    kv_cache_budget_ui_max: Optional[float] = None
    kv_cache_budget_ui_value: Optional[float] = None  # NEW BL-051 AP-2
    kv_cache_budget_ui_min: Optional[float] = None    # NEW BL-051 AP-2
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: str = "[]"      # JSON array string
    kv_cache_dtype_ui_value: Optional[str] = None  # NEW BL-051 AP-2; ∈ kv_cache_dtype_allowed

    # --- Worker Governance --------------------------------------------
    worker_status: Optional[str] = None     # recommended|supported|experimental|paused
    default_max_tokens: Optional[int] = None
    default_temperature: Optional[float] = None
    worker_context_limit: Optional[int] = None     # authoritative cap
    worker_context_ui_value: Optional[int] = None  # NEW BL-051 AP-2; ≤ worker_context_limit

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
    # Canonical states since BL-051 AP-2: OFF | LOADING | RUNNING | ERROR.
    # Lowercase values are forbidden (migration 007 canonicalised the set).
    runtime_status: str = "OFF"
    runtime_status_since: Optional[str] = None  # NEW BL-051 AP-2; ISO timestamp

    # --- Provenance ---------------------------------------------------
    created_via: str = "migration"          # assessment|admin_bootstrap|admin_hotfix|migration
    created_by: Optional[str] = None
    created_at: Optional[str] = None

    # ------------------------------------------------------------------
    # JSON-typed properties
    # ------------------------------------------------------------------

    @property
    def capabilities_dict(self) -> dict[str, Any]:
        """Parse capabilities JSON to dict. Empty string treated as {}."""
        return json.loads(self.capabilities) if self.capabilities else {}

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

    # ------------------------------------------------------------------
    # Composed display
    # ------------------------------------------------------------------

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
