// The Os Guard view (BL-192 AP-7): its Observer client, mapping, read loop
// and port contract.
//
// Runtime: Node's built-in test runner + assert. No npm, no package.json, no
// build. Run from the repo root:
//
//   node --test Gepetto/EC/ui/js/panels/guards-view.test.js

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

const ui = path.join(__dirname, '..', '..');
const load = (rel) => import(pathToFileURL(path.join(ui, 'js', rel)).href);
const clientModule = load('services/observer-client.js');
const modelModule = load('views/guards/guards-model.js');
const pollerModule = load('views/guards/guards-poller.js');
const viewModule = load('views/guards/guards-view.js');

const PAGE = { hostname: '127.0.0.1', port: '18080', origin: 'http://127.0.0.1:18080' };
const settle = () => new Promise((resolve) => setImmediate(resolve));

function health(overrides = {}) {
  return {
    service: 'epoptis-observer', instance: 'lane-1', start_id: '1-1', origin: PAGE.origin,
    readiness: 'READY', recovery: 'NORMAL', pause: null, roots: ['production', 'lane_1', 'lane_2'],
    collector: { active: false, queued: 0, waiting: 0 }, generation: 7, ...overrides,
  };
}

/** A fetch that answers from `routes` (path -> fn(url, init) -> {status, body} | throws). */
function fakeFetch(routes) {
  const calls = [];
  const fetch = async (url, init) => {
    calls.push({ url, init });
    const route = new URL(url).pathname;
    const answer = routes[route] ? routes[route](url, init) : { status: 404, body: { error: 'path' } };
    if (answer instanceof Error) throw answer;
    return { status: answer.status, json: async () => answer.body };
  };
  return { fetch, calls };
}

// --- handshake -------------------------------------------------------------------

test('handshake: the page accepts an Observer only when it echoes the fresh nonce and names this page as its origin', async () => {
  const { ObserverClient, LIVENESS, CAUSES } = await clientModule;
  const echo = (patch = {}) => (url, init) => ({
    status: 200, body: health({ nonce: init.headers['X-Epoptis-Nonce'], ...patch }),
  });
  // (case, page location, /health route, state, cause)
  const table = [
    ['ready', PAGE, echo(), LIVENESS.READY, null],
    ['paused', PAGE, echo({ readiness: 'PAUSED' }), LIVENESS.PAUSED, null],
    ['not loaded', PAGE, echo({ readiness: 'NOT_LOADED' }), LIVENESS.NOT_LOADED, null],
    ['nonce not echoed', PAGE, () => ({ status: 200, body: health({ nonce: 'stale' }) }), LIVENESS.UNAVAILABLE, CAUSES.WRONG_PAIRING],
    ['another origin', PAGE, echo({ origin: 'http://127.0.0.1:28080' }), LIVENESS.UNAVAILABLE, CAUSES.WRONG_PAIRING],
    ['origin refused (403)', PAGE, () => ({ status: 403, body: { error: 'origin' } }), LIVENESS.UNAVAILABLE, CAUSES.WRONG_PAIRING],
    ['no answer', PAGE, () => new Error('connection refused'), LIVENESS.UNAVAILABLE, CAUSES.NO_ANSWER],
    ['not the health document', PAGE, () => ({ status: 200, body: { hello: 1 } }), LIVENESS.UNAVAILABLE, CAUSES.WRONG_PAIRING],
    ['page opened as localhost', { hostname: 'localhost', port: '18080', origin: 'http://localhost:18080' }, echo(),
      LIVENESS.UNAVAILABLE, CAUSES.LOCALHOST],
  ];
  for (const [name, location, route, state, cause] of table) {
    const { fetch, calls } = fakeFetch({ '/health': route });
    let n = 0;
    const client = new ObserverClient({ location, fetch, now: () => 1000, nonce: () => `nonce-${(n += 1)}` });
    const verdict = await client.health();
    assert.equal(verdict.state, state, name);
    assert.equal(verdict.cause, cause, name);
    assert.equal(verdict.checkedAt, 1000, `${name}: always a check time`);
    assert.equal(verdict.health === null, state === LIVENESS.UNAVAILABLE, `${name}: no body from a refused Observer`);
    if (location.hostname === 'localhost') {
      assert.equal(calls.length, 0, `${name}: nothing is asked`);
      continue;
    }
    const [{ url, init }] = calls;
    assert.match(url, /^http:\/\/127\.0\.0\.1:18900\/health\?_=1000$/, `${name}: port + 820 on 127.0.0.1, cache buster _`);
    assert.equal(init.method, 'GET', name);
    assert.deepEqual(Object.keys(init.headers), ['X-Epoptis-Nonce'], `${name}: the nonce is the only header`);
    assert.equal(init.credentials, 'omit', name);
  }
  // A fresh nonce on every check: the second answer must echo the second nonce.
  const seen = [];
  const { fetch } = fakeFetch({ '/health': (url, init) => { seen.push(init.headers['X-Epoptis-Nonce']); return { status: 200, body: health({ nonce: seen[0] }) }; } });
  let k = 0;
  const client = new ObserverClient({ location: PAGE, fetch, nonce: () => `n${(k += 1)}` });
  assert.equal((await client.health()).state, LIVENESS.READY);
  assert.equal((await client.health()).cause, CAUSES.WRONG_PAIRING, 'a replayed answer is not accepted');
  assert.notEqual(seen[0], seen[1]);
});

test('handshake: the Observer base is the page port + the offset on 127.0.0.1, or a cause', async () => {
  const { observerBase, CAUSES, OBSERVER_PORT_OFFSET } = await clientModule;
  for (const [location, base, cause] of [
    [PAGE, 'http://127.0.0.1:18900', null],
    [{ hostname: '127.0.0.1', port: '8080' }, `http://127.0.0.1:${8080 + OBSERVER_PORT_OFFSET}`, null],
    [{ hostname: 'localhost', port: '18080' }, null, CAUSES.LOCALHOST],
    [{ hostname: '127.0.0.1', port: '' }, null, CAUSES.NO_PORT],
  ]) {
    assert.deepEqual(observerBase(location), { base, cause }, JSON.stringify(location));
  }
});

// MUST 6: one constant in the UI, held equal to the Observer's port contract.
test('port contract: the UI offset equals OS_PORT_OFFSET of the Observer', async () => {
  const { OBSERVER_PORT_OFFSET } = await clientModule;
  const rust = fs.readFileSync(path.join(ui, '..', '..', 'Epoptis', 'observer', 'src', 'port_contract.rs'), 'utf8');
  const found = /pub const OS_PORT_OFFSET: u16 = (\d+);/.exec(rust);
  assert.ok(found, 'port_contract.rs declares OS_PORT_OFFSET');
  assert.equal(OBSERVER_PORT_OFFSET, Number(found[1]));
});

// --- mapping ---------------------------------------------------------------------

const fact = (v, at = '2026-11-23T09:00:00.000Z') => ({ value: v, source: { kind: 'LOCAL_INSPECTION', reference: 'x' }, as_of: at });

function subject(guard, env, extra = {}) {
  return {
    physical_id: env, host_id: 'MAINHOST', guard, applicability: 'APPLICABLE', historical: false,
    freshness: 'FRESH', activity: 'IDLE', last_success_at: '2026-11-23T09:00:00.000Z', conformity: 'CONFORMS',
    world_checks: null, rows: [], ...extra,
  };
}

const check = (name, verdict, detail = `${name} says ${verdict}`) => ({ check: name, verdict, observation_status: 'ok', detail });

function currentDoc() {
  return {
    schema_version: 4,
    subjects: [
      subject('host', 'host', {
        rows: [{
          row_id: 'uv', kind: 'TOOL', name: 'uv', location: 'C:\\uv', installed: fact('0.9.1'), declared: null,
          latest: fact('0.9.2'), state: 'OBSERVED', comparison_upstream: 'behind', reason: null,
          per_root: [
            { root: 'lane_1', declared: fact('0.9.1'), comparison_declared: 'conforms', state: 'CONFORMS', as_of: '2026-11-23T08:00:00.000Z' },
            { root: 'production', declared: fact('0.8.0'), comparison_declared: 'violates', state: 'DRIFT', as_of: '2026-11-23T07:00:00.000Z' },
          ],
        }],
      }),
      subject('uv-world-root', 'lane_1', {
        world_checks: {
          lock_currency: check('lock-currency', 'conforms'),
          environment: check('environment', 'violates', '2 packages extraneous'),
          interpreter_conformity: check('interpreter-conformity', 'unknown'),
        },
        rows: [
          { row_id: 'uv-world-root/fastapi', kind: 'PACKAGE', name: 'fastapi', location: null, installed: fact('1.0'),
            declared: fact('>=1'), latest: fact('1.1'), state: 'OBSERVED', comparison_upstream: 'behind', reason: null },
        ],
      }),
      subject('caddy', 'lane_1', {
        rows: [{ row_id: 'caddy', kind: 'TOOL', name: 'caddy', location: null, installed: fact('2.10'), declared: null,
          latest: fact('2.10'), state: 'NOT_DECLARED', comparison_upstream: 'equal', reason: null }],
      }),
      subject('uv-world-assessment', 'lane_2', { historical: true, freshness: 'STALE', conformity: 'UNKNOWN',
        rows: [{ row_id: 'a/x', kind: 'PACKAGE', name: 'x', location: null, installed: fact('1'), declared: fact('1'),
          latest: fact('1'), state: 'OBSERVED', comparison_upstream: 'equal', reason: null }] }),
      subject('cargo-world-seed', 'lane_2', { applicability: 'NOT_APPLICABLE', rows: [] }),
      subject('tunnel-client', 'production', { activity: 'QUEUED',
        rows: [{ row_id: 't', kind: 'TOOL', name: 'tunnel-client', location: null, installed: fact('1'), declared: fact('1'),
          latest: fact('1'), state: 'CONFORMS', comparison_upstream: 'equal', reason: null }] }),
    ],
  };
}

test('mapping: rows per environment: world checks as rows, host rows through that root\'s per_root verdict, historical as not current', async () => {
  const m = await modelModule;
  const lane1 = m.environmentRows(currentDoc(), 'lane_1');
  const byDep = Object.fromEntries(lane1.map((r) => [r.dependency, r]));
  // (dependency, world, status, declared, stale, detail)
  for (const [dep, world, status, declared, detail] of [
    ['lock-currency', 'uv-world-root', 'CONFORM', '', 'lock-currency says conforms'],
    ['environment', 'uv-world-root', 'DEVIATION', '', '2 packages extraneous'],
    ['interpreter-conformity', 'uv-world-root', 'UNKNOWN', '', 'interpreter-conformity says unknown'],
    ['fastapi', 'uv-world-root', 'OBSERVED', '>=1', ''],
    ['caddy', 'caddy', 'NOT_DECLARED', '', ''],
    ['uv', 'host', 'CONFORM', '0.9.1', ''],
  ]) {
    const row = byDep[dep];
    assert.ok(row, dep);
    assert.deepEqual([row.world, row.status, row.declared, row.detail], [world, status, declared, detail], dep);
  }
  assert.equal(byDep['lock-currency'].kind, 'CHECK');
  assert.equal(byDep.uv.lastSuccess, '2026-11-23T08:00:00.000Z', 'the host row\'s time is its root\'s');
  assert.equal(lane1.length, 6);
  const prod = m.environmentRows(currentDoc(), 'production');
  assert.deepEqual(prod.find((r) => r.dependency === 'uv').status, 'DEVIATION', 'the same host row, production\'s verdict');
  assert.equal(prod.find((r) => r.dependency === 'tunnel-client').busy, true);
  const lane2 = m.environmentRows(currentDoc(), 'lane_2');
  assert.deepEqual(lane2.map((r) => [r.dependency, r.status, r.stale]),
    [['x', 'OBSERVED', true], ['cargo-world-seed', 'NOT_APPLICABLE', false]], 'no host row without that root\'s verdict');
});

test('mapping: all environments list a host row once with its per-root verdicts; combined lanes list each lane', async () => {
  const m = await modelModule;
  const roots = ['production', 'lane_1', 'lane_2'];
  const all = m.scopeRows(currentDoc(), m.SCOPE_ALL, roots);
  const hostRows = all.filter((r) => r.world === 'host');
  assert.equal(hostRows.length, 1);
  assert.deepEqual(hostRows[0].perRoot.map((p) => [p.env, p.status]), [['lane_1', 'CONFORM'], ['production', 'DEVIATION']]);
  assert.equal(hostRows[0].status, 'DEVIATION', 'its own status is the worst');
  assert.equal(hostRows[0].declared, '0.9.1, 0.8.0');
  const dev = m.scopeRows(currentDoc(), m.SCOPE_DEVELOPMENT, roots);
  assert.deepEqual(Array.from(new Set(dev.map((r) => r.env))), ['lane_1', 'lane_2']);
  assert.equal(dev.filter((r) => r.world === 'host').length, 1, 'one host row per lane that has a verdict');
});

test('mapping: "Show Deviations" lists DRIFT, UNKNOWN and STALE; "Show All" everything; filters narrow', async () => {
  const m = await modelModule;
  const rows = m.scopeRows(currentDoc(), m.SCOPE_ALL, ['production', 'lane_1', 'lane_2']);
  const deps = (filters) => m.filterRows(rows, filters).map((r) => r.dependency).sort();
  // (case, filters, dependencies shown)
  for (const [name, filters, shown] of [
    ['deviations (default)', {}, ['environment', 'interpreter-conformity', 'uv', 'x']],
    ['all', { show: 'all' }, rows.map((r) => r.dependency).sort()],
    ['world', { show: 'all', world: 'caddy' }, ['caddy']],
    ['status stale', { show: 'all', status: 'STALE' }, ['x']],
    ['status conform', { show: 'all', status: 'CONFORM' }, ['lock-currency', 'tunnel-client']],
    ['name text', { show: 'all', text: 'FAST' }, ['fastapi']],
    ['update available', { show: 'all', update: true }, ['fastapi', 'uv']],
  ]) {
    assert.deepEqual(deps(filters), shown, name);
  }
  for (const key of ['CONFORM', 'NOT_DECLARED', 'NOT_APPLICABLE', 'OBSERVED']) {
    assert.equal(m.isDeviationRow({ status: key, stale: false }), false, `${key} is no deviation`);
  }
});

test('mapping: environment cards and the Development rollup (DRIFT > UNKNOWN > CONFORMS > NOT_DECLARED)', async () => {
  const m = await modelModule;
  const schedule = { entries: [
    { guard_id: 'caddy', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
    { guard_id: 'uv-world-root', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
    { guard_id: 'uv-world-root', physical_environment_id: 'lane_2', cadence: 'No', next_due: null },
  ] };
  const batch = { active: true, queued: [{ guard: 'uv-world-root', physical_id: 'lane_2' }], waiting: [] };
  const sum = (env) => m.environmentSummary(currentDoc(), batch, schedule, env, (iso) => iso);
  const lane1 = sum('lane_1');
  assert.deepEqual([lane1.worst, lane1.deviations, lane1.unknown, lane1.stale, lane1.busy],
    ['DRIFT', 1, 1, 0, false]);
  assert.equal(lane1.schedule, 'Daily, next due 2026-11-24T03:00:00.000Z');
  const lane2 = sum('lane_2');
  assert.deepEqual([lane2.worst, lane2.stale, lane2.busy, lane2.schedule], ['NOT_DECLARED', 1, true, 'No schedule']);
  assert.equal(sum('production').busy, true, 'a QUEUED subject is busy');
  // (case, lane worsts, rollup)
  for (const [name, worsts, worst] of [
    ['drift wins', ['CONFORMS', 'DRIFT'], 'DRIFT'],
    ['unknown over conform', ['UNKNOWN', 'CONFORMS'], 'UNKNOWN'],
    ['conform over not declared', ['NOT_DECLARED', 'CONFORMS'], 'CONFORMS'],
    ['not declared only', ['NOT_DECLARED', 'NOT_DECLARED'], 'NOT_DECLARED'],
  ]) {
    const rollup = m.developmentRollup(worsts.map((w, i) => ({ env: `lane_${i + 1}`, worst: w, stale: 0, busy: false })));
    assert.equal(rollup.worst, worst, name);
  }
  const rollup = m.developmentRollup([lane1, lane2]);
  assert.deepEqual([rollup.worst, rollup.stale, rollup.busy, rollup.lanes], ['DRIFT', true, true, ['lane_1', 'lane_2']]);
  assert.ok(!('deviations' in rollup), 'Development carries no facts of its own');
});

test('schedule text: one cadence with its served next due, Mixed, No schedule, unknown', async () => {
  const { scheduleText } = await modelModule;
  const e = (cadence, next) => ({ cadence, next_due: next });
  for (const [name, entries, text] of [
    ['single', [e('Weekly', '2026-11-30T03:00:00.000Z'), e('Weekly', '2026-11-29T03:00:00.000Z')],
      'Weekly, next due 2026-11-29T03:00:00.000Z'],
    ['mixed', [e('Daily', '2026-11-24T03:00:00.000Z'), e('No', null)], 'Mixed'],
    ['no schedule', [e('No', null), e('No', null)], 'No schedule'],
    ['nothing served', [], null],
    ['not loaded', null, null],
  ]) {
    assert.equal(scheduleText(entries), text, name);
  }
});

// --- read loop -------------------------------------------------------------------

function fakePlatform() {
  let visible = true;
  const timers = new Map();
  let nextId = 1;
  const listeners = new Set();
  return {
    now: () => 50000,
    setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
    clearTimeout: (id) => { timers.delete(id); },
    isVisible: () => visible,
    onVisibilityChange: (fn) => { listeners.add(fn); return () => listeners.delete(fn); },
    setVisible(v) { visible = v; listeners.forEach((fn) => fn(v)); },
    timers,
    listeners,
    async fire() {
      const pending = Array.from(timers.entries());
      timers.clear();
      for (const [, t] of pending) t.fn();
      await settle(); await settle();
      return pending.map(([, t]) => t.ms);
    },
  };
}

function fakeClient(states) {
  const calls = [];
  let i = 0;
  return {
    calls,
    async health() { calls.push('health'); const s = states[Math.min(i, states.length - 1)]; i += 1; return s; },
    async batch() { calls.push('batch'); return { active: false, queued: [], waiting: [] }; },
    async current() { calls.push('current'); return { current: { subjects: [] } }; },
    async schedule() { calls.push('schedule'); return { entries: [] }; },
  };
}

const ready = (patch = {}) => ({ state: 'READY', cause: null, checkedAt: 1, health: health(patch) });

test('read loop: idle 5 s, busy 2 s; /current and /schedule only when the generation changed', async () => {
  const { createGuardsPoller, HEALTH_IDLE_MS, HEALTH_BUSY_MS } = await pollerModule;
  const platform = fakePlatform();
  const client = fakeClient([
    ready(),
    ready(),
    ready({ generation: 8, collector: { active: true, queued: 0, waiting: 0 } }),
  ]);
  const updates = [];
  const poller = createGuardsPoller({ client, platform, onUpdate: (s) => updates.push(s) });
  poller.start();
  await settle(); await settle();
  assert.deepEqual(client.calls, ['health', 'batch', 'current', 'schedule'], 'first tick reads everything');
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [HEALTH_IDLE_MS]);
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, ['health', 'batch'], 'same generation: no /current, no /schedule');
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, ['health', 'batch', 'current', 'schedule'], 'a new generation is read');
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [HEALTH_BUSY_MS], 'faster while a batch is active');
  assert.equal(updates.at(-1).liveness.state, 'READY');
  poller.stop();
});

test('read loop: nothing runs while hidden; visible again ticks at once; stop releases timers, listener and late answers', async () => {
  const { createGuardsPoller } = await pollerModule;
  const platform = fakePlatform();
  const client = fakeClient([ready()]);
  const poller = createGuardsPoller({ client, platform, onUpdate: () => {} });
  platform.setVisible(false);
  poller.start();
  await settle();
  assert.deepEqual(client.calls, [], 'hidden at start: no request');
  platform.setVisible(true);
  await settle(); await settle();
  assert.equal(client.calls[0], 'health', 'becoming visible ticks');
  platform.setVisible(false);
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, [], 'a tick while hidden asks nothing');
  assert.equal(platform.timers.size, 0, 'and ends the chain');
  platform.setVisible(true);
  await settle(); await settle();
  poller.stop();
  assert.equal(platform.timers.size, 0, 'stop clears the timer');
  assert.equal(platform.listeners.size, 0, 'stop removes the visibility listener');
  client.calls.length = 0;
  platform.setVisible(true);
  await platform.fire();
  assert.deepEqual(client.calls, [], 'nothing after stop');

  // An answer that arrives after stop() is dropped.
  let release;
  const slow = { health: () => new Promise((r) => { release = r; }), batch: async () => ({}), current: async () => ({}), schedule: async () => ({}) };
  const updates = [];
  const late = createGuardsPoller({ client: slow, platform: fakePlatform(), onUpdate: (s) => updates.push(s) });
  late.start();
  late.stop();
  release(ready());
  await settle(); await settle();
  assert.deepEqual(updates, [], 'no update from a stopped loop');
});

test('read loop: an unavailable Observer keeps nothing of the last one and is never shown READY', async () => {
  const { createGuardsPoller } = await pollerModule;
  const platform = fakePlatform();
  const client = fakeClient([ready(), { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 2, health: null }]);
  const updates = [];
  const poller = createGuardsPoller({ client, platform, onUpdate: (s) => updates.push(s) });
  poller.start();
  await settle(); await settle();
  assert.ok(updates.at(-1).current, 'read while ready');
  await platform.fire();
  const last = updates.at(-1);
  assert.deepEqual([last.liveness.state, last.liveness.cause, last.liveness.checkedAt], ['UNAVAILABLE', 'no_answer', 2]);
  assert.deepEqual([last.health, last.current, last.batch, last.schedule], [null, null, null, null]);
  poller.stop();
});

// --- the view, on a minimal DOM ---------------------------------------------------

function fakeDocument() {
  const make = (tag) => {
    const node = {
      tagName: tag.toUpperCase(), children: [], attributes: {}, parentNode: null, hidden: false, value: '',
      className: '', listeners: {}, _text: '',
      get firstChild() { return this.children[0] || null; },
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(''); },
      set textContent(v) { this._text = String(v); this.children = []; },
      appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
      removeChild(child) { this.children = this.children.filter((c) => c !== child); child.parentNode = null; return child; },
      setAttribute(name, v) { this.attributes[name] = String(v); },
      getAttribute(name) { return this.attributes[name]; },
      addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
      removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter((f) => f !== fn); },
      dispatch(type) { (this.listeners[type] || []).forEach((fn) => fn({ type })); },
      focus() { doc.focused = this; },
      classList: {
        add: (c) => { node.className = `${node.className} ${c}`.trim(); },
        remove: (c) => { node.className = node.className.split(/\s+/).filter((x) => x !== c).join(' '); },
        toggle: (c, on) => { if (on) node.classList.add(c); else node.classList.remove(c); },
        contains: (c) => node.className.split(/\s+/).includes(c),
      },
    };
    node.ownerDocument = doc;
    return node;
  };
  const doc = { createElement: make, focused: null };
  return doc;
}

function all(node, pred, out = []) {
  if (pred(node)) out.push(node);
  node.children.forEach((c) => all(c, pred, out));
  return out;
}
const buttons = (root) => all(root, (n) => n.tagName === 'BUTTON');
const button = (root, text) => buttons(root).find((b) => b.textContent === text);
const badges = (root) => all(root, (n) => n.className.split(/\s+/).includes('os-badge'))
  .map((n) => `${n.attributes['data-status']}:${n.textContent}`);

test('view: hub -> host -> tables with back paths; unavailable says why; deactivate stops reading', async () => {
  const { createGuardsView } = await viewModule;
  const doc = fakeDocument();
  const root = doc.createElement('div');
  const platform = fakePlatform();
  const client = {
    calls: [],
    answer: ready(),
    async health() { this.calls.push('health'); return this.answer; },
    async batch() { return { active: false, queued: [], waiting: [] }; },
    async current() { return { current: currentDoc() }; },
    async schedule() { return { entries: [] }; },
  };
  const view = createGuardsView({ observerClient: client, platform });
  view.mount(root);
  assert.ok(badges(root).includes('unknown:Observer Checking'), 'UNKNOWN before the first answer');
  view.activate({ isCurrent: () => true });
  await settle(); await settle(); await settle();
  assert.ok(badges(root).includes('healthy:Observer Ready'));
  assert.ok(badges(root).some((b) => b.startsWith('degraded:Deviation')), 'the hub shows the worst state');
  button(root, 'Open MAINHOST').dispatch('click');
  assert.equal(view.getLevel().name, 'host');
  const cards = all(root, (n) => n.tagName === 'H4').map((n) => n.textContent);
  assert.deepEqual(cards, ['Production', 'Development', 'Lane 1', 'Lane 2']);
  buttons(root).filter((b) => b.textContent === 'Show table')[1].dispatch('click');
  assert.deepEqual(view.getLevel(), { name: 'table', scope: 'development' }, 'the Development card opens the combined lanes');
  const rows = () => all(root, (n) => n.tagName === 'TR').length - 1;
  const deviations = rows();
  button(root, 'Show All').dispatch('click');
  assert.ok(rows() > deviations, 'Show All lists more rows');
  button(root, 'Back to MAINHOST').dispatch('click');
  button(root, 'All environments').dispatch('click');
  assert.deepEqual(view.getLevel(), { name: 'table', scope: 'all' });
  button(root, 'Back to Dependency Guard').dispatch('click');
  assert.equal(view.getLevel().name, 'hub');

  client.answer = { state: 'UNAVAILABLE', cause: 'localhost', checkedAt: 3, health: null };
  await platform.fire();
  assert.ok(badges(root).includes('offline:Observer Unavailable'));
  const callout = all(root, (n) => n.className === 'os-callout')[0];
  assert.equal(callout.attributes['data-status'], 'offline');
  assert.match(callout.textContent, /not opened on 127\.0\.0\.1/);
  assert.equal(all(root, (n) => n.className.includes('guards-body'))[0].hidden, true, 'no data shown');

  view.deactivate();
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, [], 'no reads after deactivate');
  view.dispose();
  assert.equal(root.children.length, 0);
});
