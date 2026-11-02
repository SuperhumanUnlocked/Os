"""Dated snapshots of the report's totals and the change since the last one.

A snapshot is the compact, versioned trace of one report run: per world, per
pytest world and for the system, the counts a before/after reads (cases, test
functions, test lines, Hinweis, runtime) plus the identity they were measured
at. `latest.json` is replaced on every run and is not versioned; the snapshots
are, so a before/after is read off the tool rather than off a hand-kept table.

A snapshot is OBSERVED when a report run wrote it and DECLARED when it was
seeded from a committed baseline document; the comparison names which.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import observe

SCHEMA = "gepetto-test-justification-snapshot-v1"
SNAPSHOT_DIR = "snapshots"
OBSERVED, DECLARED = "OBSERVED", "DECLARED"
METRICS = ("cases", "functions", "test_lines", "hinweis_1_2_modules", "runtime_seconds")
UNKNOWN = "UNKNOWN"


def devinfra_revision(root: Path) -> str | None:
    """The DevInfra revision the observed worktree has activated, or None."""
    try:
        return observe.git(root, "config", "--get", "gepetto.devinfraRevision").strip() or None
    except observe.ObservationError:
        return None


def _value(f: dict | None):
    return None if f is None else f.get("value")


def _block(group: dict, functions: int | None, functions_unknown: str | None) -> dict:
    lines = _value(group["test_lines_py"])
    hinweis = _value(group["hinweis"])
    out = {
        "modules": _value(group["modules"]),
        "cases": _value(group["cases"]),
        "functions": functions,
        "test_lines": None if lines is None else {k: lines[k] for k in ("lines", "code", "comment", "blank", "files")},
        "hinweis": hinweis,
        "runtime_seconds": _value(group["execution_cost_seconds"]),
    }
    unknown = {name: group[key]["unknown"] for name, key in (
        ("cases", "cases"), ("test_lines", "test_lines_py"), ("hinweis", "hinweis"),
        ("runtime_seconds", "execution_cost_seconds")) if group[key].get("value") is None and group[key].get("unknown")}
    if functions is None:
        unknown["functions"] = functions_unknown
    if unknown:
        out["unknown"] = unknown
    return out


def _functions(rows: list[dict]) -> dict[str | None, tuple[int | None, str | None]]:
    """Test functions per world and for the system (key None), from the suspicion scan.

    Node tests are not Python and have no functions in this sense; a Python
    module the scan could not read makes its world's count UNKNOWN, never short.
    """
    totals: dict[str | None, int] = {}
    missing: dict[str | None, list[str]] = {}
    for row in rows:
        if row["pytest_world"] == "node":
            continue
        of = row["facts"]["never_fail_suspicion"].get("of_functions")
        for key in (row["world"], None):
            if of is None:
                missing.setdefault(key, []).append(row["module"])
            else:
                totals[key] = totals.get(key, 0) + of
    out: dict[str | None, tuple[int | None, str | None]] = {}
    for key in set(totals) | set(missing):
        if key in missing:
            out[key] = (None, f"{len(missing[key])} modules not scanned, e.g. {missing[key][0]}")
        else:
            out[key] = (totals[key], None)
    return out


def compact(report: dict, devinfra: str | None) -> dict:
    """The snapshot of one report: identity plus per-scope totals."""
    functions = _functions(report["rows"])
    source = report["source"]
    timing = (report["coverage"]["archive"].get("timing_run") or {})
    system = _block(report["system"], *functions.get(None, (None, "no Python test module")))
    if system["runtime_seconds"] is not None:
        system["runtime_run"] = timing.get("run_id")
        system["runtime_target"] = timing.get("target_tip")
        timed, planned = timing.get("timed_batches", 0), timing.get("planned_batches", 0)
        if timed < planned:
            # A run that stopped early has a span, but not the T3's; comparing it
            # with a complete one would read as a saving that never happened.
            system["runtime_seconds"] = None
            system.setdefault("unknown", {})["runtime_seconds"] = (
                f"run {timing.get('run_id')} timed {timed} of {planned} planned batches")
    collection = report["inputs"].get("collection") or {}
    return {
        "schema": SCHEMA,
        "provenance": OBSERVED,
        "taken_at": report["generated_at"],
        "identity": {
            "product_head": source["head"],
            "devinfra_revision": devinfra,
            "worktree_clean": source["dirty_entries_before"] == 0,
        },
        "system": system,
        "pytest_worlds": {name: {"cases": None if c["unknown"] else c["nodes"]} for name, c in sorted(collection.items())},
        "worlds": {name: _block(group, *functions.get(name, (None, "no Python test module")))
                   for name, group in report["worlds"].items()},
    }


def filename(snapshot: dict) -> str:
    """`<YYYYMMDD-HHMM>-<product-sha12>-<devinfra-rev12>.json`; names sort by time."""
    stamp = snapshot["taken_at"][:16].replace("-", "").replace("T", "-").replace(":", "")
    identity = snapshot["identity"]
    return f"{stamp}-{identity['product_head'][:12]}-{(identity['devinfra_revision'] or 'none')[:12]}.json"


def dumps(snapshot: dict) -> str:
    return json.dumps(snapshot, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def load(directory: Path) -> tuple[dict[str, dict], list[str]]:
    """Every readable snapshot by file name, and the names that are not one."""
    found: dict[str, dict] = {}
    unreadable: list[str] = []
    if not directory.is_dir():
        return found, unreadable
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            unreadable.append(path.name)
            continue
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            unreadable.append(path.name)
            continue
        found[path.name] = data
    return found, unreadable


def _identity(snapshot: dict) -> tuple:
    i = snapshot["identity"]
    return i["product_head"], i["devinfra_revision"], i["worktree_clean"]


def previous(snapshots: dict[str, dict], current: dict) -> str | None:
    """The newest snapshot measured at a different identity than `current`.

    A re-run at the same identity measures nothing new, so comparing with it
    would always read as "no change".
    """
    for name in sorted(snapshots, reverse=True):
        if _identity(snapshots[name]) != _identity(current):
            return name
    return None


def _metric(block: dict | None, metric: str):
    if block is None:
        return None
    if metric == "test_lines":
        return None if block.get("test_lines") is None else block["test_lines"]["lines"]
    if metric == "hinweis_1_2_modules":
        h = block.get("hinweis")
        return None if h is None else h.get("1", 0) + h.get("2", 0)
    return block.get(metric)


def _scopes(snapshot: dict) -> dict[str, dict]:
    return {"System": snapshot.get("system"),
            **{f"pytest {n}": b for n, b in (snapshot.get("pytest_worlds") or {}).items()},
            **{f"Welt {n}": b for n, b in (snapshot.get("worlds") or {}).items()}}


def compare(snapshots: dict[str, dict], unreadable: list[str], name: str, current: dict) -> dict:
    """The `history` block of the report: which snapshots, and before/after/delta per scope."""
    earlier = {k: v for k, v in snapshots.items() if k != name}
    prev_name = previous(earlier, current)
    out = {"snapshot": name, "previous": prev_name, "unreadable": unreadable}
    if prev_name is None:
        out["reason"] = "no earlier snapshot with a different identity"
        return out
    prev = earlier[prev_name]
    out["previous_provenance"] = prev.get("provenance")
    out["previous_identity"] = prev["identity"]
    before, after = _scopes(prev), _scopes(current)
    rows = []
    for scope in [*after, *(s for s in before if s not in after)]:
        cells = {}
        for metric in METRICS:
            b, a = _metric(before.get(scope), metric), _metric(after.get(scope), metric)
            if b is None and a is None:
                continue
            delta = None if b is None or a is None else round(a - b, 3)
            cells[metric] = {"before": b, "after": a, "delta": delta}
        if cells:
            rows.append({"scope": scope, "metrics": cells})
    out["rows"] = rows
    return out


def _n(value) -> str:
    if value is None:
        return UNKNOWN
    if isinstance(value, float):
        return f"{value:,.1f}"
    return f"{value:,}"


def _cell(cell: dict | None) -> str:
    if cell is None:
        return ""
    delta = cell["delta"]
    sign = "" if delta is None else ("+" if delta > 0 else "")
    return f"{_n(cell['before'])} → {_n(cell['after'])}" + ("" if delta is None else f" ({sign}{_n(delta)})")


def _changed(row: dict) -> bool:
    """A Δ other than 0, or a value that is known on one side only."""
    return any(cell["delta"] != 0 for cell in row["metrics"].values())


def render(block: dict, changed_only: bool = False) -> list[str]:
    """The comparison table; `changed_only` keeps the System row and the rows with a change."""
    out = ["## Veränderung seit dem letzten Schnappschuss", ""]
    if block["previous"] is None:
        out += [f"Kein Vergleich: {block['reason']}. Dieser Lauf ist Schnappschuss `{block['snapshot']}`.", ""]
        return out
    ident = block["previous_identity"]
    seeded = " (gesetzt aus der Baseline, nicht gemessen)" if block.get("previous_provenance") == DECLARED else ""
    out += [f"Vorher `{block['previous']}` · Provenienz {block.get('previous_provenance')}{seeded} · "
            f"Produkt `{ident['product_head'][:12]}`, DevInfra `{(ident['devinfra_revision'] or UNKNOWN)[:12]}`. "
            f"Nachher `{block['snapshot']}`. Zelle: vorher → nachher (Δ); leer = in keinem der beiden gezählt."
            + (" Nur Bereiche mit einer Änderung; System immer." if changed_only else ""), "",
            "| Bereich | Fälle | Testfunktionen | Testzeilen .py | Module mit Hinweis 1+2 | Laufzeit s |",
            "|---|---|---|---|---|---|"]
    for row in block["rows"]:
        if changed_only and row["scope"] != "System" and not _changed(row):
            continue
        m = row["metrics"]
        out.append(f"| {row['scope']} | " + " | ".join(_cell(m.get(k)) for k in METRICS) + " |")
    if block["unreadable"]:
        out += ["", f"Nicht lesbare Schnappschüsse: {', '.join(block['unreadable'])}"]
    return out + [""]
