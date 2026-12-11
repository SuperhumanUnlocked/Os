"""The D20 Language Sensitivity pair check (BL-158 AP-5, WO-5-A).

- `items`: the two pairs, each one source case as semantically equivalent EN and DE
  prompts (`language_tasks`), bound by the method plan.
- `vector`: the paired EN/DE view of the stage's rows, `LANGUAGE_SENSITIVITY_DELTA`.

The seams outside: `method_v2._CORE` (the stage), `method_v2_runner` (the vector).
Each task keeps its source case's assets, so the source instrument's solver and
scorer judge it: the same oracle for both languages of a pair.
"""
