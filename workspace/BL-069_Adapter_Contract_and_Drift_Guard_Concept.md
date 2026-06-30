# BL-069 — Tooling Adapter Contract & Drift Guard

**Type:** RESEARCH → Build · **Scope:** CROSS · **Size:** M–L
**Date:** 2026-06-30 · **Maintainer:** Mirko Kubin
**Status:** Approved — Triangle round 2 (ChatGPT · Gemini · Grok). AP-0 next.

---

## 0. Context & Goal

Both adapters — MCP (`gepetto-access`, cloud AI) and HTTP (S1 `file_service`, local workers + UI + future API adapter) — are thin wire layers over one shared `OperationRouter` → `file_ops`. Audience is exclusively AI; tokens are the scarcity.

**Goal:** same semantic operation → same contract; role-driven differences explicitly allowed.
1. **Drift-detectable by contract** — a parity test (inventory, then shape) makes divergence go red, instead of relying on discipline.
2. **Projection-ready by design** — the contract is shaped so a third adapter (API) becomes a thin projection later. Auto-registration / generators are **not** built now (σ-Pivot); a clean future option, not this BL.

Not "make the adapters identical" — "make the shared contract explicit, the drift visible, the real bugs gone."

---

## 1. IST Analysis (live-verified)

Verified live: `mcp_adapter.py`, `http_endpoints_fileops.py`, `http_endpoints_ops_pending.py`, `tool_catalog.py`, `action_registry.py`, `file_ops.py` (cap enforcement), `worker_loop.py` (response parsing), MK governance (`max_bytes` default + semantics). **Remaining (AP-0):** governance endpoints (`ops_clients`, `ops_sessions`) + `http_common` renderer internals.

### 1.1 FileOps inventory — already symmetric
12/12 FileOps exist on both MCP-tool and HTTP-endpoint (`/access_read` closed the pre-BL-070 gap). Real divergence is in **form, role, shape** — not inventory. (Shared *completeness* gaps — a command missing on *both* adapters — are invisible to a symmetry audit and are split to **BL-082**.)

### 1.2 The real asymmetries

| # | Asymmetry | Nature |
|---|---|---|
| A1 | Poll/approval role. MCP: one `access_poll`. HTTP: `/ops/pending` list/detail/approve/reject. | Mixed: approve/reject/list = *legitimate* (cloud AI is never approver; Actor≠Actor). Requester-poll disguised as "GET detail" → naming drift. |
| A2 | `read_multi` response shape. MCP = full single-read shape per file; HTTP = reduced hand-built per-file dict. | **Real bug** — same op, two per-file shapes. |
| A3 | Validation bounds hardcoded in HTTP Pydantic models only; MCP none. | Adapter-resident, asymmetric. §1.4 / §3.3. |
| A4 | Five audit fields on every response, even trivial auto-approve. | Token cost. |

### 1.3 Two classification SSoTs already exist (no god-file)
- `tool_catalog` (EC/contracts, **stdlib-only**) — model-facing: channels, descriptions, `http_endpoint`/method, params-as-text, `mcp_hint`.
- `action_registry` (M2/flow, **deliberately MCP-free**) — routing: name, READ/WRITE category, param-type; "exactly three fields" by design.

→ Missing axes (role-class, structured bounds, response-profile) dock onto the **layer-correct home**, never a third god-module. (Guard against the opposite failure — scatter-contract — in §3.5.)

### 1.4 Three cap axes (root of A3)

| Axis | Question | Today | Semantic owner |
|---|---|---|---|
| Governed read-volume — `max_lines`/`max_bytes` | What may *this client* read? | governance.db `clients` → enforced in `file_ops` (`0 = unlimited`, semantics documented as policy-engine-owned). Symmetric. | MK/M² governance seam |
| Per-call sanity — `lines`/`max_depth`/`paths`/`max_results`/`context_lines` | What is a sane *single* call? | Hardcoded Pydantic caps in HTTP only. No source, asymmetric. | EC/S1 operation-contract default, later MK/M²-overridable |
| (future) per-model — context/KV | What can *this model* hold? | none | Assessment/Epoptis source, consumed by context manager (downstream) |

`lines≤500` is per-call sanity, **not** redundant with governed `max_lines`. Both real; both must be transparent + overridable (§3.3). The three owners stay distinct — not all dumped into one "control DB".

### 1.5 Structural root: split wire renderers
A2, A4, and the shape half of A3 share one root: **two independently-authored wire renderers**. While each adapter authors its own shape, drift is structurally possible. The inbound side already has the cure pattern (catalog projection); the outbound side has no neutral renderer yet.

### 1.6 Supporting findings
- **Worker parser robust to missing keys**: `worker_loop` uses `.get()` + `isinstance` guards throughout → absent fields = `None`, no crash. Schema elasticity is not a *code* risk; the *cognition* risk for small LLMs is answered by §3.4 (stable container), not code.
- **`max_bytes` default 0**, `0 = unlimited` in `file_ops` → an external client without an explicit cap has no absolute ceiling today (the OOM window — §3.3).
- **Header/comment drift**: `mcp_adapter` `DependsOn: fastmcp@2.14.0` (wrong post-BL-080); both HTTP files `fastapi@0.104.1` (stale); fileops summary lists 6 of 12 endpoints.

---

## 2. Symmetry Contract (the line)

Capability parity, not 1:1 tool↔route mirroring (MCP = tool-calls, HTTP = REST).

**Must be identical (requester-facing class):** operation existence per channel intent; parameter contract + bounds; **response profile** for the same operation; error taxonomy (`reason_code`).

**Legitimately divergent (transport / role):** HTTP status codes (the *projection* of a neutral `reason_code`, not an independent concern); operator-facing approval surface (list/approve/reject — HTTP/UI-only, Actor≠Actor); fast-path poll UX; request idiom (tool-call vs REST body).

**Response profiles:** `model_compact` (requester-facing, token-lean, **identical across adapters**) vs. `operator_detail` (UI/debug, richer — may differ). Rule: same operation → same declared profile across adapters; a different profile only when role/class requires it.

**Error spine:** the neutral renderer carries `reason_code` (BL-075); each hull maps it — HTTP → status + body; MCP → error object. One taxonomy, two projections.

---

## 3. Design

Two transport-neutral concerns; each adapter is a thin projection. Axes dock onto layer-correct homes — neither god-file (§1.3) nor scatter-contract (§3.5).

### 3.1 Inbound — extend existing contract SSoTs (not centralise)
- **role-class** (requester / operator) → home resolved in **AP-0 by IST**: if the router actually branches requester vs. operator behaviour it is *flow role* → `action_registry` (bounded 4th field); if it only governs which channel exposes the op it is *exposure role* → `tool_catalog`/a tiny contract leaf. Decided by code, not assumed.
- **structured per-call bound names** → named in the contract; **values** come from the BoundSource (§3.3), never the adapter, never static catalog constants.
- **response-profile** → declared alongside the renderer (§3.2).
- **de-conflate** model-facing `channels` vs. physical `http_endpoint` existence (`access_read` divergence case).

### 3.2 Outbound — neutral renderer, staggered
One neutral renderer: `Routed{Read,Write,Poll}Result → canonical wire body`. Each adapter = thin hull (MCP: dict; HTTP: `(status_code, JSONResponse)`). Staggered but **not optional** (A4 needs one shared renderer home regardless):
- **First: minimal read renderer** — covers read ops; dissolves A2 (`read_multi` per-file entry built via the shared single-read renderer). Built minimal (shape only) so the next step adds suppression on the *same* renderer — no double build.
- **Then: write/poll renderer** — once the read renderer is proven clean.

Location: a `contracts/`-level renderer module, sibling to the result types. Status-code map (HTTP) and error-object mapping (MCP) are the **only** hull-resident transport concerns. (AP-0 confirms no circular import with `tool_catalog`/`action_registry`.)

### 3.3 Limit frame — BoundSource, visible overridable defaults

**Operator principle (refined):** the token/context process must be transparent and modifiable; no context restriction lives as an adapter-local or hidden constant; **unbounded must be explicit data, not absence of data.**

Rules:
- **No adapter-local hardcoded limits.** All bounds read from a named **BoundSource** at the enforcement seam (small module under EC/file_service — e.g. `bounds.py` / `file_ops.get_sanity_bounds(op)`; exact location AP-0). The catalog only *names* which bounds apply.
- **BoundSource may carry explicit static defaults iff** they are visible, documented, test-covered, and override-ready (config/env now; control-DB later). Finite defaults allowed under that condition. BL-069 does **not** introduce the control DB or per-model logic (σ-Pivot).
- **Interim safety default (operator decision — Option 2):** the BoundSource ships a visible, overridable safety default (e.g. a byte ceiling) for clients lacking an explicit value → closes the OOM window. **MCP/Claude carries an explicit `unlimited` entry with operator rationale** — unbounded by intent, as visible data, never a silent `0`. Honours "MCP unbounded" while removing the silent-`0` exposure.
- **Boundary validation stays at the adapter** but **contract-sourced**: since per-field Pydantic constraints evaluate at import time, contract-sourced bounds require runtime validators (`model_validator(mode="before")` / `BeforeValidator` fed the current BoundSource), not field constants. Cost accounted for in AP-3.
- **No DB migration in BL-069** (BL-062 boundary). **Semantic ownership stays split** (§1.4) — bounds are not all dumped into one "control DB".
- **Transparency:** every applied bound (truncation) signalled symmetrically in output (extending BL-026/A5), so the future context manager can see every restriction.

OOM exposure beyond the interim safety default is closed later by Assessment-fed per-model values (downstream), not by a hardcoded ceiling here.

### 3.4 Audit suppression — stable container, three modes
Model-facing output keeps a **stable top-level frame**; audit/diagnostic fields live under a single `diagnostics` container, not scattered Optional top-level keys (cognitively stabler for small LLMs than appearing/vanishing fields). Modes: `default` → diagnostics omitted/marked absent; `deviant` → diagnostics carries only fields differing from the stable/approved expectation; `debug` → full. **MCP debug via server-ENV only**, never an inbound tool parameter (avoids a token tax on every tool signature and keeps the outbound-diagnostic feature out of the cloud AI's interface). Internal metadata always exists; only the model-facing projection slims.

### 3.5 Parity + manifest test — and Golden Path
- **Phase 1 (AP-1):** inventory parity (registered MCP tools == catalog set; registered HTTP routes == catalog endpoints; channel membership matches reality) **+ operation-manifest test**: per operation, assemble all axes (channels, bindings, role-class, param contract, bound keys, response profile, reason_codes) and assert completeness — guards against scatter-contract drift across `tool_catalog` / `action_registry` / BoundSource / renderer.
- **Phase 2 (from the renderer):** structural shape equality per profile.
- The parity + manifest test **joins the permanent Golden Path** (master.md §3) so drift cannot hide again.

---

## 4. Triangle Decisions (resolved)

| Q | Decision |
|---|---|
| Q1 bound source | All bounds from a named BoundSource with **visible, overridable, tested defaults**; unbounded = explicit data. Per-call sanity is *not* a static constant. |
| Q2 axis homes | role-class home resolved by **AP-0 IST** (flow vs exposure). BoundSource = small seam module under EC/file_service; catalog names the bound, seam supplies the value. |
| Q3 renderer location | `contracts/`-level module; status-map + MCP-error-object are the only hull-resident transport concerns. |
| Q4 suppression | Stable `diagnostics` container + three modes; **MCP debug via server-ENV only**. |
| Q5 requester-poll | Contract-name the worker-self-read path (`pending_poll_own`); no new route until ergonomics prove need. |
| Q6 build scope | RESEARCH→Build, one branch, AP-0 hard gate, parity-test-first; auto-registration deferred. |
| OOM | **Option 2** — interim visible overridable safety default; MCP explicit `unlimited`-with-rationale. |
| completeness gaps | Split to **BL-082** (registered); AP-0 may absorb trivial cases. |

---

## 5. Affected Components (preliminary)
`tool_catalog.py` (bound *names* + axis de-conflation; possibly role-class per AP-0); `action_registry.py` (role-class iff flow-role); NEW BoundSource (EC/file_service); NEW neutral renderer (`contracts/`-level); `mcp_adapter.py` + `http_endpoints_fileops.py` + `http_common.py` (project from renderer + contract; Pydantic field constants → runtime validators; read_multi via shared renderer; diagnostics container); `file_ops`/router (bound enforcement + truncation signalling); NEW parity + manifest test; header/comment cleanup (3 files); tests across `file_service/tests` + `contracts/tests`.

---

## 6. Dependencies & Boundaries
**Hard:** BL-026 (`tool_catalog`), BL-070 (`/access_read`, `action_registry`, `http_common`), BL-075 (`reason_code`). **Soft:** BL-080 (header `DependsOn` corrections).
**Not in scope:** completeness/ergonomy gaps (**BL-082**); per-model limit DB / Assessment KV-probing (downstream); store-crossing read-cap coordination (**BL-062-IV**); context-budget guard (**BL-077**); identity/trust/topology (**BL-062** I–III); `/execute` contract (**BL-064**); auto-registration / generators (deferred).

---

## 7. Risks & Fallback

| Risk | Mitigation |
|---|---|
| Test churn (shapes/audit fields). | Parity phase-split; shape tests migrate to canonical profiles at the renderer (explicit AP-5/6 note). |
| Over-neutralization (transport concerns into neutral body). | §2 enumerates allowed divergence; neutral body stops at the wire-body. |
| Frame-vs-policy creep (building the limit system). | σ-Pivot: BoundSource seam + visible defaults only; no per-model logic, no DB migration. |
| Pydantic runtime-validator complexity (AP-3). | Contained to the request-model validation layer; covered by tests; flagged as the AP-3 cost driver. |
| AP-0 governance drift bleeds into BL-062. | AP-0 **hard gate**: drift outside FileOps/poll → pause + rescope. |
| Scatter-contract across the axis homes. | Operation-manifest test (§3.5). |

**Fallback:** AP-1 (parity+manifest) + AP-3 (BoundSource) + AP-8 (drift cleanup) already deliver frame-cleanliness + drift guard; the neutral renderer (read/write/poll) may split to a follow-up — phase-1 holds the line.

---

## 8. Implementation Order (preliminary APs)

| AP | Content | Gate |
|---|---|---|
| AP-0 | Branch; complete IST sweep (governance endpoints + `http_common`); **scope gate**; resolve role-class semantics (flow vs exposure); locate BoundSource + renderer modules (no circular imports). | doc |
| AP-1 | Parity **phase 1** (inventory) + operation-manifest test → permanent Golden Path. | full suite |
| AP-2 | Operation-axis cleanup: role-class (per AP-0), channel/endpoint de-conflation, operation ids. | full suite |
| AP-3 | BoundSource + contract-sourced runtime validators; boundary validation retained; `file_ops` backstop; Option-2 safety default + explicit MCP `unlimited` entry. | full suite |
| AP-4 | Minimal neutral **read** renderer + `read_multi` shape fix (A2). | full suite |
| AP-5 | Audit suppression (diagnostics container, three modes, server-ENV debug) on that renderer (A4) + truncation signalling; migrate read shape-tests to canonical profile. | full suite |
| AP-6 | Neutral **write/poll** renderer; `reason_code` mapping in hulls; parity **phase 2** (shape); migrate remaining shape-tests. | full suite |
| AP-7 | Requester-poll contract-name (`pending_poll_own`), no new route (A1). | full suite |
| AP-8 | Header/comment drift cleanup (factual `DependsOn`/summary only, no prose history — Comment Rule). | full suite |
| AP-last | Docs (master.md §6, fact sheets); live smoke — default vs debug suppression, truncation-signalling symmetry across MCP+HTTP, `pending_poll_own`; persist parity map; register any follow-ups. | full suite + live smoke |

Each AP fits 1–2 responses; full-suite green (master.md §3) is the commit gate for every AP. Entry baseline: **2298**.

---

## 9. Open Items / Handoff
- AP-0 IST resolves: role-class home, BoundSource + renderer module locations, governance-surface scope-gate, no-circular-import check.
- All Triangle decisions resolved (§4). On AP-0 completion the AP-1 Codex work order follows.
