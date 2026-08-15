/*
---
Header_Standard: "V1.4"
Title: "Chat View Worker Mixin"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatViewWorker"
FilePath: "Gepetto/EC/ui/js/panels/chat-view-worker.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Worker-specific rendering for ChatView. Handles WorkerResult bubbles, tool call logs, termination badges, worker loading indicator."
DocID: "d4e5f6a7b8c9012304050607080910w1"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// ARCHITECTURE:
// - Mixin for ChatView (Object.assign pattern)
// - Worker-specific display logic only
// - All methods have access to ChatView instance via `this`
// - Content-type: WorkerResult final_answer always String() (Gemini guardrail)
// - History-Sanitization: only {role, content} stored — telemetry is ephemeral

const ChatViewWorker = {

  /**
   * Handle WorkerResult from S5 via M2.
   * Rich rendering with tool call log, termination badge, worker telemetry.
   * @param {object} result - WorkerResult object
   */
  handleWorkerResult(result, correlationId, kind) {
    // Content-type guardrail: always String (Gemini review)
    const content = String(result.final_answer || '(no answer)');

    // Store {role, content} + correlation_id (dedupe) + kind
    // (reload-stable worker color; defaults 'worker'). Telemetry stays
    // display-only (History-Sanitization).
    this.panel.addMessage('assistant', content, correlationId, kind || 'worker');

    // Render worker-specific bubble (telemetry is display-only)
    this.appendWorkerResultBubble(result);
  },

  /**
   * Render a WorkerResult as a rich message bubble.
   * @param {object} result - WorkerResult
   */
  appendWorkerResultBubble(result) {
    const container = document.getElementById('chat-messages');
    if (!container) return;

    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();

    const div = document.createElement('div');
    div.className = 'message assistant worker-result';

    const timestamp = new Date().toLocaleTimeString();
    const tel = this.formatWorkerTelemetry(result);

    let html = `
      <div class="message-header">
        <span>\u{1F41D} Gepetto Worker</span>
        <span>${timestamp}</span>
      </div>
    `;

    if (result.diagnostics?.think_block_count > 0) {
      const thinkContent = result.diagnostics.think_blocks?.length
        ? result.diagnostics.think_blocks.map(b => this.escapeHtml(b)).join('\n---\n')
        : `${result.diagnostics.think_block_count} blocks (${result.diagnostics.think_block_chars_total || 0} chars)`;
      html += `
        <details class="think-block">
          <summary>\u{1F4AD} Thinking (${result.diagnostics.think_block_count} blocks)</summary>
          <div class="think-content">${thinkContent}</div>
        </details>
      `;
    }

    // Tool call log (collapsible, aggressively truncated)
    if (result.diagnostics?.tool_call_log?.length > 0) {
      const toolLines = result.diagnostics.tool_call_log.map(tc => {
        const name = tc.tool_name || tc.name || 'unknown';
        const args = this.truncateToolArgs(tc.arguments || tc.args || {});
        const status = tc.status || tc.result?.status || '—';
        // Surface the real reason on error (remediation preferred); else bare status.
        const reason = tc.was_error ? (tc.remediation || tc.message || '') : '';
        const reasonHtml = reason
          ? `<span class="tool-reason">${this.escapeHtml(reason)}</span>`
          : '';
        return `<div class="tool-call-entry">
          <span class="tool-name">${this.escapeHtml(name)}</span>
          <span class="tool-args">${this.escapeHtml(args)}</span>
          <span class="tool-status">${this.escapeHtml(status)}</span>
          ${reasonHtml}
        </div>`;
      }).join('');

      html += `
        <details class="tool-call-log">
          <summary>\u{1F527} Tool Calls (${result.diagnostics.tool_call_log.length})</summary>
          <div class="tool-call-list">${toolLines}</div>
        </details>
      `;
    }

    // BL-130 completion contract. One render model for both arrival paths --
    // live and mid-flight rehydrate converge on this method, so building it
    // here (not at either call site) keeps that convergence intact. The model
    // carries ALREADY-ESCAPED text; do not re-escape it below.
    const completion = window.CompletionContractView
      .buildCompletionContractView(result);

    // Above the body: a cut budget qualifies whatever answer or fragment
    // follows, so the operator should read it first.
    if (completion.budgetNotice) {
      html += `<div class="worker-error">\u{26A0}\u{FE0F} ${completion.budgetNotice.text}</div>`;
    }

    if (result.final_answer) {
      const { think, rest } = this.extractThinkBlock(result.final_answer);
      if (think && result.diagnostics?.think_block_count === 0) {
        html += `
          <details class="think-block">
            <summary>\u{1F4AD} Thinking</summary>
            <div class="think-content">${this.escapeHtml(think)}</div>
          </details>
        `;
      }
      html += `<div class="message-content">${this.escapeHtml(rest || result.final_answer)}</div>`;
    } else {
      html += `<div class="message-content worker-error">
        \u{26A0}\u{FE0F} Worker could not complete the task<br>
        <strong>${this.escapeHtml(result.termination)}</strong>
        ${result.error ? ': ' + this.escapeHtml(result.error) : ''}
      </div>`;
    }

    // Below the body: what the run DID produce before it was cut. Open by
    // default -- it is the only content a finish_length run has, and a
    // collapsed block would read as "nothing was produced". The marker and the
    // kind label sit in the summary so the fragment can never be mistaken for
    // a finished answer (F6: final_answer is null and the run carries an error).
    if (completion.partialOutput) {
      html += `
        <details class="think-block" open>
          <summary>\u{1F4C4} ${completion.partialOutput.marker} \u{00B7} ${completion.partialOutput.kindLabel}</summary>
          <div class="think-content">${completion.partialOutput.escapedText}</div>
        </details>
      `;
    }

    // Telemetry (display-only, not persisted)
    html += `
      <div class="telemetry">
        <span>\u{23F1} ${tel.time}</span>
        <span>\u{1F527} ${tel.tool_calls} calls \u{00B7} ${tel.turns} turns</span>
        <span>\u{1F3AB} ${this.escapeHtml(tel.tokens)}</span>
        <span>\u{1F9E0} ${this.escapeHtml(tel.model)}</span>
        <button class="copy-btn" data-copy-target="true">Copy</button>
      </div>
    `;

    div.innerHTML = html;

    const copyBtn = div.querySelector('.copy-btn');
    if (copyBtn) {
      const copyContent = result.final_answer || result.error || '';
      copyBtn.addEventListener('click', () => {
        navigator.clipboard.writeText(copyContent).then(() => {
          copyBtn.textContent = 'Copied!';
          setTimeout(() => copyBtn.textContent = 'Copy', 1500);
        });
      });
    }

    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
  },

  /**
   * Show loading indicator with elapsed timer.
   * @param {number} [startedAtMs] - epoch ms the run actually started; the
   *   elapsed counter counts up from it. Omitted (live send) → now.
   */
  showWorkerLoading(startedAtMs) {
    this.removeLoadingMessage();  // idempotent: never two indicator nodes / orphaned timers
    const container = document.getElementById('chat-messages');
    if (!container) return;

    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();

    const div = document.createElement('div');
    div.className = 'message assistant';
    div.id = 'chat-loading-message';

    const startTime = startedAtMs || Date.now();
    div.innerHTML = `
      <div class="loading worker-loading">
        <div class="spinner"></div>
        <span>\u{1F41D} Worker executing task... <span id="worker-elapsed">[0s]</span></span>
      </div>
    `;

    container.appendChild(div);
    container.scrollTop = container.scrollHeight;

    this.loadingTimerInterval = setInterval(() => {
      const elapsed = Math.floor((Date.now() - startTime) / 1000);
      const el = document.getElementById('worker-elapsed');
      if (el) el.textContent = `[${elapsed}s]`;
    }, 1000);
  },

  /**
   * Format worker telemetry for display (ephemeral, not stored).
   * @param {object} result - WorkerResult
   * @returns {object} Telemetry object
   */
  formatWorkerTelemetry(result) {
    const wallTime = result.diagnostics?.total_wall_clock_ms
      ? (result.diagnostics.total_wall_clock_ms / 1000).toFixed(1) + 's'
      : '—';
    return {
      time: wallTime,
      tokens: `${result.diagnostics?.messages_array_tokens_final || '—'} ctx`,
      model: result.model_id || '—',
      turns: result.diagnostics?.total_turns || 0,
      tool_calls: result.diagnostics?.total_tool_calls || 0,
      termination: result.termination || '—',
    };
  },

  /**
   * Truncate tool arguments for display (no JSON blobs).
   * @param {object|string} args - Tool arguments
   * @returns {string} Short summary
   */
  truncateToolArgs(args) {
    if (typeof args === 'string') {
      return args.length > 80 ? args.substring(0, 77) + '…' : args;
    }
    if (typeof args === 'object') {
      const entries = Object.entries(args);
      if (entries.length === 0) return '(no args)';
      return entries.map(([k, v]) => {
        const val = String(v);
        return `${k}: ${val.length > 40 ? val.substring(0, 37) + '…' : val}`;
      }).join(', ');
    }
    return String(args);
  },

};
