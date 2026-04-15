# Phase 4 Strategic Framework: Cognitive Architecture — Dual-Node Context Separation

**Version:** v0.5  
**Date:** 2026-04-14  
**Author:** Claude (Implementation Partner)  
**Status:** STRATEGIC FRAMEWORK — Phase 4.1 ready for WP planning, Phases 4.2–4.3 intentionally open  
**Input:** Triangle Review (ChatGPT, Gemini) + Mirko architectural decisions  
**Target Architecture Check:** v1.1 validated, no hard violations (see §8)

---

## 1. Problem Statement

Gepetto OS orchestrates three runtimes, manages model lifecycles, executes tool calls, and enforces governance. **But it is not practically usable for sustained work.**

**Root Cause:** The KV-Cache of local LLMs is consumed by low-value tokens (tool schemas, raw JSON responses, accumulated stale history) while high-value tokens (task context, reasoning state, condensed results) are displaced. After a few tool-calling turns, conversation quality collapses.

**Strategic Goal:** Make Gepetto practically usable for daily work — not as a demo, but as a tool.

---

## 2. Strategic Idea: Separation of Cognition and Execution

### Core Principle

Split cognition and execution across specialized roles on dedicated hardware. The Architect thinks. The Executor acts. Neither wastes context on the other's job.

| Role | Responsibility | Hardware | Models |
|------|---------------|----------|--------|
| **Architect** | Reasoning, planning, conversation, analysis | Spark (128GB UMA) | Large: 32B–72B |
| **Executor** | Tool calling, data retrieval, structured operations | ProArt P16 (24GB VRAM, RTX 5090) | Small FC-capable: 7B–14B NVFP4 |

This separation only works if each node is independently solid. The architecture is built bottom-up, phase by phase.

### Locked Architectural Decisions

| ID | Decision | Rationale |
|----|----------|-----------|
| **CA-1** | Agent per Device is a design principle | An Agent owns the LLM instances of its device. Same API, device-specific implementation. No exceptions. |
| **CA-2** | Windows Agent as EC service (Agent1) | Same HTTP interface as Spark Agent (Agent2). Windows process management instead of containers. |
| **CA-3** | M² remains Gate + Routing + Policy only | No cognitive logic in M². Context management is a separate concern. (Target Architecture §2a: M² at upper complexity boundary.) |
| **CA-4** | Each phase delivers standalone value | No phase exists solely to enable the next one. If we stop after any phase, the system is better than today. |

### Decisions Deferred to Phase Design

| Topic | Deferred To | Rationale |
|-------|-------------|-----------|
| Context management architecture (placement, module structure) | Phase 4.2 design | Depends on Phase 4.1 experience and concrete requirements |
| Delegation protocol (structured vs. NL vs. hybrid) | Phase 4.3 design | Depends on Phase 4.2 results and Executor model capabilities |
| Session State structure and persistence | Phase 4.2 design | Premature to lock without operational experience |
| Tool result envelope format | Phase 4.2 design | Needs concrete analysis of actual tool outputs |

---

## 3. Phase Plan

### Guiding Principle

Every phase produces a system that is **independently useful**. Design decisions for each phase are made when the previous phase is complete and we have concrete operational experience.

```
Phase 4.1 (Second Node — fully operational)
  ↓
  Two independently usable compute nodes
  ↓
Phase 4.2 (Memory & Context — per node)          ← Design after 4.1 complete
  ↓
  Each node useful for sustained daily work
  ↓
Phase 4.3 (Architect/Executor Protocol)           ← Design after 4.2 complete
  ↓
  Coordinated cognitive architecture
```

---

## 4. Phase 4.1 — Second Node Fully Operational

**Goal:** The ASUS ProArt P16 runs as a complete Gepetto compute node. Architecturally identical to Spark (same integration patterns), capacitively complementary (different models, different strengths).

**What "architecturally identical" means:** S0 registered, S2 routable, Agent-managed lifecycle, UI visible, health-checked. Same patterns — not the same models, not the same capacity.

**What is NOT required for Phase 4.1:** Full profile parity with Spark. All three runtimes. TensorRT (may be validated but is not a blocker). Identical model palette.

### 4.1a — Assessment Center & Hardware Validation

| Task | Detail |
|------|--------|
| Assessment Center | `Gepetto/Epoptis/assessment/` — erster Epoptis-Bewohner. 14 Assessments in 5 Kategorien (INFRA, CHAT, FC, PERF, RES). Standardisierte Eignungsprüfung für LLMs auf beliebigen Devices. |
| vLLM on ProArt | Install vLLM with RTX 5090 support. Test NVFP4 models (Qwen 7B, 14B). |
| FC validation | Confirm tool-calling works reliably on selected models. |
| Performance baseline | TTFT, tokens/sec, max context length per model. |
| TensorRT (optional) | Test if applicable to RTX 5090. Not a Phase 4.1 blocker. |
| Runtime Reference Docs | Fact Sheets für Spark + ProArt (Device-Specs, Pfade, Start-Befehle). |

### 4.1b — Agent1: Windows Runtime Agent (EC Service)

**Design Principle (CA-1):** An Agent owns the LLM instances of its device.

| Property | Agent2 (Spark) | Agent1 (ProArt) |
|----------|---------------|-----------------|
| Platform | Linux (ARM64) | Windows (x86_64) |
| Process model | Docker containers, systemd services, shell scripts | Windows processes (subprocess management) |
| HTTP API | `/start`, `/stop`, `/status`, `/health`, `/resolve` | **Same API** |
| Profile source | YAML specs from `Spark/agent/specs/` | YAML specs (location TBD, likely `Gepetto/EC/agent1/specs/`) |
| Runtime management | Container lifecycle | Process lifecycle (start/stop/monitor vLLM processes) |
| Port | 8000 (on Spark network) | TBD (e.g., 8400 on localhost) |

**Implementation:** Agent1 is a Python HTTP service under EC. Same endpoint contract as Agent2. Internally uses `subprocess.Popen` for process management. First-class concerns: process health monitoring, clean shutdown, zombie prevention, stdout/stderr capture.

**Target Architecture alignment:** §3a Device-Local Agents. Agent1 fills the "TBD" slot in the Agent Taxonomy. Not in inference path (§3a invariant).

### 4.1c — S0 Registry: Multi-Device

| Change | Detail |
|--------|--------|
| New table: `devices` | `device_id` (PK), `name`, `host`, `agent_port`, `agent_url`, `status` |
| Extended: `runtime_instances` | Add `device_id` FK referencing `devices` table |
| Migration | Additive — existing Spark entries get `device_id = 'spark'`. No breaking changes. |
| Admin CLI | `admin list-devices`, `admin show-device <id>` |

### 4.1d — Integration into Gepetto

| Task | Detail |
|------|--------|
| S2 Routing | Router resolves models via S0, which now includes device info. Routes to correct Agent endpoint. |
| RuntimeManager | Speaks to Agent1 (ProArt) and Agent2 (Spark) via identical HTTP API. Device-aware, not device-specific. |
| UI visibility | ProArt models visible in Workbench. Start/stop/status controls work identically to Spark models. |
| Health checks | Agent1 health endpoint integrated into system health dashboard. |

### Phase 4.1 — Definition of Done

- [ ] Assessment Center v0 operational (`Gepetto/Epoptis/assessment/` with runner + 14 assessments)
- [ ] vLLM runs stable on ProArt with at least one FC-capable model (e.g., Qwen 14B NVFP4)
- [ ] Agent1 service running, HTTP API matches Agent2 contract
- [ ] Agent1 can start, stop, and report status of vLLM processes
- [ ] `devices` table in S0, ProArt registered with models and runtime instances
- [ ] S2 routes to ProArt models correctly
- [ ] RuntimeManager communicates with Agent1 identically to Agent2
- [ ] ProArt models visible and controllable in Workbench UI
- [ ] Health checks pass for Agent1 and ProArt runtimes
- [ ] Tests green (existing + new Agent1/multi-device tests)

---

## 5. Phase 4.2 — Memory & Context Management (Strategic Direction)

**Goal:** Each node sustains longer, useful conversations. Context is managed so important information survives and unimportant information is evicted.

**Outcome:** Gepetto is practically usable for daily work. Both nodes handle multi-turn tool-calling conversations without quality degradation.

### Known Strategic Direction

These directions are established from the Triangle Review and will guide the Phase 4.2 design:

- **Tool context is the primary damage source.** Schema overhead and raw tool results consume the most tokens. This must be addressed first.
- **Context management is NOT in M².** M² remains Gate + Routing + Policy (CA-3, Target Architecture §2a).
- **Session data has multiple semantic categories** with different architectural homes (Execution State → EC, Conversation Compaction → future Kalliope, Evidence References → future Epoptis). Pragmatic co-location is acceptable while those domains don't exist, but conceptual separation from day one.
- **Compaction is a function, not a role.** No dedicated service, no grand infrastructure.
- **On-demand evidence access.** Models see condensed results by default, but can request raw data when needed.

### Design Decisions Deferred to Phase 4.2 Planning

| Decision | Why Deferred |
|----------|-------------|
| Exact module placement (EC-internal? new service? utility layer?) | Depends on 4.1 integration experience |
| Session State structure and schema | Needs concrete analysis of actual conversation patterns on two nodes |
| Compaction trigger (token count? turn count? hybrid?) | Needs operational data from 4.1 daily use |
| Tool result envelope format (digest generation: rule-based vs. LLM?) | Needs analysis of actual tool outputs across both nodes |
| Selective schema injection strategy (keyword? explicit? capability-based?) | Needs understanding of real usage patterns |
| Work package decomposition (sub-phases, AP structure) | Designed when 4.2 planning begins |

### Target Architecture Notes

- Temporary co-location of Kalliope/Epoptis-semantic data in EC is a **documented, conscious compromise** — justified by the non-existence of those domains. No §8 violations. Migration paths must be defined in the 4.2 concept.

---

## 6. Phase 4.3 — Architect/Executor Protocol (Strategic Direction)

**Goal:** The two nodes work as a coordinated system. The Architect thinks, the Executor acts, neither wastes context on the other's job.

**Prerequisite:** Phase 4.1 + Phase 4.2 complete. Both nodes independently operational and memory-managed.

### Known Strategic Direction

- **Architect (Spark, large models) delegates to Executor (ProArt, small FC models).** The Architect's context contains no tool schemas and no raw tool results. The Executor's context contains no conversation history.
- **Delegation is bounded.** The Executor operates within defined constraints (tool whitelist, step limits, write permissions). The exact protocol format (structured, hybrid, NL) is a Phase 4.3 design decision.
- **Executor Mode is a configuration of S5**, not a new component. The existing Agentic Loop runs with scoped context.
- **Routing decision** (does this turn need tools?) fits M² Flow Control responsibility.

### Design Decisions Deferred to Phase 4.3 Planning

| Decision | Why Deferred |
|----------|-------------|
| Delegation protocol format (structured A, hybrid A+, NL B) | Depends on Executor model capabilities observed in 4.1 + 4.2 |
| Task Envelope schema (if structured) | Depends on real delegation patterns from 4.2 usage |
| Context Preparation module design | Depends on 4.2 architecture |
| Routing logic (tool-needed detection) | Depends on 4.2 prompt structure |
| S5 Executor Mode implementation | Designed when 4.3 planning begins |

### Target Architecture Notes

- No hard violations identified. The Architect/Executor distinction is an operational pattern within EC, not a new domain.
- The "Architect" role is not an architectural entity — it's a usage pattern for existing models/runtimes.

---

## 7. Hardware & Capacity Overview

| Property | Spark | ProArt P16 |
|----------|-------|------------|
| Role (Phase 4.1–4.2) | Independent compute node | Independent compute node |
| Role (Phase 4.3) | Architect — reasoning, conversation | Executor — tool calling, data retrieval |
| CPU | ARM64 (Grace) | x86_64 |
| Memory | 128GB UMA | 64GB RAM + 24GB VRAM (RTX 5090) |
| OS | Linux | Windows |
| Runtimes | vLLM, TensorRT, Ollama | vLLM (primary). TensorRT optional. |
| Model class | Large: 32B–72B | Small FC-capable: 7B–14B NVFP4 |
| Agent | Agent2 (container/systemd lifecycle) | Agent1 (Windows process lifecycle) |
| Network | 192.168.50.151 | 127.0.0.1 (localhost) |

---

## 8. Target Architecture Validation

Validated against Target Architecture v1.1, Quality Gate §16.

| Prüfpunkt | Phase 4.1 | Phase 4.2 | Phase 4.3 |
|-----------|-----------|-----------|-----------|
| Domain Boundaries (§10) | ✅ Agent1 in EC, §3a. Epoptis instantiated with Assessment as first resident. | ⚠️ Documented compromise: Kalliope/Epoptis data temporarily in EC | ✅ Operational pattern, no new domain |
| Five Prohibitions (§8) | ✅ | ✅ | ✅ |
| Dependencies (§11) | ✅ | ✅ | ✅ |
| Governance Type (§6) | ✅ | ✅ | ✅ |
| State Ownership (§5) | ✅ S0 extension, EC-local | ⚠️ Session data as EC-local operational state, acceptable while Kalliope/Epoptis don't exist | ✅ |
| M² Load Warning (§2a) | ✅ | ✅ CA-3 | ✅ Flow Control only |
| Agent Invariant (§3a) | ✅ Agent1 fills TBD slot | n/a | ✅ Not in inference path |

---

## 9. Risks

| Risk | Phase | Mitigation |
|------|-------|------------|
| Windows process management complexity | 4.1 | Agent1 focuses on subprocess lifecycle. Proven patterns. |
| vLLM / RTX 5090 compatibility | 4.1 | Validate in 4.1a before integration. Ollama as fallback. |
| S0 multi-device migration | 4.1 | Additive schema change, no breaking changes. |
| Context management architecture unclear | 4.2 | Intentionally deferred. Design based on 4.1 experience. |
| Delegation protocol unclear | 4.3 | Intentionally deferred. Design based on 4.2 experience. |
| Scope creep across phases | All | CA-4: each phase standalone. No phase builds infrastructure "for later". |

---

## 10. Decision Request

1. **Adopt** this framework as Phase 4 strategic direction
2. **Lock** architectural decisions CA-1 through CA-4
3. **Begin** Phase 4.1 WP planning (second node, Agent1, S0 multi-device)
4. **Defer** Phase 4.2 design to after Phase 4.1 completion
5. **Defer** Phase 4.3 design to after Phase 4.2 completion
