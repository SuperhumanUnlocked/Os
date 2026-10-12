"""The generic Coding CAPABILITY instrument package (BL-158 AP-1b, WO-1-F3a-2; concept D13/D16).

The D13 candidate pool on the Coding sandbox harness (`instruments/sandbox`):
GENERATION, REPAIR, API_LIBRARY_USE, TEST_INTERPRETATION and REGRESSION_SAFETY
cases, stdlib-only, deterministic hidden-program oracles, no Gepetto tools
(clean MODEL evidence). Repository/architecture cases and the engineering
quality rubrics are WO-1-F3b.

- `cases/<id>/`: one frozen sandbox case each (`case.json`, `repository/`, `hidden/`).
- `pool.json`: run order, dimension, statement, REPAIR defect region.
- `items`: `coding_tasks()`, the prompt.
- `extraction`: the one rule from reply to candidate files.
- `solver`: one generation, extraction, one sandbox run.
- `verdict`: outcome, failure origin, D9 known-good path.
- `patch_scope`: REPAIR changed lines vs. the defect region (observation only).
- `vector`: the summary's `coding` vector.

The seams outside: `method_v2._CORE` (the CAPABILITY stage), `inspect_adapter._task_solver`,
`scoring.evaluate_task` / `scoring._known_good` and `method_v2_runner` (the vector).
"""
