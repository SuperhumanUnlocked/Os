# BL-052A — Integration Requirements (Assessment Center → E³ GATE)

**Version:** v1.0 — PERSISTED as program frame (operator approval 2026-07-19). Defines stages, dependencies, boundary contracts, shared invariants for BL-052A-S1/S2/S3. Execution concepts: `BL-052A-S1_GATE_Concept.md` (approved, persisted alongside); S2/S3 concepts authored at their stage triggers. Companion to `Gepetto Assessment Measurement Logic v1.1` (frozen assessment-contract@v1; moves to `Gepetto/E3/llmac/` in S1 AP-1 — dir renamed gate→llmac in BL-052 pre-W5 cleanup).

---

## 1. Placement rulings (operator, 2026-07-19)

**a) Assessment Center = first resident of E³** (`LLM Assessment Center — GATE`). Axis: candidate vs. legacy. E³ owns the complete experimental qualification of candidates; **Epoptis** = measurement/self-perception of production/legacy (future charter). A production subject with a qualification-relevant change becomes STALE (ML E6) and returns to E³ as candidate. TA unchanged — rulings conform to TA §2d + §5 ("Audit storage → Epoptis" in E³'s not-belongs column); verified against review dissent.
**b) Discovery = EC/Discovery (D1)**, own non-operative EC module — NOT in S2 (router = operative hot path, later multi-instance; candidate-discovery ≠ S2's operative model-discovery). D1 is on-demand (invocable, no daemon), dumb (queries agent inventory endpoints, aggregates, emits versioned snapshot), no DB, no delta. S2's operative role untouched.

## 2. End-to-end process flow (settled)

```
1  EC Agent (device-local inventory scan, library)  →  D1 (aggregation)  →  timestamped snapshot (transient)
2  Snapshot + Registry read-view  →  E³ GATE: DELTA
      new+unregistered → candidate · runtime/qualification change → STALE (E6) · artifact gone, profile remains → W9/W11 finding
   Delta stored in E³ DB (Registry only READ)
3  Delta → campaigns per MEASUREMENT_LOGIC (new + legacy models as candidates in the SAME harness)
4  Results → E³ evidence store (lifecycle §4)
5  GATE: comparison E³-internal (vector + Pareto per platform) → upgrade recommendation (E³ artifact)
6  Operator decides (vision: MK replaces exactly this step) → decision artifact (temporary until MK Synthesis Ledger)
7  Registry/central LLM DB: profile + hash + decision_ref + qualification_ref (W5 schema, W6 generates) → deployment
8  Discovery detects later change → STALE → back to E³
```

Delta computation = E³ GATE (EC snapshot transient, Registry read-only). Comparison + recommendation = E³-internal (legacy runs as candidates through the same harness — no cross-module comparison, no legacy import).

## 3. Discovery library design

Standalone library (device-local scan: models incl. docker/Ollama/non-docker stores, containers, runtime versions, hardware facts). Hosts: device agent (inventory endpoint, S2 stage) · EC/Discovery D1 (aggregation, S2 stage) · Bootstrapper BL-085 (standalone, later) · Registration/restart-scan UX BL-106/UI-BL (later). Andocks set in BacklogMaster (BL-085, BL-106: reuse library, never a second scanner).
**Three preparations (in the design now):** (1) versioned platform-neutral snapshot schema — identical for operation and installation; (2) empty-baseline delta = designed-valid case (fresh install: "everything new"); (3) trigger-agnostic scan (invocable, idempotent, read-only; caller-blind). First D1 implementation validated against the frozen W0-A inventory.

## 4. Semantic ownership + evidence lifecycle

| Function/data | Owner |
|---|---|
| Discovery delta, plans, campaigns, driver, scoring, aggregation, **evidence store**, qualification_id/status, upgrade recommendation | **E³ GATE** |
| Decision artifact (decision_id, selected subject, rationale, trade-offs, evidence refs) | **Operator** (temporary named artifact until MK Synthesis Ledger; then MK) |
| Central LLM DB / Registry: deployable identity · runtime profile · profile_hash · deployment state · qualification_ref · decision_ref | **EC Registry** — references only; never assessment status as primary truth, never full decisions, never evaluations |
| Runtime lifecycle execution | **EC/S2** via device agents |
| Snapshot production | **EC/Discovery (D1)** — no DB, no delta, no truth |
| System audit events (assessment_started, runtime_start_requested, run_completed, run_invalid, assessment_completed — no scores) | published by E³ via **AuditEventPort/FileAuditOutbox**; Epoptis consumes later via EpoptisAuditAdapter (no invented inbox) |
| Production operational observation | **Epoptis** (future charter) |

**Evidence lifecycle:** `WORKING / COMPLETED / SEALED / SUPERSEDED / PURGE_ELIGIBLE` (+ ABORTED/CORRUPT operational states in S1). SEALED = referenced by an operator decision: immutable, content-addressed/hash-verified, durably resolvable, retained ≥ as long as any decision/deployment references it. Evidence root lives OUTSIDE the source repo (config layer / `GEPETTO_LLMAC_EVIDENCE_ROOT`); repo carries only summaries, evidence reference records, hash indexes, operator-approved cleaned reports.

## 5. EC-boundary adapters + request paths

E³ never touches devices directly. Contracts: `DeviceInventoryAdapter` (agent inventory + D1; S2) · `RuntimeLifecycleAdapter` (GATE requests, S2 executes; **S2 API must offer non-blocking start/job semantics** — S2-concept requirement; S1 uses ManualPrpLifecyclePort exception, ends with S1) · `RuntimeEvidenceAdapter` (init-log evidence; S1: ManualRuntimeEvidenceProvider with full-capture retention + provenance) · `AssessmentEndpointAdapter`. Also: state-transition simulators (ML F2), manifest auto-emission, runtime-native perf wrappers, M²-governed external judge (ML F8), device-state capture + UMA watch.
**Dual request paths:** L0–L4 `GATE → client → isolated runtime endpoint`; L5 `GATE → real Gepetto path → M²/S2 → runtime` (failure attribution).

## 6. Stages

| Stage | Content | Consumer | Legacy |
|---|---|---|---|
| **S1** (concept approved) | E³/GATE scaffold · identities/canonicalization · validity · manifests · evidence store (external root, atomic) · ports/adapters/parsers · client/driver/5-command CLI · PRP execution | PRP probes | untouched |
| **S2** (trigger: PRP results + **W5 frozen + W6 minimal generator**) | agent read-only extension (init evidence + device state + inventory, ONE extension) · Discovery library + D1 · GATE delta · full L0/L1 + gate-rule matrix v1 · W5-based snapshots mandatory | operator's all-models L0/L1 round | **frozen** (no extensions) |
| **S3** (trigger: S2 admission done) | capability packs · simulators · C1/C2 code exec · context curves · DE/EN tasks · adaptive budgets · qualification bundles + sealing · recommendation generator | W8/W9 → W10 | coverage map vs. 14 tests → **retirement** |

Not in BL-052A: UI (new BL) · MK automation (vision) · model add/remove automation (= I2) · profile generation (BL-050/W6).

## 7. Boundary artifacts + open items

Defined in S1 concept: snapshot contract (incl. startup_profile_hash + profile_hash_authority) · canonicalization algorithm · run-state machine · evidence layout + atomic semantics · audit-event outbox. Still open (owner): S2/agent API contract capture (S2 concept pre-IST) · D-prefix collision check (S1 AP-1) · evidence purge rules (post-S2) · judge pinning + budget (operator, pre-S3) · DE coverage sizing + L1 gate-rule matrix (S3) · decision-artifact format (pre-W10).
