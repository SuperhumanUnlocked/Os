"""The markdown view of `latest.json`: lossy by design, and it says so."""

from __future__ import annotations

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
    out += _group_table("Welten", report["worlds"])
    out += _group_table("Owner-Ordner", report["owners"])
    out += ["## Module", "",
            "| Modul | Gegenstand | Fälle | Zeilen (Code/Komm./Leer) | Prod. erreicht | Test/Code | Komm./Code | Kosten s | Frequenz |",
            "|---|---|---|---|---|---|---|---|---|"]
    for r in report["rows"]:
        f = r["facts"]
        out.append(f"| {r['module']} | {_v(f['gegenstand'])} | {_v(f['cases'])} | {_lines(f['lines'])} | "
                   f"{_v(f['production_loc'])} | {_v(f['test_code_ratio'])} | {_v(f['comment_code_ratio'])} | "
                   f"{_v(f['execution_cost_seconds'])} | {_freq(f['execution_frequency'])} |")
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
