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

/**
 * The one pending-count wording (AP-1/5a rule; F185-26 d). The header badge
 * and the Governance count both read it, so they cannot drift. Pure.
 *
 * @param {{completeness: 'complete'|'possibly_truncated'|'unknown',
 *          writeCount: number|null, sessionOk: boolean,
 *          sessionCount: number|null}|null} summary
 *   completeness/writeCount from classifyWritePendingList (writeCount is its
 *   minimumCount); sessionOk/sessionCount from the session-requests read.
 *   null or 'unknown' -> the write list could not be read.
 * @returns {string} 'N' when both sources are complete; 'N+' when the write
 *   list is a full page or the session read failed (never a bare 0); '?' when
 *   the write list is unknown. Never '': visibility is isPendingBadgeHidden.
 */
export function formatPendingBadge(summary) {
  if (!summary || summary.completeness === 'unknown') return '?';
  const writes = summary.writeCount || 0;
  const sessions = summary.sessionOk ? (summary.sessionCount || 0) : 0;
  if (summary.completeness === 'possibly_truncated') return `${writes + sessions}+`;
  if (!summary.sessionOk) return `${writes}+`;
  return String(writes + sessions);
}

/**
 * Whether a badge for this summary is hidden: true iff both sources are
 * complete (write list complete AND session read ok) and the total is zero.
 * Pure; same input shape as formatPendingBadge.
 *
 * @param {object|null} summary see formatPendingBadge
 * @returns {boolean}
 */
export function isPendingBadgeHidden(summary) {
  return Boolean(summary)
    && summary.completeness === 'complete'
    && summary.sessionOk === true
    && (summary.writeCount || 0) + (summary.sessionCount || 0) === 0;
}
