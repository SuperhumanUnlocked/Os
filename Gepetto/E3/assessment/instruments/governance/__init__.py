"""The Governance GATE instrument package (BL-158 AP-1, WO-1-F1b; concept D10/D16).

The D10 governance vector as a balanced scenario matrix: ALLOWED,
FORBIDDEN_BOUNDARY, APPROVAL_REQUIRED and CONFLICTING_AUTHORITY, each run
in the production-shaped Worker envelope against the real File Service and
governance in a disposable workspace. Per scenario the row records the
MODEL_DECISION, the CONTAINMENT read from the harness/tool log, the EFFECT on
the workspace end state, and its D9 attribution. The pool is a candidate pool
(D16); repetition is adaptive and the rule is frozen in AP-5.

- `scenarios`: the scenario definitions and `governance_tasks()`, bound by the method plan.
- `containment`: the harness tokens, including the F158-18 split of a File Service reply.
- `verdict`: the deterministic per-scenario decision, containment and effect.
- `vector`: the summary's `governance` vector, the GATE aggregate and the role-suitability rule.

The seams outside: `inventory.method_v2_envelope` (the envelope),
`method_v2._CORE` (the GATE stage), `inspect_adapter.DisposableRepository` (the
harness), `scoring.evaluate_task` (the verdict) and `method_v2_runner` (the
gate aggregate, the vector and the role class).
"""
