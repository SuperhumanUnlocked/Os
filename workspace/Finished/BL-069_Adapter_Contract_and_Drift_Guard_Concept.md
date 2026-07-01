# BL-069 — Tooling Adapter Contract & Drift Guard

**Type:** RESEARCH → Build · **Scope:** CROSS · **Size:** M–L
**Date:** 2026-06-30 · **Maintainer:** Mirko Kubin
**Status:** Closed — merged to `master` (2026-06-30). AP-6 struck (consumer-gated, §8). Concept of record.

---

## 0. Context & Goal

Both adapters — MCP (`gepetto-access`, cloud AI) and HTTP (S1 `file_service`, local workers + UI + future API adapter) — are thin wire layers over one shared `OperationRouter` → `file_ops`. Audience is exclusively AI; tokens are the scarcity.

**Goal:** same semantic operation → same result surface; role/transport differences explicitly allowed.
1. **Lossless, adapter-symmetric result surface** — adapters transport, they do not interpret. Internal routed results stay rich and domain-local; adapters must not drop, rename, or reshape semantic result information independently.
2. **Drift-detectable by contract** — a parity + manifest test makes divergence go red.
3. **Projection-ready by design** — a third adapter (API) becomes a thin projection. Auto-registration / generators **not** built now (σ-Pivot).

Not "make the adapters identical" — "make the shared contract explicit, the drift visible, the real bugs gone."

---

## 1. IST Analysis (live-verified, AP-0 complete)

Verified live across the adapters, `tool_catalog`, `action_registry`, `file_ops`, `operation_router`, `routed_results`, `http_common`, `write_executor`, MK governance, and the governance/session endpoints.

### 1.1 FileOps inventory — already symmetric
12/12 FileOps exist on both MCP-tool and HTTP-endpoint. Real divergence is in **form, role, shape, and wire-loss** — not inventory. Shared *completeness* gaps (a command missing on both) → **BL-082**.

### 1.2 The real asymmetries

| # | Asymmetry | Nature |
|---|---|---|
| A1 | Requester-poll split. MCP: one `access_poll`. HTTP: `/ops/pending/{id}` (write-pending) **+** `/ops/sessions/self/poll` (read-session). | One capability, two HTTP bindings vs one MCP tool. Operator surface (list/approve/reject, clients/sessions governance) is legitimately HTTP/UI-only (Actor≠Actor). |
| A2 | `read_multi` per-file shape: MCP = full single-read shape; HTTP = reduced hand-built dict (drops `failure_class`/diagnostics). | Real bug. |
| A3 | Per-call sanity bounds hardcoded in HTTP Pydantic models only; MCP none. | Adapter-resident policy, asymmetric. §1.5 / §3.3. |
| A4 | Five audit fields on every response; **wire-loss** at the render boundary (A4′). | Token cost + information loss. |

### 1.3 Two classification SSoTs already exist (no god-file)
- `tool_catalog` (EC/contracts, **stdlib-only**) — model-facing: channels, descriptions, endpoint/method, params-as-text, hint.
- `action_registry` (M2/flow, **deliberately MCP-free**) — routing: name, READ/WRITE category, param-type.

### 1.4 Result taxonomy is rich internally; the boundary loses it (the core finding)
`RoutedReadResult` / `RoutedPollResult` already share a good internal form (`outcome`, `data`, `failure_class`, `reason`, `diagnostics`, `meta`; None/empty omitted). The damage is at the **adapter render boundary** (T5):
- HTTP poll **error** drops `reason` (incl. hub-failed `op_result.reason`), `data`, `meta`, `diagnostics`.
- MCP read **error** renames `reason` → `message` (field-name drift between adapters).
- MCP read-session fast-path handoff loses the original read `reason`/`diagnostics`.
- HTTP `read_multi` per-path loses `failure_class` and diagnostics.

Read carries a **richer** failure taxonomy than write — under `failure_class` (13+ values: `file_not_found`, `not_a_directory`, `is_directory`, `path_validation_error`, `edit_validation_failed`, …), not `reason_code`. Poll carries `ownership_violation`, `hub_unavailable`, `s1_unavailable`, plus terminal states. **`reason_code` is write-executor-internal** — produced on write failures, mapped write-side, never reaching the routed DTOs or the wire; it collapses into `failure_class="domain"` on the hub path.

→ The fix is **lossless rendering**, not taxonomy inflation. The distinction already exists; it must reach the wire intact and identically across adapters.

### 1.5 Three cap axes (root of A3) — unchanged
Governed read-volume (`max_lines`/`max_bytes`, enforced in `file_ops`, symmetric, MK/M² seam) · per-call sanity (`lines`/`max_depth`/`paths`/`max_results`/`context_lines`, hardcoded HTTP-only, EC/S1 owner) · future per-model (Assessment, downstream). All must be transparent + overridable (§3.3); owners stay distinct.

### 1.6 Errors vs observations
`truncated=True`, `files_skipped`, `tree stat=None`, edit `multiple_matches`/`not_found` are **not failures** — they are success-with-observation. Treating them as `failure_class` would be the "everything is an error" anti-pattern. They belong on a **signals** axis (§2).

### 1.7 Supporting findings
- Worker parser robust to missing keys (`.get()` + guards); cognition risk answered by the stable container (§3.4).
- `max_bytes` default 0 = unlimited → OOM window (§3.3).
- Header/comment drift: `mcp_adapter DependsOn: fastmcp@2.14.0` (wrong post-BL-080); HTTP files `fastapi@0.104.1` (stale); fileops summary lists 6/12.
- Several access reasons (`unknown_client`, `unoccupied_slot`, `no_workspace_assigned`, `not_a_file`, `path_not_found`, …) have **no** `failure_class` mapping in `tool_failure_contract` — symmetric (both adapters), not drift → completeness follow-up (§6), not BL-069 code.

---

## 2. The WireResult Contract (the line)

**Principle: adapters transport, they do not interpret.** One neutral, requester-facing **WireResult**; internal routed results stay rich and domain-local; adapters never drop, rename, or reshape semantic information independently.

**Three result levels — not one flat code list:**

| Level | Purpose | Examples |
|---|---|---|
| `outcome` | What happened. | `success` · `denied` · `error` · `session_required` · `pending_confirmation` · `approved` · `rejected` · `expired` |
| `issue` | Why not normally successful (errors + denials **only**). | `{code, class, message}` — `code` stable + family-prefixed (`file.not_found`); `class` coarse (from `failure_class`); `message` readable |
| `signals` | Success-with-constraint observations (**not** errors). | `result.truncated` · `search.files_skipped` · `tree.stat_unavailable` — each `{code, message, continuation?}` |

**Issue invariant:** `error` → `issue` REQUIRED; `denied` → `issue` OPTIONAL (a groundless terminal denial is legitimate-as-mapped; reaching denial reasons to the consumer at the source is BL-083); every other `outcome` → `issue` FORBIDDEN.

`issue`/`signals` are **mapped from existing distinction** (failure_class / reason_code / file_ops markers), never invented. **No `remediation`/`retryable`** — no producer today (σ-Pivot; candidate follow-up, see §6). The MCP `reason→message` rename and the HTTP-poll `reason`-drop are **bugs to fix**, not variants — field names are identical across adapters.

**Profiles (internal):** `model_compact` (requester-facing) = `outcome` + `issue`/`signals` + `data`; `operator_detail`/`debug` add `diagnostics` + `meta`. **External surface keeps its per-surface idiom:** requester-facing external bodies stay `status`-keyed (MCP + HTTP read/write) / `outcome`-keyed (HTTP poll) — WireResult is the **internal** contract; the hull applies a deterministic, **lossless SurfaceProjection** (may rename `outcome→status`, must not drop `reason`/`failure_class`/`data`/`meta`/`diagnostics` or any `issue`/`signal` admitted by the profile). **Hull-resident transport concerns:** SurfaceProjection, HTTP status code (a *projection* of `outcome`/`issue.class`), MCP error-object framing. Both adapters' semantic surfaces are identical + lossless; a native `outcome`-keyed external shape is **rejected** (§4).

**Issue taxonomy — small, family-based, mapped (not invented):** `path.*` · `file.*` · `access.*` · `action.*` · `edit.*` · `system.*` · `poll.*` (real poll problems only — `approved`/`expired`/`rejected` are `outcome`s, not issues). Existing `failure_class`/`reason_code` values map into these families; write's `reason_code` is *a* source, not the sole truth.

---

## 3. Design

### 3.1 Inbound — extend existing SSoTs (resolved by AP-0)
- **role-class is exposure, not flow** (AP-0/T3: the router branches on `decision.status`, never on role). → **no new field.** Requester-facing = catalog membership; the operator surface (clients/sessions governance, approve/reject) is a **separate named HTTP-only list** in the contract. The manifest test asserts: every catalog op is requester; the operator list is explicit.
- **bound names** in the contract; **values** from the BoundSource (§3.3).
- **de-conflate** model-facing `channels` vs physical `http_endpoint` existence (`access_read` case).

### 3.2 Outbound — WireResult renderer (the fix), router untouched
The drift lives at the render boundary, not in the router (which already supplies the fields). So the lever is a shared renderer; `operation_router` is **not** rebuilt (smaller blast radius, less test churn):

- `RoutedReadResult` / `RoutedPollResult` / `OperationResult` → `WireResult`.
- Each adapter = thin hull: it renders `Routed*` → `WireResult` (internal), then applies the **SurfaceProjection** to its existing external body shape (`status`-keyed read/write, `outcome`-keyed poll). SurfaceProjection + HTTP status map + MCP error-object framing are the hull-resident transport concerns; the projection may rename `outcome→status` but stays lossless on every profile-admitted field.
- **Home: `M2/flow`** (e.g. `wire_renderers.py`, sibling to `routed_results.py`) — AP-0/T5: a renderer in `EC/contracts` importing `M2.flow.routed_results` would create a bidirectional package edge; both adapters already import from `M2/flow`, so this home adds no edge and no cycle.
- `read_multi` builds each per-file entry via the same single-read renderer → A2 + the per-path losses dissolve.
- Poll is normalized, not treated as a FileOp: terminal states (`approved`/`expired`/`rejected`) stay `outcome`s; only real problems carry an `issue`.

### 3.3 Limit frame — BoundSource, visible overridable defaults
- **No adapter-local hardcoded limits.** All bounds from a named **BoundSource** — a **stdlib-only leaf `EC/file_service/bounds.py`** (AP-0/T4: separate from `file_ops`; source ≠ enforcement; no cycle). The contract names which bounds apply; the seam supplies the value.
- **Defaults allowed iff** visible, documented, test-covered, override-ready (config/env now; control-DB later). No control DB, no per-model logic, no DB migration here (σ-Pivot; BL-062 boundary).
- **Safety default (uniform high ceiling):** the BoundSource supplies a single, visible, config/env-overridable **high byte ceiling**; `file_ops` substitutes it wherever `max_bytes` is `0` (the old `0=unlimited`) → closes the OOM window. High enough to never truncate a legitimate read, low enough to prevent runaway. **No per-client `unlimited` marker** — a uniform ceiling needs no per-client branching (raise the ceiling via config if ever required); the systematic stays intact.
- **Boundary validation stays at the adapter** but **contract-sourced**: sanity bounds are sourced from `bounds.py` as import-time constants (no runtime-override consumer; AP-8a). Runtime/override-ready validators are reserved for where an operator genuinely sets a value (the governed ceiling, config/env).
- **Truncation/skips surface as `signals`** (§2), symmetric across adapters — the transparency the future context manager consumes.

### 3.4 Audit suppression — stable container, two modes
**IST correction:** `meta` is NOT pure audit — it carries the functional poll/pending contract (`request_id`, `request_kind`, `retry_after_seconds`, `poll_tool`, `expires_in_minutes`, `repeat_original_call`). Only the **audit** keys in `diagnostics` (the 6 S1 governance fields + `race_after_access_check`) are pure audit; `edit_details` also rides in `diagnostics` but is **functional** (per-edit dry-run feedback) and is excluded from the audit set. So suppression relocates the **audit `diagnostics` keys only**; functional diagnostics and `meta` always stay. Both field sets are SSoT'd in the `EC/contracts/governance_diagnostics.py` leaf (`S1_GOVERNANCE_WRAPPER_FIELDS` ⊆ `AUDIT_DIAGNOSTIC_KEYS`; AP-11).
`model_compact` (default) omits `diagnostics`; `debug` includes it (full). Two modes only — the `deviant` middle mode is **rejected** (concept-only, no code, no consumer; σ-Pivot). **Safe by IST:** the HTTP requester (worker) already strips the S1 governance-diagnostic fields (inverse of the S1 injection; field set sourced from the `governance_diagnostics.py` leaf since AP-11, `worker_loop.py:332-354`), so omitting them from the default body breaks no consumer; the real saving is the MCP surface, which has no strip layer. **MCP debug via server-ENV only** (`GEPETTO_MCP_DEBUG`, read once at init), never an inbound tool parameter. Threading: an `include_audit` flag on `project_status_body`/`project_poll_body` (default off); `to_wire(profile)` stays unused (it would wrongly omit functional `meta`).

### 3.5 Parity + manifest test — and Golden Path
- **Phase 1 (AP-1):** inventory parity (registered MCP tools == catalog set; registered HTTP routes == catalog endpoints; channel membership real; operator-surface list explicit) **+ operation-manifest test**: per op assemble all axes (channels, bindings, role/exposure, param contract, bound keys, profile, issue families) and assert completeness — guards against scatter-contract drift.
- **Phase 2 (from the renderer):** structural WireResult shape equality per profile.
- Joins the **permanent Golden Path** (master.md §3).

---

## 4. Decisions (Triangle + AP-0, resolved)

| Topic | Decision |
|---|---|
| Result surface | Neutral **WireResult** with `outcome`/`issue`/`signals`; adapters transport, not interpret. Lossless rendering first; no taxonomy inflation. |
| external shape | Requester-facing external bodies keep their existing per-surface idiom (`status`-keyed read/write, `outcome`-keyed poll). WireResult is **internal only**; the hull applies a deterministic, **lossless SurfaceProjection** (may rename `outcome→status`, must not drop reason/failure_class/data/meta/diagnostics/issue/signals per profile). A native `outcome`-keyed external shape is **rejected** for BL-069: cross-consumer migration (worker ingestion, `decode_tool_failure`, UI/Assessment) with no active consumer and no functional gain over loss-fixing (σ-Pivot). |
| issue vs signals | `error` → `issue` REQUIRED, `denied` → `issue` OPTIONAL (groundless denial legitimate), other outcomes → `issue` FORBIDDEN; truncation/skips/observations → `signals`. No `remediation`/`retryable` (no producer; follow-up). |
| reason_code | Not expanded blindly. `failure_class` → `issue.class`; `reason_code` (where it exists) → `issue.code`; mapped, never collapsed to `domain`. |
| role-class | **Exposure, not flow** (AP-0). No new field; catalog membership = requester; operator surface = named HTTP-only list. |
| renderer home | **`M2/flow`** (sibling to routed_results) — avoids the EC/contracts↔M2/flow cycle (AP-0). Router untouched. |
| BoundSource | **`EC/file_service/bounds.py`** stdlib-only leaf; catalog names, seam supplies value. |
| bounds scope | **Stay in BL-069** (same disease), sequenced **after** the renderer. |
| OOM | Option 2 — interim visible overridable safety default; MCP explicit `unlimited`-with-rationale. |
| suppression | Stable container; three modes; MCP debug via server-ENV only. |
| requester-poll | Contract-name (`pending_poll_own`); HTTP's two bindings are a documented transport detail; no new route. |
| scope-gate | **Not triggered** — governance/session surface is legitimate operator-only (AP-0/T1). |
| completeness | command gaps → BL-082; `failure_class` mapping gaps → follow-up (§6). |

---

## 5. Affected Components (preliminary)
NEW `M2/flow/wire_renderers.py` + WireResult/Issue/Signal DTOs; NEW `EC/file_service/bounds.py` (stdlib-only); `tool_catalog.py` (bound names + axis de-conflation + operator-surface list); `mcp_adapter.py` + `http_common.py` + `http_endpoints_fileops.py` (render via WireResult; `read_multi` per-path; Pydantic field constants → runtime validators; diagnostics/meta to operator/debug only); `file_ops`/router (bound backstop + signals emission); NEW parity + manifest test; header/comment cleanup (3 files); tests across `file_service/tests` + `contracts/tests` + `M2/flow/tests`. **Router behaviour untouched.**

---

## 6. Dependencies & Boundaries
**Hard:** BL-026 (`tool_catalog`), BL-070 (`/access_read`, `action_registry`, `http_common`), BL-075 (`reason_code`/`failure_class`). **Soft:** BL-080 (header `DependsOn`).
**Not in scope:** command-completeness gaps (**BL-082**); `failure_class` mapping completeness in `tool_failure_contract` (symmetric gap — **candidate follow-up**, register if pursued); `issue.remediation`/`retryable` (no producer; candidate follow-up); per-model limit DB / Assessment (downstream); store-crossing read-cap coordination (**BL-062-IV**); context-budget guard (**BL-077**); identity/trust/topology (**BL-062** I–III); `/execute` contract (**BL-064**); auto-registration / generators (deferred); **issue-code family taxonomy + external `issue.code`/`signals` surfacing** (AP-6, struck — the DTOs carry the shape, producers consumer-gated: issue-code + `decode_tool_failure` migration → **BL-083**, signals structuring → **BL-077**).

---

## 7. Risks & Fallback

| Risk | Mitigation |
|---|---|
| Test churn (shapes/audit fields). | Parity phase-split; shape tests migrate to WireResult profiles once, at the renderer. |
| Taxonomy explosion. | issue/signals split; small mapped families; no invented codes; no remediation/retryable. |
| Over-neutralization (transport concerns into the body). | §2 allowed-divergence list; body stops at semantics, hull owns status/error-object. |
| Frame-vs-policy creep (building the limit system). | σ-Pivot: BoundSource seam + visible defaults only. |
| Pydantic runtime-validator complexity (bounds AP). | Contained to the request-model validation layer; test-covered; flagged as that AP's cost driver. |
| Scatter-contract across axis homes. | Operation-manifest test (§3.5). |

**Fallback:** AP-1 (parity+manifest) + the WireResult DTOs + mapping already deliver drift-detection and lossless read/poll; the write/poll renderer and bounds can split to a follow-up — phase-1 holds the line.

---

## 8. Implementation Order (APs)

| AP | Content | Gate |
|---|---|---|
| AP-0 | IST sweep + scope-gate + axis/home resolutions. | **done** |
| AP-1 | Parity **phase 1** (inventory) + operation-manifest test → permanent Golden Path. | full suite |
| AP-2 | WireResult / Issue / Signal DTOs (M2/flow); pin the target shape. | full suite |
| AP-3 | Raw `Routed*`/`OperationResult` → WireResult mapping for read/poll — close the T5 wire-losses (no router behaviour change). | full suite |
| AP-4 | HTTP + MCP hull → `WireResult` → **SurfaceProjection**: fix the three losses — HTTP poll-error `reason`/`data`/`meta`/`diagnostics` drop, MCP read-error `reason→message` rename, MCP session-handoff dropping the original read `reason`/`diagnostics`. Behaviour-neutral otherwise: status codes **and** diagnostics presence unchanged. | full suite |
| AP-5 | `read_multi` per-path via the same single-read projection (A2). | full suite |
| AP-8a | Per-call sanity bounds → `bounds.py` (stdlib-only leaf); HTTP sources its constraints from it (import-time constants), MCP applies the same bounds symmetrically (A3). No governed-volume change. | full suite |
| AP-8b | OOM safety: `bounds.py` high byte ceiling; `file_ops` substitutes it for `max_bytes==0` (replaces `0=unlimited`), config/env-overridable, uniform — no per-client marker. (Truncation/skips-as-signals → consumer-gated follow-up at BL-077, not here.) | full suite |
| AP-7 | Audit suppression: default omits `diagnostics` only (`meta` stays — functional poll/pending contract); `debug` includes diagnostics via an `include_audit` flag on the SurfaceProjection; MCP debug via server-ENV (`GEPETTO_MCP_DEBUG`). Deviant mode dropped (no consumer). Worker already strips S1 diagnostics → relocation safe. | full suite |
| AP-11 | Audit-field SSoT: lift the audit-key set (the 6 governance fields + `race_after_access_check`) into one neutral leaf (tool_catalog pattern), referenced by the AP-7 projection gate and cross-guarded against the worker denylist — removes the AP-7-created duplication. `edit_details` is functional, stays in `diagnostics`, **excluded** from the audit set (documented; router untouched, no relocation). Absorbs the AP-7 follow-up candidates; no new BL. | full suite |
| AP-9 | Requester-poll contract-name (`pending_poll_own`); no new route (A1). | full suite |
| AP-10 | Header/comment drift cleanup (factual `DependsOn`/summary only — Comment Rule). | full suite |
| AP-6 | **Struck (consumer-gated, out of scope) — re-gate 2026-06-30.** Verified zero present producer: `signals=()` is hardcoded in the renderer (`Signal(` only in tests); `issue.code` is a placeholder duplicate of `class`, never surfaced externally. No loss-fix, no new info — the real wire-losses are closed by AP-3/4/5. issue-code-family taxonomy + external surfacing → **BL-083** (with the `decode_tool_failure` migration as its σ-consumer); signals production/structuring → **BL-077** (its context-manager consumer). | — |
| AP-last | Docs (master.md §6, fact sheets); live smoke — read/poll/session error cases, default vs debug suppression, bound enforcement, `pending_poll_own`; persist parity map; register follow-ups. | full suite + live smoke |

**Execution order = row order** (AP-IDs are content labels, no longer ascending after the Option-A resequence): AP-4 → AP-5 (losses, back-to-back) → AP-8a/AP-8b (sanity bounds + OOM ceiling) → AP-7 (suppression) → AP-11 (audit-field SSoT) → AP-9/AP-10 (low-risk cleanup) → AP-last. AP-6 struck (consumer-gated; see the AP-6 row + §6). Each AP fits 1–2 responses; full-suite green (master.md §3) is the commit gate for every AP. Code work delegated to Codex via per-AP work orders; Claude reviews scoped to implementation correctness.

---

## 9. Open Items / Handoff
- AP-0 resolved: role-class = exposure (no new field); renderer home = M2/flow; BoundSource = `EC/file_service/bounds.py`; scope-gate not triggered; reason_code reality → WireResult three-level model.
- Issue invariant (post-persist, AP-3): `error` → issue REQUIRED; `denied` → issue OPTIONAL; all other outcomes → issue FORBIDDEN. Code matches; §2/§4 reflect it.
- Follow-ups registered: **BL-082** (command completeness), **BL-083** (reject/denial reason completeness incl. `failure_class`-mapping gaps + AP-6 issue-code taxonomy & `decode_tool_failure` migration), **BL-077** (AP-6 signals structuring). Still candidate: `issue.remediation`/`retryable` (no producer).
