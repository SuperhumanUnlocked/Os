"""Live join of ``declared_constraints`` references to their current values.

The manifest deliberately stores *references* and never the constraint text.
This module is the other half of that decision: it opens the cited file at report
time and reads what is actually there. A stale constraint in a report is
therefore impossible; the worst case is a reference that no longer resolves,
which is reported as such.

**BL-133 AP-2 (OD3): the reference is an anchor, and a line number is not one.**
A citation used to be ``pyproject.toml:31``. That form was false in five of the
manifest's twenty-one entries by the time BL-132 audited it, and the failure mode
is the reason: a line number is a claim about a file's *shape*, so any edit above
it silently repoints the citation at unrelated text. It does not break — it lies,
and it lies quietly, which is worse than a reference that cannot resolve at all.

Three anchor kinds replace it, and each is verifiable by machine:

``key``
    A dotted key path into a file that parses — TOML or JSON. The strongest form,
    because it survives any reformatting of the file, and the only thing that can
    invalidate it is the key genuinely going away.
``text``
    A verbatim substring that must occur **exactly once** in the cited file. For
    files nothing parses (``.ps1``, ``.md``). Ambiguity is a failure rather than a
    first-match, because "the first of several" is precisely the kind of quiet
    wrong answer the line numbers gave. The snippet identifies the declaration
    *site* and excludes the declared *value*, so the manifest still stores no
    constraint text.
``whole_file``
    The file's entire content is the value (``.python-version``).

No anchor at all is a fourth, deliberate state: the fact is the file's existence
or a whole-file property with no single value to read. Those entries are reported
``unanchored`` and never ``verified`` — an anchor that cannot be checked must not
be presented as one that passed.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Anchor verification outcomes. Three, not two: an entry that makes no locatable
# claim is neither proven nor broken, and collapsing it into either would be a
# statement the evidence does not support.
ANCHOR_VERIFIED = "verified"
ANCHOR_UNANCHORED = "unanchored"
ANCHOR_FAILED = "failed"

_ANCHOR_KINDS = ("key", "text", "whole_file")


#: The code package the manifest's ``source`` paths are written under: the
#: package of this code. In an observed tree of another layout (BL-205) such a
#: path is read below that tree's own package instead.
MANIFEST_PACKAGE = __name__.split(".", 1)[0]


def cited_path(source: str, repo_root: Path, package_root: Path | None = None) -> Path:
    """Where a manifest ``source`` lies in the observed tree.

    A path below :data:`MANIFEST_PACKAGE` is read below ``package_root``, the
    observed tree's package directory from its validated layout; every other
    path, and every path when no package root was resolved, below ``repo_root``.
    """
    head, _, rest = source.partition("/")
    if package_root is not None and head == MANIFEST_PACKAGE and rest:
        return Path(package_root) / rest
    return Path(repo_root) / source


class AnchorError(ValueError):
    """An anchor is malformed. Raised by the loader's check, never at read time."""


@dataclass(frozen=True)
class DeclaredConstraint:
    source: str
    field: str
    value: str | None
    resolved: bool
    note: str | None = None


@dataclass(frozen=True)
class AnchorVerdict:
    """Whether one citation still points at the thing it names."""

    source: str
    field: str
    kind: str | None
    anchor: str | None
    status: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "field": self.field,
            "kind": self.kind,
            "anchor": self.anchor,
            "status": self.status,
            "detail": self.detail,
        }


def anchor_of(entry: dict[str, Any]) -> tuple[str | None, Any]:
    """The entry's anchor as ``(kind, value)``, or ``(None, None)``."""
    anchor = entry.get("anchor")
    if not anchor:
        return None, None
    if not isinstance(anchor, dict):
        raise AnchorError(f"anchor must be a mapping, got {type(anchor).__name__}")
    present = [k for k in _ANCHOR_KINDS if k in anchor]
    if len(present) != 1:
        raise AnchorError(
            f"an anchor declares exactly one of {list(_ANCHOR_KINDS)}; this one declares {present or 'none'}"
        )
    unknown = set(anchor) - set(_ANCHOR_KINDS)
    if unknown:
        raise AnchorError(f"unknown anchor key(s) {sorted(unknown)}")
    return present[0], anchor[present[0]]


def _structured(path: Path) -> dict[str, Any] | None:
    """Parse a file that parses. TOML and JSON are the two we cite."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if path.suffix == ".json":
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _lookup(document: dict[str, Any], key: str) -> Any:
    value: Any = document
    for part in key.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _text_matches(path: Path, needle: str) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [line.strip() for line in lines if needle in line]


def resolve_constraint(
    entry: dict[str, Any], repo_root: Path, package_root: Path | None = None
) -> DeclaredConstraint:
    """Resolve one ``declared_constraints`` entry to its live value."""
    source = str(entry.get("source", ""))
    field = str(entry.get("field", ""))
    path = cited_path(source, repo_root, package_root)

    try:
        kind, anchor = anchor_of(entry)
    except AnchorError as exc:
        return DeclaredConstraint(source, field, None, False, f"malformed anchor: {exc}")

    if not path.is_file():
        return DeclaredConstraint(source, field, None, False, "cited file does not exist")

    if kind is None:
        return DeclaredConstraint(
            source, field, None, False, _UNANCHORED_NOTE
        )

    if kind == "whole_file":
        text = path.read_text(encoding="utf-8").strip()
        return DeclaredConstraint(source, field, text or None, bool(text))

    if kind == "key":
        document = _structured(path)
        if document is None:
            return DeclaredConstraint(source, field, None, False, "cited file does not parse")
        value = _lookup(document, str(anchor))
        if value is None:
            return DeclaredConstraint(source, field, None, False, f"key {anchor!r} is absent")
        return DeclaredConstraint(source, field, str(value), True)

    # kind == "text". The whole matched line is the value — located by content
    # rather than by position.
    matches = _text_matches(path, str(anchor))
    if not matches:
        return DeclaredConstraint(source, field, None, False, f"anchor text {anchor!r} is not in the file")
    if len(matches) > 1:
        return DeclaredConstraint(
            source, field, None, False, f"anchor text {anchor!r} matches {len(matches)} lines; it must match one"
        )
    return DeclaredConstraint(source, field, matches[0], True)


def verify_anchor(entry: dict[str, Any], repo_root: Path, package_root: Path | None = None) -> AnchorVerdict:
    """Prove that one citation still points at what it names.

    Separate from :func:`resolve_constraint` on purpose. Resolution asks "what
    does this say now" and degrades to ``unresolved`` for several unrelated
    reasons; verification asks the narrower question "does this anchor still
    hold", and its answer is the one a gate can act on.
    """
    source = str(entry.get("source", ""))
    field = str(entry.get("field", ""))
    path = cited_path(source, repo_root, package_root)

    try:
        kind, anchor = anchor_of(entry)
    except AnchorError as exc:
        return AnchorVerdict(source, field, None, None, ANCHOR_FAILED, f"malformed anchor: {exc}")

    text_anchor = None if anchor is None else str(anchor)
    if not path.is_file():
        return AnchorVerdict(source, field, kind, text_anchor, ANCHOR_FAILED, "cited file does not exist")

    if kind is None:
        return AnchorVerdict(
            source,
            field,
            None,
            None,
            ANCHOR_UNANCHORED,
            "no anchor: the cited file exists and this entry names no single value in it",
        )

    resolved = resolve_constraint(entry, repo_root, package_root)
    if resolved.resolved:
        return AnchorVerdict(source, field, kind, text_anchor, ANCHOR_VERIFIED, "anchor resolves")
    return AnchorVerdict(source, field, kind, text_anchor, ANCHOR_FAILED, resolved.note or "did not resolve")


def verify_integrity_provenance(
    row: dict[str, Any], repo_root: Path, package_root: Path | None = None
) -> AnchorVerdict | None:
    """``expected_sha.provenance`` is an anchor too, and is checked like one.

    It is located by ``artifact_name``, which must occur exactly once in the cited
    digest file. The line number this replaced would have moved the first time the
    vendor published one more platform.
    """
    pinned = row.get("expected_sha")
    if not pinned or not pinned.get("provenance"):
        return None
    source = str(pinned["provenance"])
    field = f"expected_sha for {pinned.get('artifact_name')!r}"
    # Not every digest comes from a file in this repository. Caddy's comes from a
    # winget manifest, which this check cannot open and must not pretend to have
    # checked: an external provenance is `unanchored`, not `failed`. Failure is
    # reserved for a citation that names a repository location and is wrong about
    # it — the two must not read alike.
    path = cited_path(source, repo_root, package_root)
    if not path.is_file():
        return AnchorVerdict(
            source,
            field,
            None,
            None,
            ANCHOR_UNANCHORED,
            "provenance names a source outside this repository; not checkable from here",
        )

    name = pinned.get("artifact_name")
    if not name:
        return AnchorVerdict(
            source, field, None, None, ANCHOR_UNANCHORED, "no artifact_name to locate the digest line by"
        )
    matches = _text_matches(path, str(name))
    if len(matches) != 1:
        return AnchorVerdict(
            source, field, "text", str(name), ANCHOR_FAILED,
            f"artifact_name matches {len(matches)} lines; it must match one",
        )
    return AnchorVerdict(source, field, "text", str(name), ANCHOR_VERIFIED, "digest line located by artifact name")


def verify_all(
    rows: tuple[dict[str, Any], ...] | list[dict[str, Any]], repo_root: Path, package_root: Path | None = None
) -> list[dict[str, Any]]:
    """Every anchor in the manifest, with the row it belongs to."""
    out: list[dict[str, Any]] = []
    for row in rows:
        for entry in row.get("declared_constraints", []):
            out.append({"row": row["id"], **verify_anchor(entry, repo_root, package_root).to_dict()})
        integrity = verify_integrity_provenance(row, repo_root, package_root)
        if integrity is not None:
            out.append({"row": row["id"], **integrity.to_dict()})
    return out


def resolve_all(row: dict[str, Any], repo_root: Path, package_root: Path | None = None) -> list[DeclaredConstraint]:
    return [resolve_constraint(e, repo_root, package_root) for e in row.get("declared_constraints", [])]


_PIN = re.compile(r"^\d+(?:\.\d+)*$")

_UNANCHORED_NOTE = "whole-file reference; no single value to read"

# What one declared constraint contributes to ``comparison_declared``. A row
# without any constraint has none of these: it declares nothing.
DECLARED_EXACT_PIN = "exact-pin"
DECLARED_NOT_EVALUATED = "recorded-not-evaluated"
DECLARED_UNRESOLVED = "unresolved-anchor"
DECLARED_UNANCHORED = "whole-file-reference"


_NOT_JUDGED = {
    DECLARED_NOT_EVALUATED: "recorded; floors and ranges are not evaluated here",
    DECLARED_UNRESOLVED: "the anchor did not resolve",
    DECLARED_UNANCHORED: "names a whole file, no single value",
}


def constraint_state(c: DeclaredConstraint) -> str:
    """Which kind of declaration this is; only an exact pin is ever compared."""
    if not c.resolved or c.value is None:
        return DECLARED_UNANCHORED if c.note == _UNANCHORED_NOTE else DECLARED_UNRESOLVED
    if ("pin" in c.field or "interpreter" in c.field) and _PIN.match(c.value.strip()):
        return DECLARED_EXACT_PIN
    return DECLARED_NOT_EVALUATED


def evaluate_declared(
    installed: str | None,
    constraints: list[DeclaredConstraint],
) -> tuple[str, list[str]]:
    """Verdict for ``comparison_declared`` plus the reasons behind it.

    Only exact pins are evaluated. Range expressions (``>=3.14,<3.15``) are
    reported as observed but not judged: deciding whether an installed version
    satisfies a PEP 440 specifier is a resolver's job, and this reporter is
    forbidden from being a second resolver.
    """
    if not constraints:
        return "no-declaration", []
    if installed is None:
        return "unknown", ["installed version unavailable"]

    reasons: list[str] = []
    verdict = "no-declaration"
    for c in constraints:
        if c.value is None or constraint_state(c) != DECLARED_EXACT_PIN:
            continue
        verdict = "conforms"
        if c.value.strip() != installed.strip():
            reasons.append(f"{c.source} pins {c.value.strip()}, installed is {installed.strip()}")
            return "violates", reasons
    if verdict == "no-declaration":
        return "no-declaration", [f"{c.source} {c.field}: {_NOT_JUDGED[constraint_state(c)]}" for c in constraints]
    return verdict, reasons
