# Persistence Framework — Fact Sheet

**Component:** os_organism.persistence
**Fact Sheet Version:** v1.14.0
**Status:** Stable

---

## Scope

System databases only; knowledge databases are out of scope.

| DB | Role / Owner | File | Migrations | Seeds | Baseline | Recovery arms |
|----|--------------|------|------------|-------|----------|---------------|
| `registry` | `registry` / EC | `registry_db_path()` = `store_dir("registry")/registry.db` | `EC/registry/migrations/` | — | `EC/registry/seeds/registry_baseline.json` | snapshot + seed (baseline import) |
| `governance` | `governance` / MK | `store_dir("governance")/governance.db` | `MK/governance/migrations/` | `MK/governance/seeds/` | `MK/governance/seeds/governance_baseline.json` | snapshot |
| `access` | `access` / EC | `store_dir("access")/access.db` (+ `pending_payloads/` beside it) | `EC/file_service/migrations/` | — | — | none |
| `assessment` | `assessment` / E3 | `store_dir("assessment")/assessment.db`, `boot_gate=False` | `E3/assessment/migrations/` | — | — | none |

(paths relative to `os_organism/`). Every `db_path` is live state on the configured state root: productive `<state root>\<role>\<role>.db` for a release without store generations, `<state root>\generations\<release id>\<role>\<role>.db` for a capable one (*Store generations*), dev lane `<LaneRoot>\os_organism\var\data\<role>\<role>.db`. `DEFAULT_DB_REGISTRY[name].db_path` is the only address; no module derives a DB path of its own (`db_file_name(role)` gives the bare file name for scratch copies). Snapshots (`snapshots/`), the recovery breaker, the panic marker and the WAL sidecars sit beside the DB, so relocating a store means moving its directory.

`db_registry.py` holds `DEFAULT_DB_REGISTRY` (a read-only `Mapping[str, DbSpec]`; each spec is built on access, so `db_path` follows the state root resolved at that moment). It is a neutral seam: production code never imports the CLI (only `__main__.py` does; `tests/test_db_registry_guard.py`). `expected_version()` derives from the migration files.

**`assessment` is registered but never boot-gated** (`DbSpec.boot_gate=False`):
- listings print `assessment | NOT_BOOT_GATED | observed=<label> | current=N | expected=N` and run no recovery or migration for it;
- `status` counts it: a non-OK observation makes `status` exit 1; `observed=unstamped` is not a fault;
- `preflight` (incl. `--dry-run`) only observes it; it never moves the exit code;
- `stamp` without `--db` skips it.

The Assessment CLI migrates a lane store on first use; a productive one is migrated only by a release (*Release migration*), and the Assessment CLI refuses it with `RELEASE_MIGRATION_REQUIRED` while migrations are pending. An unstamped store (`observed=unstamped`, e.g. copied in): `stamp --db assessment`, then `snapshot --db assessment` — a snapshot without the identity stamp is never restore-eligible.

### Configuration Boundary

Persistence has no runtime config file of its own and reads no environment variable directly. It uses `os_organism.config`: `config.loader` (`load_config` only inside `state_root.resolve_state_root`; `resolve_instance_dir` for the release commands' and reference intake's machine inputs), `config.errors` (`ConfigSourceError`) and `config.yaml_strict` (resilience policy, classification manifests). Config keys and the `paths.data_dir` contract: `os_organism/config/FACT_SHEET.md`, *State root*.

- **State root** (`state_root.py`): `resolve_state_root()` = `paths.data_dir`, absolute, resolved lazily (config imported inside the function, so `db_registry` and `EC/registry/store` import no config machinery; `tests/test_state_root.py::TestImportDiscipline`), memoized per process (`reset_state_root_cache()` for tests), no fallback (an unresolvable root raises). One resolver family derives every live path, pure joins, nothing created: `store_dir(role)` for the closed set `STORE_ROLES` = `registry`, `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`, `deploy-locks` (anything else raises `ValueError`), `logs_dir()`, `epoptis_dir()`, `dist_dir()`, `registry_db_path()`, `registry_backups_dir()`, `registry_snapshots_dir()`, `deployment_binding_path()` (`<state root>\deployment_targets.yaml`). For code with a store generation `store_dir` puts the four generation roles below `generations\<release id>\`.
- **Release identity** is read from the code's own location, never from git or an environment variable. `release_identity()` reads `release.json` at the root holding the executing package (`Path(__file__).resolve()`, fixed at import: a `current` junction resolves to the real release, and switching `current` while the process runs does not change it). Schema and layout rules are `release_manifest`'s: v1 (closed key set, 40-hex `commit`, layout `Gepetto`) or v2 (v1 keys plus a required `package` from the layout table `Gepetto` → `GEPETTO_`, `os_organism` → `OS_ORGANISM_`, whose `<package>/__init__.py` the release's own `release.files.sha256` must list). No manifest → `None` (dev). A manifest that is not accepted raises `ReleaseManifestError` naming field and value; the boot stops on it (exit 1), never falling back to the dev reading.
- `tree_layout(root)`: the layout of **another** tree (outgoing, older or newer release) — its validated manifest's layout, or `OWN_LAYOUT` for a tree without a manifest. Paths inside another tree are never derived from the reading code's own package.
- `is_production_root()` / `production_identity()`: a valid, non-rehearsal manifest; **no** `.git` entry (file or dir) at or above the root; the root is the **active** release of its ProdRoot (`<root>\..\..\current` resolves to it — missing/broken `current`, a reparse loop or another target is not); the state root lies **outside** the root. Filesystem only; every uncertainty answers "not production". It is the one predicate remote-mutating operations gate on (`EC/profiles` reconcile, `EC/registry` write hook, `EC/device_agents` deploy) — refusal `NOT_PRODUCTION_ROOT`; nothing makes it true (`--allow-dev-root` is accepted and has no effect).
- `dev_checkout_refusal()`: the inverse question for operations that write into the source tree. `None` only for a provable checkout (a `.git` at or above the root **and** no `release.json`; any manifest, valid, damaged or rehearsal, marks a release root). `export-baseline` refuses elsewhere with `NOT_DEV_CHECKOUT`.
- **Productive marker** `gepetto-productive-state-root.json` (content exactly `{"kind": "gepetto.productive-state-root", "schema_version": 1}`). `productive_marker(path)` walks the ancestors of the path's resolved and absolute spellings. An unreadable or malformed marker, an uninspectable marker entry or an unresolvable path still marks (fail closed); no marker (`None`) is no proof of a non-productive root. Not cached; grants nothing. The operator places it at the productive state root before the first boot; no code creates one.
- `productive_root_problem()`: may the active production release use its state root? `None` unless the code is the active production release; then the reason when the configured state root cannot be resolved, is not an existing directory, has no marker of its **own** (`<state root>\gepetto-productive-state-root.json`; an ancestor's marker does not count) or its own marker is invalid. Consumers: `admit_state_path` (`UNMARKED_PRODUCTION_ROOT`), the MainHost boot stop (`EC/bootstrap` `probes.check_productive_root`, before any lock, capture or log; exit 1), the deploy gate (`EC/device_agents/deploy/binding.production_refusal`, `UNMARKED_PRODUCTION_ROOT`, exit 3). Not affected: a dev lane, `lane-provision`, a rehearsal or inactive release, worktree code, paths outside the configured state root, and self-healing inside a valid marked root.
- `os_organism/MK/policies/resilience_policy.yaml` is the MK-owned resilience policy read by preflight. Missing or invalid (a duplicate key included: `strict_safe_load` makes it a parse error) → `load_resilience_policy` takes the named fail-closed fallback (`INVALID_YAML` etc.) and never raises; `classification.load_manifest` lets the `yaml.YAMLError` reach the caller.
- Snapshot, breaker and panic paths derive from the DB path; explicit CLI/library paths are invocation inputs, not competing authorities.

---

## Interface

### CLI

```powershell
<interpreter> -m os_organism.persistence <command> [options]
```

`<interpreter>`: a lane's `<LaneRoot>\.venv\Scripts\python.exe`; production: the release's own interpreter (production operator shell, `tools/release/README.md`, *Golden Path entries*).

| Command | Purpose |
|---------|---------|
| `status [--db <n>]` | Per-DB schema version vs. expected. Exit 0 iff every listed DB is OK (`assessment` included; `unstamped` counts as OK). A marked store never gets `migrate up` as its `recovery:` line (*Bootstrap Check*). |
| `migrate up --db <n> [--target N] [--dry-run]` | Unmarked (dev, lane, test) store: apply pending migrations; a real apply with pending work takes a verified `pre_migration` snapshot first (failure aborts); dry runs and fresh DBs take none. Prints `<db>: applied NNN, …` / `would apply …` / `no pending migrations`. **Marked store:** never opened live, never migrated — version and `--dry-run` come from a byte copy (`pending_from_copy`); no pending work → `<db>: no pending migrations`, exit 0; pending → stderr `migrate up \| REFUSED \| RELEASE_MIGRATION_REQUIRED \| <path> pending migrations NNN, … (vA -> vB); pending migrations of a productive store run only inside a release: os.cmd release <tag> (tools/release/README.md, release: the host entry)`, exit 1; absent → `REFUSED \| STORE_MISSING`, exit 1. Store newer than the code (both kinds): `<db> \| REFUSED \| CODE_TOO_OLD \| schema version N exceeds this code's highest migration M; run a release that carries it`, exit 1. |
| `adopt --db <n> --as-version N` | One-shot adoption of a pre-existing DB with fingerprint verification; stamps identity (`created_from=adopt`). A missing store is refused (exit 1); on a productive store the advice is `recover --db <n>` (no recovery arm: `restore --db <n> --snapshot <path>`). |
| `seed --db <n> [--force]` | Apply ordered seed files. Refuses a non-empty target unless `--force`. |
| `stamp [--db <n>]` | Write the `_sys_metadata` identity stamp (role + owner). Default: every boot-gated DB. Idempotent; refuses to overwrite a differing stamp. Exit 0 all stamped, else 1. |
| `snapshot --db <n>` | Restore-eligible snapshot beside the DB; prints `<db>: snapshot -> <path> (v<n>, restore-eligible)`. Refuses (exit 1) unless the DB classifies OK. |
| `export-baseline --db <n> [--force-min-row-shrink]` | Manifest-validated curated export through the structural + semantic gate into the tracked baseline. **Dev checkout only** (`NOT_DEV_CHECKOUT` elsewhere). `--force-min-row-shrink` bypasses only the row-shrink threshold. |
| `recover --db <n> [--dry-run] [--reset-breaker]` | Snapshot-first recovery with the role's arms. `--dry-run` prints `<db> \| DRY-RUN \| action=<a> \| boots=<bool>`, `reason:` and `recovery:`, mutates nothing, exits 0 (*Dry-run readiness*). `--reset-breaker` clears the circuit breaker first (operator action after the root cause is fixed). Productive store: refused `RECOVERY_UNDER_RELEASE_LOCK` while `<ProdRoot>\release.lock` exists (dry run included, before anything is read); a missing store is planned onto the role's arms; every arm runs only under a qualified-recovery authority. Exit 0 iff bootable afterwards. |
| `restore --db <n> --snapshot <path> [--allow-downgrade] [--dry-run] [--actor A]` | Operator rollback to a named snapshot (*Restore*). Exit 0 success / dry run passed, 1 refused or failed. Productive store: `RECOVERY_UNDER_RELEASE_LOCK` while a release holds the lock. |
| `preflight [--dry-run] [--release]` | Boot gate over every boot-gated DB (`assessment` observed only); no `--db`. First the release manifest (exit 1 on INVALID, before any DB); then the resilience policy — on fallback a live run refuses with exit 3 touching no DB, `--dry-run` warns and plans with it. `--dry-run` exits 0 iff every boot-gated DB would boot (a restore plan needs a restore source). Never resets the breaker. `--release`: a `restore_snapshot`/`restore_seed` plan is never executed — stderr `<db> \| REFUSED \| action=<a> \| …` plus `recovery: python -m os_organism.persistence recover --db <db>`, DB not bootable (exit 1), nothing written. |
| `release-identity` | Read `release.json` beside the executing code. OK line `release \| OK \| tag=… \| commit=… \| rehearsal=<bool> \| root=… \| production=<bool>` (exit 0; `production` = `is_production_root()`, so it also resolves the state root); DEV line on a checkout (exit 0); INVALID line on stderr (exit 1). Touches no DB. The boot runs it before START/RESTART takes the lock (`EC/bootstrap` `probes.check_release_identity`, prefix `release \| OK \|`) and for the pane label (`production=True` → `PROD`, else `rehearsal=True` → `REHEARSAL`, else `DEV <root folder>`). |
| `release-preview --outgoing-root <dir> [--instance-dir <dir>]` | Candidate's store-free preview before STOP. Exit 0 / 1 BLOCK / 3 refused. |
| `release-rehearse --receipt <file> --outgoing-root <dir> --scratch-dir <dir> [--instance-dir <dir>]` | Candidate's final rehearsal over the receipt's snapshots. Exit 0 / 1 BLOCK / 3 refused. |
| `release-receipt-check --receipt <file> --rehearsal-result <file>` | Candidate's proof that the receipt carries the rehearsal's records and approvals unchanged. Exit 0 / 1 mismatch / 3 refused. |
| `release-build --release-lock <token>` | The release flow's one productive migration, before SWITCH (*Release build*). Exit 0 `COMPLETE`; 1 refused or failed. |
| `lane-provision --machine-config <absolute-dir> [--dry-run] [--reset-state]` | Build or resume the four stores of the lane this code runs from (*Lane provision*); `--reset-state` replaces Registry and Governance (*Lane state reset*). Exit 0 COMPLETE or refusal-free dry run, 1 refusal or failed step, 2 usage. |
| `resilience-policy-check [--policy-path PATH]` | Validate the MK resilience policy. Exit 0 valid, 3 fallback. |

Exit codes: `0` success, `1` operational failure or a productive-state refusal, `2` usage error, `3` resilience-policy fallback (`preflight` live, `resilience-policy-check`) or a refused release command (`release-preview`, `release-rehearse`, `release-receipt-check`).

**Productive-state guard (`cli.admission_refusal`).** One check in `main()` after parsing, before any handler: `state_root.admit_state_path` (the predicate every framework open applies) over every store path the command may open (`touched_store_paths`): the `--db` spec, or every registered DB when the command takes none (`status`, `stamp`, `preflight`, `lane-provision`); the registry when a governance DB is in scope (its semantic gate reads it); the `restore --snapshot` file. A refusal prints `<command> | REFUSED | <code> | <path> <detail>` to stderr, exit 1; no handler runs, nothing is touched (not even preflight's manifest check). Codes:
- `NOT_PRODUCTION_ROOT`: invalid marker (still marks); executing code not the active production release; a marked root that is not this release's configured state root;
- `GENERATION_FROZEN` / `GENERATION_INCOMPLETE` / `FOREIGN_GENERATION` (*Store generations*);
- `UNMARKED_PRODUCTION_ROOT`: an unmarked path inside the active release's own configured state root while `productive_root_problem()` names a problem (so `status` gives no `migrate up` advice and `migrate up` creates nothing there). A failure while judging refuses.
- An admitted store a handler finds absent: `<command> | REFUSED | STORE_MISSING | <path> <detail>`, exit 1. A marked store is created only by a qualified recovery's own replacement path; `migrate up` creates only unmarked stores.

Nothing is cached. An unmarked path outside the active release's configured state root is development state.

| Commands | Guard |
|---|---|
| `status`, `migrate up`, `adopt`, `seed`, `stamp`, `export-baseline`, `recover`, `preflight`, `snapshot`, `restore` (each incl. `--dry-run`), `lane-provision` | guarded |
| `release-identity`, `resilience-policy-check`, `release-preview`, `release-rehearse`, `release-receipt-check` | not guarded: no live store opened (release trees, instance files, receipts and snapshots are read as files; the rehearsal opens only its scratch copies) |
| `release-build` | admitted only by its own build context (`generation_build`) |

The read paths are guarded because none is write-free: `connect_read` is a plain `sqlite3.connect` (no `mode=ro`); the last connection to a WAL DB folds the `-wal` and deletes the sidecars, and an unmarked missing file is created (*Connection Helpers*). On Windows a store at rest with sidecars is diagnosed from a copy (*Startup diagnosis*).

Library calls outside the CLI meet the same admission at every framework open (`_db._open`). `MigrationRunner.migrate_up` on a marked path reads its pending work from a byte copy and applies nothing without a `MigrationAuthority` (re-checked before the hook): only a release's `release-build` migrates a productive store.

### Library

```python
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.bootstrap import check, BootstrapState
from os_organism.persistence.adopt import adopt
from os_organism.persistence.seed import apply_seeds
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.recovery import restore_from_snapshot, RestoreReport, RestoreRefused
from os_organism.persistence.lane_reference import load_lane_reference, LaneReference, LaneReferenceRefused
from os_organism.persistence.lane_provision import plan_lane_state, apply_lane_state, LanePlan, LaneStateRefused, LaneApplyRefused
from os_organism.persistence.lane_reset import plan_lane_reset, reset_lane_state, LaneResetPlan, LaneResetRefused
from os_organism.persistence.store_compare import compare_stores, ChangeDeclaration, DeclaredChange, StoreCompareRefused
from os_organism.persistence.migration_rehearsal import rehearse_release, ReleaseRehearsal, rehearse_store, rehearse_role, prepare_rehearsal, apply_rehearsal, inspect_rehearsal, load_declarations, record_digest, RehearsalRefused
from os_organism.persistence.migration_admission import pending_from_copy, authorize_build_migration, authorize_qualified_recovery, MigrationAuthority, RecoveryAuthority, AdmissionRefused
from os_organism.persistence.reference_intake import diff_reference, diff_authz, judge_store, typed_equal, read_topology_inputs, read_placement_inputs, introduced_without_role, add_governance_client, add_registry_profile, ReferenceDiff, RoleVerdicts, Verdict, ReferenceRefused
```

### Lane reference (`lane_reference.load_lane_reference`)

`load_lane_reference(repo_root, machine_config_root, lane_root) -> LaneReference` composes a dev lane's provisioning input in memory: the tracked roster (`MK/governance/seeds/governance_baseline.json`, `EC/registry/seeds/registry_baseline.json`, `MK/governance/authz_manifest.json`) plus the machine input in `machine_config_root` (`client_topology.local.json`: `client_id`, `workspace_root`, `bindings[]`; `registry_placement.local.json`: the six seedable-local keys per profile). It opens no store, writes no file. Its per-entry rules are public (`compose_topology_client`, `check_placement_entry`, `compose_registry_row`, `check_row_generatable`, `read_topology_file`, `read_placement_file`); the lane runs them for every entry, `reference_intake` for introduced ones only. File-only loaders for `reference_intake`: `load_reference_baseline(tree_root, source)` (`GOVERNANCE_SOURCE`, `REGISTRY_SOURCE`; the owner directory located through the tree's own layout, `state_root.tree_layout`) validates one baseline against that tree's own migrations and classification manifest and returns a `ReferenceBaseline` (rows, public/local columns, the ID table's `column_classes`, the parsed manifest); `load_reference_manifest(tree_root)` loads that tree's authz manifest. Both refuse `SOURCE_NOT_READY`.

`LaneReference` (frozen): `governance_schema_version`, `registry_schema_version`, `client_ids`, `profile_ids`, `topology` (MK `ClientTopology`: roster fields from the baseline, workspace root and bindings from the machine file), `topology_plan` (MK `build_topology_plan`), `registry_rows` (`RuntimeInstance`: baseline row + placement + one synthesized `last_updated`/`registered_at`), `authz_manifest`, `topology_target` (`resolve_topology_path()`).

Every refusal raises `LaneReferenceRefused(code, subject, detail)`; the first stops it:

| Code | Refused when | Owner check reused |
|---|---|---|
| `SOURCE_NOT_READY` | a baseline's role/owner, schema version (vs. `expected_version`), table or column set (vs. the seedable-public set of its classification manifest) is off; the authz manifest does not load | `expected_version`, `classification.load_manifest`, MK `authz_manifest.load_manifest` |
| `LANE_ROOT_MISMATCH` | `repo_root`, `lane_root` and the executing code root are not one canonical directory | `state_root.release_manifest_path` |
| `TOPOLOGY_TARGET_OUTSIDE_LANE` | the MK topology path (incl. `OS_ORGANISM_INSTANCE_DIR`) lies outside the lane, or the override is invalid | MK `resolve_topology_path` |
| `MACHINE_CONFIG_NOT_ABSOLUTE` / `_MISSING` / `_INSIDE_LANE` | the machine root is relative, absent (or a machine file is), or inside the lane | — |
| `MACHINE_CONFIG_IN_GIT_WORKTREE` / `_PRODUCTION_ROOT` / `_STATE_ROOT` | the machine root is in a checkout, in a production root (itself or an ancestor), or under a productive marker | `dev_checkout_refusal`, `is_production_root`, `productive_marker` (probed on a child) |
| `MACHINE_INPUT_MALFORMED` | a machine file is not JSON or has a wrong type | — |
| `TOPOLOGY_CLIENT_SET_MISMATCH` / `_UNKNOWN_KEY` / `_ROSTER_CONFLICT` | the client set is not the active roster; a key is unknown (`client_kind`, `display_name`, `description`, `visible_in_ui` accepted only when equal to the roster) | — |
| `TOPOLOGY_INVALID_BINDING` | a binding's kind/status is not an MK enum, its value is invalid, or the client fails the create invariant | MK `BindingKind`, `LifecycleStatus`, `is_valid_binding_value`, `check_atomic_create_invariant` |
| `PLACEMENT_UNKNOWN_PROFILE` / `_MISSING_PROFILE` / `_UNKNOWN_KEY` / `_MISSING_KEY` | placement ids or keys differ from the baseline profiles and the seedable-local set | EC classification manifest |
| `AUTHZ_REQUIRED_CLIENT_MISSING` | a manifest role with `required: true` has no active roster client | the manifest's `required` field |
| `AUTHZ_CONFLICT` / `AUTHZ_FLAG_WITHOUT_ROLE` | a roster flag contradicts the plan's grant intent, or is set for a client the plan writes nothing for | MK `build_topology_plan` (`grants`) |
| `PROFILE_CLIENT_NOT_ACTIVE` | a profile's `client_id` is not an active roster client | — |
| `REGISTRY_ROW_INVALID` / `CONTAINER_NAME_COLLISION` / `NOT_GENERATABLE` | the composed row fails the write model, collides on `container_name`, or would not generate | EC `InstanceWriteModel`, `container_name_collisions`, `check_generatable` |

With `OS_ORGANISM_INSTANCE_DIR` unset the topology target is `<LaneRoot>\os_organism\MK\governance\config\client_topology.local.json`.

### Lane state plan (`lane_provision.plan_lane_state`)

`plan_lane_state(lane_root, reference) -> LanePlan` classifies a dev lane's four stores without writing the lane. Order: the state root (`resolve_state_root(bundle_root=<lane_root>\os_organism)`, resolved); a scratch directory (`tempfile.mkdtemp`) that must lie outside the lane; `recovery.held_by_a_process` on every store file and sidecar (`-wal`, `-shm`, `-journal`); byte copies of each store with its sidecars into scratch; every reader opens only the copies (the only other lane read is the topology file, through MK `load_client_topology`). Scratch is removed on return.

Per store, `startup_integrity.classify` on the copy decides schema, damage and identity; the identity origin is the stamp's `created_from` (`identity.read_identity_origin`). "Nothing beyond the seed" compares the copy's domain-table keys with a scratch `migrate_up` (+ `apply_seeds` for governance) of the same spec.

| Class | When | Steps |
|---|---|---|
| `EMPTY` | all four stores absent or without schema | migrate, governance seed, stamp, topology file, apply topology, registry import |
| `PARTIAL` | the registry has no rows and every existing store is this command's own unfinished build: stamped with origin `lane-provision`, or unstamped with nothing beyond its seed rows | the subset still to run, same order (seed only for a governance store with no domain rows, stamp only for unstamped stores, topology file only when absent) |
| `COMPLETE` | the registry has rows; all four stores at code schema and stamped (any origin); the governance semantic family passes; every registry row passes the EC write model and generator | none |

`LanePlan` (frozen): `lane_class`, `lane_root`, `state_root`, `stores` (`StoreFinding`: `role`, `db_path`, `present`, `schema_ok`, `current_version`, `expected_version`, `stamped`, `origin`, `domain_rows`, `seed_only`), `registry_rows`, `topology_target`, `topology_file` (`absent` / `equal`; `not_compared` for COMPLETE), `steps` (`LaneStep(kind, targets)`). COMPLETE is not compared with the reference's rows.

`LaneStateRefused(code, subject, detail)`, first one stops it:

| Code | Refused when | Owner check reused |
|---|---|---|
| `STATE_ROOT_OUTSIDE_LANE` | the resolved state root is not inside `lane_root` | `config.loader` via `resolve_state_root` |
| `STATE_ROOT_PRODUCTIVE` | the state root carries, or lies under, a productive marker | `productive_marker` (probed on a child) |
| `SCRATCH_INSIDE_LANE` | the scratch directory would lie inside the lane | — |
| `STORE_HELD` | a store file or sidecar is held by a process | `recovery.held_by_a_process` |
| `STORE_NEEDS_MIGRATION` / `STORE_NEWER_THAN_CODE` | `schema_drift` below / above the code's version | `classify` |
| `STORE_DAMAGED` | `file_header_corruption` | `classify` (`integrity_check`) |
| `STORE_FOREIGN_IDENTITY` | `non_authoritative_db` (stamp names another role or owner) | `classify` (`identity.verify_identity`) |
| `TOPOLOGY_FILE_MISMATCH` | EMPTY or PARTIAL, and the existing topology file does not load or differs from `reference.topology` | MK `load_client_topology` |
| `REGISTRY_NOT_COMPLETE` | the registry has rows, but a store is absent or unstamped, the semantic family finds a fault or cannot run, or a row fails | MK `RequiredRowCheck`, `ReconstructionDriftCheck`, `GrantsShapeCheck`, EC `CrossDbReferenceCheck` (through `classify`, `cli._startup_semantic`); EC `InstanceWriteModel`, `check_generatable` |
| `STATE_UNCLASSIFIED` | anything else: a registry without rows beside a store that is not this command's own build, a stamped governance store without its seed row, `needs_adoption`, an unresolvable state root, a failed copy | — |

Limits: Assessment is judged with persistence checks only. The held probe is side-effect free on Windows only (exclusive `CreateFileW`); on POSIX it opens the store with SQLite (`BEGIN EXCLUSIVE`, whose close can fold its WAL) and does not probe `-wal`/`-shm`.

### Lane state apply (`lane_provision.apply_lane_state`)

`apply_lane_state(plan, reference) -> LaneApplyResult`:

1. Re-plan; a different class or step list refuses `PLAN_CHANGED`. COMPLETE returns NOOP, writes nothing.
2. Serialize `reference.topology`, write it to scratch, read it back through MK `load_client_topology` and compare `(version, clients)`: mismatch → `TOPOLOGY_ROUNDTRIP_MISMATCH` before any database change.
3. `held_by_a_process` on every store file and sidecar again.
4. The plan's steps, in order, through the owners' writers:

| Step | Writer |
|---|---|
| `migrate` | `MigrationRunner(path, spec.migrations_dir).migrate_up()` (Assessment included) |
| `governance_seed` | `apply_seeds(..., force=False)` |
| `stamp` | `identity.stamp_identity(..., created_from="lane-provision")` |
| `topology_file` | atomic write (temp + `os.replace`) at `reference.topology_target`, read back and compared as in 2 |
| `apply_topology` | MK `apply_topology(reference.topology, store=MKStore, tooling=GovernanceTooling, manifest=<reference manifest>, reset_grants=True)` |
| `registry_import` | `RegistryTooling(RegistryStore, mk_store=MKStore(governance), reconcile_hook=None, snapshot_hook=make_auto_snapshot_hook("registry", path)).import_instances(reference.registry_rows, clear_first=True)` |

5. Re-plan: anything but COMPLETE refuses `NOT_COMPLETE_AFTER_APPLY`.

Apply never rewrites an existing topology file (only `--reset-state` moves it aside): equal → no `topology_file` step; different → the plan refuses `TOPOLOGY_FILE_MISMATCH`.

Resume rule: a failing writer refuses `STEP_FAILED` (`LaneApplyRefused.step`, `subject` = store). No rollback, no cleanup. Every step boundary leaves a state the planner classifies PARTIAL, so the next run does only the remaining steps (`apply_topology` and `registry_import` are always planned for PARTIAL; `reset_grants=True` and `clear_first=True` make them repeatable). `LaneApplyResult` (frozen): `initial_class`, `steps_run`, `final`, `noop`. `max_lines`/`max_bytes` are per-instance operating values, not provisioned.

### Lane provision (`cli lane-provision`)

`<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence lane-provision --machine-config <absolute-dir> [--dry-run]` (only other option: `--reset-state`; there is no `--force`).

The lane is the executing code root, `state_root.release_manifest_path().parent`; no environment variable or flag selects it. The handler runs `load_lane_reference(lane, <machine-config>, lane)` → `plan_lane_state` → (`--dry-run`: print, stop) → `apply_lane_state`, with no rule of its own; the productive-state guard runs before it.

```
lane-provision | PLAN | <EMPTY|PARTIAL|COMPLETE> | lane=<LaneRoot>
lane-provision | STEP | <kind> | <target>, <target>        (one per due step, in order)
lane-provision | DRY-RUN | nothing written                 (--dry-run only)
lane-provision | APPLIED | <built|resumed|noop> | COMPLETE   (built: from EMPTY; resumed: from PARTIAL; noop: COMPLETE before)
lane-provision | REFUSED | <code>[ | step=<kind>] | <subject> | <detail>     (stderr)
```

`<code>` is the `LaneRefusal`, `LaneStateRefusal` or `LaneApplyRefusal` value; `step=` appears for `STEP_FAILED`. No file contents are printed. Exit `0` APPLIED or refusal-free DRY-RUN, `1` any REFUSED, `2` usage.

It never touches production or another lane: the lane reference refuses a lane root other than the executing code root and a machine-config directory inside the lane, in a Git worktree or under a production root; the plan refuses a state root outside the lane or under a productive marker, before anything is written.

### Lane state reset (`lane-provision --reset-state`; `lane_reset`)

`<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence lane-provision --machine-config <absolute-dir> --reset-state [--dry-run]` replaces **Registry and Governance** of the executing lane and rebuilds them through `apply_lane_state`. Access, Assessment and logs are only read (copied for judging); the topology file is rewritten only here. No `--force`, no rollback; persistence verifies no service stop — **stop the lane first** (`<LaneRoot>\bin\os.cmd stop`).

`plan_lane_reset(lane_root, reference) -> LaneResetPlan` is the write-free preview: `replaced` (registry, governance: `role`, `db_path`, `present`), `kept` (access, assessment), `topology_target` / `topology_present`, current `client_ids` (inactive included) and `profile_ids`, `dropped_client_ids` / `dropped_profile_ids` (current minus the reference's), `rebuild_steps`, `refusals`, `confirmation` (`RESET <lane root folder name>`). It raises `LaneStateRefused` when it cannot judge the lane (root, scratch, `STORE_HELD`, a damaged / drifted / foreign Registry or Governance).

`reset_lane_state(plan, reference, *, confirmation) -> LaneResetResult` (`pre_reset`, `topology_aside`, `applied`, `post_reset`, `prune_failed`):

1. Re-plan: the first listed refusal raises; a lane that differs from the preview (stores present, topology file, ID sets, rebuild steps) is `RESET_STATE_CHANGED`.
2. `confirmation` must equal `plan.confirmation` exactly (case-sensitive), else `RESET_NOT_CONFIRMED`. **Nothing is changed up to here.**
3. `pre_reset` snapshots, Registry then Governance (present stores), through `snapshot_producer.produce_validated_snapshot`.
4. The topology file is moved aside as `<name>.pre-reset.<UTC %Y%m%dT%H%M%SZ>` (`os.rename`, never overwrites).
5. Registry, then Governance: the store file is removed first — Windows refuses the removal while any connection holds it, so **the removal is the exclusivity gate** — then its `-wal`/`-shm` (`_db.remove_wal_sidecars`); a sidecar left behind refuses.
6. `plan_lane_state` must be PARTIAL with exactly `RESET_REBUILD_STEPS` (migrate governance+registry, governance_seed, stamp governance+registry, topology_file, apply_topology, registry_import); then `apply_lane_state` runs.
7. `post_reset` snapshots, Registry then Governance, each of which must be recovery's first candidate (`scan_restore_candidates` + `first_valid`).

**Recovery order.** Recovery restores the lexicographically last valid snapshot name (`<stem>.<UTC second>.v<n>.<tag>.snapshot.db`); inside one second `pre_reset` sorts after `post_reset`. A `post_reset` snapshot that is not the first candidate is deleted and taken again after 0.5 s (at most 12 attempts, else `RESET_RECOVERY_ORDER`); a name already taken in this second is likewise retaken. The `pre_reset` snapshots stay.

**Retention.** Newest 10 `pre_reset` and 10 `post_reset` snapshots per store (the snapshot primitive's per-tag default) and, after a successful reset, the newest 10 `.pre-reset.<ts>` topology files (`TOPOLOGY_ASIDE_KEEP`); an older one that cannot be removed leaves the reset COMPLETE, logs a warning and is named in `prune_failed`.

| Code | When | Changed so far |
|---|---|---|
| `RESET_DROPS_CLIENT` / `RESET_DROPS_PROFILE` | a current client ID (inactive included) / profile ID is not in the lane reference | nothing |
| `RESET_REBUILD_NOT_OWN` | `plan_lane_state` on a scratch copy without Registry and Governance is refused or not PARTIAL with exactly the rebuild steps: a kept store is not this command's own build; the text points to *Lane state rebuild* | nothing |
| `RESET_STORE_UNSTAMPED` | a replaced store has no identity stamp (its snapshot could not be restored) | nothing |
| `RESET_STORE_LEFTOVER` | a `-journal` beside a replaced store, or a sidecar without its store | nothing |
| `STORE_HELD` (`LaneStateRefused`) | a process holds a store file or sidecar at the preview or the re-plan | nothing |
| `RESET_STATE_CHANGED` | the lane differs from the preview; or after the removal it does not plan the rebuild | nothing / restore points |
| `RESET_NOT_CONFIRMED` | the typed line is not the confirmation (no input = `""`) | nothing |
| `RESET_SNAPSHOT_FAILED` | no verified `pre_reset` (nothing removed) or `post_reset` snapshot | restore points |
| `RESET_STORE_HELD` | a store's removal failed because the file is held | restore points; Registry possibly removed |
| `RESET_STEP_FAILED` | moving the topology file, a sidecar removal, or `apply_lane_state` failed (apply's code in the detail) | restore points |
| `RESET_RECOVERY_ORDER` | a `post_reset` snapshot never became recovery's first candidate | the rebuilt lane is COMPLETE |

`LaneResetRefused.restore_points` = the `pre_reset` snapshots and the moved-aside topology file written before the stop; the CLI prints one `RESTORE-POINT` line each.

**After a stop.** Every stop leaves a state a repeated `--reset-state` proceeds from (absent stores need no snapshot and are not removed again; an absent topology file is not moved), or a named refusal with the restore points intact. After a removal a plain `lane-provision` resumes the rebuild (PARTIAL). **Restore path** (attended): `<LaneRoot>\.venv\Scripts\python.exe -m os_organism.persistence restore --db registry|governance --snapshot <pre_reset path>` (works on an absent live store whose store directory exists; `restore` never creates the directory), and copy the `.pre-reset.<ts>` topology file back over the live name.

```
lane-provision | RESET-PLAN | lane=<LaneRoot>
lane-provision | REPLACE | registry | <path> | present|absent
lane-provision | REPLACE | governance | <path> | present|absent
lane-provision | REPLACE | topology | <path> | moved aside as .pre-reset.<UTC time>|absent
lane-provision | KEEP | access, assessment
lane-provision | DROPPED | clients | <ids>|none
lane-provision | DROPPED | profiles | <ids>|none
lane-provision | STEP | <kind> | <targets>                  (the rebuild steps)
lane-provision | NOTE | stop this lane first (os stop)
lane-provision | DRY-RUN | nothing written                 (--dry-run: stop here, exit 0)
lane-provision | CONFIRM | type 'RESET <lane folder>' to replace Registry and Governance:
lane-provision | SNAPSHOT | pre_reset | <path>
lane-provision | MOVED | topology | <aside path>
lane-provision | APPLIED | reset | COMPLETE
lane-provision | SNAPSHOT | post_reset | <path>
lane-provision | REFUSED | <code> | <subject> | <detail>     (stderr)
lane-provision | RESTORE-POINT | <path>                    (stderr)
```

Exit `0` COMPLETE or a refusal-free dry run; `1` any refusal (a preview refusal prints after the preview, also with `--dry-run`); `2` usage. The confirmation is one line from stdin (`input()`); end of input or unreadable stdin is `""`, i.e. cancelled.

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

A productive store is migrated **only by a release, in the candidate's own store generation, before the cut-over**. Nothing else migrates it: `migrate up` refuses pending work (`RELEASE_MIGRATION_REQUIRED`), `MigrationRunner` applies nothing on a marked path without a `MigrationAuthority`, `preflight` and the boot never migrate (an outdated productive store plans MIGRATE with the release instruction, `state_root.PRODUCTIVE_RELEASE_INSTRUCTION`), and after SWITCH no store is migrated. The flow is `tools/release/release-flow.ps1` (operator procedure: `tools/release/README.md`, *release: the host entry*); the store-related legs in order:

| # | Leg (runs on) | What happens to stores | Ends the release when |
|---|---|---|---|
| 1 | capability check | the candidate must carry `tools\release\store-generations.v1` | not capable: refused before anything is stopped |
| 2 | `release-preview` (candidate, before the confirmation) | none; trees and instance files read as files | BLOCK or refused: nothing is stopped |
| 3 | `snapshot --db <n>` per store (outgoing release, after STOP and the quiet check) | one restore-eligible snapshot per store, integrity-verified, recorded in the receipt's `snapshots[]` (phase SNAPSHOTTED) | a snapshot fails |
| 4 | freeze | the outgoing generation (`<release id>` or `base`) gets its freeze record `<ProdRoot>\release-ops\generation-frozen\<id>.json`; its files are held read-only until the cut-over call | — |
| 5 | `release-rehearse` (candidate) | migrations and reference ADDs on scratch copies of the receipt's snapshots; per required approval one y/n question; records and accepted approvals written to the receipt by the flow (phase REHEARSED) | exit 3 or BLOCK: FAILED_AFTER_STOP; a declined approval: CANCELLED; nothing switched |
| 6 | `release-receipt-check` (candidate) | none | a mismatch or refusal: FAILED_AFTER_STOP |
| 7 | `release-build --release-lock <token>` (candidate, direct child of the flow's pwsh; phase BUILDING) | a stale generation of this id is removed first; then the eight build steps into `<state root>\generations\<tag>`: copy from the frozen source, **one `authorize_build_migration` for all roles**, migrations, Governance ADDs, Registry ADDs, conformity, snapshots, COMPLETE (*Release build*) | a refusal or failed step: the target stays BUILDING (no active release opens it), FAILED_AFTER_STOP, nothing switched |
| 8 | proof (flow, candidate's `store_generation`) | build integrity + validity of the new generation (phase BUILT); the outgoing generation still equals its freeze record | any finding: FAILED_AFTER_STOP |
| 9 | cut-over (`activate.ps1`) | none; the new release opens only its own generation | — |

Consequences:
- The outgoing generation is never written by a release; it stays as frozen. The way back is a switch-back to the outgoing release on its untouched generation (`tools/release/README.md`, *The way back*); no store restore is part of it.
- Admission binds the build to the rehearsal: the lock (`pid` = parent, token), the receipt (`phase` BUILDING, snapshots, records, approvals) and an equivalence of each mutated store's copy with its snapshot (*Migration admission*). A store that changed since its snapshot refuses all roles (`LIVE_SNAPSHOT_DIFFERENT`).
- Every new migration needs its owner declaration in `<migrations_dir>/rehearsal_declarations.py`; the preview blocks one without (`MIGRATION_UNDECLARED`).
- A missing productive store is not a migration case: `recover --db <n>` (roles with an arm) or `restore --db <n> --snapshot <path>` (*Qualified recovery*).

### Store comparison (`store_compare.compare_stores`)

`compare_stores(before, after, declaration=ChangeDeclaration(), *, example_cap=5) -> dict` checks what a migration of a scratch store copy preserved. Both files are opened read-only (`mode=ro`, one read transaction each); nothing is written. The report is deterministic JSON: `verdict`, both sides' path, `encoding`, `user_version`, `application_id`, `counts`, `findings`, `changes` (one per declared change), `tables` (`disposition`, stable `key`, row counts).

| Rule | Behaviour |
|---|---|
| Default | Every undeclared table and schema object is PRESERVE; any difference is a finding; any finding is `BLOCK`. Findings name code, object and column; examples carry real values, capped per finding at `example_cap` (text/blob rendered to 512 characters). |
| Rows | Matched on a stable key: a primary key with NOT NULL columns or a single `INTEGER PRIMARY KEY`, else the narrowest non-partial UNIQUE index over NOT NULL columns; never the implicit rowid. A keyless table, or a key that is not unique, is compared as a multiset of complete rows. |
| Values | Storage class plus exact payload: `1`, `1.0` and `'1'` differ; reals bit-exact; text and blob as bytes. |
| Schema | Exact stored SQL of every table, index, view and trigger, plus each table's columns, foreign keys and index columns/flags; `encoding`, `user_version`, `application_id`. `sqlite_stat*` ignored; `sqlite_sequence` compared per table. A virtual table is `UNSUPPORTED_OBJECT` (BLOCK). |
| `_schema_version` | Append-only unless declared: existing rows preserved, added rows above the highest before (`SCHEMA_VERSION_NOT_APPENDED`). |
| Declared change | `DeclaredChange(objects, assertion, reason, intentional_loss)` names `sqlite_master` objects (a table covers its columns, rows, foreign keys, `sqlite_sequence` row and automatic indexes; named indexes, views and triggers by name). Exempt from PRESERVE only when `assertion(before_conn, after_conn)` returns no violations. `DECLARED_WITHOUT_ASSERTION`, `ASSERTION_VIOLATED`, `ASSERTION_FAILED`, `DECLARED_OBJECT_UNKNOWN` are BLOCK. |
| Loss | Rows removed, non-NULL values of dropped columns/tables, values overwritten by NULL, per change. Loss without `intentional_loss` is `UNDECLARED_LOSS` (BLOCK); measured loss in an `intentional_loss` change makes the verdict `LOSS_CONSENT_REQUIRED` (consent is decided elsewhere). |

`StoreCompareRefused.code`, before any open: `STORE_PRODUCTIVE` (a `productive_marker` above either path, valid or not), `STORE_NOT_A_FILE`, `SAME_STORE_FILE`, `DECLARATION_INVALID` (empty objects, an object declared twice, a non-callable assertion). A read-only open of a WAL file may leave empty `-wal`/`-shm` beside the scratch copy. Public schema readers for a reader with its own read-only connection (Epoptis `database_reporting`): `schema_objects(conn)`, `object_alteration(before, after)`, `DATABASE_PROPERTIES`, `SEQUENCE_TABLE`.

### Migration rehearsal (`migration_rehearsal.rehearse_store`)

`rehearse_store(spec, snapshot, expected_sha256, scratch_dir, *, example_cap=5, keep_scratch=False) -> dict` rehearses one store's pending migrations on a snapshot copy and returns a verdict record; `rehearse_role(role, ...)` does the same for a registry role. Both refuse Governance and Registry (`REFERENCE_ROLE_REQUIRES_RELEASE`): those carry a reference artifact and are rehearsed only by `rehearse_release`.

| Step | Behaviour |
|---|---|
| `prepare_rehearsal` | Byte-copies the snapshot into the new directory `<scratch_dir>/rehearsal-<spec.name>/` as `reference.db` (pristine) and `working.db`, hashing while reading. The source is only read as bytes (never opened with SQLite), so a snapshot under a productive marker may be named. On `working.db`: `integrity_check`, `identity.verify_identity`, `applied_schema_version`. |
| `apply_rehearsal` | Pending migrations on `working.db` only, one `MigrationRunner.migrate_up(target=v)` per version, no snapshot hook. Records `version`, `file`, `sha256`, `status` (`applied`/`failed`/`not_run`, `error`). After each step it folds the WAL and keeps `after-<v>.db`. The first failure stops (`MIGRATION_FAILED`); a migration file whose bytes change during its step is `MIGRATION_FILE_CHANGED`. |
| `inspect_rehearsal(applied, declarations, *, example_cap=5, reference=None, state=None, migrated=None, extra_reasons=())` | On `working.db`: `integrity_check`, `foreign_key_check`, schema version = `expected_version(spec)`. Then `compare_stores(before, after, <that migration's declaration>)` per applied step; with nothing pending, `reference.db` vs `working.db`. `migrated` (a copy right after the migrations) stands in for `working.db`, so a later reference step is never judged as a migration. Any failed check, BLOCK comparison or `extra_reasons` entry is BLOCK; LOSS_CONSENT_REQUIRED passes through. |

**Declarations.** An owner declares a migration's intended change in `<migrations_dir>/rehearsal_declarations.py`: `DECLARATIONS = {version: DeclaredChange | (DeclaredChange, ...)}`. Runner discovery reads only `NNN_<desc>.sql`. A migration without an entry may change nothing but `_schema_version`. `load_declarations` executes the file from the bytes it hashes, writes no bytecode, runs in the caller's interpreter (assertions use stdlib and `os_organism.persistence` only). An unloadable file, a missing `DECLARATIONS`, a version without a migration file, or a value that is not a `DeclaredChange` is `DECLARATION_INVALID`.

**Record** (`record_version` 2, JSON, no path and no time):
- `role`, `store` {db_role, schema_owner}; `source` {file, sha256, bytes, schema_version}
- `candidate`: `{kind: release, commit, tag, rehearsal}` from `release_identity()`, or `{kind: dev}`
- `declarations` {file, sha256}, `migrations[]`, `apply_error`, `from_version`, `to_version`, `checks[]`
- `comparisons[]` {version, verdict, findings [code, object, column, count], changes [objects, assertion, blocked, intentional_loss, loss]}
- `state`: `MUTATED` (a migration is pending, or an ADD applies), `DEPENDENCY` (no own change, but its data is a precondition of another role's ADD: Governance when Registry ADDs profiles), `OBSERVED`
- `reference`: `null` for Access and Assessment; never `null` for Governance and Registry
- `approvals_required[]`, each on its own: `CONFLICT_EXCEPTION` {kind, db, id, fields, differences_digest, proof}; `INTENTIONAL_LOSS` {kind, db, version, objects, loss {rows_removed, dropped_non_null_values, values_overwritten_by_null}}
- `verdict` `PASS | BLOCK | APPROVAL_REQUIRED`, `reasons[]`: BLOCK with any reason (an approval never overrides it), else APPROVAL_REQUIRED while `approvals_required` is non-empty, else PASS
- `record_digest`: sha256 over the canonical JSON (sorted keys, compact) of every other field (`record_digest(record)`)

The module persists nothing; the rehearsal directory is removed unless `keep_scratch`.

`RehearsalRefused.code`, before any migration, rehearsal directory removed: `SOURCE_NOT_A_FILE`, `SOURCE_HASH_MISMATCH`; `SCRATCH_PRODUCTIVE` (probed on a child), `SCRATCH_IN_CODE_ROOT`, `SCRATCH_OCCUPIED`; `COPY_DAMAGED`, `COPY_IDENTITY`, `COPY_NO_SCHEMA_VERSION`; `DECLARATION_INVALID`, `CANDIDATE_IDENTITY_INVALID`; `REFERENCE_ROLE_REQUIRES_RELEASE`, `REFERENCE_ROLES_MISSING` (`rehearse_release` without both reference roles).

### Release rehearsal (`migration_rehearsal.rehearse_release`)

`rehearse_release(snapshots, scratch_dir, *, outgoing_root, candidate_root, instance_dir, governance_tooling, registry_tooling, actor="release-rehearsal", specs=None, example_cap=5, keep_scratch=False) -> ReleaseRehearsal` rehearses one release over every role in `snapshots` (`{role: (snapshot, sha256)}`, Governance and Registry required). `governance_tooling(<governance copy>)` returns a `GovernanceTooling`; `registry_tooling(<registry copy>, <governance copy>)` is a context manager yielding a `RegistryTooling` whose MK store reads that Governance copy (`reconcile_hook=None`). Both are caller-supplied (`reference_intake.REHEARSAL_TOOLINGS`).

1. Every role: `prepare_rehearsal`, `apply_rehearsal`; the migrated Governance and Registry copies are kept as `migrated.db`.
2. Governance reference step on the working copy: `diff_reference` (unchanged → judges nothing), `judge_store`, then for the ADD IDs: `introduced_without_role` (any → `AUTHZ_ROLE_MISSING`, before anything is read or written; an introduced ID already in production is NOOP), `read_topology_inputs`, each `ADD` through `add_governance_client`.
3. Registry: `diff_reference`, `judge_store`, then (unless Governance is BLOCK → `GOVERNANCE_BLOCKED`) `read_placement_inputs` for the ADD IDs and each `ADD` through `add_registry_profile` (its client check sees the Governance ADDs).
4. After a role's ADDs: the store checks of `inspect_rehearsal`; `compare_stores(migrated.db, working.db)` with one declared change over the ADD tables (Governance `clients`, `client_bindings`; Registry `runtime_instances`) whose assertion holds only if every existing row is unchanged, every new row belongs to an added ID and every added ID has its row (else `REFERENCE_COMPARISON_BLOCK` / `_REFUSED`); a second `judge_store` in which every former ADD is NOOP (else `REPLAY_NOT_NOOP`).

A `ReferenceRefused` records its code as the reason; BLOCK records `REFERENCE_INTRODUCED_DIFFERENT`. A CONFLICT is proven on the working copy under candidate code (`reference_intake.prove_conflict`): Governance asks MK `judge_client` with the client's role from the candidate `authz_manifest.json` (missing role or a flag the role does not permit is INCOMPATIBLE); Registry runs the EC write model, `check_generatable` and the container-name check on the stored row (`lane_reference.prove_registry_row`). **Conflict-exception topology rule** (Governance only, after the owner proof): approvable only when `<instance_dir>\client_topology.local.json` is readable, holds exactly one entry for the ID, and for every differing field that entry has the key with the value production keeps, same type (a stored integer `visible_in_ui` compares as boolean). Each failing field is a value-free finding `<field>: not declared (client_topology.local.json…)` with the reason. The start preflight's reconstruction (MK C3, also the build's conformity step) builds the row from the candidate reference and that topology, so an undeclared kept value would be refused there as drift. Not proven → `REFERENCE_CHANGED_DIFFERENT` (BLOCK); proven → the row is never written, its `ids` entry stays CONFLICT and one CONFLICT_EXCEPTION is required, `proof` `{owner: MK, check: judge_client, verdict: COMPATIBLE}` or `{owner: EC, checks: [InstanceWriteModel, check_generatable, container_name_collisions], verdict: PASS}`. Any reason makes the role BLOCK. A step after a blocked migration does not run (`skipped: MIGRATION_BLOCK`).

`ReleaseRehearsal`: `records` (one record per role, in `snapshots` order), `verdicts` (first judgement per reference role, operator output, outside every digest), `findings` (*Operator findings*), `verdict` (BLOCK if any role blocks, else APPROVAL_REQUIRED if any, else PASS).

**Reference block** (value-free: hashes, IDs, field names, verdicts, digests):
- `artifact` {outgoing_sha256, candidate_sha256, unchanged} (`null` if the diff was refused or did not run); `columns[]` {column, outgoing_class, candidate_class}
- `ids[]` {id, origin, verdict, code, differences_digest}
- `added[]`; `input_digest` (`entries_digest` of the entries used; `null` without ADDs); `comparison` (`null` without ADDs); `replay[]` {id, verdict}; `skipped`
- Governance: `manifest_sha256`; Registry: `governance_record_digest`, `dependencies[]` {profile_id, client_id, client_digest (sha256 of that client's public row in the Governance copy after the Governance ADDs)}
- `conflicts[]` {id, proven, findings}

### Migration admission (`migration_admission`)

Decides whether productive stores may be migrated or rebuilt; used by `MigrationRunner`, the build's step 4 and `recovery.execute_recovery_plan`. It never opens a live store: every store read is a byte copy (db plus `-wal`, never `-shm`) in a temp directory outside any productive marker. Inputs: `<ProdRoot>\release.lock`, the receipt that lock names, the executing code's identity (`ProdRoot = <identity>.root.parent.parent`), and for ADDs the instance directory (default `config.loader.resolve_instance_dir()`). It persists nothing.

| Function | Behaviour |
|---|---|
| `pending_from_copy(db_path, migrations_dir)` | `Pending(db_path, version, highest, versions)` from a copy. Absent or empty store → `STORE_MISSING`. A copy that does not read, has no schema version, or meets non-contiguous migrations → `PENDING_UNREADABLE`, never "no work". |
| `authorize_build_migration(specs, release_lock, identity, *, scratch_dir=None, instance_dir=None)` | `specs` = the build's target stores, `identity` = the building candidate's. All-or-nothing; returns `{role: MigrationAuthority}` for the **MUTATED** roles only; every refusal precedes any authority. (0) No token: nothing pending → `{}`, pending → `RELEASE_MIGRATION_REQUIRED`. (1) **Lock**: closed key set `pid, op, tag, host, started_at, token, attempt_id`; `op == "release"`; `tag` = identity tag; `token` = argument (a consistency binding, not a secret); `pid == os.getppid()`. (2) **Receipt** `<ProdRoot>\release-ops\<attempt_id>.json`: `receipt_version == 1`, same `attempt_id`, `tag`, `commit`, `phase` BUILDING, `snapshots[{db, path, sha256}]`, `rehearsals[{db, record}]`; `outgoing_release_id` (the outgoing release's directory id under `<ProdRoot>\releases\`) required when a reference artifact changed. No rehearsal and nothing pending → `{}`. (3) **Every marked role's record**: `record_version` 2, recomputed `record_digest`, `role`, `store`, `source.sha256` = the receipt's snapshot, `candidate` = `{kind: release, commit, tag, rehearsal: false}`, migration versions = pending, each file's `sha256` = disk, `declarations.sha256` = disk, `from_version` = live, `to_version` = code, verdict PASS without `approvals_required` or APPROVAL_REQUIRED with approvals and no reason (anything else refuses all); **approvals**: the receipt's `approvals[]` holds, per required approval, exactly one entry equal to `approval_entry(required, record, attempt_id, tag, commit)` (missing/deviating → `APPROVAL_MISSING`; unrequired or duplicate → `APPROVAL_NOT_REQUIRED`); a non-null block for Governance and Registry; `state` consistent; Registry's `governance_record_digest` = the Governance record. (4) **Trees**: for a reference role whose artifact changed, `diff_reference` over the outgoing and executing trees reproduces both sha256 (Governance also `manifest_sha256`). (5) **Targeted live re-check** for such a role that is not MUTATED: `judge_store` on a live copy reproduces the block's `ids`; each Registry dependency client not added by a non-MUTATED Governance has its live public-row digest = `client_digest` (`REFERENCE_LIVE_DIFFERENT`). Drift elsewhere in a role the release does not write is not examined. (6) **Inputs**: per role with ADDs, the input reader on the instance dir reproduces `input_digest` (`REFERENCE_INPUT_CHANGED`). (7) **Equivalence**: for every MUTATED role a copy of the snapshot (sha256 re-checked) and a copy of the store must `compare_stores` PASS with nothing declared; one difference refuses all roles. |
| `MigrationAuthority` | One per MUTATED role, bound to `db_path`, `versions` (possibly none), migration files + sha256, `attempt_id`, `record_digest`, lock pid/token, and for ADDs `added_ids`, `input_digest`, `artifact`, `outgoing_root`, `candidate_root`, `instance_dir`. `covers(db_path, versions)`, `covers_ids(db_path, ids)`; `recheck()` before use: same lock holder and token, unchanged migration bytes, for ADDs same artifact sha256 and an input that reproduces `input_digest`. |
| `authorize_qualified_recovery(spec, failure_class)` | Only `missing_empty` (absent or empty) or `file_header_corruption` (a copy fails `integrity_check`), only on the production root for an admitted marked store, never while `release.lock` exists. Returns a `RecoveryAuthority` whose `permits(path)` is true solely for its own not-yet-existing `<db>.rebuild-tmp.<hex>` beside the store. |

`AdmissionRefused` (a `MarkedStateError`; `code`, and `field` for a record mismatch): `NOT_PRODUCTION_ROOT`, `STORE_MISSING`; `RELEASE_MIGRATION_REQUIRED`, `RELEASE_LOCK_NOT_HELD`, `RELEASE_RECEIPT_INVALID`; `PENDING_UNREADABLE`; `REHEARSAL_RECORD_MISSING`, `REHEARSAL_RECORD_MISMATCH` (`field` ∈ `record_version`, `record_digest`, `role`, `store`, `source`, `candidate`, `migrations`, `declarations`, `from_version`, `to_version`, `reference`, `state`, `governance_record_digest`, `approvals_required`), `REHEARSAL_NOT_PASS`; `APPROVAL_MISSING`, `APPROVAL_NOT_REQUIRED`; `REFERENCE_LIVE_DIFFERENT`, `REFERENCE_INPUT_CHANGED`; `LIVE_SNAPSHOT_DIFFERENT` (up to five findings with an example); `RECOVERY_UNDER_RELEASE_LOCK`, `RECOVERY_NOT_QUALIFIED`; the build-context codes of *Release build*.

### Reference intake (`reference_intake`)

What a release changes in the tracked reference artifacts, how each touched ID stands in production, the productive machine inputs of introduced IDs, and the ADD of one introduced ID through its owner. Only the two ADD functions write, through the tooling the caller passes. Callers: `migration_rehearsal`, `migration_admission`, the release commands.

| Step | Behaviour |
|---|---|
| `diff_reference(role, outgoing_root, candidate_root) -> ReferenceDiff` | `registry` (`registry_baseline.json`, ID `runtime_profile_id`) or `governance` (`governance_baseline.json`, ID `client_id`). Each artifact validated against its own tree (`load_reference_baseline`) and portable SQLite values only (no bool, list, object); trees read as files, no outgoing code imported. Returns `introduced`, `changed` (`{id: fields}`, over columns public in both trees), `omitted`, `columns` (`ColumnChange`: `added`/`removed`/`reclassified`), both sha256 and schema versions, the candidate rows of introduced and changed IDs; `unchanged` lets the caller skip the production comparison. |
| `diff_authz(outgoing_root, candidate_root) -> AuthzDiff` | Introduced, changed and omitted role keys of `authz_manifest.json`, both hashes. Report only: grants are runtime state, never compared or applied. |
| `judge_store(diff, store_copy) -> RoleVerdicts` | Projects the copy with the candidate manifest (`baseline.project_curated`, seedable-public). Introduced: absent → `ADD`, identical → `NOOP`, different → `BLOCK`. Changed: identical to candidate → `NOOP`, different or absent → `CONFLICT`. Omitted → `REPORT`. Identity over every candidate public column. |

Equality (`typed_equal`): `(type, value)`; a bool equals nothing, int ≠ float, floats bit-exact, `None` ≠ `ABSENT`, JSON-text columns as exact strings. `IdVerdict.line()`: `REFERENCE_INTRODUCED_DIFFERENT: <role> <id>: <field> production=<v> candidate=<v>; …` (BLOCK), `REFERENCE_CHANGED_DIFFERENT: …; needs rehearsal PASS and PL exception` (CONFLICT), values JSON capped at 120 characters; only public columns are read.

`ReferenceRefused(code, subject, detail)`: `REFERENCE_SOURCE_INVALID` (unknown role, unreadable or invalid artifact of either tree), `REFERENCE_STORE_PRODUCTIVE` (a marker above the store path, checked before any open), `REFERENCE_STORE_INVALID`. The copy is opened with `connect_read`, so a WAL copy may be folded.

Productive inputs (file reads only; nothing introduced → no file read):

| Step | Behaviour |
|---|---|
| `read_topology_inputs(diff, instance_dir=None) -> TopologyInput` | `client_topology.local.json`; per introduced `client_id` its entry, judged by `compose_topology_client` against the candidate row (machine keys plus equal echo keys, `workspace_root` string or null, valid bindings, atomic-create invariant). `TOPOLOGY_ENTRY_MISSING` (no file or entry), `TOPOLOGY_ENTRY_INVALID` (unreadable, declared twice, refused; a binding value is named, never quoted). |
| `read_placement_inputs(diff, instance_dir=None, *, ids=None) -> PlacementInput` | `registry_placement.local.json`; per profile to add (`ids`, default every introduced) an entry with exactly the seedable-local keys whose values pass the EC write model on the candidate row. An entry of an introduced profile already in production is accepted, unused; an entry for a profile not introduced refuses. `PLACEMENT_INPUT_MISSING`, `PLACEMENT_INVALID` (`<id>.<key>`). Rehearsal and admission pass `ids` = the ADD IDs. |
| `public_row_digest(store_copy, role, tree_root, row_id)` | sha256 of one row's public columns (a Registry ADD's dependency digest); refuses a path under a productive marker. |

Both inputs carry `entries` and `digest` (`entries_digest`: sha256 of the canonical JSON of exactly the entries used).

| ADD | Behaviour |
|---|---|
| `add_governance_client(diff, client_id, topology, candidate_root, tooling, *, actor)` | `NewClient` from the candidate row, the judged topology entry and the client's own role in the candidate `authz_manifest.json`, created by `tooling.create_new_client`; MK's verdict text is the refusal (`REFERENCE_ADD_REFUSED`). Before any MK call: a row not `active` or whose `client_type` is not its kind (`REFERENCE_ADD_REFUSED`); no manifest role (`REFERENCE_SOURCE_INVALID`, detail `AUTHZ_ROLE_MISSING: …`). |
| `introduced_without_role(diff, candidate_root)` | Introduced client IDs without an entry in the candidate authz manifest; reads only the candidate tree, so it runs before production is stopped (preview: WARN; rehearsal: refusal over its ADD IDs). |
| `add_registry_profile(diff, profile_id, placement, tooling, *, now=None) -> WriteResult` | Candidate row + placement entry, `now` (UTC ISO) as `last_updated`/`registered_at`; EC write model, `check_generatable` (`REFERENCE_ADD_NOT_GENERATABLE`), then `tooling.add_instance` (write model, client FK against its MK store, container-name check — earlier ADDs of the same release count). Owner refusal (`ValueError`, `sqlite3.Error`) → `REFERENCE_ADD_REFUSED`. |

Every introduced client needs its own entry in the candidate authz manifest; a missing entry is refused, never defaulted. Operator text names IDs, keys, portable and placement values; binding values never appear.

### Store generations (`store_generation`, `state_root`)

A capable release keeps the four generation roles (`registry`, `governance`, `access`, `assessment`) of a marked state root in its own store generation. The other roles (`log`, `epoptis`, `dist`, `deploy-locks`), the deployment binding file and the marker stay shared at the state root. `store_generation` (stdlib only) defines layout, formats and checks; `state_root` resolves and admits; `generation_build` builds.

| Path | Content | Written by |
|---|---|---|
| `<state root>\generations\<release id>\` | one generation; `<release id>` = the release's directory name under `releases\` (single name, never `base`) | `release-build` |
| `…\<release id>\generation.json` | the generation record | `release-build`, atomically (`.tmp`, fsync, `os.replace`) |
| `…\<release id>\<role>\` | `<role>.db`, `snapshots\`; `registry\backups\`; `access\pending_payloads\` | `release-build`, then the owning release |
| `<state root>\<role>\` (base layout) | the stores of pre-generation releases | those releases |
| `<ProdRoot>\release-ops\generation-frozen\<release id \| base>.json` | freeze record | the release flow (`tools/release/release-common.ps1`); no persistence code |

A tree is **capable** iff `tools\release\store-generations.v1` exists in it (`tree_is_capable`; content not read; an uninspectable entry counts as present).

**`generation.json` v1**: exactly `kind` (`"gepetto.store-generation"`), `schema_version` (`1`), `release_id`, `commit`, `built_from` (release id of the copied generation, or `base`; `bootstrap` is reserved, no code writes it), `attempt_id`, `state` (`BUILDING` | `COMPLETE`), `completed_at` (`null` while BUILDING, UTC `YYYY-MM-DDTHH:MM:SSZ` at COMPLETE), `files` (`[]` while BUILDING; at COMPLETE one `{role, name, bytes, sha256}` per file, `name` relative to the role directory, forward slashes).

**Freeze record v1**: exactly `kind` (`"gepetto.generation-freeze"`), `schema_version` (`1`), `generation` (release id or `base`), `operation` `{kind: release | cutover, id}`, `frozen_at`, `complete`, `files` (`{role, name, bytes, sha256}`, no role file twice, case-insensitive; an incomplete record lists none). Written `complete: false` first (presence already freezes) and completed later; a receipt binds it by the sha256 of its bytes.

**Membership:** a generation directory holds `generation.json` and files in the four role directories, nothing else. A base store (`is_base_store`, case-insensitive, under `<state root>\<role>\`): `<role>.db` with `-wal`, `-shm`, `-journal`; `snapshots\`; `registry\backups\`; `access\pending_payloads\`; `recovery_breaker.*.json`; `panic_recovery.*.marker`; anything else there is an operator file. A freeze record lists every file of its generation but `generation.json`, or every base-store file of the four role directories (`base`). A COMPLETE record lists every file below its role directories at build step 8. A build copies only each `<role>.db` and `access\pending_payloads\`; snapshots and registry backups start empty. In both integrity checks an unlisted `-shm` or empty `-wal` is tolerated; any other unlisted file, or a reparse point, is a finding.

**Process binding.** A process runs from its physical release tree (`state_root` fixes the code root at import). `bin\os.cmd` and `bin\os-mcp.cmd` resolve their own location through Windows PowerShell, so a start through `<ProdRoot>\current\bin\…` runs the physical release; a failed resolution exits 2. `generation_id()` = the release root's directory name iff the code has a valid non-rehearsal manifest, a capable tree, and a productive marker (valid or not) at or above the state root; otherwise `None` and the base layout is used (dev checkout, rehearsal, pre-generation tree, unmarked root). Not production-gated, not cached.

**Admission** (`admit_state_path`, re-read on every call). After the marker, production and configured-root checks, code with a generation id is held to its own generation (`GenerationRefused`, its own code, never `NOT_PRODUCTION_ROOT`):

| Code | The active capable release opens |
|---|---|
| `GENERATION_FROZEN` | a path in its own generation while `generation-frozen\<its id>.json` exists (presence decides; checked first) |
| `GENERATION_INCOMPLETE` | a path in its own generation that fails validity: no record, BUILDING, another commit, a store file missing |
| `FOREIGN_GENERATION` | a path in another generation or the `generations` directory itself; a base-store path of a generation role; a path not placeable below the state root |

Other paths (shared roles, operator files, the state root itself) are admitted. Code without a generation id gets none of these rules.

**Build admission** (`state_root._admit_build`). Code that is not the active release is admitted to a marked path only while a `generation_build.BuildContext` is open in the process (looked up in `sys.modules`, never imported): `recheck()` passes, the marker's root is the configured state root, the path lies inside the context's target in resolved and absolute spelling, the generation has no freeze record, and `generation.json` reads BUILDING with this release's id and commit. Otherwise `NOT_PRODUCTION_ROOT` with `; build admission: …` appended.

| Check | What | Run by |
|---|---|---|
| Validity (`validity_problem`) | `generation.json` v1, `release_id` = directory name = expected id, `commit` = that tree's manifest commit, `state` COMPLETE, `<role>\<role>.db` for all four roles; no sizes or hashes | admission of the active release; build precondition 4 on a capable outgoing generation; the release flow after the build |
| Build integrity (`build_integrity_problem`) | a COMPLETE generation holds exactly its listed files, sizes and sha256 equal | the release flow after the build |
| Frozen integrity (`frozen_integrity_problem`) | the source equals its freeze record | `release-build` steps 1 and 7 (which also refuse a listed `-journal` or non-empty `-wal`) |
| Conformity | each target store classifies OK under the resilience policy (`classify` with expected version, role, owner, Governance's semantic checks) | `release-build` step 5 |

Validity and the integrity checks read bytes only; no SQLite open.

**Limits:** there is no installer — build precondition 4 needs `current` to name an outgoing release, so a production root without `current` gets no first generation (`BUILD_SOURCE_INVALID`). A capable release active on a marked root without its own valid generation is refused `GENERATION_INCOMPLETE` on every generation-role store; it never falls back to the base layout.

### Release build (`cli release-build`)

`<candidate>\.venv\Scripts\python.exe -m <package>.persistence release-build --release-lock <token>` builds the executing candidate's own generation before SWITCH; the only productive migration. It runs on the candidate's code as a **direct child of the release flow's pwsh** (the lock's `pid` must be this process's parent). The pre-dispatch guard does not run for it; its only admission is its build context, one per process.

**Preconditions** (`generation_build.open_build_context`, in order; each an `AdmissionRefused` before any write):

| # | Code | Requires |
|---|---|---|
| 1 | `BUILD_IDENTITY_INVALID` | a valid, non-rehearsal manifest; the tree at `<ProdRoot>\releases\<id>`; capable; no `.git` at or above it; a resolvable state root outside it; not the active release |
| — | `BUILD_CONTEXT_OPEN` | no build context already open in the process |
| 2 | `RELEASE_LOCK_NOT_HELD` | a non-empty token; `<ProdRoot>\release.lock` with the closed key set, `op` release, the candidate's tag, the token, `pid` = parent, `attempt_id` a receipt name |
| 3 | `RELEASE_RECEIPT_INVALID` / `GENERATION_FREEZE_INVALID` | the receipt `<ProdRoot>\release-ops\<attempt_id>.json`: version 1, attempt id, tag, commit, `phase` BUILDING, `snapshots` and `rehearsals` lists, a `generation` block with `outgoing` (non-empty) and `freeze_sha256` (64 lowercase hex), optionally `candidate` and `retire` (flow-only). The freeze record of `outgoing` parses as v1, freezes `outgoing`, is `complete`, and its file sha256 equals `freeze_sha256` |
| 4 | `BUILD_SOURCE_INVALID` | `<ProdRoot>\current` resolves to another release of this ProdRoot whose directory id equals the receipt's `outgoing_release_id`. Capable outgoing: `outgoing` is its id and its generation is valid against its own manifest (source = that generation). Pre-generation outgoing: `outgoing` is `base` (source = the state root). Never a fallback to base |
| 5 | `BUILD_TARGET_INVALID` | the target `<state root>\generations\<this release id>`: valid id, parent the generations directory, absent; no reparse point below the state root on the target or on the source's `<role>\<role>.db` paths |

`BuildContext.recheck()` re-proves lock holder and token, the receipt in phase BUILDING with the same generation block, and the freeze record's sha256; it runs before the writes and at every build admission. `is_production_root()` stays false for the candidate throughout.

**Eight steps** (`generation_build.build_generation`; a fault raises `BuildFailed(code, step)`):

| Step | Action | Failure code |
|---|---|---|
| 1 | the source equals its freeze record (at rest) | `BUILD_SOURCE_CHANGED` |
| 2 | create the target (and `generations\` when absent); `generation.json` BUILDING, durably | `BUILD_TARGET_FAILED` (also: target exists); a directory this step created without a record is removed |
| 3 | create `snapshots\` per role, `registry\backups\`, empty `access\pending_payloads\`; copy the recorded store files and payloads, each verified by size and sha256 | `BUILD_COPY_FAILED` |
| 4 | migrations and reference ADDs on the target stores (below) | `BUILD_MIGRATION_FAILED`, or the admission refusal's own code |
| 5 | conformity of the four target stores; a fallback resilience policy is a finding | `BUILD_NOT_CONFORMANT` |
| 6 | one restore-eligible snapshot per role (`produce_validated_snapshot`, tag `generation`, reason `release-build`) | `BUILD_SNAPSHOT_FAILED` |
| 7 | the source still equals its freeze record | `BUILD_SOURCE_CHANGED` |
| 8 | fsync every file below the role directories; `generation.json` COMPLETE with `completed_at` and `files` | `BUILD_COMPLETE_FAILED` |

Steps 4-6 are the owners' code (`cli.build_steps()`) on the target stores only; a generation-role store outside the target ends the build (`BUILD_MIGRATION_FAILED`). An `AdmissionRefused` keeps its own code; any other exception gets the step's code; a `recheck()` refusal ends the build with its own code. Nothing is cleaned up: the target stays BUILDING, which no active release opens (the release flow removes it at the next attempt). Nothing outside the target is written but `generations\` when absent.

```
release-build | 1 source | <n> file(s) equal the freeze record <file name>
release-build | 2 target | <target> created, generation.json BUILDING
release-build | 3 copy | <n> file(s) copied and verified
release-build | 4 migrate | …                          (step 4 below)
release-build | 5 conformity | <db> | <category>       (per store)
release-build | 5 conformity | all four stores conform
release-build | 6 snapshot | <db> | <snapshot file>   (per store)
release-build | 6 snapshots | one restore-eligible snapshot per role
release-build | 7 source | still equals the freeze record
release-build | 8 complete | generation.json COMPLETE, <n> file(s)
release-build | COMPLETE | <generation dir> | <n> file(s) | built from <release id | base>
```

Exit `0` with the `COMPLETE` line. Exit `1` otherwise (stderr): precondition `release-build | REFUSED | <code> | <path> <detail>`; build fault `release-build | FAILED | <code> | <path> step <n>: <detail>` (a `recheck()` refusal without `step <n>:`). Exit `2`: usage (no `--release-lock`).

**Step 4** (`cli.build_steps().migrate`) calls `authorize_build_migration` once, with the candidate's identity, for the generation roles' target stores: after the first mutation a store no longer equals its snapshot, so a second authorization would refuse. A refusal ends the build before any target store is written; writable toolings are composed only after it. Order: (1) **migrations** — each authorized store with versions runs `MigrationRunner(..., pre_migration_hook=<pre_migration snapshot>, authority=…)` in registry order (an authority without versions skips the runner); (2) **Governance ADDs**, (3) **Registry ADDs** — `reference_intake.run_reference_adds(authority, authority.added_ids, ..., toolings=PRODUCTION_TOOLINGS)`. The first failure stops the step and the build; every later migration and ID is UNTOUCHED. Each store's migrations stop at the first failing file, each file in its own transaction.

**Guarded ADD step** (`run_reference_adds`): the authority must be a `MigrationAuthority` whose `covers_ids` names exactly the IDs on the role's store, else `REFERENCE_ADD_NOT_AUTHORIZED` (nothing written). It reads the trees' diff and the productive input, composes the owner tooling, and per ID runs `authority.recheck()` then the owner ADD (`add_governance_client` with audit actor `release-build`, `add_registry_profile`). After all IDs, `judge_store` on a byte copy must judge every added ID NOOP, else FAILED (`REFERENCE_REPLAY_NOT_NOOP`).

**Owner toolings** (`OwnerToolings`; `reconcile_hook` always `None`, so an ADD triggers no device action): `PRODUCTION_TOOLINGS` — `GovernanceTooling` on the Governance store, `RegistryTooling` on the Registry store with `MKStore` of the Governance store and the registry auto-snapshot hook; `REHEARSAL_TOOLINGS` — the same on scratch stores without any hook (fits `rehearse_release`'s two factory parameters).

```
release-build | 4 migrate | NO-OP | no target store has pending migrations or reference ADDs
release-build | 4 migrate | <db> | APPLIED | v<from> -> v<to> | <NNN, ...>
release-build | 4 migrate | <db> | NO-OP | no pending migrations and no reference ADDs
release-build | 4 migrate | <db> | FAILED | v<from> -> v<reached> reached | <ErrorType>: <detail>
release-build | 4 migrate | <db> | UNTOUCHED | v<from> | pending <NNN, ...> not started
release-build | 4 migrate | <db> | ADD | <id> | ADDED
release-build | 4 migrate | <db> | ADD | <id> | FAILED | <code>: <text>
release-build | 4 migrate | <db> | ADD | <id> | UNTOUCHED
release-build | 4 migrate | <db> | FAILED | REFERENCE_REPLAY_NOT_NOOP: <ids>
```

`v<reached>` is read from a byte copy after the failure (`v?` when unreadable). `<text>` never carries a binding value. A Registry ADD refusal is rendered from the owner's typed refusal (`reference_intake._owner_reason`): `ValidationError: <field>: <msg>`, `ClientFKError: <sentence>`, `CONTAINER_NAME_COLLISION: container_name '<name>' is already used by [<ids>]`, `IntegrityError: <constraint, columns only>`, else the error class; before `add_instance`: `PLACEMENT_INVALID` / `REFERENCE_ADD_REFUSED` (`<id>.<field>: <msg>`), `REFERENCE_ADD_NOT_GENERATABLE`. A Governance refusal is MK's verdict.

### Release preview, rehearsal and receipt check (`cli release-preview` / `release-rehearse` / `release-receipt-check`)

All three run on the **candidate's** code before SWITCH, as plain child processes of the release flow; none opens a live store and none writes the receipt (the flow is its only writer). The candidate tree is the executing code's own; `--outgoing-root` is the outgoing release tree, absolute. Every path in another tree is resolved through **that tree's own layout** (`state_root.tree_layout`), so a candidate works against an outgoing release of the other layout. Every stdout line but the last is operator text (IDs, keys, portable and placement values; never a binding value); the **last stdout line is one JSON object**. A refusal prints `<label> | REFUSED | <code> | <detail>` to stderr and the JSON `{"command", "refused", "detail"}`. Exit (all three): **0** nothing blocks, **1** a definite block / BLOCK record / mismatch, **3** refused — `CANDIDATE_UNREADABLE`, `OUTGOING_ROOT_INVALID`, `OUTGOING_LAYOUT_MISMATCH` (the outgoing tree lacks the `<package>` directory its layout states), `MIGRATIONS_OUTSIDE_CANDIDATE`, `RECEIPT_UNREADABLE`, `RECEIPT_OF_ANOTHER_RELEASE`, `RECEIPT_SNAPSHOTS_INVALID`, `RECEIPT_CHECK_INPUT_UNREADABLE`, `SCRATCH_INVALID`, `SCRATCH_PRODUCTIVE`, or a `RehearsalRefused` code.

**`release-preview`** reads the two trees and the instance files (`--instance-dir`, default `resolve_instance_dir()`); opens no store, writes nothing. Lines `release-preview | <CLASS> | <role> | <text>`:

| Class | Causes |
|---|---|
| BLOCK | a `ReferenceRefused` of either artifact (`REFERENCE_SOURCE_INVALID: <tree>: <file> …`); `CONTRACT_UNEXPLAINED` (a column new or gone with no expected migration); `MIGRATION_UNDECLARED` (an expected migration without an entry in its `rehearsal_declarations.py`); `DECLARATION_INVALID`; `MIGRATIONS_UNREADABLE`; `CODE_OLDER_THAN_PRODUCTION` |
| WARN | a topology (`TOPOLOGY_ENTRY_*`) or placement (`PLACEMENT_*`) refusal of an introduced ID (needed only if production needs the ADD); `AUTHZ_ROLE_MISSING` (BLOCK in the rehearsal if the ADD is needed); `POSSIBLE_CONFLICT` (a changed existing ID); `COLUMN_RECLASSIFIED` (no expected migration; the rehearsal judges its data per ID); `INTENTIONAL_LOSS` (its approval is asked after the rehearsal) |
| INFO | `expected migrations: <NNN…> (v<outgoing> -> v<candidate>)` per role (the candidate's migrations against the same package-relative directory under the outgoing tree's layout); `role introduced by this release` (directory absent under the outgoing package: outgoing v0); `introduced` / `changed` / `omitted` IDs per reference role; contract changes covered by expected migrations; `DEVICE` (a newly added profile is deployed to its device by the start after the release) |

Result: `{"command": "release-preview", "counts": {BLOCK, WARN, INFO}, "changes_expected": bool, "expected_migrations": {role: [versions]}, "reference": {role: {introduced, changed, omitted, unchanged}}}`; `changes_expected` is false only with no expected migration and both artifacts unchanged.

**`release-rehearse`** reads the receipt (`--receipt`), refuses one of another tag or commit, and takes its `snapshots[{db, path, sha256}]`. **NO-CHANGE** (no record; `release-rehearse | NO-CHANGE | …`): both reference artifacts unchanged and no snapshot below its role's expected version (probed on a verified copy). Otherwise `rehearse_release` with `REHEARSAL_TOOLINGS` on copies in `<scratch-dir>\release-rehearse-<hex>\` (removed on every path; refused under a productive marker). Lines: per role `release-rehearse | <role> | <verdict> | state=<state> | reasons=<…>`; per judged ID `release-rehearse | <role> | <IdVerdict.line()>`; for a BLOCK or APPROVAL_REQUIRED record each comparison finding `release-rehearse | <role> | FINDING | migration <NNN>|reference ADD | <code> | <table>[.<column>] | count=<n>` and its capped examples `release-rehearse | <role> | EXAMPLE | <json>`; per required approval `release-rehearse | APPROVAL <n> | <text line>`:

```
CONFLICT_EXCEPTION <db> <id>
  <field>: production=<value> candidate=<value>        (each differing field)
  production keeps its row as stored; the candidate's reference row is not written
  owner proof: <owner> <check>: <verdict>

INTENTIONAL_LOSS <db> migration <NNN>
  objects: <objects>
  measured loss: dropped_non_null_values=<n>, rows_removed=<n>, values_overwritten_by_null=<n>
```

Result: `{"command": "release-rehearse", "verdict": "NO-CHANGE" | "PASS" | "APPROVAL_REQUIRED" | "BLOCK", "rehearsals": [{"db", "record"}], "approvals": [{"kind", "db", "text": [lines], "entry": <approval_entry(…)>}]}`. Exit 1 for BLOCK, else 0 (the flow asks per approval and adds each accepted `entry` to the receipt's `approvals`).

**Operator findings.** Records keep only code, object, column and count per finding (value-free). Outside every digest, `ReleaseRehearsal.findings[role]` carries per comparison (each migration step and each reference ADD step) `{version, code, object, column, count, examples}` (`store_compare` examples, capped by `example_cap`). **Value rule** (`migration_rehearsal._value_rule`; per column to `key` / `row`, by the finding's column to `before` / `after`):

| Role | Values shown | Withheld |
|---|---|---|
| governance | the owner manifest's `seedable-public` columns | everything else (its `seedable-local` class holds `client_bindings.binding_value`) |
| registry | `seedable-public` and `seedable-local` (`endpoint`, `health_url`, `port`, `container_name`, `start_script`, `stop_script`) | runtime classes (`runtime_status*`, timestamps, `runtime_desired_state`) |
| access | every column of `sessions`, `workspace_config`, `session_requests`, `executed_requests`, `pending_writes`, `execution_results` | `session_requests.source_ip` |
| assessment | every column of `subjects`, `instrument_snapshots`, `qualification_runs`, `observations`, `adoption_rulings`, `ec_handoffs`, `benchmarks`, `run_dispositions`, `benchmark_rulings`, `benchmark_handoffs` | — |
| any other role, or a manifest-ruled role whose manifest is absent or unreadable | — | every value |

Withheld values print as `<withheld>`; any example field other than `key`, `row`, `before`, `after`, `before_count`, `after_count` is withheld. Session identifiers are shown (IDs, not credentials); Access's `pending_writes.preview`, `result_json` and `execution_results.payload_json` carry user content and are shown as such.

**`release-receipt-check`** (`--receipt`, `--rehearsal-result` = a file holding the last line `release-rehearse` printed) proves, before the cut-over, that the receipt the flow wrote carries what the rehearsal returned: every `rehearsals[].record` matches its `record_digest` (`RECORD_DIGEST`), `rehearsals` equals the result's (`REHEARSALS_DIFFER`), `approvals` equals the result's `entry` list (`APPROVALS_DIFFER`), each as canonical JSON (a changed type, date or float differs). Refuses (3) unreadable inputs, a result that is not a `release-rehearse` answer, a receipt of another tag or commit. Lines `release-receipt-check | OK | …` or `| MISMATCH | <code>: …`; result `{"command", "ok", "mismatches"}`; exit 0 equal, 1 mismatch. Write-free.

### Startup diagnosis: where `classify` reads (`startup_integrity.classify`)

`classify` serves `status`, `recover` (and `--dry-run`), `preflight`, `snapshot` and the lane plan. Because each `connect_read` close of a WAL store folds its `-wal`, the file it reads is chosen first from the store's sidecars (`-wal`, `-shm`, `-journal`):

| Case | Condition | Read |
|---|---|---|
| A | no sidecar | the live file (nothing to fold) |
| B | sidecars, and the store or a sidecar provably held by a process | the live file (a running system; its own connections fold anyway) |
| C | sidecars, every file provably not held | a byte copy of the store with its `-wal` and `-journal` (`-shm` is rebuilt) in `tempfile.TemporaryDirectory(prefix="os-organism-diagnose-")`, refused under a productive marker, removed on every exit; the live files stay byte-identical |
| none (Windows) | held-ness cannot be established, scratch under a productive marker, or the copy fails, is incomplete or unstable | no verdict (`NOT_DIAGNOSED`) |

- **Held** (Windows): exclusive `CreateFileW` (share mode 0, `GENERIC_READ`) on the store and each sidecar; no SQLite connection. Sharing violation = held; success = not held; any other error = cannot be established. **Elsewhere** `classify` runs no holder probe, so **case C exists on Windows only; on POSIX a store with sidecars is always diagnosed live and may be folded**.
- **Stable copy:** file set, sizes and `mtime_ns` identical before and after; every copy has its source's size; nothing held after the copy. A case-C result names the live path (copy paths in `detail`/`recovery_command` are replaced).
- **Governance semantic checks** judge the same file: `cli._startup_semantic` returns a `SemanticBinder` bound to the file `classify` reads, only for a structurally OK store. An absent or empty governance file gets no binder; an absent registry is left out of the counterparts (the cross-DB check then fails `semantic_validation_unavailable`). The registry counterpart stays the live registry, read `mode=ro` (`EC/registry/consistency_scan.py`).
- **No verdict:** `OPERATOR_SETUP`, `setup_state="not_diagnosed"`, detail `the diagnosis could not be made: <why>; nothing is booted or recovered on a guess`. `status` prints `not_diagnosed` and exits 1; `plan_recovery` maps it to `FAIL_CLOSED` (`boots=False`), so `preflight` refuses the boot; `snapshot` refuses.
- **Outside this rule:** services' own opens after start; `snapshot_database`'s live `VACUUM INTO`; `export-baseline`'s semantic gate (own quiescence guard); a migration's own reads (`migrate up --dry-run` on an unmarked store opens it live).

### Qualified recovery of a productive store (`recovery.execute_recovery_plan`)

A store under a productive marker (`RecoveryCapability.productive_state`) is restored only under a `RecoveryAuthority`:
- `authorize_qualified_recovery` runs first for a restore plan, before the breaker reset and before any checkpoint, copy, unlink or replace.
- It requires a missing store or one whose byte copy fails `integrity_check`, the production root, and no `release.lock`.
- Refused → `FAIL_CLOSED` with `<code>: <detail>` (`RECOVERY_NOT_QUALIFIED`, `RECOVERY_UNDER_RELEASE_LOCK`, `NOT_PRODUCTION_ROOT`), nothing written.
- A healthy (NONE) or outdated (MIGRATE) store reaches no arm; a forged restore plan for either is refused.

| Arm | Productive store | Unmarked store |
|---|---|---|
| snapshot (`_safe_replace`) | as unmarked, but the newest valid snapshot is staged at the authority's replacement path (`<db>.rebuild-tmp.<hex>`) | raw preserve → stage `<db>.restore-tmp.<ts>` → revalidate → atomic replace → drop sidecars → re-verify |
| seed (registry) | `_seed_rebuild`, **build first**: migrate the replacement path (`MigrationRunner(authority=…)`, `_db.connect_provision` creates exactly it), stamp, seed import, fold its WAL, revalidate — never touching the live files; only then raw preserve, `os.replace` the build over the store, drop old sidecars. A failed build or incomplete preserve removes the replacement and leaves the live store as it was | `_seed_fallback`: raw preserve (incomplete → nothing unlinked), unlink, drop `-wal`/`-shm`, migrate, stamp, seed import |

**Raw preserve** (`_preserve_raw`), the first step of every arm and of `restore` that touches the live files: the main file and every sidecar present, copied byte for byte without an SQLite open (no `-wal` folded or dropped). The main file becomes `<db>.corrupt.<ts>` (corruption) or `<db>.pre-recover.<ts>`; sidecars beside it as `<that name>-wal`, `-shm`, `-journal`, so the preserved set opens as the store was. A missing or empty store preserves nothing. A sidecar not copied, a copy error or a size mismatch removes every copy just made and raises `PreserveIncomplete`; the arm ends naming it (`… could not be preserved (…); nothing was replaced`) and nothing is replaced, unlinked or rebuilt. Preserve files are never pruned and nothing reads them.

**Order of a restore plan:**

| # | Step | Ends as |
|---|---|---|
| 1 | authority (productive only) | refused: `FAIL_CLOSED` `<code>: <detail>`, nothing written (no breaker reset either) |
| 2 | `--reset-breaker` | — |
| 3 | panic marker present | `FAIL_CLOSED` "panic marker present; auto-recovery halted. …" |
| 4 | store directory: a missing `<state root>/<role>` is created (that one directory only) | state root missing: `FAIL_CLOSED` "the state root … does not exist; nothing was created and nothing restored"; `mkdir` fails: `FAIL_CLOSED` |
| 5 | breaker tick and save | `OSError`: `FAIL_CLOSED` "the breaker sidecar … could not be written (…); nothing was restored" |
| 6 | breaker tripped | panic marker, `FAIL_CLOSED` |
| 7 | newest valid snapshot | `_safe_replace` |
| 8 | seed arm | `_seed_rebuild` / `_seed_fallback` |
| 9 | nothing to restore from | panic marker, `FAIL_CLOSED` "no valid snapshot and no seed fallback; manual recovery required." |

Every `FAIL_CLOSED` keeps the plan's `recovery_command`; none raises, so `preflight` goes on to its next store.

**Dry-run readiness** (`qualify_restore_source`, for `preflight --dry-run` and `recover --dry-run` on a restore plan):

| Condition, in step order 3, 7, 8 | `boots` | `reason:` |
|---|---|---|
| panic marker present | False | `panic marker <path> present; auto-recovery halted` |
| newest valid snapshot | True | `newest valid snapshot <file>` |
| else a wired seed arm | True | `seed fallback, no valid snapshot` |
| else | False | `no valid snapshot and no seed fallback` |

Read-only. **Not evaluated** (a dry run's `boots=True` is no guarantee): the breaker counter, a productive store's qualification, whether a seed import would succeed.

**Missing productive store:** the boot (`preflight`) fails it closed with `recover --db <n>`; the operator's `recover --db <n>` (`RecoveryCapability.operator`) plans the role's arms (snapshot, then seed where the role has one); a role without an arm (access, assessment) stays `FAIL_CLOSED` with `restore --db <n> --snapshot <path>`. A migration never creates it. One wording source: `state_root.PRODUCTIVE_RELEASE_INSTRUCTION`, `productive_missing_hint(db, recovery_arm=…)`, `productive_missing_command(…)`; `recovery`, `migration_admission`, Assessment and the MK, EC and M2 stores use them on productive paths and keep `migrate up` advice for unmarked stores.

`refuse_under_release_lock(db_path)` raises `AdmissionRefused(RECOVERY_UNDER_RELEASE_LOCK)` for a productive store while a release runs; `recover` and `restore` call it first. A plain `preflight` outside a release keeps its automatic snapshot restore, through the same qualification.

The diagnostic `classify` before every plan reads as *Startup diagnosis*. Where it reads live (no sidecars, a held store, any store on POSIX) the read may fold the `-wal`; it runs before the authorization and the raw preserve, so the preserve then keeps the post-diagnostic state.

### Restore — operator rollback (`recovery.restore_from_snapshot`)

`recover` restores only damaged DBs, only from a snapshot at the code's expected version (it never rolls a healthy DB back; a newer DB is `schema_drift` → MIGRATE). `restore` is the explicit operator path:

`restore_from_snapshot(db, snapshot, *, actor, registry, allow_downgrade=False, dry_run=False) -> RestoreReport` — `db` is a registry name or the path of a registered DB (the CLI passes `DEFAULT_DB_REGISTRY`); `actor` must be non-empty (CLI default `operator:<user>`).

**Gates**, all before any write; a failure raises `RestoreRefused`:
0. `actor` non-empty, DB registered.
1. Productive store: no release holds the lock (`refuse_under_release_lock`, before the snapshot is read; CLI line `restore | REFUSED | RECOVERY_UNDER_RELEASE_LOCK | <path> <detail>`).
2. The snapshot is a file and not the live DB.
3. SQLite header.
4. `integrity_check` passes.
5. A readable schema version.
6. The DB's L0 identity (role/owner).
7. Not older than the live DB unless `--allow-downgrade` (upgrade and same version need no flag).
8. No process holds the DB or its `-wal`/`-shm`: Windows, exclusive `CreateFileW` on each (no SQLite connection); elsewhere the main file only, `sqlite3.connect` + `BEGIN EXCLUSIVE` without timeout (an SQLite open of the live file; an idle connection is not detected).

The live version is read from a temporary copy of the DB and its `-wal`. On Windows no gate (and no dry run) folds the live WAL; on POSIX gate 8 can.

**Writes**, in order:
0. Raw preserve of the live file and its sidecars (`.pre-recover.<ts>` + `-wal`/`-shm`/`-journal`), before anything opens the live file.
1. A verified `VACUUM INTO` snapshot of the live DB, tag `pre_restore`, in `snapshots/`.
2. Fold and remove `-wal`/`-shm`; refuse if they cannot be removed.
3. `_safe_replace` without a second preserve: staged copy revalidated, atomic replace, sidecars dropped, target re-verified.
4. Final `integrity_check` and version read.

It never migrates. A failure in step 0-2 raises `RestoreRefused` before the replace (an incomplete step 0 leaves no copy; after step 0 the preserve set stays). A failure in step 3 or 4 raises `RecoveryMechanicError`, with the live state saved first. `RestoreReport`: DB and snapshot; `live_version` → `snapshot_version`, `downgrade`; `validations`; `sidecars_removed`; `pre_restore_snapshot`, `preserved`, `final_version`; `actor`, `dry_run`.

---

## Bootstrap Check — 6-State Table

`bootstrap.check(db_path, *, expected_version, db_name)` classifies a DB without logical writes (it never creates the file or `_schema_version`; its `connect_read` open can still fold a WAL):

| DB file | `_schema_version` | Version | Result | Recovery (unmarked store) |
|---------|-------------------|---------|--------|----------|
| missing | — | — | `DB_MISSING` | `migrate up --db <n>` |
| exists, no tables | — | — | `DB_EMPTY` | `migrate up --db <n>` |
| exists, tables | absent | — | `NEEDS_ADOPTION` | `adopt --db <n> --as-version N` |
| exists, version | present | `== expected` | `OK` | — |
| exists, version | present | `< expected` | `NEEDS_MIGRATION` | `migrate up --db <n>` |
| exists, version | present | `> expected` | `CODE_TOO_OLD` | none (manual investigation) |

A file that is not a valid SQLite DB raises `sqlite3.DatabaseError`. `check` reads no marker; for a store under a productive marker `status` prints `bootstrap.productive_recovery_command` for the three `migrate up` states (`MIGRATE_UP_STATES`): `NEEDS_MIGRATION` → `PRODUCTIVE_RELEASE_INSTRUCTION`; `DB_MISSING`, `DB_EMPTY` → `recover --db <n>` for a role with a recovery arm (registry, governance), else `restore --db <n> --snapshot <path>`. `preflight` and the boot plan the same commands (`recovery.plan_recovery`).

---

## Migration Format

Files `NNN_<description>.sql`, NNN = 3-digit version ≥ 001, linear history, no branching, no down-migrations. Rejected before execution (`runner._validate_sql()`, shared with seeds): transaction control (`BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, `END` — the runner owns transactions) and `CREATE TRIGGER` (the statement splitter cannot parse trigger bodies).

Framework metadata `_schema_version (version, applied_at, description)`: created by the runner (`CREATE TABLE IF NOT EXISTS` inside each migration transaction, so a failed first migration leaves no empty metatable), one row per applied migration, never part of a migration file. Every new migration also needs its owner declaration (*Migration rehearsal*, Declarations).

## Adopt — Two-Layer Defense

1. **Refusal:** `_schema_version` exists with rows → refuse.
2. **Fingerprint:** apply migrations 1..N to a throwaway DB, dump the domain schema of both (excluding `sqlite_*` and `_*` tables), normalize (whitespace, trailing semicolons, punctuation), compare; mismatch → unified diff in `AdoptFingerprintError.diff`.

On success exactly one `_schema_version` row; no data movement.

## Seed — Atomic Application

Ordered `NNN_<desc>.sql` files in one transaction, all-or-nothing, no seed history. Pre-checks: the DB file exists; the DB is at `expected_version`; non-empty domain tables refuse unless `force=True` (overrides only this). Domain tables exclude `sqlite_*` and `_schema_version`; other `_`-prefixed tables (legacy `_schema_meta`) count as domain data.

---

## Connection Helpers (`_db.py`)

All framework opens go through `_db._open`: SQLite floor 3.35.0 first (`require_sqlite_floor`, `SQLiteVersionError`), then `admit_state_path`. An unmarked path opens with a plain `sqlite3.connect` (creates a missing file); an admitted marked path opens `mode=rw` (cannot create; missing → `MarkedStoreMissing`, `STORE_MISSING`). All: autocommit (`isolation_level=None`), `timeout=5.0`.

| Helper | Foreign keys | Journal mode | Used for |
|--------|--------------|--------------|----------|
| `connect_read(db_path)` | OFF (diagnostic paths must open non-FK-clean DBs) | unchanged | all read paths |
| `connect_write(db_path)` | ON | sets `journal_mode=WAL` (persistent per file) | all write paths |
| `connect_provision(db_path)` | ON | WAL | the one open allowed to create on a marked root (`mode=rwc`), reached only from `MigrationRunner` holding a `RecoveryAuthority` for its replacement path; admission still decides first |

**`connect_read` is a diagnostic open, not a read-only one.** A missing unmarked file is created empty, a WAL DB gains `-shm` (and `-wal`), and the last connection to close **folds the `-wal` into the main file and deletes both sidecars** — i.e. it writes. Logical content is unchanged; file bytes and sidecars are not. Read a byte copy when that matters (as `restore` does for the live version, and admission and rehearsal do throughout).

`checkpoint_wal` (TRUNCATE; `False` only when a WAL checkpoint could not finish) and `remove_wal_sidecars` are the two operations a file-copy backup path needs. `applied_schema_version(conn)` is the shared version read.

On POSIX, `recovery.held_by_a_process` opens `sqlite3.connect(..., timeout=0)` with `BEGIN EXCLUSIVE` / `ROLLBACK`; its close can fold the probed store's WAL (used by `restore`, `lane-provision`, `--reset-state`). Every raw opener of the package is classified in `tests/test_raw_sqlite_openers.py`. Tests deliberately keep direct `sqlite3.connect` calls to simulate foreign DB states.

---

## Module Inventory

| File | Purpose |
|------|---------|
| `__main__.py` | `python -m os_organism.persistence` → `cli.main()`. |
| `_db.py` | `connect_read` / `connect_write` / `connect_provision`, SQLite floor, `checkpoint_wal`, `remove_wal_sidecars`, `applied_schema_version`. |
| `runner.py` | `MigrationRunner` (`authority=` for marked paths), `Migration`, `MigrationError`, `select_versions`, `format_versions`, `_split_sql`, `_validate_sql`. |
| `bootstrap.py` | `check()`, `BootstrapState`, `BootstrapResult`, `MIGRATE_UP_STATES`, `productive_recovery_command()`. |
| `adopt.py` | `adopt()`, `AdoptResult`, `AdoptError`, `AdoptAlreadyError`, `AdoptFingerprintError`. |
| `seed.py` | `apply_seeds()`, `SeedError`, `SeedVersionMismatchError`, `SeedNonEmptyError`. |
| `identity.py` | L0 identity stamp: `stamp_identity()`, `verify_identity()`, `read_identity_origin()`, `read_stamp(conn)`, `IdentityState`. |
| `startup_integrity.py` | Policy-aware `classify()` (`IntegrityCategory`, `StartupIntegrityResult`, `SemanticBinder`, `NOT_DIAGNOSED`), cases A/B/C. |
| `resilience_policy.py` | `load_resilience_policy()` with the fail-closed fallback. |
| `recovery.py` | `plan_recovery`, `recover_database`, `execute_recovery_plan`, `qualify_restore_source`, `PreserveIncomplete`, `refuse_under_release_lock`, `restore_from_snapshot`, `held_by_a_process`. |
| `snapshot.py` | `snapshot_database()` (`VACUUM INTO`, verified, per-tag retention 10), `list_snapshots`, `newest_snapshot_age`, `SNAPSHOT_SUFFIX` (`.snapshot.db`). |
| `snapshot_producer.py` | `produce_validated_snapshot()` (refuses a non-OK DB), `produce_auto_snapshot()` (best-effort hook body, never raises). |
| `classification.py` | Classification manifest: `load_manifest`, `parse_manifest`, `validate_manifest`. |
| `baseline.py` | `export_baseline()`, `project_curated()`. |
| `seed_validation.py` | Export gate: `validate_export()`, `GateFault`, semantic-check protocol. |
| `state_root.py` | State-root resolvers, `SNAPSHOTS_DIR_NAME` / `BACKUPS_DIR_NAME`, release identity, `tree_layout`, `is_production_root()`, `dev_checkout_refusal()`, `productive_marker()`, `productive_root_problem()`, `admit_state_path()` (`MarkedStateRefused`, `GenerationRefused`, `UnmarkedProductionRoot`, `MarkedStoreMissing`, build admission), productive wording. |
| `release_manifest.py` | Manifest schema and layout rules: `manifest_problem()` (v1/v2), `manifest_layout()`, `layout_listing_problem()`, `LAYOUTS`, `ReleaseLayout`, `V1_LAYOUT`. Stdlib only; Assessment provenance and Epoptis keep local copies with identical rules. |
| `store_generation.py` | Generation layout, `generation.json` and freeze-record v1, capability test, base-store list, `validity_problem()`, `complete_record_problem()`, `building_problem()`, `freeze_problem()`, `build_integrity_problem()`, `frozen_integrity_problem()`. Stdlib only. |
| `generation_build.py` | `open_build_context()`, `BuildContext`, `build_generation()`, `BuildSteps`, `BuildFailed`, `GenerationRecord`. |
| `store_compare.py` | `compare_stores()`, `ChangeDeclaration`, `DeclaredChange`, `StoreCompareRefused`, public schema readers. |
| `migration_rehearsal.py` | `rehearse_release()`, `rehearse_store()`, `rehearse_role()`, prepare/apply/inspect, `load_declarations()`, `record_digest()`, `operator_findings`, `RehearsalRefused`. |
| `migration_admission.py` | `pending_from_copy()`, `authorize_build_migration()`, `authorize_qualified_recovery()`, `MigrationAuthority`, `RecoveryAuthority`, `AdmissionRefused`, `approval_entry`. |
| `reference_intake.py` | Reference diff, per-ID verdicts, productive inputs, owner ADDs, `run_reference_adds()`, `prove_conflict()`, `OwnerToolings`, `load_portable_baseline()`, `differing_fields()`. |
| `lane_reference.py` | `load_lane_reference()`, file-only loaders, `prove_registry_row()`, `authz_role_columns(role)` (MK's `role_columns` re-exported). |
| `lane_provision.py` | `plan_lane_state()`, `apply_lane_state()` and their result/refusal types. |
| `lane_reset.py` | `plan_lane_reset()`, `reset_lane_state()` and their result/refusal types. |
| `db_registry.py` | `DbSpec`, `DEFAULT_DB_REGISTRY`, `expected_version()`, `db_file_name()`, `make_auto_snapshot_hook()`. |
| `cli.py` | `main()`, handlers (argparse `set_defaults` dispatch), productive-state guard; no library surface. |

---

## Dependencies

**Requires:** Python stdlib (`ctypes` on Windows), PyYAML, `os_organism.config` (`loader`, `errors`, `yaml_strict`). MK and EC at module level only in `lane_reference.py`, `lane_provision.py`, `lane_reset.py` and `reference_intake.py` (and so `migration_rehearsal.py`, which imports `reference_intake`); `migration_admission.py` imports `reference_intake` lazily; `cli.py` imports MK/EC and the lane modules inside the semantic gate, seed-restore, release and `lane-provision` handlers only.

**Used by:**
- the CLI (operator, release flow);
- the bootstrap campaign (`EC/bootstrap`): `release-identity` and `preflight --dry-run` to inform the start plan, then `preflight` (`preflight --release` for `start/restart --release`) as the mutating pre-spawn step, all as subprocesses;
- library consumers in EC (registry, profiles, device_agents, file_service, router), MK/governance, M2 and E3 (resolvers, `DEFAULT_DB_REGISTRY`, connection helpers, snapshot hooks); Epoptis `database_reporting`, read-only (`lane_reference`, `reference_intake`, `store_compare` readers);
- test fixtures use `DEFAULT_DB_REGISTRY` + `expected_version()` instead of version literals.

---

## Gotchas

- **No down-migrations.** Downgrade = `restore` of an older snapshot with `--allow-downgrade`.
- **Restoring an older registry snapshot rolls the DEVICE back at the next reconcile.** The Registry is the desired state: an earlier one becomes authoritative and `EC/profiles` converges the device onto it (a profile added since disappears from the next generated release; a raised ceiling comes back down). Nothing warns. Decide before restoring whether the device should follow; if not, converge deliberately afterwards. The state you leave is recoverable: sanctioned writes snapshot (`make_auto_snapshot_hook`, `pre_migration`), and `restore` takes `pre_restore`.
- **`current_version()` writes no logical state** (no file, no `_schema_version`), so `bootstrap.check` can call it on pre-framework DBs; the `connect_read` WAL fold still applies.
- **Fingerprint comparison** excludes `name.startswith("sqlite_") or name.startswith("_")`.
- **Empty migrations directory** = development-state error `ERROR | No migrations configured (migrations_dir is empty)`.
- **A duplicated key inside one classification entry is a load error** (strict YAML), not a silent overwrite the manifest's own duplicate guards could not see.
- **`seed --force` overrides only the non-empty refusal.**

---

## Test

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\persistence\tests -v
```

Use the venv interpreter directly (`uv run --locked` silently resyncs the venv). Tests marked `tier_b` (shape or format only) run only in the T3 full run; T1/T2 plans deselect them; a manual run includes them.
