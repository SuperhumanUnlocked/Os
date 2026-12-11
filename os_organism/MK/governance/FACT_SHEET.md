# MK Governance — Fact Sheet

**Component:** os_organism.MK.governance
**Fact Sheet Version:** v1.3.0
**Status:** Stable

---

## Scope

MK Governance owns `governance.db` — the runtime authority for the client roster. Schema-level invariants (client id format, `client_kind`, `client_type`, the authz flag set, the `status` lifecycle) live here. Per-client policy state (grants, limits, workspace_root, display_name, description, visibility) is mutable.

External consumers:

| Consumer | Access |
|----------|--------|
| S1 Access Service `/ops/clients` | Write via `GovernanceTooling` |
| Other readers | Read via `MKStore` |
| Operator | Direct via CLI `python -m os_organism.MK.governance` |

---

## Client Roster

The topology is **dynamic**: a client is valid when its id passes `identity.validate_client_id_format` (`^(internal|external)_[a-z0-9_]+$`, pinned to `client_kind` by a row-level CHECK) **and** its row exists. There is no fixed slot whitelist.

| Source | What it holds |
|---|---|
| Seed `seeds/001_all_slots.sql` | **only `internal_0`**: `Gepetto_UI`, internal, `visible_in_ui=0`, `governance_authorized=1`, `registry_authorized=1`, `worker_authorized=0`, limits 0/0, the R3 default grants plus `observer_control` `{configure_schedule: auto, request_scan: auto}` (BL-192 AP-6b; `DEFAULT_GRANTS` itself is unchanged), `status='active'`. Since BL-194 B0-1 that `observer_control` entry is inert history: the cluster is declared as a system permission (below), and no provisioning step revokes, rewrites or converges a stored entry of it. No `workspace_root` and no bindings are seeded: they are machine-specific. |
| `client_topology.local.json` (machine-local, gitignored) | the rest of the roster: clients, bindings, `workspace_root`, display name, description, visibility. Applied by `apply-topology`, which creates missing clients through `create_client`. |
| `authz_manifest.json` (tracked, `MK/governance/`) | provisioning intent for the authz flags and grants of three roles: `internal_0` (required; governance + registry; grants: the R3 default), `internal_2` (worker) and `external_2` (grants only). It names no system cluster: `apply_authz_manifest`, the topology plan and `apply-topology --check` refuse a role grant of one (`SystemClusterRefused`) before any write, while `load_manifest` still accepts it (it also reads other trees' manifests). |
| `system_permissions.py` (tracked, `MK/governance/`) | the system permissions, immutable policy (BL-194 B0-1): `observer_control` held by `internal_0`, `configure_schedule` and `request_scan` `auto`, channel `http`; `is_system_cluster(cluster)`. Ordinary grant paths refuse a system cluster and write nothing: `set_grant` / `revoke_grant` raise `SystemClusterRefused` (HTTP `/ops/clients` grants: 400 `invalid_grant` / 409 `grant_revoke_refused`), `validate_new_client` / `create_new_client` report a `grants.<cluster>` finding (`ClientCreationRefused`). M2 decides a system cluster from this declaration only (handed out by `MKStore.code_declared_system_permissions()`); a stored entry of one is inert. |

`internal_0` is the Bootstrap-Admin identity, the sole governance+registry singleton. It is protected against a self-lockout: `clear_slot` refuses it (`ValueError`), `deactivate_client` refuses it (`TopologyError`, `BOOTSTRAP_PROTECTED`), `set_visible` refuses it, and `replace_active_client_bindings` refuses to drop its loopback binding. Its grants are revocable like any other client's: its protection is `governance_authorized`/`registry_authorized`, not its grants.

Removal is soft-delete only: `deactivate_client` sets `status='inactive'`; a row is never deleted.

---

## Client Schema

`Client` dataclass (`models.py`) — frozen, mirrors the row schema:

| Column | Type | Notes |
|--------|------|-------|
| `client_id` | str | PRIMARY KEY |
| `display_name` | str \| None | NULL for a reserved slot |
| `client_type` | str | `external` \| `internal` |
| `client_kind` | str | `internal` \| `external`; must match the id prefix (CHECK) |
| `visible_in_ui` | bool | UI projection filter |
| `max_lines` | int \| None | output limit |
| `max_bytes` | int \| None | output limit |
| `grants` | `Mapping[str, Mapping[str, str]]` | read-only view of `clients.grants` JSON `{cluster: {kind: mode}}`, mode ∈ `GrantMode` (`auto`/`session`/`confirmation`); `{}` = nothing granted; unreadable → `{}` + one `mk_grants_unreadable` warning |
| `worker_authorized` | bool | authz flag |
| `governance_authorized` | bool | authz flag |
| `registry_authorized` | bool | authz flag |
| `status` | str | `active` \| `inactive` (soft-delete) |
| `description` | str \| None | free text |
| `workspace_root` | str \| None | per-client filesystem boundary, NULL = no access |

Housekeeping columns `created_at`, `updated_at`, `updated_by` exist in the DB but are not mirrored — they are write-internal to `GovernanceTooling`. Bindings live in `client_bindings` (`ClientBinding`).

---

## Read Surface (`MKStore`)

```python
from os_organism.MK.governance.store import MKStore
store = MKStore(db_path)
client = store.get_client("external_1")          # → Client | None
all_clients = store.list_clients()                # → list[Client], sorted by client_id
visible_only = store.list_clients(visible_only=True)
declared = store.code_declared_system_permissions()  # → system_permissions.SYSTEM_PERMISSIONS
```

`code_declared_system_permissions()` returns the code declaration (`system_permissions.SYSTEM_PERMISSIONS`), deeply immutable, with no database read. It is not stored data, and `system_permissions.py` stays its only source. It exists so that a reader holding a store, the M2 capability gate, gets the policy without importing MK.

Single-SELECT per lookup. No caching. Returned dataclasses are immutable snapshots — callers needing cached values must manage their own lifetime. Fail-fast on missing DB: `__init__` raises `FileNotFoundError` with a recovery hint pointing at the persistence CLI bootstrap.

---

## Write Surface (`GovernanceTooling`)

Sole writer for `governance.db` (single-writer invariant): no other code path writes SQL to it.

```python
from os_organism.MK.governance.tooling import GovernanceTooling
t = GovernanceTooling(db_path)

t.set_display_name(slot, name_or_None, actor="op")
t.set_description(slot, text_or_None, actor="op")
t.set_workspace_root(slot, root_or_None, actor="op")
t.set_visible(slot, visible, actor="op")
t.set_grant(slot, cluster, kind, mode, actor="op")      # mode: GrantMode | "auto"/"session"/"confirmation"
t.revoke_grant(slot, cluster, kind, actor="op")         # -> bool (False = nothing to revoke, nothing written)
t.set_limits(slot, max_lines=int|None, max_bytes=int|None, actor="op")
t.set_authz_flag(slot, flag_name, value, actor="op")
t.clear_slot(slot, actor="op")
t.create_client(client_id, client_kind, bindings, display_name=None, description=None, actor="op")   # atomic: row + bindings
t.deactivate_client(client_id, actor="op")                                       # soft-delete
t.replace_active_client_bindings(client_id, bindings, actor="op")
t.create_new_client(new_client, role, actor="op")                                # one transaction: complete client
```

Constraints:

- `actor` is mandatory on every call. Empty or whitespace-only → `ValueError`.
- `set_display_name(slot, None, ...)` clears the name; empty/whitespace string → `ValueError`.
- `set_workspace_root(slot, None, ...)` clears the boundary; empty/whitespace string → `ValueError`.
- `set_grant` / `revoke_grant`: `cluster` and `kind` are opaque non-empty, unpadded strings; `mode` must be a `GrantMode`; every client's grants are revocable, `internal_0` included; a cluster left without kinds is dropped.
- `create_client` and `clear_slot` write the R3 default grants `{"file_access":{"read":"session","write":"confirmation"}}` explicitly; a row written any other way keeps the column default `{}`.
- `set_limits` requires at least one of its two kwargs non-None; negative `max_lines`/`max_bytes` → `ValueError`.
- `set_authz_flag` flag must be one of `worker_authorized`, `governance_authorized`, `registry_authorized`.
- `clear_slot` resets occupant data (display_name, grants to the R3 default, limits to 0/0, description, workspace_root) and preserves structural columns (`client_type`, `visible_in_ui`, authz flags). `internal_0` is rejected.
- Every setter that writes records `updated_at = datetime('now')` and `updated_by = actor` atomically.

Opens and transactions: every governance.db open in MK (`MKStore`, `GovernanceTooling`, CLI `inspect-schema`) goes through the one guarded opener `store.open_governance`, the persistence framework open plus a schema check.
- Admission runs on every open, uncached. A path under a marked productive state root that `state_root.admit_state_path` refuses raises `NOT_PRODUCTION_ROOT`, and an absent productive store is `STORE_MISSING` (never created, not even by a migration; the hint is `recover it: python -m os_organism.persistence recover --db governance`).
- The applied schema version is compared with this code's highest governance migration as the first statement of every connection; older, unversioned or newer is `SCHEMA_VERSION_MISMATCH` (`GovernanceSchemaMismatch`).
- Every write, single UPDATEs included, runs under `BEGIN IMMEDIATE` and re-checks the schema as its first statement inside that transaction, so no migration lands between check and write.
- The CLI prints a refusal as `<group> [<command>] | REFUSED | <code> | <path> <detail>`, exit `1`.

### One complete client, and client verdicts

Called by the release reference intake (`persistence.reference_intake.add_governance_client`). `role` is the client's authz-manifest role (`roles[<client_id>]`: `required`, `worker`, `governance`, `registry`, `grants`).

| Function | Behaviour |
|---|---|
| `validate_new_client(new_client, role) -> ClientVerdict` | Pure; `CREATE_VALID` iff no finding, else `CREATE_INVALID` with every finding (`ClientFinding(field, reason)`). Rules reused: `is_valid_binding_value` per binding (`bindings[<i>].binding_value`), `check_atomic_create_invariant` (`client_id` or `bindings`, reason the `IdentityFailure`), the setters' text rule for `display_name`/`description`/`workspace_root` (`None` or non-blank string), bool flags, `authz_manifest.validate_role` (`role`), and each authz flag against `authz_manifest.role_columns(role)` (C2's expectation). `internal_0` is never created here (`BOOTSTRAP_PROTECTED`). |
| `GovernanceTooling.create_new_client(new_client, role, *, actor)` | `NewClient(client_id, client_kind, bindings, display_name, description, workspace_root, visible_in_ui=True, worker_authorized, governance_authorized, registry_authorized)`. Refuses `ClientCreationRefused` (a `TopologyError` carrying `.verdict`) unless `CREATE_VALID`. One `BEGIN IMMEDIATE`: schema check, ID absent (else `client_id: already exists`), the verdict again, one `clients` row (`client_type` = kind, `status='active'`, grants = the R3 default with each role grant written over it, as `create_client` plus the manifest's `set_grant` leave them) and every binding, binding count read back. Any failure rolls back all of it: no row, no binding. Touches no other client; the snapshot hook (`create_new_client`) fires after `COMMIT`. `create_client`, the setters, `apply_topology` and `apply_authz_manifest` are unchanged. |
| `judge_client(store, client_id, role) -> ClientVerdict` | Reads one client of an `MKStore` (current schema only). `COMPATIBLE` iff no finding, else `INCOMPATIBLE`: unknown client; ID format / prefix = kind; unknown kind or status; any invalid binding value (named by index, never by value); an active client failing the atomic-create invariant; an authz flag other than `role_columns(role)`; a malformed role; grants that do not parse (C4's rule); a blank text field; a visible `internal_0`. Grant content is runtime state and is never compared with the role. |
| `consistency_checks.client_findings(client_id, ctx, checks=None) -> list[GateFault]` | Runs the unchanged C2, C3 and C4 on `ctx` and keeps the faults whose `row_id` is `client_id`, plus C4's table-level `*` fault. C3 needs `ctx.oracle`, C4 `ctx.counterparts['governance']`; a check that cannot run raises. |

A client created by `create_new_client` with a matching topology entry and role has no C2–C4 finding for its ID.

---

## Operator CLI

```powershell
python -m os_organism.MK.governance client list [--visible-only] [--status active|inactive]
python -m os_organism.MK.governance client show <slot>
python -m os_organism.MK.governance client create-client <id> --kind internal|external --bind KIND:VALUE [--bind …] [--display-name NAME]  [--actor NAME]
python -m os_organism.MK.governance client deactivate   <id>  [--actor NAME]
python -m os_organism.MK.governance client set-name     <slot> (<n>|--clear)  [--actor NAME]
python -m os_organism.MK.governance client set-grant    <slot> --cluster ID --kind KIND --mode auto|session|confirmation  [--actor NAME]
python -m os_organism.MK.governance client revoke-grant <slot> --cluster ID --kind KIND  [--actor NAME]
python -m os_organism.MK.governance client set-visible  <slot> on|off  [--actor NAME]
python -m os_organism.MK.governance client set-limits   <slot> [--max-lines N] [--max-bytes N]  [--actor NAME]
python -m os_organism.MK.governance client set-authz    <slot> <flag> <on|off>  [--actor NAME]
python -m os_organism.MK.governance client clear        <slot>  [--actor NAME]
python -m os_organism.MK.governance inspect-schema      [--table NAME]
python -m os_organism.MK.governance apply-topology      [--check] [--reset-grants] [--topology-path P] [--manifest-path P]  [--actor NAME]
```

`set-authz` accepts short flag names: `worker`, `governance`, `registry`. Mapped to DB column names internally. `--actor` defaults to `operator`.

Global `--db-path PATH` override, placed before the command (default: `DEFAULT_DB_REGISTRY["governance"].db_path` = `<state root>/governance/governance.db` — productive `<StateRoot>\governance\governance.db`, dev lane `<BundleRoot>/var/data/governance/governance.db`; no module derives its own path).

Exit codes: `0` success, `1` operational failure (`FileNotFoundError`, `ValueError` and its subclasses `TopologyError`, `TopologyFileError`, `ManifestError`, `GrantsParseError`, `RuntimeError`), `2` argparse or handler-level usage error.

### Provisioning: `apply-topology` (stages 2+3 of the recovery chain)

| Input | Path |
|---|---|
| Topology | `client_topology.local.json` in the instance dir when `OS_ORGANISM_INSTANCE_DIR` is set (productive: `<ProdRoot>\instance\client_topology.local.json`), else `MK/governance/config/` (dev lane; `topology_local.resolve_topology_path()`). An absent live file falls back to the tracked `config/client_topology.local.template.json` and prints `LOCAL_TOPOLOGY_TEMPLATE_ONLY`. `--topology-path` overrides. |
| Manifest | `MK/governance/authz_manifest.json` of the executing code (never the instance dir); `--manifest-path` overrides. |

It applies the topology first (create missing clients, replace bindings, set `workspace_root`, display name, description and visibility — `internal_0`'s seed-owned visibility is skipped), then `authz_manifest.json` — the only grant step. `authz_manifest.json` is provisioning intent; `governance.db` is the runtime truth and the manifest is never read at runtime. It needs an existing, migrated DB and runs neither the seed (stage 1) nor the registry baseline import (stage 4); it warns when `internal_2` is absent afterwards, because the registry import would then fail its client foreign key.

Grant targets are classified **before any write** (`topology_apply.apply_topology`):

| Target state | Grants |
|---|---|
| absent (row created by this run) | manifest grants written |
| reserved (`display_name IS NULL`) | manifest grants written |
| occupied | **kept** — operator grants are never overwritten |

`--reset-grants` re-provisions every manifest role, occupied ones included, and prints one audit line (old → new grants) per overwritten client. `--check` is read-only: template-only marker, declared roster, and the target classification with its intents.

---

## Schema Migrations

`governance.db` ships with seven migrations under `migrations/`:

| File | Effect |
|------|--------|
| `001_initial_schema.sql` | Create `clients` table with the original column set |
| `002_add_policy_role.sql` | Add `policy_role` column with `internal_0='admin'` backfill |
| `003_bl051_add_workspace_root.sql` | Add `workspace_root` column (all NULL) |
| `004_bl051_drop_policy_role.sql` | Drop `policy_role` column |
| `005_bl05w_drop_active_profile_id.sql` | Drop `active_profile_id` column |
| `006_bl062_client_topology_and_bindings.sql` | `clients` rebuild (drop `ollama_authorized` + `allow_full_file`, add `client_kind` and `status`, 0/1 checks on the authz flags) and the new `client_bindings` table |
| `007_client_grants.sql` | add `clients.grants` (JSON `{cluster: {kind: mode}}`), backfill it from the two auto-approve flags (`read`: auto/session, `write`: auto/confirmation), drop the flags |

Expected governance version: 7. A store at an older version is `needs_migration` until it is migrated: a lane store by `python -m os_organism.persistence migrate up --db governance` (snapshot first), a productive one only by a release (`GovernanceSchemaMismatch` then names the release instruction instead of `migrate up`).

Migrations are linear, no down-migrations. Runner is `os_organism.persistence.runner.MigrationRunner` (see Persistence FS). A productive store is migrated only by a release: its `release-build`, before the cut-over, in the release's own store generation (persistence FACT_SHEET, *Release migration*).

**Every new migration needs its owner declaration.** Beside the SQL files, `migrations/rehearsal_declarations.py` defines `DECLARATIONS = {<version>: DeclaredChange | (DeclaredChange, …)}` (persistence `store_compare.DeclaredChange`). An entry declares:
- the **objects** the migration may change: tables, and every index or trigger it creates, drops or alters;
- the **assertion** `(before, after) -> [problems]` that must hold over them;
- a **description**;
- `intentional_loss=True` when it drops data on purpose (the release then asks a PL approval of the measured loss).

A `DROP COLUMN` (and a table rebuild such as 006's) rebuilds the table's named indexes and renumbers their column ids, so each named index of that table must be declared too. A migration without an entry may change nothing but `_schema_version`: `release-preview` blocks every expected migration without an entry (`MIGRATION_UNDECLARED`), and the final rehearsal blocks the comparison of an undeclared change. Today this directory holds no `rehearsal_declarations.py`, so the next governance migration must bring one.

Seed: `seeds/001_all_slots.sql` inserts only `internal_0` (Client Roster above). `seeds/governance_baseline.json` is the store's baseline export (`DbSpec.baseline_path`), not seed SQL.

---

## Test Fabric

`testing.make_test_governance_db(tmp_path, activate=[...], default_workspace_root=...)` builds an ephemeral schema-7 `governance.db` for fixture use (the real `migrations/` directory). Consumes the canonical `MigrationRunner` + `apply_seeds`; no parallel migration logic. Slot activation runs through the real `GovernanceTooling` setters.

Further `testing` exports:

- `provision_test_governance_db(tmp_path, clients=[...], activate=[...])` — the same chain from a bootstrap-only base (`internal_0`); every other slot is created through `GovernanceTooling.create_client` with one kind-consistent dummy binding.
- `scratch_governance_beside(anchor, clients=...)` — a scratch governance DB in `<anchor's directory>/governance/`, built once per directory, for code that would otherwise resolve the live governance `DbSpec`.
- `seed_unbound_client_for_resolver_test(db_path, client_id)` — leaves a client active with zero bindings (the state the public writers forbid), for resolver `MISSING_BINDING` tests only.

`SlotActivation` dataclass packs the activation kwargs:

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

`workspace_root` resolution heuristic in activation:

1. Explicit `activation.workspace_root` wins.
2. Else if the slot is bound (display_name set via activation or already in seeded DB, e.g. `internal_0`) AND `default_workspace_root` is provided → apply default.
3. Else → NULL.

---

## Dependencies

**Requires:** `os_organism.persistence` (MigrationRunner, apply_seeds; `connect_read`/`connect_write`, `applied_schema_version`, `db_registry.expected_version`, `state_root` admission; the store and tooling reach the last four only through `store.open_governance`), `os_organism.config.loader` (instance-dir resolution for the topology).
**Used By:**
- `os_organism/EC/file_service/` — S1 `/ops/clients` HTTP handler uses `GovernanceTooling`
- `os_organism/EC/router/` — Router consumers use `MKStore` for read paths
- `os_organism/M2/` — M² Governance Service composes MK reads/writes; the capability gate (`M2/policy/capability_gate.py`, see `M2/policy/FACT_SHEET.md`) decides every governed call from `Client.grants`; `M2/caller_gate.py`
- `os_organism/EC/registry/`, `os_organism/EC/workerbee/preflight.py`, `os_organism/persistence/`, `os_organism/config/loader.py`, `os_organism/E3/assessment/`, `os_organism/E3/comms_harness/` — reads and checks against the store
- `os_organism/E3/assessment/inspect_adapter.py` — production module importing `testing`
- Test fixtures across the repo use the `testing` exports

---

## Gotchas

- **`workspace_root IS NULL`** means "no boundary assigned"; the M² capability gate's precheck denies every call of such a client `no_workspace_assigned` (`M2/policy/capability_gate.py`). NULL is the safe default, not "unrestricted".
- **`clear_slot` resets `workspace_root` to NULL** — re-populated slots do not inherit prior occupant's filesystem root.
- **`internal_0` is locked against `clear_slot`, `deactivate_client`, `set_visible` and `create_new_client`** — the privileged identity must not end up in a half-empty or hidden state. Use individual setters for targeted changes.
- **The manifest comes with the code, the topology with the instance.** A release applies its own `authz_manifest.json` to the instance's `client_topology.local.json`.

---

## Test

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\MK\governance\tests -v
```

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
