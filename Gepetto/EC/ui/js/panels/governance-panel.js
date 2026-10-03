class GovernancePanel {
  constructor() {
    this.id = 'governance';
    this.title = 'Governance';
    this.accessClient = new AccessClient();
    
    // Polling timers (different frequencies)
    this.pendingPollTimer = null;   // 2s for pending requests
    this.sessionsPollTimer = null;  // 30s for sessions
    
    // Cached data (hold-all):
    // pendingCards is the RETAINED card map (key `kind:id` -> normalized item),
    // reconciled each poll by the pure PendingReconcile.reconcile so a still-
    // pending card survives a narrow/out-of-order snapshot. lastPendingKey is
    // now the retained-state signature (not a fetched-array key).
    this.pendingCards = new Map();
    this.lastPendingKey = null;  // Diff-aware rendering (from retained state)

    // Single-flight guard for refreshPending: overlapping triggers (2s
    // interval / post-approve / post-reject / button / init / root-apply) must
    // never commit out of order. _pendingInFlight blocks a parallel fetch;
    // _pendingQueued coalesces the latest request to run once after.
    this._pendingInFlight = false;
    this._pendingQueued = false;
    // Keys answered by THIS UI action since the last reconcile — passed to the
    // reconcile so a lagging fetch cannot resurrect an approved/rejected card.
    this._answeredKeys = new Set();
    
    // Bound handlers (leak prevention)
    this.boundPendingClick = null;
    this.boundSessionsClick = null;
    this.boundGrantChange = null;
    this.boundClientsClick = null;
    this.boundClientsKeydown = null;

    // Approved-session validity from GET /ops/clients (`session_ttl`), for the
    // grant-mode explanation. Never a literal here: the backend owns it.
    this._sessionTtl = null;
  }

  init() {
    console.log('[GovernancePanel] Initialized');
  }

  async activate() {
    console.log('[GovernancePanel] Activated');
    
    // Guard: Access must be online
    if (window.lastAccessStatus === 'offline') {
      console.log('[GovernancePanel] Access offline, panel disabled');
      const container = document.getElementById('governance-panel-container');
      if (container) {
        container.innerHTML = this.renderOffline();
      }
      return;
    }
    
    // Bind handlers
    this.boundPendingClick = this.handlePendingClick.bind(this);
    this.boundSessionsClick = this.handleSessionsClick.bind(this);
    this.boundGrantChange = this.handleGrantChange.bind(this);
    this.boundClientsClick = this.handleClientsClick.bind(this);
    this.boundClientsKeydown = this.handleClientsKeydown.bind(this);
    
    // Render structure
    await this.renderContent();
    
    // Attach listeners (AFTER renderContent)
    const pendingList = document.getElementById('governance-pending-list');
    const sessionsContainer = document.getElementById('governance-sessions-container');
    
    if (pendingList) {
      pendingList.addEventListener('click', this.boundPendingClick);
    }
    if (sessionsContainer) {
      sessionsContainer.addEventListener('click', this.boundSessionsClick);
    }
    const clientsContainer = document.getElementById('governance-clients-container');
    if (clientsContainer) {
      clientsContainer.addEventListener('change', this.boundGrantChange);
      clientsContainer.addEventListener('click', this.boundClientsClick);
      clientsContainer.addEventListener('keydown', this.boundClientsKeydown);
    }
    
    // Start polling (different frequencies)
    // Pending: 2s (fast, for action items)
    this.pendingPollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        this.refreshPending();
      }
    }, 2000);
    
    // Sessions: 30s (slower, status overview)
    this.sessionsPollTimer = setInterval(() => {
      this.refreshSessions();
    }, 30000);
    
    console.log('[GovernancePanel] Polling started: Pending 2s, Sessions 30s');
  }

  deactivate() {
    console.log('[GovernancePanel] Deactivated');
    
    // Remove listeners
    const pendingList = document.getElementById('governance-pending-list');
    const sessionsContainer = document.getElementById('governance-sessions-container');
    
    if (this.boundPendingClick && pendingList) {
      pendingList.removeEventListener('click', this.boundPendingClick);
    }
    if (this.boundSessionsClick && sessionsContainer) {
      sessionsContainer.removeEventListener('click', this.boundSessionsClick);
    }
    const clientsContainer = document.getElementById('governance-clients-container');
    if (clientsContainer) {
      if (this.boundGrantChange) {
        clientsContainer.removeEventListener('change', this.boundGrantChange);
      }
      if (this.boundClientsClick) {
        clientsContainer.removeEventListener('click', this.boundClientsClick);
      }
      if (this.boundClientsKeydown) {
        clientsContainer.removeEventListener('keydown', this.boundClientsKeydown);
      }
    }

    this.boundPendingClick = null;
    this.boundSessionsClick = null;
    this.boundGrantChange = null;
    this.boundClientsClick = null;
    this.boundClientsKeydown = null;
    
    // Stop polling
    if (this.pendingPollTimer) {
      clearInterval(this.pendingPollTimer);
      this.pendingPollTimer = null;
    }
    if (this.sessionsPollTimer) {
      clearInterval(this.sessionsPollTimer);
      this.sessionsPollTimer = null;
    }
    
    console.log('[GovernancePanel] Polling stopped');
  }

  render() {
    return '<div id="governance-panel-container"></div>';
  }

  renderOffline() {
    return `
      <div class="governance-content">
        <p class="governance-error">Access Service is offline. Governance panel unavailable.</p>
      </div>
    `;
  }

  async renderContent() {
    const container = document.getElementById('governance-panel-container');
    if (!container) return;
    
    container.innerHTML = `
      <div class="governance-content">
        <!-- Section 1: Pending Requests (Handlungsdruck, oben) -->
        <div class="governance-section">
          <div class="section-header">
            <h3>Pending Requests</h3>
            <button id="governance-refresh-pending" class="header-btn">Refresh</button>
          </div>
          <div id="governance-pending-list">
            <p class="loading-text">Loading pending requests...</p>
          </div>
        </div>
        
        <!-- Section 2: Active Sessions -->
        <div class="governance-section">
          <h3>Active Sessions</h3>
          <div id="governance-sessions-container">
            <p class="loading-text">Loading sessions...</p>
          </div>
        </div>
        
        <!-- Section 3: Client Approval Settings (per-client workspace root) -->
        <div class="governance-section">
          <h3>Client Approval Settings</h3>
          <div id="governance-clients-container">
            <p class="loading-text">Loading client settings...</p>
          </div>
        </div>
      </div>
    `;
    
    // Attach refresh button listener
    const refreshBtn = document.getElementById('governance-refresh-pending');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => this.refreshPending());
    }
    
    // Initial data load.
    // DOM was just rebuilt to placeholders; clear the retained card map + the
    // diff-key so the first refresh always repaints from a clean slate.
    // Otherwise the "unchanged" guard in refreshPending() skips the re-render
    // and the list stays on the loading placeholder after switching back into
    // the Governance tab.
    this.pendingCards = new Map();
    this._answeredKeys = new Set();
    this.lastPendingKey = null;
    await this.refreshPending();
    await this.refreshSessions();
    await this.refreshClientSettings();
  }

  // ==================== PENDING REQUESTS ====================

  /**
   * Normalize write requests and session requests into unified form
   * Single Source of Truth for pending data
   */
  normalizePendingRequests(writeRequests, sessionRequests) {
    const unified = [];

    // Write Requests. `kind` + `id` form the composite reconcile key
    // (`write:<request_id>`); status + expires_at are LIFTED here —
    // status feeds the terminal-removal trigger, expires_at the stale badge
    // (display only, never a removal trigger).
    (writeRequests || []).forEach(req => {
      unified.push({
        kind: 'write',
        id: req.request_id,
        type: 'write',            // retained for the click-handler data-type
        client_id: req.client_id,
        created_at: req.created_at || req.timestamp,
        expires_at: req.expires_at,
        status: req.status,
        summary: req.path || 'N/A',
        action: req.action,
        preview: req.preview,
        preview_truncated: req.preview_truncated,
        // Move is one request over two endpoints: `path`/`summary` is the
        // SOURCE, and the destination is only meaningful together with
        // whether it is already occupied. A row is a Move iff this is set.
        destination_path: req.destination_path,
        destination_was_present: req.destination_was_present,
        raw: req
      });
    });

    // Session Requests live in a SEPARATE keyspace (`session:<client_id>`) — a
    // distinct id-space (client_id PK) and lifecycle; never conflated with
    // write request_ids. id is the bare client_id (kind supplies the prefix).
    (sessionRequests || []).forEach(req => {
      unified.push({
        kind: 'session',
        id: req.client_id,
        type: 'session',
        client_id: req.client_id,
        created_at: req.requested_at,
        status: req.status,
        summary: req.scopes?.join(', ') || 'session access',
        raw: req
      });
    });

    // Sort by created_at (newest first)
    unified.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));

    return unified;
  }

  async refreshPending() {
    if (window.lastAccessStatus !== 'online') {
      return;
    }

    // Single-flight: never run two refreshes in parallel. A trigger that fires
    // while a refresh is in flight sets _pendingQueued; the in-flight refresh
    // runs one more round afterwards so the LATEST state always wins last (no
    // out-of-order commit). Only the committed round, which
    // is a fully-completed fetch, drives reconciliation.
    if (this._pendingInFlight) {
      this._pendingQueued = true;
      return;
    }
    this._pendingInFlight = true;
    try {
      do {
        this._pendingQueued = false;
        await this._refreshPendingOnce();
      } while (this._pendingQueued);
    } finally {
      this._pendingInFlight = false;
    }
  }

  async _refreshPendingOnce() {
    // Per-source authority: reconcile a kind against absence ONLY when
    // that kind's full fetch succeeded this round. allSettled so a failure in
    // one source holds its cards instead of dropping the whole list.
    const [writeRes, sessionRes] = await Promise.allSettled([
      this.accessClient.listPending(200),
      this.accessClient.getSessionRequests()
    ]);

    const authoritativeKinds = new Set();
    let writeRequests = [];
    let sessionRequests = [];

    if (writeRes.status === 'fulfilled') {
      writeRequests = writeRes.value.pending_requests || [];
      authoritativeKinds.add('write');
    } else {
      console.error('[GovernancePanel] Pending write fetch failed:', writeRes.reason);
    }
    if (sessionRes.status === 'fulfilled') {
      sessionRequests = sessionRes.value.requests || [];
      authoritativeKinds.add('session');
    } else {
      console.error('[GovernancePanel] Session request fetch failed:', sessionRes.reason);
    }

    // Both sources down: hold all cards, no reconcile/render (nothing trusted).
    if (authoritativeKinds.size === 0) {
      return;
    }

    const fetched = this.normalizePendingRequests(writeRequests, sessionRequests);

    // Pure reconcile: retained cards survive a narrow snapshot; removal only on
    // answered-here / authoritative-absence / server-terminal (never expires_at).
    this.pendingCards = window.PendingReconcile.reconcile(
      this.pendingCards,
      fetched,
      { answered: this._answeredKeys, authoritativeKinds }
    );
    // Answered keys are consumed by this reconcile; the rows are now excluded
    // and (server-side) terminal, so a later authoritative fetch won't relist
    // them. Clear to avoid an unbounded set.
    this._answeredKeys.clear();

    // Diff-key is the RETAINED-state signature (not the fetched array) so a
    // narrow snapshot can never suppress the next legitimate repaint.
    const newKey = window.PendingReconcile.signature(this.pendingCards);
    if (newKey === this.lastPendingKey) {
      return;  // No change, skip render
    }
    this.lastPendingKey = newKey;

    this.renderPendingList();

    if (window.updatePendingBadge) {
      await window.updatePendingBadge();
    }
  }

  renderPendingList() {
    const container = document.getElementById('governance-pending-list');
    if (!container) return;

    const cards = Array.from(this.pendingCards.values())
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at));

    if (cards.length === 0) {
      container.innerHTML = '<p class="empty-text">No pending requests</p>';
      return;
    }

    // Keyed survive-in-place update: a still-pending card's DOM node is
    // reused, not destroyed — no wholesale innerHTML rebuild, so the operator
    // never sees a card flicker/vanish between polls. Nodes are indexed by
    // data-key (`kind:id`); appendChild in sorted order re-orders in place.
    const existing = new Map();
    container.querySelectorAll('.request-card').forEach(node => {
      if (node.dataset.key) existing.set(node.dataset.key, node);
    });
    // Drop the empty-state placeholder if we're transitioning from 0 -> N.
    const placeholder = container.querySelector('.empty-text');
    if (placeholder) placeholder.remove();

    const seen = new Set();
    cards.forEach(item => {
      const key = window.PendingReconcile.cardKey(item.kind, item.id);
      seen.add(key);
      const freshHtml = this.renderRequestCard(item);
      let node = existing.get(key);
      if (!node) {
        const tmp = document.createElement('div');
        tmp.innerHTML = freshHtml;
        node = tmp.firstElementChild;
      } else {
        // Update only when the rendered content actually changed (preserves
        // focus/hover on untouched cards).
        const tmp = document.createElement('div');
        tmp.innerHTML = freshHtml;
        const fresh = tmp.firstElementChild;
        if (fresh && node.innerHTML !== fresh.innerHTML) {
          node.innerHTML = fresh.innerHTML;
        }
      }
      container.appendChild(node); // moves existing nodes into sorted order
    });

    // Remove nodes whose card is gone (reconcile already applied the rules).
    container.querySelectorAll('.request-card').forEach(node => {
      if (!seen.has(node.dataset.key)) node.remove();
    });
  }

  renderRequestCard(item) {
    const writeLabel = (item.action || 'write').toUpperCase();
    const typeLabels = {
      write: `<span class="request-type write">${writeLabel}</span>`,
      session: '<span class="request-type session">SESSION</span>',
      unknown: '<span class="request-type unknown">UNKNOWN</span>'
    };

    const type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
    // Hoisted above the Preview button, which now carries the card key: the
    // button hands back the retained card rather than a path to re-read.
    const key = window.PendingReconcile.cardKey(item.kind || type, item.id);
    
    // Preview shows the STAGED CHANGE (BL-084 AP-3, PL R8). It used to call
    // readPreview and show the target file's CURRENT contents, which answers
    // "what is there now" -- a different question from "what am I approving",
    // and for an edit near the end of a file it showed text the edit does not
    // touch. The bounded diff AP-2 built for exactly this reached the DTO and
    // the endpoint and then stopped one layer short of the screen; the card
    // now renders it.
    //
    // Offered only where there IS a staged projection: a Move's preview is the
    // endpoint pair below, and a delete stages no payload at all.
    const previewBtn = type === 'write' && item.preview && !item.destination_path
      ? `<button class="preview-btn" data-id="${item.id}" data-key="${this.escapeHtml(key)}">Preview</button>`
      : '';
    
    // A Move must show BOTH endpoints and whether it replaces something,
    // before the operator can approve it: approving "move a.txt" without
    // seeing where it lands, or that a file is about to be overwritten, is
    // approving a different operation from the one that will run.
    // Single-path rows produce '' here and render exactly as before.
    const moveBlock = item.destination_path
      ? `<div class="request-move">
          <span class="move-endpoint move-source">${this.escapeHtml(item.summary)}</span>
          <span class="move-arrow" aria-hidden="true">&rarr;</span>
          <span class="move-endpoint move-destination">${this.escapeHtml(item.destination_path)}</span>
          ${item.destination_was_present
            ? '<span class="move-replaces">replaces existing file</span>'
            : '<span class="move-new">new path</span>'}
        </div>`
      : '';

    return `
      <div class="request-card" data-key="${this.escapeHtml(key)}" data-id="${this.escapeHtml(item.id)}" data-type="${type}">
        <div class="request-header">
          ${typeLabels[type]}
          <span class="request-client">${this.escapeHtml(this._clientNames?.get(item.client_id) || item.client_id)}</span>
          <span class="request-time">${this.formatTime(item.created_at)}</span>
        </div>
        <div class="request-summary">${this.escapeHtml(item.summary)}</div>
        ${moveBlock}
        <div class="request-actions">
          ${previewBtn}
          <button class="approve-btn action-approve" data-id="${item.id}" data-type="${type}">Approve</button>
          <button class="reject-btn action-deny" data-id="${item.id}" data-type="${type}">Reject</button>
        </div>
      </div>
    `;
  }

  handlePendingClick(e) {
    const btn = e.target;
    const card = btn.closest('.request-card');
    if (!card) return;
    
    const id = card.dataset.id;
    const type = card.dataset.type;
    
    if (btn.classList.contains('approve-btn')) {
      this.handleApprove(id, type);
    } else if (btn.classList.contains('reject-btn')) {
      this.handleReject(id, type);
    } else if (btn.classList.contains('preview-btn')) {
      this.handlePreview(btn.dataset.key);
    }
  }

  async handleApprove(id, type) {
    try {
      if (type === 'write') {
        await this.accessClient.approvePending(id);
      } else if (type === 'session') {
        // id is the bare client_id (kind supplies the keyspace prefix now).
        await this.accessClient.approveSessionRequest({ target_client_id: id });
      }

      this._markAnswered(type, id);  // (a) removal trigger: answered-here
      this.showToast('Request approved ✓', 'success');
      await this.refreshPending();
      await this.refreshSessions();  // Session might be active now

    } catch (e) {
      console.error('[GovernancePanel] Approve failed:', e);
      this.showToast('Approval failed: ' + e.message, 'error');
    }
  }

  async handleReject(id, type) {
    try {
      if (type === 'write') {
        await this.accessClient.rejectPending(id);
      } else if (type === 'session') {
        await this.accessClient.denySessionRequest({ target_client_id: id });
      }

      this._markAnswered(type, id);  // (a) removal trigger: answered-here
      this.showToast('Request rejected', 'success');
      await this.refreshPending();

    } catch (e) {
      console.error('[GovernancePanel] Reject failed:', e);
      this.showToast('Rejection failed: ' + e.message, 'error');
    }
  }

  /**
   * Mark a card answered by THIS UI action: remember its key so a lagging
   * fetch cannot resurrect it, optimistically drop it from the retained map,
   * and repaint immediately so the operator sees it go. The other cards stay
   * put (keyed survive-in-place render).
   */
  _markAnswered(type, id) {
    const key = window.PendingReconcile.cardKey(type, id);
    this._answeredKeys.add(key);
    if (this.pendingCards.delete(key)) {
      this.lastPendingKey = window.PendingReconcile.signature(this.pendingCards);
      this.renderPendingList();
    }
  }

  handlePreview(cardKey) {
    // No fetch, and that is the point (PL R8). The projection an operator is
    // deciding on was computed once, by the Router, from the bytes the change
    // was actually built against -- re-reading the file here would show a
    // different thing that happens to live at the same path, and would do it
    // AFTER the change was staged.
    const item = this.pendingCards.get(cardKey);
    if (!item) return;
    this.showPreviewModal(item.preview, item.id, item.summary, item.preview_truncated);
  }

  showPreviewModal(content, requestId, targetPath, truncated) {
    // Remove existing modal
    const existing = document.getElementById('preview-modal');
    if (existing) existing.remove();
    
    const modal = document.createElement('div');
    modal.className = 'preview-modal';
    modal.id = 'preview-modal';
    
    modal.innerHTML = `
      <div class="preview-modal-content">
        <div class="preview-modal-header">
          <h3>Preview: ${this.escapeHtml(targetPath)}</h3>
          <button class="preview-close">✕</button>
        </div>
        <pre class="preview-content">${this.escapeHtml(content)}</pre>
        ${truncated
          ? '<div class="preview-truncated">Preview truncated — this is not the whole change.</div>'
          : ''}
        <div class="preview-modal-actions">
          <button class="preview-approve-btn action-approve" data-id="${requestId}">Approve</button>
          <button class="preview-reject-btn action-deny" data-id="${requestId}">Reject</button>
        </div>
      </div>
    `;
    
    const closeBtn = modal.querySelector('.preview-close');
    const approveBtn = modal.querySelector('.preview-approve-btn');
    const rejectBtn = modal.querySelector('.preview-reject-btn');
    
    closeBtn.addEventListener('click', () => modal.remove());
    approveBtn.addEventListener('click', () => {
      this.handleApprove(requestId, 'write');
      modal.remove();
    });
    rejectBtn.addEventListener('click', () => {
      this.handleReject(requestId, 'write');
      modal.remove();
    });
    
    modal.addEventListener('click', (e) => {
      if (e.target === modal) modal.remove();
    });
    
    document.body.appendChild(modal);
  }

  // ==================== ACTIVE SESSIONS ====================

  async refreshSessions() {
    const container = document.getElementById('governance-sessions-container');
    if (!container) return;
    
    try {
      const data = await this.accessClient.getSessionsList();
      const sessions = data.sessions || [];
      
      if (sessions.length === 0) {
        container.innerHTML = '<p class="empty-text">No active sessions</p>';
        return;
      }
      
      let html = `
        <table class="governance-table">
          <thead>
            <tr>
              <th>Client ID</th>
              <th>Session ID</th>
              <th>Started</th>
              <th>Expires</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
      `;
      
      sessions.forEach(session => {
        html += `
          <tr>
            <td>${this.escapeHtml(session.client_id)}</td>
            <td><code>${this.escapeHtml(session.session_id)}</code></td>
            <td>${this.formatDate(session.started_at)}</td>
            <td>${this.formatDate(session.expires_at)}</td>
            <td>
              <button class="btn-revoke action-deny" data-client-id="${this.escapeHtml(session.client_id)}">Revoke</button>
            </td>
          </tr>
        `;
      });
      
      html += '</tbody></table>';
      container.innerHTML = html;
      
    } catch (e) {
      console.error('[GovernancePanel] Failed to load sessions:', e);
      container.innerHTML = '<p class="error-text">Error loading sessions</p>';
    }
  }

  handleSessionsClick(e) {
    if (!e.target.classList.contains('btn-revoke')) return;
    
    const clientId = e.target.dataset.clientId;
    this.handleRevokeSession(clientId);
  }

  async handleRevokeSession(clientId) {
    if (!confirm(`Revoke session for ${clientId}?`)) return;
    
    try {
      await this.accessClient.revokeSession({ client_id: clientId });
      this.showToast('Session revoked', 'success');
      await this.refreshSessions();
    } catch (e) {
      console.error('[GovernancePanel] Revoke failed:', e);
      this.showToast('Revoke failed: ' + e.message, 'error');
    }
  }

  // ==================== CLIENT CAPABILITY GRANTS ====================
  // Rendered in the Runtime tab's visual language (css/runtime-launch.css),
  // with no styling of its own: one .runtime-card per client, one .param-group
  // per declared cluster, one .param-row selector per kind, .param-info for
  // the explanation, .resolving while a change is saving and .runtime-feedback
  // for its outcome.

  // Display text per grant mode; '' is "not granted" (no grant row).
  static GRANT_MODE_LABELS = {
    '': 'Not granted',
    auto: 'Auto',
    session: 'Session',
    confirmation: 'Confirmation',
  };

  /**
   * The grant-mode explanation behind each cluster's ⓘ. `ttl` is the
   * backend's `session_ttl` (the issuing SessionManager's validity); without
   * one (an older backend) the Session clause states no validity rather than
   * a guessed one.
   */
  static grantModeHelp(ttl) {
    const session = ttl
      ? `Session = an operator-approved session (valid ${ttl})`
      : 'Session = an operator-approved session';
    return `Auto = direct execution | ${session} | Confirmation = each request is approved. Changes apply to new operations only.`;
  }

  async refreshClientSettings() {
    const container = document.getElementById('governance-clients-container');
    if (!container) return;

    try {
      const data = await this.accessClient.getClientSettings();
      const clients = data.clients || [];
      // What can be granted comes from the backend's declarations: one group
      // per declared cluster, one mode selector per declared kind. Nothing is
      // hard-coded here, so a newly declared cluster renders without a change.
      const vocabulary = data.grant_vocabulary || { clusters: {}, modes: [] };
      this._sessionTtl = data.session_ttl || null;
      // Cache client_id -> display_name for the pending-card render (same source
      // as these settings = single authority, no drift). Unfiltered so
      // hidden slots (e.g. external_2) still resolve to a name.
      this._clientNames = new Map(
        clients.filter(c => c.display_name).map(c => [c.client_id, c.display_name])
      );
      // Filter on is_bound AND visible_in_ui.
      // The two flags are orthogonal: is_bound says "this slot has
      // an identity", visible_in_ui says "the operator is meant to
      // configure this slot". Hidden slots (e.g. internal_0 Gepetto
      // UI system client, external_2 ChatGPT placeholder) keep
      // working in the backend but never appear here.
      const visibleClients = clients.filter(c => c.is_bound && c.visible_in_ui);

      if (visibleClients.length === 0) {
        container.innerHTML = '<p class="empty-text">No bound clients</p>';
        return;
      }

      container.innerHTML = `
        <div class="runtime-cards">
          ${visibleClients.map(client => this.renderClientCard(client, vocabulary)).join('')}
        </div>
      `;

    } catch (e) {
      console.error('[GovernancePanel] Failed to load client settings:', e);
      container.innerHTML = '<p class="error-text">Error loading client settings</p>';
    }
  }

  /**
   * One card per client, shaped like a Runtime-tab card: the root change
   * button in the .runtime-buttons band over the header, identity and
   * boundary in the body, then the cluster groups.
   */
  renderClientCard(client, vocabulary) {
    const slot = client.client_id;
    const displayName = client.display_name || slot;
    // Warn on an empty/null/whitespace workspace_root:
    // the DB is the SoT; the UI must make a lost/unset root VISIBLE, never
    // silently wrong. Keys on workspace_root emptiness ONLY — NOT is_bound,
    // which derives from display_name (a different concept).
    const wsRootEmpty = !client.workspace_root ||
                        !String(client.workspace_root).trim();
    const wsRoot = wsRootEmpty ? '(not set)' : client.workspace_root;
    const wsRootWarning = wsRootEmpty
      ? '<div class="runtime-feedback feedback-warning">No workspace_root set — this client has no filesystem boundary; file access is denied until one is configured.</div>'
      : '';

    return `
          <div class="runtime-card" data-slot="${this.escapeHtml(slot)}">
            <div class="runtime-buttons">
              <button class="btn-change-root"
                      data-client-id="${this.escapeHtml(slot)}"
                      data-current-root="${this.escapeHtml(client.workspace_root || '')}">Change root…</button>
            </div>
            <details class="runtime-card-details" open>
              <summary class="runtime-header">
                <span class="runtime-name">${this.escapeHtml(displayName)}</span>
              </summary>
              <div class="runtime-card-body">
                <div class="runtime-profile">
                  Slot: <span class="profile-value">${this.escapeHtml(slot)}</span>
                  · Workspace root: <span class="profile-value">${this.escapeHtml(wsRoot)}</span>
                </div>
                ${wsRootWarning}
                ${this.renderGrantGroups(client, vocabulary)}
              </div>
            </details>
          </div>`;
  }

  /**
   * One .param-group per declared cluster, one mode <select> per declared
   * kind. The current mode comes from client.grants[cluster][kind]; absent =
   * ''. Each group carries its own ⓘ and its own (hidden) explanation, so a
   * second cluster never leaves the operator guessing what a note belongs to.
   */
  renderGrantGroups(client, vocabulary) {
    const grants = client.grants || {};
    const modes = ['', ...(vocabulary.modes || [])];
    const labels = GovernancePanel.GRANT_MODE_LABELS;
    const slot = client.client_id;
    const help = this.escapeHtml(GovernancePanel.grantModeHelp(this._sessionTtl));
    return Object.keys(vocabulary.clusters || {}).sort().map(cluster => {
      const helpId = `grant-help-${slot}-${cluster}`;
      const rows = (vocabulary.clusters[cluster] || []).map(kind => {
        const current = (grants[cluster] || {})[kind] || '';
        const selectId = `grant-${slot}-${cluster}-${kind}`;
        const options = modes.map(mode => `
                      <option value="${this.escapeHtml(mode)}" ${mode === current ? 'selected' : ''}>${this.escapeHtml(labels[mode] || mode)}</option>`).join('');
        return `
                  <div class="param-row">
                    <label for="${this.escapeHtml(selectId)}">${this.escapeHtml(kind)}</label>
                    <select id="${this.escapeHtml(selectId)}" class="grant-mode"
                            data-client-id="${this.escapeHtml(slot)}"
                            data-cluster="${this.escapeHtml(cluster)}"
                            data-kind="${this.escapeHtml(kind)}"
                            data-current="${this.escapeHtml(current)}">${options}
                    </select>
                  </div>`;
      }).join('');
      return `
                <details class="param-group" open>
                  <summary>${this.escapeHtml(cluster)} <span class="param-info grant-help-toggle" role="button" tabindex="0"
                        aria-expanded="false" aria-controls="${this.escapeHtml(helpId)}"
                        title="What do the modes mean?">ⓘ</span></summary>
                  <div class="param-list">
                    <div class="runtime-feedback feedback-info grant-help" id="${this.escapeHtml(helpId)}" hidden>${help}</div>${rows}
                  </div>
                </details>`;
    }).join('');
  }

  handleClientsClick(e) {
    const toggle = e.target.closest('.grant-help-toggle');
    if (toggle) {
      // The ⓘ sits inside <summary>: without this the click would also fold
      // the group it is explaining.
      e.preventDefault();
      this.toggleGrantHelp(toggle);
      return;
    }
    const btn = e.target.closest('.btn-change-root');
    if (!btn) return;
    this.showWorkspaceRootChangeModal(btn.dataset.clientId, btn.dataset.currentRoot || null);
  }

  handleClientsKeydown(e) {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const toggle = e.target.closest('.grant-help-toggle');
    if (!toggle) return;
    e.preventDefault();
    this.toggleGrantHelp(toggle);
  }

  toggleGrantHelp(toggle) {
    const help = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!help) return;
    const show = help.hidden;
    help.hidden = !show;
    toggle.setAttribute('aria-expanded', String(show));
    // Opening the explanation of a folded group unfolds it, or nothing shows.
    const group = toggle.closest('details');
    if (show && group) group.open = true;
  }

  async handleGrantChange(e) {
    const select = e.target;
    if (select.tagName !== 'SELECT' || !select.classList.contains('grant-mode')) return;

    const { clientId, cluster, kind } = select.dataset;
    const previous = select.dataset.current || '';
    const mode = select.value;
    const labels = GovernancePanel.GRANT_MODE_LABELS;

    this._setGrantSaving(select, true);
    try {
      const resp = mode === ''
        ? await this.accessClient.revokeClientGrant(clientId, cluster, kind)
        : await this.accessClient.setClientGrant(clientId, { cluster, kind, mode });
      select.dataset.current = mode;
      let msg = `${cluster}/${kind} → ${labels[mode] || mode}`;
      // When a write grant becomes auto the backend reports how many of this
      // client's requests are still pending. Surface it so the operator knows
      // the new mode applies to NEW requests only — the change did not
      // bulk-execute the queue. Present (and > 0) only in that case.
      const remaining = resp && resp.pending_remaining_manual;
      if (typeof remaining === 'number' && remaining > 0) {
        msg += ` — ${remaining} pending request${remaining === 1 ? '' : 's'} remain manual`;
      }
      this.showGrantFeedback(select, 'info', msg);
    } catch (err) {
      console.error('[GovernancePanel] Grant update failed:', err);
      // The selector shows what is in force, and that is still `previous`.
      select.value = previous;
      this.showGrantFeedback(select, 'error', `${cluster}/${kind} not changed: ${err.message}`);
    } finally {
      this._setGrantSaving(select, false);
    }
  }

  /**
   * Saving state, as the Runtime tab shows a resolving parameter group: the
   * selector is locked and its group spins until the change has answered.
   * The spinner stays while ANY selector of the group is still saving.
   */
  _setGrantSaving(select, saving) {
    select.disabled = saving;
    const group = select.closest('.param-group');
    if (!group) return;
    const busy = saving || !!group.querySelector('select.grant-mode:disabled');
    group.classList.toggle('resolving', busy);
  }

  /**
   * The outcome of a grant change, inline in that client's card — the
   * Runtime tab's .runtime-feedback, placed under the identity line, one at a
   * time, gone after 8 s.
   */
  showGrantFeedback(select, type, message) {
    const body = select.closest('.runtime-card-body');
    if (!body) return;
    const existing = body.querySelector('.grant-feedback');
    if (existing) existing.remove();

    const feedback = document.createElement('div');
    feedback.className = `runtime-feedback feedback-${type} grant-feedback`;
    feedback.textContent = message;

    const anchor = body.querySelector('.runtime-profile');
    if (anchor) anchor.insertAdjacentElement('afterend', feedback);
    else body.prepend(feedback);

    setTimeout(() => feedback.remove(), 8000);
  }

  // ==================== PER-CLIENT WORKSPACE ROOT ====================

  showWorkspaceRootChangeModal(slotId, currentRoot) {
    const existing = document.getElementById('ws-root-modal');
    if (existing) existing.remove();

    const modal = document.createElement('div');
    modal.className = 'preview-modal';
    modal.id = 'ws-root-modal';
    modal.innerHTML = `
      <div class="preview-modal-content">
        <div class="preview-modal-header">
          <h3>Change Workspace Root — ${this.escapeHtml(slotId)}</h3>
          <button class="preview-close">✕</button>
        </div>
        <div class="workspace-field">
          <span class="field-label">Current:</span>
          <code>${this.escapeHtml(currentRoot || '(not set)')}</code>
        </div>
        <div class="workspace-field">
          <label for="ws-root-input">New root:</label>
          <input type="text" id="ws-root-input" placeholder="e.g. D:\\Projects\\Gepetto" />
          <p id="ws-root-inline-error" class="error-text" style="display:none;"></p>
        </div>
        <div id="ws-root-preview-banner" class="ws-preview-banner"></div>
        <div class="preview-modal-actions">
          <button id="ws-root-apply" class="action-approve" disabled>Apply</button>
          <button id="ws-root-cancel" class="action-deny">Cancel</button>
        </div>
      </div>
    `;

    const closeBtn = modal.querySelector('.preview-close');
    const cancelBtn = modal.querySelector('#ws-root-cancel');
    const applyBtn = modal.querySelector('#ws-root-apply');
    const input = modal.querySelector('#ws-root-input');
    const banner = modal.querySelector('#ws-root-preview-banner');
    const inlineError = modal.querySelector('#ws-root-inline-error');

    let lastPreview = null;

    const clearInlineError = () => {
      inlineError.style.display = 'none';
      inlineError.textContent = '';
      inlineError.removeAttribute('title');
    };

    const showInlineError = (err) => {
      // Backend message preferred; fallback to reason-code mapping if absent.
      const fallbackByCode = {
        workspace_root_not_found: 'Path does not exist on disk.',
        workspace_root_not_directory: 'Path is not a directory.',
        workspace_root_invalid: 'Path could not be resolved.',
      };
      const text = err.message
        || (err.error && fallbackByCode[err.error])
        || err.error
        || `HTTP ${err.status}`;
      inlineError.textContent = text;
      inlineError.style.display = '';
      // Reason-code surfaced as title for debug/inspection only.
      if (err.error) inlineError.title = err.error;
    };

    const closeModal = () => modal.remove();
    closeBtn.addEventListener('click', closeModal);
    cancelBtn.addEventListener('click', closeModal);
    modal.addEventListener('click', (e) => {
      if (e.target === modal) closeModal();
    });

    const refreshPreview = async () => {
      const proposed = input.value.trim();
      if (!proposed) {
        banner.innerHTML = '';
        applyBtn.disabled = true;
        lastPreview = null;
        return;
      }
      try {
        const resp = await this.accessClient.previewClientWorkspaceRoot(slotId, { workspace_root: proposed });
        const preview = resp.preview || {};
        lastPreview = preview;
        banner.innerHTML = this.renderWorkspaceRootPreviewBanner(preview);
        applyBtn.disabled = false;
      } catch (err) {
        console.error('[GovernancePanel] Preview failed:', err);
        banner.innerHTML = `<p class="error-text">Preview failed: ${this.escapeHtml(err.message)}</p>`;
        applyBtn.disabled = true;
        lastPreview = null;
      }
    };

    input.addEventListener('blur', refreshPreview);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        refreshPreview();
      }
    });
    // Clear inline error as soon as the operator edits the path.
    input.addEventListener('input', clearInlineError);

    applyBtn.addEventListener('click', async () => {
      const proposed = input.value.trim();
      if (!proposed || !lastPreview) return;
      clearInlineError();
      applyBtn.disabled = true;
      try {
        await this.accessClient.updateClientWorkspaceRoot(slotId, { workspace_root: proposed });
        this.showToast(`Workspace root updated for ${slotId}`, 'success');
        closeModal();
        await this.refreshClientSettings();
        await this.refreshSessions();
        await this.refreshPending();
      } catch (err) {
        console.error('[GovernancePanel] Apply failed:', err);
        if (err instanceof WorkspaceRootError && err.status === 400) {
          // Validation failure — keep modal open, render inline.
          showInlineError(err);
        } else {
          // Network / 500 / unexpected — toast and let operator retry.
          this.showToast('Apply failed: ' + err.message, 'error');
        }
        applyBtn.disabled = false;
      }
    });

    document.body.appendChild(modal);
    setTimeout(() => input.focus(), 0);
  }

  renderWorkspaceRootPreviewBanner(preview) {
    const lines = [];
    const noOp = preview.current_root === preview.proposed_root;
    if (noOp) {
      lines.push('<p class="info-text">No change — proposed root matches current.</p>');
    } else {
      if (preview.would_invalidate_active_session) {
        const ids = (preview.affected_session_ids || []).map(s => `<code>${this.escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="warning-text">⚠️ Active session will be revoked: ${ids}</p>`);
      }
      if (preview.would_invalidate_session_request) {
        lines.push('<p class="warning-text">⚠️ Pending session request will be invalidated.</p>');
      }
      if (preview.would_invalidate_pending_writes) {
        const ids = (preview.affected_pending_request_ids || []).map(s => `<code>${this.escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="warning-text">⚠️ Pending write requests will be rejected: ${ids}</p>`);
      }
      if (lines.length === 0) {
        lines.push('<p class="info-text">No active sessions or pending requests affected.</p>');
      }
    }
    return lines.join('');
  }

  // ==================== HELPERS ====================

  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = (text === null || text === undefined) ? '' : String(text);
    return div.innerHTML;
  }

  formatTime(isoString) {
    if (!isoString) return '-';
    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;
    const diffMins = Math.floor(diffMs / 60000);
    
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins} min ago`;
    if (diffMins < 1440) return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return date.toLocaleDateString();
  }

  formatDate(dateStr) {
    if (!dateStr) return '-';
    try {
      const date = new Date(dateStr);
      if (isNaN(date.getTime())) return dateStr;
      return date.toLocaleString();
    } catch (e) {
      return dateStr;
    }
  }

  showMessage(element, message, type = 'info') {
    if (!element) return;
    const className = type === 'error' ? 'error-text' : type === 'success' ? 'success-text' : 'info-text';
    element.innerHTML = `<p class="${className}">${this.escapeHtml(message)}</p>`;
    
    if (type !== 'error') {
      setTimeout(() => { element.innerHTML = ''; }, 5000);
    }
  }

  showToast(message, type = 'success') {
    const existing = document.getElementById('toast');
    if (existing) existing.remove();
    
    const toast = document.createElement('div');
    toast.id = 'toast';
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 3000);
  }
}
