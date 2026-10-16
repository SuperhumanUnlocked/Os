# Gepetto Workbench UI — Fact Sheet

**Component:** Gepetto.EC.UI  
**Fact Sheet Version:** v3.4.0
**Describes Code Version:** `27e87165` + the uncommitted BL-152 AP-X closure set
**Last Updated:** 2026-09-21
**Maintainer:** Mirko Kubin
**Status:** Active

---

## Architecture

### Panels

| Panel | ID | Views/Mixins | API Client |
|-------|----|--------------|------------|
| ChatPanel | `chat` | ChatView (+ Renderer mixin, Worker mixin) | M2Client, HeavyClient |
| GovernancePanel | `governance` | self-contained | AccessClient |
| RuntimeLaunchPanel | `runtime-launch` | Renderer mixin, Overrides mixin | RouterClient, HeavyClient, AccessClient, RuntimeClient |

### ChatView — Unified

```
ChatPanel (lifecycle owner, storage)
  └── ChatView (single view for all runtimes)
        ├── ChatViewRenderer (mixin — DOM rendering, status bar, bubbles)
        └── ChatViewWorker (mixin — WorkerResult display, tool call logs)
```

- **All execution via M2Client.execute()** (AD-3.2) — UI does no routing
- M2 routes: tools:true → S5, tools:false → S2
- History-Sanitization: only `{role, content}` stored — no telemetry
- UI-Truncation: 50 msgs / 100k chars (ChatView), 200 msg cap (ChatPanel storage)
- Unified storage key: `gepetto.chat.unified`
- **Max-tokens dropdown** (`#chat-max-tokens`, BL-157 AP-4-pre): "Profile default" (empty value, selected on render), 2k, 4k, 8k, 16k. `ChatView._selectedMaxTokens()` is the one reader: "Profile default" and a hidden dropdown (shown only for worker-ready models) state **no** `max_tokens`, and `M2Client.execute` then omits the key. M2/S2 resolve request value > profile `default_max_tokens` > path fallback (M2 and Router FACT_SHEETs). An explicit, visible choice is sent as before. Before this, the default sent 4096 even when the dropdown was hidden.

### RuntimeLaunch — Mixin Architecture

```
RuntimeLaunchPanel (orchestrator, owns state)
  ├── RuntimeLaunchRenderer (mixin — HTML generators)
  └── RuntimeLaunchOverrides (mixin — override state + resolve preview)
```

- Profile selection is the launch identity.
- `kv_cache_budget` is the only editable Heavy parameter and is rendered as
  a discrete selector. The first numeric option is the selected profile's
  read-only Registry `kv_cache_budget_ui_max`; subsequent options descend by
  0.1 without exceeding that ceiling.
- The browser-local selection is an optional `gepetto.rtl.*` preference and
  PROCESS_START override. “Device Spec default” carries no override. Registry
  owns only the operator ceiling, never the selected/writable preference.
- Device Agent `/resolve` supplies the profile minimum and remains the final
  validator. The UI carries no launch defaults or static execution template.
- Legacy stored override bundles are rewritten to `kv_cache_budget` only (or
  deleted). `lastSuccess` retains profile history only.
- Start stays disabled when the Device Agent preview is unavailable or invalid;
  there is no safe-default/Agent-down start path.
- `UNKNOWN_RUNNING_PROFILE` requires Heavy evidence of an active runtime plus
  failed typed-profile attribution. `ERROR` with no active identifiers stays
  non-running; STARTING remains bound to its requested profile.
- Effective-launch data may traverse the internal resolve response, but no
  RuntimeLaunch tab, accordion, rendering or operator state exposes it.

#### Deploy axis (BL-152 AP-4)

Two axes per card, separately sourced and neither derivable from the other.
The **control axis** (`renderControlAxis`) is scope-global — what this Router
knows it controls. The **deploy axis** (`renderDeployAxis`, under the profile
dropdown because it describes THAT profile) is per profile: is the device
holding the Spec the Registry describes.

| Element | Content |
|---|---|
| `.deploy-state` | `NOT_GENERATABLE` · `UNVERIFIED` · `NOT_DEPLOYED` · `STALE` · `DEPLOYED` |
| `.deploy-reason` | the `DeployReason` code, verbatim; its sentence is the `title` |
| `.deploy-field` | the Registry column a `NOT_GENERATABLE` refusal names |
| `.deploy-action` | THE next operator action |

**The action is keyed on the REASON CODE, never on the state.** The state says
how much is known; the reason says what to do, and two reasons under one state
can need opposite actions — `UNVERIFIED / AGENT_UNREACHABLE` is a device that
may be back in a minute, `UNVERIFIED / AGENT_TOO_OLD` is an agent that will
never answer until somebody deploys a new one. `DEPLOY_REASON_ACTIONS` in
`runtime-launch-renderer.js` is a **closed** map of exactly the ten
`DeployReason` members in `router/core/deploy_state.py`; a contract test fails
if the two differ. An unrecognised code renders the **raw code** — never
nothing, because the state nobody has seen before is the one that must not be
hidden.

**Start = `can_start` AND `deploy_state === 'DEPLOYED'`.** `can_start` keeps
its meaning exactly (concept P1): it is the scope-global heavy-slot predicate
and it stays one. The deploy refusal is passed INTO
`RuntimeControlGating.decide` as `opts.deployRefused`, the same way `stale` and
`busy` are, so both paint paths apply it and neither can turn a `false` backend
flag into an enabled button. It refuses **Start only** — an unverified profile
is exactly the one an operator most needs to be able to Stop and Refresh.

**Backward tolerant, and it matters today.** A DTO with **no `deploy_state`
key** is a Router older than AP-4a: no badge is rendered and `can_start` alone
decides, exactly as before this AP. That was not hypothetical in BL-152 — the live
workbench was then served from the worktree while the running Router still predated
AP-4a; today a lane UI can still run ahead of its Router (`GEPETTO_UI_ROOT`, §Gotchas). A present `null` is different: the backend
saying this row carries no deploy axis, which renders nothing and refuses
nothing either.

**A refused start says the codes.** `heavy-client.js::_errorFromResponse` keeps
an object `detail` on `error.refusal` (`.detail` stays the string, taking the
dict's own `message`), so `_commandFailureText` prints
`Start refused [NOT_DEPLOYED/PROFILE_ABSENT_ON_DEVICE]: …` — the closed values
the operator matches against the badge. It used to test
`typeof raw === 'string'` and drop everything else, so the one refusal carrying
machine-readable reasons was the one reduced to "Load failed".

**Refresh reloads the profile lane** (`store.reloadProfiles()`) in addition to
`POST /api/heavy/refresh` and the preview renewal, so "Refresh is never stale"
(concept D3) covers the deploy axis too. It adds **no timer** — see §Polling.

#### Redeploy client bundle (BL-152 AP-4 WO-4c, D6)

**One control per client**, `btn-redeploy-${slot}`, in the accordion's existing
button row. Its id is **client-scoped** unlike its three neighbours, and that
is the contract rather than an inconsistency: the reconciler generates the
client's complete desired release and ships it as one immutable bundle — which
is how a profile deleted from the Registry actually leaves the device — so a
per-profile deploy does not exist and an id promising one would be a lie. It
is never rendered beside or inside a single profile entry.

**⚠ F152-05 — safe only on a loopback-bound control surface.** Pressing this
makes the Router ship a bundle to a real device over ssh **with its own ambient
identity and no authentication**. It is safe only because
`services.router.host` and `services.caddy.host` are both `127.0.0.1`
(`Gepetto/config/runtime.json`). If either ever leaves loopback without
authentication in front of the control routes, this button becomes reachable by
anything that can open a socket to the host. The finding is open; this control
does not change it, it inherits it.

**Explicit confirmation**, following the UI's one precedent for a consequential
operator action — the bare `confirm(...)` in `governance-panel.js`
`handleRevokeSession`. It names the client and says the WHOLE bundle is shipped,
replacing what the device holds. Declining sends nothing at all.

**Enablement** is decided in `RuntimeControlGating.decide(...).redeploy`, so
there is still one place that answers "is this control offerable" — but on
different inputs, deliberately:

- there is **no `can_redeploy`** flag and this borrows none. The `can_*` trio
  describes the Heavy SLOT; a bundle redeploy is client-scoped work against a
  device, and reading `can_start` for it would refuse a redeploy exactly when a
  runtime is attached, which is when an operator most likely needs one. `can_*`
  keep their meaning;
- **any** control in flight refuses it, not just a redeploy — all four share
  the Router's single operation slot, so a request sent during any of them is a
  409 waiting to happen;
- a **stale** snapshot refuses it, like everything else;
- the authority on concurrency is still the route, which answers 409. The
  refusal only stops the operator being offered a button whose answer is known.

**Outcome rendering is from CLOSED values, never by parsing `message`.**
`DEPLOY_OUTCOMES` in `runtime-launch-renderer.js` maps exactly the fourteen
`ClientSyncStatus` members from `Gepetto/EC/profiles/contracts.py`; a contract
test fails if the two differ. The operator reads the **leg**, not the
aggregate: the aggregate says whether the run converged, the leg says what this
device did. Both closed values are quoted verbatim so they can be carried to
whoever owns the device, and `message` / `detail` / `refusals` are appended as
the reconciler's own words. An unrecognised status renders its **raw value**.

`ACTIVATION_UNVERIFIED` is deliberately not counted as converged: it says a
mutation may have happened and could not be confirmed, which is the one state
that must never be reported as either success or failure.

Transport failures are told apart by status: **409** busy, **503** binding
error (naming `deployment_targets.yaml`), and **404/405** → *"This Router does
not offer redeploy yet"*, rendered at `info` rather than `error` because that
is the ordinary state of affairs until the Router is restarted (see §Gotchas).

**Every completed outcome reloads the listing exactly once**, refusals
included — the operator is about to read the deploy badges and they must be
current. No timer.

The transport is `RuntimeClient.deployClientBundle`, not `HeavyClient`, for one
concrete reason: `heavy-client.js::_errorFromResponse` is pinned to exactly
three call sites by a backend contract test, and a fourth would have meant
editing it. The error shape is identical (`.status`, `.detail`, `.refusal`,
plus `.unsupported`), so the panel reads both the same way.

##### When the control signals (WO-4d)

`classifyBundleSignal(slot)` reads **every profile of that client** — the
bundle is all of them — and answers one of **four** states. The per-code input
is derived entirely from `DEPLOY_REASON_ACTIONS[...].bundle`: the
classification is a property of the reason code, so it lives **in the same
map** as the next action. A separate list of "codes that mean redeploy" would
be a second answer to a question that map already answers, and the two would
drift the first time a reason moved. A test fails on any code without a
classification, and on a `needed`/`blocked` code whose next action disagrees
with it.

| `bundle` (per code) | Codes | Contributes |
|---|---|---|
| `needed` | `PROFILE_ABSENT_ON_DEVICE` · `REVISION_MISMATCH` · `REVISION_NOT_REPORTED` | the bundle wants shipping |
| `blocked` | `REGISTRY_ROW_NOT_GENERATABLE` · `PROFILE_NOT_PROJECTABLE` | the reconciler will refuse the whole bundle |
| `unhelped` | `AGENT_UNREACHABLE` · `AGENT_TOO_OLD` · `CLIENT_UNBOUND` · `AGENT_INVENTORY_INCOMPLETE` | **nothing is known** about this row |
| `settled` | `REVISION_MATCHES` | positive evidence the device is current |

The client-level answer, worst-first:

| state | When | The control (BL-152 AP-7 MUST 1) |
|---|---|---|
| `blocked` | any `blocked` row | **disabled**; the hint names the row, its `field`, and that a redeploy will be REFUSED until it is completed |
| `needed` | any `needed` row, no blockers | **enabled**, `.btn-redeploy-needed`, hint naming the count and the profiles |
| `unknown` | any `unhelped` row, any unrecognised reason code, or **no row publishes a deploy axis at all** | **enabled**, no attention style; the hint names the rows that could not be checked, or says this Router does not report deploy state |
| `neutral` | **every** row is `settled` | **disabled**; the hint says the device already holds every profile and a redeploy would ship nothing |

**`neutral` is a positive finding, not the absence of one.** This is the AP-7
correction and it is the reason `unknown` had to exist. Before AP-7 the state
was computed as "no row asked for a redeploy", which filed
`AGENT_UNREACHABLE` under *up to date* — the device never answered, so whether
it holds the bundle is precisely what nobody knows. That was harmless while
`neutral` only chose a CSS class, and became a false statement the moment it
began to **disable** the control with a tooltip claiming the opposite.
`unhelped` means a redeploy cannot *fix* the problem; it never meant there was
nothing to fix. One unreadable row therefore demotes the whole client to
`unknown`, and a client reads as `neutral` only when every single row is
positively settled.

**`blocked` takes precedence over `needed`, always.** The reconciler ships
all-or-nothing: if any row of the client is refused by the generator there is
no remote call and the device keeps exactly what it has
(`EC/profiles/reconcile.py`). So a redeploy is guaranteed to refuse, and
dressing the control in attention colours would be advice that cannot work.
The hint says so — including that **what the device already runs is
unaffected**, so the operator does not read a blocked bundle as an outage.
Existing deployed profiles stay startable; only changes are held up.

**The signal is carried by the CONTROL, never by status text.** The button row
is a sibling of `<details>`, so it stays visible with the accordion collapsed —
which is what lets the need be seen at a glance without the readout the layout
fences forbid. The attention style is the amber the control already carries,
filled rather than outlined: the same idle/active relationship `.btn-start`
already uses in that row, and no new colour system.

**Refusal is asymmetric with `can_*`, deliberately.** `can_start` /
`can_stop` / `can_refresh` fail **closed** — an absent flag is an absent
*permission*. The bundle signal is not a permission question; it asks "do we
already know the answer", and an absent or unrecognised signal means we do
**not** know it. So `RuntimeControlGating.decide` refuses the redeploy on
exactly the two states that positively say a press is pointless (`neutral`,
`blocked`) and offers it on everything else, an absent `opts.bundle`
included. Refusing on ignorance would take the remedy away exactly when the
workbench cannot see the problem.

**Older Router:** no `deploy_state` key anywhere → `unknown`, **offered**,
hint "this Router does not report deploy state". This is the case that decided
the shape of the refusal: every Router before AP-4a — including the one
serving the live workbench until the maintenance window — publishes no axis,
and folding that into `neutral` would have disabled the operator's only bundle
remedy on the very Router that cannot tell them whether they need it.

The signal recomputes in `updateButtonStates`, so it follows the profile lane
through every path that replaces it — Refresh, a completed redeploy outcome, a
profile change. **No timer.**

#### The change signal, the listing reload, and the stale tab (BL-152 AP-7)

##### `GET /api/profiles/token` — the only thing on the 2 s loop that watches the Registry

`RuntimeClient.getProfilesToken()`. **One Registry read, no device call** — the
absence of a device read is the route's contract, not an optimisation
(`router/api/profiles.py::get_profiles_token`), and it is the whole reason the
signal is allowed on a timer at all while `/api/profiles` still is not.

It rides the **existing** 2 s status cycle, inside the same `Promise.all` as
`heavy/status` and `ollama/status`, so it inherits that loop's visibility gate
rather than keeping one of its own. **No new timer exists anywhere**; a
contract test asserts the store still contains exactly one `setInterval`.

**The token is opaque.** Compare for equality; never parse it, never order two
of them. It digests row ids and `last_updated` stamps, and that composition is
the backend's to change.

| Answer | What the store does |
|---|---|
| first token ever seen | **baseline** — recorded, nothing announced. Otherwise every page load would report the whole Registry as newly adopted |
| same token | nothing |
| different token | `reloadProfiles()` **once**, diff the old lane against the new one, publish the change |
| any failure (404 from a pre-AP-7 Router, timeout, empty or non-string token) | **silent**, and *not* read as "nothing changed". Behaviour is exactly what it was before the signal existed |

##### What a change says

`rssDiffProfileLanes(before, after)` is pure and module-level, keyed on
`profile_id` (never on position — the listing is id-sorted and an insert would
shift everything after it). It answers three lists: **adopted**, **removed**,
**deployChanged**. A row whose `deploy_state` *key* is absent on either side is
never reported as changed: absent is a Router that does not publish the axis,
and "the backend stopped telling us" is not a fact about a device.

`store.getProfileChange()` carries a monotone `seq`. The panel dedupes on it
and never on content — the same snapshot arrives on every poll, and two
genuinely different changes can carry identical arrays.

`profileChangeMessages(change, slots)` is pure and decides placement: grouped
**by client**, because that is the card the operator is looking at; an entry
naming a client with no rendered card is still reported, appended to the first
card with its client id spelled out. Names, never ids — the id is not what the
dropdown calls the profile.

##### The announcement stays while the imbalance does (F152-26)

The change announcement is a **sticky notice** (`showFeedback(..., { sticky: true })`,
class `runtime-notice`), not an 8 s feedback line: it arrives when nobody is
looking. A Start/Refresh line (`runtime-feedback`) never replaces it.
`updateStickyNotices` runs on every repaint and removes it only when
`stickyNoticeShouldClear` holds: at least `FEEDBACK_LIFETIME_MS` (8 s) have
passed AND `profileImbalance(slot)` is false — the client's bundle signal is
`neutral` (every row positively DEPLOYED) and the last background listing
reload did not fail (`store.isProfileReloadFailing()`). PL ruling: "so lange
stehen, wie dieses Ungleichgewicht weiter besteht".

##### The profile dropdown follows the listing (F152-25)

`renderContent` builds the selects only at activate / runtime switch, so a
reload reached `this.profiles` but not the dropdown — an adopted row was not
selectable and a deleted one stayed selectable until a hard reload (Refresh did
not help either). `updateProfileDropdowns` (from `updateUI`, before the deploy
axis and the buttons) rebuilds every heavy select from the current lane through
the same `profileOptionsHtml` the first paint uses, guarded by a signature so an
unchanged select is never rewritten. A selected row that left the listing is
replaced like `_initProfileSelections` chooses (lastSuccess, else first) and
previewed; the last row leaving shows "No profiles available", disabled.

##### No device preview for a row the device cannot hold (F152-27)

"Profile not found: <id>" came from the Agent's `/resolve` (404, no Spec),
mapped by the Router into the preview's degraded message, and it sat directly
above the listed row's own NOT_GENERATABLE badge. `executeResolvePreview` now
skips the device for `NOT_GENERATABLE` and `NOT_DEPLOYED` rows
(`isPreviewPointless`, `PREVIEW_WITHOUT_SPEC_STATES`): the deploy axis already
says what is wrong and what to do. `STALE` still has a Spec and is previewed.

##### A failed listing reload is never silent (F152-22)

`reloadProfiles()` answers `false` when the fetch did not replace the lane.
Every caller now says so **in the same message** as whatever the operator was
told about the action itself — `showFeedback` keeps one line per card, so a
second call would throw away the outcome they pressed for.

| Call site | Behaviour |
|---|---|
| `handleRefresh` | the refresh outcome and the warning are one sentence; level escalates `info` → `warning` |
| `handleRedeploy` | the outcome is decided in `try`/`catch` and **said once** in `finally`, after the reload has answered |
| the token path | announced through the change record (`reloadFailed: true`), **latched** so a persistently failing listing says it once per episode and not every 2 s |

`_withListingReload` **escalates a level and never lowers one**: an `error`
stays an error, because a stale list is not the worse of the two facts.

On the token path the token is **not advanced** over a failed reload — the lane
on screen is known-old and the next cycle must retry rather than wait for the
next change.

Still outside this rule: `_maybeRetryUnknownProfiles` and
`_maybeErrorEdgeRefresh` call `getProfiles()` directly rather than
`reloadProfiles()`. They are store-internal one-shots whose failure leaves the
previous lane standing and costs the operator nothing they were waiting on.

##### Control state × readiness, in prose (MUST 2)

`CONTROL_READINESS_TEXT` is a closed map over the **pair** — exactly the nine
combinations of `ControlState` (`router/config/runtimes_schema.py`) and
`ReadinessState` (`router/core/_observation.py`). A map over the pair and not
two maps, because the same readiness means opposite things under two control
states: `INDETERMINATE` under `CONTROLLED` is a **settled idle slot with
nothing to be ready**, the ordinary state of a stopped runtime, while under
`UNRESOLVED` it is the Router unable to say anything at all. Rendered as two
raw enums, `Refreshed: CONTROLLED / readiness INDETERMINATE` was being read as
a fault by the one person who has to act on it.

`fault` is a property of the pair too, and **exactly the three `UNRESOLVED`
pairs are faults**. The old level test (`control === 'CONTROLLED'`) also made
every `RECONCILING` pair a warning — an ordinary startup reported as a problem.

An unrecognised pair (including the store's pre-first-poll `UNKNOWN`) renders
the raw values and says it does not recognise them: fail loud, the same rule
the deploy axis follows. It is not marked a fault — not recognising a pair is a
fact about this UI, not about the scope.

##### Machine values leave the sentence and live in `title`

`showFeedback(slot, runtime, level, message, title)`. The sentence is for the
operator deciding what to do; the `title` is for the same operator quoting the
state to whoever owns the Router. `Redeploy converged [ACTIVATED / SYNCED]`
served neither.

| Message | Sentence | `title` |
|---|---|---|
| Refresh | the prose for the pair | `CONTROLLED / readiness INDETERMINATE` |
| Redeploy | the `DEPLOY_OUTCOMES` sentence, refusals and detail | `ACTIVATED / SYNCED` (leg / aggregate) |

**Exception, deliberate:** an *unrecognised* leg status keeps its raw value in
the sentence. There is no prose to replace it with, and fail-loud outranks
readability when the alternative is saying nothing. Refusal lines
(`vllm-a: REQUIRED_FIELD_NULL dtype`) also stay in the sentence — they name the
row and the column an operator has to go and fix.

The deploy axis separates `.deploy-state`, `.deploy-reason` and `.deploy-field`
with a **`·` text node**, not with CSS spacing: a selection copied out of the
page takes the characters and leaves the stylesheet behind, and
`NOT_DEPLOYED PROFILE_ABSENT_ON_DEVICE` pasted into a chat window is one value
where there are two.

**The stylesheet must not take it back.** `.deploy-sep` carried
`user-select: none`, which put the dot on screen and left it out of the
clipboard — visually identical to working, and the exact failure the text node
exists to prevent. The markup was under test and the stylesheet was not, so the
page passed its suite while the property it claimed was already gone. Two node
tests now read `runtime-launch.css` directly: one asserts `.deploy-sep` never
carries `user-select: none`, the other asserts that across all of `EC/ui` the
property is confined to click-to-toggle `summary` elements, where suppressing
selection is right because dragging to select would toggle the `<details>`.

**Invariant:** anything that carries information stays selectable. Only a
control affordance may refuse selection.

##### `DEPLOY_OUTCOMES` is fifteen members now

`PROFILE_COMPLETION_REQUIRED` joined `ClientSyncStatus`
(`EC/profiles/contracts.py`) in AP-7: the slice of `REFUSED` where every
refusal is "this column is NULL" but at least one column is **not** a per-host
fact, so "finish the row" is the advice and "provision the host" is not. It is
**degrading** (exit 2), so it renders as a **warning** and never an error — the
guard held, nothing was generated, nothing shipped, and the device keeps what
it had. Without the map entry the redeploy line rendered "Unrecognised
outcome".

##### The Active profile line (MUST 4, F152-21)

`activeProfileLabel(profileId, dto)` — **display name · full `container_image`**
(F152-28, PL ruling: `Qwen3.6-27B-NVFP4 (nvidia) · nvidia/vllm:26.07-py3`) —
and it is the *one* spelling: the first paint and the live repaint in
`updateLamps` both use it. The operator reads it to know whether a newer
container exists, so the full image reference is shown and the runtime word is
not repeated (it is in the runtime selector and the image name). The runtime's
internal build moves to the tooltip, `activeProfileTitle(dto)` →
`Runtime build: <runtime_version>`. `imageTag` is gone. Both DTO fields are
nullable, so every segment is admitted only as a non-empty trimmed string — **a
never-completed row drops the segment and never prints the word `null`.** An id
with no DTO behind it renders as the id; only a genuinely absent profile renders
`n/a`.

**Since BL-157 AP-4-pre the line shows the runtime RELEASE**, not the raw
image: **display name · `runtime_release`** (`gpt-oss-120b · vLLM 26.07-py3`;
a bare-digest row reads `… · release unknown (nvcr.io/nvidia/vllm@sha256:557747337846)`).
`runtime_release` is derived by EC/Router from the stored `container_image` and
always sent as a string; the UI never derives or guesses one. The full image
moves into the tooltip: `Image: <container_image> · Runtime build: <runtime_version>`.
An older Router that sends no `runtime_release` key gets the F152-28 line
(display · full image) unchanged. The heavy **start-list options**
(`profileOptionsHtml`) read `display name · release` too, so an operator can
see which image release each profile depends on before deleting an image;
Ollama options are unchanged.

##### The stale tab (MUST 7, F152-17)

`EC/ui` is static files served straight out of the executing root — a lane's
worktree, or production's sealed release (§Gotchas) — so in a lane an edit is live
at the next reload, and production changes at a release switch. Either way a tab
left open across one keeps running the **old**
scripts against the **new** backend, with nothing on screen saying so. Every
symptom of that reads as a backend fault.

**Mechanism.** `config.js` carries `uiBuild`. `checkBuildMarker()` re-fetches
`config.js` **uncached** (`cache: 'no-store'` plus a unique query, because the
front end's caching is not this check's to assume) and reads the marker out of
the **text** with a regex. It is never re-executed: `config.js` assigns
`window.GEPETTO_CONFIG`, and running a newer one would swap the live
configuration underneath a page already using it.

**Triggers:** Refresh · a profile-change token · the tab becoming visible
(`visibilitychange`, added in `activate` and removed in `deactivate`).

**Result:** a **latched, non-dismissable** notice (`#rtl-build-notice`) above
the cards — true of the whole page and of no particular client. Re-asserted
from `updateUI`, because `renderContent` rewrites the container's innerHTML.

**Silent on every failure** — a blocked fetch, a 404, a `config.js` older than
the marker, a body that does not match. Each means "this check has nothing to
say"; a check that read its own failure as a stale UI would cry wolf on every
offline blip.

**RELEASE DISCIPLINE — the marker is only as good as this.** It is written out
in full beside the value in `config.js`, and a contract test fails if that
prose disappears:

* **one marker for the whole `EC/ui` tree.** It says "this UI was rebuilt",
  never which file moved, so there is no per-file bookkeeping to forget;
* **bump it in the same commit as the change.** A commit that edits a panel and
  leaves the marker alone is a change no open tab can detect — precisely the
  failure this replaces. This is the one manual step, and the only way the
  mechanism fails silently;
* **the value is opaque and compared for equality only.** Date plus a serial is
  a convenience for humans reading a diff, not a format anything parses;
* **it must change, not merely grow.** A rollback to an older `EC/ui` is also a
  stale tab, and an equality test catches it while a comparison would not.

### ServiceHub — DOM Caching

Hides/shows panel wrappers instead of destroying DOM. ChatView skips `renderMessages()` on re-activation. State survives tab switches.

### Service Clients

| Client | Base URL | Purpose |
|--------|----------|---------|
| M2Client | `/m2` | Sole execution path (AD-3.2), unified profiles |
| HeavyClient | `/router` | Heavy status polling, legacy |
| RuntimeClient | `/router` | Profile/status DTOs (read-only), the opaque change token `GET /api/profiles/token`, and the one client-scoped control action, `POST /api/profiles/deploy` |
| RouterClient | `/router` | Health, legacy models |
| AccessClient | `/access` | Pending, sessions, workspace, client settings |

**No ES Modules.** Global scope via `<script>` tags. Mixin pattern: `Object.assign(Prototype, Mixin)`.

---

## Script Load Order (CRITICAL)

```html
<!-- 1. Config -->        config.js
<!-- 2. Services -->      api-client → router-client → heavy-client → m2-client → access-client → service-registry
<!-- 3. Hub -->           service-hub
<!-- 4. Views -->         chat-view-renderer → chat-view-worker → chat-view
<!-- 5. Panels -->        chat-panel → governance-panel → runtime-launch-renderer → runtime-launch-overrides → runtime-launch-panel
<!-- 6. Bootstrap -->     main.js
```

---

## Polling Intervals

| Interval | Target | Condition | File |
|----------|--------|-----------|------|
| 30s | Router + Access health | Always | `main.js` |
| 10s | Pending badge count | Always | `main.js` |
| 2s | Heavy + Ollama status **+ `GET /api/profiles/token`** | Document visible (NOT panel-scoped) | `runtime-status-store.js` `startPolling`, begun in `main.js` |
| 2s | Chat status (Heavy) | View active | `chat-view.js` |
| 2s | Governance pending | Panel active + tab visible | `governance-panel.js` |
| 30s | Governance sessions | Panel active | `governance-panel.js` |

**`/api/profiles` is on NO timer, deliberately.** The row above used to read
"RuntimeLaunch state / panel active / `runtime-launch-panel.js`", which was
wrong on all three counts: the loop is store-owned, starts at bootstrap and
runs whenever `document.visibilityState === 'visible'`, regardless of the
active panel. It carries heavy + ollama status and nothing else.

The profile lane is fetched on **bootstrap** (`hydrate`), **lazily** when a
consumer finds it empty (`ensureProfiles`), on two **one-shot error edges**, on
**Refresh** and on a completed **redeploy** (`reloadProfiles`), and — since
BL-152 AP-7 — **once per observed change of `GET /api/profiles/token`**. Since
BL-152 AP-4 each entry carries a deploy state derived from a bounded agent read
per device per request (F152-08), so putting that listing on a clock would turn
it into device polling nobody asked for. Adding a timer for it is a decision,
not a tweak.

**The token is the exception that proves the rule.** It is on the 2 s loop
because it costs **one Registry read and no device call**; it never returns a
listing, and the reload it can trigger is event-driven, not scheduled. Exactly
one `setInterval` exists in `runtime-status-store.js`, and a contract test
fails if a second appears or if `reloadProfiles` is ever reached from a timer.

---

## Global State

| Variable | Purpose | Set By |
|----------|---------|--------|
| `window.GEPETTO_CONFIG` | Service URLs, client ID, **`uiBuild` build marker** | `config.js` |
| `window.serviceHub` | Panel management | `main.js` |
| `window.lastAccessStatus` | `"online"` / `"offline"` | `main.js` |
| `window.updatePendingBadge` | Badge refresh callback | `main.js` |

---

## Invariants

- Script load order MUST follow `index.html` sequence
- Panel MUST implement: `id`, `title`, `init()`, `activate()`, `deactivate()`, `render()`
- Polling MUST stop in `deactivate()` (`clearInterval` + null), and every
  listener added in `activate()` MUST be removed there (the
  `visibilitychange` build-marker check is paired this way)
- `GET /api/profiles` MUST NOT be reached from any timer. The 2 s loop may
  carry `GET /api/profiles/token` — one Registry read, no device call — and a
  listing reload may be triggered by an observed change of it, never scheduled
- A `reloadProfiles()` that answers `false` MUST reach the operator, in the
  same message as whatever action prompted it (F152-22)
- All execution MUST go through M2Client.execute() (AD-3.2)
- Chat storage: only `{role, content}` — no telemetry (History-Sanitization)
- Heavy chat input MUST be gated by `state === 'READY'`
- `escapeHtml()` MUST be called on all user/API data before innerHTML
- RuntimeLaunch mixins MUST NOT cross-reference — only panel owns state
- RuntimeLaunch start transport MUST contain profile ID plus optional
  `kv_cache_budget` only
- RuntimeLaunch `kv_cache_budget` MUST be a ceiling-derived discrete selector;
  arbitrary numeric input is forbidden
- Effective launch, fixed CLI flags, container, environment, and volume truth
  MUST NOT be reconstructed or presented by RuntimeLaunch

---

## Gotchas

- **No ES Modules:** Global scope, `<script>` tags
- **No CSS Variables:** Colors hardcoded
- **No Responsive Design:** Fixed `max-width`
- **DOM Caching:** ServiceHub hides panels, doesn't destroy — memory trade-off for state preservation
- **M2Client is sole execution path:** UI never calls S2 or S5 directly for chat
- **HeavyClient still used** for status polling (not via M2)
- **RuntimeClient** is the typed DTO surface (`/router/api/profiles`,
  `/api/profiles/token`, `/api/heavy/status`, per-client status) plus
  `POST /api/profiles/deploy` — read-only except for that one client-scoped control
  action. There is still no per-profile write transport, and a contract test keeps it
  that way
- **⚠ A LANE'S `EC/ui` IS ITS LIVE UI; PRODUCTION SERVES THE SEALED RELEASE (BL-162/BL-168).**
  Caddy serves `root * "{$GEPETTO_UI_ROOT}"` (`EC/caddy/Caddyfile`), and the
  stack derives `GEPETTO_UI_ROOT` from `paths.ui_root` of the executing root
  (`EC/bootstrap/facts.py::_CADDY_ENV`; written into
  `<logs_dir>\bootstrap\panes\pane-caddy.ps1`):
  - **Production** (`D:\Gepetto_Prod\gepetto.cmd start`, port 8080):
    `GEPETTO_UI_ROOT = D:\Gepetto_Prod\releases\<tag>\Gepetto\EC\ui` — the
    release `current` points to (2026-10-16: `releases\v1.0.0`, read from
    `D:\Gepetto_State\log\bootstrap\panes\pane-caddy.ps1`). The release is
    sealed, so a production UI changes only with a new release (materialize →
    activate → restart); an edit in a worktree never reaches it.
  - **A dev lane** (`<lane root>\Gepetto\bin\gepetto.cmd start`; Lane 1 port
    18080): `GEPETTO_UI_ROOT = <lane root>\Gepetto\EC\ui`. With
    `Cache-Control: no-cache` on the handler, **a saved JS file is live at that
    lane's next browser reload** — no build, no deploy, no restart.

  The Router beside it is a long-running process and does **not** pick up
  backend edits the same way, so a lane UI saved here always has to tolerate the
  backend that is actually running, not the one in the tree. That asymmetry is
  why every DTO field this panel reads is treated as optional until the Router
  that serves it has been restarted.

  It is also why `config.js` carries a **build marker** (BL-152 AP-7, F152-17):
  the same property that makes a saved file live makes a tab left open across
  the save run stale scripts against a moved backend with nothing on screen
  saying so. See *The stale tab* above — and **bump `uiBuild` in the same
  commit** as any change under this directory, or no open tab can detect it.

---

## Directory Structure

```
Gepetto/EC/ui/
├── index.html                              # Script loader (strict order)
├── config.js                               # GEPETTO_CONFIG
├── css/
│   ├── base.css                            # Globals, header, tabs
│   ├── chat.css                            # Chat panel styles
│   ├── runtime-launch.css                  # Runtime cards, lamps, overrides
│   └── governance.css                      # Pending, sessions, workspace
├── js/
│   ├── main.js                             # Bootstrap, health polling
│   ├── service-hub.js                      # Panel registry, DOM caching
│   ├── services/
│   │   ├── api-client.js                   # Base HTTP client
│   │   ├── router-client.js                # Router API (health, models)
│   │   ├── heavy-client.js                 # Heavy lifecycle (load/stop), Ollama daemon, resolve-preview
│   │   ├── runtime-client.js               # Typed DTO surface (profiles, heavy status, client status)
│   │   ├── m2-client.js                    # M2 execute (AD-3.2)
│   │   ├── access-client.js                # Access ops
│   │   └── service-registry.js             # Config facade
│   └── panels/
│       ├── chat-panel.js                   # Chat orchestrator + storage
│       ├── chat-view.js                    # Unified chat view
│       ├── chat-view-renderer.js           # Rendering mixin
│       ├── chat-view-worker.js             # Worker result mixin
│       ├── governance-panel.js             # Pending, sessions, workspace, client settings
│       ├── runtime-launch-panel.js         # Runtime lifecycle orchestrator
│       ├── runtime-launch-renderer.js      # HTML generator mixin
│       └── runtime-launch-overrides.js     # Override state mixin
├── config/
│   └── runtime_specs.v0.json              # Layout for the sole kv_cache_budget control
└── Gepetto.ico
```

**Total:** ~21 files, ~5000 lines

---

## Smoke Test

```powershell
cd D:\Gepetto_Os
Gepetto\bin\gepetto.cmd start
```

| # | Test | Expected |
|---|------|----------|
| 1 | Open Workbench | All panels load, zero console errors |
| 2 | Chat | Send message via M2, response with telemetry |
| 3 | Tab switch | State preserved (DOM caching) |
| 4 | RuntimeLaunch | Runtime cards render, profile select works |
| 5 | Start/Stop lifecycle | Lamp transitions, exclusive enforcement |
| 6 | Governance | Pending requests, sessions, client settings |
| 7 | Pending badge | Shows count, click opens Governance |
