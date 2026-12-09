"""`python -m os_organism.EC.bootstrap` — the operator entry.

This module is the **impure edge and nothing more**. Lifecycle verbs invoke
`MainHostOperations`; this file parses argv, prints the operation report, and
returns `OperationResult.exit_code`. It does not reimplement observation, STOP,
RESTART, guard, scope or exit classification.

Dispatch is hand-written rather than `argparse`, which would add `-h` and its
own usage conventions. There is no `--force`.

`lane-provision` is not a lifecycle verb: it is dispatched before the verb
parser and forwarded verbatim to `python -m os_organism.persistence lane-provision`
as a subprocess (no import edge on persistence). The child's streams are the
operator's, its exit code is returned unchanged, and no start, status or stop
step runs. The command and its rules are persistence's (persistence FACT_SHEET).

**Exit codes** come from `OperationResult.exit_code` (D7). `2` stays on this
side for usage/entry failure, matching `bin/os.cmd` AC6(a).

After a successful START (SUCCESS or DEGRADED), this module opens the
Workbench UI in the default browser even when nothing was newly started.
Config owns the address and whether it happens; a browser that will not open
is a warning on stderr, never a failed operation. STATUS, STOP and RESTART
do not open the UI.
"""

from __future__ import annotations

import functools
import inspect
import os
import subprocess
import sys
import tempfile
import webbrowser
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TextIO

from os_organism.config.models import RuntimeConfig
from os_organism.EC.mainhost_lifecycle.operations import (
    ExitClass,
    LifecycleVerb,
    MainHostOperations,
    OperationResult,
)
from os_organism.EC.mainhost_lifecycle.report import render_operation

from . import probes
from .campaign import apply, default_runtime, internal_failure
from .capture import Progress
from .facts import SERVICE_FACTS, WORKBENCH_UI, ServiceFact, resolve_placeholders
from .lock import CampaignLock
from .observations import CampaignObservations, EvidenceObservation
from .planning import CampaignVerdict, plan
from .ports import expected_port
from .preflight import run_preflight
from .report import CampaignReport, render

# --- the ruled contract (F1) ------------------------------------------------

EXIT_READY = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_DEGRADED_USABLE = 3

# `--help` returns SUCCESS and a misuse returns USAGE. Lifecycle terminals
# belong to OperationResult.exit_code; this module consumes that code.

_VERBS = ("start", "status", "stop", "restart")
_RELEASE_VERBS = ("start", "restart")

USAGE = """Gepetto Workbench lifecycle

usage:
  gepetto start [--service <id>] [--release]     start the requested MainHost scope
  gepetto status [--service <id>]                observe the requested MainHost scope
  gepetto stop [--service <id>]                  stop the requested MainHost scope
  gepetto restart [--service <id>] [--release]   verified stop then start
  gepetto --help                                 show this message
  gepetto lane-provision <args>                  build this dev lane's state (forwarded to
                                                 the persistence CLI; its exit code)

Default scope is the six managed services: the five Workbench services and,
as the sixth and optional one, the Epoptis Observer. Unknown identities and
invalid arguments exit 2. There is no --force. --release never restores a
database unattended: a planned restore stops the start and names the
recover command.

exit codes:
  0  SUCCESS           START/RESTART READY; STOP all STOPPED; STATUS all READY or STOPPED
  3  DEGRADED          START/RESTART DEGRADED_USABLE; STOP/RESTART only the Observer
                       not stopped (ISOLATED_NOT_STOPPED); STATUS BLOCKED without
                       CONFLICT/UNKNOWN
  1  FAILED            refused or failed lifecycle outcome; STATUS CONFLICT/UNKNOWN
  2  USAGE             the entry could not be used

A failed START leaves whatever it already started running. Use gepetto stop
to stop MainHost services. HelperHost Heavy lifecycle is a separate scope."""


# --- the impure edge --------------------------------------------------------


def observe(
    context: Mapping[str, Any],
    facts: Sequence[ServiceFact] | None = None,
) -> CampaignObservations:
    """Collect everything `plan()` is allowed to know about this machine.

    Read-only by construction: port observation is a table read, the usability
    proof binds and closes without accepting, and startup evidence is the
    service's own declared read-only signal.
    """
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)
    resolution = dict(context)
    ports = sorted({expected_port(fact, resolution) for fact in slice_})
    observed = probes.observe_ports(ports)

    # A proof is worth taking for exactly one shape: TIME_WAIT sockets and no
    # listener. Anything else is already decidable, and binding a port we do not
    # need to bind would be a side effect for nothing.
    candidates = [
        port for port, observation in observed.items()
        if not observation.listeners and observation.time_wait > 0
    ]

    # Evidence decides exactly one case: OWNED_BY_EXPECTED, which the classifier
    # can only reach for a port that HAS a listener. Asking a port with no
    # listener produces an answer the planner never reads -- and pays a full
    # 2s connect timeout for it. Five of those in series was the 10.06s
    # `observing ports` phase on a fresh start, against 0.68s converged.
    listening = {port for port, observation in observed.items() if observation.listeners}
    to_probe = [
        fact for fact in slice_ if expected_port(fact, resolution) in listening
    ]

    # Whatever survives the two filters runs concurrently: each item is an
    # independent bounded wait on a different port, so the phase costs one
    # timeout rather than the sum of them. Read-only either way -- concurrency
    # changes when these answers arrive, never what they say.
    proofs: dict[int, Any] = {}
    evidence: dict[str, EvidenceObservation] = {}
    workers = len(candidates) + len(to_probe)
    if workers:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            proof_futures = {
                port: pool.submit(probes.prove_port_usable, port) for port in candidates
            }
            evidence_futures = {
                fact.identity: pool.submit(probes.probe_startup_evidence, fact, resolution)
                for fact in to_probe
            }
            proofs = {port: future.result() for port, future in proof_futures.items()}
            for identity, future in evidence_futures.items():
                satisfied, detail = future.result()
                evidence[identity] = EvidenceObservation(
                    service=identity, satisfied=satisfied, detail=detail
                )

    return CampaignObservations(ports=observed, port_proofs=proofs, evidence=evidence)


def run_campaign(
    progress: Progress | None = None,
    *,
    facts: Sequence[ServiceFact] | None = None,
    lock: CampaignLock | None = None,
    release: bool = False,
) -> CampaignReport:
    """One complete campaign against the real machine. Returns; never exits.

    `facts` selects the planned/applied slice (inventory order). `lock` is the
    already-held lifecycle guard when START is composed under RESTART; omitted
    standalone START still acquires and releases inside apply(). `release`
    runs the mutating DB preflight in release mode.
    """
    progress = Progress() if progress is None else progress
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)

    progress("reading configuration")
    config, config_error = probes.load_config_safely()
    if config is None:
        # Same stop as before (preflight fails on the config error); this only
        # tells the operator where its record lands, since it is not var/log.
        progress(
            f"configuration did not load -- campaign log and lock go to {crash_log_dir()}"
        )
    environment = probes.observe_environment(config)

    # The slow one: preflight runs the persistence dry-run as a subprocess, and
    # before M3 this stretch produced no output at all.
    progress("running preflight checks")
    preflight = run_preflight(
        environment=environment,
        config=config,
        config_error=config_error,
        persistence=probes.collect_persistence_dry_run(),
        spark_warning=probes.spark_warning(),
    )

    # A failed preflight hands back no resolution context, so there is nothing
    # to observe against and nothing to observe for: plan() is total and turns
    # that into a classified terminal on its own.
    if preflight.context:
        progress("observing ports and current service state")
        observations = observe(preflight.context, slice_)
    else:
        observations = CampaignObservations()

    start = plan(preflight=preflight, observations=observations, facts=slice_)
    runtime = default_runtime(
        logs_dir=_logs_dir(config, environment.bundle_root),
        interpreter=environment.interpreter_path or sys.executable,
        evidence_probe=probes.probe_startup_evidence,
        release=release,
    )
    # The same recorder carries on through apply, so the campaign record holds
    # one timeline rather than two halves that cannot be compared.
    runtime.progress = progress
    if lock is not None:
        runtime.lock = lock
    return apply(start, runtime, facts=slice_)


def crash_log_dir() -> Path:
    """Where a campaign whose config failed to load writes its log and lock.

    ``%LOCALAPPDATA%\\os_organism\\log`` -- per-user and always writable, and never
    inside the checkout (BL-162 GM-3): a release root is sealed, and a failed
    start must not be the one thing that still writes into it. Off Windows
    (no ``LOCALAPPDATA``) the system temp dir stands in. Absolute either way.
    """
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path(tempfile.gettempdir())
    return (base / "Gepetto" / "log").resolve()


def _logs_dir(config: RuntimeConfig | None, bundle_root: str) -> Path:
    """Where the campaign writes its transition log, lock and pane capture.

    Config owns the answer (``paths.logs_dir``: the instance's explicit value,
    else ``<data_dir>/log`` once the instance relocates its data, else the
    in-bundle ``var/log``). Without a config there is no answer to own, so the
    campaign that is already going to fail preflight records why under
    ``crash_log_dir()``. ``bundle_root`` is no longer consulted: the checkout
    is never the fallback.

    **Always absolute.** A relative answer here becomes a lock path under
    whatever directory the operator happened to be in -- and the operator is
    routinely in `C:\\Windows\\System32`, because a wrapper invoked from a
    shortcut or a foreign shell does not change directory. That produced the
    AP-4 smoke failure: an unwritable `.\\var\\log`, reported as a lock
    conflict. `resolve()` is what makes the answer independent of the CWD.
    """
    if config:
        return config.paths.logs_dir.resolve()
    return crash_log_dir()


# --- browser parity (IST 2.2) ----------------------------------------------

# Terminals after which the operator wants a Workbench in front of them.
# DEGRADED is included because it is a success: the required set is up,
# the UI works, and one optional service is missing.
_UI_CAMPAIGN = frozenset({CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE})
_UI_OPERATION = frozenset({ExitClass.SUCCESS, ExitClass.DEGRADED})


def _should_open_ui(result: CampaignReport | OperationResult) -> bool:
    """Whether START should put a Workbench in front of the operator.

    A successful START (SUCCESS/DEGRADED, or READY/DEGRADED_USABLE on the
    campaign seam) opens the UI even when every process was already running:
    the operator asked to start, Workbench-root evidence succeeded, and they
    need the window. Failed START does not. STATUS, STOP and RESTART do not.
    """
    if isinstance(result, OperationResult):
        if result.verb is not LifecycleVerb.START:
            return False
        return result.exit_class in _UI_OPERATION
    return result.verdict in _UI_CAMPAIGN


def workbench_url(config: RuntimeConfig | None) -> str:
    """The Workbench UI address, derived from config. Empty if underivable."""
    if not config:
        return ""
    try:
        return resolve_placeholders(WORKBENCH_UI, config.as_context())
    except (KeyError, ValueError):
        return ""


def open_workbench_ui() -> str:
    """Open the Workbench UI in the default browser.

    Returns a warning to show the operator, or `""` when there is nothing to
    say. Never raises: the campaign has already succeeded by the time this runs,
    and a browser that will not open is an inconvenience, not a failed start
    (M2). `webbrowser` rather than `os.startfile` because it carries its own
    platform handling and answers with a bool instead of an exception.

    Config decides whether it happens at all -- `ui.open_browser` is the legacy
    `-NoBrowser` switch, and it stays the operator's setting, not ours.
    """
    config, _ = probes.load_config_safely()
    if config is not None and config.ui.open_browser is False:
        return ""

    url = workbench_url(config)
    if not url:
        return "could not derive the Workbench UI address from config; not opening a browser"
    try:
        if not webbrowser.open(url):
            return f"could not open a browser for {url} — open it yourself"
    except Exception as exc:  # noqa: BLE001 - a browser never fails a campaign
        return f"could not open a browser for {url} ({type(exc).__name__}: {exc})"
    return ""


# --- dispatch ---------------------------------------------------------------


def _invoke(campaign: Callable[..., CampaignReport], progress: Progress) -> CampaignReport:
    """Call a test/legacy campaign seam, passing the recorder only if it takes one."""
    try:
        takes_argument = bool(inspect.signature(campaign).parameters)
    except (TypeError, ValueError):
        takes_argument = False
    return campaign(progress) if takes_argument else campaign()


def _adapt_start(
    campaign: Callable[..., CampaignReport],
) -> Callable[..., CampaignReport]:
    """Preserve zero-arg test campaigns while START passes facts/lock.

    `release` reaches only a campaign that declares it.
    """
    def adapted(
        progress: Progress | None = None,
        *,
        facts: Sequence[ServiceFact] | None = None,
        lock: CampaignLock | None = None,
        release: bool = False,
    ) -> CampaignReport:
        try:
            params = inspect.signature(campaign).parameters
        except (TypeError, ValueError):
            params = {}
        if not params:
            return campaign()
        extra = {"release": release} if "release" in params else {}
        if "facts" in params or "lock" in params:
            return campaign(progress, facts=facts, lock=lock, **extra)
        return _invoke(campaign, progress or Progress())

    return adapted


LANE_PROVISION = "lane-provision"


def forward_lane_provision(args: Sequence[str], err: TextIO) -> int:
    """Run the persistence `lane-provision` subcommand; return its exit code.

    A pure forwarder: every argument passes unchanged, nothing is parsed or
    defaulted here, and the child writes to this process's own stdout and
    stderr. Started like every persistence child of this package (this
    interpreter, `-m`, cwd = the code root so the operator's cwd cannot shadow
    the code). Only a child that cannot be started is this side's failure.
    """
    argv = [sys.executable, "-m", "os_organism.persistence", LANE_PROVISION, *args]
    try:
        completed = subprocess.run(argv, cwd=probes._code_root(), check=False)  # noqa: S603
    except (OSError, subprocess.SubprocessError) as exc:
        print(
            f"gepetto: {LANE_PROVISION} could not start the persistence CLI: "
            f"{type(exc).__name__}: {exc}",
            file=err,
        )
        return EXIT_FAILED
    return completed.returncode


def parse_argv(
    args: Sequence[str],
) -> tuple[str | None, tuple[str, ...], bool, str | None]:
    """Split argv into (verb, scope, release, error). error set means usage failure."""
    if not args:
        return None, (), False, "gepetto: no verb given."
    if args[0] == "--help":
        if len(args) != 1:
            extra = " ".join(args[1:])
            return None, (), False, f"gepetto: '--help' takes no arguments (got: {extra})."
        return "--help", (), False, None
    verb = args[0]
    if verb not in _VERBS:
        return None, (), False, f"gepetto: unknown verb '{verb}'."
    rest = list(args[1:])
    # One occurrence, anywhere after the verb, so it composes with --service;
    # a second one is left in `rest` and fails as an unexpected argument.
    release = verb in _RELEASE_VERBS and "--release" in rest
    if release:
        rest.remove("--release")
    if not rest:
        return verb, (), release, None
    if rest[0] == "--force":
        return None, (), False, "gepetto: there is no --force."
    if rest[0] != "--service":
        extra = " ".join(rest)
        return None, (), False, f"gepetto: '{verb}' takes no arguments (got: {extra})."
    if len(rest) < 2 or not rest[1] or rest[1].startswith("-"):
        return None, (), False, "gepetto: --service requires a service identity."
    if len(rest) > 2:
        extra = " ".join(rest[2:])
        return None, (), False, f"gepetto: '{verb}' got unexpected arguments (got: {extra})."
    return verb, (rest[1],), release, None


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    campaign: Callable[..., CampaignReport] = run_campaign,
    lifecycle: Callable[..., OperationResult] | None = None,
    open_ui: Callable[[], str] = open_workbench_ui,
    release_check: Callable[[], str | None] | None = None,
    root_check: Callable[[], str | None] | None = None,
) -> int:
    """Run one verb. Returns the process exit code; never calls `sys.exit`.

    `lifecycle`, `campaign` and `open_ui` are seams. Productive `lifecycle`
    is MainHostOperations; tests inject either a full operation fake or a
    START campaign stub. The browser opener is stubbed in tests.

    `release_check` is the R-3 stop (BL-162 AP-2): before START or RESTART
    takes the lifecycle lock -- RESTART takes it before its campaign's
    preflight runs -- a release root whose identity is not proven (invalid
    manifest, failed probe, or a check that itself raised) stops the boot
    with exit 1.
    The productive composition (neither `lifecycle` nor `campaign` injected)
    always gets `probes.check_release_identity`; an injected seam gets only
    what the test passes, so a fake never spawns the real check.

    `root_check` is the state-root stop (BL-203 F203-08), asked right after
    the R-3 stop and equally before any lock, capture or log is written: the
    active production release whose configured state root is absent or has
    no valid marker of its own (or a check that itself raised) stops the boot
    with the same exit 1, so a start never creates `log` under an absent
    root. Wired like `release_check`: the productive composition always gets
    `probes.check_productive_root`, an injected seam only what the test passes.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr

    # Not a lifecycle verb: forwarded before the verb parser, no lifecycle step.
    if args and args[0] == LANE_PROVISION:
        return forward_lane_provision(args[1:], err)

    verb, scope, release, error = parse_argv(args)
    if error is not None:
        print(error, file=err)
        print("", file=err)
        print(USAGE, file=err)
        return EXIT_USAGE
    if verb == "--help":
        print(USAGE, file=out)
        return EXIT_READY

    if lifecycle is None:
        if release_check is None and campaign is run_campaign:
            release_check = probes.check_release_identity
        if root_check is None and campaign is run_campaign:
            root_check = probes.check_productive_root
        start_fn = campaign if campaign is run_campaign else _adapt_start(campaign)
        if release:
            start_fn = functools.partial(start_fn, release=True)
        operations = MainHostOperations(start_campaign=start_fn)

        def lifecycle(
            name: str,
            requested: Sequence[str] = (),
            progress: Progress | None = None,
        ) -> OperationResult:
            return operations.run(name, requested, progress=progress)

    assert verb is not None
    if verb in ("start", "restart") and release_check is not None:
        try:
            stop = release_check()
        except Exception as exc:  # noqa: BLE001 - fail closed, never a traceback
            stop = f"release identity probe failed: {type(exc).__name__}: {exc}"
        if stop is not None:
            print(
                "gepetto: boot stopped -- the release identity of this root "
                "could not be proven (R-3); nothing was locked, stopped or "
                "spawned.",
                file=err,
            )
            print(stop, file=err)
            return EXIT_FAILED
    if verb in ("start", "restart") and root_check is not None:
        try:
            stop = root_check()
        except Exception as exc:  # noqa: BLE001 - fail closed, never a traceback
            stop = f"state root probe failed: {type(exc).__name__}: {exc}"
        if stop is not None:
            print(
                "gepetto: boot stopped -- the active production release may not "
                "use its configured state root (absent, or no valid marker of "
                "its own; BL-203 F203-08); nothing was locked, stopped or "
                "spawned.",
                file=err,
            )
            print(stop, file=err)
            return EXIT_FAILED
    progress = None
    if verb in ("start", "restart"):
        progress = Progress(
            announce=lambda message: print(f"[*] {message}", file=out, flush=True)
        )
    try:
        result = lifecycle(verb, scope, progress)
    except Exception as exc:  # noqa: BLE001 - the operator path never shows a traceback
        report = internal_failure(exc, stage=verb)
        print(render(report), file=out)
        return report.exit_code

    print(render_operation(result), file=out)
    if _should_open_ui(result):
        warning = open_ui()
        if warning:
            print(f"[!] {warning}", file=err)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
