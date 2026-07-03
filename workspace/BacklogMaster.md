# Gepetto OS — Backlog Master

**Version:** v0.65.0  
**Date:** 2026-06-30  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)  
**Last assigned BL-ID:** BL-088  



---

## 0. Document Rules

- Single source of truth for all backlog items.
- Master.md Section 6 retains only: Current Phase, Branch, Last Completed, Blockers.
- Items leave this document only by: promotion to WP (→ Strategic Plan) or deletion.
- Done items are removed, not archived.
- Tables > Prose. If it's not scannable → fix it.
- Detail Cards (Section 3) carry an item's analysed substance. Add a card only when there is something worth recording (analysis, scope, dependencies); enrich it as the item matures. A bare table row with no card is fine for un-analysed items — do not create empty placeholder cards.
- All content in English.

### Intake Gate (before assigning a BL-ID)

Every new item MUST pass these checks before receiving a BL-number:

| # | Check | How |
|---|-------|-----|
| 1 | **Not a duplicate** | Search Section 2 titles + Section 3 cards for overlapping scope. If overlap found: merge into existing item, do not create new. |
| 2 | **Not already done** | Check Master.md Section 6 "Last Completed" and Phase3_Strategic_Plan.md history. If completed in a prior WP: reject. |
| 3 | **Not covered by active WP** | If a current WP already addresses this: add as note to that WP, not as backlog item. |
| 4 | **Actionable** | Item must describe a concrete change or investigation. Vague observations ("UI could be better") go to Icebox (Section 4), not the Backlog. |
| 5 | **Owner identified** | Is this a Gepetto team item, an external dependency (NVIDIA bugreport), or a Mirko-only task (Notion export)? Tag accordingly. |

**Merge rule:** If a new finding enriches an existing item (e.g., better root cause analysis for an existing BUG), update the existing Detail Card — do NOT create a second item.

**Retirement rule:** Items that have been IDEA for >60 days without any analysis move to Icebox. Items in Icebox for >90 days without promotion are deleted. **Exceptions — never auto-retire:**
- Items with Scope `ARCH` (Target Architecture commitments like Epoptis, CORDIS)
- Items with Type `BUG` and an external dependency (e.g., waiting for NVIDIA fix)
- Items explicitly tagged `PROTECTED` in their Detail Card

Protected items are reviewed manually during backlog triage, not auto-expired.

---

## 1. Taxonomy

| Dimension | Values | Purpose |
|-----------|--------|---------|
| **Module** | `EC` · `M2` · `MK` · `EPOPTIS` · `CORDIS` · `SPARK` · `INFRA` · `CROSS` | Where in Target Architecture |
| **Component** | `S0`–`S5` · `UI` · `Agent` · `—` | Granular location (within Module) |
| **Type** | `BUG` · `REF` · `FEAT` · `NEW` · `OPS` · `SPIKE` · `RESEARCH` | What kind of change |
| **Scope** | `LOCAL` · `CROSS` · `ARCH` | Blast radius |
| **Size** | `S` · `M` · `L` · `XL` | Effort (S < 1d, M ~days, L > 1w, XL = split first) |
| **Maturity** | `IDEA` · `INSUFFICIENT` · `READY` | Can it start tomorrow? |
| **Date** | ISO date | When identified or last verified |

### Type Definitions

| Code | Meaning | Detail Card requires |
|------|---------|---------------------|
| `BUG` | Fix broken behavior | Symptom, Precondition, Expected Behavior, Reproduction |
| `REF` | Restructure without behavior change | Current State, Target State, Affected Files |
| `FEAT` | New capability in existing component | Goal, Acceptance Criteria, Affected Components |
| `NEW` | New module or service | Vision, Scope Boundary, Dependencies |
| `OPS` | Infrastructure / DevOps / Housekeeping | Current State, Action, Verification |
| `SPIKE` | Time-boxed investigation (1–2 days, specific question) | Question, Success Criteria, Time-Box |
| `RESEARCH` | Open exploration, may produce multiple findings/options | Topic, Motivation, Expected Output Format |

### Scope Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `LOCAL` | Single component | Claude can execute autonomously |
| `CROSS` | Multiple components / modules | Needs coordination, possibly breakout session |
| `ARCH` | Affects invariants or Target Architecture | Requires Triangle Review |

### Maturity Definitions

| Code | Meaning | Implication |
|------|---------|-------------|
| `IDEA` | Raw idea, no analysis performed | Needs investigation before plannable |
| `INSUFFICIENT` | Partially analyzed, Detail Card incomplete or outdated | Needs targeted review before promotion to READY |
| `READY` | Fully analyzed, acceptance criteria clear, Detail Card complete | Can be promoted to WP immediately |

---

## 2. Backlog (clustered)

### Cluster A — Refactoring Sprint (small, fast, low-risk)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-073 | Shared RuntimeProfile cache/service (decouple ChatView from RuntimeLaunch panel) | EC | UI | REF | CROSS | M | INSUFFICIENT | 2026-06-08 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |

### Cluster D — Spark Housekeeping

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-039 | Automated LLM container update checks | SPARK | Agent | FEAT | LOCAL | M | IDEA | 2026-03-24 |

### Cluster E — Architecture Evolution (Triangle Review)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-001 | Epoptis: Observer subsystem (telemetry, audit, anomaly) | EPOPTIS | — | NEW | ARCH | XL | INSUFFICIENT | 2026-06-25 |
| BL-014 | CORDIS rebuild (dialectical knowledge base) | CORDIS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-029 | Domain restructuring: EC Router→M2, Spark Agent→EC? | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router streaming (reduced scope — discovery + direct connect absorbed by BL-046) | EC | S2 | RESEARCH | ARCH | L | IDEA | 2026-04-20 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-052 | Phase 4.1.1 Reactivation: Profile + Runtime Refresh | CROSS | — | OPS | CROSS | L | IDEA | 2026-04-29 |
| BL-078 | Governed multi-prompt set + per-channel resolution/delivery (MK/M2 → S2/S5) | MK+M2 | — | NEW | CROSS | L | IDEA | 2026-06-25 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |
| BL-077 | Worker context resilience — pre-call token guard + history compaction (F1/F2) | EC | S5 | BUG | LOCAL | M | INSUFFICIENT | 2026-06-25 |
| BL-079 | Owner-Semantic Data-Consistency Validation (cross_db_fk, required-singletons, data_drift, owner-invariants) | EC+MK | — | FEAT | CROSS | L | IDEA | 2026-06-28 |
| BL-081 | Dependency lock-workflow maturity (pip-tools / uv evaluation) | INFRA | — | RESEARCH | CROSS | S | IDEA | 2026-06-29 |
| BL-084 | Governed two-path file operations (move/rename) | EC | S1 | FEAT | CROSS | M | IDEA | 2026-07-01 |
| BL-085 | Gepetto Bootstrapper (robust engine-independent start) | INFRA | — | FEAT | LOCAL | M | IDEA | 2026-07-03 |
| BL-086 | Governance value-set enumization (approval_mode / approval_outcome / requested_path_kind) | EC | S1 | FEAT | CROSS | S | IDEA | 2026-07-03 |
| BL-087 | ChatGPT Desktop integration via MCP/HTTP tunnel (adapter/tool split + capability store) | EC | S1 | NEW | CROSS | L | IDEA | 2026-07-03 |
| BL-088 | Governance seed reduction to internal_0 singleton (+ test-fabric on-demand client creation) | MK | — | REF | CROSS | M | IDEA | 2026-07-03 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-028 | Research: alternative tool access for local LLMs (beyond HTTP) | EC | S1 | RESEARCH | CROSS | M | IDEA | 2026-03-24 |

### Cluster H — Documentation

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|

### Cluster I — Catch-Up from BL-051 (deferred-trigger-on-BL-051-closure)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-062 | Identity, Trust & Client Topology (+ Schema-Hygiene) | EC + MK | S1+MK | ARCH | CROSS | L | IDEA | 2026-05-28 |
| BL-063 | Correlation ID Discipline (Owner: Format + Feld + Propagation) | EC + M2 | ALL | ARCH | CROSS | M | IDEA | 2026-06-19 |

---

## 3. Detail Cards

### BL-001 — Epoptis: Observer subsystem (telemetry, audit, anomaly)

**Type:** `NEW` | **Module:** `EPOPTIS` | **Scope:** `ARCH` | **Size:** `XL` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-06-25

- **Vision:** The Epoptis Observer is the system's dynamic observation layer — telemetry, audit-event collection, anomaly surfacing across all domains. The full subsystem is XL and stays under-defined on purpose; grown one evidenced slice at a time, not designed top-down. Static self-inventory and the unified Epoptis event contract remain pending (cf. `Legacy_Patterns.md` → Deferred Epoptis Seed; Coding-Invariant #3 `NEEDS-EPOPTIS-CONTRACT`).

**Slice 1 — Communication Observability (measure + UI), seeded from BL-026:**
- **Goal:** Make system communication *measurable and transparent*, read-only. The operator sees in the UI which texts/tokens reach which model on which channel, per worker run/turn. No editing — free prompt adjustment is explicitly out (own deferred BL, see BL-026 Scope-Revision).
- **Why here, not BL-026:** observation data has exactly one semantic owner — Epoptis (Coding-Invariant #2). Putting comms metrics under EC would be cross-domain shadow state.
- **Domain split:**
  - **EC emits** (instrumentation on the BL-026-consolidated surfaces): structured observability events — per turn, which named segments/sources were sent, token cost per segment, the tool-result signals actually projected to the model. Marked `NEEDS-EPOPTIS-CONTRACT` until the Epoptis event spec settles (Invariant #3, forward-looking).
  - **Epoptis owns + stores** the observation records (owner of the persistent state).
  - **UI displays read-only** (UI as Read-Only Consumer, Governance_Process).
- **σ-Pivot:** no emission without a consumer in the same slice → EC-emit + minimal Epoptis store + UI panel ship together. That coupling *is* Slice 1; it does not attempt the full XL Observer.
- **v1 observables (Triangle trims):** named comms segments per source per turn; token cost per segment (also unblocks BL-077's tool-schema token count); projected tool-result signals per turn; first transparency case — what reached the user vs. what the backend produced (the BL-064/BL-026 degraded `errors[].message` gap).
- **Dependency:** **BL-026 Slice A (consolidation)** — instrumentation needs single-source, named segments first. Sequence: BL-026 (A+B) → BL-001 Slice 1. Same Sammel-Branch vs. separate = branch hygiene, decided later, not an architecture question.
- **Triangle-Pflicht:** JA (ARCH; cross-domain EC↔Epoptis boundary; first Epoptis event contract). Concept decides: event shape / `NEEDS-EPOPTIS-CONTRACT` resolution, Epoptis store form, UI panel scope.
- **Boundary (Slice 1 NOT in scope):** anomaly detection, health probes, distributed-tracing backend (Jaeger/Tempo — cf. BL-063), log aggregation, the static self-inventory layer. These stay the un-sliced XL remainder.

- **Why INSUFFICIENT:** the XL subsystem as a whole has no concept; only Slice 1 is scope-able, and it reaches READY after BL-026 Slice A closes (its data source). Other slices stay IDEA-level until evidenced.

---

### BL-028 — Research: alternative tool access for local LLMs

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Topic:** Alternatives to HTTP adapter: direct function calling, gRPC, WebSocket, shared-memory, Unix sockets, API endpoints.
- **Expected Output:** Comparison document with recommendation.

---

### BL-029 — Domain restructuring: EC Router→M2, Spark Agent→EC?

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Topic:** Router placement in M2 domain? Spark Agent under EC? Target Architecture validation needed.

---


### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-23 | `PROTECTED`

- **Vision:** Multi-Client-Architektur produktiv machen — zweites Device (ProArt P16) deploybar, Operator-Workflow "neuer Client = DB-Eintrag + Agent-Deployment + Profile in DB" funktioniert ohne Code-Änderungen am Backend. Erste Device parallel zur zweiten läuft als Single-Active-pro-Client. ProArt ist Test-Case und produktiver Konsument.
- **Genesis:** BL-036 stand seit Phase 3.4 als vage "second device, laptop workflow"-Vision im Backlog. **Während BL-051 AP-10.5c (UI Per-Client-Restructure)** wurde 2026-05-06 sichtbar, dass das Backend heute strukturell single-client ist (RuntimeManager-Singleton, `/heavy/*`-Endpoints ohne `slot_id`-Argument, Agent-URL hardcoded aus Config statt DB). AP-10.5c hat den Frontend-Code Multi-Client-strukturiert vorbereitet (Akkordeon-pro-Client, n=1 funktional), aber die Backend-Architektur muss in einem eigenen, Triangle-reviewten BL umgesetzt werden. BL-036 wird damit von vager Vision zur konkreten Backend-Konsolidierung mit ProArt als Erst-Konsumenten.
- **Operator-Workflow nach BL-036-Closure:**
  1. Operator legt neuen Client in `governance.db.clients` an (CLI oder UI)
  2. Operator deployed Agent auf der Device (manuell oder über Deployment-Skript)
  3. Profile für neuen Client in `registry.db.runtime_instances` (manuell oder via BL-050 Profile-Generator)
  4. UI-Akkordeon erscheint automatisch für neuen Client — **kein Code-Eingriff**
- **Anticipated scope (placeholder, not authoritative — to be Triangle-reviewed):**
  - **DB-Schema-Erweiterung `governance.db.clients`:** Agent-Adressierbarkeit. Vorläufige Vorschläge (Triangle-Frage):
    - **Variante α:** `agent_url TEXT` (eine Spalte mit voller URL)
    - **Variante β:** `agent_host TEXT` + `agent_port INTEGER` (zwei Spalten, expliziter)
    - **Variante γ:** Eigene Tabelle `agents` mit `client_id`, `host`, `port`, `health_url` (falls Konfiguration komplexer wird)
  - **`RuntimeManager` Singleton → Per-Client-Map:** S2-Service-Bootstrap erzeugt einen `RuntimeManager` pro `is_bound`-Slot. Heute eine Instanz, nach BL-036 Map `slot_id → RuntimeManager`.
  - **Heavy-Endpoints werden `slot_id`-aware:** `POST /api/heavy/{slot_id}/load`, `POST /api/heavy/{slot_id}/stop`, `GET /api/heavy/{slot_id}/status` (oder ähnliche Schema-Variante — Triangle-Frage). Heutige `/api/heavy/*`-Endpoints werden retired oder als shorthand auf den ersten Slot weitergeleitet.
  - **`/api/clients/{slot_id}/status` (existiert bereits, AP-7 7-γ) wird primäre Polling-Quelle:** Frontend pollt diese statt heutiger globaler `/heavy/status`. DTO `ClientRuntimeStatusDTO` muss um Health-Check-Felder und `last_error` erweitert werden, die heute nur in `RuntimeStatusUiDTO` leben.
  - **DB-First-Status-Read:** `runtime_instances.runtime_status` wird kanonische Source-of-Truth für Lifecycle-Status. RuntimeManager-Memory-State wird Read-Through-Cache, nicht Source. Eliminiert die heute bestehende doppelte Wahrheit zwischen Memory und DB (BL-046 §Phase 4.1.1 Reactivation-Tech-Debt).
  - **Frontend-Polling-Migration:** RuntimeLaunch-Panel iteriert über bound visible Clients, pollt pro Client `/api/clients/{slot_id}/status`. Akkordeon-pro-Client-Struktur aus AP-10.5c bleibt unverändert — nur die Datenquelle wechselt.
  - **Agent-Deployment-Workflow:** Dokumentation oder Skript für "neuer Client = neuer Agent". Triangle-Frage: Skript-only, CLI-Subcommand, oder UI-Trigger?
  - **ProArt-Hardware-Integration:** ARM64 / GB10 / 128GB UMA. Agent-Build für ARM64 (heute Spark-Agent ist x86_64). Profile-Templates für ProArt-Hardware-Klasse.
  - **Single-Active-pro-Client:** UI-Regel bleibt (aus AP-10.5c P1). Backend-Erzwingung pro `RuntimeManager`-Instanz, nicht global.
- **Why IDEA:**
  - Architektur-Entscheidungen (DB-Schema-Variante α/β/γ, Endpoint-Schema, DB-First-Read-Strategie) sind Triangle-Review-pflichtig vor Code-Phase
  - Konkreter Sub-AP-Schnitt entsteht aus Triangle-Review-Ergebnissen
  - ProArt-Hardware-Spezifika sind heute nicht eindeutig dokumentiert (ARM64-Agent-Build, Profile-Template-Format für GB10)
- **Dependencies:**
  - **BL-085 (Gepetto Bootstrapper) fully merged — HARD (2026-07-03):** BL-036's multi-device start (Stufe 3: device identity, per-device service sets, health-check on start, clean shutdown) builds ON TOP of BL-085's engine-independent single-device bootstrapper (Stufe 2). BL-085 is executed as the **precursor** so the robust-start problem is solved once, single-device, before multi-device layers on it — this deliberately removes the start-robustness complexity from BL-036's scope. A multi-device start that isn't even engine-robust single-device would be building on sand. Do NOT re-solve start robustness inside BL-036; consume BL-085's bootstrapper and extend it with device-awareness.
  - **BL-051 fully merged** (Pflicht): AP-10.5c Frontend muss Multi-Client-strukturiert ready sein, AP-11/AP-12 Cleanup muss durch sein. Ohne BL-051-Closure wird Backend-Refactor in BL-036 von altem Code-Ballast belastet.
  - **BL-062 liefert den Identitäts-/Topologie-Vertrag (Dependency-Inversion 2026-07-01):** BL-036 erbt die in BL-062 (Sub-Goal I/II) entschiedenen Multi-Device-Premissen (Identitäts-Granularität, Maschinen-Bindung, Provisioning-Pfad) statt sie selbst zu designen. Damit schrumpft BL-036 vom ARCH-Problem auf einen Deployment/Runtime-Refactor; BL-036s Zweit-Device-Smoke validiert dann den BL-062-Vertrag. Nicht Pflicht-Vorbedingung, aber BL-062-first ist die saubere Reihenfolge.
  - **BL-058 NICHT Pflicht aber synergetisch:** F3-MCP-Adapter-S1-Routing-Erzwingung wird in BL-058 adressiert. Wenn BL-058 vor BL-036 läuft, ist die Sicherheits-Architektur sauber. Wenn BL-036 zuerst, muss F3 separat verifiziert werden.
  - **BL-050 nicht Pflicht aber synergetisch:** Profile-Generator macht den "Profile für neuen Client"-Schritt komfortabel. Ohne BL-050 muss Operator Profile manuell in DB anlegen.
- **Estimated Aufwand:** XL. Mehrere AP-Pakete:
  - DB-Schema-Erweiterung + Migration
  - RuntimeManager-Refactor + Bootstrap-Änderung
  - Heavy-Endpoint-Schema-Änderung
  - DTO-Erweiterung (`ClientRuntimeStatusDTO`)
  - Frontend-Polling-Migration
  - ProArt-Hardware-Integration (ARM64-Agent, Profile-Templates)
  - Pytest-Erweiterungen (Multi-Client-Szenarien)
  - Live-Smoke mit ProArt als Test-Case
- **Triangle-Review-Pflicht:** **JA, vor Concept-Schreibung.** ChatGPT + Gemini + DeepSeek. Architekturfragen die Triangle entscheiden soll: DB-Schema-Variante, Endpoint-URL-Schema, RuntimeManager-Map vs. anderes Modell, DB-First-Read-Mechanik, Agent-Deployment-Trigger.
- **Not in scope:**
  - Multi-Device-Profile-Routing innerhalb desselben Models (wenn ein Modell auf mehreren Devices laufen könnte) — spätere Phase
  - Worker-Routing zwischen Devices — BL-051 hatte das für S5 vorbereitet, produktive Aktivierung ist eigene Phase
  - Agent-Auto-Discovery / mDNS / Service-Discovery — explizite DB-Eintrag-Variante ist die einfachere
  - Multi-Operator (mehrere Operator-UIs gleichzeitig) — separate Sicherheits-Frage
- **Carry-over from earlier vision:** Original vision (Phase 3.4 Era) bezog sich auf BL-002 und WP-3.4.1 als Vorbedingungen. Beide sind heute durch BL-046 Slice 1+2 und BL-051 abgedeckt; BL-036 erbt damit den vollen post-BL-051-Kontext.
- **Input from BL-05Y v1.5 AP-0 (2026-05-23): Workspace-Root-Change Race-Window.** BL-05Y verlegt den `access_service.py` Reject-Sweep (`handle_workspace_root_change`) auf `OperationResult`-Konsum und behandelt heute `outcome == "not_pending"` nur als `logger.debug` — keine Eskalation. Begründung: im IST-Setup (per-client Workspace-Root + sequenzielles Client-Verhalten + Solo-Operator) ist die Race effektiv unerreichbar. **BL-036 ändert genau diese drei Constraints** (Multi-Device, möglicherweise Multi-Operator, parallele Aktivität pro Client-Slot). Bei BL-036 Concept-Phase prüfen: Soll der Reject-Sweep `not_pending` während Workspace-Root-Change als Integritäts-Verletzung eskalieren (harter Fail vs. Operator-Warnung vs. Rollback des Root-Change)? Triangle-Frage, betrifft `Gepetto/EC/file_service/access_service.py` Reject-Sweep-Loop. Quelle: BL-05Y Concept v1.5 §6.2.

---

### BL-037 — Security audit for Gepetto OS

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Question:** Security vulnerabilities? Network exposure, auth gaps, injection vectors. 1-2 day spike.
- **Status:** Deferred — waiting on full functioning workbench / external-ready state. Not actionable until Gepetto is feature-complete for external access scenarios.

---

### BL-039 — Automated LLM container update checks

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Auto-detect new container versions for vLLM/TRT/SGLang on Spark. Alert or auto-download.
- **Why IDEA:** No analysis on NGC API / Docker Hub tag polling.

---

### BL-041 — EC/Router streaming (reduced scope)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-04-20 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket) for long-running LLM responses.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX for reasoning-heavy models.
- **Scope reduction (2026-04-20):** The original scope covered three topics — streaming, direct UI-to-EC connect, and service discovery. The latter two are now **absorbed by BL-046** (Public-Safe-Discovery via direct EC endpoints with curated DTOs). BL-041 retains only the streaming aspect, which is a transport-layer question independent of BL-046's data architecture work.
- **Dependencies:** Related to BL-036.

---

### BL-050 — Profile Generator Infrastructure (DB → Script + Spec-YAML)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Strategic coupling (decided 2026-04-29):** BL-050 and BL-052 (Phase 4.1.1 Reactivation) are **executed as a coupled pair** at sequence position #6. The Generator is built and immediately deployed as the productive tool for the Profile + Runtime Refresh use case. This avoids two failure modes: (a) building the Generator on hypotheses without a real use case, then waiting weeks for first productive use, and (b) running 4.1.1 with three manual layers (per Slice-2-Übergangsklausel) and then having no productive trigger left to test the Generator on. The coupling makes the Generator's Round-trip-Verifikation a real Live-Smoke and gives 4.1.1 the tooling it would otherwise force into manual mode. BL-052 acts as fallback if the Generator design proves blocked: 4.1.1 can always retreat to the manual three-layer mode under the Slice-2-Übergangsklausel.
- **Trigger:** Originally Charter §11 Slice 3, deferred during BL-046 Slice 2 planning (2026-04-26) to reduce Slice-2 complexity. Additional trigger: when profile count > ~50 OR Multi-Device (ProArt productive) OR drift incidents between Script/Spec and DB-Row become recurring. **Scope expanded 2026-04-27** to include Spec-YAML generation — see Charter v0.7.6 KR-14 transitional clause.
- **Vision:** Strategy-Pattern-Generator per Runtime (vLLM, TensorRT, SGLang). Reads a `runtime_instances` row from `EC/registry.db`, produces **two outputs in a single pass**: (1) a runnable shell script on the target device, (2) a Spark-Agent spec-YAML for the resolver. Idempotent. Hand-edit detection (warns or overwrites — TBD).
- **Why two outputs in one generator:** Both are derived artifacts from the same DB row, both consume the same runtime-specific configuration (`cli_flags`, `quirks`, KV-cache fields, context bounds). Splitting into two generators would duplicate the runtime-strategy dispatch and the DB-read path. Single Profile-Generator with two output emitters per runtime keeps the responsibility unified.
- **Charter Reference:** KR-14 ("unidirectional data flow: Tooling → DB → Generator → Script + Spec-YAML"). Charter §3.2: "The shell script on the device and the Spark-Agent spec YAML are derived artifacts in the target state, generated from the DB row by BL-050's Profile-Generator."
- **Slice-2-Übergangs-Klausel (refined v0.7.6):** Until BL-050 is executed, three layers coexist: (1) Spec YAML on Spark, **manually maintained**; (2) Shell script on device, **manually maintained**; (3) Registry DB row, single source of truth for reads. Value-level overrides (KV-cache, max-context, dtype) flow via UI → Spark-Agent Resolver → script argv — no script edit needed, no spec-YAML edit needed. Structural changes (new overridable, new constraint, new argv slot, new default) require operator to edit script + spec-YAML + DB row in parallel during the transitional period. BL-050 eliminates this remaining risk. **Coupling note:** BL-052 (Phase 4.1.1) explicitly tests both modes — Generator-driven path becomes primary, Slice-2-Übergangsklausel manual path remains as documented fallback.
- **Scope:**
  - Strategy-Handler per Runtime: `VllmGenerator`, `TrtGenerator`, `SGLangGenerator`. Each consumes the runtime-specific `cli_flags` JSON (validated via Pydantic schemas from BL-046 Slice 2 — already in `tooling.py`) and produces **both** the canonical `*.sh` script template **and** the canonical `*.yaml` spec template.
  - Generator-Library: `Gepetto/EC/registry/generator/` with `base.py` (abstract Strategy with two emit methods: `emit_script()` and `emit_spec()`), `vllm.py`, `trt.py`, `sglang.py`.
  - Resurrection of `spec_generator.py` logic: helper functions + result-dataclasses preserved during Phase 2.3 are reused in the spec emitter. The Phase-2.3 `NotImplementedError` stubs in `generate_spec`, `generate_specs`, `verify_specs` get reactivated, possibly via the new generator package.
  - **Concept-Frage offen:** `overridables`, `exec_template.argv`, `expansion`, `metadata` from the old `agent_spec` JSON — wo leben die in der Spaltenwelt? Drei Optionen (siehe BL-046 Slice 2 Compact Concept v0.3 Phase 3.7 historical note before deletion): (a) neue Spalte `extras_json` als Catch-all, (b) aus `cli_flags`/`quirks` strukturell ableiten + neue Spalte für `argv`, (c) drei separate neue Spalten. Triangle-Review-pflichtig.
  - **`fc_parser` Konsument-Pfad (absorbed from BL-05Z 2026-05-11):** DB-Spalte `runtime_instances.fc_parser` existiert seit BL-046 Slice 2, ist heute 22/22 NULL, hat keinen produktiven Reader. Produktive Quellen heute: `Spark/profiles/*_start.sh` hardcoded `--tool-call-parser <wert>` (Spark) und `Gepetto/EC/workerbee/profiles/execution_profiles.yaml` `parser:`-Feld (S5-Worker-Preflight, Windows). Spark-Agent liest die YAML nicht. Concept-Pass entscheidet: (a) DB-Spalte als Single-Source-of-Truth backfillen aus heutigen Werten und Generator emittiert `--tool-call-parser ${FC_PARSER}` in Skript; (b) Spalte droppen, Parser bleibt in `cli_flags`-JSON; (c) anderes Datenmodell. Symmetrische Frage für andere YAML-Felder (`parser`, `vllm_flags`, `kv_cache_dtype`, `quirks`) — Konsistenz mit dem gewählten Pfad pflicht.
  - CLI integration: `python -m Gepetto.EC.registry.cli generate-profile <runtime_profile_id> [--output-script <path>] [--output-spec <path>] [--verify]`. Default deploys both into the corresponding `Spark/profiles/` and `Spark/agent/specs/` directories.
  - Deployment mechanism: Decision Push (Windows-Host → Device via SSH/SCP) vs. Pull (Device polls/pulls from shared mount). Multi-Device-relevant.
  - Hand-edit detection: Hash-Compare. Operator-Warnung bei Drift. Optional: Force-Overwrite.
  - Round-trip-Test: existing manually-curated scripts + spec-YAMLs ↔ generator output. Initial 22 Profile als Verify-Set für beide Outputs.
  - **Coupled-execution scope:** Concept + Implementation produce the Generator; BL-052 then uses it to refresh profiles + runtimes end-to-end. Generator pain points discovered during BL-052 are fixed in-line where small, otherwise documented as Catch-Up items.
  - **Endpoint SoT normalization (andock, BL-062 AP-3.5d origin — operator-driven):** today the Spark endpoint is redundant across three places: `config/runtime.json` (`spark.endpoint`, scrubbed to a `127.0.0.1` placeholder by AP-3.5d + `runtime.local.json`/ENV override), and `runtime_instances` itself, whose network columns are *internally* redundant — `endpoint TEXT` (full glued string e.g. `http://192.168.50.151:8001`), `health_url TEXT` (near-duplicate string), and `port INTEGER` (separate but redundant to the string). Target (operator intent, 2026-07): make `runtime_instances` the single endpoint SoT, normalized as **host + port fields** (not a glued string), so a client/device with multiple services (vLLM:8001, Ollama:11434, TRT:8002) is multiple rows sharing a host, and every consumer builds `http://{host}:{port}` from the two fields. The Generator (this BL) is the natural place: it already reads `runtime_instances` rows and emits derived artifacts, so endpoint construction from host+port is one more emit path; `runtime.json` then stops carrying endpoints. **Boundary (do NOT collapse):** the Governance `client_bindings` IP stays **port-free** (auth gate keys on source IP only, never port); the Registry holds host+port for routing and links to the client via the existing `runtime_instances.client_id` FK (added in migration 003). One linked truth (Governance = identity IP, Registry = service host+port), not a duplicated value — resolves the redundancy the operator flagged without merging auth and routing semantics.
- **Affected Components:** `EC/registry/` (generator package + tests), `Spark/profiles/` (script deployment target), `Spark/agent/specs/` (spec-YAML deployment target), `ProArt/profiles/` (when multi-device active), `master.md` §3 (Golden Path: regenerate profile script + spec).
- **Why IDEA:**
  - Generator-Templates noch nicht designt (per Runtime ein Jinja2-Template? Inline Python-String-Format? Zwei Templates pro Runtime?)
  - Datenmodell-Frage für `overridables`/`exec_template`/`expansion`/`metadata` offen (siehe oben).
  - Deployment-Mechanismus offen: Push vs. Pull. Multi-Device-Implikationen unklar.
  - Hand-edit-Strategie offen: Hard-Overwrite (Charter-konform, aber Operator-feindlich) vs. Warn-and-skip vs. Three-way-Merge.
  - Round-trip-Verifikation nötig: kann der Generator die heute manuell gepflegten Scripts + Spec-YAMLs byte-genau reproduzieren? Wenn nein, sind die Artefakte oder die DB-Rows die richtige Quelle?
- **Dependencies:**
  - BL-046 Slice 2 fully merged (`v1.53.0`) ✅. Specifically: `cli_flags` JSON-Field + Pydantic-Schemas pro Runtime + `created_via` Provenance + helper functions in `spec_generator.py` (preserved during Phase 2.3 stub).
  - BL-051 fully merged (consumer migration done — Generator can assume UI consumes via DTOs, not raw fields).
  - BL-052 executed in coupled mode (Generator's productive use case).
- **Estimated Aufwand:** L. Vergleichbar zu Slice 1 oder Slice 2 (~2-3 Wochen wenn produktiv). Scope-Erweiterung von 2026-04-27 (Spec-YAML zusätzlich zu Script) addiert moderaten Aufwand — die Strategy-Skeletons existieren ohnehin pro Runtime, Spec-Emitter ist eine zusätzliche Methode pro Strategy.
- **Not in Scope:**
  - UI-Edit-Workflow für Profile (eigenes FEAT)
  - Auto-Profile-Discovery aus laufenden Containern (Reverse-Engineering)
  - Multi-Tenant-Generator (mehrere `EC/registry.db` parallel)

---

### BL-052 — Phase 4.1.1 Reactivation: Profile + Runtime Refresh

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **Stub note (2026-04-29):** This is a stub entry. The detailed scope is intentionally deferred to the moment when BL-052 becomes current (after BL-051 close-out). The stub records the strategic intent, the coupling with BL-050, and the historical link to the unfinished Phase 4.1.1 work, so that none of this context is reconstructed from memory at execution time.
- **Vision:** End-to-end refresh of LLM models, runtime profiles, and container images on the Spark deployment, using the BL-050 Profile-Generator as the productive tool. First real exercise of the BL-046 DB-truth + BL-051 UI-consumer-DTO + BL-050 Generator chain in a single use case.
- **Genesis:** Phase 4.1.1 ("LLM Assessment Center, erster Epoptis-Bewohner") was the originally-scheduled next phase before BL-032 broke out and pulled focus into the data architecture rebuild (BL-046). The Phase 4.1.1 documents (`WP_4.1.1_Assessment_Center.md`, `WP_4.1_Second_Node.md`) remain in the active workspace and are the starting reference for the reactivation scope.
- **Coupling with BL-050:** Per the strategic sequence decision of 2026-04-29, BL-050 (Profile Generator) and BL-052 (4.1.1 Reactivation) are executed as a coupled pair at sequence position #6. BL-050 builds the Generator; BL-052 deploys it productively for the first time. Without this coupling, either BL-050 ends up built on hypothesis (no productive use case for weeks) or BL-052 ends up executed manually (defeating the purpose of having a Generator). The coupling is the synthesis. See BL-050 Detail Card → "Strategic coupling".
- **Anticipated scope (placeholder, not authoritative):**
  - Update model handles to current NVFP4 conventions (resolves residual FP4→NVFP4 references that BL-047 explicitly did NOT clean up).
  - Refresh container images per Section 4 of master.md (vLLM, TRT, SGLang) to current pinned versions.
  - Re-import affected `runtime_instances` rows via Generator round-trip.
  - Verify all currently-deployed profiles produce green smoke.
  - Discover and document any DB-structure weaknesses that only surface under real refresh load (this is the operator-stated value-driver for the reactivation: stress-test of the BL-046 backend in actual use).
  - Catch-up on any FP4→NVFP4 stale references in tests/docstrings exposed by the refresh.
  - **Hardcoded Spark IP in `Epoptis/assessment/config.py:35`** (`"host": "192.168.50.151"`) — a real machine-IP hardcode surfaced by BL-062 AP-3.5d (which scrubbed the runtime-config sites but left this one, owned here). Already flagged in `WP_4.1.1_Assessment_Center.md:27` for a full rewrite ("Komplett neu: Device-Config-Profil"). Resolve as part of the reactivation rewrite, not a mechanical scrub — the Assessment Center config gets rebuilt, so the IP should move to the same runtime.local.json/ENV channel AP-3.5d established, not just get placeholdered.
- **Why IDEA:**
  - Detailed scope deliberately deferred until execution time (per stub-style policy agreed 2026-04-29).
  - Generator behavior (BL-050) not yet known — actual scope will adapt to what the Generator produces or fails to produce.
  - Phase 4.1.1 documents may need updating to reflect the BL-046 + BL-051 architecture changes; that update is part of BL-052 execution, not pre-work.
- **Dependencies:**
  - BL-051 fully merged (UI consumer migration done).
  - BL-050 implementation ready to deploy (Generator is the productive tool for this BL).
  - All four catch-up sources merged and stable (BL-047, BL-048, BL-049, any organic Catch-Up BL).
- **Estimated Aufwand:** L. Comparable to a Slice-level effort. Mostly OPS work (run the Generator, refresh profiles, re-deploy, verify), but with discovery overhead that is hard to estimate up front — this is the first end-to-end productive use of the new architecture.
- **Not in scope:**
  - Multi-Device productive (ProArt rollout — separate item).
  - Adding new LLM models beyond the current refresh set.
  - Container update automation (BL-039).
- **Input from BL-053 Phase III (2026-05-13):**
  - **Epoptis AC (PIII-17):** drei Beschreibungs-Schichten unharmonisiert (Phase-4.1.1-Konzept / Assessment Catalog / Block-Kommentare in `Gepetto/Epoptis/assessment/assessments/`). Mini-Item: `assessment/config.py` `ACCESS_CLIENT_ID = "internal_2"` als Modul-Konstante → CLI-Flag oder Device-Profile.
  - **Spark-Repo (PIII-18):** AP-I-11 ohne Code-Touch geschlossen. `agent/` + `specs/` + `profiles/` = Production. `tools/` (~240k) + `docs/` (~182k) = Sediment-Verdacht. Konkret: 3 parallele Model-Matrix-Docs in `docs/`, FACT_SHEET-Doppel (`Spark/agent/FACT_SHEET.md` vs. `workspace/FACT_SHEET_SparkAgent.md`), Sprint-Spuren in `tools/` (phase1/phase2-Skripte, parity-Skripte, `benchmark_results_2025-12-08.json`), >1000-LOC-Files `tools/benchmark_trtllm.py` (~37k) + `tools/benchmark_vllm.py` (~36k). Cleanup bundled mit Agent-Restarts im 4.1.1-Vollzug.

---

### BL-062 — Identity, Trust & Client Topology

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-06-25 (Scope-Erweiterung: Sub-Goal IV Read-Cap-Koordination + Live-IST Provisionierung)

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befunde S-10, S-11 in `workspace/Governance_Process.md` v2.0). Zwei verbundene Trust-Lücken im IST-Stand: **(S-10)** `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags (`governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized` — obwohl `ollama_authorized=0` heute, das ist nur Default). Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036) schickt ProArt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. **(S-11)** External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (Cursor, weitere MCP-Varianten) skaliert das Modell schlecht.
- **IST-Korrektur (2026-07-01, BL-062 Mini-IST) — S-10/S-11 zweischichtig, nicht nackter Header:** Der Live-Sweep zeigt zwei Trust-Schichten, die die ursprüngliche „unsigned header = Vollzugriff"-Formulierung überstellt. **HTTP-Pfad (intern/UI):** asserted `X-Access-Client-Id` (kanonisch; `X-Client-Id` = Legacy-Fallback, `http_common.py:54-56`) **+ IP-Allowlist-Bindung** (`validate_client_id_for_ip`, `http_common.py:78`, auf jeder `/ops/*`-Route). Ein `internal_0`-Spoof scheitert an der IP-Bindung, sofern die Absender-IP nicht für `internal_0` allowlisted ist. **MCP-Pfad (extern):** Identität ist **keine** Header-/Request-Größe, sondern `ACCESS_CLIENT_ID` als **Env-Var beim Prozess-Spawn** (`mcp_adapter.py:162`), einmal beim Init gelesen; Trust-Anker ist die Desktop-MCP-Config, nicht die Wire-Nachricht. Der Adapter reicht die Identität an **M²** (OperationRouter) durch, nicht per Header an S1. **Keine Krypto auf beiden Pfaden** bleibt korrekt (keine Signatur/HMAC/Replay-Schutz). Konsequenz für Sub-Goal I: reale Posture = „asserted client_id + IP-Allowlist (HTTP) / Prozess-Spawn-Env (MCP), keine Krypto" — zwei Binding-Modes mit verschiedenen Spoofing-Flächen (LAN-IP vs. Desktop-Config-File), **nicht** ein Header-Mechanismus.
- **Background:** BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung) adressiert einen Teil davon (S1 als Single-Point-of-Audit, beide Adapter sind reine Wire-Clients), aber **nicht** die Identitäts-Authentifizierung an sich. BL-058 erzwingt, dass der Adapter über S1 geht; BL-062 erzwingt, dass der Adapter beweisen kann, **wer** er ist.
- **Goal:** BL-062 trägt **vier zusammenhängende Sub-Goals** (alle adressieren denselben Code-Bereich: `MK/governance/` + `clients`-Tabelle + Identitäts-Pfad in den Adaptern):
  - **I. Identitäts-Vertrag (S-10, S-11) — ursprünglicher Kern:** Klarer Identitäts-Vertrag pro Client. Optionen für das Concept: signierte Tokens (HMAC oder Public-Key), bestimmte Bootstrap-Mechanik für `internal_0` mit Maschinen-Bindung, Adapter-spezifische Sub-Identitäten (z.B. `external_1.adapter_id=claude_desktop_xyz`). Ohne diesen Vertrag ist die `client_id` nur eine Header-Behauptung (`X-Client-Id`), siehe BL-070 Concept §2.3.
  - **II. Topologie-Flexibilisierung — Client-Logik-Refactor (BL-070 IST, 2026-05-28):** Das 7-Slot-Universum (`external_1..3`, `internal_0..3`) ist heute Python-hartcodiert in `Gepetto.MK.governance.slots`; SQLite-CHECK auf `client_id` ist bewusst nicht gesetzt (Schema-Kommentar: "SQLite cannot ALTER CHECK constraints without a full table rebuild"). Daraus folgt heute: **keine neuen Clients zur Laufzeit ergänzbar ohne Code-Change.** Ziel: Clients müssen einfach hinzugefügt werden können (CLI/API zum Anlegen, Lifecycle anlegen/deaktivieren/löschen, Validierung über Schema/Daten statt Python-Whitelist). Hängt eng mit Sub-Goal I zusammen: dynamische Topologie ohne Identitäts-Verifikation würde die Trust-Lücke vergrößern, nicht schließen.
  - **III. Schema-Hygiene-Prinzip (BL-070 IST, 2026-05-28):** Konstitutive Discipline: **jedes Feld in `clients` muss aktive Konsumenten im Code haben**. Verifizierter Verstoß: `ollama_authorized` ist empirisch tot (0 Konsumenten Codebase-weit — komplette CRUD-Instrumentierung in Schema/Model/Store/CLI/Tests, aber kein `if client.ollama_authorized` in irgendeinem Service-Pfad). Decision: füllen oder entfernen. Zusätzlich: `CHECK (... IN (0,1))`-Constraints für die vier Authz-Flags nachrüsten (asymmetrisch zu den anderen Bool-Spalten, die alle die Constraint tragen). Plus: Bootstrap-Operator-Pfad dokumentieren (versteckter `internal_0` als einziger Default-Operator).
  - **IV. Read-Cap-Koordination (angedockt 2026-06-25, aus dem aufgelösten Limit-/Config-Gesamtthema; A5-IST in BL-026):** Ein einzelner File-Read wird von zwei unabhängig governten Caps in zwei Stores begrenzt — Worker `max_single_tool_result_chars` (Char-Cap, MK-Policy `worker_policy.yaml`, fix 12000) und S1 `max_bytes` (Byte-Cap, `clients`-Spalte hier in der governance.db, pro Client, `0 = unlimited`). Effektive Lese-Decke = min(beide); keine Stelle sieht das Zusammenspiel. Default `max_bytes = 0` → S1 trägt keine Read-Grenze bei → der 12K-Char-Cap ist allein die Decke und der Worker-Char-Cut stapelt auf etwaiger S1-Truncation (BL-026/A5-D3b-Stack). BL-026/A5 signalisiert den Stack dem Modell bereits *ehrlich* (getrennte Flags S1-Line vs. Worker-Char + Continuation-Hint); offen ist nur das *Koordinieren* der Caps (zeilen-kohärentes Read-Bounding), Resource-Budgeting, **evidence-gated** — **Trigger:** BL-026-Close-Smoke Stufe 2 zeigt das Modell beim Truncated-Read scheitern (Truncation-Gründe verwechselt / liest nicht kohärent weiter); sonst geparkt. Gehört hierher, weil `max_bytes` eine Spalte auf eben den `clients`-Rows ist, die Sub-Goal II/III ohnehin gemeinsam concepten. Affected: `worker_loop.py` (`_success_envelope_from_200`, `max_result_chars`), `file_ops.py` (`max_bytes`-Truncation).

  Triangle-Review entscheidet pro Sub-Goal die Realisierungs-Variante. Die vier Sub-Goals dürfen in eigene APs aufgeteilt werden, müssen aber **gemeinsam concepted** werden, weil sie denselben Code-Bereich berühren und sich gegenseitig bedingen (z.B. Topologie-Flexibilisierung verschiebt das Schema, was die Hygiene-Migration mitbestimmt; Identity-Vertrag muss wissen, wie Clients angelegt werden).
- **Risk Axis:** C (sich ändernde Clients) primär. Trust-Modell ist zentral für Multi-Device und Multi-External-Adapter.
- **Affected Files (preliminary, abhängig von Concept-Entscheidung):**
  - EDIT: `Gepetto/EC/file_service/adapters/http_common.py` (`extract_client_id` und Validierungs-Pfad)
  - EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (Identitäts-Übergabe an S1)
  - NEW: Identitäts-Provisioning-Mechanik (CLI-Subcommand, Token-Store, je nach Variante)
  - EDIT: `Gepetto.MK.governance.bootstrap` falls `internal_0`-Initialisierung Maschinen-bindend wird
  - DOCS: Sicherheits-Section in `Target_Architecture.md` oder eigenes Sicherheits-Dokument
- **Estimated effort:** L (Scope-Erweiterung 2026-05-28 nach BL-070 IST: Topologie + Schema-Hygiene zusätzlich zu Identity/Trust). Triangle-Review-Pflicht (Sicherheits-Architektur + Topologie-Architektur).
- **Why this is its own BL:** Cross-cutting Sicherheits-Thema, betrifft sowohl Bootstrap-Identität (internal_0) als auch External-Adapter-Trust. Eigenes BL erlaubt sauberen Concept-Schreibungs-Pass plus Triangle-Review, bevor Code geschrieben wird.
- **Not in scope:**
  - Encryption/TLS auf Wire-Ebene (orthogonal, eigenes BL).
  - Audit-Log-Format-Änderungen (BL-058 oder eigenes BL).
- **Dependencies:** **BL-051 fully merged**, idealerweise **BL-058 abgeschlossen oder co-designed** (S1 als Single-Point-of-Audit als Voraussetzung für sinnvolle Identitäts-Verifikation). **BL-036 NICHT Vorbedingung (Dependency-Inversion 2026-07-01):** Die Multi-Device-Premissen werden **hier** autoritativ entschieden (Sub-Goal I/II — Identitäts-Granularität, Maschinen-Bindung, Operator-Kardinalität, Provisioning-Pfad, Trust-Mechanik-Reichweite), BL-036 konsumiert sie. Nur die Live-Validierung am echten Zweit-Device bleibt eine BL-036-Zeit-Smoke-Abhängigkeit; das Concept + e2e testet gegen einen simulierten Zweit-Client.
- **Andock BL-05V (2026-06-19):** BL-05V (`GovernanceTooling`-Surface-Trennung) aufgelöst — die Multi-Schreiber-Trigger (a)/(c) sind im Operator-only-Schreibmodell strukturell ausgeschlossen (nur der Operator schreibt Governance-Config, sequenziell, über eine Schreibfläche; kein selbst-schreibendes Device/Agent). Verbleibende Erwägung hier verankert: Sub-Goal II führt Client-Lifecycle-Schreiboperationen (anlegen/deaktivieren/löschen) in `Gepetto/MK/governance/tooling.py` ein. `GovernanceTooling` trägt heute 6 Schreibmethoden; die mechanische Aufteilungs-Schwelle (>10 Methoden oder >600 Zeilen, strenger als die 1000-Zeilen-Regel wegen zentraler MK-Sicherheits-Surface) ist der einzige verbleibende Trigger. Falls die neuen Lifecycle-Methoden die Surface über die Schwelle treiben, die Repository-Surface-Trennung (`ClientGovernanceStore` für Trust + Workspace-Boundary, ggf. `MigrationTooling`) im selben Concept mitentscheiden statt als Folge-BL. Import-Guard (S2 fern von der MK-Schreibfläche) bleibt unabhängig davon primärer Schutz.
- **Andock (2026-06-25) — Live-IST aus dem Limit-/Config-Gesamtthema (BL-026-Kontext):** Der in IST-Finding #3 vermutete „least-privilege bootstrap" ist live bestätigt: `client list` gegen die Default-Live-DB (`Gepetto/MK/governance/data/governance.db`; access_service löst genau diesen Pfad auf, **kein ENV-Override**, „sole authorization surface") liefert **null Client-Rows** (exit 0). `internal_2` (Worker-Slot) ist nicht provisioniert → `get_client`→None → Worker für File-Ops **nicht autorisiert**. Verifiziert: der Worker-Launch befüllt nur die *registry.db* (`runtime_instances`, Context-Budget #1), **nicht** die governance.db-`clients` → Slot-Provisionierung ist ein separater Operator-/Bootstrap-Schritt (Sub-Goal II), kein Launch-Seiteneffekt. **Near-term-Kopplung:** der BL-026-Close-Smoke braucht `internal_2` scharfgeschaltet, sonst scheitert der Read-Leg an der Autorisierung statt am Code. **Drei-Limit-Abgrenzung (je eigener Store/Owner, damit nicht erneut verwechselt):** #1 Context-Budget `worker_context_limit` (registry.db/`runtime_instances`, EC/S0, UI-Launch-Dropdown 2/4/8/16K, gedeckelt durch `context_ui_max`) → Konsument **BL-077** (Pre-Call-Guard), **bleibt dort**, Cross-Link, **nicht** BL-062; #2 Tool-Result-Cap (MK-YAML) + #3 Read-Byte-Cap (governance.db-`clients`) → Sub-Goal IV hier. CLI kann Slots nur `set-*`/`clear` (editieren), nicht anlegen — Anlegen braucht Code-Change (7-Slot-Universum hartcodiert in `Gepetto.MK.governance.slots`), exakt Sub-Goal II. **Korrektur (2026-06-26, Operator-IST):** Der laufende Worker (`internal_2` = DGX Spark) ist live autorisiert und macht File-Ops ohne Probleme — die oben gemessene leere `clients`-Tabelle war die vom Access-/CLI-Checkout aufgelöste governance.db, **nicht** die Autorisierungs-Surface des laufenden Worker-Stacks. D.h. der BL-026-Close-Smoke-Read-Leg ist **nicht** blockiert. Warum CLI/Access-DB und Live-Worker-DB divergieren (separate Instanz/Pfad), gehört zur Client-Topologie hier (Sub-Goal II).
- **Cross-Link BL-079 (2026-06-28):** Owner-semantic consistency validation (cross_db_fk registry→MK, required-singletons, data_drift, owner-invariants) is split out of BL-054 into **BL-079**, which **depends on this BL**: those checks validate against the client topology (Sub-Goal II) and the bootstrap-operator identity contract (Sub-Goal I/III) defined here. BL-079 must follow BL-062's concept; building it earlier would validate against a moving topology.
- **Andock (2026-06-30) — `GovernanceWrapper`-DTO (aus BL-069 AP-11):** AP-11 hat die Governance-Diagnostic-Feldmengen als stringly-typed Frozensets in einem stdlib-Leaf SSoT-isiert (`EC/contracts/governance_diagnostics.py`: `S1_GOVERNANCE_WRAPPER_FIELDS` ⊆ `AUDIT_DIAGNOSTIC_KEYS`); Drift-Schutz trägt aktuell ein Truth-Anchor-Test gegen den realen Producer (`routed_results._diagnostics_from_decision`). Strukturell ideal wäre ein **typisiertes `GovernanceWrapper`-DTO**, dessen Felder die Menge *sind* — Drift unmöglich per Konstruktion statt per Test. Der Umbau sitzt im AccessDecision-/S1-Injection-Pfad (`access_service.py`, `routed_results._diagnostics_from_decision`), hinter BL-069s „S1 untouched"-Fence, daher dort bewusst deferred. Inhaltlich trägt das DTO genau die Identitäts-/Trust-Surface dieses BLs (`client_id`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome`). σ-Consumer = der Identitäts-/Diagnostic-Surface-Rework hier; als Solo-BL drohte Infra ohne aktiven Consumer. Bei Concept: DTO mitentscheiden, das AP-11-Leaf + den Truth-Anchor-Test entsprechend ablösen.
- **Andock (BL-082 AP-4, 2026-07-01) — `allow_full_file` inert (zweiter Beleg zu IST-Finding #2):** Wie `ollama_authorized` ist `allow_full_file` in `ClientLimits` konstruiert, aber von **keinem** Service-Pfad gelesen/durchgesetzt — verifiziert im BL-082-AP-1-Grep (nur Konstruktion) + AP-4-IST. Single-Whole-Read (`access_read`) gatet ausschließlich über die Byte-Ceiling; der Flag ist tote Infra. BL-082 AP-4 hatte kurzzeitig das *erste* Enforcement eingeführt (nur Batch-Whole-Read) → im BL-082 AP-6 Closeout wieder entfernt (Option B), damit ein Command-Completeness-BL nicht der zufällige Erst-Durchsetzer eines Governance-Flags auf *einem* Pfad wird. Selbe binäre Concept-Entscheidung wie #2: entweder **uniform enforcen** (Single + Multi Whole-Read gaten — Access-Modell-Semantik, Blast auf `external_1..3` Default 0) oder **Feld retiren** (Migration entfernt Spalte). Gehört zu Sub-Goal III.
- **Concrete IST Findings (BL-070 IST, 2026-05-28) — Belege für die drei Sub-Goals:**
  1. **(Sub-Goal III) Schema-Hygiene Authz-Flags:** `clients.{ollama,worker,governance,registry}_authorized` sind `INTEGER NOT NULL DEFAULT 0` **ohne** `CHECK (... IN (0,1))`-Constraint — asymmetrisch zu `visible_in_ui`, `allow_full_file`, `read_auto_approve`, `write_auto_approve` (alle mit Constraint). Authz-Flags akzeptieren beliebige Integer. Wird im BL-062-Concept als Schema-Migration adressiert.
  2. **(Sub-Goal III) `ollama_authorized` empirisch tot:** Codebase-weite Suche bestätigt **0 Konsumenten**: vollständig in Schema/Model (`models.py:48`)/Store (`store.py:132`)/CLI (`cli.py:153,189`)/Flag-Liste (`tooling.py:80`)/Tests instrumentiert, aber kein einziger Service-Code-Pfad prüft `client.ollama_authorized`. Im Seed ist es zudem bei keinem Slot gesetzt. Concept-Entscheidung ist binär: entweder mit operativer Bedeutung füllen (Inference-Gate konkret spezifizieren und implementieren) oder Feld entfernen (Migration removes column, Model/Store/CLI/Tests vereinfachen sich). Default-Empfehlung: entfernen, falls niemand sich an den Use-Case erinnert; Vorrats-Felder erzeugen Cognitive Load ohne Gegenwert.
  3. **(Sub-Goal I + III) Operator-Pfad post-Seed leer außer verstecktem Admin:** Post-Seed hat nur `internal_0` (Bootstrap-Admin "Gepetto_UI", `visible_in_ui=0`) `governance_authorized=1`. Alle sichtbaren Slots sind authz-blank — Operator-Identitäten entstehen erst durch explizite CLI-Edits. Vermutlich Absicht (least-privilege bootstrap), aber dokumentations-würdig und formalisierungs-würdig: in einer frischen DB kann niemand außer dem versteckten `internal_0` governance-Operationen ausführen. Identity-Vertrag (Sub-Goal I) muss das Bootstrap-Verhalten formalisieren; Topologie-Flexibilisierung (Sub-Goal II) muss klären, wie neue Operator-Identitäten erzeugt werden.

---

### BL-063 — Correlation ID Discipline

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-06-19

- **Owner-Klärung (2026-06-19, Backlog-Triage):** BL-063 ist der **alleinige Owner des Correlation-Themas** — Format, Feld und Cross-Service-Propagation als ein kohärentes Ganzes. Das `correlation_id`-Feld wird **hier** definiert, nicht vorläufig in BL-075: BL-075 nutzt nur das bestehende lokale `trace_ref`. Grund für die Bündelung: ein Feld ohne Propagation ist ein halbes Feature, und zwei Orte (Feld hier, Propagation dort) riskieren divergierende Formate. Scope: dieselbe ID durchgängig erzeugen/weiterreichen/loggen über UI → M² → S2/S5 → Spark-Agent → Container. Im Solo-Operator-Setup ohne aktiven End-to-End-Tracing-Bedarf vermutlich Vorrats-Arbeit → **Park-Kandidat**, nicht vor konkretem Tracing-/Debug-Bedarf ziehen.

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befund S-15 in `workspace/Governance_Process.md` v2.0). Nur S1 setzt durchgängig Correlation-IDs. M² und S2 haben keine durchgängige Propagation. Bei verteilten Workflows (`/execute` → S2 → Spark-Agent → Container) ist Tracing nicht durchgängig. `Target_Architecture.md` §14 fordert es; v1.0 §8.1 hatte es als deferred markiert; BL-051 hat es nicht angegangen.
- **Goal:** Jede UI-Operation trägt eine Correlation-ID, die durch alle Services propagiert wird (UI → M² → S5/S2 → Spark-Agent → Container). Format und Propagations-Mechanik (HTTP-Header? Request-Body-Field?) als Concept zu klären. Empfänger-Services geben die ID in Logs, Audit-Einträge und ggf. Response-Headers zurück.
- **Risk Axis:** R (Resilience/Reconstructability), K (Konsistenz über Service-Boundary).
- **Affected Files (preliminary):**
  - EDIT: `Gepetto/EC/file_service/*` (S1 hat schon partielle Implementation; Vereinheitlichung)
  - EDIT: `Gepetto/M2/service.py` (`/execute`, `/api/profiles`, `/api/worker/models` propagation)
  - EDIT: `Gepetto/EC/router/api/*` (S2 propagation)
  - EDIT: `Gepetto/EC/workerbee/*` (S5 propagation)
  - EDIT: Spark-Agent (Spark-Repo) für End-to-End-Trace
  - DOCS: `Target_Architecture.md` §14 konkretisiert, ggf. neues Doku-Stk für Tracing-Konvention
- **Estimated effort:** M. Touches alle Services. Triangle-Review-optional (mechanisches Pattern, aber Cross-Service-Reichweite rechtfertigt einen Review-Pass).
- **Why this is its own BL:** Cross-Service-Querschnitt. Nicht in einen anderen BL absorbierbar, weil es keinen "Tracing-Owner"-Service gibt; alle Services sind betroffen.
- **Not in scope:**
  - Distributed-Tracing-Backend (Jaeger, Tempo etc.) — das wäre eine Epoptis-Frage und eigenes BL.
  - Log-Aggregation (eigenes BL, ggf. Teil von Epoptis).
- **Dependencies:** **BL-051 fully merged** (DTO-Verträge stabil als Anker). Synergisch mit BL-058 (S1-Audit) und BL-062 (Identity — IDs können mit Identity-Tokens kombiniert werden).
- **Andock BL-075 (2026-06-19):** Der Tool-Result-Envelope (BL-075) braucht ein Korrelations-Feld, nutzt dafür aber das bestehende lokale `trace_ref`. Das system-weite `correlation_id` definiert BL-063 als Owner; falls BL-063 nach BL-075 läuft, bindet es `trace_ref` ins durchgängige Format ein. Ein Format, nicht zwei.

---

### BL-079 — Owner-Semantic Data-Consistency Validation

**Type:** `FEAT` | **Module:** `EC+MK` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-06-28

- **Trigger:** Split out of BL-054 during the export-gate (§6) review, 2026-06-28. The *structural* export gate — integrity_check / internal foreign_key_check / schema-version / min-row — is DB-agnostic and already complete (`seed_validation.py`, built in BL-054/AP-2a). The *owner-semantic* checks BL-054's L2/L3 vision named (cross-DB FK, data-drift, required-singletons, owner-invariants) are a different problem class: **content correctness, not file integrity.** They were wrongly carried inside the file-resilience BL; this BL is their single home.
- **Goal:** The owner-owned consistency validators, each re-hooking into the structural seams BL-054 already provides:
  - **(a) cross_db_fk** — scan registry `client_id` → MK governance `clients` for orphaned references (an *already-inconsistent* DB; distinct from the write-time per-row guard `_validate_client_fk`, which only blocks new bad rows and never scans an existing DB).
  - **(b) required-singletons** — verify the "main switch" rows survive an export/restore (bootstrap-operator, default-routing). An export missing them produces a backup that cannot boot. Needs per-DB config of which rows are heilig (domain knowledge), which is exactly why it does NOT belong in the DB-agnostic structural gate.
  - **(c) data_drift** — define the detection contract first (drift of *what*, against *what*: live vs. committed baseline? required invariants? cross-DB value divergence?), then detect. No definition exists today.
  - **(d) owner-invariants** — owner-specific cross-field / domain rules beyond the above.
- **Re-hook targets (seams already built in BL-054):** `seed_validation.validate_export` (append `_check_*` — the gate's discrete-function seam, designed for exactly this); `recovery.plan_recovery` deferred-semantic branch (already policy-aware as of BL-054/A1); `startup_integrity.classify` (semantic-class emission). Each check is a pure validator injected via an MKStore-aware seam (analog to the `SeedRestore` protocol) so persistence stays owner-free.
- **Why its own BL (not BL-062):** distinct purpose — consistency *validation* vs. BL-062's identity/topology *definition*. Owner-semantic + per-DB domain config; cannot live in the structural gate. Shares a seam with BL-054 but is not file-resilience.
- **Why IDEA — dependency on BL-062:** these checks validate *against* the client topology and identity contract that **BL-062** defines and is rebuilding (hardcoded 7-slot → dynamic clients; bootstrap-operator identity contract). cross_db_fk needs BL-062's client topology; required-singletons needs BL-062's bootstrap-operator definition. Building them earlier means validating against a moving target. **Must follow BL-062's concept.** data_drift additionally needs its own semantics defined before it is buildable.
- **Affected (preliminary):** `Gepetto/persistence/seed_validation.py` (+`_check_*`), `Gepetto/persistence/recovery.py` (emission consumer), `Gepetto/persistence/startup_integrity.py` (emission), `Gepetto/EC/registry/tooling.py` (batched cross-DB scan, reusing `_validate_client_fk` logic), MKStore access seam.
- **Triangle-Pflicht:** YES (CROSS, EC↔MK boundary; semantic emission + boot disposition).
- **Not in scope:** the structural export gate (done, BL-054/AP-2a); the identity / topology / schema-hygiene rebuild (BL-062); file-resilience detection & repair (BL-054).

---

### BL-056 — Schema Change Generator (Migration + Dataclass + Store + Tests)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01 | `PROTECTED`

- **Trigger:** Architectural observation surfaced 2026-05-01 during BL-051 Concept v0.8 discussion. BL-046 Slice 2 plus BL-051 zeigen, dass jede Schema-Änderung mehrere synchrone Code-Files anfasst: Migration-File (`Gepetto/<module>/migrations/NNN_<desc>.sql`), Dataclass (`models.py`), Store-Mapper (`store.py`), CLI-Args (`cli.py`), Tests (Migration-Idempotenz, Schema-Check, Dataclass-Roundtrip). Aufwand pro Schema-Änderung: ~1 Session manuell, plus Risiko von Drift zwischen Files (Spalte in Migration aber nicht in Dataclass, oder umgekehrt).
- **Vision:** Spec-driven Code-Synthese. Operator schreibt eine Schema-Änderungs-Spezifikation (Format TBD — Pydantic-Modell? Schema-YAML? Dataclass-Annotation mit `@migration` decorator?), Generator produziert Migration-File plus Dataclass-Update plus Store-Mapper-Update plus Test-Skelett synchron.
- **Open Questions for Concept-phase:**
  1. **Spec-Format:** Pydantic-Modell als Single-Source-of-Truth (DB-Schema **abgeleitet** aus Pydantic), oder umgekehrt (Pydantic abgeleitet aus Schema-YAML)? Triangle-Review-pflichtig.
  2. **Migration-Generation:** Generator schreibt SQL aus Spec-Diff (alte Spec vs. neue Spec), oder Operator schreibt SQL und Generator validiert nur Konsistenz?
  3. **Idempotency:** Wie verhält sich der Generator bei Re-Run? Idempotent-deterministisch (gleiche Spec → identisches Ergebnis) ist Pflicht.
  4. **Backwards-Compatibility:** Existierende BL-046/BL-051-Migrations bleiben Hand-geschrieben — Generator ist nur für neue Schema-Änderungen ab BL-056-Closure?
  5. **Cross-Module-Coordination:** Schema-Änderung in `governance.db` berührt manchmal Code in `M2/`, `EC/router/`, `EC/file_service/`. Generator deckt nur den DB-Owner-Pfad ab oder propagiert auch in Konsumenten?
- **Coupling with BL-050 (Profile Generator) plus BL-054 (Reconstructability):** Drei Generator-Themen. BL-050 erzeugt Profile-Daten aus DB-Inhalt. BL-054 erzeugt Git-Tracked-Seed aus DB. BL-056 erzeugt Code aus Schema-Spec. Architektonisch verwandt (alle drei sind "derived artefact pipelines"), aber jedes adressiert anderen Aspekt. Concept-Phase muss klären, ob ein gemeinsames Generator-Framework existiert oder drei separate.
- **Risk:** Generator-Pattern multipliziert Komplexität, wenn der Generator selbst schlechter geschrieben ist als manueller Code. BL-056 Concept-Phase muss explizit fragen: rechtfertigt die Schema-Änderungs-Frequenz einen Generator? BL-046 plus BL-051 in 6 Monaten = zwei Schema-Sprünge. Wenn Frequenz nach BL-051-Closure stabil bleibt, ist der Generator Overkill. Wenn weiter ansteigt, ist er essentiell.
- **Affected Components (preliminary):**
  - `Gepetto/persistence/generator/` (new directory, central generator)
  - `Gepetto/<module>/schemas/` per DB-Owner-Module (governance, registry)
  - `Gepetto/<module>/migrations/` (existierender MigrationRunner bleibt; Generator produziert Files dahin)
  - `Gepetto/<module>/models.py`, `store.py` (Generator updates)
- **Why IDEA:** Spec-Format-Entscheidung plus Generator-vs-Manual-Tradeoff sind Concept-Level-Fragen, nicht Implementation. Triangle-Review-pflichtig.
- **Estimated Aufwand:** L. Concept-Phase 1–2 Sessions, dann Implementation 3–5 Sessions je nach Spec-Format-Entscheidung.
- **Dependencies:** BL-054 closed (Reconstructability als Sicherheitsnetz für Generator-erzeugte Schema-Änderungen). BL-051 closed (Patterns gelernt: was tut sich pro Schema-Änderung tatsächlich, was ist mechanisierbar).
- **Not in scope:**
  - Migrations-Runner-Erweiterung (BL-046 hat den; bleibt unberührt).
  - Code-Generation außerhalb des Schema-Änderungs-Use-Cases.
  - Pydantic-Schema-Validierung in API-Boundaries (das ist DTO-Disziplin, BL-05Y-Territorium).

---

### BL-073 — Shared RuntimeProfile cache/service (decouple ChatView from RuntimeLaunch panel)

**Type:** `REF` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-06-08

- **Trigger:** Aufgedeckt beim Write-Workflow-Re-Test (Hard-Reload). Chat löste die kanonische `model_id` nur über `rtPanel.profiles` auf — ein Cache, der ausschließlich als Seiteneffekt von `RuntimeLaunchPanel.activate() → loadProfiles()` befüllt wird. Nach einem Hard-Reload (chat-first, RuntimeLaunch nie aktiviert) blieb der Cache leer; der alte `|| active_profile_id`-Fallback schickte dann die profile_id als model_id an `/execute` → `404 model_not_found` ("No instance found for model_id 'vllm-…'"). Der `chat-view.js`-Header markiert die Kopplung selbst als Smell ("PANEL-API COUPLING").

- **Bereits behoben (taktisch, in `feature/bl-071` mitgenommen, commit-getrennt):**
  - Fix (1): `chat-view.js` Heavy-Pfad ohne `|| active_profile_id`-Fallback — eine profile_id geht nie mehr als model_id raus; der bestehende Guard ("Check RuntimeLaunch") feuert sauber.
  - Fix A: `chat-view.js` hydriert den Cache beim Senden on-demand via neuer `RuntimeLaunchPanel.ensureProfilesLoaded()` (lädt nur, wenn leer). Chat ist nicht mehr auf eine vorherige RuntimeLaunch-Aktivierung angewiesen.
  - Der akute Bug ist damit zu. BL-073 ist die saubere architektonische Härtung, **kein Live-Bug mehr**.

- **Current State:** `RuntimeProfileDTO[]` lebt als `this.profiles` im `RuntimeLaunchPanel`, gefüllt durch `loadProfiles()` (nur in dessen `activate()`). `ChatView._getActiveProfileDto()` greift über `window.serviceHub.getPanel('runtime-launch').profiles` quer in den fremden Panel-State — Cross-Panel-Kopplung über einen Aktivierungs-Seiteneffekt.

- **Target State:** `RuntimeProfileDTO[]` in einen geteilten Store/Service am `serviceHub` heben, einmal beim App-Bootstrap geladen, von ChatView **und** RuntimeLaunchPanel als gemeinsamer SSOT konsumiert (kein Panel greift mehr in fremden Panel-State). Beseitigt die im Header markierte "PANEL-API COUPLING".

- **Affected Files (preliminary):**
  - `Gepetto/EC/ui/js/panels/chat-view.js` — Auflösung auf den Shared-Store umstellen (`_getActiveProfileDto` + on-demand-Hydrate entfällt zugunsten des Stores).
  - `Gepetto/EC/ui/js/panels/runtime-launch-panel.js` — `loadProfiles()`/`this.profiles`/`ensureProfilesLoaded()` auf den Shared-Store umstellen (Konsument statt Owner).
  - `Gepetto/EC/ui/js/services/` — neuer Profile-Store/Service (Verortung in der Concept-Phase).
  - serviceHub-Bootstrap — einmaliger Initial-Load + Invalidation-Strategie.

- **Triangle-Pflicht:** JA (Operator-Entscheidung beim BL-071-Close) — Cross-Panel-Vertrag + Bootstrap-Reihenfolge, konzept-würdig.

- **Verifikation:** UI-only (pytest-blind). Smoke: Hard-Reload chat-first → senden ohne RuntimeLaunch-Besuch; RuntimeLaunch-Start/Stop weiterhin korrekt.

- **Why INSUFFICIENT:** Root-Cause + Ziel klar, taktischer Fix live. Offen: Store-Form, Verortung am serviceHub, Load-Timing + Cache-Invalidation → Concept + Triangle beim WP-Start.

---

### BL-077 — Worker context resilience: pre-call token guard + history compaction

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-06-25 (Mini-IST gegen master)

- **Genesis:** Lebende Reste des per Live-Smoke widerlegten `BL-064_Worker_Context_Fix_Concept.md` (Overflow-Prämisse falsch — realer BL-064-Bug war der Schema↔DTO-Contract-Mismatch). Konzept nach `workspace/Finished/` archiviert; dessen Token-Mathematik (§0–2) + F1/F2-Design bleiben dort als Evidenz-/Design-Quelle. BL-077 ist der eigenständige Home für die zwei überlebenden Maßnahmen — eigene Krankheit (Control-Flow/Budget, kein Comms-Text), die BL-064s Closure überlebt.
- **Symptom:** Worker fragt starr volles Output-Budget an, ohne vor dem Call zu prüfen, ob Input+Output ins Kontextfenster passen → bei langer Tool-Loop blinder vLLM-400 statt sauberer Terminierung. Token-Schätzung zudem systematisch zu niedrig.
- **IST (live gegen master, 2026-06-25):**
  - `estimate_tokens` (`worker_loop.py` L136): `~4 chars/token`, zählt **nur** `messages` — **nicht** das pro Turn mitgesendete Tool-Schema-Array. Genutzt **ausschließlich** fürs Logging (L941) + Diagnostics — **nichts verzweigt vor dem Call.**
  - `max_tokens=bundle.profile.max_tokens` (L951) starr an `call_llm` (kein Clamp/Guard).
  - `finish_reason=="length"`-Handler (L1137) fängt Output-Erschöpfung **nach** dem Call, nicht den Input-über-Decke-400.
  - Keine History-Kürzung — Tool-Historie wächst ungebremst.
- **F1 — Pre-Call-Guard + adaptives Budget (Triangle-resolved im archivierten Konzept §3/§6):** `available_output = context_limit − estimated_input − MARGIN`; unter `MIN_OUTPUT` → saubere `CONTEXT_LIMIT`-Terminierung **ohne** vLLM-Call; sonst `min(profile.max_tokens, available_output)`. **Harte Verzweigung, KEIN `clamp(floor=MIN_OUTPUT)`** (zöge bei vollem Kontext hoch → erzeugt den Overflow selbst). `context_limit` aus Profil-/Runtime-Vertrag, nicht hart „32768". `estimated_input` muss Tool-Schema-Tokens **mit einrechnen**. `MARGIN` 2–4k. Profilabhängig (16k-Profile schlagen früher zu).
- **F2 — History-Kompaktierung (Triangle-resolved):** deterministisch, **paar-erhaltend** (Tool-Call+Result = ein Protokoll-Paar, nie einzeln droppen). Result-**Inhalt** in-place durch Platzhalter ersetzen, größte alte `access_tree`/Search-Results zuerst; Task + letzte N Turns + letzte Datei-Reads behalten. **Kein LLM-Summarize.**
- **Akzeptanz:** nahe Limit `max_tokens` reduziert; unter `MIN_OUTPUT` sauberer `CONTEXT_LIMIT` ohne Call; Tool-Schema-Overhead in `estimated_input`; 16k-Profil löst früher aus; Diagnostics nennen est. Tokens + effektive `max_tokens` + Grund.
- **Dependency / READY-Gate:** F1-Symptom (blinder 400) tritt **nur unter langem Flailing** auf — und das Flailing ist der BL-026-Pfad-Widerspruch. **READY erst nach BL-026-Closure** (F1-Smoke ohne behobenen Flail = kein sauberes Repro). Zudem macht BL-026s Segment-/Source-Modell F1s Tool-Schema-Zählung billiger (Tool-Schema = ein Segment mit Count). → **nach/auf BL-026.**
- **Affected Files (preliminary):** `Gepetto/EC/workerbee/worker_loop.py`. **Watchpoint:** 1243 Zeilen (>1000-Refactor-Schwelle). **Andock BL-026 A6 (2026-06-26):** BL-026 (A4/A5) editierte diese Datei, hat den Split aber bewusst **hierher geparkt** — σ-Pivot (kein Konsument in BL-026), „scope follows the disease“ (Größe ≠ BL-026s Tool-Comms-Krankheit), und BL-077 baut die Datei mit F1/F2 ohnehin um (Split jetzt = Churn direkt davor). BL-077 entscheidet Split-vs-Extract im Zuge des F1/F2-Umbaus.
- **Andock (BL-069 close, 2026-06-30) — signals-Strukturierung (ex BL-069 AP-6):** Die WireResult-`signals`-Achse (`{code, message, continuation?}`) existiert als DTO + Projection-Durchreiche, hat aber **null Producer** (`_routed_to_wire` hardcoded `signals=()`; `Signal(` nur in Tests). Beobachtungen wie `truncated`, `files_skipped`, tree `stat=None`, edit `multiple_matches`/`not_found` werden heute **inline** im Body transportiert — präsente Consumer sehen sie. BL-069 AP-6 (diese Inline-Felder in den strukturierten `signals`-Array umheben) wurde gestrichen: σ-Consumer der *strukturierten* Form ist der Context-Manager (genau diese F1/F2-Richtung — programmatisch „war das truncated? mehr holen?" ohne Op-Spezialfeldnamen). Wenn F1/F2 gebaut wird: signals-Producer in `file_ops`/Renderer als Mitnahme, die Projection-Durchreiche ist schon da. Kein neuer Informationsgehalt, reine Umstrukturierung für den hiesigen Consumer.
- **Triangle:** leicht (F1/F2-Design bereits resolved im archivierten Konzept §6); offen nur Symptom-Konditionalität + Integration in den Post-BL-026-Stand.
- **Why INSUFFICIENT:** Mechanik + Design klar; READY-Gate hängt an BL-026-Closure (Repro) + Tool-Schema-Zähl-Integration ins konsolidierte Modell.

---

### BL-078 — Governed multi-prompt set + per-channel resolution/delivery

**Type:** `NEW` | **Module:** `MK+M2` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-06-25

- **Vision:** Generalize the single hardcoded worker prompt into a governed *set* of system prompts (MK-owned) plus a resolution layer that binds the right prompt per channel / profile / context. **MK = content authority, M2 = resolution, S2/S5 = delivery.** A new capability (multi-prompt + resolution), not consolidation — distinct from BL-026.
- **Today (IST 2026-06-25):** exactly one worker prompt (`worker_instructions.yaml`, loaded once by M2 → BootstrapSlots → S5). S2 injects no chat prompt (pure transport/format layer); MCP relies on the cloud model's own prompt. The resolver core already exists (M2 startup load + bootstrap mapping) — this BL generalizes it from one hardcoded prompt to a selectable set.
- **Scope boundary:** structure + resolution + delivery only. UI *mutation* of prompts is NOT here — that is the separate deferred editable-prompt BL (BL-026 Scope-Revision), which would sit *on top* of this. Cross-link both ways.
- **Dependencies:** **BL-026 Slice A** — build the resolution layer on the consolidated single source, not on today's 4-site fragmentation. Synergy with BL-001 Slice 1 (its named-segments-per-source observability model already carries multiple prompt sources).
- **READY-Gate (σ-Pivot):** a *concrete* second prompt that is actually needed — a real chat-persona requirement, or a second worker-prompt variant per profile/task-type. No multi-prompt infrastructure without an active consumer. Until then: park (same discipline as BL-063).
- **Triangle-Pflicht:** YES (governed surface + cross-module ownership/flow: MK content authority, M2 resolution point, S2/S5 delivery contract).

---

### BL-081 — Dependency Lock-Workflow Maturity (pip-tools / uv)

**Type:** `RESEARCH` | **Module:** `INFRA` | **Scope:** `CROSS` | **Size:** `S` | **Maturity:** `IDEA` | **Last verified:** 2026-06-29

- **Genesis:** Split out of **BL-080** (Dependency Refresh) as deferred decision D4. The BL-080 close left it homeless — it andocks to no existing BL (BL-056 is schema-codegen; BL-069 explicitly scopes out pytest-/dev-tooling-hygiene), and an archive-only park = lost. This card is its live home.
- **Question:** Adopt `pip-tools` (`pip-compile` / `pip-sync`) or `uv` (Astral) to automate the abstract-vs-concrete dependency split — loose ranges in `requirements.txt` ↔ exact pins in `requirements.lock.txt` — instead of hand-maintaining the lock via `pip freeze`?
- **Evidence base (post-BL-080):** one full refresh was run manually (freeze baseline → fenced clean rebuild → per-tranche `pip freeze` snapshots). Pain was low; the manual model held. The decision is therefore **not urgent** — it is a "do we want tool-assisted reproducibility going forward" question, now informed by real experience rather than speculation.
- **Decides:** keep the manual `pip freeze` workflow vs. introduce a compile/sync tool. If a tool: which (`pip-tools` = minimal/conservative; `uv` = fast/all-in-one but younger), and whether to migrate `requirements.txt` → `requirements.in`.
- **READY-Gate (σ-Pivot):** a concrete trigger — a reproducibility incident (lock drift biting), a multi-device need for deterministic installs (cf. **BL-036**), or recurring manual-freeze friction. No tooling adoption without a felt need. Until then: park.
- **Cross-link:** **BL-036** (Multi-Device) — deterministic cross-device installs would be a natural trigger; the **BL-069** "Not in scope" note (pytest-/dev-tooling hygiene) is the adjacent homeless-hygiene theme.
- **Triangle-Pflicht:** light — INFRA/dev-tooling, no runtime contract. Concept-level only if a tool is actually adopted (then: migration path + lockfile governance).
- **Why IDEA:** no trigger yet; pure forward-looking maturity decision, parked with its evidence base intact.


---

### BL-084 — Governed two-path file operations (move/rename)

**Type:** `FEAT` | **Module:** `EC` | **Component:** `S1` | **Scope:** `CROSS` | **Size:** `M` | **Maturity:** `IDEA` | **Last verified:** 2026-07-01

- **Genesis:** Split out of **BL-082** during concept scoping, 2026-07-01. Every existing `access_*` op governs a **single** path — one boundary-resolution, one AccessDecision, one target. `access_move` (and rename/copy) is the first op with **two** governed endpoints: a source *and* a destination, each needing independent jail-check + governance, plus combined semantics (read-equiv on source, write-equiv on destination, atomicity, cross-root refusal). A novel governance shape, not command completeness — deliberately deferred out of BL-082 so a two-endpoint model is not smuggled into the single-path router under a "completeness" label.
- **Goal:** A native `access_move` (rename within a workspace; the copy variant too if the need-audit warrants) that governs source + destination as a **single atomic decision**: both jailed to the same `workspace_root`, source read-equiv + destination write-equiv, cross-root move refused (`denied`), no partial state on failure. Lands in-parity by construction via the BL-069 contract.
- **Known gaps / open questions (concept-level):**
  - Two-endpoint governance: one combined AccessDecision vs. two sequential decisions; where source+destination jail-check composes (router vs. `file_ops`).
  - Atomicity + failure semantics: `os.rename` is atomic within a filesystem but fails across mounts — refuse cross-device, or fall back to copy+delete with an explicit non-atomicity signal.
  - Overwrite policy: refuse-if-exists vs. explicit `overwrite=true`; interaction with the destination's write-equiv governance.
  - Copy vs. move scope: whether `access_copy` rides the same two-path shape or is a separate op.
- **Acceptance:** (a) source + destination both boundary-resolved and governed; (b) cross-`workspace_root` move → `denied`; (c) no partial state on failure; (d) catalog entry + both adapter projections + worker grant + parity test green + tests (incl. two-endpoint jail + atomicity); (e) no new adapter-local bounds.
- **Dependencies:** **BL-069 closed** (hard — contract/renderer/parity) + **BL-082 closed** (the single-path op inventory this extends). Soft coordination with **BL-062** (access model) if destination governance touches identity/topology semantics.
- **Affected (preliminary):** `Gepetto/EC/contracts/tool_catalog.py` (new entry) + `Gepetto/MK/policies/worker_policy.yaml` (worker grant — catalog entry alone does not reach the worker), `Gepetto/EC/file_service/file_ops.py` (two-path move), `Gepetto/M2/flow/operation_router.py` (two-endpoint governance composition), both adapters (projection), DTOs, `file_service/tests`.
- **Why IDEA:** the two-endpoint governance model + atomicity/overwrite policy are genuinely concept-level (novel shape); needs a Triangle-reviewed concept before implementation.
- **Not in scope:** contract / renderer / bounds (BL-069); single-path command completeness (BL-082); transport alternatives (BL-028).
- **Cross-link:** **BL-082** (parent — the completeness BL that deferred this); **BL-069** (contract foundation); **BL-062** (access model, if destination governance reshapes).

---

### BL-085 — Gepetto Bootstrapper (robust engine-independent start)

**Type:** `FEAT` | **Module:** `INFRA` | **Component:** `—` | **Scope:** `LOCAL` | **Size:** `M` | **Maturity:** `IDEA` | **Last verified:** 2026-07-03

- **Genesis / trigger (2026-07-03):** During BL-062 AP-3.5d, a new inline-Python block in `Start_Gepetto_Workbench.ps1` broke the operator's desktop launcher — it ran under PowerShell 7 (terminal) but crashed under Windows PowerShell 5.1 (`v1.0\powershell.exe`, the shortcut's engine): the here-string's double-quoted Python dict keys were stripped when passed to `python -c`, yielding `NameError: name 'config' is not defined`. Fixed by single-quoting the keys. The bug is a symptom, not the disease: today's start is a **fragility chain** — `.ps1` + inline-Python here-strings + engine-dependent quoting + `-ExecutionPolicy Bypass` + a hand-maintained desktop shortcut — with no test that exercises the *productive* engine (pytest is blind to `.ps1`; reviews tested PS7, the shortcut runs 5.1). "green under the terminal engine, broken under the productive engine" is the `.ps1` analogue of the "catalog-alone = green tests, broken live" lesson.
- **Goal:** A robust, engine-independent entry point for starting Gepetto — one launch that behaves identically regardless of PowerShell version, execution policy, shell quoting, or a manually-edited shortcut. The operator-stated end state is a **`Gepetto.exe`** (double-click, starts everywhere cleanly), but the exact technical form is open (see below).
- **Scope (Stufe 2 — the precursor; Stufe 3 lives in BL-036):** replace the PowerShell start-chain fragility with a single deterministic bootstrapper that finds the venv, loads+merges config, exports the needed ENV, and starts the services. Single-device only. Multi-device-aware start (device identity, per-device service sets, health-check, clean shutdown) is **Stufe 3 → BL-036**, which hard-depends on this BL.
- **Open form / discussion points (IDEA — illustrative, for Triangle with ChatGPT + Gemini; not decisions):**
  - **`.exe` via PyInstaller** around a Python start module — self-contained, no PowerShell dependency, but adds a build/packaging step and a binary to ship + AV-false-positive risk.
  - **Hardened `.ps1` + tested shortcut template** (Stufe 1 fallback) — smallest change, keeps everything PowerShell, but stays engine-sensitive and shortcut-dependent; arguably insufficient for the operator's "starts everywhere" goal.
  - **Python launcher script invoked via a thin stable shim** (e.g. a `.cmd` that resolves `pwsh`/`python` by name, not absolute path) — survives updates, no build step, but still a script not a binary.
  - **Cross-engine test harness:** whatever the form, a check that exercises the *productive* launch path (not just the dev terminal) — the missing safety net that let this bug through.
  - **Config/ENV surface:** the bootstrapper subsumes the `load_config` + `spark_defaulted_warning` + ENV-export logic currently inline in the `.ps1`; where that logic lives (shared Python entrypoint consumed by both launcher and services?) is a design question.
  - **Idempotent / already-running detection**, port-in-use handling, and browser-open behavior — currently scattered in the `.ps1`.
- **Acceptance (preliminary):** (a) a single documented launch that starts Gepetto identically under PS 5.1, PS 7, and (if `.exe`) with no PowerShell at all; (b) no reliance on a hand-edited absolute-path shortcut; (c) a test/check that exercises the productive launch path; (d) the fragility sources above are eliminated, not merely worked around.
- **Dependencies:** none hard. Soft: `config/loader.py` (the merge logic it wraps). **BL-036 hard-depends on this** (Stufe 3 builds on Stufe 2).
- **Affected (preliminary):** `Gepetto/Start_Gepetto_Workbench.ps1`, `Gepetto/setup.ps1`, `Gepetto/config/loader.py` (if the entry logic moves to a shared Python module), packaging config (if `.exe`), `master.md` §3 (start/Golden-Path docs).
- **Why IDEA:** the technical form (`.exe` vs. hardened script vs. shim) is a genuine design choice for Triangle; the operator has stated the *goal* (`Gepetto.exe`, starts everywhere) but not fixed the *means*.
- **Not in scope:** multi-device-aware start / device identity / per-device orchestration (→ BL-036 Stufe 3); dependency lock workflow (BL-081).
- **Cross-link:** **BL-036** (Stufe 3 hard-depends on this bootstrapper); **BL-062 AP-3.5d** (the launcher bug that triggered this BL); **BL-081** (dependency lock — adjacent infra hygiene).
- **Andock (BL-062 AP-7, 2026-07-03) — empty-string ENV override semantics:** `config/loader.py` reads ENV overrides inconsistently: the merge (`:217`) treats `GEPETTO_SPARK_ENDPOINT=""` as a *set* override (`env_value is not None` → `spark.endpoint=""`), while `spark_endpoint_is_defaulted` treats empty-string ENV as *no* override (truthiness). Consequence: an empty endpoint ENV (real case: a start script exporting an unset var → `""`, or a `.env` line with no value) silently sets `spark.endpoint=""` — Spark unreachable — **without firing the defaulted-warning**. Same silent-failure class this BL exists to kill; belongs here because BL-085 rebuilds the `load_config` + `spark_defaulted_warning` + ENV-export surface into a shared Python entrypoint, so the convention is decided once, in the layer that owns it. **Decision (operator + Triangle, 2026-07-03):** empty or whitespace-only ENV value = **unset**, uniform across **all** `GEPETTO_*` runtime-config overrides (not just the Spark endpoint); a set-but-empty override is ignored **and warned**. No ad-hoc truthiness — both merge and warn read ENV through **one central helper** (`read_env_override()`), the single source of ENV-read semantics (same "one validation source" discipline as `is_valid_binding_value`). **Acceptance:** (a) `GEPETTO_SPARK_ENDPOINT=""` must NOT set `spark.endpoint=""` — it falls through to the default; (b) a set-but-empty `GEPETTO_*` override emits a warning; (c) the same empty=unset semantics apply to every `GEPETTO_*` override, via the shared helper. **Scope caveat:** if BL-085 slips far enough that the live AP-3.5d warning starts producing *actively wrong* warnings before BL-085 runs, split this into a standalone config fix rather than waiting.

---

### BL-086 — Governance value-set enumization (approval_mode / approval_outcome / requested_path_kind)

**Type:** `FEAT` | **Module:** `EC` | **Component:** `S1` | **Scope:** `CROSS` | **Size:** `S` | **Maturity:** `IDEA` | **Last verified:** 2026-07-03

- **Genesis / trigger (2026-07-03):** Surfaced during BL-062 AP-5. The `GovernanceWrapper` DTO typed the field *list* (SSoT via `field_names()`), but the field *values* — `approval_mode`, `approval_outcome`, `requested_path_kind` — stayed `Optional[str]` because no enums exist for them today and enumizing balloons across ~10 bare-string construction sites in `access_service.py` (`approval_mode="none"`, `approval_outcome="denied"`, …) plus downstream string comparisons. Deliberately deferred out of AP-5 (the typed field-list was the core gain); this is the remaining half.
- **Goal:** enumize the three governance value-sets so the DTO is typed end-to-end (values, not just field names) — the §0 "no stringly-typed" discipline applied to the last governance-vocabulary holdout.
- **Scope:** define enums for the three value-sets (membership from a quick IST of the live strings); migrate `access_service.py` construction sites + downstream comparisons; DTO consumes the enums.
- **Dependencies:** builds on BL-062's `GovernanceWrapper` DTO (done). No hard deps.
- **Affected (preliminary):** `EC/contracts/governance_diagnostics.py` (DTO field types), `EC/file_service/access_service.py` (`AccessDecision` construction), downstream comparison sites.
- **Why IDEA:** mechanical but multi-site + downstream comparisons (>1 AP, so not a BL-062 AP-7 closeout item); exact enum membership needs a short IST of the live string values.

---

### BL-087 — ChatGPT Desktop integration via MCP/HTTP tunnel (adapter/tool split + capability store)

**Type:** `NEW` | **Module:** `EC` | **Component:** `S1` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-07-03

- **Genesis / trigger (2026-07-03):** Operator-planned next major step after BL-062. Adding ChatGPT Desktop as a second external client (Queen) requires **separating the MCP adapter from the tools** and opening a **Tool Capability Store**, so the current `claude_desktop` adapter stays Claude-specific and tools are shared across clients.
- **Goal:** integrate ChatGPT Desktop over an MCP/HTTP tunnel as a governed external client, on the identity/topology foundation BL-062 established.
- **Andock (BL-062 AP-4, load-bearing):** AP-4 currently makes **external-over-HTTP → denied** (externals reach S1 via MCP-stdio today, IP-less/spawn-anchored). A real network-external over a tunnel re-activates the **HTTP path** — Layer-1 `ip_allowlist` pre-filter + Layer-2 `validate_client_id_for_ip` + the `process_anchor` check. This BL must re-open that denial and define the HTTP-external auth path (IP **and** anchor). `client_kind=external` + the `process_anchor` model from BL-062 are the foundation; do not re-solve identity here — consume it.
- **Scope:** adapter/tool split; Tool Capability Store; the HTTP-tunnel transport; the external-over-HTTP auth path (re-open the AP-4 denial).
- **Andock (BL-062 AP-6, live 2026-07-03) — external_2 already migrated:** the cutover moved `external_2` from `ip_allowlist ::1` to `process_anchor` with DB `binding_value = chatgpt-01` (in `client_bindings` and `client_topology.local.json`). external_2 is **dormant** — no adapter presents that anchor yet, so it stays denied until this BL provisions ChatGPT. **This BL must set the ChatGPT adapter's `ACCESS_ADAPTER_ANCHOR` to exactly `chatgpt-01`** (or re-set both the DB binding and the adapter env to a new matched value in one step). Do not leave the DB `chatgpt-01` orphaned.
- **Dependencies:** builds on **BL-062** (identity/topology, `process_anchor`, the two-gate resolver). Soft-touches the durable value channel (BL-062 AP-3.5) for the new external's binding.
- **Affected (preliminary):** `EC/file_service/adapters/` (adapter/tool split), a new capability-store module, `http_common.py`/`http_adapter.py` (re-open external HTTP auth), governance provisioning for the new external client.
- **Why IDEA:** strategic + multi-part; the architecture (adapter/tool split + capability store + tunnel transport) is an open design for Triangle.

---

### BL-088 — Governance seed reduction to internal_0 singleton (+ test-fabric on-demand client creation)

**Type:** `REF` | **Module:** `MK` | **Component:** `—` | **Scope:** `CROSS` | **Size:** `M` | **Maturity:** `IDEA` | **Last verified:** 2026-07-03

- **Genesis / trigger (2026-07-03):** Deferred out of BL-062 AP-7 (findings collector) — exceeds one AP. AP-3.5 established that the durable roster comes from `client_topology.local.json` + `authz_manifest.json`, so the migration seed only needs the **`internal_0` bootstrap singleton**; the other 6 legacy slots in `001_all_slots.sql` are redundant (AP-3.5 IST: external_3/internal_1/internal_3 zero refs; external_1/2 config+baseline only; internal_2 via topology). The seed is a leftover of the pre-AP-3.5 hardcoded 7-slot world.
- **Goal:** Reduce the governance migration seed to the `internal_0` bootstrap singleton, so the seed reflects the post-AP-3.5 truth (bootstrap-only; full roster restored from the machine-local topology file + git-durable manifest).
- **Why > one AP (the real work):** the reduction is trivial; the **test fabric is the cost.** AP-7 grep: **33 files** build on the 7-slot seed via `make_test_governance_db`. Reducing the seed to 1 row means every fixture doing `SlotActivation(slot="external_1"/"internal_2"/…) → set_display_name` hits `_require_existing_client` → "unknown client" (row gone). **Prerequisite:** `testing.py make_test_governance_db` must `create_client` the needed non-bootstrap slots **on demand** instead of relying on seeded rows; then audit ~15 consuming test files + rewrite the explicit "seven rows"/all-7-slots membership tests (`test_persistence_integration`, `test_cli`, `test_store`, `test_baseline_export`, `test_testing`).
- **Not a correctness fix — an optimization:** reconstructability is **unaffected** by deferring. The current chain (migrate → seed(7) → apply-topology → registry) already works and was live-proven in BL-062 AP-6; the topology file + manifest already restore the full roster. Shrinking the seed removes redundancy, it does not fix a broken path. **No urgency.**
- **Scope:** (1) `make_test_governance_db` fabric change (on-demand `create_client` for non-bootstrap slots); (2) reduce `Gepetto/MK/governance/migrations/001_all_slots.sql` (or the seed it drives) to `internal_0`; (3) audit + fix the ~15 consuming test files; (4) rewrite the seed-membership tests to assert the new bootstrap-singleton shape.
- **Dependencies:** **BL-062 merged** (the topology-file + manifest roster mechanism this relies on). No other hard deps.
- **Affected (preliminary):** `Gepetto/MK/governance/testing.py` (fabric), `Gepetto/MK/governance/migrations/001_all_slots.sql` (or seed), ~15 test files across `Gepetto/MK/governance/tests`, `Gepetto/EC/file_service/tests`, `Gepetto/M2` that consume `make_test_governance_db`.
- **Why IDEA:** the fabric-change design (how `make_test_governance_db` provisions non-bootstrap slots on demand — explicit slot list per test? auto-detect from assertions?) is the open question; mechanical once decided.
- **Cross-link:** **BL-062** (parent — the identity/topology rebuild that made the 7-slot seed redundant).
