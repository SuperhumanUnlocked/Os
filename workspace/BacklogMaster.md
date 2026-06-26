# Gepetto OS — Backlog Master

**Version:** v0.63.0  
**Date:** 2026-06-02  
**Maintainer:** Mirko Kubin  
**Ref:** Master.md → Section 6 (Deferred/Backlog replaced by this document)  
**Last assigned BL-ID:** BL-078  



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
| BL-074 | OperationRouter dispatch param-narrowing (retire `# type: ignore[attr-defined]`) | M2 | Flow | REF | LOCAL | S | IDEA | 2026-06-09 |

### Cluster B — UI/UX Polish

| ID | Title | Module | Comp | Type | Scope | Size | Maturity | Date |
|----|-------|--------|------|------|-------|------|----------|------|
| BL-026 | System communication — inventory + consolidation (worker/chat/MCP) | EC | UI | FEAT | CROSS | L | READY | 2026-06-25 |
| BL-073 | Shared RuntimeProfile cache/service (decouple ChatView from RuntimeLaunch panel) | EC | UI | REF | CROSS | M | INSUFFICIENT | 2026-06-08 |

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
| BL-016 | Spark Wave 3: 14 new profiles | SPARK | Agent | OPS | LOCAL | L | INSUFFICIENT | 2026-03-20 |
| BL-017 | SGLang runtime integration | SPARK | Agent | SPIKE | CROSS | L | IDEA | 2026-03-24 |
| BL-054 | Database Resilience & Recovery Strategy | INFRA | — | SPIKE | CROSS | M | IDEA | 2026-05-01 |
| BL-055 | Registry Seed / Reconstructability | EC | S0 | NEW | CROSS | M | IDEA | 2026-05-01 |
| BL-056 | Schema Change Generator (Migration + Dataclass + Store + Tests) | INFRA | — | NEW | CROSS | L | IDEA | 2026-05-01 |
| BL-069 | Gepetto MCP Tooling Adapter Audit & Optimization (gepetto-access + HTTP-Adapter) | INFRA | — | RESEARCH | CROSS | M | IDEA | 2026-05-24 |
| BL-077 | Worker context resilience — pre-call token guard + history compaction (F1/F2) | EC | S5 | BUG | LOCAL | M | INSUFFICIENT | 2026-06-25 |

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

### BL-026 — System communication — inventory + consolidation (worker/chat/MCP)

**Type:** `FEAT` | **Maturity:** `READY` | **Last verified:** 2026-06-25

**APPROVED 2026-06-25 (Triangle: ChatGPT + Gemini) — in execution on `feature/bl-026`.** Concept = SSOT for design + AP plan: `workspace/BL-026_System_Communication_Consolidation_Concept.md`.

- **Goal:** Transparency and efficiency in system communication. Inventory, consolidate, and optimize all system texts and tool messages sent to LLMs — cloud AI via MCP, and local LLMs via the chat and worker paths. **Scope-Revision (2026-06-25):** measure + consolidate only — the UI-editable prompt surface is removed from this BL (see Scope-Revision note below).
- **Constraint (Triangle 2026-04-12):** Only context *additions* to the system prompt, never MK-core-prompt replacement. Operator must not bypass `worker_governance.yaml` security directives. Drives the layered target structure: MK-core (governed, operator-immutable) + operator additions (UI-editable, append-only) + runtime injection (workspace_root etc.) + the structured tool-result protocol. **Note (2026-06-25):** the *operator-additions (UI-editable)* layer is deferred (see Scope-Revision); the rest of the layered structure (MK-core immutable + runtime injection + tool-result protocol) still governs the Slice-A consolidation.

**Scope-Revision (2026-06-25, decided with operator):** BL-026 = **measure + consolidate only**. Two parts move out of this BL:
- **Observability (measure communication + transparent, read-only UI display)** → first concrete slice of **BL-001** (Epoptis Observer). Observation data is owned by the Epoptis domain (Coding-Invariant #2, Semantic Ownership); keeping it under EC would be cross-domain shadow state. Slice A here provides the named, single-source comms surfaces that BL-001 instruments — **EC emits, Epoptis owns + stores, UI displays read-only**. See BL-001 card → Slice 1.
- **Free / UI-editable prompt adjustment** → **deferred** to a future, separately-designed BL. Operator stance: free edits are too dangerous to ship without a dedicated design discussion (Triangle / operator). The 2026-04-12 additions-only Constraint governs *that* future BL; until then the worker prompt stays governed-yaml + M2-restart only.

**AP breakdown:** approved concept is SSOT — `workspace/BL-026_System_Communication_Consolidation_Concept.md` §9 (APs A0–A6 + B1 + C1). Headline decisions: contract-vs-prose ownership split (YAML = prose, EC contract = shape); new neutral `tool_catalog` leaf — one semantics, two renderers (worker + MCP); path policy relative-canonical + operator-absolute-passthrough (no self-synthesis from root); read-affordance = structured envelope fields + generated hint; **AP-C1** surfaces the BL-064 degraded-error read-only in the existing chat `#chat-system-messages` area. Card kept thin to avoid drift with the concept.

**Findings — worker channel (S5), from BL-060 live analysis:**
- **System message** = `bootstrap.system_prompt`, sourced live from `MK/policies/worker_instructions.yaml` (`worker_instructions.system_prompt`) — NOT the worker default. Loaded once at M2 startup (`lifespan`), cached in `app.state`; mapped to the bootstrap by `M2/flow/execution_router.py`; injected as `messages[0]` by `worker_loop.py`. Sent to S5 once per `/run`, re-sent to the LLM every turn.
- **User-turn prefix** (`pre_task_context`) = `worker_instructions.codebase_overview` (same yaml).
- **Inline workspace-rules block** — HARDCODED in `worker_loop.py` (workspace root / paths relative / no absolute paths). Second authorship location, not in the yaml.
- **Tool schemas** — via `format_openai_tools`, delivered through the OpenAI `tools` param (not prompt text).
- **Per-tool-result projection** — `_llm_tool_content`: `status`, `data`/`message`, `error_type`, structured `retryable`. Per turn.
- **Reject messages** — `_REJECT_MESSAGES` + `_reject_message` (4 reasons). HARDCODED.
- **Error compaction** — `_lean_error_message`: relays the S1 deny/error reason to the LLM (strips the governance wrapper).
- **Result envelopes** — `result_envelope.py` (rejected/error) + the worker poll fail-fast server-error envelope. HARDCODED strings.

**Cross-cutting findings:**
- **Undocumented protocol:** `retryable` and the whole tool-result protocol (`status`/`error_type`) are explained to the model NOWHERE — verified workspace-wide (1446 files). Lives only in code + tests. Any prose compression (e.g. shortening reject texts) must first document the protocol in the prompt, or it removes the model's only signal. **The protocol itself is typed in BL-075** — BL-026 documents the resulting stable protocol in the prompt, which is why BL-075 runs first.
- **Authorship fragmentation:** local-LLM system text originates from ≥3 places — the governed yaml, hardcoded strings in `worker_loop.py`, and the tool schemas. Only the yaml is governed/editable; the hardcoded strings are invisible to governance and to any future UI. Consolidation (AP5a) is the prerequisite for clean observability emission (BL-001 Slice 1).
- **Cache lifecycle:** the yaml is loaded once at M2 startup with no per-request reload → edits require an M2 restart. Relevant only to the deferred editable BL (reload + cache invalidation move there); measure-only / consolidation does not need it.

**Not yet inventoried:** the MCP channel (AP1) and the chat/S2 channel (AP2) — no verified findings yet; these are the content of their respective APs.

**Strang 2 ausgegliedert → BL-075 (2026-06-19):** Der typisierte Tool-Result-Vertrag (`outcome`/`failure_class`/`terminal_scope`/`retry`/`remediation`), der Single-Anti-Corruption-Decode-Layer, die governed Loop-Control gegen den BL-060-Befund-2-Burn und die typisierten Audit-Events sind nach **BL-075** ausgegliedert. BL-075 läuft **vor** BL-026, weil dessen Protokoll-Dokumentation im Prompt und die Reject-/Error-Text-Konsolidierung (AP5a) die dort definierte Fehlerklassen-Taxonomie + `terminal_scope` erben. Der Vertrag selbst (`routed_results.py`) existiert bereits (BL-070/071/072); BL-075 erweitert ihn. — In den Worker-Findings oben gehören `_llm_tool_content`, `_lean_error_message`, die Result-Envelopes und die Reject-*Taxonomie* zu BL-075; der Reject-*Wortlaut* und die Prompt-Texte bleiben BL-026.

- **Andock BL-064 (2026-06-23, aus BL-064 AP-4 IST):** Der `/resolve-preview`-degraded-Pfad (S2) liefert `errors[{code: AGENT_DOWN|AGENT_ERROR, message}]`, aber die UI (`runtime-launch-renderer.js`) rendert nur ein generisches „⚠️ Agent Down“-Badge aus dem `agent_down`-Flag — die `errors[].message` (die konkrete Fehlerursache) erreicht den Nutzer nicht. Reiner UI-Wortlaut/Comms-Gap (kein Vertrags-/Status-Problem; das Backend ist seit BL-064 AP-4 typisiert + korrekt). Passt in die BL-026-Surface „welche System-/Fehler-Texte erreichen wen“.

- **Andock Worker-Contract-Fix (2026-06-24):** Drei Worker-Comms-Surfaces aus dem Fix — voller IST in `workspace/Finished/BL-064_Contract_Fix_Concept.md` (Closure-Note „Seed für BL-026"). (i) **Pfad-Guidance-Widerspruch & faktisch falsche Schema-Beschreibungen:** `worker_instructions.yaml` („absolute durchreichen") vs. alle 7 Tool-`path`-Beschreibungen („Relative path") vs. invalid_path-Remediation — Live-Smoke beweist, der Endpoint akzeptiert absolut; *eine* Pfad-Policy entscheiden + über Instructions/Beschreibungen/Remediation propagieren (gleiche Krankheit wie der Schema-Param-Fix, eine Schicht höher). (ii) **Read-Affordance:** Modell las 80/410 Zeilen und fasste aus dem Kopf zusammen; prüfen, ob Trunkierung/`total_lines` die Modell-Sicht erreicht; Read-Tool-Beschreibungen schärfen. (iii) **422-Recovery-Remediation** ist verdrahtet (erreicht das Modell), emergenter Self-Correct nur live-unbewiesen — billiger Loop-Integrationstest möglich.

- **Mini-IST (2026-06-25, live gegen `master`, HEAD = bl-064-Merge) — verifiziert + verschärft die beiden Andocks oben.** Der Contract-Fix hat die Text-/Policy-Ebene erwartungsgemäß NICHT berührt; alle Comms-Surfaces bestehen unverändert auf master.
  1. **Pfad-Widerspruch dreifach (live):** `worker_instructions.yaml` system_prompt trägt BEIDES — „pass absolute exactly … faithfully" UND „all paths relative to workspace root"; `worker_loop.py` L915–918 injiziert hardcodiert „relative … no absolute"; alle 7 `path`-Beschreibungen in `tool_schema.py` sagen „Relative path". Smoke beweist: Endpoint akzeptiert absolut → mind. eine Beschreibung faktisch falsch. Eine Policy entscheiden, über alle drei Orte propagieren.
  2. **Authorship-Fragmentierung (live, ≥4 Orte):** governed YAML · hardcodierter `workspace_info` (`worker_loop.py` L915) · `tool_schema.py`-Beschreibungen · `_REJECT_MESSAGES` (`worker_loop.py` L412). Nur die YAML governed. Wurzel von #1 → Konsolidierung heilt beides strukturell.
  3. **Protokoll undokumentiert (live):** `_llm_tool_content` (`worker_loop.py` L383) projiziert `retryable`/`outcome`/`failure_class`/`terminal_scope`/`remediation` ans Modell; die YAML erklärt keines davon. Signale ohne Legende.
  4. **Read-Affordance — Mechanismus gefunden (teil-verifiziert):** `_llm_tool_content` reicht dem Modell nur `data` (governance-gestrippt) + status-Felder; `total_lines`/`truncated`/`truncation_marker` liegen auf Envelope-Top-Level, NICHT in `data` (MCP-Adapter-Shape bestätigt). Verdacht: HTTP-Worker-Pfad shapet gleich → Projektion droppt sie → Modell sieht nicht, dass es 80/410 Zeilen las. Offene AP-Sub-Frage: trägt `data` auf dem HTTP-Read-Pfad `total_lines`?
  5. **degraded `errors[].message`-Gap — VERSCHÄRFT, sitzt eine Schicht früher als der Andock oben sagt:** NICHT erst der Renderer — `heavy-client.js` L45–46 verwirft im `agent_down`-Zweig das getypte `errors[]`-Payload (gibt hartcodiert `warnings: []` zurück); `runtime-launch-renderer.js` L411 baut nur ein Boolean-Badge. Fix-Surface = Client (durchreichen) + Renderer (anzeigen), nicht Renderer allein.
  - **Watchpoint:** `worker_loop.py` = 1183 Zeilen (>1000-Refactor-Schwelle). Die Authorship-Konsolidierung (AP5a) editiert genau diese Datei → ob der Refactor vor/mit/nach BL-026 läuft, ist Konzept-Frage, nicht beiläufig.
  - **NICHT erneut geprüft (im AP verifizieren):** Cache-Lifecycle (M²-Lifespan-Load, strukturell + contract-fix-unberührt) · 422-Recovery emergent self-correct (Loop-Verhalten, nicht statisch sichtbar).
  - **Krankheit B (Token-Budget/-Resilienz, F1/F2) bewusst NICHT hier** → eigenes **BL-077** (Card unten; Design-/Evidenz-Quelle = archiviertes `workspace/Finished/BL-064_Worker_Context_Fix_Concept.md`). READY-Gate: nach BL-026-Closure (F1-Repro braucht den behobenen Flail).
  - **Close-Smoke-Vorbedingung (Andock BL-062, 2026-06-25):** Der Zwei-Stufen-Close-Smoke (Read-Leg) braucht den Worker-Slot `internal_2` in der governance.db scharfgeschaltet — live ist die `clients`-Tabelle leer (`get_client`→None → File-Ops nicht autorisiert). Operator-Provisionierung ist ein manueller Vorschritt vor dem Smoke; die *systematische/governte* Provisionierung + die Read-Cap-Koordination (Worker-12K-Char-Cap ↔ S1-`max_bytes`) sind nach **BL-062** Sub-Goal IV angedockt, nicht BL-026-Scope.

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

### BL-062 — Identity, Trust & Client Topology

**Type:** `ARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-06-25 (Scope-Erweiterung: Sub-Goal IV Read-Cap-Koordination + Live-IST Provisionierung)

- **Trigger:** Aufgekommen bei BL-051 AP-12 Code-Survey 2026-05-08 (Befunde S-10, S-11 in `workspace/Governance_Process.md` v2.0). Zwei verbundene Trust-Lücken im IST-Stand: **(S-10)** `internal_0` (Gepetto_UI) trägt alle vier Authz-Flags (`governance_authorized`, `worker_authorized`, `registry_authorized`, `ollama_authorized` — obwohl `ollama_authorized=0` heute, das ist nur Default). Wer `X-Client-Id: internal_0` an Ops-Endpoints sendet, hat Vollzugriff. Trust-Modell: Header-basiert, ohne Signatur. Bei Multi-Device (BL-036) schickt ProArt `X-Client-Id: internal_0`, ist aber nicht der Original-Bootstrap. Zwei Maschinen, eine Identität. **(S-11)** External-Client-Identität kommt als `X-Client-Id` aus dem MCP-Adapter, ohne Signatur, ohne Replay-Schutz. Implizites Trust auf den Adapter selbst. Bei Hinzunahme weiterer External-Adapter (Cursor, weitere MCP-Varianten) skaliert das Modell schlecht.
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
- **Dependencies:** **BL-051 fully merged**, **BL-036 Concept ready** (Multi-Device-Design beeinflusst Identitäts-Modell), idealerweise **BL-058 abgeschlossen oder co-designed** (S1 als Single-Point-of-Audit als Voraussetzung für sinnvolle Identitäts-Verifikation).
- **Andock BL-05V (2026-06-19):** BL-05V (`GovernanceTooling`-Surface-Trennung) aufgelöst — die Multi-Schreiber-Trigger (a)/(c) sind im Operator-only-Schreibmodell strukturell ausgeschlossen (nur der Operator schreibt Governance-Config, sequenziell, über eine Schreibfläche; kein selbst-schreibendes Device/Agent). Verbleibende Erwägung hier verankert: Sub-Goal II führt Client-Lifecycle-Schreiboperationen (anlegen/deaktivieren/löschen) in `Gepetto/MK/governance/tooling.py` ein. `GovernanceTooling` trägt heute 6 Schreibmethoden; die mechanische Aufteilungs-Schwelle (>10 Methoden oder >600 Zeilen, strenger als die 1000-Zeilen-Regel wegen zentraler MK-Sicherheits-Surface) ist der einzige verbleibende Trigger. Falls die neuen Lifecycle-Methoden die Surface über die Schwelle treiben, die Repository-Surface-Trennung (`ClientGovernanceStore` für Trust + Workspace-Boundary, ggf. `MigrationTooling`) im selben Concept mitentscheiden statt als Folge-BL. Import-Guard (S2 fern von der MK-Schreibfläche) bleibt unabhängig davon primärer Schutz.
- **Andock (2026-06-25) — Live-IST aus dem Limit-/Config-Gesamtthema (BL-026-Kontext):** Der in IST-Finding #3 vermutete „least-privilege bootstrap" ist live bestätigt: `client list` gegen die Default-Live-DB (`Gepetto/MK/governance/data/governance.db`; access_service löst genau diesen Pfad auf, **kein ENV-Override**, „sole authorization surface") liefert **null Client-Rows** (exit 0). `internal_2` (Worker-Slot) ist nicht provisioniert → `get_client`→None → Worker für File-Ops **nicht autorisiert**. Verifiziert: der Worker-Launch befüllt nur die *registry.db* (`runtime_instances`, Context-Budget #1), **nicht** die governance.db-`clients` → Slot-Provisionierung ist ein separater Operator-/Bootstrap-Schritt (Sub-Goal II), kein Launch-Seiteneffekt. **Near-term-Kopplung:** der BL-026-Close-Smoke braucht `internal_2` scharfgeschaltet, sonst scheitert der Read-Leg an der Autorisierung statt am Code. **Drei-Limit-Abgrenzung (je eigener Store/Owner, damit nicht erneut verwechselt):** #1 Context-Budget `worker_context_limit` (registry.db/`runtime_instances`, EC/S0, UI-Launch-Dropdown 2/4/8/16K, gedeckelt durch `context_ui_max`) → Konsument **BL-077** (Pre-Call-Guard), **bleibt dort**, Cross-Link, **nicht** BL-062; #2 Tool-Result-Cap (MK-YAML) + #3 Read-Byte-Cap (governance.db-`clients`) → Sub-Goal IV hier. CLI kann Slots nur `set-*`/`clear` (editieren), nicht anlegen — Anlegen braucht Code-Change (7-Slot-Universum hartcodiert in `Gepetto.MK.governance.slots`), exakt Sub-Goal II. **Korrektur (2026-06-26, Operator-IST):** Der laufende Worker (`internal_2` = DGX Spark) ist live autorisiert und macht File-Ops ohne Probleme — die oben gemessene leere `clients`-Tabelle war die vom Access-/CLI-Checkout aufgelöste governance.db, **nicht** die Autorisierungs-Surface des laufenden Worker-Stacks. D.h. der BL-026-Close-Smoke-Read-Leg ist **nicht** blockiert. Warum CLI/Access-DB und Live-Worker-DB divergieren (separate Instanz/Pfad), gehört zur Client-Topologie hier (Sub-Goal II).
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

### BL-054 — Database Resilience & Recovery Strategy

**Type:** `SPIKE` | **Maturity:** `IDEA` | **Last verified:** 2026-04-30 | `PROTECTED`

- **Motivation:** Gepetto OS now depends critically on two SQLite databases as Single-Source-of-Truth: `Gepetto/MK/governance/data/governance.db` (clients, slots, policies) and `Gepetto/EC/registry/data/registry.db` (runtime profiles, capabilities, KV-cache, sedcards). Today there is no automatic backup, no corruption detection, no recovery workflow, and no defined fail-mode. Operator unease is well-calibrated: Single-User architecture amplifies the risk because there is no second copy of the same truth running anywhere.
- **Question:** What is the right resilience and recovery strategy for these two databases? "Self-Repair" is deliberately NOT in the title — the right answer might be controlled fail-closed + manual restore from snapshot, not automated repair. SPIKE-first prevents premature commitment to a sexy-but-wrong solution.
- **Sub-questions to clarify before committing to any implementation:**
  1. **Taxonomy:** What classes of failure exist? SQLite header corruption, missing tables, schema drift (DB schema does not match expected version), data drift (rows present but invariants violated), Foreign-Key cross-DB inconsistency (registry references a non-existent client_id), missing migrations, complete file loss. Which are realistic, which are theoretical?
  2. **Detection:** How does Gepetto know a DB is corrupt? At service startup only? Continuous? On every transaction? `bootstrap.check()` covers the schema-version 6-state table but explicitly does NOT classify corruption (cf. `Gepetto/persistence/bootstrap.py` docstring).
  3. **Backup strategy:** Periodic file-snapshots? How many generations, where, rotation policy? Pre-destructive snapshots already exist in `RegistryTooling._auto_export()` (pre-import, pre-delete) but only as JSON of `runtime_instances`, not full DB. Is a `.db.bak` rotation worth the disk cost? **Andock (BL-05W/C4, 2026-06-09):** the `MigrationRunner` performs NO pre-migration backup today (`runner.py`: no down-migrations, "downgrade is manual from backup"). A schema-destructive migration (e.g. the C4 sessions table-rebuild) thus relies purely on operator discipline. Candidate mechanism: an automatic pre-migration full-DB snapshot hooked into the runner — gated on a non-empty plan (idempotent no-op runs must not snapshot), WAL-safe (SQLite backup-API / `VACUUM INTO`, not raw file copy), with rotation. Applies to all framework DBs, hence framework-level, not per-migration.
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

### BL-069 — Gepetto MCP Tooling Adapter Audit & Optimization

**Type:** `RESEARCH` | **Maturity:** `IDEA` | **Last verified:** 2026-06-02

- **Input from BL-070 AP-A/AP-B (2026-06-02):** `http_common.py` ist durch die AP-A-Renderer (`routed_read_to_http`/`routed_write_to_http`/`_routed_error_to_http`) und die AP-B-Worker-Schleuse (`extract_and_validate_worker_self_read`) gewachsen. **LOC-Watch:** bei >500 Zeilen Split-Kandidat (BL-070 Concept §3 A.4). Zusätzlich für das Symmetrie-Audit (Sub-question 3): die neue `/access_read`-Route (Whole-File) und der Worker-Self-Read auf `GET /ops/pending/{id}` müssen gegen die MCP-Surface geprüft werden.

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
- **Andock BL-026 (2026-06-08):** BL-026 AP1–AP3 (Inventory der System-/Tool-Texte über MCP/Chat/Worker-Kanäle) sichtet dieselben Tool-Response-Shapes wie das BL-069-Audit (Sub-questions 1+2: Befehlsvollständigkeit, Response-Token-Effizienz, `retryable`, redundante Audit-Metadaten). Reihenfolge: BL-069 vor BL-026 AP4 ODER Merge des Audits in BL-026 AP1–AP3 — sonst doppelte Sichtung derselben Surface. Concept-Phase BL-026 entscheidet Merge vs. Vorlauf.

- **Why IDEA:** Audit-Scope, Befehlsvollständigkeits-Kriterien und Token-Optimierungs-Schwelle sind Concept-Level-Fragen. Pre-Audit-Triangle-Review nötig, weil Tooling-Interfaces ALLE AI-Konsumenten betreffen.

- **Not in scope:**
  - S1-Routing-Erzwingung-Sicherheitsaspekt (BL-058)
  - /execute-class Response Contracts (BL-064 — Domain-Endpoint-spezifisch, nicht Tooling)
  - Pytest-Infrastructure-Refactors (separates Hygiene-Thema, kein aktives BL)
  - Profile-Generator und Container-Tooling (BL-050)
  - Implementation der gefundenen Optimierungen — das sind Folge-BLs

- **Andock BL-075 (2026-06-21):** Der `/ops/pending/{id}`-Poll-Response (S1-Tooling-Endpoint) flacht die feine `(failure_class, reason_code)`-Achse des `write_executor` auf coarse `failure_class="domain"` — `reason_code` ist heute router-only und erreicht den Worker-Poll nicht (`mark_failed` schreibt es nicht; `reason_code` grep nur in `write_executor.py` + Tests). Folge: BL-075 typisiert Write-Domain-Fehler am Worker nur grob (`write_failed`-Bridge, error/call/same_call_signature N=2), statt die feinen bestehenden kanonischen Member (`path_validation_error`/`file_not_found`) wiederzuverwenden. Response-Shape-Fix: `reason_code` auf den Pending-Record/Poll-Body surfacen. Verwandt mit BL-075-AP-7 (S1-Contract-Cleanup-IST) und Konsument BL-026 (feinere Taxonomie → per-`failure_class`-Budgets).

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

### BL-074 — OperationRouter dispatch param-narrowing (retire `# type: ignore[attr-defined]`)

**Type:** `REF` | **Maturity:** `IDEA` | **Last verified:** 2026-06-09

- **Trigger:** BL-072 Mini-IST (2026-06-09). `operation_router.py` greift in `route_read`/`_dispatch_read`/`route_write`/`_dispatch_*` durchgängig auf `params.path`/`.content`/`.lines`/… mit `# type: ignore[attr-defined]` zu, weil `ReadParams`/`WriteParams` Union-Typen sind und der per-Action-Subtyp statisch nicht eingegrenzt wird. Type-Checker-Lärm, kein Runtime-Bug.
- **Current State:** Die strukturelle Action→Param-Garantie liegt in `route_*` Step 1 (REGISTRY-Lookup `params_type` + `isinstance`-Check), aber der Typ wird danach nicht narrowed → jeder Attribut-Zugriff trägt ein `# type: ignore[attr-defined]`.
- **Target State:** Narrowing-Strategie, sodass die `# type: ignore[attr-defined]` entfallen. Optionen offen (Concept): per-Action `cast` an der Dispatch-Entry, `TypeGuard`-Helper, oder Umbau des `operation_params`-Modells (getrennte Dispatch-Signaturen statt Union-Param).
- **Affected Files (preliminary):** `Gepetto/M2/flow/operation_router.py`, ggf. `Gepetto/M2/flow/operation_params.py`.
- **Triangle-Pflicht:** NEIN (lokale Typing-Hygiene, kein Vertrag).
- **Verifikation:** Full-Suite grün (verhaltens-erhaltend); eigentliches Erfolgssignal ist der Wegfall der `# type: ignore[attr-defined]` unter statischem Type-Check.
- **Why IDEA:** Befund dokumentiert, Narrowing-Ansatz offen. Kein Andock an bestehende BLs (BL-075 = Envelope/Loop-Control, BL-05W = Session-Stores, BL-072 = Relocation/Approval, kein Typing-Cleanup) → eigenständiger Cluster-A-Kandidat.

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

