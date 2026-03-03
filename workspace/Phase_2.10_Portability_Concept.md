# Phase 2.10 — Gepetto Portability

**Version:** v1.7.0 (WP 2.10.5 scope extension: Router ENV Bridge for Spark address injection)
**Date:** 2026-03-03
**Author:** Claude Opus (Concept + Consolidation), Sonnet (IST Analysis), ChatGPT + Gemini (Review)
**Status:** WP 2.10.1–2.10.4 Complete — WP 2.10.5 Ready for Execution
**Concept Template:** per DevelopmentconceptMaster.md

---

## 1. Context & Trigger

Migration from current development PC to ASUS ProArt P16 is planned. Before the actual move, Gepetto Workbench must be made **portable by design** — eliminating all hardcoded environment assumptions so it can run from any root path **given the same relative directory layout**.

**Trigger:** Planned hardware migration (new laptop).
**This phase (2.10):** Portability preparation only. No actual migration. No repo restructure.
**Next phase (2.11):** Git restructure + directory layout changes + actual migration to laptop.

---

## 2. Scope

### In Scope (Active Components Only)

| Component | Status | Portability (IST) | Key Issues |
|-----------|--------|-------------------|------------|
| Access Service | v1.4.3, 161 tests (excl. MCP dep) | ✅ Portabel (WP 2.10.2) | ENV override, templates, venv removed, test fixes |
| Router vNext | v1.2.0, 37 tests | ✅ Portabel (WP 2.10.3) | Safe defaults (localhost), imports standardized, docs updated |
| UI (Workbench) | v0.12.0 | 🟢 Bereits portabel | Nur Placeholder-Text kosmetisch |
| Caddy Proxy | — | 🔴 Caddyfile hardcoded | Absoluter UI-Root-Pfad, hardcoded Ports/IPs |
| Start_Gepetto_Workbench.ps1 | — | 🟡 Weitgehend portabel | Ports hardcoded, PYTHONPATH-Annahme |
| Python venv (Root) | Python 3.14 (current) | — | requirements.lock outdated, Access-eigenes venv obsolete |

### Out of Scope

| Item | Reason |
|------|--------|
| Gateway | Not integrated in Workbench, not current |
| CORDIS | Not integrated in Workbench |
| Epoptis | Future phase |
| Spark-side components | Separate hardware, separate repo, unchanged |
| New features | Portability only, zero feature work |
| Git repo restructure | Phase 2.11 |
| Actual laptop migration | Phase 2.11 |
| Profile system (home/vpn/lab) | Phase 2.11 (YAGNI for portability) |

---

## 3. Repository Layout (Unchanged in 2.10)

**Repo 1 (Architecture):** One Git repository containing both `workspace/` and `Gepetto/`.

```
<REPO_ROOT>\                    ← Today: D:\ai\, tomorrow: any path
├── workspace\                  ← master.md, concepts, specs
├── Gepetto\                    ← ★ BundleRoot: all runnable components
│   ├── config\                 ← NEW: central runtime config (this phase)
│   ├── var\                    ← NEW: logs, runtime data (this phase)
│   ├── services\access\
│   ├── services\router\
│   ├── System\ui\
│   ├── tools\caddy\
│   ├── venv\                   ← gitignored, bootstrapped (single venv)
│   ├── setup.ps1               ← NEW (this phase)
│   └── Start_Gepetto_Workbench.ps1  ← EXISTING (portabilized in this phase)
└── ...
```

**Repo 2 (Spark):** Separate Git repository. Unchanged in this phase.

**Key distinction:**
- **RepoRoot** = root of Repo 1 (today `D:\ai\`). Relevant for Git operations and PYTHONPATH.
- **BundleRoot** = `<RepoRoot>\Gepetto\`. Relevant for runtime. All config paths are relative to BundleRoot.

BundleRoot has no runtime dependency on anything outside `Gepetto\`.

---

## 4. Portability Contract (Hard Rules)

1. **No absolute paths in code.** Never. Not even "just for now."
2. **Machine-specific values live exclusively in config or ENV.** Ports, IPs, paths, hostnames.
3. **BundleRoot is auto-detected via marker file.** ENV (`GEPETTO_ROOT`) may override, never required.
4. **All runtime paths are relative to BundleRoot.**
5. **venv is never copied.** Always bootstrapped via `setup.ps1`.
6. **Logs go to `var/log/`** relative to BundleRoot (or configured).
7. **No silent downloads or magic install steps at startup.** Setup is setup, start is start.
8. **All services must be health-checkable** via HTTP endpoint.
9. **No feature work in this phase.** Only de-hardcoding + portability.
10. **Every change tested against Definition of Running.**
11. **Windows-first, no OS-specific traps.** Use `Join-Path`, no string concatenation with `\`. No drive letter assumptions.
12. **Directory layout unchanged in 2.10.** Git boundaries and relative directory structure stay as-is.

---

## 5. Design Decisions

### 5.1 BundleRoot Resolution

BundleRoot is identified by a **marker file**: `config\runtime.json`.

```
BundleRoot =
  1. ENV("GEPETTO_ROOT") if set and contains marker
  2. else: $PSScriptRoot (script's own directory)
  3. Validate: BundleRoot\config\runtime.json must exist
  4. If not found: fail fast with clear error message
```

### 5.2 Configuration Architecture

**Principle:** JSON for runtime config (stdlib `json` module, zero new dependencies). Existing service-level YAML configs remain.

#### Central Config (NEW)

```
Gepetto\config\
├── runtime.json                # Defaults (committed to git)
├── runtime.local.json          # Local overrides (gitignored)
└── runtime.local.template.json # Template for setup.ps1
```

#### Config Merge Order

```
config\runtime.json (defaults, committed)
  → config\runtime.local.json (local overrides, gitignored, optional)
    → ENV overrides (highest priority)
```

#### Minimal Config Keys (runtime.json v0.1)

```json
{
  "paths": {
    "logs_dir": "var/log",
    "data_dir": "var/data",
    "caddy_bin": "tools/caddy/caddy.exe",
    "python_bin": "venv/Scripts/python.exe",
    "caddyfile": "tools/caddy/Caddyfile",
    "ui_root": "System/ui"
  },
  "services": {
    "access": { "host": "127.0.0.1", "port": 8100 },
    "router": { "host": "127.0.0.1", "port": 8000 },
    "caddy":  { "host": "127.0.0.1", "port": 8080 }
  },
  "spark": {
    "endpoint": "http://127.0.0.1:8000",
    "timeout_ms": 5000
  },
  "workspace_root": "",
  "ui": {
    "open_browser": true
  }
}
```

**Notes:**
- All paths relative to BundleRoot, using **forward slashes** (OS-neutral). Scripts normalize to platform paths via `Join-Path` or `pathlib`.
- `workspace_root`: Configurable workspace for Access Service (today `D:\ai` in service.yaml). Empty = BundleRoot parent (auto-detect).
- Spark connectivity is **optional and non-fatal**. Default `127.0.0.1` is intentionally non-functional for remote Spark — activate via `runtime.local.json` or ENV.
- `ui_root` is stored relative. The Loader normalizes it to absolute. `start.ps1` exports the resolved value as `GEPETTO_UI_ROOT` for Caddy.

#### ENV Overrides

| ENV Variable | Maps to | Purpose |
|---|---|---|
| `GEPETTO_ROOT` | BundleRoot | Override auto-detect |
| `GEPETTO_ACCESS_HOST` | services.access.host | Host override |
| `GEPETTO_ACCESS_PORT` | services.access.port | Port override |
| `GEPETTO_ROUTER_HOST` | services.router.host | Host override |
| `GEPETTO_ROUTER_PORT` | services.router.port | Port override |
| `GEPETTO_CADDY_HOST` | services.caddy.host | Host override |
| `GEPETTO_CADDY_PORT` | services.caddy.port | Port override |
| `GEPETTO_SPARK_ENDPOINT` | spark.endpoint | Full Spark URL |
| `GEPETTO_WORKSPACE_ROOT` | workspace_root | Access Service workspace |
| `GEPETTO_UI_ROOT` | paths.ui_root | **Must be absolute path** (fail-fast if relative). `start.ps1` exports for Caddy |
| `GEPETTO_SPARK_HOST` | (derived from spark.endpoint) | Host portion of Spark endpoint. Injected into Router YAML loaders to override safe defaults. `start.ps1` extracts from config. |

#### Implementation Notes (from WP 2.10.1)

- **`GEPETTO_UI_ROOT` resolved by Loader:** The Loader normalizes `paths.ui_root` to an absolute OS path. `start.ps1` only exports the value as ENV for Caddy — no `Join-Path` computation needed.
- **`GEPETTO_UI_ROOT` absolute-only constraint:** ENV override enforces absolute paths; relative values cause immediate fail-fast with clear error message (Triangle Review decision).
- **`workspace_root` default resolution:** If empty or missing, the Loader sets it to BundleRoot parent (= RepoRoot, e.g. `Gepetto/` → parent dir). Access Service always receives a valid workspace path.
- **Host overrides:** `*_HOST` ENV vars added for all three services to support binding to `0.0.0.0` or other interfaces.
- **Backslash tolerance:** Path normalization accepts both forward and backslashes in config files, normalizing to OS-native format.

### 5.3 PYTHONPATH Strategy (Critical — from IST Analysis)

**Finding:** Router and Access productive code uses only relative imports. The `Gepetto.` package prefix appears only in the uvicorn start command, CLI `__main__` blocks, and some tests.

**Decision: Option A — PYTHONPATH = RepoRoot**

Change the start command from:
```
PYTHONPATH=D:\ai  uvicorn Gepetto.services.router.service:app
```
to:
```
PYTHONPATH=<RepoRoot>  uvicorn Gepetto.services.router.service:app
```

**Why Option A:** This is the minimal change. The folder must still be named `Gepetto` (which it is and remains in 2.10). The PYTHONPATH simply points to RepoRoot instead of a hardcoded `D:\ai`. This works for both Router and Access.

**Why not Option B (direct start without PYTHONPATH):** Would require restructuring the uvicorn command and potentially the `__init__.py` package chain. More invasive, better suited for Phase 2.11.

**Implication:** The folder name `Gepetto` is a soft constraint in Phase 2.10. Phase 2.11 (Git restructure) can address this if needed.

**Terminology:** RepoRoot = BundleRoot parent. PYTHONPATH = RepoRoot throughout this document and all WP artifacts.

**Test-Import Decision (WP 2.10.3):** All Router tests standardized on absolute `Gepetto.*` imports (not relative). Rationale: Relative imports in test directories are fragile across different pytest invocation methods. PYTHONPATH = RepoRoot ensures absolute imports work consistently.

**Spark Safe Defaults (WP 2.10.3):** All machine-specific Spark addresses removed from Git-committed YAML configs. Both `router.yaml` and `runtimes.yaml` default to `127.0.0.1`. Rationale: Spark will become a pluggable adapter; no home-network assumptions in repo. Remote Spark activated via ENV/`runtime.local.json` (WP 2.10.5). Without Spark, Router runs in degraded mode — this is intentional.

### 5.4 Caddyfile Strategy

Use **Caddy native environment variables**. The `start.ps1` exports values before starting Caddy.

Current Caddyfile (hardcoded):
```
:8080
root * D:\ai\Gepetto\System\ui
reverse_proxy 127.0.0.1:8100
reverse_proxy 127.0.0.1:8000
```

Target Caddyfile (portable):
```
:{$GEPETTO_CADDY_PORT}
root * {$GEPETTO_UI_ROOT}
handle_path /access/* { reverse_proxy {$GEPETTO_ACCESS_HOST}:{$GEPETTO_ACCESS_PORT} }
handle_path /router/* { reverse_proxy {$GEPETTO_ROUTER_HOST}:{$GEPETTO_ROUTER_PORT} }
```

### 5.5 Bootstrap vs. Start

**setup.ps1** (NEW — run once per machine):
- Validates BundleRoot (marker file check)
- Checks Python >= 3.12 (current environment uses 3.14; minimum set lower for portability)
- Creates single root venv, installs from `requirements.txt`
- Copies `runtime.local.template.json` → `runtime.local.json` if not exists
- Creates `var\log\` directory
- Validates Caddy binary exists
- Port sanity check
- Writes `var\log\setup.log`

**Start_Gepetto_Workbench.ps1** (EXISTING — portabilized in-place):
- Already has: Windows Terminal Panes, Legacy fallback, health monitoring, Ctrl+C shutdown, -NoBrowser/-Transcript/-Legacy flags
- ADD: Config Layer integration (load merged config via Python `loader.py` → JSON on stdout → PowerShell parses)
- ADD: Export resolved config values as ENV variables for Caddy
- CHANGE: All hardcoded ports (8100, 8000, 8080) → read from config
- KEEP: PYTHONPATH = RepoRoot (already dynamic via `Split-Path`, just needs validation)
- ADD: Spark address from `runtime.local.json` → exported as ENV for Router
- ADD: `var\log\startup.log` with resolved config
- KEEP: Monitoring loop, health checks, browser launch

**Design Decision:** The existing `Start_Gepetto_Workbench.ps1` is production-proven with Windows Terminal integration, monitoring, and graceful shutdown. Replacing it with a new `start.ps1` would discard working, tested code for no portability benefit. The actual portability issues (hardcoded ports, no config layer) are surgical fixes, not a rewrite.

### 5.6 Spark Address Injection (ENV Bridge)

**Problem:** WP 2.10.3 neutralized all Spark addresses in `router.yaml` and `runtimes.yaml` to safe defaults (`127.0.0.1`). WP 2.10.5 exports `GEPETTO_SPARK_ENDPOINT` from the central Config Layer. But the Router has no mechanism to consume this — it reads its own YAML configs only. This creates a "missing bridge" where the central Config Layer knows the Spark address but the Router doesn't.

**Decision: Central ENV Override (Option B from Triangle Review)**

The Router is not a standalone component — it runs as part of the Gepetto Workbench stack. The central Config Layer is the Single Source of Truth for machine-specific values. The Router respects this via a new ENV variable:

| ENV Variable | Effect in `router.yaml` Loader | Effect in `runtimes.yaml` Loader |
|---|---|---|
| `GEPETTO_SPARK_HOST` | Override `base_url` host in all backends with `spark` in their ID | Override `spark.host`, `ollama.endpoint` host, `ollama.health_url` host, all Heavy profile `endpoint`/`health_url` hosts |

**Mechanics:**
- `start.ps1` extracts the host portion from `spark.endpoint` in the merged config and exports it as `GEPETTO_SPARK_HOST`
- Both Router loaders check for `GEPETTO_SPARK_HOST` after loading YAML, before validation
- URL replacement is host-only: `http://127.0.0.1:11434` → `http://192.168.50.197:11434` (ports stay from YAML)
- If `GEPETTO_SPARK_HOST` is not set, YAML values are used as-is (safe defaults = degraded mode)
- No new config files, no YAML generation, no parallel override hierarchy

**Why not local YAML overrides (Option A)?** Would create a second machine-specific config location (`runtime.local.json` AND `runtimes.local.yaml`), violating Single Source of Truth. The Router is part of the Workbench — one config source for machine-specific values.

**Why not start.ps1 YAML generation (Option C)?** Makes the start script a config generator, adds YAML writing in PowerShell, creates hidden magic.

### 5.7 Spark Connectivity

Non-fatal. If Spark is unreachable, Gepetto logs a warning and continues. The Workbench remains functional for local operations. Router reports "degraded" health status — this is expected behavior without Spark.

---

## 6. IST Analysis — Consolidated Hardcoding Inventory

### 6.1 Critical (must fix for portability)

| # | File | Value | Category | Fix in WP |
|---|------|-------|----------|-----------|
| 1 | `tools/caddy/Caddyfile` | `root * D:\ai\Gepetto\System\ui` | absolute path | 2.10.4 |
| 2 | `tools/caddy/Caddyfile` | `127.0.0.1:8100`, `127.0.0.1:8000` | hardcoded IP+Port | 2.10.4 |
| 3 | `tools/caddy/Caddyfile` | `:8080` | hardcoded Port | 2.10.4 |
| 4 | `services/access/config/service.yaml` | `workspace.root: D:\ai` | absolute path | 2.10.2 ✅ |
| 5 | `Start_Gepetto_Workbench.ps1` | `$PythonPathParent = Split-Path -Parent $Root` | PYTHONPATH assumption | 2.10.5 |
| 6 | `Start_Gepetto_Workbench.ps1` | Ports 8100, 8000, 8080 (4+ locations) | hardcoded Ports | 2.10.5 |

### 6.2 High (should fix)

| # | File | Value | Category | Fix in WP |
|---|------|-------|----------|-----------|
| 7 | `services/access/config/service.yaml` | `192.168.50.197` (allowed_ips, ip_client_binding) | hardcoded Spark-IP | 2.10.2 ✅ |
| 8 | `services/access/start_http_adapter.ps1` | `Set-Location "D:\ai\Gepetto\services\access"` | absolute path | 2.10.2 ✅ |
| 9 | `services/access/config/claude_desktop_mcp.json` | `D:/ai/Gepetto/services/access/adapters/mcp_adapter.py` | absolute path | 2.10.2 ✅ (documented as machine-specific) |
| 10 | Router tests (1 file) | `test_config_loader.py` used relative imports, others absolute | Inconsistency | 2.10.3 ✅ (standardized all to absolute `Gepetto.*`) |
| 11 | `services/access/venv/` | Obsolete separate venv | structural | 2.10.2 ✅ |
| 12 | `requirements.lock` | Outdated (2025-10-30, 11 packages) | stale artifact | 2.10.5 |

### 6.3 Low / Cosmetic

| # | File | Value | Category | Fix in WP |
|---|------|-------|----------|-----------|
| 13 | `System/ui/js/panels/governance-panel.js` | `placeholder="D:\\ai\\Gepetto"` | cosmetic | 2.10.6 |
| 14 | `services/access/file_ops.py` | `Path("D:/ai")` in `__main__` block | dead code | 2.10.2 ✅ |
| 15 | Various docstrings | `D:/ai/workspace/...` examples | documentation | optional |
| 16 | `services/router/FACT_SHEET.md` | `$env:PYTHONPATH = "D:\ai"` | documentation | 2.10.3 ✅ |
| 17 | Router CLI `__main__` blocks (3 files) | `Gepetto.` prefix imports | dev convenience | No fix needed (works with PYTHONPATH=RepoRoot) |
| 18 | `services/router/config/router.yaml` | `192.168.50.197` Spark-IP | hardcoded LAN-IP | 2.10.3 ✅ (→ 127.0.0.1) |
| 19 | `services/router/config/runtimes.yaml` | `spark` hostname in all endpoints | machine-specific hostname | 2.10.3 ✅ (→ 127.0.0.1, field-based) |

### 6.4 Already Portable (no action needed)

| Component | Detail |
|-----------|--------|
| Access Service Python code | All `Path(__file__)` based config resolution |
| Router vNext Python code | All relative imports in production code |
| UI JS/HTML/CSS | All relative API paths via `config.js` → Caddy |
| Access data paths | `data/`, `pending_payloads/` relative to config dir |
| Router config loading | `Path(__file__).parent` based |
| Access config injection | `config_dir` parameter, testable |
| Router ENV overrides | `ROUTER_<SECTION>_<KEY>` pattern exists |
| Access ENV overrides | `ACCESS_CLIENT_ID` pattern exists |

---

## 7. Confirmed Health Endpoints

| Service | Direct Endpoint | Via Caddy | Response |
|---------|----------------|-----------|----------|
| Access Service | `GET http://<host>:8100/health` | `GET http://<host>:8080/access/health` | `{"status": "healthy", "service": "Gepetto Access Service", ...}` |
| Router vNext | `GET http://<host>:8000/api/health` | `GET http://<host>:8080/router/api/health` | `{"status": "healthy\|degraded\|...", "backends": {...}}` |
| Router Root | `GET http://<host>:8000/` | `GET http://<host>:8080/router/` | `{"status": "ok", "service": "gepetto-router"}` |
| UI | — | `GET http://<host>:8080/` | HTML page loads |

---

## 8. Work Packages (Refined)

### Pre-Execution: Git Branch ✅

```powershell
cd D:\ai
git checkout -b feature/2.10-portability
```

- All WPs commit to `feature/2.10-portability`
- One commit per WP (Conventional Commits: `feat(portability): ...`)
- Merge to `master` only after WP 2.10.7 (Validation) passes
- Tag: `v2.10.0` after merge

### Execution Order & Dependencies

```
Branch ──→ 2.10.1 (Config Layer) ──→ 2.10.2 (Access) ──→ 2.10.3 (Router) ──→ 2.10.4 (Caddy)
                                 ──→ 2.10.5 (Scripts) ──→ 2.10.6 (UI) ──→ 2.10.7 (Validation) ──→ Merge
```

2.10.1 is prerequisite for all. 2.10.2–2.10.4 can be done in any order after 2.10.1. 2.10.5 depends on 2.10.1. 2.10.6 is independent. 2.10.7 is last. Merge to master after all validation passes.

---

### WP 2.10.1 — Config Layer ✅

**Status:** Complete (30/30 tests passing)

**Scope:** Central configuration infrastructure.

| Deliverable | Detail | Status |
|-------------|--------|--------|
| `config/runtime.json` | Default config (committed) | ✅ |
| `config/runtime.local.template.json` | Template for local overrides | ✅ |
| `config/runtime.local.json` | Gitignored | ✅ |
| `config/loader.py` | Python: load JSON, merge local, apply ENV overrides, BundleRoot resolution, path normalization | ✅ |
| `config/__init__.py` | Package init | ✅ |
| `config/tests/test_loader.py` | 30 unit tests | ✅ |
| `.gitignore` update | Added `runtime.local.json`, `var/` | ✅ |

**Acceptance criteria — all met:**
- Config loader returns merged dict ✅
- ENV overrides work for all defined variables (ports, hosts, spark, workspace, ui_root) ✅
- BundleRoot resolution works via marker file ✅
- `workspace_root` defaults to BundleRoot parent when empty ✅
- `GEPETTO_UI_ROOT` enforces absolute-only with fail-fast ✅
- Path normalization handles both forward and backslashes ✅
- 30 unit tests passing ✅

---

### WP 2.10.2 — Access Service Portability ✅

**Status:** Complete (161/161 tests passing, excl. MCP dependency)

**Scope:** Remove hardcoded values, integrate config layer, cleanup.

| Deliverable | Detail | Status |
|-------------|--------|--------|
| `config/service.yaml` | `workspace.root`: ENV override via `ACCESS_WORKSPACE_ROOT`, template with placeholder | ✅ |
| `config/service.yaml` | Spark-IP `192.168.50.197` → ENV/config-driven | ✅ |
| `start_http_adapter.ps1` | `Set-Location` fixed to `$PSScriptRoot` | ✅ |
| `config/claude_desktop_mcp.json` | Documented as machine-specific (excluded from portability validation) | ✅ |
| `file_ops.py` | Removed hardcoded `Path("D:/ai")` from `__main__` block | ✅ |
| `http_adapter.py` | Ops-Router fix (discovered during implementation) | ✅ |
| `in_memory_store.py` | Revision fix (discovered during implementation) | ✅ |
| `services/access/venv/` | Removed obsolete separate venv, added to `.gitignore` | ✅ |
| Test fixes | Multiple test adjustments for ENV override behavior | ✅ |

**Acceptance criteria — all met:**
- Access Service starts with workspace.root from central config or ENV ✅
- 161/161 tests pass (excl. MCP dependency) ✅
- No absolute paths remain in Access code/config (except documented machine-specific: `claude_desktop_mcp.json`) ✅
- Obsolete venv removed ✅

---

### WP 2.10.3 — Router vNext Portability ✅

**Status:** Complete (37/37 tests passing)

**Scope:** Safe defaults for Spark addresses, test import standardization, documentation update. Scope consciously extended beyond original plan to include `runtimes.yaml` (approved in Triangle Review).

| Deliverable | Detail | Status |
|-------------|--------|--------|
| `tests/test_config_loader.py` | Relative imports → absolute `Gepetto.*` imports | ✅ |
| `config/router.yaml` | Spark-IP `192.168.50.197` → `127.0.0.1` (safe default) | ✅ |
| `config/runtimes.yaml` | All `spark` hostname → `127.0.0.1` (field-based, not global replace) | ✅ |
| `FACT_SHEET.md` | `D:\ai` → `<RepoRoot>`, degraded-mode documentation added | ✅ |
| PYTHONPATH strategy | Option A confirmed: PYTHONPATH = RepoRoot works for Router | ✅ |

**Scope extension (approved):** `runtimes.yaml` was not in original concept but added because `spark` hostname is equally machine-specific as a hardcoded IP. Portability Contract rule 2 requires all machine-specific values in config/ENV. Field-based edits only (host/endpoint/health_url fields), no global replace.

**Acceptance criteria — all met:**
- 37/37 Router tests pass ✅
- No `D:\ai` references in Router code/config/docs ✅
- No machine-specific IPs (`192.168.*`) or hostnames (`spark`) in YAML config values ✅
- Test imports consistent (all absolute `Gepetto.*`) ✅
- FACT_SHEET.md shows generic paths and documents degraded behavior ✅

---

### WP 2.10.4 — Caddy Portability ✅

**Status:** Complete (`caddy validate` passes with ENV variables)

**Scope:** Caddyfile uses Caddy-native environment variables. README updated.

| Deliverable | Detail | Status |
|-------------|--------|--------|
| `Caddyfile` | All hardcoded values → `{$ENV_VAR}` syntax | ✅ |
| `Caddyfile` | Kommentar-Header (DocType, Component, Phase, Contract) | ✅ |
| `README.md` | ENV variable table, generic paths, fallback route removed, verification snippet | ✅ |

**ENV variables consumed by Caddyfile:**

| Variable | Maps to | Supplied by |
|----------|---------|-------------|
| `GEPETTO_CADDY_PORT` | Listen port | start.ps1 / manual |
| `GEPETTO_UI_ROOT` | Static file root (must be absolute) | start.ps1 / manual |
| `GEPETTO_ACCESS_HOST` | Access Service host | start.ps1 / manual |
| `GEPETTO_ACCESS_PORT` | Access Service port | start.ps1 / manual |
| `GEPETTO_ROUTER_HOST` | Router vNext host | start.ps1 / manual |
| `GEPETTO_ROUTER_PORT` | Router vNext port | start.ps1 / manual |

**Acceptance criteria — all met:**
- `caddy validate` passes with ENV variables set ✅
- No hardcoded paths/IPs/ports in Caddyfile ✅
- README documents all required ENV variables ✅
- Handler order preserved (API before file_server) ✅

---

### WP 2.10.5 — Scripts & Dependencies

**Status:** ⬜ Ready for Execution

**Scope:** Legacy cleanup, curated dependencies, new bootstrap script, in-place portability of existing launcher.

**Execution order within WP:** 1–3 (delete) → 4 (requirements.txt) → 5 (delete lock) → 6 (setup.ps1) → 7 (Start_Gepetto_Workbench.ps1)

| # | Deliverable | Action | Detail |
|---|-------------|--------|--------|
| 1 | `start_gepetto_launcher.bat` | **Delete** | Gateway-era legacy, hardcoded paths, no relation to current Workbench |
| 2 | `start_system.ps1` | **Delete** | Debug menu referencing old start.ps1, obsolete |
| 3 | `start.ps1` (old) | **Delete** | Ollama-check + RAG placeholder from Phase 2.9, no Config Layer |
| 4 | `requirements.txt` | **New** | Curated top-level deps with pinned versions (not raw `pip freeze`). Includes fastapi, uvicorn, httpx, pydantic, pytest, fastmcp, pyyaml, etc. Derived from actual import analysis. |
| 5 | `requirements.lock` | **Delete** | Outdated (2025-10-30, Python 3.13, 11 packages), replaced by curated requirements.txt |
| 6 | `setup.ps1` | **New** | Bootstrap: BundleRoot validation, Python ≥ 3.12 check, venv creation, deps install, config template copy, var/log/ creation, Caddy binary check, setup.log |
| 7 | `Start_Gepetto_Workbench.ps1` | **In-place portabilize** | Config Layer integration, hardcoded ports → config values, ENV exports for Caddy/Router, startup.log |
| 8 | Router `config/loader.py` | **Extend** | If `GEPETTO_SPARK_HOST` set, override `base_url` host in Spark backends (~10 lines) |
| 9 | Router `config/runtimes_loader.py` | **Extend** | If `GEPETTO_SPARK_HOST` set, override `spark.host`, Ollama endpoint/health hosts, Heavy profile hosts (~15 lines) |
| 10 | `Start_Gepetto_Workbench.ps1` | **Add** | Extract Spark host from config, export as `GEPETTO_SPARK_HOST` (1 line) |

**Design Decision (from planning review):**
`Start_Gepetto_Workbench.ps1` is production-proven code with Windows Terminal Panes, monitoring loop, graceful shutdown, and CLI flags (`-NoBrowser`, `-Transcript`, `-Legacy`). The portability issues are surgical (hardcoded ports at ~10 locations, missing Config Layer call). Replacing it with a new `start.ps1` would discard working code for no benefit. The descriptive filename stays (generic `start.ps1` adds no value).

**Scope Extension (approved during execution):**
Deliverables 8–10 add the "ENV Bridge" for Spark address injection into the Router. WP 2.10.3 neutralized all Spark addresses to safe defaults, but created a missing bridge between the central Config Layer and the Router’s YAML configs. Without this bridge, Phase 2.10 would be portable but non-functional for Spark. The fix is minimal (~25 lines of Router code + 1 line in start.ps1) and follows the central Config Layer as Single Source of Truth. See Section 5.6 for design rationale.

**Acceptance criteria:**
- Legacy scripts (1–3, 5) deleted from repo
- `requirements.txt` contains curated top-level deps, `pip install -r requirements.txt` succeeds in clean venv
- `setup.ps1` creates working venv from scratch, writes `var/log/setup.log`
- `Start_Gepetto_Workbench.ps1` loads config via `loader.py`, all ports/hosts from config (zero hardcoded)
- PYTHONPATH = RepoRoot computed dynamically (already works, validated)
- Spark address configurable via `runtime.local.json` without code changes
- `var\log\startup.log` shows resolved config
- All services start and pass health checks (Definition of Running)
- Ollama reachable via Router when Spark address configured in `runtime.local.json`
- 37 existing Router tests still pass + new ENV-override tests pass

---

### WP 2.10.6 — UI Cosmetic

**Status:** ⬜ Pending

**Scope:** Minimal — UI is already portable.

| Deliverable | Detail |
|-------------|--------|
| `governance-panel.js` | Replace `placeholder="D:\\ai\\Gepetto"` with generic text |

**Acceptance criteria:**
- No `D:\ai` references in UI code

---

### WP 2.10.7 — Validation (Rename Tests)

**Status:** ⬜ Pending

**Scope:** Prove portability works.

| Deliverable | Detail |
|-------------|--------|
| `smoke_test.ps1` | Automated smoke test script reading config |
| Rename Test execution | Test matrix (see Section 9) |
| Test documentation | Results documented |

**Acceptance criteria:**
- All rename tests pass (see Section 9)
- All unit/integration tests pass from renamed paths
- `var\log\startup.log` shows correct BundleRoot for each path

---

## 9. Validation Strategy (Rename Tests)

### Test Matrix

| Test | Path | Validates |
|------|------|-----------|
| Baseline | `D:\ai\Gepetto\` | Nothing broke during implementation |
| Rename | `D:\ai_test\Gepetto\` | No hardcoded `D:\ai` references |
| Spaces in path | `D:\AI Lab\Gepetto\` | Proper path quoting/escaping |
| Different drive | `E:\gepetto_test\Gepetto\` (if available) | No drive letter assumptions |

### Procedure (per test)

1. Copy repo to test path
2. Run `setup.ps1` (creates fresh venv)
3. Run `Start_Gepetto_Workbench.ps1`
4. Execute `smoke_test.ps1` (all health endpoints)
5. Run unit/integration tests (161 Access + 37 Router)
6. All pass → test green

### Definition of Running

| Check | Endpoint | Expected |
|-------|----------|----------|
| Access direct | `GET http://127.0.0.1:8100/health` | 200, `"status": "healthy"` |
| Router direct | `GET http://127.0.0.1:8000/api/health` | 200, `"status": "healthy"` or `"degraded"` (without Spark) |
| UI via Caddy | `GET http://127.0.0.1:8080/` | HTML loads |
| Access via Caddy | `GET http://127.0.0.1:8080/access/health` | 200 |
| Router via Caddy | `GET http://127.0.0.1:8080/router/api/health` | 200 |

---

## 10. Phase Boundary

| Phase | Scope | Deliverable |
|-------|-------|-------------|
| **2.10 (this)** | Portability | Gepetto runs from any path on current PC (same relative layout, folder named `Gepetto`) |
| **2.11 (next)** | Migration + Git Restructure | Repo boundaries, layout changes, folder naming freedom, profile system, laptop move |

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Hidden hardcoded paths missed | Breaks on rename test | Systematic IST analysis done; multi-path rename tests |
| PYTHONPATH = RepoRoot fails | Router won't start | Tested and confirmed in WP 2.10.3 ✅ |
| Config layer adds complexity | Debugging harder | Minimal config, log resolved values at startup |
| Scope creep into Git restructure | Delays | Hard phase boundary (rule 12) |
| Port collision or stale processes | Startup fails | Start_Gepetto_Workbench.ps1 checks ports, prints owning PID |
| Spark offline blocks startup | Laptop unusable without Spark | Spark = non-fatal warning; degraded mode documented |
| Paths with spaces break scripts | Fails on some machines | Spaces-in-path rename test |
| Dual venv confusion | Wrong packages at runtime | Consolidated to single Root venv in WP 2.10.2 ✅ |
| Python 3.14 availability | New machine may not have 3.14 | Minimum set to 3.12+; 3.14 documented as current |
| Raw pip freeze creates non-portable requirements | OS-specific sub-deps | Curated top-level deps only in requirements.txt |

---

## 12. Answered Review Questions

| # | Question | Decision | Rationale |
|---|----------|----------|-----------|
| 1 | Config merge order? | Base → Local → ENV (no profiles) | YAGNI. Profiles deferred to 2.11. |
| 2 | Caddy download in setup? | Manual / checked-in binary | Contract rule 7. |
| 3 | requirements.txt? | One central file in BundleRoot | Single Root venv confirmed by IST. |
| 4 | Phase numbering? | 2.10 confirmed | Follows 2.9.7. |
| 5 | Caddyfile strategy? | Caddy native ENV variables | No custom templating. |
| 6 | Rename test sufficient? | Yes + spaces + drive letter | Comprehensive path validation. |
| 7 | PYTHONPATH strategy? | Option A: PYTHONPATH = RepoRoot | Minimal change; folder name constraint accepted for 2.10. |
| 8 | Single or dual venv? | Single Root venv | Access-eigenes venv is obsolete (IST confirmed). |
| 9 | Where is GEPETTO_UI_ROOT resolved? | Loader normalizes, start.ps1 exports | Triangle Review: Loader is source of truth, absolute-only ENV override. |
| 10 | workspace_root default? | Loader sets to BundleRoot parent (= RepoRoot) if empty | Ensures Access Service always has valid workspace. |
| 11 | Router test imports? | All absolute `Gepetto.*` imports | Relative imports in test dirs are fragile across different pytest invocation methods. PYTHONPATH = RepoRoot ensures consistency. |
| 12 | Spark addresses in YAML configs? | Safe defaults (`127.0.0.1`) in all committed configs | Spark will become a pluggable adapter. No home-network assumptions in repo. Remote Spark via ENV/`runtime.local.json`. |
| 13 | `runtimes.yaml` scope in 2.10.3? | Included (scope extension approved) | `spark` hostname is equally machine-specific as hardcoded IP. Portability Contract rule 2 applies. Field-based edits only. |
| 14 | Replace or portabilize `Start_Gepetto_Workbench.ps1`? | In-place portabilize | Production-proven code (WT panes, monitoring, shutdown). Portability issues are surgical (~10 hardcoded port refs + missing config layer). No benefit from rewrite. |
| 15 | Rename to `start.ps1`? | No, keep descriptive name | `Start_Gepetto_Workbench.ps1` says what it does. `start.ps1` is generic and adds no value. |
| 16 | Legacy scripts (`start_gepetto_launcher.bat`, `start_system.ps1`, `start.ps1`)? | Delete, not deprecate | Gateway-era relics with no relation to current Workbench. Deprecation adds confusion; clean delete is better. |
| 17 | How to inject Spark address into Router? | Central ENV override (`GEPETTO_SPARK_HOST`) | Three options evaluated: (A) local YAML overrides — rejected, violates Single Source of Truth. (B) ENV bridge — chosen, ~25 lines Router code, central config stays authoritative. (C) start.ps1 YAML generation — rejected, hidden magic. Router is not standalone; it’s part of the Workbench stack. |

---

## 13. Next Step

**WP 2.10.5 in progress (Deliverables 1–7 done, 8–10 pending).**
Remaining: Router ENV Bridge (8–9) + start.ps1 SPARK_HOST export (10) → Smoke Test → WP 2.10.6 → WP 2.10.7.
