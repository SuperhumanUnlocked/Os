# Persistence Framework — Fact Sheet

**Component:** Gepetto.Persistence
**Fact Sheet Version:** v1.4.0
**Describes Code Version:** BL-162 AP-1a/AP-2 (state-root resolvers, release identity) + WO-4-G (`release-identity` `production=`) + BL-168 WO-2b2-A (CLI productive-state guard)
**Last Updated:** 2026-10-16
**Maintainer:** Mirko Kubin
**Status:** Stable

---

## Scope

System databases only. Knowledge databases are out of scope.

Currently managed:

| DB | Role / Owner | File | Migrations | Seeds | Baseline |
|----|--------------|------|------------|-------|----------|
| `registry` | `registry` / EC | `state_root.registry_db_path()` = `<data_dir>/registry/registry.db` | `Gepetto/EC/registry/migrations/` | — | `EC/registry/seeds/registry_baseline.json` |
| `governance` | `governance` / MK | `store_dir("governance")/governance.db` | `Gepetto/MK/governance/migrations/` | `Gepetto/MK/governance/seeds/` | `MK/governance/seeds/governance_baseline.json` |
| `access` | `access` / EC | `store_dir("access")/access.db` (+ `pending_payloads/` beside it) | `Gepetto/EC/file_service/migrations/` | — | — |
| `assessment` | `assessment` / E3 | `store_dir("assessment")/assessment.db` — `boot_gate=False` | `Gepetto/E3/assessment/migrations/` | — | — |

Every `db_path` is live state on the configured state root (BL-162 AP-1a): productive `D:\Gepetto_State\<role>\<role>.db` (registry: `registry\registry.db`), dev lane `<BundleRoot>\var\data\<role>\<role>.db`. No module derives a DB path of its own; `DEFAULT_DB_REGISTRY[name].db_path` is the only address (`db_file_name(role)` gives the bare file name for scratch copies). Snapshots, the recovery breaker and the WAL sidecars sit beside the DB, so relocating a store means moving its directory.

DB registry lives in `db_registry.py` as `_DEFAULT_DB_REGISTRY: Mapping[str, DbSpec]` (neutral seam; moved out of `cli.py` 2026-07-10 — domain code must never import the CLI, enforced by `tests/test_db_registry_guard.py`). A read-only `Mapping`: every spec is built on access, so its `db_path` comes from the state root resolved at that moment (cached against the path it was built from). Every consumer form is unchanged (`reg[name]`, `name in reg`, `sorted(reg)`, passing it whole into `main(db_registry=...)`).

**`assessment` is registered but never boot-gated** (`DbSpec.boot_gate=False`, OD2): `status` lists it as `assessment | NOT_BOOT_GATED | observed=<label> | current=N | expected=N`; `preflight` observes it, runs no recovery or migration for it and never lets it move the exit code — it is never shown as `ok`. The assessment CLI migrates it on first use. A store copied from a pre-BL-162 location carries no identity stamp (`observed=unstamped`): stamp it with `stamp --db assessment`, then take `snapshot --db assessment` — unstamped legacy snapshots are never restore-eligible.

### Configuration Boundary

Persistence has no local runtime config file and no production ENV reads. Since
BL-050 AP-3 it has exactly ONE dependency on `Gepetto.config`, and it is
deliberately narrow:

- `state_root.py` resolves `paths.data_dir` — the Productive-State-Root — and
  derives every live-state location from it through one resolver family:
  `store_dir(role)` for `role` in the closed set `STORE_ROLES` = `registry`,
  `governance`, `access`, `assessment`, `log`, `epoptis`, `dist`,
  `deploy-locks` (anything else raises — a typo never mints an empty store),
  plus `logs_dir()`, `epoptis_dir()`, `dist_dir()`, `registry_db_path()`,
  `registry_backups_dir()`, `registry_snapshots_dir()`,
  `deployment_binding_path()`. `load_config` is imported *inside*
  `resolve_state_root`, never at module scope, so `db_registry` and
  `EC/registry/store` stay import-light: importing them pulls in no config
  machinery (proved by `tests/test_state_root.py::TestImportDiscipline`). The
  answer is memoized per process with an explicit `reset_state_root_cache()`
  for tests. There is no fallback — an unresolvable root raises, because the
  only fallback available would be the code-relative location this module
  exists to remove.
- **Production identity (BL-162 AP-2)** is read from the code's own location,
  never from git and never from an environment variable:
  - `release_identity()` reads `release.json` (manifest v1, closed key set,
    40-hex `commit`) at the root holding the executing `Gepetto` package
    (`Path(__file__).resolve()` — a `current` junction resolves to the real
    release directory). No manifest → `None` (dev). A manifest that does not
    read as v1 raises `ReleaseManifestError`; the boot stops on it with exit 1
    (R-3), it never falls back to the dev reading.
  - `is_production_root()` / `production_identity()` = a valid manifest that is
    **not** a rehearsal, **no** `.git` entry (file or directory) at or above the
    root, the root is the **active** release of its ProdRoot
    (`<root>/../../current` resolves to it; a missing or broken `current`, a
    reparse loop or another target is not — BL-168 D1), and a state root
    **outside** that root. Filesystem only, no git
    subprocess; every uncertainty answers "not production". It is the one
    predicate remote-mutating operations gate on (`EC/profiles` reconcile,
    `EC/registry` write hook) — refusal token `NOT_PRODUCTION_ROOT`;
    nothing bypasses it (`--allow-dev-root` is accepted and has no effect,
    BL-168 D1), and nothing makes it `True`.
  - `dev_checkout_refusal()` is the separate, inverse question for operations
    that write into the source tree: `None` only for a provable development
    checkout (a `.git` at or above the root **and** no `release.json`).
    `export-baseline` refuses everywhere else with `NOT_DEV_CHECKOUT`.
  - `productive_marker(path)` classifies a store path as productive state
    (BL-168 Y1): it walks the ancestors of the path's junction-resolved and
    absolute spellings for `gepetto-productive-state-root.json` (valid content,
    a closed object: `{"kind": "gepetto.productive-state-root",
    "schema_version": 1}`). An unreadable or malformed marker still marks its
    root (fail closed); a missing marker is no proof of a non-productive root.
    Classification only, no cache, grants no release authority. The operator
    places it at the productive state root; no code creates one.
    `RegistryStore` refuses a marked registry to code that is not
    `is_production_root()` (`EC/registry` FACT_SHEET), and so does the
    persistence CLI for every store-opening command (Interface → CLI,
    productive-state guard).
- `db_registry.py` owns repository-relative migration, seed, classification and
  baseline locations for the four registered database roles; every `db_path`
  comes from `state_root`. `expected_version()` derives its value from the
  migration files.
- `Gepetto/MK/policies/resilience_policy.yaml` is the MK-owned resilience
  policy contract consumed directly by Persistence during preflight. A missing
  or invalid policy produces the named fail-closed fallback and visible faults;
  it is not a MainHost runtime-config fallback. **Invalid includes a mapping
  that declares one key twice**: both this loader and `classification.py` read
  YAML through `Gepetto.config.yaml_strict.strict_safe_load`, so a duplicate is
  a parse error rather than a last-wins resolution. `load_resilience_policy`
  classifies it as `INVALID_YAML` and takes the fallback — it still never
  raises — while `load_manifest` lets the `yaml.YAMLError` reach the caller.
- Snapshot, recovery-breaker and panic paths derive from the selected database
  path. Explicit CLI/library paths are invocation or dependency-injection
  inputs, not competing persistent authorities.

These are Persistence-owned location/recovery contracts (`KEEP LOCAL`), not
duplicates of BL-139 static runtime facts.

---

## Interface

### CLI

```powershell
python -m Gepetto.persistence <command> [options]
```

| Command | Purpose |
|---------|---------|
| `status [--db <n>]` | Report per-DB schema version vs. expected. Exit 0 iff all boot-gated DBs are OK (`assessment` reports `NOT_BOOT_GATED` and never moves the exit code). |
| `migrate up --db <n> [--target N] [--dry-run]` | Apply pending migrations. |
| `adopt --db <n> --as-version N` | One-shot adoption of pre-existing DB with fingerprint verification. |
| `seed --db <n> [--force]` | Apply ordered seed files. Refuses on non-empty target unless `--force`. |
| `stamp [--db <n>]` | Write the `_sys_metadata` identity stamp (role + owner). Idempotent; refuses to overwrite a differing stamp. |
| `snapshot --db <n>` | Take a restore-eligible curation snapshot beside the DB file. |
| `export-baseline --db <n> [--force-min-row-shrink]` | Manifest-validated curated export through the structural + semantic gate. **Dev checkout only:** it writes a tracked source file, so it refuses with `NOT_DEV_CHECKOUT` on a release root or anything without a `.git` (`dev_checkout_refusal()`). |
| `recover --db <n>` | Snapshot-first recovery with the role's capability arms. |
| `restore --db <n> --snapshot <path> [--allow-downgrade] [--dry-run] [--actor A]` | Operator rollback to a NAMED snapshot (any direction, healthy DB); see Restore below. Exit 0 success / dry run passed, 1 refused or failed. |
| `preflight` | Boot gate over every boot-gated DB (`assessment` observed only). No `--db`; exit 3 on policy fallback. |
| `release-identity` | Read `release.json` beside the executing code (R-3). Exit 0 with an OK line on a release root, exit 0 with a DEV line on a checkout without a manifest, exit 1 with an INVALID line when a manifest exists and is not v1. The OK line is `release | OK | tag=… | commit=… | rehearsal=<bool> | root=… | production=<bool>`; `production` is `is_production_root()` (WO-4-G), so beside the manifest it also resolves the state root (a config read). Touches no DB. The boot runs it before START/RESTART takes the lock (`EC/bootstrap` `probes.check_release_identity`, which reads only the `release | OK |` prefix) and again, lazily and only on a release root, for the pane-title label (`campaign.default_instance_label`: `production=True` → `PROD`, `rehearsal=True` → `REHEARSAL`). |
| `resilience-policy-check [path]` | Validate the MK resilience policy. |

Exit codes: `0` success, `1` operational failure, `2` argparse usage error.

**Productive-state guard (BL-168 V1, `cli.productive_state_refusal`).** One check in `main()` runs after parsing and before any handler. It classifies every store path the command may open (`touched_store_paths`):
- the `--db` spec, or every registered DB for `status`, `stamp` and `preflight`;
- the registry, when a governance DB is in scope (its semantic gate reads the registry);
- the `restore --snapshot` file.

If any of those paths lies under a marked productive state root (`productive_marker`) and the executing code is not `is_production_root()` (the active CURRENT, D1), the command prints `<command> | REFUSED | NOT_PRODUCTION_ROOT | <path, marker>` to stderr and exits `1`. No handler runs and no file is touched, not even preflight's R-3 manifest check.
- An invalid or unreadable marker still marks (fail closed).
- The marker is checked first, so an unmarked dev or test root never reads a release manifest.
- Nothing is cached.

| Commands | Guard |
|---|---|
| `status`, `migrate up` (incl. `--dry-run`), `adopt`, `seed`, `stamp`, `export-baseline`, `recover` (incl. `--dry-run`), `preflight` (incl. `--dry-run`), `snapshot`, `restore` (incl. `--dry-run`) | guarded |
| `release-identity`, `resilience-policy-check` | not guarded: they open no store |

The read paths are guarded too, because none of them is write-free. `connect_read` is a plain `sqlite3.connect` with no `mode=ro`. The last connection to a WAL DB folds the `-wal` into the file and deletes the sidecars on close, and an open in an existing directory creates a missing DB file. `connect_read` is shared across MK, M2 and E3, so it is not made read-only here.

**Limits:**
- Direct library calls outside the CLI are not guarded (`recover_database`, `MigrationRunner`, `restore_from_snapshot`, `stamp_identity`, ...).
- There is no exception for pre-activation migrations: a `migrate up` against the marked root runs only from the active CURRENT. Migration authority is BL-170.
- Only marked roots are protected. A missing marker is no proof of a non-productive root.

### Library

```python
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.bootstrap import check, BootstrapState
from Gepetto.persistence.adopt import adopt
from Gepetto.persistence.seed import apply_seeds
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.recovery import restore_from_snapshot, RestoreReport, RestoreRefused
```

### Restore — operator rollback (`recovery.restore_from_snapshot`, BL-165 AP-7)

`recover` restores only damaged DBs, and only from a snapshot at the code's expected version (it never rolls a healthy DB back; a newer DB is `schema_drift` → MIGRATE). `restore` is the explicit operator path:

`restore_from_snapshot(db, snapshot, *, actor, registry, allow_downgrade=False, dry_run=False) -> RestoreReport`
- `db` is a registry name, or the path of one of the registry's DBs. The CLI passes `DEFAULT_DB_REGISTRY`.

**Gates.** All run before any write; a failure raises `RestoreRefused` and nothing is written:
1. The DB is registered.
2. The snapshot is a file and is not the live DB.
3. The snapshot has the SQLite header.
4. The snapshot passes `integrity_check`.
5. The snapshot carries a readable schema version.
6. The snapshot carries the DB's L0 identity (role/owner).
7. The snapshot is not older than the live DB unless `allow_downgrade`. Upgrade and same version need no flag.
8. No process holds the DB or its sidecars:
   - Windows: an exclusive `CreateFileW` probe, which catches any open handle;
   - elsewhere: `BEGIN EXCLUSIVE` without a timeout.

The live version is read from a temporary copy of the DB and its `-wal`, so no gate (and no dry run) folds the live WAL into the file.

**Writes**, in order:
1. A verified `VACUUM INTO` snapshot of the live DB, tag `pre_restore`, in `snapshots/`.
2. Fold and remove `-wal`/`-shm`; refuse if they cannot be removed.
3. `_safe_replace`: raw `.pre-recover.<ts>` copy, staged copy revalidated, atomic replace, sidecars dropped, target re-verified.
4. A final `integrity_check` and version read.

It never migrates. A failed write step raises `RecoveryMechanicError`; the live state was saved first. `RestoreReport` carries:
- the DB and snapshot;
- `live_version` → `snapshot_version`, plus `downgrade`;
- `validations` (passed gates, in order);
- `sidecars_removed`;
- `pre_restore_snapshot`, `preserved`, `final_version`;
- `actor`, `dry_run`.

---

## Bootstrap Check — 6-State Table

`bootstrap.check(db_path, *, expected_version, db_name)` classifies a DB strictly read-only:

| DB file | `_schema_version` | Version | Result | Recovery |
|---------|-------------------|---------|--------|----------|
| missing | — | — | `DB_MISSING` | `migrate up --db <n>` |
| exists, no tables | — | — | `DB_EMPTY` | `migrate up --db <n>` |
| exists, tables | absent | — | `NEEDS_ADOPTION` | `adopt --db <n> --as-version N` |
| exists, version | present | `== expected` | `OK` | — |
| exists, version | present | `< expected` | `NEEDS_MIGRATION` | `migrate up --db <n>` |
| exists, version | present | `> expected` | `CODE_TOO_OLD` | manual investigation |

Outside the table: a file that exists but is not a valid SQLite DB raises `sqlite3.DatabaseError` to the caller.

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

Two helpers, distinct intent. Both autocommit (`isolation_level=None`), `timeout=5.0`.

| Helper | Foreign keys | Used for |
|--------|--------------|----------|
| `connect_read(db_path)` | OFF (intentional — diagnostic paths must open non-FK-clean DBs) | All read paths in production modules |
| `connect_write(db_path)` | ON | All write paths in production modules |

Tests in `Gepetto/persistence/tests/` deliberately keep direct `sqlite3.connect` calls — they simulate foreign DB states (pre-framework schemas, legacy `_schema_meta` rows) and must not be insulated by the helpers under test.

---

## Module Inventory

| File | Purpose |
|------|---------|
| `__init__.py` | Package docstring. |
| `__main__.py` | `python -m Gepetto.persistence` entry; delegates to `cli.main()`. |
| `_db.py` | `connect_read` / `connect_write` helpers. |
| `runner.py` | `MigrationRunner`, `Migration`, `MigrationError`, `_split_sql`, `_validate_sql`, `_SCHEMA_VERSION_DDL`. |
| `bootstrap.py` | `check()`, `BootstrapState`, `BootstrapResult`. |
| `adopt.py` | `adopt()`, `AdoptResult`, `AdoptError`, `AdoptAlreadyError`, `AdoptFingerprintError`. |
| `seed.py` | `apply_seeds()`, `SeedError`, `SeedVersionMismatchError`, `SeedNonEmptyError`. |
| `db_registry.py` | `DbSpec`, `DEFAULT_DB_REGISTRY`, `expected_version()`, `make_auto_snapshot_hook()` — neutral library seam for domain/EC/MK consumers. |
| `cli.py` | `main()`, per-command handlers (argparse `set_defaults` dispatch); pure CLI adapter, no library surface. |

---

## Dependencies

**Requires:** Python stdlib only (`sqlite3`, `argparse`, `pathlib`, `re`, `difflib`, `tempfile`, `shutil`, `datetime`, `dataclasses`, `enum`, `contextlib`, `logging`).
**Used By:**
- `python -m Gepetto.persistence` CLI (operator-driven)
- the bootstrap campaign (`Gepetto/EC/bootstrap`) calls `preflight --dry-run` to
  inform the start plan, then `preflight` as the mutating pre-spawn step
- Test fixtures across `Gepetto/EC/registry/tests/`, `Gepetto/MK/governance/tests/` consume `DEFAULT_DB_REGISTRY` + `expected_version()` to avoid hardcoded version literals.

---

## Gotchas

- **No down-migrations.** Downgrade = restore from backup. Linear history only.
- **Restoring an older snapshot of the registry rolls the DEVICE back at the next reconcile.** A snapshot is not an inert archive: the Registry is the desired state, so replacing it with an earlier one makes that earlier content authoritative, and `EC/profiles` converges the device onto it — a profile added since the snapshot disappears from the next generated release, and a ceiling that was raised comes back down. Nothing warns first; the reconcile is doing exactly its job. Before restoring, decide whether the device should follow, and if not, converge deliberately afterwards. The safety net is that every *sanctioned* write already snapshots (`make_auto_snapshot_hook`, plus the pre-migration snapshot the runner takes), so the state you are leaving is itself recoverable — a restore is reversible in the same way it is dangerous.
- **`current_version()` is strictly read-only** — does not create the DB file, does not create `_schema_version`. Required so `bootstrap.check` can call it against pre-framework DBs without side-effects.
- **Fingerprint comparison excludes framework + SQLite tables.** Only domain tables and indexes are compared. The exclusion rule is `name.startswith("sqlite_") or name.startswith("_")`.
- **Empty migrations directory** = development-state error, reported as `ERROR | No migrations configured (migrations_dir is empty)`. Not a runtime failure.
- **A duplicated key inside one classification entry is a load error, not a silent overwrite.** The manifest's own duplicate guards compare entries across a list, so a `table:` written twice inside a single entry would collapse before `parse_manifest` could see the collision. Strict YAML loading is what stops the collision disappearing on the way in.
- **`seed --force` overrides only the non-empty refusal.** Version mismatch, missing DB, validation errors, malformed filenames all still fail.

---

## Test

```powershell
cd <lane root>
.\.venv\Scripts\python.exe -m pytest Gepetto\persistence\tests -v
```

(`uv run --locked` resyncs the venv silently and is no longer canonical — master §6.3.)
