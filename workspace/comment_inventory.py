"""Comment Cleanup — Phase A Inventory Scanner.

Read-only. Scans the in-scope Gepetto/Spark codebase for comments,
docstrings, and dict/assignment string literals that look like tool- or
system-facing text. Classifies each finding as PROTECTED (never touch) or
CANDIDATE (compression discussion in Phase C). Writes a ranked CSV + a
markdown summary. Makes no changes to any scanned file.

Usage (run from D:\\Lab, i.e. repo root containing Gepetto/ and Spark/):
    python comment_inventory.py
    python comment_inventory.py --root D:\\Lab --out inventory_out

stdlib only — no dependencies to install.
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import re
import tokenize
from dataclasses import dataclass, asdict
from pathlib import Path

# ---------------------------------------------------------------------------
# Scope (Pass 0 plan §1.1 / §1.2)
# ---------------------------------------------------------------------------

INCLUDE_ROOTS = [
    "Gepetto/EC",
    "Gepetto/M2",
    "Gepetto/MK",
    "Gepetto/persistence",
    "Gepetto/config",
    "Gepetto/Epoptis",
    "Gepetto/tests",
    "Spark/agent/app",
    "Spark/profiles",
]

EXCLUDE_DIR_NAMES = {
    "__pycache__", ".git", "venv", ".venv", "node_modules",
    ".pytest_cache", "Z_Archiv", "Knowledgebase", "Spike",
}

EXCLUDE_PATH_SUBSTRINGS = [
    "/Spark/tools/",           # §6.3 — out of scope
    "FACT_SHEET.md",           # separate future agent
]

PY_EXT = {".py"}
WEB_EXT = {".js", ".html"}
SH_EXT = {".sh"}

# Field / name patterns that mark a string literal as tool- or system-facing.
# Confirmed real pattern (Gepetto/EC/contracts/tool_catalog.py): dict values
# under keys like worker_description / mcp_docstring / description.
PROTECTED_KEY_PATTERN = re.compile(
    r"(description|docstring|prompt|system_message|system_prompt)", re.IGNORECASE
)
PROTECTED_NAME_PATTERN = re.compile(
    r"(SYSTEM_PROMPT|_DESCRIPTION|DOCSTRING|SYSTEM_MESSAGE)", re.IGNORECASE
)

V14_HEADER_START = re.compile(r"^\s*#\s*---\s*$")

# Tooling directives (type: ignore | noqa | pylint | nosec | fmt | pragma | mypy
# | ruff | isort | coverage). Syntactically comments, semantically functional —
# cutting them breaks CI. Exempt like the header block. (Triangle: Gemini #2.)
DIRECTIVE_PATTERN = re.compile(
    r"#\s*(type:\s*ignore|noqa|pylint:|nosec|fmt:\s*(on|off|skip)|pragma:|"
    r"mypy:|ruff:|isort:|coverage:)",
    re.IGNORECASE,
)

MAX_PREVIEW = 120


@dataclass
class Finding:
    file: str
    line: int
    construct: str            # docstring | inline_comment | dict_value | assigned_string | header
    length_chars: int
    protected: bool
    protection_reason: str    # "" if not protected
    preview: str


def _one_line_preview(text: str, limit: int = MAX_PREVIEW) -> str:
    flat = " ".join(text.strip().split())
    return flat[:limit] + ("..." if len(flat) > limit else "")


def _is_excluded(path: Path, root: Path) -> bool:
    rel = path.relative_to(root).as_posix()
    if any(sub.strip("/") in rel for sub in EXCLUDE_PATH_SUBSTRINGS):
        return True
    for part in path.parts:
        if part in EXCLUDE_DIR_NAMES:
            return True
    return False


# ---------------------------------------------------------------------------
# V1.4 header detection (master.md §2 Comment Rule — always exempt)
# ---------------------------------------------------------------------------

def _header_line_range(lines: list[str]) -> tuple[int, int] | None:
    """Return (start_line, end_line) 1-indexed of a leading '# --- ... # ---'
    block, if the file opens with one. None otherwise."""
    i = 0
    while i < len(lines) and lines[i].strip() == "":
        i += 1
    if i >= len(lines) or not V14_HEADER_START.match(lines[i]):
        return None
    start = i + 1
    j = i + 1
    while j < len(lines):
        if V14_HEADER_START.match(lines[j]):
            return start, j + 1
        j += 1
    return None


# ---------------------------------------------------------------------------
# Python scanning
# ---------------------------------------------------------------------------

def _dict_key_name(node: ast.AST) -> str | None:
    """If `node` is a string-constant value inside a Dict literal, return the
    sibling key's string (best-effort — walks ast.Dict directly)."""
    return getattr(node, "_gepetto_key_hint", None)


def _annotate_dict_key_hints(tree: ast.AST) -> None:
    """Pre-pass: for every Dict node, stash a hint on each string-constant
    value pointing at its key name, so the visitor can classify it later."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    if isinstance(v, ast.Constant) and isinstance(v.value, str):
                        v._gepetto_key_hint = k.value  # type: ignore[attr-defined]


def scan_python_file(path: Path, rel: str) -> list[Finding]:
    findings: list[Finding] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings
    lines = raw.splitlines()

    header_range = _header_line_range(lines)

    # --- docstrings + dict-value / assigned-name strings via AST ---
    try:
        tree = ast.parse(raw)
    except SyntaxError:
        tree = None

    if tree is not None:
        _annotate_dict_key_hints(tree)

        for node in ast.walk(tree):
            # Module / function / class docstrings
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc:
                    lineno = getattr(node, "body", [None])[0]
                    line = getattr(lineno, "lineno", getattr(node, "lineno", 1))
                    has_decorator = bool(getattr(node, "decorator_list", []))
                    protected = has_decorator
                    reason = "decorator-attached (possible tool/framework consumption)" if has_decorator else ""
                    findings.append(Finding(
                        file=rel, line=line, construct="docstring",
                        length_chars=len(doc), protected=protected,
                        protection_reason=reason, preview=_one_line_preview(doc),
                    ))

            # Dict-value strings tagged with a protected-looking key
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                key_hint = _dict_key_name(node)
                if key_hint and PROTECTED_KEY_PATTERN.search(key_hint) and len(node.value) > 20:
                    findings.append(Finding(
                        file=rel, line=node.lineno, construct="dict_value",
                        length_chars=len(node.value), protected=True,
                        protection_reason=f"dict key matches protected pattern: '{key_hint}'",
                        preview=_one_line_preview(node.value),
                    ))

            # Assigned strings with protected-looking names (SYSTEM_PROMPT = "...")
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                tgt = node.targets[0]
                if isinstance(tgt, ast.Name) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    if PROTECTED_NAME_PATTERN.search(tgt.id) and len(node.value.value) > 20:
                        findings.append(Finding(
                            file=rel, line=node.lineno, construct="assigned_string",
                            length_chars=len(node.value.value), protected=True,
                            protection_reason=f"assigned name matches protected pattern: '{tgt.id}'",
                            preview=_one_line_preview(node.value.value),
                        ))

    # --- inline `#` comments via tokenize ---
    try:
        with open(path, "rb") as f:
            for tok in tokenize.tokenize(f.readline):
                if tok.type == tokenize.COMMENT:
                    text = tok.string.strip()
                    if text.startswith("#!"):
                        continue
                    if DIRECTIVE_PATTERN.match(text):
                        continue  # linter/type directive — functional, exempt
                    line = tok.start[0]
                    if header_range and header_range[0] <= line <= header_range[1]:
                        findings.append(Finding(
                            file=rel, line=line, construct="header",
                            length_chars=len(text), protected=True,
                            protection_reason="V1.4 header block (master.md exempt)",
                            preview=_one_line_preview(text),
                        ))
                        continue
                    findings.append(Finding(
                        file=rel, line=line, construct="inline_comment",
                        length_chars=len(text), protected=False,
                        protection_reason="", preview=_one_line_preview(text),
                    ))
    except (tokenize.TokenError, SyntaxError, IndentationError):
        pass

    return findings


# ---------------------------------------------------------------------------
# JS / HTML scanning (regex-based — comments only, no tool/system heuristic
# yet; flag everything as CANDIDATE, review during Phase C)
# ---------------------------------------------------------------------------

BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
LINE_COMMENT_RE = re.compile(r"//[^\n]*")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def scan_web_file(path: Path, rel: str) -> list[Finding]:
    findings: list[Finding] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings

    patterns = [HTML_COMMENT_RE] if path.suffix == ".html" else [BLOCK_COMMENT_RE, LINE_COMMENT_RE]
    for pat in patterns:
        for m in pat.finditer(raw):
            line = raw.count("\n", 0, m.start()) + 1
            text = m.group(0)
            findings.append(Finding(
                file=rel, line=line, construct="inline_comment",
                length_chars=len(text), protected=False,
                protection_reason="", preview=_one_line_preview(text),
            ))
    return findings


# ---------------------------------------------------------------------------
# Shell scanning (regex-based)
# ---------------------------------------------------------------------------

def scan_shell_file(path: Path, rel: str) -> list[Finding]:
    findings: list[Finding] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return findings
    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("#") and not stripped.startswith("#!"):
            if DIRECTIVE_PATTERN.match(stripped):
                continue  # shellcheck/directive — functional, exempt
            findings.append(Finding(
                file=rel, line=i, construct="inline_comment",
                length_chars=len(stripped), protected=False,
                protection_reason="", preview=_one_line_preview(stripped),
            ))
    return findings


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def scan_root(root: Path) -> list[Finding]:
    all_findings: list[Finding] = []
    for include in INCLUDE_ROOTS:
        base = root / include
        if not base.exists():
            print(f"[skip] {include} not found under {root}")
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if _is_excluded(path, root):
                continue
            rel = path.relative_to(root).as_posix()
            suffix = path.suffix.lower()
            if suffix in PY_EXT:
                all_findings.extend(scan_python_file(path, rel))
            elif suffix in WEB_EXT:
                all_findings.extend(scan_web_file(path, rel))
            elif suffix in SH_EXT:
                all_findings.extend(scan_shell_file(path, rel))
    return all_findings


def write_csv(findings: list[Finding], out_path: Path) -> None:
    findings_sorted = sorted(findings, key=lambda f: f.length_chars, reverse=True)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(findings_sorted[0]).keys()) if findings_sorted else
                                 ["file", "line", "construct", "length_chars", "protected", "protection_reason", "preview"])
        writer.writeheader()
        for finding in findings_sorted:
            writer.writerow(asdict(finding))


def write_json(findings: list[Finding], out_path: Path) -> None:
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump([asdict(x) for x in findings], f, indent=2)


def write_summary_md(findings: list[Finding], out_path: Path) -> None:
    candidates = [x for x in findings if not x.protected and x.construct != "header"]
    protected = [x for x in findings if x.protected]

    per_file: dict[str, int] = {}
    for x in candidates:
        per_file[x.file] = per_file.get(x.file, 0) + x.length_chars

    per_module: dict[str, int] = {}
    for x in candidates:
        top = "/".join(x.file.split("/")[:2])
        per_module[top] = per_module.get(top, 0) + x.length_chars

    top_files = sorted(per_file.items(), key=lambda kv: kv[1], reverse=True)[:30]
    top_modules = sorted(per_module.items(), key=lambda kv: kv[1], reverse=True)

    lines = []
    lines.append("# Comment Inventory — Phase A Summary\n")
    lines.append(f"Total findings: {len(findings)}  |  Candidates: {len(candidates)}  |  Protected: {len(protected)}\n")
    lines.append(f"Total candidate chars: {sum(per_file.values()):,}\n")

    lines.append("\n## By Module (candidate chars, descending)\n")
    lines.append("| Module | Candidate Chars |")
    lines.append("|---|---|")
    for mod, total in top_modules:
        lines.append(f"| {mod} | {total:,} |")

    lines.append("\n## Top 30 Files (candidate chars, descending)\n")
    lines.append("| File | Candidate Chars |")
    lines.append("|---|---|")
    for file, total in top_files:
        lines.append(f"| `{file}` | {total:,} |")

    lines.append("\n## Protected Findings (do not touch — Phase C reviews these for the registry, §6.4)\n")
    lines.append("| File | Line | Construct | Reason | Preview |")
    lines.append("|---|---|---|---|---|")
    for x in sorted(protected, key=lambda f: f.file):
        if x.construct == "header":
            continue
        lines.append(f"| `{x.file}` | {x.line} | {x.construct} | {x.protection_reason} | {x.preview} |")

    out_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="Repo root (containing Gepetto/ and Spark/). Default: current dir.")
    parser.add_argument("--out", default="Gepetto/var/comment_inventory", help="Output directory. Default: Gepetto/var/comment_inventory (gitignored transient output)")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Scanning {root} ...")
    findings = scan_root(root)
    print(f"Found {len(findings)} comment/docstring/string constructs.")

    write_csv(findings, out_dir / "findings.csv")
    write_json(findings, out_dir / "findings.json")
    write_summary_md(findings, out_dir / "SUMMARY.md")

    print(f"Written: {out_dir / 'findings.csv'}")
    print(f"Written: {out_dir / 'findings.json'}")
    print(f"Written: {out_dir / 'SUMMARY.md'}")


if __name__ == "__main__":
    main()
