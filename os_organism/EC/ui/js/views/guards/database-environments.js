// Pure mapping for the Database Guard page across environments (BL-194 B1-7):
// the own Observer's `/databases` answer (B1-D7: its own database subject
// beside the ones it relays from the other instances, in memory only) in, one
// entry, one line and the rows per configured environment out. No DOM, no
// fetch, no clock reads (`now` is passed in), no globals.
//
// Source (Observer FACT_SHEET "Relay of database observations", binding):
//   /databases {instance, published_at, environments[]}: per environment
//   {environment, source own|peer|null, instance, state, reason, conformity,
//   schema_version, generation, committed_at, received_at, checked_at,
//   subject}. Only OBSERVED carries a conformity; NOT_CURRENT and PAUSED keep
//   the attributed subject; every other state has none.
//
// Environment availability is not database conformity: an environment that
// is not OBSERVED shows its state in words, no figures, and is never counted
// as conforming or as zero deviations; its rows (NOT_CURRENT, PAUSED) read
// Not current and are not counted. An Observer that does not serve
// /databases can still supply independent own evidence via /current.

import { DATABASE_GUARD, configuredEnvironments, countRows, envLabel, isIssue } from './guards-model.js';
import {
  databaseScheduleEntry, databaseSubject, ownEnvironment, subjectRows,
} from './database-model.js';

/**
 * The environment states the Observer serves (src/relay.rs `EnvironmentState`,
 * SCREAMING_SNAKE_CASE), each with the page's word, badge status and sentence.
 * `who` is "this Observer" for the own environment, else "the <instance>
 * Observer". Pinned against relay.rs by js/panels/guards-view.test.js.
 */
export const ENVIRONMENT_STATES = Object.freeze({
  OBSERVED: Object.freeze({
    word: 'Observed', badge: 'info',
    text: () => null,
  }),
  NOT_CURRENT: Object.freeze({
    word: 'Not current', badge: 'stale',
    text: (e, t) => `Not current: ${e.who} has not answered since ${t(e.receivedAt)}. Its last observation, committed ${t(e.committedAt)}, is shown and not counted.`,
  }),
  UNREACHABLE: Object.freeze({
    word: 'No answer', badge: 'unknown',
    text: (e) => `No answer from ${e.who} since this page's Observer started. It may not be running, or it did not answer in time.`,
  }),
  PAUSED: Object.freeze({
    word: 'Paused', badge: 'degraded',
    text: (e) => `${capital(e.who)} is paused (${e.reason || 'no reason given'}): what it last committed is frozen and not counted.`,
  }),
  NOT_SUPPORTED: Object.freeze({
    word: 'Not supported', badge: 'info',
    text: (e) => `${capital(e.who)} is an older version (state schema ${e.schemaVersion === null ? '?' : e.schemaVersion}) without the Database Guard.`,
  }),
  NOT_OBSERVED_YET: Object.freeze({
    word: 'No data yet', badge: 'info',
    text: () => 'No database observation of this environment yet.',
  }),
  OBSERVATION_FAILED: Object.freeze({
    word: 'Observation failed', badge: 'offline',
    text: (e) => `The database collection of this environment failed: ${e.reason || 'no reason given'}.`,
  }),
  NOT_VERIFIABLE: Object.freeze({
    word: 'Not verifiable', badge: 'unknown',
    text: (e) => `The answer for this environment could not be verified as ${e.who}'s own observation: ${e.reason || 'no reason given'}.`,
  }),
  NOT_CONFIGURED: Object.freeze({
    word: 'Not configured', badge: 'info',
    text: () => 'No Observer instance of this machine observes this environment.',
  }),
});

/** The page-level sentence when the Observer does not serve /databases. */
export const NOT_REPORTED_TEXT = 'Other environments are not reported by this Observer (it serves no /databases); only the own environment is shown.';
/** The line meta of another environment. */
export const OBSERVED_BY = (instance) => `Observed by the ${instance} Observer`;

function capital(text) {
  return text ? text[0].toUpperCase() + text.slice(1) : text;
}

function isObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

/** Whether `state` is one the page knows. */
export function isKnownState(state) {
  return typeof state === 'string' && Object.prototype.hasOwnProperty.call(ENVIRONMENT_STATES, state);
}

/** The word, badge and sentence of an entry's state; an unknown state is shown as served. */
export function stateWords(entry, formatTime = (iso) => iso || '–') {
  const t = (iso) => (iso ? formatTime(iso) : '–');
  if (!isKnownState(entry.state)) {
    return { word: `${String(entry.state)} (unrecognised)`, badge: 'unknown',
      text: `State ${String(entry.state)} is not known to this page.` };
  }
  const known = ENVIRONMENT_STATES[entry.state];
  return { word: known.word, badge: known.badge, text: known.text(entry, t) };
}

/** Whether the Observer's /databases answer is one (an object with environments). */
function servedDocument(databases) {
  return isObject(databases) && Array.isArray(databases.environments) ? databases : null;
}

/**
 * The read state of /databases: `served` (a document), `not_served` (the
 * Observer answered 404: an older Observer), `unread` (nothing yet, or a read
 * error: the own environment from /current meanwhile).
 */
export function databasesStatus(data) {
  const error = data?.errors?.databases;
  if (!error && servedDocument(data?.databases)) return 'served';
  return error && error.status === 404 ? 'not_served' : 'unread';
}

function entryFromServed(raw, own) {
  const subject = isObject(raw.subject) ? raw.subject : null;
  const instance = typeof raw.instance === 'string' ? raw.instance : null;
  const isOwn = raw.source === 'own';
  return {
    env: raw.environment,
    label: envLabel(raw.environment),
    own: isOwn || raw.environment === own,
    source: raw.source || null,
    instance,
    who: isOwn ? 'this Observer' : `the ${instance || 'unknown'} Observer`,
    state: raw.state,
    reason: typeof raw.reason === 'string' ? raw.reason : null,
    conformity: raw.state === 'OBSERVED' ? (raw.conformity || null) : null,
    schemaVersion: raw.schema_version === undefined ? null : raw.schema_version,
    generation: raw.generation === undefined ? null : raw.generation,
    committedAt: raw.committed_at || null,
    receivedAt: raw.received_at || null,
    checkedAt: raw.checked_at || null,
    // Only these states carry the source's subject (FACT_SHEET); any other
    // state never shows one, whatever arrives.
    subject: ['OBSERVED', 'NOT_CURRENT', 'PAUSED'].includes(raw.state) ? subject : null,
  };
}

/** The own environment from /current alone (an Observer without /databases). */
function ownFromCurrent(data) {
  const current = data.current && data.current.current;
  const own = ownEnvironment(current, data.schedule);
  if (!own) return null;
  const subject = databaseSubject(current);
  const paused = Boolean(data.health && data.health.pause);
  let state = 'OBSERVED';
  let reason = null;
  if (paused) {
    state = 'PAUSED';
    reason = data.health.pause.reason || null;
  } else if (!subject || !subject.last_success_at) {
    state = subject && subject.error ? 'OBSERVATION_FAILED' : 'NOT_OBSERVED_YET';
    reason = subject && subject.error ? [subject.error.code, subject.error.detail].filter(Boolean).join(': ') : null;
  }
  return {
    env: own,
    label: envLabel(own),
    own: true,
    source: 'own',
    instance: current ? current.instance : null,
    who: 'this Observer',
    state,
    reason,
    conformity: state === 'OBSERVED' && subject ? subject.conformity : null,
    schemaVersion: current ? current.schema_version : null,
    generation: current ? current.generation : null,
    committedAt: current ? current.committed_at || null : null,
    receivedAt: null,
    checkedAt: null,
    subject: ['OBSERVED', 'PAUSED'].includes(state) ? subject : null,
  };
}

// A local read failure does not change the last state reported by the source.
function retained(entry, readFailure) {
  return { ...entry, readFailure, conformity: null };
}

function countable(entry) {
  return !entry.readFailure && entry.state === 'OBSERVED';
}

export function environmentEntries(data) {
  const roots = configuredEnvironments(data?.health?.roots);
  const status = databasesStatus(data);
  const raw = servedDocument(data?.databases)?.environments || [];
  const own = raw.find((e) => e?.source === 'own')?.environment;
  const entries = roots
    .map((env) => raw.find((e) => e?.environment === env))
    .filter(Boolean)
    .map((e) => entryFromServed(e, own));
  if (status === 'served') return { entries, notReported: false, status };

  const notReported = status === 'not_served';
  const failure = notReported ? '/databases unavailable (404)' : '/databases read failed';
  let history = entries.map((e) => retained(e, failure));
  const fallback = data?.current && ownFromCurrent(data);
  if (fallback) {
    // Prefer independent own evidence, never two copies or two sets of controls.
    const prior = ownEntry(history);
    if (!prior?.subject || (!data.errors?.current && fallback.subject)) {
      const local = data.errors?.current ? retained(fallback, '/current read failed') : fallback;
      history = history.filter((e) => !e.own && e.env !== local.env);
      history.push(local);
      history.sort((a, b) => roots.indexOf(a.env) - roots.indexOf(b.env));
    }
  }
  return { entries: history, notReported, status };
}

/** The own environment's entry, or null. */
export function ownEntry(entries) {
  return (entries || []).find((e) => e.own) || null;
}

/**
 * Freeze retained rows just like NOT_CURRENT and PAUSED without changing
 * source freshness. Source-stale issues in a usable OBSERVED answer still count.
 */
export function environmentRows(entries, now) {
  const out = [];
  for (const entry of entries || []) {
    if (!entry.subject) continue;
    const counted = countable(entry);
    for (const row of subjectRows({ ...entry.subject, physical_id: entry.env }, now)) {
      const frozen = !counted;
      out.push({
        ...row,
        env: entry.env,
        envs: [entry.env],
        envState: entry.state,
        source: entry.source,
        instance: entry.instance,
        counted,
        stale: frozen ? true : row.stale,
        status: frozen && row.status === 'OK' ? 'STALE' : row.status,
        busy: counted ? row.busy : false,
      });
    }
  }
  return out;
}

/** The rows the list shows: the filter's environments; Issues = counted issues. */
export function shownRows(rows, { envs, issues = true }) {
  return (rows || []).filter((row) => {
    if (envs && !envs.includes(row.env)) return false;
    if (issues && !(row.counted && isIssue(row))) return false;
    return true;
  });
}

/** Figures of the counted rows (of OBSERVED environments) in `envs`. */
export function countedFigures(rows, envs) {
  return countRows((rows || []).filter((r) => r.counted && (!envs || envs.includes(r.env))));
}

function nounCount(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

/**
 * One line per entry, the shape guards-view.js draws (`_lineState`): an
 * OBSERVED environment with its figures (counted rows only), any other with
 * `availability` (its state word, badge and sentence) and no figures.
 * Activity, next scan and cadence are the own environment's only.
 */
export function environmentLines(entries, rows, batch, schedule, formatTime) {
  return (entries || []).map((entry) => {
    const own = entry.own;
    const subject = entry.subject;
    const updated = subject && subject.last_success_at ? subject.last_success_at : null;
    const base = {
      env: entry.env,
      label: entry.label,
      own,
      instance: entry.instance,
      source: entry.source,
      entry,
      updates: 0,
      updatesText: null,
      figureNoun: 'databases',
      updated,
      busy: false,
      nextScan: null,
      cadence: null,
      deviations: 0,
      notVerifiable: 0,
      stale: 0,
      notVerifiableText: null,
      outdated: false,
      availability: null,
    };
    if (own) {
      const queued = [...((batch && batch.queued) || []), ...((batch && batch.waiting) || [])]
        .some((e) => e.guard === DATABASE_GUARD && e.physical_id === entry.env);
      base.busy = queued || Boolean(!entry.readFailure && subject && (subject.activity === 'QUEUED' || subject.activity === 'RUNNING'));
      const schedEntry = schedule && Array.isArray(schedule.entries) ? databaseScheduleEntry(schedule) : undefined;
      base.nextScan = schedEntry ? (schedEntry.next_due || null) : null;
      base.cadence = schedEntry === undefined ? null : (schedEntry ? schedEntry.cadence : 'No');
    }
    if (!countable(entry)) {
      const words = entry.readFailure ? {
        word: 'Last known', badge: 'stale', text: retrievalNote(entry),
      } : stateWords(entry, formatTime);
      return { ...base, state: 'AVAILABILITY', stateText: words.word, collected: false, availability: words };
    }
    const counts = countedFigures(rows, [entry.env]);
    const collected = Boolean(updated);
    let state = 'NO_DEVIATIONS';
    let stateText = 'No deviations';
    if (!collected) { state = 'NO_DATA'; stateText = 'No data yet'; }
    else if (counts.deviations > 0) { state = 'DEVIATION'; stateText = nounCount(counts.deviations, 'deviation', 'deviations'); }
    return {
      ...base,
      ...counts,
      state,
      stateText,
      collected,
      notVerifiableText: collected && counts.notVerifiable > 0 ? `${counts.notVerifiable} not verifiable` : null,
      outdated: collected && counts.stale > 0,
    };
  });
}

function retrievalNote(entry) {
  return `${entry.readFailure}. Last reported state was ${stateWords(entry).word}. Last-known evidence is not counted.`;
}

/** The source facts of a selected row's environment, for the detail. */
export function sourceSection(entry, formatTime) {
  const t = (iso) => (iso ? formatTime(iso) : '–');
  const facts = [
    ['Environment', entry.label],
    ['Observed by', entry.own ? `this Observer (${entry.instance || '–'})` : `the ${entry.instance || 'unknown'} Observer`],
    [entry.readFailure ? 'Last reported environment state' : 'Environment state', stateWords(entry, formatTime).word],
    ['Committed', t(entry.committedAt)],
  ];
  if (!entry.own) {
    facts.push(['Received', t(entry.receivedAt)], ['Checked', t(entry.checkedAt)]);
  }
  const notes = [];
  if (entry.readFailure) {
    notes.push({ status: 'stale', text: retrievalNote(entry) });
  } else if (entry.state !== 'OBSERVED') {
    const words = stateWords(entry, formatTime);
    notes.push({ status: words.badge === 'degraded' ? 'degraded' : 'stale', text: words.text });
  }
  return { id: 'source', title: 'Source', facts, items: [], notes };
}
