# Persistence Framework — Fact Sheet

**Component:** os_organism.persistence
**Fact Sheet Version:** v1.13.0
**Status:** Stable

---

## Scope

System databases only. Knowledge databases are out of scope.

Currently managed:

| DB | Role / Owner | File | Migrations | Seeds | Baseline |
|----|--------------|------|------------|-------|----------|
| `registry` | `registry` / EC | `state_root.registry_db_path()` = `<data_dir>/registry/registry.db` | `os_organism/EC/registry/migrations/` | — | `EC/registry/seeds/registry_baseline.json` |
| `governance` | `governance` / MK | `store_dir("governance")/governance.db` | `os_organism/MK/governance/migrations/` | `os_organism/MK/governance/seeds/` | `MK/governance/seeds/governance_baseline.json` |
| `access` | `access` / EC | `store_dir("access")/access.db` (+ `pending_payloads/` beside it) | `os_organism/EC/file_service/migrations/` | — | — |
| `assessment` | `assessment` / E3 | `store_dir("assessment")/assessment.db` — `boot_gate=False` | `os_organism/E3/assessment/migrations/` | — | — |

Every `db_path` is live state on the configured state root: productive `<StateRoot>\<role>\<role>.db` (registry: `registry\registry.db`) for a release without store generations, `<StateRoot>\generations\<release id>\<role>\<role>.db` for a capable one (*Store generations* below), dev lane `<BundleRoot>\var\data\<role>\<role>.db`. No module derives a DB path of its own; `DEFAULT_DB_REGISTRY[name].db_path` is the only address (`db_file_name(role)` gives the bare file name for scratch copies). Snapshots (`snapshots/`), the recovery breaker and panic marker, and the WAL sidecars sit beside the DB, so relocating a store means moving its directory.

The DB registry lives in `db_registry.py` as `_DEFAULT_DB_REGISTRY: Mapping[str, DbSpec]` (public alias `DEFAULT_DB_REGISTRY`) — a neutral seam, because production code must never import the CLI (only `__main__.py` may; enforced by `tests/test_db_registry_guard.py`). It is a read-only `Mapping`: every spec is built on access, so its `db_path` comes from the state root resolved at that moment (cached against the path it was built from). Every consumer form works: `reg[name]`, `name in reg`, `sorted(reg)`, `reg.keys()`, passing it whole into `main(db_registry=...)`.

**`assessment` is registered but never boot-gated** (`DbSpec.boot_gate=False`):
- every listing prints it as `assessment | NOT_BOOT_GATED | observed=<label> | current=N | expected=N` and runs no recovery or migration for it;
- `status` counts it like every other DB: a non-OK observation (missing, divergent stamp, …) makes `status` exit `1`; `observed=unstamped` is not a fault;
- `preflight` (incl. `--dry-run`) only observes it and never lets it move the exit code — it is never part of the boot decision;
- `stamp` without `--db` skips it; it is stamped only when named.

The assessment CLI migrates a lane store on first use; a productive one is migrated only by a release, in its own store generation (`release-build`), and the Assessment CLI refuses it with `RELEASE_MIGRATION_REQUIRED` while migrations are pending. A store without an identity stamp (`observed=unstamped`, e.g. one copied in from elsewhere): stamp it with `stamp --db assessment`, then take `snapshot --db assessment` — a snapshot without the identity stamp is never restore-eligible.

### Configuration Boundary

Persistence has no local runtime config file and reads no environment variable
itself. It has two narrow dependencies on `os_organism.config`: `config.loader`
(only inside `state_root.resolve_state_root`) and `config.yaml_strict` (policy
and classification-manifest loading).

- `state_root.py` resolves `paths.data_dir` — the Productive-State-Root — and
  derives every live-state location from it through one resolver family:
  `store_dir(role)` for `role` in the closed set `STORE_ROLES` = `registry`,
  `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`,
  `deploy-locks` (anything else raises — a typo never mints an empty store),
  plus `logs_dir()`, `epoptis_dir()`, `dist_dir()`, `registry_db_path()`,
  `registry_backups_dir()`, `registry_snapshots_dir()`,
  `deployment_binding_path()`. All are pure joins; nothing is created. For
  code with a store generation, `store_dir` puts the four generation roles
  below `generations\<release id>\` (*Store generations* below).
  `load_config` is imported *inside* `resolve_state_root`, never at module
  scope, so `db_registry` and `EC/registry/store` stay import-light: importing
  them pulls in no config machinery (proved by
  `tests/test_state_root.py::TestImportDiscipline`). The answer is memoized
  per process with an explicit `reset_state_root_cache()` for tests. There is
  no fallback — an unresolvable root raises, because the only fallback
  available would be a code-relative location inside the source tree.
- **Production identity** is read from the code's own location, never from
  git and never from an environment variable:
  - `release_identity()` reads `release.json` at the root holding the
    executing package (`Path(__file__).resolve()`, fixed once at import — a
    `current` junction resolves to the real release directory, and a switch of
    `current` while the process runs does not change it). The schema, value
    and layout rules are `release_manifest`'s (BL-205): manifest v1 (closed key
    set, 40-hex `commit`; layout `Gepetto`) or v2 (the v1 keys plus a required
    `package` from the fixed layout table `Gepetto` → `GEPETTO_`,
    `os_organism` → `OS_ORGANISM_`, whose `<package>/__init__.py` the
    release's own `release.files.sha256` must list). The identity carries the
    stated layout (`ReleaseIdentity.layout`: `package`, `env_prefix`). No
    manifest → `None` (dev). A manifest that is not accepted raises
    `ReleaseManifestError` naming the offending field and value; the boot
    stops on it with exit 1, it never falls back to the dev reading.
  - `tree_layout(root)` is the one answer for code that reads files of
    **another** tree (an outgoing, older or newer release): that tree's
    `release_identity(root=…).layout`, or `OWN_LAYOUT` (the executing
    package's) for a tree without a manifest (a development checkout).
    Layout-dependent paths of another tree never come from the reading
    code's own package (BL-205 WO-2-E).
  - `is_production_root()` / `production_identity()` = all of: a valid
    manifest that is **not** a rehearsal; **no** `.git` entry (file or
    directory) at or above the root; the root is the **active** release of its
    ProdRoot (`<root>/../../current` resolves to it — a missing or broken
    `current`, a reparse loop or another target is not; an inactive release
    reached by its `releases/<id>` path is not production); and a state root
    **outside** that root. Filesystem only, no git subprocess; every
    uncertainty (damaged manifest, unresolvable state root) answers "not
    production". It is the one predicate remote-mutating operations gate on
    (`EC/profiles` reconcile, `EC/registry` write hook) — refusal token
    `NOT_PRODUCTION_ROOT`; nothing bypasses it (`--allow-dev-root` is accepted
    and has no effect), and nothing makes it `True`.
  - `dev_checkout_refusal()` is the separate, inverse question for operations
    that write into the source tree: `None` only for a provable development
    checkout (a `.git` at or above the root **and** no `release.json`; any
    manifest — valid, damaged or rehearsal — marks a release root). A root
    that is not production is not thereby a checkout. `export-baseline`
    refuses everywhere else with `NOT_DEV_CHECKOUT`.
  - `productive_marker(path)` classifies a store path as productive state:
    it walks the ancestors of the path's junction-resolved and absolute
    spellings for `gepetto-productive-state-root.json` (valid content, a
    closed object: `{"kind": "gepetto.productive-state-root",
    "schema_version": 1}`). An unreadable or malformed marker, an
    uninspectable marker entry or an unresolvable path still marks (fail
    closed); a missing marker (`None`) is no proof of a non-productive root.
    Classification only, no cache (a marker placed while a process runs
    counts from the next call), grants no release authority. The operator
    places it at the productive state root (e.g.
    `<StateRoot>\gepetto-productive-state-root.json`); no code creates
    one. `RegistryStore` refuses a marked registry to code that is not
    `is_production_root()` (`EC/registry` FACT_SHEET), and so does the
    persistence CLI for every store-opening command (Interface → CLI,
    productive-state guard).
  - `productive_root_problem()` (BL-203 F203-08) is the one answer to "may
    production use its state root". `None` unless the code is the active
    production release (`production_identity`); for that release, the
    reason (naming the root) when the configured state root
    (`resolve_state_root`) is not an existing directory, has no marker file
    of its **own** (`<root>\gepetto-productive-state-root.json`; a marker on
    an ancestor does not count) or its own marker is invalid. An active
    release whose state root cannot be resolved also gets a reason (the
    judgement failed, so it refuses). Reads only, no cache. Its consumers:
    `admit_state_path` (`UNMARKED_PRODUCTION_ROOT`, below), the MainHost boot
    stop (`EC/bootstrap`, `probes.check_productive_root`, before any lock,
    capture or log is written; exit 1) and the deploy gate
    (`EC/device_agents/deploy/binding.production_refusal`, refusal
    `UNMARKED_PRODUCTION_ROOT`, exit 3). The active release never treats its
    own configured state root as development state: absent or unmarked, it
    is refused, never created. Unchanged: a dev lane (`data_dir` unset),
    `lane provision`, a rehearsal release, an inactive release, worktree
    code, any path outside the configured state root, and all self-healing
    inside a valid marked root (recover, restore, a missing role or log
    directory). The operator places the marker before the first boot of a
    new production root, as before.
- `db_registry.py` owns repository-relative migration, seed, classification and
  baseline locations for the four registered database roles; every `db_path`
  comes from `state_root`. `expected_version()` derives its value from the
  migration files.
- `os_organism/MK/policies/resilience_policy.yaml` is the MK-owned resilience
  policy contract consumed directly by Persistence during preflight. A missing
  or invalid policy produces the named fail-closed fallback and visible faults;
  it is not a MainHost runtime-config fallback. **Invalid includes a mapping
  that declares one key twice**: both this loader and `classification.py` read
  YAML through `os_organism.config.yaml_strict.strict_safe_load`, so a duplicate is
  a parse error rather than a last-wins resolution. `load_resilience_policy`
  classifies it as `INVALID_YAML` and takes the fallback — it still never
  raises — while `load_manifest` lets the `yaml.YAMLError` reach the caller.
- Snapshot, recovery-breaker and panic paths derive from the selected database
  path. Explicit CLI/library paths are invocation or dependency-injection
  inputs, not competing persistent authorities.

These are Persistence-owned location/recovery contracts (`KEEP LOCAL`), not
runtime-config keys owned by `os_organism/config`.

---

## Interface

### CLI

```powershell
python -m os_organism.persistence <command> [options]
```

| Command | Purpose |
|---------|---------|
| `status [--db <n>]` | Report per-DB schema version vs. expected. Exit 0 iff every listed DB is OK — `assessment` included (its line carries `NOT_BOOT_GATED`; `unstamped` counts as OK). A store under a productive marker never gets `migrate up` as its `recovery:` line (Bootstrap Check below). |
| `migrate up --db <n> [--target N] [--dry-run]` | Apply pending migrations to an **unmarked** (dev, lane, test) store. A real apply with pending work takes a verified `pre_migration` snapshot first; a snapshot failure aborts the migration. Dry runs and fresh DBs take none. On a **marked** (productive) store it never migrates and never opens the live file: version, `CODE_TOO_OLD` and `--dry-run` come from a byte copy (`migration_admission.pending_from_copy`). No pending work → `no pending migrations`, exit 0. Pending work → stderr `migrate up \| REFUSED \| RELEASE_MIGRATION_REQUIRED \| <path> pending migrations NNN, … (vA -> vB); pending migrations of a productive store run only inside a release: os.cmd release <tag> (tools/release/README.md, release: the host entry)`, exit 1. An absent marked store → `REFUSED \| STORE_MISSING`, exit 1: a migration never creates one. A store newer than the code → stderr `<db> \| REFUSED \| CODE_TOO_OLD \| schema version N exceeds this code's highest migration M; run a release that carries it`, exit 1 (marked and unmarked). |
| `adopt --db <n> --as-version N` | One-shot adoption of a pre-existing DB with fingerprint verification. A missing store is refused (exit 1); on a productive store the advice is `recover --db <n>` (a role without a recovery arm: `restore --db <n> --snapshot <path>`), never `migrate up`. |
| `seed --db <n> [--force]` | Apply ordered seed files. Refuses on non-empty target unless `--force`. |
| `stamp [--db <n>]` | Write the `_sys_metadata` identity stamp (role + owner). Default: every boot-gated DB. Idempotent; refuses to overwrite a differing stamp. |
| `snapshot --db <n>` | Take a restore-eligible curation snapshot beside the DB file. Refuses (exit 1) unless the DB classifies OK. |
| `export-baseline --db <n> [--force-min-row-shrink]` | Manifest-validated curated export through the structural + semantic gate. **Dev checkout only:** it writes a tracked source file, so it refuses with `NOT_DEV_CHECKOUT` on a release root or anything without a `.git` (`dev_checkout_refusal()`). |
| `recover --db <n> [--dry-run] [--reset-breaker]` | Snapshot-first recovery with the role's capability arms. `--dry-run` prints `<db> \| DRY-RUN \| action=<a> \| boots=<bool>`, `reason:` and `recovery:`, mutates nothing and exits 0; for a restore plan `boots` is true only with a source a live run would find (*Dry-run readiness* below); `--reset-breaker` clears the circuit breaker first (operator action after the root cause is fixed). On a productive store: refused `RECOVERY_UNDER_RELEASE_LOCK` while `<ProdRoot>\release.lock` exists (dry run included, before anything is read); a missing store is planned onto the role's arms; every arm runs only under a qualified-recovery authority (Qualified recovery below). |
| `restore --db <n> --snapshot <path> [--allow-downgrade] [--dry-run] [--actor A]` | Operator rollback to a NAMED snapshot (any direction, healthy DB); see Restore below. Exit 0 success / dry run passed, 1 refused or failed. On a productive store refused `RECOVERY_UNDER_RELEASE_LOCK` while a release holds the lock, before its first side effect (dry run included). |
| `preflight [--dry-run] [--release]` | Boot gate over every boot-gated DB (`assessment` observed only). No `--db`. First checks the release manifest (exit 1 on an INVALID manifest, before any DB is touched); then loads the resilience policy — on fallback a live run refuses with exit 3 without touching any DB, a `--dry-run` warns and plans with the fallback. `--dry-run` exits 0 iff every boot-gated DB would boot, else 1 (also under the fallback); a restore plan counts as bootable only with a restore source (*Dry-run readiness* below). Never resets the breaker. `--release` (the bootstrap's release-mode start) classifies and plans first and executes that same plan: a `restore_snapshot`/`restore_seed` plan is never executed — stderr `<db> \| REFUSED \| action=<a> \| …` plus `recovery: python -m os_organism.persistence recover --db <db>`, the DB counts as not bootable (exit 1), nothing written; every other action as without the flag. |
| `release-identity` | Read `release.json` beside the executing code. Exit 0 with an OK line on a release root, exit 0 with a DEV line on a checkout without a manifest, exit 1 with an INVALID line when a manifest exists and is not accepted (`release_manifest`: v1, or v2 with a confirmed `package`). The OK line is `release | OK | tag=… | commit=… | rehearsal=<bool> | root=… | production=<bool>`; `production` is `is_production_root()`, so beside the manifest it also resolves the state root (a config read). Touches no DB. The boot runs it before START/RESTART takes the lock (`EC/bootstrap` `probes.check_release_identity`, which reads only the `release | OK |` prefix) and again, lazily and only on a release root, for the pane-title label (`campaign.default_instance_label`: `production=True` → `PROD`, else `rehearsal=True` → `REHEARSAL`, anything else → `DEV <root folder>`). |
| `release-preview --outgoing-root <dir> [--instance-dir <dir>]` | The candidate's store-free preview before STOP (Release preview, rehearsal and receipt check below). Exit 0 / 1 BLOCK / 3 refused. |
| `release-rehearse --receipt <file> --outgoing-root <dir> --scratch-dir <dir> [--instance-dir <dir>]` | The candidate's final rehearsal over the receipt's snapshots (below). Exit 0 / 1 BLOCK / 3 refused. |
| `release-receipt-check --receipt <file> --rehearsal-result <file>` | The candidate's proof, before the cut-over, that the written receipt carries the rehearsal's records and approvals unchanged (below). Exit 0 / 1 mismatch / 3 refused. |
| `release-build --release-lock <token>` | The release flow's one productive migration, before SWITCH: builds the candidate's own store generation from the frozen outgoing stores, migrating and adding references there (Release build below). Exit 0 with a `COMPLETE` line; 1 refused (nothing written) or failed (the target stays BUILDING, or absent). |
| `lane-provision --machine-config <absolute-dir> [--dry-run] [--reset-state]` | Build or resume the four stores of the lane this code runs from; see Lane provision below. `--reset-state` replaces Registry and Governance; see Lane state reset. Exit 0 when the lane ends COMPLETE or a dry run plans without refusal, 1 on any refusal or failed step, 2 on a usage error (e.g. no `--machine-config`). |
| `resilience-policy-check [--policy-path PATH]` | Validate the MK resilience policy (default: canonical MK path). Exit 0 loaded and valid, 3 fallback engaged. |

Exit codes: `0` success, `1` operational failure (and the productive-state refusal below), `2` argparse usage error, `3` resilience-policy fallback engaged (`preflight` live run, `resilience-policy-check`) or a refused release command (`release-preview`, `release-rehearse`, `release-receipt-check`).

**Productive-state guard (`cli.admission_refusal`).** One check in `main()` runs after parsing and before any handler. The verdict is `state_root.admit_state_path`, the same predicate every framework open applies; the CLI only collects every store path the command may open (`touched_store_paths`):
- the `--db` spec, or every registered DB when the command is given none (`status`, `stamp`, `preflight`, `lane-provision`);
- the registry, when a governance DB is in scope (its semantic gate reads the registry);
- the `restore --snapshot` file.

If `admit_state_path` refuses any of those paths (invalid marker, executing code not `is_production_root()` i.e. not the active CURRENT, or a marked root that is not this release's configured state root: `NOT_PRODUCTION_ROOT`; a store-generation rule: its own code, *Store generations* below; an unmarked path inside the active release's own configured state root while `productive_root_problem()` names a problem: `UNMARKED_PRODUCTION_ROOT`, an `UnmarkedProductionRoot`, so `status` gives no `migrate up` advice and `migrate up` creates nothing there), the command prints `<command> | REFUSED | <code> | <path> <detail>` to stderr and exits `1`. No handler runs and no file is touched, not even preflight's release-manifest check. An admitted store a handler finds absent ends with `<command> | REFUSED | STORE_MISSING | <path> <detail>`, exit `1`; a marked store is created only by a qualified recovery's own replacement path (`recover`), and `migrate up` creates only unmarked stores.
- An invalid or unreadable marker still marks (fail closed).
- The marker is checked first. An unmarked path then asks `productive_root_problem()`, which reads the release manifest beside the code (a dev checkout has none and passes at once); only the active release goes on to check its state root and whether the path lies inside it (resolved and absolute spellings). A failure while judging that refuses (`UNMARKED_PRODUCTION_ROOT`), never passes.
- Nothing is cached.

| Commands | Guard |
|---|---|
| `status`, `migrate up` (incl. `--dry-run`), `adopt`, `seed`, `stamp`, `export-baseline`, `recover` (incl. `--dry-run`), `preflight` (incl. `--dry-run`), `snapshot`, `restore` (incl. `--dry-run`), `lane-provision` (every registered store) | guarded |
| `release-identity`, `resilience-policy-check`, `release-preview`, `release-rehearse`, `release-receipt-check` | not guarded: they open no live store (the release commands read release trees, instance files, receipts and store files as files; the rehearsal opens only its scratch copies) |
| `release-build` | not guarded here: admitted only by its own build context (`generation_build`) |

The read paths are guarded too, because none of them is write-free on every store. On Windows their diagnosis of a store at rest with sidecars reads a copy (*Startup diagnosis*); on POSIX, and for every other read, it is a live open. `connect_read` is a plain `sqlite3.connect` with no `mode=ro`. The last connection to a WAL DB folds the `-wal` into the file and deletes the sidecars on close, and an open in an existing directory creates a missing DB file. `connect_read` is shared across MK, M2 and E3, so it is not made read-only here.

**Limits:**
- Library calls outside the CLI meet the same admission at every framework open (`_db._open` → `admit_state_path`). The guard adds only that a refusal happens before any handler.
- Admission alone does not let a CURRENT migrate its marked stores. `MigrationRunner.migrate_up` on a marked path reads its pending work from a byte copy. It applies nothing without a `MigrationAuthority` from `migration_admission.authorize_build_migration` (re-checked before the hook), so only a release's `release-build` migrates a productive store, in its own store generation. A marked store is never created by a migration; the one exception is a `RecoveryAuthority` building its own replacement path.
- Marked roots are protected, and so is the active release's own configured state root while it is absent or unmarked (`UNMARKED_PRODUCTION_ROOT`). Any other unmarked path is development state: a missing marker is no proof of a non-productive root.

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

`load_lane_reference(repo_root, machine_config_root, lane_root) -> LaneReference` composes a dev lane's provisioning input in memory: the tracked roster (`MK/governance/seeds/governance_baseline.json`, `EC/registry/seeds/registry_baseline.json`, `MK/governance/authz_manifest.json`) plus the machine input in `machine_config_root` (`client_topology.local.json`: `client_id`, `workspace_root`, `bindings[]`; `registry_placement.local.json`: the six seedable-local keys per profile). It opens no store, writes no file and adds no environment variable. Only `lane_provision`, `lane_reset`, `reference_intake` and Epoptis `database_reporting` import it; it, `lane_provision` and `lane_reset` are the only persistence modules that import MK or EC directly at import time (MK and EC keep every rule; EC never imports MK for this). Its per-entry rules are public too (`compose_topology_client`, `check_placement_entry`, `compose_registry_row`, `check_row_generatable`, and the file readers `read_topology_file` / `read_placement_file`); the lane composition runs them for every entry, `reference_intake` for the introduced ones only. Its file-only loaders are public for `reference_intake`: `load_reference_baseline(tree_root, source)` (`GOVERNANCE_SOURCE`, `REGISTRY_SOURCE`; `ReferenceSource.dir(tree_root)` locates the owner directory through the tree's own layout, `state_root.tree_layout`, and refuses `SOURCE_NOT_READY` on an invalid manifest) validates one baseline against that tree's own migrations and classification manifest and returns a `ReferenceBaseline` (rows, public/local columns, the full `column_classes` map of the ID table, the parsed manifest); `load_reference_manifest(tree_root)` loads that tree's authz manifest. Both refuse `SOURCE_NOT_READY`.

`LaneReference` (frozen): `governance_schema_version`, `registry_schema_version`, `client_ids`, `profile_ids`, `topology` (MK `ClientTopology`: kind, name, description and visibility from the roster, workspace root and bindings from the machine file), `topology_plan` (MK `build_topology_plan` of it), `registry_rows` (`RuntimeInstance`: baseline row + placement + one synthesized `last_updated`/`registered_at`), `authz_manifest` (read-only mapping), `topology_target` (`resolve_topology_path()`).

Every refusal raises `LaneReferenceRefused(code, subject, detail)` before anything is returned; the first one stops it:

| Code | Refused when | Owner check reused |
|---|---|---|
| `SOURCE_NOT_READY` | a baseline's role/owner, schema version (vs. `db_registry.expected_version` over the repo's migrations), table or column set (vs. the seedable-public set of its classification manifest) is off; the authz manifest does not load | `expected_version`, `classification.load_manifest`, MK `authz_manifest.load_manifest` |
| `LANE_ROOT_MISMATCH` | `repo_root`, `lane_root` and the executing code root are not one canonical directory | `state_root.release_manifest_path` |
| `TOPOLOGY_TARGET_OUTSIDE_LANE` | the MK topology path (incl. `OS_ORGANISM_INSTANCE_DIR`) lies outside the lane, or the override is invalid | MK `resolve_topology_path` |
| `MACHINE_CONFIG_NOT_ABSOLUTE` / `_MISSING` / `_INSIDE_LANE` | the machine root is relative, absent (or a machine file is), or inside the lane | — |
| `MACHINE_CONFIG_IN_GIT_WORKTREE` / `_PRODUCTION_ROOT` / `_STATE_ROOT` | the machine root is in a checkout, in a production root (itself or an ancestor), or under a productive marker | `dev_checkout_refusal`, `is_production_root`, `productive_marker` (probed on a child, so the root's own marker counts) |
| `MACHINE_INPUT_MALFORMED` | a machine file is not JSON or has a wrong type | — |
| `TOPOLOGY_CLIENT_SET_MISMATCH` / `_UNKNOWN_KEY` / `_ROSTER_CONFLICT` | the client set is not the active roster; a key is unknown (`client_kind`, `display_name`, `description`, `visible_in_ui` are accepted only when equal to the roster) | — |
| `TOPOLOGY_INVALID_BINDING` | a binding's kind/status is not an MK enum, its value is invalid, or the client fails the create invariant | MK `BindingKind`, `LifecycleStatus`, `is_valid_binding_value` (per binding), `check_atomic_create_invariant` |
| `PLACEMENT_UNKNOWN_PROFILE` / `_MISSING_PROFILE` / `_UNKNOWN_KEY` / `_MISSING_KEY` | placement ids or keys differ from the baseline profiles and the seedable-local set | EC classification manifest |
| `AUTHZ_REQUIRED_CLIENT_MISSING` | a manifest role with `required` true has no active roster client (subject: that client id); checked before the plan is built | the manifest's own `required` field |
| `AUTHZ_CONFLICT` / `AUTHZ_FLAG_WITHOUT_ROLE` | a roster flag contradicts the plan's grant intent, or is set for a client the plan writes nothing for | MK `build_topology_plan` (`grants`); no copied role map |
| `PROFILE_CLIENT_NOT_ACTIVE` | a profile's `client_id` is not an active roster client | — (the rule `RegistryTooling` checks against the store) |
| `REGISTRY_ROW_INVALID` / `CONTAINER_NAME_COLLISION` / `NOT_GENERATABLE` | the composed row fails the write model, collides on `container_name`, or would not generate | EC `InstanceWriteModel`, `container_name_collisions`, `check_generatable` |

Limits: the topology target is whatever MK resolves; with `OS_ORGANISM_INSTANCE_DIR` unset it is the checkout's `MK/governance/config/` (inside the lane by the root rule).

### Lane state plan (`lane_provision.plan_lane_state`)

`plan_lane_state(lane_root, reference: LaneReference) -> LanePlan` classifies a dev lane's four stores (governance, registry, access, assessment) without writing the lane. Order: the state root (`state_root.resolve_state_root(bundle_root=<lane_root>/Gepetto)`, resolved canonically); a scratch directory from `tempfile.mkdtemp` that must lie outside the lane; `recovery.held_by_a_process` on every store file and sidecar (`-wal`, `-shm`, `-journal`) before any copy; byte copies of each store with its sidecars into the scratch directory; every reader opens only the copies. The lane's state root stays byte-identical (the only lane read besides the copies is the topology file, through MK `load_client_topology`). The scratch directory is removed on return.

Per store, `startup_integrity.classify` on the copy decides schema, damage and identity. The identity origin is the stamp's `created_from`, read from the copy with `identity.read_identity_origin`. "Nothing beyond the seed" compares the copy's domain-table keys (primary key, else whole row) with a scratch `migrate_up` (+ `apply_seeds` for governance) of the same spec.

Classes (`LaneClass`):

| Class | When | Steps |
|---|---|---|
| `EMPTY` | all four stores absent or without schema | migrate, governance seed, stamp, topology file, apply topology, registry import |
| `PARTIAL` | the registry has no rows and every existing store is this command's own unfinished build: stamped with origin `lane-provision`, or unstamped with nothing beyond its seed rows | the subset still to run, in the same order (seed only for a governance store with no domain rows, stamp only for unstamped stores, topology file only when absent) |
| `COMPLETE` | the registry has rows; all four stores at code schema and stamped (any origin); the governance semantic family passes; every registry row passes the EC write model and generator | none |

`LanePlan` (frozen): `lane_class`, `lane_root`, `state_root`, `stores` (one `StoreFinding` per store: `role`, `db_path`, `present`, `schema_ok`, `current_version`, `expected_version`, `stamped`, `origin`, `domain_rows`, `seed_only`), `registry_rows`, `topology_target`, `topology_file` (`absent` / `equal`; `not_compared` for COMPLETE), `steps` (`LaneStep(kind: LaneStepKind, targets)`). `apply_topology` covers roster, bindings and authz. COMPLETE is not compared with the reference's rows.

Every refusal raises `LaneStateRefused(code, subject, detail)`; the first one stops it:

| Code | Refused when | Owner check reused |
|---|---|---|
| `STATE_ROOT_OUTSIDE_LANE` | the resolved state root is not inside `lane_root` (`paths.data_dir` can point anywhere) | `config.loader` via `resolve_state_root` |
| `STATE_ROOT_PRODUCTIVE` | the state root carries, or lies under, a productive-state-root marker | `state_root.productive_marker` (probed on a child) |
| `SCRATCH_INSIDE_LANE` | the scratch directory would lie inside the lane | — |
| `STORE_HELD` | a store file or sidecar is held by a process | `recovery.held_by_a_process` |
| `STORE_NEEDS_MIGRATION` / `STORE_NEWER_THAN_CODE` | `schema_drift` below / above the code's version | `classify` (`bootstrap.check`) |
| `STORE_DAMAGED` | `file_header_corruption` | `classify` (`PRAGMA integrity_check`) |
| `STORE_FOREIGN_IDENTITY` | `non_authoritative_db` (stamp names another role or owner) | `classify` (`identity.verify_identity`) |
| `TOPOLOGY_FILE_MISMATCH` | EMPTY or PARTIAL, and the existing topology file at `reference.topology_target` does not load or differs from `reference.topology` | MK `load_client_topology` |
| `REGISTRY_NOT_COMPLETE` | the registry has rows, but a store is absent or unstamped, the semantic family finds a fault or cannot run, or a row fails | MK `RequiredRowCheck`, `ReconstructionDriftCheck`, `GrantsShapeCheck`, EC `CrossDbReferenceCheck` (through `classify`, wired as `cli._startup_semantic`, oracle from `reference.topology_target`); EC `InstanceWriteModel`, `check_generatable` |
| `STATE_UNCLASSIFIED` | any other state: a registry without rows beside a store that is not this command's own build, a stamped governance store without its seed row, `needs_adoption`, an unresolvable state root, a failed copy | — |

Limits: Assessment is judged with persistence checks only (no E3 import). The held probe is side-effect free on Windows only (exclusive `CreateFileW`, no SQLite connection); on POSIX it opens the store file with SQLite (`BEGIN EXCLUSIVE`, whose close can fold its WAL) and does not probe `-wal`/`-shm`. The `DbSpec` templates come from `DEFAULT_DB_REGISTRY`, which resolves the executing checkout's ambient state root as a path only.

### Lane state apply (`lane_provision.apply_lane_state`)

`apply_lane_state(plan: LanePlan, reference: LaneReference) -> LaneApplyResult` builds or resumes the lane `plan.lane_root`. Order:

1. Re-plan with `plan_lane_state` (its refusals propagate); a different class or step list refuses `PLAN_CHANGED`. COMPLETE returns a NOOP result and writes nothing.
2. Serialize `reference.topology` (every field MK's loader reads), write it to a scratch file, read it back through MK `load_client_topology` and compare `(version, clients)` in full: a mismatch refuses `TOPOLOGY_ROUNDTRIP_MISMATCH` before any database change.
3. `recovery.held_by_a_process` on every store file and sidecar again.
4. Exactly the plan's steps, in order, per target, through the owners' writers:

| Step | Writer |
|---|---|
| `migrate` | `MigrationRunner(path, spec.migrations_dir).migrate_up()` (Assessment included, on its `DbSpec`) |
| `governance_seed` | `apply_seeds(..., force=False)` |
| `stamp` | `identity.stamp_identity(..., created_from=LANE_PROVISION_ORIGIN)` |
| `topology_file` | atomic write (temp file + `os.replace`) at `reference.topology_target`, read back and compared as in 2; an existing equal file is kept (the plan then has no such step) |
| `apply_topology` | MK `apply_topology(reference.topology, store=MKStore, tooling=GovernanceTooling, manifest=<reference manifest>, reset_grants=True)` |
| `registry_import` | `RegistryTooling(RegistryStore, mk_store=MKStore(governance), reconcile_hook=None, snapshot_hook=make_auto_snapshot_hook("registry", path)).import_instances(reference.registry_rows, clear_first=True)` |

5. Re-plan: anything but COMPLETE refuses `NOT_COMPLETE_AFTER_APPLY`.

Topology file round trip: the same serialized text is checked twice through MK `load_client_topology` — once in scratch before any write (step 2), once at `reference.topology_target` after the atomic replace — and both must read back `(version, clients)` equal to `reference.topology` and not `template_only`. Apply never rewrites an existing file (only `--reset-state` moves it aside first): equal, the plan has no `topology_file` step; different, the plan refuses `TOPOLOGY_FILE_MISMATCH` and apply writes nothing.

Resume rule: a failing writer refuses `STEP_FAILED` with the step (`LaneApplyRefused.step`) and the store (`subject`). No rollback, no cleanup. Every step boundary of the order migrate → seed → stamp → topology file → `apply_topology` → import leaves a state the planner classifies PARTIAL (stores this command built: stamped `lane-provision`, or unstamped and seed-only; topology file absent or equal), so the next `plan_lane_state` + `apply_lane_state` runs only the remaining steps. `apply_topology` and `registry_import` are always planned for PARTIAL (`reset_grants=True`, `clear_first=True` make them repeatable). Apply's actor and stamp origin are `lane-provision`.

`LaneApplyResult` (frozen): `initial_class`, `steps_run` (empty for the NOOP), `final` (the COMPLETE re-plan), `noop`.

Limits: `max_lines` and `max_bytes` are per-instance operating values, not provisioned state; apply writes none and the lane reference carries none.

### Lane provision (`cli lane-provision`)

`python -m os_organism.persistence lane-provision --machine-config <absolute-dir> [--dry-run]`. The only other option is `--reset-state` (Lane state reset below); there is no `--force`.

The lane is the executing code root, `state_root.release_manifest_path().parent` (the directory `release-identity` reads); no environment variable or flag selects it. The handler (`cli.cmd_lane_provision`) imports `lane_reference` and `lane_provision` inside the function, then runs `load_lane_reference(lane, <machine-config>, lane)` → `plan_lane_state` → (`--dry-run`: print and stop) → `apply_lane_state`. It holds no rule of its own: no state inspection, path check or retry. The productive-state guard of `main()` runs before it as for every command.

Output, one plain-text line each (stdout; the refusal line on stderr):

```
lane-provision | PLAN | <EMPTY|PARTIAL|COMPLETE> | lane=<LaneRoot>
lane-provision | STEP | <kind> | <target>, <target>        (one per due step, in order)
lane-provision | DRY-RUN | nothing written                 (--dry-run only)
lane-provision | APPLIED | <built|resumed|noop> | COMPLETE   (built: from EMPTY; resumed: from PARTIAL; noop: COMPLETE before)
lane-provision | REFUSED | <code>[ | step=<kind>] | <subject> | <detail>
```

`<code>` is the `LaneRefusal`, `LaneStateRefusal` or `LaneApplyRefusal` value; `step=` appears for an apply refusal after the first write (`STEP_FAILED`). No file contents are printed; the detail is the owner's refusal text.

Exit: `0` APPLIED (always COMPLETE) or a refusal-free DRY-RUN; `1` any REFUSED line (reference, state or apply refusal, failed step); `2` argparse usage error.

It never touches production or another lane: `load_lane_reference` refuses a lane root other than the executing code root and a machine-config directory inside the lane, in a Git worktree or under a production root; `plan_lane_state` refuses a state root outside the lane or under a productive-state-root marker, before apply writes anything.

### Lane state reset (`lane-provision --reset-state`; `lane_reset.plan_lane_reset` / `reset_lane_state`)

`python -m os_organism.persistence lane-provision --machine-config <absolute-dir> --reset-state [--dry-run]` replaces **Registry and Governance** of the executing lane and rebuilds them through the existing `apply_lane_state`. Access, Assessment and logs are only ever read (copied for judging); the topology file is rewritten only here. There is no `--force` and no rollback; persistence verifies no service stop — stop the lane first (`os stop`).

`plan_lane_reset(lane_root, reference) -> LaneResetPlan` is the preview, write-free like `plan_lane_state` (copies only): `replaced` (`ResetStore(role, db_path, present)` for registry, governance), `kept` (access, assessment), `topology_target` / `topology_present`, the current `client_ids` (every governance row, inactive included) and `profile_ids`, `dropped_client_ids` / `dropped_profile_ids` (current minus the reference's), `rebuild_steps`, `refusals`, `confirmation` (`RESET <lane root folder name>`). It raises `LaneStateRefused` when it cannot judge the lane (root, scratch, `STORE_HELD`, a damaged / drifted / foreign Registry or Governance).

`reset_lane_state(plan, reference, *, confirmation) -> LaneResetResult` (`pre_reset`, `topology_aside`, `applied`, `post_reset`, `prune_failed`). Order:

1. Re-plan with `plan_lane_reset`: the first listed refusal raises; a lane that differs from the preview (stores present, topology file, ID sets, rebuild steps) is `RESET_STATE_CHANGED`.
2. `confirmation` must equal `plan.confirmation` exactly (case-sensitive), else `RESET_NOT_CONFIRMED`. **Nothing is changed up to here.**
3. `pre_reset` snapshots, Registry then Governance (present stores only), through `snapshot_producer.produce_validated_snapshot` (classify-gated, `integrity_check`-verified).
4. The topology file is moved aside as `<name>.pre-reset.<UTC %Y%m%dT%H%M%SZ>` (`os.rename`, never overwrites).
5. Registry, then Governance: the store file is removed first — while any connection holds it Windows refuses the removal (sharing violation, `PermissionError`), so **the removal is the exclusivity gate** and nothing of that store is removed — then its `-wal`/`-shm` through `_db.remove_wal_sidecars`; a sidecar left behind refuses.
6. `plan_lane_state` on the lane must be PARTIAL with exactly `RESET_REBUILD_STEPS` (migrate governance+registry, governance_seed, stamp governance+registry, topology_file, apply_topology, registry_import); then the existing `apply_lane_state` runs (it re-plans and refuses a changed state).
7. `post_reset` snapshots, Registry then Governance, each of which must be recovery's first candidate (`recovery.scan_restore_candidates` + `first_valid`).

**Recovery order.** Recovery restores the lexicographically last valid snapshot name (`<stem>.<UTC second>.v<n>.<tag>.snapshot.db`); inside one second `pre_reset` sorts after `post_reset`. A `post_reset` snapshot that is not recovery's first candidate is deleted and named again after a 0.5 s wait (at most 12 attempts, else `RESET_RECOVERY_ORDER`); a snapshot name already taken in this second (a repeated reset) is likewise named again later. No recovery code changes; the `pre_reset` snapshots stay.

**Retention.** The reset retains the newest 10 `pre_reset` and 10 `post_reset` snapshots per store (the snapshot primitive's per-tag default) and, after a successful reset, the newest 10 `<name>.pre-reset.<ts>` topology files (`TOPOLOGY_ASIDE_KEEP`); an older one that cannot be removed leaves the reset COMPLETE, is logged as a warning and is named in `prune_failed`.

| Code | When | Changed so far |
|---|---|---|
| `RESET_DROPS_CLIENT` / `RESET_DROPS_PROFILE` | a current client ID (inactive included) / profile ID is not in the lane reference | nothing |
| `RESET_REBUILD_NOT_OWN` | `plan_lane_state` on a scratch copy without Registry and Governance (the lane's bundle config, copies of Access and Assessment, no topology file) is refused or not PARTIAL with exactly the rebuild steps: a kept store is not this command's own build (a lane built by other means); the text points to *Lane state rebuild* below | nothing |
| `RESET_STORE_UNSTAMPED` | a replaced store has no identity stamp: its snapshot could not be restored (`restore` checks identity) | nothing |
| `RESET_STORE_LEFTOVER` | a `-journal` beside a replaced store, or a sidecar without its store | nothing |
| `STORE_HELD` (`LaneStateRefused`) | a process holds a store file or sidecar at the preview or the re-plan | nothing |
| `RESET_STATE_CHANGED` | the lane differs from the preview; or after the removal it does not plan the rebuild | nothing / restore points |
| `RESET_NOT_CONFIRMED` | the typed line is not the confirmation (no possible input = `""`) | nothing |
| `RESET_SNAPSHOT_FAILED` | no verified `pre_reset` (nothing removed) or `post_reset` snapshot | restore points |
| `RESET_STORE_HELD` | a store's removal failed because the file is held | restore points; Registry possibly removed |
| `RESET_STEP_FAILED` | moving the topology file, a sidecar removal, or `apply_lane_state` failed (apply's code in the detail) | restore points |
| `RESET_RECOVERY_ORDER` | a `post_reset` snapshot never became recovery's first candidate | the rebuilt lane is COMPLETE |

`LaneResetRefused` carries `restore_points` (the `pre_reset` snapshots and the moved-aside topology file written before the stop); the CLI prints one `RESTORE-POINT` line each.

**After a stop.** Every stop leaves a state a repeated `--reset-state` proceeds from (absent stores need no snapshot and are not removed again; an absent topology file is not moved), or a named refusal with the restore points intact. After a removal a plain `lane-provision` resumes the rebuild (PARTIAL; Access and Assessment are own builds). **Restore path** (attended): `python -m os_organism.persistence restore --db registry|governance --snapshot <pre_reset path>` (works on an absent live store whose store directory exists; `restore` never creates the directory), and copy the `.pre-reset.<ts>` topology file back over the live name.

CLI output (stdout; refusals and restore points on stderr):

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
lane-provision | REFUSED | <code> | <subject> | <detail>
lane-provision | RESTORE-POINT | <path>
```

Exit: `0` reset COMPLETE or a refusal-free dry run; `1` any refusal (a preview refusal prints after the preview, also with `--dry-run`); `2` usage error. The confirmation is one line read from stdin (`input()`); end of input or no readable stdin is `""`, i.e. cancelled.

### Lane state rebuild

For a lane the command refuses: `RESET_REBUILD_NOT_OWN` (a kept Access or Assessment store is not this command's own build, a lane built by other means), or a `lane-provision` refusal such as `REGISTRY_NOT_COMPLETE`. An older lane that passes every check is `COMPLETE` and needs nothing. A refusal is not a permission to delete: look at its cause first; the rebuild is the operator's decision.

`--reset-state` replaces Registry and Governance only. `lane-provision` builds a lane only from `EMPTY` (all four stores absent or without schema) or resumes `PARTIAL` (*Lane state plan*); it never replaces or removes an existing store. A rebuild therefore starts from a lane without its four stores:

1. **Stop the lane** (`<LaneRoot>\bin\os.cmd stop`) and check that no process runs from it (`<LaneRoot>\bin\os.cmd status`, and no process whose executable or command line lies under the lane root). The planner refuses a held store file or sidecar (`STORE_HELD`), but it does not see a process that holds no store.
2. **Decide what is worth keeping.** The operator decides. The rebuild discards the lane's rows; the backup below keeps them.
3. **Back up, a manual step.** No command moves or deletes a store, because a store is only ever replaced by `--reset-state` (Registry and Governance) or restored from a snapshot. Move the four store directories `<state root>\<role>\` (registry, governance, access, assessment; dev lane state root `<LaneRoot>\os_organism\var\data`, `paths.data_dir`) to a backup folder outside the lane. Each directory carries the DB, its sidecars and its `snapshots/`. Copy the topology file (`resolve_topology_path()`: `<LaneRoot>\os_organism\MK\governance\config\client_topology.local.json`, or the instance dir when `OS_ORGANISM_INSTANCE_DIR` is set) into the same folder, and verify the copy (same SHA-256 as the original).
4. **Dry run:** `python -m os_organism.persistence lane-provision --machine-config <absolute-dir> --dry-run` on the lane's interpreter must print `PLAN | EMPTY` and the step list (migrate, governance seed, stamp, topology file, apply topology, registry import). The lane keeps an existing topology file that equals the lane reference, and then there is no topology-file step. A differing one refuses `TOPOLOGY_FILE_MISMATCH`. Remove it only after its copy is verified, then repeat the dry run. Any other class or `REFUSED` line: stop.
5. **Build, repeat, start, stop.** The same command without `--dry-run` prints `APPLIED | built | COMPLETE` with exit 0. Running it again must print `APPLIED | noop | COMPLETE`. Then `<LaneRoot>\bin\os.cmd start` and `stop`. A failed step leaves a `PARTIAL` lane, and the same command resumes it (*Lane state apply*).
6. **Backup and back-out.** The backup is deleted only on the operator's explicit decision. To back out, stop the lane, set the new store directories and the new topology file aside, then move the backed-up ones back.

Preconditions are those of *Lane provision*: the lane is the executing code root, the machine-config directory is absolute and outside the lane, a Git worktree and a production root, the topology target lies inside the lane, and the state root lies inside the lane and under no productive-state-root marker.

### Store comparison (`store_compare.compare_stores`)

`compare_stores(before, after, declaration=ChangeDeclaration(), *, example_cap=5) -> dict` checks what a migration of a scratch store copy preserved. It opens both files read-only (`mode=ro`, one read transaction each), writes nothing, and returns a deterministic JSON-serializable report: `verdict`, both sides' path, `encoding`, `user_version` and `application_id`, `counts`, `findings`, `changes` (one entry per declared change) and `tables` (`disposition`, stable `key`, row counts).

| Rule | Behaviour |
|---|---|
| Default | Every table and schema object not declared is PRESERVE. Any difference is a finding; any finding is `BLOCK`. Findings name the code, the object, and the column where one applies; examples carry real values, capped per finding at `example_cap` (text/blob rendered to 512 characters). |
| Rows | Matched on the schema's stable key: a primary key with NOT NULL columns or a single `INTEGER PRIMARY KEY`, else the narrowest non-partial UNIQUE index over NOT NULL columns. Never the implicit rowid. A keyless table, or a key that turns out not unique, is compared as a multiset of complete rows, so duplicate counts matter. |
| Values | Storage class plus exact payload: `1`, `1.0` and `'1'` differ; reals compare bit-exactly; text and blob compare as bytes. |
| Schema | Exact stored SQL of every table, index, view and trigger, plus each table's columns (type, NOT NULL, default, PK position, hidden), foreign keys and index key columns/flags. The file's `encoding`, `user_version` and `application_id` are compared too. `sqlite_stat*` is ignored. `sqlite_sequence` rows are compared per table. A virtual table is `UNSUPPORTED_OBJECT` (BLOCK). |
| `_schema_version` | Append-only unless declared: existing rows are preserved, and added rows need a version above the highest before (`SCHEMA_VERSION_NOT_APPENDED`). |
| Declared change | `DeclaredChange(objects, assertion, reason, intentional_loss)` names `sqlite_master` objects. A table covers its columns, rows, foreign keys, `sqlite_sequence` row and automatic indexes; named indexes, views and triggers are declared by name. It is exempt from PRESERVE only when the owner `assertion(before_conn, after_conn)` returns no violations. `DECLARED_WITHOUT_ASSERTION`, `ASSERTION_VIOLATED`, `ASSERTION_FAILED` (raised, or returned a non-iterable) and `DECLARED_OBJECT_UNKNOWN` are BLOCK. |
| Loss | Rows removed, non-NULL values of dropped columns or tables, and values overwritten by NULL, measured per change. Loss in a change without `intentional_loss` is `UNDECLARED_LOSS` (BLOCK). Measured loss in an `intentional_loss` change makes the verdict `LOSS_CONSENT_REQUIRED` (no other finding); consent is not decided here. |

`StoreCompareRefused.code`, raised before any open: `STORE_PRODUCTIVE` (a `productive_marker` above either path, valid or not), `STORE_NOT_A_FILE`, `SAME_STORE_FILE`, `DECLARATION_INVALID` (empty objects, an object declared twice, a non-callable assertion). Memory: per table, the before side of a keyed table is held in a dict and the after side streamed against it; keyless tables are held as two multisets. A read-only open of a WAL-mode file may leave empty `-wal`/`-shm` sidecars beside the scratch copy.

### Migration rehearsal (`migration_rehearsal.rehearse_store`)

`rehearse_store(spec, snapshot, expected_sha256, scratch_dir, *, example_cap=5, keep_scratch=False) -> dict` rehearses one store's pending migrations on a copy of a snapshot and returns a verdict record. `rehearse_role(role, ...)` does the same for a `DEFAULT_DB_REGISTRY` role. Both refuse Governance and Registry (`REFERENCE_ROLE_REQUIRES_RELEASE`): those roles carry a reference artifact and are rehearsed only by `rehearse_release` (below). The three steps are public:

| Step | Behaviour |
|---|---|
| `prepare_rehearsal` | Byte-copies the snapshot into the new directory `<scratch_dir>/rehearsal-<spec.name>/` as `reference.db` (pristine) and `working.db`, hashing the source while reading. The source is only read as bytes, never opened with SQLite and never written, so a snapshot under a productive marker may be named. On `working.db` it then runs `integrity_check`, `identity.verify_identity` (role/owner) and `applied_schema_version`. |
| `apply_rehearsal` | Runs the pending migrations on `working.db` only, one `MigrationRunner.migrate_up(target=v)` per version, with no snapshot hook. Records `version`, `file`, `sha256` and `status` (`applied`/`failed`/`not_run`, plus `error`) in order. After each step it folds the WAL and keeps a byte copy `after-<v>.db` (the last step is `working.db`). The first failure stops the run (`MIGRATION_FAILED`, `to_version` = the version reached). A migration file whose bytes change during its step is `MIGRATION_FILE_CHANGED`. |
| `inspect_rehearsal(applied, declarations, *, example_cap=5, reference=None, state=None, migrated=None, extra_reasons=())` | On `working.db`: `integrity_check`, `foreign_key_check`, and schema version = `expected_version(spec)`. Then `compare_stores(before, after, <that migration's declaration>)` for every applied step; with nothing pending, `reference.db` against `working.db` with no declaration. `migrated` (a byte copy taken right after the migrations) stands in for `working.db` in those comparisons, so a later reference step is never judged as a migration. Any failed check, BLOCK comparison or `extra_reasons` entry is BLOCK; a LOSS_CONSENT_REQUIRED comparison passes through. A Governance or Registry record without `reference` is refused (`REFERENCE_ROLE_REQUIRES_RELEASE`). |

**Declarations.** An owner declares a migration's intended change in `<migrations_dir>/rehearsal_declarations.py`, as `DECLARATIONS = {version: DeclaredChange | (DeclaredChange, ...)}`. Runner discovery reads only `NNN_<desc>.sql`, so it ignores the file. A migration without an entry may change nothing but `_schema_version`. `load_declarations` executes the file from the bytes it hashes, writes no bytecode and runs in the caller's interpreter (owner assertions use stdlib and `os_organism.persistence` only). An unloadable file, a missing `DECLARATIONS` mapping, a version without a migration file, or a value that is not a `DeclaredChange` is `DECLARATION_INVALID`.

**Record** (`record_version` 2, JSON-serializable, no path and no time):
- `role`, `store` {db_role, schema_owner}
- `source` {file, sha256, bytes, schema_version}
- `candidate`: `{kind: release, commit, tag, rehearsal}` from `state_root.release_identity()`, or `{kind: dev}`
- `declarations` {file, sha256}, `migrations[]`, `apply_error`, `from_version`, `to_version`
- `checks[]`
- `comparisons[]` {version, verdict, findings [code, object, column, count], changes [objects, assertion, blocked, intentional_loss, loss]}
- `state`: `MUTATED` (a migration is pending, or at least one ADD applies), `DEPENDENCY` (no own change, but its data is a precondition of another role's ADD: Governance when Registry ADDs profiles), `OBSERVED` (NOOP / REPORT only)
- `reference`: `null` for a role without a reference artifact (Access, Assessment); never `null` for Governance and Registry (see Release rehearsal)
- `approvals_required[]`: every PL approval the record needs, each on its own (one never covers another):
  - `CONFLICT_EXCEPTION` {kind, db, id, fields (differing field names), differences_digest, proof} — a CONFLICT row the owner proves valid under candidate code (see Release rehearsal)
  - `INTENTIONAL_LOSS` {kind, db, version, objects, loss {rows_removed, dropped_non_null_values, values_overwritten_by_null}} — one per declared `intentional_loss` change of a LOSS_CONSENT_REQUIRED comparison, with the loss exactly as measured
- `verdict` `PASS | BLOCK | APPROVAL_REQUIRED`, `reasons[]`: BLOCK with any reason (an approval never overrides it), else APPROVAL_REQUIRED while `approvals_required` is not empty, else PASS. `LOSS_CONSENT_REQUIRED` remains a comparison verdict in `comparisons[]`.
- `record_digest`: sha256 over the canonical JSON (sorted keys, compact) of every other field, recomputable with `record_digest(record)`

The module persists nothing; the rehearsal directory is removed afterwards unless `keep_scratch`.

`RehearsalRefused.code`, raised before any migration, with the rehearsal directory removed:
- `SOURCE_NOT_A_FILE`, `SOURCE_HASH_MISMATCH`
- `SCRATCH_PRODUCTIVE` (`productive_marker`, probed on a child), `SCRATCH_IN_CODE_ROOT`, `SCRATCH_OCCUPIED` (the rehearsal directory exists)
- `COPY_DAMAGED`, `COPY_IDENTITY` (unstamped or divergent), `COPY_NO_SCHEMA_VERSION`
- `DECLARATION_INVALID`, `CANDIDATE_IDENTITY_INVALID` (an unreadable `release.json`)
- `REFERENCE_ROLE_REQUIRES_RELEASE` (Governance or Registry outside `rehearse_release`), `REFERENCE_ROLES_MISSING` (`rehearse_release` without both of them)

### Release rehearsal (`migration_rehearsal.rehearse_release`)

`rehearse_release(snapshots, scratch_dir, *, outgoing_root, candidate_root, instance_dir, governance_tooling, registry_tooling, actor="release-rehearsal", specs=None, example_cap=5, keep_scratch=False) -> ReleaseRehearsal` rehearses one release over every role in `snapshots` (`{role: (snapshot, sha256)}`, Governance and Registry required; `specs` overrides `DEFAULT_DB_REGISTRY` per role). `governance_tooling(<governance working copy>)` returns a `GovernanceTooling`; `registry_tooling(<registry working copy>, <governance working copy>)` is a context manager yielding a `RegistryTooling` whose MK store reads that Governance copy (`reconcile_hook=None`). Both are caller-supplied, so persistence adds no import of them.

1. Every role: `prepare_rehearsal` and `apply_rehearsal`; the migrated working copies of Governance and Registry are byte-copied (`migrated.db`).
2. Reference step, Governance first, on the working copy: `diff_reference` (unchanged → judges nothing), `judge_store`, then for the ADD IDs only: `introduced_without_role` (any → `AUTHZ_ROLE_MISSING`, before any input is read or anything written; an introduced ID already in production is NOOP and needs no role), `read_topology_inputs`, then each `ADD` through `add_governance_client`.
3. Registry: `diff_reference`, `judge_store`, then (unless Governance is BLOCK → `GOVERNANCE_BLOCKED`) `read_placement_inputs` for the ADD IDs and each `ADD` through `add_registry_profile`; its client check therefore sees the Governance ADDs of the same rehearsal.
4. After a role's ADDs: the store checks of `inspect_rehearsal`; `compare_stores(migrated.db, working.db)` with one declared change over the ADD tables (Governance `clients`, `client_bindings`; Registry `runtime_instances`) whose assertion holds only if every existing row is unchanged, every new row belongs to an added ID and every added ID has its row (else `REFERENCE_COMPARISON_BLOCK` / `_REFUSED`); a second `judge_store` in which every former ADD is NOOP (else `REPLAY_NOT_NOOP`).

A `ReferenceRefused` records its code as the reason; a BLOCK verdict records `REFERENCE_INTRODUCED_DIFFERENT`. A CONFLICT is proven on the working copy under candidate code (`reference_intake.prove_conflict`): Governance asks MK `judge_client` with the client's role from the candidate `authz_manifest.json` (a missing role or an authorization flag the role does not permit is INCOMPATIBLE); Registry runs EC's write model, `check_generatable` and the container-name check on the row as stored (`lane_reference.prove_registry_row`). **Conflict-exception topology rule** (`migration_rehearsal._undeclared_by_topology`, Governance only, applied after the owner proof passed): a Governance CONFLICT is approvable only when `<instance_dir>\client_topology.local.json` is readable, its `clients` list holds exactly one entry whose `client_id` is the ID, and for every differing field that entry has the key with the value production keeps, of the same type (a stored integer `visible_in_ui` is compared as its boolean). The entry is not judged otherwise. Each field that fails is a value-free finding `<field>: not declared (client_topology.local.json…)` naming why: the reader's refusal code, `no entry for this client`, `the client is declared twice`, `has no such key for this client`, or `declares another value than the one production keeps`; any finding leaves the row unproven. The start preflight's reconstruction (MK C3), also run by the build's conformity step, builds the row from the candidate reference and that topology, so an undeclared kept value would be refused there as drift. Not proven → `REFERENCE_CHANGED_DIFFERENT` (BLOCK); proven → no reason, the row is never written, its `ids` entry stays CONFLICT and one CONFLICT_EXCEPTION is required, with `proof` `{owner: MK, check: judge_client, verdict: COMPATIBLE}` or `{owner: EC, checks: [InstanceWriteModel, check_generatable, container_name_collisions], verdict: PASS}`. Any reason makes the role BLOCK. A step after a blocked migration does not run (`skipped: MIGRATION_BLOCK`).

`ReleaseRehearsal`: `records` (one version-2 record per role, in `snapshots` order), `verdicts` (`{"governance": (IdVerdict, …), "registry": (…)}` of the first judgement, for operator output, outside every digest), `verdict` (BLOCK if any role blocks, else APPROVAL_REQUIRED if any, else PASS).

**Reference block** (value-free: hashes, IDs, field names, verdicts, digests):
- `artifact` {outgoing_sha256, candidate_sha256, unchanged} (`null` if the diff was refused or did not run); `columns[]` {column, outgoing_class, candidate_class}
- `ids[]` {id, origin, verdict, code, differences_digest (sha256 of the typed differing values, `null` without differences)}
- `added[]`; `input_digest` (`entries_digest` of the topology or placement entries used; `null` without ADDs); `comparison` (the store comparison summary, as in `comparisons[]`; `null` without ADDs); `replay[]` {id, verdict}; `skipped`
- Governance: `manifest_sha256` (the candidate `authz_manifest.json`)
- Registry: `governance_record_digest`, `dependencies[]` {profile_id, client_id, client_digest (sha256 of that client's public row in the Governance working copy after the Governance ADDs)}
- `conflicts[]` {id, proven, findings (the owner's failed checks: fields and reasons)}

### Migration admission (`migration_admission`)

Decides whether productive stores may be migrated or rebuilt. `MigrationRunner` and the build's step 4 (`release-build`) use it, and `recovery.execute_recovery_plan` uses `authorize_qualified_recovery`. It never opens a live store: every store read is a byte copy (db plus `-wal`, never `-shm`) in a temp directory outside any productive marker, so the live file and its sidecars stay byte-identical. Its only inputs are `<ProdRoot>\release.lock`, the receipt that lock names, and the executing code's identity. Here `ProdRoot = <identity>.root.parent.parent`, the identity being the building candidate's own (its open `generation_build.BuildContext`). It persists nothing and reads no environment variable.

| Function | Behaviour |
|---|---|
| `pending_from_copy(db_path, migrations_dir)` | `Pending(db_path, version, highest, versions)` from a copy. An absent or empty store refuses `STORE_MISSING` (migration never creates it; recovery applies). A copy that does not read, has no schema version, or meets non-contiguous migrations refuses `PENDING_UNREADABLE`, never "no work". |
| `authorize_build_migration(specs, release_lock, identity, *, scratch_dir=None, instance_dir=None)` | For a store-generation build: `specs` are the build's TARGET stores, `identity` the building candidate's. All-or-nothing; returns `{role: MigrationAuthority}` for the **MUTATED** roles only (a pending migration or at least one added ID). Every refusal comes before any authority exists. Order: (0) without a token: nothing pending → `{}`, pending → `RELEASE_MIGRATION_REQUIRED`. (1) **Lock** — always read with a token: closed key set `pid, op, tag, host, started_at, token, attempt_id`; `op == "release"`; `tag` = identity tag; `token` equal to the argument (a consistency binding, not a secret); `pid == os.getppid()`. (2) **Receipt** `<ProdRoot>\release-ops\<attempt_id>.json` — `receipt_version == 1`, same `attempt_id`, `tag` and `commit`, `phase` `BUILDING`, lists `snapshots[{db, path, sha256}]` and `rehearsals[{db, record}]`; `outgoing_release_id` names the outgoing release by its directory id, the sibling of the executing one (`<ProdRoot>\releases\<outgoing_release_id>`; the release flow writes it from the first receipt write, with `receipt_version`, `rehearsals: []` and `approvals: []`), required when a reference artifact changed. No rehearsal and nothing pending → `{}`. (3) **Every marked role's record** — `record_version` 2 (exactly), recomputed `record_digest`, `role`, `store`, `source.sha256` = the receipt's snapshot entry, `candidate` = `{kind: release, commit, tag, rehearsal: false}`, migration versions = pending (none for a role without pending work), each file's `sha256` = disk, `declarations.sha256` = disk, `from_version` = live, `to_version` = code, verdict PASS with no `approvals_required`, or APPROVAL_REQUIRED with approvals and no reason (any other verdict, BLOCK above all, refuses all whatever the receipt carries); then **approvals** — the receipt's `approvals[]` must hold, for every required approval of every record, exactly one entry equal in every field to `approval_entry(required, record, attempt_id, tag, commit)` = the required item (kind, db and its binding) plus `attempt_id`, `tag`, `commit` and that record's `record_digest`; a missing or deviating entry is `APPROVAL_MISSING`, an entry no record requires (or a duplicate) `APPROVAL_NOT_REQUIRED`; an approval is added to the receipt, never to a record; then a non-null block for Governance and Registry (null for the others), `state` = MUTATED / DEPENDENCY / OBSERVED as the pending versions and added IDs say, and the Registry's `governance_record_digest` = the Governance record of the same receipt. (4) **Trees** — a reference role whose artifact is not unchanged: `diff_reference` over the outgoing and executing trees reproduces both artifact sha256 (Governance also `manifest_sha256`). (5) **Targeted live re-check** for such a role that is not MUTATED: `judge_store` on a live copy reproduces the block's `ids` (id, origin, verdict, differences digest); for each Registry dependency whose client Governance does not add while Governance is not MUTATED, the client's public row digest on a live copy equals `client_digest` (`REFERENCE_LIVE_DIFFERENT`, naming the IDs). Live drift elsewhere in a role the release does not write is never looked at. (6) **Inputs** — for each role with added IDs, the input reader on `instance_dir` (default `resolve_instance_dir()`) reproduces `input_digest` (`REFERENCE_INPUT_CHANGED`). (7) **Only then, equivalence** — for every MUTATED role, a copy of the snapshot (sha256 re-checked) and a copy of the store must `compare_stores` PASS with nothing declared. One difference refuses all roles. |
| `MigrationAuthority` | One per MUTATED role. Bound to `db_path`, `versions` (possibly none), the migration files with their sha256, `attempt_id`, `record_digest`, the lock pid/token, and for ADDs `added_ids`, `input_digest`, `artifact` (outgoing, candidate sha256), `outgoing_root`, `candidate_root`, `instance_dir`. `covers(db_path, versions)`, `covers_ids(db_path, ids)` (exactly the added IDs); `recheck()` before use: the same lock holder and token, unchanged migration bytes, and with ADDs the same artifact sha256 and an input that still reproduces `input_digest`. |
| `authorize_qualified_recovery(spec, failure_class)` | Only `missing_empty` (store absent or empty) or `file_header_corruption` (a copy fails `integrity_check`), only on the production root for an admitted marked store, never while `release.lock` exists. Returns a `RecoveryAuthority` whose `permits(path)` is true solely for its own not-yet-existing `<db>.rebuild-tmp.<hex>` beside the store. |

`AdmissionRefused` (a `MarkedStateError`) carries `code` and, for a record mismatch, `field`:
- `NOT_PRODUCTION_ROOT`, `STORE_MISSING`
- `RELEASE_MIGRATION_REQUIRED` (no token, with the release instruction), `RELEASE_LOCK_NOT_HELD`, `RELEASE_RECEIPT_INVALID`
- `PENDING_UNREADABLE`
- `REHEARSAL_RECORD_MISSING`, `REHEARSAL_RECORD_MISMATCH` (`field` = `record_version`, `record_digest`, `role`, `store`, `source`, `candidate`, `migrations`, `declarations`, `from_version`, `to_version`, `reference`, `state`, `governance_record_digest` or `approvals_required`), `REHEARSAL_NOT_PASS` (BLOCK, or a verdict inconsistent with `approvals_required`)
- `APPROVAL_MISSING` (a required approval has no exactly matching receipt entry), `APPROVAL_NOT_REQUIRED` (a receipt entry no record requires, or a second copy)
- `REFERENCE_LIVE_DIFFERENT` (a role the release does not write no longer judges as rehearsed, or a dependency client differs live), `REFERENCE_INPUT_CHANGED` (the productive input of an ADD no longer reproduces its digest, at admission or at `recheck()`)
- `LIVE_SNAPSHOT_DIFFERENT` (the detail lists up to five findings with an example)
- `RECOVERY_UNDER_RELEASE_LOCK`, `RECOVERY_NOT_QUALIFIED`

The runner, the rehearsal and the registry are imported lazily, so the runner imports this module.

### Reference intake (`reference_intake`)

Called by `migration_rehearsal`, `migration_admission` and the `cli` release commands. It answers what a release changes in the tracked reference artifacts and how each touched ID stands in production, reads the productive machine inputs of the introduced IDs, and adds one introduced ID through its owner. Only the two ADD functions write, and only through the tooling the caller passes.

| Step | Behaviour |
|---|---|
| `diff_reference(role, outgoing_root, candidate_root) -> ReferenceDiff` | `role` is `registry` (`registry_baseline.json`, ID `runtime_profile_id`) or `governance` (`governance_baseline.json`, ID `client_id`). Each artifact is validated against its own tree (`load_reference_baseline`) and must hold only portable SQLite values (no bool, list or object); the trees are read as files, no outgoing code is imported. Returns `introduced`, `changed` (`{id: fields}`), `omitted`, `columns` (`ColumnChange(column, outgoing_class, candidate_class)`, kind `added`/`removed`/`reclassified`, over the ID table's full class map), both artifacts' `sha256` and schema versions, and the candidate rows of the introduced and changed IDs. "Changed" compares only the columns public in both trees, so a schema step that adds, drops or reclassifies a column marks no ID changed. `unchanged` (no ID change, no column change, equal hashes) lets the caller skip the production comparison. |
| `diff_authz(outgoing_root, candidate_root) -> AuthzDiff` | Introduced, changed (differing role fields) and omitted role keys of `authz_manifest.json`, plus both hashes. Report only: authorization flags are judged through the governance baseline columns; grants are runtime state (`runtime-never-seed`), never compared or applied. |
| `judge_store(diff, store_copy) -> RoleVerdicts` | Projects the copy with the candidate manifest (`baseline.project_curated`, seedable-public) after checking that its table carries every candidate public column. Introduced: absent → `ADD`, identical → `NOOP`, different → `BLOCK`. Changed: identical to the candidate → `NOOP`, different or row absent → `CONFLICT`. Omitted → `REPORT`, never a refusal. Identity is over every candidate public column. |

Equality (`typed_equal`): `(type, value)`; a bool equals nothing, int ≠ float, floats compare bit-exactly (`float.hex`), `None` (NULL) ≠ `ABSENT`, JSON-text columns as exact strings.

`IdVerdict.line()` is the operator text: `REFERENCE_INTRODUCED_DIFFERENT: <role> <id>: <field> production=<v> candidate=<v>; …` for BLOCK, `REFERENCE_CHANGED_DIFFERENT: …; needs rehearsal PASS and PL exception` for CONFLICT, values as JSON capped at 120 characters. Only public columns are read, so no machine-local value appears. `RoleVerdicts.blocking` lists both kinds.

`ReferenceRefused(code, subject, detail)`, raised before anything is returned: `REFERENCE_SOURCE_INVALID` (unknown role, an unreadable or invalid artifact of either tree; the subject names the tree and file), `REFERENCE_STORE_PRODUCTIVE` (a `productive_marker` above the store path, checked before any open), `REFERENCE_STORE_INVALID` (not a file, not SQLite, or missing the table or a candidate public column). The copy is opened with `connect_read`, so a WAL copy may be folded.

Productive inputs (file reads only; `instance_dir` defaults to `config.loader.resolve_instance_dir()`; nothing introduced → empty input, no file read):

| Step | Behaviour |
|---|---|
| `read_topology_inputs(diff, instance_dir=None) -> TopologyInput` | Governance diff. `client_topology.local.json` (`lane_reference.read_topology_file`); for each introduced `client_id` its entry, judged by the lane per-entry rule `compose_topology_client` against the candidate artifact row: machine keys plus echo keys only, an echoed `client_kind`/`display_name`/`description`/`visible_in_ui` equal to the row (type included), `workspace_root` string or null, every binding valid and the atomic-create invariant held. Entries of other clients are neither required nor judged. `TOPOLOGY_ENTRY_MISSING`: no file or no entry; `TOPOLOGY_ENTRY_INVALID`: unreadable file, an entry declared twice, or an entry the rule refuses (lane code in the detail; an invalid binding value is named, never quoted). |
| `read_placement_inputs(diff, instance_dir=None, *, ids=None) -> PlacementInput` | Registry diff. `registry_placement.local.json` (`read_placement_file`); for each profile to be added (`ids`, default every introduced one; each must be introduced) an entry with exactly the seedable-local keys (`check_placement_entry`) whose values pass the EC write model on the candidate row (`compose_registry_row`). An entry of another introduced profile (one already present in production) is accepted and not used; an entry for a profile the release does not introduce refuses. `PLACEMENT_INPUT_MISSING`: no file or no entry; `PLACEMENT_INVALID`: bad content naming `<id>.<key>`. The release rehearsal and admission pass `ids` = the ADD IDs. |
| `public_row_digest(store_copy, role, tree_root, row_id) -> str \| None` | sha256 of one row's public columns under that tree's contract (`entries_digest({"row": row})`), the digest a Registry ADD's dependency records; refuses a path under a productive marker. |

Both inputs carry `entries` (`{id: entry}` as read) and `digest`: `entries_digest`, the sha256 of the canonical JSON (sorted keys, no whitespace) of exactly the entries used, so it moves with a used entry and not with any other.

ADD through the owners (each refuses an ID the diff does not introduce or the input does not hold):

| Step | Behaviour |
|---|---|
| `add_governance_client(diff, client_id, topology, candidate_root, tooling, *, actor)` | `NewClient` from the candidate artifact row (display fields, visibility, the three flags as bools), the judged topology entry (workspace root, bindings) and the client's own role in the candidate tree's `authz_manifest.json` (`roles[<id>]`), created by `tooling.create_new_client`. MK judges the three together; its verdict text is the refusal (`REFERENCE_ADD_REFUSED`), nothing is reconciled. Refused before any MK call: a row that is not `active` or whose `client_type` is not its kind (`REFERENCE_ADD_REFUSED`; a create writes both), and a client without a manifest role (`REFERENCE_SOURCE_INVALID`, detail `AUTHZ_ROLE_MISSING: introduced client <id> has no entry in os_organism/MK/governance/authz_manifest.json; …`). |
| `introduced_without_role(diff, candidate_root) -> tuple[str, ...]` | Governance diff. The introduced client IDs with no entry in the candidate tree's authz manifest, in diff order. Reads only the candidate tree (the manifest through `load_reference_manifest`): no store, no instance directory, so it runs before production is stopped. A role is required only for an ID that needs an ADD: the preview reports a missing one as WARN, the rehearsal refuses it over its ADD IDs. |
| `add_registry_profile(diff, profile_id, placement, tooling, *, now=None) -> WriteResult` | Candidate row + placement entry, `now` (default current UTC, ISO) as `last_updated` and `registered_at`; EC write model, then `check_generatable` (`REFERENCE_ADD_NOT_GENERATABLE`), then `tooling.add_instance` on the caller's `RegistryTooling` (`reconcile_hook=None`), which runs the write model, the client FK against its MK store and the container-name check against its registry store — a client or profile added earlier in the same release counts. An owner refusal (`ValueError`, `sqlite3.Error`) is `REFERENCE_ADD_REFUSED` with the owner's text. |

Every client a release introduces needs its own entry in the candidate authz manifest; a missing entry is refused, never replaced by a default. An explicitly declared role with every flag false and no extra grants is a role like any other and is judged by MK.

Operator text names IDs, keys, portable values and placement values; binding values never appear. Imports: `reference_intake` imports `MK/governance/tooling` (`NewClient`, `ClientCreationRefused`, `GovernanceTooling`), `MK/governance/store` (`MKStore`) and `EC/registry` `store` / `tooling` (`RegistryStore`, `RegistryTooling`) for `OwnerToolings`, and reaches every other MK and EC rule through `lane_reference`.

### Store generations (`store_generation`, `state_root`)

A capable release keeps the four generation roles (`registry`, `governance`, `access`, `assessment`) of a marked state root in its own store generation. The other store roles (`log`, `epoptis`, `dist`, `deploy-locks`), the deployment binding file and the productive marker stay shared at the state root. `store_generation` defines layout, formats and checks (stdlib only, no `state_root` import); `state_root` resolves and admits; `generation_build` builds.

**Layout and file ownership**

| Path | Content | Written by |
|---|---|---|
| `<state root>\generations\<release id>\` | one generation; `<release id>` = the release's directory name under `releases\`: a single directory name, never `base` (`release_id_problem`) | `release-build` |
| `…\<release id>\generation.json` | the generation record (format below) | `release-build`, atomically (`generation.json.tmp`, fsync, `os.replace`) |
| `…\<release id>\<role>\` | `<role>.db`, `snapshots\`; `registry\backups\`; `access\pending_payloads\` | `release-build`, then the release that owns the generation |
| `<state root>\<role>\` (base layout) | the stores of pre-generation releases | those releases |
| `<ProdRoot>\release-ops\generation-frozen\<release id \| base>.json` | freeze record (format below); ProdRoot = the release root's `..\..` | the release flow (`tools/release/release-common.ps1`); no persistence code writes one |

A release tree is **capable** iff `tools\release\store-generations.v1` exists in it (`tree_is_capable`; content not read, an entry that cannot be inspected counts as present).

**`generation.json` v1** — a JSON object with exactly the keys `kind` (`"gepetto.store-generation"`), `schema_version` (integer `1`), `release_id`, `commit`, `built_from`, `attempt_id`, `state`, `completed_at`, `files`; an extra or missing key is a format mismatch. `state` is `BUILDING` or `COMPLETE`. `built_from` is the release id of the generation the build copied, or `base`; `bootstrap` is a further defined value (Limits below). `completed_at` is `null` while BUILDING and UTC `YYYY-MM-DDTHH:MM:SSZ` at COMPLETE. `files` is `[]` while BUILDING; at COMPLETE one `{role, name, bytes, sha256}` per file (`name` relative to the role directory, forward slashes).

**Freeze record v1** — exactly `kind` (`"gepetto.generation-freeze"`), `schema_version` (`1`), `generation` (a release id or `base`), `operation` `{kind: release | cutover, id}`, `frozen_at` (ISO-8601), `complete` (boolean), `files` (`{role, name, bytes, sha256}`, no role file twice, case-insensitive; an incomplete record lists none). The flow writes it with `complete: false` first (presence already freezes) and completes it later. A receipt binds it by the sha256 of its file bytes (`file_sha256`).

**Membership:**
- A generation directory holds `generation.json` and files in the four role directories; any other file fails both integrity checks.
- A base store (`is_base_store`, names case-insensitive, directly under `<state root>\<role>\`): `<role>.db` with its `-wal`, `-shm`, `-journal`; `snapshots\`; `registry\backups\`; `access\pending_payloads\`; `recovery_breaker.*.json`; `panic_recovery.*.marker`. Anything else in a base role directory is an operator file.
- A freeze record lists every file of its generation but `generation.json` (release id), or every base-store file of the four role directories (`base`).
- A COMPLETE `generation.json` lists every file below its role directories when build step 8 ran, the step-6 snapshots and any sidecar present then included.
- A build copies only each role's `<role>.db` and the files under `access\pending_payloads\`; snapshots and registry backups start empty.

In both integrity checks an unlisted `-shm` or empty `-wal` is tolerated; any other unlisted file, and a reparse point, is a finding.

**Process binding.** A process runs from its physical release tree. `state_root` fixes the code root at import (`Path(__file__).resolve().parents[2]`). The release-level entries `bin\os.cmd` and `bin\os-mcp.cmd` (reached also through the `Gepetto\bin\gepetto*.cmd` pass-throughs) start Python from the physical directory they lie in: if a component of their path is a junction or directory symlink (e.g. started as `<ProdRoot>\current\bin\…`), Windows PowerShell resolves every link on it; a failed resolution exits 2, never falling back to the textual path. `generation_id()` is the release root's directory name iff the code has a valid, non-rehearsal manifest, its tree is capable, and a productive marker (valid or not) lies at or above the state root; otherwise `None` and the code uses the base layout (dev checkout, rehearsal, pre-generation tree, unmarked root). It is not production-gated and not cached. `store_dir(role)` — and so every `DbSpec.db_path` and the registry resolvers — gives a generation role `generation_dir(<id>)\<role>` for code with an id, else `<state root>\<role>`.

**Admission** (`state_root.admit_state_path`: every framework open and the CLI guard; everything re-read on every call). After the marker, production and configured-root checks, code with a generation id is held to its own generation. A refusal is a `GenerationRefused` (a `MarkedStateRefused` carrying its own code, never `NOT_PRODUCTION_ROOT`):

| Code | Raised when the active capable release opens |
|---|---|
| `GENERATION_FROZEN` | a path in its own generation while `generation-frozen\<its id>.json` exists (presence decides: an empty, partial, damaged or uninspectable record freezes); checked first |
| `GENERATION_INCOMPLETE` | a path in its own generation that fails validity (below): no record, BUILDING, another commit, a store file missing |
| `FOREIGN_GENERATION` | a path in another generation or the `generations` directory itself; a base-store path of a generation role; a path that cannot be placed below the state root |

Other paths (shared roles, operator files, the state root itself) are admitted. Code without a generation id gets none of these rules, so a freeze record never stops a pre-generation release.

**Build admission** (`state_root._admit_build`). Code that is not the active release is admitted to a marked path only while a `generation_build.BuildContext` is open in the process (looked up in `sys.modules`, never imported): its `recheck()` passes, the marker's root is the configured state root, the path lies inside the context's target in both its resolved and its absolute spelling, the generation has no freeze record, and its `generation.json` reads BUILDING with this release's id and commit (`building_problem`). Otherwise `NOT_PRODUCTION_ROOT`, the reason appended as `; build admission: …`. Nothing else grants it.

**Checks:**

| Check | What | Run by |
|---|---|---|
| Validity (`validity_problem`) | `generation.json` v1 with exactly its keys; `release_id` = directory name = the expected id; `commit` = that tree's manifest commit; `state` COMPLETE; `<role>\<role>.db` present for all four roles. No sizes, no hashes. | admission of the active release; build check 4 on a capable outgoing generation; the release flow after the build |
| Build integrity (`build_integrity_problem`) | a COMPLETE generation holds exactly the files its `files` lists, sizes and sha256 equal (membership tolerance above). Does not imply validity. | the release flow after the build (`tools/release/release-flow.ps1`) |
| Frozen integrity (`frozen_integrity_problem`) | the source equals its freeze record: every listed file with its size and sha256; layout by `generation` (the state root's base stores, or the generation directory but `generation.json`) | `release-build` steps 1 and 7, which also refuse a listed `-journal` or non-empty `-wal` (a frozen source is at rest) |
| Conformity | each target store classifies OK under the resilience policy (`startup_integrity.classify` with expected version, role and owner, and Governance's startup semantic checks) | `release-build` step 5, on its target only |

Validity and both integrity checks read files and bytes only; no SQLite open.

**Limits:**
- There is no installer. Build check 4 needs `current` to name an outgoing release, so a fresh production root without `current` cannot get a first generation (`BUILD_SOURCE_INVALID`). `built_from` `bootstrap` (`BUILT_FROM_BOOTSTRAP`) is a reserved value no code writes.
- A capable release that is active on a marked root without its own valid generation is refused `GENERATION_INCOMPLETE` on every generation-role store; it never falls back to the base layout.

### Release build (`cli release-build`)

`python -m os_organism.persistence release-build --release-lock <token>` builds the executing candidate's own generation before SWITCH; it is the only productive migration. It runs on the candidate's code as a **direct child of the release flow's pwsh** (the lock's `pid` must be this process's parent). The pre-dispatch guard does not run for it; its only admission is its build context, one per process.

**Preconditions** (`generation_build.open_build_context`, in order; every refusal is an `AdmissionRefused` before any write):

| # | Code | Requires |
|---|---|---|
| 1 | `BUILD_IDENTITY_INVALID` | a valid, non-rehearsal manifest; the tree at `<ProdRoot>\releases\<id>`; capable; no `.git` at or above it; a resolvable state root outside it. Not the active release. |
| — | `BUILD_CONTEXT_OPEN` | no build context already open in the process |
| 2 | `RELEASE_LOCK_NOT_HELD` | a non-empty token; `<ProdRoot>\release.lock` with the closed key set, `op` release, the candidate's tag, the token, `pid` = parent, `attempt_id` a receipt name |
| 3 | `RELEASE_RECEIPT_INVALID` / `GENERATION_FREEZE_INVALID` | the receipt `<ProdRoot>\release-ops\<attempt_id>.json`: version 1, attempt id, tag and commit, `phase` BUILDING, `snapshots` and `rehearsals` lists, and a `generation` block: `outgoing` (non-empty text), `freeze_sha256` (64 lowercase hex), optionally `candidate` `{id, state}` and `retire` (an object), both written by the flow and not read by a build. The freeze record of `outgoing` parses as v1, freezes `outgoing`, is `complete`, and its file sha256 equals `freeze_sha256`. |
| 4 | `BUILD_SOURCE_INVALID` | `<ProdRoot>\current` resolves to another release of this ProdRoot whose directory id equals the receipt's `outgoing_release_id`. Capable outgoing tree: `outgoing` is its id, and its generation is valid against its own manifest; the source is that generation. Pre-generation outgoing tree: `outgoing` is `base`; the source is the state root. Never a fallback to base. |
| 5 | `BUILD_TARGET_INVALID` | the target `<state root>\generations\<this release id>`: a valid id, parent the generations directory, absent; no reparse point below the state root on the target or on the source's `<role>\<role>.db` paths |

`BuildContext.recheck()` re-proves the same lock holder and token, the receipt in phase BUILDING with the same generation block, and the freeze record's sha256; it runs before the build's writes and at every build admission, refusing with the codes of checks 2 and 3. `is_production_root()` stays false for the candidate throughout.

**Eight steps** (`generation_build.build_generation`; a fault raises `BuildFailed(code, step)`):

| Step | Action | Failure code |
|---|---|---|
| 1 | the source equals its freeze record (frozen integrity, at rest) | `BUILD_SOURCE_CHANGED` |
| 2 | create the target (and `generations\` when absent); `generation.json` BUILDING, durably | `BUILD_TARGET_FAILED` (also: the target already exists); a directory this step created without a record is removed again |
| 3 | create `snapshots\` per role, `registry\backups\`, an empty `access\pending_payloads\`; copy the recorded store files and payloads, each verified by size and sha256 | `BUILD_COPY_FAILED` |
| 4 | migrations and reference ADDs on the target stores (below) | `BUILD_MIGRATION_FAILED`, or the admission refusal's own code |
| 5 | conformity of the four target stores; a fallback resilience policy is a finding | `BUILD_NOT_CONFORMANT` |
| 6 | one restore-eligible snapshot per role (`produce_validated_snapshot`, tag `generation`, reason `release-build`) | `BUILD_SNAPSHOT_FAILED` |
| 7 | the source still equals its freeze record | `BUILD_SOURCE_CHANGED` |
| 8 | fsync every file below the role directories; `generation.json` COMPLETE with `completed_at` and `files` | `BUILD_COMPLETE_FAILED` |

Steps 4-6 are the owners' code (`cli.build_steps()`) on the target stores only; a generation-role store outside the target ends the build (`BUILD_MIGRATION_FAILED`). In those steps an `AdmissionRefused` keeps its own code and is attributed to the step; any other exception gets the step's code. A `recheck()` refusal ends the build with its own code. Nothing is cleaned up: the target stays BUILDING, which no active release opens. Nothing outside the target is written but `generations\` when absent.

**Output and exit.** stdout:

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

Exit `0` with the `COMPLETE` line. Exit `1` otherwise, on stderr: a precondition refusal `release-build | REFUSED | <code> | <path> <detail>`; a build fault `release-build | FAILED | <code> | <path> step <n>: <detail>` (a `recheck()` refusal without `step <n>:`). Exit `2`: usage error (no `--release-lock`).

**Step 4: migrations and reference ADDs** (`cli.build_steps().migrate`). It calls `authorize_build_migration` once, with the candidate's identity, for the generation roles' target stores (*Migration admission* above): after the first mutation a store no longer equals its snapshot, so a second authorization would refuse, and no equivalence check runs after it. A refusal ends the build before any target store is written; writable toolings are composed only after it. Order:

1. **Migrations** — each authorized store with versions runs `MigrationRunner(..., pre_migration_hook=<pre_migration snapshot>, authority=<its authority>)` in registry order; an authority with an empty version list (ADDs only) skips the runner.
2. **Governance ADDs**, then 3. **Registry ADDs** — `reference_intake.run_reference_adds(authority, authority.added_ids, ..., toolings=PRODUCTION_TOOLINGS)`.

The first failure stops the step and the build; every later migration and every later ID is UNTOUCHED.

**Guarded ADD step** (`run_reference_adds`): before anything is composed, the authority must be a `MigrationAuthority` whose `covers_ids` names exactly the IDs on the role's store, else `REFERENCE_ADD_NOT_AUTHORIZED` (raised, nothing written). It reads the diff of the authority's outgoing and executing trees and the productive input (the readers of rehearsal and admission), composes the owner tooling, and per ID runs `authority.recheck()` (lock, migration bytes, artifact sha256, input digest) and then the owner ADD (`add_governance_client` with the audit actor `reference_intake.ADD_ACTOR` = `release-build`, `add_registry_profile`). The first failing ID stops the step, the rest are UNTOUCHED. After all IDs, `judge_store` on a byte copy of the store must judge every added ID NOOP, else the role is FAILED (`REFERENCE_REPLAY_NOT_NOOP`).

**Owner toolings** (`reference_intake.OwnerToolings`, composition only; `reconcile_hook` is always `None`, so an ADD triggers no device action; the Registry store handle is closed by its context manager):
- `PRODUCTION_TOOLINGS`: `GovernanceTooling` on the step's Governance store (no hook); `RegistryTooling` on its Registry store with `MKStore` of its Governance store (client check) and the registry auto-snapshot hook (`db_registry.make_auto_snapshot_hook`).
- `REHEARSAL_TOOLINGS`: the same on scratch stores without any hook, so nothing writes a snapshot; `REHEARSAL_TOOLINGS.governance` and `REHEARSAL_TOOLINGS.registry` fit `rehearse_release`'s two factory parameters.

stdout, one line per store and per ADD ID (the build goes on only when nothing FAILED):

```
release-build | 4 migrate | NO-OP | no target store has pending migrations or reference ADDs
release-build | 4 migrate | <db> | APPLIED | v<from> -> v<to> | <NNN, ...>
release-build | 4 migrate | <db> | NO-OP | no pending migrations and no reference ADDs
release-build | 4 migrate | <db> | FAILED | v<from> -> v<reached> reached | <ErrorType>: <detail>
release-build | 4 migrate | <db> | UNTOUCHED | v<from> | pending <NNN, ...> not started
release-build | 4 migrate | <db> | ADD | <id> | ADDED
release-build | 4 migrate | <db> | ADD | <id> | FAILED | <code>: <text>
release-build | 4 migrate | <db> | ADD | <id> | UNTOUCHED
release-build | 4 migrate | <db> | FAILED | REFERENCE_REPLAY_NOT_NOOP: <ids>      (after every ID was added)
```

`<text>` names IDs, fields, portable and placement values, never a binding value. A Registry ADD shows `<id>: <reason>`, rendered from the owner's typed refusal path (`reference_intake._owner_reason`), never passed-through text: `ValidationError: <field>: <msg>` (write model, without the input), `ClientFKError: <its sentence naming the client and its status>`, `CONTAINER_NAME_COLLISION: container_name '<name>' is already used by [<ids>]`, `IntegrityError: <SQLite constraint, columns only>`, otherwise the error class alone; before `add_instance`: `PLACEMENT_INVALID` / `REFERENCE_ADD_REFUSED` (`<id>.<field>: <msg>`) and `REFERENCE_ADD_NOT_GENERATABLE` (the generator's refusal with script names). A Governance refusal is MK's verdict (fields and reasons).

`v<reached>` is read from a byte copy after the failure (`v?` when unreadable). A store's own migrations stop at its first failing file, each file in its own transaction.

### Release preview, rehearsal and receipt check (`cli release-preview` / `release-rehearse` / `release-receipt-check`)

All three run on the **candidate's** code before SWITCH, as plain child processes of the release flow; none opens a live store and none writes the receipt (the flow is its only writer). The candidate tree is the executing code's own (`release.json`'s directory); `--outgoing-root` is the outgoing release tree, absolute. Every path inside another tree is resolved through **that tree's own layout** (`state_root.tree_layout`: its validated `release.json`, v1 → `Gepetto`, v2 → its `package`; a tree without one is a development checkout of the executing code's layout), never the candidate's package (BL-205 WO-2-E): a candidate previews and rehearses against an outgoing release of the other layout. Every stdout line but the last is operator text (IDs, keys, portable and placement values; never a binding value); the **last stdout line is one JSON object**, the machine result. A refusal of the command prints `<label> | REFUSED | <code> | <detail>` to stderr and the JSON `{"command", "refused", "detail"}`. Exit codes (all three): **0** nothing blocks, **1** a definite block / a BLOCK record / a mismatch, **3** refused (bad input; codes `CANDIDATE_UNREADABLE`, `OUTGOING_ROOT_INVALID`, `OUTGOING_LAYOUT_MISMATCH` (the outgoing tree lacks the `<package>` directory its layout states; preview and rehearse), `MIGRATIONS_OUTSIDE_CANDIDATE`, `RECEIPT_UNREADABLE`, `RECEIPT_OF_ANOTHER_RELEASE`, `RECEIPT_SNAPSHOTS_INVALID`, `RECEIPT_CHECK_INPUT_UNREADABLE`, `SCRATCH_INVALID`, `SCRATCH_PRODUCTIVE`, or a `RehearsalRefused` code).

**`release-preview`** reads the two trees and the instance files (`--instance-dir`, default `resolve_instance_dir()`); it opens no store and writes nothing. Lines `release-preview | <CLASS> | <role> | <text>`:

| Class | Causes |
|---|---|
| BLOCK | a `ReferenceRefused` of either artifact (`REFERENCE_SOURCE_INVALID: <tree>: <file> …`); `CONTRACT_UNEXPLAINED` (a column new or gone on one side, for a role with no expected migration); `MIGRATION_UNDECLARED` (an expected migration without an entry in its `rehearsal_declarations.py`); `DECLARATION_INVALID`; `MIGRATIONS_UNREADABLE`; `CODE_OLDER_THAN_PRODUCTION` |
| WARN | a topology (`TOPOLOGY_ENTRY_*`) or placement (`PLACEMENT_*`) refusal of an introduced ID, per ID — needed only if production needs the ADD; `AUTHZ_ROLE_MISSING` (an introduced client without its own role in the candidate authz manifest; BLOCK in the rehearsal if production needs the ADD); `POSSIBLE_CONFLICT` (a changed existing ID); `COLUMN_RECLASSIFIED` (a column only reclassified between two classes with no expected migration; the rehearsal judges its data per ID); `INTENTIONAL_LOSS` (an expected migration declares one; its approval is asked after the rehearsal) |
| INFO | `expected migrations: <NNN…> (v<outgoing> -> v<candidate>)` per registered role (the candidate's migrations against the same directory, package-relative, under the outgoing tree's own layout package: production runs at the outgoing version); `role introduced by this release` when that directory is absent under the outgoing package (outgoing v0; the package itself must exist, else `OUTGOING_LAYOUT_MISMATCH` refuses before any role is read; a damaged tree is the integrity check's finding); `introduced` / `changed` / `omitted` IDs per reference role; contract changes covered by expected migrations; `DEVICE` (a newly added profile is deployed to its device by the start after the release) |

Result: `{"command": "release-preview", "counts": {BLOCK, WARN, INFO}, "changes_expected": bool, "expected_migrations": {role: [versions]}, "reference": {role: {introduced, changed, omitted, unchanged}}}`; `changes_expected` is false only with no expected migration and both artifacts unchanged.

**`release-rehearse`** reads the receipt (`--receipt`), refuses one of another tag or commit than the executing release, and takes the receipt's `snapshots[{db, path, sha256}]`. **NO-CHANGE** (no record, line `release-rehearse | NO-CHANGE | …`): both reference artifacts unchanged and no snapshot below its role's expected version (probed on a verified copy). Otherwise `rehearse_release` with `REHEARSAL_TOOLINGS` on copies in `<scratch-dir>\release-rehearse-<hex>\` (removed on every path; refused under a productive marker). Lines: per role `release-rehearse | <role> | <verdict> | state=<state> | reasons=<…>`, per judged ID `release-rehearse | <role> | <IdVerdict.line()>`; for a role whose record is BLOCK or APPROVAL_REQUIRED each comparison finding `release-rehearse | <role> | FINDING | migration <NNN>|reference ADD | <code> | <table>[.<column>] | count=<n>` followed by its capped examples `release-rehearse | <role> | EXAMPLE | <json>` (see *Operator findings* below); per required approval `release-rehearse | APPROVAL <n> | <text line>`:

```
CONFLICT_EXCEPTION <db> <id>
  <field>: production=<value> candidate=<value>        (each differing field)
  production keeps its row as stored; the candidate's reference row is not written
  owner proof: <owner> <check>: <verdict>

INTENTIONAL_LOSS <db> migration <NNN>
  objects: <objects>
  measured loss: dropped_non_null_values=<n>, rows_removed=<n>, values_overwritten_by_null=<n>
```

Result: `{"command": "release-rehearse", "verdict": "NO-CHANGE" | "PASS" | "APPROVAL_REQUIRED" | "BLOCK", "rehearsals": [{"db", "record"}] (exactly as the receipt carries them), "approvals": [{"kind", "db", "text": [lines], "entry": <approval_entry(…)>}]}`. Exit 1 for BLOCK, else 0 (APPROVAL_REQUIRED included: the flow asks per approval and adds the accepted `entry` to the receipt's `approvals`).

**Operator findings.** The verdict record keeps of each comparison finding only code, object, column and count, and stays value-free. Beside the records, outside every digest, `rehearse_release` returns `ReleaseRehearsal.findings[role]`: per comparison (each migration step, and each reference ADD step) `migration_rehearsal.operator_findings` = `{version, code, object, column, count, examples}`, the examples being `store_compare`'s (capped by `example_cap`, default 5). **Value rule** (these lines are system messages for the operator and later the system; IDs, keys, portable and placement values may be shown, binding values never), per role (`migration_rehearsal._value_rule`), applied per column to `key` / `row`, and by the finding's column to `before` / `after`:

| Role | Values shown | Withheld |
|---|---|---|
| governance | the owner manifest's `seedable-public` columns | everything else — its `seedable-local` class holds `client_bindings.binding_value` |
| registry | `seedable-public` and `seedable-local` (the six placement keys: `endpoint`, `health_url`, `port`, `container_name`, `start_script`, `stop_script`) | runtime classes (`runtime_status*`, timestamps, `runtime_desired_state`) |
| access | every column of `sessions`, `workspace_config`, `session_requests`, `executed_requests`, `pending_writes`, `execution_results` | `session_requests.source_ip` (a client's network address, the kind of value an `ip_allowlist` binding holds) |
| assessment | every column of `subjects`, `instrument_snapshots`, `qualification_runs`, `observations`, `adoption_rulings`, `ec_handoffs`, `benchmarks`, `run_dispositions`, `benchmark_rulings`, `benchmark_handoffs` (no binding, no credential: the execution target's `api_key` is connection material, never stored) | — |
| any other role, or a manifest-ruled role whose manifest (`DbSpec.manifest_path`) is absent or unreadable | — | every value |

Withheld values print as `<withheld>`; any example field other than `key`, `row`, `before`, `after` and the `before_count` / `after_count` integers is withheld too. Session identifiers are shown (they are IDs, not credentials). Access's `pending_writes.preview` and `result_json` and `execution_results.payload_json` carry user content and are shown as such.

**`release-receipt-check`** (`--receipt`, `--rehearsal-result` = a file holding the last line `release-rehearse` printed) proves, before the cut-over, that the receipt file the flow wrote carries what the rehearsal returned: every `rehearsals[].record` matches its `record_digest` (`RECORD_DIGEST`), `rehearsals` equals the result's `rehearsals` (`REHEARSALS_DIFFER`) and `approvals` equals the result's approval `entry` list (`APPROVALS_DIFFER`), each compared as canonical JSON, so a changed type, date or float is a difference. Refuses (3) unreadable inputs, a result that is not a `release-rehearse` answer, and a receipt of another tag or commit. Lines `release-receipt-check | OK | …` or `| MISMATCH | <code>: …`; result `{"command", "ok", "mismatches"}`; exit 0 equal, 1 a mismatch. Opens no store (write-free).

### Startup diagnosis: where `classify` reads (`startup_integrity.classify`)

`classify` serves `status`, `recover` (and `--dry-run`), `preflight` (all modes), `snapshot` and the lane plan. Each `connect_read` close of a WAL store folds its `-wal`, so the file it reads is chosen first, from the store's sidecars (`-wal`, `-shm`, `-journal`):

| Case | Condition | Read |
|---|---|---|
| A | no sidecar beside the store | the live file, unchanged; no copy (nothing to fold) |
| B | sidecars, and the store or a sidecar provably held by a process | the live file, unchanged (a running system; its own connections fold anyway) |
| C | sidecars, and every file provably not held | a byte copy of the store with its `-wal` and `-journal`. `-shm` is the WAL index and is rebuilt on open. The copy sits in `tempfile.TemporaryDirectory(prefix="gepetto-diagnose-")`, refused under a productive marker and removed on every exit. The live files stay byte-identical |
| none (Windows) | held-ness cannot be established for a file (and none is provably held), the scratch directory lies under a productive marker, or the copy fails, is incomplete or is not stable | no verdict (`NOT_DIAGNOSED`) |

- **Held:** on Windows, an exclusive `CreateFileW` (share mode 0, `GENERIC_READ`) on the store and each sidecar. It opens no SQLite connection. A sharing violation means held; success means not held; any other error means "cannot be established".
- **Elsewhere:** `classify` runs no holder probe; an SQLite lock probe would itself fold. So **case C exists on Windows only; on POSIX a store with sidecars is always diagnosed live and may be folded (platform limit)**.
- **Stable copy:**
  - the file set, and each file's size and `mtime_ns`, are identical before and after the copy;
  - every copy has its source's size;
  - no file is held after the copy.
- **Case C result:** it names the live path. Any copy path in `detail` or `recovery_command` is replaced by the live path, so verdicts and lines are those of a live diagnosis of the same content.
- **The governance semantic checks** judge the same file. `cli._startup_semantic` returns a `_StartupSemanticBinder` (the `startup_integrity.SemanticBinder` protocol, `bind(db_path)`); `classify` binds it to the file it reads, only for a structurally OK store, and only then is the projection built and the `governance` counterpart named. An absent or empty governance file gets no binder; an absent registry is left out of the counterparts (the cross-DB check then fails as `semantic_validation_unavailable`). So nothing opens the live governance store before the case is decided. The registry counterpart stays the live registry, read `mode=ro` (`EC/registry/consistency_scan.py`).
- **No verdict:**
  - The existing outcome `OPERATOR_SETUP`, `setup_state="not_diagnosed"`, `detail="the diagnosis could not be made: <why>; nothing is booted or recovered on a guess"`.
  - `status` prints the label `not_diagnosed` (assessment: `observed=not_diagnosed`) and exits 1.
  - `plan_recovery` maps it to `FAIL_CLOSED`: "operator setup required (not_diagnosed); not auto-recoverable." and `boots=False`. No arm runs, and `preflight` refuses the boot.
  - `snapshot` refuses ("not a known-good … restore point").
- **Outside this rule:**
  - the services' own opens after a start (they fold their stores as they run);
  - `snapshot_database`'s live `VACUUM INTO`;
  - `export-baseline`'s semantic gate (`_prepare_semantic_gate`, with its own quiescence guard);
  - a migration's own reads (`migrate up --dry-run` on an unmarked store still opens it live);
  - the POSIX limit above.

### Qualified recovery of a productive store (`recovery.execute_recovery_plan`)

A store under a productive-state-root marker (`RecoveryCapability.productive_state`) is restored only under a `RecoveryAuthority`:
- **When:** `authorize_qualified_recovery` runs first for a restore plan, before the breaker reset and before any checkpoint, copy, unlink or replace of either arm.
- **What it requires:** a missing store, or one whose byte copy fails `integrity_check`; the production root; no `release.lock`.
- **Refused:** the result is `FAIL_CLOSED` with `<code>: <detail>` (`RECOVERY_NOT_QUALIFIED`, `RECOVERY_UNDER_RELEASE_LOCK`, `NOT_PRODUCTION_ROOT`) and nothing is written.
- **Never reached:** a healthy store (NONE) or an outdated one (MIGRATE) reaches no arm, and a forged restore plan for either is refused.

| Arm | Productive store | Unmarked store |
|---|---|---|
| snapshot (`_safe_replace`) | as below, but the newest valid snapshot is staged at the authority's replacement path (`<db>.rebuild-tmp.<hex>`) | raw preserve → stage `<db>.restore-tmp.<ts>` → revalidate → atomic replace → drop sidecars → re-verify |
| seed (registry) | `_seed_rebuild`, **build first**: migrate the replacement path (`MigrationRunner(authority=…)` provisions exactly it), stamp, seed import, fold its WAL, revalidate. The build never touches the live files. Only then the raw preserve, `os.replace` the build over it, and drop the old sidecars. A failed build or an incomplete preserve removes the replacement and leaves the live store and its sidecars as they were | `_seed_fallback`: raw preserve (incomplete → nothing unlinked), unlink, drop `-wal`/`-shm`, migrate, stamp, seed import |

**Raw preserve** (`_preserve_raw`), the first step of every arm and of `restore` that touches the live files:
- **What:** the main file and every sidecar present, copied byte for byte with no SQLite open, so no `-wal` is folded or dropped. The main file is kept as `<db>.corrupt.<ts>` (corruption) or `<db>.pre-recover.<ts>`. Its sidecars sit beside it as `<that name>-wal`, `-shm` and `-journal`, the names SQLite pairs, so the preserved set opens as the store was. A store without sidecars gets one preserved file; a missing or empty store preserves nothing.
- **Incomplete:** a sidecar present but not copied, a copy error or a size mismatch removes every copy just made and raises `PreserveIncomplete`. The arm then ends as a failure naming the preserve (`… could not be preserved (…); nothing was replaced`), and `restore` refuses with the same text. Nothing is replaced, unlinked or rebuilt.
- **No retention:** preserve files are never pruned, and nothing reads them.
- **Not covered:** the diagnostic open before a plan (below).

**Order of a restore plan** (`execute_recovery_plan`):

| # | Step | Ends as |
|---|---|---|
| 1 | authority (productive only) | refused: `FAIL_CLOSED` `<code>: <detail>`, nothing written (no breaker reset either) |
| 2 | `--reset-breaker` | — |
| 3 | panic marker present | `FAIL_CLOSED` "panic marker present; auto-recovery halted. …" |
| 4 | store directory: a missing `<state root>/<role>` is created, that one directory only | state root missing: `FAIL_CLOSED` "the state root … does not exist; nothing was created and nothing restored"; `mkdir` fails: `FAIL_CLOSED` "the store directory … could not be created (…); nothing was restored" |
| 5 | breaker tick and save | `OSError`: `FAIL_CLOSED` "the breaker sidecar … could not be written (…); nothing was restored" |
| 6 | breaker tripped | panic marker, `FAIL_CLOSED` (marker write `OSError`: `FAIL_CLOSED` naming the marker) |
| 7 | newest valid snapshot | `_safe_replace` |
| 8 | seed arm | `_seed_rebuild` / `_seed_fallback` |
| 9 | nothing to restore from | panic marker, `FAIL_CLOSED` "no valid snapshot and no seed fallback; manual recovery required." (marker write `OSError`: `FAIL_CLOSED` naming the marker) |

Every `FAIL_CLOSED` above keeps the plan's `recovery_command`; none raises, so `preflight` goes on to its next store.

**Dry-run readiness** (`qualify_restore_source`, used by `preflight --dry-run` and `recover --dry-run` for a restore plan; every other plan prints as planned):

| Condition, in step order 3, 7, 8 | `boots` | `reason:` |
|---|---|---|
| panic marker present | False | `panic marker <path> present; auto-recovery halted` |
| newest valid snapshot (the same scan and revalidation, on snapshot files only) | True | `newest valid snapshot <file>` |
| else a wired seed arm (`seed_restore` capability and callback) | True | `seed fallback, no valid snapshot` |
| else | False | `no valid snapshot and no seed fallback` |

Read-only: it creates nothing and opens no live store. **Not evaluated** (a dry run's `boots=True` is no guarantee): the breaker counter, a productive store's `authorize_qualified_recovery`, and whether a seed import would succeed.

**Missing productive store:**
- The boot (`preflight`, all modes) fails it closed with `recover --db <n>`.
- The operator's `recover --db <n>` (`RecoveryCapability.operator`) plans the role's arms: the snapshot first, then the seed where the role has one.
- A role without an arm (access, assessment) stays `FAIL_CLOSED` with `restore --db <n> --snapshot <path>`.
- A migration never creates the store.
- An outdated (or newer) productive store plans MIGRATE with the release instruction as its recovery line, never `migrate up`.
- One wording source: `state_root.PRODUCTIVE_RELEASE_INSTRUCTION`, `productive_missing_hint(db, recovery_arm=…)` and `productive_missing_command(…)`. `recovery`, `migration_admission`, Assessment and the MK, EC and M2 stores use them on a productive path and keep their `migrate up` advice for unmarked stores.

`refuse_under_release_lock(db_path)` raises `AdmissionRefused(RECOVERY_UNDER_RELEASE_LOCK)` for a productive store while a release runs; `recover` and `restore` call it first. A plain `preflight` outside a release keeps its automatic snapshot restore, through the same qualification.

The diagnostic `classify` that precedes every plan reads as *Startup diagnosis* above. A store at rest with sidecars is read from a copy; a store without sidecars is read live, with nothing to fold. A held store, or any store on POSIX, is still read live, and there the read may fold its `-wal`. It is not part of an arm and runs before the authorization and before the raw preserve, so in those live cases what that preserve keeps is the state after the diagnostic.

### Restore — operator rollback (`recovery.restore_from_snapshot`)

`recover` restores only damaged DBs, and only from a snapshot at the code's expected version (it never rolls a healthy DB back; a newer DB is `schema_drift` → MIGRATE). `restore` is the explicit operator path:

`restore_from_snapshot(db, snapshot, *, actor, registry, allow_downgrade=False, dry_run=False) -> RestoreReport`
- `db` is a registry name, or the path of one of the registry's DBs. The CLI passes `DEFAULT_DB_REGISTRY`.
- `actor` must be non-empty (the CLI defaults it to `operator:<user>`).

**Gates.** All run before any write; a failure raises `RestoreRefused` and nothing is written:
0. `actor` is non-empty, and the DB is registered.
1. On a productive store no release holds the lock (`refuse_under_release_lock`, raising `AdmissionRefused(RECOVERY_UNDER_RELEASE_LOCK)` before the snapshot is read and before the `pre_restore` snapshot or any fold; the CLI prints `restore | REFUSED | RECOVERY_UNDER_RELEASE_LOCK | <path> <detail>`).
2. The snapshot is a file and is not the live DB.
3. The snapshot has the SQLite header.
4. The snapshot passes `integrity_check`.
5. The snapshot carries a readable schema version.
6. The snapshot carries the DB's L0 identity (role/owner).
7. The snapshot is not older than the live DB unless `allow_downgrade`. Upgrade and same version need no flag.
8. No process holds the DB or its `-wal`/`-shm`:
   - Windows: an exclusive `CreateFileW` probe on each, which catches any open handle and opens no SQLite connection;
   - elsewhere: the main file only, by `sqlite3.connect` + `BEGIN EXCLUSIVE` without a timeout. That is an SQLite open of the live file, and an idle connection holds no lock and is not detected.

The live version is read from a temporary copy of the DB and its `-wal`. On Windows no gate (and no dry run) folds the live WAL; on POSIX the holder probe of gate 8 opens the live file with SQLite and can fold it (platform limit).

**Writes**, in order:
0. The raw preserve of the live file and its sidecars (`.pre-recover.<ts>` plus `-wal`/`-shm`/`-journal`, see *Raw preserve* above). It comes before anything opens the live file; the `pre_restore` snapshot's open can fold the `-wal` on close.
1. A verified `VACUUM INTO` snapshot of the live DB, tag `pre_restore`, in `snapshots/`.
2. Fold and remove `-wal`/`-shm`; refuse if they cannot be removed.
3. `_safe_replace` without a second preserve: staged copy revalidated, atomic replace, sidecars dropped, target re-verified.
4. A final `integrity_check` and version read.

It never migrates. If step 0, 1 or 2 cannot complete it raises `RestoreRefused` before the replace. An incomplete step 0 leaves no copy. After step 0 the preserve set stays when step 1 or 2 refuses. A failure in step 3 or 4 raises `RecoveryMechanicError`, with the live state saved first. `RestoreReport` carries:
- the DB and snapshot;
- `live_version` → `snapshot_version`, plus `downgrade`;
- `validations` (passed gates, in order);
- `sidecars_removed`;
- `pre_restore_snapshot`, `preserved`, `final_version`;
- `actor`, `dry_run`.

---

## Bootstrap Check — 6-State Table

`bootstrap.check(db_path, *, expected_version, db_name)` classifies a DB without logical writes (it never creates the DB file or `_schema_version`; its `connect_read` open can still fold a WAL — see Connection Helpers):

| DB file | `_schema_version` | Version | Result | Recovery |
|---------|-------------------|---------|--------|----------|
| missing | — | — | `DB_MISSING` | `migrate up --db <n>` |
| exists, no tables | — | — | `DB_EMPTY` | `migrate up --db <n>` |
| exists, tables | absent | — | `NEEDS_ADOPTION` | `adopt --db <n> --as-version N` |
| exists, version | present | `== expected` | `OK` | — |
| exists, version | present | `< expected` | `NEEDS_MIGRATION` | `migrate up --db <n>` |
| exists, version | present | `> expected` | `CODE_TOO_OLD` | manual investigation |

Outside the table: a file that exists but is not a valid SQLite DB raises `sqlite3.DatabaseError` to the caller.

The Recovery column is an **unmarked** (lane, test) store's: `check` reads no marker. For a store under a productive marker `migrate up` is refused, so `status` prints `bootstrap.productive_recovery_command` in its place for the three `migrate up` states (`MIGRATE_UP_STATES`), with the shared wording of `state_root`:

| State | Recovery under a productive marker |
|---|---|
| `NEEDS_MIGRATION` | `PRODUCTIVE_RELEASE_INSTRUCTION` (only a release migrates it) |
| `DB_MISSING`, `DB_EMPTY` | `productive_missing_command`: `recover --db <n>` for a role with a recovery arm (registry, governance: `_recovery_context`), else `restore --db <n> --snapshot <path>` — a lost store comes back by recovery, a new role only by a release |

`preflight` and the boot already plan the same commands (`recovery.plan_recovery`).

---

## Migration Format

Files: `NNN_<description>.sql`, NNN = 3-digit version ≥ 001, linear history, no branching, no down-migrations.

**Format restrictions (rejected before execution):**

- Transaction control: `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, `END`. The runner owns transactions.
- `CREATE TRIGGER`. The simple statement splitter cannot parse `BEGIN…END` trigger bodies.

Validation is implemented in `runner._validate_sql()` and reused by `seed._apply_all_atomically()` so migrations and seeds share one rule set.

**Framework metadata:** `_schema_version (version, applied_at, description)`. Created by the runner on first write, never part of a migration file. One row per applied migration. Idempotent `CREATE TABLE IF NOT EXISTS` inside each migration transaction so ROLLBACK on a failed first migration leaves no empty metatable behind.

---

## Adopt — Two-Layer Defense

Bring a pre-existing DB under framework control at a known version.

1. **Refusal layer.** If `_schema_version` exists and has rows, refuse.
2. **Fingerprint layer.** Apply migrations 1..N to a throwaway temp DB, dump the domain schema from both DBs (excluding `sqlite_*` and `_*`-prefixed tables), normalize (whitespace collapse, trailing semicolons stripped, structural punctuation tight), compare. Mismatch → unified diff in `AdoptFingerprintError.diff`.

On success: exactly one row inserted into `_schema_version`. No data movement, no reconstruction, no seeding.

---

## Seed — Atomic Application

Apply ordered `NNN_<desc>.sql` files inside a single transaction. All-or-nothing rollback. No seed history table.

**Pre-checks:**

1. DB file must exist.
2. DB must be at `expected_version` (bootstrap state `OK`).
3. Refusal on non-empty domain tables unless `force=True`. `force=True` overrides only this refusal; all other safeguards remain.

**Non-framework table detection:** excludes `sqlite_*` and `_schema_version`. Other `_`-prefixed tables (including legacy `_schema_meta`) count as domain data.

---

## Connection Helpers (`_db.py`)

Two helpers, distinct intent. Both autocommit (`isolation_level=None`), `timeout=5.0`, and both fail closed below the SQLite floor 3.35.0 (`require_sqlite_floor`).

| Helper | Foreign keys | Journal mode | Used for |
|--------|--------------|--------------|----------|
| `connect_read(db_path)` | OFF (intentional — diagnostic paths must open non-FK-clean DBs) | left unchanged | All read paths in production modules, except the `recovery.py` holder probe below |
| `connect_write(db_path)` | ON | sets `journal_mode=WAL` (persistent per file) | All write paths in production modules |

**`connect_read` is a diagnostic open, not a read-only one.** It is a plain writable `sqlite3.connect`: a missing file is created empty, a WAL DB gains `-shm` (and `-wal`), and the last connection to close folds the `-wal` into the main file and deletes both sidecars. Logical content is unchanged; file bytes and sidecars are not. Read a byte copy when that matters (as `restore` does for the live version).

`checkpoint_wal` / `remove_wal_sidecars` are the two operations a file-copy backup path needs against a WAL DB.

On POSIX, `recovery.py`'s held-database probe opens `sqlite3.connect(..., timeout=0)` and runs `BEGIN EXCLUSIVE` / `ROLLBACK` to tell whether another process holds the file (Windows asks for an exclusive file handle instead). So the probe (used by `restore`, `lane-provision` and `lane-provision --reset-state`) is side-effect free on Windows only; on POSIX its close can fold the probed store's WAL. Every raw opener of the package is classified in `tests/test_raw_sqlite_openers.py`.

Tests in `os_organism/persistence/tests/` deliberately keep direct `sqlite3.connect` calls — they simulate foreign DB states (pre-framework schemas, legacy `_schema_meta` rows) and must not be insulated by the helpers under test.

---

## Module Inventory

| File | Purpose |
|------|---------|
| `__init__.py` | Package docstring. |
| `__main__.py` | `python -m os_organism.persistence` entry; delegates to `cli.main()`. |
| `_db.py` | `connect_read` / `connect_write`, SQLite floor, `checkpoint_wal` / `remove_wal_sidecars`, `applied_schema_version`. |
| `runner.py` | `MigrationRunner` (`authority=` for marked paths), `Migration`, `MigrationError`, `select_versions`, `format_versions`, `_split_sql`, `_validate_sql`, `_SCHEMA_VERSION_DDL`. |
| `store_compare.py` | `compare_stores()`, `ChangeDeclaration`, `DeclaredChange`, `StoreCompareRefused` — typed, read-only comparison of two store files. Its connection-taking schema reads are public for a reader with its own read-only connection (Epoptis `database_reporting`): `schema_objects(conn)` (facts of every schema object), `object_alteration(before, after)` (aspects of one altered object), `DATABASE_PROPERTIES`, `SEQUENCE_TABLE` — aliases of the objects `compare_stores` uses, unchanged behaviour. |
| `migration_rehearsal.py` | `rehearse_release()`, `ReleaseRehearsal`, `rehearse_store()`, `rehearse_role()`, the prepare/apply/inspect steps, `load_declarations()`, `record_digest()`, `RehearsalRefused` — snapshot-copy rehearsal of a release (migrations, then Governance and Registry reference ADDs) and its version-2 verdict records. |
| `migration_admission.py` | `pending_from_copy()`, `authorize_build_migration()`, `authorize_qualified_recovery()`, `MigrationAuthority`, `RecoveryAuthority`, `AdmissionRefused` — release-bound admission for productive migration and rebuild. |
| `bootstrap.py` | `check()`, `BootstrapState`, `BootstrapResult`. |
| `adopt.py` | `adopt()`, `AdoptResult`, `AdoptError`, `AdoptAlreadyError`, `AdoptFingerprintError`. |
| `seed.py` | `apply_seeds()`, `SeedError`, `SeedVersionMismatchError`, `SeedNonEmptyError`. |
| `identity.py` | L0 identity stamp: `stamp_identity()`, `verify_identity()`, `read_identity_origin()` (the stamp's `created_from`, `None` when unstamped), `IdentityState`; `read_stamp(conn)` (`(db_role, schema_owner)` or `None`, on a connection the caller holds; the read `verify_identity` uses). |
| `startup_integrity.py` | Policy-aware `classify()` above `bootstrap.check` (`IntegrityCategory`, `StartupIntegrityResult`, `SemanticBinder`, `NOT_DIAGNOSED`); cases A/B/C, with the Windows copy diagnosis of a store at rest (*Startup diagnosis*). |
| `resilience_policy.py` | `load_resilience_policy()` — MK policy loader with the fail-closed fallback. |
| `recovery.py` | `plan_recovery`, `recover_database` (snapshot-first, breaker, panic marker; qualified-recovery authority and build-first seed rebuild for productive stores), `execute_recovery_plan`, `qualify_restore_source` (read-only dry-run source check), `PreserveIncomplete`, `refuse_under_release_lock`, `restore_from_snapshot`, `held_by_a_process` (public held-store probe). |
| `snapshot.py` | `snapshot_database()` (`VACUUM INTO`, verified), `list_snapshots`, `newest_snapshot_age`; `SNAPSHOT_SUFFIX` (`.snapshot.db`, public name of the suffix the scheme uses). |
| `snapshot_producer.py` | `produce_validated_snapshot()` (refuses a non-OK DB), `produce_auto_snapshot()` (best-effort hook body, never raises). |
| `classification.py` | DB classification manifest: `load_manifest`, `parse_manifest`, `validate_manifest`. |
| `baseline.py` | `export_baseline()`, `project_curated()`. |
| `seed_validation.py` | Export validation gate: `validate_export()`, `GateFault`, semantic-check protocol. |
| `state_root.py` | State-root resolvers (`generation_id()`, `generation_dir()`, `store_dir()`), `SNAPSHOTS_DIR_NAME` / `BACKUPS_DIR_NAME` (public names of the two directory names below a role directory), release identity, `is_production_root()`, `dev_checkout_refusal()`, `productive_marker()`, `productive_root_problem()`, `admit_state_path()` with `GenerationRefused`, `UnmarkedProductionRoot` and build admission. |
| `release_manifest.py` | Release-manifest schema and layout rules (BL-205): `manifest_problem()` (v1 and v2, closed key sets, value rules, refusal names field and value), `manifest_layout()`, `layout_listing_problem()` (the v2 package's `__init__.py` listed in `release.files.sha256`), `LAYOUTS`, `ReleaseLayout`, `V1_LAYOUT`. Stdlib only, no other `Gepetto` import; Assessment provenance and Epoptis worlds keep local copies with identical rules. |
| `store_generation.py` | Store-generation layout, `generation.json` and freeze-record v1 formats, capability test, base-store list, `validity_problem()`, `complete_record_problem()` (its record half, read-only, for the Epoptis inventory), `building_problem()`, `freeze_problem()`, `build_integrity_problem()`, `frozen_integrity_problem()`. Stdlib only. |
| `generation_build.py` | `open_build_context()`, `BuildContext`, `build_generation()`, `BuildSteps`, `BuildFailed`, `GenerationRecord` — a candidate's build of its own store generation. |
| `lane_reference.py` | `load_lane_reference()`, `LaneReference`, `LaneReferenceRefused`, `LaneRefusal` — read-only composition of a dev lane's roster + machine input; public file-only loaders `load_reference_baseline()`, `load_reference_manifest()`, `ReferenceBaseline`, `ReferenceSource`; the Registry row proof `prove_registry_row()`; `authz_role_columns(role)`, MK's `authz_manifest.role_columns` re-exported (the C2 expectation of one role) for readers that import persistence but not MK. |
| `reference_intake.py` | `diff_reference()`, `diff_authz()`, `judge_store()`, `typed_equal()`, `read_topology_inputs()`, `read_placement_inputs()`, `introduced_without_role()`, `add_governance_client()`, `add_registry_profile()`, `run_reference_adds()`, `prove_conflict()`, `OwnerToolings` (`PRODUCTION_TOOLINGS`, `REHEARSAL_TOOLINGS`), `ReferenceDiff`, `AuthzDiff`, `RoleVerdicts`, `IdVerdict`, `Verdict`, `TopologyInput`, `PlacementInput`, `ReferenceRefused`; `load_portable_baseline(tree, source)` (one artifact validated as `diff_reference` validates it: `load_reference_baseline` plus portable values) and `differing_fields(left, right, columns)` (the `typed_equal` field comparison) — reference-artifact diff of two release trees, per-ID verdicts against a store copy, the productive inputs of the introduced IDs and their ADD through the owners. |
| `lane_provision.py` | `plan_lane_state()`, `LanePlan`, `LaneStateRefused`, `LaneStateRefusal` — write-free classification of a dev lane's four stores; `apply_lane_state()`, `LaneApplyResult`, `LaneApplyRefused`, `LaneApplyRefusal` — build or resume it through the owners' writers. |
| `lane_reset.py` | `plan_lane_reset()`, `reset_lane_state()`, `LaneResetPlan`, `LaneResetResult`, `LaneResetRefused`, `LaneResetRefusal` — replace Registry and Governance of a dev lane and rebuild them through `apply_lane_state`. |
| `db_registry.py` | `DbSpec`, `DEFAULT_DB_REGISTRY`, `expected_version()`, `db_file_name()`, `make_auto_snapshot_hook()` — neutral library seam for domain/EC/MK consumers. |
| `cli.py` | `main()`, per-command handlers (argparse `set_defaults` dispatch), productive-state guard; pure CLI adapter, no library surface. `lane-provision` imports the lane modules inside its handler only. |

---

## Dependencies

**Requires:** Python stdlib (`sqlite3`, `argparse`, `pathlib`, `json`, `re`, `difflib`, `tempfile`, `shutil`, `datetime`, `dataclasses`, `enum`, `contextlib`, `logging`, `ctypes` on Windows), PyYAML, and `os_organism.config` (`loader`, `yaml_strict`). The CLI imports `EC/registry` (consistency scan, baseline restore) and `MK/governance` (consistency checks, reconstruction oracle) lazily, inside the semantic gate and seed-restore paths only. `lane_reference.py` imports `MK/governance` (`topology_local`, `topology_plan`, `identity`, `authz_manifest`) and `EC/registry` (`models`, `tooling`, `launch_schema`, `generator.core`) at module level; only `lane_provision.py`, `lane_reset.py`, `reference_intake.py` and Epoptis `database_reporting/reference.py` (with `reference_intake`, for the reference projection) import it (`reference_intake` imports `MK/governance/tooling` for `NewClient` and `GovernanceTooling`, `MK/governance/store` and `EC/registry` `store` and `tooling` to compose the owners' write facades for the release ADDs, and reaches every other MK and EC rule through `lane_reference`). `lane_provision.py` imports `MK/governance` (`consistency_checks`, `reconstruction_oracle`, `store`, `tooling`, `topology_apply`, `topology_local`) and `EC/registry` (`consistency_scan`, `store`, `tooling`, `generator.core`) at module level; only `lane_reset.py` and the `lane-provision` handler in `cli.py` (inside the function) import it. `lane_reset.py` imports `MK/governance` (`store`) at module level and builds on `lane_provision`'s planner and apply; only that handler imports it.
**Used By:**
- `python -m os_organism.persistence` CLI (operator-driven)
- the bootstrap campaign (`os_organism/EC/bootstrap`) runs `release-identity` and `preflight --dry-run` to inform the start plan (exit 1 when a boot-gated DB would not boot; a restore plan counts as bootable only with a restore source, *Dry-run readiness*), then `preflight` (`preflight --release` for `start/restart --release`) as the mutating pre-spawn step (all as subprocesses)
- library consumers in EC (registry, profiles, device_agents, file_service, router), MK/governance, M2 and E3 (state-root resolvers, `DEFAULT_DB_REGISTRY`, connection helpers, snapshot hooks); Epoptis `database_reporting`, read-only (the public names its FACT_SHEET lists)
- test fixtures across EC, MK and E3 consume `DEFAULT_DB_REGISTRY` + `expected_version()` to avoid hardcoded version literals.

---

## Gotchas

- **No down-migrations.** Downgrade = restore from backup. Linear history only.
- **Restoring an older snapshot of the registry rolls the DEVICE back at the next reconcile.** A snapshot is not an inert archive: the Registry is the desired state, so replacing it with an earlier one makes that earlier content authoritative, and `EC/profiles` converges the device onto it — a profile added since the snapshot disappears from the next generated release, and a ceiling that was raised comes back down. Nothing warns first; the reconcile is doing exactly its job. Before restoring, decide whether the device should follow, and if not, converge deliberately afterwards. The safety net is that every *sanctioned* write already snapshots (`make_auto_snapshot_hook`, plus the pre-migration snapshot `migrate up` takes through the runner's pre-migration hook), so the state you are leaving is itself recoverable — a restore is reversible in the same way it is dangerous.
- **`current_version()` writes no logical state** — does not create the DB file, does not create `_schema_version`. Required so `bootstrap.check` can call it against pre-framework DBs without side-effects (the `connect_read` WAL fold still applies).
- **Fingerprint comparison excludes framework + SQLite tables.** Only domain tables and indexes are compared. The exclusion rule is `name.startswith("sqlite_") or name.startswith("_")`.
- **Empty migrations directory** = development-state error, reported as `ERROR | No migrations configured (migrations_dir is empty)`. Not a runtime failure.
- **A duplicated key inside one classification entry is a load error, not a silent overwrite.** The manifest's own duplicate guards compare entries across a list, so a `table:` written twice inside a single entry would collapse before `parse_manifest` could see the collision. Strict YAML loading is what stops the collision disappearing on the way in.
- **`seed --force` overrides only the non-empty refusal.** Version mismatch, missing DB, validation errors, malformed filenames all still fail.

---

## Test

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\persistence\tests -v
```

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3 full run; T1/T2 plans deselect them. A manual run like the one above includes them.

Use the venv interpreter directly; `uv run --locked` silently resyncs the venv.
