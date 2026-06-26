# BL-026 — System Communication Consolidation

**Concept v0.4 — Triangle-amended (persisted; in execution on `feature/bl-026`)**
**Date:** 2026-06-25 · **Branch:** `feature/bl-026` · **Lifecycle:** Step 6 (Execute). AP-A1..A3 done; v0.4 amends AP-A4.
**Scope:** worker channel heal (A) + MCP/chat inventory & single-source (B) + read-only degraded-error visibility (C). Deferred: editable prompt, observability (BL-001), adapter ergonomics audit (BL-069).

**v0.3 delta vs. v0.2:** integrates ChatGPT + Gemini review. Both voted **Go, with amendments**; the amendments are folded in below. Key changes: (1) contract vs. governed-prose ownership split, (2) a neutral `tool_catalog` leaf with two renderers instead of deriving descriptions from HTTP endpoints, (3) reordered APs (single-source foundation first), (4) YAML startup validation, (5) drift tests, (6) two-stage smoke gate, (7) AP-C1 folds the BL-064 degraded-error visibility in (read-only, reuses an existing UI surface).

**v0.4 delta vs. v0.3 (AP-A4 IST + re-Triangle):** the AP-A4 mini-IST found that model-facing failure prose is **two** hardcoded literal maps (`_REJECT_MESSAGES` in `worker_loop.py`, `_REMEDIATION` in `tool_decode.py`), contradicting each other on `client_root_unverifiable` ("submit a new request" vs. "stop and report"). The contract already classifies that class reject/`terminal_scope=task`, so the contradiction is objectively resolvable — one string had drifted from the semantics. Re-Triangle (ChatGPT + Gemini, both **Go**): remediation is not free prose but the **canonical model-facing projection** of a `FailureClass`, so it moves to **EC contract**, not MK (revises §4.1). AP-A4 becomes: add `canonical_remediation(failure_class)` to `tool_failure_contract.py`, render both paths from it, delete both literals, correct `client_root_unverifiable`. `message` stays path-contextual; `remediation` is one canonical string per class. **No operator override** (YAGNI; would re-open the drift door). Pinned non-change: pending stays an approval-state, never a `FailureClass`.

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

"One governed source" must NOT mean the YAML becomes a contract dumping ground. The split axis is **not** prose-vs-machine but **model-directed instruction (MK) vs. structural failure semantics projected as prose (EC contract) vs. operator-governed budgets/retry policy (MK policy)**. By surface:

| Surface | Owner | Content |
|---------|-------|---------|
| `worker_instructions.yaml` | **MK** | model-directed prose only: normative rules, path policy *in words*, tool strategy, the protocol *legend* |
| `Gepetto/EC/contracts/tool_failure_contract.py` (exists, BL-075/076) | **EC Contract** | field names, enums, `failure_class`, `terminal_scope`, retry semantics, envelope shape, **and the canonical model-facing remediation projection (v0.4)** |
| `tool_catalog.py` (**new leaf**, AP-A1) | **EC Contract** | tool semantics, parameter descriptions, path-policy phrasing, read/write/destructive hints, worker rendering, MCP rendering |
| `worker_policy.yaml` | **MK policy** | governable behavior frame: strike budgets, retry policy. **Not** remediation text. |

This keeps MK = model-instruction/policy, EC = failure semantics (incl. their canonical prose twin) — aligned with the Target Architecture (MK defines, M² enforces, EC executes). **v0.4 correction:** per-`FailureClass` remediation is *not* MK prose — its retry/stop content must equal the contract's `terminal_scope`/retry projection, so it lives with that projection. Putting it in YAML would re-decouple the prose from the semantics it must mirror (the exact origin of the `client_root_unverifiable` contradiction). The YAML never owns machine-relevant protocol *shape* or failure semantics; it explains the contract in prose and carries model-directed instruction.

### 4.2 Neutral `tool_catalog` leaf — one semantics, two renderers

- New stdlib-only leaf `EC/contracts/tool_catalog.py` (same pattern BL-076 used for `tool_failure_contract.py`). **Not** derived from `http_endpoints_fileops.py` — an HTTP endpoint is transport/adapter surface, not the semantic source; deriving model-facing text from it makes an adapter the semantic parent. Rejected.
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

### 4.5 Failure remediation — canonical contract projection (v0.4, replaces "reject/envelope wording → YAML")

The two literal prose maps (`_REJECT_MESSAGES` in `worker_loop.py`, `_REMEDIATION` in `tool_decode.py`) collapse into **one** `canonical_remediation(failure_class)` projection in `tool_failure_contract.py`, beside `canonical_outcome`/`canonical_terminal_scope`. It is the **third projection** of a `FailureClass`: short, ASCII, stable, action-guiding — *not* a prompt-text store (no tone, no explanation blocks). The leaf docstring's current `_REMEDIATION` exclusion is corrected (an artifact of the old fragmented split).

- **`remediation` = one canonical string per class.** Both render paths (reject-poll in `result_envelope`/`worker_loop`, wire-decode in `tool_decode`) source it by `failure_class`. Identical class ⇒ identical mandated next action, regardless of which path reported it.
- **`message` stays path-contextual.** The renderers still build a short event description per path (e.g. "write approval rejected", the 422 field detail) — it names *what happened*, never *what to do*. The `make_rejected_envelope` `remediation = message` alias is removed; rejected envelopes draw `remediation` from the canonical projection. The `INVALID_TOOL_ARGS` 422-detail (today fed into `remediation` by `_remediation_from_422_detail`) migrates to `message`; `remediation` becomes the canonical INVALID_TOOL_ARGS guidance. The model still sees the failing-field detail — in the correct field. (This removes the apparent last exception to one-remediation-per-class: 422 is the textbook *contextual message, canonical remediation* case.)
- **No operator override** in this BL (YAGNI; both partners). A governed remediation override would re-decouple prose from semantics. If ever built, only under hard rules (override may not change `outcome`, may not weaken `terminal_scope`, carries no retry language at `terminal_scope=task`, validates against the closed `FailureClass`, is drift-tested) — a separate BL.
- **Semantic correction:** `client_root_unverifiable` is reject/`terminal_scope=task`; the single retained string is terminal: *"Stop and report. The client workspace root cannot be verified; retrying or changing the path will not fix this task."* The contradictory "submit a new request" variant is deleted.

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
| Q6 Remediation ownership (v0.4) | **EC contract**, not MK. Per-`FailureClass` remediation is the canonical model-facing projection of structural failure semantics; it lives with `outcome`/`terminal_scope`. (Revises §4.1.) |
| Q7 `message` vs. `remediation` (v0.4) | **`remediation` canonical per class; `message` path-contextual.** One mandated action per class; the event description may name the path. No operator override in this BL. |

The one divergence (Q5 location: HTTP-endpoint source vs. neutral leaf) resolved in favour of the neutral leaf. v0.4 (Q6/Q7): re-Triangle on the AP-A4 IST — both partners **Go**, converged on contract-owned canonical remediation + path-contextual message, no override.

---

## 6. Affected Files (preliminary)

| File | Change |
|------|--------|
| **NEW** `Gepetto/EC/contracts/tool_catalog.py` | Neutral tool semantics + worker renderer + MCP renderer. |
| `Gepetto/MK/policies/worker_instructions.yaml` | New governed sub-keys (prose only): path policy, protocol legend (AP-A3, done). **No** remediation text (v0.4). Separated from persona block. **MK approval (Mirko).** |
| `Gepetto/EC/contracts/tool_failure_contract.py` | **(v0.4)** + `canonical_remediation(failure_class)` projection beside `canonical_outcome`/`canonical_terminal_scope`; docstring `_REMEDIATION`-exclusion corrected. |
| `Gepetto/EC/workerbee/tool_decode.py` | **(v0.4)** renders `remediation` from the canonical projection; `_REMEDIATION` literal deleted; 422 detail → `message`. |
| `Gepetto/EC/workerbee/tool_schema.py` | Worker descriptions = catalog worker renderer (no independent wording). |
| `Gepetto/EC/file_service/adapters/mcp_adapter.py` | MCP docstrings = catalog MCP renderer (≤2 sentences, ASCII). |
| `Gepetto/EC/workerbee/worker_loop.py` | **(v0.4)** `_REJECT_MESSAGES` literal deleted; reject path renders canonical remediation. (AP-A5) read metadata lifted into envelope + projected; reads catalog. LOC decreases. |
| `Gepetto/EC/workerbee/result_envelope.py` | **(v0.4)** `make_rejected_envelope` no longer aliases `remediation = message`; draws canonical remediation. (AP-A5) success envelope carries read line-metadata fields (truncation-safe). Shape stays contract. |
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
| AP-A4 | **(v0.4)** Failure remediation → canonical contract projection `canonical_remediation(failure_class)`; both render paths source it; both literal maps deleted; `message` stays path-contextual (incl. 422-detail migration); `client_root_unverifiable` corrected to terminal. EC contract, not governed prose — **no MK wording approval needed**; Triangle done. |
| AP-A5 | Read affordance: structured envelope metadata + generated continuation hint. |
| AP-B1 | MCP docstrings render from the same catalog. |
| AP-C1 | UI: stop discarding `errors[].message` on the degraded (HTTP-200, `status != ok`) resolve-preview; surface the real cause via the launch panel's existing `showFeedback` (read-only). **IST correction (built):** the client already passes the full DTO through on 200 -- the discard was in the panel resolve-consumer, not `heavy-client.js`; `showFeedback` is where the panel already reports `agent_down`, so the message lands there, not in `#chat-system-messages`. |
| AP-A6 | **Resolved (2026-06-26).** LOC re-measure: catalog 333 / mcp_adapter 870 (under threshold; consolidation thinned the adapter), worker_loop.py 1243 (over threshold) → **split parked to BL-077** (σ-Pivot; size ≠ BL-026's tool-comms disease; BL-077 reworks the file with F1/F2). Read-cap coordination → **parked to BL-062 Sub-Goal IV** (S1 `max_bytes` default 0=unlimited → 12K char-cap is the sole ceiling; promote-trigger = close-smoke stage-2 shows the model mishandling a truncated read). No code; final consolidated checks fold into Close. |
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
| **(v0.4)** every `FailureClass` has a `canonical_remediation`; both reject + error render paths source it | one mandated action per class; no second prose home |
| **(v0.4)** remediation language vs. scope: `terminal_scope=task` carries no retry/new-request wording; rejected carries no path-fix wording (except `invalid_path`) | catch retry/stop drift — *heuristic (keyword denylist), advisory not proving* |

The two **structural** v0.4 checks (existence + both paths source one projection) are hard guarantees. The **language** check is a keyword heuristic — it catches the found bug-class but does not prove correctness; marked as such so no one over-trusts it.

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
- **Operator override of remediation text (v0.4)** — YAGNI now; if ever built, only under the hard rules in §4.5 (no `outcome`/`terminal_scope` change, no retry language at `terminal_scope=task`, closed-taxonomy + drift-tested). Own BL.
- **Line-coherent read bounding / read-cap coordination (A5 IST)** — the worker char-cut stacks on S1 line-truncation (AP-A5 D3b); coordinating the two caps (or bounding reads by whole lines) dissolves the stack but is resource-budgeting, not communication. AP-A6 measures + decides; the fix, if warranted, is its own WP outside BL-026.

---

## 12. Handoff / open

- All seven review questions are resolved (section 5). No blocking decision remains; AP-C1's open bridge is an in-AP detail, not a gate.
- Triangle-Pflicht satisfied: v0.4 integrates the second Triangle pass (AP-A4 remediation ownership; ChatGPT + Gemini both **Go**). AP-A1..A3 implemented + committed; v0.4 amends the open AP-A4 and downstream.