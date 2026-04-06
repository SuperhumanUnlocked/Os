# Phase 3.4.1 — Unified Runtime Management: Concept

**Version:** v0.5 (post Code Review)  
**Date:** 2026-04-06  
**Author:** Claude  
**Review 1:** ChatGPT — ✅ APPROVED (v0.4 + 3 arch constraints + code review)  
**Review 2:** Gemini — ✅ APPROVED (v0.4 + 3 impl notes + code review)  
**Code Review:** ChatGPT + Gemini — ✅ completed (11 corrections integrated in v0.5)  
**Status:** APPROVED for execution  
**Implementation:** Claude  
**Testing:** Mirko (Windows + Spark E2E)

---

## 1. Context

WP 3.4x unified Heavy routing through M² `/execute`, but Ollama stayed on a separate path (UI → S2 direct, no M², no governance). Additionally, S2 manages Heavy lifecycle via SSH — a Windows→Linux remote-execution mechanism that doesn't generalize to Multi-Device.

Triangle Review + analysis produced the decision to clean up both problems in one pass: unify all routing through M², and move all runtime execution to a device-local Agent, eliminating SSH from S2 entirely.

**Key metric:** Net -440 LOC system-wide. SSH eliminated. One routing path. Dynamic model discovery.

Phase 3.4 overview:

| Phase | Title |
|-------|-------|
| **3.4.1** | Unified Runtime Management (this concept) |
| **3.4.2** | Multi-Agent Concept & Architecture Audit |
| **3.4.3** | Multi-Device Impediments |
| **3.4.4** | Agent1/Windows Spike & Runtime Tests |
| **3.4.5** | Agent1/Windows Implementation |

**In Scope (3.4.1):**
- AD-3.18: Device-local Agent as S2's execution adapter
- Agent2 (Spark): Unified runtime executor for ALL runtimes (Ollama + Heavy)
- Agent2: Dynamic Ollama model discovery (live from Ollama API, auto-sync to S0)
- S2: SSH elimination — RuntimeManager refactored to HTTP→Agent2
- S2: `ssh_runner.py` deleted, `SSHConfig` removed (~450 LOC reduction in S2)
- M² `/execute`: Generalized for all runtimes through existing pipeline
- MK: Ollama models in governance
- UI: Two chat segments → one unified chat interface
- Response normalization, `correlation_id`/`max_tokens` contract

**Not in Scope:**
- SGLang (hardware-specific, separate)
- Multi-Device implementation (3.4.2–3.4.5)
- Agent2 model-level load/unload (Ollama manages model memory itself)
- MK governance beyond `status: active` + `tools: false` for Ollama

---

## 2. Current State (IST Analysis)

### 2.1 What Works

| Path | Chain | Governance |
|------|-------|------------|
| Ollama Chat | UI → S2 `/api/ollama/chat` → Ollama | ❌ None, bypasses M² |
| Heavy Chat | UI → M² `/execute` → S2 `/api/chat` | S0 tools=false |
| Heavy Worker | UI → M² `/execute` → S5 `/run` | S0 tools=true + MK |
| Heavy Start | UI → S2 `/api/heavy/load` → RuntimeManager → **SSH** → Spark script | — |
| Heavy Stop | UI → S2 `/api/heavy/stop` → RuntimeManager → **SSH** → Spark script | — |

### 2.2 What's Missing / Broken

1. **AD-3.2 violation:** Ollama bypasses M².
2. **SSH in S2:** ~510 LOC SSH infrastructure. Doesn't generalize to Windows.
3. **S0 Ollama status is semantic lie:** Always `"running"`, regardless of daemon state.
4. **Static Ollama model registry:** Manual S0 entry. `ollama pull` doesn't appear, `ollama rm` leaves zombie.
5. **Agent not in TA:** Only Spec Resolver, no runtime management role.
6. **Two separate chat UIs** with different routing, storage, code paths.

### 2.3 Already Completed

- ✅ S0 Registry (WP 3.4) — Ollama models in DB
- ✅ S0-based routing in M² (WP 3.4x) — `capabilities.tools` drives routing
- ✅ S2 Ollama chat endpoints functional
- ✅ Worker governance pipeline (WP 3.3b)
- ✅ 1000 tests passing

---

## 3. Design

### 3.0 Architectural Role Formula (AD-3.18)

**This is the governing principle for Phase 3.4.1 and all subsequent Multi-Device work:**

| Component | Role | Responsibility | Inference Path? |
|-----------|------|---------------|-----------------|
| **M²** | Unified Entry Point | Flow orchestration, routing decision, policy enforcement | ✅ Yes |
| **S2** | Fachlicher Orchestrator | Runtime lifecycle coordination, model discovery, chat API forwarding | ✅ Yes |
| **Agent (per device)** | Local Runtime Executor | OS-native start/stop/status of local runtimes. Abstrahiert Betriebssystem. | ❌ **No** |

**Critical invariant: Agent is NOT in the inference path.** Chat traffic flows M² → S2 → Runtime (Ollama/vLLM/TRT). Agent is called only for lifecycle operations (start/stop/status) and model discovery. A crashed Agent does not interrupt running inference.

**AD-3.18 (formal):**

> Device-lokale Runtime-Kontrolle wird über einen lokalen Agenten abstrahiert. Der Agent ist der verlängerte Arm von EC/S2, adaptiert auf die jeweilige Plattform (Linux/Windows). S2 behält die fachliche Verantwortung für Runtime-Management, delegiert aber OS-nahe Lifecycle-Operationen per HTTP an den jeweiligen Device-Agenten. SSH ist Übergangstechnik und wird durch Agent-HTTP ersetzt.

**Agent taxonomy:**

| Agent | Device | OS | Runtimes |
|-------|--------|-----|----------|
| Agent2 | DGX Spark | Linux (ARM64) | Ollama, vLLM, TensorRT-LLM |
| Agent1 | ASUS ProArt P16 | Windows | TBD (Phase 3.4.4–3.4.5) |

### 3.1 Agent2 Failure Semantics

**What happens when Agent2 is down?**

| System Function | Agent2 UP | Agent2 DOWN |
|----------------|-----------|-------------|
| **Chat (Ollama)** | Works (M²→S2→Ollama) | **Works** — Agent not in inference path |
| **Chat (Heavy)** | Works (M²→S2→vLLM) | **Works** — Agent not in inference path |
| **Worker (Heavy)** | Works (M²→S5→vLLM) | **Works** — Agent not in inference path |
| **Heavy Start** | Works (S2→Agent2→script) | **Blocked** — cannot start new container |
| **Heavy Stop** | Works (S2→Agent2→script) | **Blocked** — cannot stop container |
| **Ollama Start/Stop** | Works (S2→Agent2→systemctl) | **Blocked** — cannot toggle Ollama service |
| **Container alive-guard** | Works (S2→Agent2→docker inspect) | **Degraded** — alive-guard returns None, health polling continues |
| **Ollama model discovery** | Works (Agent2→Ollama /api/tags) | **Degraded** — S0 retains last known state, no auto-sync |
| **M² /api/profiles** | Full data | **Partial** — S0 data available, Ollama sync skipped |

**Summary:** Agent2-Ausfall = **Lifecycle blockiert, Inference unberührt.** Already-running runtimes continue serving. S2 health-polls continue (HTTP to runtime, not via Agent). The system degrades gracefully — no crash, no data loss.

**S2 RuntimeManager behavior on Agent2 down:**
- `load_profile()`: Returns error "Agent2 unreachable, cannot start runtime"
- `stop()`: Returns error "Agent2 unreachable, cannot stop runtime"
- `_is_container_running()`: Returns `None` (conservative, keeps polling)

### 3.2 S0 Status Semantics for Ollama

**Three distinct states, not one ambiguous "running":**

| S0 Field | Meaning | Set by | Example |
|----------|---------|--------|---------|
| `status = "registered"` | Model exists in S0 (auto-synced from Agent2 discovery) | S0 auto-sync | `ollama pull` → model appears in S0 |
| `daemon_reachable` | Ollama service is up on the device | S2 health probe (existing `/api/tags` call) | `systemctl start ollama` → reachable |
| `model_loaded` | Model is warm in Ollama's RAM | Not tracked in Phase 3.4.1 (Ollama manages itself) | Future: Agent2 `/api/ps` proxy |

**Implementation:** `status` field in S0 `runtime_instances` table. For Ollama:
- Auto-synced models get `status = "registered"`
- S2's existing Ollama health probe (polls `/api/tags`) determines reachability at runtime
- No new S0 columns needed — `daemon_reachable` is a runtime query, not stored state

**Contrast with Heavy:** Heavy instances have `status = "idle" | "loading" | "running" | "error"` — these are lifecycle states managed by RuntimeManager. Ollama doesn't have this lifecycle (always-on service, auto-load models).

### 3.3 Approach

**Three cleanups in one pass:**

1. **Agent2 becomes local runtime executor** — manages ALL runtimes on Spark via HTTP API
2. **S2 loses SSH** — RuntimeManager refactored to HTTP→Agent2. `ssh_runner.py` deleted. ~450 LOC eliminated.
3. **M² routes all runtimes** — Ollama through existing `decide_route()` pipeline, no Sonderpfad.

### 3.4 Agent2 API Design

**Principle:** Agent2 executes local system operations. No business logic, no profile knowledge.

**Async discipline:** All `subprocess.run()` calls must be wrapped in `await asyncio.to_thread(subprocess.run, ...)` to avoid blocking FastAPI's event loop. (Code Review: ChatGPT)

**Script path config:** `SCRIPTS_DIR` loaded from ENV (`GEPETTO_SCRIPTS_DIR`, default `/opt/gepetto/profiles`), not hardcoded. Ensures Windows portability for Agent1. (Code Review: Gemini)

**Heavy runtime endpoints (replacing SSH):**

| Endpoint | Replaces | Action |
|----------|----------|--------|
| `POST /runtime/exec-script` | `ssh.execute_script(name, argv)` | `subprocess.run([scripts_dir/name] + argv)`. Script name must contain no path separators — filename only. Validated via `resolved.relative_to(base_dir)`. |
| `GET /runtime/container/{name}/running` | `ssh.execute("docker inspect ...")` | `subprocess.run(["docker", "inspect", ...])` |

**Ollama endpoints:**

| Endpoint | Action | Auth |
|----------|--------|------|
| `POST /runtime/ollama/start` | `subprocess.run(["sudo", "systemctl", "start", "ollama"])` | sudo required |
| `POST /runtime/ollama/stop` | `subprocess.run(["sudo", "systemctl", "stop", "ollama"])` | sudo required |
| `GET /runtime/ollama/status` | `subprocess.run(["systemctl", "is-active", "ollama"])` | no sudo needed |
| `GET /runtime/ollama/models` | Proxy to Ollama `GET /api/tags` | — |

**`/ollama/models` error semantics (Code Review: ChatGPT):**
- Ollama reachable, no models installed → `200 { "models": [], "reachable": true }`
- Ollama unreachable or error → `503 { "models": [], "reachable": false }`
- These two states MUST be distinguishable. An empty list is not an error.

**Total: 6 endpoints, ~200 LOC.** Pure local system calls.

### 3.5 S2 RuntimeManager Refactoring

Three SSH call sites replaced by HTTP to Agent2. RuntimeManager uses `httpx.AsyncClient` (already async context).

**HTTP error handling (Code Review: ChatGPT):** All Agent2 calls must use `resp.raise_for_status()` or explicit status checks. Never assume Agent2 returns JSON. Use internal helper methods `_agent_post()` / `_agent_get()` to avoid repeated `AsyncClient()` creation and ensure consistent error handling.

**Constructor change:** `ssh: SSHRunner` → `agent_url: str`. Agent URL from `SparkConfig.get_agent_url()`.

**`scripts_dir` removal from S2 (Code Review: ChatGPT):** S2 sends only script names to Agent2, never paths. `scripts_dir` is removed from `SparkConfig` and `runtime.json`. Agent2 owns the path locally via ENV.

**What stays in RuntimeManager:** State machine, health polling (already HTTP), warmup (already HTTP), Agent `/resolve` (already HTTP), S0 write-back, concurrency control.

**What gets deleted from S2:**

| File/Component | LOC | Action |
|---------------|-----|--------|
| `core/ssh_runner.py` | 400 | **Delete** |
| `SSHConfig` class | 10 | **Delete** |
| SSH config loading | 20 | **Delete** |
| `create_ssh_runner_from_config()` | 20 | **Delete** |
| SSH wiring in `service.py` | 10 | **Delete** |
| `SparkConfig.ssh` + `scripts_dir` | 10 | **Simplify** (keep host + agent_port only) |
| `spark.ssh` + `spark.scripts_dir` in `runtime.json` | 10 | **Delete** |
| **Total deleted** | **~480** | |
| HTTP calls + helpers added | ~30 | **New** |
| **Net S2 reduction** | **~450 LOC** | |

### 3.6 Dynamic Ollama Model Discovery

```
Agent2 GET /runtime/ollama/models → Ollama /api/tags → live list
    ↓
M² GET /api/profiles request triggers sync (NOT /execute):
    - Agent2 reachable=true, models=[] → valid empty state, removals execute
    - Agent2 reachable=true, models=[...] → register new, remove gone
    - Agent2 reachable=false → sync skipped, S0 retains last known state
    ↓
UI dropdown always reflects actual installed models
```

**Sync trigger location (Code Review: ChatGPT + Gemini — critical):** Sync runs ONLY on `GET /api/profiles` (model dropdown loading), NEVER on `POST /execute` (chat inference). The execution hotpath must not be burdened with Agent2/Ollama/DB side-effects. Every chat request would otherwise hit the 3s Agent2 timeout if Agent is slow.

**Sync semantics (IC-1):** Best-effort, idempotent, non-blocking. If Agent2 is unreachable (`reachable: false`), sync is skipped — no removals, no registration, no error. `/api/profiles` returns S0 data regardless.

**Empty list handling (Code Review: ChatGPT):** An empty model list from Agent2 with `reachable: true` is a valid state (all models removed from Spark). Sync must process removals even on empty lists. The check `if models:` is wrong — use `if reachable:` instead.

**Orphan strategy:** Auto-remove deletes `runtime_instances` rows only, not `models` rows. Model identity is preserved for governance history. Orphaned MK governance entries are logged, not blocking.

### 3.7 M² Routing

```
POST /execute (model_id, message, correlation_id, max_tokens)
→ S0: get_instances_by_model_id(model_id)           ← NO sync here
→ decide_route(): tools=true → S5, tools=false → S2  ← unchanged function
→ Ollama: tools=false → Chat route (automatic, no special-casing)
→ Forward: runtime=="ollama" → S2 /api/ollama/chat (correlation_id logged, max_tokens → num_predict)
         : else → S2 /api/chat (existing, unchanged)
→ Normalize response: { content, model, runtime, tokens, timing, correlation_id }
```

**Async HTTP (Code Review: ChatGPT):** All HTTP calls in M² async routes must use `httpx.AsyncClient`, never synchronous `httpx.get/post`. Blocking calls in `async def` freeze the event loop.

**Response normalization (Code Review: ChatGPT):** `_normalize_response()` must be built from verified S2 response shapes, not assumed. Before implementation: read actual S2 `/api/ollama/chat` and `/api/heavy/chat` responses and map fields from real data.

### 3.8 Key Decisions Summary

| # | Decision | Result |
|---|----------|--------|
| D1 | Ollama Routing | Through M² `/execute`, existing pipeline, no Sonderpfad |
| D2 | Agent Role | EC/S2 extended arm, NOT in inference path (AD-3.18) |
| D3 | Heavy Lifecycle | Migrated from S2/SSH to Agent2/HTTP. SSH eliminated. |
| D4 | Governance | Ollama in MK pipeline, same as Heavy |
| D5 | Model Discovery | Dynamic: Agent2 → Ollama `/api/tags` → auto-sync S0 |
| D6 | `/execute` Contract | `correlation_id` logged, `max_tokens` → `num_predict` |
| D7 | S0 Status | `"registered"` (static, synced). Reachability = runtime query. |
| D8 | Response Format | M² normalizes to uniform schema |

---

## 4. Review Questions

All architectural decisions resolved. Open implementation questions:

| # | Question | Resolution |
|---|----------|------------|
| 1 | Agent2 deployment order | Deploy and verify on Spark BEFORE S2 SSH removal |
| 2 | Multi-instance lookup | `get_instances_by_model_id()` returns list. M² picks by runtime preference or running status. |
| 3 | Agent2 auth | Same LAN boundary as existing Agent. No auth. Documented as tech debt. |
| 4 | Ollama model sync edge cases | Auto-register = additive. Auto-remove = subtractive. MK orphans logged, not blocking. |

---

## 4b. Implementation Constraints (Triangle Review + Code Review)

**These constraints are mandatory for implementation. Violation = stop and fix.**

### Architectural Constraints (Triangle Review)

**IC-1: `/api/profiles` sync is best-effort, idempotent, non-blocking.**  
If Agent2 or Ollama unreachable: sync skipped, `/api/profiles` returns S0 data. No UI blockade.

**IC-2: `get_instances_by_model_id(device=None)` uses deterministic selection with optional device filter.**  
Selection order: (1) running instance on target device, (2) preferred runtime (vLLM > TRT > Ollama), (3) first registered, (4) fail closed. Device parameter optional — omit for single-device, required for multi-device (3.4.2+).

**IC-3: `worker_governance.yaml` for Ollama = intentional temporary placement.**  
Ollama is chat-only. Placement in worker governance is deliberate reuse, documented as comment in YAML.

**IC-7: M² must not accumulate lifecycle logic.**  
M² performs entry, routing, contract normalization, sync triggering. Device-executor logic stays in S2 and Agent.

### Agent2 Constraints (Code Review)

**IC-4: All subprocess calls use `shell=False` and `asyncio.to_thread()`.**  
`subprocess.run()` must never run directly in `async def`. Always wrap: `await asyncio.to_thread(subprocess.run, ...)`. Arguments as arrays, never strings.

**IC-8: `SCRIPTS_DIR` from ENV, not hardcoded.**  
`os.getenv("GEPETTO_SCRIPTS_DIR", "/opt/gepetto/profiles")`. Ensures Agent1/Windows portability.

**IC-9: `systemctl start/stop` requires `sudo`. `is-active` does not.**  
Start/stop commands: `["sudo", "systemctl", "start", "ollama"]`. Status: `["systemctl", "is-active", "ollama"]`.

**IC-10: Script name validation — filename only, no path separators.**  
Reject any script name containing `/` or `\`. Validate via `resolved.relative_to(base_dir)`, not string prefix.

**IC-11: `/ollama/models` must distinguish unreachable from empty.**  
`reachable: true` + empty list = valid (no models installed). `reachable: false` = error (503). Never return empty list for both states.

### M²/S2 Constraints (Code Review)

**IC-5: Ollama sync trigger is `GET /api/profiles` ONLY. Never `POST /execute`.**  
The execution hotpath must not call Agent2 for sync. Every chat request would hit Agent2 timeout. IC-5 comment in code: intentional REST side-effect on read path.

**IC-6: UI must show runtime type after consolidation.**  
Unified chat needs runtime badges/labels so operator knows Ollama vs Heavy/Worker.

**IC-12: All M² HTTP calls must use `httpx.AsyncClient`.**  
No synchronous `httpx.get/post` in `async def` routes. Blocking calls freeze the event loop.

**IC-13: `_normalize_response()` must be built from verified response shapes.**  
Read actual S2 Ollama and Heavy chat responses before building the mapper. Do not assume field names.

**IC-14: Agent2 HTTP calls in RuntimeManager use helper methods.**  
`_agent_post(path, json)` and `_agent_get(path)` with `raise_for_status()`, proper timeout, and error context. No repeated `AsyncClient()` construction.

**IC-15: `scripts_dir` removed from S2/SparkConfig.**  
S2 sends script names only. Agent2 resolves paths locally from ENV. No path knowledge leaks into Main repo.

---

## 5. Affected Files

### 5.1 Architecture & Governance

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `workspace/Target_Architecture.md` | Main | AD-3.18, Agent role formula | ~20 |
| `MK/policies/worker_governance.yaml` | Main | Ollama model entries | ~20 |

### 5.2 Agent2 — Unified Runtime Executor

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `agent/app/api/runtime.py` | Spark | **New:** 6 endpoints | ~200 |
| `agent/app/main.py` | Spark | Mount runtime router | ~5 |
| `agent/app/core/models.py` | Spark | Runtime request/response models | ~30 |
| `agent/tests/test_runtime.py` | Spark | Tests | ~120 |

### 5.3 S2 — SSH Elimination

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `EC/router/core/ssh_runner.py` | Main | **Delete entirely** | -400 |
| `EC/router/core/__init__.py` | Main | Remove SSH exports | -15 |
| `EC/router/core/runtime_manager.py` | Main | SSH→HTTP, constructor change | ~-40, +25 |
| `EC/router/config/runtimes_schema.py` | Main | Delete `SSHConfig`, simplify `SparkConfig` | -15 |
| `EC/router/config/runtimes_loader.py` | Main | Remove SSH config loading | -20 |
| `EC/router/service.py` | Main | Remove SSH creation, pass `agent_url` | -10 |
| `config/runtime.json` | Main | Remove `spark.ssh` block | -5 |
| S2 tests | Main | Update mocks | ~50 Δ |

### 5.4 S0 Registry

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `EC/registry/store.py` | Main | `get_instances_by_model_id()`, Ollama auto-sync | ~40 |
| `EC/registry/tests/` | Main | Tests | ~40 |

### 5.5 M² Routing Generalization

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `M2/service.py` | Main | `/execute` generalized, response normalization, sync trigger | ~80 |
| `M2/tests/test_service.py` | Main | Routing tests | ~100 |

### 5.6 UI Consolidation

| File | Repo | Change | Est. LOC |
|------|------|--------|----------|
| `EC/ui/js/panels/chat-panel.js` | Main | Remove segment switch | ~-100 |
| `EC/ui/js/panels/chat-ollama-view.js` | Main | **Delete** | -570 |
| `EC/ui/js/panels/chat-heavy-view.js` | Main | Becomes unified ChatView | ~+50 |
| `EC/ui/js/services/m2-client.js` | Main | All chat through M² | ~+10 |
| `EC/ui/js/services/router-client.js` | Main | Remove Ollama methods | -20 |
| `EC/ui/css/chat.css` | Main | Remove segment styles | -30 |

### 5.7 Net Impact

| Area | Added | Deleted | Net |
|------|-------|---------|-----|
| Agent2 (Spark) | +355 | 0 | +355 |
| S2 Router (Main) | +75 | -505 | **-430** |
| S0 Registry | +80 | 0 | +80 |
| M² | +180 | 0 | +180 |
| UI | +60 | -720 | **-660** |
| Docs | +35 | 0 | +35 |
| **Total** | **+785** | **-1225** | **-440** |

---

## 6. Dependencies

```
Stream A — Agent2 (Spark repo)
  AP-2 → AP-3 → Deploy to Spark

Stream B — S2 SSH Elimination (Main, requires Stream A deployed)
  AP-4 → AP-5 → AP-6

Stream C — M²/S0 Pipeline (Main, parallel to Stream B)
  AP-7 → AP-8 → AP-9 → AP-10

Stream D — UI (Main, requires Stream C)
  AP-11 → AP-12

Stream E — Integration
  AP-13 → AP-14
```

---

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Agent2 unreachable during refactoring | Heavy start/stop blocked | Deploy + verify Agent2 BEFORE SSH deletion. Feature branch rollback. |
| Ollama auto-sync registers unwanted models | Unintended models in dropdown | Auto-registers with `tools: false` only. Operator can remove via admin CLI. |
| RuntimeManager refactoring breaks Heavy lifecycle | Cannot start/stop containers | 51 S2 tests + targeted new tests. E2E before merge. |
| Agent2 becomes systemkritisch | Lifecycle depends on Agent2 | Agent NOT in inference path. Running runtimes unaffected. Clear degraded-mode behavior. |
| UI consolidation loses features | Chat regression | HeavyView becomes base. Ollama features absorbed, not rewritten. |

---

## 8. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| Agent2 deployment fails | S2 keeps SSH temporarily. Agent2 rescheduled. All other streams proceed. |
| S2 refactoring breaks Heavy | Revert RuntimeManager. SSH code in git history. |
| Ollama auto-sync data issues | Disable sync. Manual S0 registration (status quo). |
| UI too complex for one WP | Ship backend as v3.4.1.0. UI as v3.4.1.1. |

---

## 9. Work Packages (Phase 3.4.1)

### 9.1 Execution Strategy

This WP spans 14 APs across two repos. Per Gemini's recommendation, plan for **3 implementation chats with handoffs:**

| Chat | Scope | APs | Repo |
|------|-------|-----|------|
| **Chat 1** | Agent2 infrastructure | AP-0, AP-1, AP-2, AP-3 | Spark + Main (docs only) |
| **Chat 2** | S2 refactoring + M²/S0 pipeline | AP-4, AP-5, AP-6, AP-7, AP-8, AP-9, AP-10 | Main |
| **Chat 3** | UI consolidation + E2E + closure | AP-11, AP-12, AP-13, AP-14 | Main + Spark (E2E) |

Each chat ends with a handoff artifact per development lifecycle.

### 9.2 AP Table

| AP | Title | Content | Repo | Depends | Commit |
|----|-------|---------|------|---------|--------|
| **AP-0** | Feature Branches | `feature/unified-runtime-agent` in both repos. **Created during concept persist (Step 5), before Chat 1.** | Both | — | — |
| **AP-1** | AD-3.18 + TA Update | AD-3.18 in Target_Architecture.md. Role formula. Agent taxonomy. | Main | AP-0 | `docs(ta): AD-3.18 device-local agent` |
| **AP-2** | Agent2 Runtime Endpoints | New `agent/app/api/runtime.py`: exec-script, container-status, ollama start/stop/status/models. All subprocess via `asyncio.to_thread()` (IC-4). `SCRIPTS_DIR` from ENV (IC-8). sudo for start/stop (IC-9). `/ollama/models` distinguishes reachable/unreachable (IC-11). Mount in main.py. | Spark | AP-0 | `feat(agent): unified runtime executor` |
| **AP-3** | Agent2 Tests | Unit tests for all 6 endpoints (mock subprocess, mock Ollama API). | Spark | AP-2 | `test(agent): runtime endpoint tests` |
| **AP-4** | S2 RuntimeManager Refactoring | Replace 3 SSH call sites with HTTP→Agent2 via `_agent_post()`/`_agent_get()` helpers (IC-14). Constructor: `ssh` → `agent_url`. | Main | AP-3 deployed | `refactor(router): SSH to Agent2 HTTP` |
| **AP-5** | S2 SSH Deletion | Delete `ssh_runner.py`, `SSHConfig`, SSH config loading, SSH wiring. Simplify `SparkConfig` (keep host + agent_port only). Remove `scripts_dir` from SparkConfig + runtime.json (IC-15). | Main | AP-4 | `refactor(router): delete SSH infrastructure` |
| **AP-6** | S2 Regression Tests | Update mocks SSH→HTTP. All 51 router tests pass. | Main | AP-5 | `test(router): update for Agent2 HTTP` |
| **AP-7** | S0 Lookup + Auto-Sync | `get_instances_by_model_id(model_id, device=None)` with deterministic ORDER BY (IC-2). Ollama auto-sync: register new, remove gone. Empty list with `reachable=true` triggers removals (IC-11). Orphan: delete instances, keep models. Tests. | Main | AP-0 | `feat(registry): instance lookup + Ollama sync` |
| **AP-8** | MK Governance | Ollama models in `worker_governance.yaml`. | Main | AP-0 | `feat(mk): Ollama model governance` |
| **AP-9** | M² Routing Generalization | `/execute` generalized for all runtimes. Ollama sync on `/api/profiles` ONLY, not `/execute` (IC-5). Response normalization from verified S2 shapes (IC-13). Async HTTP (IC-12). `correlation_id` logged, `max_tokens` → `num_predict`. | Main | AP-7, AP-8 | `feat(m2): generalize /execute` |
| **AP-10** | M² Tests | Ollama success, daemon-down, unknown model, Heavy regression, contract pass-through. | Main | AP-9 | `test(m2): Ollama routing + regression` |
| **AP-11** | UI: Unified Chat View | Delete segment switch + `chat-ollama-view.js`. HeavyView → unified ChatView. All chat through M². Single storage key. | Main | AP-9 | `feat(ui): unified chat view` |
| **AP-12** | UI: Model Selector | Dropdown shows all runtimes from M² `/api/profiles`. Runtime badge (IC-6). Remove RouterClient Ollama methods. | Main | AP-11 | `feat(ui): unified model selector` |
| **AP-13** | E2E Full Stack | M²→S2→Ollama, M²→S5 Worker, Agent2 start/stop, UI unified chat. Both repos. | Both | AP-12 | — |
| **AP-14** | Docs + Merge | master.md, BacklogMaster, Strategic Plan. Merge both repos, tag `v3.4.1.0`. | Both | AP-13 | `docs: Phase 3.4.1 complete` |

---

## 10. Testing Checklist

### Automated Tests

| # | Test | Expected | AP |
|---|------|----------|----|
| 1 | Agent2 `POST /runtime/exec-script` | Script executed, stdout/stderr returned | AP-3 |
| 2 | Agent2 `GET /runtime/container/{name}/running` | `{running: true/false}` | AP-3 |
| 3 | Agent2 Ollama start/stop/status | Service controlled | AP-3 |
| 4 | Agent2 `GET /runtime/ollama/models` | Installed models from Ollama | AP-3 |
| 5 | S2 RuntimeManager load via Agent2 HTTP | Lifecycle works (start→check→warm→ready) | AP-6 |
| 6 | S2 RuntimeManager stop via Agent2 HTTP | Clean stop | AP-6 |
| 7 | S2 alive-guard via Agent2 HTTP | Container exit detected | AP-6 |
| 8 | All 51 S2 router tests pass | No regression | AP-6 |
| 9 | S0 `get_instances_by_model_id` | Correct results for Ollama + Heavy | AP-7 |
| 10 | Ollama auto-sync: new model → S0 | Auto-registered | AP-7 |
| 11 | Ollama auto-sync: removed model → S0 | Auto-removed | AP-7 |
| 12 | M² `/execute` with Ollama model_id | Routes to S2 Ollama chat | AP-10 |
| 13 | M² `/execute` with Heavy model_id | Unchanged behavior | AP-10 |
| 14 | M² `/execute` unknown model_id | 404 | AP-10 |
| 15 | All 1000 baseline tests pass | No regression | AP-10 |

### Manual Testing (Spark)

| # | Test | Expected | Status |
|---|------|----------|--------|
| 1 | Agent2 exec-script with vLLM start | Container starts | ⬜ |
| 2 | Agent2 ollama/stop | Service stops, VRAM freed | ⬜ |
| 3 | S2 Heavy load (via Agent2, no SSH) | Full lifecycle works | ⬜ |
| 4 | M² `/execute` → Ollama chat | Response via M² pipeline | ⬜ |
| 5 | UI unified chat, Ollama model | Chat works | ⬜ |
| 6 | UI unified chat, Heavy model | Chat/Worker regression OK | ⬜ |
| 7 | `ollama pull` → appears in UI | Auto-sync | ⬜ |
| 8 | `ollama rm` → disappears from UI | Auto-sync | ⬜ |

### Verification Commands

```powershell
# Agent2 endpoints
curl http://192.168.50.151:8000/runtime/ollama/status
curl http://192.168.50.151:8000/runtime/ollama/models
curl -X POST http://192.168.50.151:8000/runtime/exec-script -H "Content-Type: application/json" -d "{\"script\": \"vllm_qwen8b_start.sh\", \"argv\": [\"0.85\", \"32768\", \"fp8\"]}"

# M² Ollama routing
curl -X POST http://127.0.0.1:8200/execute -H "Content-Type: application/json" -d "{\"model_id\": \"qwen2.5:32b\", \"message\": \"Hello\", \"correlation_id\": \"test-001\"}"

# Full test suite
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 -v
```

---

## 11. Handoff

*To be filled after implementation.*

---

## 12. Roadmap: Phases 3.4.2–3.4.5

### 3.4.2 — Multi-Agent Concept & Architecture Audit
- Multi-Agent-System Design (Agent1/Windows + Agent2/Linux)
- Backlog auf Multi-Device-Abhängigkeiten prüfen
- Architektur-Audit: S2, M², S0, UI auf Multi-Device-Fähigkeit
- Agent1 API-Kontrakt, Device-Discovery, S0 multi-device Schema
- Triangle Review

### 3.4.3 — Multi-Device Impediments
- Hindernisse aus 3.4.2 abarbeiten
- S0 Schema-Erweiterung (falls nötig)
- S2/M² Anpassungen

### 3.4.4 — Agent1/Windows Spike & Runtime Tests
- Windows-Kompatibilität (Docker Desktop, native?)
- Runtime-Tests auf RTX 5090 / 24GB VRAM
- Agent1 Prototyp, Netzwerk-Konnektivität

### 3.4.5 — Agent1/Windows Implementation
- Agent1 produktionsreif
- S2/M² Routing für zwei Devices
- UI: Device-Zuordnung
- E2E Cross-Device Test
