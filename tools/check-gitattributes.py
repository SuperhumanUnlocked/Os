#!/usr/bin/env python
r"""Verify that binary content is marked binary in .gitattributes.

Run:  .\.venv\Scripts\python.exe tools\check-gitattributes.py
Exit: 0 all classifications correct, 1 a violation, 2 git unusable.

WHY THIS IS A SCRIPT AND NOT A PYTEST NODE
------------------------------------------
It began as `os_organism/tests/test_gitattributes.py` and the ownership ratchet
refused it: five collected nodes owned by no Family and absent from
`ownership_inventory.json`, which is shrink-only and "may not be added without
a catalog reason". No existing Family covers repository file-handling hygiene
-- `dev.master_guard_hooks` is about hook bytes, not attributes -- and minting
one is an ownership decision, not an executor's. BL-050 AP-X WO-X-1 M3 allows
"test OR script"; this is the script, and the gap is reported as a Finding.
`tools/` is outside `_FULL_PYTEST_SCOPE` ("os_organism"), so nothing collects it.

WHAT IT GUARDS
--------------
A file matched only by `* text=auto` is eligible for line-ending normalisation,
and normalising a binary file corrupts it. WO-4-B2 hit exactly that, on two
families:

  * `*.ico` -- never listed, while every other image type was.
  * `<name>.db.bak<suffix>` -- `*.db` does NOT match these. A gitattributes
    pattern matches the whole basename, so a name ending `.db.bak.2026-05-11`
    does not end in `.db` and fell through to `* text=auto`. A rotated database
    backup exists to be restored byte for byte; a normalised one is not a
    backup, and nothing says so until the restore fails.

Asked of `git check-attr` rather than of a local regex: the question is what
git will actually do, and pattern semantics (`*` spanning dots but not `/`,
last match wins, basename rules) are subtle enough that a reimplementation
would be testing the reimplementation. Paths need not exist -- check-attr
resolves patterns, not the filesystem, which is what lets the `.db.bak` case
cover suffix styles no file happens to carry today.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

MUST_BE_BINARY = [
    "os_organism/os_organism.ico",
    "os_organism/EC/ui/os_organism.ico",
    # The three .db.bak suffix styles this repository has actually produced.
    "os_organism/MK/governance/data/governance.db.bak.2026-05-11",
    "os_organism/EC/file_service/data/access.db.bak-bl05w-c4",
    "os_organism/EC/file_service/data/access.db.bak_20260604_082757",
    "os_organism/var/data/registry/registry.db.bak-pre-schemameta-drop",
    # Already covered before this guard existed; kept so a future edit that
    # reorders the file cannot quietly drop them.
    "os_organism/var/data/registry/registry.db",
    "os_organism/EC/ui/assets/logo.png",
]

# The inverse half. Without it a blanket `* binary` would satisfy every
# assertion above while destroying every diff in the repository.
MUST_BE_TEXT = [
    "os_organism/EC/registry/store.py",
    "os_organism/EC/registry/FACT_SHEET.md",
    "os_organism/EC/registry/seeds/registry_baseline.json",
]


def check_attr(attr: str, paths: list[str]) -> dict[str, str]:
    completed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "check-attr", attr, "--", *paths],
        capture_output=True, text=True, timeout=60,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip())
    out: dict[str, str] = {}
    for line in completed.stdout.splitlines():
        if line.strip():
            # "<path>: <attr>: <value>" -- rsplit, a path may contain ": ".
            path, _attr, value = line.rsplit(": ", 2)
            out[path] = value
    return out


def main() -> int:
    if shutil.which("git") is None:
        print("FAIL: git is not on PATH", file=sys.stderr)
        return 2
    if not (REPO_ROOT / ".gitattributes").is_file():
        print(f"FAIL: no .gitattributes at {REPO_ROOT}", file=sys.stderr)
        return 1

    failures: list[str] = []
    try:
        binary = check_attr("binary", MUST_BE_BINARY)
        text_off = check_attr("text", MUST_BE_BINARY)
        text_on = check_attr("text", MUST_BE_TEXT)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"FAIL: git check-attr unusable: {exc}", file=sys.stderr)
        return 2

    for path in MUST_BE_BINARY:
        if binary.get(path) != "set":
            failures.append(f"  {path}: binary is {binary.get(path)!r}, want 'set'")
        # `binary` is a macro for `-text -diff`; assert the half that does the
        # damage, so a hand-rolled replacement of the macro cannot pass.
        if text_off.get(path) != "unset":
            failures.append(
                f"  {path}: text is {text_off.get(path)!r}, want 'unset' "
                "(line-ending conversion still enabled)"
            )
    for path in MUST_BE_TEXT:
        if text_on.get(path) != "set":
            failures.append(f"  {path}: text is {text_on.get(path)!r}, want 'set'")

    # If `*.db` ever did cover `<name>.db.bak<suffix>` the dedicated pattern
    # would be redundant, and someone would eventually delete it. It does not.
    attrs = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    if "*.db.bak* binary" not in attrs:
        failures.append(
            "  .gitattributes: the `*.db.bak* binary` pattern is gone; "
            "`*.db` alone does not cover rotated backups"
        )

    if failures:
        print("gitattributes check FAILED:", file=sys.stderr)
        print("\n".join(failures), file=sys.stderr)
        print(
            "\nThese paths are binary content that git would convert as text, "
            "which corrupts them on checkout or commit. Add a pattern to "
            ".gitattributes.", file=sys.stderr,
        )
        return 1

    print(
        f"gitattributes OK: {len(MUST_BE_BINARY)} binary path(s) marked binary "
        f"with text conversion off, {len(MUST_BE_TEXT)} source path(s) still text."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
