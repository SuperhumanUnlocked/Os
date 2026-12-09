"""Build, check and write the Test Justification Report; `python -m` entry point.

Observation only: no verdicts, no recommendations, no gate runs. Every fact
carries its provenance; a fact that cannot be stated carries `value: null`
and the reason in `unknown`, never a zero.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import archives, history, lines, observe, suspicion
from .render import render_markdown

SCHEMA = "gepetto-test-justification-v2"
OBSERVED, DERIVED, DECLARED, DISPOSITION = "OBSERVED", "DERIVED", "DECLARED", "DISPOSITION"
PROVENANCE = {
    OBSERVED: "measured now from product bytes, the collection or the run archive",
    DERIVED: "computed from other facts in this report",
    DECLARED: "read from a committed declaration (the import map)",
    DISPOSITION: "a human ruling; empty until one is recorded",
}
MODULE_ROOT = Path(__file__).resolve().parent
DEFAULT_PRODUCT_ROOT = MODULE_ROOT.parents[2]
DEFAULT_REPORTS_DIR = MODULE_ROOT.parent / "dependency_reporting" / "reports" / "test_justification"
COLLECT_TIMEOUT = 900.0
SUSPICION_COLUMNS = ("never_fail_suspicion", "duplicate_suspicion", "example_series")
HINWEIS_MAX = 3
LOOK_FIRST = 20
STALE_MAP = "module changed since HEAD and absent from the import map, which may not list it yet"
# Human-maintained risk facts per test module, read as data and never computed here.
DISPOSITION_FILE = "os_organism/Epoptis/test_justification/disposition.json"
DISPOSITION_SCHEMA = "gepetto-test-justification-disposition-v1"
RISK_LEVELS = ("H", "M", "L")
NO_DISPOSITION = "no disposition"

EXIT_OK, EXIT_USAGE, EXIT_INVARIANT, EXIT_OUTPUT_REFUSED = 0, 2, 3, 4


def fact(provenance: str, value, unknown: str | None = None, **extra) -> dict:
    out = {"provenance": provenance, "value": value}
    if value is None and unknown:
        out["unknown"] = unknown
    out.update(extra)
    return out


def ratio(numerator: int | None, denominator: int | None, what: str) -> dict:
    if numerator is None or not denominator:
        return fact(DERIVED, None, f"{what}: denominator is zero or unknown")
    return fact(DERIVED, round(numerator / denominator, 3))


class Inputs:
    """Everything the report reads, gathered once so the build itself is pure."""

    def __init__(self, root: Path, tracked: list[str], read, collections: dict[str, observe.Collection] | None,
                 consumer_map: bytes | None, archive: archives.Archive | None, dirty: frozenset[str] = frozenset(),
                 disposition: bytes | None = None):
        self.root = root
        self.dirty = dirty
        self.tracked = tracked
        self.read = read
        self.collections = collections
        self.consumer_map = consumer_map
        self.archive = archive
        self.disposition = disposition


def _risk(entry: dict, key: str) -> dict:
    value = entry.get(key)
    if value is None:
        return fact(DISPOSITION, None, f"no {key} recorded")
    if value not in RISK_LEVELS:
        return fact(DISPOSITION, None, f"{key} {value!r} is not one of {'/'.join(RISK_LEVELS)}")
    return fact(DISPOSITION, value)


def _real_catch(entry: dict) -> dict:
    value = entry.get("real_catch", [])
    if not isinstance(value, list) or not all(
            isinstance(c, dict) and set(c) == {"fault", "test"} and all(isinstance(v, str) and v for v in c.values())
            for c in value):
        return fact(DISPOSITION, None, "real_catch is not a list of {fault, test}")
    return fact(DISPOSITION, [dict(c) for c in value])


def dispositions(raw: bytes | None, modules: list[str]) -> tuple[dict[str, dict], dict]:
    """Per module: severity, likelihood and real_catch as recorded by a human.

    A module the file does not name carries null with "no disposition"; a path
    the file names that is no test module here is listed in the coverage block,
    never dropped.
    """
    unreadable = None
    entries: dict = {}
    if raw is None:
        unreadable = f"{DISPOSITION_FILE} absent"
    else:
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or data.get("schema") != DISPOSITION_SCHEMA \
                    or not isinstance(data.get("modules"), dict) \
                    or not all(isinstance(e, dict) for e in data["modules"].values()):
                raise ValueError(f"not schema {DISPOSITION_SCHEMA}")
            entries = data["modules"]
        except (UnicodeDecodeError, ValueError) as error:
            unreadable = f"{DISPOSITION_FILE} not readable: {error}"
    per_module = {}
    for module in modules:
        if unreadable or module not in entries:
            reason = unreadable or NO_DISPOSITION
            per_module[module] = {key: fact(DISPOSITION, None, reason)
                                  for key in ("severity", "likelihood", "real_catch")}
        else:
            entry = entries[module]
            per_module[module] = {"severity": _risk(entry, "severity"), "likelihood": _risk(entry, "likelihood"),
                                  "real_catch": _real_catch(entry)}
    known = set(modules)
    unmatched = [{"module": path, "unknown": "not a test module of this tree"}
                 for path in sorted(entries) if path not in known]
    return per_module, {"file": DISPOSITION_FILE, "unknown": unreadable, "modules": len(entries),
                        "unmatched": unmatched}


def _module_universe(inputs: Inputs, tests: set[str]) -> dict[str, str]:
    """module -> pytest world ('root' / 'assessment' / 'node').

    Tracked modules only: a file not yet added is collected but is not part of
    the tree the numbers describe, and counting it would make two runs on the
    same HEAD disagree.
    """
    modules: dict[str, str] = {}
    tracked = set(inputs.tracked)
    if inputs.collections is not None:
        for name, collection in inputs.collections.items():
            for node in collection.nodes:
                if node.split("::")[0] in tracked:
                    modules.setdefault(node.split("::")[0], name)
    else:
        for path in tests:
            if path.rsplit("/", 1)[-1].startswith("test_") and path.endswith(".py"):
                modules[path] = "assessment" if path.startswith(observe.ASSESSMENT_ROOT + "/") else "root"
    for path in tests:
        if observe.is_node_test(path):
            modules[path] = "node"
    return dict(sorted(modules.items()))


def build(inputs: Inputs) -> dict:
    tracked_set = set(inputs.tracked)
    collected = {n.split("::")[0] for c in (inputs.collections or {}).values() for n in c.nodes} & tracked_set
    tests = observe.test_code(inputs.tracked, collected)
    production = observe.production_code(inputs.tracked, tests)
    counts: dict[str, dict | None] = {}
    for path in sorted(tests | production):
        counts[path] = lines.count_bytes(inputs.read(path), path)
    by_suffix = observe.suffix_index(inputs.tracked)
    reach, map_unknown = observe.load_consumer_map(inputs.consumer_map)
    modules = _module_universe(inputs, tests)

    nodes_by_module: Counter = Counter()
    collection_unknown: dict[str, str] = {}
    if inputs.collections is None:
        collection_unknown = {"root": "collection not requested", "assessment": "collection not requested"}
    else:
        for name, collection in inputs.collections.items():
            nodes_by_module.update(n.split("::")[0] for n in collection.nodes if n.split("::")[0] in tracked_set)
            if collection.unknown:
                collection_unknown[name] = collection.unknown

    archive = inputs.archive
    plans = archive.plans if archive else []
    timing = archive.timing if archive else None
    frequency_unknown = None
    if archive is None:
        frequency_unknown = "run archive not read"
    elif archive.unknown:
        frequency_unknown = archive.unknown
    elif not plans:
        frequency_unknown = "no readable plan in the run archive"
    cost_unknown = (archive.timing_unknown if archive else "run archive not read") or None

    rows = []
    scans: dict[str, suspicion.ModuleScan] = {}
    for module, pytest_world in modules.items():
        raw = inputs.read(module)
        own = counts.get(module) or lines.count_bytes(raw, module)
        subject = observe.references(module, raw, tracked_set, by_suffix, tests)
        if pytest_world == "node":
            cases = fact(OBSERVED, None, "node test: cases are counted by a node run, not by pytest collection")
        elif pytest_world in collection_unknown:
            cases = fact(OBSERVED, None, f"{pytest_world} world: {collection_unknown[pytest_world]}")
        else:
            cases = fact(OBSERVED, nodes_by_module.get(module, 0))
        # The map lists a test only under the production modules it imports, so a
        # committed module it does not name imports none; a changed one may simply
        # not be mapped yet.
        stale = (reach is not None and module not in reach and module.endswith(".py") and module in inputs.dirty)
        map_gap = map_unknown if reach is None else (STALE_MAP if stale else None)
        if map_gap:
            mapped = fact(DECLARED, None, map_gap)
        else:
            mapped = fact(DECLARED, len(reach.get(module, ())), listed=module in reach)
        if map_gap:
            prod = fact(DERIVED, None, map_gap)
        else:
            reached = sorted(p for p in reach.get(module, ()) if p in production)
            acc = lines.zero()
            for path in reached:
                if counts.get(path):
                    lines.add(acc, counts[path])
            prod = fact(DERIVED, acc["lines"], basis=f"{DECLARED} import map x {OBSERVED} lines",
                        files=acc["files"], code=acc["code"])
        if own is None:
            line_fact = fact(OBSERVED, None, "not UTF-8 or not tokenizable")
        else:
            line_fact = fact(OBSERVED, {k: own[k] for k in lines.KINDS} | {"lines": sum(own[k] for k in lines.KINDS)})
        test_loc = None if own is None else sum(own[k] for k in lines.KINDS)
        if cost_unknown:
            cost = fact(OBSERVED, None, cost_unknown)
        elif module in timing.module_seconds:
            cost = fact(OBSERVED, timing.module_seconds[module], run=timing.run_id)
        else:
            cost = fact(OBSERVED, None, f"run {timing.run_id} times no member that names this whole module")
        if frequency_unknown:
            freq = fact(OBSERVED, None, frequency_unknown)
        else:
            freq = fact(OBSERVED, sum(1 for p in plans if p.selects(module, pytest_world)), of_plans=len(plans))
        if pytest_world != "node":
            scans[module] = suspicion.scan(module, raw, production, tests)
        reach_fact = _reach(module, mapped, reach, subject, production, counts)
        rows.append({
            "module": module,
            "world": observe.world_of(module),
            "owner_folder": observe.owner_folder(module),
            "pytest_world": pytest_world,
            "facts": {
                "gegenstand": fact(DERIVED, subject.value, subject.unknown, breakdown=subject.breakdown,
                                   targets=subject.targets, support_imports=subject.support_imports),
                "cases": cases,
                "lines": line_fact,
                "import_map_reach": mapped,
                "production_loc": prod,
                "test_loc": fact(OBSERVED, test_loc, "not UTF-8 or not tokenizable"),
                "test_code_ratio": ratio(test_loc, prod["value"], "test/code"),
                "execution_cost_seconds": cost,
                "execution_frequency": freq,
                "comment_code_ratio": ratio(own["comment"] if own else None, own["code"] if own else None, "comment/code"),
                "reach": reach_fact,
                "empty_reach": (fact(DERIVED, reach_fact["value"] == 0) if reach_fact["value"] is not None
                                else fact(DERIVED, None, reach_fact["unknown"])),
            },
        })
    _suspicion_facts(rows, scans, suspicion.cross_module(scans))
    risk, disposition_block = dispositions(inputs.disposition, [r["module"] for r in rows])
    for row in rows:
        row["facts"]["disposition"] = fact(DISPOSITION, None)
        row["facts"].update(risk[row["module"]])
    reached = {p for r in rows for p in r["facts"]["reach"].get("files", ())}
    reach_unknown = [r["module"] for r in rows if r["facts"]["reach"]["value"] is None]

    def group(key) -> dict[str, dict]:
        names = sorted({key(r["module"]) for r in rows} | {key(p) for p in tests | production if p.startswith("os_organism/")})
        return {name: _aggregate(name, key, rows, tests, production, counts, nodes_by_module, collection_unknown,
                                 plans, frequency_unknown, timing, cost_unknown, reached, reach_unknown)
                for name in names}

    system = _aggregate(None, None, rows, tests, production, counts, nodes_by_module, collection_unknown,
                        plans, frequency_unknown, timing, cost_unknown, reached, reach_unknown)
    unknown = Counter(name for r in rows for name, f in r["facts"].items() if f.get("unknown"))
    return {
        "rows": rows,
        "look_first": look_first(rows),
        "worlds": group(observe.world_of),
        "owners": group(observe.owner_folder),
        "system": system,
        "coverage": {
            "unknown_facts_per_column": dict(sorted(unknown.items())),
            "unclassifiable_files": sorted(p for p, c in counts.items() if c is None),
            "collection_unknown": collection_unknown,
            "import_map": map_unknown or "read",
            "archive": _archive_block(archive),
            "disposition": disposition_block,
        },
    }


def _aggregate(name, key, rows, tests, production, counts, nodes_by_module, collection_unknown,
               plans, frequency_unknown, timing, cost_unknown, reached, reach_unknown) -> dict:
    def mine(path: str) -> bool:
        return key is None or key(path) == name

    members = [r for r in rows if mine(r["module"])]
    test_py, test_other, prod = lines.zero(), lines.zero(), lines.zero()
    for path in sorted(tests):
        if mine(path) and counts.get(path):
            lines.add(test_py if path.endswith(".py") else test_other, counts[path])
    for path in sorted(production):
        if mine(path) and counts.get(path):
            lines.add(prod, counts[path])
    worlds = {r["pytest_world"] for r in members if r["pytest_world"] != "node"}
    missing = sorted(w for w in worlds if w in collection_unknown)
    cases = (fact(OBSERVED, None, "; ".join(f"{w}: {collection_unknown[w]}" for w in missing)) if missing
             else fact(OBSERVED, sum(v for m, v in nodes_by_module.items() if mine(m))))
    node_modules = sum(1 for r in members if r["pytest_world"] == "node")
    if cost_unknown:
        cost = fact(OBSERVED, None, cost_unknown)
    elif key is None:
        cost = fact(OBSERVED, timing.span_seconds, run=timing.run_id, run_target=timing.source_head,
                    basis="first batch start to last batch end", batches=timing.batches)
    else:
        timed = [r["facts"]["execution_cost_seconds"]["value"] for r in members]
        known = [v for v in timed if v is not None]
        cost = (fact(DERIVED, round(sum(known), 3), run=timing.run_id) if members and len(known) == len(timed)
                else fact(DERIVED, None, f"run {timing.run_id} times {len(known)} of {len(timed)} modules here",
                          partial_seconds=round(sum(known), 3)))
    if frequency_unknown:
        freq = fact(OBSERVED, None, frequency_unknown)
    else:
        freq = fact(OBSERVED, sum(1 for p in plans if any(p.selects(r["module"], r["pytest_world"]) for r in members)),
                    of_plans=len(plans))
    subjects = Counter(r["facts"]["gegenstand"]["value"] or "UNKNOWN" for r in members)
    holes = sorted(p for p in production if mine(p) and counts.get(p) and counts[p]["code"] and p not in reached)
    if reach_unknown:
        holes_fact = fact(DERIVED, None, f"reach of {len(reach_unknown)} modules is UNKNOWN, so an unreached file "
                                         "cannot be told from one reached only by them", candidates=len(holes))
    else:
        holes_fact = fact(DERIVED, len(holes), files=[{"file": p, "code": counts[p]["code"]} for p in holes],
                          code=sum(counts[p]["code"] for p in holes),
                          of_files=sum(1 for p in production if mine(p) and counts.get(p) and counts[p]["code"]))
    hinweis = Counter("UNKNOWN" if r["facts"]["hinweis"]["value"] is None else r["facts"]["hinweis"]["value"]
                      for r in members)
    extra = {
        "unreached_production_files": holes_fact,
        "empty_reach_modules": fact(DERIVED, sum(1 for r in members if r["facts"]["empty_reach"]["value"] is True)),
        "hinweis": fact(DERIVED, {str(k): hinweis[k] for k in (0, 1, 2, 3, "UNKNOWN") if hinweis[k]}),
        "hinweis_2_3_modules": fact(DERIVED, hinweis[2] + hinweis[3]),
    }
    for column in SUSPICION_COLUMNS:
        values = [r["facts"][column]["value"] for r in members]
        extra[column] = fact(DERIVED, sum(v for v in values if v),
                             modules=sum(1 for v in values if v), unknown_modules=values.count(None))
    return {
        "modules": fact(OBSERVED, len(members), node_test_modules=node_modules),
        "gegenstand": fact(DERIVED, dict(sorted(subjects.items()))),
        "cases": cases,
        "test_lines_py": fact(OBSERVED, test_py),
        "test_lines_other": fact(OBSERVED, test_other),
        "production_lines": fact(OBSERVED, prod),
        "test_code_ratio": ratio(test_py["lines"], prod["lines"], "test/code lines"),
        "test_code_ratio_code_only": ratio(test_py["code"], prod["code"], "test/code code lines"),
        "execution_cost_seconds": cost,
        "execution_frequency": freq,
        "comment_code_ratio_tests": ratio(test_py["comment"], test_py["code"], "comment/code"),
        "comment_code_ratio_production": ratio(prod["comment"], prod["code"], "comment/code"),
    } | extra


def _reach(module: str, mapped: dict, reach: dict | None, subject: observe.Subject, production: set[str],
           counts: dict) -> dict:
    """Production files the module reaches: the import map's word plus the module's own references."""
    if mapped["value"] is None:
        return fact(DERIVED, None, mapped["unknown"])
    from_map = set(reach.get(module, ())) & production
    referenced = set(subject.targets.get(observe.PRODUCT_CODE, ()))
    if module.endswith(".py"):
        referenced &= production
    files = sorted(from_map | referenced)
    acc = lines.zero()
    for path in files:
        if counts.get(path):
            lines.add(acc, counts[path])
    return fact(DERIVED, len(files), basis=f"{DECLARED} import map + own references", files=files,
                from_map=len(from_map), from_references=len(referenced), production_code_lines=acc["code"])


def _suspicion_facts(rows: list[dict], scans: dict[str, suspicion.ModuleScan], found: suspicion.Suspicions) -> None:
    for row in rows:
        facts, module = row["facts"], row["module"]
        scan = scans.get(module)
        why = ("node test: the AST heuristics read Python only" if scan is None else scan.unknown)
        if why:
            for column in SUSPICION_COLUMNS:
                facts[column] = fact(DERIVED, None, why)
        else:
            flagged = [{"function": f.name, "line": f.line, "reasons": f.never_fail}
                       for f in scan.functions if f.never_fail]
            facts["never_fail_suspicion"] = fact(DERIVED, len(flagged), of_functions=len(scan.functions),
                                                 functions=flagged)
            duplicates = found.duplicates.get(module, [])
            facts["duplicate_suspicion"] = fact(DERIVED, len(duplicates), of_functions=len(scan.functions),
                                                functions=duplicates)
            series = found.series.get(module, [])
            facts["example_series"] = fact(DERIVED, len(series), functions=sum(s["functions"] for s in series),
                                           series=series)
        facts["hinweis"] = hinweis(facts)


def hinweis(facts: dict) -> dict:
    """0-3: one point per present signal (never-fail, duplicate, series, empty reach), capped at 3."""
    signals = {"never_fail_suspicion": facts["never_fail_suspicion"], "duplicate_suspicion": facts["duplicate_suspicion"],
               "example_series": facts["example_series"], "empty_reach": facts["empty_reach"]}
    missing = {f["unknown"]: name for name, f in signals.items() if f["value"] is None}
    if missing:
        return fact(DERIVED, None, "; ".join(f"{name} UNKNOWN: {why}" for why, name in missing.items()))
    present = [name for name, f in signals.items() if f["value"]]
    weight = sum(facts[c].get("functions", 0) if c == "example_series" else facts[c]["value"]
                 for c in SUSPICION_COLUMNS)
    return fact(DERIVED, min(HINWEIS_MAX, len(present)), signals=present, weight=weight)


def look_first(rows: list[dict]) -> list[dict]:
    """The modules with the highest Hinweis; ties go to the one with more flagged functions."""
    ranked = sorted((r for r in rows if r["facts"]["hinweis"]["value"]),
                    key=lambda r: (-r["facts"]["hinweis"]["value"], -r["facts"]["hinweis"]["weight"], r["module"]))
    return [{"module": r["module"], "world": r["world"], "owner_folder": r["owner_folder"],
             "hinweis": r["facts"]["hinweis"]["value"], "signals": r["facts"]["hinweis"]["signals"]}
            for r in ranked[:LOOK_FIRST]]


def _archive_block(archive: archives.Archive | None) -> dict:
    if archive is None:
        return {"state": "not read"}
    plans = archive.plans
    return {
        "path": str(archive.path),
        "state": archive.unknown or "read",
        "records": archive.records,
        "unrecognised_records": archive.unrecognised,
        "plans_read": len(plans),
        "plans_unreadable": archive.unreadable_plans,
        "plan_window": [min(p.created for p in plans), max(p.created for p in plans)] if plans else None,
        "plan_gates": dict(Counter(p.gate for p in plans)),
        "timing_run": None if archive.timing is None else {
            "run_id": archive.timing.run_id, "created": archive.timing.created,
            "target_tip": archive.timing.source_head, "span_seconds": archive.timing.span_seconds,
            "timed_batches": len(archive.timing.batches), "planned_batches": archive.timing.planned_batches},
        "timing_unknown": archive.timing_unknown,
    }


def cohort_block(report: dict, cohort: list[str]) -> dict:
    """Totals over operator-named modules (the Baseline cohort)."""
    rows = {r["module"]: r for r in report["rows"]}
    acc = lines.zero()
    cases, missing = 0, []
    for module in cohort:
        row = rows.get(module)
        if row is None:
            missing.append(module)
            continue
        if row["facts"]["lines"]["value"]:
            lines.add(acc, row["facts"]["lines"]["value"])
        value = row["facts"]["cases"]["value"]
        if value is None:
            missing.append(module + " (cases unknown)")
        else:
            cases += value
    return {"selection": cohort, "missing": missing,
            "cases": fact(OBSERVED, None if missing else cases, "; ".join(missing) or None),
            "lines": fact(OBSERVED, acc)}


# --- invocation ---------------------------------------------------------------

def _inside_release(path: Path) -> Path | None:
    for parent in (path, *path.parents):
        if (parent / "release.json").is_file():
            return parent
    return None


def check_reports_dir(product_root: Path, reports_dir: Path) -> str | None:
    target = reports_dir.resolve()
    release = _inside_release(target)
    if release is not None:
        return f"reports dir {target} lies inside release root {release}"
    root = product_root.resolve()
    if target == root or target.is_relative_to(root):
        if not observe.is_ignored(root, target / "latest.json"):
            return f"reports dir {target} lies inside the product worktree and is not ignored"
    return None


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def generate(product_root: Path, *, root_python: Path | None = None, collect: bool = True,
             archive_path: Path | None = None, read_archive: bool = True,
             collect_timeout: float = COLLECT_TIMEOUT, cohort: list[str] | None = None) -> dict:
    started = time.perf_counter()
    root = product_root.resolve()
    before = observe.worktree_state(root)
    # The observed tree is the worktree: a tracked file deleted there but not
    # yet committed is gone from what the numbers describe.
    tracked = [path for path in observe.tracked_files(root) if (root / path).is_file()]

    def read(path: str) -> bytes:
        return (root / path).read_bytes()

    collections = None
    if collect:
        collections = {w.name: observe.collect(root, w, collect_timeout) for w in observe.product_worlds(root, root_python)}
    consumer_map = (root / observe.CONSUMER_MAP).read_bytes() if (root / observe.CONSUMER_MAP).is_file() else None
    disposition = (root / DISPOSITION_FILE).read_bytes() if (root / DISPOSITION_FILE).is_file() else None
    archive = None
    if read_archive:
        archive = archives.read_archive(archive_path or observe.git_common_dir(root) / "gepetto-run-archive")
    body = build(Inputs(root, tracked, read, collections, consumer_map, archive,
                        observe.dirty_paths(before["porcelain"]), disposition))
    after = observe.worktree_state(root)
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "product_root": str(root),
            "head": before["head"],
            "branch": before["branch"],
            "dirty_entries_before": before["dirty_entries"],
            "dirty_entries_after": after["dirty_entries"],
            "worktree_unchanged": before["porcelain"] == after["porcelain"] and before["head"] == after["head"],
            "reporter": str(MODULE_ROOT),
        },
        "provenance": PROVENANCE,
        "inputs": {
            "tracked_files": len(tracked),
            "import_map": observe.CONSUMER_MAP,
            "collection": None if collections is None else {
                name: {"argv": c.argv, "exit_code": c.exit_code, "seconds": c.seconds, "nodes": len(c.nodes),
                       "modules": len({n.split('::')[0] for n in c.nodes}), "unknown": c.unknown}
                for name, c in collections.items()},
        },
        **body,
    }
    if cohort:
        report["cohort"] = cohort_block(report, cohort)
    report["run"] = {"duration_seconds": round(time.perf_counter() - started, 3)}
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m os_organism.Epoptis.test_justification.report",
                                     description="Read-only facts per product test module.")
    parser.add_argument("--product-root", type=Path, default=DEFAULT_PRODUCT_ROOT)
    parser.add_argument("--product-python", type=Path, default=None,
                        help="root-world interpreter (default <root>/.venv/Scripts/python.exe)")
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--run-archive", type=Path, default=None,
                        help="default <git common dir>/gepetto-run-archive")
    parser.add_argument("--no-archive", action="store_true", help="state cost and frequency as UNKNOWN")
    parser.add_argument("--no-collect", action="store_true", help="state cases as UNKNOWN; no pytest child")
    parser.add_argument("--collect-timeout", type=float, default=COLLECT_TIMEOUT)
    parser.add_argument("--cohort", action="append", default=[], metavar="MODULE")
    parser.add_argument("--print-md", action="store_true")
    args = parser.parse_args(argv)

    refused = check_reports_dir(args.product_root, args.reports_dir)
    if refused:
        print(f"REFUSED: {refused}", file=sys.stderr)
        return EXIT_OUTPUT_REFUSED
    try:
        report = generate(args.product_root, root_python=args.product_python, collect=not args.no_collect,
                          archive_path=args.run_archive, read_archive=not args.no_archive,
                          collect_timeout=args.collect_timeout, cohort=args.cohort)
    except observe.ObservationError as error:
        print(f"OBSERVATION_FAILED: {error}", file=sys.stderr)
        return EXIT_USAGE
    if not report["source"]["worktree_unchanged"]:
        print("INVARIANT: the product worktree changed during observation; no report written", file=sys.stderr)
        return EXIT_INVARIANT
    # Written only after the unchanged-worktree check: the snapshot is the one
    # file this run adds to the product tree, and it must describe what was observed.
    snapshot = history.compact(report, history.devinfra_revision(args.product_root.resolve()))
    snapshot_dir = args.reports_dir / history.SNAPSHOT_DIR
    name = history.filename(snapshot)
    report["history"] = history.compare(*history.load(snapshot_dir), name, snapshot)
    markdown = render_markdown(report)
    _write_atomic(snapshot_dir / name, history.dumps(snapshot))
    _write_atomic(args.reports_dir / "latest.json", json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    _write_atomic(args.reports_dir / "latest.md", markdown)
    if args.print_md:
        print(markdown)
    print(f"written: {args.reports_dir / 'latest.json'} ({report['run']['duration_seconds']} s)")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
