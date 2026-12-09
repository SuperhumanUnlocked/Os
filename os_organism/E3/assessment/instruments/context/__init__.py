"""The Context minimum screen (BL-158 AP-1b, WO-1-F6; concept D16).

Four generated, frozen probes that separate "handles bounded context" from
"does not" over LENGTH, POSITION, SEMANTIC_DISTANCE, DISTRACTOR_DENSITY and
REQUIRED_SPANS, one of them a three-span synthesis. All sit far below the
40,960-token required-context GATE, which is unchanged. The scaled sweep
(`context_sweep.py`) is the escalation behind the method process wall, not
routine Core.

- `probes.json`: the frozen specs (seed, factors, facts, distractors, question,
  oracle) with each rendered prompt's sha256 and length.
- `generator`: the seeded renderer.
- `items`: `context_tasks()`, refusing a rendering that moved.
- `verdict`: the exact-recall oracle and the probe's RF2 fields.
- `vector`: the summary's `context` vector.

The seams outside: `method_v2._CORE` and `execution_contract`,
`inspect_adapter._task_solver`, `scoring.evaluate_task`, `method_v2_runner`, and
`reliability.faithfulness` (RF2 on context rows).
"""
