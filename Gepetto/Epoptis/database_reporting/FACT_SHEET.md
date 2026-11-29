# Epoptis Database Reporting — FACT SHEET

The Database Guard of Epoptis (BL-194 AP B1). This package names what the guard
observes. Reading identity, integrity and backup evidence comes in later slices.
- **AP B1-1, the inventory** (`inventory.py`): for the own instance, the
  target binding and one subject per managed SQLite store, from file-system
  metadata only. It opens no database.
- **AP B1-2, the acquisition seam** (`acquisition.py`): opens one inventoried
  store strictly read-only and hands a reader a read-only connection view inside
  one bounded read transaction. Readers: `snapshot_probe` (committed metadata)
  and the store reader of `conformity.py` (schema, plus the reference
  projection of registry and governance); none reads any other row or column.
- **AP B1-2, store conformity** (`conformity.py`): compares each store's
  stamp, migration versions and normalized structure with what its own
  migration chain builds in scratch.
- **AP B1-2, reference conformity** (`reference.py`): compares the
  seedable-public projection of registry and governance with the own bound
  reference artifact; binding only where an owner declaration requires
  equality.

## Import rule (PL ruling 2026-11-29)

- `database_reporting` may import the standard library, itself and
  `Gepetto.persistence`, nothing else.
- The BL-162 rule "Epoptis imports neither persistence nor config" stays binding
  for `dependency_reporting`.
- Only public persistence names: no underscore module, imported name or
  attribute of a persistence import (WO-B1-2-C).
- `tests/test_inventory.py::TestImportFence` holds all three rules. It is needed
  because `tools/check_import_boundaries.py` does not scan `Gepetto/Epoptis`.
- `inventory.py` imports persistence inside `take_inventory`, not at module
  scope. A seam that cannot be imported raises `InventoryFailure`, never an
  empty or conforming inventory. `conformity.py` and `reference.py` import
  persistence at module scope: without persistence they do not import, so there
  is no result at all. `reference.py` imports `lane_reference` and
  `reference_intake`, which pull in MK, EC and config transitively.

## Contract

`inventory.take_inventory(environment_id, *, machine_config) -> Inventory`, or
`InventoryRefused` (`code`, `detail`) or `InventoryFailure`.

- **`machine_config`** is the machine file whose `roots` object binds
  environment ids to roots (`observer.local.json`: `production`, `lane_1`,
  `lane_2`). Only `roots` is read.
- **Own instance only.** The id must be bound, and its root must resolve to the
  root of the running code (`state_root.release_manifest_path().parent`).
  - A release is bound through its `current` pointer.
  - A development tree is bound by its own spelling, never through a link.
- **Expected stores** come only from `db_registry.DEFAULT_DB_REGISTRY` (role,
  owner, path, declaration) and `state_root` (state root, generation). There is
  no second list of roles or paths.
- **`Inventory.to_dict()`** gives the JSON form: paths as strings, enums as
  values.

### Target binding (`TargetBinding`)

Fields: `environment_id`, `kind` (`production` | `development`), `source_root`,
`source`, `state_root`, `active_store_root` (the own generation directory, or the
state root), `release_id`, `generation_id`, `productive_marker`.

`source` is a `SourceIdentity`:
- **Release:** the manifest's commit, tag, source, tree and lock digests;
  `content_digest` = `tree_digest`.
- **Development tree:** `commit` = HEAD and `dirty`. `content_digest` is the
  sha256 over HEAD, the binary diff of the tree against HEAD, and every
  untracked, non-ignored file's sha256. A database-suffixed untracked file is
  bound by its `lstat` metadata instead, so no database byte is read.
- Git runs read-only (`--no-optional-locks`). It is asked only after it is shown
  to read the tree's own repository; an inherited `GIT_DIR` or `GIT_WORK_TREE`
  is refused.

### Subjects (`Subject`)

- **Fields:** `role`, `owner` (`DbSpec.schema_owner`), `engine` (`sqlite` for a
  declared store; none for an undeclared candidate, which is never opened),
  `canonical_path`, `classification`, `physical`, `declaration`,
  `applicability`, `aliases` and `detail`.
- **`physical`** (`PhysicalIdentity`): volume, file id, size, mtime_ns and link
  count from `os.lstat`.
- **`declaration`** (`DeclarationIdentity`): the DbSpec fields, the code-relative
  paths, `expected_version` (a migrations-directory listing) and a sha256
  digest of them.
- **`applicability`:** `boot_gated` (`DbSpec.boot_gate`) or `on_demand`.

| Classification | Meaning |
|---|---|
| `expected_present` | the declared file is there, a regular file |
| `expected_missing` | the declared file or its role directory is absent |
| `unknown` | not inspectable, a reparse point, not a regular file, or the registry entry does not resolve |
| `undeclared` | an entry with a database suffix that no DbSpec declares |

### Discovery

- **Scope:** bounded and non-recursive, one level each:
  - the own state root;
  - with an active generation, `generations/` and the own generation;
  - each live role directory (the parent of each declared path).
- **Candidates** are entries ending in `.db`, `.sqlite` or `.sqlite3`.
- **Exclusions** (`Exclusion`) follow owner declarations and are listed with
  their reason:

  | Reason | What it covers |
  |---|---|
  | `base_store_adjunct` | `store_generation.is_base_store`: SQLite sidecars, `snapshots`, registry `backups`, access `pending_payloads`, recovery markers |
  | `generation_record` | `generation.json` |
  | `inactive_generation` | another generation, or `generations/` when the code has none |
  | `inactive_base_store` | a base role directory while a generation is active |
  | `subdirectory_not_scanned` | any other directory |
  | `not_a_database` | any other file |

- **Deviations** (`Deviation`):

  | Code | Meaning |
  |---|---|
  | `undeclared_database` | a candidate no DbSpec declares |
  | `reparse_point` | a reparse point, never followed |
  | `unreadable` | an entry that cannot be inspected |
  | `unexpected_type` | a directory where a file belongs, or the reverse |
  | `alias` | two candidates with one volume and file id; counted as one subject, the other path in `aliases` |
  | `role_conflict` | one physical file carrying two declared roles |
  | `identity_conflict` | one file id with differing size or mtime |
  | `generation_store_missing` | the own generation has a valid COMPLETE record but lacks this store file; the subject is `expected_missing` |

- **`coverage`** states what was listed and the limits (below), including every
  directory not entered.

### Refusals (`InventoryRefused.code`)

Every refusal comes before any directory of the state root is listed.

| Code | When |
|---|---|
| `MACHINE_CONFIG` | `roots` is unreadable or malformed |
| `UNKNOWN_ENVIRONMENT` | the id is not bound |
| `FOREIGN_ROOT` | the bound root is not this code's root, or does not resolve |
| `ALIAS` | a development root bound through a link, or a state root reached through a reparse point |
| `REPARSE_ESCAPE` | a directory the discovery would list is a reparse point |
| `RELEASE_MANIFEST` | a damaged `release.json` |
| `NOT_ACTIVE_RELEASE` | a release that is not `production_identity` |
| `NOT_A_CHECKOUT` | no release and no `.git` |
| `STATE_ROOT_UNBOUND` | the state root does not resolve |
| `FOREIGN_STATE_ROOT` | the process resolves another state root than the own bundle; a development state root outside its tree; a marker that belongs to another root |
| `PRODUCTIVE_STATE` | a development state root under a productive marker |
| `PRODUCTIVE_MARKER_INVALID` | an invalid marker on the production state root |
| `GENERATION_FROZEN` | the own generation has a freeze record |
| `GENERATION_INCOMPLETE` | the own generation's record is not a valid COMPLETE one (`store_generation.complete_record_problem`): BUILDING, damaged, another id or commit |
| `DECLARED_PATH_FOREIGN` | a declared path that is not `<role dir>/<file>` of the active store area |
| `SOURCE_UNIDENTIFIED` | git fails, or reads another repository |
| `BINDING_CHANGED` | `verify_binding` only: every check passes but binds another target, or the inventory was not issued |

A store file missing from a generation whose record is valid and COMPLETE is not
a refusal. It is reported per store: `expected_missing` plus
`generation_store_missing`. Admission (`validity_problem`) still refuses that
whole generation; the inventory observes and opens nothing.

### Binding recheck (`verify_binding`)

`inventory.verify_binding(inventory) -> None` re-applies `take_inventory`'s
binding checks to an issued inventory. It runs the same code (`_checked`), on the
machine file the inventory was bound from:
- own root, active release, state root, productive marker;
- store generation, freeze record, COMPLETE record;
- every declared store path.

It raises the refusal of the check that now fails. When all checks pass but bind
otherwise (another release or generation, another declared path, another release
manifest identity), it raises `BINDING_CHANGED`. It lists no state directory and
reads no database.

A development tree's content digest is not recomputed: that is the code's
identity, not the binding. The acquisition calls `verify_binding` before the
open and after the close; the publication step is meant to call it too. The
general operating admission (`admit_state_path`) is not consulted (PM decision
2026-11-29).

## Acquisition (`acquisition.py`)

`acquire(inventory, role, reader, *, bounds=BOUNDS, cancel=None, tables=None) -> Acquisition`,
or `AcquisitionFailed` (`code: FailureCode`, `detail`, `duration_s`).

**Target.** Only the `expected_present` subject for `role` of an inventory that
`take_inventory` issued in this process (checked by identity, so an equal copy
does not pass). There is no path argument.

**Binding and identity**, both before the open and after the close:
- `verify_binding` (above); a refusal is `binding_changed`;
- the subject's volume serial and file index: before the open against the
  inventory, after the close against the pre-open check. A mismatch, or a file
  that is no longer a regular file, is `identity_changed`.

Either way the facts are discarded. A freeze, a switched release or a moved
declaration with an unchanged file is caught by the binding recheck, not by the
file identity.

**Open and read.**
- The URI `file:...?mode=ro` with `PRAGMA query_only=ON`.
- Hardening on top of those two:
  - An authorizer admits only SELECT, table reads, functions, recursive CTEs
    and exactly these pragmas, each one used by a reader of this package:
    - with no argument (`READ_PRAGMAS`): `application_id`, `encoding`,
      `freelist_count`, `journal_mode`, `page_count`, `page_size`,
      `schema_version`, `user_version`;
    - with one schema-object argument (`SCHEMA_PRAGMAS`, the table-valued
      `pragma_<name>(?)` reads): `foreign_key_list`, `index_list`,
      `index_xinfo`, `table_xinfo`.

    Any other pragma, and every write form (`name=value`), is refused.
  - `tables`, when given, are the only tables (and `pragma_*` functions) whose
    columns may be read; `columns` maps a table to the only columns of it that
    may be read (any other column, `*` included, is refused).
  - The attached-database limit is 0.
  - Why: measured on SQLite 3.53.1, `ATTACH` under `mode=ro` + `query_only`
    still creates an empty file, and `PRAGMA query_only=OFF` is accepted.
- **Transaction control stays with `acquire`.** It issues `BEGIN` and `ROLLBACK`
  itself. While the reader runs, the authorizer refuses every transaction
  statement and savepoint (`COMMIT`, `END`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`);
  SQLite itself refuses a nested `BEGIN`. After the reader, the connection must
  still be inside that transaction, else `transaction_lost`.
- **The reader gets a `ReadConnection`,** not the `sqlite3.Connection`. It has
  `execute` only, and its `ReadCursor` has `fetchone`, `fetchmany`, `fetchall`
  and iteration. There is no commit, rollback, close, script, authorizer or
  progress-handler call.
- One deferred `BEGIN`, the reader, `ROLLBACK`, close: one bounded read
  transaction per physical database, no hold, no retry.

**What the seam never does:**
- `connect_read`;
- `immutable` or `nolock`;
- a journal-mode change or an explicit checkpoint;
- a copy of main or WAL, or a backup to scratch;
- creating a missing file;
- a writable fallback;
- touching a sidecar by hand.

**What SQLite does on its own:** it creates or updates `-shm`. Measured: on a
WAL database whose `-wal` is absent, it also leaves an empty `-wal`. Persistence
already treats both as sidecars of a store at rest (`store_generation`, build
integrity).

**`Acquisition`:** `role`, `path`, `identity` (`PhysicalIdentity` before the
open), `result`, `fetched_rows` and `fetched_bytes` (everything the reader
fetched), `result_bytes` (the result as canonical JSON), `duration_s` (open
through close), `bounds`.

**`snapshot_probe` result:** `journal_mode`, `page_size`, `page_count`,
`freelist_count`, `schema_version`, `user_version`, `application_id`,
`schema_objects` (the `sqlite_schema` count), and `snapshot_stable`
(`schema_version` and `page_count` read alike before and after the schema count).

**Bounds** (`Bounds`, provisional until PL accepts limits in B1-2c). A caller
may only tighten them.

| Constant | Value | Enforced by |
|---|---|---|
| `BUSY_WAIT_S` | 0.25 s | SQLite's busy timeout; measured wait about 0.45 s at 0.1 s, because of SQLite's sleep granularity |
| `QUERY_DEADLINE_S` | 2.0 s | progress handler, from BEGIN |
| `TOTAL_DEADLINE_S` | 3.0 s | progress handler from the open, plus a check after the close |
| `MAX_RESULT_ROWS` | 1000 | the cursors: every fetched row of every statement counts, and the fetch stops past the bound |
| `MAX_RESULT_BYTES` | 65536 | the cursors, over the fetched cell payload (text as UTF-8, blob as is, a number 8, NULL 0); then once more over the result as canonical JSON |
| `PROGRESS_STEPS` | 1000 | VM steps between two deadline/cancellation checks |

The bound binds the extraction, not the shape of the result: a reader that nests
its rows, or catches the cursor's exception and goes on, still fails with
`result_too_large`.

Measured need (synthetic stores built from the current chains, holding the
current baselines; the whole store acquisition, schema and reference):

| Role | Rows fetched | Bytes fetched | Result bytes | Read time |
|---|---|---|---|---|
| `registry` (v13, 6 profiles) | 152 | 13725 | 13709 | 13 ms |
| `governance` (v7, 5 clients) | 74 | 5905 | 6190 | 1 ms |
| `access` (v6) | 154 | 10246 | 10311 | 2 ms |
| `assessment` (v7) | 223 | 17463 | 17605 | 2 ms |

One registry profile costs about 690 projected bytes: the byte bound holds about
75 more profiles, the row bound about 850.

**Cancellation.** A `threading.Event`:
- set before the open, there is no open at all;
- set during the read, the next progress check interrupts the statement.

A busy wait is not interrupted; it ends within `BUSY_WAIT_S`.

| `FailureCode` | When |
|---|---|
| `not_acquirable` | not an issued inventory, no single subject for the role, or not `expected_present` |
| `binding_changed` | `verify_binding` refuses, before the open or after the close |
| `missing` | the file is absent; SQLite's `mode=ro` does not create it |
| `unreadable` | cannot be opened (held exclusively, `-shm` unusable) or is not a database |
| `busy` | a lock outlasts the busy wait |
| `deadline_exceeded` | the query or total deadline passed |
| `cancelled` | the event was set |
| `identity_changed` | see Binding and identity |
| `statement_refused` | a write, a transaction statement, a table outside `tables`, a column outside `columns`, or any statement the authorizer does not admit |
| `transaction_lost` | the reader returned outside the seam's own transaction |
| `result_too_large` | the extraction or the result passed a bound |
| `reader_failed` | the reader raised, or its SQL failed (including `VACUUM` and a nested `BEGIN`, which SQLite refuses inside the transaction) |

Every failure releases the handle and carries no facts, so none can read as
conformity. There is no "coordination denied" code: no coordination with the
owning services is established.

## Store conformity (`conformity.py`)

`check_store(inventory, role, *, bounds=BOUNDS, cancel=None) -> StoreConformity`.
`check_stores(inventory, ...)` gives one per declared subject, in inventory
order.

**Expected.**
- The role's own chain (`DbSpec.migrations_dir`), applied by `MigrationRunner`
  to a scratch database, then stamped by `identity.stamp_identity` with the
  declared role and owner: what a provisioned store is.
- The scratch database is in a fresh `tempfile.mkdtemp` directory. That
  directory is refused if it lies under a productive marker, the state root or
  the source tree, and it is removed afterwards. Nothing is written to the source
  tree or under a state root.
- Seeds are not applied: they carry rows, not structure.
- Cached per process by (role, declaration digest, chain digest, version). The
  chain digest covers every migration file's name and bytes, so an edited
  migration is a new key.

**Observed.** One acquisition per store, with `tables` = `SCHEMA_TABLES`
(`sqlite_master`, `_schema_version`, `_sys_metadata` and the four `pragma_*`
functions), plus for registry and governance the reference table restricted to
its projected columns. It reads:
- the stamp (`identity.read_stamp`);
- the applied versions (`_schema_version.version`);
- `encoding`, `user_version`, `application_id`;
- the structure via `store_compare.schema_objects`:
  - every table with its columns (type, NOT NULL, default, primary-key
    position, hidden), its foreign keys and its stored SQL (CHECK, UNIQUE,
    COLLATE, options);
  - every index with its flags and key columns;
  - every view and trigger with its stored SQL;
  - `_schema_version` and `_sys_metadata` included.

- for registry and governance, the reference projection (below).

No other operational row or column is read: the seam refuses it.

**Comparison** runs after the acquisition, outside its transaction:
- `store_compare`'s object facts; `object_alteration` names the aspects of a
  changed object;
- `sqlite_sequence` is skipped, as in `store_compare`;
- the stamp with `identity`'s states: `ok`, `unstamped`, `divergent`.

The reference version:
- A store behind its declaration is compared with the chain at its own version,
  so a clean old store shows only the version.
- A store ahead, or without versions, is compared with the declared head.

Every persistence call on the store's read takes a connection; none reopens a
path.

**`StoreConformity`:** `role`, `path`, `conformity`, `declared_version`,
`observed_version`, `version` (`equal` | `behind` | `ahead` | `unversioned`),
`compared_to_version`, `identity`, `differences`, `truncated` (differences
beyond `MAX_DIFFERENCES` = 64, not listed), `unknown` (`UnknownReason`),
`detail`, `reference` (`ReferenceConformity`, below), `extraction_truncated`
(a bound stopped the extraction: the store is then UNKNOWN, schema and
reference alike, never a partial verdict), and the acquisition's
`fetched_rows`, `fetched_bytes`, `result_bytes` and `duration_s`.

**`Difference`:** `kind`, `name`, `change` (`missing` | `extra` | `changed`),
`aspects`.
- `kind` is `table`, `index`, `view`, `trigger`, `property`, `versions` or
  `identity`.
- `aspects` holds:
  - the `store_compare` aspects (`sql`, `columns`, `foreign_keys`, `flags`,
    `key_columns`), plus `column:<name>` per changed column;
  - `missing:<v>`, `extra:<v>` or `duplicate` for versions;
  - the identity state.

| `conformity` | When |
|---|---|
| `conforming` | version `equal`, identity `ok`, no difference |
| `nonconforming` | anything observed differs, same-version drift included |
| `unknown` | the answer could not be established (`unknown` says why) |

| `UnknownReason` | When |
|---|---|
| `not_acquirable` | not an `expected_present` subject of an issued inventory |
| `declaration_invalid` | the declaration has a problem, or the chain cannot be listed or read |
| `declaration_changed` | the registry declares otherwise than at the inventory |
| `expected_unbuildable` | the chain does not build to the version, or the scratch location is not admissible |
| `acquisition_failed` | the acquisition failed; `detail` starts with its `FailureCode` |
| `observation_invalid` | `_schema_version` holds a version that is not an integer |

## Reference conformity (`reference.py`)

The owners' projection (approved concept B1-D3); this package keeps no list of
tables, keys, columns or IDs.

**Source.** `lane_reference.REGISTRY_SOURCE` (`runtime_instances` by
`runtime_profile_id`) and `GOVERNANCE_SOURCE` (`clients` by `client_id`).
Access and assessment declare none: `not_declared`, no artifact.

**Artifact.** The source's baseline in the own bound tree, the inventory's
`source_root`:
- it must resolve inside that tree (`artifact_not_own` otherwise);
- `reference_intake.load_portable_baseline` validates it against the tree's
  migrations and classification manifest, with portable values only;
- `artifact_sha256` names the bytes compared.

**Projection.** The classification manifest's `seedable-public` columns of the
one durable-curated table. Everything else is never selected, and the seam's
`tables` and `columns` refuse it:
- registry local placement (`seedable-local`), runtime status and timestamps,
  and `runtime_desired_state`;
- governance grants, limits, audit, `workspace_root` and `client_bindings`.

The reader first checks the columns against the schema read in the same
transaction (SQLite reads an unknown double-quoted column as a string literal).
A missing one is `store_lacks_projection`.

**Comparison**, outside the transaction, with `reference_intake.differing_fields`
(`typed_equal`). It reports missing keys (in the artifact, not the store), extra
keys and changed field names per key: identifiers and field names only, never a
value.

**Policy.** Seedable-public defines the projection, not a duty to be equal.

| Owner declaration found | Effect |
|---|---|
| MK C2 `consistency_checks.RequiredRowCheck`: every `authz_manifest.json` role with `required: true` exists as a client with `authz_manifest.role_columns(role)` (via `lane_reference.authz_role_columns`) | **binding**: those clients (`binding_keys`) and those columns (`binding_fields`) against the own baseline give `conforms` or `drift` (PL ruling 2026-11-29); when the baseline itself disagrees with the authz manifest there, `evidence_disagrees` |
| EC registry FACT_SHEET: a curated write never refreshes the git baseline; it lags until an operator exports it | registry: nothing binding |
| persistence lane provisioning: a COMPLETE lane "is not compared with the reference's rows" | no steady-state duty to equal the reference |
| persistence release admission: live drift outside the IDs a release writes "is never looked at" | the same |
| MK C3 `ReconstructionDriftCheck` | compares with the reconstruction oracle, not the artifact: not used |

Every difference outside the binding subset is informational.

**`ReferenceConformity`:**
- `role`, `status`, `declarations` (the binding ones);
- `table`, `key`, `artifact` (relative to the own tree), `artifact_sha256`;
- `binding_keys`, `binding_fields`;
- `binding_differences` (`<key>: missing` or `<key>.<field>`);
- `missing_keys`, `extra_keys`;
- `changed` (`ChangedKey(key, fields, binding)`);
- `truncated` (keys beyond `MAX_KEYS` = 64 per list);
- `unknown` (`ReferenceUnknown`), `detail`.

| `status` | When |
|---|---|
| `conforms` | the binding subset is equal (other differences may be listed, informational) |
| `drift` | a binding key is missing, or a binding field of it differs |
| `not_declared` | no owner declaration requires equality: differences informational only |
| `unknown` | required evidence missing or invalid, or the store not (completely) read |

| `ReferenceUnknown` | When |
|---|---|
| `not_observed` | the store acquisition did not happen or failed (a bound exceeded included) |
| `artifact_invalid` | the baseline is missing, unreadable or invalid against its own tree |
| `artifact_not_own` | the baseline resolves outside the own bound tree |
| `table_not_curated` | the table is not durable-curated with a public key in the own manifest |
| `authz_manifest_invalid` | governance: the own authz manifest does not load |
| `evidence_disagrees` | governance: the baseline disagrees with the authz manifest on the binding subset |
| `store_lacks_projection` | the store's table lacks a projected column |

## Limits

- **The inventory reads metadata only.** No `sqlite3` connection, no read of
  database content, nothing written. A present file is not proved to be a
  database, and an undeclared candidate's engine is not asserted.
- **The acquisition and the conformity have been proven only on synthetic
  databases.** No real store has been opened, until PL accepts numeric limits.
- **The reader is in-package code.** The `ReadConnection` withholds the
  connection API, but it is not a sandbox: Python code that reaches its private
  attribute can remove the authorizer. The protections hold against a reader's
  SQL. The transaction post-check still catches a reader that ends the
  transaction that way.
- **The binding recheck sees the state root as this process resolved it.**
  `state_root.resolve_state_root` is memoized per process (persistence
  contract: the state root does not move while a process runs). A changed
  config under a running process is not seen.
- **Public persistence names only.** `store_compare.schema_objects`,
  `object_alteration`, `DATABASE_PROPERTIES` and `SEQUENCE_TABLE`;
  `identity.read_stamp`; `reference_intake.load_portable_baseline` and
  `differing_fields`; `lane_reference.authz_role_columns`; `connect_read` from
  the package. These are aliases of the objects persistence uses itself.
- **Non-recursive.** Subdirectories are named, never entered. Databases inside
  them (for example a scratch directory under a role) are outside coverage.
  Directories of the state root that hold no declared store are not entered.
- **Reparse points** are reported, never followed.
- **Not interpreted.** Integrity and backup evidence are not interpreted yet
  (later slices).
- **Tracked `*.db` files.** A development identity follows git's view of the
  tree. A tracked `*.db` file would be read by `git diff`; the repository tracks
  none.
- **No gate selects these tests in a bounded plan.** No DevInfra Family owns
  this package yet, so they run in GLOBAL plans only (Full pytest).
