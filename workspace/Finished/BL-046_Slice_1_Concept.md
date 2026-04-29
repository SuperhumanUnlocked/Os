# BL-046 Slice 1 — MK Governance DB + Client Migration

**Concept Version:** v0.6.0 (three-dimensional client model — `policy_role` introduced)
**Date:** 2026-04-24 (v0.6.0 update)
**Author:** Claude (for Mirko)
**Supersedes:** v0.5.3 (A-7 UI findings applied), v0.5.2 (A-6 execution lock), v0.5.1 (seed/migrate execution clarifications), v0.5 (seed/migrate split left ambiguous), v0.4 (over-corrected to M²-endpoint), v0.3 (Triangle round 1 integrated), v0.2 (slot indirection), v0.1 (initial)
**Related:** `BL-046_Charter.md` v0.7.1 (minor amendment — `policy_role` column)

**Critical change in v0.5 vs. v0.4:** The S1 `/ops/clients/{id}` endpoint **stays**. It gets re-pointed internally from `access.db.client_settings` to `GovernanceTooling` against `governance.db`. No new M² endpoint, no UI rewiring, no CLI exile. This is a data migration, not a workflow redesign.

Why v0.5: Triangle round 1 argued S1 writes to governance data violate the Charter. That argument treated the existing UI → S1 → access.db path as if it were new, when it has been the established UI admin flow since WP-3.3b. Slice 1 migrates the *storage backend*, not the *user-facing workflow*. Variant C (minimal change) is the honest answer.

**Changes v0.4 → v0.5:**
- `/mk/clients/{slot}` endpoint in M² removed
- S1 `/ops/clients/{id}` retained; internal writes route through `GovernanceTooling`
- UI migration reduced to header string substitution (no new endpoint calls)
- Risk "M² new attack surface" removed
- Charter amendment reduced accordingly: §5.2 and KR-17 no longer touched
- **AP structure reorganized into 5 explicit phases (A–E), 19 APs, each AP a single thematic commit**

**Changes v0.5 → v0.5.1 (execution clarifications, no architectural change):**
- §3.6 rewritten: explicit seed / `migrate-from-yaml` split with a concrete per-slot seed-values table
- §3.1 table column semantics clarified: `display_name` shows the end-state after Slice 1; structural columns show seed values directly
- `internal_0.registry_authorized = 1` added to seed mandate (Charter v0.7 §3.3 compliance; v0.5 §3.6 omitted it)
- `internal_0.display_name = "Gepetto_UI"` added to seed (Bootstrap-Admin identity consistency)
- §9 / §10 mismatch resolved: `test_slots.py` is officially delivered in A-2, not A-1
- A-6 note added: idempotent handling required for `internal_0.display_name`

**Changes v0.5.1 → v0.5.2 (A-6 design lock, no architectural change):**
- §3.6 Idempotency note expanded into concrete guard specification (`display_name IS NOT NULL` check on `external_1`, `external_2`, `internal_2`; `internal_0` excluded).
- §3.9 `migrate_from_yaml` signature updated: `client_settings_db` → `access_db`, `force` parameter removed, `dry_run` added; path-resolution semantics documented.
- `clients.yaml` gains a `display_name:` field per client; §3.9 behavior documents the source (required for migration-populated slots; seed value wins for `internal_0`).
- §7 risk-mitigation for "migrate against populated DB" rewritten: occupied-slot guard replaces `--force` mechanism.
- §9 A-6 description cosmetic fix: `client_settings.db` → `access.db.client_settings`.

**Changes v0.5.2 → v0.5.3 (A-7 UI IST-scan findings, no architectural change):**
- §2.2 UI row rewritten: primary migration point is `config.js` (not `access-client.js`). Header is `X-Client-Id` (not `X-Access-Client-Id`), set in `api-client.js:23` and derived from `GEPETTO_CONFIG.clientId`.
- §3.14 migration table expanded into concrete per-file site list per A-7 findings: `config.js` (primary), three service clients (fallback literals), `governance-panel.js` (`getClientType()` helper — Option A/B decision to be locked before C-5).
- §3.15 site count split: C-4 backend ~13 sites, C-5 UI 5 code sites (per A-7 Addendum). JSDoc examples are optional polish.
- Reference to A-7 Addendum (`workspace/BL-046_Slice_1_A7_UI_IST_Scan.md`) added as canonical C-5 checklist.

**Changes v0.5.3 → v0.6.0 (C-1 IST-scan discovered `zones.yaml` 3-way vs. MKStore 2-way taxonomy mismatch; resolved by making zone-policy classification explicit data — Charter v0.7.1 amendment):**
- `policy_role ∈ {external, local_remote, admin}` added as new nullable column on `clients`, orthogonal to `client_type`. Three orthogonal dimensions (origin/locality, policy-role, authz-flags) replace the pre-BL-046 conflation.
- §1.3 Charter reference bumped to v0.7.1; `policy_role` amendment noted.
- §3.1 slot allocation table: new `policy_role` column.
- §3.5 schema: **Migration 002** specification added (ALTER TABLE ADD COLUMN + seed `internal_0.policy_role = 'admin'`).
- §3.6 seed tables updated: `policy_role` enters the seed/migrate split (`internal_0` = `'admin'` via Migration 002; `external_1/2`, `internal_2` via migrate-from-yaml).
- §3.7 YAML migration mapping: YAML `type` field migrates to `policy_role` (not `client_type`); `client_type` derived from slot category.
- §3.8 `MKStore.Client`: `policy_role: Optional[str]` field added.
- §3.9 `GovernanceTooling`: `set_policy_role` setter added; `migrate_from_yaml` extended. `clear_slot` intentionally does NOT reset `policy_role` — `policy_role` is structural slot truth (like `client_type`), not occupant data, so a cleared slot preserves its zone-policy classification and only `set_policy_role` (or Migration 002) ever writes it.
- §3.10 CLI: `client set-policy-role <slot> <role>` subcommand; `list/show` output extended.
- §3.12 PolicyEngine refactor: zone lookup key is `client.policy_role` (not `client.client_type`); NULL `policy_role` → deny.
- §5 affected files: Migration 002 SQL file added under "New".
- §9 implementation order: new **AP A-8** inserted between A-7 and Phase B; Phase B split into B-1a (live done), B-1b (live done), B-1c (re-run after A-8).
- §10 testing: `test_policy_role.py` + extensions to existing A-3/A-4/A-5/A-6 test modules; smoke step 2 verifies `policy_role` values.
- Appendix A: KR-12 wording updated; orthogonality compliance entry added.

---

## 1. Context

### 1.1 Core Idea — Slot-Based Indirection (unchanged from v0.4)

Fixed slot identifiers in code; real names live as `display_name` in the DB. Swapping real-world clients is a one-row DB edit.

| Layer | Values |
|---|---|
| Code (hardcoded) | `external_1`, `external_2`, `external_3`, `internal_0`, `internal_1`, `internal_2`, `internal_3` |
| DB (`display_name`) | `Claude`, `ChatGPT`, `Gemini`, `Gepetto_UI`, `ProArt`, `Spark`, NULL |

### 1.2 Slice Scope

| In | Out |
|---|---|
| 7-slot `clients` table in `MK/governance.db` | ACL enforcement in M² (no consumer yet) |
| `MKStore` (read lib), `GovernanceTooling` (write lib), `governance.cli` | Profile-domain changes (Slice 2) |
| **`PolicyEngine` refactor** to consume `MKStore` directly (no bridge) | Assessment/Spark split (Phase 4.1) |
| **S1 `/ops/clients/{id}` retained, internally rewired** to `GovernanceTooling` | Governance-Panel-UI feature expansion |
| UI header migration (`gepetto_ui` → `internal_0`) — that's all UI-side | New M² governance endpoints |
| Hardcoded-identity migration (~18 call sites) | `zones.yaml`, `worker_*.yaml` |
| `clients.yaml` + `access.db.client_settings` deleted **after** D-2 full-stack smoke passes | |

### 1.3 Charter Reference

Aligned with Charter v0.7.1 (minor amendment for `policy_role`). Relevant amendment content:

- §2 HTTP-reader clause rewritten — in-process library reads permitted (v0.7)
- §3.3 Slot-based `client_id` + `active_profile_id` column (v0.7)
- §3.3 `policy_role` column + three orthogonal dimensions clarified (v0.7.1)
- §4/§5.4/§6/KR-12 ACL-language purged + `policy_role` wording (v0.7, v0.7.1)
- KR-13 clarified — slot IDs are permitted hardcodes, real names never (v0.7)

**Amendments do NOT touch §5.2 or KR-17.** Governance acts remain "never via M², never via UI frontend." The S1 `/ops/clients/{id}` path is pre-existing (WP-3.3b), not introduced by Slice 1.

---

## 2. IST Analysis (Summary)

### 2.1 Three Sources of Client Data Today

| Source | Fields | Writer | Reader |
|---|---|---|---|
| `MK/policies/clients.yaml` | `client_id`, `type`, `limits.*`, `confirmation.*` | Manual text edit | S1 startup + reload |
| `access.db.client_settings` | `read/write_auto_approve` overrides | S1 `/ops/clients/{id}` HTTP (called by UI) + YAML seed | S1 fallback chain |
| Python constants | 4 literal client IDs | Developer | Worker Bee, Assessment, M² defaults, tests, UI |

### 2.2 Hardcoded Identities Requiring Migration (~18 sites)

| Location | Today | Target |
|---|---|---|
| `EC/workerbee/worker_loop.py` | `"spark_llm"` | `"internal_2"` |
| `Epoptis/assessment/config.py` | `"spark_llm"` | `"internal_2"` |
| `M2/policy/governance_bundle.py` default | `"spark_llm"` | `"internal_2"` |
| `M2/policy/worker_policy.py` default | `"spark_llm"` | `"internal_2"` |
| `EC/ui/config.js` (primary) + 3 service-client fallback literals (`heavy-client.js`, `m2-client.js`, `router-client.js`) + `governance-panel.js` helper | `"gepetto_ui"` | `"internal_0"` (see A-7 Addendum for exact lines) |
| S1 tests, Worker Bee e2e tests, M² tests | 4 literal names | 4 slot IDs |

### 2.3 Consumer Map After Slice 1

| Consumer | Decision | Today | After Slice 1 |
|---|---|---|---|
| S1 Access Service | Auto-approve read/write? | YAML → `client_settings` fallback | `MKStore.get_client(slot).read/write_auto_approve` (1 SELECT) |
| S1 Access Service | `GET /ops/clients` list | reads `client_settings` + yaml | `MKStore.list_clients()` → DTOs |
| S1 Access Service | `PUT /ops/clients/{id}` write | writes `client_settings` | calls `GovernanceTooling.set_approval(slot, ...)` |
| M² PolicyEngine | Zone × client-type × action decision | Dict snapshot at startup | `MKStore.get_client(slot)` per request |
| M² Router | Governance bundle | Hardcoded `"spark_llm"` default | Slot from context (still `"internal_2"` fallback for Phase 4.1 compat) |

**The UI-facing URL (`/ops/clients/*`) does not change.** Only the internal implementation changes.

---

## 3. Design

### 3.1 Slot Allocation

| Slot | Initial `display_name` | `client_type` | `policy_role` | `visible_in_ui` | `governance_authorized` | `worker_authorized` | Notes |
|---|---|---|---|---|---|---|---|
| `external_1` | `Claude` | external | external | 1 | 0 | 0 | Was `claude_desktop` |
| `external_2` | `ChatGPT` | external | external | 1 | 0 | 0 | Was `chatgpt_desktop` |
| `external_3` | NULL | external | NULL | 0 | 0 | 0 | Reserved (Gemini) |
| `internal_0` | `Gepetto_UI` | internal | **admin** | 0 | **1** | **1** | UI/admin; Governance + Registry Tooling operator |
| `internal_1` | NULL | internal | NULL | 1 | 0 | 0 | Reserved (ProArt) |
| `internal_2` | `Spark` | internal | local_remote | 1 | 0 | 1 | Was `spark_llm`; also Assessment Center today |
| `internal_3` | NULL | internal | NULL | 0 | 0 | 0 | Reserved |

**Column semantics (v0.6.0 update).** `display_name` and `policy_role` columns show the **end-state after Slice 1** (seed + Migration 002 + `migrate-from-yaml`). `internal_0.display_name = "Gepetto_UI"` (Seed 001) and `internal_0.policy_role = "admin"` (Migration 002) are seeded directly; the other named values are populated by `migrate-from-yaml` (A-6 / A-8-extension). Structural columns (`client_type`, `visible_in_ui`, `governance_authorized`, `worker_authorized`, and `registry_authorized` for `internal_0`) come from the seed. See §3.6 for the precise split.

### 3.2 Interface ≠ Client (unchanged)

Admin authority attaches to the authenticated client, never to a user interface. UI is transport. `internal_0.governance_authorized=1` is the authority — UI merely carries requests on its behalf.

| Scenario | Authority | Works? |
|---|---|---|
| Workbench UI (bound to `internal_0`) toggles Claude auto-write | `internal_0.governance_authorized=1` | ✓ |
| Claude Desktop (session = `external_1`) tries to toggle anything | `external_1.governance_authorized=0` | ✗ |
| Operator runs `governance.cli` on Windows host | Process is the local operator, implicit admin | ✓ |

### 3.3 Physical Layout

```
Gepetto/
├── MK/
│   ├── __init__.py                           (NEW)
│   ├── governance/
│   │   ├── __init__.py
│   │   ├── slots.py                          (SLOT constants)
│   │   ├── models.py                         (Client dataclass)
│   │   ├── store.py                          (MKStore)
│   │   ├── tooling.py                        (GovernanceTooling)
│   │   ├── cli.py + __main__.py
│   │   ├── migrations/001_initial_schema.sql
│   │   ├── seeds/001_all_slots.sql
│   │   ├── data/.gitkeep
│   │   └── tests/
│   └── policies/
│       └── (zones.yaml, worker_*.yaml — clients.yaml deleted in E-1)
```

### 3.4 `slots.py` (unchanged from v0.4)

```python
EXTERNAL_SLOTS: tuple[str, ...] = ("external_1", "external_2", "external_3")
INTERNAL_SLOTS: tuple[str, ...] = ("internal_0", "internal_1", "internal_2", "internal_3")
ALL_SLOTS: frozenset[str] = frozenset(EXTERNAL_SLOTS + INTERNAL_SLOTS)

def is_valid_slot(client_id: str) -> bool:
    return client_id in ALL_SLOTS
```

Slot validation in Python only — SQLite `CHECK IN` not usable (cannot ALTER). See v0.4 rationale.

### 3.5 Schema

**Migration 001** (delivered in A-2, committed as `b4c8ca0`):

```sql
CREATE TABLE clients (
    client_id               TEXT PRIMARY KEY,      -- validated in Python layer
    display_name            TEXT,                   -- NULL = slot empty
    client_type             TEXT NOT NULL
                            CHECK (client_type IN ('external', 'internal')),
    visible_in_ui           INTEGER NOT NULL DEFAULT 1
                            CHECK (visible_in_ui IN (0, 1)),

    active_profile_id       TEXT,                   -- Slice 2 ALTER adds FK

    max_lines               INTEGER NOT NULL DEFAULT 0,
    max_bytes               INTEGER NOT NULL DEFAULT 0,
    allow_full_file         INTEGER NOT NULL DEFAULT 0
                            CHECK (allow_full_file IN (0, 1)),

    read_auto_approve       INTEGER NOT NULL DEFAULT 0
                            CHECK (read_auto_approve IN (0, 1)),
    write_auto_approve      INTEGER NOT NULL DEFAULT 0
                            CHECK (write_auto_approve IN (0, 1)),

    ollama_authorized       INTEGER NOT NULL DEFAULT 0,
    worker_authorized       INTEGER NOT NULL DEFAULT 0,
    governance_authorized   INTEGER NOT NULL DEFAULT 0,
    registry_authorized     INTEGER NOT NULL DEFAULT 0,

    description             TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    updated_by              TEXT NOT NULL DEFAULT 'system'
);

CREATE INDEX idx_clients_visible ON clients(visible_in_ui) WHERE visible_in_ui = 1;
```

**Migration 002** (delivered in A-8): adds `policy_role` column + backfills `internal_0`. SQLite `ALTER TABLE ADD COLUMN` cannot carry a `CHECK`, so the enum is validated in the Python layer (`GovernanceTooling.set_policy_role`, `migrate_from_yaml`), consistent with the slot-ID validation pattern (§3.4).

```sql
ALTER TABLE clients ADD COLUMN policy_role TEXT;

-- Backfill the Bootstrap-Admin identity so internal_0 is fully usable
-- immediately after migration, without waiting for migrate-from-yaml.
UPDATE clients
SET policy_role = 'admin',
    updated_at  = CURRENT_TIMESTAMP,
    updated_by  = 'migration_002'
WHERE client_id = 'internal_0';
```

`policy_role` is **nullable**. NULL means "slot not occupied / no zone-policy classification". `migrate-from-yaml` (A-8 extension) populates it for `external_1`, `external_2`, `internal_2` from the YAML `type` field.

### 3.6 Seed — 7-slot structural bootstrap (revised v0.5.1)

The seed creates all 7 slot rows with their **structural slot truth**. Slice 1 defines a strict division between what the seed sets and what `migrate-from-yaml` (A-6) sets afterward:

| Seed 001 + Migration 002 set (structural) | `migrate-from-yaml` sets (mutable occupant data) |
|---|---|
| `client_id` (the 7 fixed slot IDs) | `display_name` for `external_1..3`, `internal_1..3` |
| `client_type` | `policy_role` for `external_1/2`, `internal_2` (from YAML `type`) |
| `visible_in_ui` per §3.1 | `read_auto_approve`, `write_auto_approve` |
| `governance_authorized`, `registry_authorized`, `worker_authorized`, `ollama_authorized` | `max_lines`, `max_bytes`, `allow_full_file` |
| `internal_0.display_name = "Gepetto_UI"` (Bootstrap-Admin identity, Seed 001) | `description` (if present in YAML source) |
| `internal_0.policy_role = 'admin'` (Bootstrap-Admin role, Migration 002) | updates `updated_at`, `updated_by` |
| `active_profile_id = NULL` (Slice 2 binds) | |
| `created_at`, `updated_at`, `updated_by = 'seed'` / `'migration_002'` | |

**Rationale.** Structural columns describe what a slot *is* (admin, worker, external/internal, visible) — these belong to the schema bootstrap and exist independent of whether the slot currently has an occupant. Occupant data describes what a slot *currently holds* (which real client, with which approvals) — these come from live `clients.yaml` + `client_settings.db` during A-6.

**Concrete per-slot seed values:**

| Slot | `client_type` | `display_name` | `policy_role` | `visible_in_ui` | `gov_auth` | `registry_auth` | `worker_auth` | `ollama_auth` |
|---|---|---|---|---|---|---|---|---|
| `external_1` | `external` | NULL | NULL | 1 | 0 | 0 | 0 | 0 |
| `external_2` | `external` | NULL | NULL | 1 | 0 | 0 | 0 | 0 |
| `external_3` | `external` | NULL | NULL | 0 | 0 | 0 | 0 | 0 |
| `internal_0` | `internal` | **`Gepetto_UI`** | **`admin`** | 0 | **1** | **1** | **1** | 0 |
| `internal_1` | `internal` | NULL | NULL | 1 | 0 | 0 | 0 | 0 |
| `internal_2` | `internal` | NULL | NULL | 1 | 0 | 0 | **1** | 0 |
| `internal_3` | `internal` | NULL | NULL | 0 | 0 | 0 | 0 | 0 |

`internal_0.policy_role = 'admin'` is set by Migration 002 (A-8), not by Seed 001. Other occupied slots get `policy_role` from `migrate-from-yaml` (A-8 extension, re-run in B-1c). All other columns (`active_profile_id`, `max_*`, approvals, `description`) take the schema defaults (`NULL` or `0`).

**Charter cross-reference.** The admin-identity seeding for `internal_0` — `governance_authorized = 1` and `registry_authorized = 1` — is mandated by Charter v0.7 §3.3. Seeding `internal_0.display_name = "Gepetto_UI"` in A-2 keeps that identity observable from Slice 1 onwards without waiting for A-6.

**Idempotency for A-6 (locked).** `migrate-from-yaml` is destructive by design — it writes YAML + `access.db.client_settings` values into `governance.db` unconditionally. Safety against accidental re-runs comes from an **occupied-slot guard**, not from per-UPDATE idempotency checks:

Before applying any writes, `migrate_from_yaml` queries the three migration-populated slots (`external_1`, `external_2`, `internal_2`) and aborts with `RuntimeError` if any of them has `display_name IS NOT NULL`. The abort message lists the occupied slots and instructs the operator to use `governance.cli client clear <slot>` to explicitly opt in to re-migration.

`internal_0` is **excluded** from the guard. Its `display_name = "Gepetto_UI"` is seeded directly (not migrated), so the guard would misclassify every fresh DB as "already migrated". For `internal_0`, migration updates all fields *except* `display_name` — the seed's value wins.

This design means: fresh seed → migration runs cleanly. Migrated once → second run is refused until an operator clears the relevant slots. UI has since edited an approval → same refusal; data is safe.

### 3.7 YAML Migration Mapping (v0.6.0 — `type` now migrates to `policy_role`)

**Slot mapping:** `claude_desktop → external_1`, `chatgpt_desktop → external_2`, `spark_llm → internal_2`, `gepetto_ui → internal_0`.

**Field mapping:**

| YAML field | DB column | Notes |
|---|---|---|
| `type` (`'external' \| 'local_remote' \| 'admin'`) | `policy_role` | 1:1. Does NOT go into `client_type`. |
| `display_name` | `display_name` | Required for `external_1/2`, `internal_2`. Ignored for `internal_0` (seed wins). |
| `description` | `description` | Optional. |
| `confirmation.read` (`auto`/`always`/`require`) | `read_auto_approve` | `auto` → 1, else 0. |
| `confirmation.write \| append \| edit \| delete` | `write_auto_approve` | Any `auto` → 1, else 0. |
| `limits.max_lines`, `max_bytes`, `allow_full_file` | same names | Direct copy. |

`client_type` is **not** read from YAML — it is already seeded from slot category (external_* → 'external', internal_* → 'internal'). Migration does not touch `client_type`.

Values merged from `clients.yaml` + `access.db.client_settings` (DB-wins for `read/write_auto_approve` only). Idempotency via DB-state guard (§3.6), no marker file.

**For `internal_0`:** `display_name` and `policy_role` are seed/Migration-002-owned (not overwritten). All other fields (`description`, approvals, limits) migrate from YAML as for the other slots.

### 3.8 `MKStore` — Read API (v0.6.0 — `policy_role` field added)

```python
@dataclass(frozen=True)
class Client:
    client_id: str
    display_name: Optional[str]
    client_type: str                      # 'external' | 'internal'
    policy_role: Optional[str]            # 'external' | 'local_remote' | 'admin' | None
    visible_in_ui: bool
    active_profile_id: Optional[str]
    max_lines: Optional[int]
    max_bytes: Optional[int]
    allow_full_file: bool
    read_auto_approve: bool
    write_auto_approve: bool
    ollama_authorized: bool
    worker_authorized: bool
    governance_authorized: bool
    registry_authorized: bool
    description: Optional[str]


class MKStore:
    def __init__(self, db_path: Path): ...
    def get_client(self, client_id: str) -> Optional[Client]: ...
    def list_clients(self, *, visible_only: bool = False) -> list[Client]: ...
```

No `legacy_clients_dict()`. Typed API for all consumers.

### 3.9 `GovernanceTooling` — Write API (v0.6.0 — `set_policy_role` added)

```python
POLICY_ROLES = frozenset(("external", "local_remote", "admin"))

class GovernanceTooling:
    def __init__(self, db_path: Path): ...
    def set_display_name(self, slot: str, name: Optional[str]) -> None: ...
    def set_policy_role(self, slot: str, role: Optional[str]) -> None: ...   # NEW (A-8)
    def set_approval(self, slot: str, *, read: bool | None = None, write: bool | None = None) -> None: ...
    def set_active_profile(self, slot: str, profile_id: Optional[str]) -> None: ...
    def set_limits(self, slot: str, *, max_lines: int | None = None, max_bytes: int | None = None, allow_full_file: bool | None = None) -> None: ...
    def set_authz_flag(self, slot: str, flag: str, value: bool) -> None: ...
    def clear_slot(self, slot: str) -> None: ...
    def migrate_from_yaml(self, yaml_path: Path, *, access_db: Path | None = None, dry_run: bool = False, actor: str = "migration") -> dict: ...
```

`set_policy_role` validates `role ∈ POLICY_ROLES ∪ {None}` (Python-layer enum check). `clear_slot` is **not** extended — it preserves `policy_role` alongside the other structural columns (`client_type`, `visible_in_ui`, authz flags). Rationale: `policy_role` is structural slot truth, not occupant data. A cleared `internal_2` remains `local_remote`; a cleared `external_1` remains `external` — the re-migration in B-1c confirms rather than restores these values. `internal_0` stays protected — `clear_slot` refuses `internal_0` entirely (consistent with existing `display_name` protection for the Bootstrap-Admin identity).

Called by: governance CLI (operator), S1 `/ops/clients/{id}` handler (UI-triggered), migration CLI.

**Single-writer invariant holds:** no code path writes SQL to `governance.db` directly — everything goes through `GovernanceTooling`.

**`migrate_from_yaml` behavior (v0.5.2 lock).**

- `yaml_path` (required): path to `clients.yaml`. Missing file → `FileNotFoundError`.
- `access_db` (optional): path to S1's `access.db`. If `None`, YAML-only migration (library-level escape hatch for unit tests); the CLI never passes `None`. If the path is provided but the file is missing, or the file exists but lacks the `client_settings` table, migration aborts with `FileNotFoundError` / `RuntimeError` respectively — no silent fallback. This preserves UI-driven overrides that live in `client_settings` but not in YAML.
- `dry_run`: when `True`, the method computes the full plan (including guard check), returns it as a dict, and writes nothing to `governance.db`.
- Confirmation value parser: accepts `auto`, `always`, `require`; any other value raises `ValueError`.
- `display_name` source: read from the YAML `display_name` field per client. Required for every migration-populated slot (`external_1`, `external_2`, `internal_2`); missing, empty, or non-string values raise `ValueError`. For `internal_0`, any YAML-supplied `display_name` is silently ignored — the seed value `"Gepetto_UI"` wins (Q10).
- `policy_role` source (A-8 extension): read from the YAML `type` field per client. Must be in `POLICY_ROLES`; invalid values raise `ValueError`. Required for `external_1`, `external_2`, `internal_2`. For `internal_0`, any YAML-supplied `type` is silently ignored — Migration 002's seed value `'admin'` wins (same principle as `display_name`).
- YAML client-key mapping is hardcoded (not configurable): `claude_desktop → external_1`, `chatgpt_desktop → external_2`, `spark_llm → internal_2`, `gepetto_ui → internal_0`. An unknown top-level YAML key raises `ValueError`.
- Transaction model: all updates for all four slots happen inside a single explicit `BEGIN IMMEDIATE` / `COMMIT` block. This is a deliberate exception to the "Setter methods wrap autocommit" pattern used elsewhere in `GovernanceTooling`, justified by the atomicity requirement (the four YAML clients must land as a unit or not at all). Documented in the method's docstring and the A-6 commit message.

### 3.10 CLI Surface (v0.6.0 — `set-policy-role` added)

Standard subcommands: `client list/show/set-name/set-policy-role/set-approval/set-profile/set-limits/set-authz/clear`, `migrate-from-yaml`.

`client show` output includes `policy_role`. `client list` output adds `role=<value>` token.

### 3.11 Persistence CLI Integration (unchanged)

Add `"governance"` DbSpec. Operator lifecycle: `migrate up --db governance` → `seed --db governance` → `governance.cli migrate-from-yaml`.

### 3.12 PolicyEngine Refactor

**Signature change:** takes `MKStore` instead of `dict`. Typed attribute access replaces dict-gets. **Zone lookup uses `client.policy_role`**, not `client.client_type` — they are orthogonal dimensions (Charter v0.7.1 §3.3). `zones.yaml` unchanged; its existing keys (`external`, `local_remote`, `admin`) map 1:1 to `policy_role`.

```python
# M2/policy/policy_engine.py
from Gepetto.MK.governance.store import MKStore

class PolicyEngine:
    def __init__(self, zones: list, mk_store: MKStore, workspace_root: str):
        self._zones = sorted(zones, key=...)
        self._mk_store = mk_store

    def evaluate(self, client_id: str, action: str, path: str) -> str:
        client = self._mk_store.get_client(client_id)
        if client is None:
            return "deny"                 # unknown client
        if client.policy_role is None:
            return "deny"                 # slot not occupied / unclassified
        # Zone lookup uses client.policy_role (not client.client_type)
        # Approval checks use client.read_auto_approve / client.write_auto_approve
        ...
```

**NULL `policy_role` → deny.** Occupying a slot via CLI or `migrate-from-yaml` always sets `policy_role`. A row with NULL `policy_role` is either a reserved slot (Seed 001 default) or a slot that has been explicitly cleared; in both cases, deny is safe.

**5-way → 2-way confirmation collapse:**

| Old policy path | New policy path |
|---|---|
| `confirmation.read == 'auto'` | `client.read_auto_approve == True` |
| `confirmation.read == 'always' / 'require'` | `client.read_auto_approve == False` |
| `confirmation.write / append / edit / delete == 'auto'` | `client.write_auto_approve == True` |
| `confirmation.write / append / edit / delete == 'always' / 'require'` | `client.write_auto_approve == False` |
| `confirmation.* == 'never'` | Deprecated; never used in live YAML; removed. |

All `M2/policy/tests/test_policy_engine.py` tests rewritten with MKStore fixture.

### 3.13 S1 Access Service Rewire

**Two parallel changes in S1, delivered as C-2 and C-3:**

**(a) Config/policy-engine rewire (C-2):**

```python
# REMOVED: self._load_yaml('clients.yaml', ...), self._init_client_settings(), fallback chains
# NEW:
from Gepetto.MK.governance.store import MKStore
self.mk_store = MKStore(mk_db_path)
self.policy_engine = PolicyEngine(self.zones_config['zones'], self.mk_store, str(self.workspace_root))
```

**(b) `/ops/clients/*` handler internals (C-3):**

```python
# Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py
# Endpoint URLs unchanged. Internal implementation swapped.

from Gepetto.MK.governance.tooling import GovernanceTooling

@router.get("")
async def list_clients(request: Request):
    # Old: read access.db.client_settings
    # New: read via MKStore
    clients = request.app.state.mk_store.list_clients()
    return JSONResponse([_to_dto(c) for c in clients])

@router.put("/{client_id}")
async def update_client(client_id: str, body: UpdateClientSettingsRequest, request: Request):
    # client_id is now a slot ID (external_1, internal_2, ...)
    # Authz still via extract_and_validate_ops_client (unchanged)
    request.app.state.governance_tooling.set_approval(
        slot=client_id,
        read=body.read_auto_approve,
        write=body.write_auto_approve,
    )
    return JSONResponse({"status": "ok"})
```

**The URL stays `/ops/clients/{id}`. The UI stays untouched apart from slot-ID adoption. The internal storage swaps from `access.db.client_settings` to `governance.db` via `GovernanceTooling`.**

**Authz check:** the existing `extract_and_validate_ops_client` guard is preserved. It already validates that the caller is permitted to invoke `/ops/*`. In Slice 1 we extend the check to also require the caller's `governance_authorized` flag (= 1 for `internal_0`, = 0 for everyone else). This is a 2-line addition, not a new mechanism.

### 3.14 UI (S3) Migration — minimal

The UI already calls `GET /ops/clients` and `PUT /ops/clients/{id}` today. That does not change.

**What changes** (full list in A-7 Addendum, `workspace/BL-046_Slice_1_A7_UI_IST_Scan.md`):

| File | Change |
|---|---|
| `Gepetto/EC/ui/config.js` (line 8) | `clientId: "gepetto_ui"` → `"internal_0"`. Single authoritative source. Header `X-Client-Id` (set in `api-client.js:23`, value = `this.clientId`) flows through correctly — no source change needed in `api-client.js`. |
| `Gepetto/EC/ui/js/services/heavy-client.js`, `m2-client.js`, `router-client.js` | Fallback literals `\|\| "gepetto_ui"` → `\|\| "internal_0"`. Defense-in-depth only, reached if `GEPETTO_CONFIG.clientId` is missing. |
| `Gepetto/EC/ui/js/panels/governance-panel.js` (lines 607–614) | Legacy-ID mapping in `getClientType()` helper. Option A: mechanical slot-ID swap. Option B (recommended, per A-7): remove helper, read `client_type` from `/ops/clients` DTO (single source of truth). Locked before C-5. |
| UI display list | Consumes `display_name` from `GET /ops/clients` response (DTOs include it). For empty slots (no `display_name`), UI either hides or shows "(empty)" |
| UI identifiers used in PUT requests | Use slot IDs (e.g. `PUT /ops/clients/external_1`) instead of `claude_desktop`. The UI gets the slot from the GET response, so this is mostly transparent |

**No new endpoint calls. No new auth flow. No new state.**

### 3.15 Hardcoded-Identity Migration

Mechanical string replacement in C-4 (backend, ~13 sites per §2.2) + C-5 (UI, 5 code sites per A-7 Addendum; 3 JSDoc examples are optional polish). Grep-gate in D-1.

---

## 4. Decisions Recorded

### From Mirko

| Decision | Outcome |
|---|---|
| External vs. internal approval defaults? | No split. All slots default 0/0; migration populates from YAML. |
| `internal_0.worker_authorized`? | 1. Admin can command workers. |
| `internal_2` conflation (Spark + Assessment)? | Time-boxed; Phase 4.1 resolves. |
| `clients.yaml` + `client_settings` destruction timing? | E-1, **after** D-2 smoke passes. |
| UI admin path — keep existing S1 `/ops/clients/*` or build new? | **Keep existing.** Minimal change. The URL stays, internals swap. |

### From Triangle (rounds 1 + 2)

| Decision | Outcome |
|---|---|
| `PolicyEngine` bridge vs. refactor? | Refactor. Mirko's no-bridge principle. |
| Charter §2 HTTP clarification timing? | Before Slice 1 — in Charter v0.7 amendment. |
| `active_profile_id` vs. `client_profile_acl`? | `active_profile_id` column. Charter v0.7 codifies. |
| Governance HTTP writes path? | **S1 `/ops/clients/{id}` (unchanged path), internal GovernanceTooling call.** No new M² endpoint. |
| SQL `CHECK IN` on `client_id`? | Removed. Python-only slot validation. |
| UI (S3) migration scope? | **Minimal** — header string + slot IDs. No new endpoint calls. |

---

## 5. Affected Files

### New

| Path | Purpose |
|---|---|
| `Gepetto/MK/__init__.py` | Package marker |
| `Gepetto/MK/governance/__init__.py`, `slots.py`, `models.py`, `store.py`, `tooling.py`, `cli.py`, `__main__.py` | Library + CLI |
| `Gepetto/MK/governance/migrations/001_initial_schema.sql` | Schema |
| `Gepetto/MK/governance/migrations/002_add_policy_role.sql` | ALTER TABLE + `internal_0` backfill (A-8) |
| `Gepetto/MK/governance/seeds/001_all_slots.sql` | Seed |
| `Gepetto/MK/governance/data/.gitkeep` | Dir marker |
| `Gepetto/MK/governance/tests/*` | Unit + integration tests |
| `workspace/FACT_SHEET_MK_Governance.md` | Component fact sheet |

### Modified

| Path | Change |
|---|---|
| `Gepetto/persistence/cli.py` + tests | Add `governance` DbSpec |
| `Gepetto/EC/file_service/access_service.py` | YAML/client_settings load removed; MKStore wired |
| `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` | GET delegates to `MKStore`; PUT delegates to `GovernanceTooling`; added `governance_authorized` authz check |
| `Gepetto/EC/file_service/tests/*` | MKStore/GovernanceTooling fixtures; slot IDs |
| `Gepetto/M2/policy/policy_engine.py` | Refactor to `MKStore` consumer |
| `Gepetto/M2/policy/tests/test_policy_engine.py` | MKStore fixture |
| `Gepetto/M2/policy/governance_bundle.py` + `worker_policy.py` | `"spark_llm"` → `"internal_2"` default |
| `Gepetto/EC/workerbee/worker_loop.py` + e2e tests | `"spark_llm"` → `"internal_2"` |
| `Gepetto/Epoptis/assessment/config.py` | `"spark_llm"` → `"internal_2"` |
| `Gepetto/EC/ui/js/services/access-client.js` | Header `gepetto_ui` → `internal_0` |
| `.gitignore` | `Gepetto/MK/governance/data/*.db` |
| `workspace/master.md` | §3, §4, §6 updates |

### Deleted (E-1, after D-2 smoke pass)

| Path | Action |
|---|---|
| `Gepetto/MK/policies/clients.yaml` | Delete file |
| `access.db.client_settings` | `DROP TABLE` migration in S1's access.db |

---

## 6. Dependencies

| Dep | Status |
|---|---|
| Slice 0 persistence framework | ✓ delivered v1.51.0 |
| Charter v0.7 amendment | **Pending Mirko approval** before A-0 |

---

## 7. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Test suite regressions during Phase C | High | Medium | Expected — planned downtime. D-2 smoke is gate. |
| `migrate-from-yaml` run against already-populated DB | Low | High | Occupied-slot guard (see §3.6): aborts if `external_1/2` or `internal_2` have `display_name IS NOT NULL`. Operator uses `client clear <slot>` to explicitly opt in to re-migration. No `--force` flag. |
| Rollback needed after D-2 failure | Low | High | `clients.yaml` + `client_settings` preserved until E-1 — rollback = `git checkout master`, live state intact |
| `internal_2` conflation bug | Medium | Low | Time-boxed to Phase 4.1 |
| Slot-ID mismatch between UI and backend | Medium | Medium | C-5 includes UI header update; D-2 smoke verifies round-trip |

---

## 8. Fallback / Rollback

| State | Rollback |
|---|---|
| Phase A (infrastructure, `governance.db` empty/absent on master) | `git checkout master` — no live impact |
| B-1 complete (DB populated, not yet consumed) | `git checkout master` — DB file unread by master code |
| Phase C (downtime window, consumers being rewired) | `git checkout master` — YAML + `client_settings` still authoritative on master |
| D-2 smoke fails | Debug on branch; if >24h, `git checkout master` |
| E-1 executed | **Point of no return within branch.** Recovery requires Git history for YAML restore. |

---

## 9. Implementation Order — 5 Phases, 19 APs

Each AP is a single thematic commit. Phases mark explicit operational state transitions.

### Phase A — Infrastructure buildup (Gepetto operational, unchanged)

| AP | Title |
|---|---|
| **A-0** | Feature branch `feature/bl046-slice1-mk-governance` off master |
| **A-1** | `MK/__init__.py` + `MK/governance/` package skeleton: `__init__.py`, `slots.py`, `models.py`, empty `store.py` / `tooling.py` / `cli.py` stubs |
| **A-2** | DB foundation: migration `001_initial_schema.sql` + seed `001_all_slots.sql` + `persistence/cli.py` gets `governance` DbSpec + integration tests (bootstrap/migrate/seed against new DB) |
| **A-3** | `MKStore` read API complete + unit tests |
| **A-4** | `GovernanceTooling` write API complete (all setters, `clear_slot`, but no `migrate_from_yaml` yet) + unit tests |
| **A-5** | Governance CLI (`python -m Gepetto.MK.governance.cli` with all non-migration subcommands) + CLI tests |
| **A-6** | `GovernanceTooling.migrate_from_yaml` method + `access.db.client_settings` absorption logic + `migrate-from-yaml` CLI subcommand + migration tests |
| **A-7** | UI-source IST analysis: scan `EC/ui/js/` for header strings and client-ID literals; document findings as addendum to Concept for C-5 reference |
| **A-8** | `policy_role` introduction: Migration `002_add_policy_role.sql` (ALTER TABLE ADD COLUMN + backfill `internal_0.policy_role='admin'`); `MKStore.Client` field; `GovernanceTooling.set_policy_role` + `migrate_from_yaml` extension (YAML `type` → `policy_role`); `clear_slot` deliberately unchanged (policy_role is structural, preserved on clear); CLI `set-policy-role` subcommand; `client list/show` output tokens; new tests (`test_policy_role.py`, extensions to `test_yaml_migration.py`, `test_cli.py`). |

**Phase A notes:**
- **A-1 / A-2 test split (v0.5.1).** Execution bundles `test_slots.py` with A-2 (the test-heavy persistence AP); A-1 delivers compilable stubs without tests.
- **A-6 idempotency (v0.5.2).** `migrate-from-yaml` handles `internal_0.display_name` via the occupied-slot guard on `external_1/2`, `internal_2` (`internal_0` excluded).
- **A-8 added (v0.6.0).** Originated from C-1 IST-scan: `zones.yaml` uses a three-way client taxonomy (`external`/`local_remote`/`admin`) that does not map onto MKStore's two-way `client_type`. A-8 resolves this by introducing `policy_role` as explicit data (Charter v0.7.1), avoiding a synthetic mapping in PolicyEngine. Phase B re-runs `migrate-from-yaml` after `clear` on the four occupied slots (B-1c).

### Phase B — Data migration (Gepetto operational; new DB populated but unconsumed)

| AP | Title |
|---|---|
| **B-1a** | Live bootstrap: `migrate up --db governance` → `seed --db governance`. `governance.db` structurally complete (7 slot rows; `internal_0.display_name='Gepetto_UI'` seeded). |
| **B-1b** | Live `migrate-from-yaml` run. Fills `display_name`, approvals, limits, description for `external_1/2`, `internal_2` + merged fields for `internal_0` (not `display_name`). Verification via `client list`. Occupied-slot guard validated by second run (`RuntimeError`). |
| **B-1c** | Live re-run after A-8: `client clear external_1 external_2 internal_2` → `migrate-from-yaml` re-runs, now also populating `policy_role` from YAML `type` field (A-8 extension). `internal_0.policy_role` already set by Migration 002. Verification: `client list` shows all 4 populated slots with correct `policy_role`. |

### Phase C — Consumer rewire (Gepetto down)

| AP | Title |
|---|---|
| **C-1** | `M2/policy/policy_engine.py` refactor: signature change (`dict` → `MKStore`), typed attribute access, 5→2 confirmation collapse; all `M2/policy/tests/test_policy_engine.py` rewritten |
| **C-2** | S1 `access_service.py` config/init rewire: YAML load + `_init_client_settings` removed; `MKStore` instantiated; PolicyEngine wired to MKStore |
| **C-3** | S1 `http_endpoints_ops_clients.py` rewire: GET delegates to `MKStore.list_clients()`; PUT delegates to `GovernanceTooling.set_approval()`; `governance_authorized` authz check added |
| **C-4** | Backend hardcoded-identity migration: replace `"spark_llm"` → `"internal_2"` in Worker Bee, Assessment, M² defaults, all backend tests (~17 sites) |
| **C-5** | UI hardcoded-identity migration: `EC/ui/js/services/access-client.js` header string + any other client-ID literal identified in A-7 |

### Phase D — Validation (gate)

| AP | Title |
|---|---|
| **D-1** | Test cleanup + grep-gate audit: any remaining test references to `clients.yaml` loading, `client_settings.db` writes, or old literal client names — fixed or removed. `grep` confirms no active-code matches of `"spark_llm"\|"claude_desktop"\|"chatgpt_desktop"\|"gepetto_ui"` |
| **D-2** | **Full-stack smoke** on Mirko's host: all services boot, UI round-trip, backend round-trip, Worker task, Assessment run, Spark unaffected. PASS = proceed to Phase E. FAIL = debug on branch or `git checkout master` |

### Phase E — Cleanup and close-out (Gepetto operational again)

| AP | Title |
|---|---|
| **E-1** | Physical deletion: `rm Gepetto/MK/policies/clients.yaml`; `DROP TABLE client_settings` migration in S1's `access.db` (new S1-internal migration file) |
| **E-2** | Documentation: `workspace/FACT_SHEET_MK_Governance.md` created; `workspace/master.md` §3 (Key Directories), §4 (Component Registry), §6 (Current Ops) updated; `.gitignore` entry added |
| **E-3** | Merge to master; tag `v1.52.0`; handoff document for Slice 2 |

**Downtime window:** Phase C and D. Resolution = D-2 passes. Point of no return = E-1.

---

## 10. Testing Checklist

### Unit (new, delivered in Phase A)

- `test_slots.py` (A-2), `test_store.py` (A-3), `test_tooling.py` (A-4), `test_cli.py` (A-5), `test_yaml_migration.py` (A-6), `test_persistence_integration.py` (A-2), `test_policy_role.py` (A-8) + extensions to `test_store.py`, `test_tooling.py`, `test_yaml_migration.py`, `test_cli.py` for `policy_role` coverage (A-8).

### Regression (rewritten in Phase C)

- `M2/policy/tests/test_policy_engine.py` — MKStore fixture (C-1)
- `EC/file_service/tests/*` — MKStore + GovernanceTooling fixtures, slot IDs (C-2, C-3)
- `M2/boundary/tests/*`, `EC/workerbee/tests/*` — slot IDs (C-4)

### Smoke (D-2, gating)

1. `python -m Gepetto.persistence status` → `governance: current=2 expected=2`, `registry: current=2 expected=2`
2. `python -m Gepetto.MK.governance.cli client list` → 7 rows, 4 populated; `policy_role` set (`external_1/2='external'`, `internal_0='admin'`, `internal_2='local_remote'`)
3. `.\Start_Gepetto_Workbench.ps1` → clean boot, all services healthy
4. UI loads, client list shows `Claude`, `ChatGPT`, `Spark` (NULL slots hidden or "(empty)")
5. UI governance toggle → click "auto-write on" for Claude → PUT `/ops/clients/external_1` → verify `governance.db` updated → next access request reflects new flag
6. Access request `X-Access-Client-Id: internal_2` behaves identically to pre-Slice-1 `spark_llm`
7. Worker Bee task end-to-end (internal `internal_2`) succeeds
8. Assessment Center run succeeds (still `internal_2`)
9. Grep-gate: `grep -rn '"spark_llm"\|"claude_desktop"\|"chatgpt_desktop"\|"gepetto_ui"' Gepetto/` returns 0 active-code hits
10. Spark Agent: unchanged, health OK

### Baseline

| Before | After |
|---|---|
| Main 1186 / Spark 16 passed | Main ≥1186 + new MK tests, 0 regressions; Spark 16 unchanged |

---

## 11. Handoff Info

Must carry: current AP (Phase.Number) + commit hash, `persistence status` output, feature-branch commit log, YAML file state (present/deleted), `client_settings` table state (present/dropped), any open Triangle v0.5 observations.

---

## 12. Carry-over to Slice 4

The S1 `/ops/clients/*` endpoint is retained in Slice 1 as the UI's governance-write transport (Variant C — pragmatic choice to avoid scope-creep). Under Charter v0.7 §5.2 "Transport vs. authority" this is permitted as pre-existing WP-3.3b surface. **Slice 4 (Consumer Migration) must retire this S1 endpoint, introduce an equivalent M² endpoint, and migrate UI calls accordingly.** Adding any new governance HTTP surface to EC services before Slice 4 requires a Charter revision.

---

## Appendix A — Charter v0.7.1 KR Cross-Check

| KR | Claim | Satisfied by |
|---|---|---|
| **KR-9** (no service-code duplicates) | ✓ | Slot IDs hardcoded, `display_name` in DB |
| **KR-11** (zero-impact slot-content changes) | ✓ | `GovernanceTooling.set_*` = 1 SQL UPDATE, no restart |
| **KR-12** (explicit registration — identity + approvals + profile binding + policy role) | ✓ | Slot-activation = `set_display_name` + `set_policy_role` + `set_approval` + `set_active_profile`; each is UPDATE on seeded row |
| **KR-13** (service-layer neutrality) | ✓ | Services see slots, not real names |
| **KR-14** (unidirectional) | ✓ | YAML → migrate → DB; no write-back |
| **KR-15** (single writer per store) | ✓ | `GovernanceTooling` sole writer; all callers funnel through library |
| **KR-17** (UI not admin) | ✓ | §3.2: authority on authenticated client (`internal_0`), not on UI itself |
| **KR-18** (persistence gate) | ✓ | Slice 0 |
| **§3.3 orthogonality (v0.7.1)** | ✓ | §3.1 + §3.5 + §3.8: `client_type`, `policy_role`, authz flags are separate columns / fields |