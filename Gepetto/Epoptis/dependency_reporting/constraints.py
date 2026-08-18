# ---
# Header_Standard: "V1.4"
# Title: "Declared Constraint Join"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Constraints"
# FilePath: "Gepetto/Epoptis/dependency_reporting/constraints.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Reads declared constraint VALUES live from the files the manifest cites, so no constraint is ever copied into a second place where it could diverge."
# DocID: "e1f506219e3557d5a15254e4b97eafe0"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Live join of ``declared_constraints`` references to their current values.

The manifest deliberately stores *references* — ``pyproject.toml:31`` — and
never the constraint text. This module is the other half of that decision: it
opens the cited file at report time and reads what is actually there. A stale
constraint in a report is therefore impossible; the worst case is a reference
that no longer resolves, which is reported as such.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_REF = re.compile(r"^(?P<file>[^:]+?)(?::(?P<line>\d+))?$")


@dataclass(frozen=True)
class DeclaredConstraint:
    source: str
    field: str
    value: str | None
    resolved: bool
    note: str | None = None


def _read_line(path: Path, lineno: int) -> str | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()
    return None


def _tomllib_lookup(path: Path, field: str) -> str | None:
    """Best-effort structured read for the two pyproject fields we cite."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return None
    if "requires-python" in field:
        value = data.get("project", {}).get("requires-python")
        return str(value) if value is not None else None
    if "required-version" in field:
        value = data.get("tool", {}).get("uv", {}).get("required-version")
        return str(value) if value is not None else None
    return None


def resolve_constraint(entry: dict[str, Any], repo_root: Path) -> DeclaredConstraint:
    """Resolve one ``declared_constraints`` entry to its live value."""
    source = str(entry.get("source", ""))
    field = str(entry.get("field", ""))
    match = _REF.match(source)
    if not match:
        return DeclaredConstraint(source, field, None, False, "unparseable source reference")

    rel = match.group("file")
    path = repo_root / rel
    if not path.is_file():
        return DeclaredConstraint(source, field, None, False, "cited file does not exist")

    # A structured read beats a line read where we have one: it survives the
    # file being reformatted, which a pinned line number does not.
    if path.name == "pyproject.toml":
        value = _tomllib_lookup(path, field)
        if value is not None:
            return DeclaredConstraint(source, field, value, True)

    if path.name == ".python-version":
        text = path.read_text(encoding="utf-8").strip()
        return DeclaredConstraint(source, field, text or None, bool(text))

    lineno = match.group("line")
    if lineno is None:
        return DeclaredConstraint(source, field, None, False, "whole-file reference; no single value to read")

    line = _read_line(path, int(lineno))
    if line is None:
        return DeclaredConstraint(source, field, None, False, f"line {lineno} is out of range")
    return DeclaredConstraint(source, field, line, True)


def resolve_all(row: dict[str, Any], repo_root: Path) -> list[DeclaredConstraint]:
    return [resolve_constraint(e, repo_root) for e in row.get("declared_constraints", [])]


_PIN = re.compile(r"^\d+(?:\.\d+)*$")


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
        if not c.resolved or c.value is None:
            continue
        if "pin" not in c.field and "interpreter" not in c.field:
            continue
        if not _PIN.match(c.value.strip()):
            continue
        verdict = "conforms"
        if c.value.strip() != installed.strip():
            reasons.append(f"{c.source} pins {c.value.strip()}, installed is {installed.strip()}")
            return "violates", reasons
    if verdict == "no-declaration":
        return "no-declaration", ["only range expressions declared; ranges are not evaluated here"]
    return verdict, reasons
