# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Operation Report"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Report"
# FilePath: "Gepetto/EC/mainhost_lifecycle/report.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Pure rendering of OperationResult for the operator CLI. Does not decide
#   lifecycle truth or exit codes; it prints what the operation API already
#   classified, including the Heavy-unchanged statement.
# DocID: "ec-mainhost-lifecycle-report-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Operations"]
# DependsOn: []
# ---

"""Pure operator rendering of one MainHost lifecycle operation."""

from __future__ import annotations

from .operations import HEAVY_UNCHANGED, OperationResult, ServiceOutcome

_WIDTH = 64


def render_operation(result: OperationResult) -> str:
    """Human-readable operation report. Pure; starts nothing, stops nothing."""
    headline = f"{result.verb.value} -- {result.exit_class.value}"
    if result.cause:
        headline += f"({result.cause})"
    lines: list[str] = [
        "=" * _WIDTH,
        f" Gepetto Workbench -- {headline}",
        "=" * _WIDTH,
        result.detail or "",
        "",
        "Scope: " + ", ".join(result.scope),
        "",
    ]
    if result.services:
        lines.append("Services:")
        for item in result.services:
            lines.extend(_service_lines(item))
        lines.append("")
    other_warnings = [item for item in result.warnings if item != HEAVY_UNCHANGED]
    if other_warnings:
        lines.append("Warnings:")
        lines.extend(f"  {item}" for item in other_warnings)
        lines.append("")
    if result.lock_reason:
        lines.append(f"Lock: {result.lock_reason}")
        if result.lock_path:
            lines.append(f"  lock file: {result.lock_path}")
    if result.steps:
        lines.append("Steps: " + " -> ".join(result.steps))
    lines.append("")
    if result.heavy_unchanged:
        lines.append(HEAVY_UNCHANGED + ".")
    lines.append("=" * _WIDTH)
    return "\n".join(lines)


def _service_lines(item: ServiceOutcome) -> list[str]:
    head = f"  [{item.state.value}] {item.service_id}"
    if item.cause:
        head += f" -- {item.cause}"
    lines = [head]
    evidence: list[str] = []
    if item.presence is not None:
        evidence.append(f"presence={item.presence.value}")
    if item.ownership is not None:
        evidence.append(f"ownership={item.ownership.value}")
    if item.instance_id:
        evidence.append(f"id={item.instance_id}")
    if item.started_here:
        evidence.append("started here")
    if evidence:
        lines.append("      " + " ".join(evidence))
    if item.detail:
        lines.append(f"      {item.detail}")
    return lines
