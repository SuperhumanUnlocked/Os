// GUARDRAILS: Override state lives on the panel instance
// (`this.overrideState[slot][runtime]`). This module reads/writes that
// state and manages the Device-Spec resolve cycle. No direct DOM rendering — delegates
// to panel's render/update methods.
//
// Per-slot restructure: all public methods take `slot` as the first
// argument. DOM ids carry a `${slot}-` prefix. LocalStorage keys carry
// `${slot}.` segments.
//
//  - Exactly one PROCESS_START override: kv_cache_budget.
//  - User input persists a local preference and triggers Device-Spec resolve.

//: Deploy states in which the device holds no Spec for the row (F152-27):
//: NOT_GENERATABLE (nothing could be generated) and NOT_DEPLOYED (generated,
//: never shipped). STALE still has a Spec on the device, so it is previewed.
const PREVIEW_WITHOUT_SPEC_STATES = ['NOT_GENERATABLE', 'NOT_DEPLOYED'];

const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];

const RuntimeLaunchOverrides = {

  /**
   * Registry supplies the read-only operator ceiling; Agent ui_schema supplies
   * the profile minimum. Values are the ceiling, ceiling-0.1, ... while still
   * within the Agent range. Integer hundredths avoid floating-point drift.
   */
  buildKvCacheBudgetChoices(ceiling, agentAllowed) {
    const cap = Number(ceiling);
    const allowed = Array.isArray(agentAllowed)
      ? agentAllowed.map(Number).filter(Number.isFinite)
      : [];
    if (!Number.isFinite(cap) || cap <= 0 || allowed.length === 0) return [];

    const start = Math.round(cap * 100);
    const floor = Math.ceil(Math.min(...allowed) * 100 - 1e-9);
    const choices = [];
    for (let value = start; value >= floor; value -= 10) {
      choices.push(value / 100);
    }
    return choices;
  },

  getKvCacheBudgetChoices(slot, runtimeId, result) {
    const profileId = this.selectedProfiles[slot]?.[runtimeId];
    const profile = (this.profiles || []).find(p => p.profile_id === profileId);
    const allowed = result?.ui_schema?.constraints?.kv_cache_budget?.allowed;
    return this.buildKvCacheBudgetChoices(
      profile?.kv_cache_budget_ui_max,
      allowed,
    );
  },

  renderKvCacheBudgetOptions(choices, selectedValue) {
    const selected = Number(selectedValue);
    const hasSelected = Number.isFinite(selected)
      && choices.some(value => Math.abs(value - selected) < 1e-9);
    const numeric = choices.map(value => {
      const encoded = value.toFixed(2);
      const isSelected = hasSelected && Math.abs(value - selected) < 1e-9;
      return `<option value="${encoded}" ${isSelected ? 'selected' : ''}>${encoded}</option>`;
    }).join('');
    // Kept last so the first option is always the Registry ceiling. It remains
    // operator-selectable to clear a remembered override and use Spec default.
    return numeric
      + `<option value="" ${hasSelected ? '' : 'selected'}>Device Spec default</option>`;
  },

  sanitizeOverrideForProfileCeiling(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    const profileId = this.selectedProfiles[slot]?.[runtimeId];
    const profile = (this.profiles || []).find(p => p.profile_id === profileId);
    const ceiling = Number(profile?.kv_cache_budget_ui_max);
    if (!state || state.kv_cache_budget === null || state.kv_cache_budget === undefined) return;
    if (!Number.isFinite(ceiling) || state.kv_cache_budget > ceiling) {
      state.kv_cache_budget = null;
      this.persistOverrides(slot, runtimeId);
    }
  },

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

  /**
   * Attach input/change listeners for the canonical override params on
   * each slot+runtime that has an overrideState bucket. DOM ids follow
   * `${slot}-${runtimeId}-${paramId}`.
   */
  attachOverrideHandlers() {
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        for (const paramId of CANONICAL_OVERRIDE_KEYS) {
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
      value = target.value !== '' ? parseFloat(target.value) : null;
    }

    console.log(`[RuntimeLaunchPanel] Override changed: ${slot}/${runtimeId}/${paramId} =`, value);
    this.overrideState[slot][runtimeId][paramId] = value;
    this.persistOverrides(slot, runtimeId);
    this.triggerResolvePreview(slot, runtimeId, 300);
  },

  handleProfileChange(slot, runtimeId, event) {
    const newValue = event.target.value;
    this.selectedProfiles[slot][runtimeId] = newValue;
    if (this.store) this.store.setSelectedProfile(slot, runtimeId, newValue);
    console.log(`[RuntimeLaunchPanel] Profile selected for ${slot}/${runtimeId}:`, newValue);

    if (this.overrideState[slot]?.[runtimeId]) {
      this.sanitizeOverrideForProfileCeiling(slot, runtimeId);
      this.overrideState[slot][runtimeId].lastResolved = null;
      this.executeResolvePreview(slot, runtimeId);
    }

    // The deploy axis and the Start gate are both facts about the
    // SELECTED profile, so a selection is a repaint. Without this they would
    // keep describing the previous profile until the next 2 s snapshot — two
    // seconds in which Start can be offered for a profile the device does not
    // have, which is the whole thing this AP exists to stop.
    this.updateUI();
  },

  persistOverrides(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    if (!state) return;
    const toSave = {};
    for (const k of CANONICAL_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) toSave[k] = state[k];
    }
    // Store owns persistence: setOverrides writes on non-empty, removes on empty.
    if (this.store) this.store.setOverrides(slot, runtimeId, toSave);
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

    // F152-27. A row the device holds no Spec for cannot be previewed there:
    // the Agent answers "Profile not found", which read as a contradiction
    // directly above the listed row's own deploy badge. The deploy axis
    // already says what is wrong and what to do, so the device is not asked.
    if (this.isPreviewPointless(slot, runtimeId)) {
      state.lastResolved = null;
      this.updateResolvedUI(slot, runtimeId);
      return;
    }

    state.resolving = true;
    this.updateResolvingUI(slot, runtimeId, true);

    try {
      const overrides = this.getApiOverrides(slot, runtimeId);
      console.log(`[RuntimeLaunchPanel] Resolve preview: slot=${slot}, profile=${profileId}, overrides=`, overrides);

      const result = await this.heavyClient.resolvePreview(profileId, overrides);
      state.lastResolved = result;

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
   * Whether the device can hold no Spec for the selected profile, so a
   * preview there could only answer "not found". PURE over the listing DTO.
   */
  isPreviewPointless(slot, runtimeId) {
    if (runtimeId === 'ollama' || typeof this.getSelectedProfileDto !== 'function') return false;
    const dto = this.getSelectedProfileDto(slot, runtimeId);
    return Boolean(dto) && PREVIEW_WITHOUT_SPEC_STATES.includes(dto.deploy_state);
  },

  updateResolvingUI(slot, runtimeId, isResolving) {
    const group = document.getElementById(`param-group-${slot}-${runtimeId}`);
    if (group) {
      group.classList.toggle('resolving', isResolving);
    }
  },

  updateResolvedUI(slot, runtimeId) {
    const accordion = document.getElementById(`rtl-accordion-${slot}`);
    if (!accordion) return;

    const state = this.overrideState[slot]?.[runtimeId];
    const result = state?.lastResolved;
    const input = document.getElementById(`${slot}-${runtimeId}-kv_cache_budget`);
    if (input) {
      const choices = this.getKvCacheBudgetChoices(slot, runtimeId, result);
      const valid = result?.status === 'ok' && result?.validated === true
        && choices.length > 0;
      const hasOverride = state.kv_cache_budget !== null
        && state.kv_cache_budget !== undefined;
      const invalidSelection = result?.status === 'ok' && hasOverride
        && (result?.validated !== true
          || !choices.some(value => Math.abs(value - state.kv_cache_budget) < 1e-9));
      if (invalidSelection) {
        state.kv_cache_budget = null;
        this.persistOverrides(slot, runtimeId);
      }
      input.innerHTML = this.renderKvCacheBudgetOptions(
        choices, state.kv_cache_budget,
      );
      input.disabled = !valid;
      if (invalidSelection) {
        // Re-resolve once without the rejected/stale preference so the selector
        // receives the Agent range and Start reflects the Spec default.
        state.lastResolved = null;
        this.triggerResolvePreview(slot, runtimeId, 0);
      }
    }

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

  }
};
