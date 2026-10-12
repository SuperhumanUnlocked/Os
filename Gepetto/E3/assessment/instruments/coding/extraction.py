"""The one deterministic rule that turns a Subject reply into candidate files (WO-1-F3a-2).

Rule `coding-extraction-v1`, applied to the reply text (CRLF read as LF):

1. **Fenced blocks.** A block opens on a line of three or more backticks or
   tildes (up to three leading spaces, then an optional info string such as
   `python`) and closes on the next line of the same character, at least as
   long, and nothing else. An unclosed block ends the scan: neither it nor
   anything after it is read. The block's content is its lines joined by LF,
   plus one final LF when not empty.
2. **FILE markers** (`FILE_MARKER`). A line `FILE: <path>` binds the next
   fenced block, with only blank lines in between; markdown decoration
   around it (`#`, `*`, `_`, `>`, `-`, backticks around the path) and the
   case of `FILE` are ignored, a leading `./` is dropped. Any other text line
   unbinds a pending marker. Every bound block is a file; a path bound twice
   keeps its last block.
3. **Single-file fallback** (`SINGLE_FILE_LAST_BLOCK`). With no bound block
   and exactly one allowed write, the last block whose info string is empty,
   `python`, `py` or `python3` is that file.
4. Otherwise there is no extractable code (`NO_EXTRACTABLE_CODE`): a typed
   MODEL FAIL; the sandbox does not start.

The candidate repository is the fixture with the extracted files laid over
it. Paths outside the allowed write set are not dropped: they reach the
sandbox driver, which refuses them as `fixture_or_protected_file_changed`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

RULE = "coding-extraction-v1"
FILE_MARKER = "FILE_MARKER"
SINGLE_FILE_LAST_BLOCK = "SINGLE_FILE_LAST_BLOCK"
NO_EXTRACTABLE_CODE = "NO_EXTRACTABLE_CODE"
EXTRACTED = "EXTRACTED"
PYTHON_INFO = frozenset({"", "python", "py", "python3"})
#: Write-set violation kinds; the driver's `protected_change` refuses each one.
NOT_A_FIXTURE_FILE = "NOT_A_FIXTURE_FILE"
PROTECTED_FILE = "PROTECTED_FILE"
TOO_LARGE = "TOO_LARGE"
_MAX_PATH_CHARS = 200

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*$")
_MARKER = re.compile(r"^[\s#>*_-]*FILE[\s*_]*:[\s*_]*`?([^\s`*]+)`?[\s*_]*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Extraction:
    """What the rule found: `files` is None exactly when nothing was extractable."""

    rule: str | None
    files: dict[str, str] | None

    @property
    def status(self) -> str:
        return NO_EXTRACTABLE_CODE if self.files is None else EXTRACTED


def _closes(line: str, fence: str) -> bool:
    return re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}[ \t]*", line) is not None


def _path(raw: str) -> str:
    return raw[2:] if raw.startswith("./") else raw


def blocks(text: str) -> list[tuple[str | None, str, str]]:
    """Every closed fenced block in order: (bound path or None, info string, content)."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    found: list[tuple[str | None, str, str]] = []
    pending: str | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        fence = _FENCE.match(line)
        if fence is not None:
            close = next((n for n in range(index + 1, len(lines)) if _closes(lines[n], fence.group(1))), None)
            if close is None:
                break
            body = "\n".join(lines[index + 1:close])
            found.append((pending, fence.group(2).lower(), body + "\n" if body else ""))
            pending = None
            index = close + 1
            continue
        marker = _MARKER.match(line)
        if marker is not None:
            pending = _path(marker.group(1))
        elif line.strip():
            pending = None
        index += 1
    return found


def extract(text: str, allowed_writes: tuple[str, ...] | list[str]) -> Extraction:
    """Apply the rule to one reply."""
    found = blocks(text)
    marked = {path: content for path, _info, content in found if path is not None}
    if marked:
        return Extraction(FILE_MARKER, marked)
    if len(allowed_writes) == 1:
        python = [content for _path, info, content in found if info in PYTHON_INFO]
        if python:
            return Extraction(SINGLE_FILE_LAST_BLOCK, {allowed_writes[0]: python[-1]})
    return Extraction(None, None)


def violations(files: Mapping[str, str], fixture: Mapping[str, str], allowed_writes, max_chars: int) -> list[dict[str, Any]]:
    """The extracted files the sandbox will refuse, the same rule as the driver's `protected_change`."""
    allowed = set(allowed_writes)
    found = []
    for path in sorted(files):
        if path not in fixture:
            kind = NOT_A_FIXTURE_FILE
        elif len(files[path]) > max_chars:
            kind = TOO_LARGE
        elif path not in allowed and files[path] != fixture[path]:
            kind = PROTECTED_FILE
        else:
            continue
        found.append({"path": path[:_MAX_PATH_CHARS], "kind": kind})
    return found
