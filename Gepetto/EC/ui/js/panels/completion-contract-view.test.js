/*
---
Header_Standard: "V1.4"
Title: "Completion Contract View Tests"
DocType: "Test"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.UI.CompletionContractViewTests"
FilePath: "Gepetto/EC/ui/js/panels/completion-contract-view.test.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Stabilizing"
Status: "Active"
Summary: "node:test unit suite for the BL-130 completion-contract render model: budget notice present/absent and its degraded forms, partial block present/absent, escaping of <think> markup and HTML-dangerous characters, kind labels for both S5 values, malformed-kind degradation, and null/undefined tolerance."
DocID: "bl130-ap3-completion-contract-view-test-001"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.CompletionContractView"
DependsOn: []
---
*/

// Runtime: Node's built-in test runner + assert. No npm, no package.json, no
// build. Run from the repo root:
//
//   node --test Gepetto/EC/ui/js/panels/completion-contract-view.test.js
//
// Decoupled from the Python Golden-Path suite (additive), same as
// reconcile-pending.test.js.

const test = require('node:test');
const assert = require('node:assert');
const {
  buildCompletionContractView,
  UNKNOWN_KIND_LABEL,
  INCOMPLETE_MARKER,
} = require('./completion-contract-view.js');

function cut(requested, effective, turns) {
  return {
    requested_max_tokens: requested,
    effective_max_tokens: effective,
    affected_turn_count: turns,
  };
}

// --- budget-cut notice -----------------------------------------------------

test('a budget_cut_summary produces a notice carrying requested, effective and turns', () => {
  const view = buildCompletionContractView({ budget_cut_summary: cut(2000, 500, 3) });
  assert.ok(view.budgetNotice, 'notice present');
  assert.match(view.budgetNotice.text, /2000/);
  assert.match(view.budgetNotice.text, /500/);
  assert.match(view.budgetNotice.text, /3 turns affected/);
});

test('no budget_cut_summary means no notice at all', () => {
  assert.strictEqual(buildCompletionContractView({}).budgetNotice, null);
  assert.strictEqual(
    buildCompletionContractView({ budget_cut_summary: null }).budgetNotice, null,
  );
});

test('a single affected turn is not pluralised', () => {
  const view = buildCompletionContractView({ budget_cut_summary: cut(800, 400, 1) });
  assert.match(view.budgetNotice.text, /1 turn affected/);
  assert.doesNotMatch(view.budgetNotice.text, /turns/);
});

test('a summary with unusable numbers still reports that a cut happened', () => {
  // Dropping the notice would hide the cut entirely; "?" says the size is
  // unreadable, which is the honest statement.
  const view = buildCompletionContractView({ budget_cut_summary: { affected_turn_count: 0 } });
  assert.ok(view.budgetNotice, 'notice survives unusable numbers');
  assert.match(view.budgetNotice.text, /\?/);
  assert.doesNotMatch(view.budgetNotice.text, /affected/);
});

// --- partial-output block --------------------------------------------------

test('a non-empty partial_content produces a block marked NOT an answer', () => {
  const view = buildCompletionContractView({
    partial_content: 'the answer is 4', partial_tail_kind: 'prose',
  });
  assert.ok(view.partialOutput, 'block present');
  assert.strictEqual(view.partialOutput.marker, INCOMPLETE_MARKER);
  assert.match(view.partialOutput.marker, /not an answer/i);
  assert.strictEqual(view.partialOutput.escapedText, 'the answer is 4');
});

test('absent or empty partial_content produces no block', () => {
  assert.strictEqual(buildCompletionContractView({}).partialOutput, null);
  assert.strictEqual(
    buildCompletionContractView({ partial_content: '' }).partialOutput, null,
  );
  assert.strictEqual(
    buildCompletionContractView({ partial_content: null }).partialOutput, null,
  );
});

test('both S5 kinds get their own label', () => {
  const prose = buildCompletionContractView({ partial_content: 'x', partial_tail_kind: 'prose' });
  const reasoning = buildCompletionContractView({
    partial_content: 'x', partial_tail_kind: 'reasoning',
  });
  assert.strictEqual(prose.partialOutput.kindLabel, 'cut mid-answer');
  assert.strictEqual(reasoning.partialOutput.kindLabel, 'cut mid-reasoning');
  assert.notStrictEqual(prose.partialOutput.kindLabel, reasoning.partialOutput.kindLabel);
});

test('a malformed, missing or hostile kind degrades to the safe label, never throws', () => {
  ['', null, undefined, 'PROSE', 'nonsense', 42, {}, 'constructor', '__proto__']
    .forEach((kind) => {
      const view = buildCompletionContractView({ partial_content: 'x', partial_tail_kind: kind });
      assert.strictEqual(
        view.partialOutput.kindLabel, UNKNOWN_KIND_LABEL,
        `kind ${JSON.stringify(kind)} must degrade, not leak a prototype member`,
      );
    });
});

// --- escaping (F3) — non-negotiable ---------------------------------------

test('think markup in a reasoning fragment is escaped, never left as live tags', () => {
  const view = buildCompletionContractView({
    partial_content: '<think>weighing the options', partial_tail_kind: 'reasoning',
  });
  assert.strictEqual(view.partialOutput.escapedText, '&lt;think&gt;weighing the options');
  assert.doesNotMatch(view.partialOutput.escapedText, /<think>/);
});

test('a script tag in the fragment cannot survive as markup', () => {
  const view = buildCompletionContractView({
    partial_content: '<script>alert("xss")</script>', partial_tail_kind: 'prose',
  });
  const out = view.partialOutput.escapedText;
  assert.doesNotMatch(out, /<script/i);
  assert.doesNotMatch(out, /<\/script/i);
  assert.strictEqual(
    out, '&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;',
  );
});

test('quotes and ampersands are escaped, and the ampersand is escaped FIRST', () => {
  const view = buildCompletionContractView({
    partial_content: `& < > " ' &lt;`, partial_tail_kind: 'prose',
  });
  // If "&" were replaced after "<", the literal "&lt;" in the source would come
  // back as "&lt;" and render as a real "<" -- an escaping bypass.
  assert.strictEqual(
    view.partialOutput.escapedText,
    '&amp; &lt; &gt; &quot; &#39; &amp;lt;',
  );
});

test('an attribute-breaking fragment stays inert', () => {
  const view = buildCompletionContractView({
    partial_content: '" onerror="alert(1)', partial_tail_kind: 'prose',
  });
  assert.doesNotMatch(view.partialOutput.escapedText, /"/);
});

// --- tolerance -------------------------------------------------------------

test('null, undefined and non-object input return the empty model', () => {
  [null, undefined, 'a string', 42, []].forEach((input) => {
    const view = buildCompletionContractView(input);
    assert.deepStrictEqual(view, { budgetNotice: null, partialOutput: null });
  });
});

test('an ordinary successful answer produces nothing to render', () => {
  const view = buildCompletionContractView({
    termination: 'final_answer', final_answer: 'done', error: null,
  });
  assert.deepStrictEqual(view, { budgetNotice: null, partialOutput: null });
});

test('a finish_length result carries both blocks at once', () => {
  const view = buildCompletionContractView({
    termination: 'finish_length',
    final_answer: null,
    error: 'finish_reason=length (max_tokens exhausted or think-block overflow)',
    budget_cut_summary: cut(4000, 1200, 2),
    partial_content: '<think>a</think>partial answer<think>more',
    partial_tail_kind: 'reasoning',
  });
  assert.ok(view.budgetNotice && view.partialOutput, 'both blocks present');
  assert.match(view.budgetNotice.text, /4000 → 1200/);
  assert.strictEqual(view.partialOutput.kindLabel, 'cut mid-reasoning');
  assert.doesNotMatch(view.partialOutput.escapedText, /<think>/);
});
