// Gepetto/system/ui/js/panels/ops-panel.js
// Operations panel for workspace & session management (WP-2.7.2)
// Bug fixes: Event delegation, null-safe escapeHtml, defensive offline checks

class OpsPanel {
  constructor() {
    this.id = 'ops';
    this.title = 'Ops';
    this.accessClient = new AccessClient();
    this.refreshTimer = null;
    
    // Bound handlers (leak prevention)
    this.boundSetRoot = null;
    this.boundSessionsClick = null;
  }

  init() {
    console.log('[OpsPanel] Initialized');
  }

  async activate() {
    console.log('[OpsPanel] Activated');
    
    // Guard: Access must be online (defensive check)
    // BUGFIX: Don't block if window.lastAccessStatus is undefined (graceful fallback)
    if (window.lastAccessStatus === 'offline') {
      console.log('[OpsPanel] Access offline, ops disabled');
      const container = document.getElementById('ops-panel-container');
      if (container) {
        container.innerHTML = this.renderOffline();
      }
      return;
    }
    
    // Bind handlers
    this.boundSetRoot = this.handleSetRoot.bind(this);
    this.boundSessionsClick = this.handleSessionsClick.bind(this);
    this.boundSessionRequestsClick = this.handleSessionRequestsClick.bind(this);
    
    // Render content
    await this.renderContent();
    
    // Attach listeners (AFTER renderContent!)
    const setRootBtn = document.getElementById('ops-set-root-btn');
    // BUGFIX: Listener on CONTAINER, not table (table doesn't exist yet!)
    const sessionsContainer = document.getElementById('ops-sessions-container');
    const sessionRequestsContainer = document.getElementById('ops-session-requests-container');
    
    if (setRootBtn) {
      setRootBtn.addEventListener('click', this.boundSetRoot);
    }
    if (sessionsContainer) {
      // Event delegation: listen on container, check target in handler
      sessionsContainer.addEventListener('click', this.boundSessionsClick);
    }
    if (sessionRequestsContainer) {
      // Event delegation for session requests approve/deny buttons
      sessionRequestsContainer.addEventListener('click', this.boundSessionRequestsClick);
    }
    
    // Start polling (30s interval - not aggressive)
    this.refreshTimer = setInterval(() => {
      this.refreshSessions();  // Active sessions
      this.fetchSessionRequests();  // Pending requests
    }, 30000);
    
    console.log('[OpsPanel] Polling started (30s)');
  }

  deactivate() {
    console.log('[OpsPanel] Deactivated');
    
    // Remove listeners
    const setRootBtn = document.getElementById('ops-set-root-btn');
    // BUGFIX: Remove from CONTAINER (not table)
    const sessionsContainer = document.getElementById('ops-sessions-container');
    const sessionRequestsContainer = document.getElementById('ops-session-requests-container');
    
    if (this.boundSetRoot && setRootBtn) {
      setRootBtn.removeEventListener('click', this.boundSetRoot);
      this.boundSetRoot = null;
    }
    
    if (this.boundSessionsClick && sessionsContainer) {
      sessionsContainer.removeEventListener('click', this.boundSessionsClick);
      this.boundSessionsClick = null;
    }
    
    if (this.boundSessionRequestsClick && sessionRequestsContainer) {
      sessionRequestsContainer.removeEventListener('click', this.boundSessionRequestsClick);
      this.boundSessionRequestsClick = null;
    }
    
    // Stop polling
    if (this.refreshTimer) {
      clearInterval(this.refreshTimer);
      this.refreshTimer = null;
      console.log('[OpsPanel] Polling stopped');
    }
  }

  renderOffline() {
    return `
      <div class="ops-content">
        <p class="ops-error">Access Service is offline. Ops panel unavailable.</p>
      </div>
    `;
  }

  render() {
    // Return empty div, actual content loaded in activate()
    return '<div id="ops-panel-container"></div>';
  }

  async renderContent() {
    const container = document.getElementById('ops-panel-container');
    if (!container) return;
    
    // Get current workspace root via AccessClient
    let currentRoot = 'Loading...';
    try {
      // CRITICAL: Use AccessClient, NOT hardcoded URL!
      const data = await this.accessClient.getWorkspaceCurrent();
      currentRoot = data.workspace_root || 'N/A';
    } catch (e) {
      console.error('[OpsPanel] Failed to load workspace:', e);
      currentRoot = 'Error loading';
    }
    
    container.innerHTML = `
      <div class="ops-content">
        <p class="ops-note">Global Access Service Configuration</p>
        
        <!-- Workspace Section -->
        <div class="ops-section">
          <h3>Workspace Root</h3>
          <div class="ops-field">
            <label>Current Root:</label>
            <code id="ops-current-root">${this.escapeHtml(currentRoot)}</code>
          </div>
          <div class="ops-field">
            <label>New Root:</label>
            <input type="text" id="ops-new-root" placeholder="D:\\ai\\Gepetto" />
            <button id="ops-set-root-btn" class="btn-primary">Set Root</button>
          </div>
          <p class="ops-warning">⚠️ Changing workspace root revokes all active sessions</p>
          <div id="ops-set-result"></div>
        </div>
        
        <!-- Session Requests Section (WP-2.7.3) -->
        <div class="ops-section">
          <h3>Pending Session Requests</h3>
          <div id="ops-session-requests-container">
            <p>Loading session requests...</p>
          </div>
        </div>
        
        <!-- Active Sessions Section -->
        <div class="ops-section">
          <h3>Active Sessions</h3>
          <div id="ops-sessions-container">
            <p>Loading sessions...</p>
          </div>
        </div>
      </div>
    `;
    
    // Load sessions AND session requests
    await this.refreshSessions();
    await this.fetchSessionRequests();
  }

  async refreshSessions() {
    const container = document.getElementById('ops-sessions-container');
    if (!container) return;
    
    try {
      // CRITICAL: Use AccessClient, NOT hardcoded URL!
      const data = await this.accessClient.getSessionsList();
      const sessions = data.sessions || [];
      
      if (sessions.length === 0) {
        container.innerHTML = '<p class="ops-empty">No active sessions</p>';
        return;
      }
      
      // Render table
      let html = `
        <table id="ops-sessions-table" class="ops-table">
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
        // Defensive rendering (handle invalid dates)
        const started = this.formatDate(session.started_at);
        const expires = this.formatDate(session.expires_at);
        
        html += `
          <tr>
            <td>${this.escapeHtml(session.client_id)}</td>
            <td><code>${this.escapeHtml(session.session_id)}</code></td>
            <td>${started}</td>
            <td>${expires}</td>
            <td>
              <button class="btn-revoke" data-client-id="${this.escapeHtml(session.client_id)}">Revoke</button>
            </td>
          </tr>
        `;
      });
      
      html += '</tbody></table>';
      container.innerHTML = html;
      
    } catch (e) {
      console.error('[OpsPanel] Failed to load sessions:', e);
      container.innerHTML = '<p class="ops-error">Error loading sessions</p>';
      
      // Stop polling on repeated errors (don't spam console)
      if (this.refreshTimer) {
        clearInterval(this.refreshTimer);
        this.refreshTimer = null;
        console.log('[OpsPanel] Polling stopped due to error');
      }
    }
  }

  async handleSetRoot() {
    const input = document.getElementById('ops-new-root');
    const resultDiv = document.getElementById('ops-set-result');
    const newRoot = input.value.trim();
    
    if (!newRoot) {
      this.showMessage(resultDiv, 'Please enter a workspace root', 'error');
      return;
    }
    
    // Confirm dialog (clear warning)
    const confirmed = confirm(
      `Change workspace root to:\n${newRoot}\n\n` +
      `⚠️ This will revoke all active sessions!\n\n` +
      `Continue?`
    );
    
    if (!confirmed) return;
    
    try {
      // CRITICAL: Use AccessClient, NOT hardcoded URL!
      const data = await this.accessClient.setWorkspaceRoot({ workspace_root: newRoot });
      
      if (data.status === 'ok') {
        // Success
        document.getElementById('ops-current-root').textContent = data.workspace_root;
        this.showMessage(
          resultDiv,
          `✓ Root changed. Sessions revoked: ${data.sessions_revoked}`,
          'success'
        );
        input.value = '';
        
        // Refresh sessions
        await this.refreshSessions();
      } else {
        // Error - BUGFIX: Check both error and message keys
        const errorMsg = data.error || data.message || 'Failed to change root';
        this.showMessage(resultDiv, `✗ ${errorMsg}`, 'error');
      }
      
    } catch (e) {
      console.error('[OpsPanel] Set root failed:', e);
      this.showMessage(resultDiv, `✗ Error: ${e.message}`, 'error');
    }
  }

  async handleSessionsClick(e) {
    // Event delegation: check if clicked element is revoke button
    if (!e.target.classList.contains('btn-revoke')) return;
    
    const clientId = e.target.dataset.clientId;
    
    try {
      // CRITICAL: Use AccessClient, NOT hardcoded URL!
      const data = await this.accessClient.revokeSession({ client_id: clientId });
      
      if (data.status === 'ok') {
        console.log(`[OpsPanel] Session ${data.revoked ? 'revoked' : 'not found'}: ${clientId}`);
        
        // Refresh sessions
        await this.refreshSessions();
      }
      
    } catch (e) {
      console.error('[OpsPanel] Revoke failed:', e);
    }
  }

  // Helper: Escape HTML (XSS protection) - BUGFIX: null/undefined safe
  escapeHtml(text) {
    const div = document.createElement('div');
    // BUGFIX: Handle null/undefined explicitly
    div.textContent = (text === null || text === undefined) ? '' : String(text);
    return div.innerHTML;
  }

  // Helper: Format date (defensive)
  formatDate(dateStr) {
    if (!dateStr) return '-';
    
    try {
      const date = new Date(dateStr);
      if (isNaN(date.getTime())) {
        return dateStr; // Invalid date, show raw string
      }
      return date.toLocaleString();
    } catch (e) {
      return dateStr;
    }
  }

  // Helper: Show inline message
  showMessage(element, message, type = 'info') {
    if (!element) return;
    
    const className = type === 'error' ? 'ops-error' : 
                      type === 'success' ? 'ops-success' : 'ops-info';
    
    element.innerHTML = `<p class="${className}">${this.escapeHtml(message)}</p>`;
    
    // BUGFIX: Auto-clear only for success/info, NOT error (user needs to read)
    if (type !== 'error') {
      setTimeout(() => {
        element.innerHTML = '';
      }, 5000);
    }
  }

  // === Session Requests (WP-2.7.3) ===

  async fetchSessionRequests() {
    try {
      const data = await this.accessClient.getSessionRequests();
      this.renderSessionRequests(data.requests || []);
    } catch (e) {
      console.error('[OpsPanel] Failed to fetch session requests:', e);
      // Show error in container
      const container = document.getElementById('ops-session-requests-container');
      if (container) {
        container.innerHTML = `<p class="ops-error">Failed to load session requests: ${this.escapeHtml(e.message)}</p>`;
      }
    }
  }

  renderSessionRequests(requests) {
    const container = document.getElementById('ops-session-requests-container');
    if (!container) return;
    
    if (requests.length === 0) {
      container.innerHTML = '<p class="info-text">No pending session requests</p>';
      return;
    }
    
    const html = `
      <table class="ops-table">
        <thead>
          <tr>
            <th>Client ID</th>
            <th>Requested</th>
            <th>Source IP</th>
            <th>Scopes</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          ${requests.map(req => `
            <tr>
              <td><code>${this.escapeHtml(req.client_id)}</code></td>
              <td>${this.formatDate(req.requested_at)}</td>
              <td>${this.escapeHtml(req.source_ip || 'N/A')}</td>
              <td>${this.escapeHtml(req.scopes.join(', '))}</td>
              <td>
                <button class="btn-approve" data-client-id="${this.escapeHtml(req.client_id)}">Approve</button>
                <button class="btn-deny" data-client-id="${this.escapeHtml(req.client_id)}">Deny</button>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
    `;
    
    container.innerHTML = html;
  }

  async handleSessionRequestsClick(e) {
    // Event delegation: check if clicked element is approve/deny button
    const isApprove = e.target.classList.contains('btn-approve');
    const isDeny = e.target.classList.contains('btn-deny');
    
    if (!isApprove && !isDeny) return;
    
    const clientId = e.target.dataset.clientId;
    
    if (isApprove) {
      await this.handleApproveSession(clientId);
    } else if (isDeny) {
      await this.handleDenySession(clientId);
    }
  }

  async handleApproveSession(clientId) {
    if (!confirm(`Approve session request for ${clientId}?`)) return;
    
    try {
      const data = await this.accessClient.approveSessionRequest({ target_client_id: clientId });
      
      if (data.status === 'ok') {
        console.log(`[OpsPanel] Session approved: ${clientId}`);
        
        // Refresh both requests AND sessions
        await this.fetchSessionRequests();
        await this.refreshSessions();
        
        // Show success message (temporary)
        const container = document.getElementById('ops-session-requests-container');
        const successDiv = document.createElement('div');
        successDiv.className = 'ops-success';
        successDiv.textContent = `✓ Session approved for ${clientId}`;
        container.insertBefore(successDiv, container.firstChild);
        setTimeout(() => successDiv.remove(), 3000);
      }
      
    } catch (e) {
      console.error('[OpsPanel] Approve failed:', e);
      alert(`Failed to approve: ${e.message}`);
    }
  }

  async handleDenySession(clientId) {
    if (!confirm(`Deny session request for ${clientId}?`)) return;
    
    try {
      const data = await this.accessClient.denySessionRequest({ target_client_id: clientId });
      
      if (data.status === 'ok') {
        console.log(`[OpsPanel] Session denied: ${clientId}`);
        
        // Refresh requests
        await this.fetchSessionRequests();
        
        // Show success message (temporary)
        const container = document.getElementById('ops-session-requests-container');
        const successDiv = document.createElement('div');
        successDiv.className = 'ops-success';
        successDiv.textContent = `✓ Session request denied for ${clientId}`;
        container.insertBefore(successDiv, container.firstChild);
        setTimeout(() => successDiv.remove(), 3000);
      }
      
    } catch (e) {
      console.error('[OpsPanel] Deny failed:', e);
      alert(`Failed to deny: ${e.message}`);
    }
  }
}
