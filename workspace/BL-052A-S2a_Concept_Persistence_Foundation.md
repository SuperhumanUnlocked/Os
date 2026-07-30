# BL-052A-S2a — Persistence Foundation — Concept

**Version:** v0.4 FINAL (post-Triangle rounds 1–4; operator ruling 2026-07-30: R4 = last review round, remaining findings route to implementation via CC reports → PM review) · **Date:** 2026-07-30
**Branch:** `feature/bl-052-campaign` · **Baseline:** `216e6dd8` (post `bl-052-w6-done`; six-gate 7,228+23 · EC/launch 502 · T3 10,800+24 trailing)
**Normative scope authority:** Framework v1.5 §3b.2 (I10); §3b.1 (I9), §3b.3 (I11), §3b.6 (consumer ledger). **Slice renamed S2 → S2a "Persistence Foundation" (D-S8): G4 does NOT close in S2a; S2b "Consumer Slice" is bound (§3.10).**
**IST source (frozen):** report `BL-052-S2-IST-1` (2026-07-29, HEAD `216e6dd8`); anchors reproduced in full in §2 (cold-start contract).
**Triangle history:** R1 ChatGPT BLOCK + Gemini PASS-w-flags → R2 ChatGPT PASS WITH CHANGES → v0.2 → R3 ChatGPT BLOCK + Gemini PASS-w-guardrails → v0.3 → R4 ChatGPT PASS WITH CHANGES (5 corrections + D-S12 consistency) + Gemini final PASS (3 implementation guardrails) → all folded; **review closed per operator 2026-07-30.**
**Operator process ruling 2026-07-30:** decisions unchallenged through Triangle rounds ratify by silent approval at concept persist.

---

## 0. Premises

- **AI-for-AI, cold-start contract.** This document is self-carrying: §2 reproduces the frozen IST with anchors; a follow-on session must not need the external report. Contradictory live evidence reopens findings — surfaced, never absorbed.
- **S2a scope:** ledger DB + write gate + projections/views + full legacy ingestion (W5 transports AND gate bundles/overlays) with reconciliation accounting + catalog mechanism (I9) + descriptor/observation chain + gate check (I11) + backup contract with snapshot export watermark (I10) + **S2a Acceptance Demonstration** (NOT G4). **Out:** campaign cell runner, I12 state machine, live starts, readiness (S-14), MK Genesis, level-4 promotion automation, purge execution, `backup-authoritative` vocabulary extension (all → S2b or later).
- **Operating constraint (explicit):** no runtime consumer reads the LLMAC read layer before W8; read-cutover downtime is permissible. Only live compatibility duty: S-15 (`failure.py` run-manifest) — untouched.
- **Inherited invariants (not re-litigated):** truth layers I2 (promotion derived, never stored) · ledger I10 (append-only; corrections = successor events) · I13 consumer proximity · omit-absent canonical serialization + payload/envelope split (W6 discipline) · `startup_profile_hash` = W5 rule (`profile_v1.py:692`), never `subjects.py:351` · EC imports stdlib only (EC untouched here).
- **Semantic model source:** `evidence.py` overlay semantics (S-2) translate to DB events; DB becomes authoritative truth, files become transport + raw provenance.

## 1. Context

W6 closed the vLLM projection capability; E³ persists everything as files (records outside the repo at `D:\Lab.evidence\`). S2a builds the persistence foundation those files ingest into. Campaign readiness (G4) additionally requires a real campaign-path consumer — deliberately split into S2b: a foundation must not certify itself campaign-ready by consuming its own artifacts.

## 2. IST — frozen ground truth (BL-052-S2-IST-1, reproduced in full)

| # | Fact | Anchor |
|---|---|---|
| S-1 | Zero SQLite in `Gepetto/E3`; the entire E³ store is a filesystem tree — ledger DB is greenfield | R4 |
| S-2 | `evidence.py` (391 ln) = ledger precursor: immutability guard (`_guard_mutable:156`), atomic commit, sha256 hash index, TWO working supersede-never-overwrite overlays — reclassification (`write_reclassification:224`, `effective_verdict:280`) + identity migration (`cli.py:630-660`). Blast radius: 28 refs; importers `cli.py`, `driver.py`, 2 adapters | R4 |
| S-3 | Retention code NOT_FOUND in E3; `gate/indexes/` exists in layout with no producer | R4 |
| S-4 | New-DB docking = one `DbSpec` entry (`db_registry.py:74`) → auto `--db`/status/preflight/snapshot/stamp; but 3 hardcoded `db_role` arms: `_recovery_context:693` (unknown role ⇒ NO arms, fail-closed), `_prepare_semantic_gate:444`, `_registry_seed_restore:677`. `DEFAULT_DB_REGISTRY` = 39 external refs. Existing DBs live inside the repo tree (`EC/registry/data/registry.db`, `MK/governance/data/governance.db`, `EC/file_service/data/access.db`); `baseline_path` is a free DbSpec field | R1 + PM-verified |
| S-5 | `export-baseline` hardcodes `classes={"seedable-public"}` (`cli.py:568,530`; filter `baseline.py:125`); class vocabulary = MK `resilience_policy.yaml` (column classes: `seedable-public`, `seedable-local`, `secret-never-seed`, `runtime-never-seed`); per-column assignment in each DB's `classification_manifest.yaml`; unclassified column ⇒ hard abort | R1 + PM-verified |
| S-6 | Migrations: `NNN_*.sql`, linear, no down, no `BEGIN/COMMIT`, **no `CREATE TRIGGER`** (`runner._validate_sql`); runner usable as library without registry entry | R1 |
| S-7 | Transports at `D:\Lab.evidence\harvest\` (NO config key): v1 wave 161 sealed entries / 4 manifests (`entries[]` per-file bare-hex sha256 + `record_id`); v2 wave 96 records / 4 manifests (`manifest_digest` + `record_ids[]` + `dependency_manifests[]` → v1); **12 `path-log-*.json` sidecars unmanifested** (173 record-side files vs 161 sealed); `_device-capture` 3,041 files / 162 MB, free-text manifests; `bl-052a-s1/` 28 files | R2/R3 |
| S-8 | `PENDING_INGEST` is prose-only (0 code hits over 439 files, PM-verified); transport files carry `state`/`manifest_state: "SEALED"` | R2 |
| S-9 | Gate root configured (`paths.llmac_evidence_root` → `D:\Lab.evidence\gate`, ENV override, absolute-only, no-traversal); on disk: 5 completed + 3 aborted bundles, 2 reclassification + 2 identity-migration overlay records | R3 |
| S-9a | *Corrected by AP-2b live verification 2026-07-30:* overlay count in S-9 was a FILE count — on disk: **1** reclassification record + **1** identity-migration record (each with a `hash_index.json`); the migration record carries 16 subject entries, 4 referencing ingested runs; gate-root census = 35 files (30 bundle + 2 recl + 2 migration + 1 `outbox/audit-events.jsonl`); bundle b8 filed under `aborted/` with `run_state: INVALID`; migration record carries NO authority field | AP-2b Leg-0 |
| S-3a | *Corrected by AP-6 live verification 2026-07-30:* `indexes/` DID have a producer — `evidence.ensure_layout` via `LAYOUT_DIRS`; exactly ONE root-level `indexes/` existed (no per-state dirs). Retired in AP-6: `LAYOUT_DIRS` edit + directory deletion | AP-6 Leg-0 |
| S-10 | Catalog greenfield: `SPECIFICATION_AUTHORIZED` doc-only; `authority_ref` = validated contract field (`campaign_preparation_v1.py:463`, reused `hypothesis_v1.py:589`); `catalog_binding_ref` shape-only — "needs a Catalog owner that does not exist yet" (`window_handoff_v1.py:288-290`) | R5 |
| S-11 | Demo legs: validate (`harvest-validate`, `bridge-validate`) + render/verify/project (W6 CLIs) EXIST; catalog store, binding resolution, catalog-bound consumer MISSING | R5 |
| S-12 | Device captures: ALL FREE_FORM (no schema/version field); `device-observation.json` NOT_FOUND on disk or in code; contract-side `PLATFORM_FIELDS` schema exists (`applicability.py:59,272-281`) | R6 |
| S-13 | Restore precedents: `restore_baseline_into` fail-closed guard chain (`EC/registry/cli.py:505-607`, pre-restore backup before clear) + round-trip tests (`test_import_baseline.py`); recovery machinery: revalidate → atomic replace → re-verify | R7/R1 |
| S-14 | `_health_phase` = **Router SERVICE S2** (`EC/router/core/runtime_manager.py:474`), real logic — stage builds no readiness | R4 |
| S-15 | Run-manifest consumer: `EC/device_agents/app/api/failure.py:108-124` reads `effective_params` → `capability_store`; E³ producer `projection_adapter.effective_params:148` — stays compatible, untouched | R4 |
| S-16 | `persistence/FACT_SHEET.md:36-41` stale (2 DBs / 4 commands vs 3 / 10) | R1 |

## 3. Design

### 3.1 Topology

```
Gepetto/E3/llmac/ledger/           ← NEW (six-gated)
  connection.py  private connection factory + per-mode SQLite authorizer
  events.py      event classes, envelope, identity, canonicalization, digests
  writer.py      append_event(): sole PRODUCTION event-append path
  projector.py   canonical projection (DB-wide schema version) + rebuild contract
  views.py       effective-state SQL views + read API (ro mode)
  ingest.py      manifest readers v1/v2 + gate-bundle/overlay adapter
  reconcile.py   accounting report (zero-unaccounted contract)
  catalog.py     I9 catalog store + binding resolution + refusals
  descriptor.py  I11 descriptor/observation chain + gate check
Gepetto/E3/llmac/migrations/NNN_*.sql · Gepetto/E3/llmac/data/llmac.db
Gepetto/E3/llmac/backups/llmac_baseline.json   ← backup artifact (NOT seeds/)
Gepetto/persistence                ← EXTENDED in AP-5 only (DbSpec + 3 role arms)
```

### 3.2 Event identity & ledger spine (I10)

- **Envelope:** `event_class` · `event_schema_version` · `authority_ref` (normalized) · `supersedes_event_ref` (nullable; *AP-2b fold-in 2026-07-30, D-S14: only for wholesale event replacement — verdict-scoped reinterpretation travels via payload target refs*) · optional `operation_id` · payload (canonical UTF-8 JSON, omit-absent, key-sorted, ONE pinned canonicalization function + determinism fixture) · **recording metadata outside identity:** `recorded_at`, `ledger_seq`.
- **Identity (two digests, strictly distinct):** `payload_digest = sha256(canonical_payload)`; `event_digest = sha256(canonical stable semantic envelope)` over exactly `event_class`, `event_schema_version`, normalized `authority_ref`, `supersedes_event_ref`, `payload_digest`, `operation_id` (if present) — never `recorded_at`/`ledger_seq`. `UNIQUE(event_digest)`. All external references (supersession, catalog bindings, backup head, `origin_event_digest`) point ONLY at `event_digest`.
- **Identity matrix per event class (R4 §1; validator-enforced — missing, forbidden, or nondeterministic combinations are refused):** `SOURCE_FACT_INGESTED` → `operation_id` **FORBIDDEN** (identity = the payload's source/manifest digests; re-ingest reproduces the digest by construction) · `RUN_RECORDED` → **FORBIDDEN** (identity = stable `run_event_id` business ID in the payload) · `SPECIFICATION_AUTHORIZED` / `RECLASSIFICATION_AUTHORIZED` / `RETENTION_RECORDED` → `operation_id` **MANDATORY**, generated once at the decision origin and persisted in the decision artifact · `EXTRACTION_CORRECTED` / `INTERPRETATION_ADDED` → **MANDATORY** stable correction/interpretation ID as `operation_id`, sourced from the authorizing artifact. Generation always at the top of the execution stack (CLI entry point), passed down — never inside `ingest.py` (Gemini R4) — so automatic retries reuse it. Two distinct but content-equal decisions differ by `operation_id`, never by clock.
- **Ordering:** `ledger_seq INTEGER PRIMARY KEY` — internal, monotone, immutable; ordering identity only, never a business reference.
- **Idempotency:** re-ingest reproduces the same `event_digest`; `UNIQUE` turns duplicates into reported no-ops.
- **Seven event classes** per §3b.2: `SPECIFICATION_AUTHORIZED` · `SOURCE_FACT_INGESTED` · `RUN_RECORDED` · `EXTRACTION_CORRECTED` · `INTERPRETATION_ADDED` · `RECLASSIFICATION_AUTHORIZED` · `RETENTION_RECORDED`. Authority matrix per class (specifications → I9 chain / `OPERATOR_INTERIM`; source facts → versioned S2a importer; runs → authorized run-spec; reclassification → Triangle/operator/MK; retention → operator; *AP-1 fold-in 2026-07-30:* extraction corrections → importer/operator/Triangle; interpretations → operator/Triangle/MK; *AP-2b fold-in 2026-07-30 (D-S13c):* `legacy:` scheme = surviving authority evidence for pre-ledger ingestion of the two correction classes only — binds record-id + artifact digest, never satisfies catalog/qualification/retention/operator gates; placeholder bodies (body == scheme name) rejected).
- **Business identities reused** (`subject_id`, `record_id`, `campaign_id`, `device_id`, tag@digest, `startup_profile_hash`); no new external surrogate.

### 3.3 Write model: transactional projections + enforcement (D-S7; R3 §1/§3 folded)

- **Transactional projections — append-only (R4 §2).** `append_event()` writes the event row AND all normalized projections (`subjects`, `subject_snapshots`, `campaigns`, `runs`, `run_observations` long format, `source_artifacts`, `devices`, `overlay_records`) atomically in one transaction. Authoritative projection tables are themselves **append-only**: every row binds `origin_event_digest` (+ `ledger_seq`); successors create NEW rows; effective views determine the current reading; NO UPSERT on business identities in the append path. Mutable materialized caches would be non-authoritative, fully rebuildable, and strictly separate — S2a builds none. Aggregates remain views, never run truth (I2).
- **No orphan projections (R3 §1):** every `source_artifacts` row carries `origin_event_digest`; ALL registrations — sealed records, quarantined sidecars, raw trees, the manifests themselves — are represented by `SOURCE_FACT_INGESTED` events. Evidence validity lives in explicit disposition fields, never in the class name: `provenance_status = SEALED | UNMANIFESTED | RAW_REGISTERED` · `evidence_eligible = true|false` · `ingest_disposition = FACT_ACCEPTED | REGISTER_ONLY`. Full rebuild therefore loses nothing; "events are the only truth" holds without exception.
- **Projection versioning (R3 §3):** `projection_schema_version` is **DB-wide**, not per event; events carry only their `event_schema_version`. A rebuild uses exactly one canonical projector version over the full `ledger_seq` order. Projector change procedure: (1) new projection schema version → (2) full scratch rebuild → (3) parity or expected-delta proof → (4) atomic projection cutover. Semantic meaning changes travel as new events/schema versions, never as silently changed projector logic. **Two-DB rebuild contract (R4 §3): the live authoritative DB is NEVER rebuilt in place.** Rebuild = open live DB `mode=ro` as event source → create a scratch DB (migrations + target `projection_schema_version`) → replay events in `ledger_seq` order into the scratch → verify integrity + parity/expected delta there. `llmac rebuild --verify` performs NO live cutover by default; a projection cutover happens only as a fully verified atomic DB/artifact swap.
- **Enforcement (not convention):** one private connection factory; NO writable connection outside four enumerated surfaces, each with its own SQLite-authorizer mode: **append** (INSERT-only on authoritative tables) · **rebuild** (scratch DB only per the two-DB contract above; projection tables writable, `events` INSERT-only) · **migration** (schema-additive DDL; historical events never reinterpreted) · **restore** (no row mutation ever: full-DB atomic replace after fail-closed pre-verification, S-13 pattern). **No connection reuse/pooling across authorizer contexts (Gemini R3)** — every mode opens fresh. Tests cover every surface incl. denial assertions per mode. Protection target = the complete Gepetto write path; deliberate external file manipulation is out of scope.
- `runner._validate_sql` (no-trigger rule) stays untouched.

### 3.4 Read model, parity & cutover

DB becomes the authoritative read model only at **AP-6 cutover**, after backup exists and AP-2b acceptance is met: pre-cutover snapshot of ALL current `effective_verdict` outputs across all bundles → static regression fixture; byte parity required; one byte drift = red build. Then: `llmac status` over DB, `gate/indexes/` retired, evidence-root rename executed (D-S5). Until then the legacy file read model stays authoritative. *Executed 2026-07-30 (AP-6): root = `D:\Lab.evidence\llmac-evidence`, cli read surface DB-backed, parity 8/8 through the commands, tree digest byte-identical across the move; known gap — in-flight (WORKING) runs invisible to `llmac status` until ingested → S2b ingest-on-finalize.*

### 3.5 Ingestion & reconciliation accounting (D-S3; R3 §1 dispositions folded)

- **PENDING_INGEST = derived ledger state** (D-S2); SEALED files never mutated.
- **W5 transports:** readers v1 (`entries[]`, per-file sha256) · v2 (`manifest_digest`, `record_ids[]`, dependency check enforces v1-before-v2); manifests themselves → `SOURCE_FACT_INGESTED` with `REGISTER_ONLY`. Transactional + idempotent (§3.2). Sealed records → `FACT_ACCEPTED`/`SEALED`/`evidence_eligible=true`; the 12 sidecars → `REGISTER_ONLY`/`UNMANIFESTED`/`evidence_eligible=false`; raw trees (`_device-capture/` 3,041 files, `bl-052a-s1/` 28 files) → `REGISTER_ONLY`/`RAW_REGISTERED` via **canonical inventory manifest per tree (R4 §4):** normalized root-relative path + file size + per-file sha256, stable path sort, inventory schema version; `aggregate_digest` is computed ONLY over this manifest; the inventory manifest itself gets a `SOURCE_FACT_INGESTED` registration event; reconciliation compares live tree ↔ inventory manifest ↔ ledger registration (D-S11).
- **Gate bundles & overlays (AP-2b; R3 §2 restored):** dedicated adapter; 5 completed + 3 aborted bundles → `RUN_RECORDED` (abort semantics unchanged); 2 reclassifications → `RECLASSIFICATION_AUTHORIZED`; 2 identity migrations → `INTERPRETATION_ADDED` (per D-S12 binding definition). **Acceptance before AP-6:** 8/8 bundles · 4/4 overlays · zero unaccounted · all current effective views byte-identical.
- **Accounting form (exit contract): zero unaccounted files** — never a flat sum: `257 sealed records ingested` · `12 sidecars quarantined + accounted` · raw directories reported separately (counts + bytes + aggregate digest) · manifests registered.
- Harvest root via new config key `paths.llmac_harvest_root` (D-S5; absolute-only/no-traversal, ENV override).

### 3.6 Catalog mechanism (I9)

Catalog entries + result schemas = `SPECIFICATION_AUTHORIZED` events (frozen digest = `event_digest`); `catalog.py` resolves `catalog_binding_ref` (*AP-3 fold-in 2026-07-30: ref idiom `catalog:<entry_id>/<version>/<digest>` — pinned against the live `window_handoff_v1` reference validator; the `@`/`#` shape cannot be stored there*) → authorizing event; refuses missing/unauthorized/divergent bindings before any runtime start. *AP-3 fold-in: I9 chain as implemented in the AP-1 matrix — a parent `catalog:` entry authorizes children, `OPERATOR_INTERIM` roots a chain; admission of human schemes for the real (non-interim) chain root = S3-A concept decision.* Immutable after first use (change = new version; same id@version with different content ⇒ refused). Content + suite freeze = S3-A. Demo entry (AP-7): real authorization chain, demo-scoped label (D-S9, SCENARIO discipline).

### 3.7 Descriptor & observation chain (I11)

Measurement never authorizes itself — five steps:
1. Raw command outputs (fresh Spark capture; read-only, no I12 contact) → `SOURCE_FACT_INGESTED` `REGISTER_ONLY`/`RAW_REGISTERED`.
2. Normalized `device-observation.json` (schema-versioned, permanently retained) → `SOURCE_FACT_INGESTED` `FACT_ACCEPTED` — the class's canonical non-run-bound role.
3. Operator-derived + authorized descriptor → `SPECIFICATION_AUTHORIZED` (`authority=OPERATOR_INTERIM`, §3b.3).
4. Pre-launch gate check compares authorized descriptor against a concretely bound observation; mismatch ⇒ refusal (fixture-tested; first live use W8; post-launch encoding stays `MANIFEST_MISMATCH` + `mismatch_axis=DEVICE_DESCRIPTOR`, ML v1.1 frozen).
5. A run binds **both digests separately** (descriptor_digest + observation_digest).
ProArt descriptor deferred (ProArt chapter). *AP-4 fold-in 2026-07-30:* normalized observations live in-repo (`E3/llmac/observations/`, artifact kind `DEVICE_OBSERVATION`, owned by neither transport sweep); raw capture bytes under the harvest root with `capture-commands.txt` audit trail; observation ingest writes NO `devices` row — device–digest binding is a run's job at W8 (step 5); capture channel = non-interactive read-only SSH (BatchMode). *AP-C fold-in 2026-07-30 (silent approval):* observation naming stays `<device_id>.<UTC>.observation.json`; retention rule = newest observation per device PLUS every observation referenced by a descriptor or run digest is retained, rest prunable — derivable from the ledger, never from filenames; descriptors dir keeps the authorized draft as proposal-vs-approved provenance.

### 3.8 Backup contract & snapshot export watermark (I10; D-S4 bridge; R3 §4/§6 folded)

- **AP-5 (not before):** `DbSpec "llmac"` (paths per D-S1; **`baseline_path = E3/llmac/backups/llmac_baseline.json`** — `baseline_path` is a free DbSpec field (S-4), so no seeds/ semantics) + 3 role arms pattern-following; recovery = snapshot + baseline-restore, no synthetic seed (D-S6); the baseline is a backup artifact, never seed content.
- **Classification (D-S4 bridge):** all authoritative columns `seedable-public` with dated marker in `classification_manifest.yaml`: *"BRIDGE 2026-07-30 — semantically backup-authoritative; vocabulary extension + export-selection generalization bound to S2b."* Hard rule: **no secret and no volatile runtime state ever enters an authoritative ledger table**; the unclassified-column hard abort (S-5) stays mercilessly active through the bridge period (Gemini R3).
- **Snapshot export contract (R3 §4):** (1) open one SQLite read transaction/snapshot → (2) determine `MAX(ledger_seq)`, event count, head digest from that snapshot → (3) read ALL export data from the SAME snapshot → (4) build the manifest over exactly these artifacts (`exported_through_seq` + `event_count` + `manifest_digest` + `head_event_digest`) → (5) **publication via staging (R4 §5):** write the full export into a fresh staging directory, verify content + manifest there, publish by atomic directory rename (or a single versioned bundle container), then atomically replace a small current-pointer marker last → (6) only a successfully VERIFIED manifest becomes the new watermark. **Driver guardrail (Gemini R4):** the export connection runs `isolation_level=None` + explicit `BEGIN DEFERRED` so the Python `sqlite3` driver cannot silently release the read snapshot mid-export. Parallel appends correctly surface as `unexported_count` = events with `ledger_seq > exported_through_seq`; shown in `ledger-status` (*AP-5 fold-in 2026-07-30: command named `ledger-status` — `status` is the PRP lifecycle listing; measured rollback-journal behavior: a concurrent append during export is refused immediately, not queued, and its retry lands beyond the watermark — guarantee holds; backup artifacts are gitignored working exports*); stage-close review refuses while non-zero.
- **Restore verification = ledger-integrity verification:** event digests, `UNIQUE(event_digest)`, seq continuity, supersedes chains, authority refs, projection parity via canonical rebuild — following the `restore_baseline_into` guard-chain pattern (S-13).

### 3.9 S2a Acceptance Demonstration (AP-7 — explicitly NOT G4)

Executable operator command chain, no live start: W6 SCENARIO pair → `generate-launch`/`project-launch` (existing) → ingest of projection artifacts + dry-run replay of a real S1 bundle (effective view reproduces the frozen fixture) → catalog demo-entry resolution → effective-view read via production CLI → snapshot export with watermark manifest → verified restore into scratch copy with full ledger-integrity pass. Closes **S2a**; consciously does NOT close G4 or campaign consumer-ledger rows.

### 3.10 S2b binding (D-S8 Variante B)

**S2b "Consumer Slice" is bound, mandatory before W8; G4 closes there.** Fixed scope: campaign-/run-spec handling · catalog resolution in anger · descriptor gate in the launch path · ledger write from the campaign path · **ingest-on-finalize + in-flight run visibility (AP-6 fold-in 2026-07-30)** · effective-view consumption by a real campaign consumer · `backup-authoritative` vocabulary (MK policy) + export-selection generalization in shared persistence (resolves the D-S4 bridge) · smallest real campaign-window consumer as I13 closure. Consumer-ledger rows (Campaign Cell / Hypothesis / Window Handoff; `launch_script_projection_v1` fence DUE_W8_OR_W11) stay OPEN through S2a. Framework + consumer ledger receive the dated S2a/S2b precision in AP-D. **AP-C fold-in (2026-07-30):** the four *schema-shaped, writer-missing* F-2 gaps join this scope, because S2b is where the campaign path first writes the rows that would carry them — comparability key (`campaign_id` populated, `campaigns` non-empty) · suite/task version (`suite_version` / `capability_pack` / per-run task identity) · sampling metadata (`sampling_regime` plus seed / temperature / trial / repetition, distinct from `runs.attempt`) · unit discipline on `run_observations.unit`. The remaining six F-2 gaps stay with the F-2 backlog item: each needs a methodology decision before a column can exist, and S2b must not invent one.

## 4. Decisions

*(Ratification rule: operator 2026-07-30 — unchallenged through Triangle rounds = silent approval at concept persist.)*

| # | Decision | Status |
|---|---|---|
| D-S1 | DB key `llmac`, paths under `Gepetto/E3/llmac/`, role `llmac_ledger`, owner E3; `backups/` not `seeds/` | **RATIFIED (silent, 2026-07-30)** |
| D-S2 | PENDING_INGEST = derived ledger state; SEALED never mutated | **RATIFIED (silent)** |
| D-S3 | 12 sidecars quarantined + accounted via dispositions; exit = zero unaccounted files | **APPROVED (operator; both partners PASS)** |
| D-S4 | Bridge: `seedable-public` + dated marker now; `backup-authoritative` + export generalization bound to S2b; no-secrets hard rule | **APPROVED (operator)** |
| D-S5 | Config key `paths.llmac_harvest_root` + evidence-root rename `gate` → `llmac-evidence` (R4 cutover procedure in AP-6: quiesce/preflight/rename-round-trip lock test/rollback) | **APPROVED (operator; both partners PASS)** |
| D-S6 | Recovery = snapshot + baseline-restore; no synthetic seed; baseline ≠ seed semantics (incl. path, R3 §6) | **RATIFIED (silent)** |
| D-S7 | Enforcement = connection factory + per-mode authorizer over four enumerated surfaces; no cross-mode pooling | **APPROVED WITH CHANGES (folded §3.3)** |
| D-S8 | Variante B: S2a Persistence Foundation / S2b Consumer Slice; G4 open through S2a | **APPROVED (operator; both partners concur)** |
| D-S9 | Demo catalog entry: real chain, demo-scoped label | **RATIFIED (silent)** |
| D-S10 | Purge deferred; S2a ships class + contract + eligibility read model + machine-checkable preconditions; NO crash-consistency sequencing frozen — Intent/Execution/Receipt = mandatory content of the F-1 purge concept | **APPROVED (folded R2 §6)** |
| D-S11 | Raw trees = registration only (`REGISTER_ONLY`/`RAW_REGISTERED`) | **RATIFIED (silent)** |
| D-S12 | Identity migration = an additional reading of the same historical identity → `INTERPRETATION_ADDED`; payload = old identity ref + new identity ref + rationale + authority; does NOT supersede the underlying `RUN_RECORDED` — effective views resolve identity via the latest accepted interpretation. Future semantic revision travels the ledger's own correction path (new events / new schema version), never a reopened decision | **RATIFIED (R4 §6; definition binding)** |
| D-S13a | Legacy bundles: `subject_descriptor` nullable; NULL requires `descriptor_absence_reason` (e.g. `NOT_RECONSTRUCTABLE`) — validator-enforced; no descriptor digest without a real descriptor; known partial facts live truthfully in `subject_snapshots.snapshot` | **APPROVED (operator + partner review, 2026-07-30)** |
| D-S13b | Legacy bundles write NO `campaigns` row; `runs.campaign_id` NULL + `legacy_campaign_ref` provenance token (no FK, no campaign-consumer semantics); effective views mark such runs `PRE_CAMPAIGN_LEGACY` | **APPROVED (2026-07-30)** |
| D-S13c | `legacy:` authority scheme per §3.2 fold-in — surviving authority evidence, not an authorizing actor; scope-locked to pre-ledger ingestion of `RECLASSIFICATION_AUTHORIZED`/`INTERPRETATION_ADDED` | **APPROVED (2026-07-30)** |
| D-S13d | Migration events = one `INTERPRETATION_ADDED` per entry whose target run exists in the ledger (4/16), `operation_id = <migration_id>:<snapshot_reference stem>` (*corrected 2026-07-30 per AP-2b D1: the original `#` form violated the frozen operation-id grammar — char set and 128 cap*); the 12 unresolved entries stay in the fully registered source artifact and surface in reconcile as `DEFERRED_MISSING_TARGET` (later ingest stays idempotent via the same operation_id) | **APPROVED (2026-07-30)** |
| D-S13e | Manifest self-statement wins over directory location: b8 recorded `INVALID`; source path preserved unchanged as locator | **APPROVED (2026-07-30)** |
| D-S13f | Counting axes strictly separated in acceptance + reconcile: files accounted · overlay records · semantic overlay events · registration events · deferred entries; census lists every file with path/type/digest/disposition | **APPROVED (2026-07-30)** |
| D-S14 | Supersession scope: `supersedes_event_ref` is reserved for events that replace a prior event WHOLESALE (future `EXTRACTION_CORRECTED`); `RECLASSIFICATION_AUTHORIZED` sets NO supersedes ref — its payload `target_run_event_id` names the target, and effective views resolve the VERDICT via the latest accepted reclassification while the run, its observations, and its device row stay effective. Run facts are not unhappened by reinterpretation (symmetric to D-S12); matches the file store's proven `effective_verdict` semantics. *As of AP-2b, `supersedes_event_ref` has NO production writer — the mechanism stays implemented, constrained, and synthetically tested for its future class; it is reserved capacity, not dead code* | **APPROVED (operator GO 2026-07-30, AP-2b D6)** |

## 4b. Findings register (AP-C mandate)

| # | Finding | S2a obligation | Future item |
|---|---|---|---|
| F-1 | Purge: I8 rule exists, no execution mechanism, no automation policy; crash-consistency deliberately NOT normed in S2a | AP-C: CC IST analysis (raw inventory by class/size/eligibility; where I8 preconditions are machine-checkable) + operator discussion of manual-purge design | Backlog "Retention purge tooling" — MUST specify Intent/Execution/Receipt or equivalent recovery semantics; preconditions: S2a ledger live, first retention-eligible class |
| F-2 | No selection/promotion methodology concept | AP-C (narrow mandate): signal inventory + gap list vs a ranking decision — NO methodology development | Backlog "Selection & Promotion Methodology" — preconditions: S3-A content frozen, G10 owned, first real Spark campaign data |

**AP-C anchors (2026-07-30) — the discharged mandates, so the future items start from measured ground.**

*F-1 — raw-retention inventory.* Raw holdings are **3,082 files / 163.8 MB** across four registered trees plus 12 quarantined sidecars, 8 W5 transport manifests, 4 generated inventory manifests, 35 gate-bundle files and 1 standalone raw file. **Purge economics are one class:** `_device-capture` is 3,041 files / 163.3 MB — **99.7 % of the purgeable bytes**; every other raw class together is under 800 KB. Against I8's eight conditions: conditions 2, 5 and 8 are machine-checkable today for every class. **Condition 7 (deletion record + absence verified) is checkable by nothing** — `RETENTION_RECORDED` and `overlay_kind=RETENTION` exist and no code writes them; that missing writer is the single largest gap and the F-1 concept's first obligation. **Condition 4 (extraction-replay identical) is the second** — no re-extractor exists for W5 records, so replay cannot be demonstrated for the 99.7 % of bytes that matter; the F-1 concept must decide **re-extractor or digest-reconciliation-as-substitute**, not leave it implicit. Condition 4 also carries an **ordering constraint**: `assess-replay` consumes the very raw a purge removes, so **replay must run before deletion**, never as a post-hoc check. Condition 3 lacks an extractor identifier on W5 records (`record_schema_version` versions the record shape, not the producing process). **First purge candidate = the 12 sidecars** — hashed, registered, never evidence, no open reclassification, gated only by S2a close. **Explicitly not purgeable: the in-repo normalized observation** (SEALED/FACT_ACCEPTED, permanently retained per §3.7) — a class-based rule must not sweep it in. AP-C proposed no sequencing and no automation; that is the operator discussion the mandate reserves.

*F-2 — signal inventory.* Ten gaps stand between the current ledger and ranking two candidates on one platform: (1) comparability key — `campaign_id` NULL on every legacy run, `campaigns` empty; (2) suite/task version — `suite_version`/`capability_pack` exist and hold nothing, no per-run task identity; (3) sampling metadata — `sampling_regime` empty, no seed/temperature/trial/repetition (`runs.attempt` counts retries, not samples); (4) aggregation rules — nothing states how repeated observations of one key combine; (5) metric directionality — nothing records whether higher is better; (6) units — `run_observations.unit` nullable and NULL on every row; (7) uncertainty/dispersion — no variance, confidence or n-of-samples; (8) cost axis — no memory, power or wall-clock-per-token (`readiness_elapsed_s` is startup, not throughput); (9) platform-equivalence class — descriptor digests prove identity, not comparability; (10) promotion state — I2 derives promotion and stores none, and no view derives it either. **Split by shape:** gaps 1, 2, 3 and 6 are *schema-shaped and writer-missing* — the columns exist and only a producer is absent, so they close inside S2b's campaign path (cross-referenced into §3.10). Gaps 4, 5, 7, 8, 9 and 10 each require a **methodology decision before any column can exist** and therefore belong wholly to the F-2 backlog item; naming a column for them now would freeze a choice nobody has made. AP-C designed no fill, per the narrow mandate.

## 4c. Coding Invariants Check

| # | Invariant | Verdict | Note |
|---|---|:---:|---|
| 1 | Interface First | PASS | Event contract (envelope, identity, canonicalization, dispositions) and writer/read APIs defined before implementation |
| 2 | Semantic Ownership | PASS | E³ owns assessment truth; persistence executes mechanics only; MK owns vocabulary — bridge defers the vocabulary change to MK approval in S2b instead of smuggling it |
| 3 | Observable Encapsulation | PASS | `ledger_seq`, rowids, projector internals never externally referenced; external identity = `event_digest` only |
| 4 | No Cross-Domain Shortcuts | PASS | EC untouched; S-15 preserved by not touching it; catalog authority via validated contract fields |
| 5 | Adapter at Boundaries | PASS | Manifest readers v1/v2 + gate-bundle/overlay adapter behind one interface; raw capture → normalized observation is an explicit adapter step |
| 6 | Thin Orchestration | PASS | CLIs orchestrate; logic in ledger modules; `append_event()` = **sole production event-append path** (rebuild/migration/restore are enumerated, mode-guarded surfaces, not choke-point exceptions) |
| 7 | Local Cohesion | WATCH | Nine modules, strict single duties; re-assessed at each AP close — split further if any module accretes mixed duties |
| 8 | Deterministic Contracts | PASS | Pinned canonicalization + fixture; digest identity; DB-wide projection schema version with rebuild-parity contract; snapshot export; byte-parity cutover fixture |
| 9 | Replaceable Implementations | PASS | Events are the only truth — every projection rebuildable (incl. all registrations via origin events); SQLite behind the factory |
| 10 | Architecture Before Convenience | PASS* | *One named, dated convenience: D-S4 bridge — resolution bound to S2b, visible in the manifest itself; nothing silent |

## 5. Affected files (LOC = budget indicators)

**New (Component `Gepetto.E3.LLMAC.Ledger`, headers per Header_Standard):** `connection.py` ~150 · `events.py` ~320 · `writer.py` ~200 · `projector.py` ~300 · `views.py` ~250 · `ingest.py` ~380 (incl. bundle/overlay adapter) · `reconcile.py` ~200 · `catalog.py` ~250 · `descriptor.py` ~250 · `migrations/` ~200 SQL total · `classification_manifest.yaml` (bridge-marked) · `backups/llmac_baseline.json` (generated) · test estates ~2,000–2,500 (budget, not target).
**Extended:** `persistence/db_registry.py` (+~30, AP-5) · `persistence/cli.py` (3 arms, +~90, AP-5) · `E3/llmac/cli.py` (+~350: ingest/reconcile/status/rebuild/catalog/effective-view) · config loader + `runtime.local.json` (D-S5) · `tests/e3/gates.py` · `test_contract_ownership.py` (Evidence-Manifest/Effective-View rows close in S2a; campaign rows stay OPEN).
**Untouched:** `EC/**` (incl. launch, router `_health_phase`, `failure.py`) · `evidence.py` mechanics · `profile_v1.py` · `targets.py` · `runner._validate_sql` · MK policy file (until S2b).

## 6. Work packages (securable before authoritative)

| AP | Content | Gate |
|---|---|---|
| AP-0 | Baseline verification (campaign branch continues) | — |
| AP-1 | Ledger core, **undocked** (runner as library): migrations, event contract + identity + dispositions, connection factory + authorizer modes, writer, canonical projector + rebuild contract, views | six gates |
| AP-2 | W5 transport ingestion + reconciliation: readers v1/v2, dispositions, manifests registered, zero-unaccounted report | six gates |
| AP-2b | Gate-bundle/overlay ingestion: dedicated adapter (`bundles.py`, approved topology delta); **acceptance per D-S13f: 8/8 bundles · 2/2 overlay records · 5 semantic overlay events · registration events (actual count) · 12 deferred migration entries visible · gate census 35/35 zero unaccounted · all current effective views byte-identical** | six gates |
| AP-3 | Catalog mechanism: store, authorization chain, binding resolution, refusals | six gates |
| AP-4 | Descriptor/observation chain + fresh Spark capture (operator step, read-only) + gate check | six gates |
| AP-5 | Backup + docking: DbSpec, 3 role arms, bridge classification, snapshot export + watermark manifest, restore via atomic replace + ledger-integrity verification, unexported count | six gates + **T3** |
| AP-6 | Parity + cutover: `effective_verdict` fixture snapshot (pre), byte-parity proof, read cutover, `gate/indexes/` retirement, evidence-root cutover (R4 §5): quiesce known Gepetto writers → preflight + write probe → **rename round-trip as the fail-closed lock test** (no claim to enumerate foreign handles) → config switch → postflight → rollback of config + directory name on failure; operator step | six gates + **T3** |
| AP-7 | **S2a Acceptance Demonstration** (§3.9) + smoke runbook | six gates + **T3** |
| AP-C | Findings closeout: F-1 + F-2 legs (§4b) · Epoptis `config.py:35` IP→ENV (framework-assigned) · `persistence/FACT_SHEET.md` staleness (S-16) · orphan finds | per content |
| AP-D | Docs: `E3/llmac/FACT_SHEET.md` + master.md §4 row + Framework/consumer-ledger fold-in (S2a/S2b split, G4 open, §3.10 binding) + S2a close review (full open-thread enumeration) | six gates |

## 7. Testing

Six LLMAC gates per AP; T3 at AP-5/6/7; trailing-T3 rule per master.md §2. Estates target invariant and boundary coverage — the ~200–300 figure is a **budget indicator, not a target**: identity (digest stability, `recorded_at` exclusion, operation-id retry stability, UNIQUE no-op) · enforcement (denial per authorizer mode, all four surfaces, no cross-mode reuse) · canonicalization determinism fixture · projector rebuild parity (empty-DB rebuild over full seq, stable-sort compare, incl. registration events) · disposition semantics (`REGISTER_ONLY` never `evidence_eligible`) · ingestion (v1-before-v2 refusal, quarantine, zero-unaccounted incl. injected-gap detection) · AP-2b acceptance (8/8, 4/4, byte-identical views) · catalog refusals · descriptor gate refusal + separate digest binding · snapshot export consistency (append during export surfaces as unexported) · export→restore round-trip + integrity verification · refusal wiring (stage-close at unexported>0) · identity-matrix validator (forbidden/mandatory/nondeterministic refusals per class) · append-only projection assertion (successor rows, no UPSERT) · scratch-rebuild isolation (live DB provably untouched) · inventory-manifest digest reproduction · staging publication (injected partial failure leaves the watermark unchanged).

## 8. Deferred (owner + trigger)

Purge execution + crash-consistency → F-1 purge concept. `backup-authoritative` vocabulary + export generalization → **S2b** (bound). Campaign machinery, cell runner, I12 state machine, G4 closure, I13 campaign rows → **S2b** (bound, before W8). Catalog resolution admission policy — `OPERATOR_INTERIM` entries barred from real runtime starts (AP-3 flag) → **S2b/W8**. WAL journal-mode switch (concurrent runner writes) → **S2b/W8 prep**. Ledger backup offsite-destination policy → **RULED at S2a close (operator 2026-07-30): offsite = the operator's existing whole-machine Veeam backup regime (laptop → secondary PC, every few days), which captures DB + backup bundles together; no additional mechanism. Residual window = the Veeam cadence between a stage-close export and the next Veeam run — accepted. Re-examine only if the regime changes.** Real chain-root authorization for catalog content → **S3-A**. Suite freeze + catalog content → S3-A. ProArt descriptor → ProArt chapter. BL-106 cutover → BL-106. Level-4 promotion automation → post-W10. `resource_limits` retirement → W11 sweep. G10 sampling → OWNER OPEN. **Decommission (operator 2026-07-30): Epoptis legacy assessment center + `D:\Lab\Spike` → delete or archive at BL-052 CLOSE (not S2a); precondition: read-only IST proving no live imports/consumers remain.**

## 9. Handoff

**This concept is closed.** It was implementation authority for S2a from AP-1 through AP-D; from 2026-07-30 it is the historical record of that slice, cited for provenance and for the open threads §10 enumerates. It is not authority for S2b.

**Frozen:** §2 IST (self-carrying) and the §4 decision table — all decisions D-S1…D-S14 APPROVED or RATIFIED, none reopened during execution. Where implementation contradicted a decision it was escalated, ruled, and folded (D-S13d operation-id grammar, D-S14 supersession scope); nothing was resolved by improvisation.

**Next: the S2b Consumer Slice concept cycle** — not an AP against this document. S2b starts with a **fresh IST work order**, because S2a changed the ground its concept must stand on: the read cutover moved `llmac status` off files onto the ledger, the evidence root was renamed, and the ledger now holds 310 real events. An S2b concept written from S2a's IST would be describing a machine that no longer exists. Scope inputs for that cycle: §3.10 (bound S2b scope, incl. the four schema-shaped F-2 gaps), the open threads in §10, and the consumer-ledger rows still OPEN in the framework §3b.6.

**G4 is not this concept's to close** and was never claimed here.

**Close baseline:** see §10.

---

## 10. S2a Close Review (2026-07-30)

### 10.1 AP ledger

| AP | Delivered | Commit |
|---|---|---|
| — | Concept v0.4 FINAL persisted (Triangle R1–R4 closed, S2a/S2b split) | `127fb8d8` |
| AP-1 | Ledger core undocked: event contract, two-digest identity, per-mode authorizer, writer, projector, effective views, migrations 001–002 | `43926d83` |
| AP-2 | W5 transport ingestion + three-way reconciliation — 280 events, zero unaccounted | `5285d9e0` |
| AP-2b | **Leg-0 STOP** — descriptor supply and authority fit were not derivable; no ingestion code written. Operator rulings D-S13a–f followed | *(no commit — the STOP was the deliverable)* |
| AP-2b v2 | Gate-bundle + overlay ingestion on the rulings; migration 003 | `5e327a64` |
| AP-2b.1 | Supersession-scope delta per D-S14 (folded with the concept fold-ins) | `b52c11d0` |
| AP-3 | Catalog mechanism (I9): authoring, immutability, binding resolution, four refusals; migration 004 | `1e4bcd6d` |
| AP-4 | Descriptor & observation chain (I11) + live pre-launch gate check; migration 005 | `2b19ca56`, `f616ebc6` |
| AP-5 | Backup contract + persistence docking (I10): watermark, staged publication, six integrity checks, DbSpec `llmac`, classification manifest | `781107a3` |
| AP-6 | Parity, read cutover (`llmac status` files → ledger), evidence-root rename `gate` → `llmac-evidence` | `e51875f0` |
| AP-7 | S2a acceptance demonstration over production commands and real data — **explicitly not G4**; zero new production code | `ac1ca8e4`, `1484b8c9` |
| AP-C | Findings closeout: F-1 retention inventory, F-2 signal inventory, Epoptis IP → `GEPETTO_SPARK_HOST`, `persistence/FACT_SHEET.md` corrections, orphan sweep | `d809a2a1` |
| AP-D | Component FACT_SHEET, master.md fold-in, framework markers, this close review, template neutralization | *(this commit)* |

Two APs did not produce the code they were scoped for, and both were right. **AP-2b's Leg-0 STOP** found that no composition of the repo snapshot reproduced either the old or the new `subject_id`, so the descriptor could not be derived and the identity-migration record carried no authority field — writing ingestion code on a guess would have put fabricated identity into an append-only store. **AP-7 wrote essentially no production code**, which was the point: an acceptance demonstration that needs new code is not demonstrating an existing capability.

### 10.2 Final state (measured, not asserted)

| | |
|---|---|
| Ledger | **310 events** — 294 `SOURCE_FACT_INGESTED`, 8 `RUN_RECORDED`, 4 `INTERPRETATION_ADDED`, 3 `SPECIFICATION_AUTHORIZED`, 1 `RECLASSIFICATION_AUTHORIZED` |
| Watermark | `exported_through_seq` 310 / 310 events · `ledger-status --strict` **CLEAN** |
| Projection parity | 8 / 8 |
| Reconciliation | harvest root 3,364 files · gate root (`llmac-evidence`) 35 files · **both ZERO UNACCOUNTED** |
| Integrity | all six checks pass (event digests · digest uniqueness · sequence continuity · supersedes chains · authority refs · projection parity) |
| Schema | migrations 001–005 · `projection_schema_version` 1 |

### 10.3 Open threads at close — every one, with an owner

**Already deferred or ruled during execution (§8 carries them; restated so the close is auditable):**

| # | Thread | Owner / trigger |
|---|---|---|
| 1 | Purge execution + crash-consistency sequencing (Intent/Execution/Receipt) | **F-1 purge concept** — preconditions met (ledger live, first retention-eligible class identified: the 12 sidecars) |
| 2 | `backup-authoritative` vocabulary + export-selection generalization — resolves the D-S4 bridge | **S2b** (bound) |
| 3 | Catalog admission policy: `OPERATOR_INTERIM` entries barred from real runtime starts | **S2b / W8** |
| 4 | WAL journal-mode switch for concurrent runner writes | **S2b / W8 prep** |
| 5 | Campaign machinery, cell runner, I12 state machine, G4 closure, I13 campaign rows | **S2b** (bound, before W8) |

**Raised in this close review:**

| # | Thread | Owner / disposition |
|---|---|---|
| 6 | **Ledger backup offsite-destination policy** — §8 set its trigger at "AP-D / S2a close", so it falls due **now**. S2a shipped none: backups are single-disk beside the DB. This is not a defect against any decision — I10 records loss of the ledger as the accepted last-catastrophe tier — but the trigger has fired and the choice is unmade. **RULED post-review (operator 2026-07-30): offsite = existing whole-machine Veeam regime (laptop → secondary PC, every few days); captures DB + bundles together; residual window = Veeam cadence, accepted; re-examine on regime change. CLOSED** |
| 7 | Template placeholder leakage: `runtime.local.template.json` shipped machine-real absolute paths | **CLOSED in this AP** (Leg 5) |
| 8 | master.md test baselines stale (six-gate 7,228+23, T3 10,800+24 from 2026-07-29) | **CLOSED in this AP** (Leg 2) |
| 9 | `llmac verify` remains a standalone command rather than folding into the persistence CLI | **RULED — stays standalone.** The six checks are ledger-semantic (supersedes chains, authority refs, projection parity); the persistence CLI is DB-generic and would have to learn ledger semantics to host them |
| 10 | The cutover rollback path was exercised only on a synthetic tree — it has **never run against the real evidence root** | **Accepted residual risk (operator-visible).** Preflight, the rename round-trip and the lock test all ran for real; only the undo did not. Rollback is a single directory rename, and the forward path succeeded, so the exposure is bounded — but the claim "rollback works on the real tree" is not evidenced and must not be made |
| 11 | Epoptis carries no test estate and is collected by **neither** the six gates nor the full-suite path list — `Gepetto/tests/test_epoptis_spark_host_env.py` sits where it does only because that directory *is* collected | **BL-120** (Development Tooling Assessment) — the general problem is test-collection coverage, not one module |

Threads 1–6 leave S2a open by design. Threads 7–8 closed here. Threads 9–11 are rulings and accepted risk, not work.

### 10.4 Closing statement

**S2a — the Persistence Foundation — is CLOSED as of 2026-07-30.** Every work package in §6 is delivered, every decision in §4 stands unreopened, the ledger holds 310 real events with clean integrity and a clean watermark, and both evidence roots reconcile with zero unaccounted artifacts.

**G4 is NOT closed and S2a never claimed it.** G4 requires campaign/window records consumed by production machinery and the I12 retry/visit state machine — neither exists. S2a built the store; it did not build a campaign. Under I13 a foundation cannot certify itself operationally ready, and the acceptance demonstration in AP-7 was scoped, run and reported as a foundation proof precisely so that no formulation anywhere in this slice could be read as campaign readiness. **G4 closes in S2b, behind a real campaign-path consumer.**

**Close baseline:** HEAD `d809a2a1` + this AP-D docs commit · six gates **7,710 passed + 23 skipped** · full suite (executor, standard privilege) **11,283 passed + 27 skipped** · elevated T3 **11,286 passed + 24 skipped**.
