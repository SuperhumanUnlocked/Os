// Pure mapping for the Os view "Epoptis Observer" and its Dependency Guard:
// Observer documents in, environment lines, list rows and words out. No DOM,
// no fetch, no clock reads (times are passed in), no globals.
//
// Sources (Observer FACT_SHEET, binding):
//   /current  subjects[] {physical_id, guard, applicability, historical,
//             freshness, activity, last_success_at, rows[], world_checks};
//             PC-wide rows live once on the subject `host@host` with one
//             declared verdict per root (`per_root[]`).
//   /batch    {active, queued[{guard, physical_id}], waiting[]}.
//   /schedule entries[] {guard_id, physical_environment_id, cadence, next_due}.
//
// Nothing is re-derived that the Observer states: a row's verdict is its
// `state` (or its root's `per_root[].state`), a check's is its `verdict`,
// `next_due` is shown as served. One exception is bound by PL ruling to one
// subject: the Spark agent in production (see SPARK_AGENT).

/** The environments in their fixed order, with their labels. */
export const ENVIRONMENTS = Object.freeze([
  Object.freeze({ id: 'production', label: 'Production' }),
  Object.freeze({ id: 'lane_1', label: 'Development Lane 1' }),
  Object.freeze({ id: 'lane_2', label: 'Development Lane 2' }),
]);
export const LANES = Object.freeze(['lane_1', 'lane_2']);
export const SCOPE_DEVELOPMENT = 'development';
export const SCOPE_ALL = 'all';
export const HOST_GUARD = 'host';
/**
 * The Database Guard's guard id (subject `database@<own>`, its `/schedule`
 * entry and its `/batch` entries). The Dependency view never shows, counts or
 * schedules it: every Dependency reader below skips it.
 */
export const DATABASE_GUARD = 'database';

/** A subject, schedule entry or batch entry of the Dependency Guard (not the Database Guard). */
function isDependencyGuard(guard) {
  return guard !== DATABASE_GUARD;
}

/** The Environment filter's choices, in their fixed order, with their words. */
export const SHOW_ORDER = Object.freeze([SCOPE_ALL, 'production', SCOPE_DEVELOPMENT, 'lane_1', 'lane_2']);
export const SHOW_LABELS = Object.freeze({
  all: 'All environments', production: 'Production', development: 'Development',
  lane_1: 'Development Lane 1', lane_2: 'Development Lane 2',
});

/** The five areas (PL ruling); an unmapped id is shown as it is. */
export const AREA_NAMES = Object.freeze({
  'uv-world-root': 'Os (Python)',
  'uv-world-assessment': 'Assessment Center (Python)',
  'uv-world-device-agents': 'Spark agent (Python)',
  'cargo-world-observer': 'Rust',
  'cargo-world-seed': 'Rust',
  caddy: 'Tools',
  'tunnel-client': 'Tools',
  [HOST_GUARD]: 'Tools',
});

/** The dependency name of a subject shown as one row (no rows, no checks). */
export const SUBJECT_NAMES = Object.freeze({
  'cargo-world-seed': 'Crate stock (seed)',
  'cargo-world-observer': 'Observer',
});

export function subjectName(guard) {
  return Object.prototype.hasOwnProperty.call(SUBJECT_NAMES, guard) ? SUBJECT_NAMES[guard] : areaLabel(guard);
}

/** A subject's own fact longer than this is shortened in its cell (the whole text in `full`). */
export const SHORT_FACT = 32;

/** The guards of the entry level: one tile each, in this order (BL-194 B1-5: the Database Guard). */
export const GUARDS = Object.freeze([
  Object.freeze({ id: 'dependency', title: 'Dependency Guard' }),
  Object.freeze({ id: 'database', title: 'Database Guard' }),
]);

export function areaLabel(id) {
  return Object.prototype.hasOwnProperty.call(AREA_NAMES, id) ? AREA_NAMES[id] : String(id);
}

/**
 * The Spark agent in production (PL ruling): deployed to the Spark
 * from the MainHost's lock, so its installed side is not measured here. Its
 * package rows without an installed fact, and its unknown environment and
 * interpreter checks, are `Deployed`: never a deviation, never not verifiable.
 */
export const SPARK_AGENT = Object.freeze({ guard: 'uv-world-device-agents', env: 'production' });
const DEPLOYED_CHECKS = Object.freeze(['environment', 'interpreter_conformity']);
export const DEPLOYED_TEXT = 'deployed';

/** Badge vocabulary (PL rulings): word + `data-status` of `.os-badge`. */
export const STATUS = Object.freeze({
  DEVIATION: Object.freeze({ word: 'Deviation', badge: 'degraded' }),
  OK: Object.freeze({ word: 'As declared', badge: 'healthy' }),
  NO_DEVIATIONS: Object.freeze({ word: 'No deviations', badge: 'healthy' }),
  UNKNOWN: Object.freeze({ word: 'Not verifiable', badge: 'unknown' }),
  STALE: Object.freeze({ word: 'Not current', badge: 'stale' }),
  NOT_DECLARED: Object.freeze({ word: 'Not declared', badge: 'info' }),
  NOT_APPLICABLE: Object.freeze({ word: 'Not applicable', badge: 'info' }),
  OBSERVED: Object.freeze({ word: 'Observed', badge: 'info' }),
  DEPLOYED: Object.freeze({ word: 'Deployed', badge: 'info' }),
  SCANNING: Object.freeze({ word: 'Scanning', badge: 'info' }),
  UPDATES: Object.freeze({ word: 'Updates available', badge: 'info' }),
  TIME: Object.freeze({ word: 'Time', badge: 'info' }),
  NO_DATA: Object.freeze({ word: 'No data yet', badge: 'info' }),
});

/** The Observer's own state beside the title (UNAVAILABLE = offline with its cause). */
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

/** Rows whose missing latest is shown as `?` (a dependency with an upstream). */
const VERSIONED_KINDS = Object.freeze(['PACKAGE', 'CRATE', 'TOOL']);
export const MISSING_LATEST = '?';

/** A verdict (row state / check verdict) as a STATUS key. */
export function statusKey(state) {
  switch (state) {
    case 'DRIFT': case 'violates': return 'DEVIATION';
    case 'CONFORMS': case 'conforms': return 'OK';
    case 'UNKNOWN': case 'unknown': return 'UNKNOWN';
    case 'NOT_DECLARED': return 'NOT_DECLARED';
    case 'NOT_APPLICABLE': return 'NOT_APPLICABLE';
    case 'OBSERVED': return 'OBSERVED';
    default: return 'UNKNOWN';
  }
}

/** Combined order of a PC tool's verdicts over several roots. */
const WORST_ORDER = ['DEVIATION', 'UNKNOWN', 'OK', 'NOT_DECLARED', 'OBSERVED', 'NOT_APPLICABLE'];

function worstOf(keys) {
  for (const key of WORST_ORDER) if (keys.includes(key)) return key;
  return 'NOT_DECLARED';
}

export function envLabel(id) {
  const env = ENVIRONMENTS.find((e) => e.id === id);
  if (env) return env.label;
  return Object.prototype.hasOwnProperty.call(SHOW_LABELS, id) ? SHOW_LABELS[id] : String(id);
}

function subjectsOf(current) {
  return (current && Array.isArray(current.subjects)) ? current.subjects : [];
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

function latestOf(kind, fact) {
  const text = value(fact);
  if (text) return text;
  return VERSIONED_KINDS.includes(kind) ? MISSING_LATEST : '';
}

function isSparkAgent(subject) {
  return subject.guard === SPARK_AGENT.guard && subject.physical_id === SPARK_AGENT.env;
}

// --- rows --------------------------------------------------------------------

function subjectRows(subject, env) {
  const base = {
    env, envs: [env], area: areaLabel(subject.guard), guard: subject.guard,
    stale: notCurrent(subject), busy: busySubject(subject), newer: false,
  };
  if (subject.applicability === 'NOT_APPLICABLE') {
    // Shown, never counted, never a problem (PL ruling: key on applicability).
    return [{
      ...base, key: `${env}|${subject.guard}|na`, dependency: subjectName(subject.guard), kind: 'AREA',
      installed: '', declared: '', latest: '', status: 'NOT_APPLICABLE', stale: false,
      detail: 'Does not apply to this environment.',
    }];
  }
  const spark = isSparkAgent(subject);
  const rows = [];
  const checks = subject.world_checks;
  if (checks && typeof checks === 'object') {
    for (const name of ['lock_currency', 'environment', 'interpreter_conformity']) {
      const check = checks[name];
      if (!check) continue;
      const deployed = spark && DEPLOYED_CHECKS.includes(name) && check.verdict === 'unknown';
      rows.push({
        ...base, key: `${env}|${subject.guard}|check:${name}`, dependency: check.check || name,
        kind: 'CHECK', installed: '', declared: '', latest: '',
        status: deployed ? 'DEPLOYED' : statusKey(check.verdict),
        detail: deployed ? 'Deployed to the Spark from this lock; not measured on this PC.' : (check.detail || ''),
      });
    }
  }
  for (const row of subject.rows || []) {
    const deployed = spark && row.kind === 'PACKAGE' && !row.installed;
    rows.push({
      ...base, key: `${env}|${subject.guard}|${row.row_id}|${row.location || ''}`, dependency: row.name,
      kind: row.kind, installed: deployed ? DEPLOYED_TEXT : value(row.installed), declared: value(row.declared),
      latest: latestOf(row.kind, row.latest), status: deployed ? 'DEPLOYED' : statusKey(row.state),
      detail: deployed ? '' : (row.reason || ''), newer: row.comparison_upstream === 'behind',
    });
  }
  if (rows.length === 0) rows.push(subjectRow(subject, base));
  return rows;
}

// A subject with no rows and no checks (e.g. the crate stock, locked, not
// built): one row from its own facts, its status from its conformity; `No data
// yet` only when it was never collected.
function subjectRow(subject, base) {
  const never = !subject.last_success_at;
  const short = (fact) => {
    const text = value(fact);
    return text.length > SHORT_FACT ? `${text.slice(0, SHORT_FACT - 1)}…` : text;
  };
  const status = never ? 'NO_DATA' : statusKey(subject.conformity);
  const full = [['Installed', subject.installed], ['Declared', subject.declared], ['Latest', subject.latest]]
    .filter(([, fact]) => value(fact).length > SHORT_FACT).map(([name, fact]) => `${name}: ${value(fact)}`);
  return {
    ...base, key: `${base.env}|${subject.guard}|subject`, dependency: subjectName(subject.guard), kind: 'SUBJECT',
    installed: never ? '' : short(subject.installed), declared: never ? '' : short(subject.declared),
    latest: never ? '' : short(subject.latest), status,
    detail: never && subject.error && subject.error.detail ? subject.error.detail : '',
    full: never ? '' : full.join(' · '),
  };
}

/**
 * The list rows of a set of environments: each environment's own rows, then
 * every PC tool once, its verdict per covered root combined (Deviation, else
 * Not verifiable, else As declared, else the rest), its environments in `envs`.
 *
 * @param {object|null} current  `/current`'s `current` document
 * @param {string[]} envs        the covered environments, in their order
 */
export function listRows(current, envs) {
  const subjects = subjectsOf(current);
  const out = [];
  for (const env of envs) {
    for (const subject of subjects) {
      if (subject.physical_id === env && subject.guard !== HOST_GUARD && isDependencyGuard(subject.guard)) {
        out.push(...subjectRows(subject, env));
      }
    }
  }
  const host = subjects.find((s) => s.guard === HOST_GUARD && s.physical_id === HOST_GUARD);
  for (const row of (host && host.rows) || []) {
    const verdicts = (row.per_root || []).filter((entry) => envs.includes(entry.root));
    if (verdicts.length === 0) continue;
    const covered = envs.filter((env) => verdicts.some((v) => v.root === env));
    const declared = Array.from(new Set(verdicts.map((v) => value(v.declared)).filter(Boolean))).join(', ');
    out.push({
      key: `host|${row.row_id}|${row.location || ''}|${covered.join('+')}`,
      env: covered.length === 1 ? covered[0] : null,
      envs: covered,
      area: areaLabel(HOST_GUARD),
      guard: HOST_GUARD,
      dependency: row.name,
      kind: row.kind,
      installed: value(row.installed),
      declared,
      latest: latestOf(row.kind, row.latest),
      status: worstOf(verdicts.map((v) => statusKey(v.state))),
      detail: row.reason || '',
      stale: notCurrent(host),
      busy: busySubject(host),
      newer: row.comparison_upstream === 'behind',
    });
  }
  return out;
}

// --- the one counting rule (lines, filter, badges) ---------------------------

/** An issue: a deviation, not verifiable, or outdated data (a newer upstream version never is). */
export function isIssue(row) {
  return row.status === 'DEVIATION' || row.status === 'UNKNOWN' || Boolean(row.stale);
}

/**
 * Deviations (DRIFT rows, violated checks), not verifiable (UNKNOWN rows and
 * checks) and outdated rows. Never counted: NOT_APPLICABLE, NOT_DECLARED,
 * OBSERVED, DEPLOYED, No data yet, a missing latest.
 */
export function countRows(rows) {
  return {
    deviations: rows.filter((r) => r.status === 'DEVIATION').length,
    notVerifiable: rows.filter((r) => r.status === 'UNKNOWN').length,
    stale: rows.filter((r) => r.stale).length,
  };
}

// --- the environment lines -------------------------------------------------------

/** The configured environments (`/health.roots`) in their fixed order. */
export function configuredEnvironments(roots) {
  const list = Array.isArray(roots) ? roots : [];
  return ENVIRONMENTS.map((e) => e.id).filter((id) => list.includes(id));
}

/** Dependency batch activity per environment: queued, waiting or running (database entries never count). */
export function busyEnvironments(batch, current) {
  const busy = new Set();
  for (const entry of (batch && batch.queued) || []) {
    if (isDependencyGuard(entry.guard)) busy.add(entry.physical_id);
  }
  for (const entry of (batch && batch.waiting) || []) {
    if (isDependencyGuard(entry.guard)) busy.add(entry.physical_id);
  }
  for (const subject of subjectsOf(current)) {
    if (busySubject(subject) && subject.physical_id !== HOST_GUARD && isDependencyGuard(subject.guard)) {
      busy.add(subject.physical_id);
    }
  }
  return busy;
}

/** One cadence of a set of schedule entries, `Mixed` when they differ, null when none is served. */
export function selectionCadence(entries) {
  if (!Array.isArray(entries) || entries.length === 0) return null;
  const cadences = Array.from(new Set(entries.map((e) => e.cadence)));
  return cadences.length === 1 ? cadences[0] : 'Mixed';
}

/** The earliest served `next_due` of a set of entries, or null. */
export function nextScan(entries) {
  const due = (Array.isArray(entries) ? entries : []).map((e) => e.next_due).filter(Boolean).sort();
  return due.length ? due[0] : null;
}

function nounCount(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

/** The view's one time format: date and hour:minute in the browser's locale, no seconds; null without a time. */
export function shortTime(iso) {
  if (!iso) return null;
  const date = new Date(iso);
  if (isNaN(date.getTime())) return String(iso);
  return date.toLocaleString(undefined, {
    year: 'numeric', month: 'numeric', day: 'numeric', hour: 'numeric', minute: '2-digit',
  });
}

/**
 * One line per configured environment: its state (`No deviations`,
 * `N deviations`, or `No data yet` when never collected), its figures
 * (`N updates available`: rows whose `comparison_upstream` is `behind`, a PC
 * tool once per environment it applies to; not verifiable; outdated;
 * scanning), `updated` (the most recent successful collection of that
 * environment), its next scan and the cadence its schedule control shows
 * (one cadence, `Mixed`, or null while `/schedule` is not read).
 */
export function environmentLines(current, batch, schedule, roots) {
  const busy = busyEnvironments(batch, current);
  const subjects = subjectsOf(current);
  return configuredEnvironments(roots).map((env) => {
    const own = subjects.filter((s) => s.physical_id === env && isDependencyGuard(s.guard));
    const collected = own.some((s) => s.last_success_at);
    const rows = listRows(current, [env]);
    const counts = countRows(rows);
    const updates = collected ? rows.filter((r) => r.newer).length : 0;
    const entries = schedule && Array.isArray(schedule.entries)
      ? schedule.entries.filter((e) => e.physical_environment_id === env && isDependencyGuard(e.guard_id))
      : null;
    let state = 'NO_DEVIATIONS';
    let stateText = STATUS.NO_DEVIATIONS.word;
    const times = own.map((s) => s.last_success_at).filter(Boolean).sort();
    if (!collected) { state = 'NO_DATA'; stateText = STATUS.NO_DATA.word; }
    else if (counts.deviations > 0) { state = 'DEVIATION'; stateText = nounCount(counts.deviations, 'deviation', 'deviations'); }
    return {
      env,
      label: envLabel(env),
      collected,
      state,
      stateText,
      notVerifiableText: collected && counts.notVerifiable > 0 ? `${counts.notVerifiable} not verifiable` : null,
      updates,
      updatesText: updates > 0 ? nounCount(updates, 'update available', 'updates available') : null,
      outdated: collected && counts.stale > 0,
      busy: busy.has(env),
      updated: times.length ? times[times.length - 1] : null,
      ...counts,
      nextScan: entries === null ? null : nextScan(entries),
      cadence: entries === null ? null : selectionCadence(entries),
    };
  });
}

// --- the list header's filters ----------------------------------------------------

/** The Environment filter's choices for these roots: only what the roots hold. */
export function showScopes(roots) {
  const envs = configuredEnvironments(roots);
  if (envs.length === 0) return [];
  return SHOW_ORDER.filter((scope) => {
    if (scope === SCOPE_ALL) return true;
    if (scope === SCOPE_DEVELOPMENT) return LANES.some((id) => envs.includes(id));
    return envs.includes(scope);
  });
}

/** The environments an Environment choice covers. */
export function scopeEnvironments(scope, roots) {
  const envs = configuredEnvironments(roots);
  if (scope === SCOPE_ALL) return envs;
  if (scope === SCOPE_DEVELOPMENT) return LANES.filter((id) => envs.includes(id));
  return envs.includes(scope) ? [scope] : [];
}

/** The areas present in a set of rows, in name order. */
export function areasOf(rows) {
  return Array.from(new Set(rows.map((r) => r.area))).sort();
}

/**
 * The rows the list shows.
 *
 * @param {Array<object>} rows
 * @param {{issues?: boolean, area?: string, text?: string, newer?: boolean}} filters
 *   issues (default): deviations, not verifiable and outdated rows only;
 *   newer: rows whose `comparison_upstream` is `behind` (a filter only).
 */
export function filterRows(rows, { issues = true, area = '', text = '', newer = false } = {}) {
  const needle = String(text || '').trim().toLowerCase();
  return rows.filter((row) => {
    if (issues && !isIssue(row)) return false;
    if (newer && !row.newer) return false;
    if (area && row.area !== area) return false;
    if (needle && !`${row.dependency} ${row.detail}`.toLowerCase().includes(needle)) return false;
    return true;
  });
}

/** The first column of a row: its environment, or a PC tool's environments. */
export function rowEnvironments(row) {
  return (row.envs || [row.env]).map(envLabel).join(', ');
}
