"""The markdown view of `latest.json`: lossy by design, and it says so."""

from __future__ import annotations

from . import history

UNKNOWN = "UNKNOWN"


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


def _group_table(title: str, groups: dict[str, dict]) -> list[str]:
    out = [f"## {title}", "",
           "| | Module | Fälle | Testzeilen .py (Code/Komm./Leer) | Prod.-Zeilen | Test/Code | Komm./Code Test | Kosten s | Frequenz |",
           "|---|---|---|---|---|---|---|---|---|"]
    for name, g in groups.items():
        out.append(f"| {name} | {_v(g['modules'])} | {_v(g['cases'])} | {_lines(g['test_lines_py'])} | "
                   f"{_v(g['production_lines'], 'lines')} | {_v(g['test_code_ratio'])} | "
                   f"{_v(g['comment_code_ratio_tests'])} | {_v(g['execution_cost_seconds'])} | {_freq(g['execution_frequency'])} |")
    return out + [""]


def _short(node: str) -> str:
    """`Gepetto/A/tests/test_x.py::f` -> `test_x.py`, the part a reader recognises."""
    return node.split("::")[0].rsplit("/", 1)[-1]


def _target_name(target: str) -> str:
    path, _, name = target.partition("::")
    return f"{name} ({path.rsplit('/', 1)[-1]})"


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def why(facts: dict, module: str = "") -> list[str]:
    """The Hinweis signals of one module, in words a non-programmer can follow."""
    out = []
    nf = facts["never_fail_suspicion"]
    if nf.get("value"):
        reasons = [r for f in nf["functions"] for r in f["reasons"]]
        parts = [f"{reasons.count(code)} {text}" for code, text in (
            ("NO_ASSERTION", "ohne jede Prüfung"), ("TAUTOLOGY", "mit einer Prüfung, die immer stimmt"),
            ("CONSTANT", "die nur feste Werte vergleichen"), ("CATCH_ALL", "die jeden Fehler abfangen"))
            if reasons.count(code)]
        verb = "kann" if nf["value"] == 1 else "können"
        out.append(f"{nf['value']} von {nf['of_functions']} Testfunktionen {verb} kaum scheitern ({', '.join(parts)})")
    dup = facts["duplicate_suspicion"]
    if dup.get("value"):
        same = sum(1 for d in dup["functions"] if d["kind"] == "IDENTICAL_BODY")
        own = _short(module)
        partners = sorted({"derselben Datei" if _short(p) == own and p.startswith(module + "::") else _short(p)
                           for d in dup["functions"] for p in d["partners"]})
        verb = "prüft" if dup["value"] == 1 else "prüfen"
        text = f"{_n(dup['value'], 'Testfunktion', 'Testfunktionen')} {verb} dasselbe wie ein anderer Test"
        if same:
            text += f" ({same} davon wortgleich)"
        out.append(text + f", z. B. in {', '.join(partners[:3])}")
    series = facts["example_series"]
    if series.get("value"):
        top = series["series"][0]
        out.append(f"Beispielreihe: {top['functions']} Testfunktionen rufen {_target_name(top['targets'][0])} "
                   f"gleich auf, nur mit anderen Werten" + (f" (+{_n(series['value'] - 1, 'weitere Reihe', 'weitere Reihen')})"
                                                           if series["value"] > 1 else ""))
    if facts["empty_reach"].get("value"):
        out.append("erreicht keinen Produktionscode; prüft eher Werkzeuge, Kataloge oder Texte")
    return out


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
        "Lossy view of `latest.json` (the complete record, with every UNKNOWN reason and subject target). "
        "Facts only: no verdicts. Provenance: OBSERVED measured now · DERIVED computed · "
        "DECLARED import map · DISPOSITION human (empty).",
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
    if "history" in report:
        out += history.render(report["history"])
    rows = {r["module"]: r for r in report["rows"]}
    out += ["## Wo zuerst hinschauen", "",
            "Die Module mit dem höchsten Hinweis (0 bis 3). Ein Hinweis zeigt nur, wo ein Mensch zuerst "
            "nachsehen kann; er sagt nicht, dass ein Test falsch oder überflüssig ist. Je ein Punkt für: "
            "Tests, die kaum scheitern können · Tests, die dasselbe prüfen wie andere · eine Beispielreihe · "
            "kein erreichter Produktionscode (höchstens 3).", "",
            "| # | Modul | Hinweis | Warum |", "|---|---|---|---|"]
    for i, item in enumerate(report["look_first"], 1):
        out.append(f"| {i} | {item['module']} | {item['hinweis']} | "
                   f"{' · '.join(why(rows[item['module']]['facts'], item['module']))} |")
    out += ["", "## Hinweis und Reichweite je Welt", "",
            "| Welt | Module | Hinweis 0/1/2/3/UNKNOWN | Module mit Hinweis 2-3 | Kaum scheiternde Funktionen | "
            "Doppelt-Verdacht Funktionen | Beispielreihen | Ohne Reichweite | Unerreichte Produktionsdateien |",
            "|---|---|---|---|---|---|---|---|---|"]
    for name, g in [*report["worlds"].items(), ("System", report["system"])]:
        h = g["hinweis"]["value"]
        holes = g["unreached_production_files"]
        out.append(f"| {name} | {_v(g['modules'])} | {'/'.join(str(h.get(k, 0)) for k in ('0', '1', '2', '3', 'UNKNOWN'))} | "
                   f"{_v(g['hinweis_2_3_modules'])} | {_v(g['never_fail_suspicion'])} | "
                   f"{_v(g['duplicate_suspicion'])} | {_v(g['example_series'])} | {_v(g['empty_reach_modules'])} | "
                   f"{_v(holes)}" + ("" if holes["value"] is None else f" von {holes['of_files']}") + " |")
    out.append("")
    out += _group_table("Welten", report["worlds"])
    out += _group_table("Owner-Ordner", report["owners"])
    out += ["## Module", "",
            "| Modul | Gegenstand | Fälle | Zeilen (Code/Komm./Leer) | Prod. erreicht | Test/Code | Komm./Code | Kosten s | "
            "Frequenz | Reichweite Dateien | Kaum scheiternd | Doppelt | Reihen | Hinweis |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in report["rows"]:
        f = r["facts"]
        out.append(f"| {r['module']} | {_v(f['gegenstand'])} | {_v(f['cases'])} | {_lines(f['lines'])} | "
                   f"{_v(f['production_loc'])} | {_v(f['test_code_ratio'])} | {_v(f['comment_code_ratio'])} | "
                   f"{_v(f['execution_cost_seconds'])} | {_freq(f['execution_frequency'])} | {_v(f['reach'])} | "
                   f"{_v(f['never_fail_suspicion'])} | {_v(f['duplicate_suspicion'])} | {_v(f['example_series'])} | "
                   f"{_v(f['hinweis'])} |")
    out += ["", "## Unerreichte Produktionsdateien", "",
            "Produktionsdateien mit Code, die kein Testmodul erreicht (Dateiebene, nicht Zeilen).", ""]
    holes = report["system"]["unreached_production_files"]
    if holes["value"] is None:
        out.append(f"UNKNOWN: {holes['unknown']}")
    else:
        for name, g in report["owners"].items():
            files = g["unreached_production_files"].get("files") or []
            if files:
                out.append(f"- **{name}** ({len(files)}): " + ", ".join(f"`{f['file']}` ({f['code']})" for f in files))
    cov = report["coverage"]
    out += ["", "## UNKNOWN", "",
            f"- Facts UNKNOWN per column: {cov['unknown_facts_per_column']}",
            f"- Collection: {cov['collection_unknown'] or 'complete'}",
            f"- Import map: {cov['import_map']}",
            f"- Unclassifiable files: {cov['unclassifiable_files'] or 'none'}", ""]
    if "cohort" in report:
        c = report["cohort"]
        out += ["## Cohort", "", f"- Modules: {', '.join(c['selection'])}",
                f"- Cases: {_v(c['cases'])} · lines: {_lines(c['lines'])} in {c['lines']['value']['files']} files", ""]
    return "\n".join(out)
