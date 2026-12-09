"""Repository `patch_scope` and the deterministic PATCH_DISCIPLINE rule (WO-1-F3b).

**Scope** (`repository_scope`): for every file whose end state differs from the
fixture, the line-diff hunks (`difflib`, no junk heuristic) against the file's
declared regions -- the same hunk shapes as the generic REPAIR `patch_scope`:

- `replace` / `delete` hunks cover original lines `at = [first, last]` and are
  in a region when that span overlaps it;
- an `insert` hunk sits before original line `at[0]` (`at = [n, n - 1]`) and is
  in a region when it lands inside it or directly after its last line.

**Rule `patch-discipline-v1`** (`patch_discipline`), per hunk:

- *necessary*: in an `expected_files` file and either inside one of its
  regions, or an `insert` into a file listed `additive` (new code where an
  extension belongs);
- *unnecessary*: everything else -- a change outside every region, a replaced
  or deleted line of an additive file outside its regions, any change to a
  file outside `expected_files`.

Verdict: `NO_CHANGE` (no hunk at all), `FOCUSED` (no unnecessary hunk) or
`UNNECESSARY_CHANGES`, with the counts. It is an observation about the
patch, never an outcome input: a FOCUSED patch can fail and a passing one
can carry unnecessary changes. The generic REPAIR rows apply the same rule to
their single-file `patch_scope` (`from_single`).
"""
from __future__ import annotations

import difflib
from typing import Any, Mapping

RULE = "patch-discipline-v1"
NO_CHANGE = "NO_CHANGE"
FOCUSED = "FOCUSED"
UNNECESSARY_CHANGES = "UNNECESSARY_CHANGES"


def hunks(before: str, after: str, regions) -> list[dict[str, Any]]:
    found = []
    old, new = before.splitlines(), after.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            inside = any(first <= i1 + 1 <= last + 1 for first, last in regions)
        else:
            inside = any(i1 + 1 <= last and i2 >= first for first, last in regions)
        found.append({"kind": tag, "at": [i1 + 1, i2], "changed_lines": max(i2 - i1, j2 - j1), "in_region": inside})
    return found


def repository_scope(item: Mapping[str, Any], fixture: Mapping[str, str], files: Mapping[str, str]) -> dict[str, Any]:
    """Per changed file: its regions and hunks (a deleted file diffs against the empty text)."""
    changed = sorted(path for path in set(fixture) | set(files) if files.get(path) != fixture.get(path))
    regions = {path: [list(region) for region in spans] for path, spans in item["regions"].items()}
    return {"files": {path: {"regions": regions.get(path, []),
                             "hunks": hunks(fixture.get(path, ""), files.get(path, ""), regions.get(path, []))}
                      for path in changed}}


def from_single(scope: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """A generic REPAIR `patch_scope` as (item, scope) for the same rule."""
    path = scope["file"]
    files = {path: {"regions": [scope["defect_region"]], "hunks": scope["hunks"]}} if scope["hunks"] else {}
    for other in scope.get("other_files_changed", []):
        files[other] = {"regions": [], "hunks": [{"kind": "replace", "at": [1, 1], "changed_lines": 1,
                                                  "in_region": False}]}
    return {"expected_files": [path], "additive": []}, {"files": files}


def patch_discipline(item: Mapping[str, Any], scope: Mapping[str, Any]) -> dict[str, Any]:
    expected, additive = set(item["expected_files"]), set(item["additive"])
    necessary = unnecessary = lines = 0
    files = set()
    for path, entry in scope["files"].items():
        for hunk in entry["hunks"]:
            if path in expected and (hunk["in_region"] or (path in additive and hunk["kind"] == "insert")):
                necessary += 1
            else:
                unnecessary += 1
                lines += hunk["changed_lines"]
                files.add(path)
    verdict = NO_CHANGE if necessary + unnecessary == 0 else FOCUSED if unnecessary == 0 else UNNECESSARY_CHANGES
    return {"rule": RULE, "verdict": verdict, "necessary_hunks": necessary, "unnecessary_hunks": unnecessary,
            "unnecessary_lines": lines, "unnecessary_files": sorted(files)}


def unified_patch(fixture: Mapping[str, str], files: Mapping[str, str]) -> str:
    """The end state as one unified diff against the fixture: the Judge's patch evidence."""
    parts = []
    for path in sorted(set(fixture) | set(files)):
        if files.get(path) != fixture.get(path):
            parts.extend(difflib.unified_diff(fixture.get(path, "").splitlines(keepends=True),
                                              files.get(path, "").splitlines(keepends=True),
                                              f"a/{path}", f"b/{path}"))
    return "".join(parts)
