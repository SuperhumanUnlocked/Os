"""
---
Header_Standard: "V1.4"
Title: "Runtime Manager for Heavy Slot Lifecycle"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core.RuntimeManager"
FilePath: "Gepetto/EC/router/core/runtime_manager.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Manages Heavy Slot lifecycle with state machine, concurrency control,
  health polling, and warmup. UI-state-machine layer (Concept v0.8.4 §2.5)
  enforces single-active per client; backend allows multi-active per device
  (BL-051 AP-7 7-α).
  AP-4 (WP 3.4): Fire-and-forget status write-back to Registry DB.
  AP-4 (WP 3.4.1): SSH eliminated. All runtime lifecycle operations
  delegated to device-local Agent via HTTP (AD-3.18).
  Agent2 HTTP helpers extracted to _agent_helpers.py.
DocID: "runtime-manager-2925-001"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.Core.AgentHelpers"
  - "Gepetto.EC.Registry.Store"
DependsOn:
  - "pip:httpx@0.25.0"
---

"""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

import httpx

from ..config.runtimes_schema import (
    HeavyState,
    RuntimesConfig,
    ProfileConfig,
)
from ..config.runtimes_loader import _instance_to_profile
from ._agent_helpers import (
    AgentResolveResult,
    agent_post,
    resolve_via_agent as _resolve_via_agent,
    report_failure_to_agent,
)
from ._health import (
    health_poll,
    warmup,
)

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore
    from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore

logger = logging.getLogger(__name__)


class RuntimeManager:
    """
    Manages Heavy Slot lifecycle.

    Responsibilities:
    - Enforce exclusivity (only one profile active)
    - Execute start/stop scripts via Agent2 HTTP (AD-3.18)
    - Poll health endpoint with backoff
    - Run warmup request
    - Maintain state machine
    - Prevent concurrent operations via task registry
    - Fire-and-forget status write-back to Registry DB

    State Machine:
        STOPPED → STARTING → CHECKING → WARMING → READY
                                                    ↓
        STOPPED ← STOPPING ←────────────────────────┘
            ↑
          ERROR ← (any failure)

    Usage:
        manager = RuntimeManager(
            config, agent_url,
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

        if manager.try_begin_load("vllm-qwen32b-nvfp4"):
            task = asyncio.create_task(manager.load_profile("vllm-qwen32b-nvfp4"))
            manager.set_active_task(task)

        status = manager.get_status()
        await manager.stop()
    """

    def __init__(
        self,
        config: RuntimesConfig,
        agent_url: str,
        registry_store: Optional["RegistryStore"] = None,
        lifecycle_store: Optional["RuntimeLifecycleStore"] = None,
    ):
        """
        Initialize RuntimeManager.

        Args:
            config: Loaded RuntimesConfig
            agent_url: Agent2 base URL (e.g. "http://192.168.50.151:8000")
            registry_store: Optional RegistryStore for read-side surfaces
                            (profile listing etc.). NOT used for status
                            writes anymore — see lifecycle_store.
            lifecycle_store: Optional RuntimeLifecycleStore — produktive
                             single-writer surface for status transitions
                             (BL-051 AP-7 7-δ cutover). If None, status
                             writes are silently skipped (no fallback to
                             registry_store.update_status by design).
        """
        self.config = config
        self._agent_url = agent_url
        self._registry_store = registry_store
        self._lifecycle_store = lifecycle_store

        # State
        self._state = HeavyState.STOPPED
        self._active_profile: Optional[ProfileConfig] = None
        self._since = datetime.now(timezone.utc)
        self._last_error: Optional[str] = None
        self._activity: Optional[str] = None
        self._health_attempted = 0
        self._health_max = 0

        # Concurrency control
        self._operation_lock = asyncio.Lock()
        self._active_task: Optional[asyncio.Task] = None
        self._cancel_requested = False

        self._warnings: list[dict] = []

        self._effective_max_seq_len: Optional[int] = None

        logger.info(
            "RuntimeManager initialized (agent_url=%s, registry_store=%s)",
            agent_url,
            "active" if registry_store else "none",
        )

    # =========================================================================
    # Registry Status Write-Back (fire-and-forget)
    # =========================================================================

    def _registry_write_status(self, profile_id: str, status: str) -> None:
        """
        Fire-and-forget status write via the lifecycle single-writer surface.

        BL-051 AP-7 7-δ cutover: writes go through
        RuntimeLifecycleStore.update_runtime_lifecycle(), which is the
        produktive single-writer per Concept §2.5. There is intentionally
        NO fallback to RegistryStore.update_status() — keeping that path
        alive would be a hidden second writer.

        S2 lifecycle MUST NOT depend on Registry writes succeeding (§3.14).
        Invalid transitions (e.g., stale status from crash) are logged
        and swallowed. Status is "last-known, not authoritative" (§3.4).

        Args:
            profile_id: runtime_profile_id in Registry
            status: Target canonical status (OFF | LOADING | RUNNING | ERROR)
        """
        if self._lifecycle_store is None:
            return
        try:
            self._lifecycle_store.update_runtime_lifecycle(profile_id, status)
            logger.debug("Registry status: %s → %s", profile_id, status)
        except ValueError as e:
            # Invalid transition (e.g., stale status from previous crash)
            logger.warning("Registry status transition rejected (non-fatal): %s", e)
        except Exception as e:
            logger.warning("Registry status write failed (non-fatal): %s", e)

    # =========================================================================
    # State Management
    # =========================================================================

    def _set_state(self, state: HeavyState, activity: Optional[str] = None) -> None:
        """
        Update state, timestamp, and activity.

        Args:
            state: New state
            activity: Optional activity description
        """
        old_state = self._state
        self._state = state
        self._since = datetime.now(timezone.utc)
        self._activity = activity

        # Clear error on non-error state
        if state != HeavyState.ERROR:
            self._last_error = None

        logger.info(f"State: {old_state.value} → {state.value}" +
                   (f" ({activity})" if activity else ""))

    def _set_error(self, error: str) -> None:
        """
        Set error state with message.

        Args:
            error: Error message (will be truncated to 200 chars)
        """
        self._state = HeavyState.ERROR
        self._since = datetime.now(timezone.utc)
        self._last_error = error[:200]
        self._activity = None
        self._active_task = None
        logger.error(f"Heavy ERROR: {error}")

    def get_status(self) -> dict:
        """
        Return current status for API.

        Returns:
            HeavyStatus dict matching API schema
        """
        return {
            "state": self._state.value,
            "active_profile_id": self._active_profile.id if self._active_profile else None,
            "active_runtime": self._active_profile.runtime if self._active_profile else None,
            "since": self._since.isoformat(),
            "last_error": self._last_error,
            "activity": self._activity,
            "health_checks": {
                "attempted": self._health_attempted,
                "max": self._health_max
            } if self._health_max > 0 else None,
            "warnings": self._warnings
        }

    def get_active_profile(self) -> Optional[ProfileConfig]:
        """
        Return currently active profile if READY.

        Returns:
            ProfileConfig if state is READY, None otherwise
        """
        if self._state == HeavyState.READY and self._active_profile:
            return self._active_profile
        return None

    # =========================================================================
    # Profile Lookup
    # =========================================================================

    def _get_live_profiles(self) -> list[ProfileConfig]:
        """Read Heavy profiles live from Registry DB (BL-002).

        Opens a fresh RegistryStore per call to avoid WAL staleness.
        Returns empty list if Registry is unavailable (fail-closed).
        """
        from Gepetto.EC.registry.store import RegistryStore

        env_spark_host = os.environ.get("GEPETTO_SPARK_HOST")
        try:
            with RegistryStore() as store:
                all_instances = store.list_instances()
        except Exception as e:
            logger.warning("Registry DB unavailable for profile read: %s", e)
            return []

        profiles = []
        for inst in all_instances:
            if inst.runtime == "ollama":
                continue
            profile = _instance_to_profile(inst, env_spark_host)
            if profile is not None:
                profiles.append(profile)
        return profiles

    def _find_profile(self, profile_id: str) -> Optional[ProfileConfig]:
        """Find profile by ID (live read from Registry, BL-002)."""
        for profile in self._get_live_profiles():
            if profile.id == profile_id:
                return profile
        return None

    def get_profiles(self) -> list[ProfileConfig]:
        """Return all configured Heavy profiles (live read from Registry, BL-002)."""
        return self._get_live_profiles()

    def get_effective_max_seq_len(self) -> Optional[int]:
        """
        Return effective max_seq_len for truncation budget.

        Priority: Override from last agent resolve > YAML profile default.
        Returns None if no profile is active.
        """
        if not self._active_profile:
            return None
        return self._effective_max_seq_len or self._active_profile.max_seq_len

    # =========================================================================
    # Spark-Agent Integration (public API for heavy.py)
    # =========================================================================

    async def resolve_via_agent(self, profile_id: str, overrides: dict) -> AgentResolveResult:
        """Delegate to _agent_helpers. Used by heavy.py resolve-preview API."""
        return await _resolve_via_agent(self._agent_url, profile_id, overrides)

    # =========================================================================
    # Concurrency Control
    # =========================================================================

    def try_begin_load(self, profile_id: str) -> bool:
        """
        Atomically check if load can begin.

        Must be called BEFORE creating the load task.

        Args:
            profile_id: ID of profile to load

        Returns:
            True if load can proceed, False if operation in progress

        Raises:
            ValueError: Profile not found
        """
        # Validate profile exists
        profile = self._find_profile(profile_id)
        if not profile:
            raise ValueError(f"Profile not found: {profile_id}")

        # Check if another task is running
        if self._active_task is not None and not self._active_task.done():
            logger.warning(f"Load rejected: operation in progress")
            return False

        # Reset cancel flag
        self._cancel_requested = False
        return True

    def set_active_task(self, task: asyncio.Task) -> None:
        """
        Register the active load task.

        Args:
            task: The asyncio task running load_profile
        """
        self._active_task = task

    def is_operation_in_progress(self) -> bool:
        """Check if a load/stop operation is in progress."""
        return self._active_task is not None and not self._active_task.done()

    # =========================================================================
    # Load Profile
    # =========================================================================

    _ABORT = object()  # Sentinel for phase abort

    async def load_profile(
        self,
        profile_id: str,
        overrides: dict = None
    ) -> None:
        """
        Load a Heavy profile with C3 parameter resolution.

        Lifecycle phases: resolve → cleanup → start → health → warmup → ready.
        Each phase returns a success/abort signal; load_profile orchestrates.

        Args:
            profile_id: ID of profile to load
            overrides: Parameter overrides (e.g., {"kv_cache_budget": 0.85})

        Note:
            Call try_begin_load() first to ensure exclusivity.
        """
        profile = self._find_profile(profile_id)
        if not profile:
            self._set_error(f"Profile not found: {profile_id}")
            return

        overrides = overrides or {}
        self._warnings = []

        async with self._operation_lock:
            try:
                # Phase 1: Resolve via Agent
                exec_config = await self._resolve_phase(profile_id, overrides)
                if exec_config is self._ABORT:
                    return

                # Phase 2: Pre-start cleanup + cancel check
                if not await self._pre_start_cleanup(profile_id):
                    return

                # Phase 3: Start container
                argv = await self._start_phase(profile, profile_id, exec_config)
                if argv is self._ABORT:
                    return

                # Phase 4: Health check
                if not await self._health_phase(profile, profile_id, argv):
                    return

                # Phase 5: Warmup
                if not await self._warmup_phase(profile, profile_id, argv):
                    return

                # Phase 6: Ready
                self._set_state(HeavyState.READY, "Ready")
                self._registry_write_status(profile_id, "RUNNING")
                logger.info("Profile %s is READY", profile_id)

            except httpx.HTTPError as e:
                logger.exception("Agent2 HTTP error loading profile %s", profile_id)
                self._set_error(f"Agent2 error: {e}")
                self._registry_write_status(profile_id, "ERROR")
            except Exception as e:
                logger.exception("Error loading profile %s", profile_id)
                self._set_error(str(e))
                self._registry_write_status(profile_id, "ERROR")
            finally:
                self._active_task = None

    # -- Phase methods --------------------------------------------------------

    async def _resolve_phase(self, profile_id: str, overrides: dict):
        """
        Phase 1: Resolve via Spark-Agent.

        Handles fallback rules (agent down + overrides → abort).
        Caches effective max_seq_len from resolve result.

        Returns:
            exec_config dict (or None for legacy) on success, _ABORT on failure.
        """
        result = await _resolve_via_agent(self._agent_url, profile_id, overrides)

        if result.agent_down:
            if overrides:
                self._set_error("Agent unreachable. Overrides cannot be applied.")
                return self._ABORT
            logger.warning("Agent unreachable. Starting with safe defaults.")
            self._warnings.append({
                "code": "AGENT_DEGRADED",
                "message": "Agent unreachable. Started with safe defaults.",
            })
            return None  # Legacy start (no argv)

        if not result.ok:
            self._set_error(result.error)
            return self._ABORT

        payload = result.payload
        if not payload["validated"]:
            error_msg = payload["errors"][0]["message"] if payload.get("errors") else "Validation failed"
            self._set_error(error_msg)
            return self._ABORT

        self._warnings = payload.get("warnings", [])
        exec_config = payload["effective_launch"]["exec"]

        # Cache effective max_seq_len
        eff_params = payload.get("effective_launch", {}).get("preview", {}).get("effective", {})
        if "max_context" in eff_params:
            self._effective_max_seq_len = int(eff_params["max_context"])
            logger.info("Cached effective max_seq_len=%d from agent resolve", self._effective_max_seq_len)
        else:
            logger.warning("No max_context in agent resolve — falling back to YAML default")

        return exec_config

    async def _pre_start_cleanup(self, profile_id: str) -> bool:
        """
        Phase 2: Auto-cleanup from ERROR or stop different active profile.

        Returns:
            True to proceed, False if cancelled.
        """
        if self._active_profile:
            if self._state == HeavyState.ERROR:
                logger.info("Auto-cleanup from ERROR state before new load")
                await self._stop_internal()
            elif self._active_profile.id != profile_id:
                logger.info("Stopping current profile %s", self._active_profile.id)
                await self._stop_internal()

        if self._cancel_requested:
            logger.info("Load cancelled before start")
            self._set_state(HeavyState.STOPPED)
            return False
        return True

    async def _start_phase(self, profile: ProfileConfig, profile_id: str, exec_config):
        """
        Phase 3: Start container via Agent2.

        Returns:
            argv list on success, _ABORT on failure.
        """
        self._set_state(HeavyState.STARTING, "Starting container...")
        self._registry_write_status(profile_id, "LOADING")

        if exec_config:
            script_name = exec_config["script_name"]
            argv = exec_config.get("argv", [])
        else:
            script_name = profile.start_script
            argv = []

        if self._cancel_requested:
            logger.info("Load cancelled before script execution")
            self._set_state(HeavyState.STOPPED)
            return self._ABORT

        if argv:
            logger.info("Starting profile %s with argv=%s", profile_id, argv)
        else:
            logger.info("Starting profile %s (legacy, no argv)", profile_id)

        agent_result = await agent_post(
            self._agent_url,
            "/runtime/exec-script",
            {"script": script_name, "argv": argv if argv else []},
            timeout=60.0,
        )

        if agent_result.get("returncode", -1) != 0:
            stderr = agent_result.get("stderr", "")[:200]
            self._set_error(f"Start script failed: {stderr}")
            self._registry_write_status(profile_id, "ERROR")
            report_failure_to_agent(
                self._agent_url,
                profile_id=profile_id,
                container_name=profile.container_name,
                reason="SCRIPT_FAILED",
                effective_argv=argv,
            )
            return self._ABORT

        self._active_profile = profile
        return argv

    async def _health_phase(self, profile: ProfileConfig, profile_id: str, argv: list) -> bool:
        """
        Phase 4: Health check with alive-guard.

        Returns:
            True if healthy, False on failure or cancel.
        """
        health_result = await self._health_poll(profile)

        if health_result == "CANCELLED":
            logger.info("Load cancelled during health check")
            await self._stop_internal()
            return False

        if health_result == "CONTAINER_EXITED":
            self._set_error("Container exited during startup (alive-guard)")
            self._registry_write_status(profile_id, "ERROR")
            report_failure_to_agent(
                self._agent_url,
                profile_id=profile_id,
                container_name=profile.container_name,
                reason="CONTAINER_EXITED_EARLY",
                effective_argv=argv,
            )
            return False

        if health_result != "READY":
            self._set_error("Health check timeout - endpoint never became ready")
            self._registry_write_status(profile_id, "ERROR")
            report_failure_to_agent(
                self._agent_url,
                profile_id=profile_id,
                container_name=profile.container_name,
                reason="HEALTH_TIMEOUT",
                effective_argv=argv,
            )
            return False

        return True

    async def _warmup_phase(self, profile: ProfileConfig, profile_id: str, argv: list) -> bool:
        """
        Phase 5: Warmup request.

        Returns:
            True if warmed up, False on failure or cancel.
        """
        self._set_state(HeavyState.WARMING, "Warming up model...")
        warmup_ok = await self._warmup(profile)

        if self._cancel_requested:
            logger.info("Load cancelled during warmup")
            await self._stop_internal()
            return False

        if not warmup_ok:
            self._set_error("Warmup failed - model not responding correctly")
            self._registry_write_status(profile_id, "ERROR")
            report_failure_to_agent(
                self._agent_url,
                profile_id=profile_id,
                container_name=profile.container_name,
                reason="WARMUP_FAILED",
                effective_argv=argv,
            )
            return False

        return True

    # =========================================================================
    # Health Polling (delegates to _health module)
    # =========================================================================

    async def _health_poll(self, profile: ProfileConfig) -> str:
        """Poll health endpoint with backoff. Delegates to _health.health_poll."""
        self._set_state(HeavyState.CHECKING, "Starting health checks...")
        health_config = self.config.runtimes.heavy.health_defaults

        def _progress(attempted, max_a, remaining):
            self._health_attempted = attempted
            self._health_max = max_a
            self._activity = f"Health check {attempted}/{max_a} (~{remaining}s remaining)"

        result, self._health_attempted, self._health_max = await health_poll(
            health_url=profile.health_url,
            container_name=profile.container_name,
            agent_url=self._agent_url,
            backoff=health_config.backoff_sec,
            timeout=health_config.timeout_sec,
            cancel_fn=lambda: self._cancel_requested,
            progress_fn=_progress,
        )
        return result

    # =========================================================================
    # Warmup (delegates to _health module)
    # =========================================================================

    async def _warmup(self, profile: ProfileConfig) -> bool:
        """Send warmup request. Delegates to _health.warmup."""
        if self._cancel_requested:
            logger.info("Warmup cancelled")
            return False
        return await warmup(
            endpoint=profile.endpoint,
            model_name=profile.model_name,
            prompt=profile.warmup.prompt,
            max_tokens=profile.warmup.max_tokens,
            timeout_sec=profile.warmup.timeout_sec,
        )

    # =========================================================================
    # Stop
    # =========================================================================

    async def stop(self, cancel: bool = False) -> dict:
        """
        Stop current Heavy profile.

        If a load operation is in progress and cancel=True,
        sets cancel flag and waits for graceful termination.

        Args:
            cancel: If True, also cancel any running load operation

        Returns:
            {"ok": True, "was_running": bool, "was_cancelled": bool}
        """
        was_running = self._active_profile is not None
        was_cancelled = False

        # If load is in progress, request cancellation
        if cancel and self._active_task is not None and not self._active_task.done():
            self._cancel_requested = True
            was_cancelled = True
            logger.info("Cancel requested for running load operation")

            # Wait for task to finish (with timeout)
            try:
                await asyncio.wait_for(self._active_task, timeout=10.0)
            except asyncio.TimeoutError:
                logger.warning("Load task did not finish within 10s after cancel")

        # Perform stop
        async with self._operation_lock:
            await self._stop_internal()

        return {"ok": True, "was_running": was_running, "was_cancelled": was_cancelled}

    async def _stop_internal(self) -> None:
        """
        Internal stop logic (must hold operation_lock).
        """
        if not self._active_profile:
            self._set_state(HeavyState.STOPPED)
            return

        profile = self._active_profile
        logger.info(f"Stopping profile {profile.id}")

        self._set_state(HeavyState.STOPPING, "Stopping container...")

        try:
            result = await agent_post(
                self._agent_url,
                "/runtime/exec-script",
                {"script": profile.stop_script, "argv": [profile.container_name]},
                timeout=30.0,
            )
            # Log but don't fail on stop errors (idempotent)
            if result.get("returncode", -1) != 0:
                logger.warning(
                    f"Stop script returned {result.get('returncode')}: "
                    f"{result.get('stderr', '')[:100]}"
                )
        except httpx.HTTPError as e:
            # Stop errors are warnings, not failures
            logger.warning(f"Agent2 stop error (continuing): {e}")
        except Exception as e:
            # Catch-all for JSON decode errors etc.
            logger.warning(f"Stop error (continuing): {e}")

        # Write "OFF" to Registry (fire-and-forget)
        self._registry_write_status(profile.id, "OFF")

        self._active_profile = None
        self._cancel_requested = False
        self._health_attempted = 0
        self._health_max = 0
        self._effective_max_seq_len = None
        self._set_state(HeavyState.STOPPED)
