# S0 Service Registry - Fact Sheet

**Component:** Gepetto.EC.Registry  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v0.1.0  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (266 tests)

---

## Interface

**Shared library — no HTTP service.** All consumers on Windows import `RegistryStore` directly. DB at `EC/registry/data/registry.db` (SQLite, WAL mode).

### RegistryStore API

| Method | Purpose | Returns |
|--------|---------|---------|
| `add_model(model)` | Register model (identity + sedcard) | None |
| `get_model(model_id)` | Lookup by model_id | `Model` or None |
| `list_models()` | All models | `list[Model]` |
| `update_model(model_id, **fields)` | Partial update | bool |
| `delete_model(model_id)` | Delete (fails if instances exist) | bool |
| `add_instance(inst)` | Register runtime instance | None |
| `get_instance(profile_id)` | Lookup by runtime_profile_id | `RuntimeInstance` or None |
| `list_instances()` | All instances | `list[RuntimeInstance]` |
| `list_instances_for_model(model_id)` | Instances for one model | `list[RuntimeInstance]` |
| `list_instances_by_device(device)` | Instances on device | `list[RuntimeInstance]` |
| `update_instance(profile_id, **fields)` | Partial update | bool |
| `delete_instance(profile_id)` | Delete instance | bool |
| `update_status(profile_id, status, endpoint=None)` | Status transition with invariant enforcement | bool |
| `get_instance_with_model(profile_id)` | Joined view | `InstanceWithModel` or None |
| `list_instances_with_models()` | All joined | `list[InstanceWithModel]` |
| `list_instances_with_models_for_device(device)` | Joined for device | `list[InstanceWithModel]` |
| `sync_ollama_instances(models_data, device)` | Sync Ollama models from Agent2 discovery | stats dict |
| `get_running_heavy_instance(device)` | Currently running Heavy | `InstanceWithModel` or None |

### Admin CLI

```powershell
$env:PYTHONPATH = "D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin list
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin show vllm-qwen32b-fp4
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin export --output backup.json
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin import --source backup.json
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin generate-specs --output D:\Lab\Spark\agent\specs\
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin generate-specs --output temp/ --verify
```

Auto-backup: every mutating CLI operation writes timestamped JSON to `data/backups/`.

---

## State

**DB:** `EC/registry/data/registry.db` (SQLite, WAL mode, Schema v1)

| Table | PK | Rows | Purpose |
|-------|-----|------|---------|
| `models` | `model_id` | 18 | Identity + sedcard (HuggingFace ID, display name, family, quant) |
| `runtime_instances` | `runtime_profile_id` | 22 | Deployment + state + agent_spec JSON |

### Status Transitions (runtime_instances.runtime_status)

```
idle → loading → running → idle
                    ↓
                  error → idle
```

### Data Models

| Dataclass | Purpose |
|-----------|---------|
| `Model` | Identity: model_id, display_name, family, parameter_count, quantization, sedcard fields |
| `RuntimeInstance` | Deployment: profile_id, model_id (FK), runtime, device, container, endpoint, scripts, capabilities (JSON), agent_spec (JSON), status |
| `InstanceWithModel` | Joined view for consumers (M², S2) |

---

## Dependencies

**Requires:** None (standalone library)

**Used By:**

| Consumer | Access Pattern | Purpose |
|----------|---------------|---------|
| S2 Router | Fresh `RegistryStore` per-request (BL-002) | Profile list, status write-back |
| M² Governance | Fresh connection per-request (WAL-safe) | Dynamic LLM endpoint resolution |
| Admin CLI | Direct | Management operations |
| Spec Generator | Via Admin CLI | Agent YAML generation |
| Migrate | Bootstrap | Initial DB population from YAML |

**AD-3.8 (amended):** M² may import `EC.registry` (shared infra). M² must NOT import `EC.workerbee`.

---

## Key Concepts

- **Shared Library:** No HTTP service — all consumers import directly. Cross-process safe via WAL mode.
- **Exclusive Slot:** Max 1 running Heavy per device, enforced atomically in `update_status()`. Ollama excluded (`ALWAYS_ON_RUNTIMES`).
- **Agent Specs:** Generated from Registry via `admin generate-specs`, not hand-written. Spark Agent reads YAML from disk.
- **WAL Mode:** Enables concurrent reads across processes (S2, M², CLI). Fresh connection per request avoids stale reads.

---

## Invariants

- Exclusive Slot: max 1 running Heavy per device (atomically enforced)
- Running Heavy MUST have non-empty endpoint
- Status transitions MUST follow valid transition map
- FK: `runtime_instances.model_id` → `models.model_id`
- Delete model MUST fail if instances reference it
- Ollama instances excluded from exclusive slot constraint
- WAL mode MUST be enabled (cross-process reads)

---

## Gotchas

- **No HTTP service** — consumers import library directly; no REST API
- **WAL mode required** — fresh `RegistryStore()` per-request for cross-process safety (not singleton)
- **agent_spec is JSON string** — use `.agent_spec_dict` property to parse
- **capabilities is JSON string** — use `.capabilities_dict` property
- **Auto-backup on CLI mutations** — `data/backups/` grows; periodic cleanup needed
- **`_DEFAULT_DB_PATH`** — monkeypatchable in tests; points to `EC/registry/data/registry.db`

---

## Directory Structure

```
Gepetto/EC/registry/
├── store.py              # RegistryStore (SQLite CRUD, invariants)
├── models.py             # Model, RuntimeInstance, InstanceWithModel
├── admin.py              # Admin CLI (list, show, add, export, import, generate-specs)
├── migrate.py            # DB bootstrap from legacy runtimes.yaml
├── bootstrap.py          # Schema creation
├── spec_generator.py     # Agent YAML generation from Registry
├── data/
│   ├── registry.db       # SQLite DB (gitignored except .gitkeep)
│   └── backups/          # Auto-backup JSONs
└── tests/                # 266 tests
    ├── test_store.py     # Store CRUD, invariants, exclusive slot
    ├── test_admin.py     # CLI commands
    ├── test_migrate.py   # Migration from YAML
    └── test_spec_generator.py  # YAML generation
```

---

## Test/Smoke

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\registry\tests\ -v

# Smoke
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin list
```
