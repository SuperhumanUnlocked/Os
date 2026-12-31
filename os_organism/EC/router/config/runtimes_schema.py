"""Pydantic models for runtime configuration: Spark agent, Ollama runtime,
Heavy Slot profiles and state machine types.
"""

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field

from os_organism.config.models import RuntimeTargetConfig

#: The reconciler's two status vocabularies, closed on the wire.
#:
#: Spelled here as `Literal` rather than imported as
#: `EC.profiles.contracts.ClientSyncStatus` / `ProfileSyncStatus`, and NOT
#: because a restated list is better: it is worse, and it is pinned against the
#: enums by `tests/test_client_deploy.py::TestTheDeployStatusVocabularyIsClosed`
#: so the two cannot drift. The import would make this module a foreign
#: consumer of the `os_organism/EC/profiles/` capability root, which is a
#: cross-capability production edge requiring a reviewed disposition in
#: `E3/quality/tests/test_consumer_containment.py` — an E3-owned decision, and
#: a wide one to take for two response fields. A test-side import costs
#: nothing: the containment graph skips test modules.
ClientSyncStatusLiteral = Literal[
    "ACTIVATED",
    "UNCHANGED",
    "UNREACHABLE",
    "DEPLOYMENT_BUSY",
    "DEPLOY_IN_PROGRESS",
    "ACTIVATION_REFUSED",
    "INVALID_RELEASE_ROLLED_BACK",
    "ROLLBACK_FAILED",
    "ACTIVATION_UNVERIFIED",
    "UNBOUND",
    "REFUSED",
    "PROVISIONING_REQUIRED",
    "PROFILE_COMPLETION_REQUIRED",
    "NOT_PRODUCTION_ROOT",
    "NOT_STATE_ROOT_REGISTRY",
    "FAILED",
]

ProfileSyncStatusLiteral = Literal[
    "SYNCED",
    "UNCHANGED",
    "ACTIVATION_UNVERIFIED",
    "DEGRADED",
    "FAILED",
    "REGISTRY_COMMITTED_PROFILE_SYNC_FAILED",
]


class HeavyState(str, Enum):
    """
    Heavy Slot states.

    State Machine:
    STOPPED → STARTING → CHECKING → WARMING → READY
                                               ↓
    STOPPED ← STOPPING ←───────────────────────┘
        ↑
      ERROR ← (any failure)

    RUNNING is the re-acquisition state: a runtime this Router
    did NOT start, verified alive and attached at startup. It is deliberately
    NOT READY — this process never ran the health poll or the warmup for that
    incarnation, so claiming READY would assert a check nobody performed.
    Readiness for an attached runtime is a separate axis (see ControlState's
    companion readiness field on RuntimeManager).
    """
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    CHECKING = "CHECKING"
    WARMING = "WARMING"
    READY = "READY"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    ERROR = "ERROR"


class ControlState(str, Enum):
    """Whether this Router knows what it controls — a SCOPE-GLOBAL fact.

    Deliberately explicit and never derived from _active_task: a task field
    answers "is something running in this process", which is a different
    question from "do I know the physical truth of the Heavy scope".

    RECONCILING   — startup reconciliation has not concluded. The initial
                    value, and the value that survives a reconciliation that
                    crashed: it blocks rather than inventing certainty.
    CONTROLLED    — the scope was fully resolved. Either exactly one runtime
                    was verified alive and attached, or every row was
                    conclusively not-alive.
    UNRESOLVED    — the scope could not be resolved: an inconclusive
                    observation, a failed write, more than one live runtime,
                    or a row that would not project. Nothing is published.
    """

    RECONCILING = "RECONCILING"
    CONTROLLED = "CONTROLLED"
    UNRESOLVED = "UNRESOLVED"


class OllamaModelConfig(BaseModel):
    id: str = Field(..., description="Model ID (e.g., 'qwen2.5:32b')")
    display: str = Field(..., description="Display name for UI")


class OllamaConfig(BaseModel):
    type: Literal["always_on"] = Field(default="always_on")
    endpoint: str = Field(..., description="Ollama API endpoint")
    health_url: str = Field(..., description="Health check URL")
    models: list[OllamaModelConfig] = Field(default_factory=list, description="Curated model list")


class WarmupConfig(BaseModel):
    prompt: str = Field(
        ..., min_length=1, description="Registry-owned warmup prompt"
    )
    max_tokens: int = Field(
        ..., strict=True, ge=1, description="Registry-owned max tokens for warmup"
    )
    timeout_sec: int = Field(
        ..., strict=True, ge=1, description="Registry-owned warmup timeout"
    )


class HealthConfig(BaseModel):
    backoff_sec: list[int] = Field(
        default_factory=lambda: [1, 1, 2, 3, 5, 8, 10, 10, 10, 10, 10, 10],
        description="Backoff intervals in seconds"
    )
    timeout_sec: int = Field(default=300, description="Hard timeout for health check phase")


class ProfileConfig(BaseModel):
    id: str = Field(..., description="Unique profile identifier")
    runtime: Literal["vllm", "tensorrt"] = Field(..., description="Runtime type")
    display: str = Field(..., description="Display name for UI")
    model_name: str = Field(..., description="Actual model name for API calls")
    endpoint: str = Field(..., description="API endpoint when running")
    health_url: str = Field(..., description="Health check URL")
    container_name: str = Field(..., description="Docker container name")
    start_script: str = Field(..., description="Start script filename")
    stop_script: str = Field(..., description="Stop script filename")
    max_seq_len: int = Field(
        ..., strict=True, ge=1,
        description="Registry-owned max sequence length for truncation budget",
    )
    warmup: WarmupConfig = Field(..., description="Registry-owned warmup settings")
    # Worker eligibility has ONE source, the Registry's `worker_capable`
    # column (BL-157 AP-3B, F152-15). The retired `capabilities` flags
    # (`openai_chat`, `openai_models`, `json_mode`, and `tools`, which
    # contradicted `worker_capable`) are no longer projected.
    worker_capable: bool = Field(
        ..., strict=True, description="Registry-owned worker eligibility"
    )
    # The qualified request-time temperature (Registry `default_temperature`).
    # None when the row states none; heavy chat then keeps its own default.
    default_temperature: Optional[float] = Field(
        default=None, ge=0.0, le=2.0,
        description="Registry-owned default sampling temperature",
    )
    # The qualified output budget (Registry `default_max_tokens`). None when
    # the row states none; heavy chat then keeps its own default (BL-157 AP-4-pre).
    default_max_tokens: Optional[int] = Field(
        default=None, ge=1,
        description="Registry-owned default max_tokens per request",
    )


class HeavyConfig(BaseModel):
    type: Literal["exclusive_slot"] = Field(default="exclusive_slot")
    health_defaults: HealthConfig = Field(default_factory=HealthConfig, description="Default health settings")
    profiles: list[ProfileConfig] = Field(default_factory=list, description="Available profiles")


class RuntimesContainerConfig(BaseModel):
    ollama: OllamaConfig = Field(..., description="Ollama runtime settings")
    heavy: HeavyConfig = Field(..., description="Heavy slot settings")


class RuntimesConfig(BaseModel):
    """Root of the Multi-Runtime config, built by ``load_from_registry``.

    The ``runtimes.yaml`` source this once described is retired; Registry rows
    plus typed static config are the only producers.
    """
    version: int = Field(default=1, description="Config schema version")
    runtime_target: RuntimeTargetConfig = Field(
        ..., description="Device-neutral runtime-target connectivity"
    )
    runtimes: RuntimesContainerConfig = Field(..., description="Runtime configurations")


# Response wrappers for /api/heavy/* live in dtos/ui/runtime.py;
# HeavyStatusResponse retired (/status uses RuntimeStatusUiDTO). Requests +
# HeavyChatResponse stay here (out of UI-DTO scope; typing is future work).

class HeavyLoadRequest(BaseModel):
    """Request model for POST /api/heavy/load."""
    profile_id: str = Field(..., description="Profile ID to load")
    overrides: dict = Field(default_factory=dict, description="Parameter overrides (e.g., kv_cache_budget)")


#: Heavy chat's own temperature, used only when the request sends none and
#: the active profile states no `default_temperature`.
HEAVY_CHAT_FALLBACK_TEMPERATURE = 0.7
#: Heavy chat's own output budget, used only when the request sends none and
#: the active profile states no `default_max_tokens`.
HEAVY_CHAT_FALLBACK_MAX_TOKENS = 2048


class HeavyChatRequest(BaseModel):
    """Request model for POST /api/heavy/chat.

    `temperature` and `max_tokens` keep their non-Optional API. Whether a
    caller SENT one is read from `model_fields_set`, so an explicit value --
    including 0.0 -- wins, and an omitted one falls back to the profile
    (`effective_temperature`, `effective_max_tokens`).
    """
    messages: list[dict] = Field(..., description="Chat messages")
    temperature: float = Field(
        default=HEAVY_CHAT_FALLBACK_TEMPERATURE, description="Sampling temperature",
    )
    max_tokens: int = Field(
        default=HEAVY_CHAT_FALLBACK_MAX_TOKENS, description="Max tokens to generate",
    )

    def effective_max_tokens(self, profile_default: Optional[int]) -> int:
        """Sent value > the profile's `default_max_tokens` > the fallback."""
        if "max_tokens" in self.model_fields_set:
            return self.max_tokens
        if profile_default is not None:
            return profile_default
        return HEAVY_CHAT_FALLBACK_MAX_TOKENS

    def effective_temperature(self, profile_default: Optional[float]) -> float:
        """Sent value > the profile's `default_temperature` > the fallback."""
        if "temperature" in self.model_fields_set:
            return self.temperature
        if profile_default is not None:
            return profile_default
        return HEAVY_CHAT_FALLBACK_TEMPERATURE


class HeavyChatResponse(BaseModel):
    """Response model for POST /api/heavy/chat."""
    content: str
    model: str
    tokens: dict
    context_trimmed: bool = Field(default=False, description="True if messages were dropped to fit context window")
    messages_dropped: int = Field(default=0, description="Number of messages dropped by truncation")


# === Client profile-bundle redeploy ==================
#
# Operator control models, not UI DTOs: this route is an operator action on a
# device, and `dtos/ui` is the wire contract for the workbench panels. Kept
# here with the other non-UI request/response models rather than widened into
# the UI vocabulary for a surface no panel renders (AP-4 owns that decision).

class ClientDeployRequest(BaseModel):
    """Request model for POST /api/profiles/deploy."""

    client_id: str = Field(
        ..., min_length=1,
        description="The client whose WHOLE profile bundle is redeployed",
    )


class ClientDeployLeg(BaseModel):
    """One client's leg of a reconcile, typed verbatim from the reconciler.

    `status` is closed to the reconciler's `ClientSyncStatus` values, so an
    invalid leg status can no longer reach a client; the wire values are
    unchanged. `ClientSyncStatusLiteral` above says why it is a `Literal` and
    what keeps it from drifting off the enum it mirrors.
    """

    client_id: str
    status: ClientSyncStatusLiteral = Field(
        ..., description="How converging THIS client ended (a leg result)"
    )
    profile_bundle_id: Optional[str] = None
    profile_ids: list[str] = Field(default_factory=list)
    refusals: list[str] = Field(default_factory=list)
    phase: Optional[str] = None
    detail: str = ""


class ClientDeployResponse(BaseModel):
    """Response model for POST /api/profiles/deploy.

    Carries the reconciler's own typed vocabulary — `ProfileSyncStatus` as
    `status`, `ClientSyncStatus` per leg — so a caller branches on closed
    values and never parses `message`.

    `scope` is stated rather than implied: this route redeploys the client's
    COMPLETE profile bundle, which is the only thing the reconciler can do.
    There is no single-profile deploy, and a caller must not read one into it.
    """

    ok: bool = Field(..., description="True iff every leg converged")
    client_id: str
    scope: Literal["client_profile_bundle"] = "client_profile_bundle"
    status: ProfileSyncStatusLiteral = Field(
        ..., description="Outcome of the run as a whole (an aggregate)"
    )
    message: str = ""
    clients: list[ClientDeployLeg] = Field(default_factory=list)
