# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Final Report"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Report"
# FilePath: "Gepetto/EC/bootstrap/report.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The campaign's final report (amended L4): READY | DEGRADED_USABLE |
#   FAILED(cause), per-service outcomes with classified causes, the living
#   services a failed campaign leaves running, and the authority-vacuum
#   statement (D2). Rendering is pure; nothing here stops anything.
# DocID: "ec-bootstrap-report-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""The final report — the campaign's only externally meaningful output.

Two statements in here are load-bearing rather than decorative.

**Living services on a failed campaign.** The legacy launcher's `finally` tore
everything down when any required service failed. D2 reverses that: already-
started services stay running in their panes, and the report must therefore
name them, with their ports, and say plainly how to stop them. A failed
campaign that silently left processes behind would be worse than the teardown
it replaced.

**The authority vacuum.** After the bootstrap exits, nothing supervises these
services. Window-close is the operator destroying them, not a lifecycle
transition anybody recorded. Saying so in the report is what keeps a later AP
from quietly growing a mini-monitor to fill the gap.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .capture import PhaseMark, TransitionRecord
from .plan import CampaignCause, CampaignVerdict

# Stated verbatim in every report, terminal or not. D2 makes this an invariant
# of the design, not a courtesy note.
AUTHORITY_VACUUM = (
    "No lifecycle authority exists after this process exits. These services are "
    "not supervised: nothing will restart, stop or observe them. Closing a "
    "service's pane window is the operator destroying that process -- it is not "
    "a recorded lifecycle transition."
)

STOP_HINT = "window-close = stop"


@dataclass(frozen=True, slots=True)
class LivingService:
    """A service left running when the campaign ends."""

    identity: str
    display_name: str
    port: int | None
    started_by_this_campaign: bool


# The ruled CLI mapping (BL-085 AP-4 F1/F5). It lives here, on the report, and
# not in `__main__`: a campaign terminal and its exit code are one fact, and
# WO-1 shipped two places that answered it differently.
_EXIT_BY_VERDICT: Mapping[CampaignVerdict, int] = {
    CampaignVerdict.READY: 0,
    CampaignVerdict.DEGRADED_USABLE: 3,
    CampaignVerdict.FAILED: 1,
}


@dataclass(frozen=True, slots=True)
class CampaignReport:
    """The complete outcome of one campaign. Terminal by construction."""

    verdict: CampaignVerdict
    cause: CampaignCause
    detail: str
    transitions: tuple[TransitionRecord, ...] = ()
    living: tuple[LivingService, ...] = ()
    lock_detail: str = ""
    # The lock file this campaign tried to claim. Carried separately from
    # `lock_detail` because a lock failure is unactionable without it: the
    # operator has to be able to go and look at the path that failed.
    lock_path: str = ""
    campaign_path: str = ""
    # When each phase began, seconds from campaign start. Not rendered on the
    # console -- the operator already watched them go by -- but kept in the
    # campaign record so two runs can be compared without a stopwatch.
    phases: tuple[PhaseMark, ...] = ()
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        # The same invariant StartPlan carries, restated where the campaign
        # actually terminates: a FAILED report without a cause is the
        # unexplained collapse P10 forbids.
        if (self.verdict is CampaignVerdict.FAILED) != (self.cause is not CampaignCause.NONE):
            raise ValueError(
                f"campaign verdict {self.verdict.value} with cause {self.cause.value}: "
                "FAILED requires a classified cause, and only FAILED may carry one"
            )
        if self.verdict is CampaignVerdict.PROCEED:
            # PROCEED is an internal planner decision (L4) and may never be
            # reported as a campaign outcome.
            raise ValueError("PROCEED is not a campaign outcome and cannot be reported")

    @property
    def exit_code(self) -> int:
        """The ruled process exit code for this terminal. Single authority.

        `0` READY · `3` DEGRADED_USABLE · `1` FAILED.

        DEGRADED_USABLE is still a success -- the complete required set is up
        and only non-required services are missing, and reporting it as failure
        would recreate the behaviour AC9 removed -- but it is not READY, and an
        operator scripting against the entry has to be able to tell them apart
        without parsing this report. Hence its own code rather than a shared 0.

        `2` is deliberately absent: it means "the entry could not be used", is
        owned jointly by the CLI and the wrapper's AC6(a) check, and no campaign
        that produced a report can be in that state.

        A dict rather than a chain of ifs, so a verdict added to the enum
        without a ruling here raises instead of inheriting somebody's default.
        """
        try:
            return _EXIT_BY_VERDICT[self.verdict]
        except KeyError:
            raise ValueError(
                f"{self.verdict.value} is not a campaign terminal and has no exit code"
            ) from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "cause": self.cause.value,
            "detail": self.detail,
            "lock": self.lock_detail,
            "lock_path": self.lock_path,
            "warnings": list(self.warnings),
            "transitions": [record.to_dict() for record in self.transitions],
            "living": [
                {
                    "identity": item.identity,
                    "display_name": item.display_name,
                    "port": item.port,
                    "started_by_this_campaign": item.started_by_this_campaign,
                }
                for item in self.living
            ],
            "phases": [mark.to_dict() for mark in self.phases],
            "authority_vacuum": AUTHORITY_VACUUM,
        }


def _headline(report: CampaignReport) -> str:
    if report.verdict is CampaignVerdict.FAILED:
        return f"FAILED(cause={report.cause.value})"
    return report.verdict.value


def render(report: CampaignReport) -> str:
    """Human-readable final report. Pure; stops nothing, starts nothing."""
    width = 64
    lines: list[str] = [
        "=" * width,
        f" Gepetto Workbench bootstrap -- {_headline(report)}",
        "=" * width,
        report.detail,
        "",
    ]

    if report.transitions:
        lines.append("Services:")
        for record in report.transitions:
            name = record.display_name or record.identity
            port = f":{record.port}" if record.port is not None else ""
            head = f"  [{record.outcome}] {name}{port}"
            if record.cause:
                head += f" -- {record.cause}"
            lines.append(head)
            if record.detail:
                lines.append(f"      {record.detail}")
            if record.exit_code is not None:
                lines.append(f"      exit code: {record.exit_code}")
            if record.argv:
                lines.append(f"      argv: {record.argv_identity}")
            if record.log_path:
                lines.append(f"      log:  {record.log_path}")
            for line in record.output_tail:
                lines.append(f"      | {line}")
        lines.append("")

    if report.living:
        # D2: a failed campaign leaves what it started running. Naming it is
        # the whole point -- an unnamed leftover process is worse than a
        # teardown.
        started = [item for item in report.living if item.started_by_this_campaign]
        lines.append(
            "Still running (NOT stopped by this campaign — " + STOP_HINT + "):"
        )
        for item in report.living:
            port = f":{item.port}" if item.port is not None else ""
            origin = "started here" if item.started_by_this_campaign else "already running"
            lines.append(f"  {item.display_name or item.identity}{port}  ({origin})")
        if started and report.verdict is CampaignVerdict.FAILED:
            lines.append(
                "  The campaign failed but these were NOT torn down. Close their "
                "pane windows to stop them."
            )
        lines.append("")

    if report.warnings:
        lines.append("Warnings:")
        lines.extend(f"  {item}" for item in report.warnings)
        lines.append("")

    if report.lock_detail:
        lines.append(f"Campaign lock: {report.lock_detail}")
        if report.lock_path:
            lines.append(f"  lock file: {report.lock_path}")
    if report.campaign_path:
        lines.append(f"Campaign record: {report.campaign_path}")
    lines.append("")
    lines.append(AUTHORITY_VACUUM)
    lines.append("=" * width)
    return "\n".join(lines)


def living_from(
    transitions: Sequence[TransitionRecord],
    running_outcomes: frozenset[str],
    started_outcomes: frozenset[str],
    ports: dict[str, int | None] | None = None,
) -> tuple[LivingService, ...]:
    """Which services are still up when the campaign ends, and how they got there."""
    ports = ports or {}
    return tuple(
        LivingService(
            identity=record.identity,
            display_name=record.display_name,
            port=record.port if record.port is not None else ports.get(record.identity),
            started_by_this_campaign=record.outcome in started_outcomes,
        )
        for record in transitions
        if record.outcome in running_outcomes
    )
