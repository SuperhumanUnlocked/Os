# ---
# Header_Standard: "V1.4"
# Title: "Config Layer — Fact Sheet"
# DocType: "Spec"
# System: "Gepetto"
# Component: "Gepetto.Config"
# FilePath: "Gepetto/config/FACT_SHEET.md"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Config Layer — runtime.json + local overrides + ENV merge. Shared library, no service."
# Version: "1.0.0"
# DocID: "a1b2c3d4e5f6789001config0sheet001"
# Visibility: "Visible"
# ---

# Config Layer — Fact Sheet

**Component:** Gepetto.Config
**Fact Sheet Version:** v1.2.1
**Describes Code Version:** v1.1.1
**Last Updated:** 2026-08-31
**Maintainer:** Mirko Kubin
**Status:** Stable

---

## Interface

**Shared library — no HTTP service.** `load_config()` assembles canonical
sources, hydrates domain-scoped Pydantic projections, and returns immutable
`RuntimeConfig`. Raw merged dictionaries are internal to hydration.

```python
from Gepetto.config.loader import load_config
cfg = load_config()
spark_host = cfg.spark.host
port = cfg.services.router.port
```

---

## Config Merge Order

```
runtime.json (defaults) → runtime.local.json (overrides) → ENV (highest priority)
```

1. `runtime.json` — committed defaults (safe for all machines)
2. `runtime.local.json` — gitignored, machine-specific overrides
3. `GEPETTO_*` ENV variables — highest priority, set by the bootstrap campaign

Parse/object/path-assembly failures are `ConfigSourceError`; typed domain
failures are `ConfigValidationError`; a child whose deterministic normalized
fingerprint differs from `GEPETTO_CONFIG_FINGERPRINT` raises
`ConfigSnapshotMismatchError`. Invalid required values are never substituted
with defaults. Unknown top-level or domain fields are rejected as named,
sanitized `ConfigValidationError` failures rather than silently ignored.

### runtime.json Keys

| Key | Purpose | Default |
|-----|---------|---------|
| `paths.logs_dir` | Log directory | `var/log` |
| `paths.data_dir` | Data directory | `var/data` |
| `paths.caddy_bin` | Caddy executable | `EC/caddy/caddy.exe` |
| `paths.caddyfile` | Caddyfile path | `EC/caddy/Caddyfile` |
| `paths.ui_root` | UI files directory | `EC/ui` |
| `services.access.{host,port}` | S1 endpoint | `127.0.0.1:8100` |
| `services.router.{host,port}` | S2 endpoint | `127.0.0.1:8000` |
| `services.m2.{host,port}` | M² endpoint | `127.0.0.1:8200` |
| `services.workerbee.{host,port}` | S5 endpoint | `127.0.0.1:8300` |
| `services.caddy.{host,port}` | Caddy endpoint | `127.0.0.1:8080` |
| `spark.host` | Spark IP | `127.0.0.1` (safe default) |
| `spark.agent_port` | Agent port | `8000` |
| `spark.endpoint` | Full Agent URL | `http://127.0.0.1:8000` (safe default; real Spark IP via runtime.local.json / `GEPETTO_SPARK_ENDPOINT`) |
| `spark.timeout_ms` | Spark client timeout | `5000` |
| `spark.health_defaults` | Backoff schedule + timeout | 900s timeout |
| `ollama.endpoint` | Ollama URL | `http://127.0.0.1:11434` |
| `ollama.health_url` | Ollama health probe | `http://127.0.0.1:11434/api/tags` |
| `ui.open_browser` | Auto-open browser on start | `true` |

### ENV Overrides

| ENV Variable | Overrides | Cast | Notes |
|---|---|------|-------|
| `GEPETTO_ACCESS_HOST` | `services.access.host` | str | |
| `GEPETTO_ACCESS_PORT` | `services.access.port` | int | |
| `GEPETTO_ROUTER_HOST` | `services.router.host` | str | |
| `GEPETTO_ROUTER_PORT` | `services.router.port` | int | |
| `GEPETTO_CADDY_HOST` | `services.caddy.host` | str | |
| `GEPETTO_CADDY_PORT` | `services.caddy.port` | int | |
| `GEPETTO_M2_HOST` | `services.m2.host` | str | |
| `GEPETTO_M2_PORT` | `services.m2.port` | int | |
| `GEPETTO_WORKERBEE_HOST` | `services.workerbee.host` | str | |
| `GEPETTO_WORKERBEE_PORT` | `services.workerbee.port` | int | |
| `GEPETTO_SPARK_ENDPOINT` | `spark.endpoint` | str | |
| `GEPETTO_SPARK_HOST` | `spark.host` | str | Read directly from `os.environ` by the Router in three places; see the duplication note below |
| `GEPETTO_UI_ROOT` | `paths.ui_root` | str | **Must be absolute** (`ENV_ABSOLUTE_ONLY` guard) |
| `GEPETTO_ROOT` | BundleRoot resolution | path | Bypass marker-file walk; must point at a dir containing `config/runtime.json` — this is the **BundleRoot** (`<repo>\Gepetto`), **not** the repository root. Pointing it at the repo root makes `load_config()` raise. |

---

## Key Concepts

- **BundleRoot:** Auto-detected by walking up from `__file__` looking for `config/runtime.json` marker. Overridable via `GEPETTO_ROOT`.
- **Path normalization:** Keys under `paths.*` are resolved to OS-native absolute paths relative to BundleRoot (when `normalize_paths=True`, default).
- **Secret redaction:** `print_resolved_config()` redacts values whose key matches `secret`, `token`, `password`, `key`, or `credential`.
- **No machine-specific IPs in Git:** `runtime.local.json` is gitignored; safe default = `127.0.0.1`.

---

## Dependencies

**Requires:** Python stdlib + existing `pydantic` runtime dependency.
**Used By:**
- `Gepetto/EC/bootstrap/` (L3 ENV export to child services)
- `Gepetto/smoke_test.ps1` (ENV export for smoke runs)
- `Gepetto/EC/router/config/runtimes_loader.py` (Spark endpoint resolution)

S1 Access, M², S5 Worker, and Router independently hydrate this typed contract.
Bootstrap exports Caddy/process transport values plus the static fingerprint;
independent child hydration must agree with that fingerprint before use.

---

## Gotchas

- **`runtime.local.json` gitignored** — must be created per machine from `runtime.local.template.json`.
- **Safe default `127.0.0.1`** — without Spark connectivity, services run in degraded mode.
- **ENV wins** — the bootstrap campaign exports ENV from config; ENV overrides everything.
- **`GEPETTO_UI_ROOT` must be absolute** — relative path raises `ValueError` at load time.
- **`spark.host` and `spark.endpoint` are two spellings of one fact, and nothing keeps them in agreement.** Overriding only `spark.endpoint` in `runtime.local.json` leaves `spark.host` on its base default, so `GEPETTO_SPARK_HOST` exports a stale host. The deleted PowerShell launcher masked this for its entire life by re-parsing the host out of the endpoint URL — a second ENV-semantics authority that no longer exists, and is deliberately not reproduced in the bootstrap campaign. Open defect (Coding_Invariants §2.1); repair belongs in this layer, either by deriving `spark.host` from `spark.endpoint` or by retiring it as independent truth.

---

## Directory Structure

```
Gepetto/config/
├── loader.py                     # Config loader (merge, BundleRoot, ENV)
├── models.py                     # domain-scoped typed projections
├── errors.py                     # named source/validation/snapshot failures
├── env_registry.py               # governed source and direct-ENV registry
├── runtime.json                  # Committed defaults
├── runtime.local.json            # Machine-specific (gitignored)
├── runtime.local.template.json   # Template for new installs
└── tests/
    ├── test_loader.py            # source precedence/path/redaction
    ├── test_contract.py          # hydration/failure/fingerprint contract
    └── test_env_architecture.py  # direct-ENV architecture guard
```

---

## Test

```powershell
cd D:\Gepetto_Os
uv run --locked python -m pytest Gepetto\config\tests -v
```
