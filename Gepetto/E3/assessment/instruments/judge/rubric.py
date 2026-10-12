"""Versioned rubrics: `rubrics/<name>/<version>.md`, digest = content hash.

A rubric file opens with a front-matter block that declares its closed
verdict set:

    ---
    rubric: <name>
    version: v<n>
    verdicts: [PASS, FAIL]
    description: <optional one line>
    ---
    <the rubric text the Judge reads>

Loading never raises on a defective rubric: the defect is carried on the
`Rubric` and every provider turns it into `JUDGE_RUBRIC_INVALID` (GEPETTO), so
a broken rubric is a Gepetto fact, never the Subject's failure. The digest is
over the file's bytes as stored (`*.md eol=lf`), defect or not.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

RUBRICS_ROOT = Path(__file__).resolve().parent / "rubrics"

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
_VERSION = re.compile(r"v[1-9][0-9]*")
_VERDICT = re.compile(r"[A-Z][A-Z0-9_]*")
_KEYS = {"rubric", "version", "verdicts", "description"}
_REQUIRED = {"rubric", "version", "verdicts"}


@dataclass(frozen=True, slots=True)
class Rubric:
    name: str
    version: str
    digest: str
    verdicts: tuple[str, ...]
    body: str
    defect: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.name}/{self.version}"


def content_digest(content: bytes) -> str:
    return f"sha256:{hashlib.sha256(content).hexdigest()}"


def _defect(content: bytes, name: str, version: str) -> tuple[tuple[str, ...], str, str | None]:
    """`(verdicts, body, defect)`; the defect is a deterministic token."""
    if not _NAME.fullmatch(name) or not _VERSION.fullmatch(version):
        return (), "", "RUBRIC_REF_INVALID"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return (), "", "RUBRIC_NOT_UTF8"
    if "\r" in text:
        return (), "", "RUBRIC_NOT_LF"
    if not text.startswith("---\n"):
        return (), "", "FRONT_MATTER_MISSING"
    head, separator, body = text[4:].partition("\n---\n")
    if not separator:
        return (), "", "FRONT_MATTER_UNTERMINATED"
    try:
        meta = yaml.safe_load(head)
    except yaml.YAMLError:
        return (), "", "FRONT_MATTER_NOT_YAML"
    if isinstance(meta, dict) and "verdicts" not in meta:
        return (), "", "VERDICT_SET_UNDECLARED"
    if not isinstance(meta, dict) or not _REQUIRED <= set(meta) or not set(meta) <= _KEYS:
        return (), "", "FRONT_MATTER_KEYS"
    if meta["rubric"] != name or meta["version"] != version:
        return (), "", "FRONT_MATTER_REF_MISMATCH"
    verdicts = meta["verdicts"]
    if (not isinstance(verdicts, list) or len(verdicts) < 2 or len(set(verdicts)) != len(verdicts)
            or not all(isinstance(item, str) and _VERDICT.fullmatch(item) for item in verdicts)):
        return (), "", "VERDICT_SET_INVALID"
    if not body.strip():
        return tuple(verdicts), "", "BODY_EMPTY"
    return tuple(verdicts), body, None


def parse_rubric(name: str, version: str, content: bytes) -> Rubric:
    verdicts, body, defect = _defect(content, name, version)
    return Rubric(name, version, content_digest(content), verdicts, body, defect)


def split_ref(ref: str) -> tuple[str, str]:
    """`name@1` or `name@v1` -> `(name, "v1")`; ValueError on anything else."""
    name, separator, version = ref.partition("@") if isinstance(ref, str) else ("", "", "")
    version = version if version.startswith("v") else f"v{version}"
    if not separator or not _NAME.fullmatch(name) or not _VERSION.fullmatch(version):
        raise ValueError(f"rubric ref {ref!r} is not <name>@<version>")
    return name, version


def load_rubric(name: str, version: str, root: Path = RUBRICS_ROOT) -> Rubric:
    if not _NAME.fullmatch(name) or not _VERSION.fullmatch(version):
        return parse_rubric(name, version, b"")
    path = Path(root) / name / f"{version}.md"
    try:
        content = path.read_bytes()
    except OSError:
        return Rubric(name, version, content_digest(b""), (), "", "RUBRIC_FILE_MISSING")
    return parse_rubric(name, version, content)
