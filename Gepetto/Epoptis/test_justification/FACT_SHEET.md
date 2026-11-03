# Test Justification Report - Fact Sheet

**Component:** Gepetto.Epoptis.test_justification
**Fact Sheet Version:** v0.3.0 (pilot, part 3: history)
**Describes Code Version:** `f1c8cc6f`
**Last Updated:** 2026-11-02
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
| `--reports-dir` | `Gepetto/Epoptis/dependency_reporting/reports/test_justification/` (`latest.*` gitignored with the Dependency Report's `reports/`; `snapshots/` versioned) | Output directory. Refused inside a release root, and inside the product worktree unless `latest.json` there is git-ignored |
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

Each file is written atomically (temp file in the same directory, then rename).

| File | Role |
|---|---|
| `latest.json` | Complete record, schema `gepetto-test-justification-v2`; replaced per run, not versioned |
| `latest.md` | Lossy view; carries absolute `generated_at`; replaced per run, not versioned |
| `snapshots/<YYYYMMDD-HHMM>-<product-sha12>-<devinfra-rev12>.json` | One new file per run, **versioned**; schema `gepetto-test-justification-snapshot-v1` (`history.py`) |

Top-level blocks: `source` (root, HEAD, branch, dirty entries before/after, `worktree_unchanged`), `provenance` (tag legend), `inputs` (tracked file count, import map path, per-world collection argv/exit/seconds/nodes), `rows` (one per tracked test module), `look_first` (the top 20 by Hinweis), `worlds` and `owners` (summaries), `system`, `coverage` (UNKNOWN counts per column, unclassifiable files, collection and archive state, and `disposition`: the file read, its `unknown` reason when unreadable, its module count and the `unmatched` paths it names that are no test module of the tree), optional `cohort`, `run.duration_seconds`.

### `latest.md` layout

The md shows only what stands out; the full per-module, per-world and per-owner tables and `look_first` are in `latest.json` alone, and the md header says so. Sections, in order:

1. Header and **System** table (with the archive line).
2. **Auffälligkeiten**: one short table per signal; a signal with no row is left out, and a cut table ends with "… und N weitere".
   - Unerreichte Produktionsdateien: every file, with its code lines and owner folder.
   - Gegenstand ≠ Produktcode: modules whose subject is anything but `Produktcode` (UNKNOWN included), by cases.
   - Top modules by cases.
   - Both tables also carry the disposition columns `S` (severity), `L` (likelihood) and `Real catch` (`✓ n` = n named faults shown detected); `·` = not recorded. They are columns only: no table ranks or selects by them.
   - Top modules by execution seconds, only modules with a known cost.
   - Comment/code above `COMMENT_RATIO_FACTOR` × the system ratio: test modules, and production per owner folder (`latest.json` has no per-file production lines).
   - Verdachtshinweise: modules with any never-fail, duplicate or example-series hint, one column each, by cases.
   - Test/Code per world: the highest and lowest `WORLD_ENDS`, worlds with at least `WORLD_MIN_CASES` cases.
3. **Veränderung seit dem letzten Schnappschuss**: the System row and only the scopes with a change (a Δ other than 0, or a value known on one side only).
4. **UNKNOWN** summary, then **Cohort** when `--cohort` was given.

Sizes and thresholds are named constants at the top of `render.py`: `TOP_N` (10 rows per table), `WORLD_ENDS` (5), `WORLD_MIN_CASES` (20), `COMMENT_RATIO_FACTOR` (2). Ties sort by path.

Every fact is `{"provenance": TAG, "value": ...}`. `value: null` always carries `unknown: <reason>`; the one exception is `disposition`, which is empty by design until a human records one.

**Disposition file.** `Gepetto/Epoptis/test_justification/disposition.json` (versioned, human-maintained, read from the observed tree), schema `gepetto-test-justification-disposition-v1`: `modules` maps a test module path to `severity` and `likelihood` (`H`, `M`, `L` or null) and `real_catch` (a list of `{fault, test}`: a named fault the module has been shown to detect, i.e. a production mutation and the test that went red; empty allowed). The reporter computes none of it. A module the file does not name gets null with `unknown: no disposition`; a missing or unreadable file gives every module null with that reason; an invalid value is null with its reason; a path that is no test module of the tree is listed in `coverage.disposition.unmatched`.

| Tag | Meaning |
|---|---|
| OBSERVED | Measured now: product bytes, collection, run archive |
| DERIVED | Computed from other facts |
| DECLARED | Read from a committed declaration: `Gepetto/E3/quality/catalog_consumers.json` |
| DISPOSITION | Human ruling: `disposition` (empty), and `severity`, `likelihood`, `real_catch` from the disposition file |

## History (part 3)

A report keeps its own before/after, so the change is read off the tool rather than off a hand-kept table.

- **Snapshot.** Each run writes one compact file next to `latest.json`:
  - `identity`: product HEAD, the activated DevInfra revision (`git config gepetto.devinfraRevision`, `none` when unset) and whether the worktree was clean;
  - per world (`Gepetto/<X>`), per pytest world (`root`, `assessment`: cases only) and for the system: modules, cases, test functions, test lines `.py` (code/comment/blank/files), the Hinweis distribution, runtime where known. A value that is not known is `null`, with its reason under `unknown`.
  - Test functions are the suspicion scan's `of_functions` summed per world; node tests have none, and a module the scan could not read makes the count `null`.
  - System runtime is the newest archived T3 span with its `runtime_run`, which may be a run on an older tree. A run that timed fewer batches than its plan has (aborted, partial) gives `null` with that reason, because its span is not a T3's; `coverage.archive.timing_run` carries `timed_batches` and `planned_batches`.
- **Provenance.** `OBSERVED` when a report run wrote it; `DECLARED` when it was seeded from a committed baseline document (`seeded_from` names it). The comparison says which.
- **Previous** = the newest snapshot (by file name, which starts with the UTC time) whose identity differs from this run's. A re-run at the same identity measures nothing new, so it is skipped. If there is none, the section says so.
- **`latest.md` section "Veränderung seit dem letzten Schnappschuss"**: per scope, before → after (Δ) for cases, test functions, test lines `.py`, modules with Hinweis 1 or 2, and runtime; the md lists the System row and the changed scopes only. `latest.json` carries every scope as `history`.
- **Seed.** `20261021-2045-bd1c5cc4ed96-4940b937b52a.json` is the BL-163 baseline (product `bd1c5cc4`, DevInfra `4940b937`), DECLARED from Baseline block B and the WO-2-C report: system and pytest-world totals only; functions and Hinweis did not exist then and are `null`.
- **Written last.** The snapshot is written only after the unchanged-worktree check passed, so it always describes what was observed.

---

## Units

- **Row:** a tracked product test module. That is every module `pytest --collect-only` collects in the root world (`Gepetto --ignore=Gepetto/E3/assessment`) and the assessment world (`Gepetto/E3/assessment`), plus the node tests (`*.test.js|cjs|mjs`). Untracked files are left out, so two runs on the same tree agree; a tracked file deleted in the worktree is left out too, because the worktree is what is observed.
- **World:** `Gepetto/<X>`, so E3, EC, M2, MK, Epoptis, persistence, config and tests. `Gepetto/<file>` counts as `Gepetto`.
- **Owner folder:** `<X>/<package>` (for example `E3/devtools`, `EC/router`, `MK/governance`, `M2/flow`). A test in a world's own `tests/` belongs to `<X>`.

## Columns

| Column | Fact | Tag | Rule |
|---|---|---|---|
| Gegenstand | `gegenstand` (+ `breakdown`, `targets`, `support_imports`) | DERIVED | see below |
| Umfang | `cases` | OBSERVED | collected nodes of the module; node tests UNKNOWN |
| Umfang | `lines` code/comment/blank | OBSERVED | Baseline classifier (`lines.py`) |
| KPI production LOC | `production_loc` (+ `files`, `code`) | DERIVED | lines of the production modules the import map says the module reaches |
| | `import_map_reach` (+ `listed`) | DECLARED | number of modules the map lists for it; 0 with `listed: false` when the map names it nowhere |
| KPI test LOC | `test_loc` | OBSERVED | the module's physical lines |
| KPI test/code ratio | `test_code_ratio` | DERIVED | test LOC / production LOC |
| KPI / Kosten | `execution_cost_seconds` | OBSERVED | node seconds the newest archived T3 run recorded for a member naming the whole module; otherwise UNKNOWN |
| KPI / Kosten | `execution_frequency` (+ `of_plans`) | OBSERVED | archived plans that select the module |
| KPI comment/code | `comment_code_ratio` | DERIVED | comment / code lines |
| Reichweite | `reach` (+ `files`, `from_map`, `from_references`, `production_code_lines`) | DERIVED | see below |
| Reichweite | `empty_reach` | DERIVED | `reach` is 0 |
| Verdacht | `never_fail_suspicion` (+ `functions`, `of_functions`) | DERIVED | test functions that can hardly fail |
| Verdacht | `duplicate_suspicion` (+ `functions` with partners) | DERIVED | test functions that check what another one checks |
| Verdacht | `example_series` (+ `series`, `functions`) | DERIVED | series in the module |
| Hinweis | `hinweis` (+ `signals`, `weight`) | DERIVED | 0-3, see below |
| — | `disposition` | DISPOSITION | empty |
| Risiko | `severity`, `likelihood` | DISPOSITION | H/M/L from the disposition file; null + reason otherwise |
| Risiko | `real_catch` | DISPOSITION | named faults shown detected, from the disposition file; null + reason when the module is not named |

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

### Import map absence
The map lists a test only under the production modules it imports. A committed test module the map names nowhere therefore imports no production module: its `import_map_reach` is 0 (`listed: false`), not UNKNOWN. Only a module that `git status` shows as changed and that the map does not name is UNKNOWN, because the committed map may not cover it yet. Checked on 2026-10-22: the 11 absent `.py` modules import no `Gepetto` module at all.

---

## Reichweite (part 2)

Computed **per module**, not per test function, because the import map is per module and a function-level reach would be a second, unchecked import analysis.

- `reach.files` = (production files the import map lists for the module) ∪ (production files the module's own references resolve to: imports, dotted literals and path literals; see the Gegenstand heuristic). For a node test, these are its relative JS imports.
- `empty_reach` = `reach` is 0. Such a module tests no production code by these two readings. It is a candidate for a Testcode, Katalog or Engine subject; the Gegenstand column says which.
- `unreached_production_files` (world, owner folder, system): production files with at least one code line that **no** test module's `reach.files` contains. The production file is grouped by its own world and owner folder. This is file level, not line level. A file only `__init__` or comments is left out. If any module's reach is UNKNOWN, this is UNKNOWN (`candidates` gives the count), because a file reached only by that module cannot be told apart.
- Reach is as deep as the map's `tests` lists are; the report does not re-derive the closure.

## Verdacht (part 2)

The suspicion columns read each Python test module's AST (`suspicion.py`). Node tests are UNKNOWN ("the AST heuristics read Python only"). These are pointers, not verdicts. They see one module's syntax, but not fixtures, runtime values or what a helper in another file asserts.

**Unit.** A test function is a `test*` function at module level or in a class, nested classes included.

**Production targets.**
- A call whose dotted name resolves through the module's imports to a production module counts as a target (`core.parse(...)` → `Gepetto/A/core.py::parse`).
- Calls into module-local helpers and `self.`/`cls.` methods are followed, with recursion guarded.
- A call into a `tests` package is not a target.
- **Checked targets** are the targets that reach an assertion:
  - calls inside an `assert` expression;
  - calls whose result flows through local names into an `assert` or into a checking call's arguments;
  - calls inside a `with pytest.raises/warns` block.

**Checks (assertion kinds).**
- `assert` (kind = `assert <Compare ops>`, `assert call <name>`, `assert not` or `assert truthy`) and `raise`.
- `pytest.raises/warns/fail`, `approx` and `deprecated_call`.
- `self.assert*` methods.
- Any call whose name starts with or contains `_assert`, `_expect`, `_verify`, `_check`, `_require` or `_ensure`.
- A call to a module-local helper or method that itself asserts, raises or checks.

### Never-fail suspicion
A function is flagged with one or more reasons:

| Reason | Rule |
|---|---|
| `NO_ASSERTION` | no check of any kind (above) in the body |
| `TAUTOLOGY` | every check is an `assert` that is always true. That covers a truthy literal; `x or True`; `a == a`, `a is a`, `a <= a` or `a >= a` with identical, **call-free** sides (`f(x) == f(x)` checks determinism and is not flagged); `isinstance(x, object)`; or a module-level name bound once to a path object (`ROOT / "x"`, `Path(...)`), which is always truthy |
| `CONSTANT` | every check is an `assert` on literals only, or on module-level names bound once to a literal (`assert NAME`, `assert "x" == NAME`) |
| `CATCH_ALL` | a `try` whose body asserts or calls something has a bare, `Exception` or `BaseException` handler that neither raises, asserts nor checks |

### Duplicate suspicion
A function is flagged when either rule holds:

| Kind | Rule |
|---|---|
| `IDENTICAL_BODY` | its body, without the docstring, has the same AST as another test function anywhere (the same module included) |
| `SAME_TARGET_SAME_CHECK` | another function **in a different module** has the same set of checked targets (at least one), the same set of check kinds, and literal sets whose Jaccard overlap is at least **0.8** (`DUPLICATE_MIN_LITERAL_OVERLAP`). Never-fail functions are excluded |

Two functions in the same module that share target and check kind are not flagged as duplicates; that is the example-series rule. The literal-overlap threshold was set on the live tree on 2026-10-22. With target and check-kind sets alone, 855 functions in 160 modules were flagged, which mostly meant "two tests use the same class". With an overlap of 0.8, 25 were flagged; 0.5 gave 82 and 1.0 gave 21.

### Example series
In one module, **3 or more** (`SERIES_MIN_FUNCTIONS`) non-parametrized test functions qualify when they:
- have the same non-empty set of checked targets;
- have the same body skeleton, meaning the AST with every literal replaced by one placeholder;
- do not all carry the same literals.

The column value is the number of series. `functions` is the total of their functions. Each series lists its shared targets, its check sequence, its size and the function names. A table-driven `parametrize` is the form the series would take, so parametrized functions are never counted. The live tree on 2026-10-22 gave 32 series. With target and check sequence alone (no skeleton) it gave 267, mostly ordinary tests of one function.

## Hinweis (part 2)

```
hinweis = min(3, [never_fail_suspicion > 0] + [duplicate_suspicion > 0] + [example_series > 0] + [empty_reach])
```

Each signal is worth one point, the total is capped at 3, and nothing else enters. If any of the four inputs is UNKNOWN, the Hinweis is UNKNOWN with the reasons, which always happens for node tests. `weight` = never-fail functions + duplicate functions + functions in series. It only orders ties.

- **`look_first`** (`latest.json`): the 20 modules (`LOOK_FIRST`) with Hinweis > 0, ordered by Hinweis descending, then weight descending, then path.
- **Aggregates per world, owner folder and system:**
  - Hinweis distribution `{0,1,2,3,UNKNOWN}`;
  - `hinweis_2_3_modules`;
  - sums of the three suspicion columns, plus the number of modules with each;
  - `empty_reach_modules`;
  - `unreached_production_files`.

---

## Writing new tests

A new or expanded test is admitted only when it justifies all of:

- **Harm:** Severity (what slips through: critical, high, low) × Likelihood (high, medium, low, with evidence such as churn of the guarded path).
- **Plausibility:** the fault is one a real change can introduce.
- **Effectiveness:** independent evidence that the test detects that fault.
- **Uniqueness:** no existing test or engine guard already catches it.
- **Economy (Cost):** seconds per run × runs per week, plus maintenance.

Harm is weighed against cost: critical × high runs at every gate; critical × low runs at T3 only or is rebuilt cheaper; low × low is not written. Without a justification the default is reject. A test proves product behaviour; a test whose subject is a test name, node id, count or catalog entry is not admitted.

Three or more cases of the same rule are written as one table-driven test (`@pytest.mark.parametrize`), each row with its own expectation, never as a series of near-identical functions. Every new test carries its criticality tier: A (critical state, all gates) unmarked; B (effective, no consequential fault) `tier_b`, T3 only; C (pure form) is not written. A merge never folds an A test into a B keeper.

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
- **`production_loc` uses the committed import map.** A changed module the map does not name is UNKNOWN there, never zero.
- **Suspicions are syntax, not behaviour.** A test that asserts inside a fixture or in a helper from another file looks like `NO_ASSERTION`. A test that only expects "no exception" is `NO_ASSERTION` by design.
- **Hinweis ranks where to look; it never decides.** `disposition` stays empty until a human records one.
- **Gegenstand is a heuristic.** `targets` lists every resolved reference, so a reader can check the class.
- **Collection imports the product test modules.** It runs with `-B` and `-p no:cacheprovider` from the product root. The run then compares HEAD and `git status --porcelain` before and after, and refuses to write on any difference (exit 3).

## Invariants

- No file under the product worktree is written, except the reports directory when its `latest.json` is git-ignored; there, `snapshots/` is the one versioned output (one new file per run).
- No gate, plan or development-tooling code is executed or imported.
- A missing observation is UNKNOWN with a reason, never zero.
- Reports contain no verdict, recommendation or disposition.

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider Gepetto\Epoptis\dependency_reporting\tests\test_test_justification.py
```

The tests live in the Epoptis test tree that the gate catalog already runs. A new folder there would hold unowned tests.

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
