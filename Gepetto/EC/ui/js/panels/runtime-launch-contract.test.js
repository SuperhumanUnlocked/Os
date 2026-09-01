// AP-6 preference sanitizer contract. Run with Node's built-in test runner.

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

const overridesPath = path.join(__dirname, 'runtime-launch-overrides.js');
const overridesContext = {
  console, document: {}, setTimeout, clearTimeout,
};
vm.runInNewContext(
  `${fs.readFileSync(overridesPath, 'utf8')}\nthis.mixin = RuntimeLaunchOverrides;`,
  overridesContext,
  { filename: overridesPath },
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
