# Phase 3 — Nervous System & Worker Capability: Strategic Plan

**Version:** v1.2.0  
**Date:** 2026-03-18  
**Author:** Claude (consolidation), Mirko (decisions), ChatGPT + Gemini (reviews)  
**Status:** ACTIVE — Living document, updated as phases complete  
**Source:** Phase 3 Planning Chat (consolidated)

---

## 1. Phase Transition: Infrastructure → Intelligence

**Phase 2** (2.10–2.22): Infrastructure — Portability, Structure, Tooling, Legacy Cleanup.  
**Result:** Clean, legacy-free codebase. 308+ tests, 11 MCP Tools, EC/M2/MK structure.

**Phase 3**: Gepetto learns to understand itself and work autonomously.  
Subphases: 3.0a, 3.0b, 3.0c, 3.1, 3.2, ... — each gets a Breakout-Session (separate chat). Results flow back to this plan.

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
| **A4 — Curated Context** (Working Knowledge) | Task-ready bootstrap for workers | **Worker Packs** (delivery layer, not a knowledge owner — distilled from MK + Epoptis) | ❌ not built |

**A1 internal split:** A1a Structural Facts (near-term) vs. A1b Operational Facts/Telemetry (medium-term, Nervous System strand).

**A4 is NOT an original knowledge owner** — it distills from MK + Epoptis. Conventions are maintained in MK, Worker Packs compress them for consumption.

### 3.2 IST/SOLL Measurement Basis

```
MK defines SOLL (invariants, policies, conventions)
  → Epoptis observes IST (files, dependencies, structures)
    → IST ≠ SOLL → Epoptis escalates to MK (observe only, §8)
```

### 3.3 MK Needs Two Stores

| Store | Purpose | Character |
|-------|---------|-----------|
| **MK Synthesis Ledger** (from Target Architecture §5) | What was decided when and why? | Append-only, historical |
| **MK Normative Store** (newly identified) | What applies NOW? Invariants, policies, templates | Current, versioned, mutable |

**Vision, not immediate DB project.** Markdown files serve as de-facto Normative Store until workers need machine-readable access.

### 3.4 Steering Documents → MK Ownership

| Document | Knowledge Type | Owner |
|----------|---------------|-------|
| `Target_Architecture.md` | A2 (highest norm) | **MK** |
| `Legacy_Patterns.md` | A2 | **MK** |
| `clients.yaml`, `zones.yaml` | A2 (runtime policies) | **MK** (already there) |
| `DevelopmentconceptMaster.md`, Templates | A3 (process standards) | **MK** |
| `master.md` | **Hybrid** (part A3, part operational coordination anchor) | **MK** (special role) |

---

## 4. Epoptis Disposition

### 4.1 Two Strands (Consensus)

| Strand | Scope | Timeline |
|--------|-------|----------|
| **Strand 1: System Inventory** | File Inventory, Component Registry, Dependency Facts, minimal Query API | near-term (Phase 3.4) |
| **Strand 2: Nervous System Loop** | Signal/Event Stream, Decision/Execution Envelopes, Telemetry | medium-term (Phase 3.8+) |

### 4.2 Approach

- **Rewrite** — extract relevant parts, write new lean concept against current architecture
- Old concept (`3.5_Epoptis.md`, `Phase3_EPOPTIS_1/2`) remains as **reference**
- **15 Core Principles** remain valid
- **5-Layer Architecture**, File Lifecycle Pipeline, Structural Metrics remain as design input

---

## 5. Spike Results (3.0b — Foundation for All Following Phases)

### 5.1 Model Recommendation

| Rank | Model | Runtime | Tests | Speed | VRAM |
|------|-------|---------|-------|-------|------|
| 🥇 | **Qwen3-8B-FP4 (NVFP4)** | vLLM + hermes | **5/5** | **~35 t/s** | ~10 GB |
| 🥈 | Qwen3-8B-FP8 | vLLM + hermes | 5/5 | ~23 t/s | ~10 GB |
| 🥉 | Qwen3-14B-NVFP4 | vLLM + hermes | 5/5 | ~15 t/s | ~15-20 GB |
| 4 | Nemotron-3-Nano-30B | vLLM + qwen3_coder | 4/5 | ~42 t/s | ~28 GB |
| 5 | Qwen3-32B-FP4 | vLLM + hermes | 5/5 | ~10 t/s | ~84 GB |

### 5.2 Runtime Recommendation

- **vLLM** = only runtime with native FC parsing (hermes for Qwen3)
- **TRT-LLM** paused for FC workloads (no native parser, GitHub Issue #6154)
- **Ollama** FC-capable but weaker multi-step quality (2/5 with Qwen2.5-32B)

### 5.3 Architectural Findings

- OpenAI tools format + JSON Schema Draft-07 = proven standard
- Messages-array multi-turn loop = proven pattern
- `tool_choice: auto` works reliably
- **Parser mapping is critical:** wrong parser = silent FC failure
- `<think>` block (CoT) does not break FC, provides valuable observability
- Session state belongs to Worker; Orchestrator sets context budget
- Context management > context size (16K better than 32K for Nemotron)
- NVFP4 on Blackwell: +52% throughput vs FP8 at identical quality
- Tool-subset per task reduces hallucinations massively
- Structured error responses for hallucinated tools work well
- **Tool results must be explicitly truncated** (e.g., at 12K chars) with visible warning notice appended, otherwise LLM loses context (Gemini addition)

### 5.4 Direction Decision

**A-lite (Orchestrator first)** — confirmed by spike. Knowledge was NOT the bottleneck. Main challenges are orchestration: loop detection, context management, parser registry, failure recovery.

---

## 6. Workpackage Overview

### Phase 3.0 — Analysis, Planning & Spike Gate

| WP | Title | Status | Key Result |
|----|-------|--------|------------|
| **3.0a** | Spark System Updates | ✅ DONE | vLLM→26.02, TRT→1.3.0rc7 (Scout: rc2). 4 new models. 13 profiles smoke-tested. |
| **3.0b** | Spike Gate | ✅ DONE | 15 combos tested. 4 Qwen3 models 5/5. Gate PASSED. Direction: A-lite. |
| **3.0c** | HTTP-Adapter Upgrade | ✅ DONE | Added `/access_tree`, `/access_search_content`, `/access_read_multi` to S1 for spike. Permanently expanded S1 capabilities for S5. |

### Phase 3.1+ — Build (A-lite confirmed)

| WP | Title | Content | Prerequisite | Status |
|----|-------|---------|-------------|--------|
| **3.1** | **Worker Execution Contract** | Formal API design for S5. Tool schema authority, Model Execution Profile, session state, context budget, error handling, M² integration, S2 role, bootstrap injection points, observability hooks. | Spike done | 🔄 Active |
| **3.2** | **Curated Worker Packs v1** | Bootstrap knowledge: architecture overview, conventions, policies as system prompt material. Distilled from MK + active codebase. | 3.1 defines what workers need | Planned |
| **3.3** | **Minimal Orchestrator (S5)** | EC/workerbee core structure. Loop: receive task → build system prompt → call LLM → execute tool calls → return result. Based on spike runner architecture. | 3.1 + 3.2 | Planned |
| **3.4** | **Epoptis v0.1** (Strand 1) | System inventory: file scanner, component registry, dependency facts, minimal query API. Rewrite against current architecture. | Experience from 3.3 shows what workers need | Planned |
| **3.5** | **Orchestrator Medium** | Multi-step agentic loop. Use case: "Analyze bug, suggest fix." IST/SOLL comparison. Loop detection, stagnation prevention. | 3.3 + 3.4 | Planned |
| **3.6** | **MK Normative Store v0.1** | Formalize steering documents. Invariants, policies, templates machine-readable. Migration from workspace/. | When workers need machine-readable MK knowledge | Planned |

### Later Phases (3.7+)

| WP | Title | Trigger |
|----|-------|---------|
| 3.7 | Orchestrator Complex | Write → Lint → Test → Loop |
| 3.8 | Epoptis Strand 2 | Nervous System Loop, Signal/Event, Telemetry |
| 3.9 | M² Rate Limiting | When workers can flood requests |
| 3.10 | MK Normative Store Maturity | Machine-readable DB instead of Markdown |

---

## 7. Key Architectural Decisions (from Triangle Reviews)

### 7.1 Confirmed Decisions

| Decision | Rationale | Source |
|----------|-----------|--------|
| **A-lite (Orchestrator first)** | Spike: knowledge was not the bottleneck, orchestration is | Spike 3.0b |
| **OpenAI tools + JSON Schema Draft-07** as canonical format | Works across vLLM and Ollama, proven in spike | Spike 3.0b |
| **Worker owns session state** | Spike pattern, simple, worker has full control | Spike + Triangle Review |
| **Two Epoptis strands, treated separately** | Different timelines, prevents scope creep | Triangle Review consensus |
| **Curated knowledge NOT labeled as Epoptis** | Epoptis = IST facts; curated context = delivery layer | ChatGPT Review |
| **MK Normative Store identified as target** | Formal migration when workers need it, not before | Triangle Review |
| **Rate Limiting (M²) vs. Circuit Breaker (S5)** | M² protects the system (req/min); S5 protects the LLM from itself (stagnation/loops) | Gemini Review |
| **AD-3.2: Unified Execution Entry Point (M²)** | All execution requests flow through M² `/execute`. Thin structural routing (capabilities + runtime status + device topology) to S5 or S2. No semantic analysis. Strategically justified by multi-device roadmap (Spark + ASUS P16 + hybrid). | WP 3.1 v0.6 Triangle Review |
| **AD-3.3: Tool Result Processing Pipeline** | Tool results pass through contractually defined pipeline. Phase 1 = truncation. Compression = reserved. Audit metadata (`processing_stage`, `original_chars`, `delivered_chars`, `trace_ref`) mandatory from Phase 1. | WP 3.1 v0.6 Triangle Review |
| **AD-3.4: Context Budget Contract** | Governance `context_limit` MUST be ≤ runtime `--max-model-len`. Preflight verifies. Mismatch = `preflight_failed`. | WP 3.1 v0.6 Triangle Review |

### 7.2 Open Design Questions (for WP 3.1)

| ID | Question | Options | Recommendation |
|----|----------|---------|---------------|
| RQ-1a | Tool Semantics Authority | S1 defines semantics | **S1** (implements operations) |
| RQ-1b | Contract Normalization Authority | S5 transforms to OpenAI format | **S5** (knows target runtime, extensible) |
| RQ-1c | Request-time Exposure Authority | S5 decides subset, under M² constraints | **S5** under M² policy |
| RQ-2 | Session State Ownership | Worker vs Router vs Runtime | **Worker** (spike-proven) |
| RQ-3 | Model Execution Profile | One config object vs separate registries | **One profile** (parser+template+runtime+constraints) |
| RQ-4 | S2 Router Role | Dumb transport → parser-aware mediation | **Dumb transport** (keep S2 clean) |
| RQ-5 | M² Governance Scope | Tool permissions only vs. session budgets | **Both** (M²=Rate Limiting, S5=Circuit Breaker) |
| RQ-6 | Bootstrap Context Injection | System prompt / tool descriptions / pre-task | **Define slots**, WP 3.2 fills content |

### 7.3 Operational Principles (from Post-Spike Reviews)

These principles emerged from the ChatGPT post-review of the WP 3.1 concept and must be addressed in implementation:

| Principle | Description | When to address |
|-----------|-------------|----------------|
| **Per-Turn Telemetry** | Every turn emits structured telemetry (turn number, tool called, tokens used, stagnation risk). Not just post-mortem audit — live observability. We are building the system Epoptis will later observe. | WP 3.1 Contract (define hooks), WP 3.3 Implementation |
| **Pattern-Aware Stagnation** | Stagnation detection must go beyond `identical_calls >= 3`. Need call-signature entropy check, tool diversity monitoring, similarity detection for near-identical calls (e.g., same tool with offset+200). | WP 3.1 Contract (define interface), WP 3.3/3.5 Implementation |
| **Context Pressure Visibility** | Token estimate per turn with hard warning threshold (e.g., 70% of context limit). Not a solution yet — just making the problem visible before it becomes invisible failure. | WP 3.1 Contract (define field), WP 3.3 Implementation |
| **Tool Schema Versioning** | Tool schema must carry a version tag and/or checksum. S1 evolves; without version tracking, schema drift causes silent failures. | WP 3.1 Contract (define versioning), WP 3.3 Implementation |
| **Preflight Tool Verification** | Preflight must check not just runtime and FC capability, but actual tool availability and permissions. Worker starts → tool denied → loop chaos. | WP 3.1 Contract (define checks), WP 3.3 Implementation |
| **Governance Refresh Trigger** | Optional governance bundle refresh on stagnation or error accumulation. Not fully dynamic, but a trigger to re-evaluate constraints mid-task. | WP 3.5 (Orchestrator Medium) |

---

## 8. Runtime Landscape (Post-3.0a)

### Hardware
**DGX Spark:** ARM64 Grace CPU, Blackwell GPU, 128 GB unified memory, 273 GB/s bandwidth.

### Containers (current)
| Runtime | Container | Port |
|---------|-----------|------|
| vLLM | `nvcr.io/nvidia/vllm:26.02-py3` | 8001 |
| TRT-LLM | `1.3.0rc7` (Scout: `1.3.0rc2` pinned) | 8002 |
| Ollama | System service | 11434 |

### Known Issues
- **Phi-4 vLLM:** Garbage output (NVFP4 KV-cache bug) → use trt_phi4
- **Llama-4 Scout:** MoE deadlock on rc7 → pinned on rc2 (0.9 / 16384)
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
- Epoptis schema seed exists (Pattern 5)

### From Project Rules
- Triangle Review before architectural decisions
- Discuss before creating
- No web research by Claude
- Feature branches for complex sub-projects
- Breakout sessions per WP, results flow back to planning

---

## 10. Reference Documents

| Document | Purpose | Priority |
|----------|---------|----------|
| **This document** | Strategic plan & knowledge base | 🔴 Planning reference |
| `master.md` | Current project state | 🔴 Bootstrap |
| `Target_Architecture.md` v1.0 | Architecture constitution | 🔴 Quality gate |
| `Legacy_Patterns.md` v1.0.0 | Anti-patterns, deferred patterns | 🟡 Design input |
| `SPIKE_REPORT.md` (in `D:\Lab\Spike\`) | Spike 3.0b full results | 🟡 Spike reference |
| `WP_3.1_Worker_Execution_Contract.md` | Active concept | 🟡 Current WP |
| `3.5_Epoptis.md` + Phase3_EPOPTIS_1/2 | Old Epoptis concept (outdated, reference only) | 🟢 Historical |

---

## Document History

| Version | Date | Summary |
|---------|------|---------|
| v1.2.0 | 2026-03-18 | WP 3.1 v0.6 revision: Added AD-3.2 (M² Unified Execution Entry Point), AD-3.3 (Tool Result Processing Pipeline), AD-3.4 (Context Budget Contract) to §7.1. Triangle Review: Claude + ChatGPT + Gemini approved. |
| v1.1.0 | 2026-03-18 | Post-review update: Added WP 3.0c, §7.3 Operational Principles (per-turn telemetry, pattern-aware stagnation, context pressure, schema versioning, preflight tool verification, governance refresh trigger), truncation strategy in §5.3, Circuit Breaker/Rate Limiting distinction in §7.1. |
| v1.0.0 | 2026-03-18 | Initial consolidation from Phase 3 Planning Chat. |
