# Epoptis Database Reporting — FACT SHEET

The Database Guard of Epoptis (BL-194 AP B1). This package names what the guard
observes. Reading identity, integrity and backup evidence comes in later slices.
- **AP B1-1, the inventory** (`inventory.py`): for the own instance, the
  target binding and one subject per managed SQLite store, from file-system
  metadata only. It opens no database.
- **AP B1-2, the acquisition seam** (`acquisition.py`): opens one inventoried
  store strictly read-only and hands a reader the connection inside one bounded
  read transaction. Its only reader so far is `snapshot_probe`, which reads
  committed metadata and no operational rows.

## Import rule (PL ruling 2026-11-29)

- `database_reporting` may import the standard library, itself and
  `Gepetto.persistence`, nothing else.
- The BL-162 rule "Epoptis imports neither persistence nor config" stays binding
  for `dependency_reporting`.
- `tests/test_inventory.py::TestImportFence` holds both rules. It is needed
  because `tools/check_import_boundaries.py` does not scan `Gepetto/Epoptis`.
- Persistence is imported inside `take_inventory`, not at module scope. A seam
  that cannot be imported raises `InventoryFailure`, never an empty or
  conforming inventory.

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

A store file missing from a generation whose record is valid and COMPLETE is not
a refusal. It is reported per store: `expected_missing` plus
`generation_store_missing`. Admission (`validity_problem`) still refuses that
whole generation; the inventory observes and opens nothing.

## Acquisition (`acquisition.py`)

`acquire(inventory, role, reader, *, bounds=BOUNDS, cancel=None) -> Acquisition`,
or `AcquisitionFailed` (`code: FailureCode`, `detail`, `duration_s`).

**Target.** Only the `expected_present` subject for `role` of an inventory that
`take_inventory` issued in this process (checked by identity, so an equal copy
does not pass). There is no path argument.

**Identity.** The subject's volume serial and file index are checked:
- before the open, against the inventory;
- after the close, against the pre-open check.

A mismatch, or a file that is no longer a regular file, is `identity_changed`,
and the facts are discarded.

**Open and read.**
- The URI `file:...?mode=ro` with `PRAGMA query_only=ON`.
- Hardening on top of those two:
  - An authorizer admits only SELECT, table reads, functions, recursive CTEs,
    BEGIN/ROLLBACK, and the no-argument form of `READ_PRAGMAS`.
  - The attached-database limit is 0.
  - Why: measured on SQLite 3.53.1, `ATTACH` under `mode=ro` + `query_only`
    still creates an empty file, and `PRAGMA query_only=OFF` is accepted.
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
open), `result`, `result_rows`, `result_bytes`, `duration_s` (open through
close), `bounds`.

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
| `MAX_RESULT_ROWS` | 1000 | after the reader returns |
| `MAX_RESULT_BYTES` | 65536 | canonical JSON of the result, after the reader returns |
| `PROGRESS_STEPS` | 1000 | VM steps between two deadline/cancellation checks |

**Cancellation.** A `threading.Event`:
- set before the open, there is no open at all;
- set during the read, the next progress check interrupts the statement.

A busy wait is not interrupted; it ends within `BUSY_WAIT_S`.

| `FailureCode` | When |
|---|---|
| `not_acquirable` | not an issued inventory, no single subject for the role, or not `expected_present` |
| `missing` | the file is absent; SQLite's `mode=ro` does not create it |
| `unreadable` | cannot be opened (held exclusively, `-shm` unusable) or is not a database |
| `busy` | a lock outlasts the busy wait |
| `deadline_exceeded` | the query or total deadline passed |
| `cancelled` | the event was set |
| `identity_changed` | see Identity |
| `statement_refused` | a write or any statement the authorizer does not admit |
| `result_too_large` | rows or bytes over the bound |
| `reader_failed` | the reader raised, or its SQL failed (including `VACUUM`, which SQLite refuses inside the transaction) |

Every failure releases the handle and carries no facts, so none can read as
conformity. There is no "coordination denied" code: no coordination with the
owning services is established.

## Limits

- **The inventory reads metadata only.** No `sqlite3` connection, no read of
  database content, nothing written. A present file is not proved to be a
  database, and an undeclared candidate's engine is not asserted.
- **The acquisition has been proven only on synthetic databases.** No real
  store has been opened, until PL accepts numeric limits.
- **The reader is in-package code.** It receives the connection itself, so the
  protections hold against its SQL, not against a reader that removes the
  authorizer or the limit.
- **Non-recursive.** Subdirectories are named, never entered. Databases inside
  them (for example a scratch directory under a role) are outside coverage.
  Directories of the state root that hold no declared store are not entered.
- **Reparse points** are reported, never followed.
- **Not interpreted.** Integrity, schema state and backup evidence are not
  interpreted yet (B1-2b readers, later slices).
- **Tracked `*.db` files.** A development identity follows git's view of the
  tree. A tracked `*.db` file would be read by `git diff`; the repository tracks
  none.
- **No gate selects these tests in a bounded plan.** No DevInfra Family owns
  this package yet, so they run in GLOBAL plans only (Full pytest).
