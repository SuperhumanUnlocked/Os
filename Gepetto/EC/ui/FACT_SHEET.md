# Gepetto Workbench UI — Fact Sheet

**Component:** Gepetto.EC.UI
**Fact Sheet Version:** v3.5.0
**Describes Code Version:** `faab39ce`
**Last Updated:** 2026-10-17
**Maintainer:** Mirko Kubin
**Status:** Active

---

## Architecture

### Panels

| Panel | ID | Views/Mixins | API Client |
|-------|----|--------------|------------|
| ChatPanel | `chat` | ChatView (+ Renderer mixin, Worker mixin) | M2Client, AccessClient; runtime status from the RuntimeStatusStore |
| GovernancePanel | `governance` | self-contained | AccessClient |
| RuntimeLaunchPanel | `runtime-launch` | Renderer mixin, Overrides mixin | HeavyClient, RuntimeClient, AccessClient; runtime status from the RuntimeStatusStore |

### ChatView — Unified

```
ChatPanel (lifecycle owner, storage)
  └── ChatView (single view for all runtimes)
        ├── ChatViewRenderer (mixin — DOM rendering, status bar, bubbles)
        └── ChatViewWorker (mixin — WorkerResult display, tool call logs)
```

- **All execution via M2Client.execute()** (AD-3.2) — UI does no routing.
- M2 picks the route from the active Registry row, not from anything the UI
  sends: an Ollama, non-worker-capable or paused instance goes to S2 chat; a
  worker-capable one goes to the S5 Worker, and is an error while S5 is
  offline (`M2/flow/execution_router.py::decide_route`, M2 FACT_SHEET).
- ChatView is a pure consumer of the hub's RuntimeStatusStore: it subscribes
  to snapshots and has no status poll of its own. Heavy send is gated on
  `state === 'READY'`.
- **Storage contract** (ChatPanel, `localStorage` key `gepetto.chat.unified`):
  each message is `{role, content, correlation_id?, kind?}` — `correlation_id`
  is the rehydrate dedupe key, `kind` the reload-stable render class; no
  telemetry. Capped at the last 200 messages on save (the last 50 when the
  storage quota is exceeded) (`chat-panel.js:125-134,218-236`).
- **Outgoing contract to M2** (ChatView `truncateHistory`, the only reducer):
  `messages` is `{role, content}` only — the per-message `correlation_id` and
  `kind` are stripped (the request's own top-level `correlationId` is a
  separate field) — at most the last 50 messages, then the oldest dropped
  until the content totals ≤100k chars or one message remains (a single
  message over 100k is still sent) (`chat-view.js:664-683`, called at `:583`).
- The M2 server forwards `messages` as received; it does not sanitize or
  truncate them (M2 FACT_SHEET), so these limits hold only for UI callers.
- **Max-tokens dropdown** (`#chat-max-tokens`): "Profile default" (empty value, selected on render), 2k, 4k, 8k, 16k. `ChatView._selectedMaxTokens()` is the one reader: "Profile default" and a hidden dropdown (shown only for worker-ready models) state **no** `max_tokens`, and `M2Client.execute` then omits the key. M2/S2 resolve request value > profile `default_max_tokens` > path fallback (M2 and Router FACT_SHEETs). An explicit, visible choice is sent.

### RuntimeLaunch — Mixin Architecture

```
RuntimeLaunchPanel (orchestrator, owns state)
  ├── RuntimeLaunchRenderer (mixin — HTML generators)
  └── RuntimeLaunchOverrides (mixin — override state + resolve preview)
```

`RuntimeControlGating` (`runtime-control-gating.js`) is the single source for
control enablement; the renderer and the panel both call it.

- Profile selection is the launch identity.
- `kv_cache_budget` is the only editable Heavy parameter and is rendered as
  a discrete selector. The first numeric option is the selected profile's
  read-only Registry `kv_cache_budget_ui_max`; subsequent options descend by
  0.1 without exceeding that ceiling, down to the Agent's minimum.
- The browser-local selection is an optional `gepetto.rtl.*` preference and
  PROCESS_START override. "Device Spec default" carries no override. Registry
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

#### Deploy axis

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
`DeployReason` members in `router/core/deploy_state.py`. A node contract test
(`runtime-launch-contract.test.js`) pins the map against a **written-out copy**
of those ten codes; it does not read the Python enum, so a backend member added
without updating that copy and the map is not caught by it. An unrecognised
code renders the **raw code** — never nothing, because the state nobody has
seen before is the one that must not be hidden.

**Start = `can_start` AND `deploy_state === 'DEPLOYED'`.** `can_start` keeps
its meaning exactly: it is the scope-global heavy-slot predicate and it stays
one. The deploy refusal is passed INTO `RuntimeControlGating.decide` as
`opts.deployRefused` (`isDeployRefused`, per card and selected profile; never
for Ollama), the same way `stale` and `busy` are, so both paint paths apply it
and neither can turn a `false` backend flag into an enabled button. It refuses
**Start only** — an unverified profile is exactly the one an operator most
needs to be able to Stop and Refresh.

**Tolerant of a Router that publishes no deploy axis.** A DTO with **no
`deploy_state` key** renders no badge and lets `can_start` alone decide. This
is a real case, not a theoretical one: a lane UI is live on reload while its
Router keeps running older code (§Gotchas). A present `null` is different: the
backend saying this row carries no deploy axis, which renders nothing and
refuses nothing either.

**A refused start says the codes.** `heavy-client.js::_errorFromResponse` keeps
an object `detail` on `error.refusal` (`.detail` stays the string, taking the
dict's own `message`), so `_commandFailureText` prints
`Start refused [NOT_DEPLOYED/PROFILE_ABSENT_ON_DEVICE]: …` — the closed values
the operator matches against the badge. Testing only for a string `detail`
would reduce the one refusal carrying machine-readable reasons to "Load
failed".

**Refresh reloads the profile lane** (`store.reloadProfiles()`) in addition to
`POST /api/heavy/refresh` and the preview renewal, so "Refresh is never stale"
covers the deploy axis too. It adds **no timer** — see §Polling.

#### Redeploy client bundle

**One control per client**, `btn-redeploy-${slot}`, in the accordion's existing
button row. Its id is **client-scoped** unlike its three neighbours, and that
is the contract rather than an inconsistency: the reconciler generates the
client's complete desired release and ships it as one immutable bundle — which
is how a profile deleted from the Registry actually leaves the device — so a
per-profile deploy does not exist and an id promising one would be a lie. It
is never rendered beside or inside a single profile entry.

**⚠ Safe only on a loopback-bound control surface.** Pressing this makes the
Router ship a bundle to a real device over ssh **with its own ambient identity
and no authentication**. It is safe only because `services.router.host` and
`services.caddy.host` are fixed to `127.0.0.1` by the typed config: any other
value is a `ConfigValidationError` (`Gepetto/config/models.py`). Authentication
of the Router control routes is open work (BL-107); until it exists, that
loopback constraint is what keeps this button unreachable from anything that
can open a socket to the host.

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
`DEPLOY_OUTCOMES` in `runtime-launch-renderer.js` maps exactly the fifteen
`ClientSyncStatus` members from `Gepetto/EC/profiles/contracts.py` (the eight
`deploy.ops` classes carried through verbatim, plus `UNBOUND`, `REFUSED`,
`PROVISIONING_REQUIRED`, `PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`,
`NOT_STATE_ROOT_REGISTRY` and `FAILED`). A node contract test pins the map
against a written-out copy of those fifteen; as with the reason codes, it does
not read the Python enum. The operator reads the **leg**, not the aggregate:
the aggregate says whether the run converged, the leg says what this device
did. Both closed values are quoted verbatim so they can be carried to whoever
owns the device, and `message` / `detail` / `refusals` are appended as the
reconciler's own words. An unrecognised status renders its **raw value**.

Exactly two leg statuses count as converged (`ACTIVATED`, `UNCHANGED`).
`ACTIVATION_UNVERIFIED` is deliberately not one of them: it says a mutation may
have happened and could not be confirmed, which is the one state that must
never be reported as either success or failure. Level (`_redeployLevel`): a
completed outcome is `info` when the response is `ok` and the leg converged,
otherwise `warning` — so the degrading classes (`PROVISIONING_REQUIRED`,
`PROFILE_COMPLETION_REQUIRED`, `NOT_PRODUCTION_ROOT`, …) never read as an
error: the guard held, nothing was generated, nothing shipped, and the device
keeps what it had. `error` is reserved for a request that produced no outcome
(below).

Transport failures are told apart by status: **409** busy, **503** binding
error (naming `deployment_targets.yaml`) or Router not ready, and **404/405** →
*"This Router does not offer redeploy yet"* (`RuntimeClient.deployClientBundle`
sets `.unsupported`), rendered at `info` rather than `error` because it means a
running Router older than the route, cured by a Router restart (see §Gotchas).

**Every completed outcome reloads the listing exactly once**, refusals
included — the operator is about to read the deploy badges and they must be
current. No timer.

The transport is `RuntimeClient.deployClientBundle`, not `HeavyClient`, because
`heavy-client.js::_errorFromResponse` is pinned to exactly three call sites by a
backend contract test (`EC/router/tests/test_runtime_launch_contract.py`). The
error shape is identical (`.status`, `.detail`, `.refusal`, plus
`.unsupported`), so the panel reads both the same way.

##### When the control signals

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

| state | When | The control |
|---|---|---|
| `blocked` | any `blocked` row | **disabled**; the hint names the row, its `field`, and that a redeploy will be REFUSED until it is completed |
| `needed` | any `needed` row, no blockers | **enabled**, `.btn-redeploy-needed`, hint naming the count and the profiles |
| `unknown` | any `unhelped` row, any unrecognised reason code, or **no row publishes a deploy axis at all** | **enabled**, no attention style; the hint names the rows that could not be checked, or says this Router does not report deploy state |
| `neutral` | **every** row is `settled` | **disabled**; the hint says the device already holds every profile and a redeploy would ship nothing |

**`neutral` is a positive finding, not the absence of one**, and that is why
`unknown` exists. Computing `neutral` as "no row asked for a redeploy" would
file `AGENT_UNREACHABLE` under *up to date* — the device never answered, so
whether it holds the bundle is precisely what nobody knows — and because
`neutral` **disables** the control, that would be a false statement with a
tooltip claiming the opposite. `unhelped` means a redeploy cannot *fix* the
problem; it never means there is nothing to fix. One unreadable row therefore
demotes the whole client to `unknown`, and a client reads as `neutral` only
when every single row is positively settled.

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

**A Router that publishes no axis:** no `deploy_state` key anywhere →
`unknown`, **offered**, hint "this Router does not report deploy state".
Folding that into `neutral` would disable the operator's only bundle remedy on
the very Router that cannot tell them whether they need it.

The signal recomputes in `updateButtonStates`, so it follows the profile lane
through every path that replaces it — Refresh, a completed redeploy outcome, a
profile change. **No timer.**

#### The change signal, the listing reload, and the stale tab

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
the backend's to change (`_profiles_token`).

| Answer | What the store does |
|---|---|
| first token ever seen | **baseline** — recorded, nothing announced. Otherwise every page load would report the whole Registry as newly adopted |
| same token | nothing |
| different token | `reloadProfiles()` **once**, diff the old lane against the new one, publish the change |
| any failure (404 from a Router without the route, timeout, empty or non-string token) | **silent**, and *not* read as "nothing changed". Behaviour is exactly what it is without the signal |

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

##### The announcement stays while the imbalance does

The change announcement is a **sticky notice** (`showFeedback(..., { sticky: true })`,
class `runtime-notice`), not an 8 s feedback line: it arrives when nobody is
looking. A Start/Refresh line (`runtime-feedback`) never replaces it.
`updateStickyNotices` runs on every repaint and removes it only when
`stickyNoticeShouldClear` holds: at least `FEEDBACK_LIFETIME_MS` (8 s) have
passed AND `profileImbalance(slot)` is false — the client's bundle signal is
`neutral` (every row positively DEPLOYED) and the last background listing
reload did not fail (`store.isProfileReloadFailing()`). The notice stays as
long as the imbalance persists.

##### The profile dropdown follows the listing

`renderContent` builds the selects only at activate / runtime switch, so on its
own a reload would reach `this.profiles` but not the dropdown — an adopted row
would not be selectable and a deleted one would stay selectable until a hard
reload. `updateProfileDropdowns` (from `updateUI`, before the deploy axis and
the buttons) rebuilds every heavy select from the current lane through the same
`profileOptionsHtml` the first paint uses, guarded by a signature so an
unchanged select is never rewritten. A selected row that left the listing is
replaced like `_initProfileSelections` chooses (lastSuccess, else first) and
previewed; the last row leaving shows "No profiles available", disabled.

##### No device preview for a row the device cannot hold

For a row with no Spec on the device the Agent's `/resolve` answers 404
("Profile not found: <id>"), which the Router maps into the preview's degraded
message — directly above the row's own badge that already says so.
`executeResolvePreview` therefore skips the device for `NOT_GENERATABLE` and
`NOT_DEPLOYED` rows (`isPreviewPointless`, `PREVIEW_WITHOUT_SPEC_STATES`): the
deploy axis already says what is wrong and what to do. `STALE` still has a
Spec and is previewed.

##### A failed listing reload is never silent

`reloadProfiles()` answers `false` when the fetch did not replace the lane.
Every caller says so **in the same message** as whatever the operator was told
about the action itself — `showFeedback` keeps one line per card, so a second
call would throw away the outcome they pressed for.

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

Outside this rule: `_maybeRetryUnknownProfiles` and `_maybeErrorEdgeRefresh`
call `getProfiles()` directly rather than `reloadProfiles()`. They are
store-internal one-shots whose failure leaves the previous lane standing and
costs the operator nothing they were waiting on.

##### Control state × readiness, in prose

`CONTROL_READINESS_TEXT` is a closed map over the **pair** — exactly the nine
combinations of `ControlState` (`router/config/runtimes_schema.py`) and
`ReadinessState` (`router/core/_observation.py`). A map over the pair and not
two maps, because the same readiness means opposite things under two control
states: `INDETERMINATE` under `CONTROLLED` is a **settled idle slot with
nothing to be ready**, the ordinary state of a stopped runtime, while under
`UNRESOLVED` it is the Router unable to say anything at all. Rendered as two
raw enums, `CONTROLLED / readiness INDETERMINATE` reads as a fault to the one
person who has to act on it.

`fault` is a property of the pair too, and **exactly the three `UNRESOLVED`
pairs are faults**. Every `RECONCILING` pair is not a fault: that is an
ordinary startup.

An unrecognised pair (including the store's pre-first-poll `UNKNOWN`) renders
the raw values and says it does not recognise them: fail loud, the same rule
the deploy axis follows. It is not marked a fault — not recognising a pair is a
fact about this UI, not about the scope.

##### Machine values leave the sentence and live in `title`

`showFeedback(slot, runtime, level, message, title)`. The sentence is for the
operator deciding what to do; the `title` is for the same operator quoting the
state to whoever owns the Router.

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

**The stylesheet must not take it back.** `.deploy-sep` with
`user-select: none` would put the dot on screen and leave it out of the
clipboard — visually identical to working, and the exact failure the text node
exists to prevent, invisible to a suite that tests only the markup. Two node
tests therefore read the CSS directly: one asserts `.deploy-sep` never carries
`user-select: none`, the other asserts that across all of `EC/ui` the property
is confined to click-to-toggle `summary` elements, where suppressing selection
is right because dragging to select would toggle the `<details>`.

**Invariant:** anything that carries information stays selectable. Only a
control affordance may refuse selection.

##### The Active profile line

`activeProfileLabel(profileId, dto)` — **display name · `runtime_release`**
(`gpt-oss-120b · vLLM 26.07-py3`; a bare-digest row reads
`… · release unknown (nvcr.io/nvidia/vllm@sha256:557747337846)`) — and it is
the *one* spelling: the first paint and the live repaint in `updateLamps` both
use it. `runtime_release` is derived by EC/Router from the stored
`container_image` and always sent as a string; the UI never derives or guesses
one. A Router that sends no `runtime_release` key gets **display name · full
`container_image`** instead. The tooltip, `activeProfileTitle(dto)`, is
`Image: <container_image> · Runtime build: <runtime_version>` (the `Image:`
part only when the line shows a release). Every segment is admitted only as a
non-empty trimmed string — **a never-completed row drops the segment and never
prints the word `null`.** An id with no DTO behind it renders as the id; only a
genuinely absent profile renders `n/a`.

The heavy **start-list options** (`profileOptionsHtml`) read `display name ·
release` too, so an operator can see which image release each profile depends
on before deleting an image; Ollama options show their display name (or id).

##### The stale tab

`EC/ui` is static files served straight out of the executing root — a lane's
worktree, or production's sealed release (§Gotchas) — so in a lane an edit is
live at the next reload, and production changes at a release switch. Either
way a tab left open across one keeps running the **old** scripts against the
**new** backend, with nothing on screen saying so. Every symptom of that reads
as a backend fault.

**Mechanism.** `config.js` carries `uiBuild`. `checkBuildMarker()` re-fetches
`config.js` **uncached** (`cache: 'no-store'` plus a unique query, because the
front end's caching is not this check's to assume) and reads the marker out of
the **text** with a regex. It is never re-executed: `config.js` assigns
`window.GEPETTO_CONFIG`, and running a newer one would swap the live
configuration underneath a page already using it.

**Triggers:** panel activation · Refresh · a profile-change token · the tab
becoming visible (`visibilitychange`, added in `activate` and removed in
`deactivate`).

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
* **bump it in the same commit as every change to a served UI artefact** (any
  file under `EC/ui/` the browser loads: HTML, JS, CSS, JSON, the icon). A
  commit that edits a panel and leaves the marker alone is a change no open tab
  can detect. This is the one manual step, and the only way the mechanism
  fails silently. A documentation-only change (`*.md`, such as this sheet) that
  leaves every served file unchanged needs no bump (master §4);
* **the value is opaque and compared for equality only.** Date plus a serial is
  a convenience for humans reading a diff, not a format anything parses;
* **it must change, not merely grow.** A rollback to an older `EC/ui` is also a
  stale tab, and an equality test catches it while a comparison would not.

### ServiceHub — DOM Caching

Hides/shows panel wrappers instead of destroying DOM. ChatView skips `renderMessages()` on re-activation. State survives tab switches. The hub owns exactly one RuntimeStatusStore (created in `main.js`), which the chat and runtime-launch panels consume.

### Service Clients

All clients talk to same-origin paths that Caddy proxies (`/m2`, `/router`, `/access`); the UI knows no service port.

| Client | Base URL | Purpose |
|--------|----------|---------|
| M2Client | `/m2` | Sole execution path (AD-3.2): `POST /execute`, result rehydration |
| HeavyClient | `/router` | Heavy lifecycle (`/api/heavy/load`, `/stop`, `/refresh`, `/resolve-preview`) and the Ollama lane (`/api/ollama/status`, `/models`, `/start`, `/stop`) |
| RuntimeClient | `/router` | Typed DTO surface: `GET /api/profiles`, `GET /api/heavy/status`, `GET /api/clients/{slot}/status`, the opaque change token `GET /api/profiles/token`, and the one client-scoped control action, `POST /api/profiles/deploy` |
| RouterClient | `/router` | Health (`GET /api/health`) |
| AccessClient | `/access` | Pending, sessions, workspace, client settings |

**No ES Modules.** Global scope via `<script>` tags. Mixin pattern: `Object.assign(Prototype, Mixin)`.

---

## Script Load Order (CRITICAL)

```html
<!-- 1. Config -->        config.js
<!-- 2. Services -->      api-client → router-client → heavy-client → runtime-client → m2-client → access-client → service-registry → runtime-status-store
<!-- 3. Hub -->           service-hub
<!-- 4. Views -->         chat-view-renderer → completion-contract-view → chat-view-worker → chat-view
<!-- 5. Panels -->        chat-panel → reconcile-pending → governance-panel → runtime-control-gating → runtime-launch-renderer → runtime-launch-overrides → runtime-launch-panel
<!-- 6. Bootstrap -->     main.js
```

The pure helpers load before their consumers: `completion-contract-view`
(`window.CompletionContractView`) before `chat-view-worker`,
`reconcile-pending` (`window.PendingReconcile`) before `governance-panel`,
`runtime-control-gating` (`window.RuntimeControlGating`) before the renderer
and the panel. `runtime-status-store` loads after the clients it consumes and
before the hub and `main.js` that wire it.

---

## Polling Intervals

| Interval | Target | Condition | File |
|----------|--------|-----------|------|
| 30s | Router + Access health | Always | `main.js` |
| 10s | Pending badge count | Always | `main.js` |
| 2s | Heavy + Ollama status **+ `GET /api/profiles/token`** | Document visible (NOT panel-scoped) | `runtime-status-store.js` `startPolling`, begun in `main.js` |
| 2s | Pending execute result (rehydrate after reload) | A pending send exists for the slot; single-flight, capped at 5 min | `chat-view.js` (`setTimeout` chain) |
| 2s | Governance pending | Panel active + tab visible | `governance-panel.js` |
| 30s | Governance sessions | Panel active | `governance-panel.js` |

ChatView has no status poll: it reads the store's snapshots.

**`/api/profiles` is on NO timer, deliberately.** The store's 2 s loop is
store-owned, starts at bootstrap and runs whenever
`document.visibilityState === 'visible'`, regardless of the active panel. It
carries heavy + ollama status and the change token, and nothing else.

The profile lane is fetched on **bootstrap** (`hydrate`), **lazily** when a
consumer finds it empty (`ensureProfiles`), on two **one-shot error edges**, on
**Refresh** and on a completed **redeploy** (`reloadProfiles`), and **once per
observed change of `GET /api/profiles/token`**. Each entry carries a deploy
state derived from a bounded agent read per device per request, so putting
that listing on a clock would turn it into device polling nobody asked for.
Adding a timer for it is a decision, not a tweak.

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
- Panel MUST implement: `id`, `title`, `init()`, `activate()`, `deactivate()`, `render()` (`ServiceHub` refuses a panel without them)
- Polling MUST stop in `deactivate()` (`clearInterval` + null), and every
  listener added in `activate()` MUST be removed there (the
  `visibilitychange` build-marker check is paired this way)
- `GET /api/profiles` MUST NOT be reached from any timer. The 2 s loop may
  carry `GET /api/profiles/token` — one Registry read, no device call — and a
  listing reload may be triggered by an observed change of it, never scheduled
- A `reloadProfiles()` that answers `false` MUST reach the operator, in the
  same message as whatever action prompted it
- All execution MUST go through M2Client.execute() (AD-3.2)
- Chat storage MUST hold only `{role, content, correlation_id?, kind?}` — no
  telemetry; the history sent to M2 MUST be `{role, content}` only, ≤50
  messages, reduced toward ≤100k chars by `truncateHistory`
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
- **No CSS Variables:** colors are hardcoded; no custom property is defined (the one `var(--link-color, #4a9eff)` in `chat.css` always takes its fallback)
- **No Responsive Design:** Fixed `max-width`
- **DOM Caching:** ServiceHub hides panels, doesn't destroy — memory trade-off for state preservation
- **M2Client is sole execution path:** UI never calls S2 or S5 directly for chat
- **Runtime status comes from the Router, not M2:** the store polls `GET /api/heavy/status` through RuntimeClient and the Ollama lane through HeavyClient
- **RuntimeClient** is the typed DTO surface (`/router/api/profiles`,
  `/api/profiles/token`, `/api/heavy/status`, per-client status) plus
  `POST /api/profiles/deploy` — read-only except for that one client-scoped control
  action. There is no per-profile write transport, and a contract test keeps it
  that way
- **⚠ A LANE'S `EC/ui` IS ITS LIVE UI; PRODUCTION SERVES THE SEALED RELEASE.**
  Caddy serves `root * "{$GEPETTO_UI_ROOT}"` with `Cache-Control: no-cache`
  (`EC/caddy/Caddyfile`), and the stack derives `GEPETTO_UI_ROOT` from
  `paths.ui_root` of the executing root (`EC/ui`, relative to its `Gepetto`
  directory; `EC/bootstrap/facts.py::_CADDY_ENV`; the value is visible in
  `<logs_dir>\bootstrap\panes\pane-caddy.ps1`):
  - **Production** (`D:\Gepetto_Prod\gepetto.cmd start`, port 8080):
    `GEPETTO_UI_ROOT = D:\Gepetto_Prod\releases\<tag>\Gepetto\EC\ui` — the
    release `current` points to. The release is sealed, so a production UI
    changes only with a new release (materialize → activate → restart); an edit
    in a worktree never reaches it.
  - **A dev lane** (`<lane root>\Gepetto\bin\gepetto.cmd start`; Lane 1 port
    18080, Lane 2 port 28080 — `Gepetto/config` FACT_SHEET):
    `GEPETTO_UI_ROOT = <lane root>\Gepetto\EC\ui`. With `Cache-Control:
    no-cache` on the handler, **a saved JS file is live at that lane's next
    browser reload** — no build, no deploy, no restart.

  The Router beside it is a long-running process and does **not** pick up
  backend edits the same way, so a lane UI saved here always has to tolerate the
  backend that is actually running, not the one in the tree. That asymmetry is
  why every DTO field this panel reads is treated as optional until the Router
  that serves it has been restarted.

  It is also why `config.js` carries a **build marker**: the same property that
  makes a saved file live makes a tab left open across the save run stale
  scripts against a moved backend with nothing on screen saying so. See *The
  stale tab* above — **bump `uiBuild` in the same commit** as any change to a
  served file under this directory, or no open tab can detect it.

---

## Directory Structure

```
Gepetto/EC/ui/
├── index.html                              # Script loader (strict order)
├── config.js                               # GEPETTO_CONFIG + uiBuild marker
├── FACT_SHEET.md                           # this sheet (not served to any page)
├── css/
│   ├── base.css                            # Globals, header, tabs
│   ├── chat.css                            # Chat panel styles
│   ├── runtime-launch.css                  # Runtime cards, lamps, overrides
│   └── governance.css                      # Pending, sessions, workspace
├── js/
│   ├── main.js                             # Bootstrap, health polling, store creation
│   ├── service-hub.js                      # Panel registry, DOM caching
│   ├── services/
│   │   ├── api-client.js                   # Base HTTP client
│   │   ├── router-client.js                # Router health
│   │   ├── heavy-client.js                 # Heavy lifecycle (load/stop/refresh), Ollama lane, resolve-preview
│   │   ├── runtime-client.js               # Typed DTO surface (profiles, token, heavy status, client status, deploy)
│   │   ├── runtime-status-store.js         # The one backend-fed snapshot store + 2 s poll
│   │   ├── m2-client.js                    # M2 execute (AD-3.2)
│   │   ├── access-client.js                # Access ops
│   │   └── service-registry.js             # Config facade
│   └── panels/
│       ├── chat-panel.js                   # Chat orchestrator + storage
│       ├── chat-view.js                    # Unified chat view
│       ├── chat-view-renderer.js           # Rendering mixin
│       ├── chat-view-worker.js             # Worker result mixin
│       ├── completion-contract-view.js     # Pure completion-contract render model
│       ├── governance-panel.js             # Pending, sessions, workspace, client settings
│       ├── reconcile-pending.js            # Pure pending-list reconcile helper
│       ├── runtime-control-gating.js       # Pure control gating (can_*, deploy, redeploy)
│       ├── runtime-launch-panel.js         # Runtime lifecycle orchestrator
│       ├── runtime-launch-renderer.js      # HTML generator mixin
│       ├── runtime-launch-overrides.js     # Override state mixin
│       └── *.test.js                       # node tests (4 files, not loaded by index.html)
├── config/
│   └── runtime_specs.v0.json              # Layout for the sole kv_cache_budget control
├── tests/
│   └── test_ui_external_consumer_ledger.py # pytest: every outside reader of UI bytes is declared
└── Gepetto.ico
```

**Total:** 28 served text files plus the icon (~11,300 lines), 4 node test files (~3,500 lines), 1 pytest file

---

## Verification

The four `js/panels/*.test.js` files (`completion-contract-view`,
`reconcile-pending`, `runtime-launch-contract`, `ui-behavior`) are the evidence of
the product proof ids `EC.ui.completion`, `EC.ui.pending`, `EC.ui.runtime` and
`EC.ui.behavior` (which roles a gate requires of them is DevInfra's decision), run
with `node --test <file>`.

`tests/test_ui_external_consumer_ledger.py` is the third member every `ec_ui.*`
Family carries (with `EC/router/tests/test_runtime_launch_contract.py` on
`runtime` and `behavior`). It `git grep`s `Gepetto/` and `tools/` for anything
that names UI bytes (`GEPETTO_UI_ROOT`, `EC/ui`, `runtime-launch-renderer.js`,
`runtime_specs.v0.json`, `/ "ui"`) and requires every hit outside this folder to
be in its ledger with a disposition (`WIRING`, `ORACLE`, `KEEP`, `NOT_MATERIAL`)
and a reason: such a file reads the UI without importing it, so no import map
selects its tests on a UI change. A new hit is red until it is ledgered. Run it
with `python -m pytest Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py`;
the folder's pytest files belong to `ec_ui.residual_tests` (the EC.UI owner
sweep), so a Python test added here is owned the day it lands.

## Smoke Test

```powershell
cd <lane root>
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
