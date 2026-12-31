"""
---
Header_Standard: "V1.4"
Title: "Agent C3 Models"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/models.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: >
  Pydantic models for /resolve and /health endpoints. Defines
  ResolveRequest, ResolveResponse, EffectiveLaunch (preview + exec),
  UiSchema (dynamic UI constraints), and HealthResponse.
  Also defines the BL-143 device-neutral physical runtime observation
  contract: PresenceState, ReadinessState, PhysicalEvidence and
  RuntimeObservation (incarnation identity present iff ALIVE), plus the
  host-level HostFacts (driver, kernel) it carries since agent 1.0.12.
DocID: "agent-models-2964-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic"
Phase: "2.9.6.4"
---
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

# === Request Models ===

class ResolveRequest(BaseModel):
    """POST /resolve request body."""
    profile_id: str = Field(..., description="Profile identifier (e.g., 'vllm_qwen32b')")
    overrides: Dict[str, Any] = Field(default_factory=dict, description="Parameter overrides")


# === Response Models ===

class Warning(BaseModel):
    """Structured warning object."""
    model_config = ConfigDict(populate_by_name=True)

    code: str = Field(..., description="Warning code: CLAMPED, DEPRECATED, etc.")
    field: str = Field(..., description="Field that triggered the warning")
    from_value: Any = Field(..., alias="from", description="Original requested value")
    to_value: Any = Field(..., alias="to", description="Adjusted effective value")
    message: str = Field(..., description="Human-readable explanation")


class Error(BaseModel):
    """Structured error object."""
    code: str = Field(..., description="Error code: BELOW_MIN, FORBIDDEN, etc.")
    field: Optional[str] = Field(None, description="Field that caused the error")
    message: str = Field(..., description="Human-readable explanation")


class ExecBlock(BaseModel):
    """Execution specification - script + argv contract."""
    model_config = ConfigDict(extra="forbid")

    abi_version: str = Field(default="argv_v1", description="ABI version for argv contract")
    argv_order: List[str] = Field(..., description="Parameter order in argv")
    script_name: str = Field(..., description="Script filename (without path, scripts_dir from Router config)")
    argv: List[str] = Field(..., description="Positional arguments for script")


class PreviewBlock(BaseModel):
    """Human-readable preview for UI."""
    profile_id: str
    runtime: str
    requested: Dict[str, Any] = Field(default_factory=dict)
    effective: Dict[str, Any] = Field(default_factory=dict)
    runtime_expansion: Dict[str, Any] = Field(default_factory=dict)
    flags_human: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class EffectiveLaunch(BaseModel):
    """Combined preview + exec output."""
    preview: PreviewBlock
    exec: ExecBlock


# === UI Schema Models (C3-3: Agent delivers allowed lists, UI stays dumb) ===

class UiConstraint(BaseModel):
    """Single parameter constraint for UI — always delivers allowed list."""
    type: str = Field(..., description="numeric, values, or enum")
    allowed: list = Field(..., description="Allowed values — UI renders this directly as dropdown")


class UiSchema(BaseModel):
    """UI projection of spec — NOT the spec itself."""
    overridables: List[str] = Field(..., description="Which parameters can be overridden")
    constraints: Dict[str, UiConstraint] = Field(..., description="Per-parameter allowed values")


class ResolveResponse(BaseModel):
    """POST /resolve response body."""
    validated: bool = Field(..., description="True if launch can proceed")
    errors: List[Error] = Field(default_factory=list)
    warnings: List[Warning] = Field(default_factory=list)
    effective_launch: Optional[EffectiveLaunch] = Field(None, description="Only present if validated=True")
    ui_schema: Optional[UiSchema] = Field(None, description="Dynamic UI constraints from spec")


# === Runtime Models ===

class _Heavy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, revalidate_instances="always",
                              allow_inf_nan=False)

    profile_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class _Productive(_Heavy):
    namespace: Literal["productive"]


class HeavyStart(_Productive):
    profile_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile_bundle_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    overrides: dict[Literal["kv_cache_budget"], int | float] = Field(default_factory=dict)
    effective: dict[str, Any]


class HeavyStop(_Productive):
    expected_instance_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class TrialStart(_Heavy):
    namespace: Literal["trial"]
    profile_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_session_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_bundle_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_launch: str = Field(pattern=r"^[0-9a-f]{64}$")
    device_id: str = Field(min_length=1, max_length=256)
    client_id: str = Field(min_length=1, max_length=256)


class TrialStop(_Heavy):
    namespace: Literal["trial"]
    profile_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
    expected_instance_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_session_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_bundle_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class TrialGuard(BaseModel):
    """Last local D10 evidence. Times use the Device monotonic clock."""

    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)

    operation: str = Field(pattern=r"^[0-9a-f]{32}$")
    candidate_session_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_bundle_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    instance_id: str | None = Field(pattern=r"^[0-9a-f]{64}$")
    phase: Literal["pending", "guarded", "unresolved", "exited", "aborted", "recovered"]
    trigger: Literal["pressure", "reading", "progress", "dispatch", "ownership", "caps", "parent", "record"] | None
    intervention: Literal["none", "verifying", "attempted", "acknowledged", "unresolved"]
    started_ms: int = Field(ge=0, lt=2**63)
    sampled_ms: int = Field(ge=0, lt=2**63)
    updated_ms: int = Field(ge=0, lt=2**63)
    tripped_ms: int | None = Field(ge=0, lt=2**63)
    trigger_available_kib: int | None = Field(default=None, ge=0, lt=2**63)
    trigger_free_kib: int | None = Field(default=None, ge=0, lt=2**63)
    intervention_ms: int | None = Field(ge=0, lt=2**63)
    samples: int = Field(ge=0, lt=2**63)
    consecutive_samples: int = Field(ge=1, le=65536)
    available_kib: int = Field(ge=0, lt=2**63)
    free_kib: int = Field(ge=0, lt=2**63)
    poll_seconds: int = Field(ge=1, le=65536)
    available_floor_gib: int = Field(ge=1, le=65536)
    free_floor_gib: int = Field(ge=1, le=65536)
    free_available_ceiling_gib: int = Field(ge=1, le=65536)


class TrialGuardEvidence(BaseModel):
    guard: TrialGuard
    fresh: bool


class HeavyResult(BaseModel):
    outcome: Literal["STARTED", "OFF"]
    instance_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class TrialAssignment(BaseModel):
    state: Literal["UNKNOWN", "EMPTY", "ASSIGNED"] = "UNKNOWN"
    session_id: str | None = None
    bundle_id: str | None = None
    profile_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
    profile_revision: str | None = None
    expected_launch: str | None = None


class LiveHeavy(BaseModel):
    # Only the state route consumes this inspection fact. Keep the wire DTO stable.
    _live_revision: str | None = PrivateAttr(default=None)

    namespace: Literal["productive", "trial"]
    container_name: str = Field(pattern=r"^(vllm|trt)_[A-Za-z0-9_.-]{1,250}$")
    profile_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$")
    instance_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_id: str | None = None
    bundle_id: str | None = None


class RuntimeState(BaseModel):
    """Support is unconditional. This sample never authorizes a mutation."""
    version: Literal[2] = 2
    operations: dict[str, list[str]] = {
        "productive": ["heavy.start.bound", "heavy.stop.expected_instance"],
        "trial": ["heavy.stop.expected_instance", "heavy.start.bound", "trial.describe"],
        "service": ["ollama.start.exclusive", "ollama.stop", "ollama.status", "ollama.models"],
        "workload": ["workload.observe"],
    }
    occupancy: Literal["UNKNOWN", "FREE", "OLLAMA", "PRODUCTIVE", "TRIAL", "PENDING", "CONFLICT"] = "UNKNOWN"
    ollama: Literal["UNKNOWN", "ACTIVE", "PENDING", "INACTIVE", "ABSENT"] = "UNKNOWN"
    trial: TrialAssignment = Field(default_factory=TrialAssignment)
    live: list[LiveHeavy] = Field(default_factory=list)
    live_complete: bool = False


class ContainerStatusResponse(BaseModel):
    """GET /runtime/container/{name}/running response.

    COMPATIBILITY ONLY. A bool cannot express uncertainty and carries no
    incarnation identity, so this endpoint collapses "not there" and "could not
    tell" into the same False. It is NOT a legal BL-143 reconciliation observer;
    reconcilers use RuntimeObservation. The Router no longer calls it; the
    route stays unchanged for any other client of the Agent API.
    """
    name: str
    running: bool


class OllamaActionResponse(BaseModel):
    """Ollama v2 start and independent stop response."""
    success: bool
    message: str


class OllamaStatusResponse(BaseModel):
    """GET /runtime/ollama/status response."""
    active: bool
    status: str = Field(..., description="Raw systemctl output (active, inactive, failed, ...)")


class OllamaModelsResponse(BaseModel):
    """GET /runtime/ollama/models response."""
    models: List[Dict[str, Any]] = Field(default_factory=list)
    reachable: bool


# === Physical Runtime Observation ===
#
# Device-neutral observation contract. Field names and enum values carry NO
# runtime-technology vocabulary (no docker/container/systemd/spark): the same
# DTO must describe a workload observed by any future device backend. The
# Docker adapter that produces it lives behind platform/linux/container_inspector.


class PresenceState(str, Enum):
    """Whether a live incarnation of the workload physically exists.

    ALIVE          — a live incarnation exists AND was identified.
    ABSENT         — proven not to exist as a live incarnation (the probe
                     succeeded and said so, or proved the workload is unknown).
    INDETERMINATE  — the observer could not establish either. This is the ONLY
                     legal answer for probe failure, timeout, non-zero exit and
                     malformed output. Absence is never inferred from failure.
    """

    ALIVE = "ALIVE"
    ABSENT = "ABSENT"
    INDETERMINATE = "INDETERMINATE"


class ReadinessState(str, Enum):
    """Whether the workload is able to serve.

    Readiness is an INDEPENDENT axis and is never derived from presence: a live
    incarnation may be unable to serve, and readiness of an absent workload is
    unknown, not negative. Establishing READY/NOT_READY requires a dedicated
    readiness probe, which this AP does not introduce — the Docker observer
    therefore always reports INDETERMINATE, and the field exists so consumers
    bind to the final shape now.
    """

    READY = "READY"
    NOT_READY = "NOT_READY"
    INDETERMINATE = "INDETERMINATE"


class PhysicalEvidence(BaseModel):
    """Why the observer concluded what it concluded.

    facts: raw physical observations, probe-defined keys, all values strings and
    truncated. Machine-readable-ish, never parsed for the verdict — the verdict
    is already in `presence`.
    diagnostic: human-readable reason. ALWAYS populated for INDETERMINATE, so an
    uncertain observation can never be silent about its cause.
    """

    facts: Dict[str, str] = Field(
        default_factory=dict,
        description="Raw probe observations (probe-defined keys, truncated string values)",
    )
    diagnostic: Optional[str] = Field(
        default=None,
        description="Human-readable reason; always set when presence is INDETERMINATE",
    )


class HostFact(BaseModel):
    """One host-level fact read on the device: a value together with the local
    channel it was read from, or an explicit reason it could not be read.

    Invariant (enforced below): a value counts only when it was SUPPLIED —
    named in `model_fields_set`, not blank — together with its source and
    without an unavailable reason. Anything else is unavailable, with a
    reason, and carries no value: a defaulted field is never presented as
    observed and a value is never guessed.
    """

    value: Optional[str] = Field(
        default=None,
        description="The fact as the device reported it; null whenever unavailable",
    )
    source: Optional[str] = Field(
        default=None,
        description="The device-local channel the value was read from",
    )
    unavailable_reason: Optional[str] = Field(
        default=None,
        description="Why there is no value; always set when value is null",
    )

    @model_validator(mode="after")
    def _observed_or_unavailable(self) -> "HostFact":
        supplied = {
            name
            for name in ("value", "source", "unavailable_reason")
            if name in self.model_fields_set and (getattr(self, name) or "").strip()
        }
        if supplied >= {"value", "source"} and "unavailable_reason" not in supplied:
            return self
        if "unavailable_reason" not in supplied:
            self.unavailable_reason = (
                "a value without its source is not an observation"
                if "value" in supplied
                else "no value was reported"
            )
        self.value = None
        return self


class HostFacts(BaseModel):
    """Facts about the host the workload runs on, not about the workload.

    Both change only with a reboot, so the producer may read them once per
    process. A producer that never supplies them leaves both unavailable.
    """

    driver_version: HostFact = Field(
        default_factory=HostFact,
        description="Accelerator (GPU) driver version",
    )
    kernel: HostFact = Field(
        default_factory=HostFact,
        description="Running kernel release",
    )


class RuntimeObservation(BaseModel):
    """GET /runtime/workload/{name}/observation response — one typed physical
    observation of one workload at one instant.

    Invariant (enforced below): both identities are present IFF presence is
    ALIVE. A claim of ALIVE that carries no identity is NOT a weaker ALIVE,
    it is INDETERMINATE: without identity the observer cannot tell one
    incarnation from its replacement, which is the whole point of the contract.

    `host_facts` arrived with agent 1.0.12. It describes the host, not the
    workload, so it is reported whatever the presence verdict is.
    """

    workload_name: str = Field(..., description="Name the observation was requested for")
    presence: PresenceState
    instance_id: Optional[str] = Field(
        default=None,
        description=(
            "Opaque incarnation identity. Present iff presence is ALIVE. Compared "
            "by exact equality only — never parsed, never ordered. Stable for the "
            "life of one incarnation and DIFFERENT after a recreate, which is how "
            "a restart is distinguished from an uninterrupted run. A name or a "
            "port is never an identity: both survive a recreate."
        ),
    )
    artifact_id: Optional[str] = Field(
        default=None,
        description=(
            "Content-addressed identity of the artifact this incarnation was "
            "created from. Present iff presence is ALIVE. Compared by exact "
            "equality only. Orthogonal to instance_id: a recreate changes the "
            "incarnation while the artifact stays the same, and a rebuild "
            "changes the artifact while the name does not, so only this field "
            "answers whether what is running is what was meant to run. The "
            "Docker backend supplies the image id (`sha256:...`); the field "
            "name stays backend-neutral because the DTO must survive a device "
            "that has no images."
        ),
    )
    readiness: ReadinessState = Field(
        default=ReadinessState.INDETERMINATE,
        description="Independent readiness axis; never derived from presence",
    )
    physical_evidence: PhysicalEvidence = Field(default_factory=PhysicalEvidence)
    host_facts: HostFacts = Field(
        default_factory=HostFacts,
        description="Host-level facts (driver, kernel); each observed or unavailable with a reason",
    )
    observed_at: str = Field(..., description="ISO-8601 UTC instant the probe returned")

    @model_validator(mode="after")
    def _enforce_identity_invariant(self) -> "RuntimeObservation":
        """Structurally guarantee `instance_id and artifact_id present iff ALIVE`.

        Demotes rather than raises, on both ends of the wire: the producer must
        never emit a nonsense observation, and the Router parsing one must not
        crash on it. Demotion is recorded in the diagnostic, so it is visible,
        not silent. Both identities are named in one reason when both are
        missing, so the diagnostic says what is actually wrong rather than
        reporting the first failure and hiding the second.

        F157-01: an identity counts only when it is in `model_fields_set` —
        a defaulted field is never presented as observed. The Router mirror
        uses the same set to tolerate an OLDER agent omitting `artifact_id`;
        this side is the producer, so its own omission is never tolerated.
        `host_facts` carries the same guard per fact (`HostFact`).
        """
        if self.presence is PresenceState.ALIVE:
            missing = [
                label
                for label, name in (
                    ("incarnation identity", "instance_id"),
                    ("artifact identity", "artifact_id"),
                )
                if name not in self.model_fields_set
                or not (getattr(self, name) or "").strip()
            ]
            if missing:
                self.presence = PresenceState.INDETERMINATE
                self.instance_id = None
                self.artifact_id = None
                self.physical_evidence = self.physical_evidence.model_copy(
                    update={
                        "diagnostic": _with_reason(
                            self.physical_evidence.diagnostic,
                            f"ALIVE without {' and '.join(missing)} is not a "
                            "legal observation",
                        )
                    }
                )
        else:
            if self.instance_id is not None:
                self.instance_id = None
            if self.artifact_id is not None:
                self.artifact_id = None
        return self


def _with_reason(existing: Optional[str], reason: str) -> str:
    """Append a reason without discarding one already recorded."""
    return f"{existing}; {reason}" if existing else reason


def new_observation(
    workload_name: str,
    presence: PresenceState,
    instance_id: Optional[str] = None,
    facts: Optional[Dict[str, str]] = None,
    diagnostic: Optional[str] = None,
    readiness: ReadinessState = ReadinessState.INDETERMINATE,
    artifact_id: Optional[str] = None,
) -> RuntimeObservation:
    """Build an observation, stamping observed_at. Shared by every producer so
    the timestamp format is decided in exactly one place.

    `artifact_id` is keyword-last rather than beside `instance_id`: every
    existing caller passes the earlier arguments positionally, and reordering
    them would silently rebind those calls.
    """
    return RuntimeObservation(
        workload_name=workload_name,
        presence=presence,
        instance_id=instance_id,
        artifact_id=artifact_id,
        readiness=readiness,
        physical_evidence=PhysicalEvidence(facts=facts or {}, diagnostic=diagnostic),
        observed_at=datetime.now(UTC).isoformat(),
    )


# === Health Models ===

class HealthResponse(BaseModel):
    """GET /health response."""
    status: str = Field(..., description="healthy or degraded")
    version: str = Field(..., description="Agent version")
    specs_path: str = Field(..., description="Path to specs directory")
    specs_count: int = Field(..., description="Number of specs found")


class InfoResponse(BaseModel):
    """GET /info response — three-source deployment inventory. Every field is
    nullable: a source absent in dev (no deployed layout) yields null, never 500.
    No status field (liveness lives on /health)."""
    agent_version: Optional[str] = None
    profile_bundle_version: Optional[str] = None
    # Content identity of the linked profile release. The deploy
    # asks for exactly this after a profiles-only flip; null means the release
    # predates the field, which the caller must treat as "cannot verify" rather
    # than as a mismatch.
    profile_bundle_id: Optional[str] = None
    release_id: Optional[str] = None
    platform: Optional[str] = None
    target_type: Optional[str] = None
    client_id: Optional[str] = None
    agent_id: Optional[str] = None
    device_id: Optional[str] = None
    device_name: Optional[str] = None


# === Profile Inventory Models ===

class ProfileInventoryIssueCode(str, Enum):
    """The closed set of reasons a Spec file did not become an inventory entry.

    Closed on purpose. A caller decides what to do about an incomplete
    inventory by branching on these values, so a new reason is a deliberate
    edit here and never free text arriving from a log line.
    """

    SPEC_UNREADABLE = "SPEC_UNREADABLE"
    SPEC_INVALID = "SPEC_INVALID"
    DUPLICATE_PROFILE_ID = "DUPLICATE_PROFILE_ID"
    INVENTORY_UNAVAILABLE = "INVENTORY_UNAVAILABLE"


class ProfileInventoryIssue(BaseModel):
    """One file this agent holds that it could not turn into an entry."""

    code: ProfileInventoryIssueCode = Field(
        ..., description="Closed-set reason this file yielded no entry"
    )
    spec_file: str = Field(
        ...,
        description=(
            "File name the reason is about. For INVENTORY_UNAVAILABLE it is "
            "the directory that could not be listed, because that is the thing "
            "which could not be read."
        ),
    )
    profile_id: Optional[str] = Field(
        default=None,
        description=(
            "Canonical profile.id, present only when the file yielded one and "
            "was still refused — a duplicate is the case that has both."
        ),
    )


class InstalledProfile(BaseModel):
    """One profile this agent could launch from what it holds right now."""

    profile_id: str = Field(
        ...,
        description=(
            "Canonical profile.id from the Spec. Never the file stem and never "
            "an alias: the file name is a storage detail and an alias is a "
            "second name for the same thing, so neither is an identity."
        ),
    )
    profile_revision: Optional[str] = Field(
        default=None,
        description=(
            "metadata.profile_revision as the Spec carries it. Null means "
            "this agent cannot name the version it holds — the Spec states no "
            "revision, or states one that is not readable as a string. The "
            "profile is installed either way: presence and "
            "revision-verifiability are separate facts."
        ),
    )


class ProfilesResponse(BaseModel):
    """GET /profiles response — what this agent could launch right now.

    Read-only observation of files on this device. It reports; it decides
    nothing. Nothing in this response is an input to any permission, trust or
    admission decision, here or in any caller.

    FAIL-CLOSED READING. `inventory_complete` is false as soon as anything at
    all was refused, and a false value changes what absence means: a
    profile_id missing from `profiles` is then NOT evidence that this agent
    lacks it, only that this pass could not account for everything it holds.
    A caller may treat absence as absence only while `inventory_complete` is
    true.
    """

    profile_bundle_id: Optional[str] = Field(
        default=None,
        description=(
            "Content identity of the linked profile release, as /info reports "
            "it. Null means this agent cannot name the release it is serving."
        ),
    )
    inventory_complete: bool = Field(
        ...,
        description=(
            "True only when every file was accounted for and `issues` is "
            "empty. False means absence from `profiles` proves nothing."
        ),
    )
    profiles: List[InstalledProfile] = Field(
        default_factory=list,
        description="Installed profiles, ordered by profile_id.",
    )
    issues: List[ProfileInventoryIssue] = Field(
        default_factory=list,
        description=(
            "Every file that yielded no entry, and why. No file is ever "
            "dropped without appearing here."
        ),
    )
