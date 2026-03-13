"""---
Header_Standard: "V1.3"
Title: "Ingestion Report Generator"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.CORDIS.Tools.Reporting"
FilePath: "Gepetto/CORDIS/tools/reporting.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: "Generate dry-run reports for ingestion CLI. Supports console (human-readable with ANSI colors) and JSON (machine-parseable) formats. Deterministic output with sorted files, TTY-aware coloring, and separate warnings/errors sections."
DocID: "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"
Visibility: "Visible"
Calls: ["Gepetto.CORDIS.DBWriter"]
DependsOn: ["pip:python@3.11+"]
Version: "1.0.0"
---"""

from __future__ import annotations
from typing import Literal, Optional
from datetime import datetime, UTC
import json
import sys
import shutil
import os
from collections import defaultdict

# Import from db_writer (Single Source of Truth)
try:
    # when running as package: python -m tools.reporting
    from .db_writer import IngestResult, Action  # type: ignore
except Exception:
    try:
        # when run from repo root: python tools/reporting.py
        from tools.db_writer import IngestResult, Action  # type: ignore
    except Exception:
        # Fallback for standalone testing
        from dataclasses import dataclass, field
        Action = Literal["created", "updated_full", "updated_meta", "skipped", "error"]
        @dataclass
        class IngestResult:
            file_path: str
            action: Action
            node_id: Optional[str] = None
            source_id: Optional[str] = None
            error: Optional[str] = None
            validation_issues: list[str] = field(default_factory=list)


# ANSI Color Codes
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    BLUE = "\033[94m"
    CYAN = "\033[96m"


def _should_use_color(force_color: bool, no_color: bool) -> bool:
    """Determine if ANSI colors should be used."""
    if no_color:
        return False
    if force_color:
        return True
    # Check NO_COLOR env var (standard convention)
    if os.environ.get("NO_COLOR"):
        return False
    # Auto-detect TTY
    return sys.stdout.isatty()


def _get_terminal_width() -> int:
    """Get terminal width with fallback."""
    try:
        return shutil.get_terminal_size(fallback=(100, 24)).columns
    except Exception:
        return 100


def _wrap_text(text: str, width: int, indent: int = 0) -> str:
    """Wrap text to terminal width with optional indentation."""
    if len(text) <= width:
        return text
    
    lines = []
    indent_str = " " * indent
    current_line = ""
    
    for word in text.split():
        test_line = f"{current_line} {word}" if current_line else word
        if len(test_line) <= width - indent:
            current_line = test_line
        else:
            if current_line:
                lines.append(indent_str + current_line)
            current_line = word
    
    if current_line:
        lines.append(indent_str + current_line)
    
    return "\n".join(lines)


def _group_errors_by_prefix(results: list[IngestResult]) -> dict[str, list[str]]:
    """Group error files by error message prefix (first 40 chars)."""
    groups = defaultdict(list)
    for r in results:
        if r.action == "error" and r.error:
            prefix = r.error[:40]
            if len(r.error) > 40:
                prefix += "..."
            groups[prefix].append(r.file_path)
    return dict(groups)


def _format_console(
    results: list[IngestResult],
    top_n: int,
    estimated_time_s: Optional[float],
    estimated_db_size_mb: Optional[float],
    use_color: bool,
    width: int,
    is_apply_mode: bool = False
) -> str:
    """Format results as human-readable console output."""
    
    # Helper for colored text
    def colorize(text: str, color: str) -> str:
        if not color:
            return text
        return f"{color}{text}{Colors.RESET}" if use_color else text
    
    # Wrapping parameters
    wrap_width = max(40, width)
    
    # Group results by action
    by_action = defaultdict(list)
    for r in results:
        by_action[r.action].append(r.file_path)
    
    # Sort files lexicographically
    for action in by_action:
        by_action[action].sort()
    
    # Compute counts
    counts = {
        "scanned": len(results),
        "created": len(by_action["created"]),
        "updated_full": len(by_action["updated_full"]),
        "updated_meta": len(by_action["updated_meta"]),
        "skipped": len(by_action["skipped"]),
        "errors": len(by_action["error"])
    }
    
    # Warnings (validation_issues on non-error files)
    warnings = [r for r in results if r.validation_issues and r.action != "error"]
    
    # Build lookup dict (O(n) instead of O(n^2))
    by_file_obj = {r.file_path: r for r in results}
    
    # Build report
    lines = []
    sep = "═" * width
    subsep = "─" * width
    
    # Header
    lines.append(sep)
    mode_text = "APPLY MODE" if is_apply_mode else "DRY-RUN"
    lines.append(colorize(f"📊 GEPETTO INGESTION REPORT ({mode_text})", Colors.BOLD))
    lines.append(sep)
    lines.append("")
    
    # Summary
    lines.append(colorize("📈 SUMMARY", Colors.BOLD))
    lines.append(subsep)
    lines.append(f"Files Scanned:           {counts['scanned']}")
    lines.append(colorize(f"✅ Would Create:          {counts['created']}", Colors.GREEN))
    lines.append(colorize(f"🔄 Would Update (content): {counts['updated_full']}", Colors.BLUE))
    lines.append(colorize(f"📝 Would Update (meta):    {counts['updated_meta']}", Colors.CYAN))
    lines.append(f"⏭️  Would Skip:            {counts['skipped']}")
    lines.append(colorize(f"❌ Errors:                 {counts['errors']}", Colors.RED))
    
    # Optional estimates
    if estimated_time_s is not None:
        lines.append(f"\n⏱️  Estimated Time:       {estimated_time_s:.1f}s")
    if estimated_db_size_mb is not None:
        lines.append(f"💾 Estimated DB Size:     +{estimated_db_size_mb:.1f} MB")
    
    lines.append("")
    
    # Helper for sections
    def add_section(title: str, action: str, emoji: str, color: str):
        files = by_action[action]
        if not files:
            return
        
        lines.append(sep)
        header = f"{emoji} {title}"
        if len(files) > top_n:
            header += f" ({len(files)} files, showing top {top_n})"
        else:
            header += f" ({len(files)} files)"
        lines.append(colorize(header, color) if color else header)
        lines.append(sep)
        
        for i, file in enumerate(files[:top_n], 1):
            wrapped = _wrap_text(f"{i}. {file}", wrap_width, indent=2)
            if "\n" in wrapped:
                lines.append(wrapped)
            else:
                lines.append(f"  {wrapped}")
        
        if len(files) > top_n:
            lines.append(colorize(f"  (+{len(files) - top_n} more)", Colors.YELLOW))
        
        lines.append("")
    
    # Sections
    add_section("WOULD CREATE", "created", "✅", Colors.GREEN)
    add_section("WOULD UPDATE - CONTENT", "updated_full", "🔄", Colors.BLUE)
    add_section("WOULD UPDATE - META/RENAME", "updated_meta", "📝", Colors.CYAN)
    add_section("WOULD SKIP", "skipped", "⏭️", "")
    
    # Errors (grouped by message prefix)
    if by_action["error"]:
        lines.append(sep)
        lines.append(colorize(f"❌ ERRORS ({counts['errors']} files)", Colors.RED))
        lines.append(sep)
        
        error_groups = _group_errors_by_prefix(results)
        for prefix, files in sorted(error_groups.items()):
            lines.append(colorize(f"[{prefix}] ({len(files)} files)", Colors.RED))
            for file in sorted(files):
                r = by_file_obj.get(file)
                lines.append(_wrap_text(f"  • {file}", wrap_width, indent=2))
                if r and r.error:
                    lines.append(_wrap_text(f"    → {r.error}", wrap_width, indent=4))
        lines.append("")
    
    # Warnings
    if warnings:
        lines.append(sep)
        lines.append(colorize(f"⚠️  WARNINGS ({len(warnings)} files)", Colors.YELLOW))
        lines.append(sep)
        
        for r in warnings:
            lines.append(colorize(f"  • {r.file_path}", Colors.YELLOW))
            for issue in r.validation_issues:
                lines.append(f"    - {issue}")
        lines.append("")
    
    # Footer
    if not results:
        lines.append(colorize("ℹ️  No files processed.", Colors.YELLOW))
    
    return "\n".join(lines)


def _format_json(
    results: list[IngestResult],
    estimated_time_s: Optional[float],
    estimated_db_size_mb: Optional[float],
    version: str,
    spec_rev: str,
    is_apply_mode: bool = False
) -> str:
    """Format results as machine-parseable JSON."""
    
    # Group by action
    by_action = defaultdict(list)
    for r in results:
        by_action[r.action].append(r.file_path)
    
    # Sort files
    for action in by_action:
        by_action[action].sort()
    
    # Build by_file map
    by_file = {}
    for r in results:
        by_file[r.file_path] = {
            "action": r.action,
            "issues": r.validation_issues
        }
        if r.error:
            by_file[r.file_path]["error"] = r.error
    
    # Build summary
    summary = {
        "files_scanned": len(results),
        "created": len(by_action["created"]),
        "updated_full": len(by_action["updated_full"]),
        "updated_meta": len(by_action["updated_meta"]),
        "skipped": len(by_action["skipped"]),
        "errors": len(by_action["error"])
    }
    
    if estimated_time_s is not None:
        summary["estimated_time_s"] = estimated_time_s
    if estimated_db_size_mb is not None:
        summary["estimated_db_size_mb"] = estimated_db_size_mb
    
    # Build final structure
    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "mode": "apply" if is_apply_mode else "dry_run",
        "version": version,
        "spec_rev": spec_rev,
        "summary": summary,
        "actions": {
            "created": by_action["created"],
            "updated_full": by_action["updated_full"],
            "updated_meta": by_action["updated_meta"],
            "skipped": by_action["skipped"],
            "error": by_action["error"]
        },
        "by_file": by_file
    }
    
    return json.dumps(report, indent=2, ensure_ascii=False)


def generate_report(
    results: list[IngestResult],
    *,
    format: Literal["console", "json"] = "console",
    output_file: Optional[str] = None,
    top_n: int = 10,
    estimated_time_s: Optional[float] = None,
    estimated_db_size_mb: Optional[float] = None,
    force_color: bool = False,
    no_color: bool = False,
    is_apply_mode: bool = False,
    version: str = "1.0",
    spec_rev: str = "Phase2B v0.3.4"
) -> str:
    """
    Generate ingestion report (console or JSON).
    
    Args:
        results: List of IngestResult from db_writer
        format: Output format ("console" or "json")
        output_file: Optional JSON file path
        top_n: Max files per category (default 10)
        estimated_time_s: Optional time estimate from caller
        estimated_db_size_mb: Optional size estimate from caller
        force_color: Force ANSI colors (override TTY detection)
        no_color: Disable ANSI colors (override force_color)
        version: Report schema version
        spec_rev: Spec revision reference
    
    Returns:
        Formatted report string (console) or JSON string
    """
    
    if format == "console":
        use_color = _should_use_color(force_color, no_color)
        width = _get_terminal_width()
        report = _format_console(
            results, top_n, estimated_time_s, estimated_db_size_mb, use_color, width, is_apply_mode
        )
    else:  # json
        report = _format_json(
            results, estimated_time_s, estimated_db_size_mb, version, spec_rev, is_apply_mode
        )
    
    # Write to file if requested (JSON only)
    if output_file and format == "json":
        try:
            with open(output_file, "w", encoding="utf-8") as f:
                f.write(report)
        except Exception as e:
            # Log error but still return report string
            print(f"Warning: Failed to write JSON to {output_file}: {e}", file=sys.stderr)
    
    return report


if __name__ == "__main__":
    # Smoke test
    test_results = [
        IngestResult("workspace/Status.md", "created", "n1", "s1"),
        IngestResult("workspace/Architecture.md", "created", "n2", "s2"),
        IngestResult("tools/file_scanner.py", "updated_full", "n3", "s3"),
        IngestResult("tools/header_parser.py", "updated_meta", "n4", "s4"),
        IngestResult(".gitignore", "skipped", "n5", "s5"),
        IngestResult(
            "docs/bad_header.md", 
            "error", 
            None, 
            None,
            error="Missing required field: Owner",
            validation_issues=["Owner missing", "Summary too long"]
        ),
        IngestResult(
            "workspace/readme.md",
            "created",
            "n6",
            "s6",
            validation_issues=["Summary exceeds 320 chars"]
        )
    ]
    
    print("=== CONSOLE REPORT ===")
    console_report = generate_report(
        test_results,
        format="console",
        estimated_time_s=2.3,
        estimated_db_size_mb=1.2
    )
    print(console_report)
    
    print("\n\n=== JSON REPORT ===")
    json_report = generate_report(
        test_results,
        format="json",
        estimated_time_s=2.3,
        estimated_db_size_mb=1.2
    )
    print(json_report)


# Public API
__all__ = ["generate_report", "IngestResult"]
