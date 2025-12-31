// Gepetto/system/ui/js/panels/pending-panel.js
// Pending approval workflow panel (WP-D Paket 3)
// Full implementation with approve/reject/preview capabilities

class PendingPanel {
  constructor() {
    this.id = 'pending';
    this.title = 'Pending';
    this.fastPollTimer = null;
    this.accessClient = new AccessClient();
    this.pendingRequests = [];
    
    // ChatGPT Fix #4: Diff-aware rendering
    // IMPORTANT: null (not '') so first render with empty list works!
    this.lastRequestIdsKey = null;
    
    // ChatGPT Fix #3: Leak-free event handling (bind once!)
    this.boundRefreshHandler = null;
    this.boundListClick = null;
  }

  /**
   * Initialize panel (called once on registration)
   */
  init() {
    console.log('[PendingPanel] Initialized');
  }

  /**
   * Activate panel (called when panel becomes visible)
   * Starts fast-poll (2s) for pending badge + list refresh
   * Only starts if Access is online (guard against spam)
   */
  async activate() {
    console.log('[PendingPanel] Activated');
    
    // GUARD: Only start fast-poll if Access is online
    if (window.lastAccessStatus !== 'online') {
      console.log('[PendingPanel] Access offline, fast-poll disabled');
      this.renderEmptyState('Access service offline');
      return;
    }
    
    // BIND ONCE (ChatGPT Fix #3: leak prevention!)
    this.boundRefreshHandler = this.handleRefresh.bind(this);
    this.boundListClick = this.handleListClick.bind(this);
    
    // Attach listeners
    const refreshBtn = document.getElementById('pending-refresh');
    const pendingList = document.getElementById('pending-list');
    
    if (refreshBtn) {
      refreshBtn.addEventListener('click', this.boundRefreshHandler);
    }
    if (pendingList) {
      pendingList.addEventListener('click', this.boundListClick);
    }
    
    // Initial load
    await this.refreshPendingList();
    
    // Start fast-poll (2s interval)
    this.fastPollTimer = setInterval(() => {
      this.refreshPendingList();
    }, 2000);
    
    console.log('[PendingPanel] Fast-poll started (2s)');
  }

  /**
   * Deactivate panel (called when switching away)
   * Stops fast-poll + removes event listeners (leak prevention)
   */
  deactivate() {
    console.log('[PendingPanel] Deactivated');
    
    // REMOVE LISTENERS (ChatGPT Fix #3: same bound functions!)
    const refreshBtn = document.getElementById('pending-refresh');
    const pendingList = document.getElementById('pending-list');
    
    if (this.boundRefreshHandler && refreshBtn) {
      refreshBtn.removeEventListener('click', this.boundRefreshHandler);
      this.boundRefreshHandler = null;
    }
    
    if (this.boundListClick && pendingList) {
      pendingList.removeEventListener('click', this.boundListClick);
      this.boundListClick = null;
    }
    
    // Stop fast-poll
    if (this.fastPollTimer) {
      clearInterval(this.fastPollTimer);
      this.fastPollTimer = null;
      console.log('[PendingPanel] Fast-poll stopped');
    }
  }

  /**
   * Refresh pending list (diff-aware, no flicker)
   * ChatGPT Fix #2: Always use limit=200 (same as badge!)
   * ChatGPT Fix #4: Only re-render if list changed (prevents flicker)
   * ChatGPT Fix #6: NO TOAST on poll error (silent log only)
   */
  async refreshPendingList() {
    // Access guard (already checked in activate, but defense in depth)
    if (window.lastAccessStatus !== 'online') {
      console.log('[PendingPanel] Skipped refresh - Access offline');
      this.renderEmptyState('Access service offline');
      return;
    }
    
    try {
      console.log('[PendingPanel] Fetching pending list...');
      // ChatGPT Fix #2: Always use limit=200 (consistent with badge!)
      const data = await this.accessClient.listPending(200);
      console.log('[PendingPanel] Got response:', data);
      const requests = data.pending_requests || [];
      
      // ChatGPT Fix #4: Diff check - only re-render if changed
      const newKey = requests.map(r => r.request_id).join(',');
      if (newKey === this.lastRequestIdsKey) {
        // No change - only update badge, skip DOM rebuild
        if (window.updatePendingBadge) {
          await window.updatePendingBadge();
        }
        return;  // SKIP render! (prevents flicker)
      }
      
      // List changed - update cache and re-render
      this.lastRequestIdsKey = newKey;
      this.pendingRequests = requests;
      
      // Check if showing truncated list
      const isTruncated = data.count === 200;
      
      // Re-render DOM
      console.log('[PendingPanel] Rendering list...');
      this.renderList(isTruncated);
      
      // Update global badge
      if (window.updatePendingBadge) {
        await window.updatePendingBadge();
      }
      
      console.log('[PendingPanel] Refresh complete');
      
    } catch (e) {
      console.error('[PendingPanel] Failed to load list:', e);
      console.error('[PendingPanel] Error details:', e.message, e.stack);
      this.renderEmptyState('Failed to load pending requests');
      
      // ChatGPT Fix #6: NO TOAST on poll error!
      // Only log to console, user doesn't need spam
    }
  }

  /**
   * Render list of pending requests
   * ChatGPT Fix #5: Preview button ONLY for file operations!
   */
  renderList(isTruncated = false) {
    const container = document.getElementById('pending-list');
    if (!container) return;
    
    // Clear existing content
    container.innerHTML = '';
    
    // Show truncation warning if needed (ChatGPT Fix #2)
    if (isTruncated) {
      const warning = document.createElement('div');
      warning.className = 'truncation-warning';
      warning.textContent = '⚠️ Showing first 200 requests (may be more)';
      container.appendChild(warning);
    }
    
    // Empty state
    if (this.pendingRequests.length === 0) {
      this.renderEmptyState('No pending requests');
      return;
    }
    
    // Render cards
    this.pendingRequests.forEach(req => {
      const card = document.createElement('div');
      card.className = 'pending-card';
      
      // ChatGPT Fix #5: Preview button ONLY for file operations
      const hasPreview = req.action === 'write' && req.path;
      const previewBtn = hasPreview 
        ? `<button class="preview-btn" data-request-id="${req.request_id}" data-target-path="${req.path}">Preview</button>`
        : `<button class="preview-btn" disabled title="No preview available for this operation">Preview</button>`;
      
      card.innerHTML = `
        <div class="pending-card-header">
          <span class="timestamp">${this.formatTimestamp(req.created_at || req.timestamp)}</span>
          <span class="client-badge">${req.client_id}</span>
        </div>
        <div class="pending-card-body">
          <div class="operation">${this.humanizeOperation(req.action)}</div>
          <div class="target-path">${req.path || 'N/A'}</div>
        </div>
        <div class="pending-actions">
          ${previewBtn}
          <button class="approve-btn" data-request-id="${req.request_id}">Approve</button>
          <button class="reject-btn" data-request-id="${req.request_id}">Reject</button>
        </div>
      `;
      
      container.appendChild(card);
    });
  }

  /**
   * Render empty state with custom message
   */
  renderEmptyState(message) {
    const container = document.getElementById('pending-list');
    if (!container) return;
    
    container.innerHTML = `
      <div class="empty-pending">
        <p>${message}</p>
      </div>
    `;
  }

  /**
   * Event delegation handler (single listener for all buttons)
   */
  handleListClick(event) {
    const target = event.target;
    const requestId = target.dataset.requestId;
    
    if (!requestId) return;  // Clicked on non-button element
    
    if (target.classList.contains('approve-btn')) {
      this.handleApprove(requestId);
    } else if (target.classList.contains('reject-btn')) {
      this.handleReject(requestId);
    } else if (target.classList.contains('preview-btn') && !target.disabled) {
      const targetPath = target.dataset.targetPath;
      this.handlePreview(requestId, targetPath);
    }
  }

  /**
   * Handle approve button click
   * ChatGPT Fix #6: Toast only on USER action (not poll errors!)
   */
  async handleApprove(requestId) {
    // Show loading state
    this.setButtonLoading(requestId, 'approve');
    
    try {
      const result = await this.accessClient.approvePending(requestId);
      
      // SUCCESS TOAST (user action!)
      this.showToast('Request approved ✓', 'success');
      
      // Refresh list
      await this.refreshPendingList();
      
    } catch (e) {
      // ERROR TOAST (user action!)
      this.showToast('Approval failed: ' + e.message, 'error');
      console.error('[PendingPanel] Approve failed:', e);
      
    } finally {
      this.clearButtonLoading(requestId, 'approve');
    }
  }

  /**
   * Handle reject button click
   * ChatGPT Fix #6: Toast only on USER action (not poll errors!)
   */
  async handleReject(requestId) {
    // Show loading state
    this.setButtonLoading(requestId, 'reject');
    
    try {
      const result = await this.accessClient.rejectPending(requestId);
      
      // SUCCESS TOAST (user action!)
      this.showToast('Request rejected', 'success');
      
      // Refresh list
      await this.refreshPendingList();
      
    } catch (e) {
      // ERROR TOAST (user action!)
      this.showToast('Rejection failed: ' + e.message, 'error');
      console.error('[PendingPanel] Reject failed:', e);
      
    } finally {
      this.clearButtonLoading(requestId, 'reject');
    }
  }

  /**
   * Handle preview button click (show modal with file content)
   */
  async handlePreview(requestId, targetPath) {
    try {
      const data = await this.accessClient.readPreview(targetPath, 50);
      this.showPreviewModal(data.content, requestId, targetPath);
    } catch (e) {
      // ERROR TOAST (user action!)
      this.showToast('Preview failed: ' + e.message, 'error');
      console.error('[PendingPanel] Preview failed:', e);
    }
  }

  /**
   * Handle manual refresh button click
   */
  handleRefresh() {
    console.log('[PendingPanel] Manual refresh triggered');
    this.refreshPendingList();
  }

  /**
   * Set button loading state (disable + change text)
   */
  setButtonLoading(requestId, action) {
    const btn = document.querySelector(`[data-request-id="${requestId}"].${action}-btn`);
    if (!btn) return;
    
    btn.disabled = true;
    btn.textContent = action === 'approve' ? 'Approving...' : 'Rejecting...';
  }

  /**
   * Clear button loading state (enable + restore text)
   */
  clearButtonLoading(requestId, action) {
    const btn = document.querySelector(`[data-request-id="${requestId}"].${action}-btn`);
    if (!btn) return;
    
    btn.disabled = false;
    btn.textContent = action === 'approve' ? 'Approve' : 'Reject';
  }

  /**
   * Show preview modal with file content
   */
  showPreviewModal(content, requestId, targetPath) {
    // Remove existing modal (if any)
    const existing = document.getElementById('preview-modal');
    if (existing) existing.remove();
    
    // Create modal overlay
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
          <button class="preview-approve-btn" data-request-id="${requestId}">Approve</button>
          <button class="preview-reject-btn" data-request-id="${requestId}">Reject</button>
        </div>
      </div>
    `;
    
    // Attach action handlers (bound to this PendingPanel instance)
    const closeBtn = modal.querySelector('.preview-close');
    const approveBtn = modal.querySelector('.preview-approve-btn');
    const rejectBtn = modal.querySelector('.preview-reject-btn');
    
    closeBtn.addEventListener('click', () => modal.remove());
    
    approveBtn.addEventListener('click', () => {
      this.handleApprove(requestId);
      modal.remove();
    });
    
    rejectBtn.addEventListener('click', () => {
      this.handleReject(requestId);
      modal.remove();
    });
    
    // Close on overlay click (click on background)
    modal.addEventListener('click', (e) => {
      if (e.target === modal) {
        modal.remove();
      }
    });
    
    // Add to DOM
    document.body.appendChild(modal);
  }

  /**
   * Show toast notification (auto-remove after 3s)
   */
  showToast(message, type = 'success') {
    // Remove existing toast (prevent spam)
    const existing = document.getElementById('toast');
    if (existing) existing.remove();
    
    const toast = document.createElement('div');
    toast.id = 'toast';
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    
    document.body.appendChild(toast);
    
    // Auto-remove after 3s
    setTimeout(() => {
      toast.remove();
    }, 3000);
  }

  /**
   * Format ISO timestamp to human-readable relative time
   */
  formatTimestamp(isoString) {
    const date = new Date(isoString);
    const now = new Date();
    const diffMs = now - date;
    const diffMins = Math.floor(diffMs / 60000);
    
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins} min ago`;
    if (diffMins < 1440) return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return date.toLocaleDateString();
  }

  /**
   * Humanize operation name (e.g., "write" → "Write File")
   */
  humanizeOperation(operation) {
    const map = {
      'write': 'Write File',
      'write_file': 'Write File',
      'read': 'Read File',
      'read_file': 'Read File',
      'list': 'List Directory',
      'list_directory': 'List Directory',
      'create_directory': 'Create Directory',
      'append': 'Append File'
    };
    return map[operation] || operation;
  }

  /**
   * Escape HTML to prevent XSS (for user-generated content)
   */
  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  /**
   * Render panel content (container structure)
   * @returns {string} HTML content
   */
  render() {
    return `
      <div id="pending-panel">
        <!-- Panel Header -->
        <div class="pending-header">
          <h2>Pending Approvals</h2>
          <button id="pending-refresh" class="header-btn">Refresh</button>
        </div>
        
        <!-- Pending List Container -->
        <div id="pending-list" class="pending-list">
          <div class="empty-pending">
            <p>Loading pending requests...</p>
          </div>
        </div>
      </div>
    `;
  }
}
