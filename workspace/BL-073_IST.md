# BL-073 IST Audit — RuntimeLaunch UI State + Instance-Status Backend Surface

**WO:** BL-073 / Phase A — IST Audit (READ-ONLY). Inventory of (1) RuntimeLaunch /
ChatView panel state lost on hard reload, (2) the backend runtime-instance
lifecycle surface (start/stop/status), (3) the exact mechanical reason a running
instance becomes unstoppable from the UI after reload. Feeds the BL-073 concept
(shared profile store + backend-derived state rehydration). NO code changes.

**Live bug (verbatim):** hard reload while a local LLM runs on the Spark →
RuntimeLaunch buttons reset to default; the running instance can no longer be
stopped from the UI. Backend keeps running; UI lost control.

**One-line verdict:** The backend never loses anything — the running instance is
reported by **two** independent status endpoints and `POST /api/heavy/stop` takes
**no instance ID** — so the break is 100% front-end: RuntimeLaunch reconstructs
its control surface from `localStorage` + `OFF` defaults and only *live polling*
can correct it, but polling (a) doesn't run until the operator manually opens the
panel, (b) can only enable a Stop button that exists in the DOM for
`selectedRuntime[slot]`, and (c) silently forces all runtimes `OFF` when the
`profiles` cache can't resolve the running `active_profile_id`.

---

## §1 UI State Matrix

### A. RuntimeLaunchPanel (`js/panels/runtime-launch-panel.js`)

| file:line | state item | filled by | lost on reload? | consumed by |
|-----------|-----------|-----------|-----------------|-------------|
| :55 `this.specs` | runtime spec JSON | `loadSpecs()` fetch of `runtime_specs.v0.json` (:264) | yes → refetched in `activate()` | renderer (param groups, templates) |
| :56 `this.profiles` | `RuntimeProfileDTO[]` (+ injected Ollama models) | `loadProfiles()` → `/api/profiles` (:287); Ollama via `loadOllamaModels` (:349) | **yes → only refilled on `activate()`/`ensureProfilesLoaded()`** | `pollStatus` slot+runtime attribution (:699), dropdowns, ChatView cross-read |
| :60 `this._clientSlots` | `[{slot_id,display_name}]` | `_loadClientSlots()` → `AccessClient.getClientSettings` (:155) | yes → reloaded in `activate()` | every per-slot loop |
| :64 `this.selectedProfiles` | per-slot per-runtime chosen profile | `restorePersistedState` (localStorage) + `loadProfiles` defaulting | **no — localStorage** `gepetto.rtl.${slot}.selected.${rt}` | Start payload (:506), dropdown value, `getActiveModelId` |
| :65 `this.selectedRuntime` | which runtime the slot card shows | `restorePersistedState` (:232) / `loadProfiles` default (:328) | **no — localStorage** `gepetto.rtl.${slot}.runtime` | **renderer picks the ONLY rendered Start/Stop pair (:76-80)** |
| :66 `this.runtimeStates` | `{[slot]:{[rt]:{state,profile,healthChecks,last_error}}}` | **`pollStatus()` ONLY** (:662) — from `/api/heavy/status` + `/api/ollama/status` | **yes — pure poll-derived, never persisted, never seeded at render** | **Stop/Start enablement (`updateButtonStates` :931), lamps, titles, Panel-API `getActiveRuntime/isReady`** |
| :67 `this.overrideState` | per-runtime override values + lastResolved | `restorePersistedState` (localStorage) + resolve-preview | partial — override values in localStorage; `lastResolved` in-memory (lost) | Start overrides, effective-launch render |
| :68 `this._previousStates` | prior poll state (ERROR-edge detect) | `pollStatus` (:799) | yes (in-memory) | dropdown-refresh arming |
| :69 `this._errorRefreshRetries` | ERROR dropdown-refresh countdown | `pollStatus` (:779) | yes | resolve-preview retry |
| :70 `this._ollamaModelsLoaded` | per-slot bool | `loadOllamaModels` | yes | poll gating |
| :71 `this.lastSavedReadyProfile` | last profile persisted as lastSuccess | `pollStatus` (:746) | yes | `lastSuccess` dedupe |
| :72 `this.pendingRuntime` | in-flight runtime during STARTING | `handleStart` (:525), cleared on terminal poll | **yes — in-memory only** | poll attribution fallback when no `active_profile_id` (:704) |
| :74 `this.pollTimer` | 2s interval handle | `startPolling` (:645) | yes → re-armed on `activate()` | polling loop |
| :77-83 clients | `HeavyClient/RouterClient/RuntimeClient/AccessClient` | constructor | n/a (stateless) | all HTTP |
| localStorage only | accordion/paramgroup/effective-launch open states, `lastSuccess.${rt}` | render + `pollStatus` | **no — localStorage** | render open-state, profile default recovery |

**Decisive:** `runtimeStates` (the sole input to Stop-button enablement) is
**exclusively** reconstructed by live polling. There is no bootstrap read of any
backend status endpoint into `runtimeStates` or `selectedRuntime`. On reload the
control surface is rebuilt from `localStorage` (operator's last *manual* pick) +
`OFF` defaults, then only polling can correct it.

### B. ChatView (`js/panels/chat-view.js`)

| file:line | state item | filled by | lost on reload? | consumed by |
|-----------|-----------|-----------|-----------------|-------------|
| :92 `this.lastStatus` | last Heavy/Ollama status | `pollStatus()` (:204) via `runtimeClient.getHeavyStatus()` | yes → re-polled on `activate()` | send-gate (`state==='READY'` :346), model resolve, `active_runtime` |
| :93 `this.activeProfiles` | per-client RUNNING profiles | `pollStatus` → `getClientStatus(slotId)` (:215) | yes | multi-profile warn |
| :94 `multipleProfilesActive` | bool | `pollStatus` (:221) | yes | warn indicator |
| :97 `this.isLoading` | send in-flight | `handleSend` | yes | double-send guard |

**Cross-panel reads into RuntimeLaunch state (incl. tactical-fix sites):**

| file:line | read | note |
|-----------|------|------|
| chat-view.js:308-311 `_getActiveProfileDto` | `window.serviceHub.getPanel('runtime-launch').profiles` | the carded coupling — reaches into the other panel's cache |
| chat-view.js:378-380 | `await rtPanel.ensureProfilesLoaded()` | **tactical fix (feature/bl-071)** — on-demand hydrate of `profiles` for chat-first sessions |
| chat-view.js:370-371 | `rtPanel.getActiveModelId(slotId)` | Ollama model id (not a `RuntimeProfileDTO` citizen) |
| runtime-launch-panel.js:282-285 | `ensureProfilesLoaded()` | the tactical-fix entry point; the removed `|| active_profile_id` fallback lived at the model-resolve site (chat-view.js:382-385 comment) |

Note the tactical fixes cure only **chat send** (they hydrate `profiles` so
`_getActiveProfileDto` resolves a `model_id`). They do **not** touch
RuntimeLaunch's own `selectedRuntime` / `runtimeStates` / Stop button — so the
Stop bug is untouched by feature/bl-071.

---

## §2 Endpoint Matrix

All paths are S2 (`EC/router`), reached through Caddy `/router/*`. UI base URL is
`/router` (heavy-client.js:5).

| verb + path | handler file:line | request needs (IDs) | response carries | callable w/o prior UI state? |
|-------------|-------------------|---------------------|------------------|------------------------------|
| GET `/api/heavy/status` | heavy.py:196 `get_status` → `RuntimeManager.get_status` (runtime_manager.py:187) | **none** | `state, active_profile_id, active_runtime, since, last_error, activity, health_checks, warnings` (in-memory `_state`/`_active_profile`) | **YES** — reports the running Heavy instance with no input |
| POST `/api/heavy/load` | heavy.py:217 `load_profile` | `HeavyLoadRequest{profile_id, overrides}` | 202 `{ok, message}` | needs a `profile_id` (from `/api/profiles`) |
| POST `/api/heavy/stop` | heavy.py:262 `stop_profile` → `RuntimeManager.stop(cancel=True)` (:582) | **NONE — no body** | `{was_running, was_cancelled}` (idempotent 200) | **YES — stops the singleton `_active_profile`, no ID required** |
| POST `/api/heavy/resolve-preview` | heavy.py:283 | `{profile_id, overrides}` | preview / degraded | display only |
| POST `/api/heavy/chat` | heavy.py:327 | messages | chat completion | gated on READY |
| GET `/api/heavy/profiles` | heavy.py:169 (legacy) | none | `HeavyProfileResponse[]` | yes (superseded by `/api/profiles`) |
| GET `/api/profiles` | profiles.py (`RuntimeClient.getProfiles`) | none | `RuntimeProfileDTO[]` incl. `profile_id, client_id, runtime, model_id, worker_capable, runtime_status, runtime_status_since` | **YES — carries per-profile `runtime_status`** |
| GET `/api/clients/{slot_id}/status` | clients.py:97 → `registry.list_instances()` (:116) | `slot_id` | `ClientRuntimeStatusDTO{client_id, display_name, active_profiles[]{profile_id, runtime_status, runtime_status_since}}` (RUNNING/LOADING/ERROR only) | **YES — registry-backed, survives even router restart** |
| GET `/api/ollama/status` | ollama.py:311 (Agent2 proxy) | none | `{active: bool}` | yes (daemon, not in `runtime_instances`) |
| POST `/api/ollama/start` | ollama.py:212 | none | `{status}` | yes |
| POST `/api/ollama/stop` | ollama.py:260 | none | `{status}` | yes |
| GET `/api/ollama/models` | ollama.py:103 | none | `{models[]}` | yes (503→empty) |

**Server-side state durability:** Heavy lifecycle state lives in `RuntimeManager`
in-memory (`_state`, `_active_profile`; runtime_manager.py:109-110). The S2 router
process is **not** restarted by a browser reload, so `/api/heavy/status` still
reports the running profile after reload. Independently, `runtime_instances` in
`registry.db` (read by `/api/clients/{slot}/status` via `list_instances`) persists
across both UI reload **and** a router restart. Ollama is the exception — daemon
status is an Agent2 proxy, not modeled in `runtime_instances`.

---

## §3 Failure Chain — Why Stop Is Impossible Post-Reload

1. **Reload → RuntimeLaunch is never activated.** `main.js:52` calls
   `hub.switchToPanel('chat')` on every load. `ServiceHub` has no auto-activate
   and "NO state store beyond panels" (service-hub.js:22). RuntimeLaunchPanel is
   registered (`init()` = a `console.log`, panel.js:98) but **`activate()` does
   not run** → no `_loadClientSlots`, no `loadProfiles`, no `restorePersistedState`,
   no `renderContent`, no `startPolling`. `profiles=[]`, `runtimeStates={}`, no DOM,
   no polling. The Heavy runtime is still up; `/api/heavy/status` and
   `/api/clients/*/status` still report it. **UI simply isn't looking.**

2. **Operator opens RuntimeLaunch → control surface rebuilt from localStorage +
   OFF defaults.** `activate()` runs; `renderClientAccordion` (renderer:76-80)
   renders **exactly one** Start/Stop pair — for `selectedRuntime[slot]`, restored
   from `localStorage` (`gepetto.rtl.${slot}.runtime`). Buttons are seeded from
   `runtimeStates[...] || {state:'OFF'}` → Stop initially disabled
   (`renderButtons` stopDisabled includes `OFF`, renderer:222).

3. **First poll can only fix a button that exists — for the runtime that is
   selected.** `pollStatus` reads `/api/heavy/status`, gets `active_profile_id`,
   and attributes it to a slot+runtime via `this.profiles.find(p => p.profile_id
   === profileId)` (panel.js:699-701). It sets `runtimeStates[owningSlot][runtime]
   = READY` and `updateButtonStates` tries to enable `btn-stop-${slot}-${rt}`.
   **But that element exists only if `rt === selectedRuntime[slot]`** (step 2).
   `pollStatus` syncs the *profile dropdown* (:720-728) but **never reconciles
   `selectedRuntime` to the running runtime and never re-renders** the accordion.

   - **Primary break:** if persisted `selectedRuntime[slot]` ≠ the actually-running
     runtime (e.g. localStorage says `ollama`/`tensorrt`, vLLM is running), the
     rendered card shows the wrong runtime; `btn-stop-${slot}-vllm` is **not in the
     DOM**; the visible card's Stop is disabled (its runtime is `OFF`). Operator
     cannot stop the running instance.
   - **Secondary break:** if `active_profile_id` doesn't resolve against a cold or
     failed `profiles` cache (`loadProfiles` threw → `profiles=[]`, :337; or a
     profile/registry mismatch), `owningSlot/runtime` are `null` → the else-branch
     at panel.js:756-768 **force-sets every heavy runtime to `OFF`** and clears
     `pendingRuntime` → Stop disabled even on the correctly-selected card. Silent.

4. **The one missing ID/state:** none is missing on the backend. Stop needs **no
   instance ID** (`POST /api/heavy/stop`, no body, stops the singleton
   `_active_profile`). The only thing "missing" is a **rendered, enabled Stop
   control bound to the running runtime** — which the UI would have if it read the
   running `active_runtime`/`active_profile_id` from `/api/heavy/status` (or the
   RUNNING entry from `/api/clients/{slot}/status`) into `selectedRuntime` +
   `runtimeStates` at bootstrap. The backend could answer "what is running" the
   instant it is asked; the UI never asks before rendering, and never re-aligns
   the rendered runtime to the answer.

---

## §4 Rehydration Candidates

**Everything needed already exists server-side — nothing new must be built there:**

| source | already returns | reconstructs |
|--------|-----------------|--------------|
| GET `/api/heavy/status` (heavy.py:196) | `state, active_runtime, active_profile_id` | the running Heavy runtime + its profile — enough to set `selectedRuntime[slot]` and seed `runtimeStates[slot][rt]=state` on bootstrap |
| GET `/api/clients/{slot}/status` (clients.py:97) | `active_profiles[]` with `runtime_status ∈ {RUNNING,LOADING,ERROR}` + `runtime_status_since` | per-client authoritative running set; **registry-backed → survives router restart too** |
| GET `/api/profiles` (RuntimeProfileDTO) | per-profile `runtime_status`, `runtime_status_since`, `client_id`, `runtime` | slot+runtime attribution without depending on the in-memory `pendingRuntime` fallback |
| GET `/api/ollama/status` (ollama.py:311) | `{active}` | Ollama daemon running-state (separate lane, not in `runtime_instances`) |

**What is missing (all UI-side):**
- No bootstrap-time read of any status endpoint into `runtimeStates` /
  `selectedRuntime` before/independently of manual `activate()`.
- No shared store at `ServiceHub` — cross-panel state is read by reaching into
  another panel's instance (chat-view.js:308; service-hub.js:22 "NO state store").
  This is exactly where the concept's shared, bootstrap-loaded store hooks.
- No reconciliation of `selectedRuntime` to the backend-reported `active_runtime`,
  and no re-render when they diverge.
- RuntimeLaunch has no `ensureProfilesLoaded`-equivalent for its **own** control
  surface — the tactical fix only rehydrated `profiles` for ChatView's send path.

---

## §5 Findings (contradicting / extending the card)

- **F1 — A status endpoint already exists (two of them).** The card's target
  "instance status queried from backend on bootstrap" is not a *new backend
  capability* — `/api/heavy/status` and `/api/clients/{slot}/status` both already
  report running instances with no UI input. The concept only needs to **call**
  one on bootstrap and route it into state.
- **F2 — Stop needs no instance ID; "lost handle" is a misdiagnosis.**
  `POST /api/heavy/stop` takes no body (heavy.py:262) and stops the singleton
  `_active_profile`. The UI never held, and never needed, a per-instance ID. The
  bug is a *disabled/absent control*, not an unrecoverable identifier. Any concept
  framed around "recover the instance ID" would be solving a non-problem.
- **F3 — Polling already exists but is gated on manual panel activation.** Both
  RuntimeLaunch (2s, panel.js:647) and ChatView (2s, chat-view.js:176) poll. But
  RuntimeLaunch polling starts only in `activate()`, and the default panel on load
  is `chat` (main.js:52) — so the running-state view isn't polled at all until the
  operator opens RuntimeLaunch. "Polling present but broken" ≈ true: present, but
  never running at the moment the operator needs it.
- **F4 — Only the *selected* runtime has Stop in the DOM.** `renderClientAccordion`
  renders one Start/Stop pair for `selectedRuntime[slot]` (renderer:76-80).
  `pollStatus` updates `runtimeStates` for all runtimes but can only enable a
  button that exists, and never re-selects/re-renders to the running runtime. This
  is the primary mechanical break and is not mentioned in the card.
- **F5 — Silent force-OFF on cache miss.** panel.js:756-768: an unresolved
  `active_profile_id` (cold/failed `profiles` cache) drives *all* heavy runtimes to
  `OFF`, actively *disabling* Stop rather than leaving stale state. A running
  instance is thus rendered as stopped.
- **F6 — Two Heavy status lanes hit the same endpoint via different clients.**
  RuntimeLaunch uses `heavyClient.getStatus()` (untyped, heavy-client.js:17);
  ChatView uses `runtimeClient.getHeavyStatus()` (typed `RuntimeStatusUiDTO`,
  runtime-client.js:115) — both `GET /api/heavy/status`. Harmless duplication, but
  a shared store would unify them.
- **F7 — The bl-071 tactical fixes do not touch the Stop path.**
  `ensureProfilesLoaded` (panel.js:282) + the removed `|| active_profile_id`
  fallback only cure ChatView's model resolution (chat-view.js:373-385). They
  hydrate `profiles`, not `selectedRuntime`/`runtimeStates` — so the Stop button
  bug survives them entirely.
- **F8 — Ollama is outside the rehydratable surface.** Ollama daemon state is an
  Agent2 proxy (`/api/ollama/status`, `{active}`), explicitly *not* in
  `runtime_instances` (chat-view.js:37-41). Any registry-backed rehydration
  covers vLLM/TensorRT only; Ollama needs its own `{active}` probe on bootstrap.

---

## Terminal Summary (5 lines)

1. **State lost on reload:** every in-memory RuntimeLaunch bucket — critically
   `runtimeStates` (poll-derived only, the sole input to Stop enablement),
   `profiles`, `pendingRuntime`, `overrideState.lastResolved`; only
   `selectedRuntime`/`selectedProfiles`/overrides/accordion-open survive (localStorage).
2. **Lifecycle endpoints found:** `GET /api/heavy/status` (state+active_profile_id+
   active_runtime), `POST /api/heavy/load` (needs profile_id), `POST /api/heavy/stop`
   (**no ID, idempotent**), `GET /api/clients/{slot}/status` and `GET /api/profiles`
   (both carry `runtime_status`), plus Ollama start/stop/status — **status query
   already exists in two registry/in-memory-backed forms.**
3. **Wire/durability:** the S2 router is not restarted by a browser reload, so
   Heavy state persists in `RuntimeManager`; `runtime_instances` (registry.db)
   persists across router restart too — the backend never loses the running instance.
4. **The one missing link:** the UI never reads any status endpoint into
   `selectedRuntime`+`runtimeStates` at bootstrap and renders a Stop button only for
   the localStorage-restored `selectedRuntime`; if that differs from the running
   runtime (or the profiles cache can't resolve `active_profile_id`), no enabled Stop
   control ever exists — while `POST /api/heavy/stop` would succeed if only called.
5. **Surprises:** Stop needs **no instance ID** (so "lost handle" is a misdiagnosis);
   the status endpoint the card wants to add **already exists**; polling is already
   present but never runs on reload because the default panel is `chat` and
   RuntimeLaunch polls only after manual activation; the bl-071 tactical fixes cure
   chat-send, not the Stop button.
