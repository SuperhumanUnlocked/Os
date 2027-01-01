// No fetch, no storage, no window/document globals. Final-path Chat view (D2 port).
//
// WHY: the classic Chat ((retired AP-9a) panels/chat-view.js +
// (retired AP-9a) chat-view-renderer.js + chat-view-worker.js) owned its own send, rehydrate
// poll and storage, and reached window.serviceHub and the Runtime panel for
// status. Here the view is
// only a projection. The app-owned ChatSession (chat-session.js) owns the
// command, the result and storage; RuntimeStatusStore owns runtime status.
// The view builds its DOM once at mount, subscribes only while active, renders
// the session's arrivals (full result objects) once and acknowledges them, and
// drives resumePending() on today's 2 s cadence while a send is pending and
// not in flight. Leaving Chat stops the view's timers and subscriptions, never
// an operation. Markup, ids, classes and strings are transcribed from those
// classic files (line map in the AP-4b-chat report). `platform` injects timers,
// clock and clipboard, so nothing below reads a host global directly.
//
// Os V1 presentation (BL-185 AP-6, concept §D5a): the markup carries the shared
// component classes of css/components.css (os-btn, os-input, os-select,
// os-message[data-role], os-disclosure, os-callout, os-notice, os-meta,
// os-tag, os-pending, os-empty) beside the historic hook classes; css/chat.css
// only lays the view out. No emoji in the view's own chrome: the readiness
// lamp is a shape (data-status), labels are words. Behaviour is unchanged.
//
// Provenance: every `<file>:<lines>` cite below names a classic file retired in
// AP-9a (251d37ed); a bare `(retired AP-9a) panels/chat-view.js` there is the classic
// (retired AP-9a) panels/chat-view.js, not this file.

// Polish round 1 (BL-185 AP-X-2a, PL review 2026-11-07): the header names the
// device (the slot's Access display name, store getSlots(); the slot id when
// it has none) and stands on its own surface; a runtime state change no longer
// posts a notice into the thread (the header already says it); assistant
// replies are a safe Markdown subset (shared/markdown.js: DOM from text nodes,
// never innerHTML of reply text) in a bounded reading column; the worker's
// elapsed time is a notice row with a badge; the budget select is labelled
// and explains each option. Send, pending and storage are unchanged.
//
// Premium refinement (BL-185 AP-X-2b-2, Design Delta §3/§5, E18): each user and
// Os message carries an avatar (an outline glyph / the approved Ouroboros
// symbol, X-2b-0b); an Os reply, the worker's wait included, stands on
// the shared tinted panel (os-message-panel); Copy and Send are glyph icon
// buttons whose words stay their accessible names; the composer is the shared
// pill (os-composer); the budget is "Response length" in English (F185-72).
// Markup and classes only: every send, pending, arrival and storage path is
// unchanged.
//
// Identity bar (BL-185 AP-X-3b, PL review 2026-11-08): the header has no
// "Chat" heading; it is the client tag (slot display name), a readiness pill
// (lamp shape + one word: Ready / Starting / Stopping / Stopped / Error, and
// Stale when the store's last read failed), the model meta (runtime family +
// active model) and New Chat. Send is an inline SVG paper plane; every glyph
// is the shell's icon family (PM1 ruling: stroke 1.75, 24 viewBox, 20 px).
// The send gate, the status route and every data path are unchanged.

import { renderMarkdown } from '../../shared/markdown.js';

// (retired AP-9a) panels/chat-view.js:37 CV_REHYDRATE_POLL_MS.
export const CHAT_RESUME_POLL_MS = 2000;
// (retired AP-9a) chat-view-worker.js:193-197 worker elapsed counter.
const ELAPSED_TICK_MS = 1000;
// (retired AP-9a) chat-view-renderer.js:287 "Copied!" reset.
const COPY_RESET_MS = 1500;
// (retired AP-9a) chat-view-renderer.js:326-330 system messages FIFO.
const SYSTEM_MESSAGE_LIMIT = 5;

// (retired AP-9a) chat-view-renderer.js:84-89, now a shape (os-status-icon):
// READY healthy; coming up or going down pending; ERROR offline; a stopped
// runtime is information, not a failure (design §6.2).
const LAMP_STATUS = {
  STOPPED: 'info', OFF: 'info',
  STARTING: 'pending', CHECKING: 'pending', WARMING: 'pending', STOPPING: 'pending',
  READY: 'healthy',
  ERROR: 'offline',
};
// (retired AP-9a) chat-view-renderer.js:100.
const LOADING_STATES = ['STARTING', 'CHECKING', 'WARMING'];

// The readiness pill's word (X-3b), one per lamp shape. A stopped runtime is
// "Stopped" (information), never a failure; only READY says "Ready", so an
// ERROR or any unlisted state can never read as ready.
export const READINESS_WORD = Object.freeze({
  READY: 'Ready',
  STARTING: 'Starting', CHECKING: 'Starting', WARMING: 'Starting',
  STOPPING: 'Stopping',
  ERROR: 'Error',
  STOPPED: 'Stopped', OFF: 'Stopped',
});
// The store's "last read failed" snapshot quality (runtime-status-store.js
// RSS_QUALITY_STALE): the state shown is not current, so the pill says so.
const STATUS_QUALITY_STALE = 'UNKNOWN_STATUS_STALE';
export const READINESS_STALE_WORD = 'Stale';

// The Send glyph (X-3b): a paper plane in the shell's icon family
// (24 viewBox, stroke 1.75, drawn at 20 px; PM1 ruling 2026-11-08).
const SVG_NS = 'http://www.w3.org/2000/svg';
export const SEND_ICON_PATHS = Object.freeze(['M21 3L10.5 13.5', 'M21 3l-6.5 18-4-7.5L3 9.5z']);

// The Os avatar's symbol (X-2b-0b): served from the UI's own assets, 1x/2x/3x.
// X-1 (F185-73): versioned with config.js's uiBuild, so a release changes the
// URLs and no browser keeps an older symbol.
export function osSymbolSources(build) {
  const q = build ? `?v=${encodeURIComponent(String(build))}` : '';
  return {
    src: `assets/os-symbol@1x.png${q}`,
    srcset: ['1x', '2x', '3x'].map((k) => `assets/os-symbol@${k}.png${q} ${k}`).join(', '),
  };
}
export const OS_SYMBOL_SRC = osSymbolSources('').src;
export const OS_SYMBOL_SRCSET = osSymbolSources('').srcset;

// (retired AP-9a) chat-view-renderer.js:39-45.
const MAX_TOKEN_OPTIONS = [
  ['', 'Profile default'], ['2048', '2k'], ['4096', '4k'], ['8192', '8k'], ['16384', '16k'],
];
// The budget's label and what each choice means (AP-X-2a, F185-66; English
// since X-2b-2, F185-72): the most output tokens one request may produce;
// "Profile default" sends none.
export const MAX_TOKENS_LABEL = 'Response length';
export const MAX_TOKEN_HELP = Object.freeze({
  '': 'Profile default: the length the model profile is qualified for (no limit is sent).',
  2048: 'Up to 2,048 tokens: short answers, done quickly.',
  4096: 'Up to 4,096 tokens: typical answers, some code included.',
  8192: 'Up to 8,192 tokens: long answers or larger code blocks.',
  16384: 'Up to 16,384 tokens: very long output; takes correspondingly longer.',
});

function _hostPlatform() {
  const host = globalThis;
  return {
    setInterval: (fn, ms) => host.setInterval(fn, ms),
    clearInterval: (id) => host.clearInterval(id),
    now: () => Date.now(),
    clipboardWrite: (text) => (host.navigator && host.navigator.clipboard
      ? host.navigator.clipboard.writeText(text)
      : Promise.reject(new Error('clipboard unavailable'))),
  };
}

// The served escapeHtml ((retired AP-9a) panels/chat-view.js:758-762) is textContent -> innerHTML,
// which escapes exactly &, < and >.
function escapeHtml(text) {
  return String(text === null || text === undefined ? '' : text)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

// (retired AP-9a) panels/chat-view.js:723-751.
function extractThinkBlock(content) {
  let match = content.match(/<think>([\s\S]*?)<\/think>/);
  if (match) {
    return { think: match[1].trim(), rest: content.replace(/<think>[\s\S]*?<\/think>/, '').trim() };
  }
  match = content.match(/&lt;think&gt;([\s\S]*?)&lt;\/think&gt;/);
  if (match) {
    return { think: match[1].trim(), rest: content.replace(/&lt;think&gt;[\s\S]*?&lt;\/think&gt;/, '').trim() };
  }
  match = content.match(/^([\s\S]*?)<\/think>([\s\S]*)$/)
       || content.match(/^([\s\S]*?)&lt;\/think&gt;([\s\S]*)$/);
  if (match) return { think: match[1].trim(), rest: match[2].trim() };
  return { think: null, rest: content };
}

// (retired AP-9a) panels/chat-view.js:690-716.
function formatTelemetry(data) {
  let timeStr = '—';
  if (data.timing?.latency_ms) {
    timeStr = `${(data.timing.latency_ms / 1000).toFixed(1)}s`;
    if (data.timing.first_token_ms) {
      timeStr += ` (ttft: ${(data.timing.first_token_ms / 1000).toFixed(1)}s)`;
    }
  }
  let tokenStr = '—';
  const total = data.tokens?.total_tokens ?? data.tokens?.total ?? null;
  if (total !== null && total > 0) {
    const prompt = data.tokens?.prompt_tokens ?? data.tokens?.prompt ?? null;
    const completion = data.tokens?.completion_tokens ?? data.tokens?.completion ?? null;
    tokenStr = prompt !== null && completion !== null ? `${total} (${prompt}+${completion})` : `${total} tokens`;
  }
  const modelId = data.engine_used || data.engine || data.model || '—';
  return { time: timeStr, tokens: tokenStr, model: modelId };
}

// (retired AP-9a) chat-view-worker.js:205-217.
function formatWorkerTelemetry(result) {
  return {
    time: result.diagnostics?.total_wall_clock_ms
      ? (result.diagnostics.total_wall_clock_ms / 1000).toFixed(1) + 's'
      : '—',
    tokens: `${result.diagnostics?.messages_array_tokens_final || '—'} ctx`,
    model: result.model_id || '—',
    turns: result.diagnostics?.total_turns || 0,
    tool_calls: result.diagnostics?.total_tool_calls || 0,
  };
}

// (retired AP-9a) chat-view-worker.js:224-237.
function truncateToolArgs(args) {
  if (typeof args === 'string') return args.length > 80 ? args.substring(0, 77) + '…' : args;
  if (typeof args === 'object') {
    const entries = Object.entries(args);
    if (entries.length === 0) return '(no args)';
    return entries.map(([k, v]) => {
      const val = String(v);
      return `${k}: ${val.length > 40 ? val.substring(0, 37) + '…' : val}`;
    }).join(', ');
  }
  return String(args);
}

// A class test that works on a className string (the view sets classes as
// strings; the system-message lookups below must keep matching).
function _hasClass(node, name) {
  return ` ${node.className} `.includes(` ${name} `);
}

function _messageKey(m) {
  return [m.role, m.correlation_id || '', m.kind || '', m.content].join('\u0000');
}

function _startsWith(list, prefix) {
  return prefix.length <= list.length && prefix.every((item, i) => item === list[i]);
}

/**
 * Chat view over the app-owned ChatSession and RuntimeStatusStore.
 *
 * @param {object} options
 * @param {{getSnapshot: Function, subscribe: Function, beginSend: Function,
 *          resumePending: Function, acknowledgeArrival: Function, clearChat: Function}} options.chatSession
 * @param {{getSnapshot: Function, subscribe: Function, getSelectedProfile?: Function,
 *          ensureProfiles?: Function, pokePoll?: Function}} options.runtimeStore
 *   status source; subscribe() does not emit on subscribe (D6), so activate paints once itself
 * @param {(result: object) => {budgetNotice: {text: string}|null,
 *          partialOutput: {marker: string, kindLabel: string, escapedText: string}|null}} options.completionContract
 *   CompletionContractView.buildCompletionContractView (already-escaped text)
 * @param {(id: string) => any} [options.navigate]  status-bar link to 'runtime-launch'
 * @param {object} [options.config]
 * @param {{setInterval?: Function, clearInterval?: Function, now?: () => number,
 *          clipboardWrite?: (text: string) => Promise<void>}} [options.platform]
 *   host timers, clock and clipboard by default
 * @returns {{mount(root: any): void, activate(ctx: {isCurrent: () => boolean}): void,
 *            deactivate(): void, dispose(): void}}
 *   D2 view port: mount once; activate is idempotent and paints nothing when
 *   isCurrent() is false; deactivate keeps the draft and scroll; dispose is final.
 */
export function createChatView({
  chatSession, runtimeStore, completionContract, navigate, config = {}, platform,
} = {}) {
  if (!chatSession || typeof chatSession.subscribe !== 'function'
      || typeof chatSession.acknowledgeArrival !== 'function') {
    throw new TypeError('createChatView: chatSession port required');
  }
  if (!runtimeStore || typeof runtimeStore.getSnapshot !== 'function'
      || typeof runtimeStore.subscribe !== 'function') {
    throw new TypeError('createChatView: runtimeStore port required');
  }
  if (typeof completionContract !== 'function') {
    throw new TypeError('createChatView: completionContract port required');
  }
  const p = Object.assign(_hostPlatform(), platform || {});
  const slotId = chatSession.getSnapshot().slotId;

  let doc = null;
  const el = {};
  const domListeners = [];
  const copyTimers = new Set();
  let mounted = false;
  let disposed = false;
  let isCurrent = null;            // set while active
  let unsubscribeSession = null;
  let unsubscribeStore = null;
  let resumeTimer = null;
  let savedScroll = null;

  // Status ((retired AP-9a) panels/chat-view.js:68-73).
  let lastStatus = null;
  let activeProfiles = [];
  let multipleProfilesActive = false;

  // Thread projection: keys of the rendered messages, notices already shown,
  // and the one loading indicator {node, cid, kind, startMs, elapsedNode, timer}.
  let rendered = [];
  let seenNotices = [];
  let loading = null;
  let lastSessionStatus = null;

  const _active = () => Boolean(isCurrent) && !disposed && isCurrent();

  // --- DOM helpers -----------------------------------------------------------

  function _el(tag, { id, className, text } = {}) {
    const node = doc.createElement(tag);
    if (id) node.id = id;
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // An inline SVG icon (X-3b): 24 viewBox, drawn at 20 px; stroke, width and
  // caps come from components.css `.os-icon` (the shell's family, 1.75).
  function _svgIcon(paths) {
    const make = (tag) => (typeof doc.createElementNS === 'function'
      ? doc.createElementNS(SVG_NS, tag) : doc.createElement(tag));
    const svg = make('svg');
    svg.setAttribute('class', 'os-icon');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '20');
    svg.setAttribute('height', '20');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    for (const d of paths) {
      const path = make('path');
      path.setAttribute('d', d);
      svg.appendChild(path);
    }
    return svg;
  }

  function _on(node, type, fn) {
    node.addEventListener(type, fn);
    domListeners.push([node, type, fn]);
  }

  function _timestamp() {
    return new Date(p.now()).toLocaleTimeString();
  }

  function _scrollToBottom() {
    el.messages.scrollTop = el.messages.scrollHeight;
  }

  function _emptyState() {
    // (retired AP-9a) chat-view-renderer.js:29-31 / :194-198.
    const node = _el('div', { className: 'os-empty' });
    node.appendChild(_el('p', { text: 'Start a runtime in RuntimeLaunch to begin chatting' }));
    return node;
  }

  function _removeEmptyState() {
    if (el.empty && el.empty.parentNode === el.messages) el.messages.removeChild(el.empty);
    el.empty = null;
  }

  function _copyButton(text) {
    // (retired AP-9a) chat-view-renderer.js:268, :281-290; chat-view-worker.js:144, :150-159.
    // X-2b-2: a glyph icon button; its words ("Copy" / "Copied!") stay its
    // accessible name, the glyph follows them.
    const btn = _el('button', { className: 'copy-btn os-btn os-btn-icon', text: 'Copy' });
    btn.setAttribute('type', 'button');
    btn.setAttribute('data-glyph', 'copy');
    btn.title = 'Copy message';
    btn.setAttribute('data-copy-target', 'true');
    btn.addEventListener('click', () => {
      Promise.resolve(p.clipboardWrite(text)).then(() => {
        if (disposed) return;
        btn.textContent = 'Copied!';
        btn.setAttribute('data-glyph', 'check');
        const id = p.setInterval(() => {
          p.clearInterval(id);
          copyTimers.delete(id);
          btn.textContent = 'Copy';
          btn.setAttribute('data-glyph', 'copy');
        }, COPY_RESET_MS);
        copyTimers.add(id);
      }, () => {});
    });
    return btn;
  }

  // The message avatar (Delta §3; decoration, the role label names the
  // speaker): an outline glyph for the operator; for a reply the approved
  // Ouroboros symbol (X-2b-0b, PL ruling E24: glow set, 36 px, PNG).
  function _avatar(role) {
    const node = _el('span', { className: 'os-avatar' });
    node.setAttribute('data-role', role);
    node.setAttribute('aria-hidden', 'true');
    if (role === 'assistant') {
      const img = _el('img', { className: 'os-avatar-img' });
      const symbol = osSymbolSources(config && config.uiBuild);
      img.setAttribute('src', symbol.src);
      img.setAttribute('srcset', symbol.srcset);
      img.setAttribute('alt', 'Os');
      img.setAttribute('width', '36');
      img.setAttribute('height', '36');
      node.appendChild(img);
    }
    return node;
  }

  // --- mount ((retired AP-9a) chat-panel.js:101-109 wrapper + chat-view-renderer.js:12-51) ----

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;

    const panel = _el('div', { id: 'chat-panel' });
    const container = _el('div', { id: 'chat-view-container' });
    const view = _el('div', { id: 'chat-view', className: 'chat-view' });

    // Header (X-3b, PL review 2026-11-08): one compact identity bar, no heading.
    //   client tag (the slot's display name) · readiness pill (shape + word) ·
    //   model meta (runtime family tag + the active model, or the route to
    //   RuntimeLaunch) · New Chat on the right.
    const bar = _el('div', { id: 'chat-status-bar', className: 'status-bar' });
    const left = _el('div', { className: 'status-bar-left' });
    const identity = _el('div', { id: 'chat-identity', className: 'chat-identity' });
    el.device = _el('span', { className: 'chat-device os-tag', text: slotId });
    el.device.title = slotId;
    identity.appendChild(el.device);
    el.readiness = _el('span', { className: 'chat-readiness' });
    el.readiness.setAttribute('data-status', 'info');
    el.lamp = _el('span', { id: 'chat-status-lamp', className: 'status-lamp os-status-icon' });
    el.lamp.setAttribute('aria-hidden', 'true');
    el.stateWord = _el('span', { className: 'chat-state-word', text: READINESS_WORD.STOPPED });
    el.readiness.appendChild(el.lamp);
    el.readiness.appendChild(el.stateWord);
    const meta = _el('span', { className: 'chat-model-meta' });
    el.badge = _el('span', { id: 'chat-runtime-badge', className: 'runtime-badge os-tag' });
    el.badge.style.display = 'none';
    el.statusText = _el('span', {
      id: 'chat-status-text', className: 'status-text', text: 'Start a runtime in RuntimeLaunch',
    });
    meta.appendChild(el.badge);
    meta.appendChild(el.statusText);
    left.appendChild(identity);
    left.appendChild(el.readiness);
    left.appendChild(meta);
    el.newChat = _el('button', { id: 'chat-new-chat', className: 'os-btn os-btn-secondary', text: 'New Chat' });
    bar.appendChild(left);
    bar.appendChild(el.newChat);

    el.system = _el('div', { id: 'chat-system-messages', className: 'system-messages-container' });

    el.messages = _el('div', { id: 'chat-messages', className: 'chat-messages' });
    el.empty = _emptyState();
    el.messages.appendChild(el.empty);

    const area = _el('div', { className: 'chat-input-area os-composer' });
    const row = _el('div', { className: 'chat-input-row' });
    el.input = _el('textarea', { id: 'chat-input', className: 'chat-input os-input' });
    el.input.setAttribute('rows', '3');
    el.input.setAttribute('aria-label', 'Chat message input');
    el.input.placeholder = 'Start a runtime first...';
    el.input.disabled = true;
    const controls = _el('div', { className: 'chat-input-controls' });
    el.maxTokens = _el('select', { id: 'chat-max-tokens', className: 'max-tokens-select os-select' });
    el.maxTokens.setAttribute('aria-label', `${MAX_TOKENS_LABEL} (max output tokens)`);
    el.maxTokens.title = MAX_TOKEN_HELP[''];
    for (const [value, label] of MAX_TOKEN_OPTIONS) {
      const option = _el('option', { text: label });
      option.value = value;
      option.title = MAX_TOKEN_HELP[value];
      if (value === '') option.selected = true;
      el.maxTokens.appendChild(option);
    }
    el.budget = _el('label', { className: 'chat-budget', text: MAX_TOKENS_LABEL });
    el.budget.appendChild(el.maxTokens);
    // A primary icon button (X-3b): an inline SVG paper plane in the shell's
    // icon family; "Send" is its accessible name (aria-label).
    el.send = _el('button', { id: 'chat-send', className: 'send-btn os-btn os-btn-primary os-btn-icon' });
    el.send.setAttribute('aria-label', 'Send');
    el.send.appendChild(_svgIcon(SEND_ICON_PATHS));
    el.send.title = 'Send (Enter)';
    el.send.disabled = true;
    controls.appendChild(el.budget);
    controls.appendChild(el.send);
    row.appendChild(el.input);
    row.appendChild(controls);
    area.appendChild(row);

    view.appendChild(bar);
    view.appendChild(el.system);
    view.appendChild(el.messages);
    view.appendChild(area);
    container.appendChild(view);
    panel.appendChild(container);
    root.appendChild(panel);
    el.panel = panel;

    // panels/chat-view.js:104-114 handlers; (retired AP-9a) renderer.js:21 inline onclick -> listener.
    _on(el.send, 'click', () => { handleSend(); });
    _on(el.input, 'keydown', handleKeydown);
    _on(el.statusText, 'click', handleStatusClick);
    _on(el.newChat, 'click', () => chatSession.clearChat());
    // The help line follows the choice (the option titles say the same).
    _on(el.maxTokens, 'change', () => { el.maxTokens.title = MAX_TOKEN_HELP[el.maxTokens.value] || MAX_TOKEN_HELP['']; });
  }

  // --- status (panels/chat-view.js:355-437, (retired AP-9a) chat-view-renderer.js:60-179) ----------

  function _storeSnapshot() {
    return runtimeStore.getSnapshot() || {};
  }

  function _deriveStatus(snap) {
    // (retired AP-9a) panels/chat-view.js:387-413.
    if (snap.trial) {
      const trial = snap.trial;
      const ready = trial.instance.client_id === slotId && snap.statusQuality === 'LIVE';
      return { state: ready ? 'READY' : 'STOPPED', active_runtime: trial.runtime, trial };
    }
    const heavy = snap.heavy;
    const heavyActive = heavy && heavy.state && !['STOPPED', 'OFF', 'UNKNOWN'].includes(heavy.state);
    if (heavy?.state === 'RUNNING' && !heavy.activeProfileId && !heavy.activeRuntime) {
      return { state: 'CHECKING' };
    }
    if (heavyActive) {
      return {
        state: heavy.state,
        active_runtime: heavy.activeRuntime,
        active_profile_id: heavy.activeProfileId,
        health_checks: heavy.healthChecks || null,
        last_error: heavy.lastError,
      };
    }
    if (snap.ollama && snap.ollama.active) return { state: 'READY', active_runtime: 'ollama' };
    return { state: (heavy && heavy.state && heavy.state !== 'UNKNOWN') ? heavy.state : 'STOPPED' };
  }

  function _activeProfileDto() {
    // (retired AP-9a) panels/chat-view.js:466-474, profiles from the store snapshot only.
    if (lastStatus?.active_runtime === 'ollama') return null;
    const profileId = lastStatus?.active_profile_id;
    if (!profileId) return null;
    const profiles = _storeSnapshot().profiles;
    if (!Array.isArray(profiles) || profiles.length === 0) return null;
    return profiles.find((pr) => pr.profile_id === profileId) || null;
  }

  function _workerReady() {
    // (retired AP-9a) panels/chat-view.js:482-489.
    const dto = _activeProfileDto();
    return Boolean(dto && dto.worker_capable);
  }

  function _selectedOllamaModel() {
    return typeof runtimeStore.getSelectedProfile === 'function'
      ? runtimeStore.getSelectedProfile(slotId, 'ollama')
      : null;
  }

  function _onStoreStatus() {
    const snap = _storeSnapshot();
    const running = (snap.profiles || []).filter(
      (pr) => pr.client_id === slotId && pr.runtime_status === 'RUNNING',
    );
    activeProfiles = running;
    multipleProfilesActive = !snap.trial && running.length > 1;
    // A state change is the header's to show (F185-61): the per-transition
    // notices of (retired AP-9a) panels/chat-view.js:420-437 are retired.
    lastStatus = _deriveStatus(snap);
    _paintDevice();
    renderStatus();
  }

  function _paintDevice() {
    // F185-60: the slot's device name is its Access display name, as the store
    // hydrated it (runtime-status-store.js hydrate(): /access/ops/clients
    // display_name -> getSlots()); without one the slot id stays.
    const slots = typeof runtimeStore.getSlots === 'function' ? runtimeStore.getSlots() : [];
    const mine = (slots || []).find((s) => s && s.slot_id === slotId);
    const name = mine && mine.display_name ? String(mine.display_name) : slotId;
    if (el.device.textContent !== name) el.device.textContent = name;
  }

  function renderStatus() {
    // (retired AP-9a) chat-view-renderer.js:60-179; Ollama label from the store, not the Runtime panel.
    const state = lastStatus?.state || 'OFF';
    const isOllama = lastStatus?.active_runtime === 'ollama';
    let activeProfile;
    let healthChecks;
    if (isOllama) {
      activeProfile = _selectedOllamaModel() || 'Ollama';
    } else {
      activeProfile = lastStatus?.trial?.model || lastStatus?.active_profile_id;
      healthChecks = lastStatus?.health_checks;
    }

    // The pill (X-3b): the lamp shape and one word. A stale snapshot (the last
    // Router read failed) is "Stale" whatever state it last held, so a state
    // that is not current never reads as Ready.
    const stale = _storeSnapshot().statusQuality === STATUS_QUALITY_STALE;
    el.readiness.setAttribute('data-status', stale ? 'stale' : (LAMP_STATUS[state] || 'info'));
    el.stateWord.textContent = stale ? READINESS_STALE_WORD : (READINESS_WORD[state] || READINESS_WORD.STOPPED);
    el.lamp.classList.toggle('lamp-loading', LOADING_STATES.includes(state));
    el.lamp.classList.toggle('lamp-steady', state === 'READY');

    // The model meta: the active model when ready, else the route to
    // RuntimeLaunch (the pill already names the state).
    const dto = isOllama ? null : _activeProfileDto();
    const model = isOllama ? activeProfile : ((dto && (dto.model_display_name || dto.model_id)) || activeProfile);
    let statusText;
    let isClickable = true;
    switch (state) {
      case 'STARTING':
      case 'WARMING':
      case 'STOPPING':
        statusText = model ? `${model} · see RuntimeLaunch` : 'See RuntimeLaunch';
        break;
      case 'CHECKING':
        statusText = healthChecks
          ? `Health check ${healthChecks.attempted}/${healthChecks.max} · see RuntimeLaunch`
          : 'Health check · see RuntimeLaunch';
        break;
      case 'READY':
        statusText = model || 'unknown model';
        isClickable = false;
        break;
      case 'ERROR': statusText = 'Check RuntimeLaunch'; break;
      default: statusText = 'Start a runtime in RuntimeLaunch'; break;
    }
    // Stale: the words change, the route does not (behaviour frozen: the line
    // is a link exactly when it was one before X-3b).
    if (stale) statusText = isClickable ? 'Status not current · see RuntimeLaunch' : 'Status not current';
    el.statusText.textContent = statusText;
    el.statusText.classList.toggle('clickable', isClickable);

    // Gate: READY && no pending send for this slot (M6; (retired AP-9a) renderer.js:142-153).
    const isReady = state === 'READY';
    const canSend = isReady && !chatSession.getSnapshot().pending;
    el.input.disabled = !canSend;
    el.input.placeholder = isReady
      ? 'Message... (Enter to send, Shift+Enter for new line)'
      : 'Start a runtime first...';
    el.send.disabled = !canSend;
    // A send in flight shows on the button (busy), without moving anything.
    el.send.setAttribute('aria-busy', isReady && chatSession.getSnapshot().pending ? 'true' : 'false');

    el.maxTokens.style.display = isReady && (lastStatus?.trial || _workerReady()) ? '' : 'none';
    el.budget.style.display = el.maxTokens.style.display;

    let runtimeType = null;
    if (lastStatus?.trial) {
      runtimeType = lastStatus.trial.runtime;
    } else if (isOllama) {
      runtimeType = 'ollama';
    } else if (state !== 'OFF' && state !== 'STOPPED') {
      const pid = lastStatus?.active_profile_id || '';
      runtimeType = pid.startsWith('trt-') ? 'tensorrt' : 'vllm';
    }
    if (runtimeType) {
      const labels = { ollama: 'Ollama', vllm: 'vLLM', tensorrt: 'TRT-LLM' };
      el.badge.textContent = labels[runtimeType] || runtimeType;
      el.badge.style.display = '';
    } else {
      el.badge.style.display = 'none';
    }
  }

  // --- system messages ((retired AP-9a) chat-view-renderer.js:302-360) -----------------------

  function _systemChildren() {
    return Array.from(el.system.children).filter((n) => _hasClass(n, 'system-message'));
  }

  function showSystemMessage(content) {
    const div = _el('div', { className: 'system-message os-notice' });
    div.appendChild(_el('span', { className: 'system-message-content', text: String(content) }));
    div.appendChild(_el('span', { className: 'system-message-time os-meta', text: _timestamp() }));
    const dismiss = _el('button', {
      className: 'system-message-dismiss os-btn os-btn-secondary os-btn-icon', text: '×',
    });
    dismiss.setAttribute('data-glyph', 'dismiss');           // X-3b: the shell's icon family
    dismiss.title = 'Dismiss';
    dismiss.setAttribute('aria-label', 'Dismiss this notice');
    dismiss.addEventListener('click', () => {
      if (div.parentNode) div.parentNode.removeChild(div);
      _updateClearAll();
    });
    div.appendChild(dismiss);
    el.system.appendChild(div);
    let shown = _systemChildren();
    while (shown.length > SYSTEM_MESSAGE_LIMIT) {
      el.system.removeChild(shown[0]);
      shown = _systemChildren();
    }
    _updateClearAll();
  }

  function _updateClearAll() {
    const count = _systemChildren().length;
    let clear = Array.from(el.system.children).find((n) => _hasClass(n, 'system-messages-clear')) || null;
    if (count >= 2) {
      if (!clear) {
        clear = _el('button', { className: 'system-messages-clear os-btn os-btn-secondary', text: 'Clear all' });
        clear.addEventListener('click', () => {
          _systemChildren().forEach((n) => el.system.removeChild(n));
          if (clear.parentNode) clear.parentNode.removeChild(clear);
        });
        el.system.appendChild(clear);
      }
    } else if (clear) {
      el.system.removeChild(clear);
    }
  }

  function _renderNotices(notices) {
    // Notices are append-only, capped and emptied by New Chat: show only the
    // part not yet shown (smallest overlap of the old tail with the new head).
    let shift = 0;
    while (shift < seenNotices.length && !_startsWith(notices, seenNotices.slice(shift))) shift += 1;
    const fresh = notices.slice(seenNotices.length - shift);
    seenNotices = notices.slice();
    fresh.forEach((text) => showSystemMessage(text));
  }

  // --- bubbles ---------------------------------------------------------------

  function _proseBody(text) {
    const node = renderMarkdown(doc, text);
    node.className = 'message-content os-message-body os-prose';
    return node;
  }

  function _appendBubble(role, content, options = {}) {
    // (retired AP-9a) chat-view-renderer.js:214-295 (non-loading branch).
    _removeEmptyState();
    const div = _el('div', {
      className: `message ${role}${options.kind === 'worker' ? ' worker-result' : ''} os-message`
        + (role === 'assistant' ? ' os-message-panel' : ''),
    });
    div.setAttribute('data-role', role);
    // E22 (PL, F185-76): the assistant is named "Os", as its avatar mark.
    const label = role === 'user' ? 'You' : role === 'system' ? 'System' : 'Os';
    const { think, rest } = extractThinkBlock(String(content));
    let html = `
        <div class="message-header os-message-head">
          <span class="os-message-role">${label}</span>
          <span class="os-meta">${_timestamp()}</span>
        </div>
      `;
    if (think) {
      html += `
          <details class="think-block os-disclosure">
            <summary>Thinking</summary>
            <div class="think-content os-disclosure-body">${escapeHtml(think)}</div>
          </details>
        `;
    }
    // A reply is read as Markdown (DOM built from text nodes); the operator's
    // own words and system lines stay plain text.
    if (role !== 'assistant') html += `<div class="message-content os-message-body">${escapeHtml(rest)}</div>`;
    div.innerHTML = html;
    if (role === 'assistant') div.appendChild(_proseBody(rest));

    if (options.telemetry && role === 'assistant') {
      const t = options.telemetry;
      const tel = _el('div', { className: 'telemetry os-message-foot' });
      tel.innerHTML = `
            <span class="os-meta"><span class="os-meta-label">Time</span> ${escapeHtml(t.time)}</span>
            <span class="os-meta"><span class="os-meta-label">Tokens</span> ${escapeHtml(t.tokens)}</span>
            <span class="os-meta"><span class="os-meta-label">Model</span> ${escapeHtml(t.model || t.engine || '—')}</span>
          `;
      tel.appendChild(_copyButton(String(content)));
      div.appendChild(tel);
    } else if (role === 'assistant' || role === 'user') {
      const tel = _el('div', { className: 'telemetry os-message-foot' });
      tel.appendChild(_copyButton(String(content)));
      div.appendChild(tel);
    }
    if (role === 'assistant' || role === 'user') div.appendChild(_avatar(role));
    el.messages.appendChild(div);
    _scrollToBottom();
    return div;
  }

  function _appendWorkerBubble(result) {
    // (retired AP-9a) chat-view-worker.js:32-163.
    _removeEmptyState();
    const div = _el('div', { className: 'message assistant worker-result os-message os-message-panel' });
    div.setAttribute('data-role', 'assistant');
    const tel = formatWorkerTelemetry(result);
    const diagnostics = result.diagnostics;

    let html = `
      <div class="message-header os-message-head">
        <span class="os-message-role">Os Worker</span>
        <span class="os-meta">${_timestamp()}</span>
      </div>
    `;
    if (diagnostics?.think_block_count > 0) {
      const thinkContent = diagnostics.think_blocks?.length
        ? diagnostics.think_blocks.map((b) => escapeHtml(b)).join('\n---\n')
        : `${diagnostics.think_block_count} blocks (${diagnostics.think_block_chars_total || 0} chars)`;
      html += `
        <details class="think-block os-disclosure">
          <summary>Thinking (${diagnostics.think_block_count} blocks)</summary>
          <div class="think-content os-disclosure-body">${thinkContent}</div>
        </details>
      `;
    }
    if (diagnostics?.tool_call_log?.length > 0) {
      const toolLines = diagnostics.tool_call_log.map((tc) => {
        const name = tc.tool_name || tc.name || 'unknown';
        const args = truncateToolArgs(tc.arguments || tc.args || {});
        const status = tc.status || tc.result?.status || '—';
        const reason = tc.was_error ? (tc.remediation || tc.message || '') : '';
        const reasonHtml = reason ? `<span class="tool-reason">${escapeHtml(reason)}</span>` : '';
        return `<div class="tool-call-entry">
          <span class="tool-name">${escapeHtml(name)}</span>
          <span class="tool-args">${escapeHtml(args)}</span>
          <span class="tool-status">${escapeHtml(status)}</span>
          ${reasonHtml}
        </div>`;
      }).join('');
      html += `
        <details class="tool-call-log os-disclosure">
          <summary>Tool calls (${diagnostics.tool_call_log.length})</summary>
          <div class="tool-call-list os-disclosure-body">${toolLines}</div>
        </details>
      `;
    }

    // BL-130: the injected render model carries ALREADY-ESCAPED text.
    const completion = completionContract(result);
    if (completion.budgetNotice) {
      html += `<div class="worker-error os-callout" data-status="degraded">${completion.budgetNotice.text}</div>`;
    }
    let answer = null;
    if (result.final_answer) {
      const { think, rest } = extractThinkBlock(String(result.final_answer));
      if (think && diagnostics?.think_block_count === 0) {
        html += `
          <details class="think-block os-disclosure">
            <summary>Thinking</summary>
            <div class="think-content os-disclosure-body">${escapeHtml(think)}</div>
          </details>
        `;
      }
      answer = rest || String(result.final_answer);
    } else {
      html += `<div class="message-content worker-error os-callout" data-status="offline">
        <span>Worker could not complete the task:
        <strong>${escapeHtml(result.termination)}</strong>${result.error ? ': ' + escapeHtml(result.error) : ''}</span>
      </div>`;
    }
    // The partial output (already-escaped text of the injected render model)
    // follows the answer.
    const partial = completion.partialOutput ? `
        <details class="think-block os-disclosure" data-status="degraded" open>
          <summary>${completion.partialOutput.marker} \u{00B7} ${completion.partialOutput.kindLabel}</summary>
          <div class="think-content os-disclosure-body">${completion.partialOutput.escapedText}</div>
        </details>
      ` : '';
    if (answer === null) {
      div.innerHTML = html + partial;
    } else {
      // The answer is Markdown built as DOM, so what follows it is a node too.
      div.innerHTML = html;
      div.appendChild(_proseBody(answer));
      if (partial) {
        const tail = _el('div', { className: 'message-partial' });
        tail.innerHTML = partial;
        div.appendChild(tail);
      }
    }

    const telemetry = _el('div', { className: 'telemetry os-message-foot' });
    telemetry.innerHTML = `
        <span class="os-meta"><span class="os-meta-label">Time</span> ${escapeHtml(tel.time)}</span>
        <span class="os-meta"><span class="os-meta-label">Tools</span> ${tel.tool_calls} calls \u{00B7} ${tel.turns} turns</span>
        <span class="os-meta"><span class="os-meta-label">Context</span> ${escapeHtml(tel.tokens)}</span>
        <span class="os-meta"><span class="os-meta-label">Model</span> ${escapeHtml(tel.model)}</span>
      `;
    telemetry.appendChild(_copyButton(String(result.final_answer || result.error || '')));
    div.appendChild(telemetry);
    div.appendChild(_avatar('assistant'));
    el.messages.appendChild(div);
    _scrollToBottom();
    return div;
  }

  // --- thread ----------------------------------------------------------------

  function _clearThread() {
    while (el.messages.firstChild) el.messages.removeChild(el.messages.firstChild);
    el.empty = null;
  }

  function _renderMessage(msg, arrivalsByCid) {
    // Live/recovered arrival: the full result ((retired AP-9a) panels/chat-view.js:594-600, :320-326);
    // else the stored text as a plain bubble ((retired AP-9a) chat-view-renderer.js:202-205).
    const arrival = msg.role === 'assistant' && msg.correlation_id
      ? arrivalsByCid.get(msg.correlation_id) : null;
    const entry = arrival ? arrival.entries.find((e) => e.type === 'message') : null;
    if (entry && entry.render === 'worker') return _appendWorkerBubble(entry.result || arrival.result || {});
    if (entry) {
      return _appendBubble('assistant', msg.content,
        { telemetry: formatTelemetry(entry.result || arrival.result || {}) });
    }
    return _appendBubble(msg.role, msg.content, { kind: msg.kind });
  }

  function _renderThread(snap) {
    const keys = snap.messages.map(_messageKey);
    if (!_startsWith(keys, rendered)) {
      // New Chat or the 200-cap shifted the history: repaint from scratch.
      _clearThread();
      rendered = [];
      if (keys.length === 0) {
        el.empty = _emptyState();
        el.messages.appendChild(el.empty);
      }
    }
    const arrivalsByCid = new Map((snap.arrivals || []).map((a) => [a.correlationId, a]));
    for (let i = rendered.length; i < snap.messages.length; i += 1) {
      _renderMessage(snap.messages[i], arrivalsByCid);
    }
    rendered = keys;
    // Every arrival in this snapshot is now on screen (or has no message to
    // show: an error result's line arrives as a notice), so release it.
    (snap.arrivals || []).forEach((a) => chatSession.acknowledgeArrival(a.correlationId));
  }

  // --- loading indicator ((retired AP-9a) chat-view-renderer.js:226-233, chat-view-worker.js:170-198)

  function _stopElapsed() {
    if (loading && loading.timer) {
      p.clearInterval(loading.timer);
      loading.timer = null;
    }
  }

  function _removeLoading() {
    if (!loading) return;
    _stopElapsed();
    if (loading.node.parentNode) loading.node.parentNode.removeChild(loading.node);
    loading = null;
  }

  function _buildLoading(kind, cid, startMs) {
    // The wait stands inside the reply surface, as the reply will (Delta §5).
    const node = _el('div', { id: 'chat-loading-message', className: 'message assistant os-message os-message-panel' });
    node.setAttribute('data-role', 'assistant');
    node.appendChild(_avatar('assistant'));
    let elapsedNode = null;
    if (kind === 'worker') {
      // F185-65: one notice row: a pending badge with the words, the elapsed time.
      const row = _el('div', { className: 'worker-loading os-notice' });
      row.setAttribute('role', 'status');
      row.setAttribute('data-status', 'pending');
      const badge = _el('span', { className: 'os-badge', text: 'Worker executing task…' });
      badge.setAttribute('data-status', 'pending');
      elapsedNode = _el('span', { id: 'worker-elapsed', className: 'os-meta', text: '[0s]' });
      row.appendChild(badge);
      row.appendChild(elapsedNode);
      node.appendChild(row);
    } else {
      const box = _el('div', { className: 'os-pending' });
      box.setAttribute('role', 'status');
      box.appendChild(_el('span', { className: 'os-spinner' }));
      box.appendChild(_el('span', { text: 'Thinking...' }));
      node.appendChild(box);
    }
    return { node, cid, kind, startMs, elapsedNode, timer: null };
  }

  function _syncLoading(snap) {
    const pending = snap.pending;
    let kind = null;
    if (pending) {
      const same = loading && loading.cid === pending.correlation_id;
      if (snap.status === 'sending') kind = same ? loading.kind : (_workerReady() ? 'worker' : 'thinking');
      else if (snap.status === 'retry_recoverable') kind = null;   // (retired AP-9a) panels/chat-view.js:604-607
      else if (same) kind = loading.kind;
      else if (snap.status === 'awaiting') kind = 'worker';        // (retired AP-9a) panels/chat-view.js:283-289
    }
    if (!kind) {
      _removeLoading();
      return;
    }
    if (!loading || loading.cid !== pending.correlation_id || loading.kind !== kind) {
      _removeLoading();
      loading = _buildLoading(kind, pending.correlation_id, pending.ts || p.now());
    }
    _removeEmptyState();
    if (el.messages.lastChild !== loading.node) {
      el.messages.appendChild(loading.node);
      _scrollToBottom();
    }
    if (loading.kind === 'worker' && !loading.timer) {
      const current = loading;
      current.timer = p.setInterval(() => {
        current.elapsedNode.textContent = `[${Math.floor((p.now() - current.startMs) / 1000)}s]`;
      }, ELAPSED_TICK_MS);
    }
  }

  // --- resume driver ((retired AP-9a) panels/chat-view.js:131, :214-298) ------------------------------

  function _stopDriver() {
    if (resumeTimer) {
      p.clearInterval(resumeTimer);
      resumeTimer = null;
    }
  }

  function _syncDriver(snap) {
    const wanted = Boolean(snap.pending) && snap.status !== 'sending';
    if (wanted && !resumeTimer) {
      resumeTimer = p.setInterval(() => {
        if (_active()) chatSession.resumePending();
      }, CHAT_RESUME_POLL_MS);
    } else if (!wanted) {
      _stopDriver();
    }
  }

  // --- session projection ----------------------------------------------------

  function _onSession(snap) {
    if (!_active()) return;
    _renderNotices(snap.notices || []);
    _renderThread(snap);
    _syncLoading(snap);
    _syncDriver(snap);
    // (retired AP-9a) panels/chat-view.js:614-618: focus the composer once a live send settles.
    if (lastSessionStatus === 'sending' && snap.status !== 'sending') el.input.focus();
    lastSessionStatus = snap.status;
    renderStatus();
  }

  // --- handlers ((retired AP-9a) panels/chat-view.js:441-619) ----------------------------------------

  function handleStatusClick() {
    if (el.statusText.classList.contains('clickable') && typeof navigate === 'function') {
      Promise.resolve(navigate('runtime-launch')).catch(() => {});
    }
  }

  function handleKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  }

  function _selectedMaxTokens() {
    // (retired AP-9a) panels/chat-view.js:649-654.
    const node = el.maxTokens;
    if (node.style.display === 'none' || !node.value) return null;
    const value = parseInt(node.value, 10);
    return Number.isFinite(value) && value > 0 ? value : null;
  }

  async function handleSend() {
    if (!_active()) return;
    const draft = el.input.value;
    if (!draft.trim()) return;
    const before = chatSession.getSnapshot();
    if (before.status === 'sending' || before.pending) return;

    if (lastStatus?.state !== 'READY') {
      showSystemMessage('⚠️ No runtime ready. Start one in RuntimeLaunch.');
      return;
    }
    const extended = (lastStatus.trial || (!_workerReady() && lastStatus.active_runtime === 'vllm'))
      && (draft.length > 32768 || before.messages.some(m => m.content.length > 32768)
        || before.messages.reduce((n, m) => n + m.content.length, draft.length) > 100000);
    const message = extended ? draft : draft.trim();
    if (extended) {
      if (before.messages.length >= 50 || new TextEncoder().encode(JSON.stringify(message)).length > 4194304) {
        showSystemMessage('Long chat exceeds 50 turns or 4 MiB. Start a new chat or reduce the input.');
        return;
      }
      showSystemMessage('Long chat stays in this page only. Reloading loses the conversation.');
    }
    if (multipleProfilesActive) {
      const ids = activeProfiles.filter((pr) => pr.runtime_status === 'RUNNING').map((pr) => pr.profile_id).join(', ');
      showSystemMessage(
        `⚠️ Multiple runtimes active (${ids}) — using ${lastStatus.active_profile_id || ids.split(',')[0]}.`,
      );
    }

    const intent = lastStatus;
    let modelId;
    if (intent.trial) {
      modelId = intent.trial.model;
    } else if (intent.active_runtime === 'ollama') {
      const models = (_storeSnapshot().ollama || {}).models || [];
      const first = models[0] ? (models[0].id || models[0].display) : null;
      modelId = _selectedOllamaModel() || first || 'Ollama';
    } else {
      let dto = _activeProfileDto();
      if (!dto && lastStatus?.active_profile_id && typeof runtimeStore.ensureProfiles === 'function') {
        await runtimeStore.ensureProfiles();
        // Navigated away or disposed meanwhile: send nothing, keep the draft.
        if (!_active() || lastStatus.trial || lastStatus.state !== 'READY'
            || lastStatus.active_runtime !== intent.active_runtime
            || lastStatus.active_profile_id !== intent.active_profile_id) return;
        dto = _activeProfileDto();
      }
      modelId = dto?.model_id;
    }
    if (!modelId) {
      showSystemMessage('⚠️ Could not resolve active model. Check RuntimeLaunch.');
      return;
    }

    const settled = chatSession.beginSend({
      message, modelId, runtime: intent.active_runtime, maxTokens: _selectedMaxTokens(),
      trial: intent.trial, extended: Boolean(extended),
    });
    // The draft is consumed only by a send the session accepted.
    if (chatSession.getSnapshot().status === 'sending') el.input.value = '';
    return settled;
  }

  // --- D2 port -----------------------------------------------------------------

  function activate(ctx = {}) {
    const current = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !current()) return;     // late activation paints nothing
    if (isCurrent) return;                               // idempotent: one subscription pair
    isCurrent = current;
    unsubscribeSession = chatSession.subscribe(_onSession);
    unsubscribeStore = runtimeStore.subscribe(() => { if (_active()) _onStoreStatus(); });
    if (savedScroll !== null) el.messages.scrollTop = savedScroll;
    // The store does not emit on subscribe (D6): paint both owners once now.
    _onStoreStatus();
    _onSession(chatSession.getSnapshot());
    // (retired AP-9a) panels/chat-view.js:148 poke and :131 immediate recovery read, as today.
    if (typeof runtimeStore.pokePoll === 'function') runtimeStore.pokePoll();
    const snap = chatSession.getSnapshot();
    if (snap.pending && snap.status !== 'sending') chatSession.resumePending();
  }

  function deactivate() {
    // Safe whether or not activate() ran or finished.
    if (unsubscribeSession) unsubscribeSession();
    if (unsubscribeStore) unsubscribeStore();
    unsubscribeSession = null;
    unsubscribeStore = null;
    if (isCurrent && el.messages) savedScroll = el.messages.scrollTop;
    isCurrent = null;
    _stopDriver();
    _stopElapsed();
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    _removeLoading();
    copyTimers.forEach((id) => p.clearInterval(id));
    copyTimers.clear();
    domListeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    domListeners.length = 0;
    if (el.panel && el.panel.parentNode) el.panel.parentNode.removeChild(el.panel);
  }

  return { mount, activate, deactivate, dispose };
}
