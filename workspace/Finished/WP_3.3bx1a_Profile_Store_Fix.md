# WP 3.3bx1a — Analysis: Unified Profile Store Defect + S0 Architectural Question

**Version:** v0.2 (PARKED — analysis input for WP 3.4)
**Date:** 2026-03-21
**Author:** Claude (Analysis), Mirko (Architectural Direction)
**Status:** PARKED — not implemented. Defect analysis is valid. Solution deferred to WP 3.4 (S0 Service Registry).

---

## 1. Purpose

This document captures the analysis of two defects found during WP 3.3bx1 AP-1a verification (Qwen3-32B Worker activation). It serves as **input** for WP 3.4 (Service Registry / S0), not as an implementation concept.

**Key finding:** The defects exposed a deeper architectural question — the Runtime Registry was incorrectly scoped under Epoptis (passive observer) instead of being recognized as EC Infrastructure.

---

## 2. Defects Found

### Defect 1: model_id Collision in M² `_build_profiles()` (BLOCKING)

M² `/api/profiles` builds a dict keyed on `model_id`. When S2 delivers two profiles with the same `model_name` (vLLM + TRT for Qwen3-32B-FP4), the later entry overwrites the earlier. The UI cannot resolve the active vLLM profile → `handleSend()` fails with "Could not resolve active model."

**Root cause:** 1:N cardinality (`model_id` → N runtime profiles) not handled. The WP 3.3ax pseudocode assumed 1:1.

**Affected code:** `M2/service.py` `_build_profiles()` line ~410: `profiles[p.model_name] = {...}`

### Defect 2: Worker Badge Delay (~1-2s) (COSMETIC)

UI uses two data sources: S2 (fast, for dropdown) and M² (slow, for badges). Badges appear ~1-2s after dropdown options.

**Root cause:** Dual-source architecture with different latencies.

### Both defects share the same root: UI has two unsynchronized data sources.

---

## 3. The 1:N Cardinality

```
model_id (1)  ←→  (N) S2 Runtime Profiles
───────────────────────────────────────────
nvidia/Qwen3-32B-FP4  →  vllm-qwen32b-fp4   (vLLM)
                       →  trt-qwen32b-fp4    (TRT)
```

This was partially foreseen in WP 3.3ax Review Q7 ("Same model on two devices → compound key") but the case "same model, same device, two runtimes" was missed.

---

## 4. The 5-File YAML Zoo

The same model information exists in 5 files across 2 repos:

```
1. Spark/profiles/vllm_qwen32b_start.sh          → docker run flags (physical truth)
2. Spark/agent/specs/vllm_qwen32b.yaml            → Agent spec
3. EC/router/config/runtimes.yaml                  → S2 knows the profile
4. MK/policies/worker_models.yaml                  → MK governance
5. EC/workerbee/profiles/execution_profiles.yaml   → S5 execution config
```

Manual synchronization. Copy-paste errors (Nemotron config was copied from Qwen3 with wrong parameters). Every new model requires 3-5 file edits. This is the operational pain that a Service Registry would eliminate.

---

## 5. Three-Layer Model (WP 3.3ax — architecturally correct, unchanged)

```
Layer 3: MK (Governance)     — "Was DARF dieses Modell?"      → worker_models.yaml
Layer 2: M² (Aggregation)    — "Vereinte Sicht"               → /api/profiles (temporary)
Layer 1: S2 (Runtime Facts)  — "Was EXISTIERT gerade?"         → runtimes.yaml (temporary)
```

The layers are correct. The problem is Layer 1 + Layer 2 implementation: M² as aggregator is throwaway code (WP 3.3ax D-8), and Layer 1 is scattered across 3 YAML files instead of a central registry.

---

## 6. Architectural Question: S0 vs Epoptis for Registry

**Epoptis per Target Architecture:**
- "Remembers what happened" — Observation
- Store: append-only, immutable
- Rule: "Observe, correlate, alert. Never block, approve, redirect."

**Service Registry characteristics:**
- "What EXISTS right now" — mutable, current state
- Actively written by Agents, actively read by M²/UI
- Operative infrastructure, not observation

**Conclusion:** Runtime Registry does not belong in Epoptis. It belongs in EC as infrastructure (S0), similar to S6 (Config Layer) or S4 (Proxy).

**EC Target Architecture supports this:** EC "Operational state per service (as needed)".

---

## 7. Impact on WP Sequence

Without S0, every WP that adds models or tools re-creates the 5-file sync problem:
- WP 3.3bx1 AP-1b (Nemotron) — again 5 files
- WP 3.3bx2 (Toolshop) — same pattern for tool registry
- WP 3.3b (Write Access) — model-awareness for approval flows
- Every future model addition

**Decision (Mirko, 2026-03-21):** Resequence. WP 3.4 = S0 + Epoptis Scope Clarification, before Toolshop and Write Access.

---

## 8. Deferred Items

| Item | Deferred Until | Reason |
|------|---------------|--------|
| Qwen3-32B Worker execution via UI | S0 (WP 3.4) | model_id collision blocks UI. Chat via vLLM/TRT works. |
| M² `_build_profiles()` Key Fix | S0 (WP 3.4) | M² aggregator is throwaway code. Don't fix what gets replaced. |
| UI Single Source umstellung | S0 (WP 3.4) | Depends on M² fix. |
