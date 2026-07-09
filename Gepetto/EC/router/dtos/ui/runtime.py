# ---
# Header_Standard: "V1.4"
# Title: "S2 UI DTOs — Runtime Surface"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Dtos.Ui.Runtime"
# FilePath: "Gepetto/EC/router/dtos/ui/runtime.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the S2 runtime/lifecycle surface.
#   RuntimeProfileDTO is the per-profile projection used by
#   `/router/api/profiles` and `/router/api/profiles/{profile_id}`.
#   ClientRuntimeStatusDTO + ActiveProfileDTO compose the per-client
#   read-only view used by `/router/api/clients/{slot_id}/status`.
#   RuntimeStatusUiDTO is the response_model for `/router/api/heavy/status`.
#   HeavyProfileResponse / HeavyProfilesResponse / HeavyLoadResponse /
#   HeavyStopResponse / HeavyResolvePreviewResponse are response wrappers
#   for `/router/api/heavy/*`.
#   OllamaModelResponse / OllamaModelsResponse / OllamaDaemonStartResponse /
#   OllamaDaemonStopResponse / OllamaDaemonStatusResponse cover
#   `/router/api/ollama/*`.
#   EngineInfo / ModelsResponse back `/router/api/models`.
# Version: "0.1.0"
# DocID: "dto-runtime-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""S2 UI DTOs covering the runtime/lifecycle surface."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool


RuntimeStatusLiteral = Literal["OFF", "LOADING", "RUNNING", "ERROR"]
"""Per-profile runtime status (canonicalised uppercase, Migration 007)."""


class ActiveProfileDTO(BaseModel):
    """Sub-DTO for a single per-profile lifecycle entry inside
    :class:`ClientRuntimeStatusDTO`.

    Carries only the fields the UI needs to render a per-profile status
    badge — no governance, no profile parameters. Profile parameters are
    served separately via :class:`RuntimeProfileDTO`.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "profile_id": "vllm-qwen3-8b-fp4",
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:14:08+00:00",
                },
                {
                    "profile_id": "trt-llama-3.1-70b",
                    "runtime_status": "LOADING",
                    "runtime_status_since": "2026-05-03T12:18:42+00:00",
                },
            ]
        }
    )

    profile_id: str
    runtime_status: RuntimeStatusLiteral
    runtime_status_since: str


class RuntimeProfileDTO(BaseModel):
    """Per-profile UI projection of a runtime instance.

    UI-rendering metadata for numeric parameters (`kv_cache_budget`,
    `max_context`, `worker_context`) is delivered as a quadruple
    (`*_ui_value`, `*_min` or `*_limit`, `*_max`, `*_step`). The `*_step`
    values are NOT persisted in the DB — they come from
    :data:`Gepetto.EC.router.ui_param_schema.UI_PARAM_STEPS`.

    `worker_context` uses `worker_context_limit` instead of a min/max
    pair because today the runtime exposes only an upper bound; the
    field name is kept distinct on purpose to surface that asymmetry
    in the contract.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "profile_id": "vllm-qwen3-8b-fp4",
                    "client_id": "internal_2",
                    "runtime": "vllm",
                    "model_id": "qwen3-8b",
                    "model_display_name": "Qwen3 8B",
                    "kv_cache_budget_ui_value": 0.85,
                    "kv_cache_budget_min": 0.10,
                    "kv_cache_budget_max": 0.95,
                    "kv_cache_budget_step": 0.05,
                    "kv_cache_dtype_ui_value": "fp8_e4m3",
                    "kv_cache_dtype_allowed": ["auto", "fp8_e4m3", "fp8_e5m2"],
                    "max_context_ui_value": 32768,
                    "max_context_min": 4096,
                    "max_context_max": 32768,
                    "max_context_step": 1024,
                    "worker_context_ui_value": 8192,
                    "worker_context_limit": 16384,
                    "worker_context_step": 1024,
                    "worker_capable": True,
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:14:08+00:00",
                },
                {
                    "profile_id": "trt-llama-3.1-70b",
                    "client_id": "internal_2",
                    "runtime": "tensorrt",
                    "model_id": "llama-3.1-70b",
                    "model_display_name": "Llama 3.1 70B",
                    "kv_cache_budget_ui_value": 0.90,
                    "kv_cache_budget_min": 0.50,
                    "kv_cache_budget_max": 0.95,
                    "kv_cache_budget_step": 0.05,
                    "kv_cache_dtype_ui_value": "auto",
                    "kv_cache_dtype_allowed": ["auto"],
                    "max_context_ui_value": 16384,
                    "max_context_min": 4096,
                    "max_context_max": 32768,
                    "max_context_step": 1024,
                    "worker_context_ui_value": 0,
                    "worker_context_limit": 0,
                    "worker_context_step": 1024,
                    "worker_capable": False,
                    "runtime_status": "OFF",
                    "runtime_status_since": "2026-05-03T09:02:11+00:00",
                },
            ]
        }
    )

    profile_id: str
    client_id: str

    # Runtime type discriminator + canonical model handle. Both NOT NULL
    # in DB; surfaced here so the UI does not need to infer runtime from
    # the profile_id string. `model_display_name` is the human-readable
    # model name (denormalized from former models table); NULL-tolerant
    # because not every row has it backfilled.
    runtime: str
    model_id: str
    model_display_name: Optional[str]

    # KV-cache budget (fraction of VRAM, 0.0 - 1.0)
    kv_cache_budget_ui_value: float
    kv_cache_budget_min: float
    kv_cache_budget_max: float
    kv_cache_budget_step: float

    # KV-cache dtype (str chosen from allowed list)
    kv_cache_dtype_ui_value: str
    kv_cache_dtype_allowed: List[str]

    # Max context (tokens)
    max_context_ui_value: int
    max_context_min: int
    max_context_max: int
    max_context_step: int

    # Worker context (tokens). Single upper bound, no min — see class docstring.
    worker_context_ui_value: int
    worker_context_limit: int
    worker_context_step: int

    # Worker capability flag (whether this profile can serve worker traffic)
    worker_capable: bool

    # Lifecycle
    runtime_status: RuntimeStatusLiteral
    runtime_status_since: str


class ClientRuntimeStatusDTO(BaseModel):
    """Per-client read-only runtime view for `/router/api/clients/{slot_id}/status`.

    Carries the read-only client metadata the UI needs for display/gating
    (`client_id`, `display_name`) plus the list of currently active profiles
    for that client. Active profiles include any profile in `LOADING`,
    `RUNNING`, or `ERROR` state; `OFF` profiles are not listed.

    No governance fields (`worker_authorized`, `can_start_runtime`, etc.) —
    authorisation decisions stay on S1/M²/MK paths.

    Multi-profile support: `active_profiles` may carry zero, one, or many
    entries — the single-active invariant is a UI state-machine concern,
    not a backend constraint.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "client_id": "internal_2",
                    "display_name": "Spark",
                    "active_profiles": [
                        {
                            "profile_id": "vllm-qwen3-8b-fp4",
                            "runtime_status": "RUNNING",
                            "runtime_status_since": "2026-05-03T12:14:08+00:00",
                        }
                    ],
                },
                {
                    "client_id": "internal_2",
                    "display_name": "Spark",
                    "active_profiles": [],
                },
                {
                    "client_id": "internal_2",
                    "display_name": "Spark",
                    "active_profiles": [
                        {
                            "profile_id": "vllm-qwen3-8b-fp4",
                            "runtime_status": "RUNNING",
                            "runtime_status_since": "2026-05-03T12:14:08+00:00",
                        },
                        {
                            "profile_id": "trt-llama-3.1-70b",
                            "runtime_status": "LOADING",
                            "runtime_status_since": "2026-05-03T12:18:42+00:00",
                        },
                    ],
                },
            ]
        }
    )

    client_id: str
    display_name: Optional[str]
    active_profiles: List[ActiveProfileDTO]


class RuntimeStatusUiDTO(BaseModel):
    """Response model for `GET /router/api/heavy/status`.

    The legacy heavy-slot state machine (lower-case states like
    ``"idle"`` / ``"loading"``) is intentionally NOT mapped onto
    the per-profile `RuntimeStatusLiteral` (uppercase) — these are
    two distinct state machines.

    `state` is kept as `str` rather than `Literal[...]`: the legacy
    heavy state machine is broader than the per-profile one and a
    precise enum here would be a contract tightening that the current
    UI contract did not need to take on.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "state": "running",
                    "active_profile_id": "vllm-qwen3-8b-fp4",
                    "active_runtime": "vllm",
                    "since": "2026-05-03T12:14:08+00:00",
                    "last_error": None,
                    "activity": "serving",
                    "health_checks": {"http_ready": True, "model_loaded": True},
                    "warnings": [],
                },
                {
                    "state": "idle",
                    "active_profile_id": None,
                    "active_runtime": None,
                    "since": "2026-05-03T09:02:11+00:00",
                    "last_error": None,
                    "activity": None,
                    "health_checks": None,
                    "warnings": [],
                },
            ]
        }
    )

    state: str
    active_profile_id: Optional[str]
    active_runtime: Optional[str]
    since: str
    last_error: Optional[str]
    activity: Optional[str]
    health_checks: Optional[dict]
    warnings: List[dict]


# ============================================
# Response wrappers for /router/api/heavy/* endpoints
# ============================================
#
# Field sets are byte-identical to the previous definitions in
# `config/runtimes_schema.py`; the move was a contract-stability
# discipline measure.
#
# `HeavyStatusResponse` was retired because `/api/heavy/status` already
# uses `RuntimeStatusUiDTO` as response_model.
#
# `HeavyLoadRequest` (request body) stays in `runtimes_schema.py` —
# requests are out of UI-DTO scope. `HeavyChatRequest` / `HeavyChatResponse`
# also stay — typing them as DTOs is a future work item.


class HeavyProfileResponse(BaseModel):
    id: str
    runtime: str
    display: str
    model_name: str = Field(..., description="Canonical model ID (e.g. nvidia/Qwen3-8B-FP4). Join key for cross-service profile matching.")
    max_seq_len: int = Field(..., description="Max sequence length (context window) from runtime config.")
    capabilities: dict


class HeavyProfilesResponse(BaseModel):
    """Response model for GET /api/heavy/profiles."""
    profiles: List[HeavyProfileResponse]


class HeavyLoadResponse(BaseModel):
    """Response model for POST /api/heavy/load."""
    ok: bool
    message: str


class HeavyStopResponse(BaseModel):
    """Response model for POST /api/heavy/stop."""
    ok: bool
    was_running: bool
    was_cancelled: bool


class HeavyResolvePreviewResponse(BaseModel):
    """Response model for POST /api/heavy/resolve-preview.

    One shape for all three agent states (ok / agent_down / agent_error),
    disambiguated by `status`. The envelope fields (validated, agent_down,
    errors, warnings, status) are S2-owned. `effective_launch` and `ui_schema`
    are Spark-Agent third-party payloads passed through opaquely: the UI
    reaches into them (effective_launch.preview.effective.*,
    ui_schema.constraints.<key>.allowed). S2 deliberately does NOT model the
    Spark-Agent schema here (third-party contract; BL-064 R3) — hence `dict`,
    not a nested DTO, and no extra="allow".
    """

    validated: bool
    agent_down: bool = False
    status: Literal["ok", "agent_down", "agent_error"]
    errors: List[dict] = Field(default_factory=list)
    warnings: List[dict] = Field(default_factory=list)
    effective_launch: Optional[dict] = None
    ui_schema: Optional[dict] = None

    @classmethod
    def from_agent_payload(cls, payload: dict) -> "HeavyResolvePreviewResponse":
        """Project the Agent /resolve ok-payload into the typed envelope.

        Envelope fields are read from the payload; the two third-party blocks
        pass through untouched (None-safe). Unknown Agent keys are dropped —
        the UI consumes only the fields named here.
        """
        return cls(
            validated=bool(payload.get("validated", False)),
            agent_down=False,
            status="ok",
            errors=list(payload.get("errors") or []),
            warnings=list(payload.get("warnings") or []),
            effective_launch=payload.get("effective_launch"),
            ui_schema=payload.get("ui_schema"),
        )

    @classmethod
    def degraded(
        cls,
        status: Literal["agent_down", "agent_error"],
        code: str,
        message: Optional[str],
    ) -> "HeavyResolvePreviewResponse":
        """Construct a degraded response (Agent unreachable or Agent HTTP error).

        Degraded responses are still HTTP 200 — they are expected preview
        outcomes the UI renders as a degraded state, not transport failures.
        """
        return cls(
            validated=False,
            agent_down=(status == "agent_down"),
            status=status,
            errors=[{"code": code, "message": message}],
            warnings=[],
            effective_launch=None,
            ui_schema=None,
        )


# ---- /router/api/ollama/* response wrappers ----


class OllamaModelResponse(BaseModel):
    id: str
    display: str


class OllamaModelsResponse(BaseModel):
    """Response model for GET /api/ollama/models."""
    models: List[OllamaModelResponse]


class DesiredStateWarning(BaseModel):
    """Non-fatal desired-state persistence warning (BL-102 AP-1).

    Emitted on the stop path when Agent2 stopped the daemon but the desired
    state could not be persisted: the operation succeeded (200) yet desired
    stays 'running'. A machine-readable code, no free text for the UI to parse.
    """
    model_config = ConfigDict(extra="forbid")
    code: Literal["desired_state_persist_failed"]


class OllamaDaemonStartResponse(BaseModel):
    """Response model for POST /api/ollama/start."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["started"]
    # Additive-optional (BL-102 AP-1). Start persists desired='running' BEFORE
    # any Agent2 call and aborts with a typed error on failure, so a successful
    # start never carries a warning; the field exists for response-shape
    # symmetry with stop.
    desired_state_warning: Optional[DesiredStateWarning] = None


class OllamaDaemonStopResponse(BaseModel):
    """Response model for POST /api/ollama/stop."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["stopped"]
    # Additive-optional (BL-102 AP-1). Set when the daemon stopped but
    # desired='stopped' could not be persisted (desired stays 'running').
    desired_state_warning: Optional[DesiredStateWarning] = None


class OllamaDaemonStatusResponse(BaseModel):
    """Response model for GET /api/ollama/status."""
    model_config = ConfigDict(extra="forbid")
    active: StrictBool = Field(..., description="Whether the Ollama daemon is active.")


# ---- /router/api/models response wrappers ----


class EngineInfo(BaseModel):
    """Engine information for /api/models response."""
    id: str = Field(..., description="Unique engine identifier")
    display_name: str = Field(..., description="Human-readable name")
    primary: bool = Field(default=False, description="Primary engine flag for UI")
    available: bool = Field(default=True, description="Availability status")
    backend: Optional[str] = Field(default=None, description="Backend identifier")
    model: Optional[str] = Field(default=None, description="Model name")
    role: Optional[str] = Field(default=None, description="Role descriptor")
    tags: List[str] = Field(default_factory=list, description="Tags for filtering")


class ModelsResponse(BaseModel):
    """Response model for /api/models endpoint."""
    engines: List[EngineInfo] = Field(..., description="List of available engines")
