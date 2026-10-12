"""The Reasoning CAPABILITY instrument package (BL-158 AP-1, WO-1-F2; concept D12/D11/D16).

The D12 candidate pool for DT1 R1 (global constraint reasoning) and R2
(robust reasoning / shortcut resistance): template-generated cases with
deterministic final-answer oracles, and a Judge quality overlay on a subset --
the first rubric-declaring instrument. No external dataset, no Gepetto tools:
direct prompts, one plain generation each.

- `generator`: frozen templates + fixed seeds -> the cases; `cases.json` is its frozen output.
- `items`: `reasoning_tasks()` from the frozen cases, bound by the method plan; the judged subset.
- `oracle`: the deterministic `ANSWER:` oracle.
- `vector`: the summary's `reasoning` vector (R1 per case, R2 per pair) with the Judge overlay.

The seams outside: `method_v2._CORE` (the CAPABILITY stage), `scoring.evaluate_task`
(the oracle), `method_v2_runner` (the vector) and `assessment_db_cli` (the overlay
refresh after a judge pass). The rubric is `instruments/judge/rubrics/reasoning_quality/v1.md`.
"""
