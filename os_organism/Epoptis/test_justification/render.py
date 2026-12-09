"""The markdown view of `latest.json`: lossy by design, and it says so."""

from __future__ import annotations

from . import history

UNKNOWN = "UNKNOWN"

# Auffälligkeiten: sizes and thresholds of the md view (latest.json is never cut).
# Most rows one signal table shows; the rest are counted in a closing line.
TOP_N = 10
# Rows taken from each end of the per-world Test/Code ranking.
WORLD_ENDS = 5
# A world enters the Test/Code ranking only with at least this many cases.
WORLD_MIN_CASES = 20
# A comment/code ratio stands out above this multiple of the system ratio of its kind.
COMMENT_RATIO_FACTOR = 2
# The subject a module is expected to have; every other one is listed.
PRODUCT_SUBJECT = "Produktcode"


def _v(f: dict | None, key: str | None = None) -> str:
    if f is None or f.get("value") is None:
        return UNKNOWN
    value = f["value"]
    if key is not None:
        value = value.get(key)
    if isinstance(value, float):
        return f"{value:,.3f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    return str(value)


def _freq(f: dict) -> str:
    return UNKNOWN if f.get("value") is None else f"{f['value']}/{f['of_plans']}"


def _lines(f: dict) -> str:
    v = f.get("value")
    return UNKNOWN if v is None else f"{v['lines']:,} ({v['code']:,}/{v['comment']:,}/{v['blank']:,})"


# A disposition fact nobody has recorded yet; recorded values print as they are.
NOT_RECORDED = "·"


def _risk(f: dict) -> str:
    return NOT_RECORDED if f.get("value") is None else f["value"]


def _catch(f: dict) -> str:
    """✓ with the number of named faults the module has been shown to detect."""
    return f"✓ {len(f['value'])}" if f.get("value") else NOT_RECORDED


def _disposition_cells(r: dict) -> str:
    facts = r["facts"]
    return f"{_risk(facts['severity'])} | {_risk(facts['likelihood'])} | {_catch(facts['real_catch'])}"


DISPOSITION_HEADER = ["S", "L", "Real catch"]


def _num(f: dict | None) -> float:
    """Sort key of a fact: its value, UNKNOWN last."""
    value = None if f is None else f.get("value")
    return -1.0 if value is None else float(value)


def _table(title: str, intro: str, header: list[str], rows: list[str], hidden: int = 0) -> list[str]:
    """One signal: omitted entirely when it has no row."""
    if not rows:
        return []
    out = [f"### {title}", ""]
    if intro:
        out += [intro, ""]
    out += ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *rows]
    if hidden:
        out += ["", f"… und {hidden} weitere (`latest.json`)."]
    return out + [""]


def _top(items: list, key, limit: int = TOP_N) -> tuple[list, int]:
    ranked = sorted(items, key=key)
    return ranked[:limit], max(0, len(ranked) - limit)


def _by_cases_key(r: dict) -> tuple:
    return -_num(r["facts"]["cases"]), r["module"]


def _unreached(report: dict) -> list[str]:
    holes = report["system"]["unreached_production_files"]
    if holes["value"] is None:
        return ["### Unerreichte Produktionsdateien", "", f"UNKNOWN: {holes['unknown']}", ""]
    rows = [f"| `{f['file']}` | {f['code']:,} | {name} |"
            for name, g in report["owners"].items() for f in g["unreached_production_files"].get("files") or []]
    return _table("Unerreichte Produktionsdateien", "Produktionsdateien mit Code, die kein Testmodul erreicht "
                  "(Dateiebene, nicht Zeilen).", ["Datei", "Code-Zeilen", "Owner-Ordner"], rows)


def _subjects(rows: list[dict]) -> list[str]:
    odd = [r for r in rows if r["facts"]["gegenstand"].get("value") != PRODUCT_SUBJECT]
    shown, hidden = _top(odd, _by_cases_key)
    return _table(f"Gegenstand ≠ {PRODUCT_SUBJECT}", "Module, deren Gegenstand nicht Produktcode ist, nach Fällen.",
                  ["Modul", "Gegenstand", "Fälle", *DISPOSITION_HEADER],
                  [f"| {r['module']} | {_v(r['facts']['gegenstand'])} | {_v(r['facts']['cases'])} | "
                   f"{_disposition_cells(r)} |" for r in shown],
                  hidden)


def _by_cases(rows: list[dict]) -> list[str]:
    shown, _ = _top(rows, _by_cases_key)
    return _table(f"Top {TOP_N} Module nach Fällen", "",
                  ["Modul", "Fälle", "Zeilen (Code/Komm./Leer)", "Kosten s", *DISPOSITION_HEADER],
                  [f"| {r['module']} | {_v(r['facts']['cases'])} | {_lines(r['facts']['lines'])} | "
                   f"{_v(r['facts']['execution_cost_seconds'])} | {_disposition_cells(r)} |" for r in shown])


def _by_cost(rows: list[dict]) -> list[str]:
    known = [r for r in rows if r["facts"]["execution_cost_seconds"].get("value") is not None]
    shown, _ = _top(known, lambda r: (-_num(r["facts"]["execution_cost_seconds"]), r["module"]))
    return _table(f"Top {TOP_N} Module nach Ausführungszeit",
                  f"Nur Module mit bekannten Kosten ({len(known)} von {len(rows)}).", ["Modul", "Kosten s", "Fälle"],
                  [f"| {r['module']} | {_v(r['facts']['execution_cost_seconds'])} | {_v(r['facts']['cases'])} |"
                   for r in shown])


def _comment_ratios(report: dict) -> list[str]:
    out = []
    system = report["system"]
    if system["comment_code_ratio_tests"].get("value") is not None:
        limit = COMMENT_RATIO_FACTOR * system["comment_code_ratio_tests"]["value"]
        high = [r for r in report["rows"] if _num(r["facts"]["comment_code_ratio"]) > limit]
        shown, hidden = _top(high, lambda r: (-_num(r["facts"]["comment_code_ratio"]), r["module"]))
        out += _table(f"Komm./Code Tests über {COMMENT_RATIO_FACTOR} × Systemwert "
                      f"({_v(system['comment_code_ratio_tests'])})", "",
                      ["Modul", "Komm./Code", "Zeilen (Code/Komm./Leer)"],
                      [f"| {r['module']} | {_v(r['facts']['comment_code_ratio'])} | {_lines(r['facts']['lines'])} |"
                       for r in shown], hidden)
    if system["comment_code_ratio_production"].get("value") is not None:
        limit = COMMENT_RATIO_FACTOR * system["comment_code_ratio_production"]["value"]
        high = [(n, g) for n, g in report["owners"].items() if _num(g["comment_code_ratio_production"]) > limit]
        shown, hidden = _top(high, lambda item: (-_num(item[1]["comment_code_ratio_production"]), item[0]))
        out += _table(f"Komm./Code Produktion über {COMMENT_RATIO_FACTOR} × Systemwert "
                      f"({_v(system['comment_code_ratio_production'])})",
                      "Je Owner-Ordner; `latest.json` führt Produktionszeilen nicht je Datei.",
                      ["Owner-Ordner", "Komm./Code", "Prod.-Zeilen (Code/Komm./Leer)"],
                      [f"| {n} | {_v(g['comment_code_ratio_production'])} | {_lines(g['production_lines'])} |"
                       for n, g in shown], hidden)
    return out


def _share(f: dict) -> str:
    """`value/of_functions` for a function-level hint, `0` when it found nothing."""
    if not f.get("value") or f.get("of_functions") is None:
        return _v(f)
    return f"{f['value']}/{f['of_functions']}"


def _suspicions(rows: list[dict]) -> list[str]:
    hinted = [r for r in rows if any(r["facts"][k].get("value") for k in
                                     ("never_fail_suspicion", "duplicate_suspicion", "example_series"))]
    shown, hidden = _top(hinted, _by_cases_key)
    return _table("Verdachtshinweise", "Module mit mindestens einem Hinweis, nach Fällen. Kaum scheiternd und "
                  "Doppelt: Funktionen von allen; Reihen: Anzahl Beispielreihen. Ein Hinweis zeigt nur, wo ein "
                  "Mensch zuerst nachsehen kann; er sagt nicht, dass ein Test falsch ist.",
                  ["Modul", "Fälle", "Kaum scheiternd", "Doppelt", "Reihen"],
                  [f"| {r['module']} | {_v(r['facts']['cases'])} | {_share(r['facts']['never_fail_suspicion'])} | "
                   f"{_share(r['facts']['duplicate_suspicion'])} | {_v(r['facts']['example_series'])} |"
                   for r in shown], hidden)


def _world_ratios(report: dict) -> list[str]:
    worlds = [(n, g) for n, g in report["worlds"].items()
              if _num(g["cases"]) >= WORLD_MIN_CASES and g["test_code_ratio"].get("value") is not None]
    ranked = sorted(worlds, key=lambda item: (-_num(item[1]["test_code_ratio"]), item[0]))
    rows = [f"| {n} | {_v(g['test_code_ratio'])} | {_v(g['cases'])} | {_v(g['test_lines_py'], 'lines')} | "
            f"{_v(g['production_lines'], 'lines')} |" for n, g in ranked]
    if len(rows) > 2 * WORLD_ENDS:
        rows = rows[:WORLD_ENDS] + ["| … | | | | |"] + rows[-WORLD_ENDS:]
    return _table(f"Test/Code je Welt (höchste und niedrigste {WORLD_ENDS})",
                  f"Welten mit mindestens {WORLD_MIN_CASES} Fällen.",
                  ["Welt", "Test/Code", "Fälle", "Testzeilen .py", "Prod.-Zeilen"], rows)


def auffaelligkeiten(report: dict) -> list[str]:
    """Only what stands out, one short table per signal; an empty signal is left out."""
    rows = report["rows"]
    return ["## Auffälligkeiten", "", *_unreached(report), *_subjects(rows), *_by_cases(rows), *_by_cost(rows),
            *_comment_ratios(report), *_suspicions(rows), *_world_ratios(report)]


def render_markdown(report: dict) -> str:
    src = report["source"]
    s = report["system"]
    archive = report["coverage"]["archive"]
    out = [
        "# Test Justification Report (Epoptis pilot)",
        "",
        f"Generated {report['generated_at']} · product `{src['head'][:12]}` on `{src['branch']}` · "
        f"worktree unchanged: {src['worktree_unchanged']} · run {report['run']['duration_seconds']} s",
        "",
        "Lossy view of `latest.json`, which alone holds the complete record: every module, world and owner "
        "table, every UNKNOWN reason and subject target. "
        "Facts only: no verdicts. Provenance: OBSERVED measured now · DERIVED computed · "
        "DECLARED import map · DISPOSITION human, from `disposition.json` (S severity, L likelihood, "
        "Real catch = named faults shown detected; · not recorded).",
        "",
        "## System",
        "",
        "| Kennzahl | Wert | Provenienz |",
        "|---|---|---|",
        f"| Testmodule | {_v(s['modules'])} (davon node {s['modules']['node_test_modules']}) | OBSERVED |",
        f"| Testfälle gesammelt | {_v(s['cases'])} | OBSERVED |",
        f"| Testzeilen .py (Code/Komm./Leer) | {_lines(s['test_lines_py'])} in {s['test_lines_py']['value']['files']} Dateien | OBSERVED |",
        f"| Testzeilen andere | {_v(s['test_lines_other'], 'lines')} in {s['test_lines_other']['value']['files']} Dateien | OBSERVED |",
        f"| Produktionszeilen .py (Code/Komm./Leer) | {_lines(s['production_lines'])} in {s['production_lines']['value']['files']} Dateien | OBSERVED |",
        f"| Test/Code (Zeilen · nur Code) | {_v(s['test_code_ratio'])} · {_v(s['test_code_ratio_code_only'])} | DERIVED |",
        f"| Komm./Code Test · Produktion | {_v(s['comment_code_ratio_tests'])} · {_v(s['comment_code_ratio_production'])} | DERIVED |",
        f"| Ausführungskosten (letzter T3, Spanne) s | {_v(s['execution_cost_seconds'])} | OBSERVED |",
        f"| Ausführungsfrequenz (archivierte Pläne) | {_freq(s['execution_frequency'])} | OBSERVED |",
        f"| Gegenstand (Module) | {_v(s['gegenstand'])} | DERIVED |",
        "",
        f"Archive: {archive.get('plans_read', 0)} plans {archive.get('plan_gates', {})}, window {archive.get('plan_window')}; "
        f"timing run {(archive.get('timing_run') or {}).get('run_id', UNKNOWN)} "
        f"(target {(archive.get('timing_run') or {}).get('target_tip', UNKNOWN)}). "
        f"{archive.get('timing_unknown') or ''}",
        "",
    ]
    out += auffaelligkeiten(report)
    if "history" in report:
        out += history.render(report["history"], changed_only=True)
    cov = report["coverage"]
    out += ["## UNKNOWN", "",
            f"- Facts UNKNOWN per column: {cov['unknown_facts_per_column']}",
            f"- Collection: {cov['collection_unknown'] or 'complete'}",
            f"- Import map: {cov['import_map']}",
            f"- Unclassifiable files: {cov['unclassifiable_files'] or 'none'}", ""]
    if "cohort" in report:
        c = report["cohort"]
        out += ["## Cohort", "", f"- Modules: {', '.join(c['selection'])}",
                f"- Cases: {_v(c['cases'])} · lines: {_lines(c['lines'])} in {c['lines']['value']['files']} files", ""]
    return "\n".join(out)
