// No DOM, no fetch, no framework, no storage. Pure data-in -> data-out.
//
// The single home of the result -> chat-entry rule: how an /execute response or
// a rehydrated captured result becomes the persisted assistant message and the
// ephemeral system lines. The classic inline copies ((retired AP-9a)
// panels/chat-view.js handleSend / handleChatResponse / _renderRehydratedResult
// and chat-view-worker.js handleWorkerResult) are gone; behaviour here mirrors
// what they did, exactly. The worker bubble's budget notice and partial-output
// block are NOT built here: they stay CompletionContractView's render model,
// which the view applies to the entry's `result`.

function _message(content, correlationId, kind) {
  // Persisted shape, identical to the retired ChatPanel.addMessage: role +
  // content, plus the optional rehydrate dedupe key and reload-stable render
  // class.
  const msg = { role: 'assistant', content: String(content) };
  if (correlationId) msg.correlation_id = String(correlationId);
  if (kind) msg.kind = String(kind);
  return msg;
}

/**
 * Entries for one settled execute result, in display order.
 *
 * @param {object|null} result  /execute response, or a rehydrated captured result
 * @param {object} [options]
 * @param {string} [options.correlationId] dedupe key stored on the message
 * @param {string} [options.kind]          explicit render class (rehydrate passes
 *                                         the captured `result.kind`; live passes none)
 * Both paths use the captured code alone. Upstream text may contain prompt data.
 * @returns {Array<{type: 'message', render: 'worker'|'chat', message: object, result: object}
 *                 |{type: 'system', text: string}>}
 *   Only `message` entries are persisted; `system` entries are ephemeral.
 */
export function toChatEntries(result, { correlationId = null, kind = null } = {}) {
  const r = result && typeof result === 'object' ? result : {};

  if (r.termination) {
    return [{
      type: 'message', render: 'worker', result: r,
      message: _message(r.final_answer || '(no answer)', correlationId, kind || 'worker'),
    }];
  }

  if (r.error) {
    return [{ type: 'system', text: chatFailure(r.error) }];
  }

  const entries = [];
  if (r.context_trimmed) {
    const dropped = r.messages_dropped || '?';
    entries.push({
      type: 'system',
      text: `⚠️ Context trimmed — ${dropped} message${dropped !== 1 ? 's' : ''} dropped`,
    });
  }
  entries.push({
    type: 'message', render: 'chat', result: r,
    message: _message(r.content || r.final_answer || '(empty response)', correlationId, kind || 'chat'),
  });
  return entries;
}

// Only local labels reach Chat. Recovery stores the error code but no reason.
export function chatFailure(code, status) {
  switch (code) {
    case 's2_ollama_timeout': return '❌ Ollama chat timed out (HTTP 504).';
    case 's2_timeout': return '❌ Heavy chat timed out (HTTP 504).';
    case 's2_ollama_error': return '❌ Ollama rejected the chat request.';
    case 's2_error': return '❌ Heavy chat request failed.';
    case 's2_ollama_unreachable': return '❌ Ollama chat is unreachable.';
    case 's2_unreachable': return '❌ Heavy chat is unreachable.';
    case 'trial_unverified': return '❌ Trial reply unverified. Refresh in Runtime Launcher.';
    default:
      if (status === 503) return '⚠️ M2 service unavailable. Check that services are running.';
      if (status === 504) return '❌ Chat timed out (HTTP 504).';
      return '❌ Chat request failed.';
  }
}
