// @gepetto-proof ec_ui.pending.oracle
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

// --- final Governance view owner (ESM views/governance/governance-view.js) ---
// Real modules: governance-view + pending-contract + action-outcomes (imported
// by the view) + navigation; PendingReconcile is the classic script, injected.

const governanceView = importUi('views/governance/governance-view.js');
const navigationCtl = importUi('app/navigation.js');

function govNode(doc, tag) {
  const listeners = new Map();
  return {
    tagName: String(tag).toUpperCase(), ownerDocument: doc, id: '', className: '', textContent: '',
    innerHTML: '', title: '', hidden: false, dataset: {}, style: {}, children: [], parentNode: null,
    attributes: {},
    setAttribute(name, value) { this.attributes[name] = String(value); if (name.startsWith('data-')) this.dataset[name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = String(value); },
    getAttribute(name) { return this.attributes[name] ?? null; },
    focus() { doc.activeElement = this; },
    contains(node) { return this === node || this.children.some((child) => child.contains?.(node)); },
    get firstChild() { return this.children[0] || null; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at === -1) throw new Error('removeChild: not a child');
      this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    insertBefore(child, next) {
      if (child === next) return child;
      if (child.parentNode) child.parentNode.removeChild(child);
      const index = next ? this.children.indexOf(next) : this.children.length;
      if (index < 0) throw new Error('insertBefore: not a child');
      this.children.splice(index, 0, child); child.parentNode = this; return child;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (listeners.has(type)) listeners.get(type).delete(fn); },
    listenerCount() { let n = 0; listeners.forEach((s) => { n += s.size; }); return n; },
    dispatch(type, event) { return Array.from(listeners.get(type) || []).map((fn) => fn(event)); },
  };
}

function govFind(node, pred, out = []) {
  if (pred(node)) out.push(node);
  node.children.forEach((c) => govFind(c, pred, out));
  return out;
}

function govTimers() {
  let next = 1;
  const intervals = new Map();
  const timeouts = new Map();
  return {
    intervals, timeouts,
    platform: {
      setInterval(fn, ms) { const id = next++; intervals.set(id, { fn, ms }); return id; },
      clearInterval(id) { intervals.delete(id); },
      setTimeout(fn, ms) { const id = next++; timeouts.set(id, { fn, ms }); return id; },
      clearTimeout(id) { timeouts.delete(id); },
      now: () => Date.parse('2026-11-03T10:05:00Z'),
      confirm: () => false,
      accessStatus: () => 'online',
    },
    periods() { return Array.from(intervals.values()).map((t) => t.ms).sort((a, b) => a - b); },
    tick(ms) { Array.from(intervals.values()).filter((t) => t.ms === ms).forEach((t) => t.fn()); },
  };
}

function govRow(id, extra) {
  return Object.assign({ request_id: id, client_id: 'external_1', path: `p/${id}.txt`, action: 'write',
    status: 'pending', created_at: '2026-11-03T10:00:00Z' }, extra || {});
}

function govClient() {
  const c = {
    limits: [], writeRows: [], listBody: null, listError: null, listGate: null,
    sessionRows: [], sessionError: null, actions: [], answer: null,
    listPending(limit) {
      c.limits.push(limit);
      if (c.listError) return Promise.reject(c.listError);
      const body = c.listBody || { status: 'success', count: c.writeRows.length, pending_requests: c.writeRows.slice() };
      return c.listGate ? c.listGate.then(() => body) : Promise.resolve(body);
    },
    getSessionRequests() {
      return c.sessionError ? Promise.reject(c.sessionError) : Promise.resolve({ requests: c.sessionRows.slice() });
    },
    _reply(entry) { c.actions.push(entry); return typeof c.answer === 'function' ? c.answer() : Promise.resolve(c.answer); },
    approvePending(id) { return c._reply(['approve', id]); },
    rejectPending(id) { return c._reply(['reject', id]); },
    approveSessionRequest(body) { return c._reply(['session-approve', body.target_client_id]); },
    denySessionRequest(body) { return c._reply(['session-deny', body.target_client_id]); },
    getSessionsList() { return Promise.resolve({ sessions: [] }); },
    getClientSettings() { return Promise.resolve({ clients: [], grant_vocabulary: { clusters: {}, modes: [] } }); },
  };
  return c;
}

const govSettle = async () => { for (let i = 0; i < 6; i += 1) await new Promise((r) => setImmediate(r)); };

async function govFixture() {
  const { createGovernanceView } = await governanceView;
  const doc = { visibilityState: 'visible', createElement: (tag) => govNode(doc, tag) };
  doc.body = govNode(doc, 'body');
  const root = govNode(doc, 'main');
  const timers = govTimers();
  const client = govClient();
  const view = createGovernanceView({
    accessClient: client, routerClient: {}, runtimeStore: {}, pendingReconcile: require('./reconcile-pending.js'),
    navigate: () => {}, config: {}, platform: timers.platform,
  });
  const byId = (id) => govFind(root, (n) => n.id === id)[0] || govFind(doc.body, (n) => n.id === id)[0] || null;
  const cards = () => govFind(root, (n) => / request-card /.test(` ${n.className} `));
  const card = (key) => cards().find((n) => n.dataset.key === key) || null;
  const click = (key, cls) => byId('governance-pending-list').dispatch('click', {
    target: { classList: { contains: (c) => c === cls }, closest: () => card(key), dataset: {} },
  });
  const toasts = () => doc.body.children.filter((n) => n.id === 'toast').map((n) => n.textContent);
  return { view, root, doc, timers, client, byId, cards, card, click, toasts };
}

async function govActive(f) {
  f.view.mount(f.root);
  f.view.activate({ isCurrent: () => true });
  await govSettle();
}

test('governance view: reads request 100; a full 100-row page shows "100+" and keeps a held card', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_held'), govRow('req_x')];
  await govActive(f);
  assert.deepStrictEqual(f.client.limits, [100], 'PENDING_WRITE_LIMIT, not 200');
  assert.strictEqual(f.byId('governance-pending-count').textContent, '2');
  assert.strictEqual(f.byId('governance-pending-state').hidden, true);
  assert.deepStrictEqual(f.view.getPendingSummary(), { completeness: 'complete', text: '2' });

  f.client.writeRows = Array.from({ length: 100 }, (_, i) => govRow(`req_${i}`));
  f.timers.tick(2000);
  await govSettle();
  assert.strictEqual(f.byId('governance-pending-count').textContent, '100+');
  assert.strictEqual(f.byId('governance-pending-state').hidden, false);
  assert.match(f.byId('governance-pending-state').textContent, /first 100 .* more may exist/);
  assert.ok(f.card('write:req_held'), 'a capped page does not prove absence');
  assert.ok(f.card('write:req_x'), 'held too');
  assert.strictEqual(f.cards().length, 102);
  assert.deepStrictEqual(f.view.getPendingSummary(), { completeness: 'possibly_truncated', text: '100+' });
});

test('governance view: an unreadable list is an explicit unknown state, removes nothing, never "No pending requests"', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_a')];
  await govActive(f);
  assert.ok(f.card('write:req_a'));

  f.client.listBody = { status: 'success', count: 5, pending_requests: [] };   // count mismatch
  f.timers.tick(2000);
  await govSettle();
  assert.strictEqual(f.byId('governance-pending-count').textContent, '?');
  assert.match(f.byId('governance-pending-state').textContent, /could not be read/);
  assert.ok(f.card('write:req_a'), 'unknown list removes nothing');

  f.client.listBody = null;
  f.client.listError = new Error('down');
  f.client.sessionError = new Error('down');
  f.timers.tick(2000);
  await govSettle();
  assert.ok(f.card('write:req_a'), 'both sources down: held');
  assert.strictEqual(f.byId('governance-pending-count').textContent, '?');

  const empty = await govFixture();
  empty.client.listError = new Error('down');
  await govActive(empty);
  const texts = govFind(empty.root, (n) => /os-empty/.test(n.className)).map((n) => n.textContent);
  assert.ok(!texts.includes('No pending requests'), 'an unreadable list is not an empty one');
  assert.match(texts.join(), /could not be fully read/);
  assert.strictEqual(empty.byId('governance-pending-count').textContent, '?');
});

test('governance view: approve -> executed marks the card; only the authoritative re-read removes it', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1'), govRow('req_2')];
  await govActive(f);
  f.client.answer = { operation: 'approve', outcome: 'executed', current_status: 'executed' };
  // Hold the re-read: the action's own answer must not remove the card.
  let reread;
  f.client.listGate = new Promise((r) => { reread = r; });
  await f.click('write:req_1', 'approve-btn')[0];
  await govSettle();
  assert.deepStrictEqual(f.client.actions, [['approve', 'req_1']]);
  assert.ok(f.card('write:req_1'), 'HTTP success alone never removes');
  assert.match(f.card('write:req_1').innerHTML, /Approved — waiting/);
  // The re-read still lists the row (lagging list): kept, still marked.
  f.client.listGate = null;
  reread();
  await govSettle();
  assert.ok(f.card('write:req_1'));
  assert.match(f.card('write:req_1').innerHTML, /outcome-success.*Approved — waiting for the pending list to confirm/s);
  assert.deepStrictEqual(f.toasts(), ['Request approved ✓']);
  f.client.writeRows = [govRow('req_2')];
  f.timers.tick(2000);
  await govSettle();
  assert.strictEqual(f.card('write:req_1'), null, 'complete list without the row removes it');
  assert.ok(f.card('write:req_2'));
});

test('governance view: approve answered 202 created/pending is marked in progress and kept', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1')];
  await govActive(f);
  f.client.answer = { operation: 'approve', outcome: 'created' };
  await f.click('write:req_1', 'approve-btn')[0];
  await govSettle();
  assert.ok(f.card('write:req_1'));
  assert.match(f.card('write:req_1').innerHTML, /outcome-pending.*Approval accepted, not finished yet \(created\)/s);
  assert.deepStrictEqual(f.toasts(), [], 'no success claim');
});

test('governance view: approve answered outcome "rejected" (gate refusal, HTTP 200) is unconfirmed with its reason', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1')];
  await govActive(f);
  f.client.answer = { operation: 'reject', outcome: 'rejected', reason: 'capability gate denied write', current_status: 'rejected' };
  await f.click('write:req_1', 'approve-btn')[0];
  await govSettle();
  const html = f.card('write:req_1').innerHTML;
  assert.match(html, /outcome-unconfirmed.*Approval not confirmed: refused by the server — capability gate denied write/s);
  assert.doesNotMatch(html, /Approved/);
  assert.deepStrictEqual(f.toasts(), ['Approval not confirmed: refused by the server — capability gate denied write']);
});

test('governance view: a 404 error body is unconfirmed, worded from HTTP status, card kept', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1')];
  await govActive(f);
  f.client.answer = () => Promise.reject(Object.assign(new Error('Request not found'), {
    name: 'PendingOperationError', status: 404, body: { status: 'error', error: 'NotFound', message: 'Request not found' },
  }));
  await f.click('write:req_1', 'reject-btn')[0];
  await govSettle();
  assert.ok(f.card('write:req_1'));
  assert.match(f.card('write:req_1').innerHTML, /Rejection not confirmed: not found \(HTTP 404\) — Request not found/);

  f.client.answer = () => Promise.reject(Object.assign(new Error('Already resolved'), {
    status: 409, body: { operation: 'approve', outcome: 'not_pending', resolved_by: 'external_2' },
  }));
  await f.click('write:req_1', 'approve-btn')[0];
  await govSettle();
  assert.match(f.card('write:req_1').innerHTML, /outcome-conflict.*Not applied: already resolved by external_2/s);
});

test('governance view: session deny answered denied:false is never success', async () => {
  const f = await govFixture();
  f.client.sessionRows = [{ client_id: 'external_1', requested_at: '2026-11-03T10:01:00Z', status: 'pending', scopes: ['fs'] }];
  await govActive(f);
  assert.ok(f.card('session:external_1'));
  f.client.answer = { status: 'ok', denied: false };
  await f.click('session:external_1', 'reject-btn')[0];
  await govSettle();
  assert.deepStrictEqual(f.client.actions, [['session-deny', 'external_1']]);
  assert.ok(f.card('session:external_1'));
  assert.match(f.card('session:external_1').innerHTML, /Rejection not confirmed: nothing was denied/);
  assert.ok(!f.toasts().includes('Request rejected'));
});

test('governance view: quick A -> B -> A leaves exactly one timer set; late work paints nothing', async () => {
  const f = await govFixture();
  const { createNavigationController } = await navigationCtl;
  const nav = createNavigationController({ views: [
    { id: 'gov', view: f.view, root: f.root }, { id: 'other', view: { activate() {} } },
  ] });
  let open;
  f.client.listGate = new Promise((r) => { open = r; });
  f.client.writeRows = [govRow('req_late')];
  const first = nav.navigate('gov');          // activation 1 parks on the read
  await nav.navigate('other');
  assert.deepStrictEqual(f.timers.periods(), [], 'deactivate stopped activation 1 timers');
  const second = nav.navigate('gov');
  assert.deepStrictEqual(f.timers.periods(), [2000, 30000], 'one pending + one sessions timer');
  open();
  await Promise.all([first, second]);
  await govSettle();
  assert.deepStrictEqual(f.timers.periods(), [2000, 30000]);
  assert.ok(f.card('write:req_late'), 'the current activation painted');

  const late = await govFixture();
  late.view.mount(late.root);
  await late.view.activate({ isCurrent: () => false });
  assert.deepStrictEqual(late.timers.periods(), []);
  assert.deepStrictEqual(late.client.limits, [], 'late activation reads nothing');
});

test('governance view: dispose stops every timer and releases DOM, overlays and listeners', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1')];
  await govActive(f);
  f.client.answer = { operation: 'approve', outcome: 'executed' };
  await f.click('write:req_1', 'approve-btn')[0];
  await govSettle();
  assert.ok(f.timers.timeouts.size >= 1, 'toast timeout armed');
  const list = f.byId('governance-pending-list');
  f.view.dispose();
  f.view.dispose();
  assert.deepStrictEqual(f.timers.periods(), []);
  assert.strictEqual(f.timers.timeouts.size, 0);
  assert.strictEqual(f.root.children.length, 0);
  assert.strictEqual(f.doc.body.children.length, 0, 'toast removed');
  assert.strictEqual(list.listenerCount(), 0);
  await f.view.activate({ isCurrent: () => true });
  assert.deepStrictEqual(f.timers.periods(), [], 'a disposed view never restarts');
});

// --- BL-185 AP-4c-1: import smoke, one per converted module ------------------
// Each module is imported as native ESM and used while every browser global it
// once read is POISONED: a module that still read window.GEPETTO_CONFIG,
// localStorage or document would pick the poison up, and the assertion names it.
const smokePath = require('node:path');
const { pathToFileURL: smokeUrl } = require('node:url');
const smokeImport = rel => import(smokeUrl(smokePath.join(__dirname, rel)).href);
const SMOKE_POISON_CONFIG = Object.freeze({
  clientId: 'POISON',
  services: {
    router: { baseUrl: '/POISON', primary: { baseUrl: '/POISON' } },
    access: { baseUrl: '/POISON' },
    m2: { baseUrl: '/POISON' },
  },
});
async function withPoisonedGlobals(fn) {
  const poison = {
    window: { GEPETTO_CONFIG: SMOKE_POISON_CONFIG },
    document: { visibilityState: 'hidden' },
    localStorage: {
      getItem: () => 'POISON',
      setItem() { throw new Error('the global localStorage was written'); },
      removeItem() { throw new Error('the global localStorage was written'); },
    },
  };
  const saved = Object.keys(poison).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  for (const [name, value] of Object.entries(poison)) {
    Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });
  }
  try {
    return await fn();
  } finally {
    for (const [name, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  }
}
function assertNoGlobal(name) {
  assert.ok(!(name in globalThis), `${name} became a global`);
  assert.ok(!(globalThis.window && name in globalThis.window), `${name} was put on window`);
}
async function withFetch(stub, fn) {
  const saved = globalThis.fetch;
  globalThis.fetch = stub;
  try { return await fn(); } finally { globalThis.fetch = saved; }
}

test('AP-4c-1 smoke: reconcile-pending exports the former api object as named exports', async () => {
  const mod = await smokeImport('./reconcile-pending.js');
  assert.deepStrictEqual(Object.keys(mod),
    ['TERMINAL_STATUSES', 'cardKey', 'isTerminalStatus', 'reconcile', 'signature']);
  assertNoGlobal('PendingReconcile');
  await withPoisonedGlobals(() => {
    assert.strictEqual(mod.cardKey('write', 1), 'write:1');
    assert.strictEqual(mod.isTerminalStatus('executed'), true);
    const next = mod.reconcile(new Map(), [{ kind: 'write', id: 1, status: 'pending' }], {});
    assert.strictEqual(mod.signature(next), 'write:1@pending');
  });
});

// ---------------------------------------------------------------------------
// BL-185 AP-9a (F185-29 ruling A): the Governance oracles that used to drive the
// retired classic panel, re-homed onto the final view through govFixture.
// Same names, same properties; only fixture access changed.
// ---------------------------------------------------------------------------

// The modal and toast nodes this fixture's DOM-free sink hands out cannot
// resolve the buttons showPreviewModal wires; give every created node a
// querySelector that answers with a listener stub, so the MARKUP is readable.
function govModalReady(f) {
  const create = f.doc.createElement;
  f.doc.createElement = (tag) => {
    const node = create(tag);
    node.querySelector = () => ({ addEventListener() {} });
    return node;
  };
}

const govModal = (f) => f.doc.body.children.find((n) => n.id === 'preview-modal') || null;

function govPreviewClick(f, cardKeyName, key) {
  return f.byId('governance-pending-list').dispatch('click', {
    target: { classList: { contains: (c) => c === 'preview-btn' }, closest: () => f.card(cardKeyName), dataset: { key } },
  });
}

function govMoveRow(overrides) {
  return govRow('req_move01', Object.assign({
    path: 'notes/draft.md', action: 'move',
    destination_path: 'notes/final.md', destination_was_present: true,
  }, overrides || {}));
}

function govWriteRow(overrides) {
  return govRow('req_w1', Object.assign({
    path: 'notes/draft.md', action: 'edit',
    preview: '--- a/notes.md +++ b/notes.md', preview_truncated: false,
  }, overrides || {}));
}

async function govCardHtml(row) {
  const f = await govFixture();
  f.client.writeRows = [row];
  await govActive(f);
  const node = f.card(`write:${row.request_id}`);
  assert.ok(node, 'the card is rendered');
  return node.innerHTML;
}

test('BL084 a pending move card shows source, destination and replace intent', async () => {
  const html = await govCardHtml(govMoveRow());
  assert.match(html, /notes\/draft\.md/, 'source endpoint');
  assert.match(html, /notes\/final\.md/, 'destination endpoint');
  assert.match(html, /request-move/, 'the endpoint pair is its own block');
  assert.match(html, /replaces existing file/, 'the irreversible part is stated');
  assert.match(html, /MOVE<\/span>/, 'the action label reads MOVE');
});

test('BL084 a move onto a free path says so instead of warning about replacement', async () => {
  const html = await govCardHtml(govMoveRow({ destination_was_present: false }));
  assert.match(html, /new path/);
  assert.strictEqual(/replaces existing file/.test(html), false);
});

test('BL084 a move card offers no content Preview button', async () => {
  // A Move's preview IS the endpoint pair: there is no staged payload to show,
  // and the file's content is not what is being approved.
  assert.strictEqual(/preview-btn/.test(await govCardHtml(govMoveRow({ preview: '# staged' }))), false);
});

test('BL084 a write card renders exactly as before the move fields existed', async () => {
  const row = govRow('req_write1', { path: 'notes/draft.md', action: 'write', preview: '# Draft' });
  const before = await govCardHtml(row);
  // The same row with the Move keys present-but-empty, which is what the
  // endpoint now sends for every non-Move row.
  const after = await govCardHtml({ ...row, destination_path: null, destination_was_present: null, preview_truncated: false });
  assert.strictEqual(after, before);
  assert.strictEqual(/request-move/.test(before), false);
  assert.match(before, /preview-btn/, 'a write keeps its Preview button');
});

test('BL084 both move endpoints go through escapeHtml like every other field', async () => {
  // The final view's escaper is module-private, so the property is asserted on
  // its OUTPUT: operator-supplied text in either endpoint arrives escaped.
  const html = await govCardHtml(govMoveRow({ path: 'notes/<draft>.md', destination_path: 'notes/a&b<final>.md' }));
  assert.match(html, /move-source">notes\/&lt;draft&gt;\.md</, 'source escaped');
  assert.match(html, /move-destination">notes\/a&amp;b&lt;final&gt;\.md</, 'destination escaped');
  assert.strictEqual(html.includes('<draft>') || html.includes('<final>'), false);
});

test('BL084 preview renders the stored projection and never re-reads the file', async () => {
  const f = await govFixture();
  govModalReady(f);
  let reads = 0;
  f.client.readPreview = async () => { reads += 1; return { content: 'LIVE FILE' }; };
  f.client.writeRows = [govWriteRow()];
  await govActive(f);
  const lists = f.client.limits.length;
  govPreviewClick(f, 'write:req_w1', 'write:req_w1');
  await govSettle();
  assert.strictEqual(reads, 0, 'the filesystem is not consulted');
  assert.strictEqual(f.client.limits.length, lists, 'nor the pending list');
  const modal = govModal(f);
  assert.ok(modal, 'the preview opened');
  assert.match(modal.innerHTML, /<pre class="preview-content os-disclosure-body">--- a\/notes\.md \+\+\+ b\/notes\.md<\/pre>/);
  assert.strictEqual(/LIVE FILE/.test(modal.innerHTML), false);
  assert.strictEqual(/preview-truncated/.test(modal.innerHTML), false);
});

test('BL084 a cut preview is reported as cut', async () => {
  const f = await govFixture();
  govModalReady(f);
  f.client.writeRows = [govWriteRow({ preview_truncated: true })];
  await govActive(f);
  govPreviewClick(f, 'write:req_w1', 'write:req_w1');
  assert.match(govModal(f).innerHTML, /preview-truncated/);
});

test('BL084 the truncation notice reaches the modal markup', async () => {
  const f = await govFixture();
  govModalReady(f);
  f.client.writeRows = [govWriteRow({ preview: 'diff...', preview_truncated: true })];
  await govActive(f);
  govPreviewClick(f, 'write:req_w1', 'write:req_w1');
  const cut = govModal(f).innerHTML;
  assert.match(cut, /preview-truncated/);
  assert.match(cut, /not the whole change/);
});

test('BL084 an untruncated preview carries no notice', async () => {
  const f = await govFixture();
  govModalReady(f);
  f.client.writeRows = [govWriteRow({ preview: 'diff...', preview_truncated: false })];
  await govActive(f);
  govPreviewClick(f, 'write:req_w1', 'write:req_w1');
  const whole = govModal(f).innerHTML;
  assert.strictEqual(/preview-truncated/.test(whole), false);
  assert.match(whole, /diff\.\.\./, 'the staged projection is what is shown');
});

test('BL084 the preview button carries the card key, not a path to re-read', async () => {
  const html = await govCardHtml(govWriteRow());
  assert.match(html, /data-key="write:req_w1"/);
  assert.strictEqual(/preview-btn[^>]*data-path=/.test(html), false);
});

test('BL084 a row with no staged projection offers no Preview', async () => {
  // A delete stages no payload, so there is nothing to show. Offering the
  // button would take the operator to an empty modal.
  const html = await govCardHtml(govWriteRow({ action: 'delete', preview: null }));
  assert.strictEqual(/preview-btn/.test(html), false);
});

test('BL084 handlePreview on an unknown card does nothing', async () => {
  const f = await govFixture();
  govModalReady(f);
  f.client.writeRows = [govWriteRow()];
  await govActive(f);
  const overlays = f.doc.body.children.length;
  govPreviewClick(f, 'write:req_w1', 'write:gone');
  assert.strictEqual(govModal(f), null);
  assert.strictEqual(f.doc.body.children.length, overlays);
});

// --- BL165: grant settings on the final view ---------------------------------

const GRANT_HELP_4H = 'Auto = direct execution | Session = an operator-approved session (valid 4 hours) | Confirmation = each request is approved. Changes apply to new operations only.';

function grantSettings(overrides = {}) {
  return {
    status: 'success',
    clients: [
      { client_id: 'external_1', display_name: 'Claude (MCP)', is_bound: true, visible_in_ui: true,
        grants: { file_access: { read: 'auto', write: 'confirmation' }, net: { fetch: 'session' } },
        workspace_root: 'D:\\Lab' },
      { client_id: 'internal_0', display_name: 'Gepetto UI', is_bound: true, visible_in_ui: false,
        grants: {}, workspace_root: 'D:\\Lab' },
      { client_id: 'external_3', display_name: null, is_bound: false, visible_in_ui: true,
        grants: {}, workspace_root: null },
    ],
    grant_vocabulary: { clusters: { file_access: ['read', 'write'], net: ['fetch'] },
                        modes: ['auto', 'session', 'confirmation'] },
    session_ttl: '4 hours',
    ...overrides,
  };
}

async function renderedGrantSettings(settings) {
  const f = await govFixture();
  f.client.getClientSettings = async () => settings;
  await govActive(f);
  return { f, html: f.byId('governance-clients-container').innerHTML };
}

function count(html, pattern) {
  return (html.match(pattern) || []).length;
}

test('BL165 grant settings render one Runtime-style card per visible client and one group per declared cluster', async () => {
  const { html } = await renderedGrantSettings(grantSettings());
  // Only the bound AND visible client gets a card.
  assert.strictEqual(count(html, /class="gov-client os-card"/g), 1);
  assert.match(html, /data-slot="external_1"/);
  assert.doesNotMatch(html, /internal_0|external_3/);
  // One group per declared cluster, in name order; one selector per kind.
  assert.strictEqual(count(html, /class="gov-cluster os-disclosure"/g), 2);
  assert.ok(html.indexOf('>file_access <') < html.indexOf('>net <'));
  assert.strictEqual(count(html, /class="gov-grant-row"/g), 3);
  assert.strictEqual(count(html, /<select [^>]*class="grant-mode os-select"/g), 3);
  // Each selector shows the mode in force; "not granted" is an option too.
  assert.match(html, /data-cluster="file_access"\s+data-kind="write"\s+data-current="confirmation"/);
  assert.match(html, /data-cluster="net"\s+data-kind="fetch"\s+data-current="session"/);
  assert.strictEqual(count(html, /<option value="" /g), 3);
  // Workbench components only: no governance table, no footer hint.
  assert.doesNotMatch(html, /governance-table|settings-hint|grant-group|el-badge/);
  assert.match(html, /class="gov-client-actions"[\s\S]*class="btn-change-root os-btn os-btn-secondary"/);
});

test('BL165 every cluster group carries its own ⓘ and its own hidden explanation', async () => {
  const { html } = await renderedGrantSettings(grantSettings());
  assert.strictEqual(count(html, /class="gov-help-toggle grant-help-toggle"/g), 2);
  for (const cluster of ['file_access', 'net']) {
    const id = `grant-help-external_1-${cluster}`;
    assert.match(html, new RegExp(`aria-controls="${id}"`));
    assert.match(html, new RegExp(`id="${id}" hidden>`));
  }
  // The explanation lives only behind the ⓘ — one copy per group, none loose.
  assert.strictEqual(count(html, /Auto = direct execution/g), 2);
});

test('BL165 the explanation states the backend session_ttl verbatim', async () => {
  const { grantModeHelp } = await governanceView;
  assert.strictEqual(grantModeHelp('4 hours'), GRANT_HELP_4H);
  const { html } = await renderedGrantSettings(grantSettings({ session_ttl: '1 hour 30 minutes' }));
  assert.match(html, /Session = an operator-approved session \(valid 1 hour 30 minutes\) \|/);
  assert.doesNotMatch(html, /valid 4 hours/);
});

test('BL165 without a session_ttl the explanation states no validity rather than a guessed one', async () => {
  const { html } = await renderedGrantSettings(grantSettings({ session_ttl: undefined }));
  assert.match(html, /Session = an operator-approved session \| Confirmation/);
  assert.doesNotMatch(html, /\(valid/);
});

// The final view finds the explanation inside the toggle's own group (no
// document-wide id lookup), so the double's group answers `.grant-help`.
function helpToggle(id) {
  const attributes = new Map([['aria-controls', id], ['aria-expanded', 'false']]);
  const help = { hidden: true };
  const group = { open: false, querySelector: (selector) => (selector === '.grant-help' ? help : null) };
  return {
    group, help,
    getAttribute(name) { return attributes.get(name); },
    setAttribute(name, value) { attributes.set(name, value); },
    closest(selector) { return selector === 'details' ? group : (selector === '.grant-help-toggle' ? this : null); },
  };
}

test('BL165 the ⓘ toggles its group explanation without folding the group', async () => {
  const { f } = await renderedGrantSettings(grantSettings());
  const clients = f.byId('governance-clients-container');
  const toggle = helpToggle('grant-help-external_1-file_access');
  const help = toggle.help;
  let prevented = 0;
  const click = { target: toggle, preventDefault() { prevented++; } };

  clients.dispatch('click', click);
  assert.strictEqual(help.hidden, false);
  assert.strictEqual(toggle.getAttribute('aria-expanded'), 'true');
  assert.strictEqual(toggle.group.open, true, 'opening the explanation unfolds a folded group');
  assert.strictEqual(prevented, 1, 'the summary click must not also fold the group');

  clients.dispatch('click', click);
  assert.strictEqual(help.hidden, true);
  assert.strictEqual(toggle.getAttribute('aria-expanded'), 'false');
  assert.strictEqual(toggle.group.open, true, 'closing the explanation leaves the group as it is');

  // Keyboard: Enter and Space toggle, other keys pass through.
  const key = (k) => ({ key: k, target: toggle, preventDefault() { prevented++; } });
  clients.dispatch('keydown', key('Enter'));
  assert.strictEqual(help.hidden, false);
  clients.dispatch('keydown', key(' '));
  assert.strictEqual(help.hidden, true);
  clients.dispatch('keydown', key('Tab'));
  assert.strictEqual(help.hidden, true);
  assert.strictEqual(prevented, 4);
});

function grantSelect({ current, value }) {
  const classes = new Set();
  const group = {
    classList: {
      toggle(name, on) { if (on) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    querySelector: () => null,  // no other selector of the group saving
  };
  const body = { children: [] };
  const profile = {
    insertAdjacentElement(where, el) {
      el.remove = () => { body.children = body.children.filter((c) => c !== el); };
      body.children.push(el);
    },
  };
  body.querySelector = (selector) => (selector === '.gov-client-meta' ? profile
    : body.children.find((el) => el.className.includes('grant-feedback')) || null);
  const select = {
    tagName: 'SELECT', value, disabled: false,
    classList: { contains: (name) => name === 'grant-mode' },
    dataset: { clientId: 'external_1', cluster: 'file_access', kind: 'write', current },
    closest(selector) { return selector === '.gov-cluster' ? group : selector === '.gov-client-body' ? body : null; },
  };
  return { select, group, body };
}

function govDeferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

// Selection/action isolation is consequential: a late write must never paint
// another client's settings, and modal presentation must not become a reader.
function governanceSettings() {
  return { clients: [
    { client_id: 'internal_0', display_name: 'Hidden', is_bound: true, visible_in_ui: false },
    { client_id: 'unbound', display_name: 'Unbound', is_bound: false, visible_in_ui: true },
    ...['a', 'b'].map((client_id) => ({ client_id, display_name: 'Same name', is_bound: true, visible_in_ui: true,
      workspace_root: 'D:/'+client_id, grants: { file_access: { write: 'confirmation' } } })),
  ], grant_vocabulary: { clusters: { file_access: ['write'] }, modes: ['auto', 'session', 'confirmation'] } };
}
function selectGovernanceClient(f, id) {
  const button = { dataset: { selectClient: id } };
  f.byId('governance-clients-container').dispatch('click', { target: { closest: (s) => s === '[data-select-client]' ? button : null } });
}
function refreshGovernanceClients(f) {
  return Promise.all(govFind(f.root, (n) => n.textContent === 'Refresh clients')[0].dispatch('click', {}));
}

test('D8 Master-Detail uses eligible stable IDs despite duplicate names, reorder, removal and unavailable reads', async () => {
  const f = await govFixture(), settings = governanceSettings();
  f.client.getClientSettings = async () => settings;
  await govActive(f);
  const markup = () => f.byId('governance-clients-container').innerHTML;
  assert.match(markup(), /data-selected-client="a"/);
  assert.equal(count(markup(), /class="gov-client os-card"/g), 1);
  assert.equal(count(markup(), /Same name/g), 3, 'two selectable IDs and one selected detail');
  assert.doesNotMatch(markup(), /internal_0|unbound/);
  selectGovernanceClient(f, 'b');
  settings.clients.reverse(); await refreshGovernanceClients(f);
  assert.match(markup(), /data-selected-client="b"/);
  settings.clients = settings.clients.filter((c) => c.client_id !== 'b');
  await refreshGovernanceClients(f); assert.match(markup(), /data-selected-client="a"/);
  f.client.getClientSettings = async () => { throw new Error('unavailable'); };
  await refreshGovernanceClients(f); assert.match(markup(), /selection unavailable/);
  selectGovernanceClient(f, 'b'); assert.match(markup(), /selection unavailable/);
  f.client.getClientSettings = async () => ({ ...settings, clients: [] });
  await refreshGovernanceClients(f); assert.match(markup(), /No bound clients/);
  settings.clients = [{ ...governanceSettings().clients[2], client_id: 'internal_0' }];
  f.client.getClientSettings = async () => settings;
  await refreshGovernanceClients(f); assert.match(markup(), /data-selected-client="internal_0"/, 'metadata eligibility, no ID blacklist');
});

test('D8 activity groups retain global counts and keyed cards; repeated opening/closing creates no read or timer', async () => {
  const f = await govFixture(); let sessionReads = 0, settingsReads = 0;
  f.client.getClientSettings = async () => { settingsReads++; return governanceSettings(); };
  f.client.getSessionsList = async () => { sessionReads++; return { sessions: [
    { client_id: 'internal_0', session_id: 's0' }, { client_id: 'a', session_id: 's1' }, { client_id: 'b', session_id: 's2' }] }; };
  f.client.writeRows = [govRow('r0', { client_id: 'internal_0' }), govRow('r1', { client_id: 'a' }), govRow('r2', { client_id: 'b' })];
  await govActive(f);
  const card = f.card('write:r0'), reads = [f.client.limits.length, sessionReads, settingsReads];
  const groups = () => f.byId('governance-pending-list').children.filter((n) => n.className === 'gov-activity-group');
  assert.deepEqual(groups().map((g) => g.dataset.clientId), ['internal_0','a','b']);
  selectGovernanceClient(f, 'b'); assert.equal(f.byId('governance-pending-count').textContent, '3');
  assert.equal(f.byId('governance-sessions-count').textContent, '3');
  assert.match(f.byId('governance-sessions-container').innerHTML, /data-client-id="internal_0"/);
  for (const kind of ['pending','sessions','pending']) {
    const open = f.byId('governance-open-'+kind); open.focus(); open.dispatch('click', {});
    const modal = f.doc.body.children.find((n) => n.id === 'governance-'+kind+'-dialog');
    assert.equal(modal.getAttribute('aria-modal'), 'true');
    assert.equal(open.getAttribute('aria-expanded'), 'true');
    const close = govFind(modal, (n) => n.textContent === 'Close')[0];
    const scroll = govFind(modal, (n) => n.className === 'gov-activity-body os-scroll-body')[0];
    modal.querySelectorAll = () => [close, scroll];
    scroll.focus(); modal.dispatch('keydown', { key: 'Tab', preventDefault() {} });
    assert.equal(f.doc.activeElement, close, 'Tab wraps inside details');
    close.focus(); modal.dispatch('keydown', { key: 'Tab', shiftKey: true, preventDefault() {} });
    assert.equal(f.doc.activeElement, scroll, 'Shift-Tab wraps inside details');
    modal.dispatch('keydown', { key: 'Escape', preventDefault() {} });
    assert.equal(open.getAttribute('aria-expanded'), 'false'); assert.equal(f.doc.activeElement, open);
  }
  assert.equal(f.card('write:r0'), card);
  assert.deepEqual([f.client.limits.length, sessionReads, settingsReads], reads);
  assert.deepEqual(f.timers.periods(), [2000,30000]);
  f.client.writeRows.push(govRow('r3', { client_id: 'b' })); f.timers.tick(2000); await govSettle();
  assert.equal(f.card('write:r0'), card);
  f.byId('governance-open-pending').dispatch('click', {}); f.view.deactivate();
  assert.equal(f.doc.body.children.filter((n) => n.id.includes('-dialog')).length, 0);
  assert.equal(f.byId('governance-open-pending').getAttribute('aria-expanded'), 'false');
  assert.deepEqual(f.timers.periods(), []);
});

test('D8 late grants remain bound to their client through selection changes, re-entry and disposal', async () => {
  const f = await govFixture(), settings = governanceSettings(), answer = govDeferred();
  f.client.getClientSettings = async () => settings;
  await govActive(f);
  const { select } = grantSelect({ current: 'confirmation', value: 'auto' }); select.dataset.clientId = 'a';
  let calls = [];
  f.client.setClientGrant = (id, body) => { calls.push([id, body]); return answer.promise; };
  const changing = Promise.all(f.byId('governance-clients-container').dispatch('change', { target: select }));
  f.byId('governance-clients-container').dispatch('change', { target: select });
  selectGovernanceClient(f, 'b');
  answer.resolve({ pending_remaining_manual: 1 }); await changing;
  assert.equal(calls.length, 1); assert.equal(calls[0][0], 'a');
  assert.match(f.byId('governance-clients-container').innerHTML, /data-selected-client="b"/);
  assert.doesNotMatch(f.byId('governance-clients-container').innerHTML, /pending request.*remain manual/);
  selectGovernanceClient(f, 'a');
  assert.match(f.byId('governance-clients-container').innerHTML, /data-current="auto"/);
  assert.match(f.byId('governance-clients-container').innerHTML, /1 pending request remains manual/);
  const second = govDeferred(); f.client.setClientGrant = () => second.promise;
  select.value = 'session';
  const pending = Promise.all(f.byId('governance-clients-container').dispatch('change', { target: select }));
  f.view.deactivate(); await f.view.activate({ isCurrent: () => true });
  assert.match(f.byId('governance-clients-container').innerHTML, /data-current="auto" disabled/);
  second.resolve({}); await pending;
  assert.match(f.byId('governance-clients-container').innerHTML, /data-current="session">/);
  const third = govDeferred(); f.client.setClientGrant = () => third.promise; select.value = 'auto';
  const disposal = Promise.all(f.byId('governance-clients-container').dispatch('change', { target: select }));
  f.view.dispose(); third.resolve({}); await disposal;
  assert.equal(f.root.children.length, 0); assert.equal(f.doc.body.children.length, 0);
  assert.equal(f.timers.timeouts.size, 0);
});

function rootModalDriver(f) {
  const create = f.doc.createElement;
  f.doc.createElement = (tag) => {
    const node = create(tag), controls = new Map();
    node.querySelector = (selector) => {
      if (!selector.startsWith('#ws-root-') && selector !== '.preview-close') return null;
      if (!controls.has(selector)) {
        const child = govNode(f.doc, selector === '#ws-root-input' ? 'input' : 'button');
        child.value = ''; child.removeAttribute = (key) => delete child.attributes[key];
        controls.set(selector, child); node.appendChild(child);
      }
      return controls.get(selector);
    };
    return node;
  };
  const open = (clientId) => {
    const button = { dataset: { clientId, currentRoot: 'D:/'+clientId } };
    f.byId('governance-clients-container').dispatch('click', { target: { closest: (s) => s === '.btn-change-root' ? button : null } });
    return f.doc.body.children.find((n) => n.id === 'ws-root-modal');
  };
  const dispatch = (node, event) => Promise.all(node.dispatch(event, { preventDefault() {} }));
  return { open, dispatch };
}

test('D8 root preview/apply rejects stale previews and retains target after selection/dismissal', async () => {
  const f = await govFixture(), settings = governanceSettings();
  let reads = 0;
  f.client.getClientSettings = async () => { reads++; return settings; };
  const previews = [], updates = [], old = govDeferred(), applying = govDeferred();
  f.client.previewClientWorkspaceRoot = (id, body) => { previews.push([id, body]); return previews.length === 1 ? old.promise : Promise.resolve({ preview: { proposed_root: body.workspace_root } }); };
  f.client.updateClientWorkspaceRoot = (id, body) => { updates.push([id, body]); return applying.promise; };
  await govActive(f);
  const driver = rootModalDriver(f), modal = driver.open('a');
  const input = modal.querySelector('#ws-root-input'), apply = modal.querySelector('#ws-root-apply');
  input.value = 'D:/old'; const stale = driver.dispatch(input, 'blur');
  input.value = 'D:/new'; await driver.dispatch(input, 'input');
  old.resolve({ preview: { proposed_root: 'D:/old' } }); await stale;
  assert.equal(apply.disabled, true); await driver.dispatch(apply, 'click'); assert.equal(updates.length, 0);
  await driver.dispatch(input, 'blur'); assert.equal(apply.disabled, false);
  const action = driver.dispatch(apply, 'click'); driver.dispatch(apply, 'click');
  assert.equal(updates.length, 1); assert.deepEqual(updates[0], ['a', { workspace_root: 'D:/new' }]);
  await driver.dispatch(modal.querySelector('#ws-root-cancel'), 'click');
  selectGovernanceClient(f, 'b');
  f.view.deactivate(); await f.view.activate({ isCurrent: () => true });
  const beforeCompletion = reads;
  settings.clients.find((c) => c.client_id === 'a').workspace_root = 'D:/new';
  applying.resolve({ status: 'success' }); await action;
  assert.equal(reads, beforeCompletion + 1, 'current activation re-reads authoritative settings after the older operation completes');
  assert.match(f.byId('governance-clients-container').innerHTML, /data-selected-client="b"/);
  assert.equal(updates.length, 1); assert(f.toasts().some((text) => text.includes('updated for a')));
  f.view.dispose(); assert.equal(f.timers.timeouts.size, 0);
});

test('D8 session revoke remains client scoped across selected settings and is latched per origin', async () => {
  const f = await govFixture(), answer = govDeferred(); let calls = [];
  let sessions = [{ client_id: 'a', session_id: 's1' }, { client_id: 'a', session_id: 's2' }];
  f.client.getClientSettings = async () => governanceSettings();
  f.client.getSessionsList = async () => ({ sessions });
  f.client.revokeSession = (body) => { calls.push(body); return answer.promise; };
  await govActive(f); f.timers.platform.confirm = () => true;
  // The view captures a copy of the platform; construct a confirmed view via
  // the injected confirm closure instead of changing host/global behaviour.
  f.view.dispose();
  const { createGovernanceView } = await governanceView;
  const view = createGovernanceView({ accessClient: f.client, pendingReconcile: require('./reconcile-pending.js'), platform: f.timers.platform });
  view.mount(f.root); await view.activate({ isCurrent: () => true });
  selectGovernanceClient(f, 'b');
  const target = { classList: { contains: (c) => c === 'btn-revoke' }, dataset: { clientId: 'a' } };
  f.byId('governance-sessions-container').dispatch('click', { target });
  f.byId('governance-sessions-container').dispatch('click', { target });
  assert.deepEqual(calls, [{ client_id: 'a' }]);
  view.deactivate(); await view.activate({ isCurrent: () => true });
  sessions = []; answer.resolve({}); await govSettle();
  assert.equal(f.byId('governance-sessions-count').textContent, '0');
  assert.deepEqual(calls, [{ client_id: 'a' }]); view.dispose();
});

test('BL165 a failed grant change shows saving, then reverts the selector and says so in the card', async () => {
  const { f } = await renderedGrantSettings(grantSettings());
  const { select, group, body } = grantSelect({ current: 'confirmation', value: 'auto' });
  const answer = govDeferred();
  f.client.setClientGrant = () => answer.promise;

  const changing = Promise.all(f.byId('governance-clients-container').dispatch('change', { target: select }));
  assert.strictEqual(select.disabled, true, 'locked while saving');
  assert.strictEqual(group.classList.contains('resolving'), true, 'the group spins while saving');

  answer.reject(new Error('mode refused'));
  await changing;
  assert.strictEqual(select.value, 'confirmation', 'the selector shows the mode still in force');
  assert.strictEqual(select.dataset.current, 'confirmation');
  assert.strictEqual(select.disabled, false);
  assert.strictEqual(group.classList.contains('resolving'), false);
  const feedback = body.children.find((el) => el.className.includes('grant-feedback'));
  assert.deepStrictEqual([feedback.className, feedback.dataset.status], ['os-callout grant-feedback', 'offline']);
  assert.match(feedback.textContent, /file_access\/write not changed: mode refused/);
});

test('BL165 a successful grant change commits the mode and replaces the card feedback', async () => {
  const { f } = await renderedGrantSettings(grantSettings());
  const clients = f.byId('governance-clients-container');
  const { select, group, body } = grantSelect({ current: 'confirmation', value: 'auto' });
  f.client.setClientGrant = async () => ({ status: 'success', pending_remaining_manual: 2 });

  await Promise.all(clients.dispatch('change', { target: select }));
  assert.strictEqual(select.value, 'auto');
  assert.strictEqual(select.dataset.current, 'auto');
  assert.strictEqual(select.disabled, false);
  assert.strictEqual(group.classList.contains('resolving'), false);
  const feedback = body.children.filter((el) => el.className.includes('grant-feedback'));
  assert.strictEqual(feedback.length, 1);
  assert.deepStrictEqual([feedback[0].className, feedback[0].dataset.status], ['os-callout grant-feedback', 'info']);
  assert.strictEqual(feedback[0].textContent, 'file_access/write → Auto — 2 pending requests remain manual');

  // A revoke goes to the DELETE route and leaves exactly one notice behind.
  select.value = '';
  let revoked = null;
  f.client.revokeClientGrant = async (...args) => { revoked = args; return { status: 'success' }; };
  await Promise.all(clients.dispatch('change', { target: select }));
  assert.deepStrictEqual(revoked, ['external_1', 'file_access', 'write']);
  assert.strictEqual(select.dataset.current, '');
  assert.strictEqual(body.children.filter((el) => el.className.includes('grant-feedback')).length, 1);
  assert.match(body.children.find((el) => el.className.includes('grant-feedback')).textContent, /→ Not granted$/);
});

// --- G3: refresh single-flight on the final view ------------------------------

test('governance refresh serializes overlapping triggers and commits the queued result last', async () => {
  const f = await govFixture();
  const first = govDeferred();
  let active = 0, maximum = 0;
  const list = f.client.listPending;
  f.client.listPending = (limit) => {
    maximum = Math.max(maximum, ++active);
    return list(limit).finally(() => { active -= 1; });
  };
  f.client.writeRows = [govRow('req_first')];
  f.client.listGate = first.promise;
  await govActive(f);                              // read 1 in flight
  const refresh = f.byId('governance-refresh-pending');
  refresh.dispatch('click', {});
  refresh.dispatch('click', {});
  f.timers.tick(2000);                             // the poll is a trigger too
  await govSettle();
  assert.strictEqual(f.client.limits.length, 1, 'no second read while the first runs');
  f.client.listGate = null;
  f.client.writeRows = [govRow('req_second')];
  first.resolve();
  await govSettle();
  assert.strictEqual(f.client.limits.length, 2, 'the overlapping triggers coalesce into ONE queued read');
  assert.strictEqual(maximum, 1);
  assert.ok(f.card('write:req_second'), 'the queued result is the one committed last');
  assert.strictEqual(f.card('write:req_first'), null);
  refresh.dispatch('click', {});
  await govSettle();
  assert.strictEqual(f.client.limits.length, 3, 'nothing is left in flight or queued');
});

// --- BL-185 AP-9b-1: Governance's count is the shared wording -----------------

test('AP-9b-1 governance count is the shared formatPendingBadge, a complete empty list included ("0", shown)', async () => {
  const { formatPendingBadge, isPendingBadgeHidden } = await pendingContract;
  const f = await govFixture();
  await govActive(f);
  assert.strictEqual(f.byId('governance-pending-count').textContent, '0', 'Governance shows the zero');
  assert.deepStrictEqual(f.view.getPendingSummary(), { completeness: 'complete', text: '0' });
  const zero = { completeness: 'complete', writeCount: 0, sessionOk: true, sessionCount: 0 };
  assert.strictEqual(formatPendingBadge(zero), '0');
  assert.strictEqual(isPendingBadgeHidden(zero), true, 'only the header hides it');

  const cases = [
    [() => { f.client.writeRows = [govRow('a')]; f.client.sessionRows = [{ target_client_id: 'c1', status: 'pending' }]; }, 'complete', 1, true, 1],
    [() => { f.client.sessionError = new Error('down'); }, 'complete', 1, false, null],
    [() => { f.client.sessionError = null; f.client.writeRows = Array.from({ length: 100 }, (_, i) => govRow(`r${i}`)); }, 'possibly_truncated', 100, true, 1],
    [() => { f.client.listError = new Error('down'); }, 'unknown', null, true, 1],
  ];
  for (const [arrange, completeness, writeCount, sessionOk, sessionCount] of cases) {
    arrange();
    f.timers.tick(2000);
    await govSettle();
    const want = formatPendingBadge({ completeness, writeCount, sessionOk, sessionCount });
    assert.strictEqual(f.byId('governance-pending-count').textContent, want, `${completeness}/${sessionOk}`);
    assert.strictEqual(f.view.getPendingSummary().text, want);
  }
});

// --- BL-185 AP-7 (M6): the offline panel follows the Access status -----------

test('AP-7 M6 an offline Governance panel leaves offline when Access comes back, without a re-open', async () => {
  const f = await govFixture();
  let status = 'offline';
  const listeners = new Set();
  f.timers.platform.accessStatus = () => status;
  f.timers.platform.onAccessStatusChange = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };
  // govFixture built the view before these ports were set; build one over them.
  const { createGovernanceView } = await governanceView;
  const view = createGovernanceView({
    accessClient: f.client, routerClient: {}, runtimeStore: {}, pendingReconcile: require('./reconcile-pending.js'),
    navigate: () => {}, config: {}, platform: f.timers.platform,
  });
  const root = govNode(f.doc, 'main');
  view.mount(root);
  f.client.writeRows = [govRow('req_a')];
  await view.activate({ isCurrent: () => true });
  const content = govFind(root, (n) => n.className === 'governance-content')[0];
  const offline = govFind(root, (n) => n.className === 'governance-content')[1];
  assert.deepStrictEqual([content.hidden, offline.hidden], [true, false], 'offline at activation');
  assert.strictEqual(f.timers.intervals.size, 0, 'no timers while offline');
  assert.strictEqual(listeners.size, 1, 'it follows the Access status');
  assert.deepStrictEqual(f.client.limits, [], 'nothing read while offline');

  status = 'online';
  listeners.forEach((fn) => fn('online'));
  await govSettle();
  assert.deepStrictEqual([content.hidden, offline.hidden], [false, true], 'back online without a re-open');
  assert.deepStrictEqual(f.timers.periods(), [2000, 30000], 'the usual cadence started once');
  assert.deepStrictEqual(f.client.limits, [100], 'the list was read at the server cap');
  assert.strictEqual(listeners.size, 0, 'the follow ends once online');
  assert.ok(govFind(root, (n) => / request-card /.test(` ${n.className} `)).length === 1);

  // Deactivating while offline also ends the follow.
  const g = createGovernanceView({
    accessClient: f.client, routerClient: {}, runtimeStore: {}, pendingReconcile: require('./reconcile-pending.js'),
    navigate: () => {}, config: {}, platform: Object.assign({}, f.timers.platform, { accessStatus: () => 'offline' }),
  });
  g.mount(govNode(f.doc, 'main'));
  await g.activate({ isCurrent: () => true });
  assert.strictEqual(listeners.size, 1);
  g.deactivate();
  assert.strictEqual(listeners.size, 0, 'deactivate unsubscribes');
  view.dispose();
  g.dispose();
});

// --- BL-185 AP-X-2a: polish round 1 (PL review 2026-11-07) ----------------------

test('AP-X-2a F185-57 governance: titled section surfaces with counts and empty states; a failed sessions read counts ?', async () => {
  const f = await govFixture();
  await govActive(f);
  const sections = govFind(f.root, (n) => / os-section /.test(` ${n.className} `));
  assert.deepStrictEqual(sections.map((s) => s.className), Array(3).fill('governance-section os-section'));
  assert.deepStrictEqual(sections.map((s) => govFind(s, (n) => n.className === 'os-section-title')[0].textContent),
    ['Pending Requests', 'Active Sessions', 'Client Approval Settings']);
  for (const s of sections) assert.strictEqual(s.children[0].className, 'section-header os-section-head', 'the head comes first');
  // Pending: the count and Refresh in the head; the empty list says so.
  const head = sections[0].children[0];
  assert.deepStrictEqual(head.children.map((n) => n.className), ['os-section-icon', 'os-section-title', 'pending-count os-count', 'os-section-actions']);
  assert.strictEqual(head.children[3].children[0], f.byId('governance-refresh-pending'));
  assert.strictEqual(f.byId('governance-pending-count').textContent, '0');
  assert.deepStrictEqual(govFind(f.byId('governance-pending-list'), (n) => n.className === 'os-empty').map((n) => n.textContent),
    ['No pending requests']);
  // Sessions: a count of what the read listed, and the empty state.
  const sessionsCount = f.byId('governance-sessions-count');
  assert.deepStrictEqual([sessionsCount.textContent, sessionsCount.hidden, sessionsCount.dataset.completeness, sessionsCount.className],
    ['0', false, 'complete', 'sessions-count os-count os-count-neutral']);
  assert.strictEqual(f.byId('governance-sessions-container').innerHTML, '<p class="os-empty">No active sessions</p>');

  const g = await govFixture();
  g.client.getSessionsList = () => Promise.resolve({ sessions: [
    { client_id: 'external_1', session_id: 's1', started_at: null, expires_at: null },
    { client_id: 'external_2', session_id: 's2', started_at: null, expires_at: null }] });
  await govActive(g);
  assert.strictEqual(g.byId('governance-sessions-count').textContent, '2');

  const h = await govFixture();
  h.client.getSessionsList = () => Promise.reject(new Error('HTTP 503'));
  await govActive(h);
  const unknown = h.byId('governance-sessions-count');
  assert.deepStrictEqual([unknown.textContent, unknown.dataset.completeness], ['?', 'unknown'], 'a failed read is ?, never 0');
});

test('AP-X-2a F185-58 governance: the workspace root is a read-only field beside Change root…', async () => {
  const { html } = await renderedGrantSettings(grantSettings());
  assert.match(html, /<label for="gov-root-external_1" class="os-meta-label">Workspace root<\/label>/);
  assert.match(html, /<input type="text" id="gov-root-external_1" class="gov-root-input os-input" readonly\s+value="D:\\Lab"/);
  assert.match(html, /class="gov-root-field"[\s\S]*class="gov-client-actions"[\s\S]*class="gov-root-input os-input"[\s\S]*class="btn-change-root os-btn os-btn-secondary"/,
    'field, then its button, in one row');
  assert.doesNotMatch(html, /· Workspace root:/, 'the root is no longer a line of meta text');
  const unset = await renderedGrantSettings(grantSettings({ clients: [
    { client_id: 'external_1', display_name: 'C', is_bound: true, visible_in_ui: true, grants: {}, workspace_root: null }] }));
  assert.match(unset.html, /value="" placeholder="\(not set\)"/);
});

// --- BL-185 AP-X-2b-3: premium refinement (Governance) ------------------------

test('AP-X-2b-3 governance: the session count is the neutral count, the pending count stays amber; each section head starts with its icon', async () => {
  const f = await govFixture();
  f.client.getSessionsList = () => Promise.resolve({ sessions: [
    { client_id: 'external_1', session_id: 's1', started_at: null, expires_at: null }] });
  await govActive(f);
  const sessions = f.byId('governance-sessions-count');
  assert.deepStrictEqual([sessions.textContent, sessions.className], ['1', 'sessions-count os-count os-count-neutral'],
    'F185-74: a session count is not waiting for anyone');
  assert.strictEqual(f.byId('governance-pending-count').className, 'pending-count os-count', 'the pending count keeps the amber');
  const sections = govFind(f.root, (n) => / os-section /.test(` ${n.className} `));
  assert.deepStrictEqual(sections.map((s) => {
    const icon = s.children[0].children[0];
    return [icon.className, (icon.dataset || {}).icon || (icon.attributes || {})['data-icon']];
  }), [['os-section-icon', 'requests'], ['os-section-icon', 'sessions'], ['os-section-icon', 'clients']]);
});

// --- BL-185 AP-X-1: functional close-out (Governance) ---------------------------

test('AP-X-1 I2 (F185-49): a double click on Approve sends ONE call; the card\'s buttons are locked until the answer', async () => {
  const f = await govFixture();
  f.client.writeRows = [govRow('req_1'), govRow('req_2')];
  await govActive(f);
  const answers = [];                                      // one resolver per call, in call order
  f.client.answer = () => new Promise((r) => { answers.push(r); });
  f.click('write:req_1', 'approve-btn');
  f.click('write:req_1', 'approve-btn');                  // the second click of a double click
  f.click('write:req_1', 'reject-btn');                   // and a Reject on the same card meanwhile
  await govSettle();
  assert.deepStrictEqual(f.client.actions, [['approve', 'req_1']], 'one call per decision');
  assert.match(f.card('write:req_1').innerHTML, /class="reject-btn[^>]*disabled[^>]*>Reject/, 'Reject locked');
  assert.match(f.card('write:req_1').innerHTML, /class="approve-btn[^>]*disabled[^>]*>Approve/, 'Approve locked');
  assert.doesNotMatch(f.card('write:req_2').innerHTML, /disabled/, 'other cards stay usable');
  f.click('write:req_2', 'reject-btn');
  await govSettle();
  assert.deepStrictEqual(f.client.actions, [['approve', 'req_1'], ['reject', 'req_2']], 'another card decides on its own');
  answers[0]({ operation: 'approve', outcome: 'executed', current_status: 'executed' });   // req_1's answer
  await govSettle();
  assert.doesNotMatch(f.card('write:req_1').innerHTML, /disabled/, 'the lock releases with the answer');
  f.click('write:req_1', 'approve-btn');
  await govSettle();
  assert.strictEqual(f.client.actions.filter((a) => a[1] === 'req_1').length, 2, 'a later, deliberate click is a new call');
});

test('AP-X-1 I3 (F185-35): without a platform the view reads no global: Access is "not known", so no pending read', async () => {
  const { createGovernanceView } = await governanceView;
  const doc = { visibilityState: 'visible', createElement: (tag) => govNode(doc, tag) };
  doc.body = govNode(doc, 'body');
  const root = govNode(doc, 'main');
  const client = govClient();
  globalThis.lastAccessStatus = 'online';                 // the retired global, set: it must not be read
  try {
    const view = createGovernanceView({
      accessClient: client, routerClient: {}, runtimeStore: {}, pendingReconcile: require('./reconcile-pending.js'),
      navigate: () => {}, config: {},
    });
    view.mount(root);
    view.activate({ isCurrent: () => true });
    await govSettle();
    assert.deepStrictEqual(client.limits, [], 'no pending read: the default says "not known", never the global');
    view.dispose();
  } finally {
    delete globalThis.lastAccessStatus;
  }
});

// --- BL-194 B0-3: system-managed permissions, served and shown read only ----------

const SYSTEM_POLICY = {
  available: true,
  reason: null,
  permissions: [{ cluster: 'observer_control', holder: 'internal_0', channel: 'http',
    kinds: { configure_schedule: 'auto', request_scan: 'auto' } }],
};
const POLICY_REASON = 'the declaration declares no system permission';

function systemPolicySettings(policy, overrides = {}) {
  const settings = grantSettings(overrides);
  // An inert stored observer_control grant on the visible client and on internal_0.
  settings.clients[0].grants = { ...settings.clients[0].grants, observer_control: { request_scan: 'auto' } };
  settings.clients[1].grants = { observer_control: { request_scan: 'auto', configure_schedule: 'auto' } };
  if (policy !== undefined) settings.system_policy = policy;
  return settings;
}

async function renderedSystemPolicy(settings) {
  const { f, html } = await renderedGrantSettings(settings);
  const block = f.byId('governance-system-policy');
  return { f, html, block, blockHtml: block.innerHTML };
}

test('B0-3 system policy: a pure view of the served field (available, unavailable, not reported)', async () => {
  const { systemPolicyView, systemClusters } = await governanceView;
  assert.deepStrictEqual(systemPolicyView(SYSTEM_POLICY), { state: 'available', reason: null, rows: [{
    cluster: 'observer_control', holder: 'internal_0', actions: 'configure_schedule, request_scan',
    mode: 'Auto', channel: 'http' }] });
  assert.deepStrictEqual(systemPolicyView({ available: false, reason: POLICY_REASON, permissions: [] }),
    { state: 'unavailable', reason: POLICY_REASON, rows: [] });
  assert.deepStrictEqual(systemPolicyView({ available: false, reason: POLICY_REASON,
    permissions: SYSTEM_POLICY.permissions }).rows, [], 'unavailable: no permission is in effect');
  for (const absent of [undefined, null, {}, { permissions: [] }]) {
    assert.strictEqual(systemPolicyView(absent).state, 'not_reported');
  }
  assert.deepStrictEqual([...systemClusters(SYSTEM_POLICY)], ['observer_control']);
  assert.deepStrictEqual([...systemClusters({ available: false, reason: 'x', permissions: [] })], []);
});

test('B0-3 system policy: a read-only block names cluster, holder, actions, mode and channel; no edit control; no system cluster or inert grant in the editor', async () => {
  const { blockHtml, block, html } = await renderedSystemPolicy(systemPolicySettings(SYSTEM_POLICY, {
    // Even a vocabulary naming the system cluster never makes it a grant group.
    grant_vocabulary: { clusters: { file_access: ['read', 'write'], observer_control: ['request_scan'] },
      modes: ['auto', 'session', 'confirmation'] },
  }));
  assert.strictEqual(block.hidden, false);
  assert.match(blockHtml, /<h4 id="governance-system-policy-title">System-managed permissions<\/h4>/);
  assert.match(blockHtml, /<p class="os-meta">Set by the system policy, not granted in Governance: these permissions cannot be changed here\.<\/p>/);
  assert.match(blockHtml, /<table class="os-table os-compact"><thead><tr><th scope="col">Cluster<\/th><th scope="col">Holder<\/th><th scope="col">Actions<\/th><th scope="col">Mode<\/th><th scope="col">Channel<\/th><\/tr><\/thead>/);
  assert.match(blockHtml, /<tr data-system-cluster="observer_control"><td><code>observer_control<\/code><\/td><td><code>internal_0<\/code><\/td><td>configure_schedule, request_scan<\/td><td>Auto<\/td><td>http<\/td><\/tr>/);
  assert.doesNotMatch(blockHtml, /<select|<input|<button|data-cluster|grant-mode/, 'read only: no edit control');
  // The grant editor: file_access only; no system cluster, no inert stored grant.
  assert.strictEqual(count(html, /class="gov-cluster os-disclosure"/g), 1);
  assert.doesNotMatch(html, /observer_control/, 'no system cluster and no inert observer_control grant rendered');
  // internal_0 (visible_in_ui false, as GET /ops/clients serves it) is never a settings client.
  assert.doesNotMatch(html, /internal_0/);
});

test('B0-3 system policy unavailable: the state and the reason prominently; every grant refused until repaired; the empty editor is explained', async () => {
  const { blockHtml, html } = await renderedSystemPolicy(systemPolicySettings(
    { available: false, reason: POLICY_REASON, permissions: [] },
    { grant_vocabulary: { clusters: {}, modes: ['auto', 'session', 'confirmation'] } }));
  assert.match(blockHtml, new RegExp('<p class="os-callout gov-system-policy-unavailable" data-status="offline" role="status">'
    + '<strong>System policy unavailable</strong>: the declaration declares no system permission\. '
    + 'Every capability grant is refused until the system policy is repaired; no cluster can be granted here meanwhile\.</p>'));
  assert.doesNotMatch(blockHtml, /<table|<select|<button/, 'no permission listed as effective, no control');
  assert.strictEqual(count(html, /class="gov-cluster os-disclosure"/g), 0, 'the grant editor is empty');
  assert.match(html, /data-slot="external_1"/, 'the client settings still render');
});

test('B0-3 system policy not reported by an older server: the page works and says so; a failed read hides the block', async () => {
  const { f, blockHtml, html } = await renderedSystemPolicy(systemPolicySettings(undefined));
  assert.match(blockHtml, /<p class="os-callout" data-status="stale">System policy state not reported by the Access Service\.<\/p>/);
  assert.match(html, /data-slot="external_1"/);
  assert.strictEqual(count(html, /class="gov-cluster os-disclosure"/g), 2, 'the grant editor works as before');
  f.client.getClientSettings = async () => { throw new Error('offline'); };
  refreshGovernanceClients(f);
  await govSettle();
  assert.strictEqual(f.byId('governance-system-policy').hidden, true, 'no stale policy state after a failed read');
});
