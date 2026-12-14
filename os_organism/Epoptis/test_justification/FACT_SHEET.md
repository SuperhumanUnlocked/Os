# Epoptis Test Justification Report — Fact Sheet

**Component:** `os_organism.Epoptis.test_justification` · **Status:** pilot

Observation only: facts about each product test module, never a verdict, recommendation,
disposition or gate result. It runs no gate and imports only the standard library and this
package; development tooling (run archive, import map) is read as plain JSON data, never
imported or executed. Test admission is decided by the project's test strategy, not here:
this report and `disposition.json` are optional diagnostics, not mandatory per-test entries or a
gate.

## Interface

Run from the lane root with the root `.venv` interpreter (`os_organism` is not installed in the
venv):

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -B -m os_organism.Epoptis.test_justification.report --print-md
```

| Flag | Default | Effect |
|---|---|---|
| `--product-root` | three levels above the module (the lane root) | Observed worktree |
| `--product-python` | `<root>\.venv\Scripts\python.exe` | Root-world collection interpreter; the assessment world always uses `<root>\os_organism\E3\assessment\.venv\Scripts\python.exe` |
| `--reports-dir` | `os_organism/Epoptis/dependency_reporting/reports/test_justification/` | Output directory (see write rules) |
| `--run-archive` | `<git common dir>\gepetto-run-archive` | Run records for cost and frequency |
| `--no-archive` | off | Cost and frequency become UNKNOWN |
| `--no-collect` | off | No pytest child; cases UNKNOWN; rows from `test_*.py` in test trees |
| `--collect-timeout` | 900 s | Per world |
| `--cohort MODULE` | none, repeatable | Adds a `cohort` total over the named modules |
| `--print-md` | off | Also print the markdown view |

| Exit | Meaning |
|---|---|
| 0 | Report written |
| 2 | A git read failed (`ObservationError`), or a usage error (argparse); nothing written |
| 3 | The worktree (HEAD or `git status --porcelain --untracked-files=all`) differed after observation; nothing written |
| 4 | Reports directory refused; nothing ran |

## Write rules and invariants

- **Reports directory refusal (exit 4, checked before anything runs):** refused if it or any
  ancestor holds `release.json` (inside a release root), or if it lies inside the product
  worktree and `<dir>/latest.json` is not git-ignored (`git check-ignore --no-index`).
- **Unchanged-worktree check (exit 3):** collection imports the product test modules (run with
  `-B -p no:cacheprovider` from the product root); HEAD and porcelain status are compared before
  and after, and any difference writes nothing.
- **Write order:** the snapshot, `latest.json` and `latest.md` are written only after that check
  passed, each atomically (temp file in the same directory, then `os.replace`).
- No file under the product worktree is written except the reports directory; there
  `snapshots/` is the one versioned output (one new file per run). `latest.*` are ignored by
  `.gitignore` (`…/reports/test_justification/*`).
- No gate, plan or development-tooling code is executed or imported.
- A missing observation is UNKNOWN with a reason, never zero.

## Output

| File | Role |
|---|---|
| `latest.json` | Complete record, schema `gepetto-test-justification-v2`; replaced per run, not versioned |
| `latest.md` | Lossy view (German headings); replaced per run, not versioned |
| `snapshots/<YYYYMMDD-HHMM>-<product-sha12>-<devinfra-rev12>.json` | One new file per run, **versioned**; schema `gepetto-test-justification-snapshot-v1` (`history.py`) |

Schema strings are persisted identities: do not rename.

`latest.json` top-level blocks: `schema`, `generated_at`, `source` (root, HEAD, branch, dirty
entries before/after, `worktree_unchanged`, reporter), `provenance` (tag legend), `inputs`
(tracked file count, import map path, per-world collection argv/exit/seconds/nodes/modules),
`rows` (one per tracked test module), `look_first`, `worlds`, `owners`, `system`, `coverage`
(UNKNOWN counts per column, unclassifiable files, collection and archive state, `disposition`:
file state, module count, `unmatched` paths), `history`, optional `cohort`,
`run.duration_seconds`.

Every fact is `{"provenance": TAG, "value": ...}`; `value: null` always carries
`unknown: <reason>`, except `disposition`, which is empty by design.

| Tag | Meaning |
|---|---|
| OBSERVED | Measured now: product bytes, collection, run archive |
| DERIVED | Computed from other facts |
| DECLARED | Read from a committed declaration: the import map `os_organism/E3/quality/catalog_consumers.json` |
| DISPOSITION | Human ruling: `disposition` (empty), and `severity`, `likelihood`, `real_catch` from the disposition file |

### `latest.md` layout (`render.py`)

Only what stands out; full tables and `look_first` are in `latest.json` alone. In order:

1. Header and **System** table, with the archive line.
2. **Auffälligkeiten**: one table per signal, omitted when empty; a cut table ends with
   "… und N weitere":
   - Unerreichte Produktionsdateien (every file, code lines, owner folder);
   - Gegenstand ≠ Produktcode (UNKNOWN included), by cases;
   - top modules by cases;
   - (both previous tables carry disposition columns `S`, `L`, `Real catch` — `✓ n` named faults
     shown detected, `·` not recorded; columns only, nothing ranks or selects by them);
   - top modules by execution seconds (known cost only);
   - comment/code above `COMMENT_RATIO_FACTOR` × the system ratio (test modules; production per
     owner folder);
   - Verdachtshinweise (never-fail, duplicate, example-series), by cases;
   - Test/Code per world: highest and lowest `WORLD_ENDS`, worlds with ≥ `WORLD_MIN_CASES` cases.
3. **Veränderung seit dem letzten Schnappschuss**: the System row and changed scopes only.
4. **UNKNOWN** summary, then **Cohort** when `--cohort` was given.

Constants at the top of `render.py`: `TOP_N` 10, `WORLD_ENDS` 5, `WORLD_MIN_CASES` 20,
`COMMENT_RATIO_FACTOR` 2. Ties sort by path.

### Disposition file

`os_organism/Epoptis/test_justification/disposition.json` (versioned, human-maintained, read from
the observed tree), schema `gepetto-test-justification-disposition-v1`: `modules` maps a test
module path to `severity` and `likelihood` (`H` | `M` | `L` | null) and `real_catch` (list of
`{fault, test}`: a production mutation the module was shown to detect and the test that went
red; empty allowed). The reporter computes none of it. Unnamed module → null with
`unknown: no disposition`; missing or unreadable file → every module that; invalid value → null
with its reason; a path that is no test module of the tree → `coverage.disposition.unmatched`.

## History (`history.py`)

- **Snapshot** per run: `identity` (product HEAD, `git config gepetto.devinfraRevision` or `none`,
  worktree clean); per world (`os_organism/<X>`), per pytest world (`root`, `assessment`: cases
  only) and system: modules, cases, test functions, test lines `.py`
  (code/comment/blank/files), Hinweis distribution, runtime where known. Unknown values are
  `null` with the reason under `unknown`.
- Test functions = the suspicion scan's `of_functions` summed; node tests have none; an
  unscannable module makes the count `null`.
- System runtime = the newest archived T3 span (possibly an older tree). A run that timed fewer
  batches than planned gives `null` (`coverage.archive.timing_run` carries `timed_batches`,
  `planned_batches`).
- **Provenance:** `OBSERVED` when a run wrote it; `DECLARED` when seeded from a committed baseline
  document (`seeded_from` names it). The oldest snapshot
  (`20261021-2045-bd1c5cc4ed96-4940b937b52a.json`) is such a seed: system and pytest-world totals
  only.
- **Previous** = the newest snapshot (by file name, UTC-first) whose identity differs from this
  run's; a re-run at the same identity is skipped. None → the section says so.
- **Comparison:** per scope, before → after (Δ) for cases, test functions, test lines `.py`,
  modules with Hinweis 1 or 2, runtime. `latest.json` carries every scope as `history`.

## Units

- **Row:** a tracked product test module: every module `pytest --collect-only` collects in the
  root world (`os_organism --ignore=os_organism/E3/assessment`) and the assessment world
  (`os_organism/E3/assessment`), plus node tests (`*.test.js|cjs|mjs`). Untracked files are left
  out (two runs on one tree agree); a tracked file deleted in the worktree is left out too.
- **World:** `os_organism/<X>` (E3, EC, M2, MK, Epoptis, persistence, config, tests …);
  `os_organism/<file>` counts as `os_organism`.
- **Owner folder:** `<X>/<package>` (e.g. `E3/devtools`, `EC/router`); a test in a world's own
  `tests/` belongs to `<X>`.

### Counting rules

- **Test code** = a tracked file under `os_organism/`, outside any venv, that is in a `tests` or
  `live_tests` folder, a collected module, a `conftest.py`, or a node test.
- **Production code** = every other tracked `os_organism/**.py` outside a venv.
- **Lines** = `lines.classify_py` for `.py` (docstrings count as comments), `classify_other`
  (code/blank only) otherwise. A file with a NUL byte, not UTF-8, or not tokenizable is listed in
  `coverage.unclassifiable_files`.

World, owner and system blocks sum **files**, not rows (test code includes helpers and
conftests): modules, Gegenstand distribution, cases, test lines `.py` and other, production lines,
two test/code ratios (all lines, code lines), comment/code for tests and production, cost and
frequency. System cost is the newest archived T3 span (first batch start to last batch end); a
world's cost is the sum of its modules' costs and UNKNOWN unless every module is timed
(`partial_seconds` says how much is known).

## Columns

| Column | Fact | Tag | Rule |
|---|---|---|---|
| Gegenstand | `gegenstand` (+ `breakdown`, `targets`, `support_imports`) | DERIVED | heuristic below |
| Umfang | `cases` | OBSERVED | collected nodes; node tests UNKNOWN |
| Umfang | `lines` code/comment/blank | OBSERVED | `lines.py` |
| KPI production LOC | `production_loc` (+ `files`, `code`) | DERIVED | lines of production modules the import map says the module reaches |
| | `import_map_reach` (+ `listed`) | DECLARED | modules the map lists for it; 0 with `listed: false` when unnamed |
| KPI test LOC | `test_loc` | OBSERVED | physical lines |
| KPI test/code ratio | `test_code_ratio` | DERIVED | test LOC / production LOC |
| KPI / Kosten | `execution_cost_seconds` | OBSERVED | node seconds of the newest archived T3 run for a member naming the whole module; else UNKNOWN |
| KPI / Kosten | `execution_frequency` (+ `of_plans`) | OBSERVED | archived plans selecting the module |
| KPI comment/code | `comment_code_ratio` | DERIVED | comment / code lines |
| Reichweite | `reach` (+ `files`, `from_map`, `from_references`, `production_code_lines`) | DERIVED | below |
| Reichweite | `empty_reach` | DERIVED | `reach` is 0 |
| Verdacht | `never_fail_suspicion` (+ `functions`, `of_functions`) | DERIVED | below |
| Verdacht | `duplicate_suspicion` (+ `functions` with partners) | DERIVED | below |
| Verdacht | `example_series` (+ `series`, `functions`) | DERIVED | below |
| Hinweis | `hinweis` (+ `signals`, `weight`) | DERIVED | 0–3, below |
| — | `disposition` | DISPOSITION | empty |
| Risiko | `severity`, `likelihood` | DISPOSITION | from the disposition file |
| Risiko | `real_catch` | DISPOSITION | from the disposition file |

### Gegenstand heuristic

1. Read the module's AST (node tests: relative `import`/`require` specifiers).
2. Resolve to tracked files: imports (absolute and relative); `"os_organism.x.y"` dotted
   literals; string literals and constant path joins (`ROOT / ".githooks" / "pre-push"`,
   `Path(a, "b", "c")`) naming a tracked path. Docstrings and bare string statements are ignored.
3. Imports of test code (helpers, fixtures, `conftest`, functions from another test module) are
   `support_imports`, not subjects.
4. Class each target: **Engine** (`.githooks/**`, `tools/dev-lanes*`, `tools/lane-exec.ps1`,
   `tools/check_import_boundaries.py`, `tools/check-gitattributes.py`, `.gitattributes`,
   `pytest.ini`); **Katalog** (`os_organism/E3/quality/**`,
   `os_organism/E3/devtools/ownership_inventory.json`); **Testcode**; **Produktcode** (everything
   else, docs, migrations and `tools/release` included).
5. Gegenstand = the class with most distinct targets; a tie is `A+B`. No resolved reference →
   UNKNOWN (module reaches its subject via `git ls-files`, a tree walk or a subprocess).

### Import map absence

The map lists a test only under the production modules it imports, so a committed test module
the map names nowhere imports none: `import_map_reach` 0 (`listed: false`), not UNKNOWN. Only a
module `git status` shows as changed and the map does not name is UNKNOWN (the committed map may
not cover it yet).

## Reichweite

Per module, not per test function (the import map is per module; a function-level reach would be
a second, unchecked import analysis).

- `reach.files` = production files the map lists for the module ∪ production files its own
  references resolve to (node tests: relative JS imports).
- `empty_reach`: no production code by either reading; the Gegenstand says whether it is
  Testcode, Katalog or Engine.
- `unreached_production_files` (world, owner folder, system): production files with ≥ 1 code line
  in no module's `reach.files`, grouped by the file's own world/owner. File level, not line
  level; `__init__`/comment-only files left out. Any UNKNOWN reach makes this UNKNOWN
  (`candidates` gives the count).
- Reach is as deep as the map's `tests` lists; no closure is re-derived.

## Verdacht (`suspicion.py`)

Python AST only; node tests UNKNOWN. Pointers, not verdicts: one module's syntax, not fixtures,
runtime values or assertions in helpers of other files.

- **Unit:** a `test*` function at module level or in a class (nested classes included).
- **Production targets:** a call whose dotted name resolves through the module's imports to a
  production module (`core.parse(...)` → `os_organism/A/core.py::parse`); module-local helpers and
  `self.`/`cls.` methods are followed (recursion guarded); calls into a `tests` package are not
  targets. **Checked targets** reach an assertion: inside an `assert`, flowing through local names
  into an `assert` or a checking call, or inside `with pytest.raises/warns`.
- **Checks:** `assert` (kinds `assert <Compare ops>`, `assert call <name>`, `assert not`,
  `assert truthy`) and `raise`; `pytest.raises/warns/fail`, `approx`, `deprecated_call`;
  `self.assert*`; any call whose name starts with or contains `_assert`, `_expect`, `_verify`,
  `_check`, `_require` or `_ensure`; a local helper or method that itself asserts, raises or
  checks.

| Never-fail reason | Rule |
|---|---|
| `NO_ASSERTION` | no check of any kind |
| `TAUTOLOGY` | every check is an always-true `assert`: truthy literal; `x or True`; `a == a`/`is`/`<=`/`>=` with identical **call-free** sides (`f(x) == f(x)` checks determinism, not flagged); `isinstance(x, object)`; a module-level name bound once to a path object |
| `CONSTANT` | every check asserts on literals only, or on module-level names bound once to a literal |
| `CATCH_ALL` | a `try` whose body asserts or calls has a bare/`Exception`/`BaseException` handler that neither raises, asserts nor checks |

| Duplicate kind | Rule |
|---|---|
| `IDENTICAL_BODY` | body without docstring has the same AST as another test function anywhere |
| `SAME_TARGET_SAME_CHECK` | another function **in a different module** has the same checked-target set (≥ 1), the same check-kind set and literal sets with Jaccard overlap ≥ `DUPLICATE_MIN_LITERAL_OVERLAP` (0.8); never-fail functions excluded |

Same-module functions sharing target and check kind are not duplicates (that is the
example-series rule). Why the literal overlap: target and check-kind sets alone flag ordinary
"two tests use the same class"; 0.8 was set on the live tree.

**Example series:** in one module, ≥ `SERIES_MIN_FUNCTIONS` (3) non-parametrized test functions
with the same non-empty checked-target set, the same body skeleton (AST with every literal
replaced by one placeholder), and not all the same literals. Value = number of series;
`functions` = their total; each series lists targets, check sequence, size and names.
Parametrized functions never count (parametrize is the form a series would take).

## Hinweis

```
hinweis = min(3, [never_fail_suspicion > 0] + [duplicate_suspicion > 0] + [example_series > 0] + [empty_reach])
```

Any UNKNOWN input makes the Hinweis UNKNOWN with the reasons (always for node tests). `weight` =
never-fail + duplicate + series functions; it only orders ties.

- **`look_first`** (`latest.json`): the 20 (`LOOK_FIRST`) modules with Hinweis > 0, by Hinweis
  desc, weight desc, path.
- **Aggregates** per world, owner folder, system: Hinweis distribution `{0,1,2,3,UNKNOWN}`,
  `hinweis_2_3_modules`, sums of the three suspicion columns plus modules with each,
  `empty_reach_modules`, `unreached_production_files`.

## Run archive (`archives.py`)

Read as plain JSON; only these shapes are recognised: run records `run-*.json` (`schema_version`
1); an `integrate` record's `integrate.plan.path`; timing sidecars `*.timing.json` beside the plan
(schema `gepetto-gate-timing-sidecar-v2`). The newest integrate record with a readable plan
supplies timing; without a recognised sidecar cost is UNKNOWN, with no fallback to an older run.
Every readable plan counts toward frequency. A plan with a `full_pytest` batch selects the whole
root world minus whole-module deselections. Only T3 plans are archived, so frequency counts T3
only.

## Gotchas

- **Cost is a past run on a past tree.** Compare `coverage.archive.timing_run.target_tip` with
  `source.head` before reading cost as today's.
- **Module cost exists only where a gate member names the whole module file**; directory and
  node-level members cannot be split without a node trace, which is not archived.
- **`production_loc` uses the committed import map**: a changed, unnamed module is UNKNOWN, never 0.
- **Suspicions are syntax.** An assertion inside a fixture or another file's helper looks like
  `NO_ASSERTION`; a "no exception" test is `NO_ASSERTION` by design.
- **Hinweis ranks where to look; it never decides.** `disposition` stays empty.
- **Gegenstand is a heuristic**; `targets` lists every resolved reference for checking.

## Verification

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider os_organism\Epoptis\dependency_reporting\tests\test_test_justification.py
```

The package's only test module lives in `dependency_reporting/tests/`; the DevInfra Family
`epoptis.dependency_reporting` owns this package through it (the package's modules are named one
by one as that Family's extra triggers). Do not add a new test folder under
`test_justification/`: it would hold unowned tests. Tests marked `tier_b` run only at T3; T1/T2
plans deselect them, so prove a `tier_b` edit with a direct run of the command above.
