// No fetch, no storage, no window/document globals. Final-path Runtime view (D2 port).
//
// BL-185 AP-4b-runtime (parts 1+2). The shell, slot list, store projection,
// profile/runtime selection, overrides form, launch preview, the four commands
// (Start/Stop/Refresh/Redeploy, Ollama start/stop), the deploy axis, card
// notices, feedback and the sticky profile-change notices. The build-marker
// check is not here: it reads config.js, which this view must not fetch, and
// lives in app/entry.js (createBuildMarkerCheck).
//
// WHY a new owner instead of the classic panel ((retired AP-9a)
// panels/runtime-launch-*.js):
//   - the panel reached window.serviceHub / window.RuntimeControlGating /
//     fetch / confirm / document directly; here every one of them is a port;
//   - its preview wrote the result after the await without re-checking the
//     selection, so a slow answer for the PREVIOUS profile landed on the
//     current one and opened the Start gate for it (F185-04). Here each request
//     captures (activation, profile, sequence) and a stale answer is dropped;
//   - its KV-budget listener was attached at render time and only to an
//     enabled select, so the select that a later preview enabled had no
//     listener until the next re-render (F185-20a). Here listeners are
//     delegated to the view root, so every rendered control is live;
//   - its async activate() kept going after deactivate(); here every await
//     re-checks isCurrent(), and the single store subscription is taken
//     synchronously on the current activation (F185-03);
//   - a command's outcome is read from its response BODY and typed
//     (success / in_progress / refused / failure / unconfirmed, D4): an HTTP
//     2xx whose body does not say what the command did is "not confirmed",
//     never success. Gating is asked before every call, so a refused control
//     sends nothing even when the click reaches the handler.
// The store stays the poll owner (runtime-status-store.js:594-600) and the
// sole owner of the `gepetto.rtl.*` keys (:8-10); this view owns no interval
// and no key, and persists only through the store's preference API.
//
// Os V1 presentation (BL-185 AP-8, concept §D5a; Chat and Governance are the
// references): the markup keeps its hook classes and adds the shared component
// classes of css/components.css (os-card, os-btn, os-select, os-badge,
// os-status-icon, os-callout, os-notice, os-disclosure, os-code, os-meta,
// os-empty) plus data-status for the shapes; css/runtime-launch.css only lays
// the view out. Behaviour is unchanged.
//
// Provenance: `<file>:<lines>` cites below, and bare `:<lines>` cites under a
// section header, name the classic files retired in AP-9a (251d37ed). They are
// history for the line map, not code this page loads.

export const RUNTIME_OPTIONS = ['vllm', 'tensorrt', 'ollama'];
const HEAVY_RUNTIMES = ['vllm', 'tensorrt'];

const PREVIEW_WITHOUT_SPEC_STATES = ['NOT_GENERATABLE', 'NOT_DEPLOYED'];
const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];

export const RUNTIME_FEEDBACK_MS = 8000;
export const RUNTIME_OVERRIDE_DEBOUNCE_MS = 300;

const REDEPLOY_BASE_TITLE = "Ship this client's whole profile bundle to its device";
// (retired AP-9a) runtime-launch-panel.js:945-950 (the only confirmed action today).
export const REDEPLOY_CONFIRM_TEXT = (slot) => `Redeploy the WHOLE profile bundle of ${slot} to its device?\n\n`
  + 'Every profile this client owns is regenerated and shipped as one '
  + 'bundle, replacing what the device holds. This is not a single-profile '
  + 'deploy and there is no per-profile option.';

export const LISTING_RELOAD_FAILED_TEXT = 'The profile list could not be reloaded, so the deploy states below '
  + 'may be out of date. Press Refresh to try again.';
// New wording (F185-20e ratified: a rejected ensureProfiles() is said, not swallowed).
export const PROFILES_LOAD_FAILED_TEXT = 'The profile list could not be loaded';

// Outcome kinds of one command (D4). The feedback line carries it as data-outcome.
export const OUTCOME = Object.freeze({
  SUCCESS: 'success', IN_PROGRESS: 'in_progress', REFUSED: 'refused',
  FAILURE: 'failure', UNCONFIRMED: 'unconfirmed',
});

// (retired AP-9a) runtime-launch-renderer.js:40-98, verbatim (closed set = DeployReason).
export const DEPLOY_REASON_ACTIONS = {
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
  REVISION_MATCHES: {
    text: '',
    detail: 'The device holds exactly the version the Registry describes.',
    bundle: 'settled',
  },
};

// (retired AP-9a) runtime-launch-renderer.js:114-163, verbatim (closed set = ClientSyncStatus).
export const DEPLOY_OUTCOMES = {
  ACTIVATED: { converged: true, text: 'Bundle activated on the device.' },
  UNCHANGED: { converged: true, text: 'The device already held this bundle. Nothing was shipped.' },
  ACTIVATION_UNVERIFIED: {
    converged: false,
    text: 'The bundle was sent but activation could not be confirmed. Check the device before retrying.',
  },
  UNBOUND: { converged: false, text: 'This client has no deployment binding, so no device owes it anything.' },
  REFUSED: { converged: false, text: 'The release did not generate. Complete the Registry rows it names.' },
  PROVISIONING_REQUIRED: { converged: false, text: 'The release needs host provisioning before it can be built.' },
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

// (retired AP-9a) runtime-launch-renderer.js:192-239, verbatim (ControlState × ReadinessState).
export const CONTROL_READINESS_TEXT = {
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
  'CONTROLLED/READY': {
    fault: false,
    text: 'The scope is resolved and the runtime is serving.',
  },
  'CONTROLLED/NOT_READY': {
    fault: false,
    text: 'The scope is resolved; the runtime is attached but not serving yet.',
  },
  'CONTROLLED/INDETERMINATE': {
    fault: false,
    text: 'The scope is resolved and idle — nothing is running, so there is '
      + 'nothing to be ready. Normal for a stopped slot.',
  },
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

const ATTRIBUTED_RUNNING = ['READY', 'STARTING', 'CHECKING', 'WARMING'];

function _hostPlatform() {
  const host = globalThis;
  return {
    setTimeout: (fn, ms) => host.setTimeout(fn, ms),
    clearTimeout: (id) => host.clearTimeout(id),
    now: () => Date.now(),
    confirm: (text) => (typeof host.confirm === 'function' ? host.confirm(text) : false),
    // No document global here: AP-4c passes the real visibility source.
    onVisibilityChange: () => () => {},
  };
}

// --- PURE helpers (transcribed) -------------------------------------------

export function mapProfiles(dtos) {
  return (dtos || []).map(dto => ({
    ...dto,
    id: dto.profile_id,
    display: dto.model_display_name || dto.profile_id,
  }));
}


export function runtimeLabel(rt) {
  return rt === 'vllm' ? 'vLLM' : rt === 'tensorrt' ? 'TensorRT' : 'Ollama';
}

export function smartStateText(state) {
  switch (state.state) {
    // F185-78 (X-1): a stopped runtime is information, not a failure; the
    // header's "Offline" means a failed global service.
    case 'OFF':
    case 'STOPPED': return 'Stopped';
    case 'STARTING': return 'Starting...';
    case 'CHECKING':
      return state.healthChecks
        ? `Health Check ${state.healthChecks.attempted}/${state.healthChecks.max}`
        : 'Health Check...';
    case 'WARMING': return 'Warming up...';
    case 'READY': return 'Ready';
    case 'RUNNING': return 'Running (re-acquired)';
    case 'STOPPING': return 'Stopping...';
    case 'UNKNOWN_RUNNING_PROFILE': return 'Running (profile unresolved)';
    case 'UNKNOWN': return 'Checking...';
    case 'ERROR': return state.last_error
      ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
      : 'Error';
    default: return state.state || 'Unknown';
  }
}

// The shared status shapes (components.css: healthy ● / pending ○ / stale ring /
// offline ■ / unknown ◇ / info ▬), the same vocabulary as the System popover.
const LAMP_STATUS = {
  'lamp-ready': 'healthy', 'lamp-starting': 'pending', 'lamp-stopping': 'pending',
  'lamp-error': 'offline', 'lamp-unknown': 'unknown', 'lamp-off': 'info',
};
const DEPLOY_STATUS = {
  DEPLOYED: 'healthy', STALE: 'stale', NOT_DEPLOYED: 'degraded', UNVERIFIED: 'unknown', NOT_GENERATABLE: 'offline',
};
const CONTROL_STATUS = { CONTROLLED: 'healthy', RECONCILING: 'pending', UNRESOLVED: 'offline' };
const FEEDBACK_STATUS = { info: 'info', success: 'healthy', warning: 'degraded', error: 'offline' };
const WARNING_STATUS = { CLAMPED: 'degraded', AGENT_DEGRADED: 'offline' };

export function lampClass(state) {
  switch (state) {
    case 'READY':
    case 'RUNNING': return 'lamp-ready';
    case 'STARTING':
    case 'CHECKING':
    case 'WARMING': return 'lamp-starting';
    case 'STOPPING': return 'lamp-stopping';
    case 'ERROR':
    case 'UNKNOWN_RUNNING_PROFILE': return 'lamp-error';
    case 'UNKNOWN': return 'lamp-unknown';
    default: return 'lamp-off';
  }
}

export function activeProfileLabel(profileId, dto) {
  const id = profileId === null || profileId === undefined ? '' : String(profileId).trim();
  if (id === '(loading...)') return id;
  if (!id) return 'n/a';
  if (!dto) return id;
  const clean = (v) => (v === null || v === undefined ? '' : String(v).trim());
  const parts = [clean(dto.model_display_name) || id];
  const release = clean(dto.runtime_release);
  const image = clean(dto.container_image);
  if (release) parts.push(release);
  else if (image) parts.push(image);
  return parts.join(' · ');
}

export function activeProfileTitle(dto) {
  const clean = (v) => (v === null || v === undefined ? '' : String(v).trim());
  const build = dto ? clean(dto.runtime_version) : '';
  const image = dto && clean(dto.runtime_release) ? clean(dto.container_image) : '';
  return [image ? `Image: ${image}` : '', build ? `Runtime build: ${build}` : '']
    .filter(Boolean).join(' · ');
}

export function buildKvCacheBudgetChoices(ceiling, agentAllowed) {
  const cap = Number(ceiling);
  const allowed = Array.isArray(agentAllowed)
    ? agentAllowed.map(Number).filter(Number.isFinite)
    : [];
  if (!Number.isFinite(cap) || cap <= 0 || allowed.length === 0) return [];
  const start = Math.round(cap * 100);
  const floor = Math.ceil(Math.min(...allowed) * 100 - 1e-9);
  const choices = [];
  for (let value = start; value >= floor; value -= 10) choices.push(value / 100);
  return choices;
}

/** (retired AP-9a) runtime-launch-overrides.js:53-66, as option data. */
export function kvCacheBudgetOptions(choices, selectedValue) {
  const selected = Number(selectedValue);
  const hasSelected = Number.isFinite(selected) && choices.some(v => Math.abs(v - selected) < 1e-9);
  const out = choices.map(v => ({
    value: v.toFixed(2),
    label: v.toFixed(2),
    selected: hasSelected && Math.abs(v - selected) < 1e-9,
  }));
  out.push({ value: '', label: 'Device Spec default', selected: !hasSelected });
  return out;
}

/**
 * The profile <option> data for one select ((retired AP-9a) runtime-launch-renderer.js:771-787).
 * @returns {Array<{value: string, label: string, selected: boolean, title: string}>}
 */
export function profileOptions(profiles, selectedProfile, runtimeId) {
  const isOllama = runtimeId === 'ollama';
  return (profiles || []).map(p => {
    const release = (!isOllama && typeof p.runtime_release === 'string') ? p.runtime_release.trim() : '';
    const labelText = isOllama
      ? (p.display || p.id)
      : (p.model_display_name || p.profile_id) + (release ? ` · ${release}` : '');
    const worker = !isOllama && p.worker_capable === true;
    return {
      value: p.id,
      label: labelText + (worker ? ' \u{1F41D}' : ''),
      selected: p.id === selectedProfile,
      title: worker ? 'Worker-capable profile' : '',
    };
  });
}

export function controlReadinessText(control, readiness) {
  const c = control ? String(control) : 'UNKNOWN';
  const r = readiness ? String(readiness) : 'UNKNOWN';
  const raw = `${c} / readiness ${r}`;
  const entry = Object.prototype.hasOwnProperty.call(CONTROL_READINESS_TEXT, `${c}/${r}`)
    ? CONTROL_READINESS_TEXT[`${c}/${r}`] : null;
  if (!entry) return { fault: false, raw, text: `Control state not recognised by this UI: ${raw}.`, known: false };
  return { fault: entry.fault, raw, text: entry.text, known: true };
}

/**
 * What the client-bundle control should say about one client
 * ((retired AP-9a) runtime-launch-renderer.js:556-678). PURE over the profile lane.
 * @returns {{state: 'blocked'|'needed'|'neutral'|'unknown', count: number,
 *            blockers: Array<{profile_id: string, field: string}>, hint: string}}
 */
export function classifyBundleSignal(profiles, slot) {
  const mine = (profiles || []).filter(x => x && x.client_id === slot);
  const needed = [];
  const blockers = [];
  let settled = 0;
  const unreadable = [];
  for (const dto of mine) {
    if (!dto || !('deploy_state' in dto)) continue;
    if (dto.deploy_state === null || dto.deploy_state === undefined) continue;
    const code = dto.deploy_reason && dto.deploy_reason.code ? String(dto.deploy_reason.code) : '';
    const entry = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
      ? DEPLOY_REASON_ACTIONS[code] : null;
    if (!entry) {
      unreadable.push({ profile_id: dto.profile_id, code: code || '(no reason)' });
      continue;
    }
    if (entry.bundle === 'blocked') {
      blockers.push({ profile_id: dto.profile_id, field: (dto.deploy_reason && dto.deploy_reason.field) || '' });
    } else if (entry.bundle === 'needed') {
      needed.push(dto.profile_id);
    } else if (entry.bundle === 'settled') {
      settled += 1;
    } else {
      unreadable.push({ profile_id: dto.profile_id, code });
    }
  }
  if (blockers.length) {
    const named = blockers.map(b => (b.field ? `${b.profile_id} (${b.field})` : b.profile_id)).join(', ');
    return {
      state: 'blocked', count: blockers.length, blockers,
      hint: `A redeploy will be REFUSED until ${
        blockers.length === 1 ? 'this row is' : 'these rows are'
      } completed: ${named}. The bundle ships all or nothing, so nothing `
        + 'reaches the device until then; what the device already runs is '
        + 'unaffected.',
    };
  }
  if (needed.length) {
    return {
      state: 'needed', count: needed.length, blockers: [],
      hint: `${needed.length} profile${needed.length === 1 ? '' : 's'} need`
        + `${needed.length === 1 ? 's' : ''} a redeploy: ${needed.join(', ')}.`,
    };
  }
  if (unreadable.length) {
    const named = unreadable.map(item => `${item.profile_id} (${item.code})`).join(', ');
    return {
      state: 'unknown', count: unreadable.length, blockers: [],
      hint: `${unreadable.length} profile${unreadable.length === 1 ? '' : 's'} `
        + `could not be checked against the device: ${named}. The workbench `
        + 'cannot tell whether a redeploy is needed.',
    };
  }
  if (settled === 0) {
    return {
      state: 'unknown', count: 0, blockers: [],
      hint: mine.length === 0
        ? 'This client owns no profiles the workbench can read, so there is '
          + 'nothing to compare against the device.'
        : 'This Router does not report deploy state, so the workbench cannot '
          + 'tell whether the device is current.',
    };
  }
  return {
    state: 'neutral', count: settled, blockers: [],
    hint: `The device already holds every profile of this client (${settled}`
      + `${settled === 1 ? ' row' : ' rows'}), so a redeploy would ship `
      + 'nothing. Use Refresh to re-read the device.',
  };
}

function _deployValue(state) {
  if (state === null || state === undefined) return 'no deploy axis';
  return String(state);
}

/** (retired AP-9a) runtime-launch-panel.js:265-329. PURE. */
export function profileChangeMessages(change, slots) {
  const cards = (slots || []).map(s => s.slot_id).filter(Boolean);
  if (!change || cards.length === 0) return [];
  if (change.reloadFailed) {
    return cards.map(slot => ({
      slot, level: 'warning',
      text: 'The profile rows changed, but ' + LISTING_RELOAD_FAILED_TEXT
        .charAt(0).toLowerCase() + LISTING_RELOAD_FAILED_TEXT.slice(1),
    }));
  }
  const known = new Set(cards);
  const clauses = new Map();
  const foreign = [];
  const push = (clientId, clause) => {
    if (known.has(clientId)) {
      if (!clauses.has(clientId)) clauses.set(clientId, []);
      clauses.get(clientId).push(clause);
    } else {
      foreign.push(clientId ? `${clause} (${clientId})` : clause);
    }
  };
  const names = list => list.map(item => item.name).join(', ');
  const group = (list, verb) => {
    const byClient = new Map();
    for (const item of list || []) {
      if (!byClient.has(item.client_id)) byClient.set(item.client_id, []);
      byClient.get(item.client_id).push(item);
    }
    for (const [clientId, items] of byClient) push(clientId, `${verb}: ${names(items)}`);
  };
  group(change.adopted, 'adopted');
  group(change.removed, 'no longer listed');
  const byClientDeploy = new Map();
  for (const item of change.deployChanged || []) {
    if (!byClientDeploy.has(item.client_id)) byClientDeploy.set(item.client_id, []);
    byClientDeploy.get(item.client_id).push(item);
  }
  for (const [clientId, items] of byClientDeploy) {
    push(clientId, 'deploy state changed: ' + items
      .map(i => `${i.name} ${_deployValue(i.from)} → ${_deployValue(i.to)}`).join(', '));
  }
  const out = [];
  for (const slot of cards) {
    const parts = clauses.get(slot) || [];
    if (slot === cards[0] && foreign.length) parts.push(...foreign);
    if (!parts.length) continue;
    out.push({ slot, level: 'info', text: `The profile list changed — ${parts.join('; ')}.` });
  }
  return out;
}

export function commandFailureText(verb, error) {
  const detail = error && error.detail ? error.detail : null;
  if (error && error.status === 409) {
    const refusal = error.refusal || null;
    if (refusal && refusal.deploy_state) {
      const parts = [`${refusal.deploy_state}/${refusal.deploy_reason || '?'}`];
      if (refusal.field) parts.push(`${refusal.source_code || 'field'}: ${refusal.field}`);
      const codes = parts.join(' — ');
      return detail ? `${verb} refused [${codes}]: ${detail}` : `${verb} refused [${codes}]`;
    }
    return detail ? `${verb} refused: ${detail}` : `${verb} refused (409)`;
  }
  return `${verb} failed: ${detail || (error && error.message) || 'unknown error'}`;
}

/** A thrown command error as a typed outcome: 409 is a refusal with a reason. */
function _errorOutcome(verb, error) {
  const status = error && error.status;
  return status === 409
    ? { kind: OUTCOME.REFUSED, level: 'warning', text: commandFailureText(verb, error), title: 'HTTP 409' }
    : { kind: OUTCOME.FAILURE, level: 'error', text: commandFailureText(verb, error),
      title: status ? `HTTP ${status}` : '' };
}

function _leg(clientId, response) {
  const legs = response && Array.isArray(response.clients) ? response.clients : [];
  return legs.find(item => item && item.client_id === clientId) || legs[0] || null;
}

/**
 * One completed bundle reconcile as a typed outcome ((retired AP-9a) runtime-launch-panel.js
 * :890-927, :1004-1010). converged + ok → success; ACTIVATION_UNVERIFIED or an
 * unrecognised leg status → unconfirmed; any other leg → failure.
 */
export function redeployOutcome(clientId, response) {
  const leg = _leg(clientId, response);
  const legStatus = leg && leg.status ? String(leg.status) : '';
  const known = Object.prototype.hasOwnProperty.call(DEPLOY_OUTCOMES, legStatus)
    ? DEPLOY_OUTCOMES[legStatus] : null;
  const converged = Boolean(response && response.ok === true && known && known.converged);
  let kind = OUTCOME.FAILURE;
  if (converged) kind = OUTCOME.SUCCESS;
  else if (!known || legStatus === 'ACTIVATION_UNVERIFIED') kind = OUTCOME.UNCONFIRMED;
  // The head follows the typed kind, not `ok`: today `ok: true` alone wrote
  // "Redeploy converged" in front of an unconfirmed activation (panel :898).
  const head = kind === OUTCOME.SUCCESS ? 'Redeploy converged'
    : kind === OUTCOME.UNCONFIRMED ? 'Redeploy not confirmed' : 'Redeploy did not converge';
  const parts = [head, known ? known.text : `Unrecognised outcome: ${legStatus || '(none)'}.`];
  if (leg && Array.isArray(leg.refusals) && leg.refusals.length) parts.push(`Refusals: ${leg.refusals.join('; ')}`);
  if (leg && leg.detail) parts.push(String(leg.detail));
  else if (response && response.message) parts.push(String(response.message));
  const aggregate = response && response.status ? String(response.status) : '?';
  return {
    kind, level: converged ? 'info' : 'warning', text: parts.join(' — '),
    title: `${legStatus || '?'} / ${aggregate}`,
  };
}

/** A redeploy that never produced an outcome ((retired AP-9a) runtime-launch-panel.js:1046-1067). */
export function redeployErrorOutcome(error) {
  const status = error && error.status;
  const title = status ? `HTTP ${status}` : '';
  if (error && error.unsupported) {
    return { kind: OUTCOME.REFUSED, level: 'info', title,
      text: 'This Router does not offer redeploy yet — it predates the '
        + 'client-bundle deploy route. Restart the Router to use this control.' };
  }
  if (status === 409) {
    return { kind: OUTCOME.REFUSED, level: 'error', title,
      text: 'Redeploy refused: another operation is in progress. Wait for it to finish and try again.' };
  }
  if (status === 503) {
    const refusal = error.refusal || null;
    if (refusal && refusal.error === 'binding_error') {
      return { kind: OUTCOME.REFUSED, level: 'error', title,
        text: 'Redeploy refused: the deployment binding file could not be read '
          + `— ${error.detail || 'no detail given'}. Fix deployment_targets.yaml.` };
    }
    return { kind: OUTCOME.FAILURE, level: 'error', title,
      text: `Redeploy unavailable: ${error.detail || 'the Router is not ready'}.` };
  }
  return { kind: OUTCOME.FAILURE, level: 'error', title,
    text: `Redeploy failed: ${(error && (error.detail || error.message)) || 'unknown error'}` };
}

/** (retired AP-9a) runtime-launch-panel.js:1037-1043: a failed listing reload escalates, never lowers. */
export function withListingReload(outcome, reloaded) {
  if (reloaded) return outcome;
  return Object.assign({}, outcome, {
    level: outcome.level === 'error' ? 'error' : 'warning',
    text: `${outcome.text} — ${LISTING_RELOAD_FAILED_TEXT}`,
  });
}

// --------------------------------------------------------------------------

/**
 * Create the final-path Runtime view.
 *
 * @param {object} options
 * @param {object} options.runtimeStore  RuntimeStatusStore: subscribe (non-emitting), the
 *   projection getters and the preference API (the ONLY persistence path).
 * @param {{resolvePreview(profileId: string, overrides: object): Promise<object>,
 *          load?(profileId: string, overrides: object|null): Promise<object>,
 *          stop?(): Promise<object>, refresh?(): Promise<object>,
 *          ollamaStart?(): Promise<object>, ollamaStop?(): Promise<object>}} options.heavyClient
 *   preview (required) and command transport ((retired AP-9a) runtime-launch-panel.js:747, :778, :821, :1076,
 *   :1091). A command method that is missing answers as a failure outcome, never a call.
 * @param {{getClientSettings(): Promise<{clients?: object[]}>}} options.accessClient  slot list.
 * @param {{deployClientBundle?(clientId: string): Promise<object>}} [options.runtimeClient]
 *   Redeploy transport ((retired AP-9a) runtime-launch-panel.js:972).
 * @param {{decide(heavy: object, opts: object): object, explain(heavy: object, opts: object): string}} options.controlGating
 *   RuntimeControlGating from the panels/runtime-control-gating.js ES module
 *   (app/factories.js passes it).
 * @param {() => Promise<object>} options.loadSpecs  returns runtime_specs.v0.json (no fetch here).
 * @param {(id: string) => any} [options.navigate]
 * @param {object} [options.config]
 * @param {{setTimeout?: Function, clearTimeout?: Function, now?: () => number,
 *          confirm?: (text: string) => boolean,
 *          onVisibilityChange?: (fn: (visible?: boolean) => void) => () => void}} [options.platform]
 *   onVisibilityChange(fn) returns an unsubscribe; while this view is active and current,
 *   a "became visible" call re-polls the status snapshot (store.pokePoll()).
 * @returns {{mount(root: any): void, activate(ctx: {isCurrent: () => boolean}): Promise<void>,
 *            deactivate(): void, dispose(): void,
 *            getActiveRuntime(slotId: string): (string|null), getActiveModelId(slotId: string): (string|null),
 *            isReady(slotId: string): boolean}}
 *   D2 view port, plus a read-only Panel-API carried over from (retired AP-9a)
 *   runtime-launch-panel.js:2005-2052, which the retired ChatView read; the
 *   final Chat view reads the RuntimeStatusStore instead.
 */
export function createRuntimeView({
  runtimeStore, heavyClient, accessClient, runtimeClient, controlGating, loadSpecs,
  navigate, config = {}, platform,
} = {}) {
  for (const name of ['subscribe', 'getProfiles', 'ensureProfiles', 'getRuntimeState',
    'getEffectiveRuntime', 'setManualRuntime', 'isSelectorLocked', 'getActiveHeavy', 'getOllama',
    'getStatusQuality', 'getSelectedProfile', 'setSelectedProfile', 'getOverrides', 'setOverrides',
    'getLastSuccess', 'setLastSuccess',
    'getParamGroupOpen', 'setParamGroupOpen', 'getPreference', 'isRunning', 'pokePoll']) {
    if (!runtimeStore || typeof runtimeStore[name] !== 'function') {
      throw new TypeError(`createRuntimeView: runtimeStore.${name} required`);
    }
  }
  if (!heavyClient || typeof heavyClient.resolvePreview !== 'function') {
    throw new TypeError('createRuntimeView: heavyClient.resolvePreview required');
  }
  if (!accessClient || typeof accessClient.getClientSettings !== 'function') {
    throw new TypeError('createRuntimeView: accessClient.getClientSettings required');
  }
  if (!controlGating || typeof controlGating.decide !== 'function'
      || typeof controlGating.explain !== 'function') {
    throw new TypeError('createRuntimeView: controlGating port required');
  }
  if (typeof loadSpecs !== 'function') {
    throw new TypeError('createRuntimeView: loadSpecs port required');
  }
  const p = Object.assign(_hostPlatform(), platform || {});
  const store = runtimeStore;

  let doc = null;
  let rootEl = null;          // #runtime-launch-container
  let mounted = false;
  let disposed = false;
  let isCurrent = null;       // the open activation's token
  let unsubscribe = null;
  let rendered = false;       // a render exists for the current activation
  const domListeners = [];
  const timeouts = new Set();
  const debounce = new Map(); // `${slot}-${rt}` -> timeout id
  let tooltip = null;

  // UI selection state ((retired AP-9a) runtime-launch-panel.js:38-51). Kept across deactivate.
  let specs = null;
  let profiles = [];
  let candidates = null;
  let listSequence = 0;
  // Independent of productive selection, even for identical profile IDs.
  const trials = new Map();
  const bindings = new Map();
  let physical = null, trialTimer = null, trialSequence = 0;
  const forSlot = slot => physical?.client_id === slot ? physical : null;
  function assigned(slot, rt) {
    const s = forSlot(slot)?.selection;
    const row = candidates?.find(item => trialKey(item) === trialFor(slot, rt));
    return s && row && s.runtime === rt && s.device === row.device && s.profile_id === row.runtime_profile_id
      && s.runtime_version === row.runtime_version && s.profile_revision === row.profile_revision ? s : null;
  }
  function selectedTrial(slot, rt) {
    const s = assigned(slot, rt);
    return s && JSON.stringify(s) === bindings.get(slot + '/' + rt) ? s : null;
  }
  async function readTrial() {
    if (!heavyClient.trial) return;
    const token = isCurrent, seq = ++trialSequence;
    let next;
    try { next = await heavyClient.trial(); } catch {
      // Losing the advisory read cannot establish OFF or authorize another
      // action against a stale occupant. Keep refresh available.
      next = physical?.live || physical?.pending || physical?.problem
        ? { client_id: physical.client_id, occupancy: 'UNKNOWN', problem: 'Trial unverified. Refresh required.' }
        : null;
    }
    if (!_live(token) || seq !== trialSequence) return;
    physical = next;
    if (rendered) updateUI();
    _cancel(trialTimer);
    if (next?.pending) trialTimer = _later(readTrial, 1500);
    else store.pokePoll();
  }
  const trialKey = row => JSON.stringify(['assessment', row.device, row.runtime,
    row.runtime_profile_id, row.profile_revision]);
  const trialFor = (slot, rt) => trials.get(slot)?.get(rt);

  async function readCandidates() {
    readTrial();
    const token = isCurrent, sequence = ++listSequence;
    let rows;
    try { rows = await runtimeClient?.getAssessmentCandidates?.(); } catch { rows = null; }
    if (!_live(token) || sequence !== listSequence) return;
    candidates = Array.isArray(rows) ? rows : null;
    if (rendered) { _updateProfileDropdowns(); _updateButtonStates(); }
  }

  function paintCandidates(r, rows, chosen) {
    const { slot, rt, profileSelect: select } = r;
    const key = trialFor(slot, rt);
    const groups = new Map();
    const matching = (candidates || []).filter(row => row.runtime === rt);
    const current = matching.find(row => trialKey(row) === key);
    const signature = JSON.stringify([key, chosen, rows, matching]);
    if (select.dataset.profileSig !== signature) {
      _fillSelect(select, rows.length ? profileOptions(rows, chosen, rt)
        : [{ value: '', label: 'No profiles available' }]);
      for (const row of matching) {
        if (!groups.has(row.device)) {
          const group = h('optgroup', { attrs: { label: `Assessment · ${row.device} · ${runtimeLabel(rt)}` } });
          groups.set(row.device, group);
          select.appendChild(group);
        }
        const option = h('option', { text: `${row.display_name} · ${row.runtime_version} · ${row.status}` });
        option.value = trialKey(row);
        groups.get(row.device).appendChild(option);
      }
      if (key && !current) {
        const missing = h('option', { text: 'Assessment selection unavailable', disabled: true });
        missing.value = key;
        select.appendChild(missing);
      }
      select.value = key || chosen || '';
      select.dataset.profileSig = signature;
    }
    r.assessment.hidden = !key && candidates !== null;
    r.assessment.textContent = key
      ? (current ? `Assessment · ${current.device} · ${current.runtime_profile_id} · Projected ${current.status}. `
        : 'Assessment selection changed or unavailable. ')
        + (selectedTrial(slot, rt) ? 'Assigned · ready to start.'
          : assigned(slot, rt) ? 'Assignment changed. Select the candidate again.'
            : 'Start unavailable. Check the assignment and Device status.')
      : 'Assessment list unavailable. Trial Start is disabled.';
    r.deployAxis.hidden = Boolean(key);
    r.params.parentNode.hidden = Boolean(key);
    if (key && r.kvSelect) r.kvSelect.disabled = true;
  }
  let clientSlots = [];
  let selectedSlot = null;
  let slotLoadError = false;
  let slotReadSequence = 0;
  let slotReadInFlight = false;
  let clientSelect = null;
  let clientRefresh = null;
  let operationStatus = null;
  const feedbackState = new Map(); // slot/runtime/field, independent of DOM refs
  let feedbackSequence = 0;
  let latestFeedback = null;
  const selectedProfiles = {};
  const overrideState = {};
  const lastSavedReadyProfile = {};
  const reconcileDismissed = {};
  const previewSeq = {};      // `${slot}-${rt}` -> monotone request number
  let lastStatusQuality = null;
  // Controls with a request in flight (panel :79-84): 'start'|'stop'|'refresh'|'redeploy'.
  // A transport latch only; gating turns it into a refusal, settle clears it.
  const busy = new Set();
  let lastProfileChangeSeq = 0;      // panel :90-92
  let profileLoadError = null;       // F185-20e: a rejected ensureProfiles(), said
  let loadErrorEl = null;
  let offVisibility = null;
  // Per-render element refs, keyed by slot. Rebuilt by renderContent().
  let refs = new Map();

  const _live = (token) => !disposed && Boolean(token) && token === isCurrent && token();
  const _active = () => _live(isCurrent);

  // --- DOM helpers ----------------------------------------------------------

  function h(tag, props = {}, ...children) {
    const node = doc.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k === 'dataset') Object.assign(node.dataset, v);
      else if (k === 'attrs') for (const [a, av] of Object.entries(v)) node.setAttribute(a, av);
      else node[k] = v;
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
    }
    return node;
  }

  function _on(node, type, fn, capture = false) {
    node.addEventListener(type, fn, capture);
    domListeners.push([node, type, fn, capture]);
  }

  function _later(fn, ms) {
    const id = p.setTimeout(() => { timeouts.delete(id); fn(); }, ms);
    timeouts.add(id);
    return id;
  }

  // The lamp's shape: a stale snapshot is a ring whatever the last state said.
  function _lampStatus(state) {
    if (store.getStatusQuality() === 'UNKNOWN_STATUS_STALE') return 'stale';
    return LAMP_STATUS[lampClass(state)] || 'unknown';
  }

  function _cancel(id) {
    if (id === null || id === undefined) return;
    p.clearTimeout(id);
    timeouts.delete(id);
  }

  function _detach(node) {
    if (node && node.parentNode) node.parentNode.removeChild(node);
  }

  function _clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function _fillSelect(select, options) {
    _clear(select);
    for (const o of options) {
      const opt = h('option', { attrs: { value: o.value }, text: o.label });
      opt.value = o.value;
      if (o.title) opt.title = o.title;
      if (o.selected) { opt.selected = true; opt.setAttribute('selected', ''); }
      select.appendChild(opt);
    }
    const chosen = options.find(o => o.selected);
    if (chosen) select.value = chosen.value;
  }

  // --- data loading ((retired AP-9a) runtime-launch-panel.js:403-520) ------------------------

  async function _loadClientSlots() {
    try {
      const data = await accessClient.getClientSettings();
      const clients = (data && data.clients) || [];
      return { slots: clients
        .filter(c => c.is_bound && c.visible_in_ui)
        .filter(c => typeof c.client_id === 'string' && c.client_id.startsWith('internal_'))
        .map(c => ({ slot_id: c.client_id, display_name: c.display_name })), unavailable: false };
    } catch (e) {
      return { slots: [], unavailable: true };
    }
  }

  async function _loadSpecs() {
    try {
      const loaded = await loadSpecs();
      return loaded && Array.isArray(loaded.runtimes) ? loaded : { version: 'error', runtimes: [] };
    } catch (e) {
      return { version: 'error', runtimes: [] };   // :483-485
    }
  }

  function _ensureSlotState() {
    for (const { slot_id: slot } of clientSlots) {
      if (!selectedProfiles[slot]) selectedProfiles[slot] = { vllm: null, tensorrt: null, ollama: null };
      if (!overrideState[slot]) {
        overrideState[slot] = {
          vllm: { kv_cache_budget: null, lastResolved: null, resolving: false },
          tensorrt: { kv_cache_budget: null, lastResolved: null, resolving: false },
        };
      }
      if (!lastSavedReadyProfile[slot]) lastSavedReadyProfile[slot] = { vllm: null, tensorrt: null };
    }
  }

  function _restorePersistedState(entries = clientSlots) {
    for (const { slot_id: slot } of entries) {
      const savedOllama = store.getSelectedProfile(slot, 'ollama');
      if (savedOllama) selectedProfiles[slot].ollama = savedOllama;
      for (const rt of HEAVY_RUNTIMES) {
        const saved = store.getSelectedProfile(slot, rt);
        if (saved) selectedProfiles[slot][rt] = saved;
        const parsed = store.getOverrides(slot, rt);
        if (parsed && parsed.kv_cache_budget !== undefined) {
          overrideState[slot][rt].kv_cache_budget = parsed.kv_cache_budget;
        }
      }
    }
  }

  function _initProfileSelections() {
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const ids = profiles.filter(x => x.runtime === rt && x.client_id === slot)
          .map(x => x.profile_id || x.id);
        if (ids.length === 0) continue;
        if (selectedProfiles[slot][rt] && ids.includes(selectedProfiles[slot][rt])) continue;
        const ls = store.getLastSuccess(slot, rt);
        selectedProfiles[slot][rt] = ls && ls.profileId && ids.includes(ls.profileId) ? ls.profileId : ids[0];
      }
      const models = store.getOllama().models || [];
      if (!selectedProfiles[slot].ollama && models.length > 0) {
        selectedProfiles[slot].ollama = models[0].id || models[0].display;
      }
    }
  }

  // --- overrides ((retired AP-9a) runtime-launch-overrides.js) -------------------------------

  function _selectedDto(slot, rt) {
    const id = selectedProfiles[slot] && selectedProfiles[slot][rt];
    if (!id) return null;
    return profiles.find(x => x.profile_id === id) || null;
  }

  function _kvChoices(slot, rt, result) {
    const dto = _selectedDto(slot, rt);
    const allowed = result && result.ui_schema && result.ui_schema.constraints
      && result.ui_schema.constraints.kv_cache_budget
      ? result.ui_schema.constraints.kv_cache_budget.allowed : undefined;
    return buildKvCacheBudgetChoices(dto ? dto.kv_cache_budget_ui_max : undefined, allowed);
  }

  function getApiOverrides(slot, rt) {                       // :84-95
    const state = overrideState[slot] && overrideState[slot][rt];
    if (!state) return {};
    const out = {};
    for (const k of CANONICAL_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) out[k] = state[k];
    }
    return out;
  }

  function _persistOverrides(slot, rt) {                      // :168-177
    const state = overrideState[slot] && overrideState[slot][rt];
    if (!state) return;
    store.setOverrides(slot, rt, getApiOverrides(slot, rt));
  }

  function _sanitizeOverrideForProfileCeiling(slot, rt) {     // :68-78
    const state = overrideState[slot] && overrideState[slot][rt];
    const dto = _selectedDto(slot, rt);
    const ceiling = Number(dto ? dto.kv_cache_budget_ui_max : undefined);
    if (!state || state.kv_cache_budget === null || state.kv_cache_budget === undefined) return;
    if (!Number.isFinite(ceiling) || state.kv_cache_budget > ceiling) {
      state.kv_cache_budget = null;
      _persistOverrides(slot, rt);
    }
  }

  function _isPreviewPointless(slot, rt) {                    // :251-255
    if (rt === 'ollama') return false;
    const dto = _selectedDto(slot, rt);
    return Boolean(dto) && PREVIEW_WITHOUT_SPEC_STATES.includes(dto.deploy_state);
  }

  /** Debounced preview (:183-194), keyed per slot+runtime. */
  function triggerResolvePreview(slot, rt, ms) {
    const key = `${slot}-${rt}`;
    _cancel(debounce.get(key));
    debounce.delete(key);
    if (ms === 0) {
      executeResolvePreview(slot, rt);
      return;
    }
    debounce.set(key, _later(() => { debounce.delete(key); executeResolvePreview(slot, rt); }, ms));
  }

  /**
   * One preview request (:196-245) with the F185-04 fix: the answer is applied
   * only while this activation is current, the slot still selects the profile
   * it was asked for, and no newer request for the slot+runtime was sent.
   */
  async function executeResolvePreview(slot, rt) {
    const token = isCurrent;
    if (!_live(token)) return;
    const state = overrideState[slot] && overrideState[slot][rt];
    const profileId = selectedProfiles[slot] && selectedProfiles[slot][rt];
    if (!state || !profileId || trialFor(slot, rt)) return;

    if (_isPreviewPointless(slot, rt)) {                      // F152-27
      state.lastResolved = null;
      _updateResolvedUI(slot, rt);
      return;
    }

    const key = `${slot}-${rt}`;
    const seq = (previewSeq[key] || 0) + 1;
    previewSeq[key] = seq;
    const isLatest = () => previewSeq[key] === seq;
    const stillSelected = () => !trialFor(slot, rt) && selectedProfiles[slot] && selectedProfiles[slot][rt] === profileId;

    state.resolving = true;
    _updateResolvingUI(slot, rt, true);
    const overrides = getApiOverrides(slot, rt);
    let result;
    let failure = null;
    try {
      result = await heavyClient.resolvePreview(profileId, overrides);
    } catch (e) {
      failure = e;
    }
    if (disposed) return;
    if (isLatest()) {
      state.resolving = false;
      if (_live(token)) _updateResolvingUI(slot, rt, false);
    }
    // Stale: another activation, another selected profile, or a newer request.
    if (!_live(token) || !stillSelected() || !isLatest()) return;

    if (failure) {
      showFeedback(slot, rt, 'error', `Preview failed: ${failure && failure.message}`);
      return;
    }
    state.lastResolved = result;
    _updateResolvedUI(slot, rt);
    if (result && result.status && result.status !== 'ok') {
      const detail = (result.errors || []).map(e => e && e.message).filter(Boolean).join('; ');
      showFeedback(slot, rt, 'warning', detail || 'Agent preview unavailable');
    }
  }

  function _updateResolvingUI(slot, rt, on) {                // :257-262
    const r = refs.get(slot);
    if (r && r.rt === rt && r.paramGroup) r.paramGroup.classList.toggle('resolving', on);
  }

  function _warningsNode(slot, rt) {                         // renderer :981-1001
    const state = overrideState[slot] && overrideState[slot][rt];
    const warnings = state && state.lastResolved && state.lastResolved.warnings;
    if (!warnings || !warnings.length) return null;
    return h('div', { class: 'warnings-container', id: `warnings-${slot}-${rt}` },
      warnings.map(w => {
        let content;
        if (w.code === 'CLAMPED') content = `⚠️ ${w.field}: ${w.from} → ${w.to} (${w.message || 'clamped to spec limit'})`;
        else if (w.code === 'AGENT_DEGRADED') content = `🔴 ${w.message}`;
        else content = `ℹ️ ${w.message || w.code}`;
        return h('div', {
          class: `warning-item os-callout warning-${String(w.code).toLowerCase()}`, text: content,
          dataset: { status: WARNING_STATUS[w.code] || 'info' },
        });
      }));
  }

  function _updateResolvedUI(slot, rt) {                     // :264-312
    const state = overrideState[slot][rt];
    const result = state.lastResolved;
    const choices = _kvChoices(slot, rt, result);
    const hasOverride = state.kv_cache_budget !== null && state.kv_cache_budget !== undefined;
    const invalid = Boolean(result) && result.status === 'ok' && hasOverride
      && (result.validated !== true || !choices.some(v => Math.abs(v - state.kv_cache_budget) < 1e-9));
    if (invalid) {
      state.kv_cache_budget = null; state.lastResolved = null; _persistOverrides(slot, rt);
      triggerResolvePreview(slot, rt, 0);
    }
    const r = refs.get(slot);
    if (!r || r.rt !== rt) return;
    if (r.kvSelect) {
      const valid = Boolean(result) && result.status === 'ok' && result.validated === true && choices.length > 0;
      _fillSelect(r.kvSelect, kvCacheBudgetOptions(choices, state.kv_cache_budget));
      r.kvSelect.disabled = !valid;
    }
    const next = _warningsNode(slot, rt);
    if (r.warnings) _detach(r.warnings);
    r.warnings = next;
    if (next && r.params) r.params.appendChild(next);
  }

  // --- feedback ((retired AP-9a) runtime-launch-panel.js:1101-1192) -------------------------

  /**
   * One inline line on a slot's card. `sticky` (F152-26) makes it a notice that
   * stays while the imbalance it reports persists; `outcome` is the command's
   * typed outcome kind, carried as data-outcome.
   */
  function _feedbackKey(slot, rt, field) { return JSON.stringify([slot, rt, field]); }

  function _updateOperationStatus() {
    if (!operationStatus) return;
    const entry = latestFeedback;
    const visible = entry && p.now() < entry.expires;
    operationStatus.hidden = !visible;
    operationStatus.textContent = visible ? `${entry.slot} · ${runtimeLabel(entry.rt)} · ${entry.message}` : '';
    if (visible) {
      operationStatus.dataset.status = FEEDBACK_STATUS[entry.type] || 'info';
      operationStatus.dataset.outcome = entry.outcome;
    }
  }

  function _paintFeedback(entry) {
    if (!entry.sticky && p.now() >= entry.expires) return;
    const r = refs.get(entry.slot);
    if (!r || r.rt !== entry.rt || !r.body) return;
    const field = entry.sticky ? 'notice2' : 'feedback';
    if (r[field]?.dataset.feedbackId === String(entry.id)) return;
    if (r[field]) _detach(r[field]);
    const fb = h('div', {
      class: `${entry.sticky ? 'runtime-notice os-notice' : 'runtime-feedback os-callout'} feedback-${entry.type}`,
      text: entry.message, title: entry.title,
      dataset: { status: FEEDBACK_STATUS[entry.type] || 'info', outcome: entry.outcome,
        feedbackId: String(entry.id), shownAt: String(entry.shownAt) },
    });
    r[field] = fb;
    if (r.profileSelector?.parentNode) r.profileSelector.parentNode.insertBefore(fb, r.profileSelector.nextSibling);
    else r.body.insertBefore(fb, r.body.firstChild);
  }

  function _expireFeedback(entry) {
    const field = entry.sticky ? 'notice2' : 'feedback';
    const key = _feedbackKey(entry.slot, entry.rt, field);
    if (feedbackState.get(key) !== entry) return;
    feedbackState.delete(key);
    const r = refs.get(entry.slot);
    if (r?.[field]?.dataset.feedbackId === String(entry.id)) { _detach(r[field]); r[field] = null; }
    if (latestFeedback === entry) latestFeedback = null;
    _updateOperationStatus();
  }

  function _paintCachedFeedback() {
    for (const entry of feedbackState.values()) {
      if (!entry.sticky && p.now() >= entry.expires) { _expireFeedback(entry); continue; }
      _paintFeedback(entry);
      if (!entry.sticky && !entry.timer && _active()) entry.timer = _later(() => _expireFeedback(entry), entry.expires - p.now());
    }
    _updateOperationStatus();
  }

  function showFeedback(slot, rt, type, message, title = '', { sticky = false, outcome = '' } = {}) {
    if (disposed) return;
    const key = _feedbackKey(slot, rt, sticky ? 'notice2' : 'feedback');
    _cancel(feedbackState.get(key)?.timer);
    const entry = { id: ++feedbackSequence, slot, rt, type, message, title, sticky, outcome,
      shownAt: p.now(), expires: p.now() + RUNTIME_FEEDBACK_MS, timer: null };
    feedbackState.set(key, entry);
    if (!sticky) latestFeedback = entry;
    if (!_active() || !rendered) return;
    _paintCachedFeedback();
  }

  function _say(slot, rt, o) {
    showFeedback(slot, rt, o.level, o.text, o.title || '', { outcome: o.kind });
  }

  function _profileImbalance(slot) {                         // :1163-1169
    if (typeof store.isProfileReloadFailing === 'function' && store.isProfileReloadFailing()) return true;
    return classifyBundleSignal(profiles, slot).state !== 'neutral';
  }

  function _updateStickyNotices() {
    for (const entry of feedbackState.values()) {
      if (entry.sticky && p.now() - entry.shownAt >= RUNTIME_FEEDBACK_MS && !_profileImbalance(entry.slot)) _expireFeedback(entry);
    }
  }

  function _announceProfileChange() {                        // :228-247 (build marker: app/entry.js)
    if (typeof store.getProfileChange !== 'function') return;
    const change = store.getProfileChange();
    if (!change || change.seq === lastProfileChangeSeq) return;
    lastProfileChangeSeq = change.seq;
    for (const item of profileChangeMessages(change, clientSlots)) {
      showFeedback(item.slot, store.getEffectiveRuntime(item.slot), item.level, item.text, '', { sticky: true });
    }
  }

  function _renderLoadError() {
    if (!rootEl) return;
    if (loadErrorEl) { _detach(loadErrorEl); loadErrorEl = null; }
    if (!profileLoadError) return;
    const line = h('div', {
      class: 'rtl-load-error os-callout feedback-error', attrs: { role: 'alert' }, dataset: { status: 'offline' },
      text: `${PROFILES_LOAD_FAILED_TEXT}: ${profileLoadError}. Press Refresh to try again.`,
    });
    rootEl.insertBefore(line, rootEl.firstChild);
    loadErrorEl = line;
  }

  // --- rendering ((retired AP-9a) runtime-launch-renderer.js:281-979) ------------------------

  function _gateOpts(slot, rt) {
    // The same four facts both served paint paths pass (renderer :846-856,
    // panel :1674-1702): stale, in flight, deploy refusal, bundle signal.
    return {
      stale: store.getStatusQuality() === 'UNKNOWN_STATUS_STALE',
      busy,
      trial: Boolean(trialFor(slot, rt)), runtime: rt, ollamaActive: store.getOllama().active,
      trialStart: Boolean(selectedTrial(slot, rt)),
      trialBusy: Boolean(physical?.live || physical?.pending),
      trialStop: Boolean(forSlot(slot)?.pending || (forSlot(slot)?.live && physical.can_stop)),
      deployRefused: _isDeployRefused(slot, rt),
      bundle: classifyBundleSignal(profiles, slot),
    };
  }

  function _gate(slot, rt) {
    return controlGating.decide(store.getActiveHeavy(), _gateOpts(slot, rt));
  }

  function _redeployClass(slot) {                            // renderer :493-498
    return classifyBundleSignal(profiles, slot).state === 'needed'
      ? 'btn-redeploy os-btn os-btn-secondary btn-redeploy-needed' : 'btn-redeploy os-btn os-btn-secondary';
  }

  // A command in flight reads "…" (gating); the shared button shows it as busy.
  function _busyMark(node, label) {
    if (typeof node.setAttribute === 'function') {
      node.setAttribute('aria-busy', /…$/.test(String(label || '')) ? 'true' : 'false');
    }
  }

  function _redeployTitle(slot) {                            // renderer :501-506
    const signal = classifyBundleSignal(profiles, slot);
    return signal.hint ? `${REDEPLOY_BASE_TITLE}. ${signal.hint}` : REDEPLOY_BASE_TITLE;
  }

  /** The deploy axis of the SELECTED profile (renderer :695-763), as nodes. */
  function _fillDeployAxis(host, slot, rt) {
    _clear(host);
    if (rt === 'ollama') return;
    const dto = _selectedDto(slot, rt);
    if (!dto || !('deploy_state' in dto)) return;          // an older Router
    const state = dto.deploy_state;
    if (state === null || state === undefined) return;     // no deploy axis
    const reason = dto.deploy_reason || null;
    const code = reason && reason.code ? String(reason.code) : '';
    const known = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
      ? DEPLOY_REASON_ACTIONS[code] : null;
    const cssState = String(state).toLowerCase().replace(/_/g, '-');
    const parts = [h('span', {
      class: `deploy-state os-badge deploy-state-${cssState}`, text: String(state),
      dataset: { status: DEPLOY_STATUS[String(state)] || 'unknown' },
    })];
    if (code) {
      parts.push(h('span', {
        class: 'deploy-reason os-code', text: code,
        title: known ? known.detail : `Unrecognised reason code: ${code}`,
      }));
    }
    const named = known && known.naming && reason ? reason[known.naming] : null;
    if (named) parts.push(h('span', { class: 'deploy-field os-code', text: String(named) }));
    parts.forEach((node, i) => {
      if (i > 0) {                                           // DEPLOY_PART_SEPARATOR :244
        host.appendChild(doc.createTextNode(' '));
        host.appendChild(h('span', { class: 'deploy-sep', text: '·' }));
        host.appendChild(doc.createTextNode(' '));
      }
      host.appendChild(node);
    });
    const text = known ? known.text : `Report reason code ${code}`;
    if (text) {
      host.appendChild(h('div', { class: 'deploy-action os-meta', text: `→ ${text}${named ? `: ${named}` : ''}` }));
    }
  }

  function _isDeployRefused(slot, rt) {                      // panel :1221-1228
    if (rt === 'ollama') return false;
    const dto = _selectedDto(slot, rt);
    if (!dto || !('deploy_state' in dto)) return false;
    const s = dto.deploy_state;
    if (s === null || s === undefined) return false;
    return s !== 'DEPLOYED';
  }

  function _renderButtons(slot, rt, r) {                     // renderer :830-875
    const heavy = store.getActiveHeavy();
    const opts = _gateOpts(slot, rt);
    const gate = controlGating.decide(heavy, opts);
    const why = controlGating.explain(heavy, opts);
    const btn = (id, cls, decision, extra = {}) => h('button',
      Object.assign({ id, class: cls, disabled: decision.disabled, text: decision.label }, extra));
    r.startBtn = btn(`btn-start-${slot}-${rt}`, 'btn-start os-btn os-btn-primary', gate.start);
    r.stopBtn = btn(`btn-stop-${slot}-${rt}`, 'btn-stop os-btn os-btn-destructive', gate.stop);
    r.refreshBtn = btn(`btn-refresh-${slot}-${rt}`, 'btn-refresh os-btn os-btn-secondary', gate.refresh);
    r.redeployBtn = btn(`btn-redeploy-${slot}`, _redeployClass(slot), gate.redeploy,
      { title: _redeployTitle(slot) });
    return h('div', { class: 'runtime-buttons', title: why },
      r.startBtn, r.stopBtn, r.refreshBtn, r.redeployBtn);
  }

  function _renderRuntimeSelector(slot) {                    // renderer :356-372
    const selected = store.getEffectiveRuntime(slot);
    const select = h('select', { id: `runtime-select-${slot}`, class: 'os-select', dataset: { slot } });
    _fillSelect(select, RUNTIME_OPTIONS.map(rt => ({
      value: rt, label: runtimeLabel(rt), selected: rt === selected,
    })));
    return {
      node: h('div', { class: 'runtime-selector' },
        h('label', { attrs: { for: `runtime-select-${slot}` }, text: 'Runtime:' }), select),
      select,
    };
  }

  function _profileRows(slot, rt) {
    if (rt === 'ollama') {
      return (store.getOllama().models || []).map(m => ({
        id: m.id || m.display, profile_id: m.id || m.display,
        display: m.display || m.id, runtime: 'ollama', client_id: slot,
      }));
    }
    return profiles.filter(x => x.runtime === rt && x.client_id === slot);
  }

  function _renderProfileDropdown(slot, rt) {                // renderer :789-828
    const isOllama = rt === 'ollama';
    const rows = _profileRows(slot, rt);
    const selectorId = `profile-select-${slot}-${rt}`;
    const select = h('select', { id: selectorId, class: 'os-select' });
    if (rows.length === 0) {
      select.disabled = true;
      _fillSelect(select, [{ value: '', label: isOllama ? 'No models installed' : 'No profiles available' }]);
    } else {
      _fillSelect(select, profileOptions(rows, selectedProfiles[slot][rt], rt));
    }
    return {
      node: h('div', { class: 'profile-selector' },
        h('label', { attrs: { for: selectorId }, text: isOllama ? 'Model:' : 'Profile:' }), select),
      select,
    };
  }

  function _renderControlAxis(slot, rt) {                    // renderer :885-924
    const heavy = store.getActiveHeavy();
    if (!heavy) return null;
    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    const host = h('div', { class: 'control-axis os-strip', id: `control-axis-${slot}-${rt}` },
      h('span', {
        class: `control-state os-badge control-state-${String(control).toLowerCase()}`, text: control,
        dataset: { status: CONTROL_STATUS[control] || 'unknown' },
      }),
      ' ',
      h('span', { class: 'control-readiness os-meta', text: `readiness: ${readiness}` }));
    if (heavy.instanceId) {
      const full = String(heavy.instanceId);
      host.appendChild(doc.createTextNode(' '));
      host.appendChild(h('span', {
        class: 'control-instance', title: full,
        text: `instance: ${full.length > 12 ? `${full.slice(0, 12)}…` : full}`,
      }));
    }
    if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
      host.appendChild(h('div', {
        class: 'control-diagnostic', title: heavy.controlDiagnostic, text: heavy.controlDiagnostic,
      }));
    }
    return host;
  }

  function _renderParamGroup(slot, rt, group, r) {           // renderer :936-979
    const state = overrideState[slot] && overrideState[slot][rt];
    const saved = store.getParamGroupOpen(slot, rt);
    const isOpen = saved !== null && saved !== undefined ? saved !== 'closed' : !group.collapsed;
    const list = h('div', { class: 'param-list' });
    for (const param of group.params || []) {
      const inputId = `${slot}-${rt}-${param.id}`;
      const result = state && state.lastResolved;
      const choices = _kvChoices(slot, rt, result);
      const select = h('select', { id: inputId, dataset: { paramId: param.id } });
      select.className = 'os-select';
      _fillSelect(select, kvCacheBudgetOptions(choices, state ? state[param.id] : null));
      select.disabled = !(result && result.status === 'ok' && result.validated === true && choices.length > 0);
      if (param.id === 'kv_cache_budget') r.kvSelect = select;
      const row = h('div', { class: 'param-row' },
        h('label', { attrs: { for: inputId }, text: param.label }), select);
      if (param.tooltip) {
        row.appendChild(h('span', {
          class: 'param-info', text: 'ⓘ',
          dataset: { tooltip: encodeURIComponent(JSON.stringify(param.tooltip)) },
        }));
      }
      list.appendChild(row);
    }
    const details = h('details', {
      class: `param-group os-disclosure${state && state.resolving ? ' resolving' : ''}`,
      id: `param-group-${slot}-${rt}`, open: isOpen,
    }, h('summary', { text: group.label }), list);
    if (!r.paramGroup) r.paramGroup = details;
    return details;
  }

  // AP-X-2a (F185-56): the card body reads as three titled sections. Runtime:
  // which runtime and its control axis; Model: the profile, its deploy axis and
  // the active profile; KV-cache: the parameter group and its warnings (an
  // Ollama card has no KV parameter, so its notes stay under Model).
  function _subsection(title, ...children) {
    return h('section', { class: 'runtime-section os-subsection' },
      h('h4', { class: 'os-subsection-title', text: title }), ...children);
  }

  function _renderRuntimeBody(slot, rt, r, runtimeSelector) {  // renderer :381-423
    const runtimeSpec = (specs.runtimes || []).find(x => x.id === rt);
    if (!runtimeSpec) {
      return h('div', { class: 'runtime-body', dataset: { runtime: rt } }, runtimeSelector,
        h('p', { class: 'os-empty', text: `Runtime "${rt}" not in specs` }));
    }
    const isOllama = rt === 'ollama';
    const state = store.getRuntimeState(slot, rt);
    const activeDto = state.profile ? profiles.find(x => x.profile_id === state.profile) : null;

    const dropdown = _renderProfileDropdown(slot, rt);
    r.profileSelector = dropdown.node;
    r.profileSelect = dropdown.select;
    r.profileValue = h('span', {
      class: 'profile-value', title: activeProfileTitle(activeDto),
      text: activeProfileLabel(state.profile, activeDto),
    });
    r.params = h('div', { class: 'runtime-params' },
      (runtimeSpec.groups || []).map(g => _renderParamGroup(slot, rt, g, r)));
    r.warnings = _warningsNode(slot, rt);
    if (r.warnings) r.params.appendChild(r.warnings);
    r.controlAxis = isOllama ? null : _renderControlAxis(slot, rt);
    r.deployAxis = null;
    if (!isOllama) {
      r.deployAxis = h('div', { class: 'deploy-axis os-strip', id: `deploy-axis-${slot}-${rt}` });
      _fillDeployAxis(r.deployAxis, slot, rt);
    }

    return h('div', { class: 'runtime-body', dataset: { runtime: rt } },
      _subsection('Runtime', runtimeSelector, r.controlAxis),
      _subsection('Model',
        dropdown.node,
        isOllama ? null : (r.assessment = h('p', { class: 'os-callout', hidden: true })),
        r.deployAxis,
        h('div', { class: 'runtime-profile' }, 'Active Profile: ', r.profileValue),
        isOllama ? h('div', { class: 'ollama-info os-callout', dataset: { status: 'info' } },
          h('span', { class: 'ollama-info-text', text: runtimeSpec.info_text || 'No configuration needed.' })) : null,
        isOllama ? r.params : null),
      isOllama ? null : _subsection('KV-cache', r.params));
  }

  // The client heading pairs the status lamp with the state in words.
  function _renderStatusStrip(slot, rt, r) {
    const state = store.getRuntimeState(slot, rt);
    r.stateText = h('span', { class: 'state-text' });
    r.stateText.textContent = smartStateText(state);
    r.strip = h('div', {
      class: 'runtime-state-display os-strip os-pill', dataset: { status: _lampStatus(state.state) },
    }, r.lamp, r.stateText);
    return r.strip;
  }

  function _renderClientCard(entry) {                    // renderer :314-350
    const slot = entry.slot_id;
    const rt = store.getEffectiveRuntime(slot);
    const state = store.getRuntimeState(slot, rt);
    const r = { slot, rt };
    r.buttons = _renderButtons(slot, rt, r);
    const sel = _renderRuntimeSelector(slot);
    r.runtimeSelect = sel.select;
    const body = _renderRuntimeBody(slot, rt, r, sel.node);
    r.body = h('div', { class: 'runtime-card-body' }, body);
    body.appendChild(r.trialPanel = h('section', { hidden: true },
        r.trialState = h('p', { class: 'os-callout', attrs: { 'aria-live': 'polite' } }),
        r.trialChat = h('div', { hidden: true },
          r.prompt = h('textarea', { class: 'os-input', maxLength: 32768, placeholder: 'Message this Trial',
            attrs: { 'aria-label': 'Trial message' } }),
          r.send = h('button', { id: 'trial-send-' + slot, class: 'os-btn os-btn-primary', text: 'Send to Trial' }),
          r.reply = h('p', { attrs: { 'aria-live': 'polite' } }))));
    r.lamp = h('span', { class: `runtime-lamp os-status-icon ${lampClass(state.state)}`, attrs: { 'aria-hidden': 'true' } });
    r.title = h('span', {
      class: 'runtime-name', id: `rtl-title-${slot}`,
      text: `${entry.display_name || slot} · ${slot}`,
    });
    const content = h('div', {
      class: 'runtime-card-details', id: `rtl-accordion-${slot}`,
    }, r.header = h('header', { class: 'runtime-header', dataset: { status: _lampStatus(state.state) } },
      r.title, _renderStatusStrip(slot, rt, r)), r.body);
    r.card = h('div', {
      class: `runtime-card os-card${state.state === 'UNKNOWN_RUNNING_PROFILE' ? ' recovery-unknown' : ''}`,
      dataset: { slot },
    }, r.buttons, content);
    refs.set(slot, r);
    return r.card;
  }

  function _stabilizeSlotSelection() {
    if (!slotLoadError && !clientSlots.some((s) => s.slot_id === selectedSlot)) selectedSlot = clientSlots[0]?.slot_id ?? null;
  }

  async function _refreshClients() {
    if (!_active() || !rendered || slotReadInFlight) return;
    readCandidates();
    const token = isCurrent, sequence = ++slotReadSequence;
    slotReadInFlight = true;
    if (clientRefresh) clientRefresh.disabled = true;
    try {
      const loaded = await _loadClientSlots();
      if (!_live(token) || sequence !== slotReadSequence) return;
      slotReadInFlight = false;
      const known = new Set(Object.keys(selectedProfiles));
      const focused = doc.activeElement;
      const restoreRefresh = focused === clientRefresh;
      const restoreSelection = Boolean(rootEl.contains?.(focused));
      clientSlots = loaded.slots; slotLoadError = loaded.unavailable;
      _ensureSlotState();
      _restorePersistedState(clientSlots.filter((s) => !known.has(s.slot_id)));
      profiles = mapProfiles(store.getProfiles()); _initProfileSelections();
      renderContent(); updateUI();
      if (restoreSelection) (restoreRefresh || clientSelect.disabled ? clientRefresh : clientSelect)?.focus?.({ preventScroll: true });
    } finally {
      if (sequence === slotReadSequence) slotReadInFlight = false;
      if (_active() && clientRefresh) clientRefresh.disabled = slotReadInFlight;
    }
  }

  function renderContent() {
    if (!rootEl || !specs) return;
    _hideTooltip(); refs = new Map(); _clear(rootEl); _stabilizeSlotSelection();
    clientSelect = h('select', { id: 'runtime-client-select', class: 'os-select', disabled: !clientSlots.length });
    _fillSelect(clientSelect, clientSlots.length ? clientSlots.map((entry) => ({ value: entry.slot_id,
      label: `${entry.display_name || entry.slot_id} · ${entry.slot_id}`, selected: entry.slot_id === selectedSlot }))
      : [{ value: '', label: slotLoadError ? 'Client selection unavailable' : 'No bound clients', selected: true }]);
    clientRefresh = h('button', { id: 'runtime-refresh-clients', class: 'os-btn os-btn-secondary', text: 'Refresh clients', disabled: slotReadInFlight });
    operationStatus = h('p', { id: 'runtime-operation-status', class: 'os-callout runtime-operation-status', attrs: { role: 'status' }, hidden: true });
    const entry = clientSlots.find((s) => s.slot_id === selectedSlot);
    rootEl.appendChild(h('div', { class: 'runtime-launch-content' },
      h('div', { class: 'runtime-client-picker os-section' },
        h('label', { attrs: { for: 'runtime-client-select' }, class: 'os-meta-label', text: 'Configuration client' }), clientSelect, clientRefresh),
      operationStatus,
      entry ? h('div', { class: 'runtime-cards' }, _renderClientCard(entry))
        : h('p', { class: slotLoadError ? 'os-callout' : 'os-empty', dataset: { status: 'unknown' }, text: slotLoadError
          ? 'Client slots could not be read. Use Refresh clients to retry.' : 'No bound, visible internal client slots.' })));
    rendered = true; loadErrorEl = null; _renderLoadError(); _paintCachedFeedback();
  }


  // --- projection ((retired AP-9a) runtime-launch-panel.js:1342-1898) -----------------------

  function _syncSelectionsFromSnapshot() {                   // :348-368
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (!profileId || profileId === '(loading...)') continue;
        if (!ATTRIBUTED_RUNNING.includes(rs.state)) continue;
        const leftTrial = trials.get(slot)?.delete(rt);
        if (leftTrial || selectedProfiles[slot][rt] !== profileId) {
          selectedProfiles[slot][rt] = profileId;
          const r = refs.get(slot);
          if (r && r.rt === rt && r.profileSelect) r.profileSelect.value = profileId;
          if (overrideState[slot] && overrideState[slot][rt]) executeResolvePreview(slot, rt);
        }
      }
    }
  }

  function _persistLastSuccessFromSnapshot() {               // :372-392
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (rs.state === 'READY' && profileId && profileId !== '(loading...)') {
          if (lastSavedReadyProfile[slot][rt] !== profileId) {
            store.setLastSuccess(slot, rt, { profileId, timestamp: p.now() });
            lastSavedReadyProfile[slot][rt] = profileId;
          }
        } else if (rs.state !== 'READY') {
          lastSavedReadyProfile[slot][rt] = null;
        }
      }
    }
  }

  function trialDisplay(slot) {
    const trial = forSlot(slot);
    if (trial?.pending) return { state: 'STARTING', text: 'Trial starting' };
    if (trial?.live) return trial.ready ? { state: 'READY', text: 'Trial READY' }
      : { state: 'UNKNOWN', text: 'Trial detected · readiness unverified' };
    if (trial?.problem && trial.occupancy === 'UNKNOWN')
      return { state: 'UNKNOWN', text: 'Trial unverified' };
    return null;
  }

  function _updateLamps() {                                  // :1517-1546
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const rt = store.getEffectiveRuntime(slot);
      if (!rt) continue;
      const display = trialDisplay(slot);
      const state = display || store.getRuntimeState(slot, rt);
      r.lamp.className = `runtime-lamp os-status-icon ${lampClass(state.state)}`;
      if (r.header) r.header.dataset.status = _lampStatus(state.state);
      if (r.strip) r.strip.dataset.status = _lampStatus(state.state);
      if (r.profileValue) {
        const dto = state.profile ? profiles.find(x => x.profile_id === state.profile) : null;
        const badge = dto && dto.worker_capable ? ' \u{1F41D}' : '';
        r.profileValue.textContent = display ? forSlot(slot).live?.profile_id || 'Trial unverified'
          : activeProfileLabel(state.profile, dto) + badge;
        r.profileValue.title = activeProfileTitle(dto);
      }
    }
  }

  function _updateStateDisplay() {                           // :1548-1568
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      const rt = store.getEffectiveRuntime(slot);
      if (!r || !rt || !r.stateText) continue;
      r.stateText.textContent = trialDisplay(slot)?.text || smartStateText(store.getRuntimeState(slot, rt));
    }
  }

  function _updateProfileDropdowns() {                       // :1370-1408
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      for (const rt of HEAVY_RUNTIMES) {

        const rows = profiles.filter(x => x.runtime === rt && x.client_id === slot);
        const ids = rows.map(x => x.profile_id || x.id);
        const current = selectedProfiles[slot][rt] || null;
        let chosen = current && ids.includes(current) ? current : null;
        if (!chosen && ids.length) {
          const ls = store.getLastSuccess(slot, rt);
          chosen = ls && ls.profileId && ids.includes(ls.profileId) ? ls.profileId : ids[0];
        }
        if (chosen !== current) {
          selectedProfiles[slot][rt] = chosen;
          if (chosen) store.setSelectedProfile(slot, rt, chosen);
          const ov = overrideState[slot] && overrideState[slot][rt];
          if (ov && chosen) {
            ov.lastResolved = null;
            executeResolvePreview(slot, rt);
          }
        }
        if (!r || r.rt !== rt || !r.profileSelect) continue;
        paintCandidates(r, rows, chosen);

      }
    }
  }

  function _updateButtonStates() {                           // :1661-1737
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const trial = forSlot(slot);
      const id = trial?.live?.expected_instance_id;
      const assignment = trial?.assignment_detail;
      r.trialPanel.hidden = !trial || (!id && !trial.pending && !trial.problem && !trialFor(slot, r.rt));
      r.trialState.textContent = trial ? [
        assignment ? 'Assigned · ' + assignment.profile_id : 'Assignment · ' + (trial.assignment || 'unknown'),
        trial.pending ? 'Starting Trial…' : id ? (trial.ready ? 'READY' : 'Running · readiness unverified')
          + ' · ' + trial.live.profile_id + ' · ' + id.slice(0, 12) : 'Device · ' + trial.occupancy,
        trial.problem,
      ].filter(Boolean).join(' — ') : '';
      if (r.instance !== id) {
        r.instance = id; r.prompt.value = ''; r.reply.textContent = '';
      }
      r.trialChat.hidden = !id || !trial.ready;
      r.send.disabled = r.trialChat.hidden || busy.size > 0 || store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';
      const locked = Boolean(physical?.live || physical?.pending) || busy.size > 0 || store.isSelectorLocked(slot)
        || store.getOllama().active !== false || store.getActiveHeavy()?.canStart !== true;
      if (r.runtimeSelect) r.runtimeSelect.disabled = locked;
      const rt = r.rt;
      const heavy = store.getActiveHeavy();
      const opts = _gateOpts(slot, rt);
      const gate = controlGating.decide(heavy, opts);
      r.buttons.title = controlGating.explain(heavy, opts);
      // Reconciled from truth each repaint — this is what clears the '…'.
      for (const [node, decision] of [[r.startBtn, gate.start], [r.stopBtn, gate.stop],
        [r.refreshBtn, gate.refresh]]) {
        node.disabled = decision.disabled;
        node.textContent = node === r.stopBtn && trial?.pending ? 'Cancel Trial'
          : node === r.stopBtn && id ? 'Stop Trial' : decision.label;
        _busyMark(node, decision.label);
      }
      r.redeployBtn.disabled = gate.redeploy.disabled;
      r.redeployBtn.textContent = gate.redeploy.label;
      _busyMark(r.redeployBtn, gate.redeploy.label);
      r.redeployBtn.className = _redeployClass(slot);
      r.redeployBtn.title = _redeployTitle(slot);
      if (r.profileSelect) {
        const state = store.getRuntimeState(slot, rt).state;
        // F185-31: an empty listing (only the placeholder) stays disabled whatever
        // the runtime state; the OFF/STOPPED/ERROR re-enable needs a real option.
        const hasRealOption = Array.from(r.profileSelect.childNodes).some(o => Boolean(o.value) || o.tagName === 'OPTGROUP');
        r.profileSelect.disabled = rt === 'ollama' ? false
          : locked || !hasRealOption || !['OFF', 'STOPPED', 'ERROR'].includes(state);
      }
    }
    _updateControlAxisDisplay();
  }

  function _updateDeployAxis() {                             // panel :1231-1238
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (r && r.deployAxis) _fillDeployAxis(r.deployAxis, slot, r.rt);
    }
  }

  function _updateControlAxisDisplay() {                     // :1746-1803
    const heavy = store.getActiveHeavy();
    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      const host = r && r.controlAxis;
      if (!host) continue;
      const [stateEl, , readyEl] = host.childNodes;
      stateEl.textContent = control;
      stateEl.className = `control-state os-badge control-state-${String(control).toLowerCase()}`;
      stateEl.dataset.status = CONTROL_STATUS[control] || 'unknown';
      readyEl.textContent = `readiness: ${readiness}`;
      let inst = null;
      let diag = null;
      for (const c of host.childNodes) {
        if (c.className === 'control-instance') inst = c;
        if (c.className === 'control-diagnostic') diag = c;
      }
      const full = heavy.instanceId ? String(heavy.instanceId) : '';
      if (full) {
        if (!inst) {
          host.insertBefore(doc.createTextNode(' '), diag);
          inst = h('span', { class: 'control-instance' });
          host.insertBefore(inst, diag);
        }
        inst.textContent = `instance: ${full.length > 12 ? `${full.slice(0, 12)}…` : full}`;
        inst.title = full;
        inst.hidden = false;
      } else if (inst) {
        inst.hidden = true;
      }
      if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
        if (!diag) { diag = h('div', { class: 'control-diagnostic' }); host.appendChild(diag); }
        diag.textContent = heavy.controlDiagnostic;
        diag.title = heavy.controlDiagnostic;
      } else if (diag) {
        _detach(diag);
      }
    }
  }

  function _updateCardTitles() {                        // :1578-1601
    for (const { slot_id: slot, display_name } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const base = `${display_name || slot} · ${slot}`;
      const activeRt = RUNTIME_OPTIONS.find(rt => {
        const s = store.getRuntimeState(slot, rt).state;
        return s && !['OFF', 'STOPPED', 'UNKNOWN', 'UNKNOWN_RUNNING_PROFILE'].includes(s);
      });
      r.title.textContent = activeRt ? `${base} · ${runtimeLabel(activeRt)}` : base;
    }
  }

  function _noticeContent(parts) {
    return h('span', {}, parts.map(x => (typeof x === 'string' ? x : h('strong', { text: x.strong }))));
  }

  function _updateCardNotices() {                            // :1814-1882
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';
    const heavy = store.getActiveHeavy();
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const effRt = store.getEffectiveRuntime(slot);
      const effState = store.getRuntimeState(slot, effRt).state;
      r.card.classList.toggle('recovery-unknown', effState === 'UNKNOWN_RUNNING_PROFILE');

      let parts = null;
      let dismissable = false;
      let status = 'info';                                   // the notice's shape only
      if (stale) {
        parts = ['⚠️ Runtime status unavailable (stale) — controls disabled until it recovers.'];
        status = 'stale';
      } else if (heavy.controlState === 'UNRESOLVED') {
        parts = ['⚠️ The Heavy scope is unresolved — Start is refused. Use ', { strong: 'Refresh' },
          ' to re-observe, or ', { strong: 'Stop' }, '.'];
        status = 'offline';
      } else if (heavy.controlState === 'RECONCILING') {
        parts = ['ℹ️ Startup reconciliation has not concluded — controls stay refused until the scope is known.'];
        status = 'pending';
      } else if (effState === 'UNKNOWN_RUNNING_PROFILE') {
        parts = ['⚠️ A runtime is running but its profile is unresolved.'];
        status = 'degraded';
      } else {
        const pref = store.getPreference(slot);
        if (pref && pref !== effRt && store.isRunning(slot, effRt) && !reconcileDismissed[slot]) {
          parts = ['✅ Running instance restored.'];
          dismissable = true;
          status = 'healthy';
        } else {
          const other = RUNTIME_OPTIONS.find(rt => rt !== effRt && store.isRunning(slot, rt));
          if (other) parts = [`ℹ️ ${runtimeLabel(other)} is still running — select it to stop.`];
        }
      }

      const key = parts ? JSON.stringify([parts, dismissable]) : '';
      if (!parts) {
        if (r.notice) { _detach(r.notice); r.notice = null; r.noticeKey = ''; }
        continue;
      }
      if (r.noticeKey === key) continue;
      if (!r.notice) {
        r.notice = h('div', { class: 'rtl-card-notice os-notice', dataset: { slot } });
        r.card.insertBefore(r.notice, r.card.firstChild);
      }
      _clear(r.notice);
      r.notice.dataset.status = status;
      r.notice.appendChild(_noticeContent(parts));
      if (dismissable) {
        r.notice.appendChild(doc.createTextNode(' '));
        r.notice.appendChild(h('button', {
          class: 'rtl-notice-dismiss os-btn os-btn-secondary os-btn-icon', type: 'button', text: '×', dataset: { slot },
          attrs: { 'aria-label': 'Dismiss', 'data-glyph': 'dismiss' },     // X-3c: the shared dismiss glyph
        }));
      }
      r.noticeKey = key;
    }
  }

  function _updateOllamaDropdown(presentationOnly = false) {                         // :1468-1515
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);

      const ollama = store.getOllama();
      let options;
      let disabled;
      let value = '';
      if (!ollama.active) {
        options = [{ value: '', label: ollama.active === false ? 'Ollama stopped' : 'Ollama status unknown' }];
        disabled = true;
      } else {
        const models = ollama.models || [];
        if (models.length === 0) {
          options = [{ value: '', label: 'No models installed' }];
          disabled = true;
        } else {
          const ids = models.map(m => m.id || m.display);
          const remembered = selectedProfiles[slot].ollama || store.getSelectedProfile(slot, 'ollama');
          const chosen = remembered && ids.includes(remembered) ? remembered : ids[0];
          if (!presentationOnly) selectedProfiles[slot].ollama = chosen;
          value = chosen;
          disabled = false;
          options = models.map(m => ({
            value: m.id || m.display, label: m.display || m.id, selected: (m.id || m.display) === chosen,
          }));
        }
      }
      if (!r || r.rt !== 'ollama' || !r.profileSelect) continue;
      const select = r.profileSelect;
      const signature = `${disabled ? 'd' : 'e'}|${value}|${JSON.stringify(options)}`;
      if (select.dataset.ollamaSig !== signature) {
        _fillSelect(select, options);
        if (value) select.value = value;
        select.dataset.ollamaSig = signature;
      }
      select.disabled = disabled;
    }
  }

  function _renewResolvePreviews() {                         // :1441-1452
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const state = overrideState[slot] && overrideState[slot][rt];
        if (!state || !selectedProfiles[slot][rt]) continue;
        state.lastResolved = null;
        executeResolvePreview(slot, rt);
      }
    }
  }

  function _renewPreviewsOnRecovery() {                      // :1422-1432
    const quality = store.getStatusQuality();
    const wasStale = lastStatusQuality === 'UNKNOWN_STATUS_STALE';
    lastStatusQuality = quality;
    if (wasStale && quality !== 'UNKNOWN_STATUS_STALE') _renewResolvePreviews();
  }

  function updateUI(presentationOnly = false) {                                      // :1342-1356 (build notice: app/entry.js)
    if (!rendered || !_active()) return;
    _updateLamps();
    _updateStateDisplay();
    if (!presentationOnly) _updateProfileDropdowns();
    else {
      const r = refs.get(selectedSlot);
      if (r?.assessment) paintCandidates(r, _profileRows(r.slot, r.rt), selectedProfiles[r.slot][r.rt]);
    }
    _updateDeployAxis();
    _updateButtonStates();
    _updateCardTitles();
    _updateCardNotices();
    _updateOllamaDropdown(presentationOnly);
    if (!presentationOnly) { _updateStickyNotices(); _renewPreviewsOnRecovery(); }
    _paintCachedFeedback();
  }

  function _onSnapshot(token) {                              // :201-212
    if (!_live(token) || !rendered) return;
    profiles = mapProfiles(store.getProfiles());
    if (selectedSlot && refs.get(selectedSlot)?.rt !== store.getEffectiveRuntime(selectedSlot)) renderContent();
    _syncSelectionsFromSnapshot();
    _persistLastSuccessFromSnapshot();
    updateUI();
    _announceProfileChange();
  }

  // --- commands ((retired AP-9a) runtime-launch-panel.js:647-1099) ---------------------------

  function _begin(name) {                                    // :669-677
    busy.add(name);
    if (_active() && rendered) _updateButtonStates();      // disabled + '…' while in flight
  }


  /**
   * Run one command: gate first, then exactly one call, typed outcome, settle.
   * `call` returns a promise; `read(body)` turns the body into an outcome;
   * `verb` words a thrown error.
   */
  async function _command(slot, rt, name, verb, call, read, after) {
    const token = isCurrent;
    if (!_live(token)) return;
    if (busy.has(name)) return;                             // one call per click
    const decision = _gate(slot, rt)[name];
    if (decision.disabled) {                                // gating before any call
      _say(slot, rt, { kind: OUTCOME.REFUSED, level: 'warning',
        text: `${verb} is not available: ${controlGating.explain(store.getActiveHeavy(), _gateOpts(slot, rt))}` });
      return;
    }
    if (typeof call !== 'function') {
      _say(slot, rt, { kind: OUTCOME.FAILURE, level: 'error', text: `${verb} failed: this view has no transport for it.` });
      return;
    }
    _begin(name);
    let outcome;
    try {
      outcome = read(await call());
      if (rt === 'ollama' && name !== 'refresh') await store.pokePoll();
    } catch (e) {
      outcome = _errorOutcome(verb, e);
    } finally {
      busy.delete(name);
    }
    if (typeof after === 'function') outcome = await after(outcome);
    if (rt !== 'ollama') store.pokePoll();
    if (!disposed) {
      if (rendered && _active()) _updateButtonStates();
      _say(slot, rt, outcome);
    }
  }

  function handleStart(slot, rt) {
    if (trialFor(slot, rt)) {
      const selected = selectedTrial(slot, rt);
      if (!selected) return;
      return _command(slot, rt, 'start', 'Start', () => heavyClient.trial('start', selected),
        () => ({ kind: OUTCOME.IN_PROGRESS, level: 'info', text: 'Trial requested. Checking execution…' }),
        async outcome => { await readTrial(); return outcome; });
    }
    if (rt === 'ollama') {
      return _command(slot, rt, 'start', 'Start',
        heavyClient.ollamaStart && (() => heavyClient.ollamaStart()),
        (body) => (body && body.status === 'started'
          ? { kind: OUTCOME.IN_PROGRESS, level: 'info', text: 'Ollama daemon starting...' }
          : { kind: OUTCOME.UNCONFIRMED, level: 'warning',
            text: `Ollama start not confirmed: the Router answered ${(body && body.status) || 'no status'}.` }));
    }
    const profileId = selectedProfiles[slot] && selectedProfiles[slot][rt];
    const state = overrideState[slot] && overrideState[slot][rt];
    if (!profileId) {
      _say(slot, rt, { kind: OUTCOME.FAILURE, level: 'error', text: 'No profile selected' });
      return Promise.resolve();
    }
    if (!state || !state.lastResolved || state.lastResolved.status !== 'ok'
        || state.lastResolved.validated !== true) {
      // No Start goes out without a validated preview; ask for one (:728-741).
      _renewResolvePreviews();
      _say(slot, rt, { kind: OUTCOME.IN_PROGRESS, level: 'info',
        text: 'Validating launch parameters… try Start again in a moment.' });
      return Promise.resolve();
    }
    const overrides = getApiOverrides(slot, rt);
    const hasOverrides = Object.keys(overrides).length > 0;
    return _command(slot, rt, 'start', 'Start',
      heavyClient.load && (() => heavyClient.load(profileId, hasOverrides ? overrides : null)),
      (body) => (body && body.status === 'accepted'
        ? { kind: OUTCOME.IN_PROGRESS, level: 'info', text: `Loading ${profileId}...` }
        : { kind: OUTCOME.UNCONFIRMED, level: 'warning',
          text: `Start not confirmed: the Router answered ${(body && body.status) || 'no status'} for ${profileId}.` }));
  }

  function handleStop(slot, rt) {                            // :767-803, :1086-1099
    const target = forSlot(slot);
    if (target?.pending || target?.live) {
      return _command(slot, rt, 'stop', 'Stop', () => target.pending
        ? heavyClient.trial('cancel/' + encodeURIComponent(target.pending)) : heavyClient.trial('stop', target.live),
      body => ({ kind: OUTCOME.IN_PROGRESS, level: 'info',
        text: body.outcome === 'OFF' ? 'Trial instance stopped.' : 'Cancellation requested. Checking execution…' }),
      async outcome => { await readTrial(); return outcome; });
    }
    if (rt === 'ollama') {
      return _command(slot, rt, 'stop', 'Stop',
        heavyClient.ollamaStop && (() => heavyClient.ollamaStop()),
        (body) => (body && body.status === 'stopped'
          ? { kind: OUTCOME.IN_PROGRESS, level: 'info', text: 'Ollama daemon stopping...' }
          : { kind: OUTCOME.UNCONFIRMED, level: 'warning',
            text: `Ollama stop not confirmed: the Router answered ${(body && body.status) || 'no status'}.` }));
    }
    return _command(slot, rt, 'stop', 'Stop',
      heavyClient.stop && (() => heavyClient.stop()),
      (body) => {
        // `ok: true` does NOT mean "gone"; `reason` is an UNVERIFIED stop.
        if (body && body.ok === true && !body.reason) {
          return { kind: OUTCOME.IN_PROGRESS, level: 'info', text: 'Stopping...' };
        }
        if (body && body.reason) {
          return { kind: OUTCOME.UNCONFIRMED, level: 'warning', text: `Stop: ${body.reason}` };
        }
        return { kind: OUTCOME.UNCONFIRMED, level: 'warning',
          text: 'Stop not confirmed: the Router did not report ok.' };
      });
  }

  function handleRefresh(slot, rt) {                         // :813-876
    if (forSlot(slot)?.live || trialFor(slot, rt) || forSlot(slot)?.problem) {
      return _command(slot, rt, 'refresh', 'Refresh', () => heavyClient.refresh(),
        () => ({ kind: OUTCOME.IN_PROGRESS, level: 'info', text: 'Trial observation refreshed.' }),
        async outcome => { readCandidates(); return outcome; });
    }
    if (rt === 'ollama') {
      return _command(slot, rt, 'refresh', 'Refresh', () => store.pokePoll(), () => {
        const active = store.getOllama().active;
        return typeof active === 'boolean'
          ? { kind: OUTCOME.SUCCESS, level: 'info', text: active ? 'Ollama is active.' : 'Ollama is stopped.' }
          : { kind: OUTCOME.UNCONFIRMED, level: 'warning', text: 'Ollama status unknown.' };
      });
    }
    return _command(slot, rt, 'refresh', 'Refresh',
      heavyClient.refresh && (() => heavyClient.refresh()),
      (body) => {
        const said = controlReadinessText(body && body.control_state, body && body.readiness);
        return {
          kind: said.known ? OUTCOME.SUCCESS : OUTCOME.UNCONFIRMED,
          level: said.fault || !said.known ? 'warning' : 'info',
          text: `Refreshed: ${said.text}`, title: said.raw, refreshed: true,
        };
      },
      async (outcome) => {
        if (!outcome.refreshed) return outcome;
        _renewResolvePreviews();
        return withListingReload(outcome, await _reloadProfiles());
      });
  }

  async function _reloadProfiles() {
    readCandidates();
    if (typeof store.reloadProfiles !== 'function') return true;
    let ok = false;
    try { ok = await store.reloadProfiles(); } catch (e) { ok = false; }
    if (ok) {
      profileLoadError = null;
      if (rendered && _active()) _renderLoadError();
    }
    return ok;
  }

  async function handleRedeploy(slot) {                      // :941-993
    const rt = store.getEffectiveRuntime(slot);
    const token = isCurrent;
    if (!_live(token)) return;
    if (busy.size > 0) return;
    if (_gate(slot, rt).redeploy.disabled) {
      _say(slot, rt, { kind: OUTCOME.REFUSED, level: 'warning',
        text: `Redeploy is not offered: ${classifyBundleSignal(profiles, slot).hint}` });
      return;
    }
    if (!runtimeClient || typeof runtimeClient.deployClientBundle !== 'function') {
      _say(slot, rt, { kind: OUTCOME.FAILURE, level: 'error', text: 'Redeploy failed: this view has no transport for it.' });
      return;
    }
    if (!p.confirm(REDEPLOY_CONFIRM_TEXT(slot))) return;
    if (!_live(token)) return;
    _begin('redeploy');
    let outcome;
    try {
      outcome = redeployOutcome(slot, await runtimeClient.deployClientBundle(slot));
    } catch (e) {
      outcome = redeployErrorOutcome(e);
    } finally {
      busy.delete('redeploy');
    }
    // ANY completed outcome reloads the listing exactly once (:983-991).
    outcome = withListingReload(outcome, await _reloadProfiles());
    if (!disposed) { _say(slot, rt, outcome); if (_active()) updateUI(); }
  }

  // --- Panel-API ((retired AP-9a) runtime-launch-panel.js:2005-2052), read-only ---------------

  function getActiveRuntime(slotId) {
    if (!slotId) return null;
    for (const rt of RUNTIME_OPTIONS) {
      if (store.getRuntimeState(slotId, rt).state === 'READY') return rt;
    }
    return null;
  }

  function getActiveModelId(slotId) {
    const rt = getActiveRuntime(slotId);
    if (!rt) return null;
    const sel = selectedProfiles[slotId] || {};
    if (rt === 'ollama') return sel.ollama || store.getSelectedProfile(slotId, 'ollama') || null;
    const profileId = sel[rt] || store.getSelectedProfile(slotId, rt) || store.getRuntimeState(slotId, rt).profile;
    if (!profileId) return null;
    const dto = profiles.find(x => x.profile_id === profileId);
    return (dto && dto.model_id) || profileId;
  }

  function isReady(slotId) {
    return getActiveRuntime(slotId) !== null;
  }

  // --- operator input (delegated; panel :524-566, overrides :131-166) --------

  function handleRuntimeSelect(slot, runtime) {
    if (!RUNTIME_OPTIONS.includes(runtime)) return;
    store.setManualRuntime(slot, runtime);
    if (!_active()) return;
    renderContent();
    updateUI();
    if (HEAVY_RUNTIMES.includes(runtime) && selectedProfiles[slot] && selectedProfiles[slot][runtime]) {
      executeResolvePreview(slot, runtime);
    }
  }

  function handleProfileChange(slot, rt, value) {
    if (rt !== 'ollama') {
      const productive = _profileRows(slot, rt).some(row => row.id === value);
      const trial = candidates?.some(row => row.runtime === rt && trialKey(row) === value);
      if (trial && !productive) {
        if (!trials.has(slot)) trials.set(slot, new Map());
        trials.get(slot).set(rt, value);
        bindings.set(slot + '/' + rt, JSON.stringify(assigned(slot, rt)));
        // A pending productive edit must not replay after a round trip through Trial.
        const key = `${slot}-${rt}`;
        _cancel(debounce.get(key));
        debounce.delete(key);
        previewSeq[key] = (previewSeq[key] || 0) + 1;
        overrideState[slot][rt].resolving = false;
        _updateResolvingUI(slot, rt, false);
        updateUI();
        return;
      }
      if (!productive || trial) return;
      trials.get(slot)?.delete(rt);
    }
    selectedProfiles[slot][rt] = value;
    store.setSelectedProfile(slot, rt, value);
    if (overrideState[slot] && overrideState[slot][rt]) {
      _sanitizeOverrideForProfileCeiling(slot, rt);
      overrideState[slot][rt].lastResolved = null;
      _updateResolvedUI(slot, rt);
      executeResolvePreview(slot, rt);
    }
    updateUI();
  }

  function handleLowLevelChange(slot, rt, paramId, target) {
    if (trialFor(slot, rt)) return;
    let value;
    if (target.type === 'checkbox') value = target.checked;
    else value = target.value !== '' ? parseFloat(target.value) : null;
    overrideState[slot][rt][paramId] = value;
    _persistOverrides(slot, rt);
    triggerResolvePreview(slot, rt, RUNTIME_OVERRIDE_DEBOUNCE_MS);
  }

  function _slotOf(target, field) {
    for (const [slot, r] of refs) if (r[field] === target) return slot;
    return null;
  }

  function _onChange(event) {
    if (!_active() || !rendered) return;
    const t = event.target;
    if (t === clientSelect) {
      if (clientSlots.some((s) => s.slot_id === t.value) && t.value !== selectedSlot) {
        selectedSlot = t.value; renderContent(); updateUI(true); clientSelect.focus?.({ preventScroll: true });
      }
      return;
    }
    if (t.disabled) {
      const r = refs.get(selectedSlot);
      if (r && t === r.runtimeSelect) t.value = r.rt;
      if (r && t === r.profileSelect) t.value = trialFor(r.slot, r.rt) || selectedProfiles[r.slot][r.rt] || '';
      return;
    }
    let slot = _slotOf(t, 'runtimeSelect');
    if (slot) { handleRuntimeSelect(slot, t.value); refs.get(slot)?.runtimeSelect?.focus?.({ preventScroll: true }); return; }
    slot = _slotOf(t, 'profileSelect');
    if (slot) { handleProfileChange(slot, refs.get(slot).rt, t.value); return; }
    slot = _slotOf(t, 'kvSelect');
    if (slot) handleLowLevelChange(slot, refs.get(slot).rt, 'kv_cache_budget', t);
  }

  function _onToggle(event) {                                // panel :1902-1934
    const t = event.target;
    const slot = _slotOf(t, 'paramGroup');
    if (slot && !trialFor(slot, refs.get(slot).rt)) store.setParamGroupOpen(slot, refs.get(slot).rt, t.open);
  }

  function _onClick(event) {
    const t = event.target;
    if (!_active() || !rendered) return;
    if (t === clientRefresh) { _refreshClients(); return; }
    for (const [slot, r] of refs) {                          // panel :570-617
      if (t === r.send) {
        const instance = forSlot(slot)?.live, prompt = r.prompt.value.trim();
        if (!instance || !prompt || r.send.disabled || !physical.ready) return;
        busy.add('chat'); _updateButtonStates();
        r.reply.textContent = 'Waiting for a reply…';
        heavyClient.trial('chat', { instance, prompt }).then(answer => {
          if (r.instance === instance.expected_instance_id && answer.instance?.expected_instance_id === r.instance)
            r.reply.textContent = answer.content || 'Empty reply.';
        }).catch(() => {
          if (r.instance === instance.expected_instance_id)
            r.reply.textContent = 'Trial reply unavailable. Refresh to verify the instance.';
        })
          .finally(() => { busy.delete('chat'); if (_active()) readTrial(); });
        return;
      }
      const which = t === r.startBtn ? 'start' : t === r.stopBtn ? 'stop'
        : t === r.refreshBtn ? 'refresh' : t === r.redeployBtn ? 'redeploy' : null;
      if (!which) continue;
      if (typeof event.preventDefault === 'function') event.preventDefault();
      if (typeof event.stopPropagation === 'function') event.stopPropagation();
      // No reliance on `disabled`: the handler asks the gate itself.
      if (which === 'start') handleStart(slot, r.rt);
      else if (which === 'stop') handleStop(slot, r.rt);
      else if (which === 'refresh') handleRefresh(slot, r.rt);
      else handleRedeploy(slot);
      return;
    }
    if (!t || !t.classList || !t.classList.contains('rtl-notice-dismiss')) return;
    const slot = t.dataset && t.dataset.slot;
    const r = slot && refs.get(slot);
    if (!r) return;
    reconcileDismissed[slot] = true;
    if (r.notice) _detach(r.notice);
    r.notice = null;
    r.noticeKey = '';
  }

  // --- tooltips (panel :1938-1997), body overlay owned by the view -------------

  function _onMouseEnter(event) {
    const t = event.target;
    if (!t || !t.classList || !t.classList.contains('param-info')) return;
    const raw = t.dataset && t.dataset.tooltip;
    if (!raw) return;
    let data;
    try { data = JSON.parse(decodeURIComponent(raw)); } catch (e) { return; }
    _hideTooltip();
    const line = (label, value) => h('p', {}, h('strong', { text: `${label}:` }), ` ${value || ''}`);
    tooltip = h('div', { class: 'param-tooltip', id: 'active-tooltip' },
      line('What', data.what), line('Tradeoff', data.tradeoff), line('When', data.when));
    doc.body.appendChild(tooltip);
    if (typeof t.getBoundingClientRect === 'function') {
      const rect = t.getBoundingClientRect();
      tooltip.style.top = `${rect.bottom + 8}px`;
      tooltip.style.left = `${rect.left}px`;
    }
  }

  function _hideTooltip() {
    if (tooltip) _detach(tooltip);
    tooltip = null;
  }

  // --- D2 port -----------------------------------------------------------

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;
    rootEl = h('div', { id: 'runtime-launch-container' });   // panel :105-107
    root.appendChild(rootEl);
    _on(rootEl, 'change', _onChange);
    _on(rootEl, 'toggle', _onToggle, true);                    // toggle does not bubble
    _on(rootEl, 'click', _onClick);
    _on(rootEl, 'mouseenter', _onMouseEnter, true);
    _on(rootEl, 'mouseleave', _hideTooltip, true);
  }

  async function activate(ctx = {}) {                        // panel :118-171
    const token = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !token()) return;          // late activation: nothing
    if (isCurrent) return;                                 // idempotent: one subscription
    isCurrent = token;
    rendered = false;
    candidates = null;
    physical = null;
    readCandidates();
    // ONE subscription, taken now on the current activation. subscribe() does
    // not emit (D6); snapshots before the first render are ignored.
    unsubscribe = store.subscribe(() => _onSnapshot(token));
    // Back in the foreground → re-poll the status snapshot, only while current.
    // Not heavyClient.refresh(): that is operator-triggered only (panel :805-812).
    offVisibility = p.onVisibilityChange((visible) => {
      if (visible !== false && _live(token)) store.pokePoll();
    });

    const sequence = ++slotReadSequence;
    slotReadInFlight = true;
    const loadedSlots = await _loadClientSlots();
    if (!_live(token) || sequence !== slotReadSequence) return;
    slotReadInFlight = false;
    clientSlots = loadedSlots.slots; slotLoadError = loadedSlots.unavailable;
    _ensureSlotState();
    const loaded = await _loadSpecs();
    if (!_live(token)) return;
    specs = loaded;
    try {
      await store.ensureProfiles();
      profileLoadError = null;
    } catch (e) {
      // Keep whatever lane the store holds, and say so (F185-20e).
      profileLoadError = (e && e.message) || 'unknown error';
    }
    if (!_live(token)) return;
    profiles = mapProfiles(store.getProfiles());
    _restorePersistedState();
    _initProfileSelections();
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) _sanitizeOverrideForProfileCeiling(slot, rt);
    }
    renderContent();
    store.pokePoll();                                      // :147
    updateUI();
    for (const { slot_id: slot } of clientSlots) {           // :163-170
      const rt = store.getEffectiveRuntime(slot);
      if (HEAVY_RUNTIMES.includes(rt) && selectedProfiles[slot][rt]) executeResolvePreview(slot, rt);
    }
  }

  function deactivate() {                                    // panel :173-195
    // Safe whether or not activate() ran or finished; form state stays.
    isCurrent = null;
    if (unsubscribe) unsubscribe();
    unsubscribe = null;
    if (typeof offVisibility === 'function') offVisibility();
    offVisibility = null;
    debounce.forEach((id) => _cancel(id));
    debounce.clear();
    timeouts.forEach((id) => p.clearTimeout(id));
    timeouts.clear();
    for (const entry of feedbackState.values()) entry.timer = null;
    for (const slot of Object.keys(overrideState)) {
      for (const rt of HEAVY_RUNTIMES) overrideState[slot][rt].resolving = false;
    }
    _hideTooltip();
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    domListeners.forEach(([node, type, fn, capture]) => node.removeEventListener(type, fn, capture));
    domListeners.length = 0;
    _detach(rootEl);
    refs = new Map(); feedbackState.clear(); latestFeedback = null;
  }

  void navigate; void config;   // accepted for the bootstrap ctx; no consumer here
  return { mount, activate, deactivate, dispose, getActiveRuntime, getActiveModelId, isReady };
}
