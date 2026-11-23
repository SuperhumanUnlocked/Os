// The Os Guard view (BL-192 AP-7): its Observer client, mapping, read loop,
// port contract, and (WO-7-D) its two levels and the two governed actions
// through S1, with Governance's auto-only modes for observer_control.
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
const actionsModule = load('views/guards/guards-actions.js');
const accessModule = load('services/access-client.js');
const governanceModule = load('views/governance/governance-view.js');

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
    ['world (readable name; two tool worlds share Tools)', { show: 'all', world: 'Tools' }, ['caddy', 'tunnel-client']],
    ['world Host tools', { show: 'all', world: 'Host tools' }, ['uv']],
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

test('world names: the readable names of the PL ruling; an unmapped id as it is', async () => {
  const m = await modelModule;
  for (const [id, name] of [
    ['uv-world-root', 'Root'], ['uv-world-assessment', 'Assessment'],
    ['uv-world-device-agents', 'Device agents (Spark master copy)'], ['cargo-world-observer', 'Observer'],
    ['cargo-world-seed', 'Seed'], ['caddy', 'Tools'], ['tunnel-client', 'Tools'], ['host', 'Host tools'],
    ['uv-world-new', 'uv-world-new'],
  ]) {
    assert.equal(m.worldLabel(id), name, id);
  }
  const rows = m.environmentRows(currentDoc(), 'lane_1');
  assert.deepEqual(Array.from(new Set(rows.map((r) => r.worldName))).sort(), ['Host tools', 'Root', 'Tools']);
  assert.equal(m.STATUS.UNKNOWN.word, 'Not verifiable');
  assert.notEqual(m.STATUS.UNKNOWN.badge, 'healthy', 'Not verifiable is never green');
  assert.notEqual(m.STATUS.STALE.badge, 'healthy', 'Stale is never green');
});

const SCHEDULE = { entries: [
  { guard_id: 'caddy', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
  { guard_id: 'uv-world-root', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
  { guard_id: 'uv-world-root', physical_environment_id: 'lane_2', cadence: 'No', next_due: null },
  { guard_id: 'tunnel-client', physical_environment_id: 'production', cadence: 'Weekly', next_due: '2026-11-30T03:00:00.000Z' },
] };
const BATCH = { active: true, queued: [{ guard: 'uv-world-root', physical_id: 'lane_2' }], waiting: [] };
const ROOTS = ['production', 'lane_1', 'lane_2'];

test('hub lines: one per configured environment with its state, counts and busy', async () => {
  const m = await modelModule;
  const lines = m.hubLines(currentDoc(), BATCH, ROOTS);
  // (label, status, deviations, not verifiable, stale, busy)
  assert.deepEqual(lines.map((l) => [l.label, l.status, l.deviations, l.notVerifiable, l.stale, l.busy]), [
    ['Production', 'DEVIATION', 1, 0, 0, true],
    ['Development Lane 1', 'DEVIATION', 1, 1, 0, false],
    ['Development Lane 2', 'NOT_DECLARED', 0, 0, 1, true],
  ]);
  assert.deepEqual(m.hubLines(currentDoc(), BATCH, ['lane_2']).map((l) => l.env), ['lane_2'], 'only what roots hold');
  assert.equal(m.countsText(lines[1]), '1 deviation · 1 not verifiable · 0 stale');
  assert.equal(m.countsText({ deviations: 2, notVerifiable: 0, stale: 3 }), '2 deviations · 0 not verifiable · 3 stale');
});

test('selector: All | Production | Development | each lane, only what roots hold', async () => {
  const m = await modelModule;
  for (const [roots, scopes] of [
    [ROOTS, ['all', 'production', 'development', 'lane_1', 'lane_2']],
    [['lane_1', 'production'], ['all', 'production', 'development', 'lane_1']],
    [['production'], ['all', 'production']],
    [[], []],
  ]) {
    assert.deepEqual(m.selectionScopes(roots), scopes, JSON.stringify(roots));
  }
});

test('selection header: single environment, Development combined (Mixed), All', async () => {
  const m = await modelModule;
  const sum = (scope) => m.selectionSummary(currentDoc(), BATCH, SCHEDULE, scope, ROOTS);
  // (scope, environments, status, deviations, not verifiable, stale, busy, schedule, cadence)
  for (const [scope, envs, status, dev, nv, stale, busy, schedule, cadence] of [
    ['lane_1', ['lane_1'], 'DEVIATION', 1, 1, 0, false, 'Daily, next due 2026-11-24T03:00:00.000Z', 'Daily'],
    ['lane_2', ['lane_2'], 'NOT_DECLARED', 0, 0, 1, true, 'No schedule', 'No'],
    ['production', ['production'], 'DEVIATION', 1, 0, 0, true, 'Weekly, next due 2026-11-30T03:00:00.000Z', 'Weekly'],
    ['development', ['lane_1', 'lane_2'], 'DEVIATION', 1, 1, 1, true, 'Mixed', 'Mixed'],
    ['all', ['production', 'lane_1', 'lane_2'], 'DEVIATION', 2, 1, 1, true, 'Mixed', 'Mixed'],
  ]) {
    const s = sum(scope);
    assert.deepEqual([s.environments, s.status, s.deviations, s.notVerifiable, s.stale, s.busy, s.schedule, s.cadence],
      [envs, status, dev, nv, stale, busy, schedule, cadence], scope);
    assert.deepEqual(s.lastSuccess.map((e) => e.env), envs, `${scope}: a last successful scan per environment`);
  }
  const unread = m.selectionSummary(currentDoc(), BATCH, null, 'lane_1', ROOTS);
  assert.deepEqual([unread.schedule, unread.cadence], [null, null], 'no /schedule read yet');
  const same = { entries: [
    { physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: '2026-11-30T03:00:00.000Z' },
    { physical_environment_id: 'lane_2', cadence: 'Weekly', next_due: '2026-11-29T03:00:00.000Z' },
  ] };
  const dev = m.selectionSummary(currentDoc(), BATCH, same, 'development', ROOTS);
  assert.deepEqual([dev.schedule, dev.cadence], ['Weekly, next due 2026-11-29T03:00:00.000Z', 'Weekly'],
    'both lanes alike: one cadence, the earliest served next due');
});

// --- actions -----------------------------------------------------------------------

test('actions: request bodies per selection; All has none', async () => {
  const a = await actionsModule;
  for (const selection of ['production', 'development', 'lane_1', 'lane_2']) {
    assert.deepEqual(a.scanBody(selection), { scope: selection, mode: 'normal' }, `${selection} scan`);
    assert.deepEqual(a.scanBody(selection, { paused: true }), { scope: selection, mode: 'recovery' }, `${selection} recover`);
    for (const cadence of ['No', 'Daily', 'Weekly', 'Monthly']) {
      assert.deepEqual(a.scheduleBody(selection, cadence), { scope: selection, cadence }, `${selection} ${cadence}`);
    }
  }
  assert.equal(a.scanBody('all'), null, 'All: no scan');
  assert.equal(a.scheduleBody('all', 'Daily'), null, 'All: no schedule');
  assert.equal(a.scheduleBody('lane_1', 'Mixed'), null, 'Mixed is shown, never sent');
  assert.deepEqual(a.SCHEDULE_CHOICES.map(([wire, label]) => `${wire}=${label}`),
    ['No=Off', 'Daily=Daily', 'Weekly=Weekly', 'Monthly=Monthly']);
});

test('actions: one outcome mapping; the body decides, not the HTTP code', async () => {
  const a = await actionsModule;
  const t = (target, extra = {}) => ({ target, ...extra });
  // (case, http, body, kind, word, text, followUp)
  for (const [name, httpStatus, body, kind, word, text, followUp] of [
    ['queued', 200, { status: 'success', outcome: 'QUEUED', targets: [t('lane_1'), t('lane_2')] },
      'success', 'Queued', 'Queued: Development Lane 1, Development Lane 2', 'fast'],
    ['recovered', 200, { status: 'success', outcome: 'RECOVERED', targets: [t('production')] },
      'success', 'Recovered', 'Recovered: Production', 'fast'],
    ['scheduled', 200, { status: 'success', outcome: 'SCHEDULED',
      targets: [t('lane_1', { next_due: 'D' }), t('lane_2', { next_due: null })] },
    'success', 'Scheduled', 'Scheduled: Development Lane 1 (next due D), Development Lane 2', 'schedule'],
    ['busy', 200, { status: 'refused', failure: 'observer_busy', reason: 'BATCH_ACTIVE' },
      'busy', 'Busy', 'Busy: the Observer is collecting; nothing was queued', null],
    ['refused', 200, { status: 'refused', failure: 'observer_refused', reason: 'PAUSED', detail: 'the Observer is paused' },
      'refused', 'Refused', 'Refused: PAUSED: the Observer is paused', null],
    ['unavailable', 200, { status: 'refused', failure: 'observer_unavailable', detail: 'no answer on the control pipe' },
      'unavailable', 'Unavailable', 'Unavailable: no answer on the control pipe', null],
    ['wrong instance', 200, { status: 'refused', failure: 'observer_wrong_instance', detail: 'lane-2 answered' },
      'unavailable', 'Unavailable', 'Unavailable: lane-2 answered', null],
    ['not granted', 403, { status: 'denied', reason: 'cluster_not_granted' },
      'denied', 'Not granted', 'Not granted: grant observer_control (auto) to internal_0 in Governance', null],
    ['other denial', 403, { status: 'denied', reason: 'kind_not_granted' }, 'denied', 'Denied', 'Denied: kind_not_granted', null],
    ['operator check (two keys)', 403, { status: 'denied', reason: 'not_governance_authorized' },
      'denied', 'Denied', 'Denied: not_governance_authorized', null],
    ['mode not auto', 409, { status: 'error', failure_class: 'unsupported_action' },
      'error', 'Not executed', 'The grant mode must be auto', null],
    ['s1 unavailable', 503, { status: 'error', failure_class: 's1_unavailable' },
      'error', 'Not executed', 'Not executed: s1_unavailable', null],
    ['500', 500, { status: 'error', failure_class: 'internal_error' },
      'error', 'Not executed', 'Not executed: internal_error', null],
    ['200 without a success body', 200, { status: 'success' }, 'error', 'Not executed', 'Not executed: HTTP 200', null],
    ['no body', 502, null, 'error', 'Not executed', 'Not executed: HTTP 502', null],
  ]) {
    const outcome = a.actionOutcome({ httpStatus, body });
    assert.deepEqual([outcome.kind, outcome.word, outcome.text, outcome.followUp], [kind, word, text, followUp], name);
    assert.ok(['healthy', 'pending', 'degraded', 'offline'].includes(outcome.badge), `${name}: a shared badge status`);
    assert.equal(outcome.badge === 'healthy', kind === 'success', `${name}: only success is green`);
  }
});

test('AccessClient: both calls POST to S1 and read the body on 200, 403, 409, 503 and 500 without throwing', async () => {
  const { AccessClient } = await accessModule;
  const client = new AccessClient({ config: { services: { access: { baseUrl: '/access' } }, clientId: 'internal_0' } });
  const original = globalThis.fetch;
  const calls = [];
  let answer = null;
  globalThis.fetch = async (url, init) => {
    calls.push({ url, init });
    return { status: answer.status, json: async () => answer.body };
  };
  try {
    for (const status of [200, 403, 409, 503, 500]) {
      answer = { status, body: { status: 'error', failure_class: `x${status}` } };
      assert.deepEqual(await client.observerRequestScan({ scope: 'lane_1', mode: 'normal' }),
        { httpStatus: status, body: answer.body }, `scan ${status}`);
      assert.deepEqual(await client.observerConfigureSchedule({ scope: 'lane_1', cadence: 'Daily' }),
        { httpStatus: status, body: answer.body }, `schedule ${status}`);
    }
    assert.deepEqual(calls.slice(0, 2).map((c) => [c.url, c.init.method, c.init.headers['X-Client-Id'], c.init.body]), [
      ['/access/ops/observer/request-scan', 'POST', 'internal_0', '{"scope":"lane_1","mode":"normal"}'],
      ['/access/ops/observer/configure-schedule', 'POST', 'internal_0', '{"scope":"lane_1","cadence":"Daily"}'],
    ]);
    answer = { status: 502, body: null };
    await assert.rejects(client.observerRequestScan({ scope: 'lane_1', mode: 'normal' }), (e) => e.status === 502);
  } finally {
    globalThis.fetch = original;
  }
});

test('Governance: for observer_control only the mode auto is offered', async () => {
  const { grantModeOptions } = await governanceModule;
  const modes = ['auto', 'session', 'confirmation'];
  assert.deepEqual(grantModeOptions('observer_control', modes, ''), [['', false], ['auto', false]]);
  assert.deepEqual(grantModeOptions('observer_control', modes, 'auto'), [['', false], ['auto', false]]);
  assert.deepEqual(grantModeOptions('observer_control', modes, 'session'),
    [['', false], ['auto', false], ['session', true]], 'a mode set before the rule is still shown, but cannot be chosen');
  assert.deepEqual(grantModeOptions('file_access', modes, 'session'),
    [['', false], ['auto', false], ['session', false], ['confirmation', false]], 'other clusters unchanged');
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

test('read loop: hurry() moves the next tick to the fast interval at once; refreshSchedule() reads /schedule now', async () => {
  const { createGuardsPoller, HEALTH_IDLE_MS, HEALTH_BUSY_MS } = await pollerModule;
  const platform = fakePlatform();
  const client = fakeClient([ready()]);
  const poller = createGuardsPoller({ client, platform, onUpdate: () => {} });
  poller.start();
  await settle(); await settle();
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [HEALTH_IDLE_MS]);
  poller.hurry();
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [HEALTH_BUSY_MS], 'one chain, now fast');
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, ['health', 'batch'], 'the fast tick; same generation reads no /current');
  poller.refreshSchedule();
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [0]);
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, ['health', 'batch', 'schedule'], '/schedule is read again');
  poller.stop();
  poller.hurry();
  assert.equal(platform.timers.size, 0, 'no hook restarts a stopped loop');
});

// --- the view, on a minimal DOM ---------------------------------------------------

function fakeDocument() {
  const make = (tag) => {
    const node = {
      tagName: tag.toUpperCase(), children: [], attributes: {}, parentNode: null, hidden: false, value: '',
      disabled: false, className: '', listeners: {}, _text: '',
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
  doc.body = make('body');
  return doc;
}

function all(node, pred, out = []) {
  if (pred(node)) out.push(node);
  node.children.forEach((c) => all(c, pred, out));
  return out;
}
const buttons = (root) => all(root, (n) => n.tagName === 'BUTTON');
const button = (root, text) => buttons(root).find((b) => b.textContent === text);
const hasClass = (n, c) => n.className.split(/\s+/).includes(c);
const badges = (root) => all(root, (n) => hasClass(n, 'os-badge')).map((n) => `${n.attributes['data-status']}:${n.textContent}`);
const visibleIn = (node) => { for (let n = node; n; n = n.parentNode) if (n.hidden) return false; return true; };
const selectNamed = (root, label) => all(root, (n) => n.tagName === 'LABEL' && n.children[0] && n.children[0].textContent === label)[0].children[1];
const options = (select) => select.children.map((o) => (o.disabled ? `(${o.textContent})` : o.textContent));
const pick = (select, value) => { select.value = value; select.dispatch('change'); };

function viewClient(answer = ready()) {
  return {
    calls: [],
    answer,
    schedule_: SCHEDULE,
    async health() { this.calls.push('health'); return this.answer; },
    async batch() { this.calls.push('batch'); return { active: false, queued: [], waiting: [] }; },
    async current() { this.calls.push('current'); return { current: currentDoc() }; },
    async schedule() { this.calls.push('schedule'); return this.schedule_; },
  };
}

/** An AccessClient double: each call waits until the test answers it. */
function fakeAccess() {
  const sent = [];
  const pending = [];
  const call = (route) => (body) => new Promise((resolve) => { sent.push([route, body]); pending.push(resolve); });
  return {
    sent,
    answer(httpStatus, body) { pending.shift()({ httpStatus, body }); },
    observerRequestScan: call('request-scan'),
    observerConfigureSchedule: call('configure-schedule'),
  };
}

async function openView(answer, access = fakeAccess()) {
  const { createGuardsView } = await viewModule;
  const doc = fakeDocument();
  const root = doc.createElement('div');
  const platform = fakePlatform();
  const client = viewClient(answer);
  const view = createGuardsView({ observerClient: client, accessClient: access, platform });
  view.mount(root);
  view.activate({ isCurrent: () => true });
  await settle(); await settle(); await settle();
  return { view, root, doc, platform, client, access };
}

test('view hub: the Dependency Guard card is always shown: Observer state, MainHost, one line per environment', async () => {
  const { view, root, platform, client } = await openView(ready());
  const card = all(root, (n) => hasClass(n, 'os-card'))[0];
  assert.equal(all(card, (n) => n.tagName === 'H4')[0].textContent, 'Dependency Guard');
  assert.ok(badges(card).includes('healthy:Observer Ready'));
  const host = all(card, (n) => hasClass(n, 'guards-host'))[0];
  assert.deepEqual(host.children.map((c) => c.textContent), ['MainHost', 'MAINHOST'], 'the host as text, its Windows name beside');
  assert.deepEqual(all(card, (n) => n.tagName === 'DT').map((n) => n.textContent),
    ['Production', 'Development Lane 1', 'Development Lane 2']);
  const lines = all(card, (n) => n.tagName === 'DD').map((dd) => dd.textContent);
  assert.deepEqual(lines, [
    'DeviationBusy1 deviation · 0 not verifiable · 0 stale',
    'Deviation1 deviation · 1 not verifiable · 0 stale',
    'Not declared0 deviations · 0 not verifiable · 1 stale',
  ], 'state word with counts; busy when it applies');
  assert.ok(!/Last checked/.test(root.textContent), 'no "last checked"');
  assert.equal(badges(card).filter((b) => !b.includes('Observer')).length, 4, 'no single worst-state badge on the card');

  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
  await platform.fire();
  const after = all(root, (n) => hasClass(n, 'os-card'))[0];
  assert.ok(after, 'the card stays');
  assert.ok(badges(after).includes('offline:Observer Unavailable'));
  assert.match(after.textContent, /Unavailable\. No answer from the Observer/);
  assert.equal(all(after, (n) => n.tagName === 'DT').length, 0, 'no environment data');
  button(root, 'Open table').dispatch('click');
  assert.equal(view.getLevel().name, 'table', 'opening the card leads to the table');
  view.dispose();
});

test('view table: the selector, its header and the actions per selection (none for All)', async () => {
  const { view, root, doc, platform, client, access } = await openView(ready());
  button(root, 'Open table').dispatch('click');
  const scope = selectNamed(root, 'Environment');
  assert.deepEqual(options(scope), ['All', 'Production', 'Development', 'Development Lane 1', 'Development Lane 2']);
  const actions = all(root, (n) => hasClass(n, 'guards-actions'))[0];
  assert.equal(scope.value, 'all');
  assert.equal(visibleIn(actions), false, 'All: no actions');
  const summary = () => all(root, (n) => hasClass(n, 'guards-summary'))[0].textContent;
  assert.match(summary(), /2 deviations · 1 not verifiable · 1 stale/);

  pick(scope, 'development');
  assert.equal(visibleIn(actions), true);
  assert.match(summary(), /Schedule: Mixed/);
  assert.match(summary(), /Last successful scan: Development Lane 1 .* · Development Lane 2 /);
  const schedule = selectNamed(root, 'Schedule');
  assert.deepEqual(options(schedule), ['(Mixed)', 'Off', 'Daily', 'Weekly', 'Monthly'], 'Mixed shown, never chosen');
  assert.equal(schedule.value, 'Mixed');

  pick(scope, 'lane_1');
  assert.match(summary(), /Schedule: Daily, next due /);
  assert.equal(selectNamed(root, 'Schedule').value, 'Daily');
  assert.ok(button(root, 'Request scan') && visibleIn(button(root, 'Request scan')));
  assert.equal(visibleIn(button(root, 'Recover')), false);

  // Request scan -> in flight: both controls locked; a second click sends nothing.
  button(root, 'Request scan').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'lane_1', mode: 'normal' }]]);
  for (const control of [button(root, 'Request scan'), selectNamed(root, 'Schedule')]) {
    assert.deepEqual([control.disabled, control.attributes['aria-busy']], [true, 'true']);
  }
  button(root, 'Request scan').dispatch('click');
  pick(selectNamed(root, 'Schedule'), 'Weekly');
  assert.equal(access.sent.length, 1, 'one request at a time');
  access.answer(200, { status: 'success', outcome: 'QUEUED', targets: [{ target: 'lane_1' }] });
  await settle();
  assert.deepEqual([button(root, 'Request scan').disabled, button(root, 'Request scan').attributes['aria-busy']], [false, 'false']);
  assert.ok(badges(actions).includes('healthy:Queued'));
  const toast = all(doc.body, (n) => hasClass(n, 'os-toast'))[0];
  assert.deepEqual([toast.attributes['data-status'], toast.textContent], ['healthy', 'Queued: Development Lane 1']);
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms).sort((x, y) => x - y), [2000, 4000],
    'the read loop is fast at once (and the toast times out)');

  // A second scan while the batch runs: Busy, nothing queued; no retry.
  button(root, 'Request scan').dispatch('click');
  access.answer(200, { status: 'refused', failure: 'observer_busy', reason: 'BATCH_ACTIVE' });
  await settle();
  assert.ok(badges(actions).includes('pending:Busy'));
  assert.equal(access.sent.length, 2, 'never retried');

  // Schedule Daily -> Weekly: configure-schedule, then /schedule read again at once.
  pick(selectNamed(root, 'Schedule'), 'Weekly');
  assert.deepEqual(access.sent[2], ['configure-schedule', { scope: 'lane_1', cadence: 'Weekly' }]);
  access.answer(200, { status: 'success', outcome: 'SCHEDULED', targets: [{ target: 'lane_1', next_due: null }] });
  await settle();
  client.calls.length = 0;
  await platform.fire();
  assert.ok(client.calls.includes('schedule'), 'SCHEDULED: /schedule is refetched');

  // Not granted -> the Governance hint.
  button(root, 'Request scan').dispatch('click');
  access.answer(403, { status: 'denied', reason: 'cluster_not_granted' });
  await settle();
  assert.match(actions.textContent, /Not granted: grant observer_control \(auto\) to internal_0 in Governance/);
  view.dispose();
});

test('view table: PAUSED replaces the scan with Recover (mode recovery); not READY/PAUSED leaves the actions unavailable', async () => {
  const paused = { ...ready({ readiness: 'PAUSED', pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' };
  const { view, root, platform, client, access } = await openView(paused);
  button(root, 'Open table').dispatch('click');
  pick(selectNamed(root, 'Environment'), 'production');
  assert.equal(visibleIn(button(root, 'Request scan')), false);
  assert.equal(visibleIn(button(root, 'Recover')), true);
  assert.match(root.textContent, /Recover clears the pause and collects every environment once/);
  button(root, 'Recover').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'production', mode: 'recovery' }]]);
  access.answer(200, { status: 'success', outcome: 'RECOVERED', targets: [{ target: 'production' }] });
  await settle();

  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 9, health: null };
  await platform.fire();
  assert.equal(button(root, 'Recover').disabled, true, 'unavailable Observer: no action');
  assert.equal(selectNamed(root, 'Schedule').disabled, true);
  button(root, 'Recover').dispatch('click');
  assert.equal(access.sent.length, 1);
  view.deactivate();
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, [], 'no reads after deactivate');
  view.dispose();
  assert.equal(root.children.length, 0);
});
