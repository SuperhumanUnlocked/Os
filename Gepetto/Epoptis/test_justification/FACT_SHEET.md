# Test Justification Report - Fact Sheet

**Component:** Gepetto.Epoptis.test_justification
**Fact Sheet Version:** v0.1.0 (pilot, part 1)
**Last Updated:** 2026-10-22
**Maintainer:** Mirko Kubin
**Status:** Pilot

Observation only. It states facts about each product test module and never a verdict, a recommendation or a gate result. It runs no gate and imports nothing outside the standard library and this package; the development tooling is read, if at all, as plain JSON data.

---

## Interface

| Entrypoint | Use |
|---|---|
| `python -m Gepetto.Epoptis.test_justification.report` | Run from the lane root with the root `.venv` interpreter (`Gepetto` is not installed in the venv). |

```powershell
cd <lane root>
.\.venv\Scripts\python.exe -B -m Gepetto.Epoptis.test_justification.report --print-md
```

### CLI Flags
| Flag | Default | Effect |
|---|---|---|
| `--product-root` | derived from module location | Observed worktree |
| `--product-python` | `<root>\.venv\Scripts\python.exe` | Root-world interpreter for collection; the assessment world uses `<root>\Gepetto\E3\assessment\.venv` |
| `--reports-dir` | `Gepetto/Epoptis/dependency_reporting/reports/test_justification/` (gitignored with the Dependency Report's `reports/`) | Output directory. Refused inside a release root, and inside the product worktree unless git-ignored |
| `--run-archive` | `<git common dir>\gepetto-run-archive` | Run records to read cost and frequency from |
| `--no-archive` | off | Cost and frequency become UNKNOWN |
| `--no-collect` | off | No pytest child; cases become UNKNOWN; rows come from `test_*.py` in test trees |
| `--collect-timeout` | 900 s | Per world |
| `--cohort MODULE` | none, repeatable | Adds a `cohort` total over the named modules |
| `--print-md` | off | Also print the markdown view |

### Exit Codes
| Code | Meaning |
|---|---|
| 0 | Report written |
| 2 | A git read failed; nothing written |
| 3 | The worktree (HEAD or `git status --porcelain`) differed after observation; nothing written |
| 4 | Reports directory refused; nothing ran |

---

## Output

Both files are replaced atomically per run (temp file in the same directory, then rename).

| File | Role |
|---|---|
| `latest.json` | Complete record, schema `gepetto-test-justification-v1` |
| `latest.md` | Lossy view; carries absolute `generated_at` |

Top-level blocks: `source` (root, HEAD, branch, dirty entries before/after, `worktree_unchanged`), `provenance` (tag legend), `inputs` (tracked file count, import map path, per-world collection argv/exit/seconds/nodes), `rows` (one per tracked test module), `worlds` and `owners` (summaries), `system`, `coverage` (UNKNOWN counts per column, unclassifiable files, collection and archive state), optional `cohort`, `run.duration_seconds`.

Every fact is `{"provenance": TAG, "value": ...}`. `value: null` always carries `unknown: <reason>`; the one exception is `disposition`, which is empty by design until a human records one.

| Tag | Meaning |
|---|---|
| OBSERVED | Measured now: product bytes, collection, run archive |
| DERIVED | Computed from other facts |
| DECLARED | Read from a committed declaration: `Gepetto/E3/quality/catalog_consumers.json` |
| DISPOSITION | Human ruling; empty in this part |

---

## Units

- **Row:** a tracked product test module. That is every module `pytest --collect-only` collects in the root world (`Gepetto --ignore=Gepetto/E3/assessment`) and the assessment world (`Gepetto/E3/assessment`), plus the node tests (`*.test.js|cjs|mjs`). Untracked files are left out, so two runs on the same tree agree.
- **World:** `Gepetto/<X>`, so E3, EC, M2, MK, Epoptis, persistence, config and tests. `Gepetto/<file>` counts as `Gepetto`.
- **Owner folder:** `<X>/<package>` (for example `E3/devtools`, `EC/ui`, `MK/governance`, `M2/flow`). A test in a world's own `tests/` belongs to `<X>`.

## Columns

| Column | Fact | Tag | Rule |
|---|---|---|---|
| Gegenstand | `gegenstand` (+ `breakdown`, `targets`, `support_imports`) | DERIVED | see below |
| Umfang | `cases` | OBSERVED | collected nodes of the module; node tests UNKNOWN |
| Umfang | `lines` code/comment/blank | OBSERVED | Baseline classifier (`lines.py`) |
| KPI production LOC | `production_loc` (+ `files`, `code`) | DERIVED | lines of the production modules the import map says the module reaches |
| | `import_map_reach` | DECLARED | number of modules the map lists for it |
| KPI test LOC | `test_loc` | OBSERVED | the module's physical lines |
| KPI test/code ratio | `test_code_ratio` | DERIVED | test LOC / production LOC |
| KPI / Kosten | `execution_cost_seconds` | OBSERVED | node seconds the newest archived T3 run recorded for a member naming the whole module; otherwise UNKNOWN |
| KPI / Kosten | `execution_frequency` (+ `of_plans`) | OBSERVED | archived plans that select the module |
| KPI comment/code | `comment_code_ratio` | DERIVED | comment / code lines |
| — | `disposition` | DISPOSITION | empty |

World, owner and system blocks sum **files**, not rows. Test code includes helpers and conftests; production code is every other tracked `Gepetto/**.py`. They carry: modules, the Gegenstand distribution, cases, test lines `.py` and other, production lines, two test/code ratios (all lines, code lines), comment/code for tests and for production, cost and frequency. System cost is the newest archived T3 span (first batch start to last batch end); a world's cost is the sum of its modules' costs and is UNKNOWN unless every module is timed (`partial_seconds` says how much is known).

### Counting rules (the Baseline's, restated)
- **Test code** = a tracked file under `Gepetto/`, outside any venv, that is any of: in a `tests` or `live_tests` folder below `Gepetto/`; a collected module; a `conftest.py`; a node test. This selects the same files as the Baseline rule that went through the gate catalog's member selectors. Checked on 2026-10-22: 447 = 447.
- **Production code** = every other tracked `Gepetto/**.py` outside a venv.
- **Lines** = `lines.classify_py` for `.py` (docstrings count as comments), `classify_other` (code/blank only) for everything else. A file with a NUL byte, that is not UTF-8, or that does not tokenize is listed in `coverage.unclassifiable_files`.

### Gegenstand heuristic
1. The report reads the module's AST (or, for a node test, its relative `import`/`require` specifiers).
2. It resolves three kinds of reference to tracked files:
   - imports, absolute and relative;
   - `"Gepetto.x.y"` dotted literals;
   - string literals and constant path joins (`ROOT / ".githooks" / "pre-push"`, `Path(a, "b", "c")`) that name a tracked path. A literal that names no path is ignored, and so is prose (docstrings and bare string statements).
3. Imports of test code (helpers, fixtures, `conftest`, functions borrowed from another test module) are `support_imports`. They show how a test is built, not what it is about.
4. Every target is classed:
   - **Engine:** gate and controller code, which is `.githooks/**`, `tools/dev-lanes*`, `tools/lane-exec.ps1`, `tools/check_import_boundaries.py`, `tools/check-gitattributes.py`, `.gitattributes` and `pytest.ini`.
   - **Katalog:** `Gepetto/E3/quality/**` (the import map) and `Gepetto/E3/devtools/ownership_inventory.json`.
   - **Testcode:** a test-code file, named by path.
   - **Produktcode:** everything else, including docs, migrations and `tools/release`.
5. The Gegenstand is the class with the most distinct targets. A tie is spelled `A+B`.
6. If no reference resolves, the Gegenstand is UNKNOWN. That happens when a module reaches its subject through `git ls-files`, a tree walk or a subprocess.

---

## Run Archive (optional input)

This input is read as plain JSON, and only the shapes in `archives.py` are recognised:
- a run record (`schema_version` 1);
- an `integrate` record's `plan.path`;
- the timing sidecars beside it, with schema `gepetto-gate-timing-sidecar-v2`.

The newest integrate record with a readable plan supplies timing. If that record has no recognised sidecar, cost is UNKNOWN, and the reader never falls back to an older run. Every readable plan counts towards frequency.

A plan containing a `full_pytest` batch selects the whole root world, minus any whole-module deselections. Only T3 plans are archived there, so frequency counts T3 only; T1 and T2 selections are not archived as plans.

---

## Gotchas

- **Cost is a past run on a past tree.** The timing run's `target_tip` is in `coverage.archive.timing_run`. Compare it with `source.head` before reading cost as today's.
- **Module cost exists only where a gate member names the whole module file.** Directory members and node-level members cannot be split per module without a node trace, which is not archived.
- **`production_loc` uses the committed import map.** A module newer than the map is UNKNOWN there, never zero.
- **Gegenstand is a heuristic.** `targets` lists every resolved reference, so a reader can check the class.
- **Collection imports the product test modules.** It runs with `-B` and `-p no:cacheprovider` from the product root. The run then compares HEAD and `git status --porcelain` before and after, and refuses to write on any difference (exit 3).

## Invariants

- No file under the product worktree is written, except the reports directory when it is git-ignored.
- No gate, plan or development-tooling code is executed or imported.
- A missing observation is UNKNOWN with a reason, never zero.
- Reports contain no verdict, recommendation or disposition.

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider Gepetto\Epoptis\dependency_reporting\tests\test_test_justification.py
```

The tests live in the Epoptis test tree that the gate catalog already runs. A new folder there would hold unowned tests.
