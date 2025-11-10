"""---
Header_Standard: "V1.3"
Title: "Gepetto Ingestion CLI"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.CORDIS.Tools.Tools.Ingestor"
FilePath: "Gepetto/CORDIS/tools/ingest_gepetto.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "CLI to scan workspace, extract snippets, and upsert into CORDIS. Dry-run by default with realistic action simulation using read-only DB checks."
DocID: "c0a80101-0000-4000-8000-000000000042"
Visibility: "Visible"
Calls: ["Gepetto.CORDIS.DBWriter", "Gepetto.CORDIS.Reporting"]
DependsOn: ["pip:python@3.11+"]
Version: "1.0.0"
---"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Literal
from uuid import UUID, uuid5, NAMESPACE_DNS

# --- Imports aus unseren Tools (mit konsolidierter Fallback-Kette) -----------
try:
    # package context: python -m tools.ingest_gepetto
    from .db_writer import upsert_source
    from .snippet_extractor import extract_snippets
    from .file_scanner import normalize_text
    from .reporting import generate_report
except Exception:
    try:
        # repo-root context: python tools/ingest_gepetto.py
        from tools.db_writer import upsert_source
        from tools.snippet_extractor import extract_snippets
        from tools.file_scanner import normalize_text
        from tools.reporting import generate_report
    except Exception:
        print("FATAL: required tools not found", file=sys.stderr)
        sys.exit(1)


# --- Local Types (IngestResult not exported by db_writer) ---------------------
Action = Literal["created", "updated_full", "updated_meta", "skipped", "error"]


@dataclass
class IngestResult:
    file_path: str
    action: Action
    node_id: Optional[str] = None
    source_id: Optional[str] = None
    error: Optional[str] = None
    validation_issues: list[str] = field(default_factory=list)


# --- Konstanten ----------------------------------------------------------------
LAB_ROOT_DEFAULT = Path("D:/ai")
# Stabiler, reproduzierbarer Namespace für Gepetto/CORDIS
UUID_NS = uuid5(NAMESPACE_DNS, "gepetto.cordis")


# --- Utilities -----------------------------------------------------------------
def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def utcnow_iso() -> str:
    """Current UTC timestamp in ISO format."""
    return datetime.now(timezone.utc).isoformat()


def ensure_node(conn: sqlite3.Connection, node_id: str, header: dict, file_path_rel: str) -> bool:
    """
    Create a minimal node row if it doesn't exist already.
    Required before inserting into sources (FK constraint prevention).
    
    Returns:
        True if node was created/exists, False if creation failed.
    
    Note: Does NOT commit - caller must commit the transaction.
    """
    try:
        cur = conn.execute("SELECT 1 FROM nodes WHERE id = ?", (node_id,))
        if cur.fetchone():
            return True  # Node exists

        # Pull from header if present, otherwise sane defaults
        kind = header.get("Kind") or "file"
        system = header.get("System") or "Gepetto"
        component = header.get("Component") or "Unknown.Component"
        title = header.get("Title") or Path(file_path_rel).name
        summary = header.get("Summary") or None
        status = header.get("Status") or "Active"

        now = utcnow_iso()

        conn.execute(
            """
            INSERT INTO nodes (id, kind, system, component, title, summary, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (node_id, kind, system, component, title, summary, status, now, now),
        )
        return True  # Node created successfully
    except Exception as e:
        print(f"WARNING: Failed to ensure node {node_id}: {e}", file=sys.stderr)
        return False  # Node creation failed


def sha1_bytes(data: bytes) -> str:
    h = hashlib.sha1()
    h.update(data)
    return h.hexdigest()


def rel_from_lab_root(abs_path: Path, lab_root: Path) -> str:
    try:
        rel = abs_path.resolve().relative_to(lab_root.resolve())
    except Exception:
        rel = abs_path.name
    return str(rel).replace("\\", "/")


def guess_filetype(p: Path) -> str:
    ext = p.suffix.lower()
    if ext == ".md":
        return "md"
    if ext in {".py"}:
        return "py"
    if ext in {".ps1"}:
        return "ps1"
    if ext in {".json"}:
        return "json"
    if ext in {".yml", ".yaml"}:
        return "yml"
    return "other"


_YAML_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*", re.DOTALL)
_DOCSTRING_YAML_RE = re.compile(r'^\s*(?P<q>["\']{3})\s*---\s*\n(.*?)\n---\s*(?P=q)\s*', re.DOTALL)


def parse_header_map(text: str) -> dict:
    """
    Minimal YAML-frontmatter Parser (nur Key: Value flach).
    Reicht für Title/System/Component/Owner/DocID/FilePath.
    """
    block = None
    m = _YAML_FRONT_RE.match(text)
    if m:
        block = m.group(1)
    else:
        m2 = _DOCSTRING_YAML_RE.match(text)
        if m2:
            block = m2.group(2)
    if not block:
        return {}
    out = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "//")):
            continue
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def stable_node_id(file_path_rel: str, header: dict) -> str:
    """
    Bevorzugt DocID aus Header; sonst deterministische UUIDv5 aus FilePath.
    """
    docid = header.get("DocID") or header.get("DocId") or header.get("DocID".lower())
    if docid:
        return docid
    return str(uuid5(UUID_NS, file_path_rel))


def estimate_db_delta_mb(actions: list[Action]) -> float:
    # naive, aber brauchbar: create ~15KB, updated_full ~8KB, meta ~1KB
    created = actions.count("created")
    updated_full = actions.count("updated_full")
    updated_meta = actions.count("updated_meta")
    bytes_total = created * 15_000 + updated_full * 8_000 + updated_meta * 1_000
    return round(bytes_total / (1024 * 1024), 2)


# --- Rules (Include/Exclude) ---------------------------------------------------
@dataclass
class IngestRules:
    include_globs: list[str]
    exclude_globs: list[str]
    max_size_bytes: int = 1_000_000  # 1 MB Schutz

    @staticmethod
    def load(path: Path) -> "IngestRules":
        data = json.loads(path.read_text(encoding="utf-8"))
        return IngestRules(
            include_globs=data.get("include", ["**/*.md", "**/*.py"]),
            exclude_globs=data.get("exclude", ["**/.git/**", "**/node_modules/**"]),
            max_size_bytes=int(data.get("max_size_bytes", 1_000_000)),
        )


def iter_files(root: Path, rules: IngestRules, limit: int = 0) -> Iterable[Path]:
    # simple glob pass: apply include, then filter exclude
    seen: set[Path] = set()
    for pat in rules.include_globs:
        for p in root.rglob(pat):
            if p.is_dir():
                continue
            # exclude? Check relative path from root
            try:
                rel_path = p.relative_to(root)
            except ValueError:
                continue
            skip = False
            for ex in rules.exclude_globs:
                # Check if any parent matches exclude pattern
                if any(parent.match(ex) for parent in [rel_path] + list(rel_path.parents)):
                    skip = True
                    break
                # Also check direct match
                if rel_path.match(ex):
                    skip = True
                    break
            if skip:
                continue
            if p in seen:
                continue
            seen.add(p)
            if p.stat().st_size > rules.max_size_bytes:
                continue
            yield p
            if limit and len(seen) >= limit:
                return


# --- Dry-run Simulation (Read-only DB) ----------------------------------------
def simulate_action_rodb(
    db_path: Path,
    node_id: str,
    file_path_rel: str,
    sha1_norm: str,
    sha1_raw: str,
) -> Action:
    """
    Spiegelt die Decision-Tree von db_writer grob:
    - existiert (node_id, file_path)? => sha1 gleich: skipped, sonst updated_full
    - sonst: existiert (node_id, sha1)? => updated_meta (Rename)
    - sonst: created
    """
    if not db_path.exists():
        return "created"
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(
            "SELECT sdoc, sha1 FROM sources WHERE node_id=? AND file_path=?",
            (node_id, file_path_rel),
        )
        row = cur.fetchone()
        if row:
            return "skipped" if row["sha1"] == sha1_norm else "updated_full"

        # rename detection: same node_id + sha1 somewhere else
        cur = conn.execute(
            "SELECT sdoc FROM sources WHERE node_id=? AND sha1=?",
            (node_id, sha1_norm),
        )
        if cur.fetchone():
            return "updated_meta"

        return "created"
    finally:
        conn.close()


# --- Hauptpipeline -------------------------------------------------------------
def process_one_file(
    abs_path: Path,
    *,
    lab_root: Path,
    per_snippet_max: int,
    total_budget: int,
    fail_on_invalid: bool,
    dryrun_db: Optional[Path],
    apply_conn: Optional[sqlite3.Connection],
) -> IngestResult:
    # Read bytes
    raw = abs_path.read_bytes()

    # Normalize
    normalized_text, _meta = normalize_text(raw)

    # Header parse
    header_map = parse_header_map(normalized_text)

    # Build file_path (LAB-root relativ, forward slashes)
    file_path_rel = rel_from_lab_root(abs_path, lab_root)

    # Node id
    node_id = stable_node_id(file_path_rel, header_map)

    # Hashes
    sha1_norm = sha1_bytes(normalized_text.encode("utf-8"))
    sha1_raw = sha1_bytes(raw)

    # Snippets
    file_type = guess_filetype(abs_path)
    try:
        snippets = extract_snippets(
            normalized_text,
            file_type,
            per_snippet_max=per_snippet_max,
            total_budget=total_budget,
        )
    except Exception:
        snippets = []

    excerpt = "\n---\n".join(snippets) if snippets else None
    full_text = None  # wir indexieren contentless; vollständigen Text nur optional

    # Metadata (leichtgewichtig, NULL-safe)
    metadata = {
        "FilePathHeader": header_map.get("FilePath", ""),
        "Title": header_map.get("Title", ""),
        "System": header_map.get("System", ""),
        "Component": header_map.get("Component", ""),
        "Owner": header_map.get("Owner", ""),
        "sha1_raw": sha1_raw,  # sha1_raw gehört in metadata, nicht als Parameter!
    }

    # Validation (Owner nur für Docs erforderlich)
    validation_issues: list[str] = []
    is_doc = file_path_rel.startswith(("docs/", "workspace/"))
    if is_doc and file_type in {"md"} and not metadata["Owner"]:
        validation_issues.append("Owner missing")

    # Decide action
    action: Action
    mtime = iso_utc(abs_path.stat().st_mtime)

    if apply_conn is None:
        # Dry-run
        action = simulate_action_rodb(dryrun_db, node_id, file_path_rel, sha1_norm, sha1_raw) if dryrun_db else "created"
        return IngestResult(
            file_path=file_path_rel,
            action=action,
            node_id=node_id,
            source_id=None,
            error=None if not (fail_on_invalid and validation_issues) else "Validation failed",
            validation_issues=validation_issues,
        )

    # Apply-mode: echte Upsert-Logik
    try:
        # Ensure node exists BEFORE upsert_source - CRITICAL for FK integrity
        if apply_conn:
            node_created = ensure_node(apply_conn, node_id, header_map, file_path_rel)
            if not node_created:
                raise RuntimeError(f"Failed to ensure node for {file_path_rel}")
        
        act, _details = upsert_source(
            apply_conn,
            node_id=node_id,
            file_path=file_path_rel,
            sha1_normalized=sha1_norm,
            sha1_raw=sha1_raw,
            mtime_utc=mtime,
            excerpt=excerpt,
            full_text=full_text,
            metadata=metadata,
        )
        action = act  # type: ignore
        return IngestResult(
            file_path=file_path_rel,
            action=action,
            node_id=node_id,
            source_id=None,
            error=None if not (fail_on_invalid and validation_issues) else "Validation failed",
            validation_issues=validation_issues,
        )
    except Exception as e:
        return IngestResult(
            file_path=file_path_rel,
            action="error",
            node_id=node_id,
            source_id=None,
            error=f"Node/Source creation failed: {str(e)}",
            validation_issues=validation_issues,
        )


# --- CLI ----------------------------------------------------------------------
def build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ingest_gepetto",
        description="Scan workspace and ingest into CORDIS. Dry-run by default.",
    )
    p.add_argument("--root", type=str, default=str(LAB_ROOT_DEFAULT), help="LAB root directory (default: D:/ai)")
    p.add_argument("--rules", type=str, required=True, help="Path to ingest_rules.json")
    p.add_argument("--db", type=str, required=True, help="Path to cordis.db")

    p.add_argument("--apply", action="store_true", help="Apply changes (write to DB). Default: dry-run")
    p.add_argument("--json-out", type=str, default=None, help="Write JSON report to file")
    p.add_argument("--top-n", type=int, default=10, help="Top N files per category in console report")

    p.add_argument("--per-snippet-max", type=int, default=350)
    p.add_argument("--total-budget", type=int, default=1000)

    color = p.add_mutually_exclusive_group()
    color.add_argument("--force-color", action="store_true")
    color.add_argument("--no-color", action="store_true")

    p.add_argument("--limit", type=int, default=0, help="Limit number of files for quick runs")
    p.add_argument("--fail-on-invalid", action="store_true", help="Exit code 2 if validation issues present")

    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_argparser().parse_args(argv)

    lab_root = Path(args.root)
    rules_path = Path(args.rules)
    db_path = Path(args.db)

    if not lab_root.exists():
        print(f"ERROR: LAB root not found: {lab_root}", file=sys.stderr)
        return 1
    if not rules_path.exists():
        print(f"ERROR: rules not found: {rules_path}", file=sys.stderr)
        return 1
    if not db_path.parent.exists():
        print(f"ERROR: DB directory missing: {db_path.parent}", file=sys.stderr)
        return 1

    rules = IngestRules.load(rules_path)

    # Files sammeln
    files = list(iter_files(lab_root, rules, limit=args.limit))

    results: list[IngestResult] = []
    actions_only: list[Action] = []

    conn: Optional[sqlite3.Connection] = None
    try:
        if args.apply:
            conn = sqlite3.connect(str(db_path))
            # PRAGMAs wie in Spec
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")

        for f in files:
            res = process_one_file(
                f,
                lab_root=lab_root,
                per_snippet_max=args.per_snippet_max,
                total_budget=args.total_budget,
                fail_on_invalid=args.fail_on_invalid,
                dryrun_db=db_path if not args.apply else None,
                apply_conn=conn,
            )
            results.append(res)
            actions_only.append(res.action)

        if args.apply and conn:
            # Check for errors before commit
            has_error = any(r.action == "error" for r in results)
            if has_error:
                conn.rollback()
            else:
                conn.commit()

        # Estimates
        est_time_s = round(max(0.3, len(files) * 0.03), 1)  # heuristisch
        est_db_mb = estimate_db_delta_mb(actions_only)

        # Report
        fmt = "json" if args.json_out else "console"
        report = generate_report(
            results,
            format=fmt,
            output_file=args.json_out,
            top_n=args.top_n,
            estimated_time_s=est_time_s,
            estimated_db_size_mb=est_db_mb,
            force_color=args.force_color,
            no_color=args.no_color,
            is_apply_mode=args.apply,
            version="1.0",
            spec_rev="Phase2B v0.3.4",
        )
        if fmt == "console":
            # Ensure UTF-8 output on Windows (emojis + box-drawing chars)
            import io
            sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
            print(report)

        # Exit codes: 0 ok, 2 validation fail (if flag), 1 error present
        has_error = any(r.action == "error" for r in results)
        has_validation = any(r.validation_issues for r in results)

        if has_error:
            return 1
        if args.fail_on_invalid and has_validation:
            return 2
        return 0
    except Exception as e:
        # Rollback on any unexpected error
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass  # Already closed or in bad state
        raise
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    sys.exit(main())


# Public API
__all__ = ["main"]
