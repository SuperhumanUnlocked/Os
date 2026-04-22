# Phase 3 — Nervous System & Worker Capability: Strategic Plan

**Version:** v1.7.0  
**Date:** 2026-03-22  
**Author:** Claude (consolidation), Mirko (decisions), ChatGPT + Gemini (reviews)  
**Status:** ACTIVE — Living document, updated as phases complete

---

## 1. Phase Transition

**Phase 2** (2.10–2.22): Infrastructure — Clean, legacy-free codebase. 308+ tests, 11 MCP Tools, EC/M2/MK structure.

**Phase 3**: Gepetto learns to understand itself and work autonomously. Each subphase gets a Breakout-Session; results flow back here.

---

## 2. Goal

Make local LLMs on Spark usable as Worker Bees — models that read, analyze, and eventually implement code via the File Service API. Requires Gepetto to understand itself (Epoptis) and provide normative rules machine-readably (MK).

---

## 3. Knowledge Architecture (Triangle Review Consensus)

### 3.1 Four Knowledge Types, Three Owners

| Type | Content | Owner | Status |
|------|---------|-------|--------|
| **A1 — IST Facts** (Structural Truth) | Files, components, dependencies | **Epoptis (N5)** | ❌ not built |
| **A2 — SOLL Rules** (Governance Truth) | Policies, architecture invariants, dependency rules | **MK (N3)** | partial (`MK/policies/`) |
| **A3 — Process Standards** (Normative) | Templates, conventions, quality gates, workflow | **MK (N3)** | loose in `workspace/` |
| **A4 — Curated Context** (Working Knowledge) | Task-ready bootstrap for workers | **Worker Packs** (delivery layer — distilled from MK + Epoptis) | ❌ not built |

### 3.2 Future Stores (not yet built)

MK needs two stores long-term: **Synthesis Ledger** (what was decided, append-only) and **Normative Store** (what applies now, mutable). Markdown files serve as de-facto Normative Store until workers need machine-readable access. IST/SOLL measurement: MK defines SOLL → Epoptis observes IST → mismatch = escalation.

---

## 4. Epoptis Disposition + S0 Service Registry

Two strands, treated separately. **Strand 1 (System Inventory):** File scanner, component registry, dependency facts, minimal query API — Phase 3.5. **Strand 2 (Nervous System Loop):** Signal/event stream, telemetry — Phase 3.9+. Both are rewrites against current architecture; old concepts remain as reference only.

**⚠️ Scope Correction (2026-03-21, WP 3.3bx1a analysis):**

The Runtime Registry (model endpoints, capabilities, mutable service state) was previously scoped under Epoptis (WP 3.3ax §3.8, D-7). Analysis during WP 3.3bx1a revealed a **domain mismatch:**

- **Epoptis** = passive observer. Target Architecture: *"Observe, correlate, alert. Never block, approve, redirect."* Store: *append-only, immutable.*
- **Service/Runtime Registry** = mutable, operativ, actively written by Agents and read by M²/UI. This is **infrastructure**, not observation.

**Architectural decision (Triangle Review APPROVED, 2026-03-22):**

S0 = SQLite DB + shared library under `Gepetto/EC/registry/`. Not an HTTP service. Single Source of Truth for model identity, runtime deployment, and agent spec data. Normalized schema: `models` + `runtime_instances` (with `agent_spec` JSON column). Agent Spec YAMLs generated from Registry. runtimes.yaml deprecated.

Epoptis stays pure Observer. S0 is EC Infrastructure (Target Architecture §10: *"Operational state per service"*).

**Concept:** `workspace/WP_3.4_Service_Registry.md` (v0.6, APPROVED)  
**Analysis input:** `workspace/WP_3.3bx1a_Profile_Store_Fix.md`

---

## 5. Spike Results (3.0b)

### 5.1 Model Recommendation

| Rank | Model | Runtime | Tests | Speed | VRAM |
|------|-------|---------|-------|-------|------|
| 🥇 | **Qwen3-8B-FP4 (NVFP4)** | vLLM + hermes | **5/5** | **~35 t/s** | ~10 GB |
| 🥈 | Qwen3-8B-FP8 | vLLM + hermes | 5/5 | ~23 t/s | ~10 GB |
| 🥉 | Qwen3-14B-NVFP4 | vLLM + hermes | 5/5 | ~15 t/s | ~15-20 GB |
| 4 | Nemotron-3-Nano-30B | vLLM + qwen3_coder | 4/5 | ~42 t/s | ~28 GB |
| 5 | Qwen3-32B-FP4 | vLLM + hermes | 5/5 | ~10 t/s | ~84 GB |

**Runtime:** vLLM = only runtime with native FC parsing. TRT-LLM paused (no native parser). Ollama FC-capable but weaker multi-step (2/5).

**Direction:** A-lite (Orchestrator first) — knowledge was not the bottleneck. All architectural findings are codified in WP 3.1 contract and WP 3.3 implementation plan.

---

## 6. Workpackage Overview

### Completed

| WP | Title | Key Result |
|----|-------|------------|
| 3.0a | Spark System Updates | vLLM→26.02, TRT→1.3.0rc7, 4 new models, 13 profiles. |
| 3.0b | Spike Gate | 15 combos tested. Gate PASSED. Direction: A-lite. |
| 3.0c | HTTP-Adapter Upgrade | S1 expanded: `/access_tree`, `/access_search_content`, `/access_read_multi`. |
| 3.1 | Worker Execution Contract | v0.6 approved. 4 sub-contracts + AD-3.2, AD-3.3, AD-3.4. |
| 3.3 | S5 Worker Bee + M² Execution Routing | 19 commits, 191 tests, v3.3.0. S5 (8300) + M² (8200) + MK policies + Caddy. E2E smoke passed. |
| 3.2 | Curated Worker Packs v1 | MK `worker_instructions.yaml` + M² bootstrap delivery + 9 enriched tool descriptions + preflight guard rail. 3 E2E smoke tests passed. AD-3.10. v3.2.0. |
| 3.3a+3.3ax | UI Integration for Workers + Profile-ID Harmonization | Unified execution via M² `/execute` (AD-3.2). M2Client, worker badges (🐝), WorkerResult display, elapsed timer. Canonical `model_id`, unified `/api/profiles`. 35 new M2 tests. E2E smoke passed. |
| 3.3bx1 | Fehlende Modelle + Cleanup + Bootstrap | HeavyClient.chat() removed. Qwen3-32B + Nemotron worker profiles. Dynamic workspace root (S1→S5). Nemotron config corrected (FP8 native). Preflight model_profile fix. Health check 48→60, timeout 600→900s. Breakout 3.3bx1a PARKED → S0 input. 557 tests. v3.3bx1.0. |
| 3.4 | S0 Service Registry + Epoptis Scope Clarification | SQLite DB + shared library = Single Source of Truth. 18 models, 22 instances. S2+M² read from DB (YAML fallback removed). Dynamic LLM endpoint. Admin CLI. Agent Spec generation. Profile-ID harmonized. AD-3.8 amended. Bootstrap check. 350 new tests (907 total). v3.4.0. |
| 3.3bx2 | Toolshop Harmonisierung | **DISSOLVED** (Triangle Review 2026-03-22). Analysis showed: actual duplication narrow (descriptions only), adapter logic per-protocol and not abstractable, S0 for tools rejected. Scope absorbed into 3.3b AP-0 (Tool Constants Extraction). |

### Active

No active WP. WP 3.3b complete (v3.3b.0, 1000 tests). Next: Backlog triage.

### Planned — Next

| WP | Title | Content | Prerequisite |
|----|-------|---------|-------------|
| ~~3.3bx2~~ | ~~Toolshop Harmonisierung~~ | **DISSOLVED** (Triangle Review 2026-03-22). Scope absorbed into 3.3b AP-0. Reason: actual duplication narrow (descriptions only), adapter logic per-protocol, S0 for tools rejected. | — |
| **3.4x** | **S0-Based Routing Weiche** | Triangle Review unanimous (Option C, 2026-03-22): S0 `capabilities.tools` drives routing (not MK). MK `worker_models.yaml` → `worker_governance.yaml` (governance overlay only, no model list). Chat path bypasses MK entirely. Bugfix `forward_to_s2` payload committed separately (909 tests). | 3.4 done ✅ |
| **3.3b** | **Worker Write Access** | **COMPLETE** (2026-03-24, v3.3b.0, 1000 tests). 11 tools (4 write), client_settings DB (AD-3.15), dual-path HTTP+MCP endpoints, S5 blocking poll (AD-3.17), write-ops counter (AD-3.16, max 10), Governance Panel client approval UI, unified read gate (INV-4), worker instructions updated. 2 chats, 8+2 APs. | 3.4x done ✅ |

**Sequence note:** WP 3.3 moved before WP 3.2 — build the Worker first, then fill bootstrap slots. Avoids YAGNI.

### Planned — Medium-Term

| WP | Title | Prerequisite |
|----|-------|-------------|
| 3.5 | **Epoptis v0.1** (pure Observer: System Inventory + Telemetry Strand 1) | S0 established |
| 3.6 | **Orchestrator Medium** (multi-step, IST/SOLL comparison) | 3.3b + S0 |
| 3.7 | **MK Normative Store v0.1** | When workers need machine-readable MK |

### Later (3.8+)

| WP | Title | Trigger |
|----|-------|---------|
| 3.8 | Orchestrator Complex (Write → Lint → Test → Loop) | 3.3b write access |
| 3.9 | Multi-Device (ASUS P16) | Second worker host |
| 3.10 | Epoptis Strand 2 (Nervous System Loop) | Enough audit data |
| 3.11 | M² Rate Limiting | When workers can flood |
| 3.12 | MK Normative Store Maturity | Machine-readable DB |

---

## 7. Key Architectural Decisions

### 7.1 Confirmed Decisions

| Decision | Rationale | Source |
|----------|-----------|--------|
| **A-lite (Orchestrator first)** | Spike: orchestration is the bottleneck, not knowledge | Spike 3.0b |
| **OpenAI tools + JSON Schema Draft-07** | Works across vLLM and Ollama, spike-proven | Spike 3.0b |
| **Worker owns session state** | Spike-proven, simple, worker has full control | Spike + Triangle |
| **Two Epoptis strands, separately** | Different timelines, prevents scope creep | Triangle consensus |
| **Curated knowledge ≠ Epoptis** | Epoptis = IST facts; curated context = delivery layer | ChatGPT Review |
| **MK Normative Store = target** | Formal migration when workers need it, not before | Triangle |
| **Rate Limiting (M²) vs. Circuit Breaker (S5)** | M² protects system; S5 protects LLM from itself | Gemini Review |
| **AD-3.2: Unified Execution Entry Point (M²)** | All execution via M² `/execute`. Thin structural routing. Multi-device roadmap justifies central routing now. | WP 3.1 v0.6 |
| **AD-3.3: Tool Result Processing Pipeline** | Phase 1 = truncation. Compression = reserved. Audit fields mandatory from Phase 1. | WP 3.1 v0.6 |
| **AD-3.4: Context Budget Contract** | `context_limit` ≤ `--max-model-len`. Preflight verifies. Mismatch = `preflight_failed`. | WP 3.1 v0.6 |
| **AD-3.5: M² and S5 as Separate HTTP Services** | M² (8200) + S5 (8300) independent. Physical HTTP boundary. M² library use by S1 remains (coexistence). | WP 3.3 v0.3 |
| **AD-3.6: Inline Governance Bundle** | M² passes bundle in `/run` body. S5 does NOT call back to M². Eliminates circular dependency. | WP 3.3 v0.3 |
| **AD-3.7: Worker Unavailable = Explicit Error** | No silent fallback to S2 chat. User must know worker was unavailable. | WP 3.3 v0.3 |
| **AD-3.8: M² Thin Router MUST NOT List** | No task parsing, no tool-call inspection, no preflight logic, no semantic classification, no loop state, no S5 imports. | WP 3.3 v0.3 |
| **AD-3.9: M² Startup Tolerance** | M² boots without S5. Reports `worker_unavailable` when S5 is down. Serves chat/discovery/governance independently. | WP 3.3 v0.3 |
| **AD-3.10: Bootstrap Authority** | Bootstrap content authority lives in MK (`worker_instructions.yaml`). M² loads and delivers as separate top-level key in `/run` payload. S5 injects into LLM context. Bootstrap ≠ governance bundle. `governance_bundle.py` unchanged. | WP 3.2 v0.4 |
| **AD-3.8 (amended):** M² shared infra imports | M² may import EC shared infrastructure libraries (`EC.registry`, `config`) that expose passive data access and no operational lifecycle control. M² MUST NOT import EC services that own operational lifecycle (`EC.workerbee`, `EC.router`). Original AD-3.8 scope narrowed from "no EC imports" to "no EC lifecycle imports." | WP 3.4 v0.6 (Triangle Review) |
| **AD-3.14: S0-Based Routing (Option C)** | Routing decision (Worker vs. Chat) based on S0 `capabilities.tools`, NOT MK `worker_models.yaml`. `tools: true` → S5 Worker (with MK governance overlay). `tools: false` → S2 Chat (no MK). MK `worker_models.yaml` → `worker_governance.yaml` (policy overlay only, no model list). Governance fields (max_tokens, temperature, status) stay in MK. S0 stays "dumb, factual, boring." | Triangle Review 2026-03-22 (unanimous: ChatGPT + Gemini + Claude) |

### 7.2 Operational Principles

Per-turn telemetry, pattern-aware stagnation, context pressure visibility, tool schema versioning, preflight tool verification — all defined in WP 3.1 §7.3, implemented in WP 3.3. Governance refresh trigger deferred to WP 3.5.

---

## 8. Runtime Landscape

### Hardware
**DGX Spark:** ARM64 Grace CPU, Blackwell GPU, 128 GB unified memory, 273 GB/s bandwidth.

### Containers
| Runtime | Container | Port |
|---------|-----------|------|
| vLLM | `nvcr.io/nvidia/vllm:26.02-py3` | 8001 |
| TRT-LLM | `1.3.0rc7` (Scout: `1.3.0rc2` pinned) | 8002 |
| Ollama | System service | 11434 |

### Windows Services

| Service | Port | Status |
|---------|------|--------|
| S1 Access Service | 8100 | Production (315 tests) |
| S2 Router | 8000 | Stable (47 tests) |
| **M² Service** | **8200** | **WP 3.3 — implemented** |
| **S5 Worker** | **8300** | **WP 3.3 — implemented** |
| Caddy Proxy | 8080 | Stable |

### Known Issues
- **Phi-4 vLLM:** Garbage output (NVFP4 KV-cache bug) → use trt_phi4
- **Llama-4 Scout:** MoE deadlock on rc7 → pinned on rc2
- **Reasoning models (R1, Phi-4):** `<think>` tags break FC parsing → not as tool callers
- **TRT-LLM:** No native FC parser (GitHub #6154) → paused for FC workloads

### FC-Capable Models (spike-validated)
| Model | Parser | vLLM Start Flags |
|-------|--------|-----------------|
| Qwen3-* (8B/14B/32B) | `hermes` | `--enable-auto-tool-choice --tool-call-parser hermes` |
| Nemotron-3-Nano-30B | `qwen3_coder` | `--tool-call-parser qwen3_coder` + nano_v3 reasoning plugin |
| Llama-3.1-*-Instruct | `llama3_json` | + mandatory chat template jinja |
| GPT-OSS-20B/120B | `openai` | + `--reasoning-parser openai_gptoss` |

---

## 9. Constraints & Guard Rails

### From Target Architecture (non-negotiable)
- S5 Worker Bees under `EC/workerbee/` (§3)
- Epoptis is N5, under `Gepetto/Epoptis/` (§3)
- Worker config via M² API, not filesystem (§12)
- EC must not self-govern — Tier 1 governs (§8, §11)
- Epoptis observe only (§8, Prohibition 3)
- MK owns all policy configs; M² reads only (§8, Prohibition 1)

### From Legacy Patterns
- No linear pipeline — cyclic agentic loop (Anti-Pattern 1)
- No probabilistic scores — deterministic tool validation (Anti-Pattern 2)

### From Project Rules
- Triangle Review before architectural decisions
- Discuss before creating
- No web research by Claude
- Feature branches for complex sub-projects

### From WP 3.3 Decisions
- M²↔S5 boundary is HTTP-only. No Python imports across this boundary.
- M² existing library use by S1 remains unchanged (coexistence).
- M² `/execute` is a thin structural router. MUST NOT list enforced (AD-3.8).
- S5 receives governance bundle inline. No mid-task callbacks to M².
- Worker unavailable = explicit error, not silent chat fallback.

---

## 10. Reference Documents

| Document | Purpose | Priority |
|----------|---------|----------|
| **This document** | Strategic plan & knowledge base | 🔴 Planning reference |
| `master.md` | Current project state | 🔴 Bootstrap |
| `Target_Architecture.md` v1.0 | Architecture constitution | 🔴 Quality gate |
| `WP_3.4_Service_Registry.md` v0.6 | S0 Registry implementation concept (COMPLETE, 907 tests) | ✅ Done |
| `WP_3.3_WorkerBee_Implementation.md` v0.3 | Previous implementation concept | 🟡 Reference |
| `WP_3.1_Worker_Execution_Contract.md` v0.6 | Approved contract | 🟡 Contract reference |
| `Legacy_Patterns.md` v1.0.0 | Anti-patterns, deferred patterns | 🟡 Design input |
| `SPIKE_REPORT.md` (in `D:\Lab\Spike\`) | Spike 3.0b full results | 🟡 Spike reference |
