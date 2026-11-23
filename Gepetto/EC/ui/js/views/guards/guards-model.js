// Pure mapping for the Os Guard view (BL-192 AP-7): Observer documents in,
// table rows, card figures and words out. No DOM, no fetch, no clock reads
// (times are passed in), no globals.
//
// Sources (Observer FACT_SHEET, binding):
//   /current  subjects[] {physical_id, guard, applicability, historical,
//             freshness, activity, last_success_at, conformity, rows[],
//             world_checks}; host-global rows live once on the subject
//             `host@host` with one declared verdict per root (`per_root[]`).
//   /batch    {active, queued[{guard, physical_id}], waiting[]}.
//   /schedule entries[] {guard_id, physical_environment_id, cadence, next_due}.
//
// Nothing is re-derived that the Observer states: a row's verdict is its
// `state` (or its root's `per_root[].state`), a world check's is its
// `verdict`, `next_due` is shown as served. The view only combines them.

/** The environments in their fixed order, with their labels. */
export const ENVIRONMENTS = Object.freeze([
  Object.freeze({ id: 'production', label: 'Production' }),
  Object.freeze({ id: 'lane_1', label: 'Development Lane 1' }),
  Object.freeze({ id: 'lane_2', label: 'Development Lane 2' }),
]);
export const LANES = Object.freeze(['lane_1', 'lane_2']);
/** The table scopes besides one environment. */
export const SCOPE_DEVELOPMENT = 'development';
export const SCOPE_ALL = 'all';
export const HOST_GUARD = 'host';

/** The selector's scopes, in their fixed order (PL ruling, WO-7-D). */
export const SELECTION_ORDER = Object.freeze([SCOPE_ALL, 'production', SCOPE_DEVELOPMENT, 'lane_1', 'lane_2']);

/** Readable world names (PL ruling, WO-7-D); an unmapped id is shown as it is. */
export const WORLD_NAMES = Object.freeze({
  'uv-world-root': 'Root',
  'uv-world-assessment': 'Assessment',
  'uv-world-device-agents': 'Device agents (Spark master copy)',
  'cargo-world-observer': 'Observer',
  'cargo-world-seed': 'Seed',
  caddy: 'Tools',
  'tunnel-client': 'Tools',
  [HOST_GUARD]: 'Host tools',
});

export function worldLabel(id) {
  return Object.prototype.hasOwnProperty.call(WORLD_NAMES, id) ? WORLD_NAMES[id] : String(id);
}

/** Badge vocabulary (PL ruling, WO-7-C): word + `data-status` of `.os-badge`. */
export const STATUS = Object.freeze({
  DEVIATION: Object.freeze({ word: 'Deviation', badge: 'degraded' }),
  CONFORM: Object.freeze({ word: 'Conform', badge: 'healthy' }),
  UNKNOWN: Object.freeze({ word: 'Not verifiable', badge: 'unknown' }),
  NOT_DECLARED: Object.freeze({ word: 'Not declared', badge: 'info' }),
  NOT_APPLICABLE: Object.freeze({ word: 'Not applicable', badge: 'info' }),
  OBSERVED: Object.freeze({ word: 'Observed', badge: 'info' }),
  STALE: Object.freeze({ word: 'Stale', badge: 'stale' }),
  BUSY: Object.freeze({ word: 'Busy', badge: 'pending' }),
});

/** Liveness words and badges (UNAVAILABLE = offline; PAUSED = degraded with its word). */
export const LIVENESS_WORDS = Object.freeze({
  UNKNOWN: Object.freeze({ word: 'Checking', badge: 'unknown' }),
  READY: Object.freeze({ word: 'Ready', badge: 'healthy' }),
  PAUSED: Object.freeze({ word: 'Paused', badge: 'degraded' }),
  NOT_LOADED: Object.freeze({ word: 'Not loaded', badge: 'unknown' }),
  UNAVAILABLE: Object.freeze({ word: 'Unavailable', badge: 'offline' }),
});

/** Why the Observer is unavailable, as one sentence. */
export const CAUSE_TEXT = Object.freeze({
  no_answer: 'No answer from the Observer on its port. It may not be running.',
  wrong_pairing: 'An answer came, but not from the Observer paired with this page.',
  localhost: 'This page was not opened on 127.0.0.1. Open it as http://127.0.0.1:<port> to reach the Observer.',
  no_port: 'This page has no port to derive the Observer port from.',
  bad_answer: 'The Observer answered with something that is not its health document.',
});

/** Rollup order (WO-7-C): DRIFT > UNKNOWN > CONFORMS > NOT_DECLARED. */
const WORST_ORDER = ['DRIFT', 'UNKNOWN', 'CONFORMS', 'NOT_DECLARED'];

/** A verdict (row state / world-check verdict) as a STATUS key. */
export function statusKey(state) {
  switch (state) {
    case 'DRIFT': case 'violates': return 'DEVIATION';
    case 'CONFORMS': case 'conforms': return 'CONFORM';
    case 'UNKNOWN': case 'unknown': return 'UNKNOWN';
    case 'NOT_DECLARED': return 'NOT_DECLARED';
    case 'NOT_APPLICABLE': return 'NOT_APPLICABLE';
    case 'OBSERVED': return 'OBSERVED';
    default: return 'UNKNOWN';
  }
}

/** The rollup state of a STATUS key list (null: nothing that rolls up). */
function worstOf(states) {
  for (const state of WORST_ORDER) if (states.includes(state)) return state;
  return null;
}

const ROLLUP_STATE = { DEVIATION: 'DRIFT', UNKNOWN: 'UNKNOWN', CONFORM: 'CONFORMS', NOT_DECLARED: 'NOT_DECLARED' };

export function envLabel(id) {
  const env = ENVIRONMENTS.find((e) => e.id === id);
  if (env) return env.label;
  if (id === SCOPE_DEVELOPMENT) return 'Development';
  if (id === SCOPE_ALL) return 'All environments';
  if (id === HOST_GUARD) return 'Host';
  return String(id);
}

/** The subject's facts are not current: historical facts or not FRESH. */
function notCurrent(subject) {
  return Boolean(subject.historical) || subject.freshness !== 'FRESH';
}

function busySubject(subject) {
  return subject.activity === 'QUEUED' || subject.activity === 'RUNNING';
}

function value(fact) {
  return fact && typeof fact.value === 'string' ? fact.value : '';
}

/**
 * The table rows of the subjects of one environment (world rows, world
 * checks, tool rows, and the host-global rows through that root's verdict).
 *
 * @param {object|null} current  `/current`'s `current` document
 * @param {string} env           production | lane_1 | lane_2
 * @returns {Array<object>}
 */
export function environmentRows(current, env) {
  const subjects = (current && Array.isArray(current.subjects)) ? current.subjects : [];
  const out = [];
  for (const subject of subjects) {
    if (subject.physical_id !== env) continue;
    out.push(...subjectRows(subject, env));
  }
  const host = subjects.find((s) => s.guard === HOST_GUARD && s.physical_id === HOST_GUARD);
  if (host) {
    for (const row of host.rows || []) {
      const verdict = (row.per_root || []).find((entry) => entry.root === env);
      if (!verdict) continue;
      out.push({
        key: `${env}|host|${row.row_id}|${row.location || ''}`,
        env,
        world: HOST_GUARD,
        worldName: worldLabel(HOST_GUARD),
        dependency: row.name,
        kind: row.kind,
        installed: value(row.installed),
        declared: value(verdict.declared),
        latest: value(row.latest),
        status: statusKey(verdict.state),
        detail: row.reason || '',
        lastSuccess: verdict.as_of || null,
        stale: notCurrent(host),
        busy: busySubject(host),
        update: row.comparison_upstream === 'behind',
        perRoot: null,
      });
    }
  }
  return out;
}

function subjectRows(subject, env) {
  if (subject.guard === HOST_GUARD) return [];
  const base = {
    env,
    world: subject.guard,
    worldName: worldLabel(subject.guard),
    lastSuccess: subject.last_success_at || null,
    stale: notCurrent(subject),
    busy: busySubject(subject),
    perRoot: null,
  };
  if (subject.applicability === 'NOT_APPLICABLE') {
    return [{
      ...base, key: `${env}|${subject.guard}|na`, dependency: subject.guard, kind: 'WORLD',
      installed: '', declared: '', latest: '', status: 'NOT_APPLICABLE',
      detail: 'This guard does not apply to this environment.', update: false, stale: false,
    }];
  }
  const rows = [];
  const checks = subject.world_checks;
  if (checks && typeof checks === 'object') {
    for (const name of ['lock_currency', 'environment', 'interpreter_conformity']) {
      const check = checks[name];
      if (!check) continue;
      rows.push({
        ...base, key: `${env}|${subject.guard}|check:${name}`, dependency: check.check || name,
        kind: 'CHECK', installed: '', declared: '', latest: '', status: statusKey(check.verdict),
        detail: check.detail || '', update: false,
      });
    }
  }
  for (const row of subject.rows || []) {
    rows.push({
      ...base, key: `${env}|${subject.guard}|${row.row_id}|${row.location || ''}`, dependency: row.name,
      kind: row.kind, installed: value(row.installed), declared: value(row.declared), latest: value(row.latest),
      status: statusKey(row.state), detail: row.reason || '', update: row.comparison_upstream === 'behind',
    });
  }
  if (rows.length === 0) {
    // Nothing observed yet (or every fact was lost): one honest Unknown row.
    rows.push({
      ...base, key: `${env}|${subject.guard}|none`, dependency: subject.guard, kind: 'WORLD',
      installed: '', declared: '', latest: '', status: 'UNKNOWN',
      detail: subject.error && subject.error.detail ? subject.error.detail : 'No observation yet.',
      update: false,
    });
  }
  return rows;
}

/**
 * The rows of a table scope: one environment, the combined lanes, or all.
 * In the all-environments table a host-global row appears once, its verdicts
 * per root listed in `perRoot` (its own status is the worst of them).
 *
 * @param {object|null} current
 * @param {string} scope   an environment id, SCOPE_DEVELOPMENT or SCOPE_ALL
 * @param {string[]} roots the configured environments (`/health.roots`)
 */
export function scopeRows(current, scope, roots) {
  if (ENVIRONMENTS.some((e) => e.id === scope)) return environmentRows(current, scope);
  const envs = scope === SCOPE_DEVELOPMENT
    ? LANES.filter((id) => roots.includes(id))
    : ENVIRONMENTS.map((e) => e.id).filter((id) => roots.includes(id));
  if (scope === SCOPE_DEVELOPMENT) return envs.flatMap((env) => environmentRows(current, env));
  const rows = envs.flatMap((env) => environmentRows(current, env).filter((r) => r.world !== HOST_GUARD));
  const subjects = (current && Array.isArray(current.subjects)) ? current.subjects : [];
  const host = subjects.find((s) => s.guard === HOST_GUARD && s.physical_id === HOST_GUARD);
  for (const row of (host && host.rows) || []) {
    const perRoot = (row.per_root || []).filter((entry) => envs.includes(entry.root)).map((entry) => ({
      env: entry.root, status: statusKey(entry.state), declared: value(entry.declared), asOf: entry.as_of || null,
    }));
    if (perRoot.length === 0) continue;
    const worst = worstOf(perRoot.map((p) => ROLLUP_STATE[p.status]).filter(Boolean));
    const declared = Array.from(new Set(perRoot.map((p) => p.declared).filter(Boolean))).join(', ');
    const times = perRoot.map((p) => p.asOf).filter(Boolean).sort();
    rows.push({
      key: `all|host|${row.row_id}|${row.location || ''}`,
      env: HOST_GUARD,
      world: HOST_GUARD,
      worldName: worldLabel(HOST_GUARD),
      dependency: row.name,
      kind: row.kind,
      installed: value(row.installed),
      declared,
      latest: value(row.latest),
      status: worst ? statusKey(worst) : 'NOT_DECLARED',
      detail: row.reason || '',
      lastSuccess: times.length ? times[times.length - 1] : null,
      stale: notCurrent(host),
      busy: busySubject(host),
      update: row.comparison_upstream === 'behind',
      perRoot,
    });
  }
  return rows;
}

/** "Show Deviations" (default): DRIFT, UNKNOWN and STALE rows. */
export function isDeviationRow(row) {
  return row.status === 'DEVIATION' || row.status === 'UNKNOWN' || Boolean(row.stale);
}

/**
 * The rows a table shows.
 *
 * @param {Array<object>} rows
 * `world` filters by the readable world name (two tool worlds share "Tools").
 *
 * @param {{show?: 'deviations'|'all', world?: string, status?: string, text?: string, update?: boolean}} filters
 */
export function filterRows(rows, { show = 'deviations', world = '', status = '', text = '', update = false } = {}) {
  const needle = String(text || '').trim().toLowerCase();
  return rows.filter((row) => {
    if (show !== 'all' && !isDeviationRow(row)) return false;
    if (world && row.worldName !== world) return false;
    if (status === 'STALE' ? !row.stale : (status && row.status !== status)) return false;
    if (update && !row.update) return false;
    if (needle && !`${row.dependency} ${row.detail}`.toLowerCase().includes(needle)) return false;
    return true;
  });
}

/** Batch activity per environment: queued, waiting or running. */
export function busyEnvironments(batch, current) {
  const busy = new Set();
  for (const entry of (batch && batch.queued) || []) busy.add(entry.physical_id);
  for (const entry of (batch && batch.waiting) || []) busy.add(entry.physical_id);
  const subjects = (current && current.subjects) || [];
  for (const subject of subjects) {
    if (busySubject(subject) && subject.physical_id !== HOST_GUARD) busy.add(subject.physical_id);
  }
  return busy;
}

/**
 * One schedule sentence for an environment's entries: one cadence (with the
 * earliest served `next_due`), `Mixed`, or `No schedule`; null when unknown.
 *
 * @param {Array<object>|null} entries  `/schedule` entries of that environment
 * @param {(iso: string) => string} formatTime
 */
export function scheduleText(entries, formatTime = (iso) => iso) {
  if (!Array.isArray(entries) || entries.length === 0) return null;
  const cadences = Array.from(new Set(entries.map((e) => e.cadence)));
  if (cadences.length > 1) return 'Mixed';
  if (cadences[0] === 'No') return 'No schedule';
  const due = entries.map((e) => e.next_due).filter(Boolean).sort();
  return due.length ? `${cadences[0]}, next due ${formatTime(due[0])}` : cadences[0];
}

/** The STATUS key of a rollup state (DRIFT/UNKNOWN/CONFORMS/NOT_DECLARED). */
export function rollupStatus(state) {
  return state ? statusKey(state) : 'UNKNOWN';
}

// --- WO-7-D: the hub lines and the table level's selection -------------------

/** The configured environments (`/health.roots`) in their fixed order. */
export function configuredEnvironments(roots) {
  const list = Array.isArray(roots) ? roots : [];
  return ENVIRONMENTS.map((e) => e.id).filter((id) => list.includes(id));
}

/**
 * The selector's scopes for these roots: All, Production, Development (both
 * lanes combined, when a lane is configured) and each lane; only what the
 * roots hold.
 */
export function selectionScopes(roots) {
  const envs = configuredEnvironments(roots);
  if (envs.length === 0) return [];
  return SELECTION_ORDER.filter((scope) => {
    if (scope === SCOPE_ALL) return true;
    if (scope === SCOPE_DEVELOPMENT) return LANES.some((id) => envs.includes(id));
    return envs.includes(scope);
  });
}

/** The real environments a scope covers. */
export function scopeEnvironments(scope, roots) {
  const envs = configuredEnvironments(roots);
  if (scope === SCOPE_ALL) return envs;
  if (scope === SCOPE_DEVELOPMENT) return LANES.filter((id) => envs.includes(id));
  return envs.includes(scope) ? [scope] : [];
}

/** One cadence of a set of schedule entries, `Mixed` when they differ, null when none is served. */
export function selectionCadence(entries) {
  if (!Array.isArray(entries) || entries.length === 0) return null;
  const cadences = Array.from(new Set(entries.map((e) => e.cadence)));
  return cadences.length === 1 ? cadences[0] : 'Mixed';
}

function countsOf(rows) {
  return {
    deviations: rows.filter((r) => r.status === 'DEVIATION').length,
    notVerifiable: rows.filter((r) => r.status === 'UNKNOWN').length,
    stale: rows.filter((r) => r.stale).length,
  };
}

/** The counts as one line: "1 deviation · 2 not verifiable · 0 stale". */
export function countsText({ deviations, notVerifiable, stale }) {
  return `${deviations} deviation${deviations === 1 ? '' : 's'} · ${notVerifiable} not verifiable · ${stale} stale`;
}

/**
 * The hub card's lines: one per configured environment (Production,
 * Development Lane 1, Development Lane 2), each with its state, counts and
 * whether a batch is busy with it.
 */
export function hubLines(current, batch, roots) {
  const busy = busyEnvironments(batch, current);
  return configuredEnvironments(roots).map((env) => {
    const rows = environmentRows(current, env);
    const states = rows.map((r) => ROLLUP_STATE[r.status]).filter(Boolean);
    return {
      env,
      label: envLabel(env),
      status: rows.length ? rollupStatus(worstOf(states) || 'NOT_DECLARED') : 'UNKNOWN',
      ...countsOf(rows),
      busy: busy.has(env),
    };
  });
}

/**
 * The selection header: state, counts, the last successful scan of each
 * covered environment, the schedule text and the cadence the schedule
 * control shows (one cadence, `Mixed`, or null when no schedule is served).
 *
 * @param {(iso: string) => string} formatTime
 */
export function selectionSummary(current, batch, schedule, scope, roots, formatTime = (iso) => iso) {
  const envs = scopeEnvironments(scope, roots);
  const rows = scopeRows(current, scope, configuredEnvironments(roots));
  const states = rows.map((r) => ROLLUP_STATE[r.status]).filter(Boolean);
  const subjects = (current && Array.isArray(current.subjects)) ? current.subjects : [];
  const lastSuccess = envs.map((env) => {
    const times = subjects.filter((s) => s.physical_id === env).map((s) => s.last_success_at).filter(Boolean).sort();
    return { env, at: times.length ? times[times.length - 1] : null };
  });
  const entries = schedule && Array.isArray(schedule.entries)
    ? schedule.entries.filter((e) => envs.includes(e.physical_environment_id))
    : null;
  const busy = busyEnvironments(batch, current);
  return {
    scope,
    environments: envs,
    status: rows.length ? rollupStatus(worstOf(states) || 'NOT_DECLARED') : 'UNKNOWN',
    ...countsOf(rows),
    busy: envs.some((env) => busy.has(env)),
    lastSuccess,
    schedule: entries === null ? null : (scheduleText(entries, formatTime) || 'No schedule served'),
    cadence: entries === null ? null : selectionCadence(entries),
  };
}
