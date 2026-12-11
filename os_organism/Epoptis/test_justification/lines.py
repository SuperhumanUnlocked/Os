"""Physical line classification, copied from the test-quality Baseline's counting rule.

The Baseline's before-numbers were counted with exactly these functions, so the
after-numbers must be too: a different classifier (scc, tokei) disagrees on
docstrings and multi-line strings and would turn a counting change into a
fake saving. Only names differ from the Baseline copy (lint); do not
"improve" the logic here, change the Baseline rule first.
"""

from __future__ import annotations

import io
import tokenize
from pathlib import Path

KINDS = ("code", "comment", "blank")


def classify_py(text):
    """Per physical line: blank (whitespace only), comment (only comment/docstring tokens), else code."""
    lines = text.splitlines()
    kinds = ["blank" if not line.strip() else None for line in lines]
    code = set()
    doc = set()
    prev = tokenize.NEWLINE
    toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    for i, t in enumerate(toks):
        if t.type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                      tokenize.COMMENT, tokenize.ENDMARKER):
            if t.type not in (tokenize.NL, tokenize.COMMENT):
                prev = t.type
            continue
        is_doc = False
        if t.type == tokenize.STRING and prev in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            j = i + 1
            while j < len(toks) and toks[j].type in (tokenize.COMMENT, tokenize.NL):
                j += 1
            is_doc = j < len(toks) and toks[j].type in (tokenize.NEWLINE, tokenize.ENDMARKER)
        target = doc if is_doc else code
        target.update(range(t.start[0], t.end[0] + 1))
        prev = t.type
    out = {"code": 0, "comment": 0, "blank": 0}
    for n, k in enumerate(kinds, 1):
        if k is None:
            k = "code" if n in code else "comment"  # comment-only lines and docstring lines
        out[k] += 1
    return out


def classify_other(text):
    lines = text.splitlines()
    blank = sum(1 for line in lines if not line.strip())
    return {"code": len(lines) - blank, "comment": 0, "blank": blank}


def count_bytes(raw: bytes, name: str):
    """The Baseline `count` on bytes already read: None for NUL-bearing or non-UTF-8 files."""
    if b"\0" in raw:
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    try:
        return classify_py(text) if name.endswith(".py") else classify_other(text)
    except (tokenize.TokenError, SyntaxError, IndentationError):
        # A file the tokenizer refuses is reported unclassifiable, never guessed.
        return None


def count(path: Path):
    return count_bytes(Path(path).read_bytes(), str(path))


def zero() -> dict[str, int]:
    return {"files": 0, "lines": 0, "code": 0, "comment": 0, "blank": 0}


def add(acc: dict[str, int], c: dict[str, int]) -> None:
    for k in KINDS:
        acc[k] += c[k]
    acc["files"] += 1
    acc["lines"] += c["code"] + c["comment"] + c["blank"]
