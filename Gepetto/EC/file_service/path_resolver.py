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
trustworthy containment verdict: "does the requested path resolve to a location
contained within this client root, and what is it (absolute + canonical
relative)?"

Responsibility boundary (the whole reason the module exists):
- Boundary validity (the root itself) -> here. Fail fast with a typed code
  rather than return containment for a boundary that does not exist.
- Containment (does the resolved path stay inside the root) -> here. The single
  security verdict; covers '..'-traversal, absolute escape, and symlink escape
  (resolve() follows the link before we check).
- Target existence -> NOT here. Belongs to the operation (file_ops),
  per-operation (read must exist, write-new must not).
- Request shape (absolute vs relative input) -> NOT here. Derivable from the
  raw input by whoever holds it (check_access), not a product of resolution.
- Leaf link status -> here, for Move endpoints only (`resolve_move_endpoint`).
  It has to sit here because resolution is what erases it: once the leaf is
  followed, a link and its target are indistinguishable.

resolve() returns a value (ResolvedPath | PathResolutionError); it never raises
for a boundary failure. The leaf is governance-free and isolated-testable.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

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
    `detail` carries the human-readable specifics. `resolved` carries the
    escaping absolute path for `outside_client_root` (so the consumer can
    report WHERE it escaped without re-resolving); None for the other codes.
    This taxonomy is the resolver's communication channel."""
    code: Literal[
        "outside_client_root",
        "invalid_path",
        "root_missing",
        "root_not_directory",
        "symlink_endpoint",
    ]
    requested_path: str
    client_root: str | None
    detail: str
    resolved: Path | None = None


def resolve(
    client_root: str | Path,
    requested_path: str,
) -> ResolvedPath | PathResolutionError:
    """Resolve `requested_path` against `client_root` (see module docstring).

    Symlink note: resolve() runs with strict=False, so a non-existent target
    still resolves symbolically -- a symlink whose target lies outside the root
    is still caught, even when that target does not exist.
    """
    root_resolved = _resolve_root(client_root, requested_path)
    if isinstance(root_resolved, PathResolutionError):
        return root_resolved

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
        _emit_boundary_event(requested_path, root_resolved, detail)
        return PathResolutionError(
            "outside_client_root", requested_path, str(client_root), detail,
            resolved=full_resolved,
        )

    # --- 3b. Containment: the single security verdict.
    try:
        relative = full_resolved.relative_to(root_resolved)
    except ValueError:
        detail = f"resolved path escapes client_root: {full_resolved}"
        _emit_boundary_event(requested_path, root_resolved, detail)
        return PathResolutionError(
            "outside_client_root", requested_path, str(client_root), detail,
            resolved=full_resolved,
        )

    # Canonical forward-slash relative (stable output contract).
    canonical_relative = str(relative).replace("\\", "/")
    return ResolvedPath(
        absolute=full_resolved,
        relative=canonical_relative,
        client_root=root_resolved,
    )


def _resolve_root(
    client_root: str | Path,
    requested_path: str,
) -> Path | PathResolutionError:
    """Validate the boundary itself and return it resolved.

    Split out so every entry point below validates the root by the SAME rules;
    a second spelling of "is this root usable" is a second boundary.
    """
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
    return root_resolved


def resolve_move_endpoint(
    client_root: str | Path,
    requested_path: str,
) -> ResolvedPath | PathResolutionError:
    """`resolve`, preceded by a refusal of a LINK LEAF (BL-084/D4).

    Containment is unchanged and still `resolve`'s: this adds one rule ahead of
    it, and only for a Move endpoint.

    The rule has to run BEFORE resolution because resolution is what destroys
    the distinction. `resolve()` follows the leaf, so a symlink and its target
    arrive here as the same absolute path -- by then there is no way to tell
    whether the caller named the link or the file, and Move must not guess: the
    two are different objects and moving the wrong one is silent damage.

    Exactly two leaf kinds are refused, `is_symlink()` and `is_junction()`.
    Other Windows reparse tags -- cloud placeholders, dedup stubs -- are
    ordinary files wearing a tag, and rejecting them would make Move unusable
    on a OneDrive-backed or deduplicated workspace.

    Only the LEAF. A symlinked directory on the way to the endpoint stays
    allowed; where it leads is a containment question, and follow-then-jail
    already answers it.
    """
    root_resolved = _resolve_root(client_root, requested_path)
    if isinstance(root_resolved, PathResolutionError):
        return root_resolved

    if "\x00" in requested_path:
        return PathResolutionError(
            "invalid_path", requested_path, str(client_root),
            "requested_path contains a null byte",
        )

    try:
        req = Path(requested_path)
        # Unresolved on purpose: the whole point is to look at the leaf as
        # named, before anything follows it.
        leaf = req if req.is_absolute() else root_resolved / req
        is_link = leaf.is_symlink() or leaf.is_junction()
    except (ValueError, OSError) as e:
        return PathResolutionError(
            "invalid_path", requested_path, str(client_root),
            f"requested_path is not a usable path: {e}",
        )

    if is_link:
        return PathResolutionError(
            "symlink_endpoint", requested_path, str(client_root),
            f"endpoint leaf is a symlink or junction: {leaf}",
        )

    return resolve(client_root, requested_path)


def _emit_boundary_event(
    requested_path: str,
    client_root: Path,
    detail: str,
) -> None:
    """Security-relevant boundary-reject event, emitted at the decision point.
    A single structured log line -- Epoptis can define a richer event contract
    (including any sub-classification, e.g. symlink vs traversal) once a
    consumer for that distinction exists. NEEDS-EPOPTIS-CONTRACT.
    """
    logger.warning(
        "path_resolver boundary_rejected requested_path=%r client_root=%r detail=%s",
        requested_path, str(client_root), detail,
    )
