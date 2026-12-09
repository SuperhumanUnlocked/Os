"""
S2 bootstrap runtime state reconciliation.

After a crash, runtime_instances rows can claim a status no physical runtime
backs. On every S2 startup the Heavy rows are observed and every VERIFIED-absent
one is converged to OFF before the router serves requests.

Scope is deliberately NOT filtered by status. A row claiming OFF while a
container is in fact alive is just as wrong as the reverse, and a status filter
would decide, before observing anything, which disagreements are allowed to
exist. Observing the whole Heavy subset costs one timeout, because the
reconciler observes concurrently.

Audit-event emission is out-of-scope (NEEDS-EPOPTIS-CONTRACT); structured
logging stands in as the pre-Epoptis form.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from os_organism.EC.registry.store import ALWAYS_ON_RUNTIMES

from .core._reconciler import (
    DEFAULT_OBSERVATION_TIMEOUT,
    ObserverFn,
    ReconcilableRow,
    RowReconcileResult,
    reconcile_heavy_scope,
    summarize,
)

if TYPE_CHECKING:
    from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    from os_organism.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)

# Per-observation timeout for the bootstrap pass. Kept short so an unreachable
# agent costs startup one timeout in total, not one per row.
BOOTSTRAP_PROBE_TIMEOUT_SECONDS: float = 3.0


def select_heavy_rows(instances: "list[ReconcilableRow]") -> list[ReconcilableRow]:
    """The Heavy subset, drawn here rather than inside the reconciler.

    Heavy is expressed by exclusion against ALWAYS_ON_RUNTIMES — the single
    in-tree spelling of that boundary. runtime_instances holds only Heavy rows
    today (migrations 008/009 moved Ollama to its own table), so this filter is
    currently a no-op; it stays because the reconciler must be handed an
    explicitly scoped subset, never left to infer one.
    """
    return [
        inst for inst in instances
        if getattr(inst, "runtime", None) not in ALWAYS_ON_RUNTIMES
    ]


async def reconcile_runtime_state_at_startup(
    registry_store: "RegistryStore",
    lifecycle_store: "RuntimeLifecycleStore",
    observe: ObserverFn,
    probe_timeout: float = BOOTSTRAP_PROBE_TIMEOUT_SECONDS,
) -> tuple[RowReconcileResult, ...]:
    """Reconcile persisted Heavy status against physical reality at startup.

    Best-effort contract: never raises. A failure to read the registry yields an
    empty result rather than an exception, because reconciliation is a
    correction pass — it must never be the reason the router fails to start.

    Returns one typed result per Heavy row.
    """
    try:
        instances = registry_store.list_instances()
    except Exception as exc:  # noqa: BLE001 — best-effort, log and continue
        logger.warning(
            "runtime_state_reconcile: could not read registry rows (%s: %s); "
            "skipping reconciliation",
            type(exc).__name__, exc,
        )
        return ()

    rows = select_heavy_rows(instances)

    results = await reconcile_heavy_scope(
        rows, observe, lifecycle_store, timeout=probe_timeout,
    )

    logger.info(
        "runtime_state_reconcile: %d Heavy row(s) observed; %s",
        len(results), summarize(results),
    )
    for result in results:
        if result.action.value in ("WROTE_OFF", "WRITE_FAILED"):
            logger.info(
                "runtime_state_reconcile: profile=%s %s -> %s (%s) reason=%s",
                result.runtime_profile_id,
                result.persisted_status,
                "OFF" if result.action.value == "WROTE_OFF" else result.persisted_status,
                result.action.value,
                result.diagnostic,
            )

    return results
