# ---
# Header_Standard: "V1.4"
# Title: "S2 Bootstrap Stale-State Cleanup"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Bootstrap"
# FilePath: "Gepetto/EC/router/bootstrap.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Bootstrap-time stale-state cleanup for runtime_instances.
#   Probes Spark-Agent for live containers on profiles claiming
#   LOADING/RUNNING and asks RuntimeLifecycleStore to reconcile confirmed-dead
#   ones to OFF over existing lifecycle edges.
#   Conservative: only confirmed-dead containers are reconciled; probe
#   failures, missing container_name, and exceptions leave the row
#   untouched. Best-effort — never blocks bootstrap beyond the
#   configured per-probe timeout budget.
# DocID: "router-bootstrap-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Registry.RegistryStore.list_instances"
#   - "Gepetto.EC.Registry.RuntimeLifecycleStore.mark_dead_runtime_off"
#   - "Gepetto.EC.Router.Core.Health.is_container_running"
# DependsOn:
#   - "Gepetto.EC.Registry"
#   - "Gepetto.EC.Router.Core.Health"
# ---

"""
S2 Bootstrap stale-state cleanup.

On every S2 startup, runtime_instances rows may carry stale LOADING/RUNNING
status from a crashed previous run. A hybrid probe asks the Spark-Agent
whether each claimed container is alive and demotes only confirmed-dead
rows to OFF before the router starts serving requests.

Audit-event emission is out-of-scope (NEEDS-EPOPTIS-CONTRACT); structured
logging stands in as the pre-Epoptis form.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .core._health import is_container_running

if TYPE_CHECKING:
    from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


# Status values that may be stale after a crash and require a liveness probe.
# OFF and ERROR are terminal-from-S2-perspective and never demoted by cleanup.
STALE_RUNTIME_STATUSES = frozenset({"LOADING", "RUNNING"})

# Per-probe HTTP timeout for the bootstrap cleanup. Kept short so a dead
# agent does not stall startup beyond N_active * BOOTSTRAP_PROBE_TIMEOUT.
BOOTSTRAP_PROBE_TIMEOUT_SECONDS: float = 3.0


async def cleanup_stale_runtime_state(
    registry_store: "RegistryStore",
    lifecycle_store: "RuntimeLifecycleStore",
    agent_url: str,
    probe_timeout: float = BOOTSTRAP_PROBE_TIMEOUT_SECONDS,
) -> dict[str, int]:
    """Probe-based stale cleanup for runtime_instances at S2 startup.

    For each instance with a stale runtime_status, asks the Spark-Agent
    whether the named container is alive; only confirmed-dead rows are
    demoted to OFF via lifecycle_store (the single-writer surface).

    Returns a counter dict where
        checked == marked_off + left_running + probe_failed +
                   reconcile_failed + missing_container_name
    and checked + skipped_status == total rows.

    `probe_failed` means the liveness question went unanswered.
    `reconcile_failed` means it WAS answered "dead" and the lifecycle write then
    failed — a different fault, in a different component, and folding it into
    probe_failed reported a deterministic contract violation as a flaky agent.

    Best-effort contract: never raises. Any per-instance failure is logged,
    counted, and the loop continues so one bad row cannot block bootstrap.
    """
    counters = {
        "checked": 0,
        "marked_off": 0,
        "left_running": 0,
        "probe_failed": 0,
        "reconcile_failed": 0,
        "missing_container_name": 0,
        "skipped_status": 0,
    }

    instances = registry_store.list_instances()

    for inst in instances:
        if inst.runtime_status not in STALE_RUNTIME_STATUSES:
            counters["skipped_status"] += 1
            continue

        counters["checked"] += 1

        if not inst.container_name:
            logger.warning(
                "stale_state_cleanup: profile=%s status=%s has no "
                "container_name; cannot probe, leaving as-is",
                inst.runtime_profile_id,
                inst.runtime_status,
            )
            counters["missing_container_name"] += 1
            continue

        try:
            running = await is_container_running(
                agent_url,
                inst.container_name,
                timeout=probe_timeout,
            )
        except Exception as exc:  # noqa: BLE001 — best-effort, log and continue
            logger.warning(
                "stale_state_cleanup: profile=%s status=%s probe raised "
                "%s: %s; leaving as-is (best-effort)",
                inst.runtime_profile_id,
                inst.runtime_status,
                type(exc).__name__,
                exc,
            )
            counters["probe_failed"] += 1
            continue

        if running is False:
            logger.info(
                "stale_state_cleanup: profile=%s old_status=%s "
                "reason=container_not_running -> OFF",
                inst.runtime_profile_id,
                inst.runtime_status,
            )
            try:
                lifecycle_store.mark_dead_runtime_off(inst.runtime_profile_id)
                counters["marked_off"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "stale_state_cleanup: profile=%s status=%s probe said "
                    "container is dead but reconciliation raised %s: %s; "
                    "leaving as-is (best-effort)",
                    inst.runtime_profile_id,
                    inst.runtime_status,
                    type(exc).__name__,
                    exc,
                )
                counters["reconcile_failed"] += 1
        elif running is True:
            counters["left_running"] += 1
        else:  # None — probe completed but result was indeterminate
            logger.warning(
                "stale_state_cleanup: profile=%s status=%s probe failed; "
                "leaving as-is (best-effort)",
                inst.runtime_profile_id,
                inst.runtime_status,
            )
            counters["probe_failed"] += 1

    logger.info("stale_state_cleanup completed: %s", counters)
    return counters
