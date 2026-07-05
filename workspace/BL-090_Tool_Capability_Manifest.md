# BL-090 — Tool Capability Manifest & Adapter Declaration Reduction (Phase 1) — Concept

**Version:** v0.9 · **Date:** 2026-07-04 · **Status:** in implementation — **MCP declaration fully manifest-driven, byte-identical** (AP-1/2/3a/3b/3c committed; baseline 2752). AP-3d Triangle-approved (B). v0.9 = AP-3d approval + axis-B/`additionalProperties` constraints.

> Phase 1 of the 2-phase adapter/tool split (Phase 2 = BL-087, ChatGPT Desktop tunnel). Persisted concept; version history lives in git.

## Premises (read first)

- **AI-for-AI.** Written by AI for AI (implementer = Claude Code). Token-efficient, extremely precise; every claim actionable or `file:line`-verifiable.
- **Delegation model.** Desktop chat = PM/architect/reviewer, does not implement APs (except ≤30 LOC / one function / clear pattern). Every implementation AP → Claude Code via a Work Order (§10); chat authors WO, reviews diff, gates commit. Mirko commits.
- **Artifact lifecycle.** Editable chat `.md`; persisted only after Triangle approval + open questions closed (§9 persists with it). Work Orders + standalone handoffs are chat-only.
- **Cold-start contract.** A zero-memory chat implements from this doc alone. Do not redo the broad IST (§2 frozen) or re-litigate §3/§4. AP-local live verification still required before edits (implement against live code, never concept text).
- **Operating constraints.** Dev-time BL; the running system need **not** stay continuously live across APs. But every AP is a **coherent** change: Golden-Path green per AP, **and the byte-identical-projection invariant holds per AP** (the tool declaration each client sees must not change) — this is the load-bearing safety net, not continuous liveness.
- **Capability-preserving (read the word "read-only" carefully).** This is a **metadata**-consolidation refactor. "Read-only" everywhere in this doc refers to *how the store is built/consumed* (a data-side move), **never** to tool scope. Full existing FileAccess capability — read **and** governed write **and** delete — is preserved unchanged. An implementer who reduces any tool's read/write/delete reach has misread the concept.
- **Scope is renegotiable.** §8 deferrals reopen on new information (triggers listed).
- **Dependency direction.** Tool-*definition* ownership is decided **here** (EC/contracts leaf). Action/category/typed-params ownership stays in **M² `action_registry`** (governance-consumed, not redefined here). Downstream consumers (BL-087 ChatGPT tunnel; the API-client line: DeepSeek → ChatGPT/Gemini/Claude-API) consume this store. **Build order: BL-090 before BL-087 and before any new client onboarding.**

**Glossary:** S1 = file service (EC). M² = flow/governance router. MK = governance DB/policy. SoT = source of truth. Reviewers = ChatGPT + Gemini. **Store / manifest** = the new `ToolCapability` registry. **Axis A** = tool *declaration* (outbound; what the LLM is told: name, description, param schema). **Axis B** = *request validation* (inbound; HTTP Pydantic models validating incoming `/access_*` calls). **Projection** = a per-transport rendering of the store. **Exposure-kind** = how a capability surfaces on a given transport (`tool` / `ops-route` / `internal-loop` / `not-exposed`). **ToolSet** = a named capability group (`file_access` today; git/SQL later).

---

## 1. Context

Operator-planned adapter/tool split ahead of a **multi-client wave**: current clients are `internal_2` (DGX Spark, local LLMs) and `external_1` (Claude); short-term `external_2` (ChatGPT) + `internal_1` (ProArt); mid-term DeepSeek via API, later ChatGPT/Gemini/Claude via API — **6+ clients**. Plus **tool-set growth**: git + SQL capabilities short-term, more later.

**Gap.** Tool *declaration* is already ~⅔ owned by `tool_catalog.py` (a stdlib-only leaf: channel membership, HTTP binding, LLM param schema, worker/MCP description text). But the **joined capability record exists only in a test** (`_operation_manifest()`); MCP still **hand-declares** its param signatures; the write/read classification is **hardcoded** (`WRITE_TOOL_NAMES`); and the cross-layer join (catalog + `action_registry`) lives in test-land only. There is **no production object that says "here is capability X across all its axes."** Every new client therefore wires against 3–4 surfaces — **O(surfaces) per client**.

**What it unblocks.** Turns client onboarding from O(surfaces) into **O(1) format-wrapper per client** (all Axis-A formats — MCP, OpenAI/Worker, DeepSeek, ChatGPT, Gemini, Claude API — derive from one JSON-Schema declaration core). Directly unblocks BL-087 and the whole API-client line.

**In scope:** promote the test-only operation manifest to a production `ToolCapability` manifest (EC/contracts leaf); make **both live Axis-A projections (Worker + MCP)** read from it; derive `WRITE_TOOL_NAMES` from the store; add declarative topology axes (per-transport exposure-kind, bounds-key, poll-binding); formalize params as a **JSON-Schema subset** (growth-ready form); invert the drift guards to store→projection. (Genuinely deferred items → §8.)

---

## 2. IST — frozen ground truth (live-verified 2026-07-04; do not re-scan)

Sources: Codex read-only IST (integrated below) + direct Claude verification of 2.1/2.2/2.9.

- **2.1 `tool_catalog.py` = stdlib-only leaf, partial Axis-A owner.** `_CATALOG` dict (`tool_catalog.py:~62-310`). Per-tool keys (directly verified `:30-130`): `channels` (WORKER/MCP tuple), `http_endpoint`, `http_method`, `governance_fields` (adapter-injected, never shown to model), `worker_description`, `parameters` (schema dict: `type` + `description` [+ `items`]), `required`, `mcp_docstring`, `mcp_hint` (`read_only`|`write`|`destructive`), `mcp_brevity_exempt`. Header: *"adapters read this module; models never see it."* **`parameters` + `required` already approximate a JSON-Schema properties/required object** → the growth-ready form is near-free, not a rewrite. 15 MCP tools / 14 worker tools.
- **2.2 The joined record is test-only.** `_operation_manifest()` (`test_adapter_parity.py:146-166`, directly verified) joins `CATALOG` + `action_registry.REGISTRY`: `channels`, `http_endpoint/method`, `parameters/required`, `actions`, `categories`, `params_type_fields`. Carries the comment `# Extension point: add later AP axes here when the axis is implemented.` — the promotion seam was deliberately pre-laid (BL-069 lineage, DocID `bl069-adapter-parity-tests-001`).
- **2.3 Axis-A declaration status per transport (Codex IST).**
  - **Worker: already store-fed.** `worker_canonical()`→`format_openai_tools()` builds OpenAI schema from the catalog (`tool_schema.py:61,77`). Subset filter `format_openai_tools(tool_names=...)` exists (`:90`). Runtime allow-list from M² governance bundle (`worker_loop.py:970-971`).
  - **MCP: description store-fed, param schema NOT.** Description via `mcp_docstring()` from catalog; but param signatures are **hand-written Python function defs** (`mcp_adapter.py:904-986`).
  - **HTTP: Axis B, not declaration.** Pydantic request models hand-written (`http_endpoints_fileops.py:73-156`) — inbound validation.
- **2.4 Hardcoded classification.** `WRITE_TOOL_NAMES` hardcoded (`tool_schema.py:67`), duplicating `mcp_hint` (`write`/`destructive` vs `read_only`).
- **2.5 `access_poll` asymmetry (one capability, three physical realizations).** Catalog: MCP-only (`tool_catalog.py:273-284`). MCP: exposed as tool (`mcp_adapter.py:985`). HTTP: no `/access*` route — realized via `/ops/pending/{id}` + `/ops/sessions/self/poll`. Worker: not LLM-exposed — hidden blocking loops (`_poll_for_write_approval` `worker_loop.py:508`; `_poll_for_read_session` `:699`). Execution unified at `OperationRouter.route_poll` (`operation_router.py:890`).
- **2.6 `denied_tools` carried-but-unconsumed.** Transported (`http_adapter.py:201-202`, `result_envelope.py:322-323`) but S5 exposure uses only `allowed_tools`; it does **not** subtract `denied_tools` (`worker_loop.py:970-971`).
- **2.7 Executor/governance already neutral & shared — DO NOT TOUCH.** `OperationRouter.dispatch_*` + `AccessService.check_access` (`access_service.py:537`) serve MCP and HTTP; Worker routes through S1 HTTP. Execution/governance is not the disease.
- **2.8 Reusable neutral pieces — do not rebuild.** `action_registry.py` (action→category→`params_type`), `operation_params.py` (neutral param dataclasses), `routed_results.py`, `wire_result.py`/`wire_renderers.py`/`surface_projection.py` (neutral result/projection), `governance_diagnostics.py`, `tool_failure_contract.py`, `bounds.py`, `test_adapter_parity.py` (drift guard + manifest prototype), `test_tool_schema.py` (worker/HTTP parity guard).
- **2.9 Layering (directly verified).** `tool_catalog.py` ∈ `EC/contracts` (leaf; imports nothing from workerbee/file_service/M2). `action_registry.py` ∈ `M2/flow` (upper). A contracts-level store **must not** import M2 → the join's M2-side (`category`, `params_type`) stays **test-asserted**, not a production import.
- **2.10 Token accounting (Codex IST).** `estimate_tokens()` counts message-array only, not tools (`worker_loop.py:137,1012`). Bootstrap char budget `check_bootstrap_budget` (`preflight.py:206`); tool-schema budget ignored. → no tool-cost measurement today.
- **2.11 Governance read/write classification (directly verified).** `action_registry.py` (`M2/flow`) is the SSoT: `ActionCategory(Enum)` = `READ`/`WRITE` ("Binary read/write model"), one category **per action** via `ActionSpec(name, category, params_type)`. Consumed by `AccessService` for read/write branching (→ per-client `read_auto_approve`/`write_auto_approve`, i.e. the UI auto-vs-workflow toggle). Uniqueness is structural (one enum value per action). A *tool* may span both: `edit_dry_run`→READ, `edit`→WRITE. **BL-090 does not touch this** — it is M²-side. Separately, EC's `mcp_hint` (3-way: `read_only`/`write`/`destructive`) is an *independent* classification used for MCP hints + worker `WRITE_TOOL_NAMES`; collapsed, it must agree with `ActionCategory` (§3.4 assertion).

---

## 3. Design

### 3.1 Backbone: the two-axis split

| Axis | What | Consumers | Roadmap relevance | Risk |
|---|---|---|---|---|
| **A — declaration** (outbound) | name, description, **param schema** told to the LLM | MCP registration, Worker OpenAI schema, **all future API-client formats** | **the entire client roadmap lives here** | low (read-only, additive) |
| **B — request validation** (inbound) | HTTP Pydantic models validating incoming `/access_*` | HTTP routes, Worker→S1, Tunnel→S1 | **none** — new clients need A, not B | high (touches validation) |

All Axis-A formats (MCP, OpenAI/Worker, DeepSeek, ChatGPT, Gemini, Claude API) share one JSON-Schema function-declaration core → **one schema emitter + thin per-format wrappers**, not N heavy generators.

**Principle.** The store owns **Axis-A truth** as a leaf. Phase 1 makes **both live Axis-A projections (Worker + MCP)** read from it. **Axis B stays hand-written + parity-guarded; generation deferred** (§8) — no new-client consumer, high risk.

### 3.2 The store

`capability_manifest.py` in `EC/contracts`, **stdlib-only leaf**. Promotes `_operation_manifest()` to a typed `ToolCapability` record. Base fields sourced from `tool_catalog` (unchanged as the LLM-text/param SSoT); the manifest **adds the topology axes** so the catalog stays stable and blast radius minimal:

- `toolset`: `"file_access"` — thin namespace, **one value in Phase 1**. Projections/grants may filter by it. No lifecycle machinery.
- **per-transport exposure-kind**: `{mcp, http, worker}` → `tool` | `ops-route` | `internal-loop` | `not-exposed`. **Declares the `access_poll` asymmetry (2.5) as data**, so a 4th transport reads how to expose poll instead of re-discovering it. **Execution unchanged.**
- `bounds_key`: reference into `bounds.py`. **No enforcement relocation** (behavior-preserving).
- `poll_binding`: where applicable.
- **params as JSON-Schema subset**: the lingua franca all Axis-A formats derive from; survives git/SQL param complexity (subcommands, flags, query strings) without redesign; carries token-minimal per-format projection cleanly. **Near-free** (2.1: catalog already holds properties+required). **Fence: form only — no git/SQL-specific schema fills now.**
- `action` name(s) as **strings**; M²-side `category`/`params_type` stay test-asserted (2.9).

### 3.2.1 Phase-1 JSON-Schema Profile (v0.4 — both reviewers' top gap)

The param subset is **bounded by the least-expressive live Axis-A format ∩ what the hand-written Pydantic models (Axis B) can validate** — not an arbitrary allowlist. A keyword that any live projection can't express, or Pydantic can't validate, is out of Phase 1.

- **Allowed (Phase 1):** `type`, `description`, `properties`, `required`, `items`, `enum`, `default`. (Covers every current `access_*` param — verify against the live catalog; likely only `type`/`description`/`items`/`properties`/`required` are actually used.)
- **Forbidden (Phase 1):** `$ref`, `anyOf`/`oneOf`/`allOf`, `patternProperties`, `additionalProperties: true`, `unevaluatedProperties`, `contentMediaType`, and any composition/reference keyword. These are what git/SQL will want — they arrive with that BL, which defines the richer subset **and** a static Pydantic meta-model to enforce it (§8).

**Enforcement (two layers, both in Phase 1):**
- **Build-time (A5):** the manifest builder validates every record on construction — profile conformance (allowed keywords only), axis totality (exposure-kind present for `{mcp,http,worker}`), `bounds_key` resolves, `action` names non-empty. A malformed ToolSet entry fails **loudly at build/startup** (surfaced via preflight), never at runtime.
- **Test-time (answers the reviewer question):** `test_capability_manifest` asserts profile conformance repo-wide → a future `$ref`/`anyOf` fails the suite instead of silently bypassing the Axis-B parity guard.

**Canonical examples (for the implementer):** `access_read` → `{path: {type: string, description: …}}`, required `[path]`. `access_write` → `{path: {type: string}, content: {type: string}}`, required `[path, content]`. Both trivially within the profile — proof the form is near-free today and only the *enforcement* is new.

### 3.3 Axis-A declaration reduction

- **Worker**: already reads catalog (2.3) → verify/tighten to read the manifest. No behavior change.
- **MCP**: switch param registration to build from the manifest param schema instead of hand-written signatures (description already from catalog). **This is the "adapter → projection" reduction, scoped to Axis A.** Live consumer: `external_1` (Claude), today — not speculative.
- **`WRITE_TOOL_NAMES`** ← manifest `mcp_hint`; hardcode deleted same commit.

### 3.4 Drift guards invert

`test_adapter_parity` + `test_tool_schema` now assert **store → projection**: store→MCP registration, store→HTTP routes, store→worker schema, exposure-kind vs reality. The cross-layer check (manifest action-names vs M² `REGISTRY` category/`params_type`) stays a **test assertion** (tests may import both layers). The parity net is what makes each Axis-A migration safe: old surface and store agree, then the old surface is deleted in the same commit.

**Classification-consistency assertion (v0.6, load-bearing governance guard).** The cross-layer test additionally asserts, for every action: `mcp_hint` **collapsed** (`read_only`→READ; `write`/`destructive`→WRITE) `==` M² `ActionCategory` (2.11). This nails the worker's write classification (`WRITE_TOOL_NAMES` ← `mcp_hint`) to the governance's read/write classification (`ActionCategory`, which drives auto-vs-workflow approval) so the two independent classifications can never silently diverge into a split-brain. A mismatch is a **finding, not an auto-fix** — same discipline as the `WRITE_TOOL_NAMES` equality guard.

### 3.5 Load-bearing invariant

**Byte-identical projection.** Every projection change leaves the emitted tool declaration **byte-identical** to pre-BL — but "byte-identical" is meaningless without a canonical form (v0.5). Compare a **canonical snapshot**, not raw bytes: per tool → `name`, `description`, `inputSchema.properties`, `inputSchema.required`, and any annotations/hints, serialized as **stably key-sorted JSON**. Normalize key order (irrelevant) but **do not** normalize away meaning — `required` membership, `default` values, and description text are load-bearing and must match exactly. Over-normalization that hides real drift is as much a failure as false key-order failures. Acceptance for AP-3a/AP-3b/**AP-3c** and the branch-end live-smoke. A drift here means a live LLM suddenly sees a different declaration.

**One declared exception (v0.8): AP-3d.** The byte-identical invariant holds through **AP-3c** for all 15 tools. **AP-3d** deliberately breaks it for exactly `access_edit` and `access_read_multi` (richer array-item schema) — a Triangle-gated *declared* client-facing change with its own acceptance + live-smoke, never mixed into the ownership migration. Everything else stays byte-identical; the other 13 tools stay byte-identical even through AP-3d.

### 3.6 Token efficiency + summary-readiness — structural, not machinery

Delivered as a *property*, not a mechanism: one definition, each projection selects the fields/tools it needs (the Worker `allowed_tools` subset filter is the live proof the mechanism carries).

**Summary-readiness (the resolved ToolSet question).** Phase 1 does **not** implement progressive disclosure (summaries-first, full-schema-on-demand) — that is a runtime *mechanism* with a client protocol and a token-measurement dependency (its own BL, §8). Phase 1 only guarantees a future summary can be **derived** with no extra structure, by ensuring the raw data is canonically present in the store:

| Summary ingredient | Source in the store after Phase 1 |
|---|---|
| toolset membership | `toolset` field (§3.2) |
| compact LLM-facing summary | `mcp_docstring` — already the ≤2-sentence selection text (MCP Tool Rules) |
| per-transport exposure | exposure-kind (AP-2) |
| risk class | `mcp_hint` (`read_only`/`write`/`destructive`) |

`summary_view = derive(toolset, mcp_docstring, mcp_hint, grants)` — a **read projection**, compiled on demand, never a persisted table. Phase 1 does not even write that projection; it only makes its ingredients canonical.

**Governance invariant (load-bearing).** Visibility is **exclusively a projection of MK grants / policy** (`allowed_tools`), never a second authority source. No `ProjectionVisibility` structure that could disagree with MK. Rationale: Target Architecture (MK defines policy, M² enforces, EC executes) + our recurring "Grant-Gap" lesson (BL-082/083) — a second authority surface is precisely the drift we keep paying for. A projection reads grants; it does not decide them.

**Excluded — `projection_hints`.** Not added in Phase 1 (ChatGPT's own rule turned on itself: no field without a reader). A hint field nobody projects *is* the dead-vorrat structure the whole ToolSet resolution avoids. Reopens with the Disclosure BL that actually consumes it.

**Not built:** a two-tier summary/full projection *runtime* — no consumer until tool-set volume (git/SQL) forces it and token cost is measured (§8).

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| **Store = stdlib-only leaf in `EC/contracts`** owning Axis-A tool *definition*; M² `action_registry` keeps action/category/typed-params (governance-consumed, untouched); cross-layer agreement is **test-asserted**. Record carries `action` as **strings**, not `category`/`params_type`/`governance_class` objects. | Preserves catalog leaf property; avoids `contracts→M2` layer inversion; matches "keep executors/registry intact". **⚠ Do not reopen to "move `action_registry` down" absent a forcing consumer.** *(Divergence: ChatGPT's `CapabilityRecord` includes `category`/`params_type`/`governance_class` — those are M²-owned; embedding them in a contracts leaf inverts layering or duplicates M² state. This row is the resolution.)* |
| **Two-axis split:** Axis A in-scope for store-driven declaration; **Axis B (HTTP request-validation) parity-guarded + deferred**. | Axis A carries the whole client roadmap and is low-risk/read-only; Axis B has no new-client consumer and touches inbound validation. **⚠ This is the deliberate scope line; "reduce all adapters now" over-reaches into B.** |
| **MCP param declaration becomes store-driven in Phase 1** (moved out of deferred after the client-roadmap info). **Contingent on AP-3a feasibility.** | `external_1` (Claude) is a live consumer today; MCP is the last hand-written Axis-A surface; leaving it forces every future API client to re-wire. σ-clean (live consumer + same-commit dead-code removal). **⚠ Contingency (v0.5):** if AP-3a proves FastMCP cannot register manifest-driven schemas byte-identically, MCP declaration falls back to **parity-guarded** (same treatment as Axis B) — an acceptable rescope, not a failure. |
| **Params stored as JSON-Schema subset**, not an `access_*`-thin dict. | Lingua franca of all Axis-A formats; survives git/SQL complexity without redesign; near-free (catalog already properties+required). **⚠ Form only — no git/SQL-specific fills now.** |
| `WRITE_TOOL_NAMES` **derived** from manifest `mcp_hint`. | Removes a hardcoded duplicate of store-owned information; live worker consumer. **Note (v0.5):** `mcp_hint` is a transport-named field used here as the risk classifier; Phase 1 derives from it as-is. Future naming may promote it to a transport-neutral `effect` (read/write/destructive) that `mcp_hint` then projects from (§8) — no rename now (churn without consumer). |
| **`mcp_hint`↔`ActionCategory` consistency asserted** (v0.6). | The worker classification (`mcp_hint`, EC) and the governance classification (`ActionCategory`, M², drives auto-vs-workflow approval) are independent; a cross-layer test nails them together (§3.4) so they cannot split-brain. Mismatch = finding, not auto-fix. |
| `access_poll` = capability with **per-transport exposure-kind (data)**; execution unchanged. | Asymmetry is real; declaring it lets a 4th transport read how to expose poll; relocating poll execution is behavior-touching → out. |
| `bounds` carried as a **key reference**; enforcement not relocated. | Single definition-side reference without touching the two enforcement sites. |
| **ToolSet = thin `toolset` field**; summary capability is a **derivable projection** (§3.6), not a materialized structure. | Growth-ready namespace + summary-readiness at near-zero cost (raw fields already canonical: `toolset` + `mcp_docstring` + exposure + `mcp_hint`); no dead vorrat structure. **Resolved (was Claude vs ChatGPT):** ChatGPT's "prepare, don't build" = Claude's "form not machinery" — same line, both had half. Progressive-disclosure mechanism → own BL (§8). |
| **Visibility is a projection of MK grants only**, never a second authority (no `ProjectionVisibility` source). | Target Architecture (MK policy / M² enforce / EC execute) + Grant-Gap prophylaxis (BL-082/083): a second authority surface is the drift we keep paying for. |
| `projection_hints` **excluded** from Phase 1. | No field without a reader (ChatGPT's own rule); reopens with the Disclosure BL that consumes it. |
| `denied_tools` fate → **Findings Collector**. | Carried-but-unconsumed (2.6); confirm dead then remove; an orphan, not the core disease. |
| **Deferred** (σ-Pivot): Axis-B generation, format wrappers, token-tiering, per-toolset grants, token measurement, bounds-enforcement move. | No forcing consumer in Phase 1. Reopen triggers in §8. |
| **Naming:** code artifact `capability_manifest.py` / type `ToolCapability`. Candidates: `capability_manifest.py`, `tool_declaration.py`, `tool_capability_declaration.py`. | Criteria: (1) avoid the runtime `capability_store.json` collision; (2) avoid visual clash with adjacent `tool_catalog.py`; (3) signal it owns Axis-A declaration; (4) don't undersell that it also carries topology (exposure/bounds/poll), which "declaration" narrows. BL/prose may still say "Tool Capability Store". *(open — operator/Triangle)* |

### 4.1 Decision → executing locus

Decisions are kept as one what/why record (above); each maps to where it is enforced. "Architectural (throughout)" = a cross-cutting decision that binds the whole BL, not a single AP.

| Decision | Locus |
|---|---|
| Store = contracts leaf; `action` as string; cross-layer test-asserted | AP-1 + architectural |
| Two-axis line (Axis B stays out) | architectural |
| MCP store-driven (contingent) | AP-3a / AP-3b |
| JSON-Schema profile — form / enforcement | AP-1 (form + build/test guard) / AP-3a (projection conformance) |
| `WRITE_TOOL_NAMES` derived + equality guard | AP-1 |
| `mcp_hint`↔`ActionCategory` consistency | AP-1 |
| `access_poll` exposure-kind; `bounds_key` reference | AP-2 |
| ToolSet field; summary derivable | AP-1 + architectural |
| Visibility = MK-grant projection only; `projection_hints` excluded | architectural (fences) |
| `denied_tools` verify-then-branch | AP-5 |
| Naming | AP-0 / operator |
| Deferred dispositions | §8 |

---

## 5. Affected Files

| File | Repo | Change | ~Lines |
|------|------|--------|--------|
| `Gepetto/EC/contracts/capability_manifest.py` | Gepetto | **NEW** — `ToolCapability` record + manifest builder (promoted from 2.2) + topology axes | ~180 |
| `Gepetto/EC/contracts/tests/test_capability_manifest.py` | Gepetto | **NEW** — manifest content, cross-layer (category/`params_type`) assertion, exposure-kind totality | ~120 |
| `Gepetto/EC/contracts/tests/test_adapter_parity.py` | Gepetto | repoint drift guards store→projection; drop test-local `_operation_manifest` | -30/+40 |
| `Gepetto/EC/contracts/tool_catalog.py` | Gepetto | minimal/none — stays LLM-text/param SSoT; topology axes live in the manifest | ~0-10 |
| `Gepetto/EC/workerbee/tool_schema.py` | Gepetto | `WRITE_TOOL_NAMES` ← manifest `mcp_hint` (delete hardcode); worker schema reads manifest | -10/+15 |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | Gepetto | param registration from manifest schema (Axis A) | +30/-20 |
| `Gepetto/EC/workerbee/tests/test_tool_schema.py` | Gepetto | assert worker schema + `WRITE_TOOL_NAMES` vs manifest | +20 |
| `workspace/master.md` (§4 SoT table) | Gepetto | add "Tool Capability Manifest" row | +2 |
| `workspace/BacklogMaster.md` | Gepetto | BL-090 close + **BL-087 rescope** (dep on BL-090; drop adapter/tool-split + store from its scope) | +15 |

**Watch-threshold:** `capability_manifest.py` stays well under the ~1000-line refactor trigger; if it approaches, the ToolSet split is the natural seam (post-Phase-1).

---

## 6. Work Packages

**DoD per AP:** no dead code (replaced code deleted same commit); AI-optimized comments only; Golden-Path green; **byte-identical projection preserved**.

| AP | Title | Content | Commit |
|----|-------|---------|--------|
| **AP-0** | Branch | `feature/bl-090` from `master` | — |
| **AP-1** | Manifest + first consumer | `capability_manifest.py` (`ToolCapability`, JSON-Schema-subset params, `toolset`); promote `_operation_manifest` logic; repoint `test_adapter_parity` at the production manifest. **First production consumer:** `WRITE_TOOL_NAMES` ← manifest `mcp_hint`, hardcode deleted — **gated by an equality assertion `derived == prior hardcoded set` in the same commit**. If the sets differ: **STOP**, do not "fix" — the hardcode had drifted from `mcp_hint`; surface as a finding. **Also add the `mcp_hint`↔`ActionCategory` consistency assertion (§3.4)** — mismatch = finding, not fix. Add the §8c reactive-trigger comments at their sites (record versioning, `mcp_hint`→`effect`, cross-layer binding). | `feat(contracts): AP-1 tool capability manifest + WRITE_TOOL_NAMES derivation` |
| **AP-2** | Topology axes (data) | Add per-transport **exposure-kind** (declares `access_poll` asymmetry), `bounds_key`, `poll_binding` to the record; parity tests assert exposure-kind vs reality. No execution change. Add the §8c bounds-relocation comment at `bounds_key`. | `feat(contracts): AP-2 per-transport exposure + bounds/poll bindings` |
| **AP-3a** DONE — GO | MCP feasibility gate (Axis A) | Variant = bundled `mcp.server.fastmcp` 1.x (no explicit-inputSchema API → schema derived from signature via pydantic). Mechanism **A**: synthetic `inspect.Signature` + `__annotations__`, **no exec** (func_metadata honors it). Pilot `access_read` byte-identical + behaviorally equivalent; all-15 canonical baseline frozen (preserving pydantic specifics: absent descriptions, titles, defaults, `additionalProperties:true`) as the AP-3b/3c yardstick. **Verdict GO.** Audit surfaced two AP-3b prerequisites beyond defaults → see AP-3b. | `refactor(mcp): AP-3a MCP manifest-driven feasibility + pilot` (committed) |
| **AP-3b** | Signature Source Completion | Source into manifest/catalog EVERYTHING needed to regenerate each Python signature byte-identically — the contract is signature-reproducibility, not just defaults: parameter **order** (assert per-tool), **default values** (❌ not manifest data today: `.` `*` `80` `False` `["__pycache__",…]` etc.), annotation **kind** (scalar→str/int/bool; array→list), required-vs-optional, and **required-omission** for all-optional tools (pydantic omits `required`). Guarded: assert regenerated signature/schema == frozen baseline for all 15. No migration beyond proof. **The `list[dict]`→`additionalProperties:true` array-item tension is NOT resolved here — it is the AP-3d decision.** | `feat(mcp): AP-3b signature source completion` |
| **AP-3c** | Full MCP migration — byte-identical | Only on AP-3b green: switch the remaining 13 tools to manifest/signature-driven registration. **Acceptance = canonical-snapshot identity (ALL 15) AND behavioral equivalence.** The clean diagnostic baseline; strictly behavior-preserving. `access_edit`/`access_read_multi` migrate to their **current (poorer) live form** via the annotation kind — enrichment is AP-3d, not here. No feature-flag/dual path; rollback = revert this commit. | `refactor(mcp): AP-3c MCP tool declaration from capability manifest` |
| **AP-3d** | Declared MCP schema enrichment (array tools) — **TRIANGLE-APPROVED (B, strict isolation)** | Deliberately changes the byte-identical invariant for exactly `access_edit`/`access_read_multi` (declared client-facing change, not a refactor); lands ONLY on the committed byte-identical AP-3c fixpoint. **Own acceptance:** only those 2 MCP schemas change; diff == exactly the intended richer `items`; other 13 byte-identical to AP-3c; **Worker/OpenAI projection asserted unchanged**; **Axis-B cross-check** — assert the HTTP Pydantic models for both tools accept the richer manifest schema exactly (Gemini: outbound enrichment changes how the LLM structures the inbound payload). No execution/governance change. **`additionalProperties` stays OUT of the profile** — today's `additionalProperties:true` is a FastMCP `list[dict]` flattening artifact, NOT semantics; the tools expect specific keys (`path`/`old_text`/`new_text`), so the richer object schema enumerates them and needs no `additionalProperties`. If a missing key errors, the schema is incomplete, not the profile too strict. **Live-smoke (mandatory, behavioral not load-only):** force real Claude Desktop to generate a **multi-item `access_edit`** (several `old_text`/`new_text` pairs in one call) + a multi-path `access_read_multi`, and push them successfully through the pipeline — proves the LLM doesn't strauchel/invent keys under the stricter schema; plus tool-list load, a read, and a governed write-approve cycle. | `feat(mcp): AP-3d declared array-schema enrichment` |
| **AP-4** | Live-Smoke (branch-end) | live `external_1` (Claude Desktop): tool list loads; the 13 unchanged tools canonical-identical to baseline; the 2 array tools match their **intended AP-3d** schema (not flagged as regression); read + write-approve **+ one error path** behaviorally equivalent. `internal_2` worker run: schema unchanged. **On divergence despite identical schema → revert the offending AP-3c/AP-3d commit, log as finding.** (AP-3d also carries its own targeted smoke; this is the comprehensive final pass.) | — |
| **AP-5** | Findings collector | `denied_tools`: **first verify whether S5 ignoring it is intended — check M² governance rules AND any documented downstream diagnostic/UI/wrapper contract** (v0.5). No consumer/contract → remove dead transport + 1-sentence history in commit. Intended diagnostic contract → keep + add consumer/guard, or move to owning BL. **Latent deny-override gap → spawn a BL; do NOT remove or silently fix in Phase 1.** Any drift found; small fixes only. | `chore(contracts): BL-090 findings cleanup` |
| **AP-6** | Docs + Merge | master.md §4 row + baseline; BacklogMaster BL-090 close + **BL-087 rescope**; `--no-ff` merge; tag. | `docs: BL-090 complete` |

> **AP-3 sequence (load-bearing).** AP-3a (DONE): baseline + one-tool pilot proved mechanism A byte-identical, no exec; all-15 canonical baseline frozen. The audit split the remaining work into three, because the contract is full **signature-reproducibility**, not just defaults, and because the array tools force a genuine schema decision: **AP-3b** sources the signature ingredients (order/defaults/annotation-kind/required-omission) with a guarded `regenerated == baseline` assertion; **AP-3c** migrates all 15 **byte-identically** (array tools keep today's poorer form via annotation kind) — the clean diagnostic fixpoint; **AP-3d** then, and only after a Triangle-approved decision, deliberately enriches the 2 array tools' MCP schemas with its own acceptance + live-smoke. Diagnosis stays clean: if something breaks after AP-3d, it is the enrichment, not the ownership move. Rollback per AP = revert that commit (§9).

---

## 7. Testing

**Golden-Path suite (commit gate per AP):**
```
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto
```
(Full run needs admin PowerShell — `C:\Temp\pytest-gepetto` temp-cleanup hits WinError 5 otherwise.)

**Automated:** `test_capability_manifest.py` (manifest content; cross-layer category/`params_type` agreement; **`mcp_hint`-collapsed ↔ `ActionCategory` consistency per action, §3.4**; exposure-kind totality across `{mcp,http,worker}`). `test_adapter_parity` repointed (store→MCP registration, store→HTTP routes, store→worker channel, exposure-kind vs reality). `test_tool_schema` (worker schema vs manifest; `WRITE_TOOL_NAMES` derivation). AP-3a/3b canonical-snapshot + behavioral-equivalence baseline assertions.

**Manual (AP-4):** from ProArt, drive Claude Desktop (`external_1`) — tool list + schemas byte-identical, read + write-approve cycle; one worker run (`internal_2`) confirming identical schema. Rationale: AP-3 changes MCP registration → green suite ≠ green live (BL-062 precedent).

---

## 8. Deferred — disposition (v0.7: nothing lives *only* here)

Everything forward-looking either is a **fence** (part of this frozen concept), has an **existing BL home** (pointer only), or is a **reactive micro-trigger** (persists as a site-local code comment — no card, no AP, because it has zero present work and fires only on a condition). No new backlog card is created for BL-090's deferrals.

**8a — Out of scope (fences; part of the concept).** Not built in Phase 1, by decision:
- Axis-B HTTP Pydantic **generation** (parity-guarded only; hand-written stays).
- Progressive-disclosure **runtime** / token-tiering (two-tier summary/full).
- ToolSet lifecycle / registration / "marketplace" machinery.
- `projection_hints` (no reader).
- Per-turn dynamic tool activation.

**8b — Forward work with an existing home (pointer only, no tracking here).**
- Progressive Disclosure + tool-schema token measurement + API-line token measurement → **BL-091**. (API-line note: **not** a BL-087/Desktop blocker — Desktop hosts manage their own context; it is an API-line dependency where Gepetto builds the request.)
- Format wrappers per API client → **BL-087** (ChatGPT tunnel) + future per-client API BLs. Phase 1 ships the one emitter Worker+MCP need today.
- Richer JSON-Schema subset + static Pydantic meta-model + per-toolset grants → the **git/SQL ToolSet BL** (**BL-006** for git; SQL BL created when that work starts). Andock there, not here.

**8c — Reactive micro-triggers (persist as site-local code comments, added in the noted AP — no card, no AP-of-their-own).** Each is "if `<trigger>`, do `<x>`" with no present work:
- `ToolCapability` record versioning — comment at the record (AP-1): if it ever gets serialized/persisted or read cross-process, add `schema_version`.
- `mcp_hint` → transport-neutral `effect` — comment at the field (AP-1): if an API-line/governance consumer needs a neutral read/write/destructive effect, promote and project `mcp_hint` from it.
- bounds enforcement relocation — comment at `bounds_key` (AP-2): if MCP/HTTP bounds enforcement drifts, relocate enforcement to the capability.
- Cross-layer runtime binding — comment at the cross-layer test (AP-1): if a runtime "action not found in registry" mismatch appears, evaluate a stronger binding than the test assertion.

---

## 9. Handoff (cold-start contract)

- **Status:** **v0.9 — MCP declaration fully manifest-driven, byte-identical.** AP-1/2/3a/3b/3c committed; baseline **2752**. All 15 MCP tools go through one seam; `_DISPATCH` bidirectionally guarded; worker/HTTP untouched; write-approve governance path proven unchanged through the seam. No open backlog card owed by BL-090.
- **Key execution point:** **AP-3d** (Triangle-approved, B) is the only remaining declared change — richer array-item schema for `access_edit`/`access_read_multi`, isolated on the AP-3c fixpoint, own acceptance + behavioral live-smoke (multi-item edit). Then AP-4/5/6.
- **What is decided (do not reopen):** §4. Most likely to be reopened in error: **(1)** leaf-layering — do not move `action_registry` down; **(2)** the two-axis line — Axis B stays out; **(3)** JSON-Schema param form — form only, no git/SQL fills now (§3.2.1).
- **What is frozen (do not re-scan):** §2. IST WOs: Codex read-only IST (integrated); Claude direct verification of `_operation_manifest` (2.2), `_CATALOG` (2.1), layering (2.9). **BL-089 is confirmed assigned** (absence-state enumization) → BL-090 is correct, not a phantom; BL-091 (Progressive Disclosure) already carded.
- **What is open:** nothing blocking. Naming (§4) is a minor operator choice. All review points adjudicated (see changelog for the rejected ones).
- **What comes next:** **AP-3d** (declared array enrichment, Triangle-approved) → AP-4 (branch-end live-smoke) → AP-5 (findings; incl. the `access_read_tail` description-says-50-vs-signature-80 inconsistency flagged in AP-3b) → AP-6 (docs + merge + BL-087 rescope).
- **Sequencing:** per-AP Golden-Path gate; Mirko runs git / pytest / live-smoke. Byte-identical invariant per AP through AP-3c; AP-3d is the one declared exception (§3.5).
- **Rollback:** each AP is one commit. If a later check fails (esp. AP-4 live behavioral divergence despite identical schema), revert that AP's commit — no dual-path/feature-flag carried. The divergence is then a finding, not a silent fix.
- **Baseline:** 2711 tests (after BL-086); branch `master` → cut `feature/bl-090`.
- **Reference files:** this concept; `workspace/master.md` §3 (Golden Paths) + §4 (SoT); `workspace/BacklogMaster.md` BL-087 (rescope target) + BL-090 cards; Codex IST (in-chat).

### Breakout sessions
Open only if an AP surfaces a side question needing its own IST→Concept→Review cycle. Naming `bl-090x`; parent feature branch; result flows back via handoff.

---

## 10. Work Orders (chat → Claude Code)

Authored **per implementation AP at execution time** (AP-1, AP-2, AP-3). AP-0 (branch), AP-5 git steps, AP-6 docs → chat does directly, no WO. Not written now (concept is pre-Triangle). Each WO ≤ 5 KiB, references this concept by §-anchor (never restates semantics), names in-scope files + forbids the rest, ends with a ready-to-run `git add`/`git commit --no-verify` block for Mirko.