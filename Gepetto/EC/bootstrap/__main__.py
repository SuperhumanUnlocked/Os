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

Note that `CampaignReport.exit_code` exists and answers differently -- it
collapses READY and DEGRADED_USABLE to `0` because both are successes. That
property predates the ruled CLI contract, has no productive caller, and cannot
express `3`; this module therefore maps the verdict itself rather than consuming
it, and the divergence is reported to PM rather than resolved here.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Callable, TextIO

from . import probes
from .campaign import apply, default_runtime, internal_failure
from .facts import SERVICE_FACTS
from .observations import CampaignObservations, EvidenceObservation
from .plan import CampaignVerdict, plan
from .ports import expected_port
from .preflight import run_preflight
from .report import CampaignReport, render

# --- the ruled contract (F1) ------------------------------------------------

EXIT_READY = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_DEGRADED_USABLE = 3

# The one place a campaign terminal becomes a process exit code. A dict rather
# than a chain of ifs so that a verdict added to the enum without a ruling here
# raises instead of silently inheriting somebody's default.
_EXIT_BY_VERDICT: Mapping[CampaignVerdict, int] = {
    CampaignVerdict.READY: EXIT_READY,
    CampaignVerdict.DEGRADED_USABLE: EXIT_DEGRADED_USABLE,
    CampaignVerdict.FAILED: EXIT_FAILED,
}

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


def exit_code_for(verdict: CampaignVerdict) -> int:
    """Map one campaign terminal to its ruled process exit code.

    Raises for a non-terminal verdict: `PROCEED` is an internal planner decision
    (L4) and reaching this function with one means the campaign never
    terminated, which is a defect and not an exit code.
    """
    try:
        return _EXIT_BY_VERDICT[verdict]
    except KeyError:
        raise ValueError(
            f"{verdict.value} is not a campaign terminal and has no exit code"
        ) from None


# --- the impure edge --------------------------------------------------------


def observe(context: Mapping[str, Any]) -> CampaignObservations:
    """Collect everything `plan()` is allowed to know about this machine.

    Read-only by construction: port observation is a table read, the usability
    proof binds and closes without accepting, and startup evidence is the
    service's own declared read-only signal.
    """
    resolution = dict(context)
    ports = sorted({expected_port(fact, resolution) for fact in SERVICE_FACTS})
    observed = probes.observe_ports(ports)

    # A proof is worth taking for exactly one shape: TIME_WAIT sockets and no
    # listener. Anything else is already decidable, and binding a port we do not
    # need to bind would be a side effect for nothing.
    proofs = {
        port: probes.prove_port_usable(port)
        for port, observation in observed.items()
        if not observation.listeners and observation.time_wait > 0
    }

    # Evidence only decides the OWNED_BY_EXPECTED case, but which case a service
    # is in is the planner's call, not ours -- so ask every service and let the
    # planner ignore what it does not need. `probe_startup_evidence` is bounded
    # and read-only, and answers False rather than raising when nothing listens.
    evidence = {}
    for fact in SERVICE_FACTS:
        satisfied, detail = probes.probe_startup_evidence(fact, resolution)
        evidence[fact.identity] = EvidenceObservation(
            service=fact.identity, satisfied=satisfied, detail=detail
        )

    return CampaignObservations(ports=observed, port_proofs=proofs, evidence=evidence)


def run_campaign() -> CampaignReport:
    """One complete campaign against the real machine. Returns; never exits."""
    config, config_error = probes.load_config_safely()
    environment = probes.observe_environment(config)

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
    observations = observe(preflight.context) if preflight.context else CampaignObservations()

    start = plan(preflight=preflight, observations=observations)
    return apply(
        start,
        default_runtime(
            logs_dir=_logs_dir(config, environment.bundle_root),
            interpreter=environment.interpreter_path or sys.executable,
            evidence_probe=probes.probe_startup_evidence,
        ),
    )


# This module's own position, which is knowledge it is allowed to have: the
# bundle root is two directories above `Gepetto/EC/bootstrap/`. Used only as the
# last-resort logs anchor, so that a campaign whose config failed to load still
# writes somewhere real instead of somewhere relative.
_BUNDLE_ROOT = Path(__file__).resolve().parents[2]


def _logs_dir(config: Mapping[str, Any] | None, bundle_root: str) -> Path:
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
        paths = config.get("paths")
        if isinstance(paths, Mapping) and paths.get("logs_dir"):
            return Path(str(paths["logs_dir"])).resolve()
    return (Path(bundle_root).resolve() if bundle_root else _BUNDLE_ROOT) / "var" / "log"


# --- dispatch ---------------------------------------------------------------


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    campaign: Callable[[], CampaignReport] = run_campaign,
) -> int:
    """Run one verb. Returns the process exit code; never calls `sys.exit`.

    `campaign` is the seam: the productive composition by default, a stub in
    tests, so the exit-code contract is provable without spawning anything.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr

    if args == ["--help"]:
        print(USAGE, file=out)
        return EXIT_READY

    if args == ["start"]:
        try:
            report = campaign()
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
        return exit_code_for(report.verdict)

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
