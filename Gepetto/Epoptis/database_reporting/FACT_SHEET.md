# Epoptis Database Reporting — FACT SHEET

The Database Guard of Epoptis (BL-194 AP B1). This package names what the guard
observes. Reading identity, integrity and backup evidence comes in later slices.
AP B1-1 delivers the inventory: for the own instance, the target binding and one
subject per managed SQLite store, from file-system metadata only. No database is
opened.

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
| `GENERATION_INCOMPLETE` | the own generation is not valid and COMPLETE (`store_generation.validity_problem`) |
| `DECLARED_PATH_FOREIGN` | a declared path that is not `<role dir>/<file>` of the active store area |
| `SOURCE_UNIDENTIFIED` | git fails, or reads another repository |

A missing store in a generation therefore surfaces as `GENERATION_INCOMPLETE`:
the active release could not open any store of an incomplete generation
(`admit_state_path`).

## Limits

- **Metadata only.** No `sqlite3` connection, no read of database content,
  nothing written. A present file is not proved to be a database, and an
  undeclared candidate's engine is not asserted.
- **Non-recursive.** Subdirectories are named, never entered. Databases inside
  them (for example a scratch directory under a role) are outside coverage.
  Directories of the state root that hold no declared store are not entered.
- **Reparse points** are reported, never followed.
- **Not interpreted.** Integrity, schema state and backup evidence are not
  interpreted yet (later B1 slices).
- **Tracked `*.db` files.** A development identity follows git's view of the
  tree. A tracked `*.db` file would be read by `git diff`; the repository tracks
  none.
- **No gate selects these tests in a bounded plan.** No DevInfra Family owns
  this package yet, so they run in GLOBAL plans only (Full pytest).
