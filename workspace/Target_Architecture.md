# Gepetto OS — Target Architecture

**Version:** v1.3
**Date:** 2026-05-01
**Status:** APPROVED (Triangle Review: Claude, ChatGPT, Gemini; Final authority: Mirko)
**Quality Gate:** Every development concept must be validated against this architecture.
**Location:** `D:\Lab\workspace\Target_Architecture.md`

---

## 1. System Overview

Gepetto OS is organized into **two tiers** with **seven domains**.

### The Architecture Formula

```
MK      — remembers decisions      (Governance)
Kalliope — remembers relationships  (Relational Intelligence)
Epoptis  — remembers what happened  (Observation)
CORDIS   — remembers what is true   (Epistemics)
E³       — remembers what worked    (Operative Improvement)
M²       — enforces what is allowed (Orchestration)
EC       — executes                 (The Hand)
```

---

## 2. Tier 1 — Nervous System (Intelligence Layers)

| # | Domain | Full Name | Core Question | Primary Responsibility |
|---|--------|-----------|---------------|------------------------|
| N1 | **CORDIS** | COherent Relational Dialectical Integrated System | "Is this knowledge true?" | Epistemic truth, evidence, knowledge lifecycle |
| N2 | **M²** | Mesítēs Membrane | "Who may do what right now?" | Flow orchestration + policy enforcement |
| N3 | **MK** | Ὁ Μελισσοκόμος — Melissokómos | "What should we do?" | Governance authority, ethics, immunity, stewardship |
| N4 | **E³** | Energo Eudaimonia Engine | "How do we do it best?" | Operative self-improvement, service evolution |
| N5 | **Epoptis** | Ὁ Ἐπόπτης — Epóptis — The Observer | "What is happening?" | Observation, telemetry, traceability |
| N6 | **Kalliope** | Καλλιόπη — Kalliopē | "How do we relate and speak across difference?" | Relational intelligence, social memory, diplomatic voice |

### §2a — M² Internal Structure

M² has **four internal capability subsystems**.

| Subsystem | Responsibility |
|-----------|---------------|
| **Identity & Trust** | Auth mechanics, TL tracking, session lifecycle |
| **Flow Control** | Request routing, approval queue orchestration |
| **Policy Enforcement** | Budget, model allowlist, redaction application (executes MK-defined rules) |
| **Boundary Gating** | Workspace boundary checks, Adaptive Membrane gate (CORDIS↔E³ only) |

**Critical rule:** Policy configs are **MK-owned assets**. M² reads at runtime. M² never writes policy.

**Adaptive Membrane:** Controls CORDIS↔E³ data transitions only. No cognitive orchestration.

**Load warning:** M² is at its upper complexity boundary. Future growth requires extraction of subsystems, not addition.

### §2b — MK Manifestation (The Pinocchio Evolution)

| Phase | MK Manifestation | Mirko's Role |
|-------|-----------------|--------------|
| **1 — Marionette** (current) | Human-managed static configs. Manual approvals via UI/CLI. | Operator |
| **2 — Learning Puppet** (future) | AI-assisted policy suggestions. Low-risk auto-approvals. | Supervisor |
| **3 — Pinocchio walks** (far future) | LLM-collective governance. Mutual counsel. | Fatherly advisor |

**For Phase 2.20:** MK = Mirko with static configs + explicit approvals. No AI judge.

**MK authorities:**
- Policy definition and ownership (all policy config files)
- Approval / revocation authority
- Ethics and immunity review
- Principle compliance, guardian function
- High-risk escalation decisions
- Trust Level ↔ CORDIS access mapping

**MK future capabilities (not yet specified):**
- Self-survival module (immune system + defense). Details in MK concept document.

### §2c — Kalliope (N6) — Relational Intelligence

**Core question:** "How do we relate and speak across difference?"

Kalliope is the **social memory and diplomatic voice** of Gepetto — not a diplomat in the political sense, but the keeper of relational coherence between actors.

| Belongs | Does NOT Belong |
|---------|-----------------|
| Relationship memory, interaction history | System governance (→ MK) |
| Actor profiles (internal and external) | Policy enforcement (→ M²) |
| Communication style mapping, style preferences | Truth evaluation (→ CORDIS) |
| Trust evolution as relational phenomenon | Telemetry / audit (→ Epoptis) |
| Conflict and cooperation patterns | Process optimization (→ E³) |
| Liaison intelligence, diplomatic tone | Runtime execution (→ EC) |
| Social continuity across encounters | |
| Relational context for UI interactions | |

**Multi-perspective actor model:** The same actor appears in multiple domains with different semantics:
- **CORDIS:** What is this actor? (epistemic capabilities, documented features)
- **MK:** What may this actor do? (trust level, rights, boundaries)
- **Kalliope:** How does this actor work? (interaction patterns, style, reliability, relational dynamics)
- **Epoptis:** What has this actor done? (observed events)

### §2d — E³ and EC Relationship

**E³** is the **operative improvement engine** — it analyzes, experiments in sandboxes, and proposes upgrades.

**EC** is the **executing hand** — it runs the services that do actual work.

E³ does not own EC. E³ works *on* EC — like a trainer works on an athlete:

| Role | Responsibility |
|------|---------------|
| **E³** | Analyzes EC services, runs sandbox experiments, proposes improvements, measures QMI |
| **MK** | Decides whether E³'s proposed changes go to production |
| **M²** | Sets runtime boundaries for EC services |
| **Epoptis** | Observes EC health and performance |
| **CORDIS** | Provides domain knowledge (e.g., crawling strategy for S7) |
| **Kalliope** | Provides relational context (e.g., UI interaction patterns) |

---

## 3. Tier 2 — EC (Ἔργον Χείρ — Ergon Cheir) — The Executive Hand

**EC is the operative execution layer.** All Tier-2 services live under EC as the executing body of Gepetto.

### Target Directory Structure

```
Gepetto/
├── CORDIS/          # N1 — Epistemics
├── M2/              # N2 — Orchestration & Enforcement
├── MK/              # N3 — Governance & Stewardship
├── E3/              # N4 — Operative Improvement
├── Epoptis/         # N5 — Observation
├── Kalliope/        # N6 — Relational Intelligence
├── EC/              # Tier 2 — The Executive Hand
│   ├── file-service/
│   ├── router/
│   ├── ui/
│   ├── workerbee/
│   ├── crawler/
│   └── caddy/
└── config/          # Shared infrastructure substrate
```

**Naming rule:** Main modules keep their proper name casing (CORDIS, M2, MK, E3, Epoptis, Kalliope, EC). All subdirectories below are lowercase. No intermediate grouping directories.

| # | Service | Primary Responsibility | Domain Affinity |
|---|---------|----------------------|-----------------|
| S1 | **File Service** | File I/O, output limits, pending write queue, path resolution | M²-near (policy-gated) |
| S2 | **LLM Router** | Model routing, model discovery, chat API, runtime management | E³-near (operatively adaptive) |
| S3 | **UI (Workbench)** | Frontend, governance panel, chat, runtime launch | Kalliope-near (relational UX) |
| S4 | **Proxy (Caddy)** | Reverse proxy, TLS, route mapping | Infrastructure (passive) |
| S5 | **Worker Bees** | Local RAG (intent → CORDIS → score → respond/escalate) | E³-near (operatively adaptive) |
| S6 | **Config Layer** | runtime.json, loader.py, ENV-first resolution | Infrastructure (substrate) |
| S7 | **Crawler Service** | Internet crawling, external data acquisition | CORDIS-near (content-driven) |

**"Domain Affinity"** indicates which Tier-1 domain has the strongest fachliche relationship with the service. It does NOT mean ownership.

### §3a — Device-Local Agents

Agents sind device-lokale Runtime-Executors innerhalb EC. Sie abstrahieren OS-native Operationen (Prozessstart, Containerverwaltung, Systemdienste) und werden von S2 per HTTP angesteuert.

**Rollenformel:**

| Component | Role | Inference Path? |
|-----------|------|----------------|
| M² | Unified Entry Point, Flow + Policy | ✅ Yes |
| S2 | Fachlicher Orchestrator, Runtime Lifecycle | ✅ Yes |
| Agent (per device) | Lokaler Runtime Executor, OS-Abstraktion | ❌ No |

**Kritisches Invariant:** Agents sind nicht im Inference-Pfad. Chat-Traffic fließt M² → S2 → Runtime. Agents werden nur für Lifecycle-Operationen (Start/Stop/Status) und Discovery aufgerufen. Ein ausgefallener Agent unterbricht keine laufende Inference.

**Agent-Taxonomie:**

| Agent | Device | OS | Runtimes |
|-------|--------|-----|----------|
| Agent2 | DGX Spark | Linux (ARM64) | Ollama, vLLM, TensorRT-LLM |
| Agent1 | ASUS ProArt P16 | Windows | TBD |

---

## 4. Service Interaction Model

**Default: Policy Decision Point (PDP / Pull)**

```
Client → Caddy → EC Service (S1/S2/S5)
                     │
                     ├── "May I do X?" ──▶ M² ──▶ Yes/No
                     │
                     └── Execute (if allowed)
```

**Exception: External LLM calls (Interceptor / Push)**

```
Client → Caddy → Router (S2) → M² (budget + redaction) → External LLM
```

External calls cost money and are irreversible. Pre-flight mandatory.

---

## 5. Data Architecture

### Six Semantic Stores + EC Operational State

| Store | Owner | Semantics | Lifecycle |
|-------|-------|-----------|-----------|
| **CORDIS DB** | N1 | External Knowledge (Wissens-Zustand) | TTL-decay, composting, renewal |
| **Epoptis DB** | N5 | IST-Zustand (What happened) | Append-only, immutable |
| **E³ DB** | N4 | PLAN-Zustand (What works) | Experimental, purgeable |
| **M² Transient State** | N2 | Operational runtime state | Volatile (sessions, nonces, queues, budget reservations) |
| **MK Synthesis Ledger** | N3 | Governance decisions and outcomes | Decision + rationale + inputs + outcome + revision history |
| **Kalliope Relational Memory** | N6 | Social context between actors | Actor profiles, interaction patterns, trust evolution, style |

**EC** has no central persistent store. Individual EC services maintain their own operational state as needed (e.g., Router runtime state, Crawler queue). This state is service-local, not architecturally managed.

### Synthesis Pattern (Three Intelligences Review)

```
CORDIS (What do we know?)  ──┐
Epoptis (What is happening?) ──┤──▶ M² assembles ──▶ MK decides ──▶ MK Synthesis Ledger
E³ (What has worked before?) ──┘
```

---

## 6. Five Governance Types

| Type | Owner (defines) | Enforcer (executes) | Scope |
|------|----------------|---------------------|-------|
| **Epistemic** | CORDIS | CORDIS (knowledge-local) | Evidence Gate, RKI, TTL, dialectics |
| **Operational** | E³ | E³ (self-scoped) | QMI, experiments, learning diffs |
| **System** | MK | M² (Policy-Entscheidungen); EC-Services dürfen MK-Daten über Repository/Read-Interfaces konsumieren | Trust, budgets, auth, routing, boundaries, sessions |
| **Publishing** | MK (approves) | CORDIS (prepares) + M² (gates) | Hive Graph, redaction, revocation |
| **Ethics / Immunity** | MK | MK + Epoptis (detects) | Value drift, corruption, principles |

---

## 7. Trust & Access Model

| Scale | Domain | Levels | Purpose |
|-------|--------|--------|---------|
| **System Trust Levels** | MK defines, M² tracks | TL1–TL5 | Per-client system permissions |
| **CORDIS Knowledge Access** | CORDIS-internal | External (session + approval) vs. Internal (immediate within bounds) | Knowledge access |

Mapping between scales = explicit MK policy. Details in CORDIS concept document.

---

## 8. Architectural Invariants ("Five Prohibitions")

| # | Prohibition | Rationale |
|---|-------------|-----------|
| 1 | **M² must not define policy** | M² enforces; MK defines. Policy configs are MK-owned. |
| 2 | **MK must not route traffic** | MK governs; M² handles flow. |
| 3 | **Epoptis must not intervene** | Observe, correlate, alert. Never block, approve, redirect. |
| 4 | **CORDIS must not govern the system** | Epistemic governance only. System governance = MK/M². |
| 5 | **E³ must not define truth** | E³ optimizes processes. CORDIS evaluates knowledge. |

---

## 9. Antithesis Model

| Type | Owner | Generates |
|------|-------|-----------|
| **Epistemic** | CORDIS | Content-level counter-arguments to knowledge claims |
| **Operative** | E³ | Process-level counter-proposals to workflows |

E³ never challenges knowledge truth. CORDIS never challenges process efficiency.

---

## 10. Responsibility Boundaries

### N1 — CORDIS

| Belongs | Does NOT Belong |
|---------|-----------------|
| Knowledge Nodes, Evidence Gate, RKI/ILE scoring | System auth/trust (→ M²) |
| TTL, decay, renewal, dialectics | Policy enforcement (→ M²) |
| Search API, Two-Graph Architecture | Audit storage (→ Epoptis) |
| Ingestion pipeline (receives from S7) | System governance (→ MK) |
| Publishing preparation, epistemic antithesis | Operative optimization (→ E³) |
| Cross-verification (interim) | Crawling execution (→ S7/EC) |
| CORDIS-internal access rules | Relational intelligence (→ Kalliope) |

### N2 — M²

| Belongs | Does NOT Belong |
|---------|-----------------|
| **Identity & Trust:** Auth, TL tracking, sessions | Policy definition (→ MK) |
| **Flow Control:** Routing, approval queues | Knowledge (→ CORDIS) |
| **Policy Enforcement:** Budget, allowlists, redaction | Metrics collection (→ Epoptis) |
| **Boundary Gating:** Workspace, Adaptive Membrane | Self-improvement (→ E³) |
| **Transient State:** Sessions, nonces, budget reservations | Writing policy configs (→ MK) |
| Assembles data for Three Intelligences Review | Relational context (→ Kalliope) |

### N3 — MK

| Belongs | Does NOT Belong |
|---------|-----------------|
| Policy ownership (all config files) | Policy enforcement (→ M²) |
| MK Synthesis Ledger (decisions + outcomes) | Request flow (→ M²) |
| Approval / revocation authority | Technical auth (→ M²) |
| Ethics / immunity review | Knowledge evaluation (→ CORDIS) |
| Principle compliance, guardian function | Telemetry (→ Epoptis) |
| High-risk escalation decisions | Operative optimization (→ E³) |
| TL ↔ CORDIS access mapping | Relationship memory (→ Kalliope) |
| Read-Interfaces für EC-Services (Repository-Klassen mit eng definiertem Lese-Surface; keine Policy-Decisions) | |
| Self-survival (future) | Service execution (→ EC) |

### N4 — E³

| Belongs | Does NOT Belong |
|---------|-----------------|
| QMI scoring, workflow optimization | Epistemic truth (→ CORDIS) |
| Sandbox experiments on EC services | Policy decisions (→ MK) |
| Learning diffs, operative antithesis | Auth/Trust (→ M²) |
| Service evolution proposals (→ MK approves) | Audit storage (→ Epoptis) |
| Fail-closed validation | Epistemic antithesis (→ CORDIS) |
| | Service ownership (→ EC is independent) |

### N5 — Epoptis

| Belongs | Does NOT Belong |
|---------|-----------------|
| Unified audit sink (single authoritative store) | Decision-making (→ MK, M²) |
| Metrics, telemetry probes | Policy enforcement (→ M²) |
| Correlation ID tracking, anomaly detection | Knowledge storage (→ CORDIS) |
| Alerts to MK (observe only) | Blocking, approving, redirecting |
| System health, I2C energy tracking | Relational context (→ Kalliope) |

### N6 — Kalliope

| Belongs | Does NOT Belong |
|---------|-----------------|
| Relationship memory, interaction history | System governance (→ MK) |
| Actor profiles, style preferences | Policy enforcement (→ M²) |
| Trust evolution (relational, not permission) | Truth evaluation (→ CORDIS) |
| Conflict/cooperation patterns | Telemetry (→ Epoptis) |
| Liaison intelligence, diplomatic tone | Process optimization (→ E³) |
| Social continuity across encounters | Service execution (→ EC) |

### EC — Ergon Cheir (Tier 2)

| Belongs | Does NOT Belong |
|---------|-----------------|
| All service execution (S1–S7) | Policy definition (→ MK) |
| Technical implementation of requests | Policy enforcement logic (→ M²) |
| Operational state per service (as needed) | Truth evaluation (→ CORDIS) |
| Reads from MK-DB via narrow Repository interfaces (no policy decisions) | Telemetry authority (→ Epoptis) |
| | Process optimization (→ E³) |
| | Relational interpretation (→ Kalliope) |

---

## 11. Dependency Rules

### Allowed

```
┌──────────────────────────────────────────────────────────┐
│                  NERVOUS SYSTEM (Tier 1)                 │
│                                                          │
│   MK ──owns policy──▶ M² (reads at runtime)             │
│   MK ──decides──▶ MK Synthesis Ledger                   │
│   M² ──policy decisions──▶ EC services (PDP)            │
│   M² ──intercepts──▶ External LLM calls                 │
│   M² ──adaptive membrane──▶ CORDIS ↔ E³                 │
│   M² ──assembles──▶ Three Intelligences → MK            │
│   CORDIS ──requests operative antithesis──▶ E³           │
│   E³ ──learning diffs──▶ CORDIS                         │
│   E³ ──sandbox experiments──▶ EC services                │
│   E³ ──upgrade proposals──▶ MK (for decision)           │
│   All (N1–N6) ──telemetry──▶ Epoptis                   │
│   Epoptis ──alerts (observe only)──▶ MK                 │
│   MK ──approval──▶ CORDIS (publishing)                  │
│   MK ──policy update──▶ M² (config write → reload)      │
│   Kalliope ──relational context──▶ EC/UI, E³, MK        │
│   CORDIS ──crawl requirements──▶ S7 (via EC)            │
│                                                          │
├──────────────────────────────────────────────────────────┤
│              EC — ERGON CHEIR (Tier 2)                   │
│                                                          │
│   UI ──via Proxy──▶ Router, File Service, M²            │
│   Router ──via M² interceptor──▶ External LLMs          │
│   Worker Bees ──▶ CORDIS (search), Ollama               │
│   Worker Bees ──config──▶ M² (API)                      │
│   Crawler ──delivers──▶ CORDIS (ingestion)              │
│   All EC services ──telemetry──▶ Epoptis                │
│   All EC services ──policy check──▶ M² (PDP)            │
│                                                          │
└──────────────────────────────────────────────────────────┘
```

### Forbidden

| Rule | Rationale |
|------|-----------|
| EC services MUST NOT make policy decisions | They MAY consume MK-data via narrow Repository/Read interfaces (e.g., `ClientGovernanceStore` for trust flags). Policy decisions still flow through M². **Write access** to MK-owned governance state remains restricted to MK-authorized tooling or explicitly approved governance endpoints (S1 ops endpoints). |
| CORDIS MUST NOT enforce system trust | System trust = M² |
| E³ MUST NOT modify CORDIS nodes directly | Learning diffs; CORDIS validates |
| E³ MUST NOT generate epistemic antitheses | Content = CORDIS |
| E³ MUST NOT deploy to EC without MK approval | MK decides production changes |
| Epoptis MUST NOT decide, block, or redirect | Observe only |
| Router MUST NOT bypass M² for external calls | Budget gate mandatory |
| File Service MUST NOT evaluate policy | Asks M²; M² answers |
| M² MUST NOT write policy configs | MK-owned |
| MK MUST NOT handle request flow | M² routes |
| EC MUST NOT self-govern | EC executes; Tier 1 governs |
| Kalliope MUST NOT enforce permissions | Relational ≠ governance |

---

## 12. Boundary Cases (Resolved)

| Question | Resolution |
|----------|-----------|
| Workspace boundaries | MK defines → M² evaluates → S1 validates technically |
| Unified audit | Epoptis = single audit sink |
| Redaction | MK defines → M² applies |
| Trust level changes | MK defines → M² tracks → E³ may propose → MK approves |
| WorkerBee config | M² API (not filesystem) |
| Session management | M² (Identity & Trust) |
| Knowledge access | External vs. internal; mapping via MK policy |
| Policy ownership | MK owns all policy configs; M² reads only |
| Adaptive Membrane | CORDIS↔E³ gate only |
| Gateway in target | Decomposed into M², MK, Epoptis |
| Push vs. Pull | PDP default; interceptor for external LLM only |
| MK: human or machine? | Phase 1 = Mirko. Evolves per §2b |
| Antithesis | Epistemic = CORDIS. Operative = E³ |
| Crawler | S7 standalone in EC. CORDIS consumes output. |
| Databases | Six stores by semantics + EC service-local state |
| M² transient state | Own volatile store. Not in Epoptis. |
| M² complexity | Upper boundary. Extract, don't add. |
| Self-survival | Future MK capability |
| Service ownership | EC is independent tier. E³ improves, MK governs. |
| Decision memory | MK Synthesis Ledger |
| Relationship memory | Kalliope Relational Memory |
| Same actor, multiple domains | Different semantics per domain. Not a conflict. |

---

## 13. Module-to-Domain Migration Map

| Current Module | Target | What Migrates |
|----------------|--------|---------------|
| **Access Service** (v1.4.3) | **S1** (EC) + **M²** | File I/O → S1. Sessions, policy, approvals → M². Policy defs → MK. |
| **Gateway** (v1.11.5) | **M²** + **MK** + **Epoptis** | Auth/trust/budget → M². Policy defs, redaction → MK. Audit → Epoptis. |
| **Router vNext** (v1.2.0) | **S2** (EC) | Stays. Add M² interceptor for external. |
| **WorkerBee** (v1.0.0) | **S5** (EC) | Config via M² API. |
| **CORDIS** (v2.1.0) | **N1** (rebuild) | Built from scratch. trust_log → Epoptis. |
| **CORDIS Crawler** | **S7** (EC) | Standalone service. |
| **UI** (v0.12.0) | **S3** (EC) | Governance panel → M². |
| **Caddy** | **S4** (EC) | No change. |
| **Config Layer** | **S6** (EC) | No change. |
| — (new) | **N6 Kalliope** | New module. |
| — (new) | **MK Synthesis Ledger** | New store under MK. |

### Migration Phases

| Phase | Scope |
|-------|-------|
| **A** | Define M² API contract |
| **B** | Build M² as API façade over existing Gateway/Access classes |
| **C** | Redirect consumers to M² |
| **D** | Decommission Gateway/Access policy/session code |
| **E** | Extract audit to Epoptis |

---

## 14. Correlation ID & Traceability

| Rule | Description |
|------|-------------|
| 1 | First component generates `correlation_id`. **Implemented (BL-063, 2026-07-12):** the initiating UI operation generates once — canonical lowercase 36-char UUIDv4; no downstream component mints, repairs, or replaces (hard-reject on missing/invalid, typed errors). |
| 2 | Every Epoptis event carries same ID |
| 3 | MK decisions include triggering `correlation_ids` |
| 4 | E³ execution inherits and extends IDs |
| 5 | Merged traces → `correlation_set` |
| 6 | Missing IDs → Epoptis synthesizes, flags `corr_source = "synthetic"` |
| 7 | **Scope discipline (BL-063):** `correlation_id` names exactly one technical execution request — never a conversation, turn, message, packet, agent-run, HTTP-request, or tool-call identity. Future provenance layers (conversation/turn/message/packet/agent-run/assembly, execution-tree parentage) arrive as additional roles with their own owners, named by their first consumer — never as overloads of `correlation_id`. Sub-request tool-call scope is `trace_ref`. |
| 8 | **Transport (BL-063):** on hops with a typed body contract the body field `correlation_id` is the sole authoritative request carrier; `X-Correlation-Id` appears only as response echo and as transport on body-less hops; a second inbound source must be exactly equal or the request is rejected. Per-HTTP-request markers use `X-Request-ID` (`http_<8hex>`), a distinct concept. |

---

## 15. Future Domains (Acknowledged, Not Specified)

| Domain | Notes |
|--------|-------|
| AI Roundtable | Phase 3+. May extend CORDIS epistemic governance. |
| Hive Liaison | Future. Kalliope may evolve to cover inter-hive relations. |
| Gepetto Cloud | Future. M²-gated. |
| Self-Survival | Future MK sub-capability. |

No placeholder modules. No pre-allocated slots.

---

## 16. Quality Gate Rule

Every development concept must validate against this architecture:

- Domain boundaries respected (§10)?
- Five Prohibitions not violated (§8)?
- Dependencies aligned (§11)?
- Correct governance type (§6)?
- New state? Which store owns it (§5)?

This architecture is the system's constitution.

---

## Document History

| Version | Date | Summary |
|---------|------|---------|
| v0.1–v0.5 | 2026-03-09 | Iterative development through Triangle Review (Claude, ChatGPT, Gemini). |
| v0.6 | 2026-03-10 | N6 Kalliope, MK Synthesis Ledger, EC/Ergon Cheir, E³↔EC relationship, six semantic stores. |
| v1.0 | 2026-03-10 | Final. Sign-off by all reviewers and Mirko. |
| v1.1 | 2026-04-07 | §3a Device-Local Agents: Rollenformel, Agent-Taxonomie, Inference-Pfad-Invariant. |
| v1.2 | 2026-05-01 | §6, §10 N3, §10 EC, §11 — Klarstellung: EC darf MK-Daten über eng definierte Repository/Read-Interfaces konsumieren, aber keine Policy-Entscheidung selbst definieren. Triggered by BL-051 Concept v0.6 Coding-Invariants-Check (Inv #4 PARTIAL → Resolution). |
| v1.3 | 2026-05-01 | §11 — Write-Access-Klarstellung: Schreibzugriff auf MK-owned governance state bleibt auf MK-authorized tooling oder explizit genehmigte governance endpoints (S1 ops endpoints) beschränkt. Triggered by BL-051 Concept v0.7 ChatGPT-Pass-3. |
