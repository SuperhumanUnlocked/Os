/*
---
Header_Standard: "V1.4"
Title: "Governance Panel"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.GovernancePanel"
FilePath: "Gepetto/System/ui/js/panels/governance-panel.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Unified governance control center. Manages pending request approvals, active sessions, workspace root configuration."
DocID: "e5f6a7b8c9d0123405060708091011e5"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/

class GovernancePanel {
  constructor() {
    this.id = 'governance';
    this.title = 'Governance';
    this.accessClient = new AccessClient();
    
    // Polling timers (different frequencies)
    this.pendingPollTimer = null;   // 2s for pending requests
    this.sessionsPollTimer = null;  // 30s for sessions
    
    // Cached data
    this.unifiedPending = [];
    this.lastPendingKey = null;  // Diff-aware rendering
    
    // Bound handlers (leak prevention)
    this.boundPendingClick = null;
    this.boundSessionsClick = null;
    this.boundSetRoot = null;
    this.boundClientToggle = null;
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
    this.boundSetRoot = this.handleSetRoot.bind(this);
    this.boundClientToggle = this.handleClientToggle.bind(this);
    
    // Render structure
    await this.renderContent();
    
    // Attach listeners (AFTER renderContent)
    const pendingList = document.getElementById('governance-pending-list');
    const sessionsContainer = document.getElementById('governance-sessions-container');
    const setRootBtn = document.getElementById('governance-set-root-btn');
    
    if (pendingList) {
      pendingList.addEventListener('click', this.boundPendingClick);
    }
    if (sessionsContainer) {
      sessionsContainer.addEventListener('click', this.boundSessionsClick);
    }
    if (setRootBtn) {
      setRootBtn.addEventListener('click', this.boundSetRoot);
    }
    const clientsContainer = document.getElementById('governance-clients-container');
    if (clientsContainer) {
      clientsContainer.addEventListener('change', this.boundClientToggle);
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
    const setRootBtn = document.getElementById('governance-set-root-btn');
    
    if (this.boundPendingClick && pendingList) {
      pendingList.removeEventListener('click', this.boundPendingClick);
    }
    if (this.boundSessionsClick && sessionsContainer) {
      sessionsContainer.removeEventListener('click', this.boundSessionsClick);
    }
    if (this.boundSetRoot && setRootBtn) {
      setRootBtn.removeEventListener('click', this.boundSetRoot);
    }
    const clientsContainer = document.getElementById('governance-clients-container');
    if (this.boundClientToggle && clientsContainer) {
      clientsContainer.removeEventListener('change', this.boundClientToggle);
    }
    
    this.boundPendingClick = null;
    this.boundSessionsClick = null;
    this.boundSetRoot = null;
    this.boundClientToggle = null;
    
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
    
    // Get current workspace root
    let currentRoot = 'Loading...';
    try {
      const data = await this.accessClient.getWorkspaceCurrent();
      currentRoot = data.workspace_root || 'N/A';
    } catch (e) {
      console.error('[GovernancePanel] Failed to load workspace:', e);
      currentRoot = 'Error loading';
    }
    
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
        
        <!-- Section 3: Client Approval Settings (WP 3.3b) -->
        <div class="governance-section">
          <h3>Client Approval Settings</h3>
          <div id="governance-clients-container">
            <p class="loading-text">Loading client settings...</p>
          </div>
        </div>
        
        <!-- Section 4: Workspace Root (selten geändert, unten) -->
        <div class="governance-section">
          <h3>Workspace Root</h3>
          <div id="governance-workspace-container">
            <div class="workspace-field">
              <span class="field-label">Current Root:</span>
              <code id="governance-current-root">${this.escapeHtml(currentRoot)}</code>
            </div>
            <div class="workspace-field">
              <label for="governance-new-root">New Root:</label>
              <input type="text" id="governance-new-root" placeholder="e.g. C:\\Projects\\Gepetto" />
              <button id="governance-set-root-btn" class="btn-primary">Set Root</button>
            </div>
            <p class="workspace-warning">⚠️ Changing workspace root revokes all active sessions</p>
            <div id="governance-root-result"></div>
          </div>
        </div>
      </div>
    `;
    
    // Attach refresh button listener
    const refreshBtn = document.getElementById('governance-refresh-pending');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => this.refreshPending());
    }
    
    // Initial data load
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
    
    // Write Requests
    (writeRequests || []).forEach(req => {
      unified.push({
        id: req.request_id,
        type: 'write',
        client_id: req.client_id,
        created_at: req.created_at || req.timestamp,
        summary: req.path || 'N/A',
        action: req.action,
        raw: req
      });
    });
    
    // Session Requests
    (sessionRequests || []).forEach(req => {
      unified.push({
        id: `session-${req.client_id}`,
        type: 'session',
        client_id: req.client_id,
        created_at: req.requested_at,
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
    
    try {
      // Fetch both sources
      const [writeData, sessionData] = await Promise.all([
        this.accessClient.listPending(200),
        this.accessClient.getSessionRequests()
      ]);
      
      const writeRequests = writeData.pending_requests || [];
      const sessionRequests = sessionData.requests || [];
      
      // Normalize to unified format
      const unified = this.normalizePendingRequests(writeRequests, sessionRequests);
      
      // Diff check - only re-render if changed
      const newKey = unified.map(r => `${r.id}-${r.type}`).join(',');
      if (newKey === this.lastPendingKey) {
        return;  // No change, skip render
      }
      
      this.lastPendingKey = newKey;
      this.unifiedPending = unified;
      
      // Render
      this.renderPendingList();
      
      // Update global badge
      if (window.updatePendingBadge) {
        await window.updatePendingBadge();
      }
      
    } catch (e) {
      console.error('[GovernancePanel] Failed to load pending:', e);
      // NO toast on poll error - only log
    }
  }

  renderPendingList() {
    const container = document.getElementById('governance-pending-list');
    if (!container) return;
    
    if (this.unifiedPending.length === 0) {
      container.innerHTML = '<p class="empty-text">No pending requests</p>';
      return;
    }
    
    const cards = this.unifiedPending.map(item => this.renderRequestCard(item)).join('');
    container.innerHTML = cards;
  }

  renderRequestCard(item) {
    const typeLabels = {
      write: '<span class="request-type write">WRITE</span>',
      session: '<span class="request-type session">SESSION</span>',
      unknown: '<span class="request-type unknown">UNKNOWN</span>'
    };
    
    const type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
    
    // Preview only for write with path
    const previewBtn = type === 'write' && item.raw?.path
      ? `<button class="preview-btn" data-id="${item.id}" data-path="${this.escapeHtml(item.raw.path)}">Preview</button>`
      : '';
    
    return `
      <div class="request-card" data-id="${item.id}" data-type="${type}">
        <div class="request-header">
          ${typeLabels[type]}
          <span class="request-client">${this.escapeHtml(item.client_id)}</span>
          <span class="request-time">${this.formatTime(item.created_at)}</span>
        </div>
        <div class="request-summary">${this.escapeHtml(item.summary)}</div>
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
      this.handlePreview(id, btn.dataset.path);
    }
  }

  async handleApprove(id, type) {
    try {
      if (type === 'write') {
        await this.accessClient.approvePending(id);
      } else if (type === 'session') {
        const clientId = id.replace('session-', '');
        await this.accessClient.approveSessionRequest({ target_client_id: clientId });
      }
      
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
        const clientId = id.replace('session-', '');
        await this.accessClient.denySessionRequest({ target_client_id: clientId });
      }
      
      this.showToast('Request rejected', 'success');
      await this.refreshPending();
      
    } catch (e) {
      console.error('[GovernancePanel] Reject failed:', e);
      this.showToast('Rejection failed: ' + e.message, 'error');
    }
  }

  async handlePreview(id, targetPath) {
    try {
      const data = await this.accessClient.readPreview(targetPath, 50);
      this.showPreviewModal(data.content, id, targetPath);
    } catch (e) {
      console.error('[GovernancePanel] Preview failed:', e);
      this.showToast('Preview failed: ' + e.message, 'error');
    }
  }

  showPreviewModal(content, requestId, targetPath) {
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

  // ==================== CLIENT APPROVAL SETTINGS (WP 3.3b) ====================

  async refreshClientSettings() {
    const container = document.getElementById('governance-clients-container');
    if (!container) return;
    
    try {
      const data = await this.accessClient.getClientSettings();
      const clients = data.clients || [];
      
      if (clients.length === 0) {
        container.innerHTML = '<p class="empty-text">No clients configured</p>';
        return;
      }
      
      let html = `
        <table class="governance-table">
          <thead>
            <tr>
              <th>Client</th>
              <th>Type</th>
              <th>Read</th>
              <th>Write</th>
            </tr>
          </thead>
          <tbody>
      `;
      
      clients.forEach(client => {
        const readChecked = client.read_auto_approve ? 'checked' : '';
        const writeChecked = client.write_auto_approve ? 'checked' : '';
        const clientType = this.getClientType(client.client_id);
        
        html += `
          <tr>
            <td>${this.escapeHtml(client.client_id)}</td>
            <td><span class="client-type-badge ${clientType}">${clientType}</span></td>
            <td>
              <label class="toggle-switch">
                <input type="checkbox" ${readChecked}
                       data-client-id="${this.escapeHtml(client.client_id)}"
                       data-field="read_auto_approve" />
                <span class="toggle-label">${readChecked ? 'Auto' : 'Gate'}</span>
              </label>
            </td>
            <td>
              <label class="toggle-switch">
                <input type="checkbox" ${writeChecked}
                       data-client-id="${this.escapeHtml(client.client_id)}"
                       data-field="write_auto_approve" />
                <span class="toggle-label">${writeChecked ? 'Auto' : 'Approval'}</span>
              </label>
            </td>
          </tr>
        `;
      });
      
      html += `
          </tbody>
        </table>
        <p class="settings-hint">Auto = direct execution &nbsp;|&nbsp; Gate/Approval = requires confirmation. Changes apply to new operations only.</p>
      `;
      container.innerHTML = html;
      
    } catch (e) {
      console.error('[GovernancePanel] Failed to load client settings:', e);
      container.innerHTML = '<p class="error-text">Error loading client settings</p>';
    }
  }

  getClientType(clientId) {
    const types = {
      'claude_desktop': 'external',
      'chatgpt_desktop': 'external',
      'spark_llm': 'local',
      'gepetto_router': 'local',
      'gepetto_ui': 'admin',
      'access_admin': 'admin'
    };
    return types[clientId] || 'unknown';
  }

  async handleClientToggle(e) {
    if (e.target.tagName !== 'INPUT' || e.target.type !== 'checkbox') return;
    
    const checkbox = e.target;
    const clientId = checkbox.dataset.clientId;
    const field = checkbox.dataset.field;
    const newValue = checkbox.checked;
    
    // Update label text
    const label = checkbox.nextElementSibling;
    if (label) {
      if (field === 'read_auto_approve') {
        label.textContent = newValue ? 'Auto' : 'Gate';
      } else {
        label.textContent = newValue ? 'Auto' : 'Approval';
      }
    }
    
    try {
      await this.accessClient.updateClientSettings(clientId, {
        [field]: newValue
      });
      this.showToast(`${clientId}: ${field === 'read_auto_approve' ? 'Read' : 'Write'} → ${newValue ? 'Auto' : 'Requires approval'}`, 'success');
    } catch (e) {
      console.error('[GovernancePanel] Client setting update failed:', e);
      // Revert checkbox
      checkbox.checked = !newValue;
      if (label) {
        if (field === 'read_auto_approve') {
          label.textContent = !newValue ? 'Auto' : 'Gate';
        } else {
          label.textContent = !newValue ? 'Auto' : 'Approval';
        }
      }
      this.showToast('Setting update failed: ' + e.message, 'error');
    }
  }

  // ==================== WORKSPACE ROOT ====================

  async handleSetRoot() {
    const input = document.getElementById('governance-new-root');
    const resultDiv = document.getElementById('governance-root-result');
    const newRoot = input.value.trim();
    
    if (!newRoot) {
      this.showMessage(resultDiv, 'Please enter a workspace root', 'error');
      return;
    }
    
    const confirmed = confirm(
      `Change workspace root to:\n${newRoot}\n\n` +
      `⚠️ This will revoke all active sessions!\n\nContinue?`
    );
    
    if (!confirmed) return;
    
    try {
      const data = await this.accessClient.setWorkspaceRoot({ workspace_root: newRoot });
      
      if (data.status === 'ok') {
        document.getElementById('governance-current-root').textContent = data.new_root;
        this.showMessage(resultDiv, `✓ Root changed. Sessions revoked: ${data.sessions_revoked}`, 'success');
        input.value = '';
        await this.refreshSessions();
      } else {
        const errorMsg = data.error || data.message || 'Failed to change root';
        this.showMessage(resultDiv, `✗ ${errorMsg}`, 'error');
      }
      
    } catch (e) {
      console.error('[GovernancePanel] Set root failed:', e);
      this.showMessage(resultDiv, `✗ Error: ${e.message}`, 'error');
    }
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
