# MK Governance — Fact Sheet

**Component:** Gepetto.MK.Governance
**Fact Sheet Version:** v1.2.0
**Describes Code Version:** BL-162 AP-1a/AP-1b (store path via `db_registry`, topology in the instance dir) on BL-165 schema 7
**Last Updated:** 2026-10-13
**Maintainer:** Mirko Kubin
**Status:** Stable

---

## Scope

MK Governance owns `governance.db` — the runtime authority for the 7-slot client universe. Schema-level invariants (slot membership, client_type, visible_in_ui, authz flag set) live here. Per-client policy state (grants, limits, workspace_root, display_name) is mutable.

External consumers:

| Consumer | Access |
|----------|--------|
| S1 Access Service `/ops/clients` | Write via `GovernanceTooling` |
| Other readers | Read via `MKStore` |
| Operator | Direct via CLI `python -m Gepetto.MK.governance` |

---

## 7-Slot Universe

| Slot | Type | Visible | Default authz | Default display_name |
|------|------|---------|---------------|---------------------|
| `external_1` | external | yes | — | (occupant-assigned) |
| `external_2` | external | yes | — | (occupant-assigned) |
| `external_3` | external | no | — | reserved |
| `internal_0` | internal | no | governance, registry, worker | `Gepetto_UI` (Bootstrap-Admin) |
| `internal_1` | internal | yes | — | reserved |
| `internal_2` | internal | yes | worker | (occupant-assigned) |
| `internal_3` | internal | no | — | reserved |

Topology is **dynamic** (BL-062 AP-3): clients are validated by `identity.validate_client_id_format` (`^(internal|external)_[a-z0-9_]+$`, pinned to `client_kind` by a row-level CHECK, migration 006) **plus DB existence** — the former fixed 7-slot whitelist (`slots.is_valid_slot`/`ALL_SLOTS`) is retired. New clients are added via `GovernanceTooling.create_client` (atomic: `clients` row + `client_bindings`); removal is soft-delete only (`deactivate_client` → `status='inactive'`, never row deletion). The 7 rows above are the **bootstrap seed set**, not a hard universe.

`internal_0` is the Bootstrap-Admin slot — it is rejected by `clear_slot` and `deactivate_client` (`BOOTSTRAP_PROTECTED`) to prevent a self-lockout of the sole governance+registry singleton.

---

## Client Schema

`Client` dataclass (`models.py`) — frozen, mirrors the row schema:

| Column | Type | Notes |
|--------|------|-------|
| `client_id` | str | PRIMARY KEY, slot ID |
| `display_name` | str \| None | NULL for reserved slots |
| `client_type` | str | `external` \| `internal` |
| `visible_in_ui` | bool | UI projection filter |
| `max_lines` | int \| None | output limit |
| `max_bytes` | int \| None | output limit |
| `allow_full_file` | bool | output limit |
| `grants` | `Mapping[str, Mapping[str, str]]` | read-only view of `clients.grants` JSON `{cluster: {kind: mode}}`, mode ∈ `GrantMode` (`auto`/`session`/`confirmation`); `{}` = nothing granted; unreadable → `{}` + one `mk_grants_unreadable` warning (BL-165, schema 7) |
| `worker_authorized` | bool | authz flag |
| `governance_authorized` | bool | authz flag |
| `registry_authorized` | bool | authz flag |
| `description` | str \| None | free text |
| `workspace_root` | str \| None | per-client filesystem boundary, NULL = no access |

Housekeeping columns `created_at`, `updated_at`, `updated_by` exist in the DB but are not mirrored — they are write-internal to `GovernanceTooling`.

---

## Read Surface (`MKStore`)

```python
from Gepetto.MK.governance.store import MKStore
store = MKStore(db_path)
client = store.get_client("external_1")          # → Client | None
all_clients = store.list_clients()                # → list[Client], sorted by client_id
visible_only = store.list_clients(visible_only=True)
```

Single-SELECT per lookup. No caching. Returned dataclasses are immutable snapshots — callers needing cached values must manage their own lifetime. Fail-fast on missing DB: `__init__` raises `FileNotFoundError` with a recovery hint pointing at the persistence CLI bootstrap.

---

## Write Surface (`GovernanceTooling`)

Sole writer for `governance.db` (single-writer invariant, KR-15). Every mutation goes through the per-field setters, `clear_slot`, or the BL-062 topology writers `create_client` (atomic row + bindings) / `deactivate_client` (soft-delete):

```python
from Gepetto.MK.governance.tooling import GovernanceTooling
t = GovernanceTooling(db_path)

t.set_display_name(slot, name_or_None, actor="op")
t.set_workspace_root(slot, root_or_None, actor="op")
t.set_grant(slot, cluster, kind, mode, actor="op")      # mode: GrantMode | "auto"/"session"/"confirmation"
t.revoke_grant(slot, cluster, kind, actor="op")         # -> bool (False = nothing to revoke)
t.set_limits(slot, max_lines=int|None, max_bytes=int|None, allow_full_file=bool|None, actor="op")
t.set_authz_flag(slot, flag_name, value, actor="op")
t.clear_slot(slot, actor="op")
```

Constraints:

- `actor` is mandatory on every call. Empty or whitespace-only → `ValueError`.
- `set_display_name(slot, None, ...)` clears the name; empty/whitespace string → `ValueError`.
- `set_workspace_root(slot, None, ...)` clears the boundary; empty/whitespace string → `ValueError`.
- `set_grant` / `revoke_grant`: `cluster` and `kind` are opaque non-empty, unpadded strings; `mode` must be a `GrantMode`; every client's grants are revocable, `internal_0` included (BL-165 v1.2 — its bootstrap protection is `governance_authorized`/`registry_authorized`); a cluster left without kinds is dropped.
- `create_client` and `clear_slot` write the R3 default grants `{"file_access":{"read":"session","write":"confirmation"}}` explicitly; a row written any other way keeps the column default `{}`.
- `set_limits` requires at least one of three kwargs non-None; negative `max_lines`/`max_bytes` → `ValueError`.
- `set_authz_flag` flag must be one of `worker_authorized`, `governance_authorized`, `registry_authorized`.
- `clear_slot` resets occupant data to seed defaults; preserves structural columns (`client_type`, `visible_in_ui`, authz flags). `internal_0` is rejected.
- Every setter records `updated_at = datetime('now')` and `updated_by = actor` atomically.

Single-statement UPDATEs use SQLite autocommit (via `connect_write`). No explicit transaction control.

---

## Operator CLI

```powershell
python -m Gepetto.MK.governance client list [--visible-only]
python -m Gepetto.MK.governance client show <slot>
python -m Gepetto.MK.governance client set-name     <slot> (<n>|--clear)  [--actor NAME]
python -m Gepetto.MK.governance client set-grant    <slot> --cluster ID --kind KIND --mode auto|session|confirmation  [--actor NAME]
python -m Gepetto.MK.governance client revoke-grant <slot> --cluster ID --kind KIND  [--actor NAME]
python -m Gepetto.MK.governance client set-limits   <slot> [--max-lines N] [--max-bytes N] [--allow-full-file on|off]  [--actor NAME]
python -m Gepetto.MK.governance client set-authz    <slot> <flag> <on|off>  [--actor NAME]
python -m Gepetto.MK.governance client clear        <slot>  [--actor NAME]
python -m Gepetto.MK.governance inspect-schema      [--table NAME]
python -m Gepetto.MK.governance apply-topology      [--check] [--reset-grants] [--topology-path P] [--manifest-path P]
```

`set-authz` accepts short flag names: `worker`, `governance`, `registry`. Mapped to DB column names internally.

Global `--db-path PATH` override (default: `DEFAULT_DB_REGISTRY["governance"].db_path` = `<state root>/governance/governance.db` — productive `D:\Gepetto_State\governance\governance.db`, dev lane `<BundleRoot>/var/data/governance/governance.db`; BL-162 AP-1a — no module derives its own path).

### Provisioning: `apply-topology` (stages 2+3 of the recovery chain)

Applies `client_topology.local.json` — from the instance dir when `GEPETTO_INSTANCE_DIR` is set (productive: `D:\Gepetto_Prod\instance\client_topology.local.json`), else `MK/governance/config/` (dev lane; `topology_local.resolve_topology_path()`; the tracked template always stays in `config/`) — (create missing clients, replace bindings, set `workspace_root`), then `authz_manifest.json` — the only grant step. `authz_manifest.json` is provisioning intent; `governance.db` is the runtime truth and the manifest is never read at runtime.

Grant targets are classified **before any write** (F165-01, `topology_apply.apply_topology`):

| Target state | Grants |
|---|---|
| absent (row created by this run) | manifest grants written |
| reserved (`display_name IS NULL`) | manifest grants written |
| occupied | **kept** — operator grants are never overwritten |

`--reset-grants` re-provisions every manifest role, occupied ones included, and prints one audit line (old → new grants) per overwritten client. `--check` is read-only: template-only marker, declared roster, and the target classification with its intents.

Exit codes: `0` success, `1` operational failure, `2` argparse or handler-level usage error.

---

## Deprecated Operator Subcommands

Two subcommands are one-shot helpers whose source state has already been consumed in production. Both are scheduled for removal via BL-053 Phase III:

| Subcommand | Purpose | Status |
|------------|---------|--------|
| `migrate-from-yaml` | One-shot YAML/access.db import (legacy `clients.yaml` consumed 2026-04-26) | Source retired; code path lives only for archaeology and is non-functional against current state |
| `pre-fill-workspace-root-bl051` | One-shot pre-fill of `workspace_root` from legacy `service.yaml.workspace.root` | Idempotent re-runs produce empty plans; live system already pre-filled |

These commands appear in `--help` but are not expected to be invoked again. Removal happens with two separate Phase III BLs (cascade: function + internal helpers + CLI subcommand + test file).

---

## Schema Migrations

`governance.db` ships with seven migrations under `migrations/`:

| File | Effect |
|------|--------|
| `001_initial_schema.sql` | Create `clients` table with the original column set |
| `002_add_policy_role.sql` | Add `policy_role` column with `internal_0='admin'` backfill |
| `003_bl051_add_workspace_root.sql` | Add `workspace_root` column (all NULL) |
| `004_bl051_drop_policy_role.sql` | Drop `policy_role` column (zone-policy retired) |
| `005_bl05w_drop_active_profile_id.sql` | Drop `active_profile_id` column (static binding retired) |
| `006_bl062_client_topology_and_bindings.sql` | `clients` rebuild (drop `ollama_authorized` + `allow_full_file`, add `client_kind`, 0/1 checks on the authz flags) and the new `client_bindings` table |
| `007_client_grants.sql` | BL-165: add `clients.grants` (JSON `{cluster: {kind: mode}}`), backfill it from the two auto-approve flags (`read`: auto/session, `write`: auto/confirmation), drop the flags |

Expected governance version: 7. A schema-6 install is `needs_migration` until the operator runs `python -m Gepetto.persistence migrate up --db governance` (cutover; snapshot first).

Migrations are linear, no down-migrations. Runner is `Gepetto.persistence.runner.MigrationRunner` (see Persistence FS).

Seed: `seeds/001_all_slots.sql` creates all 7 slots with structural defaults plus `internal_0.display_name='Gepetto_UI'` and admin authz flags.

---

## Test Fabric

`testing.make_test_governance_db(tmp_path, activate=[...], default_workspace_root=...)` builds an ephemeral schema-7 `governance.db` for fixture use (the real `migrations/` directory). Consumes the canonical `MigrationRunner` + `apply_seeds`; no parallel migration logic. Slot activation runs through the real `GovernanceTooling` setters.

`SlotActivation` dataclass packs the activation kwargs:

```python
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation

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

**Requires:** `Gepetto.persistence` (MigrationRunner, apply_seeds, connect_read, connect_write), `pyyaml` (only for the deprecated `migrate-from-yaml` and `pre-fill-workspace-root-bl051` paths).
**Used By:**
- `Gepetto/EC/file_service/` — S1 `/ops/clients` HTTP handler uses `GovernanceTooling`
- `Gepetto/EC/router/` — Router consumers use `MKStore` for read paths
- `Gepetto/M2/` — M² Governance Service composes MK reads/writes; the capability gate (`M2/policy/capability_gate.py`, see `M2/policy/FACT_SHEET.md`) decides every governed call from `Client.grants`
- Test fixtures across the repo use `testing.make_test_governance_db`

---

## Gotchas

- **`workspace_root IS NULL`** means "no boundary assigned"; the M² capability gate's precheck denies every call of such a client `no_workspace_assigned` (`M2/policy/capability_gate.py`). NULL is the safe default, not "unrestricted".
- **`clear_slot` resets `workspace_root` to NULL** — re-populated slots do not inherit prior occupant's filesystem root.
- **`internal_0` is locked against `clear_slot`** — privileged identity must not end up in a half-empty state. Use individual setters for targeted changes.
- **`migrate-from-yaml` and `pre-fill-workspace-root-bl051`** are operator-visible in `--help` but functionally retired. See "Deprecated Operator Subcommands" above.
- **`pyyaml` dependency** is currently transitive (carried by EC/file_service). It is used only by the two deprecated paths plus `migrate_from_yaml`'s YAML parser.

---

## Test

```powershell
cd <lane root>
.\.venv\Scripts\python.exe -m pytest Gepetto\MK\governance\tests -v
```
