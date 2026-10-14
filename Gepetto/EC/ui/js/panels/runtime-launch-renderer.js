// GUARDRAILS: No state mutation here. All render methods are pure HTML generators.
// Access panel state via `this` (bound to RuntimeLaunchPanel instance at runtime).
//
// Top-level structure is one accordion per client slot, not one card per
// runtime. Inside each accordion the operator picks a runtime, then a profile,
// then params. All DOM ids carry a `${slot}-` prefix so multi-slot rendering
// can never alias.

// THE next operator action is keyed on the REASON
// CODE, never on the state — the state says how much is known, the reason says
// what to do about it, and two reasons under one state can need opposite
// actions. `UNVERIFIED / AGENT_UNREACHABLE` is a device that may be back in a
// minute; `UNVERIFIED / AGENT_TOO_OLD` is a Device Agent that will never
// answer until somebody deploys a new one. A state-keyed map would give both
// the same sentence and the operator would wait for one of them forever.
//
// CLOSED SET. These are exactly the ten members of `DeployReason` in
// `Gepetto/EC/router/core/deploy_state.py`; `ui-behavior.test.js` fails if the
// two ever differ. Listed literally rather than derived, because a UI that
// invented an action for a code it had never seen would be guessing at the one
// moment the operator needs to be told the truth.
//
// `bundle` is what the CLIENT-BUNDLE control makes of this reason, and
// it lives HERE rather than in a second table on purpose: a separate list of
// "codes that need a redeploy" would be a second answer to a question this map
// already answers, and the two would drift the first time a reason moved. One
// map, one classification per code, and a test that fails on an unclassified
// one.
//
//   needed    a redeploy of this client's bundle fixes it
//   blocked   a redeploy would be REFUSED until a Registry row is completed;
//             the reconciler ships all-or-nothing, so one unbuildable row of
//             the client stops the whole bundle (`EC/profiles/reconcile.py`).
//             Takes precedence over `needed`: offering redeploy as the remedy
//             while it is guaranteed to refuse is worse than saying nothing
//   unhelped  real, and a redeploy cannot touch it. Never signalled on the
//             control — the operator's next action is elsewhere, and an
//             attention badge here would send them to the wrong place
//   settled   nothing to do
const DEPLOY_REASON_ACTIONS = {
  // --- NOT_GENERATABLE: nothing was ever sent, and none could be ----------
  REGISTRY_ROW_NOT_GENERATABLE: {
    text: 'Complete the Registry row',
    detail: 'The row cannot produce a device Spec.',
    naming: 'field',
    bundle: 'blocked',
  },
  PROFILE_NOT_PROJECTABLE: {
    text: 'Complete the Registry row',
    detail: 'The Router cannot project this row.',
    naming: 'field',
    bundle: 'blocked',
  },
  // --- UNVERIFIED: the Router cannot say. Never read as absence -----------
  CLIENT_UNBOUND: {
    text: 'Bind the client to a device',
    detail: 'This profile names no client, so no device owes it anything.',
    bundle: 'unhelped',
  },
  AGENT_UNREACHABLE: {
    text: 'Check the device and its agent',
    detail: 'The device did not answer in time. Transient — try Refresh.',
    bundle: 'unhelped',
  },
  AGENT_TOO_OLD: {
    text: 'Update the Device Agent',
    detail: 'This agent predates 1.0.10 and serves no profile inventory.',
    bundle: 'unhelped',
  },
  REVISION_NOT_REPORTED: {
    text: 'Redeploy the client bundle',
    detail: 'The device holds this profile but cannot say which version.',
    bundle: 'needed',
  },
  AGENT_INVENTORY_INCOMPLETE: {
    text: 'Inspect the device Specs',
    detail: 'The device could not account for everything it holds, '
      + 'so its silence about this profile means nothing.',
    bundle: 'unhelped',
  },
  // --- NOT_DEPLOYED / STALE: the device answered, and the answer is no ----
  PROFILE_ABSENT_ON_DEVICE: {
    text: 'Redeploy the client bundle',
    detail: 'The device answered completely and does not have this profile.',
    bundle: 'needed',
  },
  REVISION_MISMATCH: {
    text: 'Redeploy the client bundle',
    detail: 'The device holds a different version than the Registry describes.',
    bundle: 'needed',
  },
  // --- DEPLOYED: nothing to do, and saying so is the point ----------------
  REVISION_MATCHES: {
    text: '',
    detail: 'The device holds exactly the version the Registry describes.',
    bundle: 'settled',
  },
};

// How ONE client's leg of a bundle reconcile ended, in the
// reconciler's own words. Exactly the fourteen members of `ClientSyncStatus`
// in `Gepetto/EC/profiles/contracts.py`; `runtime-launch-contract.test.js`
// fails if the two differ.
//
// The operator reads the LEG, not the aggregate: the aggregate says whether
// the run as a whole converged, the leg says what this device did. Rendered
// from these closed values and never by parsing `message` — a UI that matched
// on prose would break the first time somebody improved a sentence.
//
// `converged` marks the two that mean the device now holds what the Registry
// describes. `ACTIVATION_UNVERIFIED` is deliberately NOT one of them: it says
// a mutation may have happened and could not be confirmed, which is the one
// state that must never be reported as either success or failure.
const DEPLOY_OUTCOMES = {
  // --- the device converged ------------------------------------------------
  ACTIVATED: { converged: true, text: 'Bundle activated on the device.' },
  UNCHANGED: { converged: true, text: 'The device already held this bundle. Nothing was shipped.' },
  // --- a mutation that could not be confirmed ------------------------------
  ACTIVATION_UNVERIFIED: {
    converged: false,
    text: 'The bundle was sent but activation could not be confirmed. Check the device before retrying.',
  },
  // --- no remote call was made ---------------------------------------------
  UNBOUND: { converged: false, text: 'This client has no deployment binding, so no device owes it anything.' },
  REFUSED: { converged: false, text: 'The release did not generate. Complete the Registry rows it names.' },
  PROVISIONING_REQUIRED: { converged: false, text: 'The release needs host provisioning before it can be built.' },
  // The narrow slice of REFUSED where every
  // refusal is still only "this column is NULL" but at least one of those
  // columns is NOT a per-host fact — so "provision the host" is the wrong
  // advice and "finish the row" is the right one. A row staged by
  // `add-instance` and not yet completed is in this state by construction.
  //
  // Read as a WARNING, never an error, and `_redeployLevel` gives it one
  // because it is not converged: the guard HELD. Nothing was generated,
  // nothing was shipped, and the device keeps exactly what it had — which is
  // the half of the sentence that stops an operator reading this as an outage.
  PROFILE_COMPLETION_REQUIRED: {
    converged: false,
    text: 'A Registry row is not finished. Complete the columns it names; '
      + 'nothing was shipped and the device keeps what it has.',
  },
  NOT_PRODUCTION_ROOT: {
    converged: false,
    text: 'Refused: this host does not run from a production release root.',
  },
  NOT_STATE_ROOT_REGISTRY: {
    converged: false,
    text: 'Refused: these rows are not the Registry of the active state root.',
  },
  DEPLOY_IN_PROGRESS: { converged: false, text: 'Another deploy already holds this device. Try again when it finishes.' },
  // --- the remote call was made and did not succeed ------------------------
  UNREACHABLE: { converged: false, text: 'The device did not answer. Check the device and its agent.' },
  DEPLOYMENT_BUSY: { converged: false, text: 'The device is busy with another deployment.' },
  INVALID_RELEASE_ROLLED_BACK: {
    converged: false,
    text: 'The release was invalid and the device was rolled back to the previous one.',
  },
  ROLLBACK_FAILED: {
    converged: false,
    text: 'The release was invalid AND the rollback failed. The device needs an operator.',
  },
  FAILED: { converged: false, text: 'The deploy failed. The detail below is the reconciler’s own.' },
};

// The two control-axis enums, TOGETHER, in operator prose.
//
// Why a map over the PAIR and not two maps. `control_state` says whether this
// Router knows what it controls; `readiness` says whether the workload can
// serve. They are independent axes (`router/core/_observation.py`), and the
// same readiness means opposite things under two control states: INDETERMINATE
// under CONTROLLED is a settled idle slot with nothing to be ready — the
// ORDINARY state of a stopped runtime — while INDETERMINATE under UNRESOLVED
// is the Router unable to say anything at all. Rendering them as two
// independent sentences is how `Refreshed: CONTROLLED / readiness
// INDETERMINATE` came to read as a fault to the one operator who has to act on
// it (`router/FACT_SHEET.md`, BL-152 AP-7 WO-7-A §9).
//
// CLOSED SET: exactly the nine pairs of `ControlState` (RECONCILING,
// CONTROLLED, UNRESOLVED — `router/config/runtimes_schema.py`) and
// `ReadinessState` (READY, NOT_READY, INDETERMINATE —
// `router/core/_observation.py`). `runtime-launch-contract.test.js` fails if
// either enum grows a member this map does not carry.
//
// `fault` is what the FEEDBACK LEVEL reads, and it is a property of the pair
// for the same reason the sentence is. Only the pairs where the Router cannot
// vouch for the scope are faults; a slot that is simply not running is not one.
//
// UNKNOWN is deliberately NOT a member. It is the store's pre-first-poll
// placeholder, not a backend value, and `controlReadinessText` answers for it
// (and for anything unrecognised) without this map having to pretend it is an
// enum member.
const CONTROL_READINESS_TEXT = {
  // --- RECONCILING: startup reconciliation has not concluded ---------------
  'RECONCILING/READY': {
    fault: false,
    text: 'Startup reconciliation is still running; a runtime is already serving.',
  },
  'RECONCILING/NOT_READY': {
    fault: false,
    text: 'Startup reconciliation is still running; nothing is serving yet.',
  },
  'RECONCILING/INDETERMINATE': {
    fault: false,
    text: 'Startup reconciliation is still running; readiness is not established yet.',
  },
  // --- CONTROLLED: the scope was fully resolved ----------------------------
  'CONTROLLED/READY': {
    fault: false,
    text: 'The scope is resolved and the runtime is serving.',
  },
  'CONTROLLED/NOT_READY': {
    fault: false,
    text: 'The scope is resolved; the runtime is attached but not serving yet.',
  },
  'CONTROLLED/INDETERMINATE': {
    // THE ONE THIS MAP EXISTS FOR. A settled idle slot reads exactly this, and
    // it is the ordinary state of a stopped runtime: the scope is known, and
    // there is nothing running to be ready or not.
    fault: false,
    text: 'The scope is resolved and idle — nothing is running, so there is '
      + 'nothing to be ready. Normal for a stopped slot.',
  },
  // --- UNRESOLVED: the scope could not be resolved -------------------------
  'UNRESOLVED/READY': {
    fault: true,
    text: 'A runtime is serving, but the scope could not be resolved — the '
      + 'Router cannot vouch for what else is on the device. Refresh to re-observe.',
  },
  'UNRESOLVED/NOT_READY': {
    fault: true,
    text: 'The scope could not be resolved and nothing is serving. Refresh to '
      + 're-observe; Start stays refused until it resolves.',
  },
  'UNRESOLVED/INDETERMINATE': {
    fault: true,
    text: 'The scope could not be resolved and readiness is unknown. Refresh to '
      + 're-observe; Start stays refused until it resolves.',
  },
};

//: Between `.deploy-state`, `.deploy-reason` and `.deploy-field`. A real text:
// node, so it is part of what an operator copies out of the page —
//: CSS spacing is invisible to the clipboard.
const DEPLOY_PART_SEPARATOR = ' <span class="deploy-sep">·</span> ';

const RuntimeLaunchRenderer = {

  //: Exposed on the mixin so the panel and the node suites read ONE map.
  DEPLOY_REASON_ACTIONS,
  DEPLOY_OUTCOMES,
  CONTROL_READINESS_TEXT,

  /**
   * Operator prose for one (control_state, readiness) pair.
   *
   * Returns `{fault, text, raw}`. `raw` is the two enum values as the backend
   * sent them, kept so a caller can put them in a `title` — they are what an
   * operator quotes to whoever owns the Router, and losing them to make a
   * sentence readable would trade one audience for the other.
   *
   * An unrecognised pair — including the store's pre-first-poll UNKNOWN —
   * renders the raw values and says it does not recognise them. FAIL LOUD, the
   * same rule the deploy axis follows: a pair nobody has seen before is
   * precisely the one that must not be smoothed into a reassuring sentence.
   * It is not marked a fault, because not recognising a pair is a fact about
   * this UI, not about the scope.
   */
  controlReadinessText(control, readiness) {
    const c = control ? String(control) : 'UNKNOWN';
    const r = readiness ? String(readiness) : 'UNKNOWN';
    const raw = `${c} / readiness ${r}`;
    const entry = Object.prototype.hasOwnProperty.call(CONTROL_READINESS_TEXT, `${c}/${r}`)
      ? CONTROL_READINESS_TEXT[`${c}/${r}`]
      : null;
    if (!entry) {
      return { fault: false, raw, text: `Control state not recognised by this UI: ${raw}.` };
    }
    return { fault: entry.fault, raw, text: entry.text };
  },

  renderContent() {
    const container = document.getElementById('runtime-launch-container');
    if (!container || !this.specs) return;

    if (this._clientSlots.length === 0) {
      container.innerHTML = `
        <div class="runtime-launch-content">
          <p class="empty-text">No bound clients</p>
        </div>
      `;
      return;
    }

    const accordions = this._clientSlots
      .map(slot => this.renderClientAccordion(slot))
      .join('');

    container.innerHTML = `
      <div class="runtime-launch-content">
        <div class="runtime-cards">
          ${accordions}
        </div>
      </div>
    `;
  },

  /**
   * One accordion per client slot. The summary carries the lamp +
   * dynamic title (e.g. "I2 Spark · 🟢 vLLM · Llama-3.1-70B").
   * Buttons live as siblings of <details> inside the .runtime-card
   * wrapper so they (a) remain visible when the accordion is closed
   * and (b) keep the existing CSS positioning.
   */
  renderClientAccordion(slotEntry) {
    const slot = slotEntry.slot_id;
    const displayName = slotEntry.display_name || slot;
    const prefix = this.toSlotPrefix(slot);
    const initialTitle = `${prefix} ${displayName}`;

    // Open by default unless explicitly closed before (store-owned preference).
    const isOpen = this.store ? this.store.getAccordionOpen(slot) : true;

    // Lamp tracks the currently effective runtime's state (store snapshot).
    const rt = this.store ? this.store.getEffectiveRuntime(slot) : 'vllm';
    const state = this.store ? this.store.getRuntimeState(slot, rt) : { state: 'OFF' };
    const lampClass = this.getLampClass(state.state);
    const recovery = state.state === 'UNKNOWN_RUNNING_PROFILE';

    const buttonsSection = this.renderButtons(slot, rt, state.state);
    const runtimeSelector = this.renderRuntimeSelector(slot);
    const runtimeBody = this.renderRuntimeBody(slot, rt);

    return `
      <div class="runtime-card${recovery ? ' recovery-unknown' : ''}" data-slot="${slot}">
        ${buttonsSection}
        <details class="runtime-card-details"
                 id="rtl-accordion-${slot}"
                 ${isOpen ? 'open' : ''}>
          <summary class="runtime-header">
            <span class="runtime-lamp ${lampClass}"></span>
            <span class="runtime-name" id="rtl-title-${slot}">${this.escapeHtml(initialTitle)}</span>
          </summary>
          <div class="runtime-card-body">
            ${runtimeSelector}
            ${runtimeBody}
          </div>
        </details>
      </div>
    `;
  },

  /**
   * Runtime dropdown — three options, fixed list (RUNTIME_OPTIONS).
   * Will be replaced with a DTO-driven list per slot.
   */
  renderRuntimeSelector(slot) {
    const selected = this.store ? this.store.getEffectiveRuntime(slot) : 'vllm';
    const labels = { vllm: 'vLLM', tensorrt: 'TensorRT', ollama: 'Ollama' };
    const options = RUNTIME_OPTIONS.map(rt => {
      const sel = rt === selected ? 'selected' : '';
      return `<option value="${rt}" ${sel}>${labels[rt]}</option>`;
    }).join('');

    return `
      <div class="runtime-selector">
        <label for="runtime-select-${slot}">Runtime:</label>
        <select id="runtime-select-${slot}" data-slot="${slot}">
          ${options}
        </select>
      </div>
    `;
  },

  /**
   * Body of a slot's accordion: profile dropdown, params (vllm/tensorrt
   * only), Ollama info (ollama only), and buttons.
   * The DOM is rebuilt whenever the runtime selector changes — the
   * accordion's open/closed state is preserved by the surrounding
   * <details> element.
   */
  renderRuntimeBody(slot, runtimeId) {
    const runtimeSpec = this.specs.runtimes.find(r => r.id === runtimeId);
    if (!runtimeSpec) {
      return `<p class="empty-text">Runtime "${this.escapeHtml(runtimeId)}" not in specs</p>`;
    }

    const isOllama = runtimeId === 'ollama';
    const state = this.store ? this.store.getRuntimeState(slot, runtimeId) : { state: 'OFF' };

    const activeDto = state.profile
      ? this.profiles.find(p => p.profile_id === state.profile)
      : null;
    const activeLabel = this.activeProfileLabel(state.profile, activeDto);

    // Buttons are rendered by renderClientAccordion as siblings of
    // <details>, not inside the body. The body carries content that
    // collapses with the accordion.
    const profileSection = this.renderProfileDropdown(slot, runtimeId);
    const infoSection = isOllama ? this.renderOllamaInfo(runtimeSpec) : '';
    const groups = (runtimeSpec.groups || [])
      .map(g => this.renderParamGroup(slot, runtimeId, g))
      .join('');
    const warningsSection = this.renderWarnings(slot, runtimeId);

    return `
      <div class="runtime-body" data-runtime="${runtimeId}">
        ${profileSection}
        ${isOllama ? '' : this.renderDeployAxis(slot, runtimeId)}
        <div class="runtime-profile">
          Active Profile: <span class="profile-value" title="${this.escapeHtml(this.activeProfileTitle(activeDto))}">${this.escapeHtml(activeLabel)}</span>
        </div>
        <div class="runtime-state-display">
          <span class="state-text"></span>
        </div>
        ${isOllama ? '' : this.renderControlAxis(slot, runtimeId)}
        ${infoSection}
        <div class="runtime-params">
          ${groups}
          ${warningsSection}
        </div>
      </div>
    `;
  },

  /**
   * The "Active profile" line: display name · full container image.
   *
   * PURE, and the ONE spelling of this line. The first paint used the display
   * name while the live repaint wrote the raw `profile_id`, so the same slot
   * said two different things depending on whether a snapshot had landed yet.
   * Both go through here now.
   *
   * WHY THE IMAGE (F152-28, PL ruling 2026-09-21). The operator reads this
   * line to know whether a newer container exists to update to, and that is
   * the full `container_image` reference (`nvidia/vllm:26.07-py3`), not the
   * runtime's internal build. The runtime word is not repeated: it is already
   * in the runtime selector and in the image name. The internal build moves
   * to the tooltip (`activeProfileTitle`).
   *
   * NEVER A BARE `null` OR `undefined`. Every segment is admitted only as a
   * non-empty trimmed string, so a DTO whose `runtime_version` is null (a
   * never-completed row — `dtos/ui/runtime.py`) drops the segment instead of
   * printing the word. An id with no DTO behind it renders as the id: that is
   * still true, and inventing "n/a" over a real id would be worse.
   */
  activeProfileLabel(profileId, dto) {
    const id = profileId === null || profileId === undefined ? '' : String(profileId).trim();
    // The store's own placeholder for "the lane has not answered yet". It is
    // already a sentence to the operator; decorating it would be noise.
    if (id === '(loading...)') return id;
    if (!id) return 'n/a';
    if (!dto) return id;

    const clean = (value) => (value === null || value === undefined ? '' : String(value).trim());
    const parts = [clean(dto.model_display_name) || id];
    // BL-157 AP-4-pre: the RELEASE the Router derives from the stored image
    // (`runtime_release`, e.g. "vLLM 26.09-py3", or "release unknown (...)"
    // for a bare digest). An older Router sends no such key; the line then
    // falls back to the full image reference it showed before (F152-28), so
    // it never guesses a release. The full reference stays in the tooltip.
    const release = clean(dto.runtime_release);
    const image = clean(dto.container_image);
    if (release) parts.push(release);
    else if (image) parts.push(image);
    return parts.join(' · ');
  },

  /**
   * The Active profile line's tooltip: the runtime's internal build, or ''.
   * PURE. Never a bare `null` -- a never-completed row has no build.
   */
  activeProfileTitle(dto) {
    const clean = (value) => (value === null || value === undefined ? '' : String(value).trim());
    const build = dto ? clean(dto.runtime_version) : '';
    // The full image reference joins the tooltip once the line shows the
    // release (BL-157 AP-4-pre): the digest is what docker actually runs.
    const image = dto && clean(dto.runtime_release) ? clean(dto.container_image) : '';
    return [image ? `Image: ${image}` : '', build ? `Runtime build: ${build}` : '']
      .filter(Boolean).join(' · ');
  },

  //: The bundle control's base purpose, always said first.
  REDEPLOY_BASE_TITLE: "Ship this client's whole profile bundle to its device",

  /**
   * Class list for the bundle control.
   *
   * The signal is carried by the CONTROL, never by status text: the button row
   * is a sibling of `<details>` and stays visible when the accordion is
   * collapsed, so styling it is what makes the need visible without adding a
   * readout the layout fences forbid.
   */
  redeployClass(slot) {
    const signal = this.classifyBundleSignal(slot);
    return signal.state === 'needed'
      ? 'btn-redeploy btn-redeploy-needed'
      : 'btn-redeploy';
  },

  /** Tooltip for the bundle control: purpose, then what this client needs. */
  redeployTitle(slot) {
    const signal = this.classifyBundleSignal(slot);
    return signal.hint
      ? `${this.REDEPLOY_BASE_TITLE}. ${signal.hint}`
      : this.REDEPLOY_BASE_TITLE;
  },

  /**
   * What the client-bundle control should say about THIS client.
   *
   * Reads every profile of the client — not the selected one — because the
   * bundle is every profile the client owns and ships all-or-nothing.
   *
   * Derived entirely from `DEPLOY_REASON_ACTIONS[...].bundle`. There is no
   * second list of "codes that mean redeploy": a code's classification is a
   * property of the code, so it lives with the code.
   *
   * PRECEDENCE: `blocked` beats `needed`, always. If any row of the client
   * cannot be generated, the reconciler makes NO remote call and the device
   * keeps exactly what it has (`EC/profiles/reconcile.py`) — so a redeploy is
   * guaranteed to refuse, and dressing the control in attention colours would
   * send the operator to press a button that cannot help. What already runs on
   * the device keeps running; only changes are held up until the row is fixed.
   *
   * BL-152 AP-7 MUST 1 added the FOURTH state, `unknown`, and it is the reason
   * the control can now be refused at all. Before AP-7 every answer this
   * function could not make was spelled `neutral`, which the control read as
   * "nothing to do" — fine while `neutral` only styled a button, and a lie the
   * moment it DISABLES one. Two situations were hiding in there:
   *
   *   neutral   EVERY row is positively settled — the device answered and
   *             named the revision the Registry describes. A press ships
   *             nothing, and the control now says so instead of offering it
   *   unknown   the workbench cannot conclude. Three ways in, one meaning:
   *             no row publishes a deploy axis at all (a Router older than
   *             AP-4a, or a client with no readable profiles); a row carries
   *             a reason code classified `unhelped`; or a row carries a code
   *             this UI has never seen
   *
   * `neutral` IS A POSITIVE FINDING, NOT THE ABSENCE OF ONE, and that is the
   * whole correction. Reading it as "no row asked for a redeploy" would file
   * `AGENT_UNREACHABLE` under "up to date": the device never answered, so
   * whether it holds the bundle is precisely what nobody knows — and the
   * control would have disabled itself with a tooltip claiming the opposite.
   * `unhelped` means a redeploy cannot FIX the problem; it never meant there
   * was nothing to fix.
   *
   * A row whose `deploy_state` is present but `null` is evidence of nothing
   * either way: the backend is saying that row carries no deploy axis, which
   * is not a statement about a device.
   *
   * @returns {{state: 'blocked'|'needed'|'neutral'|'unknown', count: number,
   *            blockers: Array<{profile_id: string, field: string}>,
   *            hint: string}}
   */
  classifyBundleSignal(slot) {
    const mine = (this.profiles || []).filter(p => p && p.client_id === slot);
    const needed = [];
    const blockers = [];
    //: Rows the device positively accounted for. The ONLY evidence that can:
    // justify calling the bundle up to date.
    let settled = 0;
    //: Rows this UI cannot conclude anything about, and the reason codes that:
    // made them so. Two sources, one meaning: a code classified `unhelped`:
    // (the Router could not tell, or the remedy is elsewhere) and a code this:
    // UI has never seen. Both mean the same to this control -- not settled,
    //: not actionable -- and folding them together is what stops "no row asked:
    // for a redeploy" being mistaken for "every row is where it should be".
    const unreadable = [];

    for (const dto of mine) {
      // A Router older than AP-4a sends no such key. Nothing to say.
      if (!dto || !('deploy_state' in dto)) continue;
      // Present but null: the backend says this row carries no deploy axis.
      // An answer, and not one about a device, so it is not evidence either.
      if (dto.deploy_state === null || dto.deploy_state === undefined) continue;

      const code = dto.deploy_reason && dto.deploy_reason.code
        ? String(dto.deploy_reason.code)
        : '';
      const entry = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
        ? DEPLOY_REASON_ACTIONS[code]
        : null;

      // An unrecognised code is never signalled ON: this control claims to know
      // the remedy, and for a code the UI has never seen it does not. It is
      // still COUNTED, as unreadable -- the deploy axis shows it verbatim,
      // and pretending it was not there would let one unknown row make
      // a half-checked client read as fully checked.
      if (!entry) {
        unreadable.push({ profile_id: dto.profile_id, code: code || '(no reason)' });
        continue;
      }

      if (entry.bundle === 'blocked') {
        blockers.push({
          profile_id: dto.profile_id,
          field: (dto.deploy_reason && dto.deploy_reason.field) || '',
        });
      } else if (entry.bundle === 'needed') {
        needed.push(dto.profile_id);
      } else if (entry.bundle === 'settled') {
        settled += 1;
      } else {
        // `unhelped`. Real, and a redeploy cannot fix it -- but "cannot fix it"
        // is NOT "nothing to fix". AGENT_UNREACHABLE means the device never
        // answered, so whether it holds this profile is exactly what nobody
        // knows, and calling that bundle up to date would be the UI inventing
        // the answer the Router refused to give.
        unreadable.push({ profile_id: dto.profile_id, code });
      }
    }

    if (blockers.length) {
      const named = blockers
        .map(b => (b.field ? `${b.profile_id} (${b.field})` : b.profile_id))
        .join(', ');
      return {
        state: 'blocked',
        count: blockers.length,
        blockers,
        hint: `A redeploy will be REFUSED until ${
          blockers.length === 1 ? 'this row is' : 'these rows are'
        } completed: ${named}. The bundle ships all or nothing, so nothing `
          + 'reaches the device until then; what the device already runs is '
          + 'unaffected.',
      };
    }

    if (needed.length) {
      return {
        state: 'needed',
        count: needed.length,
        blockers: [],
        hint: `${needed.length} profile${needed.length === 1 ? '' : 's'} need`
          + `${needed.length === 1 ? 's' : ''} a redeploy: ${needed.join(', ')}.`,
      };
    }

    // NOTHING KNOWN, in its three flavours. All offered, none signalled on:
    // the workbench cannot say a press would be pointless, so it does not take
    // the press away -- and cannot say one is wanted, so it does not ask for it.
    if (unreadable.length) {
      const named = unreadable
        .map(item => `${item.profile_id} (${item.code})`)
        .join(', ');
      return {
        state: 'unknown',
        count: unreadable.length,
        blockers: [],
        hint: `${unreadable.length} profile${unreadable.length === 1 ? '' : 's'} `
          + `could not be checked against the device: ${named}. The workbench `
          + 'cannot tell whether a redeploy is needed.',
      };
    }

    if (settled === 0) {
      return {
        state: 'unknown',
        count: 0,
        blockers: [],
        hint: mine.length === 0
          ? 'This client owns no profiles the workbench can read, so there is '
            + 'nothing to compare against the device.'
          : 'This Router does not report deploy state, so the workbench cannot '
            + 'tell whether the device is current.',
      };
    }

    return {
      state: 'neutral',
      count: settled,
      blockers: [],
      hint: `The device already holds every profile of this client (${settled}`
        + `${settled === 1 ? ' row' : ' rows'}), so a redeploy would ship `
        + 'nothing. Use Refresh to re-read the device.',
    };
  },

  /**
   * The DEPLOY axis of the SELECTED profile: state, reason, next action.
   *
   * Per profile, unlike `renderControlAxis` beside it, which is scope-global.
   * That is the whole distinction the operator needs: the control axis says
   * whether this Router can command the slot at all, and this says whether the
   * device is holding the thing they are about to start.
   *
   * BACKWARD TOLERANT. A DTO with no `deploy_state` key is a
   * Router that predates AP-4a — which is exactly what is serving the live
   * workbench until the maintenance window — and it renders NOTHING: no badge,
   * no reason, no empty frame. `null` is different and does render: the
   * backend says this row carries no deploy axis (an always-on runtime), which
   * is an answer.
   */
  renderDeployAxis(slot, runtimeId) {
    const id = `deploy-axis-${slot}-${runtimeId}`;
    return `<div class="deploy-axis" id="${id}">${this.deployAxisMarkup(slot, runtimeId)}</div>`;
  },

  /**
   * Inner markup of the deploy axis, rebuilt on every repaint.
   *
   * Split from the container so the live updater can rewrite the contents
   * without touching the element the profile dropdown sits next to — the same
   * split `renderWarnings` / `updateWarnings` already uses.
   */
  deployAxisMarkup(slot, runtimeId) {
    if (runtimeId === 'ollama') return '';

    const profileId = this.selectedProfiles?.[slot]?.[runtimeId];
    if (!profileId) return '';
    const dto = (this.profiles || []).find(p => p.profile_id === profileId);
    // An OLD Router sends no such key. Absent is not null.
    if (!dto || !('deploy_state' in dto)) return '';

    const state = dto.deploy_state;
    if (state === null || state === undefined) return '';

    const reason = dto.deploy_reason || null;
    const code = reason && reason.code ? String(reason.code) : '';
    const known = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
      ? DEPLOY_REASON_ACTIONS[code]
      : null;

    const cssState = String(state).toLowerCase().replace(/_/g, '-');
    const parts = [
      `<span class="deploy-state deploy-state-${cssState}">${this.escapeHtml(state)}</span>`,
    ];

    // The reason, always — including for a code this UI has never heard of.
    // Rendering the raw code is worse than a sentence and far better than
    // silence: an operator can carry a code to whoever owns it.
    if (code) {
      const detail = known ? known.detail : `Unrecognised reason code: ${code}`;
      parts.push(
        `<span class="deploy-reason" title="${this.escapeHtml(detail)}">`
        + this.escapeHtml(code) + '</span>'
      );
    }

    // The field a NOT_GENERATABLE refusal names — the one thing that turns
    // "cannot generate" into something an operator can go and fix.
    const named = known && known.naming ? reason?.[known.naming] : null;
    if (named) {
      parts.push(`<span class="deploy-field">${this.escapeHtml(named)}</span>`);
    }

    let action = '';
    const text = known ? known.text : `Report reason code ${code}`;
    if (text) {
      const suffix = named ? `: ${named}` : '';
      action = `<div class="deploy-action">→ ${this.escapeHtml(text + suffix)}</div>`;
    }

    // The badges are joined by a SEPARATOR CHARACTER, not
    // by whitespace and a stylesheet. Two spans a few pixels apart read as one
    // token — `NOT_DEPLOYED PROFILE_ABSENT_ON_DEVICE` was being quoted back as
    // a single value — and, worse, a selection copied out of the page carried
    // only the space, so the state and the reason arrived in a chat window
    // fused together. A '·' is in the text node, so it survives the copy and
    // the two values arrive as two.
    return parts.join(DEPLOY_PART_SEPARATOR) + action;
  },

  /**
   * The <option> markup for one profile <select>. PURE, and the ONE builder:
   * the first paint (`renderProfileDropdown`) and every repaint
   * (`updateProfileDropdowns`, F152-25) both call it, so a reloaded listing
   * renders exactly the options a fresh page would.
   */
  profileOptionsHtml(profiles, selectedProfile, runtimeId) {
    const isOllama = runtimeId === 'ollama';
    return (profiles || []).map(p => {
      const selected = p.id === selectedProfile ? 'selected' : '';
      // Heavy rows say which runtime release they run on (BL-157 AP-4-pre), so
      // an image still in use is recognisable before anyone deletes it.
      const release = (!isOllama && typeof p.runtime_release === 'string') ? p.runtime_release.trim() : '';
      const labelText = isOllama
        ? (p.display || p.id)
        : (p.model_display_name || p.profile_id) + (release ? ` · ${release}` : '');
      const badge = (!isOllama && p.worker_capable === true) ? ' \u{1F41D}' : '';
      const titleAttr = (!isOllama && p.worker_capable === true)
        ? ' title="Worker-capable profile"'
        : '';
      return `<option value="${p.id}" ${selected}${titleAttr}>${this.escapeHtml(labelText)}${badge}</option>`;
    }).join('');
  },

  renderProfileDropdown(slot, runtimeId) {
    const dropdownOllama = runtimeId === 'ollama';
    // Heavy profiles from the mirrored DTO cache; Ollama models from the store's
    // Ollama lane (Ollama models are not RuntimeProfileDTO citizens).
    const filteredProfiles = dropdownOllama
      ? ((this.store ? this.store.getOllama().models : []) || []).map(m => ({
          id: m.id || m.display,
          profile_id: m.id || m.display,
          display: m.display || m.id,
          runtime: 'ollama',
          client_id: slot,
        }))
      : this.profiles.filter(p => p.runtime === runtimeId && p.client_id === slot);
    const selectedProfile = this.selectedProfiles[slot]?.[runtimeId];
    const label = dropdownOllama ? 'Model:' : 'Profile:';
    const emptyText = dropdownOllama ? 'No models installed' : 'No profiles available';
    const selectorId = `profile-select-${slot}-${runtimeId}`;

    if (filteredProfiles.length === 0) {
      return `
        <div class="profile-selector">
          <label for="${selectorId}">${label}</label>
          <select id="${selectorId}" disabled>
            <option value="">${emptyText}</option>
          </select>
        </div>
      `;
    }

    const options = this.profileOptionsHtml(filteredProfiles, selectedProfile, runtimeId);

    return `
      <div class="profile-selector">
        <label for="${selectorId}">${label}</label>
        <select id="${selectorId}">
          ${options}
        </select>
      </div>
    `;
  },

  renderButtons(slot, runtimeId, state) {
    // Initial paint. The state-name ladder that used to live here is gone:
    // gating comes from the backend can_* flags through the one
    // shared helper, so this paint and the live repaint in
    // runtime-launch-panel.js `updateButtonStates()` cannot diverge again.
    // `state` is no longer read for gating and is kept only for the signature.
    const heavy = this.store && this.store.getActiveHeavy
      ? this.store.getActiveHeavy()
      : null;
    const stale = this.store && this.store.getStatusQuality
      ? this.store.getStatusQuality() === 'UNKNOWN_STATUS_STALE'
      : false;

    // The same deploy refusal the live repaint applies. Both
    // paint paths take it from `isDeployRefused`, so the first paint cannot
    // offer a Start that the next 2 s snapshot immediately withdraws.
    const opts = {
      stale,
      deployRefused: this.isDeployRefused
        ? this.isDeployRefused(slot, runtimeId)
        : false,
      // The bundle signal decides the REDEPLOY control, and
      // it is passed the same way `stale` and `deployRefused` are, for the same
      // reason — it is a fact about this client, and the gating helper answers
      // "is this offerable" without owning any of the facts that decide it.
      bundle: this.classifyBundleSignal(slot),
    };
    const gate = window.RuntimeControlGating.decide(heavy, opts);
    const why = window.RuntimeControlGating.explain(heavy, opts);

    // The redeploy button's id is CLIENT-scoped, unlike its
    // three neighbours. That is the contract, not an inconsistency — the
    // reconciler ships the client's whole bundle and there is no per-profile
    // deploy, so an id carrying a runtime would promise a scope that does not
    // exist. It sits in this row because the row is already per client (one
    // per accordion, rendered as a sibling of <details>), never beside a
    // single profile entry.
    return `
      <div class="runtime-buttons" title="${this.escapeHtml(why)}">
        <button id="btn-start-${slot}-${runtimeId}" class="btn-start" ${gate.start.disabled ? 'disabled' : ''}>${gate.start.label}</button>
        <button id="btn-stop-${slot}-${runtimeId}" class="btn-stop" ${gate.stop.disabled ? 'disabled' : ''}>${gate.stop.label}</button>
        <button id="btn-refresh-${slot}-${runtimeId}" class="btn-refresh" ${gate.refresh.disabled ? 'disabled' : ''}>${gate.refresh.label}</button>
        <button id="btn-redeploy-${slot}" class="${this.redeployClass(slot)}" title="${this.escapeHtml(this.redeployTitle(slot))}" ${gate.redeploy.disabled ? 'disabled' : ''}>${gate.redeploy.label}</button>
      </div>
    `;
  },

  /**
   * Control-axis readout: what the Router knows it controls.
   *
   * Rendered OVER the lifecycle state, not beside it — `control_state` is the
   * fact that decides whether commands are offered, and it is invisible in
   * `state`. An UNRESOLVED scope while `state` reads STOPPED is precisely the
   * case the operator must see, and precisely the one the old UI hid.
   */
  renderControlAxis(slot, runtimeId) {
    const heavy = this.store && this.store.getActiveHeavy
      ? this.store.getActiveHeavy()
      : null;
    if (!heavy) return '';

    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    const cssClass = `control-state-${String(control).toLowerCase()}`;

    const parts = [
      `<span class="control-state ${cssClass}">${this.escapeHtml(control)}</span>`,
      `<span class="control-readiness">readiness: ${this.escapeHtml(readiness)}</span>`,
    ];

    // Short form: the incarnation identity is for recognising a RESTART, not
    // for reading in full. Full value stays available as the title.
    if (heavy.instanceId) {
      const full = String(heavy.instanceId);
      const short = full.length > 12 ? `${full.slice(0, 12)}…` : full;
      parts.push(
        `<span class="control-instance" title="${this.escapeHtml(full)}">instance: ${this.escapeHtml(short)}</span>`
      );
    }

    // WHY, not just that. An UNRESOLVED badge with no reason
    // leaves the operator with the one question the state cannot answer, and
    // until now the reason existed only in a refresh response they may never
    // have asked for. Rendered only in that state — the backend sends null
    // otherwise, and a stale reason beside CONTROLLED would be worse than none.
    let diagnostic = '';
    if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
      diagnostic =
        `<div class="control-diagnostic" title="${this.escapeHtml(heavy.controlDiagnostic)}">`
        + this.escapeHtml(heavy.controlDiagnostic)
        + '</div>';
    }

    return `<div class="control-axis" id="control-axis-${slot}-${runtimeId}">${parts.join(' ')}${diagnostic}</div>`;
  },

  renderOllamaInfo(runtimeSpec) {
    const infoText = runtimeSpec.info_text || 'No configuration needed.';
    return `
      <div class="ollama-info">
        <span class="info-icon">ℹ️</span>
        <span class="info-text">${this.escapeHtml(infoText)}</span>
      </div>
    `;
  },

  renderParamGroup(slot, runtimeId, group) {
    const params = group.params.map(p => this.renderParam(slot, runtimeId, p)).join('');
    const resolvingClass = this.overrideState[slot]?.[runtimeId]?.resolving ? 'resolving' : '';

    const groupId = `param-group-${slot}-${runtimeId}`;
    const savedParamGroup = this.store ? this.store.getParamGroupOpen(slot, runtimeId) : null;
    const paramGroupOpen = savedParamGroup !== null ? savedParamGroup !== 'closed' : !group.collapsed;

    return `
      <details class="param-group ${resolvingClass}" id="${groupId}" ${paramGroupOpen ? 'open' : ''}>
        <summary>${this.escapeHtml(group.label)}</summary>
        <div class="param-list">
          ${params}
        </div>
      </details>
    `;
  },

  renderParam(slot, runtimeId, param) {
    const inputId = `${slot}-${runtimeId}-${param.id}`;
    const overrideState = this.overrideState[slot]?.[runtimeId];
    const overrideValue = overrideState?.[param.id];
    const result = overrideState?.lastResolved;
    const choices = this.getKvCacheBudgetChoices(slot, runtimeId, result);
    const disabled = !(result?.status === 'ok' && result?.validated === true
      && choices.length > 0);
    const control = `<select id="${inputId}"
      data-param-id="${param.id}"
      ${disabled ? 'disabled' : ''}>
        ${this.renderKvCacheBudgetOptions(choices, overrideValue)}
      </select>`;

    const tooltipData = param.tooltip
      ? encodeURIComponent(JSON.stringify(param.tooltip))
      : '';

    return `
      <div class="param-row">
        <label for="${inputId}">${this.escapeHtml(param.label)}</label>
        ${control}
        ${tooltipData ? `<span class="param-info" data-tooltip="${tooltipData}">ⓘ</span>` : ''}
      </div>
    `;
  },

  renderWarnings(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    if (!state?.lastResolved?.warnings?.length) return '';

    const warnings = state.lastResolved.warnings.map(w => {
      const cssClass = `warning-${w.code.toLowerCase()}`;
      let content = '';

      if (w.code === 'CLAMPED') {
        content = `⚠️ ${w.field}: ${w.from} → ${w.to} (${w.message || 'clamped to spec limit'})`;
      } else if (w.code === 'AGENT_DEGRADED') {
        content = `🔴 ${w.message}`;
      } else {
        content = `ℹ️ ${w.message || w.code}`;
      }

      return `<div class="warning-item ${cssClass}">${content}</div>`;
    }).join('');

    return `<div class="warnings-container" id="warnings-${slot}-${runtimeId}">${warnings}</div>`;
  }
};
