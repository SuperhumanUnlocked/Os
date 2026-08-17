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

Line 1 states when the report was generated, absolutely, and tells the reader to
regenerate before acting on it.

It used to print a computed age instead — "this view is N minutes old" — which
was worse than useless. The age was computed at *render* time, and rendering
happens during the run, so every report ever written said it was zero minutes
old, including the one you opened three weeks later. A staleness claim that
cannot be stale is not a warning; it is a reassurance the file has no right to
give. An absolute timestamp cannot lie about its own age, because it does not
make a claim about age at all — the reader's clock supplies that half.

**The markdown is a lossy view and says so.** Each uv world renders as one line
while it conforms, and expands to individual packages only where it diverges.
That is a deliberate compression: a table of 110 conforming package names is a
table nobody reads, and a report nobody reads reports nothing. ``latest.json``
carries the complete set either way, and the markdown points at it.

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


_WORLD_VERDICT_MARK = {
    "conforms": "conforms",
    "violates": "DIVERGES",
    "unknown": "?",
}

_WORLD_CHECK_LABEL = {
    "lock-currency": "lock currency",
    "environment": "environment",
    "interpreter-conformity": "interpreter",
}


def _generated_line(generated_at: str) -> str:
    """Line 1: an absolute timestamp and an instruction. No computed age."""
    return f"**Generated:** `{generated_at}` (UTC, absolute). Regenerate before acting on it."


def _world_check_cell(check: dict[str, Any]) -> str:
    mark = _WORLD_VERDICT_MARK.get(check["verdict"], check["verdict"])
    reason = _STATUS_MARK.get(check["observation_status"], check["observation_status"])
    return f"{mark} ({reason})" if reason else mark


def _package_lines(check: dict[str, Any]) -> list[str]:
    """The expansion. Only reached when a world's environment diverges."""
    evidence = check.get("evidence") or {}
    lines: list[str] = []
    for label, key, fmt in (
        ("Version mismatch", "mismatch", lambda p: f"`{p['name']}` — lock projects `{p['expected']}`, installed `{p['installed']}`"),
        ("Missing", "missing", lambda p: f"`{p['name']}` — lock projects `{p['expected']}`, not installed"),
        ("Extraneous", "extraneous", lambda p: f"`{p['name']}` `{p['installed']}` — installed, not in the projection"),
    ):
        entries = evidence.get(key) or []
        if not entries:
            continue
        lines.append(f"*{label} ({len(entries)}):*")
        lines.append("")
        lines.extend(f"- {fmt(entry)}" for entry in entries)
        lines.append("")
    return lines


def _world_section(observations: list[dict[str, Any]]) -> list[str]:
    """One line per world; individual packages only where the world diverges."""
    worlds = [o for o in observations if o.get("world_state")]
    if not worlds:
        return []

    out = ["## uv world state — three independent checks per world", ""]
    out.append(
        "Lock currency, environment population and interpreter conformity are observed separately and reported "
        "separately: a world can hold two of them and break the third, and collapsing them into one verdict is how "
        "a world gets reported as healthy without a single package being looked at."
    )
    out.append("")
    out.append(
        "**This table is a lossy view.** A conforming world renders as one line — the package names are in "
        "`latest.json`, which is complete. A world only expands to individual packages below where it diverges."
    )
    out.append("")
    out.append("| world | groups projected | lock currency | environment | interpreter | corroboration |")
    out.append("|---|---|---|---|---|---|")
    for o in sorted(worlds, key=lambda x: x["id"]):
        state = o["world_state"]
        groups = ", ".join(state["projection_groups"]) or "—"
        corroboration = (state["interpreter_conformity"].get("evidence") or {}).get("corroboration", "unavailable")
        out.append(
            f"| `{o['id']}` | {groups} | {_world_check_cell(state['lock_currency'])} | "
            f"{_world_check_cell(state['environment'])} | {_world_check_cell(state['interpreter_conformity'])} | "
            f"{corroboration} |"
        )
    out.append("")

    for o in sorted(worlds, key=lambda x: x["id"]):
        state = o["world_state"]
        detail_lines: list[str] = []
        for key in ("lock_currency", "environment", "interpreter_conformity"):
            check = state[key]
            if check["verdict"] == "conforms":
                continue
            label = _WORLD_CHECK_LABEL.get(check["check"], check["check"])
            detail_lines.append(f"**{label}** — {check['detail']}")
            detail_lines.append("")
            if check["check"] == "environment":
                detail_lines.extend(_package_lines(check))
        if not detail_lines:
            continue
        out.append(f"### `{o['id']}` — what diverges")
        out.append("")
        out.extend(detail_lines)

    return out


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
    out.append(_generated_line(meta["generated_at"]))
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

    # --- uv world state ---------------------------------------------------
    out.extend(_world_section(obs))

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
