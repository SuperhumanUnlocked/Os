"""
Plan generation — the decision core.

Named `planning`, not `plan`, because the package exports a function called
`plan`: same name, same namespace, and every import becomes a question.

    facts + preflight results + observations  ->  plan()  ->  StartPlan

`plan()` is a total pure function. It returns a result; it never calls
`exit()`, never spawns and never touches the OS. That is what makes the
productive decision path evidence-coverable (AC7) -- the legacy launcher's
equivalent decisions were `exit 1` calls interleaved with mutation.

Four vocabularies stay separate on purpose (L4):

    port class      resource state of a TCP port          (ports.PortClass)
    plan action     what the campaign intends to do       (PlanAction)
    block reason    why one service is not being started  (BlockReason)
    campaign verdict aggregate outcome of the campaign    (CampaignVerdict)

Campaign terminals are exactly `READY | DEGRADED_USABLE | FAILED`. `CONFLICT`
and `BLOCKED` are service-level concepts and are NOT campaign terminals: a
campaign that ends on one reports `FAILED` carrying it as `cause`, while the
offending service keeps its own finer `BlockReason`. Nothing is flattened.

`WAIT_PORT` is a plan action and never a terminal state. `PROCEED` is an
internal planner decision only -- never a service state, never a campaign
outcome, never persisted or reported as lifecycle state -- because Frame §9
establishes a campaign outcome only after the transition.

**Convergence (AC3).** An already-running healthy service is a no-op. Two rules
keep that honest, both from L2: `OWNED_BY_EXPECTED` requires an owner match
against the declared execution identity, and `ALREADY_RUNNING` additionally
requires current startup evidence to succeed. A port owned by the expected
identity whose evidence fails is a classified failure -- never convergent, and
never a second spawn onto that port.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from .facts import SERVICE_FACTS, ServiceFact
from .observations import CampaignObservations
from .ports import (
    PortClass,
    PortClassification,
    classify_port,
    expected_port,
    installation_from,
    owner_signature,
)
from .preflight import PreflightResult


class PlanAction(StrEnum):
    """What the campaign intends to do with one service."""

    START = "START"
    ALREADY_RUNNING = "ALREADY_RUNNING"
    WAIT_PORT = "WAIT_PORT"
    BLOCKED = "BLOCKED"
    CONFLICT = "CONFLICT"


class BlockReason(StrEnum):
    """Why a service is not being started. Every BLOCKED carries one."""

    NONE = "NONE"
    PREFLIGHT_FAILED = "PREFLIGHT_FAILED"
    PORT_STILL_UNAVAILABLE = "PORT_STILL_UNAVAILABLE"
    PORT_UNOBSERVED = "PORT_UNOBSERVED"
    OWNED_BUT_EVIDENCE_FAILED = "OWNED_BUT_EVIDENCE_FAILED"
    EVIDENCE_NOT_EVALUABLE = "EVIDENCE_NOT_EVALUABLE"
    DEPENDENCY_NOT_SATISFIED = "DEPENDENCY_NOT_SATISFIED"
    DEPENDENCY_CYCLE = "DEPENDENCY_CYCLE"
    FOREIGN_OWNER = "FOREIGN_OWNER"
    OWNER_UNKNOWN = "OWNER_UNKNOWN"
    UNRESOLVABLE_FACT = "UNRESOLVABLE_FACT"
    # Produced by apply, not by planning: the service's declared
    # `launch.start_check` refused before spawn. Declared here so every reason
    # a service is not started stays in one enumeration.
    START_CHECK_REFUSED = "START_CHECK_REFUSED"


class CampaignVerdict(StrEnum):
    """Aggregate campaign outcome (L4, concept v1.2).

    The campaign terminals are exactly READY, DEGRADED_USABLE and FAILED. There
    is no campaign-level CONFLICT or BLOCKED: those are service-state concepts,
    and a campaign that ends because of one reports `FAILED` carrying that
    concept as its `cause`. `FAILED(cause=CONFLICT)` is classified, not generic,
    so P10 is satisfied -- only an *unexplained* collapse would violate it.

    PROCEED is an internal planner decision only. It is never a service state,
    never a campaign outcome, and must never be persisted or reported as
    lifecycle state: it says the plan is actionable and the terminal outcome
    belongs to apply. `is_terminal` is the guard that keeps it internal.
    """

    PROCEED = "PROCEED"
    READY = "READY"
    DEGRADED_USABLE = "DEGRADED_USABLE"
    FAILED = "FAILED"


class CampaignCause(StrEnum):
    """Classified cause carried by a `FAILED` campaign (L4, concept v1.2).

    Service-state / reason level, deliberately coarser than `BlockReason`: it
    names *why the campaign* ended, while the offending service's own
    `BlockReason` keeps the fine-grained detail. Both survive, so nothing that
    the pre-v1.2 campaign-level CONFLICT/BLOCKED verdicts expressed is lost.
    """

    NONE = "NONE"
    PREFLIGHT_FAILED = "PREFLIGHT_FAILED"
    CONFLICT = "CONFLICT"
    BLOCKED = "BLOCKED"
    # Produced by apply, not by planning: a service that spawned but never
    # reached its startup evidence. Declared here so the campaign vocabulary is
    # complete in one place rather than growing a second dialect in AP-2.
    STARTUP_FAILURE = "STARTUP_FAILURE"
    # Produced by apply, BL-050 AP-3 WO-3-B3: the out-of-process profile
    # reconcile refused or could not be run. Declared HERE, beside the other
    # campaign-level causes, for the reason the comment above already gives --
    # the alternative is a second dialect in a second module, and an operator
    # reading a FAILED report should find every cause it can carry in one
    # enumeration.
    #
    # Distinct from PREFLIGHT_FAILED although the two sit next to each other in
    # `apply`: a failed preflight means the databases are not fit to serve, and
    # a failed reconcile means the devices cannot be given what the Registry
    # says they should have. Same verdict, different thing to go and fix.
    PROFILE_RECONCILE_FAILED = "PROFILE_RECONCILE_FAILED"
    # Produced by the apply-level exception boundary: the campaign hit something
    # nobody classified. It is still a *classified* terminal, because the
    # alternative is a raw traceback on the operator's console, no report and no
    # released verdict. An unexplained collapse violates P10; naming it INTERNAL
    # is how it stops being one.
    INTERNAL = "INTERNAL"


@dataclass(frozen=True, slots=True)
class ServicePlan:
    """The planned action for one service, with everything needed to report it."""

    identity: str
    action: PlanAction
    bootstrap_required: bool
    detail: str
    reason: BlockReason = BlockReason.NONE
    port: int | None = None
    port_class: PortClass | None = None
    classification: PortClassification | None = None

    @property
    def will_spawn(self) -> bool:
        return self.action is PlanAction.START


@dataclass(frozen=True, slots=True)
class StartPlan:
    """A complete, ordered, reportable campaign plan."""

    services: tuple[ServicePlan, ...]
    verdict: CampaignVerdict
    detail: str
    cause: CampaignCause = CampaignCause.NONE
    preflight: PreflightResult | None = None
    env_map: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "env_map", MappingProxyType(dict(self.env_map)))
        # The classified-cause invariant, enforced rather than documented: a
        # FAILED campaign without a cause is exactly the unexplained collapse
        # P10 forbids, and a cause on a non-FAILED verdict is a contradiction.
        if (self.verdict is CampaignVerdict.FAILED) != (self.cause is not CampaignCause.NONE):
            raise ValueError(
                f"verdict {self.verdict.value} with cause {self.cause.value}: "
                "FAILED requires a classified cause, and only FAILED may carry one"
            )

    def for_service(self, identity: str) -> ServicePlan:
        for item in self.services:
            if item.identity == identity:
                return item
        raise KeyError(f"no plan entry for service {identity!r}")

    @property
    def actions(self) -> Mapping[str, PlanAction]:
        return MappingProxyType({item.identity: item.action for item in self.services})

    @property
    def spawns(self) -> tuple[ServicePlan, ...]:
        return tuple(item for item in self.services if item.will_spawn)

    @property
    def is_terminal(self) -> bool:
        """True when no apply step is required to know the outcome."""
        return self.verdict is not CampaignVerdict.PROCEED


# Dependency satisfaction (M4/D3): a dependency counts as satisfied only when it
# is itself running or is being started in this campaign. WAIT_PORT does not
# count -- its port has not been proven usable yet, so nothing may be sequenced
# behind it.
_SATISFYING = frozenset({PlanAction.START, PlanAction.ALREADY_RUNNING})


def plan(
    *,
    preflight: PreflightResult,
    observations: CampaignObservations,
    facts: Sequence[ServiceFact] | None = None,
) -> StartPlan:
    """Generate the start plan. Pure and total."""
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)

    if not preflight.ok:
        failed = ", ".join(check.name for check in preflight.failures)
        return StartPlan(
            services=tuple(
                ServicePlan(
                    identity=item.identity,
                    action=PlanAction.BLOCKED,
                    bootstrap_required=item.bootstrap_required,
                    detail="preflight failed; nothing is spawned",
                    reason=BlockReason.PREFLIGHT_FAILED,
                )
                for item in slice_
            ),
            verdict=CampaignVerdict.FAILED,
            cause=CampaignCause.PREFLIGHT_FAILED,
            detail=f"preflight failed: {failed}",
            preflight=preflight,
        )

    context = dict(preflight.context)
    base = {item.identity: _base_action(item, context, observations) for item in slice_}

    # Cycles are a property of the declared graph, so they are detected once,
    # structurally, before any per-service resolution. Detecting them inside the
    # recursion instead would let the outer frame overwrite the cycle verdict
    # with a generic "dependency not satisfied" and lose the real cause (AC5).
    tainted = _cycle_tainted(slice_)

    resolved: dict[str, _Resolution] = {}
    for item in slice_:
        _resolve(item.identity, slice_, base, resolved, tainted)

    services = tuple(
        ServicePlan(
            identity=item.identity,
            action=resolved[item.identity].action,
            bootstrap_required=item.bootstrap_required,
            detail=resolved[item.identity].detail,
            reason=resolved[item.identity].reason,
            port=base[item.identity].port,
            port_class=base[item.identity].port_class,
            classification=base[item.identity].classification,
        )
        for item in slice_
    )

    verdict, cause, detail = _verdict(services)
    return StartPlan(
        services=services,
        verdict=verdict,
        cause=cause,
        detail=detail,
        preflight=preflight,
        env_map=preflight.env_map,
    )


@dataclass(frozen=True, slots=True)
class _Base:
    """Per-service action derived from its own port and evidence alone."""

    action: PlanAction
    detail: str
    reason: BlockReason = BlockReason.NONE
    port: int | None = None
    port_class: PortClass | None = None
    classification: PortClassification | None = None
    evidence_requires: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Resolution:
    action: PlanAction
    detail: str
    reason: BlockReason


def _base_action(
    fact: ServiceFact,
    context: Mapping[str, Any],
    observations: CampaignObservations,
) -> _Base:
    """Classify one service from its own port and evidence, ignoring dependencies."""
    try:
        port = expected_port(fact, dict(context))
        signature = owner_signature(fact, dict(context))
    except (KeyError, ValueError) as exc:
        return _Base(
            action=PlanAction.BLOCKED,
            detail=f"service facts do not resolve against loaded config: {exc}",
            reason=BlockReason.UNRESOLVABLE_FACT,
        )

    observation = observations.port(port)
    if observation is None:
        return _Base(
            action=PlanAction.BLOCKED,
            detail=f"port {port} was not observed; refusing to spawn into an unknown port",
            reason=BlockReason.PORT_UNOBSERVED,
            port=port,
        )

    classification = classify_port(
        observation, signature, observations.proof(port),
        installation=installation_from(context),
    )
    common = {
        "port": port,
        "port_class": classification.port_class,
        "classification": classification,
        "evidence_requires": fact.startup_evidence.evidence_requires,
    }

    match classification.port_class:
        case PortClass.FREE:
            return _Base(
                action=PlanAction.START, detail=classification.detail, **common
            )
        case PortClass.TRANSIENT_CANDIDATE:
            return _Base(
                action=PlanAction.WAIT_PORT, detail=classification.detail, **common
            )
        case PortClass.TEMPORARILY_UNAVAILABLE:
            return _Base(
                action=PlanAction.BLOCKED,
                detail=classification.detail,
                reason=BlockReason.PORT_STILL_UNAVAILABLE,
                **common,
            )
        case PortClass.FOREIGN_CONFLICT:
            return _Base(
                action=PlanAction.CONFLICT,
                detail=classification.detail,
                reason=BlockReason.FOREIGN_OWNER,
                **common,
            )
        case PortClass.UNOBSERVED:
            return _Base(
                action=PlanAction.BLOCKED,
                detail=classification.detail,
                reason=BlockReason.PORT_UNOBSERVED,
                **common,
            )
        case PortClass.OWNER_UNKNOWN:
            # Not a CONFLICT: nobody proved the owner foreign. Not convergent
            # either: nobody proved it ours. Blocked, with the failed read named.
            return _Base(
                action=PlanAction.BLOCKED,
                detail=(
                    f"{classification.detail}; not started, not adopted"
                ),
                reason=BlockReason.OWNER_UNKNOWN,
                **common,
            )

    # OWNED_BY_EXPECTED. Convergence is claimed only with current evidence (L2).
    evidence = observations.evidence_for(fact.identity)
    if evidence is None:
        return _Base(
            action=PlanAction.BLOCKED,
            detail=(
                f"{classification.detail}; no current startup evidence available, "
                "so the running instance cannot be called healthy and must not be "
                "spawned again"
            ),
            reason=BlockReason.OWNED_BUT_EVIDENCE_FAILED,
            **common,
        )
    if not evidence.satisfied:
        return _Base(
            action=PlanAction.BLOCKED,
            detail=(
                f"{classification.detail}; startup evidence failed"
                + (f": {evidence.detail}" if evidence.detail else "")
                + " - classified failure, not a second spawn"
            ),
            reason=BlockReason.OWNED_BUT_EVIDENCE_FAILED,
            **common,
        )
    return _Base(
        action=PlanAction.ALREADY_RUNNING,
        detail=f"{classification.detail}; startup evidence satisfied",
        **common,
    )


def _cycle_tainted(facts: tuple[ServiceFact, ...]) -> frozenset[str]:
    """Identities that lie on, or depend into, a declared dependency cycle.

    Walks the union of the `depends_on` and `evidence_requires` edges -- exactly
    the edges `_resolve` traverses -- so nothing that would recurse forever
    reaches the resolver.
    """
    edges = {
        item.identity: tuple(
            {*item.depends_on, *item.startup_evidence.evidence_requires}
        )
        for item in facts
    }
    tainted: set[str] = set()
    state: dict[str, int] = {}  # 0 = visiting, 1 = done

    def walk(identity: str) -> bool:
        if state.get(identity) == 0:
            tainted.add(identity)
            return True
        if state.get(identity) == 1:
            return identity in tainted
        state[identity] = 0
        hit = any(walk(name) for name in edges.get(identity, ()) if name in edges)
        state[identity] = 1
        if hit:
            tainted.add(identity)
        return hit

    for item in facts:
        walk(item.identity)
    return frozenset(tainted)


def _resolve(
    identity: str,
    facts: tuple[ServiceFact, ...],
    base: Mapping[str, _Base],
    resolved: dict[str, _Resolution],
    tainted: frozenset[str],
) -> _Resolution:
    """Apply the evidence_requires and depends_on gates. Memoised; cycle-free."""
    if identity in resolved:
        return resolved[identity]
    if identity in tainted:
        outcome = _Resolution(
            PlanAction.BLOCKED,
            "dependency cycle detected among declared service facts",
            BlockReason.DEPENDENCY_CYCLE,
        )
        resolved[identity] = outcome
        return outcome

    fact = next(item for item in facts if item.identity == identity)
    outcome = _gate(fact, base[identity], facts, base, resolved, tainted)
    resolved[identity] = outcome
    return outcome


def _gate(
    fact: ServiceFact,
    own: _Base,
    facts: tuple[ServiceFact, ...],
    base: Mapping[str, _Base],
    resolved: dict[str, _Resolution],
    tainted: frozenset[str],
) -> _Resolution:
    # A conflict is a property of the port itself and outranks every gate: no
    # dependency verdict can make a foreign-owned port ours.
    if own.action is PlanAction.CONFLICT:
        return _Resolution(own.action, own.detail, own.reason)

    # evidence_requires gating: proxied evidence is only meaningful once the
    # services it travels through are themselves evaluable. Claiming
    # convergence on unevaluable evidence would be the "second spawn onto a
    # held port" that L2 forbids, so it degrades to BLOCKED rather than START.
    if own.action is PlanAction.ALREADY_RUNNING and own.evidence_requires:
        unevaluable = [
            name
            for name in own.evidence_requires
            if _resolve(name, facts, base, resolved, tainted).action
            is not PlanAction.ALREADY_RUNNING
        ]
        if unevaluable:
            return _Resolution(
                PlanAction.BLOCKED,
                (
                    f"{own.detail}; evidence prerequisites not evaluable: "
                    f"{', '.join(sorted(unevaluable))}"
                ),
                BlockReason.EVIDENCE_NOT_EVALUABLE,
            )

    if own.action is PlanAction.BLOCKED:
        return _Resolution(own.action, own.detail, own.reason)

    if fact.depends_on:
        unsatisfied = [
            name
            for name in fact.depends_on
            if _resolve(name, facts, base, resolved, tainted).action not in _SATISFYING
        ]
        if unsatisfied:
            return _Resolution(
                PlanAction.BLOCKED,
                f"dependency not satisfied: {', '.join(sorted(unsatisfied))}",
                BlockReason.DEPENDENCY_NOT_SATISFIED,
            )

    return _Resolution(own.action, own.detail, own.reason)


def _verdict(
    services: tuple[ServicePlan, ...],
) -> tuple[CampaignVerdict, CampaignCause, str]:
    """Map per-service actions onto the campaign verdict (L4). Deterministic.

    A required service in CONFLICT or BLOCKED ends the campaign as FAILED
    carrying that concept as the cause; the service's own BlockReason keeps the
    fine-grained detail, so `FAILED(cause=BLOCKED)` on a TIME_WAIT service still
    resolves to PORT_STILL_UNAVAILABLE through `for_service(...).reason`.
    """
    required = [item for item in services if item.bootstrap_required]
    optional = [item for item in services if not item.bootstrap_required]

    conflicted = [item.identity for item in required if item.action is PlanAction.CONFLICT]
    if conflicted:
        return (
            CampaignVerdict.FAILED,
            CampaignCause.CONFLICT,
            f"required service(s) in conflict: {', '.join(conflicted)}",
        )

    blocked = [item.identity for item in required if item.action is PlanAction.BLOCKED]
    if blocked:
        return (
            CampaignVerdict.FAILED,
            CampaignCause.BLOCKED,
            f"required service(s) blocked: {', '.join(blocked)}",
        )

    actionable = [
        item.identity
        for item in services
        if item.action in (PlanAction.START, PlanAction.WAIT_PORT)
    ]
    if actionable:
        return (
            CampaignVerdict.PROCEED,
            CampaignCause.NONE,
            f"campaign actionable for: {', '.join(actionable)}",
        )

    degraded = [
        item.identity for item in optional if item.action is not PlanAction.ALREADY_RUNNING
    ]
    if degraded:
        return (
            CampaignVerdict.DEGRADED_USABLE,
            CampaignCause.NONE,
            (
                "all required services already running; non-required service(s) "
                f"not available: {', '.join(degraded)}"
            ),
        )

    return (
        CampaignVerdict.READY,
        CampaignCause.NONE,
        "all managed services already running with satisfied startup evidence",
    )
