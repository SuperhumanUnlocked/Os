/*
---
Header_Standard: "V1.4"
Title: "Service Hub"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ServiceHub"
FilePath: "Gepetto/System/ui/js/service-hub.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Minimal panel management hub. Handles panel registration, tab rendering, panel switching lifecycle."
DocID: "c9d0e1f2a3b4567809101112131415c9"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// NO routing, NO event bus, NO state store beyond panels

class ServiceHub {
  constructor() {
    this.panelsById = new Map();
    this._panelElements = new Map(); // BL-009: DOM cache prevents state loss on tab switch
    this.activePanelId = null;
    
    // DOM containers (must exist in HTML)
    this.tabsContainer = null;
    this.contentContainer = null;
  }

  /**
   * Initialize hub (call after DOM ready)
   * @param {string} tabsContainerId - ID of tabs container element
   * @param {string} contentContainerId - ID of content container element
   */
  init(tabsContainerId, contentContainerId) {
    this.tabsContainer = document.getElementById(tabsContainerId);
    this.contentContainer = document.getElementById(contentContainerId);
    
    if (!this.tabsContainer || !this.contentContainer) {
      console.error('[ServiceHub] Required containers not found in DOM');
      return;
    }
    
    console.log('[ServiceHub] Initialized with containers:', tabsContainerId, contentContainerId);
  }

  /**
   * Register a panel
   * @param {object} panel - Panel object with {id, title, init(), activate(), deactivate(), render()}
   */
  registerPanel(panel) {
    if (!panel.id || !panel.title) {
      console.error('[ServiceHub] Panel missing required fields (id, title)');
      return;
    }
    
    // Validate panel interface
    const required = ['init', 'activate', 'deactivate', 'render'];
    for (const method of required) {
      if (typeof panel[method] !== 'function') {
        console.error(`[ServiceHub] Panel ${panel.id} missing method: ${method}`);
        return;
      }
    }
    
    this.panelsById.set(panel.id, panel);
    
    // Call init once
    panel.init();
    
    console.log(`[ServiceHub] Registered panel: ${panel.id}`);
    
    // Re-render tabs
    this._renderTabs();
  }

  /**
   * Get panel by ID (safe public API)
   * @param {string} panelId - Panel ID
   * @returns {object|null} Panel object or null if not found
   */
  getPanel(panelId) {
    return this.panelsById.get(panelId) || null;
  }

  /**
   * Switch to a different panel
   * @param {string} panelId - Panel ID to switch to
   */
  switchToPanel(panelId) {
    const panel = this.panelsById.get(panelId);
    
    if (!panel) {
      console.warn(`[ServiceHub] Panel not found: ${panelId}`);
      return;
    }
    
    // Deactivate current panel and hide its content (BL-009: hide, don't destroy)
    if (this.activePanelId && this.activePanelId !== panelId) {
      const currentPanel = this.panelsById.get(this.activePanelId);
      if (currentPanel) {
        currentPanel.deactivate();
      }
      const currentEl = this._panelElements.get(this.activePanelId);
      if (currentEl) {
        currentEl.style.display = 'none';
      }
    }
    
    // Update active panel
    this.activePanelId = panelId;
    
    // Get or create panel element (BL-009: cache on first render)
    let panelEl = this._panelElements.get(panelId);
    
    if (!panelEl) {
      // First render: create wrapper, render content, cache
      panelEl = document.createElement('div');
      panelEl.className = 'panel-wrapper';
      panelEl.dataset.panelId = panelId;
      
      const content = panel.render();
      if (typeof content === 'string') {
        panelEl.innerHTML = content;
      } else if (content instanceof HTMLElement) {
        panelEl.appendChild(content);
      }
      
      this.contentContainer.appendChild(panelEl);
      this._panelElements.set(panelId, panelEl);
    } else {
      // Show cached content
      panelEl.style.display = '';
    }
    
    // Activate panel (after DOM is ready)
    panel.activate();
    
    // Update tab highlighting
    this._updateTabHighlight();
    
    console.log(`[ServiceHub] Switched to panel: ${panelId}`);
  }

  /**
   * Render tabs into container
   * @private
   */
  _renderTabs() {
    if (!this.tabsContainer) return;
    
    this.tabsContainer.innerHTML = '';
    
    for (const [panelId, panel] of this.panelsById) {
      const tab = document.createElement('button');
      tab.className = 'service-tab';
      tab.textContent = panel.title;
      tab.dataset.panelId = panelId;
      
      tab.addEventListener('click', () => {
        this.switchToPanel(panelId);
      });
      
      this.tabsContainer.appendChild(tab);
    }
  }

  /**
   * Update tab highlighting (mark active tab)
   * @private
   */
  _updateTabHighlight() {
    if (!this.tabsContainer) return;
    
    const tabs = this.tabsContainer.querySelectorAll('.service-tab');
    tabs.forEach(tab => {
      if (tab.dataset.panelId === this.activePanelId) {
        tab.classList.add('active');
      } else {
        tab.classList.remove('active');
      }
    });
  }
}
