"""Apply — the half of the pipeline that is allowed to change things.

    facts + preflight + observations -> plan()   -> StartPlan     (pure, AP-1)
    StartPlan                        -> apply()  -> CampaignReport (here)

Fixed order, and every step of it is a constraint rather than a preference:

1. **acquire lock** — before anything mutates, so a second invocation refuses
   instead of racing (L1).
2. **mutating persistence preflight** — today's pre-spawn DB step, semantics
   unchanged and merely relocated out of the fact phase into apply where a
   mutation belongs (F3). Its `--dry-run` twin already informed the plan.
3. **ENV export** — from the plan's L3 map only. This module invents no key and
   no value; it copies what preflight derived from loader output.
4. **spawns** — P5 requires ENV before Caddy starts, which is why 3 precedes 4
   for every service rather than per service.
5. **bounded evidence waits** — no unbounded poll, no monitor loop.
6. **final report**, then **release**, then return.

What apply deliberately does NOT do: stop anything, tear anything down, retry a
spawn, or keep running after the campaign. On a failed campaign the services it
already started stay up; the report names them. Stop is `os stop`.

Genericity is the Cap-B claim under test: this module reads `SERVICE_FACTS` and
a `StartPlan` and contains no service name. Everything that would otherwise be
a branch -- which services need ENV, which evidence is proxied, what proves a
start -- is data in `facts.py`.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import traceback
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .capture import CaptureStore, Progress, TransitionRecord
from .facts import (
    SERVICE_FACTS,
    CwdAnchor,
    PaneGroup,
    ServiceFact,
    resolve_placeholders,
)
from .lock import LOCK_FILENAME, CampaignLock, GuardReason, LockOutcome
from .planning import BlockReason, CampaignCause, CampaignVerdict, PlanAction, StartPlan
from .ports import launch_argv
from .report import CampaignReport, living_from
from .spawn import (
    NO_WINDOW,
    PANE_MARKER,
    ServiceLaunch,
    Spawner,
    SpawnResult,
    WindowsTerminalSpawner,
    resolve_shell,
)

# Per-service startup-evidence budget. 15s matches the legacy launcher's own
# wait, so a start that was fast enough before stays fast enough now.
DEFAULT_EVIDENCE_TIMEOUT = 15.0
DEFAULT_POLL_INTERVAL = 0.5

# Outcome vocabulary for one service inside a campaign. Frame §9 service-state
# concepts, not campaign outcomes and not plan actions -- the three stay apart.
OUTCOME_READY = "READY"
OUTCOME_ALREADY_RUNNING = "ALREADY_RUNNING"
OUTCOME_STARTUP_FAILURE = "STARTUP_FAILURE"
OUTCOME_BLOCKED = "BLOCKED"
OUTCOME_CONFLICT = "CONFLICT"
OUTCOME_NOT_STARTED = "NOT_STARTED"

_RUNNING_OUTCOMES = frozenset({OUTCOME_READY, OUTCOME_ALREADY_RUNNING})
_STARTED_HERE = frozenset({OUTCOME_READY})

# Plan actions that mean "this service is not being started in this campaign".
_ACTION_OUTCOME: Mapping[PlanAction, str] = {
    PlanAction.ALREADY_RUNNING: OUTCOME_ALREADY_RUNNING,
    PlanAction.BLOCKED: OUTCOME_BLOCKED,
    PlanAction.CONFLICT: OUTCOME_CONFLICT,
    PlanAction.WAIT_PORT: OUTCOME_NOT_STARTED,
}


@dataclass
class Runtime:
    """Every seam apply touches the outside world through.

    One object rather than a dozen keyword arguments so a test constructs a
    whole fake world in a few lines, and so the list of things apply can
    actually do stays readable and short.
    """

    logs_dir: Path
    spawner: Spawner
    evidence_probe: Callable[[ServiceFact, dict[str, Any]], tuple[bool, str]]
    persistence: Callable[[], tuple[int, tuple[str, ...]]]
    # BL-050 AP-3 WO-3-B3. Required, not defaulted, and deliberately so: a
    # default would let a productive campaign skip the reconcile in silence,
    # and a startup that quietly does not converge its devices is exactly the
    # failure this step exists to prevent. Three constructions in the tree, so
    # the cost of "loud" is three lines.
    profile_reconcile: Callable[[], tuple[int, tuple[str, ...]]]
    environ: dict[str, str] = field(default_factory=lambda: os.environ)  # type: ignore[arg-type]
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    lock: CampaignLock | None = None
    evidence_timeout: float = DEFAULT_EVIDENCE_TIMEOUT
    poll_interval: float = DEFAULT_POLL_INTERVAL
    interpreter: str = ""
    run_id: str = ""
    # Phase announcements and timing. Default is silent and records marks
    # anyway, so every existing caller and every test stays quiet while the
    # campaign record still carries a timeline. The operator entry passes one
    # that also writes to the console.
    progress: Progress = field(default_factory=Progress)
    # Runs a fact's declared `launch.start_check` (resolved argv)
    # before spawn and answers (ok, last output line). None runs no check, so
    # a test world spawns exactly what it plans; `default_runtime` wires
    # `default_start_check`. Only facts that declare a check are affected.
    start_check: Callable[[tuple[str, ...]], tuple[bool, str]] | None = None

    def __post_init__(self) -> None:
        self.logs_dir = Path(self.logs_dir)
        if not self.run_id:
            self.run_id = "campaign:" + uuid.uuid4().hex
        if self.lock is None:
            self.lock = CampaignLock(
                self.logs_dir / LOCK_FILENAME, interpreter=self.interpreter
            )


# The profile-reconcile CLI's exit classes (R17), named here so `apply` reads
# as a decision rather than as arithmetic on magic numbers. Deliberately NOT
# imported from `os_organism.EC.profiles`: the campaign holds no profile code, and
# importing a constant would be the first crack in the boundary the whole
# out-of-process design exists to keep. Two integers, pinned by a test that
# reads them off the CLI module so the copy cannot drift in silence.
EXIT_RECONCILE_OK = 0
EXIT_RECONCILE_DEGRADED = 2


def _reconcile_document(lines: tuple[str, ...]) -> Any:
    """The reconcile's `--json` document: the JSON object that ends its stdout.

    Progress lines (`deploy profiles ...`, the echoed `+ scp ...` command) come
    before the document on the same stream, so the whole output is not JSON;
    the document is the first suffix that starts with a `{` line and parses.
    Raises ValueError when no suffix does.
    """
    for start, line in enumerate(lines):
        if line.lstrip().startswith("{"):
            try:
                return json.loads("\n".join(lines[start:]))
            except ValueError:
                continue
    raise ValueError("no JSON document in the reconcile output")


def _reconcile_summary(lines: tuple[str, ...]) -> str:
    """One line naming the aggregate, from the reconcile's `--json` document.

    Parsed leniently and never fatally (M4): the campaign's job here is to put
    a readable sentence in a boot report, and a JSON shape that moved is not
    worth failing a startup over when the exit code -- which is the actual
    contract -- already said what happened. A document that will not parse
    degrades to its own last line, which is still the most informative thing
    available.

    The aggregate's own name is stripped from the front of the message when it
    is there, because every caller already states the class it is reporting --
    `profile reconcile DEGRADED: DEGRADED: internal_2=...` says it twice and
    reads as two verdicts on one run.
    """
    if not lines:
        return ""
    try:
        payload = _reconcile_document(lines)
        status = str(payload.get("status") or "").strip()
        message = str(payload.get("message") or status or "").strip()
        if status and message.startswith(f"{status}: "):
            message = message[len(status) + 2:]
        return message
    except (ValueError, AttributeError):
        return lines[-1].strip()


def _reconcile_details(lines: tuple[str, ...]) -> tuple[str, ...]:
    """Per-client lines for the warning block, if the document parsed.

    Each is `<client> <STATUS>` plus the missing fields when the status is a
    provisioning one, because those name the exact operator action and are the
    reason an operator reads this block at all.
    """
    try:
        payload = _reconcile_document(lines)
        clients = payload["clients"]
    except (ValueError, KeyError, TypeError):
        return ()

    out: list[str] = []
    for client in clients:
        try:
            entry = f"{client['client_id']} {client['status']}"
            refusals = client.get("refusals") or ()
            if refusals:
                entry += ": " + "; ".join(str(item) for item in refusals)
            elif client.get("detail"):
                entry += f": {client['detail']}"
        except (KeyError, TypeError):
            continue
        out.append(entry)
    return tuple(out)


def apply(
    plan: StartPlan,
    runtime: Runtime,
    *,
    facts: Sequence[ServiceFact] | None = None,
) -> CampaignReport:
    """Execute ``plan``. Returns a terminal report; never raises, for anything.

    The boundary is the point: an operator entry that answers an unhandled
    exception with a raw traceback has produced no verdict, no classified
    cause and no report -- which is exactly what the AP-4 convergence run did.
    Whatever goes wrong below, this returns a `CampaignReport`.
    """
    try:
        return _apply(plan, runtime, facts=facts)
    except Exception as exc:  # noqa: BLE001 - the boundary is the whole point
        return internal_failure(exc, runtime=runtime)


def internal_failure(
    exc: BaseException,
    *,
    runtime: Runtime | None = None,
    stage: str = "campaign",
) -> CampaignReport:
    """Turn an unclassified exception into a classified terminal.

    Best-effort about everything it touches: the lock release and the traceback
    write are each allowed to fail without displacing the report, because this
    function runs precisely when the normal paths have already proven unsafe.
    """
    summary = f"{type(exc).__name__}: {exc}"
    lock_path = ""
    warnings: list[str] = []

    if runtime is not None and runtime.lock is not None:
        lock_path = str(runtime.lock.path)
        try:
            runtime.lock.release()
        except Exception:  # noqa: BLE001 - never displace the real failure
            warnings.append(f"the campaign lock at {lock_path} could not be released")

    # The full traceback belongs in the log, not on the operator's console.
    if runtime is not None:
        try:
            CaptureStore(runtime.logs_dir).note(
                "campaign", "internal failure:\n" + "".join(
                    traceback.format_exception(type(exc), exc, exc.__traceback__)
                ),
            )
        except Exception:  # noqa: BLE001 - diagnostics never fail a campaign
            pass

    return CampaignReport(
        verdict=CampaignVerdict.FAILED,
        cause=CampaignCause.INTERNAL,
        detail=(
            f"the {stage} failed with an unhandled error and was stopped: {summary}. "
            "Nothing further was started. The full traceback is in the bootstrap "
            "transition log; this is a defect, so please report it with that log."
        ),
        lock_detail=summary,
        lock_path=lock_path,
        warnings=tuple(warnings),
    )


def _apply(
    plan: StartPlan,
    runtime: Runtime,
    *,
    facts: Sequence[ServiceFact] | None = None,
) -> CampaignReport:
    """Execute ``plan``. Returns a terminal report; never raises for a verdict."""
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)
    capture = CaptureStore(runtime.logs_dir)
    warnings: list[str] = []
    by_identity = {fact.identity: fact for fact in slice_}

    # --- L1 (v1.4): a terminally-failed plan is answered BEFORE the lock -----
    # The lock exists to guard mutation, and a plan that already failed will
    # mutate nothing -- so taking it buys no safety and costs the truth. When
    # acquisition ran first, a lock problem reported FAILED(cause=CONFLICT) over
    # the top of the real PREFLIGHT_FAILED, and the operator was sent looking
    # for a rival campaign that did not exist (smoke, 2026-08-29).
    if plan.verdict is CampaignVerdict.FAILED:
        return _finish(
            capture,
            CampaignReport(
                verdict=CampaignVerdict.FAILED,
                cause=plan.cause,
                detail=plan.detail,
                transitions=tuple(
                    _from_plan(by_identity.get(item.identity), item)
                    for item in plan.services
                ),
                living=_living(plan, ()),
            ),
            runtime.progress,
        )

    assert runtime.lock is not None  # established in Runtime.__post_init__
    # RESTART (and any other caller that already holds the lifecycle guard)
    # composes apply under one mutation authority. A second acquire would see
    # our own live holder and refuse as BUSY; a release here would drop the
    # caller's remaining authority. Standalone START still acquires and
    # releases exactly as before.
    already_held = runtime.lock.held is not None
    if already_held:
        held = runtime.lock.held
        assert held is not None
        outcome = LockOutcome(
            True,
            str(runtime.lock.path),
            f"campaign lock already held by pid {held.pid} (run {held.run_id})",
            GuardReason.ACQUIRED,
            holder=held,
        )
    else:
        runtime.progress("acquiring the campaign lock")
        outcome = runtime.lock.acquire(
            runtime.run_id,
            verb="START",
            scope=tuple(item.identity for item in slice_),
        )
        if not outcome.acquired:
            # A live holder or an unverifiable lock. Refuse and change nothing:
            # no ENV write, no persistence run, no spawn, and above all no release
            # of a lock that is not ours.
            return _finish(
                capture,
                CampaignReport(
                    verdict=CampaignVerdict.FAILED,
                    cause=CampaignCause.CONFLICT,
                    detail=outcome.detail,
                    transitions=tuple(
                        _not_started(fact, "another campaign holds the lock")
                        for fact in slice_
                    ),
                    lock_detail=outcome.detail,
                    lock_path=outcome.path,
                ),
                runtime.progress,
            )
        if outcome.cleared_stale is not None:
            warnings.append(
                f"cleared a stale campaign lock from pid {outcome.cleared_stale.pid} "
                f"(run {outcome.cleared_stale.run_id})"
            )

    try:
        report = _run(plan, runtime, slice_, capture, warnings, outcome.detail, outcome.path)
    finally:
        # Release on EVERY terminal outcome (L1), including the ones reported
        # rather than raised — unless the caller still owns the guard.
        if not already_held:
            runtime.lock.release()
    return _finish(capture, report, runtime.progress)


def _run(
    plan: StartPlan,
    runtime: Runtime,
    slice_: tuple[ServiceFact, ...],
    capture: CaptureStore,
    warnings: list[str],
    lock_detail: str,
    lock_path: str,
) -> CampaignReport:
    by_identity = {fact.identity: fact for fact in slice_}
    context = dict(plan.preflight.context) if plan.preflight is not None else {}

    # A terminally-failed plan never reaches here: `_apply` answers it before
    # the lock is taken (L1, v1.4).

    # --- mutating DB preflight (F3) --------------------------------------
    runtime.progress("checking the databases")
    code, report_lines = runtime.persistence()
    if code != 0:
        detail = f"database preflight failed (exit {code}); nothing was spawned"
        if report_lines:
            detail += " | " + " | ".join(report_lines[-3:])
        return CampaignReport(
            verdict=CampaignVerdict.FAILED,
            cause=CampaignCause.PREFLIGHT_FAILED,
            detail=detail,
            transitions=tuple(
                _not_started(by_identity[item.identity], "database preflight failed")
                for item in plan.services
                if item.identity in by_identity
            ),
            living=_living(plan, ()),
            lock_detail=lock_detail,
            lock_path=lock_path,
            warnings=tuple(warnings),
        )

    # --- profile reconcile (D5, R17 way 1) --------------------------------
    #
    # After the databases are known good -- the reconcile reads the Registry,
    # so running it against an unmigrated one would report a fault that is
    # really the preflight's -- and before ENV export and any spawn, because a
    # service must not come up serving profiles the devices do not have.
    runtime.progress("reconciling device profiles")
    code, reconcile_lines = runtime.profile_reconcile()
    # R17 permits offline startup. An outstanding mutation can still change
    # the Device after spawn, even when the CLI aggregate is DEGRADED.
    uncertain = False
    if code == EXIT_RECONCILE_DEGRADED:
        try:
            document = _reconcile_document(reconcile_lines)
            uncertain = (document["status"] == "ACTIVATION_UNVERIFIED"
                         or any(c["status"] == "ACTIVATION_UNVERIFIED" for c in document["clients"]))
        except (ValueError, KeyError, TypeError):
            uncertain = True
    if code == EXIT_RECONCILE_DEGRADED and not uncertain:
        # Not fit to deploy, but nothing is broken and nothing is corrupt: a
        # device is offline, or a host has not been provisioned yet. Startup
        # continues and says so -- refusing to boot a MainHost because one
        # device is unreachable would be the opposite of resilient (R17).
        warnings.append(
            f"profile reconcile DEGRADED: {_reconcile_summary(reconcile_lines)}"
        )
        warnings.extend(f"  {line}" for line in _reconcile_details(reconcile_lines))
    elif code != 0:
        # Everything else is a startup-precondition failure: a release that
        # will not generate, a malformed binding file, or -1 for a reconcile
        # that could not be run at all. A timeout is FAILED rather than
        # degraded on purpose -- an unbounded step that never answered is not
        # evidence that the devices are merely stale.
        detail = f"profile reconcile failed (exit {code}); nothing was spawned"
        summary = _reconcile_summary(reconcile_lines)
        if summary:
            detail += f" | {summary}"
        return CampaignReport(
            verdict=CampaignVerdict.FAILED,
            cause=CampaignCause.PROFILE_RECONCILE_FAILED,
            detail=detail,
            transitions=tuple(
                _not_started(by_identity[item.identity], "profile reconcile failed")
                for item in plan.services
                if item.identity in by_identity
            ),
            living=_living(plan, ()),
            lock_detail=lock_detail,
            lock_path=lock_path,
            warnings=tuple(warnings),
        )

    # --- ENV export (L3 map only) ----------------------------------------
    exported = export_env(plan.env_map, runtime.environ)

    # --- declared start checks -------------------------------
    # A cause knowable before start -- for the Observer: no instance entry, no
    # binary, a refused build receipt -- skips that service here, named,
    # instead of costing a pane and a full evidence wait. Only facts that
    # declare `launch.start_check` are asked; everything else is untouched.
    to_start = [item for item in plan.services if item.action is PlanAction.START]
    refused = _run_start_checks(to_start, by_identity, context, runtime, capture)
    to_start = [item for item in to_start if item.identity not in refused]

    # --- spawns -----------------------------------------------------------
    runtime.progress(
        f"starting {len(to_start)} service(s)" if to_start
        else "nothing to start; every service is already accounted for"
    )
    launches: list[ServiceLaunch] = []
    blocked_by_capture: dict[str, str] = {}
    for item in to_start:
        fact = by_identity[item.identity]
        try:
            log_path = capture.begin(fact.identity)
        except OSError as exc:
            # The log is held by someone else -- on Windows, by a live child of
            # a previous campaign. Truncating it is impossible AND wrong, so
            # this is a classified refusal to start rather than a crash. Reached
            # only if a service was planned START while already running, which
            # the port classifier is supposed to prevent; keeping it survivable
            # is what stops the next classifier bug from ending in a traceback.
            blocked_by_capture[fact.identity] = (
                f"cannot claim the transition log ({type(exc).__name__}: {exc}); "
                "it is held by a live process, so this service was not started"
            )
            continue
        try:
            argv = launch_argv(fact, context, runtime.interpreter)
            cwd = _cwd_for(fact, context)
        except (KeyError, ValueError) as exc:
            capture.note(fact.identity, f"launch facts do not resolve: {exc}")
            continue
        capture.note(fact.identity, f"argv: {' '.join(argv)}")
        launches.append(
            ServiceLaunch(
                identity=fact.identity,
                display_name=fact.display_name or fact.identity,
                argv=argv,
                cwd=cwd,
                env=child_env(fact, exported, runtime.logs_dir),
                log_path=str(log_path),
                port=item.port,
                pane_group=fact.pane_group.value,
                pane_rank=list(PaneGroup).index(fact.pane_group),
            )
        )

    spawned: dict[str, SpawnResult] = {}
    if launches:
        for result in runtime.spawner.spawn(launches):
            spawned[result.identity] = result
            capture.note(result.identity, f"spawn: {result.detail}")

    # --- bounded startup-evidence waits ----------------------------------
    satisfied: dict[str, bool] = {
        item.identity: True
        for item in plan.services
        if item.action is PlanAction.ALREADY_RUNNING
    }
    evidence_detail: dict[str, str] = {}
    if to_start:
        runtime.progress(
            f"waiting for startup evidence (up to {runtime.evidence_timeout:.0f}s each)"
        )
    launch_by_identity = {item.identity: item for item in launches}

    for item in to_start:
        fact = by_identity[item.identity]
        spawn_result = spawned.get(fact.identity)
        if fact.identity in blocked_by_capture:
            satisfied[fact.identity] = False
            evidence_detail[fact.identity] = blocked_by_capture[fact.identity]
            continue
        if fact.identity not in launch_by_identity:
            satisfied[fact.identity] = False
            evidence_detail[fact.identity] = "launch facts did not resolve; not spawned"
            continue
        if spawn_result is None or not spawn_result.started:
            satisfied[fact.identity] = False
            evidence_detail[fact.identity] = (
                spawn_result.detail if spawn_result else "spawn produced no result"
            )
            continue

        blockers = [
            name
            for name in fact.startup_evidence.evidence_requires
            if not satisfied.get(name, False)
        ]
        if blockers:
            # evidence_requires is a data relation, not a branch: proxied
            # evidence is only meaningful once what it travels through answers.
            satisfied[fact.identity] = False
            evidence_detail[fact.identity] = (
                "startup evidence not evaluable; prerequisite(s) unavailable: "
                + ", ".join(sorted(blockers))
            )
            capture.note(fact.identity, evidence_detail[fact.identity])
            continue

        ok, detail = _await_evidence(fact, context, runtime)
        if not ok:
            detail = _explain_missing_pane(capture, fact, detail)
            if fact.launch.start_check:
                # The declared command reports its refusals as lines (the
                # Observer's "another live Observer holds it", say); naming
                # the last one is what makes the failure readable from the
                # operator report, which carries no log tail.
                last = _last_service_line(capture, fact)
                if last:
                    detail += f"; last output: {last}"
        satisfied[fact.identity] = ok
        evidence_detail[fact.identity] = detail
        capture.note(fact.identity, f"evidence: {detail}")

    # --- outcomes ---------------------------------------------------------
    transitions: list[TransitionRecord] = []
    for item in plan.services:
        fact = by_identity.get(item.identity)
        if fact is None:
            continue
        if item.action is not PlanAction.START:
            transitions.append(_from_plan(fact, item))
            continue
        if fact.identity in refused:
            transitions.append(
                TransitionRecord(
                    identity=fact.identity,
                    display_name=fact.display_name or fact.identity,
                    outcome=OUTCOME_BLOCKED,
                    detail=refused[fact.identity],
                    cause=BlockReason.START_CHECK_REFUSED.value,
                    port=item.port,
                    log_path=str(capture.log_path(fact.identity)),
                )
            )
            continue
        ok = satisfied.get(fact.identity, False)
        spawn_result = spawned.get(fact.identity)
        transitions.append(
            TransitionRecord(
                identity=fact.identity,
                display_name=fact.display_name or fact.identity,
                outcome=OUTCOME_READY if ok else OUTCOME_STARTUP_FAILURE,
                detail=evidence_detail.get(fact.identity, ""),
                argv=launch_by_identity[fact.identity].argv
                if fact.identity in launch_by_identity
                else (),
                cause="" if ok else OUTCOME_STARTUP_FAILURE,
                exit_code=spawn_result.exit_code if spawn_result else None,
                port=item.port,
                log_path=str(capture.log_path(fact.identity)),
                output_tail=() if ok else capture.tail(fact.identity),
            )
        )

    verdict, cause, detail = campaign_outcome(transitions)
    return CampaignReport(
        verdict=verdict,
        cause=cause,
        detail=detail,
        transitions=tuple(transitions),
        living=living_from(transitions, _RUNNING_OUTCOMES, _STARTED_HERE),
        lock_detail=lock_detail,
        lock_path=lock_path,
        warnings=tuple(warnings),
    )


def campaign_outcome(
    transitions: Sequence[TransitionRecord],
    facts: Sequence[ServiceFact] | None = None,
) -> tuple[CampaignVerdict, CampaignCause, str]:
    """Aggregate per-service outcomes into the campaign terminal (amended L4).

    Terminals are exactly READY | DEGRADED_USABLE | FAILED(cause). Requiredness
    comes from the facts slice, so this stays free of service names.
    """
    required_ids = {
        fact.identity
        for fact in (SERVICE_FACTS if facts is None else facts)
        if fact.bootstrap_required
    }
    required = [item for item in transitions if item.identity in required_ids]
    optional = [item for item in transitions if item.identity not in required_ids]

    conflicted = [item.identity for item in required if item.outcome == OUTCOME_CONFLICT]
    if conflicted:
        return (
            CampaignVerdict.FAILED,
            CampaignCause.CONFLICT,
            f"required service(s) in conflict: {', '.join(conflicted)}",
        )

    failed = [item.identity for item in required if item.outcome == OUTCOME_STARTUP_FAILURE]
    if failed:
        return (
            CampaignVerdict.FAILED,
            CampaignCause.STARTUP_FAILURE,
            f"required service(s) did not reach startup evidence: {', '.join(failed)}",
        )

    blocked = [
        item.identity
        for item in required
        if item.outcome in (OUTCOME_BLOCKED, OUTCOME_NOT_STARTED)
    ]
    if blocked:
        return (
            CampaignVerdict.FAILED,
            CampaignCause.BLOCKED,
            f"required service(s) blocked: {', '.join(blocked)}",
        )

    degraded = [item.identity for item in optional if item.outcome not in _RUNNING_OUTCOMES]
    if degraded:
        return (
            CampaignVerdict.DEGRADED_USABLE,
            CampaignCause.NONE,
            (
                "all required services are up; non-required service(s) "
                f"unavailable: {', '.join(degraded)}"
            ),
        )

    return (
        CampaignVerdict.READY,
        CampaignCause.NONE,
        "all managed services are up with satisfied startup evidence",
    )


def export_env(env_map: Mapping[str, str], environ: dict[str, str]) -> dict[str, str]:
    """Write the plan's L3 map into ``environ``. Invents nothing.

    Returns what it wrote, so the same values can be handed to the pane scripts
    rather than re-derived -- a second derivation is how the launcher ended up
    with two ENV authorities.
    """
    exported: dict[str, str] = {}
    for key in sorted(env_map):
        value = str(env_map[key])
        environ[key] = value
        exported[key] = value
    return exported


def child_env(fact: ServiceFact, exported: Mapping[str, str], logs_dir: Path | str) -> dict[str, str]:
    """The ENV one service's child process gets: the export, plus its own state.

    Each key the fact declares in ``child_state_env`` points at
    ``<logs_dir>/<identity>`` -- on this launch only. Nothing is written into
    the bootstrap's own environment, so no other child inherits it (BL-162
    AP-3: a release root is sealed, and the operator profile is not a state
    root either).
    """
    env = dict(exported)
    if fact.child_state_env:
        state = str(Path(logs_dir).resolve() / fact.identity)
        for key in fact.child_state_env:
            env[key] = state
    return env


# The prefix `CaptureStore.note` stamps on every bootstrap-authored line. Named
# here so "did the SERVICE write anything" stays a real question.
_BOOTSTRAP_LINE = "[bootstrap]"


def _service_authored(line: str) -> bool:
    """Neither a bootstrap note nor the pane's own marker (`spawn.PANE_MARKER`)."""
    return not line.startswith(_BOOTSTRAP_LINE) and not line.startswith(PANE_MARKER)


def _explain_missing_pane(capture: CaptureStore, fact: ServiceFact, detail: str) -> str:
    """Say whether the pane ran when a service wrote nothing at all.

    "pane started" is a dispatch claim, not a truth: the seam reports what
    `wt.exe` was asked to do, and `wt.exe` returns as soon as it has accepted
    the request -- also for a split it then drops.

    The signal is the transition log. The campaign notes its own
    `[bootstrap] …` lines there, and the pane script writes one
    `spawn.PANE_MARKER` line before it starts the service. Neither is service
    output. So, after the ordinary evidence wait:

    * service-authored output -> an ordinary startup failure, left to say so;
    * the pane marker and nothing else -> the pane ran, the service wrote
      nothing before the wait ended;
    * no marker -> the pane never ran its script, which names the possible
      reasons (a pane the terminal did not create, an alias-resolved shell).
    """
    tail = capture.tail(fact.identity)
    if any(_service_authored(line) for line in tail):
        return detail
    if any(line.startswith(PANE_MARKER) for line in tail):
        return (
            f"{detail} — the pane ran (its marker is in the transition log), but "
            "the service wrote nothing before the wait ended."
        )
    return (
        f"{detail} — the service wrote nothing to its transition log, and the "
        "pane never ran its script: its pane marker is missing too, so the "
        "service itself was never reached. "
        "Possible reasons: Windows Terminal did not create the pane (it drops "
        "a pane it cannot fit and still reports success), or the pane shell or "
        "terminal resolved to an App Execution Alias, whose activation is "
        "refused from an Explorer or Run-box parent while it succeeds from a "
        "console."
    )


def _last_service_line(capture: CaptureStore, fact: ServiceFact) -> str:
    """The last line the service itself wrote to its transition log, or ``""``."""
    lines = [
        line.strip()
        for line in capture.tail(fact.identity)
        if line.strip() and _service_authored(line)
    ]
    return lines[-1] if lines else ""


def _run_start_checks(
    to_start: Sequence[Any],
    by_identity: Mapping[str, ServiceFact],
    context: Mapping[str, Any],
    runtime: Runtime,
    capture: CaptureStore,
) -> dict[str, str]:
    """Run each planned service's declared start check; return the refusals.

    Identity -> the named reason. A check that does not resolve, cannot run
    or exits non-zero is a refusal: an unproven start condition never earns a
    pane. The reason also lands in the service's transition log.
    """
    refused: dict[str, str] = {}
    if runtime.start_check is None:
        return refused
    for item in to_start:
        fact = by_identity[item.identity]
        if not fact.launch.start_check:
            continue
        name = fact.display_name or fact.identity
        try:
            argv = tuple(
                resolve_placeholders(part, dict(context)) for part in fact.launch.start_check
            )
        except (KeyError, ValueError) as exc:
            ok, detail = False, f"the start check does not resolve: {exc}"
        else:
            runtime.progress(f"checking {name} before its start")
            try:
                ok, detail = runtime.start_check(argv)
            except Exception as exc:  # noqa: BLE001 - a check fault is a refusal
                ok, detail = False, f"the start check failed: {type(exc).__name__}: {exc}"
        if ok:
            continue
        refused[fact.identity] = f"not started: its start check refused: {detail}"
        try:
            capture.begin(fact.identity)
            capture.note(fact.identity, refused[fact.identity])
        except OSError:
            pass  # diagnostics only; the report already carries the reason
    return refused


def _await_evidence(
    fact: ServiceFact, context: Mapping[str, Any], runtime: Runtime
) -> tuple[bool, str]:
    """Poll one service's declared startup evidence until it answers or time is up."""
    deadline = runtime.clock() + runtime.evidence_timeout
    attempts = 0
    detail = "no probe result"
    while True:
        attempts += 1
        try:
            ok, detail = runtime.evidence_probe(fact, dict(context))
        except Exception as exc:  # noqa: BLE001 - a probe fault is a failed wait
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        if ok:
            return True, f"satisfied after {attempts} attempt(s): {detail}"
        if runtime.clock() >= deadline:
            return False, (
                f"not satisfied within {runtime.evidence_timeout:g}s "
                f"({attempts} attempt(s)); last: {detail}"
            )
        runtime.sleep(runtime.poll_interval)


def _cwd_for(fact: ServiceFact, context: Mapping[str, Any]) -> str:
    """Resolve a service's working directory from its declared anchor."""
    if fact.cwd is CwdAnchor.REPO_ROOT:
        root = context.get("_repo_root")
        if not root:
            raise KeyError("_repo_root")
        return str(root)
    target = resolve_placeholders(fact.launch.target, dict(context))
    return str(Path(target).parent)


def _from_plan(fact: ServiceFact | None, item) -> TransitionRecord:
    """A service the campaign did not start: the plan already explained why."""
    outcome = _ACTION_OUTCOME.get(item.action, OUTCOME_NOT_STARTED)
    return TransitionRecord(
        identity=item.identity,
        display_name=(fact.display_name if fact else "") or item.identity,
        outcome=outcome,
        detail=item.detail,
        cause="" if outcome == OUTCOME_ALREADY_RUNNING else item.reason.value,
        port=item.port,
    )


def _not_started(fact: ServiceFact, reason: str) -> TransitionRecord:
    return TransitionRecord(
        identity=fact.identity,
        display_name=fact.display_name or fact.identity,
        outcome=OUTCOME_NOT_STARTED,
        detail=reason,
        cause=OUTCOME_BLOCKED,
    )


def _living(plan: StartPlan, transitions: Sequence[TransitionRecord]):
    if transitions:
        return living_from(transitions, _RUNNING_OUTCOMES, _STARTED_HERE)
    return living_from(
        tuple(
            TransitionRecord(
                identity=item.identity,
                display_name=item.identity,
                outcome=OUTCOME_ALREADY_RUNNING,
                detail=item.detail,
                port=item.port,
            )
            for item in plan.services
            if item.action is PlanAction.ALREADY_RUNNING
        ),
        _RUNNING_OUTCOMES,
        _STARTED_HERE,
    )


def _finish(
    capture: CaptureStore,
    report: CampaignReport,
    progress: Progress | None = None,
) -> CampaignReport:
    """Persist the campaign record and hand back the report with its path."""
    if progress is not None and progress.marks:
        report = replace(report, phases=tuple(progress.marks))
        for mark in progress.marks:
            capture.note("campaign", f"phase {mark.elapsed:8.3f}s {mark.at} {mark.name}")
    path = capture.write_campaign(report.to_dict())
    if path is None:
        return report
    return CampaignReport(
        verdict=report.verdict,
        cause=report.cause,
        detail=report.detail,
        transitions=report.transitions,
        living=report.living,
        lock_detail=report.lock_detail,
        lock_path=report.lock_path,
        campaign_path=str(path),
        warnings=report.warnings,
        phases=report.phases,
    )


# ---------------------------------------------------------------------------
# Productive seam builders
# ---------------------------------------------------------------------------


def default_persistence(
    interpreter: str, *, timeout: float = 300.0, release: bool = False
):
    """The mutating DB preflight (F3).

    `release` reaches persistence as argv (no import edge, no ENV): there a
    planned restore stops the boot instead of running unattended.
    """
    argv = [interpreter, "-m", "os_organism.persistence", "preflight"]
    if release:
        argv.append("--release")

    def run() -> tuple[int, tuple[str, ...]]:
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                argv,
                cwd=_code_root(),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return -1, (f"{type(exc).__name__}: {exc}",)
        lines = tuple(
            line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
        )
        return completed.returncode, lines

    return run


def default_profile_reconcile(interpreter: str, *, timeout: float = 600.0):
    """The out-of-process profile reconcile (D5, R17 way 1).

    A subprocess and not an import, which is the whole point of the design: the
    campaign must hold no `RegistryStore`, no binding and no deploy code, and a
    process boundary is the only way to guarantee that rather than merely
    intend it. `tests/test_campaign_reconcile.py` asserts the guarantee against
    the import graph.

    Same shape as `default_persistence` beside it -- fixed argv, captured
    output, no window, exceptions folded into `(-1, ...)` -- so the two steps
    behave identically for the caller and neither can raise into `apply`.

    `--json` because the campaign reads the aggregate line out of it; the CLI
    prints a human table without it, and a boot log is not where that belongs.

    600 s: the reconcile generates a release and then walks its clients
    sequentially, each bounded by `RemoteBudget` at 60 s transfer + 180 s
    activate. One Agent is the current scope (R18), so ~240 s of remote work
    plus generation; 600 leaves room for a second client without letting a
    genuinely hung run hold the boot open indefinitely. A timeout is reported
    as `-1` and is FAILED, not degraded -- see `apply`.
    """

    def run() -> tuple[int, tuple[str, ...]]:
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [interpreter, "-m", "os_organism.EC.profiles", "reconcile", "--all", "--json"],
                cwd=_code_root(),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return -1, (f"{type(exc).__name__}: {exc}",)
        lines = tuple(
            line for line in (completed.stdout + completed.stderr).splitlines() if line.strip()
        )
        return completed.returncode, lines

    return run


def default_start_check(*, shell: str | None = None, timeout: float = 60.0):
    """The productive `launch.start_check` runner.

    `pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File <argv...>`:
    the declared argv starts with a PowerShell script, run by the same
    PowerShell 7 the panes use (`resolve_shell`, never Windows PowerShell).
    Captured, windowless, bounded. Answers (exit 0, last non-empty output line);
    a shell that cannot be found or run, or a timeout, is a refusal with its
    reason, never an exception into `apply`.
    """

    def run(argv: tuple[str, ...]) -> tuple[bool, str]:
        try:
            command = [
                resolve_shell(shell), "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "Bypass", "-File", *argv,
            ]
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                command,
                cwd=_code_root(),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                creationflags=NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            return False, f"no answer within {timeout:g}s"
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"could not run: {type(exc).__name__}: {exc}"
        lines = [
            line.strip()
            for line in (completed.stdout + completed.stderr).splitlines()
            if line.strip()
        ]
        last = lines[-1] if lines else f"exit {completed.returncode}, no output"
        return completed.returncode == 0, last

    return run


# The R-3 probe protocol, spelled as `os_organism.persistence release-identity`
# prints it (pinned equal to `probes` by test_spawn).
RELEASE_MANIFEST_NAME = "release.json"
RELEASE_OK_MARKER = "release | OK |"


def _code_root() -> Path:
    """The directory holding the `os_organism` package this module runs from.

    Also the cwd of every `python -m` child: `-m` puts the cwd first on
    sys.path, so the operator's cwd would otherwise shadow this code.
    """
    return Path(__file__).resolve().parents[3]


def instance_label_from(manifest_present: bool, identity_lines: Sequence[str], root_name: str) -> str:
    """The pane-title label (F162-29): `PROD`, `REHEARSAL` or `DEV <root folder>`.

    Production is persistence's verdict (`production=True` on the OK line, i.e.
    `is_production_root()`), read before the rehearsal flag so the order cannot
    mislabel; anything unproven -- no manifest, no OK line, a failed probe --
    is DEV, which claims nothing. A display label only: it grants nothing.
    """
    dev = f"DEV {root_name}"
    if not manifest_present:
        return dev
    for line in identity_lines:
        if not line.startswith(RELEASE_OK_MARKER):
            continue
        fields = dict(
            part.strip().split("=", 1)
            for part in line[len(RELEASE_OK_MARKER):].split("|")
            if "=" in part
        )
        if fields.get("production") == "True":
            return "PROD"
        if fields.get("rehearsal") == "True":
            return "REHEARSAL"
    return dev


def default_instance_label(
    interpreter: str, *, root: Path | None = None, timeout: float = 60.0
) -> Callable[[], str]:
    """The productive label seam: filesystem first, one subprocess on a release root.

    A dev checkout (no `release.json` beside the code) never starts a process.
    A release root asks `os_organism.persistence release-identity` -- the same
    process boundary as `default_persistence` beside it -- because the
    production verdict needs the state root, which only persistence resolves.
    `root` is a test seam.
    """
    base = _code_root() if root is None else Path(root)

    def resolve() -> str:
        if not (base / RELEASE_MANIFEST_NAME).exists():
            return instance_label_from(False, (), base.name)
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                [interpreter, "-m", "os_organism.persistence", "release-identity"],
                cwd=_code_root(),
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                creationflags=NO_WINDOW,
            )
        except (OSError, subprocess.SubprocessError):
            return instance_label_from(True, (), base.name)
        lines = (completed.stdout or "").splitlines() if completed.returncode == 0 else []
        return instance_label_from(True, lines, base.name)

    return resolve


def default_runtime(
    *,
    logs_dir: Path | str,
    interpreter: str,
    evidence_probe: Callable[[ServiceFact, dict[str, Any]], tuple[bool, str]],
    spawner: Spawner | None = None,
    release: bool = False,
) -> Runtime:
    """Wire the productive seams: WT panes, real DB preflight, real clock.

    The pane window is bound to the logs root, which is already per instance
    (production `<data_dir>\\log`, a rehearsal its own state root, a lane its
    `<bundle>\\var\\log`) and survives a release switch (F162-29).
    """
    logs = Path(logs_dir)
    return Runtime(
        logs_dir=logs,
        spawner=spawner
        or WindowsTerminalSpawner(
            logs / "bootstrap" / "panes",
            instance_root=logs,
            instance_label=default_instance_label(interpreter),
        ),
        evidence_probe=evidence_probe,
        persistence=default_persistence(interpreter, release=release),
        profile_reconcile=default_profile_reconcile(interpreter),
        interpreter=interpreter,
        start_check=default_start_check(),
    )


__all__ = [
    "DEFAULT_EVIDENCE_TIMEOUT",
    "DEFAULT_POLL_INTERVAL",
    "OUTCOME_ALREADY_RUNNING",
    "OUTCOME_BLOCKED",
    "OUTCOME_CONFLICT",
    "OUTCOME_NOT_STARTED",
    "OUTCOME_READY",
    "OUTCOME_STARTUP_FAILURE",
    "Runtime",
    "apply",
    "internal_failure",
    "campaign_outcome",
    "default_instance_label",
    "default_persistence",
    "default_runtime",
    "instance_label_from",
    "child_env",
    "export_env",
]
