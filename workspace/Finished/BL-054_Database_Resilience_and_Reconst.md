# BL-054 — Database Resilience & Reconstructability

**Status:** v1.0 — complete; ready to merge. All layers + APs green & committed on `feature/bl-054` (L0…AP-6, A1, A2, A3, B2, B3); B4 deferred (Triangle: governance-staleness / MK-decision-rollback risk, not a v1 need); owner-semantic detectors split to BL-079; `access.db` identity-only by design (transient runtime state — see §0). §1–§13 are the original design intent; the authoritative as-built record is §0, with inline **[v0.7]** notes marking where implementation refined the design (now reconciled, not pending).
**Type:** `NEW` (merged: absorbs former BL-055 Registry Seed as foundation layer)
**Module:** `MK` (policy owner) · `persistence` (mechanics, neutral platform) · `EC`/S0 (domain input) | **Scope:** `CROSS` | **Size:** `L` | `PROTECTED`
**Triangle:** required (immunity policy + fail-mode + cross-DB integrity + seed paradigm)

> **Ownership note:** BL-054 is MK's stewardship/immunity function (§2). BL-055 (Registry Seed) is
> absorbed as the L1 foundation slice and removed from the backlog — no parallel item remains.

---

## 0. Implementation Status (v1.0 — authoritative as-built record)

§1–§13 are the **original design intent**, preserved for rationale. Where implementation refined the
design, the as-built decision is recorded here and flagged **[v0.7]** at the relevant inline spot.
AP-7 reconciliation: the flags *are* the reconciliation — design intent above, as-built beside it —
so the rationale history is kept rather than overwritten. **This section is the authoritative
as-built record.**

**Delivered — green & committed:**

| Layer | Built | Where |
|---|---|---|
| L0 identity | role/owner stamp + verify; `stamp`/`adopt`/`status` | `persistence/identity.py` |
| L1 seed | curated baseline export + validate-before-overwrite → git JSON | `persistence/baseline.py`; EC/MK manifests |
| **Structural export gate** | `integrity_check` · internal `foreign_key_check` · schema-version · min-row (`--force`) | `persistence/seed_validation.py` |
| Snapshot primitive | `VACUUM INTO` + retention + pre-migration hook | `persistence/snapshot.py` |
| L2 detection | `classify`: missing/empty · file-header corruption (forensics) · schema-drift · L0 identity · ok | `persistence/startup_integrity.py` |
| L3 repair | `recover` CLI: snapshot→seed precedence (registry; governance snapshot-only → fail-closed), preserve+atomic-swap+re-verify, circuit breaker, panic marker, `--dry-run`/`--reset-breaker` | `persistence/recovery.py` + `cli.py` |
| Policy | severity gradient + breaker + hardcoded fallback floor | `MK/policies/resilience_policy.yaml` + loader |

**Locked decisions since v0.6 (supersede §1–§13 where flagged):**

1. **[v0.7] Recovery restore = exact-version rule (Option A, AP-6).** A snapshot is restore-eligible
   only if `snapshot_version == expected_version` (on top of manifest-`ok`). Pre-migration snapshots
   carry V(n−1) → structurally **not** current-version restore points for steady-state corruption
   (**temporal paradox**): they are rollback / migrate-forward sources, not steady-state restore.
   **Restore-then-migrate (Option B) deferred** (→ B4). The steady-state snapshot arm is filled by a
   **manual `snapshot` producer** (→ A3), since the pre-migration hook structurally cannot.
2. **[v0.7] Deferred-class boot disposition reads policy (A1).** `plan_recovery`'s semantic branch no
   longer hardcodes `boots=True`; it reads `BootDecision` from MK policy (NO→fail-closed,
   YES→degraded-boot, CONDITIONAL→boot + repair-command). Disposition is wired; **detectors are not**
   (next point).
3. **[v0.7] Owner-semantic *detectors* split to BL-079** (depends BL-062). `cross_db_fk_inconsistency`,
   `data_drift`, and the export checks **required-singletons** + **owner-invariants** are
   content-correctness validators, not file-resilience. Their **detectors do not exist** in BL-054
   (the recovery branch + policy disposition are prepared and wait for them); they validate against
   the client topology / identity contract **BL-062** defines, so they live in **BL-079**, downstream
   of BL-062. The **structural** export gate (table above) stays in BL-054 and is done.

**Completeness bar (all green; B4 deferred, see below):**

- **A2 — DONE (registry write-surface guard + seed-refresh contract).** The six raw `RegistryStore`
  write methods (`RAW_WRITE_METHODS`, SSOT in `store.py`) may originate, per method, only from a
  sanctioned set. Two tiers: **facade-backed** writes (`add/update/delete_instance` →
  `RegistryTooling`; `update_status` → `RuntimeLifecycleStore`), where a direct call bypasses
  validation; and **self-validating direct writers** (`update_runtime_ui_values`,
  `update_runtime_bounds`), which validate inside the store method and have no facade by design —
  their owner calls them directly (S2 profiles API for UI values; Assessment Center for bounds, no
  live writer yet). A static AST drift-sensor (`test_registry_write_surface_guard.py`, separate from
  the cross-domain `test_import_guard.py`) pins it. Its first run flagged **exactly one** production
  raw write — the profiles-API ui_values patch — confirming it is the *only* direct writer and is
  sanctioned-by-design (doubly validated, handler + store layer), not a bypass; everything else
  already routes through a facade. The §3 raw-S2-write concern is thereby closed. Seed-refresh pinned structurally: the write modules don't import the seed-export
  machinery, so a write can never auto-refresh the git baseline (refresh = explicit operator
  `export-baseline`). **Mechanism note (IST schlägt Triangle):** Triangle briefly favoured inverting
  the import-guard (forbid `RegistryStore` imports outside the facades); IST refuted it — eight
  production modules (router + M2) import `RegistryStore` for reads, so an import ban would either
  whitelist the whole router (proving nothing) or force the vetoed S2 rewrite. A per-method
  raw-call drift-sensor is the correct axis. Grey mutators classified for B3:
  `update_runtime_ui_values`/`update_runtime_bounds` = durable-curated (origin: profiles API /
  Assessment Center), `update_status` = lifecycle/transient.
- **A3 — DONE (manual `snapshot --db` producer).** A new `snapshot --db` CLI subcommand writes a
  verified current-version restore point: it classifies first and snapshots **only an OK DB**
  (healthy + current-version + correctly-stamped), refusing a damaged / drifted / wrong-identity DB
  so a poisoned restore point can never be minted (frozen principle). The snapshot is restore-eligible
  by construction — `VACUUM INTO` carries the current schema version + L0 stamp, and the primitive
  integrity-verifies + retention-prunes it — filling the steady-state arm the pre-migration hook
  structurally cannot (temporal paradox). The **governance snapshot arm is now demonstrable**
  end-to-end (snapshot → corrupt → `recover` restores from the manual snapshot; governance is
  snapshot-only, so the manual snapshot is its only restore source).
- **B2 (keystone) — DONE (preflight automat).** A new `preflight` CLI subcommand classifies + runs
  bounded recovery over all managed DBs (aggregate exit 0/1, exit 3 on policy fallback, never resets
  the breaker); the Workbench launcher calls it before any service starts (replacing the detect-only
  `status` preflight) and holds the window open on failure so the panic marker / operator command
  stays visible. Per-class disposition inherited from `plan_recovery`: schema_drift and arm-less DBs
  fail closed with an operator command (no auto-migrate / no auto-create at boot in v1 — B2 decisions
  A/B, Triangle-confirmed). The detect path was already live (launcher `status` ran the full
  `classify`); B2 added the repair arm.
- **B3 — DONE (automatic snapshot producer: curation-event trigger).** Durable-curated writes now
  mint a verified `auto`-tagged restore point on their own. **Trigger = curation-event only;
  periodic deferred indefinitely** (no host scheduler exists — a time-driven cadence would be
  net-new infrastructure with no consumer; σ-Pivot). **Tight allowlist** ("in a snapshot" ≠
  "triggers a snapshot"): registry `add`/`delete`/`import`/`update_instance` and governance
  `set_approval`/`set_limits`/`set_authz_flag`/`set_workspace_root` trigger; `update_status`,
  `update_runtime_ui_values`/`bounds`, `set_display_name`, `clear_slot`, and the migration /
  scaffolding paths do **not**. **Seam = injection** (Triangle-locked): the write facades
  (`RegistryTooling`, `GovernanceTooling`) take an optional best-effort `snapshot_hook` and fire it
  post-success; the hook is built + injected by the composition sites (registry CLI, governance CLI,
  S1 `/ops/clients`, `set_workspace_root`) via `make_auto_snapshot_hook(role, db_path)`, so a domain
  facade never imports `persistence.cli` and never resolves snapshot specs itself. **Producer:** the
  classify-gate is extracted from the manual `snapshot` command into the shared
  `produce_validated_snapshot(...)` (primitives, not `DbSpec` — mirrors `classify`/`recover_database`);
  `cmd_snapshot` is its first consumer (`tag="manual"`), the hooks the second (`tag="auto"`).
  `produce_auto_snapshot` adds a **stateless leading-skip coalesce** (~2 min, `tag="auto"` only): a
  burst of curation writes yields one snapshot at the window's leading edge — honest property, the
  live DB holds the truth and the precise post-session point is the manual `snapshot`. **Retention is
  now per-tag** (`snapshot.py::_prune` scoped to the tag just written): a high-frequency `auto` floor
  can never evict a `manual` / `pre_migration` restore point. **Best-effort throughout** — a snapshot
  failure logs and never fails the curation write. Frozen principle upheld: only intended, validated
  curated writes trigger, the producer stays classify-gated (a semantic operator error is not
  corruption — `classify=OK` is correct and the snapshot is exactly the rollback point before the
  next mistake), and detection is never a trigger.
- **B4 — DEFERRED (Triangle, no backlog item).** Restore-then-migrate (relax exact-version so an
  older snapshot is restored *then* migrated forward). Both reviewers voted defer: B3 already healed
  the root cause (every curation now mints a current-version snapshot, so "only a stale snapshot
  exists" went from likely to exotic), and the real risk is not the migration but **semantic
  staleness** — an old `governance.db` snapshot can resurrect removed authz flags / old limits /
  rescinded approvals = an unnoticed MK-decision rollback, not mere data loss. No backlog item: the
  current risk is already massively reduced and `governance` stays fail-closed-with-operator-hint on
  stale-only. **Future shape if ever built:** manual-only explicit opt-in (never boot-auto-recovery),
  single-version gap only, `migrate-on-temp-before-swap` containment mandatory, precedence
  current-snapshot > seed > explicit stale snapshot.
- **AP-7 — DONE (close).** `Golden Path: Database Resilience` runbook folded into master.md §3,
  consolidated live-smoke, §1–§13 reconciled with §0 (flags relabelled as-built, not pending), frozen
  principle folded in (below), disposable B3-Triangle relay artifact deleted, this concept + the
  BL-054 handoffs archived to `workspace/Finished/`, single `--no-ff` merge.

**Frozen snapshot-trigger principle (load-bearing — do not weaken):** a snapshot is minted *only*
from an OK DB (the producer is classify-gated: healthy + current-version + correctly-stamped), *only*
on an intended validated curated write (tight allowlist), and **never** by detection or the migration
path. A semantic operator error is **not** corruption — `classify=OK` is correct, and the snapshot is
exactly the rollback point taken *before* the next mistake. This is what makes auto-snapshots safe to
fire blind: a damaged / drifted / wrong-identity DB can never become a poisoned restore point.

**`access.db` is identity-only by design (not a gap).** Its four tables are transient runtime state
(sessions, pre-auth requests, a forensic log, a migration-seeded `root_revision` counter) — there is
nothing curatable to baseline, and restoring a stale snapshot would resurrect dead sessions / stale
approvals. Correct recovery is the one already wired: fail-closed → `migrate up` → fresh empty schema,
sessions re-establish on reconnect. The authoritative access-control data (client policy, authz,
limits, workspace_root) lives in `governance.db`, which is fully protected.

**Work map (v1.0 close):** the operational runbook is master.md §3 (`Golden Path: Database
Resilience`); the design + rationale is this concept. This concept and the BL-054 handoffs are
archived to `workspace/Finished/` at close; the handoff's frozen snapshot-trigger principle is folded
into this §0 above. The former chat-artifacts (AP-6 concept, Open-Topic snapshot-trigger, replanning
agenda, B3-Triangle relay) are **dissolved**, not docked: AP-6 mechanics → §4; status + principle →
this §0.

---

## 1. Goal & Scope

Make the system's operational SQLite databases reconstructable from a known-good source,
self-checking at startup, and recoverable through a **case- and severity-appropriate decision
tree** — never a blind auto-repair. Recovery must never silently destroy live state or propagate
corruption; the correct failure mode is the least-destructive one that preserves diagnosis.

This is **MK's immunity/stewardship function** — the Beekeeper keeping the hive (the databases)
alive through corruption, loss and failed change.

**Two recovery sources, two jobs (the load-bearing distinction):**
- **Snapshots** (`VACUUM INTO`, local, rotating, binary) preserve the **latest live state**.
- **Seeds** (git-tracked, text) reconstruct the **last operator-committed curated baseline**.

**Scope (v1):** Two scope tiers. **Identity (L0)** covers **all managed system DBs** in the
persistence registry — `governance.db` (MK), `registry.db` (EC), and `access.db` (EC): every
operational system DB declares and verifies its role + owner. **Seed / snapshot / recovery (L1+)**
remain exactly two for v1 — `governance.db` and `registry.db`; `access.db` gets an identity stamp
only, no seed/snapshot mechanics this round. The framework is reusable, but **later semantic stores
(CORDIS, Epoptis, E³, Kalliope, …) must opt in explicitly** with their own classification +
invariants. v1 does not generalise into an all-DB recovery framework.

---

## 2. Ownership & Authority (anchored to Target Architecture — kept lean)

The constitution places *immunity* in MK (N3, *Melissokómos* — the Beekeeper): MK authorities
include **"Policy definition and ownership (all policy config files)"** and **"Ethics and immunity
review"**; the ownership matrix lists **Ethics / Immunity → MK** (detected by *MK + Epoptis*),
domain = **"Value drift, corruption, principles"**. *Corruption* is constitutionally MK's.

`persistence/` is **not** ownerless: Fact Sheet declares `Owner: Mirko Kubin`,
`Layer: Infrastructure`, Stable; it is a **domain-neutral platform** serving both DBs. It stays
neutral — moving it under MK would make MK own EC's registry migrations.

**Three-tier ownership (conceptual; the only new structure is one MK policy file):**

| Tier | Owner | Owns |
|---|---|---|
| **Policy / approval** | **MK** | severity gradient (boot vs degrade), corruption/immunity-event definition, recovery rules, circuit-breaker thresholds, the **approved classification vocabulary + severity mapping + global safety constraints + thresholds** |
| **Domain classification** | DB owners (`EC/registry`; `MK/governance` for its own data) | **classification manifests** — which of *their* tables/columns are curated / transient / secret (the factual classification) |
| **Mechanics** | `persistence/` (unchanged) | execution: snapshot, seed import/restore, classification *engine*, temp-DB validation, circuit-breaker sidecar. **Refuses export if an owner manifest and MK policy disagree.** |

This keeps the separation **conceptual, not structural**: no mechanics move, no `MK/immunity/`
directory. The one new home is `MK/policies/resilience_policy.yaml`; persistence reads it — the
established `worker_policy.yaml` pattern.

**Detection / decision / execution:** detection = **MK + Epoptis** axis (v1 = mechanical bootstrap
check; richer integrity-event emission = future Epoptis contract, not built here); decision = **MK
policy**; execution = **persistence mechanics** reading that policy.

**Lifecycle nuance:** recovery fires at **bootstrap, before M² is up** → the policy is read
**directly from the MK policy file**, not via M²'s runtime governance bundle.

**BL-062 relationship:** BL-062 (Identity/Trust) and BL-054 (Resilience) are **both MK organs** —
the AP-4 governance watchpoint is MK-internal sequencing, not a cross-domain boundary.

---

## 3. IST (verified live)

- `*.db` globally gitignored (correct). `governance.db` has a **baseline-only** git seed; `registry.db`
  has **no seed** — ~22 rows in the binary only.
- Only safety net: `RegistryTooling._auto_export` — JSON of one table, on pre-delete/pre-import,
  gitignored backups dir. Not periodic, not full-DB, not git.
- **No `VACUUM INTO` anywhere** (1645 files) → no WAL-safe snapshot, no pre-migration backup hook.
- `persistence/bootstrap.py::check()` = read-only 6-state schema-version gate emitting recovery
  commands; file corruption **raised, not classified**; cross-DB FK + data-drift unchecked.
- `persistence/` Fact Sheet: `Owner: Mirko`, `Layer: Infrastructure`, Stable; manages both
  `registry` + `governance`. Neutral platform, not ownerless.
- **No cloud-sync on `D:\Lab`** (operator-confirmed) → torn-WAL-via-sync void; `VACUUM INTO` still
  correct. Stray `.tmp.driveupload` gitignore line = dead residue (trivial future cleanup).
- MK policy surface today: `MK/policies/worker_policy.yaml` + `worker_instructions.yaml` (V1.4 header,
  MK-approval-gated). The resilience policy is one more such file.
- Write-surface gap: `RegistryTooling` validation reached only via `cli.py`; S2 writes directly
  through `RegistryStore`, bypassing validation, cross-DB FK checks and auto-backup.

---

## 4. Design — four layers + one primitive (+ a hardcoded floor)

Throughout: **MK policy decides, persistence mechanics execute.**

### Hardcoded fallback policy (protects the Beekeeper)

The bootstrap layer must parse `resilience_policy.yaml` to know how to behave on error. If that file
is **missing, unreadable or invalid YAML**, the immunity system would die before it checks a single
DB. Therefore a **minimal hardcoded fallback policy lives in `persistence/bootstrap.py`**: on
policy-load failure it engages immediately with the safest defaults — **full fail-closed for every
class except `missing`/`empty`** — and surfaces the policy-load failure itself as a distinct fault.
Policy file corruption never escalates to an unhandled crash.

### L0 — DB Identity & Authority (runs first)

Cannot check integrity until the **authoritative** DB is confirmed (BL-062 surfaced a real
divergence between the Access/CLI-resolved `governance.db` and the live worker stack's DB). Both DBs
are valid SQLite, so path + schema alone cannot tell a swapped file apart.

- A small persisted identity stamp per DB (`_sys_metadata`): **`db_role` + `schema_owner`
  (mandatory)**; **`db_instance_id` optional**, `created_from` (manual/adopt/migration) optional.
  `schema_version` is **deliberately not** duplicated into the stamp — `_schema_version` is the
  framework's single source of truth for version; a second copy would drift. `db_role` +
  `schema_owner` are mandatory fields on the persistence DB registry (`DbSpec`), declared for all
  managed system DBs. No full DB-UUID lifecycle in v1.
- Startup resolves the canonical path and confirms role + owner + schema identity.
- A divergent / non-authoritative DB is its **own failure class** — an identity error, **never**
  mistaken for corruption. Integrity checks run only against confirmed-authoritative DBs.

### L1 — Reconstructable **baseline** seed (foundation)

The git seed is the **validated deployment baseline**, committed by the operator in the dev cycle —
**not** auto-committed at runtime. Live state lives in the snapshots, not in git.

- Git-tracked **text**, JSON + Pydantic for both DBs (readable diffs; Pydantic defaults let seeds
  self-migrate across schema additions). The CLI path produces a **curated baseline export**.
- **Table AND column classification** via **owner manifests**, approved by MK policy:
  - tables: `durable-curated` (→ seed) vs `transient-runtime` (→ never seeded).
  - columns: `seedable-public` · `seedable-local` · `secret-never-seed` · `runtime-never-seed`.
  - **Export hard-aborts on any unclassified new column.** Additionally a **full-suite pytest fails
    hard when schema and policy/manifest are out of sync** — so a new secret column is caught at
    development time, not only at the next export.
  - Edge-case defaults: `capabilities` → transient; `root_revision` → durable-curated;
    `pending_requests` → transient (discard at boot).
- **Validate-before-overwrite** (load-bearing — §6) before a baseline export replaces the committed
  seed; on failure keep the **last good** seed + alert.

### L2 — Startup integrity classification (extend `bootstrap.check`)

Produce a **failure class**, not a boolean: `ok` · `missing/empty` · `file/header corruption` ·
`schema drift` · `cross-DB FK inconsistency` · `data drift`. The *raw schema-state check* is generic
framework (unchanged); the *corruption classification + severity meaning* is MK-policy-driven (engine
reads thresholds/gradient from the policy file), **without** relocating code into MK.

### L3 — Recovery decision tree with a severity gradient (MK policy)

Only the top severity blocks boot; lesser issues **degrade + warn** and are **never** blindly
overwritten.

| Failure class | Boots? | Action |
|---|---|---|
| `ok` | yes | normal start |
| `missing` / `empty` | yes (after restore) | **latest validated snapshot if available → committed seed fallback → verify** |
| **file / header corruption** | **NO** (until restored) | preserve corrupt file (forensics) → latest validated snapshot → committed seed fallback → verify |
| `schema drift` | conditional | migration path; fail-closed **only** if the migration fails |
| `cross-DB FK inconsistency` | **yes, degraded** | deterministic absorb (below); **never** overwrite seed/snapshot — **[v0.7] detector → BL-079 (§0.3); disposition built & policy-driven (§0.2)** |
| `data drift` | **per severity (below)** | warn / disable subset / fail-closed — **[v0.7] detector → BL-079 (§0.3)** |
| non-authoritative / wrong DB (L0) | **NO** | report as identity error, not corruption |
| policy-load failure | **per fallback** | hardcoded fallback engages |

**Data-drift severity** (MK policy evaluates owner-invariant severities, not just the class):

| Subtype | Boots? | Action |
|---|---|---|
| non-critical invariant warning | yes, degraded | warn |
| service-local unusable subset | yes, degraded | disable affected rows/profiles |
| critical invariant failure (e.g. no bootstrap operator, no default routing) | **NO** | fail-closed + operator command |

**Deterministic "absorb"** (what cross-DB FK / service-local degradation means — the policy, not
every service's implementation): the row stays in the DB; it is **marked invalid/degraded**; S2
must **not** offer it as startable; UI shows it disabled / warns; **seed and snapshot are not
overwritten** because of it; the operator receives a concrete repair command.
**[v0.7]** This disposition is built and policy-driven; the *detector* that emits
`cross_db_fk_inconsistency` / `data_drift` is deferred to **BL-079** (§0.3) — in BL-054 these classes
are therefore never raised yet (no emitter).

- **Restore precedence (per DB, capability-gated):** scan the snapshot dir **newest-first** → first
  candidate that passes restore-time revalidation → else committed **seed** fallback *iff the DB's
  capability allows* → else **fail-closed + panic marker + operator command**. Never from an
  unvalidated working-tree artifact.
  **[v0.7] How AP-6 actually defines "validated":** not a sidecar manifest (concept deviation, noted)
  but **restore-time revalidation** — at restore the candidate must be readable, valid SQLite,
  `integrity_check` ok, **L0 role/owner match**, and **`schema_version == current code expectation`**
  (exact-version rule, Option A — §0.1). The pre-migration hook cannot fill the steady-state arm
  (temporal paradox); the manual `snapshot` producer (A3) does. Restore-then-migrate = deferred (B4).
- **[v0.7] Universal safety clause (every restore, no exception):** (1) preserve the live file first
  (`.pre-recover.<ts>`, or `.corrupt.<ts>` for corruption) — no overwrite without a successful
  preserve; (2) copy the source into a **temp** restore file; (3) revalidate the temp (clause above);
  (4) **atomically** replace the target; (5) **re-verify** the target post-replace; (6) only then
  record the outcome / reset the breaker.
- **[v0.7] Recovery capability matrix:** `registry` = snapshot-restore **+** seed fallback (owner
  callback → `import-baseline` core via the `SeedRestore` protocol; `persistence` never imports `EC`);
  `governance` = snapshot-restore **only**, no seed arm in v1 (awaits BL-062) → fail-closed if no valid
  snapshot. Orchestrator `recovery.py`: `plan_recovery` is pure (→ `--dry-run`), `execute_recovery_plan`
  runs the clause; the contracts live in the code, not duplicated here. **Only two classes drive a
  restore** — `missing_empty` and `file_header_corruption`; `schema_drift`→migrate, `non_authoritative`→
  fail-closed (restoring would overwrite the *wrong* DB).
- **Circuit breaker:** automatic actions bounded by max-N attempts/window (threshold = MK policy);
  per-DB counter in a **sidecar file** on a safe local path — **not** in the possibly-corrupt DB. On
  exhaustion → write a **Panic Marker** (diagnosis + recovery command) → `sys.exit(1)`. **Reset only
  via (a) a stabilization window** (e.g. N minutes error-free uptime after boot) **or (b) explicit
  CLI** (`restore --reset-breaker`) — **never on every boot** (a DB that boots then crashes 30 s
  later must not whip the counter in circles).

### Cross-cutting — WAL-safe snapshot primitive (`VACUUM INTO`)

- Consistent full-DB binary snapshots; **pre-migration hook** (gated on a non-empty plan) + rotating
  local snapshots. Lands **early** so every later destructive AP has a recovery point.
- **[v0.7]** Restore-eligibility is decided at **restore time by revalidation** (§4 restore
  precedence), **not** by a sidecar manifest — the manifest (§6) was not built (concept deviation).

---

## 5. (folded into §2 + §4)

---

## 6. Validation artifacts

### Validate-before-overwrite (seed) — concrete invariants

Temp-DB re-import proves *serialisability*, not *truth*. Gate (thresholds = MK policy / owner
manifest; validators = DB owners) before a baseline export replaces the last good seed:

1. `PRAGMA integrity_check` and `PRAGMA foreign_key_check` both `ok`.
2. **Schema version** matches code expectation.
3. **Required singletons** exist (bootstrap operator; default routing).
4. **Min-row-count guard:** critical tables must not shrink below a threshold (global MK default
   ~80%, **owner-overridable per table** — a session table may fall to 0, a client table may not).
   **An operator `--force` / `--override-invariants` flag** is mandatory on the CLI export path so
   *organic* shrinkage (legitimate gradual deletion) does not permanently block writing a new seed.
5. **Cross-DB references close** against the L0-authoritative governance DB.
6. **Owner-specific invariants** run (provided by the DB-owning module), each carrying a severity.
7. *(optional)* semantic diff vs last seed, flagging dangerous changes.

**[v0.7]** Split by problem class: checks **1, 2, 4 are structural** and **built**
(`seed_validation.py`; `--force` clears only the min-row guard, never the physical/structural
faults). Checks **3 (required singletons), 5 (cross-DB references), 6 (owner-invariants)** are
owner-semantic content checks → **BL-079** (§0.3); check 7 stays optional/deferred. This gate sits on
the **export** path (distinct from the restore path — why it is not folded into AP-6).

### Snapshot manifest (what makes a snapshot "validated")

**[v0.7] Not built — superseded by restore-time revalidation (§4).** AP-6 decides restore-eligibility
at restore time (readable · valid SQLite · `integrity_check` ok · L0 role/owner match · exact
schema-version), not via a sidecar file. The manifest design below is retained as original intent only.

Each snapshot gets a sidecar manifest: source DB path · `db_role` · schema version · code/schema
expectation · creation timestamp · checksum · validation status · validation report · policy
version/hash · migration-plan id (if pre-migration). No manifest / status ≠ `ok` → **not eligible
for restore**.

---

## 7. Alerting (v1 — deliberately dumb, no Epoptis scope creep)

CLI exit code · startup-failure response · health endpoint `degraded`/`fail` · log line with recovery
command · the **Panic Marker** file (doubles as the breaker's durable record). Network webhook
**deferred**. Richer integrity-event emission = future Epoptis contract, not here.

---

## 8. Resolved decisions (Triangle round 2)

1. **Where the rules live:** MK YAML owns severity/thresholds/vocabulary/safety; persistence owns
   mechanism; DB owners own factual classification **manifests** + invariant validators; persistence
   refuses export when manifest and policy disagree.
2. **Policy file:** `MK/policies/resilience_policy.yaml`, V1.4 header, read **directly by bootstrap**
   pre-M², with a **hardcoded fallback** in code.
3. **L0 identity:** `db_role` + `schema_owner` stamp **mandatory**; `db_instance_id` optional (no
   UUID lifecycle in v1).
4. **Column enforcement:** runtime export-gate **and** a full-suite schema↔policy sync pytest.
5. **Min-row threshold:** global MK default, **owner-overridable per table**, operator `--force`.
6. **Write-surface closure:** for BL-054 only an **import-guard test + seed-refresh contract**;
   store-privatisation only if locally small; any larger S2 write rebuild → **separate BL**.
7. **Circuit-breaker reset:** stabilization window **or** explicit CLI only.
8. **[v0.7] Recovery restore = exact-version (Option A, AP-6):** a snapshot is eligible only if
   `snapshot_version == expected_version`; pre-migration snapshots are not steady-state restore
   points (temporal paradox); restore-then-migrate deferred (B4); the steady-state arm is the manual
   snapshot producer (A3). See §0.1.
9. **[v0.7] Deferred-class boot disposition reads MK policy (A1):** the semantic recovery branch
   reads `BootDecision` (fail-closed / degraded / boot+repair-command) instead of hardcoding a boot
   result. See §0.2.
10. **[v0.7] Owner-semantic detectors split to BL-079** (depends BL-062): cross_db_fk, data_drift,
    required-singletons, owner-invariants are content-correctness validators, downstream of BL-062's
    client topology / identity contract. The structural export gate stays in BL-054. See §0.3.

---

## 9. Affected files (preliminary)

- **NEW** `Gepetto/MK/policies/resilience_policy.yaml` — MK-owned immunity policy (V1.4,
  MK-approval-gated). *The only new structural home.*
- `Gepetto/persistence/bootstrap.py` — L2 classification engine (reads MK policy),
  **hardcoded fallback policy**. Raw schema-state check unchanged. (L0 identity moved to a
  dedicated `identity.py`; see below.)
- **NEW** `Gepetto/persistence/identity.py` — L0 DB identity stamp + verify (`_sys_metadata`,
  role/owner, refuse-overwrite). Read by the persistence CLI `status` (verify), written by a new
  CLI `stamp` command + post-adopt. Boot-time identity gating wires in at AP-5 (no live startup
  caller of the persistence bootstrap exists yet).
- `Gepetto/persistence/cli.py` — `DbSpec` gains `db_role` + `schema_owner` for all managed DBs;
  new `stamp` command; `status` verifies identity; `adopt` stamps on success.
- **NEW** `Gepetto/persistence/resilience_policy.py` — typed loader + hardcoded fail-closed
  fallback returning `PolicyLoadResult` (source/faults); the fallback passes the same validation
  path as the file. Consumed now by the CLI `resilience-policy-check` (exit 0 = file loaded,
  3 = fallback engaged); boot-time consumption wires at AP-5. CLI gains that command.
- **NEW** `Gepetto/persistence/classification.py` — owner classification-manifest contract +
  parser + enforcement engine. Vocabulary stays in the MK policy (class names validated against
  `classification_vocabulary`); `db_role`+`schema_owner` verified against the L0 stamp; hard-aborts
  with structured `ClassificationFault` codes on unclassified table/column or unknown class.
  AP-1b = contract+engine+synthetic tests; real owner manifests + live-schema sync at AP-1c/AP-4.
- **NEW** `Gepetto/persistence/baseline.py` — manifest-validated, read-only baseline export
  (durable-curated tables, selected column classes → JSON dict; self-protecting via the
  enforcement engine). Consumed by the CLI `export-baseline`. Import (restore via the owning
  store) is AP-1d.
- **NEW** `Gepetto/EC/registry/classification_manifest.yaml` — EC's classification of
  registry.db (44 seedable-public / 6 seedable-local / 5 runtime-never-seed / 0 secret).
  `DbSpec` gains `manifest_path` + `baseline_path`; the generated git baseline lands at
  `EC/registry/seeds/registry_baseline.json`.
- `Gepetto/EC/registry/cli.py` — new `import-baseline` (AP-1d): pre-restore guards
  (envelope/format counter-check, live L0 identity, exact schema-version match) + fail-closed
  pre-backup, restore via the validated `tooling.import_instances` (clear_first).
  `last_updated`/`registered_at` synthesized (runtime-never-seed, absent from the baseline).
  Import lives **EC-side** (validated write); export stays in persistence (read-only).
- **NEW** `Gepetto/persistence/snapshot.py` (AP-3) — binary `VACUUM INTO` full-state snapshot,
  verified (`integrity_check`) + name-based retention (keep-last-N), fail-closed. Wired via a new
  optional `MigrationRunner(pre_migration_hook=...)`; the `migrate` CLI injects it so a
  pre-migration snapshot of an existing DB is taken **in-engine** before any migration
  (dry-run / fresh DB → none). Snapshots land in `<db>.parent/snapshots/` (gitignored binary,
  the full-state counterpart to the curated public seed).
- **NEW** `Gepetto/MK/governance/classification_manifest.yaml` (AP-4) — MK's classification of
  governance.db `clients` (14 seedable-public = permission matrix + config / 1 seedable-local =
  `workspace_root`, per-client machine path / 3 runtime-never-seed = `created_at`/`updated_at`/
  `updated_by` audit triple / 0 secret). governance `DbSpec` gains `manifest_path` +
  `baseline_path` (→ `MK/governance/seeds/governance_baseline.json`); reuses the AP-1c export path
  + `export-baseline --db governance`. Export-only (no governance import).
- `Gepetto/persistence/` — snapshot primitive + manifest, shared seed/restore framework, recovery
  orchestration, temp-DB validation, circuit-breaker sidecar. **Stays here; no relocation.**
- `Gepetto/EC/registry/seeds/` (new) + registry tooling — baseline export + EC classification
  manifest.
- `Gepetto/MK/governance/` — classification manifest of its own data + framework hookup (governance
  seed content deferred — AP-4).
- MigrationRunner — pre-migration snapshot hook.
- CLI — `seed-export` / `seed-import` / `restore` / `integrity-check` / `restore --reset-breaker`.
- Tests — schema↔policy sync pytest (full suite).
- `master.md` §3 — Golden Path: re-seed / restore an empty or corrupt DB.

---

## 10. Implementation order (APs)

**[v0.7] Status — v1.0 complete:** L0, AP-1a–d, AP-3, AP-4, AP-5, **AP-6** (recovery tree + `recover` CLI + breaker +
Panic Marker, **exact-version restore / Option A**) and the structural export gate are **green &
committed**; the A1 policy-disposition fix landed on top, then **B2 (preflight boot automat)**,
**A3 (manual snapshot producer)**, **A2 (write-surface guard)**, and **B3 (automatic snapshot producer)**.
**B4 (restore-then-migrate) deferred** (Triangle; §0). **AP-7 (close)** done: golden-path doc, live-smoke,
reconcile, merge. **Split to BL-079:** owner-semantic detectors (cross_db_fk, required-singletons, data_drift,
owner-invariants). Full map: §0.

- **AP-0** — branch.
- **L0** — DB identity stamp + canonical-location/role check.
- **AP-1a** — `resilience_policy.yaml` + policy loader + schema/test + **hardcoded fallback**.
- **AP-1b** — seed manifest contract + classification-enforcement skeleton + **schema↔policy sync
  pytest**.
- **AP-1c** — Registry JSON/Pydantic **baseline** export/import seed.
- **AP-1d** — validate-before-overwrite for the registry seed (incl. `--force`).
- **AP-2** — Registry write-surface: **import-guard test + seed-refresh contract only** (larger
  rebuild = separate BL).
- **AP-3** — WAL-safe snapshot primitive (`VACUUM INTO`) + manifest + pre-migration hook.
- **AP-4** — Governance **classification manifest + framework hookup only** — not a full governance
  seed (BL-062 will reshape that schema; MK-internal sequencing). Explicit BL-062 watchpoint.
- **AP-5** — Startup integrity classification (read-only, severity-graded, reads MK policy).
- **AP-6** — Recovery decision tree + deterministic absorb + circuit breaker + Panic Marker +
  restore CLI.
- **AP-7** — Docs / Golden Path / Testing checklist verification / backlog cleanup (BL-055 done).

**Phase-1 minimal safety net:** **L0 + AP-1a–d (registry baseline seed) + AP-3 (pre-migration
snapshot)**.

---

## 11. Risks

- **Meta-boot death:** a corrupt policy file crashing the bootstrap → hardcoded fallback floor.
- **Over-correction into structure:** ownership as code-relocation → persistence stays neutral, MK
  gains one policy file only.
- **Seed mirrors corruption** without validate-before-overwrite → non-optional gate.
- **Secret leak** if classification stays table-only or export-only → column manifest + hard
  export-abort + sync pytest.
- **Silent live-state loss** if reconstruct ignores snapshots → snapshot-first restore precedence.
- **Organic-shrinkage lockout** if the min-row guard has no override → `--force` + per-table override.
- **Crash-loop reset whipping** → reset only on stabilization window / explicit CLI.
- **Seed staleness** if direct-store writes bypass refresh → AP-2 guard + seed-refresh contract.
- **Double build** if a full governance seed precedes BL-062 → AP-4 is classification-only.
- **Scope creep:** AP-2 swelling into an S2 refactor → fenced to guard/contract; Epoptis alerting →
  deferred.

---

## 12. Review resolutions

**v0.1 → v0.2:** L0 added; git-baseline/snapshot split; table→table+column classification + hard
export-abort; cross-DB/data-drift → degraded+warn; governance seed deferred; circuit breaker
externalised + Panic Marker; alerting dumb; scope fenced to two DBs; no-sync confirmed.

**v0.2 → v0.3:** re-anchored to **MK (Beekeeper / immunity)**; two-tier → three-tier.

**v0.3 → v0.4:** de-complication — persistence is owned + neutral; **no mechanics move, no MK
subdir**; structural delta = one MK policy file.

**v0.4 → v0.5 (hardening, Triangle round 2):** added **hardcoded fallback policy** (meta-boot);
**schema↔policy sync pytest** (not export-only); cleaned seed wording to **validated baseline seed**;
fixed **missing/empty restore to snapshot-first**; added **snapshot manifest** + validated-snapshot
criteria; **data-drift severity gradient**; made **"absorb" deterministic**; **breaker reset** =
stabilization window / CLI only; **min-row override + `--force`**; L0 **role-stamp mandatory /
instance-id optional**; ownership sharpened to **owner manifests + MK approval**; **AP-1 split into
1a–1d**, AP-2 fenced; **Testing checklist restored (§13)**.

---

**v0.5 → v0.6 (BL-054 L0 IST):** identity scope widened to **all managed system DBs** (governance,
registry, access) per operator decision; seed/snapshot/recovery stay two for v1. The stamp drops
`schema_version` (no second version SSOT vs `_schema_version`). L0 identity lives in a dedicated
`persistence/identity.py` with the CLI `status`/`stamp`/`adopt` as live consumers — not in
`bootstrap.py`, which has no live startup caller; boot-time gating deferred to AP-5.

**v0.6 → v0.7 (implementation reconciliation):** added **§0 Implementation Status** as the
authoritative current-state summary, and recorded the three locked decisions — **Option A
exact-version restore** + temporal paradox (§0.1 / §4 / §8.8), **A1 policy-driven boot disposition**
(§0.2 / §8.9), and the **owner-semantic detector split to BL-079** (§0.3 / §6 / §8.10 / §13) — with the
affected §4/§6/§13 spots flagged **[v0.7]**. No design reversal; only reconciliation with what was
built and the BL-079 carve-out. Full §1–§13 prose rewrite stays AP-7. **Folded in the AP-6 concept**
(→ §4: capability matrix, universal safety clause, restore-time revalidation replacing the unbuilt
sidecar manifest of §6) and **moved the snapshot-trigger open points to the Handoff**; the AP-6 and
Open-Topic chat-artifacts are thereby dissolved (not docked).

**v0.7 → v1.0 (AP-7 close):** B2 (preflight automat), A3 (manual snapshot), A2 (write-surface guard),
and B3 (automatic curation-triggered snapshot producer + per-tag retention + coalesce) landed green.
**B4 deferred** (Triangle, no backlog item) — B3 healed the root cause, and an auto restore-then-migrate
of `governance.db` risks an unnoticed MK-decision rollback (§0). `access.db` confirmed identity-only by
design (transient runtime state, §0). The **[v0.7]** inline flags are now the reconciled as-built record
(design intent above, as-built beside it — rationale history kept, not overwritten); the planned full
prose rewrite was deliberately *not* done, as the flags already reconcile §1–§13 with §0. Added a `Golden Path:
Database Resilience` runbook to master.md §3; deleted the disposable B3-Triangle relay artifact;
archived this concept + the BL-054 handoffs to `workspace/Finished/`; folded the frozen
snapshot-trigger principle into §0.

## 13. Testing checklist

Each AP: full suite green (commit gate). Recovery smoke matrix:

- delete a DB file → restore (snapshot-first, seed fallback) → verify.
- corrupt header → fail-closed, **corrupt file preserved**, last good seed/snapshot untouched.
- corrupt a durable row → classified, not blindly overwritten.
- schema-version mismatch → migration path, not seed.
- orphan cross-DB `client_id` → deterministic absorb (row marked invalid, S2 hides, no overwrite,
  repair command emitted). **[v0.7] detector → BL-079; the disposition path is testable in BL-054.**
- critical data-drift (no bootstrap operator) → fail-closed; non-critical → degraded+warn.
  **[v0.7] detector + `data_drift` semantics → BL-079.**
- wrong DB role stamp in a path → **L0 identity error**, not corruption.
- unclassified new column → export hard-abort **and** schema↔policy sync pytest fails.
- secret column misclassified as seedable → export refuses.
- latest validated snapshot restored **before** seed; missing/invalid manifest → not eligible.
- repeated failure → breaker stops after N → Panic Marker written; reset only via stabilization
  window / explicit CLI.
- validate-before-overwrite: a corrupt live DB does **not** overwrite the committed seed.
- min-row guard blocks a shrunk export, then `--force` overrides.
- **[B3]** a curated write (registry `add` / governance `set_approval`) mints an `auto`-tagged
  snapshot; a burst yields one (leading-skip coalesce); the `auto` floor never evicts a `manual` /
  `pre_migration` point (per-tag retention).
- **[B3]** a snapshot is refused for a damaged / drifted / wrong-identity DB (frozen principle); a
  snapshot failure logs and never fails the curation write (best-effort).
- **corrupt `resilience_policy.yaml` → hardcoded fallback engages** (meta-boot), policy-load failure
  surfaced.