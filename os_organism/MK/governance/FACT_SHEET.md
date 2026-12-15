# MK Governance — Fact Sheet

**Component:** `os_organism.MK.governance`
**Purpose:** Own runtime client policy in `governance.db` and validate roster writes. M² decides calls (`M2/policy/FACT_SHEET.md`), EC declares capabilities, contains and executes them.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ee633067950865b57c8111fd6d13d437620db3d2`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

S1 `/ops/clients` and CLI use `GovernanceTooling`. Readers use `MKStore` (S1, M² caller gate and policy, EC Router/Registry, persistence, E3 assessment/comms harness).

## Client roster

The topology is **dynamic**: a client is valid when its id passes `identity.validate_client_id_format`
(`^(internal|external)_[a-z0-9_]+$`, prefix pinned to `client_kind` by a row CHECK) **and** its row
exists. There is no fixed slot whitelist.

| Source | Holds |
|---|---|
| Seed `seeds/001_all_slots.sql` | **only `internal_0`**: display name `Gepetto_UI` (persisted value), internal, `visible_in_ui=0`, `governance_authorized=1`, `registry_authorized=1`, `worker_authorized=0`, limits 0/0, grants = the R3 default plus an `observer_control` entry, `status='active'`. That `observer_control` entry is inert: the cluster is a system permission (below) and no provisioning step revokes, rewrites or converges it. No `workspace_root`, no bindings (machine-specific) |
| `client_topology.local.json` (machine-local, gitignored) | the rest of the roster: clients, bindings, `workspace_root`, display name, description, visibility. Applied by `apply-topology` |
| `authz_manifest.json` (tracked) | provisioning intent: authz flags and grants of three roles — `internal_0` (required; governance + registry), `internal_2` (worker), `external_2` (grants only); each role's grants = the R3 default. It names no system cluster: `apply_authz_manifest`, the topology plan and `apply-topology --check` refuse a role grant of one (`SystemClusterRefused`) before any write; `load_manifest` still accepts it (it also reads other trees' manifests) |
| `system_permissions.py` (tracked) | system permissions, immutable policy: `observer_control` held by `internal_0`, `configure_schedule` and `request_scan` `auto`, channel `http`; `is_system_cluster(cluster)`. Ordinary grant paths refuse a system cluster and write nothing: `set_grant` / `revoke_grant` raise `SystemClusterRefused` (HTTP `/ops/clients` grants: 400 `invalid_grant` / 409 `grant_revoke_refused`), `validate_new_client` / `create_new_client` report a `grants.<cluster>` finding (`ClientCreationRefused`). M² decides a system cluster from this declaration only (via `MKStore.code_declared_system_permissions()`) |

**R3 default grants** (`models.DEFAULT_GRANTS`): `{"file_access":{"read":"session","write":"confirmation"}}`.

Only `internal_0` may hold Governance. `identity.governance_holder`, `protected_authority` and `permitted_binding` govern assignment and admission. The setter refuses stripping its governance or registry flag. Manifest application warns and skips protected strips. Creation, manifest and topology reject other Governance holders. Worker and Registry assignments remain independently configurable for other clients.

| Operation | Guard |
|---|---|
| Bootstrap admin `internal_0` | Refuse `clear_slot`, `set_visible`, complete creation and deactivation (`BOOTSTRAP_PROTECTED`). Accept only loopback IP addresses and wholly loopback networks. Preserve every existing active loopback binding. Ordinary grants remain revocable. |
| `deactivate_client` | Soft deletion only (`status='inactive'`). Check lifecycle explicitly when reading by ID. |
| `create_client` | Insert row and bindings atomically. `identity.check_atomic_create_invariant` requires matching prefix and kind, at least one active binding and no wrong-kind active binding. Validate values with `is_valid_binding_value`. |
| Binding values | Internal → `ip_allowlist` (IP or strict CIDR). External → `process_anchor` (nonempty printable non-space ASCII, see `ANCHOR_RUNBOOK.md`). |
| `replace_active_client_bindings` | Existing client only. Validate values, reject empty set for active clients. Replace all rows atomically as active, identical set → no-op. Resolver enforces kind pairing here so rebuild can preserve mixed legacy bindings. |

## Client schema

`Client` dataclass (`models.py`), frozen, mirrors the `clients` row:

| Column | Type | Notes |
|---|---|---|
| `client_id` | str | PRIMARY KEY |
| `display_name` | str \| None | NULL = reserved (unoccupied) slot |
| `client_type` | str | `external` \| `internal` |
| `client_kind` | str | `internal` \| `external`; must match the id prefix (CHECK) |
| `visible_in_ui` | bool | UI projection filter |
| `max_lines`, `max_bytes` | int \| None | output limits |
| `grants` | `Mapping[str, Mapping[str, str]]` | read-only view of `clients.grants` JSON `{cluster: {kind: mode}}`, mode ∈ `GrantMode` (`auto`/`session`/`confirmation`); `{}` = no stored grants; unreadable → `{}` + one `mk_grants_unreadable` warning |
| `worker_authorized`, `governance_authorized`, `registry_authorized` | bool | authz flags |
| `status` | str | `active` \| `inactive` |
| `description` | str \| None | free text |
| `workspace_root` | str \| None | per-client filesystem boundary; NULL = no access (M² denies `no_workspace_assigned`), never "unrestricted" |

Housekeeping columns `created_at`, `updated_at`, `updated_by` exist but are not mirrored (runtime updates via `GovernanceTooling`). Bindings live in `client_bindings` (`ClientBinding`; kinds
`ip_allowlist`, `process_anchor` — `identity.BindingKind`; the process-anchor procedure:
`ANCHOR_RUNBOOK.md`).

## Store access

`store.MKStore(db_path)` returns uncached immutable snapshots. `get_client` returns None for absent IDs without format or status filtering. `list_clients(*, visible_only=False, status=None)` returns rows in ascending `client_id` order. Omit `status` for both lifecycle states or pass `"active"` or `"inactive"`. Combine with `visible_only=True` to require `visible_in_ui=1` as well. Use `list_bindings` for bindings. `code_declared_system_permissions()` needs no DB read. Missing dev DB → `FileNotFoundError` with migration/seed advice.

### Validated writes

`tooling.GovernanceTooling(db_path)` owns runtime mutations. Pass keyword `actor` on every call. See `tooling.py` for signatures.
- Blank actor → `ValueError`. Client updates record `updated_at` and `updated_by` atomically.
- `set_display_name`, `set_description`, `set_workspace_root` accept `None` to clear. Reject blank strings.
- `set_grant` / `revoke_grant`: `cluster`, `kind` are opaque non-empty, unpadded strings; `mode` must
  be a `GrantMode` value. Drop clusters with no kinds. Absent revoke → `False`, no write.
- `create_client` and `clear_slot` explicitly set default grants. SQL column default is `{}`.
- `set_limits` needs at least one non-None kwarg; negative values → `ValueError`.
- `set_authz_flag`: one of `worker_authorized`, `governance_authorized`, `registry_authorized`.
- `clear_slot` resets occupant data (display name, grants to R3 default, limits 0/0, description,
  `workspace_root` to NULL — a re-populated slot never inherits the previous root) and keeps
  structural columns (`client_type`, `visible_in_ui`, authz flags).

### Schema admission

`store.open_governance` guards MKStore, tooling and CLI `inspect-schema` on every open. Use persistence `state_root.admit_state_path`. Normal productive access requires active code and the admitted generation. Only a rechecked `generation_build.BuildContext` admits non-active release code inside its authorized BUILDING target. Identity follows executing code (`state_root.release_identity()`). See `os_organism/persistence/FACT_SHEET.md`, *Store generations*, *Release build* and *Qualified recovery*.

- Refused root → `NOT_PRODUCTION_ROOT` or generation refusal. Missing productive store → `STORE_MISSING`, never silently create. Follow qualified recovery (`python -m os_organism.persistence recover --db governance`).
- Require the highest governance migration on open. Older, newer or unversioned → `SCHEMA_VERSION_MISMATCH`
  (`GovernanceSchemaMismatch`);
- every write, single UPDATEs included, runs under `BEGIN IMMEDIATE` and re-checks the schema inside
  it, so no migration lands between check and write.

`store.GOVERNANCE_REFUSALS` = (`MarkedStateError`, `GovernanceSchemaMismatch`) — the refusals callers
must propagate, not swallow (M² answers them 503).

### One complete client, and client verdicts

Used by the release reference intake (`persistence.reference_intake.add_governance_client`). `role`
is the client's authz-manifest role (`roles[<client_id>]`: `required`, `worker`, `governance`,
`registry`, `grants`).

| Function | Behaviour |
|---|---|
| `validate_new_client(client, role) -> ClientVerdict` | pure; `CREATE_VALID` iff no finding, else `CREATE_INVALID` with every `ClientFinding(field, reason)`. Reuses: `is_valid_binding_value` per binding (`bindings[<i>].binding_value`), `check_atomic_create_invariant`, the setters' text rule for `display_name`/`description`/`workspace_root`, bool flags, `authz_manifest.validate_role`, each flag against `authz_manifest.role_columns(role)`. `internal_0` → `BOOTSTRAP_PROTECTED` |
| `GovernanceTooling.create_new_client(client, role, *, actor)` | `NewClient(client_id, client_kind, bindings, display_name, description, workspace_root, visible_in_ui=True, worker_authorized, governance_authorized, registry_authorized)`. Refuses `ClientCreationRefused` (a `TopologyError` with `.verdict`) unless `CREATE_VALID`. One `BEGIN IMMEDIATE`: schema check, id absent (else `client_id: already exists`), verdict again, one `clients` row (`client_type` = kind, `status='active'`, grants = R3 default overlaid with the role's grants) and every binding, binding count read back. Any failure rolls back everything. Snapshot hook fires after `COMMIT` |
| `judge_client(store, client_id, role) -> ClientVerdict` | reads one client (current schema only). `COMPATIBLE` iff no finding, else `INCOMPATIBLE`: unknown client; id format / prefix ≠ kind; unknown kind or status; an invalid binding value (named by index, never by value); an active client failing the atomic-create invariant; authz flags ≠ `role_columns(role)`; malformed role; unparseable grants; a blank text field; a visible `internal_0`. Grant content is runtime state, never compared with the role |
| `consistency_checks.client_findings(client_id, ctx, checks=None) -> list[GateFault]` | runs C2, C3, C4 on `ctx`, keeps faults whose `row_id` is `client_id` plus C4's table-level `*` fault. C3 needs `ctx.oracle`, C4 `ctx.counterparts['governance']`; a check that cannot run raises |

## Operator CLI

Lane 1 read examples (PowerShell)

```powershell
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m os_organism.MK.governance client list --status active
.\.venv\Scripts\python.exe -m os_organism.MK.governance apply-topology --check
```

Argument grammar after `python -m os_organism.MK.governance` (`cli._build_parser`)

| Command | Arguments |
|---|---|
| `client list` | `[--visible-only] [--status active\|inactive]` |
| `client show` | `<slot>` |
| `client create-client` | `<id> --kind internal\|external --bind KIND:VALUE [--bind …] [--display-name NAME]` |
| `client deactivate` | `<id>` |
| `client set-name` | `<slot> (<name>\|--clear)` |
| `client set-grant` | `<slot> --cluster ID --kind KIND --mode auto\|session\|confirmation` |
| `client revoke-grant` | `<slot> --cluster ID --kind KIND` |
| `client set-visible` | `<slot> on\|off` |
| `client set-limits` | `<slot> [--max-lines N] [--max-bytes N]` |
| `client set-authz` | `<slot> worker\|governance\|registry on\|off` |
| `client clear` | `<slot>` |
| `inspect-schema` | `[--table NAME]` |
| `apply-topology` | `[--check] [--reset-grants] [--topology-path P] [--manifest-path P]` |

- **Interpreter.** `python` = a dev lane's `<LaneRoot>\.venv\Scripts\python.exe` with cwd
  `<LaneRoot>`; productive: the production operator shell (`tools/release/README.md`, *Golden Path
  entries*). Never bare `uv run` (it re-syncs the shared `.venv`).
- `--bind` kinds: `ip_allowlist`, `process_anchor` (reserved kinds refused), e.g. `ip_allowlist:127.0.0.1`.
- `set-authz` short names map to the DB columns. Optional `--actor NAME` on mutating commands defaults to `operator`.
- Global `--db-path PATH`, placed **before** the group (default `DEFAULT_DB_REGISTRY["governance"].db_path`:
  dev lane `<LaneRoot>\os_organism\var\data\governance\governance.db`; productive
  `<StateRoot>\governance\governance.db`, or `<StateRoot>\generations\<id>\governance\governance.db`
  for a generation-capable release — persistence FACT_SHEET, *Store generations*). No module derives
  its own path.
- CLI writes (setters, `apply-topology`) fire the persistence auto-snapshot hook for `governance`.
- Exit codes: `0` success; `1` operational failure (`FileNotFoundError`, `ValueError` and subclasses
  `TopologyError`, `TopologyFileError`, `ManifestError`, `GrantsParseError`; `RuntimeError`) or a
  store refusal, printed to stderr as `<group> [<command>] | REFUSED | <code> | <path> <detail>`;
  `2` usage error.

### Provisioning: `apply-topology` (stages 2+3 of the recovery chain)

| Input | Path |
|---|---|
| Topology | `client_topology.local.json` in the instance dir when `OS_ORGANISM_INSTANCE_DIR` is set (productive: `<ProdRoot>\instance\client_topology.local.json`), else `MK/governance/config/` (dev lane) — `topology_local.resolve_topology_path()`. An absent live file falls back to the tracked `config/client_topology.local.template.json` (bootstrap-only) and prints `LOCAL_TOPOLOGY_TEMPLATE_ONLY`; a corrupt file raises `TopologyFileError`. `--topology-path` overrides |
| Manifest | `MK/governance/authz_manifest.json` of the executing code (never the instance dir); `--manifest-path` overrides |

Start with a migrated, seeded store. Apply instance topology first (create missing clients, replace bindings, set workspace, name, description and visibility except bootstrap visibility), then code manifest (flags and grant provisioning). Runtime reads the DB. Missing required client → `ManifestError`, absent optional client → warning and skip.

`apply-topology` omits seed and Registry baseline import. Resolve missing `internal_2` warnings before that import (client FK). Library `topology_apply.apply_topology` defaults actor to `apply_topology`.

Grant targets are classified **before any write**:

| Target state | Grants |
|---|---|
| absent (row created by this run) | manifest grants written |
| reserved (`display_name IS NULL`) | manifest grants written |
| occupied | **kept** — operator grants are never overwritten |

`--reset-grants` includes occupied roles and audits old → new per overwritten client. Manifest setters overlay declared pairs, leaving unrelated grants and inert system entries intact. `--check` reports template status, roster and target intents without writing.

**Manual assembly** in a fresh disposable development checkout only (PowerShell, cwd checkout root). Normal lanes use persistence *Lane provision*.

```powershell
.\.venv\Scripts\python.exe -m os_organism.persistence migrate up --db governance
.\.venv\Scripts\python.exe -m os_organism.persistence seed --db governance
.\.venv\Scripts\python.exe -m os_organism.persistence stamp --db governance
.\.venv\Scripts\python.exe -m os_organism.MK.governance apply-topology --actor apply_topology
```

Keep `seed` before `stamp`. `_sys_metadata` counts as domain data and `persistence/seed.py` refuses nonempty targets. Import the Registry baseline only after topology and manifest.

## Schema migrations

`persistence.runner.MigrationRunner` applies `migrations/` linearly, no down migrations. Schema 7 uses `006_bl062_client_topology_and_bindings.sql` for roster/bindings and `007_client_grants.sql` for grant JSON. Snapshot before lane `python -m os_organism.persistence migrate up --db governance`. Productive migrations require `release-build` in the release generation (*Release migration*).

**Migration-declaration rule — every new governance migration needs its owner declaration** in
`migrations/rehearsal_declarations.py`: `DECLARATIONS = {<version>: DeclaredChange | (DeclaredChange, …)}`
(`persistence.store_compare.DeclaredChange(objects, assertion, reason, intentional_loss)`): the
objects the migration may change (tables, and every index or trigger it creates, drops or alters),
the assertion `(before, after) -> [problems]` that must hold, a `reason`, and `intentional_loss=True`
when it drops data on purpose (measured loss then needs consent). A `DROP COLUMN` or table rebuild
(as in 006) rebuilds the table's named indexes, so each must be declared too. A migration without an
entry may change nothing but `_schema_version`: `release-preview` blocks it (`MIGRATION_UNDECLARED`)
and the rehearsal blocks an undeclared change. **This directory has no `rehearsal_declarations.py`
yet — migration 008 must bring it.** Mechanics: persistence FACT_SHEET, *Migration rehearsal*.

Seed: `seeds/001_all_slots.sql` (only `internal_0`). `seeds/governance_baseline.json` is the store's
baseline export (`DbSpec.baseline_path`), not seed SQL.

## Test fabric (`testing.py`)

| Export | Builds |
|---|---|
| `make_test_governance_db(tmp_path, activate=[SlotActivation…], default_workspace_root=None)` | an ephemeral schema-7 `governance.db` from the real `migrations/` and seeds (canonical `MigrationRunner` + `apply_seeds`); activation through the real setters |
| `provision_test_governance_db(tmp_path, clients=[...], activate=[...])` | the same chain from a bootstrap-only base; every other slot via `create_client` with one kind-consistent dummy binding |
| `scratch_governance_beside(anchor, clients=...)` | a scratch DB in `<anchor's directory>/governance/`, built once per directory, for code that would otherwise resolve the live governance `DbSpec` |
| `seed_unbound_client_for_resolver_test(db_path, client_id)` | an active client with zero bindings (forbidden to public writers) — resolver `MISSING_BINDING` tests only |

Fixture body with pytest `tmp_path`

```python
from os_organism.MK.governance.testing import make_test_governance_db, SlotActivation

db = make_test_governance_db(
    tmp_path,
    activate=[
        SlotActivation(slot="external_1", display_name="Claude"),
        SlotActivation(slot="internal_2", display_name="Spark",
                       grants={"file_access": {"read": "auto"}}),
    ],
    default_workspace_root=tmp_path / "workspace",
)
```

`workspace_root` on activation: explicit `activation.workspace_root` wins; else, if the slot is
occupied (display name from the activation or the seed, e.g. `internal_0`) and
`default_workspace_root` is given, the default; else NULL.

`E3/assessment/inspect_adapter.py` is a production module that imports `testing`.

## Test

```powershell
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m pytest os_organism\MK\governance\tests -q
```

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
