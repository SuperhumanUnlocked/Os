# MK Governance — Fact Sheet

**Component:** `os_organism.MK.governance`

---

## Scope

MK Governance owns `governance.db` — the runtime authority for the client roster: clients, their
bindings, grants, limits, `workspace_root`, authz flags. Schema-level invariants (client id format,
`client_kind`, `client_type`, the authz flag set, the `status` lifecycle) live here; per-client
policy state is mutable. MK owns policy data only: M² decides every governed call from it
(`os_organism/M2/policy/FACT_SHEET.md`), EC executes.

| Consumer | Access |
|---|---|
| S1 Access Service `/ops/clients` | writes via `GovernanceTooling` |
| every other reader (M², Router, Registry, persistence, E3) | reads via `MKStore` |
| operator | CLI `python -m os_organism.MK.governance` |

Store location, migration running, snapshots, recovery and store generations are the persistence
framework's (`os_organism/persistence/FACT_SHEET.md`); this sheet covers what MK adds.

---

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

`internal_0` is the Bootstrap-Admin identity, the sole governance+registry singleton, protected
against self-lockout: `clear_slot` refuses it (`ValueError`), `deactivate_client` refuses it
(`TopologyError`, `BOOTSTRAP_PROTECTED`), `set_visible` refuses it, `create_new_client` never creates
it, and `replace_active_client_bindings` refuses to drop its loopback binding. Its grants are
revocable like any other client's: its protection is `governance_authorized`/`registry_authorized`.

Removal is soft-delete only: `deactivate_client` sets `status='inactive'`; a row is never deleted.

---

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
| `grants` | `Mapping[str, Mapping[str, str]]` | read-only view of `clients.grants` JSON `{cluster: {kind: mode}}`, mode ∈ `GrantMode` (`auto`/`session`/`confirmation`); `{}` = nothing granted; unreadable → `{}` + one `mk_grants_unreadable` warning |
| `worker_authorized`, `governance_authorized`, `registry_authorized` | bool | authz flags |
| `status` | str | `active` \| `inactive` |
| `description` | str \| None | free text |
| `workspace_root` | str \| None | per-client filesystem boundary; NULL = no access (M² denies `no_workspace_assigned`), never "unrestricted" |

Housekeeping columns `created_at`, `updated_at`, `updated_by` exist but are not mirrored (written
only by `GovernanceTooling`). Bindings live in `client_bindings` (`ClientBinding`; kinds
`ip_allowlist`, `process_anchor` — `identity.BindingKind`; the process-anchor procedure:
`ANCHOR_RUNBOOK.md`).

---

## Read surface (`MKStore`)

```python
from os_organism.MK.governance.store import MKStore
store = MKStore(db_path)
client = store.get_client("external_1")              # Client | None
all_clients = store.list_clients()                    # sorted by client_id
visible_only = store.list_clients(visible_only=True)
declared = store.code_declared_system_permissions()   # system_permissions.SYSTEM_PERMISSIONS
```

One SELECT per lookup, no caching; returned dataclasses are immutable snapshots.
`code_declared_system_permissions()` returns the code declaration (deeply immutable, no DB read) so a
holder of a store — the M² gate — gets the policy without importing MK. A missing dev DB fails fast
(`FileNotFoundError` naming `persistence migrate up --db governance` + `seed --db governance`).

## Write surface (`GovernanceTooling`) — sole writer

`GovernanceTooling` is the only code path that writes `governance.db` (single-writer invariant).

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
t.create_client(client_id, client_kind, bindings, display_name=None, description=None, actor="op")  # row + bindings, atomic
t.deactivate_client(client_id, actor="op")                                     # soft-delete
t.replace_active_client_bindings(client_id, bindings, actor="op")
t.create_new_client(new_client, role, actor="op")                              # one transaction: complete client
```

Constraints:
- `actor` is mandatory on every call; empty/whitespace → `ValueError`. Every write records
  `updated_at = datetime('now')` and `updated_by = actor` atomically.
- `set_display_name` / `set_workspace_root` with `None` clear the value; an empty/whitespace string → `ValueError`.
- `set_grant` / `revoke_grant`: `cluster`, `kind` are opaque non-empty, unpadded strings; `mode` must
  be a `GrantMode`; a cluster left without kinds is dropped; every client's grants are revocable.
- `create_client` and `clear_slot` write the R3 default grants explicitly; a row written any other
  way keeps the column default `{}`.
- `set_limits` needs at least one non-None kwarg; negative values → `ValueError`.
- `set_authz_flag`: one of `worker_authorized`, `governance_authorized`, `registry_authorized`.
- `clear_slot` resets occupant data (display name, grants to R3 default, limits 0/0, description,
  `workspace_root` to NULL — a re-populated slot never inherits the previous root) and keeps
  structural columns (`client_type`, `visible_in_ui`, authz flags).

**Guarded open.** Every governance.db open in MK (`MKStore`, `GovernanceTooling`, CLI
`inspect-schema`) goes through `store.open_governance` (persistence open + schema check):
- admission on every open, uncached: a path under a marked productive state root that
  `state_root.admit_state_path` refuses raises `NOT_PRODUCTION_ROOT` (or a generation code); an
  absent productive store is `STORE_MISSING` — never created, not even by a migration; hint
  `recover it: python -m os_organism.persistence recover --db governance`;
- the applied schema version must equal this code's highest governance migration (first statement
  of every connection); older, unversioned or newer → `SCHEMA_VERSION_MISMATCH`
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
| `validate_new_client(new_client, role) -> ClientVerdict` | pure; `CREATE_VALID` iff no finding, else `CREATE_INVALID` with every `ClientFinding(field, reason)`. Reuses: `is_valid_binding_value` per binding (`bindings[<i>].binding_value`), `check_atomic_create_invariant`, the setters' text rule for `display_name`/`description`/`workspace_root`, bool flags, `authz_manifest.validate_role`, each flag against `authz_manifest.role_columns(role)`. `internal_0` → `BOOTSTRAP_PROTECTED` |
| `GovernanceTooling.create_new_client(new_client, role, *, actor)` | `NewClient(client_id, client_kind, bindings, display_name, description, workspace_root, visible_in_ui=True, worker_authorized, governance_authorized, registry_authorized)`. Refuses `ClientCreationRefused` (a `TopologyError` with `.verdict`) unless `CREATE_VALID`. One `BEGIN IMMEDIATE`: schema check, id absent (else `client_id: already exists`), verdict again, one `clients` row (`client_type` = kind, `status='active'`, grants = R3 default overlaid with the role's grants) and every binding, binding count read back. Any failure rolls back everything. Snapshot hook fires after `COMMIT` |
| `judge_client(store, client_id, role) -> ClientVerdict` | reads one client (current schema only). `COMPATIBLE` iff no finding, else `INCOMPATIBLE`: unknown client; id format / prefix ≠ kind; unknown kind or status; an invalid binding value (named by index, never by value); an active client failing the atomic-create invariant; authz flags ≠ `role_columns(role)`; malformed role; unparseable grants; a blank text field; a visible `internal_0`. Grant content is runtime state, never compared with the role |
| `consistency_checks.client_findings(client_id, ctx, checks=None) -> list[GateFault]` | runs C2, C3, C4 on `ctx`, keeps faults whose `row_id` is `client_id` plus C4's table-level `*` fault. C3 needs `ctx.oracle`, C4 `ctx.counterparts['governance']`; a check that cannot run raises |

A client created by `create_new_client` with a matching topology entry and role has no C2–C4 finding.

---

## Operator CLI

```powershell
python -m os_organism.MK.governance client list [--visible-only] [--status active|inactive]
python -m os_organism.MK.governance client show <slot>
python -m os_organism.MK.governance client create-client <id> --kind internal|external --bind KIND:VALUE [--bind …] [--display-name NAME] [--actor NAME]
python -m os_organism.MK.governance client deactivate   <id>  [--actor NAME]
python -m os_organism.MK.governance client set-name     <slot> (<name>|--clear)  [--actor NAME]
python -m os_organism.MK.governance client set-grant    <slot> --cluster ID --kind KIND --mode auto|session|confirmation  [--actor NAME]
python -m os_organism.MK.governance client revoke-grant <slot> --cluster ID --kind KIND  [--actor NAME]
python -m os_organism.MK.governance client set-visible  <slot> on|off  [--actor NAME]
python -m os_organism.MK.governance client set-limits   <slot> [--max-lines N] [--max-bytes N]  [--actor NAME]
python -m os_organism.MK.governance client set-authz    <slot> worker|governance|registry on|off  [--actor NAME]
python -m os_organism.MK.governance client clear        <slot>  [--actor NAME]
python -m os_organism.MK.governance inspect-schema      [--table NAME]
python -m os_organism.MK.governance apply-topology      [--check] [--reset-grants] [--topology-path P] [--manifest-path P]  [--actor NAME]
```

- **Interpreter.** `python` = a dev lane's `<LaneRoot>\.venv\Scripts\python.exe` with cwd
  `<LaneRoot>`; productive: the production operator shell (`tools/release/README.md`, *Golden Path
  entries*). Never bare `uv run` (it re-syncs the shared `.venv`).
- `--bind` kinds: `ip_allowlist`, `process_anchor` (reserved kinds refused), e.g. `ip_allowlist:127.0.0.1`.
- `set-authz` short names map to the DB columns. `--actor` (write commands only) defaults to `operator`.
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

It applies the topology first (create missing clients through `create_client`, replace bindings, set
`workspace_root`, display name, description, visibility — `internal_0`'s seed-owned visibility is
skipped), then `authz_manifest.json`, the only grant step. The manifest is provisioning intent,
never read at runtime; `governance.db` is the runtime truth. The manifest comes with the code, the
topology with the instance: a release applies its own manifest to the instance's topology.

It needs an existing, migrated DB and runs neither the seed (stage 1) nor the Registry baseline
import (stage 4); it warns when `internal_2` is absent afterwards, because the Registry import would
then fail its client foreign key. Default `--actor` here is `operator`; the library default
(`topology_apply.apply_topology`) is `apply_topology`.

Grant targets are classified **before any write**:

| Target state | Grants |
|---|---|
| absent (row created by this run) | manifest grants written |
| reserved (`display_name IS NULL`) | manifest grants written |
| occupied | **kept** — operator grants are never overwritten |

`--reset-grants` re-provisions every manifest role, occupied ones included, with one audit line
(old → new grants) per overwritten client. `--check` is read-only: template-only marker, declared
roster, and the target classification with its intents.

**Building a governance store by hand** (staged copies, rehearsals) — order matters:

```powershell
python -m os_organism.persistence migrate up --db governance
python -m os_organism.persistence seed --db governance
python -m os_organism.persistence stamp --db governance
python -m os_organism.MK.governance apply-topology --actor apply_topology
```

`stamp` must come after `seed`: `seed` refuses a target with non-empty domain tables, and the
identity table `_sys_metadata` counts as domain data to it (`persistence/seed.py`), so a stamped
empty store refuses its seed. A dev lane does all of this through `persistence lane-provision`
(persistence FACT_SHEET, *Lane provision*). Only the active production release may write a
productive store.

---

## Schema migrations

`migrations/` (linear, no down-migrations; runner `os_organism.persistence.runner.MigrationRunner`):

| File | Effect |
|---|---|
| `001_initial_schema.sql` | `clients` table, original columns |
| `002_add_policy_role.sql` | add `policy_role` (`internal_0='admin'`) |
| `003_bl051_add_workspace_root.sql` | add `workspace_root` (all NULL) |
| `004_bl051_drop_policy_role.sql` | drop `policy_role` |
| `005_bl05w_drop_active_profile_id.sql` | drop `active_profile_id` |
| `006_bl062_client_topology_and_bindings.sql` | `clients` rebuild (drop `ollama_authorized`, `allow_full_file`; add `client_kind`, `status`; 0/1 checks on the authz flags) + new `client_bindings` |
| `007_client_grants.sql` | add `clients.grants`, backfilled from the two auto-approve flags (`read`: auto/session, `write`: auto/confirmation); drop the flags |

Expected governance version: 7. A lane store is migrated with
`python -m os_organism.persistence migrate up --db governance` (snapshot first); a productive store
only by a release (`release-build`, in the release's own store generation — persistence FACT_SHEET,
*Release migration*); `GovernanceSchemaMismatch` then names the release instruction instead.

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

---

## Test fabric (`testing.py`)

| Export | Builds |
|---|---|
| `make_test_governance_db(tmp_path, activate=[SlotActivation…], default_workspace_root=None)` | an ephemeral schema-7 `governance.db` from the real `migrations/` and seeds (canonical `MigrationRunner` + `apply_seeds`); activation through the real setters |
| `provision_test_governance_db(tmp_path, clients=[...], activate=[...])` | the same chain from a bootstrap-only base; every other slot via `create_client` with one kind-consistent dummy binding |
| `scratch_governance_beside(anchor, clients=...)` | a scratch DB in `<anchor's directory>/governance/`, built once per directory, for code that would otherwise resolve the live governance `DbSpec` |
| `seed_unbound_client_for_resolver_test(db_path, client_id)` | an active client with zero bindings (forbidden to public writers) — resolver `MISSING_BINDING` tests only |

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

---

## Dependencies

**Requires:** `os_organism.persistence` (`MigrationRunner`, `apply_seeds`, `connect_read`/`connect_write`,
`applied_schema_version`, `db_registry`, `state_root` admission — the store and tooling reach the
last ones only through `store.open_governance`); `os_organism.config.loader` (instance-dir override
for the topology).

**Used by** (production code): `EC/file_service` (S1 `/ops/clients` writes via `GovernanceTooling`,
ops authz and access reads via `MKStore`); `M2` (`caller_gate.py` roster/bindings and the capability
gate's injected store); `EC/router`; `EC/registry`; `persistence` (lane provisioning, reference
intake); `E3/assessment`, `E3/comms_harness`. Test fixtures across the repo use `testing`.

---

## Test

```powershell
Set-Location <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\MK\governance\tests -q
```

Tests marked `tier_b` run only at T3; T1/T2 plans deselect them.
