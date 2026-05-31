# Gepetto Governance Process

**Version:** v3.0
**Date:** 2026-05-14
**Supersedes:** v2.0 (now in `Finished/`)
**Peers:** `Target_Architecture.md` v1.3, `Coding_Invariants.md` v1.0

---

## 0. What this document is

Normative governance contract. Every concept that touches identity, trust, approval, workspace boundary, UI consumption of governance state, or code-element lifecycle is measured against §1–§2. §3 supplies the mandatory Quality-Gate check.

**These rules are guidelines, not dogma.** Reality can produce good reasons to deviate. Deviations are documented in the concept, justified, and reviewed by Triangle. The intent is to force explicit reasoning when a rule is bent, not to make rules unbreakable. AIs and humans reading this document should treat the rules as the default and the reasoning as the override mechanism.

Scope: identity, trust, approval, workspace boundary, encapsulation, code-element lifecycle.
Out of scope: LLM-runtime lifecycle (→ `Target_Architecture.md` §3a). IST description (→ code + FACT_SHEETs). Backlog (→ `BacklogMaster.md`).

---

## 1. Rules

### 1.1 Single Source of Truth

- **R1.1.1** Each persistent governance attribute has exactly one canonical owner: one column, one table, one database.
- **R1.1.2** Each persistent attribute is classified as **MK-owned (Policy)** or **EC-owned (Operational)**. Classification is fixed at introduction; revision requires Triangle Review.
- **R1.1.3** MK-owned attributes are written only by MK-authorized tooling (Governance Tooling CLI or explicitly approved S1 ops endpoints).
- **R1.1.4** EC-owned attributes are written only by the owning EC service.
- **R1.1.5** Caches are advisory. Cache vs. owner disagreement → cache is stale, owner wins.
- **R1.1.6** UI value vs. DB source disagreement → UI is wrong. No negotiation.
- **R1.1.7** Boundary cases (operator-intent values persisted as runtime parameters) are classified by **effect**, not by who sets them. Operational effect → operational.
- **R1.1.8** Cross-DB foreign keys are enforced at the writer's tooling layer, not by SQL.

### 1.2 UI as Intent Surface and Read-Only State Consumer

- **R1.2.1** The UI is the operator's intent surface. It initiates operative reality by sending intent through service-layer endpoints (M², S1, S2) that translate intent into validated mutations.
- **R1.2.2** The UI does not write to any database directly. All persistence flows through service endpoints.
- **R1.2.3** The UI does not own authoritative state. Polling caches are display-only; the DB owns truth.
- **R1.2.4** The UI offers adjustments only within DB-declared bounds. It does not invent bounds and does not soften them.
- **R1.2.5** The UI does not query SQL, does not introspect internal Pydantic models, does not assume backend table schemas.
- **R1.2.6** The UI's awareness of backend state is bounded by polling latency. The UI does not re-derive state from local observation.
- **R1.2.7** The UI consumes lifecycle state (e.g. runtime status) read-only. Lifecycle transitions happen via intent endpoints, never via direct DB writes.

### 1.3 Encapsulation Boundary with DTO Mandate

- **R1.3.1** Every service boundary the UI consumes exposes a UI-stable DTO layer.
- **R1.3.2** A UI-stable DTO is a typed contract whose field names and shapes are governed by UI evolution, decoupled from internal model refactors.
- **R1.3.3** Required DTO boundaries:

  | Boundary | DTO location |
  |---|---|
  | M² ↔ UI | `Gepetto/M2/dtos/ui/` |
  | S1 ↔ UI | `Gepetto/EC/file_service/dtos/ui/` |
  | S2 ↔ UI | `Gepetto/EC/router/dtos/ui/` |

- **R1.3.4** Server-internal boundaries (S2↔M², EC↔DB, M²↔MK in-process, Spark Agent↔S2) do not require UI-stable DTOs.
- **R1.3.5** UI consumption without a UI-stable DTO is a boundary violation.
- **R1.3.6** DTO drift (DTO shape ≠ actual response shape) is a boundary violation.
- **R1.3.7** Parallel truth sources (two endpoints serving the same catalog) are a boundary violation. UI consumes exactly one.

### 1.4 Lifecycle Discipline

- **R1.4.1** Every code element has an implicit lifecycle status:

  | Status | Definition | Retirement trigger |
  |---|---|---|
  | Productive | ≥1 active consumer, current purpose | n/a while productive |
  | One-shot-completed | One-time migration/bootstrap, executed, re-runs empty | Successful execution + downstream cleanup |
  | Stub-never-implemented | Forward reservation, no implementation, no consumer | Either named owning BL + concrete plan, or drop |
  | Orphaned-after-retirement | Infrastructure for retired concept | Predecessor retirement closed |
  | Deprecated-with-replacement | Replacement productive, kept for transition | Last consumer migrated |

- **R1.4.2** Any element classified non-productive is a review candidate. Either a documented retention reason (named owning BL, transitional bridge with retirement date) or a retirement decision applies. Default is review, not automatic drop.
- **R1.4.3** Retention without documented reason is debt.
- **R1.4.4** Concepts introducing new code elements declare the expected lifecycle.
- **R1.4.5** Concepts retiring code elements classify them and confirm retirement triggers fired.
- **R1.4.6** σ-pivot principle: preserve infrastructure only for concrete named consumers. Hypothetical future consumers do not justify preservation.

---

## 2. Workflow Order by Client Type

| Client Type | Pre-condition | Order | Authority Boundary |
|---|---|---|---|
| Operator (`internal_0`) | Bootstrap identity | Governance Tooling → operative use | Full access via authz flags |
| Internal Provider (`internal_1..3`) | MK slot active + EC profile owned | Runtime → governance overlay | Per-client `workspace_root` |
| External Consumer (`external_1..3`) | MK slot active + approval flags + workspace_root | Governance → no own runtime ownership | Per-client `workspace_root` + signed identity (BL-062) |

- **R2.1** `workspace_root` is the single operative authority boundary for read/write. Server-side wins; client-side bootstrap paths are anchors, not boundaries.
- **R2.2** External clients do not own runtimes. They consume runtimes hosted by internal providers.
- **R2.3** `governance_authorized` and `registry_authorized` are default-denied. Operator slot has them set in seed. Other slots require explicit grant.
- **R2.4** Workspace-root change triggers session revocation and pending-write reject for operations outside the new root. Non-optional.

---

## 3. Quality-Gate Check

Mandatory mental check for every concept that touches §1 or §2. Performed at master.md Lifecycle Step 4c, parallel to the Coding Invariants Check (Step 4b). Both run *after* Triangle Review as quality-optimization passes on the matured concept. Where the check finds gaps, the concept is adjusted — adjustments land in the relevant AP. Passing checks are not separately documented in the concept; the concept itself reflects the result. Reading this document earlier is discouraged: it would constrain the solution space during free design exploration. The intent is continuous evolutionary pressure on both the concept and on this document — if reality has a good argument against a rule, the rule is questioned, not the reality.

### 3.1 Questions

- **Q1 (R1.1)** For every persistent attribute introduced, modified, or relied on: owner named (DB/table/column)? Writer named? No parallel sources? Caches marked advisory?
- **Q2 (R1.2)** Does the UI initiate state changes only through service endpoints? Any UI write bypassing a service endpoint? Any UI control exceeding DB-declared limits?
- **Q3 (R1.3)** Any UI consumption of a service boundary without UI-stable DTO? Any parallel truth sources?
- **Q4 (R1.4)** Every retired element classified and trigger satisfied? Every new element's expected lifecycle declared?
- **Q5 (R2)** Workflow order matches §2 table for affected client type? `workspace_root` respected as operative boundary?

### 3.2 Internal verdict categories (used during the mental check, not written into the concept)

| Verdict | Meaning |
|---|---|
| ✅ PASS | Rule satisfied. |
| ⚠️ PARTIAL | Partial compliance — adjustment in the AP, or remediation tracked. |
| ❌ FAIL | Violation. Either corrective adjustment in the AP, or operator-accepted trade-off noted in the AP. |
| 🟦 N/A | One-sentence-justifiable absence. |

FAIL does not auto-block. FAIL forces a documented decision in the relevant AP. Triangle Review may escalate FAIL to blocking.

---

## 4. Document Boundaries

| Document | Holds |
|---|---|
| `Target_Architecture.md` | Domains, dependency rules, prohibitions, governance types |
| `Governance_Process.md` (this) | Governance rules, DTO mandate, lifecycle discipline, client-workflow order |
| `Coding_Invariants.md` | Cross-module call discipline, code-level patterns |
| Code + FACT_SHEETs | IST: implementations, columns, endpoints, workflows |

Reading order for new contributors: TA → this → Coding Invariants → active BL Concept.

---

## 5. History

| Version | Date | Note |
|---|---|---|
| v1.0 | 2026-04-28 | Initial under BL-046, Triangle-reviewed, → `Finished/` at v2.0 |
| v2.0 | 2026-05-08 | IST snapshot under BL-051 AP-12, no Triangle, lost v1.0 normative substance, → `Finished/` at v3.0 |
| v3.0 | 2026-05-14 | Re-written as normative contract: 4 rule blocks, workflow order, Quality-Gate. 