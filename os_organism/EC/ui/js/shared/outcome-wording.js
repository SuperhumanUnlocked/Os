// No DOM, no fetch, no framework, no storage. The ONE wording table for a
// typed approve/reject outcome (BL-185 AP-7, F185-40), used by the Governance
// view AND the approval card, so the same server answer reads the same on
// both surfaces.
//
// Input: `{kind, status, body, message}`, where kind is the classifier's answer
// (views/governance/action-outcomes.js: terminal_success | in_progress |
// failure | conflict | unconfirmed), status the HTTP status of a thrown
// answer (else null), body the parsed DTO (else null) and message the thrown
// error's message (else null). HTTP success is never success by itself: only
// `terminal_success` reads as done, and even then "waiting for the pending
// list to confirm" (the re-read decides).
//
// The sentences are Governance's, byte-identical (pinned by
// panels/reconcile-pending.test.js). One addition for the card's thrown
// errors: a bare error message is used as the reason when the DTO gives none,
// unless it only repeats the HTTP status (AccessClient's default message is
// "HTTP <status>"), so no Governance sentence changes.

/** Outcome kind -> the shared badge status (css/components.css .os-badge). */
export const OUTCOME_BADGE_STATUS = Object.freeze({
  success: 'healthy',
  pending: 'pending',
  conflict: 'info',
  failure: 'offline',
  unconfirmed: 'degraded',
});

function _reason(outcome) {
  const body = outcome.body && typeof outcome.body === 'object' ? outcome.body : {};
  const fromBody = body.reason || body.message || body.error || null;
  if (fromBody) return fromBody;
  const message = outcome.message ? String(outcome.message) : '';
  if (!message) return null;
  if (typeof outcome.status === 'number' && message === `HTTP ${outcome.status}`) return null;
  return message;
}

/**
 * Why an action is not confirmed, in the operator's words: HTTP status and
 * the DTO's reason, never "success" (F185-08/09).
 *
 * @param {'approve'|'reject'} action
 * @param {{status: (number|null), body: (object|null), message: (string|null)}} outcome
 * @returns {string}
 */
export function outcomeDetail(action, outcome) {
  const body = outcome.body && typeof outcome.body === 'object' ? outcome.body : {};
  const reason = _reason(outcome);
  const tail = reason ? ` — ${reason}` : '';
  if (action === 'approve' && body.outcome === 'rejected') {
    return `refused by the server${body.reason ? ` — ${body.reason}` : ''}`;
  }
  if (body.outcome === 'not_pending' && body.resolved_by) {
    return `already resolved by ${body.resolved_by}${body.resolved_at ? ` at ${body.resolved_at}` : ''}`;
  }
  if (outcome.status === 404) return `not found (HTTP 404)${tail}`;
  if (outcome.status === 403 || body.status === 'denied') {
    return `forbidden${outcome.status ? ` (HTTP ${outcome.status})` : ''}${tail}`;
  }
  if (body.denied === false) return 'nothing was denied';
  if (body.approved === false) return 'the server did not approve it';
  if (typeof outcome.status === 'number') return `HTTP ${outcome.status}${tail}`;
  if (reason) return reason;
  if (body.outcome) return `outcome ${body.outcome}`;
  return 'the response confirms nothing';
}

/**
 * The marker for a typed outcome: its kind (success | pending | conflict |
 * failure | unconfirmed) and the sentence both surfaces show.
 *
 * @param {'approve'|'reject'} action
 * @param {{kind: string, status: (number|null), body: (object|null), message: (string|null)}} outcome
 * @returns {{kind: string, text: string}}
 */
export function outcomeMarker(action, outcome) {
  const verb = action === 'approve' ? 'Approval' : 'Rejection';
  switch (outcome.kind) {
    case 'terminal_success':
      return {
        kind: 'success',
        text: action === 'approve'
          ? 'Approved — waiting for the pending list to confirm'
          : 'Rejected — waiting for the pending list to confirm',
      };
    case 'in_progress':
      return { kind: 'pending', text: `${verb} accepted, not finished yet (${outcome.body?.outcome || 'pending'})` };
    case 'conflict':
      return { kind: 'conflict', text: `Not applied: ${outcomeDetail(action, outcome)}` };
    case 'failure':
      return { kind: 'failure', text: `${verb} failed: ${outcomeDetail(action, outcome)}` };
    default:
      return { kind: 'unconfirmed', text: `${verb} not confirmed: ${outcomeDetail(action, outcome)}` };
  }
}
