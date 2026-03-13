/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Overrides"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchOverrides"
FilePath: "Gepetto/System/ui/js/panels/runtime-launch-overrides.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Override state management and resolve preview cycle for RuntimeLaunch. Mixed into RuntimeLaunchPanel prototype."
DocID: "c3d4e5f6a7b8901203040506070809c3"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS: Override state lives on the panel instance (`this.overrideState`).
// This module reads/writes that state and manages the resolve preview cycle.
// No direct DOM rendering here — delegates to panel's render/update methods.

const RuntimeLaunchOverrides = {

  // Map UI param IDs to internal override keys
  getOverrideKey(paramId) {
    const mapping = {
      'gpu_memory_utilization': 'kv_cache_budget',
      'kv_cache_dtype': 'kv_cache_dtype',
      'max_model_len': 'max_context',
      'free_gpu_memory_fraction': 'kv_cache_budget',
      'max_seq_len': 'max_context',
      'max_batch_size': 'batch_size'
    };
    return mapping[paramId] || paramId;
  },

  // Build API-ready overrides object from current state
  getApiOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    if (!state) return {};

    const overrides = {};
    if (state.kv_cache_budget !== null) overrides.kv_cache_budget = state.kv_cache_budget;
    if (state.max_context !== null) overrides.max_context = state.max_context;

    if (runtimeId === 'vllm') {
      if (state.kv_cache_dtype !== null) overrides.kv_cache_dtype = state.kv_cache_dtype;
    } else if (runtimeId === 'tensorrt') {
      if (state.batch_size !== null) overrides.batch_size = state.batch_size;
    }
    return overrides;
  },

  // === Override Event Handlers ===

  attachOverrideHandlers() {
    const runtimeParams = {
      vllm: ['gpu_memory_utilization', 'kv_cache_dtype', 'max_model_len'],
      tensorrt: ['free_gpu_memory_fraction', 'max_seq_len', 'max_batch_size']
    };

    for (const [rt, paramIds] of Object.entries(runtimeParams)) {
      for (const paramId of paramIds) {
        const input = document.getElementById(`${rt}-${paramId}`);
        if (input && !input.disabled) {
          const handlerKey = `${rt}-${paramId}`;
          const handler = (e) => this.handleLowLevelChange(rt, paramId, e.target);
          this.boundLowLevelHandlers[handlerKey] = handler;

          const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
          input.addEventListener(eventType, handler);
        }
      }
    }
  },

  removeOverrideHandlers() {
    for (const [handlerKey, handler] of Object.entries(this.boundLowLevelHandlers)) {
      const input = document.getElementById(handlerKey);
      if (input && handler) {
        const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
        input.removeEventListener(eventType, handler);
      }
    }
    this.boundLowLevelHandlers = {};
  },

  handleLowLevelChange(runtimeId, paramId, target) {
    const overrideKey = this.getOverrideKey(paramId);
    let value;

    if (target.type === 'number') {
      value = target.value ? parseFloat(target.value) : null;
    } else if (target.type === 'checkbox') {
      value = target.checked;
    } else {
      value = target.value || null;
      if (['max_context', 'kv_cache_budget', 'batch_size'].includes(overrideKey) && value !== null) {
        value = parseFloat(value);
      }
    }

    console.log(`[RuntimeLaunchPanel] Low-level param changed: ${paramId} (${overrideKey}) =`, value);
    this.overrideState[runtimeId][overrideKey] = value;
    this.persistOverrides(runtimeId);
    this.triggerResolvePreview(runtimeId, 300);
  },

  handleProfileChange(runtimeId, event) {
    const newValue = event.target.value;
    const previousValue = this.selectedProfiles[runtimeId];
    this.selectedProfiles[runtimeId] = newValue;
    localStorage.setItem(`gepetto.rtl.selected.${runtimeId}`, newValue);
    console.log(`[RuntimeLaunchPanel] Profile selected for ${runtimeId}:`, newValue);

    // Clear heavy chat on profile switch
    if (previousValue && previousValue !== newValue) {
      const chatPanel = window.serviceHub?.getPanel?.('chat');
      if (chatPanel && typeof chatPanel.clearHeavyChat === 'function') {
        chatPanel.clearHeavyChat();
        console.log(`[RuntimeLaunchPanel] Cleared Heavy chat — profile switch to ${newValue}`);
      }
    }

    if (this.overrideState[runtimeId]) {
      this.overrideState[runtimeId].lastResolved = null;
      this.executeResolvePreview(runtimeId);
    }
  },

  // === Persistence ===

  persistOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    const toSave = {};
    const keys = runtimeId === 'vllm'
      ? ['kv_cache_budget', 'kv_cache_dtype', 'max_context']
      : ['kv_cache_budget', 'max_context', 'batch_size'];
    for (const k of keys) {
      if (state[k] !== null && state[k] !== undefined) toSave[k] = state[k];
    }
    if (Object.keys(toSave).length > 0) {
      localStorage.setItem(`gepetto.rtl.overrides.${runtimeId}`, JSON.stringify(toSave));
    } else {
      localStorage.removeItem(`gepetto.rtl.overrides.${runtimeId}`);
    }
  },

  // === Resolve Preview Cycle ===

  triggerResolvePreview(runtimeId, debounceMs) {
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
    }

    if (debounceMs === 0) {
      this.executeResolvePreview(runtimeId);
    } else {
      this.resolveDebounceTimer = setTimeout(() => {
        this.executeResolvePreview(runtimeId);
      }, debounceMs);
    }
  },

  async executeResolvePreview(runtimeId) {
    const state = this.overrideState[runtimeId];
    const profileId = this.selectedProfiles[runtimeId];

    if (!profileId) {
      console.log(`[RuntimeLaunchPanel] No profile selected for ${runtimeId}, skipping preview`);
      return;
    }

    state.resolving = true;
    this.updateResolvingUI(runtimeId, true);

    try {
      const overrides = this.getApiOverrides(runtimeId);
      console.log(`[RuntimeLaunchPanel] Resolve preview: profile=${profileId}, overrides=`, overrides);

      const result = await this.heavyClient.resolvePreview(profileId, overrides);
      state.lastResolved = result;

      if (result.ui_schema) {
        state.cachedUiSchema = result.ui_schema;
      }

      console.log(`[RuntimeLaunchPanel] Resolve result:`, result);
      this.updateResolvedUI(runtimeId);

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Resolve preview failed:`, e);
      this.showFeedback(runtimeId, 'error', `Preview failed: ${e.message}`);
    } finally {
      state.resolving = false;
      this.updateResolvingUI(runtimeId, false);
    }
  },

  // === UI Updates after Resolve ===

  updateResolvingUI(runtimeId, isResolving) {
    const group = document.getElementById(`param-group-${runtimeId}`);
    if (group) {
      group.classList.toggle('resolving', isResolving);
    }
  },

  updateResolvedUI(runtimeId) {
    const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
    if (!card) return;

    const runtime = this.specs.runtimes.find(r => r.id === runtimeId);
    if (!runtime) return;

    const state = this.overrideState[runtimeId];
    const resolved = state?.lastResolved?.effective_launch?.preview?.effective;

    // Update input fields with resolved values (only if no user override)
    if (resolved) {
      const paramMappings = runtimeId === 'tensorrt' ? [
        { inputId: `${runtimeId}-free_gpu_memory_fraction`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-max_seq_len`, key: 'max_context' },
        { inputId: `${runtimeId}-max_batch_size`, key: 'batch_size' }
      ] : [
        { inputId: `${runtimeId}-gpu_memory_utilization`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-kv_cache_dtype`, key: 'kv_cache_dtype' },
        { inputId: `${runtimeId}-max_model_len`, key: 'max_context' }
      ];

      for (const mapping of paramMappings) {
        const input = document.getElementById(mapping.inputId);
        if (!input) continue;

        const overrideValue = state?.[mapping.key];
        if (overrideValue !== null && overrideValue !== undefined) continue;

        const resolvedValue = resolved[mapping.key];
        if (resolvedValue !== undefined) {
          if (input.tagName === 'SELECT') {
            input.value = resolvedValue;
          } else if (input.type === 'checkbox') {
            input.checked = !!resolvedValue;
          } else {
            input.value = resolvedValue;
          }
        }
      }
    }

    // Rebuild dropdown options from ui_schema
    const uiSchema = state?.lastResolved?.ui_schema;
    if (uiSchema) {
      const dropdownMappings = runtimeId === 'tensorrt' ? [
        { inputId: `${runtimeId}-free_gpu_memory_fraction`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-max_seq_len`, key: 'max_context' },
        { inputId: `${runtimeId}-max_batch_size`, key: 'batch_size' }
      ] : [
        { inputId: `${runtimeId}-gpu_memory_utilization`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-kv_cache_dtype`, key: 'kv_cache_dtype' },
        { inputId: `${runtimeId}-max_model_len`, key: 'max_context' }
      ];

      for (const mapping of dropdownMappings) {
        const input = document.getElementById(mapping.inputId);
        if (!input || input.tagName !== 'SELECT') continue;

        const constraint = uiSchema.constraints?.[mapping.key];
        if (!constraint?.allowed) continue;

        const currentVal = state?.[mapping.key] ?? resolved?.[mapping.key] ?? input.value;
        input.innerHTML = constraint.allowed.map(o =>
          `<option value="${o}" ${String(o) === String(currentVal) ? 'selected' : ''}>${o}</option>`
        ).join('');
      }
    }

    // Update warnings
    const existingWarnings = card.querySelector('.warnings-container');
    const newWarningsHtml = this.renderWarnings(runtimeId);

    if (existingWarnings) {
      if (newWarningsHtml) {
        existingWarnings.outerHTML = newWarningsHtml;
      } else {
        existingWarnings.remove();
      }
    } else if (newWarningsHtml) {
      const paramGroup = card.querySelector('.param-group');
      if (paramGroup) {
        paramGroup.insertAdjacentHTML('afterend', newWarningsHtml);
      }
    }

    // Update effective launch (preserve open/closed state + re-bind handler)
    const existingEffective = card.querySelector('.effective-launch');
    const newEffectiveHtml = this.renderEffectiveLaunch(runtime);
    if (existingEffective) {
      // Preserve current open state before DOM replacement
      const wasOpen = existingEffective.open;
      existingEffective.outerHTML = newEffectiveHtml;

      // Re-attach toggle handler on new element
      const newEl = document.getElementById(`effective-launch-${runtimeId}`);
      if (newEl) {
        newEl.open = wasOpen;
        // Remove old handler entry, bind fresh
        const handlerKey = `el-${runtimeId}`;
        if (this.boundCollapseHandlers?.[handlerKey]) {
          delete this.boundCollapseHandlers[handlerKey];
        }
        const elHandler = () => {
          localStorage.setItem(`gepetto.rtl.effectivelaunch.${runtimeId}`, newEl.open ? 'open' : 'closed');
        };
        newEl.addEventListener('toggle', elHandler);
        if (!this.boundCollapseHandlers) this.boundCollapseHandlers = {};
        this.boundCollapseHandlers[handlerKey] = { el: newEl, handler: elHandler };
      }
    }
  }
};
