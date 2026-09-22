# ---
# Header_Standard: "V1.4"
# Title: "Write Executor - Approved Operation Execution"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.WriteExecutor"
# FilePath: "Gepetto/EC/file_service/write_executor.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Executes write/append/edit/edit_range/delete via one content-agnostic
#   core (_execute_core: resolve -> drift guard -> mutate) plus two thin
#   adapters: execute_from_event (pending; reads the payload bytes) and
#   execute_from_content (auto; content already in memory). Both run the SAME
#   expected_sha256 drift guard. execute_move is the two-endpoint sibling: its
#   drift guard is a pair of fingerprints rather than a content hash, and it
#   mutates through the native rename/replace primitives. Workspace-stateless:
#   resolves against the request-time per-client root.
# DocID: "d5e6f7a8b901234567890abcdef12345"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.EC.FileService.PathResolver"
# DependsOn: []
# ---

"""Write Executor - Approved Operation Execution.

One path (_execute_core: resolve -> drift guard -> mutate) for
write/append/edit/edit_range/delete, via two adapters: execute_from_event
(pending; reads the payload bytes) and execute_from_content (auto; in-memory).
execute_move is the two-endpoint sibling and keeps the same shape -- re-resolve,
drift guard, mutate -- with a pair of endpoint fingerprints as the guard and
the native rename/replace as the mutation.
Failures carry a typed reason_code (router consumes as fields) plus
failure_class (Hub maps to failed/<class>). Stateless: target resolved via
PathResolver against current_client_root.

ONE drift guard, one carrier (BL-084 AP-1 M3):

  expected_sha256   bare 64 lowercase hex over the target's raw bytes,
                    compared via file_ops.calculate_file_hash. The pending
                    path passes its recorded target_pre_hash into it; the auto
                    path passes the sha of the snapshot the content was
                    materialized from. Refusals withhold the current sha.

WO-1-A had two guards here, one per path, in two hash spellings. M0 proved
them the same digest over the same raw bytes, so WO-1-B unified the spelling
and collapsed them: a drift guard with two implementations is a guard with two
behaviours to keep in step.
"""

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.file_service.file_ops import (
    MOVE_CASE_ONLY,
    MOVE_SAME_OBJECT,
    EditReasonError,
    FileOperations,
    MoveFingerprint,
    MovePlan,
    MoveReasonError,
    PathValidationError,
    classify_move_pair,
    execution_destination,
    move_file,
    move_platform_supported,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    resolve_move_endpoint,
)
from Gepetto.EC.file_service.path_resolver import (
    resolve as resolve_path,
)

# Exact technical marker (never reworded/localized): projected verbatim through
# the free-text `reason` field so the pending/MCP surface can tell a target-gone
# integrity failure from a hash mismatch.
TARGET_GONE_REASON_PREFIX = "target_gone:"

# The snapshot-drift reason_code, bound by identity to the contract declaration
# so the executor and file_ops' edit_range answer a stale base with the SAME
# token (BL-084 AP-1 M6). Registered in tool_failure_contract._ISSUE_TAXONOMY.
STALE_BASE_REASON = _fileops.STALE_BASE.name

# Move refusals that mean "what was authorized is not what is on disk now".
# They are INTEGRITY, not domain, for the same reason stale_base is: a refused
# drifted operation is a correct refusal, not a failed one, and a consumer that
# budgets retries has to be able to tell those apart.
_MOVE_INTEGRITY_REASONS: frozenset[str] = frozenset({
    _fileops.SOURCE_CHANGED.name,
    _fileops.DESTINATION_CHANGED.name,
    _fileops.DESTINATION_APPEARED.name,
})


def _move_failure(reason: str, error: str, **details: object) -> Dict:
    """One typed Move failure, classed by what kind of refusal it is."""
    failure_class = (
        "integrity" if reason in _MOVE_INTEGRITY_REASONS else "domain"
    )
    return {
        "status": "error",
        "action": "move",
        "failure_class": failure_class,
        "reason_code": reason,
        "reason": reason,
        "error": error,
        "details": dict(details),
    }


def _fingerprint_from_event(raw) -> Optional[MoveFingerprint]:
    """One endpoint's stored (dev, ino, size, mtime_ns), or None if absent."""
    if raw is None:
        return None
    dev, ino, size, mtime_ns = raw
    return MoveFingerprint(
        dev=str(dev), ino=str(ino), size=int(size), mtime_ns=int(mtime_ns)
    )


def _approved_move_state(event: Dict) -> "ApprovedMoveState":
    """Rebuild what the operator approved from the Hub's event dict."""
    source = _fingerprint_from_event(event.get("source_fingerprint"))
    if source is None:
        raise ValueError("move event carries no source fingerprint")
    return ApprovedMoveState(
        source_fingerprint=source,
        destination_was_present=bool(event.get("destination_was_present")),
        destination_fingerprint=_fingerprint_from_event(
            event.get("destination_fingerprint")
        ),
    )


@dataclass(frozen=True, slots=True)
class ApprovedMoveState:
    """The three facts a Move is re-validated against, and nothing else.

    `MovePlan` carries these plus a record of what was observed when the Move
    was authorized (both absolute paths, the relatives, the case-only verdict).
    `execute_move` re-derives every one of those from the live filesystem, so
    they are provenance, not input -- these three are the whole input.

    Naming that explicitly is what lets the pending path reconstruct an
    approval from a stored row without inventing the descriptive fields. A
    row holds the facts an operator approved; fabricating a path or a
    classification to fill a fuller shape would put values in a record that
    nothing ever observed.
    """

    source_fingerprint: MoveFingerprint
    destination_was_present: bool
    destination_fingerprint: Optional[MoveFingerprint]


def _relative_with_leaf(resolved_relative: str, leaf: str) -> str:
    """The canonical relative path with its last component replaced.

    The resolved relative carries the casing already on disk, which is the one
    thing a case-only rename changes; the reported destination has to be what
    the move actually produced.
    """
    parent = resolved_relative.rsplit("/", 1)[0] if "/" in resolved_relative else ""
    return f"{parent}/{leaf}" if parent else leaf


class WriteExecutor:
    """
    Executes approved write/append/edit/delete operations.

    Verification split: the Hub verifies what it holds (payload integrity);
    this executor verifies what it touches (the target's current bytes) and
    mutates.
    """

    def __init__(self, file_ops: FileOperations):
        self.file_ops = file_ops

    def execute_move(
        self,
        source_path: str,
        destination_path: str,
        current_client_root: Optional[str],
        plan: "MovePlan | ApprovedMoveState",
        dry_run: bool = False,
    ) -> Dict:
        """Re-check an authorized Move against the live filesystem, then do it.

        The Move counterpart of _execute_core, and it re-establishes EVERYTHING
        rather than trusting `plan` (BL-084/D6). `plan` records what was
        observed when the Move was authorized -- possibly long before an
        operator approved it -- so here it is a set of expectations to test, not
        state to act on. Workspace containment, both leaves' link status, the
        source/destination relation, both fingerprints and the destination's
        presence are all re-derived; only the residual verify->mutate window
        remains, which BL-084/D6 accepts explicitly and the native primitive
        makes as small as it can be.

        `dry_run` runs every check above and stops before the primitive, so a
        preview answers with the same verdict the real call would.

        `plan` may be the full MovePlan the gate produced (AUTO, executing
        immediately) or the `ApprovedMoveState` reconstructed from a stored
        pending row (PENDING, executing after approval). Only the three
        approval facts are read, so the two are the same input by
        construction -- an approved Move is checked exactly as an
        auto-approved one is.
        """
        # First, and before any filesystem work: a host without the native
        # primitives cannot perform this operation whatever the endpoints look
        # like, and must not report a filesystem verdict it could never act on.
        if not move_platform_supported():
            return _move_failure(
                _fileops.UNSUPPORTED_PLATFORM.name,
                "move is implemented on the native Windows primitives only",
                platform=sys.platform,
            )

        resolved_source = resolve_move_endpoint(current_client_root, source_path)
        if isinstance(resolved_source, PathResolutionError):
            return self._move_resolution_failure(
                resolved_source, _fileops.ENDPOINT_SOURCE
            )
        resolved_destination = resolve_move_endpoint(
            current_client_root, destination_path
        )
        if isinstance(resolved_destination, PathResolutionError):
            return self._move_resolution_failure(
                resolved_destination, _fileops.ENDPOINT_DESTINATION
            )

        requested_leaf = Path(destination_path).name
        source_abs = resolved_source.absolute
        destination_abs = execution_destination(
            resolved_destination.absolute, requested_leaf
        )

        # Re-classified here, never carried: a hardlink created between
        # authorization and now would make this the same object, and a plan
        # that said otherwise would be describing a filesystem that has moved
        # on.
        relation = classify_move_pair(source_abs, destination_abs)
        if relation == MOVE_SAME_OBJECT:
            return _move_failure(
                _fileops.SOURCE_IS_DESTINATION.name,
                "source and destination are the same file",
            )
        case_only = relation == MOVE_CASE_ONLY

        if not source_abs.exists():
            return _move_failure(
                _fileops.SOURCE_CHANGED.name,
                "the source no longer exists",
            )
        try:
            if MoveFingerprint.of(source_abs) != plan.source_fingerprint:
                return _move_failure(
                    _fileops.SOURCE_CHANGED.name,
                    "the source is not the file this move was prepared for",
                )
        except OSError as e:
            return _move_failure(
                _fileops.SOURCE_CHANGED.name,
                f"the source could not be re-examined: {e}",
            )

        if not destination_abs.parent.is_dir():
            return _move_failure(
                _fileops.DESTINATION_PARENT_MISSING.name,
                "destination parent directory does not exist",
            )

        # A case-only rename's destination IS the source, so it is never an
        # independent object here either -- the same rule plan_move applied.
        destination_present = False if case_only else destination_abs.exists()

        if not plan.destination_was_present and destination_present:
            return _move_failure(
                _fileops.DESTINATION_APPEARED.name,
                "a file appeared at the destination after this move was prepared",
            )
        if plan.destination_was_present:
            if not destination_present:
                # An approved REPLACE whose target is gone would become an
                # unapproved create.
                return _move_failure(
                    _fileops.DESTINATION_CHANGED.name,
                    "the destination approved for replacement no longer exists",
                )
            try:
                if MoveFingerprint.of(destination_abs) != plan.destination_fingerprint:
                    return _move_failure(
                        _fileops.DESTINATION_CHANGED.name,
                        "the destination is not the file approved for replacement",
                    )
            except OSError as e:
                return _move_failure(
                    _fileops.DESTINATION_CHANGED.name,
                    f"the destination could not be re-examined: {e}",
                )

        destination_relative = _relative_with_leaf(
            resolved_destination.relative, requested_leaf
        )
        result = {
            "status": "success",
            "action": "move",
            "source": resolved_source.relative,
            "destination": destination_relative,
            "replaced": destination_present,
            "case_only": case_only,
        }
        if dry_run:
            # Checks only. Every refusal above has already had its chance, so
            # this says exactly what the real call would do.
            return {**result, "dry_run": True}

        try:
            move_file(source_abs, destination_abs, replace=destination_present)
        except MoveReasonError as refusal:
            return _move_failure(
                refusal.reason, str(refusal), **refusal.details
            )
        except OSError as e:
            return {
                "status": "error",
                "action": "move",
                "failure_class": "domain",
                "reason_code": "operation_failed",
                "error": str(e),
            }
        return result

    def _move_resolution_failure(
        self, error: PathResolutionError, endpoint: str
    ) -> Dict:
        """A Move endpoint that no longer resolves inside the workspace.

        `symlink_endpoint` keeps its own token -- a leaf that became a link is a
        different refusal from a path that left the workspace, and collapsing
        them would tell the caller to fix the wrong thing.
        """
        if error.code == "symlink_endpoint":
            return _move_failure(
                _fileops.SYMLINK_ENDPOINT.name,
                f"{endpoint} endpoint leaf is a symlink or junction",
                endpoint=endpoint,
            )
        return {
            "status": "error",
            "action": "move",
            "failure_class": "domain",
            "reason_code": "path_validation",
            "error": f"Path validation failed: {error.detail}",
            "details": {"endpoint": endpoint},
        }

    def execute_from_event(self, event: Dict) -> Dict:
        """Pending path: build core inputs from a Hub-built created-event.

        Reads the payload from the absolute temp-file into memory (the Hub
        owns the payload dir), then delegates to _execute_core. The payload
        hash was already verified by the Hub; this adapter does not re-check
        it. The event is built by ConfirmationHub._record_to_executor_event;
        this adapter never sees a PendingRecord.

        event keys: action, path, current_client_root, payload_file
        (absolute; None for delete), target_pre_hash (optional). A Move
        instead carries destination_path plus the two endpoint fingerprints
        and is routed to execute_move.

        `target_pre_hash` is handed straight to the shared `expected_sha256`
        guard (BL-084 AP-1 M3): since M0 unified the spelling, approval and
        auto-execute run the SAME drift check on the same kind of token, and
        the pending path no longer has a private one to drift from.
        """
        action = event["action"]
        path = event["path"]
        current_client_root = event.get("current_client_root")
        target_pre_hash = event.get("target_pre_hash")

        if action == "move":
            # A Move stages no payload, so there is nothing to read back and
            # nothing to hash -- the record carries the two endpoints and the
            # fingerprints they were authorized against, and execute_move
            # re-establishes all of it. Dispatched here for the same reason
            # delete is: the action word already distinguishes them, and the
            # Hub calls ONE method whatever it approved.
            return self.execute_move(
                source_path=path,
                destination_path=event["destination_path"],
                current_client_root=current_client_root,
                plan=_approved_move_state(event),
            )

        if action == "delete":
            content: Optional[str] = None
        else:
            payload_file = event.get("payload_file")
            if payload_file is None:
                return {
                    "status": "error",
                    "failure_class": "domain",
                    "reason_code": "operation_failed",
                    "error": f"Action '{action}' requires payload but payload_file is None",
                }
            # payload_file arrives absolute (the Hub owns the payload dir).
            #
            # read_bytes + explicit decode, never read_text (BL-084 AP-1 M3):
            # read_text applies universal-newline translation, so a CRLF payload
            # the Hub stored came back with its terminators rewritten to LF and
            # the approved write did not reproduce the bytes the edit had
            # materialized. The Hub now stores bytes; this reads them back.
            content = Path(payload_file).read_bytes().decode("utf-8")

        return self.execute_from_content(
            action=action,
            path=path,
            current_client_root=current_client_root,
            content=content,
            expected_sha256=target_pre_hash,
        )

    def execute_from_content(
        self,
        action: str,
        path: str,
        current_client_root: Optional[str],
        content: Optional[str],
        expected_sha256: Optional[str] = None,
    ) -> Dict:
        """Auto-approve path: content already in memory, no payload temp-file.

`expected_sha256` (optional, default None) is the 64 lowercase hex sha
        of the raw bytes the content was derived FROM. When supplied, the
        target's raw bytes are re-hashed immediately before the write and the
        operation is refused on any difference, so the window between
        materializing content_after and writing it is closed rather than merely
        narrow. Since M0 unified the hash spelling, a recorded target_pre_hash
        is the same kind of token and the pending adapter passes it straight in.

        Omitted, behaviour is exactly what it was: a caller with no drift window
        to guard passes nothing and no hash is read.
        """
        return self._execute_core(
            action=action,
            path=path,
            current_client_root=current_client_root,
            content=content,
            expected_sha256=expected_sha256,
        )

    def _execute_core(
        self,
        action: str,
        path: str,
        current_client_root: Optional[str],
        content: Optional[str],
        expected_sha256: Optional[str] = None,
    ) -> Dict:
        """Single execution path: P0 resolve -> P1 drift guard -> P2 mutate.

        Content-agnostic: callers supply content already in memory (None for
        delete). Returns the classified result shape (success, or a typed
        error).

        reason_code (path_validation / file_not_found / is_directory /
        operation_failed) is the typed discriminator the router maps to its
        _R_* vocabulary; failure_class is what the Hub maps to failed/<class>.
        """
        resolved = resolve_path(current_client_root, path)
        if isinstance(resolved, PathResolutionError):
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "path_validation",
                "error": f"Path validation failed: {resolved.detail}",
                "details": {"path": path},
            }

        # P1: target drift guard -- ONE check, both paths (BL-084 AP-1 M3).
        #
        # Until WO-1-B there were two: the pending path compared a
        # "sha256:<hex>" target_pre_hash via calculate_file_hash, and the auto
        # path compared a bare-hex expected_sha256 via load_snapshot. M0 proved
        # those are the same digest over the same raw bytes in two spellings, so
        # the spellings were unified (calculate_file_hash now returns bare hex)
        # and the two branches collapsed into this one. A drift guard that runs
        # two implementations is a guard with two behaviours to keep in step;
        # approval and auto-execute now demonstrably run the same one.
        #
        # None -> skip: a caller with no drift window to guard passes nothing.
        #   target absent -> target_gone. A pre-hash asserts a known prior
        #     state, so an absent target is drift, not a create opportunity:
        #     fail before any mutate so no stale content is (re)written.
        #   mismatch -> stale_base.
        # Both stay in the INTEGRITY family and NEITHER is operation_failed: a
        # drifted target is not a failed operation, it is an operation that was
        # correctly refused, and one token for both would file drift under the
        # same word as a disk error.
        #
        # The mismatch payload carries NO current sha -- the rule
        # contracts.domains.fileops.STALE_BASE declares. Handing back the value
        # the check exists to demand would let a caller satisfy it by echo
        # instead of by re-reading, which is exactly the stale write this guard
        # exists to stop.
        #
        # OSError/PermissionError on the hash read propagate.
        if expected_sha256:
            abs_target = resolved.absolute
            if not abs_target.exists():
                target_gone_reason = (
                    TARGET_GONE_REASON_PREFIX
                    + " target existed at materialization time,"
                    " absent at execution"
                )
                return {
                    "status": "error",
                    "failure_class": "integrity",
                    "reason_code": "target_gone",
                    "reason": target_gone_reason,
                    "error": target_gone_reason,
                    "details": {"path": str(abs_target)},
                }
            # calculate_file_hash, not load_snapshot: this is an identity check
            # on raw bytes, so it must not decode. A target that drifted into
            # non-UTF-8 has still drifted, and must be reported as drift rather
            # than raise out of the guard.
            if self.file_ops.calculate_file_hash(abs_target) != expected_sha256:
                # Same key set as its target_gone sibling above: `reason` AND
                # `error`, one string in both. Both are drift refusals from the
                # same guard, and a consumer that reads one field must not get a
                # populated payload from one branch and a hole from the other --
                # the hub's `reason or error` fallback made the omission
                # invisible rather than harmless (BL-154 M4).
                stale_base_reason = (
                    "Target file changed after this write was prepared; "
                    "re-read the file and rebuild the call"
                )
                return {
                    "status": "error",
                    "failure_class": "integrity",
                    "reason_code": STALE_BASE_REASON,
                    "reason": stale_base_reason,
                    "error": stale_base_reason,
                    "details": {"path": str(abs_target)},
                }

        # P2: mutate. Known file_ops exceptions map to typed reason_codes so
        # both adapters' callers (router, hub) consume fields, not strings.
        try:
            if action == "delete":
                try:
                    result = self.file_ops.delete_file(resolved)
                except FileNotFoundError:
                    return {
                        "status": "error",
                        "failure_class": "domain",
                        "reason_code": "file_not_found",
                        "error": f"File no longer exists: {path}",
                    }
                except IsADirectoryError:
                    return {
                        "status": "error",
                        "failure_class": "domain",
                        "reason_code": "is_directory",
                        "error": f"Not a file: {path}",
                    }
                return {
                    "status": "success",
                    "action": "delete",
                    "path": resolved.relative,
                    "bytes_deleted": result["bytes_deleted"],
                }

            # WRITE/APPEND/EDIT require content (defensive guard; the event
            # adapter already rejects a missing payload_file).
            if content is None:
                return {
                    "status": "error",
                    "failure_class": "domain",
                    "reason_code": "operation_failed",
                    "error": f"Action '{action}' requires content but none was supplied",
                }

            if action == "write":
                self.file_ops.write_file(resolved, content)
            elif action == "append":
                try:
                    self.file_ops.append_file(resolved, content)
                except EditReasonError as exc:
                    # The generic handler below would flatten this into
                    # operation_failed/domain. mixed_newlines stays the
                    # token the edit paths already answer with.
                    if exc.reason != _fileops.MIXED_NEWLINES.name:
                        raise
                    refusal = str(exc)
                    return {
                        "status": "error",
                        "failure_class": exc.reason,
                        "reason_code": exc.reason,
                        "reason": refusal,
                        "error": refusal,
                    }
            elif action in ("edit", "edit_range"):
                # Hub/router materialize content_after; both edit shapes are
                # mechanically an overwrite with the post-edit text. Single
                # mapping point. write_file is byte-exact since M4, so the
                # target's own newline convention -- which the edit paths went
                # to the trouble of preserving -- survives the write.
                self.file_ops.write_file(resolved, content)
            else:
                return {
                    "status": "error",
                    "failure_class": "domain",
                    "reason_code": "operation_failed",
                    "error": f"Unknown action: {action}",
                }

            return {
                "status": "success",
                "path": resolved.relative,
                "bytes_written": len(content.encode("utf-8")),
            }

        except PathValidationError:
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "path_validation",
                "error": "Path validation failed",
            }
        except FileNotFoundError:
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "file_not_found",
                "error": f"File not found: {path}",
            }
        except IsADirectoryError:
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "is_directory",
                "error": f"Not a file: {path}",
            }
        except Exception as e:
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "operation_failed",
                "error": str(e),
            }
