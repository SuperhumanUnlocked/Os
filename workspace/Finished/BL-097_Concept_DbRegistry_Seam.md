# BL-097 — Persistence DB-Registry Seam (cli.py Library-Inversion Fix) — Concept

**Version:** v0.2 (approved) · **Date:** 2026-07-10 · **Parent:** BL-097 (collection)
**Slice:** `Gepetto/persistence/cli.py` + its library consumers
**Status:** COMPLETE (2026-07-10) — AP-0…AP-3 implemented, live smoke PASS (Golden-Path start + `status`); merged `--no-ff`, tag `bl-097-db-registry`. Final: cli.py 1237 → 1076 raw (pure adapter); AST dual guard permanent; suite 2838 passed + 3 skipped.

## 0. Triangle Verdict
- **All three v0.1 overrulings CONFIRMED by both partners:** hard repoints (no transitional re-exports), `cli_handlers.py` rejected, name `db_registry.py`.
- **Amendments integrated (v0.2):** A1 AST-based guard (both) · A2 test-side seam census (ChatGPT) · A3 leaf-parser `set_defaults` binding + behavior-parity acceptance (Gemini/ChatGPT) · A4 db_registry import-purity sharpened, lazy-hook preserved (ChatGPT) · A5 AP-0 branch base = verified green integration baseline (ChatGPT).
- Gemini's open question answered: AST parsing is PRESCRIBED for the guard test, not optional.
- Claude = synthesis author; Mirko = final authority.

## 1. Context / IST (frozen; source: persistence-cli Structure IST, 2026-07-10)
- `cli.py` 1237 raw / 851 eff; stable (Δ0/week); 10 stateless commands, zero shared mutable state; DI-driven tests; **0** `patch("…cli.…")` literals; 2 `monkeypatch.setattr(cli_mod, "load_resilience_policy", …)` in `test_preflight.py` (untouched — symbol stays in cli).
- **Library inversion:** 4 production modules import `make_auto_snapshot_hook` FROM cli.py: `EC/file_service/access_service.py:68`, `EC/registry/cli.py:64`, `EC/file_service/adapters/http_endpoints_ops_clients.py:53`, `MK/governance/cli.py:76`. 5 MK/governance test files + `MK/governance/testing.py` (comment) consume `DEFAULT_DB_REGISTRY` / `expected_version` / `_DEFAULT_DB_REGISTRY` / `main`.
- cli.py's own docstring watchpoint ("move to a neutral persistence module…") is demonstrably crossed.
- Dispatch: argparse subparsers + linear `if args.command ==` ladder (l.1211-1233); `migrate` nests a required `migrate_command` subparser with leaf `up`. Two-place registration per command.
- Package pattern: flat module-per-concern. Suite baseline: 2835 passed + 3 skipped.

### Justification Gate: PASS
| Gate | Result | Evidence |
|---|---|---|
| Resolves architecture mismatch | YES | Domain→CLI import direction; code's own watchpoint crossed |
| Eliminates complexity | YES | Two-place command registration collapses to one |
| Simplifies architecture | YES | cli.py returns to pure adapter/leaf; neutral contract module |
| Fixes demonstrated problem | YES | Inversion live in 4 production modules today |
| Unblocks downstream | YES | Guard + census prevent recurrence |

## 2. Design
**New module `Gepetto/persistence/db_registry.py`** (~130 LOC, flat house pattern, V1.4 header per live namespace convention): `DbSpec`, `_DEFAULT_DB_REGISTRY` + `DEFAULT_DB_REGISTRY`, `_expected_version` + `expected_version`, `make_auto_snapshot_hook`, plus exactly the path constants/imports these need.
**Purity contract (A4):** db_registry.py must NOT import: `argparse`, `sys`, `Gepetto.persistence.cli`, any CLI output/rendering helper, any `cmd_*` handler. `make_auto_snapshot_hook` keeps its existing lazy imports INSIDE the hook/callback — zero new import-time side effects (module import time is now a production path for EC/MK).
**Hard repoints, no shims:** 4 production modules, 5 MK test files, `testing.py` comment, and cli.py itself import from `db_registry`. Zero re-exports remain in cli.py. The crossed watchpoint docstring is removed (fulfilled).
**Architecture guard test (A1/A2)** — new test in persistence tests (precedent: `test_registry_write_surface_guard`), two assertions:
1. *Production guard (AST-based):* walk production `.py` files (excluding `tests/` dirs), parse via `ast`, assert no `ast.Import`/`ast.ImportFrom` resolves to `Gepetto.persistence.cli` in any form (`from …cli import X`, `import …cli`, `import …cli as x`, `from Gepetto.persistence import cli`); plus narrow text scan for `importlib.import_module("Gepetto.persistence.cli")`. Sole allowed importer: `Gepetto/persistence/__main__.py`.
2. *Test-side seam census (AST-based):* test files must not import `DbSpec`, `DEFAULT_DB_REGISTRY`, `_DEFAULT_DB_REGISTRY`, `expected_version`, `_expected_version`, `make_auto_snapshot_hook` from `Gepetto.persistence.cli`. Allowed test imports from cli.py: `main`, `cmd_*`, CLI-private helpers where existing CLI tests require them.
**Dispatch (A3):** each subparser gets `set_defaults(func=cmd_x)` **bound at the LEAF parser** — for `migrate`, on the `up` leaf inside the `migrate_command` group, never on the `migrate` parent. `main` ends `return args.func(args, db_registry)`; the if-ladder is deleted.
**cli.py after:** parser + main + handlers + private helpers, ~1080 raw. Final card verdict: legitimately large (parallel command count) — same class as operation_router/test_worker_loop. NOT split further.

### Explicitly rejected (do not reopen without new evidence)
| Option | Why rejected |
|---|---|
| `commands/` sub-package (IST Variant A) | First sub-package in a flat package; solves only "file is big" |
| `cli_handlers.py` bucket | Relocation, not decomposition; ~800 LOC day one; no consumer/growth/bug |
| Transitional re-exports | Dead compatibility tissue + deferred cleanup; blast radius fully enumerated |
| Handlers into domain modules | CLI adapter code in domain layers = inversion, reversed sign |
| `registry.py` name | Collision with EC Registry / registry.db |
| Grep-only guard | Bypassable (import forms, importlib) and false-positive-prone (comments/strings) |

## 3. Decisions
| ID | Decision | Rationale |
|---|---|---|
| D1 | Extract the library seam (IST Variant B), nothing else structural | Inversion is the disease; size is symptom-only |
| D2 | Module name `db_registry.py` | Collision-free, self-describing |
| D3 | Hard repoints, zero re-exports, one commit | No dead tissue; cleanup in same commit; blast radius enumerated + census-verified |
| D4 | AST-based dual guard (production + test seam census) in same AP | Grep is bypassable; test exclusion alone leaves a test tunnel; σ-Pivot satisfied (guards the boundary built in this WP) |
| D5 | No handler relocation | See §2 rejected table |
| D6 | `set_defaults` dispatch, bound at leaf parsers | Kills two-place-registration error class; parent-binding is the known argparse trap |
| D7 | `main`, `load_resilience_policy` ref, all `cmd_*` stay in cli.py | Keeps the 2 monkeypatches + direct handler-call tests untouched |

## 4. Affected Files
| File | Change |
|---|---|
| `persistence/db_registry.py` | NEW ~130 (moved from cli.py) |
| `persistence/cli.py` | −~130 seam, −~20 if-ladder, +set_defaults lines, watchpoint docstring out → ~1080 raw |
| 4 production modules (§1) | import repoint, 1 line each |
| 5 MK/governance test files + `MK/governance/testing.py` comment | import repoints |
| `persistence/tests/test_db_registry_guard.py` (house-named) | NEW: AST production guard + test seam census |
| `workspace/BacklogMaster.md`, `workspace/master.md` | close-out: BL-097 full verdict + watch state |

## 5. Work Packages
| AP | Content | Commit |
|---|---|---|
| AP-0 | Branch `feature/bl-097-db-registry` from the current green integration baseline — verify: baseline is `master`, HEAD contains tag `bl-097-worker-loop`, clean tree, full-suite baseline `N` recorded | — |
| AP-1 | db_registry.py + all repoints + watchpoint removal + AST guard/census test | `refactor(persistence): extract db_registry seam, fix cli library inversion` |
| AP-2 | set_defaults leaf-bound dispatch, delete if-ladder | `refactor(persistence): argparse set_defaults dispatch` |
| AP-3 | Operator smoke: Golden-Path start (exercises `preflight` via Start_Gepetto_Workbench.ps1) + one manual CLI command (`status`) | — |
| AP-4 | Close-out per checklist: §4 doc rows, persistence FACT_SHEET-analog (verify existence), open-thread enumeration + operator GO, then `--no-ff` merge + tag `bl-097-db-registry` | `docs: BL-097 db-registry slice complete` |

### AP-1 load-bearing acceptance
- All four production `make_auto_snapshot_hook` imports point to db_registry; MK governance registry imports point to db_registry.
- cli.py contains no definitions of the six seam symbols; imports them from db_registry only where internally needed.
- db_registry.py imports no cli/argparse/sys; hook lazy imports preserved (verify: importing db_registry triggers no snapshot/recovery module import).
- Guard test green on both assertions; suite green, count ≥ N+1 (guard adds ≥1).

### AP-2 load-bearing acceptance
- `migrate up` dispatches from the leaf parser; bare `migrate` fails via argparse exactly as today (not AttributeError).
- Unknown command behavior unchanged; `--db` choices still derived from injected `db_registry`; `--help` materially unchanged.
- Direct `main([...], db_registry=tmp_registry)` tests green unchanged; if-ladder gone (`rg "args.command ==" cli.py` → zero).

## 6. Testing
Full Golden-Path suite after every AP (green, count ≥ N; +≥1 from guard). Scoped: `persistence/tests` + `MK/governance/tests`. Static seam census is the guard test itself (runs in every suite pass thereafter — permanent regression protection). Test-change budget: 0 deleted, 0 rewritten, 5 files import-repoints only, +2 to +4 additive (guard + optional parity pins per the additive-pin rule).

## 7. Deferred
None new. cli.py residual size: closed verdict (legitimately large). Re-gate triggers: growth beyond ~1500 raw or a second CLI consumer of the handlers.

## 8. Handoff
Implemented via self-contained WOs (AP-1, AP-2); archived to `Finished/` at close-out only after AP-4's open-thread enumeration + explicit operator GO.
