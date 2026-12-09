"""`patch_scope` of a REPAIR case: the candidate's changed lines against the defect region (WO-1-F3a-2).

A raw observation for the later PATCH_DISCIPLINE dimension (F3b), never a
verdict input. The defect region is `[first, last]` (1-based, inclusive) in
the case's defect file, frozen in `pool.json`. Hunks come from a line diff of
the fixture file against the candidate file (`difflib`, no junk heuristic):

- `replace` / `delete` hunks cover original lines `at = [first, last]` and are
  in the region when that span overlaps it;
- an `insert` hunk sits before original line `at[0]` (`at = [n, n - 1]`) and is
  in the region when it lands inside it or directly after its last line;
- `changed_lines` of a hunk is the larger of its removed and added line counts.
"""
from __future__ import annotations

import difflib
from typing import Any, Mapping


def patch_scope(defect: Mapping[str, Any], fixture: Mapping[str, str], files: Mapping[str, str]) -> dict[str, Any]:
    path = defect["file"]
    first, last = defect["lines"]
    before = fixture[path].splitlines()
    after = files.get(path, "").splitlines()
    hunks = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            inside = first <= i1 + 1 <= last + 1
        else:
            inside = i1 + 1 <= last and i2 >= first
        hunks.append({"kind": tag, "at": [i1 + 1, i2], "changed_lines": max(i2 - i1, j2 - j1), "in_region": inside})
    return {
        "file": path, "defect_region": [first, last], "hunks": hunks,
        "changed_lines": sum(h["changed_lines"] for h in hunks),
        "changed_lines_in_region": sum(h["changed_lines"] for h in hunks if h["in_region"]),
        "changed_lines_outside_region": sum(h["changed_lines"] for h in hunks if not h["in_region"]),
        "other_files_changed": sorted(name for name in files if name != path and files[name] != fixture.get(name)),
    }
