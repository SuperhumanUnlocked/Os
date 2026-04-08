# WP 3.4 — S0 Service Registry + Epoptis Scope Clarification: Development Concept

**Version:** v0.6 (post Triangle Review Round 2 — all mandatory corrections incorporated)
**Date:** 2026-03-22
**Author:** Claude (Concept), Mirko (Architectural Direction)
**Review 1:** ChatGPT — Round 1: ✅ with 8 corrections (v0.4). Round 2: ✅ with 4 mandatory + 3 optional (v0.6).
**Review 2:** Gemini — Round 1: ✅ with startup correction (v0.4). Round 2: ✅ Approved.
**Status:** APPROVED — pending Mirko sign-off for implementation
**Prerequisite:** WP 3.3bx1 ✅ DONE (v3.3bx1.0, 557 tests)

---

## 1. Context

### 1.1 Why This WP Exists

Every model in Gepetto requires manual synchronization across 5 files in 2 repos. Copy-paste errors are frequent (Nemotron config in WP 3.3bx1). The M² profile aggregator has a 1:N collision (model_id → N runtimes) that blocks Qwen3-32B Worker via UI. The Runtime Registry was incorrectly scoped under Epoptis in WP 3.3ax D-7.

### 1.2 Scope

**In Scope:**
- S0 Registry: SQLite DB + shared library — **Single Source of Truth** for model identity, runtime deployment, and agent spec data
- Normalized schema: `models` (identity + sedcard), `runtime_instances` (deployment + state + agent spec)
- S2 migration: reads profile configuration from Registry DB instead of `runtimes.yaml`
- M² migration: reads from Registry DB instead of S2 HTTP polling
- Agent Spec generation: `generate-specs` produces Spark Agent YAML from Registry (eliminates manual parallel maintenance)
- Epoptis Scope Clarification: Registry (S0, mutable) vs Observer (Epoptis, immutable)
- One-time migration from `runtimes.yaml` + `Spark/agent/specs/*.yaml` → Registry DB
- CLI admin tool for adding/managing profiles, export/import for backup, spec generation
- Dynamic LLM endpoint: M² passes correct endpoint from Registry to S5 (eliminates hardcoded port 8001)
- `runtimes.yaml` and manual Agent Spec authoring deprecated
- AD-3.8 amendment: explicit shared infrastructure import policy
- Ollama API migration: reads models from Registry instead of RuntimesConfig

**Not in Scope:**
- Tool registry (WP 3.3bx2)
- Epoptis implementation (WP 3.5)
- Model Sedcard population (schema ready, data later via E³/Epoptis)
- Multi-device agent push (forward-compatible, WP 3.9)
- MK governance changes
- Spark Agent code changes (Agent reads YAML from disk, unchanged — only the YAML authoring changes)

### 1.3 Core Architectural Decisions

**Decision 1: Registry as Single Source of Truth**
The Registry DB is the single source of truth for all model and runtime data — including Agent Spec configuration (defaults, constraints, exec templates). No service reads `runtimes.yaml` in production. Agent Specs on Spark are **generated** from the Registry, not manually maintained. New models are registered in the DB. Recovery is via `registry export/import`.

**Decision 2: S0 is a library + DB, not an HTTP service**
All producers and consumers on the same Windows host access SQLite directly through a shared library. For WP 3.9 (multi-device), a minimal HTTP write-endpoint will be added for remote agents.

**Decision 3: Epoptis stays pure Observer**
Mutable runtime registry = S0 (EC Infrastructure). Immutable observation = Epoptis.

**Decision 4: Homedevice is Master**
All original data lives on Windows. Deployment to Spark is mirroring. Registry DB lives on Windows.

**Decision 5: AD-3.8 Amendment (Triangle Review)**

> **AD-3.8 (amended):** M² may import EC shared infrastructure libraries (`EC.registry`, `config`) that expose passive data access and no operational lifecycle control. M² MUST NOT import EC services that own operational lifecycle (`EC.workerbee`, `EC.router`).

Rationale: `EC.registry` is a shared data-access layer analogous to `Gepetto.config.loader` (S6). It exposes read/write operations on a SQLite DB. It does not own containers, SSH connections, or execution logic. The import boundary protects against operational coupling, not against shared data infrastructure.

**Decision 6: Bootstrap is infrastructure, not consumer responsibility**
Registry DB initialization and migration are explicit setup steps in the startup sequence. Services are consumers — they read from an existing DB. If the DB is missing, services fail fast.

**Decision 7: Agent Specs are generated, not manually authored**
Spark Agent Spec YAML files are generated from the Registry via `admin generate-specs`. The Agent on Spark reads YAML from disk (unchanged). The authoring process changes from "edit YAML by hand" to "register in DB → generate → deploy."

---

## 2. IST Analysis

### 2.1 The 5-File Problem

| # | File | Purpose | After WP 3.4 |
|---|------|---------|---------------|
| 1 | `Spark/profiles/*_start.sh` | Docker run flags (physical deployment) | **Unchanged** (shell scripts stay manual) |
| 2 | `Spark/agent/specs/*.yaml` | Agent spec (constraints, defaults, exec) | **Generated from Registry** |
| 3 | `EC/router/config/runtimes.yaml` | S2 profiles + Spark SSH | **Deprecated** → S2 reads Registry DB |
| 4 | `MK/policies/worker_models.yaml` | MK governance | **Unchanged** |
| 5 | `EC/workerbee/profiles/execution_profiles.yaml` | S5 execution config | **Unchanged** |

**Honest assessment:** WP 3.4 reduces manual maintenance to 2 core artifacts for chat-only models (Registry DB + Spark start script), with additional governance (MK) and execution (S5) artifacts only for worker-capable models. Agent Specs become generated. runtimes.yaml becomes deprecated. The elimination of manual runtimes.yaml and Agent Spec authoring removes the two most error-prone synchronization points — the ones that caused the Nemotron copy-paste bug and the 1:N collision.

**New workflow for adding a model:**
```
Before (5 files, 2 repos):
  1. Edit Spark/profiles/*_start.sh
  2. Edit Spark/agent/specs/*.yaml
  3. Edit EC/router/config/runtimes.yaml
  4. Edit MK/policies/worker_models.yaml (if worker)
  5. Edit EC/workerbee/profiles/execution_profiles.yaml (if worker)

After (2 files + 1 command):
  1. Write Spark/profiles/*_start.sh (physical deployment, stays manual)
  2. python -m Gepetto.EC.registry.admin add-instance ... (with spec data)
  3. python -m Gepetto.EC.registry.admin generate-specs --output Spark/agent/specs/
  4. Edit MK/policies/worker_models.yaml (if worker — MK governance, stays manual)
  5. Edit EC/workerbee/profiles/execution_profiles.yaml (if worker — stays manual)
  → Files 4+5 only needed for worker-capable models. Chat-only = steps 1-3.
```

### 2.2 The 1:N Collision

`_build_profiles()` in `M2/service.py` keys on `model_name`. 4 models have vLLM + TRT profiles → TRT overwrites vLLM. Blocks Qwen3-32B Worker via UI.

### 2.3 Hardcoded vLLM Port

S5 `http_adapter.py` (line 107-109) hardcodes port 8001. TRT on port 8002, SGLang (future), or multi-device endpoints will fail silently.

### 2.4 Data Overlap: runtimes.yaml ↔ Agent Specs

6 of 13 fields in Agent Specs are duplicated in runtimes.yaml:

| Field | In runtimes.yaml | In Agent Spec | Duplikat |
|-------|-------------------|---------------|----------|
| `model_id` / `model` | ✅ `model_name` | ✅ `profile.model` | **Yes** |
| `runtime` | ✅ | ✅ `profile.runtime` | **Yes** |
| `container_image` | ❌ | ✅ `profile.image` | Spec only |
| `start_script` | ✅ | ✅ `exec_template.script_name` | **Yes** |
| `endpoint` / `port` | ✅ | ✅ `profile.port` | **Yes** |
| `container_name` | ✅ | ❌ | runtimes only |
| `max_seq_len` | ✅ | ❌ (via `defaults.max_context`) | **Yes** |
| `health_url` | ✅ | ❌ | runtimes only |
| `warmup` | ✅ | ❌ | runtimes only |
| `capabilities` | ✅ | ❌ | runtimes only |
| `aliases` | ❌ | ✅ | Spec only |
| `defaults`, `overridables`, `constraints` | ❌ | ✅ | Spec only |
| `exec_template.argv`, `expansion` | ❌ | ✅ | Spec only |
| `metadata` (vram, role, tested) | ❌ | ✅ | Sedcard candidate |

**If someone changes `start_script` in one file but not the other, the files lie against each other.** The Registry eliminates this by being the single source.

---

## 3. Design

### 3.1 Normalized Schema

```sql
-- ============================================================
-- Table 1: MODELS — Identity + Sedcard (1 row per model)
-- ============================================================
CREATE TABLE models (
    model_id            TEXT PRIMARY KEY,       -- "nvidia/Qwen3-32B-FP4"
    display_name        TEXT NOT NULL,          -- "Qwen3-32B-FP4 (NVFP4)"
    model_family        TEXT,                   -- "Qwen3"
    parameter_count     TEXT,                   -- "32B"
    quantization        TEXT,                   -- "FP4" | "FP8" | "native"

    -- Sedcard (populated later by E³, Epoptis, manual)
    training_language   TEXT,                   -- "multilingual" | "en" | ...
    strengths           TEXT,                   -- JSON array: ["code", "reasoning"]
    response_time_avg   REAL,                   -- avg tokens/sec (E³)
    work_quality        REAL,                   -- 0.0-1.0 (E³)
    reasoning_depth     TEXT,                   -- "shallow" | "moderate" | "deep"
    notes               TEXT,                   -- free-form notes

    registered_at       TEXT NOT NULL           -- ISO timestamp
);

-- ============================================================
-- Table 2: RUNTIME_INSTANCES — Deployment + State + Agent Spec
-- ============================================================
CREATE TABLE runtime_instances (
    runtime_profile_id  TEXT PRIMARY KEY,       -- "vllm-qwen32b-fp4"
    model_id            TEXT NOT NULL           -- FK → models.model_id
                        REFERENCES models(model_id),

    -- Runtime identification
    runtime             TEXT NOT NULL,          -- "vllm" | "tensorrt" | "ollama" | "sglang"
    device              TEXT NOT NULL,          -- "spark" (future: "p16", "spark-b")
    container_image     TEXT,                   -- "nvcr.io/nvidia/vllm:26.02-py3"
    container_name      TEXT,                   -- "vllm_qwen32b"
    runtime_version     TEXT,                   -- "26.02" | "1.3.0rc7"

    -- Network
    endpoint            TEXT,                   -- "http://127.0.0.1:8001"
    health_url          TEXT,                   -- "http://127.0.0.1:8001/v1/models"
    port                INTEGER,                -- 8001 (for spec generation)

    -- Lifecycle scripts
    start_script        TEXT,                   -- "vllm_qwen32b_start.sh"
    stop_script         TEXT,                   -- "vllm_stop.sh"

    -- Capabilities (from S2/runtimes perspective)
    max_seq_len         INTEGER,                -- 32768
    capabilities        TEXT DEFAULT '{}',      -- JSON: {"openai_chat": true, "tools": true}

    -- Warmup config
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,

    -- Agent Spec data (structured JSON — the C3 resolver config)
    agent_spec          TEXT,                   -- JSON: full agent spec content (see §3.2)

    -- Runtime state (mutable, updated by S2)
    runtime_status      TEXT DEFAULT 'idle',    -- idle | running | loading | error
    last_updated        TEXT NOT NULL,          -- ISO timestamp

    registered_at       TEXT NOT NULL           -- ISO timestamp
);

CREATE INDEX idx_ri_model_id ON runtime_instances(model_id);
CREATE INDEX idx_ri_device ON runtime_instances(device);
CREATE INDEX idx_ri_runtime ON runtime_instances(runtime);
```

### 3.2 Agent Spec Data in Registry

The `agent_spec` column stores the C3 resolver configuration as a JSON document:

```json
{
  "schema_version": "1.1",
  "aliases": ["vllm-qwen32b-fp4"],
  "defaults": {
    "kv_cache_budget": 0.85,
    "max_context": 32768,
    "kv_cache_dtype": "fp8"
  },
  "overridables": ["kv_cache_budget", "max_context", "kv_cache_dtype"],
  "constraints": { ... },
  "exec_template": {
    "argv": ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"],
    "env": {"HF_TOKEN": "${HF_TOKEN}"}
  },
  "expansion": {
    "vllm": {"gpu_memory_utilization": "{kv_cache_budget}"}
  },
  "metadata": {
    "vram_estimate": "~84 GB",
    "role": "Worker Heavy",
    "health_timeout": 120,
    "tested": "2026-02-05",
    "notes": "2.9.4E: Upgraded to vLLM 26.01"
  }
}
```

**Why JSON column, not normalized tables:** The agent spec structure is deeply nested (constraints with sub-types, runtime_overrides, expansion templates). Normalizing this into relational tables would create 5+ tables for data that is always read and written as a unit. JSON preserves the document structure while living in the Registry.

**The `exec_template.script_name` is NOT in agent_spec** — it lives in `start_script` on the instance row. Single source, no duplication within the Registry.

**`agent_spec = NULL` semantics:** NULL means "this runtime instance is not managed by the C3 Agent resolver." Currently applies to Ollama (always-on, no lifecycle). Future non-Agent-managed runtimes (e.g., managed API endpoints) would also have NULL. The semantics are "no Agent management," not "Ollama only."

### 3.3 Spec Generation: Registry → Agent YAML

```bash
python -m Gepetto.EC.registry.admin generate-specs --output D:\Lab\Spark\agent\specs\
```

Generates one YAML file per `runtime_instance` that has an `agent_spec`. Data assembly:
- `profile.id`, `profile.model`, `profile.runtime`, `profile.image`, `exec_template.script_name` from **instance columns** (single source)
- `defaults`, `constraints`, `overridables`, `expansion`, `metadata` from **agent_spec JSON** (single source)
- No data duplicated. YAML is a derived artifact.

**Spark-side unchanged:** Agent reads YAML via `spec_loader.py`. No code changes on Spark.

### 3.4 Registry Invariants

**Status Model:**

| Status | Meaning | Set By |
|--------|---------|--------|
| `idle` | Registered, not running. | Bootstrap, S2 on stop |
| `loading` | Container starting, health check in progress. | S2 on load start |
| `running` | Healthy and serving requests. | S2 on health check pass |
| `error` | Failed to start or health check failed. | S2 on failure |

**Valid Status Transitions:**
```
idle → loading → running → idle      (normal lifecycle)
idle → loading → error → idle        (failed start, retry)
running → error → idle               (runtime failure, recovery)
running → idle                       (explicit stop)
```

**Exclusive Slot Invariant (enforced in store, not just prose):** Per device, at most one Heavy runtime instance may be `running`. Ollama instances are always `running` (no exclusive constraint).

> **Enforcement rule:** `update_status(runtime_profile_id, "running")` for a Heavy instance on device X MUST atomically demote any other Heavy instance on device X to `idle` within the same SQLite transaction. This is not a caller responsibility — the store enforces it.

```python
def update_status(self, runtime_profile_id: str, status: str) -> bool:
    with self._conn:  # transaction
        if status == "running":
            instance = self.get_instance(runtime_profile_id)
            if instance and instance.runtime != "ollama":
                # Atomically demote any other running Heavy on same device
                self._conn.execute(
                    "UPDATE runtime_instances SET runtime_status = 'idle', last_updated = ? "
                    "WHERE device = ? AND runtime != 'ollama' AND runtime_status = 'running' "
                    "AND runtime_profile_id != ?",
                    (now_iso(), instance.device, runtime_profile_id)
                )
        self._conn.execute(
            "UPDATE runtime_instances SET runtime_status = ?, last_updated = ? "
            "WHERE runtime_profile_id = ?",
            (status, now_iso(), runtime_profile_id)
        )
```

Store exposes `get_running_heavy_instance(device)` which returns at most one result — guaranteed by the enforcement rule above.

**Endpoint Invariants:**
- A `running` Heavy instance MUST have a non-empty `endpoint`.
- No two `running` Heavy instances on the same device may share the same `endpoint`. (Guaranteed by Exclusive Slot — only one running Heavy per device.)

**Status Authority:** `runtime_status` is **last-known, not authoritative**. Registry status is sufficient for candidate endpoint selection (§3.9), but execution-time health validation in S5 Preflight remains authoritative. Consumers must not treat DB status as stronger than "best available hint."

**Timestamp Monotonicity:** `last_updated` must be >= previous value.

### 3.5 Data Flow

```
┌───────────────────────────────────────────────────────────────┐
│                    REGISTRY DB (SQLite, WAL)                  │
│  Gepetto/EC/registry/data/registry.db                        │
│                                                               │
│  models: ~13 models (identity + sedcard)                     │
│  runtime_instances: 21 instances (deploy + state + spec)     │
│                                                               │
│  SINGLE SOURCE OF TRUTH                                      │
│  Backup: auto-export on mutation + manual export              │
└──┬─────────┬─────────┬─────────┬──────────┬─────────────────┘
   │         │         │         │          │
   ▼         ▼         ▼         ▼          ▼
 S2 reads  M² reads  generate   MK reads  Future:
 profiles  + joins   → Agent    (opt.)    Epoptis,E³
 for life- MK for    Spec YAML
 cycle     /profiles → Spark
```

### 3.6 Startup Sequence

```
Start_Gepetto_Workbench.ps1:
  1. Registry Bootstrap Check: python -m Gepetto.EC.registry.bootstrap --check
     → DB exists + non-empty: OK
     → DB missing/empty: ERROR → operator runs migration
  2. S1 Access Service (8100)
  3. S2 Router (8000) — reads profiles from Registry DB
  4. S5 Worker Bee (8300)
  5. M² Service (8200) — reads Registry DB + joins MK
  6. Caddy Proxy (8080)
```

**First-time setup:**
```powershell
python -m Gepetto.EC.registry.migrate --runtimes EC/router/config/runtimes.yaml --specs D:\Lab\Spark\agent\specs\
python -m Gepetto.EC.registry.admin list   # verify: 21 instances, ~13 models
python -m Gepetto.EC.registry.admin generate-specs --output temp_specs/ --verify
.\Start_Gepetto_Workbench.ps1
```

**If DB missing at service startup:** Fail fast. Clear error: `"Registry DB not found. Run: python -m Gepetto.EC.registry.migrate"`. No YAML fallback. No split-brain.

### 3.7 S2 Migration

S2 reads profiles from Registry DB instead of `runtimes.yaml`. ProfileConfig Pydantic model stays identical.

**Ollama API:** reads model list from Registry (instances where `runtime == "ollama"`). Ollama endpoint from `runtime.json`.

**What stays in `runtime.json`:** Spark SSH, scripts_dir, agent_port, health_defaults, ollama endpoint.

### 3.8 M² Migration

M² reads from Registry DB instead of S2 HTTP polling. `_build_profiles()` keys on `runtime_profile_id` (1:N safe). MK governance joins on `model_id` — applies to ALL matching instances.

### 3.9 Dynamic LLM Endpoint

M² reads correct endpoint from Registry, passes to S5 in `/run` payload as `llm_endpoint`. Eliminates hardcoded port 8001. S5 accepts optional field, falls back to `runtime.json` if absent.

Endpoint resolution uses Exclusive Slot Invariant: `get_running_heavy_instance(device)` returns at most one result.

### 3.10 Registry Backup & Recovery

Since the Registry is Single Source of Truth (including agent spec data), it needs an enforced backup mechanism — not just operator discipline.

**Auto-export on mutation:** The `admin` CLI automatically writes a timestamped JSON export after every successful mutating operation (`add-model`, `add-instance`, `remove`, `import`). This is a mechanism, not a human procedure.

**Startup staleness warning:** `bootstrap --check` compares DB `last_updated` with latest backup timestamp. If DB is newer than latest backup by >24h, logs a warning.

**Import (disaster recovery):**
```bash
python -m Gepetto.EC.registry.admin import --source registry_backup.json
```

**If both DB and all exports are lost:** Re-run migration from `runtimes.yaml.legacy` + `Spark/agent/specs/` (both in git). Models added via CLI after migration are lost — but auto-export makes this scenario extremely unlikely.

### 3.11 Epoptis Scope Clarification

Unchanged. Epoptis = pure Observer. S0 = mutable EC infrastructure.

### 3.12 Agent Architecture

S2 writes status for WP 3.4. Remote agent push via HTTP in WP 3.9 (Option A now, Option D target).

### 3.13 Config Priority Rule

```
1. Instance field in Registry DB       (highest)
2. Runtime-specific global default     (runtime.json)
3. System default in code              (lowest)
```

### 3.14 Hard Constraints

| Constraint | Rationale |
|-----------|-----------|
| Registry DB is Single Source of Truth | No runtimes.yaml or manual Agent Spec authoring in production |
| Agent Spec YAML is generated, not hand-written | `generate-specs` produces from Registry |
| Normalized schema: `models` + `runtime_instances` | 1 model, N runtimes. Spec data as JSON column. |
| `runtime_profile_id` is PK for instances | Human-readable, unique |
| Exclusive Slot enforced atomically in store | `update_status("running")` demotes other Heavies in same transaction |
| Endpoint: running Heavy MUST have non-empty endpoint | Routing safety |
| S2 writes status fire-and-forget | Lifecycle must not depend on registry |
| M² `/api/profiles` schema unchanged | UI must not notice backend switch |
| SQLite WAL mode + timeout=5.0 | Concurrent reads, safe writes |
| Registry bootstrap is explicit CLI step | Not in consumer boot path |
| Services fail fast if DB missing | No YAML fallback, no split-brain |
| AD-3.8 amended per Decision 5 | Shared infra imports OK, lifecycle imports forbidden |
| `runtime_status` is last-known | Sufficient for candidate selection, not authoritative for execution |
| Auto-export on mutation (mechanism, not policy) | admin CLI writes timestamped backup after every mutating operation |
| `agent_spec = NULL` means "no Agent management" | Not Ollama-specific — applies to any non-Agent-managed runtime |
| AP-3/AP-4 YAML fallback is temporary scaffolding | Not target architecture. Removed in AP-7 after all actors verified. |

---

## 4. Review Questions

| # | Question | Decision |
|---|----------|----------|
| 1 | Tools in S0? | Model-only for 3.4. `tools` table in WP 3.3bx2. |
| 2 | runtimes.yaml after deprecation? | Keep as `.legacy`. Recovery via export/import (or re-migrate from legacy + specs). |
| 3 | SQLite concurrency? | WAL mode + timeout=5.0. |
| 4 | S2 if DB missing? | Fail fast. No YAML fallback. |
| 5 | Ollama PK? | Synthetic `runtime_profile_id` (`ollama-qwen2.5:32b`). |
| 6 | container_image required? | Optional but populated from Agent Specs during migration. |
| 7 | Agent as EC? | Recommend formal S8 in Target Architecture. |
| 8 | AD-3.8? | Amended: shared infra OK, lifecycle forbidden. |
| 9 | Remote Agent DB access? | Option A now (S2 writes), Option D target (HTTP write in WP 3.9). |
| 10 | Sedcard population? | Not in 3.4. Schema ready. E³ populates performance. |
| 11 | Agent Spec round-trip? | `generate-specs --verify` compares generated vs originals. |

---

## 5. Affected Files

### 5.1 New Files (S0 Registry)

| File | Purpose | Est. Lines |
|------|---------|------------|
| `Gepetto/EC/registry/__init__.py` | Package init | ~2 |
| `Gepetto/EC/registry/models.py` | Data models | ~80 |
| `Gepetto/EC/registry/store.py` | RegistryStore: SQLite CRUD, WAL, timeout=5.0 | ~250 |
| `Gepetto/EC/registry/migrate.py` | runtimes.yaml + Agent Specs → DB migration | ~150 |
| `Gepetto/EC/registry/bootstrap.py` | Startup check + staleness warning | ~50 |
| `Gepetto/EC/registry/admin.py` | CLI: add, list, show, export, import, generate-specs | ~250 |
| `Gepetto/EC/registry/spec_generator.py` | Registry → Agent Spec YAML | ~100 |
| `Gepetto/EC/registry/tests/test_store.py` | Store CRUD + invariants | ~180 |
| `Gepetto/EC/registry/tests/test_migrate.py` | Migration validation | ~100 |
| `Gepetto/EC/registry/tests/test_spec_generator.py` | Spec round-trip | ~80 |

### 5.2 Changed Files (M²)

| File | Change | Est. Lines Δ |
|------|--------|------------|
| `Gepetto/M2/service.py` | Replace S2ProfilesClient with RegistryStore | ~60 |
| `Gepetto/M2/flow/execution_router.py` | Read endpoint from Registry, pass to S5 | ~20 |
| `Gepetto/M2/tests/test_profiles_api.py` | Update mocks, add 1:N test | ~40 |

### 5.3 Changed Files (S2)

| File | Change | Est. Lines Δ |
|------|--------|------------|
| `Gepetto/EC/router/config/runtimes_loader.py` | Add `load_from_registry()` | ~40 |
| `Gepetto/EC/router/core/runtime_manager.py` | Profiles from registry, status write-back | ~30 |
| `Gepetto/EC/router/service.py` | Init from registry, Ollama config | ~30 |
| `Gepetto/EC/router/api/ollama.py` | Read models from Registry | ~20 |
| `Gepetto/config/runtime.json` | Add spark + ollama sections | ~25 |

### 5.4 Changed Files (S5 Dynamic Endpoint)

| File | Change | Est. Lines Δ |
|------|--------|------------|
| `Gepetto/EC/workerbee/http_adapter.py` | Accept optional `llm_endpoint` | ~15 |
| `Gepetto/EC/workerbee/worker_loop.py` | Accept override | ~10 |
| `Gepetto/EC/workerbee/preflight.py` | Accept override | ~5 |

### 5.5 Documentation & Infrastructure

| File | Change |
|------|--------|
| `.gitignore` | Add `EC/registry/data/*.db`, `EC/registry/data/backups/` |
| `EC/router/config/runtimes.yaml` | Rename to `.legacy` |
| `Start_Gepetto_Workbench.ps1` | Add bootstrap check |
| `workspace/master.md` §4, §6 | Add S0, update Current Ops |
| `workspace/Phase3_Strategic_Plan.md` §4, §6, §7 | S0, AD-3.8 |

---

## 6. Dependencies & Risks

### 6.1 Dependencies

| Dependency | Status |
|------------|--------|
| `sqlite3` | ✅ Python stdlib |
| `pyyaml` | ✅ Already in requirements |
| M² + S2 import `EC.registry.store` | ✅ AD-3.8 amended |

### 6.2 Risks

| Risk | Impact | Mitigation |
|------|--------|-----------|
| S2 migration more invasive than expected | Medium | ProfileConfig stays identical. Fallback in AP-4 (removed in AP-7). |
| Generated specs diverge from expected format | Medium | `--verify` flag + round-trip test. |
| Ollama API migration breaks UI | Low | Same data, different source. E2E test. |

---

## 7. Work Packages

Branch: `feature/wp-3.4-service-registry`

**Guiding principle:** Each AP is self-contained. After every AP, the entire system is fully functional and testable. APs switch exactly one actor at a time. If development stops after any completed AP, the system is in a coherent state — never half-migrated.

### Phase Overview

```
Phase A  │ AP-0..2  │ Build foundation     │ No service touched. DB exists alongside.
         │          │                       │ System runs exactly as before.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase B  │ AP-3     │ M² umstellen         │ M² reads DB. S2 still on YAML.
         │          │ (Actor 1: read-only)  │ 1:N fixed. Qwen3-32B Worker UNBLOCKED.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase C  │ AP-4     │ S2 umstellen         │ S2 reads DB + writes status. Ollama API.
         │          │ (Actor 2: read+write) │ YAML no longer read by any service.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase D  │ AP-5     │ S5 Endpoint-Fix      │ Dynamic LLM endpoint. No hardcoded port.
         │          │ (Actor 3: S5 receive) │ TRT/SGLang/multi-device ready.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase E  │ AP-6     │ Tooling              │ Admin CLI, Spec Generator, Export/Import.
         │          │ (no service changes)  │ New model workflow operational.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase F  │ AP-7     │ Absicherung          │ Fail-Fast, Bootstrap in Startup,
         │          │ (hardening)           │ runtimes.yaml deprecation. Safe ONLY
         │          │                       │ because all actors are already switched.
─────────┼──────────┼───────────────────────┼──────────────────────────────────────
Phase G  │ AP-8     │ E2E + Docs           │ Full smoke test. Documentation.
```

### AP-0: Branch + Skeleton + Schema

**Goal:** Feature branch, package structure, SQLite schema.

**System state after AP-0:** Unchanged. New package exists but no service references it. 557 tests pass.

**Scope:**
- Create branch `feature/wp-3.4-service-registry` from `master`
- `Gepetto/EC/registry/` package: `__init__.py`, `models.py`, `store.py` (DB creation only)
- `Gepetto/EC/registry/data/` directory with `.gitkeep`
- `.gitignore` entry for `EC/registry/data/*.db` and `EC/registry/data/backups/`

**Test gate:** Package imports. DB file created with correct schema (2 tables, 3 indices, WAL mode). `pytest` baseline: 557 pass.

**Git:**
```powershell
cd D:\Lab
git checkout -b feature/wp-3.4-service-registry
# ... implement AP-0 ...
git add Gepetto/EC/registry/ .gitignore
git commit --no-verify -m "chore(ec): S0 registry package with SQLite schema"
```

### AP-1: RegistryStore CRUD + Invariants

**System state after AP-1:** Unchanged. Registry library exists and is tested. No service uses it.

### AP-2: Migration Tool + Bootstrap Check

**System state after AP-2:** DB populated with 21 instances, ~13 models, 16 with agent_spec. All services still on YAML.

### AP-3: M² umstellen (Actor 1)

**System state after AP-3:** M² reads Registry DB. S2 still on YAML. **Qwen3-32B Worker UNBLOCKED.**

> **Temporary migration exception (AP-3 only):** M² retains YAML fallback if DB missing. Migration scaffolding, not target architecture. Removed in AP-7.

### AP-4: S2 umstellen (Actor 2)

**System state after AP-4:** Both M² and S2 on Registry. YAML no longer read by any service.

> **Temporary migration exception (AP-4 only):** S2 retains YAML fallback if DB missing. Removed in AP-7.

### AP-5: Dynamic LLM Endpoint (Actor 3)

**System state after AP-5:** Dynamic endpoint active. No hardcoded port.

### AP-6: Tooling

**System state after AP-6:** Admin CLI, Spec Generator, Export/Import operational.

### AP-7: Absicherung

**System state after AP-7:** Fail-fast enforced. YAML deprecated. Bootstrap in startup.

### AP-8: E2E + Docs

**System state after AP-8:** WP 3.4 complete. Full E2E verified.

### AP Dependency Graph

```
AP-0 (Branch + Skeleton)
  │
  ▼
AP-1 (Store CRUD + Invariants)
  │
  ▼
AP-2 (Migration + Bootstrap)
  │
  ▼
AP-3 (M² → Registry)        ← Actor 1
  │
  ▼
AP-4 (S2 → Registry)        ← Actor 2
  │
  ▼
AP-5 (S5 dynamic endpoint)  ← Actor 3
  │
  ▼
AP-6 (Tooling)
  │
  ▼
AP-7 (Hardening)
  │
  ▼
AP-8 (E2E + Docs)
```

**No parallel APs.** Strictly sequential. If something breaks, exactly one AP is suspect.

### Estimated Scope

| AP | Phase | New | Changed | Est. Lines | Tests |
|----|-------|-----|---------|------------|-------|
| AP-0 | A | 4 | 1 | ~130 | 0 |
| AP-1 | A | 1 | 1 | ~430 | ~180 |
| AP-2 | A | 3 | 0 | ~290 | ~100 |
| AP-3 | B | 0 | 2 | ~100 Δ | ~40 Δ |
| AP-4 | C | 0 | 5 | ~145 Δ | ~30 Δ |
| AP-5 | D | 0 | 5 | ~60 Δ | ~20 Δ |
| AP-6 | E | 2 | 0 | ~370 | ~80 |
| AP-7 | F | 0 | 4 | ~40 Δ | manual |
| AP-8 | G | 0 | 3 | ~10 Δ | E2E |
| **Total** | | **10** | **21** | **~1575** | **~450** |

---

## 8. Testing Strategy

### Per-AP Verification Gates

| AP | Verification Gate |
|---|---|
| AP-0 | Package imports. Schema correct. 557 tests pass. |
| AP-1 | ~180 new unit tests pass. 557 existing unaffected. |
| AP-2 | Migration tests pass. `admin list` shows 21 entries. |
| AP-3 | M² tests pass. UI shows dual-runtime. Qwen3-32B Worker works. |
| AP-4 | S2 tests pass. Lifecycle on Spark. Ollama chat. Status in DB. |
| AP-5 | Worker with correct endpoint. No hardcoded port. |
| AP-6 | Spec round-trip. Export/Import. |
| AP-7 | Services reject missing DB. Startup checks. |
| AP-8 | Full E2E matrix (17 tests). |

---

## 9. Strategic Alignment

| Principle | Status |
|---|---|
| Target Arch §8 P-3: Epoptis must not intervene | ✅ S0 is EC Infrastructure |
| Target Arch §10: EC operational state | ✅ |
| **AD-3.8 (amended):** Shared infra OK, lifecycle forbidden | ✅ Honest, explicit |
| AD-3.9: M² boots without deps | ✅ Fail-fast, not silent creation |
| WP 3.3ax D-1: model_id canonical | ✅ model_id = PK in models |
| WP 3.3ax D-7: Push-based registry | ✅ S2 writes. Agent push in WP 3.9 |

---

## 10. Handoff to Next WP

After WP 3.4:

- **Qwen3-32B Worker** unblocked
- **5-file → 2-file** for chat-only models. Agent Specs generated.
- **Dynamic LLM endpoint** — TRT, SGLang, multi-device ready
- **WP 3.3bx2 (Toolshop)** adds `tools` table
- **WP 3.5 (Epoptis v0.1)** pure Observer, reads S0
- **WP 3.9 (Multi-Device)** HTTP write-endpoint for remote agents
- **AD-3.8** amended in Phase3 Strategic Plan
- **New model workflow:** `admin add-instance` → `generate-specs` → deploy
