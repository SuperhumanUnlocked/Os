// Pure mapping for the Database Guard page (BL-194 B1-5): the Observer's
// documents in, the own environment line, the database rows, the detail
// sections and the schedule notice out. No DOM, no fetch, no clock reads
// (`now` is passed in, in ms), no globals.
//
// Sources (Observer FACT_SHEET, binding; database_reporting FACT_SHEET, the
// result contract):
//   /current  the subject `database@<own>` (guard `database`; physical_id =
//             the Observer's own environment), its `database_rows[]`: one row
//             per store role {role, path, presence, identity, binding,
//             observed_at, freshness, historical, conformity, schema,
//             reference, backup, health, extraction_truncated, error}.
//   /batch    {queued[{guard, physical_id}], waiting[]}.
//   /schedule entries[] (the own environment's `database` entry) and
//             `database_schedule` {state: ABSENT|LOADED|UNLOADABLE, findings[]}.
//
// Every inner value is read in the spelling the Observer serves
// (src/state/model.rs, serde SCREAMING_SNAKE_CASE): `SERVED` below is the one
// place that names them (WO-UI-D). A value outside `SERVED` is shown as served
// with "(unrecognised)" and is never read as none, absent or conforming.
//
// Nothing is re-derived that the Observer states: a row's verdict is its
// `conformity`; facts that are historical or not FRESH are "Not current" and
// never "As declared". Backup evidence never decides a verdict (no owner
// declares a backup duty: policy `not_declared`, optional evidence), and
// reference differences outside the binding subset are informational.

import { DATABASE_GUARD, STATUS, countRows, envLabel, shortTime, statusKey } from './guards-model.js';

/** The page's guard descriptor id (guards-model.js GUARDS). */
export const DATABASE_GUARD_ID = DATABASE_GUARD;

/** The area of each store role (PL ruling); an unmapped role is shown as it is. */
export const DATABASE_AREAS = Object.freeze({
  registry: 'Os',
  governance: 'Os',
  access: 'Os',
  assessment: 'Assessment Center',
});

export function databaseArea(role) {
  return Object.prototype.hasOwnProperty.call(DATABASE_AREAS, role) ? DATABASE_AREAS[role] : String(role);
}

/** The words of the page (every text of this guard that is not a STATUS word). */
export const DATABASE_TEXT = Object.freeze({
  FILE_MISSING: 'File missing',
  NOT_INSPECTABLE: 'Not inspectable',
  UNVERSIONED: 'Unversioned',
  NO_BACKUP: 'None',
  OPTIONAL: 'Optional evidence',
  NO_OWN_ENVIRONMENT: 'This Observer has no own environment, so it observes no database. '
    + 'Nothing is shown and nothing can be scanned.',
  NOT_OBSERVED: 'No database of this environment has been observed yet.',
  NO_ROWS: 'The last observation names no database.',
  AS_DECLARED_NOTE: 'As declared means the binding checks passed at the last observation; '
    + 'it is not continuous coverage.',
  SCHEDULE_UNLOADABLE: 'The database schedule file cannot be loaded, so database schedules are off. '
    + 'The operator repairs it with the Observer verb repair-database-schedule.',
  SCHEDULE_FINDINGS: 'Schedule entries that are never due:',
  REMOVED: 'This database is no longer reported by the Observer. Its evidence is not shown.',
  BOUNDED: 'more not listed (bounded)',
  EXTRACTION_TRUNCATED: 'The extraction stopped at a bound: schema and reference are not established.',
  REFERENCE_INFORMATIONAL: 'Informational: no owner declaration requires these to be equal.',
  UNRECOGNISED: '(unrecognised)',
  NONE: 'None',
  BEYOND_EXACT: '(beyond the browser\'s exact integer range)',
  BACKUP_POLICY: 'No owner declares a backup duty (policy not declared): optional evidence. '
    + 'A missing backup is no deviation; count and age prove neither integrity nor a restore.',
});

/**
 * The values the Observer serves inside the database subject, exactly as it
 * spells them, each with the page's word; `enum` names the Rust enum of
 * `Gepetto/Epoptis/observer/src/state/model.rs` the set mirrors (pinned by
 * js/panels/guards-view.test.js against that file's variants).
 */
export const SERVED = Object.freeze({
  presence: Object.freeze({ enum: 'StorePresence', words: Object.freeze({
    EXPECTED_PRESENT: 'Present', EXPECTED_MISSING: 'Missing', UNKNOWN: 'Not inspectable' }) }),
  freshness: Object.freeze({ enum: 'Freshness', words: Object.freeze({
    FRESH: 'Fresh', STALE: 'Stale', UNKNOWN: 'Unknown' }) }),
  conformity: Object.freeze({ enum: 'Conformity', words: Object.freeze({
    CONFORMS: 'Conforms', DRIFT: 'Drift', UNKNOWN: 'Unknown', NOT_DECLARED: 'Not declared' }) }),
  schemaConformity: Object.freeze({ enum: 'SchemaConformity', words: Object.freeze({
    CONFORMING: 'Conforming', NONCONFORMING: 'Nonconforming', UNKNOWN: 'Not established' }) }),
  version: Object.freeze({ enum: 'VersionRelation', words: Object.freeze({
    EQUAL: 'Equal to the declaration', BEHIND: 'Behind the declaration', AHEAD: 'Ahead of the declaration',
    UNVERSIONED: 'Unversioned' }) }),
  stamp: Object.freeze({ enum: 'StampState', words: Object.freeze({
    OK: 'Ok', UNSTAMPED: 'Unstamped', DIVERGENT: 'Divergent' }) }),
  referenceStatus: Object.freeze({ enum: 'ReferenceStatus', words: Object.freeze({
    CONFORMS: 'Conforms (binding subset equal)', DRIFT: 'Drift (binding subset differs)',
    NOT_DECLARED: 'Not declared (no owner requires equality)', UNKNOWN: 'Not established' }) }),
  backupPolicy: Object.freeze({ enum: 'BackupPolicy', words: Object.freeze({
    NOT_DECLARED: 'Not declared' }) }),
  backupKind: Object.freeze({ enum: 'BackupKind', words: Object.freeze({
    DATABASE_SNAPSHOT: 'Database snapshots', PARTIAL_EXPORT: 'Partial exports' }) }),
  locationState: Object.freeze({ enum: 'BackupLocationState', words: Object.freeze({
    PRESENT: 'Present', EMPTY: 'Empty', ABSENT: 'Absent', UNREADABLE: 'Unreadable', FOREIGN: 'Foreign' }) }),
});

/** Whether `value` is one of the served values of `set` (a SERVED key). */
export function isServed(set, value) {
  return typeof value === 'string' && Object.prototype.hasOwnProperty.call(SERVED[set].words, value);
}

/** The page's word for a served value; any other value as served with "(unrecognised)"; '–' for none. */
export function servedWord(set, value) {
  if (value === null || value === undefined) return '–';
  if (isServed(set, value)) return SERVED[set].words[value];
  return `${String(value)} ${DATABASE_TEXT.UNRECOGNISED}`;
}

/** The six parts of a row's binding text, in their order (`environment|content_digest|…`). */
export const BINDING_PARTS = Object.freeze([
  'Environment', 'Content digest', 'State root', 'Active store root', 'Release', 'Generation',
]);

function subjectsOf(current) {
  return (current && Array.isArray(current.subjects)) ? current.subjects : [];
}

function isObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function list(value) {
  return Array.isArray(value) ? value : [];
}

// --- the own environment -----------------------------------------------------

/** The database subject (`database@<own>`), or null. */
export function databaseSubject(current) {
  return subjectsOf(current).find((s) => s.guard === DATABASE_GUARD) || null;
}

/** The own environment's `database` entry of `/schedule`, or null. */
export function databaseScheduleEntry(schedule) {
  return list(schedule && schedule.entries).find((e) => e.guard_id === DATABASE_GUARD) || null;
}

/**
 * The Observer's own environment, as it serves it: the database subject's
 * `physical_id`, else the `database` entry of `/schedule` (served for the own
 * environment only, default `No`); null when neither is served (no own
 * environment: the Observer runs no database collector).
 */
export function ownEnvironment(current, schedule) {
  const subject = databaseSubject(current);
  if (subject) return subject.physical_id;
  const entry = databaseScheduleEntry(schedule);
  return entry ? entry.physical_environment_id : null;
}

// --- rows --------------------------------------------------------------------

function notCurrent(row) {
  return Boolean(row.historical) || row.freshness !== 'FRESH';
}

/** Elapsed time as a short age: `45 s`, `12 min`, `5 h`, `3 d`; null without both times. */
export function ageText(iso, now) {
  if (!iso || typeof now !== 'number') return null;
  const at = new Date(iso).getTime();
  if (Number.isNaN(at)) return null;
  const s = Math.max(0, Math.floor((now - at) / 1000));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  if (s < 86400) return `${Math.floor(s / 3600)} h`;
  return `${Math.floor(s / 86400)} d`;
}

function versionText(schema, presence) {
  if (presence === 'EXPECTED_MISSING') return DATABASE_TEXT.FILE_MISSING;
  if (presence === 'UNKNOWN') return DATABASE_TEXT.NOT_INSPECTABLE;
  if (!isServed('presence', presence)) return servedWord('presence', presence);
  if (!isObject(schema)) return '';
  if (schema.observed_version !== null && schema.observed_version !== undefined) return String(schema.observed_version);
  // No observed version: the served relation names why (`UNVERSIONED` is "Unversioned").
  return schema.version === null || schema.version === undefined ? '' : servedWord('version', schema.version);
}

function declaredText(schema) {
  return isObject(schema) && schema.declared_version !== null && schema.declared_version !== undefined
    ? String(schema.declared_version) : '';
}

/**
 * The Backup cell: the whole-database snapshots (`DATABASE_SNAPSHOT`): count,
 * last, age. `ABSENT`, `EMPTY` or no snapshot location among known kinds is
 * `None`; `UNREADABLE` and `FOREIGN` say so. A location kind, state or policy
 * the page does not know is shown as served, never read as none. `optional`:
 * no owner declares a backup duty (`policy` `NOT_DECLARED`). Without backup
 * evidence (`null`): `–`.
 */
function backupCell(backup, now) {
  if (!isObject(backup)) return { count: 0, last: null, age: null, text: '–', optional: false, note: null };
  const optional = backup.policy === 'NOT_DECLARED';
  const note = isServed('backupPolicy', backup.policy) ? null : `Policy ${servedWord('backupPolicy', backup.policy)}`;
  const locations = list(backup.locations).filter(Boolean);
  const unknownKind = locations.find((l) => !isServed('backupKind', l.kind));
  if (unknownKind) {
    return { count: 0, last: null, age: null, text: servedWord('backupKind', unknownKind.kind), optional, note };
  }
  const location = locations.find((l) => l.kind === 'DATABASE_SNAPSHOT') || null;
  const none = (count = 0) => ({ count, last: null, age: null, text: DATABASE_TEXT.NO_BACKUP, optional, note });
  if (!location) return none();
  if (!isServed('locationState', location.state)) {
    return { count: location.count || 0, last: null, age: null,
      text: servedWord('locationState', location.state), optional, note };
  }
  if (location.state === 'ABSENT' || location.state === 'EMPTY') return none(location.count || 0);
  if (location.state !== 'PRESENT') {
    return { count: location.count || 0, last: null, age: null,
      text: SERVED.locationState.words[location.state], optional, note };
  }
  const last = location.newest_time || null;
  const age = ageText(last, now);
  const parts = [String(location.count), shortTime(last), age].filter(Boolean);
  return { count: location.count, last, age, text: parts.join(' · '), optional, note };
}

/** Reference differences that are present but not binding (informational). */
function informationalReference(reference) {
  if (!isObject(reference)) return false;
  if (reference.status !== 'CONFORMS' && reference.status !== 'NOT_DECLARED') return false;
  return list(reference.missing_keys).length + list(reference.extra_keys).length
    + list(reference.changed_keys).length > 0;
}

/**
 * The status of one database row (PL rulings, the existing vocabulary):
 * DRIFT (a required, qualified deviation: schema nonconforming or the binding
 * reference subset drifts) is `Deviation`; UNKNOWN (required evidence not
 * established) is `Not verifiable`; facts that are historical or not FRESH
 * are `Not current` and never `As declared` (a conforming verdict of old facts
 * shows only `Not current`).
 */
function rowStatus(row) {
  const key = statusKey(row.conformity);
  const stale = notCurrent(row);
  return { status: stale && key === 'OK' ? 'STALE' : key, stale };
}

function detailLine(row) {
  if (isObject(row.error)) return [row.error.code, row.error.detail].filter(Boolean).join(': ');
  if (row.extraction_truncated) return DATABASE_TEXT.EXTRACTION_TRUNCATED;
  if (row.presence === 'EXPECTED_MISSING') return 'The declared file is absent.';
  return '';
}

/**
 * The page's rows, one per served database, in the served (role) order.
 *
 * @param {object|null} current  `/current`'s `current` document
 * @param {number} now           the view's time (ms), for the backup age only
 */
export function databaseRows(current, now) {
  return subjectRows(databaseSubject(current), now);
}

/**
 * The rows of one database subject (the own one from `/current`, or any
 * environment's from `/databases`), one per served database, in the served
 * (role) order; keyed `<environment>|<role>`.
 */
export function subjectRows(subject, now) {
  if (!subject) return [];
  const env = subject.physical_id;
  return list(subject.database_rows).filter((r) => r && typeof r.role === 'string').map((row) => {
    const { status, stale } = rowStatus(row);
    const optional = [];
    if (informationalReference(row.reference)) optional.push('Reference differences');
    const backup = backupCell(row.backup, now);
    if (backup.optional) optional.push('Backup');
    return {
      key: `${env}|${row.role}`,
      env,
      role: row.role,
      area: databaseArea(row.role),
      database: row.role,
      observed: versionText(row.schema, row.presence),
      declared: declaredText(row.schema),
      backup,
      status,
      stale,
      busy: subject.activity === 'QUEUED' || subject.activity === 'RUNNING',
      detail: detailLine(row),
      optional,
      record: row,
    };
  });
}

/** The row with this key in a set of rows, or null (a database no longer reported). */
export function findRow(rows, key) {
  return (Array.isArray(rows) ? rows : []).find((r) => r.key === key) || null;
}

// --- the own environment line -----------------------------------------------------

function nounCount(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

/**
 * The line of the own environment, the same shape as guards-model.js
 * `environmentLines` gives (so the badges are drawn the same way): its state,
 * figures, `updated` (the database subject's last successful collection),
 * `busy` (a queued or running database collection), `nextScan` and `cadence`
 * from the `database` entry of `/schedule` (null while not read). Null without
 * an own environment.
 */
export function databaseLine(current, batch, schedule, now) {
  const env = ownEnvironment(current, schedule);
  if (!env) return null;
  const subject = databaseSubject(current);
  const rows = databaseRows(current, now);
  const counts = countRows(rows);
  const collected = Boolean(subject && subject.last_success_at);
  const queued = [...list(batch && batch.queued), ...list(batch && batch.waiting)]
    .some((e) => e.guard === DATABASE_GUARD && e.physical_id === env);
  const busy = queued || Boolean(subject && (subject.activity === 'QUEUED' || subject.activity === 'RUNNING'));
  const entry = schedule && Array.isArray(schedule.entries) ? databaseScheduleEntry(schedule) : undefined;
  let state = 'NO_DEVIATIONS';
  let stateText = STATUS.NO_DEVIATIONS.word;
  if (!collected) { state = 'NO_DATA'; stateText = STATUS.NO_DATA.word; }
  else if (counts.deviations > 0) { state = 'DEVIATION'; stateText = nounCount(counts.deviations, 'deviation', 'deviations'); }
  return {
    env,
    label: envLabel(env),
    collected,
    state,
    stateText,
    notVerifiableText: collected && counts.notVerifiable > 0 ? `${counts.notVerifiable} not verifiable` : null,
    updates: 0,
    updatesText: null,
    figureNoun: 'databases',
    outdated: collected && counts.stale > 0,
    busy,
    updated: subject && subject.last_success_at ? subject.last_success_at : null,
    ...counts,
    nextScan: entry ? (entry.next_due || null) : null,
    cadence: entry === undefined ? null : (entry ? entry.cadence : 'No'),
  };
}

// --- the schedule notice ---------------------------------------------------------

function findingText(finding) {
  if (typeof finding === 'string') return finding;
  if (isObject(finding)) {
    return finding.detail || finding.reason || [finding.guard_id, finding.physical_environment_id].filter(Boolean).join('@')
      || JSON.stringify(finding);
  }
  return String(finding);
}

/**
 * The callout of `/schedule` `database_schedule`: UNLOADABLE names the operator
 * verb `repair-database-schedule`; findings (entries never due) are listed in
 * any state. ABSENT (no file yet: the schedule is `No`) and LOADED without
 * findings give null.
 */
export function scheduleNotice(schedule) {
  const info = schedule && isObject(schedule.database_schedule) ? schedule.database_schedule : null;
  if (!info) return null;
  const findings = list(info.findings).map(findingText);
  const unloadable = info.state === 'UNLOADABLE';
  if (!unloadable && findings.length === 0) return null;
  return {
    status: unloadable ? 'degraded' : 'info',
    state: info.state,
    text: unloadable ? DATABASE_TEXT.SCHEDULE_UNLOADABLE : null,
    findingsTitle: findings.length ? DATABASE_TEXT.SCHEDULE_FINDINGS : null,
    findings,
  };
}

// --- the detail -------------------------------------------------------------------

function yesNo(value, unknown = 'Unknown') {
  if (value === true) return 'Yes';
  if (value === false) return 'No';
  return unknown;
}

function text(value) {
  if (value === null || value === undefined || value === '') return '–';
  return String(value);
}

function bounded(count) {
  return count ? `${count} ${DATABASE_TEXT.BOUNDED}` : null;
}

/** The binding text's six parts as served (`-` = none; paths as served, lowercased by the Observer). */
function bindingFacts(binding) {
  if (typeof binding !== 'string' || !binding) return [['Binding', text(binding)]];
  const parts = binding.split('|');
  if (parts.length !== BINDING_PARTS.length) return [['Binding', binding]];
  return BINDING_PARTS.map((name, i) => [name, parts[i] === '-' ? DATABASE_TEXT.NONE : text(parts[i])]);
}

/** A served u64 the browser may have rounded (beyond 2^53) is marked as such. */
function bigNumber(value) {
  if (typeof value !== 'number') return text(value);
  return Number.isSafeInteger(value) ? String(value) : `${String(value)} ${DATABASE_TEXT.BEYOND_EXACT}`;
}

/** `modified_ns` (nanoseconds since 1970) as the view's time; '–' without it. */
function modifiedTime(ns) {
  if (typeof ns !== 'number' || !Number.isFinite(ns)) return text(ns);
  const ms = Math.floor(ns / 1e6);
  return shortTime(new Date(ms).toISOString()) || '–';
}

function countOrList(value) {
  if (Array.isArray(value)) return value.length ? value.map(findingText).join(', ') : 'None';
  if (typeof value === 'number') return String(value);
  return text(value);
}

/**
 * The detail of one database: five sections in the order of the design
 * section (provenance, schema, reference, backup and recovery, health), each
 * `{id, title, facts: [[label, value]], items: [{title, values, more}], notes:
 * [{status, text}]}`. Bounded evidence carries a `more` count; a truncated
 * extraction and a historical row are named.
 */
export function databaseDetail(row, now) {
  const r = row.record || {};
  const schema = isObject(r.schema) ? r.schema : {};
  const reference = isObject(r.reference) ? r.reference : {};
  const backup = isObject(r.backup) ? r.backup : {};
  const health = isObject(r.health) ? r.health : {};
  const identity = isObject(r.identity) ? r.identity : null;
  const notes = [];
  if (r.historical) notes.push({ status: 'stale', text: 'Kept from an earlier observation (historical): not current.' });
  else if (r.freshness !== 'FRESH') notes.push({ status: 'stale', text: `Freshness ${servedWord('freshness', r.freshness)}: not current.` });
  if (isObject(r.error)) notes.push({ status: 'offline', text: `Not read: ${[r.error.code, r.error.detail].filter(Boolean).join(': ')}` });
  if (r.extraction_truncated) notes.push({ status: 'degraded', text: DATABASE_TEXT.EXTRACTION_TRUNCATED });

  const provenance = {
    id: 'provenance',
    title: 'Provenance',
    facts: [
      ['Path', text(r.path)],
      ['File', servedWord('presence', r.presence)],
      ['Observed', text(shortTime(r.observed_at))],
      ...bindingFacts(r.binding),
      ['Volume', identity ? bigNumber(identity.volume) : '–'],
      ['File id', identity ? bigNumber(identity.file_id) : '–'],
      ['Size', identity && typeof identity.size === 'number' ? `${bigNumber(identity.size)} bytes` : '–'],
      ['Modified', identity ? modifiedTime(identity.modified_ns) : '–'],
    ],
    items: [],
    notes,
  };
  const schemaSection = {
    id: 'schema',
    title: 'Schema',
    facts: [
      ['Conformity', servedWord('schemaConformity', schema.conformity)],
      ['Not established because', text(schema.unknown)],
      ['Declared version', text(schema.declared_version)],
      ['Observed version', text(schema.observed_version)],
      ['Version', servedWord('version', schema.version)],
      ['Compared to version', text(schema.compared_to_version)],
      ['Identity stamp', servedWord('stamp', schema.identity)],
    ],
    items: [{ title: 'Differences', values: list(schema.differences).map(String), more: bounded(schema.truncated) }],
    notes: [],
  };
  const informational = informationalReference(reference);
  const referenceSection = {
    id: 'reference',
    title: 'Reference',
    facts: [
      ['Status', servedWord('referenceStatus', reference.status)],
      ['Not established because', text(reference.unknown)],
    ],
    items: [
      { title: 'Binding differences', values: list(reference.binding_differences).map(String), more: null },
      { title: 'Missing keys', values: list(reference.missing_keys).map(String), more: null },
      { title: 'Extra keys', values: list(reference.extra_keys).map(String), more: null },
      { title: 'Changed keys', values: list(reference.changed_keys).map(String), more: null },
    ],
    notes: [
      ...(informational || reference.status === 'NOT_DECLARED'
        ? [{ status: 'info', text: `${DATABASE_TEXT.OPTIONAL}. ${DATABASE_TEXT.REFERENCE_INFORMATIONAL}` }] : []),
      ...(reference.truncated ? [{ status: 'info', text: `Keys: ${bounded(reference.truncated)}.` }] : []),
    ],
  };
  const backupItems = list(backup.locations).filter(Boolean).map((l) => ({
    title: servedWord('backupKind', l.kind),
    values: [
      `State: ${servedWord('locationState', l.state)}`,
      `Count: ${l.count === undefined || l.count === null ? '–' : l.count}`,
      `Newest: ${text(shortTime(l.newest_time))}${l.newest_time ? ` (${ageText(l.newest_time, now)} ago)` : ''}`,
    ],
    more: null,
  }));
  const backupSection = {
    id: 'backup',
    title: 'Backup and recovery',
    facts: [
      ['Policy', servedWord('backupPolicy', backup.policy)],
      ['Adjuncts not covered', countOrList(backup.adjuncts_not_covered)],
      ['Retained generations', countOrList(backup.retained_generations)],
      ['Foreign (never counted)', countOrList(backup.foreign)],
    ],
    items: backupItems,
    notes: backup.policy === 'NOT_DECLARED' ? [{ status: 'info', text: DATABASE_TEXT.BACKUP_POLICY }] : [],
  };
  const healthSection = {
    id: 'health',
    title: 'Health',
    facts: [
      ['Reachable', yesNo(health.reachable)],
      ['Readable', yesNo(health.readable, 'Not attempted')],
    ],
    items: [],
    notes: [],
  };
  return [provenance, schemaSection, referenceSection, backupSection, healthSection];
}
