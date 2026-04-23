# BL-046 Slice 0 — AP-8 Evidence: Schema Equivalence

**Date:** 2026-04-23
**Governing handoff:** BL-046 Slice 0 Phase 2 — Implementation Handoff (§4.5, §4.6, §4.7)
**Commit scope:** AP-8 (`feat(registry): extract v1 schema and drop legacy metadata`)
**Purpose:** Persistent record of the one-shot extraction verification and the mandatory Session B adoption procedure. Staged here for inclusion in the Session A closing handoff.

---

## 1. Verification Method

`workspace/verify_extract.py` (one-shot, deleted after successful run):

1. Apply migrations `001_initial_schema.sql` + `002_drop_legacy_schema_meta.sql` to a fresh temp SQLite DB via `MigrationRunner`.
2. Dump domain schema of both the temp DB and the live `Gepetto/EC/registry/data/registry.db` via `adopt._dump_domain_schema` (filter: exclude `sqlite_%` and `_%` prefixed tables).
3. Normalize both via `adopt._normalize_sql` (collapse whitespace, strip trailing semicolons, tighten punctuation adjacency).
4. Compare element-wise.

**Equivalence criterion: normalized schema equivalence**, not byte-equivalence. `_normalize_sql` intentionally smoothes whitespace differences. The unnormalized listings in this particular case happen to be byte-identical because the migration file was extracted verbatim from `store.py._SCHEMA_SQL`; the contract, however, is the normalized form.

## 2. Result

| Aspect | Value |
|---|---|
| Migrations applied to temp DB | `[1, 2]` |
| Expected dump | 3 indexes + 2 tables = 5 statements |
| Actual dump | 3 indexes + 2 tables = 5 statements |
| Normalized diff | **empty** |

After migration 002 runs against the temp DB, the temp DB also lacks `_schema_meta` (never created by migration 001; `DROP IF EXISTS` is a no-op). The `_%` filter in `_dump_domain_schema` is therefore semantically redundant on the expected side but preserved for parity with `adopt.py` — the same filter is applied on both sides without special cases.

## 3. Live DB domain schema (actual)

```sql
CREATE INDEX idx_ri_device ON runtime_instances(device)

CREATE INDEX idx_ri_model_id ON runtime_instances(model_id)

CREATE INDEX idx_ri_runtime ON runtime_instances(runtime)

CREATE TABLE models (
    model_id            TEXT PRIMARY KEY,
    display_name        TEXT NOT NULL,
    model_family        TEXT,
    parameter_count     TEXT,
    quantization        TEXT,
    -- Sedcard (populated later by E³, Epoptis, manual)
    training_language   TEXT,
    strengths           TEXT,
    response_time_avg   REAL,
    work_quality        REAL,
    reasoning_depth     TEXT,
    notes               TEXT,
    registered_at       TEXT NOT NULL
)

CREATE TABLE runtime_instances (
    runtime_profile_id  TEXT PRIMARY KEY,
    model_id            TEXT NOT NULL
                        REFERENCES models(model_id),
    -- Runtime identification
    runtime             TEXT NOT NULL,
    device              TEXT NOT NULL,
    container_image     TEXT,
    container_name      TEXT,
    runtime_version     TEXT,
    -- Network
    endpoint            TEXT,
    health_url          TEXT,
    port                INTEGER,
    -- Lifecycle scripts
    start_script        TEXT,
    stop_script         TEXT,
    -- Capabilities
    max_seq_len         INTEGER,
    capabilities        TEXT DEFAULT '{}',
    -- Warmup config
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,
    -- Agent Spec data (C3 resolver config, NULL for non-Agent-managed)
    agent_spec          TEXT,
    -- Runtime state (mutable, updated by S2)
    runtime_status      TEXT DEFAULT 'idle',
    last_updated        TEXT NOT NULL,
    registered_at       TEXT NOT NULL
)
```

## 4. Generated DB domain schema (expected, from migrations 1 + 2)

**Byte-identical** to the live DB listing in §3. Full listing omitted to keep this document short; reproducible at any time by running `MigrationRunner(<tmp_db>, <migrations_dir>).migrate_up()` followed by `adopt._dump_domain_schema(<tmp_db>)` on a fresh temp SQLite file.

## 5. Live CLI status check after AP-8

```
PS D:\Lab> D:\Lab\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status --db registry
registry | needs_adoption | current=- | expected=2
  recovery: python -m Gepetto.persistence adopt --db registry --as-version 2
PS D:\Lab> echo "exit=$LASTEXITCODE"
exit=1
```

The CLI correctly classifies the live DB as `NEEDS_ADOPTION` against an expected-version of 2. The auto-suggested recovery is a one-shot `adopt --as-version 2` — **Session B must not follow this suggestion**, see §6.

## 6. Session B Adoption Procedure — Two-Step, Mandatory

The CLI's auto-suggested `adopt --as-version 2` is architecturally wrong for this specific transition and would produce an honesty gap. Reasoning:

- `adopt` **only** verifies the domain-schema fingerprint and records one row in `_schema_version`. It does **not** execute migrations.
- A one-shot adoption at v=2 would record `(version=2, description='drop_legacy_schema_meta')` while `_schema_meta` remains physically present on disk.
- The fingerprint check would still pass because `_schema_meta` is filtered out by the `_%` rule in `_dump_domain_schema`.
- Resulting state: DB claims v=2 but `_schema_meta` is still there. `_schema_version` lies about the DB's physical state.

### Correct sequence (execute in this exact order)

**Pre-session backup (mandatory per concept §5.2):**
```powershell
copy D:\Lab\Gepetto\EC\registry\data\registry.db D:\Lab\Gepetto\EC\registry\data\registry.db.pre-slice0.bak
```

**Step 1 — Adopt at v=1** (fingerprint match against migration 001, record v=1):
```powershell
D:\Lab\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence adopt --db registry --as-version 1
```
Expected: `registry: adopted at version 1 (initial_schema)`. After this step, `_schema_version` contains exactly one row `(1, <now>, 'initial_schema')`; `_schema_meta` is untouched (still physically present).

**Step 2 — Execute migration 002** (physically DROPs `_schema_meta`, records v=2):
```powershell
D:\Lab\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence migrate up --db registry --target 2
```
Expected: `registry: applied 002`. After this step, `_schema_meta` is gone; `_schema_version` has a second row `(2, <now>, 'drop_legacy_schema_meta')`.

**Step 3 — Verify end state:**
```powershell
D:\Lab\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence status --db registry
```
Expected: `registry | ok | current=2 | expected=2`, exit 0.

## 7. Why the Two-Step Procedure is not Automatable Here

Slice 0 deliberately keeps `adopt` and `migrate up` as two separate concerns:

- `adopt` is the "I have an existing legacy DB, put it under framework control at this version" ritual.
- `migrate up` is the "I have a framework-controlled DB, advance its schema" ritual.

Merging them would conflate two orthogonal operations and reintroduce exactly the kind of automatic-state-mutation hazard that caused the rollback incident (concept §1). The awkwardness of the two-step Session B procedure is the price paid for that separation and is accepted deliberately.

The CLI's auto-suggested recovery command is produced from `BootstrapResult.recovery_command` using the highest discovered migration version. Making it aware of the two-step exception for this specific transition would require ad-hoc logic that only applies to registry adoption once, is gone after Session B, and would clutter the general recovery-hint machinery. The Session B playbook (this document + the closing handoff) overrides the hint manually.
