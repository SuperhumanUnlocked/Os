// BL-095 AP-3 — pure reconcile unit (the AP-3 gate).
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
