"""Pure MainHost lifecycle decisions.

This module does not spawn, stop, or signal processes. It turns typed
observations and a guard outcome into a mutation decision. After a stale
holder is reclaimed, mutation is refused until a *fresh* post-reclaim
observation of the requested scope is supplied — the reclaimed invocation
never resumes an assumed prior transition.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from os_organism.EC.bootstrap.facts import (
    SERVICE_FACTS,
    ServiceFact,
    fact_for,
    managed_identities,
)
from os_organism.EC.bootstrap.observations import Installation, PortObservation
from os_organism.EC.bootstrap.ports import PortClass, classify_port, owner_signature

from .guard import LockOutcome
from .models import (
    OPERATION_LOCAL_STATES,
    STATUS_STATES,
    LifecycleState,
    LifecycleVerb,
    MainHostProcessObservation,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)


class ScopeError(KeyError):
    """A requested service identity is outside the managed MainHost set."""


def resolve_scope(
    scope: Sequence[str] = (),
    facts: tuple[ServiceFact, ...] | None = None,
) -> tuple[str, ...]:
    """Empty scope means the full managed set. Unknown identities fail closed."""
    known = managed_identities(facts)
    known_set = set(known)
    if not scope:
        return known
    unknown = tuple(item for item in scope if item not in known_set)
    if unknown:
        raise ScopeError(f"unknown MainHost service identities {unknown}")
    seen: list[str] = []
    for item in scope:
        if item not in seen:
            seen.append(item)
    return tuple(seen)


def scoped_facts(
    scope: Sequence[str] = (),
    facts: tuple[ServiceFact, ...] | None = None,
) -> tuple[ServiceFact, ...]:
    """Facts for a resolved scope, in inventory order. Unknown identities fail closed."""
    requested = set(resolve_scope(scope, facts))
    source = SERVICE_FACTS if facts is None else facts
    return tuple(item for item in source if item.identity in requested)


def stop_order(
    scope: Sequence[str] = (),
    facts: tuple[ServiceFact, ...] | None = None,
) -> tuple[str, ...]:
    """STOP order is reverse inventory order among the resolved scope."""
    requested = set(resolve_scope(scope, facts))
    return tuple(
        identity
        for identity in reversed(managed_identities(facts))
        if identity in requested
    )


def isolated_identities(
    facts: tuple[ServiceFact, ...] | None = None,
) -> frozenset[str]:
    """Members whose STOP never holds the others (`lifecycle.isolated`)."""
    source = SERVICE_FACTS if facts is None else facts
    return frozenset(item.identity for item in source if item.lifecycle.isolated)


def project_observation(
    fact: ServiceFact,
    observation: PortObservation | None,
    signature: str,
    *,
    instance_id: str | None = None,
    observed_at: str,
    extra_facts: Mapping[str, str] | None = None,
    installation: Installation | None = None,
) -> MainHostProcessObservation:
    """Project one port observation into presence + ownership.

    Port classes stay resource classes. Presence and ownership are derived
    here so `CONFLICT` cannot leak into presence. An unobserved port is
    INDETERMINATE, never ABSENT.
    """
    facts = dict(extra_facts or {})
    if observation is None:
        return new_observation(
            fact.identity,
            PresenceState.INDETERMINATE,
            ownership=OwnershipState.UNVERIFIED,
            observed_at=observed_at,
            diagnostic="port state could not be observed; absence is not inferred",
            facts=facts,
        )

    facts.setdefault("port", str(observation.port))
    classification = classify_port(observation, signature, installation=installation)
    facts["port_class"] = classification.port_class.value
    if classification.owner_pid is not None:
        facts["owner_pid"] = str(classification.owner_pid)

    if classification.port_class is PortClass.OWNED_BY_EXPECTED:
        return new_observation(
            fact.identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id=instance_id,
            observed_at=observed_at,
            diagnostic=classification.detail,
            facts=facts,
        )
    if classification.port_class is PortClass.FOREIGN_CONFLICT:
        return new_observation(
            fact.identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.FOREIGN,
            instance_id=instance_id,
            observed_at=observed_at,
            diagnostic=classification.detail,
            facts=facts,
        )
    if classification.port_class is PortClass.OWNER_UNKNOWN:
        # F191-12: something listens, but whose it is could not be read.
        # UNVERIFIED keeps it UNKNOWN for STATUS and forbids every mutation.
        return new_observation(
            fact.identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.UNVERIFIED,
            observed_at=observed_at,
            diagnostic=classification.detail,
            facts=facts,
        )
    if classification.port_class in (PortClass.TEMPORARILY_UNAVAILABLE, PortClass.UNOBSERVED):
        # UNOBSERVED (F191-12): the TCP table could not be read; its reason
        # stays the diagnostic, and absence is not inferred.
        return new_observation(
            fact.identity,
            PresenceState.INDETERMINATE,
            ownership=OwnershipState.UNVERIFIED,
            observed_at=observed_at,
            diagnostic=classification.detail,
            facts=facts,
        )
    # FREE and TRANSIENT_CANDIDATE (TIME_WAIT, no listener): no live incarnation.
    # TIME_WAIT is resource evidence, not presence. Process absence is proven
    # by the missing listener; the resource may still be unusable for START.
    if classification.port_class is PortClass.TRANSIENT_CANDIDATE:
        facts["time_wait"] = str(observation.time_wait)
    return new_observation(
        fact.identity,
        PresenceState.ABSENT,
        ownership=OwnershipState.UNVERIFIED,
        observed_at=observed_at,
        diagnostic=classification.detail,
        facts=facts,
    )


def project_scope(
    observations: Mapping[str, PortObservation | None],
    context: Mapping[str, object],
    *,
    instance_ids: Mapping[str, str] | None = None,
    observed_at: str,
    facts: tuple[ServiceFact, ...] | None = None,
    installation: Installation | None = None,
) -> tuple[MainHostProcessObservation, ...]:
    """Project every requested identity. Missing facts fail closed.

    Ownership is judged against ``installation`` (BL-205 E-18); without one
    every listener is OWNER_UNKNOWN.
    """
    identities = tuple(observations)
    resolve_scope(identities, facts)
    ids = instance_ids or {}
    projected: list[MainHostProcessObservation] = []
    for identity in identities:
        fact = fact_for(identity, facts)
        projected.append(
            project_observation(
                fact,
                observations[identity],
                owner_signature(fact, context),
                instance_id=ids.get(identity),
                observed_at=observed_at,
                installation=installation,
            )
        )
    return tuple(projected)


def derive_lifecycle_state(
    observation: MainHostProcessObservation,
    *,
    evidence_satisfied: bool | None = None,
    operation_phase: LifecycleState | None = None,
) -> LifecycleState:
    """Derive lifecycle state. Operation-local phases are not synthesised."""
    if operation_phase is not None:
        if operation_phase.value not in OPERATION_LOCAL_STATES:
            raise ValueError(
                f"operation_phase {operation_phase.value!r} is not operation-local"
            )
        return operation_phase
    if observation.presence is PresenceState.INDETERMINATE:
        return LifecycleState.UNKNOWN
    if observation.presence is PresenceState.ABSENT:
        return LifecycleState.STOPPED
    if observation.ownership is OwnershipState.FOREIGN:
        return LifecycleState.CONFLICT
    if observation.ownership is OwnershipState.UNVERIFIED:
        return LifecycleState.UNKNOWN
    if evidence_satisfied is False:
        return LifecycleState.BLOCKED
    return LifecycleState.READY


def standalone_status(
    observation: MainHostProcessObservation,
    *,
    evidence_satisfied: bool | None = None,
) -> StatusState:
    """STATUS-visible projection. Never STARTING, STOPPING, or FAILED."""
    state = derive_lifecycle_state(observation, evidence_satisfied=evidence_satisfied)
    if state.value not in STATUS_STATES:
        return StatusState.UNKNOWN
    return StatusState(state.value)


def mutation_permitted(observation: MainHostProcessObservation) -> bool:
    """Whether a mutating verb may act on this observation.

    INDETERMINATE, FOREIGN, and unverifiable-live ownership fail closed.
    ABSENT is permitted (convergent STOP / START). ALIVE+EXPECTED is permitted
    (convergent START, verified STOP).
    """
    if observation.presence is PresenceState.INDETERMINATE:
        return False
    if observation.presence is PresenceState.ALIVE:
        return observation.ownership is OwnershipState.EXPECTED
    return True


@dataclass(frozen=True, slots=True)
class MutationDecision:
    """Whether a guarded mutation may proceed, and on which observations."""

    allowed: bool
    reason: str
    requires_reobservation: bool
    observations: tuple[MainHostProcessObservation, ...] = ()
    statuses: tuple[tuple[str, StatusState], ...] = ()
    verb: LifecycleVerb | None = None


def decide_mutation(
    guard: LockOutcome,
    observations: Sequence[MainHostProcessObservation],
    *,
    verb: LifecycleVerb,
    post_reclaim_observations: Sequence[MainHostProcessObservation] | None = None,
    evidence_satisfied: Mapping[str, bool] | None = None,
) -> MutationDecision:
    """Apply guard ruling then observation gates.

    A reclaim without a fresh post-reclaim observation is never a mutation.
    An isolated member (`lifecycle.isolated`) whose observation forbids
    mutation does not refuse the others: the caller leaves it untouched.
    """
    if not guard.acquired:
        return MutationDecision(
            allowed=False,
            reason=guard.detail,
            requires_reobservation=False,
            verb=verb,
        )
    working = observations
    if guard.reclaimed:
        if post_reclaim_observations is None:
            return MutationDecision(
                allowed=False,
                reason=(
                    "stale lifecycle lock was reclaimed; the requested scope "
                    "must be observed again before any mutation"
                ),
                requires_reobservation=True,
                observations=tuple(observations),
                verb=verb,
            )
        working = post_reclaim_observations

    satisfied = evidence_satisfied or {}
    statuses = tuple(
        (
            item.service_id,
            standalone_status(
                item, evidence_satisfied=satisfied.get(item.service_id)
            ),
        )
        for item in working
    )
    spared = isolated_identities()
    blocked = [
        item
        for item in working
        if not mutation_permitted(item) and item.service_id not in spared
    ]
    if blocked:
        first = blocked[0]
        # The diagnostic names what could not be observed (F191-12), so the
        # refusal line says which read failed, not only that one did.
        why = first.evidence.diagnostic or ""
        return MutationDecision(
            allowed=False,
            reason=(
                f"{first.service_id} is "
                f"{standalone_status(first, evidence_satisfied=satisfied.get(first.service_id)).value} "
                "and forbids mutation"
                + (f": {why}" if why else "")
            ),
            requires_reobservation=False,
            observations=tuple(working),
            statuses=statuses,
            verb=verb,
        )
    return MutationDecision(
        allowed=True,
        reason=guard.detail,
        requires_reobservation=False,
        observations=tuple(working),
        statuses=statuses,
        verb=verb,
    )


def managed_facts() -> tuple[ServiceFact, ...]:
    """The sole inventory. Heavy/Ollama/Device Agent are not in this set."""
    return SERVICE_FACTS
