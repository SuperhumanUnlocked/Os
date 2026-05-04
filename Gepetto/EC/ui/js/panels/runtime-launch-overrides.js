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
Summary: "Override state management, resolve preview cycle and PUT plumbing for RuntimeLaunch. Mixed into RuntimeLaunchPanel prototype."
DocID: "c3d4e5f6a7b8901203040506070809c3"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS: Override state lives on the panel instance (`this.overrideState`).
// This module reads/writes that state and manages the resolve preview cycle
// plus the PUT path against /router/api/profiles/{profile_id}.
// No direct DOM rendering here — delegates to panel's render/update methods.
//
// BL-051 AP-8 C2:
//  - Canonical override keys (kv_cache_budget, kv_cache_dtype, max_context,
//    worker_context). batch_size retired — no DTO field, no PUT contract.
//  - Identical key list for vllm + tensorrt; runtime-specific spec ids retired.
//  - getOverrideKey is now identity (kept as a no-op for call-site stability;
//    retire in AP-9 cleanup).
//  - User input triggers a single shared debounced action that runs both
//    executeResolvePreview() and executeProfilePut() against the same
//    snapshot. One timer, one rhythm, no PUT/Preview drift.

// Canonical override keys handled by both runtimes. Single list of truth
// used by getApiOverrides, persistOverrides, attachOverrideHandlers,
// updateResolvedUI etc. Order is the on-screen order from the spec.
const CANONICAL_OVERRIDE_KEYS = [
  'kv_cache_budget',
  'kv_cache_dtype',
  'max_context',
  'worker_context',
];

const RuntimeLaunchOverrides = {

  // BL-051 AP-8 C2: identity. Old runtime-specific spec ids
  // (gpu_memory_utilization etc.) retired with the canonical-id migration
  // in runtime_specs.v0.json. Kept as a thin shim for call-site stability;
  // retire in AP-9 alongside the rest of the legacy override surface.
  getOverrideKey(paramId) {
    return paramId;
  },

  // Build API-ready overrides object from current state.
  // Used by handleStart() and the resolve-preview path.
  getApiOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    if (!state) return {};

    const overrides = {};
    for (const k of CANONICAL_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) {
        overrides[k] = state[k];
      }
    }
    return overrides;
  },

  // === Override Event Handlers ===

  attachOverrideHandlers() {
    // BL-051 AP-8 C2: identical canonical id list for both runtimes.
    for (const rt of ['vllm', 'tensorrt']) {
      for (const paramId of CANONICAL_OVERRIDE_KEYS) {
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
    let value;

    if (target.type === 'number') {
      value = target.value !== '' ? parseFloat(target.value) : null;
    } else if (target.type === 'checkbox') {
      value = target.checked;
    } else {
      // SELECT / fallback: dtype is a string, everything else numeric.
      value = target.value !== '' ? target.value : null;
      if (paramId !== 'kv_cache_dtype' && value !== null) {
        value = parseFloat(value);
      }
    }

    console.log(`[RuntimeLaunchPanel] Override changed: ${paramId} =`, value);
    this.overrideState[runtimeId][paramId] = value;
    this.persistOverrides(runtimeId);
    // BL-051 AP-8 C2: shared debounce \u2014 Resolve-Preview and PUT run together.
    this.triggerResolveAndPut(runtimeId, 300);
  },

  handleProfileChange(runtimeId, event) {
    const newValue = event.target.value;
    this.selectedProfiles[runtimeId] = newValue;
    localStorage.setItem(`gepetto.rtl.selected.${runtimeId}`, newValue);
    console.log(`[RuntimeLaunchPanel] Profile selected for ${runtimeId}:`, newValue);

    // Auto-clear removed (Step 5b): user controls chat history via "New Chat" button.

    if (this.overrideState[runtimeId]) {
      this.overrideState[runtimeId].lastResolved = null;
      // Profile switch: refresh preview immediately, no PUT (selecting a
      // profile is not a parameter change).
      this.executeResolvePreview(runtimeId);
    }
  },

  // === Persistence ===

  persistOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    const toSave = {};
    for (const k of CANONICAL_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) toSave[k] = state[k];
    }
    if (Object.keys(toSave).length > 0) {
      localStorage.setItem(`gepetto.rtl.overrides.${runtimeId}`, JSON.stringify(toSave));
    } else {
      localStorage.removeItem(`gepetto.rtl.overrides.${runtimeId}`);
    }
  },

  // === Resolve Preview + PUT (shared debounce) ===

  /**
   * BL-051 AP-8 C2: shared debounced action. One UI change \u2014 one timer \u2014
   * runs both Resolve-Preview and PUT against the same state snapshot.
   * Prevents PUT/Preview drift and the "DB shows X, UI shows Y, reload
   * shows Z"-class of bugs.
   */
  triggerResolveAndPut(runtimeId, debounceMs) {
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
    }
    const fire = () => {
      this.executeResolvePreview(runtimeId);
      this.executeProfilePut(runtimeId);
    };
    if (debounceMs === 0) {
      fire();
    } else {
      this.resolveDebounceTimer = setTimeout(fire, debounceMs);
    }
  },

  // Kept for callers that only want a preview refresh (handleProfileChange,
  // ERROR-state retry loop in pollStatus). Does NOT trigger a PUT.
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

  /**
   * PUT current overrides to /router/api/profiles/{profile_id}.
   * Body carries only fields the user actually set (skips nulls), matching
   * the backend's optional-subset patch contract. Errors are reported as
   * console + UI feedback only \u2014 they do not invalidate the preview.
   */
  async executeProfilePut(runtimeId) {
    if (runtimeId === 'ollama') return; // Ollama has no PUT endpoint.

    const state = this.overrideState[runtimeId];
    const profileId = this.selectedProfiles[runtimeId];
    if (!profileId || !state) return;

    // Build body from canonical keys mapped to backend's *_ui_value names.
    // Only keys with a non-null value are sent (absent = "do not change").
    const body = {};
    if (state.kv_cache_budget !== null && state.kv_cache_budget !== undefined) {
      body.kv_cache_budget_ui_value = state.kv_cache_budget;
    }
    if (state.kv_cache_dtype !== null && state.kv_cache_dtype !== undefined) {
      body.kv_cache_dtype_ui_value = state.kv_cache_dtype;
    }
    if (state.max_context !== null && state.max_context !== undefined) {
      body.max_context_ui_value = state.max_context;
    }
    if (state.worker_context !== null && state.worker_context !== undefined) {
      body.worker_context_ui_value = state.worker_context;
    }
    if (Object.keys(body).length === 0) return; // nothing to send

    try {
      const updated = await this.runtimeClient.updateProfile(profileId, body);
      // Refresh DTO cache entry so renderer reads new bounds without reload.
      const idx = this.profiles.findIndex(p => p.profile_id === profileId);
      if (idx >= 0) {
        this.profiles[idx] = {
          ...updated,
          id: updated.profile_id,
          display: updated.model_display_name || updated.profile_id,
        };
      }
      console.log(`[RuntimeLaunchPanel] PUT ok: ${profileId}`);
    } catch (e) {
      console.warn(`[RuntimeLaunchPanel] PUT failed for ${profileId} (corr=${e.correlationId}):`, e.message, e.detail);
      this.showFeedback(runtimeId, 'error', `Save failed: ${e.message}`);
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

    // BL-051 AP-8 C2: canonical input ids (`${runtimeId}-${canonicalKey}`)
    // are identical for both runtimes. One mapping list, no runtime branch.
    if (resolved) {
      for (const key of CANONICAL_OVERRIDE_KEYS) {
        const input = document.getElementById(`${runtimeId}-${key}`);
        if (!input) continue;

        // User override wins \u2014 don't overwrite the input value.
        const overrideValue = state?.[key];
        if (overrideValue !== null && overrideValue !== undefined) continue;

        const resolvedValue = resolved[key];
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

    // Rebuild SELECT options from ui_schema (heavy-resolve path; AP-9 will
    // retire this in favour of DTO-driven dropdowns).
    const uiSchema = state?.lastResolved?.ui_schema;
    if (uiSchema) {
      for (const key of CANONICAL_OVERRIDE_KEYS) {
        const input = document.getElementById(`${runtimeId}-${key}`);
        if (!input || input.tagName !== 'SELECT') continue;

        const constraint = uiSchema.constraints?.[key];
        if (!constraint?.allowed) continue;

        const currentVal = state?.[key] ?? resolved?.[key] ?? input.value;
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
      const wasOpen = existingEffective.open;
      existingEffective.outerHTML = newEffectiveHtml;

      const newEl = document.getElementById(`effective-launch-${runtimeId}`);
      if (newEl) {
        newEl.open = wasOpen;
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
