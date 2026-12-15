// The Os view "Epoptis Observer" (BL-192 AP-7): its Observer client, mapping,
// read loop, port contract, and (WO-7-D/7-G/7-H/7-I) the Home tile, the entry
// level with one tile per Guard, the fixed compact Dependency Guard page with
// its column filters, and the two governed actions through S1 (observer_control
// is system-managed: no Governance grant), and the Dependency view's
// exclusion of the Database Guard's subject, schedule entry and batch entries.
//
// Runtime: Node's built-in test runner + assert. No npm, no package.json, no
// build. Run from the repo root:
//
//   node --test os_organism/EC/ui/js/panels/guards-view.test.js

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

test('areas: the five areas of the PL ruling; an unmapped id as it is; no "world" in any of them', async () => {
  const m = await modelModule;
  for (const [id, name] of [
    ['uv-world-root', 'Os (Python)'], ['uv-world-assessment', 'Assessment Center (Python)'],
    ['uv-world-device-agents', 'Spark agent (Python)'], ['cargo-world-observer', 'Rust'],
    ['cargo-world-seed', 'Rust'], ['caddy', 'Tools'], ['tunnel-client', 'Tools'],
    ['host', 'Tools'], ['something-new', 'something-new'],
  ]) {
    assert.equal(m.areaLabel(id), name, id);
  }
  const rows = m.listRows(currentDoc(), ROOTS);
  assert.deepEqual(m.areasOf(rows), ['Assessment Center (Python)', 'Os (Python)', 'Rust', 'Spark agent (Python)', 'Tools']);
  assert.equal(new Set(Object.values(m.AREA_NAMES)).size, 5, 'five areas');
  assert.ok(rows.every((r) => !/world/i.test(`${r.area} ${r.dependency}`)), 'areas and dependencies never say "world"');
});

test('counting: one rule; NOT_APPLICABLE, NOT_DECLARED, OBSERVED, Deployed, No data yet and a missing latest never count', async () => {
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
    ['No data yet', { status: 'NO_DATA' }, 0, 0, false],
  ]) {
    const counts = m.countRows([row]);
    assert.deepEqual([counts.deviations, counts.notVerifiable, m.isIssue(row)], [dev, nv, problem], name);
  }
  const lane2 = m.listRows(currentDoc(), ['lane_2']);
  const seed = lane2.find((r) => r.guard === 'cargo-world-seed');
  assert.deepEqual([seed.status, seed.dependency, m.isIssue(seed)], ['NOT_APPLICABLE', 'Crate stock (seed)', false],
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

test('rows: a missing latest is "?" on package, crate and tool rows; host tools once with their environments', async () => {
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
    ['Development Lane 2', 'NO_DEVIATIONS', 'No deviations', null, true, true, null, 'No'],
  ]);
  assert.deepEqual(lines.map((l) => l.updated), ['2026-11-23T09:00:00.000Z', '2026-11-23T10:00:00.000Z',
    '2026-11-23T09:00:00.000Z'], 'Updated: the most recent successful collection of THAT environment');
  const never = currentDoc();
  never.subjects.filter((s) => s.physical_id === 'lane_2').forEach((s) => { s.last_success_at = null; });
  const fresh = m.environmentLines(never, null, null, ['lane_2'])[0];
  assert.deepEqual([fresh.state, fresh.stateText, fresh.notVerifiableText, fresh.outdated, fresh.cadence],
    ['NO_DATA', 'No data yet', null, false, null], 'never collected; /schedule not read yet');
  assert.equal(fresh.updated, null, 'never collected: no Updated time');
  const mixed = { entries: [...SCHEDULE.entries, { physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: null }] };
  assert.equal(m.environmentLines(currentDoc(), null, mixed, ROOTS)[1].cadence, 'Mixed');
  assert.deepEqual(m.environmentLines(currentDoc(), null, null, ['lane_2', 'production']).map((l) => l.env),
    ['production', 'lane_2'], 'only what roots hold, in their order');
  assert.deepEqual([m.STATUS.OK.word, m.STATUS.NO_DEVIATIONS.word], ['As declared', 'No deviations'],
    'a conforming row says what was compared; a line says what it found');
  for (const [key, badge] of [['DEVIATION', 'degraded'], ['OK', 'healthy'], ['NO_DEVIATIONS', 'healthy'],
    ['UNKNOWN', 'unknown'], ['STALE', 'stale'],
    ['NOT_DECLARED', 'info'], ['NOT_APPLICABLE', 'info'], ['OBSERVED', 'info'], ['DEPLOYED', 'info'],
    ['SCANNING', 'info'], ['NO_DATA', 'info']]) {
    assert.equal(m.STATUS[key].badge, badge, key);
  }
  assert.deepEqual([m.STATUS.UNKNOWN.word, m.STATUS.STALE.word], ['Not verifiable', 'Not current']);
});

// --- the Database Guard never reaches the Dependency view ----------------------

/** `database@<env>`: a Database Guard subject (database_rows, no rows or checks). */
function databaseSubject(env, extra = {}) {
  return subject('database', env, {
    last_success_at: '2026-11-25T12:00:00.000Z',
    database_rows: [{ role: 'registry', path: 'C:\\x\\registry.db', conformity: 'DRIFT', freshness: 'FRESH' }],
    ...extra,
  });
}
const DATABASE_STATES = [
  ['DRIFT', { conformity: 'DRIFT' }],
  ['STALE', { conformity: 'CONFORMS', freshness: 'STALE', historical: true }],
  ['UNKNOWN', { conformity: 'UNKNOWN', freshness: 'UNKNOWN' }],
  ['RUNNING', { conformity: 'DRIFT', activity: 'RUNNING' }],
  ['QUEUED', { conformity: 'UNKNOWN', activity: 'QUEUED' }],
];
const withDatabase = (env, extra) => {
  const doc = currentDoc();
  doc.subjects.unshift(databaseSubject(env, extra));
  return doc;
};
const DATABASE_ENTRY = (env, cadence) => ({ guard_id: 'database', physical_environment_id: env, cadence,
  next_due: cadence === 'No' ? null : '2026-11-23T11:00:00.000Z' });

test('database guard: a database subject in DRIFT, STALE, UNKNOWN, RUNNING or QUEUED changes no Dependency row, figure, Updated or Scanning', async () => {
  const m = await modelModule;
  const baseRows = m.listRows(currentDoc(), ROOTS);
  const baseLines = m.environmentLines(currentDoc(), null, SCHEDULE, ROOTS);
  assert.equal(m.DATABASE_GUARD, 'database');
  for (const [name, extra] of DATABASE_STATES) {
    for (const env of ['lane_1', 'lane_2', 'production']) {
      const doc = withDatabase(env, extra);
      assert.deepEqual(m.listRows(doc, ROOTS), baseRows, `${name}@${env}: no row`);
      assert.ok(!m.listRows(doc, ROOTS).some((r) => r.guard === 'database' || r.area === 'database'), `${name}@${env}`);
      assert.deepEqual(m.countRows(m.listRows(doc, [env])), m.countRows(m.listRows(currentDoc(), [env])),
        `${name}@${env}: no count`);
      assert.deepEqual(m.environmentLines(doc, null, SCHEDULE, ROOTS), baseLines,
        `${name}@${env}: lines (state, figures, Updated, Scanning) unchanged`);
      assert.deepEqual(Array.from(m.busyEnvironments(null, doc)).sort(),
        Array.from(m.busyEnvironments(null, currentDoc())).sort(), `${name}@${env}: no Dependency activity`);
    }
  }
  // A database-only environment: never collected for the Dependency Guard.
  const only = { subjects: [databaseSubject('lane_1')] };
  assert.deepEqual([m.environmentLines(only, null, null, ['lane_1'])[0].state,
    m.environmentLines(only, null, null, ['lane_1'])[0].updated], ['NO_DATA', null], 'database facts are no Dependency data');
});

test('database guard: a queued or waiting database batch entry marks no environment Scanning', async () => {
  const m = await modelModule;
  const batch = { active: true, queued: [{ guard: 'database', physical_id: 'lane_1' }],
    waiting: [{ guard: 'database', physical_id: 'production' }] };
  assert.deepEqual(Array.from(m.busyEnvironments(batch, currentDoc())).sort(),
    Array.from(m.busyEnvironments(null, currentDoc())).sort(), 'database batch entries are no Dependency activity');
  assert.deepEqual(m.environmentLines(currentDoc(), batch, SCHEDULE, ROOTS).map((l) => [l.env, l.busy]),
    [['production', true], ['lane_1', false], ['lane_2', false]], 'production busy only from its queued tunnel-client');
  const both = { ...batch, queued: [...batch.queued, { guard: 'uv-world-root', physical_id: 'lane_1' }] };
  assert.equal(m.environmentLines(currentDoc(), both, SCHEDULE, ROOTS)[1].busy, true, 'a Dependency entry still counts');
});

test('database guard: a database schedule entry of any cadence changes no Dependency cadence or next scan; a world mix is still Mixed', async () => {
  const m = await modelModule;
  const base = m.environmentLines(currentDoc(), null, SCHEDULE, ROOTS);
  for (const cadence of ['No', 'Daily', 'Weekly', 'Monthly']) {
    const schedule = { entries: [...SCHEDULE.entries, DATABASE_ENTRY('lane_1', cadence)] };
    const lines = m.environmentLines(currentDoc(), null, schedule, ROOTS);
    assert.deepEqual(lines, base, `database ${cadence}: lines unchanged`);
    assert.deepEqual([lines[1].cadence, lines[1].nextScan], ['Daily', '2026-11-24T03:00:00.000Z'],
      `worlds Daily + database ${cadence}: one cadence, not Mixed; the database's earlier next_due is not the next scan`);
  }
  const worldMix = { entries: [...SCHEDULE.entries, DATABASE_ENTRY('lane_1', 'No'),
    { guard_id: 'cargo-world-observer', physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: null }] };
  assert.equal(m.environmentLines(currentDoc(), null, worldMix, ROOTS)[1].cadence, 'Mixed', 'a real mix among the worlds');
});

test('filters: environment x area x search x Issues/All', async () => {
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
    ['All, Issues (default)', 'all', {}, ['environment', 'interpreter-conformity', 'uv', 'x']],
    ['All, All', 'all', { issues: false }, ['Crate stock (seed)', 'caddy', 'environment', 'environment', 'fastapi', 'fastapi',
      'interpreter-conformity', 'interpreter-conformity', 'lock-currency', 'lock-currency', 'pydantic',
      'tunnel-client', 'uv', 'x']],
    ['Production, Issues', 'production', {}, ['uv']],
    ['Development, Issues', 'development', {}, ['environment', 'interpreter-conformity', 'x']],
    ['Lane 2, Issues', 'lane_2', {}, ['x']],
    ['area Tools', 'all', { issues: false, area: 'Tools' }, ['caddy', 'tunnel-client', 'uv']],
    ['area Rust', 'all', { issues: false, area: 'Rust' }, ['Crate stock (seed)']],
    ['area Spark agent, Issues', 'all', { area: 'Spark agent (Python)' }, []],
    ['search', 'all', { issues: false, text: 'FAST' }, ['fastapi', 'fastapi']],
    ['search in the detail', 'all', { text: 'extraneous' }, ['environment']],
    ['search within Production', 'production', { issues: false, text: 'fast' }, ['fastapi']],
  ]) {
    assert.deepEqual(deps(scope, filters), shown, name);
  }
});

test('filters: Newer available is a filter only, combined with Issues; a newer version is never an issue or counted', async () => {
  const m = await modelModule;
  const rows = m.listRows(currentDoc(), ROOTS);
  // Behind upstream in the fixture: fastapi (Os, lane_1, package) and uv (PC tool).
  assert.deepEqual(rows.filter((r) => r.newer).map((r) => r.dependency).sort(), ['fastapi', 'uv']);
  const deps = (filters) => m.filterRows(rows, filters).map((r) => r.dependency).sort();
  // (case, filters, dependencies shown)
  for (const [name, filters, shown] of [
    ['Newer available, All', { issues: false, newer: true }, ['fastapi', 'uv']],
    ['Newer available x Issues', { newer: true }, ['uv'], ],
    ['Newer available x area Tools', { issues: false, newer: true, area: 'Tools' }, ['uv']],
    ['Newer available x search', { issues: false, newer: true, text: 'fast' }, ['fastapi']],
    ['Latest All, Issues', { newer: false }, ['environment', 'interpreter-conformity', 'uv', 'x']],
  ]) {
    assert.deepEqual(deps(filters), shown, name);
  }
  const fastapi = rows.find((r) => r.dependency === 'fastapi' && r.area === 'Os (Python)');
  assert.deepEqual([fastapi.newer, m.isIssue(fastapi), m.countRows([fastapi])], [true, false,
    { deviations: 0, notVerifiable: 0, stale: 0 }], 'a newer version is no issue and never counted');
  assert.equal(rows.filter((r) => r.kind === 'CHECK').every((r) => r.newer === false), true, 'checks have no latest');
});

test('rowless subject: one row from its own facts, its status from its conformity; No data yet only when never collected', async () => {
  const m = await modelModule;
  const long = 'os_organism/Epoptis/seed/Cargo.toml; os_organism/Epoptis/seed/Cargo.lock=locked';
  const rowless = (guard, extra) => ({ subjects: [subject(guard, 'lane_1', { rows: [], world_checks: null, ...extra })] });
  // (case, guard, subject facts, dependency, installed, declared, status, counted as)
  for (const [name, guard, extra, dep, installed, declared, status, counted] of [
    ['seed, CONFORMS', 'cargo-world-seed', { conformity: 'CONFORMS', installed: fact('locked'), declared: fact(long) },
      'Crate stock (seed)', 'locked', `${long.slice(0, m.SHORT_FACT - 1)}…`, 'OK', [0, 0]],
    ['observer, DRIFT', 'cargo-world-observer', { conformity: 'DRIFT', declared: fact('1.0') },
      'Observer', '', '1.0', 'DEVIATION', [1, 0]],
    ['unmapped, UNKNOWN', 'uv-world-new', { conformity: 'UNKNOWN' }, 'uv-world-new', '', '', 'UNKNOWN', [0, 1]],
    ['assessment, NOT_DECLARED', 'uv-world-assessment', { conformity: 'NOT_DECLARED' },
      'Assessment Center (Python)', '', '', 'NOT_DECLARED', [0, 0]],
    ['never collected', 'cargo-world-seed', { conformity: 'UNKNOWN', last_success_at: null, installed: fact('x') },
      'Crate stock (seed)', '', '', 'NO_DATA', [0, 0]],
  ]) {
    const rows = m.listRows(rowless(guard, extra), ['lane_1']);
    assert.equal(rows.length, 1, name);
    const [row] = rows;
    assert.deepEqual([row.dependency, row.installed, row.declared, row.status], [dep, installed, declared, status], name);
    const counts = m.countRows(rows);
    assert.deepEqual([counts.deviations, counts.notVerifiable], counted, `${name}: counted by its status`);
  }
  const seed = m.listRows(rowless('cargo-world-seed', { conformity: 'CONFORMS', declared: fact(long) }), ['lane_1'])[0];
  assert.equal(seed.full, `Declared: ${long}`, 'the whole long text stays available');
  assert.equal(m.isIssue(seed), false, 'a CONFORMS crate stock is no issue');
  assert.deepEqual(m.GUARDS.map((g) => [g.id, g.title]), [['dependency', 'Dependency Guard'], ['database', 'Database Guard']],
    'the two Guards (BL-194 B1-5)');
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
    ['refused by system policy', 403, { status: 'denied', reason: 'cluster_not_granted' },
      'denied', 'Refused by system policy', 'Refused by system policy: the Observer controls are system-managed, '
      + 'not granted in Governance.', null],
    ['other denial', 403, { status: 'denied', reason: 'kind_not_granted' }, 'denied', 'Denied', 'Denied: kind_not_granted', null],
    ['operator check (two keys)', 403, { status: 'denied', reason: 'not_governance_authorized' },
      'denied', 'Denied', 'Denied: not_governance_authorized', null],
    ['unsupported action: the generic error (it cannot arise for the system cluster)', 409,
      { status: 'error', failure_class: 'unsupported_action' },
      'error', 'Not executed', 'Not executed: unsupported_action', null],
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
    assert.doesNotMatch(outcome.text, /grant .* in Governance|grant mode/i, `${name}: never advises a Governance grant`);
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

test('Governance: every vocabulary cluster offers every mode; no auto-only rule for the system-managed observer_control', async () => {
  const governance = await governanceModule;
  const modes = ['auto', 'session', 'confirmation'];
  assert.equal(governance.AUTO_ONLY_CLUSTERS, undefined, 'the auto-only rule is gone');
  for (const current of ['', 'auto', 'session']) {
    assert.deepEqual(governance.grantModeOptions('file_access', modes, current),
      [['', false], ['auto', false], ['session', false], ['confirmation', false]], `file_access, current ${current || 'none'}`);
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
      tagName: tag.toUpperCase(), children: [], attributes: {}, parentNode: null, value: '',
      disabled: false, className: '', listeners: {}, _text: '', _hidden: false, everHidden: false,
      get hidden() { return this._hidden; },
      set hidden(v) { this._hidden = Boolean(v); if (v) this.everHidden = true; },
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
const options = (select) => select.children.map((o) => (o.disabled ? `(${o.textContent})` : o.textContent));
const pick = (select, value) => { select.value = value; select.dispatch('change'); };
const line = (root, env) => all(root, (n) => n.tagName === 'LI' && n.attributes['data-env'] === env)[0];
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
const level = (root, name) => all(root, (n) => hasClass(n, `guards-${name}`))[0];
const tile = (root) => all(root, (n) => n.attributes['data-guard'] === 'dependency')[0];
const enter = (root) => tile(root).dispatch('click');
const tileLines = (root) => all(tile(root), (n) => hasClass(n, 'guards-tile-line'))
  .map((n) => [n.children[0].textContent, badges(n)]);
// The page line's state, updates, scanning and Updated badges: what the tile shows of it.
const pageStates = (root) => ['production', 'lane_1', 'lane_2'].map((env) => {
  const li = line(root, env);
  return [li.children[0].textContent, [...badges(li.children[1]), ...badges(li.children[2])]
    .filter((b) => !/not verifiable|Not current/.test(b))];
});
let shortTimeOf = null;
modelModule.then((m) => { shortTimeOf = m.shortTime; });
const UPDATED = (iso) => `Updated ${shortTimeOf(iso)}`;

test('navigation back to Observer Guards opens its entry level', async () => {
  const { view, root } = await openView(ready());
  enter(root);
  view.deactivate();
  view.activate({ isCurrent: () => true });
  assert.equal(view.getLevel(), 'entry', 'navigating back to Observer Guards opens the entry level');
  view.dispose();
});

test('entry level: "Epoptis Observer", the Observer badge and the Dependency Guard tile with the page\'s line states', async () => {
  const { GUARDS_TITLE } = await viewModule;
  assert.equal(GUARDS_TITLE, 'Epoptis Observer');
  const { view, root, platform, client } = await openView(ready());
  assert.equal(view.getLevel(), 'entry', 'entering the view shows the entry level');
  const entry = level(root, 'entry');
  assert.equal(visibleIn(entry), true);
  assert.equal(visibleIn(level(root, 'guard')), false);
  const head = all(entry, (n) => hasClass(n, 'guards-head'))[0];
  assert.deepEqual(head.children.map((c) => c.textContent), ['Epoptis Observer', 'Observer Ready']);
  const tiles = all(entry, (n) => n.attributes['data-guard']);
  assert.deepEqual(tiles.map((t) => t.attributes['data-guard']), ['dependency', 'database'], 'one tile per Guard, no placeholder');
  assert.deepEqual([tiles[0].tagName, tiles[0].attributes.type, hasClass(tiles[0], 'os-card-button')],
    ['BUTTON', 'button', true], 'the tile is one control');
  assert.equal(all(tiles[0], (n) => hasClass(n, 'os-card-title'))[0].textContent, 'Dependency Guard');
  assert.deepEqual(tileLines(root), [
    ['Production', ['degraded:1 deviation', 'info:1 update available', 'info:Scanning',
      `info:${UPDATED('2026-11-23T09:00:00.000Z')}`]],
    ['Development Lane 1', ['degraded:1 deviation', 'info:2 updates available',
      `info:${UPDATED('2026-11-23T10:00:00.000Z')}`]],
    ['Development Lane 2', ['healthy:No deviations', `info:${UPDATED('2026-11-23T09:00:00.000Z')}`]],
  ], 'per environment: the deviations state, the updates figure when not zero, the update time');
  assert.equal(all(tile(root), (n) => n !== tile(root) && n.tagName === 'BUTTON').length, 0, 'no control inside the tile');
  assert.ok(!/Last updated/.test(entry.textContent), 'no single Last updated');
  assert.ok(!/not verifiable|MainHost|MAINHOST|last checked/i.test(entry.textContent),
    'no not-verifiable count, no host text, no "last checked"');
  assert.equal(buttons(entry).length, 2, 'no actions or filters on the entry level: the two tiles only');

  enter(root);
  assert.equal(view.getLevel(), 'dependency');
  assert.equal(visibleIn(level(root, 'entry')), false);
  assert.deepEqual(pageStates(root), tileLines(root), 'the tile shows the Guard page\'s line states');
  client.answer = ready({ generation: 8 });
  await platform.fire();
  assert.equal(view.getLevel(), 'dependency', 'the chosen level survives a poll');
  byAria(root, 'Back to Epoptis Observer').dispatch('click');
  assert.equal(view.getLevel(), 'entry');
  enter(root);
  view.deactivate();
  view.activate({ isCurrent: () => true });
  assert.equal(view.getLevel(), 'entry', 'entering the view again shows the entry level');
  view.dispose();
});

test('entry level: an unavailable Observer keeps the tile with Unavailable and no lines; the cause once at page level', async () => {
  const { view, root, platform, client } = await openView(ready());
  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
  await platform.fire();
  const entry = level(root, 'entry');
  assert.deepEqual(badges(all(entry, (n) => hasClass(n, 'guards-head'))[0]), ['offline:Observer Unavailable']);
  assert.ok(visibleIn(tile(root)), 'the tile stays');
  assert.deepEqual(badges(tile(root)).filter((b) => visibleIn(all(tile(root), (n) => n.textContent === b.split(':')[1])[0])),
    ['offline:Unavailable']);
  assert.equal(visibleIn(all(tile(root), (n) => hasClass(n, 'guards-tile-lines'))[0]), false, 'no lines');
  const text = all(entry, (n) => visibleIn(n) && n.tagName === 'P').map((n) => n.textContent).join(' | ');
  assert.equal((text.match(/No answer from the Observer/g) || []).length, 1, 'the cause once');
  view.dispose();
});

test('Dependency Guard: compact title line, no filter in the upper box, Issues, the list with data', async () => {
  const { view, root } = await openView(ready());
  enter(root);
  const guard = level(root, 'guard');
  const head = all(guard, (n) => hasClass(n, 'guards-head'))[0];
  assert.ok(hasClass(head, 'os-compact'), 'the title line is compact');
  assert.deepEqual(head.children.slice(0, 2).map((c) => c.textContent), ['Dependency Guard', 'Observer Ready']);
  assert.match(head.textContent, /Scan all/);
  assert.ok(!/Last updated|Updated/.test(head.textContent), 'no Last updated in the title line');
  assert.ok(visibleIn(byAria(root, 'Back to Epoptis Observer')), 'the back path names Epoptis Observer');
  const upper = all(guard, (n) => hasClass(n, 'guards-upper'))[0];
  assert.deepEqual([hasClass(upper, 'os-section'), hasClass(upper, 'os-compact')], [true, true]);
  assert.deepEqual(upper.children.map((c) => c.tagName), ['UL'], 'the upper box holds only the environment lines');
  assert.equal(all(upper, (n) => ['SELECT', 'INPUT'].includes(n.tagName)
    && !/^Schedule of /.test(n.attributes['aria-label'])).length, 0, 'no filter control in the upper box');
  assert.ok(!/ shown|deviation\(s\)/.test(guard.textContent), 'no shown-rows or counts line');
  const sections = all(guard, (n) => hasClass(n, 'os-section'));
  assert.equal(sections.length, 2, 'two boxes, no third for the filters');
  assert.deepEqual(all(guard, (n) => n.tagName === 'H3').map((n) => n.textContent), [], 'no Dependencies heading');
  assert.ok(!/\bShow\b|Problems|world/i.test(guard.textContent), 'no Show label, no Problems, no "world"');
  assert.equal(button(root, 'Issues'), undefined, 'no Issues/All buttons');
  assert.equal(byAria(root, 'Filter by status').value, 'issues', 'Status defaults to Issues');
  assert.equal(view.getFilters().scope, 'all');
  assert.deepEqual(options(byAria(root, 'Filter by environment')),
    ['All', 'Production', 'Development', 'Development Lane 1', 'Development Lane 2']);
  const thead = all(guard, (n) => n.tagName === 'THEAD')[0];
  assert.equal(thead.children.length, 2, 'two header rows: names, then filters');
  assert.deepEqual(thead.children[0].children.map((n) => n.textContent),
    ['Environment', 'Area', 'Dependency', 'Installed', 'Declared', 'Latest', 'Status']);
  assert.deepEqual(thead.children[1].children.map((th) => (th.children[0] ? th.children[0].attributes['aria-label'] : '')),
    ['Filter by environment', 'Filter by area', 'Search dependencies', '', '', 'Filter by latest version', 'Filter by status'],
    'one filter per column, aligned; Installed and Declared have none');
  assert.deepEqual(options(byAria(root, 'Filter by latest version')), ['All', 'Newer available']);
  assert.deepEqual(options(byAria(root, 'Filter by status')), ['Issues', 'All']);
  // Only the rows scroll: the table (sticky header) sits in the one scroll body.
  const body = all(guard, (n) => hasClass(n, 'os-scroll-body'));
  assert.equal(body.length, 1, 'one scroll body');
  assert.deepEqual([body[0].attributes.role, body[0].attributes.tabindex, body[0].attributes['aria-label']],
    ['region', '0', 'Dependency rows'], 'keyboard reachable');
  assert.ok(hasClass(body[0].parentNode, 'guards-list'), 'inside the lower box');
  assert.ok(hasClass(body[0].children[0], 'os-table-sticky') && body[0].children[0].children[0] === thead,
    'the header sticks while the rows scroll');
  for (const fixed of ['guards-path', 'guards-head', 'guards-upper']) {
    const node = all(guard, (n) => hasClass(n, fixed))[0];
    assert.equal(all(node, (n) => hasClass(n, 'os-scroll-body')).length, 0, `${fixed} never scrolls`);
  }
  assert.ok(hasClass(all(guard, (n) => n.tagName === 'TABLE')[0], 'os-compact'), 'tight table rows');
  assert.deepEqual(bodyRows(root).map((r) => [r[0], r[1], r[2], r[6]]), [
    ['Development Lane 1', 'Os (Python)', 'environmentCheck', 'Deviation'],
    ['Development Lane 1', 'Os (Python)', 'interpreter-conformityCheck', 'Not verifiable'],
    ['Development Lane 2', 'Assessment Center (Python)', 'x', 'ObservedNot current'],
    ['Production, Development Lane 1', 'Tools', 'uv', 'Deviation'],
  ], 'All environments, Issues, with data on entering');
  assert.deepEqual(badges(line(root, 'lane_1')), ['degraded:1 deviation', 'info:2 updates available',
    'unknown:1 not verifiable', `info:${UPDATED('2026-11-23T10:00:00.000Z')}`,
    `info:Next scan ${shortTimeOf('2026-11-24T03:00:00.000Z')}`], 'one row of equal badges');
  assert.deepEqual(badges(line(root, 'lane_2')), ['healthy:No deviations', 'stale:Not current',
    `info:${UPDATED('2026-11-23T09:00:00.000Z')}`, 'info:No scan scheduled']);
  assert.deepEqual([byAria(root, 'Schedule of Development Lane 1').value, byAria(root, 'Schedule of Production').value,
    byAria(root, 'Schedule of Development Lane 2').value], ['Daily', 'Weekly', 'No']);
  view.dispose();
});

test('Dependency Guard: column filters alone and combined; Spark agent rows as Deployed; "?"; the empty line; Mixed', async () => {
  const { view, root, client, platform } = await openView(ready());
  enter(root);
  pick(byAria(root, 'Filter by status'), 'all');
  pick(byAria(root, 'Filter by environment'), 'production');
  pick(byAria(root, 'Filter by area'), 'Spark agent (Python)');
  assert.deepEqual(bodyRows(root).map((r) => [r[2], r[3], r[4], r[5], r[6]]), [
    ['lock-currencyCheck', '–', '–', '–', 'As declared'],
    ['environmentCheck', '–', '–', '–', 'Deployed'],
    ['interpreter-conformityCheck', '–', '–', '–', 'Deployed'],
    ['fastapi', 'deployed', '>=0.118.3', '0.165.0', 'Deployed'],
  ]);
  pick(byAria(root, 'Filter by environment'), 'lane_1');
  assert.equal(byAria(root, 'Filter by area').value, '', 'an area the environment lacks falls back to All');
  const search = byAria(root, 'Search dependencies');
  search.value = 'pyd';
  search.dispatch('input');
  assert.deepEqual(bodyRows(root).map((r) => [r[2], r[5]]), [['pydantic', '?']]);
  pick(byAria(root, 'Filter by status'), 'issues');
  assert.deepEqual(bodyRows(root), [], 'pydantic is no issue');
  const empty = () => all(root, (n) => hasClass(n, 'os-empty'))[0];
  assert.equal(empty().textContent, 'No rows match the filters. Choose All under Status to see every dependency.');
  pick(byAria(root, 'Filter by status'), 'all');
  search.value = 'fast';
  search.dispatch('input');
  pick(byAria(root, 'Filter by latest version'), 'newer');
  assert.deepEqual(bodyRows(root).map((r) => [r[0], r[2], r[5]]), [['Development Lane 1', 'fastapi', '1.1']],
    'search x environment x Newer available');
  search.value = 'pyd';
  search.dispatch('input');
  assert.deepEqual(bodyRows(root), []);
  assert.equal(empty().textContent, 'No rows match the filters.', 'no hint when Status is All');
  pick(byAria(root, 'Filter by environment'), 'all');
  search.value = '';
  search.dispatch('input');
  pick(byAria(root, 'Filter by status'), 'issues');
  assert.deepEqual(bodyRows(root).map((r) => r[2]), ['uv'], 'Newer available x Issues: only the deviating PC tool');

  client.schedule_ = { entries: [...SCHEDULE.entries,
    { guard_id: 'x', physical_environment_id: 'lane_1', cadence: 'Weekly', next_due: null }] };
  client.answer = ready({ generation: 8 });
  await platform.fire();
  assert.deepEqual(options(byAria(root, 'Schedule of Development Lane 1')), ['(Mixed)', 'Off', 'Daily', 'Weekly', 'Monthly']);
  assert.equal(byAria(root, 'Schedule of Development Lane 1').value, 'Mixed');
  view.dispose();
});

test('Dependency Guard page and tile: the database subject, its schedule entry and its batch entry change nothing; the schedule reads Daily, not Mixed', async () => {
  const { view, root, client, platform, access } = await openView(ready());
  const tileBefore = tileLines(root);
  enter(root);
  pick(byAria(root, 'Filter by status'), 'all');
  const rowsBefore = bodyRows(root);
  const statesBefore = pageStates(root);
  const nextBefore = line(root, 'lane_1').children[3].textContent;
  assert.equal(byAria(root, 'Schedule of Development Lane 1').value, 'Daily');

  client.current = async function current() {
    this.calls.push('current');
    return { current: withDatabase('lane_1', { conformity: 'DRIFT', freshness: 'STALE', activity: 'RUNNING' }) };
  };
  client.batch = async function batch() {
    this.calls.push('batch');
    return { active: true, queued: [{ guard: 'database', physical_id: 'lane_1' }], waiting: [] };
  };
  client.schedule_ = { entries: [...SCHEDULE.entries, DATABASE_ENTRY('lane_1', 'No')] };
  client.answer = ready({ generation: 9 });
  await platform.fire();

  assert.deepEqual(bodyRows(root), rowsBefore, 'no "database" row, no new count');
  assert.ok(!bodyRows(root).some((r) => r.includes('database')));
  assert.deepEqual(pageStates(root), statesBefore, 'line state, figures, Scanning and Updated unchanged');
  assert.equal(line(root, 'lane_1').children[3].textContent, nextBefore, 'next scan unchanged');
  assert.deepEqual(options(byAria(root, 'Schedule of Development Lane 1')), ['Off', 'Daily', 'Weekly', 'Monthly'],
    'no (Mixed) option');
  assert.equal(byAria(root, 'Schedule of Development Lane 1').value, 'Daily');
  pick(byAria(root, 'Schedule of Development Lane 1'), 'Weekly');
  assert.deepEqual(access.sent, [['configure-schedule', { scope: 'lane_1', cadence: 'Weekly' }]], 'the body is unchanged');
  access.answer(200, { status: 'success', outcome: 'SCHEDULED', targets: [{ target: 'lane_1', next_due: null }] });
  await settle();
  button(root, 'Epoptis Observer').dispatch('click');
  assert.deepEqual(tileLines(root), tileBefore, 'the entry tile reads the same lines');
  view.dispose();
});

test('Dependency Guard actions: Scan all queues three targets; one at a time; Busy; a line\'s Scan and schedule; the system-policy refusal', async () => {
  const { view, root, doc, platform, client, access } = await openView(ready());
  enter(root);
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
  assert.ok(hasClass(outcome.parentNode, 'guards-head'), 'the last outcome stands in the title line');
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
  assert.ok(badges(outcome).includes('offline:Refused by system policy'));
  assert.match(outcome.textContent, /the Observer controls are system-managed, not granted in Governance\.$/);
  view.dispose();
});

test('Dependency Guard: PAUSED replaces Scan all with Recover (scope all, recovery); the lines\' scans are disabled', async () => {
  const paused = { ...ready({ readiness: 'PAUSED', pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' };
  const { view, root, access } = await openView(paused);
  enter(root);
  assert.equal(visibleIn(button(root, 'Scan all')), false);
  assert.equal(visibleIn(button(root, 'Recover')), true);
  assert.match(all(root, (n) => hasClass(n, 'guards-head') && hasClass(n, 'os-compact'))[0].textContent,
    /Recover clears the pause and collects every environment once/, 'Recover with its line in the title line');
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

test('Dependency Guard: an unavailable Observer keeps the page with its cause and no data; nothing can be sent; deactivate stops reads', async () => {
  const { view, root, platform, client, access } = await openView(ready());
  enter(root);
  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
  await platform.fire();
  assert.equal(view.getLevel(), 'dependency');
  const guard = level(root, 'guard');
  assert.deepEqual(badges(all(guard, (n) => hasClass(n, 'guards-head'))[0]), ['offline:Observer Unavailable']);
  assert.match(guard.textContent, /Unavailable\. No answer from the Observer/);
  assert.equal(visibleIn(all(guard, (n) => hasClass(n, 'guards-upper'))[0]), false, 'no lines');
  assert.equal(visibleIn(all(guard, (n) => n.tagName === 'TABLE')[0]), false, 'no list');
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

// --- the Database Guard (BL-194 B1-5) ----------------------------------------------
// Fixtures in the shape the Observer serves (src/state/model.rs, SCREAMING_SNAKE_CASE
// inner values). LANE1_DATABASE_SUBJECT is the subject `database@lane_1` as Lane 1's
// Observer committed it (current.json generation 128, 2026-12-01T02:42:14.205Z, copied
// once while the Observer was stopped); every other fixture is derived from it.

const dbModelModule = load('views/guards/database-model.js');
const dbViewModule = load('views/guards/database-view.js');

const DB_NOW = Date.parse('2026-12-01T08:00:00.000Z');

/* eslint-disable */
const LANE1_DATABASE_SUBJECT = {
  "physical_id": "lane_1",
  "host_id": "GEPETTO",
  "environment_aliases": [
    "lane_1"
  ],
  "guard": "database",
  "applicability": "APPLICABLE",
  "installed": null,
  "declared": null,
  "latest": null,
  "historical": false,
  "dirty": false,
  "stale_reason": null,
  "source_identity": null,
  "last_success_at": "2026-12-01T02:42:14.205Z",
  "conformity": "CONFORMS",
  "freshness": "FRESH",
  "activity": "IDLE",
  "coverage": "NONE",
  "error": null,
  "world_checks": null,
  "rows": [],
  "database_rows": [
    {
      "role": "access",
      "path": "D:\\Gepetto_Os\\os_organism\\var\\data\\access\\access.db",
      "presence": "EXPECTED_PRESENT",
      "identity": {
        "volume": 8944735149335313082,
        "file_id": 91479367430966579,
        "size": 98304,
        "modified_ns": 1794777970326243100
      },
      "binding": "lane_1|sha256:1efb22b8aa9b600d29df276f880a08a884cb5268583c94372bb330604dac5b43|d:\\gepetto_os\\gepetto\\var\\data|d:\\gepetto_os\\gepetto\\var\\data|-|-",
      "observed_at": "2026-12-01T02:42:13.389Z",
      "freshness": "FRESH",
      "historical": false,
      "conformity": "CONFORMS",
      "schema": {
        "conformity": "CONFORMING",
        "unknown": null,
        "declared_version": 6,
        "observed_version": 6,
        "version": "EQUAL",
        "compared_to_version": 6,
        "identity": "OK",
        "differences": [],
        "truncated": 0
      },
      "reference": {
        "status": "NOT_DECLARED",
        "unknown": null,
        "binding_differences": [],
        "missing_keys": [],
        "extra_keys": [],
        "changed_keys": [],
        "truncated": 0
      },
      "backup": {
        "policy": "NOT_DECLARED",
        "locations": [
          {
            "kind": "DATABASE_SNAPSHOT",
            "state": "ABSENT",
            "count": 0,
            "newest_time": null
          }
        ],
        "adjuncts_not_covered": [
          "pending_payloads: present beside the store, in no database snapshot (not assumed covered)"
        ],
        "retained_generations": 0,
        "foreign": 0
      },
      "health": {
        "reachable": true,
        "readable": true
      },
      "extraction_truncated": false,
      "error": null
    },
    {
      "role": "assessment",
      "path": "D:\\Gepetto_Os\\os_organism\\var\\data\\assessment\\assessment.db",
      "presence": "EXPECTED_PRESENT",
      "identity": {
        "volume": 8944735149335313082,
        "file_id": 100486566685707576,
        "size": 131072,
        "modified_ns": 1794777970329702000
      },
      "binding": "lane_1|sha256:1efb22b8aa9b600d29df276f880a08a884cb5268583c94372bb330604dac5b43|d:\\gepetto_os\\gepetto\\var\\data|d:\\gepetto_os\\gepetto\\var\\data|-|-",
      "observed_at": "2026-12-01T02:42:13.447Z",
      "freshness": "FRESH",
      "historical": false,
      "conformity": "CONFORMS",
      "schema": {
        "conformity": "CONFORMING",
        "unknown": null,
        "declared_version": 7,
        "observed_version": 7,
        "version": "EQUAL",
        "compared_to_version": 7,
        "identity": "OK",
        "differences": [],
        "truncated": 0
      },
      "reference": {
        "status": "NOT_DECLARED",
        "unknown": null,
        "binding_differences": [],
        "missing_keys": [],
        "extra_keys": [],
        "changed_keys": [],
        "truncated": 0
      },
      "backup": {
        "policy": "NOT_DECLARED",
        "locations": [
          {
            "kind": "DATABASE_SNAPSHOT",
            "state": "ABSENT",
            "count": 0,
            "newest_time": null
          }
        ],
        "adjuncts_not_covered": [],
        "retained_generations": 0,
        "foreign": 0
      },
      "health": {
        "reachable": true,
        "readable": true
      },
      "extraction_truncated": false,
      "error": null
    },
    {
      "role": "governance",
      "path": "D:\\Gepetto_Os\\os_organism\\var\\data\\governance\\governance.db",
      "presence": "EXPECTED_PRESENT",
      "identity": {
        "volume": 8944735149335313082,
        "file_id": 28428972647779573,
        "size": 36864,
        "modified_ns": 1795558181321238900
      },
      "binding": "lane_1|sha256:1efb22b8aa9b600d29df276f880a08a884cb5268583c94372bb330604dac5b43|d:\\gepetto_os\\gepetto\\var\\data|d:\\gepetto_os\\gepetto\\var\\data|-|-",
      "observed_at": "2026-12-01T02:42:13.333Z",
      "freshness": "FRESH",
      "historical": false,
      "conformity": "CONFORMS",
      "schema": {
        "conformity": "CONFORMING",
        "unknown": null,
        "declared_version": 7,
        "observed_version": 7,
        "version": "EQUAL",
        "compared_to_version": 7,
        "identity": "OK",
        "differences": [],
        "truncated": 0
      },
      "reference": {
        "status": "CONFORMS",
        "unknown": null,
        "binding_differences": [],
        "missing_keys": [],
        "extra_keys": [],
        "changed_keys": [],
        "truncated": 0
      },
      "backup": {
        "policy": "NOT_DECLARED",
        "locations": [
          {
            "kind": "DATABASE_SNAPSHOT",
            "state": "PRESENT",
            "count": 1,
            "newest_time": "2026-11-24T22:09:41.000Z"
          }
        ],
        "adjuncts_not_covered": [],
        "retained_generations": 0,
        "foreign": 0
      },
      "health": {
        "reachable": true,
        "readable": true
      },
      "extraction_truncated": false,
      "error": null
    },
    {
      "role": "registry",
      "path": "D:\\Gepetto_Os\\os_organism\\var\\data\\registry\\registry.db",
      "presence": "EXPECTED_PRESENT",
      "identity": {
        "volume": 8944735149335313082,
        "file_id": 77687093572144427,
        "size": 61440,
        "modified_ns": 1794777970492366700
      },
      "binding": "lane_1|sha256:1efb22b8aa9b600d29df276f880a08a884cb5268583c94372bb330604dac5b43|d:\\gepetto_os\\gepetto\\var\\data|d:\\gepetto_os\\gepetto\\var\\data|-|-",
      "observed_at": "2026-12-01T02:42:13.260Z",
      "freshness": "FRESH",
      "historical": false,
      "conformity": "CONFORMS",
      "schema": {
        "conformity": "CONFORMING",
        "unknown": null,
        "declared_version": 13,
        "observed_version": 13,
        "version": "EQUAL",
        "compared_to_version": 13,
        "identity": "OK",
        "differences": [],
        "truncated": 0
      },
      "reference": {
        "status": "NOT_DECLARED",
        "unknown": null,
        "binding_differences": [],
        "missing_keys": [],
        "extra_keys": [],
        "changed_keys": [],
        "truncated": 0
      },
      "backup": {
        "policy": "NOT_DECLARED",
        "locations": [
          {
            "kind": "DATABASE_SNAPSHOT",
            "state": "PRESENT",
            "count": 1,
            "newest_time": "2026-11-15T21:26:10.000Z"
          },
          {
            "kind": "PARTIAL_EXPORT",
            "state": "PRESENT",
            "count": 1,
            "newest_time": "2026-11-15T21:26:10.000Z"
          }
        ],
        "adjuncts_not_covered": [],
        "retained_generations": 0,
        "foreign": 0
      },
      "health": {
        "reachable": true,
        "readable": true
      },
      "extraction_truncated": false,
      "error": null
    }
  ]
};
/* eslint-enable */

const clone = (value) => JSON.parse(JSON.stringify(value));
const lane1Row = (role) => clone(LANE1_DATABASE_SUBJECT.database_rows.find((r) => r.role === role));

/** A Lane 1 row (an unknown role takes access's shape) with `extra` over it. */
function dbRow(role, extra = {}) {
  const base = lane1Row(role) || { ...lane1Row('access'), role };
  return { ...base, ...extra };
}

/** Lane 1's four stores, derived: access as served; assessment a deviation; governance an
 * informational reference; registry a missing file. */
function dbRows() {
  return [
    dbRow('access'),
    dbRow('assessment', { conformity: 'DRIFT', schema: { ...lane1Row('assessment').schema, conformity: 'NONCONFORMING',
      differences: ['table runs changed (columns, column:score)', 'index runs_by_task missing'], truncated: 3 } }),
    dbRow('governance', { reference: { ...lane1Row('governance').reference, status: 'CONFORMS',
      extra_keys: ['external_9'], changed_keys: ['internal_2: display_name'] } }),
    dbRow('registry', { presence: 'EXPECTED_MISSING', identity: null, observed_at: null, conformity: 'UNKNOWN',
      schema: { ...lane1Row('registry').schema, conformity: 'UNKNOWN', unknown: 'not_acquirable', observed_version: null,
        version: null, compared_to_version: null, identity: null },
      reference: { ...lane1Row('registry').reference, status: 'UNKNOWN', unknown: 'not_observed' },
      backup: { ...lane1Row('registry').backup, locations: [] },
      health: { reachable: false, readable: null } }),
  ];
}

function dbSubject(env = 'lane_1', rows = dbRows(), extra = {}) {
  return { ...clone(LANE1_DATABASE_SUBJECT), physical_id: env, database_rows: rows, conformity: 'DRIFT', ...extra };
}

const DB_ENTRY = { guard_id: 'database', physical_environment_id: 'lane_1', cadence: 'Weekly', last_due: null,
  last_run: null, catchup: false, next_due: '2026-12-07T03:00:00.000Z' };
const dbSchedule = (extra = {}) => ({ entries: [...SCHEDULE.entries, DB_ENTRY],
  database_schedule: { state: 'LOADED', findings: [] }, ...extra });
const withDb = (subjectDoc = dbSubject()) => {
  const doc = currentDoc();
  doc.subjects.unshift(subjectDoc);
  return doc;
};
const LANE1_UPDATED = LANE1_DATABASE_SUBJECT.last_success_at;
const GOV_SNAPSHOT = '2026-11-24T22:09:41.000Z';
const REG_SNAPSHOT = '2026-11-15T21:26:10.000Z';

/** Every string value inside a database subject (keys excluded), for the casing check. */
function innerStrings(value, out = []) {
  if (typeof value === 'string') out.push(value);
  else if (Array.isArray(value)) value.forEach((v) => innerStrings(v, out));
  else if (value && typeof value === 'object') Object.values(value).forEach((v) => innerStrings(v, out));
  return out;
}

test('database guard fixtures: the served shape — no fixture keeps a lowercase inner enum value', async () => {
  const d = await dbModelModule;
  const served = new Set(Object.values(d.SERVED).flatMap((set) => Object.keys(set.words)));
  const lowered = new Set([...served].map((v) => v.toLowerCase()));
  for (const [name, subjectDoc] of [['Lane 1 as committed', LANE1_DATABASE_SUBJECT], ['derived', dbSubject()]]) {
    const strings = innerStrings(subjectDoc.database_rows);
    assert.deepEqual(strings.filter((s) => lowered.has(s)), [], `${name}: no lowercase spelling of a served value`);
  }
  assert.equal(LANE1_DATABASE_SUBJECT.database_rows.length, 4);
  assert.deepEqual(LANE1_DATABASE_SUBJECT.database_rows.map((r) => [r.role, r.schema.conformity, r.reference.status,
    r.backup.policy, r.backup.locations.map((l) => `${l.kind}:${l.state}:${l.count}`).join(',')]), [
    ['access', 'CONFORMING', 'NOT_DECLARED', 'NOT_DECLARED', 'DATABASE_SNAPSHOT:ABSENT:0'],
    ['assessment', 'CONFORMING', 'NOT_DECLARED', 'NOT_DECLARED', 'DATABASE_SNAPSHOT:ABSENT:0'],
    ['governance', 'CONFORMING', 'CONFORMS', 'NOT_DECLARED', 'DATABASE_SNAPSHOT:PRESENT:1'],
    ['registry', 'CONFORMING', 'NOT_DECLARED', 'NOT_DECLARED', 'DATABASE_SNAPSHOT:PRESENT:1,PARTIAL_EXPORT:PRESENT:1'],
  ], 'the committed shape the page is tested against');
});

test('database guard model: the served values are the enum variants of the Observer\'s model.rs', async () => {
  const d = await dbModelModule;
  const rust = fs.readFileSync(path.join(ui, '..', '..', 'Epoptis', 'observer', 'src', 'state', 'model.rs'), 'utf8');
  const screaming = (variant) => variant.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toUpperCase();
  const enumBlock = (name) => {
    const match = rust.match(new RegExp(`#\\[serde\\(rename_all = "SCREAMING_SNAKE_CASE"\\)\\]\\s*pub enum ${name} \\{([^}]*)\\}`));
    assert.ok(match, `${name}: a SCREAMING_SNAKE_CASE enum in model.rs`);
    return match[1].replace(/\/\/[^\n]*/g, '').split(',').map((v) => v.trim()).filter(Boolean).map(screaming);
  };
  for (const [set, { enum: name, words }] of Object.entries(d.SERVED)) {
    assert.deepEqual(Object.keys(words).sort(), enumBlock(name).sort(), `${set} = ${name}`);
  }
  // Every enum a database row carries (DatabaseRow and its parts) is one of SERVED.
  const structs = ['DatabaseRow', 'DatabaseSchema', 'DatabaseReference', 'DatabaseBackup', 'BackupLocation', 'DatabaseHealth'];
  const enums = new Set([...rust.matchAll(/pub enum (\w+)/g)].map((m) => m[1]));
  const carried = new Set();
  for (const name of structs) {
    const body = rust.match(new RegExp(`pub struct ${name} \\{([^}]*)\\}`))[1];
    for (const m of body.matchAll(/pub \w+: ([\w<>]+)/g)) {
      for (const t of m[1].split(/[<>]/).filter(Boolean)) if (enums.has(t)) carried.add(t);
    }
  }
  assert.deepEqual([...carried].sort(), Object.values(d.SERVED).map((s) => s.enum).sort(),
    'a new enum-typed field of a database row needs its served values named');
});

test('database guard model: Lane 1 as served — Backup count, last, age; optional evidence; both detail notes', async () => {
  const d = await dbModelModule;
  const doc = withDb(clone(LANE1_DATABASE_SUBJECT));
  const rows = dbRowsOf(d, doc, DB_NOW);
  assert.deepEqual(rows.map((r) => [r.area, r.database, r.observed, r.declared, r.backup.text, r.backup.optional, r.status, r.optional]), [
    ['Os', 'access', '6', '6', 'None', true, 'OK', ['Backup']],
    ['Assessment Center', 'assessment', '7', '7', 'None', true, 'OK', ['Backup']],
    ['Os', 'governance', '7', '7', `1 · ${shortTimeOf(GOV_SNAPSHOT)} · 6 d`, true, 'OK', ['Backup']],
    ['Os', 'registry', '13', '13', `1 · ${shortTimeOf(REG_SNAPSHOT)} · 15 d`, true, 'OK', ['Backup']],
  ]);
  const access = d.databaseDetail(rows[0], DB_NOW);
  const notes = access.flatMap((s) => s.notes.map((n) => n.text));
  assert.ok(notes.includes('Optional evidence. Informational: no owner declaration requires these to be equal.'),
    'the reference note (NOT_DECLARED)');
  assert.ok(notes.includes(d.DATABASE_TEXT.BACKUP_POLICY), 'the backup policy note (NOT_DECLARED)');
  const facts = (section) => Object.fromEntries(section.facts);
  assert.deepEqual(facts(access[0]), {
    Path: 'D:\\Gepetto_Os\\os_organism\\var\\data\\access\\access.db', File: 'Present',
    Observed: shortTimeOf('2026-12-01T02:42:13.389Z'),
    Environment: 'lane_1', 'Content digest': 'sha256:1efb22b8aa9b600d29df276f880a08a884cb5268583c94372bb330604dac5b43',
    'State root': 'd:\\gepetto_os\\gepetto\\var\\data', 'Active store root': 'd:\\gepetto_os\\gepetto\\var\\data',
    Release: 'None', Generation: 'None',
    Volume: `${String(8944735149335313082)} (beyond the browser's exact integer range)`,
    'File id': `${String(91479367430966579)} (beyond the browser's exact integer range)`,
    Size: '98304 bytes', Modified: shortTimeOf(new Date(Math.floor(1794777970326243100 / 1e6)).toISOString()),
  }, 'the binding as served (lowercase paths, "-" = None); u64 beyond 2^53 marked');
  assert.deepEqual(facts(access[1]), { Conformity: 'Conforming', 'Not established because': '–', 'Declared version': '6',
    'Observed version': '6', Version: 'Equal to the declaration', 'Compared to version': '6', 'Identity stamp': 'Ok' });
  assert.deepEqual(facts(access[2]), { Status: 'Not declared (no owner requires equality)', 'Not established because': '–' });
  assert.deepEqual(facts(access[3]), { Policy: 'Not declared',
    'Adjuncts not covered': 'pending_payloads: present beside the store, in no database snapshot (not assumed covered)',
    'Retained generations': '0', 'Foreign (never counted)': '0' }, 'counts as served');
  const registry = d.databaseDetail(rows[3], DB_NOW)[3];
  assert.deepEqual(registry.items.map((i) => [i.title, i.values]), [
    ['Database snapshots', ['State: Present', 'Count: 1', `Newest: ${shortTimeOf(REG_SNAPSHOT)} (15 d ago)`]],
    ['Partial exports', ['State: Present', 'Count: 1', `Newest: ${shortTimeOf(REG_SNAPSHOT)} (15 d ago)`]]]);
});

test('database guard model: derived from Lane 1 — informational reference, unversioned store, missing file', async () => {
  const d = await dbModelModule;
  const rows = dbRowsOf(d, withDb(), DB_NOW);
  assert.deepEqual(rows.map((r) => [r.database, r.observed, r.declared, r.status, r.optional]), [
    ['access', '6', '6', 'OK', ['Backup']],
    ['assessment', '7', '7', 'DEVIATION', ['Backup']],
    ['governance', '7', '7', 'OK', ['Reference differences', 'Backup']],
    ['registry', 'File missing', '13', 'UNKNOWN', ['Backup']],
  ]);
  const unversioned = dbRow('access', { schema: { ...lane1Row('access').schema, observed_version: null, version: 'UNVERSIONED' } });
  assert.equal(dbRowsOf(d, withDb(dbSubject('lane_1', [unversioned])), DB_NOW)[0].observed, 'Unversioned');
  assert.equal(dbRowsOf(d, withDb(dbSubject('lane_1', [dbRow('access', { presence: 'UNKNOWN' })])), DB_NOW)[0].observed,
    'Not inspectable');
  for (const [state, text] of [['UNREADABLE', 'Unreadable'], ['FOREIGN', 'Foreign'], ['EMPTY', 'None'], ['ABSENT', 'None']]) {
    const row = dbRow('access', { backup: { ...lane1Row('access').backup,
      locations: [{ kind: 'DATABASE_SNAPSHOT', state, count: 0, newest_time: null }] } });
    assert.equal(dbRowsOf(d, withDb(dbSubject('lane_1', [row])), DB_NOW)[0].backup.text, text, state);
  }
  const reference = d.databaseDetail(rows[2], DB_NOW)[2];
  assert.deepEqual(reference.items.map((i) => [i.title, i.values]), [['Binding differences', []], ['Missing keys', []],
    ['Extra keys', ['external_9']], ['Changed keys', ['internal_2: display_name']]]);
  assert.deepEqual(reference.notes.map((n) => n.text), ['Optional evidence. Informational: no owner declaration requires these to be equal.']);
});

test('database guard model: a value the page does not know is shown as served, never read as none, absent or conforming', async () => {
  const d = await dbModelModule;
  const m = await modelModule;
  const one = (extra) => dbRowsOf(d, withDb(dbSubject('lane_1', [dbRow('governance', extra)])), DB_NOW)[0];
  const gov = lane1Row('governance');
  // (case, row facts, expected)
  const presence = one({ presence: 'RELOCATED' });
  assert.equal(presence.observed, 'RELOCATED (unrecognised)');
  const state = one({ backup: { ...gov.backup, locations: [{ kind: 'DATABASE_SNAPSHOT', state: 'ARCHIVED', count: 2, newest_time: GOV_SNAPSHOT }] } });
  assert.equal(state.backup.text, 'ARCHIVED (unrecognised)', 'an unknown location state is not None');
  const kind = one({ backup: { ...gov.backup, locations: [{ kind: 'OFFSITE_COPY', state: 'PRESENT', count: 1, newest_time: GOV_SNAPSHOT }] } });
  assert.equal(kind.backup.text, 'OFFSITE_COPY (unrecognised)', 'an unknown location kind is not None');
  const policy = one({ backup: { ...gov.backup, policy: 'REQUIRED' } });
  assert.deepEqual([policy.backup.optional, policy.backup.note], [false, 'Policy REQUIRED (unrecognised)'],
    'an unknown policy is not optional evidence');
  const reference = one({ reference: { ...gov.reference, status: 'PARTIAL', extra_keys: ['x'] } });
  assert.ok(!reference.optional.includes('Reference differences'), 'an unknown reference status is not informational');
  const verdict = one({ conformity: 'MAYBE' });
  assert.equal(verdict.status, 'UNKNOWN', 'an unknown verdict is Not verifiable, never As declared');
  assert.equal(m.isIssue(verdict), true);
  const fresh = one({ freshness: 'LIVE' });
  assert.deepEqual([fresh.status, fresh.stale], ['STALE', true], 'an unknown freshness is not current');
  const version = one({ schema: { ...gov.schema, observed_version: null, version: 'SKEWED' } });
  assert.equal(version.observed, 'SKEWED (unrecognised)');
  const detail = d.databaseDetail(one({ schema: { ...gov.schema, conformity: 'PARTLY', identity: 'ODD' },
    reference: { ...gov.reference, status: 'PARTIAL' } }), DB_NOW);
  const facts = (section) => Object.fromEntries(section.facts);
  assert.deepEqual([facts(detail[1]).Conformity, facts(detail[1])['Identity stamp'], facts(detail[2]).Status],
    ['PARTLY (unrecognised)', 'ODD (unrecognised)', 'PARTIAL (unrecognised)']);
  assert.deepEqual([d.servedWord('backupKind', 'DATABASE_SNAPSHOT'), d.servedWord('backupKind', 'database_snapshot')],
    ['Database snapshots', 'database_snapshot (unrecognised)'], 'no second spelling is accepted silently');
});

test('database guard model: status — Deviation, Not verifiable, Not current never As declared; optional evidence is no issue', async () => {
  const d = await dbModelModule;
  const m = await modelModule;
  const rows = dbRowsOf(d, withDb(), DB_NOW);
  assert.deepEqual(rows.map((r) => [r.database, r.status, r.stale, m.isIssue(r)]), [
    ['access', 'OK', false, false], ['assessment', 'DEVIATION', false, true],
    ['governance', 'OK', false, false], ['registry', 'UNKNOWN', false, true]]);
  assert.deepEqual(m.countRows(rows), { deviations: 1, notVerifiable: 1, stale: 0 });
  for (const [name, extra, status, stale] of [
    ['conforming but historical', { historical: true }, 'STALE', true],
    ['conforming but STALE', { freshness: 'STALE' }, 'STALE', true],
    ['conforming but UNKNOWN freshness', { freshness: 'UNKNOWN' }, 'STALE', true],
    ['failed: kept historical with an error', { historical: true, conformity: 'UNKNOWN',
      error: { code: 'ACQUISITION_FAILED', detail: 'database is locked' } }, 'UNKNOWN', true],
    ['deviation of old facts', { historical: true, conformity: 'DRIFT' }, 'DEVIATION', true],
    ['truncated extraction', { conformity: 'UNKNOWN', extraction_truncated: true }, 'UNKNOWN', false],
  ]) {
    const [row] = dbRowsOf(d, withDb(dbSubject('lane_1', [dbRow('access', extra)])), DB_NOW);
    assert.deepEqual([row.status, row.stale], [status, stale], name);
    assert.notEqual(row.status, 'OK', `${name}: never As declared`);
    assert.equal(m.isIssue(row), true, `${name}: an issue`);
  }
  const [failed] = dbRowsOf(d, withDb(dbSubject('lane_1', [dbRow('access', { historical: true, conformity: 'UNKNOWN',
    error: { code: 'ACQUISITION_FAILED', detail: 'database is locked' } })])), DB_NOW);
  assert.equal(failed.detail, 'ACQUISITION_FAILED: database is locked');
  assert.deepEqual(m.filterRows(rows, { issues: true }).map((r) => r.database), ['assessment', 'registry']);
  assert.deepEqual(m.filterRows(rows, { issues: false }).map((r) => r.database), ['access', 'assessment', 'governance', 'registry']);
});

// The rows of one database subject and the own environment's line, through the
// functions the page and the tile serve (database-model.js subjectRows,
// database-environments.js environmentEntries/environmentRows/environmentLines).
function dbRowsOf(d, current, now) {
  return d.subjectRows(d.databaseSubject(current), now);
}

async function ownDatabaseLine(current, batch, schedule) {
  const e = await envModule;
  const data = { health: { roots: ALL_ROOTS, pause: null }, current: { current }, schedule, databases: null, errors: {} };
  const { entries } = e.environmentEntries(data);
  return e.environmentLines(entries, e.environmentRows(entries, DB_NOW), batch, schedule, (iso) => iso)
    .find((l) => l.own) || null;
}

test('database guard model: the own environment line, activity from /batch, the database schedule entry; none without an own environment', async () => {
  const d = await dbModelModule;
  assert.equal(d.ownEnvironment(withDb(), dbSchedule()), 'lane_1');
  assert.equal(d.ownEnvironment(currentDoc(), dbSchedule()), 'lane_1', 'never collected: the database schedule entry names it');
  assert.equal(d.ownEnvironment(currentDoc(), SCHEDULE), null, 'no own environment: no database subject, no database entry');
  assert.equal(await ownDatabaseLine(currentDoc(), null, SCHEDULE), null);
  const line = await ownDatabaseLine(withDb(), { queued: [], waiting: [] }, dbSchedule());
  assert.deepEqual([line.env, line.label, line.state, line.stateText, line.notVerifiableText, line.outdated, line.busy,
    line.updated, line.nextScan, line.cadence], ['lane_1', 'Development Lane 1', 'DEVIATION', '1 deviation',
    '1 not verifiable', false, false, LANE1_UPDATED, '2026-12-07T03:00:00.000Z', 'Weekly']);
  for (const batch of [{ queued: [{ guard: 'database', physical_id: 'lane_1' }], waiting: [] },
    { queued: [], waiting: [{ guard: 'database', physical_id: 'lane_1' }] }]) {
    assert.equal((await ownDatabaseLine(withDb(), batch, dbSchedule())).busy, true, 'a queued or waiting database batch');
  }
  assert.equal((await ownDatabaseLine(withDb(dbSubject('lane_1', dbRows(), { activity: 'RUNNING' })), null, dbSchedule())).busy, true);
  assert.equal((await ownDatabaseLine(withDb(), { queued: [{ guard: 'uv-world-root', physical_id: 'lane_1' }], waiting: [] },
    dbSchedule())).busy, false, 'a Dependency batch is no database activity');
  assert.equal((await ownDatabaseLine(withDb(), null, null)).cadence, null, '/schedule not read yet');
  assert.equal((await ownDatabaseLine(withDb(), null, { entries: SCHEDULE.entries })).cadence, 'No');
  // Never collected: no figure, no Updated; the served line says so by its availability word.
  const never = await ownDatabaseLine(currentDoc(), null, dbSchedule());
  assert.deepEqual([never.collected, never.state, never.stateText, never.updated, never.nextScan, never.cadence],
    [false, 'AVAILABILITY', 'No data yet', null, '2026-12-07T03:00:00.000Z', 'Weekly']);
  const stale = await ownDatabaseLine(withDb(dbSubject('lane_1', [dbRow('access', { historical: true })])), null, dbSchedule());
  assert.deepEqual([stale.state, stale.outdated], ['NO_DEVIATIONS', true]);
});

test('database guard model: the schedule callout names repair-database-schedule when unloadable; findings in any state', async () => {
  const d = await dbModelModule;
  assert.equal(d.scheduleNotice(dbSchedule()), null, 'LOADED, no finding');
  assert.equal(d.scheduleNotice({ entries: [], database_schedule: { state: 'ABSENT', findings: [] } }), null);
  assert.equal(d.scheduleNotice({ entries: [] }), null, 'an older Observer: no field');
  const broken = d.scheduleNotice({ entries: [], database_schedule: { state: 'UNLOADABLE',
    findings: ['schedule_database.json: not JSON (12 bytes)'] } });
  assert.deepEqual([broken.status, broken.text, broken.findingsTitle, broken.findings], ['degraded',
    'The database schedule file cannot be loaded, so database schedules are off. The operator repairs it with the Observer verb repair-database-schedule.',
    'Schedule entries that are never due:', ['schedule_database.json: not JSON (12 bytes)']]);
  const finding = d.scheduleNotice({ entries: [], database_schedule: { state: 'LOADED',
    findings: [{ guard_id: 'database', physical_environment_id: 'lane_2' }] } });
  assert.deepEqual([finding.status, finding.text, finding.findings], ['info', null, ['database@lane_2']]);
});

test('database guard model: the detail — sections in order; bounded evidence and notes marked', async () => {
  const d = await dbModelModule;
  const rows = dbRowsOf(d, withDb(), DB_NOW);
  const sections = d.databaseDetail(rows.find((r) => r.role === 'assessment'), DB_NOW);
  assert.deepEqual(sections.map((s) => s.title), ['Provenance', 'Schema', 'Reference', 'Backup and recovery', 'Health']);
  assert.deepEqual(sections[1].items, [{ title: 'Differences',
    values: ['table runs changed (columns, column:score)', 'index runs_by_task missing'], more: '3 more not listed (bounded)' }]);
  assert.equal(Object.fromEntries(sections[1].facts).Conformity, 'Nonconforming');
  const registry = d.databaseDetail(rows.find((r) => r.role === 'registry'), DB_NOW);
  assert.deepEqual(Object.fromEntries(registry[4].facts), { Reachable: 'No', Readable: 'Not attempted' });
  assert.equal(Object.fromEntries(registry[0].facts).File, 'Missing');
  assert.deepEqual(registry[3].items, [], 'no location served');
  const cut = d.databaseDetail(dbRowsOf(d, withDb(dbSubject('lane_1', [dbRow('access', { conformity: 'UNKNOWN',
    extraction_truncated: true, historical: true, error: { code: 'ACQUISITION_FAILED', detail: 'bound' },
    reference: { ...lane1Row('access').reference, truncated: 12 } })])), DB_NOW)[0], DB_NOW);
  assert.deepEqual(cut[0].notes.map((n) => n.status), ['stale', 'offline', 'degraded']);
  assert.ok(cut[2].notes.some((n) => n.text === 'Keys: 12 more not listed (bounded).'));
  const odd = d.databaseDetail({ ...rows[0], record: { ...rows[0].record, binding: 'not|six' } }, DB_NOW);
  assert.deepEqual(odd[0].facts.find(([l]) => l === 'Binding'), ['Binding', 'not|six'], 'an unexpected binding text is shown whole');
});

/** The view over a Database Guard world (its own read client). */
async function openDatabaseView({ current = withDb(), schedule = dbSchedule(), batch = null, answer = ready(),
  access = fakeAccess() } = {}) {
  const { createGuardsView } = await viewModule;
  const doc = fakeDocument();
  const root = doc.createElement('div');
  const platform = fakePlatform();
  const client = {
    calls: [], answer, current_: current, schedule_: schedule, batch_: batch || { active: false, queued: [], waiting: [] },
    async health() { this.calls.push('health'); return this.answer; },
    async batch() { this.calls.push('batch'); return this.batch_; },
    async current() { this.calls.push('current'); return { current: this.current_ }; },
    async schedule() { this.calls.push('schedule'); return this.schedule_; },
  };
  const view = createGuardsView({ observerClient: client, accessClient: access, platform });
  view.mount(root);
  view.activate({ isCurrent: () => true });
  await settle(); await settle(); await settle();
  return { view, root, doc, platform, client, access };
}
const dbTile = (root) => all(root, (n) => n.attributes['data-guard'] === 'database')[0];
const dbPage = (root) => all(root, (n) => hasClass(n, 'guards-database'))[0];
const dbRowsShown = (root) => all(dbPage(root), (n) => n.tagName === 'TBODY')[0].children
  .map((tr) => tr.children.map((td) => (td.children[0] && td.children[0].className === 'os-strip'
    ? td.children[0].children.map((c) => c.textContent).join('+') : td.textContent)));
const dbDetail = (root) => all(root, (n) => hasClass(n, 'guards-db-detail'))[0];
const dbBody = (root) => all(root, (n) => hasClass(n, 'guards-db-body'))[0];

test('Database Guard page: the tile, the own environment label, the Dependency page environment filter, the columns, Issues by default', async () => {
  const { view, root } = await openDatabaseView();
  assert.equal(all(dbTile(root), (n) => hasClass(n, 'os-card-title'))[0].textContent, 'Database Guard');
  assert.deepEqual(all(dbTile(root), (n) => hasClass(n, 'guards-tile-line')).map((n) => [n.children[0].textContent, badges(n)]),
    [['Development Lane 1', ['degraded:1 deviation', `info:${UPDATED(LANE1_UPDATED)}`]]],
    'the tile: the own environment line');
  dbTile(root).dispatch('click');
  assert.equal(view.getLevel(), 'database');
  assert.equal(visibleIn(dbPage(root)), true);
  assert.equal(visibleIn(level(root, 'guard')), false, 'the Dependency page stays hidden');
  const page = dbPage(root);
  assert.equal(all(page, (n) => n.tagName === 'H2')[0].textContent, 'Database Guard');
  const li = all(page, (n) => n.tagName === 'LI' && n.attributes['data-env'] === 'lane_1')[0];
  assert.equal(li.children[0].textContent, 'Development Lane 1', 'the own environment as a label');
  assert.deepEqual(badges(li.children[1]), ['degraded:1 deviation', 'unknown:1 not verifiable']);
  assert.equal(li.children[2].textContent, UPDATED(LANE1_UPDATED), 'the last observation time');
  assert.equal(li.children[3].textContent, `Next scan ${shortTimeOf('2026-12-07T03:00:00.000Z')}`);
  assert.ok(all(page, (n) => n.tagName === 'P' && n.textContent === 'As declared means the binding checks passed at the last observation; it is not continuous coverage.').length === 1);
  assert.deepEqual(options(byAria(page, 'Filter databases by environment')),
    ['All', 'Production', 'Development', 'Development Lane 1', 'Development Lane 2'],
    'the Dependency page Environment filter');
  assert.deepEqual(all(page, (n) => n.tagName === 'TH' && n.attributes.scope === 'col' && n.textContent)
    .map((n) => n.textContent).slice(0, 7), ['Environment', 'Area', 'Database', 'Observed', 'Declared', 'Backup', 'Status']);
  assert.deepEqual(dbRowsShown(root), [
    ['Development Lane 1', 'Assessment Center', 'assessment', '7', '7', `None${'Optional evidence'}`, 'Deviation'],
    ['Development Lane 1', 'Os', 'registry', 'File missing', '13', `None${'Optional evidence'}`, 'Not verifiable'],
  ], 'Issues by default');
  pick(byAria(page, 'Filter databases by status'), 'all');
  assert.deepEqual(dbRowsShown(root).map((r) => [r[2], r[6]]), [['access', 'As declared'], ['assessment', 'Deviation'],
    ['governance', 'As declared+Reference: optional evidence'], ['registry', 'Not verifiable']]);
  view.dispose();
});

test('Database Guard page: a figure sets Issues; the counting rule of the Dependency page; Not current shown', async () => {
  const { view, root, client, platform } = await openDatabaseView();
  dbTile(root).dispatch('click');
  const page = dbPage(root);
  pick(byAria(page, 'Filter databases by status'), 'all');
  byAria(page, 'Show the 1 not verifiable databases of Development Lane 1').dispatch('click');
  assert.equal(byAria(page, 'Filter databases by status').value, 'issues');
  assert.deepEqual(dbRowsShown(root).map((r) => r[2]), ['assessment', 'registry']);
  client.current_ = withDb(dbSubject('lane_1', [dbRow('access', { historical: true })], { conformity: 'CONFORMS' }));
  client.answer = ready({ generation: 8 });
  await platform.fire();
  client.current_ = withDb(dbSubject('lane_1', [dbRow('governance', { historical: true })], { conformity: 'CONFORMS' }));
  client.answer = ready({ generation: 9 });
  await platform.fire();
  assert.deepEqual(dbRowsShown(root), [['Development Lane 1', 'Os', 'governance', '7', '7', `1 · ${shortTimeOf(GOV_SNAPSHOT)} · 0 s${'Optional evidence'}`, 'Not current']],
    'stale facts: Not current, an issue, never As declared');
  assert.ok(badges(all(page, (n) => n.tagName === 'LI')[0]).includes('stale:Not current'));
  view.dispose();
});

test('Database Guard page: the detail — selected region, heading names the database, sections; Back to results keeps selection, filter and scroll; no request', async () => {
  const { view, root, client, doc, access } = await openDatabaseView();
  dbTile(root).dispatch('click');
  const page = dbPage(root);
  pick(byAria(page, 'Filter databases by status'), 'all');
  const wrap = byAria(page, 'Database rows');
  wrap.scrollTop = 120;
  assert.equal(dbDetail(root).hidden, true, 'no detail before a selection');
  client.calls.length = 0;
  byAria(page, 'Show the evidence of governance in Development Lane 1').dispatch('click');
  assert.deepEqual(client.calls, [], 'opening the detail sends no request');
  const detail = dbDetail(root);
  assert.equal(visibleIn(detail), true);
  assert.ok(hasClass(dbBody(root), 'guards-db-detail-open'), 'the detail region beside the results');
  const heading = all(detail, (n) => n.tagName === 'H3')[0];
  assert.equal(heading.textContent, 'governance · Os · Development Lane 1');
  assert.equal(doc.focused, heading, 'focus moves to the detail heading');
  assert.equal(byAria(page, 'Show the evidence of governance in Development Lane 1').attributes['aria-pressed'], 'true', 'the selected state is visible');
  assert.deepEqual(all(detail, (n) => n.tagName === 'H4').map((n) => n.textContent),
    ['Source', 'Provenance', 'Schema', 'Reference', 'Backup and recovery', 'Health']);
  assert.ok(detail.textContent.includes('Optional evidence. Informational: no owner declaration requires these to be equal.'));
  assert.ok(detail.textContent.includes('external_9'));
  assert.ok(all(detail, (n) => n.tagName === 'SELECT' || (n.tagName === 'BUTTON' && n.textContent !== 'Back to results')).length === 0,
    'read only: no control but Back to results');
  button(page, 'Back to results').dispatch('click');
  assert.deepEqual(client.calls, [], 'closing the detail sends no request');
  assert.deepEqual(access.sent, [], 'no scan, schedule or recovery from opening or closing the detail');
  assert.equal(dbDetail(root).hidden, true);
  assert.equal(hasClass(dbBody(root), 'guards-db-detail-open'), false);
  assert.equal(byAria(page, 'Filter databases by status').value, 'all', 'the filter stays');
  assert.equal(wrap.scrollTop, 120, 'the scroll stays');
  assert.equal(byAria(page, 'Show the evidence of governance in Development Lane 1').attributes['aria-pressed'], 'true', 'the selection stays');
  assert.equal(doc.focused, byAria(page, 'Show the evidence of governance in Development Lane 1'), 'focus returns to the row');
  view.dispose();
});

test('Database Guard page: the selection survives a refresh; a database no longer reported never shows another record\'s evidence', async () => {
  const { view, root, client, platform } = await openDatabaseView();
  dbTile(root).dispatch('click');
  const page = dbPage(root);
  pick(byAria(page, 'Filter databases by status'), 'all');
  byAria(page, 'Show the evidence of assessment in Development Lane 1').dispatch('click');
  client.answer = ready({ generation: 8 });
  const changed = dbRows();
  changed[1] = dbRow('assessment', { conformity: 'DRIFT', schema: { ...changed[1].schema, differences: ['view x extra ()'] } });
  client.current_ = withDb(dbSubject('lane_1', changed));
  await platform.fire();
  assert.equal(all(dbDetail(root), (n) => n.tagName === 'H3')[0].textContent, 'assessment · Assessment Center · Development Lane 1');
  assert.ok(dbDetail(root).textContent.includes('view x extra ()'), 'the refreshed evidence of the same database');
  assert.ok(!dbDetail(root).textContent.includes('table runs changed'), 'the earlier evidence is gone');
  // The selected database is no longer reported: named as such, no evidence, never another record.
  client.answer = ready({ generation: 9 });
  client.current_ = withDb(dbSubject('lane_1', [dbRow('access'), dbRow('governance')]));
  await platform.fire();
  const detail = dbDetail(root);
  assert.equal(all(detail, (n) => n.tagName === 'H3')[0].textContent, 'assessment · Development Lane 1',
    'the removed record named with its environment');
  assert.ok(detail.textContent.includes('This database is no longer reported by the Observer. Its evidence is not shown.'));
  assert.equal(all(detail, (n) => n.tagName === 'H4').length, 0, 'no evidence section');
  assert.ok(!/access|governance/.test(detail.textContent), 'never another record\'s evidence');
  view.dispose();
});

test('Database Guard page: Scan and schedule send guard database; Recover is the store-wide recovery; outcomes through the existing mapping', async () => {
  const { view, root, access, platform, client } = await openDatabaseView({
    batch: { active: true, queued: [{ guard: 'database', physical_id: 'lane_1' }], waiting: [] } });
  dbTile(root).dispatch('click');
  const page = dbPage(root);
  assert.ok(badges(all(page, (n) => n.tagName === 'LI')[0]).includes('info:Scanning'), 'activity from /batch');
  assert.equal(byAria(page, 'Database schedule of Development Lane 1').value, 'Weekly', 'the database entry of /schedule');
  byAria(page, 'Scan the databases of Development Lane 1').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'lane_1', mode: 'normal', guard: 'database' }]]);
  access.answer(200, { status: 'success', outcome: 'QUEUED', targets: [{ target: 'lane_1' }] });
  await settle();
  pick(byAria(page, 'Database schedule of Development Lane 1'), 'Daily');
  assert.deepEqual(access.sent[1], ['configure-schedule', { scope: 'lane_1', cadence: 'Daily', guard: 'database' }]);
  access.answer(200, { status: 'success', outcome: 'SCHEDULED', targets: [{ target: 'lane_1', next_due: null }] });
  await settle();
  // (answer, badge word, text) through actionOutcome
  for (const [body, http, word, text] of [
    [{ status: 'refused', failure: 'observer_refused', reason: 'FOREIGN_SCOPE', detail: 'database requests take only the own environment' },
      200, 'Refused', 'Refused: FOREIGN_SCOPE: database requests take only the own environment'],
    [{ status: 'refused', failure: 'observer_refused', reason: 'GUARD_NOT_ENABLED', detail: 'database scans of lane_1 are not enabled' },
      200, 'Refused', 'Refused: GUARD_NOT_ENABLED: database scans of lane_1 are not enabled'],
    [{ status: 'refused', failure: 'observer_refused', reason: 'NOT_CONFIGURED', detail: 'no own environment' },
      200, 'Refused', 'Refused: NOT_CONFIGURED: no own environment'],
    [{ status: 'refused', failure: 'observer_busy', reason: 'BATCH_ACTIVE' }, 200, 'Busy',
      'Busy: the Observer is collecting; nothing was queued'],
    [{ status: 'denied', reason: 'cluster_not_granted' }, 403, 'Refused by system policy',
      'Refused by system policy: the Observer controls are system-managed, not granted in Governance.'],
  ]) {
    byAria(page, 'Scan the databases of Development Lane 1').dispatch('click');
    access.answer(http, body);
    await settle();
    const outcome = all(page, (n) => hasClass(n, 'guards-outcome'))[0];
    assert.equal(outcome.children[0].textContent, word, body.reason);
    assert.equal(outcome.children[1].textContent, text, body.reason);
  }
  assert.ok(access.sent.slice(2).every(([route, b]) => route === 'request-scan' && b.guard === 'database'));
  // A paused store: shown as on the Dependency page; Recover sends the existing store-wide body.
  client.answer = { ...ready({ readiness: 'PAUSED', generation: 8, pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' };
  await platform.fire();
  const notice = all(page, (n) => hasClass(n, 'guards-db-notice'))[0];
  assert.match(notice.textContent, /The Observer is paused \(STORE_FAILED\): it records nothing new\./);
  assert.equal(byAria(page, 'Scan the databases of Development Lane 1').disabled, true, 'no scan while paused');
  const recover = all(page, (n) => hasClass(n, 'guards-db-recover'))[0];
  assert.equal(visibleIn(recover), true);
  recover.dispatch('click');
  assert.deepEqual(access.sent[access.sent.length - 1], ['request-scan', { scope: 'all', mode: 'recovery' }],
    'the same body as on the Dependency page');
  view.dispose();
});

test('Database Guard page: the schedule callout (unloadable, findings) names repair-database-schedule', async () => {
  const { view, root } = await openDatabaseView({ schedule: dbSchedule({ database_schedule: { state: 'UNLOADABLE',
    findings: ['schedule_database.json: not JSON (12 bytes)'] } }) });
  dbTile(root).dispatch('click');
  const callout = all(dbPage(root), (n) => hasClass(n, 'guards-db-schedule-notice'))[0];
  assert.equal(visibleIn(callout), true);
  assert.equal(callout.children[0].attributes['data-status'], 'degraded');
  assert.match(callout.textContent, /repair-database-schedule/);
  assert.match(callout.textContent, /Schedule entries that are never due:schedule_database\.json: not JSON \(12 bytes\)/);
  view.dispose();
  const loaded = await openDatabaseView();
  dbTile(loaded.root).dispatch('click');
  assert.equal(all(dbPage(loaded.root), (n) => hasClass(n, 'guards-db-schedule-notice'))[0].hidden, true, 'LOADED: no callout');
  loaded.view.dispose();
});

test('Database Guard page: no own environment, or not observed yet, says so and offers no row', async () => {
  const none = await openDatabaseView({ current: currentDoc(), schedule: SCHEDULE });
  assert.equal(all(dbTile(none.root), (n) => hasClass(n, 'guards-tile-line')).length, 0, 'the tile has no line');
  dbTile(none.root).dispatch('click');
  const page = dbPage(none.root);
  const message = all(page, (n) => hasClass(n, 'guards-db-message'))[0];
  assert.equal(visibleIn(message), true);
  assert.equal(message.textContent, 'This Observer has no own environment, so it observes no database. Nothing is shown and nothing can be scanned.');
  assert.equal(all(page, (n) => hasClass(n, 'guards-db-upper'))[0].hidden, true, 'no line, no Scan, no schedule');
  assert.equal(dbBody(none.root).hidden, true, 'no row');
  none.view.dispose();
  const never = await openDatabaseView({ current: currentDoc(), schedule: dbSchedule() });
  dbTile(never.root).dispatch('click');
  const message2 = all(dbPage(never.root), (n) => hasClass(n, 'guards-db-message'))[0];
  assert.equal(message2.textContent, 'No database of this environment has been observed yet.');
  assert.equal(dbBody(never.root).hidden, true);
  assert.equal(visibleIn(all(dbPage(never.root), (n) => hasClass(n, 'guards-db-upper'))[0]), true, 'Scan stays offered');
  never.view.dispose();
});

test('Database Guard page: the same read loop — no extra request or poll; the Dependency page is unchanged beside it', async () => {
  const dep = await openDatabaseView();
  dep.client.calls.length = 0;
  enter(dep.root);
  dep.client.answer = ready({ generation: 8 });
  await dep.platform.fire();
  await dep.platform.fire();
  const depCalls = dep.client.calls.slice();
  const depTimers = Array.from(dep.platform.timers.values()).map((t) => t.ms);
  dep.view.dispose();
  const db = await openDatabaseView();
  db.client.calls.length = 0;
  dbTile(db.root).dispatch('click');
  db.client.answer = ready({ generation: 8 });
  await db.platform.fire();
  await db.platform.fire();
  assert.deepEqual(db.client.calls, depCalls, 'the same reads over two ticks on either page');
  assert.deepEqual(Array.from(db.platform.timers.values()).map((t) => t.ms), depTimers,
    'one timer chain at the same interval: no extra poll');
  assert.deepEqual(bodyRows(db.root), [], 'the Dependency list is not drawn while the Database page is shown');
  byAria(dbPage(db.root), 'Back to Epoptis Observer').dispatch('click');
  enter(db.root);
  assert.ok(!bodyRows(db.root).some((r) => r.includes('database')), 'no database row on the Dependency page');
  db.view.dispose();
});

test('database guard actions: the bodies carry guard database; without a guard they are unchanged; another guard is not sent', async () => {
  const a = await actionsModule;
  assert.deepEqual(a.scanBody('lane_1', 'database'), { scope: 'lane_1', mode: 'normal', guard: 'database' });
  assert.deepEqual(a.scanBody('all', 'database'), { scope: 'all', mode: 'normal', guard: 'database' });
  assert.deepEqual(a.scheduleBody('lane_1', 'Monthly', 'database'), { scope: 'lane_1', cadence: 'Monthly', guard: 'database' });
  assert.deepEqual(a.scanBody('lane_1'), { scope: 'lane_1', mode: 'normal' }, 'the Dependency body is unchanged');
  assert.deepEqual(a.scheduleBody('lane_1', 'Daily'), { scope: 'lane_1', cadence: 'Daily' });
  assert.equal(a.scanBody('lane_1', 'uv-world-root'), null, 'only the guards the page names');
  assert.equal(a.scheduleBody('lane_1', 'Mixed', 'database'), null);
  assert.deepEqual(a.recoverBody(), { scope: 'all', mode: 'recovery' }, 'Recover stays store-wide');
});

// --- the Database Guard across environments (BL-194 B1-7) --------------------------
// Fixtures are served /databases answers (fixtures/databases/):
//   lane1-live.json        Lane 1's Observer, live, 2026-12-01T11:40Z:
//                          own lane_1 OBSERVED, production and lane_2 UNREACHABLE;
//   three-observed.json    the production instance of the Observer's own test
//                          three_observers_exchange_…: all three OBSERVED (two relayed);
//   not-current.json       lane-1 of a_stopped_peer_…: lane_2 NOT_CURRENT,
//                          production NOT_CONFIGURED (no root);
//   older-and-paused.json  lane-1 of a_paused_peer_and_an_older_peer_…: production
//                          NOT_SUPPORTED (state schema 4), lane_2 PAUSED, own NOT_OBSERVED_YET;
//   not-observed-yet.json  lane-1 at the start of three_observers_…: NOT_OBSERVED_YET, UNREACHABLE.
// Derived here (the Observer's tests cannot produce them): OBSERVATION_FAILED,
// NOT_VERIFIABLE, PAUSED with an attributed subject, an unknown state.

const envModule = load('views/guards/database-environments.js');
const servedFixture = (name) =>
  JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures', 'databases', name), 'utf8'));
const ALL_ROOTS = ['production', 'lane_1', 'lane_2'];

/** One entry of a served answer replaced by `change(entry)`. */
function deriveEntry(doc, environment, change) {
  const copy = JSON.parse(JSON.stringify(doc));
  copy.environments = copy.environments.map((e) => (e.environment === environment ? change(e) : e));
  return copy;
}

/** The view over a world whose own Observer serves `databases` (or answers 404 when `null`). */
async function openRelayView({ databases, roots = ALL_ROOTS, current = currentDoc(), schedule = dbSchedule(),
  answer = ready({ roots }), access = fakeAccess() } = {}) {
  const { createGuardsView } = await viewModule;
  const doc = fakeDocument();
  const root = doc.createElement('div');
  const platform = fakePlatform();
  const client = {
    calls: [], answer, current_: current, schedule_: schedule, databases_: databases,
    batch_: { active: false, queued: [], waiting: [] },
    async health() { this.calls.push('health'); return this.answer; },
    async batch() { this.calls.push('batch'); return this.batch_; },
    async current() { this.calls.push('current'); return { current: this.current_ }; },
    async schedule() { this.calls.push('schedule'); return this.schedule_; },
    async databases() {
      this.calls.push('databases');
      if (this.databases_ === null) throw Object.assign(new Error('HTTP 404'), { status: 404 });
      return this.databases_;
    },
  };
  const view = createGuardsView({ observerClient: client, accessClient: access, platform });
  view.mount(root);
  view.activate({ isCurrent: () => true });
  await settle(); await settle(); await settle();
  dbTile(root).dispatch('click');
  return { view, root, doc, platform, client, access, page: dbPage(root) };
}

const envLine = (page, env) => all(page, (n) => n.tagName === 'LI' && n.attributes['data-env'] === env)[0];
// The line's actions (a figure badge is a filter, not an action).
const lineControls = (li) => all(li, (n) => (n.tagName === 'BUTTON' && !hasClass(n, 'os-badge-button')) || n.tagName === 'SELECT');

test('database environments: the poller reads /databases once per accepted tick, from the own Observer only; a 404 is not asked again until another Observer start', async () => {
  const { createGuardsPoller } = await pollerModule;
  const platform = fakePlatform();
  let health = ready();
  let answer = servedFixture('three-observed.json');
  const calls = [];
  const client = {
    async health() { calls.push('health'); return health; },
    async batch() { calls.push('batch'); return { active: false, queued: [], waiting: [] }; },
    async current() { calls.push('current'); return { current: currentDoc() }; },
    async schedule() { calls.push('schedule'); return SCHEDULE; },
    async databases() {
      calls.push('databases');
      if (answer === null) throw Object.assign(new Error('HTTP 404'), { status: 404 });
      return answer;
    },
  };
  const states = [];
  const poller = createGuardsPoller({ client, platform, onUpdate: (s) => states.push(s) });
  poller.start();
  await settle(); await settle();
  assert.deepEqual(calls, ['health', 'batch', 'current', 'schedule', 'databases'], 'first tick');
  assert.equal(states.at(-1).databases.instance, 'production');
  calls.length = 0;
  await platform.fire();
  assert.deepEqual(calls, ['health', 'batch', 'databases'], 'a tick of the same generation: one more read');
  answer = null;
  calls.length = 0;
  await platform.fire();
  assert.deepEqual(calls, ['health', 'batch', 'databases']);
  assert.equal(states.at(-1).errors.databases.status, 404);
  calls.length = 0;
  await platform.fire();
  assert.deepEqual(calls, ['health', 'batch'], 'an Observer without /databases is not asked again');
  health = ready({ start_id: '2-2' });
  answer = servedFixture('three-observed.json');
  calls.length = 0;
  await platform.fire();
  assert.ok(calls.includes('databases'), 'another Observer process is asked again');
  assert.deepEqual(Array.from(platform.timers.values()).map((t) => t.ms), [5000], 'one timer chain, the same interval');
  poller.stop();

  // The real client: GET /databases on the own Observer's base only.
  const { ObserverClient } = await clientModule;
  const asked = [];
  const real = new ObserverClient({
    location: PAGE,
    fetch: async (url, init) => { asked.push([url, init.method]); return { status: 200, json: async () => ({ environments: [] }) }; },
    now: () => 7,
  });
  await real.databases();
  assert.deepEqual(asked, [['http://127.0.0.1:18900/databases?_=7', 'GET']]);
});

test('database retrieval: retained relay leaves counts and Issues, keeps attribution and recovers in place', async () => {
  const doc = servedFixture('three-observed.json');
  const { view, page, root, client, platform } = await openRelayView({ databases: doc });
  const status = byAria(page, 'Filter databases by status');
  pick(status, 'all');
  byAria(page, 'Show the evidence of governance in Development Lane 2').dispatch('click');
  const original = dbRowsShown(root);
  const read = client.databases;
  client.databases = async () => { throw new Error('transport'); };
  await platform.fire();
  assert.equal(dbRowsShown(root).length, original.length);
  assert.ok(dbRowsShown(root).every((r) => r[6].includes('Not current') && !r[6].includes('As declared')));
  assert.deepEqual(badges(envLine(page, 'lane_2').children[1]), ['stale:Last known']);
  assert.match(dbDetail(root).textContent, /lane-2 Observer/);
  assert.match(dbDetail(root).textContent, /databases read failed/);
  assert.match(dbDetail(root).textContent, /Last reported state was Observed/);
  assert.doesNotMatch(dbDetail(root).textContent, /has not answered|404/);
  pick(status, 'issues');
  assert.deepEqual(dbRowsShown(root), []);
  byAria(page, 'Back to Epoptis Observer').dispatch('click');
  assert.doesNotMatch(dbTile(root).textContent, /No deviations/);
  assert.equal(badges(dbTile(root)).filter((b) => b === 'stale:Last known').length, 3);
  dbTile(root).dispatch('click');
  client.databases = read;
  await platform.fire();
  assert.deepEqual(dbRowsShown(root).map((r) => r[0]), ['Production', 'Development Lane 1', 'Development Lane 2']);
  assert.doesNotMatch(dbDetail(root).textContent, /read failed/);
  assert.ok(badges(envLine(page, 'lane_2')).includes('healthy:No deviations'));
  client.databases_ = null;
  await platform.fire();
  assert.match(dbDetail(root).textContent, /404/);
  assert.deepEqual(dbRowsShown(root), []);
  pick(status, 'all');
  assert.equal(dbRowsShown(root).length, original.length);
  client.answer = ready({ roots: ALL_ROOTS, start_id: '3-3' });
  client.current = async () => { throw new Error('initial current read failed'); };
  client.databases_ = servedFixture('lane1-live.json');
  await platform.fire();
  assert.ok(visibleIn(envLine(page, 'lane_1')));
  assert.ok(badges(envLine(page, 'lane_1')).includes('healthy:No deviations'));
  assert.doesNotMatch(dbDetail(root).textContent, /404|lane-2 Observer/);
  view.dispose();
});

test('database retrieval: 404 latches history, own fallback needs a successful current read, reset clears peers', async () => {
  const { view, page, client, platform, root } = await openRelayView({
    databases: servedFixture('lane1-live.json'), current: withDb(),
  });
  const current = client.current;
  client.current = async () => { throw new Error('transport'); };
  client.answer = ready({ roots: ALL_ROOTS, generation: 8 });
  await platform.fire();
  assert.ok(badges(envLine(page, 'lane_1')).includes('healthy:No deviations'),
    'successful conforming relay survives failed current refresh');
  assert.deepEqual(dbRowsShown(root), [], 'conforming relay has no Issues');
  client.databases_ = null;
  await platform.fire();
  assert.deepEqual(dbRowsShown(root), []);
  assert.match(page.textContent, /404/);
  assert.ok(badges(envLine(page, 'lane_1')).includes('stale:Last known'));
  client.calls.length = 0;
  client.current = current;
  await platform.fire();
  assert.ok(!client.calls.includes('databases'));
  assert.ok(dbRowsShown(root).length > 0);
  assert.ok(dbRowsShown(root).every((r) => r[0] === 'Development Lane 1'));
  assert.equal(all(page, (n) => n.tagName === 'LI' && n.attributes['data-env'] === 'lane_1').length, 1);
  client.answer = ready({ roots: ALL_ROOTS, start_id: '2-2' });
  await platform.fire();
  assert.ok(client.calls.includes('databases'));
  assert.equal(envLine(page, 'production'), undefined);
  client.current = async () => { throw new Error('offline'); };
  client.answer = ready({ roots: ALL_ROOTS, start_id: '2-2', generation: 9 });
  await platform.fire();
  assert.deepEqual(dbRowsShown(root), []);
  pick(byAria(page, 'Filter databases by status'), 'all');
  assert.ok(dbRowsShown(root).length > 0);
  assert.ok(dbRowsShown(root).every((r) => r[6].includes('Not current')));
  view.dispose();
});

test('database retrieval: failed reads exclude even fresh source rows without rewriting their evidence', async () => {
  const d = await envModule;
  const databases = servedFixture('three-observed.json');
  const data = { databases, health: { roots: ALL_ROOTS }, errors: { databases: new Error('offline') } };
  const { entries, status } = d.environmentEntries(data);
  assert.equal(status, 'unread');
  assert.ok(entries.every((e) => e.state === 'OBSERVED' && e.conformity === null));
  const rows = d.environmentRows(entries, Date.parse('2026-12-01T12:00:00Z'));
  assert.ok(rows.some((r) => r.record.freshness === 'FRESH'));
  assert.ok(rows.every((r) => !r.counted && r.stale && r.status !== 'OK'));
  assert.deepEqual(d.countedFigures(rows), { deviations: 0, notVerifiable: 0, stale: 0 });
  assert.ok(d.environmentLines(entries, rows).every((l) => !l.collected && l.availability));
});

test('database environments: one line per configured environment in the Dependency order; the own line alone has Scan, schedule and Recover; another names its Observer and has no control', async () => {
  const { view, page, root } = await openRelayView({ databases: servedFixture('three-observed.json') });
  assert.deepEqual(all(page, (n) => n.tagName === 'LI').map((li) => li.attributes['data-env']),
    ['production', 'lane_1', 'lane_2']);
  const own = envLine(page, 'production');
  assert.deepEqual(lineControls(own).map((n) => n.attributes['aria-label']),
    ['Database schedule of Production', 'Scan the databases of Production']);
  for (const [env, instance] of [['lane_1', 'lane-1'], ['lane_2', 'lane-2']]) {
    const li = envLine(page, env);
    assert.deepEqual(lineControls(li), [], `${env}: observation only`);
    assert.equal(all(li, (n) => hasClass(n, 'guards-line-source'))[0].textContent, `Observed by the ${instance} Observer`);
  }
  // Figures per OBSERVED environment (counted rows): access UNKNOWN and not current.
  assert.deepEqual(badges(envLine(page, 'lane_1').children[1]),
    ['healthy:No deviations', 'unknown:1 not verifiable', 'stale:Not current']);
  assert.equal(envLine(page, 'lane_1').children[2].textContent, UPDATED('2026-12-01T11:49:48.454Z'),
    'the last observation time of that environment');
  // The tile: one line per environment, as the Dependency tile.
  byAria(page, 'Back to Epoptis Observer').dispatch('click');
  assert.deepEqual(all(dbTile(root), (n) => hasClass(n, 'guards-tile-line')).map((n) => [n.children[0].textContent, badges(n)[0]]),
    [['Production', 'healthy:No deviations'], ['Development Lane 1', 'healthy:No deviations'],
      ['Development Lane 2', 'healthy:No deviations']]);
  view.dispose();
});

test('database environments: an Observer without /databases leaves the page on the own environment and says the others are not reported', async () => {
  const { view, page, client, platform } = await openRelayView({ databases: null, current: withDb() });
  assert.deepEqual(all(page, (n) => n.tagName === 'LI').map((li) => li.attributes['data-env']), ['lane_1']);
  const callout = all(page, (n) => hasClass(n, 'guards-db-not-reported'))[0];
  assert.equal(visibleIn(callout), true);
  assert.equal(callout.textContent,
    'Other environments are not reported by this Observer (it serves no /databases); only the own environment is shown.');
  assert.ok(dbRowsShown(root_(page)).length > 0, 'the own rows from /current');
  client.calls.length = 0;
  client.answer = ready({ generation: 8 });
  await platform.fire();
  assert.ok(!client.calls.includes('databases'), 'not asked again');
  view.dispose();
});
// The page root of a page node (dbRowsShown takes the view root).
function root_(page) { let n = page; while (n.parentNode) n = n.parentNode; return n; }

test('database environments: every environment state has its own truthful words, no figures and no conformity', async () => {
  const words = (page, env) => {
    const li = envLine(page, env);
    return [badges(li.children[1]), all(li, (n) => hasClass(n, 'guards-line-source'))[0]?.textContent];
  };
  const base = servedFixture('three-observed.json');
  // (fixture, environment, badge, sentence, origin)
  const cases = [
    [servedFixture('lane1-live.json'), 'lane_2', 'unknown:No answer',
      "Observed by the lane-2 Observer. No answer from the lane-2 Observer since this page's Observer started. It may not be running, or it did not answer in time."],
    [servedFixture('not-current.json'), 'lane_2', 'stale:Not current',
      `Observed by the lane-2 Observer. Not current: the lane-2 Observer has not answered since ${shortTimeOf('2026-12-01T11:49:31.709Z')}. Its last observation, committed ${shortTimeOf('2026-12-01T11:49:21.424Z')}, is shown and not counted.`],
    [servedFixture('older-and-paused.json'), 'production', 'info:Not supported',
      'Observed by the production Observer. The production Observer is an older version (state schema 4) without the Database Guard.'],
    [servedFixture('older-and-paused.json'), 'lane_2', 'degraded:Paused',
      'Observed by the lane-2 Observer. The lane-2 Observer is paused (CORRUPT_STATE: current.json: not JSON: expected ident at line 1 column 2): what it last committed is frozen and not counted.'],
    [servedFixture('not-observed-yet.json'), 'production', 'info:No data yet',
      'Observed by the production Observer. No database observation of this environment yet.'],
    [deriveEntry(base, 'lane_2', (e) => ({ ...e, state: 'OBSERVATION_FAILED', conformity: null, subject: null,
      reason: 'COLLECTION_FAILED: collector failed: MACHINE_CONFIG: roots' })), 'lane_2', 'offline:Observation failed',
      'Observed by the lane-2 Observer. The database collection of this environment failed: COLLECTION_FAILED: collector failed: MACHINE_CONFIG: roots.'],
    [deriveEntry(base, 'lane_2', (e) => ({ ...e, state: 'NOT_VERIFIABLE', conformity: null, subject: null,
      reason: 'the answer names instance "lane-1", not the configured "lane-2"' })), 'lane_2', 'unknown:Not verifiable',
      'Observed by the lane-2 Observer. The answer for this environment could not be verified as the lane-2 Observer\'s own observation: the answer names instance "lane-1", not the configured "lane-2".'],
    [deriveEntry(base, 'lane_2', (e) => ({ ...e, state: 'STOLEN', subject: null })), 'lane_2', 'unknown:STOLEN (unrecognised)',
      'Observed by the lane-2 Observer. State STOLEN is not known to this page.'],
  ];
  for (const [databases, env, badge, sentence] of cases) {
    const roots = databases.environments.filter((e) => e.state !== 'NOT_CONFIGURED' || e.source).map((e) => e.environment);
    const { view, page } = await openRelayView({ databases, roots: ALL_ROOTS.filter((r) => roots.includes(r)) });
    const [shown, text] = words(page, env);
    assert.deepEqual(shown, [badge], `${env}: its state word only, no figure`);
    assert.equal(text, sentence);
    assert.ok(!/stopped|deviation|As declared/i.test(text), 'never claims stopped, never counts');
    view.dispose();
  }
  // NOT_CONFIGURED for a configured root no instance observes; the own NOT_OBSERVED_YET.
  const nobody = deriveEntry(base, 'lane_2', (e) => ({ ...e, source: null, instance: null, state: 'NOT_CONFIGURED',
    reason: 'no instance of the machine file observes this environment', conformity: null, subject: null,
    schema_version: null, generation: null, committed_at: null, received_at: null, checked_at: null }));
  const { view, page } = await openRelayView({ databases: nobody });
  assert.deepEqual(words(page, 'lane_2'), [['info:Not configured'],
    'No Observer instance of this machine observes this environment.'], 'no source instance named');
  view.dispose();
  const older = await openRelayView({ databases: servedFixture('older-and-paused.json') });
  assert.deepEqual(badges(envLine(older.page, 'lane_1').children[1]), ['info:No data yet'], 'the own line too');
  assert.equal(lineControls(envLine(older.page, 'lane_1')).length, 2, 'the own line keeps Scan and schedule');
  older.view.dispose();
});

test('database environments: rows of a NOT_CURRENT or PAUSED environment read Not current, never As declared, and are not counted', async () => {
  const d = await envModule;
  const notCurrent = servedFixture('not-current.json');
  const { view, page, root } = await openRelayView({ databases: notCurrent, roots: ['lane_1', 'lane_2'] });
  pick(byAria(page, 'Filter databases by status'), 'all');
  const lane2 = dbRowsShown(root).filter((r) => r[0] === 'Development Lane 2');
  assert.deepEqual(lane2.map((r) => [r[2], r[6]]), [['access', 'Not verifiable+Not current'], ['assessment', 'Not current'],
    ['governance', 'Not current'], ['registry', 'Not current']]);
  pick(byAria(page, 'Filter databases by status'), 'issues');
  assert.deepEqual(dbRowsShown(root).map((r) => [r[0], r[2]]), [['Development Lane 1', 'access']],
    'Issues: counted issues of OBSERVED environments only');
  assert.deepEqual(badges(envLine(page, 'lane_2').children[1]), ['stale:Not current'], 'no figures');
  view.dispose();
  // PAUSED with its attributed subject (derived from the NOT_CURRENT one).
  const paused = deriveEntry(notCurrent, 'lane_2', (e) => ({ ...e, state: 'PAUSED', reason: 'INTERRUPTED_ATTEMPT: x' }));
  const { entries } = d.environmentEntries({ health: { roots: ['lane_1', 'lane_2'] }, databases: paused, errors: {} });
  const rows = d.environmentRows(entries, Date.parse('2026-12-01T12:00:00.000Z'));
  const frozen = rows.filter((r) => r.env === 'lane_2');
  assert.equal(frozen.length, 4);
  assert.ok(frozen.every((r) => r.status !== 'OK' && r.stale && !r.counted), 'Not current, never As declared, not counted');
  assert.deepEqual(d.countedFigures(rows, ['lane_2']), { deviations: 0, notVerifiable: 0, stale: 0 }, 'never zero-as-conforming: nothing counted');
});

test('database environments: figures and Issues count OBSERVED environments, per environment and for the filter in effect; the Environment filter and Development are the Dependency page\'s', async () => {
  const d = await envModule;
  const m = await modelModule;
  assert.equal(d.environmentLines.length >= 0, true);
  const { view, page, root } = await openRelayView({ databases: servedFixture('three-observed.json') });
  assert.deepEqual(options(byAria(page, 'Filter databases by environment')),
    ['All', 'Production', 'Development', 'Development Lane 1', 'Development Lane 2']);
  const envsShown = () => Array.from(new Set(dbRowsShown(root).map((r) => r[0])));
  assert.deepEqual(envsShown(), ['Production', 'Development Lane 1', 'Development Lane 2'], 'All, Issues');
  pick(byAria(page, 'Filter databases by environment'), 'development');
  assert.deepEqual(envsShown(), ['Development Lane 1', 'Development Lane 2'], 'the Development aggregate');
  assert.deepEqual(m.scopeEnvironments('development', ALL_ROOTS), ['lane_1', 'lane_2'], 'the same model function');
  pick(byAria(page, 'Filter databases by environment'), 'lane_2');
  assert.deepEqual(envsShown(), ['Development Lane 2']);
  // A figure sets that environment and Issues.
  pick(byAria(page, 'Filter databases by environment'), 'all');
  pick(byAria(page, 'Filter databases by status'), 'all');
  byAria(page, 'Show the 1 not verifiable databases of Development Lane 1').dispatch('click');
  assert.deepEqual([byAria(page, 'Filter databases by environment').value, byAria(page, 'Filter databases by status').value],
    ['lane_1', 'issues']);
  assert.deepEqual(dbRowsShown(root).map((r) => [r[0], r[2]]), [['Development Lane 1', 'access']]);
  view.dispose();
});

test('database environments: the detail of another environment names its Observer and times; the selection survives refresh and filter; a record no longer served shows no other evidence', async () => {
  const notCurrent = servedFixture('three-observed.json');
  const { view, page, root, client, platform, access } = await openRelayView({ databases: notCurrent });
  pick(byAria(page, 'Filter databases by status'), 'all');
  client.calls.length = 0;
  byAria(page, 'Show the evidence of governance in Development Lane 2').dispatch('click');
  assert.deepEqual([client.calls, access.sent], [[], []], 'opening sends nothing');
  const detail = dbDetail(root);
  assert.equal(all(detail, (n) => n.tagName === 'H3')[0].textContent, 'governance · Os · Development Lane 2');
  const source = all(detail, (n) => n.attributes['data-section'] === 'source')[0];
  const facts = Object.fromEntries(all(source, (n) => n.tagName === 'DT')
    .map((dt) => [dt.textContent, dt.parentNode.children[dt.parentNode.children.indexOf(dt) + 1].textContent]));
  assert.deepEqual(facts, {
    Environment: 'Development Lane 2', 'Observed by': 'the lane-2 Observer', 'Environment state': 'Observed',
    Committed: shortTimeOf('2026-12-01T11:49:52.234Z'), Received: shortTimeOf('2026-12-01T11:50:02.413Z'),
    Checked: shortTimeOf('2026-12-01T11:50:02.413Z'),
  });
  // A filter that hides the row keeps the selection and its detail.
  pick(byAria(page, 'Filter databases by environment'), 'production');
  assert.equal(all(dbDetail(root), (n) => n.tagName === 'H3')[0].textContent, 'governance · Os · Development Lane 2');
  assert.ok(!dbDetail(root).hidden);
  // The environment stops answering: same record, now Not current, still attributed.
  client.databases_ = deriveEntry(notCurrent, 'lane_2', (e) => ({ ...e, state: 'NOT_CURRENT', conformity: null,
    reason: 'no answer since 2026-12-01T11:50:02.413Z: no connection: connection timed out', checked_at: '2026-12-01T11:50:17.413Z' }));
  await platform.fire();
  const kept = dbDetail(root);
  assert.equal(all(kept, (n) => n.tagName === 'H3')[0].textContent, 'governance · Os · Development Lane 2');
  assert.ok(kept.textContent.includes('Not current: the lane-2 Observer has not answered since'), kept.textContent);
  // No longer served: named, no evidence, never another record's.
  client.databases_ = deriveEntry(notCurrent, 'lane_2', (e) => ({ ...e, state: 'UNREACHABLE', conformity: null, subject: null,
    committed_at: null, received_at: null, reason: 'no connection: connection timed out' }));
  await platform.fire();
  const gone = dbDetail(root);
  assert.equal(all(gone, (n) => n.tagName === 'H3')[0].textContent, 'governance · Development Lane 2');
  assert.ok(gone.textContent.includes('This database is no longer reported by the Observer. Its evidence is not shown.'));
  assert.equal(all(gone, (n) => n.tagName === 'H4').length, 0);
  assert.ok(!/lane-1|Production|Development Lane 1/.test(gone.textContent), 'never another record\'s evidence');
  view.dispose();
});

test('database environments: no action for another environment; the own Scan and schedule bodies are unchanged', async () => {
  const { view, page, access } = await openRelayView({ databases: servedFixture('lane1-live.json') });
  assert.deepEqual(all(page, (n) => n.tagName === 'BUTTON' && /^Scan the databases of /.test(n.attributes['aria-label'] || ''))
    .map((n) => n.attributes['aria-label']), ['Scan the databases of Development Lane 1']);
  assert.equal(all(page, (n) => n.tagName === 'SELECT' && /^Database schedule of /.test(n.attributes['aria-label'] || '')).length, 1);
  byAria(page, 'Scan the databases of Development Lane 1').dispatch('click');
  assert.deepEqual(access.sent, [['request-scan', { scope: 'lane_1', mode: 'normal', guard: 'database' }]]);
  access.answer(200, { status: 'success', outcome: 'QUEUED', targets: [{ target: 'lane_1' }] });
  await settle();
  pick(byAria(page, 'Database schedule of Development Lane 1'), 'Daily');
  assert.deepEqual(access.sent[1], ['configure-schedule', { scope: 'lane_1', cadence: 'Daily', guard: 'database' }]);
  view.dispose();
});

test('database environments: the states the page knows are the EnvironmentState variants of the Observer\'s relay.rs', async () => {
  const d = await envModule;
  const rust = fs.readFileSync(path.join(ui, '..', '..', 'Epoptis', 'observer', 'src', 'relay.rs'), 'utf8');
  const match = rust.match(/#\[serde\(rename_all = "SCREAMING_SNAKE_CASE"\)\]\s*pub enum EnvironmentState \{([^}]*)\}/);
  assert.ok(match, 'EnvironmentState in relay.rs');
  const variants = match[1].replace(/\/\/[^\n]*/g, '').split(',').map((v) => v.trim()).filter(Boolean)
    .map((v) => v.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toUpperCase());
  assert.deepEqual(Object.keys(d.ENVIRONMENT_STATES).sort(), variants.sort());
  // Every served fixture uses only those states.
  for (const name of ['lane1-live.json', 'three-observed.json', 'not-current.json', 'older-and-paused.json', 'not-observed-yet.json']) {
    for (const e of servedFixture(name).environments) assert.ok(d.isKnownState(e.state), `${name}: ${e.state}`);
  }
});

// --- the hidden rule wins (WO-7-J) --------------------------------------------------

/** The rules of a sheet in source order: {selectors, body}; @media blocks are descended (conservatively applied). */
function cssRules(text) {
  const out = [];
  const walk = (str) => {
    let pos = 0;
    while (pos < str.length) {
      const open = str.indexOf('{', pos);
      if (open < 0) break;
      const prelude = str.slice(pos, open).trim();
      let depth = 1;
      let end = open + 1;
      while (end < str.length && depth) {
        if (str[end] === '{') depth += 1;
        else if (str[end] === '}') depth -= 1;
        end += 1;
      }
      const body = str.slice(open + 1, end - 1);
      if (prelude.startsWith('@media')) walk(body);
      else if (!prelude.startsWith('@')) out.push({ selectors: splitTop(prelude, ','), body });
      pos = end;
    }
  };
  walk(text.replace(/\/\*[\s\S]*?\*\//g, ''));
  return out;
}

/** Split at `sep` outside brackets and parentheses. */
function splitTop(text, sep) {
  const parts = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (c === '(' || c === '[') depth += 1;
    else if (c === ')' || c === ']') depth -= 1;
    else if (c === sep && depth === 0) { parts.push(text.slice(start, i).trim()); start = i + 1; }
  }
  parts.push(text.slice(start).trim());
  return parts.filter(Boolean);
}

/** [ids, classes/attributes/pseudo-classes, elements] of one selector (:not() counts its argument). */
function specificity(selector) {
  let sel = selector.replace(/::[\w-]+(\([^)]*\))?/g, ' ');
  let attrs = 0;
  sel = sel.replace(/\[[^\]]*\]/g, () => { attrs += 1; return ' '; });
  sel = sel.replace(/:not\(([^)]*)\)/g, ' $1 ');
  const ids = (sel.match(/#[\w-]+/g) || []).length;
  const classes = (sel.match(/\.[\w-]+/g) || []).length + (sel.match(/:[\w-]+/g) || []).length + attrs;
  const elements = (sel.replace(/[#.:][\w-]+/g, ' ').match(/(^|[\s>+~])[a-zA-Z][\w-]*/g) || []).length;
  return [ids, classes, elements];
}
const beats = (a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2];

/** The last compound selector (what the element itself must be). */
function lastCompound(selector) {
  const masked = selector.replace(/\[[^\]]*\]/g, (m) => m.replace(/[\s>+~]/g, '_')).replace(/\([^)]*\)/g, (m) => m.replace(/[\s>+~]/g, '_'));
  const parts = masked.split(/\s*[\s>+~]\s*/).filter(Boolean);
  const last = parts[parts.length - 1];
  return selector.slice(selector.length - last.length);
}

/** Whether a compound can match an element with these classes and tag (attributes and states assumed possible). */
function canMatch(compound, classes, tag) {
  if (/#[\w-]+/.test(compound)) return false;
  const bare = compound.replace(/\[[^\]]*\]/g, '').replace(/:not\([^)]*\)/g, '').replace(/::?[\w-]+(\([^)]*\))?/g, '');
  const tagMatch = bare.match(/^[a-zA-Z][\w-]*/);
  if (tagMatch && tagMatch[0].toUpperCase() !== tag) return false;
  return (bare.match(/\.[\w-]+/g) || []).every((c) => classes.includes(c.slice(1)));
}

/**
 * Every rule of `sheets` (cascade order) that sets a `display` other than
 * none on an element of these classes and would win over the strongest
 * hidden rule that hides it.
 */
function displayWinners(sheets, classes, tag) {
  const rules = sheets.flatMap(([name, text]) => cssRules(text).map((rule) => ({ ...rule, sheet: name })))
    .map((rule, order) => ({ ...rule, order }));
  const display = (body) => { const m = body.match(/(?:^|;|\s)display\s*:\s*([^;]+)/); return m ? m[1].trim() : null; };
  let hidden = null;
  for (const rule of rules) {
    if (display(rule.body) !== 'none') continue;
    for (const sel of rule.selectors) {
      const compound = lastCompound(sel);
      if (!/\[hidden\]/.test(compound.replace(/:not\([^)]*\)/g, '')) || !canMatch(compound, classes, tag)) continue;
      const spec = specificity(sel);
      if (!hidden || beats(spec, hidden.spec) > 0 || (beats(spec, hidden.spec) === 0 && rule.order > hidden.order)) {
        hidden = { spec, order: rule.order, selector: sel, sheet: rule.sheet };
      }
    }
  }
  const winners = [];
  for (const rule of rules) {
    const value = display(rule.body);
    if (!value || value === 'none') continue;
    for (const sel of rule.selectors) {
      const compound = lastCompound(sel);
      if (/\[hidden\]/.test(compound)) continue; // :not([hidden]) or a [hidden] rule: never shows a hidden element
      if (!canMatch(compound, classes, tag)) continue;
      const spec = specificity(sel);
      const wins = !hidden || beats(spec, hidden.spec) > 0 || (beats(spec, hidden.spec) === 0 && rule.order > hidden.order);
      if (wins) winners.push(`${rule.sheet}: ${sel} { display: ${value} } [${spec}] over ${hidden ? `${hidden.selector} [${hidden.spec}]` : 'no hidden rule'}`);
    }
  }
  return winners;
}

test('cascade guard: the hidden rule wins over every display rule that can match an element the view toggles with hidden', async () => {
  const { HIDE_HOOKS } = await viewModule;
  // Every state that toggles something: entry, the Guard page (ready, paused, unavailable), the empty line.
  const nodes = [];
  for (const answer of [ready(),
    { ...ready({ readiness: 'PAUSED', pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' }]) {
    const { view, root, platform, client } = await openView(answer);
    enter(root);
    const search = byAria(root, 'Search dependencies');
    search.value = 'no such dependency';
    search.dispatch('input');
    client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
    await platform.fire();
    byAria(root, 'Back to Epoptis Observer').dispatch('click');
    nodes.push(...all(root, (n) => n.everHidden));
    view.dispose();
  }
  // The Database Guard page: data, no own environment, an unloadable schedule; a selection;
  // then unavailable and back, ready and paused.
  const paused = { ...ready({ readiness: 'PAUSED', pause: { reason: 'STORE_FAILED', detail: null } }), state: 'PAUSED' };
  for (const answer of [ready(), paused]) {
    for (const world of [{}, { current: currentDoc(), schedule: SCHEDULE },
      { schedule: dbSchedule({ database_schedule: { state: 'UNLOADABLE', findings: ['x'] } }) }]) {
      const { view, root, platform, client } = await openDatabaseView({ ...world, answer });
      dbTile(root).dispatch('click');
      const open = all(root, (n) => /^Show the evidence of /.test(n.attributes['aria-label'] || ''))[0];
      if (open) open.dispatch('click');
      client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
      await platform.fire();
      byAria(dbPage(root), 'Back to Epoptis Observer').dispatch('click');
      nodes.push(...all(root, (n) => n.everHidden));
      view.dispose();
    }
  }
  assert.ok(nodes.length > 0);
  const seen = new Set();
  for (const node of nodes) {
    const hooks = node.className.split(/\s+/).filter((c) => HIDE_HOOKS.includes(c));
    assert.equal(hooks.length, 1, `a toggled ${node.tagName}.${node.className} carries exactly one HIDE_HOOKS class`);
    seen.add(hooks[0]);
  }
  assert.deepEqual(Array.from(seen).sort(), [...HIDE_HOOKS].sort(), 'every hook is an element the view toggles');
  const css = (name) => fs.readFileSync(path.join(ui, 'css', name), 'utf8');
  const sheets = [['components.css', css('components.css')], ['guards.css', css('guards.css')]];
  const byHook = new Map();
  for (const node of nodes) {
    const classes = node.className.split(/\s+/);
    const hook = classes.find((c) => HIDE_HOOKS.includes(c));
    if (!byHook.has(hook)) byHook.set(hook, displayWinners(sheets, classes, node.tagName));
  }
  const failures = Array.from(byHook.entries()).filter(([, w]) => w.length).map(([hook, w]) => `${hook}: ${w.join('; ')}`);
  assert.deepEqual(failures, [], 'a hidden element is never displayed');
});

test('environment lines: N updates available per environment (a PC tool counts in each), zero hidden, never an issue', async () => {
  const m = await modelModule;
  const lines = m.environmentLines(currentDoc(), BATCH, SCHEDULE, ROOTS);
  // (label, updates, text) — behind upstream: fastapi (lane_1) and the PC tool uv (production and lane_1).
  assert.deepEqual(lines.map((l) => [l.label, l.updates, l.updatesText]), [
    ['Production', 1, '1 update available'],
    ['Development Lane 1', 2, '2 updates available'],
    ['Development Lane 2', 0, null],
  ]);
  assert.deepEqual(lines.map((l) => [l.deviations, l.notVerifiable]), [[1, 0], [1, 1], [0, 0]],
    'updates change no deviation or not-verifiable count');
  const rows = m.listRows(currentDoc(), ['lane_1']).filter((r) => r.newer);
  assert.deepEqual(rows.map((r) => [r.dependency, m.isIssue(r)]), [['fastapi', false], ['uv', false]],
    'an update is never an issue');
  const never = currentDoc();
  never.subjects.filter((s) => s.physical_id === 'lane_1').forEach((s) => { s.last_success_at = null; });
  assert.equal(m.environmentLines(never, null, null, ['lane_1'])[0].updates, 0, 'never collected: no figure');
  assert.deepEqual([m.STATUS.UPDATES.badge, m.STATUS.TIME.badge], ['info', 'info']);
});

test('time: one short format in the browser locale, date and hour:minute, no seconds', async () => {
  const { shortTime } = await modelModule;
  const iso = '2026-11-23T08:19:05.000Z';
  assert.equal(shortTime(iso), new Date(iso).toLocaleString(undefined,
    { year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit' }));
  assert.ok(!shortTime(iso).includes(':05'), `no seconds: ${shortTime(iso)}`);
  assert.notEqual(shortTime(iso), new Date(iso).toLocaleString(), 'not the long form with seconds');
  assert.equal(shortTime(null), null);
  assert.equal(shortTime('garbage'), 'garbage');
});

test('Dependency Guard: the figures are buttons that set the list filters; No deviations is not; time badges are uniform', async () => {
  const { view, root, client } = await openView(ready());
  enter(root);
  const figures = all(level(root, 'guard'), (n) => n.tagName === 'BUTTON' && hasClass(n, 'os-badge-button'));
  assert.deepEqual(figures.map((b) => [b.attributes.type, b.attributes['aria-label'], b.attributes['data-status']]), [
    ['button', 'Show the 1 deviation of Production', 'degraded'],
    ['button', 'Show the 1 update available in Production', 'info'],
    ['button', 'Show the 1 deviation of Development Lane 1', 'degraded'],
    ['button', 'Show the 2 updates available in Development Lane 1', 'info'],
    ['button', 'Show the 1 not verifiable dependencies of Development Lane 1', 'unknown'],
  ], 'deviations, updates and not verifiable are buttons; No deviations (lane 2) is not');
  assert.equal(all(line(root, 'lane_2'), (n) => n.tagName === 'BUTTON' && hasClass(n, 'os-badge')).length, 0);
  const setOther = () => {
    pick(byAria(root, 'Filter by area'), 'Tools');
    const search = byAria(root, 'Search dependencies');
    search.value = 'zzz';
    search.dispatch('input');
  };
  const state = () => [view.getFilters().scope, view.getFilters().area, view.getFilters().text,
    byAria(root, 'Filter by latest version').value, byAria(root, 'Filter by status').value,
    byAria(root, 'Search dependencies').value, byAria(root, 'Filter by area').value];
  // (figure, filters after the click, rows shown)
  for (const [label, filters, shown] of [
    ['Show the 2 updates available in Development Lane 1', ['lane_1', '', '', 'newer', 'all', '', ''],
      [['Development Lane 1', 'fastapi'], ['Development Lane 1', 'uv']]],
    ['Show the 1 deviation of Production', ['production', '', '', '', 'issues', '', ''], [['Production', 'uv']]],
    ['Show the 1 not verifiable dependencies of Development Lane 1', ['lane_1', '', '', '', 'issues', '', ''],
      [['Development Lane 1', 'environment'], ['Development Lane 1', 'interpreter-conformity']]],
  ]) {
    setOther();
    byAria(root, label).dispatch('click');
    assert.deepEqual(state(), filters, label);
    assert.deepEqual(bodyRows(root).map((r) => [r[0], r[2].replace(/Check$/, '')]), shown, label);
    assert.equal(view.getLevel(), 'dependency', `${label}: the page stays`);
  }
  // Uniform time badges: Updated / Next scan / No scan scheduled / Not updated yet.
  for (const env of ['production', 'lane_1', 'lane_2']) {
    const li = line(root, env);
    for (const node of [li.children[2], li.children[3]]) {
      assert.deepEqual([hasClass(node, 'os-badge'), node.attributes['data-status']], [true, 'info'], `${env} time badge`);
    }
  }
  assert.equal(line(root, 'lane_2').children[3].textContent, 'No scan scheduled');
  view.dispose();
  const never = await openView(ready());
  never.client.current = async () => {
    const doc = currentDoc();
    doc.subjects.filter((s) => s.physical_id === 'lane_2').forEach((s) => { s.last_success_at = null; });
    return { current: doc };
  };
  never.client.answer = ready({ generation: 9 });
  await never.platform.fire();
  enter(never.root);
  assert.equal(line(never.root, 'lane_2').children[2].textContent, 'Not updated yet');
  assert.ok(badges(tile(never.root)).includes('info:Not updated yet'), 'the tile says it too');
  never.view.dispose();
  void client;
});

// --- the Guards tiles share one structure ------------------------------------------

// A tile's parts: the title band, the Unavailable strip, the blocks (an environment's
// block or a gap block), each block's env and the tile's row count.
const tileParts = (t) => ({
  children: t.children.map((n) => n.className),
  rows: t.attributes['data-rows'],
  blocks: all(t, (n) => hasClass(n, 'guards-tile-line') || hasClass(n, 'guards-tile-gap'))
    .map((n) => [n.attributes['data-env'], hasClass(n, 'guards-tile-gap') ? 'gap' : n.children.map((c) => c.className).join('|')]),
});
const TILE_CHILDREN = ['os-card-title os-card-band guards-tile-title', 'os-strip guards-tile-status',
  'os-card-divided guards-tile-lines'];
const BLOCK = 'guards-tile-env|os-strip guards-tile-details';

test('WO-UI-E tiles: one structure, a title band then one block per configured environment in the same order; a gap block where the Database Guard has no line', async () => {
  const { view, root } = await openRelayView({ databases: null, current: withDb() });
  byAria(dbPage(root), 'Back to Epoptis Observer').dispatch('click');
  const dep = tileParts(tile(root));
  const db = tileParts(dbTile(root));
  assert.deepEqual(dep.children, TILE_CHILDREN);
  assert.deepEqual(db.children, TILE_CHILDREN);
  assert.deepEqual(dep.blocks, [['production', BLOCK], ['lane_1', BLOCK], ['lane_2', BLOCK]]);
  assert.deepEqual(db.blocks, [['production', 'gap'], ['lane_1', BLOCK], ['lane_2', 'gap']],
    'only the own environment is reported: its block sits in the Dependency tile\'s row of it');
  assert.equal(dep.rows, '4');
  assert.equal(db.rows, dep.rows, 'both tiles span the same rows: title band + three environments');
  for (const gap of all(dbTile(root), (n) => hasClass(n, 'guards-tile-gap'))) {
    assert.deepEqual([gap.attributes['aria-hidden'], gap.children.length, gap.textContent], ['true', 0, ''], 'a gap says nothing');
  }
  // The levels: the title band, the environment name, its details (figures, Updated).
  const lane1 = all(dbTile(root), (n) => n.attributes['data-env'] === 'lane_1')[0];
  assert.equal(lane1.children[0].textContent, 'Development Lane 1');
  assert.deepEqual(badges(lane1.children[1]), ['degraded:1 deviation', `info:${UPDATED(LANE1_UPDATED)}`]);
  // Each tile stays one control with its accessible name; nothing inside it is a control.
  for (const [t, name] of [[tile(root), 'Open Dependency Guard'], [dbTile(root), 'Open Database Guard']]) {
    assert.deepEqual([t.tagName, t.attributes.type, t.attributes['aria-label']], ['BUTTON', 'button', name]);
    assert.equal(all(t, (n) => n !== t && /^(BUTTON|A|SELECT|INPUT)$/.test(n.tagName)).length, 0, 'no nested control');
  }
  view.dispose();
});

test('WO-UI-E tiles: with /databases served both tiles carry the same blocks; an unavailable Observer leaves the band and the Unavailable strip on the same rows', async () => {
  const { view, root, client, platform } = await openRelayView({ databases: servedFixture('three-observed.json') });
  byAria(dbPage(root), 'Back to Epoptis Observer').dispatch('click');
  const dep = tileParts(tile(root));
  const db = tileParts(dbTile(root));
  assert.deepEqual(db.blocks, dep.blocks);
  assert.deepEqual(db.blocks.map(([env]) => env), ['production', 'lane_1', 'lane_2']);
  assert.equal(db.rows, dep.rows);
  client.answer = { state: 'UNAVAILABLE', cause: 'no_answer', checkedAt: 3, health: null };
  await platform.fire();
  for (const t of [tile(root), dbTile(root)]) {
    assert.equal(tileParts(t).rows, '2', 'the band and the Unavailable strip');
    assert.deepEqual(tileParts(t).blocks, []);
    assert.equal(visibleIn(all(t, (n) => hasClass(n, 'guards-tile-status'))[0]), true);
  }
  view.dispose();
});

test('WO-UI-E tiles: one shared rule; the band is the rail\'s selected look and the separators the Home divider, through their tokens only', () => {
  const read = (name) => fs.readFileSync(path.join(ui, 'css', name), 'utf8').replace(/\r\n/g, '\n');
  const rule = (css, selector) => {
    const at = css.indexOf(`${selector} {`);
    assert.ok(at >= 0, `${selector} exists`);
    return css.slice(at, css.indexOf('}', at));
  };
  const components = read('components.css');
  const band = rule(components, '.os-card-band');
  const rail = rule(read('shell.css'), '.os-rail .os-btn.active');
  for (const token of ['var(--os-material-rail)', 'var(--os-material-rail-shadow)']) {
    assert.ok(rail.includes(token) && band.includes(token), `the band reuses ${token} as the rail's selected item does`);
  }
  assert.match(rule(components, '.os-btn'), /border-radius: var\(--os-r-md\)/);
  assert.match(band, /border-radius: var\(--os-r-md\)/, 'the selected item\'s radius');
  const divided = rule(components, '.os-card-divided > * + *');
  assert.ok(rule(read('home.css'), '.os-home-tagline::before, .os-home-tagline::after').includes('var(--os-home-caption-line)'));
  assert.match(divided, /background-image: var\(--os-home-caption-line\);/);
  assert.match(divided, /background-size: 100% 1px;/, 'the Home line\'s 1 px');
  for (const css of [band, divided]) assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b|rgba?\(|gradient\(|!important/i, 'tokens only (D5a)');
  const guards = read('guards.css');
  const t = rule(guards, '.guards-tile');
  assert.match(t, /grid-row: span var\(--guards-tile-rows, 2\);/);
  assert.match(t, /grid-template-rows: subgrid;/, 'the tiles of one grid row share its row tracks');
  assert.doesNotMatch(guards, /#[0-9a-f]{3,8}\b|rgba?\(|gradient\(|box-shadow/i, 'guards.css stays layout on tokens');
});
