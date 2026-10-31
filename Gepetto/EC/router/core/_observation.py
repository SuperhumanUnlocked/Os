"""
Typed physical runtime observation — Router client for the Device Agent.

The Router and the Device Agent are separate deployables, so the contract is
MIRRORED here rather than imported: field names, enum values and the
identity invariant are duplicated on purpose and must be changed in lockstep
with `device_agents/app/core/models.py`.
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Dict, Optional

import httpx2
from pydantic import BaseModel, Field, ValidationError, model_validator

from ._agent_helpers import agent_get

# Path template for the Device Agent's reconciliation observer, and the only
# presence path the Router calls: the Agent's boolean
# /runtime/container/{name}/running answers False when its own inspect fails,
# so it cannot tell "gone" from "could not tell" and no Router module uses it.
OBSERVATION_PATH = "/runtime/workload/{name}/observation"


class PresenceState(str, Enum):
    """Whether a live incarnation of the workload physically exists.

    ALIVE          — a live incarnation exists AND was identified.
    ABSENT         — proven to have no live incarnation.
    INDETERMINATE  — could not be established. The ONLY legal answer for any
                     failure to observe. Absence is never inferred from failure.
    """

    ALIVE = "ALIVE"
    ABSENT = "ABSENT"
    INDETERMINATE = "INDETERMINATE"


class ReadinessState(str, Enum):
    """Whether the workload is able to serve — an INDEPENDENT axis, never
    derived from presence."""

    READY = "READY"
    NOT_READY = "NOT_READY"
    INDETERMINATE = "INDETERMINATE"


class PhysicalEvidence(BaseModel):
    """Raw observations plus a human-readable reason. `diagnostic` is always
    populated when presence is INDETERMINATE."""

    facts: Dict[str, str] = Field(default_factory=dict)
    diagnostic: Optional[str] = None


class HostFact(BaseModel):
    """One host-level fact: a value with the device-local channel it was read
    from, or an explicit reason it could not be read.

    Same guard as the Agent side: a value counts only when it was SUPPLIED —
    named in `model_fields_set`, not blank — with its source and without an
    unavailable reason. Anything else is unavailable and carries no value.
    """

    value: Optional[str] = None
    source: Optional[str] = None
    unavailable_reason: Optional[str] = None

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
    """Facts about the host, not the workload (driver, kernel). The Router
    parses them and decides nothing on them."""

    driver_version: HostFact = Field(default_factory=HostFact)
    kernel: HostFact = Field(default_factory=HostFact)


class RuntimeObservation(BaseModel):
    """One typed physical observation of one workload at one instant.

    Invariant: both identities are present IFF presence is ALIVE.

    `artifact_id` is absent from an agent older than 1.0.9, which validates to
    None here and demotes nothing: an older agent is not a broken agent, and the
    Router must keep working against one.

    `host_facts` is absent from an agent older than 1.0.12; it then defaults to
    both facts unavailable, which touches neither presence nor identity.
    """

    workload_name: str
    instance_id: Optional[str] = Field(
        default=None,
        description=(
            "Opaque incarnation identity, present iff ALIVE. Exact-comparison "
            "only. Differs after a recreate, which is how the Router tells a "
            "restarted workload from one that never stopped. A name or a port "
            "is never an identity."
        ),
    )
    artifact_id: Optional[str] = Field(
        default=None,
        description=(
            "Content-addressed identity of the artifact the incarnation was "
            "created from, present iff ALIVE. Exact-comparison only. Answers "
            "the question instance_id cannot: whether what is running is what "
            "was meant to run. None from an agent older than 1.0.9."
        ),
    )
    presence: PresenceState
    readiness: ReadinessState = ReadinessState.INDETERMINATE
    physical_evidence: PhysicalEvidence = Field(default_factory=PhysicalEvidence)
    host_facts: HostFacts = Field(default_factory=HostFacts)
    observed_at: str

    @model_validator(mode="after")
    def _enforce_identity_invariant(self) -> "RuntimeObservation":
        """Demote, never raise. An Agent claiming ALIVE without an identity has
        told us something unusable, and the Router's answer to unusable is
        INDETERMINATE — not a crash, and emphatically not ABSENT.

        The two identities are NOT treated alike here, and the difference from
        the Agent-side invariant is deliberate.

        `instance_id` is required of every agent that ever spoke this contract,
        so its absence is a broken payload.

        `artifact_id` arrived with agent 1.0.9. An older agent simply omits the
        key, and omission is a fact about the agent, not about the workload:
        demoting for it would turn every healthy runtime behind a 1.0.8 agent
        INDETERMINATE, which is precisely the wrong-"absent" tear-down this
        contract exists to prevent. So an omitted `artifact_id` leaves presence
        untouched, while an agent that DID send the field and sent it blank is
        making a claim it cannot support, and that still demotes. `model_fields_set`
        is what separates "never mentioned" from "mentioned as nothing".
        """
        if self.presence is PresenceState.ALIVE:
            reason = None
            if not (self.instance_id or "").strip():
                reason = "ALIVE without incarnation identity is not a legal observation"
            elif (
                "artifact_id" in self.model_fields_set
                and not (self.artifact_id or "").strip()
            ):
                reason = "ALIVE without artifact identity is not a legal observation"
            if reason is not None:
                self.presence = PresenceState.INDETERMINATE
                self.instance_id = None
                self.artifact_id = None
                existing = self.physical_evidence.diagnostic
                self.physical_evidence = self.physical_evidence.model_copy(
                    update={"diagnostic": f"{existing}; {reason}" if existing else reason}
                )
        else:
            if self.instance_id is not None:
                self.instance_id = None
            if self.artifact_id is not None:
                self.artifact_id = None
        return self


def indeterminate(
    workload_name: str,
    diagnostic: str,
    facts: Optional[Dict[str, str]] = None,
) -> RuntimeObservation:
    """Build the Router's own uncertainty verdict, stamped with the instant the
    Router gave up rather than the instant the Agent observed."""
    return RuntimeObservation(
        workload_name=workload_name,
        presence=PresenceState.INDETERMINATE,
        readiness=ReadinessState.INDETERMINATE,
        physical_evidence=PhysicalEvidence(facts=facts or {}, diagnostic=diagnostic),
        observed_at=datetime.now(UTC).isoformat(),
    )


async def observe_runtime(
    agent_url: str,
    workload_name: str,
    timeout: float = 10.0,
) -> RuntimeObservation:
    """Ask the Device Agent for a typed physical observation of one workload.

    TOTAL: no exception escapes. Unreachable agent, timeout, HTTP error,
    non-JSON body, schema violation and a reply about the wrong workload all
    resolve to INDETERMINATE carrying a diagnostic. The caller therefore has
    exactly three cases to handle and never has to guess what an exception
    meant — the guess would be "absent", and acting on a wrong "absent" is how
    a healthy runtime gets torn down.
    """
    path = OBSERVATION_PATH.format(name=workload_name)
    observer_facts = {"observer_url": f"{agent_url}{path}"}

    try:
        payload = await agent_get(agent_url, path, timeout=timeout)
    except httpx2.TimeoutException as e:
        return indeterminate(
            workload_name,
            f"observation request timed out after {timeout}s: {e}",
            observer_facts,
        )
    except httpx2.HTTPError as e:
        # Covers transport errors AND raise_for_status HTTP status errors.
        return indeterminate(
            workload_name,
            f"observation request failed: {type(e).__name__}: {e}",
            observer_facts,
        )
    except Exception as e:
        # agent_get raises ValueError for a non-JSON body; anything else here is
        # unforeseen and is still uncertainty, not absence.
        return indeterminate(
            workload_name,
            f"observation request error: {type(e).__name__}: {e}",
            observer_facts,
        )

    if not isinstance(payload, dict):
        return indeterminate(
            workload_name,
            f"unexpected observation payload type: {type(payload).__name__}",
            observer_facts,
        )

    try:
        observation = RuntimeObservation.model_validate(payload)
    except ValidationError as e:
        return indeterminate(
            workload_name,
            f"unexpected observation payload: {e.error_count()} schema violation(s): "
            f"{e.errors(include_url=False)[:3]}",
            observer_facts,
        )

    if observation.workload_name != workload_name:
        return indeterminate(
            workload_name,
            "observation identifies a different workload: "
            f"asked for {workload_name!r}, received {observation.workload_name!r}",
            observer_facts,
        )

    return observation
