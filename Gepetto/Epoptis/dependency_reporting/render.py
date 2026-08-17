# ---
# Header_Standard: "V1.4"
# Title: "Report Markdown View"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Render"
# FilePath: "Gepetto/Epoptis/dependency_reporting/render.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Renders the JSON report as markdown: a drift table carrying both comparison axes with their observation status, an incomplete-observations table, a manager_ref tree, and an unmanaged section that keeps the single finding separate from the factual nulls."
# DocID: "b48762fac8e53bbd57562454d6bc2078"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Markdown rendering of a report.

Line 1 is always the report's own age. A dependency view that is quietly three
weeks old is worse than no view at all, because it reads exactly like a fresh
one; putting staleness in the first line makes that impossible to miss.

The unmanaged section is split by ``unmanaged_reason`` on purpose. Five of the
six unmanaged rows are ordinary facts about how software arrives on a Windows
host; exactly one is a BL-121 finding. Rendering them as one list would lose
the only distinction the field exists to preserve.

No bare ``?`` is ever printed. Every comparison mark that is not ``ok`` carries
its ``observation_status`` inline, and the incomplete-observations table repeats
the detail. A reader must never have to open the JSON to find out whether a
blank means "nobody asked", "the source was down" or "the answer was gibberish".
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

_AXIS_MARK = {
    "equal": "=",
    "behind": "BEHIND",
    "ahead": "ahead",
    "incomparable": "n/c",
    "unknown": "?",
    "manager-delegated": "→ manager",
}

# Shown next to every `?`. An unknown without its reason is the blank this
# whole addendum exists to abolish, so the mark and the reason travel together.
_STATUS_MARK = {
    "ok": "",
    "source-unavailable": "no source",
    "parse-failed": "unreadable",
    "manager-failed": "mgr blind",
}


def _upstream_cell(obs: dict[str, Any]) -> str:
    """The comparison mark, carrying its status whenever it is not ``ok``."""
    mark = _AXIS_MARK.get(obs["comparison_upstream"], obs["comparison_upstream"])
    reason = _STATUS_MARK.get(obs["observation_status"], obs["observation_status"])
    return f"{mark} ({reason})" if reason else mark

_DECLARED_MARK = {
    "conforms": "conforms",
    "violates": "VIOLATES",
    "no-declaration": "—",
    "unknown": "?",
}

_REASON_LABEL = {
    "os-delivered": "OS-delivered",
    "external-manager-no-row": "external manager, no row",
    "manual-vendor-drop": "manual vendor drop",
    "unmanaged-finding": "FINDING",
}


def _age_line(generated_at: str) -> str:
    try:
        then = datetime.fromisoformat(generated_at)
    except ValueError:
        return f"**Report age:** unknown (unparseable timestamp `{generated_at}`)"
    delta = datetime.now(UTC) - then
    hours = delta.total_seconds() / 3600
    if hours < 1:
        age = f"{int(delta.total_seconds() // 60)} minutes old"
    elif hours < 48:
        age = f"{hours:.1f} hours old"
    else:
        age = f"{hours / 24:.1f} days old"
    return f"**This view is {age}** — generated {generated_at}. Regenerate before acting on it."


def _tree(observations: list[dict[str, Any]]) -> list[str]:
    children: dict[str | None, list[dict[str, Any]]] = {}
    for obs in observations:
        children.setdefault(obs["manager_ref"], []).append(obs)

    lines: list[str] = []

    def walk(parent: str | None, depth: int) -> None:
        for obs in sorted(children.get(parent, []), key=lambda o: o["id"]):
            indent = "  " * depth
            version = obs["installed_version"] or "?"
            mark = _upstream_cell(obs)
            suffix = ""
            if obs["manager_ref"] is None and obs.get("unmanaged_reason"):
                suffix = f"  ·  {_REASON_LABEL.get(obs['unmanaged_reason'], obs['unmanaged_reason'])}"
            lines.append(f"{indent}{'└─ ' if depth else ''}{obs['id']}  {version}  [{mark}]{suffix}")
            walk(obs["id"], depth + 1)

    walk(None, 0)
    return lines


def render_markdown(report: dict[str, Any]) -> str:
    obs: list[dict[str, Any]] = report["observations"]
    meta = report["run"]

    out: list[str] = []
    out.append(_age_line(meta["generated_at"]))
    out.append("")
    out.append("# Dependency Observation Report")
    out.append("")
    out.append(
        f"**BL:** BL-121 · **rows:** {len(obs)} · **manifest:** `{meta['manifest_path']}` · "
        f"**host:** {meta['host']} · **run status:** {meta['status']}"
    )
    out.append("")
    out.append(
        "Observations only. Nothing here decides that a dependency ought to change; "
        "`latest_observed_version` is what upstream publishes, not a target."
    )
    out.append("")

    # --- drift table ------------------------------------------------------
    out.append("## Drift — both comparison axes")
    out.append("")
    out.append(
        "| id | scheme | installed | upstream latest | vs upstream | dist | vs declared | integrity | mgr |"
    )
    out.append("|---|---|---|---|---|---|---|---|---|")
    for o in sorted(obs, key=lambda x: x["id"]):
        up = _upstream_cell(o)
        dec = _DECLARED_MARK.get(o["comparison_declared"], o["comparison_declared"])
        out.append(
            f"| `{o['id']}` | {o['version_scheme']} | `{o['installed_version'] or '—'}` | "
            f"`{o['latest_observed_version'] or '—'}` | {up} | {o['distance'] or '—'} | {dec} | "
            f"`{o['integrity']}` | {o['manager_ref'] or '—'} |"
        )
    out.append("")

    violations = [o for o in obs if o["comparison_declared"] == "violates"]
    if violations:
        out.append("### Declared-constraint violations")
        out.append("")
        for o in violations:
            for reason in o["comparison_declared_reasons"]:
                out.append(f"- **`{o['id']}`** — {reason}")
        out.append("")

    # --- incomplete observations -----------------------------------------
    incomplete = [o for o in obs if o["observation_status"] != "ok"]
    if incomplete:
        out.append("### Incomplete observations — every one states its reason")
        out.append("")
        out.append("| id | status | what it means here |")
        out.append("|---|---|---|")
        for o in sorted(incomplete, key=lambda x: (x["observation_status"], x["id"])):
            detail = o["upstream_error"] or o["installed_probe_error"] or o["upstream_note"] or "—"
            out.append(f"| `{o['id']}` | `{o['observation_status']}` | {detail} |")
        out.append("")

    # --- dependency tree --------------------------------------------------
    out.append("## Dependency tree (manager_ref edges)")
    out.append("")
    out.append("```")
    out.extend(_tree(obs))
    out.append("```")
    out.append("")

    # --- unmanaged, split by reason --------------------------------------
    out.append("## Unmanaged rows")
    out.append("")
    findings = [o for o in obs if o.get("unmanaged_reason") == "unmanaged-finding"]
    factual = [o for o in obs if o.get("unmanaged_reason") and o.get("unmanaged_reason") != "unmanaged-finding"]

    if findings:
        out.append("### Findings — unmanaged in a way BL-121 recorded as a defect")
        out.append("")
        for o in findings:
            out.append(
                f"- **`{o['id']}`** — `unmanaged-finding`. Installed `{o['installed_version'] or '—'}`, "
                f"upstream `{o['latest_observed_version'] or '—'}`, integrity `{o['integrity']}`. "
                "Nothing acquires or updates this row."
            )
        out.append("")
    if factual:
        out.append("### Facts — unmanaged because that is how they arrive")
        out.append("")
        out.append("| id | reason | installed |")
        out.append("|---|---|---|")
        for o in sorted(factual, key=lambda x: x["id"]):
            out.append(
                f"| `{o['id']}` | {_REASON_LABEL.get(o['unmanaged_reason'], o['unmanaged_reason'])} "
                f"| `{o['installed_version'] or '—'}` |"
            )
        out.append("")

    # --- coverage ---------------------------------------------------------
    cov = report["coverage"]
    out.append("## Coverage")
    out.append("")
    out.append(f"**Covered surfaces ({len(cov['covered_surfaces'])}):**")
    for item in cov["covered_surfaces"]:
        out.append(f"- {item}")
    out.append("")
    out.append(f"**Explicitly deferred ({len(cov['explicitly_deferred'])}):**")
    for item in cov["explicitly_deferred"]:
        out.append(f"- {item}")
    out.append("")
    for key, title in (
        ("unresolved_discoveries", "Unresolved discoveries"),
        ("discovery_errors", "Discovery errors"),
        ("conflicting_sources", "Conflicting sources"),
    ):
        entries = cov[key]
        out.append(f"**{title} ({len(entries)}):**")
        if entries:
            for item in entries:
                out.append(f"- {item}")
        else:
            out.append("- none")
        out.append("")

    return "\n".join(out) + "\n"
