// @os-organism-proof ec_ui.runtime.oracle
// RuntimeLaunch preference sanitizer contract. Run with Node's built-in test runner.

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const values = new Map();
global.localStorage = {
  getItem: (key) => values.has(key) ? values.get(key) : null,
  setItem: (key, value) => values.set(key, String(value)),
  removeItem: (key) => values.delete(key),
};
global.window = {};

// BL-185 AP-4c-1: the store is native ESM. This suite's store keeps reading the
// `values` map above through the storage option the global localStorage filled.
const { RuntimeStatusStore: EsmRuntimeStatusStore } = require('../services/runtime-status-store.js');
const RuntimeStatusStore = class extends EsmRuntimeStatusStore {
  constructor(opts = {}) { super({ storage: global.localStorage, ...opts }); }
};

function statusStoreWithOneSlot() {
  const store = makeStore();
  store._slots = [{ slot_id: 'internal_2', display_name: 'Spark' }];
  store._ensureSlotStates();
  return store;
}

// BL-185 AP-9a: the renderer/overrides mixins these oracles were written
// against are retired. Their closed maps and pure helpers live on as same-name
// exports of the final Runtime view, which is what the oracles now read.
const finalView = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'views', 'runtime', 'runtime-view.js')).href);

function makeStore() {
  return new RuntimeStatusStore({ runtimeClient: {}, heavyClient: {}, accessClient: {} });
}

test('legacy override keys are pruned and only kv_cache_budget survives', () => {
  values.set('gepetto.rtl.internal_2.overrides.vllm', JSON.stringify({
    kv_cache_budget: 0.7,
    max_context: 32768,
    kv_cache_dtype: 'auto',
    worker_context: 8192,
  }));
  const result = makeStore().getOverrides('internal_2', 'vllm');
  assert.deepStrictEqual(result, { kv_cache_budget: 0.7 });
  assert.strictEqual(
    values.get('gepetto.rtl.internal_2.overrides.vllm'),
    JSON.stringify({ kv_cache_budget: 0.7 }),
  );
});

test('legacy-only and malformed override bundles are removed', () => {
  const key = 'gepetto.rtl.internal_2.overrides.vllm';
  values.set(key, JSON.stringify({ max_context: 32768 }));
  assert.strictEqual(makeStore().getOverrides('internal_2', 'vllm'), null);
  assert.ok(!values.has(key));
  values.set(key, '{bad json');
  assert.strictEqual(makeStore().getOverrides('internal_2', 'vllm'), null);
  assert.ok(!values.has(key));
});

test('writers persist only finite kv_cache_budget and profile-only history', () => {
  const store = makeStore();
  store.setOverrides('internal_2', 'vllm', {
    kv_cache_budget: 0.8,
    max_context: 32768,
  });
  assert.strictEqual(
    values.get('gepetto.rtl.internal_2.overrides.vllm'),
    JSON.stringify({ kv_cache_budget: 0.8 }),
  );
  store.setLastSuccess('internal_2', 'vllm', {
    profileId: 'vllm-a', timestamp: 123, overrides: { kv_cache_budget: 0.8 },
  });
  assert.deepStrictEqual(store.getLastSuccess('internal_2', 'vllm'), {
    profileId: 'vllm-a', timestamp: 123,
  });
});

test('API override projection cannot transport retired keys', async () => {
  const f = await rtFixture();
  f.store.getOverrides = () => ({
    kv_cache_budget: 0.8,
    max_context: 32768,
    kv_cache_dtype: 'auto',
    worker_context: 8192,
  });
  await f.activate();
  const projected = f.heavy.requests[0].overrides;
  assert.deepStrictEqual({ ...projected }, { kv_cache_budget: 0.8 });
});

test('ERROR without an active profile or runtime is not unknown-running', () => {
  const store = statusStoreWithOneSlot();
  store._applyHeavy({ state: 'ERROR', active_profile_id: null, active_runtime: null });
  assert.strictEqual(store.getActiveHeavy().state, 'ERROR');
  assert.strictEqual(store.getRuntimeState('internal_2', 'vllm').state, 'OFF');
  assert.strictEqual(store.getRuntimeState('internal_2', 'tensorrt').state, 'OFF');
});

test('STARTING remains attributable to the requested typed profile', () => {
  const store = statusStoreWithOneSlot();
  store._profiles = [{
    profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
  }];
  store._applyHeavy({ state: 'STARTING', active_profile_id: 'vllm-a' });
  assert.deepStrictEqual(store.getRuntimeState('internal_2', 'vllm'), {
    state: 'STARTING',
    profile: 'vllm-a',
    healthChecks: null,
    last_error: null,
  });
});

test('active Heavy evidence with an unknown profile enters genuine recovery', () => {
  const store = statusStoreWithOneSlot();
  store._unknownProfileRetryDone = true;
  store._applyHeavy({
    state: 'READY', active_runtime: 'vllm', active_profile_id: 'missing-profile',
  });
  assert.strictEqual(
    store.getRuntimeState('internal_2', 'vllm').state,
    'UNKNOWN_RUNNING_PROFILE',
  );
});

test('selector choices start at Registry ceiling and descend by 0.1 to Agent minimum', async () => {
  const choices = (await finalView).buildKvCacheBudgetChoices(
    0.85, [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85],
  );
  assert.deepStrictEqual(Array.from(choices), [0.85, 0.75, 0.65, 0.55]);
  assert.ok(choices.every(value => value <= 0.85));
});

test('rendered KV control is a discrete optional selector with ceiling first', async () => {
  const f = await rtFixture();          // vllm-a: kv_cache_budget_ui_max 0.85
  await f.activate();
  f.heavy.requests[0].resolve({
    status: 'ok',
    validated: true,
    ui_schema: { constraints: { kv_cache_budget: {
      allowed: [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85],
    } } },
  });
  await rtSettle();
  const kv = f.byId('internal_2-vllm-kv_cache_budget');
  assert.strictEqual(kv.tagName, 'SELECT');
  assert.ok(!rtByClass(f.root, 'param-input').some(n => n.tagName === 'INPUT' && n.type === 'number'),
    'no free number input');
  assert.deepStrictEqual(rtOptionValues(kv), ['0.85', '0.75', '0.65', '0.55', '']);
  assert.match(kv.childNodes[kv.childNodes.length - 1].textContent, /Device Spec default/);
});

test('the exact AP-X-2 failed-resolve status renders ERROR, never unknown-running', () => {
  // Verbatim /api/heavy/status after the real refused load: the launch never
  // reached _start_phase, so Heavy supplies no active identifiers. Attributing
  // a phantom running runtime here is what showed the operator a false
  // recovery state on top of an ordinary failure.
  const store = statusStoreWithOneSlot();
  store._applyHeavy({
    state: 'ERROR',
    active_profile_id: null,
    active_runtime: null,
    since: '2026-09-01T15:33:38.529682+00:00',
    last_error: 'AGENT_RESOLVE_INVALID: qualified launch did not validate [UNSUPPORTED_OVERRIDE(max_context)]',
    health_checks: null,
    warnings: [],
  });

  assert.strictEqual(store.getActiveHeavy().state, 'ERROR');
  for (const rt of ['vllm', 'tensorrt']) {
    const s = store.getRuntimeState('internal_2', rt);
    assert.strictEqual(s.state, 'OFF');
    assert.notStrictEqual(s.state, 'UNKNOWN_RUNNING_PROFILE');
  }
});

test('unknown-running still requires real active evidence', () => {
  // The guard must not have been widened into "never unattributable": a Heavy
  // lane that DOES report an active runtime it cannot attribute still needs the
  // recovery control.
  const store = statusStoreWithOneSlot();
  store._unknownProfileRetryDone = true;
  store._applyHeavy({
    state: 'READY', active_runtime: 'vllm', active_profile_id: 'not-in-registry',
  });
  assert.strictEqual(
    store.getRuntimeState('internal_2', 'vllm').state,
    'UNKNOWN_RUNNING_PROFILE',
  );
});

test('UI assets are served with revalidation, so a stale panel cannot persist', () => {
  // The served bytes were correct throughout the AP-X-2 failure; the browser
  // simply never asked for them again. Without an explicit Cache-Control the
  // client applies heuristic freshness and can run retired UI code for as long
  // as it likes — which is how a pre-AP-6 panel kept emitting `max_context`.
  const caddyfile = fs.readFileSync(
    path.join(__dirname, '..', '..', '..', 'caddy', 'Caddyfile'), 'utf8',
  );
  // lastIndexOf: the phrase also appears in the file's top route summary, and
  // that prose mentions file_server, which would invert the ordering check.
  const uiHandler = caddyfile.slice(caddyfile.lastIndexOf('UI Static Files'));
  assert.match(uiHandler, /header\s+Cache-Control\s+"no-cache"/);
  assert.ok(
    uiHandler.indexOf('header') < uiHandler.indexOf('file_server'),
    'the header directive must be inside the UI handler, before file_server',
  );
});

// ---------------------------------------------------------------------------
// The deploy axis is keyed on the reason code, and the set is closed
// ---------------------------------------------------------------------------

// The ten members of `DeployReason` in os_organism/EC/router/core/deploy_state.py,
// written out rather than derived: this test does not read the Python enum, so
// a backend member added without updating this copy and the map is NOT caught
// here. Keep both in step with the enum: an operator must never be shown a
// blank where an action should be, and the UI must not invent one either.
const DEPLOY_REASON_CODES = [
  'AGENT_INVENTORY_INCOMPLETE',
  'AGENT_TOO_OLD',
  'AGENT_UNREACHABLE',
  'CLIENT_UNBOUND',
  'PROFILE_ABSENT_ON_DEVICE',
  'PROFILE_NOT_PROJECTABLE',
  'REGISTRY_ROW_NOT_GENERATABLE',
  'REVISION_MATCHES',
  'REVISION_MISMATCH',
  'REVISION_NOT_REPORTED',
];

test('every reason code carries a usable detail, and only DEPLOYED needs no action', async () => {
  const map = (await finalView).DEPLOY_REASON_ACTIONS;
  for (const code of DEPLOY_REASON_CODES) {
    assert.ok(map[code].detail.trim(), `${code} has no detail`);
    if (code === 'REVISION_MATCHES') {
      // The device holds what the Registry describes; there is nothing to do,
      // and inventing an action would be noise on the one good state.
      assert.strictEqual(map[code].text, '');
    } else {
      assert.ok(map[code].text.trim(), `${code} has no next action`);
    }
  }
});

test('the action is keyed on the reason, so one state can demand opposite actions', async () => {
  // The property the concept asks for. All five of these are UNVERIFIED;
  // a state-keyed map would give them one sentence and leave an operator
  // waiting on a device that will never answer.
  const map = (await finalView).DEPLOY_REASON_ACTIONS;
  const unverified = [
    'CLIENT_UNBOUND', 'AGENT_UNREACHABLE', 'AGENT_TOO_OLD',
    'REVISION_NOT_REPORTED', 'AGENT_INVENTORY_INCOMPLETE',
  ];
  const actions = new Set(unverified.map(code => map[code].text));
  assert.ok(actions.size >= 4, 'UNVERIFIED reasons collapsed to one action');
  // The two the WO calls out by name: transient versus structural.
  assert.match(map.AGENT_UNREACHABLE.text, /device/i);
  assert.match(map.AGENT_TOO_OLD.text, /agent/i);
  assert.notStrictEqual(map.AGENT_UNREACHABLE.text, map.AGENT_TOO_OLD.text);
  // The three that mean the bundle has to go out again.
  for (const code of ['REVISION_NOT_REPORTED', 'PROFILE_ABSENT_ON_DEVICE', 'REVISION_MISMATCH']) {
    assert.match(map[code].text, /redeploy/i, code);
  }
  // And the two that never reached a device, which name a Registry column.
  for (const code of ['REGISTRY_ROW_NOT_GENERATABLE', 'PROFILE_NOT_PROJECTABLE']) {
    assert.match(map[code].text, /registry row/i, code);
    assert.strictEqual(map[code].naming, 'field');
  }
});

// ---------------------------------------------------------------------------
// The client keeps a dict `detail` instead of discarding it
// ---------------------------------------------------------------------------

// BL-185 AP-4c-1: both are native ESM; the suite reads them off one object as before.
const heavyContext = {
  HeavyClient: require('../services/heavy-client.js').HeavyClient,
  OsApiClient: require('../services/api-client.js').OsApiClient,
};

function heavyClient() {
  return new heavyContext.HeavyClient();
}

function response(status, body) {
  return { status, ok: false, json: async () => body };
}

test('BL152 a dict detail survives as .refusal with its message as .detail', () => {
  // `router/api/heavy.py::_deploy_refusal_detail`. Before AP-4 this function
  // tested `typeof raw === 'string'` and dropped everything else, so the ONE
  // refusal carrying machine-readable reasons was the one reduced to
  // "Load failed" — the operator was told less, the worse the failure.
  const detail = {
    error: 'deploy_state_refused',
    profile_id: 'vllm-a',
    message: 'Refusing to start vllm-a: the device does not have it (NOT_DEPLOYED/PROFILE_ABSENT_ON_DEVICE)',
    deploy_state: 'NOT_DEPLOYED',
    deploy_reason: 'PROFILE_ABSENT_ON_DEVICE',
    source_code: '',
    field: '',
  };
  return heavyClient()._errorFromResponse(response(409, { detail }), 'Load failed')
    .then(error => {
      assert.strictEqual(error.status, 409);
      assert.deepStrictEqual(error.refusal, detail);
      assert.strictEqual(error.detail, detail.message);
      assert.strictEqual(error.message, detail.message);
      assert.notStrictEqual(error.message, 'Load failed');
    });
});

test('BL152 a string detail behaves exactly as it did before', () => {
  return heavyClient()
    ._errorFromResponse(response(409, { detail: '  Another operation in progress  ' }), 'Load failed')
    .then(error => {
      assert.strictEqual(error.detail, 'Another operation in progress');
      assert.strictEqual(error.refusal, null);
      assert.strictEqual(error.message, 'Another operation in progress');
    });
});

test('BL152 a body with no usable detail still falls back, and says nothing false', () => {
  const cases = [{}, { detail: '' }, { detail: null }, { detail: ['a'] }];
  return Promise.all(cases.map(body =>
    heavyClient()._errorFromResponse(response(500, body), 'Load failed').then(error => {
      assert.strictEqual(error.message, 'Load failed');
      assert.strictEqual(error.detail, null);
      // An array is not a refusal the panel can read; it must not be offered
      // as one, or `_commandFailureText` would print `undefined/undefined`.
      assert.strictEqual(error.refusal, null);
    })
  ));
});

test('BL152 a dict detail without a message still carries its codes', () => {
  // The panel renders the closed values even when the server sent no prose,
  // which is the half that must never depend on wording.
  return heavyClient()
    ._errorFromResponse(response(409, { detail: { deploy_state: 'STALE', deploy_reason: 'REVISION_MISMATCH' } }), 'Load failed')
    .then(error => {
      assert.strictEqual(error.detail, null);
      assert.strictEqual(error.message, 'Load failed');
      assert.strictEqual(error.refusal.deploy_state, 'STALE');
    });
});

test('BL152 the three command paths still share one error reader', () => {
  // The count fence this WO deliberately did NOT move: keeping a dict is a
  // change INSIDE `_errorFromResponse`, so load, stop and refresh still route
  // through exactly one reader and no fourth call site appeared.
  const client = fs.readFileSync(
    path.join(__dirname, '..', 'services', 'heavy-client.js'), 'utf8',
  );
  const uses = client.split('await this._errorFromResponse(response').length - 1;
  assert.strictEqual(uses, 3);
});

// ---------------------------------------------------------------------------
// The bundle-outcome map is closed on ClientSyncStatus
// ---------------------------------------------------------------------------

// The fifteen members of `ClientSyncStatus` in
// os_organism/EC/profiles/contracts.py, written out rather than derived. Eight are
// `deploy.ops`' own D8 primitive classes carried through verbatim; the rest are
// the reconciler's own, and every one of those means NO remote call was made.
const CLIENT_SYNC_STATUSES = [
  'ACTIVATED',
  'ACTIVATION_UNVERIFIED',
  'DEPLOYMENT_BUSY',
  'DEPLOY_IN_PROGRESS',
  'FAILED',
  'INVALID_RELEASE_ROLLED_BACK',
  'NOT_PRODUCTION_ROOT',
  'NOT_STATE_ROOT_REGISTRY',
  'PROFILE_COMPLETION_REQUIRED',
  'PROVISIONING_REQUIRED',
  'REFUSED',
  'ROLLBACK_FAILED',
  'UNBOUND',
  'UNCHANGED',
  'UNREACHABLE',
];

test('every leg status carries a sentence, and only two count as converged', async () => {
  const map = (await finalView).DEPLOY_OUTCOMES;
  for (const status of CLIENT_SYNC_STATUSES) {
    assert.ok(map[status].text.trim(), `${status} has no sentence`);
    assert.strictEqual(typeof map[status].converged, 'boolean', status);
  }
  const converged = CLIENT_SYNC_STATUSES.filter(s => map[s].converged);
  assert.deepStrictEqual(converged.sort(), ['ACTIVATED', 'UNCHANGED']);
});

test('an unconfirmed activation is never reported as success or as failure', async () => {
  // R25: `ACTIVATION_UNVERIFIED` says a mutation MAY have happened and could
  // not be confirmed. Counting it as converged would hide a half-deployed
  // device; counting it as a plain failure would invite a retry over a device
  // whose actual state nobody has established.
  const entry = (await finalView).DEPLOY_OUTCOMES.ACTIVATION_UNVERIFIED;
  assert.strictEqual(entry.converged, false);
  assert.match(entry.text, /could not be confirmed/i);
  assert.match(entry.text, /check the device/i);
});

test('the two rollback outcomes are told apart, because one needs a human', async () => {
  const map = (await finalView).DEPLOY_OUTCOMES;
  assert.match(map.INVALID_RELEASE_ROLLED_BACK.text, /rolled back to the previous/i);
  assert.match(map.ROLLBACK_FAILED.text, /needs an operator/i);
  assert.notStrictEqual(
    map.INVALID_RELEASE_ROLLED_BACK.text, map.ROLLBACK_FAILED.text,
  );
});

test('the redeploy transport lives on RuntimeClient and adds no fourth error reader', () => {
  // The placement is load-bearing: `heavy-client.js::_errorFromResponse` is
  // pinned to exactly three call sites by a backend contract test, so putting
  // this control there would have meant editing a backend file.
  const runtime = fs.readFileSync(
    path.join(__dirname, '..', 'services', 'runtime-client.js'), 'utf8',
  );
  assert.match(runtime, /async deployClientBundle\(/);
  assert.match(runtime, /'\/api\/profiles\/deploy'/);
  // Still no per-profile write transport.
  assert.ok(!runtime.includes('updateProfile'));
  assert.ok(!runtime.includes("method: 'PUT'"));

  const heavy = fs.readFileSync(
    path.join(__dirname, '..', 'services', 'heavy-client.js'), 'utf8',
  );
  assert.strictEqual(
    heavy.split('await this._errorFromResponse(response').length - 1, 3,
  );
  assert.ok(!heavy.includes('/api/profiles/deploy'));
});

// ---------------------------------------------------------------------------
// The ControlState x ReadinessState text map
// ---------------------------------------------------------------------------

// The two closed enums, spelled here for the same reason CLIENT_SYNC_STATUSES
// above is: this suite is the thing that fails when the backend grows a member
// the UI has no sentence for, and a list derived from the map it checks would
// agree with itself forever.
//   ControlState   os_organism/EC/router/config/runtimes_schema.py
//   ReadinessState os_organism/EC/router/core/_observation.py
const CONTROL_STATES = ['CONTROLLED', 'RECONCILING', 'UNRESOLVED'];
const READINESS_STATES = ['INDETERMINATE', 'NOT_READY', 'READY'];

test('the control/readiness map covers exactly the nine pairs', async () => {
  const map = (await finalView).CONTROL_READINESS_TEXT;
  const expected = [];
  for (const control of CONTROL_STATES) {
    for (const readiness of READINESS_STATES) expected.push(`${control}/${readiness}`);
  }
  assert.deepStrictEqual(Object.keys(map).sort(), expected.sort());
});

test('every pair carries a sentence and a fault verdict', async () => {
  const map = (await finalView).CONTROL_READINESS_TEXT;
  for (const key of Object.keys(map)) {
    assert.ok(map[key].text.trim(), `${key} has no sentence`);
    assert.strictEqual(typeof map[key].fault, 'boolean', key);
    // The sentence is PROSE. A map whose entries just re-spelled the enums
    // would pass every other assertion here and change nothing on screen.
    assert.ok(!/[A-Z]{4,}_[A-Z]/.test(map[key].text), `${key} reads as an enum`);
  }
});

test('exactly the UNRESOLVED pairs are faults', async () => {
  // The axis that decides the feedback level is CONTROL, not readiness: a scope
  // the Router cannot vouch for is a fault under every readiness, and a
  // resolved one under none. `control === 'CONTROLLED'` — the old test — got
  // RECONCILING wrong in the other direction, reporting an ordinary startup as
  // a warning.
  const map = (await finalView).CONTROL_READINESS_TEXT;
  const faults = Object.keys(map).filter(key => map[key].fault).sort();
  assert.deepStrictEqual(faults, [
    'UNRESOLVED/INDETERMINATE', 'UNRESOLVED/NOT_READY', 'UNRESOLVED/READY',
  ]);
});

test('a settled idle slot does not read as a fault', async () => {
  // THE ENTRY THIS MAP EXISTS FOR (WO-7-A §9). `CONTROLLED / INDETERMINATE` is
  // what a stopped slot legitimately reports — the scope is known and there is
  // nothing running to be ready — and rendered as two raw enums it was being
  // read as a failure by the one person who has to act on it.
  const entry = (await finalView).CONTROL_READINESS_TEXT['CONTROLLED/INDETERMINATE'];
  assert.strictEqual(entry.fault, false);
  assert.match(entry.text, /idle/i);
  assert.match(entry.text, /normal/i);
  assert.doesNotMatch(entry.text, /INDETERMINATE/);
});

test('controlReadinessText keeps the raw values beside the prose', async () => {
  const said = (await finalView).controlReadinessText('CONTROLLED', 'INDETERMINATE');
  assert.strictEqual(said.fault, false);
  // The sentence is for deciding; the raw pair is for quoting. Both survive.
  assert.strictEqual(said.raw, 'CONTROLLED / readiness INDETERMINATE');
  assert.doesNotMatch(said.text, /CONTROLLED/);
});

test('an unrecognised pair fails loud and claims no fault of its own', async () => {
  const mixin = await finalView;
  for (const [control, readiness] of [
    ['UNKNOWN', 'UNKNOWN'],          // the store, before the first poll answers
    ['SOMETHING_NEW', 'READY'],      // a ControlState this UI has never seen
    [null, null],
  ]) {
    const said = mixin.controlReadinessText(control, readiness);
    assert.match(said.text, /not recognised/i);
    // The raw values are IN the sentence here: there is no prose to replace
    // them with, and an operator must be able to carry them to whoever owns it.
    assert.match(said.text, new RegExp(control ? String(control) : 'UNKNOWN'));
    // Not recognising a pair is a fact about this UI, not about the scope.
    assert.strictEqual(said.fault, false);
  }
});

// ---------------------------------------------------------------------------
// The fifteenth leg status
// ---------------------------------------------------------------------------

test('PROFILE_COMPLETION_REQUIRED says the row is unfinished and nothing shipped', async () => {
  // The refusal that used to exit 3 and stop a whole MainHost boot is
  // degrading now, and the sentence has to carry the half that stops an
  // operator reading it as an outage: the guard held, so the device is
  // untouched and keeps serving whatever it already had.
  const entry = (await finalView).DEPLOY_OUTCOMES.PROFILE_COMPLETION_REQUIRED;
  assert.strictEqual(entry.converged, false);
  assert.match(entry.text, /registry row/i);
  assert.match(entry.text, /complete the columns/i);
  assert.match(entry.text, /nothing was shipped/i);
  assert.match(entry.text, /keeps what it has/i);
  // Distinct from its neighbour: one says provision the HOST, the other says
  // finish the ROW, and they send the operator to different places.
  const provisioning = (await finalView).DEPLOY_OUTCOMES.PROVISIONING_REQUIRED;
  assert.notStrictEqual(entry.text, provisioning.text);
  assert.match(provisioning.text, /provisioning/i);
});

// ---------------------------------------------------------------------------
// The Active profile line
// ---------------------------------------------------------------------------

test('the active profile line is display name and full container image', async () => {
  // F152-28, PL ruling: `Qwen3.6-27B-NVFP4 (nvidia) \u00b7 nvidia/vllm:26.07-py3`.
  // The operator reads it to see whether a newer container exists, so the FULL
  // reference is shown, and the runtime word is not repeated.
  const mixin = await finalView;
  const dto = {
    model_display_name: 'Qwen3.6-27B-NVFP4 (nvidia)', runtime: 'vllm',
    runtime_version: '0.27.1+93523f72.dev', container_image: 'nvidia/vllm:26.07-py3',
  };
  assert.strictEqual(mixin.activeProfileLabel('vllm-qwen36', dto),
    'Qwen3.6-27B-NVFP4 (nvidia) \u00b7 nvidia/vllm:26.07-py3');
  // A registry port stays part of the reference -- it is never cut as a "tag".
  assert.strictEqual(
    mixin.activeProfileLabel('vllm-a', { model_display_name: 'A', container_image: 'registry.local:5000/vllm:v1' }),
    'A \u00b7 registry.local:5000/vllm:v1');
});

test('the runtime build moves to the tooltip', async () => {
  const mixin = await finalView;
  assert.strictEqual(mixin.activeProfileTitle({ runtime_version: '0.27.1+93523f72.dev' }),
    'Runtime build: 0.27.1+93523f72.dev');
  for (const dto of [null, undefined, {}, { runtime_version: null }, { runtime_version: '  ' }]) {
    assert.strictEqual(mixin.activeProfileTitle(dto), '');
  }
});

test('a never-completed row never renders a bare null or undefined', async () => {
  // The shape WO-7-A made reachable: `container_image`, `runtime_version` and
  // `kv_cache_budget_ui_max` are all nullable now, and a staged row carries
  // nulls in every one of them. The line drops the segment; it never prints
  // the word.
  const mixin = await finalView;
  const staged = mixin.activeProfileLabel('vllm-staged', {
    model_display_name: null, runtime: 'vllm',
    runtime_version: null, container_image: null,
  });
  assert.strictEqual(staged, 'vllm-staged');
  for (const label of [
    staged,
    mixin.activeProfileLabel('vllm-a', { runtime: null, runtime_version: undefined, container_image: undefined }),
    mixin.activeProfileLabel(null, null),
    mixin.activeProfileLabel(undefined, undefined),
    mixin.activeProfileLabel('vllm-a', null),
  ]) {
    assert.ok(!/null|undefined/.test(label), label);
  }
  // No profile at all is still a sentence, and an id with no DTO behind it is
  // still true — inventing "n/a" over a real id would be worse.
  assert.strictEqual(mixin.activeProfileLabel(null, null), 'n/a');
  assert.strictEqual(mixin.activeProfileLabel('vllm-a', null), 'vllm-a');
  // The store's own "not answered yet" placeholder is already a sentence.
  assert.strictEqual(mixin.activeProfileLabel('(loading...)', null), '(loading...)');
});

// ---------------------------------------------------------------------------
// The change token transport
// ---------------------------------------------------------------------------

test('the token lives on RuntimeClient and states that it costs no device read', () => {
  const runtime = fs.readFileSync(
    path.join(__dirname, '..', 'services', 'runtime-client.js'), 'utf8',
  );
  assert.match(runtime, /async getProfilesToken\(/);
  assert.match(runtime, /'\/api\/profiles\/token'/);
  // The property that makes it safe on a 2 s loop, written where the next
  // person to add a caller will read it.
  assert.match(runtime, /OPAQUE/);
  assert.match(runtime, /NO DEVICE|NOT DO/);
  // Still no per-profile write transport, and still no second listing route.
  assert.ok(!runtime.includes('updateProfile'));
  assert.ok(!runtime.includes("method: 'PUT'"));
});

test('nothing in the UI puts the LISTING on a timer', () => {
  // `/api/profiles` costs one bounded agent read per device per call;
  // the token exists precisely so the listing does not need a timer. The guard
  // is spelled against the store, which is the only file that owns an interval.
  const store = fs.readFileSync(
    path.join(__dirname, '..', 'services', 'runtime-status-store.js'), 'utf8',
  );
  const intervals = store.match(/setInterval\(/g) || [];
  assert.strictEqual(intervals.length, 1, 'a second timer appeared in the store');
  // The one interval is the 2 s status loop, and what it calls is `_poll`.
  assert.match(store, /this\._pollTimer = setInterval\(/);
  // The listing reload is reachable only from the token path and from operator
  // actions — never scheduled.
  assert.ok(!/setInterval\([^)]*reloadProfiles/.test(store));
  assert.ok(!/setTimeout\([^)]*reloadProfiles/.test(store));
});

// ---------------------------------------------------------------------------
// The build marker and its release discipline
// ---------------------------------------------------------------------------

test('config.js carries a build marker and says how it must be maintained', () => {
  const config = fs.readFileSync(path.join(__dirname, '..', '..', 'config.js'), 'utf8');
  const found = /uiBuild:\s*["']([^"']+)["']/.exec(config);
  assert.ok(found, 'config.js carries no uiBuild marker');
  assert.ok(found[1].trim(), 'the marker is empty');
  // The discipline is the contract, so it is written beside the value rather
  // than in a document nobody opens while editing a panel.
  assert.match(config, /RELEASE DISCIPLINE/);
  assert.match(config, /same (commit|change)/i);
  assert.match(config, /equality/i);
});

test('the marker is read as text and never re-executed', () => {
  // Re-running a newer config.js would swap the live configuration underneath
  // a page already using it — repairing the symptom by causing the disease.
  // BL-185 AP-9a: the served marker check lives in app/entry.js.
  const panel = fs.readFileSync(
    path.join(__dirname, '..', 'app', 'entry.js'), 'utf8',
  );
  assert.match(panel, /uiBuild/);
  assert.match(panel, /cache: 'no-store'/);
  assert.ok(!panel.includes('eval('), 'the marker check evaluates fetched script');
  assert.ok(!panel.includes('new Function('), 'the marker check compiles fetched script');
});

// --- BL-157 AP-4-pre: runtime release per profile ----------------------------

test('BL157 the active profile line shows the derived release; the image moves to the tooltip', async () => {
  const mixin = await finalView;
  const tagged = {
    model_display_name: 'gpt-oss-120b', container_image: 'nvcr.io/nvidia/vllm:26.07-py3',
    runtime_version: '26.07', runtime_release: 'vLLM 26.07-py3',
  };
  assert.strictEqual(mixin.activeProfileLabel('vllm-gptoss120b', tagged), 'gpt-oss-120b \u00b7 vLLM 26.07-py3');
  assert.strictEqual(mixin.activeProfileTitle(tagged),
    'Image: nvcr.io/nvidia/vllm:26.07-py3 \u00b7 Runtime build: 26.07');
  const pinned = {
    model_display_name: 'Llama-4-Scout-17B-16E-Instruct-NVFP4 (nvidia)',
    container_image: 'nvcr.io/nvidia/vllm@sha256:' + '5'.repeat(64),
    runtime_release: 'release unknown (nvcr.io/nvidia/vllm@sha256:555555555555)',
  };
  assert.strictEqual(mixin.activeProfileLabel('vllm-llama4-scout-nvfp4', pinned),
    'Llama-4-Scout-17B-16E-Instruct-NVFP4 (nvidia) \u00b7 release unknown (nvcr.io/nvidia/vllm@sha256:555555555555)');
});

test('BL157 every heavy start-list option names its release; Ollama options stay as they were', async () => {
  const mixin = await finalView;
  const labels = mixin.profileOptions([
    { id: 'a', profile_id: 'a', model_display_name: 'A (nvidia)', runtime_release: 'vLLM 26.09-py3' },
    { id: 'b', profile_id: 'b', model_display_name: 'B', runtime_release: 'release unknown' },
    { id: 'c', profile_id: 'c', model_display_name: 'C' },
  ], 'a', 'vllm').map(o => o.label);
  assert.ok(labels.includes('A (nvidia) \u00b7 vLLM 26.09-py3'), labels.join('|'));
  assert.ok(labels.includes('B \u00b7 release unknown'), labels.join('|'));
  assert.ok(labels.includes('C'), 'an older Router without the key: no release is invented');
  const ollama = mixin.profileOptions([{ id: 'q', display: 'qwen2.5:32b', runtime_release: 'x' }], 'q', 'ollama').map(o => o.label);
  assert.ok(ollama.includes('qwen2.5:32b'), ollama.join('|'));
});

// ---------------------------------------------------------------------------
// BL-185 AP-4b-runtime-1: the final-path Runtime view (part 1 of 2), REAL
// modules via import(): views/runtime/runtime-view.js + app/navigation.js, the
// real runtime-control-gating.js as the gating port, fake DOM / ports / timers.
// ---------------------------------------------------------------------------

const { pathToFileURL: rtFileUrl } = require('node:url');
const rtViewModule = import(rtFileUrl(path.join(__dirname, '..', 'views', 'runtime', 'runtime-view.js')).href);
const rtNavModule = import(rtFileUrl(path.join(__dirname, '..', 'app', 'navigation.js')).href);
const rtViewSource = fs.readFileSync(path.join(__dirname, '..', 'views', 'runtime', 'runtime-view.js'), 'utf8');

// AP-4c-1: the gating module is native ESM; the same object, imported.
const rtGating = require('./runtime-control-gating.js').RuntimeControlGating;

class RtNode {
  constructor(doc, tag, text) {
    this.ownerDocument = doc;
    this.nodeType = tag === '#text' ? 3 : 1;
    this.tagName = tag === '#text' ? '#text' : tag.toUpperCase();
    this.data = text || '';
    this.childNodes = [];
    this.parentNode = null;
    this.className = '';
    this.dataset = {};
    this.attributes = new Map();
    this.listeners = [];
    this.style = {};
    this.id = '';
    this.value = '';
    this.disabled = false;
    this.title = '';
  }
  get firstChild() { return this.childNodes[0] || null; }
  focus() { this.ownerDocument.activeElement = this; }
  contains(node) { for (let n = node; n; n = n.parentNode) if (n === this) return true; return false; }
  get nextSibling() {
    if (!this.parentNode) return null;
    const list = this.parentNode.childNodes;
    return list[list.indexOf(this) + 1] || null;
  }
  appendChild(c) { return this.insertBefore(c, null); }
  insertBefore(c, ref) {
    if (c.parentNode) c.parentNode.removeChild(c);
    c.parentNode = this;
    const i = ref ? this.childNodes.indexOf(ref) : -1;
    if (i < 0) this.childNodes.push(c); else this.childNodes.splice(i, 0, c);
    return c;
  }
  removeChild(c) {
    const i = this.childNodes.indexOf(c);
    if (i >= 0) this.childNodes.splice(i, 1);
    c.parentNode = null;
    return c;
  }
  get textContent() {
    return this.nodeType === 3 ? this.data : this.childNodes.map(c => c.textContent).join('');
  }
  set textContent(v) {
    this.childNodes.slice().forEach(c => this.removeChild(c));
    if (this.nodeType === 3) { this.data = String(v); return; }
    if (v !== '' && v !== null && v !== undefined) this.appendChild(new RtNode(this.ownerDocument, '#text', String(v)));
  }
  get classList() {
    const self = this;
    const list = () => self.className.split(/\s+/).filter(Boolean);
    return {
      contains: (c) => list().includes(c),
      add: (c) => { if (!list().includes(c)) self.className = [...list(), c].join(' '); },
      remove: (c) => { self.className = list().filter(x => x !== c).join(' '); },
      toggle: (c, on) => {
        const has = list().includes(c);
        const want = on === undefined ? !has : Boolean(on);
        if (want && !has) self.className = [...list(), c].join(' ');
        if (!want && has) self.className = list().filter(x => x !== c).join(' ');
        return want;
      },
    };
  }
  setAttribute(k, v) { this.attributes.set(k, String(v)); }
  getAttribute(k) { return this.attributes.has(k) ? this.attributes.get(k) : null; }
  addEventListener(type, fn, capture = false) { this.listeners.push({ type, fn, capture: Boolean(capture) }); }
  removeEventListener(type, fn, capture = false) {
    this.listeners = this.listeners.filter(l => !(l.type === type && l.fn === fn && l.capture === Boolean(capture)));
  }
}

function rtDocument() {
  const doc = { createElement: (t) => new RtNode(doc, t), createTextNode: (t) => new RtNode(doc, '#text', t) };
  doc.body = new RtNode(doc, 'body');
  return doc;
}

function rtFire(node, type, bubbles) {
  const path = [];
  for (let n = node.parentNode; n; n = n.parentNode) path.unshift(n);
  const ev = { type, target: node };
  for (const n of path) n.listeners.filter(l => l.type === type && l.capture).forEach(l => l.fn(ev));
  node.listeners.filter(l => l.type === type).forEach(l => l.fn(ev));
  if (bubbles) {
    for (const n of path.slice().reverse()) n.listeners.filter(l => l.type === type && !l.capture).forEach(l => l.fn(ev));
  }
}

function* rtWalk(node) {
  yield node;
  for (const c of node.childNodes) yield* rtWalk(c);
}
const rtById = (root, id) => [...rtWalk(root)].find(n => n.id === id) || null;
const rtByClass = (root, cls) => [...rtWalk(root)].filter(n => n.classList && n.nodeType === 1 && n.classList.contains(cls));
const rtOptionValues = (select) => select.childNodes.map(o => o.value);

const RT_ALLOWED = [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85];
const rtOk = () => ({
  status: 'ok', validated: true, warnings: [],
  ui_schema: { constraints: { kv_cache_budget: { allowed: RT_ALLOWED } } },
});

function rtStoreFake() {
  const listeners = new Set();
  const s = {
    calls: [], subscribeCount: 0, pokes: 0,
    profiles: [
      { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_display_name: 'Alpha',
        kv_cache_budget_ui_max: 0.85, deploy_state: 'DEPLOYED' },
      { profile_id: 'vllm-b', client_id: 'internal_2', runtime: 'vllm', model_display_name: 'Beta',
        kv_cache_budget_ui_max: 0.75, deploy_state: 'DEPLOYED' },
    ],
    runtime: {}, eff: {}, quality: 'OK',
    heavy: { controlState: 'CONTROLLED', readiness: 'INDETERMINATE', canStart: true, canStop: true, canRefresh: true },
    ollama: { active: false, models: [] },
    prefs: new Map(),
    activeSubscriptions: () => listeners.size,
    emit: () => { for (const fn of [...listeners]) fn({}); },
  };
  const rec = (name) => (...args) => { s.calls.push([name, ...args]); };
  Object.assign(s, {
    subscribe(fn) { s.subscribeCount += 1; listeners.add(fn); return () => listeners.delete(fn); },
    getProfiles: () => s.profiles.map(x => ({ ...x })),
    ensureProfiles: async () => {},
    getRuntimeState: (slot, rt) => ({
      state: 'OFF', profile: null, healthChecks: null, last_error: null,
      ...((s.runtime[slot] || {})[rt] || {}),
    }),
    getEffectiveRuntime: (slot) => s.eff[slot] || 'vllm',
    setManualRuntime(slot, rt) { s.calls.push(['setManualRuntime', slot, rt]); s.eff[slot] = rt; s.emit(); },
    isSelectorLocked: () => false,
    getActiveHeavy: () => ({ ...s.heavy }),
    getOllama: () => ({ active: s.ollama.active, models: s.ollama.models.slice() }),
    getStatusQuality: () => s.quality,
    getSelectedProfile: (slot, rt) => s.prefs.get(`${slot}.${rt}`) || null,
    setSelectedProfile(slot, rt, id) { s.calls.push(['setSelectedProfile', slot, rt, id]); s.prefs.set(`${slot}.${rt}`, id); },
    getOverrides: () => null,
    setOverrides: (slot, rt, o) => s.calls.push(['setOverrides', slot, rt, { ...o }]),
    getLastSuccess: () => null,
    setLastSuccess: rec('setLastSuccess'),
    getAccordionOpen: () => true,
    setAccordionOpen: rec('setAccordionOpen'),
    getParamGroupOpen: () => null,
    setParamGroupOpen: rec('setParamGroupOpen'),
    getPreference: () => null,
    isRunning: () => false,
    pokePoll() { s.pokes += 1; },
  });
  return s;
}

function rtTimers() {
  const pending = new Map();
  let next = 1;
  const intervals = [];
  let clock = 1000;
  return {
    setTimeout: (fn, ms) => { const id = next++; pending.set(id, { fn, ms }); return id; },
    clearTimeout: (id) => { pending.delete(id); },
    setInterval: (fn, ms) => { intervals.push(ms); return next++; },
    now: () => clock,
    advance(ms) { clock += ms; },
    pending: () => [...pending.values()].map(t => t.ms),
    intervals,
    flush(ms) {
      for (const [id, t] of [...pending]) if (ms === undefined || t.ms === ms) { pending.delete(id); t.fn(); }
    },
  };
}

const rtSettle = async () => { for (let i = 0; i < 8; i++) await new Promise(r => setImmediate(r)); };

async function rtFixture() {
  const { createRuntimeView } = await rtViewModule;
  const store = rtStoreFake();
  const timers = rtTimers();
  const heavy = {
    requests: [], commands: [],
    resolvePreview(profileId, overrides) {
      return new Promise((resolve, reject) => heavy.requests.push({ profileId, overrides: { ...overrides }, resolve, reject }));
    },
    load: (...a) => { heavy.commands.push(['load', ...a]); },
    stop: (...a) => { heavy.commands.push(['stop', ...a]); },
  };
  const access = {
    calls: 0, gate: null,
    async getClientSettings() {
      access.calls += 1;
      if (access.gate) await access.gate;
      return { clients: [
        { client_id: 'internal_2', display_name: 'Spark', is_bound: true, visible_in_ui: true },
        { client_id: 'external_1', display_name: 'Claude', is_bound: true, visible_in_ui: true },
      ] };
    },
  };
  const params = [{ id: 'kv_cache_budget', label: 'KV Cache Budget', tooltip: { what: 'w', tradeoff: 't', when: 'n' } }];
  const specs = { version: 'test', runtimes: [
    { id: 'vllm', groups: [{ label: 'Launch', params }] },
    { id: 'tensorrt', groups: [{ label: 'Launch', params }] },
    { id: 'ollama', info_text: 'Zero tuning.', groups: [] },
  ] };
  const runtimeClient = { calls: [], deployClientBundle: (...a) => runtimeClient.calls.push(a) };
  const view = createRuntimeView({
    runtimeStore: store, heavyClient: heavy, accessClient: access, runtimeClient,
    controlGating: rtGating, loadSpecs: async () => specs, navigate: () => {}, config: {},
    platform: timers,
  });
  const doc = rtDocument();
  const root = doc.createElement('section');
  doc.body.appendChild(root);
  const f = { view, store, timers, heavy, access, runtimeClient, doc, root };
  f.byId = (id) => rtById(root, id);
  f.activate = async (isCurrent = () => true) => { view.mount(root); await view.activate({ isCurrent }); await rtSettle(); };
  f.change = (id, value) => { const n = f.byId(id); n.value = value; rtFire(n, 'change', true); };
  return f;
}

test('runtime view: the store snapshot drives lamp, state, title, active profile and control axis', async () => {
  const f = await rtFixture();
  await f.activate();
  assert.ok(f.byId('rtl-accordion-internal_2'), 'internal slot rendered');
  assert.strictEqual(f.byId('rtl-accordion-external_1'), null, 'external clients host no runtime');
  assert.strictEqual(f.byId('rtl-title-internal_2').textContent, 'Spark · internal_2');
  assert.strictEqual(rtByClass(f.root, 'state-text')[0].textContent, 'Stopped');
  assert.match(rtByClass(f.root, 'runtime-lamp')[0].className, /lamp-off/);

  f.store.runtime.internal_2 = { vllm: { state: 'READY', profile: 'vllm-a' } };
  f.store.heavy = { ...f.store.heavy, controlState: 'UNRESOLVED', readiness: 'READY',
    instanceId: 'abcdefghijklmnop', controlDiagnostic: 'two containers' };
  f.store.emit();
  assert.match(rtByClass(f.root, 'runtime-lamp')[0].className, /lamp-ready/);
  assert.strictEqual(rtByClass(f.root, 'state-text')[0].textContent, 'Ready');
  assert.strictEqual(f.byId('rtl-title-internal_2').textContent, 'Spark · internal_2 · vLLM');
  assert.strictEqual(rtByClass(f.root, 'profile-value')[0].textContent, 'Alpha');
  const axis = f.byId('control-axis-internal_2-vllm');
  assert.strictEqual(rtByClass(axis, 'control-state')[0].textContent, 'UNRESOLVED');
  assert.strictEqual(rtByClass(axis, 'control-instance')[0].textContent, 'instance: abcdefghijkl…');
  assert.strictEqual(rtByClass(axis, 'control-diagnostic')[0].textContent, 'two containers');
  assert.match(rtByClass(f.root, 'rtl-card-notice')[0].textContent, /Heavy scope is unresolved/);
  assert.match(rtByClass(f.root, 'runtime-buttons')[0].title, /could not be resolved/, 'gating port explains');
  assert.ok(f.store.calls.some(c => c[0] === 'setLastSuccess' && c[3].profileId === 'vllm-a' && c[3].timestamp === 1000));
});

test('runtime view: a selection goes through the store API and nothing writes storage', async () => {
  const before = JSON.stringify([...values]);
  const f = await rtFixture();
  await f.activate();
  f.change('profile-select-internal_2-vllm', 'vllm-b');
  assert.deepStrictEqual(f.store.calls.filter(c => c[0] === 'setSelectedProfile'),
    [['setSelectedProfile', 'internal_2', 'vllm', 'vllm-b']]);
  assert.deepStrictEqual(f.heavy.requests.map(r => r.profileId), ['vllm-a', 'vllm-b']);
  f.change('runtime-select-internal_2', 'ollama');
  assert.ok(f.store.calls.some(c => c[0] === 'setManualRuntime' && c[2] === 'ollama'));
  assert.ok(f.byId('profile-select-internal_2-ollama'), 'runtime body swapped');
  assert.strictEqual(JSON.stringify([...values]), before, 'no localStorage write');
  const code = rtViewSource.replace(/\/\/.*$/gm, '');
  for (const banned of ['fetch(', 'localStorage', 'sessionStorage', 'window.', 'document.', 'setInterval(']) {
    assert.ok(!code.includes(banned), `runtime view code uses ${banned}`);
  }
});

test('runtime view: a stale preview is dropped and the current one is applied (F185-04)', async () => {
  const f = await rtFixture();
  await f.activate();
  const [first] = f.heavy.requests;
  assert.strictEqual(first.profileId, 'vllm-a');
  f.change('profile-select-internal_2-vllm', 'vllm-b');
  const second = f.heavy.requests[1];
  first.resolve(rtOk());                  // the answer for the PREVIOUS selection
  await rtSettle();
  const kv = () => f.byId('internal_2-vllm-kv_cache_budget');
  assert.strictEqual(kv().disabled, true, 'stale preview opened nothing');
  assert.deepStrictEqual(rtOptionValues(kv()), ['']);
  second.resolve(rtOk());
  await rtSettle();
  assert.strictEqual(kv().disabled, false, 'current preview applied');
  assert.deepStrictEqual(rtOptionValues(kv()), ['0.75', '0.65', '0.55', ''], 'vllm-b ceiling');

  // An answer arriving after the activation ended is dropped too.
  f.change('profile-select-internal_2-vllm', 'vllm-a');
  const third = f.heavy.requests[2];
  f.view.deactivate();
  third.resolve({ ...rtOk(), warnings: [{ code: 'CLAMPED', field: 'x', from: 1, to: 2 }] });
  await rtSettle();
  assert.strictEqual(f.byId('warnings-internal_2-vllm'), null);
});

test('runtime view: KV changes persist via the store and debounce into ONE preview', async () => {
  const f = await rtFixture();
  await f.activate();
  f.heavy.requests[0].resolve(rtOk());
  await rtSettle();
  for (const v of ['0.75', '0.65', '0.65']) f.change('internal_2-vllm-kv_cache_budget', v);
  assert.strictEqual(f.store.calls.filter(c => c[0] === 'setOverrides').length, 3);
  assert.deepStrictEqual(f.store.calls.filter(c => c[0] === 'setOverrides').pop(),
    ['setOverrides', 'internal_2', 'vllm', { kv_cache_budget: 0.65 }]);
  assert.deepStrictEqual(f.timers.pending(), [300], 'one debounce pending');
  assert.strictEqual(f.heavy.requests.length, 1);
  f.timers.flush(300);
  assert.strictEqual(f.heavy.requests.length, 2, 'exactly one preview after the debounce');
  assert.deepStrictEqual(f.heavy.requests[1].overrides, { kv_cache_budget: 0.65 });
});

test('runtime view: quick A -> B -> A keeps exactly one subscription and no interval', async () => {
  const f = await rtFixture();
  const { createNavigationController } = await rtNavModule;
  const nav = createNavigationController({ views: [
    { id: 'rt', view: f.view, root: f.root }, { id: 'other', view: { activate() {} } },
  ] });
  let open;
  f.access.gate = new Promise((r) => { open = r; });
  const first = nav.navigate('rt');         // activation 1 parks on the slot read
  await nav.navigate('other');
  assert.strictEqual(f.store.activeSubscriptions(), 0, 'deactivate unsubscribed');
  const second = nav.navigate('rt');
  assert.strictEqual(f.store.activeSubscriptions(), 1);
  open();
  await Promise.all([first, second]);
  await rtSettle();
  assert.strictEqual(f.store.activeSubscriptions(), 1);
  assert.strictEqual(f.store.subscribeCount, 2, 'one per activation, the first released');
  assert.deepStrictEqual(f.timers.intervals, [], 'no view interval');
  assert.strictEqual(rtByClass(f.root, 'runtime-card').length, 1, 'one render, by the current activation');
  assert.strictEqual(f.heavy.requests.length, 1, 'one initial preview');

  const late = await rtFixture();
  late.view.mount(late.root);
  await late.view.activate({ isCurrent: () => false });
  assert.strictEqual(late.store.subscribeCount, 0);
  assert.strictEqual(late.access.calls, 0, 'late activation reads nothing');
});

test('runtime view: form state survives deactivate; pending timeouts do not', async () => {
  const f = await rtFixture();
  await f.activate();
  f.heavy.requests[0].resolve(rtOk());
  await rtSettle();
  f.change('internal_2-vllm-kv_cache_budget', '0.65');
  assert.deepStrictEqual(f.timers.pending(), [300]);
  f.view.deactivate();
  assert.deepStrictEqual(f.timers.pending(), [], 'debounce cleared');
  assert.strictEqual(f.store.activeSubscriptions(), 0);
  await f.view.activate({ isCurrent: () => true });
  await rtSettle();
  const kv = f.byId('internal_2-vllm-kv_cache_budget');
  const chosen = kv.childNodes.find(o => o.selected);
  assert.strictEqual(chosen.value, '0.65', 'KV choice survived');
  assert.strictEqual(f.byId('profile-select-internal_2-vllm').value, 'vllm-a');
  assert.strictEqual(f.store.activeSubscriptions(), 1);
});

test('runtime view: controls follow the gating port and no part-1 stub or marker remains', async () => {
  // Replaces the part-1 stub oracle (WO-AP-4b-runtime-2 M3: no stub/marker remains).
  const f = await rtFixture();
  await f.activate();
  for (const id of ['btn-start-internal_2-vllm', 'btn-stop-internal_2-vllm',
    'btn-refresh-internal_2-vllm', 'btn-redeploy-internal_2']) {
    const btn = f.byId(id);
    assert.ok(btn, id);
    assert.strictEqual(btn.disabled, false, `${id} offered: can_* true, nothing in flight`);
  }
  assert.strictEqual(rtByClass(f.root, 'rtl-part2-marker').length, 0);
  assert.ok(!/part 2/i.test(f.root.textContent));
  assert.match(f.byId('deploy-axis-internal_2-vllm').textContent, /^DEPLOYED/);
  f.store.heavy = { ...f.store.heavy, canStart: false };
  f.store.emit();
  assert.strictEqual(f.byId('btn-start-internal_2-vllm').disabled, true, 'repaint follows the gate');
  assert.strictEqual(f.byId('btn-stop-internal_2-vllm').disabled, false);
});

test('runtime view: dispose releases subscription, timeouts, DOM, overlays and listeners', async () => {
  const f = await rtFixture();
  await f.activate();
  f.heavy.requests[0].resolve({ status: 'degraded', errors: [{ message: 'agent down' }] });
  await rtSettle();
  assert.match(rtByClass(f.root, 'runtime-feedback')[0].textContent, /agent down/);
  assert.deepStrictEqual(f.timers.pending(), [8000]);
  const info = rtByClass(f.root, 'param-info')[0];
  rtFire(info, 'mouseenter', false);
  assert.ok(rtById(f.doc.body, 'active-tooltip'), 'tooltip overlay shown');
  const container = f.byId('runtime-launch-container');
  f.view.dispose();
  assert.strictEqual(f.store.activeSubscriptions(), 0);
  assert.deepStrictEqual(f.timers.pending(), []);
  assert.strictEqual(container.parentNode, null);
  assert.strictEqual(container.listeners.length, 0);
  assert.strictEqual(rtById(f.doc.body, 'active-tooltip'), null);
  f.view.dispose();
  await f.view.activate({ isCurrent: () => true });
  assert.strictEqual(f.store.subscribeCount, 1, 'never restarts');
});

// ---------------------------------------------------------------------------
// BL-185 AP-4b-runtime-2: commands, deploy axis, notices (REAL modules via import()).
// ---------------------------------------------------------------------------

function rtDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

async function rt2Fixture({ confirm = () => true, ensureProfiles = null, clients = null } = {}) {
  const { createRuntimeView } = await rtViewModule;
  const store = rtStoreFake();
  store.reloads = 0;
  store.reloadAnswer = true;
  store.reloadProfiles = async () => { store.reloads += 1; return store.reloadAnswer; };
  store.change = null;
  store.getProfileChange = () => store.change;
  store.isProfileReloadFailing = () => false;
  if (ensureProfiles) store.ensureProfiles = ensureProfiles;
  const timers = rtTimers();
  const visibility = { fns: new Set(), registrations: 0 };
  timers.onVisibilityChange = (fn) => {
    visibility.registrations += 1;
    visibility.fns.add(fn);
    return () => visibility.fns.delete(fn);
  };
  const confirms = [];
  timers.confirm = (text) => { confirms.push(text); return confirm(text); };
  const calls = [];
  const pending = {};
  const transport = (name) => (...args) => {
    calls.push([name, ...args]);
    pending[name] = rtDeferred();
    return pending[name].promise;
  };
  const heavy = {
    requests: [],
    resolvePreview(profileId, overrides) {
      return new Promise((resolve, reject) => heavy.requests.push({ profileId, overrides: { ...overrides }, resolve, reject }));
    },
    load: transport('load'), stop: transport('stop'), refresh: transport('refresh'),
    ollamaStart: transport('ollamaStart'), ollamaStop: transport('ollamaStop'),
  };
  const runtimeClient = { deployClientBundle: transport('deployClientBundle') };
  const access = {
    calls: 0, error: null,
    clients: clients || [{ client_id: 'internal_2', display_name: 'Spark', is_bound: true, visible_in_ui: true }],
    async getClientSettings() {
      access.calls += 1;
      if (access.error) throw access.error;
      return { clients: access.clients.map(c => ({ ...c })) };
    },
  };
  const params = [{ id: 'kv_cache_budget', label: 'KV Cache Budget' }];
  const specs = { version: 'test', runtimes: [
    { id: 'vllm', groups: [{ label: 'Launch', params }] },
    { id: 'tensorrt', groups: [{ label: 'Launch', params }] },
    { id: 'ollama', groups: [] },
  ] };
  const view = createRuntimeView({
    runtimeStore: store, heavyClient: heavy, accessClient: access, runtimeClient,
    controlGating: rtGating, loadSpecs: async () => specs, platform: timers,
  });
  const doc = rtDocument();
  const root = doc.createElement('section');
  doc.body.appendChild(root);
  const f = { view, store, timers, heavy, access, runtimeClient, doc, root, calls, pending, confirms, visibility };
  f.byId = (id) => rtById(root, id);
  f.activate = async (isCurrent = () => true) => { view.mount(root); await view.activate({ isCurrent }); await rtSettle(); };
  f.click = (id) => rtFire(f.byId(id), 'click', true);
  f.feedback = () => rtByClass(root, 'runtime-feedback')[0] || null;
  f.validate = async () => { heavy.requests.forEach(r => r.resolve(rtOk())); await rtSettle(); };
  return f;
}

// D9: changing the rendered slot must not become a transport/state owner.
async function rtMultiFixture(count = 2) {
  const clients = Array.from({ length: count }, (_, i) => ({ client_id: `internal_${i + 2}`,
    display_name: 'Same runtime client', is_bound: true, visible_in_ui: true }));
  clients.push({ client_id: 'internal_0', is_bound: true, visible_in_ui: false },
    { client_id: 'internal_unbound', is_bound: false, visible_in_ui: true },
    { client_id: 'external_1', is_bound: true, visible_in_ui: true });
  const f = await rt2Fixture({ clients });
  f.store.profiles = clients.filter(c => c.client_id.startsWith('internal_') && c.is_bound && c.visible_in_ui)
    .map(c => ({ profile_id: `p-${c.client_id}`, client_id: c.client_id, runtime: 'vllm',
      model_display_name: 'Same model', model_id: `model-${c.client_id}`, kv_cache_budget_ui_max: .85 }));
  f.selectClient = (id) => { const node = f.byId('runtime-client-select'); node.value = id; rtFire(node, 'change', true); };
  f.refreshClients = async () => { f.click('runtime-refresh-clients'); await rtSettle(); };
  return f;
}

test('D9 one selected detail for one/two/ten eligible slots; identity selection causes no reads, mutations or commands', async () => {
  for (const count of [1, 2, 10]) {
    const f = await rtMultiFixture(count); await f.activate(); await f.validate();
    const selector = f.byId('runtime-client-select');
    assert.strictEqual(selector.childNodes.length, count);
    for (const option of selector.childNodes) assert.ok(option.textContent.includes(option.value));
    assert.strictEqual(rtByClass(f.root, 'runtime-card').length, 1);
    const before = JSON.stringify([f.store.calls, f.calls, f.access.calls, f.heavy.requests.length, f.store.pokes]);
    const last = `internal_${count + 1}`;
    f.selectClient(last);
    assert.strictEqual(rtByClass(f.root, 'runtime-card').length, 1);
    assert.strictEqual(f.byId('runtime-client-select').value, last);
    if (count > 1) assert.strictEqual(f.doc.activeElement, f.byId('runtime-client-select'));
    assert.ok(f.byId(`rtl-title-${last}`).textContent.includes(last));
    assert.strictEqual(JSON.stringify([f.store.calls, f.calls, f.access.calls, f.heavy.requests.length, f.store.pokes]), before);
    f.view.dispose();
  }
});

test('D9 refresh/reorder preserves identity; removal/empty/unavailable recover without runtime actions', async () => {
  const f = await rtMultiFixture(); await f.activate(); f.selectClient('internal_3');
  f.access.clients.reverse(); await f.refreshClients();
  assert.strictEqual(f.byId('runtime-client-select').value, 'internal_3');
  f.access.clients = f.access.clients.filter(c => c.client_id !== 'internal_3'); await f.refreshClients();
  assert.strictEqual(f.byId('runtime-client-select').value, 'internal_2');
  f.access.error = new Error('unavailable'); await f.refreshClients();
  assert.strictEqual(f.byId('runtime-client-select').disabled, true);
  assert.match(f.root.textContent, /Client slots could not be read/);
  assert.strictEqual(rtByClass(f.root, 'runtime-card').length, 0);
  f.access.error = null; f.access.clients = []; await f.refreshClients();
  assert.match(f.root.textContent, /No bound, visible internal/);
  f.access.clients = [{ client_id: 'internal_0', display_name: 'Metadata eligible', is_bound: true, visible_in_ui: true }];
  await f.refreshClients(); assert.strictEqual(f.byId('runtime-client-select').value, 'internal_0');
  assert.deepStrictEqual(f.calls, []); f.view.dispose();
});

test('D9 offscreen previews, profile fallback, readiness persistence and overrides process every slot', async () => {
  const f = await rtMultiFixture(); await f.activate(); await f.validate();
  const kv = f.byId('internal_2-vllm-kv_cache_budget'); kv.value = '.7'; rtFire(kv, 'change', true);
  f.selectClient('internal_3'); f.timers.flush(300); await rtSettle();
  const preview = f.heavy.requests.at(-1); assert.strictEqual(preview.profileId, 'p-internal_2');
  assert.deepStrictEqual(preview.overrides, { kv_cache_budget: .7 });
  preview.resolve({ ...rtOk(), ui_schema: { constraints: { kv_cache_budget: { allowed: [.5] } } } }); await rtSettle();
  assert.ok(f.store.calls.some(c => c[0] === 'setOverrides' && c[1] === 'internal_2' && Object.keys(c[3]).length === 0),
    'an offscreen invalid override is cleared by the same validation rule');
  f.selectClient('internal_2'); assert.strictEqual(f.byId('internal_2-vllm-kv_cache_budget').value, '');
  f.store.runtime.internal_3 = { vllm: { state: 'READY', profile: 'p-internal_3' } }; f.store.emit();
  assert.ok(f.store.calls.some(c => c[0] === 'setLastSuccess' && c[1] === 'internal_3'));
  assert.strictEqual(f.view.getActiveModelId('internal_3'), 'model-internal_3');
  f.store.profiles = f.store.profiles.filter(p => p.client_id !== 'internal_3').concat({ profile_id: 'replacement', client_id: 'internal_3', runtime: 'vllm', kv_cache_budget_ui_max: .85 });
  f.store.runtime.internal_3 = { vllm: { state: 'OFF', profile: null } }; f.store.emit();
  assert.ok(f.store.calls.some(c => c[0] === 'setSelectedProfile' && c[1] === 'internal_3' && c[3] === 'replacement'));
  f.selectClient('internal_3'); assert.strictEqual(f.byId('profile-select-internal_3-vllm').value, 'replacement');
  f.view.dispose();
});

test('D9 global command latch and typed late feedback remain with origin after selection and metadata removal', async () => {
  const f = await rtMultiFixture(); await f.activate(); await f.validate();
  f.click('btn-start-internal_2-vllm'); f.selectClient('internal_3');
  assert.strictEqual(f.byId('btn-start-internal_3-vllm').disabled, true);
  f.click('btn-start-internal_3-vllm'); assert.deepStrictEqual(f.calls, [['load','p-internal_2',null]]);
  f.pending.load.resolve({ status: 'accepted' }); await rtSettle();
  assert.match(f.byId('runtime-operation-status').textContent, /internal_2.*Loading p-internal_2/);
  assert.strictEqual(f.feedback(), null, 'another client receives no inline outcome');
  f.selectClient('internal_2'); assert.strictEqual(f.feedback().dataset.outcome, 'in_progress');
  f.click('btn-redeploy-internal_2');
  f.access.clients = f.access.clients.filter(c => c.client_id !== 'internal_2'); await f.refreshClients();
  assert.strictEqual(f.byId('runtime-client-select').value, 'internal_3');
  f.pending.deployClientBundle.resolve({ ok: true, status: 'SYNCED', clients: [{ client_id: 'internal_2', status: 'ACTIVATED' }] }); await rtSettle();
  assert.strictEqual(f.store.reloads, 1);
  assert.match(f.byId('runtime-operation-status').textContent, /internal_2.*Redeploy converged/);
  assert.strictEqual(f.feedback(), null);
  f.store.heavy.canStart = false; f.store.emit(); f.click('btn-start-internal_3-vllm');
  assert.strictEqual(f.calls.length, 2, 'backend refusal is preserved after a slot switch');
  f.view.dispose();
});

test('D9 a late command survives re-entry without repainting a different slot or losing its outcome', async () => {
  const f = await rtMultiFixture(); await f.activate(); await f.validate();
  f.click('btn-start-internal_2-vllm'); f.view.deactivate(); await f.activate(); f.selectClient('internal_3');
  f.pending.load.resolve({ status: 'accepted' }); await rtSettle();
  assert.strictEqual(f.feedback(), null); assert.match(f.byId('runtime-operation-status').textContent, /internal_2/);
  f.selectClient('internal_2'); assert.match(f.feedback().textContent, /Loading p-internal_2/);
  f.view.dispose(); assert.deepStrictEqual(f.timers.pending(), []);
  assert.strictEqual(f.store.activeSubscriptions(), 0);
});

test('runtime view: Start calls heavyClient.load once, disables while in flight, re-enables on settle', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  const pokes = f.store.pokes;
  f.click('btn-start-internal_2-vllm');
  f.click('btn-start-internal_2-vllm');                 // second press while in flight
  assert.deepStrictEqual(f.calls, [['load', 'vllm-a', null]], 'exactly one call');
  const start = f.byId('btn-start-internal_2-vllm');
  assert.strictEqual(start.disabled, true);
  assert.strictEqual(start.textContent, '…');
  assert.strictEqual(f.byId('btn-redeploy-internal_2').disabled, true, 'any in-flight control refuses redeploy');
  f.pending.load.resolve({ status: 'accepted', profile_id: 'vllm-a' });
  await rtSettle();
  assert.strictEqual(start.disabled, false, 're-enabled on settle');
  assert.strictEqual(start.textContent, 'Start');
  assert.strictEqual(f.feedback().textContent, 'Loading vllm-a...');
  assert.strictEqual(f.feedback().dataset.outcome, 'in_progress');
  assert.strictEqual(f.store.pokes, pokes + 1);
});

test('runtime view: an HTTP-ok body that does not say what happened is never success', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  f.click('btn-start-internal_2-vllm');
  f.pending.load.resolve({});
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'unconfirmed');
  assert.match(f.feedback().textContent, /^Start not confirmed/);
  f.click('btn-stop-internal_2-vllm');
  f.pending.stop.resolve({ ok: true, reason: 'UNVERIFIED: container still listed' });
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'unconfirmed');
  assert.strictEqual(f.feedback().textContent, 'Stop: UNVERIFIED: container still listed');
  f.click('btn-stop-internal_2-vllm');
  f.pending.stop.resolve({ ok: false });
  await rtSettle();
  assert.strictEqual(f.feedback().textContent, 'Stop not confirmed: the Router did not report ok.');
  f.click('btn-stop-internal_2-vllm');
  f.pending.stop.resolve({ ok: true, was_running: true });
  await rtSettle();
  assert.strictEqual(f.feedback().textContent, 'Stopping...');
});

test('runtime view: the gate is asked before any call; an unvalidated preview sends no Start', async () => {
  const f = await rt2Fixture();
  await f.activate();
  f.click('btn-start-internal_2-vllm');                 // preview still pending
  assert.deepStrictEqual(f.calls, []);
  assert.strictEqual(f.feedback().textContent, 'Validating launch parameters… try Start again in a moment.');
  await f.validate();
  f.store.heavy = { ...f.store.heavy, canStart: false, canRefresh: false };
  f.click('btn-start-internal_2-vllm');                 // stale DOM: the handler asks the gate
  f.click('btn-refresh-internal_2-vllm');
  assert.deepStrictEqual(f.calls, [], 'refused controls send nothing');
  assert.strictEqual(f.feedback().dataset.outcome, 'refused');
  f.store.quality = 'UNKNOWN_STATUS_STALE';
  f.click('btn-stop-internal_2-vllm');
  assert.deepStrictEqual(f.calls, [], 'stale snapshot refuses everything');
});

test('runtime view: failures carry status and reason; a 409 is a refusal with its detail', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  const accordion = f.byId('rtl-accordion-internal_2');
  f.click('btn-start-internal_2-vllm');
  f.pending.load.reject(Object.assign(new Error('Load failed'), { status: 409, detail: 'the scope is unresolved' }));
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'refused');
  assert.strictEqual(f.feedback().textContent, 'Start refused: the scope is unresolved');
  assert.match(f.feedback().className, /feedback-warning/);
  assert.ok(!f.store.calls.some(([name]) => name === 'setAccordionOpen'));
  const profile = f.byId('profile-select-internal_2-vllm').parentNode;
  assert.strictEqual(profile.nextSibling, f.feedback(), 'feedback follows profile selection in the body');
  assert.ok(rtByClass(accordion, 'runtime-card-body')[0].contains(f.feedback()));
  for (const buttons of rtByClass(accordion, 'runtime-buttons')) {
    assert.ok(!buttons.contains(f.feedback()), 'refusal is outside every Start/control button row');
  }
  f.click('btn-stop-internal_2-vllm');
  f.pending.stop.reject(Object.assign(new Error('boom'), { status: 500 }));
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'failure');
  assert.strictEqual(f.feedback().textContent, 'Stop failed: boom');
  assert.strictEqual(f.feedback().title, 'HTTP 500');
  assert.strictEqual(f.byId('btn-stop-internal_2-vllm').disabled, false, 're-enabled after a failure');
});

test('runtime view: Refresh reads the control/readiness pair and reports a failed listing reload', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  f.store.reloadAnswer = false;
  f.click('btn-refresh-internal_2-vllm');
  assert.deepStrictEqual(f.calls, [['refresh']]);
  f.pending.refresh.resolve({ control_state: 'CONTROLLED', readiness: 'INDETERMINATE' });
  await rtSettle();
  assert.strictEqual(f.store.reloads, 1, 'one listing reload');
  assert.strictEqual(f.feedback().dataset.outcome, 'success');
  assert.match(f.feedback().textContent, /^Refreshed: The scope is resolved and idle/);
  assert.match(f.feedback().textContent, /could not be reloaded/);
  assert.match(f.feedback().className, /feedback-warning/, 'a stale listing escalates to warning');
  assert.strictEqual(f.feedback().title, 'CONTROLLED / readiness INDETERMINATE');
});

test('assigned Trial starts and stops only by the displayed incarnation', async () => {
  const f = await rt2Fixture();
  const row = { runtime: 'vllm', device: 'spark', runtime_profile_id: 'vllm-a',
    profile_revision: 'a'.repeat(64), display_name: 'Alpha', runtime_version: '1.0', status: 'unqualified' };
  const target = { profile_id: row.runtime_profile_id, client_id: 'internal_2', device_id: 'spark-1',
    candidate_session_id: 'b'.repeat(64), candidate_bundle_id: 'c'.repeat(64) };
  const selection = { ...target, runtime: row.runtime, runtime_version: row.runtime_version,
    device: row.device, profile_revision: row.profile_revision, expected_launch: 'd'.repeat(64) };
  const live = { ...target, expected_instance_id: 'e'.repeat(64) };
  const calls = [];
  let running = false, verifying = false, missed = false;
  f.runtimeClient.getAssessmentCandidates = async () => [row];
  f.heavy.trial = async (action, body) => {
    if (!action && missed) throw new Error('temporary');
    if (!action && verifying) return { client_id: target.client_id, pending: 'operation', activity: 'Warmup / PLE 2/5',
      assignment_detail: selection, ready: false };
    if (!action) return { client_id: target.client_id, selection: running ? null : selection,
      can_stop: true, ready: running, live: running ? live : null };
    calls.push([action, body]);
    verifying = running = action === 'start';
    return running ? { pending: 'operation' } : { outcome: 'OFF' };
  };
  await f.activate();
  await f.validate();
  const select = f.byId('profile-select-internal_2-vllm');
  select.value = select.childNodes.find(n => n.tagName === 'OPTGROUP').childNodes[0].value;
  rtFire(select, 'change', true);
  f.click('btn-start-internal_2-vllm');
  await rtSettle();
  assert.deepEqual(calls, [['start', selection]]);
  assert.ok(rtByClass(f.root, 'os-callout').some(n => /Assigned · vllm-a.*verification pending/.test(n.textContent)));
  assert.equal(f.byId('btn-stop-internal_2-vllm').textContent, 'Cancel Trial');
  const text = () => rtByClass(f.root, 'state-text')[0].textContent;
  assert.equal(text(), 'Warmup / PLE 2/5');
  missed = true;
  f.timers.flush(1500);
  await rtSettle();
  assert.equal(text(), 'Trial progress stale');
  missed = false;
  f.timers.flush(1500);
  await rtSettle();
  assert.equal(text(), 'Warmup / PLE 2/5');
  verifying = false;
  f.timers.flush(1500);
  await rtSettle();
  assert.equal(rtByClass(f.root, 'state-text')[0].textContent, 'Trial READY');
  assert.ok(!f.byId('trial-send-internal_2'));
  f.click('btn-stop-internal_2-vllm');
  await rtSettle();
  assert.deepEqual(calls.slice(1), [['stop', live]]);
  selection.candidate_session_id = 'f'.repeat(64);
  f.click('runtime-refresh-clients');
  await rtSettle();
  f.click('btn-start-internal_2-vllm');
  assert.equal(calls.length, 2);
});

test('Assessment namesake stays display-only across replacement and offline reads', async () => {
  const f = await rt2Fixture();
  const row = { runtime: 'vllm', device: 'spark', runtime_profile_id: 'vllm-a',
    profile_revision: 'a'.repeat(64), display_name: 'Alpha', runtime_version: '1.0', status: 'qualified' };
  f.runtimeClient.getAssessmentCandidates = async () => [row];
  await f.activate();
  await f.validate();
  const select = () => f.byId('profile-select-internal_2-vllm');
  const option = select().childNodes.find(n => n.tagName === 'OPTGROUP').childNodes[0];
  const before = f.heavy.requests.length;
  const kv = () => f.byId('internal_2-vllm-kv_cache_budget');
  const change = (el, value) => rtFire(Object.assign(el, { value }), 'change', true);
  change(kv(), '0.65');
  const writes = () => f.store.calls.filter(([name]) => name === 'setOverrides');
  const productiveWrites = writes();
  assert.equal(productiveWrites.length, 1);
  change(select(), option.value);
  assert.equal(kv().disabled, true);
  assert.equal(f.byId('deploy-axis-internal_2-vllm').hidden, true);
  assert.equal(rtByClass(f.root, 'runtime-params')[0].parentNode.hidden, true);
  assert.ok(!f.timers.pending().includes(300));
  change(kv(), '0.55');
  assert.deepEqual(writes(), productiveWrites);
  f.click('btn-start-internal_2-vllm');
  assert.equal(f.heavy.requests.length, before);
  assert.ok(!f.store.calls.some(([name]) => name === 'setSelectedProfile'));
  row.profile_revision = 'b'.repeat(64);
  f.click('runtime-refresh-clients');
  await rtSettle();
  assert.equal(select().value, option.value);
  f.runtimeClient.getAssessmentCandidates = async () => { throw new Error('offline'); };
  f.click('runtime-refresh-clients');
  await rtSettle();
  f.click('btn-start-internal_2-vllm');
  assert.deepStrictEqual(f.calls, []);
  assert.equal(f.byId('btn-stop-internal_2-vllm').disabled, false);
  change(select(), 'vllm-b');
  f.timers.flush(300);
  assert.equal(f.heavy.requests.length, before + 1);
  assert.equal(f.heavy.requests.at(-1).profileId, 'vllm-b');
  assert.equal(f.heavy.requests.at(-1).overrides.kv_cache_budget, 0.65);
  await f.validate();
  assert.equal(kv().disabled, false);
  assert.equal(f.byId('deploy-axis-internal_2-vllm').hidden, false);
  assert.equal(rtByClass(f.root, 'runtime-params')[0].parentNode.hidden, false);
  assert.deepEqual(rtOptionValues(kv()), ['0.75', '0.65', '0.55', '']);
});

test('runtime view: Ollama start/stop go to heavyClient once each with typed outcomes', async () => {
  const f = await rt2Fixture();
  await f.activate();
  rtFire(Object.assign(f.byId('runtime-select-internal_2'), { value: 'ollama' }), 'change', true);
  f.click('btn-start-internal_2-ollama');
  f.click('btn-start-internal_2-ollama');
  assert.deepStrictEqual(f.calls, [['ollamaStart']]);
  f.pending.ollamaStart.resolve({ status: 'started' });
  await rtSettle();
  assert.strictEqual(f.feedback().textContent, 'Ollama daemon starting...');
  f.click('btn-stop-internal_2-ollama');
  assert.deepStrictEqual(f.calls, [['ollamaStart']]);
  f.store.ollama.active = true;
  f.store.heavy.canStop = false;
  const pokes = f.store.pokes;
  f.click('btn-refresh-internal_2-ollama');
  await rtSettle();
  assert.equal(f.store.pokes, pokes + 1);
  assert.equal(f.byId('btn-start-internal_2-ollama').disabled, true);
  f.click('btn-stop-internal_2-ollama');
  f.pending.ollamaStop.resolve({});
  await rtSettle();
  assert.deepStrictEqual(f.calls, [['ollamaStart'], ['ollamaStop']]);
  assert.strictEqual(f.feedback().dataset.outcome, 'unconfirmed');
});

test('runtime view: Redeploy asks platform.confirm, then calls runtimeClient once and reloads the listing', async () => {
  const declined = await rt2Fixture({ confirm: () => false });
  await declined.activate();
  declined.click('btn-redeploy-internal_2');
  assert.strictEqual(declined.confirms.length, 1);
  assert.match(declined.confirms[0], /^Redeploy the WHOLE profile bundle of internal_2/);
  assert.deepStrictEqual(declined.calls, [], 'declined → no call');

  const f = await rt2Fixture();
  await f.activate();
  f.click('btn-redeploy-internal_2');
  f.click('btn-redeploy-internal_2');
  assert.deepStrictEqual(f.calls, [['deployClientBundle', 'internal_2']]);
  assert.strictEqual(f.byId('btn-redeploy-internal_2').disabled, true);
  assert.strictEqual(f.byId('btn-start-internal_2-vllm').textContent, 'Start');
  f.pending.deployClientBundle.resolve({ ok: true, status: 'SYNCED',
    clients: [{ client_id: 'internal_2', status: 'ACTIVATED' }] });
  await rtSettle();
  assert.strictEqual(f.store.reloads, 1);
  assert.strictEqual(f.feedback().dataset.outcome, 'success');
  assert.strictEqual(f.feedback().textContent, 'Redeploy converged — Bundle activated on the device.');
  assert.strictEqual(f.feedback().title, 'ACTIVATED / SYNCED');
  assert.strictEqual(f.byId('btn-redeploy-internal_2').disabled, false);

  f.click('btn-redeploy-internal_2');
  f.pending.deployClientBundle.resolve({ ok: true, status: 'SYNCED',
    clients: [{ client_id: 'internal_2', status: 'ACTIVATION_UNVERIFIED' }] });
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'unconfirmed');
  assert.match(f.feedback().textContent, /^Redeploy not confirmed — /, 'ok:true is not success');
  f.click('btn-redeploy-internal_2');
  f.pending.deployClientBundle.reject(Object.assign(new Error('x'), { status: 404, unsupported: true }));
  await rtSettle();
  assert.strictEqual(f.feedback().dataset.outcome, 'refused');
  assert.match(f.feedback().textContent, /does not offer redeploy yet/);
});

test('runtime view: deploy axis, bundle signal and sticky profile-change notices', async () => {
  const f = await rt2Fixture();
  f.store.profiles[0].deploy_state = 'NOT_GENERATABLE';
  f.store.profiles[0].deploy_reason = { code: 'REGISTRY_ROW_NOT_GENERATABLE', field: 'container_image' };
  await f.activate();
  const axis = f.byId('deploy-axis-internal_2-vllm');
  assert.strictEqual(axis.textContent,
    'NOT_GENERATABLE · REGISTRY_ROW_NOT_GENERATABLE · container_image→ Complete the Registry row: container_image');
  const redeploy = f.byId('btn-redeploy-internal_2');
  assert.strictEqual(redeploy.disabled, true, 'a blocked bundle is refused');
  assert.match(redeploy.title, /will be REFUSED until this row is completed: vllm-a \(container_image\)/);
  assert.strictEqual(f.byId('btn-start-internal_2-vllm').disabled, true, 'deploy refusal refuses Start');

  f.store.change = { seq: 1, adopted: [{ client_id: 'internal_2', name: 'vllm-c' }], removed: [], deployChanged: [] };
  f.store.emit();
  f.store.emit();                                        // same seq: said once
  const notices = rtByClass(f.root, 'runtime-notice');
  assert.strictEqual(notices.length, 1);
  assert.strictEqual(notices[0].textContent, 'The profile list changed — adopted: vllm-c.');
  assert.deepStrictEqual(f.timers.pending().filter(ms => ms === 8000), [], 'a sticky notice has no timeout');
});

test('runtime view: feedback timeouts are cleared on deactivate; commands settle without painting', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  f.click('btn-stop-internal_2-vllm');
  f.pending.stop.resolve({ ok: true });
  await rtSettle();
  assert.deepStrictEqual(f.timers.pending(), [8000]);
  f.click('btn-stop-internal_2-vllm');                  // in flight across the switch
  f.view.deactivate();
  assert.deepStrictEqual(f.timers.pending(), [], 'feedback timeout cleared');
  f.pending.stop.resolve({ ok: true });
  await rtSettle();
  assert.deepStrictEqual(f.timers.pending(), [], 'a late answer paints nothing');
  await f.view.activate({ isCurrent: () => true });
  await rtSettle();
  assert.strictEqual(f.byId('btn-stop-internal_2-vllm').disabled, false, 'latch released');
  assert.strictEqual(f.store.activeSubscriptions(), 1);
  assert.deepStrictEqual(f.timers.intervals, []);
});

test('runtime view: a visible page re-polls status only while the view is current', async () => {
  const f = await rt2Fixture();
  await f.activate();
  assert.strictEqual(f.visibility.fns.size, 1);
  const [fn] = [...f.visibility.fns];
  const pokes = f.store.pokes;
  fn(true);
  assert.strictEqual(f.store.pokes, pokes + 1);
  fn(false);
  assert.strictEqual(f.store.pokes, pokes + 1, 'hidden does nothing');
  f.view.deactivate();
  assert.strictEqual(f.visibility.fns.size, 0, 'unregistered on deactivate');
  fn(true);
  assert.strictEqual(f.store.pokes, pokes + 1, 'a stale callback does nothing');
  assert.deepStrictEqual(f.calls, [], 'never an automatic Heavy refresh');
  const late = await rt2Fixture();
  late.view.mount(late.root);
  await late.view.activate({ isCurrent: () => false });
  assert.strictEqual(late.visibility.registrations, 0);
});

test('runtime view: a rejected ensureProfiles() is a visible error line until a reload succeeds', async () => {
  const f = await rt2Fixture({ ensureProfiles: async () => { throw new Error('HTTP 500'); } });
  await f.activate();
  const line = rtByClass(f.root, 'rtl-load-error')[0];
  assert.ok(line, 'error line shown');
  assert.strictEqual(line.textContent, 'The profile list could not be loaded: HTTP 500. Press Refresh to try again.');
  assert.strictEqual(line.getAttribute('role'), 'alert');
  assert.ok(f.byId('rtl-accordion-internal_2'), 'the view still renders');
  await f.validate();
  f.click('btn-refresh-internal_2-vllm');
  f.pending.refresh.resolve({ control_state: 'CONTROLLED', readiness: 'INDETERMINATE' });
  await rtSettle();
  assert.strictEqual(rtByClass(f.root, 'rtl-load-error').length, 0, 'cleared by a successful reload');
});

test('runtime view: closed maps are the pinned exports; the Panel-API reads the store', async () => {
  const m = await rtViewModule;
  // BL-185 AP-9a: the served renderer these maps were proven equal to is
  // retired; the oracles above now read these exact objects.
  for (const name of ['DEPLOY_REASON_ACTIONS', 'DEPLOY_OUTCOMES', 'CONTROL_READINESS_TEXT']) {
    assert.strictEqual(m[name], (await finalView)[name], `${name} is the export the oracles pin`);
  }
  const f = await rt2Fixture();
  await f.activate();
  assert.strictEqual(f.view.isReady('internal_2'), false);
  f.store.runtime.internal_2 = { vllm: { state: 'READY', profile: 'vllm-a' } };
  f.store.profiles[0].model_id = 'org/alpha';
  f.store.emit();
  assert.strictEqual(f.view.getActiveRuntime('internal_2'), 'vllm');
  assert.strictEqual(f.view.getActiveModelId('internal_2'), 'org/alpha');
  assert.strictEqual(f.view.isReady('internal_2'), true);
});

// --- BL-185 AP-4c-1: import smoke, one per converted module ------------------
// Each module is imported as native ESM and used while every browser global it
// once read is POISONED: a module that still read window.OS_ORGANISM_CONFIG,
// localStorage or document would pick the poison up, and the assertion names it.
const smokePath = require('node:path');
const { pathToFileURL: smokeUrl } = require('node:url');
const smokeImport = rel => import(smokeUrl(smokePath.join(__dirname, rel)).href);
const SMOKE_POISON_CONFIG = Object.freeze({
  clientId: 'POISON',
  services: {
    router: { baseUrl: '/POISON', primary: { baseUrl: '/POISON' } },
    access: { baseUrl: '/POISON' },
    m2: { baseUrl: '/POISON' },
  },
});
async function withPoisonedGlobals(fn) {
  const poison = {
    window: { OS_ORGANISM_CONFIG: SMOKE_POISON_CONFIG },
    document: { visibilityState: 'hidden' },
    localStorage: {
      getItem: () => 'POISON',
      setItem() { throw new Error('the global localStorage was written'); },
      removeItem() { throw new Error('the global localStorage was written'); },
    },
  };
  const saved = Object.keys(poison).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  for (const [name, value] of Object.entries(poison)) {
    Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });
  }
  try {
    return await fn();
  } finally {
    for (const [name, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  }
}
function assertNoGlobal(name) {
  assert.ok(!(name in globalThis), `${name} became a global`);
  assert.ok(!(globalThis.window && name in globalThis.window), `${name} was put on window`);
}
async function withFetch(stub, fn) {
  const saved = globalThis.fetch;
  globalThis.fetch = stub;
  try { return await fn(); } finally { globalThis.fetch = saved; }
}

test('AP-4c-1 smoke: api-client exports OsApiClient and requests without a window', async () => {
  const mod = await smokeImport('../services/api-client.js');
  assert.deepStrictEqual(Object.keys(mod), ['OsApiClient']);
  assertNoGlobal('OsApiClient');
  await withPoisonedGlobals(async () => {
    const client = new mod.OsApiClient('/base', 'slot-a');
    const seen = [];
    await withFetch(async (url, init) => {
      seen.push([url, init.method, init.headers['X-Client-Id'], init.body]);
      return { ok: true };
    }, () => client.request('POST', '/x', { a: 1 }));
    assert.deepStrictEqual(seen, [['/base/x', 'POST', 'slot-a', '{"a":1}']]);
  });
});

test('AP-4c-1 smoke: router-client takes config as an option and keeps its defaults', async () => {
  const mod = await smokeImport('../services/router-client.js');
  const { OsApiClient } = await smokeImport('../services/api-client.js');
  assert.deepStrictEqual(Object.keys(mod), ['RouterClient']);
  assertNoGlobal('RouterClient');
  await withPoisonedGlobals(() => {
    const plain = new mod.RouterClient();
    assert.ok(plain instanceof OsApiClient, 'extends the imported base');
    assert.deepStrictEqual([plain.baseUrl, plain.clientId], ['/router', 'gepetto_ui'], 'window.OS_ORGANISM_CONFIG was read');
    const set = new mod.RouterClient({ config: { clientId: 'c', services: { router: { primary: { baseUrl: '/r' } } } } });
    assert.deepStrictEqual([set.baseUrl, set.clientId], ['/r', 'c']);
    assert.deepStrictEqual(set.getRouterInfo(), { name: 'Router', contract: 'vnext' });
  });
});

test('AP-4c-1 smoke: heavy-client takes config as an option and keeps its defaults', async () => {
  const mod = await smokeImport('../services/heavy-client.js');
  const { OsApiClient } = await smokeImport('../services/api-client.js');
  assert.deepStrictEqual(Object.keys(mod), ['HeavyClient']);
  assertNoGlobal('HeavyClient');
  await withPoisonedGlobals(async () => {
    const plain = new mod.HeavyClient();
    assert.ok(plain instanceof OsApiClient, 'extends the imported base');
    assert.deepStrictEqual([plain.baseUrl, plain.clientId], ['/router', 'gepetto_ui'], 'window.OS_ORGANISM_CONFIG was read');
    const set = new mod.HeavyClient({ config: { clientId: 'c', services: { router: { primary: { baseUrl: '/r' } } } } });
    assert.deepStrictEqual([set.baseUrl, set.clientId], ['/r', 'c']);
    const urls = [];
    const status = await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ state: 'OFF' }) };
    }, () => set.getStatus());
    assert.deepStrictEqual([urls, status], [['/r/api/heavy/status'], { state: 'OFF' }]);
  });
});

test('AP-4c-1 smoke: runtime-client takes config as an option and keeps its defaults', async () => {
  const mod = await smokeImport('../services/runtime-client.js');
  const { OsApiClient } = await smokeImport('../services/api-client.js');
  assert.deepStrictEqual(Object.keys(mod), ['RuntimeClient']);
  assertNoGlobal('RuntimeClient');
  await withPoisonedGlobals(async () => {
    const plain = new mod.RuntimeClient();
    assert.ok(plain instanceof OsApiClient, 'extends the imported base');
    assert.deepStrictEqual([plain.baseUrl, plain.clientId], ['/router', 'gepetto_ui'], 'window.OS_ORGANISM_CONFIG was read');
    const set = new mod.RuntimeClient({ config: { clientId: 'c', services: { router: { primary: { baseUrl: '/r' } } } } });
    assert.deepStrictEqual([set.baseUrl, set.clientId], ['/r', 'c']);
    const urls = [];
    await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ token: 't' }) };
    }, () => set.getProfilesToken());
    assert.deepStrictEqual(urls, ['/r/api/profiles/token']);
  });
});

test('AP-4c-1 smoke: runtime-status-store takes storage, visibility and timers as options', async () => {
  const mod = await smokeImport('../services/runtime-status-store.js');
  assert.deepStrictEqual(Object.keys(mod), ['RuntimeStatusStore']);
  assertNoGlobal('RuntimeStatusStore');
  await withPoisonedGlobals(() => {
    const clients = { runtimeClient: {}, heavyClient: {}, accessClient: {} };
    const bare = new mod.RuntimeStatusStore(clients);
    assert.strictEqual(bare._lsGet('k'), null, 'the global localStorage was read');
    bare._lsSet('k', 'v');   // no storage: dropped, never the global, never fatal
    assert.strictEqual(bare._isVisible(), true, 'the global document was read');

    const kept = new Map([['gepetto.rtl.k', 'v']]);
    const storage = {
      getItem: key => (kept.has(key) ? kept.get(key) : null),
      setItem: (key, value) => kept.set(key, value),
      removeItem: key => kept.delete(key),
    };
    const armed = [];
    const cleared = [];
    let visible = false;
    const store = new mod.RuntimeStatusStore({
      ...clients, storage, isVisible: () => visible,
      timers: {
        setInterval: (fn, ms) => { armed.push([fn, ms]); return 7; },
        clearInterval: id => cleared.push(id),
        setTimeout, clearTimeout,
      },
    });
    assert.strictEqual(store._lsGet('k'), 'v');
    store._lsSet('w', 'x');
    assert.strictEqual(kept.get('gepetto.rtl.w'), 'x');
    let polls = 0;
    store._poll = () => { polls += 1; };
    store.startPolling(2000);
    assert.deepStrictEqual([armed.length, armed[0][1], polls], [1, 2000, 1], 'one interval, one baseline poll');
    armed[0][0]();
    assert.strictEqual(polls, 1, 'a hidden host was polled');
    visible = true;
    armed[0][0]();
    assert.strictEqual(polls, 2);
    store.stopPolling();
    assert.deepStrictEqual(cleared, [7]);
  });
});

test('AP-4c-1 smoke: runtime-control-gating exports RuntimeControlGating and decides without a window', async () => {
  const mod = await smokeImport('./runtime-control-gating.js');
  assert.deepStrictEqual(Object.keys(mod), ['RuntimeControlGating']);
  assertNoGlobal('RuntimeControlGating');
  await withPoisonedGlobals(() => {
    const gate = mod.RuntimeControlGating.decide({ canStart: true, canStop: false, canRefresh: true }, {});
    assert.deepStrictEqual([gate.start.disabled, gate.stop.disabled, gate.refresh.disabled], [false, true, false]);
    assert.match(mod.RuntimeControlGating.explain({}, { stale: true }), /stale/);
  });
});

// ---------------------------------------------------------------------------
// BL-185 AP-9a (F185-29 ruling A): G4/G5 oracles that used to drive the retired
// RuntimeLaunchPanel, re-homed onto the gating module and the final Runtime
// view. Same names, same properties; only fixture access changed.
// ---------------------------------------------------------------------------

function rtTitled(node) {
  for (let n = node; n; n = n.parentNode) if (n.title) return n.title;
  return '';
}

test('control permissions fail closed for stale, missing and non-boolean flags; busy is per control', async () => {
  const gating = rtGating;
  for (const flags of [{}, { canStart: 'true', canStop: 1, canRefresh: null }]) {
    // The three controls the backend publishes a `can_*` flag for. Named
    // rather than iterated over the whole verdict since BL-152 AP-4 WO-4c:
    // `redeploy` is deliberately NOT one of them (there is no `can_redeploy`,
    // and borrowing one would refuse a bundle redeploy exactly when a runtime
    // is attached), so it is asserted on its own rule below.
    for (const name of ['start', 'stop', 'refresh']) {
      assert.strictEqual(gating.decide(flags)[name].disabled, true, name);
    }
  }
  // The bundle control fails closed on the two facts that DO bear on it: a
  // snapshot nobody can vouch for, and any control already holding the
  // Router's single operation slot.
  assert.strictEqual(gating.decide({}).redeploy.disabled, false);
  assert.strictEqual(gating.decide({}, { stale: true }).redeploy.disabled, true);
  assert.strictEqual(
    gating.decide({}, { busy: new Set(['start']) }).redeploy.disabled, true,
  );
  // The same verdicts on the final view's buttons.
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  const btn = (name) => f.byId(`btn-${name}-internal_2-vllm`);
  f.store.quality = 'UNKNOWN_STATUS_STALE';
  f.store.emit();
  for (const name of ['start', 'stop', 'refresh']) assert.strictEqual(btn(name).disabled, true, name);
  assert.match(rtTitled(btn('start')), /Status is stale/);
  f.store.quality = 'OK';
  f.store.emit();
  f.click('btn-stop-internal_2-vllm');
  assert.strictEqual(btn('stop').disabled, true);
  assert.strictEqual(btn('refresh').disabled, false);
  f.pending.stop.resolve({ status: 'accepted' });
  await rtSettle();
  assert.strictEqual(btn('stop').disabled, false);
});

test('BL143 in-flight load only latches Start while backend-permitted Stop remains available', async () => {
  const f = await rt2Fixture();
  await f.activate();
  await f.validate();
  const pokes = f.store.pokes;
  f.click('btn-start-internal_2-vllm');
  assert.deepStrictEqual(f.calls, [['load', 'vllm-a', null]]);
  assert.strictEqual(f.byId('btn-stop-internal_2-vllm').disabled, false);
  assert.strictEqual(f.byId('btn-start-internal_2-vllm').textContent, '…');
  f.pending.load.resolve({});
  await rtSettle();
  assert.strictEqual(f.byId('btn-start-internal_2-vllm').disabled, false, 'nothing left in flight');
  assert.strictEqual(f.store.pokes, pokes + 1);
});

test('F152-27 a row the device holds no Spec for is not previewed there', async () => {
  for (const state of ['NOT_GENERATABLE', 'NOT_DEPLOYED']) {
    const f = await rt2Fixture();
    f.store.profiles[0].deploy_state = state;
    await f.activate();
    assert.deepStrictEqual(f.heavy.requests.filter(r => r.profileId === 'vllm-a'), [],
      `the device was asked for a Spec it cannot hold (${state})`);
    assert.ok(!rtByClass(f.root, 'runtime-feedback').some(n => /not found/i.test(n.textContent)),
      'a "Profile not found" style message was shown');
  }

  // A row whose Spec is on the device (even a stale one) is still previewed.
  const f = await rt2Fixture();
  f.store.profiles[0].deploy_state = 'STALE';
  await f.activate();
  assert.deepStrictEqual(f.heavy.requests.map(r => r.profileId), ['vllm-a']);
});

// ---------------------------------------------------------------------------
// BL-185 AP-9a addendum 2 (F185-30 ruling): the remaining classic-panel
// oracles, re-pinned on the final Runtime view, its exports and the real
// RuntimeStatusStore. Sourced from the originals (D:\Temp\bl185-ap9a\orig\
// ui-behavior.test.js); same names, same properties, same expected values --
// only the access path changes.
// ---------------------------------------------------------------------------

const rtFactoriesModule = import(rtFileUrl(path.join(__dirname, '..', 'app', 'factories.js')).href);
const rtLast = (root, cls) => rtByClass(root, cls).pop() || null;

function withReason(state, code, extra = {}) {
  return { deploy_state: state, deploy_reason: Object.assign({ code }, extra) };
}

// --- the control axis -------------------------------------------------------

test('re-acquired runtime remains RUNNING rather than READY and projects the control axis', async () => {
  const m = await rtViewModule;
  const { isChatReady } = await rtFactoriesModule;
  assert.strictEqual(m.smartStateText({ state: 'RUNNING' }), 'Running (re-acquired)');
  assert.strictEqual(isChatReady({ heavy: { state: 'RUNNING' }, ollama: { active: false } }), false,
    'physical re-acquisition is not chat readiness');
  const f = await rt2Fixture();
  f.store.heavy = { ...f.store.heavy, state: 'RUNNING', readiness: 'UNKNOWN', instanceId: '1234567890123456' };
  await f.activate();
  const axis = f.byId('control-axis-internal_2-vllm');
  assert.strictEqual(rtByClass(axis, 'control-state')[0].textContent, 'CONTROLLED');
  assert.strictEqual(rtByClass(axis, 'control-readiness')[0].textContent, 'readiness: UNKNOWN');
  const instance = rtByClass(axis, 'control-instance')[0];
  assert.strictEqual(instance.title, '1234567890123456');
  assert.strictEqual(instance.textContent, 'instance: 123456789012…');
});

test('control-axis live repaint creates unresolved diagnostics and removes stale reasons on recovery', async () => {
  const f = await rt2Fixture();
  await f.activate();
  const axis = () => f.byId('control-axis-internal_2-vllm');
  const one = (cls) => rtByClass(axis(), cls)[0] || null;
  f.store.heavy = { ...f.store.heavy, controlState: 'UNRESOLVED', readiness: 'NOT_READY',
    controlDiagnostic: 'Agent unreachable', instanceId: 'abcdefghijklmnop' };
  f.store.emit();
  assert.strictEqual(one('control-state').textContent, 'UNRESOLVED');
  assert.strictEqual(one('control-readiness').textContent, 'readiness: NOT_READY');
  assert.strictEqual(one('control-instance').title, 'abcdefghijklmnop');
  assert.strictEqual(one('control-instance').hidden, false);
  assert.strictEqual(one('control-diagnostic').textContent, 'Agent unreachable');
  f.store.heavy = { ...f.store.heavy, controlState: 'CONTROLLED', instanceId: null, controlDiagnostic: null };
  f.store.emit();
  assert.strictEqual(one('control-state').textContent, 'CONTROLLED');
  assert.strictEqual(one('control-instance').hidden, true);
  assert.strictEqual(one('control-diagnostic'), null);
});

// --- deploy truth on the selected profile -----------------------------------

async function deployFixture(profile, heavy = {}) {
  const f = await rt2Fixture();
  const row = { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_id: 'model-a',
    model_display_name: 'Alpha', kv_cache_budget_ui_max: 0.85 };
  f.store.profiles = [Object.assign(row, profile)];
  f.store.heavy = { controlState: 'CONTROLLED', readiness: 'NOT_READY',
    canStart: true, canStop: false, canRefresh: true, ...heavy };
  await f.activate();
  f.axis = () => f.byId('deploy-axis-internal_2-vllm').textContent;
  f.start = () => f.byId('btn-start-internal_2-vllm');
  return f;
}

test('BL152 an older Router with no deploy_state key changes nothing at all', async () => {
  const f = await deployFixture({});          // no deploy_state key at all
  assert.strictEqual(f.axis(), '', 'an old DTO rendered a deploy badge');
  assert.strictEqual(f.start().disabled, false, 'can_start alone must decide');
  // And the refusal is genuinely absent rather than accidentally false: the
  // same fixture with can_start false is still refused, by can_start.
  f.store.heavy = { ...f.store.heavy, canStart: false };
  f.store.emit();
  assert.strictEqual(f.start().disabled, true);
});

test('BL152 an explicit null deploy_state is no deploy axis and no refusal', async () => {
  const f = await deployFixture({ deploy_state: null, deploy_reason: null });
  assert.strictEqual(f.axis(), '');
  assert.strictEqual(f.start().disabled, false);
});

test('BL152 an unrecognised reason code renders the code, never nothing', async () => {
  const f = await deployFixture({ deploy_state: 'UNVERIFIED', deploy_reason: { code: 'SOMETHING_NEW' } });
  assert.match(f.axis(), /SOMETHING_NEW/);
  assert.match(f.axis(), /UNVERIFIED/);
  assert.strictEqual(f.start().disabled, true);
});

test('BL152 Stop and Refresh stay available while Start is deploy-refused', async () => {
  const f = await deployFixture(withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
    { canStop: true, canRefresh: true });
  assert.strictEqual(f.start().disabled, true);
  assert.strictEqual(f.byId('btn-stop-internal_2-vllm').disabled, false);
  assert.strictEqual(f.byId('btn-refresh-internal_2-vllm').disabled, false);
});

// --- the bundle signal --------------------------------------------------------

async function signalFixture(...profiles) {
  const f = await rt2Fixture();
  f.store.profiles = profiles.map((p, index) => Object.assign({
    profile_id: `vllm-${index}`, client_id: 'internal_2',
    runtime: 'vllm', model_id: 'model-a',
  }, p));
  f.store.heavy = { controlState: 'CONTROLLED', readiness: 'NOT_READY',
    canStart: true, canStop: false, canRefresh: true };
  await f.activate();
  const m = await rtViewModule;
  f.button = () => f.byId('btn-redeploy-internal_2');
  f.signal = () => m.classifyBundleSignal(m.mapProfiles(f.store.getProfiles()), 'internal_2');
  return f;
}

test('BL152 every reason code carries a bundle classification', async () => {
  const map = (await rtViewModule).DEPLOY_REASON_ACTIONS;
  const allowed = new Set(['needed', 'blocked', 'unhelped', 'settled']);
  for (const [code, entry] of Object.entries(map)) {
    assert.ok(entry.bundle, `${code} has no bundle classification`);
    assert.ok(allowed.has(entry.bundle), `${code}: ${entry.bundle}`);
  }
  for (const [code, entry] of Object.entries(map)) {
    if (entry.bundle === 'needed') assert.match(entry.text, /redeploy/i, code);
    if (entry.bundle === 'blocked') assert.match(entry.text, /registry row/i, code);
  }
});

test('BL152 exactly the three redeploy reasons are classified as needed', async () => {
  const map = (await rtViewModule).DEPLOY_REASON_ACTIONS;
  const needed = Object.keys(map).filter(code => map[code].bundle === 'needed');
  assert.deepStrictEqual(needed.sort(), [
    'PROFILE_ABSENT_ON_DEVICE', 'REVISION_MISMATCH', 'REVISION_NOT_REPORTED',
  ]);
  const blocked = Object.keys(map).filter(code => map[code].bundle === 'blocked');
  assert.deepStrictEqual(blocked.sort(), [
    'PROFILE_NOT_PROJECTABLE', 'REGISTRY_ROW_NOT_GENERATABLE',
  ]);
});

for (const code of [
  'PROFILE_ABSENT_ON_DEVICE',
]) {
  test(`BL152 ${code} marks the bundle control as needed`, async () => {
    const f = await signalFixture(withReason('NOT_DEPLOYED', code));
    assert.strictEqual(f.signal().state, 'needed');
    assert.match(f.button().className, /btn-redeploy-needed/);
    assert.match(f.button().title, /1 profile needs a redeploy/);
    assert.strictEqual(f.button().disabled, false);
  });
}

test('BL152 the hint names how many profiles need it, and which', async () => {
  const f = await signalFixture(
    withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
    withReason('STALE', 'REVISION_MISMATCH'),
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  );
  const signal = f.signal();
  assert.strictEqual(signal.state, 'needed');
  assert.strictEqual(signal.count, 2);
  assert.match(f.button().title, /2 profiles need a redeploy/);
  assert.match(f.button().title, /vllm-0, vllm-1/);
  assert.match(f.button().title, /Ship this client's whole profile bundle/);
});

for (const code of [
  'AGENT_UNREACHABLE', 'AGENT_TOO_OLD', 'CLIENT_UNBOUND',
  'AGENT_INVENTORY_INCOMPLETE',
]) {
  test(`BL152 ${code} never signals, because a redeploy cannot fix it`, async () => {
    const f = await signalFixture(withReason('UNVERIFIED', code));
    assert.strictEqual(f.signal().state, 'unknown');
    assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
    assert.match(f.button().title, /could not be checked against the device/);
    assert.match(f.button().title, new RegExp(code));
    assert.doesNotMatch(f.button().title, /already holds/);
    assert.strictEqual(f.button().disabled, false);
  });
}

test('BL152 an unprojectable row blocks too, even with no field to name', async () => {
  const f = await signalFixture(withReason('NOT_GENERATABLE', 'PROFILE_NOT_PROJECTABLE'));
  assert.strictEqual(f.signal().state, 'blocked');
  assert.match(f.button().title, /vllm-0/);
  assert.doesNotMatch(f.button().title, /\(\)/, 'an empty field rendered as ()');
});

test('BL152 BLOCKED takes precedence over NEEDED', async () => {
  const f = await signalFixture(
    withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
    withReason('STALE', 'REVISION_MISMATCH'),
    withReason('NOT_GENERATABLE', 'REGISTRY_ROW_NOT_GENERATABLE', { field: 'port' }),
  );
  assert.strictEqual(f.signal().state, 'blocked');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
  assert.match(f.button().title, /REFUSED/);
  assert.doesNotMatch(f.button().title, /profiles need a redeploy/);
});

test('BL152 only this client counts; another client never moves the signal', async () => {
  const f = await signalFixture(withReason('DEPLOYED', 'REVISION_MATCHES'));
  f.store.profiles.push({
    profile_id: 'other-a', client_id: 'internal_3', runtime: 'vllm',
    ...withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
  });
  f.store.emit();
  assert.strictEqual(f.signal().state, 'neutral');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
});

test('BL152 all deployed is neutral, and the control says so instead of offering', async () => {
  const f = await signalFixture(
    withReason('DEPLOYED', 'REVISION_MATCHES'),
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  );
  const signal = f.signal();
  assert.strictEqual(signal.state, 'neutral');
  assert.strictEqual(signal.count, 2, 'the hint counts the rows it actually checked');
  assert.strictEqual(f.button().disabled, true);
  assert.match(f.button().title, /already holds every profile of this client/);
  assert.match(f.button().title, /2 rows/);
  assert.match(f.button().title, /Ship this client's whole profile bundle/);
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
});

test('BL152 a needed bundle is the ONE state that keeps the control offered', async () => {
  const f = await signalFixture(withReason('STALE', 'REVISION_MISMATCH'));
  assert.strictEqual(f.signal().state, 'needed');
  assert.strictEqual(f.button().disabled, false);

  // ...and the transport refusals still outrank it: a stale snapshot, then any
  // control in flight (here Refresh; Start is deploy-refused on a STALE row).
  f.store.quality = 'UNKNOWN_STATUS_STALE';
  f.store.emit();
  assert.strictEqual(f.button().disabled, true);
  f.store.quality = 'OK';
  f.store.emit();
  assert.strictEqual(f.button().disabled, false);
  f.click('btn-refresh-internal_2-vllm');
  assert.strictEqual(f.button().disabled, true);
});

test('BL152 one unreadable row stops a half-checked client reading as settled', async () => {
  const f = await signalFixture(
    withReason('DEPLOYED', 'REVISION_MATCHES'),
    withReason('UNVERIFIED', 'AGENT_UNREACHABLE'),
  );
  assert.strictEqual(f.signal().state, 'unknown');
  assert.strictEqual(f.button().disabled, false);
  assert.match(f.button().title, /vllm-1 \(AGENT_UNREACHABLE\)/);
  assert.doesNotMatch(f.button().title, /already holds/);
});

test('BL152 an older Router leaves the control OFFERED, and says why', async () => {
  const f = await signalFixture({}, {});
  assert.strictEqual(f.signal().state, 'unknown');
  assert.match(f.signal().hint, /does not report deploy state/);
  assert.strictEqual(f.button().className, 'btn-redeploy os-btn os-btn-secondary');
  assert.strictEqual(f.button().disabled, false);
  assert.doesNotMatch(f.button().title, /already holds/);
});

test('BL152 a client with no readable profiles is unknown, never settled', async () => {
  const f = await signalFixture();
  assert.strictEqual(f.signal().state, 'unknown');
  assert.match(f.signal().hint, /owns no profiles/);
  assert.strictEqual(f.button().disabled, false);
});

test('BL152 an unrecognised reason code is never signalled on, and never settled', async () => {
  const f = await signalFixture(withReason('UNVERIFIED', 'SOMETHING_NEW'));
  assert.strictEqual(f.signal().state, 'unknown');
  assert.match(f.button().title, /SOMETHING_NEW/);
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
  assert.strictEqual(f.button().disabled, false);
});

test('BL152 the signal follows the profile lane, with no timer', async () => {
  const f = await signalFixture(withReason('STALE', 'REVISION_MISMATCH'));
  const before = f.timers.intervals.length;
  assert.match(f.button().className, /btn-redeploy-needed/);

  // The lane reloads and the device now holds everything.
  f.store.profiles = [Object.assign(
    { profile_id: 'vllm-0', client_id: 'internal_2', runtime: 'vllm' },
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  )];
  f.store.emit();
  assert.strictEqual(f.button().className, 'btn-redeploy os-btn os-btn-secondary');
  assert.strictEqual(f.button().disabled, true);
  assert.match(f.button().title, /already holds every profile/);
  assert.strictEqual(f.timers.intervals.length, before, 'the signal armed a timer');
});

test('saved closure cannot hide the selectors or the client bundle signal', async () => {
  const f = await rt2Fixture();
  f.store.profiles = [Object.assign({ profile_id: 'vllm-0', client_id: 'internal_2', runtime: 'vllm' },
    withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'))];
  f.store.getAccordionOpen = () => false;
  await f.activate();
  f.click('rtl-title-internal_2');
  for (const id of ['runtime-select-internal_2', 'profile-select-internal_2-vllm']) {
    const selector = f.byId(id);
    assert.ok(selector);
    for (let n = selector; n; n = n.parentNode) assert.notStrictEqual(n.tagName, 'DETAILS');
  }
  assert.ok(!f.store.calls.some(([name]) => name === 'setAccordionOpen'));
  const button = f.byId('btn-redeploy-internal_2');
  assert.match(button.className, /btn-redeploy-needed/,
    'the signal is not on the always-visible control');
  for (let n = button.parentNode; n; n = n.parentNode) {
    assert.notStrictEqual(n.tagName, 'DETAILS', 'the signal is inside the collapsible accordion');
  }
  // And it is a CLASS on the control, never status text in the summary.
  assert.strictEqual(rtByClass(f.root, 'state-text-inline').length, 0);
});

// --- the redeploy operator surface ------------------------------------------

function converged(status, legStatus, extra = {}) {
  return {
    ok: status === 'SYNCED' || status === 'UNCHANGED',
    client_id: 'internal_2',
    scope: 'client_profile_bundle',
    status,
    message: 'reconciler said so',
    clients: [Object.assign({
      client_id: 'internal_2', status: legStatus, profile_bundle_id: 'a'.repeat(64),
      profile_ids: ['vllm-a'], refusals: [], phase: 'activate', detail: '',
    }, extra)],
  };
}
const bundleResponse = converged;

async function redeployFixture() {
  const f = await rt2Fixture();
  f.store.profiles = [{ profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    model_id: 'model-a', model_display_name: 'Llama-3.1-70B', kv_cache_budget_ui_max: 0.85 }];
  await f.activate();
  await f.validate();
  f.button = () => f.byId('btn-redeploy-internal_2');
  f.said = () => {
    const n = rtLast(f.root, 'runtime-feedback');
    if (!n) return null;
    const level = (/feedback-(\w+)/.exec(n.className) || [])[1];
    return { level, text: n.textContent, title: n.title || '' };
  };
  f.redeploy = async (answer) => {
    f.click('btn-redeploy-internal_2');
    answer(f.pending.deployClientBundle);
    await rtSettle();
  };
  return f;
}

test('BL152 a second press while the first runs cannot reach the route', async () => {
  const f = await redeployFixture();
  f.click('btn-redeploy-internal_2');
  assert.strictEqual(f.calls.filter(c => c[0] === 'deployClientBundle').length, 1);
  assert.strictEqual(f.button().disabled, true);
  assert.strictEqual(f.button().textContent, '…');
  f.click('btn-redeploy-internal_2');
  f.pending.deployClientBundle.resolve(converged('SYNCED', 'ACTIVATED'));
  await rtSettle();
  assert.strictEqual(f.calls.filter(c => c[0] === 'deployClientBundle').length, 1, 'the route was entered more than once');
});

test('BL152 an unrecognised leg status renders its raw value, never nothing', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(converged('DEGRADED', 'SOMETHING_NEW')));
  assert.match(f.said().text, /SOMETHING_NEW/);
  assert.match(f.said().text, /Unrecognised outcome/);
  assert.strictEqual(f.store.reloads, 1);
});

test('BL152 a refusing leg surfaces its refusals and detail without parsing prose', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(converged('DEGRADED', 'REFUSED', {
    refusals: ['vllm-a: REQUIRED_FIELD_NULL dtype'],
    detail: 'the release did not generate',
  })));
  assert.strictEqual(f.said().title, 'REFUSED / DEGRADED');
  assert.match(f.said().text, /REQUIRED_FIELD_NULL dtype/);
  assert.match(f.said().text, /the release did not generate/);
});

test('BL152 a 409 says the slot is busy and still refreshes the list', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.reject(Object.assign(new Error('busy'), {
    status: 409, detail: 'another operation is in progress', refusal: null,
  })));
  assert.strictEqual(f.said().level, 'error');
  assert.match(f.said().text, /another operation is in progress/i);
  assert.strictEqual(f.store.reloads, 1);
});

test('BL152 a 503 binding error names the file to fix', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.reject(Object.assign(new Error('binding'), {
    status: 503,
    detail: "two targets claim client_id 'internal_2'",
    refusal: { error: 'binding_error', client_id: 'internal_2', message: "two targets claim client_id 'internal_2'" },
  })));
  assert.match(f.said().text, /binding/i);
  assert.match(f.said().text, /deployment_targets\.yaml/);
  assert.strictEqual(f.store.reloads, 1);
});

test('BL152 an older Router without the route says so, and nothing else breaks', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.reject(Object.assign(new Error('absent'), {
    status: 404, unsupported: true, detail: null, refusal: null,
  })));
  assert.strictEqual(f.said().level, 'info');
  assert.match(f.said().text, /does not offer redeploy yet/i);
  assert.strictEqual(f.store.reloads, 1);
  // The control is usable again afterwards; a 404 is not a latch.
  f.store.emit();
  assert.strictEqual(f.button().disabled, false);
});

test('BL152 AP7 a redeploy outcome reads as prose and keeps its enums in the title', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(bundleResponse('SYNCED', 'ACTIVATED')));
  const said = f.said();
  assert.strictEqual(said.level, 'info');
  assert.match(said.text, /Bundle activated/);
  assert.doesNotMatch(said.text, /\[/);
  assert.doesNotMatch(said.text, /ACTIVATED/);
  assert.doesNotMatch(said.text, /SYNCED/);
  assert.strictEqual(said.title, 'ACTIVATED / SYNCED');
});

test('BL152 AP7 an unrecognised leg status still reaches the operator verbatim', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(bundleResponse('DEGRADED', 'SOMETHING_NEW')));
  assert.match(f.said().text, /SOMETHING_NEW/);
  assert.strictEqual(f.said().title, 'SOMETHING_NEW / DEGRADED');
});

test('BL152 AP7 PROFILE_COMPLETION_REQUIRED is a warning, not an error', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(bundleResponse('DEGRADED', 'PROFILE_COMPLETION_REQUIRED', {
    refusals: ['vllm-a: dtype'],
    detail: '1 Registry row(s) are not finished; complete the columns named above.',
  })));
  const said = f.said();
  assert.strictEqual(said.level, 'warning');
  assert.match(said.text, /Registry row is not finished/i);
  assert.match(said.text, /keeps what it has/i);
  assert.match(said.text, /vllm-a: dtype/);
  assert.strictEqual(said.title, 'PROFILE_COMPLETION_REQUIRED / DEGRADED');
  assert.strictEqual(f.store.reloads, 1);
});

test('BL152 AP7 a failed reload escalates an info outcome and never demotes an error', async () => {
  const ok = await redeployFixture();
  ok.store.reloadAnswer = false;
  await ok.redeploy(d => d.resolve(bundleResponse('SYNCED', 'ACTIVATED')));
  assert.strictEqual(rtByClass(ok.root, 'runtime-feedback').length, 1);
  assert.strictEqual(ok.said().level, 'warning');
  assert.match(ok.said().text, /Bundle activated/);
  assert.match(ok.said().text, /may be out of date/i);

  const failed = await redeployFixture();
  failed.store.reloadAnswer = false;
  await failed.redeploy(d => d.reject(Object.assign(new Error('busy'), {
    status: 409, detail: 'another operation is in progress', refusal: null,
  })));
  assert.strictEqual(failed.said().level, 'error');
  assert.match(failed.said().text, /another operation is in progress/i);
  assert.match(failed.said().text, /may be out of date/i);
});

test('BL152 AP7 a successful reload adds nothing to the message', async () => {
  const f = await redeployFixture();
  await f.redeploy(d => d.resolve(bundleResponse('SYNCED', 'ACTIVATED')));
  assert.doesNotMatch(f.said().text, /out of date/i);
  assert.strictEqual(f.said().level, 'info');
});

// --- the change signal: the REAL store's token loop ------------------------

function tokenFixture(...answers) {
  const document = { visibilityState: 'visible' };
  const intervals = new Map();
  let next = 1;
  const f = { document, intervals, tokens: answers.slice(), tokenCalls: 0,
    nextLane: null, reloads: 0, reloadAnswer: true };
  const runtimeClient = {
    getProfilesToken: async () => {
      f.tokenCalls++;
      const answer = f.tokens.length > 1 ? f.tokens.shift() : f.tokens[0];
      if (answer instanceof Error) throw answer;
      return answer;
    },
    getHeavyStatus: async () => null,
    getProfiles: async () => [],
  };
  const heavyClient = { ollamaStatus: async () => ({ active: false }), ollamaModels: async () => ({ models: [] }) };
  f.store = new RuntimeStatusStore({
    runtimeClient, heavyClient, accessClient: {},
    isVisible: () => document.visibilityState === 'visible',
    timers: {
      setInterval: (fn) => { const id = next++; intervals.set(id, fn); return id; },
      clearInterval: (id) => { intervals.delete(id); },
      setTimeout, clearTimeout,
    },
  });
  // The listing the reload will install next.
  f.store.reloadProfiles = async () => {
    f.reloads++;
    if (!f.reloadAnswer) return false;
    f.store._profiles = f.nextLane || f.store._profiles;
    f.store._notify();
    return true;
  };
  return f;
}

function laneRow(id, extra = {}) {
  return Object.assign({
    profile_id: id, client_id: 'internal_2', runtime: 'vllm',
    model_display_name: id.toUpperCase(),
  }, extra);
}

test('BL152 AP7 the first token is a baseline and says nothing', async () => {
  const f = tokenFixture({ token: 'aaa', profile_count: 1 });
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa', profile_count: 1 } });
  assert.strictEqual(f.store.getProfileChange(), null);
  assert.strictEqual(f.reloads, 0);
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa', profile_count: 1 } });
  assert.strictEqual(f.store.getProfileChange(), null);
  assert.strictEqual(f.reloads, 0);
});

test('BL152 AP7 a moved token reloads the listing exactly once and names what changed', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a'), laneRow('vllm-b')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a'), laneRow('vllm-c')];

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.reloads, 1, 'one reload per change, no more and no fewer');
  const change = f.store.getProfileChange();
  assert.strictEqual(change.seq, 1);
  assert.strictEqual(change.reloadFailed, false);
  assert.strictEqual(change.adopted.map(i => i.name).join(','), 'VLLM-C');
  assert.strictEqual(change.removed.map(i => i.name).join(','), 'VLLM-B');
  assert.strictEqual(change.deployChanged.length, 0);

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.reloads, 1);
  assert.strictEqual(f.store.getProfileChange().seq, 1);
});

test('BL152 AP7 a deploy state that moved under a standing row is reported', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a', { deploy_state: 'DEPLOYED' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a', { deploy_state: 'STALE' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });

  const change = f.store.getProfileChange();
  assert.strictEqual(change.adopted.length, 0);
  assert.strictEqual(change.removed.length, 0);
  assert.strictEqual(change.deployChanged.length, 1);
  assert.strictEqual(change.deployChanged[0].name, 'VLLM-A');
  assert.strictEqual(change.deployChanged[0].from, 'DEPLOYED');
  assert.strictEqual(change.deployChanged[0].to, 'STALE');
});

test('BL152 AP7 a Router that publishes no deploy axis reports no deploy change', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a', { deploy_state: 'DEPLOYED' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.store.getProfileChange().deployChanged.length, 0);
});

test('BL152 AP7 a token failure is silent and changes nothing', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a')];
  for (const answer of [
    { ok: false },
    { ok: true, value: null },
    { ok: true, value: { token: '' } },
    { ok: true, value: { token: 42 } },
    null,
  ]) {
    await f.store._applyProfilesToken(answer);
  }
  assert.strictEqual(f.store.getProfileChange(), null);
  assert.strictEqual(f.reloads, 0);
  assert.strictEqual(f.store._profilesToken, null, 'a non-answer became a baseline');
});

test('BL152 AP7 a failed reload keeps the token so the next cycle retries', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.reloadAnswer = false;

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.reloads, 1);
  assert.strictEqual(f.store._profilesToken, 'aaa', 'the token advanced over a failed reload');
  assert.strictEqual(f.store.getProfileChange().reloadFailed, true);

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.reloads, 2, 'the retry did not happen');
  assert.strictEqual(f.store.getProfileChange().seq, 1, 'the failure was announced twice');

  f.reloadAnswer = true;
  f.nextLane = [laneRow('vllm-a'), laneRow('vllm-b')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.strictEqual(f.store._profilesToken, 'bbb');
  const change = f.store.getProfileChange();
  assert.strictEqual(change.seq, 2);
  assert.strictEqual(change.reloadFailed, false);
  assert.strictEqual(change.adopted.map(i => i.name).join(','), 'VLLM-B');
});

test('BL152 AP7 the token rides the existing loop and arms no timer of its own', async () => {
  const f = tokenFixture({ token: 'aaa' });
  const before = f.intervals.size;
  await f.store._poll();
  assert.strictEqual(f.tokenCalls, 1, 'the token was not asked on the status cycle');
  assert.strictEqual(f.intervals.size, before, 'the change signal armed a timer');
  const settle = () => new Promise(resolve => setTimeout(resolve, 0));
  f.store.startPolling(2000);
  const gated = f.intervals.size;
  await settle();
  f.document.visibilityState = 'hidden';
  const callsWhileHidden = f.tokenCalls;
  for (const callback of f.intervals.values()) callback();
  await settle();
  assert.strictEqual(f.tokenCalls, callsWhileHidden, 'the token was fetched on a hidden tab');
  f.document.visibilityState = 'visible';
  for (const callback of f.intervals.values()) callback();
  await settle();
  assert.ok(f.tokenCalls > callsWhileHidden, 'the token was not fetched on a visible tab');
  assert.strictEqual(f.intervals.size, gated);
  f.store.stopPolling();
});

// --- the change announcement ---------------------------------------------------

test('BL152 AP7 a change on a client with no card is still reported', async () => {
  const { profileChangeMessages } = await rtViewModule;
  const said = profileChangeMessages({
    seq: 1, reloadFailed: false,
    adopted: [{ profile_id: 'x', name: 'Mystery', client_id: 'internal_9' }],
    removed: [], deployChanged: [],
  }, [{ slot_id: 'internal_2' }]);
  assert.strictEqual(said.length, 1);
  assert.strictEqual(said[0].slot, 'internal_2');
  assert.match(said[0].text, /Mystery/);
  assert.match(said[0].text, /internal_9/, 'the foreign client was not named');
});

test('BL152 AP7 a failed background reload warns on every card', async () => {
  const { profileChangeMessages } = await rtViewModule;
  const said = profileChangeMessages({
    seq: 1, reloadFailed: true, adopted: [], removed: [], deployChanged: [],
  }, [{ slot_id: 'internal_2' }, { slot_id: 'internal_3' }]);
  assert.strictEqual(said.length, 2);
  for (const message of said) {
    assert.strictEqual(message.level, 'warning');
    assert.match(message.text, /rows changed/i);
    assert.match(message.text, /may be out of date/i);
  }
});

// --- F152-25 / -26 on the final view -------------------------------------------

test('F152-25 a reloaded listing rebuilds the heavy dropdown without a page reload', async () => {
  const f = await rt2Fixture();
  f.store.profiles = [{ profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    model_display_name: 'Llama-3.1-70B', model_id: 'model-a', kv_cache_budget_ui_max: 0.85 }];
  await f.activate();
  await f.validate();
  const select = () => f.byId('profile-select-internal_2-vllm');
  const labels = () => select().childNodes.map(o => o.textContent).join('|');
  assert.match(labels(), /Llama-3\.1-70B/);
  assert.doesNotMatch(labels(), /Qwen3-32B/);
  const previews = f.heavy.requests.length;

  // The change token moved: a row was adopted. Same select element, new options.
  const node = select();
  f.store.profiles = [...f.store.profiles,
    { profile_id: 'vllm-c', client_id: 'internal_2', runtime: 'vllm', model_display_name: 'Qwen3-32B' }];
  f.store.emit();
  assert.strictEqual(select(), node, 'the select was replaced, not rebuilt');
  assert.match(labels(), /Qwen3-32B/);
  assert.strictEqual(f.heavy.requests.length, previews, 'the selection did not move, so no new preview');

  // The selected row was deleted: it leaves the dropdown and the selection moves.
  f.store.profiles = f.store.profiles.filter(p => p.profile_id !== 'vllm-a');
  f.store.emit();
  assert.doesNotMatch(labels(), /Llama-3\.1-70B/);
  assert.strictEqual(select().value, 'vllm-c');
  assert.deepStrictEqual(f.heavy.requests.slice(previews).map(r => r.profileId), ['vllm-c']);

  // An unchanged listing never rewrites the (possibly open) select.
  const option = select().childNodes[0];
  f.store.emit();
  assert.strictEqual(select().childNodes[0], option);
});

test('F152-25 the last row leaving shows the empty placeholder, disabled', async () => {
  const f = await rt2Fixture();
  await f.activate();
  const select = () => f.byId('profile-select-internal_2-vllm');
  const before = f.store.calls.length;
  f.store.profiles = [];
  f.store.emit();
  assert.match(select().childNodes.map(o => o.textContent).join('|'), /No profiles available/);
  assert.strictEqual(select().disabled, true);
  assert.deepStrictEqual(f.store.calls.slice(before).filter(c => c[0] === 'setSelectedProfile'), [],
    'a vanished selection was persisted as a profile');
});

test('F152-26 the profile-change notice stays while the imbalance persists', async () => {
  const mismatch = { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    deploy_state: 'NOT_DEPLOYED', deploy_reason: { code: 'BUNDLE_NOT_DEPLOYED' } };
  const settled = { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    deploy_state: 'DEPLOYED', deploy_reason: { code: 'REVISION_MATCHES' } };
  const f = await rt2Fixture();
  f.store.profiles = [{ ...settled }];
  await f.activate();
  f.store.change = { seq: 1, adopted: [{ client_id: 'internal_2', name: 'vllm-c' }], removed: [], deployChanged: [] };
  f.store.emit();
  const notice = () => rtByClass(f.root, 'runtime-notice')[0] || null;
  const shown = notice();
  assert.ok(shown, 'the notice was posted');

  // Age real view-owned state through its injected clock, independently of DOM.
  f.timers.advance(7999);
  f.store.emit();
  assert.strictEqual(notice(), shown);

  // Imbalance persists -> it stays, however long ago it appeared.
  f.timers.advance(600000);
  f.store.profiles = [{ ...mismatch }];
  f.store.emit();
  assert.strictEqual(notice(), shown, 'the notice was dropped while the mismatch remains');

  // A failing background reload is an imbalance too.
  f.store.profiles = [{ ...settled }];
  f.store.isProfileReloadFailing = () => true;
  f.store.emit();
  assert.strictEqual(notice(), shown);

  // Balanced again -> it goes on the next repaint.
  f.store.isProfileReloadFailing = () => false;
  f.store.emit();
  assert.strictEqual(notice(), null, 'the notice outlived its imbalance');
});

// --- BL-185 AP-X-2a: polish round 1 (PL review 2026-11-07) ----------------------

test('AP-X-2a F185-56 runtime: the status strip (shape + words) sits in the card summary; the body is Runtime / Model / KV-cache', async () => {
  const f = await rtFixture();
  await f.activate();
  const summary = rtByClass(f.root, 'runtime-header')[0];
  const strip = rtByClass(summary, 'runtime-state-display')[0];
  assert.ok(strip, 'the strip stays in the client heading');
  assert.strictEqual(strip.className, 'runtime-state-display os-strip os-pill');
  assert.deepStrictEqual(strip.childNodes.filter((n) => n.nodeType === 1).map((n) => n.className.split(' ')[0]), ['runtime-lamp', 'state-text']);
  assert.deepStrictEqual([strip.dataset.status, rtByClass(strip, 'state-text')[0].textContent], ['info', 'Stopped']);
  assert.strictEqual(summary.childNodes[0], f.byId('rtl-title-internal_2'), 'title first, then the strip');

  f.store.runtime.internal_2 = { vllm: { state: 'READY', profile: 'vllm-a' } };
  f.store.emit();
  assert.deepStrictEqual([strip.dataset.status, rtByClass(strip, 'state-text')[0].textContent], ['healthy', 'Ready']);

  const titles = rtByClass(f.root, 'os-subsection-title').map((n) => n.textContent);
  assert.deepStrictEqual(titles, ['Runtime', 'Model', 'KV-cache']);
  const [runtimeSec, modelSec, kvSec] = rtByClass(f.root, 'runtime-section');
  assert.ok(rtByClass(runtimeSec, 'runtime-selector').length === 1 && rtByClass(runtimeSec, 'control-axis').length === 1);
  assert.ok(['profile-selector', 'deploy-axis', 'runtime-profile'].every((c) => rtByClass(modelSec, c).length === 1));
  assert.ok(rtByClass(kvSec, 'param-group').length === 1);
  assert.strictEqual(rtByClass(f.root, 'runtime-card-body')[0].childNodes.length, 1, 'one body, its sections inside');
});
