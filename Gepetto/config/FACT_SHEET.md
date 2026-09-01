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
**Fact Sheet Version:** v1.3.0
**Describes Code Version:** BL-139 AP-3 candidate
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
agent_endpoint = cfg.runtime_target.agent.endpoint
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
| `spark.endpoint` | Transitional current supplier for the neutral runtime target | `http://127.0.0.1:8000` (safe default; provision via runtime.local.json / `GEPETTO_SPARK_ENDPOINT`) |
| `spark.health_defaults` | Runtime health backoff schedule + timeout | 900s timeout |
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
| `GEPETTO_UI_ROOT` | `paths.ui_root` | str | **Must be absolute** (`SourceOverride.absolute_only`) |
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
- **Neutral projection** — admitted consumers use `RuntimeTargetConfig.project()` with semantic target, capability, and `mainhost` network context. Agent uses the supplier endpoint directly; Ollama and Registry Heavy retain their authoritative scheme/port/path while only the routable address is projected.
- **Retired facts** — `spark.host`, `spark.agent_port`, `spark.timeout_ms`, and `GEPETTO_SPARK_HOST` are rejected/absent rather than reinterpreted or defaulted. `test_connectivity.py` guards both the production surface and tracked test artifacts (fixtures/mocks/examples), which is the reintroduction path a production-only scan misses.
- **No `{}` domains** — an absent top-level domain is a named failure. Path normalization does not default `paths` to an empty section.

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
    ├── test_connectivity.py      # neutral projection + retired-fact guards
    ├── test_spark_defaulted.py   # provenance-based defaulted-endpoint warning
    └── test_env_architecture.py  # direct-ENV architecture guard
```

---

## Test

```powershell
cd D:\Gepetto_Os
uv run --locked python -m pytest Gepetto\config\tests -v
```
