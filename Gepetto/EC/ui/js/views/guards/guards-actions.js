// Pure rules for the page's two governed actions:
// what the page asks S1 for, and what an answer means. No DOM, no fetch, no
// clock, no globals.
//
// The actions go only to S1 (`POST /access/ops/observer/request-scan` and
// `/configure-schedule`, AccessClient), never to the Observer: S1's gate
// decides `observer_control`, a system-managed cluster (MK system_permissions:
// holder internal_0, mode auto, no Governance grant), and S1 speaks the
// control protocol.
//
// HTTP success is not action success (the Governance pattern): the answer
// body decides. ObserverActionResponse (EC/file_service/dtos/ui/observer.py):
//   success  (200) outcome QUEUED | SCHEDULED | RECOVERED, targets[]
//   refused  (200) failure observer_busy | observer_refused |
//                  observer_unavailable | observer_wrong_instance |
//                  observer_request_invalid; reason, detail
//   denied   (403) reason (the gate's token, e.g. cluster_not_granted)
//   error    (409 unsupported_action, 503 s1_unavailable, 500) failure_class
// The operator check answers its own 403 with two keys, {status, reason}.

import { ENVIRONMENTS, SCOPE_ALL, envLabel } from './guards-model.js';

/** The scopes the page sends: `all` (Scan all, Recover) and each environment line. */
export const ACTION_SCOPES = Object.freeze([SCOPE_ALL, ...ENVIRONMENTS.map((e) => e.id)]);

/** The schedule control: [cadence on the wire, label]. Off is `No`. */
export const SCHEDULE_CHOICES = Object.freeze([
  Object.freeze(['No', 'Off']),
  Object.freeze(['Daily', 'Daily']),
  Object.freeze(['Weekly', 'Weekly']),
  Object.freeze(['Monthly', 'Monthly']),
]);

/**
 * A `cluster_not_granted` denial of the two actions. `observer_control` is a
 * system-managed cluster (MK system_permissions): the gate decides it from the
 * system declaration alone, so no Governance grant can change the outcome and
 * the text never advises one. Governance shows the system policy's reason.
 */
export const SYSTEM_POLICY_WORD = 'Refused by system policy';
export const SYSTEM_POLICY_TEXT = 'Refused by system policy: the Observer controls are system-managed, '
  + 'not granted in Governance. Governance shows the reason.';

/** The S1 scope, or null when the page does not send it. */
export function actionScope(scope) {
  return ACTION_SCOPES.includes(scope) ? scope : null;
}

/** The guards the page names on the wire: `database` (BL-194 B1-5); none means the Dependency Guard. */
export const ACTION_GUARDS = Object.freeze(['database']);

function withGuard(body, guard) {
  if (!body || guard === undefined || guard === null) return body;
  return ACTION_GUARDS.includes(guard) ? { ...body, guard } : null;
}

/** `Scan all` / a line's `Scan`: a normal scan of the scope (with `guard` for the Database Guard's `Scan`). */
export function scanBody(scope, guard) {
  const wire = actionScope(scope);
  return withGuard(wire ? { scope: wire, mode: 'normal' } : null, guard);
}

/** `Recover` while the Observer is paused: always every environment. */
export function recoverBody() {
  return { scope: SCOPE_ALL, mode: 'recovery' };
}

/** The body of `configure-schedule`; null for a scope or cadence outside the choices. */
export function scheduleBody(scope, cadence, guard) {
  const wire = actionScope(scope);
  if (!wire || !SCHEDULE_CHOICES.some(([c]) => c === cadence)) return null;
  return withGuard({ scope: wire, cadence }, guard);
}

const OUTCOME_WORDS = Object.freeze({ QUEUED: 'Queued', SCHEDULED: 'Scheduled', RECOVERED: 'Recovered' });

// Targets as the Observer names them (FACT_SHEET "Control"): `[{target}]`,
// with `next_due` (null for No) after SCHEDULED.
function _targets(list, formatTime) {
  const names = (Array.isArray(list) ? list : []).map((t) => {
    if (!t || typeof t !== 'object' || typeof t.target !== 'string') return null;
    if (!Object.prototype.hasOwnProperty.call(t, 'next_due')) return envLabel(t.target);
    return t.next_due ? `${envLabel(t.target)} (next due ${formatTime(t.next_due)})` : envLabel(t.target);
  }).filter(Boolean);
  return Array.from(new Set(names));
}

function _join(...parts) {
  return parts.filter((p) => typeof p === 'string' && p.trim()).join(': ');
}

/**
 * What one answer means, for the badge and the toast.
 *
 * @param {{httpStatus?: number, body?: object|null}} answer  AccessClient's answer
 * @param {(iso: string) => string} [formatTime]  how a served `next_due` is shown
 * @returns {{kind: string, badge: string, word: string, text: string,
 *            followUp: ('fast'|'schedule'|null)}}
 *   kind: success | busy | refused | unavailable | denied | error
 *   followUp: `fast` after QUEUED / RECOVERED (the read loop speeds up at
 *   once), `schedule` after SCHEDULED (/schedule is read again).
 */
export function actionOutcome(answer, formatTime = (iso) => iso) {
  const body = answer && answer.body && typeof answer.body === 'object' ? answer.body : {};
  const http = answer && typeof answer.httpStatus === 'number' ? answer.httpStatus : null;
  const out = (kind, badge, word, text, followUp = null) => ({ kind, badge, word, text, followUp });

  if (body.status === 'success' && OUTCOME_WORDS[body.outcome]) {
    const word = OUTCOME_WORDS[body.outcome];
    const targets = _targets(body.targets, formatTime);
    const text = targets.length ? `${word}: ${targets.join(', ')}` : word;
    return out('success', 'healthy', word, text, body.outcome === 'SCHEDULED' ? 'schedule' : 'fast');
  }
  if (body.status === 'refused') {
    switch (body.failure) {
      case 'observer_busy':
        return out('busy', 'pending', 'Busy', 'Busy: the Observer is collecting; nothing was queued');
      case 'observer_refused':
        return out('refused', 'degraded', 'Refused', _join('Refused', body.reason, body.detail));
      case 'observer_unavailable':
      case 'observer_wrong_instance':
        return out('unavailable', 'offline', 'Unavailable', _join('Unavailable', body.detail));
      default:
        return out('refused', 'degraded', 'Refused', _join('Refused', body.failure, body.detail));
    }
  }
  if (body.status === 'denied' || http === 403) {
    if (body.reason === 'cluster_not_granted') {
      return out('denied', 'offline', SYSTEM_POLICY_WORD, SYSTEM_POLICY_TEXT);
    }
    const reason = body.reason || body.error || body.message || (http ? `HTTP ${http}` : null);
    return out('denied', 'offline', 'Denied', _join('Denied', reason));
  }
  // Any other error, `unsupported_action` included (it cannot arise for this
  // system cluster, whose declared mode is always auto): the failure class.
  const failureClass = body.failure_class || body.error || (http ? `HTTP ${http}` : 'no answer');
  return out('error', 'offline', 'Not executed', _join('Not executed', failureClass));
}
