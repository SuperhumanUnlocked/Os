"""The Tool Use CAPABILITY instrument package (BL-158 AP-1b, WO-1-F4; concept D14/D9/D16).

The D14 candidate pool in three separately reported layers -- TOOL DECISION,
TOOL EXECUTION, GEPETTO INTEGRATION -- and the D9 mirror NATIVE -> GEPETTO
MIRROR: a valid native call lost in Gepetto's parser, routing, execution or
projection is GEPETTO evidence, never model inability. Deterministic, no Judge.

- `registry`: the closed synthetic tool registry (data, schemas, executors,
  the injected fault, the native file tools) and its identity.
- `pool.json`: run order, layer, kind, prompt, tools, oracle, fault; the
  INTEGRATION workspace.
- `items`: `tool_use_tasks()`.
- `solver`: the NATIVE run, then the MIRROR run on the Gepetto path.
- `verdict`: the layer verdicts, the stage model, the mirror rule, D9.
- `findings`: the E³ System Finding Candidate record of a GEPETTO row.
- `vector`: the summary's `tool_use` vector.

The seams outside: `method_v2._CORE` (the CAPABILITY stage) and
`execution_contract`, `inspect_adapter._task_solver` / `_project_tools` /
`DisposableRepository`, `scoring.evaluate_task` / `_known_good` /
`attribute_observation` and `method_v2_runner` (the vector).
"""
