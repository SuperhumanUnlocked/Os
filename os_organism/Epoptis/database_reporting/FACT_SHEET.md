# Epoptis Database Reporting — Fact Sheet

The Database Guard: read-only observation of the **own instance's** SQLite stores, published
as one typed document that the Epoptis Observer launches, reads and relays.

| Module | Role |
|---|---|
| `inventory.py` | Binds the own target and lists one subject per declared store, from file-system metadata only; opens no database |
| `acquisition.py` | The read seam: opens one inventoried store strictly read-only, one bounded read transaction |
| `conformity.py` | Schema/version/stamp conformity against the role's own migration chain built in scratch; adds health and backup evidence |
| `reference.py` | Registry/governance seedable-public projection against the own bound reference baseline |
| `backup.py` | Backup and recovery evidence from file metadata and existing records only |
| `result.py`, `__main__.py` | The result document and the `python -m` entry |

Observer side: launch, deadline, environment and per-role merge are owned by the Observer
(`os_organism/Epoptis/observer/FACT_SHEET.md`, database collector; code
`observer/src/collector/database.rs`); peer relay and served rows by its section
"Relay of database observations". The Observer reads this document with closed types in
`observer/src/collector/report.rs` (`report::database`).

## Entry and exit codes

Run from the root of the code being observed, with that root's interpreter:

```powershell
.\.venv\Scripts\python.exe -m os_organism.Epoptis.database_reporting --environment <id> --machine-config <observer.local.json> --output-dir <dir>
```

All three arguments are required. Writes `<dir>\database-result.json`.

| Exit (`result.EXIT`) | Meaning |
|---|---|
| 0 | `EVALUATED` document written |
| 2 | Usage error (argparse); nothing written |
| 3 | Binding refused; a `REFUSED` document was written |
| 4 | Failure; a `FAILED` document was written when the directory took one. An oversized or unwritable result is replaced by a `FAILED` document (best effort) |

The Observer launches it from `<launcher_root>\.venv`, cwd `launcher_root`, with every ambient
`GEPETTO_*` and `OS_ORGANISM_*` variable removed and `OS_ORGANISM_ROOT=<root>\os_organism` and
`OS_ORGANISM_INSTANCE_DIR=<own instance dir>` set (`database.rs` `STRIPPED_PREFIXES`,
`ROOT_VARIABLE`, `INSTANCE_DIR_VARIABLE`), deadline 120 s (`DEADLINE`). Nothing ambient can
point the child at another bundle or state root.

## Import rule

- `database_reporting` imports only the standard library, itself and `os_organism.persistence`
  (PL ruling 2026-11-29). `dependency_reporting` still imports neither persistence nor config.
- Only public persistence names: no underscore module, imported name or attribute of a
  persistence import. Among them: `store_compare.schema_objects`, `object_alteration`,
  `DATABASE_PROPERTIES`, `SEQUENCE_TABLE`, `SCHEMA_VERSION_TABLE`; `identity.read_stamp`,
  `stamp_identity`; `reference_intake.load_portable_baseline`, `differing_fields`;
  `lane_reference.REGISTRY_SOURCE`, `GOVERNANCE_SOURCE`, `authz_role_columns`;
  `state_root.SNAPSHOTS_DIR_NAME`, `BACKUPS_DIR_NAME`; `snapshot.SNAPSHOT_SUFFIX`;
  `runner.MigrationRunner`; `connect_read` (scratch only, see Conformity). These are aliases of
  the objects persistence uses itself.
- Enforced by `tests/test_inventory.py::TestImportFence` (all three rules), because
  `tools/check_import_boundaries.py` does not scan `os_organism/Epoptis` (no `__init__.py`).
- `inventory.py` imports persistence inside `take_inventory` (`_Seam.load`): an unimportable
  seam raises `InventoryFailure`, never an empty or conforming inventory. `conformity.py`,
  `reference.py` and `backup.py` import persistence at module scope, so without it there is no
  result at all. `reference.py` pulls in MK, EC and config transitively through
  `lane_reference` / `reference_intake`.

## Inventory (`inventory.py`)

`take_inventory(environment_id, *, machine_config) -> Inventory`; raises `InventoryRefused`
(`code`, `detail`, `roles`) or `InventoryFailure`. `Inventory.to_dict()` is the JSON form
(paths as strings, enums as values).

- **`machine_config`**: only its `roots` object (environment id → root) is read
  (`observer.local.json`: `production`, `lane_1`, `lane_2`). A `null` root is an environment not
  on this machine: left out, so binding it is `UNKNOWN_ENVIRONMENT`. Any other value that is not
  a non-empty string, or an empty/missing `roots`, is `MACHINE_CONFIG`.
- **Own instance only.** The bound root must resolve to the running code's root
  (`state_root.release_manifest_path().parent`). A release is bound through its `current`
  pointer; a development tree only by its own spelling, never through a link.
- **Expected stores** come only from `db_registry.DEFAULT_DB_REGISTRY` and `state_root`; this
  package keeps no list of roles or paths.

**`TargetBinding`:** `environment_id`, `kind` (`production` | `development`), `source_root`,
`source`, `state_root`, `active_store_root` (own generation directory, or the state root),
`release_id`, `generation_id`, `productive_marker`.

**`SourceIdentity`:**
- release: manifest commit, tag, source/tree/lock digests; `content_digest` = `tree_digest`;
- development: `commit` = HEAD, `dirty`, and `content_digest` = sha256 over HEAD, the binary diff
  against HEAD and every untracked non-ignored file's sha256. An untracked file with a database
  suffix is bound by `lstat` metadata, so no database byte is read.
- Git runs read-only (`--no-optional-locks`) and only after it is shown to read the tree's own
  work tree and repository; an inherited `GIT_DIR`/`GIT_WORK_TREE` pointing elsewhere is
  `SOURCE_UNIDENTIFIED`.

**`Subject`:** `role`, `owner` (`DbSpec.schema_owner`), `engine` (`sqlite` for a declared store;
none for an undeclared candidate, never opened), `canonical_path`, `classification`, `physical`
(`PhysicalIdentity` from `os.lstat`: volume, file id, size, `modified_ns`, links),
`declaration` (`DeclarationIdentity`: DbSpec fields, code-relative paths, `expected_version`
from the migrations-directory listing, digest, `problem`), `applicability` (`boot_gated` |
`on_demand`), `aliases`, `detail`.

| Classification | Meaning |
|---|---|
| `expected_present` | the declared file is there, a regular file |
| `expected_missing` | the declared file or its role directory is absent |
| `unknown` | not inspectable, a reparse point, not a regular file, or the registry entry does not resolve |
| `undeclared` | an entry with a database suffix no DbSpec declares |

### Discovery

Bounded and non-recursive, one level each: the state root; with an active generation,
`generations/` and the own generation; each live role directory (parent of each declared
path). Candidates end in `.db`, `.sqlite` or `.sqlite3` (case-insensitive). `coverage` lists
what was scanned, the limits and every directory not entered.

| `Exclusion` reason | Covers |
|---|---|
| `base_store_adjunct` | `store_generation.is_base_store`: SQLite sidecars, `snapshots`, registry `backups`, access `pending_payloads`, recovery markers |
| `generation_record` | `generation.json` |
| `inactive_generation` | another generation, or `generations/` when the code has none |
| `inactive_base_store` | a base role directory while a generation is active |
| `subdirectory_not_scanned` | any other directory |
| `not_a_database` | any other file |

| `Deviation` code | Meaning |
|---|---|
| `undeclared_database` | a candidate no DbSpec declares |
| `reparse_point` | a reparse point, never followed |
| `unreadable` | an entry that cannot be inspected |
| `unexpected_type` | a directory where a file belongs, or the reverse |
| `alias` | two candidates with one volume and file id; one subject, the other path in `aliases` |
| `role_conflict` | one physical file carrying two declared roles |
| `identity_conflict` | one file id with differing size or mtime |
| `generation_store_missing` | the own generation has a valid COMPLETE record but lacks this store; subject `expected_missing` |

### Refusals (`InventoryRefused.code`)

Every refusal comes before any directory of the state root is listed.

| Code | When |
|---|---|
| `MACHINE_CONFIG` | `roots` is unreadable or malformed |
| `UNKNOWN_ENVIRONMENT` | the id is not bound (or bound to `null`) |
| `FOREIGN_ROOT` | the bound root is relative, does not resolve, or is not this code's root |
| `ALIAS` | a development root bound through a link, or a state root reached through a reparse point/alias |
| `REPARSE_ESCAPE` | a directory the discovery would list is a reparse point |
| `RELEASE_MANIFEST` | a damaged `release.json` |
| `NOT_ACTIVE_RELEASE` | a release that is not `production_identity` |
| `NOT_A_CHECKOUT` | no release and not a development checkout |
| `STATE_ROOT_UNBOUND` | the state root does not resolve |
| `FOREIGN_STATE_ROOT` | the process resolves another state root than the own bundle configures; a development state root outside its tree; a marker of another root; a development tree resolving a store generation |
| `PRODUCTIVE_STATE` | a development state root under a productive marker |
| `PRODUCTIVE_MARKER_INVALID` | an invalid marker on the production state root |
| `GENERATION_FROZEN` | the own generation has a freeze record |
| `GENERATION_INCOMPLETE` | the own generation's record is not a valid COMPLETE one (`store_generation.complete_record_problem`) |
| `DECLARED_PATH_FOREIGN` | a declared path that is not `<role dir>/<file>` of the active store area |
| `SOURCE_UNIDENTIFIED` | git fails, reads another repository, or an untracked file is unreadable |
| `BINDING_CHANGED` | `verify_binding` only: all checks pass but bind another target, or the inventory was not issued |

A store missing from a valid COMPLETE generation is not a refusal: it is reported per store
(`expected_missing` + `generation_store_missing`). Admission (`store_generation.validity_problem`) still refuses
that generation for operation; the inventory only observes.

### Binding recheck (`verify_binding`)

`verify_binding(inventory) -> None` re-runs the same checks (`_checked`) on the machine file the
inventory was bound from: own root, active release and its manifest identity, state root,
productive marker, store generation, freeze record, COMPLETE record, every declared store path.
It raises the refusal that now fails, or `BINDING_CHANGED` when everything passes but binds
otherwise (`roles` set when only those stores' declared paths moved). It lists no state
directory, reads no database, and does not recompute a development content digest (that is the
code's identity, not the binding).

Rechecks happen before the open and after the close of each store, in the backup observation,
and once more before publication (`result._recheck`). A store whose read contributed facts and
whose binding no longer holds is published as an after-close refusal
(`conformity.binding_changed`: `UNKNOWN`, `acquisition_failed`,
`binding_changed: before publication: …`, facts discarded); only the affected roles when only
declared paths moved. The operating admission (`admit_state_path`) is deliberately not consulted
(PM decision 2026-11-29).

## Acquisition (`acquisition.py`)

`acquire(inventory, role, reader, *, bounds=BOUNDS, cancel=None, tables=None, columns=None) -> Acquisition`,
or `AcquisitionFailed` (`code: FailureCode`, `detail`, `duration_s`).

**Target.** Only the single `expected_present` subject for `role` of an inventory
`take_inventory` issued in this process (checked by object identity: an equal copy does not
pass). There is no path argument.

**Binding and file identity**, before the open and after the close: `verify_binding` (refusal →
`binding_changed`); volume serial + file index against the inventory before the open and against
the pre-open value after the close (mismatch or no longer a regular file → `identity_changed`).
Either way the facts are discarded. A freeze, switched release or moved declaration with an
unchanged file is caught by the binding recheck, not by file identity.

**Open and read hardening:**
- URI `file:…?mode=ro` plus `PRAGMA query_only=ON`, and on top:
  - an authorizer admitting only SELECT, table reads, functions, recursive CTEs and exactly these
    pragmas in read form: no-argument `READ_PRAGMAS` (`application_id`, `encoding`,
    `freelist_count`, `journal_mode`, `page_count`, `page_size`, `schema_version`,
    `user_version`) and one-schema-object-argument `SCHEMA_PRAGMAS` (`foreign_key_list`,
    `index_list`, `index_xinfo`, `table_xinfo`, used as `pragma_<name>(?)`). Every other pragma
    and every write form (`name=value`) is refused;
  - `tables` (when given): the only tables, `pragma_*` functions included, whose columns may be
    read; `columns`: per table, the only readable columns (`*` included in the refusal);
  - attached-database limit 0.
  - Why: `ATTACH` under `mode=ro` + `query_only` still creates an empty file, and
    `PRAGMA query_only=OFF` is accepted (measured, SQLite 3.53.1).
- **Transaction control stays with `acquire`:** it issues `BEGIN` and `ROLLBACK`; while the reader
  runs the authorizer refuses every transaction statement and savepoint; afterwards the
  connection must still be in that transaction (`transaction_lost`).
- **The reader gets a `ReadConnection`** (`execute` only); its `ReadCursor` has `fetchone`,
  `fetchmany`, `fetchall` and iteration. No commit, rollback, close, script, authorizer or
  progress-handler access.
- One deferred `BEGIN`, the reader, `ROLLBACK`, close: one bounded read transaction per physical
  database, no hold, no retry.

**The seam never:** uses `connect_read`; uses `immutable` or `nolock`; changes journal mode or
checkpoints; copies main or WAL or backs up to scratch; creates a missing file; falls back to a
writable open; touches a sidecar itself. `connect_read` is excluded because it is a plain
writable open: the last connection to close folds `-wal` into the main file and deletes the
sidecars (`persistence/_db.py` `connect_read` docstring). For ad-hoc probes of a live store,
read a byte copy, never the store through `connect_read`.

**SQLite itself** creates or updates `-shm`, and on a WAL database whose `-wal` is absent leaves an
empty `-wal`. Persistence treats both as sidecars of a store at rest.

**`Acquisition`:** `role`, `path`, `identity` (pre-open `PhysicalIdentity`), `result`,
`fetched_rows`, `fetched_bytes`, `result_bytes` (result as canonical JSON), `duration_s` (open
through close), `bounds`.

**`snapshot_probe`** (a reader): `journal_mode`, `page_size`, `page_count`, `freelist_count`,
`schema_version`, `user_version`, `application_id`, `schema_objects` (`sqlite_schema` count),
`snapshot_stable` (`schema_version` and `page_count` equal before and after the count).

**Bounds** (`Bounds`; a caller may only tighten them, each must lie in `(0, default]`):

| Constant | Value | Enforced by |
|---|---|---|
| `BUSY_WAIT_S` | 0.25 s | SQLite busy timeout (actual wait coarser, SQLite sleep granularity) |
| `QUERY_DEADLINE_S` | 2.0 s | progress handler, from `BEGIN` |
| `TOTAL_DEADLINE_S` | 3.0 s | progress handler from the open, plus a check after the close |
| `MAX_RESULT_ROWS` | 1000 | the cursors: every fetched row of every statement counts |
| `MAX_RESULT_BYTES` | 65536 | the cursors over fetched cell payload (text UTF-8, blob as is, number 8, NULL 0); then once more over the result as canonical JSON |
| `PROGRESS_STEPS` | 1000 | VM steps between deadline/cancellation checks |

The bound binds the extraction, not the result shape: a reader that nests rows or swallows the
cursor's exception still fails `result_too_large`. Headroom: one registry profile costs about
690 projected bytes, so the registry store is the first to hit `MAX_RESULT_BYTES` as profiles
grow (the store then turns UNKNOWN with `extraction_truncated`).

**Cancellation** (`threading.Event`): set before the open, there is no open; set during the read,
the next progress check interrupts the statement. A busy wait is not interrupted; it ends within
`BUSY_WAIT_S`.

| `FailureCode` | When |
|---|---|
| `not_acquirable` | not an issued inventory, no single subject for the role, or not `expected_present` |
| `binding_changed` | `verify_binding` refuses, before the open or after the close |
| `missing` | the file is absent (`mode=ro` does not create it) |
| `unreadable` | cannot be opened (held exclusively, `-shm` unusable) or not a database |
| `busy` | a lock outlasts the busy wait |
| `deadline_exceeded` | the query or total deadline passed |
| `cancelled` | the event was set |
| `identity_changed` | see Binding and file identity |
| `statement_refused` | a write, a transaction statement, a table outside `tables`, a column outside `columns`, or anything else the authorizer denies |
| `transaction_lost` | the reader returned outside the seam's transaction |
| `result_too_large` | the extraction or the result passed a bound |
| `reader_failed` | the reader raised or its SQL failed (including `VACUUM` and a nested `BEGIN`) |

Every failure closes the handle and carries no facts, so none can read as conformity. There is
no coordination with the owning services and therefore no "coordination denied" code.

## Store conformity (`conformity.py`)

`check_store(inventory, role, *, bounds=BOUNDS, cancel=None) -> StoreConformity`.

**Expected:** the role's chain (`DbSpec.migrations_dir`) applied by `MigrationRunner` to a scratch
database, stamped by `identity.stamp_identity` with the declared role and owner, read back with
`connect_read` (scratch only). The scratch is a fresh `tempfile.mkdtemp` directory, refused
(`expected_unbuildable`) if it lies under a productive marker, the state root or the source
tree, and removed afterwards. Seeds are not applied (rows, not structure). Cached per process by
(role, declaration digest, chain digest, version); the chain digest covers every migration
file's name and bytes.

**Observed:** one acquisition with `tables` = `SCHEMA_TABLES` (`sqlite_master`, `_schema_version`,
`_sys_metadata`, the four `pragma_*` functions) plus, for registry and governance, the reference
table restricted to its projected columns. It reads the stamp, the applied versions,
`DATABASE_PROPERTIES` (`encoding`, `user_version`, `application_id`) and the structure via
`store_compare.schema_objects` (tables with columns, foreign keys and stored SQL; indexes with
flags and key columns; views and triggers with SQL; `_schema_version` and `_sys_metadata`
included), plus the reference projection. No other row or column is read: the seam refuses it.

**Comparison** (after the acquisition, outside its transaction): `store_compare` object facts,
`object_alteration` aspects; `sqlite_sequence` skipped; stamp states `ok` | `unstamped` |
`divergent`. A store behind its declaration is compared with the chain at its own version (a
clean old store shows only the version); one ahead or unversioned with the declared head.

**`StoreConformity`:** `role`, `path`, `conformity`, `declared_version`, `observed_version`,
`version` (`equal` | `behind` | `ahead` | `unversioned`), `compared_to_version`, `identity`,
`differences`, `truncated` (beyond `MAX_DIFFERENCES` = 64), `unknown`, `detail`, `reference`,
`extraction_truncated` (a bound stopped the extraction: the whole store is UNKNOWN, never a
partial verdict), `health`, `backup`, `fetched_rows`, `fetched_bytes`, `result_bytes`,
`duration_s`.

**`Difference`:** `kind` (`table` | `index` | `view` | `trigger` | `property` | `versions` |
`identity`), `name`, `change` (`missing` | `extra` | `changed`), `aspects` (`sql`, `columns`,
`foreign_keys`, `flags`, `key_columns`, `column:<name>`; `missing:<v>` / `extra:<v>` /
`duplicate` for versions; the identity state).

| `conformity` | When |
|---|---|
| `conforming` | version `equal`, identity `ok`, no difference |
| `nonconforming` | anything differs, same-version drift included |
| `unknown` | not established (`unknown` says why) |

| `UnknownReason` | When |
|---|---|
| `not_acquirable` | not an `expected_present` subject of an issued inventory |
| `declaration_invalid` | the declaration has a problem, or the chain cannot be listed or read |
| `declaration_changed` | the registry now declares otherwise than at the inventory |
| `expected_unbuildable` | the chain does not build to the version, or the scratch location is inadmissible |
| `acquisition_failed` | the acquisition failed; `detail` starts with its `FailureCode` |
| `observation_invalid` | `_schema_version` holds a non-integer version |

**`StoreHealth`** (`health`): `reachable` (inventory says `expected_present`), `readable`
(acquisition succeeded; `False` with the failure in `detail`; `None` when not attempted). No
integrity verdict.

## Reference conformity (`reference.py`)

The owners' projection; this package keeps no list of tables, keys, columns or ids.

- **Source:** `lane_reference.REGISTRY_SOURCE` (`runtime_instances` by `runtime_profile_id`) and
  `GOVERNANCE_SOURCE` (`clients` by `client_id`). Access and assessment declare none:
  `not_declared`.
- **Artifact:** the source's baseline in the inventory's `source_root`; it must resolve inside that
  tree (`artifact_not_own`), is validated by `reference_intake.load_portable_baseline` (tree's
  migrations and classification manifest, portable values only); `artifact_sha256` names the
  bytes compared.
- **Projection:** the classification manifest's `seedable-public` columns of the one
  durable-curated table. Never selected (and refused by the seam): registry `seedable-local`
  placement, runtime status, timestamps, `runtime_desired_state`; governance grants, limits,
  audit, `workspace_root`, `client_bindings`. The reader first checks the columns against the
  schema read in the same transaction (SQLite reads an unknown double-quoted column as a string
  literal): a missing one is `store_lacks_projection`.
- **Comparison** outside the transaction with `reference_intake.differing_fields`
  (`typed_equal`): missing keys (in artifact, not store), extra keys, changed field names.
  Identifiers and field names only, never values.

**Policy.** Seedable-public defines the projection, not a duty to be equal.

| Owner declaration | Effect |
|---|---|
| MK C2 `consistency_checks.RequiredRowCheck`: every `authz_manifest.json` role with `required: true` exists as a client with `authz_manifest.role_columns(role)` | **binding** (PL ruling 2026-11-29): those clients (`binding_keys`) and columns (`binding_fields`) against the own baseline → `conforms` / `drift`; baseline disagreeing with the authz manifest there → `unknown` / `evidence_disagrees` |
| EC registry: a curated write never refreshes the git baseline until an operator exports it | registry: nothing binding |
| persistence lane provisioning: a COMPLETE lane is not compared with the reference's rows | no steady-state equality duty |
| persistence release admission: live drift outside the ids a release writes is never looked at | the same |
| MK C3 `ReconstructionDriftCheck` | compares with the reconstruction oracle, not the artifact: not used |

Every difference outside the binding subset is informational.

**`ReferenceConformity`:** `role`, `status`, `declarations`, `table`, `key`, `artifact` (relative
to the own tree), `artifact_sha256`, `binding_keys`, `binding_fields`, `binding_differences`
(`<key>: missing` | `<key>.<field>`), `missing_keys`, `extra_keys`, `changed`
(`ChangedKey(key, fields, binding)`), `truncated` (beyond `MAX_KEYS` = 64 per list), `unknown`,
`detail`.

| `status` | When |
|---|---|
| `conforms` | binding subset equal (other differences informational) |
| `drift` | a binding key missing, or a binding field differs |
| `not_declared` | no owner declaration requires equality |
| `unknown` | required evidence missing/invalid, or the store not (completely) read |

| `ReferenceUnknown` | When |
|---|---|
| `not_observed` | the acquisition did not happen or failed (bound exceeded included) |
| `artifact_invalid` | baseline missing, unreadable or invalid against its own tree |
| `artifact_not_own` | baseline resolves outside the own bound tree |
| `table_not_curated` | table not durable-curated with a public key in the own manifest |
| `authz_manifest_invalid` | governance: the own authz manifest does not load |
| `evidence_disagrees` | governance: baseline disagrees with the authz manifest on the binding subset |
| `store_lacks_projection` | the store's table lacks a projected column |

## Backup and recovery evidence (`backup.py`)

`observe(inventory, role, *, now=None) -> BackupEvidence`; `check_store` calls it for every store
(also unread ones) as `StoreConformity.backup`. It runs after `verify_binding`; a changed binding
reads nothing.

| Evidence | Location and scope |
|---|---|
| Database snapshots | `<role dir>/snapshots/<stem>.<UTC>.v<n>.<tag>.snapshot.db` (persistence `snapshot_database`; tags `manual`, `auto`, `pre_migration`, `pre_restore`). Whole database by `VACUUM INTO`. Time = the name's UTC stamp (persistence's recency basis), never mtime |
| Partial exports (registry only) | `<registry dir>/backups/registry_<YYYYmmdd>_<HHMMSS>_<operation>.json` (EC registry tooling, before destructive operations). `runtime_instances` rows only |
| Retained store generations (production) | every other `generations/<id>`, its `generation.json` state and whether it holds this store. Reported apart (`retained_generations`); a generation is not a backup and is never counted |
| Release receipts (production) | `<ProdRoot>/release-ops/*.json`, newest 64; `cutover-*` and `thaw-*` records are skipped (prefix, case ignored) before the window is taken; subdirectories not read. Each snapshot entry of this store (`db`, `path`, `integrity`, `bytes`, `sha256`, `at`) is the only bound integrity record |

**Never:** open an artifact as a database; run a snapshot, restore, revalidation or recovery entry
point, `integrity_check`, `quick_check` or `foreign_key_check`; read an export's rows; write.

| `Integrity` | When |
|---|---|
| `recorded_ok` | a receipt of this ProdRoot records `integrity: ok` with a sha256 for exactly this file; `integrity_source` names receipt, `at`, integrity and sha256 |
| `recorded_not_ok` | such a receipt records anything else |
| `unverified` | no record states it (its producer verified it on write, but recovery defines validity as revalidation at restore time) |
| `unknown` | a receipt that may state it is unreadable or its entry malformed |

**Policy:** no owner declaration requires an artifact at any age or count, so `policy` is
`not_declared` for every store and a missing artifact is no deviation; no age threshold, no RPO.
Count and age prove neither integrity nor a restore. `restore_evidence` is always "none
recorded": no owner persists a restore record. The declarations found are listed in
`backup.DECLARATIONS`.

**Foreign, never counted:** anything reached through a link or not a regular file; a receipt of
another ProdRoot; a receipt entry outside this store's own snapshot location; a generation
reached through a link. **Adjuncts not covered:** a present access `pending_payloads` directory
is named in `adjuncts_not_covered`; no database snapshot contains it.

**`BackupEvidence`:** `role`, `policy`, `declarations`, `observed_at`, binding
(`environment_id`, `active_store_root`, `generation_id`), `locations`, `adjuncts_not_covered`,
`retained_generations`/`retained_truncated`, `foreign`/`foreign_truncated`, `receipts`
(`ReceiptEvidence`: `state` not_applicable | read | partly_unreadable | unreadable | absent,
`read`, `problems`, `recorded_missing`), `restore_evidence`, `detail`.
**`Location`:** `kind` (`database_snapshot` | `partial_export`), `scope`, `path` (relative to the
active store root), `state` (`present` | `empty` | `absent` | `unreadable` | `foreign`), `count`,
`newest_time`, `newest_age_s`, `artifacts` (newest first, ≤ `MAX_LISTED` = 64), `truncated`,
`unrecognized`, `detail`. **`Artifact`:** `kind`, `name`, `path`, `time`, `age_s`, `size`,
`label`, `schema_version`, `integrity`, `integrity_source`.

**Bounds:** ≤ 10,000 entries per location (`MAX_SCANNED`; more → `unreadable`, nothing counted);
64 receipts read; records over 1 MiB or reached through a link are not read.

## Result contract (`result.py`)

`collect(environment_id, machine_config, *, clock=utc_now)` returns one document;
`write(document, directory)` writes `database-result.json` atomically (temp file in the same
directory, fsync, `os.replace`); `failure_document(...)` builds a `FAILED` document for a
failure outside `collect`.

- **Header:** `schema` `gepetto.database-guard.result`, `schema_version` 1, `guard` `database`,
  `status` `EVALUATED` | `REFUSED` | `FAILED`, `environment_id`, `started_at` / `finished_at`
  (ISO 8601 UTC), `refusal`, `failure`, `stores`, `stores_truncated` (always 0: the registry
  bounds the stores). The schema string is a persisted wire identity: do not rename.
- **`binding`:** `environment_id`, `kind`, `source_root`, `source_kind`, `source_commit`,
  `source_content_digest`, `source_dirty`, `state_root`, `active_store_root`, `release_id`,
  `generation_id`; `null` when refused or failed before a binding.
- **Refused or failed is a typed document**, never only an exit code: `InventoryRefused` →
  `REFUSED` with `refusal {code, detail}`; any other exception → `FAILED` with
  `failure {code, detail}` (detail ≤ 2000 characters). Both carry no stores.
- **`stores[]`** (EVALUATED, declared roles only): `role`, `path`, `presence`,
  `identity {volume, file_id, size, modified_ns}`, `observed_at`, `conformity`, `schema`,
  `reference`, `backup` (summary: locations, counts, receipts state), `health {reachable,
  readable, detail}`, `extraction_truncated`, `error`. `conformity` is `DRIFT` when the schema is
  nonconforming or the reference drifts, `UNKNOWN` when either is not established, else
  `CONFORMS`; backup evidence never decides it. Every inner list is bounded by its producer and
  carries its own truncation count.
- **`error`** is set exactly when the store could not be read (classification `unknown`, or a
  present store whose acquisition failed or did not run). `expected_missing` is a fact, no error.
- **Size limit** `MAX_RESULT_BYTES` = 256 KiB: `encode` / `write` refuse a larger document
  (`ResultTooLarge`, nothing written); the Observer checks the size before parsing. Worst case
  (four stores, 64 schema differences and 3 × 64 reference keys each) is about 160 KiB.

`tests/test_result.py` runs the entry in process on synthetic lanes and keeps the Observer's
fixture `observer/src/collector/fixtures/database-result.json` in the shape this writer produces.
A change to the document shape therefore touches `result.py`, the Observer's
`report::database` types and that fixture together.

## Limits

- **Inventory reads metadata only:** no `sqlite3` connection, no content read, nothing written. A
  present file is not proved to be a database; an undeclared candidate's engine is not asserted.
- **Test evidence is synthetic.** The tests build stores from the current migration chains; real
  stores and real backup trees are not exercised by tests.
- **The reader is in-package code.** `ReadConnection` withholds the connection API but is not a
  sandbox: Python that reaches its private attribute can remove the authorizer. The protections
  hold against a reader's SQL; the transaction post-check still catches a reader that ends the
  transaction that way.
- **State root as this process resolved it.** `state_root.resolve_state_root` is memoized per
  process (the state root does not move while a process runs); a config change under a running
  process is not seen.
- **Two owner name schemes are restated** in `backup.py`: the snapshot name (persistence
  `snapshot.py`) and EC registry tooling's export name (`_BACKUP_NAME_RE` there; EC cannot be
  imported). A changed scheme makes artifacts `unrecognized`, never counted.
- **Non-recursive.** Subdirectories are named, never entered; databases inside them (for example a
  scratch directory under a role) are outside coverage. State-root directories holding no
  declared store are not entered. Reparse points are reported, never followed.
- **Not interpreted.** No integrity verdict on a store or artifact; backup evidence is never
  judged against age or count.
- **Tracked `*.db` files** would be read by `git diff` for a development identity; the repository
  tracks none — keep it that way.

## Verification

Tests: `os_organism/Epoptis/database_reporting/tests/` (`test_inventory.py`,
`test_conformity.py`, `test_backup.py`, `test_result.py`), no `live`/`tier_b` markers. Owned by
the DevInfra Family `epoptis.database_reporting` (prefix trigger on the package, root slot
`epoptis.database_reporting.oracle` over its `tests` directory), so a test added there is a
member without a catalog edit; a new production module still plans `CATALOG_CHANGE`.

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider os_organism\Epoptis\database_reporting\tests
```
