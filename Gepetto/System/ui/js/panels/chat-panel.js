/*
---
Header_Standard: "V1.4"
Title: "Chat Panel"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatPanel"
FilePath: "Gepetto/System/ui/js/panels/chat-panel.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Chat panel orchestrator with segment switch. Owns storage, delegates rendering to OllamaView and HeavyView."
DocID: "a7b8c9d0e1f2345607080910111213a7"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.ChatOllamaView"
  - "Gepetto.UI.ChatHeavyView"
DependsOn: []
---
*/
// ARCHITECTURE:
// - ChatPanel is ServiceHub entry point (lifecycle owner)
// - Delegates rendering to ChatOllamaView and ChatHeavyView
// - Manages storage (separate keys per segment, 200 msg cap each)
//
// GUARDRAILS:
// - Views don't access storage directly
// - Segment switch persisted immediately
// - Migration only if target key doesn't exist
// - 200 message cap per segment (enforced on save)

// Storage Constants
const OLLAMA_STORAGE_KEY = 'gepetto.chat.ollama';
const HEAVY_STORAGE_KEY = 'gepetto.chat.heavy';
const SEGMENT_STORAGE_KEY = 'gepetto.chat.segment';
const LEGACY_STORAGE_KEY = 'gepetto.chat.messages';  // Pre-2.9.2.2
const MAX_MESSAGES = 200;

class ChatPanel {
  constructor() {
    this.id = 'chat';
    this.title = 'Chat';
    
    // Active segment
    this.activeSegment = 'ollama';  // 'ollama' | 'heavy'
    
    // Segment states (NOT the views, just data)
    this.ollamaState = { messages: [], model: null };
    this.heavyState = { messages: [], profile: null };
    
    // Views (instantiated in init)
    this.ollamaView = null;
    this.heavyView = null;
    
    // Bound handlers
    this.boundSegmentClickHandler = null;
  }

  // ==========================================================================
  // ServiceHub Lifecycle
  // ==========================================================================

  /**
   * Initialize panel (called once on registration)
   * Load state, create views, migrate if needed
   */
  init() {
    // Load segment preference
    this.activeSegment = localStorage.getItem(SEGMENT_STORAGE_KEY) || 'ollama';
    
    // One-time migration
    this.migrateFromLegacy();
    
    // Load segment states
    this.loadOllamaState();
    this.loadHeavyState();
    
    // Create views
    this.ollamaView = new ChatOllamaView(this);
    this.heavyView = new ChatHeavyView(this);
    
    // Init views (state only, no DOM)
    this.ollamaView.init();
    this.heavyView.init();
  }

  /**
   * Activate panel (called when panel becomes visible)
   * Bind segment switch, activate current view
   */
  activate() {
    // Bind segment switch
    this.boundSegmentClickHandler = this.handleSegmentClick.bind(this);
    const switchContainer = document.getElementById('chat-segment-switch');
    if (switchContainer) {
      switchContainer.addEventListener('click', this.boundSegmentClickHandler);
    }
    
    // Update segment button states
    this.updateSegmentButtons();
    
    // Activate current view only
    if (this.activeSegment === 'ollama') {
      this.showOllamaView();
      this.ollamaView.activate();
    } else {
      this.showHeavyView();
      this.heavyView.activate();
    }
  }

  /**
   * Deactivate panel (called when switching away)
   * Deactivate both views, unbind handlers
   */
  deactivate() {
    // Deactivate both views (safe - they handle null state)
    this.ollamaView.deactivate();
    this.heavyView.deactivate();
    
    // Unbind segment switch
    const switchContainer = document.getElementById('chat-segment-switch');
    if (switchContainer && this.boundSegmentClickHandler) {
      switchContainer.removeEventListener('click', this.boundSegmentClickHandler);
    }
    this.boundSegmentClickHandler = null;
  }

  /**
   * Render panel HTML
   * @returns {string} HTML content
   */
  render() {
    return `
      <div id="chat-panel">
        <!-- Segment Switch -->
        <div id="chat-segment-switch" class="segment-switch">
          <button class="segment-btn ${this.activeSegment === 'ollama' ? 'active' : ''}" 
                  data-segment="ollama">Ollama</button>
          <button class="segment-btn ${this.activeSegment === 'heavy' ? 'active' : ''}" 
                  data-segment="heavy" title="vLLM, TensorRT-LLM on DGX Spark">Spark Runtimes</button>
        </div>
        
        <!-- View Containers -->
        <div id="chat-ollama-container" class="view-container" style="display: ${this.activeSegment === 'ollama' ? 'block' : 'none'}">
          ${this.ollamaView.render()}
        </div>
        <div id="chat-heavy-container" class="view-container" style="display: ${this.activeSegment === 'heavy' ? 'block' : 'none'}">
          ${this.heavyView.render()}
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // Segment Switch
  // ==========================================================================

  /**
   * Handle click on segment switch container (event delegation)
   * @param {Event} event - Click event
   */
  handleSegmentClick(event) {
    const btn = event.target.closest('.segment-btn');
    if (!btn) return;
    
    const segment = btn.dataset.segment;
    if (segment && segment !== this.activeSegment) {
      this.switchSegment(segment);
    }
  }

  /**
   * Switch to different segment
   * @param {string} segment - 'ollama' | 'heavy'
   */
  switchSegment(segment) {
    if (segment === this.activeSegment) return;
    
    // Deactivate current view
    if (this.activeSegment === 'ollama') {
      this.ollamaView.deactivate();
      this.hideOllamaView();
    } else {
      this.heavyView.deactivate();
      this.hideHeavyView();
    }
    
    // Update state
    this.activeSegment = segment;
    localStorage.setItem(SEGMENT_STORAGE_KEY, segment);
    
    // Activate new view
    if (segment === 'ollama') {
      this.showOllamaView();
      this.ollamaView.activate();
    } else {
      this.showHeavyView();
      this.heavyView.activate();
    }
    
    // Update buttons
    this.updateSegmentButtons();
  }

  /**
   * Update segment button active states
   */
  updateSegmentButtons() {
    const buttons = document.querySelectorAll('#chat-segment-switch .segment-btn');
    buttons.forEach(btn => {
      if (btn.dataset.segment === this.activeSegment) {
        btn.classList.add('active');
      } else {
        btn.classList.remove('active');
      }
    });
  }

  /**
   * Show Ollama view container
   */
  showOllamaView() {
    const container = document.getElementById('chat-ollama-container');
    if (container) container.style.display = 'block';
  }

  /**
   * Hide Ollama view container
   */
  hideOllamaView() {
    const container = document.getElementById('chat-ollama-container');
    if (container) container.style.display = 'none';
  }

  /**
   * Show Heavy view container
   */
  showHeavyView() {
    const container = document.getElementById('chat-heavy-container');
    if (container) container.style.display = 'block';
  }

  /**
   * Hide Heavy view container
   */
  hideHeavyView() {
    const container = document.getElementById('chat-heavy-container');
    if (container) container.style.display = 'none';
  }

  // ==========================================================================
  // State Getters (for Views)
  // ==========================================================================

  /**
   * Get Ollama state
   * @returns {object} { messages, model }
   */
  getOllamaState() {
    return this.ollamaState;
  }

  /**
   * Get Heavy state
   * @returns {object} { messages, profile }
   */
  getHeavyState() {
    return this.heavyState;
  }

  // ==========================================================================
  // State Setters (for Views)
  // ==========================================================================

  /**
   * Set Ollama model selection
   * @param {string} modelId - Model ID
   */
  setOllamaModel(modelId) {
    this.ollamaState.model = modelId;
    this.saveOllamaState();
  }

  /**
   * Set Heavy profile selection
   * @param {string} profileId - Profile ID
   */
  setHeavyProfile(profileId) {
    this.heavyState.profile = profileId;
    this.saveHeavyState();
  }

  /**
   * Add message to Ollama chat
   * @param {string} role - 'user' | 'assistant'
   * @param {string} content - Message content
   * @param {object} telemetry - Optional telemetry { time, tokens, engine }
   */
  addOllamaMessage(role, content, telemetry = null) {
    const msg = { role, content, timestamp: Date.now() };
    if (telemetry) msg.telemetry = telemetry;
    
    this.ollamaState.messages.push(msg);
    this.saveOllamaState();
  }

  /**
   * Add message to Heavy chat
   * @param {string} role - 'user' | 'assistant'
   * @param {string} content - Message content
   * @param {object} telemetry - Optional telemetry { time, tokens, engine }
   */
  addHeavyMessage(role, content, telemetry = null) {
    const msg = { role, content, timestamp: Date.now() };
    if (telemetry) msg.telemetry = telemetry;
    
    this.heavyState.messages.push(msg);
    this.saveHeavyState();
  }

  // ==========================================================================
  // Clear Chat (for Views)
  // ==========================================================================

  /**
   * Clear Ollama chat history
   */
  clearOllamaChat() {
    this.ollamaState.messages = [];
    this.saveOllamaState();
    
    // Re-render if active
    if (this.activeSegment === 'ollama') {
      this.ollamaView.renderMessages();
    }
  }

  /**
   * Clear Heavy chat history
   */
  clearHeavyChat() {
    this.heavyState.messages = [];
    this.saveHeavyState();
    
    // Re-render if active
    if (this.activeSegment === 'heavy') {
      this.heavyView.renderMessages();
    }
  }

  // ==========================================================================
  // Storage: Ollama
  // ==========================================================================

  /**
   * Load Ollama state from localStorage
   */
  loadOllamaState() {
    try {
      const raw = localStorage.getItem(OLLAMA_STORAGE_KEY);
      if (!raw) return;
      
      const data = JSON.parse(raw);
      this.ollamaState = {
        messages: data.messages || [],
        model: data.model || null
      };
      
      // Enforce cap
      if (this.ollamaState.messages.length > MAX_MESSAGES) {
        this.ollamaState.messages = this.ollamaState.messages.slice(-MAX_MESSAGES);
      }
    } catch (e) {
      console.warn('[ChatPanel] Failed to load Ollama state:', e);
      localStorage.removeItem(OLLAMA_STORAGE_KEY);
      this.ollamaState = { messages: [], model: null };
    }
  }

  /**
   * Save Ollama state to localStorage
   */
  saveOllamaState() {
    try {
      // Enforce cap before saving
      if (this.ollamaState.messages.length > MAX_MESSAGES) {
        this.ollamaState.messages = this.ollamaState.messages.slice(-MAX_MESSAGES);
      }
      
      localStorage.setItem(OLLAMA_STORAGE_KEY, JSON.stringify({
        messages: this.ollamaState.messages,
        model: this.ollamaState.model,
        timestamp: Date.now()
      }));
    } catch (e) {
      if (e.name === 'QuotaExceededError') {
        // Trim and retry once
        console.warn('[ChatPanel] Ollama storage quota exceeded, trimming');
        this.ollamaState.messages = this.ollamaState.messages.slice(-Math.max(0, MAX_MESSAGES - 50));
        try {
          localStorage.setItem(OLLAMA_STORAGE_KEY, JSON.stringify({
            messages: this.ollamaState.messages,
            model: this.ollamaState.model,
            timestamp: Date.now()
          }));
        } catch (e2) {
          console.warn('[ChatPanel] Ollama storage failed after trim:', e2);
          localStorage.removeItem(OLLAMA_STORAGE_KEY);
        }
      }
    }
  }

  // ==========================================================================
  // Storage: Heavy
  // ==========================================================================

  /**
   * Load Heavy state from localStorage
   */
  loadHeavyState() {
    try {
      const raw = localStorage.getItem(HEAVY_STORAGE_KEY);
      if (!raw) return;
      
      const data = JSON.parse(raw);
      this.heavyState = {
        messages: data.messages || [],
        profile: data.profile || null
      };
      
      // Enforce cap
      if (this.heavyState.messages.length > MAX_MESSAGES) {
        this.heavyState.messages = this.heavyState.messages.slice(-MAX_MESSAGES);
      }
    } catch (e) {
      console.warn('[ChatPanel] Failed to load Heavy state:', e);
      localStorage.removeItem(HEAVY_STORAGE_KEY);
      this.heavyState = { messages: [], profile: null };
    }
  }

  /**
   * Save Heavy state to localStorage
   */
  saveHeavyState() {
    try {
      // Enforce cap before saving
      if (this.heavyState.messages.length > MAX_MESSAGES) {
        this.heavyState.messages = this.heavyState.messages.slice(-MAX_MESSAGES);
      }
      
      localStorage.setItem(HEAVY_STORAGE_KEY, JSON.stringify({
        messages: this.heavyState.messages,
        profile: this.heavyState.profile,
        timestamp: Date.now()
      }));
    } catch (e) {
      if (e.name === 'QuotaExceededError') {
        // Trim and retry once
        console.warn('[ChatPanel] Heavy storage quota exceeded, trimming');
        this.heavyState.messages = this.heavyState.messages.slice(-Math.max(0, MAX_MESSAGES - 50));
        try {
          localStorage.setItem(HEAVY_STORAGE_KEY, JSON.stringify({
            messages: this.heavyState.messages,
            profile: this.heavyState.profile,
            timestamp: Date.now()
          }));
        } catch (e2) {
          console.warn('[ChatPanel] Heavy storage failed after trim:', e2);
          localStorage.removeItem(HEAVY_STORAGE_KEY);
        }
      }
    }
  }

  // ==========================================================================
  // Migration
  // ==========================================================================

  /**
   * One-time migration from legacy storage key
   * Only runs if:
   * - Legacy key exists
   * - Ollama key does NOT exist (don't overwrite)
   */
  migrateFromLegacy() {
    // Check if migration needed
    const hasLegacy = localStorage.getItem(LEGACY_STORAGE_KEY) !== null;
    const hasOllama = localStorage.getItem(OLLAMA_STORAGE_KEY) !== null;
    
    if (!hasLegacy || hasOllama) {
      return;  // Nothing to migrate or already migrated
    }
    
    console.log('[ChatPanel] Migrating from legacy storage key...');
    
    try {
      const raw = localStorage.getItem(LEGACY_STORAGE_KEY);
      const data = JSON.parse(raw);
      
      // Legacy format: { messages: [...], selectedEngineId: '...' }
      const migratedState = {
        messages: data.messages || [],
        model: data.selectedEngineId || null,
        timestamp: Date.now()
      };
      
      // Enforce cap
      if (migratedState.messages.length > MAX_MESSAGES) {
        migratedState.messages = migratedState.messages.slice(-MAX_MESSAGES);
      }
      
      // Save to new key
      localStorage.setItem(OLLAMA_STORAGE_KEY, JSON.stringify(migratedState));
      
      // Remove legacy key (clean up)
      localStorage.removeItem(LEGACY_STORAGE_KEY);
      
      console.log(`[ChatPanel] Migration complete: ${migratedState.messages.length} messages`);
    } catch (e) {
      console.warn('[ChatPanel] Migration failed:', e);
      // Don't remove legacy key on failure - user can manually fix
    }
  }
}
