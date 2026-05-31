# Gepetto OS — Backlog Master

**Version:** v0.62.0  
**Date:** 2026-05-25  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)



---

## 0. Document Rules

- Single source of truth for all backlog items.
- Master.md Section 6 retains only: Current Phase, Branch, Last Completed, Blockers.
- Items leave this document only by: promotion to WP (→ Strategic Plan) or deletion.
- Done items are removed, not archived.
- Tables > Prose. If it's not scannable → fix it.
- Every item MUST have a Detail Card (Section 3). A row without card = incomplete.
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

*(empty)*

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-026 | System prompt / bootstrap visible + editable in UI | EC | UI | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |

### Cluster D — Spark Housekeeping

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-018 | NVIDIA bugreport: Scout+rc7 MoE deadlock SM121 | SPARK | — | BUG | LOCAL | S | INSUFFICIENT | 2026-03-20 |
| BL-019 | Phi-4-reasoning-plus: vLLM model handle + reasoning timeout | SPARK | — | BUG | LOCAL | M | INSUFFICIENT | 2026-04-17 |
| BL-020 | Consolidate model caches (two cache dirs) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-021 | Clean old containers (vLLM 26.01, TRT rc2) | SPARK | — | OPS | LOCAL | S | INSUFFICIENT | 2026-03-24 |
| BL-039 | Automated LLM container update checks | SPARK | Agent | FEAT | LOCAL | M | IDEA | 2026-03-24 |

### Cluster E — Architecture Evolution (Triangle Review)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-001 | Epoptis: Observer subsystem (telemetry, audit, anomaly) | EPOPTIS | — | NEW | ARCH | XL | INSUFFICIENT | 2026-03-24 |
| BL-014 | CORDIS rebuild (dialectical knowledge base) | CORDIS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-029 | Domain restructuring: EC Router→M2, Spark Agent→EC? | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router streaming (reduced scope — discovery + direct connect absorbed by BL-046) | EC | S2 | RESEARCH | ARCH | L | IDEA | 2026-04-20 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-052 | Phase 4.1.1 Reactivation: Profile + Runtime Refresh | CROSS | — | OPS | CROSS | L | IDEA | 2026-04-29 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-054 | Database Resilience & Recovery Strategy | INFRA | — | SPIKE | CROSS | M | IDEA | 2026-05-01 |
| BL-055 | Registry Seed / Reconstructability | EC | S0 | NEW | CROSS | M | IDEA | 2026-05-01 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |
| BL-065 | Test-Suite Plausibility & Sinnhaftigkeits-Audit | CROSS | — | RESEARCH | CROSS | M | IDEA | 2026-05-13 |
| BL-069 | Gepetto MCP Tooling Adapter Audit & Optimization (gepetto-access + HTTP-Adapter) | INFRA | — | RESEARCH | CROSS | M | IDEA | 2026-05-24 |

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
| BL-05V | `GovernanceTooling`-Aufteilung (separate Repository-Klassen für MK-Schreibflächen) | MK | — | REF | LOCAL | M | IDEA | 2026-05-02 |
| BL-05W | Session-Store Hygiene & Triage-Sammler (post-BL-05X Findings) | M2 | — | REF | LOCAL | M | IDEA | 2026-05-23 |
| BL-05Z | Response Vocabulary Consolidation (AccessDecision ∪ OperationResult ∪ file_ops) | EC + M2 | S1 | ARCH | CROSS | M | IDEA | 2026-05-24 |
| BL-060 | PathResolver — I/O-Komponenten Workspace-stateless | EC | S1 | REF | CROSS | M | IDEA | 2026-05-08 |
| BL-062 | Identity, Trust & Client Topology (+ Schema-Hygiene) | EC + MK | S1+MK | ARCH | CROSS | L | IDEA | 2026-05-28 |
| BL-063 | Correlation ID Discipline (Cross-Service Tracing) | EC + M2 | ALL | ARCH | CROSS | M | IDEA | 2026-05-08 |
| BL-064 | M² /execute Response Contract | M2 | — | REF | CROSS | M | IDEA | 2026-05-08 |
| BL-070 | HTTP-Adapter Routing-Konsolidierung in M² Hub (sync on BL-058, incl. Worker-Authz-Endpoint + Action-Registry) | EC + M2 | S1+M2 | ARCH | CROSS | L | IDEA | 2026-05-25 |
| BL-071 | OperationRouter Execution-Pfad-Unifizierung (auto-approve + pending durch einen WriteExecutor-Pfad) | M2 | M2 | REF | LOCAL | M | IDEA | 2026-05-28 |
| BL-072 | Post-BL-070 Architecture Consolidation (Router-Split + Approval-Workflow Unification) | M2 + EC | M2 | ARCH | CROSS | L | IDEA | 2026-05-28 |

---

## 3. Detail Cards

### BL-019 — Phi-4-reasoning-plus: vLLM model handle + reasoning timeout

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-04-17

- **Original Issue:** fp8 kv-cache produces garbage on vLLM. **Resolved:** Root cause was wrong model variant — `nvidia/Phi-4-reasoning-plus-FP4` is TRT-only, nicht für vLLM. NVIDIA Playbook hatte den Handle selbst falsch dokumentiert (Forum-Korrektur bestätigt). vLLM-Profil auf `nvidia/Phi-4-reasoning-plus-NVFP4` umgestellt.
- **Verbleibendes Problem:** Phi-4-reasoning-plus denkt exzessiv lang (17+ Minuten für einfache Chat-Anfragen). S2 Router Upstream-Timeout (504) bevor Antwort kommt. Betrifft sowohl vLLM (NVFP4) als auch TRT (FP4).
- **Root Cause:** Phi-4-reasoning-plus erzeugt ~50% mehr Tokens als Phi-4-reasoning (laut Microsoft). Ohne `max_tokens`-Begrenzung und ohne `</think>`-Handling auf Client-Seite sind die Reasoning-Ketten praktisch endlos.
- **Empfohlene Maßnahmen (aus Research):**
  - `max_tokens` auf 1024–2048 begrenzen
  - Kein `--reasoning-parser` verwenden (kein Phi-4-Parser in vLLM vorhanden)
  - `<think>` als normalen Text behandeln, clientseitig trennen
  - Optional: Stop-Sequence `</think>` setzen
  - System-Prompt mit klarer Thought/Solution-Trennung (Microsoft-Muster)
- **Betroffene Profile:** `vllm-phi4-fp4` (jetzt NVFP4), `trt-phi4-fp4`
- **Verdict:** conditional (excessive reasoning time, requires max_tokens limits)
- **Why INSUFFICIENT:** Fix erfordert Änderungen an S2 Router (Timeout-Erhöhung oder Streaming), Worker-System-Prompt, und ggf. UI (Think-Block-Darstellung). Konzeptentscheidung nötig.

---

### BL-020 — Consolidate model caches

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Which directories? Need Spark filesystem inspection.

---

### BL-021 — Clean old containers

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24

- **Why INSUFFICIENT:** Need cross-check Registry DB + profile scripts against container images.

---

### BL-026 — System prompt / bootstrap visible + editable in UI

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Goal:** Operator can view/modify Worker system prompt from Workbench UI. Governance question: should operators override MK instructions?
- **Constraint (Triangle 2026-04-12):** Only context *additions* to system prompt, never MK-core-prompt replacement. Operator must not bypass `worker_governance.yaml` security directives.
- **Deferred:** Will be addressed as part of the broader LLM Memory Handling concept. Not a standalone UI feature.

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
  - **BL-051 fully merged** (Pflicht): AP-10.5c Frontend muss Multi-Client-strukturiert ready sein, AP-11/AP-12 Cleanup muss durch sein. Ohne BL-051-Closure wird Backend-Refactor in BL-036 von altem Code-Ballast belastet.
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

### BL-05V — `GovernanceTooling`-Aufteilung (separate Repository-Klassen für MK-Schreibflächen)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-02

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.8.2-Patch (2026-05-02 Operator-Plausibilitäts-Lauf).
- **Background:** BL-051 v0.8.1 plante mechanische Repository-Surface-Trennung in MK über neue Klasse `ClientGovernanceStore` (Triangle Pass 2 Resolution: ChatGPT-Punkt-3 + DeepSeek-Punkt-2c). v0.8.2-Patch (Operator-Resolution 2026-05-02) hat diese Trennung in MK auf Import-Guard reduziert: `GovernanceTooling` bleibt einzige MK-Schreibfläche, S2 wird mechanisch via Import-Guard-Test ferngehalten. Begründung: keine konkreten neuen Konsumenten in BL-051; im Solo-Operator-Kontext liefert Import-Guard gleichwertige Sicherheit ohne Klassen-Mehrkosten. EC Registry-Trennung (`RuntimeLifecycleStore` als eigene Klasse) bleibt mechanisch wie geplant.
- **Question:** Wann (wenn überhaupt) wird die mechanische Aufteilung von `GovernanceTooling` in mehrere Repository-Klassen tatsächlich nötig?
- **Trigger-Bedingungen für Aktivierung (mindestens eine):**
  - **(a) Mehrere konkurrierende Schreibflächen:** Ein neuer EC- oder M²-Konsument muss MK-Daten schreiben, der semantisch klar getrennt von S1/Ops ist (z.B. ein Spark-Agent-getriebener Auto-Provisioning-Pfad).
  - **(b) `GovernanceTooling` zu fett:** Datei überschreitet ~600 Zeilen oder hat mehr als ~10 Schreibmethoden — das Refactor-Trigger-Limit nach `master.md` §2 (1000 Zeilen ist die formale Grenze, aber MK-Tooling als zentrale Sicherheits-Surface verdient strengere Disziplin).
  - **(c) Multi-User-Konzept aktiviert:** Wenn aus Solo-Operator-Setup ein Multi-User-System wird, ist Klassen-Trennung als zusätzliche Sicherungsschicht angezeigt (Veto-Dokumentation §8.11 erwähnt diesen Fall explizit als Anlass für eigenes Konzept).
  - **(d) Triangle Review eines Folge-BLs fordert es:** Wenn ChatGPT/DeepSeek/Gemini bei einem konkreten Folge-Konzept die Aufweichung als Risiko markieren und einen konkreten Konsumenten-Anlass aufzeigen.
- **Two outcomes possible:**
  - **(a) Aktivierung:** Eine oder mehrere Trigger-Bedingungen erfüllt. Aufteilung in `ClientGovernanceStore` (Trust + Workspace-Boundary) + ggf. `MigrationTooling` (`migrate_from_yaml` und Migrations-Helfer). Aufwand laut v0.8.2-Erwägung: 6–8h über 1–2 Sessions, berührt 8 Import-Sites (3 Produktion + 5 Tests), inklusive Tests-Refactor und Methoden-Kapselung-Tests.
  - **(b) Permanent ge-veto-t:** Keine Trigger-Bedingung erfüllt nach 12+ Monaten. Item wird aus dem Backlog gelöscht (gemäß Retirement-Rule). Import-Guard bleibt als primärer Schutz.
- **Affected Files (preliminary, falls Aktivierung):**
  - NEU: `Gepetto/MK/governance/governance_store.py` (oder als Sub-Modul) — `ClientGovernanceStore`
  - NEU (optional): `Gepetto/MK/governance/migration_tooling.py` — `MigrationTooling` mit `migrate_from_yaml`
  - EDIT: `Gepetto/MK/governance/tooling.py` — schrumpft auf bestehende Trust-Schreiber, oder wird ganz retired
  - EDIT: `Gepetto/MK/governance/cli.py` — 7 Subcommands neu verdrahtet auf neue Klassen-Surface
  - EDIT: `Gepetto/MK/governance/testing.py` — `SlotActivation`-Mechanik anpassen
  - EDIT (3 Produktion): `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` (1 Aufruf-Site)
  - EDIT (5 Tests): `test_tooling.py` (~30 Stellen), `test_client_settings.py`, `test_http_adapter.py`, `test_mcp_governance.py`, `test_cli.py`, `test_yaml_migration.py`
  - NEU: Methoden-Kapselung-Tests pro neue Klasse, Import-Guard-Tests für neue Klassen
- **Why this is its own BL:** Aufwand 6–8h pro Aktivierung, berührt 8+ Files, betrifft Test-Refactor in S1- und MK-Tests. Wäre zu groß für einen In-Flight-AP. Kann nur mit klarem Trigger-Anlass produktiv ausgeführt werden — vorausschauende Aufteilung ohne Konsumenten ist YAGNI.
- **Not in scope:**
  - Mechanische Repository-Surface-Trennung in EC Registry (das ist BL-051 AP-2 Scope, mit eigener Klasse `RuntimeLifecycleStore`).
  - `MKStore` (Read-Aggregat) — bleibt unberührt.
- **Dependencies:** BL-051 fully merged (damit `GovernanceTooling.set_workspace_root` als Schreib-Surface produktiv ist und dieselbe Klasse zur Aufteilung steht).

---

### BL-05W — Session-Store Hygiene & Triage-Sammler (post-BL-05X Findings)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-23

- **Trigger:** BL-05X v1.4 Pre-Implementation IST-Refresh (2026-05-23). Während der Affected-Components-Verifikation surfaced mehrere Findings, die thematisch um die M²-Identity-Stores liegen, aber größer sind als BL-05X-Beifang. Zwei davon (B1, B2) berühren denselben Code-Bereich; drei weitere (C2, C4, C5) sind unabhängige Themen mit eigener Charakteristik. BL-05W ist zunächst **Triage-Sammler** — die Frage, ob alle fünf Findings in einem Konzept landen oder weiter aufgesplittet werden, wird bei Konzept-Ausarbeitung entschieden.
- **Findings (collected, not yet triaged):**
  - **B1 — `_connect()`-Duplikation in beiden M²-Identity-Stores.** `sqlite_session_store.py:91–113` und `sqlite_session_request_store.py:83–104` sind 1:1-Kopien (identische PRAGMAs, identische Indentation, identische Connection-Mechanik). DRY-Verletzung. Nach BL-05X Persistence-Framework-Adoption sind die per-connection PRAGMAs zudem redundant (Framework setzt sie beim Bootstrap). Refactor-Ziel: PRAGMAs ins Framework heben, `_connect()` radikal kürzen (oder in eine geteilte Base-Helper).
  - **B2 — UTC/localtime-Mismatch zwischen Hub und Stores.** `confirmation_hub.py:643` benutzt `datetime.now(timezone.utc)`, `sqlite_session_request_store.py:184/220` benutzt `datetime.now()` ohne tzinfo und `'localtime'` in SQL-Datetime-Arithmetik (Zeilen 381, 421). v1.2.0-Changelog bestätigt: "Fixed timezone bug in cleanup_expired (use localtime instead of UTC)" — das war damals ein lokaler Fix, hat aber den Mix über DB-Files hinweg zementiert. Triangle-Frage: Soll Gepetto repo-weit auf UTC vereinheitlicht werden, was passiert mit Altdaten in `executed_requests`-Log, akzeptieren wir dass cleanup-Logik im Switch-Moment leicht anders zählt?
  - **C2 — `print()` in Produktiv-`__init__` statt strukturiertem Logger.** `access_service.py:308–311` benutzt `print(f"[AccessService] Startup: cleaned ...")` in produktivem Init-Code. Repo-weite Sondierung steht aus — vermutlich gibt es mehr Stellen. Eigenständiger Sweep nötig: Klassifizierung (Debug / Status / Error / CLI-Output), Logger-Pattern (gibt es Repo-Konvention?), mechanische Umsetzung.
  - **C4 — Toter `'expired'`-Status im `SessionData` CHECK-Constraint.** `sqlite_session_store.py:50` deklariert `CHECK(status IN ('active', 'expired', 'terminated'))`, aber `cleanup_expired` (Zeile 198–204) macht hartes `DELETE` statt `UPDATE status='expired'`. Status ist im Code unerreichbar, im Schema dokumentiert — Schema-Lüge. Entscheidung: Soft-Delete (`UPDATE status='expired'` + konsumierende Queries prüfen) oder Hard-Delete (CHECK-Constraint auf `'active' | 'terminated'` schrumpfen). Hat Audit-Implikationen.
  - **C5 — File-Header-Changelog-Pflege — retire oder weiterpflegen?** `sqlite_session_request_store.py:7–11` hat Header-Changelog von Januar 2025; File wurde seitdem mehrfach durch BLs angefasst ohne Changelog-Update. Vermutlich repo-weit ähnliches Bild. Strategische Frage: User-Memory-Linie ist klar ("history lives in git", "no historical BL references in fact sheets") — ist File-Header-Changelog die nächste konsequente Stufe (retiren) oder bleibt sie? Falls retiren: repo-weiter Grep + mechanisches Entfernen.
- **Why one BL, not five:**
  - **B1+B2 belong together** — beide berühren die zwei `sqlite_session_*_store.py` Files, beide ändern `_connect()` und/oder Datetime-Handling. Splitting würde künstliche Schnitte ins gleiche Code-Territorium machen.
  - **C2, C4, C5 are separable** — jeweils eigene Charakteristik (repo-weiter Sweep / Schema-Frage / Strategie-Frage). Bei Konzept-Ausarbeitung wahrscheinlich Splitting in eigene BLs (BL-069 "Logging Discipline Sweep" für C2, BL-070 "Header Changelog Retirement" falls C5-Entscheidung dafür).
  - **BL-05W bündelt sie**, damit nichts vergessen geht. Triage findet im Konzept-Step statt, nicht im Backlog-Eintrag.
- **Affected Files (preliminary):**
  - `Gepetto/M2/identity/stores/sqlite_session_store.py` (B1, C4)
  - `Gepetto/M2/identity/stores/sqlite_session_request_store.py` (B1, B2, C5)
  - `Gepetto/M2/flow/confirmation_hub.py` (B2 — wenn UTC repo-weit vereinheitlicht wird, ist Hub mit-Konsument)
  - `Gepetto/EC/file_service/access_service.py` (C2)
  - **Repo-weit (falls C2 / C5 als Sweep umgesetzt):** unbekannte Anzahl Files, AP-1 muss sondieren.
- **Triangle-Review-Pflicht:** **JA**, mindestens für B2 (UTC/localtime hat Migrations-Implikationen) und C5 (strategische Entscheidung mit Repo-Wirkung). B1, C2, C4 sind technisch klar genug für σ-pivot-mechanische Umsetzung, profitieren aber von Triangle-Sichtkontrolle wenn sie im selben Konzept-Bundle landen.
- **Sequence position relative to BL-05X:** **Nach BL-05X.** B1 berührt die PRAGMAs, die BL-05X-AP-2 nicht antastet (Konzept v1.4 §4 dokumentiert das explizit als "BL-05W's territory"). BL-05X-Closure liefert außerdem das Persistence-Framework-Fundament, gegen das B1 sauberer arbeiten kann. B2 ist orthogonal zu BL-05X (Datetime-Semantik), Reihenfolge inhaltlich egal — aber operativ einfacher nach BL-05X (eine Migration nach der anderen).
- **Estimated Aufwand:** M, mit Risiko zu L falls C2 / C5 als repo-weite Sweeps zum aktuellen Konzept hinzukommen. Gehört explizit in Phase B (architektonisch wegen B2-Triangle), nicht Phase A.
- **Why IDEA:** Triage-Entscheidung steht aus (alles ein Konzept vs. Aufsplittung), B2-Triangle-Fragen sind nicht beantwortet, C5 ist strategische Entscheidung, repo-weite Sondierung für C2 + C5 fehlt.
- **Dependencies:** BL-05X merged.
- **Not in scope (already covered by BL-05X):**
  - `_init_db()`-Neutralisierung in den beiden Stores (BL-05X-AP-2).
  - f-string SQL → Parameter in `cleanup_expired` / `cleanup_old_executed` (BL-05X-AP-1 Beifang).
  - `access_service.py` Header-Summary "audit logging" raus (BL-05X-AP-1 Beifang).

---

### BL-05Z — Response Vocabulary Consolidation (AccessDecision ∪ OperationResult ∪ file_ops)

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-24

- **Trigger:** BL-05Y AP-3 entry analysis 2026-05-24. Beim Plan, den MCP-Write-Poll-Pfad auf `OperationResult.as_dict()` umzustellen, surfaced eine Architektur-Asymmetrie größer als BL-05Y-Scope: MCP-Tool-Responses tragen heute **drei distinkte Response-Vokabulare** unter überladenen Wire-Keys. Aus Client-Sicht ist jede Tool-Antwort dieselbe logische Frage ("was ist mit meinem Request passiert?"); die drei internen Sprachen reflektieren Implementations-Nähte, nicht Client-Semantik. BL-05Y AP-3 macht die Asymmetrie am Wire sichtbar (separater `outcome`-Key für Hub-Domain); BL-05Z konsolidiert.
- **The three vocabularies today:**

| Source | Axis | Examples |
|---|---|---|
| `AccessDecision.status` (sync gatekeeper) | Permission | `allow`, `denied`, `session_required`, `pending_confirmation` |
| `OperationResult.outcome` (async Hub) | Domain | `executed`, `rejected`, `expired`, `failed`, `pending`, `approved` |
| `file_ops`/`write_executor` (post-exec) | Filesystem | `success`, `error` |

- **Goal:** Ein einheitliches Response-Vokabular Hub-seitig. Alle Adapter (MCP, HTTP, künftig gRPC/WebSocket) konsumieren *dieselbe* Shape und übersetzen nur protokoll-spezifisch. Eliminiert Outcome-Knowledge-Duplikation über Adapter hinweg (selbes Ziel wie BL-05Y, aber für die Pre-Approval / Read-Path-Achse, die BL-05Y bewusst ausgespart hat).
- **Architectural shape (preliminary, Concept-Triangle decides):**
  - **Option A:** `OperationOutcome` Literal erweitern um Permission-Axis-Werte (`allow`, `denied`, `session_required`). Ein Vokabular. Klar, aber das Hub-Domain-Konzept verwässert (`allow` ist keine Hub-Operation).
  - **Option B:** Neuer Union-Type `SystemResponse = OperationResult | AccessOutcome`, beide tragen die 6 Diagnose-Felder, beide haben `as_dict()`. Adapter konsumieren via Duck-Typing (vorbereitet durch BL-05Y AP-3 `diagnostics_dict`-Generalisierung). Zwei Klassen, aber gleiche Wire-Shape.
  - **Option C:** Neue Wrapper-Klasse `ToolResponse` hält entweder eine `AccessDecision` oder ein `OperationResult` und exponiert eine einheitliche `as_dict()`-API. Translation-Layer als eigene Klasse.
  - Triangle-Pflicht: ja, da fundamentale Vokabular-Entscheidung mit Wirkung auf jeden Tool-Call-Response-Boundary.
- **Affected Files (preliminary):**
  - `Gepetto/M2/flow/operation_result.py` (Vokabular-Erweiterung oder neue Wrapper-Klasse)
  - `Gepetto/EC/file_service/access_service.py` (~15 `AccessDecision`-Konstruktor-Sites, Return-Type von `check_access` umstellen)
  - `Gepetto/EC/file_service/adapters/http_common.py` (`decision_to_http` → unified `result_to_http`)
  - `Gepetto/EC/file_service/adapters/mcp_adapter.py` (Read-Path-`handle_*`-Methoden konsumieren neuen Type; Write-Path schon durch BL-05Y AP-3 auf neue Shape)
  - `Gepetto/EC/file_service/adapters/http_endpoints_*.py` (8+ Files, mechanische Konsumenten)
  - Tests: `test_mcp_governance.py`, `test_mcp_edit.py`, `test_mcp_delete.py`, `test_http_adapter.py`, `test_workspace_root_per_client.py` (~50 Asserts)
- **What BL-05Y AP-3 already prepared:**
  - Separate Wire-Keys (`status` für AccessDecision/file_ops, `outcome` für OperationResult) — Asymmetrie am Wire sichtbar gemacht
  - `diagnostics_dict()` Duck-typed — Diagnose-Extraktion entkoppelt von Response-Vokabular
  - `OperationResult.as_dict()` als Adapter-Konsum-Pattern etabliert
  - `_response_with_diagnostics` Override-Mechanik entfernt
- **Open questions for Concept phase:**
  - Welche Option (A/B/C oder andere) für die Vereinigung? Triangle.
  - Wo lebt die Translation? Hub-seitig oder Adapter-seitig? (Hub-seitig konsolidiert mehr, Adapter-seitig erhalt die heutige Trennung der Verantwortlichkeiten.)
  - Bleibt das Wire-Format flach (alle Felder top-level) oder nested (`{vocabulary: "...", response: {...}}`)?
  - Wie wird die Migration durchgeführt — Big-Bang oder per-Adapter (HTTP zuerst, MCP danach)?
- **Estimated Aufwand:** M (geschnitten in 6-8 APs, mit AP-0 Concept + Triangle-Pass am Anfang).
- **Why IDEA:** Concept- und Triangle-Pass stehen aus. Drei defensible Vereinigungs-Optionen, Migrations-Strategie offen.
- **Dependencies:** **BL-05Y merged.** BL-05Z baut direkt auf BL-05Y-Closure auf und nutzt die in BL-05Y vorbereiteten Mechanismen (separate Wire-Keys, Duck-typed diagnostics_dict, OperationResult-Adapter-Konsum-Pattern). Sequence: BL-05Y → BL-05Z (Phase A: A1 → A2).
- **Not in scope:**
  - Reaktion auf neue Vokabular-Klassen außerhalb der Tool-Response-Achse (Audit-Events, Telemetry — die haben eigene Vokabulare und sind separate Architektur-Themen).
  - HTTP-Status-Code-Mapping-Änderungen über das hinaus, was Vokabular-Konsolidierung nötig macht (BL-05Y hat TQ-2 dort schon entschieden).
  - Wire-Protokoll-Wechsel (kein Umstieg auf JSON-RPC, gRPC, etc. — nur Vokabular-Konsolidierung im bestehenden MCP/HTTP-Wire-Format).

---

### BL-060 — PathResolver — I/O-Komponenten Workspace-stateless

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-11d Pre-Build Code-Survey 2026-05-08. AP-11d retired die operative Workspace-Achse (Endpoint-Router `/ops/workspace/*`, tote Methoden `apply_workspace_root_change`/`_update_workspace_root_in_config`/`_is_within_workspace`/`get_workspace_root`). Aber: `self.workspace_root` als Service-Attribut bleibt als Bootstrap-Anker für `FileOperations`, `WriteExecutor`, `ConfirmationHub`, weil diese Komponenten heute single-instance sind und beim Service-Start ein `workspace_root`-Konstruktor-Argument verlangen. service.yaml `workspace.root` und `GEPETTO_WORKSPACE_ROOT` ENV bleiben deshalb als Bootstrap-Quelle. Konzeptionell schwach: BL-051 §2.7 S3 sagt "per-Client-Root IST die Boundary", aber auf der I/O-Ausführungsebene gibt es noch einen globalen Workspace-Begriff.
- **Goal:** Zentrale `PathResolver`-Komponente macht `(client_id, requested_path) → AbsolutePath | RejectionReason`. `check_access` ruft `PathResolver` auf statt selbst Pfad-Resolution zu machen. `FileOperations`/`WriteExecutor`/`ConfirmationHub` werden Workspace-stateless — sie nehmen nur absolute Pfade, kein `workspace_root`-Konstruktor-Argument mehr. `self.workspace_root`, service.yaml `workspace.root`, `GEPETTO_WORKSPACE_ROOT` ENV final retired.
- **Why this is its own BL:** Architektur-Entscheidung über Komponenten-Vertrag (I/O-Komponenten kennen keinen Workspace mehr). Triangle-Review-Pflicht. Nicht in BL-051 hineinquetschen, weil AP-11/12 Aufräum- und Closure-Phase ist und dieser Refactor eigene Concept-Schreibung plus Test-Surface-Anpassung erfordert.
- **Affected Files (preliminary):**
  - NEW: `Gepetto/EC/file_service/path_resolver.py` (zentrale Komponente)
  - EDIT: `Gepetto/EC/file_service/access_service.py` (`self.workspace_root` weg, `_is_within_client_root` in `PathResolver` migriert, `check_access` Step 0b umgestellt)
  - EDIT: `Gepetto/EC/file_service/file_ops.py` (Konstruktor-Signatur ohne `workspace_root`)
  - EDIT: `Gepetto/EC/file_service/write_executor.py` (analog)
  - EDIT: `Gepetto/EC/file_service/confirmation_hub.py` (`workspace_root`-Attribut weg)
  - EDIT: `Gepetto/config/loader.py` (`GEPETTO_WORKSPACE_ROOT` ENV-Mapping weg)
  - DELETE: `workspace.root`-Field aus `service.yaml.example` und `service.yaml.template`
  - EDIT: Tests in `test_granular_actions.py`, `conftest.py`, weitere File-Service-Tests (ENV-Fixture-Cleanup)
- **Estimated effort:** M. Triangle-Review-Pflicht (Architektur-Entscheidung). Code-Änderung vergleichbar mit AP-11a oder AP-11c, aber zusätzliche Concept-Phase davor.
- **Not in scope:**
  - Änderung am per-Client-Workspace-Modell selbst (`governance.db.clients.workspace_root` bleibt unverändert).
  - Pfad-Resolution-Caching oder Performance-Optimierung (eigenes BL falls nötig).
- **Dependencies:** **BL-051 fully merged.** Verlangt insbesondere AP-11d-Closure (operative Achse retired) und AP-12/13/14-Closure (Process-Doc v2.0 plus Live-Smoke), damit der IST-Stand sauber definiert ist gegen den BL-060 ansetzt.

---

### BL-064 — M² /execute Response Contract

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen 2026-05-08 bei BL-061 Pre-Build IST-Lese. Original-BL-061-Scope umfasste auch `ExecuteResponseDTO`; während Code-Lese in `Gepetto/M2/service.py` zeigte sich, dass `/execute` keine einheitliche Response-Form hat: drei Erfolgs-Varianten (S5-Worker via `forward_to_s5`, S2-Heavy-Chat via `normalize_s2_response`, Ollama-Pass-Through via `normalize_s2_response`), vier Error-Codes (`missing_model_id` 400, `model_not_found` 404, `registry_unavailable` 503, `execution_routing_failed` 503/400) mit nicht-uniformem Feld-Set. Zwei Helper (`forward_to_s5`, `normalize_s2_response`) leben in Cross-Service-Modulen und ihre Schemas sind nicht in M² mit-entschieden. **Erweitert 2026-05-10 (aus BL-05Y v2.0 §A.7):** absorbiert `/api/heavy/resolve-preview` Multi-Shape Discipline. Der S2-Endpoint `POST /api/heavy/resolve-preview` (`Gepetto/EC/router/api/heavy.py`) gibt heute drei distinkte Shapes zurück (Agent-OK / agent_down / agent_error) und ist damit dasselbe Discriminated-Union-Problem-Muster wie `/execute` und `/chat`. Operator-Decision OQ-B γ (BL-05Y v2.0) verschiebt diesen Endpoint aus BL-05Y in BL-064.
- **Motivation:** Anders als `/api/profiles` und `/api/worker/models` (rein M²-owned Aggregat-Reads) ist `/execute` ein Routing-Endpoint, dessen Response-Schema strukturell von S2 und S5 mitbestimmt wird. Ein `ExecuteResponseDTO` würde diese Verträge implizit fixieren, ohne dass S2/S5-Owner mit-entschieden haben. Vereinheitlichung der vier Error-Codes gehört zu Verhalten, nicht zu reinem REF.
- **Goal:** Concept-Pass + Triangle-Review für ein Response-Vertrags-Modell, das (a) Erfolgs-Shapes von S5/S2/Ollama als diskriminierte Union abbildet, (b) Error-Shapes vereinheitlicht (uniformes `error`/`reason`/`correlation_id`-Feld-Set), (c) keine S2/S5-Internals leakt, (d) `correlation_id` durchgängig macht (Synergie mit BL-063), **(e) Discriminated-Union-Schema für `/api/heavy/resolve-preview` mitnimmt** (drei Shapes: Agent-OK, agent_down, agent_error). Implementation als zweite Phase nach Concept-Approval.
- **Risk Axis:** K (Konsistenz/Encapsulation über Service-Grenzen), R (Resilience: Error-Shape-Drift macht UI-Fehlerbehandlung brüchig).
- **Affected Files (preliminary, abhängig von Concept):**
  - NEW: `Gepetto/M2/dtos/ui/execute.py` mit `ExecuteResponseDTO` (Discriminated Union) und `ExecuteErrorDTO`
  - EDIT: `Gepetto/M2/service.py` (`/execute`-Handler vereinheitlicht, alle `JSONResponse`-Returns auf DTO-Konstrukte)
  - EDIT: ggf. `forward_to_s5`-Helper für Schema-Compliance
  - EDIT: ggf. `normalize_s2_response` für Schema-Compliance
  - **EDIT (added 2026-05-10):** `Gepetto/EC/router/api/heavy.py` `/resolve-preview`-Handler vereinheitlicht; NEW `HeavyResolvePreviewResponseDTO` als Discriminated Union in `Gepetto/EC/router/dtos/ui/runtime.py` (oder eigenes Modul)
  - NEW: Tests für alle Response-Shapes plus Error-Pfade (inkl. `/resolve-preview` drei Shapes)
- **Estimated effort:** M. Concept-Pass 1 Session, Triangle-Review 1 Session, Implementation 1–2 Sessions. Cross-Service-Vertrag rechtfertigt Triangle.
- **Why this is its own BL:** Original-BL-061-Scope war "mechanisches REF mit Pattern-Vorbild aus S1/S2". `/execute` ist kein mechanisches Refactor — Multi-Shape-Response erfordert Discriminated Union, Error-Vereinheitlichung ist Verhaltensänderung, Cross-Service-Verkettung erfordert Triangle. In ein S-Item gequetscht wäre das ein Scope-Lecker.
- **Not in scope:**
  - Änderungen an `forward_to_s5`-Bundle-Schema oder S5-Worker-Vertrag (eigenes BL).
  - Änderungen am Routing-Algorithmus (`decide_route`).
  - Streaming-Responses (BL-041).
- **Dependencies:** **BL-051 fully merged**, **BL-061 closed** (DTO-Pattern in M² etabliert, dient als Grundlage). Synergie mit **BL-063** (Correlation ID Discipline) — wenn BL-063 vor BL-064 läuft, kann der DTO `correlation_id` als Pflichtfeld führen.

---

### BL-062 — Identity, Trust & Client Topology

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-28 (Scope-Erweiterung)

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befunde S-10, S-11 in `workspace/Governance_Process.md` v2.0). Zwei verbundene Trust-Lücken im IST-Stand: **(S-10)** `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags (`governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized` — obwohl `ollama_authorized=0` heute, das ist nur Default). Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036) schickt ProArt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. **(S-11)** External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (Cursor, weitere MCP-Varianten) skaliert das Modell schlecht.
- **Background:** BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung) adressiert einen Teil davon (S1 als Single-Point-of-Audit, beide Adapter sind reine Wire-Clients), aber **nicht** die Identitäts-Authentifizierung an sich. BL-058 erzwingt, dass der Adapter über S1 geht; BL-062 erzwingt, dass der Adapter beweisen kann, **wer** er ist.
- **Goal:** BL-062 trägt **drei zusammenhängende Sub-Goals** (alle adressieren denselben Code-Bereich: `MK/governance/` + `clients`-Tabelle + Identitäts-Pfad in den Adaptern):
  - **I. Identitäts-Vertrag (S-10, S-11) — ursprünglicher Kern:** Klarer Identitäts-Vertrag pro Client. Optionen für das Concept: signierte Tokens (HMAC oder Public-Key), bestimmte Bootstrap-Mechanik für `internal_0` mit Maschinen-Bindung, Adapter-spezifische Sub-Identitäten (z.B. `external_1.adapter_id=claude_desktop_xyz`). Ohne diesen Vertrag ist die `client_id` nur eine Header-Behauptung (`X-Client-Id`), siehe BL-070 Concept §2.3.
  - **II. Topologie-Flexibilisierung — Client-Logik-Refactor (BL-070 IST, 2026-05-28):** Das 7-Slot-Universum (`external_1..3`, `internal_0..3`) ist heute Python-hartcodiert in `Gepetto.MK.governance.slots`; SQLite-CHECK auf `client_id` ist bewusst nicht gesetzt (Schema-Kommentar: "SQLite cannot ALTER CHECK constraints without a full table rebuild"). Daraus folgt heute: **keine neuen Clients zur Laufzeit ergänzbar ohne Code-Change.** Ziel: Clients müssen einfach hinzugefügt werden können (CLI/API zum Anlegen, Lifecycle anlegen/deaktivieren/löschen, Validierung über Schema/Daten statt Python-Whitelist). Hängt eng mit Sub-Goal I zusammen: dynamische Topologie ohne Identitäts-Verifikation würde die Trust-Lücke vergrößern, nicht schließen.
  - **III. Schema-Hygiene-Prinzip (BL-070 IST, 2026-05-28):** Konstitutive Discipline: **jedes Feld in `clients` muss aktive Konsumenten im Code haben**. Verifizierter Verstoß: `ollama_authorized` ist empirisch tot (0 Konsumenten Codebase-weit — komplette CRUD-Instrumentierung in Schema/Model/Store/CLI/Tests, aber kein `if client.ollama_authorized` in irgendeinem Service-Pfad). Decision: füllen oder entfernen. Zusätzlich: `CHECK (... IN (0,1))`-Constraints für die vier Authz-Flags nachrüsten (asymmetrisch zu den anderen Bool-Spalten, die alle die Constraint tragen). Plus: Bootstrap-Operator-Pfad dokumentieren (versteckter `internal_0` als einziger Default-Operator).

  Triangle-Review entscheidet pro Sub-Goal die Realisierungs-Variante. Die drei Sub-Goals dürfen in eigene APs aufgeteilt werden, müssen aber **gemeinsam concepted** werden, weil sie denselben Code-Bereich berühren und sich gegenseitig bedingen (z.B. Topologie-Flexibilisierung verschiebt das Schema, was die Hygiene-Migration mitbestimmt; Identity-Vertrag muss wissen, wie Clients angelegt werden).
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
- **Dependencies:** **BL-051 fully merged**, **BL-036 Concept ready** (Multi-Device-Design beeinflusst Identitäts-Modell), idealerweise **BL-058 abgeschlossen oder co-designed** (S1 als Single-Point-of-Audit als Voraussetzung für sinnvolle Identitäts-Verifikation).
- **Concrete IST Findings (BL-070 IST, 2026-05-28) — Belege für die drei Sub-Goals:**
  1. **(Sub-Goal III) Schema-Hygiene Authz-Flags:** `clients.{ollama,worker,governance,registry}_authorized` sind `INTEGER NOT NULL DEFAULT 0` **ohne** `CHECK (... IN (0,1))`-Constraint — asymmetrisch zu `visible_in_ui`, `allow_full_file`, `read_auto_approve`, `write_auto_approve` (alle mit Constraint). Authz-Flags akzeptieren beliebige Integer. Wird im BL-062-Concept als Schema-Migration adressiert.
  2. **(Sub-Goal III) `ollama_authorized` empirisch tot:** Codebase-weite Suche bestätigt **0 Konsumenten**: vollständig in Schema/Model (`models.py:48`)/Store (`store.py:132`)/CLI (`cli.py:153,189`)/Flag-Liste (`tooling.py:80`)/Tests instrumentiert, aber kein einziger Service-Code-Pfad prüft `client.ollama_authorized`. Im Seed ist es zudem bei keinem Slot gesetzt. Concept-Entscheidung ist binär: entweder mit operativer Bedeutung füllen (Inference-Gate konkret spezifizieren und implementieren) oder Feld entfernen (Migration removes column, Model/Store/CLI/Tests vereinfachen sich). Default-Empfehlung: entfernen, falls niemand sich an den Use-Case erinnert; Vorrats-Felder erzeugen Cognitive Load ohne Gegenwert.
  3. **(Sub-Goal I + III) Operator-Pfad post-Seed leer außer verstecktem Admin:** Post-Seed hat nur `internal_0` (Bootstrap-Admin "Gepetto_UI", `visible_in_ui=0`) `governance_authorized=1`. Alle sichtbaren Slots sind authz-blank — Operator-Identitäten entstehen erst durch explizite CLI-Edits. Vermutlich Absicht (least-privilege bootstrap), aber dokumentations-würdig und formalisierungs-würdig: in einer frischen DB kann niemand außer dem versteckten `internal_0` governance-Operationen ausführen. Identity-Vertrag (Sub-Goal I) muss das Bootstrap-Verhalten formalisieren; Topologie-Flexibilisierung (Sub-Goal II) muss klären, wie neue Operator-Identitäten erzeugt werden.

---

### BL-063 — Correlation ID Discipline

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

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

---

### BL-054 — Database Resilience & Recovery Strategy

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Motivation:** Gepetto OS now depends critically on two SQLite databases as Single-Source-of-Truth: `Gepetto/MK/governance/data/governance.db` (clients, slots, policies) and `Gepetto/EC/registry/data/registry.db` (runtime profiles, capabilities, KV-cache, sedcards). Today there is no automatic backup, no corruption detection, no recovery workflow, and no defined fail-mode. Operator unease is well-calibrated: Single-User architecture amplifies the risk because there is no second copy of the same truth running anywhere.
- **Question:** What is the right resilience and recovery strategy for these two databases? "Self-Repair" is deliberately NOT in the title — the right answer might be controlled fail-closed + manual restore from snapshot, not automated repair. SPIKE-first prevents premature commitment to a sexy-but-wrong solution.
- **Sub-questions to clarify before committing to any implementation:**
  1. **Taxonomy:** What classes of failure exist? SQLite header corruption, missing tables, schema drift (DB schema does not match expected version), data drift (rows present but invariants violated), Foreign-Key cross-DB inconsistency (registry references a non-existent client_id), missing migrations, complete file loss. Which are realistic, which are theoretical?
  2. **Detection:** How does Gepetto know a DB is corrupt? At service startup only? Continuous? On every transaction? `bootstrap.check()` covers the schema-version 6-state table but explicitly does NOT classify corruption (cf. `Gepetto/persistence/bootstrap.py` docstring).
  3. **Backup strategy:** Periodic file-snapshots? How many generations, where, rotation policy? Pre-destructive snapshots already exist in `RegistryTooling._auto_export()` (pre-import, pre-delete) but only as JSON of `runtime_instances`, not full DB. Is a `.db.bak` rotation worth the disk cost?
  4. **Recovery decision-tree:** What gets auto-repaired (if anything), what triggers fail-closed, what requires operator intervention? Granularity: per-DB, per-table, per-row?
  5. **Operator UX:** When Gepetto detects "DB corrupt at startup", what are the next 3 steps the operator sees? Restore-from-backup CLI command, diagnostic dump, escalation path?
  6. **Cross-DB integrity:** When `registry.runtime_instances.client_id` references a `governance.clients.client_id` that is missing (cross-DB FK is application-level, not SQL-enforced), is that corruption or just inconsistency? How is it surfaced and resolved?
- **Expected output of the SPIKE:** A short concept document (2–3 pages) that classifies failure modes, recommends a backup/recovery strategy with concrete cost-benefit, and produces zero or more follow-up `NEW` BL items for actual implementation. The SPIKE itself does NOT build anything.
- **Time-box:** 1–2 sessions of analysis. If the SPIKE balloons, the scope is wrong and needs re-cutting.
- **Dependencies:** None hard. Best run after BL-055 closes (Git-Tracked-Seed als Restore-Quelle macht Recovery-Pfad reproduzierbar). Could run earlier if a corruption incident occurs.
- **Why IDEA:** Resilience strategy is not a one-call decision — it touches backup discipline, operator workflow, fail-mode policy, and possibly cross-DB consistency rules. Concept design pending.
- **Not in scope (of this SPIKE):**
  - Implementation of any backup or recovery mechanism.
  - SQLite-internal corruption diagnostics tooling (this is library territory).
  - Multi-Device replication (separate concern, see BL-036).

---

### BL-055 — Registry Seed / Reconstructability

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Trigger:** Architectural gap surfaced 2026-04-30. `Gepetto/MK/governance/seeds/001_all_slots.sql` provides Git-tracked reconstructability for the seven client slots. `Gepetto/EC/registry/` has no equivalent seed mechanism — the ~22 profile rows in `registry.db` exist only in the binary database file, not in any Git-tracked artefact.
- **Implication:** If `registry.db` is lost or corrupted, today's recovery requires manual reconstruction from operator memory or from external backups (e.g. `Z_Archiv\BL-046_Slice2_Compact_backup\registry_dump.sql`, which is not a maintained artefact). The unidirectional "DB as truth, derived artefacts in Git" architecture rests on a foundation that itself is not Git-reconstructible. This is the missing bottom safety layer.
- **Vision:** A canonical, Git-tracked seed/export format for `runtime_instances` rows. Re-running the seed on an empty migrated DB produces the operator's curated profile set bit-identically.
- **Three options for Concept-phase comparison:**
  - **α (SQL seeds):** Like MK governance — raw `INSERT` statements in `Gepetto/EC/registry/seeds/NNN_<desc>.sql`, manually maintained. Pro: same pattern as MK, same tooling (`persistence/seed.py` already supports it). Contra: 49 columns per row, several JSON-string fields, hand-writing SQL is error-prone and unreviewable.
  - **β (DB-export script generates SQL):** A CLI command exports current `runtime_instances` to SQL, which is committed. Pro: hand-writing avoided. Contra: roundtrip still through brittle SQL; JSON fields stay opaque in diffs.
  - **γ (JSON + Pydantic, preferred direction):** Use the existing `RegistryTooling.export_snapshot()` JSON format as canonical seed. Re-import via `RegistryTooling.import_instances()` after migrations. Pro: human-readable diffs, Pydantic validation on read, reuses existing tooling, JSON fields stay structured. Contra: deviates from MK's SQL-seed pattern — introduces a second seed paradigm in the codebase. **Triangle-Review-pflichtig** during Concept phase.
- **Coupling with BL-050 (Profile Generator):** BL-050 builds the Generator DB→Script+Spec. BL-055 builds DB→Seed (Git). Both are derived-artefact pipelines from the same source. Concept phase of BL-050 must decide explicitly: include BL-055 as scope expansion, declare it prerequisite, or run separately as follow-up. Decision recorded in BL-050 Detail Card as Reconstructability Watchpoint.
- **Affected Components:**
  - `Gepetto/EC/registry/seeds/` (new directory)
  - `Gepetto/EC/registry/cli.py` (new `seed-export` / `seed-import` subcommands, or reuse `export` / `import`)
  - `Gepetto/persistence/seed.py` (potentially extend to support JSON-format seeds, if option γ wins)
  - `master.md` §3 (Golden Path: re-seed an empty DB)
- **Why IDEA:** Three real options exist with different tradeoffs. Decision is concept-level, not just implementation. JSON-vs-SQL precedent affects future seed work in any new domain.
- **Estimated Aufwand:** M. Mostly tooling work plus initial seed file generation from current DB state.
- **Dependencies:** None hard. Logical successor to BL-046 Slice 2 (current registry schema is stable). Concept phase coordinates with BL-050 Concept phase via the Watchpoint.
- **Not in scope:**
  - Backup/recovery mechanics (BL-054 territory).
  - Cross-DB consistency tooling.
  - MK governance seed evolution (already exists, separate concern).
- **Input from BL-053 Phase III (PIII-1, 2026-05-13):** `RegistryTooling` Write-Surface hat heute nur `cli.py` als Production-Konsument; S2 Router schreibt direkt über `RegistryStore` und umgeht damit Pydantic-Validation, Cross-DB-FK-Check und Auto-Backup. Concept-Phase BL-055 soll die vier Reaktionen mit-bewerten: α Status Quo, β Import-Guard-Test gegen weiteren Drift, γ Write-Methoden auf `RegistryStore` privatisieren (zwingt zukünftige Konsumenten durch `RegistryTooling`), δ eigener Refactor-BL mit Triangle. Option γ aus dem Hauptblock (JSON-Seeds via `import_instances()`) würde `RegistryTooling` als zweiten Production-Konsument etablieren und damit die Konsumenten-Lücke organisch schließen — γ und Konsumenten-Frage sind gekoppelt zu betrachten.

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
- **Coupling with BL-050 (Profile Generator) plus BL-055 (Reconstructability):** Drei Generator-Themen. BL-050 erzeugt Profile-Daten aus DB-Inhalt. BL-055 erzeugt Git-Tracked-Seed aus DB. BL-056 erzeugt Code aus Schema-Spec. Architektonisch verwandt (alle drei sind "derived artefact pipelines"), aber jedes adressiert anderen Aspekt. Concept-Phase muss klären, ob ein gemeinsames Generator-Framework existiert oder drei separate.
- **Risk:** Generator-Pattern multipliziert Komplexität, wenn der Generator selbst schlechter geschrieben ist als manueller Code. BL-056 Concept-Phase muss explizit fragen: rechtfertigt die Schema-Änderungs-Frequenz einen Generator? BL-046 plus BL-051 in 6 Monaten = zwei Schema-Sprünge. Wenn Frequenz nach BL-051-Closure stabil bleibt, ist der Generator Overkill. Wenn weiter ansteigt, ist er essentiell.
- **Affected Components (preliminary):**
  - `Gepetto/persistence/generator/` (new directory, central generator)
  - `Gepetto/<module>/schemas/` per DB-Owner-Module (governance, registry)
  - `Gepetto/<module>/migrations/` (existierender MigrationRunner bleibt; Generator produziert Files dahin)
  - `Gepetto/<module>/models.py`, `store.py` (Generator updates)
- **Why IDEA:** Spec-Format-Entscheidung plus Generator-vs-Manual-Tradeoff sind Concept-Level-Fragen, nicht Implementation. Triangle-Review-pflichtig.
- **Estimated Aufwand:** L. Concept-Phase 1–2 Sessions, dann Implementation 3–5 Sessions je nach Spec-Format-Entscheidung.
- **Dependencies:** BL-055 closed (Reconstructability als Sicherheitsnetz für Generator-erzeugte Schema-Änderungen). BL-051 closed (Patterns gelernt: was tut sich pro Schema-Änderung tatsächlich, was ist mechanisierbar).
- **Not in scope:**
  - Migrations-Runner-Erweiterung (BL-046 hat den; bleibt unberührt).
  - Code-Generation außerhalb des Schema-Änderungs-Use-Cases.
  - Pydantic-Schema-Validierung in API-Boundaries (das ist DTO-Disziplin, BL-05Y-Territorium).

---

### BL-065 — Test-Suite Plausibility & Sinnhaftigkeits-Audit

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-13

- **Trigger:** Aufgekommen 2026-05-13 während BL-053 Phase-III Watch-Item-Review. Watch-Item aus AP-I-6 (`test_s2_registry.py` Cutover-Pin-Konsolidierung, 3 Methoden als Cutover-Pins für Lifecycle-Store-Migration nach abgeschlossenem Cutover) sollte ursprünglich "bei nächster Test-Suite-Pflege" mitgezogen werden. Operator-Beobachtung: viele Tests stammen aus Sprint-Phasen vor dem Assessment-Center-Konzept (BL-046, BL-051, früher) und enthalten ähnliche Cutover-Pins, Sprint-Spezifika, Smoke-Reste oder Redundanzen. Watch-Item zu eng — das ist kein punktuelles Cleanup, sondern ein systematisches Audit-Thema.
- **Topic:** Plausibilitäts- und Sinnhaftigkeits-Audit der gesamten Pytest-Suite (1715 Tests Stand 2026-05-13) in `Gepetto/`-Repo. Pro Test die Frage: lebt das noch sinnvoll, oder ist es Sprint-Pin / Cutover-Pin / Dead-Trigger / Redundanz?
- **Motivation:** Die Test-Suite ist die einzige automatisierte Verifikations-Linie der Codebase. Tests, die produktiv keinen Wert mehr liefern (z.B. Cutover-Pins nach abgeschlossenem Cutover, Smoke-Tests für längst gedroppte Endpoints, redundante Coverage durch BL-Hilfs-Tests), belasten den Pytest-Lauf, verschleiern echte Coverage-Lücken und erschweren das Lesen der Suite für neue Änderungen. Ein systematischer Pass kann die Suite verschlanken und gleichzeitig Lücken identifizieren, wo Coverage fehlt.
- **Sub-questions to clarify before commitment:**
  1. **Audit-Methodik:** File-by-File walk-through, oder Cluster-basiert (Sprint-Pins zuerst, dann Redundanzen, dann Smoke-Reste)? Stichprobe oder Vollabdeckung?
  2. **Bewertungs-Kriterien:** Was qualifiziert einen Test als "nicht mehr sinnvoll"? Beispiele: prüft Cutover-Pfad ohne aktiven Konsumenten; prüft Endpoint/Methode, die nicht mehr existiert; dupliziert Coverage eines anderen Tests; Sprint-spezifisch ohne Generalisierungs-Wert.
  3. **Coverage-Lücken:** Audit findet vermutlich nicht nur tote Tests, sondern auch Bereiche mit unzureichender Coverage. Wie werden Lücken klassifiziert und priorisiert?
  4. **Spawning-Strategie:** Audit produziert vermutlich N Cluster (Drop-Kandidaten, Konsolidierungs-Kandidaten, Coverage-Lücken). Jeder Cluster ein Folge-BL, oder gemeinsamer Cleanup-BL nach Audit?
  5. **Risk-Profil:** Test-Drop ist riskant — ein Test kann unentdeckte Regressionen verhindern, deren Fehlen niemand bemerkt bis das Verhalten produktiv bricht. Welche Schwelle für "sicher droppbar" vs. "unsicher, behalten"?
- **Expected Output:** Audit-Bericht (vermutlich 2-3 Seiten) mit klassifizierten Befunden: (a) Liste der droppbaren Tests mit Begründung, (b) Liste der konsolidierbaren Test-Cluster mit Vorschlag, (c) Liste identifizierter Coverage-Lücken mit Priorität. Aus dem Bericht entstehen 0..N Folge-BLs für die konkrete Umsetzung. Der Audit selbst entfernt keine Tests.
- **Triangle-Review-Pflicht:** Ja. Test-Suite ist die einzige automatisierte Verifikations-Linie. Audit-Methodik und Drop-Kriterien sollten reviewt sein, bevor Drops ausgeführt werden.
- **Affected Components:**
  - `Gepetto/config/tests/`, `Gepetto/EC/**/tests/`, `Gepetto/M2/tests/`, `Gepetto/persistence/tests/`, `Gepetto/MK/**/tests/`, `Gepetto/tests/` (alle 1715 Pytest-Files in Scope)
  - Folge-BLs greifen je nach Cluster auf einzelne Test-Dateien zu
- **Estimated Aufwand:** M für den Audit-Bericht (1-2 Sessions mit Cluster-orientiertem Walkthrough). Folge-BLs sind separat geschnitten.
- **Dependencies:** Keine harten. Logisch sinnvoll nach BL-053-Closure, weil Phase-I die Sprint-Lehre aus dem Production-Code entfernt hat — die Test-Side-Bereinigung ist der Spiegel davon.
- **Why IDEA:** Audit-Methodik, Bewertungs-Kriterien und Risk-Schwelle sind Concept-Level-Fragen, nicht Implementation. Pre-Audit-Triangle-Review nötig.
- **Not in scope:**
  - Drops oder Konsolidierungen selbst (Folge-BLs)
  - Live-Smoke-Test-Strategie (separater Aspekt; Pytest != Live-System per Phase-4.3-Smoke-Lehre)
  - Pytest-Infrastructure-Refactors (z.B. Fixture-Konsolidierung) — das wäre separates Hygiene-Item

---

### BL-069 — Gepetto MCP Tooling Adapter Audit & Optimization

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-24

- **Trigger:** Aufgekommen 2026-05-24 während BL-05Y AP-2b Implementation. Operator-Beobachtung: Claude greift wiederholt zu `fs-local`-Tools, obwohl Memory #6 `gepetto-access` als Default vorschreibt. Drift-Analyse zeigte, dass die Ursache nicht reine Disziplin-Schwäche ist, sondern dass einzelne `fs-local`-Tools im praktischen AI-Gebrauch tatsächlich ergonomischer/effizienter sind als ihre `gepetto-access`-Entsprechungen, und in einigen Fällen `gepetto-access` Equivalente fehlen. Ziel: gepetto-access (MCP-Adapter) UND die HTTP-Adapter-Pendants auf Vollständigkeit, Effizienz und Token-Freundlichkeit auditieren.

- **Topic:** Vollständiges Audit der Gepetto-eigenen Tooling-Adapter mit dem Ziel, dass keine AI mehr zu fremden Tools greifen muss, weil eigene überlegen sind. Adapter-Symmetrie: MCP (`gepetto-access`) und HTTP (S1 file_service) sollen funktional und ergonomisch gleichwertig sein.

- **Motivation:** Zielgruppe ist ausschließlich AI. Jede Drift-Triggernde Ergonomie-Lücke ist ein produktivitätsrelevanter Bug. Tokens sind die Hauptknappheit; jede Round-Trip-Reduktion und jeder Response-Format-Gewinn rechnet sich über die Lebenszeit der Adapter unmittelbar.

- **Sub-questions to clarify before commitment:**
  1. **Befehlsvollständigkeit:** Welche sinnvollen File-Operations fehlen heute? Erster Befund (BL-05Y AP-2b): `access_stat` / `access_file_info` (Existenz + Metadata in einem Call ohne Read-Misuse), `access_read_multi` mit `full=true` oder Volltext-Default (heute Default-80-Zeilen-Limit zwingt zu Workarounds bei Bootstrap-Reads), möglicherweise weitere bei systematischer Sichtung.
  2. **Response-Format-Effizienz:** Wie verbrauchen heutige Responses Tokens? Beispiele: `access_search_content` mit `truncated: true` ohne Total-Match-Count zwingt zu Spekulation; redundante Metadaten in jedem Tool-Response (z.B. `client_id`, `client_workspace_root`, `approval_outcome` in jeder Antwort — wann nötig, wann Lärm?); ist `git-style diff`-Output bei `access_edit` immer optimal oder bei Bulk-Edits kompakter aggregierbar?
  3. **Symmetrie MCP ↔ HTTP:** Welche Funktionen hat heute der eine Adapter, die der andere nicht hat? HTTP-Endpoints in `Gepetto/EC/file_service/adapters/http_endpoints_*` müssen mit der MCP-Surface in `Gepetto/EC/file_service/adapters/mcp_adapter.py` symmetrisch sein, damit AI-Konsumenten beider Wege (z.B. Worker Bee via HTTP vs. Claude via MCP) gleichwertige Möglichkeiten haben. Drift hier ist Coding-Invariant #1 (Interface First) Verletzung.
  4. **Reflex-Trigger-Identifikation:** Konkrete Listen, welche `fs-local`/`bash`-Tool-Aufrufe Claude in der Praxis statt `gepetto-access` macht und warum (Default-Lese-Limits, fehlende Tools, ungewohnte Parameter-Namen, Diff-Output etc.). Memory #6 erfasst nur das Verhalten — das Audit findet die strukturellen Ursachen.
  5. **HTTP-Adapter-API-Ergonomie:** HTTP-Caller (Worker Bee, UI, künftige Adapter) sind ebenfalls AI-Konsumenten. Gleiche Effizienz-/Token-Disziplin gilt: Response-Shapes, Error-Surfaces, Read/Write-Symmetrie. BL-064 (Discriminated-Union-Schema für `/execute`-class Endpoints) ist verwandt aber Domain-spezifisch; BL-069 ist tooling-spezifisch.

- **Initial Examples (from BL-05Y AP-2b observation, non-exhaustive):**

  **Befehls-Lücken (MCP-Side, `gepetto-access`):**
  - `access_stat` / `access_file_info` fehlt — Existenz+Größe+mtime in einem Call. Heute Workaround: `access_read_preview lines=1` (semantisches Misuse).
  - `access_read_multi` Default-80-Zeilen-Limit zu eng für Bootstrap-Read von langen Dokumenten (master.md, Konzepte, Code-Files). Vorschlag: `full=true` Parameter oder per-Path `lines`-Override, oder lines=None = Volltext.
  - `access_list` Output-Format vs. `fs-local:list_directory` `[FILE]`/`[DIR]`-Prefixe: zu vergleichen, ob Klarheit gleichwertig.

  **Response-Token-Effizienz:**
  - `access_search_content` `truncated: true` + `match_count: 20` ohne Total-Match-Count — AI weiß nicht, ob feinerer Filter nötig oder ob 20 ausreichend sind.
  - Audit-Metadaten (`client_id`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome`) in *jedem* Tool-Response — bei `auto`-Approval und stabilem Workspace-Root sind diese 4-5 Felder pure Token-Last. Idee: Audit-Felder nur bei Abweichungen vom Erwartungswert (z.B. `approval_outcome != "approved"`) oder nur in expliziten Debug-Modi.

  **HTTP-Adapter-Pendant (`Gepetto/EC/file_service/adapters/http_endpoints_*`):**
  - Symmetrie zu MCP prüfen: welche `access_*`-Operations sind über HTTP verfügbar, welche nicht?
  - Response-Shapes: heute z.T. `{"status": "success", "data": {...}}`-Pattern, z.T. direkte DTOs — Konsistenz-Audit.
  - Error-Shapes: dito (siehe BL-064 für /execute, hier für tooling-Endpoints).

- **Expected Output:** Audit-Bericht (~3-5 Seiten) mit:
  - (a) Liste fehlender Befehle (MCP + HTTP), priorisiert nach AI-Use-Case-Häufigkeit
  - (b) Liste ergonomischer Schwächen mit Reflex-Trigger-Identifikation (welche fs-local/bash-Reflexe sie auslösen)
  - (c) Response-Format-Optimierungsvorschläge mit Token-Schätzung
  - (d) Symmetrie-Lücken MCP↔HTTP mit Konvergenz-Empfehlungen
  - (e) Vorschlag für Folge-BLs (Implementation), gruppiert nach Aufwand/Impact

  Aus dem Bericht entstehen 0..N Implementation-BLs.

- **Triangle-Review-Pflicht:** Ja, vor Implementation. Tooling-Adapter sind Coding-Invariant #1 (Interface First) Territorium; Änderungen am Interface betreffen ALLE AI-Konsumenten (Claude, ChatGPT, Gemini, Worker Bees, künftige Agents). Audit-Methodik und Priorisierungs-Kriterien sind Concept-Level.

- **Affected Components (preliminary):**
  - MCP-Side: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (gepetto-access tool definitions), `Gepetto/MK/policies/worker_governance.yaml` (falls Policy-relevant)
  - HTTP-Side: `Gepetto/EC/file_service/adapters/http_endpoints_fileops.py`, `http_endpoints_ops_pending.py`, weitere `http_endpoints_*.py` falls existent
  - DTOs: `Gepetto/EC/file_service/dtos/`
  - Tests: alle adapter-tests in `Gepetto/EC/file_service/tests/`

- **Estimated Aufwand:** M für den Audit selbst (1-2 Sessions mit systematischer Tool-Surface-Sichtung + Response-Analyse). Implementation-Folge-BLs separat geschnitten, einzeln vermutlich S-M.

- **Dependencies:** Keine harten. Logisch sinnvoll nach BL-05Y-Closure (HTTP-Adapter werden in AP-3 bis AP-6 ohnehin angefasst — Audit kann auf den Post-BL-05Y-Stand aufbauen). Synergie mit **BL-058** (MCP/HTTP Adapter S1-Routing-Erzwingung — adressiert Sicherheits-Aspekt der gleichen Adapter-Surfaces), **BL-064** (/execute Response Contract — adressiert Response-Shape-Disziplin für eine spezifische Endpoint-Klasse).

- **Why IDEA:** Audit-Scope, Befehlsvollständigkeits-Kriterien und Token-Optimierungs-Schwelle sind Concept-Level-Fragen. Pre-Audit-Triangle-Review nötig, weil Tooling-Interfaces ALLE AI-Konsumenten betreffen.

- **Not in scope:**
  - S1-Routing-Erzwingung-Sicherheitsaspekt (BL-058)
  - /execute-class Response Contracts (BL-064 — Domain-Endpoint-spezifisch, nicht Tooling)
  - Pytest-Infrastructure (BL-065)
  - Profile-Generator und Container-Tooling (BL-050)
  - Implementation der gefundenen Optimierungen — das sind Folge-BLs

---

### BL-070 — HTTP-Adapter Routing-Konsolidierung in M² Hub

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-25 (re-scoped: + Action-Registry)

- **Trigger:** Symmetrisch zu BL-058. BL-05Y closure (with scope disclaimer) exposed that the adapter-thinness goal was NOT delivered. HTTP-Adapter zeigt dasselbe Muster wie MCP-Adapter: dupliziertes Routing, AccessDecision-Branching pro Endpoint, in-process AccessService-Aufrufe. BL-070 ist die HTTP-Seite der Konsolidierung, synchron zum BL-058-Pattern.

- **Sequence position:** **NACH BL-058**, nicht parallel. BL-058 etabliert die Hub-Boundary und das MCP-Migrations-Pattern; BL-070 adoptiert es für die HTTP-Seite. Parallel-Lauf würde zu zwei verschiedenen Konsolidierungs-Reifegraden führen und das Konsolidierungs-Ziel selbst verfehlen.

- **Goal:** HTTP-Adapter (`http_endpoints_*.py`) wird ebenfalls auf Hub-Boundary-Konsum reduziert. Endpoint-Handler werden dünn, Routing-Logik lebt in M² (Pattern aus BL-058 übernommen). Plus: Worker-Authz-Endpoint wird im Zuge des HTTP-Refactors angelegt.

- **Worker-Authz-Endpoint (BL-05Y AP-8 Smoke-Finding 2026-05-25):** `worker_authorized` ist eine designte Authz-Rolle in `client_governance` (Spalte existiert, CLI exponiert sie, Tests verifizieren sie), aber **kein Endpoint prüft sie als Authz-Schleuse**. Worker-Bee (internal_2) hat `authz=worker` aber kein `gov`, was bedeutet: Worker kann seinen eigenen pending request über `GET /ops/pending/{id}` nicht lesen (Layer-3-Authz `governance_authorized` schlägt fehl). BL-05Y AP-6 hat die alte "404=executed"-Heuristik entfernt und damit den darunterliegenden Authz-Bug freigelegt. Im Zuge der HTTP-Routing-Konsolidierung wird die Authz-Schicht ohnehin angefasst — Worker-Endpoint passt in BL-070's Scope.

- **Action-Registry (aufgekommen bei BL-058 Concept Phase 2026-05-25, re-scoped in BL-070):** Heute lebt die Action-Klassifikation hardcoded an 4+ Stellen:
  1. `VALID_ACTIONS` frozenset (`access_service.py:98`, 11 Einträge)
  2. `is_read_action` Tuple (`access_service.py:1196`, 7 Read-Actions)
  3. Write-Branch Tuple `if action in ("write","append","edit","delete")` (`access_service.py:1290`)
  4. MCP-Tool-Decorators (`mcp_adapter.py:main()`, 11× `@mcp.tool(annotations=...)`)
  5. HTTP-Endpoint-Routes (HTTP-Adapter-Files, 11× `@router.post/get(...)`)
  
  Konsistenz wird per Code-Kommentar gehalten (*"Keep in sync with the action branches below"*). Eine neue Action erfordert Edits an 5+ Stellen — Drift-Quelle. **Goal Action-Registry:** zentrale `ActionSpec`-Dataclass (`name`, `category` READ/WRITE, `requires_confirmation`, `file_ops_method`, `params_type`, `mcp_annotations`, ggf. `worker_authorized_check`) als Single Source of Truth. `VALID_ACTIONS = REGISTRY.keys()`, `is_read_action = REGISTRY[action].category == READ`, Hub-Dispatch via Registry-Lookup, MCP-Tool-Decorators aus Registry generiert, HTTP-Routes aus Registry abgeleitet. Eine neue Action: ein Registry-Eintrag + `file_ops`-Methode + Params-Dataclass. **Warum in BL-070, nicht in BL-058:** BL-058 fasst Stelle 4 an (MCP-Adapter dünn), BL-070 fasst Stelle 5 an (HTTP-Adapter dünn). Action-Registry ersetzt 1+2+3+4+5 + BL-058-Inline-Mapping in einem Aufwasch. Komplexitäts-Verteilung sauber, BL-058 bleibt eng.

- **Verification status (preliminary):** HTTP-Adapter-IST-Aufnahme ist Teil von BL-070's Concept-Phase. Aus BL-058 IST-Phase wird parallel die HTTP-Vergleichs-Sicht entstehen (siehe Bootstrap-Read 11 im BL-058 Handoff). Vollständige HTTP-IST kommt in BL-070 Concept-Phase 1.

- **Concept Phase Required Before Implementation:**
  - Phase 1: IST-Aufnahme HTTP-Endpoints (alle Routing-Verzweigungen, AccessDecision-Konsum)
  - Phase 2: Adoption-Plan auf BL-058-Pattern (welche Hub-Boundary-Methoden werden gerufen, welche bleiben HTTP-spezifisch wie Request-Header-Extraktion)
  - Phase 3: Worker-Authz-Endpoint-Design (worker-spezifischer Read-Pfad oder Erweiterung der Layer-3-Authz-Funktion)
  - Phase 4: Action-Registry-Design (`ActionSpec`-Schema, Registry-Modul-Verortung, Migrations-Strategie für die 5 hardcoded Stellen + BL-058-Inline-Mapping)
  - Phase 5: Konzept-Draft mit AP-Reihenfolge
  - Phase 6: Triangle-Review

- **Affected Components (preliminary):**
  - EDIT: `Gepetto/EC/file_service/adapters/http_endpoints_file_ops.py` (oder analoge Endpoint-Datei) — Routing wird zu Hub-Aufrufen.
  - EDIT: `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` — ops/pending-Pfad konsumiert Hub-Boundary direkt.
  - EDIT: `Gepetto/EC/file_service/adapters/http_common.py` — Layer-3-Authz erweitert um worker-Pfad.
  - NEW (optional): Worker-spezifisches Read-Endpoint oder Erweiterung von `GET /ops/pending/{id}` um worker-authz-Variante.
  - NEW: Action-Registry-Modul (Pfad-Vorschlag: `Gepetto/EC/file_service/actions.py` oder Hub-nah in `Gepetto/M2/flow/`, abhängig von BL-058 OQ-1).
  - EDIT: `Gepetto/EC/file_service/access_service.py` — `VALID_ACTIONS` + `is_read_action` + Write-Branch durch Registry-Lookups ersetzt.
  - EDIT: BL-058 Hub-Inline-Mapping wird durch Registry-Lookup ersetzt (von BL-058 hinterlassen).
  - EDIT: MCP-Tool-Decorators in `mcp_adapter.py` (aus Registry generiert) — synchron zum HTTP-Adapter-Refactor.
  - EDIT: Tests — Hub-zentrierte Test-Strategie, HTTP-Endpoint-Tests auf Wire-Transport reduziert, Registry-Konsistenz-Tests neu.

- **Input from BL-058 AP-3 (2026-05-25) — Auto-Approve vs Pending Asymmetrie → ausgegliedert nach BL-071 (2026-05-28):** Ursprünglich BL-070-Scope. IST-Aufnahme BL-070 (2026-05-28) zeigte: BL-058 hat die Asymmetrie auf Router-Ebene bereits aufgelöst — `route_write` branched intern (`_dispatch_auto_approve_write` vs `_dispatch_pending_write`), Adapter sehen nur ein einheitliches `RoutedWriteResult`. Die HTTP-Asymmetrie verschwindet automatisch mit der HTTP-Thinness-Adoption (BL-070 AP-A), kein eigener Execution-Refactor nötig. Was bleibt — die router-interne Doppelung zweier Execution-Wege (auto via `file_ops` direkt, pending via Hub→WriteExecutor) — ist lebender M²-Code, kein toter Code, und gehört nicht in die HTTP-Adapter-Konsolidierung. → **BL-071**.

- **Estimated Aufwand:** L. Multi-AP-Implementation nach BL-058 + Triangle-Approval.

- **Triangle-Pflicht:** JA, weil Authz-Architektur berührt + Hub-Boundary erweitert.

- **Dependencies:**
  - **BL-058 closed** (Hub-Boundary-Pattern muss stehen).
  - BL-05Y closure (with scope disclaimer) — done.
  - BL-051 fully merged — done.

- **Not in scope:**
  - MCP-Adapter-Refactor (→ BL-058)
  - Response Vocabulary Consolidation (→ BL-05Z, post-BL-070)
  - Audit-Log-Format-Aenderungen
  - Identity & Trust (signierte Tokens etc.) (→ BL-062)

- **Why IDEA:** Concept-Phase steht aus, Pattern muss von BL-058 erst etabliert werden.


---

### BL-071 — OperationRouter Execution-Pfad-Unifizierung

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-28 (ausgegliedert aus BL-070)

- **Trigger:** BL-058 AP-3 Input + BL-070 IST-Aufnahme (2026-05-28). `OperationRouter` hat heute zwei Execution-Wege für dieselbe Write-Operation: auto-approved writes laufen direkt durch `file_ops.write_file/append_file/delete_file` (`_dispatch_auto_approve_write` + auto-Branch in `_dispatch_edit`), pending writes durch `ConfirmationHub → WriteExecutor → file_ops` (`_dispatch_pending_write`). Beides ist lebender Code, aber dieselbe logische Operation wird auf zwei Pfaden ausgeführt — Drift-Quelle (z.B. Hash-Discipline, Exception-Mapping, Diagnostics nur in einem Pfad gepflegt).

- **Abgrenzung zu BL-070:** BL-070 (HTTP-Adapter-Konsolidierung) löst die *Adapter-seitige* Asymmetrie automatisch mit, weil die dünnen Handler nur noch `route_write` rufen und den Fork nicht mehr sehen. BL-071 ist die *Router-interne* Restschuld: die zwei Execution-Wege unter `route_write` zu einem zusammenführen. Reine M²-Subsystem-Arbeit (`operation_router.py` + `WriteExecutor`), kein EC/HTTP-Bezug.

- **Sequence position:** **NACH BL-070.** Solange die Adapter noch migriert werden, bleibt die Router-Innenseite stabil; erst wenn alle Konsumenten über `route_write` laufen, lohnt der interne Umbau ohne paralleles Risiko.

- **Goal:** Auto-approve und pending teilen sich einen gemeinsamen Execution-Pfad durch `WriteExecutor`. Konkret: `WriteExecutor.execute()` akzeptiert content-from-memory (heute liest es `payload_file: Path`) — entweder als content-in-memory-Variante oder via synthetic-request-Konstruktor. Dann routen `_dispatch_auto_approve_write` und der auto-Branch von `_dispatch_edit` durch denselben `WriteExecutor`-Aufruf wie der pending-Pfad. Ein Execution-Weg, eine Stelle für Hash/Exception/Diagnostics-Discipline.

- **Affected Components (preliminary):**
  - EDIT: `Gepetto/M2/flow/write_executor.py` (oder analoge Verortung) — `execute()` um content-in-memory erweitern.
  - EDIT: `Gepetto/M2/flow/operation_router.py` — `_dispatch_auto_approve_write` + `_dispatch_edit` auto-Branch auf gemeinsamen `WriteExecutor`-Pfad umstellen; toter direkter `file_ops`-Aufruf fällt im selben Commit.
  - EDIT: Tests — Router-Write-Tests auf den unifizierten Pfad anpassen.

- **Dead-Code-Disziplin:** Der bisherige direkte `file_ops`-Schreibaufruf im auto-approve-Branch fällt im selben Commit wie der Ersatz (gemeinsamer `WriteExecutor`-Pfad) — kein deferred Cleanup.

- **Estimated Aufwand:** M. Single-Subsystem, klar abgegrenzt.

- **Triangle-Pflicht:** JA — berührt die Execution-Schicht der Write-Pipeline (WriteExecutor-Contract-Änderung). Kein Authz/Identity-Bezug, aber Architektur-relevant.

- **Dependencies:**
  - **BL-070 closed** (Adapter laufen vollständig über `route_write`, Router-Innenseite kann gefahrlos umgebaut werden).

- **Not in scope:**
  - HTTP-Adapter-Konsolidierung (→ BL-070)
  - Action-Registry (→ BL-070)
  - Worker-Authz (→ BL-070)

- **Why IDEA:** Concept-Phase steht aus, BL-070 muss erst durch.


---

### BL-071 — OperationRouter Execution-Pfad-Unifizierung

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-28 (ausgegliedert aus BL-070)

- **Trigger:** BL-058 AP-3 Input + BL-070 IST-Aufnahme (2026-05-28). `OperationRouter` hat heute zwei Execution-Wege für dieselbe Write-Operation: auto-approved writes laufen direkt durch `file_ops.write_file/append_file/delete_file` (`_dispatch_auto_approve_write` + auto-Branch in `_dispatch_edit`), pending writes durch `ConfirmationHub → WriteExecutor → file_ops` (`_dispatch_pending_write`). Beides ist lebender Code, aber dieselbe logische Operation wird auf zwei Pfaden ausgeführt — Drift-Quelle (z.B. Hash-Discipline, Exception-Mapping, Diagnostics nur in einem Pfad gepflegt).

- **Abgrenzung zu BL-070:** BL-070 (HTTP-Adapter-Konsolidierung) löst die *Adapter-seitige* Asymmetrie automatisch mit, weil die dünnen Handler nur noch `route_write` rufen und den Fork nicht mehr sehen. BL-071 ist die *Router-interne* Restschuld: die zwei Execution-Wege unter `route_write` zu einem zusammenführen. Reine M²-Subsystem-Arbeit (`operation_router.py` + `WriteExecutor`), kein EC/HTTP-Bezug.

- **Sequence position:** **NACH BL-070.** Solange die Adapter noch migriert werden, bleibt die Router-Innenseite stabil; erst wenn alle Konsumenten über `route_write` laufen, lohnt der interne Umbau ohne paralleles Risiko.

- **Goal:** Auto-approve und pending teilen sich einen gemeinsamen Execution-Pfad durch `WriteExecutor`. Konkret: `WriteExecutor.execute()` akzeptiert content-from-memory (heute liest es `payload_file: Path`) — entweder als content-in-memory-Variante oder via synthetic-request-Konstruktor. Dann routen `_dispatch_auto_approve_write` und der auto-Branch von `_dispatch_edit` durch denselben `WriteExecutor`-Aufruf wie der pending-Pfad. Ein Execution-Weg, eine Stelle für Hash-/Exception-/Diagnostics-Discipline.

- **Affected Components (preliminary):**
  - EDIT: `Gepetto/M2/flow/write_executor.py` (Verortung in Concept-Phase verifizieren) — `execute()` um content-in-memory erweitern.
  - EDIT: `Gepetto/M2/flow/operation_router.py` — `_dispatch_auto_approve_write` + `_dispatch_edit` auto-Branch auf gemeinsamen `WriteExecutor`-Pfad umstellen; direkter `file_ops`-Schreibaufruf fällt im selben Commit.
  - EDIT: Tests — Router-Write-Tests auf den unifizierten Pfad anpassen.

- **Dead-Code-Disziplin:** Der bisherige direkte `file_ops`-Schreibaufruf im auto-approve-Branch fällt im selben Commit wie der Ersatz (gemeinsamer `WriteExecutor`-Pfad) — kein deferred Cleanup.

- **Estimated Aufwand:** M. Single-Subsystem, klar abgegrenzt.

- **Triangle-Pflicht:** JA — berührt die Execution-Schicht der Write-Pipeline (WriteExecutor-Contract-Änderung). Kein Authz-/Identity-Bezug, aber architektur-relevant.

- **Dependencies:**
  - **BL-070 closed** (Adapter laufen vollständig über `route_write`, Router-Innenseite kann gefahrlos umgebaut werden).

- **Not in scope:**
  - HTTP-Adapter-Konsolidierung (→ BL-070)
  - Action-Registry (→ BL-070)
  - Worker-Authz (→ BL-070)

- **Why IDEA:** Concept-Phase steht aus, BL-070 muss erst durch.


---

### BL-072 — Post-BL-070 Architecture Consolidation

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-28 (ausgegliedert aus BL-070 Concept-Phase + OQ-4 + Workflow-Asymmetrie-Befund)

- **Trigger:** Zwei zusammenhängende M²-Konsolidierungs-Themen, die in der BL-070-Concept-Phase identifiziert wurden, aber bewusst NICHT in BL-070 reingezogen werden (würden BL-070 HTTP-Thinness-Fokus verwässern, gegen Triangle-Empfehlung). Beide leben im M²-Subsystem, berühren `operation_router.py`, sind voneinander unabhängig realisierbar.

- **Sub-Goal I — OperationRouter internal structure (>1000 LOC):** BL-058 hat `OperationRouter` als M²-Routing-Knoten etabliert; die Datei hat 1279 Zeilen, über master.md §2 Refactor-Schwelle (~1000 LOC). Param-Typen-Maps, Read-Routing, Write-Routing (auto + pending), Poll-Routing, Dispatch-Helper leben alle in einer Datei. Ziel: interne Struktur in mehrere Sub-Module aufteilen (params/results, read-routing, write-routing, poll-routing, registry-integration), öffentliche `route_*`-API stabil. Reine Code-Organisation, kein Verhaltens-Change.

- **Sub-Goal II — Approval-Workflow Unification (Session ∪ Pending):** BL-070 IST 2026-05-28 hat verifiziert (`access_service.py:1207ff` vs `:1287ff`): Read- und Write-Workflows haben unterschiedliche Approval-Mechanismen — Read nutzt `session_store` (stateful "Lese-Session", batch-Approval, 4 Outcomes: auto / session-allow / session-required / denied), Write nutzt `confirmation_hub` (per-request Pending-Confirmation, 2 Outcomes: auto / pending). Zwei separat gewachsene Subsysteme für denselben konzeptionellen Schritt "Operator approved Action". Concept-Frage: lassen sich beide hinter eine gemeinsame Approval-Layer-Abstraktion bringen, oder ist die Risk-Asymmetrie (low-risk Reads → batch-Session, high-risk Writes → per-request) bewusst und soll erhalten bleiben (dann: Asymmetrie in `master.md` formalisieren statt verändern)? Concept-Phase entscheidet, Triangle-Review obligatorisch.

- **Abgrenzung zu BL-071:** BL-071 unifiziert die Execution-Pfade *unter* `route_write` (auto via `file_ops` direkt vs pending via Hub → `WriteExecutor`). BL-072 Sub-Goal II unifiziert die *Approval*-Pfade auf höherer Ebene (Session vs Pending als Approval-Mechanismus). Verwandte Achsen, aber verschiedene Schichten.

- **Sequence position:** **NACH BL-070 (zwingend) und idealerweise NACH BL-071.** BL-070 konsumiert die Router-API — soll während BL-072 nicht in Bewegung sein. BL-071 sollte vor Sub-Goal II durch sein, weil Execution-Pfad-Klarheit den Approval-Workflow-Umbau vereinfacht.

- **Reihenfolge der Sub-Goals:** erst I (mechanisch, klein, M-Effort), dann II (konzeptionell, groß, L-Effort). Wenn Concept-Phase nahelegt, dass die zwei Sub-Goals unabhängig genug sind, können sie in zwei separate BLs gesplittet werden (BL-072a, BL-072b).

- **Goal:** Konsolidierte M²-Architektur post-BL-070:
  - **I.** `operation_router.py` < 1000 LOC, klare Sub-Modul-Grenzen, `route_*`-API stabil.
  - **II.** Ein einheitlicher Approval-Layer **oder** dokumentierte bewusste Asymmetrie zwischen Read-Session und Write-Pending (mit klarer Architektur-Begründung in `master.md` / Target_Architecture).

- **Triangle-Pflicht:** JA — Sub-Goal II berührt fundamentale Workflow-Architektur (Approval-Mechanismus über Subsysteme hinweg). Sub-Goal I könnte ohne Triangle gemacht werden (reiner mechanischer Refactor), wird aber im BL-072-Concept mitgeführt wegen Nähe zu Sub-Goal II.

- **Affected Components (preliminary):**
  - EDIT: `Gepetto/M2/flow/operation_router.py` (beide Sub-Goals)
  - NEW: weitere `Gepetto/M2/flow/`-Module für Sub-Goal I (params/results, read-routing, write-routing, poll-routing)
  - EDIT: `Gepetto/M2/flow/session_store.py` und `Gepetto/EC/file_service/confirmation_hub.py` (Sub-Goal II)
  - EDIT: `Gepetto/EC/file_service/access_service.py` (Routing-Logik zwischen Session und Pending, Sub-Goal II)

- **Estimated Aufwand:** L (Sub-Goal II dominiert). Sub-Goal I alleine wäre M.

- **Dependencies:**
  - **BL-070 closed** (Router-API stabil für Adapter-Konsumenten).
  - **BL-071 closed** idealerweise (Execution-Pfad-Sauberkeit vor Approval-Workflow-Umbau).

- **Not in scope:**
  - HTTP-Adapter-Konsolidierung (→ BL-070)
  - Action-Registry (→ BL-070)
  - Worker-Authz (→ BL-070)
  - Execution-Pfad-Unifizierung unter `route_write` (→ BL-071)

- **Why IDEA:** Concept-Phase steht aus, BL-070 (+ BL-071) müssen erst durch.
