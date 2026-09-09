// Behavioral output/state assertions against the maintained browser scripts.
// Node built-ins only. These output sinks do not implement a DOM or CSS engine.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const PendingReconcile = require('./reconcile-pending.js');

function output() {
  const classes = new Set();
  return {
    textContent: '', innerHTML: '', disabled: false, style: {}, children: [], selectors: new Map(),
    classList: {
      toggle(name, enabled) { if (enabled) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    querySelector(selector) { return this.selectors.get(selector) || this.children.find(child => selector === '.' + child.className) || null; },
    appendChild(child) { child.parentElement = this; this.children.push(child); },
    remove() {
      if (this.parentElement) {
        const parent = this.parentElement;
        parent.children = parent.children.filter(child => child !== this);
        for (const [key, child] of parent.selectors) if (child === this) parent.selectors.delete(key);
      }
    },
    focus() {},
  };
}

function fixture() {
  const elements = new Map();
  for (const id of ['chat-status-lamp', 'chat-status-text', 'chat-input', 'chat-send', 'chat-messages']) {
    elements.set(id, output());
  }
  const intervals = new Map();
  const document = {
    getElementById(id) {
      return elements.get(id) || elements.get('chat-messages').children.find(child => child.id === id) || null;
    },
    querySelector(selector) { return selector.startsWith('#') ? this.getElementById(selector.slice(1)) : null; },
    createElement() { return output(); },
  };
  const context = vm.createContext({
    window: { PendingReconcile, lastAccessStatus: 'online' }, document, Map, Set,
    console: { log() {}, error() {}, warn() {} },
    localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
    setTimeout, clearTimeout,
    setInterval(callback) { const id = {}; intervals.set(id, callback); return id; },
    clearInterval(id) { intervals.delete(id); },
    M2Client: class {}, HeavyClient: class {}, RouterClient: class {}, AccessClient: class {},
  });
  for (const name of [
    '../services/runtime-status-store.js', 'runtime-control-gating.js',
    'runtime-launch-renderer.js', 'runtime-launch-overrides.js', 'runtime-launch-panel.js',
    'chat-view-renderer.js', 'chat-view-worker.js', 'chat-view.js', 'governance-panel.js',
  ]) {
    const filename = path.join(__dirname, name);
    vm.runInContext(fs.readFileSync(filename, 'utf8'), context, { filename });
  }
  const store = vm.runInContext('new window.RuntimeStatusStore({runtimeClient:{},heavyClient:{},accessClient:{}})', context);
  store._slots = [{ slot_id: 'internal_2', display_name: 'Spark' }];
  store._profiles = [{ profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_id: 'model-a' }];
  store._ensureSlotStates();
  store._statusQuality = 'LIVE';
  const view = vm.runInContext('new ChatView({slotId:"internal_2"})', context);
  view.store = store;
  view.escapeHtml = String;
  view.showSystemMessage = () => {};
  const launch = vm.runInContext('new RuntimeLaunchPanel()', context);
  launch.store = store;
  launch._clientSlots = [{ slot_id: 'internal_2' }];
  launch.escapeHtml = String;
  for (const runtime of ['vllm', 'tensorrt', 'ollama']) {
    for (const control of ['start', 'stop', 'refresh']) elements.set(`btn-${control}-internal_2-${runtime}`, output());
  }
  function status(state, extra = {}) {
    store._applyHeavy({
      state, active_runtime: 'vllm', active_profile_id: 'vllm-a',
      can_start: false, can_stop: true, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY', ...extra,
    });
    view._onStoreStatus();
    launch.updateButtonStates();
  }
  return { context, document, elements, intervals, store, view, launch, status };
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

for (const state of ['STARTING', 'CHECKING', 'WARMING']) {
  test(`BL143 runtime loading lamp remains active during ${state}`, () => {
    const f = fixture();
    f.status(state);
    const lamp = f.elements.get('chat-status-lamp');
    assert.equal(lamp.classList.contains('lamp-loading'), true);
    assert.equal(lamp.classList.contains('lamp-steady'), false);
    assert.equal(f.elements.get('chat-send').disabled, true);
    assert.ok(f.elements.get('chat-status-text').textContent.trim());
    f.status('READY');
    assert.equal(lamp.classList.contains('lamp-loading'), false);
    assert.equal(lamp.classList.contains('lamp-steady'), true);
    assert.equal(f.elements.get('chat-send').disabled, false);
    f.status('STOPPED');
    assert.equal(lamp.classList.contains('lamp-loading'), false);
    assert.equal(lamp.classList.contains('lamp-steady'), false);
  });
}

test('BL143 health counter survives backend-store-chat projection and repaint', () => {
  const f = fixture();
  for (const attempted of [0, 1, 3]) {
    f.status('CHECKING', { health_checks: { attempted, max: 5 } });
    assert.equal(f.view.lastStatus.health_checks.attempted, attempted);
    assert.match(f.elements.get('chat-status-text').textContent, new RegExp(`Health check ${attempted}/5`));
    assert.equal(f.launch.getSmartStateText(f.store.getRuntimeState('internal_2', 'vllm')), `Health Check ${attempted}/5`);
  }
  f.status('CHECKING', { health_checks: null });
  assert.match(f.elements.get('chat-status-text').textContent, /Health check/);
  assert.doesNotMatch(f.elements.get('chat-status-text').textContent, /undefined|null|3\/5/);
});

for (const worker of [false, true]) {
  for (const failure of [false, true]) {
    test(`chat request loading persists until ${failure ? 'rejection' : 'response'} (worker=${worker})`, async () => {
      const f = fixture();
      f.store._profiles[0].worker_capable = worker;
      f.status('READY');
      const request = deferred();
      let pending = null, sends = 0;
      Object.assign(f.view.panel, {
        addMessage() {}, setPending(id) { pending = id; }, clearPending() { pending = null; },
      });
      f.view.truncateHistory = () => [];
      f.view.handleChatResponse = () => {};
      f.view.m2Client = {
        _generateCorrelationId: () => 'request-1',
        execute() { sends++; return request.promise; },
      };
      const input = f.elements.get('chat-input');
      input.value = 'hello';
      const sending = f.view.handleSend();
      assert.equal(f.view.isLoading, true);
      assert.equal(pending, 'request-1');
      const indicator = f.document.getElementById('chat-loading-message');
      assert.ok(indicator, 'pending request has a rendered loading indicator');
      assert.match(indicator.innerHTML, /class="spinner"/);
      assert.match(indicator.innerHTML, worker ? /Worker executing task/ : /Thinking/);
      assert.equal(f.intervals.size, worker ? 1 : 0);
      f.status('READY');
      assert.equal(input.disabled, true, 'a runtime repaint cannot enable a pending send');
      assert.equal(f.elements.get('chat-send').disabled, true);
      input.value = 'second message';
      await f.view.handleSend();
      assert.equal(sends, 1, 'a second click cannot overlap the request');
      if (failure) request.reject(new Error('transport failed')); else request.resolve({});
      await sending;
      assert.equal(f.document.getElementById('chat-loading-message'), null);
      assert.equal(f.intervals.size, 0);
      assert.equal(f.view.isLoading, false);
      assert.equal(f.elements.get('chat-send').disabled, false);
      assert.equal(pending, failure ? 'request-1' : null, 'only transport failure retains recovery identity');
    });
  }
}

for (const state of ['STARTING', 'CHECKING', 'WARMING']) {
  test(`BL143 Stop stays available on initial and live paint during ${state}`, () => {
    const f = fixture();
    f.status(state);
    const html = f.launch.renderButtons('internal_2', 'vllm', state);
    const stop = html.match(/<button\b[^>]*id="btn-stop-internal_2-vllm"[^>]*>/)?.[0];
    assert.ok(stop, 'initial paint includes Stop');
    assert.doesNotMatch(stop, /\bdisabled\b/);
    assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, false);
    assert.equal(f.elements.get('btn-start-internal_2-vllm').disabled, true);
    f.status(state, { can_stop: false });
    assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, true);
    assert.match(f.launch.renderButtons('internal_2', 'vllm', state), /id="btn-stop-internal_2-vllm"[^>]*\bdisabled\b/);
  });
}

test('BL143 in-flight load only latches Start while backend-permitted Stop remains available', async () => {
  const f = fixture();
  f.status('STARTING');
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-a' } };
  f.launch.overrideState = { internal_2: { vllm: { lastResolved: { status: 'ok', validated: true } } } };
  f.launch.getApiOverrides = () => ({});
  f.launch.showFeedback = () => {};
  let polls = 0;
  f.store.pokePoll = () => { polls++; };
  const load = deferred();
  f.launch.heavyClient.load = () => load.promise;
  const starting = f.launch.handleStart('internal_2', 'vllm');
  assert.equal(f.launch._busyControls.has('start'), true);
  f.launch.updateButtonStates();
  assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, false);
  assert.equal(f.elements.get('btn-start-internal_2-vllm').textContent, '…');
  load.resolve({});
  await starting;
  assert.equal(f.launch._busyControls.size, 0);
  assert.equal(polls, 1);
});

test('control permissions fail closed for stale, missing and non-boolean flags; busy is per control', () => {
  const f = fixture();
  const gating = f.context.window.RuntimeControlGating;
  for (const flags of [{}, { canStart: 'true', canStop: 1, canRefresh: null }]) {
    for (const decision of Object.values(gating.decide(flags))) assert.equal(decision.disabled, true);
  }
  f.status('RUNNING');
  f.store._statusQuality = 'UNKNOWN_STATUS_STALE';
  f.launch.updateButtonStates();
  for (const name of ['start', 'stop', 'refresh']) assert.equal(f.elements.get(`btn-${name}-internal_2-vllm`).disabled, true);
  assert.match(f.launch.renderButtons('internal_2', 'vllm', 'RUNNING'), /Status is stale/);
  f.store._statusQuality = 'LIVE';
  f.launch._beginControl('stop', 'btn-stop-internal_2-vllm');
  f.launch.updateButtonStates();
  assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, true);
  assert.equal(f.elements.get('btn-refresh-internal_2-vllm').disabled, false);
  f.launch._endControl('stop');
  f.launch.updateButtonStates();
  assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, false);
});

test('re-acquired runtime remains RUNNING rather than READY and projects the control axis', () => {
  const f = fixture();
  f.status('RUNNING', { readiness: 'UNKNOWN', instance_id: '1234567890123456' });
  assert.equal(f.launch.getSmartStateText(f.store.getRuntimeState('internal_2', 'vllm')), 'Running (re-acquired)');
  assert.equal(f.elements.get('chat-send').disabled, true, 'physical re-acquisition is not chat readiness');
  const html = f.launch.renderControlAxis('internal_2', 'vllm');
  assert.match(html, />CONTROLLED</);
  assert.match(html, /readiness: UNKNOWN/);
  assert.match(html, /title="1234567890123456"/);
  assert.match(html, /instance: 123456789012…/);
});

test('reconciling and unresolved control states preserve backend refusals and explanatory projection', () => {
  const f = fixture();
  for (const control of ['RECONCILING', 'UNRESOLVED']) {
    f.status('STOPPED', { control_state: control, can_stop: control === 'UNRESOLVED', control_diagnostic: 'Agent did not answer' });
    assert.equal(f.elements.get('btn-start-internal_2-vllm').disabled, true);
    assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, control !== 'UNRESOLVED');
    const html = f.launch.renderControlAxis('internal_2', 'vllm');
    assert.ok(html.includes(`>${control}<`));
    assert.equal(html.includes('Agent did not answer'), control === 'UNRESOLVED');
    assert.match(f.launch.renderButtons('internal_2', 'vllm', 'STOPPED'), control === 'UNRESOLVED' ? /could not be resolved/ : /reconciliation has not concluded/);
  }
  f.status('STOPPED', { can_start: true, can_stop: false, control_diagnostic: 'old diagnostic' });
  assert.equal(f.elements.get('btn-start-internal_2-vllm').disabled, false);
  assert.doesNotMatch(f.launch.renderControlAxis('internal_2', 'vllm'), /old diagnostic/);
});

test('governance refresh serializes overlapping triggers and commits the queued result last', async () => {
  const f = fixture();
  const panel = vm.runInContext('new GovernancePanel()', f.context);
  const first = deferred();
  let calls = 0, active = 0, maximum = 0;
  const committed = [];
  panel._refreshPendingOnce = async () => {
    const call = ++calls;
    maximum = Math.max(maximum, ++active);
    if (call === 1) await first.promise;
    committed.push(call);
    active--;
  };
  const refreshing = panel.refreshPending();
  await panel.refreshPending();
  await panel.refreshPending();
  assert.equal(calls, 1);
  assert.equal(panel._pendingQueued, true);
  first.resolve();
  await refreshing;
  assert.deepEqual(committed, [1, 2]);
  assert.equal(maximum, 1);
  assert.equal(panel._pendingInFlight, false);
});

test('governance fetch passes per-source authority to the existing reconcile behavior', async () => {
  const f = fixture();
  const panel = vm.runInContext('new GovernancePanel()', f.context);
  panel.pendingCards.set('session:external_1', { kind: 'session', id: 'external_1', status: 'pending' });
  panel.pendingCards.set('write:old', { kind: 'write', id: 'old', status: 'pending' });
  panel.accessClient.listPending = async () => ({ pending_requests: [{ request_id: 'new', client_id: 'external_1', status: 'pending', path: 'p/new', created_at: '2026-09-09T00:00:00Z' }] });
  panel.accessClient.getSessionRequests = async () => { throw new Error('unavailable'); };
  let renders = 0;
  panel.renderPendingList = () => { renders++; };
  await panel._refreshPendingOnce();
  assert.deepEqual([...panel.pendingCards.keys()].sort(), ['session:external_1', 'write:new']);
  assert.equal(renders, 1);
  panel.accessClient.listPending = async () => { throw new Error('unavailable'); };
  await panel._refreshPendingOnce();
  assert.deepEqual([...panel.pendingCards.keys()].sort(), ['session:external_1', 'write:new']);
  assert.equal(renders, 1, 'both failed sources retain the last rendered snapshot');
});

test('control-axis live repaint creates unresolved diagnostics and removes stale reasons on recovery', () => {
  const f = fixture();
  const axis = output();
  for (const name of ['control-state', 'control-readiness', 'control-instance']) {
    const child = output();
    child.className = name;
    axis.selectors.set('.' + name, child);
    axis.appendChild(child);
  }
  f.elements.set('control-axis-internal_2-vllm', axis);
  f.status('STOPPED', { control_state: 'UNRESOLVED', control_diagnostic: 'Agent unreachable', instance_id: 'abcdefghijklmnop' });
  assert.equal(axis.querySelector('.control-state').textContent, 'UNRESOLVED');
  assert.equal(axis.querySelector('.control-readiness').textContent, 'readiness: NOT_READY');
  assert.equal(axis.querySelector('.control-instance').title, 'abcdefghijklmnop');
  assert.equal(axis.querySelector('.control-instance').hidden, false);
  assert.equal(axis.querySelector('.control-diagnostic').textContent, 'Agent unreachable');
  f.status('STOPPED', { instance_id: null, control_diagnostic: null });
  assert.equal(axis.querySelector('.control-state').textContent, 'CONTROLLED');
  assert.equal(axis.querySelector('.control-instance').hidden, true);
  assert.equal(axis.querySelector('.control-diagnostic'), null);
});

test('rehydrated pending execution keeps one loading indicator until server-terminal status', async () => {
  const f = fixture();
  let status = 'pending', schedules = 0, cleared = 0;
  const now = Date.now();
  f.view._rehydrateActive = true;
  f.view._rehydrateStartMs = now;
  f.view._scheduleRehydrateTick = () => { schedules++; };
  f.view.panel.clearPending = () => { cleared++; };
  f.view.m2Client.getExecuteResult = async () => ({ status, created_at: new Date(now).toISOString() });
  await f.view._rehydrateTick('request-1', now);
  const indicator = f.document.getElementById('chat-loading-message');
  assert.ok(indicator);
  assert.equal(f.intervals.size, 1);
  await f.view._rehydrateTick('request-1', now);
  assert.equal(f.document.getElementById('chat-loading-message'), indicator);
  assert.equal(f.intervals.size, 1);
  assert.equal(schedules, 2);
  assert.equal(cleared, 0);
  status = 'expired';
  await f.view._rehydrateTick('request-1', now);
  assert.equal(f.document.getElementById('chat-loading-message'), null);
  assert.equal(f.intervals.size, 0);
  assert.equal(f.view._rehydrateActive, false);
  assert.equal(cleared, 1);
});
