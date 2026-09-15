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
#   expected_sha256 drift guard. Workspace-stateless: resolves against the
#   request-time per-client root.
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

from pathlib import Path
from typing import Dict, Optional

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.file_service.file_ops import (
    FileOperations,
    PathValidationError,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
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


class WriteExecutor:
    """
    Executes approved write/append/edit/delete operations.

    Verification split: the Hub verifies what it holds (payload integrity);
    this executor verifies what it touches (the target's current bytes) and
    mutates.
    """

    def __init__(self, file_ops: FileOperations):
        self.file_ops = file_ops

    def execute_from_event(self, event: Dict) -> Dict:
        """Pending path: build core inputs from a Hub-built created-event.

        Reads the payload from the absolute temp-file into memory (the Hub
        owns the payload dir), then delegates to _execute_core. The payload
        hash was already verified by the Hub; this adapter does not re-check
        it. The event is built by ConfirmationHub._record_to_executor_event;
        this adapter never sees a PendingRecord.

        event keys: action, path, current_client_root, payload_file
        (absolute; None for delete), target_pre_hash (optional).

        `target_pre_hash` is handed straight to the shared `expected_sha256`
        guard (BL-084 AP-1 M3): since M0 unified the spelling, approval and
        auto-execute run the SAME drift check on the same kind of token, and
        the pending path no longer has a private one to drift from.
        """
        action = event["action"]
        path = event["path"]
        current_client_root = event.get("current_client_root")
        target_pre_hash = event.get("target_pre_hash")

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
                return {
                    "status": "error",
                    "failure_class": "integrity",
                    "reason_code": STALE_BASE_REASON,
                    "error": (
                        "Target file changed after this write was prepared; "
                        "re-read the file and rebuild the call"
                    ),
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
                self.file_ops.append_file(resolved, content)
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
