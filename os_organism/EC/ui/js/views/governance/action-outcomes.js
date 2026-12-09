// No DOM, no fetch, no framework, no storage. Pure data-in -> data-out rules
// for what an operator action actually achieved, unit-testable via node:test.
//
// HTTP success is not action success: approve/reject answer 200 for
// failed/domain and expired, 202 for created/pending. Only the body's
// outcome (write) or the explicit boolean (session) decides.

// Approve succeeds only by executing: ConfirmationHub.approve_request runs
// approve -> execute -> mark_executed and reports 'executed'; 'approved' is a
// non-terminal row status (execution still in flight).
const WRITE_SUCCESS = { approve: 'executed', reject: 'rejected' };
const WRITE_IN_PROGRESS = new Set(['approved', 'created', 'pending']);
const WRITE_FAILURE = new Set(['failed', 'expired']);
const WRITE_CONFLICT = new Set(['not_pending', 'not_approved', 'not_found']);

/**
 * Classify a POST /ops/pending/{id}/approve|reject response body
 * (PendingOperationResultDTO).
 *
 * @param {'approve'|'reject'} action
 * @param {object} dto parsed response body
 * @returns {'terminal_success'|'in_progress'|'failure'|'conflict'|'unconfirmed'}
 *   Anything not provably one of the first four is 'unconfirmed' -- never
 *   success (e.g. approve answered with outcome 'rejected' by a gate refusal,
 *   or a pre-Hub error body without an outcome).
 */
export function classifyWriteAction(action, dto) {
  if (!Object.prototype.hasOwnProperty.call(WRITE_SUCCESS, action)) return 'unconfirmed';
  if (!dto || typeof dto !== 'object' || typeof dto.outcome !== 'string') return 'unconfirmed';
  const outcome = dto.outcome;
  if (outcome === WRITE_SUCCESS[action]) return 'terminal_success';
  if (WRITE_IN_PROGRESS.has(outcome)) return 'in_progress';
  if (WRITE_FAILURE.has(outcome)) return 'failure';
  if (WRITE_CONFLICT.has(outcome)) return 'conflict';
  return 'unconfirmed';
}

/**
 * Classify a POST /ops/sessions/requests/approve|deny response body.
 * Success needs the explicit boolean: approve -> approved === true,
 * deny -> denied === true (deny answers 200 with denied:false when nothing
 * was denied).
 *
 * @param {'approve'|'deny'} action
 * @param {object} dto parsed response body
 * @returns {'terminal_success'|'unconfirmed'}
 */
export function classifySessionAction(action, dto) {
  if (!dto || typeof dto !== 'object' || dto.status !== 'ok') return 'unconfirmed';
  if (action === 'approve' && dto.approved === true) return 'terminal_success';
  if (action === 'deny' && dto.denied === true) return 'terminal_success';
  return 'unconfirmed';
}
