# BL-073 Concept v3 — Shared RuntimeStatusStore + Backend-Derived UI State Rehydration

**Status:** v3, Triangle-approved (Gemini: approved; ChatGPT: approved pending precisions — all incorporated, marked ⟨T⟩; v3 delta per §8)
**Type:** BUG (reclassified from REF per Triangle — live reproducible control loss; the refactor is the therapy) | **Module:** EC/UI | **Scope:** CROSS | **Size:** M
**IST basis:** `workspace/BL-073_IST.md` (2026-07-09) — line refs from that audit.

---

## §1 Disease

Two manifestations of one root cause — **UI control state is built from localStorage + panel-activation side effects instead of backend truth**:

1. **Profile-cache coupling (2026-06-08, tactically patched):** `ChatView._getActiveProfileDto()` reaches into `window.serviceHub.getPanel('runtime-launch').profiles`, a cache filled only by `RuntimeLaunchPanel.activate()`. Patched in feature/bl-071 (`ensureProfilesLoaded()`, removed `|| active_profile_id` fallback) — chat-send works, the coupling remains.
2. **Live bug (2026-07-09, operator):** hard reload while a local LLM runs on the Spark → RuntimeLaunch buttons reset to defaults; the running instance cannot be stopped from the UI. Backend keeps running; UI lost control.

**IST verdict (one line):** the backend never loses anything — `GET /api/heavy/status` reports `state + active_runtime + active_profile_id` with no input, `GET /api/clients/{slot}/status` is registry-backed (survives even a router restart), and `POST /api/heavy/stop` takes **no instance ID** (idempotent singleton stop). The break is 100% front-end.

## §2 Mechanical failure chain (IST §3, condensed)

1. `main.js:52` defaults every load to the chat panel → RuntimeLaunch `activate()` never runs → no profiles, no polling, `runtimeStates={}`. The UI simply isn't looking.
2. When the operator opens the panel, `renderClientAccordion` (renderer:76-80) renders **exactly one** Start/Stop pair — for the localStorage-restored `selectedRuntime[slot]`, seeded `OFF`.
3. `pollStatus` (panel.js:662) can enable only a Stop button that exists in the DOM; it never reconciles the selection to the backend-reported `active_runtime` and never re-renders. If localStorage selection ≠ running runtime → no enabled Stop control exists anywhere (**primary break, IST F4**).
4. If `active_profile_id` cannot be resolved against a cold/failed `profiles` cache, panel.js:756-768 **silently forces all heavy runtimes to OFF** — a running instance renders as stopped (**IST F5**).

Key IST facts the design leans on: `runtimeStates` is 100% poll-derived, never persisted, never seeded at render (IST §1A); RuntimeLaunch and ChatView each poll `GET /api/heavy/status` at 2s via two different client wrappers (IST F6); Ollama daemon state is an Agent2 proxy outside `runtime_instances` (IST F8); the bl-071 fixes never touch the Stop path (IST F7).

## §3 Decisions

**D1 — Store form & location: `RuntimeStatusStore` service at the ServiceHub.**
⟨T⟩ Ownership wording per ChatGPT, adopted verbatim in spirit: **the store owns the UI runtime-status snapshot, its refresh lifecycle, and subscriber notification — backend/registry remain authoritative for runtime truth.** The store is a projection with a lifecycle, not a second truth. It holds: `profiles: RuntimeProfileDTO[]`, the per-slot/per-runtime status snapshot, `activeRuntime/activeProfileId` (Heavy), `ollama: {active, models}`. Panels become pure consumers (subscribe → render); no panel reads another panel's instance. This deliberately revises the service-hub.js:22 invariant "NO state store beyond panels" → replaced by "exactly ONE snapshot store, at the hub, backend-fed."
*Alternative considered:* keep state in RuntimeLaunchPanel and export a read API — rejected: preserves activation-coupling, ChatView still depends on a foreign panel's lifecycle.

**D2 — Poll ownership: the store owns the single poll loop, started at app bootstrap, non-blocking.**
`main.js` creates the store and starts hydrate + polling **without blocking UI render** ⟨T⟩: register store → render default panel immediately → `hydrate()` with timeout/soft-failure → `startPolling(2000)` in `finally`. Until hydrate resolves, consumers render `LOADING`; on hydrate failure, `UNKNOWN_STATUS_STALE` (D4) — the workbench never blanks because a status endpoint coughs. Both panels drop their own `pollStatus` timers and subscribe. Store standardizes on the typed `RuntimeClient.getHeavyStatus()` (kills the F6 dual-wrapper duplication). Total request volume drops (two 2s loops → one).
⟨T⟩ Two implementation invariants (WO gotchas, per ChatGPT): **(a) subscription discipline** — `activate()`/`deactivate()` must pair subscribe/unsubscribe, or tab-switching breeds renderers; **(b) poll race guard** — `pokePoll()` after Start/Stop can collide with the 2s loop; a monotone `pollGeneration` drops out-of-order responses so a stale snapshot never overwrites a newer one.

**D3 (v3) — Store-driven selector lock + reconcile as safety net.** ⟨T⟩⟨v3⟩
**New IST fact (operator, 2026-07-09, not captured by the audit):** the runtime selector is locked while its runtime runs — so in normal operation the persisted preference *cannot* diverge from the running runtime; the last-selected runtime is by construction the running one. The divergence the v2 design guarded against arises only in the windows where the lock fails: it is derived from panel-memory `runtimeStates`, which is exactly what a reload erases (UI believes OFF → selector falsely unlocked while the backend runs) and what F5's force-OFF corrupts mid-session. The lock has the same construction flaw as the Stop button.

Consequences:
- **The selector lock becomes store-driven:** derived from the backend snapshot, never from panel memory. After reload + hydrate, the card shows the running runtime, Stop enabled, **selector re-locked** — the state is as if the reload never happened. (AP-1 WO verify item: establish the exact current lock condition in code — which states lock — so the store-driven lock reproduces it congruently.)
- **State split retained, simplified:** `preferredRuntime[slot]` (localStorage, written only by manual selection — reconcile never writes it) and `effectiveRuntime[slot]` (store, what the card renders). `manualSelectionDirty` is **dropped** ⟨v3⟩: it protected against UI-fighting after switching away from a running runtime, which a working lock makes impossible. Less state machinery, same guarantee.
- **Reconcile stays as the safety net:** on hydrate (and on a poll detecting a running Heavy runtime while `effectiveRuntime` shows a non-running one): `effectiveRuntime[slot] := active_runtime`, re-render, re-lock, plus the dismissable inline notice "Running instance restored" (Gemini badge + ChatGPT message, merged). In the happy path this is a no-op (preference already equals running, thanks to the lock); it fires only in the failure windows above, multi-tab edges, and `RECOVERY_RUNNING`. ChatGPT's divergence hint ("⟨runtime⟩ is still running — select it to stop") shrinks to those same edge cases. No global banner in v1 (unanimous).
- **Preference bundle ownership** ⟨v3, operator requirement⟩: the store is the sole owner of the persisted per-slot bundle `{runtime, profile, overrides, accordion-open}` (`gepetto.rtl.*` keys) — panels query the store, never localStorage directly. After any reload the store answers both "which runtime was last open, with which settings" (persistent) and "is it running" (live, never persisted — a stored 'was running' would be the disease in new clothes).

**D4 — Kill the silent force-OFF; UNKNOWN split into two states.** ⟨T⟩
panel.js:756-768's force-OFF is removed. Replacement taxonomy (ChatGPT's table, adopted):

| state | meaning | Start | Stop |
|---|---|---|---|
| `UNKNOWN_RUNNING_PROFILE` | backend reports running, `active_profile_id` unresolvable against profiles cache | disabled | **enabled** — labeled "Recovery stop", visually distinct (dashed border per Gemini) |
| `UNKNOWN_STATUS_STALE` | status source failing / hydrate failed; last truth outdated | disabled | disabled + stale warning |
| `OFF` | backend affirmatively reports nothing running | enabled | disabled |

Stop is enabled only with a running indication (heavy stop is idempotent per heavy.py:262, so the call is always safe — but an enabled Stop without any running-indiz is semantic fog). `UNKNOWN_RUNNING_PROFILE` additionally triggers one `profiles` reload retry + a visible warning. Fail-loud, not fail-silent.

**D5 — Status sources with explicit merge priority.** ⟨T⟩
Initial hydrate = `GET /api/profiles` + `GET /api/heavy/status` + `GET /api/ollama/status` + `GET /api/clients/{slot}/status` per slot (registry-backed cross-check, bootstrap only). Poll loop stays on the two cheap endpoints. Merge priority (ChatGPT's list, adopted):
1. `/api/heavy/status` wins for live `active_runtime`, `state`, `health_checks`.
2. `/api/clients/{slot}/status` seeds at bootstrap only — its job is "backend memory may be cold after an S2 restart."
3. `profiles.runtime_status` supplies profile metadata; never overrides live state.
4. Conflict `heavy=idle` + `registry=RUNNING` renders as explicit **`RECOVERY_RUNNING`** (never as plain RUNNING): Stop enabled, card notes "recovered from registry — runtime may be orphaned."

**Known risk flagged for AP-3(f):** after an S2 restart, `RuntimeManager._active_profile` is empty; whether `POST /api/heavy/stop` can actually stop a registry-recovered orphan process is **unverified by the IST**. If the smoke shows it cannot: the UI-only fence holds (§6), `RECOVERY_RUNNING` renders honestly ("stop may require backend attention"), and orphan recovery is spawned as a separate backend BL. AP-3(f) finding that gap is the smoke working as designed, not a concept defect.

**D6 — Retire the tactical fixes in the same change (Toter Code sofort).**
With the store live: `RuntimeLaunchPanel.ensureProfilesLoaded()` (panel.js:282), the ChatView cross-panel reads (chat-view.js:308-311, :370-371, :378-380), and both panel-local poll loops are removed in the AP that migrates their consumer. No follow-up cleanup AP. (Unanimous.)

## §4 Target architecture (sketch)

```
main.js bootstrap (non-blocking, D2):
  store = new RuntimeStatusStore(runtimeClient, accessClient, ollamaClient)
  serviceHub.registerService('runtime-status', store)
  hub.switchToPanel('chat')                 // UI renders immediately, unchanged default
  store.hydrate({timeoutMs})                // soft-failure → UNKNOWN_STATUS_STALE
    .finally(() => store.startPolling(2000))

RuntimeStatusStore (js/services/runtime-status-store.js, new):
  // owns: UI snapshot + refresh lifecycle + notification. NOT runtime truth.
  getProfiles() / getRuntimeState(slot, rt) / getActiveHeavy() / getOllama()
  getEffectiveRuntime(slot) / setManualRuntime(slot, rt)   // writes preferredRuntime
  getPreference(slot)                       // {runtime, profile, overrides} — store owns gepetto.rtl.*
  isRunning(slot, rt) / isSelectorLocked(slot)             // live, snapshot-derived (D3 v3)
  ensureProfiles()                          // idempotent; replaces ensureProfilesLoaded
  subscribe(fn) → unsubscribeFn / _notify()
  hydrate() / startPolling(ms) / stopPolling() / pokePoll()
  _pollGeneration                           // monotone; out-of-order responses dropped
  _reconcile()                              // D3 policy; never writes localStorage

RuntimeLaunchPanel: renders FROM store snapshots; activate() = render + subscribe,
  deactivate() = unsubscribe (paired!); no fetch, no timer; Start/Stop handlers call
  Heavy/Ollama clients, then store.pokePoll().
ChatView: send-gate + model resolve via store.getActiveHeavy()/getProfiles();
  all rtPanel.* reads deleted; own poll loop deleted.
```

localStorage keys (`gepetto.rtl.*`) unchanged in schema; semantics per D3 (`preferredRuntime` only, never written by reconcile).

## §5 AP-Schnitt

- **AP-0** Branch `feature/bl-073` (operator).
- **AP-1** One AP, one WO, **two mandated commits** on the branch ⟨T — bridges Gemini's split and ChatGPT's no-formal-split⟩:
  - *Commit A:* `RuntimeStatusStore` + main.js non-blocking bootstrap wiring (hydrate + poll + race guard). Consumer = the bootstrap itself; no throwaway smoke-consumer code.
  - *Commit B:* RuntimeLaunchPanel migration — render-from-store, subscribe/unsubscribe pairing, D3 reconciliation + notices, D4 state taxonomy, old poll loop + force-OFF branch deleted.
  σ-Pivot holds at merge level: nothing reaches master before the consumer exists.
- **AP-2** ChatView migrated: send-gate + model resolution from store; cross-panel reads, `ensureProfilesLoaded()`, ChatView poll loop removed (D6).
- **AP-3** Live smoke (operator + PM, Findings Collector): (a) start vLLM on Spark → hard reload → panel shows running runtime, Stop enabled and works; (b) reload with localStorage preferring a different runtime → reconcile shows running card + notice; (c) chat-first send without ever opening RuntimeLaunch; (d) profiles-load failure injected → `UNKNOWN_RUNNING_PROFILE`, Recovery-stop enabled, no force-OFF; (e) status-source outage → `UNKNOWN_STATUS_STALE`, Stop disabled, stale warning; (f) ⟨T sharpened⟩ **router restart while Spark runtime runs → hydrate shows `RECOVERY_RUNNING` → Stop enabled → verify whether Stop actually terminates the runtime** (if not: fence holds, spawn backend orphan-recovery BL); (g) Ollama lane start/stop/status; (h) ⟨v3⟩ selector lock survives reload: start vLLM → hard reload → after hydrate the selector is locked again, unlockable only by Stop; (i) lock congruence: lock/unlock transitions match the pre-change behavior during a normal start/stop cycle.
- **AP-4** Docs (master.md §6, card dissolve at close, type reclassified BUG in table), `--no-ff` merge, v-tag.

UI is pytest-blind (IST): the full suite still runs as the commit gate (guards accidental non-UI touches); verification weight is on AP-3.

## §6 Fences

- UI-only: no backend/endpoint/schema changes. A backend gap surfaced by AP-3(f) → HARD STOP, back to PM, spawn a BL; no server-side improvisation.
- No framework adoption (no state library); plain observer pattern, house JS style.
- `main.js` default panel stays `chat` — the fix is the store, not panel order.
- localStorage schema unchanged; reconcile never writes it (D3).
- No UI side-refactors beyond the named surfaces (ChatGPT's fence, adopted).

## §7 Out of scope

Editable prompts / RuntimeLaunch feature work; multi-instance Heavy (RuntimeManager is a singleton today — the store mirrors, not extends, that model); modeling Ollama in `runtime_instances` (backend BL); backend orphan-recovery after S2 restart (spawn if AP-3(f) proves the gap); Epoptis observability of UI state (BL-001).

## §8 Triangle record

- **2026-07-09 concept v1 → Triangle.** Gemini: approved (badge on reconcile, rescue-stop visual, keep D5, AP-1 commit split). ChatGPT: approved pending four precisions (D1 ownership wording, D3 preferred/effective/dirty split + visibility + no localStorage write, D4 UNKNOWN split with running-indiz gate, D5 merge priority + `RECOVERY_RUNNING` + sharpened AP-3(f)) plus non-blocking bootstrap, unsubscribe discipline, pollGeneration race guard, BUG reclassification.
- **v2:** all points incorporated; PM added the explicit AP-3(f) orphan-stop risk note (registry durability was IST-verified, orphan stoppability was not). Divergence Gemini-split vs ChatGPT-no-split resolved as one AP / two commits.
- **v3 (2026-07-09):** D3 revised on a **new IST fact from the operator** the audit missed: the runtime selector locks while its runtime runs, so preference/running divergence is impossible in normal operation — it arises only where the lock's own state source fails (reload, F5). Therefore: selector lock becomes store-driven (the actual fix), reconcile demoted to safety net, `manualSelectionDirty` dropped (protected against a now-impossible action), preference-bundle ownership (`gepetto.rtl.*`) moved wholly into the store per operator requirement. IST beats concept; simplification, not expansion — flagged for Triangle partners' awareness at next contact.

## §9 Close record (2026-07-09, merged v2.0.0)

- **Execution:** AP-1a (store + non-blocking bootstrap, +index.html script tag), AP-1b (panel migration; Option B gap fix — store emits `UNKNOWN_RUNNING_PROFILE` instead of a residual force-OFF early-return in `_applyHeavy`, one-shot ensureProfiles retry, `RSS_ACTIVE_STATES` superset lock), AP-1b addendum (D4 CSS + store-owned ERROR-edge profiles refresh), AP-2 (ChatView pure consumer; warn snapshot-derived per ruling; `patchProfile` full reflection; bl-071 tactical fixes retired; store-native send-path `ensureProfiles` cold-cache net kept).
- **AP-3 smoke:** PASS — (a) reload-with-running-instance incl. Stop, (i) lock congruence in normal cycles, (g) Ollama lane, (h) lock survives reload, F-3 preference-restore retest. Fixed on branch — F-1/F-1b (Ollama models refetch on active edge + snapshot-driven dropdown), F-2 (models cleared on daemon stop — no shadow list), F-4 (bootstrap order: store registration before switchToPanel + defensive subscribe retry in ChatView), F-7 (seed effectiveRuntime only from persisted preference, no memoized fallback).
- **Spawned:** **BL-103** (reload-survivable chat execution — F-5 trace: mid-generation reload loses the answer, inherent since ever, un-abortable fetch + zero result persistence; F-6 rehydrate half folded in).
- **Operator-skipped smoke (residual risk, documented):** (b) reconcile notice, (c) chat-first retest, (d) `UNKNOWN_RUNNING_PROFILE` injection, (e) `UNKNOWN_STATUS_STALE` injection, **(f) router-restart / `RECOVERY_RUNNING` / orphan-stop** — the D4/D5 edge states and the orphan-stop question are verified statically only. **Whether `POST /api/heavy/stop` reaches a registry-recovered orphan after an S2 restart remains UNVERIFIED**; if it surfaces live, expected outcome is a backend orphan-recovery BL (concept §3 D5 risk note stands).
- **Baseline:** 2786 unchanged. Type BUG. Merged `--no-ff`, tag **v2.0.0** (first deliberate revision of a UI-layer architecture invariant: "NO state store beyond panels" → one backend-fed snapshot store at the hub).
