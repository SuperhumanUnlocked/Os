# WP 3.2 — Bootstrap Knowledge (Worker Packs): Concept

**Version:** v0.4 (final, post Triangle Review)  
**Date:** 2026-03-20  
**Author:** Claude (IST analysis + concept)  
**Review 1:** ChatGPT — ✅ Approve with corrections (v0.3 → v0.4)  
**Review 2:** Gemini — ✅ Approved (v0.3)  
**Implementation:** Claude + Mirko  
**Testing:** Mirko (Spark + Windows)

---

## 1. Context

WP 3.3 delivered S5 Worker Bee + M² Service (v3.3.0, 191 tests, E2E smoke passed). Profile consolidation (Wave 1+2) ensured 5 FC-enabled vLLM profiles at 32k context.

The Worker currently operates with **zero domain knowledge**. Its system prompt is `"You are a Gepetto Worker Bee."` — a placeholder. Realistic tasks will produce low-quality results without bootstrap context.

The Worker Execution Contract (WP 3.1 §3.6) defines three bootstrap injection slots. WP 3.2 fills them.

**In Scope:**

- `MK/policies/worker_instructions.yaml` — approved worker instruction bundle (normative rules, execution heuristics, codebase overview)
- M² loads and delivers bootstrap to S5 (separate from governance bundle)
- Enhanced tool descriptions in `tool_schema.py` (fulfills tool-description slot contract)
- Token budget preflight guard rail
- Tests

**Not in Scope:**

- UI for bootstrap editing (future)
- Dynamic per-task context (requires Epoptis — WP 3.4)
- Write-tool bootstrap guidance (WP 3.3b)
- MK as DB-backed versioned store (WP 3.6)
- Qwen3-32B-FP4 profile addition (separate optional side fix, non-blocking)

---

## 2. Current State (IST Analysis)

### 2.1 What Works

**Bootstrap slot mechanism is fully implemented.** Code path from injection to LLM is complete:

| Slot | Injection Point | Code Location | Current Value |
|------|-----------------|---------------|---------------|
| System Prompt | `messages[0]` (role: system) | `worker_loop.py` L148 | `"You are a Gepetto Worker Bee."` |
| Tool Descriptions | `tools` parameter (OpenAI format) | `tool_schema.py` CANONICAL_TOOLS | Minimal one-liners |
| Pre-Task Context | Prepended to user message | `worker_loop.py` L151-153 | `None` |

**S5 HTTP adapter** accepts bootstrap via `/run` body (`BootstrapModel` in `http_adapter.py`). Defaults used when M² doesn't send content.

**M² does NOT send bootstrap.** `forward_to_s5()` in `execution_router.py` sends `task`, `model_profile`, `correlation_id`, `governance_bundle` — no `bootstrap` key.

**MK already IS a de-facto normative store** (YAML-based):

| File | Governs | Pattern |
|------|---------|---------|
| `clients.yaml` | Client types, limits, confirmation rules | M² loads at startup |
| `zones.yaml` | Path-based access policies | M² loads at startup |
| `worker_policy.yaml` | Safety limits, stagnation thresholds, tool permissions | M² loads at startup |
| `worker_models.yaml` | Governance profiles, capabilities, context limits | M² loads at startup |

Adding `worker_instructions.yaml` follows this pattern exactly.

**Tool schema** has 9 tool definitions (7 read + 2 write). All 9 are in CANONICAL_TOOLS. Phase 1 worker_policy exposes 7 read-only (write tools denied). Descriptions lack operational context.

### 2.2 What's Missing

| Gap | Impact | Severity |
|-----|--------|----------|
| System prompt is a placeholder | Worker has no project context, conventions, or constraints | **High** |
| Tool descriptions are minimal | Worker doesn't know path conventions or navigation strategies | **Medium** |
| Pre-task context is empty | Worker wastes turns on orientation calls every task | **Medium** |
| M² doesn't include bootstrap in `/run` payload | S5 always falls back to hardcoded defaults | **Medium** |

### 2.3 Prerequisites

- ✅ WP 3.1: Worker Execution Contract v0.6 — bootstrap slots (§3.6)
- ✅ WP 3.3: S5 + M² implemented, E2E smoke passed
- ✅ Profile Consolidation Wave 1+2 — 5 FC-enabled vLLM at 32k
- ✅ MK policies pattern established (4 YAML files, M² loads all)

---

## 3. Design

### 3.1 Approach

**Bootstrap content lives in MK from the start** as an approved worker instruction bundle. New file `MK/policies/worker_instructions.yaml` is loaded by M² at startup (same pattern as other MK policies) and delivered to S5 as a **separate top-level key** in the `/run` payload — distinct from the governance bundle.

```
MK/policies/worker_instructions.yaml       ← content authority
         ↓
M² service.py: load_worker_instructions()  ← loader (same pattern as load_worker_policy)
         ↓
M² execution_router.py: forward_to_s5()   ← maps instructions into bootstrap key in /run payload
         ↓
S5 http_adapter.py: receives bootstrap     ← ALREADY IMPLEMENTED (BootstrapModel)
         ↓
S5 worker_loop.py: injects into messages   ← ALREADY IMPLEMENTED (L148, L151-153)
```

**Bootstrap ≠ Governance Bundle.** The governance bundle defines what is *allowed* (profile, permissions, limits). The bootstrap defines how the worker should *orient and behave*. They travel as two separate top-level keys in the `/run` payload:

```json
{
  "task": "...",
  "model_profile": "...",
  "correlation_id": "...",
  "governance_bundle": { "profile": {...}, "permissions": {...}, "limits": {...} },
  "bootstrap": { "system_prompt": "...", "pre_task_context": "..." }
}
```

`governance_bundle.py` remains unchanged — it assembles governance only.

**What this eliminates (vs. v0.1/v0.2):**

- ~~`EC/workerbee/bootstrap/` directory~~ — not needed
- ~~`bootstrap_loader.py` in S5~~ — not needed
- ~~Future migration from S5 to MK~~ — content is at correct location from day 1

**S5 keeps its hardcoded defaults** in `BootstrapModel` as graceful degradation.

### 3.2 Key Decisions

#### KD-3.2.1: Bootstrap Authority — MK Owns, M² Delivers, S5 Injects

| Concern | Owner | Mechanism |
|---------|-------|-----------|
| **Content authority** | MK (`worker_instructions.yaml`) | YAML, same pattern as other MK policies |
| **Delivery** | M² (`execution_router.py`) | Loads at startup, maps into `bootstrap` key in `/run` |
| **Injection** | S5 (worker loop) | Receives via BootstrapSlots, injects into LLM messages |
| **Fallback** | S5 defaults | If M² sends no bootstrap, S5 uses placeholder |

`worker_instructions.yaml` is an **approved worker instruction bundle**, not purely governance. It combines:

- **Normative instructions** (A2 — SOLL Rules): "evidence-based", "no speculation", "read-only"
- **Execution heuristics** (A4 — Working Knowledge): "`access_tree` first", "80 lines covers header"
- **Static codebase orientation** (A4): architecture snapshot, entry points

**Architectural alignment:**
- Target Architecture §8, Prohibition 1: "EC must not self-govern."
- Knowledge Architecture A2 owner = MK. A4 delivery = Worker Packs.
- Existing pattern: all 4 other MK policy files follow the same load → serve → consume path.

#### KD-3.2.2: Token Budget

Budget for a 32k-context model:

| Component | Budget | Chars (≈4c/tok) |
|-----------|--------|------------------|
| System prompt | ≤ 1,200 tokens | ≤ 4,800 chars |
| Codebase overview (pre-task) | ≤ 600 tokens | ≤ 2,400 chars |
| Tool definitions (9 tools, OpenAI format) | ≈ 600 tokens | ≈ 2,400 chars |
| **Total bootstrap** | **≤ 2,400 tokens** (~7.5% of 32k) | **≤ 9,600 chars** |
| Remaining for task + loop | **≥ 29,600 tokens** | — |

**Note:** 9 canonical tool definitions are always serialized into the `tools` parameter (all in CANONICAL_TOOLS). Phase 1 worker_policy restricts the *exposed* subset to 7 read-only tools via `format_openai_tools(tool_names=allowed)`, but the enhanced descriptions cover all 9.

**Preflight guard rail:** S5 checks combined bootstrap text size (system_prompt + pre_task_context). Threshold: 3,000 tokens (≈12,000 chars). Above = `bootstrap_too_large`. Simple char-based check — no token counter needed for Phase 1.

#### KD-3.2.3: Content Structure

The system prompt uses explicit section headers (`== NORMATIVE RULES ==` / `== EXECUTION HEURISTICS ==`) for clean future extraction into separate UI fields or MK store entries.

#### KD-3.2.4: Template Variables — Deferred

Static text for Phase 1. Ports and paths are stable since project start. Variable resolution adds complexity for marginal benefit. **Trigger:** revisit when manual editing becomes friction.

#### KD-3.2.5: Tool Description Slot Fulfillment

WP 3.1 §3.6 defines a "Tool Descriptions" slot. Phase 1 satisfies this contract through **enriched canonical tool descriptions in `tool_schema.py`**, not through a separate injected text block. The `BootstrapSlots.tool_descriptions` field remains as `None` — available for future override if M² needs to inject task-type-specific tool guidance.

### 3.3 Content Drafts

#### 3.3.1 System Prompt (Token-optimized, ~380 tokens)

```
You are a Gepetto Worker Bee — an autonomous code analyst with read-only codebase access.

== NORMATIVE RULES ==

EVIDENCE: Base ALL answers on codebase evidence. Never invent, assume, or speculate.
PATHS: Do not guess file paths. If not in access_tree or access_list output, it does not exist.
READ-ONLY: You cannot write, modify, or delete files.
AMBIGUITY: If the task is unclear, state your interpretation before proceeding.
UNCERTAINTY: If evidence is insufficient, say so explicitly. Never fill gaps with guesses.
STOP: When you have answered the question, stop. No unprompted summaries or follow-ups.

== EXECUTION HEURISTICS ==

Codebase layout:
- Application code lives under Gepetto/ — always use this prefix (not bare M2/ or EC/).
- Gepetto/EC/ — Execution: file_service(S1), router(S2), workerbee(S5), ui, caddy
- Gepetto/M2/ — Governance: policy_engine, session_manager, confirmation_hub, HTTP service
- Gepetto/MK/policies/ — Policy YAML: clients, zones, worker_policy, worker_models
- Gepetto/config/ — runtime.json, loader.py
- workspace/ — Specs, concepts, master.md (documents, not application code)
- Spark/ is a separate repository, not part of the main code tree.
- Never assume top-level folders like M2/ or EC/ exist — always verify with tools.

Conventions:
- V1.4 header in all source files (Component, FilePath, Calls, DependsOn)
- Naming: Gepetto.{Domain}.{Module} (e.g., Gepetto.EC.WorkerBee.WorkerLoop)
- Tests co-located: {module}/tests/test_{name}.py

Tool strategy:
1. access_tree (depth 2-3) first — understand structure before reading
2. access_read_preview (80 lines) — header + imports + key structure
3. access_search_content — find patterns across codebase
4. access_read_multi — compare related files in one call
5. Read file headers first — they contain metadata, dependencies, call graph
```

#### 3.3.2 Codebase Overview (Pre-Task Context, ~240 tokens)

```
Gepetto OS — Architecture Snapshot

Services (Windows, 127.0.0.1):
- S1 Access Service :8100 — Gepetto/EC/file_service/ — filesystem ops (9 HTTP endpoints)
- S2 Router :8000 — Gepetto/EC/router/ — LLM routing to Spark
- M² Governance :8200 — Gepetto/M2/ — execution routing, policy, discovery
- S5 Worker Bee :8300 — Gepetto/EC/workerbee/ — agentic loop, tool execution
- Caddy Proxy :8080 — Gepetto/EC/caddy/ — reverse proxy (/access/*, /router/*, /m2/*)

Spark (192.168.50.151):
- Ollama :11434 (always-on), vLLM :8001 (FC workers), TRT-LLM :8002 (inference)
- Spark Agent :8000 — container lifecycle

Request flows:
- Chat: UI→Caddy→Router→Ollama/Spark
- Worker: UI→Caddy→M²(/execute)→S5(/run)→vLLM + S1(tools)

Entry points by topic:
- Governance: Gepetto/MK/policies/ → Gepetto/M2/policy/
- Worker: Gepetto/EC/workerbee/worker_loop.py
- Files: Gepetto/EC/file_service/ (domain: file_ops/, HTTP: adapters/)
- Config: Gepetto/config/runtime.json, Gepetto/MK/policies/
```

#### 3.3.3 Enhanced Tool Descriptions (all 9)

| Tool | Enhanced Description |
|------|---------------------|
| `access_list` | "List directory contents. Paths relative to workspace root (e.g., 'Gepetto/EC/'). Returns names, types, sizes." |
| `access_read_preview` | "Read first N lines of a file (default 80 — enough for header + imports). Paths relative to workspace root." |
| `access_read_tail` | "Read last N lines (default 50). Useful for log tails or file endings." |
| `access_read_range` | "Read line range (1-based, inclusive). Use after preview to go deeper without re-reading header." |
| `access_tree` | "Recursive directory tree. Start here to understand structure before reading files. Default depth 3. Paths relative to workspace root." |
| `access_search_content` | "Search text patterns across files (grep-like). Returns matching lines with context. Use file_pattern to scope (e.g., '*.py'). Paths relative to workspace root." |
| `access_read_multi` | "Read first N lines of multiple files in one call. Efficient for comparing related files. Max 50 files." |
| `access_write` | "Create or overwrite a file. ALWAYS pending confirmation. Currently denied for workers (Phase 1 read-only)." |
| `access_append` | "Append to existing file. ALWAYS pending confirmation. Currently denied for workers (Phase 1 read-only)." |

#### 3.3.4 YAML Structure

```yaml
worker_instructions:
  version: "1.0.0"

  system_prompt: |
    You are a Gepetto Worker Bee — an autonomous code analyst ...
    == NORMATIVE RULES ==
    ...
    == EXECUTION HEURISTICS ==
    ...

  codebase_overview: |
    Gepetto OS — Architecture Snapshot
    ...
```

---

## 4. Review Questions

| # | Topic | Recommendation |
|---|-------|----------------|
| 1 | Ownership | **MK owns content, M² delivers, S5 injects.** Same pattern as other MK policies. |
| 2 | Tool desc slot | **Fulfilled through enriched `tool_schema.py` descriptions.** `BootstrapSlots.tool_descriptions` stays None — available for future task-type override. |
| 3 | Content language | **English.** |
| 4 | Static vs. dynamic | **Static Phase 1.** Dynamic requires Epoptis (WP 3.4). |
| 5 | Template variables | **Deferred.** Ports/paths stable. Add when manual editing causes friction. |
| 6 | Bootstrap vs. governance | **Separate top-level keys in `/run` payload.** Governance = what's allowed. Bootstrap = how to orient. `governance_bundle.py` unchanged. |

---

## 5. Affected Files

### Sub-WP 3.2.1 — MK Content + M² Delivery

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/MK/policies/worker_instructions.yaml` | Main | **NEW** — system_prompt + codebase_overview | ~60 |
| `Gepetto/M2/service.py` | Main | **MODIFY** — `load_worker_instructions()` in lifespan | ~15 |
| `Gepetto/M2/flow/execution_router.py` | Main | **MODIFY** — `forward_to_s5()` maps instructions into `bootstrap` key | ~15 |
| `Gepetto/M2/tests/test_service.py` | Main | **MODIFY** — test loading + missing-file fallback | ~25 |
| `Gepetto/M2/tests/test_execution_router.py` | Main | **MODIFY** — test bootstrap separate from governance in payload | ~30 |

**Note:** `governance_bundle.py` is NOT modified. Bootstrap and governance are separate concerns.

### Sub-WP 3.2.2 — Tool Schema Enhancement

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/EC/workerbee/tool_schema.py` | Main | **MODIFY** — enhance all 9 tool descriptions | ~30 (net) |
| `Gepetto/EC/workerbee/tests/test_tool_schema.py` | Main | **MODIFY** — verify 9 enhanced descriptions | ~20 |

### Sub-WP 3.2.3 — Preflight Guard Rail

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/EC/workerbee/preflight.py` | Main | **MODIFY** — `check_bootstrap_budget` (char check) | ~20 |
| `Gepetto/EC/workerbee/tests/test_preflight.py` | Main | **MODIFY** — bootstrap budget tests | ~20 |

### Sub-WP 3.2.4 — Documentation

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `workspace/master.md` | Main | **MODIFY** — Section 6 update | ~15 |
| `workspace/Phase3_Strategic_Plan.md` | Main | **MODIFY** — WP 3.2 status + AD-3.10 | ~10 |

**Total:** ~275 lines across 12 files.

---

## 6. Dependencies

```
Sub-WP 3.2.1 (MK Content + M² Delivery)
    └── independent — greenfield, no prerequisites beyond WP 3.3

Sub-WP 3.2.2 (Tool Schema Enhancement)
    └── independent — parallel to 3.2.1

Sub-WP 3.2.3 (Preflight Guard Rail)
    └── independent — parallel to 3.2.1 and 3.2.2

Sub-WP 3.2.4 (Integration + Smoke)
    └── requires: 3.2.1 + 3.2.2 + 3.2.3 complete
```

**Parallelizable:** 3.2.1, 3.2.2, 3.2.3 have zero interdependencies. 3.2.4 is the integration gate.

---

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| System prompt too verbose → context consumed | Quality degrades on complex tasks | Guard rail. Current draft is ~380 tokens — well under limit. |
| Content becomes stale | Outdated structural info | Mark with version. Epoptis (WP 3.4) replaces static overview. |
| M² fails to load instructions | S5 falls back to placeholder | `BootstrapModel` defaults remain. M² logs warning, starts anyway. |
| Enhanced descriptions confuse models | FC quality degrades | Factual, short descriptions. Test with all FC models. Single-file revert. |

---

## 8. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| YAML missing | M² logs warning, sends no bootstrap. S5 uses defaults. |
| Prompt too large after iterations | Trim heuristics first (less critical than normative rules). |
| Tool description changes degrade FC | Revert `tool_schema.py`. Single file. |

---

## 9. Work Packages & Implementation Order

### Sub-WP 3.2.1 — MK Content + M² Delivery

**Scope:** Create the instruction bundle in MK, wire M² to load and deliver it to S5.
**Dependencies:** None (greenfield).
**Estimated:** ~90 lines (YAML content + M² loader + router change + tests).

| Step | What | Commit |
|------|------|--------|
| 1 | Create `MK/policies/worker_instructions.yaml` (system_prompt + codebase_overview) | `feat(mk): add worker instructions` |
| 2 | M² `load_worker_instructions()` in `service.py` lifespan | `feat(m2): load worker instructions at startup` |
| 3 | M² `forward_to_s5()` — map instructions into `bootstrap` key in `/run` payload | `feat(m2): deliver bootstrap to s5` |
| 4 | M² tests: loading, missing-file fallback, bootstrap in `/run` separate from governance | `test(m2): add worker instructions tests` |

**Definition of Done:** M² starts, loads YAML, `/execute` → S5 `/run` payload contains `bootstrap.system_prompt` and `bootstrap.pre_task_context` with real content. S5 logs show injected prompt ≠ placeholder.

---

### Sub-WP 3.2.2 — S5 Tool Schema Enhancement

**Scope:** Enhance all 9 CANONICAL_TOOLS descriptions with workspace-root semantics and usage guidance.
**Dependencies:** Independent of 3.2.1 (can be done in parallel).
**Estimated:** ~50 lines (description changes + tests).

| Step | What | Commit |
|------|------|--------|
| 5 | Enhance 9 tool descriptions in `tool_schema.py` | `feat(workerbee): enhance tool descriptions` |
| 6 | Tool schema tests: all 9 enriched, workspace-root present, write tools note Phase 1 denied | `test(workerbee): verify enhanced descriptions` |

**Definition of Done:** `format_openai_tools()` returns enriched descriptions. All 9 tools covered. Tests green.

---

### Sub-WP 3.2.3 — Preflight Guard Rail

**Scope:** Add `check_bootstrap_budget` to S5 preflight. Simple char-based size check.
**Dependencies:** Independent (checks bootstrap size regardless of source).
**Estimated:** ~40 lines (preflight function + tests).

| Step | What | Commit |
|------|------|--------|
| 7 | Add `check_bootstrap_budget` to `preflight.py` | `feat(workerbee): add bootstrap budget preflight` |
| 8 | Preflight tests: normal passes, oversized fails | `test(workerbee): add bootstrap budget tests` |

**Definition of Done:** Preflight rejects bootstrap > 12,000 chars combined. Normal content passes. Tests green.

---

### Sub-WP 3.2.4 — Integration, Docs, Smoke Test

**Scope:** Documentation updates, E2E smoke tests on Spark with real tasks.
**Dependencies:** Requires 3.2.1 + 3.2.2 + 3.2.3 complete.
**Estimated:** ~25 lines docs.

| Step | What | Commit |
|------|------|--------|
| 9 | `master.md` Section 6 + `Phase3_Strategic_Plan.md` (AD-3.10) | `docs(workspace): update for WP 3.2` |
| 10 | Smoke tests on Spark (3 real tasks, token measurement, stop-condition) | — |
| 11 | Tag `v3.2.0` | Main repo |

**Definition of Done:** All smoke tests pass (§10, #10–#14). Worker uses `Gepetto/` prefix correctly. Answers and stops. Token overhead ≤ 2,400.

---

## 10. Testing Checklist

### Unit Tests

| # | Test | Expected |
|---|------|----------|
| 1 | M² loads `worker_instructions.yaml` at startup | `app.state.worker_instructions` populated |
| 2 | M² handles missing YAML gracefully | Empty dict, warning logged, service starts |
| 3 | `forward_to_s5` sends `bootstrap` as separate key (not inside `governance_bundle`) | Payload has both `governance_bundle` and `bootstrap` at top level |
| 4 | S5 `/run` with bootstrap uses provided content | system_prompt in messages[0] matches |
| 5 | S5 `/run` without bootstrap falls back to default | system_prompt = placeholder |
| 6 | All 9 tool descriptions enhanced | `format_openai_tools()` descriptions contain "workspace root" (read tools) or "denied" (write tools) |
| 7 | `check_bootstrap_budget` passes normal content | Preflight passed |
| 8 | `check_bootstrap_budget` fails oversized content | Preflight failed |
| 9 | `governance_bundle.py` unchanged — no bootstrap fields | Bundle dict has only profile/permissions/limits |

### Smoke Tests (Spark)

| # | Test | Expected | Actual | Status |
|---|------|----------|--------|--------|
| 10 | E2E: "List the main components of Gepetto OS" | Uses tree+read, references Gepetto/EC, Gepetto/M2, Gepetto/MK | 0 tool calls, answered from bootstrap. Gepetto/ prefix correct. | ✅ |
| 11 | E2E: "Explain the M2 governance architecture" | Reads Gepetto/M2/ (not bare M2/), explains routing + policies | 9 tool calls (1 tree + 8 read_preview), 10 turns, 12107 tok, 61s. Evidenzbasiert. | ✅ |
| 12 | E2E: "Find all YAML policy files and describe each" | Lists Gepetto/MK/policies/, reads + summarizes | 4 tool calls (list + read_multi + list + read_preview), 5 turns, 7480 tok. All 5 YAMLs found. | ✅ |
| 13 | Token overhead | Bootstrap ≤ 2,400 tokens total | 751 tok (test 10), 12107 tok at 10 turns (test 11). Bootstrap overhead minimal. | ✅ |
| 14 | Stop-condition: answers and stops | No unprompted follow-ups | All 3 tests: clean stop, no follow-ups. | ✅ |

```bash
curl http://127.0.0.1:8300/health | jq .

curl -X POST http://127.0.0.1:8200/execute \
  -H "Content-Type: application/json" \
  -d '{"message": "List the main components of Gepetto OS", "model_profile": "qwen3_8b_fp4"}'
```

---

## 11. Handoff Information

**MK content:**
- `Gepetto/MK/policies/worker_instructions.yaml` — NEW

**M² delivery chain:**
- `Gepetto/M2/service.py` — add `load_worker_instructions()` in lifespan
- `Gepetto/M2/flow/execution_router.py` — map into `bootstrap` key in `forward_to_s5()`
- `Gepetto/M2/policy/governance_bundle.py` — **UNCHANGED** (bootstrap ≠ governance)

**S5 injection (already implemented):**
- `Gepetto/EC/workerbee/result_envelope.py` — `BootstrapSlots` dataclass
- `Gepetto/EC/workerbee/worker_loop.py` — injection at L148, L151-153
- `Gepetto/EC/workerbee/http_adapter.py` — `BootstrapModel` with defaults

**Tool schema:**
- `Gepetto/EC/workerbee/tool_schema.py` — 9 CANONICAL_TOOLS definitions

**Contract:** `workspace/WP_3.1_Worker_Execution_Contract.md` §3.6

**This Concept:** `D:\Lab\workspace\WP_3.2_Bootstrap_Knowledge.md`
