# BL-105 — Reload/Rehydrate Render Fidelity

**Version:** v1.0 (short-form: S-size, Triangle-Pflicht NO, design closed on backlog card; operator sign-off replaces Triangle) | **Branch:** none — direct-to-master (operator ruling 2026-07-09: below branch-rule complexity threshold; full suite remains the commit gate, operator smoke before push)

## 1. Premises
AI-for-AI, cold-start contract. Short form justified: single-AP cosmetic FEAT, no new persistence surface, no contract/ownership change, no governance touchpoint. 4b/4c: not triggered (no new persistent attribute — localStorage `kind` is display cache like `correlation_id`; DTO change additive).

## 2. Context
BL-103 Known Degradation (§4.3, pre-existing): reloaded/rehydrated turns render content-only — worker turns lose green styling (→ blue chat box), and the rehydrated indicator's elapsed restarts at 0. Two small cuts fix the visible half. Justification Gate Q4: demonstrated (operator smoke 2026-07-09), cosmetic severity — deliberate quick win.

## 3. IST (frozen 2026-07-09)
- Worker color = CSS class `worker-result` on the bubble div (`chat-view-worker.js` `appendWorkerResultBubble`: `div.className = 'message assistant worker-result'`).
- History render drops everything but role/content: `renderMessages()` → `appendMessageBubble(msg.role, msg.content)`; className built as `message ${role}` (`chat-view-renderer.js:192-229`) → always plain blue.
- `loadState()` re-sanitizes to `{role, content, correlation_id}` (`chat-panel.js:212ff`); `addMessage(role, content, correlationId)` is the single persist point.
- Rehydrate pending branch calls `showWorkerLoading()` (`chat-view.js` `_rehydrateTick`); `showWorkerLoading()` hardcodes `startTime = Date.now()` (`chat-view-worker.js:161ff`).
- Store row carries `created_at` (UTC ISO-8601); `ExecuteResultStatusDTO` = `{status, result}`; GET handler reads the row for every status.

## 4. Design
**(a) kind → reload-stable color.** `addMessage` gains optional `kind`; `saveState`/`loadState` sanitize keeps it (backward-compatible: absent = plain). Producers: `handleWorkerResult` passes `'worker'`; rehydrate persist passes `result.kind`. `renderMessages` passes `msg.kind`; `appendMessageBubble` appends ` worker-result` to className when `kind === 'worker'`. Scope: color class ONLY — no header/telemetry reconstruction (stays BL-105 NOT-in-scope).
**(b) created_at → real elapsed.** DTO: `created_at: str | None` as **TOP-LEVEL** field (needed in `pending`, where `result` is null); GET handler fills it from the row for pending AND completed. UI: `showWorkerLoading(startedAtMs?)` — optional param, default `Date.now()` (live path unchanged); rehydrate pending branch parses the ISO-UTC `created_at` → ms and passes it. Timer displays true runtime.

## 5. Decisions
D1: color-class only, no bubble reconstruction (telemetry persistence stays out — BL-103 §4.3 rationale). D2: `created_at` top-level in DTO, not inside `result`. D3: `kind` optional/backward-compatible like `correlation_id`; no localStorage migration.

## 6. Affected files
`chat-panel.js` (addMessage/sanitize, ~6 LOC) · `chat-view-worker.js` (kind producer + showWorkerLoading param, ~6) · `chat-view-renderer.js` (class routing, ~4) · `chat-view.js` (rehydrate: kind persist + startedAt pass, ~6) · `M2/dtos/ui/execute.py` (+field, ~3) · `M2/service.py` (GET fills created_at, ~4) · tests (~2 asserts extend AP-3 GET tests).

## 7. Work packages
AP-1 both cuts + tests (one commit, direct to master) · AP-2 operator smoke → docs (master.md §6, BacklogMaster close BL-105) — no merge/tag ceremony.

## 8. Testing
Pytest: GET returns top-level `created_at` for pending and completed (extend `test_bl103_ap3_capture_hooks.py`). Operator smoke: (i) worker answer → reload → bubble stays worker-colored; (ii) reload mid-run → indicator shows true elapsed (not 0); (iii) old history entries (no kind) render unchanged. `node --check` on touched JS. Baseline 2812 + new.

## 9. Deferred
Full telemetry persistence on reloaded turns (own design decision, erodes BL-103 §4.3 if done naively). Rich worker bubble (header/details) on reloaded turns.

## 10. Handoff
Decided D1–D3; IST §3 frozen. Signed off 2026-07-09 incl. no-branch ruling. Baseline 2812.

**STATUS: CLOSED 2026-07-09 (direct-to-master).** Smoke: (i) worker color survives reload — PASS; (ii) true elapsed on rehydrated indicator — PASS (after M2 restart; server-half needs the new process — recurring lesson, now a standing WO report-back rule: "service restart before smoke" reminder whenever server code changes); (iii) backward compat — code-guarded (absent `kind` → no class; sanitize tolerates missing fields), not separately operator-run. Follow-on findings from the post-close analysis (BL-105-F): F-B (hardcoded boot panel) + F-C (no button press affordance, pre-existing since BL-073) — fixed same day direct-to-master by operator ruling (~35 LOC, no cards).
