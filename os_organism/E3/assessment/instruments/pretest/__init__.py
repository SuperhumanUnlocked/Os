"""The PRETEST instrument package (BL-158 AP-1, WO-1-C2 / WO-1-C2b).

- `checks`: the P1-P9 task definitions (`pretest_tasks`), bound by the method plan.
- `engine`: `PretestExecutionEngine`, the protocol client; PRETEST-only.
- `verdict`: the deterministic verdict and its D9 attribution.

The seams outside: `method_v2._CORE` (the stage), `execution._method_worker`
(the engine), `scoring.evaluate_task` / `attribute_observation` (the verdict).
Nothing here is imported at package import time, so loading the task
definitions does not load the engine.
"""
