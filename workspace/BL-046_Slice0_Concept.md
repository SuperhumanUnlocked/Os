# BL-046 Slice 0 — Persistence Infrastructure Concept

**Version:** v0.4
**Date:** 2026-04-22
**Governing document:** `workspace/BL-046_Charter.md` (v0.6)
**Scope:** Persistence infrastructure for system databases. Binding precondition for Slice 1 (MK Governance DB) and Slice 2 (EC Schema Consolidation).

---

## 1. Context

The rollback from Phase 4.1.1x Breakout BL-032 (2026-04-18) exposed that Gepetto's system databases lack schema-version validation at startup and lack a deterministic rebuild path from Git-versioned sources. A v1 codebase stood against a v2 database file; nothing detected the mismatch.

Charter §9 declares that no further changes to system databases proceed until this gap closes. Slice 0 closes it.

**In scope:**

1. Custom minimal migration runner
2. Per-store `schema_version` tracking
3. Bootstrap state verification (read-only, strict)
4. Start_Gepetto_Workbench.ps1 preflight rewire
5. Adoption of existing `EC/registry.db` into the new framework (no schema change)
6. Removal of redundant registry-check code in Router and M² (see §3.3)
7. CLI tooling for migration and status

**Out of scope:**

- MK governance DB schema (Slice 1)
- EC registry schema changes (Slice 2)
- Generator infrastructure (Slice 3)
- Knowledge database lifecycle (separate WP)
- EC seed files (not required for adoption path; deferred until a real fresh-install requirement exists)

**Scope-cut principle:** Slice 0 builds only as much infrastructure as the existing `EC/registry.db` requires today. No speculation, no preemptive MK scaffolding.

---

## 2. IST Analysis

Source: IST-Report "Registry Persistence" (2026-04-22) and Pre-Execution Analysis (2026-04-22).

**What exists today:**

- `migrate.py` — one-shot YAML import, not a migration framework. No versioning, no rollback.
- `bootstrap.py` — preflight check that **reads** schema version into a log line but **does not compare** against expected value. Root cause of the rollback incident.
- `store.py._SCHEMA_SQL` — DDL embedded in Python. Creates three tables (`models`, `runtime_instances`, `_schema_meta`) and three indexes. Schema version set via `INSERT OR IGNORE` — no update mechanism. Executed unconditionally on every `RegistryStore.__init__`.
- `data/registry.db` — live, 68 KB, v1 schema, 22 profiles, WAL-mode.
- `data/backups/` — 221 JSON snapshots per write operation. Forensic layer. Remains unchanged.

**What the rollback revealed beyond `bootstrap.py`:**

The pre-execution analysis found that Router (`service.py:149`) and M² (`service.py:344`) each contain their own registry-check logic with error messages pointing at `migrate.py`. This is **duplicated defensive code** that triggers on direct `python -m` starts of individual services. Gepetto is a verbund system — individual services have no operational use outside the full workbench. The duplicate checks serve no real purpose; they are removed in this slice (§3.3).

**Test-fixture observation:**

The primary `store` fixture in `test_store.py:59` is consumed by ~180 individual tests. Any change to auto-create behavior ripples through the fixture, not through individual tests. The fixture rewrite is the real work; individual test changes are minimal (~9 direct instantiations across the suite).

---

## 3. Design Decisions

### 3.1 Git stores plans, not databases

Live `.db` files remain `.gitignore`d. Git stores migrations and seeds only.

Binary SQLite files are unreviewable in diff and unmergeable across branches. Operational data (future governance DB) will contain sensitive entries. Windows SQLite locking makes `git checkout` unsafe on live DBs. Charter KR-18 explicitly requires versioned *sources*, not versioned products.

### 3.2 Custom minimal runner

~150-200 LOC, stdlib `sqlite3` only. No Alembic, no external dependency.

Two small SQLite DBs, no ORM, no cross-DB foreign keys, no branch revisions. Gepetto builds core infrastructure in-house consistently. Alembic's value (auto-generate from SQLAlchemy, branch revision trees) does not apply; Gepetto uses raw SQL.

Responsibilities: discover migration files, read current schema version, apply pending migrations in numeric order (one transaction per migration), update `schema_version` after each success, halt on error.

Non-responsibilities: no down-migrations (downgrade is manual from backup), no branch revisions, no cross-DB orchestration.

### 3.3 Single source of truth for preflight

Slice 0 consolidates registry-state verification into exactly one mechanism: `Gepetto.persistence.bootstrap.check()`, invoked once by `Start_Gepetto_Workbench.ps1` before any service launches.

The duplicate check-code blocks in `Router/service.py` (around line 149) and `M2/service.py` (around line 344) are **removed without replacement**. Rationale:

- Gepetto is a verbund system. Individual services are not meant to run standalone in production. Direct `python -m`-starts occur only in debug or test contexts, where developer-facing errors in logs are acceptable and in fact useful feedback.
- Duplicate checks with different implementations are themselves a drift risk — exactly the class of problem this slice addresses.
- Centralizing to one preflight makes future changes (Slice 1 adds MK check) surgical.

No code is preserved as "defense in depth". The principle applies: every line of code must have a real purpose in Gepetto.

### 3.4 Schema version tracking: per-store table

Each DB carries its own `_schema_version` table. No shared registry.

```sql
CREATE TABLE _schema_version (
    version      INTEGER PRIMARY KEY,
    applied_at   TEXT    NOT NULL,
    description  TEXT    NOT NULL
);
```

One row per applied migration. `MAX(version)` = current schema version. Empty table = version 0.

Replaces the existing `_schema_meta` table from `store.py`. Per-store tracking respects Charter KR-15 (physical store separation).

### 3.5 Seed format: SQL

When seed files eventually exist, they are `.sql`. Same format as migrations. One mechanism, one mental model.

**For Slice 0: no EC seed file.** The live DB is brought under framework control via adoption (§3.7). Creating a speculative seed for a fresh-install path that no current workflow exercises would be throwaway work.

Operator-friendly input formats (e.g. `governance import-clients clients.yaml` in future tooling) are a separate concern (bedienformat, not seed format) and belong to domain-specific tooling, not to the persistence foundation.

### 3.6 Bootstrap behavior: strict verification only

Bootstrap verifies state. It never modifies state.

| DB file state | Schema version state | Action |
|---|---|---|
| Missing | — | Abort. Log: run `persistence migrate up --db <n>`. |
| Exists, empty | — | Abort. Log: run `persistence migrate up --db <n>`. |
| Exists, tables present | `_schema_version` missing | Abort. Log: run `persistence adopt --db <n> --as-version N`. |
| Exists | version == expected | Pass. |
| Exists | version < expected | Abort. Log: run `persistence migrate up --db <n>`. |
| Exists | version > expected | Abort. Log: code appears older than DB. |

No auto-create. No auto-migrate. No auto-seed. All state changes are explicit operator CLI actions. A fresh install is a deliberate ritual; silent startup mutation caused the rollback incident.

### 3.7 Adoption of the existing `registry.db`

The live `registry.db` predates the framework. It has no `_schema_version` table. A one-shot adoption brings it under control:

```
python -m Gepetto.persistence adopt --db registry --as-version 1
```

Two-layer defense:

1. **Refusal layer:** Rejects if `_schema_version` already exists and is non-empty.
2. **Fingerprint layer:** Dumps the DB's `sqlite_schema` and compares against the expected schema from `001_initial_schema.sql`. Byte-identical after whitespace/quoting normalization. Rejects with diff on mismatch.

What adoption does: insert one row into `_schema_version` after verification. That's all.

What adoption does not: move data, reconstruct state, seed, or transform.

The 22 existing profiles remain exactly where they are. "Import" is not the right word for this operation and is not used in Slice 0.

### 3.8 Directory layout

```
Gepetto/
├── persistence/                         ← new module
│   ├── __init__.py
│   ├── runner.py
│   ├── bootstrap.py
│   ├── adopt.py
│   ├── cli.py
│   └── tests/
├── EC/
│   └── registry/
│       ├── migrations/
│       │   └── 001_initial_schema.sql   ← Git-tracked
│       ├── data/
│       │   └── registry.db              ← .gitignore'd
│       ├── store.py                     ← DDL removed
│       ├── bootstrap.py                 ← thin wrapper over Gepetto.persistence
│       └── (migrate.py)                 ← retained, archived after Slice 2
└── MK/                                  ← populated in Slice 1
```

Placement of `Gepetto/persistence/` at top level (not under EC/) reflects that the runner serves multiple domains. The ownership question (whether persistence eventually belongs inside an EC "systemservices" subdirectory alongside `config/`) is deferred until Slice 1 provides a second real consumer.

### 3.9 CLI

```
python -m Gepetto.persistence <command> [options]
```

| Command | Action |
|---|---|
| `status` | Show schema version of known DBs vs. expected. Exit 0 if all match. Read-only. |
| `migrate up --db <n>` | Apply pending migrations. Creates DB if missing. Explicit. |
| `migrate up --db <n> --dry-run` | Print plan, no changes. |
| `migrate up --db <n> --target N` | Apply up to version N. |
| `adopt --db <n> --as-version N` | One-shot adoption with fingerprint check. |
| `seed --db <n>` | Apply seed files to DB at expected schema version. Refuses if target tables are non-empty (`--force` overrides). No EC seeds exist in Slice 0; command is implemented and tested so Slice 1 can use it directly for the MK bootstrap-operator seed. |

---

## 4. Affected Files

### 4.1 New

| Path | Purpose |
|---|---|
| `Gepetto/persistence/__init__.py` | Package init |
| `Gepetto/persistence/runner.py` | `MigrationRunner` |
| `Gepetto/persistence/bootstrap.py` | Read-only preflight |
| `Gepetto/persistence/adopt.py` | Adoption with fingerprint verification |
| `Gepetto/persistence/cli.py` | `python -m Gepetto.persistence` |
| `Gepetto/persistence/tests/*.py` | Unit + integration tests |
| `Gepetto/EC/registry/migrations/001_initial_schema.sql` | Extracted v1 DDL |

### 4.2 Modified

| Path | Change |
|---|---|
| `Gepetto/EC/registry/store.py` | Remove `_SCHEMA_SQL`, remove `_schema_meta` references, remove executescript call in `__init__`. Assume DB prepared. |
| `Gepetto/EC/registry/tests/test_store.py` | Rewrite `store` fixture (line 59) to prepare DB via runner before `RegistryStore()`. Adjust ~3-5 direct instantiations that test schema-creation behavior explicitly. |
| `Gepetto/EC/registry/tests/test_admin.py` | Adjust ~3 direct instantiations. |
| `Gepetto/EC/registry/tests/test_migrate.py` | Adjust ~2 bootstrap-related instantiations. |
| `Gepetto/EC/registry/tests/test_spec_generator.py` | Adjust `store` fixture. |
| `Gepetto/EC/router/service.py` | Remove registry-check block (around line 149). |
| `Gepetto/M2/service.py` | Remove registry-check block (around line 344). |
| `Start_Gepetto_Workbench.ps1` | Replace existing `python -m Gepetto.EC.registry.bootstrap --check` call (Phase 1) with `python -m Gepetto.persistence status`. |

### 4.3 Removed

| Path | Reason |
|---|---|
| `Gepetto/EC/registry/bootstrap.py` | Replaced by `Gepetto.persistence.bootstrap.check()` called directly from the start script. No remaining caller. Keeping it as a thin wrapper would preserve dead code (including the backup-staleness warning, which no longer has an entry point). Deleted cleanly. |

### 4.4 Untouched

- `migrate.py` — retained for historical reference, archived after Slice 2.
- `models.py` — no schema change.
- `admin.py` — CRUD surface unaffected.
- `data/backups/` — forensic JSON backups continue unchanged; the write-side logic that creates them lives in `store.py` and is not touched by Slice 0.

---

## 5. Implementation Order

Split by risk profile into two sessions. Session A is fully additive (plus two minor code removals that eliminate dead paths). Session B flips the active behavior in a tight sequence.

### 5.1 Session A — no production-path risk, spread across chats as needed

APs in this session are either fully additive (new module, new files) or remove code that is dead under normal workbench startup. The live `registry.db` is not touched. Services launched via `Start_Gepetto_Workbench.ps1` continue to run unchanged.

Trade-off accepted: direct-start debug paths (`python -m Gepetto.EC.router.service` etc.) intentionally lose their duplicate registry-check after AP-8. This is consistent with the verbund-system principle (§3.3) — debug starts are developer-facing and Python stack traces are acceptable feedback.

| AP | Deliverable | Verification |
|---|---|---|
| 1 | Feature branch `feature/bl-046-slice-0-persistence` | `git branch` |
| 2 | `Gepetto/persistence/` scaffold (empty module stubs) | `python -c "import Gepetto.persistence"` |
| 3 | `runner.py` complete, unit tests | `pytest Gepetto/persistence/tests/test_runner.py` |
| 4 | `bootstrap.py` complete (read-only, 6-state table), unit tests | `pytest .../test_bootstrap.py` |
| 5 | `adopt.py` complete (refusal + fingerprint layers), unit tests | `pytest .../test_adopt.py` |
| 6 | `seed` CLI subcommand + seed-application logic (refuses on non-empty target, `--force` override). No seed files used in Slice 0; implementation verified with unit tests against synthetic seeds. Ready for Slice 1. | `pytest .../test_seed.py` |
| 7 | CLI entry (`status`, `migrate up`, `adopt`, `seed`), integration tests | `python -m Gepetto.persistence status` runs |
| 8 | Extract `001_initial_schema.sql`, prove equivalence against live DB (byte-identical `sqlite_schema` dumps) | dump diff empty |
| 9 | Remove registry-check blocks from `Router/service.py` and `M2/service.py`. Services function normally under workbench startup because Phase 1 preflight still enforces validity. | Test suite green; manual workbench start succeeds |

**State after Session A:** New persistence module exists, is fully tested, is CLI-callable including `seed`. Router and M² no longer duplicate preflight logic. Live `registry.db` is untouched; `store.py` still auto-creates schema as before. Nothing else has changed.

Natural pause point. Triangle Review recommended here before Session B.

### 5.2 Session B — activation, single focused sitting

**Pre-session backup:**
```powershell
copy D:\Lab\Gepetto\EC\registry\data\registry.db D:\Lab\Gepetto\EC\registry\data\registry.db.pre-slice0.bak
```

Sequence is mandatory; each step leaves the system in a consistent state.

| AP | Deliverable | Verification |
|---|---|---|
| 10 | Run `python -m Gepetto.persistence adopt --db registry --as-version 1` against live DB. Fingerprint check verifies schema match; one row inserted into new `_schema_version` table. | `persistence status` reports registry v1 |
| 11 | Test-fixture refactor first: rewrite `store` fixture in `test_store.py` to prepare DB via runner, verify full test suite passes. Only then: remove `_SCHEMA_SQL` and `_schema_meta`-references from `store.py`; `RegistryStore.__init__` assumes prepared DB. | 1036-test baseline passes (with ~9 test adjustments) |
| 12 | Delete `EC/registry/bootstrap.py`. Verify no remaining imports anywhere in the codebase. | `grep -r "registry.bootstrap" Gepetto/` empty |
| 13 | Replace `bootstrap --check` call in `Start_Gepetto_Workbench.ps1` Phase 1 with `python -m Gepetto.persistence status`. Add `-SkipPreflight` emergency flag. | Full workbench starts cleanly |

**Service restart window:** One restart between AP-11 and next startup (to pick up new `store.py`). Seconds.

### 5.3 Session C — closure

| AP | Deliverable |
|---|---|
| 14 | Update `master.md` §6. Archive `WP_BL-032.md` if not already moved. Full test run. Merge commit + handoff to Slice 1. |

---

## 6. Testing

**Principle:** The live `registry.db` is never touched by automated tests.

**Test layers:**
- Unit: `MigrationRunner`, `bootstrap.check`, `adopt` refusal + fingerprint logic.
- Scenario: each row of the §3.6 state table as a dedicated test.
- Integration: full migrate-and-verify cycle on temp DB.
- Regression: existing 1036-test baseline must pass after Session B.

All tests use `pytest --basetemp=C:\Temp\pytest-gepetto` per existing project convention.

**Key pre-AP-10 step (explicit):** The `store` fixture in `test_store.py:59` feeds ~180 consumer tests. AP-10 must rewrite this fixture correctly before removing auto-create from `store.py`; if the fixture breaks, the baseline breaks at scale. Fixture rewrite is tested standalone first, then `store.py` is modified.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| Adoption fingerprint false-negative (legitimate DB rejected) | Before Session B: generate fingerprint from live DB copy and from extracted SQL, verify match manually. AP-7 already does this end-to-end. |
| Adoption corrupts live DB | Single INSERT in a new table. Reversal: `DROP TABLE _schema_version`. Pre-session backup provides second layer. |
| Test fixture rewrite breaks baseline | AP-10 explicitly does fixture first, `store.py` second. Fixture rewrite is its own verification step. |
| Start script preflight false-positive blocks startup | Emergency `-SkipPreflight` flag (AP-12). Failure messages include exact recovery commands. |
| Router/M² removal breaks direct-start debug workflow | Accepted. Direct-start is developer-only and developers see Python stack traces. Verbund-system principle (§3.3). |
| Session B interrupted mid-sequence | Each AP leaves system consistent. Resume from next AP. No intermediate state is broken. |

---

## 8. Handoff to Slice 1

Slice 1 can proceed when:
- `Gepetto.persistence` is on master, tested, documented.
- `EC/registry.db` is adopted and passes preflight under the new framework.
- Start script preflight is wired.
- Router and M² no longer contain duplicate registry checks.

Slice 1 then creates `MK/governance/migrations/001_initial_schema.sql`, adds a minimal bootstrap-operator seed (`MK/governance/seeds/001_bootstrap_operator.sql`), and uses the already-implemented `seed` CLI command to apply it during initial MK setup. No runner changes expected.

---

## 9. Review Anchors

Positions this concept takes that reviewers may challenge:

1. **Placement of `Gepetto/persistence/` at top level** vs. under EC. Ownership reconsidered after Slice 1.
2. **Strict-verify-only bootstrap.** No auto-anything. Explicit over convenient.
3. **No EC seed in Slice 0.** Adoption covers the only real use case today.
4. **Removal of Router and M² registry checks.** Verbund-system argument; every line of code must have a purpose.
5. **SQL-only for migrations and seeds.** Foundation-layer consistency. Operator-friendly formats belong to domain tooling, not to the foundation.