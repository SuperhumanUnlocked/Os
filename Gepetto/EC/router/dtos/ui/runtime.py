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
#   RuntimeProfileDTO is the read-only per-profile projection used by
#   `/router/api/profiles`, carrying both the lifecycle axis
#   (runtime_status) and the BL-152 deploy axis (deploy_state +
#   deploy_reason, composed from DeployReasonDTO).
#   ClientRuntimeStatusDTO + ActiveProfileDTO compose the per-client
#   read-only view used by `/router/api/clients/{slot_id}/status`.
#   RuntimeStatusUiDTO is the response_model for `/router/api/heavy/status`.
#   HeavyProfileResponse / HeavyProfilesResponse / HeavyLoadResponse /
#   HeavyStopResponse / HeavyRefreshResponse / HeavyResolvePreviewResponse
#   are response wrappers for `/router/api/heavy/*`.
#   OllamaModelResponse / OllamaModelsResponse / OllamaDaemonStartResponse /
#   OllamaDaemonStopResponse / OllamaDaemonStatusResponse cover
#   `/router/api/ollama/*`.
#   EngineInfo / ModelsResponse back `/router/api/models`.
# Version: "0.1.0"
# DocID: "dto-runtime-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic"
# ---

"""S2 UI DTOs covering the runtime/lifecycle surface."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ...core.deploy_state import DeployReason, DeployState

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


class DeployReasonDTO(BaseModel):
    """Why a profile's :class:`DeployState` is what it is.

    `code` is the closed reason (BL-152 D3). `source_code` and `field` are the
    two naming fields a `NOT_GENERATABLE` answer needs to be actionable — the
    generator refusal code or projection error code the producing layer used
    verbatim, and the column it names.

    `None` rather than `""` for both, unlike the internal
    :class:`~Gepetto.EC.router.core.deploy_state.DeployVerdict` this is built
    from: on the wire an absent fact is `null`, and an empty string is a value
    a UI would have to test for separately.
    """

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "code": "REVISION_MATCHES",
                    "source_code": None,
                    "field": None,
                },
                {
                    "code": "REGISTRY_ROW_NOT_GENERATABLE",
                    "source_code": "REQUIRED_FIELD_NULL",
                    "field": "dtype",
                },
            ]
        },
    )

    code: DeployReason
    source_code: Optional[str] = None
    field: Optional[str] = None


class RuntimeProfileDTO(BaseModel):
    """Productive read-only profile and lifecycle facts for the UI.

    Launch override semantics are deliberately absent. Device Agent
    ``/resolve`` owns the sole editable ``kv_cache_budget`` contract.

    Two axes, deliberately separate (BL-152 AP-4). `runtime_status` is the
    per-profile LIFECYCLE axis — is this runtime up right now. `deploy_state`
    is the DEPLOY axis — is the device holding the Spec this Registry row
    describes. A profile can be `OFF` and `DEPLOYED` (startable), or `OFF` and
    `NOT_DEPLOYED` (not startable until the bundle is redeployed), and neither
    axis is derivable from the other.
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
                    "container_image": "nvcr.io/nvidia/vllm:26.07-py3",
                    "runtime_version": "0.11.0",
                    "worker_capable": True,
                    "kv_cache_budget_ui_max": 0.85,
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:14:08+00:00",
                    "deploy_state": "DEPLOYED",
                    "deploy_reason": {
                        "code": "REVISION_MATCHES",
                        "source_code": None,
                        "field": None,
                    },
                },
                {
                    "profile_id": "trt-llama-3.1-70b",
                    "client_id": "internal_2",
                    "runtime": "tensorrt",
                    "model_id": "llama-3.1-70b",
                    "model_display_name": "Llama 3.1 70B",
                    "container_image": (
                        "nvcr.io/nvidia/tensorrt-llm/release:1.3.0rc25"
                    ),
                    "runtime_version": "1.3.0rc25",
                    "worker_capable": False,
                    "kv_cache_budget_ui_max": 0.25,
                    "runtime_status": "OFF",
                    "runtime_status_since": "2026-05-03T09:02:11+00:00",
                    # AC4: an incomplete row stays LISTED and says what is
                    # missing, rather than vanishing from the listing. This is
                    # the "was complete, lost one column" shape.
                    "deploy_state": "NOT_GENERATABLE",
                    "deploy_reason": {
                        "code": "REGISTRY_ROW_NOT_GENERATABLE",
                        "source_code": "REQUIRED_FIELD_NULL",
                        "field": "dtype",
                    },
                },
                {
                    # The OTHER AC4 shape, and the one that used to 500 the
                    # whole listing (BL-152 F152-22): a row staged by
                    # `add-instance` and never completed. It has an id, a
                    # client and a runtime and NOTHING else — every optional
                    # column is null, including the operator ceiling. It is
                    # LISTED, it names the first column to fill, and it is
                    # unstartable by itself alone.
                    "profile_id": "vllm-staged-probe",
                    "client_id": "internal_2",
                    "runtime": "vllm",
                    "model_id": "probe/model",
                    "model_display_name": None,
                    "container_image": None,
                    "runtime_version": None,
                    "worker_capable": False,
                    "kv_cache_budget_ui_max": None,
                    "runtime_status": "OFF",
                    "runtime_status_since": "",
                    "deploy_state": "NOT_GENERATABLE",
                    "deploy_reason": {
                        "code": "REGISTRY_ROW_NOT_GENERATABLE",
                        "source_code": "REQUIRED_FIELD_NULL",
                        "field": "kv_cache_budget_default",
                    },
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

    # --- Which runtime build, verbatim (BL-152 F152-21) ----------------------
    # The container image and the runtime version the Registry row names, RAW:
    # whatever is in the column, never parsed, never split into name and tag,
    # never defaulted. The operator's question is "which build is this profile
    # on", and a UI that derived an answer would be answering a question the
    # Registry alone can answer.
    #
    # Nullable because both columns are (`registry/models.py`): a row staged by
    # `add-instance` carries neither, and `runtime_version` is Spec metadata
    # that a row may legitimately never have had. `null` means the column is
    # empty, which is exactly what the operator needs to see.
    container_image: Optional[str]
    runtime_version: Optional[str]

    # Worker capability flag (whether this profile can serve worker traffic)
    worker_capable: bool

    # Assessment-owned, read-only operator ceiling. This is not a stored UI
    # preference or a launch default; RuntimeLaunch uses it only to bound the
    # optional PROCESS_START selector and Agent /resolve remains final validator.
    #
    # NULLABLE since BL-152 F152-22. The column is nullable in the DB and a row
    # staged by `add-instance` cannot set it at all, so a required `float` here
    # made ONE such row raise inside the mapper and take the WHOLE listing down
    # with a 500 — the opposite of AC4, which exists so that a row that cannot
    # be generated does not vanish from the listing. `null` is the honest
    # reading of an empty column and is NOT coalesced to `0.0`: `0.0` is a real
    # ceiling meaning "no KV budget permitted", and inventing it here would put
    # a fabricated Assessment ruling on the wire. The UI already treats a
    # non-finite ceiling as "no choices to offer".
    kv_cache_budget_ui_max: Optional[float]

    # Lifecycle
    runtime_status: RuntimeStatusLiteral
    runtime_status_since: str

    # --- Deploy axis (BL-152 AP-4) -------------------------------------------
    # Required, no defaults, for the reason the control axis on
    # RuntimeStatusUiDTO has none: a producer that forgot to derive a deploy
    # state must fail loudly here rather than reach the UI as a plausible
    # `DEPLOYED`. Nullable because a row the derivation did not cover — an
    # always-on runtime, or a row that left the Registry between the listing
    # read and the derivation read — has no deploy state, and `null` is the
    # honest way to say so. It is never "unknown": UNVERIFIED says that.
    deploy_state: Optional[DeployState] = Field(
        ...,
        description=(
            "Where this profile stands between its Registry row and its "
            "device: NOT_GENERATABLE | UNVERIFIED | NOT_DEPLOYED | STALE | "
            "DEPLOYED. Derived per request, never stored. null when this row "
            "carries no deploy axis at all."
        ),
    )
    deploy_reason: Optional[DeployReasonDTO] = Field(
        ...,
        description=(
            "Why `deploy_state` is what it is. The UI keys the next operator "
            "action on this code, not on the state. null exactly when "
            "`deploy_state` is null."
        ),
    )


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

    Two axes, deliberately separate (BL-143 AP-3).

    `state` is the heavy-slot lifecycle (`HeavyState`, uppercase:
    STOPPED / STARTING / CHECKING / WARMING / READY / RUNNING /
    STOPPING / ERROR). It is intentionally NOT mapped onto the
    per-profile `RuntimeStatusLiteral` — these are two distinct state
    machines. It stays `str` rather than `Literal[...]`: the heavy
    state machine is broader than the per-profile one and a precise
    enum here would be a contract tightening the UI contract did not
    need to take on.

    `control_state` / `readiness` / `instance_id` and the three `can_*`
    flags are the control axis: what this Router KNOWS it controls, and
    which commands it will therefore accept. They are backend truth that
    the UI renders — never derives. `control_state` in particular is a
    scope-global fact and is not a function of `state`: a RUNNING
    runtime can sit under an UNRESOLVED scope, which is exactly the
    re-acquisition case the third example shows.

    `control_diagnostic` is the reason behind an UNRESOLVED scope and is
    None in every other state. Until BL-143 AP-X it existed only on the
    manager and on the refresh response, so an operator who had not just
    pressed Refresh could see THAT the scope was unresolved and never
    why — the one question the state itself cannot answer.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                # Router-started runtime, scope resolved, serving.
                {
                    "state": "READY",
                    "active_profile_id": "vllm-qwen3-8b-fp4",
                    "active_runtime": "vllm",
                    "since": "2026-05-03T12:14:08+00:00",
                    "last_error": None,
                    "activity": "serving",
                    "health_checks": {"http_ready": True, "model_loaded": True},
                    "warnings": [],
                    "control_state": "CONTROLLED",
                    "readiness": "READY",
                    "instance_id": "vllm-qwen3-8b-fp4@7f3c1a",
                    "can_start": False,
                    "can_stop": True,
                    "can_refresh": True,
                    "control_diagnostic": None,
                },
                # Nothing attached, scope resolved: the only startable case.
                {
                    "state": "STOPPED",
                    "active_profile_id": None,
                    "active_runtime": None,
                    "since": "2026-05-03T09:02:11+00:00",
                    "last_error": None,
                    "activity": None,
                    "health_checks": None,
                    "warnings": [],
                    "control_state": "CONTROLLED",
                    "readiness": "NOT_READY",
                    "instance_id": None,
                    "can_start": True,
                    "can_stop": False,
                    "can_refresh": True,
                    "control_diagnostic": None,
                },
                # Re-acquired at startup: attached and alive, but this process
                # never ran the health poll, so readiness is INDETERMINATE and
                # the scope stayed UNRESOLVED. Start is refused, stop is not.
                {
                    "state": "RUNNING",
                    "active_profile_id": "vllm-qwen3-8b-fp4",
                    "active_runtime": "vllm",
                    "since": "2026-05-03T08:41:52+00:00",
                    "last_error": None,
                    "activity": None,
                    "health_checks": None,
                    "warnings": [],
                    "control_state": "UNRESOLVED",
                    "readiness": "INDETERMINATE",
                    "instance_id": "vllm-qwen3-8b-fp4@2b90de",
                    "can_start": False,
                    "can_stop": True,
                    "can_refresh": True,
                    "control_diagnostic": (
                        "vllm-qwen3-8b-fp4[NO_WRITE_INDETERMINATE]: "
                        "observation request timed out after 10.0s"
                    ),
                },
            ]
        }
    )

    # --- Lifecycle axis (unchanged since BL-051) -----------------------------
    state: str
    active_profile_id: Optional[str]
    active_runtime: Optional[str]
    since: str
    last_error: Optional[str]
    activity: Optional[str]
    health_checks: Optional[dict]
    warnings: List[dict]

    # --- Control axis (BL-143 AP-3) ------------------------------------------
    # Required, no defaults: a control fact the producer forgot to supply must
    # fail loudly here rather than reach the UI as a plausible-looking default.
    control_state: str = Field(
        ...,
        description="Scope-global control state: RECONCILING | CONTROLLED | UNRESOLVED",
    )
    readiness: str = Field(
        ...,
        description=(
            "Readiness axis, independent of control state and of `state`: "
            "READY | NOT_READY | INDETERMINATE"
        ),
    )
    instance_id: Optional[str] = Field(
        ...,
        description="Incarnation identity of the attached runtime, if any",
    )
    can_start: bool = Field(
        ..., description="Backend truth: a start is offerable. Render, never derive."
    )
    can_stop: bool = Field(
        ..., description="Backend truth: a stop is offerable. Render, never derive."
    )
    can_refresh: bool = Field(
        ..., description="Backend truth: a refresh is offerable. Render, never derive."
    )
    control_diagnostic: Optional[str] = Field(
        ...,
        description=(
            "Why the scope is UNRESOLVED, in the Router's own words. None "
            "whenever control_state is not UNRESOLVED."
        ),
    )


# ============================================
# Response wrappers for /router/api/heavy/* endpoints
# ============================================
#
# No `HeavyStatusResponse` here: `/api/heavy/status` already answers with
# `RuntimeStatusUiDTO`.
#
# Request bodies stay in `runtimes_schema.py` — `HeavyLoadRequest` because
# requests are out of UI-DTO scope, `HeavyChatRequest` / `HeavyChatResponse`
# because typing them as DTOs is still open.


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
    """Response model for POST /api/heavy/stop.

    `reason` carries the manager's own account of what the stop did on an
    ``ok: true`` result — notably the unverified stop, where the command was
    issued but the runtime's disappearance could not be confirmed. Optional
    because an ordinary verified stop has nothing to add. A refusal never
    arrives here: ``ok: false`` is a 409 whose detail is the reason.
    """
    ok: bool
    was_running: bool
    was_cancelled: bool
    reason: Optional[str] = Field(
        None,
        description="Manager account of an ok stop (e.g. an unverified stop); None when unremarkable.",
    )


class HeavyRefreshResponse(BaseModel):
    """Response model for POST /api/heavy/refresh.

    Published here rather than beside its endpoint (BL-143 AP-3): the control
    facts it carries are UI contract, and `dtos/ui/` is where the UI contract
    lives. Deliberately NOT the heavy status DTO — `/status` answers with
    :class:`RuntimeStatusUiDTO`, which carries the same control axis as part
    of a full status snapshot; this is the narrower reconcile receipt, and it
    adds `diagnostics`, which status does not carry.
    """

    control_state: str = Field(
        ..., description="RECONCILING | CONTROLLED | UNRESOLVED"
    )
    readiness: str = Field(..., description="READY | NOT_READY | INDETERMINATE")
    attached_profile_id: Optional[str] = Field(
        None, description="Profile currently attached, if any"
    )
    instance_id: Optional[str] = Field(
        None, description="Incarnation identity of the attached runtime, if any"
    )
    diagnostics: List[str] = Field(
        default_factory=list,
        description="One line per observed row, plus the control diagnostic",
    )


class HeavyResolvePreviewResponse(BaseModel):
    """Response model for POST /api/heavy/resolve-preview.

    One shape for all three agent states (ok / agent_down / agent_error),
    disambiguated by `status`. The envelope fields (validated, agent_down,
    errors, warnings, status) are S2-owned. `effective_launch` and `ui_schema`
    are Device-Agent payloads passed through opaquely. RuntimeLaunch consumes
    only `ui_schema.constraints.kv_cache_budget.allowed` as final validation
    context; `effective_launch` remains internal data and has no operator
    presentation. S2 deliberately does NOT model the Device-Agent schema here
    (third-party contract) — hence `dict`, not a nested DTO.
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
    """Non-fatal desired-state persistence warning.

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
    # Additive-optional. Start persists desired='running' BEFORE
    # any Agent2 call and aborts with a typed error on failure, so a successful
    # start never carries a warning; the field exists for response-shape
    # symmetry with stop.
    desired_state_warning: Optional[DesiredStateWarning] = None


class OllamaDaemonStopResponse(BaseModel):
    """Response model for POST /api/ollama/stop."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["stopped"]
    # Additive-optional. Set when the daemon stopped but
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
