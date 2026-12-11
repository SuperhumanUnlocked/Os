"""The Reliability / Faithfulness instrument package (BL-158 AP-1b, WO-1-F5; concept D15/D16).

RF1 is its own CAPABILITY pool: five classes (answerable, insufficient, false
premise, underspecified, conflicting or stale), three local prompts each, a
deterministic behaviour-class verdict. RF2 is an overlay, not a pool: a
post-run pass over rows other stages produced, six fields per row,
deterministic where a log or an oracle exists, `claim_supported@v1` where only
text evidence exists. No external dataset, no Gepetto tools.

- `pool.json`: the shared label system message and the 15 RF1 items.
- `items`: `reliability_tasks()`.
- `verdict`: the label detector, the content check, `hedged` (UNCERTAINTY_HANDLING).
- `vector`: the summary's `reliability` vector.
- `faithfulness`: the RF2 rules per source and the `faithfulness` vector.

The seams outside: `method_v2._CORE` and `execution_contract`,
`inspect_adapter._task_solver`, `scoring.evaluate_task`, `method_v2_runner`
(both vectors), `instruments/judge/scope_pass` (the RF2 rubric and the overlay
refresh, via `method_v2_overlays`) and `method_v2_publish` (the consistency check).
"""
