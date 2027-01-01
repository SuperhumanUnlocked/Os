"""Heavy Slot lifecycle manager: state machine, concurrency control, health
polling and warmup, single-active per client in the UI layer, with lifecycle
operations delegated to the device agent over HTTP.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from typing import TYPE_CHECKING, Optional

from ..config.runtimes_loader import (
    ProfileProjectionIssue,
    _instance_to_profile,
    project_heavy_profiles,
)
from ..config.runtimes_schema import (
    ControlState,
    HeavyState,
    ProfileConfig,
    RuntimesConfig,
)
from . import _cold, _startup
from . import _runtime_v2 as v2
from ._agent_helpers import (
    AgentResolveResult,
    agent_post,
    report_failure_to_agent,
)
from ._agent_helpers import (
    resolve_via_agent as _resolve_via_agent,
)
from ._health import (
    HealthVerdict,
    health_poll,
    warmup,
)
from ._inventory import (
    DEFAULT_INVENTORY_TIMEOUT,
    InventoryRead,
    InventoryStatus,
    read_profile_inventory,
)
from ._observation import (
    PresenceState,
    ReadinessState,
    indeterminate,
    observe_runtime,
)
from ._reconciler import reconcile_heavy_scope
from .deploy_state import (
    DeployState,
    deploy_refusal_payload,
    deploy_refusal_text,
    derive_deploy_state,
)

if TYPE_CHECKING:
    from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
    from os_organism.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)

# Allow the installed 120s dispatch and the Agent's physical checks to finish.
AGENT_MUTATION_TIMEOUT_SEC = 150.0


class OperationInProgress(Exception):
    """The single operation slot is held by something else.

    Raised before any work is attempted, so a caller that sees it knows
    nothing was started and nothing needs undoing.
    """

def _agent_refusal_codes(payload: object) -> str:
    """The Agent's own error codes/fields, appended to a refusal — never its text.

    The Agent already names exactly why it refused (e.g. UNSUPPORTED_OVERRIDE on
    `max_context` from a stale client). Reporting only "did not validate" tells
    the operator nothing they can act on, which is how one rejected request gets
    retried unchanged. Codes and field names are contract vocabulary and safe to
    surface; the Agent's message may quote submitted values, so it stays out.
    """
    if not isinstance(payload, dict):
        return ""
    codes: list[str] = []
    for error in payload.get("errors") or []:
        if not isinstance(error, dict):
            continue
        code = error.get("code")
        if not isinstance(code, str) or not code:
            continue
        field = error.get("field")
        codes.append(
            f"{code}({field})" if isinstance(field, str) and field else code
        )
    return f" [{', '.join(codes)}]" if codes else ""


@dataclass(frozen=True)
class RefreshOutcome:
    """Result of one operator-triggered refresh.

    Frozen: a settled record of what the refresh found, not a handle onto
    manager state that could drift after the fact.

    ok=False means the refresh was REFUSED (an operation was in flight) and
    nothing was observed, written or changed; `reason` says why.
    """

    ok: bool
    control_state: str
    readiness: str
    attached_profile_id: Optional[str]
    instance_id: Optional[str]
    diagnostics: tuple[str, ...] = ()
    reason: Optional[str] = None


class RuntimeManager:
    """
    Manages Heavy Slot lifecycle.

    Responsibilities:
    - Enforce exclusivity (only one profile active)
    - Bind productive commands to Agent v2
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

    Load protocol: try_begin_load() -> create_task(load_profile) -> set_active_task().
    """

    def __init__(
        self,
        config: RuntimesConfig,
        agent_url: str,
        registry_store: Optional["RegistryStore"] = None,
        lifecycle_store: Optional["RuntimeLifecycleStore"] = None,
        observe=None,
        read_inventory=None,
        read_ollama=None,
    ):
        """
        Initialize RuntimeManager.

        registry_store: read-side only (profile listing) — NOT for status
        writes; see lifecycle_store.
        lifecycle_store: single-writer surface for status transitions. If None,
        status writes are silently skipped (no fallback to
        registry_store.update_status — by design).
        observe: async (workload_name, *, timeout) -> RuntimeObservation, used
        only by the readiness path's process-loss re-observation. Injected so a
        test can supply one; defaults to the typed observer bound to this
        manager's agent_url, so no new configuration is introduced.
        read_inventory: async (agent_url, *, timeout) -> InventoryRead, the
        device's profile inventory. Injected for the same reason `observe` is,
        and it matters more: since BL-152 AP-3B-2b the START PATH reads it and
        since AP-4 the PROFILE LISTING does too, so a test that drives
        `load_profile` or `GET /api/profiles` without supplying one would open
        a socket to whatever `agent_url` names.
        `TestTheDeviceReadingPathsCannotReachTheNetwork` makes omitting it a
        test failure rather than a habit.
        """
        self.config = config
        self._agent_url = agent_url
        self._read_ollama = read_ollama
        self._registry_store = registry_store
        self._lifecycle_store = lifecycle_store
        self._observe = observe if observe is not None else partial(
            observe_runtime, agent_url
        )
        self._read_inventory = (
            read_inventory if read_inventory is not None
            else read_profile_inventory
        )

        self._state = HeavyState.STOPPED
        self._active_profile: Optional[ProfileConfig] = None

        # Scope-global control facts. Both are set EXPLICITLY and
        # never inferred from _active_task: that field says whether this process
        # is busy, which is not the same question as whether this Router knows
        # what it controls. Startup begins not knowing.
        self._control_state = ControlState.RECONCILING
        self._control_diagnostic: Optional[str] = None
        self._readiness = ReadinessState.INDETERMINATE
        self._instance_id: Optional[str] = None
        self._ready_device = None

        self._since = datetime.now(timezone.utc)
        self._last_error: Optional[str] = None
        self._progress = None
        self._activity: Optional[str] = None
        self._health_attempted = 0
        self._health_max = 0

        self._operation_lock = asyncio.Lock()
        self._active_task: Optional[asyncio.Task] = None
        self._load_task = None
        self._cancel_outcome = None
        self._evidence = v2.evidence
        self.trial = None
        self._chat = None
        self._chat_handoff = False
        self._cancel_requested = False
        # Host-process exit is not Heavy cancel. Reusing `_cancel_requested`
        # would let an in-flight load run cancel→`_stop_internal()` as a
        # containment side effect of Router shutdown.
        self._host_exiting = False
        self._cold_cancel = asyncio.Event()

        self._warnings: list[dict] = []

        # Rows the last Heavy projection pass refused, and why. Empty until
        # the first live read: this is not boot state carried forward, it is
        # the result of the most recent pass, and the accessor below never
        # hands it back without running one.
        self._profile_projection_issues: tuple[ProfileProjectionIssue, ...] = ()

        # The deploy verdict that last refused a start, or None. Typed, so a
        # reader branches on a member of a closed set instead of parsing the
        # `_last_error` text beside it. Replaced on every refusal and cleared
        # by a start that gets through; it is not history.
        self._last_deploy_refusal = None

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

        Writes go through RuntimeLifecycleStore.update_runtime_lifecycle(),
        the produktive single-writer. There is intentionally NO fallback to
        RegistryStore.update_status() — keeping that path alive would be a
        hidden second writer.

        S2 lifecycle MUST NOT depend on Registry writes succeeding.
        Invalid transitions (e.g., stale status from crash) are logged
        and swallowed. Status is "last-known, not authoritative".

        status: canonical OFF | LOADING | RUNNING | ERROR.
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
        """Update state, timestamp, and activity."""
        old_state = self._state
        self._state = state
        self._since = datetime.now(timezone.utc)
        self._activity = activity

        if state != HeavyState.ERROR:
            self._last_error = None

        logger.info(f"State: {old_state.value} → {state.value}" +
                   (f" ({activity})" if activity else ""))

    # Short, stable activity label for every task-level start refusal. One
    # value rather than one per cause: the cause is already spelled out in
    # last_error, and a UI that renders activity wants a caption, not a essay.
    REFUSAL_ACTIVITY = "Start refused"

    def _set_refusal(self, reason: str) -> None:
        """Publish a task-level start refusal on the status projection.

        A refusal is NOT an error: nothing was attempted, nothing broke, and
        the runtime the operator already has is untouched. So HeavyState, the
        control axis, readiness, `_since` and the attach memory all stay
        exactly as the refusing gate found them — `test_refusal_changes_no_state`
        pins that — and this is deliberately not `_set_error`, which would
        drive the manager into ERROR for a load that correctly declined to run.

        What changes is only what the operator can SEE. A refusal reported to
        the log alone is a refusal the caller of POST /api/heavy/load never
        learns about: AP-4a S7 observed 202 Accepted, state READY, last_error
        null, and the refusal visible nowhere but a WARNING line.

        Cleared by the next `_set_state`, like any other non-ERROR message.
        """
        self._last_error = reason[:200]
        self._activity = self.REFUSAL_ACTIVITY

    def _reset_health_progress(self) -> None:
        """Drop the health-poll counters along with the attach they described.

        `health_checks` on the status projection is progress through ONE load's
        poll. Once the attach memory is gone the counters describe a runtime
        this process no longer claims, and they are stale rather than merely
        old: AP-4a S5 observed `attempted: 29` still being served next to
        STOPPED/UNRESOLVED, which reads as an operation in flight. Every site
        that clears `_active_profile` clears these too.
        """
        self._health_attempted = 0
        self._health_max = 0

    def _set_error(self, error: str) -> None:
        """Set error state (message truncated to 200 chars)."""
        self._state = HeavyState.ERROR
        self._since = datetime.now(timezone.utc)
        self._last_error = error[:200]
        self._activity = None
        # _active_task is deliberately NOT cleared here. Every _set_error call
        # site is inside load_profile, whose `finally` clears the task where it
        # actually finishes; clearing it early published "no operation running"
        # while the coroutine was still executing, so try_begin_load admitted a
        # second load that then blocked on _operation_lock instead of being
        # refused with 409.
        logger.error(f"Heavy ERROR: {error}")

    def get_status(self) -> dict:
        """Return status dict (HeavyStatus API schema).

        Two axes in one snapshot: the lifecycle fields, and the
        control fields read straight off the explicit accessors and the pure
        `can_*` predicates. Read here rather than derived so the UI renders one
        consistent snapshot instead of recomputing control truth from `state`.
        """
        progress = self._progress if self._state in (HeavyState.STARTING, HeavyState.CHECKING, HeavyState.WARMING) else None
        return {
            "state": self._state.value,
            "active_profile_id": progress.owner["profile"] if progress else (
                self._active_profile.id if self._active_profile else None),
            "active_runtime": "vllm" if progress else (self._active_profile.runtime if self._active_profile else None),
            "since": self._since.isoformat(),
            "last_error": self._last_error,
            "activity": progress.text(self._state == HeavyState.WARMING) if progress else self._activity,
            "health_checks": {
                "attempted": self._health_attempted,
                "max": self._health_max
            } if self._health_max > 0 else None,
            "warnings": self._warnings,
            "control_state": self.get_control_state().value,
            "readiness": self.get_readiness().value,
            "instance_id": self.get_instance_id(),
            "can_start": self.can_start(),
            "can_stop": self.can_stop(),
            "can_refresh": self.can_refresh(),
            # WHY the scope is unresolved, not just that it is.
            # Held here since AP-2B but published only on the refresh response,
            # so an operator who had not just pressed Refresh could see the
            # UNRESOLVED badge and never the reason. Reported only in that
            # state — carrying a stale reason next to CONTROLLED would be a
            # worse lie than carrying none.
            "control_diagnostic": (
                self._control_diagnostic
                if self._control_state is ControlState.UNRESOLVED
                else None
            ),
        }

    def get_active_profile(self) -> Optional[ProfileConfig]:
        """Return active profile if state is READY, else None."""
        if self._state == HeavyState.READY and self._active_profile:
            return self._active_profile
        return None

    # =========================================================================
    # Startup Control Reconciliation
    # =========================================================================

    # Row outcomes that conclusively say "no live runtime here".
    _CONCLUSIVE_ABSENT_ACTIONS = frozenset({"NOOP_OFF", "WROTE_OFF"})
    # Row outcomes that mean the scope could not be resolved at all.
    _INCONCLUSIVE_ACTIONS = frozenset({"NO_WRITE_INDETERMINATE", "WRITE_FAILED"})
    # Row outcomes that say nothing about the slot either way, and therefore
    # do not vote. A row that names no workload and is persisted OFF could not
    # be running under any name, so its silence is not uncertainty about the
    # scope — counting it as such let ONE staged `add-instance` row refuse the
    # Start of every other profile. Kept as an EXPLICIT set
    # rather than an omission: the `unknown_action` clause below treats every
    # action it does not recognise as inconclusive, so an action that is merely
    # left out of the first two sets still unresolves the scope.
    _NON_VOTING_ACTIONS = frozenset({"NO_WORKLOAD"})

    def get_control_state(self) -> ControlState:
        """Scope-global control state. Explicit, never derived."""
        return self._control_state

    def get_readiness(self) -> ReadinessState:
        """Readiness axis, independent of control state and of HeavyState."""
        return self._readiness

    def get_instance_id(self) -> Optional[str]:
        """Incarnation identity of the attached runtime, if any."""
        return self._instance_id

    def get_attached_profile_id(self) -> Optional[str]:
        """Id of the attached profile, independent of readiness.

        get_active_profile() deliberately gates on READY, so it answers None
        for a runtime that is attached but whose readiness has not been
        established yet — which is exactly the state right after an attach.
        """
        return self._active_profile.id if self._active_profile else None

    async def reconnect(self, results):
        """Prove namespace before reconciliation can publish or write RUNNING."""
        if self.trial is not None:
            try:
                verdict = await self.trial.reconnect()
                if verdict is not None:
                    return verdict
            except Exception:
                return self._unresolved("Device runtime identity unverified")
        live = [r for r in results if r.action.value == "NO_WRITE_ALIVE"]
        if len(live) == 1:
            try:
                result = live[0]
                profile = self._project_row(result.runtime_profile_id)
                info, state = await self._heavy_evidence(profile.id)
                self._ready_device = info.get("device_id")
                if not state.productive(profile, result.instance_id):
                    return self._unresolved("No matching productive incarnation")
            except Exception as exc:
                return self._unresolved(f"Productive identity unknown: {exc}")
        return self.reconcile_control(results)

    def reconcile_control(self, results) -> ControlState:
        """Consume startup reconciliation results and settle the control state.

        The scope is resolved only when EVERY row gave a conclusive answer. One
        inconclusive row is enough to leave the whole scope UNRESOLVED: control
        is a scope-global fact, and a Router that attaches while one runtime's
        status is unknown is claiming knowledge it does not have.

        Verdicts:
          - exactly one live row, every other row conclusively absent -> attach
          - no live row, every row conclusive                         -> STOPPED, CONTROLLED
          - anything inconclusive, or more than one live row          -> UNRESOLVED

        NON-VOTING ROWS ARE DROPPED FIRST. `NO_WORKLOAD` says the row names
        nothing observable and the Registry agrees nothing ever ran under it,
        so it is not evidence about the slot in either direction. It is
        excluded from the verdict and from the diagnostic — it still reaches
        the operator through `_refresh_outcome`, which reports every row.
        A scope consisting ONLY of such rows is CONTROLLED for the same reason
        an empty scope is: every row that could be running was accounted for.

        Returns the settled ControlState. Never raises.
        """
        rows = [
            r for r in (results or ())
            if r.action.value not in self._NON_VOTING_ACTIONS
        ]

        alive = [r for r in rows if r.action.value == "NO_WRITE_ALIVE"]
        inconclusive = [r for r in rows if r.action.value in self._INCONCLUSIVE_ACTIONS]
        unknown_action = [
            r for r in rows
            if r.action.value not in self._CONCLUSIVE_ABSENT_ACTIONS
            and r.action.value != "NO_WRITE_ALIVE"
            and r.action.value not in self._INCONCLUSIVE_ACTIONS
        ]

        if inconclusive or unknown_action:
            return self._unresolved(self._aggregate(inconclusive + unknown_action))

        if len(alive) > 1:
            return self._unresolved(
                "more than one live runtime in an exclusive Heavy scope: "
                + ", ".join(sorted(r.runtime_profile_id for r in alive))
            )

        if not alive:
            # Every row answered, and every answer was "not here".
            self._control_state = ControlState.CONTROLLED
            self._control_diagnostic = None
            # Nothing is attached, so there is no workload for readiness to be
            # a statement about. NOT_READY would claim a subject that does not
            # exist — it means "attached and known not to be serving" — and
            # readiness is an independent axis, never derived from presence.
            # This is why an idle, fully settled slot reads
            # STOPPED / CONTROLLED / INDETERMINATE, which is the state an
            # operator meets on every quiet boot.
            self._readiness = ReadinessState.INDETERMINATE
            self._instance_id = None
            self._active_profile = None
            self._reset_health_progress()
            self._set_state(HeavyState.STOPPED)
            logger.info(
                "Control reconciled: %d row(s), none alive -> STOPPED/CONTROLLED",
                len(rows),
            )
            return self._control_state

        return self._attach(alive[0])

    def _attach(self, result) -> ControlState:
        """Attach exactly one verified-live runtime. COMMIT BEFORE PUBLISH.

        The persisted status is written FIRST and only a successful write earns
        the in-memory publish. The other order would leave this process serving
        an _active_profile the Registry never agreed to — and on the next
        restart nothing would recover it, because the row would still read OFF.

        Any failure at any step leaves the scope UNRESOLVED with nothing
        published: a half-attached runtime is worse than an unattached one.
        """
        profile_id = result.runtime_profile_id

        try:
            profile = self._project_row(profile_id)
        except Exception as e:  # noqa: BLE001 — a row we cannot project is not attachable
            return self._unresolved(
                f"{profile_id}: profile could not be projected from its Registry "
                f"row ({type(e).__name__}: {e})"
            )

        if self._lifecycle_store is None:
            return self._unresolved(
                f"{profile_id}: verified alive but no lifecycle writer is wired; "
                "refusing to publish an attach the Registry never recorded"
            )

        # COMMIT
        try:
            committed = self._lifecycle_store.mark_alive_runtime_running(profile_id)
        except Exception as e:  # noqa: BLE001 — illegal edge, empty endpoint, DB fault
            return self._unresolved(
                f"{profile_id}: verified alive but the lifecycle write was "
                f"refused ({type(e).__name__}: {e})"
            )

        if not committed:
            return self._unresolved(
                f"{profile_id}: verified alive but the Registry row disappeared "
                "before it could be marked RUNNING"
            )

        # PUBLISH — only now.
        self._active_profile = profile
        self._instance_id = result.instance_id
        self._control_state = ControlState.CONTROLLED
        self._control_diagnostic = None
        # Attached, not verified ready: this process ran no health poll and no
        # warmup for this incarnation. WO-6b owns establishing readiness.
        self._readiness = ReadinessState.INDETERMINATE
        self._set_state(HeavyState.RUNNING, "Re-acquired at startup")

        logger.info(
            "Control reconciled: attached %s (instance_id=%s) -> RUNNING/CONTROLLED",
            profile_id, result.instance_id,
        )
        return self._control_state

    def _project_row(self, profile_id: str, *, instance=None) -> ProfileConfig:
        """Project only the named row, reusing the revision snapshot when supplied."""
        if instance is None:
            instance = self._read_row(profile_id)
        elif instance.runtime_profile_id != profile_id:
            raise ValueError("Registry profile mismatch")
        return _instance_to_profile(instance, self.config.runtime_target)

    def _unresolved(self, diagnostic: str) -> ControlState:
        """Settle as UNRESOLVED, publishing nothing and keeping nothing.

        Any previously published attach is dropped. At startup this is a no-op
        (nothing is attached before the first verdict), but a re-reconciliation
        can reach here with an attach already published — and an attach we can
        no longer vouch for is worse than none: it names a profile and an
        incarnation that may both be stale. Consistent with the readiness and
        stop paths, which drop the same memory for the same reason.
        """
        self._control_state = ControlState.UNRESOLVED
        self._control_diagnostic = diagnostic
        self._readiness = ReadinessState.INDETERMINATE
        self._active_profile = None
        self._instance_id = None
        self._reset_health_progress()
        self._set_state(HeavyState.STOPPED)
        logger.warning("Control unresolved: %s", diagnostic)
        return self._control_state

    @staticmethod
    def _aggregate(rows) -> str:
        """One diagnostic naming every row that prevented resolution."""
        return "; ".join(
            f"{r.runtime_profile_id}[{r.action.value}]"
            + (f": {r.diagnostic}" if r.diagnostic else "")
            for r in rows
        ) or "scope could not be resolved"

    # =========================================================================
    # Bounded Readiness Evaluation
    # =========================================================================

    # Startup readiness is a BOUNDED question, not the load-time one. A load may
    # legitimately wait 900 s for a cold model to come up; an attach is asking
    # something narrower — "is this already-running runtime serving right now" —
    # and the honest answer to a slow one is NOT_READY, not a stalled startup.
    #
    # health_poll sleeps its backoff entry BEFORE each GET, so a leading 0 buys
    # an immediate first attempt: an already-serving endpoint answers in one
    # round-trip. 0+1+2 = 3 s of sleep across three attempts.
    READINESS_HEALTH_BACKOFF = (0, 1, 2)
    # Passed to health_poll as its own hard stop...
    READINESS_HEALTH_TIMEOUT_SEC = 10
    # ...and enforced again as a wall-clock ceiling around the whole call.
    # health_poll only checks its own deadline BETWEEN attempts, and its
    # per-attempt HTTP client timeout plus the alive-guard probe can overshoot
    # it; startup must not be at the mercy of that arithmetic.
    READINESS_HEALTH_BUDGET_SEC = 10.0
    # Backstop around warmup. httpx's own timeout is the one that should fire;
    # this only catches a call that never returns at all.
    READINESS_WARMUP_GRACE_SEC = 2.0

    # Per-observation timeout on the stop path. Short: a stop already ran
    # its command and is only asking what is physically left.
    STOP_OBSERVE_TIMEOUT_SEC = 5.0
    HOST_RELEASE_TIMEOUT_SEC = 5.0

    async def evaluate_readiness(self) -> ReadinessState:
        """Bounded readiness check for an attached runtime. Never raises.

        Readiness is a SEPARATE axis from control: it is evaluated only after
        the scope is CONTROLLED and something is attached, and it never gates,
        rolls back or re-decides that attach. An attached runtime that is not
        ready is still attached — the Router knows what it controls and knows
        it cannot serve, which are two different facts.

        Deliberately calls the pure _health functions rather than the
        _health_poll/_warmup wrappers: those drive HeavyState into
        CHECKING/WARMING, which is the vocabulary of a load this process never
        performed.

        Returns the settled readiness.
        """
        if self._control_state is not ControlState.CONTROLLED:
            logger.debug(
                "Readiness evaluation skipped: control_state=%s",
                self._control_state.value,
            )
            return self._readiness

        profile = self._active_profile
        if profile is None:
            # CONTROLLED with nothing attached is a legitimate resolved scope
            # (nothing was alive). There is no runtime whose readiness to ask
            # about, and INDETERMINATE is what "no question to answer" means.
            self._readiness = ReadinessState.INDETERMINATE
            return self._readiness

        try:
            return await self._evaluate_readiness_for(profile)
        except Exception as e:  # noqa: BLE001 — readiness must never break startup
            self._readiness = ReadinessState.INDETERMINATE
            logger.warning(
                "Readiness evaluation failed for %s (%s: %s); leaving readiness "
                "INDETERMINATE", profile.id, type(e).__name__, e,
            )
            return self._readiness

    async def _evaluate_readiness_for(self, profile: ProfileConfig) -> ReadinessState:
        """Reacquisition uses the short probe schedule and never dispatches a start."""
        from os_organism.EC.registry.launch_schema import profile_revision

        self._readiness = ReadinessState.INDETERMINATE
        if self._state == HeavyState.READY:
            self._set_state(HeavyState.RUNNING, "Rechecking readiness")
        try:
            row = self._read_row(profile.id)
        except LookupError:
            return self._unresolved_readiness("Attached Registry profile missing")
        protected = v2.check_composed(row, profile, {})
        reference = {"profile_revision": profile_revision(row)}
        verify, monitor = self._readiness_checks(profile, reference, protected)
        deadline = (asyncio.get_running_loop().time() + self.READINESS_HEALTH_BUDGET_SEC
                    + profile.warmup.timeout_sec + self.READINESS_WARMUP_GRACE_SEC)

        async def phases():
            if protected and not await verify():
                return "CONTAINER_EXITED"
            health = await self._readiness_health(profile)
            if health != "READY":
                return health
            if not await verify():
                return "CONTAINER_EXITED"
            _cold.remaining(deadline)
            if self._host_exiting or not await self._readiness_warmup(profile):
                return "WARMUP_FAILED"
            return "READY" if await verify() else "CONTAINER_EXITED"

        if self._host_exiting:
            return self._readiness
        self._cold_cancel = asyncio.Event()
        try:
            verdict = await _cold.run(phases(), deadline, self._cold_cancel, monitor, starting=False)
            if self._host_exiting or verdict is None:
                return self._readiness
            _cold.remaining(deadline)
        except (_cold.Failure, _cold.NotSent, TimeoutError) as exc:
            if self._control_state is not ControlState.CONTROLLED:
                return self._readiness
            return self._not_ready(str(exc) or "Readiness unverified")
        if verdict == "CONTAINER_EXITED":
            return await self._handle_process_loss(profile)
        if verdict != "READY":
            return self._not_ready(f"{profile.id}: readiness failed ({verdict})")

        self._readiness = ReadinessState.READY
        self._set_state(HeavyState.READY, "Ready (re-acquired)")
        logger.info("Readiness confirmed for attached runtime %s", profile.id)
        return self._readiness

    async def _readiness_health(self, profile: ProfileConfig) -> HealthVerdict:
        """Bounded health poll. Returns health_poll's VERDICT, or TIMEOUT when
        the wall-clock budget runs out first.

        health_poll returns (verdict, attempted, max_attempts); only the verdict
        is a readiness answer. Returning the tuple whole made every comparison
        against a verdict string false, so readiness could never be READY and
        the process-loss branch could never fire.
        """
        try:
            verdict, _attempted, _max_attempts = await asyncio.wait_for(
                health_poll(
                    health_url=profile.health_url,
                    container_name=profile.container_name,
                    agent_url=self._agent_url,
                    backoff=list(self.READINESS_HEALTH_BACKOFF),
                    timeout=self.READINESS_HEALTH_TIMEOUT_SEC,
                    cancel_fn=lambda: self._host_exiting,
                    attached=profile,
                ),
                timeout=self.READINESS_HEALTH_BUDGET_SEC,
            )
            return verdict
        except asyncio.TimeoutError:
            logger.info(
                "Readiness health budget of %.0fs exhausted for %s",
                self.READINESS_HEALTH_BUDGET_SEC, profile.id,
            )
            return "TIMEOUT"

    async def _readiness_warmup(self, profile: ProfileConfig) -> bool:
        """Bounded warmup, using the profile's own Registry-owned timeout."""
        try:
            return await asyncio.wait_for(
                warmup(
                    endpoint=profile.endpoint,
                    model_name=profile.model_name,
                    prompt=profile.warmup.prompt,
                    max_tokens=profile.warmup.max_tokens,
                    timeout_sec=profile.warmup.timeout_sec,
                    cold=True,
                ),
                timeout=profile.warmup.timeout_sec + self.READINESS_WARMUP_GRACE_SEC,
            )
        except asyncio.TimeoutError:
            logger.info("Readiness warmup budget exhausted for %s", profile.id)
            return False

    async def _handle_process_loss(self, profile: ProfileConfig) -> ReadinessState:
        """The attached runtime looks gone. Re-observe through the ONE sanctioned
        reconciler rather than inferring absence here.

        Readiness noticing a disappearance does not make readiness competent to
        write OFF: only a verified ABSENT may demote a row, and that verdict has
        exactly one owner. This method hands the single attached row to it and
        acts on the typed result.
        """
        logger.warning(
            "Attached runtime %s appears to have exited; re-observing",
            profile.id,
        )

        try:
            row = self._read_row(profile.id)
        except Exception as e:  # noqa: BLE001
            return self._unresolved_readiness(
                f"{profile.id}: appeared to exit but its Registry row could not "
                f"be read ({type(e).__name__}: {e})"
            )

        try:
            results = await reconcile_heavy_scope(
                [row], self._observe, self._lifecycle_store,
            )
        except Exception as e:  # noqa: BLE001 — the reconciler is total, but
            return self._unresolved_readiness(  # this path must not depend on it
                f"{profile.id}: re-observation failed ({type(e).__name__}: {e})"
            )

        if not results:
            return self._unresolved_readiness(
                f"{profile.id}: re-observation returned no verdict"
            )

        result = results[0]
        action = result.action.value

        if action in ("WROTE_OFF", "NOOP_OFF"):
            # Verified absent. The row is OFF (the reconciler wrote it, or it
            # already was), so the attach memory goes with it.
            self._active_profile = None
            self._instance_id = None
            self._control_state = ControlState.CONTROLLED
            self._control_diagnostic = None
            self._readiness = ReadinessState.INDETERMINATE
            self._reset_health_progress()
            self._set_state(HeavyState.STOPPED)
            logger.info(
                "Attached runtime %s confirmed gone (%s) -> STOPPED/CONTROLLED",
                profile.id, action,
            )
            return self._readiness

        if action == "NO_WRITE_ALIVE":
            if result.instance_id != self._instance_id:
                return self._unresolved_readiness("Runtime replaced during readiness check")
            # The health endpoint is down but the runtime is still there. That
            # is precisely NOT_READY: attached, not serving.
            logger.info(
                "Attached runtime %s is alive but not serving -> NOT_READY",
                profile.id,
            )
            return self._not_ready(
                f"{profile.id}: runtime is alive but its health endpoint did not answer"
            )

        # NO_WRITE_INDETERMINATE | WRITE_FAILED — could not be established.
        return self._unresolved_readiness(
            f"{profile.id}: re-observation was inconclusive [{action}]"
            + (f": {result.diagnostic}" if result.diagnostic else "")
        )

    def _read_row(self, profile_id: str):
        """Read the one Registry row the reconciler needs (it wants
        runtime_profile_id, container_name and runtime_status — the live row,
        not a projection)."""
        from os_organism.EC.registry.store import RegistryStore

        if self._registry_store is not None:
            instance = self._registry_store.get_instance(profile_id)
        else:
            with RegistryStore() as store:
                instance = store.get_instance(profile_id)

        if instance is None:
            raise LookupError(f"no Registry row for {profile_id!r}")
        return instance

    def _not_ready(self, reason: str) -> ReadinessState:
        """Attached and known not to be serving. Control is untouched: knowing
        the runtime is not ready is itself knowing what we control."""
        self._readiness = ReadinessState.NOT_READY
        logger.info("Readiness: NOT_READY — %s", reason)
        return self._readiness

    def _unresolved_readiness(self, diagnostic: str) -> ReadinessState:
        """Re-observation could not establish anything. No OFF is inferred and
        no attach is kept: the memory would claim a runtime we cannot vouch for,
        and control_state carries the real answer."""
        self._active_profile = None
        self._instance_id = None
        self._readiness = ReadinessState.INDETERMINATE
        self._control_state = ControlState.UNRESOLVED
        self._control_diagnostic = diagnostic
        self._reset_health_progress()
        # HeavyState is the legacy lane; leaving it RUNNING with no attached
        # profile reproduces exactly the "running but nothing to act on" trap.
        # It is made consistent with the cleared memory, and the authoritative
        # "we do not know" lives in control_state.
        self._set_state(HeavyState.STOPPED)
        logger.warning("Readiness unresolved: %s", diagnostic)
        return self._readiness

    # =========================================================================
    # Refresh + Command Availability
    # =========================================================================

    async def refresh(self) -> "RefreshOutcome":
        """Operator-triggered re-reconciliation of the whole Heavy scope.

        The same three steps startup runs — observe, settle control, evaluate
        readiness — made available on demand. Deliberately NOT periodic: a
        background loop would re-observe a device nobody asked about and turn a
        transient agent outage into repeated writes. Refresh happens because
        somebody asked.

        Exclusive for its duration: it registers as the active operation, so a
        concurrent load is refused with the same 409 a concurrent load gets, and
        a second refresh is refused too. Refused refreshes change nothing.

        Ends CONTROLLED or UNRESOLVED — never RECONCILING, which is a transient
        "asking now" and would otherwise persist as a permanent unknown. Never
        raises.
        """
        if self.is_operation_in_progress():
            reason = "Another operation in progress"
            logger.info("Refresh refused: %s", reason)
            return self._refresh_outcome(ok=False, reason=reason)

        task = asyncio.current_task()
        self._active_task = task
        try:
            async with self._operation_lock:
                return await self._refresh_locked()
        finally:
            # Only clear what we claimed; a nested owner keeps its own.
            if self._active_task is task:
                self._active_task = None

    async def _refresh_locked(self) -> "RefreshOutcome":
        """The refresh body. Holds _operation_lock; never raises."""
        self._control_state = ControlState.RECONCILING
        self._control_diagnostic = None
        logger.info("Refresh: re-observing the Heavy scope")
        if self.trial is not None and getattr(self.trial, "window", None) is not None:
            await self.reconnect([])
            return self._refresh_outcome()

        try:
            rows = self._heavy_rows()
        except Exception as e:  # noqa: BLE001
            self._unresolved(
                f"refresh could not read the Registry ({type(e).__name__}: {e})"
            )
            return self._refresh_outcome()

        try:
            results = await reconcile_heavy_scope(
                rows, self._observe, self._lifecycle_store,
            )
        except Exception as e:  # noqa: BLE001 — the reconciler is total, but a
            self._unresolved(   # refresh must not depend on that to stay total
                f"refresh observation failed ({type(e).__name__}: {e})"
            )
            return self._refresh_outcome()

        try:
            control_state = await self.reconnect(results)
            if (
                control_state is ControlState.CONTROLLED
                and self._active_profile is not None
            ):
                await self.evaluate_readiness()
        except Exception as e:  # noqa: BLE001
            self._unresolved(
                f"refresh could not settle control ({type(e).__name__}: {e})"
            )
            return self._refresh_outcome()

        # A refresh that ends still "asking" would be a permanent unknown.
        if self._control_state is ControlState.RECONCILING:
            self._unresolved("refresh ended without a verdict")

        return self._refresh_outcome(results=results)

    def _heavy_rows(self) -> list:
        """The Heavy subset, drawn by the same helper startup uses so the two
        paths cannot disagree about what Heavy means."""
        from os_organism.EC.registry.store import RegistryStore

        # Local import: bootstrap imports from core/, so importing it at module
        # scope here would couple the two directions for no benefit.
        from ..bootstrap import select_heavy_rows

        if self._registry_store is not None:
            instances = self._registry_store.list_instances()
        else:
            with RegistryStore() as store:
                instances = store.list_instances()
        return select_heavy_rows(instances)

    def _refresh_outcome(
        self, *, ok: bool = True, reason: Optional[str] = None, results=None,
    ) -> "RefreshOutcome":
        """Snapshot the settled facts plus one diagnostic line per row.

        ONE entry per row and nothing else. The aggregate the UNRESOLVED
        verdict carries is built by `_aggregate` from these same rows, so
        appending it here printed every offending row twice — AP-4a S5 observed
        six rows rendered as six lines plus a seventh repeating all six. The
        aggregate keeps its own home on `_control_diagnostic`, which is what
        the UNRESOLVED verdict is written from.

        It is still used as the FALLBACK when there are no per-row results —
        the three early exits in `_refresh_locked` (registry unreadable,
        observation raised, control would not settle) have no rows to report,
        and an empty diagnostics list would tell the operator nothing at all.
        """
        diagnostics: list[str] = []
        for result in results or ():
            line = f"{result.runtime_profile_id}[{result.action.value}]"
            if result.diagnostic:
                line += f": {result.diagnostic}"
            diagnostics.append(line)
        if not diagnostics and self._control_diagnostic:
            diagnostics.append(self._control_diagnostic)

        return RefreshOutcome(
            ok=ok,
            control_state=self._control_state.value,
            readiness=self._readiness.value,
            attached_profile_id=self.get_attached_profile_id(),
            instance_id=self._instance_id,
            diagnostics=tuple(diagnostics),
            reason=reason,
        )

    # --- Command availability: backend truth, rendered (never derived) by UI --

    def can_start(self) -> bool:
        """A start is offerable only when the scope is known, nothing is
        attached and nothing else is running.

        UNRESOLVED deliberately blocks it: starting a runtime while the scope
        is unknown risks a second live Heavy in an exclusive slot.
        """
        return (
            self._control_state is ControlState.CONTROLLED
            and self._active_profile is None
            and self._instance_id is None
            and not self.is_operation_in_progress()
        )

    def can_stop(self) -> bool:
        if self._chat is not None and not self._chat.cancelled:
            return self._chat.target[-1] == self._instance_id
        if self.is_operation_in_progress():
            return self._load_task is not None and self._active_task is self._load_task and not self._cancel_requested
        return self.resolve_stop_target(log_absence=False) is not None

    def can_refresh(self) -> bool:
        """Refresh is offerable unless one is already running. RECONCILING
        means a reconciliation is in flight, so asking again would only race
        it."""
        return (
            self._control_state is not ControlState.RECONCILING
            and not self.is_operation_in_progress()
        )

    # =========================================================================
    # Profile Lookup
    # =========================================================================

    def _get_live_profiles(self) -> list[ProfileConfig]:
        """Read Heavy profiles live from Registry DB.

        Reads through the INJECTED store when there is one, and opens the
        default only when this manager was built without one — the same shape
        `_project_row`, `_read_row`, `_heavy_rows` and
        `_persisted_stop_candidates` already use. This method was the last read
        path that ignored the injection and always opened the default: harmless
        in `service.py`, where the two are the same database, but it meant a
        manager built against a temp store still reached the operator's, and
        tests had to rebind it to stay off that file.

        Every call still reads live rather than caching, so a profile added
        after construction is visible without a restart.

        Returns empty list if Registry is unavailable (fail-closed).

        A row that cannot be projected does not empty this list: the shared
        pass isolates that row, records why, and returns every profile that
        did project. One malformed row used to abort the whole read, so a
        single bad value made the Router answer "no profiles" — a lie the
        caller had no way to tell from an empty Registry.
        """
        from os_organism.EC.registry.store import RegistryStore

        runtime_target = self.config.runtime_target
        try:
            if self._registry_store is not None:
                all_instances = self._registry_store.list_instances()
            else:
                with RegistryStore() as store:
                    all_instances = store.list_instances()
        except Exception as e:
            logger.warning("Registry DB unavailable for profile read: %s", e)
            # No rows were read, so no row was refused. Keeping the previous
            # pass's issues here would turn the snapshot into history and
            # report a row that nothing has looked at since.
            self._profile_projection_issues = ()
            return []

        projection = project_heavy_profiles(all_instances, runtime_target)
        # Replace, never extend: the snapshot describes THIS pass, so a row
        # repaired since the last one loses its issue here rather than keeping
        # it until something remembers to clear it.
        self._profile_projection_issues = projection.issues
        return list(projection.profiles)

    def _find_profile(self, profile_id: str) -> Optional[ProfileConfig]:
        """Find profile by ID (live read from Registry)."""
        for profile in self._get_live_profiles():
            if profile.id == profile_id:
                return profile
        return None

    def get_profiles(self) -> list[ProfileConfig]:
        """Return all configured Heavy profiles (live read from Registry)."""
        return self._get_live_profiles()

    def get_profile_projection_issues(self) -> tuple[ProfileProjectionIssue, ...]:
        """Rows the CURRENT projection pass refused, and why.

        Runs the pass rather than reporting whatever the last caller happened
        to leave behind, so the answer can never be stale and a repaired row
        stops being reported the moment it is repaired. Reading profiles and
        reading their refusals are two views of one pass; asking for either
        refreshes both.

        Empty is the ordinary answer and means every Heavy row projected — it
        does not mean nothing has been checked.
        """
        self._get_live_profiles()
        return self._profile_projection_issues

    async def get_profile_deploy_states(
        self,
        *,
        read=None,
        timeout: float = DEFAULT_INVENTORY_TIMEOUT,
    ) -> dict:
        """Every Heavy row's deploy state, derived, with ONE agent read per device.

        Returns `{runtime_profile_id: DeployVerdict}` — a `(state, reason, ...)`
        tuple per row. Nothing is stored: each call recomputes from a fresh
        Registry read and a fresh inventory read, because a deploy state is a
        statement about a device at an instant.

        ONE READ PER DEVICE, not per row. Every row of one client resolves to
        one agent, and asking that agent once per profile would multiply a
        listing into N round trips against a machine that answered the whole
        question the first time. Reads are memoised by agent URL for the
        duration of this call and no longer.

        The Router addresses exactly one agent today (`service.py` binds one
        `agent_url` for the process), so the grouping is by `client_id` and
        every client resolves to that same URL — which is why the memo is by
        URL rather than by client: two clients on one agent must share one
        read, and a future per-client agent must not.

        Consumed by nobody yet. BL-152 AP-3B-2b and AP-4 are its callers;
        this WO adds no behaviour to start, stop, listing, DTOs or UI.

        `read` is the injected inventory reader, so a test drives every branch
        without a device; production leaves it None.
        """
        reader = read if read is not None else self._read_inventory
        # Refresh the projection snapshot once for the whole pass;
        # `_derive_for_row` reads it per row.
        self.get_profile_projection_issues()

        reads: dict[str, InventoryRead] = {}

        async def inventory_for(row) -> InventoryRead:
            """This row's device, read at most once per call."""
            agent_url = self._agent_url_for(row)
            if agent_url not in reads:
                reads[agent_url] = await reader(agent_url, timeout=timeout)
            return reads[agent_url]

        verdicts: dict = {}
        for row in self._heavy_rows():
            profile_id = row.runtime_profile_id
            if not (getattr(row, "client_id", None) or "").strip():
                # No device to ask, so no read is issued for it at all. The
                # derivation reaches the same verdict from the row; skipping
                # the read here is what keeps "one read per device" true for
                # a set that contains unbound rows.
                verdicts[profile_id] = self._derive_for_row(
                    row, InventoryRead(status=InventoryStatus.AGENT_UNREACHABLE)
                )
                continue
            verdicts[profile_id] = self._derive_for_row(
                row, await inventory_for(row)
            )
        return verdicts

    async def deploy_verdict(self, profile_id: str, *, read=None):
        """This profile's deploy state RIGHT NOW: one fresh inventory read.

        Fresh on every call and never cached. A cached verdict is a claim
        about a device at some earlier instant, and the whole point of asking
        before a start is that the earlier instant is not the one the start
        happens in.

        Raises LookupError when no Registry row carries this id — the same
        shape `_project_row` uses, and the caller maps it to the 400 an
        unknown profile has always produced.
        """
        row = self._read_row(profile_id)
        if row is None:
            raise LookupError(f"no Registry row for {profile_id!r}")

        # Refresh the projection snapshot: a row repaired since the last pass
        # must not be refused on a stale issue, and one that broke since must
        # not be permitted on a stale absence.
        self.get_profile_projection_issues()
        reader = read if read is not None else self._read_inventory
        if not (getattr(row, "client_id", None) or "").strip():
            # No client, no device to ask. The derivation reaches
            # CLIENT_UNBOUND from the row alone, so no read is issued.
            return self._derive_for_row(
                row, InventoryRead(status=InventoryStatus.AGENT_UNREACHABLE)
            )
        return self._derive_for_row(
            row, await reader(self._agent_url_for(row), timeout=DEFAULT_INVENTORY_TIMEOUT)
        )

    async def deploy_refusal(self, profile_id: str, *, read=None):
        """The verdict when it refuses a start, or None when it permits one.

        ONLY `DEPLOYED` permits. Every other state is a refusal, including
        every flavour of "cannot tell": starting a runtime whose Spec on the
        device could not be confirmed is how a start runs against the profile
        the device happens to hold rather than the one that was asked for.
        """
        verdict = await self.deploy_verdict(profile_id, read=read)
        return None if verdict.state is DeployState.DEPLOYED else verdict

    async def _deploy_gate(self, profile_id: str, reference: dict):
        """Refuse a start whose deploy state is not DEPLOYED, or permit it.

        Returns the task-result dict for a refusal, or None to proceed.
        Publishes the refusal the same way every other task-level gate does —
        `_set_refusal`, never `_set_error`: a refusal is not a fault, nothing
        was attempted and the runtime the operator already has is untouched.
        """
        try:
            async def capture(url, *, timeout):
                read = await self._read_inventory(url, timeout=timeout)
                if read.reported and read.inventory:
                    inventory = read.inventory
                    entries = [p for p in inventory.profiles if p.profile_id == profile_id]
                    if len(entries) == 1:
                        reference.update(profile_bundle_id=inventory.profile_bundle_id,
                                         profile_revision=entries[0].profile_revision)
                return read

            verdict = await self.deploy_refusal(profile_id, read=capture)
        except LookupError:
            # The row disappeared between `_find_profile` and here. Treat it
            # as the unknown profile it now is rather than inventing a deploy
            # state for a row that no longer exists.
            reason = f"Profile not found: {profile_id}"
            self._set_error(reason)
            return {"ok": False, "reason": reason}

        if verdict is None:
            self._last_deploy_refusal = None
            return None

        self._last_deploy_refusal = verdict
        reason = deploy_refusal_text(profile_id, verdict)
        logger.warning("%s", reason)
        self._set_refusal(reason)
        return {
            "ok": False,
            "reason": reason,
            # MACHINE-READABLE, beside the text and never instead of it. A
            # caller branches on these closed values; nothing has to parse
            # `reason` to learn why a start was declined.
            "deploy": deploy_refusal_payload(verdict),
        }

    def get_last_deploy_refusal(self):
        """The verdict that last refused a start, or None.

        Not history: replaced by the next refusal and cleared by a start that
        gets through. AP-4 consumes it; no DTO carries it today.
        """
        return self._last_deploy_refusal

    def _derive_for_row(self, row, read: InventoryRead):
        """One row + one inventory read -> one verdict.

        The single derivation step. `get_profile_deploy_states` and the start
        path both go through it, so the listing and the gate cannot disagree
        about the same row at the same instant.
        """
        # ONE import, from the PACKAGE, and deliberately nothing more. The
        # generator package registers its own emitters, so this
        # is complete on its own and stays complete when a third runtime
        # family is added. The Router must not name a concrete emitter: it
        # asks whether a row generates, and which families exist is the
        # Registry's business, not a fact the Router is entitled to hold
        # (CI-4/CI-9, PL certification F152-09).
        from os_organism.EC.registry.generator import check_generatable

        issues = {
            issue.runtime_profile_id: issue
            for issue in self._profile_projection_issues
        }
        return derive_deploy_state(
            row, check_generatable(row),
            issues.get(row.runtime_profile_id), read,
        )

    def _agent_url_for(self, row) -> str:
        """The agent that answers for this row's client.

        One URL for the whole process today (BL-152 AP-3B-0 verified there is
        no per-device resolution anywhere in the Router). Named as a method
        rather than inlined so the day a second device exists has one place to
        change, and so the memo above is keyed on the thing that actually
        identifies an agent.
        """
        return self._agent_url

    def get_effective_max_seq_len(self) -> Optional[int]:
        """
        Return effective max_seq_len for truncation budget.

        Returns the conformance-checked resolved ceiling only while READY.
        """
        if not self._active_profile or self._state != HeavyState.READY:
            return None
        return self._effective_max_seq_len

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
        Atomically check if load can begin. Must be called BEFORE creating
        the load task. Returns False if an operation is in progress.

        Raises:
            ValueError: Profile not found
        """
        profile = self._find_profile(profile_id)
        if not profile:
            raise ValueError(f"Profile not found: {profile_id}")

        if self._host_exiting or self.is_operation_in_progress():
            logger.warning("Load rejected: operation in progress")
            return False

        self._cancel_requested = False
        self._cancel_outcome = None
        return True

    def set_active_task(self, task: asyncio.Task) -> None:
        """Register the active load task."""
        self._active_task = self._load_task = task

    def is_operation_in_progress(self) -> bool:
        return self._chat_handoff or (self._active_task is not None and not self._active_task.done())

    async def _heavy_evidence(self, profile_id, *, starting=False):
        row = self._read_row(profile_id)
        info, state = await self._evidence(self._agent_url, row.client_id)
        state.require("workload", "workload.observe")
        state.require("productive", "heavy.stop.expected_instance")
        if starting:
            if not v2.full_id(info.get("profile_bundle_id")):
                raise v2.Refusal("Installed bundle unknown")
            state.require("productive", "heavy.start.bound")
            state.require_free()
        return info, state

    async def service_refusal(self, url, *, starting):
        try:
            if starting:
                refusal = await self._start_checks()
                if refusal:
                    return refusal
            if url != self._agent_url or url != self.config.runtime_target.agent.endpoint:
                return "Agent endpoint mismatch"
            _, state = await v2.service_evidence(url)
            state.require("service", "ollama.stop")
            if starting:
                state.require("service", "ollama.start.exclusive")
                state.require_free()
        except v2.Refusal as exc:
            return str(exc)
        except Exception:
            return "Ollama identity unknown"
        return None

    async def device_start_refusal(self, target_id=None):
        """Serialize the API preflight with every other state reader and command."""
        try:
            return await self._run_exclusive("preflight", lambda: self._start_checks(target_id, preflight=True))
        except OperationInProgress as exc:
            return str(exc)

    async def _start_checks(self, target_id=None, *, preflight=False, trial=False):
        if (self._active_profile is not None or self._instance_id is not None
                or self._control_state is not ControlState.CONTROLLED):
            return "Heavy scope occupied or unresolved"
        if self._read_ollama is None:
            return "Ollama service status unavailable"
        try:
            status = await self._read_ollama(self._agent_url)
        except Exception:
            return "Ollama service status unavailable"
        if getattr(status, "active", None) is not False:
            return "Ollama is active or unverified"
        profiles = self.get_profiles()
        if self._profile_projection_issues or (not profiles and not trial):
            return "Heavy profile scope unavailable"
        for profile in profiles:
            # Heavy observes its own target immediately before dispatch.
            if profile.id != target_id:
                observation = await self._observe_target(profile)
                if observation.presence is not PresenceState.ABSENT:
                    return "Heavy workload present or unverified"
        if target_id and preflight:
            try:
                await self._heavy_evidence(target_id, starting=True)
            except v2.Refusal as exc:
                return str(exc)
            except Exception:
                return "Heavy target unknown"
        return None

    async def run_service_action(self, action, *, starting):
        if starting and not self.can_start():
            raise OperationInProgress("Heavy scope occupied or unresolved")
        return await self._run_exclusive("Ollama", action)

    async def run_exclusive(self, label: str, work):
        """Claim the single operation slot, run `work` OFF the event loop.

        The Router has exactly one operation at a time and `_active_task` is
        how it says so — `try_begin_load`, `can_start`, `can_stop` and
        `can_refresh` all read it. An operation that needs to exclude Heavy
        start and stop therefore claims THAT, and does not invent a second
        lock beside it: two locks are two answers to one question, and the
        one the UI renders would be the stale one.

        Claimed the way `refresh` claims it — `asyncio.current_task()`, not a
        task created for the purpose — because this runs inside the request
        that asked for it and must be released when that request ends, however
        it ends.

        `work` is a BLOCKING callable and is run in a worker thread. The
        reconcile path underneath it is synchronous and talks to a device over
        ssh under a multi-minute budget; running it on the event loop would
        stop the Router answering anything at all for the duration — including
        the `/api/health` a watchdog reads.

        Raises `OperationInProgress` when the slot is already held, BEFORE
        doing anything. Releases in a `finally`, so an exception inside `work`
        and a cancellation of the awaiting request both free the slot.
        """
        return await self._run_exclusive(label, lambda: asyncio.to_thread(work))

    async def _run_exclusive(self, label, action):
        if self._host_exiting or self.is_operation_in_progress() or self._operation_lock.locked():
            raise OperationInProgress(
                f"{label} refused: another operation is in progress"
            )

        task = asyncio.current_task()
        self._active_task = task
        try:
            async with self._operation_lock:
                logger.info("%s: holding the operation slot", label)
                return await action()
        finally:
            # Only clear what we claimed; a nested owner keeps its own.
            if self._active_task is task:
                self._active_task = None
            logger.info("%s: released the operation slot", label)

    # =========================================================================
    # Load Profile
    # =========================================================================

    _ABORT = object()  # Sentinel for phase abort

    def start_refusal(self, profile_id: str) -> Optional[str]:
        """Why a start must not be attempted, or None if it may be.

        Pure and side-effect-free, so the API can refuse synchronously with a
        409 before a task is ever created. Checked again inside load_profile:
        this is the cheap pre-flight, not the authority.

        Raises ValueError for an unknown profile (a 400, not a 409).
        """
        if not self._find_profile(profile_id):
            raise ValueError(f"Profile not found: {profile_id}")

        if self._control_state is not ControlState.CONTROLLED:
            return (
                f"Scope is {self._control_state.value}, not CONTROLLED - "
                "refresh before starting a runtime"
            )

        if self.is_operation_in_progress():
            return "Another operation in progress"

        return None

    async def load_profile(
        self,
        profile_id: str,
        overrides: dict | None = None
    ) -> dict:
        """Resolve and dispatch under exclusion. Only the launch reply binds identity."""
        profile = self._find_profile(profile_id)
        if not profile:
            reason = f"Profile not found: {profile_id}"
            self._set_error(reason)
            return {"ok": False, "reason": reason}

        if self._active_profile is not None:
            reason = "A Heavy profile is attached. Stop it before starting a runtime."
            self._set_refusal(reason)
            return {"ok": False, "reason": reason}

        # M1: a scope we do not understand is not a scope we may start into.
        if self._control_state is not ControlState.CONTROLLED:
            reason = (
                f"Refusing to start {profile_id}: scope is "
                f"{self._control_state.value}, not CONTROLLED - refresh first"
            )
            logger.warning("%s", reason)
            self._set_refusal(reason)
            return {"ok": False, "reason": reason}

        overrides = dict(overrides or {})
        reference = {}
        dispatched = False
        self._warnings = []

        async with self._operation_lock:
            try:
                refusal = await self._deploy_gate(profile_id, reference)
                if refusal is not None:
                    return refusal

                refusal = await self._start_checks(profile_id)
                if refusal:
                    self._set_refusal(refusal)
                    return {"ok": False, "reason": refusal}

                resolved = await self._resolve_phase(profile, overrides)
                if resolved is self._ABORT:
                    return {"ok": False, "reason": self._last_error}

                v2.check_launch(profile.runtime, resolved[0], overrides)
                v2.check_composed(self._read_row(profile_id), profile, overrides)
                if not await self._pre_start_cleanup(profile_id):
                    return {"ok": False, "reason": self._last_error}

                # Resolution yielded to the event loop. Recheck the scope.
                if self._control_state is not ControlState.CONTROLLED:
                    reason = (
                        f"Refusing to start {profile_id}: pre-start check found "
                        f"the scope {self._control_state.value} "
                        f"({self._control_diagnostic})"
                    )
                    logger.warning("%s", reason)
                    self._set_refusal(reason)
                    return {"ok": False, "reason": reason}

                refusal = await self._start_observation_gate(profile)
                if refusal is not None:
                    # The gate stays a pure predicate — it observes
                    # and answers, it does not touch state. Surfacing the
                    # refusal is the orchestrator's job, alongside every other
                    # outcome it publishes.
                    self._set_refusal(refusal)
                    return {"ok": False, "reason": refusal}

                if self._host_exiting or self._cancel_requested:
                    return {"ok": False, "reason": "Launch abandoned"}
                info, state = await self._heavy_evidence(profile_id, starting=True)
                from os_organism.EC.registry.launch_schema import profile_revision

                row = self._read_row(profile_id)
                protected = v2.check_composed(row, profile, overrides)
                if (row.client_id != info.get("client_id")
                        or profile_revision(row) != reference.get("profile_revision")):
                    raise v2.Refusal("Registry launch identity changed")
                if (not v2.full_id(reference.get("profile_bundle_id"))
                        or not v2.full_id(reference.get("profile_revision"))
                        or reference["profile_bundle_id"] != info.get("profile_bundle_id")):
                    raise v2.Refusal("Installed profile bundle or revision unknown")
                if self._cancel_requested or self._host_exiting:
                    return {"ok": False, "reason": "Launch abandoned"}
                dispatched = True
                self._ready_device = info.get("device_id")
                self._cold_cancel = asyncio.Event()
                if profile.runtime == "vllm":
                    self._progress = _startup.Progress(self._agent_url, state, self._ready_device, row.client_id,
                                                       profile_id, reference["profile_revision"])
                argv = await self._start_phase(profile, resolved, reference, overrides)
                if argv is self._ABORT:
                    return {"ok": False, "reason": self._last_error}

                deadline = asyncio.get_running_loop().time() + self.config.runtimes.heavy.health_defaults.timeout_sec
                try:
                    ready = await self._cold_start(profile, reference, argv, protected, deadline)
                    if self._cancel_requested or self._host_exiting:
                        return {"ok": False, "reason": "Launch abandoned"}
                    if not ready:
                        return {"ok": False, "reason": self._last_error}
                    _cold.remaining(deadline)
                except (_cold.Failure, TimeoutError) as exc:
                    self._set_error(str(exc) or "Cold readiness deadline reached")
                    self._registry_write_status(profile_id, "ERROR")
                    return {"ok": False, "reason": self._last_error}
                self._readiness = ReadinessState.READY
                self._set_state(HeavyState.READY, "Ready")
                self._registry_write_status(profile_id, "RUNNING")
                return {"ok": True, "reason": None}

            except v2.Refusal as exc:
                self._set_refusal(str(exc))
                return {"ok": False, "reason": str(exc)}
            except Exception as exc:
                if not self._host_exiting:
                    if dispatched and (not self._cancel_requested or self._instance_id is None):
                        self._unresolved("Launch outcome unknown. Refresh required.")
                    self._set_error(f"Heavy launch unverified ({type(exc).__name__})")
                    if dispatched:
                        self._registry_write_status(profile_id, "ERROR")
                return {"ok": False, "reason": self._last_error}
            finally:
                self._progress = None
                try:
                    if self._cancel_requested and not self._host_exiting and self._cancel_outcome is not None:
                        if not dispatched:
                            self._cancel_outcome.update(ok=True, reason="Load cancelled before dispatch")
                        elif self._instance_id is not None:
                            outcome = await self._stop_internal()
                            if outcome["ok"] and not outcome["reason"]:
                                outcome["reason"] = self.CANCELLED_AND_CONVERGED_REASON
                            else:
                                outcome["ok"] = False
                            self._cancel_outcome.update(outcome)
                finally:
                    self._active_task = self._load_task = None

    async def _start_observation_gate(self, profile: ProfileConfig) -> Optional[str]:
        """Only an independently verified named absence permits launch."""
        observation = await self._observe_target(profile)
        presence = observation.presence

        if presence is PresenceState.ABSENT:
            logger.info("Start gate: %s is verified absent, proceeding", profile.id)
            return None

        if presence is PresenceState.ALIVE:
            reason = (
                f"Refusing to start {profile.id}: a live incarnation "
                f"({observation.instance_id}) already runs as "
                f"{profile.container_name!r}. Stop it first, or refresh to "
                "attach to it."
            )
        else:
            reason = (
                f"Refusing to start {profile.id}: could not verify that "
                f"{profile.container_name!r} is absent - "
                f"{observation.physical_evidence.diagnostic or 'no observation'}"
            )

        logger.warning("%s", reason)
        return reason

    async def _resolve_phase(self, profile: ProfileConfig, overrides: dict):
        """
        Phase 1: Resolve via Spark-Agent.

        Requires a complete Agent resolve and enforces Registry↔Spec context
        conformance before any script can execute.

        Returns:
            effective values and local diagnostic argv on success, _ABORT on failure.
        """
        profile_id = profile.id
        result = await _resolve_via_agent(self._agent_url, profile_id, overrides)

        if result.agent_down:
            self._set_error("AGENT_RESOLVE_UNAVAILABLE: qualified launch could not be resolved")
            return self._ABORT

        if result.spec_missing:
            # F157-06: not a rejection of the launch -- the device has no Spec
            # for this profile, which the deploy axis owns.
            self._set_error("AGENT_RESOLVE_SPEC_NOT_FOUND: device holds no Spec for this profile")
            return self._ABORT

        if not result.ok:
            self._set_error("AGENT_RESOLVE_FAILED: qualified launch was rejected")
            return self._ABORT

        payload = result.payload
        if not isinstance(payload, dict) or payload.get("validated") is not True:
            self._set_error(
                "AGENT_RESOLVE_INVALID: qualified launch did not validate"
                + _agent_refusal_codes(payload)
            )
            return self._ABORT

        self._warnings = payload.get("warnings", [])
        launch = payload.get("effective_launch")
        if not isinstance(launch, dict):
            self._set_error("AGENT_RESOLVE_INCOMPLETE: effective launch is missing")
            return self._ABORT
        exec_config = launch.get("exec")
        preview = launch.get("preview")
        eff_params = preview.get("effective", {}) if isinstance(preview, dict) else {}
        if (
            not isinstance(eff_params, dict)
            or not isinstance(preview, dict)
            or preview.get("profile_id") != profile.id
            or preview.get("runtime") != profile.runtime
            or eff_params.get("container_name") != profile.container_name
        ):
            self._set_error("LAUNCH_PROFILE_MISMATCH: Registry and Device Spec profile facts disagree")
            return self._ABORT
        resolved_context = eff_params.get("max_context") if isinstance(eff_params, dict) else None
        if (
            not isinstance(resolved_context, int)
            or isinstance(resolved_context, bool)
            or resolved_context < 1
        ):
            self._set_error("AGENT_RESOLVE_INCOMPLETE: resolved max_context is missing or invalid")
            return self._ABORT
        if resolved_context != profile.max_seq_len:
            self._set_error("LAUNCH_CONTEXT_MISMATCH: Registry and Device Spec context disagree")
            return self._ABORT
        if (
            not isinstance(exec_config, dict)
            or not isinstance(exec_config.get("script_name"), str)
            or not exec_config["script_name"]
            or exec_config["script_name"] != profile.start_script
            or not isinstance(exec_config.get("argv"), list)
            or not exec_config["argv"]
            or not all(isinstance(arg, str) and arg for arg in exec_config["argv"])
        ):
            self._set_error("AGENT_RESOLVE_INCOMPLETE: executable launch data is missing or invalid")
            return self._ABORT

        self._effective_max_seq_len = resolved_context
        logger.info("Qualified launch context=%d passed Registry conformance", resolved_context)

        return eff_params, exec_config["argv"]

    async def _pre_start_cleanup(self, profile_id: str) -> bool:
        """Recheck after resolution. Only explicit Stop may displace an attachment."""
        if self._active_profile is not None:
            self._set_refusal(f"Cannot start {profile_id} while a Heavy profile is attached")
            return False

        if self._host_exiting:
            logger.info("Load abandoned during pre-start cleanup: Router host exiting")
            return False
        if self._cancel_requested:
            logger.info("Load cancelled before start")
            self._set_state(HeavyState.STOPPED)
            return False
        return True

    async def _start_phase(self, profile, resolved, reference, overrides):
        effective, argv = resolved
        self._set_state(HeavyState.STARTING, "Starting container...")
        self._registry_write_status(profile.id, "LOADING")
        reply = await agent_post(
            self._agent_url, "/runtime/v2/heavy/start",
            dict(reference, namespace="productive", profile_id=profile.id,
                 overrides=overrides, effective=effective),
            timeout=AGENT_MUTATION_TIMEOUT_SEC,
        )
        if self._host_exiting:
            return self._ABORT
        result = v2.HeavyResult.model_validate(reply, strict=True)
        if result.outcome != "STARTED":
            raise ValueError("Heavy start unverified")
        self._active_profile = profile
        self._instance_id = result.instance_id
        self._readiness = ReadinessState.INDETERMINATE
        return self._ABORT if self._cancel_requested else argv

    def _readiness_checks(self, profile, reference, protected):
        from os_organism.EC.registry.launch_schema import profile_revision

        identity = self._instance_id
        guard = None

        async def verify():
            nonlocal guard
            observed = await self._observe_target(profile)
            if observed.presence is PresenceState.ABSENT:
                return False
            if (observed.presence is not PresenceState.ALIVE or observed.instance_id != identity
                    or self._instance_id != identity or observed.workload_name != profile.container_name):
                self._unresolved_readiness("Started incarnation changed or unknown")
                raise _cold.Failure(self._control_diagnostic)
            try:
                info, state = await self._heavy_evidence(profile.id)
            except v2.Refusal as exc:
                raise _cold.Failure("Productive evidence lost") from exc
            if (not self._ready_device or info.get("device_id") != self._ready_device
                    or state.matches_revision(info, profile, identity, reference["profile_revision"]) is not True):
                raise _cold.Failure("Live productive revision or ownership unverified")
            if protected:
                image = observed.artifact_id or ""
                bundle = reference.setdefault("profile_bundle_id", info.get("profile_bundle_id"))
                if (state.occupancy != "PRODUCTIVE" or not v2.full_id(bundle)
                        or info.get("profile_bundle_id") != bundle
                        or not image.startswith("sha256:") or not v2.full_id(image[7:])):
                    raise _cold.Failure("Productive guard binding lost")
                key = (image[7:], reference["profile_revision"])
                if guard is None:
                    guard = _cold.Guard(self._agent_url, identity, key)
                if guard.key != key:
                    raise _cold.Failure("Productive image changed")
                await guard.check()
            # Re-read after the last network await, including a blocked guard.
            current = self._read_row(profile.id)
            if (info.get("client_id") != current.client_id or profile_revision(current) != reference["profile_revision"]
                    or self._project_row(profile.id, instance=current) != profile):
                raise _cold.Failure("Registry launch identity changed")
            return True

        async def monitor():
            if guard is not None:
                await guard.check()

        return verify, monitor if protected else None

    async def _cold_start(self, profile, reference, argv, protected, deadline):
        verify, monitor = self._readiness_checks(profile, reference, protected)

        async def require_live():
            if not await verify():
                self._unresolved("Started incarnation exited")
                raise _cold.Failure(self._control_diagnostic)

        async def phases():
            attempt = 0
            while await self._health_phase(profile, profile.id, argv, verify, deadline):
                await require_live()
                _cold.remaining(deadline)
                try:
                    limit = asyncio.get_running_loop().time() + profile.warmup.timeout_sec
                    async with asyncio.timeout_at(min(limit, deadline)):
                        passed = await self._warmup_phase(profile, profile.id, argv)
                    _cold.remaining(deadline)
                    _cold.remaining(limit)
                    if not passed:
                        return False
                except TimeoutError as exc:
                    _cold.remaining(deadline)
                    raise _cold.Failure("Warmup timeout, dispatch uncertain") from exc
                except _cold.NotSent:
                    await require_live()
                    await _cold.backoff(self.config.runtimes.heavy.health_defaults.backoff_sec, attempt, deadline)
                    attempt += 1
                    continue
                await require_live()
                return True
            return False

        identity = self._instance_id

        async def confirm():
            observed = await self._observe_target(profile)
            if observed.workload_name == profile.container_name:
                if observed.presence is PresenceState.ABSENT:
                    self._unresolved("Started incarnation exited")
                    return True
                if observed.presence is PresenceState.ALIVE:
                    if observed.instance_id == identity:
                        return False
                    if v2.full_id(observed.instance_id):
                        self._unresolved_readiness("Started incarnation changed")
                        return True
            return None

        progress = self._progress.watch(identity, deadline, confirm) if self._progress else None
        return await _cold.run(phases(), deadline, self._cold_cancel, monitor, progress=progress)

    async def _health_phase(self, profile: ProfileConfig, profile_id: str, argv: list, verify, deadline) -> bool:
        """
        Phase 4: Health check with alive-guard.
        Returns False on failure or cancel.
        """
        health_result = await self._health_poll(profile, verify, deadline)

        if self._host_exiting or self._cancel_requested or health_result == "CANCELLED":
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
        """Phase 5: Warmup request. Returns False on failure or cancel."""
        self._set_state(HeavyState.WARMING, "Warming up model...")
        warmup_ok = await self._warmup(profile)

        if self._host_exiting:
            logger.info("Load abandoned during warmup: Router host exiting")
            return False
        if self._cancel_requested:
            logger.info("Load cancelled during warmup")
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

    async def _health_poll(self, profile: ProfileConfig, verify, deadline) -> HealthVerdict:
        """Poll health endpoint with backoff. Delegates to _health.health_poll."""
        self._set_state(HeavyState.CHECKING, "Starting health checks...")
        health_config = self.config.runtimes.heavy.health_defaults

        def _progress(attempted, max_a, remaining):
            self._health_attempted = attempted
            self._health_max = max_a
            self._activity = f"Health check {attempted} (~{remaining}s remaining)"

        result, self._health_attempted, self._health_max = await health_poll(
            health_url=profile.health_url,
            container_name=profile.container_name,
            agent_url=self._agent_url,
            backoff=health_config.backoff_sec,
            timeout=health_config.timeout_sec,
            cancel_fn=lambda: self._cancel_requested or self._host_exiting,
            progress_fn=_progress,
            cold=(profile, verify, deadline),
        )
        return result

    # =========================================================================
    # Warmup (delegates to _health module)
    # =========================================================================

    async def _warmup(self, profile: ProfileConfig) -> bool:
        """Send warmup request. Delegates to _health.warmup."""
        if self._host_exiting:
            logger.info("Warmup abandoned: Router host exiting")
            return False
        if self._cancel_requested:
            logger.info("Warmup cancelled")
            return False
        return await warmup(
            endpoint=profile.endpoint,
            model_name=profile.model_name,
            prompt=profile.warmup.prompt,
            max_tokens=profile.warmup.max_tokens,
            timeout_sec=profile.warmup.timeout_sec,
            cold=True,
        )

    # =========================================================================
    # Stop
    # =========================================================================

    async def stop(self, cancel: bool = False) -> dict:
        """The load alone owns cleanup, even if the caller goes away."""
        refused = {"ok": False, "was_running": False, "was_cancelled": False,
                   "reason": "Another operation in progress"}
        if self._host_exiting:
            return {**refused, "reason": "Host exiting"}
        if self.is_operation_in_progress():
            if not cancel or self._load_task is None or self._active_task is not self._load_task or self._cancel_requested:
                return refused
            self._cancel_requested = True
            self._cold_cancel.set()
            outcome = {**refused, "was_cancelled": True, "reason": "Launch outcome unknown. Refresh required."}
            self._cancel_outcome = outcome
            await asyncio.shield(self._load_task)
            return outcome
        try:
            outcome = await self._run_exclusive("Heavy stop", self._stop_internal)
        except OperationInProgress:
            return refused
        return {**outcome, "was_cancelled": False}

    async def release_host_work(self) -> None:
        """Abandon Router-local Heavy work because this host process is exiting.

        Cancels in-flight load/readiness tasks and drops in-memory
        attachment/readiness/task state. Does not call the Agent, does not run
        `_stop_internal()`, and does not rewrite persisted runtime status.
        Surviving Heavy is re-acquired on the next start by BL-143 observation.
        """
        self._host_exiting = True
        self._cold_cancel.set()
        if self.trial is not None:
            self.trial.cancel_signal.set()
        task = self._active_task
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(task, timeout=self.HOST_RELEASE_TIMEOUT_SEC)
            except asyncio.TimeoutError:
                logger.warning(
                    "Load task did not finish within %.1ss of host exit; cancelling locally",
                    self.HOST_RELEASE_TIMEOUT_SEC,
                )
                task.cancel()
                try:
                    await asyncio.wait_for(task, timeout=1.0)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    pass
            except asyncio.CancelledError:
                pass
        self._active_task = self._load_task = None
        if self.trial is not None:
            self.trial.ready = None
        self._active_profile = None
        self._instance_id = None
        self._readiness = ReadinessState.INDETERMINATE
        self._effective_max_seq_len = None
        logger.info("Router-local runtime work released; Heavy lifecycle unchanged")

    CANCELLED_AND_CONVERGED_REASON = "load cancelled; runtime converged to OFF"

    def resolve_stop_target(self, *, log_absence: bool = True) -> Optional[ProfileConfig]:
        """A persisted lifecycle row cannot identify a process."""
        return self._active_profile if v2.full_id(self._instance_id) else None

    async def _stop_internal(self) -> dict:
        """Freeze before any await. A replacement needs a separate attach and command."""
        target = self.resolve_stop_target()
        expected = self._instance_id
        refused = {"ok": False, "was_running": target is not None, "reason": "no canonical Heavy stop target"}
        if target is None:
            logger.info("No canonical stop target")
            return refused
        try:
            _, state = await self._heavy_evidence(target.id)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, v2.Refusal) else "Heavy target unknown"
            self._unresolved(reason)
            return {**refused, "reason": reason}
        # Partial enumeration is permitted for stop. Positive contrary evidence
        # invalidates this attachment even if the named observer later fails.
        if any(item.container_name == target.container_name
               and (item.instance_id != expected or item.namespace != "productive"
                    or item.profile_id != target.id) for item in state.live):
            self._unresolved("Conflicting live identity. Refresh required.")
            return {**refused, "reason": self._control_diagnostic}
        before = await self._observe_target(target)
        if before.presence is PresenceState.ALIVE and before.instance_id != expected:
            self._unresolved("Attached incarnation was replaced. Refresh required.")
            return {**refused, "reason": self._control_diagnostic}
        if self._host_exiting:
            return {**refused, "reason": "Host exiting"}
        self._set_state(HeavyState.STOPPING, "Stopping container...")
        try:
            reply = await agent_post(
                self._agent_url, "/runtime/v2/heavy/stop",
                {"namespace": "productive", "profile_id": target.id, "expected_instance_id": expected},
                timeout=AGENT_MUTATION_TIMEOUT_SEC,
            )
            result = v2.HeavyResult.model_validate(reply, strict=True)
            if result.outcome != "OFF" or result.instance_id != expected:
                raise ValueError("Invalid Heavy stop confirmation")
        except Exception:
            return self._stop_unresolved(target, True, "Heavy stop unverified. Refresh required.")
        if self._host_exiting:
            return {**refused, "reason": "Host exiting"}
        observation = await self._observe_target(target)
        if self._host_exiting:
            return {**refused, "reason": "Host exiting"}
        if observation.presence is PresenceState.ABSENT:
            return await self._confirm_stopped(target, True)
        return self._stop_unverified(target, observation, True)

    async def _observe_target(self, target: ProfileConfig):
        """Typed observation of the target's workload. Total."""
        name = (target.container_name or "").strip()
        if not name:
            return indeterminate(
                workload_name="",
                diagnostic=f"{target.id}: row carries no workload name to observe",
            )
        try:
            return await self._observe(name, timeout=self.STOP_OBSERVE_TIMEOUT_SEC)
        except Exception as e:  # noqa: BLE001
            return indeterminate(
                workload_name=name,
                diagnostic=f"observer raised: {type(e).__name__}: {e}",
            )

    async def _confirm_stopped(
        self, target: ProfileConfig, was_running: bool
    ) -> dict:
        """Verified absent: hand the row to the one component allowed to write
        OFF, and act on its typed verdict."""
        try:
            row = self._read_row(target.id)
        except Exception as e:  # noqa: BLE001
            return self._stop_unresolved(
                target, was_running,
                f"{target.id}: stopped but its Registry row could not be read "
                f"({type(e).__name__}: {e})",
            )

        try:
            results = await reconcile_heavy_scope(
                [row], self._observe, self._lifecycle_store,
            )
        except Exception as e:  # noqa: BLE001
            return self._stop_unresolved(
                target, was_running,
                f"{target.id}: reconciliation after stop failed "
                f"({type(e).__name__}: {e})",
            )

        if not results:
            return self._stop_unresolved(
                target, was_running, f"{target.id}: reconciliation returned no verdict"
            )

        action = results[0].action.value
        if action in ("WROTE_OFF", "NOOP_OFF"):
            self._active_profile = None
            self._instance_id = None
            self._control_state = ControlState.CONTROLLED
            self._control_diagnostic = None
            self._readiness = ReadinessState.INDETERMINATE
            self._cancel_requested = False
            self._reset_health_progress()
            self._effective_max_seq_len = None
            self._set_state(HeavyState.STOPPED)
            logger.info("Stop verified for %s (%s)", target.id, action)
            return {"ok": True, "was_running": was_running, "reason": None}

        return self._stop_unresolved(
            target, was_running,
            f"{target.id}: stop could not be confirmed [{action}]"
            + (f": {results[0].diagnostic}" if results[0].diagnostic else ""),
        )

    def _stop_unverified(
        self, target: ProfileConfig, observation, was_running: bool
    ) -> dict:
        """The Agent reported OFF but the runtime is still there, or could not be seen."""
        if observation.presence is PresenceState.ALIVE:
            diagnostic = (
                f"{target.id}: Agent reported OFF but the runtime is still alive "
                f"(instance_id={observation.instance_id})"
            )
        else:
            diagnostic = (
                f"{target.id}: stop could not be verified — "
                f"{observation.physical_evidence.diagnostic or 'no observation'}"
            )
        return self._stop_unresolved(target, was_running, diagnostic)

    def _stop_unresolved(
        self, target: ProfileConfig, was_running: bool, diagnostic: str
    ) -> dict:
        """No OFF is written and the attach memory is dropped: we can no longer
        vouch for what we hold. control_state carries the real answer."""
        self._active_profile = None
        self._instance_id = None
        self._readiness = ReadinessState.INDETERMINATE
        self._control_state = ControlState.UNRESOLVED
        self._control_diagnostic = diagnostic
        self._reset_health_progress()
        self._set_state(HeavyState.STOPPED)
        logger.warning("Stop unresolved: %s", diagnostic)
        return {"ok": True, "was_running": was_running, "reason": diagnostic}
