/*
---
Header_Standard: "V1.4"
Title: "Service Hub"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ServiceHub"
FilePath: "Gepetto/EC/ui/js/service-hub.js"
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
// NO routing, NO event bus, exactly ONE snapshot store, at the hub, backend-fed (BL-073)

class ServiceHub {
  constructor() {
    this.panelsById = new Map();
    this._panelElements = new Map(); // DOM cache prevents state loss on tab switch
    this.activePanelId = null;
    
    // DOM containers (must exist in HTML)
    this.tabsContainer = null;
    this.contentContainer = null;
  }

  // Call after DOM ready.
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
    
    const required = ['init', 'activate', 'deactivate', 'render'];
    for (const method of required) {
      if (typeof panel[method] !== 'function') {
        console.error(`[ServiceHub] Panel ${panel.id} missing method: ${method}`);
        return;
      }
    }
    
    this.panelsById.set(panel.id, panel);
    
    panel.init();
    
    console.log(`[ServiceHub] Registered panel: ${panel.id}`);
    
    this._renderTabs();
  }

  // Returns the panel, or null if the id is unknown.
  getPanel(panelId) {
    return this.panelsById.get(panelId) || null;
  }

  switchToPanel(panelId) {
    const panel = this.panelsById.get(panelId);
    
    if (!panel) {
      console.warn(`[ServiceHub] Panel not found: ${panelId}`);
      return;
    }
    
    // Deactivate current panel and hide its content (hide, don't destroy)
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
    
    this.activePanelId = panelId;
    // Persist for boot restore (F-B); best-effort, never fatal.
    try { localStorage.setItem('gepetto.ui.activePanel', panelId); } catch (e) { /* ignore */ }

    // Get or create panel element (cache on first render)
    let panelEl = this._panelElements.get(panelId);
    
    if (!panelEl) {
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
      panelEl.style.display = '';
    }
    
    panel.activate();
    
    this._updateTabHighlight();
    
    console.log(`[ServiceHub] Switched to panel: ${panelId}`);
  }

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
