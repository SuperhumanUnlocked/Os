"""One MainHost lifecycle operation API: START, STATUS, STOP, RESTART.

This module orchestrates. It does not own a second inventory, observer
vocabulary, lock, Windows-control implementation, or START pipeline.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from os_organism.EC.bootstrap.facts import (
    SERVICE_FACTS,
    ServiceFact,
    fact_for,
    resolve_placeholders,
    with_derived_keys,
)
from os_organism.EC.bootstrap.lock import CampaignLock, GuardReason, LockOutcome
from os_organism.EC.bootstrap.observations import (
    CampaignObservations,
    Installation,
    PortObservation,
)
from os_organism.EC.bootstrap.planning import CampaignCause, CampaignVerdict
from os_organism.EC.bootstrap.ports import expected_port, owner_signature
from os_organism.EC.bootstrap.report import CampaignReport

from .controller import (
    ScopeError,
    decide_mutation,
    isolated_identities,
    mutation_permitted,
    project_scope,
    resolve_scope,
    scoped_facts,
    standalone_status,
    stop_order,
)
from .guard import LOCK_FILENAME, LifecycleGuard
from .models import (
    LifecycleState,
    LifecycleVerb,
    MainHostProcessObservation,
    OwnershipState,
    PresenceState,
)
from .win_process import (
    DiscoveryVerdict,
    ResourceProof,
    StopHooks,
    StopKind,
    StopResult,
    prove_resource_reusable,
)
from .win_process import (
    stop_leaf as win_stop_leaf,
)
from .win_process import (
    stop_with_command as win_stop_with_command,
)

HEAVY_UNCHANGED = "HelperHost Heavy lifecycle is unchanged"

# STOP/RESTART cause when only isolated members (`lifecycle.isolated`) were
# not stopped: the others are STOPPED, the result is DEGRADED.
ISOLATED_NOT_STOPPED = "ISOLATED_NOT_STOPPED"
UNTOUCHED = "UNTOUCHED"

# Campaign per-service outcome strings (campaign.py). Mapped here so this
# module does not import campaign.py and recreate the lock→package cycle.
_CAMPAIGN_STATE = {
    "READY": LifecycleState.READY,
    "ALREADY_RUNNING": LifecycleState.READY,
    "BLOCKED": LifecycleState.BLOCKED,
    "CONFLICT": LifecycleState.CONFLICT,
    "STARTUP_FAILURE": LifecycleState.FAILED,
    "NOT_STARTED": LifecycleState.FAILED,
}


class ExitClass(StrEnum):
    """Single-sourced exit classification for AP-4B. Do not re-derive truth."""

    SUCCESS = "SUCCESS"
    DEGRADED = "DEGRADED"
    FAILED = "FAILED"
    USAGE = "USAGE"

    @property
    def exit_code(self) -> int:
        return {
            ExitClass.SUCCESS: 0,
            ExitClass.FAILED: 1,
            ExitClass.USAGE: 2,
            ExitClass.DEGRADED: 3,
        }[self]


@dataclass(frozen=True, slots=True)
class ServiceOutcome:
    """Per-service terminal of one operation. AP-4B renders; it does not decide."""

    service_id: str
    state: LifecycleState
    cause: str = ""
    detail: str = ""
    presence: PresenceState | None = None
    ownership: OwnershipState | None = None
    instance_id: str | None = None
    started_here: bool = False


@dataclass(frozen=True, slots=True)
class OperationResult:
    """Compact result of one START|STATUS|STOP|RESTART."""

    verb: LifecycleVerb
    scope: tuple[str, ...]
    exit_class: ExitClass
    cause: str
    detail: str
    services: tuple[ServiceOutcome, ...] = ()
    warnings: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    heavy_unchanged: bool = True
    lock_path: str = ""
    lock_reason: str = ""
    reclaimed: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_class in (ExitClass.SUCCESS, ExitClass.DEGRADED)

    @property
    def exit_code(self) -> int:
        return self.exit_class.exit_code


def _stamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _default_start_campaign(
    progress: Any = None,
    *,
    facts: Sequence[ServiceFact] | None = None,
    lock: CampaignLock | None = None,
) -> CampaignReport:
    from os_organism.EC.bootstrap.__main__ import run_campaign

    return run_campaign(progress, facts=facts, lock=lock)


def _default_observe(
    context: Mapping[str, Any],
    facts: Sequence[ServiceFact] | None = None,
) -> CampaignObservations:
    from os_organism.EC.bootstrap.__main__ import observe

    return observe(context, facts)


def _default_load_config() -> tuple[Any, str]:
    from os_organism.EC.bootstrap.probes import load_config_safely

    return load_config_safely()


def _outcome(
    *,
    verb: LifecycleVerb,
    scope: Sequence[str],
    exit_class: ExitClass,
    cause: str,
    detail: str,
    services: Sequence[ServiceOutcome] = (),
    warnings: Sequence[str] = (),
    steps: Sequence[str] = (),
    lock_path: str = "",
    lock_reason: str = "",
    reclaimed: bool = False,
) -> OperationResult:
    noted = tuple(warnings)
    if HEAVY_UNCHANGED not in noted:
        noted = (*noted, HEAVY_UNCHANGED)
    return OperationResult(
        verb=verb,
        scope=tuple(scope),
        exit_class=exit_class,
        cause=cause,
        detail=detail,
        services=tuple(services),
        warnings=noted,
        steps=tuple(steps),
        lock_path=lock_path,
        lock_reason=lock_reason,
        reclaimed=reclaimed,
    )


def _usage(verb: LifecycleVerb, scope: Sequence[str], detail: str) -> OperationResult:
    return _outcome(
        verb=verb,
        scope=scope,
        exit_class=ExitClass.USAGE,
        cause="USAGE",
        detail=detail,
    )


def _from_observation(
    observation: MainHostProcessObservation,
    *,
    evidence_satisfied: bool | None = None,
    cause: str = "",
    detail: str = "",
    state: LifecycleState | None = None,
) -> ServiceOutcome:
    status = standalone_status(observation, evidence_satisfied=evidence_satisfied)
    resolved = state if state is not None else LifecycleState(status.value)
    return ServiceOutcome(
        service_id=observation.service_id,
        state=resolved,
        cause=cause or status.value,
        detail=detail or (observation.evidence.diagnostic or ""),
        presence=observation.presence,
        ownership=observation.ownership,
        instance_id=observation.instance_id,
    )


def _instance_ids(
    port_map: Mapping[str, PortObservation | None],
) -> dict[str, str]:
    ids: dict[str, str] = {}
    for identity, observation in port_map.items():
        if observation is None or not observation.listeners:
            continue
        ids[identity] = f"{identity}:{observation.listeners[0].pid}"
    return ids


def _port_map(
    facts: Sequence[ServiceFact],
    context: Mapping[str, Any],
    observations: CampaignObservations,
) -> dict[str, PortObservation | None]:
    mapped: dict[str, PortObservation | None] = {}
    resolution = dict(context)
    for fact in facts:
        try:
            port = expected_port(fact, resolution)
        except (KeyError, TypeError, ValueError):
            mapped[fact.identity] = None
            continue
        mapped[fact.identity] = observations.port(port)
    return mapped


def _evidence_for(
    facts: Sequence[ServiceFact],
    observations: CampaignObservations,
    projected: Sequence[MainHostProcessObservation],
) -> dict[str, bool]:
    raw: dict[str, bool] = {}
    for fact in facts:
        evidence = observations.evidence_for(fact.identity)
        if evidence is not None:
            raw[fact.identity] = evidence.satisfied
    satisfied: dict[str, bool] = {}
    by_presence = {item.service_id: item for item in projected}
    for fact in facts:
        item = by_presence.get(fact.identity)
        if item is None or item.presence is not PresenceState.ALIVE:
            continue
        blockers = [
            name
            for name in fact.startup_evidence.evidence_requires
            if not raw.get(name, False)
        ]
        if blockers:
            satisfied[fact.identity] = False
        elif fact.identity in raw:
            satisfied[fact.identity] = raw[fact.identity]
        elif item.ownership is OwnershipState.EXPECTED:
            satisfied[fact.identity] = False
    return satisfied


def _status_exit(services: Sequence[ServiceOutcome]) -> tuple[ExitClass, str]:
    states = {item.state for item in services}
    if any(item.state in (LifecycleState.CONFLICT, LifecycleState.UNKNOWN) for item in services):
        return ExitClass.FAILED, "CONFLICT" if LifecycleState.CONFLICT in states else "UNKNOWN"
    if LifecycleState.BLOCKED in states:
        return ExitClass.DEGRADED, "BLOCKED"
    return ExitClass.SUCCESS, ""


def _campaign_state(outcome: str) -> LifecycleState:
    return _CAMPAIGN_STATE.get(outcome, LifecycleState.UNKNOWN)


def _from_campaign(report: CampaignReport, scope: Sequence[str]) -> tuple[ServiceOutcome, ...]:
    by_id = {item.identity: item for item in report.transitions}
    started = {
        item.identity: item.started_by_this_campaign for item in report.living
    }
    services: list[ServiceOutcome] = []
    for identity in scope:
        record = by_id.get(identity)
        if record is None:
            services.append(
                ServiceOutcome(
                    identity,
                    LifecycleState.UNKNOWN,
                    cause=report.cause.value,
                    detail=report.detail,
                    started_here=started.get(identity, False),
                )
            )
            continue
        services.append(
            ServiceOutcome(
                identity,
                _campaign_state(record.outcome),
                cause=record.cause or record.outcome,
                detail=record.detail,
                started_here=started.get(identity, False),
            )
        )
    return tuple(services)


def _campaign_exit(report: CampaignReport) -> ExitClass:
    if report.verdict is CampaignVerdict.READY:
        return ExitClass.SUCCESS
    if report.verdict is CampaignVerdict.DEGRADED_USABLE:
        return ExitClass.DEGRADED
    return ExitClass.FAILED


def _isolated_detail(scope: Sequence[str], problems: Sequence[str]) -> str:
    """D2 wording: the others are STOPPED; name what was not, and the remedy."""
    spared = isolated_identities()
    others = [identity for identity in scope if identity not in spared]
    head = (
        "the other scoped services are STOPPED; "
        if others
        else ""
    )
    return head + "; ".join(problems)


def _stop_state(result: StopResult) -> tuple[LifecycleState, str]:
    if result.ok:
        return LifecycleState.STOPPED, result.kind.value
    if result.kind is StopKind.REFUSED:
        verdict = result.discovery.verdict if result.discovery is not None else None
        if verdict is DiscoveryVerdict.FOREIGN:
            return LifecycleState.CONFLICT, "CONFLICT"
        return LifecycleState.UNKNOWN, "UNKNOWN"
    return LifecycleState.FAILED, result.kind.value


@dataclass
class MainHostOperations:
    """Productive lifecycle core. Inject seams for tests; production uses defaults."""

    logs_dir: Path | str | None = None
    load_config: Callable[[], tuple[Any, str]] = field(default=_default_load_config)
    observe: Callable[..., CampaignObservations] = field(default=_default_observe)
    start_campaign: Callable[..., CampaignReport] = field(default=_default_start_campaign)
    stop_leaf: Callable[..., StopResult] = field(default=win_stop_leaf)
    stop_with_command: Callable[..., StopResult] = field(default=win_stop_with_command)
    prove_reuse: Callable[..., ResourceProof] = field(default=prove_resource_reusable)
    guard_factory: Callable[[Path], CampaignLock] | None = None
    now: Callable[[], str] = field(default=_stamp)
    stop_hooks: StopHooks | None = None
    # The installation whose services this MainHost owns (BL-205 E-18). None
    # = this code's own (`probes.own_installation`); tests name theirs.
    installation: Installation | None = None

    def _installation(self) -> Installation:
        if self.installation is not None:
            return self.installation
        from os_organism.EC.bootstrap.probes import own_installation

        return own_installation()

    def _stop_hooks(self) -> StopHooks:
        """The stop seams plus this machine's ownership evidence (BL-205 E-18/E-19)."""
        hooks = self.stop_hooks or StopHooks()
        if hooks.image_of is not None and hooks.receipt_of is not None:
            return hooks
        from os_organism.EC.bootstrap.probes import image_facts, membership_receipt

        return replace(
            hooks,
            image_of=hooks.image_of or image_facts,
            receipt_of=hooks.receipt_of or membership_receipt,
        )

    def run(
        self,
        verb: LifecycleVerb | str,
        scope: Sequence[str] = (),
        *,
        progress: Any = None,
    ) -> OperationResult:
        try:
            operation = verb if isinstance(verb, LifecycleVerb) else LifecycleVerb(str(verb).upper())
        except ValueError:
            return _usage(LifecycleVerb.STATUS, (), f"unknown lifecycle verb {verb!r}")
        try:
            resolved = resolve_scope(scope)
        except ScopeError as error:
            return _usage(operation, scope, str(error))
        if operation is LifecycleVerb.STATUS:
            return self._status(resolved)
        if operation is LifecycleVerb.START:
            return self._start(resolved, progress)
        if operation is LifecycleVerb.STOP:
            return self._stop(resolved)
        return self._restart(resolved, progress)

    def status(self, scope: Sequence[str] = ()) -> OperationResult:
        return self.run(LifecycleVerb.STATUS, scope)

    def start(self, scope: Sequence[str] = ()) -> OperationResult:
        return self.run(LifecycleVerb.START, scope)

    def stop(self, scope: Sequence[str] = ()) -> OperationResult:
        return self.run(LifecycleVerb.STOP, scope)

    def restart(self, scope: Sequence[str] = ()) -> OperationResult:
        return self.run(LifecycleVerb.RESTART, scope)

    def _facts(self, scope: Sequence[str]) -> tuple[ServiceFact, ...]:
        return scoped_facts(scope)

    def _guard(self, directory: Path) -> CampaignLock:
        path = directory / LOCK_FILENAME
        if self.guard_factory is not None:
            return self.guard_factory(path)
        return LifecycleGuard(path)

    def _lock_dir(self, config: Any) -> Path:
        if self.logs_dir is not None:
            return Path(self.logs_dir)
        if config is not None:
            return Path(config.paths.logs_dir).resolve()
        from os_organism.EC.bootstrap.__main__ import _logs_dir

        return _logs_dir(None, "")

    def _project(
        self,
        context: Mapping[str, Any],
        observations: CampaignObservations,
        scope: Sequence[str],
    ) -> tuple[MainHostProcessObservation, ...]:
        facts = self._facts(scope)
        port_map = _port_map(facts, context, observations)
        return project_scope(
            port_map,
            context,
            instance_ids=_instance_ids(port_map),
            observed_at=self.now(),
            facts=tuple(SERVICE_FACTS),
            installation=self._installation(),
        )

    def _status(self, scope: tuple[str, ...]) -> OperationResult:
        config, error = self.load_config()
        if config is None:
            services = tuple(
                ServiceOutcome(
                    identity,
                    LifecycleState.UNKNOWN,
                    cause="UNKNOWN",
                    detail=error or "runtime configuration could not be loaded",
                    presence=PresenceState.INDETERMINATE,
                    ownership=OwnershipState.UNVERIFIED,
                )
                for identity in scope
            )
            return _outcome(
                verb=LifecycleVerb.STATUS,
                scope=scope,
                exit_class=ExitClass.FAILED,
                cause="UNKNOWN",
                detail=error or "runtime configuration could not be loaded",
                services=services,
                steps=("OBSERVE",),
            )
        # Derived keys: the Observer's port resolves only there.
        context = with_derived_keys(config.as_context())
        # Full inventory observation so evidence_requires can see dependency
        # evidence even when the requested STATUS scope is a subset.
        observations = self.observe(context, SERVICE_FACTS)
        projected = self._project(context, observations, scope)
        evidence = _evidence_for(SERVICE_FACTS, observations, projected)
        services = tuple(
            _from_observation(
                item,
                evidence_satisfied=evidence.get(item.service_id),
                detail=(
                    observations.evidence_for(item.service_id).detail
                    if observations.evidence_for(item.service_id) is not None
                    else (item.evidence.diagnostic or "")
                ),
            )
            for item in projected
        )
        exit_class, cause = _status_exit(services)
        detail = (
            "MainHost status"
            if not cause
            else f"MainHost status includes {cause}"
        )
        return _outcome(
            verb=LifecycleVerb.STATUS,
            scope=scope,
            exit_class=exit_class,
            cause=cause,
            detail=detail,
            services=services,
            steps=("OBSERVE",),
        )

    def _start(self, scope: tuple[str, ...], progress: Any = None) -> OperationResult:
        # Standalone START does not acquire here: apply() still owns lock
        # acquire/release so BL-085 preflight-before-lock behaviour is unchanged.
        report = self.start_campaign(progress, facts=self._facts(scope), lock=None)
        services = _from_campaign(report, scope)
        return _outcome(
            verb=LifecycleVerb.START,
            scope=scope,
            exit_class=_campaign_exit(report),
            cause=report.cause.value if report.cause is not CampaignCause.NONE else "",
            detail=report.detail,
            services=services,
            warnings=report.warnings,
            steps=("START",),
            lock_path=report.lock_path,
            lock_reason=report.lock_detail,
        )

    def _mutating(
        self,
        verb: LifecycleVerb,
        scope: tuple[str, ...],
        body: Callable[[CampaignLock, LockOutcome, Mapping[str, Any]], OperationResult],
    ) -> OperationResult:
        config, error = self.load_config()
        if config is None:
            return _outcome(
                verb=verb,
                scope=scope,
                exit_class=ExitClass.FAILED,
                cause="UNKNOWN",
                detail=error or "runtime configuration could not be loaded",
                services=tuple(
                    ServiceOutcome(
                        identity,
                        LifecycleState.UNKNOWN,
                        cause="UNKNOWN",
                        detail=error or "runtime configuration could not be loaded",
                        presence=PresenceState.INDETERMINATE,
                        ownership=OwnershipState.UNVERIFIED,
                    )
                    for identity in scope
                ),
            )
        guard = self._guard(self._lock_dir(config))
        outcome = guard.acquire(
            "lifecycle:" + uuid.uuid4().hex,
            verb=verb.value,
            scope=scope,
        )
        if not outcome.acquired:
            cause = (
                "BUSY"
                if outcome.reason is GuardReason.BUSY
                else outcome.reason.value
            )
            return _outcome(
                verb=verb,
                scope=scope,
                exit_class=ExitClass.FAILED,
                cause=cause,
                detail=outcome.detail,
                lock_path=outcome.path,
                lock_reason=outcome.detail,
                reclaimed=False,
            )
        try:
            return body(guard, outcome, with_derived_keys(config.as_context()))
        finally:
            guard.release()

    def _observe_and_decide(
        self,
        verb: LifecycleVerb,
        scope: tuple[str, ...],
        context: Mapping[str, Any],
        outcome: LockOutcome,
    ) -> tuple[tuple[MainHostProcessObservation, ...], dict[str, bool], OperationResult | None]:
        observations = self.observe(context, SERVICE_FACTS)
        projected = self._project(context, observations, scope)
        evidence = _evidence_for(SERVICE_FACTS, observations, projected)
        post = projected if outcome.reclaimed else None
        decision = decide_mutation(
            outcome,
            projected,
            verb=verb,
            post_reclaim_observations=post,
            evidence_satisfied=evidence,
        )
        if decision.allowed:
            return projected, evidence, None
        services = tuple(
            _from_observation(
                item,
                evidence_satisfied=evidence.get(item.service_id),
                cause="REQUIRES_REOBSERVATION" if decision.requires_reobservation else "",
                detail=decision.reason,
            )
            for item in (decision.observations or projected)
        )
        if not services:
            services = tuple(
                ServiceOutcome(
                    identity,
                    LifecycleState.UNKNOWN,
                    cause=outcome.reason.value,
                    detail=decision.reason,
                )
                for identity in scope
            )
        refused = _outcome(
            verb=verb,
            scope=scope,
            exit_class=ExitClass.FAILED,
            cause="REQUIRES_REOBSERVATION" if decision.requires_reobservation else "REFUSED",
            detail=decision.reason,
            services=services,
            steps=("OBSERVE",),
            lock_path=outcome.path,
            lock_reason=outcome.detail,
            reclaimed=outcome.reclaimed,
        )
        return projected, evidence, refused

    def _stop_scope(
        self,
        scope: tuple[str, ...],
        context: Mapping[str, Any],
        projected: Sequence[MainHostProcessObservation],
    ) -> tuple[list[ServiceOutcome], list[str], bool, list[str]]:
        """STOP each scoped member in stop order.

        Answers (services, warnings, ok, isolated problems): ``ok`` covers the
        members that are not isolated; each isolated member that was left
        untouched or not stopped adds one problem line instead (D1/D2).
        """
        by_id = {item.service_id: item for item in projected}
        services: list[ServiceOutcome] = []
        warnings: list[str] = []
        problems: list[str] = []
        ok = True
        resolution = dict(context)
        spared = isolated_identities()
        for identity in stop_order(scope):
            observation = by_id[identity]
            fact = fact_for(identity)
            isolated = identity in spared
            if isolated and not mutation_permitted(observation):
                # D1: foreign or ambiguous evidence; nothing is run or signalled.
                status = standalone_status(observation)
                why = observation.evidence.diagnostic or status.value
                services.append(
                    _from_observation(
                        observation,
                        cause=UNTOUCHED,
                        detail=f"left untouched: {why}",
                    )
                )
                problems.append(f"{identity} left untouched ({status.value}): {why}")
                continue
            command = tuple(
                resolve_placeholders(item, resolution)
                for item in fact.lifecycle.stop_command
            )
            if observation.presence is PresenceState.ABSENT and not command:
                services.append(
                    _from_observation(
                        observation,
                        cause="ALREADY_ABSENT",
                        detail=observation.evidence.diagnostic or "verified absent",
                        state=LifecycleState.STOPPED,
                    )
                )
                continue
            port = expected_port(fact, resolution)
            signature = owner_signature(fact, resolution)
            if command:
                # M1/M2: the declared command is the graceful step, and it runs
                # once even with no listener (an instance may live without one).
                result = self.stop_with_command(
                    port,
                    signature,
                    command,
                    hooks=self._stop_hooks(),
                    installation=self._installation(),
                )
            else:
                result = self.stop_leaf(
                    port,
                    signature,
                    hooks=self._stop_hooks(),
                    installation=self._installation(),
                )
            state, cause = _stop_state(result)
            if not result.ok:
                if isolated:
                    problems.append(
                        f"{identity} not stopped: {result.reason}; "
                        "close its pane if it keeps running"
                    )
                else:
                    ok = False
            if result.pane_residue:
                warnings.append(f"{identity}: {result.pane_residue}")
            services.append(
                ServiceOutcome(
                    identity,
                    state,
                    cause=cause,
                    detail=result.reason,
                    presence=(
                        PresenceState.ABSENT
                        if result.ok
                        else observation.presence
                    ),
                    ownership=observation.ownership,
                    instance_id=observation.instance_id,
                )
            )
        ordered = {item.service_id: item for item in services}
        return [ordered[identity] for identity in scope], warnings, ok, problems

    def _stop(self, scope: tuple[str, ...]) -> OperationResult:
        def body(
            _guard: CampaignLock,
            outcome: LockOutcome,
            context: Mapping[str, Any],
        ) -> OperationResult:
            _projected, _evidence, refused = self._observe_and_decide(
                LifecycleVerb.STOP, scope, context, outcome
            )
            if refused is not None:
                return refused
            services, warnings, ok, problems = self._stop_scope(
                scope, context, _projected
            )
            if not ok:
                exit_class, cause = ExitClass.FAILED, "STOP_FAILED"
                detail = "one or more scoped services were not proven STOPPED"
            elif problems:
                exit_class, cause = ExitClass.DEGRADED, ISOLATED_NOT_STOPPED
                detail = _isolated_detail(scope, problems)
            else:
                exit_class, cause = ExitClass.SUCCESS, ""
                detail = "requested scope is STOPPED"
            return _outcome(
                verb=LifecycleVerb.STOP,
                scope=scope,
                exit_class=exit_class,
                cause=cause,
                detail=detail,
                services=services,
                warnings=(*warnings, *problems),
                steps=("OBSERVE", "STOP"),
                lock_path=outcome.path,
                lock_reason=outcome.detail,
                reclaimed=outcome.reclaimed,
            )

        return self._mutating(LifecycleVerb.STOP, scope, body)

    def _resource_ready(
        self,
        scope: tuple[str, ...],
        context: Mapping[str, Any],
    ) -> tuple[bool, str]:
        resolution = dict(context)
        for identity in scope:
            fact = fact_for(identity)
            port = expected_port(fact, resolution)
            host = str(
                resolution.get("services", {}).get(identity, {}).get("host", "127.0.0.1")
            )
            proof = self.prove_reuse(port, host)
            if not proof.reusable:
                return False, f"{identity}: {proof.detail}"
        return True, ""

    def _restart(self, scope: tuple[str, ...], progress: Any = None) -> OperationResult:
        def body(
            guard: CampaignLock,
            outcome: LockOutcome,
            context: Mapping[str, Any],
        ) -> OperationResult:
            projected, _evidence, refused = self._observe_and_decide(
                LifecycleVerb.RESTART, scope, context, outcome
            )
            if refused is not None:
                return refused
            services, warnings, stopped, problems = self._stop_scope(
                scope, context, projected
            )
            warnings = [*warnings, *problems]
            # D3: an isolated member never holds the START of the others; it
            # follows the START rules on its own.
            spared = isolated_identities()
            held = tuple(identity for identity in scope if identity not in spared)
            if not stopped:
                return _outcome(
                    verb=LifecycleVerb.RESTART,
                    scope=scope,
                    exit_class=ExitClass.FAILED,
                    cause="STOP_FAILED",
                    detail="RESTART refused START after unresolved STOP",
                    services=services,
                    warnings=warnings,
                    steps=("OBSERVE", "STOP"),
                    lock_path=outcome.path,
                    lock_reason=outcome.detail,
                    reclaimed=outcome.reclaimed,
                )
            fresh = self.observe(context, SERVICE_FACTS)
            post = self._project(context, fresh, scope)
            blocking = [
                item
                for item in post
                if item.presence is not PresenceState.ABSENT
                and item.service_id not in spared
            ]
            if blocking:
                first = blocking[0]
                status = standalone_status(first)
                return _outcome(
                    verb=LifecycleVerb.RESTART,
                    scope=scope,
                    exit_class=ExitClass.FAILED,
                    cause=status.value,
                    detail=(
                        "RESTART refused START: "
                        f"{first.service_id} is {status.value} after STOP"
                    ),
                    services=tuple(
                        _from_observation(item, detail=item.evidence.diagnostic or "")
                        for item in post
                    ),
                    warnings=warnings,
                    steps=("OBSERVE", "STOP", "OBSERVE"),
                    lock_path=outcome.path,
                    lock_reason=outcome.detail,
                    reclaimed=outcome.reclaimed,
                )
            reusable, reuse_detail = self._resource_ready(held, context)
            if not reusable:
                return _outcome(
                    verb=LifecycleVerb.RESTART,
                    scope=scope,
                    exit_class=ExitClass.FAILED,
                    cause="RESOURCE",
                    detail="RESTART refused START: " + reuse_detail,
                    services=tuple(
                        _from_observation(item, state=LifecycleState.FAILED, cause="RESOURCE")
                        for item in post
                    ),
                    warnings=warnings,
                    steps=("OBSERVE", "STOP", "OBSERVE"),
                    lock_path=outcome.path,
                    lock_reason=outcome.detail,
                    reclaimed=outcome.reclaimed,
                )
            report = self.start_campaign(progress, facts=self._facts(scope), lock=guard)
            started = _from_campaign(report, scope)
            exit_class = _campaign_exit(report)
            if problems and exit_class is ExitClass.SUCCESS:
                # An isolated member that was not stopped is not a clean RESTART
                # even when START then found it running.
                exit_class = ExitClass.DEGRADED
            return _outcome(
                verb=LifecycleVerb.RESTART,
                scope=scope,
                exit_class=exit_class,
                cause=(
                    report.cause.value
                    if report.cause is not CampaignCause.NONE
                    else (ISOLATED_NOT_STOPPED if problems else "")
                ),
                detail=report.detail,
                services=started,
                warnings=(*warnings, *report.warnings),
                steps=("OBSERVE", "STOP", "OBSERVE", "START"),
                lock_path=outcome.path,
                lock_reason=outcome.detail,
                reclaimed=outcome.reclaimed,
            )

        return self._mutating(LifecycleVerb.RESTART, scope, body)


def run(verb: LifecycleVerb | str, scope: Sequence[str] = ()) -> OperationResult:
    """Module-level operation API. Production seams are the Bootstrap campaign."""
    return MainHostOperations().run(verb, scope)
