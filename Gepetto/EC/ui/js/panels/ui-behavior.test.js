// Behavioral output/state assertions against the maintained browser scripts.
// Node built-ins only. These output sinks do not implement a DOM or CSS engine.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const PendingReconcile = require('./reconcile-pending.js');

// BL-185 AP-4c-1: the shared modules are native ESM. Node loads them with a
// synchronous require() of ESM; the legacy panels under test still run as
// classic scripts in a VM context, so `fixture()` hands them the ESM exports
// under the names their script tags used to define.
const { RuntimeStatusStore: EsmRuntimeStatusStore } = require('../services/runtime-status-store.js');
const { RuntimeControlGating: EsmRuntimeControlGating } = require('./runtime-control-gating.js');
const { M2Client: EsmM2Client } = require('../services/m2-client.js');

// The store as its classic script used to see its host: the context's
// localStorage, document visibility and timers, each looked up at call time.
function contextBoundStore(context) {
  return class extends EsmRuntimeStatusStore {
    constructor(opts = {}) {
      super({
        storage: {
          getItem: key => context.localStorage.getItem(key),
          setItem: (key, value) => context.localStorage.setItem(key, value),
          removeItem: key => context.localStorage.removeItem(key),
        },
        isVisible: () => context.document.visibilityState === 'visible',
        timers: {
          setInterval: (fn, ms) => context.setInterval(fn, ms),
          clearInterval: id => context.clearInterval(id),
          setTimeout: (fn, ms) => context.setTimeout(fn, ms),
          clearTimeout: id => context.clearTimeout(id),
        },
        ...opts,
      });
    }
  };
}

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
    // The stale-build notice is PREPENDED, and "is it already
    // there" is load-bearing — a sink that always appended would hide a notice
    // being created twice, which is exactly what the re-assert from updateUI
    // risks. `firstChild` is a getter so it tracks removals.
    get firstChild() { return this.children[0] || null; },
    insertBefore(child, ref) {
      child.parentElement = this;
      const at = ref ? this.children.indexOf(ref) : -1;
      if (at === -1) this.children.push(child);
      else this.children.splice(at, 0, child);
      return child;
    },
    remove() {
      if (this.parentElement) {
        const parent = this.parentElement;
        parent.children = parent.children.filter(child => child !== this);
        for (const [key, child] of parent.selectors) if (child === this) parent.selectors.delete(key);
        // Detached, and it has to SAY so: `getElementById` now searches every
        // element createElement handed out, so a node that kept a stale parent
        // link would go on being findable after it was removed.
        this.parentElement = null;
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
  // Everything createElement has handed out. `getElementById` searches it for
  // ATTACHED elements, so an element the code under test created and inserted
  // is findable by id exactly as it would be in a browser — without which
  // `showBuildNotice` could never see its own notice and would make a fresh
  // one on every repaint.
  const created = [];
  const listeners = new Map();
  const document = {
    visibilityState: 'visible',
    getElementById(id) {
      return elements.get(id)
        || elements.get('chat-messages').children.find(child => child.id === id)
        || created.find(el => el.id === id && el.parentElement)
        || null;
    },
    querySelector(selector) { return selector.startsWith('#') ? this.getElementById(selector.slice(1)) : null; },
    createElement() { const el = output(); created.push(el); return el; },
    addEventListener(name, fn) {
      if (!listeners.has(name)) listeners.set(name, new Set());
      listeners.get(name).add(fn);
    },
    removeEventListener(name, fn) {
      if (listeners.has(name)) listeners.get(name).delete(fn);
    },
  };
  const context = vm.createContext({
    window: { PendingReconcile, lastAccessStatus: 'online' }, document, Map, Set,
    console: { log() {}, error() {}, warn() {} },
    localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
    setTimeout, clearTimeout,
    setInterval(callback) { const id = {}; intervals.set(id, callback); return id; },
    clearInterval(id) { intervals.delete(id); },
    // Absent by default: `checkBuildMarker` must degrade to
    // silence where there is no fetch at all, and every suite that does not
    // care about the build marker proves that by not providing one.
    fetch: undefined,
    M2Client: class {}, HeavyClient: class {}, RouterClient: class {}, AccessClient: class {},
    RuntimeClient: class {},
    // The confirmation seam. Overridden per test; the
    // default declines, so a suite that forgets to answer cannot fire a
    // bundle deploy at a device.
    confirm: () => false,
  });
  // The two ESM modules this fixture used to run as scripts (AP-4c-1).
  context.window.RuntimeStatusStore = context.RuntimeStatusStore = contextBoundStore(context);
  context.window.RuntimeControlGating = context.RuntimeControlGating = EsmRuntimeControlGating;
  for (const name of [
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
    // The per-profile deploy axis the live repaint writes into.
    elements.set(`deploy-axis-internal_2-${runtime}`, output());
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
  return { context, document, elements, intervals, listeners, created, store, view, launch, status };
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
    // The three controls the backend publishes a `can_*` flag for. Named
    // rather than iterated over the whole verdict since BL-152 AP-4 WO-4c:
    // `redeploy` is deliberately NOT one of them (there is no `can_redeploy`,
    // and borrowing one would refuse a bundle redeploy exactly when a runtime
    // is attached), so it is asserted on its own rule below.
    for (const name of ['start', 'stop', 'refresh']) {
      assert.equal(gating.decide(flags)[name].disabled, true, name);
    }
  }
  // The bundle control fails closed on the two facts that DO bear on it: a
  // snapshot nobody can vouch for, and any control already holding the
  // Router's single operation slot.
  assert.equal(gating.decide({}).redeploy.disabled, false);
  assert.equal(gating.decide({}, { stale: true }).redeploy.disabled, true);
  assert.equal(
    gating.decide({}, { busy: new Set(['start']) }).redeploy.disabled, true,
  );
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

// --- a pending Move must show BOTH endpoints before approval ----------------
// Rendered markup, not the normalizer: the claim is about what an operator
// sees on the card they are about to approve.

function govPanel(f) {
  const panel = vm.runInContext('new GovernancePanel()', f.context);
  // Same seam the chat/launch fixtures use: escapeHtml goes through
  // document.createElement, which these DOM-free output sinks do not
  // implement. String() keeps the assertions about the markup shape.
  panel.escapeHtml = String;
  return panel;
}

function moveCard(panel, overrides = {}) {
  return panel.renderRequestCard({
    kind: 'write', id: 'req_move01', type: 'write', client_id: 'external_1',
    created_at: '2026-09-15T12:00:00Z', status: 'pending',
    summary: 'notes/draft.md', action: 'move',
    destination_path: 'notes/final.md', destination_was_present: true,
    raw: { path: 'notes/draft.md' }, ...overrides,
  });
}

test('BL084 a pending move card shows source, destination and replace intent', () => {
  const f = fixture();
  const panel = govPanel(f);
  const html = moveCard(panel);
  assert.match(html, /notes\/draft\.md/, 'source endpoint');
  assert.match(html, /notes\/final\.md/, 'destination endpoint');
  assert.match(html, /request-move/, 'the endpoint pair is its own block');
  assert.match(html, /replaces existing file/, 'the irreversible part is stated');
  assert.match(html, /MOVE<\/span>/, 'the action label reads MOVE');
});

test('BL084 a move onto a free path says so instead of warning about replacement', () => {
  const f = fixture();
  const panel = govPanel(f);
  const html = moveCard(panel, { destination_was_present: false });
  assert.match(html, /new path/);
  assert.equal(/replaces existing file/.test(html), false);
});

test('BL084 a move card offers no content Preview button', () => {
  // A Move's preview IS the endpoint pair: there is no staged payload to show,
  // and the file's content is not what is being approved.
  const f = fixture();
  const panel = govPanel(f);
  assert.equal(/preview-btn/.test(moveCard(panel)), false);
});

test('BL084 a write card renders exactly as before the move fields existed', () => {
  const f = fixture();
  const panel = govPanel(f);
  const item = {
    kind: 'write', id: 'req_write1', type: 'write', client_id: 'external_1',
    created_at: '2026-09-15T12:00:00Z', status: 'pending',
    summary: 'notes/draft.md', action: 'write', preview: '# Draft',
    raw: { path: 'notes/draft.md' },
  };
  const before = panel.renderRequestCard(item);
  // The same item with the Move keys present-but-empty, which is what the
  // endpoint now sends for every non-Move row.
  const after = panel.renderRequestCard({
    ...item, destination_path: null, destination_was_present: null,
    preview_truncated: false,
  });
  assert.equal(after, before);
  assert.equal(/request-move/.test(before), false);
  assert.match(before, /preview-btn/, 'a write keeps its Preview button');
});

test('BL084 both move endpoints go through escapeHtml like every other field', () => {
  // Asserted at the seam rather than by inspecting output: these sinks have
  // no DOM, so the real escaper cannot run here. What must hold is that the
  // two new interpolations are not the ones someone forgot to route through
  // it -- a destination path is operator-supplied text like any other.
  const f = fixture();
  const panel = govPanel(f);
  const escaped = [];
  panel.escapeHtml = (value) => { escaped.push(String(value)); return String(value); };
  moveCard(panel, { destination_path: 'notes/final.md' });
  assert.ok(escaped.includes('notes/draft.md'), 'source escaped');
  assert.ok(escaped.includes('notes/final.md'), 'destination escaped');
});

// --- Preview shows the STAGED CHANGE, never the file ------------------------

function writeItem(overrides = {}) {
  return {
    kind: 'write', id: 'req_w1', type: 'write', client_id: 'external_1',
    created_at: '2026-09-15T12:00:00Z', status: 'pending',
    summary: 'notes/draft.md', action: 'edit',
    preview: '--- a/notes.md +++ b/notes.md', preview_truncated: false,
    raw: { path: 'notes/draft.md' }, ...overrides,
  };
}

test('BL084 preview renders the stored projection and never re-reads the file', () => {
  const f = fixture();
  const panel = govPanel(f);
  const item = writeItem();
  panel.pendingCards.set('write:req_w1', item);
  let reads = 0;
  panel.accessClient.readPreview = async () => { reads++; return { content: 'LIVE FILE' }; };
  let shown = null;
  panel.showPreviewModal = (content, id, path, truncated) => {
    shown = { content, id, path, truncated };
  };

  panel.handlePreview('write:req_w1');

  assert.equal(reads, 0, 'the filesystem is not consulted');
  assert.equal(shown.content, item.preview);
  assert.equal(shown.truncated, false);
});

test('BL084 a cut preview is reported as cut', () => {
  const f = fixture();
  const panel = govPanel(f);
  panel.pendingCards.set('write:req_w1', writeItem({ preview_truncated: true }));
  let shown = null;
  panel.showPreviewModal = (content, id, path, truncated) => { shown = { truncated }; };
  panel.handlePreview('write:req_w1');
  assert.equal(shown.truncated, true);
});

// showPreviewModal wires three buttons out of the markup it just set, which
// these DOM-free sinks cannot resolve. A capturing createElement gives the
// modal a node whose innerHTML can be read back and whose querySelector
// answers with listener stubs -- enough to assert the MARKUP without the test
// growing a DOM.
function captureModal(f, panel, ...args) {
  const node = {
    innerHTML: '', className: '', id: '',
    querySelector: () => ({ addEventListener() {} }),
    addEventListener() {},
    appendChild() {},
    remove() {},
  };
  const realCreate = f.document.createElement;
  const realBody = f.document.body;
  f.document.createElement = () => node;
  f.document.body = { appendChild() {} };
  try {
    panel.showPreviewModal(...args);
  } finally {
    f.document.createElement = realCreate;
    f.document.body = realBody;
  }
  return node.innerHTML;
}

test('BL084 the truncation notice reaches the modal markup', () => {
  const f = fixture();
  const panel = govPanel(f);
  const cut = captureModal(f, panel, 'diff...', 'req_w1', 'notes/draft.md', true);
  assert.match(cut, /preview-truncated/);
  assert.match(cut, /not the whole change/);
});

test('BL084 an untruncated preview carries no notice', () => {
  const f = fixture();
  const panel = govPanel(f);
  const whole = captureModal(f, panel, 'diff...', 'req_w1', 'notes/draft.md', false);
  assert.equal(/preview-truncated/.test(whole), false);
  assert.match(whole, /diff\.\.\./, 'the staged projection is what is shown');
});

test('BL084 the preview button carries the card key, not a path to re-read', () => {
  const f = fixture();
  const panel = govPanel(f);
  const html = panel.renderRequestCard(writeItem());
  assert.match(html, /data-key="write:req_w1"/);
  assert.equal(/preview-btn[^>]*data-path=/.test(html), false);
});

test('BL084 a row with no staged projection offers no Preview', () => {
  // A delete stages no payload, so there is nothing to show. Offering the
  // button would take the operator to an empty modal.
  const f = fixture();
  const panel = govPanel(f);
  const html = panel.renderRequestCard(writeItem({ action: 'delete', preview: null }));
  assert.equal(/preview-btn/.test(html), false);
});

test('BL084 handlePreview on an unknown card does nothing', () => {
  const f = fixture();
  const panel = govPanel(f);
  let shown = 0;
  panel.showPreviewModal = () => { shown++; };
  panel.handlePreview('write:gone');
  assert.equal(shown, 0);
});


// ---------------------------------------------------------------------------
// Deploy truth: shown, gating Start, tolerant of an old Router
// ---------------------------------------------------------------------------

function deployFixture(profile = {}) {
  const f = fixture();
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-a' } };
  f.launch.profiles = [Object.assign(
    { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_id: 'model-a' },
    profile,
  )];
  f.paint = (extra = {}) => {
    f.store._applyHeavy({
      state: 'STOPPED', active_runtime: null, active_profile_id: null,
      can_start: true, can_stop: false, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY', ...extra,
    });
    f.launch.updateDeployAxis();
    f.launch.updateButtonStates();
  };
  f.axis = () => f.elements.get('deploy-axis-internal_2-vllm').innerHTML;
  f.start = () => f.elements.get('btn-start-internal_2-vllm');
  return f;
}

test('BL152 an older Router with no deploy_state key changes nothing at all', () => {
  // MUST 1, and the reason it matters today: the live workbench is served from
  // this worktree while the RUNNING Router still predates AP-4a. Until the
  // maintenance window every DTO arrives without the key, and the panel has to
  // behave exactly as it did yesterday.
  const f = deployFixture();          // no deploy_state key at all
  f.paint();
  assert.equal(f.axis(), '', 'an old DTO rendered a deploy badge');
  assert.equal(f.start().disabled, false, 'can_start alone must decide');

  // And the refusal is genuinely absent rather than accidentally false: the
  // same fixture with can_start false is still refused, by can_start.
  f.paint({ can_start: false });
  assert.equal(f.start().disabled, true);
});

test('BL152 an explicit null deploy_state is no deploy axis and no refusal', () => {
  // The backend saying "this row carries no deploy axis" (an always-on
  // runtime). Different from the key being absent, and equally not a refusal.
  const f = deployFixture({ deploy_state: null, deploy_reason: null });
  f.paint();
  assert.equal(f.axis(), '');
  assert.equal(f.start().disabled, false);
});

test('BL152 a DEPLOYED profile shows its state and Start stays offered', () => {
  const f = deployFixture({
    deploy_state: 'DEPLOYED',
    deploy_reason: { code: 'REVISION_MATCHES', field: null, source_code: null },
  });
  f.paint();
  assert.match(f.axis(), /DEPLOYED/);
  assert.match(f.axis(), /REVISION_MATCHES/);
  // Nothing to do, so no action line is rendered.
  assert.doesNotMatch(f.axis(), /deploy-action/);
  assert.equal(f.start().disabled, false);
});

// One row per refusing deploy state: Start is refused on the state, and the
// per-code action is the map's (runtime-launch-contract.test.js).
for (const [state, code, action] of [
  ['UNVERIFIED', 'AGENT_UNREACHABLE', /device/i],
  ['NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE', /redeploy/i],
  ['STALE', 'REVISION_MISMATCH', /redeploy/i],
]) {
  test(`BL152 ${state}/${code} refuses Start and names its own next action`, () => {
    const f = deployFixture({ deploy_state: state, deploy_reason: { code } });
    f.paint();
    assert.match(f.axis(), new RegExp(state));
    assert.match(f.axis(), new RegExp(code));
    assert.match(f.axis(), action);
    // Can_start is TRUE here. Only the deploy axis refuses.
    assert.equal(f.start().disabled, true, 'Start offered on an unverified profile');
  });
}

test('BL152 a NOT_GENERATABLE refusal names the Registry column to fill in', () => {
  const f = deployFixture({
    deploy_state: 'NOT_GENERATABLE',
    deploy_reason: {
      code: 'REGISTRY_ROW_NOT_GENERATABLE',
      source_code: 'REQUIRED_FIELD_NULL',
      field: 'dtype',
    },
  });
  f.paint();
  assert.match(f.axis(), /NOT_GENERATABLE/);
  assert.match(f.axis(), /dtype/, 'the offending column is not shown');
  assert.match(f.axis(), /complete the registry row/i);
  assert.equal(f.start().disabled, true);
});

test('BL152 an unrecognised reason code renders the code, never nothing', () => {
  // The fail-loud half of a closed set. A UI that silently dropped a code it
  // had not been taught would hide exactly the state nobody has seen before.
  const f = deployFixture({
    deploy_state: 'UNVERIFIED',
    deploy_reason: { code: 'SOMETHING_NEW' },
  });
  f.paint();
  assert.match(f.axis(), /SOMETHING_NEW/);
  assert.match(f.axis(), /UNVERIFIED/);
  assert.equal(f.start().disabled, true);
});

test('BL152 the deploy refusal never enables a control the backend refused', () => {
  // The composition rule of the gating helper: refusals only. A DEPLOYED
  // profile cannot talk can_start into being true.
  const f = deployFixture({
    deploy_state: 'DEPLOYED', deploy_reason: { code: 'REVISION_MATCHES' },
  });
  f.paint({ can_start: false });
  assert.equal(f.start().disabled, true);
});

test('BL152 Stop and Refresh stay available while Start is deploy-refused', () => {
  // An unverified profile is exactly the one an operator most needs to be able
  // to stop and re-observe.
  const f = deployFixture({
    deploy_state: 'NOT_DEPLOYED', deploy_reason: { code: 'PROFILE_ABSENT_ON_DEVICE' },
  });
  f.paint({ can_stop: true, can_refresh: true });
  assert.equal(f.start().disabled, true);
  assert.equal(f.elements.get('btn-stop-internal_2-vllm').disabled, false);
  assert.equal(f.elements.get('btn-refresh-internal_2-vllm').disabled, false);
});

test('BL152 Refresh reloads the profile lane and starts no timer', async () => {
  // MUST 5 and F152-08 together: Refresh must be fresh, and nothing may put
  // `/api/profiles` on a clock — the listing costs a bounded device read.
  const f = deployFixture({
    deploy_state: 'STALE', deploy_reason: { code: 'REVISION_MISMATCH' },
  });
  const before = f.intervals.size;
  let reloads = 0;
  f.store.reloadProfiles = async () => { reloads++; return true; };
  f.launch.heavyClient = {
    refresh: async () => ({ control_state: 'CONTROLLED', readiness: 'READY', diagnostics: [] }),
  };
  f.launch.showFeedback = () => {};
  f.launch.renewResolvePreviews = () => {};

  await f.launch.handleRefresh('internal_2', 'vllm');

  assert.equal(reloads, 1, 'Refresh did not reload the profile lane');
  assert.equal(f.intervals.size, before, 'Refresh installed a timer');
});

test('BL152 a structured 409 refusal reaches the operator as codes plus prose', () => {
  // The Router answers a deploy refusal with a DICT detail; the client
  // keeps it on `.refusal` and the panel says the closed values, which are what
  // the operator matches against the badge on the profile.
  const f = deployFixture();
  const error = Object.assign(new Error('Refusing to start vllm-a'), {
    status: 409,
    detail: 'Refusing to start vllm-a: the device does not have it',
    refusal: {
      error: 'deploy_state_refused',
      deploy_state: 'NOT_DEPLOYED',
      deploy_reason: 'PROFILE_ABSENT_ON_DEVICE',
      source_code: '',
      field: '',
    },
  });
  const text = f.launch._commandFailureText('Start', error);
  assert.match(text, /NOT_DEPLOYED\/PROFILE_ABSENT_ON_DEVICE/);
  assert.match(text, /the device does not have it/);

  // A NOT_GENERATABLE refusal additionally names the column.
  const named = Object.assign(new Error('x'), {
    status: 409,
    detail: 'Refusing to start vllm-a: its Registry row cannot produce a device Spec',
    refusal: {
      deploy_state: 'NOT_GENERATABLE',
      deploy_reason: 'REGISTRY_ROW_NOT_GENERATABLE',
      source_code: 'REQUIRED_FIELD_NULL',
      field: 'dtype',
    },
  });
  assert.match(f.launch._commandFailureText('Start', named), /REQUIRED_FIELD_NULL: dtype/);
});

test('BL152 a plain-string 409 detail reads exactly as it did before', () => {
  // The three older refusals on this endpoint keep their prose details, and
  // the operator-facing sentence for them must not have moved.
  const f = deployFixture();
  const error = Object.assign(new Error('x'), {
    status: 409, detail: 'Another operation in progress', refusal: null,
  });
  assert.equal(
    f.launch._commandFailureText('Start', error),
    'Start refused: Another operation in progress',
  );
});

// ---------------------------------------------------------------------------
// The client-bundle redeploy control
// ---------------------------------------------------------------------------

function redeployFixture() {
  const f = fixture();
  f.elements.set('btn-redeploy-internal_2', output());
  f.elements.set('rtl-accordion-internal_2', output());
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-a' } };
  f.launch.profiles = [{
    profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_id: 'model-a',
  }];
  f.answers = true;                      // the confirmation's answer
  f.context.confirm = (message) => { f.confirmed = message; return f.answers; };
  f.calls = [];
  f.launch.runtimeClient = {
    deployClientBundle: async (clientId) => {
      f.calls.push(clientId);
      if (f.reject) throw f.reject;
      return f.response;
    },
  };
  f.reloads = 0;
  f.store.reloadProfiles = async () => { f.reloads++; return true; };
  f.said = null;
  f.launch.showFeedback = (slot, rt, level, text, title) => {
    f.said = { slot, level, text, title: title || '' };
  };
  f.launch.updateUI = () => {};
  f.button = () => f.elements.get('btn-redeploy-internal_2');
  f.paint = (extra = {}) => {
    f.store._applyHeavy({
      state: 'STOPPED', active_runtime: null, active_profile_id: null,
      can_start: true, can_stop: false, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY', ...extra,
    });
    f.launch.updateButtonStates();
  };
  return f;
}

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

test('BL152 the redeploy control is one per client and names the bundle', () => {
  const f = redeployFixture();
  const html = f.launch.renderButtons('internal_2', 'vllm', 'OFF');
  // Client-scoped id: there is no per-profile deploy and the id must not
  // promise one.
  assert.match(html, /id="btn-redeploy-internal_2"/);
  assert.doesNotMatch(html, /id="btn-redeploy-internal_2-vllm"/);
  assert.match(html, /Redeploy client bundle/);
  // It lives in the existing per-client button row, not beside a profile.
  assert.match(html, /class="runtime-buttons"/);
});

test('BL152 redeploy is refused while stale or while any control is in flight', () => {
  const f = redeployFixture();
  f.paint();
  assert.equal(f.button().disabled, false);

  f.store._statusQuality = 'UNKNOWN_STATUS_STALE';
  f.launch.updateButtonStates();
  assert.equal(f.button().disabled, true, 'offered on a snapshot nobody can vouch for');

  f.store._statusQuality = 'LIVE';
  // Any control, not just a redeploy: all four share one operation slot.
  f.launch._beginControl('start', 'btn-start-internal_2-vllm');
  f.launch.updateButtonStates();
  assert.equal(f.button().disabled, true, 'offered while a start holds the slot');
  f.launch._endControl('start');
  f.launch.updateButtonStates();
  assert.equal(f.button().disabled, false);
});

test('BL152 a declined confirmation sends no request at all', async () => {
  const f = redeployFixture();
  f.answers = false;
  await f.launch.handleRedeploy('internal_2');
  assert.deepEqual(f.calls, [], 'a declined confirmation still shipped a bundle');
  assert.equal(f.reloads, 0);
  assert.equal(f.said, null);
  // And the operator was told what they were agreeing to.
  assert.match(f.confirmed, /internal_2/);
  assert.match(f.confirmed, /WHOLE profile bundle/i);
});

test('BL152 a second press while the first runs cannot reach the route', async () => {
  const f = redeployFixture();
  let release;
  f.launch.runtimeClient.deployClientBundle = (clientId) => {
    f.calls.push(clientId);
    return new Promise(resolve => { release = () => resolve(converged('SYNCED', 'ACTIVATED')); });
  };
  const first = f.launch.handleRedeploy('internal_2');
  await Promise.resolve();
  assert.equal(f.calls.length, 1);
  // The button is latched by the in-flight refusal the moment the request goes.
  assert.equal(f.button().disabled, true);
  assert.equal(f.button().textContent, '…');
  release();
  await first;
  assert.equal(f.calls.length, 1, 'the route was entered more than once');
});

// One row per outcome class; every leg status's own sentence and converged
// flag are pinned in runtime-launch-contract.test.js.
for (const [status, legStatus, level, expected] of [
  ['SYNCED', 'ACTIVATED', 'info', /Bundle activated/],
  ['DEGRADED', 'UNBOUND', 'warning', /no deployment binding/],
  ['ACTIVATION_UNVERIFIED', 'ACTIVATION_UNVERIFIED', 'warning', /could not be confirmed/],
  ['FAILED', 'ROLLBACK_FAILED', 'warning', /rollback failed/],
]) {
  test(`BL152 outcome ${status}/${legStatus} renders from the closed values`, async () => {
    const f = redeployFixture();
    f.response = converged(status, legStatus);
    await f.launch.handleRedeploy('internal_2');

    assert.equal(f.said.level, level);
    assert.match(f.said.text, expected);
    // Both closed values are still quoted verbatim, so an operator can carry
    // them — moved to the title by AP-7 MUST 2, because a sentence that opens
    // `[ACTIVATED / SYNCED]` serves the operator quoting it at the expense of
    // the operator reading it, and both of them are the same person.
    assert.equal(f.said.title, `${legStatus} / ${status}`);
    assert.doesNotMatch(f.said.text, new RegExp(`\\[${legStatus}`));
    // Exactly one listing reload per completed outcome.
    assert.equal(f.reloads, 1);
  });
}

test('BL152 an unrecognised leg status renders its raw value, never nothing', async () => {
  const f = redeployFixture();
  f.response = converged('DEGRADED', 'SOMETHING_NEW');
  await f.launch.handleRedeploy('internal_2');
  assert.match(f.said.text, /SOMETHING_NEW/);
  assert.match(f.said.text, /Unrecognised outcome/);
  assert.equal(f.reloads, 1);
});

test('BL152 a refusing leg surfaces its refusals and detail without parsing prose', async () => {
  const f = redeployFixture();
  f.response = converged('DEGRADED', 'REFUSED', {
    refusals: ['vllm-a: REQUIRED_FIELD_NULL dtype'],
    detail: 'the release did not generate',
  });
  await f.launch.handleRedeploy('internal_2');
  // The leg status moved to the title; the REFUSALS did not, and
  // must not — `vllm-a: REQUIRED_FIELD_NULL dtype` names the row and the column
  // an operator has to go and fix, which is the sentence, not a machine value
  // beside it.
  assert.equal(f.said.title, 'REFUSED / DEGRADED');
  assert.match(f.said.text, /REQUIRED_FIELD_NULL dtype/);
  assert.match(f.said.text, /the release did not generate/);
});

test('BL152 a 409 says the slot is busy and still refreshes the list', async () => {
  const f = redeployFixture();
  f.reject = Object.assign(new Error('busy'), {
    status: 409, detail: 'another operation is in progress', refusal: null,
  });
  await f.launch.handleRedeploy('internal_2');
  assert.equal(f.said.level, 'error');
  assert.match(f.said.text, /another operation is in progress/i);
  assert.equal(f.reloads, 1);
});

test('BL152 a 503 binding error names the file to fix', async () => {
  const f = redeployFixture();
  f.reject = Object.assign(new Error('binding'), {
    status: 503,
    detail: "two targets claim client_id 'internal_2'",
    refusal: { error: 'binding_error', client_id: 'internal_2', message: "two targets claim client_id 'internal_2'" },
  });
  await f.launch.handleRedeploy('internal_2');
  assert.match(f.said.text, /binding/i);
  assert.match(f.said.text, /deployment_targets\.yaml/);
  assert.equal(f.reloads, 1);
});

test('BL152 an older Router without the route says so, and nothing else breaks', async () => {
  // Every Router before AP-3B-2c 404s here — which is the one serving
  // this UI until the maintenance window, so it reads as information.
  const f = redeployFixture();
  f.reject = Object.assign(new Error('absent'), {
    status: 404, unsupported: true, detail: null, refusal: null,
  });
  await f.launch.handleRedeploy('internal_2');
  assert.equal(f.said.level, 'info');
  assert.match(f.said.text, /does not offer redeploy yet/i);
  assert.equal(f.reloads, 1);
  // The control is usable again afterwards; a 404 is not a latch.
  f.paint();
  assert.equal(f.button().disabled, false);
});

test('BL152 the listing reloads exactly once per outcome, and no timer is armed', async () => {
  const f = redeployFixture();
  const before = f.intervals.size;
  f.response = converged('SYNCED', 'ACTIVATED');
  await f.launch.handleRedeploy('internal_2');
  await f.launch.handleRedeploy('internal_2');
  assert.equal(f.calls.length, 2);
  assert.equal(f.reloads, 2, 'one reload per completed outcome, no more and no fewer');
  assert.equal(f.intervals.size, before, 'redeploy armed a timer');
});

// ---------------------------------------------------------------------------
// The redeploy control signals when it is needed
// ---------------------------------------------------------------------------

function signalFixture(...profiles) {
  const f = fixture();
  f.elements.set('btn-redeploy-internal_2', output());
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-a' } };
  f.launch.profiles = profiles.map((p, index) => Object.assign({
    profile_id: `vllm-${index}`, client_id: 'internal_2',
    runtime: 'vllm', model_id: 'model-a',
  }, p));
  f.paint = (extra = {}) => {
    f.store._applyHeavy({
      state: 'STOPPED', active_runtime: null, active_profile_id: null,
      can_start: true, can_stop: false, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY', ...extra,
    });
    f.launch.updateButtonStates();
  };
  f.button = () => f.elements.get('btn-redeploy-internal_2');
  f.signal = () => f.launch.classifyBundleSignal('internal_2');
  return f;
}

function withReason(state, code, extra = {}) {
  return { deploy_state: state, deploy_reason: Object.assign({ code }, extra) };
}

test('BL152 every reason code carries a bundle classification', () => {
  // The classification is a property of the code and lives in the ONE
  // map; a code without one would silently fall through to neutral, which is
  // the failure mode this guard exists for.
  const map = f_map();
  const allowed = new Set(['needed', 'blocked', 'unhelped', 'settled']);
  for (const [code, entry] of Object.entries(map)) {
    assert.ok(entry.bundle, `${code} has no bundle classification`);
    assert.ok(allowed.has(entry.bundle), `${code}: ${entry.bundle}`);
  }
  // And the classification matches what the next action already says, so the
  // two halves of the map cannot disagree about the same code.
  for (const [code, entry] of Object.entries(map)) {
    if (entry.bundle === 'needed') assert.match(entry.text, /redeploy/i, code);
    if (entry.bundle === 'blocked') assert.match(entry.text, /registry row/i, code);
  }
});

function f_map() {
  return fixture().launch.DEPLOY_REASON_ACTIONS;
}

test('BL152 exactly the three redeploy reasons are classified as needed', () => {
  const map = f_map();
  const needed = Object.keys(map).filter(code => map[code].bundle === 'needed');
  assert.deepEqual(needed.sort(), [
    'PROFILE_ABSENT_ON_DEVICE', 'REVISION_MISMATCH', 'REVISION_NOT_REPORTED',
  ]);
  const blocked = Object.keys(map).filter(code => map[code].bundle === 'blocked');
  assert.deepEqual(blocked.sort(), [
    'PROFILE_NOT_PROJECTABLE', 'REGISTRY_ROW_NOT_GENERATABLE',
  ]);
});

// One row: the needed set itself is pinned by 'exactly the three redeploy
// reasons are classified as needed' above.
for (const code of [
  'PROFILE_ABSENT_ON_DEVICE',
]) {
  test(`BL152 ${code} marks the bundle control as needed`, () => {
    const f = signalFixture(withReason('NOT_DEPLOYED', code));
    f.paint();
    assert.equal(f.signal().state, 'needed');
    assert.match(f.button().className, /btn-redeploy-needed/);
    assert.match(f.button().title, /1 profile needs a redeploy/);
    // Still usable: a redeploy is idempotent and the operator may always ask.
    assert.equal(f.button().disabled, false);
  });
}

test('BL152 the hint names how many profiles need it, and which', () => {
  // The count is the thing an operator reads at a glance; the names
  // are what they check against the badges once the accordion is open.
  const f = signalFixture(
    withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
    withReason('STALE', 'REVISION_MISMATCH'),
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  );
  f.paint();
  const signal = f.signal();
  assert.equal(signal.state, 'needed');
  assert.equal(signal.count, 2);
  assert.match(f.button().title, /2 profiles need a redeploy/);
  assert.match(f.button().title, /vllm-0, vllm-1/);
  // The purpose is still said first; the signal is added, not substituted.
  assert.match(f.button().title, /Ship this client's whole profile bundle/);
});

for (const code of [
  'AGENT_UNREACHABLE', 'AGENT_TOO_OLD', 'CLIENT_UNBOUND',
  'AGENT_INVENTORY_INCOMPLETE',
]) {
  test(`BL152 ${code} never signals, because a redeploy cannot fix it`, () => {
    // WO-4d MUST 3 unchanged: these are real problems whose remedy is
    // elsewhere, and an attention badge here would send the operator to press
    // a button that changes nothing about any of them.
    //
    // AP-7 MUST 1 moves the STATE, and the move is the point. Until now these
    // answered `neutral`, which was harmless while `neutral` only chose a CSS
    // class — and became a false statement the moment `neutral` DISABLES the
    // control with "the device already holds every profile". The device did
    // not answer. `unhelped` means a redeploy cannot FIX the problem, never
    // that there is nothing to fix, so the honest answer is `unknown`: still
    // offered, still unsignalled, and the tooltip says the device could not be
    // checked rather than claiming it is current.
    const f = signalFixture(withReason('UNVERIFIED', code));
    f.paint();
    assert.equal(f.signal().state, 'unknown');
    assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
    assert.match(f.button().title, /could not be checked against the device/);
    assert.match(f.button().title, new RegExp(code));
    assert.doesNotMatch(f.button().title, /already holds/);
    assert.equal(f.button().disabled, false);
  });
}

test('BL152 a NOT_GENERATABLE row blocks, names the row and its field', () => {
  // The reconciler ships all-or-nothing, so this redeploy WOULD be
  // refused. Saying "needs a redeploy" here would be advice that cannot work.
  const f = signalFixture(withReason('NOT_GENERATABLE', 'REGISTRY_ROW_NOT_GENERATABLE', {
    source_code: 'REQUIRED_FIELD_NULL', field: 'dtype',
  }));
  f.paint();
  const signal = f.signal();
  assert.equal(signal.state, 'blocked');
  // Field-by-field: `blockers` is built inside the vm realm, so its objects
  // carry that realm's Object.prototype and deepStrictEqual refuses them.
  assert.equal(signal.blockers.length, 1);
  assert.equal(signal.blockers[0].profile_id, 'vllm-0');
  assert.equal(signal.blockers[0].field, 'dtype');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
  assert.match(f.button().title, /REFUSED/);
  assert.match(f.button().title, /vllm-0 \(dtype\)/);
  assert.match(f.button().title, /all or nothing/);
  // What the device already runs is untouched — the operator must not read
  // this as "everything is down".
  assert.match(f.button().title, /already runs is unaffected/);
});

test('BL152 an unprojectable row blocks too, even with no field to name', () => {
  const f = signalFixture(withReason('NOT_GENERATABLE', 'PROFILE_NOT_PROJECTABLE'));
  f.paint();
  assert.equal(f.signal().state, 'blocked');
  assert.match(f.button().title, /vllm-0/);
  assert.doesNotMatch(f.button().title, /\(\)/, 'an empty field rendered as ()');
});

test('BL152 BLOCKED takes precedence over NEEDED', () => {
  // The precedence that matters: two profiles want a redeploy, a third cannot
  // be built, so the redeploy is guaranteed to refuse. No attention style.
  const f = signalFixture(
    withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
    withReason('STALE', 'REVISION_MISMATCH'),
    withReason('NOT_GENERATABLE', 'REGISTRY_ROW_NOT_GENERATABLE', { field: 'port' }),
  );
  f.paint();
  assert.equal(f.signal().state, 'blocked');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
  assert.match(f.button().title, /REFUSED/);
  assert.doesNotMatch(f.button().title, /profiles need a redeploy/);
});

test('BL152 only this client counts; another client never moves the signal', () => {
  const f = signalFixture(withReason('DEPLOYED', 'REVISION_MATCHES'));
  f.launch.profiles.push({
    profile_id: 'other-a', client_id: 'internal_3', runtime: 'vllm',
    ...withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'),
  });
  f.paint();
  assert.equal(f.signal().state, 'neutral');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
});

test('BL152 all deployed is neutral, and the control says so instead of offering', () => {
  // AP-7 MUST 1 reverses WO-4d's "the control stays usable" for exactly this
  // case, and only this one. Redeploy is still idempotent — pressing it would
  // not hurt — but every row is positively settled, so the press would ship
  // nothing and the answer is already known. A control whose answer is known
  // is not offered, and the tooltip says which answer.
  const f = signalFixture(
    withReason('DEPLOYED', 'REVISION_MATCHES'),
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  );
  f.paint();
  const signal = f.signal();
  assert.equal(signal.state, 'neutral');
  assert.equal(signal.count, 2, 'the hint counts the rows it actually checked');
  assert.equal(f.button().disabled, true);
  assert.match(f.button().title, /already holds every profile of this client/);
  assert.match(f.button().title, /2 rows/);
  // The purpose is still said first; the refusal is added, not substituted.
  assert.match(f.button().title, /Ship this client's whole profile bundle/);
  // And it is still not an ATTENTION state — nothing is wrong.
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
});

test('BL152 a blocked bundle refuses the control and names the row', () => {
  // MUST 1's other refusal. The reconciler ships all-or-nothing, so this press
  // is guaranteed to be refused before it reaches a device — the one case
  // where offering the button is not merely uninformative but misleading.
  const f = signalFixture(withReason('NOT_GENERATABLE', 'REGISTRY_ROW_NOT_GENERATABLE', {
    source_code: 'REQUIRED_FIELD_NULL', field: 'dtype',
  }));
  f.paint();
  assert.equal(f.signal().state, 'blocked');
  assert.equal(f.button().disabled, true);
  assert.match(f.button().title, /REFUSED/);
  assert.match(f.button().title, /vllm-0 \(dtype\)/);
});

test('BL152 a needed bundle is the ONE state that keeps the control offered', () => {
  const f = signalFixture(withReason('STALE', 'REVISION_MISMATCH'));
  f.paint();
  assert.equal(f.signal().state, 'needed');
  assert.equal(f.button().disabled, false);

  // ...and the transport refusals still outrank it, exactly as before: a
  // needed bundle on a snapshot nobody can vouch for is still not offerable.
  f.store._statusQuality = 'UNKNOWN_STATUS_STALE';
  f.launch.updateButtonStates();
  assert.equal(f.button().disabled, true);
  f.store._statusQuality = 'LIVE';
  f.launch._beginControl('start', 'btn-start-internal_2-vllm');
  f.launch.updateButtonStates();
  assert.equal(f.button().disabled, true);
});

test('BL152 one unreadable row stops a half-checked client reading as settled', () => {
  // The precedence that makes `neutral` safe: `neutral` is a POSITIVE finding
  // about EVERY row, so a single row the device could not account for demotes
  // the whole client to `unknown`. Without this, one deployed row beside one
  // unreachable row would have disabled the control with "already holds every
  // profile" — a claim about a device that never answered.
  const f = signalFixture(
    withReason('DEPLOYED', 'REVISION_MATCHES'),
    withReason('UNVERIFIED', 'AGENT_UNREACHABLE'),
  );
  f.paint();
  assert.equal(f.signal().state, 'unknown');
  assert.equal(f.button().disabled, false);
  assert.match(f.button().title, /vllm-1 \(AGENT_UNREACHABLE\)/);
  assert.doesNotMatch(f.button().title, /already holds/);
});

test('BL152 an older Router leaves the control OFFERED, and says why', () => {
  // WO-4d MUST 6, re-pointed by AP-7 MUST 1 — and this is the case that
  // decided the shape of the whole refusal. No `deploy_state` key anywhere is
  // every Router until the maintenance window, including the one serving this
  // workbench right now. Folding that into `neutral` would have disabled the
  // operator's only bundle remedy on the very Router that cannot tell them
  // whether they need it, with a tooltip asserting the device is current.
  //
  // The rule the gating helper states: an absent signal is not permission to
  // refuse. `can_*` fail closed because they are PERMISSIONS; this asks "do we
  // already know the answer", and not knowing is a reason to offer, not to
  // withhold.
  const f = signalFixture({}, {});
  f.paint();
  assert.equal(f.signal().state, 'unknown');
  assert.match(f.signal().hint, /does not report deploy state/);
  assert.equal(f.button().className, 'btn-redeploy');
  assert.equal(f.button().disabled, false);
  assert.doesNotMatch(f.button().title, /already holds/);
});

test('BL152 a client with no readable profiles is unknown, never settled', () => {
  const f = signalFixture();
  f.launch.profiles = [];
  f.paint();
  assert.equal(f.signal().state, 'unknown');
  assert.match(f.signal().hint, /owns no profiles/);
  assert.equal(f.button().disabled, false);
});

test('BL152 an unrecognised reason code is never signalled on, and never settled', () => {
  // The control claims to know the remedy; for a code the UI has never seen it
  // does not. The deploy axis still shows the code verbatim.
  //
  // It is also COUNTED now. A code nobody has seen is evidence of
  // nothing, so it must not be silently skipped into a client that then reads
  // as fully checked — that is the same arithmetic error as `unhelped`.
  const f = signalFixture(withReason('UNVERIFIED', 'SOMETHING_NEW'));
  f.paint();
  assert.equal(f.signal().state, 'unknown');
  assert.match(f.button().title, /SOMETHING_NEW/);
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
  assert.equal(f.button().disabled, false);
});

test('BL152 the signal follows the profile lane, with no timer', () => {
  // Every path that replaces the lane — Refresh, a redeploy outcome,
  // a profile change — ends in updateUI/updateButtonStates, so recomputing
  // here is what makes all three current. Nothing is scheduled.
  const f = signalFixture(withReason('STALE', 'REVISION_MISMATCH'));
  const before = f.intervals.size;
  f.paint();
  assert.match(f.button().className, /btn-redeploy-needed/);

  // The lane reloads and the device now holds everything.
  f.launch.profiles = [Object.assign(
    { profile_id: 'vllm-0', client_id: 'internal_2', runtime: 'vllm' },
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  )];
  f.paint();
  assert.equal(f.button().className, 'btn-redeploy');
  // Settled now, so the control is refused AND explains itself in one move —
  // the same repaint that drops the attention class adds the reason.
  assert.equal(f.button().disabled, true);
  assert.match(f.button().title, /already holds every profile/);
  assert.equal(f.intervals.size, before, 'the signal armed a timer');
});

test('BL152 the need is visible with the accordion collapsed', () => {
  // The button row is a sibling of <details>, so it stays on screen
  // when the accordion is closed — which is why the signal is carried by the
  // control and not by a readout the layout fences forbid.
  const f = signalFixture(withReason('NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE'));
  f.launch.specs = { runtimes: [{ id: 'vllm', groups: [] }] };
  f.launch.store = f.store;
  const card = f.launch.renderClientAccordion({ slot_id: 'internal_2', display_name: 'Spark' });

  const buttons = card.slice(card.indexOf('<div class="runtime-buttons"'));
  const beforeDetails = buttons.slice(0, buttons.indexOf('<details'));
  assert.match(beforeDetails, /btn-redeploy-needed/,
    'the signal is not in the always-visible button row');
  // And it is a CLASS on the control, never status text in the summary.
  assert.doesNotMatch(card, /state-text-inline/);
});

// ---------------------------------------------------------------------------
// The operator surface
// ---------------------------------------------------------------------------

/**
 * A panel wired for the paths an operator actually presses: Refresh, Redeploy,
 * and the background change signal. Everything that would reach a network, a
 * device or a real clock is a seam here and nothing else is stubbed — the
 * point of these suites is the SENTENCES, and a fixture that also faked the
 * renderer would be asserting against itself.
 */
function operatorFixture() {
  const f = fixture();
  f.elements.set('rtl-accordion-internal_2', output());
  f.elements.set('btn-redeploy-internal_2', output());
  f.elements.set('runtime-launch-container', output());
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-a' } };
  f.launch.profiles = [{
    profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    model_display_name: 'Llama-3.1-70B', model_id: 'model-a',
  }];
  f.launch.updateUI = () => {};

  // Every message the panel put on a card, in order. NOT last-wins: several
  // assertions below are about a message NOT being replaced by another.
  f.said = [];
  f.launch.showFeedback = (slot, rt, level, text, title) => {
    f.said.push({ slot, rt, level, text, title: title || '' });
  };
  f.last = () => f.said[f.said.length - 1] || null;

  f.refreshResult = { control_state: 'CONTROLLED', readiness: 'INDETERMINATE' };
  f.launch.heavyClient = { refresh: async () => f.refreshResult };
  f.launch.renewResolvePreviews = () => {};

  f.reloads = 0;
  f.reloadAnswer = true;
  f.store.reloadProfiles = async () => { f.reloads++; return f.reloadAnswer; };
  f.store.pokePoll = () => {};

  f.answers = true;
  f.context.confirm = () => f.answers;
  f.launch.runtimeClient = {
    deployClientBundle: async () => {
      if (f.reject) throw f.reject;
      return f.response;
    },
  };
  return f;
}

function bundleResponse(status, legStatus, extra = {}) {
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

// --- an idle slot stops reading as a fault ----------------------------------

test('BL152 AP7 a settled idle slot refreshes as information, not a warning', async () => {
  // THE LINE THIS WO EXISTS FOR. `Refreshed: CONTROLLED / readiness
  // INDETERMINATE` is what a stopped slot reports, and the old level test
  // (`control === 'CONTROLLED'`) got the level right while the sentence sent
  // the operator looking for a fault that was not there.
  const f = operatorFixture();
  await f.launch.handleRefresh('internal_2', 'vllm');
  const said = f.last();
  assert.equal(said.level, 'info');
  assert.match(said.text, /idle/i);
  assert.match(said.text, /normal/i);
  // The enums are OUT of the sentence and IN the title: one line cannot serve
  // the operator deciding and the operator quoting, so it serves both at once.
  assert.doesNotMatch(said.text, /INDETERMINATE/);
  assert.equal(said.title, 'CONTROLLED / readiness INDETERMINATE');
});

test('BL152 AP7 an unresolved scope refreshes as a warning under every readiness', async () => {
  for (const readiness of ['READY', 'NOT_READY', 'INDETERMINATE']) {
    const f = operatorFixture();
    f.refreshResult = { control_state: 'UNRESOLVED', readiness };
    await f.launch.handleRefresh('internal_2', 'vllm');
    assert.equal(f.last().level, 'warning', readiness);
    assert.match(f.last().text, /Refresh to re-observe/i);
    assert.equal(f.last().title, `UNRESOLVED / readiness ${readiness}`);
  }
});

test('BL152 AP7 an ordinary startup is not reported as a fault', async () => {
  // The other half of the level correction. RECONCILING is the value the
  // control axis holds while startup reconciliation runs — every boot passes
  // through it — and the old test made all three of its pairs warnings.
  for (const readiness of ['READY', 'NOT_READY', 'INDETERMINATE']) {
    const f = operatorFixture();
    f.refreshResult = { control_state: 'RECONCILING', readiness };
    await f.launch.handleRefresh('internal_2', 'vllm');
    assert.equal(f.last().level, 'info', readiness);
    assert.match(f.last().text, /reconciliation/i);
  }
});

test('BL152 AP7 a control state this UI has never seen is quoted, not smoothed', async () => {
  const f = operatorFixture();
  f.refreshResult = { control_state: 'SOMETHING_NEW', readiness: 'READY' };
  await f.launch.handleRefresh('internal_2', 'vllm');
  assert.match(f.last().text, /not recognised/i);
  assert.match(f.last().text, /SOMETHING_NEW/);
});

// --- the redeploy outcome --------------------------------------------------

test('BL152 AP7 a redeploy outcome reads as prose and keeps its enums in the title', async () => {
  const f = operatorFixture();
  f.response = bundleResponse('SYNCED', 'ACTIVATED');
  await f.launch.handleRedeploy('internal_2');
  const said = f.last();
  assert.equal(said.level, 'info');
  assert.match(said.text, /Bundle activated/);
  // `[ACTIVATED / SYNCED]` left the sentence...
  assert.doesNotMatch(said.text, /\[/);
  assert.doesNotMatch(said.text, /ACTIVATED/);
  assert.doesNotMatch(said.text, /SYNCED/);
  // ...and is still exactly what an operator pastes into a bug report.
  assert.equal(said.title, 'ACTIVATED / SYNCED');
});

test('BL152 AP7 an unrecognised leg status still reaches the operator verbatim', async () => {
  // Fail loud survives MUST 2: the raw value has nowhere else to go when there
  // is no sentence for it, so it stays in the message as well as the title.
  const f = operatorFixture();
  f.response = bundleResponse('DEGRADED', 'SOMETHING_NEW');
  await f.launch.handleRedeploy('internal_2');
  assert.match(f.last().text, /SOMETHING_NEW/);
  assert.equal(f.last().title, 'SOMETHING_NEW / DEGRADED');
});

// --- the fifteenth leg status ----------------------------------------------

test('BL152 AP7 PROFILE_COMPLETION_REQUIRED is a warning, not an error', async () => {
  // F152-22 end to end. A row staged by `add-instance` and not yet finished is
  // the ordinary intermediate state of the two-step write path; the guard held
  // and the device is untouched, so this is work to do and not a fault.
  const f = operatorFixture();
  f.response = bundleResponse('DEGRADED', 'PROFILE_COMPLETION_REQUIRED', {
    refusals: ['vllm-a: dtype'],
    detail: '1 Registry row(s) are not finished; complete the columns named above.',
  });
  await f.launch.handleRedeploy('internal_2');
  const said = f.last();
  assert.equal(said.level, 'warning');
  assert.match(said.text, /Registry row is not finished/i);
  assert.match(said.text, /keeps what it has/i);
  // The refusal names the row and its column; neither may be lost to prose.
  assert.match(said.text, /vllm-a: dtype/);
  assert.equal(said.title, 'PROFILE_COMPLETION_REQUIRED / DEGRADED');
  assert.equal(f.reloads, 1);
});

// --- a failed listing reload is never silent --------------------------------

test('BL152 AP7 a refresh whose listing reload failed says the list may be stale', async () => {
  // F152-22's other half: `reloadProfiles()` swallowed an HTTP 500 and left the
  // old lane standing while the operator read a cheerful "Refreshed".
  const f = operatorFixture();
  f.reloadAnswer = false;
  await f.launch.handleRefresh('internal_2', 'vllm');
  const said = f.last();
  // ONE message, not two: `showFeedback` keeps one line per card, so a second
  // call would have thrown away the outcome the operator pressed for.
  assert.equal(f.said.length, 1);
  assert.match(said.text, /idle/i, 'the refresh outcome was replaced, not extended');
  assert.match(said.text, /may be out of date/i);
  assert.match(said.text, /Press Refresh to try again/i);
  // Escalated from info: something on screen is now untrustworthy.
  assert.equal(said.level, 'warning');
});

test('BL152 AP7 a failed reload escalates an info outcome and never demotes an error', async () => {
  const converged = operatorFixture();
  converged.reloadAnswer = false;
  converged.response = bundleResponse('SYNCED', 'ACTIVATED');
  await converged.launch.handleRedeploy('internal_2');
  assert.equal(converged.said.length, 1);
  assert.equal(converged.last().level, 'warning');
  assert.match(converged.last().text, /Bundle activated/);
  assert.match(converged.last().text, /may be out of date/i);

  const failed = operatorFixture();
  failed.reloadAnswer = false;
  failed.reject = Object.assign(new Error('busy'), {
    status: 409, detail: 'another operation is in progress', refusal: null,
  });
  await failed.launch.handleRedeploy('internal_2');
  // A stale list is not the worse of the two facts, and demoting the first to
  // report the second would be a strange trade.
  assert.equal(failed.last().level, 'error');
  assert.match(failed.last().text, /another operation is in progress/i);
  assert.match(failed.last().text, /may be out of date/i);
});

test('BL152 AP7 a successful reload adds nothing to the message', async () => {
  const f = operatorFixture();
  f.response = bundleResponse('SYNCED', 'ACTIVATED');
  await f.launch.handleRedeploy('internal_2');
  assert.doesNotMatch(f.last().text, /out of date/i);
  assert.equal(f.last().level, 'info');
});

// --- the change signal -----------------------------------------------------

function tokenFixture(...answers) {
  const f = operatorFixture();
  f.tokens = answers.slice();
  f.tokenCalls = 0;
  f.store._runtimeClient.getProfilesToken = async () => {
    f.tokenCalls++;
    const next = f.tokens.length > 1 ? f.tokens.shift() : f.tokens[0];
    if (next instanceof Error) throw next;
    return next;
  };
  // The listing the reload will install next. The store's own reloadProfiles is
  // restored here — the token path has to drive the REAL one.
  f.nextLane = null;
  f.reloads = 0;
  f.reloadAnswer = true;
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
  // Otherwise every page load would report the whole Registry as newly adopted.
  const f = tokenFixture({ token: 'aaa', profile_count: 1 });
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa', profile_count: 1 } });
  assert.equal(f.store.getProfileChange(), null);
  assert.equal(f.reloads, 0);
  // An unchanged token is not a change either.
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa', profile_count: 1 } });
  assert.equal(f.store.getProfileChange(), null);
  assert.equal(f.reloads, 0);
});

test('BL152 AP7 a moved token reloads the listing exactly once and names what changed', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a'), laneRow('vllm-b')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a'), laneRow('vllm-c')];

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.reloads, 1, 'one reload per change, no more and no fewer');
  const change = f.store.getProfileChange();
  assert.equal(change.seq, 1);
  assert.equal(change.reloadFailed, false);
  // Joined rather than deep-compared: these arrays are built inside the vm
  // realm, so they carry that realm's Array.prototype and deepStrictEqual
  // refuses them — the same reason `blockers` is checked field by field above.
  assert.equal(change.adopted.map(i => i.name).join(','), 'VLLM-C');
  assert.equal(change.removed.map(i => i.name).join(','), 'VLLM-B');
  assert.equal(change.deployChanged.length, 0);

  // The same token again is not a second change.
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.reloads, 1);
  assert.equal(f.store.getProfileChange().seq, 1);
});

test('BL152 AP7 a deploy state that moved under a standing row is reported', async () => {
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a', { deploy_state: 'DEPLOYED' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a', { deploy_state: 'STALE' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });

  const change = f.store.getProfileChange();
  assert.equal(change.adopted.length, 0);
  assert.equal(change.removed.length, 0);
  assert.equal(change.deployChanged.length, 1);
  assert.equal(change.deployChanged[0].name, 'VLLM-A');
  assert.equal(change.deployChanged[0].from, 'DEPLOYED');
  assert.equal(change.deployChanged[0].to, 'STALE');
});

test('BL152 AP7 a Router that publishes no deploy axis reports no deploy change', async () => {
  // Absent on either side is a Router that does not publish the axis (WO-4b
  // MUST 1). "The backend stopped telling us" is not a fact about a device.
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.nextLane = [laneRow('vllm-a', { deploy_state: 'DEPLOYED' })];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.store.getProfileChange().deployChanged.length, 0);
});

test('BL152 AP7 a token failure is silent and changes nothing', async () => {
  // Every Router older than AP-7 answers 404 here, which is the one serving
  // this workbench. It must behave exactly as it did before the signal existed.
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
  assert.equal(f.store.getProfileChange(), null);
  assert.equal(f.reloads, 0);
  assert.equal(f.store._profilesToken, null, 'a non-answer became a baseline');
});

test('BL152 AP7 a failed reload keeps the token so the next cycle retries', async () => {
  // MUST 6 on the background path. Advancing the token over a failed reload
  // would leave a known-old lane on screen with nothing left to trigger a
  // retry until the NEXT change.
  const f = tokenFixture();
  f.store._profiles = [laneRow('vllm-a')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'aaa' } });
  f.reloadAnswer = false;

  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.reloads, 1);
  assert.equal(f.store._profilesToken, 'aaa', 'the token advanced over a failed reload');
  assert.equal(f.store.getProfileChange().reloadFailed, true);

  // Latched: it keeps retrying and stops repeating itself.
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.reloads, 2, 'the retry did not happen');
  assert.equal(f.store.getProfileChange().seq, 1, 'the failure was announced twice');

  // And the first success re-arms it and reports the real change.
  f.reloadAnswer = true;
  f.nextLane = [laneRow('vllm-a'), laneRow('vllm-b')];
  await f.store._applyProfilesToken({ ok: true, value: { token: 'bbb' } });
  assert.equal(f.store._profilesToken, 'bbb');
  const change = f.store.getProfileChange();
  assert.equal(change.seq, 2);
  assert.equal(change.reloadFailed, false);
  assert.equal(change.adopted.map(i => i.name).join(','), 'VLLM-B');
});

test('BL152 AP7 the token rides the existing loop and arms no timer of its own', async () => {
  const f = tokenFixture({ token: 'aaa' });
  const before = f.intervals.size;
  await f.store._poll();
  assert.equal(f.tokenCalls, 1, 'the token was not asked on the status cycle');
  assert.equal(f.intervals.size, before, 'the change signal armed a timer');
  // And it inherits the loop's visibility gate rather than keeping its own:
  // startPolling is the only thing that decides whether _poll runs at all.
  const settle = () => new Promise(resolve => setTimeout(resolve, 0));
  f.store.startPolling(2000);
  const gated = f.intervals.size;
  // startPolling's own immediate poll is deliberately NOT gated (it is the
  // baseline read); let it land before measuring what the gate does.
  await settle();
  f.document.visibilityState = 'hidden';
  const callsWhileHidden = f.tokenCalls;
  for (const callback of f.intervals.values()) callback();
  await settle();
  assert.equal(f.tokenCalls, callsWhileHidden, 'the token was fetched on a hidden tab');
  f.document.visibilityState = 'visible';
  for (const callback of f.intervals.values()) callback();
  await settle();
  assert.ok(f.tokenCalls > callsWhileHidden, 'the token was not fetched on a visible tab');
  assert.equal(f.intervals.size, gated);
  f.store.stopPolling();
});

test('BL152 AP7 the change is announced once, on the card that owns it', () => {
  const f = operatorFixture();
  f.launch._clientSlots = [{ slot_id: 'internal_2' }, { slot_id: 'internal_3' }];
  f.store.getProfileChange = () => ({
    seq: 7, reloadFailed: false,
    adopted: [{ profile_id: 'vllm-c', name: 'Qwen3-32B', client_id: 'internal_2' }],
    removed: [],
    deployChanged: [{
      profile_id: 'vllm-x', name: 'GPT-OSS-120B', client_id: 'internal_3',
      from: 'DEPLOYED', to: 'STALE',
    }],
  });

  f.launch._announceProfileChange();
  assert.equal(f.said.length, 2);
  const two = f.said.find(m => m.slot === 'internal_2');
  const three = f.said.find(m => m.slot === 'internal_3');
  assert.equal(two.level, 'info');
  // DISPLAY NAMES, not ids: the id is not what the dropdown calls it.
  assert.match(two.text, /adopted: Qwen3-32B/);
  assert.doesNotMatch(two.text, /vllm-c/);
  // Each card hears about its own client and no other.
  assert.doesNotMatch(two.text, /GPT-OSS-120B/);
  assert.match(three.text, /deploy state changed: GPT-OSS-120B DEPLOYED \u2192 STALE/);

  // Deduped on the sequence, never on content: the same snapshot arrives on
  // every poll.
  f.launch._announceProfileChange();
  assert.equal(f.said.length, 2);
});

test('BL152 AP7 a change on a client with no card is still reported', () => {
  // Dropping it because there is no obvious place to put it is how a listing
  // quietly stops matching the database.
  const f = operatorFixture();
  f.store.getProfileChange = () => ({
    seq: 1, reloadFailed: false,
    adopted: [{ profile_id: 'x', name: 'Mystery', client_id: 'internal_9' }],
    removed: [], deployChanged: [],
  });
  f.launch._announceProfileChange();
  assert.equal(f.said.length, 1);
  assert.equal(f.said[0].slot, 'internal_2');
  assert.match(f.said[0].text, /Mystery/);
  assert.match(f.said[0].text, /internal_9/, 'the foreign client was not named');
});

test('BL152 AP7 a failed background reload warns on every card', () => {
  const f = operatorFixture();
  f.launch._clientSlots = [{ slot_id: 'internal_2' }, { slot_id: 'internal_3' }];
  f.store.getProfileChange = () => ({
    seq: 1, reloadFailed: true, adopted: [], removed: [], deployChanged: [],
  });
  f.launch._announceProfileChange();
  assert.equal(f.said.length, 2);
  for (const message of f.said) {
    assert.equal(message.level, 'warning');
    assert.match(message.text, /rows changed/i);
    assert.match(message.text, /may be out of date/i);
  }
});

// --- the control agrees with its own tooltip --------------------------------

test('BL152 AP7 both paint paths agree about whether redeploy is offerable', () => {
  // The divergence this whole helper exists to prevent, now that the signal
  // decides the control and not only its colour.
  for (const [rows, offerable] of [
    [[{ deploy_state: 'STALE', deploy_reason: { code: 'REVISION_MISMATCH' } }], true],
    [[{ deploy_state: 'DEPLOYED', deploy_reason: { code: 'REVISION_MATCHES' } }], false],
    [[{
      deploy_state: 'NOT_GENERATABLE',
      deploy_reason: { code: 'REGISTRY_ROW_NOT_GENERATABLE', field: 'dtype' },
    }], false],
    [[{}], true],
  ]) {
    const f = operatorFixture();
    f.launch.profiles = rows.map((row, i) => Object.assign({
      profile_id: `vllm-${i}`, client_id: 'internal_2', runtime: 'vllm',
    }, row));
    f.store._applyHeavy({
      state: 'STOPPED', active_runtime: null, active_profile_id: null,
      can_start: true, can_stop: false, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY',
    });

    const html = f.launch.renderButtons('internal_2', 'vllm', 'OFF');
    const paintedDisabled = /id="btn-redeploy-internal_2"[^>]*disabled/.test(html);
    f.launch.updateButtonStates();
    const liveDisabled = f.elements.get('btn-redeploy-internal_2').disabled;

    assert.equal(paintedDisabled, !offerable, `first paint: ${JSON.stringify(rows)}`);
    assert.equal(liveDisabled, !offerable, `live repaint: ${JSON.stringify(rows)}`);
  }
});

// --- the Active profile line ------------------------------------------------

test('BL152 AP7 both paints of the Active profile line say the same thing', () => {
  // They did not: the first paint wrote the display name and the live repaint
  // wrote the raw profile_id, so the same slot said two different things
  // depending on whether a snapshot had landed yet.
  const f = operatorFixture();
  f.launch.specs = { runtimes: [{ id: 'vllm', groups: [] }] };
  f.launch.profiles = [{
    profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    model_display_name: 'Llama-3.1-70B', runtime_version: '0.6.3',
    container_image: 'vllm/vllm-openai:v0.6.0', worker_capable: false,
  }];
  f.store._profiles = f.launch.profiles;
  f.store._applyHeavy({
    state: 'READY', active_runtime: 'vllm', active_profile_id: 'vllm-a',
    can_start: false, can_stop: true, can_refresh: true,
    control_state: 'CONTROLLED', readiness: 'READY',
  });

  const expected = 'Llama-3.1-70B \u00b7 vllm/vllm-openai:v0.6.0';
  const body = f.launch.renderRuntimeBody('internal_2', 'vllm');
  assert.match(body, new RegExp(expected.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  assert.match(body, /title="Runtime build: 0\.6\.3"/);

  const accordion = f.elements.get('rtl-accordion-internal_2');
  const value = output();
  value.className = 'profile-value';
  accordion.selectors.set('.profile-value', value);
  accordion.selectors.set('.runtime-lamp', output());
  f.launch.updateLamps();
  assert.equal(value.textContent, expected);
  assert.equal(value.title, 'Runtime build: 0.6.3');
});

test('BL152 AP7 a never-completed row shows no null anywhere on the card', () => {
  // The shape WO-7-A made reachable end to end: a row staged by `add-instance`
  // is listed, and every optional column on it is null.
  const f = operatorFixture();
  f.launch.specs = { runtimes: [{ id: 'vllm', groups: [] }] };
  f.launch.profiles = [{
    profile_id: 'vllm-staged', client_id: 'internal_2', runtime: 'vllm',
    model_display_name: null, runtime_version: null, container_image: null,
    kv_cache_budget_ui_max: null,
  }];
  f.store._profiles = f.launch.profiles;
  f.store._applyHeavy({
    state: 'READY', active_runtime: 'vllm', active_profile_id: 'vllm-staged',
    can_start: false, can_stop: true, can_refresh: true,
    control_state: 'CONTROLLED', readiness: 'READY',
  });
  const body = f.launch.renderRuntimeBody('internal_2', 'vllm');
  const line = /Active Profile:[\s\S]*?<\/div>/.exec(body)[0];
  assert.match(line, /vllm-staged/);
  assert.ok(!/null|undefined/.test(line), line);
});

// --- the stale tab -----------------------------------------------------------

function markerFixture(served) {
  const f = operatorFixture();
  f.context.window.GEPETTO_CONFIG = { uiBuild: '2026-09-21.1' };
  f.fetches = [];
  f.context.fetch = async (url, opts) => {
    f.fetches.push({ url, opts });
    if (served instanceof Error) throw served;
    if (served === null) return { ok: false, status: 404, text: async () => '' };
    return { ok: true, status: 200, text: async () => served };
  };
  return f;
}

test('BL152 AP7 a moved build marker raises a persistent hint', async () => {
  const f = markerFixture('window.GEPETTO_CONFIG = { uiBuild: "2026-09-22.4" };');
  assert.equal(await f.launch.checkBuildMarker(), true);

  const container = f.elements.get('runtime-launch-container');
  const notice = container.children[0];
  assert.ok(notice, 'no notice was rendered');
  assert.equal(notice.id, 'rtl-build-notice');
  assert.match(notice.textContent, /Reload the page/i);
  // Above the cards, not inside one: it is true of the whole page.
  assert.equal(container.children.length, 1);
  // Cache-busted both ways — the check must not be answered out of the same
  // cache that is serving the stale page.
  assert.match(f.fetches[0].url, /^config\.js\?_=\d+$/);
  assert.equal(f.fetches[0].opts.cache, 'no-store');
});

test('BL152 AP7 the hint is latched, survives a repaint, and is never doubled', async () => {
  const f = markerFixture('uiBuild: "2026-09-22.4"');
  await f.launch.checkBuildMarker();
  const container = f.elements.get('runtime-launch-container');
  assert.equal(container.children.length, 1);

  // A second check asks nothing and adds nothing.
  const asked = f.fetches.length;
  assert.equal(await f.launch.checkBuildMarker(), true);
  assert.equal(f.fetches.length, asked, 'a latched check went back to the network');
  assert.equal(container.children.length, 1);

  // And a repaint re-asserts it rather than creating a second one.
  f.launch.showBuildNotice();
  f.launch.showBuildNotice();
  assert.equal(container.children.length, 1);
});

test('BL152 AP7 an unchanged marker says nothing at all', async () => {
  const f = markerFixture('window.GEPETTO_CONFIG = { uiBuild: "2026-09-21.1" };');
  assert.equal(await f.launch.checkBuildMarker(), false);
  assert.equal(f.elements.get('runtime-launch-container').children.length, 0);
});

test('BL152 AP7 the check invents no fault out of its own failure', async () => {
  // A blocked fetch, a 404, a config.js older than the marker, a body that does
  // not match. Each means "this check has nothing to say" — a check that read
  // its own failure as a stale UI would cry wolf on every offline blip.
  for (const served of [
    new Error('network down'),
    null,
    'window.GEPETTO_CONFIG = { clientId: "internal_0" };',
    'not javascript at all',
  ]) {
    const f = markerFixture(served);
    assert.equal(await f.launch.checkBuildMarker(), false, String(served));
    assert.equal(f.elements.get('runtime-launch-container').children.length, 0);
  }

  // A page that predates the marker has nothing to compare and asks nothing.
  const old = markerFixture('uiBuild: "2026-09-22.4"');
  old.context.window.GEPETTO_CONFIG = { clientId: 'internal_0' };
  assert.equal(await old.launch.checkBuildMarker(), false);
  assert.equal(old.fetches.length, 0);

  // And an environment with no fetch at all degrades to silence.
  const none = markerFixture('uiBuild: "2026-09-22.4"');
  none.context.fetch = undefined;
  assert.equal(await none.launch.checkBuildMarker(), false);
});

test('BL152 AP7 Refresh and a profile change both look at the build', async () => {
  const f = markerFixture('uiBuild: "2026-09-22.4"');
  await f.launch.handleRefresh('internal_2', 'vllm');
  assert.equal(f.fetches.length, 1, 'Refresh did not re-check the build');
  assert.equal(f.launch._buildStale, true);

  const changed = markerFixture('uiBuild: "2026-09-22.4"');
  changed.store.getProfileChange = () => ({
    seq: 1, reloadFailed: false,
    adopted: [{ profile_id: 'x', name: 'X', client_id: 'internal_2' }],
    removed: [], deployChanged: [],
  });
  changed.launch._announceProfileChange();
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(changed.fetches.length, 1, 'a profile change did not re-check the build');
});

test('BL152 AP7 the tab-visible listener is paired and gated', async () => {
  const f = markerFixture('uiBuild: "2026-09-22.4"');
  f.launch.store = f.store;
  f.launch._loadClientSlots = async () => {};
  f.launch.loadSpecs = async () => {};
  f.launch.renderContent = () => {};
  f.launch.attachTooltipHandlers = () => {};
  f.launch.attachButtonHandlers = () => {};
  f.launch.attachRuntimeSelectHandlers = () => {};
  f.launch.attachCollapseHandlers = () => {};
  f.launch.attachOverrideHandlers = () => {};
  f.launch.restorePersistedState = () => {};
  f.launch._initProfileSelections = () => {};
  f.launch.sanitizeOverrideForProfileCeiling = () => {};
  f.launch.executeResolvePreview = () => {};
  f.store.ensureProfiles = async () => {};

  await f.launch.activate();
  assert.equal(f.listeners.get('visibilitychange').size, 1);
  const asked = f.fetches.length;

  // Hidden is not a return to the foreground.
  f.document.visibilityState = 'hidden';
  for (const fn of f.listeners.get('visibilitychange')) fn();
  assert.equal(f.fetches.length, asked);

  f.document.visibilityState = 'visible';
  for (const fn of f.listeners.get('visibilitychange')) fn();
  assert.ok(f.fetches.length > asked);

  // Paired: a leaked listener would outlive the panel and write into a card
  // that is no longer rendered.
  f.launch.deactivate();
  assert.equal(f.listeners.get('visibilitychange').size, 0);
});

// --- BL-165 AP-4: capability grants in the Runtime tab's visual language ---
// One card per client, one group per declared cluster, one selector per kind,
// an ⓘ per group that toggles the grant-mode explanation, and a selector that
// shows what is in force after a failed change.

const GRANT_HELP_4H = 'Auto = direct execution | Session = an operator-approved session (valid 4 hours) | Confirmation = each request is approved. Changes apply to new operations only.';

function grantSettings(overrides = {}) {
  return {
    status: 'success',
    clients: [
      { client_id: 'external_1', display_name: 'Claude (MCP)', is_bound: true, visible_in_ui: true,
        grants: { file_access: { read: 'auto', write: 'confirmation' }, net: { fetch: 'session' } },
        workspace_root: 'D:\\Lab' },
      { client_id: 'internal_0', display_name: 'Gepetto UI', is_bound: true, visible_in_ui: false,
        grants: {}, workspace_root: 'D:\\Lab' },
      { client_id: 'external_3', display_name: null, is_bound: false, visible_in_ui: true,
        grants: {}, workspace_root: null },
    ],
    grant_vocabulary: { clusters: { file_access: ['read', 'write'], net: ['fetch'] },
                        modes: ['auto', 'session', 'confirmation'] },
    session_ttl: '4 hours',
    ...overrides,
  };
}

async function renderedGrantSettings(f, settings) {
  const panel = govPanel(f);
  const container = output();
  f.elements.set('governance-clients-container', container);
  panel.accessClient.getClientSettings = async () => settings;
  await panel.refreshClientSettings();
  return { panel, html: container.innerHTML };
}

function count(html, pattern) {
  return (html.match(pattern) || []).length;
}

test('BL165 grant settings render one Runtime-style card per visible client and one group per declared cluster', async () => {
  const f = fixture();
  const { html } = await renderedGrantSettings(f, grantSettings());
  // Only the bound AND visible client gets a card.
  assert.equal(count(html, /class="runtime-card"/g), 1);
  assert.match(html, /data-slot="external_1"/);
  assert.doesNotMatch(html, /internal_0|external_3/);
  // One group per declared cluster, in name order; one selector per kind.
  assert.equal(count(html, /class="param-group"/g), 2);
  assert.ok(html.indexOf('>file_access <') < html.indexOf('>net <'));
  assert.equal(count(html, /class="param-row"/g), 3);
  assert.equal(count(html, /<select [^>]*class="grant-mode"/g), 3);
  // Each selector shows the mode in force; "not granted" is an option too.
  assert.match(html, /data-cluster="file_access"\s+data-kind="write"\s+data-current="confirmation"/);
  assert.match(html, /data-cluster="net"\s+data-kind="fetch"\s+data-current="session"/);
  assert.equal(count(html, /<option value="" /g), 3);
  // Workbench components only: no governance table, no footer hint.
  assert.doesNotMatch(html, /governance-table|settings-hint|grant-group|el-badge/);
  assert.match(html, /class="runtime-buttons"[\s\S]*class="btn-change-root"/);
});

test('BL165 every cluster group carries its own ⓘ and its own hidden explanation', async () => {
  const f = fixture();
  const { html } = await renderedGrantSettings(f, grantSettings());
  assert.equal(count(html, /class="param-info grant-help-toggle"/g), 2);
  for (const cluster of ['file_access', 'net']) {
    const id = `grant-help-external_1-${cluster}`;
    assert.match(html, new RegExp(`aria-controls="${id}"`));
    assert.match(html, new RegExp(`id="${id}" hidden>`));
  }
  // The explanation lives only behind the ⓘ — one copy per group, none loose.
  assert.equal(count(html, /Auto = direct execution/g), 2);
});

test('BL165 the explanation states the backend session_ttl verbatim', async () => {
  const f = fixture();
  assert.equal(vm.runInContext("GovernancePanel.grantModeHelp('4 hours')", f.context), GRANT_HELP_4H);
  const { html } = await renderedGrantSettings(f, grantSettings({ session_ttl: '1 hour 30 minutes' }));
  assert.match(html, /Session = an operator-approved session \(valid 1 hour 30 minutes\) \|/);
  assert.doesNotMatch(html, /valid 4 hours/);
});

test('BL165 without a session_ttl the explanation states no validity rather than a guessed one', async () => {
  const f = fixture();
  const { html } = await renderedGrantSettings(f, grantSettings({ session_ttl: undefined }));
  assert.match(html, /Session = an operator-approved session \| Confirmation/);
  assert.doesNotMatch(html, /\(valid/);
});

function helpToggle(id) {
  const attributes = new Map([['aria-controls', id], ['aria-expanded', 'false']]);
  const group = { open: false };
  return {
    group,
    getAttribute(name) { return attributes.get(name); },
    setAttribute(name, value) { attributes.set(name, value); },
    closest(selector) { return selector === 'details' ? group : (selector === '.grant-help-toggle' ? this : null); },
  };
}

test('BL165 the ⓘ toggles its group explanation without folding the group', () => {
  const f = fixture();
  const panel = govPanel(f);
  const help = output();
  help.hidden = true;
  f.elements.set('grant-help-external_1-file_access', help);
  const toggle = helpToggle('grant-help-external_1-file_access');
  let prevented = 0;
  const click = { target: toggle, preventDefault() { prevented++; } };

  panel.handleClientsClick(click);
  assert.equal(help.hidden, false);
  assert.equal(toggle.getAttribute('aria-expanded'), 'true');
  assert.equal(toggle.group.open, true, 'opening the explanation unfolds a folded group');
  assert.equal(prevented, 1, 'the summary click must not also fold the group');

  panel.handleClientsClick(click);
  assert.equal(help.hidden, true);
  assert.equal(toggle.getAttribute('aria-expanded'), 'false');
  assert.equal(toggle.group.open, true, 'closing the explanation leaves the group as it is');

  // Keyboard: Enter and Space toggle, other keys pass through.
  const key = k => ({ key: k, target: toggle, preventDefault() { prevented++; } });
  panel.handleClientsKeydown(key('Enter'));
  assert.equal(help.hidden, false);
  panel.handleClientsKeydown(key(' '));
  assert.equal(help.hidden, true);
  panel.handleClientsKeydown(key('Tab'));
  assert.equal(help.hidden, true);
  assert.equal(prevented, 4);
});

function grantSelect({ current, value }) {
  const classes = new Set(['grant-mode']);
  const group = output();
  group.querySelector = () => null;  // no other selector of the group saving
  const body = output();
  const profile = output();
  profile.insertAdjacentElement = (where, el) => { el.parentElement = body; body.children.push(el); };
  body.querySelector = selector => (selector === '.runtime-profile' ? profile
    : body.children.find(el => el.className.includes('grant-feedback')) || null);
  const select = {
    tagName: 'SELECT', value, disabled: false,
    classList: { contains: name => classes.has(name) },
    dataset: { clientId: 'external_1', cluster: 'file_access', kind: 'write', current },
    closest(selector) { return selector === '.param-group' ? group : selector === '.runtime-card-body' ? body : null; },
  };
  return { select, group, body };
}

test('BL165 a failed grant change shows saving, then reverts the selector and says so in the card', async () => {
  const f = fixture();
  f.context.setTimeout = () => 0;  // the 8 s feedback expiry is not under test
  const panel = govPanel(f);
  const { select, group, body } = grantSelect({ current: 'confirmation', value: 'auto' });
  const answer = deferred();
  panel.accessClient.setClientGrant = () => answer.promise;

  const changing = panel.handleGrantChange({ target: select });
  assert.equal(select.disabled, true, 'locked while saving');
  assert.equal(group.classList.contains('resolving'), true, 'the group spins while saving');

  answer.reject(new Error('mode refused'));
  await changing;
  assert.equal(select.value, 'confirmation', 'the selector shows the mode still in force');
  assert.equal(select.dataset.current, 'confirmation');
  assert.equal(select.disabled, false);
  assert.equal(group.classList.contains('resolving'), false);
  const feedback = body.children.find(el => el.className.includes('grant-feedback'));
  assert.equal(feedback.className, 'runtime-feedback feedback-error grant-feedback');
  assert.match(feedback.textContent, /file_access\/write not changed: mode refused/);
});

test('BL165 a successful grant change commits the mode and replaces the card feedback', async () => {
  const f = fixture();
  f.context.setTimeout = () => 0;
  const panel = govPanel(f);
  const { select, group, body } = grantSelect({ current: 'confirmation', value: 'auto' });
  panel.accessClient.setClientGrant = async () => ({ status: 'success', pending_remaining_manual: 2 });

  await panel.handleGrantChange({ target: select });
  assert.equal(select.value, 'auto');
  assert.equal(select.dataset.current, 'auto');
  assert.equal(select.disabled, false);
  assert.equal(group.classList.contains('resolving'), false);
  const feedback = body.children.filter(el => el.className.includes('grant-feedback'));
  assert.equal(feedback.length, 1);
  assert.equal(feedback[0].className, 'runtime-feedback feedback-info grant-feedback');
  assert.equal(feedback[0].textContent, 'file_access/write → Auto — 2 pending requests remain manual');

  // A revoke goes to the DELETE route and leaves exactly one notice behind.
  select.value = '';
  let revoked = null;
  panel.accessClient.revokeClientGrant = async (...args) => { revoked = args; return { status: 'success' }; };
  await panel.handleGrantChange({ target: select });
  assert.deepEqual(revoked, ['external_1', 'file_access', 'write']);
  assert.equal(select.dataset.current, '');
  assert.equal(body.children.filter(el => el.className.includes('grant-feedback')).length, 1);
  assert.match(body.children.find(el => el.className.includes('grant-feedback')).textContent, /→ Not granted$/);
});

// --- BL-157 AP-3B: F152-25 / -26 / -27 ---------------------------------------

function selectSink() {
  const select = output();
  select.dataset = {};
  select.value = '';
  return select;
}

test('F152-25 a reloaded listing rebuilds the heavy dropdown without a page reload', () => {
  const f = operatorFixture();
  f.launch.overrideState = { internal_2: { vllm: { lastResolved: 'old' } } };
  const previews = [];
  f.launch.executeResolvePreview = (slot, rt) => previews.push(`${slot}/${rt}`);
  const select = selectSink();
  f.elements.set('profile-select-internal_2-vllm', select);

  f.launch.updateProfileDropdowns();
  assert.match(select.innerHTML, /value="undefined"|vllm-a|Llama-3\.1-70B/);
  assert.doesNotMatch(select.innerHTML, /Qwen3-32B/);

  // The change token moved: a row was adopted. Same select element, new options.
  f.launch.profiles = [
    ...f.launch.profiles,
    { id: 'vllm-c', profile_id: 'vllm-c', client_id: 'internal_2', runtime: 'vllm', model_display_name: 'Qwen3-32B' },
  ];
  f.launch.updateProfileDropdowns();
  assert.match(select.innerHTML, /Qwen3-32B/);
  assert.deepEqual(previews, [], 'the selection did not move, so no new preview');

  // The selected row was deleted: it leaves the dropdown and the selection moves.
  f.launch.profiles = f.launch.profiles.filter(p => p.profile_id !== 'vllm-a');
  f.launch.updateProfileDropdowns();
  assert.doesNotMatch(select.innerHTML, /Llama-3\.1-70B/);
  assert.equal(f.launch.selectedProfiles.internal_2.vllm, 'vllm-c');
  assert.equal(select.value, 'vllm-c');
  assert.deepEqual(previews, ['internal_2/vllm']);

  // An unchanged listing never rewrites the (possibly open) select.
  select.innerHTML = 'SENTINEL';
  f.launch.updateProfileDropdowns();
  assert.equal(select.innerHTML, 'SENTINEL');
});

test('F152-25 the last row leaving shows the empty placeholder, disabled', () => {
  const f = operatorFixture();
  const select = selectSink();
  f.elements.set('profile-select-internal_2-vllm', select);
  f.launch.profiles = [];
  f.launch.updateProfileDropdowns();
  assert.match(select.innerHTML, /No profiles available/);
  assert.equal(select.disabled, true);
  assert.equal(f.launch.selectedProfiles.internal_2.vllm, null);
});

test('F152-26 the profile-change notice stays while the imbalance persists', () => {
  const f = operatorFixture();
  const accordion = f.elements.get('rtl-accordion-internal_2');
  const notice = output();
  notice.className = 'runtime-notice';
  notice.dataset = { shownAt: '0' };
  accordion.appendChild(notice);
  const mismatch = { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    deploy_state: 'NOT_DEPLOYED', deploy_reason: { code: 'BUNDLE_NOT_DEPLOYED' } };
  const settled = { profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm',
    deploy_state: 'DEPLOYED', deploy_reason: { code: 'REVISION_MATCHES' } };

  // Never cleared before ordinary feedback would have been.
  f.launch.profiles = [settled];
  assert.equal(f.launch.stickyNoticeShouldClear('internal_2', 1000, 1000 + 7999), false);

  // Imbalance persists -> it stays, however long ago it appeared.
  f.launch.profiles = [mismatch];
  assert.equal(f.launch.profileImbalance('internal_2'), true);
  f.launch.updateStickyNotices();
  assert.ok(accordion.children.includes(notice), 'the notice was dropped while the mismatch remains');

  // A failing background reload is an imbalance too.
  f.launch.profiles = [settled];
  f.store.isProfileReloadFailing = () => true;
  f.launch.updateStickyNotices();
  assert.ok(accordion.children.includes(notice));

  // Balanced again -> it goes on the next repaint.
  f.store.isProfileReloadFailing = () => false;
  assert.equal(f.launch.profileImbalance('internal_2'), false);
  f.launch.updateStickyNotices();
  assert.ok(!accordion.children.includes(notice), 'the notice outlived its imbalance');
});

test('F152-26 the announcement is posted as a sticky notice', () => {
  const f = operatorFixture();
  const options = [];
  f.launch.showFeedback = (slot, rt, level, text, title, opts) => options.push(opts);
  f.store.getProfileChange = () => ({
    seq: 3, reloadFailed: false,
    adopted: [{ profile_id: 'vllm-c', name: 'Qwen3-32B', client_id: 'internal_2' }],
    removed: [], deployChanged: [],
  });
  f.launch._announceProfileChange();
  // The options object is built inside the vm realm: compare its JSON.
  assert.equal(JSON.stringify(options), JSON.stringify([{ sticky: true }]));
});

test('F152-27 a row the device holds no Spec for is not previewed there', async () => {
  const f = fixture();
  f.launch.selectedProfiles = { internal_2: { vllm: 'vllm-probe' } };
  f.launch.overrideState = { internal_2: { vllm: { lastResolved: 'old' } } };
  const asked = [];
  f.launch.heavyClient = { resolvePreview: async (id) => { asked.push(id); return { status: 'ok' }; } };
  const said = [];
  f.launch.showFeedback = (...args) => said.push(args);
  f.launch.updateResolvedUI = () => {};
  f.launch.updateResolvingUI = () => {};
  f.launch.getApiOverrides = () => ({});
  for (const state of ['NOT_GENERATABLE', 'NOT_DEPLOYED']) {
    f.launch.profiles = [{ profile_id: 'vllm-probe', client_id: 'internal_2', runtime: 'vllm', deploy_state: state }];
    await f.launch.executeResolvePreview('internal_2', 'vllm');
    assert.equal(f.launch.overrideState.internal_2.vllm.lastResolved, null);
  }
  assert.deepEqual(asked, [], 'the device was asked for a Spec it cannot hold');
  assert.deepEqual(said, [], 'a "Profile not found" style message was shown');

  // A row whose Spec is on the device (even a stale one) is still previewed.
  f.launch.profiles = [{ profile_id: 'vllm-probe', client_id: 'internal_2', runtime: 'vllm', deploy_state: 'STALE' }];
  await f.launch.executeResolvePreview('internal_2', 'vllm');
  assert.deepEqual(asked, ['vllm-probe']);
});

// --- BL-157 AP-4-pre: "Profile default" states no max_tokens ---------------
// The backend then applies the active profile's qualified default_max_tokens
// (heavy chat: S2 `effective_max_tokens`; worker: the governance bundle).

test('BL157 the max-tokens dropdown opens on "Profile default", which has no value', () => {
  const f = fixture();
  const markup = f.view.render();
  const select = markup.slice(markup.indexOf('<select id="chat-max-tokens"'), markup.indexOf('</select>'));
  const options = [...select.matchAll(/<option value="([^"]*)"( selected)?>([^<]*)<\/option>/g)]
    .map(([, value, selected, label]) => ({ value, selected: Boolean(selected), label }));
  assert.deepEqual(options.map(o => o.value), ['', '2048', '4096', '8192', '16384']);
  assert.deepEqual(options.filter(o => o.selected), [{ value: '', selected: true, label: 'Profile default' }]);
});

test('BL157 only a visible explicit choice states max_tokens', () => {
  const f = fixture();
  const select = { value: '', style: {} };
  f.elements.set('chat-max-tokens', select);
  assert.equal(f.view._selectedMaxTokens(), null, 'Profile default states none');
  select.value = '8192';
  assert.equal(f.view._selectedMaxTokens(), 8192, 'an explicit choice behaves as before');
  select.style.display = 'none';
  assert.equal(f.view._selectedMaxTokens(), null, 'a hidden dropdown states none');
  f.elements.delete('chat-max-tokens');
  assert.equal(f.view._selectedMaxTokens(), null);
});

test('BL157 M2Client sends no max_tokens for Profile default and the value for a choice', async () => {
  // AP-4c-1: the real ESM class; `request` is stubbed below, so the base
  // client never reaches fetch (it used to be a no-op stand-in here).
  const client = new EsmM2Client();
  const bodies = [];
  client.request = async (method, route, body) => { bodies.push(body); return { status: 200, data: {} }; };
  client._generateCorrelationId = () => 'corr';
  await client.execute('hi', 'model-a', { runtime: 'vllm', maxTokens: null }).catch(() => {});
  await client.execute('hi', 'model-a', { runtime: 'vllm', maxTokens: 16384 }).catch(() => {});
  assert.equal('max_tokens' in bodies[0], false);
  assert.equal(bodies[1].max_tokens, 16384);
});

// --- navigation/lifecycle owner (ESM app/navigation.js, loaded via import()) --

const navigationModule = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'app', 'navigation.js')).href);

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

// Fake port view. `hold()` makes the NEXT activate wait until released, so a
// test can finish a navigate() after a later one has superseded it.
function fakeView(name, log) {
  const pending = [];
  const view = {
    mounts: [], activations: [], deactivations: 0, disposals: 0, lateCurrent: [],
    mount(root, ctx) { view.mounts.push({ root, ctx }); log.push(`${name}.mount`); },
    activate(ctx) {
      view.activations.push(ctx);
      log.push(`${name}.activate`);
      const gate = pending.shift();
      if (!gate) return undefined;
      return gate.promise.then(() => { view.lateCurrent.push(ctx.isCurrent()); });
    },
    deactivate() { view.deactivations += 1; log.push(`${name}.deactivate`); },
    dispose() { view.disposals += 1; log.push(`${name}.dispose`); },
    hold() { const d = deferred(); pending.push(d); return d; },
  };
  return view;
}

function memoryStorage(initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    writes: [],
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { this.writes.push([key, value]); data.set(key, String(value)); },
  };
}

async function navFixture(options) {
  const { createNavigationController } = await navigationModule;
  const log = [];
  const views = { a: fakeView('a', log), b: fakeView('b', log), c: fakeView('c', log) };
  const storage = memoryStorage(options && options.stored);
  const nav = createNavigationController({
    views: Object.keys(views).map((id) => ({ id, view: views[id], root: { rootOf: id } })),
    storage,
    initialId: options && options.initialId,
  });
  return { nav, views, storage, log };
}

test('navigation: repeating the active view is a no-op (one mount, one activate, no event)', async () => {
  const { nav, views } = await navFixture();
  const events = [];
  nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('a');
  await nav.navigate('a');
  assert.equal(views.a.mounts.length, 1);
  assert.deepEqual(views.a.mounts[0].root, { rootOf: 'a' });
  assert.equal(views.a.activations.length, 1);
  assert.equal(views.a.deactivations, 0);
  assert.equal(events.length, 1);
});

test('navigation: rapid A->B->C deactivates each once, C ends active, B late activate sees isCurrent false', async () => {
  const { nav, views, log } = await navFixture();
  await nav.navigate('a');
  const gateB = views.b.hold();
  const toB = nav.navigate('b');
  const toC = nav.navigate('c');
  await toC;
  assert.equal(nav.getActiveId(), 'c');
  gateB.resolve();
  await toB;
  assert.deepEqual(views.b.lateCurrent, [false], 'superseded activation must see isCurrent() false');
  assert.equal(views.a.deactivations, 1);
  assert.equal(views.b.deactivations, 1);
  assert.equal(views.c.deactivations, 0);
  assert.equal(views.c.activations[0].isCurrent(), true);
  assert.deepEqual(log, ['a.mount', 'a.activate', 'a.deactivate', 'b.mount', 'b.activate',
    'b.deactivate', 'c.mount', 'c.activate']);
});

test('navigation: A activate completing after navigate(B) sees isCurrent false; B stays active', async () => {
  const { nav, views } = await navFixture();
  const gateA = views.a.hold();
  const toA = nav.navigate('a');
  await nav.navigate('b');
  gateA.resolve();
  await toA;
  assert.deepEqual(views.a.lateCurrent, [false]);
  assert.equal(nav.getActiveId(), 'b');
  assert.equal(views.b.activations[0].isCurrent(), true);
  assert.equal(views.a.deactivations, 1, 'closed once by the switch, not again on late resolve');
  // Returning to A starts a fresh activation; the old ctx stays stale.
  await nav.navigate('a');
  assert.equal(views.a.activations.length, 2);
  assert.equal(views.a.activations[0].isCurrent(), false);
  assert.equal(views.a.activations[1].isCurrent(), true);
  assert.equal(views.a.mounts.length, 1, 'mount stays once per view');
});

test('navigation: a view superseded during async mount is never activated', async () => {
  const { createNavigationController } = await navigationModule;
  const gate = deferred();
  const log = [];
  const slow = fakeView('slow', log);
  slow.mount = () => { log.push('slow.mount'); return gate.promise; };
  const other = fakeView('other', log);
  const nav = createNavigationController({ views: [{ id: 'slow', view: slow }, { id: 'other', view: other }] });
  const toSlow = nav.navigate('slow');
  await nav.navigate('other');
  gate.resolve();
  await toSlow;
  assert.equal(slow.activations.length, 0);
  assert.equal(slow.deactivations, 0, 'nothing to close for an activation that never started');
  assert.equal(nav.getActiveId(), 'other');
});

test('navigation: storage key written on navigate and used for the initial target', async () => {
  const { nav, storage } = await navFixture({ initialId: 'b' });
  assert.equal(nav.initialTarget(), 'b');
  await nav.navigate('c');
  await nav.navigate('c');
  assert.deepEqual(storage.writes, [['gepetto.ui.activePanel', 'c']]);
  assert.equal(nav.initialTarget(), 'c');
  const stale = await navFixture({ stored: { 'gepetto.ui.activePanel': 'gone' }, initialId: 'a' });
  assert.equal(stale.nav.initialTarget(), 'a', 'an unregistered stored id falls back');
  const { createNavigationController } = await navigationModule;
  const throwing = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
  const nav2 = createNavigationController({ views: [{ id: 'x', view: { activate() {} } }], storage: throwing, initialId: 'x' });
  assert.equal(nav2.initialTarget(), 'x');
  await nav2.navigate('x');
  assert.equal(nav2.getActiveId(), 'x', 'storage failure is never fatal');
});

test('navigation: subscribe delivers switch events until unsubscribed', async () => {
  const { nav } = await navFixture();
  const events = [];
  const unsubscribe = nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('b');
  unsubscribe();
  await nav.navigate('c');
  assert.deepEqual(events, [{ activeId: 'a', previousId: null }, { activeId: 'b', previousId: 'a' }]);
});

test('navigation: a rejected activate rejects navigate but the controller stays consistent', async () => {
  const { nav, views } = await navFixture();
  const gateA = views.a.hold();
  const toA = nav.navigate('a');
  gateA.reject(new Error('read failed'));
  await assert.rejects(toA, /read failed/);
  assert.equal(nav.getActiveId(), 'a');
  await nav.navigate('b');
  assert.equal(views.a.deactivations, 1, 'the failed activation is still closed once');
  assert.equal(nav.getActiveId(), 'b');
  await assert.rejects(nav.navigate('nope'), /not registered/);
  assert.equal(nav.getActiveId(), 'b');
});

test('navigation: factories build the view lazily, once', async () => {
  const { createNavigationController } = await navigationModule;
  const log = [];
  let built = 0;
  const nav = createNavigationController();
  nav.register('lazy', () => { built += 1; return fakeView('lazy', log); }, 'root-L');
  nav.register('plain', fakeView('plain', log));
  assert.equal(built, 0);
  await nav.navigate('lazy');
  await nav.navigate('plain');
  await nav.navigate('lazy');
  assert.equal(built, 1);
  assert.deepEqual(log, ['lazy.mount', 'lazy.activate', 'lazy.deactivate', 'plain.mount',
    'plain.activate', 'plain.deactivate', 'lazy.activate']);
});

test('navigation: dispose deactivates current, disposes mounted views, clears listeners', async () => {
  const { nav, views } = await navFixture();
  const events = [];
  nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('b');
  const ctxB = views.b.activations[0];
  nav.dispose();
  nav.dispose();
  assert.equal(views.b.deactivations, 1);
  assert.equal(views.a.deactivations, 1);
  assert.equal(views.a.disposals, 1);
  assert.equal(views.b.disposals, 1);
  assert.equal(views.c.disposals, 0, 'never-mounted view is not disposed');
  assert.equal(ctxB.isCurrent(), false);
  await assert.rejects(nav.navigate('c'), /disposed/);
  assert.equal(events.length, 2);
});

// --- Chat session owner + result rule (ESM views/chat/*, loaded via import()) --

const chatModules = Promise.all([
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-session.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-result.js')).href),
]).then(([session, result]) => ({ ...session, ...result }));

function chatDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

// Plain storage double recording every write into the shared call log, so a
// test can assert the pending write happened before execute was called.
function chatStorage(log, initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    data,
    quotaFailures: 0,
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) {
      if (key === 'gepetto.chat.unified' && this.quotaFailures > 0) {
        this.quotaFailures -= 1;
        const e = new Error('quota');
        e.name = 'QuotaExceededError';
        throw e;
      }
      log.push(`set:${key}`);
      data.set(key, String(value));
    },
    removeItem(key) { log.push(`remove:${key}`); data.delete(key); },
  };
}

function chatPort(log) {
  const port = {
    executes: [], reads: [], executeGates: [], readQueue: [],
    execute(message, modelId, options) {
      log.push(`execute:${options.correlationId}`);
      const gate = chatDeferred();
      port.executes.push({ message, modelId, options, gate });
      return gate.promise;
    },
    getExecuteResult(cid, slot) {
      log.push(`read:${cid}`);
      port.reads.push({ cid, slot });
      const next = port.readQueue.shift();
      if (next instanceof Error) return Promise.reject(next);
      return Promise.resolve(next);
    },
  };
  return port;
}

async function chatFixture(options) {
  const mods = await chatModules;
  const opts = options || {};
  const log = [];
  const storage = chatStorage(log, opts.stored);
  const port = chatPort(log);
  let n = 0;
  const cids = opts.cids ? opts.cids.slice() : null;
  const clock = { t: opts.now || 1000000 };
  const session = mods.createChatSession({
    m2Client: port, storage, slotId: opts.slotId || 'internal_2',
    makeCid: () => (cids ? cids.shift() : `cid-${++n}`),
    canSend: opts.canSend || (() => true),
    now: () => clock.t,
  });
  const pendingMap = () => JSON.parse(storage.getItem('gepetto.chat.pending') || '{}');
  const stored = () => JSON.parse(storage.getItem('gepetto.chat.unified') || 'null');
  return { mods, log, storage, port, session, pendingMap, stored, clock };
}

const SEND = { message: 'hello', modelId: 'model-a', runtime: 'vllm' };

test('chat-result: routing table mirrors the live view rules', async () => {
  const { toChatEntries } = await chatModules;
  const worker = toChatEntries({ termination: 'final_answer', final_answer: 'done' }, { correlationId: 'c1' });
  assert.deepEqual(worker.map((e) => [e.type, e.render]), [['message', 'worker']]);
  assert.deepEqual(worker[0].message, { role: 'assistant', content: 'done', correlation_id: 'c1', kind: 'worker' });
  assert.equal(toChatEntries({ termination: 'error', final_answer: null })[0].message.content, '(no answer)');
  assert.equal(toChatEntries({ termination: 'x', final_answer: 'a' }, { kind: 'worker_alt' })[0].message.kind, 'worker_alt');

  assert.deepEqual(toChatEntries({ error: 'Boom', detail: 'disk' }), [{ type: 'system', text: '❌ Boom: disk' }]);
  assert.deepEqual(toChatEntries({ error: 'Boom' }), [{ type: 'system', text: '❌ Boom: Unknown error' }]);
  assert.deepEqual(toChatEntries({ error: 'Boom', detail: 'disk' }, { rehydrated: true }),
    [{ type: 'system', text: '❌ Boom: Unknown error' }]);
  assert.equal(toChatEntries({ termination: 'error', error: 'x', final_answer: '' })[0].render, 'worker',
    'termination wins over error');

  const chat = toChatEntries({ content: 'hi', context_trimmed: true, messages_dropped: 3 }, { correlationId: 'c2' });
  assert.deepEqual(chat.map((e) => e.type), ['system', 'message']);
  assert.equal(chat[0].text, '⚠️ Context trimmed — 3 messages dropped');
  assert.deepEqual(chat[1].message, { role: 'assistant', content: 'hi', correlation_id: 'c2', kind: 'chat' });
  assert.equal(toChatEntries({ context_trimmed: true, messages_dropped: 1 })[0].text,
    '⚠️ Context trimmed — 1 message dropped');
  assert.equal(toChatEntries({ final_answer: 'fa' })[0].message.content, 'fa');
  assert.equal(toChatEntries({})[0].message.content, '(empty response)');
  assert.equal(toChatEntries(null)[0].message.content, '(empty response)');
  assert.equal('correlation_id' in toChatEntries({ content: 'x' })[0].message, false);
});

test('chat session: pending is persisted BEFORE the single execute call', async () => {
  const { session, port, log, pendingMap } = await chatFixture();
  const sending = session.beginSend(SEND);
  assert.equal(port.executes.length, 1, 'execute called synchronously, exactly once');
  const pendingAt = log.indexOf('set:gepetto.chat.pending');
  const executeAt = log.indexOf('execute:cid-1');
  assert.ok(pendingAt >= 0 && pendingAt < executeAt, `pending before execute: ${log.join(',')}`);
  assert.deepEqual(pendingMap().internal_2.correlation_id, 'cid-1');
  const call = port.executes[0];
  assert.equal(call.message, 'hello');
  assert.equal(call.modelId, 'model-a');
  assert.deepEqual(call.options, { runtime: 'vllm', maxTokens: undefined, correlationId: 'cid-1',
    clientSlot: 'internal_2', messages: [{ role: 'user', content: 'hello' }] });
  assert.equal(session.getSnapshot().status, 'sending');
  call.gate.resolve({ content: 'answer' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(session.getSnapshot().messages, [
    { role: 'user', content: 'hello' },
    { role: 'assistant', content: 'answer', correlation_id: 'cid-1', kind: 'chat' },
  ]);
  assert.deepEqual(pendingMap(), {}, 'pending cleared after the message is persisted');
});

test('chat session: blocked sends never execute (pending slot, not ready, empty, reused cid)', async () => {
  const notReady = await chatFixture({ canSend: () => false });
  assert.equal(await notReady.session.beginSend(SEND), 'blocked');
  assert.equal(notReady.session.getSnapshot().reason, 'not_ready');
  assert.equal(notReady.port.executes.length, 0);

  const busy = await chatFixture();
  busy.session.beginSend(SEND);
  assert.equal(await busy.session.beginSend(SEND), 'blocked');
  assert.equal(busy.session.getSnapshot().reason, 'pending');
  assert.equal(await busy.session.beginSend({ ...SEND, message: '  ' }), 'blocked');
  assert.equal(busy.port.executes.length, 1);

  const reused = await chatFixture({ cids: ['same', 'same'] });
  const first = reused.session.beginSend(SEND);
  reused.port.executes[0].gate.resolve({ content: 'a' });
  await first;
  assert.equal(await reused.session.beginSend(SEND), 'blocked');
  assert.equal(reused.session.getSnapshot().reason, 'duplicate_cid');
  assert.equal(reused.port.executes.length, 1, 'one execute per correlation id, ever');
});

test('chat session: repeated reconcile of a known CID appends nothing (dedupe)', async () => {
  const { session, port } = await chatFixture();
  const sending = session.beginSend(SEND);
  port.executes[0].gate.resolve({ termination: 'final_answer', final_answer: 'w' });
  await sending;
  assert.equal(session.reconcileResult({ correlationId: 'cid-1', result: { termination: 'x', final_answer: 'w' } }), 'duplicate');
  assert.equal(session.reconcileResult({ correlationId: 'other', result: { correlation_id: 'cid-1', content: 'w' } }), 'duplicate');
  assert.equal(session.getSnapshot().messages.length, 2);
  assert.equal(session.getSnapshot().messages[1].kind, 'worker');
});

test('chat session: a rejected execute keeps pending (retry_recoverable); an error result is not persisted', async () => {
  const rejected = await chatFixture();
  const sending = rejected.session.beginSend(SEND);
  const e = new Error('M2 service unavailable');
  e.status = 503;
  rejected.port.executes[0].gate.reject(e);
  assert.equal(await sending, 'retry_recoverable');
  const snap = rejected.session.getSnapshot();
  assert.equal(snap.status, 'retry_recoverable');
  assert.equal(snap.pending.correlation_id, 'cid-1');
  assert.deepEqual(snap.error, { message: 'M2 service unavailable', status: 503 });
  assert.equal(snap.notices.at(-1), '⚠️ M2 service unavailable. Check that services are running.');
  assert.equal(rejected.pendingMap().internal_2.correlation_id, 'cid-1');

  const errored = await chatFixture();
  const s2 = errored.session.beginSend(SEND);
  errored.port.executes[0].gate.resolve({ error: 'RouteFailed', detail: 'no worker' });
  assert.equal(await s2, 'error_result');
  const snap2 = errored.session.getSnapshot();
  assert.deepEqual(snap2.messages, [{ role: 'user', content: 'hello' }], 'only the user line is stored');
  assert.equal(snap2.notices.at(-1), '❌ RouteFailed: no worker');
  assert.equal(snap2.pending, null);
  assert.deepEqual(errored.stored().messages, [{ role: 'user', content: 'hello' }]);
});

test('chat session: New Chat keeps pending and the late result still attaches', async () => {
  const { session, port, pendingMap, stored } = await chatFixture();
  const sending = session.beginSend(SEND);
  session.clearChat();
  assert.deepEqual(session.getSnapshot().messages, []);
  assert.equal(pendingMap().internal_2.correlation_id, 'cid-1', 'New Chat never cancels');
  port.executes[0].gate.resolve({ content: 'late' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(session.getSnapshot().messages,
    [{ role: 'assistant', content: 'late', correlation_id: 'cid-1', kind: 'chat' }]);
  assert.deepEqual(stored().messages, session.getSnapshot().messages);
  assert.deepEqual(pendingMap(), {});
});

test('chat session: resumePending reads only, never re-executes (completed/pending/expired/unknown)', async () => {
  const pendingFor = (cid, ts) => ({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: cid, ts } }) });

  const done = await chatFixture({ stored: pendingFor('c-done', 999000) });
  assert.equal(done.session.getSnapshot().status, 'awaiting');
  done.port.readQueue.push({ status: 'completed', result: { termination: 'final_answer', final_answer: 'ok', kind: 'worker' } });
  assert.equal(await done.session.resumePending(), 'completed');
  assert.deepEqual(done.port.reads, [{ cid: 'c-done', slot: 'internal_2' }]);
  assert.deepEqual(done.session.getSnapshot().messages,
    [{ role: 'assistant', content: 'ok', correlation_id: 'c-done', kind: 'worker' }]);
  assert.deepEqual(done.pendingMap(), {});

  const still = await chatFixture({ stored: pendingFor('c-wait', 999000) });
  still.port.readQueue.push({ status: 'pending', result: null, created_at: '2026-11-03T10:00:00+00:00' });
  assert.equal(await still.session.resumePending(), 'pending');
  assert.equal(still.pendingMap().internal_2.correlation_id, 'c-wait');
  assert.equal(still.session.getSnapshot().status, 'awaiting');

  for (const status of ['expired', 'unknown', 'surprise']) {
    const gone = await chatFixture({ stored: pendingFor('c-gone', 999000) });
    gone.port.readQueue.push({ status, result: null });
    const out = await gone.session.resumePending();
    assert.equal(out, status === 'expired' ? 'expired' : 'unknown');
    const snap = gone.session.getSnapshot();
    assert.equal(snap.status, 'unknown');
    assert.equal(snap.pending, null);
    assert.deepEqual(snap.messages, [], 'no fabricated message');
  }

  const zombie = await chatFixture({ stored: pendingFor('c-old', 1), now: 1 + 5 * 60 * 1000 + 1 });
  assert.equal(await zombie.session.resumePending(), 'expired');
  assert.deepEqual(zombie.port.reads, [], 'a zombie entry resolves without a read');

  const flaky = await chatFixture({ stored: pendingFor('c-flaky', 999000) });
  flaky.port.readQueue.push(new Error('net'), new Error('net'));
  assert.equal(await flaky.session.resumePending(), 'retry');
  assert.equal(flaky.pendingMap().internal_2.correlation_id, 'c-flaky');
  assert.equal(await flaky.session.resumePending(), 'unknown');
  assert.deepEqual(flaky.pendingMap(), {});

  for (const f of [done, still, zombie, flaky]) assert.equal(f.port.executes.length, 0, 'never re-executes');
});

test('chat session: only this slot’s pending entry is touched', async () => {
  const other = { external_1: { correlation_id: 'foreign', ts: 5 } };
  const f = await chatFixture({ stored: { 'gepetto.chat.pending': JSON.stringify(other) } });
  assert.equal(f.session.getSnapshot().pending, null);
  const sending = f.session.beginSend(SEND);
  assert.deepEqual(Object.keys(f.pendingMap()).sort(), ['external_1', 'internal_2']);
  f.port.executes[0].gate.resolve({ content: 'a' });
  await sending;
  assert.deepEqual(f.pendingMap(), other);
});

test('chat session: storage keeps ChatPanel’s {messages,timestamp} envelope, 200 cap and quota fallback 50', async () => {
  const legacy = {
    messages: [
      { role: 'user', content: 'q' },
      { role: 'assistant', content: 'a', correlation_id: 'old', kind: 'worker', telemetry: 'drop me' },
      { role: 'assistant', content: '' },
      null,
    ],
    timestamp: 123,
  };
  const loaded = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify(legacy) } });
  assert.deepEqual(loaded.session.getSnapshot().messages, [
    { role: 'user', content: 'q' },
    { role: 'assistant', content: 'a', correlation_id: 'old', kind: 'worker' },
  ]);
  assert.equal(loaded.session.reconcileResult({ correlationId: 'old', result: { content: 'a' } }), 'duplicate',
    'stored correlation ids still dedupe');

  const many = Array.from({ length: 230 }, (_, i) => ({ role: 'user', content: `m${i}` }));
  const capped = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: many, timestamp: 1 }) } });
  assert.equal(capped.session.getSnapshot().messages.length, 200);
  assert.equal(capped.session.getSnapshot().messages[0].content, 'm30');
  capped.session.clearChat();
  const s = capped.session.beginSend(SEND);
  capped.port.executes[0].gate.resolve({ content: 'x' });
  await s;
  const env = capped.stored();
  assert.deepEqual(Object.keys(env).sort(), ['messages', 'timestamp']);
  assert.equal(typeof env.timestamp, 'number');

  const big = Array.from({ length: 120 }, (_, i) => ({ role: 'user', content: `b${i}` }));
  const quota = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: big, timestamp: 1 }) } });
  quota.storage.quotaFailures = 1;
  const q = quota.session.beginSend(SEND);
  assert.equal(quota.stored().messages.length, 50, 'quota fallback keeps the last 50');
  assert.equal(quota.stored().messages.at(-1).content, 'hello');
  quota.port.executes[0].gate.resolve({ content: 'y' });
  await q;

  const corrupt = await chatFixture({ stored: { 'gepetto.chat.unified': '{not json' } });
  assert.deepEqual(corrupt.session.getSnapshot().messages, []);
  assert.equal(corrupt.storage.getItem('gepetto.chat.unified'), null, 'corrupt history removed as ChatPanel does');
});

test('chat session: subscribers get snapshots; dispose drops listeners but never cancels', async () => {
  const { session, port } = await chatFixture();
  const seen = [];
  const unsubscribe = session.subscribe((snap) => seen.push(snap.status));
  const sending = session.beginSend(SEND);
  unsubscribe();
  session.subscribe((snap) => seen.push(`2:${snap.status}`));
  session.dispose();
  port.executes[0].gate.resolve({ content: 'after dispose' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(seen, ['sending']);
  assert.equal(session.getSnapshot().messages.at(-1).content, 'after dispose');
});

// --- ESM composition root (app/bootstrap.js, loaded via import()) -----------

const bootstrapModule = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'app', 'bootstrap.js')).href);

function bootStorage(initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { data.set(key, String(value)); },
    removeItem(key) { data.delete(key); },
  };
}

function bootFixture(overrides) {
  const calls = { m2Client: 0, accessClient: 0, store: 0, views: {} };
  const seen = { views: [], storeCtx: null };
  const m2 = {
    executes: [],
    execute(message, modelId, options) { m2.executes.push(options.correlationId); return new Promise(() => {}); },
    getExecuteResult() { return Promise.resolve({ status: 'unknown' }); },
  };
  const store = { stops: 0, stopPolling() { store.stops += 1; } };
  const view = (id, extra) => ({
    id,
    create(ctx) {
      calls.views[id] = (calls.views[id] || 0) + 1;
      const built = Object.assign({
        mounts: [], activations: 0, disposals: 0,
        mount(root) { this.mounts.push(root); },
        activate() { this.activations += 1; },
        deactivate() {},
        dispose() { this.disposals += 1; },
      }, extra || {});
      seen.views.push({ id, ctx, view: built });
      return built;
    },
  });
  const options = Object.assign({
    root: { rootNode: true },
    config: { flavour: 'test' },
    storage: bootStorage(),
    clientFactories: {
      m2Client: () => { calls.m2Client += 1; return m2; },
      accessClient: () => { calls.accessClient += 1; return { kind: 'access' }; },
    },
    storeFactories: {
      runtimeStatusStore: (ctx) => { calls.store += 1; seen.storeCtx = ctx; return store; },
    },
    viewFactories: [view('chat'), view('governance')],
    makeCid: (() => { let n = 0; return () => `boot-${++n}`; })(),
    slotId: 'internal_2',
  }, overrides || {});
  return { options, calls, seen, m2, store, view };
}

test('bootstrap: every service and the one store are created exactly once and shared', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = bootFixture();
  const app = createOsApp(f.options);
  await app.mount();
  await app.navigation.navigate('governance');
  await app.navigation.navigate('chat');
  assert.deepEqual([f.calls.m2Client, f.calls.accessClient, f.calls.store], [1, 1, 1]);
  assert.deepEqual(f.calls.views, { chat: 1, governance: 1 }, 'views built lazily, once');
  assert.equal(app.runtimeStore, f.store);
  assert.equal(f.seen.storeCtx.services, app.services, 'the store receives the shared services');
  assert.equal(app.services.m2Client, f.m2);
  for (const { ctx } of f.seen.views) {
    assert.equal(ctx.runtimeStore, f.store, 'same store object reaches every view');
    assert.equal(ctx.services, app.services);
    assert.equal(ctx.chatSession, app.chatSession, 'same chat session reaches every view');
    assert.equal(ctx.config, f.options.config);
  }
  assert.ok(Object.isFrozen(app.services));
  // The chat session executes through the shared m2Client port.
  app.chatSession.beginSend({ message: 'hi', modelId: 'm', runtime: 'vllm' });
  assert.deepEqual(f.m2.executes, ['boot-1']);
  assert.equal(globalThis.serviceHub, undefined, 'no window globals');
  assert.equal(globalThis.runtimeStatusStore, undefined);
});

test('bootstrap: mount navigates to the restored view, else the first; no views = no-op', async () => {
  const { createOsApp } = await bootstrapModule;
  const restored = bootFixture({ storage: bootStorage({ 'gepetto.ui.activePanel': 'governance' }) });
  const app = createOsApp(restored.options);
  await app.mount();
  assert.equal(app.navigation.getActiveId(), 'governance');
  assert.deepEqual(restored.seen.views[0].view.mounts, [{ rootNode: true }], 'root passed through to mount');

  const fresh = bootFixture();
  const app2 = createOsApp(fresh.options);
  await app2.mount();
  assert.equal(app2.navigation.getActiveId(), 'chat');

  const chosen = bootFixture({ initialViewId: 'governance' });
  const app3 = createOsApp(chosen.options);
  await app3.mount();
  assert.equal(app3.navigation.getActiveId(), 'governance');

  const empty = bootFixture({ viewFactories: [] });
  const app4 = createOsApp(empty.options);
  await app4.mount();
  assert.equal(app4.navigation.getActiveId(), null);
});

test('bootstrap: a missing required factory throws a named error at creation', async () => {
  const { createOsApp } = await bootstrapModule;
  const cases = [
    [{ clientFactories: { accessClient: () => ({}) } }, /clientFactories\.m2Client/],
    [{ storeFactories: {} }, /storeFactories\.runtimeStatusStore/],
    [{ storage: undefined }, /storage/],
    [{ makeCid: undefined }, /makeCid/],
    [{ slotId: '' }, /slotId/],
    [{ clientFactories: { m2Client: () => ({}), broken: 42 } }, /clientFactories\.broken/],
    [{ viewFactories: [{ id: 'x' }] }, /viewFactories entry/],
  ];
  for (const [override, pattern] of cases) {
    const f = bootFixture(override);
    assert.throws(() => createOsApp(f.options), (err) => err.name === 'OsAppConfigError' && pattern.test(err.message));
    assert.equal(f.calls.store, 0, 'nothing is constructed before validation passes');
  }
});

test('bootstrap: a boot error rejects mount with the original error after onBootError', async () => {
  const { createOsApp } = await bootstrapModule;
  const boom = new Error('activate failed');
  const reported = [];
  const f = bootFixture({ onBootError: (err) => reported.push(err) });
  f.options.viewFactories = [f.view('chat', { activate() { throw boom; } })];
  const app = createOsApp(f.options);
  await assert.rejects(app.mount(), (err) => err === boom);
  assert.deepEqual(reported, [boom]);

  const silent = bootFixture();
  silent.options.viewFactories = [silent.view('chat', { activate() { return Promise.reject(boom); } })];
  await assert.rejects(createOsApp(silent.options).mount(), (err) => err === boom, 'no swallowing without a hook');

  const unknown = bootFixture({ initialViewId: 'nope' });
  const reported2 = [];
  unknown.options.onBootError = (err) => reported2.push(err.name);
  await assert.rejects(createOsApp(unknown.options).mount(), /initial view not registered/);
  assert.deepEqual(reported2, ['OsAppConfigError']);
});

test('bootstrap: dispose releases navigation, chat session and store once (idempotent)', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = bootFixture();
  const app = createOsApp(f.options);
  await app.mount();
  await app.navigation.navigate('governance');
  const seenStatus = [];
  app.chatSession.subscribe((snap) => seenStatus.push(snap.status));
  app.dispose();
  app.dispose();
  assert.equal(f.store.stops, 1, 'store stopped once');
  assert.deepEqual(f.seen.views.map(({ id, view }) => [id, view.disposals]), [['chat', 1], ['governance', 1]],
    'mounted views disposed once');
  await assert.rejects(app.navigation.navigate('chat'), /disposed/);
  await assert.rejects(app.mount(), /disposed/);
  app.chatSession.clearChat();
  assert.deepEqual(seenStatus, [], 'chat session listeners released');

  const withDispose = bootFixture();
  const store2 = { disposed: 0, stopped: 0, dispose() { this.disposed += 1; }, stopPolling() { this.stopped += 1; } };
  withDispose.options.storeFactories = { runtimeStatusStore: () => store2 };
  createOsApp(withDispose.options).dispose();
  assert.deepEqual([store2.disposed, store2.stopped], [1, 0], 'dispose preferred over stopPolling');
});

// --- final Chat view owner + session arrivals (ESM views/chat/*, import()) ---

const chatViewModules = Promise.all([
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-session.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'app', 'navigation.js')).href),
]).then(([view, session, nav]) => ({ ...view, ...session, ...nav }));

// A tree DOM double: real parent/child links, listeners and ownerDocument, so
// the view's own element references are what the assertions read. innerHTML
// stays an opaque string (no parser), as in the suite's other sinks.
function cvNode(doc, tag) {
  const classes = new Set();
  const listeners = new Map();
  return {
    tagName: tag, ownerDocument: doc, id: '', className: '', textContent: '', innerHTML: '',
    value: '', disabled: false, placeholder: '', title: '', selected: false, style: {},
    attributes: {}, children: [], parentNode: null, scrollTop: 0, scrollHeight: 0, focused: 0,
    classList: {
      toggle(name, on) { if (on) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    get firstChild() { return this.children[0] || null; },
    get lastChild() { return this.children[this.children.length - 1] || null; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.children.push(child);
      this.scrollHeight = this.children.length * 100;
      return child;
    },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at === -1) throw new Error('removeChild: not a child');
      this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(key, value) { this.attributes[key] = String(value); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (listeners.has(type)) listeners.get(type).delete(fn); },
    listenerCount(type) { return listeners.has(type) ? listeners.get(type).size : 0; },
    dispatch(type, event = {}) { Array.from(listeners.get(type) || []).forEach((fn) => fn(event)); },
    focus() { this.focused += 1; },
  };
}

function cvDom() {
  const doc = {
    createElement(tag) { return cvNode(doc, tag); },
    createTextNode(text) { const n = cvNode(doc, '#text'); n.textContent = text; return n; },
  };
  return { doc, root: cvNode(doc, 'main') };
}

function cvFind(node, pred, out = []) {
  if (pred(node)) out.push(node);
  node.children.forEach((child) => cvFind(child, pred, out));
  return out;
}

// Manual clock + interval registry: nothing fires unless the test ticks it.
function cvTimers() {
  let t = 1000000;
  let next = 1;
  const timers = new Map();
  const copied = [];
  return {
    timers, copied,
    platform: {
      setInterval(fn, ms) { const id = next++; timers.set(id, { fn, ms }); return id; },
      clearInterval(id) { timers.delete(id); },
      now: () => t,
      clipboardWrite(text) { copied.push(text); return Promise.resolve(); },
    },
    periods() { return Array.from(timers.values()).map((x) => x.ms).sort((a, b) => a - b); },
    tick(ms) { t += ms; Array.from(timers.values()).filter((x) => x.ms === ms).forEach((x) => x.fn()); },
  };
}

function cvStore(state = 'READY') {
  const listeners = new Set();
  let snap = {
    heavy: { state, activeRuntime: 'vllm', activeProfileId: 'vllm-a', healthChecks: null, lastError: null },
    ollama: { active: false, models: [] },
    profiles: [{ profile_id: 'vllm-a', client_id: 'internal_2', model_id: 'model-a', worker_capable: true }],
  };
  return {
    listeners, subscribes: 0, pokes: 0,
    getSnapshot: () => snap,
    subscribe(fn) { this.subscribes += 1; listeners.add(fn); return () => listeners.delete(fn); },
    pokePoll() { this.pokes += 1; },
    getSelectedProfile: () => null,
    set(next) {
      snap = { ...snap, heavy: { ...snap.heavy, state: next } };
      Array.from(listeners).forEach((fn) => fn(snap));
    },
  };
}

const cvFlush = () => new Promise((resolve) => setImmediate(resolve));

async function chatViewFixture({ storeState = 'READY', storage } = {}) {
  const mods = await chatViewModules;
  const dom = cvDom();
  const timers = cvTimers();
  const m2 = {
    executes: [], reads: [], readResult: { status: 'pending' },
    execute(message, modelId, options) {
      const d = chatDeferred();
      m2.executes.push({ message, modelId, options, d });
      return d.promise;
    },
    getExecuteResult(cid) { m2.reads.push(cid); return Promise.resolve(m2.readResult); },
  };
  const store_ = storage || bootStorage();
  let n = 0;
  const session = mods.createChatSession({
    m2Client: m2, storage: store_, slotId: 'internal_2', makeCid: () => `cv-${++n}`, now: timers.platform.now,
  });
  const store = cvStore(storeState);
  const contractCalls = [];
  const completionContract = (result) => {
    contractCalls.push(result);
    return {
      budgetNotice: result.budget_cut_summary ? { text: 'Output budget reduced: 4096 &rarr; 1024 max tokens' } : null,
      partialOutput: result.partial_content
        ? { marker: 'INCOMPLETE OUTPUT — not an answer', kindLabel: 'cut mid-answer', escapedText: '&lt;frag&gt;' }
        : null,
    };
  };
  const navigations = [];
  const view = mods.createChatView({
    chatSession: session, runtimeStore: store, completionContract,
    navigate: (id) => { navigations.push(id); }, config: {}, platform: timers.platform,
  });
  const byId = (id) => cvFind(dom.root, (x) => x.id === id)[0] || null;
  const bubbles = () => cvFind(dom.root, (x) => /^message /.test(x.className));
  return { ...mods, dom, timers, m2, storage: store_, session, store, view, contractCalls, navigations, byId, bubbles };
}

test('chat session: live and recovered results queue one in-memory arrival each; ack removes it', async () => {
  const f = await chatViewFixture();
  const emitted = [];
  f.session.subscribe((snap) => emitted.push(snap.status));
  f.session.beginSend({ message: 'hi', modelId: 'model-a', runtime: 'vllm' });
  const result = { content: 'hello back', timing: { latency_ms: 1500 } };
  f.m2.executes[0].d.resolve(result);
  await cvFlush();
  const [live] = f.session.getSnapshot().arrivals;
  assert.equal(f.session.getSnapshot().arrivals.length, 1);
  assert.deepEqual([live.correlationId, live.source, live.createdAt], ['cv-1', 'live', 1000000]);
  assert.equal(live.result, result, 'the full result object, not a copy of the text');
  assert.equal(live.entries[0].type, 'message');
  // Storage is untouched by arrivals: same keys, plain text only.
  const stored = JSON.parse(f.storage.getItem('gepetto.chat.unified'));
  assert.deepEqual(Object.keys(stored).sort(), ['messages', 'timestamp']);
  assert.deepEqual(stored.messages.at(-1), { role: 'assistant', content: 'hello back', correlation_id: 'cv-1', kind: 'chat' });
  assert.ok(!JSON.stringify(stored).includes('latency_ms'));
  const before = emitted.length;
  f.session.acknowledgeArrival('cv-1');
  assert.deepEqual(f.session.getSnapshot().arrivals, []);
  assert.equal(emitted.length, before, 'ack is the consumer\'s bookkeeping: no emit');

  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'old-1', ts: 999000 } }) });
  const r = await chatViewFixture({ storage });
  r.m2.readResult = { status: 'completed', created_at: '2026-11-03T10:00:00+00:00', result: { termination: 'completed', final_answer: 'done' } };
  assert.equal(await r.session.resumePending(), 'completed');
  const [recovered] = r.session.getSnapshot().arrivals;
  assert.deepEqual([recovered.correlationId, recovered.source, recovered.createdAt],
    ['old-1', 'recovered', Date.parse('2026-11-03T10:00:00+00:00')]);
  assert.equal(recovered.entries[0].render, 'worker');

  // Error results arrive too (system entries only); duplicates do not.
  r.session.reconcileResult({ correlationId: 'e-1', result: { error: 'Boom', detail: 'x' } });
  assert.deepEqual(r.session.getSnapshot().arrivals.at(-1).entries, [{ type: 'system', text: '❌ Boom: x' }]);
  const count = r.session.getSnapshot().arrivals.length;
  r.session.reconcileResult({ correlationId: 'old-1', result: { final_answer: 'again' } });
  assert.equal(r.session.getSnapshot().arrivals.length, count, 'a duplicate settles nothing new');
});

test('chat session: arrivals are capped at 20, oldest dropped', async () => {
  const f = await chatViewFixture();
  for (let i = 1; i <= 25; i += 1) f.session.reconcileResult({ correlationId: `c-${i}`, result: { content: `m${i}` } });
  const arrivals = f.session.getSnapshot().arrivals;
  assert.equal(f.CHAT_ARRIVALS_LIMIT, 20);
  assert.equal(arrivals.length, 20);
  assert.deepEqual([arrivals[0].correlationId, arrivals.at(-1).correlationId], ['c-6', 'c-25']);
  assert.equal(f.session.getSnapshot().messages.length, 25, 'history is not capped by arrivals');
});

test('chat view: mount builds today\'s markup once; New Chat is a listener, not an inline onclick', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.mount(f.dom.root);
  assert.equal(f.dom.root.children.length, 1, 'mounted once');
  const ids = cvFind(f.dom.root, (x) => x.id).map((x) => x.id);
  assert.deepEqual(ids, ['chat-panel', 'chat-view-container', 'chat-view', 'chat-status-bar', 'chat-status-lamp',
    'chat-runtime-badge', 'chat-status-text', 'chat-new-chat', 'chat-system-messages', 'chat-messages',
    'chat-input', 'chat-max-tokens', 'chat-send']);
  assert.equal(f.byId('chat-status-bar').className, 'status-bar status-bar-with-action');
  assert.equal(f.byId('chat-status-text').textContent, 'No runtime active. Start in RuntimeLaunch.');
  assert.equal(f.byId('chat-new-chat').textContent, 'New Chat');
  assert.equal(f.byId('chat-new-chat').attributes.onclick, undefined);
  assert.equal(f.byId('chat-input').placeholder, 'Start a runtime first...');
  assert.deepEqual([f.byId('chat-input').disabled, f.byId('chat-send').disabled], [true, true]);
  assert.deepEqual(f.byId('chat-input').attributes, { rows: '3', 'aria-label': 'Chat message input' });
  assert.deepEqual(f.byId('chat-max-tokens').children.map((o) => [o.value, o.textContent]),
    [['', 'Profile default'], ['2048', '2k'], ['4096', '4k'], ['8192', '8k'], ['16384', '16k']]);
  assert.equal(cvFind(f.dom.root, (x) => x.className === 'empty-state')[0].children[0].textContent,
    'Start a runtime in RuntimeLaunch to begin chatting');
  assert.equal(f.store.subscribes, 0, 'mount subscribes to nothing');
  assert.equal(f.timers.timers.size, 0);
});

test('chat view: activate paints from both owners; re-activate keeps the draft with one subscription', async () => {
  const f = await chatViewFixture();
  const { createNavigationController } = f;
  const nav = createNavigationController({ views: [{ id: 'chat', view: f.view, root: f.dom.root }, { id: 'other', view: { activate() {} } }] });
  await nav.navigate('chat');
  assert.equal(f.byId('chat-status-text').textContent, 'Ready: vllm-a');
  assert.equal(f.byId('chat-input').disabled, false);
  assert.equal(f.byId('chat-max-tokens').style.display, '', 'worker-capable profile shows the budget selector');
  assert.equal(f.store.pokes, 1, 'one poke per activation, as today');
  f.byId('chat-input').value = 'half-typed';
  f.byId('chat-messages').scrollTop = 42;
  await nav.navigate('other');
  assert.equal(f.store.listeners.size, 0, 'store unsubscribed on deactivate');
  f.store.set('STOPPED');
  assert.equal(f.byId('chat-status-text').textContent, 'Ready: vllm-a', 'inactive view does not repaint');
  f.byId('chat-messages').scrollTop = 0;
  f.store.set('READY');
  await nav.navigate('chat');
  f.view.activate({ isCurrent: () => true });   // idempotent
  assert.equal(f.byId('chat-input').value, 'half-typed');
  assert.equal(f.byId('chat-messages').scrollTop, 42, 'scroll restored');
  assert.equal(f.store.listeners.size, 1);
  assert.equal(f.store.subscribes, 2, 'one subscribe per activation');
  assert.equal(f.dom.root.children.length, 1, 'never re-mounted');
});

test('chat view: a late activation (isCurrent false) subscribes to nothing and paints nothing', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => false });
  assert.equal(f.store.subscribes, 0);
  assert.equal(f.store.pokes, 0);
  assert.equal(f.byId('chat-status-text').textContent, 'No runtime active. Start in RuntimeLaunch.');
  assert.equal(f.byId('chat-input').disabled, true);
  f.session.reconcileResult({ correlationId: 'x-1', result: { content: 'late' } });
  assert.equal(f.bubbles().length, 0);
  assert.equal(f.session.getSnapshot().arrivals.length, 1, 'not acknowledged by a view that is not current');
  f.view.deactivate();   // safe without a finished activation
  assert.equal(f.timers.timers.size, 0);
});

test('chat view: send goes to the session once; Enter sends, Shift+Enter does not; composer gated', async () => {
  const f = await chatViewFixture({ storeState: 'STARTING' });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const input = f.byId('chat-input');
  assert.deepEqual([input.disabled, f.byId('chat-send').disabled], [true, true], 'not READY');
  assert.equal(f.byId('chat-status-text').classList.contains('clickable'), true);
  f.byId('chat-status-text').dispatch('click');
  assert.deepEqual(f.navigations, ['runtime-launch']);
  input.value = 'too early';
  await f.byId('chat-send').dispatch('click');
  assert.equal(f.m2.executes.length, 0);
  assert.ok(cvFind(f.dom.root, (x) => x.className === 'system-message-content')
    .some((x) => x.textContent === '⚠️ No runtime ready. Start one in RuntimeLaunch.'));

  f.store.set('READY');
  assert.equal(input.disabled, false);
  input.value = 'line';
  let prevented = 0;
  input.dispatch('keydown', { key: 'Enter', shiftKey: true, preventDefault() { prevented += 1; } });
  assert.equal(f.m2.executes.length, 0);
  input.dispatch('keydown', { key: 'Enter', shiftKey: false, preventDefault() { prevented += 1; } });
  input.dispatch('keydown', { key: 'Enter', shiftKey: false, preventDefault() { prevented += 1; } });
  await cvFlush();
  assert.equal(prevented, 2);
  assert.equal(f.m2.executes.length, 1, 'exactly one execute');
  assert.deepEqual([f.m2.executes[0].message, f.m2.executes[0].modelId, f.m2.executes[0].options.runtime,
    f.m2.executes[0].options.maxTokens], ['line', 'model-a', 'vllm', null]);
  assert.equal(input.value, '', 'draft consumed by the accepted send');
  assert.deepEqual([input.disabled, f.byId('chat-send').disabled], [true, true], 'pending gates the composer');
  assert.ok(f.byId('chat-loading-message'), 'worker spinner');
  f.m2.executes[0].d.resolve({ content: 'ok', timing: { latency_ms: 2500 } });
  await cvFlush();
  assert.equal(input.disabled, false);
  assert.equal(input.focused, 1, 'focus returns once the send settles');
  assert.equal(f.byId('chat-loading-message'), null);
  const reply = f.bubbles().at(-1);
  assert.equal(reply.className, 'message assistant');
  assert.match(reply.innerHTML, /<div class="message-content">ok<\/div>/);
  assert.match(reply.children[0].innerHTML, /⏱️ 2\.5s/);
  assert.deepEqual(f.session.getSnapshot().arrivals, [], 'rendered arrival acknowledged');
});

test('chat view: a worker arrival renders the injected notice and partial output, once', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'do it';
  await f.byId('chat-send').dispatch('click');
  const result = {
    termination: 'finish_length', final_answer: null, error: 'cut',
    budget_cut_summary: { requested_max_tokens: 4096, effective_max_tokens: 1024 },
    partial_content: '<frag>', diagnostics: { total_turns: 2, total_tool_calls: 1, tool_call_log: [{ tool_name: 'read', arguments: {} }] },
  };
  f.m2.executes[0].d.resolve(result);
  await cvFlush();
  const workers = f.bubbles().filter((b) => b.className === 'message assistant worker-result');
  assert.equal(workers.length, 1);
  const html = workers[0].innerHTML;
  assert.match(html, /🐝 Gepetto Worker/);
  assert.match(html, /<div class="worker-error">⚠️ Output budget reduced: 4096 &rarr; 1024 max tokens<\/div>/);
  assert.match(html, /📄 INCOMPLETE OUTPUT — not an answer · cut mid-answer/);
  assert.match(html, /&lt;frag&gt;/);
  assert.match(html, /Worker could not complete the task/);
  assert.match(html, /Tool Calls \(1\)/);
  assert.deepEqual(f.contractCalls, [result], 'completionContract called once with the full result');
  assert.equal(f.session.getSnapshot().messages.at(-1).content, '(no answer)');
  // Another session emit renders nothing again.
  f.session.beginSend({ message: '' });
  assert.equal(f.bubbles().filter((b) => /worker-result/.test(b.className)).length, 1);
  // Copy writes through the platform port and resets on the 1.5 s timer.
  const copy = workers[0].children[0].children[0];
  copy.dispatch('click');
  await cvFlush();
  assert.deepEqual([f.timers.copied, copy.textContent], [['cut'], 'Copied!']);
  f.timers.tick(1500);
  assert.equal(copy.textContent, 'Copy');
});

test('chat view: an arrival that settles while inactive renders on the next activate; reload is plain', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'slow job';
  await f.byId('chat-send').dispatch('click');
  f.view.deactivate();
  f.m2.executes[0].d.resolve({ termination: 'completed', final_answer: 'finished', budget_cut_summary: {} });
  await cvFlush();
  assert.equal(f.bubbles().filter((b) => /worker-result/.test(b.className)).length, 0, 'nothing painted while inactive');
  assert.equal(f.session.getSnapshot().arrivals.length, 1, 'kept for the view');
  f.view.activate({ isCurrent: () => true });
  const worker = f.bubbles().filter((b) => /worker-result/.test(b.className));
  assert.equal(worker.length, 1);
  assert.match(worker[0].innerHTML, /Output budget reduced/);
  assert.equal(f.byId('chat-loading-message'), null);
  assert.deepEqual(f.session.getSnapshot().arrivals, []);

  const reload = await chatViewFixture({ storage: f.storage });
  reload.view.mount(reload.dom.root);
  reload.view.activate({ isCurrent: () => true });
  assert.deepEqual(reload.bubbles().map((b) => b.className), ['message user', 'message assistant worker-result']);
  assert.doesNotMatch(reload.bubbles()[1].innerHTML, /Gepetto Worker/, 'reload renders stored text only');
  assert.equal(reload.contractCalls.length, 0);
});

test('chat view: New Chat clears the thread through the session and keeps the pending send', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'keep going';
  await f.byId('chat-send').dispatch('click');
  f.byId('chat-new-chat').dispatch('click');
  assert.deepEqual(f.session.getSnapshot().messages, []);
  assert.equal(f.session.getSnapshot().pending.correlation_id, 'cv-1');
  assert.ok(f.byId('chat-loading-message'), 'indicator survives the repaint');
  assert.equal(f.bubbles().filter((b) => b.id !== 'chat-loading-message').length, 0);
  f.m2.executes[0].d.resolve({ content: 'late answer' });
  await cvFlush();
  assert.deepEqual(f.bubbles().map((b) => b.className), ['message assistant']);
  assert.equal(f.session.getSnapshot().pending, null);
});

test('chat view: the resume driver reads every 2 s while pending and stops when it clears', async () => {
  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'p-1', ts: 990000 } }) });
  const f = await chatViewFixture({ storage });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  assert.deepEqual(f.m2.reads, ['p-1'], 'one immediate read on activate');
  assert.deepEqual(f.timers.periods(), [1000, 2000], 'elapsed counter + resume driver');
  assert.equal(f.byId('worker-elapsed').textContent, '[0s]');
  f.timers.tick(1000);
  assert.equal(f.byId('worker-elapsed').textContent, '[11s]', 'counts from the pending createdAt');
  assert.equal(f.byId('chat-input').disabled, true);
  f.timers.tick(2000);
  await cvFlush();
  assert.deepEqual(f.m2.reads, ['p-1', 'p-1']);
  f.view.deactivate();
  assert.equal(f.timers.timers.size, 0, 'deactivate stops both');
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  assert.deepEqual(f.timers.periods(), [1000, 2000]);
  f.m2.readResult = { status: 'completed', result: { content: 'recovered answer' } };
  f.timers.tick(2000);
  await cvFlush();
  assert.equal(f.session.getSnapshot().pending, null);
  assert.equal(f.timers.timers.size, 0, 'driver and counter stop once pending clears');
  assert.match(f.bubbles().at(-1).innerHTML, /recovered answer/);
  assert.equal(f.byId('chat-input').disabled, false);
  assert.equal(f.m2.executes.length, 0, 'the view never executes');
});

test('chat view: dispose stops every timer and releases DOM, store and session', async () => {
  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'p-2', ts: 999000 } }) });
  const f = await chatViewFixture({ storage });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  f.session.reconcileResult({ correlationId: 'other', result: { content: 'x' } });
  f.bubbles().find((b) => b.id !== 'chat-loading-message').children[0].children[0].dispatch('click');
  await cvFlush();
  assert.ok(f.timers.timers.size >= 3, 'driver, counter and copy reset armed');
  const send = f.byId('chat-send');
  f.view.dispose();
  f.view.dispose();
  assert.equal(f.timers.timers.size, 0);
  assert.equal(f.store.listeners.size, 0);
  assert.equal(f.dom.root.children.length, 0);
  assert.equal(send.listenerCount('click'), 0);
  f.session.clearChat();
  f.view.activate({ isCurrent: () => true });
  assert.equal(f.store.subscribes, 1, 'a disposed view never re-subscribes');
});

// --- BL-185 AP-4c-1: import smoke, one per converted module ------------------
// Each module is imported as native ESM and used while every browser global it
// once read is POISONED: a module that still read window.GEPETTO_CONFIG,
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
    window: { GEPETTO_CONFIG: SMOKE_POISON_CONFIG },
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

test('AP-4c-1 smoke: access-client exports its client and errors and requires config as before', async () => {
  const mod = await smokeImport('../services/access-client.js');
  const { GepettoApiClient } = await smokeImport('../services/api-client.js');
  assert.deepEqual(Object.keys(mod), ['AccessClient', 'PendingOperationError', 'WorkspaceRootError']);
  for (const name of Object.keys(mod)) assertNoGlobal(name);
  await withPoisonedGlobals(async () => {
    assert.throws(() => new mod.AccessClient(), TypeError, 'no config still throws, and the window one is not read');
    const client = new mod.AccessClient({ config: { clientId: 'c', services: { access: { baseUrl: '/a' } } } });
    assert.ok(client instanceof GepettoApiClient, 'extends the imported base');
    assert.deepEqual([client.baseUrl, client.clientId], ['/a', 'c']);
    const urls = [];
    await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ status: 'success', pending_requests: [] }) };
    }, () => client.listPending(5));
    assert.deepEqual(urls, ['/a/ops/pending?limit=5']);
    const workspace = new mod.WorkspaceRootError({ status: 400, error: 'workspace_root_not_found', message: 'm' });
    assert.deepEqual([workspace.name, workspace.status, workspace.error, workspace.message],
      ['WorkspaceRootError', 400, 'workspace_root_not_found', 'm']);
    const pending = new mod.PendingOperationError({ status: 409, body: { outcome: 'x' } });
    assert.deepEqual([pending.name, pending.message, pending.body], ['PendingOperationError', 'HTTP 409', { outcome: 'x' }]);
  });
});

test('AP-4c-1 smoke: m2-client takes config as an option and keeps its defaults', async () => {
  const mod = await smokeImport('../services/m2-client.js');
  const { GepettoApiClient } = await smokeImport('../services/api-client.js');
  assert.deepEqual(Object.keys(mod), ['M2Client']);
  assertNoGlobal('M2Client');
  await withPoisonedGlobals(() => {
    const plain = new mod.M2Client();
    assert.ok(plain instanceof GepettoApiClient, 'extends the imported base');
    assert.deepEqual([plain.baseUrl, plain.clientId], ['/m2', 'gepetto_ui'], 'window.GEPETTO_CONFIG was read');
    const set = new mod.M2Client({ config: { clientId: 'c', services: { m2: { baseUrl: '/m' } } } });
    assert.deepEqual([set.baseUrl, set.clientId], ['/m', 'c']);
    assert.match(set._generateCorrelationId(), /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });
});

test('AP-4c-1 smoke: service-registry reads config only from its argument', async () => {
  const mod = await smokeImport('../services/service-registry.js');
  assert.deepEqual(Object.keys(mod), ['ServiceRegistry']);
  assertNoGlobal('ServiceRegistry');
  await withPoisonedGlobals(async () => {
    const config = {
      clientId: 'c',
      services: { router: { baseUrl: '/rb', primary: { baseUrl: '/r' } }, access: { baseUrl: '/a' } },
    };
    assert.equal(mod.ServiceRegistry.getRouterBaseUrl({ config }), '/rb');
    assert.equal(mod.ServiceRegistry.getAccessBaseUrl({ config }), '/a');
    assert.throws(() => mod.ServiceRegistry.getRouterBaseUrl(), TypeError, 'the window config was read');
    assert.throws(() => mod.ServiceRegistry.getAccessBaseUrl(), TypeError, 'the window config was read');
    const urls = [];
    await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ status: 'healthy' }) };
    }, async () => {
      assert.deepEqual(await mod.ServiceRegistry.routerHealth({ config }), { status: 'healthy' });
      assert.deepEqual(await mod.ServiceRegistry.accessHealth({ config }), { status: 'healthy' });
    });
    assert.deepEqual(urls, ['/r/api/health', '/a/health']);
  });
});

// --- BL-185 AP-4c-2: factories + entry, the served ESM graph -----------------
// The real modules, booted into the suite's tree DOM double (cvNode) with a
// fake host: its timers are recorded, never fired; its fetch answers by route.
const apUrl = (rel) => require('node:url').pathToFileURL(path.join(__dirname, '..', rel)).href;
const factoriesModule = import(apUrl('app/factories.js'));
const entryModule = import(apUrl('app/entry.js'));
const BOOT_CONFIG = Object.freeze({
  clientId: 'internal_0',
  uiBuild: 'build-1',
  services: { router: { primary: { baseUrl: '/router' } }, access: { baseUrl: '/access' }, m2: { baseUrl: '/m2' } },
});
const settle = async () => { for (let i = 0; i < 25; i += 1) await cvFlush(); };

function entryHost({ config = BOOT_CONFIG, storage } = {}) {
  const { doc } = cvDom();
  const body = cvNode(doc, 'body');
  const tabs = cvNode(doc, 'div');
  tabs.id = 'service-tabs';
  const content = cvNode(doc, 'div');
  content.id = 'service-content';
  body.appendChild(tabs);
  body.appendChild(content);
  const docListeners = new Map();
  Object.assign(doc, {
    body,
    visibilityState: 'visible',
    getElementById: (id) => cvFind(body, (n) => n.id === id)[0] || null,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (docListeners.has(type)) docListeners.get(type).delete(fn); },
  });
  let nextId = 1;
  const host = {
    document: doc,
    GEPETTO_CONFIG: config,
    localStorage: storage || bootStorage(),
    console: { log() {}, warn() {}, error() {} },
    navigator: {},
    confirm: () => false,
    intervals: new Map(),
    cleared: [],
    fetched: [],
    tabs,
    content,
    docListeners,
    configBody: 'window.GEPETTO_CONFIG = { uiBuild: "build-1" };',
    routes: {
      '/access/health': [200, { status: 'healthy' }],
      '/access/ops/clients': [200, { clients: [{ client_id: 'internal_2', display_name: 'Spark' }] }],
      '/router/api/profiles': [200, []],
      '/router/api/profiles/token': [200, { token: '' }],
      '/router/api/heavy/status': [200, { state: 'STOPPED' }],
      '/router/api/ollama/status': [200, { active: false }],
    },
    setInterval(fn, ms) { const id = nextId++; host.intervals.set(id, { fn, ms }); return id; },
    clearInterval(id) { host.cleared.push(id); host.intervals.delete(id); },
    setTimeout() { return nextId++; },
    clearTimeout() {},
    async fetch(url, init = {}) {
      const u = String(url);
      host.fetched.push([init.method || 'GET', u]);
      if (u.startsWith('config.js')) return { ok: true, status: 200, text: async () => host.configBody };
      const route = Object.keys(host.routes).find((prefix) => u === prefix || u.startsWith(`${prefix}?`));
      const [status, json] = route ? host.routes[route] : [200, {}];
      return { ok: status >= 200 && status < 300, status, headers: { get: () => null }, json: async () => json };
    },
    setVisible(visible) {
      doc.visibilityState = visible ? 'visible' : 'hidden';
      Array.from(docListeners.get('visibilitychange') || []).forEach((fn) => fn());
    },
  };
  return host;
}

test('AP-4c-2 factories: one instance per client, one store, built over those same clients', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = await factoriesModule;
  const { RuntimeStatusStore } = await import(apUrl('services/runtime-status-store.js'));
  const host = entryHost();
  const counts = {};
  const clientFactories = Object.fromEntries(Object.entries(f.createClientFactories()).map(([name, make]) => [
    name, (ctx) => { counts[name] = (counts[name] || 0) + 1; return make(ctx); },
  ]));
  const real = f.createStoreFactories({ storage: host.localStorage, isVisible: () => true, timers: host });
  let storeBuilds = 0;
  const app = createOsApp({
    root: host.content, config: BOOT_CONFIG, storage: host.localStorage, clientFactories,
    storeFactories: { runtimeStatusStore: (ctx) => { storeBuilds += 1; return real.runtimeStatusStore(ctx); } },
    makeCid: () => 'cid', slotId: f.CHAT_SLOT_ID,
  });
  assert.deepEqual(counts, { m2Client: 1, routerClient: 1, heavyClient: 1, runtimeClient: 1, accessClient: 1 });
  assert.equal(storeBuilds, 1);
  assert.ok(app.runtimeStore instanceof RuntimeStatusStore);
  assert.equal(app.runtimeStore._runtimeClient, app.services.runtimeClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._heavyClient, app.services.heavyClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._accessClient, app.services.accessClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._storage, host.localStorage);
  assert.equal(app.runtimeStore._timers, host);
  for (const client of Object.values(app.services)) assert.equal(client.clientId, 'internal_0', 'one shared config');
  assert.deepEqual([app.services.accessClient.baseUrl, app.services.m2Client.baseUrl, app.services.heavyClient.baseUrl],
    ['/access', '/m2', '/router']);
  app.dispose();
});

test('AP-4c-2 entry: boot renders the shell, mounts Chat and starts the one store exactly once; dispose stops it', async () => {
  const { bootWorkbench } = await entryModule;
  const f = await factoriesModule;
  const host = entryHost();
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    assert.ok(booted, 'boot returned the app');
    const { app } = booted;
    const calls = { hydrate: 0, startPolling: 0 };
    for (const name of Object.keys(calls)) {
      const original = app.runtimeStore[name].bind(app.runtimeStore);
      app.runtimeStore[name] = (...args) => { calls[name] += 1; return original(...args); };
    }
    await booted.ready;
    await settle();

    assert.deepEqual(host.tabs.children.map((t) => t.attributes['data-panel-id']), ['chat', 'governance', 'runtime-launch']);
    assert.deepEqual(host.tabs.children.map((t) => t.textContent), ['I2 Chat — Spark', 'Governance', 'RuntimeLaunch']);
    const wrappers = host.content.children.filter((c) => c.className === 'panel-wrapper');
    assert.deepEqual(wrappers.map((w) => w.style.display), ['', 'none', 'none'], 'only the active view shows');
    assert.ok(host.tabs.children[0].classList.contains('active'));
    assert.ok(wrappers[0].children.length > 0, 'the Chat view mounted into its wrapper');
    assert.equal(wrappers[1].children.length + wrappers[2].children.length, 0, 'nothing else mounted');

    assert.deepEqual(calls, { hydrate: 1, startPolling: 1 });
    const loops = Array.from(host.intervals.entries()).filter(([, t]) => t.ms === f.STORE_POLL_MS);
    assert.equal(loops.length, 1, 'one 2 s status loop');
    assert.equal(app.runtimeStore._pollTimer, loops[0][0]);
    assert.equal(f.startRuntimeStore(app.runtimeStore).started, false, 'a second start is refused');
    await settle();
    assert.deepEqual(calls, { hydrate: 1, startPolling: 1 });

    booted.dispose();
    assert.ok(host.cleared.includes(loops[0][0]), 'the loop was cleared');
    assert.equal(app.runtimeStore._pollTimer, null);
    await settle();
  });
});

test('AP-4c-2 canSend follows the store snapshot READY predicate', async () => {
  const f = await factoriesModule;
  assert.equal(f.isChatReady(null), false);
  assert.equal(f.isChatReady({ heavy: { state: 'READY' }, ollama: { active: false } }), true);
  assert.equal(f.isChatReady({ heavy: { state: 'STARTING' }, ollama: { active: true } }), false, 'an active Heavy lane decides');
  assert.equal(f.isChatReady({ heavy: { state: 'STOPPED' }, ollama: { active: true } }), true);
  assert.equal(f.isChatReady({ heavy: { state: 'UNKNOWN' }, ollama: { active: false } }), false);

  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const { app } = booted;
    const command = { message: 'hi', modelId: 'model-a', runtime: 'vllm' };
    assert.equal(await app.chatSession.beginSend(command), 'blocked');
    assert.equal(app.chatSession.getSnapshot().reason, 'not_ready');
    assert.equal(host.fetched.filter(([m, u]) => m === 'POST' && u === '/m2/execute').length, 0);
    app.runtimeStore._heavy = { ...app.runtimeStore._heavy, state: 'READY' };
    host.routes['/m2/execute'] = [200, { content: 'ok' }];
    assert.notEqual(await app.chatSession.beginSend(command), 'blocked');
    assert.equal(host.fetched.filter(([m, u]) => m === 'POST' && u === '/m2/execute').length, 1);
    booted.dispose();
    await settle();
  });
});

test('AP-4c-2 entry: a missing config or a refused factory shows a visible boot-failure line', async () => {
  const { bootWorkbench, BOOT_FAILED_TEXT } = await entryModule;
  const none = entryHost({ config: null });
  assert.equal(bootWorkbench({ host: none }), null);
  const line = none.content.children.find((c) => c.className === 'boot-error feedback-error');
  assert.ok(line, 'no failure line');
  assert.equal(line.attributes.role, 'alert');
  assert.ok(line.textContent.startsWith(`${BOOT_FAILED_TEXT}: config.js not loaded.`), line.textContent);
  assert.equal(none.tabs.children.length, 0, 'no shell without a config');

  const broken = entryHost({ config: { clientId: 'x', uiBuild: 'b' } });   // no services: AccessClient refuses
  await withFetch((url, init) => broken.fetch(url, init), async () => {
    assert.equal(bootWorkbench({ host: broken }), null);
  });
  const refused = broken.content.children.find((c) => c.className === 'boot-error feedback-error');
  assert.ok(refused, 'the factory refusal is not on the page');
  assert.match(refused.textContent, /could not start: .*access/);
});

test('AP-4c-2 entry: the build marker is read as text, latched, silent on failure, and shown page-wide', async () => {
  const { createBuildMarkerCheck, bootWorkbench, BUILD_STALE_TEXT } = await entryModule;
  let body = 'uiBuild: "b1"';
  let fetches = 0;
  let stale = 0;
  const check = createBuildMarkerCheck({
    running: 'b1',
    fetchText: async () => { fetches += 1; if (body instanceof Error) throw body; return body; },
    onStale: () => { stale += 1; },
  });
  assert.equal(await check(), false);
  body = new Error('offline');
  assert.equal(await check(), false, 'a failed fetch says nothing');
  body = 'no marker here';
  assert.equal(await check(), false, 'an older config.js says nothing');
  body = "uiBuild: 'b2'";
  assert.equal(await check(), true);
  assert.equal(stale, 1);
  const before = fetches;
  body = 'uiBuild: "b1"';
  assert.equal(await check(), true, 'latched');
  assert.equal(fetches, before, 'no re-check once stale');
  assert.equal(await createBuildMarkerCheck({ running: '', fetchText: async () => 'uiBuild: "x"', onStale() {} })(), false);

  const host = entryHost();
  const notices = () => host.content.children.filter((c) => c.className === 'rtl-build-notice');
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    host.setVisible(true);
    await settle();
    assert.equal(notices().length, 0, 'the same build: nothing');
    assert.ok(host.fetched.some(([, u]) => u.startsWith('config.js?_=')), 'config.js was not re-fetched');
    host.configBody = 'window.GEPETTO_CONFIG = { uiBuild: "build-2" };';
    host.setVisible(false);
    await settle();
    assert.equal(notices().length, 0, 'a hidden tab does not check');
    host.setVisible(true);
    await settle();
    assert.deepEqual(notices().map((n) => n.textContent), [BUILD_STALE_TEXT]);
    host.setVisible(true);
    await settle();
    assert.equal(notices().length, 1, 'shown once');
    booted.dispose();
    assert.equal((host.docListeners.get('visibilitychange') || new Set()).size, 0, 'dispose unregisters');
    await settle();
  });
});

test('AP-4c-2 session approve/deny errors carry the HTTP status (F185-18)', async () => {
  const { AccessClient } = await import(apUrl('services/access-client.js'));
  const client = new AccessClient({ config: BOOT_CONFIG });
  await withFetch(async (url) => ({
    ok: false, status: String(url).endsWith('/approve') ? 403 : 404,
    json: async () => ({ status: 'denied', error: 'nope' }),
  }), async () => {
    await assert.rejects(client.approveSessionRequest({ target_client_id: 'c' }),
      (e) => e.status === 403 && e.message === 'nope');
    await assert.rejects(client.denySessionRequest({ target_client_id: 'c' }),
      (e) => e.status === 404 && e.message === 'nope');
  });
});

test('AP-4c-2 index.html boots one module after config.js; the legacy entry is gone', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.deepEqual(html.match(/<script[^>]*>/g), ['<script src="config.js">', '<script type="module" src="js/app/entry.js">']);
  assert.ok(!/\son[a-z]+\s*=/i.test(html), 'an inline handler');
  for (const id of ['router-status', 'router-text', 'access-status', 'pending-badge', 'service-tabs', 'service-content']) {
    assert.ok(html.includes(`id="${id}"`), id);
  }
  for (const css of ['css/base.css', 'css/chat.css', 'css/runtime-launch.css', 'css/governance.css']) {
    assert.ok(html.includes(`href="${css}"`), css);
  }
  for (const gone of ['js/main.js', 'js/service-hub.js']) {
    assert.ok(!fs.existsSync(path.join(ui, gone)), `${gone} is still there`);
  }
});

// --- BL-185 AP-5a: app-owned status summary ---------------------------------
// The real module over a fake store, Access client, manual timers and the
// suite's tree DOM double; nothing fires unless the test ticks it.
const statusSummaryModule = import(apUrl('app/status-summary.js'));

function ssHeader(doc = cvDom().doc) {
  const header = cvNode(doc, 'header');
  const right = cvNode(doc, 'div');
  header.appendChild(right);
  const add = (id, className) => {
    const n = cvNode(doc, 'span');
    n.id = id;
    n.className = className;
    right.appendChild(n);
    return n;
  };
  const router = add('router-status', 'status-dot loading');
  const access = add('access-status', 'status-dot loading');
  const badge = add('pending-badge', 'pending-badge');
  badge.textContent = '0';
  badge.style.display = 'none';
  header.querySelector = (sel) => cvFind(header, (n) => `#${n.id}` === sel)[0] || null;
  return { header, router, access, badge };
}

function ssStore(snapshot) {
  const listeners = new Set();
  let snap = snapshot;
  return {
    listeners,
    getSnapshot: () => snap,
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    set(next) { snap = { ...snap, ...next }; Array.from(listeners).forEach((fn) => fn(snap)); },
  };
}

const ssWrites = (n, count = n) => ({
  status: 'success', count, pending_requests: Array.from({ length: n }, (_, i) => ({ request_id: `w${i}` })),
});
const ssSessions = (n) => ({ requests: Array.from({ length: n }, (_, i) => ({ request_id: `s${i}` })) });

function ssAccess() {
  const a = {
    healthCalls: 0, lists: [], sessionCalls: 0,
    healthResult: () => Promise.resolve({ status: 'healthy' }),
    writeResult: () => Promise.resolve(ssWrites(0)),
    sessionResult: () => Promise.resolve(ssSessions(0)),
    health() { a.healthCalls += 1; return a.healthResult(); },
    listPending(limit) { a.lists.push(limit); return a.writeResult(); },
    getSessionRequests() { a.sessionCalls += 1; return a.sessionResult(); },
  };
  return a;
}

function ssPlatform() {
  const t = cvTimers();
  let visible = true;
  const vis = new Set();
  t.platform.isVisible = () => visible;
  t.platform.onVisibilityChange = (fn) => { vis.add(fn); return () => vis.delete(fn); };
  t.vis = vis;
  t.setVisible = (v) => { visible = v; Array.from(vis).forEach((fn) => fn(v)); };
  return t;
}

const SS_LIVE_READY = Object.freeze({ statusQuality: 'LIVE', heavy: { state: 'READY' }, ollama: { active: false } });

async function ssFixture({ snapshot = SS_LIVE_READY, onOpenPending } = {}) {
  const mod = await statusSummaryModule;
  const h = ssHeader();
  const store = ssStore(snapshot);
  const access = ssAccess();
  const timers = ssPlatform();
  const summary = mod.createStatusSummary({
    runtimeStore: store, accessClient: access, platform: timers.platform, config: {}, onOpenPending,
  });
  return { mod, ...h, accessDot: h.access, store, access, timers, summary };
}

test('AP-5a dots follow the one store snapshot: Router from statusQuality, runtime from the READY predicate', async () => {
  const f = await ssFixture({ snapshot: { statusQuality: 'INIT', heavy: { state: 'STOPPED' }, ollama: { active: false } } });
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.store.listeners.size, 1, 'one store subscription');
  assert.equal(f.router.className, 'status-dot loading');
  assert.equal(f.header.attributes['data-runtime-state'], 'loading');

  f.store.set({ statusQuality: 'LIVE', heavy: { state: 'READY' } });
  assert.equal(f.router.className, 'status-dot online');
  assert.equal(f.router.attributes['data-state'], 'online');
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'online', reason: 'Heavy READY' });
  assert.equal(f.header.attributes['data-runtime-state'], 'online');

  f.store.set({ heavy: { state: 'STARTING' } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'loading', reason: 'Heavy STARTING' });
  f.store.set({ heavy: { state: 'STOPPED' }, ollama: { active: true } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'online', reason: 'Ollama active' });
  f.store.set({ ollama: { active: false } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'offline', reason: 'no runtime is active' });

  f.store.set({ statusQuality: 'UNKNOWN_STATUS_STALE', heavy: { state: 'READY' } });
  assert.equal(f.router.className, 'status-dot offline');
  assert.match(f.router.attributes['data-reason'], /Router/);
  assert.match(f.router.title, /^Router: offline — /);
  assert.equal(f.summary.getSnapshot().runtime.state, 'offline', 'a stale snapshot is never a READY runtime');
  f.summary.dispose();
});

test('AP-5a Access dot: first read at mount, online only on a successful read, errors give offline + reason', async () => {
  const f = await ssFixture();
  assert.equal(f.summary.accessStatus.get(), null, 'nothing known before mount');
  const events = [];
  f.summary.accessStatus.subscribe((v) => events.push(v));
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.access.healthCalls, 1);
  assert.equal(f.accessDot.className, 'status-dot online');
  assert.equal(f.summary.accessStatus.get(), 'online');

  f.access.healthResult = () => Promise.reject(new Error('Access service health check failed'));
  f.timers.tick(30000);
  await settle();
  assert.equal(f.accessDot.className, 'status-dot offline');
  assert.equal(f.accessDot.attributes['data-reason'], 'Access service health check failed');
  assert.match(f.accessDot.title, /Access: offline — Access service health check failed/);
  assert.equal(f.summary.accessStatus.get(), 'offline');

  f.access.healthResult = () => Promise.resolve({ status: 'unhealthy' });
  f.timers.tick(30000);
  await settle();
  assert.equal(f.accessDot.attributes['data-reason'], 'Access reports unhealthy');
  assert.deepEqual(events, ['online', 'offline'], 'one event per change');
  f.summary.dispose();

  const g = await ssFixture();
  g.access.healthResult = () => new Promise(() => {});
  g.summary.mount(g.header);
  await settle();
  assert.equal(g.summary.accessStatus.get(), null, 'an unanswered read is not online');
  assert.equal(g.accessDot.className, 'status-dot loading');
  g.summary.dispose();
});

test('AP-5a cadences: Access every 30 s, badge every 10 s, one interval each, single-flight', async () => {
  const f = await ssFixture();
  f.summary.mount(f.header);
  f.summary.mount(f.header);
  await settle();
  assert.deepEqual(f.timers.periods(), [f.mod.PENDING_BADGE_POLL_MS, f.mod.ACCESS_HEALTH_POLL_MS]);
  assert.deepEqual([f.mod.PENDING_BADGE_POLL_MS, f.mod.ACCESS_HEALTH_POLL_MS], [10000, 30000]);
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 1, 1], 'both read at mount');
  f.timers.tick(10000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 2, 2]);
  f.timers.tick(30000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length], [2, 2]);

  f.access.writeResult = () => new Promise(() => {});
  f.timers.tick(10000);
  f.timers.tick(10000);
  await settle();
  assert.equal(f.access.lists.length, 3, 'no second badge read while one is in flight');
  f.summary.dispose();
});

test('AP-5a badge: classified write list + sessions; count, N+ or ?, hidden only when both are complete and zero', async () => {
  const { pendingBadgeFrom } = await statusSummaryModule;
  const f = await ssFixture();
  f.access.writeResult = () => new Promise(() => {});
  f.summary.mount(f.header);
  await settle();
  assert.deepEqual([f.badge.textContent, f.badge.style.display], ['?', 'inline'], 'before any read: unknown, never 0');

  f.summary.dispose();

  const read = async (write, session) => {
    const g = await ssFixture();
    g.access.writeResult = write;
    g.access.sessionResult = session;
    g.summary.mount(g.header);
    await settle();
    const out = [g.badge.textContent, g.badge.style.display, g.badge.attributes['data-completeness']];
    assert.deepEqual(g.access.lists, [100], 'the write list is read at PENDING_WRITE_LIMIT');
    g.summary.dispose();
    return out;
  };
  const ok = (v) => () => Promise.resolve(v);
  const fail = () => Promise.reject(new Error('HTTP 503'));
  assert.equal((await read(ok(ssWrites(0)), ok(ssSessions(0))))[1], 'none', 'zero and complete: hidden');
  assert.deepEqual(await read(ok(ssWrites(99)), ok(ssSessions(0))), ['99', 'inline', 'complete']);
  assert.deepEqual(await read(ok(ssWrites(100)), ok(ssSessions(0))), ['100+', 'inline', 'possibly_truncated']);
  assert.deepEqual(await read(ok(ssWrites(100)), ok(ssSessions(2))), ['102+', 'inline', 'possibly_truncated']);
  assert.deepEqual(await read(ok(ssWrites(0)), ok(ssSessions(2))), ['2', 'inline', 'complete'], 'sessions only');
  assert.deepEqual(await read(fail, ok(ssSessions(2))), ['?', 'inline', 'unknown'], 'write list unreadable');
  assert.deepEqual(await read(ok(ssWrites(3)), fail), ['3+', 'inline', 'possibly_truncated'], 'sessions unreadable');
  assert.deepEqual(await read(ok(ssWrites(0)), fail), ['0+', 'inline', 'possibly_truncated'], 'never a bare 0');
  assert.deepEqual(await read(ok(ssWrites(0, 5)), ok(ssSessions(0))), ['?', 'inline', 'unknown'], 'count mismatch');
  assert.deepEqual(await read(fail, fail), ['?', 'inline', 'unknown']);
  assert.deepEqual(pendingBadgeFrom(null, false, 0), { completeness: 'unknown', text: '?', hidden: false });
});

test('AP-5a hidden tab: ticks skip every read but keep the cadence; visible reads at once', async () => {
  const f = await ssFixture();
  f.summary.mount(f.header);
  await settle();
  f.timers.setVisible(false);
  f.timers.tick(10000);
  f.timers.tick(30000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 1, 1], 'no reads while hidden');
  assert.deepEqual(f.timers.periods(), [10000, 30000], 'the cadence stays');
  f.timers.setVisible(true);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [2, 2, 2], 'visible: immediate read');
  f.summary.dispose();

  const g = await ssFixture();
  g.timers.setVisible(false);
  g.summary.mount(g.header);
  await settle();
  assert.deepEqual([g.access.healthCalls, g.access.lists.length], [0, 0], 'a hidden mount reads nothing');
  g.summary.dispose();
});

test('AP-5a dispose stops both timers, the store and visibility subscriptions, and ignores late answers', async () => {
  const opened = [];
  const f = await ssFixture({ onOpenPending: () => opened.push('governance') });
  f.summary.mount(f.header);
  await settle();
  f.badge.dispatch('click');
  assert.deepEqual(opened, ['governance'], 'the badge opens Governance');
  assert.equal(f.badge.style.cursor, 'pointer');

  let answer;
  f.access.healthResult = () => new Promise((resolve, reject) => { answer = reject; });
  f.timers.tick(30000);
  const seen = [];
  f.summary.subscribe((s) => seen.push(s));
  f.summary.dispose();
  f.summary.dispose();
  assert.equal(f.timers.timers.size, 0, 'both intervals cleared');
  assert.equal(f.store.listeners.size, 0);
  assert.equal(f.timers.vis.size, 0);
  assert.equal(f.badge.listenerCount('click'), 0);
  answer(new Error('late'));
  f.store.set({ statusQuality: 'UNKNOWN_STATUS_STALE' });
  await settle();
  assert.equal(f.accessDot.className, 'status-dot online', 'a late answer paints nothing');
  assert.equal(f.router.className, 'status-dot online');
  assert.deepEqual(seen, []);
});

test('AP-5a entry: one summary mounted into the header; Governance reads its live Access status', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const h = ssHeader(host.document);
  host.document.body.appendChild(h.header);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? h.header : null);
  host.routes['/access/health'] = [503, {}];
  host.routes['/access/ops/pending'] = [200, ssWrites(0)];
  host.routes['/access/ops/sessions/requests'] = [200, ssSessions(1)];
  const count = (u) => host.fetched.filter(([, x]) => x === u).length;
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    assert.ok(booted.statusSummary, 'the summary is exposed');
    assert.equal(count('/access/health'), 1, 'one read at mount, no separate boot probe');
    const every = (ms) => Array.from(host.intervals.values()).filter((t) => t.ms === ms);
    assert.equal(every(30000).length, 1, 'one Access cadence');
    assert.equal(every(10000).length, 1, 'one badge cadence');
    assert.equal(h.router.className, 'status-dot online', 'heavy/status answered through the Router');
    assert.equal(h.access.className, 'status-dot offline');
    assert.deepEqual([h.badge.textContent, h.badge.style.display], ['1', 'inline']);
    assert.equal(count('/access/ops/pending?limit=100'), 1, 'the badge reads at the server cap');

    host.routes['/access/health'] = [200, { status: 'healthy' }];
    every(30000)[0].fn();
    await settle();
    assert.equal(h.access.className, 'status-dot online');
    const before = count('/access/ops/pending?limit=100');
    await booted.app.navigation.navigate('governance');
    await settle();
    assert.ok(count('/access/ops/pending?limit=100') > before, 'Governance saw Access online and read its list');

    h.badge.dispatch('click');
    booted.dispose();
    assert.equal(every(30000).length + every(10000).length, 0, 'dispose stopped both summary timers');
    await settle();
  });
});
