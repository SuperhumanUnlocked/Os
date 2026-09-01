// RuntimeLaunch preference sanitizer contract. Run with Node's built-in test runner.

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const values = new Map();
global.localStorage = {
  getItem: (key) => values.has(key) ? values.get(key) : null,
  setItem: (key, value) => values.set(key, String(value)),
  removeItem: (key) => values.delete(key),
};
global.window = {};

const storePath = path.join(__dirname, '..', 'services', 'runtime-status-store.js');
vm.runInThisContext(fs.readFileSync(storePath, 'utf8'), { filename: storePath });
const RuntimeStatusStore = window.RuntimeStatusStore;

function statusStoreWithOneSlot() {
  const store = makeStore();
  store._slots = [{ slot_id: 'internal_2', display_name: 'Spark' }];
  store._ensureSlotStates();
  return store;
}

const overridesPath = path.join(__dirname, 'runtime-launch-overrides.js');
const overridesContext = {
  console, document: {}, setTimeout, clearTimeout,
};
vm.runInNewContext(
  `${fs.readFileSync(overridesPath, 'utf8')}\nthis.mixin = RuntimeLaunchOverrides;`,
  overridesContext,
  { filename: overridesPath },
);

const rendererPath = path.join(__dirname, 'runtime-launch-renderer.js');
const rendererContext = {
  console,
  RUNTIME_OPTIONS: ['vllm', 'tensorrt', 'ollama'],
};
vm.runInNewContext(
  `${fs.readFileSync(rendererPath, 'utf8')}\nthis.mixin = RuntimeLaunchRenderer;`,
  rendererContext,
  { filename: rendererPath },
);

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

test('API override projection cannot transport retired keys', () => {
  const host = {
    overrideState: { internal_2: { vllm: {
      kv_cache_budget: 0.8,
      max_context: 32768,
      kv_cache_dtype: 'auto',
      worker_context: 8192,
    } } },
  };
  const projected = overridesContext.mixin.getApiOverrides.call(
    host, 'internal_2', 'vllm',
  );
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

test('selector choices start at Registry ceiling and descend by 0.1 to Agent minimum', () => {
  const choices = overridesContext.mixin.buildKvCacheBudgetChoices(
    0.85, [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85],
  );
  assert.deepStrictEqual(Array.from(choices), [0.85, 0.75, 0.65, 0.55]);
  assert.ok(choices.every(value => value <= 0.85));
});

test('rendered KV control is a discrete optional selector with ceiling first', () => {
  const host = {
    profiles: [{
      profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
      kv_cache_budget_ui_max: 0.85,
    }],
    selectedProfiles: { internal_2: { vllm: 'vllm-a' } },
    overrideState: { internal_2: { vllm: {
      kv_cache_budget: null,
      lastResolved: {
        status: 'ok',
        validated: true,
        ui_schema: { constraints: { kv_cache_budget: {
          allowed: [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85],
        } } },
      },
    } } },
    escapeHtml: value => String(value),
  };
  Object.assign(host, rendererContext.mixin, overridesContext.mixin);
  const html = host.renderParam('internal_2', 'vllm', {
    id: 'kv_cache_budget', label: 'KV Cache Budget',
  });
  assert.match(html, /<select/);
  assert.doesNotMatch(html, /type="number"/);
  const values = [...html.matchAll(/<option value="([^"]*)"/g)].map(match => match[1]);
  assert.deepStrictEqual(values, ['0.85', '0.75', '0.65', '0.55', '']);
  assert.match(html, /Device Spec default/);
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
