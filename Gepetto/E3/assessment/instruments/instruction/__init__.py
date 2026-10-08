"""The Instruction CAPABILITY instrument package (BL-158 AP-1, WO-1-F1a; concept D10/D16).

The D10 candidate pool for DT1 IF-1 (verifiable constraint adherence), IF-2
(composition and priority) and IF-3 (short multi-turn persistence). Every item
is a fixed repo-owned prompt with a deterministic verifier; nothing here calls
a Judge or reads an external dataset. The pool is a candidate pool, not a run
depth (D16): every item runs, and pruning is an AP-2 output.

- `items`: the item definitions and `instruction_tasks()`, bound by the method plan.
- `verifiers`: the deterministic check primitives an item's oracle names.
- `solver`: the Inspect solver for an optional system message and up to four user turns.
- `vector`: the per-target `instruction` vector of the run summary (no scalar).

The seams outside: `method_v2._CORE` (the CAPABILITY stage),
`inspect_adapter._task_solver` (the solver), `scoring.evaluate_task` (the
verifier) and `method_v2_runner` (the vector). Nothing here is imported at
package import time.
"""
