# Persistence Framework — Fact Sheet

**Component:** `os_organism.persistence`
**Purpose:** Owns the lifecycle of the system databases (registry, governance, access, assessment): state admission, schema migration, snapshots, recovery and restore, lane provisioning, and the release-time store generations. Knowledge databases are out of scope; config keys and path resolution belong to `os_organism/config/FACT_SHEET.md`.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `cd92d8b776bd982b71314177501134c979fce5f9`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

### CLI

```powershell
<interpreter> -m os_organism.persistence <command> [options]
```

`<interpreter>`: a lane's `<LaneRoot>\.venv\Scripts\python.exe`; production: the release's own interpreter (production operator shell, `tools/release/README.md`, *Golden Path entries*).

| Command | Purpose / contract |
|---------|---------|
| `status [--db <n>]` | Per-DB schema version vs. expected. Exit 0 iff every listed DB is OK (`assessment` included; `unstamped` counts as OK). A marked store never gets `migrate up` as its `recovery:` line (*Bootstrap Check*). |
| `migrate up --db <n> [--target N] [--dry-run]` | Unmarked store: apply pending migrations; a real apply with pending work takes a verified `pre_migration` snapshot first (failure aborts). Prints `<db>: applied NNN, …` / `would apply …` / `no pending migrations`. **Marked store:** never opened live, never migrated — version from a byte copy (`pending_from_copy`); no pending work → exit 0; pending → stderr `migrate up \| REFUSED \| RELEASE_MIGRATION_REQUIRED \| <path> pending migrations NNN, … (vA -> vB); pending migrations of a productive store run only inside a release: os.cmd release <tag> (tools/release/README.md, release: the host entry)`, exit 1; absent → `REFUSED \| STORE_MISSING`, exit 1. Store newer than the code: `<db> \| REFUSED \| CODE_TOO_OLD \| schema version N exceeds this code's highest migration M; run a release that carries it`, exit 1. |
| `adopt --db <n> --as-version N` | One-shot adoption of a pre-existing DB with fingerprint verification; stamps identity (`created_from=adopt`). A missing store is refused (exit 1); productive advice is `recover --db <n>` (no arm: `restore --db <n> --snapshot <path>`). |
| `seed --db <n> [--force]` | Ordered seed files; refuses a non-empty target unless `--force`. |
| `stamp [--db <n>]` | `_sys_metadata` identity stamp (role + owner); default every boot-gated DB. Idempotent; refuses to overwrite a differing stamp. Exit 0 all stamped, else 1. |
| `snapshot --db <n>` | Restore-eligible snapshot beside the DB: `<db>: snapshot -> <path> (v<n>, restore-eligible)`. Refuses (exit 1) unless the DB classifies OK. |
| `export-baseline --db <n> [--force-min-row-shrink]` | Manifest-validated curated export through the structural + semantic gate into the tracked baseline. **Dev checkout only** (`NOT_DEV_CHECKOUT`). The flag bypasses only the row-shrink threshold. |
| `recover --db <n> [--dry-run] [--reset-breaker]` | Snapshot-first recovery with the role's arms (*Qualified recovery*). `--dry-run` prints `<db> \| DRY-RUN \| action=<a> \| boots=<bool>`, `reason:` and `recovery:`, mutates nothing, exit 0. `--reset-breaker` clears the circuit breaker first (after the root cause is fixed). Productive store: `RECOVERY_UNDER_RELEASE_LOCK` while `<ProdRoot>\release.lock` exists (dry run included, before anything is read). Exit 0 iff bootable afterwards. |
| `restore --db <n> --snapshot <path> [--allow-downgrade] [--dry-run] [--actor A]` | Operator rollback (*Restore — operator rollback*). Exit 0 success / dry run passed, 1 refused or failed. Productive store: `RECOVERY_UNDER_RELEASE_LOCK` while a release holds the lock. |
| `preflight [--dry-run] [--release]` | Boot gate over every boot-gated DB (`assessment` observed only); no `--db`. Release manifest first (INVALID → exit 1, before any DB); then the resilience policy — on fallback a live run exits 3 touching no DB, `--dry-run` warns and plans with it. `--dry-run` exits 0 iff every boot-gated DB would boot. Never resets the breaker. `--release`: a `restore_snapshot`/`restore_seed` plan is never executed — stderr `<db> \| REFUSED \| action=<a> \| …` plus `recovery: python -m os_organism.persistence recover --db <db>`, exit 1, nothing written. |
| `release-identity` | `release.json` beside the executing code: `release \| OK \| tag=… \| commit=… \| rehearsal=<bool> \| root=… \| production=<bool>` (exit 0; `production` = `is_production_root()`); DEV line on a checkout (exit 0); INVALID on stderr (exit 1). Touches no DB. The boot reads it before START/RESTART takes the lock (`EC/bootstrap` `probes.check_release_identity`, prefix `release \| OK \|`) and for the pane label (`PROD` / `REHEARSAL` / `DEV <root folder>`). |
| `release-preview --outgoing-root <dir> [--instance-dir <dir>]` | Candidate's store-free preview before STOP. Exit 0 / 1 BLOCK / 3 refused. |
| `release-rehearse --receipt <file> --outgoing-root <dir> --scratch-dir <dir> [--instance-dir <dir>]` | Candidate's final rehearsal over the receipt's snapshots. Exit 0 / 1 BLOCK / 3 refused. |
| `release-receipt-check --receipt <file> --rehearsal-result <file>` | Proof that the receipt carries the rehearsal's records and approvals unchanged. Exit 0 / 1 mismatch / 3 refused. |
| `release-build --release-lock <token>` | The one productive migration, before SWITCH (*Release build*). Exit 0 `COMPLETE`; 1 refused or failed; 2 usage. |
| `lane-provision --machine-config <absolute-dir> [--dry-run] [--reset-state]` | Build or resume the executing lane's four stores (*Lane provision*); `--reset-state` replaces Registry and Governance (*Lane state reset*). Exit 0 COMPLETE or refusal-free dry run, 1 refusal or failed step, 2 usage. |
| `resilience-policy-check [--policy-path PATH]` | Validate the MK resilience policy. Exit 0 valid, 3 fallback. |

Exit codes: `0` success, `1` operational failure or productive-state refusal, `2` usage, `3` resilience-policy fallback (`preflight` live, `resilience-policy-check`) or a refused release command.

**Productive-state guard (`cli.admission_refusal`).** One check in `main()` after parsing, before any handler: `state_root.admit_state_path` over every store path the command may open (`cli.touched_store_paths`: the `--db` spec, or every registered DB for `status`, `stamp`, `preflight`, `lane-provision`; the registry when governance is in scope; the `restore --snapshot` file). Refusal: stderr `<command> | REFUSED | <code> | <path> <detail>`, exit 1, no handler runs (not even preflight's manifest check). Nothing is cached; an unmarked path outside the active release's configured state root is development state.

| Code | When |
|---|---|
| `NOT_PRODUCTION_ROOT` | invalid marker (still marks); executing code not the active production release; a marked root that is not this release's configured state root |
| `GENERATION_FROZEN` / `GENERATION_INCOMPLETE` / `FOREIGN_GENERATION` | *Store generations* |
| `UNMARKED_PRODUCTION_ROOT` | an unmarked path inside the active release's own configured state root while `productive_root_problem()` names a problem; a failure while judging refuses |
| `STORE_MISSING` | an admitted store a handler finds absent; a marked store is created only by a qualified recovery's replacement path, `migrate up` creates only unmarked stores |

| Commands | Guard |
|---|---|
| `status`, `migrate up`, `adopt`, `seed`, `stamp`, `export-baseline`, `recover`, `preflight`, `snapshot`, `restore` (each incl. `--dry-run`), `lane-provision` | guarded: no read path is write-free (`connect_read` folds WAL, creates a missing unmarked file; *Connection Helpers*) |
| `release-identity`, `resilience-policy-check`, `release-preview`, `release-rehearse`, `release-receipt-check` | not guarded: no live store opened (`cli.WRITE_FREE_COMMANDS`) |
| `release-build` | admitted only by its own build context (`generation_build`) |

Library calls meet the same admission at every framework open (`_db._open`). `MigrationRunner.migrate_up` on a marked path reads pending work from a byte copy and applies nothing without a `MigrationAuthority`: only `release-build` migrates a productive store.

### Library

| Module | Key symbols |
|------|---------|
| `__main__.py`, `cli.py` | `python -m os_organism.persistence` → `cli.main()`; handlers, guard, `build_steps()`; no library surface (production code never imports the CLI: `tests/test_db_registry_guard.py`) |
| `db_registry.py` | `DbSpec`, `DEFAULT_DB_REGISTRY`, `expected_version()`, `db_file_name()`, `make_auto_snapshot_hook()` |
| `state_root.py` | resolvers, `release_identity()`, `tree_layout()`, `is_production_root()`, `production_identity()`, `dev_checkout_refusal()`, `own_release()` / `OwnRelease` / `release_label()`, `productive_marker()`, `productive_root_problem()`, `admit_state_path()` (`MarkedStateRefused`, `GenerationRefused`, `UnmarkedProductionRoot`, `MarkedStoreMissing`), `generation_id()`, productive wording (`PRODUCTIVE_RELEASE_INSTRUCTION`, `productive_missing_hint`, `productive_missing_command`) |
| `release_manifest.py` | `manifest_problem()` (v1/v2), `manifest_layout()`, `LAYOUTS`, `V1_LAYOUT`; stdlib only (Assessment provenance and Epoptis keep identical local copies) |
| `_db.py` | `connect_read` / `connect_write` / `connect_provision`, SQLite floor, `checkpoint_wal`, `remove_wal_sidecars`, `applied_schema_version` |
| `runner.py` | `MigrationRunner` (`authority=`), `select_versions`, `_validate_sql` |
| `bootstrap.py`, `adopt.py`, `seed.py`, `identity.py` | `check()`/`BootstrapState`, `MIGRATE_UP_STATES`, `productive_recovery_command()`; `adopt()`; `apply_seeds()`; `stamp_identity()`, `verify_identity()`, `read_identity_origin()` |
| `startup_integrity.py`, `resilience_policy.py` | `classify()` (`IntegrityCategory`, `SemanticBinder`, `NOT_DIAGNOSED`); `load_resilience_policy()` |
| `recovery.py` | `plan_recovery`, `execute_recovery_plan`, `qualify_restore_source`, `refuse_under_release_lock`, `restore_from_snapshot` (`RestoreReport`, `RestoreRefused`), `held_by_a_process` |
| `snapshot.py`, `snapshot_producer.py` | `snapshot_database()` (`VACUUM INTO`, verified, per-tag retention 10, suffix `.snapshot.db`); `produce_validated_snapshot()`, `produce_auto_snapshot()` (never raises) |
| `classification.py`, `baseline.py`, `seed_validation.py` | classification manifest; `export_baseline()`, `project_curated()`; export gate `validate_export()` |
| `store_generation.py`, `generation_build.py` | generation/freeze formats and checks (stdlib only); `open_build_context()`, `build_generation()`, `BuildFailed` |
| `store_compare.py`, `migration_rehearsal.py`, `migration_admission.py` | `compare_stores()`; `rehearse_release()`, `rehearse_store()`, `load_declarations()`, `record_digest()`; `pending_from_copy()`, `authorize_build_migration()`, `authorize_qualified_recovery()`, `approval_entry()` |
| `reference_intake.py` | `diff_reference()`, `diff_authz()`, `judge_store()`, input readers, owner ADDs, `run_reference_adds()`, `prove_conflict()`, `PRODUCTION_TOOLINGS` / `REHEARSAL_TOOLINGS` |
| `lane_reference.py`, `lane_provision.py`, `lane_reset.py` | `load_lane_reference()`; `plan_lane_state()`, `apply_lane_state()`; `plan_lane_reset()`, `reset_lane_state()` |

### Lane provision

`<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence lane-provision --machine-config <absolute-dir> [--dry-run]` (only other option `--reset-state`; no `--force`). The lane is the executing code root (`state_root.release_manifest_path().parent`); nothing selects another. Handler: `load_lane_reference(lane, <machine-config>, lane)` → `plan_lane_state` → (`--dry-run`: print, stop) → `apply_lane_state`; the productive-state guard runs first.

| Stage | Behaviour | Refusals |
|---|---|---|
| Reference (`lane_reference.load_lane_reference`) | in memory, no store opened: tracked roster (governance/registry baselines, `MK/governance/authz_manifest.json`) + machine input in `<machine-config>` (`client_topology.local.json`, `registry_placement.local.json`: six seedable-local keys per profile); per-entry rules public (`compose_topology_client`, `check_placement_entry`, `compose_registry_row`, `check_row_generatable`) | `LaneReferenceRefused(code, subject, detail)`, first stops; codes `lane_reference.LaneRefusal` (source readiness, lane-root mismatch, topology target outside the lane, machine-config relative/missing/inside the lane/in a Git worktree/in a production root/under a state root, malformed or mismatching topology and placement, authz conflicts, invalid Registry rows) |
| Plan (`lane_provision.plan_lane_state`) | writes nothing: byte copies of each store + sidecars into a scratch dir outside the lane (`held_by_a_process` first), `startup_integrity.classify` on the copies; class `EMPTY` (all four absent/schemaless: every step), `PARTIAL` (registry without rows and every store this command's own unfinished build: remaining steps), `COMPLETE` (registry rows, all stores current and stamped, semantic family and every row pass: none) | `LaneStateRefused`, codes `LaneStateRefusal`: `STATE_ROOT_OUTSIDE_LANE`, `STATE_ROOT_PRODUCTIVE`, `SCRATCH_INSIDE_LANE`, `STORE_HELD`, `STORE_NEEDS_MIGRATION`, `STORE_NEWER_THAN_CODE`, `STORE_DAMAGED`, `STORE_FOREIGN_IDENTITY`, `TOPOLOGY_FILE_MISMATCH`, `REGISTRY_NOT_COMPLETE`, `STATE_UNCLASSIFIED` |
| Apply (`lane_provision.apply_lane_state`) | re-plan (`PLAN_CHANGED`); topology round-trip check before any DB change (`TOPOLOGY_ROUNDTRIP_MISMATCH`); held check again; steps through the owners' writers in order `migrate` → `governance_seed` → `stamp` (`created_from="lane-provision"`) → `topology_file` (atomic, read back) → `apply_topology` (`reset_grants=True`) → `registry_import` (`clear_first=True`, `reconcile_hook=None`); re-plan must be COMPLETE | `LaneApplyRefused`: `PLAN_CHANGED`, `TOPOLOGY_ROUNDTRIP_MISMATCH`, `STEP_FAILED` (`step=`), `NOT_COMPLETE_AFTER_APPLY` |

Apply never rewrites an existing topology file (equal → no step; different → `TOPOLOGY_FILE_MISMATCH`). Resume rule: no rollback, no cleanup; every step boundary plans PARTIAL, so the next run does only the remaining steps. With `OS_ORGANISM_INSTANCE_DIR` unset the topology target is `<LaneRoot>\os_organism\MK\governance\config\client_topology.local.json`. Limits: Assessment is judged with persistence checks only; the held probe is side-effect free on Windows only (POSIX: `BEGIN EXCLUSIVE`, whose close can fold WAL).

```
lane-provision | PLAN | <EMPTY|PARTIAL|COMPLETE> | lane=<LaneRoot>
lane-provision | STEP | <kind> | <target>, <target>        (one per due step, in order)
lane-provision | DRY-RUN | nothing written                 (--dry-run only)
lane-provision | APPLIED | <built|resumed|noop> | COMPLETE
lane-provision | REFUSED | <code>[ | step=<kind>] | <subject> | <detail>     (stderr)
```

It never touches production or another lane: the reference refuses another lane root and a machine-config directory inside the lane, in a Git worktree or under a production root; the plan refuses a state root outside the lane or under a productive marker, before anything is written.

### Lane state reset

`<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence lane-provision --machine-config <absolute-dir> --reset-state [--dry-run]` replaces **Registry and Governance** of the executing lane and rebuilds them through `apply_lane_state`. Access, Assessment and logs are only read; the topology file is rewritten only here. No `--force`, no rollback; persistence verifies no service stop — **stop the lane first** (`<LaneRoot>\bin\os.cmd stop`). `plan_lane_reset` is the write-free preview (replaced/kept stores, dropped client/profile IDs, rebuild steps, confirmation `RESET <lane root folder name>`).

`reset_lane_state(plan, reference, *, confirmation)`:

1. Re-plan; a lane that differs from the preview is `RESET_STATE_CHANGED`.
2. `confirmation` must equal `plan.confirmation` exactly (case-sensitive, one stdin line; no input = `""`), else `RESET_NOT_CONFIRMED`. **Nothing is changed up to here.**
3. `pre_reset` snapshots, Registry then Governance (`snapshot_producer.produce_validated_snapshot`).
4. Topology file moved aside as `<name>.pre-reset.<UTC %Y%m%dT%H%M%SZ>` (`os.rename`, never overwrites).
5. Registry, then Governance: the store file is removed first — **the removal is the exclusivity gate** (Windows refuses it while a connection holds the file) — then `-wal`/`-shm`; a sidecar left behind refuses.
6. `plan_lane_state` must be PARTIAL with exactly `lane_reset.RESET_REBUILD_STEPS`; then `apply_lane_state`.
7. `post_reset` snapshots, Registry then Governance, each of which must be recovery's first candidate.

**Recovery order.** Recovery restores the lexicographically last valid snapshot name (`<stem>.<UTC second>.v<n>.<tag>.snapshot.db`); inside one second `pre_reset` sorts after `post_reset`. A `post_reset` snapshot that is not the first candidate is deleted and taken again after 0.5 s (at most 12 attempts, else `RESET_RECOVERY_ORDER`). The `pre_reset` snapshots stay.

**Retention.** Newest 10 `pre_reset` and 10 `post_reset` snapshots per store and, after a successful reset, the newest 10 `.pre-reset.<ts>` topology files (`TOPOLOGY_ASIDE_KEEP`); an older one that cannot be removed leaves the reset COMPLETE, logs a warning and is named in `prune_failed`.

| Code (`lane_reset.LaneResetRefusal`) | When | Changed so far |
|---|---|---|
| `RESET_DROPS_CLIENT` / `RESET_DROPS_PROFILE` | a current client (inactive included) / profile ID is not in the lane reference | nothing |
| `RESET_REBUILD_NOT_OWN` | a kept store is not this command's own build; the text points to *Lane state rebuild* | nothing |
| `RESET_STORE_UNSTAMPED` / `RESET_STORE_LEFTOVER` | a replaced store has no stamp / a `-journal` or orphan sidecar | nothing |
| `STORE_HELD` (`LaneStateRefused`), `RESET_NOT_CONFIRMED` | held at preview or re-plan / wrong confirmation | nothing |
| `RESET_STATE_CHANGED` | the lane differs from the preview, or after removal does not plan the rebuild | nothing / restore points |
| `RESET_SNAPSHOT_FAILED`, `RESET_STEP_FAILED` | no verified snapshot; topology move, sidecar removal or apply failed | restore points |
| `RESET_STORE_HELD` | a store's removal failed because the file is held | restore points; Registry possibly removed |
| `RESET_RECOVERY_ORDER` | a `post_reset` snapshot never became recovery's first candidate | the rebuilt lane is COMPLETE |

```
lane-provision | RESET-PLAN | lane=<LaneRoot>
lane-provision | REPLACE | registry|governance | <path> | present|absent
lane-provision | REPLACE | topology | <path> | moved aside as .pre-reset.<UTC time>|absent
lane-provision | KEEP | access, assessment
lane-provision | DROPPED | clients|profiles | <ids>|none
lane-provision | STEP | <kind> | <targets>
lane-provision | NOTE | stop this lane first (os stop)
lane-provision | DRY-RUN | nothing written                 (--dry-run: stop here, exit 0)
lane-provision | CONFIRM | type 'RESET <lane folder>' to replace Registry and Governance:
lane-provision | SNAPSHOT | pre_reset|post_reset | <path>
lane-provision | MOVED | topology | <aside path>
lane-provision | APPLIED | reset | COMPLETE
lane-provision | REFUSED | <code> | <subject> | <detail>     (stderr)
lane-provision | RESTORE-POINT | <path>                    (stderr; one per pre_reset snapshot / moved topology file)
```

Exit `0` COMPLETE or refusal-free dry run; `1` any refusal (a preview refusal prints after the preview, also with `--dry-run`); `2` usage.

**After a stop.** Every stop leaves a state a repeated `--reset-state` proceeds from, or a named refusal with the restore points intact; after a removal a plain `lane-provision` resumes the rebuild (PARTIAL). **Restore path** (attended): `<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence restore --db registry|governance --snapshot <pre_reset path>` (works on an absent live store whose store directory exists; `restore` never creates the directory), and copy the `.pre-reset.<ts>` topology file back over the live name.

### Lane state rebuild

For a lane the command refuses — `RESET_REBUILD_NOT_OWN` (a kept Access or Assessment store is not this command's own build) or a `lane-provision` refusal such as `REGISTRY_NOT_COMPLETE`. A lane that passes every check is `COMPLETE` and needs nothing. A refusal is not a permission to delete: look at its cause first; the rebuild is the operator's decision.

`--reset-state` replaces Registry and Governance only; `lane-provision` builds only from `EMPTY` or resumes `PARTIAL` and never replaces or removes a store. A rebuild therefore starts from a lane without its four stores:

1. **Stop the lane** (`<LaneRoot>\bin\os.cmd stop`) and check that nothing runs from it (`<LaneRoot>\bin\os.cmd status`, and no process whose executable or command line lies under the lane root). The planner refuses a held store file or sidecar (`STORE_HELD`) but does not see a process that holds no store.
2. **Decide what is worth keeping.** The rebuild discards the lane's rows; the backup below keeps them.
3. **Back up, a manual step** (no command moves or deletes a store). Move the four store directories `<LaneRoot>\os_organism\var\data\<role>\` (registry, governance, access, assessment; each holds the DB, its sidecars and `snapshots\`) to a backup folder outside the lane. Copy the topology file (`<LaneRoot>\os_organism\MK\governance\config\client_topology.local.json`, or the instance dir's when `OS_ORGANISM_INSTANCE_DIR` is set) into the same folder and verify the copy (same SHA-256).
4. **Dry run:** `<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence lane-provision --machine-config <absolute-dir> --dry-run` must print `PLAN | EMPTY` and the steps (migrate, governance seed, stamp, topology file, apply topology, registry import). An existing topology file equal to the lane reference is kept (no topology-file step); a differing one refuses `TOPOLOGY_FILE_MISMATCH` — remove it only after its copy is verified, then repeat the dry run. Any other class or `REFUSED` line: stop.
5. **Build, repeat, start, stop.** The same command without `--dry-run` prints `APPLIED | built | COMPLETE`, exit 0; running it again must print `APPLIED | noop | COMPLETE`. Then `<LaneRoot>\bin\os.cmd start` and `stop`. A failed step leaves `PARTIAL`; the same command resumes it.
6. **Backup and back-out.** The backup is deleted only on the operator's explicit decision. To back out: stop the lane, set the new store directories and topology file aside, move the backed-up ones back.

Preconditions are those of *Lane provision*: the lane is the executing code root; the machine-config directory is absolute and outside the lane, a Git worktree and a production root; the topology target and the state root lie inside the lane, under no productive marker.

### Release migration

A productive store is migrated **only by a release, in the candidate's own store generation, before the cut-over**. Nothing else migrates it: `migrate up` refuses pending work (`RELEASE_MIGRATION_REQUIRED`), `MigrationRunner` applies nothing on a marked path without a `MigrationAuthority`, `preflight` and the boot never migrate (an outdated productive store plans MIGRATE with `state_root.PRODUCTIVE_RELEASE_INSTRUCTION`), and after SWITCH no store is migrated. Flow: `tools/release/release-flow.ps1` (operator procedure: `tools/release/README.md`, *release: the host entry*); the store-related legs in order:

| # | Leg (runs on) | What happens to stores | Ends the release when |
|---|---|---|---|
| 1 | capability check | the candidate must carry `tools\release\store-generations.v1` | not capable: refused before anything is stopped |
| 2 | `release-preview` (candidate, before the confirmation) | none; trees and instance files read as files | BLOCK or refused: nothing is stopped |
| 3 | `snapshot --db <n>` per store (outgoing release, after STOP and the quiet check) | one restore-eligible snapshot per store, integrity-verified, recorded in the receipt's `snapshots[]` (phase SNAPSHOTTED) | a snapshot fails |
| 4 | freeze | the outgoing generation (`<release id>` or `base`) gets `<ProdRoot>\release-ops\generation-frozen\<id>.json`; its files are held read-only until the cut-over call | — |
| 5 | `release-rehearse` (candidate) | migrations and reference ADDs on scratch copies of the receipt's snapshots; one y/n question per required approval; records and accepted approvals written to the receipt by the flow (phase REHEARSED) | exit 3 or BLOCK: FAILED_AFTER_STOP; a declined approval: CANCELLED; nothing switched |
| 6 | `release-receipt-check` (candidate) | none | a mismatch or refusal: FAILED_AFTER_STOP |
| 7 | `release-build --release-lock <token>` (candidate, direct child of the flow's pwsh; phase BUILDING) | a stale generation of this id is removed first; then the eight build steps into `<state root>\generations\<tag>` with **one `authorize_build_migration` for all roles** (*Release build*) | a refusal or failed step: target stays BUILDING (no active release opens it), FAILED_AFTER_STOP, nothing switched |
| 8 | proof (flow, candidate's `store_generation`) | build integrity + validity of the new generation (phase BUILT); the outgoing generation still equals its freeze record | any finding: FAILED_AFTER_STOP |
| 9 | cut-over (`activate.ps1`) | none; the new release opens only its own generation | — |

- The outgoing generation is never written by a release; the way back is a switch-back to the outgoing release on its untouched generation (`tools/release/README.md`, *The way back*); no store restore is part of it.
- Admission binds the build to the rehearsal (lock, receipt, record, snapshot equivalence; *Migration admission*); a store that changed since its snapshot refuses all roles (`LIVE_SNAPSHOT_DIFFERENT`).
- Every new migration needs its owner declaration in `<migrations_dir>/rehearsal_declarations.py`; the preview blocks one without (`MIGRATION_UNDECLARED`).
- A missing productive store is not a migration case: `recover --db <n>` (roles with an arm) or `restore --db <n> --snapshot <path>` (*Qualified recovery*).

### Store generations (`store_generation`, `state_root`)

A capable release keeps the four generation roles (`registry`, `governance`, `access`, `assessment`) of a marked state root in its own store generation; `log`, `epoptis`, `dist`, `deploy-locks`, the deployment binding file and the marker stay shared at the state root. A tree is **capable** iff `tools\release\store-generations.v1` exists in it (`tree_is_capable`; content not read).

| Path | Content | Written by |
|---|---|---|
| `<state root>\generations\<release id>\` | one generation; `<release id>` = the release's directory name under `releases\` (never `base`) | `release-build` |
| `…\<release id>\generation.json` | generation record v1 (`kind` `gepetto.store-generation`, `state` `BUILDING` → `COMPLETE`, `files` with size + sha256 at COMPLETE) | `release-build`, atomically |
| `…\<release id>\<role>\` | `<role>.db`, `snapshots\`; `registry\backups\`; `access\pending_payloads\` | `release-build`, then the owning release |
| `<state root>\<role>\` (base layout) | stores of pre-generation releases (base-store file set: `is_base_store`) | those releases |
| `<ProdRoot>\release-ops\generation-frozen\<release id \| base>.json` | freeze record v1 (`kind` `gepetto.generation-freeze`; written `complete: false` first — presence already freezes; a receipt binds it by sha256) | the release flow (`tools/release/release-common.ps1`) |

Exact record fields, membership and file sets: `store_generation.py`. A build copies only each `<role>.db` and `access\pending_payloads\`; snapshots and registry backups start empty.

**Process binding.** A process runs from its physical release tree (`state_root` fixes the code root at import); `bin\os.cmd` / `bin\os-mcp.cmd` resolve their own location, so a start through `<ProdRoot>\current\bin\…` runs the physical release (failed resolution exits 2). `generation_id()` = the release root's directory name iff the code has a valid non-rehearsal manifest, a capable tree and a productive marker (valid or not) at or above the state root; otherwise `None` and the base layout is used. Not production-gated, not cached.

**Admission** (`admit_state_path`, re-read on every call). After the marker, production and configured-root checks, code with a generation id is held to its own generation (`GenerationRefused`, never `NOT_PRODUCTION_ROOT`):

| Code | The active capable release opens |
|---|---|
| `GENERATION_FROZEN` | a path in its own generation while `generation-frozen\<its id>.json` exists (presence decides; checked first) |
| `GENERATION_INCOMPLETE` | a path in its own generation that fails validity: no record, BUILDING, another commit, a store file missing |
| `FOREIGN_GENERATION` | a path in another generation or the `generations` directory itself; a base-store path of a generation role; a path not placeable below the state root |

Other paths (shared roles, operator files, the state root itself) are admitted. **Build admission** (`state_root._admit_build`): code that is not the active release is admitted to a marked path only when all hold, in order: a `generation_build.BuildContext` is open in the process and its `recheck()` passes; the marked root (the marker's directory, resolved) equals the configured state root (resolved, case-insensitive); the path lies inside the context's target in **both** its absolute and its resolved spelling; the target's freeze record is absent; `generation.json` is BUILDING with this release's id and commit. Else `NOT_PRODUCTION_ROOT` with `; build admission: …` naming the failed check (an unresolvable state root or path refuses).

| Check (`store_generation`) | What | Run by |
|---|---|---|
| Validity (`validity_problem`) | record v1, id = directory = expected, `commit` = that tree's manifest, COMPLETE, all four `<role>.db` | admission of the active release; build precondition 4; the flow after the build |
| Build integrity (`build_integrity_problem`) | exactly the listed files, sizes and sha256 | the flow after the build |
| Frozen integrity (`frozen_integrity_problem`) | the source equals its freeze record | `release-build` steps 1 and 7 |
| Conformity | each target store classifies OK under the resilience policy | `release-build` step 5 |

Validity and integrity read bytes only (no SQLite open); an unlisted `-shm` or empty `-wal` is tolerated, any other unlisted file or a reparse point is a finding.

**Limits:** there is no installer — build precondition 4 needs `current` to name an outgoing release, so a production root without `current` gets no first generation (`BUILD_SOURCE_INVALID`). A capable release active on a marked root without its own valid generation is refused `GENERATION_INCOMPLETE` on every generation-role store; it never falls back to the base layout.

### Release build (`cli release-build`)

`<candidate>\.venv\Scripts\python.exe -m <package>.persistence release-build --release-lock <token>` builds the executing candidate's own generation before SWITCH as a **direct child of the release flow's pwsh** (the lock's `pid` must be this process's parent); its only admission is its build context, one per process. `is_production_root()` stays false for the candidate throughout.

| # | Precondition (`generation_build.open_build_context`, before any write) | Code |
|---|---|---|
| 1 | valid non-rehearsal manifest; tree at `<ProdRoot>\releases\<id>`; capable; no `.git` at or above; resolvable state root outside it; not the active release | `BUILD_IDENTITY_INVALID` |
| — | no build context already open in the process | `BUILD_CONTEXT_OPEN` |
| 2 | non-empty token; `<ProdRoot>\release.lock` with closed key set, `op` release, candidate's tag, the token, `pid` = parent, `attempt_id` a receipt name | `RELEASE_LOCK_NOT_HELD` |
| 3 | receipt `<ProdRoot>\release-ops\<attempt_id>.json` version 1, phase BUILDING, `snapshots`, `rehearsals`, a `generation` block (`outgoing`, `freeze_sha256`); the outgoing freeze record v1, complete, sha256 = `freeze_sha256` | `RELEASE_RECEIPT_INVALID` / `GENERATION_FREEZE_INVALID` |
| 4 | `<ProdRoot>\current` resolves to the receipt's `outgoing_release_id`; capable outgoing: its valid generation is the source; pre-generation outgoing: `outgoing` = `base` (source = state root); never a fallback to base | `BUILD_SOURCE_INVALID` |
| 5 | target `<state root>\generations\<this release id>` absent, valid id; no reparse point on target or source store paths | `BUILD_TARGET_INVALID` |

`BuildContext.recheck()` re-proves lock holder and token, the receipt in phase BUILDING with the same generation block and the freeze record's sha256, before the writes and at every build admission.

| Step (`build_generation`) | Action | Failure code |
|---|---|---|
| 1 | source equals its freeze record (at rest) | `BUILD_SOURCE_CHANGED` |
| 2 | create the target; `generation.json` BUILDING, durably | `BUILD_TARGET_FAILED` |
| 3 | role directories; copy recorded store files and payloads, each verified by size and sha256 | `BUILD_COPY_FAILED` |
| 4 | one `authorize_build_migration` for all generation roles, then migrations (registry order, `pre_migration` snapshot hook), Governance ADDs, Registry ADDs (`run_reference_adds`, `PRODUCTION_TOOLINGS`, `reconcile_hook=None`: no device action); after all IDs a byte-copy `judge_store` must judge every added ID NOOP | `BUILD_MIGRATION_FAILED`, `REFERENCE_ADD_NOT_AUTHORIZED`, `REFERENCE_REPLAY_NOT_NOOP`, or the admission refusal's own code |
| 5 | conformity of the four target stores (a fallback resilience policy is a finding) | `BUILD_NOT_CONFORMANT` |
| 6 | one restore-eligible snapshot per role (tag `generation`) | `BUILD_SNAPSHOT_FAILED` |
| 7 | source still equals its freeze record | `BUILD_SOURCE_CHANGED` |
| 8 | fsync; `generation.json` COMPLETE with `completed_at` and `files` | `BUILD_COMPLETE_FAILED` |

Step 4 authorizes once because a mutated store no longer equals its snapshot; the first failure stops the build and every later migration and ID is UNTOUCHED (each migration file in its own transaction). Nothing is cleaned up: the target stays BUILDING, which no active release opens (the flow removes it at the next attempt); nothing outside the target is written but `generations\` when absent.

Output: one stdout line per step `release-build | <n> <step> | …` (step 4 per store: `APPLIED | v<from> -> v<to>`, `NO-OP`, `FAILED | v<from> -> v<reached> reached`, `UNTOUCHED`, per ID `ADD | <id> | ADDED|FAILED|UNTOUCHED`); success ends `release-build | COMPLETE | <generation dir> | <n> file(s) | built from <release id | base>`, exit 0. Exit 1 (stderr): `release-build | REFUSED | <code> | <path> <detail>` or `release-build | FAILED | <code> | <path> step <n>: <detail>`; exit 2 usage. Texts never carry a binding value; Registry ADD refusals render through `reference_intake._owner_reason`.

### Migration admission (`migration_admission`)

Decides whether productive stores may be migrated or rebuilt; used by `MigrationRunner`, build step 4 and `recovery.execute_recovery_plan`. It never opens a live store (byte copies of db + `-wal` outside any productive marker) and persists nothing.

| Function | Contract |
|---|---|
| `pending_from_copy(db_path, migrations_dir)` | pending versions from a copy; absent/empty → `STORE_MISSING`; unreadable, unversioned or non-contiguous → `PENDING_UNREADABLE`, never "no work" |
| `authorize_build_migration(specs, release_lock, identity, …)` | all-or-nothing `{role: MigrationAuthority}` for MUTATED roles; every refusal precedes any authority. Checks in order: no token (pending → `RELEASE_MIGRATION_REQUIRED`); lock (closed keys, `op` release, tag, token, `pid == os.getppid()`); receipt (version 1, attempt, tag, commit, phase BUILDING, snapshots, rehearsals); every marked role's rehearsal record (digest recomputed, source sha = snapshot, candidate = this release, migrations and declarations hashes = disk, versions, verdict PASS or APPROVAL_REQUIRED with exactly matching `approval_entry`s); reference trees reproduce the recorded hashes; targeted live re-check of non-MUTATED reference roles; productive inputs reproduce `input_digest`; every MUTATED store's copy `compare_stores`-equals its snapshot |
| `MigrationAuthority` | one per MUTATED role, bound to path, versions, migration hashes, attempt, record digest, lock, ADD IDs and inputs; `covers()`, `covers_ids()`, `recheck()` before use |
| `authorize_qualified_recovery(spec, failure_class)` | only `missing_empty` or `file_header_corruption`, only on the production root for an admitted marked store, never while `release.lock` exists; `RecoveryAuthority.permits(path)` only for its own new `<db>.rebuild-tmp.<hex>` |

`AdmissionRefused` (a `MarkedStateError`; `code`, `field` for a record mismatch): `NOT_PRODUCTION_ROOT`, `STORE_MISSING`, `RELEASE_MIGRATION_REQUIRED`, `RELEASE_LOCK_NOT_HELD`, `RELEASE_RECEIPT_INVALID`, `PENDING_UNREADABLE`, `REHEARSAL_RECORD_MISSING`, `REHEARSAL_RECORD_MISMATCH`, `REHEARSAL_NOT_PASS`, `APPROVAL_MISSING`, `APPROVAL_NOT_REQUIRED`, `REFERENCE_LIVE_DIFFERENT`, `REFERENCE_INPUT_CHANGED`, `LIVE_SNAPSHOT_DIFFERENT`, `RECOVERY_UNDER_RELEASE_LOCK`, `RECOVERY_NOT_QUALIFIED`, and the build-context codes of *Release build*.

### Migration rehearsal (`migration_rehearsal`)

| Entry | Contract |
|---|---|
| `rehearse_store(spec, snapshot, expected_sha256, scratch_dir, …)` / `rehearse_role` | one store's pending migrations on a byte copy of a snapshot (source never opened with SQLite, so a snapshot under a marker may be named): `prepare_rehearsal` (copy + integrity, identity, version), `apply_rehearsal` (one `migrate_up(target=v)` per version; first failure `MIGRATION_FAILED`; changed file `MIGRATION_FILE_CHANGED`), `inspect_rehearsal` (integrity, FK, expected version, `compare_stores` per step against its declaration). Governance and Registry refuse `REFERENCE_ROLE_REQUIRES_RELEASE` |
| `rehearse_release(snapshots, scratch_dir, *, outgoing_root, candidate_root, instance_dir, governance_tooling, registry_tooling, …)` | every role migrated, then Governance and Registry reference steps on the working copies (`diff_reference`, `judge_store`, ADDs through the owners; a comparison that only accepts unchanged existing rows and the added IDs' rows; a replay that must judge every ADD NOOP); `ReleaseRehearsal`: per-role records, value-free `verdicts`, operator `findings`, overall `PASS | APPROVAL_REQUIRED | BLOCK` |

**Declarations.** An owner declares a migration's intended change in `<migrations_dir>/rehearsal_declarations.py`: `DECLARATIONS = {version: DeclaredChange | (DeclaredChange, ...)}`. A migration without an entry may change nothing but `_schema_version`. `load_declarations` executes the file from the bytes it hashes, writes no bytecode; assertions use stdlib and `os_organism.persistence` only. Invalid file or entry → `DECLARATION_INVALID`.

**Record** (`record_version` 2, JSON, no path or time; fields: `migration_rehearsal` record builder): role/store/source hash, candidate identity, declarations hash, migrations, versions, checks, comparisons, `state` (`MUTATED`, `DEPENDENCY`, `OBSERVED`), reference block (non-null for Governance and Registry), `approvals_required` (`CONFLICT_EXCEPTION`, `INTENTIONAL_LOSS`), `verdict` (BLOCK with any reason — an approval never overrides it — else APPROVAL_REQUIRED while approvals are required, else PASS), `record_digest` (sha256 of the canonical JSON of every other field).

**Conflict proof** (`reference_intake.prove_conflict`): a changed ID whose production row differs from the candidate is approvable only when the owner proves it under candidate code (Governance: MK `judge_client` with the client's candidate authz role; Registry: write model, `check_generatable`, container-name check) and, for Governance, every differing field is declared with production's value in `<instance_dir>\client_topology.local.json` (else the start's reconstruction would refuse it as drift). Not proven → `REFERENCE_CHANGED_DIFFERENT` (BLOCK); proven → the row is never written and one `CONFLICT_EXCEPTION` approval is required.

`RehearsalRefused.code` (before any migration, rehearsal directory removed): `SOURCE_NOT_A_FILE`, `SOURCE_HASH_MISMATCH`, `SCRATCH_PRODUCTIVE`, `SCRATCH_IN_CODE_ROOT`, `SCRATCH_OCCUPIED`, `COPY_DAMAGED`, `COPY_IDENTITY`, `COPY_NO_SCHEMA_VERSION`, `DECLARATION_INVALID`, `CANDIDATE_IDENTITY_INVALID`, `REFERENCE_ROLE_REQUIRES_RELEASE`, `REFERENCE_ROLES_MISSING`.

### Reference intake and store comparison

| Entry | Contract |
|---|---|
| `reference_intake.diff_reference(role, outgoing_root, candidate_root)` | introduced / changed / omitted IDs of `registry_baseline.json` (`runtime_profile_id`) or `governance_baseline.json` (`client_id`), each tree validated against its own migrations and layout (`tree_layout`); trees read as files, no outgoing code imported |
| `diff_authz` | report only: authz manifest role keys; grants are runtime state, never compared or applied |
| `judge_store(diff, store_copy)` | introduced: absent `ADD`, identical `NOOP`, different `BLOCK`; changed: identical `NOOP`, else `CONFLICT`; omitted `REPORT`; equality `typed_equal` (bool equals nothing, int ≠ float, floats bit-exact); only public columns read |
| `read_topology_inputs`, `read_placement_inputs` | productive inputs of introduced IDs from the instance dir (`TOPOLOGY_ENTRY_*`, `PLACEMENT_*`); digest over exactly the entries used |
| `add_governance_client`, `add_registry_profile`, `run_reference_adds` | the only writers, through caller-supplied owner tooling; every introduced client needs its own candidate authz role (never defaulted); `run_reference_adds` requires a `MigrationAuthority` covering exactly the IDs |
| `store_compare.compare_stores(before, after, declaration, *, example_cap=5)` | both files opened `mode=ro`; every undeclared object PRESERVE, any difference a finding, any finding `BLOCK`; rows matched on a stable key or as a multiset; values by storage class and exact payload; `_schema_version` append-only; declared changes exempt only when their assertion holds; undeclared loss `UNDECLARED_LOSS`, declared loss `LOSS_CONSENT_REQUIRED`. Refusals before any open: `STORE_PRODUCTIVE`, `STORE_NOT_A_FILE`, `SAME_STORE_FILE`, `DECLARATION_INVALID` |

Code vocabularies: `reference_intake.ReferenceRefusal` (including
 (`REFERENCE_INTRODUCED_DIFFERENT`, `REFERENCE_ADD_REFUSED`, `REFERENCE_ADD_NOT_GENERATABLE`); `store_compare` module constants (`ASSERTION_FAILED`, `DECLARED_OBJECT_UNKNOWN`, `SCHEMA_VERSION_NOT_APPENDED`, …). `ReferenceRefused`: `REFERENCE_SOURCE_INVALID`,
 `REFERENCE_STORE_PRODUCTIVE`, `REFERENCE_STORE_INVALID` (store copies opened with `connect_read`, so a WAL copy may be folded). Operator text names IDs, keys, portable and placement values; binding values never appear.

### Release preview, rehearsal and receipt check (`cli release-preview` / `release-rehearse` / `release-receipt-check`)

All three run on the **candidate's** code before SWITCH as plain children of the release flow; none opens a live store and none writes the receipt (the flow is its only writer). `--outgoing-root` is the outgoing release tree, absolute; every path in another tree resolves through **that tree's own layout** (`state_root.tree_layout`). Every stdout line but the last is operator text (never a binding value); the **last stdout line is one JSON object**. Refusal: stderr `<label> | REFUSED | <code> | <detail>` and JSON `{"command", "refused", "detail"}`. Exit: **0** nothing blocks, **1** a definite block / BLOCK record / mismatch, **3** refused (`CANDIDATE_UNREADABLE`, `OUTGOING_ROOT_INVALID`, `OUTGOING_LAYOUT_MISMATCH`, `MIGRATIONS_OUTSIDE_CANDIDATE`, `RECEIPT_UNREADABLE`, `RECEIPT_OF_ANOTHER_RELEASE`, `RECEIPT_SNAPSHOTS_INVALID`, `RECEIPT_CHECK_INPUT_UNREADABLE`, `SCRATCH_INVALID`, `SCRATCH_PRODUCTIVE`, or a `RehearsalRefused` code).

| Command | Contract |
|---|---|
| `release-preview` | reads both trees and the instance files (`--instance-dir`, default `resolve_instance_dir()`); lines `release-preview \| BLOCK\|WARN\|INFO \| <role> \| <text>`. BLOCK: invalid reference artifact, `CONTRACT_UNEXPLAINED`, `MIGRATION_UNDECLARED`, `DECLARATION_INVALID`, `MIGRATIONS_UNREADABLE`, `CODE_OLDER_THAN_PRODUCTION`. WARN: topology/placement refusal of an introduced ID, `AUTHZ_ROLE_MISSING`, `POSSIBLE_CONFLICT`, `COLUMN_RECLASSIFIED`, `INTENTIONAL_LOSS`. INFO: expected migrations per role, introduced roles, reference IDs, `DEVICE`. Result `{"command": "release-preview", "counts", "changes_expected", "expected_migrations", "reference"}` |
| `release-rehearse` | refuses a receipt of another tag or commit; **NO-CHANGE** when both artifacts are unchanged and no snapshot is below its expected version; else `rehearse_release` with `REHEARSAL_TOOLINGS` in `<scratch-dir>\release-rehearse-<hex>\` (removed on every path). Lines per role verdict, per judged ID, per finding/example of a non-PASS record, and `release-rehearse \| APPROVAL <n> \| <text line>` per required approval (`CONFLICT_EXCEPTION <db> <id>` with differing fields and owner proof; `INTENTIONAL_LOSS <db> migration <NNN>` with measured loss). Result `{"command": "release-rehearse", "verdict": "NO-CHANGE"\|"PASS"\|"APPROVAL_REQUIRED"\|"BLOCK", "rehearsals", "approvals"}`; exit 1 for BLOCK (the flow asks per approval and adds each accepted `entry` to the receipt) |
| `release-receipt-check` | `--rehearsal-result` = a file holding the rehearsal's last line; proves every receipt record matches its `record_digest` (`RECORD_DIGEST`), `rehearsals` and `approvals` equal the result's as canonical JSON (`REHEARSALS_DIFFER`, `APPROVALS_DIFFER`). Lines `release-receipt-check \| OK \| …` / `\| MISMATCH \| <code>: …`; result `{"command", "ok", "mismatches"}`. Write-free |

**Operator findings.** Records keep only code, object, column and count per finding (value-free). Outside every digest, `ReleaseRehearsal.findings` carry capped examples whose values follow `migration_rehearsal._value_rule`: Governance shows only seedable-public columns (`client_bindings.binding_value` withheld), Registry seedable-public and seedable-local, Access all but `session_requests.source_ip`, Assessment all; any other role or an unreadable manifest withholds every value (`<withheld>`).

---

## State

### Configuration Boundary

| DB | Role / Owner | File | Migrations | Seeds | Baseline | Recovery arms |
|----|--------------|------|------------|-------|----------|---------------|
| `registry` | `registry` / EC | `registry_db_path()` = `store_dir("registry")/registry.db` | `EC/registry/migrations/` | — | `EC/registry/seeds/registry_baseline.json` | snapshot + seed (baseline import) |
| `governance` | `governance` / MK | `store_dir("governance")/governance.db` | `MK/governance/migrations/` | `MK/governance/seeds/` | `MK/governance/seeds/governance_baseline.json` | snapshot |
| `access` | `access` / EC | `store_dir("access")/access.db` (+ `pending_payloads/`) | `EC/file_service/migrations/` | — | — | none |
| `assessment` | `assessment` / E3 | `store_dir("assessment")/assessment.db`, `boot_gate=False` | `E3/assessment/migrations/` | — | — | none |

Paths relative to `os_organism/`. `DEFAULT_DB_REGISTRY[name].db_path` is the only address (built on access, so it follows the state root resolved at that moment; `db_file_name(role)` for scratch copies): productive `<state root>\<role>\<role>.db` (pre-generation release) or `<state root>\generations\<release id>\<role>\<role>.db` (*Store generations*), dev lane `<LaneRoot>\os_organism\var\data\<role>\<role>.db`. Snapshots, breaker, panic marker and WAL sidecars sit beside the DB: relocating a store means moving its directory. `expected_version()` derives from the migration files.

Persistence has no config file and reads no environment variable directly: it uses `config.loader` (`load_config` only inside `state_root.resolve_state_root`; `resolve_instance_dir` for the release commands' and reference intake's machine inputs), `config.errors` and `config.yaml_strict`. State-root key, resolver table and precedence: `os_organism/config/FACT_SHEET.md`, *State root*.

| Fact (`state_root.py`) | Contract |
|---|---|
| State root | `resolve_state_root()` = `paths.data_dir`, absolute, lazy (config imported inside the function: `tests/test_state_root.py::TestImportDiscipline`), memoized, no fallback; `store_dir(role)` closed set `STORE_ROLES` (else `ValueError`); pure joins, nothing created |
| Release identity | `release_identity()` reads `release.json` at the root holding the executing package (`Path(__file__).resolve()`, fixed at import: switching `current` does not change a running process). v1 (closed keys, 40-hex `commit`, layout `Gepetto`) or v2 (plus `package`, layout `Gepetto` → `GEPETTO_`, `os_organism` → `OS_ORGANISM_`, `<package>/__init__.py` listed in `release.files.sha256`). No manifest → `None` (dev); a rejected manifest raises `ReleaseManifestError` and stops the boot (exit 1), never a dev fallback. `tree_layout(root)` reads **another** tree's layout |
| Production | `is_production_root()` / `production_identity()`: valid non-rehearsal manifest; **no** `.git` entry at or above the root; the root is the **active** release of its ProdRoot (`<root>\..\..\current` resolves to it); state root **outside** the root. Filesystem only; every uncertainty answers "not production"; nothing makes it true. Gate of every remote-mutating operation (`NOT_PRODUCTION_ROOT`; truth table: config FACT_SHEET) |
| Dev checkout | `dev_checkout_refusal()`: `None` only for a `.git` at or above the root **and** no `release.json` (any manifest marks a release root); `export-baseline` refuses elsewhere `NOT_DEV_CHECKOUT` |
| Own release | `own_release()` → frozen `OwnRelease(kind, tag, rehearsal)`, transport-neutral, read fresh per call: `release` (exact tag, rehearsal) for a valid own manifest; `development` for no manifest **and** a proven checkout; else `unknown` (tag/rehearsal `None`). `ReleaseManifestError`, `OSError` and blank, >128-character or Cc/Cf-character tags give `unknown`; any other exception propagates. Own code root only: no configuration, state, `current`, Git subprocess or production admission. `label` / `release_label()` = tag for `release`, else the kind: the `/api/release` source and the FastAPI `info.version` of Router, Access, M² and Workerbee (plus Router `/` and Access `/health` `version`) |
| Productive marker | `gepetto-productive-state-root.json`, content exactly `{"kind": "gepetto.productive-state-root", "schema_version": 1}`; `productive_marker(path)` walks the ancestors of resolved and absolute spellings; unreadable/malformed/uninspectable still marks (fail closed); absence is no proof; not cached; grants nothing; placed by the operator, no code creates one |
| Own-root check | `productive_root_problem()`: only for the active production release — its configured state root unresolvable, not an existing directory, or without a valid marker of its **own**. Consumers: `admit_state_path` (`UNMARKED_PRODUCTION_ROOT`), the MainHost boot stop (`EC/bootstrap` `probes.check_productive_root`, exit 1), the deploy gate (`binding.production_refusal`, exit 3) |

`os_organism/MK/policies/resilience_policy.yaml` (MK-owned) is read by preflight: missing or invalid (a duplicate key included) → `load_resilience_policy` takes the named fail-closed fallback and never raises; `classification.load_manifest` lets `yaml.YAMLError` reach the caller.

**`assessment` is registered but never boot-gated** (`DbSpec.boot_gate=False`): listings print `assessment | NOT_BOOT_GATED | observed=<label> | current=N | expected=N` with no recovery or migration; `status` counts it (non-OK → exit 1; `unstamped` is not a fault); `preflight` only observes it; `stamp` without `--db` skips it. The Assessment CLI migrates a lane store on first use; a productive one only a release migrates. Unstamped store (copied in): `stamp --db assessment`, then `snapshot --db assessment` — a snapshot without the stamp is never restore-eligible.

### Bootstrap Check — 6-State Table

`bootstrap.check(db_path, *, expected_version, db_name)` classifies without logical writes (never creates the file or `_schema_version`; its `connect_read` can still fold a WAL):

| DB file | `_schema_version` | Version | Result | Recovery (unmarked store) |
|---------|-------------------|---------|--------|----------|
| missing | — | — | `DB_MISSING` | `migrate up --db <n>` |
| exists, no tables | — | — | `DB_EMPTY` | `migrate up --db <n>` |
| exists, tables | absent | — | `NEEDS_ADOPTION` | `adopt --db <n> --as-version N` |
| exists, version | present | `== expected` | `OK` | — |
| exists, version | present | `< expected` | `NEEDS_MIGRATION` | `migrate up --db <n>` |
| exists, version | present | `> expected` | `CODE_TOO_OLD` | none (manual investigation) |

A non-SQLite file raises `sqlite3.DatabaseError`. Under a productive marker `status` prints `bootstrap.productive_recovery_command` for `MIGRATE_UP_STATES`: `NEEDS_MIGRATION` → `PRODUCTIVE_RELEASE_INSTRUCTION`; `DB_MISSING`, `DB_EMPTY` → `recover --db <n>` (registry, governance) else `restore --db <n> --snapshot <path>`. `preflight` and the boot plan the same (`recovery.plan_recovery`).

### Connection Helpers

All framework opens go through `_db._open`: SQLite floor 3.35.0 (`SQLiteVersionError`), then `admit_state_path`. Unmarked path: plain `sqlite3.connect` (creates a missing file). Admitted marked path: `mode=rw` (missing → `MarkedStoreMissing`, `STORE_MISSING`). All: autocommit, `timeout=5.0`.

| Helper | Foreign keys | Journal mode | Used for |
|--------|--------------|--------------|----------|
| `connect_read(db_path)` | OFF (diagnostics must open non-FK-clean DBs) | unchanged | all read paths |
| `connect_write(db_path)` | ON | `WAL` (persistent per file) | all write paths |
| `connect_provision(db_path)` | ON | WAL | the one creating open on a marked root (`mode=rwc`), only from `MigrationRunner` holding a `RecoveryAuthority` for its replacement path |

**`connect_read` is a diagnostic open, not a read-only one.** A missing unmarked file is created empty, a WAL DB gains `-shm` (and `-wal`), and the last connection to close **folds the `-wal` into the main file and deletes both sidecars** — i.e. it writes. Logical content is unchanged; file bytes and sidecars are not. Read a byte copy when that matters (as `restore`, admission and rehearsal do). On POSIX `recovery.held_by_a_process` (`BEGIN EXCLUSIVE`) can fold too. Every raw opener of the package is classified in `tests/test_raw_sqlite_openers.py`.

### Startup diagnosis

`startup_integrity.classify` (for `status`, `recover`, `preflight`, `snapshot`, the lane plan) first chooses the file it reads from the store's sidecars (`-wal`, `-shm`, `-journal`):

| Case | Condition | Read |
|---|---|---|
| A | no sidecar | the live file |
| B | sidecars, store or a sidecar provably held | the live file (a running system folds anyway) |
| C | sidecars, every file provably not held | a stable byte copy (store + `-wal` + `-journal`) in a temp dir (`os-organism-diagnose-`), refused under a marker; live files stay byte-identical |
| none (Windows) | held-ness unknown, scratch under a marker, copy failed/unstable | no verdict: `NOT_DIAGNOSED` (`OPERATOR_SETUP`); `status` exits 1, the plan is `FAIL_CLOSED`, `preflight` refuses the boot, `snapshot` refuses |

Held-ness: Windows exclusive `CreateFileW` per file (no SQLite). **Elsewhere there is no holder probe: case C exists on Windows only; on POSIX a store with sidecars is diagnosed live and may be folded.** Governance semantic checks bind to the same file (`cli._startup_semantic`); the registry counterpart is read `mode=ro`. Outside this rule: services' own opens, `snapshot_database`'s live `VACUUM INTO`, `export-baseline`'s gate, a migration's own reads.

### Qualified recovery

`recovery.execute_recovery_plan`: a store under a productive marker is restored only under a `RecoveryAuthority` (`authorize_qualified_recovery`, first, before breaker reset or any copy/replace): missing store or a copy failing `integrity_check`, production root, no `release.lock`. Refused → `FAIL_CLOSED` `<code>: <detail>` (`RECOVERY_NOT_QUALIFIED`, `RECOVERY_UNDER_RELEASE_LOCK`, `NOT_PRODUCTION_ROOT`), nothing written. A healthy or outdated store reaches no arm.

| Arm | Productive store | Unmarked store |
|---|---|---|
| snapshot (`_safe_replace`) | raw preserve → newest valid snapshot staged at `<db>.rebuild-tmp.<hex>` → revalidate → atomic replace → drop sidecars → re-verify | raw preserve → stage `<db>.restore-tmp.<ts>` → revalidate → atomic replace → drop sidecars → re-verify |
| seed, registry | `_seed_rebuild`, **build first** on the replacement path (migrate, stamp, seed import, fold, revalidate), only then raw preserve and `os.replace`; a failed build leaves the live store as it was | `_seed_fallback`: raw preserve, unlink, drop `-wal`/`-shm`, migrate, stamp, seed import |

**Raw preserve** (`_preserve_raw`) precedes every replacement of live store files by recovery or `restore`: it is the first step of the snapshot arm, the unmarked seed fallback and `restore` (write 0); the productive seed rebuild builds and validates its replacement first and preserves only after that, immediately before `os.replace`. Lane reset and `release-build` take no raw preserve (restore points: `pre_reset` snapshots; the outgoing generation is never written). Main file and every sidecar copied byte for byte without SQLite as `<db>.corrupt.<ts>` (corruption) or `<db>.pre-recover.<ts>`, sidecars as `<that name>-wal|-shm|-journal`. Incomplete → every copy removed, `PreserveIncomplete`, nothing replaced. Preserve files are never pruned.

| # | Restore-plan step | Ends as |
|---|---|---|
| 1 | authority (productive only) | refused: `FAIL_CLOSED`, nothing written (no breaker reset) |
| 2 | `--reset-breaker` | — |
| 3 | panic marker (`PANIC_recovery.<db>.marker` beside the DB) present | `FAIL_CLOSED` "panic marker present; auto-recovery halted. …"; the breaker is `recovery_breaker.<db>.json` beside the DB |
| 4 | missing `<state root>/<role>` created (that directory only) | state root missing or `mkdir` fails: `FAIL_CLOSED`, nothing created |
| 5 | breaker tick and save | `OSError`: `FAIL_CLOSED`, nothing restored |
| 6 | breaker tripped | panic marker, `FAIL_CLOSED` |
| 7 | newest valid snapshot | `_safe_replace` |
| 8 | seed arm | `_seed_rebuild` / `_seed_fallback` |
| 9 | nothing to restore from | panic marker, `FAIL_CLOSED` "no valid snapshot and no seed fallback; manual recovery required." |

Every `FAIL_CLOSED` keeps the plan's `recovery_command`; none raises, so `preflight` continues with the next store. **Dry-run readiness** (`qualify_restore_source`, read-only): `boots=False` for a panic marker or no source, `True` for a newest valid snapshot or a wired seed arm; **not evaluated**: breaker counter, productive qualification, seed-import success.

**Missing productive store:** `preflight` fails it closed with `recover --db <n>`; the operator's `recover` plans the role's arms; access and assessment (no arm) stay `FAIL_CLOSED` with `restore --db <n> --snapshot <path>`. A migration never creates it. Wording source: `state_root.PRODUCTIVE_RELEASE_INSTRUCTION`, `productive_missing_hint`, `productive_missing_command` (used by recovery, admission, Assessment and the MK, EC, M2 stores). `refuse_under_release_lock(db_path)` is called first by `recover` and `restore`. The diagnostic `classify` runs before authorization and preserve, so a live diagnosis may fold the `-wal` the preserve then keeps.

### Restore — operator rollback (`recovery.restore_from_snapshot`)

`recover` restores only damaged DBs from a snapshot at the expected version (never rolls a healthy DB back). `restore` is the explicit operator path: `restore_from_snapshot(db, snapshot, *, actor, registry, allow_downgrade=False, dry_run=False) -> RestoreReport` (`db` = registry name or registered path; CLI `actor` default `operator:<user>`).

**Gates**, all before any write (`RestoreRefused`): 0 `actor` non-empty, DB registered; 1 productive store: no release lock (`refuse_under_release_lock`, before the snapshot is read; CLI `restore | REFUSED | RECOVERY_UNDER_RELEASE_LOCK | <path> <detail>`); 2 snapshot is a file and not the live DB; 3 SQLite header; 4 `integrity_check`; 5 readable schema version; 6 L0 identity (role/owner); 7 not older than live unless `--allow-downgrade`; 8 no process holds the DB or its `-wal`/`-shm` (Windows exclusive `CreateFileW`; elsewhere main file only via `BEGIN EXCLUSIVE`, an idle connection undetected). The live version is read from a temporary copy; on Windows no gate or dry run folds the live WAL, on POSIX gate 8 can.

**Writes**, in order: 0 raw preserve (`.pre-recover.<ts>` + sidecars) before anything opens the live file; 1 verified `VACUUM INTO` snapshot of the live DB, tag `pre_restore`; 2 fold and remove `-wal`/`-shm` (refuse if impossible); 3 `_safe_replace` without a second preserve; 4 final `integrity_check` and version read. It never migrates. Failure in 0–2 → `RestoreRefused` before the replace; in 3–4 → `RecoveryMechanicError` with the live state saved first.

### Migration, adopt and seed rules

| Topic | Rule |
|---|---|
| Migration files | `NNN_<description>.sql`, 3-digit ≥ 001, linear, no branching, no down-migrations. `runner._validate_sql()` (shared with seeds) rejects transaction control (`BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, `END`) and `CREATE TRIGGER`. Every new migration needs its owner declaration (*Migration rehearsal*) |
| `_schema_version (version, applied_at, description)` | created by the runner inside each migration transaction (a failed first migration leaves no empty metatable); one row per applied migration; never in a migration file |
| Adopt | refuse when `_schema_version` has rows; else fingerprint: migrations 1..N on a throwaway DB, domain schemas (excluding `sqlite_*`, `_*`) normalized and compared, mismatch → `AdoptFingerprintError.diff`; success writes exactly one `_schema_version` row, no data movement |
| Seed | ordered `NNN_<desc>.sql` in one transaction, all-or-nothing, no history; DB must exist at `expected_version`; non-empty domain tables refuse unless `force=True` (overrides only this); `_`-prefixed tables other than `_schema_version` (legacy `_schema_meta`) count as domain data |

---

## Dependencies

**Requires:** Python stdlib (`ctypes` on Windows), PyYAML, `os_organism.config` (`loader`, `errors`, `yaml_strict`). MK and EC only at module level in `lane_reference.py`, `lane_provision.py`, `lane_reset.py`, `reference_intake.py` (and `migration_rehearsal.py` through it); `migration_admission.py` imports `reference_intake` lazily; `cli.py` imports MK/EC and the lane modules inside the semantic gate, seed-restore, release and `lane-provision` handlers only.

**Used By:**

| Consumer | Uses |
|---|---|
| operator, release flow | the CLI |
| `EC/bootstrap` campaign | `release-identity` and `preflight --dry-run` (start plan), then `preflight` (`--release` for `start/restart --release`) as the mutating pre-spawn step, all as subprocesses |
| EC (registry, profiles, device_agents, file_service, router), MK/governance, M2, E3 | resolvers, `DEFAULT_DB_REGISTRY`, connection helpers, snapshot hooks |
| Epoptis `database_reporting` | read-only: `lane_reference`, `reference_intake`, `store_compare` readers (`schema_objects`, `object_alteration`) |
| test fixtures | `DEFAULT_DB_REGISTRY` + `expected_version()` instead of version literals |

---

## Key Concepts

- **Marked store:** a store under a productive marker; opened only after admission, never migrated outside `release-build`, recovered only under a `RecoveryAuthority`.
- **Store generation:** a release's own copy of the four generation roles below `<state root>\generations\<release id>\`.
- **Capable tree:** a release tree carrying `tools\release\store-generations.v1`.
- **Receipt:** `<ProdRoot>\release-ops\<attempt_id>.json`, written only by the release flow; binds snapshots, rehearsal records and approvals.
- **Restore point:** a `pre_reset` snapshot or a moved-aside `.pre-reset.<ts>` topology file.

---

## Gotchas

- **No down-migrations.** Downgrade = `restore` of an older snapshot with `--allow-downgrade`.
- **Restoring an older registry snapshot rolls the DEVICE back at the next reconcile.** The Registry is the desired state: an earlier one becomes authoritative and `EC/profiles` converges the device onto it (a profile added since disappears from the next generated release; a raised ceiling comes back down). Nothing warns. Decide before restoring whether the device should follow; if not, converge deliberately afterwards. The state you leave is recoverable: sanctioned writes snapshot (`make_auto_snapshot_hook`, `pre_migration`), and `restore` takes `pre_restore`.
- **`current_version()` writes no logical state** (no file, no `_schema_version`), so `bootstrap.check` can call it on pre-framework DBs; the `connect_read` WAL fold still applies.
- **Fingerprint comparison** excludes `name.startswith("sqlite_") or name.startswith("_")`.
- **Empty migrations directory** = development-state error `ERROR | No migrations configured (migrations_dir is empty)`.
- **A duplicated key inside one classification entry is a load error** (strict YAML), not a silent overwrite.
- **`seed --force` overrides only the non-empty refusal.**
- **`uv run --locked` silently resyncs the venv** — run tests with the venv interpreter directly.

---

## Invariants

- A marked store MUST NOT be migrated except by `release-build` holding a `MigrationAuthority`.
- A productive store MUST NOT be recovered or restored while `<ProdRoot>\release.lock` exists.
- Every guarded CLI command MUST pass `admit_state_path` for every store path before any handler runs.
- `is_production_root()` MUST answer `False` on any uncertainty; a flag, ENV variable or config key MUST NOT make it true.

- A recovery arm or `restore` MUST NOT replace live store files without a complete raw preserve first (productive seed rebuild: after its build validates, before `os.replace`).
- A release MUST NOT write its outgoing generation.
- `--reset-state` MUST change nothing before the exact confirmation line.

---

## Test/Smoke

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\persistence\tests -v
```

Use the venv interpreter directly. Tests marked `tier_b` (shape or format only) run only in the T3 full run; T1/T2 plans deselect them; a manual run includes them.
