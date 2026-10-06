"""
S0 Registry Data Models — the unified RuntimeInstance dataclass for the
runtime_instances table (55 columns).

Lifecycle states (canonical): OFF, LOADING, RUNNING, ERROR.
Lowercase values are forbidden.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

#: Image repositories whose runtime family has a short operator name. Any
#: other repository is shown as itself (a local build such as `bl052/vllm`
#: must not read like the upstream release it was built from).
_RUNTIME_FAMILY_BY_REPOSITORY = (
    ("nvcr.io/nvidia/tensorrt-llm/release", "TRT-LLM"),
    ("nvcr.io/nvidia/vllm", "vLLM"),
    ("vllm/vllm-openai", "vLLM (upstream)"),
)
RELEASE_UNKNOWN = "release unknown"


def runtime_release(container_image: Optional[str]) -> str:
    """The runtime release a Registry image reference states, or why not.

    Derived ONLY from the stored reference, never from a table of known
    digests or a typed label (BL-157 AP-4-pre):

    - `repo:tag` -> `<family> <tag>` (the tag is what docker resolves);
    - `repo:tag@sha256:...` -> `<family> <tag>`; the digest stays the binding
      launch identity, the tag is the release it was pinned from;
    - `repo@sha256:...` -> `release unknown (<repo>@sha256:<12 hex>)`: a bare
      digest names an image but no release, and none is guessed;
    - nothing stored -> `release unknown`.

    The tag is shown verbatim (`26.09-py3`, `1.3.0rc25.dev2026081200`):
    two builds that differ only in a suffix are two images an operator must
    be able to tell apart before deleting one.
    """
    reference = (container_image or "").strip()
    if not reference:
        return RELEASE_UNKNOWN
    name, _, digest = reference.partition("@")
    repository, tag = name, ""
    if ":" in name.rsplit("/", 1)[-1]:
        repository, _, tag = name.rpartition(":")
    family = next((label for repo, label in _RUNTIME_FAMILY_BY_REPOSITORY if repository == repo), repository)
    if tag:
        return f"{family} {tag}"
    if digest:
        return f"{RELEASE_UNKNOWN} ({repository}@{digest[:19]})"
    return f"{RELEASE_UNKNOWN} ({repository}, no tag)"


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

    Field count matches runtime_instances live schema (55 columns);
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
    # migration 011 once it had no reader left. Downstream
    # DTOs that still carry the NAME -- Router ProfileConfig.max_seq_len,
    # M2 UnifiedProfileDTO.max_seq_len -- are fed from context_ui_max and
    # are UI contracts, not this table's.
    capabilities: str = "{}"                # JSON string
    worker_capable: bool = False

    # --- Canonical launch schema (migration 010) ----------------------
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
    context_max_technical: Optional[int] = None
    context_ui_max: Optional[int] = None
    kv_cache_budget_max_technical: Optional[float] = None
    kv_cache_budget_ui_max: Optional[float] = None
    # The operator DEFAULT — the value a launch uses when nothing is
    # overridden (Agent Spec `defaults.kv_cache_budget`). Distinct from
    # both ceilings above: a tested ceiling is not a default ruling.
    kv_cache_budget_default: Optional[float] = None
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: str = "[]"      # JSON array string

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
    def runtime_release(self) -> str:
        """The release the stored `container_image` states (`runtime_release`)."""
        return runtime_release(self.container_image)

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
