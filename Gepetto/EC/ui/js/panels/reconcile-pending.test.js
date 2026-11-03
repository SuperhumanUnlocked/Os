// Pure reconcile unit.
//
// Runtime: Node's built-in test runner + assert. No npm, no package.json, no
// build. Run from the repo root:
//
//   node --test Gepetto/EC/ui/js/panels/reconcile-pending.test.js
//
// This is intentionally decoupled from the Python Golden-Path suite (additive).

const test = require('node:test');
const assert = require('node:assert');
const { reconcile, signature, cardKey } = require('./reconcile-pending.js');

// --- helpers ---------------------------------------------------------------

function mapOf(cards) {
  const m = new Map();
  cards.forEach((c) => m.set(cardKey(c.kind, c.id), c));
  return m;
}
function writeItem(id, status, extra) {
  return Object.assign(
    { kind: 'write', id, client_id: 'external_1', action: 'write',
      path: `p/${id}.txt`, status: status || 'pending',
      created_at: '2026-07-07T10:00:00Z', expires_at: '2026-07-07T11:00:00Z' },
    extra || {},
  );
}
function sessionItem(clientId, status) {
  return { kind: 'session', id: clientId, client_id: clientId,
    status: status || 'pending', created_at: '2026-07-07T10:00:00Z' };
}
const ALL_KINDS = ['write', 'session'];

// --- (b) absence removal only under authoritative fetch --------------------

test('retains a still-pending card when its kind was NOT authoritatively refetched', () => {
  const retained = mapOf([writeItem('req_a'), writeItem('req_b')]);
  // A narrow/partial snapshot returns only req_a; kind 'write' NOT authoritative.
  const next = reconcile(retained, [writeItem('req_a')], { authoritativeKinds: [] });
  assert.strictEqual(next.size, 2, 'both cards held on a non-authoritative snapshot');
  assert.ok(next.has('write:req_b'), 'the absent-but-still-pending card survived');
});

test('drops an absent card ONLY on an authoritative full fetch of its kind (b)', () => {
  const retained = mapOf([writeItem('req_a'), writeItem('req_b')]);
  // Authoritative write fetch returns only req_a -> req_b is genuinely gone.
  const next = reconcile(retained, [writeItem('req_a')], { authoritativeKinds: ['write'] });
  assert.strictEqual(next.size, 1);
  assert.ok(next.has('write:req_a'));
  assert.ok(!next.has('write:req_b'), 'authoritative absence removed the card');
});

// --- (a) answered-here ------------------------------------------------------

test('drops a card answered by this UI action even if the fetch still lists it (a)', () => {
  const retained = mapOf([writeItem('req_a'), writeItem('req_b')]);
  // A lagging fetch still lists req_a, but the operator just approved it.
  const next = reconcile(retained, [writeItem('req_a'), writeItem('req_b')], {
    answered: ['write:req_a'], authoritativeKinds: ALL_KINDS,
  });
  assert.ok(!next.has('write:req_a'), 'answered card not resurrected by a lagging fetch');
  assert.ok(next.has('write:req_b'));
});

// --- (c) server-terminal ----------------------------------------------------

test('drops a card whose fetched status is server-terminal (c)', () => {
  const retained = mapOf([writeItem('req_a')]);
  const next = reconcile(retained, [writeItem('req_a', 'rejected')], {
    authoritativeKinds: ['write'],
  });
  assert.ok(!next.has('write:req_a'), 'terminal status removed the card');
});

// --- NEVER on expires_at alone ---------------------------------------------

test('NEVER drops on client expires_at alone (stale badge is display-only)', () => {
  const stale = writeItem('req_a', 'pending', { expires_at: '2000-01-01T00:00:00Z' });
  const retained = mapOf([stale]);
  // Non-authoritative snapshot missing it -> held despite being long expired.
  const held = reconcile(retained, [], { authoritativeKinds: [] });
  assert.ok(held.has('write:req_a'), 'expired-by-clock card held when not authoritatively gone');
  // Authoritative fetch that STILL lists it (pending) -> kept, expiry ignored.
  const kept = reconcile(retained, [stale], { authoritativeKinds: ['write'] });
  assert.ok(kept.has('write:req_a'), 'expiry never forces removal while server lists it pending');
});

// --- separate keyspaces -----------------------------------------------------

test('write and session share no keyspace (same numeric id, distinct cards)', () => {
  const retained = mapOf([writeItem('1'), sessionItem('1')]);
  // Authoritative write fetch drops write:1 but must NOT touch session:1.
  const next = reconcile(retained, [], { authoritativeKinds: ['write'] });
  assert.ok(!next.has('write:1'), 'write card removed (authoritative)');
  assert.ok(next.has('session:1'), 'session card held (its kind was not refetched)');
});

test('a session fetch failure holds session cards while write reconciles', () => {
  const retained = mapOf([writeItem('req_a'), sessionItem('external_2')]);
  // Only write succeeded this round; session cards must be held.
  const next = reconcile(retained, [writeItem('req_a')], { authoritativeKinds: ['write'] });
  assert.ok(next.has('write:req_a'));
  assert.ok(next.has('session:external_2'), 'session card survived a session-fetch failure');
});

// --- duplicate / out-of-order robustness -----------------------------------

test('duplicate items in the fetched array dedupe to one card', () => {
  const retained = new Map();
  const next = reconcile(retained, [writeItem('req_a'), writeItem('req_a')], {
    authoritativeKinds: ['write'],
  });
  assert.strictEqual(next.size, 1);
});

test('a new card in the fetch is inserted (merge on top of retained)', () => {
  const retained = mapOf([writeItem('req_a')]);
  const next = reconcile(retained, [writeItem('req_a'), writeItem('req_b')], {
    authoritativeKinds: ['write'],
  });
  assert.strictEqual(next.size, 2);
  assert.ok(next.has('write:req_b'));
});

// --- signature (render-skip guard, derived from retained state) ------------

test('signature is order/duplicate independent and flips on add/remove/status', () => {
  const a = mapOf([writeItem('req_a'), writeItem('req_b')]);
  const b = mapOf([writeItem('req_b'), writeItem('req_a')]); // reordered
  assert.strictEqual(signature(a), signature(b), 'order-independent');
  const added = mapOf([writeItem('req_a'), writeItem('req_b'), writeItem('req_c')]);
  assert.notStrictEqual(signature(a), signature(added), 'changes when a card is added');
  const flipped = mapOf([writeItem('req_a', 'approved'), writeItem('req_b')]);
  assert.notStrictEqual(signature(a), signature(flipped), 'changes when a status flips');
});

// --- final pending-list and action-outcome rules (ESM, loaded via import()) --
//
// The modules under test are ES modules; Node's syntax detection loads them
// without a package.json "type" flip.

const path = require('node:path');
const { pathToFileURL } = require('node:url');

function importUi(rel) {
  return import(pathToFileURL(path.join(__dirname, '..', rel)).href);
}
const pendingContract = importUi('shared/pending-contract.js');
const actionOutcomes = importUi('views/governance/action-outcomes.js');

function pendingListDto(n, extra) {
  const rows = [];
  for (let i = 0; i < n; i += 1) rows.push({ request_id: `req_${i}`, status: 'pending' });
  return Object.assign({ status: 'success', count: rows.length, pending_requests: rows }, extra || {});
}

test('pending list: 0 and 99 rows are complete, 100 possibly truncated, 101 unknown', async () => {
  const { classifyWritePendingList, PENDING_WRITE_LIMIT } = await pendingContract;
  assert.strictEqual(PENDING_WRITE_LIMIT, 100);
  for (const n of [0, 99]) {
    const r = classifyWritePendingList(pendingListDto(n));
    assert.strictEqual(r.completeness, 'complete', `${n} rows`);
    assert.strictEqual(r.rows.length, n);
    assert.strictEqual(r.minimumCount, n);
  }
  const full = classifyWritePendingList(pendingListDto(100));
  assert.strictEqual(full.completeness, 'possibly_truncated');
  assert.strictEqual(full.minimumCount, 100, 'a lower bound, not a total');
  const over = classifyWritePendingList(pendingListDto(101));
  assert.deepStrictEqual(over, { rows: [], completeness: 'unknown', minimumCount: null });
});

test('pending list: the UI request of 200 is capped server-side, so 100 rows stay possibly truncated', async () => {
  const { classifyWritePendingList } = await pendingContract;
  assert.strictEqual(classifyWritePendingList(pendingListDto(100), 200).completeness, 'possibly_truncated');
  assert.strictEqual(classifyWritePendingList(pendingListDto(99), 200).completeness, 'complete');
  assert.strictEqual(classifyWritePendingList(pendingListDto(10), 10).completeness, 'possibly_truncated');
});

test('pending list: count mismatch, failed status and malformed bodies are unknown (minimumCount null, never 0)', async () => {
  const { classifyWritePendingList } = await pendingContract;
  const unknown = { rows: [], completeness: 'unknown', minimumCount: null };
  assert.deepStrictEqual(classifyWritePendingList(pendingListDto(3, { count: 4 })), unknown);
  assert.deepStrictEqual(classifyWritePendingList(pendingListDto(0, { status: 'failed' })), unknown);
  assert.deepStrictEqual(classifyWritePendingList({ status: 'error', error: 'Forbidden' }), unknown);
  assert.deepStrictEqual(classifyWritePendingList(null), unknown);
  assert.deepStrictEqual(classifyWritePendingList({ status: 'success', count: 0 }), unknown);
  assert.deepStrictEqual(classifyWritePendingList(pendingListDto(1), 0), unknown);
});

test('a held card absent from a capped (100-row) list is NOT removed; a complete list removes it', async () => {
  const { classifyWritePendingList, authoritativeKindsFor } = await pendingContract;
  const toItems = (cls) => cls.rows.map((r) => writeItem(r.request_id, r.status));
  const retained = mapOf([writeItem('req_held')]);

  const capped = classifyWritePendingList(pendingListDto(100), 200);
  const kindsCapped = authoritativeKindsFor(capped, true);
  assert.deepStrictEqual(kindsCapped, ['session']);
  const held = reconcile(retained, toItems(capped), { authoritativeKinds: kindsCapped });
  assert.ok(held.has('write:req_held'), 'capped list must not prove absence');

  const complete = classifyWritePendingList(pendingListDto(99), 200);
  const kindsComplete = authoritativeKindsFor(complete, true);
  assert.deepStrictEqual(kindsComplete, ['write', 'session']);
  const gone = reconcile(retained, toItems(complete), { authoritativeKinds: kindsComplete });
  assert.ok(!gone.has('write:req_held'), 'complete list proves absence');
});

test('one source failed: write cards held, session reconcile unaffected', async () => {
  const { classifyWritePendingList, authoritativeKindsFor } = await pendingContract;
  const retained = mapOf([writeItem('req_a'), sessionItem('ext_gone')]);

  // Write fetch failed (null) or returned an unknown body: only session is authoritative.
  for (const writeCls of [null, classifyWritePendingList({ status: 'error' })]) {
    const kinds = authoritativeKindsFor(writeCls, true);
    assert.deepStrictEqual(kinds, ['session']);
    const next = reconcile(retained, [], { authoritativeKinds: kinds });
    assert.ok(next.has('write:req_a'), 'write card held');
    assert.ok(!next.has('session:ext_gone'), 'session absence still honoured');
  }
  // Session fetch failed: a complete write list stays authoritative on its own.
  assert.deepStrictEqual(authoritativeKindsFor(classifyWritePendingList(pendingListDto(0)), false), ['write']);
});

function opResult(operation, outcome, extra) {
  return Object.assign({ operation, outcome, request_id: 'req_1' }, extra || {});
}

test('write outcomes: HTTP-ok bodies are classified by outcome, never by status code', async () => {
  const { classifyWriteAction } = await actionOutcomes;
  const cases = [
    // [action, body, expected]  (HTTP status per operation_result_http_status)
    ['approve', opResult('approve', 'executed', { current_status: 'executed' }), 'terminal_success'], // 200
    ['reject', opResult('reject', 'rejected', { current_status: 'rejected' }), 'terminal_success'],   // 200
    ['approve', opResult('approve', 'failed', { failure_class: 'domain', current_status: 'failed' }), 'failure'], // 200
    ['approve', opResult('approve', 'failed', { failure_class: 'integrity' }), 'failure'],            // 422
    ['approve', opResult('approve', 'expired', { current_status: 'expired' }), 'failure'],            // 200
    ['reject', opResult('reject', 'expired'), 'failure'],                                             // 200
    ['approve', opResult('approve', 'approved', { current_status: 'approved' }), 'in_progress'],      // 200
    ['approve', opResult('approve', 'pending'), 'in_progress'],                                       // 202
    ['approve', opResult('approve', 'created'), 'in_progress'],                                       // 202
    ['approve', opResult('approve', 'not_pending', { current_status: 'executed' }), 'conflict'],      // 409
    ['reject', opResult('reject', 'not_approved'), 'conflict'],                                       // 409
    ['approve', opResult('approve', 'not_found'), 'conflict'],                                        // 404
    // Gate/drift refusal on approve closes the row as rejected (operation 'reject').
    ['approve', opResult('reject', 'rejected', { current_status: 'rejected' }), 'unconfirmed'],       // 200
    ['reject', opResult('approve', 'executed'), 'unconfirmed'],
    ['approve', opResult('approve', 'mystery'), 'unconfirmed'],
    ['approve', { status: 'error', error: 'NotFound', message: 'Request not found' }, 'unconfirmed'], // pre-Hub 404
    ['approve', null, 'unconfirmed'],
    ['execute', opResult('approve', 'executed'), 'unconfirmed'],
  ];
  for (const [action, body, expected] of cases) {
    assert.strictEqual(classifyWriteAction(action, body), expected,
      `${action} / ${body && body.outcome}`);
  }
});

test('session outcomes: success only on the explicit boolean', async () => {
  const { classifySessionAction } = await actionOutcomes;
  assert.strictEqual(classifySessionAction('approve', { status: 'ok', approved: true, client_id: 'c' }), 'terminal_success');
  assert.strictEqual(classifySessionAction('approve', { status: 'ok', approved: false }), 'unconfirmed');
  assert.strictEqual(classifySessionAction('approve', { status: 'ok' }), 'unconfirmed');
  assert.strictEqual(classifySessionAction('deny', { status: 'ok', denied: true }), 'terminal_success');
  assert.strictEqual(classifySessionAction('deny', { status: 'ok', denied: false }), 'unconfirmed');
  assert.strictEqual(classifySessionAction('deny', { status: 'ok', approved: true }), 'unconfirmed');
  assert.strictEqual(classifySessionAction('approve', { status: 'denied', reason: 'x' }), 'unconfirmed');
  assert.strictEqual(classifySessionAction('approve', null), 'unconfirmed');
});
