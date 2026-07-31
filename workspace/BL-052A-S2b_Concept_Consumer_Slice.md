# BL-052A-S2b — Consumer Slice — Concept v0.4 FINAL

**Date:** 2026-07-31 · **Author:** Claude (PM/Architecture Lead) · **Status:** FINAL — operator-ratified 2026-07-31
**Triangle:** R1–R3 executed (ChatGPT, Gemini; R3 additionally DeepSeek). R4 waived by operator
ruling ("concept approved", 2026-07-31); R4-1 (saga order) thereby decided per PM position.
Coding-Invariants mental check (Step 4b) performed — no adjustments required; the concept
reflects the results. Version history: v0.1 draft → v0.2 (R1: 7-class ruling, command contract,
saga, dual admissibility, consumer matrix) → v0.3 (R2: LaunchAdmissionV1 companion, command
digest, orphan trichotomy, WAL enforcement, atomic revalidation) → v0.4 (R3: derived head,
command lifecycle in ledger, append_event_group, requester/producer split).
**Slice mission:** first real consumption of the S2a persistence foundation by campaign machinery.
Closes **G4** (admission COMPUTATION + fail-closed handover; enforcement `DUE_W8`) and **I13**.
Hard fence: **no live model start** — the first real start is W8 Visit A (I12).

---

## §1 Scope (bound by S2a concept §3.10 — settled)

Campaign-/run-spec handling · catalog resolution in anger · descriptor gate in the launch path ·
ledger write from the campaign path · ingest-on-finalize + in-flight run visibility ·
effective-view consumption by a real campaign consumer · `backup-authoritative` vocabulary +
export-selection generalization (D-S4 bridge) · cell runner + I12 retry/visit state machine ·
smallest real campaign-window consumer (I13) · catalog admission policy · WAL ruling · F-2's
four schema-shaped gaps as campaign-table design inputs.

## §2 IST (frozen from WO S2b-IST-1, 2026-07-30, HEAD `2abe23da` — verified, not assumed)

1. **Contracts.** Eight campaign workflow contracts exist as pure validators
   (`Gepetto/E3/llmac/contracts/`): campaign_preparation (column + candidate), campaign_cell,
   hypothesis (+ authorization), hypothesis_attempt, window_handoff (+ history),
   harvest_preparation, harvest_step, issue_sweep; adjacent campaign_cell_content,
   hypothesis_history. Shared idiom: closed field set, forbidden-field tuple, two recomputed
   digests, cross-checks last. **Zero production consumers** — machine-fenced in
   `tests/e3/test_contract_ownership.py:60-87` (`CONSUMER_PENDING` with due-stage tokens;
   `CLOSED_BY_CONSUMER` positive-assertion precedent). Every S2b consumer MUST move its entry.
2. **Runner/I12: NOT_FOUND.** No campaign runner, no visit/attempt/budget state. Only state
   machine: the per-run S1 machine (`manifest.py:31-40`). `attempt` hardcoded to `1`
   (`adapters/manual_prp_lifecycle.py:77`). Sole WORKING-bundle creator
   `manual_prp_lifecycle.py:80`; finalizers `execute:172` / `abort:187` /
   `driver._finalize_invalid:340`.
3. **F-2 gap address.** The four schema-shaped gaps live as S1 constants at
   `manual_prp_lifecycle.py:28-31`, hashed into `campaign_id:53-60`; `run_spec_id:62-70`
   hardcodes `prp-boot@v1`/trial 0/seed 0. `campaigns` table exists and is empty (ledger 310
   events, watermark clean, 8 runs / 4 subjects, 12 DEFERRED_MISSING_TARGET from the single
   identity migration).
4. **Export census.** `seedable-public` load-bearing at 12 sites; the generalization touches
   exactly four + two test assertions: MK vocabulary (`MK/policies/resilience_policy.yaml:93`),
   duplicate fallback (`persistence/resilience_policy.py:333` `_FALLBACK_RAW`),
   `E3/llmac/ledger/backup.py:64-66` (`EXPORT_CLASSES`), all 87 rows of
   `E3/llmac/classification_manifest.yaml`, plus `tests/e3/test_ledger_backup.py:185-195`.
   `persistence/baseline.py` already caller-parametrized — no change. Surfaced decision:
   `persistence/cli.py:583` would silently export zero columns post-reclassification.
5. **Admission.** `catalog.resolve_binding` (`ledger/catalog.py:306`),
   `admissible_schemes` default `("catalog", "OPERATOR_INTERIM")` (`:86-88`); refusals
   MALFORMED/MISSING/DIVERGENT/UNAUTHORIZED; authority re-checked at read time. Two callers:
   CLI (parameterized via `--admit`) and **`descriptor.py:514` — default, not threaded**.
   `authorize_descriptor` defaults to the sentinel; today's descriptor chain is legitimately
   `OPERATOR_INTERIM`-rooted (until BL-106). Sentinel bounded: only specification events
   (`events.py:157`, `:423-430`). **Version-conflict precedent:** same-id-different-digest
   refuses as `CATALOG_VERSION_CONFLICT` (`catalog.py:273-280`).
6. **WORKING lifecycle & ingest.** Bundle chain: create → raw → hash index (LAST = set
   closed) → manifest → finalize/abort via same-volume `os.replace` (commit point). Scan
   tolerates missing hash index only for `working` + non-terminal (`evidence.py:366-371`).
   **Ingest today reads `working/` too** (`store.scan` all states; `plan_gate` no filter);
   `state_dir`/`classification` sit inside the `RUN_RECORDED` payload → working-then-completed
   re-ingest = second event, different digest. Finalized bundles are immutable (hash index
   closed) → re-ingest of a finalized bundle reproduces the identical payload.
7. **WAL: premise inverted.** No `journal_mode` set anywhere in `Gepetto/E3` or the
   persistence framework; no `-wal`/`-shm` on disk. Default rollback journal. `backup.py`
   export and `restore_ledger:295-343` (single-file verify → preserve → copy → atomic
   replace) are safe BECAUSE WAL is off. Journal mode is **persistent in the DB file**.
8. **W6 seam is handoff-side.** `generate-launch`/`verify-launch`/`project-launch` are thin
   wrappers over `render/assembly.assemble`, `render/projection_adapter.project`; none
   touches the ledger, none starts anything. `campaign_cell_v1` forbids
   `resolved_launch_ref`; the launch binding lives on the Window Handoff
   (`window_handoff_v1:80`, `_certify_launch:330`, device-bound `:388-401`).
9. **Inherited stale marker.** `window_handoff_v1.py:288-290` claims "no Catalog owner
   exists yet" — `ledger/catalog.py` IS that owner now. Corrected in AP-6.
10. **Deliberately unowned:** hypothesis-authorization revocation; attempt collection
    uniqueness (contract disclaims verbatim, `hypothesis_attempt_v1:315-317`).
11. **Contract-identity facts [R1 fold-in, R2-confirmed]:** `hypothesis_attempt_v1` identity
    = (cell_id, run_event_id, schema_version), `run_event_id` mandatory (a block terminates
    the RUN, not the hypothesis, `:86-87`). `hypothesis_v1` identity includes
    `startup_profile_hash` at the same ordinal by design (`:79-86`) — competing proposals
    legal until authorization selects one.
12. **Handoff lineage facts [R2 fold-in]:** handoff identity = (cell_id, visit,
    schema_version); the history contract validates one linear lineage per `handoff_id`,
    exactly one root, no fork (`window_handoff_v1.py:479-547`); successor readings of the
    SAME window are designed capability. Closed field set + 18 forbidden fields — no
    admissibility field can be added without changing the contract.
13. **Projection write surface [R3 fold-in]:** S2a's per-mode SQLite authorizer permits
    **INSERT-only** on authoritative projections in the productive append mode — UPDATE is
    denied. Any design requiring in-place mutation of a projection row is mechanically
    impossible without an authorizer exception.

## §3 Design

### 3.1 Campaign record persistence (events + projections)

- **Ten event classes**: `CAMPAIGN_COLUMN_SEALED`, `CANDIDATE_DECISION_SEALED`,
  `CAMPAIGN_CELL_SEALED`, `HYPOTHESIS_SEALED`, `HYPOTHESIS_AUTHORIZATION_SEALED`,
  `HYPOTHESIS_ATTEMPT_SEALED`, `WINDOW_HANDOFF_SEALED`, `LAUNCH_ADMISSION_SEALED`,
  `CAMPAIGN_COMMAND_ACCEPTED`, `CAMPAIGN_COMMAND_TERMINATED`.
  Event identity is EXCLUSIVELY the S2a rule; payload = sealed record verbatim; the
  contract's `record_digest` re-verified at projection time, never re-derived.
  **[Ruled 2026-07-31, AP-4 Leg-0]** Envelope authority for all seven `*_SEALED`
  classes = the versioned deterministic-producer ref `importer:llmac-campaign-seal@1`
  (SCHEME_IMPORTER, gate-ingest precedent). The operator's DECISION authority lives
  inside the record's contract-validated authority block and is never restated on the
  envelope (§3.5 producer rule). Taxonomy consequence: the seven classes are
  operation_id-mandatory decision-class events, not content-identified fact classes;
  each also registers `PERMITTED_BLOCKS[cls] = ()`.
  **[Fold-in 2026-07-31, AP-4]** Sealed payloads carry SEMANTIC explicit nulls (e.g.
  `supersedes: None` states "root"); null admission is per-class
  (`payload_admits_nulls`), so the single pinned omit-absent canonicalization function
  stays untouched while the payload stays verbatim. The `events.event_class` CHECK is
  enumerating; class additions require the proven stored-CREATE edit under
  `PRAGMA writable_schema` behind the framework snapshot (006 precedent).
  **[Ruled 2026-07-31, K — CHECK stays]** `writable_schema` is authorized ONLY for exact
  expansion of the existing `events.event_class` enumerating CHECK, using the
  migration-006 procedure with full post-verification: verified export + framework
  snapshot before mutation · exact old/new CHECK text recorded · schema reload ·
  `integrity_check` ok · empty `foreign_key_check` · unchanged event count · surviving
  indexes/child FKs · negative unknown-class test. No column, FK, index, projection, or
  unrelated constraint surgery may use this exception. Revisit at the first new event
  class AFTER S2b (referential class registry vs CHECK) — not in AP-5/6.
  Null-regression duty (docked to AP-5): explicit null survives seal→payload→projection
  unchanged · omitted field vs explicit null yield DIFFERENT canonical payloads and
  digests · nulls admissible only in the explicitly freed fields.
- **Projection business keys (FINAL):**

  | Projection | Business key (UNIQUE) | Collection rules |
  |---|---|---|
  | `campaign_columns` | `column_id` | — |
  | `campaign_candidate_decisions` | `candidate_decision_id` | — |
  | `campaign_cells` | `cell_id` | — |
  | `campaign_hypotheses` | `hypothesis_id` | competing proposals at one ordinal LEGAL (IST §2.11) |
  | `campaign_hypothesis_authorizations` | `hypothesis_id` | `UNIQUE(cell_id, ordinal)` — one authorized hypothesis per ordinal |
  | `campaign_attempts` | `(cell_id, run_event_id)`, both NOT NULL | `UNIQUE(run_event_id)` · partial `UNIQUE(hypothesis_id) WHERE disposition = <DISPOSITION_CAUSAL_ATTEMPT>` (contract constant verbatim) |
  | `campaign_handoffs` | `record_digest` | `(cell_id, visit)` = grouping, indexed, NOT unique · nullable `predecessor_record_digest` · `UNIQUE(predecessor_record_digest) WHERE NOT NULL` (no forks) · partial `UNIQUE(cell_id, visit) WHERE predecessor IS NULL` (one root) · predecessor must belong to the same group (projection-time check) · **head = derived via anti-join** (the reading no other reading names as predecessor) — never `MAX(ledger_seq)`; no `is_head` (INSERT-only, IST §2.13; unanimous R3-1) |
  | `campaign_launch_admissions` | `window_handoff_record_digest` | one admission per handoff reading |
  | `campaign_commands_accepted` | `command_id` | — |
  | `campaign_commands_terminated` | `command_id` (references accepted) | open commands = accepted ANTI-JOIN terminated (derived, I2) — two INSERT-only tables, no status column, no UPDATE |

- **F-2 columns:** comparability key, suite/task version, sampling metadata,
  aggregation-rule tag on `campaign_cells`/`campaign_attempts`; S1 constants untouched for
  the legacy PRP kind.
- Seal via contract module (full dependency certification), then append. `FACT_ACCEPTED`
  always; `REGISTER_ONLY` never applies to campaign records.

### 3.2 Command lifecycle in the ledger + runner

**Commands are ledger facts, not table rows** — "events are the only truth" applies to
work-intent too.

- **`CAMPAIGN_COMMAND_ACCEPTED`** — appended BEFORE any external saga effect. Binds:
  `command_id` · `command_digest` (schema_version, type, target identity, named
  preconditions, desired transition, authority_ref, rationale if semantic) · the named
  preconditions **as read, with their input event digests** — the frozen precondition
  snapshot resume checks against · authority. Same id + different digest ⇒
  `COMMAND_ID_DIVERGENT`, error names the diverging fields.
- **`CAMPAIGN_COMMAND_TERMINATED`** — exactly ONE per accepted command; outcome
  `COMPLETED | REFUSED | QUARANTINED`; binds every produced domain-event digest and
  published-artifact digest. The terminal event is the replay anchor.
- Domain events reference their accepted command (`operation_id` = `command_id`). Retry
  reads accepted (+ terminated if present) and continues deterministically: terminated ⇒
  return outcome; accepted-only ⇒ resume the saga from verified state.
- **Per command type, closed matrix:** accepted-event shape · produced domain-event
  classes · the exact terminal event · permitted refusal outcomes.
- **`append_event_group()` writer contract:** ONE append transaction — revalidate named
  preconditions → validate ALL events + cross-event references BEFORE the first INSERT →
  write events in defined order → write all projections → commit fully or not at all.
  **[Fold-in 2026-07-31, AP-4; sharpened same day]** WRITER CONTRACT, not caller
  convention: `append_event_group` validates all cross-event references before the first
  INSERT, derives a deterministic insertion order or REFUSES a mis-ordered group
  (`HYPOTHESIS_AUTHORIZATION_SEALED` never precedes its `HYPOTHESIS_SEALED`; the
  authorization projection resolves `ordinal` from the hypothesis row inside the same
  transaction). No partial append on ordering faults.
  Constraint conflicts map deterministically to `COMMAND_STALE` or a specific transition
  error. `append_event()` remains the single-event special case of the same internal
  mechanism. D-S2b-15's transactional guarantee lives HERE.
- Runner: stateless between invocations; derived-only state (I2): cell state, next-reading
  (via `hypothesis_history_v1.validate_next_hypothesis`), visit eligibility, open commands
  (anti-join). Budget: structural contract cap only (ordinals 1–3); ownership recorded for
  W8 (operative budget in E³-owned column/cell record; MK at most a global ceiling).
- Run-spec derivation replaces S1 hardcoding: `run_spec_id` from (cell_id, ordinal,
  startup_profile_hash, suite version, trial, seed).
- I12 in S2b: H1→H2→H3 ladder with authorization gates, disposition handling (block ≠
  hypothesis consumption), Visit A opening on CELL_READY. Visit B recorded, NOT exercised.

### 3.3 Window consumer as a saga

1. Mint or accept `command_id` + `command_digest`.
2. Read + fully validate all inputs; preflight precondition check (early refusal —
   `REFUSED` terminal, nothing external happened).
3. **Append `CAMPAIGN_COMMAND_ACCEPTED`** (persisted intent + precondition snapshot,
   before any external effect).
4. Render launch artifacts into a staging directory.
5. Compute digests; `verify-launch` against the staged artifact — must pass.
6. Publish artifacts atomically (same-volume rename).
7. **`append_event_group`:** revalidate preconditions → handoff reading + admission +
   `CAMPAIGN_COMMAND_TERMINATED(COMPLETED)` binding all digests — the truth commit point.
8. Retry same `command_id`: digest binding verified via accepted event; artifacts verified
   against expected digests (existing+matching ⇒ proceed to step 7; existing+mismatched ⇒
   `DIVERGENT_ORPHAN`, halt); never re-mint, never "file exists" errors.
9. **Orphan trichotomy — basis semantics in AP-6:** `RESUMABLE_ORPHAN` (precondition
   snapshot still verifies ⇒ same command completes step 7) · `STALE_ORPHAN` (snapshot no
   longer verifies ⇒ fail-closed quarantine + `TERMINATED(QUARANTINED)`) ·
   `DIVERGENT_ORPHAN` (digest mismatch ⇒ never adopt, manual investigation). Orphans never
   in start-eligible paths.
10. G4 demo (AP-7): full chain on real data + crash-after-publish, resume, stale
    quarantine, divergent refusal + chaos tests (simulated FS faults, process kills).

**Saga order — publish BEFORE ledger append (operator-ratified via R4 waiver):** an event
referencing a never-published artifact would corrupt the authoritative truth itself
(artifacts are not reconstructable from the ledger — it holds digests, not bytes); an
orphan artifact without an event is a filesystem hygiene problem with a defined lifecycle.
The persisted-intent concern is met by the ACCEPTED event, not by inverting the order.

### 3.4 Ingest-on-finalize + in-flight visibility

- `plan_gate` state filter: finalized bundles only; `store.scan` stays an honest full
  reading; `working/` reported as `IN_FLIGHT`, skipped by planning. D-S14 reserved.
- `llmac status`: file-read leg for `working/` bundles (run_state, subject, age),
  source-labeled.
- Pending-set ingest: finalized-on-disk minus ingested-in-ledger, runner-invoked at
  finalize AND standalone re-runnable. Idempotency explicit: finalized bundles are
  immutable (IST §2.6) ⇒ re-ingest reproduces the identical payload and event digest ⇒
  the ledger's digest uniqueness deduplicates; re-running the pending set is always safe.

### 3.5 Admission via `LaunchAdmissionV1`

Companion contract (same idiom as the existing eight), **`LAUNCH_ADMISSION_SEALED`** event
class, immutable companion artifact beside the launch script. The handoff contract stays
untouched (IST §2.12).

- Binds: `window_handoff_record_digest` · catalog-resolution, descriptor, and observation
  event digests (the complete input set).
- Carries, STRICTLY separated: **`requested_by_authority_ref`** (the commanding operator) ·
  **`computed_by`** (consumer identity + rule version) · both admissibility results
  (`artifact_generation_admissible`, `live_start_admissible`) · closed refusal-reason enum
  (e.g. `DESCRIPTOR_AUTHORITY_INTERIM`).
- The admission is a **point-in-time derived finding**, not a standing start permission.
  The envelope authority designates the trusted deterministic producer; the operator
  authorized the computation, not its result.
- Re-authorization never mutates: new handoff reading + new admission + new artifacts.
- **W8 treats `live_start_admissible=true` as NECESSARY, NOT SUFFICIENT:** the start gate
  re-checks current catalog/descriptor authority at start time. G4 = computation +
  fail-closed handover; enforcement `DUE_W8`.
- Catalog strictly `catalog`-rooted (`resolve_binding` default flips to `("catalog",)`);
  `descriptor.py:514` threads `admissible_schemes` explicitly (visible widening, removed by
  BL-106); CLI `--admit` unchanged (empty ⇒ strict default); BL-106 not pulled forward.

### 3.6 `backup-authoritative` + export generalization (D-S4 bridge)

Atomic in ONE AP: vocabulary YAML + `_FALLBACK_RAW` (the pair) + all 87 manifest rows +
`EXPORT_CLASSES` + the two bridge assertions. New projections born `backup-authoritative`.
Machine-derived validation: an AP-1 test derives the expected class assignment from the
live schema + classification module and compares the manifest against it — no hand-checked
list. Site-7 ruling: `cmd_export_baseline` refuses loudly on zero exported tables
(`EXIT_FAILED` + pointer to the DB-specific export) — generic, no vocabulary flag.

### 3.7 WAL ruling — enforced

**[RULING 2026-07-31, operator — supersedes the R2-F4 refuse-everywhere spelling]**
Writable opens REPAIR: `PRAGMA journal_mode=DELETE` is executed and verified, so a
WAL-flipped DB is converted back and operation continues; RO opens refuse with a
structured error naming the found mode (they cannot set pragmas). Rationale: the E³
ledger is not system-critical the way EC governance data is; irregular-activity
detection is Epoptis's future duty (perception → MK), not a connection factory's; and
the mechanism is SQLite-specific ahead of a possible PostgreSQL/DuckDB move.
Backup/restore preflight still refuses on `-wal`/`-shm` sidecars. Revisit trigger
unchanged: second concurrent writer with measured need (not before W11).

### 3.8 Consumer-ledger matrix (I13 accounting)

| Contract | Production consumer | AP | Observable effect |
|---|---|---|---|
| Column / Candidate | runner cell admission | AP-5 | cell prep REFUSES without READY column / ADMITTED candidate |
| `campaign_cell_v1` | runner + window consumer | AP-5/6 | window open refuses non-READY cell |
| `hypothesis_v1` | runner ordinal ladder | AP-5 | H2 REFUSED while H1 lacks a causal attempt |
| `hypothesis_authorization_v1`* | runner + window consumer | AP-5/6 | window open refuses unauthorized next-reading |
| `hypothesis_attempt_v1` | runner disposition handling | AP-5 | BLOCKED_* does not consume the ordinal |
| `hypothesis_history_v1` | runner next-reading | AP-5 | `validate_next_hypothesis` gates proposals |
| `window_handoff_v1` | window consumer saga | AP-6 | handoff seal = launch-artifact precondition |
| `CampaignCommandV1` (new, S2b) | runner + saga | AP-5 | ACCEPTED before effects; divergent id refused; replay returns outcome |
| `LaunchAdmissionV1` (new, S2b) | window consumer (computation) | AP-6 | admission sealed + paired; ownership-test entry added; enforcement `DUE_W8` |
| `campaign_cell_content_v1` | closes with the cell cluster **[ruled 2026-07-31, AP-5]** | AP-5 | four contracts import it; cannot stay pending once the cluster closes |
| harvest trio | closes transitively **[ruled 2026-07-31, AP-5 — supersedes the DUE_COLUMN_OPEN pending fence]** | AP-5 | the cell-seal path certifies completions (`validate_harvest_completion` → CELL_READY), making the trio reachable from cli; the fence test requires closed contracts to import zero pending modules. Closure asserts CONSUMER EXISTENCE only — authoring real harvests stays column-open/W8 substance |
| `launch_script_projection_v1` | none (fence) | — | `DUE_W8_OR_W11` |

*fence-list naming follows `test_contract_ownership.py`; entry moves verified per AP.
**AP-6 Leg-0:** sixteen-kind source matrix, hard STOP on any unsourceable kind;
`resolved_launch` resolves to a verified W6 artifact or ledger source fact.

## §4 Decisions (all operator-ratified 2026-07-31)

- **D-S2b-1** WAL off, enforced (§3.7; ruling 2026-07-31: writable = repair, RO = refuse).
- **D-S2b-2** Finalized-only ingest; pending-set; explicit re-ingest idempotency (§3.4).
- **D-S2b-3** Admission fail-closed default `("catalog",)`; explicit descriptor threading.
- **D-S2b-4** Generic `export-baseline` refuses empty exports loudly.
- **D-S2b-5** Ten event classes; identity = S2a rule; keys per §3.1 FINAL matrix.
- **D-S2b-6** Campaign state derived, never stored; runner stateless.
- **D-S2b-7** F-2 schema columns land now; methodology stays backlog.
- **D-S2b-8** Hypothesis-authorization revocation stays unowned; W8-gated.
- **D-S2b-9** `CampaignCommandV1`; `command_id` = `operation_id`; replay returns outcome;
  stale refuses deterministically.
- **D-S2b-10** Window consumer saga; ledger append = truth commit point;
  publish-before-append order.
- **D-S2b-11/12** Dual admissibility via companion contract; point-in-time snapshot, not
  standing authorization; requester/producer separated; W8 re-checks at start gate.
- **D-S2b-13** `command_digest` full command identity; `COMMAND_ID_DIVERGENT` names
  diverging fields.
- **D-S2b-14** Orphan trichotomy RESUMABLE/STALE/DIVERGENT; basis semantics in AP-6;
  AP-7 demonstrates + chaos tests; orphans never in start-eligible paths.
- **D-S2b-15** Precondition double-check: preflight + atomic revalidation inside the
  append transaction (the guarantee).
- **D-S2b-16** Command lifecycle as ledger events (ACCEPTED freezes precondition snapshot
  + input digests; TERMINATED exactly once, binds all produced digests); open commands
  derived by anti-join over two INSERT-only projections.
- **D-S2b-17** `append_event_group()` atomic batch writer; validate-all-before-first-INSERT;
  `append_event` = single-event special case; per-command-type closed matrix.

## §5 AP cut

| AP | Content | Depends on |
|---|---|---|
| AP-1 | D-S4 bridge + machine-derived 87-row validation + site-7 refusal | — |
| AP-2 | Ingest state filter + `IN_FLIGHT` + status in-flight leg | — |
| AP-3 | Admission flip + descriptor threading + CLI + WAL enforcement | — |
| AP-4 | Seven record classes + their projections + F-2 columns + identity matrix + authorizer + backup rows | AP-1 |
| AP-5 | Command classes (ACCEPTED/TERMINATED) + `append_event_group` + `CampaignCommandV1` + runner + spec derivation + I12 ladder — σ-Pivot: command infrastructure with its first consumer | AP-4 |
| AP-6 | **Leg-0: sixteen-kind source matrix (hard STOP).** `LaunchAdmissionV1` + `LAUNCH_ADMISSION_SEALED` + identity/authority/projection/backup rows + window consumer saga 1–8 + orphan trichotomy basis + stale-comment fix — contract and consumer atomic. **[Docked 2026-07-31, AP-5b]** Preflight extends to ALL command types (named-precondition evaluation; `PRECONDITION_UNMET` distinct from `COMMAND_STALE`) — D-S2b-15 conformance · `next_reading` is NOT yet on the submit path: history assembly is window-consumer work, do not assume it wired · stale-stays-open vs unfixable-closes is the distinction the D-S2b-14 trichotomy formalizes. **[Ruled 2026-07-31, AP-6 Leg-0 STOP]** Three handoff kinds (profile, profiles, resolved_launch) had NO production source (loose JSON; no `ARTIFACT_KINDS` entry) — R2-Q4's "sourceable" verdict was wrong. Split: **AP-6a** = migration 008 + `LaunchAdmissionV1` + class + preflight uniformity + comment/config root. **AP-6b** = saga on real sources; `ARTIFACT_KINDS` extends by `PROFILE_RECORD` + `RESOLVED_LAUNCH`, registered `SOURCE_FACT_INGESTED` with `REGISTER_ONLY` (NEVER evidence-eligible — specifications, not evidence); content digests bound in the ACCEPTED snapshot; the saga registers before sealing · AP-6b delivered the registration slice; **[Pinned 2026-07-31]** "the three artifacts" = the W6 INPUTS (`generate-launch`/`project-launch` both consume profile, resolved_launch, --evidence-corpus; the corpus needs no new kind — evidence_v2 records are RECORD artifacts) · **AP-6c** = the saga remainder: window-open command (as_read: cell, next-reading, named candidate, three W6-input digests), history assembly → `validate_next_hypothesis`, saga 1–8 + trichotomy basis, ownership moves retiring `DUE_AP6B`, CLI verbs, W6-driven real-run · AP-6b/6c also removes `_check_candidate_sealed`'s any-candidate fallback (the window-open command states the candidate it read) and retires `DUE_AP6B`. **[Ruled 2026-07-31, gate structure]** Closing the campaign cluster emptied the WORKFLOW gate; ruling A: RETIRE it, six gates → five (B = re-populating by moving tests back is fabricated occupancy; C = an empty gate selects nothing and reads green). Code/runner/tests only — master.md reflects five gates at SLICE CLOSE, not before | AP-2,3,5 |
| AP-7 | G4 E2E: crash/resume/stale/divergent demos + chaos tests + ingest-on-finalize wiring + acceptance run on real data. No first-time safety semantics. **[Docked 2026-07-31, AP-2 finds]** guard the `scan_bundles` manifest read (absent/truncated working manifest must classify, not raise) · isolate the `test_ledger_cutover.py` status tests from the live evidence root · **[Docked 2026-07-31, AP-6c]** harden `classify_orphan`: compare artifact BYTES against bound digests, not the manifest alone (a tampered artifact with intact manifest must read DIVERGENT, never RESUMABLE) · exercise `_harvest_side` None-vs-absent against `validate_next_hypothesis`'s "absent ≠ empty" rule on real data | AP-6 |

Per AP: Leg-0 probe + STOP, real-run duty, estate-only while iterating, full suite once at
AP end (operator ruling 2026-07-31 — see §8). G4 closes at slice close review.

## §6 Non-goals (fences)

No live model start · no start ENFORCEMENT (computation only) · no Visit B execution · no
F-1 purge · no F-2 methodology · no MK as authorizing actor · no budget-policy authoring ·
no revocation model · no BL-106 pull-forward · no WAL · no `launch_script_projection_v1`
consumer claim · no harvest AUTHORING (real completions/sweeps/steps stay column-open
scope; the trio's validators closed transitively via the cell-seal path, AP-5 ruling) ·
no `abandon` verb (trichotomy covers it;
revisit only if AP-7 demos show a gap).

## §7 Affected files (by AP; anchors from IST — Leg-0 per AP re-verifies)

- **AP-1:** `MK/policies/resilience_policy.yaml` · `persistence/resilience_policy.py`
  (`_FALLBACK_RAW`) · `E3/llmac/ledger/backup.py` · `E3/llmac/classification_manifest.yaml`
  (87 rows) · `persistence/cli.py` (`cmd_export_baseline`) · `tests/e3/test_ledger_backup.py`
  · `persistence/tests/test_resilience_policy.py` · new machine-derived manifest test.
- **AP-2:** `E3/llmac/ledger/bundles.py` (`plan_gate`) · `E3/llmac/cli.py` (status,
  reconcile) · `tests/e3` estate.
- **AP-3:** `E3/llmac/ledger/catalog.py` (default flip) · `ledger/descriptor.py:514`
  (threading) · `ledger/connection.py` (journal-mode enforcement) · `ledger/backup.py`
  (sidecar preflight) · `E3/llmac/cli.py` · tests.
- **AP-4:** `ledger/events.py` (7 classes, identity matrix) · `ledger/projector.py` ·
  `ledger/writer.py` (authorizer surfaces) · new migration(s) ·
  `classification_manifest.yaml` (new projection rows) · `tests/e3`.
- **AP-5:** new `E3/llmac/campaign/` (command contract, runner, spec derivation) ·
  `ledger/events.py` (2 command classes) · `ledger/writer.py` (`append_event_group`) ·
  `tests/e3/test_contract_ownership.py` (entry moves) · new tests per contract pattern.
- **AP-6:** new `contracts/launch_admission_v1.py` · `E3/llmac/campaign/` (window saga) ·
  `ledger/events.py`/`projector.py` (admission class) · `contracts/window_handoff_v1.py`
  (stale comment only) · `test_contract_ownership.py` (LaunchAdmissionV1 entry) · tests.
- **AP-7:** reconcile orphan classes · campaign ingest wiring · chaos/crash test suite.
- **Slice close:** `workspace/master.md` (§6 baselines + Current Status; ONLY at close).

## §8 Testing

**[RULING 2026-07-31, operator]** AP-end verification = the full suite ONCE under xdist
(it already collects `tests\e3`); during iteration: affected estate + mapped gates only.
The grouped six-gate run with per-gate counts moves to SLICE CLOSE (baseline capture),
alongside elevated T3. Supersedes the S2a-era dual run (six gates + full suite per AP),
which duplicated ~7.7k e3 executions per AP for marginal attribution value. AP-1 ran under
the old rule (historical). Count mismatch under `-n auto` stays a finding → serial fallback
+ report; elevated-T3 trailing expectation tracked for the operator. New contracts (`CampaignCommandV1`,
`LaunchAdmissionV1`) get per-contract test files following the existing pattern (incl.
test-support builders). AP-1 adds the machine-derived manifest-validation test. Real-run
duty per AP: every AP executes its production path against real data (live ledger, real
evidence roots). AP-7 adds chaos tests: crash-after-publish, kill-during-append, staged-dir
partial rename, sidecar-present preflight refusal. Baselines will drift upward per AP;
each AP close records the new counts.

## §9 Handoff (forward-look for implementing sessions)

Next step: fresh Leg-0 probe for AP-1 (read-only; verify the four bridge sites + test
anchors against live HEAD), then AP-1 WO to Windows-CC (self-contained, ≤5 KiB, target
instance line 1). Report channel: `workspace/Info_Transfer.md` (atomic overwrite) +
terminal summary with complete commit commands. Commits operator-only, single line,
`--no-verify`, ≤72 chars. Concept corrections fold in-place with dated markers. The four
fences most at risk during implementation: no live start (W8) · enforcement stays DUE_W8
(computation only) · harvest trio stays CONSUMER_PENDING · `launch_script_projection_v1`
untouched. AP order is 1→2→3 in any order (independent), then 4→5→6→7 strictly.


---

## §10 Slice Close Review — 2026-07-31 (CLOSED)

**G4 CLOSED** with the §3.5 wording: admission COMPUTATION and fail-closed handover are
proven; start ENFORCEMENT stays `DUE_W8`. Acceptance evidence: live ledger 310→318 CLEAN —
honest `BLOCKED_EVIDENCE` column · operator-authorized candidate (`operator:mirko`, one
command) · well-formed SEAL_CELL **REFUSED** with zero domain events (two independent gates)
· `ingest-pending` NOTHING_PENDING · closing export, unexported 0. I13: CONSUMER_PENDING =
exactly `launch_script_projection_v1` (`DUE_W8_OR_W11`); CLOSED_BY_CONSUMER = 11 asserted
pairs.

**Close baselines (first FIVE-gate era; per-gate NOT comparable to the six-gate era):**
five gates grouped (elevated) **7,950 + 23** · full suite executor **11,525 + 27** ·
elevated T3 **11,528 + 24** (+3/−3 privilege delta, historical pattern) · 77 mapped files /
5 gates · migrations through 008 · ledger 318 events, watermark CLEAN.

**Executed:** AP-1 · AP-2 · AP-3(+ruling: WAL writable=repair/RO=refuse) · AP-4(+Option A
authority) · AP-5a/5b(+harvest transitive closure) · AP-6a/6b/6c(+artifact kinds, gate
retirement A) · AP-7(hardenings, chaos, ingest-pending, G4 acceptance). All rulings live as
dated markers in §3/§5.

**Open threads carried (owners named):** start enforcement + `launch_script_projection_v1`
+ harvest formalization + budget authoring + revocation + BL-106 +
`_check_run_unrecorded` note → **W8** · W2 runtime-version re-research (Gemini/Perplexity
brief) → **next chat, first task** · class-registry-vs-CHECK revisit → first new event
class after S2b · harvest automation → own BL at pull · F-1/F-2 → backlog · BL-118/119 →
hard-after BL-052 merge · loud WAL repair → "aktuell nein" (Epoptis-era candidate).

**Lessons:** consumer APs were cut too big — three forced splits, all at clean seams; size
to 1–2 CC responses. R2-Q4's majority "sourceable" verdict was wrong; the mandatory
source matrix caught it before code. Real-run duty found 5+ defects unit tests could not
see (terminal-anchor, traceback-escape-to-published, live-root test leak, nested-null
canonicalization, uniqueness-race). The unplanned DIVERGENT halt is the trichotomy's best
validation.
