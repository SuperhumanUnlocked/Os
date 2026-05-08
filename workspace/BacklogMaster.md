# Gepetto OS — Backlog Master

**Version:** v0.42.0  
**Date:** 2026-05-08  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)

**v0.42.0 changes (2026-05-08):** Neu **BL-060 (PathResolver — I/O-Komponenten Workspace-stateless)** in Cluster I, aufgekommen bei BL-051 AP-11d Pre-Build Code-Survey 2026-05-08. AP-11d retired die operative Workspace-Achse (Endpoint-Router, tote Methoden in `access_service.py`), aber `self.workspace_root` als Bootstrap-Anker für I/O-Komponenten (`FileOperations`, `WriteExecutor`, `ConfirmationHub`) bleibt erhalten. BL-060 löst diese Architektur-Schuld via zentralem `PathResolver`, der `(client_id, requested_path) → AbsolutePath` macht; I/O-Komponenten werden dann Workspace-stateless. Triangle-Review-Pflicht. Sequence-Position #3 (Catch-Up post-BL-051), primärer Folge-AP nach BL-051-Closure.

**v0.41.0 changes (2026-05-06):** **BL-036 (Multi-device setup) konkretisiert** von vager Vision zur Backend-Konsolidierungs-Architektur. Aufgekommen während BL-051 AP-10.5c P3 (Backend-IST-Lese 2026-05-06): Backend ist heute strukturell single-client (RuntimeManager-Singleton, Heavy-Endpoints ohne `slot_id`, Agent-URL hardcoded aus Config). Operator-Entscheidung 2026-05-06: AP-10.5c-Scope geschrumpft auf Frontend-only mit n=1 plus Migration-007-Backfill; Backend-Per-Client-Architektur wandert in BL-036, das von vager Vision zur konkreten BL aufgewertet wird. Triangle-Review-Pflicht vor Concept-Schreibung. ProArt P16 als Erst-Konsument. Strategic Sequence Position TBD nach BL-051-Closure.

**v0.40.0 changes (2026-05-05):** Two new catch-up items added to Cluster I, both surfaced during BL-051 AP-10.5b: **BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung)** addresses Smoke-Finding F3 — MCP-Adapter kann heute (Behauptung aus Handoff, nicht code-verifiziert) Tool-Calls auch dann ausführen, wenn der S1-Service down ist, weil keine HTTP-Trennung zwischen Adapter und S1-Bibliothek existiert; das umgeht Audit/Tracking. **BL-059 (ConfirmationHub Reason-String generisch für Auto-Reject)** addresses F10 — niedrige Priorität, Reason-String-Asymmetrie bei Auto-Reject-on-Root-Change. Strategic Sequence #3 catch-up list ergänzt um BL-058 + BL-059. ID-Bereich V–Z gefüllt; numerische IDs gewählt analog zu BL-057.

**v0.39.0 changes (2026-05-03):** New catch-up item BL-057 (S1 Ops Endpoint Ownership Realignment) added to Cluster I. Aufgekommen während BL-051 AP-3 (2026-05-03): DTOs für Pending/Sessions liegen sauber in S1 (`Gepetto/EC/file_service/dtos/ui/sessions.py`), aber die Endpoints, die sie servieren werden, liegen physisch in M² (`Gepetto/M2/flow/http_endpoints_ops_pending.py`, `Gepetto/M2/identity/http_endpoints_ops_sessions.py`). ID-Bereich V–Z war gefüllt; numerische ID gewählt, weil der Trigger erst während Implementation entstand (nicht während Concept-Reservierung). Strategic Sequence #3 catch-up list ergänzt um BL-057.

**v0.38.0 changes (2026-05-02):** Sync mit BL-051 Concept v0.8.3 (Repository-Surface-Pragmatismus + ChatGPT-Pass-6 Mini-Fixes + Gemini-Pass-1 Resolutions). BL-051-Detail-Card Concept-Status und Triangle-Resolutions auf v0.8.3 aktualisiert. Strategic Sequence #2 Concept-Versions-Verweis aktualisiert.

**v0.37.0 changes (2026-05-02):** New catch-up item BL-05V (`GovernanceTooling`-Aufteilung) added to Cluster I, reflecting v0.8.2-Patch in BL-051 Concept (Repository-Surface in MK pragmatically uses Import-Guard instead of new `ClientGovernanceStore` class). Strategic Sequence #3 catch-up list ergänzt um BL-05V.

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

*(empty after BL-047 closure 2026-04-30)*

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-026 | System prompt / bootstrap visible + editable in UI | EC | UI | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster C — Governance & Security

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-037 | Security audit for Gepetto OS | CROSS | — | SPIKE | CROSS | M | IDEA | 2026-03-24 |

*(BL-048 WITHDRAWN 2026-04-30, BL-049 MERGED INTO BL-051 AP-5 on 2026-04-30 — see Detail Cards below)*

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
| BL-046 | Gepetto Data Architecture Rebuild | CROSS | — | REF | ARCH | XL | DONE (v1) | 2026-04-29 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-051 | Governance, Workspace and Runtime UI Rebuild | CROSS | UI | REF | ARCH | XL | DONE | 2026-05-08 |
| BL-052 | Phase 4.1.1 Reactivation: Profile + Runtime Refresh | CROSS | — | OPS | CROSS | L | IDEA | 2026-04-29 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-042 | ChatGPT as client via MCP or HTTP | EC | S1 | FEAT | CROSS | M | IDEA | 2026-03-24 |
| BL-054 | Database Resilience & Recovery Strategy | INFRA | — | SPIKE | CROSS | M | IDEA | 2026-05-01 |
| BL-055 | Registry Seed / Reconstructability | EC | S0 | NEW | CROSS | M | IDEA | 2026-05-01 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-028 | Research: alternative tool access for local LLMs (beyond HTTP) | EC | S1 | RESEARCH | CROSS | M | IDEA | 2026-03-24 |

### Cluster H — Documentation

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-053 | Documentation Refresh Sweep (post-BL-051) | CROSS | — | OPS | CROSS | M | READY | 2026-05-08 |

### Cluster I — Catch-Up from BL-051 (deferred-trigger-on-BL-051-closure)

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-05V | `GovernanceTooling`-Aufteilung (separate Repository-Klassen für MK-Schreibflächen) | MK | — | REF | LOCAL | M | IDEA | 2026-05-02 |
| BL-05W | Legacy Profile-Binding Retire (`active_profile_id` + CLI `client set-profile`) | MK | — | REF | LOCAL | S | IDEA | 2026-05-01 |
| BL-05X | Storage Consolidation (Pending JSONL → SQLite) | EC | S1 | REF | CROSS | M | IDEA | 2026-05-01 |
| BL-05Y | DTO Discipline Hook (Pre-commit static check) | INFRA | — | OPS | CROSS | S | IDEA | 2026-05-01 |
| BL-05Z | fc_parser Backfill + Consumer Path | EC | — | FEAT | CROSS | M | IDEA | 2026-05-01 |
| BL-057 | S1 Ops Endpoint Ownership Realignment | EC | S1 | REF | LOCAL | S | IDEA | 2026-05-03 |
| BL-060 | PathResolver — I/O-Komponenten Workspace-stateless | EC | S1 | REF | CROSS | M | IDEA | 2026-05-08 |

---

## 2a. Strategic Sequence (post BL-046 v1, post-Konsolidierung 2026-04-30, post-Triangle 2026-05-01/02)

The agreed execution order following BL-046 Slice 2 Compact merge (`v1.53.0`, 2026-04-29) and post-Konsolidierung 2026-04-30 (BL-048 WITHDRAWN, BL-049 MERGED INTO BL-051) and post-Operator-Plausibilitäts-Läufen 2026-05-01 + 2026-05-02 plus Triangle-Reviews mit ChatGPT-Pass-3/4/5/6 + DeepSeek-Pass-3/4 + Gemini-Pass-1 (Concept v0.8.3 produced, five Catch-Up items reserved including BL-05V, TA v1.2 + v1.3 Klarstellungen) plus Database-Resilience-Sequence-Promotion 2026-05-01:

| # | Item | Rationale |
|---|------|-----------|
| 1 | ~~BL-047~~ | DONE 2026-04-30 — promoted to `Gepetto/EC/registry/test_support.py`, 4 import sites updated, 1040 tests green |
| 2 | ~~BL-051~~ | DONE 2026-05-08 — 14 APs (AP-1…AP-14), Concept v0.8.14 in Working-Form nach `Finished/` archiviert (kein v1.0-Rename), tag `v1.55.0`, merged via `--no-ff`. Deliverables: per-Client Workspace-Boundary, RuntimeLifecycleStore in EC Registry, drei UI-Panels per-Client restrukturiert, Process-Doc v2.0 als IST-Snapshot, Catch-Up-Cohort BL-05V/W/X/Y/Z + BL-057/058/059 + BL-061/062/063 spawned, BL-053 auto-getriggert. |
| 3 | Catch-Up post-BL-051 | Eight deferred items materialize at BL-051 closure: BL-05V (`GovernanceTooling`-Aufteilung, reserviert in v0.8.2-Patch 2026-05-02), BL-05W (Profile-Binding retire), BL-05X (Storage Consolidation), BL-05Y (DTO Hook), BL-05Z (fc_parser Backfill), **BL-057 (S1 Ops Endpoint Ownership Realignment, aufgekommen in BL-051 AP-3 2026-05-03)**, **BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung, F3 aus AP-10.5b Pre-Smoke 2026-05-04)**, **BL-059 (ConfirmationHub Reason-String generisch für Auto-Reject, F10 aus AP-10.5b Live-Smoke 2026-05-05)**. Plus BL-053 (Documentation Refresh Sweep) auto-triggered. |
| 4 | **BL-055 → BL-054 → BL-056 (Database Resilience Sequence)** | Promoted 2026-05-01 von Catch-Up zu eigenständiger Sequence-Position. Begründung: BL-051 hat sichtbar gemacht, dass Schema-Änderungen pro WP einen Tag kosten und SQL-DBs als Single-Source-of-Truth ein Systemrisiko darstellen. Reihenfolge: **BL-055** (Reconstructability — Git-Tracked-Seed als Restore-Quelle) zuerst, weil sie BL-054 und BL-056 sicherer macht. **BL-054** (Resilience SPIKE) zweitens, gestützt auf BL-055-Seeds als Restore-Pfad. **BL-056** (Schema Change Generator) drittens, abhängig von BL-051-gelernten Patterns plus BL-055-Reconstructability als Sicherheitsnetz. |
| 5 | **BL-050 + BL-052 coupled** | Generator built and used in the same breath on the Profile-Refresh use case (Phase 4.1.1). Generator avoids being built on hypotheses; 4.1.1 avoids being executed without tooling |

Sequence is binding for ordering decisions. Items can split into multiple WPs if scope warrants, but the relative order does not change without explicit re-decision. **Position #1 (BL-047) closed 2026-04-30; current sequence head is #2 (BL-051 Concept v0.8 — ready for Persist als v1.0).**

**Open sequence question (2026-05-06):** **BL-036 (Multi-device setup)** wurde 2026-05-06 von vager Vision zur konkreten Backend-Konsolidierungs-BL aufgewertet (AP-10.5c-Scope-Schrumpfung). Triangle-Review-Pflicht vor Concept-Schreibung. **Strategic Sequence Position TBD** — wird nach BL-051-Closure entschieden. Erwartete Kandidaten-Positionen: zwischen Catch-Up #3 und Database-Resilience-Sequence #4, oder parallel zu #4. Operator-Entscheidung verschoben auf BL-051-Closure-Zeitpunkt.

---

## 3. Detail Cards

### BL-001 — Epoptis: Observer subsystem

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Pure Observer for Gepetto OS — telemetry collection, audit trail, anomaly detection. No registry responsibility (moved to S0 in WP 3.4).
- **Scope Boundary:** Strand 1 (System Inventory — what's running, health status) + Strand 2 (Nervous System — event streams, anomaly alerts). NOT a control plane.
- **Strand 1 Concrete Ideas:** File/service dependency database — map which service depends on which files, configs, and other services. Foundation for impact analysis.
- **Strand 2 Toolchain Ideas:** LSP server integration, linter, structure analyzer, Mermaid diagram generation, other static analysis tools. → RESEARCH needed to evaluate which tools exist and which are useful.
- **Dependencies:** S0 Registry (✅ satisfied since WP 3.4). Needs access to all service health endpoints.
- **Why INSUFFICIENT:** Architecture for event collection undefined (push vs pull?). Storage backend undecided. XL — must be broken into sub-WPs.

---

### BL-006 — Git Service (Phase 2.9.5)

**Type:** `NEW` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2025-xx-xx

- **Why INSUFFICIENT:** Spec predates current architecture. Needs fresh IST analysis.

---

### BL-014 — CORDIS rebuild (dialectical knowledge base)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Dependencies:** BL-001 (Epoptis first). No analysis yet.

---

### BL-016 — Spark Wave 3: 14 new profiles

**Type:** `OPS` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **Why INSUFFICIENT:** Profile list not documented. Which models, which runtimes, priority order undefined.

---

### BL-017 — SGLang runtime integration

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Question:** Can SGLang complement vLLM? Container downloaded, untested. 1-day spike.

---

### BL-018 — NVIDIA bugreport: Scout+rc7 MoE deadlock

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-03-20

- **External dependency.** Bugreport status unknown.

---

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

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-06 | `PROTECTED`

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
- **Strategic Sequence Position:** **TBD** — zu entscheiden nach BL-051-Closure. Erwartete Position zwischen BL-051-Closure und BL-055/054/056 (Database Resilience), oder parallel dazu. Operator-Entscheidung 2026-05-06.
- **Carry-over from earlier vision:** Original vision (Phase 3.4 Era) bezog sich auf BL-002 und WP-3.4.1 als Vorbedingungen. Beide sind heute durch BL-046 Slice 1+2 und BL-051 abgedeckt; BL-036 erbt damit den vollen post-BL-051-Kontext.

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

### BL-046 — Gepetto Data Architecture Rebuild

**Type:** `REF` | **Maturity:** `DONE (v1)` | **Last verified:** 2026-04-29 | `PROTECTED`

- **Status (2026-04-29):** v1 closed via Path α′. Slice 2 Compact merged + tagged (`v1.53.0`, commit `c456830`). Slice 4 vacated and lifted into BL-051. Phase 4.3 Smoke D/E/F deferred to BL-051. UI-Consumer-Boundary defects G1/G2 (Governance Panel) carried into BL-051 Pre-Scope. Charter v0.8.0 closure language: *"BL-046 closes backend DB-truth migration. UI consumer process contract identified and deferred to BL-051. Known residual debt: UI DTO boundary + runtime lifecycle ownership."*
- **Governing Document:** `workspace/BL-046_Charter.md` (v0.8.0, kept active in workspace because Charter content remains relevant for BL-051). All other BL-046 documents migrated to `workspace/Finished/`.
- **Genesis:** Emerged from Phase 4.1.1x Breakout BL-032. During BL-032 execution, structural weaknesses in the profile/client/persistence architecture became apparent. Rather than patching, a full architecture alignment was concepted and approved (see Charter evolution history).
- **Scope (executed):**
  - Slice 0: Persistence infrastructure (migration runner, seed sources, bootstrap logic) ✅
  - Slice 1: MK Governance DB + Client migration ✅
  - Slice 2 Compact: EC Registry schema consolidation ✅
  - Slice 3: Generator infrastructure → **deferred to BL-050** (separate item)
  - Slice 4: Consumer migration + Read-Directness + DTO layer → **lifted to BL-051**
  - Slice 5: Live DoD → **redefined as minimal stabilization**, executed within Path α′
- **Absorbs (executed):** BL-032 (S0 LLM database expansion), BL-025 (Worker capability verification + max context). BL-041 partially absorbed (discovery + direct connect, streaming remains).
- **Key Invariants delivered (KR-1 through KR-18):** Two physically separated stores (MK governance + EC registry). Unidirectional data flow (DB as master, scripts as derived artifacts). Tooling split (Governance Tooling vs. Registry Tooling). Public-Safe Discovery bypasses M² with curated DTOs (UI consumption deferred to BL-051). UI is normal EC service, not admin. Ollama is explicit special case. Persistence gate before DB changes ✅.
- **Validated against:** Target_Architecture.md v1.1.
- **Retention:** Item kept in backlog as `DONE (v1)` rather than removed because (a) Charter v0.8.0 is referenced from successor items (BL-050, BL-051, BL-052), (b) the v1-closure-context informs how those successors are scoped, (c) standard "delete-when-done" rule conflicts with Charter dependency. Removal once BL-051 + BL-050 + BL-052 are complete and Charter is no longer load-bearing.

---

### BL-048 — WITHDRAWN 2026-04-30

**Type:** ~~`REF`~~ | **Maturity:** `WITHDRAWN` | **Last verified:** 2026-04-30

**Original Title:** Normalize AccessService confirmation flow after MK governance migration

**Withdrawal Reason:** During Operator-Process-Review-Session 2026-04-30, the architectural simplification of retiring the path-sensitivity axis (PolicyEngine + zones.yaml + clients.policy_role) was decided. With this simplification, the discrepancies D1/D2/D3 that BL-048 was scoped to fix dissolve at their source: there is no longer a Zone-vs-Client conflict to consume, because there is no longer a Zone-Policy axis. PolicyEngine is retired entirely (BL-051 Sub 3.5).

**What replaces BL-048:** The retire of PolicyEngine + zones.yaml + policy_role is part of BL-051 Phase 3 Sub 3.5. AccessService.check_access loses Schritt 3 (PolicyEngine.evaluate call). Schritt 4 (Write-Gate) and Schritt 5 (Read-Allow) consume only client.read_auto_approve / client.write_auto_approve. The original D1/D2/D3 scenarios cannot occur in the post-retire model.

**Documentation trail:** This withdrawal is recorded here; the analysis that led to it is in `workspace/BL-051_Pre_Concept_Analysis.md` (§3 Achse A) and `workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md` v0.1.1 (§1.1 Genesis). The decision is final.

---

### BL-049 — MERGED INTO BL-051 AP-5 (2026-04-30, formalized 2026-05-01)

**Type:** ~~`REF`~~ | **Maturity:** `MERGED` | **Last verified:** 2026-05-01

**Original Title:** Normalize /ops/* authorization to MK governance (remove legacy YAML authz)

**Merge Reason:** Operator-Phasen-Schnitt 2026-04-30 entschied, BL-051 als zusammenhängenden Workflow zu fahren statt operationale Trennungen aufrechtzuerhalten, die Doppelarbeit erzeugen würden. BL-049's Affected Files (`http_common.py`, `http_endpoints_ops_pending.py`, `http_endpoints_ops_workspace.py`, `http_endpoints_ops_sessions.py`, `service.yaml.example/template`, ops-authz Tests) überlappen exakt mit den Files, die BL-051 AP-6/AP-7 (Backend-Workflows + Endpoints) erweitert. Zwei separate WPs am gleichen File-Set hätten den Code zweimal angefasst.

**What replaces BL-049:** BL-051 Phase 2 AP-5 (Authz-Cleanup, BL-049-Inhalt). Inhaltlich identisch zu der hier ursprünglich geplanten Arbeit: `MKStore.governance_authorized` als Single-Source-of-Truth, `approve_client_ids` + `visible_client_ids` + `check_ops_visibility` Helper retired, `check_actor_non_identity` (Actor≠Actor Invariant) bleibt unberührt.

**Documentation trail:** Merge formalized 2026-05-01 als Triangle-Blocker-4-Auflösung (ChatGPT review). Substantive content of original BL-049 plan is preserved in BL-051 Concept v0.7 §4 AP-5. Original BL-049 Detail Card content (Affected Files List, Design Decisions, Verification) is implicit in BL-051 AP-5 specification.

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
- **Strategic Sequence Position:** #6a in the post-BL-046 strategic sequence (see §2a). Coupled with BL-052 (#6b).

---

### BL-051 — Governance, Workspace and Runtime UI Rebuild

**Type:** `REF` | **Maturity:** `DONE` | **Last verified:** 2026-05-08 | `PROTECTED` (history)

- **Closure (2026-05-08, AP-14):** All 14 APs (AP-1…AP-14) completed. Tag `v1.55.0` set; merged via `--no-ff` to `master`. Working concept archived as-is to `workspace/Finished/BL-051_Governance_Workspace_and_Run_Developmentconcept.md` (no v1.0 rename, Operator decision: Working-Concept retains value as Triangle-Review trail). IST-Analysis v1.4 archived to `Finished/`. Charter v0.9.0 (with closure note) archived. Smoke Protocol v1.1 archived. Process Doc v2.0 (`workspace/Governance_Process.md`) supersedes BL-046 v1.0 as authoritative IST-Snapshot. AP-13 Live-Smoke skipped — abgegolten durch begleitende Smokes während AP-1…AP-12. Catch-Up cohort spawned and integrated: BL-05V/W/X/Y/Z (Cluster I) plus BL-057/058/059 (organic from AP-3/10.5b/10.5b) plus BL-061/062/063 (from AP-12 Code Survey). BL-053 auto-triggered (status `READY`).
- **Concept-Status (2026-05-02):** Concept v0.8.3 produced post-ChatGPT-Pass-6 + Gemini-Pass-1 (ChatGPT pass 6 ✅, DeepSeek pass 4 ⚠️, Gemini pass 1 ⚠️ — 5 Punkte mit Resolutions: 3 abgelehnt mit Begründung, 2 als Klarstellung in §2.5 übernommen). Coding-Invariants-Check ausgeführt (9× ✅, 1× ⚠️ mit TA-v1.2/v1.3-Resolution). Ready for Persist als v1.0; alle drei Pre-Persist-Mini-Tasks erledigt (TA v1.3 ✅ done, IST v1.4 ✅ done, BacklogMaster v0.38.0 ✅ done — IST v1.5 mit v0.8.3-Sync ist verbleibender Mini-Task). Working draft: `workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md` v0.8.3. IST-Faktenbasis: `workspace/BL-051_IST_Analysis.md` v1.4 (→ v1.5 mit v0.8.3-Sync).
- **Konsolidierungen 2026-04-30 (Operator-Process-Review-Session):**
  - **Architektur-Vereinfachung:** Pfad-Sensitivitäts-Achse retired (PolicyEngine + zones.yaml + clients.policy_role) — Drei-Achsen-Modell statt vier (Client-Trust Read + Write, Workspace-Boundary).
  - **BL-048 dissolved:** Confirmation-Flow-Diskrepanzen D1/D2/D3 verschwinden mit dem Retire der Pfad-Sensitivität.
  - **BL-049 absorbed:** ops-authz cleanup wird AP-5 von BL-051.
  - **Pre-Phase A vorgezogen 2026-04-30:** IST-Inventur als Drei-Quellen-Analyse (UI/DB/Legacy-Files) vor Triangle-Review erledigt. Output: `workspace/BL-051_IST_Analysis.md` v1.3 (post-v0.6-Sync) mit §8 Cross-Reference IST→AP (mitlaufend).
- **Triangle-Resolutions 2026-05-01 (in Concept v0.7 eingearbeitet):**
  - **Daten-Trennung:** Trust-Flags + Workspace-Boundary in `governance.db.clients` via `GovernanceTooling` (MK Layer, v0.8.2-Pragmatismus); Profile-Definition + Runtime-Lifecycle in `registry.db.runtime_instances` via `RuntimeInstanceStore` + `RuntimeLifecycleStore` (EC Registry). ChatGPT-Vorschlag „EC-owned table“ initial abgelehnt, dann durch Operator-Plausibilitäts-Lauf 2026-05-01 (Lifecycle-Owner je-Profile statt je-Client) im Effekt umgesetzt: Lifecycle ist jetzt EC-owned in `runtime_instances`.
  - **Repository-Surface zweistufig (Triangle Pass 2 + Operator-Korrektur 2026-05-02 in v0.8.2):** EC Registry mechanisch über eigene Klasse `RuntimeLifecycleStore` plus Cross-DB-Import-Guard (S2 importiert nur EC, kein MK). MK Governance ohne neue Klasse: `GovernanceTooling` bleibt einzige MK-Schreibfläche plus Import-Guard-Test (`Gepetto/EC/router/**` darf `GovernanceTooling` nicht importieren). Begründung: kein konkreter MK-Konsumenten-Anlass für Klassen-Mehrkosten heute; Solo-Operator-Kontext liefert mit Import-Guard gleichwertige Sicherheit. DeepSeek-Pass-4 ⚠️-Warnung dokumentiert; Operator-Resolution übernommen. Vollständige `GovernanceTooling`-Aufteilung als Catch-Up BL-05V für den Fall mehrerer konkurrierender MK-Schreibflächen.
  - **Lifecycle-Owner je-Profile (Operator-Plausibilitäts-Lauf 2026-05-01):** Lifecycle-Spalten (`runtime_status` Werteliste-Erweiterung + `runtime_status_since`) auf `runtime_instances`, nicht auf `clients`. Begründung: zukunftsfähig für Multi-LLM-pro-Device. Single-Active-Invariante als UI-state-machine (Start-Button-Disable in UI), Backend kennt kein Enforcement.
  - **Workspace Safety Ceiling abgelehnt:** Operator-Veto 2026-05-01. Auch Re-Evaluation-Trigger im Concept abgelehnt (YAGNI-on-YAGNI).
  - **DType Allowed-Liste Authority:** `runtime_instances.kv_cache_dtype_allowed` bleibt DB-authoritativ (Assessment Center ist Single-Writer, UI ist Reader+Validator).
  - **Active-Profile-Spalte:** Existierende `governance.db.clients.active_profile_id` bleibt unangetastet — Klärung in eigenem Catch-Up-BL (BL-05W).
  - **S2 Stale-State-Cleanup beim Start:** S2-Bootstrap prüft `runtime_instances.runtime_status`-Werte; inkonsistente Reste auf `OFF` via `RuntimeLifecycleStore.mark_runtime_off`. Audit-Schema folgt mit Epoptis (`NEEDS-EPOPTIS-CONTRACT`).
  - **M²-Pfad-Vorschau-Hinweis abgelehnt** (DeepSeek-Punkt-2b).
  - **TA §11/§6 Klarstellung (TA v1.2, 2026-05-01):** „EC darf MK-Daten über eng definierte Repository-/Read-Interfaces konsumieren, aber keine Policy-Entscheidung selbst definieren.“ Triggered by Coding-Invariants-Check Inv #4 PARTIAL-Verdict; resolution dokumentiert in `Target_Architecture.md` v1.2 Document History.
  - **TA §11 Write-Access-Klarstellung (TA v1.3, 2026-05-01):** Schreibzugriff auf MK-owned governance state bleibt auf MK-authorized tooling oder explizit genehmigte governance endpoints (S1 ops endpoints) beschränkt. Triggered by ChatGPT-Pass-3 auf Concept v0.7.
  - **Querschnittsregeln pro Endpoint:** Idempotenz, Correlation-ID-Propagation, Schema-Drift-Check vor Migrationen.
  - **AP-Split:** AP-11 in vier Sub-APs (11a/b/c/d). Plus AP-1 → AP-2 Scope-Verschiebung für Lifecycle-Spalten (Operator-Korrektur 2026-05-01).
  - **ChatGPT-Pass-3-Schärfungen (Concept v0.7):** AP-11c-Titel-Fix (drop `policy_role` + cleanup orphan Ollama, NICHT `active_profile_id`); `runtime_status` Canonical-State-Mapping mit harten UPDATE-Statements (`idle→OFF`, `loading→LOADING`, NULL→OFF), Werteliste abgeschlossen auf `{OFF, LOADING, RUNNING, ERROR}`; Ollama-Delete-Precondition (Reference-Check vor DELETE in AP-11c); `ClientRuntimeStatusDTO`-Feldliste explizit (`client_id`, `display_name`, `active_profiles[]`, keine Governance-Felder); Operator-Responsibility-Note in §2.7 S3.
  - **ChatGPT-Pass-6 Mini-Fixes (Concept v0.8.3, 2026-05-02):** Fünf operative Pre-AP-1 Bug-Fixes übernommen: (1) `bootstrap.py --check` Phantom-Befehl aus AP-1 Verification entfernt; (2) `inspect-schema` CLI-Subcommand neu in AP-1 implementiert (real existierender Befehl statt Phantom); (3) `pre_fill_workspace_root_bl051(dry_run=True)` Default-True für Mutation-Disziplin; (4) `workspace_root = NULL` semantisch geklart als „kein Zugriff“; (5) §9 Handoff bereinigt von v0.6/TA-v1.2-Drift.
  - **Gemini-Pass-1 Resolutions (Concept v0.8.3, 2026-05-02):** Fünf strukturelle Risiken bewertet — 3 abgelehnt mit Begründung (Import-Guard-Anti-Pattern: nein, Test-Praxis ist legitim; `active_profile_id` Split-Brain: nein, Spalte ist 7/7 NULL ohne produktiven Reader; TA-v1.3 „Legalisierungs-Hack“: nein, TA-Updates auf Implementierungs-Erkenntnisse sind Lifecycle-Step-4b-Sinn). 2 akzeptiert in eng als §2.5-Klarstellungen (Port-Kollision-Klartext: `runtime_instances.port` ist eindeutig, Bind-Konflikt schlägt sauber fehl; Pending-Write-Invalidation: Workspace-Root-Wechsel invalidiert auch Pending-Writes des Clients).
- **Phasen-Cut (Concept v0.8.3 §2.6):** 3 Phasen statt ursprünglich 8. Risiko-Achse Produktivsystem-Auswirkung. Pre-Phase A (IST-Inventur) erledigt 2026-04-30. Phase 1 (Schema additiv) + Phase 3 (Wiederherstellung + Promotion + Closure) ohne Wirkung. Phase 2 (Umbau) explizit als Downtime mit fünf Sub-Steps in 12 APs (DTO-Scaffold → Authz-Cleanup → Backend → UI panel-by-panel → Retire 11a/b/c/d).
- **Catch-Up-Items reserved (entstehen bei AP-14 Closure):** **BL-05V** (`GovernanceTooling`-Aufteilung, neu in v0.8.2-Patch 2026-05-02), BL-05W (Profile-Binding-Retire), BL-05X (Storage Consolidation), BL-05Y (DTO Discipline Hook), BL-05Z (fc_parser Backfill). Plus BL-053 (Documentation Refresh Sweep) auto-getriggert.
- **Pflicht-Reads für v1.0-Persist-Schritt (Step 5) und ersten Implementation-Chat:**
  1. Concept v0.8.3 (`workspace/BL-051_Governance_Workspace_and_Run_Developmentconcept.md`; wird in Step 5 als `workspace/BL-051_Concept.md` v1.0 persistiert)
  2. `workspace/BL-051_IST_Analysis.md` v1.4 mit §8 Cross-Reference, §8.10 Querschnittsbefunde, §8.11 Operator-Vetos
  3. `workspace/Governance_Process.md` (v2.0, IST-Snapshot nach BL-051 Phase 2; supersedes `workspace/Finished/BL-046_Governance_Process_v1.0.md`)
  4. `workspace/BL-046_Charter.md` (v0.8.0)
  5. `workspace/Target_Architecture.md` (v1.3) — Quality Gate, mit §6/§10 N3/§10 EC/§11 Klarstellungen (read + write access)
  6. `workspace/Coding_Invariants.md` (v1.0) — Coding-Invariants-Check ausgeführt in Concept v0.8.3 §10
- **Affected Components:** `Gepetto/EC/ui/*` (S3, AP-8 bis AP-10), `Gepetto/EC/router/*` (S2, AP-4 + AP-7), `Gepetto/M2/*` (AP-5 + AP-11d), `Gepetto/EC/file_service/*` (S1, AP-3 + AP-5 + AP-6 + AP-11a), `Gepetto/MK/governance/*` (Schema, AP-1 + AP-11c), `Gepetto/EC/registry/*` (Schema, AP-2 + AP-11c), DB-Migrations (003-008).
- **Estimated effort:** XL, ~13-20 Sessions (Pre-Phase B 1-2, Pre-Phase C <1, Phase 1 1-2, Phase 2 10-15, Phase 3 1-2). Triangle-Review-pflichtig per ARCH scope — Triangle-Läufe 1+2+3 abgeschlossen 2026-05-01, plus Operator-Plausibilitäts-Lauf 2026-05-01.
- **Dependencies:**
  - BL-046 fully merged (`v1.53.0`) ✅
  - BL-047 closed ✅
  - Pre-Phase A IST-Analysis v1.4 committed ✅ (post-v0.7-Sync)
  - TA v1.2 + v1.3 Klarstellungen committed ✅
  - Folgt: v1.0 Persist als `BL-051_Concept.md` → Branch (AP-0) → AP-1 starten
- **Risk:** Medium. Repository-Surface-Disziplin als Eng-Schreib-Surface-Pattern ist neu — Tests in AP-1+AP-2 enforcen, dass S2 nicht in MK-Trust-Spalten schreiben kann (Cross-DB-Import-Guard zwischen `Gepetto/MK/**` und `Gepetto/EC/registry/**`). AP-11-Split auf 11a/b/c/d reduziert das Risiko des grossen Retire-Commits. Working-State-Tags `bl051-pre-AP-N` zwischen jedem AP als Rollback-Punkte.
- **Strategic Sequence Position:** #2 in der post-BL-046 Strategic Sequence (siehe §2a). Sequence-Head 2026-05-01.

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
- **Strategic Sequence Position:** #6b in the post-BL-046 strategic sequence (see §2a). Coupled with BL-050 (#6a).

---

### BL-053 — Documentation Refresh Sweep (post-BL-051)

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30

- **Trigger:** BL-051 closure. Until then, all Fact Sheets are frozen per master.md §6 Documentation Freeze rule.
- **Vision:** Sweep of all Fact Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) against the post-BL-051 code state. Re-establish documentation truth after the BL-046 + BL-047 + BL-048 + BL-049 + BL-051 cumulative changes.
- **Known inconsistencies that will be resolved here (Catch-Up log):**
  - `Gepetto/EC/registry/FACT_SHEET.md` (lines 43–48, 161): references to `python -m Gepetto.EC.registry.admin <cmd>`. The `admin.py` compat shim was dropped 2026-04-30 inline with BL-047 closure work; references must be replaced by `python -m Gepetto.EC.registry.cli <cmd>`.
  - `Gepetto/EC/registry/FACT_SHEET.md` (line 47–48): `generate-specs` examples. The function is a `NotImplementedError` stub since BL-046 Slice 2 Phase 2.3, awaiting BL-050 reactivation. Either remove examples or annotate as "deferred to BL-050".
  - Further inconsistencies expected from BL-051 UI Consumer Boundary Rebuild (S1 / S2 / M² endpoint descriptions, DTO contracts).
  - Further inconsistencies expected from BL-048 + BL-049 (auth and confirmation flow behaviour).
- **Why IDEA now:** Full inconsistency inventory only constructible after BL-051 closes. Pre-categorization would be speculation.
- **Why READY when BL-051 closes:** Sweep methodology is mechanical — each Fact Sheet diffed against current code, discrepancies enumerated, content rewritten.
- **Affected Files:**
  - `workspace/FACT_SHEET_S1_AccessService.md`
  - `workspace/FACT_SHEET_S2_Router.md`
  - `workspace/FACT_SHEET_S3_UI.md`
  - `workspace/FACT_SHEET_M2.md`
  - `workspace/FACT_SHEET_S5_WorkerBee.md`
  - `workspace/FACT_SHEET_SparkAgent.md`
  - `workspace/FACT_SHEET_Config.md`
  - `Gepetto/EC/registry/FACT_SHEET.md`
  - Any further Fact Sheets that exist at BL-051 closure time.
- **Estimated Aufwand:** M. Mostly mechanical write-work after the diff is established. Diff itself can be partly tooled (grep for now-stale names, classes, endpoint paths).
- **Dependencies:** BL-051 fully merged. BL-048 + BL-049 also merged (so the AccessService / ops authz chapters reflect the post-normalization state).
- **Not in scope:**
  - Adding new Fact Sheets for components without one today.
  - Documentation tooling (auto-generation from code, doc CI).
  - User-facing documentation (README, tutorials).
- **Strategic Sequence Position:** Outside the binding sequence. Triggers automatically on BL-051 closure.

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
- **Strategic Sequence Position:** Outside the binding sequence. Triggert nicht automatisch auf BL-051 closure (im Gegensatz zu BL-053). Aktiviert nur bei mindestens einer der oben gelisteten Trigger-Bedingungen.
- **Dependencies:** BL-051 fully merged (damit `GovernanceTooling.set_workspace_root` als Schreib-Surface produktiv ist und dieselbe Klasse zur Aufteilung steht).

---

### BL-05W — Legacy Profile-Binding Retire (`active_profile_id` + CLI `client set-profile`)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.4 Triangle (2026-05-01).
- **Question:** Is the existing `governance.db.clients.active_profile_id` column plus its CLI command `governance client set-profile` a **dropped concept** or a **dormant feature**? Today: 7/7 NULL, no productive reader, no productive writer. CLI exists with help text „Bind a profile to the slot, or clear with --clear“.
- **Why this is its own BL:** During BL-051 Triangle Review, the question was raised whether the column should be reused for the new Runtime-Lifecycle-State. The Operator decision was: no — the column has a different semantic meaning („Client is bound to this profile“, Operator-driven) than the new Lifecycle-State („Client is currently running on this profile“, S2-driven). BL-051 introduced new columns `active_runtime_profile_id`, `active_runtime_status`, `active_runtime_since` and left `active_profile_id` untouched. The Status-Klarung of the legacy column requires its own factual assessment.
- **Two outcomes possible:**
  - **(a) Dropped concept:** Operator confirms the binding feature was never productively used and is not planned. Result: DROP `active_profile_id`, retire CLI command `client set-profile`, clean up tests + display code.
  - **(b) Dormant feature:** Operator identifies a use case (e.g., per-client profile assignment for multi-tenancy). Result: define productive writer + reader, document the workflow, possibly extend UI.
- **Affected Files (preliminary):**
  - `Gepetto/MK/governance/migrations/` (new migration if drop)
  - `Gepetto/MK/governance/cli.py` (cmd_client_set_profile, parser p_set_profile)
  - `Gepetto/MK/governance/models.py` + `store.py` (Client dataclass field)
  - `Gepetto/MK/governance/tooling.py` (clear_slot reset logic mentions it)
  - `Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py` (DTO mentions exclusion)
  - Tests in `Gepetto/MK/governance/tests/`
- **Estimated effort:** S. Either way (drop or activate), the work is bounded — column exists, CLI exists, all touchpoints are findable.
- **Why IDEA:** Decision (a) vs. (b) needs Operator input before scoping further. Today's 7/7 NULL state suggests (a), but missing decision is missing decision.
- **Dependencies:** BL-051 fully merged. Concept-phase coordinates with whether the dropped column would conflict with anything BL-051 introduced.
- **Not in scope:** Multi-tenancy design beyond simple per-client profile binding.
- **Strategic Sequence Position:** Outside the binding sequence. Triggered by BL-051 closure as Catch-Up.

---

### BL-05X — Storage Consolidation (Pending JSONL → SQLite)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.4 Triangle (2026-05-01). All three reviewers (ChatGPT, DeepSeek, Gemini) agreed: out of BL-051 scope, separate BL.
- **Motivation:** IST-Analysis BL-051 §3.3 documented three storage forms for sessions/pending operations:
  - `access.db.sessions` (SQLite)
  - `access.db.session_requests` (SQLite)
  - `pending_queue.jsonl` + `pending_payloads/` (filesystem, JSONL append-log + payload files)
  Two pending concepts in two different storage backends. UI code that renders a unified Pending list (Governance Panel) must traverse two engines.
- **Vision:** Migrate the JSONL+filesystem pending storage to a SQLite table (e.g., `access.db.pending_writes`), aligned with the existing two SQLite-based session tables. Single backend, single transactional model.
- **Why its own BL:** The migration is non-trivial (event-log semantics + payload files), orthogonal to BL-051's UI/Governance focus, and would have inflated BL-051 scope significantly.
- **Affected Components (preliminary):**
  - `Gepetto/EC/file_service/confirmation_hub.py` (in-memory state, pending_queue.jsonl writer)
  - `Gepetto/EC/file_service/pending_payloads/` (filesystem)
  - New SQLite table + migration in `access.db`
  - UI code in `governance-panel.js` (potentially simplified once unified)
- **Estimated effort:** M. Storage migration with payload-file handling, plus tests for transactional semantics.
- **Why IDEA:** Migration design (event-log nachbilden vs. anderes Pattern) needs concept work. Question whether to migrate existing in-flight pending operations or only new ones requires Operator decision.
- **Dependencies:** BL-051 closure (so new architecture is stable).
- **Strategic Sequence Position:** Outside the binding sequence.

---

### BL-05Y — DTO Discipline Hook (Pre-commit static check)

**Type:** `OPS` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.4 Triangle (2026-05-01).
- **Motivation:** BL-051 establishes a DTO-Layer (`dtos/ui/`-Pakete in S1, S2, M²) and the Workflow-Regel: every UI-konsumierender Endpoint returns a DTO from `dtos.ui`, not Pydantic-internal-Klassen. Today this is **convention only, not type-checked**. Without enforcement, the discipline will erode as new endpoints are added.
- **Vision:** Pre-commit hook (or CI step) that statically checks Endpoint-Files (`http_endpoints_*.py`) for DTO-import discipline. If a `@router.get/post/put`-decorated function does not import its return type from `dtos.ui`, the hook flags or blocks.
- **Three implementation options:**
  - **(a) Pre-commit framework hook:** Requires team-weite `pre-commit install`, eigene `.pre-commit-config.yaml`. Strongest guarantee; setup overhead.
  - **(b) Static check as standalone script:** `scripts/check_dto_imports.py`, run manually or via CI. Lower overhead, weaker guarantee.
  - **(c) Test in CI baseline:** Pytest test that walks endpoint files and asserts DTO-Imports. Integrated into existing test suite, runs always.
- **Triangle Resolution:** DeepSeek argued for inclusion in BL-051. ChatGPT and Operator both pushed to Catch-Up because Pre-commit-Setup is its own Setup-Thema (eigene Adoption-Kurve, eigene Diskussion). DeepSeek's concern („Disziplin erodiert ohne Enforcement“) bleibt valid but not BL-051-blocking.
- **Affected Files (preliminary):**
  - `scripts/check_dto_imports.{py,sh}` or `.pre-commit-config.yaml` (depending on option)
  - Possibly new test file in test suite (option c)
  - Documentation in `master.md` or component fact sheets
- **Estimated effort:** S. Script itself is 20-30 lines; decision between (a)/(b)/(c) is the substantial part.
- **Why IDEA:** Option choice between (a)/(b)/(c) needs Operator decision. Solo-Project context might favor (c) over (a) due to simplicity.
- **Dependencies:** BL-051 fully merged (so DTO baseline exists to enforce).
- **Strategic Sequence Position:** Outside the binding sequence.

---

### BL-05Z — fc_parser Backfill + Consumer Path

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-05-01

- **Trigger:** BL-051 closure. Catch-Up reserved during Concept v0.4 Triangle (2026-05-01) after factual clarification.
- **Background:** `runtime_instances.fc_parser` exists since BL-046 Slice 2 Migration 003. Allowed values per `tooling.py`: `{hermes, qwen3_xml, llama3_json, mistral, pythonic}`. **Live verification (IST-Analysis §3.6.2):** all 22 rows NULL. **Code review (Concept v0.4 Q10 fact check):** no productive reader in S5, M², UI, or anywhere outside CLI display. The column is a **prepared spec for a feature that was never wired up**. The actual Worker-Capability marker is `worker_capable` Bool, which IS productively consumed by M² (`execution_router.py` D-1..D-7) and the UI.
- **Question:** Should `fc_parser` be backfilled and wired up, or retired?
  - **(a) Backfill + wire up:** S5 Worker uses `fc_parser` to select the correct Function-Call parser per profile. Operator backfills 22 rows according to model family. M² routing reads `fc_parser` for FC-aware bundles. Needs design.
  - **(b) Retire:** 22/22 NULL is the productive truth. Drop the column, remove the CLI flags, remove from validation. Minimum work.
- **Operator preference (preliminary):** lean toward (a) — the column was clearly intended for FC-aware Worker routing. But Operator decision is pending.
- **Affected Files (preliminary):**
  - `Gepetto/EC/registry/models.py` + `store.py` (column)
  - `Gepetto/EC/registry/cli.py` (CLI flags `--fc-parser`)
  - `Gepetto/EC/registry/tooling.py` (validation, FC_PARSER_VALUES)
  - `Gepetto/EC/workerbee/*` (consumer path, if (a))
  - `Gepetto/M2/flow/execution_router.py` (FC-aware routing, if (a))
- **Estimated effort:** M (option a) or S (option b).
- **Why IDEA:** Decision (a) vs. (b) requires Operator input. Coupled with BL-050 (Profile Generator) — if (a), the Generator must populate `fc_parser` per runtime/family.
- **Dependencies:** BL-051 fully merged. Possibly coordinates with BL-050 + BL-052.
- **Strategic Sequence Position:** Outside the binding sequence.

---

### BL-057 — S1 Ops Endpoint Ownership Realignment

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-03

- **Trigger:** Aufgekommen in BL-051 AP-3 (2026-05-03). Die in AP-3 erstellten DTOs `PendingRequestDTO` und `ActiveSessionDTO` liegen sauber im S1-DTO-Paket (`Gepetto/EC/file_service/dtos/ui/sessions.py`), aber die Endpoints, die sie servieren werden (`/ops/pending/*`, `/ops/sessions/*`), liegen physisch in M² (`Gepetto/M2/flow/http_endpoints_ops_pending.py`, `Gepetto/M2/identity/http_endpoints_ops_sessions.py`) und werden über `Gepetto/EC/file_service/adapters/http_adapter.py` als FastAPI-Router eingebunden. Wire-Pfad sagt S1, Code lebt M². Logische Boundary und physische Code-Verortung divergieren.
- **Background:** Die M²-Endpoints importieren bereits aus `Gepetto/EC/file_service/adapters/http_common.py` (Cross-Domain-Import in beide Richtungen) und verwenden sowohl `request.app.state.access_service` (S1-owned) als auch `confirmation_hub` / `session_manager` (M²-owned). Die historische Verortung in M² stammt aus der Zeit, als Pending-Requests und Sessions als M²-Governance-Anliegen verstanden wurden; mit der BL-051-Klarstellung (DTOs in S1, UI-Boundary EC-eigen) ist diese Trennung nicht mehr semantisch konsistent.
- **Question:** Sollen die `/ops/pending/*` und `/ops/sessions/*` Endpoint-Module physisch nach `Gepetto/EC/file_service/adapters/` verschoben werden, während die Backing-Services (`ConfirmationHub`, `SessionManager`) in M² verbleiben?
- **Two outcomes possible:**
  - **(a) Verschieben:** Endpoint-Module wandern nach `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py` und `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py`. Cross-Domain-Imports werden sauber als Repository-Interface-Reads strukturiert (Endpoint hält Referenz auf MK-Service, ruft definierte Read/Action-Methoden, kein direkter Hub-Zugriff). Tests werden mit verschoben oder neu strukturiert. Wire-API ändert sich nicht.
  - **(b) Status quo:** Verortung bleibt in M², dokumentiert als bewusste Inkonsistenz. Begründung wäre: Refactor-Aufwand überwiegt den Nutzen, weil Wire-API und Tests bereits sauber sind.
- **Operator preference (preliminary):** lean toward (a). Reduziert kognitive Last beim Code-Einstieg — „Ops-Endpoint X gehört zu S1“ führt zu `Gepetto/EC/file_service/adapters/`, nicht zu Router-Mounting-Detektivarbeit in `http_adapter.py`. Konsistenz mit der durch BL-051 etablierten DTO-Verortung.
- **Affected Files (preliminary, falls Aktivierung):**
  - MOVE: `Gepetto/M2/flow/http_endpoints_ops_pending.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py`
  - MOVE: `Gepetto/M2/identity/http_endpoints_ops_sessions.py` → `Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py`
  - EDIT: `Gepetto/EC/file_service/adapters/http_adapter.py` (Import-Pfade angepasst, Router-Mounting bleibt strukturell gleich)
  - EDIT: M²-Service-Wiring (`ConfirmationHub`, `SessionManager` werden weiterhin in `request.app.state.access_service` referenziert; saubere Repository-Interface-Definition prüfen)
  - EDIT: Tests — Test-Datei-Verortung und Test-Imports anpassen (Referenz: `Gepetto/EC/file_service/tests/test_ops_authz.py` als Muster)
- **Estimated effort:** S. Reine Code-Verschiebung mit Import-Anpassung. Verhalten ändert sich nicht; Test-Erfolgskriterium ist binar (vorher/nachher grün).
- **Why this is its own BL:** Berechtigterweise zerfallend in 3–4 APs (Sessions verschieben, Pending verschieben, Tests konsolidieren, Smoke). Nicht in einen In-Flight-AP zu pressen. Triangle-Review-relevant, weil es Cross-Domain-Boundary-Diskussion berührt (S1 als Endpoint-Owner für M²-backed Services).
- **Not in scope:**
  - Verschieben von `ConfirmationHub` oder `SessionManager` selbst. Diese bleiben korrekt M²-owned.
  - Änderungen an der Wire-API (`/ops/pending/*`, `/ops/sessions/*` Pfade bleiben).
  - Authz-Logik in den Endpoints — das ist BL-051 AP-5 Scope.
  - DTO-Konsumierung in den Endpoints — das ist BL-051 AP-6 Scope.
- **Dependencies:** **BL-051 fully merged** (Pflicht). Andernfalls Konflikte mit AP-5 (Authz-Cleanup in genau diesen Dateien) und AP-6 (DTO-Konsum). Vorzeitige Ausführung würde BL-051-APs neu aufschieben.
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), zusammen mit BL-05V/W/X/Y/Z. Aktiviert auf BL-051 closure.

---

### BL-058 — MCP/HTTP Adapter S1-Routing-Erzwingung

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-05

- **Trigger:** Smoke-Finding F3 aus BL-051 AP-10.5b Pre-Smoke (2026-05-04, kritisch eingestuft, als Carry-Over bestätigt). Behauptung aus dem AP-10.5b-Handoff (Block 3c-Code-Lese): Der MCP-Adapter ruft `AccessService.check_access` direkt in-process auf, nicht über HTTP zu S1. Daraus folgt: wenn der S1-FastAPI-Service down ist, während der MCP-Adapter-Prozess weiter läuft (separate Prozesse, separate Lifecycles), können MCP-Tool-Calls auf Auto-Approve weiterhin ausgeführt werden. Audit-Logging und Policy-Re-Checks finden in dieser Konstellation nicht statt, weil der S1-Prozess, der das Logging und die zentrale Policy-Auswertung macht, nicht läuft. Das ist ein Sicherheits-Gap: Operator hat keine Möglichkeit, MCP-Aktivität zu tracken, wenn Gepetto down ist.
- **Verification status:** Behauptung steht als Code-Lese-Notiz im Handoff, ist **nicht** durch Live-Test reproduziert worden. Erste Aufgabe in einem zukünftigen AP wäre die IST-Verifikation: MCP-Adapter-Prozess läuft, S1-Service stoppen, beobachten ob MCP-Tool-Calls weiter durchgehen.
- **Question:** Wie soll der Daten-Flow zwischen MCP-Adapter und S1 strukturiert werden, damit S1 zwingend Single Point of Audit/Policy ist?
- **Architectural shape (preliminary, not authoritative):**
  - **Soll-Eigenschaft 1:** S1 ist alleinige Policy- und Audit-Stelle. Beide Adapter (HTTP + MCP) sind reine Wire-Clients dagegen.
  - **Soll-Eigenschaft 2:** S1-down = beide Adapter blocken hart, kein Adapter-internes Fallback.
  - **Soll-Eigenschaft 3:** Symmetrie zwischen HTTP- und MCP-Pfad in Bezug auf Authoritativität von S1 (Option A aus AP-10.5b-Concept v0.8.9 ist die Basis).
  - Konkrete Implementations-Variante (HTTP-Client gegen S1-FastAPI vs. RPC-ähnliche Variante mit eigenem Wire-Format vs. Domain-Socket) ist Concept-Entscheidung, nicht hier.
- **Affected Files (preliminary, falls Aktivierung):**
  - EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (1599 Zeilen) — in-process `AccessService`-Aufrufe ersetzt durch HTTP-Calls gegen S1-Endpoints.
  - EDIT: MCP-Adapter-Bootstrap — keine `AccessService`-Bibliotheks-Instanziierung mehr im MCP-Prozess.
  - EDIT: Polling-Logik (`_poll_for_session`, `_poll_for_write_approval`) — muss über HTTP-Endpoints gegen S1 polling betreiben statt in-process. Eventuell entstehen dafür neue S1-Endpoints (`/ops/sessions/{id}/poll`, `/ops/pending/{id}/poll`).
  - NEW: Tests für S1-down-Verhalten beider Adapter (HTTP-Adapter hängt vom S1-Prozess strukturell ab; ob er heute schon korrekt fail-closed ist, ist im Rahmen dieses BLs zu verifizieren).
  - DOCS: Sicherheits-Section in Target_Architecture.md oder eigenes Sicherheits-Dokument: "S1 ist Single Point of Audit; Adapter sind nicht Audit-autonom".
- **Estimated effort:** M–L. Reine Code-Verschiebung wäre S, aber Polling-Logik mit Pending-Session-/Write-Approval-Workflows über HTTP statt in-process aufzubauen erfordert sorgfältige Test-Coverage. Triangle-Review-pflichtig.
- **Why this is its own BL:** Touches die Sicherheits-Architektur an einer Stelle, die bisher unterspezifiziert war (in-process-Bibliotheks-Coupling als Implementation, ohne dass die Architektur-Dokumentation die Implikationen für S1-down-Szenarien festhält). Eigenes BL erlaubt sauberen Triangle-Review-Pass und IST-Verifikation als ersten Schritt, bevor Code geschrieben wird.
- **Not in scope:**
  - Refactor von `mcp_adapter.py` aus File-Size-Gründen (>1000 Zeilen). Das gehört zu BL-053 (Documentation Refresh Sweep), wo Code ohnehin gelesen wird.
  - Audit-Log-Format-Änderungen in S1.
  - Multi-Process-Isolation-Diskussion auf OS-Ebene (Container, User-IDs etc.).
- **Dependencies:** **BL-051 fully merged** (Pflicht, weil AccessDecision-Vertrag aus AP-10.5b stabil sein muss als Grundlage). Beste Position: nach AP-11 (Cleanup), weil dort alter Code retired wird und neue Strukturierung präziser ansetzen kann.
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), zusammen mit BL-05V/W/X/Y/Z/BL-057/BL-059. Aktiviert auf BL-051 closure. **Hohe Priorität innerhalb der Catch-Up-Cohort** wegen Sicherheits-Charakter.

---

### BL-059 — ConfirmationHub Reason-String generisch für Auto-Reject-on-Root-Change

**Type:** `BUG` | **Maturity:** `IDEA` | **Last verified:** 2026-05-05

- **Trigger:** Smoke-Finding F10 aus BL-051 AP-10.5b Live-Smoke (2026-05-05, low priority eingestuft). Bei Workspace-Root-Änderung gegen einen pending Write-Request reicht der ConfirmationHub einen Auto-Reject-Reason an den MCP-Adapter, dessen String-Form spezifisch für eine bestimmte Aufruf-Variante formuliert ist und bei der allgemeinen Root-Change-Variante semantisch leicht schief sitzt. Verhalten ist korrekt (Auto-Reject erfolgt), nur die Reason-String-Formulierung ist asymmetrisch zwischen den Aufruf-Pfaden.
- **Question:** Soll der Reason-String generischer formuliert werden oder pro-Pfad spezifischer?
- **Two outcomes possible:**
  - **(a) Generisch:** Ein Reason-String, der für alle Root-Change-Auto-Rejects passt. Reduziert kognitive Last beim Lesen, kostet wenig Spezifität.
  - **(b) Pro-Pfad:** Mehrere Reason-Codes, jeweils passend zum Aufruf-Pfad. Höhere Spezifität, mehr String-Konstanten zu pflegen.
- **Operator preference (preliminary):** lean toward (a). Ein einziger generischer Code ist diagnostisch ausreichend, weil das Detail aus den AccessDecision-Diagnostic-Feldern (resolved_path, client_id) ohnehin im Trace landet.
- **Affected Files (preliminary, falls Aktivierung):**
  - EDIT: `Gepetto/M2/flow/confirmation_hub.py` (oder ähnliche Verortung) — Reason-String-Konstanten und Setze-Stellen.
  - EDIT: Tests die auf den exakten Reason-String matchen (falls vorhanden).
- **Estimated effort:** XS. Eine Stunde Arbeit inkl. Tests, kein Triangle-Review nötig.
- **Why this is its own BL:** Klein genug, um in einem Kontext-Wechsel verloren zu gehen, wenn nicht als Item geführt. Nicht in BL-053 absorbieren, weil BL-053 Doku-Sweep ist, nicht Code-Bug-Fixing.
- **Not in scope:**
  - Änderungen am Auto-Reject-Verhalten selbst.
  - Reason-Code-Schema-Vereinheitlichung über den ConfirmationHub hinaus (größere Refactor-Frage).
- **Dependencies:** **BL-051 fully merged** (weil AP-10.5b den Mode/Outcome-Vertrag stabilisiert hat, gegen den die Reason-Strings gerendert werden).
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), niedrige Priorität innerhalb der Cohort. Aktiviert auf BL-051 closure.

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
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), primärer Folge-AP nach BL-051-Closure. Erwartete Reihenfolge innerhalb #3: BL-060 vor BL-053 (Documentation Refresh Sweep), weil BL-060 Code ändert das in BL-053-Doku-Refresh ohnehin gelesen wird.

---

### BL-061 — M² UI-DTO Layer

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befund S-1 in `workspace/Governance_Process.md` v2.0). M² ist der einzige UI-facing Service, der **keinen** Pydantic-DTO-Layer hat. Endpoint `GET /m2/api/profiles` liefert hand-built `list[dict]` mit 12 Feldern, definiert in `_build_profiles_from_registry()` in `Gepetto/M2/service.py`. Code-Kommentar dort: "DTO fields kept stable for UI compatibility". Stabilität durch Disziplin, kein Typsystem-Schutz.
- **Motivation:** S1 hat seit BL-051 AP-3 ein DTO-Paket (`Gepetto/EC/file_service/dtos/ui/`), S2 hat seit AP-4 eines (`Gepetto/EC/router/dtos/ui/`). M² fehlt diese Symmetrie. Bei Spalten-Renames in `runtime_instances` oder Hinzufügen weiterer `_ui_value`-Spalten droht stille Drift, die Pytest nicht fängt — die UI bräche zur Laufzeit ohne Warnung. BL-05Y (DTO Discipline Hook) ist als Pre-commit-Check geplant, aber kann erst prüfen, was als DTO existiert; der M²-Endpoint würde von BL-05Y durchgewunken, weil er gar keinen DTO-Import hat.
- **Goal:** Pydantic-Modul `Gepetto/M2/dtos/ui/` mit `UnifiedProfileDTO` (12 Felder) plus `WorkerModelDTO` (für `/api/worker/models`) plus `ExecuteResponseDTO` (für `/execute`). M²-Endpoints liefern die DTOs direkt. UI-Konsumenten (Frontend) profitieren von OpenAPI-Schema-Generierung.
- **Risk Axis:** K (Konsistenz/Encapsulation), M (sich ändernde LLM-Modelle: bei jedem neuen Profil-Feld kommt es auf die UI-Sichtbarkeit an).
- **Affected Files (preliminary):**
  - NEW: `Gepetto/M2/dtos/__init__.py`, `Gepetto/M2/dtos/ui/__init__.py`, `Gepetto/M2/dtos/ui/profiles.py`, `Gepetto/M2/dtos/ui/execute.py`
  - EDIT: `Gepetto/M2/service.py` (`_build_profiles_from_registry`, `_build_ollama_profiles`, `/api/profiles`-Handler, `/execute`-Handler, `/api/worker/models`-Handler liefern DTOs)
  - NEW: Tests im M²-Test-Suite
- **Estimated effort:** S. Klein, gezielt. Kein Triangle-Review-Pflicht (mechanisches Refactor mit klarem Pattern aus S1/S2 als Vorbild). Operator-Entscheidung kann reichen.
- **Why this is its own BL:** BL-051 hat M² bewusst ausgelassen, weil der Scope-Fokus auf S1/S2/UI lag. Nachzuholen, ohne in einen anderen BL gequetscht zu werden.
- **Not in scope:** Erweiterung der Felder auf `RuntimeProfileDTO`-Vollständigkeit (das wäre eine andere Architektur-Frage). M² bleibt mit aggregierter Sicht (DB + Live-Ollama), nicht S2-Pendant.
- **Dependencies:** **BL-051 fully merged.** Optional vor oder nach BL-05Y (DTO Discipline Hook); wenn vor, profitiert BL-05Y davon, alle drei DTO-Pakete prüfen zu können.
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), niedrige Priorität innerhalb der Cohort.

---

### BL-062 — Identity & Trust Model

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-05-08

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befunde S-10, S-11 in `workspace/Governance_Process.md` v2.0). Zwei verbundene Trust-Lücken im IST-Stand: **(S-10)** `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags (`governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized` — obwohl `ollama_authorized=0` heute, das ist nur Default). Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036) schickt ProArt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. **(S-11)** External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (Cursor, weitere MCP-Varianten) skaliert das Modell schlecht.
- **Background:** BL-058 (MCP/HTTP Adapter S1-Routing-Erzwingung) adressiert einen Teil davon (S1 als Single-Point-of-Audit, beide Adapter sind reine Wire-Clients), aber **nicht** die Identitäts-Authentifizierung an sich. BL-058 erzwingt, dass der Adapter über S1 geht; BL-062 erzwingt, dass der Adapter beweisen kann, **wer** er ist.
- **Goal:** Klarer Identitäts-Vertrag pro Client-Slot. Optionen für das Concept: signierte Tokens (HMAC oder Public-Key), bestimmte Bootstrap-Mechanik für `internal_0` mit Maschinen-Bindung, Adapter-spezifische Sub-Identitäten (z.B. `external_1.adapter_id=claude_desktop_xyz`). Triangle-Review entscheidet, welche Variante.
- **Risk Axis:** C (sich ändernde Clients) primär. Trust-Modell ist zentral für Multi-Device und Multi-External-Adapter.
- **Affected Files (preliminary, abhängig von Concept-Entscheidung):**
  - EDIT: `Gepetto/EC/file_service/adapters/http_common.py` (`extract_client_id` und Validierungs-Pfad)
  - EDIT: `Gepetto/EC/file_service/adapters/mcp_adapter.py` (Identitäts-Übergabe an S1)
  - NEW: Identitäts-Provisioning-Mechanik (CLI-Subcommand, Token-Store, je nach Variante)
  - EDIT: `Gepetto.MK.governance.bootstrap` falls `internal_0`-Initialisierung Maschinen-bindend wird
  - DOCS: Sicherheits-Section in `Target_Architecture.md` oder eigenes Sicherheits-Dokument
- **Estimated effort:** M. Triangle-Review-Pflicht (Sicherheits-Architektur).
- **Why this is its own BL:** Cross-cutting Sicherheits-Thema, betrifft sowohl Bootstrap-Identität (internal_0) als auch External-Adapter-Trust. Eigenes BL erlaubt sauberen Concept-Schreibungs-Pass plus Triangle-Review, bevor Code geschrieben wird.
- **Not in scope:**
  - Encryption/TLS auf Wire-Ebene (orthogonal, eigenes BL).
  - Audit-Log-Format-Änderungen (BL-058 oder eigenes BL).
- **Dependencies:** **BL-051 fully merged**, **BL-036 Concept ready** (Multi-Device-Design beeinflusst Identitäts-Modell), idealerweise **BL-058 abgeschlossen oder co-designed** (S1 als Single-Point-of-Audit als Voraussetzung für sinnvolle Identitäts-Verifikation).
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), hohe Priorität innerhalb der Cohort wegen Sicherheits-Charakter und Kopplung zu BL-036.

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
- **Strategic Sequence Position:** Sequence #3 (Catch-Up post-BL-051), mittlere Priorität.

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` as forward reservation (kept during BL-011 cleanup). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.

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
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, second slot). Promoted 2026-05-01 from "outside binding sequence" to second slot in Resilience-Sequence after BL-055.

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
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, first slot). Promoted 2026-05-01 from Catch-Up to dedicated sequence position because BL-051 surfaced concrete need for Reconstructability as foundation for BL-054 plus BL-056.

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
- **Strategic Sequence Position:** Strategic Sequence #4 (Database Resilience Sequence, third slot). Promoted 2026-05-01 from "new item, not yet sequenced" to third slot in Resilience-Sequence after BL-054.

---

## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
