// The Os page "Epoptis Observer" (BL-192 AP-7): its Observer client, mapping,
// read loop, port contract, and (WO-7-D/7-G) the one page with its two areas
// and the two governed actions through S1, with Governance's auto-only modes
// for observer_control.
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
        last_success_at: '2026-11-23T10:00:00.000Z',
        world_checks: {
          lock_currency: check('lock-currency', 'conforms'),
          environment: check('environment', 'violates', '2 packages extraneous'),
          interpreter_conformity: check('interpreter-conformity', 'unknown'),
        },
        rows: [
          { row_id: 'uv-world-root/fastapi', kind: 'PACKAGE', name: 'fastapi', location: null, installed: fact('1.0'),
            declared: fact('>=1'), latest: fact('1.1'), state: 'OBSERVED', comparison_upstream: 'behind', reason: null },
          { row_id: 'uv-world-root/pydantic', kind: 'PACKAGE', name: 'pydantic', location: null, installed: fact('2.0'),
            declared: fact('>=2'), latest: null, state: 'OBSERVED', comparison_upstream: 'unknown', reason: null },
        ],
      }),
      subject('caddy', 'lane_1', {
        rows: [{ row_id: 'caddy', kind: 'TOOL', name: 'caddy', location: null, installed: fact('2.10'), declared: null,
          latest: fact('2.10'), state: 'NOT_DECLARED', comparison_upstream: 'equal', reason: null }],
      }),
      subject('uv-world-assessment', 'lane_2', { historical: true, freshness: 'STALE', conformity: 'UNKNOWN',
        rows: [{ row_id: 'a/x', kind: 'PACKAGE', name: 'x', location: null, installed: fact('1'), declared: fact('1'),
          latest: fact('1'), state: 'OBSERVED', comparison_upstream: 'equal', reason: null }] }),
      subject('cargo-world-seed', 'lane_2', { applicability: 'NOT_APPLICABLE', conformity: 'UNKNOWN', rows: [] }),
      subject('tunnel-client', 'production', { activity: 'QUEUED',
        rows: [{ row_id: 't', kind: 'TOOL', name: 'tunnel-client', location: null, installed: fact('1'), declared: fact('1'),
          latest: fact('1'), state: 'CONFORMS', comparison_upstream: 'equal', reason: null }] }),
      // The Spark agent in production (WO-7-E shape): installed not measured on this PC.
      subject('uv-world-device-agents', 'production', { conformity: 'UNKNOWN',
        world_checks: {
          lock_currency: check('lock-currency', 'conforms'),
          environment: { ...check('environment', 'unknown', 'no expected set'), observation_status: 'source-unavailable' },
          interpreter_conformity: { ...check('interpreter-conformity', 'unknown', 'no interpreter'),
            observation_status: 'source-unavailable' },
        },
        rows: [{ row_id: 'uv-world-device-agents/fastapi', kind: 'PACKAGE', name: 'fastapi', location: null,
          installed: null, declared: fact('>=0.118.3'), latest: fact('0.165.0'), state: 'UNKNOWN',
          observation_status: 'source-unavailable', comparison_upstream: 'unknown',
          reason: 'fastapi is declared but not installed in this environment' }] }),
    ],
  };
}

const ROOTS = ['production', 'lane_1', 'lane_2'];
const SCHEDULE = { entries: [
  { guard_id: 'caddy', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
  { guard_id: 'uv-world-root', physical_environment_id: 'lane_1', cadence: 'Daily', next_due: '2026-11-24T03:00:00.000Z' },
  { guard_id: 'uv-world-root', physical_environment_id: 'lane_2', cadence: 'No', next_due: null },
  { guard_id: 'tunnel-client', physical_environment_id: 'production', cadence: 'Weekly', next_due: '2026-11-30T03:00:00.000Z' },
  { guard_id: 'uv-world-device-agents', physical_environment_id: 'production', cadence: 'Weekly', next_due: '2026-11-29T03:00:00.000Z' },
] };
const BATCH = { active: true, queued: [{ guard: 'uv-world-root', physical_id: 'lane_2' }], waiting: [] };

test('areas: the PL names; an unmapped id as it is; no "world" in any of them', async () => {
  const m = await modelModule;
  for (const [id, name] of [
    ['uv-world-root', 'Os (Python)'], ['uv-world-assessment', 'Assessment Center (Python)'],
    ['uv-world-device-agents', 'Spark agent (Python)'], ['cargo-world-observer', 'Observer (Rust)'],
    ['cargo-world-seed', 'Seed (Rust)'], ['caddy', 'Bundled tools'], ['tunnel-client', 'Bundled tools'],
    ['host', 'PC tools'], ['something-new', 'something-new'],
  ]) {
    assert.equal(m.areaLabel(id), name, id);
  }
  const rows = m.listRows(currentDoc(), ROOTS);
  assert.deepEqual(m.areasOf(rows), ['Assessment Center (Python)', 'Bundled tools', 'Os (Python)', 'PC tools',
    'Seed (Rust)', 'Spark agent (Python)']);
  assert.ok(rows.every((r) => !/world/i.test(`${r.area} ${r.dependency}`)), 'areas and dependencies never say "world"');
});

test('counting: one rule; NOT_APPLICABLE, NOT_DECLARED, OBSERVED, Deployed and a missing latest never count', async () => {
  const m = await modelModule;
  // (case, row, deviation, not verifiable, problem)
  for (const [name, row, dev, nv, problem] of [
    ['DRIFT row', { status: 'DEVIATION' }, 1, 0, true],
    ['violated check', { status: m.statusKey('violates') }, 1, 0, true],
    ['UNKNOWN row', { status: m.statusKey('UNKNOWN') }, 0, 1, true],
    ['unknown check', { status: m.statusKey('unknown') }, 0, 1, true],
    ['outdated OK row', { status: 'OK', stale: true }, 0, 0, true],
    ['OK', { status: m.statusKey('CONFORMS') }, 0, 0, false],
    ['NOT_APPLICABLE', { status: 'NOT_APPLICABLE' }, 0, 0, false],
    ['NOT_DECLARED', { status: 'NOT_DECLARED' }, 0, 0, false],
    ['OBSERVED', { status: 'OBSERVED' }, 0, 0, false],
    ['Deployed', { status: 'DEPLOYED' }, 0, 0, false],
    ['missing latest', { status: 'OBSERVED', latest: '?' }, 0, 0, false],
  ]) {
    const counts = m.countRows([row]);
    assert.deepEqual([counts.deviations, counts.notVerifiable, m.isProblem(row)], [dev, nv, problem], name);
  }
  const lane2 = m.listRows(currentDoc(), ['lane_2']);
  const seed = lane2.find((r) => r.guard === 'cargo-world-seed');
  assert.deepEqual([seed.status, seed.dependency, m.isProblem(seed)], ['NOT_APPLICABLE', 'Seed (Rust)', false],
    'a NOT_APPLICABLE subject (conformity UNKNOWN) is keyed on applicability');
  assert.deepEqual(m.countRows(m.listRows(currentDoc(), ROOTS)), { deviations: 2, notVerifiable: 1, stale: 1 });
});

test('Spark agent in production: package rows without installed and its unknown checks are Deployed; bound to that subject only', async () => {
  const m = await modelModule;
  const rows = m.listRows(currentDoc(), ['production']).filter((r) => r.area === 'Spark agent (Python)');
  // (dependency, installed, declared, latest, status)
  assert.deepEqual(rows.map((r) => [r.dependency, r.installed, r.declared, r.latest, r.status]), [
    ['lock-currency', '', '', '', 'OK'],
    ['environment', '', '', '', 'DEPLOYED'],
    ['interpreter-conformity', '', '', '', 'DEPLOYED'],
    ['fastapi', 'deployed', '>=0.118.3', '0.165.0', 'DEPLOYED'],
  ]);
  assert.deepEqual(m.countRows(rows), { deviations: 0, notVerifiable: 0, stale: 0 });
  assert.deepEqual([m.STATUS.DEPLOYED.word, m.STATUS.DEPLOYED.badge], ['Deployed', 'info']);
  // The same shape anywhere else keeps its own state.
  const doc = currentDoc();
  const spark = doc.subjects.find((s) => s.guard === 'uv-world-device-agents');
  doc.subjects.push({ ...spark, physical_id: 'lane_2' });
  const lane = m.listRows(doc, ['lane_2']).filter((r) => r.area === 'Spark agent (Python)');
  assert.deepEqual(lane.map((r) => r.status), ['OK', 'UNKNOWN', 'UNKNOWN', 'UNKNOWN'], 'no general rule');
  assert.equal(lane[3].installed, '');
});

test('rows: a missing latest is "?" on package, crate and tool rows; PC tools once with their environments', async () => {
  const m = await modelModule;
  const rows = m.listRows(currentDoc(), ROOTS);
  const by = (dep, area) => rows.find((r) => r.dependency === dep && (!area || r.area === area));
  assert.equal(by('pydantic').latest, '?');
  assert.equal(by('fastapi', 'Os (Python)').latest, '1.1');
  assert.equal(by('lock-currency', 'Os (Python)').latest, '', 'a check has no latest');
  for (const kind of ['PACKAGE', 'CRATE', 'TOOL']) {
    const doc = { subjects: [subject('caddy', 'lane_1', { rows: [{ row_id: 'r', kind, name: 'r', installed: fact('1'),
      declared: null, latest: null, state: 'NOT_DECLARED' }] })] };
    assert.equal(m.listRows(doc, ['lane_1'])[0].latest, '?', kind);
  }
  const uv = rows.filter((r) => r.dependency === 'uv');
  assert.equal(uv.length, 1, 'a PC tool appears once in All environments');
  assert.deepEqual([m.rowEnvironments(uv[0]), uv[0].status, uv[0].declared],
    ['Production, Development Lane 1', 'DEVIATION', '0.9.1, 0.8.0'], 'its environments named; Deviation if any root deviates');
  const lane1 = m.listRows(currentDoc(), ['lane_1']).find((r) => r.dependency === 'uv');
  assert.deepEqual([m.rowEnvironments(lane1), lane1.status], ['Development Lane 1', 'OK'], 'one environment: its own verdict');
  assert.equal(m.listRows(currentDoc(), ['lane_2']).some((r) => r.dependency === 'uv'), false,
    'no PC tool row without that root\'s verdict');
});

test('environment lines: OK, deviations, not verifiable, outdated, scanning, no data; next scan and schedule', async () => {
  const m = await modelModule;
  const lines = m.environmentLines(currentDoc(), BATCH, SCHEDULE, ROOTS);
  // (label, state, state text, not verifiable, outdated, busy, next scan, cadence)
  assert.deepEqual(lines.map((l) => [l.label, l.state, l.stateText, l.notVerifiableText, l.outdated, l.busy,
    l.nextScan, l.cadence]), [
    ['Production', 'DEVIATION', '1 deviation', null, false, true, '2026-11-29T03:00:00.000Z', 'Weekly'],
    ['Development Lane 1', 'DEVIATION', '1 deviation', '1 not verifiable', false, false, '2026-11-24T03:00:00.000Z', 'Daily'],
    ['Development Lane 2', 'OK', 'OK', null, true, true, null, 'No'],
  ]);
  const never = currentDoc();
  never.subjects.filter((s) => s.physical_id === 'lane_2').forEach((s) => { s.last_success_at = null; });
  const fresh = m.environmentLines(never, null, null, ['lane_2'])[0];
  assert.deepEqual([fresh.state, fresh.stateText, fresh.notVerifiableText, fresh.outdated, fresh.cadence],
    ['NO_DATA', 'No data yet', null, false, null], 'never collected; /schedule not read yet');
  const mixed = { entries: [...SCHEDULE.entries, { physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: null }] };
  assert.equal(m.environmentLines(currentDoc(), null, mixed, ROOTS)[1].cadence, 'Mixed');
  assert.deepEqual(m.environmentLines(currentDoc(), null, null, ['lane_2', 'production']).map((l) => l.env),
    ['production', 'lane_2'], 'only what roots hold, in their order');
  assert.equal(m.lastUpdated(currentDoc(), ROOTS), '2026-11-23T10:00:00.000Z', 'the most recent successful collection');
  assert.equal(m.lastUpdated({ subjects: [] }, ROOTS), null);
  for (const [key, badge] of [['DEVIATION', 'degraded'], ['OK', 'healthy'], ['UNKNOWN', 'unknown'], ['STALE', 'stale'],
    ['NOT_DECLARED', 'info'], ['NOT_APPLICABLE', 'info'], ['OBSERVED', 'info'], ['DEPLOYED', 'info'],
    ['SCANNING', 'info'], ['NO_DATA', 'info']]) {
    assert.equal(m.STATUS[key].badge, badge, key);
  }
  assert.deepEqual([m.STATUS.UNKNOWN.word, m.STATUS.STALE.word], ['Not verifiable', 'Outdated']);
});

test('Show: environment x area x search x Problems/All', async () => {
  const m = await modelModule;
  for (const [roots, scopes] of [
    [ROOTS, ['all', 'production', 'development', 'lane_1', 'lane_2']],
    [['lane_1', 'production'], ['all', 'production', 'development', 'lane_1']],
    [['production'], ['all', 'production']],
    [[], []],
  ]) {
    assert.deepEqual(m.showScopes(roots), scopes, JSON.stringify(roots));
  }
  assert.equal(m.SHOW_LABELS.all, 'All environments');
  const deps = (scope, filters) => m.filterRows(m.listRows(currentDoc(), m.scopeEnvironments(scope, ROOTS)), filters)
    .map((r) => r.dependency).sort();
  // (case, environment, filters, dependencies shown)
  for (const [name, scope, filters, shown] of [
    ['All, Problems (default)', 'all', {}, ['environment', 'interpreter-conformity', 'uv', 'x']],
    ['All, All', 'all', { problems: false }, ['Seed (Rust)', 'caddy', 'environment', 'environment', 'fastapi', 'fastapi',
      'interpreter-conformity', 'interpreter-conformity', 'lock-currency', 'lock-currency', 'pydantic',
      'tunnel-client', 'uv', 'x']],
    ['Production, Problems', 'production', {}, ['uv']],
    ['Development, Problems', 'development', {}, ['environment', 'interpreter-conformity', 'x']],
    ['Lane 2, Problems', 'lane_2', {}, ['x']],
    ['area PC tools', 'all', { problems: false, area: 'PC tools' }, ['uv']],
    ['area Bundled tools', 'all', { problems: false, area: 'Bundled tools' }, ['caddy', 'tunnel-client']],
    ['area Spark agent, Problems', 'all', { area: 'Spark agent (Python)' }, []],
    ['search', 'all', { problems: false, text: 'FAST' }, ['fastapi', 'fastapi']],
    ['search in the detail', 'all', { text: 'extraneous' }, ['environment']],
    ['search within Production', 'production', { problems: false, text: 'fast' }, ['fastapi']],
  ]) {
    assert.deepEqual(deps(scope, filters), shown, name);
  }
});

// --- actions -----------------------------------------------------------------------

test('actions: Scan all, a line\'s Scan, Recover and the schedule bodies', async () => {
  const a = await actionsModule;
  assert.deepEqual(a.scanBody('all'), { scope: 'all', mode: 'normal' }, 'Scan all');
  assert.deepEqual(a.recoverBody(), { scope: 'all', mode: 'recovery' }, 'Recover: every environment');
  for (const env of ['production', 'lane_1', 'lane_2']) {
    assert.deepEqual(a.scanBody(env), { scope: env, mode: 'normal' }, `${env} scan`);
    for (const cadence of ['No', 'Daily', 'Weekly', 'Monthly']) {
      assert.deepEqual(a.scheduleBody(env, cadence), { scope: env, cadence }, `${env} ${cadence}`);
    }
  }
  assert.equal(a.scanBody('staging'), null);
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
      get lastChild() { return this.children[this.children.length - 1] || null; },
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
const byAria = (root, label) => all(root, (n) => n.attributes['aria-label'] === label)[0];
const hasClass = (n, c) => n.className.split(/\s+/).includes(c);
const badges = (root) => all(root, (n) => hasClass(n, 'os-badge')).map((n) => `${n.attributes['data-status']}:${n.textContent}`);
const visibleIn = (node) => { for (let n = node; n; n = n.parentNode) if (n.hidden) return false; return true; };
const selectNamed = (root, label) => all(root, (n) => n.tagName === 'LABEL' && n.children[0] && n.children[0].textContent === label)[0].children[1];
const options = (select) => select.children.map((o) => (o.disabled ? `(${o.textContent})` : o.textContent));
const pick = (select, value) => { select.value = value; select.dispatch('change'); };
const line = (root, env) => all(root, (n) => n.attributes['data-env'] === env)[0];
const bodyRows = (root) => all(root, (n) => n.tagName === 'TBODY')[0].children
  .map((tr) => tr.children.map((td) => (td.children[0] && td.children[0].className === 'os-strip'
    ? td.children[0].textContent : td.textContent)));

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

const THREE = [{ target: 'production' }, { target: 'lane_1' }, { target: 'lane_2' }];

test('page: "Epoptis Observer" with the Observer badge; one page, two areas; the first view shows All with data', async () => {
  const { GUARDS_TITLE } = await viewModule;
  assert.equal(GUARDS_TITLE, 'Epoptis Observer');
  const { view, root } = await openView(ready());
  const head = all(root, (n) => hasClass(n, 'guards-head'))[0];
  assert.deepEqual(head.children.map((c) => c.textContent), ['Epoptis Observer', 'Observer Ready']);
  assert.deepEqual(badges(head), ['healthy:Observer Ready']);
  assert.deepEqual(all(root, (n) => n.tagName === 'H3').map((n) => n.textContent), ['Dependencies']);
  assert.equal(buttons(root).some((b) => /Back|Open table/.test(b.textContent)), false, 'no hub, no back path');
  assert.ok(!/MainHost|MAINHOST/.test(root.textContent), 'no host text');
  assert.ok(!/world/i.test(root.textContent), 'the word "world" appears nowhere');
  assert.match(root.textContent, /Last updated /);
  assert.ok(visibleIn(button(root, 'Scan all')));
  assert.equal(view.getFilters().scope, 'all');
  assert.deepEqual(options(selectNamed(root, 'Environment')),
    ['All environments', 'Production', 'Development', 'Development Lane 1', 'Development Lane 2']);
  assert.deepEqual(all(root, (n) => n.tagName === 'TH').map((n) => n.textContent),
    ['Environment', 'Area', 'Dependency', 'Installed', 'Declared', 'Latest', 'Status']);
  assert.deepEqual(bodyRows(root).map((r) => [r[0], r[1], r[2], r[6]]), [
    ['Development Lane 1', 'Os (Python)', 'environmentCheck', 'Deviation'],
    ['Development Lane 1', 'Os (Python)', 'interpreter-conformityCheck', 'Not verifiable'],
    ['Development Lane 2', 'Assessment Center (Python)', 'x', 'ObservedOutdated'],
    ['Production, Development Lane 1', 'PC tools', 'uv', 'Deviation'],
  ], 'All environments, Problems, with data on the first render');
  // The lines: one per environment in roots.
  assert.deepEqual(all(root, (n) => hasClass(n, 'guards-line-name')).map((n) => n.textContent),
    ['Production', 'Development Lane 1', 'Development Lane 2']);
  assert.deepEqual(badges(line(root, 'lane_1')), ['degraded:1 deviation', 'unknown:1 not verifiable']);
  assert.deepEqual(badges(line(root, 'lane_2')), ['healthy:OK', 'stale:Outdated']);
  assert.deepEqual(badges(line(root, 'production')), ['degraded:1 deviation', 'info:Scanning']);
  assert.match(line(root, 'lane_2').textContent, /Next scan -/);
  assert.deepEqual([byAria(root, 'Schedule of Development Lane 1').value, byAria(root, 'Schedule of Production').value,
    byAria(root, 'Schedule of Development Lane 2').value], ['Daily', 'Weekly', 'No']);
  assert.deepEqual(options(byAria(root, 'Schedule of Development Lane 2')), ['Off', 'Daily', 'Weekly', 'Monthly']);
  view.dispose();
});

test('page: Show filters; Spark agent rows as Deployed; "?" for a missing latest; Mixed is shown, never chosen', async () => {
  const { view, root, client, platform } = await openView(ready());
  button(root, 'All').dispatch('click');
  pick(selectNamed(root, 'Environment'), 'production');
  pick(selectNamed(root, 'Area'), 'Spark agent (Python)');
  assert.deepEqual(bodyRows(root).map((r) => [r[2], r[3], r[4], r[5], r[6]]), [
    ['lock-currencyCheck', '–', '–', '–', 'OK'],
    ['environmentCheck', '–', '–', '–', 'Deployed'],
    ['interpreter-conformityCheck', '–', '–', '–', 'Deployed'],
    ['fastapi', 'deployed', '>=0.118.3', '0.165.0', 'Deployed'],
  ]);
  pick(selectNamed(root, 'Environment'), 'lane_1');
  assert.equal(selectNamed(root, 'Area').value, '', 'an area the environment lacks falls back to All areas');
  const search = all(root, (n) => n.tagName === 'INPUT')[0];
  search.value = 'pyd';
  search.dispatch('input');
  assert.deepEqual(bodyRows(root).map((r) => [r[2], r[5]]), [['pydantic', '?']]);
  button(root, 'Problems').dispatch('click');
  assert.deepEqual(bodyRows(root), [], 'pydantic is no problem');
  assert.match(root.textContent, /No problems\. Choose All to see every dependency\./);
  assert.deepEqual([button(root, 'Problems').attributes['aria-pressed'], button(root, 'All').attributes['aria-pressed']],
    ['true', 'false']);

  client.schedule_ = { entries: [...SCHEDULE.entries,
    { guard_id: 'x', physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: null }] };
  client.answer = ready({ generation: 8 });
  await platform.fire();
  assert.deepEqual(options(byAria(root, 'Schedule of Development Lane 1')), ['(Mixed)', 'Off', 'Daily', 'Weekly', 'Monthly']);
  assert.equal(byAria(root, 'Schedule of Development Lane 1').value, 'Mixed');
  view.dispose();
});

test('page actions: Scan all queues three targets; one at a time; Busy; a line\'s Scan and schedule; the grant hint', async () => {
  const { view, root, doc, platform, client, access } = await openView(ready());
  const controls = () => [button(root, 'Scan all'), byAria(root, 'Scan Production'),
    byAria(root, 'Schedule of Development Lane 2')];
  button(root, 'Scan all').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'all', mode: 'normal' }]]);
  for (const control of controls()) {
    assert.deepEqual([control.disabled, control.attributes['aria-busy']], [true, 'true'], 'locked while in flight');
  }
  button(root, 'Scan all').dispatch('click');
  byAria(root, 'Scan Production').dispatch('click');
  assert.equal(access.sent.length, 1, 'one request at a time');
  access.answer(200, { status: 'success', outcome: 'QUEUED', targets: THREE });
  await settle();
  for (const control of controls()) assert.deepEqual([control.disabled, control.attributes['aria-busy']], [false, 'false']);
  const outcome = all(root, (n) => hasClass(n, 'guards-outcome'))[0];
  assert.ok(badges(outcome).includes('healthy:Queued'));
  const toast = all(doc.body, (n) => hasClass(n, 'os-toast'))[0];
  assert.deepEqual([toast.attributes['data-status'], toast.textContent],
    ['healthy', 'Queued: Production, Development Lane 1, Development Lane 2'], 'the toast names the Observer\'s targets');
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms).sort((x, y) => x - y), [2000, 4000],
    'the read loop is fast at once (and the toast times out)');
  client.calls.length = 0;
  await platform.fire();
  assert.ok(client.calls.includes('health'), 'the list refreshes on the fast loop');

  button(root, 'Scan all').dispatch('click');
  access.answer(200, { status: 'refused', failure: 'observer_busy', reason: 'BATCH_ACTIVE' });
  await settle();
  assert.ok(badges(outcome).includes('pending:Busy'));
  assert.equal(access.sent.length, 2, 'never retried');

  byAria(root, 'Scan Production').dispatch('click');
  assert.deepEqual(access.sent[2], ['request-scan', { scope: 'production', mode: 'normal' }]);
  access.answer(200, { status: 'success', outcome: 'QUEUED', targets: [{ target: 'production' }] });
  await settle();

  pick(byAria(root, 'Schedule of Development Lane 2'), 'Daily');
  assert.deepEqual(access.sent[3], ['configure-schedule', { scope: 'lane_2', cadence: 'Daily' }]);
  access.answer(200, { status: 'success', outcome: 'SCHEDULED',
    targets: [{ target: 'lane_2', next_due: '2026-11-24T09:00:00.000Z' }] });
  await settle();
  client.calls.length = 0;
  await platform.fire();
  assert.ok(client.calls.includes('schedule'), 'SCHEDULED: /schedule is refetched');

  byAria(root, 'Scan Development Lane 1').dispatch('click');
  access.answer(403, { status: 'denied', reason: 'cluster_not_granted' });
  await settle();
  assert.match(outcome.textContent, /Not granted: grant observer_control \(auto\) to internal_0 in Governance/);
  view.dispose();
});

test('page: PAUSED replaces Scan all with Recover (scope all, recovery); the lines\' scans are disabled', async () => {
  const paused = { ...ready({ readiness: 'PAUSED', pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' };
  const { view, root, access } = await openView(paused);
  assert.equal(visibleIn(button(root, 'Scan all')), false);
  assert.equal(visibleIn(button(root, 'Recover')), true);
  assert.match(root.textContent, /Recover clears the pause and collects every environment once/);
  for (const env of ['Production', 'Development Lane 1', 'Development Lane 2']) {
    assert.equal(byAria(root, `Scan ${env}`).disabled, true, env);
  }
  byAria(root, 'Scan Production').dispatch('click');
  assert.equal(access.sent.length, 0);
  button(root, 'Recover').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'all', mode: 'recovery' }]]);
  access.answer(200, { status: 'success', outcome: 'RECOVERED', targets: THREE });
  await settle();
  assert.ok(badges(all(root, (n) => hasClass(n, 'guards-outcome'))[0]).includes('healthy:Recovered'));
  view.dispose();
});

test('page: an unavailable Observer keeps the page with its cause and no data; nothing can be sent; deactivate stops reads', async () => {
  const { view, root, platform, client, access } = await openView(ready());
  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
  await platform.fire();
  const head = all(root, (n) => hasClass(n, 'guards-head'))[0];
  assert.deepEqual(badges(head), ['offline:Observer Unavailable']);
  assert.match(root.textContent, /Unavailable\. No answer from the Observer/);
  assert.equal(all(root, (n) => n.tagName === 'H2')[0].textContent, 'Epoptis Observer', 'the page stays');
  assert.equal(visibleIn(all(root, (n) => hasClass(n, 'guards-lines'))[0]), false, 'no environment lines');
  assert.equal(visibleIn(all(root, (n) => n.tagName === 'TABLE')[0]), false, 'no list');
  assert.match(root.textContent, /Last updated -/);
  assert.equal(button(root, 'Scan all').disabled, true);
  button(root, 'Scan all').dispatch('click');
  assert.equal(access.sent.length, 0);
  view.deactivate();
  client.calls.length = 0;
  await platform.fire();
  assert.deepEqual(client.calls, [], 'no reads after deactivate');
  view.dispose();
  assert.equal(root.children.length, 0);
});
