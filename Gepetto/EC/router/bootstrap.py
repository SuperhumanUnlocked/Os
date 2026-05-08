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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Bootstrap-time stale-state cleanup for runtime_instances.
#   BL-051 AP-7 7-ε, Concept §2.5: probes Spark-Agent for live containers
#   on profiles claiming LOADING/RUNNING, demotes orphans to OFF via
#   RuntimeLifecycleStore. Conservative: only confirmed-dead containers
#   are demoted; probe failures, missing container_name, and exceptions
#   leave the row untouched. Best-effort — never blocks bootstrap beyond
#   the configured per-probe timeout budget.
# DocID: "router-bootstrap-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Registry.RegistryStore.list_instances"
#   - "Gepetto.EC.Registry.RuntimeLifecycleStore.mark_runtime_off"
#   - "Gepetto.EC.Router.Core.Health.is_container_running"
# DependsOn:
#   - "Gepetto.EC.Registry"
#   - "Gepetto.EC.Router.Core.Health"
# ---

"""
S2 Bootstrap stale-state cleanup (BL-051 AP-7 7-ε).

On every S2 startup, runtime_instances rows may carry stale LOADING/RUNNING
status from a crashed previous run. Concept §2.5 mandates a probe-based
cleanup that demotes orphan rows to OFF before the router starts serving
requests.

Strategy: hybrid probe.
  - For each instance with runtime_status ∈ {LOADING, RUNNING}:
      * If container_name is missing → leave untouched (cannot probe).
      * Probe Spark-Agent via is_container_running().
      * Only on confirmed False → mark_runtime_off().
      * On True / None / Exception → leave untouched.
  - Per-probe timeout is short (3s default) to keep bootstrap snappy even
    when the agent is unreachable.

Audit-event emission is out-of-scope (NEEDS-EPOPTIS-CONTRACT). Structured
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

    Iterates every instance in the registry. For rows with a stale
    runtime_status, asks the Spark-Agent whether the named container is
    still alive. Only confirmed-dead containers are demoted to OFF.

    Args:
        registry_store: Source of all runtime_instances rows.
        lifecycle_store: Single-writer surface for runtime_status mutations
                         (Concept §2.5; cutover completed in 7-δ).
        agent_url: Spark-Agent base URL for the liveness probe.
        probe_timeout: Per-probe HTTP timeout in seconds. Default 3s.

    Returns:
        Counter dict with the following keys (sums to total rows):
          - checked: rows whose status was in STALE_RUNTIME_STATUSES
          - marked_off: rows demoted via mark_runtime_off (probe == False)
          - left_running: rows confirmed alive (probe == True)
          - probe_failed: rows where probe returned None or raised
          - missing_container_name: rows with no container_name to probe
          - skipped_status: rows with non-stale status (OFF/ERROR/etc.)

        Note: checked == marked_off + left_running + probe_failed +
        missing_container_name. checked + skipped_status == total rows.

    Best-effort contract: never raises. Any per-instance failure is logged
    and counted as probe_failed; the loop continues with the next instance
    so a single bad row cannot block bootstrap.
    """
    counters = {
        "checked": 0,
        "marked_off": 0,
        "left_running": 0,
        "probe_failed": 0,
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
                lifecycle_store.mark_runtime_off(inst.runtime_profile_id)
                counters["marked_off"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "stale_state_cleanup: profile=%s mark_runtime_off "
                    "raised %s: %s; counting as probe_failed",
                    inst.runtime_profile_id,
                    type(exc).__name__,
                    exc,
                )
                counters["probe_failed"] += 1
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
