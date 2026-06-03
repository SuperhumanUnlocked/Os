# ---
# Header_Standard: "V1.4"
# Title: "Access Service Path Resolver"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.PathResolver"
# FilePath: "Gepetto/EC/file_service/path_resolver.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Experimental"
# Status: "Active"
# Summary: >
#   Governance-free boundary leaf. Resolves a requested path against a single
#   client root to an absolute + canonical-relative path, or a typed rejection.
#   Validates the boundary (root) and containment; does NOT check target
#   existence (operation's job) and does NOT record request shape (caller's).
# Version: "0.1.0"
# DocID: "a7c1e9d2b4f3486591ac0db7e5f21340"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Access Service Path Resolver

The single place that turns a per-client boundary plus a requested path into a
trustworthy containment verdict. It answers exactly one question:

    "Does the requested path resolve to a location contained within this
     client root, and what is it (absolute + canonical relative)?"

Responsibility boundary (this is the whole reason the module exists):
- Boundary validity (the root itself) -> here. A resolver that "succeeds"
  against a missing/non-directory root would return containment for a boundary
  that does not exist (false-valid); we fail fast with a typed code instead.
- Containment (does the resolved path stay inside the root) -> here. This is
  the single security verdict; it covers '..'-traversal, absolute escape, and
  symlink escape (resolve() follows the link before we check).
- Target existence (does the file exist) -> NOT here. That belongs to the
  operation (file_ops), per-operation (read must exist, write-new must not).
- Request shape (was the input absolute or relative) -> NOT here. That is
  derivable from the raw input by whoever holds it (check_access) and is not a
  product of resolution.

resolve() returns a value (ResolvedPath | PathResolutionError); it never raises
for a boundary failure. The leaf is governance-free and isolated-testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
import logging
import os

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedPath:
    """Outcome of a successful boundary resolution.

    absolute:    the resolved, link-followed absolute path (used for I/O).
    relative:    canonical relative path inside the root, forward slashes
                 (stable output contract, matches historical file_ops form).
    client_root: the resolved root used as the boundary. Provenance only --
                 NOT to be re-resolved against.
    """
    absolute: Path
    relative: str
    client_root: Path


@dataclass(frozen=True)
class PathResolutionError:
    """Typed rejection. `code` is the machine-actionable failure class;
    `detail` carries the human-readable specifics (e.g. the precise drive
    mismatch). This taxonomy is the resolver's communication channel."""
    code: Literal[
        "outside_client_root",
        "invalid_path",
        "root_missing",
        "root_not_directory",
    ]
    requested_path: str
    client_root: str | None
    detail: str


def resolve(
    client_root: str | Path,
    requested_path: str,
) -> ResolvedPath | PathResolutionError:
    """Resolve `requested_path` against `client_root` (see module docstring).

    Symlink note: resolve() runs with strict=False, so a non-existent target
    still resolves symbolically -- a symlink whose target lies outside the root
    is still caught, even when that target does not exist.
    """
    # --- 1. Boundary validity (the root IS the boundary).
    if client_root is None or str(client_root) == "":
        return PathResolutionError(
            "root_missing", requested_path, None,
            "client_root is empty or None",
        )
    try:
        root_resolved = Path(client_root).resolve()
    except (ValueError, OSError) as e:
        return PathResolutionError(
            "root_missing", requested_path, str(client_root),
            f"client_root could not be resolved: {e}",
        )
    if not root_resolved.exists():
        return PathResolutionError(
            "root_missing", requested_path, str(client_root),
            f"client_root does not exist: {root_resolved}",
        )
    if not root_resolved.is_dir():
        return PathResolutionError(
            "root_not_directory", requested_path, str(client_root),
            f"client_root is not a directory: {root_resolved}",
        )

    # --- 2. Path syntax. A null byte is universally invalid and must never
    #        reach file I/O; reject it as a typed syntax error here rather
    #        than let it surface as an opaque error mid-operation. (The
    #        try/except below is a backstop for platform-specific resolve
    #        errors -- resolve() does not raise on null bytes everywhere.)
    if "\x00" in requested_path:
        return PathResolutionError(
            "invalid_path", requested_path, str(client_root),
            "requested_path contains a null byte",
        )

    # --- 2b. Resolution. An absolute input wins over the root (pathlib join
    #         semantics); its escape is caught in step 3.
    try:
        req = Path(requested_path)
        full_resolved = (
            req.resolve() if req.is_absolute()
            else (root_resolved / req).resolve()
        )
    except (ValueError, OSError) as e:
        return PathResolutionError(
            "invalid_path", requested_path, str(client_root),
            f"requested_path is not a usable path: {e}",
        )

    # --- 3a. Windows drive / UNC anchor mismatch. relative_to already denies
    #         cross-anchor paths; this explicit check preserves the precise
    #         diagnostic the old per-client helper emitted. Verdict still maps
    #         to outside_client_root.
    abs_drive = (full_resolved.drive or "").lower()
    root_drive = (root_resolved.drive or "").lower()
    if bool(abs_drive) != bool(root_drive) or (
        abs_drive and root_drive and abs_drive != root_drive
    ):
        detail = f"path anchor/drive mismatch: '{abs_drive}' vs '{root_drive}'"
        _emit_boundary_event("boundary_rejected", requested_path, root_resolved, detail)
        return PathResolutionError(
            "outside_client_root", requested_path, str(client_root), detail,
        )

    # --- 3b. Containment: the single security verdict.
    try:
        relative = full_resolved.relative_to(root_resolved)
    except ValueError:
        symlink_caused = _escape_is_symlink_caused(
            root_resolved, requested_path, full_resolved
        )
        event = "symlink_escape_rejected" if symlink_caused else "boundary_rejected"
        detail = f"resolved path escapes client_root: {full_resolved}"
        _emit_boundary_event(event, requested_path, root_resolved, detail)
        return PathResolutionError(
            "outside_client_root", requested_path, str(client_root), detail,
        )

    # --- 4. Success. Canonical forward-slash relative (stable output contract).
    canonical_relative = str(relative).replace("\\", "/")
    return ResolvedPath(
        absolute=full_resolved,
        relative=canonical_relative,
        client_root=root_resolved,
    )


def _escape_is_symlink_caused(
    root_resolved: Path,
    requested_path: str,
    full_resolved: Path,
) -> bool:
    """Best-effort observability label, never the deny verdict.

    An escape is symlink-caused when the path stays inside the root under pure
    lexical normalization (no link-following) but escapes once symlinks are
    resolved. An absolute input or a '..'-escape is lexical, not link-caused.
    NEEDS-EPOPTIS-CONTRACT.
    """
    req = Path(requested_path)
    if req.is_absolute():
        return False
    lexical = Path(os.path.normpath(str(root_resolved / req)))
    try:
        lexical.relative_to(root_resolved)
        return True
    except ValueError:
        return False


def _emit_boundary_event(
    event: str,
    requested_path: str,
    client_root: Path,
    detail: str,
) -> None:
    """Security-relevant boundary-reject event, emitted at the decision point.
    Until Epoptis defines an event contract this is a structured log line.
    NEEDS-EPOPTIS-CONTRACT.
    """
    logger.warning(
        "path_resolver boundary reject event=%s requested_path=%r "
        "client_root=%r detail=%s",
        event, requested_path, str(client_root), detail,
    )
