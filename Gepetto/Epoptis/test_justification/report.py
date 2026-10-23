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

from . import archives, lines, observe
from .render import render_markdown

SCHEMA = "gepetto-test-justification-v1"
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
                 consumer_map: bytes | None, archive: archives.Archive | None):
        self.root = root
        self.tracked = tracked
        self.read = read
        self.collections = collections
        self.consumer_map = consumer_map
        self.archive = archive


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
        if reach is None:
            mapped = fact(DECLARED, None, map_unknown)
        elif module not in reach and module.endswith(".py"):
            mapped = fact(DECLARED, None, "module absent from the import map (map older than the module)")
        else:
            mapped = fact(DECLARED, len(reach.get(module, ())))
        if reach is None:
            prod = fact(DERIVED, None, map_unknown)
        elif module not in reach and module.endswith(".py"):
            prod = fact(DERIVED, None, "module absent from the import map (map older than the module)")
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
                "disposition": fact(DISPOSITION, None),
            },
        })

    def group(key) -> dict[str, dict]:
        names = sorted({key(r["module"]) for r in rows} | {key(p) for p in tests | production if p.startswith("Gepetto/")})
        return {name: _aggregate(name, key, rows, tests, production, counts, nodes_by_module, collection_unknown,
                                 plans, frequency_unknown, timing, cost_unknown) for name in names}

    system = _aggregate(None, None, rows, tests, production, counts, nodes_by_module, collection_unknown,
                        plans, frequency_unknown, timing, cost_unknown)
    unknown = Counter(name for r in rows for name, f in r["facts"].items() if f.get("unknown"))
    return {
        "rows": rows,
        "worlds": group(observe.world_of),
        "owners": group(observe.owner_folder),
        "system": system,
        "coverage": {
            "unknown_facts_per_column": dict(sorted(unknown.items())),
            "unclassifiable_files": sorted(p for p, c in counts.items() if c is None),
            "collection_unknown": collection_unknown,
            "import_map": map_unknown or "read",
            "archive": _archive_block(archive),
        },
    }


def _aggregate(name, key, rows, tests, production, counts, nodes_by_module, collection_unknown,
               plans, frequency_unknown, timing, cost_unknown) -> dict:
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
    }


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
            "target_tip": archive.timing.source_head, "span_seconds": archive.timing.span_seconds},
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
    tracked = observe.tracked_files(root)

    def read(path: str) -> bytes:
        return (root / path).read_bytes()

    collections = None
    if collect:
        collections = {w.name: observe.collect(root, w, collect_timeout) for w in observe.product_worlds(root, root_python)}
    consumer_map = (root / observe.CONSUMER_MAP).read_bytes() if (root / observe.CONSUMER_MAP).is_file() else None
    archive = None
    if read_archive:
        archive = archives.read_archive(archive_path or observe.git_common_dir(root) / "gepetto-run-archive")
    body = build(Inputs(root, tracked, read, collections, consumer_map, archive))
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
    parser = argparse.ArgumentParser(prog="python -m Gepetto.Epoptis.test_justification.report",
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
    markdown = render_markdown(report)
    _write_atomic(args.reports_dir / "latest.json", json.dumps(report, indent=1, ensure_ascii=False) + "\n")
    _write_atomic(args.reports_dir / "latest.md", markdown)
    if args.print_md:
        print(markdown)
    print(f"written: {args.reports_dir / 'latest.json'} ({report['run']['duration_seconds']} s)")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
