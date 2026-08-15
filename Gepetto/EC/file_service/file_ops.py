# ---
# Header_Standard: "V1.4"
# Title: "Access Service File Operations"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.FileOps"
# FilePath: "Gepetto/EC/file_service/file_ops.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Transport-neutral file operations with limit enforcement. Workspace-
#   stateless: every method consumes a ResolvedPath (boundary already
#   resolved by PathResolver upstream); holds no workspace_root.
# Version: "0.1.0"
# DocID: "f1e2d3c4b5a6978890abcdef12345678"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Access Service File Operations

Provides transport-neutral file operations with:
- Limit enforcement (max_lines, max_bytes)
- UTF-8 safe truncation
- Metadata tracking

Workspace-stateless: the per-client boundary is resolved by
PathResolver before these methods are called. Each method receives a
ResolvedPath and uses:
- .absolute    for I/O,
- .relative    for single-target output,
- .client_root ONLY for relativizing already-enumerated children
               (list_directory / search_content / directory_tree) -- never
               to re-resolve a request path or reconstruct a target.

Operational target-existence checks (read must exist, write-new must not,
delete must exist) stay here, per operation. Used by both MCP and HTTP
adapters for consistent behavior.
"""

import difflib
import hashlib
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import List, Optional

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.tool_catalog import param_default as _DEF
from Gepetto.EC.file_service import bounds

# Entry-type vocabulary: ONE canonical set, two roles (PM ruling, BL-122 AP-9).
# `find` FILTERS on these words; list/stat/tree LABEL entries with them. Every
# word is bound by identity from the contract -- this module holds no literal.
# The unpack doubles as a structural guard: if FIND_TYPE ever changes arity it
# raises at import rather than silently mis-binding.
_TYPE_ANY, _TYPE_FILE, _TYPE_DIRECTORY = _fileops.FIND_TYPE.values
# Output-only label, declared beside the enum but deliberately outside it --
# see contracts/domains/fileops.py for why it is not filterable.
_TYPE_OTHER = _fileops.ENTRY_TYPE_OTHER
from Gepetto.EC.file_service.path_resolver import ResolvedPath


@dataclass
class ClientLimits:
    """Client limits from MK governance — SSOT for file-op constraints."""
    max_lines: int        # 0 = unlimited
    max_bytes: int        # 0 -> default safety ceiling (bounds.DEFAULT_BYTE_CEILING)


@dataclass
class FileOpResult:
    """Transport-neutral file-op result; adapters format it into MCP/HTTP responses."""
    content: str
    lines_returned: int
    total_lines: int
    truncated: bool
    truncation_marker: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dict for adapter formatting"""
        return asdict(self)


class PathValidationError(Exception):
    """Raised when path validation fails.

    A file_ops-internal OPERATIONAL error class (defense-in-depth for races),
    NOT a boundary signal — boundary rejection is PathResolutionError, returned
    (not raised) by PathResolver upstream.
    """
    pass


@dataclass
class EditOperation:
    """Single search-and-replace edit operation."""
    old_text: str
    new_text: str


class EditValidationError(Exception):
    """Raised when edit validation fails (not found, multiple matches, etc.).
    
    Attributes:
        details: List of per-edit error dicts for the adapter to format.
    """
    def __init__(self, message: str, details: list):
        super().__init__(message)
        self.details = details


def truncate_to_bytes_safe(content: str, max_bytes: int) -> tuple[str, bool]:
    """Truncate content to max_bytes without breaking UTF-8 encoding.

    Slice to max_bytes, then decode with errors='ignore' to drop the partial
    UTF-8 sequence at the cut. Returns (truncated_content, was_truncated).
    """
    encoded = content.encode('utf-8')
    
    if len(encoded) <= max_bytes:
        return content, False
    
    truncated_bytes = encoded[:max_bytes]
    decoded = truncated_bytes.decode('utf-8', errors='ignore')

    return decoded, True


def effective_byte_cap(limits: ClientLimits) -> int:
    """Resolve the hard byte cap for a read.

    ClientLimits.max_bytes == 0 historically meant "unlimited" — the OOM
    window. It now resolves to bounds.DEFAULT_BYTE_CEILING (a high, config/env
    overridable safety ceiling), so no read is ever unbounded. A positive
    max_bytes is honoured as-is. bounds.DEFAULT_BYTE_CEILING is read as a
    module attribute at call time, so the env override (and test monkeypatch)
    take effect.
    """
    return (
        limits.max_bytes
        if limits.max_bytes > 0
        else bounds.DEFAULT_BYTE_CEILING
    )


class FileOperations:
    """
    Transport-neutral file operations with limit enforcement.

    Workspace-stateless: holds no workspace_root. Every path-taking method
    receives a ResolvedPath (boundary resolved upstream by PathResolver).
    All methods return FileOpResult / dict for consistent adapter formatting.
    """

    def __init__(self) -> None:
        """Initialize. Stateless: no workspace_root, no per-instance state."""
        pass

    def list_directory(
        self,
        resolved: ResolvedPath,
        limits: ClientLimits
    ) -> dict:
        """List directory contents → dict with 'files' and 'directories'.
        Children are relativized against resolved.client_root.

        Entries are capped by ``limits.max_lines`` (0 = unlimited). One
        directory entry maps to one line: a listing is a set of countable
        entries conventionally rendered one per line, and max_lines is the only
        count-shaped quantity ClientLimits governs -- max_bytes is a size limit,
        and bytes are already bounded downstream by the worker's result budget.

        The whole directory is still walked, so ``total_items`` is the true
        total and ``returned_items`` is what was delivered; ``truncated`` says
        whether they differ. The cap is applied to the combined, alphabetically
        sorted stream rather than per list, so files and directories shrink in
        proportion instead of one being emptied while the other survives.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")

        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")

        entry_cap = limits.max_lines if limits.max_lines > 0 else None
        files = []
        directories = []
        total_items = 0

        for item in sorted(abs_path.iterdir()):
            # Counted before the cap check: the true total is what makes the
            # truncation message actionable ("N of M"), so every entry is
            # counted even when it is not delivered.
            total_items += 1
            if entry_cap is not None and len(files) + len(directories) >= entry_cap:
                continue

            item_rel = str(item.relative_to(resolved.client_root)).replace("\\", "/")

            if item.is_dir():
                directories.append({
                    "name": item.name,
                    "path": item_rel,
                    "type": _TYPE_DIRECTORY
                })
            else:
                files.append({
                    "name": item.name,
                    "path": item_rel,
                    "type": _TYPE_FILE,
                    "size": item.stat().st_size
                })

        returned_items = len(files) + len(directories)
        return {
            "path": rel_path,
            "files": files,
            "directories": directories,
            "total_items": total_items,
            "returned_items": returned_items,
            "truncated": returned_items < total_items,
        }
    
    def read_file(
        self,
        resolved: ResolvedPath,
        limits: ClientLimits
    ) -> FileOpResult:
        """Read the complete file with byte-limit enforcement.

        Whole-file read: ignores max_lines (the whole file is the point);
        max_bytes still applies as the hard safety cap.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")

        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")

        # Read entire file
        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)
        content = ''.join(all_lines)

        # byte cap only; max_lines ignored
        truncated_by_bytes = False
        effective = effective_byte_cap(limits)
        if len(content.encode('utf-8')) > effective:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, effective
            )

        truncation_marker = None
        if truncated_by_bytes:
            truncation_marker = "[... truncated to byte limit]"

        return FileOpResult(
            content=content,
            lines_returned=total_lines,
            total_lines=total_lines,
            truncated=truncated_by_bytes,
            truncation_marker=truncation_marker
        )

    def stat(self, resolved: ResolvedPath) -> dict:
        """Path metadata without reading content: O(1), no directory walk.

        ``resolved.absolute`` is already realpath-canonicalized and
        jail-validated upstream (path_resolver.resolve + route_read step 6b);
        this method stats only that canonical path. A path *inside* the root
        that does not exist returns ``exists=False`` (never raises) — the
        "missing inside root" contract; "outside root" is a governed ``denied``
        resolved before dispatch, so it never reaches here.

        ``size_bytes`` is ``None`` for a directory (no recursive sum keeps this
        O(1)); ``type='other'`` flags a socket/FIFO/device so the AI knows not
        to attempt a read that could block the worker.
        """
        abs_path = resolved.absolute

        if not abs_path.exists():
            return {
                "path": resolved.relative,
                "exists": False,
                "type": None,
                "size_bytes": None,
                "modified_at": None,
            }

        st = abs_path.stat()
        if abs_path.is_dir():
            file_type: Optional[str] = _TYPE_DIRECTORY
            size_bytes: Optional[int] = None
        elif abs_path.is_file():
            file_type = _TYPE_FILE
            size_bytes = st.st_size
        else:
            file_type = _TYPE_OTHER
            size_bytes = None

        modified_at = datetime.fromtimestamp(
            st.st_mtime, tz=timezone.utc
        ).isoformat()

        return {
            "path": resolved.relative,
            "exists": True,
            "type": file_type,
            "size_bytes": size_bytes,
            "modified_at": modified_at,
        }

    def read_preview(
        self,
        resolved: ResolvedPath,
        lines: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """Read the first N lines, enforcing max_lines + max_bytes."""
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        if limits.max_lines > 0:
            effective_lines = min(lines, limits.max_lines)
        else:
            effective_lines = lines

        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)

        selected_lines = all_lines[:effective_lines]
        content = ''.join(selected_lines)

        truncated_by_bytes = False
        effective = effective_byte_cap(limits)
        if len(content.encode('utf-8')) > effective:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, effective
            )

        truncated = (len(selected_lines) < total_lines) or truncated_by_bytes

        truncation_marker = None
        if truncated:
            remaining = total_lines - len(selected_lines)
            if remaining > 0:
                truncation_marker = f"[... {remaining} more lines, use access_read_range for continuation]"
            else:
                truncation_marker = "[... truncated to byte limit]"
        
        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            truncated=truncated,
            truncation_marker=truncation_marker
        )
    
    def read_tail(
        self,
        resolved: ResolvedPath,
        lines: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """Read the last N lines, enforcing max_lines + max_bytes."""
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        if limits.max_lines > 0:
            effective_lines = min(lines, limits.max_lines)
        else:
            effective_lines = lines

        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)

        selected_lines = all_lines[-effective_lines:] if effective_lines > 0 else all_lines
        content = ''.join(selected_lines)

        truncated_by_bytes = False
        effective = effective_byte_cap(limits)
        if len(content.encode('utf-8')) > effective:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, effective
            )

        truncated = (len(selected_lines) < total_lines) or truncated_by_bytes

        truncation_marker = None
        if truncated:
            skipped = total_lines - len(selected_lines)
            if skipped > 0:
                truncation_marker = f"[... {skipped} lines before this, use access_read_range for full content]"
            else:
                truncation_marker = "[... truncated to byte limit]"
        
        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            truncated=truncated,
            truncation_marker=truncation_marker
        )
    
    def read_range(
        self,
        resolved: ResolvedPath,
        start: int,
        end: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """Read an inclusive 1-based line range, enforcing max_lines + max_bytes.
        Raises ValueError on an invalid range.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        if start < 1 or end < start:
            raise ValueError(f"Invalid line range: {start}-{end}")
        
        # Read file
        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
        
        total_lines = len(all_lines)
        
        start_idx = start - 1
        end_idx = min(end, total_lines)

        requested_lines = end_idx - start_idx
        if limits.max_lines > 0:
            effective_lines = min(requested_lines, limits.max_lines)
            end_idx = start_idx + effective_lines

        selected_lines = all_lines[start_idx:end_idx]
        content = ''.join(selected_lines)

        truncated_by_bytes = False
        effective = effective_byte_cap(limits)
        if len(content.encode('utf-8')) > effective:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, effective
            )

        truncated = (end_idx < end) or truncated_by_bytes

        truncation_marker = None
        if truncated:
            if end_idx < end:
                truncation_marker = f"[... truncated at line {end_idx}, requested up to {end}]"
            else:
                truncation_marker = "[... truncated to byte limit]"
        
        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            truncated=truncated,
            truncation_marker=truncation_marker
        )
    
    def write_file(self, resolved: ResolvedPath, content: str) -> dict:
        """Overwrite the file with content (creates parent dirs)."""
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_text(content, encoding='utf-8')
        
        return {
            "status": "success",
            "path": rel_path,
            "bytes_written": len(content.encode('utf-8'))
        }
    
    def _is_binary(self, file_path: Path, sample_size: int = 1024) -> bool:
        """Check if file is binary by looking for null bytes in first sample_size bytes."""
        try:
            with file_path.open('rb') as f:
                chunk = f.read(sample_size)
            return b'\x00' in chunk
        except (OSError, PermissionError):
            return True  # Treat unreadable files as binary
    
    def search_content(
        self,
        resolved: ResolvedPath,
        query: str,
        file_pattern: str = _DEF("access_search_content", "file_pattern"),
        max_results: int = _DEF("access_search_content", "max_results"),
        context_lines: int = _DEF("access_search_content", "context_lines"),
        max_file_size_bytes: int = 1_048_576,
    ) -> dict:
        """Recursive case-insensitive text search (grep-like) under the resolved
        directory. Skips binary, oversized, and VCS/build dirs; match paths are
        relativized against resolved.client_root.

        Count enrichment (additive): the internal search is capped
        at ``max_results + 1`` (N+1). ``has_more`` is True iff that probe match
        materialized (>=1 match beyond the returned set). ``total_matches`` is
        the exact total ONLY when the search exhausted the set within the cap
        (free); on true truncation it is ``None`` (``total_matches_known`` False)
        -- never a forced full-repo walk. ``match_count`` is unchanged.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")

        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")

        query_lower = query.lower()
        matches = []
        files_searched = 0
        files_skipped = 0
        # N+1: search one past the cap so has_more is an exact signal, not a
        # blind "we stopped scanning" flag. The (max_results+1)-th match, if it
        # exists, is dropped from the returned set and flips has_more True.
        internal_limit = max_results + 1
        stop = False

        for dirpath, dirnames, filenames in os.walk(abs_path):
            if stop:
                break
            dirnames[:] = [
                d for d in dirnames
                if d not in ("__pycache__", ".git", "node_modules", "venv")
            ]

            for filename in sorted(filenames):
                if stop:
                    break

                file_path = Path(dirpath) / filename
                if file_pattern != "*" and not file_path.match(file_pattern):
                    continue

                try:
                    if file_path.stat().st_size > max_file_size_bytes:
                        files_skipped += 1
                        continue
                except OSError:
                    files_skipped += 1
                    continue

                if self._is_binary(file_path):
                    files_skipped += 1
                    continue

                files_searched += 1

                try:
                    with file_path.open('r', encoding='utf-8', errors='replace') as f:
                        lines = f.readlines()
                except (OSError, PermissionError):
                    files_skipped += 1
                    continue

                for line_idx, line in enumerate(lines):
                    if query_lower in line.lower():
                        ctx_start = max(0, line_idx - context_lines)
                        ctx_end = min(len(lines), line_idx + context_lines + 1)

                        file_rel = str(
                            file_path.relative_to(resolved.client_root)
                        ).replace("\\", "/")

                        matches.append({
                            "path": file_rel,
                            "line_number": line_idx + 1,  # 1-based
                            "line_content": line.rstrip("\n\r"),
                            "context_before": [
                                context_line.rstrip("\n\r")
                                for context_line in lines[ctx_start:line_idx]
                            ],
                            "context_after": [
                                context_line.rstrip("\n\r")
                                for context_line in lines[line_idx + 1:ctx_end]
                            ],
                        })
                        # Stop the instant we hold one past the cap (N+1).
                        if len(matches) >= internal_limit:
                            stop = True
                            break

        # has_more: did the (max_results+1)-th match materialize?
        has_more = len(matches) > max_results
        if has_more:
            # Drop the probe match. The exact total would cost a full scan past
            # the cap, so it stays unknown (cost-aware).
            matches = matches[:max_results]
            total_matches = None
            total_matches_known = False
        else:
            # Search exhausted the set within the cap -> the total is known for
            # free (exactly what we collected).
            total_matches = len(matches)
            total_matches_known = True

        return {
            "path": rel_path,
            "query": query,
            "matches": matches,
            "match_count": len(matches),
            "files_searched": files_searched,
            "files_skipped": files_skipped,
            # truncated stays == has_more: search_content's only truncation
            # cause is the result cap (whole-tree walk otherwise).
            "truncated": has_more,
            "has_more": has_more,
            "total_matches": total_matches,
            "total_matches_known": total_matches_known,
        }
    
    def directory_tree(
        self,
        resolved: ResolvedPath,
        max_depth: int = 3,
        max_entries: int = 1000,
        exclude_patterns: Optional[List[str]] = None,
    ) -> dict:
        """Build a recursive directory tree (max_depth, max_entries caps;
        default-excludes VCS/build dirs). Entry paths are relativized against
        resolved.client_root. Returns tree + entry_count + truncated flag.
        """
        if exclude_patterns is None:
            exclude_patterns = ["__pycache__", ".git", "node_modules", "venv"]
        
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")
        
        entry_count = [0]  # mutable counter for nested closure
        truncated = [False]
        client_root = resolved.client_root
        
        def walk(dir_path: Path, current_depth: int) -> list:
            if truncated[0]:
                return []
            
            try:
                items = sorted(dir_path.iterdir())
            except PermissionError:
                return []
            
            result = []
            for item in items:
                if truncated[0]:
                    break
                
                if entry_count[0] >= max_entries:
                    truncated[0] = True
                    break
                
                if item.is_dir() and item.name in exclude_patterns:
                    continue
                
                entry_count[0] += 1
                item_rel = str(item.relative_to(client_root)).replace("\\", "/")
                
                if item.is_dir():
                    node = {
                        "name": item.name,
                        "path": item_rel,
                        "type": _TYPE_DIRECTORY,
                    }
                    if current_depth < max_depth:
                        node["children"] = walk(item, current_depth + 1)
                    result.append(node)
                else:
                    try:
                        size = item.stat().st_size
                    except OSError:
                        size = None
                    result.append({
                        "name": item.name,
                        "path": item_rel,
                        "type": _TYPE_FILE,
                        "size": size,
                    })
            
            return result
        
        tree = walk(abs_path, 0)
        
        return {
            "path": rel_path,
            "tree": tree,
            "entry_count": entry_count[0],
            "truncated": truncated[0],
            "max_depth": max_depth,
            "max_entries": max_entries,
        }
    
    def find(
        self,
        resolved: ResolvedPath,
        pattern: str = _DEF("access_find", "pattern"),
        type_filter: str = _DEF("access_find", "type"),
        max_results: int = _DEF("access_find", "max_results"),
    ) -> dict:
        """Name/glob file search under ``resolved`` -- iterative, jailed, bounded.

        Glob pattern matched case-insensitively against entry names; returned
        paths preserve actual casing. The fold is applied to both operands of
        ``fnmatchcase`` rather than by calling ``fnmatch``, so the semantics are
        identical on every platform instead of following the host OS. Directory
        exclusions are NOT folded -- they are exact names (``__pycache__``,
        ``.git``, ``node_modules``, ``venv``), not patterns.

        Deliberately NOT a content search and NOT ``os.walk``/``glob.glob``
        (those read the whole tree before any limit can fire). The walk is an
        iterative ``os.scandir`` DFS that enforces every ceiling *inside* the
        loop:

        * ``scanned_entries`` is incremented per directory entry and the walk
          hard-breaks at ``bounds.MAX_SCANNED_ENTRIES`` (read at call time so an
          env override / test monkeypatch applies) -> the I/O-explosion guard.
        * Entries within each directory are sorted by name before iteration, so
          a truncated result is identical across machines (OS scandir order is
          not stable).
        * Recursion is depth-bounded by ``bounds.MAX_DEPTH`` (root entries at
          depth 0; a child dir is entered only while ``depth < max_depth``).
        * Symlinked directories are never followed (``follow_symlinks=False``),
          so the walk can never escape the client jail; the root itself is
          boundary-resolved upstream (escape -> denied, never reaches here).

        ``truncated_reason`` is a single value by priority
        ``max_depth`` > ``scan_ceiling`` > ``max_results``: the reason
        reflecting the most structural limit on completeness.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")

        # Ceilings read at call time (module attributes -> env/monkeypatch honoured).
        max_scanned = bounds.MAX_SCANNED_ENTRIES
        max_depth = bounds.MAX_DEPTH[1]

        client_root = resolved.client_root
        exclude = {"__pycache__", ".git", "node_modules", "venv"}
        matches: List[str] = []
        state = {
            "scanned": 0,
            "hit_depth": False,
            "hit_scan": False,
            "hit_results": False,
            "stop": False,
        }

        def _type_matches(is_dir: bool, is_file: bool) -> bool:
            if type_filter == _TYPE_FILE:
                return is_file
            if type_filter == _TYPE_DIRECTORY:
                return is_dir
            return is_dir or is_file  # _TYPE_ANY

        def walk(dir_path: str, depth: int) -> None:
            if state["stop"]:
                return
            try:
                with os.scandir(dir_path) as it:
                    entries = list(it)
            except (PermissionError, OSError):
                return
            entries.sort(key=lambda e: e.name)

            for entry in entries:
                if state["stop"]:
                    return
                if state["scanned"] >= max_scanned:
                    state["hit_scan"] = True
                    state["stop"] = True
                    return
                state["scanned"] += 1

                # Real type only; a symlink is neither (never followed).
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)

                # VCS/build dirs: neither matched nor traversed (parity with
                # search_content / directory_tree; also bounds the walk).
                if is_dir and entry.name in exclude:
                    continue

                # Case-insensitive by contract, and identically so on every
                # platform: `fnmatchcase` on two casefolded operands, never
                # `fnmatch` -- the latter delegates to the OS convention, which
                # would make the same pattern mean different things on Windows
                # and Linux. `entry.name` itself is untouched, so `matches`
                # carries the real on-disk casing.
                if _type_matches(is_dir, is_file) and fnmatchcase(
                    entry.name.casefold(), pattern.casefold()
                ):
                    rel = os.path.relpath(entry.path, client_root).replace("\\", "/")
                    matches.append(rel)
                    if len(matches) >= max_results:
                        state["hit_results"] = True
                        state["stop"] = True
                        return

                if is_dir:
                    if depth < max_depth:
                        walk(entry.path, depth + 1)
                        if state["stop"]:
                            return
                    else:
                        # A real subdirectory we refused to descend into: the
                        # result is structurally incomplete below max_depth.
                        state["hit_depth"] = True

        walk(str(abs_path), 0)

        if state["hit_depth"]:
            truncated_reason: Optional[str] = "max_depth"
        elif state["hit_scan"]:
            truncated_reason = "scan_ceiling"
        elif state["hit_results"]:
            truncated_reason = "max_results"
        else:
            truncated_reason = None

        return {
            "path": rel_path,
            "pattern": pattern,
            "type": type_filter,
            "matches": matches,
            "match_count": len(matches),
            "truncated": truncated_reason is not None,
            "truncated_reason": truncated_reason,
            "scanned_entries": state["scanned"],
        }

    def append_file(self, resolved: ResolvedPath, content: str) -> dict:
        """Append content to an existing file (FileNotFoundError if absent)."""
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Cannot append to non-existent file: {rel_path}")

        with abs_path.open('a', encoding='utf-8') as f:
            f.write(content)
        
        return {
            "status": "success",
            "path": rel_path,
            "bytes_written": len(content.encode('utf-8'))
        }
    
    # Max file size for edit operations (1MB, consistent with search_content)
    EDIT_MAX_FILE_SIZE = 1_048_576
    
    def edit_file(
        self,
        resolved: ResolvedPath,
        edits: list[EditOperation],
    ) -> dict:
        """Apply search-and-replace edits. Pure logic — does NOT write to disk;
        returns content_after + a unified diff for the adapter to act on.

        Validates ALL edits atomically before applying any. Raises
        EditValidationError (per-edit details: not_found / multiple_matches) or
        ValueError (empty edits / not a file / binary / over size limit).
        """
        if not edits:
            raise ValueError("edits list must not be empty")

        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")

        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")

        if self._is_binary(abs_path):
            raise ValueError(f"Cannot edit binary file: {rel_path}")

        file_size = abs_path.stat().st_size
        if file_size > self.EDIT_MAX_FILE_SIZE:
            raise ValueError(
                f"File too large for edit: {file_size} bytes "
                f"(limit {self.EDIT_MAX_FILE_SIZE} bytes): {rel_path}"
            )
        
        original = abs_path.read_text(encoding='utf-8')

        errors = []
        for i, edit in enumerate(edits):
            count = original.count(edit.old_text)
            if count == 0:
                errors.append({
                    "index": i,
                    "old_text_preview": edit.old_text[:80],
                    "error": "not_found",
                    "matches_found": 0,
                })
            elif count > 1:
                errors.append({
                    "index": i,
                    "old_text_preview": edit.old_text[:80],
                    "error": "multiple_matches",
                    "matches_found": count,
                })
        
        if errors:
            raise EditValidationError(
                f"Edit validation failed: {len(errors)} error(s) in {len(edits)} edit(s)",
                details=errors,
            )
        
        # each old_text validated-unique -> replace once
        content = original
        for edit in edits:
            content = content.replace(edit.old_text, edit.new_text, 1)

        diff = self._generate_diff(rel_path, original, content)
        
        return {
            "path": rel_path,
            "content_after": content,
            "diff": diff,
            "edits_applied": len(edits),
        }
    
    def delete_file(self, resolved: ResolvedPath) -> dict:
        """Delete the target file. Raises IsADirectoryError on a directory,
        FileNotFoundError if absent.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")

        if abs_path.is_dir():
            raise IsADirectoryError(f"Cannot delete directory: {rel_path}")

        bytes_deleted = abs_path.stat().st_size
        abs_path.unlink()

        return {
            "path": str(rel_path),
            "bytes_deleted": bytes_deleted,
        }
    
    @staticmethod
    def _generate_diff(path: str, original: str, modified: str) -> str:
        """Generate unified diff between original and modified content."""
        return "".join(difflib.unified_diff(
            original.splitlines(keepends=True),
            modified.splitlines(keepends=True),
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
        ))

    @staticmethod
    def calculate_file_hash(abs_path: Path) -> str:
        """SHA256 of file content as "sha256:<hex>" (caller validates abs_path)."""
        sha256 = hashlib.sha256()
        with abs_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"
