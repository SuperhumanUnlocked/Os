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
    RuntimeClient: class {},
    // BL-152 AP-4 WO-4c: the confirmation seam. Overridden per test; the
    // default declines, so a suite that forgets to answer cannot fire a
    // bundle deploy at a device.
    confirm: () => false,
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
    // BL-152 AP-4: the per-profile deploy axis the live repaint writes into.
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

// --- BL-084 AP-3: a pending Move must show BOTH endpoints before approval ---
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

// --- BL-084 AP-3 (PL R8): Preview shows the STAGED CHANGE, never the file ---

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
// BL-152 AP-4 — deploy truth: shown, gating Start, tolerant of an old Router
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

for (const [state, code, action] of [
  ['UNVERIFIED', 'AGENT_UNREACHABLE', /device/i],
  ['UNVERIFIED', 'AGENT_TOO_OLD', /update the device agent/i],
  ['UNVERIFIED', 'CLIENT_UNBOUND', /bind the client/i],
  ['UNVERIFIED', 'REVISION_NOT_REPORTED', /redeploy/i],
  ['UNVERIFIED', 'AGENT_INVENTORY_INCOMPLETE', /inspect the device specs/i],
  ['NOT_DEPLOYED', 'PROFILE_ABSENT_ON_DEVICE', /redeploy/i],
  ['STALE', 'REVISION_MISMATCH', /redeploy/i],
]) {
  test(`BL152 ${state}/${code} refuses Start and names its own next action`, () => {
    const f = deployFixture({ deploy_state: state, deploy_reason: { code } });
    f.paint();
    assert.match(f.axis(), new RegExp(state));
    assert.match(f.axis(), new RegExp(code));
    assert.match(f.axis(), action);
    // MUST 3: can_start is TRUE here. Only the deploy axis refuses.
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
  // MUST 4. The Router answers a deploy refusal with a DICT detail; the client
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
// BL-152 AP-4 WO-4c — the client-bundle redeploy control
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
  f.launch.showFeedback = (slot, rt, level, text) => { f.said = { slot, level, text }; };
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

for (const [status, legStatus, level, expected] of [
  ['SYNCED', 'ACTIVATED', 'info', /Bundle activated/],
  ['UNCHANGED', 'UNCHANGED', 'info', /already held this bundle/],
  ['DEGRADED', 'UNBOUND', 'warning', /no deployment binding/],
  ['DEGRADED', 'NOT_STATE_ROOT_REGISTRY', 'warning', /not the Registry of the active state root/],
  ['DEGRADED', 'DEPLOY_IN_PROGRESS', 'warning', /Another deploy already holds this device/],
  ['DEGRADED', 'UNREACHABLE', 'warning', /did not answer/],
  ['ACTIVATION_UNVERIFIED', 'ACTIVATION_UNVERIFIED', 'warning', /could not be confirmed/],
  ['FAILED', 'ROLLBACK_FAILED', 'warning', /rollback failed/],
]) {
  test(`BL152 outcome ${status}/${legStatus} renders from the closed values`, async () => {
    const f = redeployFixture();
    f.response = converged(status, legStatus);
    await f.launch.handleRedeploy('internal_2');

    assert.equal(f.said.level, level);
    assert.match(f.said.text, expected);
    // Both closed values are quoted verbatim, so an operator can carry them.
    assert.match(f.said.text, new RegExp(legStatus));
    assert.match(f.said.text, new RegExp(status));
    // MUST 6: exactly one listing reload per completed outcome.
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
  assert.match(f.said.text, /REFUSED/);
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
  // MUST 5. Every Router before AP-3B-2c 404s here — which is the one serving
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
// BL-152 AP-4 WO-4d — the redeploy control signals when it is needed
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
  // MUST 5. The classification is a property of the code and lives in the ONE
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

for (const code of [
  'PROFILE_ABSENT_ON_DEVICE', 'REVISION_MISMATCH', 'REVISION_NOT_REPORTED',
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
  // MUST 1. The count is the thing an operator reads at a glance; the names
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
    // MUST 3. These are real problems whose remedy is elsewhere. An attention
    // badge on this control would send the operator to press a button that
    // changes nothing about any of them.
    const f = signalFixture(withReason('UNVERIFIED', code));
    f.paint();
    assert.equal(f.signal().state, 'neutral');
    assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
    assert.equal(f.button().title, f.launch.REDEPLOY_BASE_TITLE);
    assert.equal(f.button().disabled, false);
  });
}

test('BL152 a NOT_GENERATABLE row blocks, names the row and its field', () => {
  // MUST 2. The reconciler ships all-or-nothing, so this redeploy WOULD be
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

test('BL152 all deployed is neutral, and the control stays usable', () => {
  // MUST 4. Redeploy is idempotent; an operator may always ask, they just are
  // not being told to.
  const f = signalFixture(
    withReason('DEPLOYED', 'REVISION_MATCHES'),
    withReason('DEPLOYED', 'REVISION_MATCHES'),
  );
  f.paint();
  assert.equal(f.signal().state, 'neutral');
  assert.equal(f.button().title, f.launch.REDEPLOY_BASE_TITLE);
  assert.equal(f.button().disabled, false);
});

test('BL152 an older Router is neutral with no hint at all', () => {
  // MUST 6. No `deploy_state` key anywhere — which is every Router until the
  // maintenance window. The control renders exactly as WO-4c left it.
  const f = signalFixture({}, {});
  f.paint();
  assert.equal(f.signal().state, 'neutral');
  assert.equal(f.signal().hint, '');
  assert.equal(f.button().className, 'btn-redeploy');
  assert.equal(f.button().title, f.launch.REDEPLOY_BASE_TITLE);
});

test('BL152 an unrecognised reason code is never signalled on', () => {
  // The control claims to know the remedy; for a code the UI has never seen it
  // does not. The deploy axis still shows the code verbatim (WO-4b).
  const f = signalFixture(withReason('UNVERIFIED', 'SOMETHING_NEW'));
  f.paint();
  assert.equal(f.signal().state, 'neutral');
  assert.doesNotMatch(f.button().className, /btn-redeploy-needed/);
});

test('BL152 the signal follows the profile lane, with no timer', () => {
  // MUST 7. Every path that replaces the lane — Refresh, a redeploy outcome,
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
  assert.equal(f.button().title, f.launch.REDEPLOY_BASE_TITLE);
  assert.equal(f.intervals.size, before, 'the signal armed a timer');
});

test('BL152 the need is visible with the accordion collapsed', () => {
  // MUST 1. The button row is a sibling of <details>, so it stays on screen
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
