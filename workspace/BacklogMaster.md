# Gepetto OS — Backlog Master

**Version:** v0.21.0  
**Date:** 2026-04-20  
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

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|

*Cluster A complete — all items resolved.*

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
| BL-041 | EC/Router rework: streaming, direct connect, discovery | EC | S2 | RESEARCH | ARCH | XL | IDEA | 2026-03-24 |
| BL-043 | Agent reads Registry directly (eliminate YAML spec files) | CROSS | — | RESEARCH | ARCH | XL | IDEA | 2026-04-19 |
| BL-045 | Client identity abstraction (roles ↔ identity mapping) | CROSS | — | RESEARCH | ARCH | L | IDEA | 2026-04-20 |

### Cluster F — Infrastructure, Data & Services

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-006 | Git Service (Phase 2.9.5) | EC | — | NEW | CROSS | L | INSUFFICIENT | 2025-xx-xx |
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-032 | S0 LLM database expansion + Admin CLI + Sync | EC | S0 | FEAT | CROSS | M | INSUFFICIENT | 2026-04-17 |
| BL-042 | ChatGPT as client via MCP or HTTP | EC | S1 | FEAT | CROSS | M | IDEA | 2026-03-24 |

### Cluster G — Research & Spikes

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-025 | Worker capability verification + max context check | CROSS | — | BUG | CROSS | M | INSUFFICIENT | 2026-04-17 |
| BL-028 | Research: alternative tool access for local LLMs (beyond HTTP) | EC | S1 | RESEARCH | CROSS | M | IDEA | 2026-03-24 |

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

### BL-025 — Worker capability verification + max context check

**Type:** `BUG` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-04-17

- **Symptom:** UI erlaubt Context-Slider-Werte die das Modell nicht unterstützt. Beim Starten von GPT-OSS-120B schickt der RuntimeManager `max_context=32768` an Agent2, obwohl die Agent Spec nur `[2048, 4096, 8192, 16384]` erlaubt. Agent2 lehnt ab → Startfehler in der UI.
- **Root Cause:** Architektonischer Disconnect — zwei Quellen definieren erlaubte Werte: S0 (`max_seq_len`) und Agent Spec (`allowed_values`). Die UI liest den Slider-Default nicht aus der Agent Spec, sondern nutzt einen globalen oder vom vorherigen Profil übernommenen Wert.
- **Betroffene Komponenten:** UI (Context-Slider), RuntimeManager (sendet Overrides), Agent2 (validiert), S0 (speichert max_seq_len aber nicht allowed_values).
- **Kurzfristiger Workaround:** Slider manuell auf 16384 setzen vor dem Start von GPT-OSS-120B.
- **Langfristiger Fix:** UI muss `allowed_values` pro Profil kennen (entweder aus Agent Spec oder aus S0). Slider-Range dynamisch anpassen beim Profilwechsel. Drei Optionen:
  - (A) S0 um `allowed_context_values` Feld erweitern → UI liest aus S0
  - (B) UI fragt Agent2 `/resolve` Preview ab → zeigt nur erlaubte Werte
  - (C) Agent Specs werden beim S2-Start geladen und im RuntimeManager gecacht
- **Verwandt mit:** BL-032 (S0 database expansion), Phase 4.1.3 (S0 Multi-Device)
- **Why INSUFFICIENT:** Fix-Option noch nicht evaluiert. Braucht Konzeptentscheidung wo die `allowed_values` leben sollen.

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


### BL-032 — S0 LLM database expansion + Admin CLI + Sync

**Type:** `FEAT` | **Maturity:** `INSUFFICIENT` | **Last verified:** 2026-04-17

- **Goal:** S0 als echte Single Source of Truth für Modell-Metadaten, mit vollständiger Admin CLI und Sync-Logik.
- **Konkrete Defizite (aus Chat 4 Housekeeping gefunden):**
  - **Admin CLI fehlt `update` und `delete`:** Kein CLI-Befehl zum Ändern bestehender Einträge. Container-Version-Updates, Model-Handle-Umbenennungen etc. erfordern direkte SQL-Manipulation. Braucht: `admin update-instance`, `admin update-model`, `admin delete-instance`.
  - **Kein Sync zwischen Profil-Scripts und S0:** Profile-Scripts und S0 werden separat gepflegt. Container-Upgrade in Scripts erfordert manuelles S0-Update. Kein Mechanismus erkennt Drift.
  - **UI zeigt inkonsistente Modellnamen:** Runtime-Starter liest aus S0, Chat-Fenster liest aus LLM-API-Response (`model`-Feld). Unterschiedliche Quellen → unterschiedliche Anzeige nach Handle-Änderung.
  - **`allowed_values` nicht in S0:** Agent Specs definieren erlaubte Parameter-Bereiche, S0 kennt nur `max_seq_len` als Einzelwert. UI kann nicht gegen erlaubte Werte validieren (→ BL-025).
  - **Model-Handle-Änderungen brechen FK:** `model_id` ist PK in `models` und FK in `runtime_instances`. Umbenennung (FP4→NVFP4) erfordert neuen Model-Eintrag + Instance-Umhängung statt einfachem Update.
- **Mögliche Lösungsrichtungen:**
  - Admin CLI erweitern (S, kurzfristig)
  - `admin sync-profiles` Befehl der Scripts parsed und S0 abgleicht (M)
  - S0 Schema erweitern: `allowed_context_values`, `container_type`, `fc_parser` (M, → BL-025)
- **Verwandt mit:** BL-025 (max context check), Phase 4.1.3 (S0 Multi-Device)
- **Why INSUFFICIENT:** Umfang unklar. Admin CLI Extension ist S, Sync-Logik ist M, Schema-Erweiterung ist M-L. Muss geschnitten werden.

---

### BL-036 — Multi-device setup (second device, laptop workflow)

**Type:** `NEW` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Vision:** Second device with full workflow. Dependencies: BL-002, WP 3.4.1 (was BL-034). Relates to Phase 3.4.2–3.4.5.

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

### BL-041 — EC/Router rework: streaming, direct connect, discovery

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24 | `PROTECTED`

- **Topic:** Streaming (SSE/WebSocket), direct connect (UI→LLM bypass Router), auto-discovery.
- **Motivation:** Current request/response requires full response before display. Streaming improves UX.
- **Dependencies:** Related to BL-002, BL-029, BL-036.

---

### BL-042 — ChatGPT as client via MCP or HTTP

**Type:** `FEAT` | **Maturity:** `IDEA` | **Last verified:** 2026-03-24

- **Goal:** Integrate ChatGPT as client. `chatgpt_desktop` exists in `clients.yaml` as forward reservation (kept during BL-011 cleanup). This would bring it to life.
- **Why IDEA:** ChatGPT MCP support status unknown. Research needed.


---

### BL-043 — Agent reads Registry directly (eliminate YAML spec files)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-04-19

- **Topic:** Evaluate replacing the file-based YAML spec pipeline (Registry → `spec_generator.py` → `Spark/agent/specs/*.yaml` → Spark Agent `spec_loader.py`) with direct Registry reads from device-local Agents.
- **Motivation:** After BL-032, the Registry is the single source of truth for profile metadata. The YAML files are a derived artifact that must be regenerated, committed to Git, and pulled on every device — introducing a drift window and an operational step that adds no information. Direct reads would eliminate (a) the `generate-specs` step, (b) the `aliases` field legacy from pre-Registry times, (c) any possibility of file-vs-DB drift, and (d) one entire class of deployment work.
- **Expected Output Format:** RESEARCH document comparing design options and their trade-offs, with a recommendation and a clear non-recommendation if blockers are found.
- **Design Options to Evaluate:**
  - (A) Registry exposes HTTP read-endpoint; Agents call on each `/resolve`.
  - (B) Registry exposes HTTP read-endpoint; Agents pull + cache, invalidate via push-notify or TTL.
  - (C) Agent has direct SQLite read-access via shared filesystem (network mount / rsync) — hybrid.
  - (D) Registry publishes a compact JSON/Protobuf snapshot on changes; Agents consume snapshots (event-driven).
- **Key Design Questions (non-exhaustive):**
  - **Topology:** Current direction is Windows → Spark (Windows pulls state). Option A/B reverses it (Spark pulls from Windows). Network/firewall implications?
  - **Offline resilience:** Spark currently operates independently if Windows is offline (files are local). What is the acceptable degradation under Registry unavailability?
  - **Caching & invalidation:** On-every-request reads would add HTTP latency to `/resolve`. Cache-invalidation strategy needed.
  - **Multi-device:** How does this scale when ProArt becomes its own agent in Phase 4.1.3?
  - **Security:** Registry-read endpoint requires auth/network scoping. What policy?
- **Solves/Subsumes:** The `aliases` field in generated YAMLs is already degraded in AP-b5 from arbitrary legacy IDs (`vllm-qwen32b-fp4`) to `[profile_alias]`. Full removal of the field would be a natural simplification within this BL-043 research if Option D proceeds — otherwise it becomes a small follow-up cleanup once Agent compatibility is confirmed.
- **Blocker Check:** Solving offline/resilience and topology-reversal are non-trivial and likely require their own mini-spikes inside this research.
- **Dependencies:** Hard dependency on BL-032 completion (Registry-as-truth). Soft dependency on BL-036 (Multi-device — the cost/benefit shifts when multiple devices exist).
- **Out of Scope for this item:** Any implementation. This is RESEARCH to decide whether and how.
- **Why IDEA:** Identified during AP-b5 design (2026-04-19). Not evaluated yet; above options are the starting set, not a complete analysis.

---


### BL-045 — Client identity abstraction (roles ↔ identity mapping)

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-04-20

- **Topic:** Two-layer client identification — abstract roles (`internal_client1`, `external_client1`, etc.) owned by policy files; concrete identities (hostname, cert, shared secret, auth token) mapped to roles via a resolver layer. Split routing/governance decisions (which operate on roles) from physical-client enumeration (which identifies the caller).
- **Motivation:** Currently `clients.yaml` and `worker_policy.yaml` key directly on concrete client names (`spark_llm`, `claude_desktop`, `chatgpt_desktop`). Adding a new client — e.g., ProArt joining as a second internal worker — requires duplicating every policy tuple. Role-based keying makes policies stable across the physical client set and scales cleanly as new machines/clients are added.
- **Expected Output Format:** RESEARCH document comparing design options, with a recommendation and sizing estimate for a follow-on implementation WP.
- **Design Options to Evaluate:**
  - (A) Static YAML mapping file (e.g. `MK/policies/client_identity.yaml`) with `{role: [identity1, identity2, ...]}` — simple, MK-owned, git-versioned.
  - (B) DB-backed mapping in S0 or a new dedicated registry — queryable, supports runtime changes without restart.
  - (C) Auth-mechanism-driven: role derived from cert CN, token claim, or host certificate — no separate mapping file, identity carries role.
- **Key Design Questions:**
  - **Authentication:** How does a concrete client prove identity to M²? mTLS cert? Shared secret header? Host fingerprint? Auth token?
  - **Role granularity:** Flat role list (`internal_client1`, `external_client1`) vs. tiered (`trust_level=high/medium/low` × `origin=internal/external`)?
  - **Migration path:** How to migrate existing `clients.yaml` + `worker_policy.yaml` entries from concrete names to role names without breaking running deployments? Phased rollout via alias layer?
  - **Governance ownership:** MK owns role → policy mapping (`clients.yaml`). Who owns identity → role mapping? (Likely also MK.)
- **Dependencies:** Soft dependency on BL-036 (Multi-device — the value multiplies when ≥2 concrete internal clients exist). Interacts with BL-042 (ChatGPT-as-client — should land as `external_client2` under the new scheme rather than as a new concrete name).
- **Current Workaround (landed in BL-032 AP-c1a):** `/execute` extracts `client_id` from `X-Client-Id` request header; values remain concrete (`spark_llm`, `claude_desktop`, etc.) until this BL resolves. The header-extraction mechanism survives abstraction — only the value space changes.
- **Out of Scope for this item:** Any implementation. This is RESEARCH to decide whether and how.
- **Why IDEA:** Raised by Mirko on 2026-04-20 during BL-032 AP-c1a planning as target-state after AP-c1c completes. No analysis yet; options above are the starting set, not a complete survey.

---


## 4. Icebox

Unstructured ideas. Not yet classified. Moves to Section 2 + 3 when clarified.

- UI: Dark mode / theme support (someday)
- M²: Multi-session support for parallel Worker executions?
- Monitoring: Simple health-check dashboard (all services at a glance)
- CROSS: Unified error response format across all services
