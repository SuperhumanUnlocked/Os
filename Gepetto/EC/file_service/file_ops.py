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
#   resolved by PathResolver upstream); holds no workspace_root. The edit and
#   read paths share one snapshot loader (BL-084 AP-1), so content, sha, line
#   model and newline convention always describe the same single read. Also
#   owns the governed Move surface (AP-3): endpoint fingerprints, the
#   case-only/same-object classification, and the two native Windows
#   rename/replace calls -- filesystem truth only, never policy.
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
import errno
import hashlib
import os
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import List, Optional

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.contracts.tool_catalog import param_default as _DEF
from Gepetto.EC.file_service import bounds
from Gepetto.EC.file_service.path_resolver import ResolvedPath

# Entry-type vocabulary: ONE canonical set, two roles (PM ruling, BL-122 AP-9).
# `find` FILTERS on these words; list/stat/tree LABEL entries with them. Every
# word is bound by identity from the contract -- this module holds no literal.
# The unpack doubles as a structural guard: if FIND_TYPE ever changes arity it
# raises at import rather than silently mis-binding.
_TYPE_ANY, _TYPE_FILE, _TYPE_DIRECTORY = _fileops.FIND_TYPE.values
# Output-only label, declared beside the enum but deliberately outside it --
# see contracts/domains/fileops.py for why it is not filterable.
_TYPE_OTHER = _fileops.ENTRY_TYPE_OTHER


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
    # SHA-256 of the WHOLE file's raw bytes, 64 lowercase hex, taken from the
    # same single read that produced `content` (BL-084 AP-1 M1). Whole-file, not
    # payload-of-this-response: it is the base token a caller echoes back as
    # edit_range's base_sha256, so it must identify the file, not the slice. A
    # reduced read still reports the file's sha -- `reduction` says the content
    # is partial. Optional so a result built without a snapshot (tests, future
    # non-file sources) stays constructible.
    file_sha256: Optional[str] = None
    # BL-128 AP-2: the `reduction` wire value (fileops.reduction_body) when the
    # read actually lost content; None otherwise, and then absent from the dict
    # -- an unreduced result carries no `reduction` key, never a null one.
    reduction: Optional[dict] = None

    def to_dict(self) -> dict:
        """Convert to dict for adapter formatting"""
        result = asdict(self)
        if result[_fileops.REDUCTION_KEY] is None:
            del result[_fileops.REDUCTION_KEY]
        return result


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


class ReasonError(ValueError):
    """A typed refusal carrying a token declared in contracts.domains.fileops.

    `details` keys are exactly that reason's declared `data_fields` -- enforced
    in __init__, so a producer cannot quietly add a field (or leak one, which
    for stale_base is the whole point) and have it reach a surface.

    Subclasses ValueError DELIBERATELY: every current consumer of the edit path
    already maps ValueError onto its typed edit_invalid family, so these
    refusals degrade into an existing, handled shape instead of escaping as an
    unclassified exception. A consumer that wants the precise token catches
    this first and reads `.reason` / `.details`; one that does not keeps
    working unchanged.
    """

    def __init__(self, reason: str, message: str, **details: object) -> None:
        super().__init__(message)
        declared = _fileops.failure_reason(reason)
        allowed = set(declared.data_fields)
        supplied = set(details)
        if supplied != allowed:
            raise ValueError(
                f"reason {reason!r} declares data fields {sorted(allowed)}, "
                f"got {sorted(supplied)}"
            )
        self.reason = reason
        self.details: dict[str, object] = dict(details)


class EditReasonError(ReasonError):
    """A typed refusal from the stale-safe edit surface (BL-084 AP-1)."""


class MoveReasonError(ReasonError):
    """A typed refusal from the governed Move surface (BL-084 AP-3).

    Its own class, not a shared one: a consumer that handles Move refusals must
    not accidentally catch an edit refusal (or the reverse) just because both
    are typed. The reason vocabularies are disjoint by declaration, and so are
    the surfaces that raise them.
    """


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


# --- reduction events (BL-128 AP-2) ------------------------------------------
#
# Each producer records a ReductionEvent at the cut site, before the dropped
# material is gone, and only when the cut provably omitted something (D8).
# `available` is filled only where this producer already knows it; it never
# pays for an extra walk to learn it.


def _tool_event(
    reason: str,
    unit: str,
    limit: Optional[int] = None,
    delivered: Optional[int] = None,
    available: Optional[int] = None,
) -> _fileops.ReductionEvent:
    """A tool-stage event; validation lives in the contract type."""
    return _fileops.ReductionEvent(
        stage=_fileops.STAGE_TOOL,
        reason=reason,
        unit=unit,
        limit=limit,
        delivered=delivered,
        available=available,
    )


def _byte_capped(
    content: str,
    limits: "ClientLimits",
    events: List[_fileops.ReductionEvent],
) -> str:
    """Apply the hard byte cap; record a byte_limit event when it cut."""
    effective = effective_byte_cap(limits)
    available = len(content.encode('utf-8'))
    if available <= effective:
        return content
    content, _ = truncate_to_bytes_safe(content, effective)
    events.append(_tool_event(
        _fileops.REASON_BYTE_LIMIT, _fileops.UNIT_BYTES,
        limit=effective,
        delivered=len(content.encode('utf-8')),
        available=available,
    ))
    return content


def _with_reduction(result: dict, events: List[_fileops.ReductionEvent]) -> dict:
    """Attach `reduction` to a collection body only when something was cut."""
    body = _fileops.reduction_body(events)
    if body is not None:
        result[_fileops.REDUCTION_KEY] = body
    return result


def _has_eligible_child(
    dir_path, excluded, *, follow_symlinks: bool = True,
) -> Optional[bool]:
    """D9 depth probe: does this directory hold anything the walk would have
    delivered one level deeper?

    One non-recursive scandir that stops at the first eligible child -- a file,
    or a directory whose name is not excluded. `follow_symlinks` mirrors the
    caller's walk: directory_tree records any entry, while find never follows a
    symlink and so can only ever return a real file or directory. True: an
    eligible descendant is evidenced. False: confirmed none. None: unreadable
    -- indeterminate, which is NOT reclassified as empty.
    """
    try:
        with os.scandir(dir_path) as it:
            for entry in it:
                is_dir = entry.is_dir(follow_symlinks=follow_symlinks)
                if is_dir and entry.name in excluded:
                    continue
                if follow_symlinks or is_dir or entry.is_file(follow_symlinks=False):
                    return True
    except OSError:
        return None
    return False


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


# ---------------------------------------------------------------------------
# One-read file snapshot: content, identity and line model from a single read
# ---------------------------------------------------------------------------
#
# BL-084 AP-1 M1. Before this, `edit_file` read the file for materialization and
# `calculate_file_hash` re-opened it for the pre-hash: two reads, and the window
# between them was unprotected -- the bytes that were edited and the bytes that
# were hashed could be different bytes. `load_snapshot` closes that window by
# construction: one `read_bytes()`, and every derived fact (sha, text, lines,
# newline convention) comes from that one buffer. There is no second read to
# drift against.
#
# The snapshot is file_ops-INTERNAL. `FileSnapshot` is not a wire shape; only
# named scalars off it (file_sha256, source_sha256) ever reach an adapter.

NEWLINE_LF = "LF"
NEWLINE_CRLF = "CRLF"
NEWLINE_MIXED = "MIXED"

# The three line terminators, and ONLY these three. Deliberately not
# str.splitlines(), which additionally splits on \f, \x1c-\x1e, \x85, \u2028 and
# \u2029: those are ordinary in-line characters to every editor, diff tool and
# line-numbering scheme a caller reasons with, so splitting on them would make
# file_ops' line numbers disagree with the caller's -- an off-by-N that silently
# edits the wrong range. The regex alternation puts \r\n first so it wins over
# the bare \r.
_LINE_TERMINATORS = re.compile(r"\r\n|\r|\n")
_NON_LF_TERMINATORS = re.compile(r"\r\n|\r")

# Null-byte sniff window; mirrors _is_binary's sample_size so the edit paths and
# search_content agree on what "binary" means.
_BINARY_SNIFF_BYTES = 1024


def detect_newline_convention(decoded: str) -> str:
    """Classify a decoded (NOT yet normalized) text's line-terminator convention.

    Returns NEWLINE_LF, NEWLINE_CRLF or NEWLINE_MIXED. The classification answers
    exactly one question: can this file's terminators be re-emitted faithfully
    from an LF-normalized edit?

      - no terminator at all -> LF. There is nothing to reproduce, so the neutral
        default round-trips byte-exactly whatever the caller writes.
      - exactly one kind, \\r\\n -> CRLF; exactly one kind, \\n -> LF.
      - two or more kinds -> MIXED. Re-emitting would have to guess per line.
      - one kind, but a bare \\r (classic Mac) -> MIXED. It is internally
        consistent, but this module declares no CR convention to emit it back
        under, and inventing one here would be a contract change. MIXED is the
        honest answer, and its only consequence is that the edit paths refuse the
        file instead of silently rewriting its terminators.
    """
    crlf = decoded.count("\r\n")
    lone_cr = decoded.count("\r") - crlf
    lone_lf = decoded.count("\n") - crlf

    kinds = (crlf > 0) + (lone_lf > 0) + (lone_cr > 0)
    if kinds == 0:
        return NEWLINE_LF
    if kinds > 1:
        return NEWLINE_MIXED
    if crlf:
        return NEWLINE_CRLF
    if lone_lf:
        return NEWLINE_LF
    return NEWLINE_MIXED


def split_lines(lf_text: str) -> tuple[str, ...]:
    """Split LF-normalized text into logical lines WITHOUT their terminators.

    The inverse of `render_lines` for a given convention/final-newline pair.
    A trailing terminator does NOT open a new line: "a\\n" is one line, "a\\n\\n"
    is two ("a" and ""), and "" is zero lines (an empty file has no line 1 --
    which is what makes edit_range's `line_count == 0` rejection reachable).
    """
    if not lf_text:
        return ()
    parts = lf_text.split("\n")
    if parts and parts[-1] == "":
        parts.pop()
    return tuple(parts)


def render_lines(lines: tuple[str, ...], newline: str, ends_with_newline: bool) -> str:
    """Re-emit logical lines under a convention + final-newline state.

    Byte-exact inverse of `split_lines`: render(split(t)) == t for any text whose
    snapshot produced `newline`/`ends_with_newline`. An empty line list renders as
    the empty string even when the source ended with a newline -- a file whose
    every line was deleted is empty, not a lone terminator.
    """
    if not lines:
        return ""
    sep = "\r\n" if newline == NEWLINE_CRLF else "\n"
    return sep.join(lines) + (sep if ends_with_newline else "")


def _project_append_text(content: str, newline: str) -> str:
    """Re-emit caller text under one already-classified convention.

    LF-normalize with the same substitution `load_snapshot` uses, then
    `render_lines`, so each terminator is emitted once. A CRLF caller
    appended to a CRLF target therefore stays CRLF, not ``\\r\\r\\n``.
    The caller's own final-newline state is kept: append does not add or
    drop a terminator the caller did not write.
    """
    lf = _NON_LF_TERMINATORS.sub("\n", content)
    return render_lines(split_lines(lf), newline, lf.endswith("\n"))


@dataclass(frozen=True, slots=True)
class FileSnapshot:
    """Everything one read of a file yields. file_ops-internal, never a wire shape.

    `sha256` identifies the exact bytes `text` was decoded from, so a caller that
    echoes it back as a base token is asserting a state this process actually
    observed -- not one it inferred from a second, later read.
    """

    sha256: str                     # 64 lowercase hex over the raw bytes
    text: str                       # UTF-8 decoded, LF-normalized logical view
    lines: tuple[str, ...]          # logical lines, terminators stripped
    newline: str                    # NEWLINE_LF | NEWLINE_CRLF | NEWLINE_MIXED
    ends_with_newline: bool
    size_bytes: int
    has_null_byte: bool

    @property
    def line_count(self) -> int:
        return len(self.lines)

    @property
    def is_mixed(self) -> bool:
        return self.newline == NEWLINE_MIXED

    def slice_text(self, start_idx: int, end_idx: int) -> str:
        """The LF text of lines[start_idx:end_idx], terminators included exactly
        as a universal-newline readlines() slice would carry them: every selected
        line keeps its terminator except a final line that the file itself did
        not terminate. Preserves read_range's historical payload byte-for-byte.
        """
        selected = self.lines[start_idx:end_idx]
        if not selected:
            return ""
        trailing = end_idx < self.line_count or self.ends_with_newline
        return "\n".join(selected) + ("\n" if trailing else "")

    def render(self, lf_text: str) -> str:
        """Project edited LF text back into this file's own convention and
        final-newline state (BL-084 AP-1 M2/M3). Routed through split_lines so an
        edit that added or removed a trailing terminator cannot change the file's
        final-newline state as a side effect.
        """
        return render_lines(split_lines(lf_text), self.newline, self.ends_with_newline)


def load_snapshot(abs_path: Path) -> FileSnapshot:
    """Read a file ONCE and derive its identity, text, line model and convention.

    The single `read_bytes()` below is the whole point: sha and content can never
    describe different bytes, because there is only one buffer. Raises
    UnicodeDecodeError (a ValueError subclass, so it lands in the callers'
    existing typed ValueError family) when the bytes are not UTF-8.
    """
    raw = abs_path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    decoded = raw.decode('utf-8')

    newline = detect_newline_convention(decoded)
    text = _NON_LF_TERMINATORS.sub("\n", decoded)

    return FileSnapshot(
        sha256=sha256,
        text=text,
        lines=split_lines(text),
        newline=newline,
        ends_with_newline=text.endswith("\n"),
        size_bytes=len(raw),
        has_null_byte=b"\x00" in raw[:_BINARY_SNIFF_BYTES],
    )


# Bound by identity to the contract declaration, so the admissibility rule has
# one source across the catalog schema, the MCP projection and this validator.
_SHA256_HEX = re.compile(_fileops.SHA256_HEX_PATTERN)


def is_sha256_hex(value: object) -> bool:
    """True for exactly 64 LOWERCASE hex characters -- the one sha spelling.

    Deliberately not case-insensitive. Since BL-084 AP-1 WO-1-B this is also the
    spelling `calculate_file_hash` emits: the "sha256:<hex>" prefix is gone, so
    there is exactly ONE way to spell a target hash in this system. Two
    spellings of one hash would have meant two ways to be equal and a third to
    be accidentally unequal, and the pending and auto paths could not have
    shared a single check.
    """
    return isinstance(value, str) and _SHA256_HEX.fullmatch(value) is not None


# ============================================================================
# Governed Move: endpoint identity, classification, and the native primitive
# ============================================================================
#
# BL-084/D4 and /D6. The whole Move surface below is filesystem TRUTH: what the
# endpoints are, whether they are still what they were, and the two native
# calls that carry one out. No policy lives here -- who may move what is
# AccessService's answer, and this module never sees a client.


@dataclass(frozen=True, slots=True)
class MoveFingerprint:
    """Identity + mtime of one Move endpoint, as observed by stat.

    `dev` and `ino` are STRINGS. Not a stylistic choice: a Windows volume
    serial and file index routinely exceed a signed 64-bit integer (this tree
    measured st_dev = 17729686738252587219), so anything persisting them as an
    integer column would silently misrepresent them. Keeping the observed
    decimal form as text is the representation that survives intact from stat
    through the pending record and back.

    No content hash, by design. Move does not read the file: hashing a
    multi-gigabyte source in order to rename it would make the cost of the
    operation proportional to the size of a file whose bytes never move.
    Identity plus size plus mtime_ns answers the only question Move asks --
    "is this still the object that was authorized?" -- at O(1).
    """

    dev: str
    ino: str
    size: int
    mtime_ns: int

    @classmethod
    def of(cls, abs_path: Path) -> "MoveFingerprint":
        """Fingerprint an existing path. Propagates OSError if it cannot stat."""
        st = abs_path.stat()
        return cls(
            dev=str(st.st_dev),
            ino=str(st.st_ino),
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
        )


@dataclass(frozen=True, slots=True)
class MovePlan:
    """Everything a Move needs in order to be re-checked and then carried out.

    Produced once at authorization and re-validated at execution against the
    live filesystem -- a record of what was observed and approved, never a
    cache to act on. `destination` is the EXECUTION destination and may differ
    in letter case from the resolved destination path; see
    `execution_destination`.

    `destination_fingerprint` is None exactly when `destination_was_present` is
    False. Absence is recorded as absence: a placeholder would be a fingerprint
    nothing ever observed, and the execution check comparing against it would
    be comparing against a fiction.
    """

    source: Path
    destination: Path
    source_relative: str
    destination_relative: str
    source_fingerprint: MoveFingerprint
    destination_fingerprint: Optional[MoveFingerprint]
    destination_was_present: bool
    overwrite: bool
    case_only: bool


# How the source/destination pair relate, by filesystem identity.
MOVE_DISTINCT = "distinct"
MOVE_CASE_ONLY = "case_only"
MOVE_SAME_OBJECT = "same_object"


def classify_move_pair(source: Path, destination: Path) -> str:
    """Distinct, case-only, or the same object.

    A case-only rename is the ONE same-object move that is performed, so it has
    to be separated from every other way two paths can name one file. All four
    conditions are required (BL-084/D4):

      same parent      -- a same-name move across directories is not a rename
      normcase-equal   -- the leaves differ only in how they are spelled
      spelling differs -- an identical spelling is a no-op, not a rename
      samefile         -- on a case-SENSITIVE filesystem the two would be
                          different files, and renaming would then be an
                          ordinary move that must not claim case_only

    Anything else `samefile` reports true -- a hardlink, the same path given
    twice -- is `same_object`: there is no rename to perform and the caller has
    almost certainly named the wrong destination.

    `samefile` needs both paths to exist; a missing destination raises OSError,
    which means the two cannot be one object, so it classifies as distinct.
    """
    try:
        same = os.path.samefile(source, destination)
    except OSError:
        return MOVE_DISTINCT
    if not same:
        return MOVE_DISTINCT

    same_parent = os.path.normcase(str(source.parent)) == os.path.normcase(
        str(destination.parent)
    )
    normcase_equal = os.path.normcase(source.name) == os.path.normcase(
        destination.name
    )
    spelling_differs = source.name != destination.name
    if same_parent and normcase_equal and spelling_differs:
        return MOVE_CASE_ONLY
    return MOVE_SAME_OBJECT


def execution_destination(resolved_destination: Path, requested_leaf: str) -> Path:
    """The path a Move actually writes to: resolved parent + the leaf as asked.

    A case-only rename would otherwise be inexpressible. `Path.resolve`
    canonicalizes the leaf to the casing already on disk, so resolving
    "notes.MD" over an existing "notes.md" hands back "notes.md" -- rename to
    that and nothing changes. The parent comes from the resolved path (it is
    jailed and link-followed, and containment depends on it); only the final
    component is restored to what the caller wrote.
    """
    return resolved_destination.parent / requested_leaf


def plan_move(
    source: ResolvedPath,
    destination: ResolvedPath,
    requested_destination_leaf: str,
    overwrite: bool,
) -> MovePlan:
    """Observe both endpoints and produce the MovePlan, or refuse.

    Raises MoveReasonError with a declared token:
      source_is_destination       the pair names one object and it is not a
                                  case-only rename
      destination_parent_missing  nothing to move INTO; Move never creates
                                  directories, because that would turn one
                                  approved operation into two mutations
      destination_exists          occupied, and overwrite was not asked for

    Order matters. Classification runs FIRST: on a case-insensitive filesystem
    a case-only rename's destination reports `exists()` -- it IS the source --
    so checking occupancy first would refuse the one same-object move that is
    legal.
    """
    src_abs = source.absolute
    dest_abs = execution_destination(destination.absolute, requested_destination_leaf)

    relation = classify_move_pair(src_abs, dest_abs)
    if relation == MOVE_SAME_OBJECT:
        raise MoveReasonError(
            _fileops.SOURCE_IS_DESTINATION.name,
            "source and destination are the same file",
        )
    case_only = relation == MOVE_CASE_ONLY

    if not dest_abs.parent.is_dir():
        raise MoveReasonError(
            _fileops.DESTINATION_PARENT_MISSING.name,
            "destination parent directory does not exist",
        )

    # A case-only rename has no independent destination object to weigh: what
    # sits at that path IS the source. Recording it as present would demand an
    # overwrite the caller should never have to ask for to change a letter.
    destination_present = False if case_only else dest_abs.exists()
    if destination_present and not overwrite:
        raise MoveReasonError(
            _fileops.DESTINATION_EXISTS.name,
            "destination already exists and overwrite was not requested",
        )

    return MovePlan(
        source=src_abs,
        destination=dest_abs,
        source_relative=source.relative,
        destination_relative=destination.relative,
        source_fingerprint=MoveFingerprint.of(src_abs),
        destination_fingerprint=(
            MoveFingerprint.of(dest_abs) if destination_present else None
        ),
        destination_was_present=destination_present,
        overwrite=overwrite,
        case_only=case_only,
    )


# Windows error codes this module has to tell apart. errno collapses all the
# permission-ish outcomes onto EACCES, so the distinction exists only in
# `winerror` -- measured on this tree's S1 host, not inferred.
_WINERROR_ACCESS_DENIED = 5
_WINERROR_SHARING_VIOLATION = 32
_WINERROR_LOCK_VIOLATION = 33
_WINERROR_NOT_SAME_DEVICE = 17


def _is_sharing_violation(err: OSError) -> bool:
    return getattr(err, "winerror", None) in (
        _WINERROR_SHARING_VIOLATION,
        _WINERROR_LOCK_VIOLATION,
    )


def _is_cross_device(err: OSError) -> bool:
    """EXDEV by either spelling: CPython reports errno 18 AND winerror 17 for a
    cross-volume rename on Windows; other hosts report only errno."""
    return (
        err.errno == errno.EXDEV
        or getattr(err, "winerror", None) == _WINERROR_NOT_SAME_DEVICE
    )


def blocked_move_endpoint(source: Path, destination: Path) -> str:
    """Which endpoint a sharing/permission failure came from, by probing.

    Windows reports these failures for the OPERATION, not for a handle, so the
    endpoint has to be established rather than read off the error.

    The probe is `os.replace(path, path)`: renaming a path onto ITSELF. That is
    not a roundabout way of opening the file, it is the only probe that asks
    the right question -- an ordinary open succeeds against a handle another
    process opened with default sharing, while a rename does not, which is
    exactly the failure being attributed. Renaming a file onto itself is a
    documented no-op that leaves the bytes and the name untouched (verified on
    this tree's NTFS host), so a diagnostic never mutates anything.

    Endpoints are probed in the order the operation touches them. Returns the
    declared `unknown` when neither reproduces the failure -- honest, and
    better than blaming an endpoint at random in a message whose only job is to
    tell the caller which path to look at.
    """
    for endpoint, path in (
        (_fileops.ENDPOINT_SOURCE, source),
        (_fileops.ENDPOINT_DESTINATION, destination),
    ):
        if not path.exists():
            continue
        try:
            os.replace(path, path)
        except OSError:
            return endpoint
    return _fileops.ENDPOINT_UNKNOWN


# The one platform Move's primitives exist on. Both the guard the executor
# reports through and the guard inside the primitive read this predicate, so
# there is one rule rather than two literals to keep level.
MOVE_PLATFORM = "win32"


def move_platform_supported() -> bool:
    """True when the host provides the native rename/replace Move relies on."""
    return sys.platform == MOVE_PLATFORM


def move_file(source: Path, destination: Path, *, replace: bool) -> None:
    """The native primitive: os.rename, or os.replace for an approved replace.

    Two calls and nothing else (BL-084/D6). There is deliberately no
    shutil.move, no copy-then-delete, no hardlink-and-unlink and no lock
    manager: each is a DIFFERENT operation -- non-atomic, with its own
    partial-failure states and its own cost -- and a Move that silently became
    one would be approved as a rename and executed as something else.

    `replace=False` uses os.rename, whose Windows no-clobber is the last line
    of the destination-absent guarantee: if a file appears between the check
    and this call, the rename fails rather than destroying it.

    Raises MoveReasonError with a declared token; every other OSError
    propagates, because a failure this function cannot name must not be
    reported as one it can.
    """
    if not move_platform_supported():
        raise MoveReasonError(
            _fileops.UNSUPPORTED_PLATFORM.name,
            "move is implemented on the native Windows primitives only",
            platform=sys.platform,
        )
    try:
        if replace:
            os.replace(source, destination)
        else:
            os.rename(source, destination)
    except FileExistsError:
        # Reachable only on the no-clobber path, and only by losing the race
        # the pre-checks narrowed: something arrived at the destination after
        # they ran. Nothing was overwritten.
        raise MoveReasonError(
            _fileops.DESTINATION_APPEARED.name,
            "a file appeared at the destination before the move ran",
        ) from None
    except PermissionError as e:
        endpoint = blocked_move_endpoint(source, destination)
        if _is_sharing_violation(e):
            raise MoveReasonError(
                _fileops.ENDPOINT_SHARING_VIOLATION.name,
                f"{endpoint} endpoint is held open by another process",
                endpoint=endpoint,
            ) from None
        raise MoveReasonError(
            _fileops.ENDPOINT_PERMISSION_DENIED.name,
            f"{endpoint} endpoint denied the move",
            endpoint=endpoint,
        ) from None
    except OSError as e:
        if _is_cross_device(e):
            raise MoveReasonError(
                _fileops.CROSS_DEVICE.name,
                "source and destination are on different volumes",
            ) from None
        raise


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
        total and ``returned_items`` is what was delivered; a ``reduction``
        entry_limit event records that they differ. The cap is applied to the combined, alphabetically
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
        events: List[_fileops.ReductionEvent] = []
        if returned_items < total_items:
            # D8: every entry is eligible (a listing excludes nothing), so a
            # total above the delivered count is the omission proof.
            events.append(_tool_event(
                _fileops.REASON_ENTRY_LIMIT, _fileops.UNIT_ENTRIES,
                limit=entry_cap, delivered=returned_items, available=total_items,
            ))
        return _with_reduction({
            "path": rel_path,
            "files": files,
            "directories": directories,
            "total_items": total_items,
            "returned_items": returned_items,
        }, events)
    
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

        # ONE read: content and file_sha256 below describe the same bytes by
        # construction. The historical `open(...).readlines()` payload is
        # reproduced exactly -- universal-newline decoding is what `snapshot.text`
        # already is, and readlines() splits on the same three terminators
        # split_lines does.
        snapshot = load_snapshot(abs_path)

        total_lines = snapshot.line_count
        content = snapshot.text

        # byte cap only; max_lines ignored
        events: List[_fileops.ReductionEvent] = []
        content = _byte_capped(content, limits, events)

        return FileOpResult(
            content=content,
            lines_returned=total_lines,
            total_lines=total_lines,
            file_sha256=snapshot.sha256,
            reduction=_fileops.reduction_body(events),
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

        events: List[_fileops.ReductionEvent] = []
        if len(selected_lines) < total_lines:
            events.append(_tool_event(
                _fileops.REASON_LINE_WINDOW, _fileops.UNIT_LINES,
                limit=effective_lines, delivered=len(selected_lines),
                available=total_lines,
            ))
        content = _byte_capped(content, limits, events)

        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            reduction=_fileops.reduction_body(events),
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

        events: List[_fileops.ReductionEvent] = []
        if len(selected_lines) < total_lines:
            events.append(_tool_event(
                _fileops.REASON_LINE_WINDOW, _fileops.UNIT_LINES,
                limit=effective_lines, delivered=len(selected_lines),
                available=total_lines,
            ))
        content = _byte_capped(content, limits, events)

        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            reduction=_fileops.reduction_body(events),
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
        
        # ONE read (see read_file). slice_text reproduces the historical
        # ''.join(readlines()[a:b]) payload byte-for-byte, terminators included.
        snapshot = load_snapshot(abs_path)

        total_lines = snapshot.line_count

        start_idx = start - 1
        end_idx = min(end, total_lines)

        requested_lines = end_idx - start_idx
        if limits.max_lines > 0:
            effective_lines = min(requested_lines, limits.max_lines)
            end_idx = start_idx + effective_lines

        selected_lines = snapshot.lines[start_idx:end_idx]
        content = snapshot.slice_text(start_idx, end_idx)

        # D10: a range reaching past EOF loses nothing -- the lines it names
        # that do not exist were never available. Only lines that exist inside
        # the requested window and were withheld by max_lines are a cut.
        available_end = min(end, total_lines)
        line_cut = end_idx < available_end

        events: List[_fileops.ReductionEvent] = []
        if line_cut:
            events.append(_tool_event(
                _fileops.REASON_LINE_WINDOW, _fileops.UNIT_LINES,
                limit=limits.max_lines, delivered=len(selected_lines),
                available=available_end - start_idx,
            ))
        content = _byte_capped(content, limits, events)

        return FileOpResult(
            content=content,
            lines_returned=len(selected_lines),
            total_lines=total_lines,
            file_sha256=snapshot.sha256,
            reduction=_fileops.reduction_body(events),
        )

    def write_file(self, resolved: ResolvedPath, content: str) -> dict:
        """Overwrite the file with content, BYTE-EXACTLY (creates parent dirs).

        BL-084 AP-1 M4. This used `Path.write_text`, whose default newline=None
        translates every "\\n" to os.linesep -- so on Windows every write turned
        LF content into CRLF, and an edit that had carefully preserved a file's
        own convention had it rewritten again on the way to disk. Encoding
        explicitly and writing bytes removes the translation layer entirely:
        what the caller composed is what lands.

        WO-1-A introduced a separate `write_file_exact` for the edit carrier
        while this method still translated; M4 makes that distinction moot, so
        the two collapsed back into one primitive rather than leaving two names
        for one behaviour.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(content.encode('utf-8'))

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

        Case policy (BL-128 D11), identical on every platform: ``query`` and
        each line compare casefolded, and ``file_pattern`` matches the
        casefolded path with ``PurePath.match`` forced case-sensitive -- so
        the host flavour contributes its separator/anchor rules but never its
        case rule. Returned paths and ``line_content`` keep the original casing.

        Count enrichment (additive): the internal search is capped
        at ``max_results + 1`` (N+1). A ``result_limit`` reduction event is
        recorded iff that probe match materialized (>=1 match beyond the
        returned set). ``total_matches`` is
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

        # Casefold, not lower(): 'ß' must meet 'SS' (parity with `find`).
        query_folded = query.casefold()
        pattern_folded = file_pattern.casefold()
        matches = []
        files_searched = 0
        files_skipped = 0
        # N+1: search one past the cap so the cut is an exact signal, not a
        # blind "we stopped scanning" flag. The (max_results+1)-th match, if it
        # exists, is dropped from the returned set and proves the cut.
        internal_limit = max_results + 1
        stop = False

        for dirpath, dirnames, filenames in os.walk(abs_path):
            if stop:
                break
            dirnames[:] = [
                d for d in dirnames if d not in _fileops.DEFAULT_EXCLUDED_DIRS
            ]

            for filename in sorted(filenames):
                if stop:
                    break

                file_path = Path(dirpath) / filename
                # Both operands casefolded, then matched case-sensitively: the
                # same `PurePath.match` (right-anchored, per component, so
                # 'src/*.py' still works) with no host case convention left in
                # it. `file_path` itself is untouched -- on-disk casing is kept.
                if file_pattern != "*" and not Path(
                    os.fspath(file_path).casefold()
                ).match(pattern_folded, case_sensitive=True):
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

                try:
                    with file_path.open('r', encoding='utf-8', errors='replace') as f:
                        lines = f.readlines()
                except (OSError, PermissionError):
                    files_skipped += 1
                    continue
                # Counted only once the content is in hand: a file that fails
                # to open is skipped, never also "searched".
                files_searched += 1

                for line_idx, line in enumerate(lines):
                    if query_folded in line.casefold():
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

        # Did the (max_results+1)-th match materialize?
        cut = len(matches) > max_results
        if cut:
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

        events: List[_fileops.ReductionEvent] = []
        if cut:
            # D8: the materialized (max_results+1)-th match is the proof. The
            # total stays unknown (cost-aware), so `available` is omitted.
            events.append(_tool_event(
                _fileops.REASON_RESULT_LIMIT, _fileops.UNIT_MATCHES,
                limit=max_results, delivered=len(matches),
            ))

        return _with_reduction({
            "path": rel_path,
            "query": query,
            "matches": matches,
            "match_count": len(matches),
            "files_searched": files_searched,
            "files_skipped": files_skipped,
            "total_matches": total_matches,
            "total_matches_known": total_matches_known,
        }, events)
    
    def directory_tree(
        self,
        resolved: ResolvedPath,
        max_depth: int = 3,
        max_entries: int = 1000,
        exclude_patterns: Optional[List[str]] = None,
    ) -> dict:
        """Build a recursive directory tree (max_depth, max_entries caps;
        default-excludes VCS/build dirs). Entry paths are relativized against
        resolved.client_root. Returns tree + entry_count, plus `reduction`
        when the entry or depth limit withheld eligible entries.

        The tree is BUILT breadth-first (every entry at one depth is recorded
        before any entry one level deeper) while the RESULT stays the same
        nested structure it always was. Depth-first spent the whole
        ``max_entries`` budget inside whichever subtree sorted first, so one fat
        directory could truncate the tree before its own siblings -- or the
        root's remaining files -- were ever recorded (BL-154). Level order
        spends the budget across the breadth, so a truncated tree is a complete
        shallow tree rather than one deep spike. Entries within a directory stay
        alphabetical, so the walk remains deterministic across machines.
        """
        if exclude_patterns is None:
            exclude_patterns = list(_fileops.DEFAULT_EXCLUDED_DIRS)
        
        abs_path = resolved.absolute
        rel_path = resolved.relative
        
        if not abs_path.exists():
            raise FileNotFoundError(f"Path not found: {rel_path}")
        
        if not abs_path.is_dir():
            raise NotADirectoryError(f"Not a directory: {rel_path}")
        
        entry_count = 0
        # The walk stops at the first eligible entry beyond the cap.
        capped = False
        client_root = resolved.client_root
        excluded = frozenset(exclude_patterns)
        events: List[_fileops.ReductionEvent] = []
        # D9: one proof is enough for the depth event, so probing stops at the
        # first boundary directory that evidences an eligible child.
        depth_cut = False

        # Nesting is decoupled from visit order: a directory node's "children"
        # list is attached to the node the moment the node is created, then
        # handed to the next level to fill. So the caller still receives the
        # nested tree while the walk itself proceeds level by level.
        # `frontier` holds (directory, the children list to fill, depth of that
        # directory's own entries).
        tree: list = []
        frontier: List[tuple] = [(abs_path, tree, 0)]

        while frontier and not capped:
            next_frontier: List[tuple] = []
            for dir_path, container, current_depth in frontier:
                if capped:
                    break

                try:
                    items = sorted(dir_path.iterdir())
                except PermissionError:
                    continue

                for item in items:
                    # Exclusions first: an excluded directory is not an entry the
                    # cap withheld, so it can never be the proof of a cut (D8).
                    if item.is_dir() and item.name in excluded:
                        continue

                    if entry_count >= max_entries:
                        # Another ELIGIBLE entry exists beyond the cap.
                        capped = True
                        events.append(_tool_event(
                            _fileops.REASON_ENTRY_LIMIT, _fileops.UNIT_ENTRIES,
                            limit=max_entries, delivered=entry_count,
                        ))
                        break

                    entry_count += 1
                    item_rel = str(item.relative_to(client_root)).replace("\\", "/")

                    if item.is_dir():
                        node = {
                            "name": item.name,
                            "path": item_rel,
                            "type": _TYPE_DIRECTORY,
                        }
                        if current_depth < max_depth:
                            # Empty now; the next level fills it in place. A
                            # directory the budget never reaches keeps the empty
                            # list -- the same shape depth-first produced when
                            # it recursed into an already-truncated walk.
                            children: list = []
                            node["children"] = children
                            next_frontier.append((item, children, current_depth + 1))
                        elif not depth_cut and _has_eligible_child(item, excluded):
                            # A boundary directory the walk does not open, with
                            # an eligible child evidenced by the probe. Empty or
                            # unreadable (None) is no depth event.
                            depth_cut = True
                            events.append(_tool_event(
                                _fileops.REASON_DEPTH_LIMIT, _fileops.UNIT_DEPTH,
                                limit=max_depth,
                            ))
                        container.append(node)
                    else:
                        try:
                            size = item.stat().st_size
                        except OSError:
                            size = None
                        container.append({
                            "name": item.name,
                            "path": item_rel,
                            "type": _TYPE_FILE,
                            "size": size,
                        })

            frontier = next_frontier

        return _with_reduction({
            "path": rel_path,
            "tree": tree,
            "entry_count": entry_count,
            "max_depth": max_depth,
            "max_entries": max_entries,
        }, events)
    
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
        exclusions are NOT folded -- they are exact names
        (``fileops.DEFAULT_EXCLUDED_DIRS``), not patterns.

        Deliberately NOT a content search and NOT ``os.walk``/``glob.glob``
        (those read the whole tree before any limit can fire). The walk is an
        iterative ``os.scandir`` BREADTH-FIRST walk that enforces every ceiling
        *inside* the loop:

        * Level order: every entry at one depth is examined before any entry one
          level deeper. A depth-first walk spends the whole budget on whichever
          subtree sorts first, so a single fat directory could starve a sibling
          -- or the search root's own files -- out of the result entirely
          (BL-154). Breadth-first spends the budget across the level, so the
          shallowest entries, which are also the likeliest answer, are the ones
          that survive a ceiling.
        * ``scanned_entries`` is incremented per directory entry and the walk
          hard-breaks at ``bounds.MAX_SCANNED_ENTRIES`` (read at call time so an
          env override / test monkeypatch applies) -> the I/O-explosion guard.
        * Entries within each directory are sorted by name before iteration, and
          directories within a level keep the order the previous level produced
          them in, so a truncated result is identical across machines (OS
          scandir order is not stable).
        * The walk is depth-bounded by ``bounds.MAX_DEPTH`` (root entries at
          depth 0; a child dir is enqueued only while ``depth < max_depth``).
        * Symlinked directories are never followed (``follow_symlinks=False``),
          so the walk can never escape the client jail; the root itself is
          boundary-resolved upstream (escape -> denied, never reaches here).

        Every ceiling that provably withheld an eligible entry is recorded as
        a ``reduction`` event, in the order the walk met it.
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
        exclude = frozenset(_fileops.DEFAULT_EXCLUDED_DIRS)
        matches: List[str] = []
        events: List[_fileops.ReductionEvent] = []
        state = {
            "scanned": 0,
            "hit_depth": False,
            "stop": False,
        }

        def _type_matches(is_dir: bool, is_file: bool) -> bool:
            if type_filter == _TYPE_FILE:
                return is_file
            if type_filter == _TYPE_DIRECTORY:
                return is_dir
            return is_dir or is_file  # _TYPE_ANY

        def _entries_sorted(dir_path: str) -> List[os.DirEntry]:
            """One directory's entries, alphabetical. Unreadable -> empty."""
            try:
                with os.scandir(dir_path) as it:
                    entries = list(it)
            except (PermissionError, OSError):
                return []
            entries.sort(key=lambda e: e.name)
            return entries

        # Breadth-first, level by level: `frontier` holds every directory whose
        # own entries sit at `depth`. The whole level is examined before any
        # directory that level discovered is opened, so a bounded budget is
        # spread across the breadth of the tree instead of being sunk into
        # whichever subtree happens to sort first. Determinism is unchanged:
        # entries within a directory stay alphabetical, and directories within a
        # level keep the order the previous level produced them in.
        frontier = [str(abs_path)]
        depth = 0
        while frontier and not state["stop"]:
            next_frontier: List[str] = []
            for dir_path in frontier:
                if state["stop"]:
                    break
                for entry in _entries_sorted(dir_path):
                    # Real type only; a symlink is neither (never followed).
                    is_dir = entry.is_dir(follow_symlinks=False)
                    is_file = entry.is_file(follow_symlinks=False)

                    if state["scanned"] >= max_scanned:
                        if is_dir and entry.name in exclude:
                            # Never walked anyway: not evidence of an omission.
                            continue
                        # D8: the walk stops with an eligible entry unexamined.
                        state["stop"] = True
                        events.append(_tool_event(
                            _fileops.REASON_SCAN_CEILING, _fileops.UNIT_ENTRIES,
                            limit=max_scanned, delivered=state["scanned"],
                        ))
                        break
                    state["scanned"] += 1

                    # VCS/build dirs: neither matched nor traversed (parity with
                    # search_content / directory_tree; also bounds the walk).
                    if is_dir and entry.name in exclude:
                        continue

                    # Case-insensitive by contract, and identically so on every
                    # platform: `fnmatchcase` on two casefolded operands, never
                    # `fnmatch` -- the latter delegates to the OS convention,
                    # which would make the same pattern mean different things on
                    # Windows and Linux. `entry.name` itself is untouched, so
                    # `matches` carries the real on-disk casing.
                    if _type_matches(is_dir, is_file) and fnmatchcase(
                        entry.name.casefold(), pattern.casefold()
                    ):
                        if len(matches) >= max_results:
                            # D8 N+1: this match is one past the cap, so the
                            # cap provably withheld a result. It is not kept.
                            state["stop"] = True
                            events.append(_tool_event(
                                _fileops.REASON_RESULT_LIMIT,
                                _fileops.UNIT_MATCHES,
                                limit=max_results, delivered=len(matches),
                            ))
                            break
                        rel = os.path.relpath(
                            entry.path, client_root
                        ).replace("\\", "/")
                        matches.append(rel)

                    if is_dir:
                        if depth < max_depth:
                            next_frontier.append(entry.path)
                        elif not state["hit_depth"] and _has_eligible_child(
                            entry.path, exclude, follow_symlinks=False
                        ):
                            # A real subdirectory we refused to descend into,
                            # with an eligible child evidenced by the probe
                            # (D9): the result is incomplete below max_depth.
                            # An empty or unreadable one is not.
                            state["hit_depth"] = True
                            events.append(_tool_event(
                                _fileops.REASON_DEPTH_LIMIT, _fileops.UNIT_DEPTH,
                                limit=max_depth,
                            ))

            frontier = next_frontier
            depth += 1

        return _with_reduction({
            "path": rel_path,
            "pattern": pattern,
            "type": type_filter,
            "matches": matches,
            "match_count": len(matches),
            "scanned_entries": state["scanned"],
        }, events)

    def append_file(self, resolved: ResolvedPath, content: str) -> dict:
        """Append content to an existing file (FileNotFoundError if absent).

        The caller text adopts the target's newline convention through the
        same classifier and LF-normalization the edit paths use. An LF target
        emits LF, a CRLF target emits CRLF once (a CRLF caller is not doubled
        into ``\\r\\r\\n``), and a MIXED target is refused with
        ``mixed_newlines`` before any write. A target with no terminator has
        no convention to adopt, so the caller bytes are written unchanged.
        ``bytes_written`` counts the caller UTF-8 bytes, not the bytes that
        landed after that translation.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"Cannot append to non-existent file: {rel_path}")

        raw = abs_path.read_bytes()
        try:
            decoded = raw.decode('utf-8')
        except UnicodeDecodeError:
            # The classifier is defined on decoded UTF-8. Bytes it cannot
            # decode stay on the historical verbatim append.
            emitted = content
        else:
            newline = detect_newline_convention(decoded)
            if newline == NEWLINE_MIXED:
                raise EditReasonError(
                    _fileops.MIXED_NEWLINES.name,
                    f"Cannot append to file with mixed line endings: {rel_path}",
                )
            if _LINE_TERMINATORS.search(decoded):
                emitted = _project_append_text(content, newline)
            else:
                emitted = content

        with abs_path.open('ab') as f:
            f.write(emitted.encode('utf-8'))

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

        snapshot = self._load_editable(abs_path, rel_path)

        # A mixed-convention target is refused outright: content_after is emitted
        # under ONE convention, so applying an edit here would rewrite every
        # terminator the file disagrees with itself about -- a whole-file
        # rewrite disguised as a search-and-replace.
        if snapshot.is_mixed:
            raise EditReasonError(
                _fileops.MIXED_NEWLINES.name,
                f"Cannot edit file with mixed line endings: {rel_path}",
            )

        original = snapshot.text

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

        # Diff on the LOGICAL (LF) view -- the same view old_text matched
        # against, so the diff a caller reads is the edit a caller wrote.
        # content_after is the file's OWN convention: it is destined for disk,
        # not for reading.
        diff = self._generate_diff(rel_path, original, content)

        return {
            "path": rel_path,
            "content_after": snapshot.render(content),
            "diff": diff,
            "edits_applied": len(edits),
            "source_sha256": snapshot.sha256,
        }

    def edit_range(
        self,
        resolved: ResolvedPath,
        start: int,
        end: int,
        replacement: str,
        base_sha256: str,
    ) -> dict:
        """Replace the inclusive 1-based line range [start, end] with `replacement`.

        Pure logic -- does NOT write to disk; returns content_after + a unified
        diff, exactly as edit_file does, so both edit shapes have one downstream.

        Stale-safe by construction: `base_sha256` must be the 64-lowercase-hex
        sha of the bytes the caller last observed (a read_file / read_range
        `file_sha256`, or a prior edit's `source_sha256`). It is checked against
        THIS call's snapshot before anything else, so a caller can never replace
        lines it has not seen.

        Pure replacement, never insertion: `start` and `end` must both address
        existing lines, so there is no `end = line_count + 1` append spelling and
        no zero-width insert. A caller that wants to append uses access_append.
        `replacement` is split on its own line terminators, so a multi-line
        replacement expands the range and an empty one deletes it.

        Raises EditReasonError (stale_base / invalid_range / mixed_newlines),
        plus the same FileNotFoundError / ValueError family edit_file raises.
        """
        abs_path = resolved.absolute
        rel_path = resolved.relative

        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {rel_path}")

        if not abs_path.is_file():
            raise ValueError(f"Not a file: {rel_path}")

        snapshot = self._load_editable(abs_path, rel_path)

        # Order is deliberate. IDENTITY first: until the caller has proven it is
        # looking at these bytes, nothing else it says about them means anything
        # -- and line_count must not leak out of invalid_range for a file the
        # caller holds a stale view of.
        if not is_sha256_hex(base_sha256) or base_sha256 != snapshot.sha256:
            raise EditReasonError(
                _fileops.STALE_BASE.name,
                f"base_sha256 does not match the current contents of {rel_path}; "
                "re-read the file and retry with the sha it reports",
            )

        # Then the FILE: a mixed-convention target is refused outright, like a
        # binary one, rather than rewritten under a guessed convention.
        if snapshot.is_mixed:
            raise EditReasonError(
                _fileops.MIXED_NEWLINES.name,
                f"Cannot edit file with mixed line endings: {rel_path}",
            )

        # Then the ARGUMENTS, against a file the caller demonstrably holds.
        line_count = snapshot.line_count
        if line_count == 0 or start < 1 or end < start or end > line_count:
            raise EditReasonError(
                _fileops.INVALID_RANGE.name,
                f"Invalid line range {start}-{end} for {rel_path} "
                f"({line_count} line(s))",
                line_count=line_count,
            )

        original = snapshot.text
        new_lines = split_lines(replacement)
        content_lines = (
            snapshot.lines[:start - 1] + new_lines + snapshot.lines[end:]
        )
        content = render_lines(content_lines, NEWLINE_LF, snapshot.ends_with_newline)

        diff = self._generate_diff(rel_path, original, content)

        return {
            "path": rel_path,
            "content_after": snapshot.render(content),
            "diff": diff,
            "lines_replaced": end - start + 1,
            "source_sha256": snapshot.sha256,
        }

    def _load_editable(self, abs_path: Path, rel_path: str) -> FileSnapshot:
        """Size-guard, then load the one snapshot both edit paths work from.

        The stat check runs BEFORE the read so an oversized target is refused
        without pulling it into memory; the binary sniff runs AFTER, off the
        bytes already in hand, so it costs no extra read (the pre-BL-084
        `_is_binary` opened the file a third time).
        """
        file_size = abs_path.stat().st_size
        if file_size > self.EDIT_MAX_FILE_SIZE:
            raise ValueError(
                f"File too large for edit: {file_size} bytes "
                f"(limit {self.EDIT_MAX_FILE_SIZE} bytes): {rel_path}"
            )

        snapshot = load_snapshot(abs_path)

        if snapshot.has_null_byte:
            raise ValueError(f"Cannot edit binary file: {rel_path}")

        return snapshot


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
        """SHA256 of the file's raw bytes as bare 64 lowercase hex.

        BL-084 AP-1 WO-1-B (M0). This previously returned "sha256:<hex>" while
        `load_snapshot` returned bare hex -- the SAME digest over the SAME raw
        bytes in two spellings. Proven equal (test_m0_hash_basis), then unified
        here on the bare form, because the pending and auto paths now share one
        drift check and a shared check cannot take two spellings of its operand.

        Streams in chunks rather than reading whole: this is the incremental
        re-hash of a target that may be large, not a content load. Callers that
        need the text as well as the identity use `load_snapshot`, which reads
        once and derives both.
        """
        sha256 = hashlib.sha256()
        with abs_path.open('rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return sha256.hexdigest()
