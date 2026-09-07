# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Operator CLI Entry"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Main"
# FilePath: "Gepetto/EC/bootstrap/__main__.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The productive operator entry behind Gepetto/bin/gepetto.cmd. Two verbs --
#   `start` and `--help` -- and nothing else. Composes the AP-2 library into one
#   campaign, prints the L4 final report to the console, and maps the campaign
#   terminal onto the PL-ruled exit codes 0 / 3 / 1, with 2 reserved for entry
#   and usage errors. Owns no decision the library already owns.
# DocID: "ec-bootstrap-main-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Campaign"
#   - "Gepetto.EC.Bootstrap.Probes"
# DependsOn: []
# ---

"""`python -m Gepetto.EC.bootstrap` — the operator entry.

This module is the **impure edge and nothing more**. It composes what AP-1 and
AP-2 already own:

    probes (impure)  ->  run_preflight (pure)  ->  plan (pure)  ->  apply (impure)

and then turns one campaign terminal into one process exit code. It contains no
service name, no port, no policy and no second opinion about any verdict: every
outcome printed and every code returned is the library's, merely transported.

**The verb set is closed (F1).** `start` and `--help`, nothing else, no flags.
Dispatch is therefore written by hand rather than with `argparse`, which would
add `-h`, its own usage-on-stderr conventions and its own exit code 2 for parse
errors -- three behaviours nobody ruled on. Ten lines of explicit dispatch keep
the public contract exactly the size it was ruled to be.

**Exit codes (F1).** `0` READY · `3` DEGRADED_USABLE · `1` FAILED · `2` entry or
usage error. `2` is deliberately the same code `gepetto.cmd` returns for a
failed AC6(a) check: from the operator's side both mean "the entry could not be
used", and one meaning should not need two codes.

The verdict -> code map is **not** here. `CampaignReport.exit_code` owns it and
this module consumes it: a campaign terminal and its exit code are one fact, and
two places answering it is how they drift apart. `2` stays on this side because
it means "the entry could not be used", which no campaign that produced a
report can be.

After a successful terminal this module also opens the Workbench UI in the
default browser -- parity with the launcher it replaces. Config owns both the
address and whether it happens at all, and a browser that will not open is a
warning on stderr, never a failed campaign.
"""

from __future__ import annotations

import inspect
import sys
import webbrowser
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, TextIO

from Gepetto.config.models import RuntimeConfig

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

# The four names state the ruled operator contract in one readable place, which
# `USAGE` below prints verbatim. Only two of them are *decided* here -- `--help`
# returns READY and a misuse returns USAGE; the terminal codes belong to
# `CampaignReport.exit_code`, which is the single authority for mapping a
# verdict, and this module consumes it rather than repeating it.

USAGE = """Gepetto Workbench bootstrap

usage:
  gepetto start      run one start campaign and print the final report
  gepetto --help     show this message

exit codes:
  0  READY             every required service is up
  3  DEGRADED_USABLE   the required set is up; an optional service is not
  1  FAILED            the campaign did not reach a usable system
  2  usage error, or the entry itself could not be used

The campaign is one-shot: it starts what the plan says to start, reports, and
exits. It never stops a service, never tears anything down and never waits for
input. A failed campaign leaves whatever it already started running -- the
report names those services so you can close their windows."""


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
) -> CampaignReport:
    """One complete campaign against the real machine. Returns; never exits.

    `facts` selects the planned/applied slice (inventory order). `lock` is the
    already-held lifecycle guard when START is composed under RESTART; omitted
    standalone START still acquires and releases inside apply().
    """
    progress = Progress() if progress is None else progress
    slice_ = tuple(SERVICE_FACTS if facts is None else facts)

    progress("reading configuration")
    config, config_error = probes.load_config_safely()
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
    )
    # The same recorder carries on through apply, so the campaign record holds
    # one timeline rather than two halves that cannot be compared.
    runtime.progress = progress
    if lock is not None:
        runtime.lock = lock
    return apply(start, runtime, facts=slice_)


# This module's own position, which is knowledge it is allowed to have: the
# bundle root is two directories above `Gepetto/EC/bootstrap/`. Used only as the
# last-resort logs anchor, so that a campaign whose config failed to load still
# writes somewhere real instead of somewhere relative.
_BUNDLE_ROOT = Path(__file__).resolve().parents[2]


def _logs_dir(config: RuntimeConfig | None, bundle_root: str) -> Path:
    """Where the campaign writes its transition log, lock and pane capture.

    Config owns the answer; the fallbacks exist so a campaign that is already
    going to fail preflight still has somewhere to record why.

    **Always absolute.** A relative answer here becomes a lock path under
    whatever directory the operator happened to be in -- and the operator is
    routinely in `C:\\Windows\\System32`, because a wrapper invoked from a
    shortcut or a foreign shell does not change directory. That produced the
    AP-4 smoke failure: an unwritable `.\\var\\log`, reported as a lock
    conflict. `resolve()` is what makes the answer independent of the CWD.
    """
    if config:
        return config.paths.logs_dir.resolve()
    return (Path(bundle_root).resolve() if bundle_root else _BUNDLE_ROOT) / "var" / "log"


# --- browser parity (IST 2.2) ----------------------------------------------

# Terminals after which the operator wants a Workbench in front of them.
# DEGRADED_USABLE is included because it is a success: the required set is up,
# the UI works, and one optional service is missing.
_UI_TERMINALS = frozenset({CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE})


def _should_open_ui(report: CampaignReport) -> bool:
    """Whether this campaign should put a Workbench in front of the operator.

    A successful terminal is necessary but not sufficient: the campaign must
    also have actually started something. An operator running `start` against a
    stack that is already up is converging, and already has the UI open; opening
    a second window at them is noise, not service.
    """
    if report.verdict not in _UI_TERMINALS:
        return False
    return any(service.started_by_this_campaign for service in report.living)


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
    """Call the campaign seam, passing the recorder only if it takes one.

    Decided by signature rather than by catching `TypeError`: a genuine
    `TypeError` raised *inside* a campaign would otherwise look like an arity
    mismatch and get the whole campaign run a second time.
    """
    try:
        takes_argument = bool(inspect.signature(campaign).parameters)
    except (TypeError, ValueError):
        takes_argument = False
    return campaign(progress) if takes_argument else campaign()


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    campaign: Callable[..., CampaignReport] = run_campaign,
    open_ui: Callable[[], str] = open_workbench_ui,
) -> int:
    """Run one verb. Returns the process exit code; never calls `sys.exit`.

    `campaign` and `open_ui` are the seams: the productive versions by default,
    stubs in tests, so the exit-code contract is provable without spawning
    anything and without a browser window opening during a test run.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr

    if args == ["--help"]:
        print(USAGE, file=out)
        return EXIT_READY

    if args == ["start"]:
        # One line per phase, on stdout with the report, because the operator is
        # watching this stream and the pre-spawn phases are otherwise silent.
        progress = Progress(announce=lambda message: print(f"[*] {message}", file=out, flush=True))
        try:
            report = _invoke(campaign, progress)
        except Exception as exc:  # noqa: BLE001 - the operator path never shows a traceback
            # `apply()` has its own boundary, so reaching this one means the
            # failure was earlier: config, probes, preflight, or building the
            # runtime itself. No runtime exists to release a lock or write a
            # log, hence the reduced form.
            report = internal_failure(exc, stage="start")
        # M2/L4: the operator-facing final report goes to the console, in
        # addition to the transition log apply() already wrote. Never a prompt
        # -- this process is one-shot and no one may be watching it.
        print(render(report), file=out)

        # M2: browser parity, AFTER the report is on screen, so the operator
        # reads the verdict rather than a browser stealing focus first. Whether
        # it opens at all is `_should_open_ui`'s decision, not this one: a
        # converging run already has a Workbench in front of the operator.
        if _should_open_ui(report):
            warning = open_ui()
            if warning:
                print(f"[!] {warning}", file=err)

        # M4: the report is the single authority for the terminal -> code map.
        return report.exit_code

    # Everything else is a usage error, on stderr, with the reason first so it
    # is not lost above a wall of usage text.
    if not args:
        print("gepetto: no verb given.", file=err)
    elif args[0] in ("start", "--help"):
        extra = " ".join(args[1:])
        print(f"gepetto: '{args[0]}' takes no arguments (got: {extra}).", file=err)
    else:
        print(f"gepetto: unknown verb '{args[0]}'.", file=err)
    print("", file=err)
    print(USAGE, file=err)
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
