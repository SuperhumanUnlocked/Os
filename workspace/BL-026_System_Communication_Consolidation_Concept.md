# BL-026 — System Communication Consolidation

**Concept v0.3 — Triangle-amended (chat artifact, NOT persisted to repo until final approval)**
**Date:** 2026-06-25 · **Branch (planned):** `feature/bl-026` · **Lifecycle:** Step 4 (Triangle feedback integrated → re-review / approve)
**Scope:** worker channel heal (A) + MCP/chat inventory & single-source (B) + read-only degraded-error visibility (C). Deferred: editable prompt, observability (BL-001), adapter ergonomics audit (BL-069).

**v0.3 delta vs. v0.2:** integrates ChatGPT + Gemini review. Both voted **Go, with amendments**; the amendments are folded in below. Key changes: (1) contract vs. governed-prose ownership split, (2) a neutral `tool_catalog` leaf with two renderers instead of deriving descriptions from HTTP endpoints, (3) reordered APs (single-source foundation first), (4) YAML startup validation, (5) drift tests, (6) two-stage smoke gate, (7) AP-C1 folds the BL-064 degraded-error visibility in (read-only, reuses an existing UI surface).

---

## 1. Context & Scope

BL-026 is *measure + consolidate only*. The governing boundary, sharpened with the operator: **read-only making existing system communication visible = in BL-026; mutating prompts or measuring for Epoptis = out.** That is why AP-C1 (surface an error the system already produces but currently discards) belongs here, while the editable-prompt surface (deferred BL) and observability (BL-001) do not.

---

## 2. IST — worker channel (verified live against `master`, 2026-06-25)

| # | Finding | Evidence |
|---|---------|----------|
| 1 | **Path policy split across 4 sites, inconsistent.** | YAML carries BOTH "pass operator absolute exactly" AND "all paths relative"; the hardcoded `worker_loop.py` block says "relative … no absolute"; all 12 `tool_schema.py` descriptions say "Relative path". Live-smoke proved the endpoint **accepts absolute** → at least one description is factually false. |
| 2 | **Authorship fragmentation (≥4 places); only the YAML governed.** | governed YAML · hardcoded workspace block · `tool_schema.py` descriptions · `_REJECT_MESSAGES`/envelope strings. The root of finding 1. |
| 3 | **Tool-result protocol projected but undocumented.** | `_llm_tool_content` projects `status`/`outcome`/`failure_class`/`terminal_scope`/`retryable`/`remediation` every turn; the prompt explains none. Vocabulary is the typed BL-075 contract (live). |
| 4 | **Read affordance — verified mechanism.** | `execute_tool_call` puts the whole S1 JSON into `data` and char-truncates to `max_result_chars`. S1 orders the read JSON `content` first, then `lines_returned`/`total_lines`/`truncated` → on a large file the truncation discards the line metadata exactly when it matters. |
| 5 | **LOC watchpoint.** | `worker_loop.py` = 1183 lines (>1000 threshold). |

## 2B. IST — MCP & chat channels (verified 2026-06-25)

- **MCP** (`mcp_adapter.py`): 12 tools registered with one-line docstrings + annotations; **no server-level instruction**. The same 12 S1 tools are described a **second time** here, with **different wording** than `tool_schema.py` → cross-channel divergence. The poll protocol *is* documented inline (`access_poll`) — a good template for the legend. Result/error texts relayed from S1 (shared surface).
- **Chat** (S2 Router): authors / injects **no** system prompt; `ollama.py` only extracts an optional pre-existing system message, `heavy.py` only preserves it under budgeting. The chat system-prompt surface, if any, lives in the UI → out of BL-026's worker/MCP scope.

## 2C. IST — UI degraded-error visibility (verified 2026-06-25, for AP-C1)

- A system-message surface already exists: `chat-view-renderer.js` `#chat-system-messages` (ephemeral, max 5, FIFO) + `showSystemMessage`. `chat-view.js` `handleStatusChange` already emits lifecycle messages there, including `❌ Error: {last_error}` and `✅ Spark runtime READY`.
- The BL-064 gap is a **different stream**: `/resolve-preview` returns `errors[{code, message}]`, but `heavy-client.js` discards the typed `errors[]` (hardcoded `warnings: []`) before any renderer sees it; `runtime-launch-renderer.js` shows only a boolean badge. The concrete cause never reaches a `last_error`-like field the existing surface could pick up — it is dropped one layer too early.

---

## 3. The disease and the cure (one sentence)

Authorship fragmentation (finding 2) is the single root: it produces the path contradiction (1), is why the protocol has no governed home (3); the read affordance (4) and the discarded degraded-error (2C) are adjacent projection/transport drops on the same theme — system communication that is authored or thrown away in the wrong place. One semantic source per surface + documented protocol + projections that survive truncation cure all of it.

---

## 4. Design

### 4.1 Ownership — contract vs. governed prose (core amendment)

"One governed source" must NOT mean the YAML becomes a contract dumping ground. Split by surface:

| Surface | Owner | Content |
|---------|-------|---------|
| `worker_instructions.yaml` | **MK** | model-directed prose only: normative rules, path policy *in words*, tool strategy, human-readable remediation, the protocol *legend* |
| `EC/.../contracts/tool_failure_contract.py` (exists, BL-075/076) | **EC Contract** | field names, enums, `failure_class`, `terminal_scope`, retry semantics, envelope shape |
| `EC/file_service/contracts/tool_catalog.py` (**new leaf**) | **EC Contract** | tool semantics, parameter descriptions, path-policy phrasing, read/write/destructive hints, worker rendering, MCP rendering |

This keeps MK = policy/prose, EC = contract — aligned with the Target Architecture (MK defines, M² enforces, EC executes). The YAML never owns machine-relevant protocol *shape*; it only explains it in prose.

### 4.2 Neutral `tool_catalog` leaf — one semantics, two renderers

- New stdlib-only leaf `EC/file_service/contracts/tool_catalog.py` (same pattern BL-076 used for `tool_failure_contract.py`). **Not** derived from `http_endpoints_fileops.py` — an HTTP endpoint is transport/adapter surface, not the semantic source; deriving model-facing text from it makes an adapter the semantic parent. Rejected.
- One neutral semantics per tool (id, operation, params, path-policy phrasing, hints), **two channel renderers**:
  - **Worker renderer** → `tool_schema.py` descriptions (more verbose; small local models need scaffolding).
  - **MCP renderer** → `mcp_adapter.py` docstrings (≤2 sentences, ASCII, no Args/Returns blocks; parameter detail via annotations/fields).
- One source, channel-specific projections — *not* one shared text for both channels.

### 4.3 Path policy (precise model rule)

**Canonical (Triangle-confirmed):** workspace-relative, with operator-absolute passthrough; S1 stays tolerant (behavior-preserving). The model rule, narrowed against self-synthesis:

> Use workspace-relative paths for all paths discovered through tools or created by you. If the operator explicitly provides an absolute path in the task, pass that exact path unchanged. Do not synthesize absolute paths from the workspace root. S1 validates that every path remains inside the workspace.

Authored once (catalog path-policy phrasing + YAML prose), propagated to all sites.

### 4.4 Protocol legend (prose)

Compact legend in the governed prompt explaining the fields the model already receives and how to act (esp. `retryable`/`terminal_scope` → retry vs. stop). Inherits the BL-075 vocabulary; **explains** the contract, does not redefine it. Use the MCP `access_poll` docstring as a style template.

### 4.5 Reject / envelope wording

Move the **wording** out of literals into the governed bundle; the **shape** (envelope fields, failure classes) stays in contract code. Taxonomy = BL-075; wording = BL-026.

### 4.6 Read affordance (structured + hint)

- Lift `lines_returned` / `total_lines` / `truncated` (+ a `next_start_line` or equivalent) into **dedicated envelope fields**, placed so char-truncation cannot discard them; project them in `_llm_tool_content`.
- Generate the natural-language continuation hint **from** those fields ("read lines 1–80 of 410 — use access_read_range to continue"). The hint is a render of the structured truth, **not a second source of truth**.

### 4.7 UI degraded-error visibility (AP-C1, read-only)

- Stop discarding `errors[].message` in `heavy-client.js`; route the concrete cause into the **existing** `#chat-system-messages` surface (via `showSystemMessage`, or by feeding the status object's error field that `handleStatusChange` already renders). No new component.
- **Open bridge (decided in AP-C1):** does `/resolve-preview` feed the status pipeline `chat-view` already observes, or is it a separate RuntimeLaunch request → direct `showSystemMessage` call? Statically certain: drop-site known, target surface exists and already renders errors.

### 4.8 YAML startup validation

When the bundle gains sub-keys (`path_policy`, `tool_protocol`, `read_affordance`, `messages`), M2's startup load validates: required keys present, fallbacks defined, no empty critical strings, optional `schema`/`version` field. Missing/empty → **fail-fast or defined fallback**, never silent degradation (otherwise hardcode-fragility just becomes config-fragility).

---

## 5. Resolved decisions (Triangle, 2026-06-25 — ChatGPT + Gemini converged)

| Q | Decision |
|---|----------|
| Q1 Path policy | **Relative-canonical + operator-absolute-passthrough, S1 tolerant.** No backend reject in this BL. |
| Q2 Governed source shape | **New governed sub-keys** in the YAML, clearly separated from persona/normative block; **prose only**, never contract shape. |
| Q3 Read affordance | **Both** structured fields + a hint generated from them; hint is not a second truth. |
| Q4 `worker_loop.py` | **String/projection extraction only** (it is the cure, not refactor); re-measure at close; if still >1000, a separate refactor WP — no exception to the master.md rule. |
| Q5 Tool-description single-source | **Yes, in this BL**, via the neutral `tool_catalog` leaf (not HTTP-endpoint-derived). Deeper ergonomics/symmetry audit stays BL-069. |

The one divergence (Q5 location: HTTP-endpoint source vs. neutral leaf) resolved in favour of the neutral leaf.

---

## 6. Affected Files (preliminary)

| File | Change |
|------|--------|
| **NEW** `Gepetto/EC/file_service/contracts/tool_catalog.py` | Neutral tool semantics + worker renderer + MCP renderer. |
| `Gepetto/MK/policies/worker_instructions.yaml` | New governed sub-keys (prose only); absorbs workspace block + reject/remediation wording; separated from persona block. **MK approval (Mirko).** |
| `Gepetto/EC/workerbee/tool_schema.py` | Worker descriptions = catalog worker renderer (no independent wording). |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | MCP docstrings = catalog MCP renderer (≤2 sentences, ASCII). |
| `Gepetto/EC/workerbee/worker_loop.py` | Workspace block + reject wording from bundle; read metadata lifted into envelope + projected; reads catalog. |
| `Gepetto/EC/workerbee/result_envelope.py` | Success envelope carries read line-metadata fields (truncation-safe placement); shape stays contract. |
| M2 startup bundle load (lifespan / `execution_router` bootstrap) | YAML schema validation, fail-fast. |
| `Gepetto/EC/ui/js/clients/heavy-client.js` + `chat-view*` | (AP-C1) stop discarding `errors[].message`; route to existing `#chat-system-messages`. |
| `Gepetto/EC/workerbee/tests/*` | Drift tests + behavior tests (section 9). |

---

## 7. Dependencies

- **BL-075** typed taxonomy — live; the protocol vocabulary is stable.
- **BL-069** — single-sourcing the descriptions here overlaps BL-069's symmetry concern; this BL does the *structure*, BL-069 keeps the *ergonomics/symmetry audit* (missing commands, token efficiency).
- **Downstream:** BL-001 Slice 1 (observability) consumes the named single-source surfaces; BL-077 (token guard) gated on BL-026 closure; BL-078 (multi-prompt resolution) builds on the consolidated source.

---

## 8. Risks & Fallback

- **YAML as contract dumping ground** → mitigated by the 4.1 ownership split (prose-only in YAML).
- **Adapter as semantic parent** → mitigated by the neutral `tool_catalog` leaf (4.2).
- **Over-compression** breaks small models → validate against live smoke, not byte count; worker renderer stays verbose.
- **Path self-synthesis** → the narrowed rule (4.3) forbids building absolute paths from the root.
- **Silent config degradation** → startup validation (4.8) fails fast.
- **Governed-surface change** → YAML edits need Mirko's MK approval.
- **LOC** → re-measure at close; separate refactor WP if still >1000.
- **Fallback:** YAML is the load-once governed source; `tool_catalog` is an additive leaf; reverts are contained diffs; full `venv`/branch isolation per AP.

---

## 9. Implementation Order (APs on `feature/bl-026`)

| AP | Step |
|----|------|
| AP-A0 | Open branch. |
| AP-A1 | Create neutral `tool_catalog` leaf (structure + both renderers), **no semantic change yet** — the single-source foundation laid before it is consumed. |
| AP-A2 | Path policy → YAML prose + catalog phrasing; reconcile worker block + tool descriptions to the one rule. |
| AP-A3 | Protocol legend → YAML, from the BL-075 contract. |
| AP-A4 | Reject/envelope **wording** → governed bundle; **shape** stays contract code. |
| AP-A5 | Read affordance: structured envelope metadata + generated continuation hint. |
| AP-B1 | MCP docstrings render from the same catalog. |
| AP-C1 | UI: stop discarding `errors[].message`; route into the existing `#chat-system-messages` surface (read-only). |
| AP-A6 | LOC re-measure + refactor-follow decision; final consolidated checks. |
| AP-* | Two-stage live smoke (section 9) + `--no-ff` branch close. |

Reordering vs. v0.2: the catalog foundation (AP-A1) now precedes the path-wording and MCP work, so descriptions are touched once, not twice.

---

## 10. Testing & Gates

**Drift tests (make drift impossible, not just check behavior):**

| Test | Purpose |
|------|---------|
| catalog generates worker schema AND MCP docstrings | no divergent tool semantics |
| path-policy string only at the defined source | no new hardcoded relative/absolute contradiction |
| `_llm_tool_content` carries line metadata separable from / ahead of the body | truncation can't eat continuation info |
| YAML bundle missing a key → startup fail-fast or defined fallback | no silent degradation |
| MCP docstrings stay ≤2 sentences / ASCII / no Args-Returns | MCP rules stay clean |

**Per AP:** full suite (Golden Path §3) green.

**Two-stage merge smoke** ("Tests grün ≠ Live grün"):
1. **Deterministic:** the tool projection contains `lines_returned`, `total_lines`, `truncated`, `next_start_line` (or equivalent) — proves the contract.
2. **Emergent:** the model is asked to report exactly which range it read and how it would continue — proves the model can act on it. (Separates "contract broken" from "model having an off day".)
Plus the path case (relative + operator-absolute) and the AP-C1 degraded-resolve-preview showing the real message (UI is pytest-blind → live smoke is its only proof).

---

## 11. Deferred / out of scope

- **S1 strict-relative with clean reject** — parked note (both partners flagged the long-term grey zone of "tolerated absolute"). No BL now; raise only on concrete need.
- **Editable / UI-mutable prompts** — deferred BL (dangerous; own design).
- **Observability** — BL-001 Slice 1.
- **Adapter ergonomics/symmetry audit** — BL-069.
- **Multi-prompt resolution/delivery** — BL-078.

---

## 12. Handoff / open

- All five review questions are resolved (section 5). No blocking decision remains; AP-C1's open bridge is an in-AP detail, not a gate.
- Triangle-Pflicht satisfied: this v0.3 is the amended AP4 artifact. Recommend a short re-confirmation pass (the amendments are substantial) before persisting to repo + updating the BL-026 card (which then gains AP-C1 and the ownership split).