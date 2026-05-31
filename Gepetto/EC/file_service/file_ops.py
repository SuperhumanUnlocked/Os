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
#   Transport-neutral file operations with limit enforcement and path validation.
#   Shared by MCP and HTTP adapters for consistent behavior.
# Version: "0.1.0"
# DocID: "f1e2d3c4b5a6978890abcdef12345678"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Access Service File Operations

Provides transport-neutral file operations with:
- Path validation and escape prevention
- Limit enforcement (max_lines, max_bytes)
- UTF-8 safe truncation
- Metadata tracking

Used by both MCP and HTTP adapters for consistent behavior.
"""

from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, List
import difflib
import hashlib
import os


@dataclass
class ClientLimits:
    """
    Client limits from MK governance.
    
    Single source of truth for file operation constraints.
    """
    max_lines: int        # 0 = unlimited
    max_bytes: int        # 0 = unlimited
    allow_full_file: bool


@dataclass
class FileOpResult:
    """
    Transport-neutral file operation result
    
    Adapters format this into MCP/HTTP responses.
    """
    content: str
    lines_returned: int
    total_lines: int
    truncated: bool
    truncation_marker: Optional[str] = None
    
    def to_dict(self) -> dict:
        """Convert to dict for adapter formatting"""
        return asdict(self)


class PathValidationError(Exception):
    """Raised when path validation fails"""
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


def resolve_and_validate_path(
    workspace_root: Path, 
    requested_path: str
) -> tuple[Path, str]:
    """
    Resolve and validate that path stays inside workspace_root.
    
    CRITICAL SECURITY: Prevents path traversal attacks.
    
    Args:
        workspace_root: Absolute path to workspace
        requested_path: User-supplied relative path
    
    Returns:
        (absolute_path, canonical_relative_path)
    
    Raises:
        PathValidationError: If path escapes workspace
    
    Examples:
        >>> resolve_and_validate_path(Path("D:/ai"), "workspace/Status.md")
        (Path("D:/ai/workspace/Status.md"), "workspace/Status.md")
        
        >>> resolve_and_validate_path(Path("D:/ai"), "../etc/passwd")
        PathValidationError: Path escapes workspace
    """
    workspace_resolved = workspace_root.resolve()
    
    # Construct full path and resolve (follows symlinks, normalizes ..)
    full_path = (workspace_root / requested_path).resolve()
    
    # Check if inside workspace
    try:
        relative = full_path.relative_to(workspace_resolved)
    except ValueError:
        raise PathValidationError(
            f"Path escapes workspace: {requested_path}"
        )
    
    # Return absolute path and canonical relative (with forward slashes)
    canonical_relative = str(relative).replace("\\", "/")
    
    return full_path, canonical_relative


def truncate_to_bytes_safe(content: str, max_bytes: int) -> tuple[str, bool]:
    """
    Truncate content to max_bytes without breaking UTF-8 encoding.
    
    Strategy: Slice to max_bytes, then decode with 'ignore' to skip 
    partial UTF-8 sequences at the end.
    
    Args:
        content: String to truncate
        max_bytes: Maximum bytes (UTF-8 encoded)
    
    Returns:
        (truncated_content, was_truncated)
    
    Examples:
        >>> truncate_to_bytes_safe("Hello", 100)
        ("Hello", False)
        
        >>> truncate_to_bytes_safe("Hello" * 100, 50)
        ("HelloHelloHelloHelloHelloHelloHelloHelloHelloHel", True)
    """
    encoded = content.encode('utf-8')
    
    if len(encoded) <= max_bytes:
        return content, False
    
    # Slice to max_bytes
    truncated_bytes = encoded[:max_bytes]
    
    # Decode, ignoring partial UTF-8 sequences at the end
    decoded = truncated_bytes.decode('utf-8', errors='ignore')
    
    return decoded, True


class FileOperations:
    """
    Transport-neutral file operations with limit enforcement.
    
    All methods return FileOpResult for consistent adapter formatting.
    """
    
    def __init__(self, workspace_root: Path):
        """
        Initialize with workspace root.
        
        Args:
            workspace_root: Absolute path to workspace
        """
        self.workspace_root = workspace_root.resolve()
    
    def validate_and_resolve_path(self, path: str) -> Path:
        """
        Validate and resolve path (wrapper for standalone function).
        
        Args:
            path: Relative path to validate
        
        Returns:
            Absolute resolved path
        
        Raises:
            PathValidationError: If path escapes workspace
        """
        abs_path, _ = resolve_and_validate_path(self.workspace_root, path)
        return abs_path
    
    def list_directory(
        self, 
        path: str,
        limits: ClientLimits
    ) -> dict:
        """
        List directory contents.
        
        Args:
            path: Relative path to directory
            limits: Client limits (for future filtering)
        
        Returns:
            dict with 'files' and 'directories' lists
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: Path doesn't exist
            NotADirectoryError: Path is not a directory
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")
        
        files = []
        directories = []
        
        for item in sorted(abs_path.iterdir()):
            item_rel = str(item.relative_to(self.workspace_root)).replace("\\", "/")
            
            if item.is_dir():
                directories.append({
                    "name": item.name,
                    "path": item_rel,
                    "type": "directory"
                })
            else:
                files.append({
                    "name": item.name,
                    "path": item_rel,
                    "type": "file",
                    "size": item.stat().st_size
                })
        
        return {
            "path": rel_path,
            "files": files,
            "directories": directories,
            "total_items": len(files) + len(directories)
        }
    
    def read_file(
        self,
        path: str,
        limits: ClientLimits
    ) -> FileOpResult:
        """
        Read the complete file (all lines) with byte-limit enforcement.

        Whole-file read: ignores max_lines (reading the entire file is the
        point); max_bytes still applies as the hard safety cap. Mirrors
        read_preview without the line slicing.

        Args:
            path: Relative path to file
            limits: Client limits

        Returns:
            FileOpResult with content and metadata

        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )

        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")

        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")

        # Read entire file
        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()

        total_lines = len(all_lines)
        content = ''.join(all_lines)

        # Apply byte limit (the only governance cap for whole-file reads;
        # max_lines is intentionally ignored).
        truncated_by_bytes = False
        if limits.max_bytes > 0 and len(content.encode('utf-8')) > limits.max_bytes:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, limits.max_bytes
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

    def read_preview(
        self, 
        path: str, 
        lines: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """
        Read first N lines from file with limit enforcement.
        
        Args:
            path: Relative path to file
            lines: Requested number of lines
            limits: Client limits
        
        Returns:
            FileOpResult with content and metadata
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        # Apply limit: requested lines vs client max_lines
        if limits.max_lines > 0:
            effective_lines = min(lines, limits.max_lines)
        else:
            effective_lines = lines
        
        # Read file
        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
        
        total_lines = len(all_lines)
        
        # Take requested lines
        selected_lines = all_lines[:effective_lines]
        content = ''.join(selected_lines)
        
        # Apply byte limit
        truncated_by_bytes = False
        if limits.max_bytes > 0 and len(content.encode('utf-8')) > limits.max_bytes:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, limits.max_bytes
            )
        
        # Determine if truncated
        truncated = (len(selected_lines) < total_lines) or truncated_by_bytes
        
        # Generate truncation marker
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
        path: str, 
        lines: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """
        Read last N lines from file with limit enforcement.
        
        Args:
            path: Relative path to file
            lines: Requested number of lines
            limits: Client limits
        
        Returns:
            FileOpResult with content and metadata
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        # Apply limit
        if limits.max_lines > 0:
            effective_lines = min(lines, limits.max_lines)
        else:
            effective_lines = lines
        
        # Read file
        with open(abs_path, 'r', encoding='utf-8') as f:
            all_lines = f.readlines()
        
        total_lines = len(all_lines)
        
        # Take last N lines
        selected_lines = all_lines[-effective_lines:] if effective_lines > 0 else all_lines
        content = ''.join(selected_lines)
        
        # Apply byte limit
        truncated_by_bytes = False
        if limits.max_bytes > 0 and len(content.encode('utf-8')) > limits.max_bytes:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, limits.max_bytes
            )
        
        # Determine if truncated
        truncated = (len(selected_lines) < total_lines) or truncated_by_bytes
        
        # Generate truncation marker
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
        path: str, 
        start: int, 
        end: int,
        limits: ClientLimits
    ) -> FileOpResult:
        """
        Read line range from file with limit enforcement.
        
        Line numbers are 1-based (like text editors).
        
        Args:
            path: Relative path to file
            start: Start line (1-based, inclusive)
            end: End line (1-based, inclusive)
            limits: Client limits
        
        Returns:
            FileOpResult with content and metadata
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
            ValueError: Invalid line range
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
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
        
        # Convert to 0-based indexing
        start_idx = start - 1
        end_idx = min(end, total_lines)
        
        # Apply line limit
        requested_lines = end_idx - start_idx
        if limits.max_lines > 0:
            effective_lines = min(requested_lines, limits.max_lines)
            end_idx = start_idx + effective_lines
        
        # Extract lines
        selected_lines = all_lines[start_idx:end_idx]
        content = ''.join(selected_lines)
        
        # Apply byte limit
        truncated_by_bytes = False
        if limits.max_bytes > 0 and len(content.encode('utf-8')) > limits.max_bytes:
            content, truncated_by_bytes = truncate_to_bytes_safe(
                content, limits.max_bytes
            )
        
        # Determine if truncated
        truncated = (end_idx < end) or truncated_by_bytes
        
        # Generate truncation marker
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
    
    def write_file(self, path: str, content: str) -> dict:
        """
        Write content to file (overwrite).
        
        Args:
            path: Relative path to file
            content: Content to write
        
        Returns:
            dict with status and metadata
        
        Raises:
            PathValidationError: Path escapes workspace
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        # Ensure parent directory exists
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Write file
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
        query: str,
        path: str = ".",
        file_pattern: str = "*",
        max_results: int = 20,
        context_lines: int = 2,
        max_file_size_bytes: int = 1_048_576,
    ) -> dict:
        """
        Search for text within files (grep-like).
        
        Args:
            query: Text to search for (case-insensitive)
            path: Relative directory to search in
            file_pattern: Glob pattern for filenames (e.g. "*.py")
            max_results: Hard limit on matches returned
            context_lines: Lines of context before/after match
            max_file_size_bytes: Skip files larger than this
        
        Returns:
            dict with matches list, count, and truncated flag
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: Path doesn't exist
            NotADirectoryError: Path is not a directory
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")
        
        query_lower = query.lower()
        matches = []
        files_searched = 0
        files_skipped = 0
        truncated = False
        
        # Walk directory tree
        for dirpath, dirnames, filenames in os.walk(abs_path):
            # Skip common non-content directories
            dirnames[:] = [
                d for d in dirnames
                if d not in ("__pycache__", ".git", "node_modules", "venv")
            ]
            
            for filename in sorted(filenames):
                if truncated:
                    break
                
                # Apply file pattern filter
                file_path = Path(dirpath) / filename
                if file_pattern != "*" and not file_path.match(file_pattern):
                    continue
                
                # Skip large files
                try:
                    if file_path.stat().st_size > max_file_size_bytes:
                        files_skipped += 1
                        continue
                except OSError:
                    files_skipped += 1
                    continue
                
                # Skip binary files
                if self._is_binary(file_path):
                    files_skipped += 1
                    continue
                
                files_searched += 1
                
                # Search file content
                try:
                    with file_path.open('r', encoding='utf-8', errors='replace') as f:
                        lines = f.readlines()
                except (OSError, PermissionError):
                    files_skipped += 1
                    continue
                
                for line_idx, line in enumerate(lines):
                    if len(matches) >= max_results:
                        truncated = True
                        break
                    
                    if query_lower in line.lower():
                        # Gather context
                        ctx_start = max(0, line_idx - context_lines)
                        ctx_end = min(len(lines), line_idx + context_lines + 1)
                        
                        file_rel = str(
                            file_path.relative_to(self.workspace_root)
                        ).replace("\\", "/")
                        
                        matches.append({
                            "path": file_rel,
                            "line_number": line_idx + 1,  # 1-based
                            "line_content": line.rstrip("\n\r"),
                            "context_before": [
                                l.rstrip("\n\r")
                                for l in lines[ctx_start:line_idx]
                            ],
                            "context_after": [
                                l.rstrip("\n\r")
                                for l in lines[line_idx + 1:ctx_end]
                            ],
                        })
            
            if truncated:
                break
        
        return {
            "path": rel_path,
            "query": query,
            "matches": matches,
            "match_count": len(matches),
            "files_searched": files_searched,
            "files_skipped": files_skipped,
            "truncated": truncated,
        }
    
    def directory_tree(
        self,
        path: str,
        max_depth: int = 3,
        max_entries: int = 1000,
        exclude_patterns: Optional[List[str]] = None,
    ) -> dict:
        """
        Build recursive directory tree.
        
        Args:
            path: Relative path to root directory
            max_depth: Maximum recursion depth (0 = root only)
            max_entries: Hard limit on total entries returned
            exclude_patterns: Directory names to skip
        
        Returns:
            dict with tree structure, entry count, truncated flag
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: Path doesn't exist
            NotADirectoryError: Path is not a directory
        """
        if exclude_patterns is None:
            exclude_patterns = ["__pycache__", ".git", "node_modules", "venv"]
        
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")
        
        entry_count = [0]  # mutable counter for nested closure
        truncated = [False]
        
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
                
                # Skip excluded directories
                if item.is_dir() and item.name in exclude_patterns:
                    continue
                
                entry_count[0] += 1
                item_rel = str(item.relative_to(self.workspace_root)).replace("\\", "/")
                
                if item.is_dir():
                    node = {
                        "name": item.name,
                        "path": item_rel,
                        "type": "directory",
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
                        "type": "file",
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
    
    def append_file(self, path: str, content: str) -> dict:
        """
        Append content to file.
        
        Args:
            path: Relative path to file
            content: Content to append
        
        Returns:
            dict with status and metadata
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Cannot append to non-existent file: {rel_path}")
        
        # Append to file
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
        path: str,
        edits: list[EditOperation],
    ) -> dict:
        """
        Apply search-and-replace edits to a file. Pure logic — does NOT write to disk.
        
        Validates all edits atomically before applying any. Returns the modified
        content and a unified diff for the caller (adapter) to decide on next steps.
        
        Args:
            path: Relative path to file
            edits: List of EditOperation (old_text → new_text)
        
        Returns:
            dict with keys: path, content_after, diff, edits_applied
        
        Raises:
            PathValidationError: Path escapes workspace
            FileNotFoundError: File doesn't exist
            ValueError: File is not a regular file, is binary, exceeds size limit,
                        or edits list is empty
            EditValidationError: One or more edits failed validation (not found,
                                 multiple matches). Contains per-edit details.
        """
        # 0) Input guard
        if not edits:
            raise ValueError("edits list must not be empty")
        
        # 1) Path validation
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )
        
        # 2) File existence
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")
        
        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")
        
        # 3) Binary check
        if self._is_binary(abs_path):
            raise ValueError(f"Cannot edit binary file: {rel_path}")
        
        # 4) Size guard
        file_size = abs_path.stat().st_size
        if file_size > self.EDIT_MAX_FILE_SIZE:
            raise ValueError(
                f"File too large for edit: {file_size} bytes "
                f"(limit {self.EDIT_MAX_FILE_SIZE} bytes): {rel_path}"
            )
        
        # 5) Read content
        original = abs_path.read_text(encoding='utf-8')
        
        # 6) Validation pass — check ALL edits before applying any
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
        
        # 7) Apply edits sequentially (all validated, each old_text is unique)
        content = original
        for edit in edits:
            content = content.replace(edit.old_text, edit.new_text, 1)
        
        # 8) Generate diff
        diff = self._generate_diff(rel_path, original, content)
        
        return {
            "path": rel_path,
            "content_after": content,
            "diff": diff,
            "edits_applied": len(edits),
        }
    
    def delete_file(self, path: str) -> dict:
        """
        Validate path and delete the target file.

        Args:
            path: Workspace-relative path

        Returns:
            {"path": rel_path, "bytes_deleted": int}

        Raises:
            FileNotFoundError: If file does not exist
            IsADirectoryError: If path is a directory
            PathValidationError: If path is outside workspace
        """
        abs_path, rel_path = resolve_and_validate_path(
            self.workspace_root, path
        )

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
        """
        Calculate SHA256 hash of file content.

        Args:
            abs_path: Absolute path to file (caller validates).

        Returns:
            Hash string in format "sha256:<hex>".

        Raises:
            FileNotFoundError: file does not exist
            OSError: file unreadable
        """
        sha256 = hashlib.sha256()
        with abs_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return f"sha256:{sha256.hexdigest()}"

