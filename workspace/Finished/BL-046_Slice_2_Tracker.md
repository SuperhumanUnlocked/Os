# BL-046 Slice 2 — Tracker

**Status:** A-2 PASS · A-3 IN PROGRESS (next chat)
**Branch:** `feature/bl-046`
**Concept:** `workspace/BL-046_Slice_2_Concept.md` v1.0.0
**Charter:** `workspace/BL-046_Charter.md` v0.7.5
**Predecessor:** Slice 1 internally complete (no separate merge — see `master.md` §6)

---

## AP Status

| Phase | AP | Title | Status | Date |
|---|---|---|---|---|
| A | A-0 | Branch + Persistence Gate | **PASS** | 2026-04-26 |
| A | A-1 | Schema migration 003 | **PASS** | 2026-04-26 |
| A | A-2 | Fresh-rebuild seed update | **PASS** | 2026-04-26 |
| A | A-3 | Dataclass + Pydantic schemas | NEXT | — |
| A | A-4 | RegistryStore API extension | open | — |
| A | A-5 | RegistryTooling library | open | — |
| B | B-1 | Live backup + migration | open | — |
| B | B-2a | Sedcard + provenance backfill | open | — |
| B | B-2b | client_id mapping | open | — |
| B | B-2c | Worker governance backfill | open | — |
| B | B-2d | KV-cache + cli_flags backfill | open | — |
| B | B-2e | Verification report | open | — |
| B | B-3 | Fresh-rebuild verification | open | — |
| B | B-4 | Ollama gate + cleanup | open | — |
| C | C-1 | admin.py split | open | — |
| C | C-2 | Spec generator update | open | — |
| C | C-3 | Worker capability source-of-truth cut | open | — |
| D | D-1 | Test cleanup + grep gate + BL-047 absorption | open | — |
| D | D-2 | Full-stack smoke | open | — |
| E | E-1 | Physical cleanup with per-structure gate | open | — |
| E | E-2 | Docs | open | — |
| E | E-3 | Merge + tag + handoff | open | — |

---

## A-0 Result (2026-04-26)

### Branch

Branch eröffnung entfällt — Slice 1 und Slice 2 teilen sich `feature/bl-046`. Slice 1 wird nicht separat gemerged. Branch wurde von `feature/bl046-slice1-mk-governance` auf `feature/bl-046` umbenannt (lokal + remote), Slice-2-Concept v1.0.0 + Charter v0.7.5 + master.md + BacklogMaster v0.23.0 committed (`918c457`).

### Persistence Gate per Charter §9

| Forderung | Antwort |
|---|---|
| Wo lebt der kanonische Migration-Source in Git? | `Gepetto/EC/registry/migrations/` (001_initial_schema.sql, 002_drop_legacy_schema_meta.sql) |
| Wie funktioniert Bootstrap technisch? | `python -m Gepetto.persistence migrate up --db registry` |
| Wie funktioniert Recovery technisch? | (1) Backup aus `Gepetto/EC/registry/data/registry.db.pre-*.bak` zurückspielen oder (2) Fresh: leere DB + `migrate up --db registry` (Schema), danach Daten-Restore via `migrate.py` aus runtimes.yaml + Spec YAMLs |
| Wie verifiziert der Startprozess das Schema? | `python -m Gepetto.persistence status --db registry` (erwartet `OK current=2 expected=2`) |

### Verifikation Live-Status

```
python -m Gepetto.persistence status --db registry
→ registry | ok | current=2 | expected=2
```

PASS.

### Verifikation Fresh-Rebuild

Migrationen 001+002 gegen leeres SQLite-File ausgeführt:

```
Applied: [1, 2]
Tables: _schema_version, models, runtime_instances
Schema-Version: current=2
```

PASS — Recovery-Pfad nachgewiesen.

### Verifikation FactSheet Test-Count

Live-Test-Lauf gegen `Gepetto\EC\registry\tests\` ergibt **266 passed**. FactSheet stand bei 262 — Drift von 4 Tests. Korrigiert in diesem AP (zwei Stellen im FactSheet S0).

---

## A-3 Plan (next chat)

**Goal:** Make the 27 new schema-v3 columns visible in code (Dataclasses + Pydantic schemas).

**Decision: Option A — Flat extension** (no nested grouping). Concept §3.1 lists fields flat; §3.A-3 calls for "Dataclass extension", not refactor. Slice 2 is data consolidation, not code-structure churn. Nested grouping (if ever) is Slice 4+.

**Scope:**

| Step | File | Change |
|---|---|---|
| 1 | `Gepetto/EC/registry/models.py` | Extend `RuntimeInstance` + `InstanceWithModel` with 27 new Optional fields, defaults matching DB defaults |
| 2 | `Gepetto/EC/registry/store.py` | Extend `_INSTANCE_COLUMNS`, `_JOIN_SQL`, `_row_to_instance`, `_row_to_joined` to include new fields |
| 3 | `Gepetto/EC/registry/schemas.py` (new) | Pydantic schemas: `RuntimeInstanceCreate`, `RuntimeInstanceUpdate`, with validators for `*_max_technical >= *_ui_max`, JSON parsing for `cli_flags`/`quirks`/`kv_cache_dtype_allowed`, enum validation echoing DB CHECKs |
| 4 | `Gepetto/EC/registry/tests/test_models.py` (new or extend) | Cover new fields, Optional defaults |
| 5 | `Gepetto/EC/registry/tests/test_schemas.py` (new) | Pydantic validators (max_technical/ui_max invariant, JSON parse, enum reject) |
| 6 | `Gepetto/EC/registry/tests/test_store.py` | Verify `add_instance` round-trip preserves new fields when set; verify defaults when unset |

**Out of scope for A-3:**
- `add_instance` / `update_instance` API extension to *accept* new fields as kwargs — that is A-4 (Store API extension)
- Cross-DB FK validation for `client_id` — that is A-5 (RegistryTooling)
- Backfill from `models` table, governance.yaml, etc. — that is Phase B

**Success criteria:**
- 266 existing tests still green
- New tests added (~30+) for new fields and Pydantic schemas
- `RuntimeInstance(...)` constructible with only old fields (Optional defaults work)
- `RuntimeInstance(...)` constructible with new fields explicitly set
- `_row_to_instance(row)` maps all 48 fields correctly

---

## Notes / Lessons

- Slice 1 hat die gesamte Persistence-Infrastruktur (`Gepetto/persistence/cli.py`, MigrationRunner, Schema-Version-Mechanik, governance-DB-Eintrag) bereits geliefert. Slice 2 erbt sie vollständig. Charter §9 ist für Slice 2 daher kein Aufbau- sondern ein Verifikations-Schritt.
- Registry hat in der aktuellen Schema-Version (v2) **keine Seed-Files**. Befüllung erfolgt historisch über `migrate.py` aus `runtimes.yaml` + Spec YAMLs. Slice-2-Concept §A-2 ("Fresh-rebuild seed update") muss daher als "Migration 003 + ggf. begleitende Backfill-Logik" interpretiert werden, nicht als Seed-File-Update.
- FactSheet-Drift (262 → 266) bestätigt den Wert der Verifikation: ohne A-0-Schritt 3 hätte die Drift unbemerkt im A-1-Test-Lauf zugeschlagen.
- A-1: SQLite akzeptiert CHECK-Constraints in `ALTER TABLE ADD COLUMN` ohne Probleme. Sie erscheinen im `CREATE TABLE`-SQL als Tabellen-Constraints, sind aber funktional an die Spalte gebunden. Kein Pydantic-Fallback nötig für `worker_status` und `created_via` Enum-Validierung.
- A-2: Reine Verifikation, kein Code-AP. Concept §A-2 ("Fresh-rebuild seed update") meinte technisch "Bestehende Code-Pfade müssen gegen Schema v3 weiter funktionieren". Verifiziert durch 266 passing tests gegen Live-DB. Funktioniert weil: (a) `add_model`/`add_instance` explizite Spaltenlisten verwenden (neue Spalten kriegen DB-Defaults), (b) `_row_to_*` Mapper greifen nur auf alte Spalten zu. Neue Felder sind im Code aktuell unsichtbar — das ist Aufgabe von A-3.
