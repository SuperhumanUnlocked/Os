---
Header_Standard: "V1.4"
Title: "Sprint 3 Handover — Observability & Audit"
DocType: "Spec"
System: "Gepetto"
Component: "Gepetto.Security.Gateway"
FilePath: "workspace/Sprint3_Handover.md"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Transition from Sprint-2 (Policy) to Sprint-3 (Observability + Audit) implementing Epoptis v0.1 and trust telemetry."
DocID: "wp4-sprint3-handover-20251111"
Visibility: "Visible"
Calls: ["Gepetto.WorkerBee.Core", "Gepetto.CORDIS.API"]
DependsOn: ["Header_Template.md", "trust_policy.json", "Phase2_Detailed_Spec.md"]
---

# Sprint 3 Handover — Observability & Audit (Epoptis v0.1)

## 🧭 Context Recap — End of Sprint 2
Gateway v2.1 (Commit `bf28831`) finalized.  
**Delivered:**  
- HMAC + Replay Protection + Allowlist  
- Policy Module (TokenBudget Two-Phase)  
- Redaction System v2.1 (Soft-Cap 64 KB)  
- WorkerBee Adapter v2.0 (Retry/Backoff)  
- Health Upgrade (Parallel Probes < 250 ms)  
- 15 Tests ✅ / 0 Failures  
- trust_policy.json v2.1 backward-compatible  

Gateway Core stable → ready for Observability layer activation and CORDIS trust_log binding.

---

## 🎯 Sprint 3 Objectives

| # | Objective | Deliverable |
|---|------------|-------------|
| 1 | **Observability Core (v3.0)** | `observability/metrics.py` aggregator + Prometheus/JSON export (p95 latency, error taxonomy) |
| 2 | **Audit Trail / Epoptis v0.1** | `audit.py` → CORDIS `trust_log`; correlation IDs; replayable traces (JSONL) |
| 3 | **View Module** | `observability/audit_viewer.py` (optional CLI) |
| 4 | **Testing & Validation** | Unit (3 metrics + 3 audit); Integration (2 query + CORDIS write); Runtime target p95 < 2 s local / 5 s escalated |

---

## 🧩 Dependencies / Interfaces
- **CORDIS:** SQLite `trust_log` (schema v2.2) → append-only meta audit  
- **WorkerBee:** correlation ID and duration telemetry required  
- **Policy Router:** already emits budget and redaction metadata  
- **Tools:** `tools/validate_sprint1_static.ps1` unchanged for header + pytest validation  

---

## ⚙️ Implementation Plan
**Branch:** `feature/wp4-sprint3-observability-audit`  

1. Create `observability/metrics.py` (base collector + exporters)  
2. Extend Gateway router → emit structured logs (JSON)  
3. Implement `audit.py` → writes to CORDIS `trust_log`  
4. Add CLI viewer (optional) `audit_viewer.py`  
5. Write tests (8 total) + validate runtime p95 targets  
6. Commit + tag `v1.8.0-wp4-sprint3` after Builder passes  

---

## ✅ Definition of Done (DOD)
- `/stats` returns Prometheus-style metrics + JSON mode  
- Each external request → `trust_log` entry (created_at, duration, status, error_code)  
- Correlation IDs consistent Gateway ↔ WorkerBee ↔ CORDIS  
- p95 latency ≤ 2 s (local), ≤ 5 s (escalated)  
- Static builder validation = clean (no duplicates / header violations)  

---

## 📎 Reference Files
1. `workspace/readme.md` (workflow protocol)  
2. `workspace/Status.md` (current focus = M4 Sprint-3)  
3. `workspace/WP4_Master_Design.md` (system design)  
4. `workspace/Architecture.md` (system overview)  
5. `workspace/Phase2_Detailed_Spec.md` (CORDIS v2.1 schema details)  
6. `workspace/Header_Template.md` (header standard v1.4)  
7. `workspace/File_Descriptions.md` (file inventory)  

---

**Maintainer:** Mirko Kubin  
**Created:** 2025-11-11  
**Version:** v1.0-draft  
**Next Milestone:** M4 Sprint-3 Completion → `v1.8.0-wp4-sprint3`  
