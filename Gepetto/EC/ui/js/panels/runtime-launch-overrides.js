/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Overrides"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchOverrides"
FilePath: "Gepetto/EC/ui/js/panels/runtime-launch-overrides.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Per-slot override state management, resolve preview cycle and PUT plumbing for RuntimeLaunch. Mixed into RuntimeLaunchPanel prototype."
DocID: "c3d4e5f6a7b8901203040506070809c3"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS: Override state lives on the panel instance
// (`this.overrideState[slot][runtime]`). This module reads/writes that
// state and manages the resolve preview cycle plus the PUT path against
// /router/api/profiles/{profile_id}. No direct DOM rendering — delegates
// to panel's render/update methods.
//
// Per-slot restructure: all public methods take `slot` as the first
// argument. DOM ids carry a `${slot}-` prefix. LocalStorage keys carry
// `${slot}.` segments.
//
//  - Canonical override keys (kv_cache_budget, kv_cache_dtype, max_context,
//    worker_context). batch_size retired — no DTO field, no PUT contract.
//  - Identical key list for vllm + tensorrt; runtime-specific spec ids retired.
//  - User input triggers a single shared debounced action that runs both
//    executeResolvePreview() and executeProfilePut() against the same
//    snapshot. One timer, one rhythm, no PUT/Preview drift.

// Canonical override keys handled by both runtimes for the
// /heavy/load and /heavy/resolve-preview backend contract.
// `worker_context` is intentionally absent here: backend rejects it as
// an override (it's a DB-persisted profile property, mutated via
// PUT /api/profiles/{id}, not a container-start argument). A separate
// list `PERSISTABLE_OVERRIDE_KEYS` carries the four-key set that the
// PUT path uses, so worker_context still round-trips through PUT/DTO.
const CANONICAL_OVERRIDE_KEYS = [
  'kv_cache_budget',
  'kv_cache_dtype',
  'max_context',
];

// Keys that map to PUT /api/profiles/{id} body fields. Includes
// worker_context (worker_context_ui_value is a real DB column).
const PERSISTABLE_OVERRIDE_KEYS = [
  'kv_cache_budget',
  'kv_cache_dtype',
  'max_context',
  'worker_context',
];

const RuntimeLaunchOverrides = {

  /**
   * Build API-ready overrides object from current state for one slot+runtime.
   * Used by handleStart() and the resolve-preview path.
   */
  getApiOverrides(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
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

  /**
   * Attach input/change listeners for the canonical override params on
   * each slot+runtime that has an overrideState bucket. DOM ids follow
   * `${slot}-${runtimeId}-${paramId}`.
   */
  attachOverrideHandlers() {
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        for (const paramId of PERSISTABLE_OVERRIDE_KEYS) {
          const inputId = `${slot}-${rt}-${paramId}`;
          const input = document.getElementById(inputId);
          if (input && !input.disabled) {
            const handler = (e) => this.handleLowLevelChange(slot, rt, paramId, e.target);
            this.boundLowLevelHandlers[inputId] = handler;

            const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
            input.addEventListener(eventType, handler);
          }
        }
      }
    }
  },

  removeOverrideHandlers() {
    for (const [inputId, handler] of Object.entries(this.boundLowLevelHandlers)) {
      const input = document.getElementById(inputId);
      if (input && handler) {
        const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
        input.removeEventListener(eventType, handler);
      }
    }
    this.boundLowLevelHandlers = {};
  },

  handleLowLevelChange(slot, runtimeId, paramId, target) {
    let value;

    if (target.type === 'number') {
      value = target.value !== '' ? parseFloat(target.value) : null;
    } else if (target.type === 'checkbox') {
      value = target.checked;
    } else {
      value = target.value !== '' ? target.value : null;
      if (paramId !== 'kv_cache_dtype' && value !== null) {
        value = parseFloat(value);
      }
    }

    console.log(`[RuntimeLaunchPanel] Override changed: ${slot}/${runtimeId}/${paramId} =`, value);
    this.overrideState[slot][runtimeId][paramId] = value;
    this.persistOverrides(slot, runtimeId);
    this.triggerResolveAndPut(slot, runtimeId, 300);
  },

  handleProfileChange(slot, runtimeId, event) {
    const newValue = event.target.value;
    this.selectedProfiles[slot][runtimeId] = newValue;
    localStorage.setItem(`gepetto.rtl.${slot}.selected.${runtimeId}`, newValue);
    console.log(`[RuntimeLaunchPanel] Profile selected for ${slot}/${runtimeId}:`, newValue);

    if (this.overrideState[slot]?.[runtimeId]) {
      this.overrideState[slot][runtimeId].lastResolved = null;
      this.executeResolvePreview(slot, runtimeId);
    }
  },

  // === Persistence ===

  persistOverrides(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    if (!state) return;
    const toSave = {};
    for (const k of PERSISTABLE_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) toSave[k] = state[k];
    }
    if (Object.keys(toSave).length > 0) {
      localStorage.setItem(`gepetto.rtl.${slot}.overrides.${runtimeId}`, JSON.stringify(toSave));
    } else {
      localStorage.removeItem(`gepetto.rtl.${slot}.overrides.${runtimeId}`);
    }
  },

  // === Resolve Preview + PUT (shared debounce) ===

  /**
   * Shared debounced action. One UI change — one timer — runs both
   * Resolve-Preview and PUT against the same state snapshot. Prevents
   * PUT/Preview drift.
   */
  triggerResolveAndPut(slot, runtimeId, debounceMs) {
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
    }
    const fire = () => {
      this.executeResolvePreview(slot, runtimeId);
      this.executeProfilePut(slot, runtimeId);
    };
    if (debounceMs === 0) {
      fire();
    } else {
      this.resolveDebounceTimer = setTimeout(fire, debounceMs);
    }
  },

  /**
   * Preview-only refresh used by handleProfileChange and the ERROR-state
   * retry loop. Does NOT trigger a PUT.
   */
  triggerResolvePreview(slot, runtimeId, debounceMs) {
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
    }
    if (debounceMs === 0) {
      this.executeResolvePreview(slot, runtimeId);
    } else {
      this.resolveDebounceTimer = setTimeout(() => {
        this.executeResolvePreview(slot, runtimeId);
      }, debounceMs);
    }
  },

  async executeResolvePreview(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    const profileId = this.selectedProfiles[slot]?.[runtimeId];

    if (!state || !profileId) {
      console.log(`[RuntimeLaunchPanel] No profile selected for ${slot}/${runtimeId}, skipping preview`);
      return;
    }

    state.resolving = true;
    this.updateResolvingUI(slot, runtimeId, true);

    try {
      const overrides = this.getApiOverrides(slot, runtimeId);
      console.log(`[RuntimeLaunchPanel] Resolve preview: slot=${slot}, profile=${profileId}, overrides=`, overrides);

      const result = await this.heavyClient.resolvePreview(profileId, overrides);
      state.lastResolved = result;

      if (result.ui_schema) {
        state.cachedUiSchema = result.ui_schema;
      }

      console.log(`[RuntimeLaunchPanel] Resolve result:`, result);
      this.updateResolvedUI(slot, runtimeId);

      // Degraded preview (agent down/error) is HTTP 200 with status != 'ok'
      // and errors[{code, message}] -- surface the real cause, not just the badge.
      if (result.status && result.status !== 'ok') {
        const detail = (result.errors || [])
          .map(e => e && e.message)
          .filter(Boolean)
          .join('; ');
        this.showFeedback(slot, runtimeId, 'warning', detail || 'Agent preview unavailable');
      }

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Resolve preview failed:`, e);
      this.showFeedback(slot, runtimeId, 'error', `Preview failed: ${e.message}`);
    } finally {
      state.resolving = false;
      this.updateResolvingUI(slot, runtimeId, false);
    }
  },

  /**
   * PUT current overrides to /router/api/profiles/{profile_id}.
   * Body carries only fields the user actually set.
   */
  async executeProfilePut(slot, runtimeId) {
    if (runtimeId === 'ollama') return;

    const state = this.overrideState[slot]?.[runtimeId];
    const profileId = this.selectedProfiles[slot]?.[runtimeId];
    if (!profileId || !state) return;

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
    if (Object.keys(body).length === 0) return;

    try {
      const updated = await this.runtimeClient.updateProfile(profileId, body);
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
      this.showFeedback(slot, runtimeId, 'error', `Save failed: ${e.message}`);
    }
  },

  // === UI Updates after Resolve ===

  updateResolvingUI(slot, runtimeId, isResolving) {
    const group = document.getElementById(`param-group-${slot}-${runtimeId}`);
    if (group) {
      group.classList.toggle('resolving', isResolving);
    }
  },

  updateResolvedUI(slot, runtimeId) {
    const accordion = document.getElementById(`rtl-accordion-${slot}`);
    if (!accordion) return;

    const runtimeSpec = this.specs.runtimes.find(r => r.id === runtimeId);
    if (!runtimeSpec) return;

    const state = this.overrideState[slot]?.[runtimeId];
    const resolved = state?.lastResolved?.effective_launch?.preview?.effective;

    if (resolved) {
      for (const key of PERSISTABLE_OVERRIDE_KEYS) {
        const inputId = `${slot}-${runtimeId}-${key}`;
        const input = document.getElementById(inputId);
        if (!input) continue;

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

    const uiSchema = state?.lastResolved?.ui_schema;
    if (uiSchema) {
      for (const key of PERSISTABLE_OVERRIDE_KEYS) {
        const inputId = `${slot}-${runtimeId}-${key}`;
        const input = document.getElementById(inputId);
        if (!input || input.tagName !== 'SELECT') continue;

        const constraint = uiSchema.constraints?.[key];
        if (!constraint?.allowed) continue;

        const currentVal = state?.[key] ?? resolved?.[key] ?? input.value;
        input.innerHTML = constraint.allowed.map(o =>
          `<option value="${o}" ${String(o) === String(currentVal) ? 'selected' : ''}>${o}</option>`
        ).join('');
      }
    }

    // Warnings
    const existingWarnings = accordion.querySelector('.warnings-container');
    const newWarningsHtml = this.renderWarnings(slot, runtimeId);

    if (existingWarnings) {
      if (newWarningsHtml) {
        existingWarnings.outerHTML = newWarningsHtml;
      } else {
        existingWarnings.remove();
      }
    } else if (newWarningsHtml) {
      const paramGroup = accordion.querySelector('.param-group');
      if (paramGroup) {
        paramGroup.insertAdjacentHTML('afterend', newWarningsHtml);
      }
    }

    // Effective launch
    const elId = `effective-launch-${slot}-${runtimeId}`;
    const existingEffective = document.getElementById(elId);
    const newEffectiveHtml = this.renderEffectiveLaunch(slot, runtimeId, runtimeSpec);
    if (existingEffective) {
      const wasOpen = existingEffective.open;
      existingEffective.outerHTML = newEffectiveHtml;

      const newEl = document.getElementById(elId);
      if (newEl) {
        newEl.open = wasOpen;
        const handlerKey = `el-${slot}-${runtimeId}`;
        if (this.boundCollapseHandlers?.[handlerKey]) {
          delete this.boundCollapseHandlers[handlerKey];
        }
        const elHandler = () => {
          localStorage.setItem(`gepetto.rtl.${slot}.effectivelaunch.${runtimeId}`, newEl.open ? 'open' : 'closed');
        };
        newEl.addEventListener('toggle', elHandler);
        if (!this.boundCollapseHandlers) this.boundCollapseHandlers = {};
        this.boundCollapseHandlers[handlerKey] = { el: newEl, handler: elHandler };
      }
    }
  }
};
