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

**The world table is a lossy view and says so.** Each uv world renders as one
line while it conforms, and expands to individual packages only where it
diverges. That is a deliberate compression: a table of 110 conforming package
names is a table nobody reads, and a report nobody reads reports nothing.
``latest.json`` carries the complete set either way, and the markdown points at
it.

**The direct-declaration table is not lossy, and the contrast is the design.**
Every direct declaration in every uv world — each one a line somebody wrote and
can change — is printed, because those are the only rows on the page anyone can
act on, and the ones that could not be observed get a second list saying why
rather than an unexplained dash. The counts are not restated here: they move
whenever a declaration is added, and the report derives them from the worlds it
observed.

**The runtime-context section states a distinction the tables cannot.** Two
interpreters on this host report the same Python version and bundle different
SQLite builds; a reader who could not tell the governed runtime from the host
inventory would have no way to know which number applies to Gepetto. The three
subsections therefore stay together — governed runtimes, host inventory, and the
capabilities read out of the former — because separately they read as unrelated
tables and the point disappears.

The unmanaged section is split by ``unmanaged_reason`` on purpose: most
unmanaged rows are ordinary facts about how software arrives on a Windows host,
while ``unmanaged-finding`` marks one recorded as a defect. Rendering them as
one list would lose the only distinction the field exists to preserve. Each
subsection appears only when it has rows, so a repository that has fixed its
findings prints no findings section.

No bare ``?`` is ever printed. Every comparison mark that is not ``ok`` carries
its ``observation_status`` inline, and the incomplete-observations table repeats
the detail. A reader must never have to open the JSON to find out whether a
blank means "nobody asked", "the source was down" or "the answer was gibberish".
"""

from __future__ import annotations

from typing import Any

from .adapters import NO_UPDATE_OFFERED, winget_offer
from .constraints import DECLARED_EXACT_PIN, DeclaredConstraint, constraint_state
from .declarations import (
    capped_declarations,
    declaration_is_ceiling,
    liveness_is_undated,
    oldest_release,
)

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


def _mark(table: dict[str, str], value: str) -> str:
    """The display mark for a report value; an unmapped value shows as itself."""
    return table.get(value, value)


def _upstream_cell(obs: dict[str, Any]) -> str:
    """The comparison mark, carrying its status whenever it is not ``ok``.

    A winget row also names its offer outcome; a valid absence replaces the
    status, which would otherwise read as a source that did not answer.
    """
    mark = _mark(_AXIS_MARK, obs["comparison_upstream"])
    reason = _mark(_STATUS_MARK, obs["observation_status"])
    offer = winget_offer(obs["upstream_note"])
    if offer == NO_UPDATE_OFFERED:
        reason = ""
    stated = ": ".join(part for part in (offer, reason) if part)
    return f"{mark} ({stated})" if stated else mark


def _declared_cell(obs: dict[str, Any]) -> str:
    """The declared verdict; without one, what the row's constraints are instead."""
    verdict = obs["comparison_declared"]
    states = sorted({constraint_state(DeclaredConstraint(**c)) for c in obs["declared_constraints"]})
    if verdict == "no-declaration" and states:
        return ", ".join(states)
    return _mark(_DECLARED_MARK, verdict)


def _unjudged_section(observations: list[dict[str, Any]]) -> list[str]:
    """Every declared constraint that is not an exact pin, by source and field."""
    out: list[str] = []
    for o in sorted(observations, key=lambda x: x["id"]):
        for entry in o["declared_constraints"]:
            state = constraint_state(DeclaredConstraint(**entry))
            if state == DECLARED_EXACT_PIN:
                continue
            value = " ".join((entry["value"] or "").split())
            shown = value if len(value) <= _VALUE_WIDTH else f"{value[:_VALUE_WIDTH]}…"
            stated = f"`{shown}`" if shown else entry["note"] or "—"
            cells = (f"`{o['id']}`", entry["source"], entry["field"], state, stated)
            out.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    if not out:
        return []
    return ["### Declared constraints without a verdict — floors and ranges are recorded, never evaluated", "",
            "| id | source | field | state | value or reason |", "|---|---|---|---|---|", *out, ""]


# A cited block (a Cargo dependency table) is one value; latest.json holds it whole.
_VALUE_WIDTH = 80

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
    mark = _mark(_WORLD_VERDICT_MARK, check["verdict"])
    reason = _mark(_STATUS_MARK, check["observation_status"])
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

    out = ["## uv project state — three independent checks per project", ""]
    out.append(
        "Lock currency, environment population and interpreter conformity are observed separately and reported "
        "separately: an environment can hold two of them and break the third, and collapsing them into one verdict is how "
        "an environment gets reported as healthy without a single package being looked at."
    )
    out.append("")
    out.append(
        "**This table is a lossy view.** A conforming environment renders as one line — the package names are in "
        "`latest.json`, which is complete. An environment only expands to individual packages below where it diverges."
    )
    out.append("")
    out.append(
        "The expected projection follows each environment's evidenced origin (`release.json` or `.git` at the observed "
        "root), never its installed packages; an origin nothing evidences leaves the environment `unknown`."
    )
    out.append("")
    out.append("| project | origin | groups projected | lock currency | environment | interpreter | corroboration |")
    out.append("|---|---|---|---|---|---|---|")
    for o in sorted(worlds, key=lambda x: x["id"]):
        state = o["world_state"]
        groups = ", ".join(state["projection_groups"]) or "—"
        origin = (state.get("environment_origin") or {}).get("kind") or "—"
        corroboration = (state["interpreter_conformity"].get("evidence") or {}).get("corroboration", "unavailable")
        out.append(
            f"| `{o['id']}` | {origin} | {groups} | {_world_check_cell(state['lock_currency'])} | "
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



def _provenance_value(entry: dict[str, Any]) -> str:
    if entry["value"] is None:
        return f"— ({entry['note'] or 'unresolved'})"
    return f"`{entry['value']}`"


def _runtime_context_section(report: dict[str, Any]) -> list[str]:
    """What Os runs, what is merely installed, and what rides along inside.

    The three subsections are one section because they are one argument. The
    governed interpreter is the runtime; the host interpreter is inventory; a
    runtime-bundled capability is read from the first and never the second. Split
    across the page they would read as three unrelated tables, and the reason the
    distinction exists — two interpreters on this host report the same Python
    version and bundle different SQLite builds — would be invisible.
    """
    context = report.get("runtime_context")
    if not context:
        return []

    out = ["## Runtime context — the interpreters that run this system, and what ships inside them", ""]
    out.append(
        "A governed runtime is what code in that environment actually executes under. A host interpreter is inventory: "
        "it exists on the machine, and nothing here is derived from it. Every capability version below was read "
        "inside a governed interpreter."
    )
    out.append("")

    runtimes = context.get("governed_runtimes") or []
    if runtimes:
        out.append("### Governed runtimes — one per uv project")
        out.append("")
        out.append("| project | interpreter version | implementation | venv | interpreter | status |")
        out.append("|---|---|---|---|---|---|")
        for runtime in runtimes:
            reason = _mark(_STATUS_MARK, runtime["observation_status"])
            out.append(
                f"| `{runtime['world_id']}` | `{runtime['interpreter_version'] or '—'}` | "
                f"{runtime['implementation'] or '—'} | "
                f"{'yes' if runtime['is_virtual_environment'] else '—'} | "
                f"`{runtime['interpreter_path'] or '—'}` | {reason or 'ok'} |"
            )
        out.append("")
        out.append(
            "**Declared provenance is addressed by key, never by line.** A key path survives an edit above it; "
            "a line number is a claim about a file's shape that goes stale in silence."
        )
        out.append("")
        for runtime in runtimes:
            if not runtime["declared_provenance"]:
                continue
            out.append(f"**`{runtime['world_id']}`** declares:")
            out.append("")
            for entry in runtime["declared_provenance"]:
                out.append(f"- `{entry['source']}` → `{entry['key']}` = {_provenance_value(entry)}")
            out.append("")

    inventory = context.get("host_inventory") or []
    if inventory:
        out.append("### Host inventory — installed on this machine, not the Os runtime")
        out.append("")
        out.append("| row | category | installed | probe binary resolved to | is a governed interpreter |")
        out.append("|---|---|---|---|---|")
        for entry in inventory:
            out.append(
                f"| `{entry['row_id']}` | `{entry['category']}` | `{entry['installed_version'] or '—'}` | "
                f"`{entry['resolved_probe_binary'] or '—'}` | "
                f"{'YES — CONTRADICTED' if entry['is_governed_runtime'] else 'no'} |"
            )
        out.append("")
        contradictions = [
            f"- **`{entry['row_id']}`** — {conflict}"
            for entry in inventory
            for conflict in entry["conflicting_sources"]
        ]
        if contradictions:
            out.extend(contradictions)
            out.append("")

    capabilities = context.get("embedded_capabilities") or []
    if capabilities:
        out.append("### Embedded runtime capabilities — bundled, never acquired")
        out.append("")
        out.append(
            "`runtime-bundled` is a management class, not a dependency row: nothing acquires these, and they move "
            "only when their runtime moves. Each is observed only where the repository proves it is used. The "
            "floor it is judged against is read from the repository — from the single canonical definition where "
            "one is named, otherwise from the consuming code itself — and the source is stated per capability below."
        )
        out.append("")
        out.append("| capability | provider | consumers | declared floor | project | version | bundled | conformity |")
        out.append("|---|---|---|---|---|---|---|---|")
        for capability in capabilities:
            evidence = capability["evidence"]
            floor = evidence["declared_floor"] or f"— ({evidence['floor_status']})"
            if not capability["runtime_observations"]:
                out.append(
                    f"| `{capability['capability_id']}` | `{capability['version_source']}` | "
                    f"{evidence['consumer_count']} | `{floor}` | — | — | — | not probed |"
                )
                continue
            for reading in capability["runtime_observations"]:
                mark = _mark(_WORLD_VERDICT_MARK, reading["contract_conformity"])
                reason = _mark(_STATUS_MARK, reading["observation_status"])
                out.append(
                    f"| `{capability['capability_id']}` | `{capability['version_source']}` | "
                    f"{evidence['consumer_count']} | `{floor}` | `{reading['world_id']}` | "
                    f"`{reading['version'] or '—'}` | "
                    f"{'yes' if reading['bundled_with_runtime'] else '—'} | "
                    f"{mark + (f' ({reason})' if reason else '')} |"
                )
        out.append("")

        for capability in capabilities:
            evidence = capability["evidence"]
            if not capability["probe_performed"]:
                out.append(
                    f"- **`{capability['capability_id']}`** — not probed: {capability['probe_skipped_reason']}"
                )
                continue
            provenance = evidence.get("floor_provenance")
            if provenance:
                out.append(
                    f"**`{capability['capability_id']}` — where the floor comes from "
                    "(one canonical definition):**"
                )
                out.append("")
                out.append(
                    f"- `{provenance['path']}` → `{provenance['symbol']}`"
                    + (f" (line {provenance['line']})" if provenance.get("line") else "")
                    + f" — floor `{evidence['declared_floor'] or '—'}`"
                )
                out.append(f"  - {provenance['detail']}")
                out.append("")

            sites = [site for site in evidence["contract_sites"] if site["declared_floor"]]
            if sites and not provenance:
                out.append(
                    f"**`{capability['capability_id']}` — where the floor comes from "
                    f"({len(sites)} site(s), the strictest binds):**"
                )
                out.append("")
                for site in sites:
                    out.append(f"- `{site['path']}:{site['line']}` — `{site['snippet']}` → floor `{site['declared_floor']}`")
                out.append("")
            out.append(
                f"`{capability['capability_id']}` consumer edges are counted, not listed here: "
                f"{evidence['consumer_count']} file(s) import `{capability['provider_module']}`. "
                "`latest.json` carries every path and the quoted line that proves it."
            )
            out.append("")

    return out


def _last_published(declaration: dict[str, Any]) -> str:
    """The upload date of the newest published release. A date, never an age.

    No "3 days ago", no "18 months old". An elapsed figure is a claim about now
    that the file cannot keep true — the same defect the computed report age had
    before AP-4c deleted it — and turning a date into a duration is the first
    step towards turning it into a verdict.
    """
    liveness = declaration.get("upstream_liveness")
    if liveness is None:
        return "—"
    released = liveness.get("latest_release_date")
    if not released:
        return "?"
    return f"`{released[:10]}`"


def _declaration_section(observations: list[dict[str, Any]]) -> list[str]:
    """Every direct declaration, with its upstream column. Nothing elided.

    This table is NOT lossy, and the contrast with the world table above it is
    the design. A world holds 110 packages and one line is the honest summary of
    them; a world declares 15, every one of them is a line somebody wrote and can
    change, and all 15 fit. Compressing this table would be hiding the only rows
    on the page anyone can act on.
    """
    worlds = [o for o in observations if o.get("direct_declarations") is not None]
    if not worlds:
        return []

    out = ["## Direct declarations — upstream axis", ""]
    out.append(
        "Only direct declarations are observed upstream: the lines written in each project's `pyproject.toml`. "
        "Transitive packages carry no upstream verdict at all — they are resolved to satisfy these declarations "
        "and pinned by `uv.lock`, so nothing about them is independently upgradable. Their installed state is "
        "observed above, under environment state."
    )
    out.append("")
    out.append(
        "`latest observed` is what the default index publishes as its newest stable release. It is not a target, "
        "and nothing here says a dependency ought to change."
    )
    out.append("")
    out.append(
        "`last published` is the upload date of that release, as a date and never as an age. There is no "
        "\"stale\", no \"abandoned\", no score and no elapsed figure anywhere in this section: how long is long "
        "enough is a judgement, and it is the reader's, not this report's."
    )
    out.append("")

    every = [d for o in worlds for d in (o["direct_declarations"] or [])]
    oldest = oldest_release(every)
    if oldest:
        out.append(f"Oldest newest-release across all declarations: `{oldest[0]}`, last published `{oldest[1]}`.")
        out.append("")

    for observation in sorted(worlds, key=lambda x: x["id"]):
        declarations = observation["direct_declarations"]
        if not declarations:
            continue
        behind = [d for d in declarations if d["comparison_upstream"] == "behind"]
        # A declaration the environment's origin does not install (a release's
        # `dev` group) is neither unknown nor missing; it gets its own line.
        not_expected = [d for d in declarations if d.get("expected_installed") is False]
        unknown = [
            d for d in declarations
            if d["comparison_upstream"] == "unknown" and d.get("expected_installed") is not False
        ]
        out.append(
            f"### `{observation['id']}` — {len(declarations)} direct declarations "
            f"({len(behind)} behind, {len(unknown)} unknown"
            + (f", {len(not_expected)} not installed by origin" if not_expected else "")
            + ")"
        )
        out.append("")
        out.append(
            "| package | declared in | declared | installed | latest observed | vs upstream | last published |"
        )
        out.append("|---|---|---|---|---|---|---|")
        for d in sorted(declarations, key=lambda x: (x["section"], x["name"])):
            extras = f"[{','.join(d['extras'])}]" if d["extras"] else ""
            name = f"`{d['name']}{extras}`"
            mark = _mark(_AXIS_MARK, d["comparison_upstream"])
            reason = _mark(_STATUS_MARK, d["observation_status"])
            cell = f"{mark} ({reason})" if reason else mark
            if declaration_is_ceiling(d) is True:
                cell += " · **CEILING: own declaration**"
            out.append(
                f"| {name} | {d['section']} | `{d['declared_specifier']}` | "
                f"`{d['installed_version'] or '—'}` | `{d['latest_observed_version'] or '—'}` | {cell} | "
                f"{_last_published(d)} |"
            )
        out.append("")

        capped = capped_declarations(declarations)
        if capped:
            out.append("*Capped by their own declaration — the index is not what stops these moving:*")
            out.append("")
            for d in capped:
                out.append(
                    f"- **`{d['name']}`** — installed `{d['installed_version']}`, latest observed "
                    f"`{d['latest_observed_version']}`, declared `{d['declared_specifier']}`. "
                    "The declared specifier excludes the latest published version, so this row's "
                    "ceiling is a line in this repository, not the state of the index."
                )
            out.append("")

        signalled = [d for d in declarations if (d["upstream_liveness"] or {}).get("deprecation_signals")]
        if signalled:
            out.append("*Withdrawal markers the index states — facts, not judgements:*")
            out.append("")
            for d in sorted(signalled, key=lambda x: x["name"]):
                for signal in d["upstream_liveness"]["deprecation_signals"]:
                    version = f" `{signal['version']}`" if signal.get("version") else ""
                    out.append(f"- **`{d['name']}`**{version} — `{signal['kind']}` · {signal['detail']}")
            out.append("")

        undated = [d for d in declarations if liveness_is_undated(d["upstream_liveness"])]
        if undated:
            out.append(
                "*Release dates unknown (the index attributed no upload time to any version) — "
                "which is not the same as having published none:* "
                + ", ".join(f"`{d['name']}`" for d in sorted(undated, key=lambda x: x["name"]))
            )
            out.append("")

        if not_expected:
            origin = not_expected[0].get("environment_origin") or "—"
            out.append(
                f"*Not installed by this environment's origin (`{origin}`) — expected absent, not missing:* "
                + ", ".join(f"`{d['name']}`" for d in sorted(not_expected, key=lambda x: x["name"]))
            )
            out.append("")

        if unknown:
            out.append("*Not observed, and why:*")
            out.append("")
            for d in sorted(unknown, key=lambda x: x["name"]):
                detail = d["upstream_error"] or d["upstream_note"] or "no reason recorded"
                out.append(f"- **`{d['name']}`** — `{d['observation_status']}` · {detail}")
            out.append("")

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


_WATCH_KIND_LABEL = {
    "release-threshold": "release threshold",
    "component-threshold": "embedded-component threshold",
    "transitive-retirement": "transitive retirement",
    "maturity": "maturity observation",
}


def _watchlist_section(report: dict[str, Any]) -> list[str]:
    """Declared watch conditions, rendered as declared.

    Deliberately not joined against `observations`. Printing "condition: >= 2.11.5"
    beside "installed: 2.11.4" would render a verdict without ever storing one,
    and a reader would take the juxtaposition for a finding — which is exactly
    the recommendation P1 forbids. The entries say what is being watched for; the
    drift table above already says what is installed, and connecting the two is
    the reader's judgement to make, not this renderer's.
    """
    entries: list[dict[str, Any]] = report.get("watchlist") or []
    if not entries:
        return []

    out = ["## Watchlist — conditions, not conclusions", ""]
    out.append(
        f"{len(entries)} recorded watch condition(s). Each states what would END the watch. "
        "Nothing here evaluates whether that has happened: this section is observation-only, "
        "and the manifest loader rejects any entry that carries a verdict field."
    )
    out.append("")
    out.append("| watch | subject | kind | condition ends the watch when… |")
    out.append("|---|---|---|---|")
    for entry in sorted(entries, key=lambda e: e["id"]):
        subject = f"`{entry['subject']}`" if entry.get("subject") else "— (no row)"
        kind = _WATCH_KIND_LABEL.get(entry["kind"], entry["kind"])
        out.append(f"| `{entry['id']}` | {subject} | {kind} | {entry['condition']} |")
    out.append("")
    for entry in sorted(entries, key=lambda e: e["id"]):
        out.append(f"**`{entry['id']}`** — recorded {entry['recorded']}")
        out.append("")
        out.append(f"> {' '.join(str(entry['rationale']).split())}")
        out.append("")
    return out


def _fact(value: Any) -> str:
    """A value-neutral registry fact: shown as stated, ``?`` when unknown."""
    if value is None:
        return "?"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return f"`{value}`"


def _cargo_section(observations: list[dict[str, Any]]) -> list[str]:
    """Cargo worlds beside the uv worlds, and license/yanked of the crates.io rows.

    A view of ``latest.json``, which stays authoritative. License and yanked are
    printed as facts with no marker of judgement.
    """
    worlds = [o for o in observations if o.get("cargo_state")]
    tools = [o for o in observations if o.get("crate_facts") is not None or o["row_class"] == "cargo-tool"]
    if not worlds and not tools:
        return []
    out = ["## Cargo projects and Rust rows", ""]
    for o in sorted(worlds, key=lambda x: x["id"]):
        cargo = o["cargo_state"]
        out.append(f"### `{o['id']}`")
        out.append("")
        if cargo["state"] is None:
            out.append(f"{cargo['applicability']} — {cargo['reason']}")
            out.append("")
            continue
        state = cargo["state"]
        out.append(
            f"Package `{state['package_name']}`, {len(state['direct'])} direct, {len(state['locked'])} locked "
            f"(lock v{state['lock']['version']}), toolchain `{state['toolchain']['declared']['channel']}`, "
            f"origin `{state['origin']['kind']}`."
        )
        out.append("")
        population = cargo.get("cache_population")
        if population is not None:
            if population["present"] is None:
                out.append(f"Cache population: unknown — {population['reason']}")
            else:
                out.append(
                    f"Cache population: {population['present']} in cache, {population['absent']} not in cache "
                    f"(of {population['locked_crates_io']} locked crates.io packages). The cache holds the Windows "
                    "graph only, so packages of other platforms are locked but not in cache. Never compared "
                    "with upstream."
                )
            out.append("")
        crates = cargo.get("crates")
        if crates is not None:
            out.append("| crate | kind | requirement | locked | latest | vs upstream | license | yanked |")
            out.append("|---|---|---|---|---|---|---|---|")
            for c in crates:
                name = c["name"] if not c["alias"] else f"{c['name']} (as {c['alias']})"
                kind = c["kind"] + (f", {c['target']}" if c["target"] else "")
                verdict = c["comparison"] or c["status"]
                if c["status"] != "ok":
                    verdict = f"{c['status']}: {c['reason']}"
                elif c["distance"]:
                    verdict = f"{verdict} ({c['distance']})"
                out.append(
                    f"| `{name}` | {kind} | `{c['requirement'] or '—'}` | `{c['locked'] or '—'}` | "
                    f"`{c['latest'] or '—'}` | {verdict} | {_fact(c['license'])} | {_fact(c['yanked'])} |"
                )
            out.append("")
    if tools:
        out.append("### Rust toolchain and cargo tools — registry facts of the installed version")
        out.append("")
        out.append("| id | installed | latest | vs upstream | license | yanked |")
        out.append("|---|---|---|---|---|---|")
        rust = [o for o in observations if o["id"] == "rust-toolchain"]
        for o in [*rust, *sorted(tools, key=lambda x: x["id"])]:
            facts = o.get("crate_facts") or {}
            out.append(
                f"| `{o['id']}` | `{o['installed_version'] or '—'}` | `{o['latest_observed_version'] or '—'}` | "
                f"{o['comparison_upstream']} | {_fact(facts.get('license')) if facts else '—'} | "
                f"{_fact(facts.get('yanked')) if facts else '—'} |"
            )
        out.append("")
    return out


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
        dec = _declared_cell(o)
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

    out.extend(_unjudged_section(obs))

    unoffered = [o["id"] for o in obs if winget_offer(o["upstream_note"]) == NO_UPDATE_OFFERED]
    if unoffered:
        out.append(
            f"**{NO_UPDATE_OFFERED}** ({', '.join(f'`{i}`' for i in sorted(unoffered))}): `winget upgrade` lists no "
            "offer for the package. That describes the listing only; whether a newer release exists is undetermined."
        )
        out.append("")

    # --- incomplete observations -----------------------------------------
    incomplete = [o for o in obs if o["observation_status"] != "ok" and o["id"] not in unoffered]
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

    # --- cargo worlds and the Rust rows ------------------------------------
    out.extend(_cargo_section(obs))

    # --- runtime context: governed vs host, and what rides inside ---------
    out.extend(_runtime_context_section(report))

    # --- direct declarations, upstream axis -------------------------------
    out.extend(_declaration_section(obs))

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

    # --- watchlist: declared questions, never answers ---------------------
    out.extend(_watchlist_section(report))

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
