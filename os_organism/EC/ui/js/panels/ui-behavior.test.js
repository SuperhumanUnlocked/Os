// @os-organism-proof ec_ui.behavior.oracle
// Behavioral output/state assertions against the maintained browser scripts.
// Node built-ins only. These output sinks do not implement a DOM or CSS engine.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

// BL-185 AP-9a: the classic panels this suite once ran in a VM context are
// retired; every oracle here imports a final module. The one ESM client the
// remaining legacy-era test needs is required directly.
const { M2Client: EsmM2Client } = require('../services/m2-client.js');
// Synchronous require() of ESM must run before any import() of the same module
// starts (ERR_REQUIRE_ESM_RACE_CONDITION); the AP-9a G5 store oracle needs it.
const { RuntimeStatusStore: G5RuntimeStatusStore } = require('../services/runtime-status-store.js');

// --- BL-157 AP-4-pre: "Profile default" states no max_tokens ---------------
// The backend then applies the active profile's qualified default_max_tokens
// (heavy chat: S2 `effective_max_tokens`; worker: the governance bundle).

test('BL157 M2Client sends no max_tokens for Profile default and the value for a choice', async () => {
  // AP-4c-1: the real ESM class; `request` is stubbed below, so the base
  // client never reaches fetch (it used to be a no-op stand-in here).
  const client = new EsmM2Client();
  const bodies = [];
  client.request = async (method, route, body) => { bodies.push(body); return { status: 200, data: {} }; };
  client._generateCorrelationId = () => 'corr';
  await client.execute('hi', 'model-a', { runtime: 'vllm', maxTokens: null }).catch(() => {});
  await client.execute('hi', 'model-a', { runtime: 'vllm', maxTokens: 16384 }).catch(() => {});
  assert.equal('max_tokens' in bodies[0], false);
  assert.equal(bodies[1].max_tokens, 16384);
});

// --- navigation/lifecycle owner (ESM app/navigation.js, loaded via import()) --

const navigationModule = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'app', 'navigation.js')).href);

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

// Fake port view. `hold()` makes the NEXT activate wait until released, so a
// test can finish a navigate() after a later one has superseded it.
function fakeView(name, log) {
  const pending = [];
  const view = {
    mounts: [], activations: [], deactivations: 0, disposals: 0, lateCurrent: [],
    mount(root, ctx) { view.mounts.push({ root, ctx }); log.push(`${name}.mount`); },
    activate(ctx) {
      view.activations.push(ctx);
      log.push(`${name}.activate`);
      const gate = pending.shift();
      if (!gate) return undefined;
      return gate.promise.then(() => { view.lateCurrent.push(ctx.isCurrent()); });
    },
    deactivate() { view.deactivations += 1; log.push(`${name}.deactivate`); },
    dispose() { view.disposals += 1; log.push(`${name}.dispose`); },
    hold() { const d = deferred(); pending.push(d); return d; },
  };
  return view;
}

function memoryStorage(initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    writes: [],
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { this.writes.push([key, value]); data.set(key, String(value)); },
  };
}

async function navFixture(options) {
  const { createNavigationController } = await navigationModule;
  const log = [];
  const views = { a: fakeView('a', log), b: fakeView('b', log), c: fakeView('c', log) };
  const storage = memoryStorage(options && options.stored);
  const nav = createNavigationController({
    views: Object.keys(views).map((id) => ({ id, view: views[id], root: { rootOf: id } })),
    storage,
    initialId: options && options.initialId,
  });
  return { nav, views, storage, log };
}

test('navigation: repeating the active view is a no-op (one mount, one activate, no event)', async () => {
  const { nav, views } = await navFixture();
  const events = [];
  nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('a');
  await nav.navigate('a');
  assert.equal(views.a.mounts.length, 1);
  assert.deepEqual(views.a.mounts[0].root, { rootOf: 'a' });
  assert.equal(views.a.activations.length, 1);
  assert.equal(views.a.deactivations, 0);
  assert.equal(events.length, 1);
});

test('navigation: rapid A->B->C deactivates each once, C ends active, B late activate sees isCurrent false', async () => {
  const { nav, views, log } = await navFixture();
  await nav.navigate('a');
  const gateB = views.b.hold();
  const toB = nav.navigate('b');
  const toC = nav.navigate('c');
  await toC;
  assert.equal(nav.getActiveId(), 'c');
  gateB.resolve();
  await toB;
  assert.deepEqual(views.b.lateCurrent, [false], 'superseded activation must see isCurrent() false');
  assert.equal(views.a.deactivations, 1);
  assert.equal(views.b.deactivations, 1);
  assert.equal(views.c.deactivations, 0);
  assert.equal(views.c.activations[0].isCurrent(), true);
  assert.deepEqual(log, ['a.mount', 'a.activate', 'a.deactivate', 'b.mount', 'b.activate',
    'b.deactivate', 'c.mount', 'c.activate']);
});

test('navigation: A activate completing after navigate(B) sees isCurrent false; B stays active', async () => {
  const { nav, views } = await navFixture();
  const gateA = views.a.hold();
  const toA = nav.navigate('a');
  await nav.navigate('b');
  gateA.resolve();
  await toA;
  assert.deepEqual(views.a.lateCurrent, [false]);
  assert.equal(nav.getActiveId(), 'b');
  assert.equal(views.b.activations[0].isCurrent(), true);
  assert.equal(views.a.deactivations, 1, 'closed once by the switch, not again on late resolve');
  // Returning to A starts a fresh activation; the old ctx stays stale.
  await nav.navigate('a');
  assert.equal(views.a.activations.length, 2);
  assert.equal(views.a.activations[0].isCurrent(), false);
  assert.equal(views.a.activations[1].isCurrent(), true);
  assert.equal(views.a.mounts.length, 1, 'mount stays once per view');
});

test('navigation: a view superseded during async mount is never activated', async () => {
  const { createNavigationController } = await navigationModule;
  const gate = deferred();
  const log = [];
  const slow = fakeView('slow', log);
  slow.mount = () => { log.push('slow.mount'); return gate.promise; };
  const other = fakeView('other', log);
  const nav = createNavigationController({ views: [{ id: 'slow', view: slow }, { id: 'other', view: other }] });
  const toSlow = nav.navigate('slow');
  await nav.navigate('other');
  gate.resolve();
  await toSlow;
  assert.equal(slow.activations.length, 0);
  assert.equal(slow.deactivations, 0, 'nothing to close for an activation that never started');
  assert.equal(nav.getActiveId(), 'other');
});

test('navigation: storage key written on navigate and used for the initial target', async () => {
  const { nav, storage } = await navFixture({ initialId: 'b' });
  assert.equal(nav.initialTarget(), 'b');
  await nav.navigate('c');
  await nav.navigate('c');
  assert.deepEqual(storage.writes, [['gepetto.ui.activePanel', 'c']]);
  assert.equal(nav.initialTarget(), 'c');
  const stale = await navFixture({ stored: { 'gepetto.ui.activePanel': 'gone' }, initialId: 'a' });
  assert.equal(stale.nav.initialTarget(), 'a', 'an unregistered stored id falls back');
  const { createNavigationController } = await navigationModule;
  const throwing = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } };
  const nav2 = createNavigationController({ views: [{ id: 'x', view: { activate() {} } }], storage: throwing, initialId: 'x' });
  assert.equal(nav2.initialTarget(), 'x');
  await nav2.navigate('x');
  assert.equal(nav2.getActiveId(), 'x', 'storage failure is never fatal');
});

test('navigation: subscribe delivers switch events until unsubscribed', async () => {
  const { nav } = await navFixture();
  const events = [];
  const unsubscribe = nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('b');
  unsubscribe();
  await nav.navigate('c');
  assert.deepEqual(events, [{ activeId: 'a', previousId: null }, { activeId: 'b', previousId: 'a' }]);
});

test('navigation: a rejected activate rejects navigate but the controller stays consistent', async () => {
  const { nav, views } = await navFixture();
  const gateA = views.a.hold();
  const toA = nav.navigate('a');
  gateA.reject(new Error('read failed'));
  await assert.rejects(toA, /read failed/);
  assert.equal(nav.getActiveId(), 'a');
  await nav.navigate('b');
  assert.equal(views.a.deactivations, 1, 'the failed activation is still closed once');
  assert.equal(nav.getActiveId(), 'b');
  await assert.rejects(nav.navigate('nope'), /not registered/);
  assert.equal(nav.getActiveId(), 'b');
});

test('navigation: factories build the view lazily, once', async () => {
  const { createNavigationController } = await navigationModule;
  const log = [];
  let built = 0;
  const nav = createNavigationController();
  nav.register('lazy', () => { built += 1; return fakeView('lazy', log); }, 'root-L');
  nav.register('plain', fakeView('plain', log));
  assert.equal(built, 0);
  await nav.navigate('lazy');
  await nav.navigate('plain');
  await nav.navigate('lazy');
  assert.equal(built, 1);
  assert.deepEqual(log, ['lazy.mount', 'lazy.activate', 'lazy.deactivate', 'plain.mount',
    'plain.activate', 'plain.deactivate', 'lazy.activate']);
});

test('navigation: dispose deactivates current, disposes mounted views, clears listeners', async () => {
  const { nav, views } = await navFixture();
  const events = [];
  nav.subscribe((e) => events.push(e));
  await nav.navigate('a');
  await nav.navigate('b');
  const ctxB = views.b.activations[0];
  nav.dispose();
  nav.dispose();
  assert.equal(views.b.deactivations, 1);
  assert.equal(views.a.deactivations, 1);
  assert.equal(views.a.disposals, 1);
  assert.equal(views.b.disposals, 1);
  assert.equal(views.c.disposals, 0, 'never-mounted view is not disposed');
  assert.equal(ctxB.isCurrent(), false);
  await assert.rejects(nav.navigate('c'), /disposed/);
  assert.equal(events.length, 2);
});

// --- Chat session owner + result rule (ESM views/chat/*, loaded via import()) --

const chatModules = Promise.all([
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-session.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-result.js')).href),
]).then(([session, result]) => ({ ...session, ...result }));

function chatDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

// Plain storage double recording every write into the shared call log, so a
// test can assert the pending write happened before execute was called.
function chatStorage(log, initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    data,
    quotaFailures: 0,
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) {
      if (key === 'gepetto.chat.unified' && this.quotaFailures > 0) {
        this.quotaFailures -= 1;
        const e = new Error('quota');
        e.name = 'QuotaExceededError';
        throw e;
      }
      log.push(`set:${key}`);
      data.set(key, String(value));
    },
    removeItem(key) { log.push(`remove:${key}`); data.delete(key); },
  };
}

function chatPort(log) {
  const port = {
    executes: [], reads: [], executeGates: [], readQueue: [],
    execute(message, modelId, options) {
      log.push(`execute:${options.correlationId}`);
      const gate = chatDeferred();
      port.executes.push({ message, modelId, options, gate });
      return gate.promise;
    },
    getExecuteResult(cid, slot) {
      log.push(`read:${cid}`);
      port.reads.push({ cid, slot });
      const next = port.readQueue.shift();
      if (next instanceof Error) return Promise.reject(next);
      return Promise.resolve(next);
    },
  };
  return port;
}

async function chatFixture(options) {
  const mods = await chatModules;
  const opts = options || {};
  const log = [];
  const storage = chatStorage(log, opts.stored);
  const port = chatPort(log);
  let n = 0;
  const cids = opts.cids ? opts.cids.slice() : null;
  const clock = { t: opts.now || 1000000 };
  const session = mods.createChatSession({
    m2Client: port, storage, slotId: opts.slotId || 'internal_2',
    makeCid: () => (cids ? cids.shift() : `cid-${++n}`),
    canSend: opts.canSend || (() => true),
    now: () => clock.t,
  });
  const pendingMap = () => JSON.parse(storage.getItem('gepetto.chat.pending') || '{}');
  const stored = () => JSON.parse(storage.getItem('gepetto.chat.unified') || 'null');
  return { mods, log, storage, port, session, pendingMap, stored, clock };
}

const SEND = { message: 'hello', modelId: 'model-a', runtime: 'vllm' };

test('chat-result: routing table mirrors the live view rules', async () => {
  const { toChatEntries } = await chatModules;
  const worker = toChatEntries({ termination: 'final_answer', final_answer: 'done' }, { correlationId: 'c1' });
  assert.deepEqual(worker.map((e) => [e.type, e.render]), [['message', 'worker']]);
  assert.deepEqual(worker[0].message, { role: 'assistant', content: 'done', correlation_id: 'c1', kind: 'worker' });
  assert.equal(toChatEntries({ termination: 'error', final_answer: null })[0].message.content, '(no answer)');
  assert.equal(toChatEntries({ termination: 'x', final_answer: 'a' }, { kind: 'worker_alt' })[0].message.kind, 'worker_alt');

  assert.deepEqual(toChatEntries({ error: 'Boom', detail: 'disk' }), [{ type: 'system', text: '❌ Chat request failed.' }]);
  assert.deepEqual(toChatEntries({ error: 'Boom' }), [{ type: 'system', text: '❌ Chat request failed.' }]);
  assert.deepEqual(toChatEntries({ error: 'Boom', detail: 'disk' }, { rehydrated: true }),
    [{ type: 'system', text: '❌ Chat request failed.' }]);
  assert.equal(toChatEntries({ termination: 'error', error: 'x', final_answer: '' })[0].render, 'worker',
    'termination wins over error');

  const chat = toChatEntries({ content: 'hi', context_trimmed: true, messages_dropped: 3 }, { correlationId: 'c2' });
  assert.deepEqual(chat.map((e) => e.type), ['system', 'message']);
  assert.equal(chat[0].text, '⚠️ Context trimmed — 3 messages dropped');
  assert.deepEqual(chat[1].message, { role: 'assistant', content: 'hi', correlation_id: 'c2', kind: 'chat' });
  assert.equal(toChatEntries({ context_trimmed: true, messages_dropped: 1 })[0].text,
    '⚠️ Context trimmed — 1 message dropped');
  assert.equal(toChatEntries({ final_answer: 'fa' })[0].message.content, 'fa');
  assert.equal(toChatEntries({})[0].message.content, '(empty response)');
  assert.equal(toChatEntries(null)[0].message.content, '(empty response)');
  assert.equal('correlation_id' in toChatEntries({ content: 'x' })[0].message, false);
});

test('chat session: pending is persisted BEFORE the single execute call', async () => {
  const { session, port, log, pendingMap } = await chatFixture();
  const sending = session.beginSend(SEND);
  assert.equal(port.executes.length, 1, 'execute called synchronously, exactly once');
  const pendingAt = log.indexOf('set:gepetto.chat.pending');
  const executeAt = log.indexOf('execute:cid-1');
  assert.ok(pendingAt >= 0 && pendingAt < executeAt, `pending before execute: ${log.join(',')}`);
  assert.deepEqual(pendingMap().internal_2.correlation_id, 'cid-1');
  const call = port.executes[0];
  assert.equal(call.message, 'hello');
  assert.equal(call.modelId, 'model-a');
  assert.deepEqual(call.options, { runtime: 'vllm', maxTokens: undefined, correlationId: 'cid-1',
    clientSlot: 'internal_2', messages: [{ role: 'user', content: 'hello' }] });
  assert.equal(session.getSnapshot().status, 'sending');
  call.gate.resolve({ content: 'answer' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(session.getSnapshot().messages, [
    { role: 'user', content: 'hello' },
    { role: 'assistant', content: 'answer', correlation_id: 'cid-1', kind: 'chat' },
  ]);
  assert.deepEqual(pendingMap(), {}, 'pending cleared after the message is persisted');
});

test('chat session: blocked sends never execute (pending slot, not ready, empty, reused cid)', async () => {
  const notReady = await chatFixture({ canSend: () => false });
  assert.equal(await notReady.session.beginSend(SEND), 'blocked');
  assert.equal(notReady.session.getSnapshot().reason, 'not_ready');
  assert.equal(notReady.port.executes.length, 0);

  const busy = await chatFixture();
  busy.session.beginSend(SEND);
  assert.equal(await busy.session.beginSend(SEND), 'blocked');
  assert.equal(busy.session.getSnapshot().reason, 'pending');
  assert.equal(await busy.session.beginSend({ ...SEND, message: '  ' }), 'blocked');
  assert.equal(busy.port.executes.length, 1);

  const reused = await chatFixture({ cids: ['same', 'same'] });
  const first = reused.session.beginSend(SEND);
  reused.port.executes[0].gate.resolve({ content: 'a' });
  await first;
  assert.equal(await reused.session.beginSend(SEND), 'blocked');
  assert.equal(reused.session.getSnapshot().reason, 'duplicate_cid');
  assert.equal(reused.port.executes.length, 1, 'one execute per correlation id, ever');
});

test('chat session: repeated reconcile of a known CID appends nothing (dedupe)', async () => {
  const { session, port } = await chatFixture();
  const sending = session.beginSend(SEND);
  port.executes[0].gate.resolve({ termination: 'final_answer', final_answer: 'w' });
  await sending;
  assert.equal(session.reconcileResult({ correlationId: 'cid-1', result: { termination: 'x', final_answer: 'w' } }), 'duplicate');
  assert.equal(session.reconcileResult({ correlationId: 'other', result: { correlation_id: 'cid-1', content: 'w' } }), 'duplicate');
  assert.equal(session.getSnapshot().messages.length, 2);
  assert.equal(session.getSnapshot().messages[1].kind, 'worker');
});

test('chat session: a rejected execute keeps pending (retry_recoverable); an error result is not persisted', async () => {
  const rejected = await chatFixture();
  const sending = rejected.session.beginSend(SEND);
  const e = new Error('M2 service unavailable');
  e.status = 503;
  rejected.port.executes[0].gate.reject(e);
  assert.equal(await sending, 'retry_recoverable');
  const snap = rejected.session.getSnapshot();
  assert.equal(snap.status, 'retry_recoverable');
  assert.equal(snap.pending.correlation_id, 'cid-1');
  assert.deepEqual(snap.error, { message: 'M2 service unavailable', status: 503 });
  assert.equal(snap.notices.at(-1), '⚠️ M2 service unavailable. Check that services are running.');
  assert.equal(rejected.pendingMap().internal_2.correlation_id, 'cid-1');

  const errored = await chatFixture();
  const s2 = errored.session.beginSend(SEND);
  errored.port.executes[0].gate.resolve({ error: 'RouteFailed', detail: 'no worker' });
  assert.equal(await s2, 'error_result');
  const snap2 = errored.session.getSnapshot();
  assert.deepEqual(snap2.messages, [{ role: 'user', content: 'hello' }], 'only the user line is stored');
  assert.equal(snap2.notices.at(-1), '❌ Chat request failed.');
  assert.equal(snap2.pending, null);
  assert.deepEqual(errored.stored().messages, [{ role: 'user', content: 'hello' }]);
});

test('chat session: New Chat keeps pending and the late result still attaches', async () => {
  const { session, port, pendingMap, stored } = await chatFixture();
  const sending = session.beginSend(SEND);
  session.clearChat();
  assert.deepEqual(session.getSnapshot().messages, []);
  assert.equal(pendingMap().internal_2.correlation_id, 'cid-1', 'New Chat never cancels');
  port.executes[0].gate.resolve({ content: 'late' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(session.getSnapshot().messages,
    [{ role: 'assistant', content: 'late', correlation_id: 'cid-1', kind: 'chat' }]);
  assert.deepEqual(stored().messages, session.getSnapshot().messages);
  assert.deepEqual(pendingMap(), {});
});

test('chat session: resumePending reads only, never re-executes (completed/pending/expired/unknown)', async () => {
  const pendingFor = (cid, ts) => ({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: cid, ts } }) });

  const done = await chatFixture({ stored: pendingFor('c-done', 999000) });
  assert.equal(done.session.getSnapshot().status, 'awaiting');
  done.port.readQueue.push({ status: 'completed', result: { termination: 'final_answer', final_answer: 'ok', kind: 'worker' } });
  assert.equal(await done.session.resumePending(), 'completed');
  assert.deepEqual(done.port.reads, [{ cid: 'c-done', slot: 'internal_2' }]);
  assert.deepEqual(done.session.getSnapshot().messages,
    [{ role: 'assistant', content: 'ok', correlation_id: 'c-done', kind: 'worker' }]);
  assert.deepEqual(done.pendingMap(), {});

  const still = await chatFixture({ stored: pendingFor('c-wait', 999000) });
  still.port.readQueue.push({ status: 'pending', result: null, created_at: '2026-11-03T10:00:00+00:00' });
  assert.equal(await still.session.resumePending(), 'pending');
  assert.equal(still.pendingMap().internal_2.correlation_id, 'c-wait');
  assert.equal(still.session.getSnapshot().status, 'awaiting');

  for (const status of ['expired', 'unknown', 'surprise']) {
    const gone = await chatFixture({ stored: pendingFor('c-gone', 999000) });
    gone.port.readQueue.push({ status, result: null });
    const out = await gone.session.resumePending();
    assert.equal(out, status === 'expired' ? 'expired' : 'unknown');
    if (status === 'expired') assert.equal(gone.session.getSnapshot().notices.at(-1), '⏱️ Result expired (1h TTL)');
    assert.equal(gone.port.executes.length, 0);
    const snap = gone.session.getSnapshot();
    assert.equal(snap.status, 'unknown');
    assert.equal(snap.pending, null);
    assert.deepEqual(snap.messages, [], 'no fabricated message');
  }

  const boundary = await chatFixture({ stored: pendingFor('c-edge', 1), now: 1 + 5 * 60 * 1000 });
  boundary.port.readQueue.push({ status: 'pending' });
  assert.equal(await boundary.session.resumePending(), 'pending');
  assert.deepEqual(boundary.port.reads, [{ cid: 'c-edge', slot: 'internal_2' }]);
  assert.equal(boundary.port.executes.length, 0);

  const zombie = await chatFixture({ stored: pendingFor('c-old', 1), now: 1 + 5 * 60 * 1000 + 1 });
  assert.equal(await zombie.session.resumePending(), 'expired');
  assert.equal(zombie.session.getSnapshot().notices.at(-1), '⏱️ Local recovery stopped after 5 minutes. Result status unknown.');
  assert.deepEqual(zombie.pendingMap(), {});
  assert.equal(await zombie.session.resumePending(), 'none');
  assert.deepEqual(zombie.port.reads, [], 'a zombie entry resolves without a read');

  const flaky = await chatFixture({ stored: pendingFor('c-flaky', 999000) });
  flaky.port.readQueue.push(new Error('net'), new Error('net'));
  assert.equal(await flaky.session.resumePending(), 'retry');
  assert.equal(flaky.pendingMap().internal_2.correlation_id, 'c-flaky');
  assert.equal(await flaky.session.resumePending(), 'unknown');
  assert.deepEqual(flaky.pendingMap(), {});

  for (const f of [done, still, zombie, flaky]) assert.equal(f.port.executes.length, 0, 'never re-executes');
});

test('chat session: only this slot’s pending entry is touched', async () => {
  const other = { external_1: { correlation_id: 'foreign', ts: 5 } };
  const f = await chatFixture({ stored: { 'gepetto.chat.pending': JSON.stringify(other) } });
  assert.equal(f.session.getSnapshot().pending, null);
  const sending = f.session.beginSend(SEND);
  assert.deepEqual(Object.keys(f.pendingMap()).sort(), ['external_1', 'internal_2']);
  f.port.executes[0].gate.resolve({ content: 'a' });
  await sending;
  assert.deepEqual(f.pendingMap(), other);
});

test('chat session: storage keeps ChatPanel’s {messages,timestamp} envelope, 200 cap and quota fallback 50', async () => {
  const legacy = {
    messages: [
      { role: 'user', content: 'q' },
      { role: 'assistant', content: 'a', correlation_id: 'old', kind: 'worker', telemetry: 'drop me' },
      { role: 'assistant', content: '' },
      null,
    ],
    timestamp: 123,
  };
  const loaded = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify(legacy) } });
  assert.deepEqual(loaded.session.getSnapshot().messages, [
    { role: 'user', content: 'q' },
    { role: 'assistant', content: 'a', correlation_id: 'old', kind: 'worker' },
  ]);
  assert.equal(loaded.session.reconcileResult({ correlationId: 'old', result: { content: 'a' } }), 'duplicate',
    'stored correlation ids still dedupe');

  const many = Array.from({ length: 230 }, (_, i) => ({ role: 'user', content: `m${i}` }));
  const capped = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: many, timestamp: 1 }) } });
  assert.equal(capped.session.getSnapshot().messages.length, 200);
  assert.equal(capped.session.getSnapshot().messages[0].content, 'm30');
  capped.session.clearChat();
  const s = capped.session.beginSend(SEND);
  capped.port.executes[0].gate.resolve({ content: 'x' });
  await s;
  const env = capped.stored();
  assert.deepEqual(Object.keys(env).sort(), ['messages', 'timestamp']);
  assert.equal(typeof env.timestamp, 'number');

  const big = Array.from({ length: 120 }, (_, i) => ({ role: 'user', content: `b${i}` }));
  const quota = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: big, timestamp: 1 }) } });
  quota.storage.quotaFailures = 1;
  const q = quota.session.beginSend(SEND);
  assert.equal(quota.stored().messages.length, 50, 'quota fallback keeps the last 50');
  assert.equal(quota.stored().messages.at(-1).content, 'hello');
  quota.port.executes[0].gate.resolve({ content: 'y' });
  await q;

  const corrupt = await chatFixture({ stored: { 'gepetto.chat.unified': '{not json' } });
  assert.deepEqual(corrupt.session.getSnapshot().messages, []);
  assert.equal(corrupt.storage.getItem('gepetto.chat.unified'), null, 'corrupt history removed as ChatPanel does');
});

test('chat session: subscribers get snapshots; dispose drops listeners but never cancels', async () => {
  const { session, port } = await chatFixture();
  const seen = [];
  const unsubscribe = session.subscribe((snap) => seen.push(snap.status));
  const sending = session.beginSend(SEND);
  unsubscribe();
  session.subscribe((snap) => seen.push(`2:${snap.status}`));
  session.dispose();
  port.executes[0].gate.resolve({ content: 'after dispose' });
  assert.equal(await sending, 'completed');
  assert.deepEqual(seen, ['sending']);
  assert.equal(session.getSnapshot().messages.at(-1).content, 'after dispose');
});

// --- ESM composition root (app/bootstrap.js, loaded via import()) -----------

const bootstrapModule = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'app', 'bootstrap.js')).href);

function bootStorage(initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    getItem(key) { return data.has(key) ? data.get(key) : null; },
    setItem(key, value) { data.set(key, String(value)); },
    removeItem(key) { data.delete(key); },
  };
}

function bootFixture(overrides) {
  const calls = { m2Client: 0, accessClient: 0, store: 0, views: {} };
  const seen = { views: [], storeCtx: null };
  const m2 = {
    executes: [],
    execute(message, modelId, options) { m2.executes.push(options.correlationId); return new Promise(() => {}); },
    getExecuteResult() { return Promise.resolve({ status: 'unknown' }); },
  };
  const store = { stops: 0, getSnapshot: () => ({ trial: null }), stopPolling() { store.stops += 1; } };
  const view = (id, extra) => ({
    id,
    create(ctx) {
      calls.views[id] = (calls.views[id] || 0) + 1;
      const built = Object.assign({
        mounts: [], activations: 0, disposals: 0,
        mount(root) { this.mounts.push(root); },
        activate() { this.activations += 1; },
        deactivate() {},
        dispose() { this.disposals += 1; },
      }, extra || {});
      seen.views.push({ id, ctx, view: built });
      return built;
    },
  });
  const options = Object.assign({
    root: { rootNode: true },
    config: { flavour: 'test' },
    storage: bootStorage(),
    clientFactories: {
      m2Client: () => { calls.m2Client += 1; return m2; },
      accessClient: () => { calls.accessClient += 1; return { kind: 'access' }; },
    },
    storeFactories: {
      runtimeStatusStore: (ctx) => { calls.store += 1; seen.storeCtx = ctx; return store; },
    },
    viewFactories: [view('chat'), view('governance')],
    makeCid: (() => { let n = 0; return () => `boot-${++n}`; })(),
    slotId: 'internal_2',
  }, overrides || {});
  return { options, calls, seen, m2, store, view };
}

test('bootstrap: every service and the one store are created exactly once and shared', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = bootFixture();
  const app = createOsApp(f.options);
  await app.mount();
  await app.navigation.navigate('governance');
  await app.navigation.navigate('chat');
  assert.deepEqual([f.calls.m2Client, f.calls.accessClient, f.calls.store], [1, 1, 1]);
  assert.deepEqual(f.calls.views, { chat: 1, governance: 1 }, 'views built lazily, once');
  assert.equal(app.runtimeStore, f.store);
  assert.equal(f.seen.storeCtx.services, app.services, 'the store receives the shared services');
  assert.equal(app.services.m2Client, f.m2);
  for (const { ctx } of f.seen.views) {
    assert.equal(ctx.runtimeStore, f.store, 'same store object reaches every view');
    assert.equal(ctx.services, app.services);
    assert.equal(ctx.chatSession, app.chatSession, 'same chat session reaches every view');
    assert.equal(ctx.config, f.options.config);
  }
  assert.ok(Object.isFrozen(app.services));
  // The chat session executes through the shared m2Client port.
  app.chatSession.beginSend({ message: 'hi', modelId: 'm', runtime: 'vllm' });
  assert.deepEqual(f.m2.executes, ['boot-1']);
  assert.equal(globalThis.serviceHub, undefined, 'no window globals');
  assert.equal(globalThis.runtimeStatusStore, undefined);
});

test('bootstrap: mount navigates to the restored view, else the first; no views = no-op', async () => {
  const { createOsApp } = await bootstrapModule;
  const restored = bootFixture({ storage: bootStorage({ 'gepetto.ui.activePanel': 'governance' }) });
  const app = createOsApp(restored.options);
  await app.mount();
  assert.equal(app.navigation.getActiveId(), 'governance');
  assert.deepEqual(restored.seen.views[0].view.mounts, [{ rootNode: true }], 'root passed through to mount');

  const fresh = bootFixture();
  const app2 = createOsApp(fresh.options);
  await app2.mount();
  assert.equal(app2.navigation.getActiveId(), 'chat');

  const chosen = bootFixture({ initialViewId: 'governance' });
  const app3 = createOsApp(chosen.options);
  await app3.mount();
  assert.equal(app3.navigation.getActiveId(), 'governance');

  const empty = bootFixture({ viewFactories: [] });
  const app4 = createOsApp(empty.options);
  await app4.mount();
  assert.equal(app4.navigation.getActiveId(), null);
});

test('bootstrap: a missing required factory throws a named error at creation', async () => {
  const { createOsApp } = await bootstrapModule;
  const cases = [
    [{ clientFactories: { accessClient: () => ({}) } }, /clientFactories\.m2Client/],
    [{ storeFactories: {} }, /storeFactories\.runtimeStatusStore/],
    [{ storage: undefined }, /storage/],
    [{ makeCid: undefined }, /makeCid/],
    [{ slotId: '' }, /slotId/],
    [{ clientFactories: { m2Client: () => ({}), broken: 42 } }, /clientFactories\.broken/],
    [{ viewFactories: [{ id: 'x' }] }, /viewFactories entry/],
  ];
  for (const [override, pattern] of cases) {
    const f = bootFixture(override);
    assert.throws(() => createOsApp(f.options), (err) => err.name === 'OsAppConfigError' && pattern.test(err.message));
    assert.equal(f.calls.store, 0, 'nothing is constructed before validation passes');
  }
});

test('bootstrap: a boot error rejects mount with the original error after onBootError', async () => {
  const { createOsApp } = await bootstrapModule;
  const boom = new Error('activate failed');
  const reported = [];
  const f = bootFixture({ onBootError: (err) => reported.push(err) });
  f.options.viewFactories = [f.view('chat', { activate() { throw boom; } })];
  const app = createOsApp(f.options);
  await assert.rejects(app.mount(), (err) => err === boom);
  assert.deepEqual(reported, [boom]);

  const silent = bootFixture();
  silent.options.viewFactories = [silent.view('chat', { activate() { return Promise.reject(boom); } })];
  await assert.rejects(createOsApp(silent.options).mount(), (err) => err === boom, 'no swallowing without a hook');

  const unknown = bootFixture({ initialViewId: 'nope' });
  const reported2 = [];
  unknown.options.onBootError = (err) => reported2.push(err.name);
  await assert.rejects(createOsApp(unknown.options).mount(), /initial view not registered/);
  assert.deepEqual(reported2, ['OsAppConfigError']);
});

test('bootstrap: dispose releases navigation, chat session and store once (idempotent)', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = bootFixture();
  const app = createOsApp(f.options);
  await app.mount();
  await app.navigation.navigate('governance');
  const seenStatus = [];
  app.chatSession.subscribe((snap) => seenStatus.push(snap.status));
  app.dispose();
  app.dispose();
  assert.equal(f.store.stops, 1, 'store stopped once');
  assert.deepEqual(f.seen.views.map(({ id, view }) => [id, view.disposals]), [['chat', 1], ['governance', 1]],
    'mounted views disposed once');
  await assert.rejects(app.navigation.navigate('chat'), /disposed/);
  await assert.rejects(app.mount(), /disposed/);
  app.chatSession.clearChat();
  assert.deepEqual(seenStatus, [], 'chat session listeners released');

  const withDispose = bootFixture();
  const store2 = { disposed: 0, stopped: 0, dispose() { this.disposed += 1; }, stopPolling() { this.stopped += 1; } };
  withDispose.options.storeFactories = { runtimeStatusStore: () => store2 };
  createOsApp(withDispose.options).dispose();
  assert.deepEqual([store2.disposed, store2.stopped], [1, 0], 'dispose preferred over stopPolling');
});

// --- final Chat view owner + session arrivals (ESM views/chat/*, import()) ---

const chatViewModules = Promise.all([
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'views', 'chat', 'chat-session.js')).href),
  import(require('node:url').pathToFileURL(path.join(__dirname, '..', 'app', 'navigation.js')).href),
]).then(([view, session, nav]) => ({ ...view, ...session, ...nav }));

// A tree DOM double: real parent/child links, listeners and ownerDocument, so
// the view's own element references are what the assertions read. innerHTML
// stays an opaque string (no parser), as in the suite's other sinks.
function cvNode(doc, tag) {
  const classes = new Set();
  const listeners = new Map();
  return {
    tagName: tag, ownerDocument: doc, id: '', className: '', textContent: '', innerHTML: '',
    value: '', disabled: false, placeholder: '', title: '', selected: false, style: {}, dataset: {},
    attributes: {}, children: [], parentNode: null, scrollTop: 0, scrollHeight: 0, focused: 0,
    classList: {
      toggle(name, on) { if (on) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    get firstChild() { return this.children[0] || null; },
    get lastChild() { return this.children[this.children.length - 1] || null; },
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.children.push(child);
      this.scrollHeight = this.children.length * 100;
      return child;
    },
    removeChild(child) {
      const at = this.children.indexOf(child);
      if (at === -1) throw new Error('removeChild: not a child');
      this.children.splice(at, 1);
      child.parentNode = null;
      return child;
    },
    setAttribute(key, value) { this.attributes[key] = String(value); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (listeners.has(type)) listeners.get(type).delete(fn); },
    listenerCount(type) { return listeners.has(type) ? listeners.get(type).size : 0; },
    dispatch(type, event = {}) { Array.from(listeners.get(type) || []).forEach((fn) => fn(event)); },
    focus() { this.focused += 1; },
  };
}

function cvDom() {
  const doc = {
    createElement(tag) { return cvNode(doc, tag); },
    createElementNS(ns, tag) { return cvNode(doc, tag); },
    createTextNode(text) { const n = cvNode(doc, '#text'); n.textContent = text; return n; },
  };
  return { doc, root: cvNode(doc, 'main') };
}

function cvFind(node, pred, out = []) {
  if (pred(node)) out.push(node);
  node.children.forEach((child) => cvFind(child, pred, out));
  return out;
}

// The text a DOM-built subtree shows (the double keeps textContent per node):
// a node's own text, else its children's, in order.
function cvText(node) {
  if (node.tagName === '#text' || node.children.length === 0) return node.textContent;
  return node.children.map(cvText).join('');
}
const cvByClass = (node, cls) => cvFind(node, (n) => ` ${n.className} `.includes(` ${cls} `));

// Manual clock + interval registry: nothing fires unless the test ticks it.
function cvTimers() {
  let t = 1000000;
  let next = 1;
  const timers = new Map();
  const copied = [];
  return {
    timers, copied,
    platform: {
      setInterval(fn, ms) { const id = next++; timers.set(id, { fn, ms }); return id; },
      clearInterval(id) { timers.delete(id); },
      now: () => t,
      clipboardWrite(text) { copied.push(text); return Promise.resolve(); },
    },
    periods() { return Array.from(timers.values()).map((x) => x.ms).sort((a, b) => a - b); },
    tick(ms) { t += ms; Array.from(timers.values()).filter((x) => x.ms === ms).forEach((x) => x.fn()); },
  };
}

function cvStore(state = 'READY') {
  const listeners = new Set();
  let snap = {
    heavy: { state, activeRuntime: 'vllm', activeProfileId: 'vllm-a', healthChecks: null, lastError: null },
    ollama: { active: false, models: [] },
    profiles: [{ profile_id: 'vllm-a', client_id: 'internal_2', model_id: 'model-a', worker_capable: true }],
  };
  return {
    listeners, subscribes: 0, pokes: 0,
    getSnapshot: () => snap,
    subscribe(fn) { this.subscribes += 1; listeners.add(fn); return () => listeners.delete(fn); },
    pokePoll() { this.pokes += 1; },
    getSelectedProfile: () => null,
    set(next) {
      snap = { ...snap, heavy: { ...snap.heavy, state: next } };
      Array.from(listeners).forEach((fn) => fn(snap));
    },
  };
}

const cvFlush = () => new Promise((resolve) => setImmediate(resolve));

async function chatViewFixture({ storeState = 'READY', storage, runtimeStore, heavyClient } = {}) {
  const mods = await chatViewModules;
  const dom = cvDom();
  const timers = cvTimers();
  const m2 = {
    executes: [], reads: [], readResult: { status: 'pending' },
    execute(message, modelId, options) {
      const d = chatDeferred();
      m2.executes.push({ message, modelId, options, d });
      return d.promise;
    },
    getExecuteResult(cid) { m2.reads.push(cid); return Promise.resolve(m2.readResult); },
  };
  const store_ = storage || bootStorage();
  let n = 0;
  const session = mods.createChatSession({
    heavyClient, currentTrial: () => runtimeStore?.getSnapshot().trial,
    m2Client: m2, storage: store_, slotId: 'internal_2', makeCid: () => `cv-${++n}`, now: timers.platform.now,
  });
  const store = runtimeStore || cvStore(storeState);
  const contractCalls = [];
  const completionContract = (result) => {
    contractCalls.push(result);
    return {
      budgetNotice: result.budget_cut_summary ? { text: 'Output budget reduced: 4096 &rarr; 1024 max tokens' } : null,
      partialOutput: result.partial_content
        ? { marker: 'INCOMPLETE OUTPUT — not an answer', kindLabel: 'cut mid-answer', escapedText: '&lt;frag&gt;' }
        : null,
    };
  };
  const navigations = [];
  const view = mods.createChatView({
    chatSession: session, runtimeStore: store, completionContract,
    navigate: (id) => { navigations.push(id); }, config: {}, platform: timers.platform,
  });
  const byId = (id) => cvFind(dom.root, (x) => x.id === id)[0] || null;
  const bubbles = () => cvFind(dom.root, (x) => /^message /.test(x.className));
  return { ...mods, dom, timers, m2, storage: store_, session, store, view, contractCalls, navigations, byId, bubbles };
}

test('chat session: live and recovered results queue one in-memory arrival each; ack removes it', async () => {
  const f = await chatViewFixture();
  const emitted = [];
  f.session.subscribe((snap) => emitted.push(snap.status));
  f.session.beginSend({ message: 'hi', modelId: 'model-a', runtime: 'vllm' });
  const result = { content: 'hello back', timing: { latency_ms: 1500 } };
  f.m2.executes[0].d.resolve(result);
  await cvFlush();
  const [live] = f.session.getSnapshot().arrivals;
  assert.equal(f.session.getSnapshot().arrivals.length, 1);
  assert.deepEqual([live.correlationId, live.source, live.createdAt], ['cv-1', 'live', 1000000]);
  assert.equal(live.result, result, 'the full result object, not a copy of the text');
  assert.equal(live.entries[0].type, 'message');
  // Storage is untouched by arrivals: same keys, plain text only.
  const stored = JSON.parse(f.storage.getItem('gepetto.chat.unified'));
  assert.deepEqual(Object.keys(stored).sort(), ['messages', 'timestamp']);
  assert.deepEqual(stored.messages.at(-1), { role: 'assistant', content: 'hello back', correlation_id: 'cv-1', kind: 'chat' });
  assert.ok(!JSON.stringify(stored).includes('latency_ms'));
  const before = emitted.length;
  f.session.acknowledgeArrival('cv-1');
  assert.deepEqual(f.session.getSnapshot().arrivals, []);
  assert.equal(emitted.length, before, 'ack is the consumer\'s bookkeeping: no emit');

  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'old-1', ts: 999000 } }) });
  const r = await chatViewFixture({ storage });
  r.m2.readResult = { status: 'completed', created_at: '2026-11-03T10:00:00+00:00', result: { termination: 'completed', final_answer: 'done' } };
  assert.equal(await r.session.resumePending(), 'completed');
  const [recovered] = r.session.getSnapshot().arrivals;
  assert.deepEqual([recovered.correlationId, recovered.source, recovered.createdAt],
    ['old-1', 'recovered', Date.parse('2026-11-03T10:00:00+00:00')]);
  assert.equal(recovered.entries[0].render, 'worker');

  // Error results arrive too (system entries only); duplicates do not.
  r.session.reconcileResult({ correlationId: 'e-1', result: { error: 'Boom', detail: 'x' } });
  assert.deepEqual(r.session.getSnapshot().arrivals.at(-1).entries, [{ type: 'system', text: '❌ Chat request failed.' }]);
  const count = r.session.getSnapshot().arrivals.length;
  r.session.reconcileResult({ correlationId: 'old-1', result: { final_answer: 'again' } });
  assert.equal(r.session.getSnapshot().arrivals.length, count, 'a duplicate settles nothing new');
});

test('chat session: arrivals are capped at 20, oldest dropped', async () => {
  const f = await chatViewFixture();
  for (let i = 1; i <= 25; i += 1) f.session.reconcileResult({ correlationId: `c-${i}`, result: { content: `m${i}` } });
  const arrivals = f.session.getSnapshot().arrivals;
  assert.equal(f.CHAT_ARRIVALS_LIMIT, 20);
  assert.equal(arrivals.length, 20);
  assert.deepEqual([arrivals[0].correlationId, arrivals.at(-1).correlationId], ['c-6', 'c-25']);
  assert.equal(f.session.getSnapshot().messages.length, 25, 'history is not capped by arrivals');
});

test('chat view: mount builds today\'s markup once; New Chat is a listener, not an inline onclick', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.mount(f.dom.root);
  assert.equal(f.dom.root.children.length, 1, 'mounted once');
  const ids = cvFind(f.dom.root, (x) => x.id).map((x) => x.id);
  // X-3b identity bar: the runtime badge now leads the model meta, before the status text.
  assert.deepEqual(ids, ['chat-panel', 'chat-view-container', 'chat-view', 'chat-status-bar', 'chat-identity',
    'chat-status-lamp', 'chat-runtime-badge', 'chat-status-text', 'chat-new-chat', 'chat-system-messages',
    'chat-messages', 'chat-input', 'chat-max-tokens', 'chat-send']);
  assert.equal(f.byId('chat-status-bar').className, 'status-bar');
  assert.equal(f.byId('chat-status-text').textContent, 'Start a runtime in RuntimeLaunch');
  assert.equal(f.byId('chat-new-chat').textContent, 'New Chat');
  assert.equal(f.byId('chat-new-chat').attributes.onclick, undefined);
  assert.equal(f.byId('chat-input').placeholder, 'Start a runtime first...');
  assert.deepEqual([f.byId('chat-input').disabled, f.byId('chat-send').disabled], [true, true]);
  assert.deepEqual(f.byId('chat-input').attributes, { rows: '3', 'aria-label': 'Chat message input' });
  assert.deepEqual(f.byId('chat-max-tokens').children.map((o) => [o.value, o.textContent]),
    [['', 'Profile default'], ['2048', '2k'], ['4096', '4k'], ['8192', '8k'], ['16384', '16k']]);
  assert.equal(cvFind(f.dom.root, (x) => x.className === 'os-empty')[0].children[0].textContent,
    'Start a runtime in RuntimeLaunch to begin chatting');
  assert.equal(f.store.subscribes, 0, 'mount subscribes to nothing');
  assert.equal(f.timers.timers.size, 0);
});

test('chat view: activate paints from both owners; re-activate keeps the draft with one subscription', async () => {
  const f = await chatViewFixture();
  const { createNavigationController } = f;
  const nav = createNavigationController({ views: [{ id: 'chat', view: f.view, root: f.dom.root }, { id: 'other', view: { activate() {} } }] });
  await nav.navigate('chat');
  assert.equal(f.byId('chat-status-text').textContent, 'model-a', 'X-3b: the model meta (the pill says Ready)');
  assert.equal(f.byId('chat-input').disabled, false);
  assert.equal(f.byId('chat-max-tokens').style.display, '', 'worker-capable profile shows the budget selector');
  assert.equal(f.store.pokes, 1, 'one poke per activation, as today');
  f.byId('chat-input').value = 'half-typed';
  f.byId('chat-messages').scrollTop = 42;
  await nav.navigate('other');
  assert.equal(f.store.listeners.size, 0, 'store unsubscribed on deactivate');
  f.store.set('STOPPED');
  assert.equal(f.byId('chat-status-text').textContent, 'model-a', 'inactive view does not repaint');
  f.byId('chat-messages').scrollTop = 0;
  f.store.set('READY');
  await nav.navigate('chat');
  f.view.activate({ isCurrent: () => true });   // idempotent
  assert.equal(f.byId('chat-input').value, 'half-typed');
  assert.equal(f.byId('chat-messages').scrollTop, 42, 'scroll restored');
  assert.equal(f.store.listeners.size, 1);
  assert.equal(f.store.subscribes, 2, 'one subscribe per activation');
  assert.equal(f.dom.root.children.length, 1, 'never re-mounted');
});

test('chat view: a late activation (isCurrent false) subscribes to nothing and paints nothing', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => false });
  assert.equal(f.store.subscribes, 0);
  assert.equal(f.store.pokes, 0);
  assert.equal(f.byId('chat-status-text').textContent, 'Start a runtime in RuntimeLaunch');
  assert.equal(f.byId('chat-input').disabled, true);
  f.session.reconcileResult({ correlationId: 'x-1', result: { content: 'late' } });
  assert.equal(f.bubbles().length, 0);
  assert.equal(f.session.getSnapshot().arrivals.length, 1, 'not acknowledged by a view that is not current');
  f.view.deactivate();   // safe without a finished activation
  assert.equal(f.timers.timers.size, 0);
});

test('chat view: send goes to the session once; Enter sends, Shift+Enter does not; composer gated', async () => {
  const f = await chatViewFixture({ storeState: 'STARTING' });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const input = f.byId('chat-input');
  assert.deepEqual([input.disabled, f.byId('chat-send').disabled], [true, true], 'not READY');
  assert.equal(f.byId('chat-status-text').classList.contains('clickable'), true);
  f.byId('chat-status-text').dispatch('click');
  assert.deepEqual(f.navigations, ['runtime-launch']);
  input.value = 'too early';
  await f.byId('chat-send').dispatch('click');
  assert.equal(f.m2.executes.length, 0);
  assert.ok(cvFind(f.dom.root, (x) => x.className === 'system-message-content')
    .some((x) => x.textContent === '⚠️ No runtime ready. Start one in RuntimeLaunch.'));

  f.store.set('READY');
  assert.equal(input.disabled, false);
  input.value = 'line';
  let prevented = 0;
  input.dispatch('keydown', { key: 'Enter', shiftKey: true, preventDefault() { prevented += 1; } });
  assert.equal(f.m2.executes.length, 0);
  input.dispatch('keydown', { key: 'Enter', shiftKey: false, preventDefault() { prevented += 1; } });
  input.dispatch('keydown', { key: 'Enter', shiftKey: false, preventDefault() { prevented += 1; } });
  await cvFlush();
  assert.equal(prevented, 2);
  assert.equal(f.m2.executes.length, 1, 'exactly one execute');
  assert.deepEqual([f.m2.executes[0].message, f.m2.executes[0].modelId, f.m2.executes[0].options.runtime,
    f.m2.executes[0].options.maxTokens], ['line', 'model-a', 'vllm', null]);
  assert.equal(input.value, '', 'draft consumed by the accepted send');
  assert.deepEqual([input.disabled, f.byId('chat-send').disabled], [true, true], 'pending gates the composer');
  assert.ok(f.byId('chat-loading-message'), 'worker spinner');
  f.m2.executes[0].d.resolve({ content: 'ok', timing: { latency_ms: 2500 } });
  await cvFlush();
  assert.equal(input.disabled, false);
  assert.equal(input.focused, 1, 'focus returns once the send settles');
  assert.equal(f.byId('chat-loading-message'), null);
  const reply = f.bubbles().at(-1);
  assert.equal(reply.className, 'message assistant os-message os-message-panel');
  const body = cvByClass(reply, 'message-content')[0];
  assert.deepEqual([body.className, cvText(body)], ['message-content os-message-body os-prose', 'ok']);
  assert.match(cvByClass(reply, 'telemetry')[0].innerHTML, /Time<\/span> 2\.5s/);
  assert.deepEqual(f.session.getSnapshot().arrivals, [], 'rendered arrival acknowledged');
});

test('chat view: a worker arrival renders the injected notice and partial output, once', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'do it';
  await f.byId('chat-send').dispatch('click');
  const result = {
    termination: 'finish_length', final_answer: null, error: 'cut',
    budget_cut_summary: { requested_max_tokens: 4096, effective_max_tokens: 1024 },
    partial_content: '<frag>', diagnostics: { total_turns: 2, total_tool_calls: 1, tool_call_log: [{ tool_name: 'read', arguments: {} }] },
  };
  f.m2.executes[0].d.resolve(result);
  await cvFlush();
  const workers = f.bubbles().filter((b) => b.className === 'message assistant worker-result os-message os-message-panel');
  assert.equal(workers.length, 1);
  const html = workers[0].innerHTML;
  assert.match(html, /Os Worker/);
  assert.match(html, /<div class="worker-error os-callout" data-status="degraded">Output budget reduced: 4096 &rarr; 1024 max tokens<\/div>/);
  assert.match(html, /INCOMPLETE OUTPUT — not an answer · cut mid-answer/);
  assert.match(html, /&lt;frag&gt;/);
  assert.match(html, /Worker could not complete the task/);
  assert.match(html, /Tool calls \(1\)/);
  assert.deepEqual(f.contractCalls, [result], 'completionContract called once with the full result');
  assert.equal(f.session.getSnapshot().messages.at(-1).content, '(no answer)');
  // Another session emit renders nothing again.
  f.session.beginSend({ message: '' });
  assert.equal(f.bubbles().filter((b) => /worker-result/.test(b.className)).length, 1);
  // Copy writes through the platform port and resets on the 1.5 s timer.
  const copy = workers[0].children[0].children[0];
  copy.dispatch('click');
  await cvFlush();
  assert.deepEqual([f.timers.copied, copy.textContent], [['cut'], 'Copied!']);
  f.timers.tick(1500);
  assert.equal(copy.textContent, 'Copy');
});

test('chat view: an arrival that settles while inactive renders on the next activate; reload is plain', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'slow job';
  await f.byId('chat-send').dispatch('click');
  f.view.deactivate();
  f.m2.executes[0].d.resolve({ termination: 'completed', final_answer: 'finished', budget_cut_summary: {} });
  await cvFlush();
  assert.equal(f.bubbles().filter((b) => /worker-result/.test(b.className)).length, 0, 'nothing painted while inactive');
  assert.equal(f.session.getSnapshot().arrivals.length, 1, 'kept for the view');
  f.view.activate({ isCurrent: () => true });
  const worker = f.bubbles().filter((b) => /worker-result/.test(b.className));
  assert.equal(worker.length, 1);
  assert.match(worker[0].innerHTML, /Output budget reduced/);
  assert.equal(f.byId('chat-loading-message'), null);
  assert.deepEqual(f.session.getSnapshot().arrivals, []);

  const reload = await chatViewFixture({ storage: f.storage });
  reload.view.mount(reload.dom.root);
  reload.view.activate({ isCurrent: () => true });
  assert.deepEqual(reload.bubbles().map((b) => b.className), ['message user os-message', 'message assistant worker-result os-message os-message-panel']);
  assert.doesNotMatch(reload.bubbles()[1].innerHTML, /Os Worker/, 'reload renders stored text only');
  assert.equal(reload.contractCalls.length, 0);
});

test('chat view: New Chat clears the thread through the session and keeps the pending send', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'keep going';
  await f.byId('chat-send').dispatch('click');
  f.byId('chat-new-chat').dispatch('click');
  assert.deepEqual(f.session.getSnapshot().messages, []);
  assert.equal(f.session.getSnapshot().pending.correlation_id, 'cv-1');
  assert.ok(f.byId('chat-loading-message'), 'indicator survives the repaint');
  assert.equal(f.bubbles().filter((b) => b.id !== 'chat-loading-message').length, 0);
  f.m2.executes[0].d.resolve({ content: 'late answer' });
  await cvFlush();
  assert.deepEqual(f.bubbles().map((b) => b.className), ['message assistant os-message os-message-panel']);
  assert.equal(f.session.getSnapshot().pending, null);
});

test('chat view: the resume driver reads every 2 s while pending and stops when it clears', async () => {
  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'p-1', ts: 990000 } }) });
  const f = await chatViewFixture({ storage });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  assert.deepEqual(f.m2.reads, ['p-1'], 'one immediate read on activate');
  assert.deepEqual(f.timers.periods(), [1000, 2000], 'elapsed counter + resume driver');
  assert.equal(f.byId('worker-elapsed').textContent, '[0s]');
  f.timers.tick(1000);
  assert.equal(f.byId('worker-elapsed').textContent, '[11s]', 'counts from the pending createdAt');
  assert.equal(f.byId('chat-input').disabled, true);
  f.timers.tick(2000);
  await cvFlush();
  assert.deepEqual(f.m2.reads, ['p-1', 'p-1']);
  f.view.deactivate();
  assert.equal(f.timers.timers.size, 0, 'deactivate stops both');
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  assert.deepEqual(f.timers.periods(), [1000, 2000]);
  f.m2.readResult = { status: 'completed', result: { content: 'recovered answer' } };
  f.timers.tick(2000);
  await cvFlush();
  assert.equal(f.session.getSnapshot().pending, null);
  assert.equal(f.timers.timers.size, 0, 'driver and counter stop once pending clears');
  assert.equal(cvText(cvByClass(f.bubbles().at(-1), 'message-content')[0]), 'recovered answer');
  assert.equal(f.byId('chat-input').disabled, false);
  assert.equal(f.m2.executes.length, 0, 'the view never executes');
});

test('chat view: dispose stops every timer and releases DOM, store and session', async () => {
  const storage = bootStorage({ 'gepetto.chat.pending': JSON.stringify({ internal_2: { correlation_id: 'p-2', ts: 999000 } }) });
  const f = await chatViewFixture({ storage });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  await cvFlush();
  f.session.reconcileResult({ correlationId: 'other', result: { content: 'x' } });
  cvByClass(f.bubbles().find((b) => b.id !== 'chat-loading-message'), 'copy-btn')[0].dispatch('click');
  await cvFlush();
  assert.ok(f.timers.timers.size >= 3, 'driver, counter and copy reset armed');
  const send = f.byId('chat-send');
  f.view.dispose();
  f.view.dispose();
  assert.equal(f.timers.timers.size, 0);
  assert.equal(f.store.listeners.size, 0);
  assert.equal(f.dom.root.children.length, 0);
  assert.equal(send.listenerCount('click'), 0);
  f.session.clearChat();
  f.view.activate({ isCurrent: () => true });
  assert.equal(f.store.subscribes, 1, 'a disposed view never re-subscribes');
});

// --- BL-185 AP-4c-1: import smoke, one per converted module ------------------
// Each module is imported as native ESM and used while every browser global it
// once read is POISONED: a module that still read window.OS_ORGANISM_CONFIG,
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
    window: { OS_ORGANISM_CONFIG: SMOKE_POISON_CONFIG },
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

test('BL202 AP-4a: Router release read uses only the paired base and forwards request controls and JSON', async () => {
  const { RouterClient } = await smokeImport('../services/router-client.js');
  const signal = new AbortController().signal;
  const cases = [
    [new RouterClient(), undefined, { kind: 'development', tag: null, rehearsal: null }],
    [new RouterClient({ config: { clientId: 'c', services: { router: { primary: { baseUrl: '/router' } } } } }),
      { signal }, { kind: 'release', tag: 'v1.8.0', rehearsal: true }],
  ];
  for (const [client, options, payload] of cases) {
    const calls = [];
    await withFetch(async (url, init) => {
      calls.push([url, init]);
      return { ok: true, json: async () => payload };
    }, async () => {
      assert.equal(calls.length, 0, 'construction makes no automatic request');
      assert.equal(await client.getOsRelease(options), payload, 'successful JSON is returned unchanged');
    });
    assert.deepEqual(calls, [['/router/api/release', {
      method: 'GET', headers: { 'Content-Type': 'application/json', 'X-Client-Id': client.clientId },
      cache: 'no-store', redirect: 'error', signal: options?.signal,
    }]]);
  }
  // Payload validation belongs to the future shell owner, not the transport.
  const unvalidated = { legacy: 'not a D3 payload' };
  await withFetch(async () => ({ ok: true, json: async () => unvalidated }), async () => {
    assert.equal(await new RouterClient().getOsRelease(), unvalidated);
  });
});

test('BL202 AP-4a: ineligible Router bases never fetch identity and retain other configured-base methods', async () => {
  const { RouterClient } = await smokeImport('../services/router-client.js');
  await withFetch(() => { assert.fail('ineligible identity read reached fetch'); }, async () => {
    for (const baseUrl of ['https://foreign.example/router', '//foreign.example/router', '/router/',
      '/Router', '/other', ' /router', '/router?x=1', '/router#x', 42]) {
      const client = new RouterClient({ config: { services: { router: { primary: { baseUrl } } } } });
      assert.deepEqual(await client.getOsRelease({ signal: new AbortController().signal }),
        { kind: 'unknown', tag: null, rehearsal: null });
    }
    const client = new RouterClient();
    client.baseUrl = '';
    assert.deepEqual(await client.getOsRelease(), { kind: 'unknown', tag: null, rehearsal: null });
  });
  const client = new RouterClient({ config: { services: { router: { primary: { baseUrl: '/other' } } } } });
  const calls = [];
  await withFetch(async (url) => {
    calls.push(url);
    return { ok: true, json: async () => ({ status: 'healthy' }) };
  }, async () => {
    assert.deepEqual(await client.health(), { status: 'healthy' });
    assert.deepEqual(await client.listModels(), { status: 'healthy' });
  });
  assert.deepEqual(calls, ['/other/api/health', '/other/api/models']);
  assert.deepEqual(client.getRouterInfo(), { name: 'Router', contract: 'vnext' });
});

test('BL202 AP-4a: Router release HTTP, network, JSON and abort failures reject without retries', async () => {
  const { RouterClient } = await smokeImport('../services/router-client.js');
  const client = new RouterClient();
  let calls = 0;
  await withFetch(async () => {
    calls += 1;
    return { ok: false, status: 404, json: () => assert.fail('failed HTTP response was parsed') };
  }, () => assert.rejects(client.getOsRelease(), /HTTP 404/));
  const network = new TypeError('network unavailable');
  const parsing = new SyntaxError('invalid JSON');
  const abort = new DOMException('cancelled', 'AbortError');
  const controller = new AbortController();
  controller.abort();
  for (const [failure, response, signal] of [
    [network, null, undefined], [parsing, { ok: true, json: async () => { throw parsing; } }, undefined],
    [abort, null, controller.signal],
  ]) {
    await withFetch(async (_url, init) => {
      calls += 1;
      assert.equal(init.signal, signal);
      if (response) return response;
      throw failure;
    }, () => assert.rejects(client.getOsRelease({ signal }), (error) => error === failure));
  }
  assert.equal(calls, 4, 'one fetch per explicit call, no retries');
});

test('AP-4c-1 smoke: access-client exports its client and errors and requires config as before', async () => {
  const mod = await smokeImport('../services/access-client.js');
  const { OsApiClient } = await smokeImport('../services/api-client.js');
  assert.deepEqual(Object.keys(mod), ['AccessClient', 'PendingOperationError', 'WorkspaceRootError']);
  for (const name of Object.keys(mod)) assertNoGlobal(name);
  await withPoisonedGlobals(async () => {
    assert.throws(() => new mod.AccessClient(), TypeError, 'no config still throws, and the window one is not read');
    const client = new mod.AccessClient({ config: { clientId: 'c', services: { access: { baseUrl: '/a' } } } });
    assert.ok(client instanceof OsApiClient, 'extends the imported base');
    assert.deepEqual([client.baseUrl, client.clientId], ['/a', 'c']);
    const urls = [];
    await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ status: 'success', pending_requests: [] }) };
    }, () => client.listPending(5));
    assert.deepEqual(urls, ['/a/ops/pending?limit=5']);
    const workspace = new mod.WorkspaceRootError({ status: 400, error: 'workspace_root_not_found', message: 'm' });
    assert.deepEqual([workspace.name, workspace.status, workspace.error, workspace.message],
      ['WorkspaceRootError', 400, 'workspace_root_not_found', 'm']);
    const pending = new mod.PendingOperationError({ status: 409, body: { outcome: 'x' } });
    assert.deepEqual([pending.name, pending.message, pending.body], ['PendingOperationError', 'HTTP 409', { outcome: 'x' }]);
  });
});

test('AP-4c-1 smoke: m2-client takes config as an option and keeps its defaults', async () => {
  const mod = await smokeImport('../services/m2-client.js');
  const { OsApiClient } = await smokeImport('../services/api-client.js');
  assert.deepEqual(Object.keys(mod), ['M2Client']);
  assertNoGlobal('M2Client');
  await withPoisonedGlobals(() => {
    const plain = new mod.M2Client();
    assert.ok(plain instanceof OsApiClient, 'extends the imported base');
    assert.deepEqual([plain.baseUrl, plain.clientId], ['/m2', 'gepetto_ui'], 'window.OS_ORGANISM_CONFIG was read');
    const set = new mod.M2Client({ config: { clientId: 'c', services: { m2: { baseUrl: '/m' } } } });
    assert.deepEqual([set.baseUrl, set.clientId], ['/m', 'c']);
    assert.match(set._generateCorrelationId(), /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });
});

test('AP-4c-1 smoke: service-registry reads config only from its argument', async () => {
  const mod = await smokeImport('../services/service-registry.js');
  assert.deepEqual(Object.keys(mod), ['ServiceRegistry']);
  assertNoGlobal('ServiceRegistry');
  await withPoisonedGlobals(async () => {
    const config = {
      clientId: 'c',
      services: { router: { baseUrl: '/rb', primary: { baseUrl: '/r' } }, access: { baseUrl: '/a' } },
    };
    assert.equal(mod.ServiceRegistry.getRouterBaseUrl({ config }), '/rb');
    assert.equal(mod.ServiceRegistry.getAccessBaseUrl({ config }), '/a');
    assert.throws(() => mod.ServiceRegistry.getRouterBaseUrl(), TypeError, 'the window config was read');
    assert.throws(() => mod.ServiceRegistry.getAccessBaseUrl(), TypeError, 'the window config was read');
    const urls = [];
    await withFetch(async (url) => {
      urls.push(url);
      return { ok: true, json: async () => ({ status: 'healthy' }) };
    }, async () => {
      assert.deepEqual(await mod.ServiceRegistry.routerHealth({ config }), { status: 'healthy' });
      assert.deepEqual(await mod.ServiceRegistry.accessHealth({ config }), { status: 'healthy' });
    });
    assert.deepEqual(urls, ['/r/api/health', '/a/health']);
  });
});

// --- BL-185 AP-4c-2: factories + entry, the served ESM graph -----------------
// The real modules, booted into the suite's tree DOM double (cvNode) with a
// fake host: its timers are recorded, never fired; its fetch answers by route.
const apUrl = (rel) => require('node:url').pathToFileURL(path.join(__dirname, '..', rel)).href;
const factoriesModule = import(apUrl('app/factories.js'));
const entryModule = import(apUrl('app/entry.js'));
const BOOT_CONFIG = Object.freeze({
  clientId: 'internal_0',
  uiBuild: 'build-1',
  services: { router: { primary: { baseUrl: '/router' } }, access: { baseUrl: '/access' }, m2: { baseUrl: '/m2' } },
});
const settle = async () => { for (let i = 0; i < 25; i += 1) await cvFlush(); };

function entryHost({ config = BOOT_CONFIG, storage } = {}) {
  const { doc } = cvDom();
  const body = cvNode(doc, 'body');
  const tabs = cvNode(doc, 'div');
  tabs.id = 'service-tabs';
  const content = cvNode(doc, 'div');
  content.id = 'service-content';
  body.appendChild(tabs);
  body.appendChild(content);
  const docListeners = new Map();
  Object.assign(doc, {
    body,
    visibilityState: 'visible',
    getElementById: (id) => cvFind(body, (n) => n.id === id)[0] || null,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (docListeners.has(type)) docListeners.get(type).delete(fn); },
  });
  let nextId = 1;
  const host = {
    document: doc,
    OS_ORGANISM_CONFIG: config,
    localStorage: storage || bootStorage(),
    console: { log() {}, warn() {}, error() {} },
    navigator: {},
    confirm: () => false,
    intervals: new Map(),
    cleared: [],
    fetched: [],
    tabs,
    content,
    docListeners,
    configBody: 'window.OS_ORGANISM_CONFIG = { uiBuild: "build-1" };',
    routes: {
      '/access/health': [200, { status: 'healthy', service: 'Os Access Service' }],
      '/access/ops/clients': [200, { clients: [{ client_id: 'internal_2', display_name: 'Spark' }] }],
      '/router/api/profiles': [200, []],
      '/router/api/profiles/token': [200, { token: '' }],
      '/router/api/heavy/status': [200, { state: 'STOPPED' }],
      '/router/api/ollama/status': [200, { active: false }],
    },
    setInterval(fn, ms) { const id = nextId++; host.intervals.set(id, { fn, ms }); return id; },
    clearInterval(id) { host.cleared.push(id); host.intervals.delete(id); },
    setTimeout() { return nextId++; },
    clearTimeout() {},
    async fetch(url, init = {}) {
      const u = String(url);
      host.fetched.push([init.method || 'GET', u]);
      if (u.startsWith('config.js')) return { ok: true, status: 200, text: async () => host.configBody };
      const route = Object.keys(host.routes).find((prefix) => u === prefix || u.startsWith(`${prefix}?`));
      const [status, json] = route ? host.routes[route] : [200, {}];
      return { ok: status >= 200 && status < 300, status, headers: { get: () => null }, json: async () => json };
    },
    setVisible(visible) {
      doc.visibilityState = visible ? 'visible' : 'hidden';
      Array.from(docListeners.get('visibilitychange') || []).forEach((fn) => fn());
    },
  };
  return host;
}

test('AP-4c-2 factories: one instance per client, one store, built over those same clients', async () => {
  const { createOsApp } = await bootstrapModule;
  const f = await factoriesModule;
  const { RuntimeStatusStore } = await import(apUrl('services/runtime-status-store.js'));
  const host = entryHost();
  const counts = {};
  const clientFactories = Object.fromEntries(Object.entries(f.createClientFactories()).map(([name, make]) => [
    name, (ctx) => { counts[name] = (counts[name] || 0) + 1; return make(ctx); },
  ]));
  const real = f.createStoreFactories({ storage: host.localStorage, isVisible: () => true, timers: host });
  let storeBuilds = 0;
  const app = createOsApp({
    root: host.content, config: BOOT_CONFIG, storage: host.localStorage, clientFactories,
    storeFactories: { runtimeStatusStore: (ctx) => { storeBuilds += 1; return real.runtimeStatusStore(ctx); } },
    makeCid: () => 'cid', slotId: f.CHAT_SLOT_ID,
  });
  assert.deepEqual(counts, { m2Client: 1, routerClient: 1, heavyClient: 1, runtimeClient: 1, accessClient: 1 });
  assert.equal(storeBuilds, 1);
  assert.ok(app.runtimeStore instanceof RuntimeStatusStore);
  assert.equal(app.runtimeStore._runtimeClient, app.services.runtimeClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._heavyClient, app.services.heavyClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._accessClient, app.services.accessClient, 'the store built a client of its own');
  assert.equal(app.runtimeStore._storage, host.localStorage);
  assert.equal(app.runtimeStore._timers, host);
  for (const client of Object.values(app.services)) assert.equal(client.clientId, 'internal_0', 'one shared config');
  assert.deepEqual([app.services.accessClient.baseUrl, app.services.m2Client.baseUrl, app.services.heavyClient.baseUrl],
    ['/access', '/m2', '/router']);
  app.dispose();
});

test('AP-4c-2 entry: boot renders the shell, mounts Chat and starts the one store exactly once; dispose stops it', async () => {
  const { bootWorkbench } = await entryModule;
  const f = await factoriesModule;
  const host = entryHost();
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    assert.ok(booted, 'boot returned the app');
    const { app } = booted;
    const calls = { hydrate: 0, startPolling: 0 };
    for (const name of Object.keys(calls)) {
      const original = app.runtimeStore[name].bind(app.runtimeStore);
      app.runtimeStore[name] = (...args) => { calls[name] += 1; return original(...args); };
    }
    await booted.ready;
    await settle();

    // X-3a: Home is the rail's first item; this host has no sessionStorage, so the
    // E25 rule cannot tell a new start and restores the last view (Chat) as before.
    assert.deepEqual(host.tabs.children.map((t) => t.attributes['data-panel-id']), ['home', 'chat', 'governance', 'runtime-launch', 'guards']);
    assert.deepEqual(host.tabs.children.map((t) => {
      const [label] = cvByClass(t, 'os-rail-label');
      assert.equal(label.attributes['aria-hidden'], 'true', 'captions do not rename the button');
      assert.equal(t.tagName, 'button');
      assert.equal(t.attributes['aria-label'], label.children[0].textContent);
      assert.equal(t.title, label.children[0].textContent);
      return label.children.map((line) => line.textContent);
    }), [['Home', 'The Organism'], ['Chat', 'Ergon Cheir'], ['Governance', 'Melissokómos'],
      ['Runtime Launcher', 'Ergon Cheir'], ['Observer Guards', 'Epóptis']], 'approved two-line rail labels');
    const wrappers = host.content.children.filter((c) => c.className === 'panel-wrapper');
    assert.deepEqual(wrappers.map((w) => w.style.display), ['none', '', 'none', 'none', 'none'], 'only the active view shows');
    assert.ok(host.tabs.children[1].classList.contains('active'));
    assert.ok(wrappers[1].children.length > 0, 'the Chat view mounted into its wrapper');
    assert.equal(wrappers[0].children.length + wrappers[2].children.length + wrappers[3].children.length
      + wrappers[4].children.length, 0, 'nothing else mounted');

    assert.deepEqual(calls, { hydrate: 1, startPolling: 1 });
    const loops = Array.from(host.intervals.entries()).filter(([, t]) => t.ms === f.STORE_POLL_MS);
    assert.equal(loops.length, 1, 'one 2 s status loop');
    assert.equal(app.runtimeStore._pollTimer, loops[0][0]);
    assert.equal(f.startRuntimeStore(app.runtimeStore).started, false, 'a second start is refused');
    await settle();
    assert.deepEqual(calls, { hydrate: 1, startPolling: 1 });

    booted.dispose();
    assert.ok(host.cleared.includes(loops[0][0]), 'the loop was cleared');
    assert.equal(app.runtimeStore._pollTimer, null);
    await settle();
  });
});

test('AP-4c-2 canSend follows the store snapshot READY predicate', async () => {
  const f = await factoriesModule;
  assert.equal(f.isChatReady(null), false);
  assert.equal(f.isChatReady({ heavy: { state: 'READY' }, ollama: { active: false } }), true);
  assert.equal(f.isChatReady({ heavy: { state: 'STARTING' }, ollama: { active: true } }), false, 'an active Heavy lane decides');
  assert.equal(f.isChatReady({ heavy: { state: 'STOPPED' }, ollama: { active: true } }), true);
  assert.equal(f.isChatReady({ heavy: { state: 'UNKNOWN' }, ollama: { active: false } }), false);

  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const { app } = booted;
    const command = { message: 'hi', modelId: 'model-a', runtime: 'vllm' };
    assert.equal(await app.chatSession.beginSend(command), 'blocked');
    assert.equal(app.chatSession.getSnapshot().reason, 'not_ready');
    assert.equal(host.fetched.filter(([m, u]) => m === 'POST' && u === '/m2/execute').length, 0);
    app.runtimeStore._heavy = { ...app.runtimeStore._heavy, state: 'READY' };
    host.routes['/m2/execute'] = [200, { content: 'ok' }];
    assert.notEqual(await app.chatSession.beginSend(command), 'blocked');
    assert.equal(host.fetched.filter(([m, u]) => m === 'POST' && u === '/m2/execute').length, 1);
    booted.dispose();
    await settle();
  });
});

test('AP-4c-2 entry: a missing config or a refused factory shows a visible boot-failure line', async () => {
  const { bootWorkbench, BOOT_FAILED_TEXT } = await entryModule;
  const none = entryHost({ config: null });
  assert.equal(bootWorkbench({ host: none }), null);
  const line = none.content.children.find((c) => c.className === 'boot-error feedback-error');
  assert.ok(line, 'no failure line');
  assert.equal(line.attributes.role, 'alert');
  assert.ok(line.textContent.startsWith(`${BOOT_FAILED_TEXT}: config.js not loaded.`), line.textContent);
  assert.equal(none.tabs.children.length, 0, 'no shell without a config');

  const broken = entryHost({ config: { clientId: 'x', uiBuild: 'b' } });   // no services: AccessClient refuses
  await withFetch((url, init) => broken.fetch(url, init), async () => {
    assert.equal(bootWorkbench({ host: broken }), null);
  });
  const refused = broken.content.children.find((c) => c.className === 'boot-error feedback-error');
  assert.ok(refused, 'the factory refusal is not on the page');
  assert.match(refused.textContent, /could not start: .*access/);
});

test('AP-4c-2 entry: the build marker is read as text, latched, silent on failure, and shown page-wide', async () => {
  const { createBuildMarkerCheck, bootWorkbench, BUILD_STALE_TEXT } = await entryModule;
  let body = 'uiBuild: "b1"';
  let fetches = 0;
  let stale = 0;
  const check = createBuildMarkerCheck({
    running: 'b1',
    fetchText: async () => { fetches += 1; if (body instanceof Error) throw body; return body; },
    onStale: () => { stale += 1; },
  });
  assert.equal(await check(), false);
  body = new Error('offline');
  assert.equal(await check(), false, 'a failed fetch says nothing');
  body = 'no marker here';
  assert.equal(await check(), false, 'an older config.js says nothing');
  body = "uiBuild: 'b2'";
  assert.equal(await check(), true);
  assert.equal(stale, 1);
  const before = fetches;
  body = 'uiBuild: "b1"';
  assert.equal(await check(), true, 'latched');
  assert.equal(fetches, before, 'no re-check once stale');
  assert.equal(await createBuildMarkerCheck({ running: '', fetchText: async () => 'uiBuild: "x"', onStale() {} })(), false);

  const host = entryHost();
  const notices = () => host.content.children.filter((c) => c.className === 'rtl-build-notice');
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    host.setVisible(true);
    await settle();
    assert.equal(notices().length, 0, 'the same build: nothing');
    assert.ok(host.fetched.some(([, u]) => u.startsWith('config.js?_=')), 'config.js was not re-fetched');
    host.configBody = 'window.OS_ORGANISM_CONFIG = { uiBuild: "build-2" };';
    host.setVisible(false);
    await settle();
    assert.equal(notices().length, 0, 'a hidden tab does not check');
    host.setVisible(true);
    await settle();
    assert.deepEqual(notices().map((n) => n.textContent), [BUILD_STALE_TEXT]);
    host.setVisible(true);
    await settle();
    assert.equal(notices().length, 1, 'shown once');
    booted.dispose();
    assert.equal((host.docListeners.get('visibilitychange') || new Set()).size, 0, 'dispose unregisters');
    await settle();
  });
});

test('AP-4c-2 session approve/deny errors carry the HTTP status (F185-18)', async () => {
  const { AccessClient } = await import(apUrl('services/access-client.js'));
  const client = new AccessClient({ config: BOOT_CONFIG });
  await withFetch(async (url) => ({
    ok: false, status: String(url).endsWith('/approve') ? 403 : 404,
    json: async () => ({ status: 'denied', error: 'nope' }),
  }), async () => {
    await assert.rejects(client.approveSessionRequest({ target_client_id: 'c' }),
      (e) => e.status === 403 && e.message === 'nope');
    await assert.rejects(client.denySessionRequest({ target_client_id: 'c' }),
      (e) => e.status === 404 && e.message === 'nope');
  });
});

test('AP-4c-2 index.html boots one module after config.js; the legacy entry is gone', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.deepEqual(html.match(/<script[^>]*>/g), ['<script src="config.js">', '<script type="module" src="js/app/entry.js">']);
  assert.ok(!/\son[a-z]+\s*=/i.test(html), 'an inline handler');
  // F185-37 (X-1): the shell's ids; router-status / access-status are the System popover's row
  // icons and pending-badge the bell's count, all painted by the status summary.
  for (const id of ['os-shell', 'system-trigger', 'system-popover', 'router-status', 'access-status',
    'actions-trigger', 'actions-popover', 'pending-badge', 'os-rail', 'service-tabs', 'service-content']) {
    assert.ok(html.includes(`id="${id}"`), id);
  }
  for (const css of ['css/base.css', 'css/chat.css', 'css/runtime-launch.css', 'css/governance.css']) {
    assert.ok(html.includes(`href="${css}?v=`), css);
  }
  for (const gone of ['js/main.js', 'js/service-hub.js']) {
    assert.ok(!fs.existsSync(path.join(ui, gone)), `${gone} is still there`);
  }
});

// --- BL-185 AP-5a: app-owned status summary ---------------------------------
// The real module over a fake store, Access client, manual timers and the
// suite's tree DOM double; nothing fires unless the test ticks it.
const statusSummaryModule = import(apUrl('app/status-summary.js'));

function ssHeader(doc = cvDom().doc) {
  const header = cvNode(doc, 'header');
  const right = cvNode(doc, 'div');
  header.appendChild(right);
  const add = (id, className) => {
    const n = cvNode(doc, 'span');
    n.id = id;
    n.className = className;
    right.appendChild(n);
    return n;
  };
  const router = add('router-status', 'status-dot loading');
  const access = add('access-status', 'status-dot loading');
  const badge = add('pending-badge', 'pending-badge');
  badge.textContent = '0';
  badge.style.display = 'none';
  header.querySelector = (sel) => cvFind(header, (n) => `#${n.id}` === sel)[0] || null;
  return { header, router, access, badge };
}

function ssStore(snapshot) {
  const listeners = new Set();
  let snap = snapshot;
  return {
    listeners,
    getSnapshot: () => snap,
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    set(next) { snap = { ...snap, ...next }; Array.from(listeners).forEach((fn) => fn(snap)); },
  };
}

const ssWrites = (n, count = n) => ({
  status: 'success', count, pending_requests: Array.from({ length: n }, (_, i) => ({ request_id: `w${i}` })),
});
const ssSessions = (n) => ({ requests: Array.from({ length: n }, (_, i) => ({ request_id: `s${i}` })) });

function ssAccess() {
  const a = {
    healthCalls: 0, lists: [], sessionCalls: 0,
    healthResult: () => Promise.resolve({ status: 'healthy', service: 'Os Access Service' }),
    writeResult: () => Promise.resolve(ssWrites(0)),
    sessionResult: () => Promise.resolve(ssSessions(0)),
    health() { a.healthCalls += 1; return a.healthResult(); },
    listPending(limit) { a.lists.push(limit); return a.writeResult(); },
    getSessionRequests() { a.sessionCalls += 1; return a.sessionResult(); },
  };
  return a;
}

function ssPlatform() {
  const t = cvTimers();
  let visible = true;
  const vis = new Set();
  t.platform.isVisible = () => visible;
  t.platform.onVisibilityChange = (fn) => { vis.add(fn); return () => vis.delete(fn); };
  t.vis = vis;
  t.setVisible = (v) => { visible = v; Array.from(vis).forEach((fn) => fn(v)); };
  return t;
}

const SS_LIVE_READY = Object.freeze({ statusQuality: 'LIVE', heavy: { state: 'READY' }, ollama: { active: false } });

async function ssFixture({ snapshot = SS_LIVE_READY, onOpenPending } = {}) {
  const mod = await statusSummaryModule;
  const h = ssHeader();
  const store = ssStore(snapshot);
  const access = ssAccess();
  const timers = ssPlatform();
  const summary = mod.createStatusSummary({
    runtimeStore: store, accessClient: access, platform: timers.platform, config: {}, onOpenPending,
  });
  return { mod, ...h, accessDot: h.access, store, access, timers, summary };
}

test('AP-5a dots follow the one store snapshot: Router from statusQuality, runtime from the READY predicate', async () => {
  const f = await ssFixture({ snapshot: { statusQuality: 'INIT', heavy: { state: 'STOPPED' }, ollama: { active: false } } });
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.store.listeners.size, 1, 'one store subscription');
  assert.equal(f.router.className, 'status-dot loading');
  assert.equal(f.header.attributes['data-runtime-state'], 'loading');

  f.store.set({ statusQuality: 'LIVE', heavy: { state: 'READY' } });
  assert.equal(f.router.className, 'status-dot online');
  assert.equal(f.router.attributes['data-state'], 'online');
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'online', reason: 'Heavy READY' });
  assert.equal(f.header.attributes['data-runtime-state'], 'online');

  f.store.set({ heavy: { state: 'STARTING' } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'loading', reason: 'Heavy STARTING' });
  f.store.set({ heavy: { state: 'STOPPED' }, ollama: { active: true } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'online', reason: 'Ollama active' });
  f.store.set({ ollama: { active: false } });
  assert.deepEqual(f.summary.getSnapshot().runtime, { state: 'offline', reason: 'no runtime is active' });

  f.store.set({ statusQuality: 'UNKNOWN_STATUS_STALE', heavy: { state: 'READY' } });
  assert.equal(f.router.className, 'status-dot offline');
  assert.match(f.router.attributes['data-reason'], /Router/);
  assert.match(f.router.title, /^Router: offline — /);
  assert.equal(f.summary.getSnapshot().runtime.state, 'offline', 'a stale snapshot is never a READY runtime');
  f.summary.dispose();
});

test('AP-5a Access dot: first read at mount, online only on a successful read, errors give offline + reason', async () => {
  const f = await ssFixture();
  assert.equal(f.summary.accessStatus.get(), null, 'nothing known before mount');
  const events = [];
  f.summary.accessStatus.subscribe((v) => events.push(v));
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.access.healthCalls, 1);
  assert.equal(f.accessDot.className, 'status-dot online');
  assert.equal(f.summary.accessStatus.get(), 'online');

  f.access.healthResult = () => Promise.reject(new Error('Access service health check failed'));
  f.timers.tick(30000);
  await settle();
  assert.equal(f.accessDot.className, 'status-dot offline');
  assert.equal(f.accessDot.attributes['data-reason'], 'Access service health check failed');
  assert.match(f.accessDot.title, /Access: offline — Access service health check failed/);
  assert.equal(f.summary.accessStatus.get(), 'offline');

  f.access.healthResult = () => Promise.resolve({ status: 'unhealthy', service: 'Os Access Service' });
  f.timers.tick(30000);
  await settle();
  assert.equal(f.accessDot.attributes['data-reason'], 'Access reports unhealthy');
  assert.deepEqual(events, ['online', 'offline'], 'one event per change');
  f.summary.dispose();

  const g = await ssFixture();
  g.access.healthResult = () => new Promise(() => {});
  g.summary.mount(g.header);
  await settle();
  assert.equal(g.summary.accessStatus.get(), null, 'an unanswered read is not online');
  assert.equal(g.accessDot.className, 'status-dot loading');
  g.summary.dispose();
});

test('AP-5a cadences: Access every 30 s, badge every 10 s, one interval each, single-flight', async () => {
  const f = await ssFixture();
  f.summary.mount(f.header);
  f.summary.mount(f.header);
  await settle();
  assert.deepEqual(f.timers.periods(), [f.mod.PENDING_BADGE_POLL_MS, f.mod.ACCESS_HEALTH_POLL_MS]);
  assert.deepEqual([f.mod.PENDING_BADGE_POLL_MS, f.mod.ACCESS_HEALTH_POLL_MS], [10000, 30000]);
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 1, 1], 'both read at mount');
  f.timers.tick(10000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 2, 2]);
  f.timers.tick(30000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length], [2, 2]);

  f.access.writeResult = () => new Promise(() => {});
  f.timers.tick(10000);
  f.timers.tick(10000);
  await settle();
  assert.equal(f.access.lists.length, 3, 'no second badge read while one is in flight');
  f.summary.dispose();
});

test('AP-5a badge: classified write list + sessions; count, N+ or ?, hidden only when both are complete and zero', async () => {
  const { pendingBadgeFrom } = await statusSummaryModule;
  const f = await ssFixture();
  f.access.writeResult = () => new Promise(() => {});
  f.summary.mount(f.header);
  await settle();
  assert.deepEqual([f.badge.textContent, f.badge.style.display], ['?', 'inline'], 'before any read: unknown, never 0');

  f.summary.dispose();

  const read = async (write, session) => {
    const g = await ssFixture();
    g.access.writeResult = write;
    g.access.sessionResult = session;
    g.summary.mount(g.header);
    await settle();
    const out = [g.badge.textContent, g.badge.style.display, g.badge.attributes['data-completeness']];
    assert.deepEqual(g.access.lists, [100], 'the write list is read at PENDING_WRITE_LIMIT');
    g.summary.dispose();
    return out;
  };
  const ok = (v) => () => Promise.resolve(v);
  const fail = () => Promise.reject(new Error('HTTP 503'));
  assert.equal((await read(ok(ssWrites(0)), ok(ssSessions(0))))[1], 'none', 'zero and complete: hidden');
  assert.deepEqual(await read(ok(ssWrites(99)), ok(ssSessions(0))), ['99', 'inline', 'complete']);
  assert.deepEqual(await read(ok(ssWrites(100)), ok(ssSessions(0))), ['100+', 'inline', 'possibly_truncated']);
  assert.deepEqual(await read(ok(ssWrites(100)), ok(ssSessions(2))), ['102+', 'inline', 'possibly_truncated']);
  assert.deepEqual(await read(ok(ssWrites(0)), ok(ssSessions(2))), ['2', 'inline', 'complete'], 'sessions only');
  assert.deepEqual(await read(fail, ok(ssSessions(2))), ['?', 'inline', 'unknown'], 'write list unreadable');
  assert.deepEqual(await read(ok(ssWrites(3)), fail), ['3+', 'inline', 'possibly_truncated'], 'sessions unreadable');
  assert.deepEqual(await read(ok(ssWrites(0)), fail), ['0+', 'inline', 'possibly_truncated'], 'never a bare 0');
  assert.deepEqual(await read(ok(ssWrites(0, 5)), ok(ssSessions(0))), ['?', 'inline', 'unknown'], 'count mismatch');
  assert.deepEqual(await read(fail, fail), ['?', 'inline', 'unknown']);
  assert.deepEqual(pendingBadgeFrom(null, false, 0), { completeness: 'unknown', text: '?', hidden: false });
});

test('AP-5a hidden tab: ticks skip every read but keep the cadence; visible reads at once', async () => {
  const f = await ssFixture();
  f.summary.mount(f.header);
  await settle();
  f.timers.setVisible(false);
  f.timers.tick(10000);
  f.timers.tick(30000);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [1, 1, 1], 'no reads while hidden');
  assert.deepEqual(f.timers.periods(), [10000, 30000], 'the cadence stays');
  f.timers.setVisible(true);
  await settle();
  assert.deepEqual([f.access.healthCalls, f.access.lists.length, f.access.sessionCalls], [2, 2, 2], 'visible: immediate read');
  f.summary.dispose();

  const g = await ssFixture();
  g.timers.setVisible(false);
  g.summary.mount(g.header);
  await settle();
  assert.deepEqual([g.access.healthCalls, g.access.lists.length], [0, 0], 'a hidden mount reads nothing');
  g.summary.dispose();
});

test('AP-5a dispose stops both timers, the store and visibility subscriptions, and ignores late answers', async () => {
  const opened = [];
  const f = await ssFixture({ onOpenPending: () => opened.push('governance') });
  f.summary.mount(f.header);
  await settle();
  f.badge.dispatch('click');
  assert.deepEqual(opened, ['governance'], 'the badge opens Governance');
  assert.equal(f.badge.style.cursor, 'pointer');

  let answer;
  f.access.healthResult = () => new Promise((resolve, reject) => { answer = reject; });
  f.timers.tick(30000);
  const seen = [];
  f.summary.subscribe((s) => seen.push(s));
  f.summary.dispose();
  f.summary.dispose();
  assert.equal(f.timers.timers.size, 0, 'both intervals cleared');
  assert.equal(f.store.listeners.size, 0);
  assert.equal(f.timers.vis.size, 0);
  assert.equal(f.badge.listenerCount('click'), 0);
  answer(new Error('late'));
  f.store.set({ statusQuality: 'UNKNOWN_STATUS_STALE' });
  await settle();
  assert.equal(f.accessDot.className, 'status-dot online', 'a late answer paints nothing');
  assert.equal(f.router.className, 'status-dot online');
  assert.deepEqual(seen, []);
});

test('AP-5a entry: one summary mounted into the header; Governance reads its live Access status', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const h = ssHeader(host.document);
  host.document.body.appendChild(h.header);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? h.header : null);
  host.routes['/access/health'] = [503, {}];
  host.routes['/access/ops/pending'] = [200, ssWrites(0)];
  host.routes['/access/ops/sessions/requests'] = [200, ssSessions(1)];
  const count = (u) => host.fetched.filter(([, x]) => x === u).length;
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    assert.ok(booted.statusSummary, 'the summary is exposed');
    assert.equal(count('/access/health'), 1, 'one read at mount, no separate boot probe');
    const every = (ms) => Array.from(host.intervals.values()).filter((t) => t.ms === ms);
    assert.equal(every(30000).length, 1, 'one Access cadence');
    assert.equal(every(10000).length, 1, 'one badge cadence');
    assert.equal(h.router.className, 'status-dot online', 'heavy/status answered through the Router');
    assert.equal(h.access.className, 'status-dot offline');
    assert.deepEqual([h.badge.textContent, h.badge.style.display], ['1', 'inline']);
    assert.equal(count('/access/ops/pending?limit=100'), 1, 'the badge reads at the server cap');
    // Home must not acquire its own summary reads/subscriptions; the app owner
    // continues to drive Access and pending information while Home is active.
    const summary = booted.statusSummary;
    const getSnapshot = summary.getSnapshot;
    const subscribe = summary.subscribe;
    let homeReads = 0, homeSubscriptions = 0;
    summary.getSnapshot = () => { homeReads += 1; return getSnapshot(); };
    summary.subscribe = (fn) => { homeSubscriptions += 1; return subscribe(fn); };
    await booted.app.navigation.navigate('home');
    await settle();
    assert.deepEqual([homeReads, homeSubscriptions], [0, 0], 'Home has no status consumer');
    summary.getSnapshot = getSnapshot;
    summary.subscribe = subscribe;
    assert.equal(every(30000).length, 1);
    assert.equal(every(10000).length, 1);

    host.routes['/access/health'] = [200, { status: 'healthy', service: 'Os Access Service' }];
    every(30000)[0].fn();
    await settle();
    assert.equal(h.access.className, 'status-dot online');
    const before = count('/access/ops/pending?limit=100');
    await booted.app.navigation.navigate('governance');
    await settle();
    assert.ok(count('/access/ops/pending?limit=100') > before, 'Governance saw Access online and read its list');

    h.badge.dispatch('click');
    booted.dispose();
    assert.equal(every(30000).length + every(10000).length, 0, 'dispose stopped both summary timers');
    await settle();
  });
});

// --- BL-185 AP-9a (F185-29 ruling A): G5 chat lamp + health counter ----------
// Re-homed from the retired ChatView/RuntimeLaunchPanel fixture onto the final
// chat view. Same names, same properties; only fixture access changed. The
// health counter keeps its backend -> store -> chat chain through the REAL
// store (its _applyHeavy projection and _notify emission); only the store's
// network seams (pokePoll, ensureProfiles) are stubbed.
const g5RuntimeView = import(require('node:url').pathToFileURL(
  path.join(__dirname, '..', 'views', 'runtime', 'runtime-view.js')).href);

async function g5ActiveChat(f) {
  const nav = f.createNavigationController({ views: [{ id: 'chat', view: f.view, root: f.dom.root }] });
  await nav.navigate('chat');
  return nav;
}

for (const state of ['STARTING', 'CHECKING', 'WARMING']) {
  test(`BL143 runtime loading lamp remains active during ${state}`, async () => {
    const f = await chatViewFixture({ storeState: 'STOPPED' });
    await g5ActiveChat(f);
    f.store.set(state);
    const lamp = f.byId('chat-status-lamp');
    assert.equal(lamp.classList.contains('lamp-loading'), true);
    assert.equal(lamp.classList.contains('lamp-steady'), false);
    assert.equal(f.byId('chat-send').disabled, true);
    assert.ok(f.byId('chat-status-text').textContent.trim());
    f.store.set('READY');
    assert.equal(lamp.classList.contains('lamp-loading'), false);
    assert.equal(lamp.classList.contains('lamp-steady'), true);
    assert.equal(f.byId('chat-send').disabled, false);
    f.store.set('STOPPED');
    assert.equal(lamp.classList.contains('lamp-loading'), false);
    assert.equal(lamp.classList.contains('lamp-steady'), false);
  });
}

test('BL143 health counter survives backend-store-chat projection and repaint', async () => {
  const f = await chatViewFixture();
  const { smartStateText } = await g5RuntimeView;
  const store = new G5RuntimeStatusStore({
    runtimeClient: {}, heavyClient: {}, accessClient: {}, storage: bootStorage(),
    isVisible: () => true,
    timers: { setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {} },
  });
  store.pokePoll = () => {};
  store.ensureProfiles = async () => {};
  store._slots = [{ slot_id: 'internal_2', display_name: 'Spark' }];
  store._profiles = [{ profile_id: 'vllm-a', client_id: 'internal_2', runtime: 'vllm', model_id: 'model-a' }];
  store._ensureSlotStates();
  store._statusQuality = 'LIVE';
  const status = (state, extra = {}) => {
    store._applyHeavy({
      state, active_runtime: 'vllm', active_profile_id: 'vllm-a',
      can_start: false, can_stop: true, can_refresh: true,
      control_state: 'CONTROLLED', readiness: 'NOT_READY', ...extra,
    });
    store._notify();
  };
  const view = f.createChatView({
    chatSession: f.session, runtimeStore: store, completionContract: () => ({}),
    navigate: () => {}, config: {}, platform: f.timers.platform,
  });
  const nav = f.createNavigationController({ views: [{ id: 'chat', view, root: f.dom.root }] });
  await nav.navigate('chat');
  const text = () => f.byId('chat-status-text').textContent;
  for (const attempted of [0, 1, 3]) {
    status('CHECKING', { health_checks: { attempted, max: 5 } });
    assert.equal(store.getSnapshot().heavy.healthChecks.attempted, attempted);
    assert.match(text(), new RegExp(`Health check ${attempted}/5`));
    assert.equal(smartStateText(store.getRuntimeState('internal_2', 'vllm')), `Health Check ${attempted}/5`);
  }
  const activity = 'Verifying / 25s elapsed / Weights 2/15';
  status('CHECKING', { activity });
  const current = () => smartStateText(store.getRuntimeState('internal_2', 'vllm'));
  assert.equal(current(), activity);
  store._applyHeavy(null);
  assert.equal(current(), 'Startup progress stale');
  status('WARMING', { activity: 'Warmup / 31s elapsed' });
  assert.equal(current(), 'Warmup / 31s elapsed');
  status('CHECKING', { health_checks: null });
  assert.match(text(), /Health check/);
  assert.doesNotMatch(text(), /undefined|null|3\/5/);
});

// --- BL-185 AP-9b-1: shared badge wording, validated Access health, one truncation owner ---

const pendingContractModule = import(apUrl('shared/pending-contract.js'));

test('AP-9b-1 formatPendingBadge / isPendingBadgeHidden: one wording for N, N+ and ?; hidden only when both are complete and zero', async () => {
  const { formatPendingBadge, isPendingBadgeHidden } = await pendingContractModule;
  const { pendingBadgeFrom } = await statusSummaryModule;
  const s = (completeness, writeCount, sessionOk, sessionCount) => ({ completeness, writeCount, sessionOk, sessionCount });
  const rows = [
    [null, '?', false],
    [s('unknown', null, true, 2), '?', false],
    [s('unknown', null, false, null), '?', false],
    [s('complete', 99, true, 0), '99', false],
    [s('complete', 0, true, 2), '2', false],
    [s('complete', 0, true, 0), '0', true],
    [s('possibly_truncated', 100, true, 0), '100+', false],
    [s('possibly_truncated', 100, true, 2), '102+', false],
    [s('complete', 3, false, null), '3+', false],
    [s('complete', 0, false, null), '0+', false],
  ];
  for (const [summary, text, hidden] of rows) {
    assert.equal(formatPendingBadge(summary), text, JSON.stringify(summary));
    assert.equal(isPendingBadgeHidden(summary), hidden, JSON.stringify(summary));
    assert.notEqual(formatPendingBadge(summary), '', 'never an empty string: visibility is the second export');
  }
  // The header badge is the shared rule: text AND hidden from the two exports.
  const cls = (completeness, minimumCount) => ({ rows: [], completeness, minimumCount });
  const header = [
    [[cls('complete', 0), true, 0], { completeness: 'complete', text: '0', hidden: true }],
    [[cls('complete', 99), true, 0], { completeness: 'complete', text: '99', hidden: false }],
    [[cls('possibly_truncated', 100), true, 2], { completeness: 'possibly_truncated', text: '102+', hidden: false }],
    [[cls('complete', 0), false, 0], { completeness: 'possibly_truncated', text: '0+', hidden: false }],
    [[cls('unknown', null), true, 2], { completeness: 'unknown', text: '?', hidden: false }],
  ];
  for (const [args, want] of header) assert.deepEqual(pendingBadgeFrom(...args), want, JSON.stringify(args));
});

test('AP-9b-1 Access dot: online only on the Access health body; a 200 with {} is offline with a reason', async () => {
  const { accessDotFromHealth, ACCESS_SERVICE_NAME } = await statusSummaryModule;
  assert.equal(ACCESS_SERVICE_NAME, 'Os Access Service', 'EC/file_service/adapters/http_adapter.py:182');
  // The served body (http_adapter.py:180-194), workspace_root only for a worker-self caller.
  const served = { status: 'healthy', service: ACCESS_SERVICE_NAME, version: '1.0.0', http_enabled: true, ip_allowlist_count: 2 };
  assert.deepEqual(accessDotFromHealth(served), { state: 'online', reason: '' });
  assert.deepEqual(accessDotFromHealth({ ...served, workspace_root: 'D:/ws' }), { state: 'online', reason: '' });
  const offline = [
    [{}, 'unexpected health body: not the Access service'],
    [null, 'unexpected health body'],
    ['<html>', 'unexpected health body'],
    [[served], 'unexpected health body'],
    [{ status: 'healthy' }, 'unexpected health body: not the Access service'],
    [{ status: 'healthy', service: 'Os Router' }, 'unexpected health body: not the Access service'],
    [{ status: 'degraded', service: ACCESS_SERVICE_NAME }, 'Access reports degraded'],
    [{ service: ACCESS_SERVICE_NAME }, 'Access reports no status'],
  ];
  for (const [body, reason] of offline) {
    assert.deepEqual(accessDotFromHealth(body), { state: 'offline', reason }, JSON.stringify(body));
  }

  const f = await ssFixture();
  f.access.healthResult = () => Promise.resolve({});
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.accessDot.className, 'status-dot offline', 'a 200 {} is NOT online');
  assert.equal(f.accessDot.attributes['data-reason'], 'unexpected health body: not the Access service');
  assert.equal(f.summary.accessStatus.get(), 'offline');
  f.access.healthResult = () => Promise.resolve(served);
  f.timers.tick(30000);
  await settle();
  assert.equal(f.accessDot.className, 'status-dot online', 'the served body is');
  f.summary.dispose();
});

test('AP-9b-1 chat truncation: the session is the one owner (201 -> 200 stored, quota -> last 50); the view holds no cap', async () => {
  const { CHAT_MAX_MESSAGES, CHAT_QUOTA_FALLBACK } = await chatModules;
  assert.deepEqual([CHAT_MAX_MESSAGES, CHAT_QUOTA_FALLBACK], [200, 50]);
  const full = Array.from({ length: 200 }, (_, i) => ({ role: 'user', content: `m${i}` }));
  const cap = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: full, timestamp: 1 }) } });
  const sent = cap.session.beginSend(SEND);             // message 201
  assert.equal(cap.stored().messages.length, 200, '201 messages -> 200 stored');
  assert.equal(cap.stored().messages[0].content, 'm1', 'the oldest is dropped');
  assert.equal(cap.stored().messages.at(-1).content, 'hello');
  assert.deepEqual(cap.session.getSnapshot().messages, cap.stored().messages, 'the snapshot is what storage holds');
  cap.port.executes[0].gate.resolve({ content: 'x' });
  await sent;

  const big = Array.from({ length: 120 }, (_, i) => ({ role: 'user', content: `b${i}` }));
  const quota = await chatFixture({ stored: { 'gepetto.chat.unified': JSON.stringify({ messages: big, timestamp: 1 }) } });
  quota.storage.quotaFailures = 1;
  const q = quota.session.beginSend(SEND);
  assert.equal(quota.stored().messages.length, 50, 'quota error -> last 50');
  assert.equal(quota.stored().messages[0].content, 'b71');
  assert.equal(quota.stored().messages.at(-1).content, 'hello');
  assert.deepEqual(quota.session.getSnapshot().messages, quota.stored().messages);
  quota.port.executes[0].gate.resolve({ content: 'y' });
  await q;

  // F185-13: the view renders what the session holds; it owns no cap of its own.
  const viewSrc = fs.readFileSync(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js'), 'utf8');
  for (const marker of [/slice\(\s*-/, /CHAT_MAX_MESSAGES/, /CHAT_QUOTA_FALLBACK/, /QuotaExceededError/, /\btruncateHistory\b/]) {
    assert.doesNotMatch(viewSrc, marker, `chat-view.js carries a truncation copy (${marker})`);
  }
});

// --- BL-185 AP-5b: Os V1 shell (rail, System / Actions popovers, tokens) -----
// The real shell module over the suite's tree DOM double. The status summary
// is either a counting fake (one snapshot + one subscribe) or, in the boot
// test, the real one created by entry.js.

const shellModule = import(apUrl('app/shell.js'));

function shellPage() {
  const { doc } = cvDom();
  const body = cvNode(doc, 'body');
  const docListeners = new Map();
  Object.assign(doc, {
    body,
    visibilityState: 'visible',
    getElementById: (id) => cvFind(body, (n) => n.id === id)[0] || null,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) { if (docListeners.has(type)) docListeners.get(type).delete(fn); },
    fire(type, event) { Array.from(docListeners.get(type) || []).forEach((fn) => fn(event)); },
  });
  const node = (parent, id, tag = 'div') => {
    const n = cvNode(doc, tag);
    n.id = id;
    parent.appendChild(n);
    return n;
  };
  const shell = node(body, 'os-shell');
  const header = cvNode(doc, 'header');
  header.className = 'global-header os-header';
  header.querySelector = (sel) => cvFind(header, (n) => `#${n.id}` === sel)[0] || null;
  shell.appendChild(header);
  node(header, 'os-release-identity', 'span');
  const systemTrigger = node(header, 'system-trigger', 'button');
  node(systemTrigger, 'system-label', 'span');
  const actionsTrigger = node(header, 'actions-trigger', 'button');
  const badge = node(actionsTrigger, 'pending-badge', 'span');
  badge.className = 'pending-badge';
  const systemPopover = node(header, 'system-popover', 'section');
  systemPopover.hidden = true;
  for (const [row, dot, state, reason] of [
    ['system-router', 'router-status', 'router-state', 'router-reason'],
    ['system-access', 'access-status', 'access-state', 'access-reason'],
    ['system-runtime', null, 'runtime-state', 'runtime-reason'],
  ]) {
    const r = node(systemPopover, row);
    if (dot) node(r, dot, 'span').className = 'status-dot loading';
    node(r, state, 'span');
    node(r, reason, 'span');
  }
  const actionsPopover = node(header, 'actions-popover', 'section');
  actionsPopover.hidden = true;
  node(actionsPopover, 'actions-summary', 'p');
  node(actionsPopover, 'actions-open-governance', 'button');
  const rail = node(shell, 'os-rail', 'nav');
  node(rail, 'rail-toggle', 'button');
  node(rail, 'service-tabs');
  const content = node(shell, 'service-content', 'main');
  const byId = (id) => doc.getElementById(id);
  return { doc, body, header, content, byId, docListeners };
}

function shellSummaryFake(snapshot) {
  const s = {
    snapshot, subscribes: 0, reads: 0, listeners: new Set(),
    getSnapshot() { s.reads += 1; return s.snapshot; },
    subscribe(fn) { s.subscribes += 1; s.listeners.add(fn); return () => s.listeners.delete(fn); },
    emit(next) { s.snapshot = next; Array.from(s.listeners).forEach((fn) => fn(next)); },
  };
  return s;
}

const SH_OK = Object.freeze({
  router: { state: 'online', reason: '' },
  runtime: { state: 'offline', reason: 'no runtime is active' },
  access: { state: 'online', reason: '' },
  pending: { completeness: 'complete', text: '0', hidden: true },
});

async function releaseShellFixture({ request, markup = true, label = true } = {}) {
  const { createShell } = await shellModule;
  const page = shellPage();
  if (!label) page.header.removeChild(page.byId('os-release-identity'));
  const gate = deferred();
  const timers = new Map();
  const cleared = [];
  const calls = [];
  const platform = {
    setTimeout(fn, ms) { const id = timers.size; timers.set(id, { fn, ms }); return id; },
    clearTimeout(id) { cleared.push(id); timers.delete(id); },
  };
  const summary = shellSummaryFake(SH_OK);
  const shell = createShell({ doc: markup ? page.doc : { getElementById: () => null },
    storage: bootStorage(), statusSummary: summary, platform,
    routerClient: { getOsRelease(options) { calls.push(options); return request ? request(options) : gate.promise; } },
  });
  return { shell, page, gate, timers, cleared, calls, summary };
}

test('BL202 AP-4b release label: closed D3 mapping, exact tags, Unicode code-point limit and unsafe refusal', async () => {
  const release = (tag, rehearsal = false) => ({ kind: 'release', tag, rehearsal });
  const cases = [
    [release('v1.8.0'), 'v1.8.0'], [release(' exact tag ', true), ' exact tag  · Rehearsal'],
    [release('<b>literal</b>'), '<b>literal</b>'],
    [release('😀'.repeat(128)), '😀'.repeat(128)],
    [{ kind: 'development', tag: null, rehearsal: null }, 'DEV'],
    [{ kind: 'unknown', tag: null, rehearsal: null }, 'Unknown'],
  ];
  const invalid = [null, undefined, [], 'v1.8.0', {},
    { kind: 'release', tag: 'x' }, { ...release('x'), extra: null },
    { ...release('x'), rehearsal: 'false' }, { ...release('x'), rehearsal: null },
    release(''), release('   '), release(123), release('😀'.repeat(129)),
    { kind: 'development', tag: 'DEV', rehearsal: null },
    { kind: 'development', tag: null, rehearsal: false },
    { kind: 'unknown', tag: null, rehearsal: false }, { kind: 'other', tag: null, rehearsal: null },
    Object.assign(Object.create({ kind: 'release' }), { tag: 'x', rehearsal: false }),
    { ...release('x'), [Symbol('extra')]: true },
    ...['\u0000', '\n', '\u007f', '\u0085', '\u00ad', '\u200d', '\u202e', '\u2066', '\ufeff', '\u{e0001}']
      .map((control) => release(`v1${control}tag`)),
  ];
  for (const [payload, expected] of [...cases, ...invalid.map((body) => [body, 'Unknown'])]) {
    const f = await releaseShellFixture();
    f.shell.mount();
    assert.equal(f.page.byId('os-release-identity').textContent, 'Unknown');
    f.gate.resolve(payload);
    await settle();
    const node = f.page.byId('os-release-identity');
    assert.equal(node.textContent, expected);
    assert.equal(node.title, expected, 'full exact label remains available');
    assert.equal(node.attributes['aria-label'], `Os release identity: ${expected}`);
    assert.equal(f.timers.size, 0, 'settlement clears even timer ID zero');
    f.shell.dispose();
  }
});

test('BL202 AP-4b release lifecycle: a queued deadline after settlement cannot replace the identity', async () => {
  const f = await releaseShellFixture();
  f.shell.mount();
  const timeout = [...f.timers.values()][0].fn;
  f.gate.resolve({ kind: 'development', tag: null, rehearsal: null });
  await settle();
  timeout();
  assert.equal(f.page.byId('os-release-identity').textContent, 'DEV');
  assert.equal(f.calls[0].signal.aborted, false);
  f.shell.dispose();
});

test('BL202 AP-4b release lifecycle: mount is nonblocking and once, status remains live, timeout aborts and ignores late results', async () => {
  const f = await releaseShellFixture();
  assert.equal(f.shell.mount(), undefined, 'mount does not await the unresolved read');
  f.shell.mount();
  assert.equal(f.calls.length, 1);
  assert.equal(f.calls[0].signal.aborted, false);
  assert.deepEqual([...f.timers.values()].map((t) => t.ms), [4000]);
  assert.deepEqual([f.summary.reads, f.summary.subscribes], [1, 1]);
  f.summary.emit({ ...SH_OK, access: { state: 'offline', reason: 'not available' } });
  assert.equal(f.page.byId('system-label').textContent, 'Degraded', 'unsettled identity does not block status');
  const timeout = [...f.timers.values()][0].fn;
  timeout();
  assert.equal(f.calls[0].signal.aborted, true);
  assert.equal(f.timers.size, 0);
  f.gate.resolve({ kind: 'release', tag: 'late', rehearsal: false });
  await settle();
  assert.equal(f.page.byId('os-release-identity').textContent, 'Unknown');
  assert.equal(f.calls.length, 1, 'no retry after timeout/status changes');
  f.shell.dispose();
});

test('BL202 AP-4b release lifecycle: rejection, synchronous failure, disposal and missing markup fail closed', async () => {
  for (const request of [() => Promise.reject(new Error('no route')),
    () => { throw new Error('synchronous transport failure'); }]) {
    const f = await releaseShellFixture({ request });
    f.shell.mount();
    await settle();
    assert.equal(f.page.byId('os-release-identity').textContent, 'Unknown');
    assert.equal(f.timers.size, 0);
    f.shell.dispose();
  }
  for (const rejectLate of [false, true]) {
    const f = await releaseShellFixture();
    f.shell.mount();
    const timeout = [...f.timers.values()][0].fn;
    f.shell.dispose();
    f.shell.dispose();
    assert.equal(f.calls[0].signal.aborted, true);
    assert.equal(f.timers.size, 0);
    assert.equal(f.summary.listeners.size, 0);
    timeout(); // already-queued callback must be harmless after disposal
    if (rejectLate) f.gate.reject(new Error('late rejection'));
    else f.gate.resolve({ kind: 'development', tag: null, rehearsal: null });
    await settle();
    f.shell.mount();
    assert.equal(f.page.byId('os-release-identity').textContent, 'Unknown');
    assert.equal(f.calls.length, 1);
  }
  for (const options of [{ markup: false }, { label: false }]) {
    const f = await releaseShellFixture(options);
    f.shell.mount();
    assert.equal(f.calls.length, 0);
    assert.equal(f.timers.size, 0);
    f.shell.dispose();
  }
});

test('AP-5b shell: System is OK only when Router AND Access are proven healthy; unknown is never green', async () => {
  const { systemAggregate, routerRow, accessRow, runtimeRow } = await shellModule;
  const snap = (router, access) => ({ router, access });
  const on = { state: 'online', reason: '' };
  const load = { state: 'loading', reason: 'waiting for the first health read' };
  const off = { state: 'offline', reason: 'unexpected health body' };
  const stale = { state: 'offline', reason: 'runtime status could not be read through the Router' };
  assert.deepEqual(systemAggregate(snap(on, on)), { status: 'ok', label: 'Online' });
  assert.equal(systemAggregate(snap(on, load)).status, 'unknown', 'Access unknown: not OK');
  assert.equal(systemAggregate(snap(load, on)).status, 'unknown', 'Router unknown: not OK');
  assert.equal(systemAggregate(snap(load, load)).status, 'unknown');
  assert.equal(systemAggregate(snap(on, off)).status, 'degraded');
  assert.equal(systemAggregate(snap(stale, on)).status, 'degraded');
  assert.equal(systemAggregate(null).status, 'unknown');
  assert.equal(systemAggregate({}).status, 'unknown');

  assert.deepEqual(routerRow(on), { status: 'healthy', label: 'Healthy', reason: '' });
  assert.deepEqual(routerRow(stale), { status: 'stale', label: 'Stale', reason: stale.reason },
    'the summary says offline only for a stale snapshot');
  assert.equal(routerRow(load).status, 'unknown');
  assert.deepEqual(accessRow(off), { status: 'offline', label: 'Offline', reason: 'unexpected health body' });
  assert.equal(accessRow(load).status, 'unknown');
  assert.equal(accessRow(undefined).status, 'unknown');
  for (const row of [routerRow(load), accessRow(load), routerRow(null)]) {
    assert.notEqual(row.status, 'healthy', 'unknown is never green');
  }

  const stopped = runtimeRow({ state: 'offline', reason: 'no runtime is active' }, on);
  assert.deepEqual(stopped, { status: 'info', label: 'Stopped', reason: 'no runtime is active' },
    'a stopped runtime is information, not a failure');
  assert.equal(runtimeRow({ state: 'online', reason: 'Heavy READY' }, on).label, 'Active');
  assert.equal(runtimeRow({ state: 'loading', reason: 'Heavy STARTING' }, on).label, 'Changing');
  assert.equal(runtimeRow({ state: 'online', reason: 'Heavy READY' }, stale).status, 'unknown',
    'nothing is claimed about the runtime while the Router is not current');
});

test('AP-5b shell: one snapshot + one subscribe; it repaints on change; the Actions text is the formatter\'s', async () => {
  const { createShell, actionsSummaryText } = await shellModule;
  const { formatPendingBadge, isPendingBadgeHidden } = await pendingContractModule;
  const page = shellPage();
  const summary = shellSummaryFake({ ...SH_OK, access: { state: 'loading', reason: 'waiting for the first health read' } });
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: summary, navigate: () => {} });
  shell.mount();
  shell.mount();
  assert.deepEqual([summary.reads, summary.subscribes], [1, 1], 'ONE read and ONE subscription, no poll of its own');
  assert.equal(page.byId('system-trigger').attributes['data-status'], 'unknown');
  assert.equal(page.byId('system-label').textContent, 'Unknown');
  assert.equal(page.byId('system-access').attributes['data-status'], 'unknown');
  assert.equal(page.byId('system-runtime').attributes['data-status'], 'info');
  assert.equal(page.byId('runtime-state').textContent, 'Stopped');

  summary.emit(SH_OK);
  assert.equal(page.byId('system-trigger').attributes['data-status'], 'ok');
  assert.equal(page.byId('system-label').textContent, 'Online');
  assert.equal(page.byId('actions-summary').textContent, 'No pending requests.');

  const cases = [
    [{ completeness: 'complete', writeCount: 3, sessionOk: true, sessionCount: 0 }, '3 pending requests.'],
    [{ completeness: 'complete', writeCount: 1, sessionOk: true, sessionCount: 0 }, '1 pending request.'],
    [{ completeness: 'possibly_truncated', writeCount: 100, sessionOk: true, sessionCount: 2 }, 'At least 102+ pending requests (N+).'],
    [{ completeness: 'complete', writeCount: 2, sessionOk: false, sessionCount: null }, 'At least 2+ pending requests (N+).'],
    [{ completeness: 'unknown', writeCount: null, sessionOk: true, sessionCount: 1 }, 'Pending requests could not be read (?). Governance shows what is known.'],
  ];
  for (const [s, line] of cases) {
    const completeness = s.completeness === 'complete' && !s.sessionOk ? 'possibly_truncated' : s.completeness;
    const pending = { completeness, text: formatPendingBadge(s), hidden: isPendingBadgeHidden(s) };
    summary.emit({ ...SH_OK, pending });
    assert.equal(page.byId('actions-summary').textContent, line, JSON.stringify(s));
    assert.equal(actionsSummaryText(pending), line);
  }
  assert.match(page.byId('actions-trigger').attributes['aria-label'], /^Actions, \? pending/);

  shell.dispose();
  summary.emit({ ...SH_OK, access: { state: 'offline', reason: 'x' } });
  assert.equal(page.byId('system-trigger').attributes['data-status'], 'ok', 'dispose unsubscribed');
  assert.equal(summary.listeners.size, 0);
});

test('AP-5b shell: the rail toggle persists in its own key and restores; a bad value opens', async () => {
  const { createShell, SHELL_RAIL_KEY } = await shellModule;
  assert.equal(SHELL_RAIL_KEY, 'gepetto.ui.shell.rail');
  for (const other of ['gepetto.chat.unified', 'gepetto.chat.pending', 'gepetto.ui.activePanel']) {
    assert.notEqual(SHELL_RAIL_KEY, other);
  }
  assert.ok(!SHELL_RAIL_KEY.startsWith('gepetto.rtl.'));
  const storage = bootStorage();
  const page = shellPage();
  const shell = createShell({ doc: page.doc, storage, statusSummary: shellSummaryFake(SH_OK) });
  shell.mount();
  const toggle = page.byId('rail-toggle');
  assert.equal(page.byId('os-shell').attributes['data-rail'], 'open');
  assert.deepEqual([toggle.attributes['aria-expanded'], toggle.attributes['aria-label']], ['true', 'Collapse navigation']);
  toggle.dispatch('click');
  assert.equal(page.byId('os-shell').attributes['data-rail'], 'collapsed');
  assert.deepEqual([toggle.attributes['aria-expanded'], toggle.attributes['aria-label']], ['false', 'Expand navigation']);
  assert.equal(storage.getItem(SHELL_RAIL_KEY), 'collapsed');
  shell.dispose();

  const again = shellPage();
  const restored = createShell({ doc: again.doc, storage, statusSummary: shellSummaryFake(SH_OK) });
  restored.mount();
  assert.equal(again.byId('os-shell').attributes['data-rail'], 'collapsed', 'restored after reload');
  again.byId('rail-toggle').dispatch('click');
  assert.equal(storage.getItem(SHELL_RAIL_KEY), 'open');

  for (const bad of [bootStorage({ [SHELL_RAIL_KEY]: '{corrupt' }),
    { getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); } }]) {
    const p = shellPage();
    const s = createShell({ doc: p.doc, storage: bad, statusSummary: shellSummaryFake(SH_OK) });
    s.mount();
    assert.equal(p.byId('os-shell').attributes['data-rail'], 'open', 'unreadable preference: open');
    p.byId('rail-toggle').dispatch('click');
    assert.equal(p.byId('os-shell').attributes['data-rail'], 'collapsed', 'a refused write still toggles');
  }
});

test('AP-5b shell: popovers open one at a time; Escape and an outside click close; focus returns to the trigger', async () => {
  const { createShell } = await shellModule;
  const page = shellPage();
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: shellSummaryFake(SH_OK) });
  shell.mount();
  const sys = page.byId('system-trigger');
  const act = page.byId('actions-trigger');
  const sysPop = page.byId('system-popover');
  const actPop = page.byId('actions-popover');
  assert.deepEqual([sysPop.hidden, actPop.hidden, sys.attributes['aria-expanded']], [true, true, 'false']);

  sys.dispatch('click');
  page.doc.fire('click', { target: sys });            // the same click bubbling to the document
  assert.deepEqual([sysPop.hidden, actPop.hidden, sys.attributes['aria-expanded']], [false, true, 'true']);
  assert.equal(shell.currentPopover(), 'system');
  act.dispatch('click');
  assert.deepEqual([sysPop.hidden, actPop.hidden], [true, false], 'one popover at a time');

  page.doc.fire('click', { target: page.byId('actions-summary') });
  assert.equal(actPop.hidden, false, 'a click inside keeps it open');
  const focusBefore = act.focused;
  page.doc.fire('keydown', { key: 'Escape' });
  assert.equal(actPop.hidden, true, 'Escape closes');
  assert.equal(act.focused, focusBefore + 1, 'focus returns to the trigger');
  assert.equal(act.attributes['aria-expanded'], 'false');

  sys.dispatch('click');
  const sysFocus = sys.focused;
  page.doc.fire('click', { target: page.byId('service-content') });
  assert.equal(sysPop.hidden, true, 'an outside click closes');
  assert.equal(sys.focused, sysFocus, 'an outside click leaves focus where the user clicked');
  page.doc.fire('keydown', { key: 'Escape' });
  assert.equal(sys.focused, sysFocus, 'Escape with nothing open does nothing');

  sys.dispatch('click');
  sys.dispatch('click');
  assert.equal(sysPop.hidden, true, 'the trigger toggles');
  shell.dispose();
  assert.equal(page.docListeners.get('keydown').size + page.docListeners.get('click').size, 0, 'dispose unregisters');
});

test('AP-5b shell boot: the real summary feeds the popovers; rail and "Open Governance" navigate once each', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const page = shellPage();
  host.document.body.appendChild(page.byId('os-shell'));
  // The page's own rail and workspace replace entryHost's loose ones.
  host.document.body.removeChild(host.tabs);
  host.document.body.removeChild(host.content);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? page.header : null);
  host.routes['/access/health'] = [200, {}];          // a 200 that is not the Access body
  host.routes['/router/api/release'] = [200, { kind: 'release', tag: 'fixture-release', rehearsal: true }];
  host.routes['/access/ops/pending'] = [200, ssWrites(0)];
  host.routes['/access/ops/sessions/requests'] = [200, ssSessions(0)];
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const by = (id) => host.document.getElementById(id);
    assert.equal(by('router-status').className, 'status-dot online', 'the summary paints the popover dots');
    assert.equal(by('access-status').className, 'status-dot offline');
    assert.equal(by('system-trigger').attributes['data-status'], 'degraded', 'Access not proven: never OK');
    assert.equal(by('access-reason').textContent, 'unexpected health body: not the Access service');
    assert.equal(by('runtime-state').textContent, 'Stopped');
    assert.equal(by('actions-summary').textContent, 'No pending requests.');
    assert.equal(by('os-release-identity').textContent, 'fixture-release · Rehearsal', 'Entry passes its real RouterClient');
    const every = (ms) => Array.from(host.intervals.values()).filter((t) => t.ms === ms);
    assert.deepEqual([every(30000).length, every(10000).length], [1, 1], 'no poll was added');

    host.routes['/access/health'] = [200, { status: 'healthy', service: 'Os Access Service' }];
    every(30000)[0].fn();
    await settle();
    assert.equal(by('system-trigger').attributes['data-status'], 'ok');
    assert.equal(by('system-label').textContent, 'Online');

    const tabs = by('service-tabs').children;
    assert.deepEqual(tabs.map((t) => t.attributes['data-panel-id']), ['home', 'chat', 'governance', 'runtime-launch', 'guards']);
    assert.deepEqual(tabs.map((t) => t.attributes['aria-label']), tabs.map((t) => cvByClass(t, 'os-rail-primary')[0].textContent),
      'each rail item keeps its primary accessible name independently of captions');
    assert.equal(by('service-content').children.filter((c) => c.className === 'panel-wrapper').length, 5);

    const calls = [];
    const real = booted.app.navigation.navigate.bind(booted.app.navigation);
    booted.app.navigation.navigate = (id) => { calls.push(id); return real(id); };
    tabs[3].dispatch('click');
    await settle();
    assert.deepEqual(calls, ['runtime-launch'], 'a rail click navigates once, through the controller');
    by('actions-trigger').dispatch('click');
    by('actions-open-governance').dispatch('click');
    await settle();
    assert.deepEqual(calls, ['runtime-launch', 'governance'], '"Open Governance" navigates once');
    assert.equal(by('actions-popover').hidden, true, 'and closes the popover');
    assert.equal(by('pending-badge').listenerCount('click'), 0, 'the badge has no click of its own');
    assert.equal(by('os-release-identity').textContent, 'fixture-release · Rehearsal', 'header survives view changes');
    assert.equal(host.fetched.filter(([, url]) => url === '/router/api/release').length, 1, 'no navigation/status-triggered release read');

    booted.dispose();
    assert.equal((host.docListeners.get('keydown') || new Set()).size, 0, 'dispose unregisters the shell');
    await settle();
  });
});

test('AP-5b shell CSS: the five B references, no online font, rail 224/64, full-width grid, reduced motion', () => {
  const ui = path.join(__dirname, '..', '..');
  const tokens = fs.readFileSync(path.join(ui, 'css', 'tokens.css'), 'utf8');
  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  for (const [name, value] of [['backdrop', '#1F2935'], ['surface', '#2B3746'], ['raised', '#3E4E63'],
    ['accent', '#5A9BFF'], ['text', '#F1F5F9']]) {
    assert.match(tokens, new RegExp(`--os-color-${name}: ${value};`), name);
  }
  assert.match(tokens, /--os-rail-open: 224px;/);
  assert.match(tokens, /--os-rail-collapsed: 64px;/);
  assert.match(tokens, /--os-header-height: 60px;/);
  assert.match(tokens, /--os-focus-ring: 2px solid var\(--os-color-focus\);/);
  assert.ok(!/@import|@font-face|url\(\s*["']?https?:/i.test(tokens + shellCss), 'no online font or remote asset');
  assert.ok(!/fonts\.googleapis|https?:\/\//i.test(html.replace(/http:\/\/www\.w3\.org[^"']*/g, '')), 'no remote stylesheet');
  assert.match(shellCss, /grid-template-columns: var\(--os-rail-width\) minmax\(0, 1fr\);/);
  const workspaceRule = shellCss.slice(shellCss.indexOf('.os-workspace,'), shellCss.indexOf('}', shellCss.indexOf('.os-workspace,')));
  assert.ok(workspaceRule.includes('grid-area: main;') && !/max-width/.test(workspaceRule), 'no workspace width cap');
  const baseCss = fs.readFileSync(path.join(ui, 'css', 'base.css'), 'utf8');
  assert.ok(!/\.container\s*\{/.test(baseCss), 'the classic 900 px .container is gone');
  const rm = shellCss.slice(shellCss.lastIndexOf('@media (prefers-reduced-motion: reduce)'));
  assert.match(rm, /\.os-shell \{ transition: none; \}/);
  assert.match(rm, /\.os-popover \{ animation: none; \}/);
  assert.match(tokens, /@media \(prefers-reduced-motion: reduce\)[\s\S]*--os-motion-rail: 0ms;/);
  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  const reducedComponents = components.slice(components.lastIndexOf('@media (prefers-reduced-motion: reduce)'));
  assert.match(components.slice(0, components.indexOf('@media (prefers-reduced-motion: reduce)')), /\.os-btn:active:not\(:disabled\) \{ transform: translateY\(1px\); \}/, 'normal press displacement remains');
  assert.match(reducedComponents, /\.os-btn:active:not\(:disabled\) \{ transform: none; \}/, 'reduced motion suppresses positional press feedback');
  assert.ok(html.indexOf('href="css/tokens.css?') < html.indexOf('href="css/base.css?'), 'tokens load first');
  assert.ok(html.indexOf('<header') < html.indexOf('<nav') && html.indexOf('<nav') < html.indexOf('<main'),
    'Tab order: header, rail, workspace');
});

// --- BL-185 AP-5c: non-modal approval card + Actions list (§9.1) ------------
// REAL status summary (its own 10 s read over a fake Access client and manual
// timers) + REAL approval card; nothing fires unless the test ticks it.

const approvalCardModule = import(apUrl('app/approval-card.js'));

const acWrite = (id, extra) => Object.assign({
  request_id: id, client_id: 'external_1', action: 'write', path: `ws/${id}.txt`, status: 'pending',
  created_at: '2026-11-05T10:00:00Z',
}, extra || {});
const acSession = (clientId, extra) => Object.assign({
  client_id: clientId, requested_at: '2026-11-05T10:00:00Z', source_ip: '127.0.0.1',
  scopes: ['file.read'], reason: '', status: 'pending',
}, extra || {});

async function acFixture({ write = [], session = [], failFirst = false } = {}) {
  const { createApprovalCard } = await approvalCardModule;
  const f = await ssFixture();
  const rows = { write: write.slice(), session: session.slice(), writeFails: failFirst, sessionFails: failFirst };
  f.access.writeResult = () => (rows.writeFails ? Promise.reject(new Error('HTTP 503'))
    : Promise.resolve({ status: 'success', count: rows.write.length, pending_requests: rows.write.slice() }));
  f.access.sessionResult = () => (rows.sessionFails ? Promise.reject(new Error('HTTP 503'))
    : Promise.resolve({ requests: rows.session.slice() }));
  const calls = [];
  let answer = () => Promise.resolve({ outcome: 'executed' });
  const reply = (entry) => { calls.push(entry); return answer(entry); };
  Object.assign(f.access, {
    approvePending: (id) => reply(['approve', id]),
    rejectPending: (id) => reply(['reject', id]),
    approveSessionRequest: (body) => reply(['session-approve', body.target_client_id]),
    denySessionRequest: (body) => reply(['session-deny', body.target_client_id]),
  });
  const { doc } = cvDom();
  const docListeners = new Map();
  Object.assign(doc, {
    addEventListener(type, fn) { if (!docListeners.has(type)) docListeners.set(type, new Set()); docListeners.get(type).add(fn); },
    removeEventListener(type, fn) { if (docListeners.has(type)) docListeners.get(type).delete(fn); },
    fire(type, event) { Array.from(docListeners.get(type) || []).forEach((fn) => fn(event)); },
  });
  doc.body = cvNode(doc, 'body');          // where the outcome toast goes (E17c)
  const host = cvNode(doc, 'section');
  host.hidden = true;
  const composer = cvNode(doc, 'textarea');
  const navigated = [];
  const confirms = [];
  const toastTimers = new Map();
  let nextTimer = 1;
  const card = createApprovalCard({
    statusSummary: f.summary, accessClient: f.access, host, doc,
    navigate: (id) => { navigated.push(id); return Promise.resolve(); },
    confirm: (text) => { confirms.push(text); return true; },
    platform: {
      setTimeout(fn, ms) { const id = nextTimer++; toastTimers.set(id, { fn, ms }); return id; },
      clearTimeout(id) { toastTimers.delete(id); },
    },
  });
  f.summary.mount(f.header);           // entry.js order: summary, then the card
  card.mount();
  await settle();
  const read = async () => { f.timers.tick(10000); await settle(); };
  const buttons = () => cvFind(host, (n) => n.tagName === 'button');
  const button = (label) => buttons().find((b) => b.textContent === label) || null;
  const state = () => card.getState();
  const showing = () => (state().current ? `${state().current.kind}:${state().current.id}` : null);
  const toasts = () => cvFind(doc.body, (n) => /(^| )os-toast( |$)/.test(n.className));
  const expireToast = () => Array.from(toastTimers.values()).forEach((x) => x.fn());
  return {
    f, rows, calls, card, host, doc, composer, navigated, confirms, read, buttons, button, state, showing,
    toasts, toastTimers, expireToast,
    setAnswer(fn) { answer = fn; },
  };
}

test('AP-5c §9.1 row 1: the first read fills Actions and opens no card; a failed first read stays ? and baselines later', async () => {
  const t = await acFixture({ write: [acWrite('w1'), acWrite('w2')], session: [acSession('external_9')] });
  assert.equal(t.showing(), null, 'no cascade of historic requests');
  assert.equal(t.host.hidden, true);
  const snap = t.f.summary.getSnapshot();
  assert.equal(snap.requests.loaded, true);
  assert.deepEqual(snap.requests.items.map((i) => `${i.kind}:${i.id}`), ['write:w1', 'write:w2', 'session:external_9']);
  assert.deepEqual(snap.requests.sources, { write: 'complete', session: 'complete' });
  assert.deepEqual(snap.requests.items[0], {
    id: 'w1', kind: 'write', state: 'pending', client: 'external_1', type: 'write', target: 'ws/w1.txt',
    impact: undefined, raw: acWrite('w1'),
  });
  assert.equal(snap.pending.text, '3');

  const late = await acFixture({ failFirst: true });   // the read at mount already fails
  assert.equal(late.f.summary.getSnapshot().requests.loaded, true);
  assert.deepEqual(late.f.summary.getSnapshot().requests.sources, { write: 'unknown', session: 'unknown' });
  late.rows.write.push(acWrite('old'));
  await late.read();                       // still failing: unknown, nothing known
  assert.equal(late.f.summary.getSnapshot().pending.text, '?', 'a failed read is ?, never 0');
  late.rows.writeFails = false;
  await late.read();                       // the first READABLE write read is the baseline
  assert.equal(late.showing(), null, 'what was already waiting is not announced');
  late.rows.write.push(acWrite('new'));
  await late.read();
  assert.equal(late.showing(), 'write:new');
});

test('AP-5c §9.1 rows 2+8: a request first seen later queues; one card at a time, in discovery order, never stacked', async () => {
  const t = await acFixture({ write: [acWrite('w0')] });
  t.rows.write.push(acWrite('w1'));
  await t.read();
  assert.equal(t.showing(), 'write:w1');
  assert.equal(t.host.hidden, false);
  assert.deepEqual(cvFind(t.host, (n) => n.tagName === 'dd').map((n) => n.textContent),
    ['external_1', 'write', 'ws/w1.txt', 'pending'], 'only fields the read carried');
  t.rows.write.push(acWrite('w2'));
  t.rows.session.push(acSession('external_7'));
  await t.read();
  assert.equal(t.showing(), 'write:w1', 'the current card stays');
  assert.deepEqual(t.state().queue, ['write:w2', 'session:external_7']);
  assert.equal(cvFind(t.host, (n) => n.className === 'os-card-title').length, 1, 'one card, never stacked');
  t.card.dismiss();
  assert.equal(t.showing(), 'write:w2');
  t.card.dismiss();
  assert.equal(t.showing(), 'session:external_7');
  assert.deepEqual(cvFind(t.host, (n) => n.tagName === 'dd').map((n) => n.textContent),
    ['external_7', 'session access', 'file.read', 'pending']);
  t.card.dismiss();
  assert.equal(t.showing(), null);
  assert.equal(t.host.hidden, true);
  assert.deepEqual(t.calls, [], 'dismissing decides nothing');
});

test('AP-5c §9.1 row 3: without client, type and target the card offers Details -> Governance only', async () => {
  const t = await acFixture();
  t.rows.write.push(acWrite('w1', { path: null }));
  await t.read();
  assert.equal(t.showing(), 'write:w1');
  assert.deepEqual(t.buttons().map((b) => b.textContent), ['×', 'Details'], 'no quick Approve or Reject');
  assert.match(cvFind(t.host, (n) => n.className === 'os-card-note')[0].textContent, /Governance/);
  await t.card.approve();
  assert.deepEqual(t.calls, [], 'approve is refused without detail');
  t.button('Details').dispatch('click');
  await settle();
  assert.deepEqual(t.navigated, ['governance']);
  assert.equal(t.showing(), null);
  assert.deepEqual(t.calls, []);
});

test('AP-5c §9.1 row 4: Dismiss / Escape close the display only; the same id+state is not shown again; a changed state is', async () => {
  const t = await acFixture();
  t.rows.write.push(acWrite('w1'));
  await t.read();
  const xButton = t.buttons()[0];
  t.doc.fire('keydown', { key: 'Escape', target: t.composer });
  assert.equal(t.showing(), 'write:w1', 'Escape in the Chat composer does not touch the card');
  t.doc.fire('keydown', { key: 'Escape', target: xButton });
  assert.equal(t.showing(), null, 'Escape inside the card dismisses it');
  assert.deepEqual(t.calls, [], 'no Access mutation');
  await t.read();
  assert.equal(t.showing(), null, 'not re-shown on the next read');
  assert.deepEqual(t.f.summary.getSnapshot().requests.items.map((i) => i.id), ['w1'], 'it stays in Actions');
  t.rows.write[0] = acWrite('w1', { status: 'approved' });
  await t.read();
  assert.equal(t.showing(), null, 'a non-actionable state opens nothing');
  t.rows.write[0] = acWrite('w1', { status: 'pending' });
  await t.read();
  assert.equal(t.showing(), 'write:w1', 'a changed state queues it again');
});

test('AP-5c §9.1 rows 5+6 (E17c): Approve calls Access ONCE and closes the card; a 200 that is not executed is not success; the request stays listed until the re-read', async () => {
  const t = await acFixture();
  t.rows.write.push(acWrite('w1'));
  await t.read();
  let release;
  t.setAnswer(() => new Promise((resolve) => { release = resolve; }));
  const approve = t.button('Approve');
  approve.dispatch('click');
  approve.dispatch('click');                                       // the closed card's button: nothing
  t.card.approve();
  t.card.reject();
  assert.deepEqual(t.calls, [['approve', 'w1']], 'one call');
  assert.deepEqual([t.showing(), t.host.hidden], [null, true], 'E17c: the card closes on the click');
  assert.deepEqual(t.state().inFlight, ['write:w1']);
  assert.deepEqual(t.f.summary.getSnapshot().requests.items.map((i) => i.id), ['w1'], 'still in Actions');
  release({ outcome: 'rejected', reason: 'gate refused' });       // HTTP 200 body, refused
  await settle();
  assert.equal(t.state().outcome.kind, 'unconfirmed', 'HTTP success alone is never success');
  assert.deepEqual(t.state().toast, { kind: 'unconfirmed', text: 'Approval not confirmed: refused by the server — gate refused', status: 'degraded' });
  await t.read();
  assert.equal(t.showing(), null, 'the same id+state does not reopen a card');
  assert.deepEqual(t.calls, [['approve', 'w1']], 'no second submission');
  assert.deepEqual(t.confirms, [], 'Governance confirms no approve/reject, so neither does the card');

  const v = await acFixture();
  v.rows.write.push(acWrite('w3'));
  await v.read();
  v.card.approve();
  await settle();
  assert.equal(v.state().outcome.text, 'Approved — waiting for the pending list to confirm');

  // A card still open leaves only on an authoritative re-read.
  const u = await acFixture();
  u.rows.write.push(acWrite('w2'));
  await u.read();
  // A capped page (100 rows, w2 not among them) proves nothing: the card stays.
  u.rows.write = Array.from({ length: 100 }, (_, i) => acWrite(`cap${i}`, { status: 'approved' }));
  await u.read();
  assert.equal(u.f.summary.getSnapshot().requests.sources.write, 'possibly_truncated');
  assert.equal(u.showing(), 'write:w2', 'a capped list never claims the request is gone');
  u.rows.write = [];
  await u.read();
  assert.equal(u.showing(), null, 'gone on a complete read: the card leaves');

  const s = await acFixture();
  s.rows.session.push(acSession('external_7'));
  await s.read();
  s.setAnswer(() => Promise.resolve({ status: 'ok', denied: false }));
  s.button('Reject').dispatch('click');
  await settle();
  assert.deepEqual(s.calls, [['session-deny', 'external_7']]);
  assert.equal(s.state().outcome.kind, 'unconfirmed', 'denied:false denied nothing');
});

test('AP-5c §9.1 row 7: an unread source keeps its rows and the card; an error answer is typed; nothing retries', async () => {
  const t = await acFixture();
  t.rows.write.push(acWrite('w1'));
  await t.read();
  const err = Object.assign(new Error('timeout'), { status: 504 });
  t.setAnswer(() => Promise.reject(err));
  t.card.reject();
  await settle();
  assert.equal(t.state().outcome.kind, 'unconfirmed');
  assert.match(t.state().outcome.text, /^Rejection not confirmed: HTTP 504 — timeout/);
  assert.equal(t.state().toast.text, t.state().outcome.text, 'the toast says the typed outcome');
  t.rows.writeFails = true;
  await t.read();
  await t.read();
  assert.equal(t.f.summary.getSnapshot().requests.sources.write, 'unknown');
  assert.deepEqual(t.f.summary.getSnapshot().requests.items.map((i) => i.id), ['w1'], 'last known rows kept: unknown is not gone');
  assert.equal(t.f.summary.getSnapshot().pending.text, '?');
  assert.deepEqual(t.calls, [['reject', 'w1']], 'no automatic retry');
  assert.equal(t.showing(), null, 'the decided card stays closed; Governance and Actions keep the request');
});

test('AP-X-2a E17c: the card closes on Approve/Reject, the next request shows at once, the outcome is a toast in the shared wording', async () => {
  const wording = await import(apUrl('shared/outcome-wording.js'));
  const t = await acFixture();
  t.rows.write.push(acWrite('w1'), acWrite('w2'));
  await t.read();
  assert.deepEqual([t.showing(), t.state().queue], ['write:w1', ['write:w2']]);
  let release;
  t.setAnswer(() => new Promise((resolve) => { release = resolve; }));
  t.button('Reject').dispatch('click');
  assert.equal(t.showing(), 'write:w2', 'the queue continues while w1 is in flight');
  assert.deepEqual(t.state().inFlight, ['write:w1']);
  assert.deepEqual(t.toasts(), [], 'no toast before the answer');
  release({ outcome: 'rejected', request_id: 'w1' });
  await settle();
  const typed = { kind: 'terminal_success', status: null, body: { outcome: 'rejected', request_id: 'w1' }, message: null };
  assert.equal(t.state().toast.text, wording.outcomeMarker('reject', typed).text, 'the shared sentence');
  const [node] = t.toasts();
  assert.deepEqual([node.className, node.textContent, node.attributes['data-status'], node.attributes.role],
    ['os-toast approval-toast', 'Rejected — waiting for the pending list to confirm', 'healthy', 'status']);
  assert.equal(t.showing(), 'write:w2', 'the toast does not touch the card on screen');
  assert.equal(Array.from(t.toastTimers.values())[0].ms, 4000);
  t.expireToast();
  assert.deepEqual([t.toasts(), t.state().toast], [[], null], 'the toast leaves on its timer');
  // w1 is still listed (the server has not dropped it yet): it does not come back as a card.
  await t.read();
  assert.equal(t.showing(), 'write:w2');
  assert.deepEqual(t.f.summary.getSnapshot().requests.items.map((i) => i.id), ['w1', 'w2']);
  t.card.dispose();
  assert.deepEqual(t.toasts(), []);
});

test('AP-5c §9.1 non-modal + ownership: no focus theft, labelled buttons, no new read; Actions lists pending first', async () => {
  const { actionsListRows } = await shellModule;
  const t = await acFixture({ write: [acWrite('w0', { status: 'approved' })] });
  t.composer.focus();
  const focusBefore = t.composer.focused;
  t.rows.write.push(acWrite('w1'));
  await t.read();
  assert.equal(t.showing(), 'write:w1');
  assert.equal(t.composer.focused, focusBefore, 'the Chat composer keeps focus');
  assert.ok(t.buttons().every((b) => b.focused === 0), 'the card takes no focus');
  assert.deepEqual(t.buttons().map((b) => [b.textContent, b.attributes['aria-label'] || null]),
    [['×', 'Dismiss — the request stays pending'], ['Reject', null], ['Approve', null], ['Details', null]]);
  assert.equal(cvFind(t.host, (n) => /backdrop|overlay/.test(n.className)).length, 0, 'no backdrop');
  const every = (ms) => Array.from(t.f.timers.timers.values()).filter((x) => x.ms === ms);
  assert.equal(every(10000).length, 1, 'still ONE 10 s pending cadence');
  const lists = t.f.access.lists.length;
  t.card.dismiss();
  await settle();
  assert.equal(t.f.access.lists.length, lists, 'the card never reads');

  const rows = actionsListRows(t.f.summary.getSnapshot().requests);
  assert.deepEqual(rows.map((r) => [r.key, r.state]), [['write:w1', 'pending'], ['write:w0', 'approved']]);
  assert.equal(rows[0].text, 'write · external_1 · ws/w1.txt');
  t.card.dispose();
  t.rows.write.push(acWrite('w9'));
  await t.read();
  assert.equal(t.showing(), null, 'dispose unsubscribed');
  t.f.summary.dispose();
});

test('AP-5c boot: the shell hosts the card under the header and lists requests in Actions; one AccessClient, no new read', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const page = shellPage();
  host.document.body.appendChild(page.byId('os-shell'));
  host.document.body.removeChild(host.tabs);
  host.document.body.removeChild(host.content);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? page.header : null);
  const writes = [acWrite('w0')];
  host.routes['/access/ops/pending'] = [200, { status: 'success', count: 1, pending_requests: writes }];
  host.routes['/access/ops/sessions/requests'] = [200, { requests: [] }];
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const by = (id) => host.document.getElementById(id);
    const card = by('approval-card');
    assert.ok(card, 'the shell created the card host');
    assert.equal(card.parentNode, page.header, 'anchored under the header');
    assert.equal(card.hidden, true, 'the first read opens no card');
    assert.deepEqual(by('actions-list').children.map((li) => li.attributes['data-key']), ['write:w0']);
    assert.equal(by('actions-popover').children.indexOf(by('actions-list')) + 1,
      by('actions-popover').children.indexOf(by('actions-open-governance')), 'the list sits before "Open Governance"');

    host.routes['/access/ops/pending'] = [200, { status: 'success', count: 2, pending_requests: [acWrite('w0'), acWrite('w1')] }];
    const badge = Array.from(host.intervals.values()).filter((x) => x.ms === 10000);
    assert.equal(badge.length, 1, 'one pending cadence');
    badge[0].fn();
    await settle();
    assert.equal(card.hidden, false);
    assert.equal(booted.approvalCard.getState().current.id, 'w1');
    host.routes['/access/ops/pending/w1/approve'] = [200, { outcome: 'executed', request_id: 'w1' }];
    const approve = cvFind(card, (n) => n.tagName === 'button' && n.textContent === 'Approve')[0];
    approve.dispatch('click');
    await settle();
    assert.deepEqual(host.fetched.filter(([m]) => m === 'POST').map(([, u]) => u), ['/access/ops/pending/w1/approve'],
      'the one AccessClient, once');
    assert.equal(booted.approvalCard.getState().outcome.kind, 'success');
    booted.dispose();
    assert.equal(card.hidden, true, 'dispose clears the card');
    await settle();
  });
});

test('AP-5c D5a component language: components.css is tokens-only; the card and Actions use .os-card/.os-btn/.os-badge; shell.css keeps their layout', async () => {
  const ui = path.join(__dirname, '..', '..');
  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.deepEqual(components.match(/#[0-9a-fA-F]{3,8}\b/g), null, 'no hex colour: tokens only');
  assert.ok(!components.includes('!important'), 'no !important');
  for (const cls of ['.os-card', '.os-btn', '.os-btn-primary', '.os-btn-secondary', '.os-btn-destructive', '.os-badge', '.os-popover']) {
    assert.ok(components.includes(`${cls} {`) || components.includes(`${cls}:`) || components.includes(`${cls}.`), cls);
  }
  for (const state of [':hover', ':focus-visible', ':active', ':disabled', '[aria-busy="true"]']) {
    assert.ok(components.includes(`.os-btn${state}`) || components.includes(`${state}:not`) || components.includes(state), state);
  }
  for (const gone of ['.os-button-primary', '.os-button-danger', '.os-button-quiet', '.os-card-facts', 'box-shadow: var(--os-shadow-overlay)']) {
    assert.ok(!shellCss.includes(gone), `${gone} left shell.css`);
  }
  assert.ok(html.indexOf('href="css/tokens.css?') < html.indexOf('href="css/components.css?')
    && html.indexOf('href="css/components.css?') < html.indexOf('href="css/shell.css?'), 'tokens, components, then shell layout');

  const t = await acFixture();
  t.rows.write.push(acWrite('w1'));
  await t.read();
  assert.deepEqual(t.buttons().map((b) => [b.textContent, b.className]), [
    ['×', 'os-btn os-btn-secondary os-btn-icon'],
    ['Reject', 'os-btn os-btn-destructive'],
    ['Approve', 'os-btn os-btn-primary'],
    ['Details', 'os-btn os-btn-secondary'],
  ]);
  const stateDd = cvFind(t.host, (n) => n.tagName === 'dd').find((n) => n.textContent === 'pending');
  assert.deepEqual([stateDd.className, stateDd.attributes['data-status']], ['os-badge', 'pending']);
  let release;
  t.setAnswer(() => new Promise((resolve) => { release = resolve; }));
  t.button('Approve').dispatch('click');
  assert.equal(t.host.hidden, true, 'E17c: no busy card, the card is closed');
  release({ outcome: 'executed' });
  await settle();
  const [toast] = t.toasts();
  assert.deepEqual([toast.className, toast.attributes['data-status']], ['os-toast approval-toast', 'healthy']);

  const page = shellPage();
  const { createShell } = await shellModule;
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: shellSummaryFake({ ...SH_OK,
    requests: { loaded: true, items: [{ id: 'w1', kind: 'write', state: 'pending', client: 'c', type: 'write', target: 'p' }],
      sources: { write: 'complete', session: 'complete' } } }) });
  shell.mount();
  assert.equal(shell.cardHost().className, 'os-approval-card os-card os-card-floating');
  const badge = cvFind(page.byId('actions-list'), (n) => /os-badge/.test(n.className))[0];
  assert.deepEqual([badge.textContent, badge.attributes['data-status']], ['pending', 'pending']);
  shell.dispose();
});

test('AP-6 D5a: chat.css is layout on tokens (0 hex, 0 !important, sized by the grid); Chat and the shell chrome wear the shared components', async () => {
  const ui = path.join(__dirname, '..', '..');
  const chatCss = fs.readFileSync(path.join(ui, 'css', 'chat.css'), 'utf8');
  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  for (const [name, css] of [['chat.css', chatCss], ['components.css', components]]) {
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${name}: no hex colour`);
    assert.ok(!css.includes('!important'), `${name}: no !important`);
  }
  assert.ok(!/100vh/.test(chatCss), 'F185-38: the view is sized by the workspace grid, not the viewport');
  // F185-47 (AP-7): the wrapper height is the shell's, once; no view keeps a copy.
  assert.match(shellCss, /\.os-workspace > \.panel-wrapper \{[^}]*height: 100%;/);
  assert.ok(!/panel-wrapper/.test(chatCss), 'chat.css keeps no wrapper rule');
  assert.match(chatCss, /grid-template-rows: auto auto minmax\(0, 1fr\) auto;/, 'header, notices, scrolling thread, composer');
  assert.match(chatCss, /\.chat-messages \{[^}]*overflow-y: auto;/);
  for (const general of ['.os-input', '.os-select', '.os-message', '.os-disclosure', '.os-callout', '.os-notice', '.os-meta', '.os-tag', '.os-pending', '.os-spinner', '.os-empty', '.os-count']) {
    assert.ok(components.includes(`${general} {`) || components.includes(`${general},`), general);
  }
  assert.ok(!/\.(os-)?chat-/.test(components), 'no chat-prefixed rule in components.css');
  for (const gone of ['.os-trigger {', '.os-trigger .pending-badge', '#service-tabs .service-tab.active {']) {
    assert.ok(!shellCss.includes(gone), `${gone} left shell.css (F185-43)`);
  }
  assert.match(html, /class="os-btn os-status-pill" id="system-trigger"/);
  assert.match(html, /class="os-btn os-btn-icon os-header-icon" id="actions-trigger"/);
  assert.match(html, /class="pending-badge os-count" id="pending-badge"/);
  assert.match(html, /class="os-rail-toggle os-btn os-btn-secondary" id="rail-toggle"/);

  const f = await chatViewFixture({ storeState: 'STARTING' });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const readiness = f.byId('chat-status-lamp').parentNode;
  assert.equal(readiness.attributes['data-status'], 'pending', 'coming up: pending shape');
  assert.equal(f.byId('chat-status-lamp').textContent, '', 'a shape, not an emoji');
  // X-3b: no "Chat" heading in the view; chat-identity is the identity group (the client tag).
  assert.deepEqual([cvFind(f.dom.root, (n) => /^h[1-6]$/.test(n.tagName)).length, f.byId('chat-identity').className],
    [0, 'chat-identity']);
  assert.deepEqual([f.byId('chat-new-chat').className, f.byId('chat-send').className, f.byId('chat-input').className,
    f.byId('chat-max-tokens').className, f.byId('chat-runtime-badge').className],
  ['os-btn os-btn-secondary', 'send-btn os-btn os-btn-primary os-btn-icon', 'chat-input os-input', 'max-tokens-select os-select',
    'runtime-badge os-tag']);
  f.store.set('READY');
  assert.equal(readiness.attributes['data-status'], 'healthy');
  f.store.set('STOPPED');
  assert.equal(readiness.attributes['data-status'], 'info', 'stopped is information, not a failure');
  f.store.set('READY');
  f.byId('chat-input').value = 'hi';
  await f.byId('chat-send').dispatch('click');
  assert.equal(f.byId('chat-send').attributes['aria-busy'], 'true', 'a pending send shows on the button');
  const loading = f.byId('chat-loading-message');
  assert.deepEqual([loading.className, loading.attributes['data-role']], ['message assistant os-message os-message-panel', 'assistant']);
  // F185-65: the worker's wait is one notice row: a pending badge and the elapsed time.
  const row = cvByClass(loading, 'worker-loading')[0];
  assert.deepEqual([row.className, row.attributes['data-status'], row.attributes.role], ['worker-loading os-notice', 'pending', 'status']);
  assert.deepEqual(row.children.map((n) => [n.className, n.attributes['data-status'] || null]),
    [['os-badge', 'pending'], ['os-meta', null]]);
  f.m2.executes[0].d.resolve({ content: 'ok' });
  await cvFlush();
  assert.equal(f.byId('chat-send').attributes['aria-busy'], 'false');
  const reply = f.bubbles().at(-1);
  assert.equal(reply.attributes['data-role'], 'assistant');
  assert.deepEqual(cvFind(reply, (n) => /copy-btn/.test(n.className)).map((n) => n.className), ['copy-btn os-btn os-btn-icon']);

  const page = shellPage();
  const tab = cvNode(page.doc, 'button');
  tab.className = 'service-tab';
  page.byId('service-tabs').appendChild(tab);
  const { createShell } = await shellModule;
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: shellSummaryFake(SH_OK) });
  shell.mount();
  assert.deepEqual([tab.classList.contains('os-btn'), tab.classList.contains('os-btn-secondary')], [true, true],
    'rail items wear the shared button (F185-43)');
  shell.dispose();
});

// --- BL-185 AP-7: Governance on the component language; one outcome wording ----

test('AP-7 D5a: governance.css is layout on tokens; the view wears only shared components and its own hooks; one wrapper rule', async () => {
  const ui = path.join(__dirname, '..', '..');
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  const govCss = read('css/governance.css');
  const components = read('css/components.css');
  const view = read('js/views/governance/governance-view.js');
  for (const [name, css] of [['governance.css', govCss], ['components.css', components]]) {
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${name}: no hex colour`);
    assert.ok(!css.includes('!important'), `${name}: no !important`);
  }
  assert.ok(!/\.(os-)?gov(ernance)?-/.test(components), 'no governance-prefixed rule in components.css');
  // `hidden` must win over a component's display (browser check, AP-7).
  assert.match(components, /\.os-callout\[hidden\],[\s\S]*?\{ display: none; \}/);
  assert.match(govCss, /\.governance-content\[hidden\] \{ display: none; \}/);
  for (const general of ['.os-table', '.os-code', '.os-toast', '.os-modal-backdrop', '.os-callout[data-status="info"]']) {
    assert.ok(components.includes(general), general);
  }
  // No Runtime class and no legacy base.css class is worn by Governance markup.
  const markup = view.replace(/^\s*(\/\/|\*).*$/gm, '');
  for (const legacy of ['runtime-card', 'runtime-feedback', 'feedback-', 'param-group', 'param-row', 'runtime-profile',
    'action-approve', 'action-deny', 'header-btn', 'empty-text', 'error-text', 'info-text', 'warning-text',
    'loading-text', 'toast-']) {
    assert.ok(!markup.includes(legacy), `governance-view.js still wears ${legacy}`);
  }
  // F185-47: exactly one wrapper-height rule, in the shell.
  const cssDir = path.join(ui, 'css');
  const wrapperRules = fs.readdirSync(cssDir).filter((n) => n.endsWith('.css'))
    .flatMap((n) => [...fs.readFileSync(path.join(cssDir, n), 'utf8').matchAll(/\.panel-wrapper[^{]*\{([^}]*)\}/g)]
      .filter(([, body]) => /(?:^|;)\s*height:/.test(body)).map(() => n));
  assert.deepEqual(wrapperRules, ['shell.css']);
});

test('AP-8 D5a: runtime-launch.css and base.css are tokens-only; Runtime wears the shared components; base.css is reset + text (F185-50)', async () => {
  const ui = path.join(__dirname, '..', '..');
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  const launchCss = read('css/runtime-launch.css');
  const baseCss = read('css/base.css');
  const components = read('css/components.css');
  const view = read('js/views/runtime/runtime-view.js');
  for (const [name, css] of [['runtime-launch.css', launchCss], ['base.css', baseCss], ['components.css', components]]) {
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${name}: no hex colour`);
    assert.ok(!css.includes('!important'), `${name}: no !important`);
  }
  assert.ok(!/\.(os-)?(runtime|rtl|deploy|control|param|lamp|ollama)-|\.btn-/.test(components), 'no runtime-prefixed rule in components.css');
  for (const general of ['.os-strip {', '.os-notice[data-status="offline"]', '.os-callout[data-status="healthy"]']) {
    assert.ok(components.includes(general), general);
  }
  // F185-50: base.css keeps the reset and the body text, nothing a view wears.
  const baseRules = baseCss.replace(/\/\*[\s\S]*?\*\//g, '').match(/[^{}]+(?=\{)/g).map((s) => s.trim());
  assert.deepEqual(baseRules, ['*', 'html, body', 'body']);
  assert.match(baseCss, /body \{[\s\S]*?background: var\(--os-color-backdrop\);[\s\S]*?color: var\(--os-color-text\);/);
  // Runtime keeps its layout hooks: the Router pin, the floating tooltip, a selectable deploy separator.
  assert.ok(launchCss.includes('.control-axis .control-diagnostic'));
  assert.match(launchCss, /\.param-tooltip \{[^}]*position: fixed;/);
  const sep = launchCss.slice(launchCss.indexOf('.deploy-axis .deploy-sep'), launchCss.indexOf('}', launchCss.indexOf('.deploy-axis .deploy-sep')));
  assert.ok(sep && !sep.includes('user-select'), 'the "·" separator stays selectable');
  // The view wears the component language and no legacy base.css class.
  const markup = view.replace(/^\s*(\/\/|\*).*$/gm, '');
  for (const worn of ['runtime-card os-card','os-btn os-btn-primary', 'os-btn os-btn-destructive', 'os-btn os-btn-secondary',
    'os-badge', 'os-status-icon', 'deploy-axis os-strip', 'control-axis os-strip', 'os-select', 'os-notice', 'os-callout',
    'param-group os-disclosure', 'os-code', 'os-empty']) {
    assert.ok(markup.includes(worn), `runtime-view.js wears ${worn}`);
  }
  for (const legacy of ['empty-text', 'header-btn', 'action-approve', 'action-deny', 'loading-text', 'error-text', "'info-icon'", 'toast-']) {
    assert.ok(!markup.includes(legacy), `runtime-view.js still wears ${legacy}`);
  }
});

test('AP-7 F185-40: one outcome wording table; the card and Governance read it, neither keeps its own', async () => {
  const ui = path.join(__dirname, '..');
  const wording = await import(apUrl('shared/outcome-wording.js'));
  const { outcomeLine } = await approvalCardModule;
  for (const file of ['views/governance/governance-view.js', 'app/approval-card.js']) {
    const src = fs.readFileSync(path.join(ui, file), 'utf8').replace(/^\s*(\/\/|\*).*$/gm, '');
    for (const phrase of ['not confirmed', 'waiting for the pending list', 'accepted, not finished', 'Not applied', 'refused by the server']) {
      assert.ok(!src.includes(phrase), `${file} keeps a private sentence: ${phrase}`);
    }
    assert.match(src, /from '\.\.\/(\.\.\/)?shared\/outcome-wording\.js'/, `${file} imports the shared table`);
  }
  const cases = [
    ['approve', { kind: 'terminal_success', status: null, body: { outcome: 'executed' }, message: null },
      'success', 'Approved — waiting for the pending list to confirm'],
    ['approve', { kind: 'in_progress', status: null, body: { outcome: 'created' }, message: null },
      'pending', 'Approval accepted, not finished yet (created)'],
    ['approve', { kind: 'unconfirmed', status: null, body: { outcome: 'rejected', reason: 'gate' }, message: null },
      'unconfirmed', 'Approval not confirmed: refused by the server — gate'],
    ['reject', { kind: 'unconfirmed', status: 404, body: { reason: 'Request not found' }, message: 'HTTP 404' },
      'unconfirmed', 'Rejection not confirmed: not found (HTTP 404) — Request not found'],
    ['reject', { kind: 'conflict', status: 409, body: { outcome: 'not_pending', resolved_by: 'external_2' }, message: 'HTTP 409' },
      'conflict', 'Not applied: already resolved by external_2'],
    ['reject', { kind: 'unconfirmed', status: 504, body: null, message: 'timeout' },
      'unconfirmed', 'Rejection not confirmed: HTTP 504 — timeout'],
    ['reject', { kind: 'unconfirmed', status: 503, body: null, message: 'HTTP 503' },
      'unconfirmed', 'Rejection not confirmed: HTTP 503'],
    ['reject', { kind: 'unconfirmed', status: null, body: { status: 'ok', denied: false }, message: null },
      'unconfirmed', 'Rejection not confirmed: nothing was denied'],
  ];
  for (const [action, outcome, kind, text] of cases) {
    assert.deepEqual(wording.outcomeMarker(action, outcome), { kind, text }, text);
    assert.deepEqual(outcomeLine(action, outcome), { kind, text }, 'the card says the same');
    assert.ok(wording.OUTCOME_BADGE_STATUS[kind], `${kind} has a badge status`);
  }
  assert.deepEqual(new Set(Object.values(wording.OUTCOME_BADGE_STATUS)).size, 5, 'five distinct badge states');
});

// --- BL-185 AP-X-2a: polish round 1 (PL review 2026-11-07) ----------------------

test('AP-X-2a F185-63 markdown.js: the subset becomes DOM; script, img onerror and javascript: links stay text; fences keep whitespace', async () => {
  const md = await import(apUrl('shared/markdown.js'));
  const { doc } = cvDom();
  const reply = [
    '## Plan', '', 'Use **bold**, *italic*, `x < y` and [docs](https://example.test/a_(b)).',
    'Second line <img src=x onerror=alert(1)>', '', '- one', '- two', '  still two', '', '3. three', '4. four', '',
    '<script>alert("x")</script>', '[click](javascript:alert(1))', 'snake_case_name stays', '',
    '```py', '  def f():', '\treturn "<b>"', '```',
  ].join('\n');
  const root = md.renderMarkdown(doc, reply);
  assert.equal(root.className, 'os-prose');
  assert.deepEqual(root.children.map((n) => n.tagName), ['h4', 'p', 'ul', 'ol', 'p', 'pre']);
  const tags = new Set(cvFind(root, () => true).map((n) => n.tagName));
  for (const banned of ['script', 'img', 'a', 'iframe']) assert.ok(!tags.has(banned), `no <${banned}> element`);
  assert.equal(cvFind(root, (n) => n.innerHTML).length, 0, 'nothing is written through innerHTML');
  const text = cvText(root);
  assert.ok(text.includes('<script>alert("x")</script>'), 'the script is shown as text');
  assert.ok(text.includes('<img src=x onerror=alert(1)>'), 'the img is shown as text');
  assert.ok(text.includes('click (javascript:alert(1))'), 'a javascript: link is text, never an href');
  assert.ok(text.includes('docs (https://example.test/a_(b))'), 'balanced parentheses in a target');
  assert.ok(text.includes('snake_case_name stays'), 'intraword underscores are not italic');
  assert.deepEqual(cvFind(root, (n) => n.tagName === 'strong' || n.tagName === 'em').map((n) => [n.tagName, cvText(n)]),
    [['strong', 'bold'], ['em', 'italic']]);
  assert.deepEqual(cvFind(root, (n) => n.tagName === 'code' && n.className === 'os-code').map(cvText), ['x < y']);
  const [ul, ol] = [root.children[2], root.children[3]];
  assert.deepEqual(ul.children.map(cvText), ['one', 'twostill two']);
  assert.equal(ul.children[1].children[1].tagName, 'br', 'a continuation line is a line break in its item');
  assert.deepEqual([ol.attributes.start, ol.children.map(cvText)], ['3', ['three', 'four']]);
  const pre = root.children[5];
  assert.deepEqual([pre.className, pre.attributes['data-lang'], pre.children[0].textContent],
    ['os-prose-code', 'py', '  def f():\n\treturn "<b>"'], 'whitespace kept byte for byte');
  // Pure parser, no DOM: an unclosed fence runs to the end; a lone * is text.
  assert.deepEqual(md.parseMarkdown('```\nno end'), [{ type: 'code', lang: '', text: 'no end' }]);
  assert.deepEqual(md.parseInline('2 * 3 = 6'), [{ type: 'text', text: '2 * 3 = 6' }]);
  assert.deepEqual(md.parseInline('\\*not em\\*'), [{ type: 'text', text: '*not em*' }]);
});

test('AP-X-2a chat: the header names the device and posts no runtime notice; replies are prose; the budget is "Response length" with help per option', async () => {
  const f = await chatViewFixture({ storeState: 'STARTING' });
  f.view.mount(f.dom.root);
  const device = cvByClass(f.dom.root, 'chat-device')[0];
  assert.deepEqual([device.textContent, device.title], ['internal_2', 'internal_2'], 'no display name: the slot id');
  f.store.getSlots = () => [{ slot_id: 'internal_3', display_name: 'Bench' }, { slot_id: 'internal_2', display_name: 'Spark' }];
  f.view.activate({ isCurrent: () => true });
  assert.deepEqual([device.textContent, device.title, device.className], ['Spark', 'internal_2', 'chat-device os-tag'],
    'F185-60: the store slot display name (Access /ops/clients); X-3b: the client tag');
  // F185-61: state changes are the header's; the thread and its notices stay quiet.
  for (const state of ['CHECKING', 'WARMING', 'READY', 'STOPPING', 'STOPPED', 'ERROR', 'READY']) f.store.set(state);
  assert.equal(cvByClass(f.byId('chat-system-messages'), 'system-message').length, 0, 'no runtime-status notice');
  assert.equal(f.byId('chat-status-text').textContent, 'model-a');
  // F185-66.
  const budget = cvByClass(f.dom.root, 'chat-budget')[0];
  assert.deepEqual([budget.tagName, budget.textContent, budget.children[0]], ['label', 'Response length', f.byId('chat-max-tokens')]);
  assert.equal(budget.style.display, '', 'shown with the worker-capable profile');
  assert.deepEqual(f.byId('chat-max-tokens').children.map((o) => [o.value, Boolean(o.title)]),
    [['', true], ['2048', true], ['4096', true], ['8192', true], ['16384', true]]);
  assert.equal(f.byId('chat-max-tokens').children[0].title, f.MAX_TOKEN_HELP['']);
  f.byId('chat-max-tokens').value = '8192';
  f.byId('chat-max-tokens').dispatch('change');
  assert.equal(f.byId('chat-max-tokens').title, f.MAX_TOKEN_HELP[8192], 'the help line follows the choice');
  assert.equal(f.MAX_TOKENS_LABEL, 'Response length');
  // F185-63/67: a reply is prose built from text nodes.
  f.byId('chat-input').value = 'explain';
  await f.byId('chat-send').dispatch('click');
  f.m2.executes[0].d.resolve({ content: '# Title\n\n- a\n- b\n\n```\n<b>x</b>\n```' });
  await cvFlush();
  const body = cvByClass(f.bubbles().at(-1), 'os-prose')[0];
  assert.deepEqual(body.children.map((n) => n.tagName), ['h3', 'ul', 'pre']);
  assert.equal(cvText(body.children[2]), '<b>x</b>');
  // The operator's own message stays plain text.
  assert.match(f.bubbles().find((b) => b.attributes['data-role'] === 'user').innerHTML,
    /<div class="message-content os-message-body">explain<\/div>/);
  f.store.set('STOPPED');
  assert.equal(budget.style.display, 'none', 'the label hides with its select');
});

test('AP-X-2a D5a: five sheets stay tokens-only; E17b is the secondary rule; sections and prose are shared, unprefixed rules', async () => {
  const ui = path.join(__dirname, '..', '..');
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  for (const sheet of ['css/components.css', 'css/chat.css', 'css/governance.css', 'css/runtime-launch.css', 'css/base.css']) {
    const css = read(sheet);
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${sheet}: no hex colour`);
    assert.ok(!css.includes('!important'), `${sheet}: no !important`);
  }
  const components = read('css/components.css');
  const at = components.indexOf('.os-btn-secondary {');
  const secondary = components.slice(at, components.indexOf('}', at));
  assert.match(secondary, /background: color-mix\(/, 'E17b: a faint surface at rest');
  assert.match(secondary, /box-shadow: inset 0 0 0 1px /, 'E17b: a subtle outline at rest');
  assert.match(components, /\.os-btn-secondary\.os-btn-icon,\s*\.os-rail \.os-btn-secondary \{\s*background: transparent;\s*box-shadow: none;/);
  for (const general of ['.os-section {', '.os-section-head {', '.os-subsection {', '.os-prose {', '.os-prose-code {', '.os-toast[data-status="pending"]']) {
    assert.ok(components.includes(general), general);
  }
  assert.ok(!/\.(os-)?(chat|gov(ernance)?|runtime|rtl|deploy|control|param|lamp|ollama)-|\.btn-/.test(components), 'no view-prefixed rule');
  const chatView = read('js/views/chat/chat-view.js');
  assert.ok(!chatView.includes('_statusChange'), 'F185-61: the transition notices are gone');
  assert.ok(!/\.innerHTML = [^;]*(rest|answer|final_answer)\b/.test(chatView), 'reply text never reaches innerHTML');
});

// --- BL-185 AP-X-2b-1: premium refinement (tokens, depth, shell) -------------

test('AP-X-2b-1 status pill: one word per aggregate state from Router + Access only; unknown is never online', async () => {
  const { systemAggregate, createShell } = await shellModule;
  const on = { state: 'online', reason: '' };
  const load = { state: 'loading', reason: 'waiting for the first health read' };
  const off = { state: 'offline', reason: 'HTTP 503' };
  const stale = { state: 'offline', reason: 'runtime status could not be read through the Router' };
  const ready = { state: 'online', reason: 'Heavy READY' };
  const cases = [
    [{ router: on, access: on }, 'ok', 'Online'],
    [{ router: on, access: off }, 'degraded', 'Degraded'],
    [{ router: stale, access: on }, 'degraded', 'Degraded'],
    [{ router: stale, access: load }, 'degraded', 'Degraded'],
    [{ router: stale, access: off }, 'offline', 'Offline'],
    [{ router: on, access: load }, 'unknown', 'Unknown'],
    [{ router: load, access: on }, 'unknown', 'Unknown'],
    [{ router: load, access: load, runtime: ready }, 'unknown', 'Unknown'],
    [{ router: on, access: load, runtime: ready }, 'unknown', 'Unknown'],
    [null, 'unknown', 'Unknown'],
  ];
  for (const [snap, status, label] of cases) {
    assert.deepEqual(systemAggregate(snap), { status, label }, JSON.stringify(snap));
  }
  assert.equal(systemAggregate({ router: on, access: on, runtime: { state: 'offline', reason: 'no runtime is active' } }).label,
    'Online', 'online names the global services, never model readiness');

  const page = shellPage();
  const gov = cvNode(page.doc, 'button');
  gov.setAttribute('data-panel-id', 'governance');
  page.byId('service-tabs').appendChild(gov);
  const summary = shellSummaryFake({ ...SH_OK, access: load });
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: summary, navigate: () => {} });
  shell.mount();
  const pill = page.byId('system-trigger');
  for (const [snap, status, label] of cases.slice(0, 7)) {
    summary.emit({ ...SH_OK, ...snap });
    assert.deepEqual([pill.attributes['data-status'], page.byId('system-label').textContent], [status, label]);
    assert.equal(pill.attributes['aria-label'], `System: ${label}. Show system details`);
  }
  assert.equal(summary.reads, 1, 'no read of its own');

  const [count] = cvFind(gov, (n) => n.className === 'os-rail-count os-count');
  assert.equal(count.attributes['aria-hidden'], 'true');
  summary.emit({ ...SH_OK, pending: { completeness: 'complete', text: '3', hidden: false } });
  assert.deepEqual([count.hidden, count.textContent, count.attributes['data-completeness']], [false, '3', 'complete']);
  summary.emit({ ...SH_OK, pending: { completeness: 'unknown', text: '?', hidden: false } });
  assert.deepEqual([count.hidden, count.textContent, count.attributes['data-completeness']], [false, '?', 'unknown'],
    'unknown stays ?, never a 0');
  summary.emit({ ...SH_OK, pending: { completeness: 'truncated', text: '100+', hidden: false } });
  assert.deepEqual([count.hidden, count.textContent, count.attributes['data-completeness']], [false, '100+', 'truncated']);
  summary.emit({ ...SH_OK, pending: { completeness: 'complete', text: '0', hidden: true } });
  assert.equal(count.hidden, true);
  shell.dispose();
});

test('AP-X-2b-1 header: the bell is the Actions trigger; Settings / Help / Profile are visible, not focusable, without handler', async () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const header = html.slice(html.indexOf('<header'), html.indexOf('</header>'));
  assert.match(header, /<button type="button" class="os-btn os-btn-icon os-header-icon" id="actions-trigger" data-icon="bell"/);
  assert.match(header, /id="actions-trigger"[^>]*>\s*<span class="pending-badge os-count" id="pending-badge"/,
    'the pending count is the bell\'s dot');
  for (const name of ['settings', 'help', 'profile']) {
    const at = header.indexOf(`data-icon="${name}"`);
    assert.ok(at > 0, `${name} icon present`);
    const tag = header.slice(header.lastIndexOf('<button', at), header.indexOf('>', at) + 1);
    assert.match(tag, /aria-disabled="true"/, `${name}: aria-disabled`);
    assert.match(tag, /tabindex="-1"/, `${name}: not in the tab order`);
    assert.match(tag, /title="Planned"/, `${name}: says planned`);
    assert.ok(!/\sid="|\sonclick=|\shref=/.test(tag), `${name}: no id, inline handler or link to bind`);
  }
  assert.equal((header.match(/aria-disabled="true"/g) || []).length, 3, 'exactly the three reserved icons');
  const code = ['js/app/shell.js', 'js/app/entry.js', 'js/app/status-summary.js']
    .map((rel) => fs.readFileSync(path.join(ui, rel), 'utf8').replace(/^\s*(\/\/|\*).*$/gm, '')).join('\n');
  assert.ok(!/data-icon|aria-disabled|['"](settings|help|profile)['"]/i.test(code), 'no module reaches the reserved icons');
  const { SHELL_IDS } = await shellModule;
  assert.ok(!Object.values(SHELL_IDS).some((id) => /settings|help|profile/i.test(id)));
  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  assert.match(components, /\.os-btn\[aria-disabled="true"\],\s*\.os-btn\[aria-disabled="true"\]:hover \{[^}]*cursor: default;/,
    'reserved: no hover, no pointer');
  assert.match(components, /\.os-btn-icon \{[^}]*width: var\(--os-icon-button\);[^}]*height: var\(--os-icon-button\);/);
  const tokens = fs.readFileSync(path.join(ui, 'css', 'tokens.css'), 'utf8');
  assert.match(tokens, /--os-icon-button: 32px;/);
});

test('AP-X-2b-1 D5a: every sheet but tokens.css has 0 hex, 0 !important, no colour function; gradients and shadows are tokens', () => {
  const ui = path.join(__dirname, '..', '..');
  const dir = path.join(ui, 'css');
  const sheets = fs.readdirSync(dir).filter((f) => f.endsWith('.css')).sort();
  assert.ok(sheets.length >= 7 && sheets.includes('tokens.css') && sheets.includes('shell.css'));
  for (const sheet of sheets.filter((f) => f !== 'tokens.css')) {
    const css = fs.readFileSync(path.join(dir, sheet), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${sheet}: no hex colour`);
    assert.ok(!css.includes('!important'), `${sheet}: no !important`);
    assert.deepEqual(css.match(/\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(/g), null, `${sheet}: no colour function`);
    assert.deepEqual(css.match(/gradient\(/g), null, `${sheet}: a gradient is a token`);
    for (const [, value] of css.matchAll(/box-shadow:\s*([^;]+);/g)) {
      const rest = value.replace(/var\(--[\w-]+\)|color-mix\([^()]*(\([^()]*\)[^()]*)*\)|currentColor|transparent|inset|none|-?\d+(\.\d+)?(px)?|[\s,]/g, '');
      assert.equal(rest, '', `${sheet}: box-shadow "${value.trim()}" is built from tokens`);
    }
  }
  const tokens = fs.readFileSync(path.join(dir, 'tokens.css'), 'utf8');
  for (const name of ['--os-bg-app: #0B1220;', '--os-brand-coral: #FF6B6B;', '--os-destructive:', '--os-accent-amber:',
    '--os-accent-green:', '--os-elev-1:', '--os-elev-2:', '--os-elev-3:', '--os-edge-top:', '--os-edge-bottom:',
    '--os-gradient-panel:', '--os-gradient-primary:', '--os-focus-glow:', '--os-text-xs: 12px;', '--os-text-xl: 20px;',
    '--os-weight-bold: 700;', '--os-r-sm: 8px;', '--os-r-md: 10px;', '--os-r-lg: 14px;']) {
    assert.ok(tokens.includes(name), name);
  }
  assert.ok(tokens.indexOf('--os-destructive:') !== tokens.indexOf('--os-brand-coral:'), 'destructive is its own token');
  assert.match(tokens, /--os-font-ui: "Inter", /, 'Inter first, only if installed');
  assert.ok(!/@font-face|@import/.test(tokens), 'no font download');

  const components = fs.readFileSync(path.join(dir, 'components.css'), 'utf8');
  const rule = (sel) => {
    const at = components.indexOf(`${sel} {`);
    assert.ok(at >= 0, sel);
    return components.slice(at, components.indexOf('}', at));
  };
  assert.match(rule('.os-card'), /box-shadow: var\(--os-elev-1\);/, 'cards are elev-1');
  assert.match(rule('.os-window'), /box-shadow: var\(--os-elev-2\);/, 'the workspace window is elev-2');
  assert.match(rule('.os-popover'), /box-shadow: var\(--os-elev-3\);/, 'popovers are elev-3');
  assert.match(rule('.os-card.os-card-floating'), /box-shadow: var\(--os-elev-3\);/);
  assert.match(rule('.os-toast'), /box-shadow: var\(--os-elev-3\);/);
  assert.match(rule('.os-section'), /background: var\(--os-gradient-panel\);/, 'X-2b-3: section panels are elev-1');
  assert.match(rule('.os-section'), /box-shadow: var\(--os-elev-1\);/);
  assert.match(rule('.os-btn-primary'), /background: var\(--os-gradient-primary\);[\s\S]*color: var\(--os-color-on-accent\);/,
    'primary: gradient with the dark-navy label');
  assert.match(rule('.os-btn-destructive'), /color: var\(--os-destructive\);/);
  assert.match(rule('.os-count'), /background: var\(--os-accent-amber\);/);
  assert.match(components, /\*\/\s*\.os-select \{[^}]*appearance: none;[^}]*background-image: var\(--os-icon-chevron\);/);
  assert.match(components, /\.os-input:focus-visible,\s*\.os-select:focus-visible \{[^}]*box-shadow: var\(--os-focus-glow\);/);
  assert.match(rule('.os-badge'), /min-height: var\(--os-pill-height\);/, 'badge: a 22 px pill');
  assert.match(rule('.os-badge'), /border-radius: 11px;/);
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  assert.match(html, /<main class="os-workspace os-window" id="service-content">/);
  const shellCss = fs.readFileSync(path.join(dir, 'shell.css'), 'utf8');
  assert.match(shellCss, /\.os-shell \{[^}]*background: var\(--os-bg-app\);/, 'the app background is behind everything');
  assert.match(shellCss, /\.os-rail \.os-btn\.active \{[^}]*background: var\(--os-material-rail\);[^}]*box-shadow: var\(--os-material-rail-shadow\);/);
  assert.match(tokens, /--os-material-rail-shadow:[^;]*inset 3px 0 0 var\(--os-color-accent\);/,
    'Organic Continuity keeps the solid accent selection indicator');
});

test('AP-X-2b-1 wave: CSS only, between brand and actions, opacity <= .5, no pointer events, no motion', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const brand = html.indexOf('class="os-brand"');
  const wave = html.indexOf('<span class="os-header-wave" aria-hidden="true"></span>');
  const actions = html.indexOf('class="os-header-actions"');
  assert.ok(brand > 0 && brand < wave && wave < actions, 'its own cell: never over the logo, the pill or the icons');
  const at = shellCss.indexOf('.os-header-wave {');
  const rule = shellCss.slice(at, shellCss.indexOf('}', at));
  assert.match(rule, /pointer-events: none;/);
  assert.match(rule, /background: var\(--os-gradient-wave\);/);
  const opacity = Number((/opacity: ([\d.]+);/.exec(rule) || [])[1]);
  assert.ok(opacity > 0 && opacity <= 0.5, `opacity ${opacity}`);
  assert.ok(!/animation|transition/.test(rule), 'no motion');
  assert.match(rule, /flex: 1 1 auto;[\s\S]*min-width: 0;/, 'responsive: it takes the free band and shrinks to nothing');
  assert.ok(!/url\(/.test(rule) && !fs.existsSync(path.join(ui, 'assets', 'header-wave.svg')), 'no asset file this slice');
});

// --- BL-185 AP-X-2b-2: premium refinement (Chat) ------------------------------

test('AP-X-2b-2 chat: an avatar per speaker; Os replies (the wait included) stand on the tinted panel; the operator\'s do not', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const avatarOf = (bubble) => bubble.children.filter((n) => n.className === 'os-avatar');
  f.byId('chat-input').value = 'hello';
  await f.byId('chat-send').dispatch('click');
  const loading = f.byId('chat-loading-message');
  assert.ok(/(^| )os-message-panel( |$)/.test(loading.className), 'the wait stands in the reply surface');
  const [waitAvatar] = avatarOf(loading);
  assert.deepEqual([waitAvatar.attributes['data-role'], waitAvatar.attributes['aria-hidden']], ['assistant', 'true']);
  assert.ok(cvByClass(loading, 'worker-loading').length === 1, 'the worker row is inside the reply surface');
  f.m2.executes[0].d.resolve({ final_answer: '## Plan\n\n- one\n- two', termination: 'completed', diagnostics: {} });
  await cvFlush();
  const user = f.bubbles().find((b) => b.attributes['data-role'] === 'user');
  const reply = f.bubbles().at(-1);
  const [userAvatar] = avatarOf(user);
  assert.deepEqual([userAvatar.attributes['data-role'], userAvatar.attributes['aria-hidden'], userAvatar.children.length],
    ['user', 'true', 0], 'the operator: an outline glyph (CSS), no text');
  assert.ok(!/os-message-panel/.test(user.className), 'the operator\'s message is the compact bubble, not the panel');
  const [osAvatar] = avatarOf(reply);
  assert.equal(osAvatar.attributes['data-role'], 'assistant');
  assert.deepEqual(osAvatar.children.map((n) => [n.tagName, n.className, n.attributes.alt]), [['img', 'os-avatar-img', 'Os']],
    'X-2b-0b: the approved Ouroboros symbol replaces the text mark');
  assert.ok(/(^| )os-message-panel( |$)/.test(reply.className), 'the Os reply carries the tinted panel');
  assert.equal(avatarOf(reply).length, 1, 'one avatar per message');
  assert.deepEqual(cvByClass(reply, 'os-prose')[0].children.map((n) => n.tagName), ['h4', 'ul'],
    'the reply is still the Markdown subset');
  assert.deepEqual(f.session.getSnapshot().arrivals, [], 'the arrival is still acknowledged');
});

test('AP-X-2b-2 chat: Copy and Send are glyph icon buttons whose words stay their accessible names', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const send = f.byId('chat-send');
  // X-3b: Send is an inline SVG paper plane; its accessible name is the aria-label.
  assert.deepEqual([send.className, send.attributes['aria-label'], send.children.map((n) => n.tagName), send.title],
    ['send-btn os-btn os-btn-primary os-btn-icon', 'Send', ['svg'], 'Send (Enter)'], 'send: the primary icon button');
  f.byId('chat-input').value = 'copy me';
  await f.byId('chat-send').dispatch('click');
  f.m2.executes[0].d.resolve({ final_answer: 'done', termination: 'completed', diagnostics: {} });
  await cvFlush();
  for (const bubble of f.bubbles()) {
    const [copy] = cvByClass(bubble, 'copy-btn');
    assert.deepEqual([copy.className, copy.attributes['data-glyph'], copy.attributes.type, copy.textContent, copy.title],
      ['copy-btn os-btn os-btn-icon', 'copy', 'button', 'Copy', 'Copy message'], bubble.attributes['data-role']);
  }
  const [copy] = cvByClass(f.bubbles().at(-1), 'copy-btn');
  copy.dispatch('click');
  await cvFlush();
  assert.deepEqual([copy.textContent, copy.attributes['data-glyph']], ['Copied!', 'check'], 'the name says it, the glyph follows');
  f.timers.tick(1500);
  assert.deepEqual([copy.textContent, copy.attributes['data-glyph']], ['Copy', 'copy']);
  assert.deepEqual(f.timers.copied, ['done']);
});

test('AP-X-2b-2 chat: English budget label and help (F185-72); the composer is the shared Focus surface; no new storage, read or timer', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  assert.equal(f.MAX_TOKENS_LABEL, 'Response length');
  const select = f.byId('chat-max-tokens');
  assert.equal(select.attributes['aria-label'], 'Response length (max output tokens)');
  assert.equal(cvByClass(f.dom.root, 'chat-budget')[0].textContent, 'Response length');
  for (const help of Object.values(f.MAX_TOKEN_HELP)) {
    assert.ok(/^[\x20-\x7E]+$/.test(help), `English help: ${help}`);
  }
  assert.equal(cvByClass(f.dom.root, 'chat-input-area')[0].className, 'chat-input-area os-composer');

  const ui = path.join(__dirname, '..', '..');
  const view = fs.readFileSync(path.join(ui, 'js', 'views', 'chat', 'chat-view.js'), 'utf8');
  const code = view.replace(/^\s*(\/\/|\*).*$/gm, '');
  assert.ok(!/Antwortl|[äöüß]/.test(view), 'no German left in the view');
  assert.ok(!/localStorage|sessionStorage|indexedDB|fetch\(|XMLHttpRequest/.test(code), 'no storage or read of its own');
  assert.equal((code.match(/p\.setInterval\(/g) || []).length, 3, 'the same three timers (resume, elapsed, copy reset)');
  const imports = (view.match(/^import .* from '([^']+)';/gm) || []);
  assert.deepEqual(imports, ["import { renderMarkdown } from '../../shared/markdown.js';"], 'no new module dependency');

  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  const chatCss = fs.readFileSync(path.join(ui, 'css', 'chat.css'), 'utf8');
  const rule = (css, sel) => {
    const at = css.indexOf(`${sel} {`);
    assert.ok(at >= 0, sel);
    return css.slice(at, css.indexOf('}', at));
  };
  const tint = /background: color-mix\(in srgb, var\(--os-color-surface\) (\d+)%, var\(--os-color-accent\)\);/
    .exec(rule(components, '.os-message.os-message-panel'));
  assert.ok(tint && Number(tint[1]) >= 92, 'E18: a light tint (>= 92 % panel), calm on long replies');
  assert.match(rule(components, '.os-prose-code'), /background: var\(--os-color-backdrop\);/, 'code keeps its own surface');
  assert.match(rule(components, '.os-avatar'), /width: var\(--os-logo-size\);[\s\S]*border-radius: 50%;/);
  assert.match(rule(components, '.os-composer'), /border-radius: var\(--os-r-lg\);/,
    'Organic Continuity: bounded reading/composer surface, shared geometry');
  assert.match(components, /\.os-composer:focus-within \{[^}]*var\(--os-focus-glow\)/, 'the pill shows the field\'s focus');
  assert.match(components, /\.os-btn\[data-glyph\] \{ font-size: 0; \}/);
  assert.ok(!/\[data-role="assistant"\] \{\s*padding-left: var\(--os-space-4\);\s*box-shadow: inset 2px/.test(components),
    'the E17a marker is replaced by the panel');
  assert.ok(!chatCss.includes('#chat-loading-message'), 'the wait keeps the reply surface');
  assert.ok(!/\.(os-)?chat-/.test(components), 'no chat-prefixed rule in components.css');
});

// --- BL-185 AP-X-2b-3: premium refinement (Governance, Runtime, card) ---------

test('AP-X-2b-3 card: the outcome toast stands in the upper-right region that follows the card host (F185-71), never at the bottom', async () => {
  const { TOAST_REGION_CLASS } = await approvalCardModule;
  assert.equal(TOAST_REGION_CLASS, 'os-toast-region approval-toast-region');
  const t = await acFixture();
  const header = cvNode(t.doc, 'header');
  header.appendChild(t.host);                    // as the shell hosts it (shell.js mount)
  t.rows.write.push(acWrite('w1'));
  await t.read();
  t.button('Approve').dispatch('click');
  await settle();
  const [toast] = cvFind(header, (n) => /(^| )os-toast( |$)/.test(n.className));
  assert.equal(toast.className, 'os-toast approval-toast');
  const region = toast.parentNode;
  assert.equal(region.className, TOAST_REGION_CLASS);
  assert.equal(region.parentNode, header, 'the region is the card host\'s sibling');
  assert.equal(header.children.indexOf(region), header.children.indexOf(t.host) + 1);
  assert.equal(t.doc.body.children.length, 0, 'nothing floats loose in the body');
  t.expireToast();
  assert.deepEqual(region.children, [], 'the toast leaves on its timer; the region stays (empty, not drawn)');
  t.card.dispose();
  assert.equal(region.parentNode, null, 'dispose removes the region');

  const ui = path.join(__dirname, '..', '..');
  const components = fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8');
  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const rule = (css, sel) => css.slice(css.indexOf(`${sel} {`), css.indexOf('}', css.indexOf(`${sel} {`)));
  for (const sel of ['.os-toast', '.os-toast-region']) {
    const r = rule(components, sel);
    assert.match(r, /position: fixed;[\s\S]*top: calc\(var\(--os-header-height\) \+ var\(--os-space-2\)\);[\s\S]*right: var\(--os-space-4\);/, sel);
    assert.ok(!/bottom:/.test(r), `${sel}: never at the bottom (the composer's place)`);
  }
  assert.match(components, /\.os-toast-region > \.os-toast \{[^}]*position: static;/);
  assert.match(shellCss, /\.os-approval-card:not\(\[hidden\]\) ~ \.approval-toast-region \{[^}]*right: calc\(/,
    'beside an open card on a wide window');
});

test('AP-X-2b-3 E22: the reply heads read "Os" and "Os Worker" (F185-76)', async () => {
  const f = await chatViewFixture({ storeState: 'STARTING' });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.store.set('READY');
  f.byId('chat-input').value = 'hi';
  await f.byId('chat-send').dispatch('click');
  f.m2.executes[0].d.resolve({ content: 'plain reply' });
  await cvFlush();
  assert.match(f.bubbles().at(-1).innerHTML, /<span class="os-message-role">Os<\/span>/);
  const w = await chatViewFixture();
  w.view.mount(w.dom.root);
  w.view.activate({ isCurrent: () => true });
  w.byId('chat-input').value = 'work';
  await w.byId('chat-send').dispatch('click');
  w.m2.executes[0].d.resolve({ final_answer: 'done', termination: 'completed', diagnostics: {} });
  await cvFlush();
  assert.match(w.bubbles().at(-1).innerHTML, /<span class="os-message-role">Os Worker<\/span>/);
  const view = fs.readFileSync(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js'), 'utf8');
  assert.ok(!/'Gepetto'|>Gepetto Worker</.test(view), 'no "Gepetto" speaker label left');
});

test('AP-X-2b-3 D5a: every sheet stays tokens-only; Governance/Runtime wear the depth tokens; counts and pills by the shared rules', () => {
  const ui = path.join(__dirname, '..', '..');
  const dir = path.join(ui, 'css');
  const sheets = fs.readdirSync(dir).filter((f) => f.endsWith('.css'));
  for (const sheet of sheets.filter((f) => f !== 'tokens.css')) {
    const css = fs.readFileSync(path.join(dir, sheet), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${sheet}: no hex colour`);
    assert.ok(!css.includes('!important'), `${sheet}: no !important`);
    assert.deepEqual(css.match(/\b(rgba?|hsla?)\(|gradient\(/g), null, `${sheet}: colours and gradients are tokens`);
    assert.ok(!css.includes('--os-shadow-overlay'), `${sheet}: the flat overlay shadow is replaced by elev-3`);
  }
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  const components = read('css/components.css');
  const launchCss = read('css/runtime-launch.css');
  const rule = (css, sel) => {
    const at = css.indexOf(`${sel} {`);
    assert.ok(at >= 0, sel);
    return css.slice(at, css.indexOf('}', at));
  };
  const neutral = rule(components, '.os-count.os-count-neutral');
  assert.ok(!/amber|warning|stale/.test(neutral), 'F185-74: the neutral count wears no pending colour');
  assert.match(rule(components, '.os-count'), /background: var\(--os-accent-amber\);/, 'the pending count stays amber');
  assert.match(rule(components, '.os-section'), /box-shadow: var\(--os-elev-1\);/, 'section panels: elev-1');
  assert.match(rule(components, '.os-tag'), /border-radius: var\(--os-r-full\);/, 'tags are pills');
  assert.match(rule(components, '.os-pill'), /border-radius: 13px;[\s\S]*background: color-mix\(in srgb, var\(--os-bg-app\) 35%, transparent\);/);
  assert.match(rule(launchCss, '.param-tooltip'), /background: var\(--os-gradient-raised\);[\s\S]*box-shadow: var\(--os-elev-3\);/,
    'the tooltip floats at elev-3');
  assert.match(rule(launchCss, '.param-tooltip'), /position: fixed;/, 'F185-52: still the fixed tooltip');
  assert.match(launchCss, /\.runtime-card\.recovery-unknown \{ box-shadow: inset 3px 0 0 var\(--os-status-degraded\), var\(--os-elev-1\); \}/,
    'the recovery edge keeps the card\'s elev-1');
  const view = read('js/views/runtime/runtime-view.js');
  assert.ok(view.includes("class: 'runtime-state-display os-strip os-pill'"), 'the status strip is a pill');
  assert.ok(view.includes("class: `deploy-state os-badge deploy-state-${cssState}`"), 'the deploy state is a badge pill');
});

// --- BL-185 AP-X-2b-0b: the approved Os logo (E24, glow set; PNG, E23) -------

function pngSize(file) {
  const b = fs.readFileSync(file);
  assert.equal(b.toString('latin1', 1, 4), 'PNG', `${path.basename(file)} is a PNG`);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
}

test('AP-X-2b-0b header: the wordmark image carries the name (alt "Os", 1x/2x/3x srcset); no "Os" text beside it; nothing outside the UI', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const brand = html.slice(html.indexOf('<div class="os-brand">'), html.indexOf('</div>', html.indexOf('<div class="os-brand">')));
  const imgs = brand.match(/<img\b[^>]*>/g) || [];
  assert.equal(imgs.length, 1, 'one wordmark image');
  const img = imgs[0];
  assert.match(img, /\bsrc="assets\/os-wordmark@1x\.png\?v=[^"]+"/);
  assert.match(img, /\balt="Os"/);
  assert.match(img, /\bheight="36"/);
  const srcset = (/\bsrcset="([^"]+)"/.exec(img) || [])[1] || '';
  assert.deepEqual(srcset.split(',').map((s) => s.trim().replace(/\?v=[^ ]+/, '')),
    ['assets/os-wordmark@1x.png 1x', 'assets/os-wordmark@2x.png 2x', 'assets/os-wordmark@3x.png 3x'], 'a 3-entry srcset');
  const identity = brand.match(/<span id="os-release-identity"[\s\S]*?<\/span>/g) || [];
  assert.equal(identity.length, 1, 'one persistent release label beside the wordmark');
  assert.match(identity[0], /tabindex="0"/);
  assert.match(identity[0], /aria-live="polite"/);
  assert.match(identity[0], /aria-label="Os release identity: Unknown"/);
  assert.match(identity[0], />Unknown<\/span>/, 'unread identity starts Unknown');
  const text = brand.replace(identity[0], '').replace(/<!--[\s\S]*?-->/g, '').replace(/<[^>]+>/g, '').trim();
  assert.equal(text, '', 'no "Os" text label beside the wordmark');
  assert.ok(!/os-name/.test(html), 'the old text label is gone');
  assert.ok(!/class="os-logo-slot"[^>]*aria-hidden/.test(brand), 'the slot is no longer decorative: the image names it');
  // Every resource the brand names resolves inside the UI's own asset tree and exists there.
  const assetRoot = path.join(ui, 'assets');
  const attr = (names) => [...brand.matchAll(new RegExp(`\\s(?:${names})\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, 'gi'))]
    .map((m) => m[1] ?? m[2] ?? m[3]);
  const refs = attr('src|href|xlink:href|poster|data')
    .concat(attr('srcset').flatMap((v) => v.split(',').map((s) => s.trim().split(/\s+/)[0])))
    .concat([...brand.matchAll(/url\(\s*['"]?([^'")\s]+)/g)].map((m) => m[1]));
  assert.ok(refs.length > 0, 'the brand names its assets');
  assert.ok(!/\b[a-z][a-z0-9+.-]*:\/\//i.test(brand.replace(/\sxmlns(?::\w+)?="[^"]*"/g, '')), 'no absolute URL in the brand');
  for (const ref of refs) {
    const file = ref.replace(/[?#].*$/, '');
    const resolved = path.resolve(ui, file);
    assert.ok(!/^[a-z][a-z0-9+.-]*:|^[\\/]/i.test(file) && resolved.startsWith(assetRoot + path.sep) && fs.existsSync(resolved),
      `brand asset ${ref} is served from the UI's own asset tree`);
  }

  const shellCss = fs.readFileSync(path.join(ui, 'css', 'shell.css'), 'utf8');
  const slot = shellCss.slice(shellCss.indexOf('.os-logo-slot {'), shellCss.indexOf('}', shellCss.indexOf('.os-logo-slot {')));
  assert.ok(!/overflow|width:/.test(slot), 'the slot neither clips nor fixes a width (the glow is inside the image)');
  assert.match(shellCss, /\.os-logo-slot > img \{[^}]*height: var\(--os-logo-size\);/, '36 px tall');
  assert.ok(!/filter|mix-blend|opacity/.test(shellCss.slice(shellCss.indexOf('.os-logo-slot {'), shellCss.indexOf('.os-header-actions {'))),
    'no filter or recolouring');

  // The six assets: present, PNG, the approved sizes (byte identity is the report's sha256 table).
  const assets = path.join(ui, 'assets');
  assert.deepEqual(['1x', '2x', '3x'].map((k) => pngSize(path.join(assets, `os-wordmark@${k}.png`))[1]), [36, 72, 108]);
  assert.deepEqual(['1x', '2x', '3x'].map((k) => pngSize(path.join(assets, `os-symbol@${k}.png`))),
    [[36, 36], [72, 72], [108, 108]]);
  const tokens = fs.readFileSync(path.join(ui, 'css', 'tokens.css'), 'utf8');
  assert.ok(!tokens.includes('--os-shadow-overlay'), 'F185-77: the unused flat overlay shadow token is retired');
});

test('AP-X-2b-0b chat: the Os avatar is the approved symbol image (1x/2x/3x, alt "Os"); the operator\'s avatar is unchanged', async () => {
  const { OS_SYMBOL_SRC, OS_SYMBOL_SRCSET } = await chatViewModules;
  assert.equal(OS_SYMBOL_SRC, 'assets/os-symbol@1x.png');
  assert.deepEqual(OS_SYMBOL_SRCSET.split(',').map((s) => s.trim()),
    ['assets/os-symbol@1x.png 1x', 'assets/os-symbol@2x.png 2x', 'assets/os-symbol@3x.png 3x']);
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  f.byId('chat-input').value = 'hello';
  await f.byId('chat-send').dispatch('click');
  const waitAvatar = f.byId('chat-loading-message').children.find((n) => n.className === 'os-avatar');
  assert.equal(waitAvatar.children[0].tagName, 'img', 'the wait shows the symbol too');
  f.m2.executes[0].d.resolve({ final_answer: 'done', termination: 'completed', diagnostics: {} });
  await cvFlush();
  const avatarOf = (b) => b.children.find((n) => n.className === 'os-avatar');
  const os = avatarOf(f.bubbles().at(-1));
  const [img] = os.children;
  assert.deepEqual([img.tagName, img.className, img.attributes.src, img.attributes.srcset, img.attributes.alt,
    img.attributes.width, img.attributes.height],
  ['img', 'os-avatar-img', OS_SYMBOL_SRC, OS_SYMBOL_SRCSET, 'Os', '36', '36']);
  assert.equal(os.attributes['aria-hidden'], 'true', 'decoration: the role label names the speaker');
  const user = avatarOf(f.bubbles().find((b) => b.attributes['data-role'] === 'user'));
  assert.deepEqual([user.attributes['data-role'], user.children.length], ['user', 0], 'the operator keeps the outline glyph');
  const chatCss = fs.readFileSync(path.join(__dirname, '..', '..', 'css', 'chat.css'), 'utf8');
  assert.match(chatCss, /\.chat-messages \.os-avatar > \.os-avatar-img \{[^}]*width: var\(--os-logo-size\);[^}]*height: var\(--os-logo-size\);/);
});

// --- BL-185 AP-X-1: functional close-out ----------------------------------------

test('AP-X-1 I1 (F185-73): every sheet and wordmark URL in index.html carries ?v=<config.js uiBuild>; a bump changes them all', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8');
  const config = fs.readFileSync(path.join(ui, 'config.js'), 'utf8');
  const build = (/uiBuild:\s*"([^"]+)"/.exec(config) || [])[1];
  assert.ok(build, 'config.js names its uiBuild');
  const PREVIOUS_BUILD = '2026-12-01.11';                 // the build before X-1 (X-2b-0b)
  assert.notEqual(build, PREVIOUS_BUILD, 'the release bumped uiBuild');
  const markup = html.replace(/<!--[\s\S]*?-->/g, '');
  const sheets = [...markup.matchAll(/<link rel="stylesheet" href="([^"]+)">/g)].map((m) => m[1]);
  assert.equal(sheets.length, 9, 'the nine sheets (X-3a: + home.css; BL-192 AP-7: + guards.css)');
  const img = (/<img\b[^>]*>/.exec(markup) || [''])[0];
  const assets = [(/\bsrc="([^"]+)"/.exec(img) || [])[1],
    ...((/\bsrcset="([^"]+)"/.exec(img) || [])[1] || '').split(',').map((s) => s.trim().split(/\s+/)[0])];
  assert.equal(assets.length, 4, 'the wordmark src + 3 srcset entries');
  for (const url of [...sheets, ...assets]) {
    const v = (/\?v=([^&\s]+)$/.exec(url) || [])[1];
    assert.equal(v, build, `${url} is versioned with uiBuild`);
    assert.notEqual(v, PREVIOUS_BUILD, `${url} differs from the previous build`);
  }
  // The two script tags stay as the Router contract pins them (escalated in the X-1 report);
  // config.js is re-read uncached by the build-marker check (entry.js createBuildMarkerCheck).
  assert.deepEqual(markup.match(/<script[^>]*>/g), ['<script src="config.js">', '<script type="module" src="js/app/entry.js">']);
});

test('AP-X-1 I1: the Os avatar symbol is versioned at runtime with the config\'s uiBuild', async () => {
  const { osSymbolSources, OS_SYMBOL_SRC } = await chatViewModules;
  assert.deepEqual(osSymbolSources('2026-11-08.1'), {
    src: 'assets/os-symbol@1x.png?v=2026-11-08.1',
    srcset: 'assets/os-symbol@1x.png?v=2026-11-08.1 1x, assets/os-symbol@2x.png?v=2026-11-08.1 2x, assets/os-symbol@3x.png?v=2026-11-08.1 3x',
  });
  assert.equal(osSymbolSources('').src, OS_SYMBOL_SRC, 'no build: the plain path');
  const view = fs.readFileSync(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js'), 'utf8');
  assert.match(view, /osSymbolSources\(config && config\.uiBuild\)/, 'the avatar reads the one config');
});

test('AP-X-1 I7: the rail says "Chat" only, before and after the client name loads; no rename read', async () => {
  const { RAIL_TITLES } = await entryModule;
  assert.deepEqual(RAIL_TITLES, { home: 'Home', chat: 'Chat', governance: 'Governance', 'runtime-launch': 'Runtime Launcher',
    guards: 'Observer Guards' });
  const entry = fs.readFileSync(path.join(__dirname, '..', 'app', 'entry.js'), 'utf8').replace(/^\s*(\/\/|\*).*$/gm, '');
  assert.ok(!/getClientSettings|chatTitle|display_name/.test(entry), 'the post-load rename path is gone');
});

test('AP-X-1 I6/I3: the dead avatar accent rule and the retired global read are gone', () => {
  const ui = path.join(__dirname, '..', '..');
  assert.ok(!fs.readFileSync(path.join(ui, 'css', 'components.css'), 'utf8').includes('os-avatar-accent'), 'F185-82');
  const gov = fs.readFileSync(path.join(ui, 'js', 'views', 'governance', 'governance-view.js'), 'utf8');
  assert.ok(!/host\.lastAccessStatus|window\.lastAccessStatus\b(?! published)/.test(gov.replace(/^\s*\/\/.*$/gm, '')), 'F185-35');
  assert.match(gov, /accessStatus: \(\) => null,/);
});

// --- BL-185 AP-X-3a: Home view (PL ruling E25) ------------------------------------

const homeModule = import(apUrl('views/home/home-view.js'));

test('BL-202 Home: every domain explains its boundaries; only evidenced destinations navigate, once, through the existing port', async () => {
  const { createHomeView, HOME_VIEW_ID } = await homeModule;
  const { RELATIONSHIPS } = await import(apUrl('views/home/domain-map.js'));
  const { root, doc } = cvDom();
  const documentEvents = cvNode(doc, '#document');
  doc.addEventListener = documentEvents.addEventListener.bind(documentEvents);
  doc.removeEventListener = documentEvents.removeEventListener.bind(documentEvents);
  doc.defaultView = cvNode(doc, '#window');
  const calls = [];
  const view = createHomeView({ navigate: (id) => { calls.push(id); }, config: { uiBuild: 'b-1' },
    get statusSummary() { throw new Error('Home must not read an app status port'); } });
  assert.equal(HOME_VIEW_ID, (await shellModule).HOME_TARGET);
  view.mount(root);
  view.mount(root);
  view.activate();
  view.activate();
  assert.equal(cvByClass(root, 'os-home').length, 1);
  const [img] = cvFind(root, (n) => n.tagName === 'img');
  assert.deepEqual([img.attributes.src, img.attributes.alt, img.attributes.width, img.attributes.height],
    ['assets/os-wordmark@3x.png?v=b-1', 'Os', '144', '108']);
  const [hero] = cvByClass(root, 'os-home-hero');
  assert.deepEqual(hero.children.map((n) => n.tagName), ['h1', 'p'], 'identity contains only wordmark and caption');
  assert.equal(cvFind(root, (n) => n.attributes.role === 'status').length, 0, 'no Home status presentation');
  const cells = cvByClass(root, 'os-domain-node');
  assert.deepEqual(cells.map((n) => n.attributes['data-domain']), ['cordis', 'mk', 'kalliope', 'epoptis', 'm2', 'e3', 'ec']);
  const [detail] = cvByClass(root, 'os-home-detail');
  const [title] = cvByClass(root, 'os-card-title');
  const [chooser] = cvByClass(root, 'os-home-functions');
  const [stage] = cvByClass(root, 'os-home-map-stage');
  const [map] = cvByClass(root, 'os-domain-map');
  const allowed = { cordis: [], mk: ['governance'], kalliope: [], epoptis: ['guards'], m2: [], e3: [], ec: ['chat', 'runtime-launch'] };
  for (const cell of cells) {
    const [select] = cvByClass(cell, 'os-domain-select');
    const id = cell.attributes['data-domain'];
    assert.equal(select.tagName, 'button', 'native Enter/Space activation');
    const [information] = cvFind(select, (n) => n.attributes.class === 'os-domain-information');
    assert.deepEqual([information.tagName, information.attributes['aria-hidden'], information.attributes.focusable],
      ['svg', 'true', 'false'], 'information affordance shares the accessible selection action');
    assert.equal(cvFind(select, (n) => n.tagName === 'button').length, 1, 'no duplicate information action');
    select.dispatch('click');
    assert.equal(detail.hidden, false);
    assert.equal(stage.attributes['data-panel-open'], 'true', 'opens the local detail presentation');
    assert.equal(select.attributes['aria-pressed'], 'true');
    assert.equal(title.focused > 0, true, 'details receive keyboard focus');
    assert.equal(cvFind(detail, (n) => n.tagName === 'button').length, 1, 'panel has close only, no destinations');
    assert.deepEqual(cvByClass(detail, 'os-home-relations').map((list) => list.children.map(cvText)),
      ['to', 'from'].map((direction) => RELATIONSHIPS.filter((e) => e[direction] === id).map((e) => {
        const names = { cordis: 'CORDIS', mk: 'MK', kalliope: 'Kalliopē', epoptis: 'Epóptis', m2: 'M²', e3: 'E³', ec: 'EC' };
        return `${names[e.from]} → ${names[e.to]}: ${e.payload} ${e.boundary}`;
      })), 'incoming/outgoing retain exact payloads and boundaries');
    const [strip] = cvByClass(cell, 'os-domain-strip');
    const before = calls.length;
    if (!allowed[id].length) assert.equal(strip.tagName, 'div', 'informational, no action');
    else if (allowed[id].length === 1) {
      strip.dispatch('click');
      assert.deepEqual(calls.slice(before), allowed[id], 'single destination navigates directly once');
    } else {
      for (const target of allowed[id]) {
        strip.dispatch('click');
        assert.equal(chooser.hidden, false);
        assert.equal(map.attributes['data-selection'], id, 'opening function chooser preserves selection');
        assert.deepEqual(chooser.children.map((n) => n.attributes['data-target']), allowed[id]);
        chooser.children.find((n) => n.attributes['data-target'] === target).dispatch('click');
        assert.equal(chooser.hidden, true, 'navigation clears transient chooser');
      }
      assert.deepEqual(calls.slice(before), allowed[id], 'one navigation per chosen function');
    }
    assert.equal(map.attributes['data-selection'], id, 'function actions do not alter architectural selection');
    await cvFlush();
    if (id === 'cordis') {
      assert.match(cvText(detail), /COherent Relational Dialectical Integrated System/);
      assert.match(cvText(detail), /cordis.*of the heart/);
      assert.match(cvText(detail), /M² Adaptive Membrane/);
    }
    if (id === 'ec') assert.match(cvText(detail), /M²-gated/);
    const related = cvFind(root, (n) => n.attributes['data-related'] === 'true');
    assert.ok(related.length > 0);
    assert.ok(related.every((n) => n.attributes['data-from'] === id || n.attributes['data-to'] === id));
    assert.ok(related.every((n) => n.attributes['data-visible'] === 'true' && n.attributes['data-muted'] === 'false'),
      'F202-02: related primary AND secondary paths are visible at full emphasis');
    const unrelatedSecondary = cvFind(root, (n) => n.attributes['data-primary'] === 'false' && n.attributes['data-related'] === 'false');
    assert.ok(unrelatedSecondary.every((n) => n.attributes['data-visible'] === 'false'), 'unrelated secondary paths stay hidden');
    const close = cvFind(detail, (n) => n.tagName === 'button' && n.textContent === 'Return to map')[0];
    close.dispatch('click');
    assert.equal(detail.hidden, true);
    assert.equal(stage.attributes['data-panel-open'], 'false', 'return restores full map allocation');
    assert.equal(cvByClass(root, 'os-domain-map')[0], map, 'return keeps the original map mounted');
    assert.ok(cvFind(root, (n) => n.attributes['data-primary'] === 'false').every((n) => n.attributes['data-visible'] === 'false'),
      'clearing selection hides all secondary paths again');
    assert.ok(select.focused > 0, 'close returns focus to the invoking domain');
  }
  assert.equal(RELATIONSHIPS.length, 16);
  assert.equal(RELATIONSHIPS.filter((e) => e.primary).length, 7);
  assert.equal(RELATIONSHIPS.some((e) => e.from === 'mk' && e.to === 'ec'), false, 'no bypass execution authority');
  assert.equal(new Set(RELATIONSHIPS.map((e) => `${e.from}:${e.to}`)).size, 16);
  for (const edge of RELATIONSHIPS.filter((e) => (e.from === 'cordis' && e.to === 'e3') || (e.from === 'e3' && e.to === 'cordis') || (e.to === 'ec' && e.from !== 'm2'))) {
    assert.match(edge.boundary, /M²/, 'protected semantic flows retain the membrane');
  }
  const [select] = cvByClass(cells[1], 'os-domain-select');
  select.dispatch('click');
  let prevented = false;
  stage.dispatch('keydown', { key: 'Escape', preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(detail.hidden, true);
  select.dispatch('click');
  const [ecStrip] = cvByClass(cells[6], 'os-domain-strip');
  const [mkStrip] = cvByClass(cells[1], 'os-domain-strip');
  const selection = map.attributes['data-selection'];
  const key = (target, value, eventTarget) => target.dispatch('keydown', { key: value, target: eventTarget, preventDefault() {} });
  // Synthetic rectangles exercise containment arithmetic, not browser layout.
  stage.getBoundingClientRect = () => ({ left: 100, top: 100, right: 1100, bottom: 800, width: 1000, height: 700 });
  root.getBoundingClientRect = () => ({ left: 100, top: 80, right: 1000, bottom: 650 });
  root.style.overflowX = root.style.overflowY = 'auto';
  doc.defaultView.getComputedStyle = (node) => node.style;
  doc.defaultView.innerWidth = 1200;
  doc.defaultView.innerHeight = 750;
  ecStrip.getBoundingClientRect = () => ({ left: 950, top: 600, bottom: 640 });
  chooser.getBoundingClientRect = () => ({ width: 280, height: 120 });
  ecStrip.dispatch('click');
  assert.deepEqual([chooser.style.left, chooser.style.top, chooser.style.maxWidth, chooser.style.maxHeight],
    ['620px', '380px', '900px', '550px'], 'menu flips and clamps inside visible clipped Home');
  const [chat, runtime] = chooser.children;
  assert.ok(chat.focused > 0, 'first menu item receives focus');
  key(chooser, 'ArrowDown', chat);
  assert.ok(runtime.focused > 0, 'arrow keys move menu focus');
  key(chooser, 'Home', runtime);
  key(chooser, 'End', chat);
  key(stage, 'Escape');
  assert.equal(chooser.hidden, true);
  assert.ok(ecStrip.focused > 0, 'Escape returns to function strip');
  assert.equal(detail.hidden, false, 'chooser Escape does not close domain panel');
  assert.equal(map.attributes['data-selection'], selection);
  ecStrip.dispatch('click');
  documentEvents.dispatch('pointerdown', { target: chat });
  assert.equal(chooser.hidden, false, 'inside click keeps menu available');
  documentEvents.dispatch('scroll', { target: chooser });
  assert.equal(chooser.hidden, false, 'menu can scroll independently');
  documentEvents.dispatch('pointerdown', { target: root });
  assert.equal(chooser.hidden, true, 'outside pointer dismisses');
  ecStrip.dispatch('click');
  documentEvents.dispatch('focusin', { target: root });
  assert.equal(chooser.hidden, true, 'focus leaving dismisses');
  key(ecStrip, 'ArrowUp');
  assert.equal(chooser.hidden, false, 'keyboard opens menu');
  key(chooser, 'Tab', runtime);
  assert.equal(chooser.hidden, true, 'Tab leaves menu naturally');
  ecStrip.dispatch('click');
  ecStrip.dispatch('click');
  assert.equal(chooser.hidden, true, 'strip toggles menu closed');
  ecStrip.dispatch('click');
  cvByClass(root, 'os-home-map-viewport')[0].dispatch('scroll');
  assert.equal(chooser.hidden, true, 'scrolled anchor dismisses');
  ecStrip.dispatch('click');
  doc.defaultView.dispatch('resize');
  assert.equal(chooser.hidden, true, 'resized anchor dismisses');
  assert.equal(detail.style.maxHeight, '550px', 'panel is bounded by visible workspace, not full scroll height');
  assert.equal(map.attributes['data-selection'], selection, 'all menu dismissal paths preserve selection');
  const before = calls.length;
  ecStrip.dispatch('click');
  view.deactivate();
  assert.equal(chooser.hidden, true);
  chat.dispatch('click');
  mkStrip.dispatch('click');
  select.dispatch('click');
  assert.equal(detail.hidden, true);
  assert.equal(calls.length, before, 'inactive view cannot navigate');
  view.activate();
  select.dispatch('click');
  assert.equal(detail.hidden, false, 'reactivation restores interactions');
  select.dispatch('click');
  assert.equal(detail.hidden, true, 'name toggles architectural selection');
  assert.equal(cvByClass(root, 'os-domain-map')[0], map, 'map stays mounted');
  ecStrip.dispatch('click');
  view.dispose();
  view.dispose();
  assert.equal(chooser.hidden, true);
  assert.equal(documentEvents.listenerCount('pointerdown'), 0);
  assert.equal(documentEvents.listenerCount('focusin'), 0);
  assert.equal(documentEvents.listenerCount('scroll'), 0);
  assert.equal(doc.defaultView.listenerCount('resize'), 0);
  assert.ok(cvFind(root, (n) => n.tagName === 'button').every((n) => n.listenerCount('click') === 0), 'all mounted listeners released');
  for (const file of ['home-view.js', 'domain-map.js']) {
    const src = fs.readFileSync(path.join(__dirname, '..', 'views', 'home', file), 'utf8').replace(/^\s*(\/\/|\*).*$/gm, '');
    assert.ok(!/setInterval|setTimeout|fetch\(|accessClient|runtimeStore|localStorage|sessionStorage|window\.|globalThis/.test(src), 'no reads, timers, storage or service clients');
  }
});
// Boot the real entry with a per-tab sessionStorage double (E25).
async function homeBoot({ local, session, sessionThrows = false } = {}) {
  const { bootWorkbench } = await entryModule;
  const host = entryHost({ storage: local });
  if (sessionThrows) {
    Object.defineProperty(host, 'sessionStorage', { get() { throw new Error('SecurityError'); } });
  } else if (session) {
    host.sessionStorage = session;
  }
  const booted = bootWorkbench({ host });
  await booted.ready;
  await settle();
  const wrappers = host.content.children.filter((c) => c.className === 'panel-wrapper');
  return { host, booted, wrappers, active: booted.app.navigation.getActiveId() };
}

test('AP-X-3a E25: a new start opens Home and sets the per-tab flag; a reload restores the last view; a new tab opens Home again', async () => {
  const { SESSION_FLAG_KEY, sessionStartTarget } = await entryModule;
  assert.equal(SESSION_FLAG_KEY, 'gepetto.ui.session');
  const local = bootStorage({ 'gepetto.ui.activePanel': 'governance' });
  const session = bootStorage();
  await withFetch((url, init) => entryHost().fetch(url, init), async () => {
    // 1. New start (no flag), a stored last view: Home anyway, and the flag is set.
    const first = await homeBoot({ local, session });
    assert.equal(first.active, 'home', 'no flag: Home');
    assert.equal(session.getItem(SESSION_FLAG_KEY), '1', 'the tab is now started');
    assert.equal(local.getItem(SESSION_FLAG_KEY), null, 'the flag is never persisted (localStorage)');
    assert.deepEqual(first.host.tabs.children.map((t) => t.attributes['data-panel-id'])[0], 'home', 'Home is the first rail item');
    assert.ok(first.host.tabs.children[0].classList.contains('active'), 'Home is active like any view');
    assert.equal(first.host.tabs.children[0].attributes['aria-label'], 'Home');
    assert.deepEqual(first.wrappers.map((w) => w.style.display), ['', 'none', 'none', 'none', 'none']);
    assert.ok(first.wrappers[0].children.length > 0, 'Home mounted into its wrapper');
    assert.equal(first.wrappers[1].children.length, 0, 'Chat was not mounted on a Home start');
    // The operator moves on; the existing key records it, as before.
    await first.booted.app.navigation.navigate('runtime-launch');
    assert.equal(local.getItem('gepetto.ui.activePanel'), 'runtime-launch', 'gepetto.ui.activePanel unchanged in meaning');
    first.booted.dispose();
    await settle();

    // 2. Plain reload (same tab: same sessionStorage): the last view, not Home.
    const reload = await homeBoot({ local, session });
    assert.equal(reload.active, 'runtime-launch', 'flag set: navigation.initialTarget()');
    reload.booted.dispose();
    await settle();

    // 3. Reload while Home is the last view: Home again, from the stored id.
    local.setItem('gepetto.ui.activePanel', 'home');
    const reloadHome = await homeBoot({ local, session });
    assert.equal(reloadHome.active, 'home', 'Home restores like any view');
    reloadHome.booted.dispose();
    await settle();

    // 4. A new tab or browser (an empty sessionStorage) over the same last view: Home.
    local.setItem('gepetto.ui.activePanel', 'chat');
    const fresh = bootStorage();
    const newTab = await homeBoot({ local, session: fresh });
    assert.equal(newTab.active, 'home');
    assert.equal(fresh.getItem(SESSION_FLAG_KEY), '1');
    assert.equal(local.getItem('gepetto.ui.activePanel'), 'home', 'opening Home is a navigation: the shared key records it');
    newTab.booted.dispose();
    await settle();
    local.setItem('gepetto.ui.activePanel', 'chat');

    // 5. sessionStorage unreadable: a reload cannot be told from a start, so the last
    //    view is restored as before E25 (never Home forced on every reload).
    const blocked = await homeBoot({ local, sessionThrows: true });
    assert.equal(blocked.active, 'chat');
    blocked.booted.dispose();
    await settle();
  });
  assert.equal(sessionStartTarget({}), null, 'no sessionStorage: restore');
  const full = bootStorage({ 'gepetto.ui.session': '1' });
  assert.equal(sessionStartTarget({ sessionStorage: full }), null, 'flag set: restore');
  const readOnly = { getItem: () => null, setItem() { throw new Error('QuotaExceededError'); } };
  assert.equal(sessionStartTarget({ sessionStorage: readOnly }), null, 'a flag that cannot be set: restore');
  assert.equal(sessionStartTarget({ sessionStorage: bootStorage() }), 'home');
});

test('AP-X-3a header: the wordmark is the Home button (accessible name, native button); a click navigates to Home once', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  host.sessionStorage = bootStorage({ 'gepetto.ui.session': '1' });   // a reload: starts on Chat
  const page = shellPage();
  host.document.body.appendChild(page.byId('os-shell'));
  host.document.body.removeChild(host.tabs);
  host.document.body.removeChild(host.content);
  const logo = cvNode(host.document, 'button');
  logo.id = 'home-logo';
  page.header.appendChild(logo);
  const back = cvNode(host.document, 'button');
  back.id = 'back-to-organism';
  back.hidden = true;
  page.header.appendChild(back);
  logo.focus = () => { logo.focused += 1; host.document.activeElement = logo; };
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    assert.equal(booted.app.navigation.getActiveId(), 'chat');
    assert.equal(back.hidden, false, 'reload directly into a function exposes return');
    const calls = [];
    const real = booted.app.navigation.navigate.bind(booted.app.navigation);
    booted.app.navigation.navigate = (id) => { calls.push(id); return real(id); };
    assert.equal(logo.listenerCount('click'), 1);
    logo.dispatch('click');
    await settle();
    assert.deepEqual(calls, ['home'], 'one navigate');
    assert.equal(booted.app.navigation.getActiveId(), 'home');
    assert.deepEqual([back.hidden, back.attributes.tabindex], [true, '-1']);
    assert.equal(logo.focused, 0, 'ordinary wordmark navigation does not steal focus');
    for (const origin of ['home', 'rail']) {
      for (const [target, domain] of [['chat', 'ec'], ['governance', 'mk'], ['runtime-launch', 'ec'], ['guards', 'epoptis']]) {
        const cell = cvFind(host.document.body, (n) => n.attributes['data-domain'] === domain)[0];
        cvByClass(cell, 'os-domain-select')[0].dispatch('click');
        const focusedBefore = logo.focused;
        host.document.activeElement = logo;
        if (origin === 'rail') {
          host.document.getElementById('service-tabs').children.find((n) => n.attributes['data-panel-id'] === target).dispatch('click');
        } else {
          cvByClass(cell, 'os-domain-strip')[0].dispatch('click');
          if (domain === 'ec') cvFind(host.document.body, (n) => n.attributes['data-target'] === target)[0].dispatch('click');
        }
        await settle();
        assert.equal(booted.app.navigation.getActiveId(), target, `${origin} -> ${target}`);
        assert.deepEqual([back.hidden, back.attributes.tabindex], [false, '0']);
        assert.equal(logo.focused, focusedBefore, 'function entry does not move stable Home focus');
        const before = calls.length;
        host.document.activeElement = back;
        back.dispatch('click');
        await settle();
        assert.deepEqual(calls.slice(before), ['home'], 'one return activation, one Home navigation');
        assert.equal(booted.app.navigation.getActiveId(), 'home');
        assert.deepEqual([back.hidden, back.attributes.tabindex], [true, '-1']);
        assert.equal(host.document.activeElement, logo, 'hidden action returns focus to stable wordmark');
        assert.equal(cvByClass(host.document.body, 'os-domain-map')[0].attributes['data-selection'], '');
        assert.equal(cvByClass(host.document.body, 'os-home-detail')[0].hidden, true);
        assert.equal(cvByClass(host.document.body, 'os-home-functions')[0].hidden, true);
        back.dispatch('click');
        assert.equal(calls.length, before + 1, 'hidden return cannot navigate');
      }
    }
    booted.dispose();
    assert.equal(logo.listenerCount('click'), 0, 'dispose unregisters it');
    assert.equal(back.listenerCount('click'), 0, 'dispose unregisters return action');
    await settle();
  });
  const html = fs.readFileSync(path.join(__dirname, '..', '..', 'index.html'), 'utf8');
  const brand = html.slice(html.indexOf('<div class="os-brand">'), html.indexOf('</div>', html.indexOf('<div class="os-brand">')));
  const button = (/<button\b[^>]*>/.exec(brand) || [''])[0];
  assert.match(button, /type="button"/, 'a native button: Enter and Space click it, and it is focusable');
  assert.match(button, /id="home-logo"/);
  assert.match(button, /aria-label="Os: open Home"/, 'its accessible name says where it goes');
  assert.ok(!/tabindex="-1"|aria-disabled/.test(button), 'focusable and enabled');
  const returnButton = (/<button\b[^>]*id="back-to-organism"[^>]*>/.exec(html) || [''])[0];
  assert.match(returnButton, /type="button"/);
  assert.match(returnButton, /aria-label="Back to Organism"/);
  assert.match(returnButton, /title="Back to Organism"/);
  assert.match(returnButton, /hidden/, 'initial markup is hidden until active view is known');
});

test('AP-X-3a D5a: nine sheets, all tokens-only; Home SVG waves stay decorative and flow visibility has no competing cascade', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8').replace(/<!--[\s\S]*?-->/g, '');
  const linked = [...html.matchAll(/<link rel="stylesheet" href="css\/([^"?]+)\?v=[^"]+">/g)].map((m) => m[1]);
  assert.deepEqual(linked, ['tokens.css', 'base.css', 'components.css', 'shell.css', 'chat.css', 'runtime-launch.css',
    'governance.css', 'home.css', 'guards.css'], 'tokens first, home.css and guards.css linked once, versioned');
  const dir = path.join(ui, 'css');
  assert.deepEqual(fs.readdirSync(dir).filter((f) => f.endsWith('.css')).sort(), [...linked].sort(), 'every sheet is linked');
  for (const sheet of linked.filter((f) => f !== 'tokens.css')) {
    const css = fs.readFileSync(path.join(dir, sheet), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    assert.deepEqual(css.match(/#[0-9a-fA-F]{3,8}\b/g), null, `${sheet}: no hex colour`);
    assert.ok(!css.includes('!important'), `${sheet}: no !important`);
    assert.deepEqual(css.match(/\b(rgba?|hsla?|hwb|lab|lch|oklab|oklch)\(|gradient\(/g), null, `${sheet}: colours and gradients are tokens`);
  }
  const home = fs.readFileSync(path.join(dir, 'home.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rule = (sel) => { const at = home.indexOf(`${sel} {`); assert.ok(at >= 0, sel); return home.slice(at, home.indexOf('}', at)); };
  assert.match(rule('.os-home'), /background: var\(--os-bg-app\);/, 'Home lies on the app background');
  for (const sel of ['.os-home-wave']) {
    const opacity = Number((/opacity: ([\d.]+);/.exec(rule(sel)) || [])[1]);
    assert.ok(opacity > 0 && opacity <= 0.5, `${sel} opacity ${opacity}`);
  }
  assert.match(rule('.os-home-wave'), /pointer-events: none;/);
  // F202-02 was a CSS specificity defect: checking data-related alone missed it.
  // These two disjoint state rules are the only rules that hide/dim flow groups.
  const visibility = [...home.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .filter(([, selector, body]) => /\.os-map-flow(?=[\s.:[>]|$)/.test(selector) && /(?:opacity|display)\s*:/.test(body))
    .map(([, selector, body]) => [selector.trim(), body.trim()]);
  assert.deepEqual(visibility, [
    ['.os-map-flow[data-visible="false"]', 'display: none;'],
    ['.os-map-flow[data-muted="true"]', 'opacity: .13;'],
  ], 'no higher-specificity selected-secondary hiding rule');
  const source = fs.readFileSync(path.join(ui, 'js/views/home/domain-map.js'), 'utf8');
  assert.equal(/#[0-9a-f]{3,8}\b/i.test(source), false, 'SVG colors also come from tokens');
  assert.ok(!/animation|@keyframes/.test(home), 'no motion');

  assert.match(rule('.os-home-wordmark'), /width: 144px;\s*height: 108px;/, 'the 3x asset at native size, no upscaling');
  assert.match(home, /#service-tabs \.service-tab\[data-panel-id="home"\] \{\s*--os-icon: url\("data:image\/svg\+xml,/,
    'the rail item wears the shell\'s icon family');
  assert.ok(!/\.panel-wrapper/.test(home), 'the one wrapper rule stays in shell.css (F185-47)');
});

// --- BL-185 AP-X-3b: Chat identity bar, send icon, Os favicon ------------------------

// Repaint the Chat view from a replaced store snapshot (the double's set() only moves heavy.state).
function x3bSnapshot(f, patch) {
  const base = f.store.getSnapshot();
  const next = { ...base, ...patch, heavy: { ...base.heavy, ...(patch.heavy || {}) } };
  f.store.getSnapshot = () => next;
  Array.from(f.store.listeners).forEach((fn) => fn(next));
}
const x3bBar = (f) => {
  const left = cvByClass(f.dom.root, 'status-bar-left')[0];
  const pill = cvByClass(f.dom.root, 'chat-readiness')[0];
  return {
    order: left.children.map((n) => n.className),
    tag: cvByClass(f.dom.root, 'chat-device')[0].textContent,
    status: pill.attributes['data-status'],
    word: cvByClass(pill, 'chat-state-word')[0].textContent,
    badge: f.byId('chat-runtime-badge').style.display === 'none' ? null : f.byId('chat-runtime-badge').textContent,
    meta: f.byId('chat-status-text').textContent,
  };
};

test('AP-X-3b chat: the identity bar is client tag · readiness pill · model meta · New Chat, from the slot and store snapshots; no heading', async () => {
  const f = await chatViewFixture();
  f.store.getSlots = () => [{ slot_id: 'internal_2', display_name: 'Spark' }];
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  assert.equal(cvFind(f.dom.root, (n) => /^h[1-6]$/.test(n.tagName)).length, 0, 'no "Chat" heading inside the view');
  const bar = f.byId('chat-status-bar');
  assert.deepEqual(bar.children.map((n) => n.className), ['status-bar-left', 'os-btn os-btn-secondary'], 'New Chat on the right');
  assert.equal(bar.children[1].textContent, 'New Chat');
  assert.deepEqual(x3bBar(f), {
    order: ['chat-identity', 'chat-readiness', 'chat-model-meta'],
    tag: 'Spark', status: 'healthy', word: 'Ready', badge: 'vLLM', meta: 'model-a',
  }, 'the slot display name, the READY lamp + word, the family + the active profile\'s model');
  assert.equal(cvByClass(f.dom.root, 'chat-device')[0].className, 'chat-device os-tag', 'the client tag');
  assert.equal(f.byId('chat-status-lamp').attributes['aria-hidden'], 'true', 'the shape is decoration: the word names the state');

  // The model meta follows the store: the profile's display name when it has one.
  x3bSnapshot(f, { profiles: [{ profile_id: 'vllm-a', client_id: 'internal_2', model_id: 'model-a',
    model_display_name: 'Qwen 3.8 Coder', worker_capable: true }] });
  assert.equal(x3bBar(f).meta, 'Qwen 3.8 Coder');
  // Ollama: the selected model, family "Ollama".
  f.store.getSelectedProfile = () => 'llama3:8b';
  x3bSnapshot(f, { heavy: { state: 'STOPPED' }, ollama: { active: true, models: [{ id: 'llama3:8b' }] } });
  assert.deepEqual([x3bBar(f).word, x3bBar(f).badge, x3bBar(f).meta], ['Ready', 'Ollama', 'llama3:8b']);
  // Nothing active: no family, the route to RuntimeLaunch.
  x3bSnapshot(f, { heavy: { state: 'STOPPED' }, ollama: { active: false, models: [] } });
  assert.deepEqual([x3bBar(f).status, x3bBar(f).word, x3bBar(f).badge, x3bBar(f).meta],
    ['info', 'Stopped', null, 'Start a runtime in RuntimeLaunch']);
  const view = fs.readFileSync(path.join(__dirname, '..', 'views', 'chat', 'chat-view.js'), 'utf8').replace(/^\s*(\/\/|\*).*$/gm, '');
  assert.ok(!/fetch\(|getClientSettings|accessClient|localStorage/.test(view), 'no read of its own: slot + store snapshots only');
});

test('AP-X-3b chat: the pill reads Ready only for READY; ERROR is Error, STOPPED is Stopped (not a failure), a stale snapshot is Stale', async () => {
  const f = await chatViewFixture({ storeState: 'STOPPED' });
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const { READINESS_WORD } = await chatViewModules;
  const seen = [];
  for (const state of ['STARTING', 'CHECKING', 'WARMING', 'READY', 'STOPPING', 'STOPPED', 'ERROR']) {
    f.store.set(state);
    const bar = x3bBar(f);
    seen.push([state, bar.status, bar.word]);
    if (state !== 'READY') assert.notEqual(bar.word, 'Ready', `${state} never reads Ready`);
  }
  assert.deepEqual(seen, [
    ['STARTING', 'pending', 'Starting'], ['CHECKING', 'pending', 'Starting'], ['WARMING', 'pending', 'Starting'],
    ['READY', 'healthy', 'Ready'], ['STOPPING', 'pending', 'Stopping'], ['STOPPED', 'info', 'Stopped'],
    ['ERROR', 'offline', 'Error'],
  ]);
  assert.equal(f.byId('chat-status-text').textContent, 'Check RuntimeLaunch');
  assert.ok(f.byId('chat-status-text').classList.contains('clickable'), 'an error routes to RuntimeLaunch, as before');
  assert.deepEqual(Object.entries(READINESS_WORD).filter(([, w]) => w === 'Ready').map(([s]) => s), ['READY'], 'one source of Ready');

  // A stale snapshot holding READY: the pill says Stale, never Ready; the gate is unchanged (behaviour frozen).
  f.store.set('READY');
  x3bSnapshot(f, { statusQuality: 'UNKNOWN_STATUS_STALE' });
  const stale = x3bBar(f);
  assert.deepEqual([stale.status, stale.word, stale.meta], ['stale', 'Stale', 'Status not current']);
  assert.equal(f.byId('chat-status-text').classList.contains('clickable'), false, 'the route did not change');
  assert.equal(f.byId('chat-input').disabled, false, 'the send gate still reads the state alone (frozen; reported)');
  x3bSnapshot(f, { statusQuality: 'LIVE' });
  assert.equal(x3bBar(f).word, 'Ready');
  // The pill sizes its shapes but leaves Stopped's short bar alone (browser check: a 10 px
  // height on every state drew Stopped as the Error square).
  const chatCss = fs.readFileSync(path.join(__dirname, '..', '..', 'css', 'chat.css'), 'utf8');
  const sized = chatCss.slice(chatCss.indexOf('.chat-readiness > .os-status-icon {'));
  assert.ok(!/^[^}]*height:/.test(sized), 'no height for every state');
  assert.match(chatCss, /\.chat-readiness:not\(\[data-status="info"\]\) > \.os-status-icon \{ height: 10px; \}/);
});

test('AP-X-3b icons: Send is an inline SVG paper plane named "Send"; every in-scope glyph is the shell family (stroke 1.75, 24 viewBox, 20 px)', async () => {
  const f = await chatViewFixture();
  f.view.mount(f.dom.root);
  f.view.activate({ isCurrent: () => true });
  const { SEND_ICON_PATHS } = await chatViewModules;
  const send = f.byId('chat-send');
  assert.equal(send.attributes['aria-label'], 'Send', 'the accessible name');
  assert.equal(send.attributes['data-glyph'], undefined, 'no mask glyph beside the inline icon');
  const [svg] = send.children;
  assert.deepEqual([svg.tagName, svg.attributes.class, svg.attributes.viewBox, svg.attributes.width, svg.attributes.height,
    svg.attributes['aria-hidden'], svg.attributes.focusable],
  ['svg', 'os-icon', '0 0 24 24', '20', '20', 'true', 'false']);
  assert.deepEqual(svg.children.map((p) => [p.tagName, p.attributes.d]), SEND_ICON_PATHS.map((d) => ['path', d]));

  const ui = path.join(__dirname, '..', '..');
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  const components = read('css/components.css');
  const strokes = (css) => [...css.matchAll(/stroke-width='([\d.]+)'/g)].map((m) => m[1]);
  assert.deepEqual([...new Set(strokes(components))], ['1.75'], 'components.css glyphs: one stroke');
  assert.deepEqual([...new Set(strokes(read('css/shell.css')))], ['1.75'], 'the shell family they follow');
  assert.ok([...components.matchAll(/mask: var\(--os-glyph(-user)?\) center \/ (\d+)px (\d+)px/g)].every((m) => m[2] === '20' && m[3] === '20'),
    'one optical size: 20 px');
  assert.ok(!components.includes('[data-glyph="send"]'), 'Send is no longer a mask glyph');
  const icon = components.slice(components.indexOf('.os-btn > .os-icon {'), components.indexOf('}', components.indexOf('.os-btn > .os-icon {')));
  assert.match(icon, /width: 20px;[\s\S]*height: 20px;[\s\S]*stroke: currentColor;[\s\S]*stroke-width: 1\.75;/);
  assert.match(components, /\.os-btn\[data-glyph="dismiss"\] \{\s*--os-glyph: url\("data:image\/svg\+xml,/);
  assert.match(read('js/views/chat/chat-view.js'), /dismiss\.setAttribute\('data-glyph', 'dismiss'\);[\s\S]*?dismiss\.setAttribute\('aria-label', 'Dismiss this notice'\);/);
  assert.match(read('js/app/approval-card.js'), /close\.setAttribute\('data-glyph', 'dismiss'\);/);
  assert.match(read('js/app/approval-card.js'), /aria: 'Dismiss — the request stays pending'/, 'its name is kept');
});

test('AP-X-3b favicon: index.html links assets/os.ico?v=<uiBuild>; the file holds 16/24/32/48/256 PNG frames', () => {
  const ui = path.join(__dirname, '..', '..');
  const html = fs.readFileSync(path.join(ui, 'index.html'), 'utf8').replace(/<!--[\s\S]*?-->/g, '');
  const build = (/uiBuild:\s*"([^"]+)"/.exec(fs.readFileSync(path.join(ui, 'config.js'), 'utf8')) || [])[1];
  const icons = html.match(/<link rel="icon"[^>]*>/g) || [];
  assert.deepEqual(icons, [`<link rel="icon" type="image/x-icon" href="assets/os.ico?v=${build}">`], 'one icon link, versioned');
  const ico = fs.readFileSync(path.join(ui, 'assets', 'os.ico'));
  assert.deepEqual([ico.readUInt16LE(0), ico.readUInt16LE(2), ico.readUInt16LE(4)], [0, 1, 5], 'ICONDIR: an icon with 5 entries');
  const sizes = [];
  for (let i = 0; i < 5; i += 1) {
    const at = 6 + 16 * i;
    const side = ico[at] || 256;
    assert.equal(ico[at + 1] || 256, side, 'square');
    const size = ico.readUInt32LE(at + 8);
    const offset = ico.readUInt32LE(at + 12);
    assert.ok(ico.subarray(offset, offset + 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])), `${side}: a PNG frame`);
    assert.equal(ico.readUInt32BE(offset + 16), side, `${side}: the PNG's own width`);
    assert.ok(offset + size <= ico.length);
    sizes.push(side);
  }
  assert.deepEqual(sizes, [16, 24, 32, 48, 256]);
});

// --- BL-185 AP-X-3c: X-3b leftovers (F185-88) ----------------------------------------

test('AP-X-3c dismiss: every "×" icon button in the served UI wears the shared dismiss glyph (stroke 1.75 @ 20 px); its name is kept', () => {
  const ui = path.join(__dirname, '..', '..');
  const read = (rel) => fs.readFileSync(path.join(ui, rel), 'utf8');
  const sources = ['js/views/governance/governance-view.js', 'js/views/runtime/runtime-view.js',
    'js/views/chat/chat-view.js', 'js/app/approval-card.js', 'js/views/guards/guards-view.js'];
  const found = [];
  for (const rel of sources) {
    const code = read(rel).replace(/^\s*(\/\/|\*).*$/gm, '');
    // Markup in template strings: <button ...>×</button>.
    for (const m of code.matchAll(/<button\b([^>]*)>×<\/button>/g)) {
      found.push(rel);
      assert.match(m[1], /data-glyph="dismiss"/, `${rel}: ${m[0]}`);
      assert.match(m[1], /aria-label="[^"]+"/, `${rel}: named`);
    }
    // DOM builders: an element whose text is '×' gets the glyph attribute in the same statement.
    for (const m of code.matchAll(/text: '×'|_button\('×'/g)) {
      found.push(rel);
      const after = code.slice(m.index, m.index + 600);
      assert.match(after, /'data-glyph'[,:] ?'dismiss'/, `${rel}: ${code.slice(m.index, m.index + 80)}`);
    }
  }
  assert.deepEqual(found.sort(), ['js/app/approval-card.js', 'js/views/chat/chat-view.js',
    'js/views/governance/governance-view.js', 'js/views/governance/governance-view.js', 'js/views/runtime/runtime-view.js'],
  'the five × buttons: card, Chat notice, two Governance modals, Runtime notice');
  assert.match(read('css/components.css'), /\.os-btn\[data-glyph="dismiss"\] \{\s*--os-glyph: url\("data:image\/svg\+xml,[^"]*stroke-width='1\.75'/);
});

// The literal is the retired file's historical name: a package rename must not rewrite it
// (BL-205 F205-24). The favicon itself (assets/os.ico, the one icon link) is AP-X-3b's.
test('AP-X-3c: Gepetto.ico is retired (no file in the UI root, no reference in the served index)', () => {
  const ui = path.join(__dirname, '..', '..');
  assert.equal(fs.existsSync(path.join(ui, 'Gepetto.ico')), false);
  assert.ok(!fs.readFileSync(path.join(ui, 'index.html'), 'utf8').includes('Gepetto.ico'), 'index.html names no Gepetto.ico');
});

// --- BL-194: the system policy warning in the Actions bell -------------------------

const UF_REASON = 'the declaration declares no system permission';
const ufPolicy = (available, reason = available ? null : UF_REASON) => ({
  status: 'success', clients: [], system_policy: { available, reason },
});
const UF_TEXT = (reason) => `System policy unavailable: ${reason}. Every capability grant is refused until `
  + 'the running Access service reports the system policy available again.';

async function ufFixture() {
  const f = await ssFixture();
  f.access.policyCalls = 0;
  f.access.policyResult = () => Promise.reject(new Error('Failed to get client settings: HTTP 503'));
  f.access.getClientSettings = () => { f.access.policyCalls += 1; return f.access.policyResult(); };
  return f;
}
const ufPolicyOf = (f) => f.summary.getSnapshot().systemPolicy;
async function ufTick(f, answer) {
  if (answer !== undefined) f.access.policyResult = typeof answer === 'function' ? answer : () => Promise.resolve(answer);
  f.timers.tick(30000);
  await settle();
}

test('WO-UI-F policy (pure): only system_policy.available and .reason decide; anything else is unknown', async () => {
  const { systemPolicyFromSettings, nextSystemPolicy, SYSTEM_POLICY_START } = await statusSummaryModule;
  assert.deepEqual(systemPolicyFromSettings(ufPolicy(true)), { state: 'available', reason: null });
  assert.deepEqual(systemPolicyFromSettings(ufPolicy(false)), { state: 'unavailable', reason: UF_REASON });
  // Clients, grants, the vocabulary and the permissions never decide.
  const noisy = { clients: [{ client_id: 'internal_0', grants: { observer_control: { request_scan: 'auto' } } }],
    grant_vocabulary: { clusters: {}, modes: [] },
    system_policy: { available: false, reason: UF_REASON, permissions: [{ cluster: 'observer_control' }] } };
  assert.deepEqual(systemPolicyFromSettings(noisy), { state: 'unavailable', reason: UF_REASON });
  assert.deepEqual(systemPolicyFromSettings({ clients: [], grant_vocabulary: { clusters: {} } }).state, 'unknown',
    'no field: unknown, even with an empty vocabulary');
  for (const body of [undefined, null, [], 'x', {}, { system_policy: null }, { system_policy: [] },
    { system_policy: { available: 'false', reason: UF_REASON } }, { system_policy: { available: false, reason: '' } },
    { system_policy: { available: false, reason: null } }, { system_policy: { available: true, reason: 'x' } },
    { system_policy: { reason: UF_REASON } }]) {
    assert.deepEqual(systemPolicyFromSettings(body), { state: 'unknown', reason: null }, JSON.stringify(body));
  }
  assert.deepEqual(SYSTEM_POLICY_START, { state: 'unknown', reason: null, warning: false });
  const up = { state: 'unavailable', reason: UF_REASON, warning: true };
  assert.deepEqual(nextSystemPolicy(SYSTEM_POLICY_START, { state: 'unknown', reason: null }), SYSTEM_POLICY_START);
  assert.deepEqual(nextSystemPolicy(SYSTEM_POLICY_START, { state: 'unavailable', reason: UF_REASON }), up);
  assert.deepEqual(nextSystemPolicy(up, { state: 'unknown', reason: null }), { state: 'unknown', reason: UF_REASON, warning: true });
  assert.deepEqual(nextSystemPolicy(up, { state: 'available', reason: null }), { state: 'available', reason: null, warning: false });
});

test('WO-UI-F policy: unknown at start; a failed read, an absent field or a malformed answer creates no warning; the first confirmed answer decides', async () => {
  const f = await ufFixture();
  assert.deepEqual(ufPolicyOf(f), { state: 'unknown', reason: null, warning: false }, 'the start state');
  f.summary.mount(f.header);
  await settle();
  assert.equal(f.access.policyCalls, 1, 'read at mount, with /health');
  assert.deepEqual(ufPolicyOf(f), { state: 'unknown', reason: null, warning: false }, 'a failed read: unknown, never available');
  await ufTick(f, { clients: [] });
  assert.deepEqual(ufPolicyOf(f), { state: 'unknown', reason: null, warning: false }, 'an absent field');
  await ufTick(f, { system_policy: { available: false, reason: '' } });
  assert.deepEqual(ufPolicyOf(f), { state: 'unknown', reason: null, warning: false }, 'a malformed answer');
  await ufTick(f, ufPolicy(false));
  assert.deepEqual(ufPolicyOf(f), { state: 'unavailable', reason: UF_REASON, warning: true });
  f.summary.dispose();
});

test('WO-UI-F policy: the warning stays on failed, absent and malformed reads and clears only on a confirmed available', async () => {
  const f = await ufFixture();
  f.access.policyResult = () => Promise.resolve(ufPolicy(false));
  f.summary.mount(f.header);
  await settle();
  assert.equal(ufPolicyOf(f).warning, true);
  for (const answer of [() => Promise.reject(new Error('offline')), { clients: [] }, { system_policy: { available: 'yes' } }]) {
    await ufTick(f, answer);
    assert.deepEqual(ufPolicyOf(f), { state: 'unknown', reason: UF_REASON, warning: true }, 'kept, with the served reason');
  }
  await ufTick(f, ufPolicy(false, 'another reason'));
  assert.deepEqual(ufPolicyOf(f), { state: 'unavailable', reason: 'another reason', warning: true }, 'the reason as served now');
  await ufTick(f, ufPolicy(true));
  assert.deepEqual(ufPolicyOf(f), { state: 'available', reason: null, warning: false }, 'cleared by a confirmed available');
  await ufTick(f, { clients: [] });
  assert.equal(ufPolicyOf(f).warning, false, 'an unknown read afterwards raises none');
  f.summary.dispose();
});

test('WO-UI-F policy: read on the Access cadence and on becoming visible; no new timer; never two at once', async () => {
  const f = await ufFixture();
  f.summary.mount(f.header);
  await settle();
  assert.deepEqual(f.timers.periods(), [10000, 30000], 'the two existing cadences only');
  assert.equal(f.access.policyCalls, 1);
  f.timers.tick(10000);
  await settle();
  assert.equal(f.access.policyCalls, 1, 'not on the pending cadence');
  await ufTick(f);
  assert.equal(f.access.policyCalls, 2, 'on the Access cadence');
  f.timers.setVisible(false);
  await ufTick(f);
  assert.equal(f.access.policyCalls, 2, 'a hidden page reads nothing');
  f.timers.setVisible(true);
  await settle();
  assert.equal(f.access.policyCalls, 3, 'becoming visible reads at once');
  // A slow read: the next ticks start no second one, and /health is not held up.
  let release;
  f.access.policyResult = () => new Promise((resolve) => { release = resolve; });
  const health = f.access.healthCalls;
  f.timers.tick(30000);
  assert.equal(f.access.healthCalls, health + 1, '/health starts on the same tick, not after the policy read');
  await settle();
  await ufTick(f);
  await ufTick(f);
  assert.equal(f.access.policyCalls, 4, 'no overlapping policy request');
  assert.equal(f.access.healthCalls, health + 3, '/health keeps its own cadence');
  release(ufPolicy(false));
  await settle();
  assert.equal(ufPolicyOf(f).warning, true);
  await ufTick(f, ufPolicy(true));
  assert.equal(f.access.policyCalls, 5, 'the next tick reads again once it answered');
  f.summary.dispose();
});

test('WO-UI-F policy: a failing, slow or malformed policy read changes nothing else in the snapshot and delays no other read', async () => {
  const f = await ufFixture();
  f.access.writeResult = () => Promise.resolve(ssWrites(2));
  f.access.sessionResult = () => Promise.resolve(ssSessions(1));
  f.access.policyResult = () => Promise.resolve(ufPolicy(false));
  f.summary.mount(f.header);
  await settle();
  const rest = () => { const { systemPolicy, ...other } = f.summary.getSnapshot(); void systemPolicy; return other; };
  const before = rest();
  assert.equal(before.access.state, 'online');
  assert.equal(before.pending.text, '3');
  assert.equal(before.requests.items.length, 3);
  for (const answer of [() => Promise.reject(new Error('HTTP 500')), { system_policy: 'broken' },
    () => { throw new Error('synchronous'); }]) {
    await ufTick(f, answer);
    f.timers.tick(10000);
    await settle();
    assert.deepEqual(rest(), before, 'Access, pending, requests, Router and Runtime unchanged');
  }
  // A read that never answers: health and the pending lists still read and repaint.
  f.access.policyResult = () => new Promise(() => {});
  await ufTick(f);
  f.access.healthResult = () => Promise.reject(new Error('Access down'));
  f.access.writeResult = () => Promise.resolve(ssWrites(4));
  await ufTick(f);
  f.timers.tick(10000);
  await settle();
  assert.equal(f.summary.getSnapshot().access.state, 'offline');
  assert.equal(f.summary.getSnapshot().pending.text, '5');
  assert.equal(ufPolicyOf(f).warning, true, 'the shown warning stays while the read hangs');
  f.summary.dispose();
});

test('WO-UI-F bell: one system warning entry, first, information only; repeated paints never duplicate it; the pending count, line and rows are unchanged', async () => {
  const { createShell, SYSTEM_WARNING_KEY } = await shellModule;
  const page = shellPage();
  const requests = { loaded: true, sources: { write: 'complete', session: 'complete' },
    items: [{ id: 'w0', kind: 'write', state: 'approved', client: 'external_1', type: 'write', target: 'a.txt' },
      { id: 'w1', kind: 'write', state: 'pending', client: 'external_1', type: 'write', target: 'b.txt' }] };
  const pending = { completeness: 'complete', text: '2', hidden: false };
  const base = { ...SH_OK, pending, requests };
  const summary = shellSummaryFake({ ...base, systemPolicy: { state: 'unknown', reason: null, warning: false } });
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: summary, navigate: () => {} });
  shell.mount();
  const list = page.byId('actions-list');
  const rows = () => list.children.map((li) => [li.attributes['data-key'], li.attributes['data-kind'] || null]);
  const view = () => [page.byId('actions-summary').textContent, page.byId('actions-trigger').attributes['aria-label']];
  const withoutRows = rows();
  const withoutView = view();
  assert.deepEqual(withoutRows, [['write:w1', null], ['write:w0', null]]);
  const up = { state: 'unavailable', reason: UF_REASON, warning: true };
  for (let i = 0; i < 3; i += 1) summary.emit({ ...base, systemPolicy: up });
  assert.deepEqual(rows(), [[SYSTEM_WARNING_KEY, 'system-warning'], ...withoutRows], 'exactly one entry, before the unchanged rows');
  const entry = list.children[0];
  assert.equal(entry.className, 'os-actions-item os-actions-warning');
  assert.equal(entry.children[0].textContent, UF_TEXT(UF_REASON), 'the served reason verbatim');
  assert.deepEqual([entry.children[1].className, entry.children[1].attributes['data-status'], entry.children[1].textContent],
    ['os-actions-state os-badge', 'offline', 'Warning']);   // the bell marker's status
  assert.equal(cvFind(entry, (n) => /^(button|a|input|select)$/i.test(n.tagName || n.tag || '')).length, 0,
    'no action, no dismissal');
  assert.equal(entry.attributes.tabindex, undefined, 'no new focus stop (the rows are none)');
  // Not counted: the pending line and the pending part of the bell's name stay as they are; the
  // warning adds only ", system warning" to the name.
  assert.deepEqual(view(), [withoutView[0], withoutView[1].replace(/^Actions/, 'Actions, system warning')], 'not counted');
  summary.emit({ ...base, systemPolicy: { state: 'unknown', reason: UF_REASON, warning: true } });
  assert.equal(rows()[0][0], SYSTEM_WARNING_KEY, 'an unknown read keeps it');
  summary.emit({ ...base, systemPolicy: { state: 'available', reason: null, warning: false } });
  assert.deepEqual(rows(), withoutRows, 'cleared');
  summary.emit(base);
  assert.deepEqual(rows(), withoutRows, 'a snapshot without the field draws none');
  shell.dispose();
});

test('WO-UI-F boot: the real summary reads GET /access/ops/clients on the Access cadence; the bell shows the warning and clears it; no poll is added', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const page = shellPage();
  host.document.body.appendChild(page.byId('os-shell'));
  host.document.body.removeChild(host.tabs);
  host.document.body.removeChild(host.content);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? page.header : null);
  host.routes['/access/health'] = [200, { status: 'healthy', service: 'Os Access Service' }];
  host.routes['/access/ops/pending'] = [200, ssWrites(0)];
  host.routes['/access/ops/sessions/requests'] = [200, ssSessions(0)];
  host.routes['/access/ops/clients'] = [200, ufPolicy(false)];
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const by = (id) => host.document.getElementById(id);
    const warning = () => by('actions-list').children.filter((li) => li.attributes['data-kind'] === 'system-warning');
    assert.equal(warning().length, 1);
    assert.equal(warning()[0].children[0].textContent, UF_TEXT(UF_REASON));
    assert.equal(by('actions-summary').textContent, 'No pending requests.', 'the pending line as without it');
    const every = (ms) => Array.from(host.intervals.values()).filter((t) => t.ms === ms);
    assert.deepEqual([every(30000).length, every(10000).length], [1, 1], 'no poll was added');
    host.routes['/access/ops/clients'] = [503, { detail: 'down' }];
    every(30000)[0].fn();
    await settle();
    assert.equal(warning().length, 1, 'a failed read keeps it');
    host.routes['/access/ops/clients'] = [200, ufPolicy(true)];
    every(30000)[0].fn();
    await settle();
    assert.equal(warning().length, 0, 'the running service reports available: cleared');
    booted.app.dispose?.();
  });
});

// --- BL-194: the closed Actions bell marks a system warning -------------------------

test('WO-UI-G bell marker: "!" while a system warning entry exists, none for unknown or available; the row badge carries its status; name and title', async () => {
  const { createShell, BELL_MARKER_ID } = await shellModule;
  const page = shellPage();
  const pending = { completeness: 'complete', text: '2', hidden: false };
  const requests = { loaded: true, sources: { write: 'complete', session: 'complete' },
    items: [{ id: 'w1', kind: 'write', state: 'pending', client: 'external_1', type: 'write', target: 'b.txt' }] };
  const base = { ...SH_OK, pending, requests };
  const summary = shellSummaryFake({ ...base, systemPolicy: { state: 'unknown', reason: null, warning: false } });
  const shell = createShell({ doc: page.doc, storage: bootStorage(), statusSummary: summary, navigate: () => {} });
  shell.mount();
  const bell = page.byId('actions-trigger');
  const marker = page.byId(BELL_MARKER_ID);
  assert.equal(marker.parentNode, bell, 'inside the bell');
  assert.deepEqual([marker.tagName, marker.className, marker.textContent, marker.attributes['aria-hidden'], marker.attributes.tabindex],
    ['span', 'os-bell-marker', '!', 'true', undefined], 'text, not a control, no focus stop, hidden from the accessibility tree');
  const name = () => [bell.attributes['aria-label'], bell.title];
  const shown = () => !marker.hidden;
  assert.equal(shown(), false, 'unknown at start: no marker');
  assert.deepEqual(name(), ['Actions, 2 pending. Show actions', 'Actions']);
  const up = { state: 'unavailable', reason: UF_REASON, warning: true };
  summary.emit({ ...base, systemPolicy: up });
  assert.equal(shown(), true);
  assert.deepEqual(name(), ['Actions, system warning, 2 pending. Show actions', 'Actions, system warning']);
  const badge = page.byId('actions-list').children[0].children[1];
  assert.equal(marker.attributes['data-status'], 'offline', 'the most severe status (offline / failure)');
  assert.equal(badge.attributes['data-status'], marker.attributes['data-status'], 'the closed and the open bell agree');
  assert.equal(badge.textContent, 'Warning');
  summary.emit({ ...base, systemPolicy: { state: 'unknown', reason: UF_REASON, warning: true } });
  assert.equal(shown(), true, 'a kept warning keeps its marker');
  summary.emit({ ...base, systemPolicy: { state: 'available', reason: null, warning: false } });
  assert.equal(shown(), false, 'gone after a confirmed available');
  assert.deepEqual(name(), ['Actions, 2 pending. Show actions', 'Actions'], 'exactly as without a warning');
  summary.emit({ ...base, systemPolicy: { state: 'unknown', reason: null, warning: false } });
  assert.equal(shown(), false, 'unknown: none');
  summary.emit({ ...base, systemPolicy: up, pending: { completeness: 'complete', text: '0', hidden: true } });
  assert.deepEqual(name(), ['Actions, system warning. Show actions', 'Actions, system warning'], 'no pending part');
  summary.emit({ ...base, systemPolicy: { state: 'available', reason: null, warning: false },
    pending: { completeness: 'complete', text: '0', hidden: true } });
  assert.deepEqual(name(), ['Actions. Show actions', 'Actions']);
  shell.dispose();
});

test('WO-UI-G boot: marker and pending count together; the count, its "?" look, the pending line and the rail count are identical with and without the marker', async () => {
  const { bootWorkbench } = await entryModule;
  const host = entryHost();
  const page = shellPage();
  host.document.body.appendChild(page.byId('os-shell'));
  host.document.body.removeChild(host.tabs);
  host.document.body.removeChild(host.content);
  host.document.querySelector = (sel) => (sel === 'header.global-header' ? page.header : null);
  host.routes['/access/health'] = [200, { status: 'healthy', service: 'Os Access Service' }];
  host.routes['/access/ops/pending'] = [200, ssWrites(2)];
  host.routes['/access/ops/sessions/requests'] = [200, ssSessions(0)];
  host.routes['/access/ops/clients'] = [200, ufPolicy(true)];
  await withFetch((url, init) => host.fetch(url, init), async () => {
    const booted = bootWorkbench({ host });
    await booted.ready;
    await settle();
    const by = (id) => host.document.getElementById(id);
    const marker = by('actions-warning-marker');
    const railCount = () => cvFind(by('service-tabs'), (n) => /os-rail-count/.test(n.className))
      .map((n) => [n.textContent, n.hidden, n.attributes['data-completeness']]);
    const pendingView = () => {
      const badge = by('pending-badge');
      return [badge.textContent, badge.style.display, badge.attributes['data-completeness'], badge.title,
        badge.parentNode === by('actions-trigger'), by('actions-summary').textContent, railCount()];
    };
    const every = (ms) => Array.from(host.intervals.values()).filter((t) => t.ms === ms);
    const policy = async (answer) => { host.routes['/access/ops/clients'] = answer; every(30000)[0].fn(); await settle(); };
    assert.equal(marker.hidden, true, 'available: no marker');
    const without = pendingView();
    assert.equal(without[0], '2');
    assert.equal(without[1], 'inline', 'the count is shown');
    assert.equal(railCount().length, 1);
    await policy([200, ufPolicy(false)]);
    assert.equal(marker.hidden, false, 'the marker beside the count');
    assert.deepEqual(pendingView(), without, 'the count, the pending line and the rail count are unchanged');
    host.routes['/access/ops/pending'] = [200, ssWrites(3)];   // the count repaints while the marker is shown
    every(10000)[0].fn();
    await settle();
    assert.equal(marker.hidden, false);
    assert.deepEqual(pendingView(), ['3', 'inline', 'complete', without[3], true, '3 pending requests.', [['3', false, 'complete']]],
      'the count is the count, beside the marker');
    assert.equal(by('actions-trigger').attributes['aria-label'], 'Actions, system warning, 3 pending. Show actions');
    // The count's "?" look stays as it is beside the marker.
    host.routes['/access/ops/pending'] = [500, { detail: 'down' }];
    every(10000)[0].fn();
    await settle();
    const unknownWith = pendingView();
    assert.equal(unknownWith[2], 'unknown');
    await policy([200, ufPolicy(true)]);
    assert.equal(marker.hidden, true, 'gone after a confirmed available');
    assert.deepEqual(pendingView(), unknownWith, 'the "?" look identical without the marker');
    await policy([503, { detail: 'down' }]);
    assert.equal(marker.hidden, true, 'a failed read (unknown) shows none');
    booted.app.dispose?.();
  });
});

test('WO-UI-G marker CSS: the offline status token as the shared offline badge; beside the count\'s rule; tokens only, no motion', () => {
  const read = (name) => fs.readFileSync(path.join(__dirname, '..', '..', 'css', name), 'utf8').replace(/\r\n/g, '\n');
  const shellCss = read('shell.css');
  const rule = (css, selector) => {
    const at = css.indexOf(`${selector} {`);
    assert.ok(at >= 0, `${selector} exists`);
    return css.slice(at, css.indexOf('}', at) + 1);
  };
  const countAt = shellCss.indexOf('.os-header-icon > .os-count {');
  const base = rule(shellCss, '.os-header-icon > .os-bell-marker');
  const offline = rule(shellCss, '.os-header-icon > .os-bell-marker[data-status="offline"]');
  assert.ok(countAt >= 0 && shellCss.indexOf('.os-header-icon > .os-bell-marker {') > countAt, 'with the bell\'s and the count\'s rules');
  assert.match(offline, /color: var\(--os-status-offline\);/);
  assert.match(rule(read('components.css'), '.os-badge[data-status="offline"]'), /color: var\(--os-status-offline\);/,
    'the shared offline badge uses the same token');
  for (const css of [base, offline]) {
    assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b|rgba?\(|!important|transition|animation|display:/i, 'tokens only, no motion, hidden wins');
  }
  assert.match(base, /left: -5px;/, 'the other corner than the count (right: -5px)');
});


test('standard Chat keeps one thread across productive and verified Trial turns and refuses a stale reply', async () => {
  const live = { client_id: 'internal_2', device_id: 'spark', profile_id: 'trial',
    candidate_session_id: 'a'.repeat(64), candidate_bundle_id: 'b'.repeat(64), expected_instance_id: 'c'.repeat(64) };
  const target = { live, client_id: live.client_id, device_id: live.device_id, model: 'trial-model',
    occupancy: 'TRIAL', ready: true, assignment_detail: { ...live, runtime: 'vllm' } };
  const sends = [];
  const heavyClient = { async trial(action, body) {
    if (!action) return target;
    assert.equal(action, 'chat');
    const d = chatDeferred();
    sends.push({ body, d });
    return d.promise;
  } };
  const store = new G5RuntimeStatusStore({
    runtimeClient: {}, heavyClient, accessClient: {}, storage: bootStorage(),
    timers: { setInterval: () => 0, clearInterval() {}, setTimeout: () => 0, clearTimeout() {} },
  });
  store.pokePoll = () => {};
  store._profiles = [{ profile_id: 'p', model_id: 'productive', runtime: 'vllm', client_id: live.client_id }];
  store._statusQuality = 'LIVE';
  const change = async trial => {
    store._applyHeavy(trial
      ? { state: 'RUNNING', instance_id: live.expected_instance_id, control_state: 'CONTROLLED', readiness: 'READY' }
      : { state: 'READY', active_profile_id: 'p', active_runtime: 'vllm' });
    store._notify();
    await cvFlush();
  };
  const f = await chatViewFixture({ runtimeStore: store, heavyClient });
  await g5ActiveChat(f);
  const send = async text => {
    f.byId('chat-input').value = text;
    await f.byId('chat-send').dispatch('click');
  };
  await change(false);
  await send('first');
  f.m2.executes[0].d.resolve({ content: 'answer' });
  await cvFlush();
  await change(true);
  assert.equal(f.byId('chat-status-text').textContent, 'trial-model');
  assert.equal(f.byId('chat-max-tokens').style.display, '');
  f.byId('chat-max-tokens').value = '4096';
  await send('next');
  const reply = { instance: live, model: target.model, content: 'second' };
  assert.deepEqual(sends[0].body.messages.map(m => m.content), ['first', 'answer', 'next']);
  assert.equal(sends[0].body.max_tokens, 4096);
  assert.deepEqual(sends[0].body.instance, live);
  assert.equal(await f.session.resumePending(), 'pending');
  assert.deepEqual(f.m2.reads, []);
  assert.deepEqual(JSON.parse(f.storage.getItem('gepetto.chat.pending') || '{}'), {});
  sends[0].d.resolve(reply);
  await cvFlush();
  await change(false);
  await send('again');
  assert.deepEqual(f.m2.executes[1].options.messages.map(m => m.content),
    ['first', 'answer', 'next', 'second', 'again']);
  f.m2.executes[1].d.resolve({ content: 'ok' });
  await cvFlush();
  await change(true);
  const dossier = '  ' + 'α'.repeat(253685) + '\n';
  await send(dossier);
  assert.equal(sends[1].body.messages.at(-1).content, dossier);
  assert.equal(sends[1].body.messages[0].content, 'first');
  assert.equal(f.storage.getItem('gepetto.chat.unified'), null);
  sends[1].d.resolve(reply);
  await cvFlush();
  assert.equal(f.session.getSnapshot().pending, null);
  await send('last');
  sends[2].d.resolve({ ...reply, instance: { ...live, candidate_bundle_id: 'd'.repeat(64) } });
  await cvFlush();
  assert.equal(f.session.getSnapshot().messages.at(-1).content, 'last');
  assert.match(f.session.getSnapshot().notices.at(-1), /unverified/);
  assert.equal(f.m2.executes.length, 2);
  assert.equal(f.session.getSnapshot().pending, null);
});

test('Ollama 504 is safe once across live and recovery, failed user turns remain until New Chat', async () => {
  const f = await chatFixture();
  const client = new EsmM2Client();
  const result = { kind: 'error', error: 's2_ollama_timeout', correlation_id: 'cid-1' };
  client.request = async () => ({ status: 504, ok: false, json: async () => ({ ...result, reason: 'SECRET' }) });
  const original = f.port.execute;
  f.port.execute = client.execute.bind(client);
  const send = message => f.session.beginSend({ message, runtime: 'ollama', modelId: 'model' });
  assert.equal(await send('failed'), 'retry_recoverable');
  const recovered = { status: 'completed', result };
  const reload = await chatFixture({ stored: { 'gepetto.chat.pending': JSON.stringify(f.pendingMap()) } });
  for (const fixture of [f, reload]) {
    fixture.port.readQueue.push(recovered);
    assert.equal(await fixture.session.resumePending(), 'error_result');
    assert.deepEqual(fixture.session.getSnapshot().notices, ['❌ Ollama chat timed out (HTTP 504).']);
  }
  f.port.execute = original;
  const retained = send('same');
  assert.deepEqual(f.port.executes[0].options.messages.map(m => m.content), ['failed', 'same']);
  f.port.executes[0].gate.resolve({ content: 'ok' });
  await retained;
  f.session.clearChat();
  const empty = send('same');
  assert.deepEqual(f.port.executes[1].options.messages, [{ role: 'user', content: 'same' }]);
  f.port.executes[1].gate.resolve({ content: 'ok' });
  await empty;
});
