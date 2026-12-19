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

import httpx2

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

# How long the Router waits for /runtime/exec-script. The Agent runs the
# script under its own 120 s timeout; waiting longer lets the Agent's own
# verdict (a result, or its timeout) arrive instead of the Router abandoning
# the request first and not knowing whether the script ran.
AGENT_SCRIPT_TIMEOUT_SEC = 150.0


class OperationInProgress(Exception):
    """The single operation slot is held by something else.

    Raised before any work is attempted, so a caller that sees it knows
    nothing was started and nothing needs undoing.
    """

# Persisted statuses that claim something should be running, and therefore
# make a row a candidate for the canonical stop target.
_STOPPABLE_STATUSES = frozenset({"LOADING", "RUNNING"})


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

        self._since = datetime.now(timezone.utc)
        self._last_error: Optional[str] = None
        self._activity: Optional[str] = None
        self._health_attempted = 0
        self._health_max = 0

        self._operation_lock = asyncio.Lock()
        self._active_task: Optional[asyncio.Task] = None
        self._cancel_requested = False
        # Host-process exit is not Heavy cancel. Reusing `_cancel_requested`
        # would let an in-flight load run cancel→`_stop_internal()` as a
        # containment side effect of Router shutdown.
        self._host_exiting = False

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

    def _project_row(self, profile_id: str) -> ProfileConfig:
        """Project exactly ONE Registry row into a ProfileConfig.

        Deliberately not _get_live_profiles: that projects every row and is
        all-or-nothing, so one unrelated malformed row would block an otherwise
        valid attach. Attaching one runtime should depend on one row.
        """
        from os_organism.EC.registry.store import RegistryStore

        if self._registry_store is not None:
            instance = self._registry_store.get_instance(profile_id)
        else:
            with RegistryStore() as store:
                instance = store.get_instance(profile_id)

        if instance is None:
            raise LookupError(f"no Registry row for {profile_id!r}")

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
    # its script and is only asking what is physically left.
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
        """Health, then warmup, then the verdict. Bounded at every step."""
        health = await self._readiness_health(profile)

        if health == "CONTAINER_EXITED":
            # The alive-guard says the runtime died between attach and now.
            # Absence is not something readiness may assert on its own — it goes
            # back through the sanctioned reconciler.
            return await self._handle_process_loss(profile)

        if health != "READY":
            return self._not_ready(
                f"{profile.id}: health did not come up within "
                f"{self.READINESS_HEALTH_BUDGET_SEC:.0f}s ({health})"
            )

        if not await self._readiness_warmup(profile):
            return self._not_ready(f"{profile.id}: warmup did not answer")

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
                    cancel_fn=lambda: False,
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
            control_state = self.reconcile_control(results)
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
            and not self.is_operation_in_progress()
        )

    # The lifecycle states a LOAD passes through. `refresh` is the only other
    # operation that claims `_active_task`, and it never enters any of them, so
    # "one of these AND an operation in flight" identifies a load in flight and
    # nothing else.
    _LOAD_IN_FLIGHT_STATES = frozenset({
        HeavyState.STARTING, HeavyState.CHECKING, HeavyState.WARMING,
    })

    def can_stop(self) -> bool:
        """A stop is offerable whenever a canonical target resolves — in ANY
        control state — and also while a load is in flight, where stopping
        means CANCELLING it.

        This is the point of resolving from persisted facts: UNRESOLVED is
        exactly when an operator most needs to stop something, and refusing
        then would strand the runtime the Router lost track of.

        The cancellation clause restores a capability BL-143 removed by
        accident. `stop(cancel=True)` has always cancelled an in-flight load
        (WO-7a M4 kept that path intact), but since WO-7b this predicate
        answered False for the whole of STARTING/CHECKING/WARMING — so a UI
        that renders `can_stop` faithfully, which is the whole point of the
        flag, greyed Stop out until the load reached READY. Before BL-143 an
        operator could abandon a load the moment they saw it was wrong; a
        900-second warmup made that a long wait to get the ability back.

        No target is required in that case, deliberately: the cancellation IS
        the action, and it is worth offering whether or not a container exists
        yet to stop afterwards.

        A refresh in flight still answers False. It holds `_active_task` too,
        but there is nothing to cancel — it observes and settles, and a stop
        that waited for it would only be the idle stop one moment later.
        """
        if self.is_operation_in_progress():
            return self._state in self._LOAD_IN_FLIGHT_STATES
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

    async def _deploy_gate(self, profile_id: str):
        """Refuse a start whose deploy state is not DEPLOYED, or permit it.

        Returns the task-result dict for a refusal, or None to proceed.
        Publishes the refusal the same way every other task-level gate does —
        `_set_refusal`, never `_set_error`: a refusal is not a fault, nothing
        was attempted and the runtime the operator already has is untouched.
        """
        try:
            verdict = await self.deploy_refusal(profile_id)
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

        if self._active_task is not None and not self._active_task.done():
            logger.warning("Load rejected: operation in progress")
            return False

        self._cancel_requested = False
        self._host_exiting = False
        return True

    def set_active_task(self, task: asyncio.Task) -> None:
        """Register the active load task."""
        self._active_task = task

    def is_operation_in_progress(self) -> bool:
        return self._active_task is not None and not self._active_task.done()

    async def device_start_refusal(self, target_id=None):
        """Router-visible occupancy only. The display snapshot is never evidence."""
        if self._active_profile is not None or self._control_state is not ControlState.CONTROLLED:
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
        if self._profile_projection_issues or not profiles:
            return "Heavy profile scope unavailable"
        for profile in profiles:
            # Heavy observes its own target immediately before dispatch.
            if profile.id != target_id:
                observation = await self._observe_target(profile)
                if observation.presence is not PresenceState.ABSENT:
                    return "Heavy workload present or unverified"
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
        if self.is_operation_in_progress() or self._operation_lock.locked():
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
        """
        Load a Heavy profile with C3 parameter resolution.

        Lifecycle phases: resolve -> cleanup -> START GATE -> start -> health ->
        warmup -> ready -> identity capture. Each phase returns a success/abort
        signal; load_profile orchestrates.

        The start gate exists because every start script runs `docker rm -f`
        before `docker run`: once the Agent call is made, a live container of
        that name is already destroyed and the Router cannot intervene. So the
        last thing before that call is a fresh observation, and only a verified
        ABSENT gets through.

        Returns {"ok": bool, "reason": str | None} - the same shape stop() uses.
        ok=False means the load was refused or failed; nothing was started when
        a gate refused.

        Note:
            Call try_begin_load() first to ensure exclusivity.
        """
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

        overrides = overrides or {}
        self._warnings = []

        async with self._operation_lock:
            try:
                # THE AUTHORITATIVE DEPLOY GATE.
                #
                # First inside the operation, before resolve and before
                # cleanup, because both of those have side-effect potential and
                # this must refuse while nothing has happened yet.
                #
                # It cannot be folded into `/resolve`, and that is the whole
                # reason it exists: for a STALE profile `/resolve` SUCCEEDS.
                # The agent validates the Spec it is holding, which is the old
                # one — so the Router would resolve cleanly, clean up, and
                # start the profile the device happens to have rather than the
                # one the Registry describes. Only `DEPLOYED` gets through.
                #
                # Re-asked here even though `/load` already asked
                # synchronously: that answer is one round trip old, the device
                # is shared, and the cost of acting on a stale permission is a
                # destroyed container.
                refusal = await self._deploy_gate(profile_id)
                if refusal is not None:
                    return refusal

                refusal = await self.device_start_refusal(profile_id)
                if refusal:
                    self._set_refusal(refusal)
                    return {"ok": False, "reason": refusal}

                exec_config = await self._resolve_phase(profile, overrides)
                if exec_config is self._ABORT:
                    return {"ok": False, "reason": self._last_error}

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

                # M2: the last check before the destructive Agent call.
                refusal = await self._start_observation_gate(profile)
                if refusal is not None:
                    # The gate stays a pure predicate — it observes
                    # and answers, it does not touch state. Surfacing the
                    # refusal is the orchestrator's job, alongside every other
                    # outcome it publishes.
                    self._set_refusal(refusal)
                    return {"ok": False, "reason": refusal}

                argv = await self._start_phase(profile, profile_id, exec_config)
                if argv is self._ABORT:
                    return {"ok": False, "reason": self._last_error}

                if not await self._health_phase(profile, profile_id, argv):
                    return {"ok": False, "reason": self._last_error}

                if not await self._warmup_phase(profile, profile_id, argv):
                    return {"ok": False, "reason": self._last_error}

                self._set_state(HeavyState.READY, "Ready")
                self._registry_write_status(profile_id, "RUNNING")
                logger.info("Profile %s is READY", profile_id)

                # M4: capture the incarnation we just started, so the identity
                # check on a later stop works for started runtimes too.
                if not await self._capture_started_incarnation(profile):
                    return {"ok": False, "reason": self._last_error}

                return {"ok": True, "reason": None}

            except httpx2.HTTPError as e:
                logger.exception("Agent2 HTTP error loading profile %s", profile_id)
                self._set_error(f"Agent2 error: {e}")
                self._registry_write_status(profile_id, "ERROR")
                return {"ok": False, "reason": self._last_error}
            except Exception as e:
                logger.exception("Error loading profile %s", profile_id)
                self._set_error(str(e))
                self._registry_write_status(profile_id, "ERROR")
                return {"ok": False, "reason": self._last_error}
            finally:
                self._active_task = None

    async def _start_observation_gate(self, profile: ProfileConfig) -> Optional[str]:
        """Fresh observation immediately before the start script. Returns a
        refusal reason, or None to proceed.

        Only a VERIFIED ABSENT proceeds. ALIVE is refused because the start
        script would destroy that container; INDETERMINATE is refused because
        "I could not tell" is not permission - and the cost of being wrong is a
        destroyed runtime somebody is using, not a retry.

        Nothing here changes state: a refusal leaves the manager exactly as it
        found it, so the operator can refresh or stop and try again.
        """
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

    async def _capture_started_incarnation(self, profile: ProfileConfig) -> bool:
        """Observe what we just started and hold its identity.

        A start that cannot name its own incarnation leaves control incomplete:
        a later stop could not tell our child from a replacement. Returns False
        (with the existing ERROR handling applied) when the identity cannot be
        established. No absence is inferred here - the row keeps whatever the
        lifecycle path already wrote.
        """
        observation = await self._observe_target(profile)

        if observation.presence is PresenceState.ALIVE and observation.instance_id:
            self._instance_id = observation.instance_id
            self._control_state = ControlState.CONTROLLED
            self._control_diagnostic = None
            self._readiness = ReadinessState.READY
            logger.info(
                "Start captured incarnation %s for %s",
                observation.instance_id, profile.id,
            )
            return True

        self._set_error(
            f"Started {profile.id} but could not establish its incarnation "
            f"identity ({observation.presence.value}: "
            f"{observation.physical_evidence.diagnostic or 'no identity'})"
        )
        self._registry_write_status(profile.id, "ERROR")
        return False

    # -- Phase methods --------------------------------------------------------

    async def _resolve_phase(self, profile: ProfileConfig, overrides: dict):
        """
        Phase 1: Resolve via Spark-Agent.

        Requires a complete Agent resolve and enforces Registry↔Spec context
        conformance before any script can execute.

        Returns:
            complete exec_config on success, _ABORT on failure.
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
            not isinstance(preview, dict)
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

        return exec_config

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

    async def _start_phase(self, profile: ProfileConfig, profile_id: str, exec_config):
        """
        Phase 3: Start container via Agent2.
        Returns argv list on success, _ABORT on failure.
        """
        self._set_state(HeavyState.STARTING, "Starting container...")
        self._registry_write_status(profile_id, "LOADING")

        script_name = exec_config["script_name"]
        argv = exec_config["argv"]

        if self._host_exiting:
            logger.info("Load abandoned before script execution: Router host exiting")
            return self._ABORT
        if self._cancel_requested:
            logger.info("Load cancelled before script execution")
            self._set_state(HeavyState.STOPPED)
            return self._ABORT

        logger.info("Starting qualified profile %s with %d argv values", profile_id, len(argv))

        agent_result = await agent_post(
            self._agent_url,
            "/runtime/exec-script",
            {"script": script_name, "argv": argv},
            timeout=AGENT_SCRIPT_TIMEOUT_SEC,
        )

        if self._host_exiting:
            logger.info("Load abandoned after start script: Router host exiting")
            return self._ABORT

        # A script the Agent stopped waiting for may still have started the
        # runtime, so its timeout is not a failure: the health poll and the
        # alive-guard decide what is actually there.
        if agent_result.get("timed_out") is True:
            logger.warning(
                "Start script for %s hit the Agent's timeout; the health poll decides",
                profile_id,
            )
        elif agent_result.get("returncode", -1) != 0:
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
        Returns False on failure or cancel.
        """
        health_result = await self._health_poll(profile)

        if health_result == "CANCELLED":
            if self._host_exiting:
                logger.info("Load abandoned during health check: Router host exiting")
                return False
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
        """Phase 5: Warmup request. Returns False on failure or cancel."""
        self._set_state(HeavyState.WARMING, "Warming up model...")
        warmup_ok = await self._warmup(profile)

        if self._host_exiting:
            logger.info("Load abandoned during warmup: Router host exiting")
            return False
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

    async def _health_poll(self, profile: ProfileConfig) -> HealthVerdict:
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
            cancel_fn=lambda: self._cancel_requested or self._host_exiting,
            progress_fn=_progress,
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
        )

    # =========================================================================
    # Stop
    # =========================================================================

    async def stop(self, cancel: bool = False) -> dict:
        """
        Stop the canonical Heavy target. If a load is in progress and
        cancel=True, sets cancel flag and waits for graceful termination.

        Returns {"ok": bool, "was_running": bool, "was_cancelled": bool,
                 "reason": str | None}. ok=False means no canonical target
        could be resolved AND nothing else was achieved, so the caller should
        treat the request as refused.
        """
        was_cancelled = False

        if cancel and self._active_task is not None and not self._active_task.done():
            self._cancel_requested = True
            was_cancelled = True
            logger.info("Cancel requested for running load operation")

            try:
                await asyncio.wait_for(self._active_task, timeout=10.0)
            except asyncio.TimeoutError:
                logger.warning("Load task did not finish within 10s after cancel")

        async with self._operation_lock:
            outcome = await self._stop_internal()

        outcome["was_cancelled"] = was_cancelled
        return self._settle_cancelled_stop(outcome, was_cancelled)

    async def release_host_work(self) -> None:
        """Abandon Router-local Heavy work because this host process is exiting.

        Cancels in-flight load/readiness tasks and drops in-memory
        attachment/readiness/task state. Does not call the Agent, does not run
        `_stop_internal()`, and does not rewrite persisted runtime status.
        Surviving Heavy is re-acquired on the next start by BL-143 observation.
        """
        self._host_exiting = True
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
        self._active_task = None
        self._active_profile = None
        self._instance_id = None
        self._readiness = ReadinessState.INDETERMINATE
        self._effective_max_seq_len = None
        logger.info("Router-local runtime work released; Heavy lifecycle unchanged")

    # Reason reported when a stop's whole effect was cancelling a load that
    # then cleaned up after itself. Named rather than inlined so the tests and
    # the operator read the same words.
    CANCELLED_AND_CONVERGED_REASON = "load cancelled; runtime converged to OFF"

    def _settle_cancelled_stop(self, outcome: dict, was_cancelled: bool) -> dict:
        """Report a cancellation that fully succeeded as a success.

        BL-143 AP-X addendum 2 (PL ruling). A stop issued mid-load cancels the
        load task, and the cancelled task cleans up after ITSELF — `_health_phase`
        runs `_stop_internal()` on CANCELLED, which walks the verified sequence
        and converges the row to OFF. By the time this method's caller runs
        `_stop_internal()` a second time there is legitimately nothing left to
        stop, and it says so with ok=False — which the API turned into a 409
        for a request whose intent had succeeded completely.

        So the refusal is re-read, and ONLY in the one case where every fact
        says the work is done:

          - this call actually cancelled an in-flight load, and
          - the second pass found no canonical target, and
          - the scope is CONTROLLED — the Router VERIFIED there is nothing
            there, rather than having lost track of it, and
          - nothing is attached and the lifecycle state is STOPPED.

        The CONTROLLED clause is what makes this safe: a cleanup that could not
        verify leaves the scope UNRESOLVED, and an unverified stop must never be
        reported as a success. An idle stop with no target keeps ok=False and
        its own reason — nothing was cancelled and nothing was achieved.

        Result construction only: no phase of the stop sequence, no
        cancellation mechanic and no persisted state is touched here.
        """
        if not was_cancelled or outcome.get("ok"):
            return outcome
        if (
            self._control_state is ControlState.CONTROLLED
            and self._state is HeavyState.STOPPED
            and self._active_profile is None
        ):
            logger.info(
                "Stop cancelled an in-flight load and the scope converged: %s",
                self.CANCELLED_AND_CONVERGED_REASON,
            )
            return {
                **outcome,
                "ok": True,
                "reason": self.CANCELLED_AND_CONVERGED_REASON,
            }
        return outcome

    def resolve_stop_target(self, *, log_absence: bool = True) -> Optional[ProfileConfig]:
        """The canonical managed Heavy target, from PERSISTED facts only.

        Never derived from observation: a stop must act on the runtime this
        system is responsible for, not on whichever process happens to answer a
        probe. Selecting by observation is how a foreign container of the same
        name gets killed.

        Resolution order:
          1. the attached profile, if one is attached;
          2. otherwise the single Heavy row persisted as LOADING or RUNNING.

        Zero such rows means there is nothing to stop; more than one means the
        exclusive-slot assumption is already broken and guessing between them
        would be worse than refusing. Both answer None.

        `log_absence=False` is for the status read behind `can_stop`, which
        asks on every poll: "no target" is the normal idle answer there, not
        news about a stop.
        """
        if self._active_profile is not None:
            return self._active_profile

        try:
            candidates = self._persisted_stop_candidates()
        except Exception as e:  # noqa: BLE001 — a stop must not raise on a read
            logger.warning(
                "Stop target resolution could not read the Registry (%s: %s)",
                type(e).__name__, e,
            )
            return None

        if len(candidates) != 1:
            if log_absence:
                logger.info(
                    "No canonical stop target: %d Heavy row(s) persisted as %s",
                    len(candidates), sorted(_STOPPABLE_STATUSES),
                )
            return None

        try:
            return self._project_row(candidates[0])
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "Stop target %s could not be projected from its Registry row "
                "(%s: %s)", candidates[0], type(e).__name__, e,
            )
            return None

    def _persisted_stop_candidates(self) -> list[str]:
        """Heavy profile ids whose persisted status says something should be
        running. Ollama is excluded by the same boundary the reconciler uses."""
        from os_organism.EC.registry.store import ALWAYS_ON_RUNTIMES, RegistryStore

        if self._registry_store is not None:
            instances = self._registry_store.list_instances()
        else:
            with RegistryStore() as store:
                instances = store.list_instances()

        return [
            inst.runtime_profile_id
            for inst in instances
            if inst.runtime not in ALWAYS_ON_RUNTIMES
            and inst.runtime_status in _STOPPABLE_STATUSES
        ]

    async def _stop_internal(self) -> dict:
        """
        Stop the canonical target and write OFF only on verified absence.

        Must hold operation_lock (see stop()).

        Sequence:
          1. resolve the canonical target from persisted facts;
          2. if attached with an incarnation identity, observe first — an ALIVE
             runtime carrying a DIFFERENT identity is not the child we attached,
             so the attach memory is dropped before anything is stopped;
          3. run the stop script;
          4. observe again, typed;
          5. only a verified ABSENT reaches the reconciler, which owns the OFF
             write. Anything else leaves the row exactly as it was.

        There is deliberately NO unconditional OFF write: reporting a runtime
        as stopped because a script exited zero is how a Registry row starts
        lying about a container that is still serving.
        """
        target = self.resolve_stop_target()
        if target is None:
            reason = (
                "no canonical Heavy stop target: nothing is attached and the "
                "Registry does not persist exactly one LOADING/RUNNING row"
            )
            logger.info("Stop refused — %s", reason)
            return {"ok": False, "was_running": False, "reason": reason}

        was_running = self._active_profile is not None

        # (2) Identity check before we act on anything.
        if self._active_profile is not None and self._instance_id is not None:
            target = await self._verify_attached_incarnation(target)
            if target is None:
                reason = (
                    "attached incarnation was replaced and no canonical target "
                    "remains"
                )
                logger.info("Stop refused — %s", reason)
                return {"ok": False, "was_running": was_running, "reason": reason}

        logger.info("Stopping canonical target %s", target.id)
        self._set_state(HeavyState.STOPPING, "Stopping container...")

        # (3) Run the stop script. Its exit code is a hint, never a verdict.
        await self._run_stop_script(target)

        # (4) Ask what is physically there now.
        observation = await self._observe_target(target)

        # (5) Only verified absence may demote the row.
        if observation.presence is PresenceState.ABSENT:
            return await self._confirm_stopped(target, was_running)

        return self._stop_unverified(target, observation, was_running)

    async def _verify_attached_incarnation(
        self, target: ProfileConfig
    ) -> Optional[ProfileConfig]:
        """Refuse to treat a replacement as the child we attached.

        A live runtime under the same name but a different incarnation identity
        is somebody else's process as far as this Router is concerned. The
        attach memory is dropped and the target is re-resolved from persisted
        facts, so the stop still proceeds against the row — but never on the
        false premise that we are stopping our own child.
        """
        observation = await self._observe_target(target)
        if observation.presence is not PresenceState.ALIVE:
            return target
        if observation.instance_id == self._instance_id:
            return target

        diagnostic = (
            f"{target.id}: attached incarnation {self._instance_id} was replaced "
            f"by {observation.instance_id}; the attach no longer describes the "
            "running runtime"
        )
        logger.warning("Incarnation mismatch on stop: %s", diagnostic)
        self._active_profile = None
        self._instance_id = None
        self._readiness = ReadinessState.INDETERMINATE
        self._control_state = ControlState.UNRESOLVED
        self._control_diagnostic = diagnostic

        return self.resolve_stop_target()

    async def _run_stop_script(self, target: ProfileConfig) -> None:
        """Best-effort stop script. Never raises: the verdict comes from the
        observation that follows, not from this."""
        try:
            result = await agent_post(
                self._agent_url,
                "/runtime/exec-script",
                {"script": target.stop_script, "argv": [target.container_name]},
                timeout=AGENT_SCRIPT_TIMEOUT_SEC,
            )
            if result.get("returncode", -1) != 0:
                logger.warning(
                    "Stop script returned %s: %s",
                    result.get("returncode"), result.get("stderr", "")[:100],
                )
        except httpx2.HTTPError as e:
            logger.warning("Agent2 stop error (continuing): %s", e)
        except Exception as e:  # noqa: BLE001 — JSON decode etc.
            logger.warning("Stop error (continuing): %s", e)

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
        """The script ran but the runtime is still there, or could not be seen."""
        if observation.presence is PresenceState.ALIVE:
            diagnostic = (
                f"{target.id}: stop script ran but the runtime is still alive "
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
