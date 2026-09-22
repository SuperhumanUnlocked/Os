# ---
# Header_Standard: "V1.4"
# Title: "Heavy Runtime State Reconciler"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Core.Reconciler"
# FilePath: "Gepetto/EC/router/core/_reconciler.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   reconcile_heavy_scope: the single sanctioned Heavy reconciler. Observes an
#   explicit row subset through an injected observer and converges every
#   VERIFIED-absent row to OFF via RuntimeLifecycleStore. Uncertainty and
#   liveness never write. Device-neutral: no config, no agent URL, no device
#   vocabulary — the caller supplies both the subset and the observer.
# DocID: "runtime-reconciler-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Registry.RuntimeLifecycleStore.mark_dead_runtime_off"
# DependsOn: []
# ---

"""
Heavy runtime state reconciliation — physical observation to persisted status.

One rule decides every write: a row is demoted ONLY when the physical runtime
was observed to be ABSENT. Uncertainty is not absence, and a reconciler that
cannot tell must leave the row exactly as it found it — the alternative is
tearing down a healthy runtime because a probe timed out.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Awaitable, Callable, Iterable, Optional, Protocol, Sequence

from ._observation import PresenceState, RuntimeObservation, indeterminate

# Observations are I/O-bound and independent, so they run concurrently: a scope
# of N rows must cost about one timeout, not N of them, or a dead agent turns
# startup into an N x timeout stall. The bound exists so a large scope cannot
# open an unbounded number of sockets at once.
DEFAULT_MAX_CONCURRENT_OBSERVATIONS = 8

DEFAULT_OBSERVATION_TIMEOUT = 10.0


class ReconcileAction(str, Enum):
    """What the reconciler did to one row, and why.

    Exactly one action per row. The three NO_WRITE/NOOP values are distinct on
    purpose: "already OFF", "alive, correctly not written" and "could not tell"
    are three different healthy outcomes, and collapsing them would hide a
    silently unreachable agent behind a clean summary.

    NO_WORKLOAD is the fourth, added in BL-152 AP-7. It is NOT a fifth flavour
    of uncertainty: it says the row names nothing that could be observed and
    the Registry agrees nothing ever ran under it, so there is no fact here to
    be uncertain ABOUT. It is the only action that does not vote on the
    scope-global verdict — see `RuntimeManager.reconcile_control`.
    """

    WROTE_OFF = "WROTE_OFF"
    NOOP_OFF = "NOOP_OFF"
    NO_WRITE_ALIVE = "NO_WRITE_ALIVE"
    NO_WRITE_INDETERMINATE = "NO_WRITE_INDETERMINATE"
    NO_WORKLOAD = "NO_WORKLOAD"
    WRITE_FAILED = "WRITE_FAILED"


@dataclass(frozen=True)
class RowReconcileResult:
    """Typed outcome for one row. Frozen — a result is a record of what
    happened, not a mutable accumulator."""

    runtime_profile_id: str
    persisted_status: str
    presence: PresenceState
    instance_id: Optional[str]
    action: ReconcileAction
    diagnostic: Optional[str] = None


class ReconcilableRow(Protocol):
    """Structural row contract. A Protocol rather than the Registry dataclass:
    the reconciler must not depend on the Registry's model, and this states the
    three fields it actually reads."""

    runtime_profile_id: str
    container_name: Optional[str]
    runtime_status: str


def names_no_workload(row: ReconcilableRow) -> bool:
    """True when this row cannot correspond to any incarnation, ever.

    BOTH clauses are load-bearing, and the conjunction is what makes the
    non-voting verdict in `reconcile_control` safe rather than convenient:

      no `container_name`   the observer identifies a workload by name and by
                            nothing else, so there is no name under which a
                            container for this row could exist. A start cannot
                            have created one either: a launch projects from a
                            row the emitter accepted, and the emitter requires
                            the column.
      persisted `OFF`       closes the one case the first clause leaves open —
                            a row whose name was CLEARED after something ran
                            under it. No CLI path can do that today, but the
                            store API can, and "nothing could be running" must
                            not rest on which writer happened to be used. Here
                            the Registry's own lifecycle record agrees that
                            nothing was ever attached.

    Generatability is deliberately NOT the test. A row can fail to generate on
    `dtype`, or on a `start_script` that names the wrong file, while carrying a
    `container_name` that once ran — and excluding THAT row from the scope
    would be the unobserved absence claim BL-143 exists to forbid.
    """
    return (
        not (getattr(row, "container_name", None) or "").strip()
        and getattr(row, "runtime_status", None) == "OFF"
    )


class LifecycleWriter(Protocol):
    """The single sanctioned write the reconciler is allowed to perform."""

    def mark_dead_runtime_off(self, runtime_profile_id: str) -> bool: ...


ObserverFn = Callable[..., Awaitable[RuntimeObservation]]


async def _observe_one(
    row: ReconcilableRow,
    observe: ObserverFn,
    timeout: float,
    semaphore: asyncio.Semaphore,
) -> RuntimeObservation:
    """Observe one row, converting every failure into INDETERMINATE.

    The injected observer is expected to be total, but the reconciler cannot
    depend on that: an observer that raises would otherwise abort the whole
    scope through asyncio.gather and leave the remaining rows unexamined.
    """
    # Stripped: a whitespace-only name is not a name. Passing it through would
    # send the observer a garbage workload, and a garbage workload reads as
    # ABSENT — which would demote a row on no evidence at all.
    workload_name = (row.container_name or "").strip()
    if not workload_name:
        # M4: nothing to observe. Not an error and not absence — the row simply
        # names no physical runtime, so the observer is never called.
        return indeterminate(
            workload_name="",
            diagnostic=(
                "row carries no workload name; nothing to observe "
                "(no probe attempted)"
            ),
        )

    async with semaphore:
        try:
            return await observe(workload_name, timeout=timeout)
        except Exception as e:  # noqa: BLE001 — uncertainty, never absence
            return indeterminate(
                workload_name=workload_name,
                diagnostic=f"observer raised: {type(e).__name__}: {e}",
            )


def _apply_one(
    row: ReconcilableRow,
    observation: RuntimeObservation,
    lifecycle_store: LifecycleWriter,
) -> RowReconcileResult:
    """Decide and perform the write for one already-observed row.

    Synchronous and called serially by design — the lifecycle store is backed
    by one SQLite connection, so concurrent writes would contend on it. Only
    the observations are worth parallelising; the writes are local and cheap.
    """
    persisted = row.runtime_status
    presence = observation.presence
    instance_id = observation.instance_id
    diagnostic = observation.physical_evidence.diagnostic

    # Decided on the ROW, before any reading of the observation, because the
    # question this answers is not "what did the device say" — nothing was
    # asked. `_observe_one` returns INDETERMINATE without calling the observer
    # for a nameless row, so this branch is the only honest reading of it: the
    # uncertainty is an artefact of there being nothing to observe, not a fact
    # about a device. Reported as its own action so the row still appears in
    # the results with its diagnostic, while `reconcile_control` can leave it
    # out of the scope-global verdict.
    if names_no_workload(row):
        return RowReconcileResult(
            runtime_profile_id=row.runtime_profile_id,
            persisted_status=persisted,
            presence=presence,
            instance_id=None,
            action=ReconcileAction.NO_WORKLOAD,
            diagnostic=(
                diagnostic
                or "row names no workload and is persisted OFF; "
                   "nothing could be running under it"
            ),
        )

    if presence is PresenceState.ALIVE:
        return RowReconcileResult(
            runtime_profile_id=row.runtime_profile_id,
            persisted_status=persisted,
            presence=presence,
            instance_id=instance_id,
            action=ReconcileAction.NO_WRITE_ALIVE,
            diagnostic=diagnostic,
        )

    if presence is not PresenceState.ABSENT:
        return RowReconcileResult(
            runtime_profile_id=row.runtime_profile_id,
            persisted_status=persisted,
            presence=presence,
            instance_id=None,
            action=ReconcileAction.NO_WRITE_INDETERMINATE,
            diagnostic=diagnostic,
        )

    # Verified ABSENT from here on.
    if persisted == "OFF":
        return RowReconcileResult(
            runtime_profile_id=row.runtime_profile_id,
            persisted_status=persisted,
            presence=presence,
            instance_id=None,
            action=ReconcileAction.NOOP_OFF,
            diagnostic=diagnostic,
        )

    try:
        lifecycle_store.mark_dead_runtime_off(row.runtime_profile_id)
    except Exception as e:  # noqa: BLE001 — one bad row must not stop the scope
        return RowReconcileResult(
            runtime_profile_id=row.runtime_profile_id,
            persisted_status=persisted,
            presence=presence,
            instance_id=None,
            action=ReconcileAction.WRITE_FAILED,
            diagnostic=(
                f"observed ABSENT but the lifecycle write failed: "
                f"{type(e).__name__}: {e}"
            ),
        )

    return RowReconcileResult(
        runtime_profile_id=row.runtime_profile_id,
        persisted_status=persisted,
        presence=presence,
        instance_id=None,
        action=ReconcileAction.WROTE_OFF,
        diagnostic=diagnostic,
    )


async def reconcile_heavy_scope(
    rows: Iterable[ReconcilableRow],
    observe: ObserverFn,
    lifecycle_store: LifecycleWriter,
    *,
    timeout: float = DEFAULT_OBSERVATION_TIMEOUT,
    max_concurrent: int = DEFAULT_MAX_CONCURRENT_OBSERVATIONS,
) -> tuple[RowReconcileResult, ...]:
    """Converge every verified-absent row in `rows` to OFF.

    rows            explicit subset the caller has already scoped (the Heavy
                    boundary is the caller's to draw, not this module's).
    observe         async (workload_name, *, timeout) -> RuntimeObservation.
                    Injected, so this module needs no agent address and no
                    knowledge of what kind of device answers.
    lifecycle_store the single sanctioned writer surface.

    Writes ONLY on verified ABSENT with a persisted status other than OFF.
    ALIVE and INDETERMINATE never write, in any persisted state.

    TOTAL: never raises. Every per-row failure becomes a typed result and the
    remaining rows are still reconciled — a reconciler that aborts halfway
    leaves the registry in a state nobody planned.

    Returns one result per input row, in input order.
    """
    scope: Sequence[ReconcilableRow] = list(rows)
    if not scope:
        return ()

    semaphore = asyncio.Semaphore(max(1, max_concurrent))
    observations = await asyncio.gather(
        *(_observe_one(row, observe, timeout, semaphore) for row in scope)
    )

    return tuple(
        _apply_one(row, observation, lifecycle_store)
        # strict: `observations` is gather() over `scope`, so the lengths are
        # equal by construction — strict=True asserts that rather than assuming it.
        for row, observation in zip(scope, observations, strict=True)
    )


def summarize(results: Iterable[RowReconcileResult]) -> dict[str, int]:
    """Count results per action, every action present even at zero.

    A zero that is printed is evidence; a zero that is absent from the dict is
    indistinguishable from a counter nobody incremented.
    """
    counts = {action.value: 0 for action in ReconcileAction}
    for result in results:
        counts[result.action.value] += 1
    return counts
