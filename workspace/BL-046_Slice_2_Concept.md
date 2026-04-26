# BL-046 Slice 2 — Concept

**Version:** v1.0.0
**Date:** 2026-04-26
**Status:** Approved (post-iteration with ChatGPT review)
**Branch (planned):** `feature/bl046-slice2-registry-consolidation`
**Charter Reference:** `workspace/BL-046_Charter.md` v0.7.5
**Predecessor:** BL-046 Slice 1 (MK Governance + Client Migration, merged at v1.52.0)

---

## 0. Scope

EC Registry Schema Consolidation. The `runtime_instances` table becomes the operative Profile table per Charter §3.2: identity + provider binding + capabilities + KV-cache configuration + worker governance + execution config + provenance + denormalized model sedcard. Slice 2 builds the schema, migrates existing data, restructures the tooling library. Consumer migration (S2/M²/UI rewire onto new fields) is Slice 4.

Out of scope: script generator (deferred to BL-050), `worker_policy.yaml` (orthogonal — tool permissions and safety limits live in MK and remain unchanged), UI migration (Slice 4), `clients.active_profile_id` semantic refinement (separate WP).

---

## 1. IST Analysis

### 1.1 Current schema (`EC/registry.db`, schema v2)

Two tables:

- `models` — 18 rows. Identity + sedcard (display_name, model_family, parameter_count, quantization, training_language, strengths, response_time_avg, work_quality, reasoning_depth, notes, registered_at).
- `runtime_instances` — 22 rows. Deployment + state + `agent_spec` JSON. FK `runtime_instances.model_id → models.model_id`.

### 1.2 Three-layer reality

| Layer | Location | Maintenance today | Slice 2 action |
|---|---|---|---|
| Spec YAML | `Spark/agent/specs/*.yaml` | Generated from DB by `spec_generator.py` | Generator reads new structured fields; YAML output schema unchanged |
| Shell script | `Spark/profiles/*.sh` | Manual, argv-capable for three override slots | Unchanged in Slice 2 (BL-050 will generate scripts) |
| Registry DB | `EC/registry.db` | `agent_spec` JSON blob | Restructured into typed Charter fields |

UI configuration is persistent: UI writes operator selections directly into `*_ui_max` columns via Registry Tooling. Spark-Agent-Resolver reads from generated Spec YAML, which is built from DB values. No transient per-request overrides for Profile-start parameters after Slice 4 (consumer migration); Slice 2 keeps the Resolver compatible by generating the YAML correctly (see C-2).

### 1.3 Charter gaps in current schema

| Charter field | Status today | Remediation |
|---|---|---|
| `worker_capable` | Not a column; lives implicitly via `worker_governance.yaml` entry existence | New BOOLEAN column |
| `fc_parser` | Inside `agent_spec` JSON | New TEXT column |
| `quirks` | Not present | New JSON column |
| `cli_flags` | Inside `agent_spec` JSON, unstructured | New JSON column with Pydantic validation per runtime |
| `created_via` | Not present | New TEXT column with CHECK constraint |
| `created_by` | Not present | New TEXT column |
| `created_at` | Approximately `registered_at` | New TEXT column (separate from `registered_at` to allow distinct semantics) |
| KV-cache structured (`*_max_technical` / `*_ui_max`) | Lives only in Spec YAML `defaults`/`constraints` | Six new columns |
| Worker governance fields | Lives in `worker_governance.yaml` | Five new columns; YAML retired in E-1 |
| `client_id` (provider binding) | Not present | New TEXT column, FK on `clients.client_id` (validated by Tooling, not SQL) |
| Ollama rows | Present in `runtime_instances` | DELETE in B-4 with consumer gate |

### 1.4 Consumers (Slice 2 holds API stable for these)

| Consumer | Read path | Slice 2 impact |
|---|---|---|
| S2 Router | `RegistryStore.list_instances_with_models()` | None — JOIN view stays API-stable |
| M² (`_resolve_llm_endpoint`, `assemble_governance_bundle`) | `RegistryStore.get_instance_with_model()`, `worker_governance.yaml` | M² reads from Profile fields after C-3; YAML retired in E-1 |
| UI (`/api/profiles`) | Discovery DTO | None in Slice 2 (DTO migration is Slice 4) |
| Spec generator | `RegistryStore.list_instances_with_models()` | C-2: reads new structured fields, output unchanged |
| Worker loop | `worker_policy.yaml` (NOT `worker_governance.yaml`) | Untouched in Slice 2 |

---

## 2. Architecture decisions

### 2.1 One Profile table, denormalized model sedcard (Q-1)

Practically all Profile-relevant properties (`worker_capable`, `context_*`, `cli_flags`, `fc_parser`, `quirks`, KV-cache configuration, worker governance fields) vary per `(Model × Device × Runtime)` combination — not per model. Examples:

- TensorRT has no native FC parser for Qwen3 → `worker_capable=false` for TRT profiles, `true` for vLLM profiles of the same model.
- Internal_1 (24 GB VRAM) caps Qwen3-14B at ~16k context; Internal_2 (128 GB UMA) reaches ~65k.
- KV-cache, memory budget, dtype options differ per runtime and per device.

Model-wide constants (`display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `notes`, `reasoning_depth`, `work_quality`, `response_time_avg`) are denormalized into each Profile row. At expected scale (~50–60 Profiles in multi-device steady state), redundancy is operationally negligible — model-wide updates are a single SQL UPDATE with WHERE clause. Charter §3.2 explicitly defines a Profile as `(Model × Runtime × Device × Config-Variant)`, which makes model identity an attribute of the combination, not a separate entity.

The Profile table physically remains named `runtime_instances` in Slice 2. Semantic rename to `profiles` is deferred to Slice 4 or later, contingent on consumer migration. Code reads via `RegistryStore` API with semantic Profile terminology; the SQL table name is internal.

### 2.2 Slot roles (Charter §3.3 v0.7.4)

| Role | Slots | Function |
|---|---|---|
| Operator identity | `internal_0` | Human via UI — only true consumer |
| LLM service provider | `external_1/2/3`, `internal_1/2/3` | React to Gepetto-routed requests; cloud LLMs (Claude, ChatGPT) externally, compute nodes (Spark, ProArt) internally |

External provider slots typically bind one Profile (their cloud API); internal provider slots host N Profiles. The operator slot does not host Profiles.

### 2.3 `Profile.client_id` (Charter §3.2 v0.7.5)

Each Profile row carries `client_id` as cross-DB reference to `clients.client_id` in MK/governance.db. Cross-DB FK enforced by Registry Tooling at write time (not SQL): Insert/Update verifies that `client_id` exists in MKStore and is not `internal_0`.

Field name `client_id` is identical to MK to maintain cross-DB clarity. The historical naming is preserved per Charter §3.3 — a future rename to `slot_id` is plausible but out of scope.

### 2.4 KV-cache and Profile-start configuration (Q-8)

Persistent UI-driven configuration model with hardware ceiling. UI writes selections directly to DB.

| Column | Meaning | Example |
|---|---|---|
| `context_max_technical` | Hardware/runtime ceiling, observed during spike testing; defines UI dropdown range | 65536 |
| `context_ui_max` | Active value — what UI saved, what Profile starts with | 32768 |
| `kv_cache_budget_max_technical` | Hardware/runtime maximum for GPU memory budget | 0.95 |
| `kv_cache_budget_ui_max` | Active value | 0.85 |
| `kv_cache_dtype` | Active dtype | `"fp8"` |
| `kv_cache_dtype_allowed` | JSON list of selectable dtypes | `["auto", "fp8", "fp16"]` |

**Operational flow:**

1. UI displays dropdown values up to `*_max_technical`.
2. Operator selects a value; UI writes it to `*_ui_max` via Registry Tooling.
3. Tooling validates `value <= max_technical` at write time.
4. Spark-Agent-Resolver builds script argv from `*_ui_max` columns directly — no separate defaults.

### 2.5 Worker governance in Profile (Q-2 Option α)

`worker_governance.yaml` is fully retired. Five new columns:

| Column | Replaces YAML field | Meaning |
|---|---|---|
| `worker_capable` | YAML entry existence + `capabilities.tools=true` | Profile may serve as Worker |
| `worker_status` | `status` | UI label (recommended/supported/experimental/paused) |
| `default_max_tokens` | `max_tokens` | Per-request LLM output cap |
| `default_temperature` | `temperature` | Sampling default |
| `worker_context_limit` | `context_limit` | Prompt budget cap per Worker task (must satisfy `worker_context_limit ≤ context_ui_max`) |

`worker_context_limit` and `context_ui_max` are independent axes: `context_ui_max` is the runtime container's context window; `worker_context_limit` is the budget the Worker uses for its prompts.

**Orthogonality with `worker_policy.yaml`.** Only `worker_governance.yaml` (the four-field model defaults file) is retired. `worker_policy.yaml` contains tool permissions, safety limits, and execution bounds (`allowed_tools`, `denied_tools`, `max_turns`, `max_single_tool_result_chars`, `max_write_ops_per_task`) — these belong to MK domain (permissions/policy per Charter §2) and remain untouched.

### 2.6 Charter domain clarification

`worker_status`, `default_max_tokens`, `default_temperature` are not governance permissions in the Charter §2 sense. They are profile-specific defaults and limits (operator tuning choice, spike observation). The MK ↔ EC separation applies to identities and permissions, not to every operational detail.

---

## 3. Schema

### 3.1 New columns (migration 003)

```sql
-- Provider binding
ALTER TABLE runtime_instances ADD COLUMN client_id TEXT;

-- Capabilities
ALTER TABLE runtime_instances ADD COLUMN worker_capable BOOLEAN DEFAULT 0;
ALTER TABLE runtime_instances ADD COLUMN fc_parser TEXT;

-- KV-cache and Profile-start (six columns)
ALTER TABLE runtime_instances ADD COLUMN context_max_technical INTEGER;
ALTER TABLE runtime_instances ADD COLUMN context_ui_max INTEGER;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_max_technical REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_budget_ui_max REAL;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype TEXT;
ALTER TABLE runtime_instances ADD COLUMN kv_cache_dtype_allowed TEXT DEFAULT '[]';

-- Worker governance (five columns)
ALTER TABLE runtime_instances ADD COLUMN worker_status TEXT;
ALTER TABLE runtime_instances ADD COLUMN default_max_tokens INTEGER;
ALTER TABLE runtime_instances ADD COLUMN default_temperature REAL;
ALTER TABLE runtime_instances ADD COLUMN worker_context_limit INTEGER;

-- Runtime-specific extras
ALTER TABLE runtime_instances ADD COLUMN cli_flags TEXT DEFAULT '{}';
ALTER TABLE runtime_instances ADD COLUMN quirks TEXT DEFAULT '{}';

-- Sedcard (denormalized from models)
ALTER TABLE runtime_instances ADD COLUMN display_name TEXT;
ALTER TABLE runtime_instances ADD COLUMN model_family TEXT;
ALTER TABLE runtime_instances ADD COLUMN parameter_count TEXT;
ALTER TABLE runtime_instances ADD COLUMN quantization TEXT;
ALTER TABLE runtime_instances ADD COLUMN training_language TEXT;
ALTER TABLE runtime_instances ADD COLUMN strengths TEXT;
ALTER TABLE runtime_instances ADD COLUMN reasoning_depth TEXT;
ALTER TABLE runtime_instances ADD COLUMN notes TEXT;
ALTER TABLE runtime_instances ADD COLUMN work_quality REAL;
ALTER TABLE runtime_instances ADD COLUMN response_time_avg REAL;

-- Provenance
ALTER TABLE runtime_instances ADD COLUMN created_via TEXT NOT NULL DEFAULT 'migration'
    CHECK (created_via IN ('assessment', 'admin_bootstrap', 'admin_hotfix', 'migration'));
ALTER TABLE runtime_instances ADD COLUMN created_by TEXT;
ALTER TABLE runtime_instances ADD COLUMN created_at TEXT;
```

### 3.2 Pydantic validation

Per-runtime schema in `Gepetto/EC/registry/launch_schema.py`:

- `VllmCliFlags` — `gpu_memory_utilization`, `tool_call_parser`, `kv_cache_dtype`, `tensor_parallel_size`, `additional_args`
- `TrtCliFlags` — TensorRT-specific flags
- `KvCacheDtypeAllowedList` — JSON list validator

Validation runs in Registry Tooling on Insert/Update. Initial coverage: vLLM and TRT. SGLang follows when productive.

### 3.3 `agent_spec` JSON column

Remains in Slice 2 for backward compatibility. Cleanup in E-1 if and only if E-1-Gate passes (see §4 Phase E).

### 3.4 `models` table

Remains in Slice 2 as read source for B-2a sedcard backfill. Cleanup in E-1 if and only if E-1-Gate passes.

### 3.5 Spec YAML constraint logic (critical)

Generated Spec YAML must use:

```yaml
defaults.X = X_ui_max          # Start value when no UI override
constraints.X.max = X_max_technical  # Resolver ceiling = hardware limit
```

Not `constraints.X.max = X_ui_max`. The Resolver must accept values up to hardware limit so UI write/Spec regeneration race conditions cannot break Profile starts. This is enforced in C-2 (spec generator update).

---

## 4. Implementation phases

### Phase A — Infrastructure

| AP | Title | Deliverable |
|---|---|---|
| A-0 | Branch + Persistence Gate | Feature branch `feature/bl046-slice2-registry-consolidation`. Persistence Gate per Charter §9: verify `migrate up --db registry` produces schema v2 from empty state; verify `_schema_version` reports current=2 expected=2; document recovery path. FactSheet test count verified against live state. |
| A-1 | Schema migration 003 | All new columns per §3.1. CHECK constraint on `created_via` enum. |
| A-2 | Fresh-rebuild seed update | Seed files updated for schema v3. `_schema_version` bumped. |
| A-3 | Dataclass + Pydantic schemas | `models.py` Profile dataclass extended. `Gepetto/EC/registry/launch_schema.py` with per-runtime schemas. |
| A-4 | RegistryStore API extension | New readers (`get_worker_capable_profiles`, `list_profiles_for_client`, etc.). `InstanceWithModel` JOIN view stays API-stable. |
| A-5 | RegistryTooling library | `Gepetto/EC/registry/tooling.py` with CRUD, Pydantic validation, cross-DB FK validation against MKStore (`client_id` exists, is not `internal_0`), `value ≤ *_max_technical` checks. `admin.py` becomes compatibility wrapper. |

### Phase B — Migration

Strict separation Fresh-Rebuild vs. Live-Upgrade.

| AP | Title | Deliverable |
|---|---|---|
| B-1 | Live backup + migration | Pre-flight backup of registry DB to `Z_Archiv/BL-046_Slice_2_B1_backup/`. Run `migrate up --db registry`. No seed apply on live DB. |
| B-2 | Existing-state backfill | See sub-APs B-2a–B-2e below. |
| B-3 | Fresh-rebuild verification | Build temporary DB from migrations + seeds; compare structure against live DB after B-2 to ensure both paths produce identical schema. |
| B-4 | Ollama gate + cleanup | Pre-flight grep against code: which consumers read Ollama from registry? If only via live Agent shortcut (`/runtime/ollama/models`): `DELETE FROM runtime_instances WHERE runtime='ollama'` + retire `sync_ollama_instances`. If active consumers exist: defer cleanup to Slice 4, mark Ollama rows with `created_via='migration'` and leave in place. |

#### B-2 sub-APs (semantically the most dangerous part of Slice 2)

| Sub | Title | Source data | Target columns |
|---|---|---|---|
| B-2a | Sedcard + provenance backfill | `models` table (JOIN by `model_id`); `registered_at` for `created_at` | `display_name`, `model_family`, `parameter_count`, `quantization`, `training_language`, `strengths`, `reasoning_depth`, `notes`, `work_quality`, `response_time_avg`, `created_via='migration'`, `created_by='migration'`, `created_at = registered_at` |
| B-2b | `client_id` mapping | Device→Slot lookup: `spark→internal_2`, `proart→internal_1` | `client_id` |
| B-2c | Worker governance backfill | `worker_governance.yaml` (keyed by `model_id`); models without entry get `worker_capable=false` | `worker_capable`, `worker_status`, `default_max_tokens`, `default_temperature`, `worker_context_limit` |
| B-2d | KV-cache + cli_flags backfill | `agent_spec` JSON (preferred); Spec YAML on Spark as fallback if JSON incomplete | `context_*`, `kv_cache_budget_*`, `kv_cache_dtype`, `kv_cache_dtype_allowed`, `fc_parser`, `quirks`, `cli_flags` |
| B-2e | Verification report | All Profile rows | None (read-only). Output: `workspace/BL-046_Slice_2_B2_verification.md` listing per-Profile completeness, diff against pre-B-2 backup, anomalies |

In B-2c and B-2d, mappers are explicit code (no implicit defaults). For each Profile, every target column is either set from a documented source field or explicitly NULL with reasoning. `*_max_technical` initially equals `*_ui_max` (operator can raise later via UI).

### Phase C — Rewire

| AP | Title | Deliverable |
|---|---|---|
| C-1 | `admin.py` split | Library logic to `tooling.py`, CLI to `cli.py`. Backward-compatible entry point in `admin.py`. |
| C-2 | Spec generator update | `spec_generator.py` reads new structured fields. **Critical constraint logic:** `defaults.X = X_ui_max`, `constraints.X.max = X_max_technical` (NOT `X_ui_max`). Round-trip test against the 16 existing Spec files. |
| C-3 | Worker capability source-of-truth cut | M² `assemble_governance_bundle` reads `worker_*` and `default_*` fields from Profile (DB) instead of `worker_governance.yaml`. YAML stays present until E-1. |

### Phase D — Validation

| AP | Title | Deliverable |
|---|---|---|
| D-1 | Test cleanup + grep gate + BL-047 absorption | All tests green against new schema. Grep gate against retired/legacy structures. **BL-047 tasks integrated:** FP4→NVFP4 string substitutions in test fixtures (~80 sites), production docstring updates (~5 sites), test helper promotion (`Gepetto/EC/registry/tests/_helpers.py::apply_registry_migrations` → public location, 7 import sites updated, `_helpers.py` deleted). |
| D-2 | Full-stack smoke | `python -m Gepetto.EC.registry.cli list` + `generate-specs --verify` + S2/M²/UI read unchanged. Live test that Spark profiles resolve correctly post-backfill. M² governance bundle verified against DB values. |

### Phase E — Cleanup

| AP | Title | Deliverable |
|---|---|---|
| E-1 | Physical cleanup with per-structure gate | Three retirement candidates: `agent_spec` JSON column, `worker_governance.yaml`, `models` table. **E-1-Gate per structure:** (1) grep gate against `Gepetto/`-code shows zero active consumers; (2) test suite passes without the structure (verified via pre-flight in test DB); (3) explicit consumer list from IST scan is empty. If gate fails for any structure: defer that retirement to Slice 4. Slice-1 lesson DR-11 (`approve_client_ids`/`visible_client_ids` as phantom dead-config) explicitly referenced — smoke alone proves nothing. `sync_ollama_instances` retired if B-4 gate was satisfied. |
| E-2 | Docs | `master.md` §3/§4. FactSheet S0 Registry. |
| E-3 | Merge + tag + handoff | Merge to `master`. Tag `v1.53.0`. Handoff memo for Slice 4. |

---

## 5. Locked decisions

| ID | Decision |
|---|---|
| Q-1 | One Profile table with denormalized sedcard. Physical name `runtime_instances` retained in Slice 2; semantic rename to `profiles` deferred to Slice 4 or later. |
| Q-2 | Worker governance fields (`worker_capable`, `worker_status`, `default_max_tokens`, `default_temperature`, `worker_context_limit`) integrated into Profile. `worker_governance.yaml` retired in E-1 if gate passes. `worker_policy.yaml` orthogonal — untouched. |
| Q-3 | Ollama cleanup with consumer gate in B-4. |
| Q-4 | `tooling.py` (library) + `cli.py` (CLI), `admin.py` becomes compatibility wrapper. |
| Q-5 | Consumer migration deferred to Slice 4. RegistryStore JOIN view stays API-stable in Slice 2. |
| Q-6 | Four Charter provenance values (`assessment`, `admin_bootstrap`, `admin_hotfix`, `migration`) with CHECK constraint. `created_at` separate from `registered_at`. `created_by='migration'` for backfilled rows. |
| Q-7 | Persistence Gate verification in A-0 per Charter §9. |
| Q-8 | Hybrid schema: `*_max_technical` / `*_ui_max` pattern as columns; runtime-specific extras in `cli_flags` JSON; `quirks` JSON; Pydantic validation per runtime. |
| Q-9 | `worker_context_limit` and `context_ui_max` as separate columns (different axes). |
| Spec constraint logic | `constraints.X.max = X_max_technical` (NOT `X_ui_max`). |
| BL-047 | Absorbed into D-1. BacklogMaster entry closed at Slice-2 close. |
| `clients.active_profile_id` semantics under provider model | Deferred to separate WP. |

---

## 6. Risks

| Risk | Mitigation |
|---|---|
| B-2c worker governance mapping not 1:1 (YAML fields → 5 columns) | Explicit mapper in code (no implicit defaults). Diff report in B-2e flags anomalies. |
| Cross-DB FK Profile.client_id not enforceable in SQL | Validation in RegistryTooling at write time. Tooling blocks `internal_0`. |
| Drift script ↔ DB during transitional period | Value-level changes flow through DB→Spec→Resolver→argv; no script edit. Structural changes are rare operator acts. BL-050 eliminates remaining risk. |
| Ollama cleanup blind breaks consumers | B-4 as gate with consumer pre-flight. |
| `agent_spec` retired too early breaks spec generator | E-1-Gate requires zero-consumer proof. C-2 reads `agent_spec` parallel to new fields during transition. |
| Schema migration loses existing data | Pre-flight backup in B-1 (Slice-1-E-1 pattern). Diff report in B-2e. |
| `worker_context_limit ≤ context_ui_max` invariant missed | Pydantic validation in RegistryTooling on write. |
| KV-cache values absent from `agent_spec` JSON | B-2d falls back to parsing Spark Spec YAML files. |
| Phantom dead-config (Slice-1 lesson DR-11 repeat) | E-1-Gate explicitly per structure: grep + test + consumer list. Smoke alone insufficient. |

---

## 7. Effort estimate

| Phase | Estimate |
|---|---|
| A | 5–7 days |
| B | 4–6 days (B-2 dominates — five sub-APs) |
| C | 2–3 days |
| D | 2–3 days (BL-047 absorbed) |
| E | 1–2 days |

Realistic total: 2.5–3.5 weeks. Comparable to Slice 1.

---

## 8. Rollback boundaries

| State | Rollback path |
|---|---|
| Phase A, B-1, B-2a–e, B-3, B-4, C-1–3, D-1–2 | `git checkout master` — DB stays on disk, unused. Schema migration is idempotent on `migrate up` re-run. |
| E-1 executed | Code rollback via `git checkout master` works. DB rollback requires backup from B-1 phase (`Z_Archiv/BL-046_Slice_2_B1_backup/`). Practically reversible while backup exists. |
| E-3 (merged + tagged) | No automatic rollback — Slice 4 builds on this state. |

---

## 9. Definition of Done

- All APs A-0 through E-3 complete, committed, tests pass.
- Test baseline maintained (currently 1512 passed on main; new tests added for new schema and tooling).
- Live smoke against post-Slice-2 system: `python -m Gepetto.EC.registry.cli list`, `generate-specs --verify`, M² governance bundle resolves correctly, Spark agent loads regenerated Spec YAML without resolver errors.
- B-2e verification report shows zero anomalies or all anomalies explicitly accepted.
- E-1-Gate evaluation documented per structure (`agent_spec`, `worker_governance.yaml`, `models`).
- `master.md` §6 updated, `master.md` §3/§4 reflect new schema.
- Tag `v1.53.0` on master.
- Handoff memo `workspace/BL-046_Slice_2_to_Slice_4_Handoff.md` created.
- BL-047 closed in BacklogMaster as "absorbed by BL-046 Slice 2 D-1".

---

**End of Concept v1.0.0.**
