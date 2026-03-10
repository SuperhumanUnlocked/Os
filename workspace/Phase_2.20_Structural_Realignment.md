# Phase 2.20 — Structural Realignment to Target Architecture

**Version:** v0.4.0
**Date:** 2026-03-10
**Author:** Claude (Concept) + ChatGPT (Architecture Review) + Gemini (Architecture Review)
**Review 1:** ChatGPT — ✅ incorporated
**Review 2:** Mirko — pending
**Implementation:** Claude (code) + Mirko (commits)
**Testing:** Mirko (production testing)
**Architecture Reference:** `D:\Lab\workspace\Target_Architecture.md` v1.0 (APPROVED)

---

## 1. Context

Phase 2.11 (Hardware Migration) is complete. The Target Architecture v1.0 is approved.

**This phase has ONE goal:** Take the functional Workbench stack (Access Service, Router, UI, Caddy, Config Layer) and reorganize it into the directory structure and naming of the Target Architecture. No new services, no new ports, no new APIs. Everything still works exactly like today — but the files live where they belong.

**Guiding principle:** No intentional behavior changes. Incidental wiring fixes (import paths, config references, script paths) are allowed where required by the move.

**This is NOT:**
- M² design or implementation (separate future phase)
- Gateway/WorkerBee/CORDIS analysis or integration (Phase 2.21)
- New functionality of any kind

**Phase sequence:**
- **2.20** — Structural Realignment of active Workbench to Target Architecture (this document)
- **2.21** — Substance check of legacy modules (Gateway, WorkerBee, CORDIS): Dump or Recycle decision
- **2.22** — Dump or Recycle execution

---

## 2. Current State (IST)

### 2.1 Current Directory Layout

```
Gepetto/
├── config/                    # S6 (Config Layer) — cross-cutting
├── CORDIS/                    # Legacy — not in Workbench
├── services/
│   ├── access/                # MIXED: S1 (File-Ops) + M² (Governance) + MK (Policy defs)
│   └── router/                # S2 (LLM Router)
├── System/
│   ├── gateway/               # Legacy — not in Workbench
│   └── ui/                    # S3 (Workbench UI) — wrong location
├── tests/
│   └── WorkerBee/             # Legacy tests
├── tools/
│   └── caddy/                 # S4 (Proxy)
├── WorkerBee/                 # Legacy — not in Workbench
├── setup.ps1
├── smoke_test.ps1
└── Start_Gepetto_Workbench.ps1
```

### 2.2 Problems with Current Layout

| Problem | Details |
|---------|---------|
| `services/access/` mixes three domains | File-Ops (S1), Governance (M²), Policy definitions (MK) all in one directory |
| `System/ui/` is in wrong parent | UI is an EC service (S3), not a "System" component |
| `System/` mixes old and new | Contains both `gateway/` (legacy) and `ui/` (active) |
| No tier distinction | Flat structure doesn't reflect two-tier architecture |
| Legacy modules at top level | `CORDIS/`, `WorkerBee/`, `tests/WorkerBee/` clutter the active repo |
| MK has no identity | Policy configs scattered across `access/config/` |
| No `m2/` directory exists | Governance code has no home — embedded in Access Service |

### 2.3 What Works Today (must keep working)

- Access Service on port 8100 (HTTP + MCP)
- Router vNext on port 8000
- Caddy on port 8080 (routes `/access/*`, `/router/*`, UI at `/`)
- UI served via Caddy
- `Start_Gepetto_Workbench.ps1` starts everything
- `smoke_test.ps1` validates health
- 182 Access tests, 47 Router tests, 30 Config tests — all green
- MCP adapter for Claude Desktop

---

## 3. Design

### 3.1 Target Directory Layout

```
Gepetto/
│
├── config/                             # S6 — Config Layer (STAYS on top-level)
│   ├── loader.py                       #   Documented exception: cross-cutting,
│   ├── runtime.json                    #   serves both ec/ and nervous/.
│   ├── runtime.local.json              #   Architecturally S6/EC, but practically global.
│   ├── tests/
│   └── __init__.py
│
├── ec/                                 # Tier 2 — Ergon Cheir (Execution)
│   ├── s1_fileservice/                 # S1 — File I/O (extracted from access/)
│   │   ├── file_ops.py
│   │   ├── write_executor.py
│   │   ├── adapters/
│   │   │   ├── http_adapter.py         # Main FastAPI app (one port, imports M² routes)
│   │   │   ├── http_endpoints_fileops.py
│   │   │   ├── http_common.py
│   │   │   ├── http_deps.py
│   │   │   └── mcp_adapter.py
│   │   ├── config/
│   │   │   └── claude_desktop_mcp.json
│   │   ├── tests/
│   │   └── __init__.py
│   │
│   ├── s2_router/                      # S2 — LLM Router (from services/router/)
│   │   ├── adapters/
│   │   ├── api/
│   │   ├── config/
│   │   ├── core/
│   │   ├── tests/
│   │   ├── service.py
│   │   └── __init__.py
│   │
│   ├── s3_ui/                          # S3 — Workbench UI (from System/ui/)
│   │   ├── css/
│   │   ├── js/
│   │   ├── config/
│   │   ├── docs/
│   │   └── index.html
│   │
│   └── s4_proxy/                       # S4 — Caddy (from tools/caddy/)
│       ├── Caddyfile
│       └── caddy.exe
│
├── nervous/                            # Tier 1 — Nervous System (Intelligence)
│   ├── m2/                             # M² — Orchestration (extracted from access/)
│   │   ├── identity/                   # Identity & Trust subsystem
│   │   │   ├── session_manager.py
│   │   │   └── stores/
│   │   ├── flow/                       # Flow Control subsystem
│   │   │   ├── confirmation_hub.py
│   │   │   └── http_endpoints_ops_pending.py
│   │   ├── policy/                     # Policy Enforcement subsystem
│   │   │   └── policy_engine.py
│   │   ├── boundary/                   # Boundary Gating subsystem
│   │   │   ├── http_endpoints_ops_workspace.py
│   │   │   └── (workspace logic from access_service.py)
│   │   ├── audit_logger.py             # Interim — moves to Epoptis later
│   │   ├── tests/
│   │   └── __init__.py
│   │
│   └── mk/                             # MK — Governance (policy ownership)
│       ├── policies/
│       │   ├── clients.yaml
│       │   ├── zones.yaml
│       │   └── service.yaml            # Policy parts (if split needed)
│       └── README.md
│
├── _legacy/                            # Parked legacy — NOT a Python package
│   ├── gateway/                        #   No __init__.py
│   ├── cordis/                         #   pytest-excluded
│   ├── workerbee/                      #   No imports allowed
│   └── tests_workerbee/               #   Deleted after Phase 2.22
│
├── setup.ps1
├── smoke_test.ps1
├── Start_Gepetto_Workbench.ps1
├── requirements.txt
└── __init__.py
```

### 3.2 Approach

Move files, fix imports, verify tests.

The existing code continues to work. We don't redesign M² as a service, we don't build new APIs, we don't change how requests are processed. We move files to where they belong and adjust import paths.

**What this achieves:**
- Every developer (human or AI) sees the Target Architecture in the filesystem
- M² Phase 0 is done — governance code has a home, ready for future service extraction
- Legacy modules are visibly parked, clearly marked for Phase 2.21
- MK ownership is physically manifest (policy configs in `nervous/mk/policies/`)

### 3.3 Key Decisions

| # | Decision | Rationale |
|---|----------|-----------|
| 1 | `ec/` and `nervous/` as top-level tier directories | Directly reflects Target Architecture two-tier model |
| 2 | `s1_fileservice`, `s2_router` etc. with prefix | Domain mapping instantly visible. Consistent naming. |
| 3 | Config stays at `Gepetto/config/` (not `ec/s6_config/`) | **Documented exception.** Config is cross-cutting — serves both `ec/` and `nervous/`. Architecturally S6/EC, but moving it would create ugly import paths everywhere for no functional gain. |
| 4 | `_legacy/` under `Gepetto/` | Same repo, same Git history, same commits. No `__init__.py`, no Python package. Pytest-excluded. Underscore prefix sorts it visually last. Deleted entirely after Phase 2.22. |
| 5 | `nervous/m2/` with four subsystem subdirectories | Matches Target Architecture §2a (Identity, Flow, Policy, Boundary). Physical structure ready for future M² service. |
| 6 | One FastAPI app, one port (8100) | No service split in 2.20. HTTP adapter stays in S1, imports M² routes. Same external surface. |
| 7 | `access_service.py` decomposition strategy | **Open decision point.** Whether this becomes a thin Composition Root delegating to S1+M², or gets split into separate service modules, will be decided during implementation when the code has been analyzed. Both options remain valid. |
| 8 | `_legacy/` has no `__init__.py` | Prevents accidental imports, pytest discovery, and any coupling to active code. |

---

## 4. Review Questions

| # | Topic | Question |
|---|-------|----------|
| 1 | `access_service.py` | Composition Root vs. full split — deferred to implementation. Any constraints Mirko wants to set now? |
| 2 | HTTP adapter shared modules | `http_common.py` and `http_deps.py` serve both S1 and M² endpoints. Keep in S1 (since it hosts the app) or create shared location? |
| 3 | `service.yaml` | Does this need splitting (service config → S1, policy parts → MK) or does the whole file move to one place? |
| 4 | Integration tests | Tests like `test_integration.py`, `test_http_integration.py` span S1+M². Separate `tests/integration/` directory or keep with S1? |
| 5 | `.env.local` and `runtime.local.json` | These reference paths. Need audit — which values change? |
| 6 | Fact sheets | Update existing fact sheets to reflect new paths, or create new ones per domain? |

---

## 5. Affected Files — Move Map

### 5.1 Access Service → S1 (File Service) + M² + MK

| Current Path | Target Path | Domain |
|-------------|-------------|--------|
| `services/access/file_ops.py` | `ec/s1_fileservice/file_ops.py` | S1 |
| `services/access/write_executor.py` | `ec/s1_fileservice/write_executor.py` | S1 |
| `services/access/adapters/http_adapter.py` | `ec/s1_fileservice/adapters/http_adapter.py` | S1 (main app) |
| `services/access/adapters/http_endpoints_fileops.py` | `ec/s1_fileservice/adapters/http_endpoints_fileops.py` | S1 |
| `services/access/adapters/http_common.py` | `ec/s1_fileservice/adapters/http_common.py` | S1 (shared — see Q2) |
| `services/access/adapters/http_deps.py` | `ec/s1_fileservice/adapters/http_deps.py` | S1 (shared — see Q2) |
| `services/access/adapters/mcp_adapter.py` | `ec/s1_fileservice/adapters/mcp_adapter.py` | S1 |
| `services/access/config/claude_desktop_mcp.*` | `ec/s1_fileservice/config/` | S1 |
| `services/access/access_service.py` | **Decision deferred** (see §3.3 #7) | S1 + M² |
| `services/access/session_manager.py` | `nervous/m2/identity/session_manager.py` | M² |
| `services/access/stores/*` | `nervous/m2/identity/stores/*` | M² |
| `services/access/policy_engine.py` | `nervous/m2/policy/policy_engine.py` | M² |
| `services/access/confirmation_hub.py` | `nervous/m2/flow/confirmation_hub.py` | M² |
| `services/access/adapters/http_endpoints_ops_pending.py` | `nervous/m2/flow/http_endpoints_ops_pending.py` | M² |
| `services/access/adapters/http_endpoints_ops_sessions.py` | `nervous/m2/identity/http_endpoints_ops_sessions.py` | M² |
| `services/access/adapters/http_endpoints_ops_workspace.py` | `nervous/m2/boundary/http_endpoints_ops_workspace.py` | M² |
| `services/access/audit_logger.py` | `nervous/m2/audit_logger.py` | M² (interim) |
| `services/access/access_admin.py` | `nervous/m2/admin.py` | M² |
| `services/access/config/clients.yaml` | `nervous/mk/policies/clients.yaml` | MK |
| `services/access/config/zones.yaml` | `nervous/mk/policies/zones.yaml` | MK |
| `services/access/config/service.yaml` | **Decision needed** (see Q3) | S1 or MK or split |

### 5.2 Router → S2

| Current Path | Target Path | Domain |
|-------------|-------------|--------|
| `services/router/*` | `ec/s2_router/*` | S2 |

Import update: `Gepetto.services.router` → `Gepetto.ec.s2_router`

### 5.3 UI → S3

| Current Path | Target Path | Domain |
|-------------|-------------|--------|
| `System/ui/*` | `ec/s3_ui/*` | S3 |

Update Caddyfile path reference.

### 5.4 Caddy → S4

| Current Path | Target Path | Domain |
|-------------|-------------|--------|
| `tools/caddy/*` | `ec/s4_proxy/*` | S4 |

Update Start script paths.

### 5.5 Legacy → _legacy/

| Current Path | Target Path | Notes |
|-------------|-------------|-------|
| `System/gateway/*` | `_legacy/gateway/*` | No `__init__.py`. Untouched. |
| `CORDIS/*` | `_legacy/cordis/*` | No `__init__.py`. Untouched. |
| `WorkerBee/*` | `_legacy/workerbee/*` | No `__init__.py`. Untouched. |
| `tests/WorkerBee/*` | `_legacy/tests_workerbee/*` | No `__init__.py`. Untouched. |

### 5.6 Tests — Move with Source

| Current Test | Target Path | Domain |
|-------------|-------------|--------|
| `access/tests/test_file_ops.py` | `ec/s1_fileservice/tests/` | S1 |
| `access/tests/test_write_executor.py` | `ec/s1_fileservice/tests/` | S1 |
| `access/tests/test_http_adapter.py` | `ec/s1_fileservice/tests/` | S1 |
| `access/tests/test_mcp_adapter.py` | `ec/s1_fileservice/tests/` | S1 |
| `access/tests/test_session_manager.py` | `nervous/m2/identity/tests/` | M² |
| `access/tests/test_session_request_store.py` | `nervous/m2/identity/tests/` | M² |
| `access/tests/test_policy_engine.py` | `nervous/m2/policy/tests/` | M² |
| `access/tests/test_granular_actions.py` | `nervous/m2/policy/tests/` | M² |
| `access/tests/test_confirmation_hub.py` | `nervous/m2/flow/tests/` | M² |
| `access/tests/test_root_enforcement.py` | `nervous/m2/boundary/tests/` | M² |
| `access/tests/test_workspace_management.py` | `nervous/m2/boundary/tests/` | M² |
| `access/tests/test_admin_cli.py` | `nervous/m2/tests/` | M² |
| `access/tests/test_access_gate.py` | TBD — integration test | Cross-domain |
| `access/tests/test_http_integration.py` | TBD — integration test (see Q4) | Cross-domain |
| `access/tests/test_integration.py` | TBD — integration test (see Q4) | Cross-domain |
| `router/tests/*` | `ec/s2_router/tests/*` | S2 |
| `config/tests/*` | `config/tests/*` | S6 (stays) |

---

## 6. Dependencies & Build Order

### Sequenced to Minimize Breakage

```
Step 1:  Create directory skeleton (ec/, nervous/, _legacy/)
Step 2:  Move legacy modules to _legacy/ (zero risk — not active)
Step 3:  Move UI → ec/s3_ui/ (static files, lowest import risk)
Step 4:  Move Caddy → ec/s4_proxy/, update Start script
Step 5:  Move Router → ec/s2_router/, fix imports
Step 6:  Create MK structure, move policy configs
Step 7:  Split Access Service → ec/s1_fileservice/ + nervous/m2/ + fix imports
         (THE HARD STEP — access_service.py strategy decided here)
Step 8:  Fix all remaining imports, update scripts, update Caddyfile
Step 9:  Run all tests, smoke test, MCP test
Step 10: Update documentation (fact sheets, master.md)
Step 11: Tag v2.20.0
```

### Risks

| Risk | Impact | Mitigation |
|------|--------|------------|
| Access Service decomposition breaks orchestration | Service doesn't start | Feature branch. Decide Composition Root vs. Split when code is analyzed. |
| Import path changes break 182 Access tests | Tests red | Batch fix with search-replace. Run pytest after each module move. |
| MCP adapter path changes break Claude Desktop | Claude loses file access | Update `claude_desktop_mcp.json`. Test immediately after move. |
| Start script path changes | Workbench doesn't start | Update `Start_Gepetto_Workbench.ps1`. Smoke test after. |
| Caddy route changes | UI/API unreachable | Update Caddyfile. Health check after move. |
| Python package resolution | Import errors | Ensure all `__init__.py` files in ec/, nervous/, subdirs. Test imports explicitly. |
| Path references in YAML/JSON configs | Silent failures | Audit `.env.local`, `runtime.local.json`, `service.yaml`, Caddyfile before final test. |

### Fallback

If the Access Service decomposition (Step 7) proves too risky mid-flight:
- Keep S1 + M² in same directory with clear sub-packages
- Still achieves naming/visibility goal, just without full physical separation
- Revisit in next phase

---

## 7. Implementation Order

| WP | What | Commit Message | Risk |
|----|------|----------------|------|
| 1 | Create directory skeleton | `refactor(structure): create target architecture directories` | None |
| 2 | Move legacy → `_legacy/` | `refactor(legacy): park gateway, cordis, workerbee in _legacy` | None |
| 3 | Move UI → `ec/s3_ui/` | `refactor(ui): move to ec/s3_ui` | Low |
| 4 | Move Caddy → `ec/s4_proxy/`, update scripts | `refactor(proxy): move to ec/s4_proxy` | Low |
| 5 | Move Router → `ec/s2_router/`, fix imports | `refactor(router): move to ec/s2_router` | Medium |
| 6 | Create MK, move policy configs | `refactor(mk): establish nervous/mk with policy configs` | Low |
| 7 | Decompose Access → S1 + M², move files, fix imports | `refactor(access): decompose into ec/s1_fileservice + nervous/m2` | **High** |
| 8 | Fix remaining imports, scripts, configs | `fix(imports): update all paths for target structure` | Medium |
| 9 | Full test suite + smoke + MCP | — (verification, no commit) | — |
| 10 | Update docs, fact sheets, master.md | `docs(structure): update for target architecture realignment` | Low |
| 11 | Tag `v2.20.0` | — | — |

**Branch strategy:** `feature/2.20-target-structure` off `master`. Merge after all tests green.

---

## 8. Testing Checklist

| # | Test | Expected | Status |
|---|------|----------|--------|
| 1 | S1 tests pass | All file-ops tests green | ⬜ |
| 2 | M² tests pass | All governance tests green | ⬜ |
| 3 | S2 tests pass | 47/47 | ⬜ |
| 4 | S6 tests pass | 30/30 | ⬜ |
| 5 | `Start_Gepetto_Workbench.ps1` | Access(8100) + Router(8000) + Caddy(8080) start | ⬜ |
| 6 | Health endpoints | 8100, 8000, 8080 all return 200 | ⬜ |
| 7 | UI loads | `http://127.0.0.1:8080/` renders Workbench | ⬜ |
| 8 | MCP: `access_list` | Claude Desktop gets file list | ⬜ |
| 9 | MCP: read/write cycle | Read + write + approve works | ⬜ |
| 10 | `smoke_test.ps1` | All checks pass | ⬜ |

### §16 Quality Gate

| Check | Question | Status |
|-------|----------|--------|
| §10 | Domain boundaries respected? S1 ≠ M² ≠ MK? | ⬜ |
| §8 | No new Five Prohibitions violations? | ⬜ |
| §11 | No forbidden cross-domain imports? | ⬜ |
| §6 | MK owns policy files, M² reads them? | ⬜ |
| §5 | No new stores created? | ⬜ |

---

## 9. Handoff Information

**Architecture:** `D:\Lab\workspace\Target_Architecture.md` v1.0
**This Concept:** `D:\Lab\workspace\Phase_2.20_Integration_Cleaning_Concept.md`
**Master:** `D:\Lab\workspace\master.md`

**The critical file:** `services/access/access_service.py` — the central orchestrator. Read before attempting WP 7. Decomposition strategy (Composition Root vs. Split) decided during implementation.

**Import pattern after move:**
```python
# Before
from Gepetto.services.access.file_ops import FileOps
from Gepetto.services.access.policy_engine import PolicyEngine
from Gepetto.config.loader import load_config

# After
from Gepetto.ec.s1_fileservice.file_ops import FileOps
from Gepetto.nervous.m2.policy.policy_engine import PolicyEngine
from Gepetto.config.loader import load_config  # unchanged — S6 stays
```

**`_legacy/` rules:**
- No `__init__.py` — not a Python package
- No imports from active code
- pytest excluded via `conftest.py` or CLI `--ignore`
- Untouched until Phase 2.21
- Deleted entirely after Phase 2.22

---

## Appendix A: Cleanup Accumulator

| # | Item | Location | Type |
|---|------|----------|------|
| 1 | `System/` empty after moves | `Gepetto/System/` | Remove empty dir |
| 2 | `services/` empty after moves | `Gepetto/services/` | Remove empty dir |
| 3 | `tools/` empty after Caddy move | `Gepetto/tools/` | Remove empty dir |
| 4 | `tests/` empty after legacy move | `Gepetto/tests/` | Remove if empty |
| 5 | `SMOKE_TEST_*.md` in access/ | Various | Evaluate: move or delete |
| 6 | `ACCESS_README.md`, `ACCESS-4-IMPLEMENTATION-SUMMARY.md` | `services/access/` | Archive relevant, delete rest |

---

## Appendix B: Decision Log

| # | Date | Decision | Rationale |
|---|------|----------|-----------|
| 1 | 2026-03-10 | Phase 2.20 = structural move only, no new services | Reduce complexity. M² design is separate phase. |
| 2 | 2026-03-10 | Three-phase approach: 2.20 (realign), 2.21 (analyze legacy), 2.22 (dump/recycle) | Don't mix working code refactoring with legacy archaeology. |
| 3 | 2026-03-10 | `_legacy/` for old modules, not deletion | Keeps code for Phase 2.21 analysis. Deleted after 2.22. |
| 4 | 2026-03-10 | Feature branch for entire restructuring | Allows rollback if something breaks. |
| 5 | 2026-03-10 | Config stays at `Gepetto/config/` | Cross-cutting. Moving to `ec/s6_config/` creates ugly imports for no gain. Documented exception. |
| 6 | 2026-03-10 | `access_service.py` strategy deferred to implementation | Need code analysis before deciding Composition Root vs. Split. |