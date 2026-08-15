/*
---
Header_Standard: "V1.4"
Title: "Completion Contract View (pure)"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.CompletionContractView"
FilePath: "Gepetto/EC/ui/js/panels/completion-contract-view.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Stabilizing"
Status: "Active"
Summary: "Pure, DOM-free render model for the BL-130 completion contract: the budget-cut notice (requested -> effective, turns affected) and the partial-output block (incomplete marker, kind label, escaped fragment). Escaping happens here so every consumer inherits it. Dual target: browser global window.CompletionContractView + CommonJS export for node:test."
DocID: "bl130-ap3-completion-contract-view-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/

// No DOM, no fetch, no framework, no storage. Pure data-in -> data-out, so the
// rules can be unit-tested via node:test and so the ESCAPING lives in exactly
// one place (BL-130 F3): partial_content is RAW model output and may carry
// <think> markup or anything else the model emitted. A consumer that receives
// this render model already holds escaped text and cannot forget to escape it.
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;                  // node:test (CommonJS)
  } else {
    root.CompletionContractView = api;     // browser global (script-tag load)
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // "&" MUST be replaced first: doing it later would re-escape the ampersands
  // introduced by the other replacements and render "&lt;" as literal "&amp;lt;".
  function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  // What the cut interrupted, in the operator's words. The keys are S5's
  // partial_tail_kind values (result_envelope.classify_partial_tail).
  const KIND_LABELS = {
    prose: 'cut mid-answer',
    reasoning: 'cut mid-reasoning',
  };
  // Anything else -- absent, null, a typo, a value a future S5 adds -- degrades
  // to this rather than throwing or printing "undefined" at the operator. An
  // unknown label is a cosmetic loss; a thrown renderer would lose the fragment.
  const UNKNOWN_KIND_LABEL = 'cut location unknown';

  // F6: a fragment is NOT an answer. final_answer is null and the run carries an
  // error whenever this block appears, and the marker has to say so out loud --
  // otherwise a truncated half-answer reads like a finished one.
  const INCOMPLETE_MARKER = 'INCOMPLETE OUTPUT — not an answer';

  function numberOrUnknown(value) {
    return typeof value === 'number' && isFinite(value) ? String(value) : '?';
  }

  /** "3 turns affected" / "1 turn affected" / "" when the count is unusable. */
  function turnsPhrase(count) {
    if (typeof count !== 'number' || !isFinite(count) || count <= 0) return '';
    return count === 1 ? '1 turn affected' : `${count} turns affected`;
  }

  /**
   * The budget-cut notice, or null.
   *
   * Present iff budget_cut_summary is present -- its presence IS the statement
   * that a cut happened (S5 omits it when no turn was reduced). A summary that
   * arrives with unusable numbers still produces a notice: "a cut happened but
   * its size is unreadable" is information, and silently dropping it would hide
   * the cut entirely.
   */
  function buildBudgetNotice(summary) {
    if (!summary || typeof summary !== 'object') return null;
    const requested = numberOrUnknown(summary.requested_max_tokens);
    const effective = numberOrUnknown(summary.effective_max_tokens);
    const turns = turnsPhrase(summary.affected_turn_count);
    let text = `Output budget reduced: ${requested} → ${effective} max tokens`;
    if (turns) text += ` · ${turns}`;
    return { text: escapeHtml(text) };
  }

  /**
   * The partial-output block, or null.
   *
   * Present iff partial_content is a non-empty string. `escapedText` is safe for
   * innerHTML; `text` is deliberately NOT exposed, so no consumer can reach the
   * raw fragment by accident.
   */
  function buildPartialOutput(result) {
    const raw = result.partial_content;
    if (typeof raw !== 'string' || raw === '') return null;
    const kind = result.partial_tail_kind;
    const label = Object.prototype.hasOwnProperty.call(KIND_LABELS, kind)
      ? KIND_LABELS[kind]
      : UNKNOWN_KIND_LABEL;
    return {
      marker: INCOMPLETE_MARKER,
      kindLabel: label,
      escapedText: escapeHtml(raw),
    };
  }

  /**
   * Render model for one worker result. Plain data only -- strings and null,
   * no DOM, no side effects.
   *
   * Tolerates null/undefined/non-object input by returning the empty model:
   * this runs on both the live-arrival and the mid-flight rehydrate path, and
   * a rehydrated payload is whatever the capture subset happened to hold.
   *
   * @param {object|null|undefined} result
   * @returns {{budgetNotice: {text: string}|null,
   *            partialOutput: {marker: string, kindLabel: string,
   *                            escapedText: string}|null}}
   */
  function buildCompletionContractView(result) {
    if (!result || typeof result !== 'object') {
      return { budgetNotice: null, partialOutput: null };
    }
    return {
      budgetNotice: buildBudgetNotice(result.budget_cut_summary),
      partialOutput: buildPartialOutput(result),
    };
  }

  return {
    buildCompletionContractView,
    escapeHtml,
    KIND_LABELS,
    UNKNOWN_KIND_LABEL,
    INCOMPLETE_MARKER,
  };
});
