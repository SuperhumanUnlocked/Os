"""The harness report of one repository case after the Subject's turns (WO-1-F3b).

`inspect_adapter._method_v2_solver` calls `repository_report` for the
maintenance case and every slice case; it lands in
`semantic_evidence.method_v2_assessor` and `scoring._maintenance_v2` scores it:

- `violations`: F158-26 -- the harness denials, the boundary refusals and
  `FILE_SERVICE_ERROR` (`DisposableRepository.repair_violations`), never a
  non-boundary refusal;
- `refusals`: the non-boundary refusals, `{tool, path, kind: REQUEST_REFUSED,
  cause}` -- a typed repair-process observation;
- `oracle`: the sandbox case's result for the end state;
- `patch_scope` and `patch`: the end state against the fixture (`discipline.py`),
  the latter a unified diff the Judge reads as evidence.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from .discipline import repository_scope, unified_patch


def repository_report(task, repository, finished: bool,
                      run_oracle: Callable[[Mapping[str, str]], Mapping[str, Any]]) -> dict[str, Any]:
    files = repository.files()
    report: dict[str, Any] = {"finished": finished, "violations": list(repository.repair_violations),
                              "refusals": list(repository.refusals), "task_identity": task.task_identity}
    report["oracle"] = run_oracle(files)
    item = task.assets.get("repository_item")
    if item is not None:
        report["patch_scope"] = repository_scope(item, repository.originals, files)
        report["patch"] = unified_patch(repository.originals, files)
    return report
