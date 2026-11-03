// No DOM, no fetch, no framework, no storage. Pure data-in -> data-out rules
// for the GET /ops/pending list contract, unit-testable via node:test.
//
// The endpoint silently caps limit at PENDING_WRITE_LIMIT and its response
// ({status, count, pending_requests}) carries no total/has_more, so a full
// page cannot be told apart from a truncated one. Only a short page proves
// that every pending write is present.

// Server-side cap in http_endpoints_ops_pending.get_pending_list.
export const PENDING_WRITE_LIMIT = 100;

function _unknown() {
  return { rows: [], completeness: 'unknown', minimumCount: null };
}

/**
 * Classify a GET /ops/pending response.
 *
 * @param {object} dto            parsed response body
 * @param {number} requestedLimit the limit the caller sent; the server caps it
 *                                at PENDING_WRITE_LIMIT
 * @returns {{rows: Array<object>,
 *            completeness: 'complete'|'possibly_truncated'|'unknown',
 *            minimumCount: number|null}}
 *   'complete' -> rows are every pending write (absence proves gone).
 *   'possibly_truncated' -> rows are a full page; more may exist, minimumCount
 *   is a lower bound. 'unknown' -> nothing trusted, rows empty, minimumCount
 *   null (never 0: an unreadable list is not an empty one).
 */
export function classifyWritePendingList(dto, requestedLimit = PENDING_WRITE_LIMIT) {
  if (!Number.isInteger(requestedLimit) || requestedLimit < 1) return _unknown();
  if (!dto || typeof dto !== 'object') return _unknown();
  if (dto.status !== 'success') return _unknown();
  const rows = dto.pending_requests;
  if (!Array.isArray(rows)) return _unknown();
  if (dto.count !== rows.length) return _unknown();

  const effectiveLimit = Math.min(requestedLimit, PENDING_WRITE_LIMIT);
  if (rows.length > effectiveLimit) return _unknown();

  return {
    rows: rows.slice(),
    completeness: rows.length < effectiveLimit ? 'complete' : 'possibly_truncated',
    minimumCount: rows.length,
  };
}

/**
 * authoritativeKinds for PendingReconcile.reconcile: 'write' only when the
 * write list is provably complete; 'session' whenever its own fetch succeeded,
 * independent of the write source.
 *
 * @param {object|null} writeClassification result of classifyWritePendingList,
 *                                          or null when that fetch failed
 * @param {boolean} sessionFetchOk          the session-requests fetch succeeded
 * @returns {Array<'write'|'session'>}
 */
export function authoritativeKindsFor(writeClassification, sessionFetchOk) {
  const kinds = [];
  if (writeClassification && writeClassification.completeness === 'complete') {
    kinds.push('write');
  }
  if (sessionFetchOk === true) kinds.push('session');
  return kinds;
}
