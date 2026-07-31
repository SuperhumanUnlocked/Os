# Gepetto OS — Backlog Master

**Version:** v0.80.0
**Date:** 2026-07-30
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)  
**Last assigned BL-ID:** BL-120



---

## 0. Document Rules

- Single source of truth for all backlog items.
- Master.md Section 6 retains only: Current Phase, Branch, Last Completed, Blockers.
- Items leave this document only by: promotion to WP (→ Strategic Plan) or deletion.
- Done items are removed, not archived.
- **Card anchors (lookup convention):** every detail card carries an invisible HTML-comment anchor `<!-- #BL-XXX -->` immediately above its `### BL-XXX` heading — renders as nothing (no visible change in any Markdown viewer), found by an exact, line-number-independent search for `#BL-XXX`. The Section 2 index row needs no comment anchor (a comment line would split the cluster table); search the index row by its pipe-delimited pattern `| BL-XXX |`, which never occurs in prose. **New cards MUST add the detail-card anchor; dissolved cards remove it with the card.**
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
| **Module** | `EC` · `M2` · `MK` · `E3` · `EPOPTIS` · `CORDIS` · `SPARK` · `INFRA` · `CROSS` | Where in Target Architecture |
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
| BL-107 | UI Caller Principals (caller↔slot binding on M² UI rails) | M2+EC | — | ARCH | CROSS | M | IDEA | 2026-07-12 |
| BL-116 | GATE evidence archive UI (archive-location picker, bundle/results viewer; installed-product default = in-install-root — dev default stays outside working tree) | E3 | — | FEAT | CROSS | L | IDEA | 2026-07-20 |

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
| BL-036 | Multi-device setup (second device, laptop workflow) | INFRA | — | NEW | ARCH | XL | IDEA | 2026-03-24 |
| BL-041 | EC/Router streaming (reduced scope — discovery + direct connect absorbed by BL-046) | EC | S2 | RESEARCH | ARCH | L | IDEA | 2026-07-12 |
| BL-050 | Profile Generator Infrastructure (DB → Script + Spec-YAML) | EC | S0 | NEW | CROSS | L | IDEA | 2026-04-29 |
| BL-052 | Local Model Assessment & Runtime Renewal Program (umbrella, ACTIVE) | CROSS | — | OPS | CROSS | XL | ACTIVE | 2026-07-19 |
| BL-078 | Governed multi-prompt set + per-channel resolution/delivery (MK/M2 → S2/S5) | MK+M2 | — | NEW | CROSS | L | IDEA | 2026-06-25 |
| BL-106 | Client & Agent Registration (device model, client↔agent link, agents registry) | CROSS | — | NEW | ARCH | L | IDEA | 2026-07-11 |
| BL-113 | Gepetto as containerized stack (full-system Docker/Compose operating model) | INFRA | — | RESEARCH | ARCH | XL | IDEA | 2026-07-13 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2026-07-10 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |
| BL-077 | Worker context resilience — pre-call token guard + history compaction (F1/F2) | EC | S5 | BUG | LOCAL | M | INSUFFICIENT | 2026-06-25 |
| BL-084 | Governed two-path file operations (move/rename) | EC | S1 | FEAT | CROSS | M | IDEA | 2026-07-01 |
| BL-085 | Gepetto Bootstrapper (robust engine-independent start) | INFRA | — | FEAT | LOCAL | M | IDEA | 2026-07-03 |
| BL-091 | Progressive Tool Disclosure (summary-first, schema-on-demand) | EC | S5 | FEAT | CROSS | L | IDEA | 2026-07-04 |
| BL-094 | Tunnel UI start/stop control (ChatGPT external_2 in ClientLauncher tab) | EC | — | FEAT | CROSS | M | IDEA | 2026-07-05 |
| BL-112 | ruff adoption (sole linter + formatter, minimal rule core) | INFRA | — | FEAT | LOCAL | S | READY | 2026-07-13 |
| BL-118 | Deterministic Test Impact Gate (concept APPROVED v1.0 — see detail card) | E3 | impact | FEAT | CROSS | M | CONCEPT | 2026-07-27 |
| BL-119 | Repo hygiene: workspace→PM repo split, central agent contracts, worktree rules (post-BL-052-merge, pre-BL-118-implementation) | INFRA | — | CHORE | CROSS | S | READY | 2026-07-27 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-120 | Development Tooling Assessment & Capability Shortlist (draft concept v0.3) | CROSS | — | RESEARCH | CROSS | L | INSUFFICIENT | 2026-07-30 |

### Cluster H — Documentation

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|

---

## 3. Detail Cards

<!-- #BL-001 -->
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
- **Boundary (Slice 1 NOT in scope):** anomaly detection, health probes, distributed-tracing backend (Jaeger/Tempo — future tracing-backend BL under Epoptis; the correlation foundation it consumes was delivered by BL-063, closed 2026-07-12), log aggregation, the static self-inventory layer. These stay the un-sliced XL remainder.

- **Why INSUFFICIENT:** the XL subsystem as a whole has no concept; only Slice 1 is scope-able, and it reaches READY after BL-026 Slice A closes (its data source). Other slices stay IDEA-level until evidenced.
- **Andock (BL-089 dissolution, 2026-07-09) — governance-diagnostic absence taxonomy:** BL-089 (absence-state enumization for `approval_mode`/`approval_outcome`/`requested_path_kind`, spawned by BL-086 Triangle Gemini #2) was dissolved after its IST (`Finished/BL-089_IST.md`) showed the premise was a phantom: the approval fields are never Python `None` in production (all 14 `check_access` paths set enum members); only `requested_path_kind` is `None` on the 4 identity-only denials, and no consumer branches on any of these values — key-membership only, no audit persistence exists. Real residual findings for whenever an Epoptis audit-persistence consumer materializes: (a) whole-dict absence is ambiguous — S1-crash vs poll-by-design are wire-indistinguishable (IST F3); (b) `ApprovalMode.NONE` absorbs two causes — identity-only vs post-resolution-pre-gate denial (F4). σ-Pivot: no absence taxonomy without that consumer; design it with the audit-event contract, not before.
- **Andock (BL-115 close, 2026-07-14) — DependsOn β+ enforcement handoff:** V1.4 header contract has no active parser today. When Epoptis Slice 1 or successor tooling consumes `DependsOn`, β+ grammar validation is part of its input contract: pip/npm/nuget MUST be versionless; service MAY carry `@<constraint>` iff functionally justified. Prevents drift re-opening after BL-115 sweep.

---

<!-- #BL-006 -->
### BL-006 — Git Service (Phase 2.9.5)

**Type:** `NEW` | **Module:** `EC` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-07-10

- **Stub:** detail card created 2026-07-10 to carry andock notes; scope/concept still insufficient — to be developed when the BL is pulled.
- **Andock BL-097 worker-loop slice (2026-07-10) — Transport-Registry-Merker:** When Git tools become the SECOND productive tool backend, the S5 transport question reopens: today `EC/workerbee/tool_executor.py` is bound to the S1 HTTP transport. A second backend needs either to fit the existing executor or a transport seam/registry (`transport_key`). Deliberately NOT built in BL-097 (no consumer yet — concept D12/§8, `Finished/BL-097_Concept_WorkerLoop_Decomposition.md`); design it here against the Git service's real requirements instead of speculatively.
- **Andock (BL-028 dissolution, 2026-07-12) — transport option space:** BL-028 (research: alternative tool access for local LLMs beyond HTTP) dissolved into this card; its option space (direct function calling, gRPC, WebSocket, shared memory, Unix sockets) is the research input for the transport-seam/registry decision above — evaluate against the Git service's real requirements when the seam is designed, not speculatively.
- **Andock BL-097 worker-loop slice (2026-07-10) — idempotent-when-absent-Hinweis:** The write-approval poller treats `access_delete` + 404 as success (target absent = goal reached) via a hardcoded tool-name literal in `EC/workerbee/approval_polling.py`. If Git tools introduce delete-like operations with the same semantics, promote this to a catalog/capability flag (e.g. `idempotent_when_absent`) following the `write_tool_names()` promotion precedent — the second consumer is what justifies the catalog field.

---

<!-- #BL-036 -->
### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-05-23 | `PROTECTED`

- **Andock (BL-079 IST cleanup, 2026-07-12; BL-079 closed 2026-07-13) — removed slots + future-slot intents:** the three live-only client slots `external_3`, `internal_1`, `internal_3` were future-intent placeholders and are **deleted from the live DB** (BL-079 pre-arming cleanup, executed 2026-07-12). Re-creation is cheap via the BL-062 channel: topology entry + `apply-topology`. Intents preserved here: `internal_1` = the second device this BL builds (re-create when pulled); `internal_3` = Mirko's old PC, candidate for smaller agent tasks (mid-term); `external_3` = first external API integration, DeepSeek (long-term — spawn its own BL when real).

- **Vision:** Multi-Client-Architektur produktiv machen — zweites Device (ProArt P16) deploybar, Operator-Workflow "neuer Client = DB-Eintrag + Agent-Deployment + Profile in DB" funktioniert ohne Code-Änderungen am Backend. Erste Device parallel zur zweiten läuft als Single-Active-pro-Client. ProArt ist Test-Case und produktiver Konsument.
- **Genesis:** BL-036 stand seit Phase 3.4 als vage "second device, laptop workflow"-Vision im Backlog. **Während BL-051 AP-10.5c (UI Per-Client-Restructure)** wurde 2026-05-06 sichtbar, dass das Backend heute strukturell single-client ist (RuntimeManager-Singleton, `/heavy/*`-Endpoints ohne `slot_id`-Argument, Agent-URL hardcoded aus Config statt DB). AP-10.5c hat den Frontend-Code Multi-Client-strukturiert vorbereitet (Akkordeon-pro-Client, n=1 funktional), aber die Backend-Architektur muss in einem eigenen, Triangle-reviewten BL umgesetzt werden. BL-036 wird damit von vager Vision zur konkreten Backend-Konsolidierung mit ProArt als Erst-Konsumenten.
- **Operator-Workflow nach BL-036-Closure:**
  1. Operator legt neuen Client in `governance.db.clients` an (CLI oder UI)
  2. Operator deployed Agent auf der Device (manuell oder über Deployment-Skript)
  3. Profile für neuen Client in `registry.db.runtime_instances` (manuell oder via BL-050 Profile-Generator)
  4. UI-Akkordeon erscheint automatisch für neuen Client — **kein Code-Eingriff**
- **Anticipated scope (placeholder, not authoritative — to be Triangle-reviewed):**
  - **DB-Schema-Erweiterung `governance.db.clients` — OWNERSHIP MOVED to BL-106 (2026-07-11, Triangle single-owner ruling):** BL-036 states requirements only; the α/β/γ schema decision + agents registry are owned by BL-106. Variants kept below as requirements input for BL-106:
    - **Variante α:** `agent_url TEXT` (eine Spalte mit voller URL)
    - **Variante β:** `agent_host TEXT` + `agent_port INTEGER` (zwei Spalten, expliziter)
    - **Variante γ:** Eigene Tabelle `agents` mit `client_id`, `host`, `port`, `health_url` (falls Konfiguration komplexer wird)
  - **`RuntimeManager` Singleton → Per-Client-Map:** S2-Service-Bootstrap erzeugt einen `RuntimeManager` pro `is_bound`-Slot. Heute eine Instanz, nach BL-036 Map `slot_id → RuntimeManager`.
  - **Heavy-Endpoints werden `slot_id`-aware:** `POST /api/heavy/{slot_id}/load`, `POST /api/heavy/{slot_id}/stop`, `GET /api/heavy/{slot_id}/status` (oder ähnliche Schema-Variante — Triangle-Frage). Heutige `/api/heavy/*`-Endpoints werden retired oder als shorthand auf den ersten Slot weitergeleitet.
  - **`/api/clients/{slot_id}/status` (existiert bereits, AP-7 7-γ) wird primäre Polling-Quelle:** Frontend pollt diese statt heutiger globaler `/heavy/status`. DTO `ClientRuntimeStatusDTO` muss um Health-Check-Felder und `last_error` erweitert werden, die heute nur in `RuntimeStatusUiDTO` leben.
  - **DB-First-Status-Read:** `runtime_instances.runtime_status` wird kanonische Source-of-Truth für Lifecycle-Status. RuntimeManager-Memory-State wird Read-Through-Cache, nicht Source. Eliminiert die heute bestehende doppelte Wahrheit zwischen Memory und DB (BL-046 §Phase 4.1.1 Reactivation-Tech-Debt).
  - **Frontend-Polling-Migration:** RuntimeLaunch-Panel iteriert über bound visible Clients, pollt pro Client `/api/clients/{slot_id}/status`. Akkordeon-pro-Client-Struktur aus AP-10.5c bleibt unverändert — nur die Datenquelle wechselt.
  - **Agent-Deployment-Workflow — DELIVERED by BL-029:** Python CLI `build`/`deploy`/`bootstrap` (target-parametrized, staged/rollback-capable) is the primitive; BL-036 consumes it and adds the `platform/windows/` adapter for ProArt (BL-029 C-7: abstraction earned at second platform). Port collision ProArt/S2 pre-solved (BL-029 C-6v2).
  - **ProArt-Hardware-Integration:** ARM64 / GB10 / 128GB UMA. Agent-Build für ARM64 (heute Spark-Agent ist x86_64). Profile-Templates für ProArt-Hardware-Klasse.
  - **Single-Active-pro-Client:** UI-Regel bleibt (aus AP-10.5c P1). Backend-Erzwingung pro `RuntimeManager`-Instanz, nicht global.
- **Why IDEA:**
  - Architektur-Entscheidungen (DB-Schema-Variante α/β/γ, Endpoint-Schema, DB-First-Read-Strategie) sind Triangle-Review-pflichtig vor Code-Phase
  - Konkreter Sub-AP-Schnitt entsteht aus Triangle-Review-Ergebnissen
  - ProArt-Hardware-Spezifika sind heute nicht eindeutig dokumentiert (ARM64-Agent-Build, Profile-Template-Format für GB10)
- **Dependencies:**
  - **BL-085 (Gepetto Bootstrapper) fully merged — HARD (2026-07-03):** BL-036's multi-device start (Stufe 3: device identity, per-device service sets, health-check on start, clean shutdown) builds ON TOP of BL-085's engine-independent single-device bootstrapper (Stufe 2). BL-085 is executed as the **precursor** so the robust-start problem is solved once, single-device, before multi-device layers on it — this deliberately removes the start-robustness complexity from BL-036's scope. A multi-device start that isn't even engine-robust single-device would be building on sand. Do NOT re-solve start robustness inside BL-036; consume BL-085's bootstrapper and extend it with device-awareness.
  - **Consumes: BL-062 identity/topology contract** (multi-device premises — identity granularity, machine binding, provisioning path — decided there; do not reopen).
  - **BL-029 fully merged — HARD (2026-07-11):** provides the deployable agent (identity-neutral core + `platform/` seam + `targets/` structure), the deploy CLI primitive, parametrized port, and the `gepetto-device-agent` unit contract. BL-036 extends with device-awareness and the Windows platform adapter; do NOT re-solve deployability here.
  - **Consumes: BL-106 client↔agent model** (persistent-model owner; BL-036 states requirements, owns no persistence).
  - **BL-058 NICHT Pflicht aber synergetisch:** F3-MCP-Adapter-S1-Routing-Erzwingung wird in BL-058 adressiert. Wenn BL-058 vor BL-036 läuft, ist die Sicherheits-Architektur sauber. Wenn BL-036 zuerst, muss F3 separat verifiziert werden.
  - **BL-050 nicht Pflicht aber synergetisch:** Profile-Generator macht den "Profile für neuen Client"-Schritt komfortabel. Ohne BL-050 muss Operator Profile manuell in DB anlegen.
- **Andock BL-097 worker-loop slice (2026-07-10) — S5-Parallelität als Konzeptphasen-Frage:** S5 arbeitet heute mit blockierendem Approval-Polling — ein wartender Worker-Task belegt einen Thread (bewusst synchron; Async-Polling/Async-HTTP wurde in BL-097 mangels Konsument abgelehnt, Konzept §8/D12, `Finished/BL-097_Concept_WorkerLoop_Decomposition.md`). Sobald BL-036 parallele Worker über mehrere Devices/Clients produktiv macht, muss die Konzeptphase mindestens klären: (a) S5-Topologie — eine S5-Instanz pro Device oder geteilt? (b) realistische Zahl gleichzeitig wartender Worker-Tasks — bei 2–3 trägt das Thread-Modell problemlos, Async lohnt erst bei deutlich mehr; (c) falls sich echter Parallelitätsbedarf zeigt: eigenes Performance-BL, designt gegen die reale BL-036-Topologie — NICHT präventiv in BL-036 einbauen. Betroffene Bausteine: `EC/workerbee/approval_polling.py` (Poll-Schleifen), `tool_executor.py`, `http_adapter.py` (Task-Annahme).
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

<!-- #BL-037 -->
### BL-037 — Security audit for Gepetto OS

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-12

- **Question:** Security vulnerabilities? Network exposure, auth gaps, injection vectors. 1-2 day spike.
- **Status:** Deferred — waiting on full functioning workbench / external-ready state. Not actionable until Gepetto is feature-complete for external access scenarios.

---

<!-- #BL-039 -->
### BL-039 — Automated LLM container update checks

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Auto-detect new container versions for vLLM/TRT/SGLang on Spark. Alert or auto-download.
- **Andock (2026-07-11, BL-029 close):** periodic **agent lock regeneration** — same maintenance genus. Procedure exists and is cheap (BL-029 D-9v2: clean venv on target class → install directs → freeze → validate in second clean venv via agent tests → commit lock → deploy); this BL decides cadence/trigger and whether it joins the container-update automation.
- **Why IDEA:** No analysis on NGC API / Docker Hub tag polling.

---

<!-- #BL-041 -->
### BL-041 — EC/Router streaming (reduced scope)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-07-12 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket) for long-running LLM responses.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX for reasoning-heavy models.
- **Scope reduction (2026-04-20):** The original scope covered three topics — streaming, direct UI-to-EC connect, and service discovery. The latter two are now **absorbed by BL-046** (Public-Safe-Discovery via direct EC endpoints with curated DTOs). BL-041 retains only the streaming aspect, which is a transport-layer question independent of BL-046's data architecture work.
- **READY-Gate (σ-Pivot, added 2026-07-12):** pull only when an active consumer exists — the **native Gepetto UI** (cf. BL-107's hard dependency) is live, OR documented UX pain with reasoning-heavy profiles forces it earlier. The transport side (an SSE/WS endpoint) is UI-agnostic and would survive a UI swap, but the consumer side built into the interim browser Workbench would be throwaway work. Until the gate fires: park.
- **Known concept question (recorded 2026-07-12, post BL-063):** the user-visible LLM response today flows through the BL-063 result-store model (row pending → completed, polling + slot-keyed rehydrate D9). Streaming is incompatible with that model without either a parallel delivery channel or chunk semantics in the store — this interaction is the core ARCH question, ahead of the mechanical hurdles (Caddy proxy buffering, uvicorn, S2 httpx client). Must not break BL-063's correlation/echo contract.
- **Dependencies:** Related to BL-036. Cross-link: BL-107 (native UI — the likely σ-consumer), BL-063 concept (`workspace/BL-063_Concept_TraceContext.md`, result-store semantics).

---

<!-- #BL-050 -->
### BL-050 — Profile Generator Infrastructure (DB → Script + Spec-YAML)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-04-29

- **SUPERSEDED (2026-07-19):** BL-050 execution is now **W6 (Generator Slice)** of the BL-052 program — minimal slice built after the W5 parameter contract, used productively in the W8 campaign, hardened by campaign findings. SSOT: `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` (§4 W6, I7). The coupling paragraph below is kept as historical record only. **Stage split (2026-07-29, operator-approved):** W6 builds the assessment-stage generator on E³ contracts (ProfileV1/ResolvedLaunchV1 → hash-preserving launch artifacts, per-runtime rendering strategies); the original BL-050 vision (Registry `runtime_instances` → production script + spec-YAML, deployed stage) lands at **W11** as a second producer consuming the same per-runtime rendering strategies — one rendering core, two stage-separated suppliers, per Framework premise "Central profile ownership".
- **Strategic coupling (decided 2026-04-29, HISTORICAL):** BL-050 and BL-052 (Phase 4.1.1 Reactivation) are **executed as a coupled pair** at sequence position #6. The Generator is built and immediately deployed as the productive tool for the Profile + Runtime Refresh use case. This avoids two failure modes: (a) building the Generator on hypotheses without a real use case, then waiting weeks for first productive use, and (b) running 4.1.1 with three manual layers (per Slice-2-Übergangsklausel) and then having no productive trigger left to test the Generator on. The coupling makes the Generator's Round-trip-Verifikation a real Live-Smoke and gives 4.1.1 the tooling it would otherwise force into manual mode. BL-052 acts as fallback if the Generator design proves blocked: 4.1.1 can always retreat to the manual three-layer mode under the Slice-2-Übergangsklausel.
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
  - **Andock (BL-052A-S1 AP-2c, 2026-07-20) — KV-cap CHECK constraints:** the kv-cap column chain (`*_ui_min` ≤ `*_ui_value` ≤ `*_ui_max` ≤ `*_max_technical`) is enforced only by RegistryTooling, not by SQL — add CHECK constraints when this BL touches the `runtime_instances` schema anyway (endpoint SoT normalization above); until then any direct DB write can violate the chain silently.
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

<!-- #BL-052 -->
### BL-052 — Local Model Assessment and Runtime Renewal Program

**Type:** `OPS` | **Maturity:** `ACTIVE` | **Last verified:** 2026-07-28

- **Framework (SSOT):** `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` — Triangle-approved + operator-activated 2026-07-19. Umbrella program: sequence W0–W11, invariants I1–I8, gates G0–G8. This card is pointer + andock collector only. The 2026-04-29 stub (Phase 4.1.1 Reactivation + BL-050 coupled-pair model) is superseded — fresh planning, live IST only. BL-050 execution = W6 (Generator Slice) inside the program.
- **Status (2026-07-28):** ACTIVE Strategic Sequence (operator ruling 2026-07-19); all other BLs postponed until further notice. **W5 DONE-SPARK · G3-Spark HELD · next W6 (Generator Slice).**
- **Andock findings carried into steps:**
  - **Hardcoded Spark IP `Epoptis/assessment/config.py:32`** (`"host": "192.168.50.151"`, line verified 2026-07-19 by W0-A; `ACCESS_CLIENT_ID` at :98; also hardcoded ports 8001/8002/11434 + access-service URL + stale "vLLM 0.15.1" comment L64; BL-062 AP-3.5d origin) → **W7**: resolve during Assessment Center v1 rebuild via the runtime.local.json/ENV channel, not a mechanical scrub.
  - **`assessment/config.py` `ACCESS_CLIENT_ID = "internal_2"` module constant** (BL-053 PIII-17) → **W7**: CLI flag or device profile.
  - **Three unharmonized Epoptis description layers** (Phase-4.1.1 concept / Assessment Catalog / block comments in `Gepetto/Epoptis/assessment/assessments/`, PIII-17) → **W0-A** inventory, resolved in **W4/W7**.
  - **Legacy Spark-repo references** (post-BL-029): `D:\Lab\Spark` is gone (folded into `Gepetto/EC/device_agents/`, archive in `Z_Archiv`), but stale references survive in live docs — confirmed: master.md carried 4 (fixed 2026-07-19); `FACT_SHEET_Spark_Runtime.md` §9 (`~/gepetto-spark/`, `/opt/gepetto/profiles/`, `D:\Lab\Spark\agent\specs\`), `FACT_SHEET_SparkAgent.md` double vs. `Gepetto/EC/device_agents/FACT_SHEET.md` (PIII-18) → **W0-A** T6 reference scan; fixes in W0 close-out. Original PIII-18 sediment (`tools/` ~240k, `docs/` ~182k, benchmark files) lives in the archived repo — resolved by archive.
  - **FP4→NVFP4 residual references** (BL-047 leftover, tests/docstrings/model handles) → **W9/W11** catch-up.
  - **DB-structure weaknesses under real refresh load** (operator value-driver from the original stub: stress-test of the BL-046 backend in actual use) → observed throughout **W6–W11**, schema deltas only via I7 (own concept + Triangle).

---

<!-- #BL-056 -->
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

<!-- #BL-077 -->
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
- **Affected Files (preliminary):** `Gepetto/EC/workerbee/worker_loop.py` — post-BL-097-Slice: orchestration-only; `estimate_tokens` + `extract_think_block` bleiben dort bewusst als F1-Modifikationspunkte (Konzept D11). **Andock BL-097 worker-loop slice (2026-07-10, ersetzt Andock BL-026 A6):** Die Split-vs-Extract-Frage ist entschieden und wird in BL-097 umgesetzt — vier Extraktionen (llm_client, tool_executor, approval_polling, tool_result_projection), Konzept `workspace/BL-097_Concept_WorkerLoop_Decomposition.md`. **An BL-077 delegiert (Konzept D3, Triangle-entschieden):** das Turn-State-Modell — ein `WorkerRunState`/Context-Objekt über die 11 Loop-Akkumulatoren wurde in BL-097 abgelehnt (σ-Pivot: kein Konsument nach den Extraktionen); BL-077 designt das State-Modell gegen die realen F1/F2-Anforderungen (Context-Budget, History-Kompaktierung).
- **Andock (BL-069 close, 2026-06-30) — signals-Strukturierung (ex BL-069 AP-6):** Die WireResult-`signals`-Achse (`{code, message, continuation?}`) existiert als DTO + Projection-Durchreiche, hat aber **null Producer** (`_routed_to_wire` hardcoded `signals=()`; `Signal(` nur in Tests). Beobachtungen wie `truncated`, `files_skipped`, tree `stat=None`, edit `multiple_matches`/`not_found` werden heute **inline** im Body transportiert — präsente Consumer sehen sie. BL-069 AP-6 (diese Inline-Felder in den strukturierten `signals`-Array umheben) wurde gestrichen: σ-Consumer der *strukturierten* Form ist der Context-Manager (genau diese F1/F2-Richtung — programmatisch „war das truncated? mehr holen?" ohne Op-Spezialfeldnamen). Wenn F1/F2 gebaut wird: signals-Producer in `file_ops`/Renderer als Mitnahme, die Projection-Durchreiche ist schon da. Kein neuer Informationsgehalt, reine Umstrukturierung für den hiesigen Consumer.
- **Triangle:** leicht (F1/F2-Design bereits resolved im archivierten Konzept §6); offen nur Symptom-Konditionalität + Integration in den Post-BL-026-Stand.
- **Why INSUFFICIENT:** Mechanik + Design klar; READY-Gate hängt an BL-026-Closure (Repro) + Tool-Schema-Zähl-Integration ins konsolidierte Modell.

---

<!-- #BL-078 -->
### BL-078 — Governed multi-prompt set + per-channel resolution/delivery

**Type:** `NEW` | **Module:** `MK+M2` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-06-25

- **Vision:** Generalize the single hardcoded worker prompt into a governed *set* of system prompts (MK-owned) plus a resolution layer that binds the right prompt per channel / profile / context. **MK = content authority, M2 = resolution, S2/S5 = delivery.** A new capability (multi-prompt + resolution), not consolidation — distinct from BL-026.
- **Today (IST 2026-06-25):** exactly one worker prompt (`worker_instructions.yaml`, loaded once by M2 → BootstrapSlots → S5). S2 injects no chat prompt (pure transport/format layer); MCP relies on the cloud model's own prompt. The resolver core already exists (M2 startup load + bootstrap mapping) — this BL generalizes it from one hardcoded prompt to a selectable set.
- **Scope boundary:** structure + resolution + delivery only. UI *mutation* of prompts is NOT here — that is the separate deferred editable-prompt BL (BL-026 Scope-Revision), which would sit *on top* of this. Cross-link both ways.
- **Dependencies:** **BL-026 Slice A** — build the resolution layer on the consolidated single source, not on today's 4-site fragmentation. Synergy with BL-001 Slice 1 (its named-segments-per-source observability model already carries multiple prompt sources).
- **READY-Gate (σ-Pivot):** a *concrete* second prompt that is actually needed — a real chat-persona requirement, or a second worker-prompt variant per profile/task-type. No multi-prompt infrastructure without an active consumer. Until then: park (same discipline as BL-063).
- **Triangle-Pflicht:** YES (governed surface + cross-module ownership/flow: MK content authority, M2 resolution point, S2/S5 delivery contract).

---

<!-- #BL-084 -->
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
- **Not in scope:** contract / renderer / bounds (BL-069); single-path command completeness (BL-082); transport alternatives (dissolved BL-028 → andocked at BL-006).
- **BL-099 anchor (delivered 2026-07-08):** the write-family existence-precondition rule is now normative — `target_pre_hash` present ⇒ existence asserted ⇒ absence at execution = typed `integrity`/`target_gone` failure (reason prefix `target_gone:`); `pre_hash` absent ⇒ create allowed. Move-overwrite policy MUST adopt this axis (`workspace/Finished/BL-099_Target_Gone_Concept.md` §4); do not drift.
- **Cross-link:** **BL-082** (parent — the completeness BL that deferred this); **BL-069** (contract foundation); **BL-062** (access model, if destination governance reshapes).

---

<!-- #BL-085 -->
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
- **Not in scope:** multi-device-aware start / device identity / per-device orchestration (→ BL-036 Stufe 3); toolchain migration (BL-109 — runs BEFORE this BL).
- **Cross-link:** **BL-036** (Stufe 3 hard-depends on this bootstrapper); **BL-062 AP-3.5d** (the launcher bug that triggered this BL); **BL-109** (uv migration — the toolchain this BL builds on); **BL-113** (containerized stack — potential MUTUAL EXCLUSION, see andock).
- **Andock (BL-113 genesis, 2026-07-13) — reconcile with the container operating model:** BL-113 (full-system Docker/Compose stack, variant b) and this bootstrapper solve the SAME problem from opposite ends — "start Gepetto cleanly, everywhere". A `docker compose up` is a competing answer to an engine-independent `Gepetto.exe`/launcher. If BL-113 ever activates, do NOT build this bootstrapper into a shape the container model throws away; the two must be reconciled at concept start, not built in parallel. Currently BL-113 is parked behind its READY-Gate, so this bootstrapper proceeds — but check BL-113's status before cutting scope, and prefer designs that survive a later container pivot (e.g. a thin Python entrypoint reusable inside a container CMD vs. a Windows-only `.exe` wrapper).
- **Andock (BL-081 research dissolution, 2026-07-13):** concept this bootstrapper against the **uv world**, not the `.ps1`/venv status quo — after BL-109, `uv sync` reconstructs the venv deterministically from `uv.lock` and `uv run -m Gepetto...` starts modules without activation magic; venv discovery + activation fragility drop out of this BL's problem space. Expect substantial scope shrink; re-cut the scope at concept start against the then-live toolchain.
- **Andock (BL-109 AP-2/AP-4, 2026-07-13) — delegate Python management to uv:** BL-109 leaves the `setup.ps1` Python-bootstrap (step 2: probe system Python ≥3.12, winget-install `Python.Python.3.14`) UNTOUCHED — it only swaps venv+pip for `uv sync`. But `uv python install` can manage the interpreter itself (per `.python-version`), which would make the entire system-Python probe + winget dependency in `setup.ps1` OBSOLETE. That is a bootstrap behavior change, not a frozen cutover, so it was deliberately kept out of BL-109. This BL should consider dropping the winget-Python path entirely and letting uv own interpreter provisioning — one fewer external dependency, aligns with the operator's "as few rigid dependencies as possible" principle. Re-evaluate against the then-live `setup.ps1` (BL-109 will have already converted its venv/install half to uv).
- **Andock (BL-109 AP-4, 2026-07-13) — stable indirect MCP entrypoint (no hardcoded venv path):** BL-109's venv relocation (`Gepetto\venv` → repo-root `.venv`) silently broke EVERY external MCP client, because each hardcodes the interpreter path in its own local start config: `external_1` Claude Desktop (`claude_desktop_config.json`) + `external_2` ChatGPT tunnel (`EC/Tools/OpenAITunnelclient/start_chatgpt_mcp.cmd`) both pointed at the dead `Gepetto\venv\Scripts\python.exe`. Fixed by hand per client, but the pattern is fragile: any future venv move (BL-111 interpreter bump, BL-113 container, a fresh checkout) breaks all external bindings again, invisibly (these configs live outside the tracked repo, so no grep catches them). **This BL should provide a stable indirect launcher** (e.g. a `gepetto-mcp` shim / entrypoint that resolves the venv itself) so external clients reference a fixed command that never moves. Fits the bootstrapper's "one clean entry point" goal; also relevant to BL-106 (client registration) if adapter provisioning becomes managed.
- **Andock (BL-062 AP-7, 2026-07-03) — empty-string ENV override semantics:** `config/loader.py` reads ENV overrides inconsistently: the merge (`:217`) treats `GEPETTO_SPARK_ENDPOINT=""` as a *set* override (`env_value is not None` → `spark.endpoint=""`), while `spark_endpoint_is_defaulted` treats empty-string ENV as *no* override (truthiness). Consequence: an empty endpoint ENV (real case: a start script exporting an unset var → `""`, or a `.env` line with no value) silently sets `spark.endpoint=""` — Spark unreachable — **without firing the defaulted-warning**. Same silent-failure class this BL exists to kill; belongs here because BL-085 rebuilds the `load_config` + `spark_defaulted_warning` + ENV-export surface into a shared Python entrypoint, so the convention is decided once, in the layer that owns it. **Decision (operator + Triangle, 2026-07-03):** empty or whitespace-only ENV value = **unset**, uniform across **all** `GEPETTO_*` runtime-config overrides (not just the Spark endpoint); a set-but-empty override is ignored **and warned**. No ad-hoc truthiness — both merge and warn read ENV through **one central helper** (`read_env_override()`), the single source of ENV-read semantics (same "one validation source" discipline as `is_valid_binding_value`). **Acceptance:** (a) `GEPETTO_SPARK_ENDPOINT=""` must NOT set `spark.endpoint=""` — it falls through to the default; (b) a set-but-empty `GEPETTO_*` override emits a warning; (c) the same empty=unset semantics apply to every `GEPETTO_*` override, via the shared helper. **Scope caveat:** if BL-085 slips far enough that the live AP-3.5d warning starts producing *actively wrong* warnings before BL-085 runs, split this into a standalone config fix rather than waiting. **Andock (BL-052A-S1 AP-4, 2026-07-20):** the gate evidence-root key already implements the ruled semantics as a per-key opt-in (`ENV_EMPTY_AS_UNSET` set in the loader) — when this BL builds `read_env_override()`, fold the gate key onto the central helper and retire the per-key set; the 8 pre-existing keys still apply empty strings (live inconsistency this BL kills).
- **Andock (BL-087 Triangle, 2026-07-05) — tunnel-client upgrade policy:** BL-087 ships OpenAI's `tunnel-client` (v0.0.10, SHA256-verified GitHub release) as a machine-local interface (`Gepetto/EC/Tools/OpenAITunnelclient/`, whole dir gitignored, manual desktop-shortcut start; UI start/stop split to BL-094). The ongoing *upgrade discipline* — release-check cadence + who owns long-term SHA256 re-verification on each version bump — is operations scope, not BL-087's, and belongs here because BL-085 rebuilds the launcher/start-tooling surface. Minimal alternative if BL-085 slips: a one-line note in the master.md §3 Golden-Path at BL-087 close. Low urgency (v0.0.10 works; no forced upgrade).
- **Andock (BL-087, 2026-07-06; Caddy-path portion done in BL-109 AP-4, 2026-07-13) — Caddy relocation + version refresh:** Caddy housekeeping on BL-085's surface (`setup.ps1`, `runtime.json` `caddy_bin`, `EC/caddy/README.md`, the vendored 49MB binary): **(a) relocate** `EC/caddy/` -> `EC/Tools/caddy/` for structural consistency (flat `EC/caddy` is unfortunate; the tunnel set the `EC/Tools/` precedent). **[DONE in BL-109 AP-4]** the dead `tools/caddy/` path in `setup.ps1` (lines 709/721, `$CaddyBin` + `$Caddyfile`) that never matched the live `EC/caddy/` path is FIXED — both now point at `$BundleRoot\EC\caddy` (the false "Caddy not found" WARN surfaced during BL-109's setup.ps1 verification). **[STILL OPEN]** the matching dead `tools/caddy/` reference in `.gitignore:86`; and **(b) version refresh** — pinned Caddy is **2.10.2** (`EC/caddy/README.md`), a newer release exists (**2.11.4** seen 2026-07-06); bump the binary + refresh the README version/SHA pin. **At implementation: verify the then-latest Caddy release + its SHA256; do NOT hardcode 2.11.4.** NOTE: if the relocation (a) to `EC/Tools/caddy/` happens, the setup.ps1 path just fixed must move again with it — keep the two in sync. Low urgency.
- **Andock (BL-087, 2026-07-06) — launcher pins 5.1 for all services regardless of invoking shell:** IST of `Start_Gepetto_Workbench.ps1` confirms all 5 services are spawned via `powershell.exe` (Windows PowerShell 5.1), never `pwsh`: Legacy mode `New-ServiceScript` (:472-497) → temp `.ps1` → `Start-Process -FilePath "powershell.exe"` (:345); WT mode the single `wt.exe` command launches all 5 with `powershell.exe -File` (:511). So even when the operator runs the launcher from a **PowerShell 7** terminal (the parent process is then `pwsh`), every service child is forced back onto 5.1 and its encoding/quoting rules — the exact source of the em-dash/here-string fragility in this BL's genesis. The engine-independence rebuild must make the service shell **explicit and consistent** (target one engine, don't silently inherit-parent-but-spawn-5.1). Observed by operator as "one process on new PowerShell, others on old" = the pwsh parent vs the 5.1 service children.
- **Andock (BL-052A Discovery design, 2026-07-19) — reuse the Discovery library, no second scanner:** BL-052A builds device-inventory scanning as a **standalone library** (device-local scan of models/containers/runtimes/hardware facts; versioned platform-neutral snapshot schema; trigger-agnostic, read-only, idempotent; empty-baseline delta = valid case), hosted in the device agent + aggregated by **EC/Discovery (D1)** (on-demand, no DB, no delta — delta is E³'s; deliberately NOT an S-number: the S-series is operative services, Discovery is a non-operative future-facing module — operator naming ruling 2026-07-19). The Bootstrapper's install-time discovery (which hardware platforms / runtimes / LLMs exist on a fresh machine) MUST reuse this library standalone — never build a second scanner. Snapshot format + library location: see BL-052A concept.

---

<!-- #BL-091 -->
### BL-091 — Progressive Tool Disclosure (summary-first, schema-on-demand)

**Type:** `FEAT` | **Module:** `EC` | **Component:** `S5` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-07-04

- **Genesis / trigger (2026-07-04, BL-090 concept discussion):** Carved out of BL-090 Phase-1 scoping. Operator question: at ~50 tools, how do weaker local LLMs avoid loading every tool at once? Established: a selection summary is *already* delivered today, but it is welded to the full parameter schemas and paid upfront — the model selects from the descriptions while already carrying all full schemas in context. Selection works; saving does not. The description answers "*which* tool" (needed for all, to choose); the schema answers "*how* to call it" (needed only for the few actually used).
- **Goal:** a runtime summary-first / schema-on-demand mechanism — a client first receives only the compact per-tool selection text, and full parameter schemas are loaded only for the tool(s) it actually invokes. Protects weak local-LLM context on two axes: token budget (schemas dominate cost, esp. git/SQL) **and** selection accuracy (fewer concurrent full schemas → fewer confused/invented calls).
- **Why NOT part of BL-090:** BL-090 is a metadata-ownership refactor (definition side, behavior-preserving, byte-identical projections). This BL adds *runtime behavior* — a load/expand protocol, client-side support, per-turn schema injection — and depends on a measurement that does not exist yet. Different disease; AP-scope follows the disease. BL-090 makes disclosure **possible** (canonical summary ingredients: `toolset` membership + `mcp_docstring` compact summary + `mcp_hint` risk + grants); this BL makes it **happen**.
- **Scope:** (1) **Measure first** — close the IST gap: `estimate_tokens()` counts messages only, not the tool-schema array (`worker_loop.py`), and bootstrap budgeting ignores tool-schema cost (`preflight.py`); no optimization until the number is measured. (2) Define the **summary projection** — derived from BL-090 fields, no persisted structure, no second authority. (3) Define the **disclosure protocol** per host type: local LLMs (Gepetto is host → per-turn schema injection, the first real consumer) vs MCP hosts (a summary/describe surface + whether the host does reliable lazy/dynamic tool loading — a host-capability question). (4) Visibility stays a projection of MK grants — never a second authority source.
- **Risk Axis:** worker-context integrity (tool-schema token overrun → history truncation / degraded selection); selection correctness on weak models.
- **Affected (preliminary):** `EC/contracts/capability_manifest.py` (summary projection, from BL-090), `EC/workerbee/tool_schema.py` (per-turn subset/summary injection; `format_openai_tools(tool_names=...)` already supports subsets), `EC/workerbee/worker_loop.py` + `EC/workerbee/preflight.py` (tool-schema token accounting), `EC/file_service/adapters/mcp_adapter.py` (optional MCP summary/describe surface). Governance reads grants, adds no authority.
- **Dependencies:** **BL-090 merged** (supplies the canonical summary ingredients + `toolset` field). Overlaps **BL-077** (worker pre-call token guard / context resilience) — the token-measurement step is shared; sequence so the measurement lands once.
- **Activation trigger (σ-gate):** a git / SQL / browser ToolSet lands **or** measured tool-schema token cost exceeds a budget. Not built on spec — built when tool volume or a measured number forces it.
- **Triangle-Pflicht:** likely YES — CROSS (worker + adapters + host protocol), new runtime mechanism, per-host asymmetry (Gepetto-host per-turn injection vs MCP-host lazy-load capability).
- **Why IDEA:** needs the token-measurement IST + an MCP-host lazy-load capability check + a concept before it is plannable.

---

<!-- #BL-094 -->
### BL-094 — Tunnel UI start/stop control (ChatGPT external_2 in ClientLauncher tab)

**Type:** `FEAT` | **Module:** `EC` | **Component:** `—` (UI + router) | **Scope:** `CROSS` | **Size:** `M` | **Maturity:** `IDEA` | **Last verified:** 2026-07-05

- **Genesis / trigger (2026-07-05, split from BL-087 concept):** BL-087 integrates ChatGPT as `external_2` and ships a **manual** desktop-linkable tunnel-start file. Making the tunnel **UI-managed** (Start/Stop/Status in the launcher tab, like an internal runtime) was deliberately split out here because it needs a **local process-spawner that the repo does not have**: the Router never spawns OS processes locally — it delegates all process control over HTTP to a device-local **Agent2** (`/runtime/exec-script`); there is no `subprocess`/`Popen` anywhere in-repo (BL-087 Stufe-2 IST, `runtime_manager.py` / `_agent_helpers.py`). The tunnel-client runs **locally on ProArt**, so its start/stop needs the ProArt-local agent that **BL-036** builds.
- **Hard dependencies:** **BL-036** (Internal_1 = ProArt + **Agent_1** — the local spawner; without it there is no in-repo way to start a local process) **and BL-087** (external_2 provisioned, Governance-tab-visible, manual tunnel start proven). Cannot start before both.
- **Goal:** a Start/Stop/Status control for the tunnel-client in the launcher tab so external_2/ChatGPT's tunnel is UI-managed — core Gepetto start stays untouched (a broken/outdated tunnel must never affect boot); the tunnel is an optional external access surface toggled from the UI.
- **Operator model (decided 2026-07-05):** rename the `RuntimeLauncher` tab to **`ClientLauncher`** — client-centric: internal clients start their LLM under their runtime; the external ChatGPT client gets Start/Stop for its tunnel. One tab, per-client the appropriate start mechanism.
- **Reusable (BL-087 IST, `runtime-launch-panel.js` + `runtime_manager.py`):** the accordion-per-client renderer + button-handler wiring; the lifecycle shape (state-machine, `try_begin_load` 409 single-flight, `_operation_lock`, cooperative cancel, idempotent stop, health-poll-with-backoff); the roster-driven `/ops/clients` render. **Filter to relax:** the hardcoded `client_id.startsWith('internal_')` at `runtime-launch-panel.js:159-162` blocks external clients from the tab today.
- **Net-new:** (a) an external_2 runtime-less body variant (plain Start/Stop/Status, no profile/params — analog to the Ollama read-only panel); (b) a thin `/router/api/tunnel/start|stop|status` route (analog to `/api/ollama/start`); (c) the actual local `tunnel-client.exe` spawn via Agent_1 `exec-script` (the BL-036-provided mechanism), with logging to file.
- **Config + persistence (inherited from BL-087 S2-5, deferred to here):** BL-087 deliberately introduced **no** `paths.tunnel_client_bin` config key — its manual start file is self-contained, so nothing in Gepetto's config depends on the tunnel. When THIS BL adds the config/UI binding, one BL-087 item lands here (the second moved on, see below):
  - **(Teil A) loader tolerance:** the tunnel binary is gitignored (fetched, machine-local) — a fresh checkout lacks it. Whatever introduces `paths.tunnel_client_bin` must handle a missing binary **tolerantly** (warn, NOT fatal like caddy `Start_Gepetto_Workbench.ps1:201-217`); a missing/broken tunnel must never block Gepetto boot (external_1 does not need it). The fence only becomes relevant here because BL-087 introduced no config dependency.
  - **(Teil B) provisioning persistence — DELIVERED by BL-079 (closed 2026-07-13, tag `bl-079-data-consistency`):** external_2's provisioning is reconstruction-persistent — workspace_root/display_name/description/visibility from `client_topology.local.json`, approval grants from `authz_manifest.json` (universal revoke-to-0/0 posture on rebuild, re-grant via UI); `apply-topology` restores everything, the manual master.md §3 recipe is retired. THIS BL simply consumes that.
- **Affected (preliminary):** `EC/ui/js/panels/runtime-launch-panel.js` (+ renderer/overrides; tab rename + external body variant + filter relax), `EC/router/api/` (new tunnel route), the Agent_1 spawn path (BL-036), `master.md` §3 (UI-managed tunnel start supersedes the manual file); plus the config key + loader tolerance above (provisioning persistence moved to BL-079).
- **Triangle-Pflicht:** YES (CROSS — UI + router + agent boundary; process-lifecycle semantics for an external client).
- **Why IDEA:** hard-depends on BL-036 (Agent_1), not yet built; the local-spawn mechanism is defined by BL-036, not here.
- **Not in scope:** BL-087's governance/provisioning/manual-start (done there); BL-036's agent build itself; auto-start-with-system (a UI toggle is the chosen model, not launcher-sequence integration — that stays out per the BL-087 decoupling decision).
- **Cross-link:** **BL-087** (provides external_2 + manual start this BL upgrades to UI-managed); **BL-036** (provides Agent_1, the hard prerequisite).

---

<!-- #BL-106 -->
### BL-106 — Client & Agent Registration (device model, client↔agent link, agents registry)

**Type:** `NEW` | **Module:** `CROSS` (MK governance.db + EC agents) | **Component:** `—` | **Scope:** `ARCH` | **Size:** `L` | **Maturity:** `IDEA` | **Last verified:** 2026-07-11 | `PROTECTED`

- **Vision (operator brainstorm 2026-07-11, refined in BL-029 scope discussion):** the registration process that makes a hardware device a usable Gepetto client: (1) discovery of hardware + software (base data feeding the Assessment Center — **E³ GATE** since the 2026-07-19 placement ruling), (2) client naming/creation, (3) agent assignment. Prepares the fully automated chain (device discovery → agent deployment → runtime start) — automation triggers themselves are downstream.
- **Ownership (Triangle single-owner ruling, 2026-07-11):** this BL is the **persistent-model OWNER** of the client↔agent relationship and the agents registry. BL-036 states requirements and consumes; BL-029 delivered the deployment contract without persistence (its C-4).
- **Guiding invariant (corrected):** every **internal device-client** mandatorily carries an agent (internal client = hardware device + local LLMs = agent). **External clients (external_1/2…) carry none** — the client→agent link must be optional or client-type-gated, never universal.
- **Data model direction (decides the BL-036 α/β/γ question, docked there as requirements input):** clients table holds identity + link; a **separate agents table** (≈ Variante γ) holds agent detail — hardware profile, OS, deployed models, endpoint, versions. Semantic rationale: clients are *callers* in the governance model; agents are *callees* (service topology) — wedging callees into the caller table would muddy the BL-063 caller-identity discipline.
- **Ready inputs delivered by BL-029:** `/info` endpoint (agent_version, bundle_version, release_id, platform, target_type + provisioned identity fields), on-device `identity.json` (EC-owned advisory; authoritative client identity stays `governance.db`/MK-owned — fence in BL-029 D-8), separate agent/profile versioning, `deployment_targets.local.yaml` binding schema (the gitignored transitional form this BL's DB supersedes).
- **Andock (BL-052A Discovery design, 2026-07-19) — registration consumes the Discovery library/snapshot, no second scanner:** BL-052A delivers the device-inventory **library** (agent-hosted scan) + **EC/Discovery (D1)** (on-demand aggregation; non-operative module class, not an S-service) with a versioned platform-neutral snapshot schema; empty-baseline delta (fresh device, nothing registered) is a designed-valid case. This BL's step (1) discovery MUST consume that snapshot as its base data — registration adds naming/creation/agent-assignment on top, never re-scans. Restart-scan UX (operator vision: on Gepetto start, Discovery detects changes and asks "register new client? send new LLMs to assessment?") is wiring on the same snapshot + E³ delta — belongs here/UI-BL, not in the scanner.
- **Scope boundary:** registration process + data model + provisioning path. NOT: the deploy channel (BL-029), multi-device runtime orchestration (BL-036), automation triggers (later chain), assessment logic (E³ GATE).
- **Consumers:** BL-036 (multi-device backend reads the client→agent resolution), later automation chain, E³ GATE Assessment Center (hardware base data).
- **Andock (BL-052 W6-B, 2026-07-29) — downstream vision, no pre-build:** this device database becomes the authoritative source of the device-bound ResolvedLaunchV1 fields BL-052 introduced (bind_host/bind_port, mounts, gpu_request, ulimits, ipc/network mode, secrets_source_path) — a new supplier for existing fields, no schema rework (additive omit-absent hashing already guarantees cheap extension). A later scout-agent BL consumes these device facts for coarse HF/model candidate selection (hypothesis, harvest-source with provenance "scout@version"); fine assessment = the existing BL-052 path (does it fit, does it start, what performance) with the status ladder COMMAND_READY → SCRIPT_READY → EXECUTABLE_VERIFIED separating claim from observation. Explicitly NO pre-implementation inside BL-052 (σ-pivot); the seams (additive RL fields, per-parameter provenance, stage separation) are the entire preparation.
- **Naming conventions (docked 2026-07-11, operator question at AP-7):** BL-106 owns the ID conventions for `device_id` (and revisits `agent_id`). Design space: opaque (UUID) vs. structured-readable (`<device>-d<seq>`, lean) vs. hybrid prefix+random. Iron rule regardless of choice: IDs are FORMED from context at assignment but never DERIVED/updated from context afterward — assigned once, frozen forever (hostname/IP changes never touch them). Also decide: assignment authority (operator now, registration process later), uniqueness enforcement (DB constraint), and whether `agent_id` stays identity-coupled (`agent_internal_N` has the same rename weakness) or derives from device_id. Pre-BL-106 assignments (e.g. `spark-509a-d001`) are grandfathered values, not the convention.
- **Why IDEA:** discovery mechanics, provisioning UX (CLI vs. UI), and the exact schema are undesigned; Triangle-pflicht (ARCH — touches identity model).



---

<!-- #BL-107 -->
### BL-107 — UI Caller Principals (caller↔slot binding on M² UI rails)

**Type:** `ARCH` | **Module:** `M2+EC` | **Component:** `—` | **Scope:** `CROSS` | **Size:** `M` | **Maturity:** `IDEA` | **Last verified:** 2026-07-12

- **Genesis (2026-07-12, BL-063 Triangle v0.3→v0.4 scope reduction):** BL-063 delivers rail authentication (fail-closed, S1 discipline) + roster-validated slot routing on M²'s UI execution/result rails — but the flow remains `client chooses slot → server verifies slot exists → server uses chosen slot`. **This BL owns the residual: caller-to-slot BINDING** (server-bound caller identity per slot), closing what remains of the BL-103 §4.5 deviation after BL-063's narrowing.
- **Why not solved in BL-063 (evidence, do not re-litigate):** on the interim browser Workbench all panels share one origin/host/Caddy path — IP-based resolution physically cannot distinguish slots (3× independently confirmed: Claude review + two blind counter-designs, SOL 5.6 + Gemini). Browser session tokens were weighed and rejected for the interim UI: the bootstrap slot claim stays client-asserted (once per session instead of per request) and same-origin panels share storage — contract hygiene, not a security boundary, at the cost of token lifecycle + a bootstrap-before-rehydrate handshake inside the sensitive BL-103 polling path.
- **Hard dependency:** **native Gepetto UI** (Windows app, no BL yet — this card is its first dependent). A native client authenticates as a real OS process; the binding mechanism is designed against those capabilities, not retrofitted onto the browser.
- **Goal:** M²'s UI rails resolve the caller-to-slot binding server-side; `client_slot` stops being a client-selected input on execute/result. Anti-IDOR `unknown` collapse then becomes a genuine caller-isolation guarantee (today: store property only).
- **Substrate notes (exists, unwired):** M² session manager (`sess_<16hex>`, persisted `access.db.sessions`, keyed by client_id — `M2/identity/session_manager.py:90-105`); S1 process-anchor pattern (external-client provisioning, `identity_resolver.py`); BL-063's rail gate + roster validation as the layer this builds on. Mechanism candidates (decide at concept, per native-UI capabilities): process anchor per app instance, slot-bound tokens on the session-manager substrate.
- **Result Store impact:** binding must preserve the composite key `(client_slot, correlation_id)` per-panel isolation + slot-keyed rehydrate (BL-063 D9 — the collapse trap is documented there).
- **Cross-links:** **BL-063** (closed 2026-07-12, tag `bl-063-trace-context` — delivered the rail gate + roster validation this BL builds on and rewrote the §4.5 deviation; history: git + `workspace/BL-063_Concept_TraceContext.md`), **BL-106** (client/agent identity model — caller-identity discipline consistency).
- **Andock BL-063 close-out (2026-07-12):** S5s hartkodierte Governance-Identität `ACCESS_CLIENT_ID = "internal_2"` (`EC/workerbee/approval_polling.py`, single owner; `tool_executor` importiert sie) bleibt bekannte Debt der Identity-Familie: erreicht die Caller-Identity-Propagation den S5→S1-Pfad, ersetzt propagierte Identität diese Konstante. Re-homed hierher, weil BL-063 (früherer Träger der Notiz) aufgelöst ist.
- **Why IDEA:** the native UI does not exist; mechanism choice is premature until its process/auth capabilities are real. Triangle-Pflicht: YES (ARCH, identity model).

---

<!-- #BL-112 -->
### BL-112 — ruff Adoption (sole linter + formatter)

**Type:** `FEAT` | **Module:** `INFRA` | **Component:** `—` | **Scope:** `LOCAL` | **Size:** `S` | **Maturity:** `READY` | **Last verified:** 2026-07-13

- **Genesis:** Spin-off of **BL-081** (dissolved 2026-07-13; decisions D4 + D5). Last step of the sweep by operator sequence.
- **Goal (D4):** ruff as the sole linter + formatter — no black, ever (mixing formats churns). Minimal low-noise core in pyproject.toml: `select = ["F", "E4", "E7", "E9", "I"]`, `ignore = ["E501"]` (line length stays the formatter's job), `target-version` = the live interpreter at execution time (py314 — BL-111 landed World-2 on 3.14.6, matching World-1; not the originally-assumed 3.13). Rule-family expansion (`B`, `UP`, `SIM`) later, separately, only on felt need.
- **Rollout:** `ruff format` sweep over the whole repo as **one isolated commit** (zero logic mixed in — reviewability), then `ruff check --fix` in small reviewed batches. Deliberately a NEW quality gate, not a replacement of an existing one — the initial churn cost is accepted (operator decision 2026-07-13).
- **Historical type-checking decision (D5, 2026-07-13):** BL-112 itself introduces no type checker and remains Ruff-only. The former "pyright first / ty later" selection is reopened by the operator-directed comparative assessment in **BL-120** (Basedpyright vs Pyrefly vs ty; Pyright reserve). Any type-checker adoption remains outside BL-112 and requires BL-120 evidence plus a separate integration decision.
- **Acceptance:** ruff config in pyproject.toml; format-sweep commit + lint-fix commits; full suite green after each; how-to line in master.md if ruff joins the routine loop.
- **Dependencies:** **BL-109** (soft — config home is pyproject.toml).
- **Why READY:** config decided by research; execution-only.

---

<!-- #BL-113 -->
### BL-113 — Gepetto as Containerized Stack (full-system Docker/Compose operating model)

**Type:** `RESEARCH` | **Module:** `INFRA` | **Component:** `—` | **Scope:** `ARCH` | **Size:** `XL` | **Maturity:** `IDEA` | **Last verified:** 2026-07-13

- **Genesis (operator question, 2026-07-13, during BL-109 concept discussion):** while deciding the uv project root, the operator raised whether Gepetto should be conceived as a Dockerized system — and, separately, whether `Gepetto/` should become a distributable Python package. Both are operating-model / packaging-layer questions that must NOT be smuggled into the frozen-version toolchain migration (BL-109). Parked here as their own ARCH decision. Operator direction: **variant (b)** — containerize the WHOLE system (dev + runtime services as a Compose stack, an operating-model shift), NOT merely (a) Spark-deployment-via-container.
- **Two distinct axes (do not conflate — the genesis confusion to resolve up front):**
  - **Package** (`[build-system]`, `pip install gepetto`, produces a wheel): how the *Python code* is bundled + made importable/installable. Inner layer. Today Gepetto is a **virtual project** (`package = false`, BL-109 Decision D) — code imports as `Gepetto.*` from project root `D:\Lab`, not built into a wheel.
  - **Docker** (image = OS + interpreter + system libs + code + start): how the *whole runtime environment* is bundled. Outer layer. A Dockerfile typically *installs the package into itself* (`RUN uv sync --locked`). They **stack, not compete** — the real decision is whether the inner package layer is even needed or whether copy-code + `uv sync` in the container suffices.
- **Scope (variant b — full-system):** the 5 Windows services (Access/Router/S5/M²/Caddy) + their orchestration as a `docker-compose` (or equivalent) stack; the Spark side (Device-Agent, Ollama) as its own containerization question; the dev-loop (how the operator runs + hot-reloads under containers). This is a **replacement of the current native-process operating model** (`Start_Gepetto_Workbench.ps1` + per-service PowerShell), not an addition — hence XL + ARCH + full Triangle.
- **Why uv (BL-109) is the right foundation, not a blocker:** a uv-based Dockerfile is current best practice (`COPY pyproject.toml uv.lock` → `uv sync --locked --no-dev` → deterministic, cache-friendly, reproducible builds). BL-109 makes this BL *easier* regardless of outcome and forecloses nothing. Container work should build ON the uv lock, so this BL hard-depends on BL-109.
- **Sub-question docked here (distributable package):** whether `Gepetto/` becomes a real built package (`build-system`, entry-points, possible `Gepetto.X` → relative-import refactor) is the inner-layer half of the same genesis question. Decide it together with the container model — a Compose stack may or may not need the wheel layer. Do NOT open as a separate card; it lives here.
- **Structural debt delegated here (Triangle ruling, BL-109 v0.2 review, 2026-07-13):** BL-109 deliberately kept the FLAT layout (`D:\Lab\Gepetto\`, import name `Gepetto.*`) and `package = false`, and this BL owns every structural follow-on. Both reviewers (ChatGPT + Gemini) confirmed: (1) the BL-109 project root `D:\Lab` does NOT need relocating for any container/package move — a later `src/` layout moves only the import package under `src/gepetto/`, `pyproject.toml`+`uv.lock` stay at `D:\Lab` (PyPA src-vs-flat model); (2) **`src/` layout** — real benefit is packaging/test discipline (no accidental CWD-`sys.path` imports; tests hit the installed package), NOT container-ease; adopt only when a real built-package consumer exists; (3) **`[build-system]` + build backend** (`uv_build` / hatchling / setuptools; single vs. multiple service-packages) — a genuine ARCH choice, decide when this BL knows what it builds; (4) **lowercase import rename** `Gepetto.*`→`gepetto.*` — PEP-8-nice but not required (valid identifier; distribution-name `gepetto-os` can already be lowercase while import stays `Gepetto`); rename is *equally* expensive now or later (uv adds no lock-in on the source folder name), so no urgency. **The real BL-113 decision point is NOT "where did the host venv live" but: run containers from copied source, OR build Gepetto as installable wheel(s)?** `package=false` flips only when a concrete consumer appears (installable CLI entrypoints / source-free runtime image / tests-against-wheel / distribution outside the checkout).
- **Lock-scope note (from BL-109):** BL-109 keeps `uv.lock` UNIVERSAL (no `environments` fence) precisely so this BL's Linux/ARM64 container path inherits a cross-platform lock for free; verify Linux/ARM64 installability on the real target, never derive it from the Windows freeze.
- **READY-Gate (σ-Pivot):** no active consumer yet. Concrete triggers that would pull this: BL-036 (multi-device) creating multiple heterogeneous target environments where native per-OS setup bites; the native bundle channel (BL-029) hitting a real limit; or an operator need for one-command reproducible bring-up on a fresh machine. Until a trigger fires: park. No containerization without a felt need — same discipline as the dissolved BL-081.
- **E³ self-improvement sandbox (operator, 2026-07-13) — a likely strong σ-consumer:** the planned E³ module does autonomous self-improvement in a **mirrored, isolated Gepetto instance** (E³ edits + tests Gepetto's own code in a sandbox before promotion). That IS the container use-case: a deterministic, host-isolated, fast-to-spin-up, throwaway Gepetto copy — exactly what `uv.lock` (BL-109) + container isolation (this BL) provide. If E³ reaches the roadmap, it fires this READY-Gate. **Secondary link to the package-mode question:** if E³'s sandbox wants Gepetto as a BUILT, installed package (not a copied source tree), that is the concrete consumer that flips `package = false` and justifies the `src/` layout — turning the deferred structural decision (see the structural-debt andock above) from cosmetic into technically-driven. Do NOT design E³ or the sandbox here; only recorded so the container/package decision knows its most likely caller.
- **Cross-links:** **BL-109** (hard dependency — uv/lock foundation the container build reads); **BL-029** (current native deploy channel this would replace/augment on the Spark side); **BL-111** (Spark activate.sh + World-2 pyproject — the deploy surface a container model reshapes); **BL-036** (multi-device — the likely σ-consumer); **BL-085** (Bootstrapper — a container `up` is an alternative to the engine-independent launcher, so the two must be reconciled, not built in parallel).
- **Why IDEA:** operating-model shift with no active consumer; the package-vs-container axes + dev-loop-under-containers + Spark-container question are all genuinely concept-level. Triangle-Pflicht: YES (ARCH — touches the whole run/deploy model).

---

<!-- #BL-118 -->
### BL-118 — Deterministic Test Impact Gate

**Type:** `FEAT` | **Module:** `E3` | **Component:** `impact` | **Scope:** `CROSS` | **Size:** `M` | **Maturity:** `CONCEPT` | **Last verified:** 2026-07-27

- **Concept:** APPROVED v1.0 (2026-07-27) at `workspace/BL-118_Impact_Gate_Concept.md` — **supersedes this card entirely.** Do not plan or implement from this card; the concept is the sole truth (frozen IST §2, closed decisions D1–D14 in §4). Earlier card content (INFRA module, BL-052 calibration pilot, merge-conflict trigger wording) is obsolete — replaced by concept D6, D12, D13.
- **One-liner (triage only):** given a Git diff, deterministically select the T1 test set with a reason per file, or fail closed to T3; mechanism owned by E³ (`Gepetto/E3/impact/`), policy by MK (`impact_policy.yaml`); ships ADVISORY.
- **Sequencing:** blocked by BL-052 merge → BL-119 (repo hygiene); AP-0 re-cuts branch `feature/bl-118-impact-gate` + worktree per BL-119 rules.
- **Closure:** this card is deleted at concept AP-9 per BL closure rule.

---

<!-- #BL-119 -->
### BL-119 — Repo Hygiene: Workspace PM-Repo Split + Central Agent Contracts

**Type:** `CHORE` | **Module:** `INFRA` | **Component:** `—` | **Scope:** `CROSS` | **Size:** `S` | **Maturity:** `READY` | **Last verified:** 2026-07-27

- **Genesis:** BL-118 parallelization exposed three structural defects: (1) governance docs (master.md, BacklogMaster, concepts) are trapped inside code branches — the current operational state is invisible from any other branch/worktree; (2) CLAUDE.md/AGENTS.md are gitignored → untracked → physically absent from every additional worktree (an agent started there is contract-less); (3) parallel worktrees would duplicate venvs and agent files.
- **Goal:** One central, always-current PM layer valid for all repos/worktrees; the code repo reduced to pure code + build files; exactly one venv and one canonical copy of each agent contract.
- **Design (operator-ratified 2026-07-27, session BL-118):**
  1. `D:\Lab\workspace` becomes its own git repo (PM repo). In the code repo: `workspace/` added to `.gitignore`; history stays in git, no rewrite. Doc paths unchanged.
  2. Canonical CLAUDE.md + AGENTS.md **move into the PM repo** (central contract for all repos/worktrees, analog master.md). Each code-repo root keeps a tracked 3-line stub pointing to `D:\Lab\workspace\CLAUDE.md` / `AGENTS.md`. Contracts switch governance references to absolute paths (sibling worktrees have no local workspace/).
  3. Git root **stays `D:\Lab`** — no move to `D:\Lab\Gepetto`: `Gepetto.*` imports bind the package name to the directory name (worktree dirs would break imports); tests/, pytest.ini, .coveragerc, pyproject.toml, uv.lock live at root by design.
  4. venv: single shared venv via `$env:UV_PROJECT_ENVIRONMENT = "D:\Lab\.venv"` in sibling worktrees; valid while uv.lock is identical across branches (dependency-changing BLs touch pyproject/uv.lock = global-infra caution anyway).
  5. Agent contracts gain the worktree rules (session 2026-07-27): worktree↔branch exclusivity table, "literal D:\Lab means your worktree root", basetemp set extended per worktree (`pytest-exec-<bl>` / `pytest-scoped-<bl>`, no concurrent canonical gates), stop condition "wrong worktree".
- **Sequencing:** hard AFTER BL-052 merge; hard BEFORE BL-118 implementation start. BL-118 branch/worktree are re-cut afterwards (only the concept commit exists; the concept file migrates into the PM repo where it belongs).
- **Cross-links:** BL-118 (blocked-by BL-119); BL-052 (BL-119 waits for its merge); ChatGPT git ruling 2026-07-27 (worktree/merge flow — folded into BL-118 concept §9, generalized here).
- **Why READY:** all decisions ratified in-session; remaining work is mechanical (git init/ignore/mv, stub files, contract edits). Triangle-Pflicht: NO — repo/process hygiene, no Target-Architecture surface; the git-flow substance was already reviewed by ChatGPT (PASS WITH CHANGES, 2026-07-27).


---

<!-- #BL-120 -->
### BL-120 — Development Tooling Assessment & Capability Shortlist

**Type:** `RESEARCH` | **Module:** `CROSS` | **Component:** `—` | **Scope:** `CROSS` | **Size:** `L` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-07-30

- **Concept:** DRAFT v0.3 at `workspace/BL-120_Development_Tooling_Assessment_Concept.md` — **sole evolving truth for scope, candidate classifications, comparison groups, deferred tools, AP structure, and the non-normative future-process appendix.** Persisted before Triangle approval by explicit operator ruling so this card can remain thin. No broad tooling campaign is authorized.
- **Completed productivity result:** `pytest-xdist` was compared and integrated during BL-052 (`notOP` dev dependency, `uv.lock`, tests/config, commit); runs were substantially faster and Claude Code gains immediate test-loop productivity. Verdict = KEEP-NOW / EXISTING.
- **Completed negative integration decision:** `pytest-timeout` 2.4.0 preserved full-suite results with no material overhead and worked well serially, but Windows+xdist surfaced a timed-out test as an opaque crashed/replaced worker without the useful timeout stack. Verdict = DIAGNOSTIC-ON-DEMAND only; no installation or canonical enablement.
- **Activation rule:** productivity before diagnosis. Tools whose main output is a new finding/backlog list remain classified but unrun until the operator opens capacity to process their results.
- **Boundaries:** BL-112 remains Ruff owner; BL-118 remains deterministic test-impact owner; no EC capability framework, E³/Epoptis implementation, mandatory new gates, automatic upgrades, or broad fixing of scan findings.
- **Sequencing:** parked while BL-052 is active. Next action is Triangle review of concept v0.3; approval does not activate dormant quality/security/metrics pilots.
- **Why INSUFFICIENT:** the structured draft exists, but Triangle review, live baseline capture, and operator approval remain open.
