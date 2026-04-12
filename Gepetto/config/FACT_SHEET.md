# Config Layer - Fact Sheet

**Component:** Gepetto.Config  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v0.1.0  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Stable (test count in loader tests)

---

## Interface

**Shared library — no HTTP service.** Consumers import `load_config()` or `get(key)`.

```python
from Gepetto.config.loader import load_config
cfg = load_config()
spark_host = cfg["spark"]["host"]
port = cfg["services"]["router"]["port"]
```

---

## Config Merge Order

```
runtime.json (defaults) → runtime.local.json (overrides) → ENV (highest priority)
```

1. `runtime.json` — committed defaults (safe for all machines)
2. `runtime.local.json` — gitignored, machine-specific overrides
3. `GEPETTO_*` ENV variables — highest priority, set by `Start_Gepetto_Workbench.ps1`

### runtime.json Keys

| Key | Purpose | Default |
|-----|---------|---------|
| `paths.python_bin` | Python venv path | `venv/Scripts/python.exe` |
| `paths.ui_root` | UI files directory | `EC/ui` |
| `paths.caddy_bin` | Caddy executable | `EC/caddy/caddy.exe` |
| `services.access.port` | S1 port | 8100 |
| `services.router.port` | S2 port | 8000 |
| `services.m2.port` | M² port | 8200 |
| `services.workerbee.port` | S5 port | 8300 |
| `services.caddy.port` | Caddy port | 8080 |
| `spark.host` | Spark IP | `127.0.0.1` (safe default) |
| `spark.agent_port` | Agent port | 8000 |
| `spark.endpoint` | Full Agent URL | `http://192.168.50.151:8000` |
| `spark.health_defaults` | Backoff schedule + timeout | 900s timeout |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `workspace_root` | Workspace root override | `""` (auto-detect) |

### ENV Overrides

| ENV Variable | Overrides | Purpose |
|---|---|---|
| `GEPETTO_SPARK_HOST` | `spark.host` | Spark IP portability |
| `GEPETTO_SPARK_ENDPOINT` | `spark.endpoint` | Full Agent URL |
| `GEPETTO_WORKSPACE_ROOT` | `workspace_root` | Workspace root |
| `GEPETTO_UI_ROOT` | `paths.ui_root` | UI files path |

---

## Key Concepts

- **BundleRoot:** Auto-detected by walking up from `__file__` looking for `config/runtime.json` marker
- **Path normalization:** All paths resolved to OS-native format relative to BundleRoot
- **No machine-specific IPs in Git:** `runtime.local.json` is gitignored; safe default = `127.0.0.1`

---

## Dependencies

**Requires:** None (stdlib only)  
**Used By:** Start script, S2 runtimes_loader, S5 http_adapter, M² service

---

## Gotchas

- **`runtime.local.json` gitignored** — must be created per machine from `runtime.local.template.json`
- **Safe default `127.0.0.1`** — without Spark connectivity, services run in degraded mode
- **ENV wins** — `Start_Gepetto_Workbench.ps1` exports ENV from config; ENV overrides everything

---

## Directory Structure

```
Gepetto/config/
├── loader.py                     # Config loader (merge, BundleRoot, ENV)
├── runtime.json                  # Committed defaults
├── runtime.local.json            # Machine-specific (gitignored)
├── runtime.local.template.json   # Template for new installs
└── tests/
    └── test_loader.py
```

---

## Test

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests\ -v
```
