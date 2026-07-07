/*
---
Header_Standard: "V1.4"
Title: "Pending-Card Reconcile (pure)"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.GovernancePanel.ReconcilePending"
FilePath: "Gepetto/EC/ui/js/panels/reconcile-pending.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Stabilizing"
Status: "Active"
Summary: "Pure, DOM-free reconcile for the governance pending-card list (BL-095 AP-3 / DD-1). Merges a retained card map against an authoritative single-flight fetch: a card leaves ONLY on (a) answered-here, (b) absence from an authoritative full fetch of its kind, or (c) a server-terminal status. Never drops on client expires_at. Write and session cards live in separate keyspaces (kind:id). Dual target: browser global window.PendingReconcile + CommonJS export for node:test."
DocID: "bl095-ap3-reconcile-pending-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/

// No DOM, no fetch, no framework, no storage. Pure data-in -> data-out so the
// reconcile rules are unit-testable via node:test (the S3 zero-test blindspot).
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;            // node:test (CommonJS)
  } else {
    root.PendingReconcile = api;     // browser global (script-tag load)
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // Server-terminal statuses: a card carrying one of these has left the pending
  // universe (trigger c). Mirrors the pending_writes CHECK terminal set; a live
  // card is 'pending' or 'approved' (approved = in-flight execution, still held).
  const TERMINAL_STATUSES = new Set([
    'rejected', 'expired', 'executed', 'failed',
  ]);

  function cardKey(kind, id) {
    // Composite key: the two id-spaces/lifecycles (write request_id vs session
    // client_id) must NEVER be conflated into one keyspace.
    return String(kind) + ':' + String(id);
  }

  function isTerminalStatus(status) {
    return TERMINAL_STATUSES.has(status);
  }

  function _toSet(maybe) {
    if (!maybe) return new Set();
    if (maybe instanceof Set) return maybe;
    if (Array.isArray(maybe)) return new Set(maybe);
    return new Set();
  }

  function _indexByKey(items) {
    // Deduplicates by kind:id (last occurrence wins) so a duplicated fetch
    // array cannot double-render a card.
    const map = new Map();
    (items || []).forEach(function (item) {
      if (!item || item.kind == null || item.id == null) return;
      map.set(cardKey(item.kind, item.id), item);
    });
    return map;
  }

  function _mergeCard(prev, fresh) {
    // Fresh authoritative fields win; any retained UI-only state on prev
    // survives. Both are plain objects (normalized panel items).
    if (!prev) return Object.assign({}, fresh);
    return Object.assign({}, prev, fresh);
  }

  /**
   * Reconcile retained cards against the latest fetch.
   *
   * @param {Map<string,object>} retained  current card map (key -> card)
   * @param {Array<object>} fetched        normalized items {kind,id,status,...}
   *                                        from THIS refresh (may be partial,
   *                                        out-of-order, or duplicated).
   * @param {object} ctx
   *   ctx.answered           Set|Array of keys answered by THIS UI action (a)
   *   ctx.authoritativeKinds Set|Array of kinds whose full fetch SUCCEEDED this
   *                          round -> absence of such a kind's card means gone
   *                          (b). A kind NOT listed is treated as un-refetched:
   *                          its retained cards are HELD (a partial/failed
   *                          snapshot must never remove).
   * @returns {Map<string,object>} the next card map
   *
   * Removal happens ONLY on: (a) answered-here, (b) authoritative-absence,
   * (c) server-terminal status in the fetch. NEVER on client expires_at.
   */
  function reconcile(retained, fetched, ctx) {
    ctx = ctx || {};
    const answered = _toSet(ctx.answered);
    const authoritativeKinds = _toSet(ctx.authoritativeKinds);
    const fetchedMap = _indexByKey(fetched);
    const retainedMap = retained instanceof Map ? retained : new Map();
    const next = new Map();

    // 1) Upsert fetched items, except those the operator just answered (a)
    //    (so a lagging fetch that still lists an answered row cannot resurrect
    //    it) or that report a server-terminal status (c).
    fetchedMap.forEach(function (item, key) {
      if (answered.has(key)) return;             // (a)
      if (isTerminalStatus(item.status)) return; // (c)
      next.set(key, _mergeCard(retainedMap.get(key), item));
    });

    // 2) Retained cards absent from this fetch are HELD unless their kind was
    //    authoritatively refetched (b) or they were answered (a). This is the
    //    load-bearing anti-flicker rule: a still-pending card is never dropped
    //    on a narrow/out-of-order snapshot.
    retainedMap.forEach(function (card, key) {
      if (next.has(key)) return;                        // already upserted
      if (answered.has(key)) return;                    // (a)
      if (authoritativeKinds.has(card.kind)) return;    // (b) authoritative-absence
      next.set(key, card);                              // hold
    });

    return next;
  }

  /**
   * Order-independent signature of a card map, derived from RETAINED state
   * (not the fetched array) so the render-skip guard cannot be defeated by a
   * narrow snapshot. Changes when a card is added/removed or its status flips.
   */
  function signature(cardMap) {
    const map = cardMap instanceof Map ? cardMap : new Map();
    const parts = [];
    map.forEach(function (card, key) {
      parts.push(key + '@' + (card && card.status != null ? card.status : ''));
    });
    parts.sort();
    return parts.join('|');
  }

  return {
    reconcile: reconcile,
    signature: signature,
    cardKey: cardKey,
    isTerminalStatus: isTerminalStatus,
    TERMINAL_STATUSES: TERMINAL_STATUSES,
  };
});
