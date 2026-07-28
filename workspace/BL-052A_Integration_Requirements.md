# BL-052A — Integration Requirements (Assessment Center → E³ GATE)

**Version:** v1.2 — ARCH-REVISED 2026-07-28. Defines stages, dependencies, boundary contracts, consumer obligations, and shared invariants for BL-052A-S1/S2/S3 under Framework v1.4/I13. Execution concepts: `BL-052A-S1_LLMAC_Concept.md` is the closed S1 record; S2, S3-A, and S3-B concepts are authored at their stage triggers. Companion to `Gepetto Assessment Measurement Logic v1.1` (frozen `assessment-contract@v1`). **Revision:** consumer-bound G3/G4 proof, W5 R4 seed ownership, and production-consumer requirements folded in; no separate amendment remains.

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

**Evidence lifecycle:** `WORKING / COMPLETED / SEALED / SUPERSEDED / PURGE_ELIGIBLE` (+ ABORTED/CORRUPT operational states in S1). SEALED = referenced by an operator decision: immutable, content-addressed/hash-verified, durably resolvable, retained ≥ as long as any decision/deployment references it. **Variante B (amended 2026-07-25 — framework I10 / §3b.2):** SEALED protects exclusively the canonical Specification/Observation/Interpretation records; raw captures (init/full logs, device captures, raw dialogs) are a temporary extraction source, deletable under the I10 retention checklist even while a derived record is SEALED. Evidence root lives OUTSIDE the source repo (config layer / `GEPETTO_LLMAC_EVIDENCE_ROOT`); repo carries only summaries, evidence reference records, hash indexes, operator-approved cleaned reports.

## 5. EC-boundary adapters + request paths

E³ never touches devices directly. Contracts: `DeviceInventoryAdapter` (agent inventory + D1; S2) · `RuntimeLifecycleAdapter` (GATE requests, S2 executes; **S2 API must offer non-blocking start/job semantics**; the S1 `ManualPrpLifecyclePort` exception is closed and may be replayed but never used for new starts) · `RuntimeEvidenceAdapter` (init-log evidence; S1 captures are historical replay inputs) · `AssessmentEndpointAdapter`. W5-R4 creates the first production vLLM reference-adapter/evaluator seed and transfers ownership to W6 at W6-open; W6 expands it into the productive vLLM generation strategy. S2 consumes the resulting artifacts and the AP-4 campaign/window contracts. Also: state-transition simulators (ML F2), manifest auto-emission, runtime-native perf wrappers, M²-governed external judge (ML F8), device-state capture + UMA watch.
**Dual request paths:** L0–L4 `GATE → client → isolated runtime endpoint`; L5 `GATE → real Gepetto path → M²/S2 → runtime` (failure attribution).

## 6. Stages

| Stage | Content | Consumer | Legacy |
|---|---|---|---|
| **S1 — CLOSED** | E³/GATE scaffold · identities/canonicalization · validity · manifests · evidence store · ports/adapters/parsers · client/driver/CLI · historical PRP mechanism evidence | replay/fixtures only; no execution queue | untouched |
| **S2** (trigger: **W5 G3-Spark held + W6 minimal generator**) | agent read-only extension · Discovery library + D1 · GATE delta · immutable event ledger/projections · catalog mechanism · generic visit/cell runner · device descriptor gate · retry/visit state machine · production S2 consumer path over controlled transport and real S1 replay | G4 without a new live LLM startup; replay/fake endpoints are inputs, not the sole capability proof | **frozen** (no extensions) |
| **S3-A** (trigger: S2 G4 consumer/replay/restore green) | freeze and authorize the complete Visit-A/Visit-B suite; implement Visit A: L0 · complete L1 · compact common L2 Core Pack · warm/steady L4; absorb PROBE-2 v2 FC semantics | W8 vLLM Visit A | coverage map only |
| **S3-B** (trigger: vLLM Visit-A survivors known) | implement the already-authorized survivor suite: L3 · discriminating/deep L2 · cold/burst/long-context L4 · restart/recovery · L5 evidence completion; finish before vLLM Visit B | W8 vLLM Visit B, then TRT and SGLang Visit A/B | retirement evidence later in W9 |

Not in BL-052A: UI (new BL) · MK automation (vision) · model add/remove automation (= I2) · profile generation (BL-050/W6).

## 7. Boundary artifacts + open items

Defined in S1 concept: snapshot contract (incl. startup_profile_hash + profile_hash_authority) · canonicalization algorithm · run-state machine · evidence layout + atomic semantics · audit-event outbox. Still open (owner): S2/agent API contract capture · evidence purge rules (post-S2) · judge pinning + budget (operator, pre-S3-A) · Visit-A Core Pack/DE sizing + L1 gate-rule matrix (S3-A) · survivor-suite implementation budget (S3-B) · decision-artifact format (pre-W10).

## 8. Consolidation requirements (Framework v1.4, I9–I13)

Folded from the four closed pre-W5 rulings (`BL-052_PreW5_Rulings.md`); normative detail in framework §3b. Binding on the BL-052A-S2 concept:

- **Catalog mechanism (I9 / §3b.1):** versioned, immutable-after-use catalog of every qualification task + task-specific evaluator + result schema; the run-spec binds technically to catalog/task/evaluator/schema versions+digests; missing/unauthorized/divergent binding is REFUSED before runtime start. S2 builds the mechanism. S3-A freezes and authorizes the full two-visit suite and implements Visit A; S3-B may defer only implementation of already-authorized survivor tasks. No PRP exception remains for new execution.
- **E³-persistence slice (I10 / §3b.2):** SQLite `--db e3` as a fully reconstructable projection over the immutable Specification/Observation/Interpretation record layer — DB schema, indexer, mandatory file-reconciliation (records win on divergence), and the views that replace the empirical campaign tables. Record-layer backup executed + restore-tested before campaign start (backup contract). No new surrogate identity; reuse existing business identities.
- **Device descriptor + drift (I11 / §3b.3):** versioned `device_descriptor_id@version` + `descriptor_digest` schema, normalized permanently-retained `device-observation.json`, a pre-launch gate check (declared vs. observed ⇒ refuse; post-launch mismatch ⇒ run INVALID with `MANIFEST_MISMATCH` + `mismatch_axis=DEVICE_DESCRIPTOR`), and immutable drift/impact records (STALE/COMPATIBLE) surfaced as a DB view. Interim descriptor authority `OPERATOR_INTERIM`; BL-106 cutover without back-migration.
- **Agent-consumable structuring (§3b.4 Genesis / §5 Phase-1 duty):** all Specification/Observation records structured machine-readable and source- + version-bound, so the future Phase-5 update-agent can consume them (source facts → harvest excerpts, derived constraints → `parameter_provenance`, launch hypotheses → snapshots, validated profiles → W5 profiles).
- **No Start-Only Runs (I12 / §3b.5):** every live startup is an authorized qualification visit or a documented hypothesis-bound retry. Readiness triggers every task authorized for that visit. Separate startup/L0/parser/mechanism/profile probes are refused. The maximum-three budget counts model/runtime configuration hypotheses; harness/wrapper/capture/attach/descriptor/identity defects and `MANIFEST_MISMATCH`/`PROFILE_MISMATCH` block the cell without consuming an attempt.
- **Consumer Proximity (I13 / §3b.6):** each new or materially extended contract names its production consumer before the gate claiming that capability. Material means fields, states, refusal conditions, or hash inputs are added, removed, or semantically changed. Profile/Resolved Launch and the neutral D21 evaluator are consumed in W5-R4; Evidence Manifest/Effective View and Campaign Cell/Hypothesis/Attempt/Window Handoff are consumed by S2/S3 machinery before G4/campaign readiness. Producer, fixture, replay, or contract tests alone cannot close an operational gate.
- **G4 proof standard:** a W6-generated representative profile and launch artifact traverse validation, catalog binding, a production S2 consumer path over controlled transport, real S1-bundle replay/ingest, ledger projection, baseline export, and verified restore. Fake endpoints and replay support the proof but do not replace the production consumer path.
- **JIT preparation:** runtime-wide harvest occurs at column preparation; model-specific four-source harvest and known-issue sweep complete before the maintenance window. Qwen3.5 candidacy is decided at vLLM Column Open after harvest. Gemma-4 is a separately hashed **text-only** campaign profile; no multimodal conclusion is permitted.
- **L1 carry-forward:** PROBE-2 v2 becomes cataloged L1 logic: structured `tool_calls`, correct `finish_reason`, name/arguments, no pseudo-call in text, negative no-tool case, mandatory `carried_by`, and no automatic FAIL for `content=null` when the structured call is valid.
- **Carried Epoptis item:** `Epoptis/assessment/config.py:35` IP → ENV channel migration lands in S2 scope (framework W7 row).

SEALED semantics for this slice = Variante B (§4).
