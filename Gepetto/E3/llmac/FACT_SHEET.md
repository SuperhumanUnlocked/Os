# FACT_SHEET — LLMAC Ledger

**Component:** `Gepetto.E3.LLMAC.Ledger`
**Status:** Active · S2a persistence foundation CLOSED 2026-07-30
**Owner:** Mirko Kubin

The append-only assessment ledger. Events are the only truth; every projection and view is
derived from them and rebuildable from them alone.

---

## Scope

| | |
|---|---|
| DB key | `llmac` (registered in `persistence/db_registry.py`) |
| Role / owner | `llmac_ledger` / `E3` |
| File | `Gepetto/E3/llmac/data/llmac.db` (gitignored) |
| Migrations | `Gepetto/E3/llmac/migrations/` — `001`…`005`, linear |
| Seeds | none. An append-only ledger has no synthetic seed. |
| Baseline | `Gepetto/E3/llmac/backups/llmac_baseline.json` — **`backups/`, never `seeds/`**: a backup artifact, not curated content to reseed from |
| Classification | `Gepetto/E3/llmac/classification_manifest.yaml` — 10 tables / 87 columns, all `seedable-public` under the dated S2b bridge |

Migration channel is `python -m Gepetto.persistence migrate up --db llmac` and only that. The
llmac write commands refuse while a migration is pending; they never migrate as a side effect.

### Migrations

| # | Adds |
|---|---|
| 001 | `ledger_meta`, `events` spine, the 8 append-only projections |
| 002 | the 9 `<table>_effective` views |
| 003 | nullable `subjects.subject_descriptor` + `descriptor_absence_reason`; `runs.legacy_campaign_ref`; `runs_effective.campaign_scope` |
| 004 | `catalog_entries`, `catalog_entries_latest` views |
| 005 | `devices.device_descriptor_ref` |

---

## Modules

| Module | Duty |
|---|---|
| `connection.py` | the one private connection factory and its per-mode SQLite authorizer (append · rebuild · migration · restore · ro); owns the authoritative table list |
| `events.py` | the event contract: 7 classes, two-digest identity, authority and operation-id matrices, reserved projection blocks, dispositions |
| `writer.py` | `append_event()` — the sole production append path; one transaction for the event and all its projections |
| `projector.py` | canonical event → projection-row mapping, row SQL, and the two-database rebuild contract |
| `views.py` | effective-state read API over the views |
| `ingest.py` | harvest-root resolution, v1/v2 manifest readers, raw-tree inventory, plan/execute |
| `bundles.py` | gate bundles and overlays to events; effective-verdict reconstruction |
| `catalog.py` | I9 catalog: authoring, immutability, binding resolution and its four refusals |
| `descriptor.py` | I11 platform chain: capture commands, observation and descriptor schemas, draft derivation, gate check |
| `backup.py` | snapshot export under one read transaction, watermark, staged publication, whole-file restore |
| `integrity.py` | the six ledger-integrity checks and the persistence export-gate adapter |
| `reconcile.py` | three-way accounting over both evidence roots |
| `cutover.py` (package root) | the evidence-root rename procedure, reversible |

---

## Event contract

Seven classes. `event_digest = sha256` over the semantic envelope (`event_class`,
`event_schema_version`, normalized `authority_ref`, `supersedes_event_ref`, `payload_digest`,
`operation_id` when present) — never over `recorded_at` or `ledger_seq`, which is why
re-ingesting a fact reproduces its identity instead of minting a second event.

| Class | May be authorized by | `operation_id` |
|---|---|---|
| `SPECIFICATION_AUTHORIZED` | `catalog:` **or** the `OPERATOR_INTERIM` sentinel (the only class the sentinel serves) | MANDATORY |
| `SOURCE_FACT_INGESTED` | `importer:` | **FORBIDDEN** |
| `RUN_RECORDED` | `run-spec:` | **FORBIDDEN** |
| `EXTRACTION_CORRECTED` | `importer:` · `operator:` · `triangle:` | MANDATORY |
| `INTERPRETATION_ADDED` | `operator:` · `triangle:` · `mk:` · **`legacy:`** | MANDATORY |
| `RECLASSIFICATION_AUTHORIZED` | `triangle:` · `operator:` · `mk:` · **`legacy:`** | MANDATORY |
| `RETENTION_RECORDED` | `operator:` | MANDATORY |

`legacy:` is scope-locked to the two overlay classes and validates for no other. It exists
because pre-ledger artifacts authorize themselves by being the recorded artifact — the identity
migration record names no person, and inventing one would be fiction. A body that merely repeats
its scheme (`operator:operator`) is refused as a placeholder.

The two content-identified classes forbid `operation_id` because their payload digests *are* the
identity; the five decision classes require one, always caller-supplied at the top of the stack —
nothing in this package generates identifiers.

### Dispositions

`provenance_status` ∈ `SEALED` · `UNMANIFESTED` · `RAW_REGISTERED`
`ingest_disposition` ∈ `FACT_ACCEPTED` · `REGISTER_ONLY`, with `REGISTER_ONLY ⇒ evidence_eligible = false`
enforced in the projector, in a table CHECK, and by the authorizer.

`artifact_kind` ∈ `RECORD` · `MANIFEST` · `SIDECAR` · `INVENTORY_MANIFEST` · `RAW_TREE` ·
`RAW_FILE` · `EVIDENCE_BUNDLE` · `OVERLAY_RECORD` · `DEVICE_OBSERVATION`.
Catalog `entry_kind` ∈ `CATALOG_ENTRY` · `RESULT_SCHEMA` · `DEVICE_DESCRIPTOR`.

---

## Read model

Eight projections — `subjects`, `subject_snapshots`, `campaigns`, `runs`, `run_observations`,
`source_artifacts`, `devices`, `overlay_records` — each row bound to its `origin_event_digest`
and `ledger_seq`. All append-only: a successor is a new row, never an update.

Nine `<table>_effective` views resolve what holds now: an event no later event superseded, and
the highest `ledger_seq` per business identity. Superseded rows stay fully readable in the base
tables. `projection_schema_version` is DB-wide (currently 1); a change is a migration plus a full
scratch rebuild, never edited logic over old rows.

A reclassification reinterprets a verdict and does **not** supersede its run (D-S14) — the run,
its observations and its device stay effective, and only the verdict resolves through the
overlay. `supersedes_event_ref` remains reserved for wholesale event replacement and currently
has no production writer.

Parity fixture: `tests/e3/fixtures/gate_effective_verdicts.json` — the 8 real gate verdicts,
captured through `evidence.effective_verdict`, reproduced through `llmac status`.

---

## CLI surface

Verified via `--help`. Ledger commands:

| Command | Purpose |
|---|---|
| `ingest [--dry-run]` | record the harvest transports as `SOURCE_FACT_INGESTED` events |
| `ingest-bundles [--dry-run]` | gate bundles and overlays into the ledger |
| `reconcile` | three-way accounting over both roots; zero-unaccounted exit contract |
| `status` | runs, verdicts and identity — reads the ledger (post-cutover) |
| `ledger-status [--strict]` | head, watermark and unexported count; `--strict` is the stage-close refusal |
| `export` | publish a verified snapshot export and move the watermark |
| `verify` | the six ledger-integrity checks |
| `restore <candidate> --into <path>` | whole-file replace after fail-closed verification |
| `evidence-root-cutover [--execute]` | the reversible evidence-root rename |
| `catalog author\|show\|resolve` | I9 authoring, listing, binding resolution |
| `observe capture\|ingest` | read-only device capture; normalized observation as an accepted fact |
| `descriptor derive\|authorize\|gate` | draft (never authorizes) · operator authorization · the I11 pre-launch gate |

Every ledger command takes `--db` for a scratch copy; the default comes from the DbSpec.

---

## Backup contract

One read transaction (`isolation_level=None` + explicit `BEGIN DEFERRED`) covers the watermark
and every exported row, so the manifest describes a state that existed at one instant. The
manifest binds `exported_through_seq`, `event_count`, `head_event_digest` and `manifest_digest`.

Publication is staged: write and verify in a staging directory, rename atomically, replace the
current-pointer marker **last**. A failure at any step leaves the previous watermark exactly
where it was.

`unexported_count` = events with `ledger_seq >` the watermark. In journal mode an append issued
while the export holds its read transaction is refused by SQLite rather than queued; it succeeds
on retry and lands beyond the watermark.

Restore is never row mutation. Integrity verification — event digests, `UNIQUE(event_digest)`,
sequence continuity, supersedes chains, authority refs, and projection parity via a scratch
rebuild — runs before the target is touched.

---

## Library

```python
from Gepetto.E3.llmac.ledger import backup, catalog, descriptor, integrity, views, writer
from Gepetto.E3.llmac.ledger.connection import read_session, append_session
from Gepetto.E3.llmac.ledger.events import EVENT_CLASSES, build_event
from Gepetto.E3.llmac.ledger.projector import rebuild
```

---

## What this is NOT

- **Not a campaign runner.** No cell runner, no I12 state machine, no live start.
- **Not purge execution.** `RETENTION_RECORDED` and `overlay_kind=RETENTION` exist; nothing
  writes them. Retention tooling is the F-1 backlog item.
- **Not G4.** S2a is the persistence foundation. Campaign readiness needs a real campaign-path
  consumer, which is **S2b** — a foundation does not certify itself campaign-ready.
- **Not the file store's replacement.** The evidence roots remain the raw/transport layer and the
  rebuild source; the ledger is the authoritative *read* model as of the AP-6 cutover.
