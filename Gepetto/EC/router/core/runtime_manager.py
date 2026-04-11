"""
---
Header_Standard: "V1.4"
Title: "Runtime Manager for Heavy Slot Lifecycle"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.Services.Router.Core.RuntimeManager"
FilePath: "Gepetto/services/router/core/runtime_manager.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Manages Heavy Slot lifecycle with state machine, concurrency control,
  health polling, and warmup. Enforces exclusive slot semantics.
  AP-4 (WP 3.4): Fire-and-forget status write-back to Registry DB.
  AP-4 (WP 3.4.1): SSH eliminated. All runtime lifecycle operations
  delegated to device-local Agent via HTTP (AD-3.18).
DocID: "runtime-manager-2925-001"
Visibility: "Visible"
Calls:
  - "Agent2 HTTP API (/runtime/*)"
  - "Gepetto.EC.Registry.Store"
DependsOn:
  - "pip:httpx@0.25.0"
---

"""

import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING

import httpx

from ..config.runtimes_schema import (
    HeavyState,
    RuntimesConfig,
    ProfileConfig,
)
from ..config.runtimes_loader import _instance_to_profile

if TYPE_CHECKING:
    from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


# ============================================================================
# Agent Resolve Result
# ============================================================================

@dataclass
class AgentResolveResult:
    """
    Normalized result from Spark-Agent /resolve call.

    States:
    - ok=True, payload={...} → Agent answered, check payload["validated"]
    - ok=False, agent_down=True → Network/timeout error
    - ok=False, error="..." → HTTP error (404, 500, etc.)
    """
    ok: bool
    agent_down: bool = False
    payload: dict | None = None
    error: str | None = None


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
        manager = RuntimeManager(config, agent_url, registry_store=store)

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
    ):
        """
        Initialize RuntimeManager.

        Args:
            config: Loaded RuntimesConfig
            agent_url: Agent2 base URL (e.g. "http://192.168.50.151:8000")
            registry_store: Optional RegistryStore for status write-back.
                            If None, status writes are silently skipped.
        """
        self.config = config
        self._agent_url = agent_url
        self._registry_store = registry_store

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
    # Agent2 HTTP Helpers (IC-14, AD-3.18)
    # =========================================================================

    async def _agent_post(
        self, path: str, json_data: dict, timeout: float = 10.0
    ) -> dict:
        """
        POST to Agent2 with JSON body and JSON response.

        Args:
            path: URL path (e.g. "/runtime/exec-script")
            json_data: Request body
            timeout: HTTP timeout in seconds (default 10s)

        Returns:
            Parsed JSON response dict

        Raises:
            httpx.HTTPError: On network, timeout, or HTTP status errors
            ValueError: If response is not valid JSON
        """
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                f"{self._agent_url}{path}", json=json_data
            )
            resp.raise_for_status()
            try:
                return resp.json()
            except Exception as e:
                raise ValueError(
                    f"Agent2 response not JSON "
                    f"(HTTP {resp.status_code}): {resp.text[:200]}"
                ) from e

    async def _agent_get(
        self, path: str, timeout: float = 10.0
    ) -> dict:
        """
        GET from Agent2 with JSON response.

        Args:
            path: URL path (e.g. "/runtime/container/{name}/running")
            timeout: HTTP timeout in seconds (default 10s)

        Returns:
            Parsed JSON response dict

        Raises:
            httpx.HTTPError: On network, timeout, or HTTP status errors
            ValueError: If response is not valid JSON
        """
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(f"{self._agent_url}{path}")
            resp.raise_for_status()
            try:
                return resp.json()
            except Exception as e:
                raise ValueError(
                    f"Agent2 response not JSON "
                    f"(HTTP {resp.status_code}): {resp.text[:200]}"
                ) from e

    # =========================================================================
    # Registry Status Write-Back (fire-and-forget)
    # =========================================================================

    def _registry_write_status(self, profile_id: str, status: str) -> None:
        """
        Fire-and-forget status write to Registry DB.

        S2 lifecycle MUST NOT depend on Registry writes succeeding (§3.14).
        Invalid transitions (e.g., stale status from crash) are logged
        and swallowed. Status is "last-known, not authoritative" (§3.4).

        Args:
            profile_id: runtime_profile_id in Registry
            status: Target status ("idle", "loading", "running", "error")
        """
        if self._registry_store is None:
            return
        try:
            self._registry_store.update_status(profile_id, status)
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
                all_instances = store.list_instances_with_models()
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
    # Spark-Agent Integration
    # =========================================================================

    async def resolve_via_agent(
        self,
        profile_id: str,
        overrides: dict
    ) -> AgentResolveResult:
        """
        Call Spark-Agent /resolve endpoint.

        Returns normalized AgentResolveResult:
        - ok=True, payload=response → Agent answered, check payload["validated"]
        - ok=False, agent_down=True → Network/timeout error
        - ok=False, error="..." → HTTP error (404, 500, etc.)

        Args:
            profile_id: Profile to resolve
            overrides: Parameter overrides (e.g., {"kv_cache_budget": 0.85})

        Returns:
            AgentResolveResult with normalized state
        """
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(
                    f"{self._agent_url}/resolve",
                    json={
                        "profile_id": profile_id,
                        "overrides": overrides
                    }
                )

                if response.status_code == 404:
                    return AgentResolveResult(
                        ok=False,
                        error=f"Profile not found: {profile_id}"
                    )

                if response.status_code >= 400:
                    return AgentResolveResult(
                        ok=False,
                        error=f"Agent error: HTTP {response.status_code}"
                    )

                return AgentResolveResult(
                    ok=True,
                    payload=response.json()
                )

        except httpx.RequestError as e:
            logger.warning(f"Agent unreachable: {e}")
            return AgentResolveResult(
                ok=False,
                agent_down=True,
                error=f"Agent unreachable: {e}"
            )

    # =========================================================================
    # Failure Reporting
    # =========================================================================

    async def _post_failure_report(self, payload: dict) -> None:
        """Async HTTP POST to Agent /report-failure. Called as fire-and-forget task."""
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"{self._agent_url}/report-failure", json=payload
                )
                logger.info(
                    "Failure reported to agent: profile=%s reason=%s http=%d",
                    payload.get("profile_id"),
                    payload.get("reason"),
                    resp.status_code,
                )
        except Exception as e:
            logger.warning("Failed to report failure to agent (non-fatal): %s", e)

    def _report_failure_to_agent(
        self,
        *,
        profile_id: str,
        container_name: str,
        reason: str,
        effective_argv: list[str] | None,
    ) -> None:
        """
        Best-effort failure report to Spark-Agent.

        Fire-and-forget: schedules async task, never raises, never blocks.
        Agent will inspect container, classify failure, and update Capability Store.

        Args:
            profile_id: Which profile failed
            container_name: Docker container name (for docker inspect/logs)
            reason: SCRIPT_FAILED | HEALTH_TIMEOUT | WARMUP_FAILED
            effective_argv: Positional argv from last /resolve (may be empty for legacy)
        """
        payload = {
            "profile_id": profile_id,
            "container_name": container_name,
            "reason": reason,
            "effective_argv": effective_argv or [],
        }
        try:
            asyncio.create_task(self._post_failure_report(payload))
        except Exception as e:
            # Ultra-defensive: event loop issues should not break failure path
            logger.warning("Could not schedule failure report task (non-fatal): %s", e)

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

    async def load_profile(
        self,
        profile_id: str,
        overrides: dict = None
    ) -> None:
        """
        Load a Heavy profile with C3 parameter resolution.

        Lifecycle:
        1. Resolve via Spark-Agent (validate, clamp, expand)
        2. Stop current profile if different
        3. Run start script via Agent2 HTTP
        4. Health poll with backoff
        5. Warmup request
        6. Set READY

        Fallback Rules (Agent unreachable):
        - With overrides: ABORT (overrides cannot be applied)
        - Without overrides: Legacy start with safe defaults

        Status write-back to Registry at key lifecycle points.
        Writes are fire-and-forget — lifecycle never depends on them.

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
        self._warnings = []  # Clear warnings from previous resolve

        async with self._operation_lock:
            try:
                # Resolve via Spark-Agent
                result = await self.resolve_via_agent(profile_id, overrides)

                # Fallback Rules
                if result.agent_down:
                    if overrides:
                        # Overrides + Agent down → ABORT
                        self._set_error("Agent unreachable. Overrides cannot be applied.")
                        return
                    else:
                        # No overrides + Agent down → Legacy start with warning
                        logger.warning("Agent unreachable. Starting with safe defaults.")
                        self._warnings.append({
                            "code": "AGENT_DEGRADED",
                            "message": "Agent unreachable. Started with safe defaults."
                        })
                        # Continue with legacy start (no argv)
                        exec_config = None
                elif not result.ok:
                    self._set_error(result.error)
                    return
                else:
                    # Agent responded - check validation
                    payload = result.payload
                    if not payload["validated"]:
                        error_msg = payload["errors"][0]["message"] if payload.get("errors") else "Validation failed"
                        self._set_error(error_msg)
                        return

                    # Store warnings for UI
                    self._warnings = payload.get("warnings", [])
                    exec_config = payload["effective_launch"]["exec"]

                    # Cache effective max_seq_len from resolve result
                    eff_params = payload.get("effective_launch", {}).get("preview", {}).get("effective", {})
                    if "max_context" in eff_params:
                        self._effective_max_seq_len = int(eff_params["max_context"])
                        logger.info(f"Cached effective max_seq_len={self._effective_max_seq_len} from agent resolve")
                    else:
                        logger.warning("No max_context in agent resolve — falling back to YAML default")

                # Auto-cleanup from ERROR or stop different active profile
                if self._active_profile:
                    if self._state == HeavyState.ERROR:
                        logger.info("Auto-cleanup from ERROR state before new load")
                        await self._stop_internal()
                    elif self._active_profile.id != profile_id:
                        logger.info(f"Stopping current profile {self._active_profile.id}")
                        await self._stop_internal()

                # Check cancel
                if self._cancel_requested:
                    logger.info("Load cancelled before start")
                    self._set_state(HeavyState.STOPPED)
                    return

                # === STARTING ===
                self._set_state(HeavyState.STARTING, "Starting container...")

                # Write "loading" to Registry
                self._registry_write_status(profile_id, "loading")

                # Determine script name and argv
                if exec_config:
                    script_name = exec_config["script_name"]
                    argv = exec_config.get("argv", [])
                else:
                    # Legacy fallback - use profile's start_script
                    script_name = profile.start_script
                    argv = []

                # Check cancel
                if self._cancel_requested:
                    logger.info("Load cancelled before script execution")
                    self._set_state(HeavyState.STOPPED)
                    return

                # Run start script via Agent2 HTTP (AD-3.18)
                if argv:
                    logger.info(f"Starting profile {profile_id} with argv={argv}")
                else:
                    logger.info(f"Starting profile {profile_id} (legacy, no argv)")

                agent_result = await self._agent_post(
                    "/runtime/exec-script",
                    {"script": script_name, "argv": argv if argv else []},
                    timeout=60.0,
                )

                if agent_result.get("returncode", -1) != 0:
                    stderr = agent_result.get("stderr", "")[:200]
                    self._set_error(f"Start script failed: {stderr}")
                    self._registry_write_status(profile_id, "error")
                    self._report_failure_to_agent(
                        profile_id=profile_id,
                        container_name=profile.container_name,
                        reason="SCRIPT_FAILED",
                        effective_argv=argv,
                    )
                    return

                self._active_profile = profile

                # === CHECKING ===
                health_result = await self._health_poll(profile)

                if health_result == "CANCELLED":
                    logger.info("Load cancelled during health check")
                    await self._stop_internal()
                    return

                if health_result == "CONTAINER_EXITED":
                    self._set_error("Container exited during startup (alive-guard)")
                    self._registry_write_status(profile_id, "error")
                    self._report_failure_to_agent(
                        profile_id=profile_id,
                        container_name=profile.container_name,
                        reason="CONTAINER_EXITED_EARLY",
                        effective_argv=argv,
                    )
                    return

                if health_result != "READY":
                    self._set_error("Health check timeout - endpoint never became ready")
                    self._registry_write_status(profile_id, "error")
                    self._report_failure_to_agent(
                        profile_id=profile_id,
                        container_name=profile.container_name,
                        reason="HEALTH_TIMEOUT",
                        effective_argv=argv,
                    )
                    return

                # === WARMING ===
                self._set_state(HeavyState.WARMING, "Warming up model...")
                warmup_ok = await self._warmup(profile)

                if self._cancel_requested:
                    logger.info("Load cancelled during warmup")
                    await self._stop_internal()
                    return

                if not warmup_ok:
                    self._set_error("Warmup failed - model not responding correctly")
                    self._registry_write_status(profile_id, "error")
                    self._report_failure_to_agent(
                        profile_id=profile_id,
                        container_name=profile.container_name,
                        reason="WARMUP_FAILED",
                        effective_argv=argv,
                    )
                    return

                # === READY ===
                self._set_state(HeavyState.READY, "Ready")

                # Write "running" to Registry
                self._registry_write_status(profile_id, "running")

                logger.info(f"Profile {profile_id} is READY")

            except httpx.HTTPError as e:
                logger.exception(f"Agent2 HTTP error loading profile {profile_id}")
                self._set_error(f"Agent2 error: {e}")
                self._registry_write_status(profile_id, "error")
            except Exception as e:
                logger.exception(f"Error loading profile {profile_id}")
                self._set_error(str(e))
                self._registry_write_status(profile_id, "error")
            finally:
                self._active_task = None

    # =========================================================================
    # Health Polling
    # =========================================================================

    async def _is_container_running(self, container_name: str) -> bool | None:
        """
        Check via Agent2 HTTP whether a Docker container is still running.

        Used by Alive-Guard to detect early container exits during health polling.
        Conservative: returns None on any error (caller keeps polling).

        Returns:
            True  — container running (coldstart OK, keep waiting)
            False — container exited or removed (crash, abort immediately)
            None  — check failed (Agent2 error, keep polling)
        """
        try:
            result = await self._agent_get(
                f"/runtime/container/{container_name}/running"
            )
            running = result.get("running")
            if running is True:
                return True
            if running is False:
                return False
            logger.debug("Alive-Guard: unexpected response: %s", result)
            return None
        except httpx.HTTPError as e:
            logger.debug("Alive-Guard: Agent2 check failed (non-fatal): %s", e)
            return None
        except Exception as e:
            logger.debug("Alive-Guard: unexpected error (non-fatal): %s", e)
            return None

    async def _health_poll(self, profile: ProfileConfig) -> str:
        """
        Poll health endpoint with backoff intervals.

        Checks _cancel_requested between attempts.
        Alive-Guard: checks container liveness after each failed HTTP poll.

        Args:
            profile: Profile to check

        Returns:
            "READY" — health check passed
            "TIMEOUT" — all checks exhausted
            "CANCELLED" — cancel flag set
            "CONTAINER_EXITED" — container died during startup
        """
        self._set_state(HeavyState.CHECKING, "Starting health checks...")

        health_config = self.config.runtimes.heavy.health_defaults
        backoff = health_config.backoff_sec
        timeout = health_config.timeout_sec

        self._health_max = len(backoff)
        self._health_attempted = 0
        last_error = None

        start_time = asyncio.get_event_loop().time()

        for i, wait_sec in enumerate(backoff):
            # Check cancel flag
            if self._cancel_requested:
                logger.info("Health poll cancelled")
                return "CANCELLED"

            self._health_attempted = i + 1

            # Calculate remaining time
            elapsed = asyncio.get_event_loop().time() - start_time
            remaining = max(0, int(timeout - elapsed))

            # Update activity
            self._activity = f"Health check {i+1}/{len(backoff)} (~{remaining}s remaining)"

            # Check hard timeout
            if elapsed >= timeout:
                logger.warning(f"Health check hard timeout after {elapsed:.0f}s")
                return "TIMEOUT"

            # Wait before check
            await asyncio.sleep(wait_sec)

            # Try health check
            logger.info(
                f"[Health] Attempt {i+1}/{len(backoff)} "
                f"URL={profile.health_url} timeout=5s"
            )
            try:
                async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
                    response = await client.get(profile.health_url)
                    if response.status_code == 200:
                        logger.info(f"Health check passed after {i+1} attempts")
                        return "READY"
                    else:
                        last_error = f"HTTP {response.status_code}"
                        logger.info(f"Health check {i+1}: HTTP {response.status_code}")
            except httpx.TimeoutException:
                last_error = "timeout"
                logger.info(f"Health check {i+1}: timeout")
            except httpx.ConnectError as e:
                last_error = f"ConnectError: {e}"
                logger.info(f"Health check {i+1}: ConnectError: {e}")
            except Exception as e:
                last_error = f"{type(e).__name__}: {e}"
                logger.warning(f"[Health] Attempt {i+1} failed: {last_error}")

            # --- Alive-Guard: don't poll a dead container ---
            alive = await self._is_container_running(profile.container_name)
            if alive is False:
                logger.warning(
                    "Alive-Guard: container %s exited during startup",
                    profile.container_name,
                )
                return "CONTAINER_EXITED"
            # alive is True → coldstart, keep waiting
            # alive is None → Agent2 failed, keep waiting (conservative)

        logger.warning(f"Health check failed after {len(backoff)} attempts. Last error: {last_error}")
        return "TIMEOUT"

    # =========================================================================
    # Warmup
    # =========================================================================

    async def _warmup(self, profile: ProfileConfig) -> bool:
        """
        Send warmup request to verify model is truly ready.

        Uses OpenAI-compatible chat endpoint.

        Args:
            profile: Profile to warm up

        Returns:
            True if warmup successful, False otherwise
        """
        if self._cancel_requested:
            logger.info("Warmup cancelled")
            return False

        warmup_config = profile.warmup

        try:
            async with httpx.AsyncClient(timeout=warmup_config.timeout_sec) as client:
                response = await client.post(
                    f"{profile.endpoint}/v1/chat/completions",
                    json={
                        "model": profile.model_name,
                        "messages": [
                            {"role": "user", "content": warmup_config.prompt}
                        ],
                        "max_tokens": warmup_config.max_tokens,
                        "temperature": 0.0
                    }
                )

                if response.status_code == 200:
                    data = response.json()
                    # Verify we got an actual response
                    if data.get("choices") and len(data["choices"]) > 0:
                        choice = data["choices"][0]
                        msg = choice.get("message", {})
                        # Warmup is a vital sign, not a quality check.
                        # Reasoning models may return reasoning_content: ""
                        # (empty string, NOT None) — that's still a live model.
                        # Use 'is not None' instead of truthy check because
                        # "" is falsy in Python but means "model responded".
                        has_content = msg.get("content") is not None
                        has_reasoning = msg.get("reasoning_content") is not None
                        if has_content or has_reasoning:
                            logger.info("Warmup successful (content=%s, reasoning=%s)",
                                        type(msg.get("content")).__name__,
                                        type(msg.get("reasoning_content")).__name__)
                            return True
                        logger.debug(f"Warmup response keys: {list(msg.keys())}")
                        logger.debug(f"Warmup message values: content={msg.get('content')!r}, reasoning={msg.get('reasoning_content')!r}")

                logger.warning(f"Warmup failed: HTTP {response.status_code}")
                return False

        except httpx.TimeoutException:
            logger.warning("Warmup timed out")
            return False
        except Exception as e:
            logger.warning(f"Warmup exception: {type(e).__name__}: {e}")
            return False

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
            result = await self._agent_post(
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

        # Write "idle" to Registry (fire-and-forget)
        self._registry_write_status(profile.id, "idle")

        self._active_profile = None
        self._cancel_requested = False
        self._health_attempted = 0
        self._health_max = 0
        self._effective_max_seq_len = None
        self._set_state(HeavyState.STOPPED)


# ============================================================================
# CLI Entry Point (for testing)
# ============================================================================

if __name__ == "__main__":
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s: %(message)s",
        datefmt="%H:%M:%S"
    )

    async def test_runtime_manager():
        from Gepetto.services.router.config import load_runtimes

        print("Loading config...")
        config = load_runtimes()

        print("Creating RuntimeManager with Agent2 HTTP...")
        agent_url = config.spark.get_agent_url()
        manager = RuntimeManager(config, agent_url)

        # Test 1: Initial status
        print("\n=== Test 1: Initial Status ===")
        status = manager.get_status()
        print(f"State: {status['state']}")
        print(f"Profile: {status['active_profile_id']}")
        assert status['state'] == 'STOPPED', "Expected STOPPED"
        print("✓ Initial state is STOPPED")

        # Test 2: List profiles
        print("\n=== Test 2: List Profiles ===")
        profiles = manager.get_profiles()
        print(f"Found {len(profiles)} profiles:")
        for p in profiles:
            print(f"  - {p.id} ({p.runtime})")
        assert len(profiles) == 8, f"Expected 8 profiles, got {len(profiles)}"
        print("✓ All 8 profiles found")

        # Test 3: try_begin_load with invalid profile
        print("\n=== Test 3: Invalid Profile ===")
        try:
            manager.try_begin_load("nonexistent-profile")
            print("✗ Should have raised ValueError")
            return False
        except ValueError as e:
            print(f"✓ Correctly rejected: {e}")

        # Test 4: try_begin_load with valid profile
        print("\n=== Test 4: Valid Profile Check ===")
        can_load = manager.try_begin_load("vllm-qwen32b-nvfp4")
        assert can_load, "Should be able to load"
        print("✓ try_begin_load returned True")

        print("\n=== All basic tests passed! ===")
        return True

    success = asyncio.run(test_runtime_manager())
    sys.exit(0 if success else 1)
