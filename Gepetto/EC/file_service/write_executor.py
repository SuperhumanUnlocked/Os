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
#   Executes write/append/edit/delete via one content-agnostic core
#   (_execute_core: resolve -> target pre-hash -> mutate) plus two thin
#   adapters: execute_from_event (pending; reads the payload temp-file) and
#   execute_from_content (auto; content already in memory, no pre-hash).
#   Workspace-stateless: resolves against the request-time per-client root.
# DocID: "d5e6f7a8b901234567890abcdef12345"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.EC.FileService.PathResolver"
# DependsOn: []
# ---

"""
Write Executor - Approved Operation Execution

One execution path for write/append/edit/delete, reached through two adapters:

  execute_from_event(event)     pending path. Reads content from the absolute
                                payload temp-file (the Hub owns the payload
                                dir), carries target_pre_hash from the event.
                                The payload-hash was already verified by the
                                Hub; this adapter never sees a PendingRecord.
  execute_from_content(...)     auto-approve path. Content already in memory,
                                no temp-file, target_pre_hash=None.

Both delegate to _execute_core, which runs resolve -> target pre-hash ->
mutate and classifies failures with a typed reason_code (consumed as fields
by the router) plus failure_class (consumed by the Hub). Stateless: the
constructor takes only file_ops; the target is resolved via PathResolver
against current_client_root.
"""

from pathlib import Path
from typing import Dict, Optional

from Gepetto.EC.file_service.file_ops import (
    FileOperations,
    PathValidationError,
)
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    resolve as resolve_path,
)


class WriteExecutor:
    """
    Executes approved write/append/edit/delete operations.

    Verification split: the Hub verifies what it holds (payload integrity);
    this executor verifies what it touches (target pre-hash) and mutates.
    """

    def __init__(self, file_ops: FileOperations):
        """Stateless: takes only a FileOperations instance."""
        self.file_ops = file_ops

    # ------------------------------------------------------------------
    # Adapters (one per caller world)
    # ------------------------------------------------------------------

    def execute_from_event(self, event: Dict) -> Dict:
        """Pending path: build core inputs from a Hub-built created-event.

        Reads the payload from the absolute temp-file into memory (the Hub
        owns the payload dir), then delegates to _execute_core. The payload
        hash was already verified by the Hub; this adapter does not re-check
        it. The event is built by ConfirmationHub._record_to_executor_event;
        this adapter never sees a PendingRecord.

        event keys: action, path, current_client_root, payload_file
        (absolute; None for delete), target_pre_hash (optional).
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
            content = Path(payload_file).read_text(encoding="utf-8")

        return self._execute_core(
            action=action,
            path=path,
            current_client_root=current_client_root,
            content=content,
            target_pre_hash=target_pre_hash,
        )

    def execute_from_content(
        self,
        action: str,
        path: str,
        current_client_root: Optional[str],
        content: Optional[str],
    ) -> Dict:
        """Auto-approve path: content already in memory, no payload temp-file.

        target_pre_hash is None: auto-approved writes execute synchronously
        right after the access decision, so there is no approval/queue window
        and thus no target-drift to guard against. If this path ever becomes
        async/queued/retried, the caller MUST supply a target_pre_hash.
        """
        return self._execute_core(
            action=action,
            path=path,
            current_client_root=current_client_root,
            content=content,
            target_pre_hash=None,
        )

    # ------------------------------------------------------------------
    # Shared execution core
    # ------------------------------------------------------------------

    def _execute_core(
        self,
        action: str,
        path: str,
        current_client_root: Optional[str],
        content: Optional[str],
        target_pre_hash: Optional[str],
    ) -> Dict:
        """Single execution path: P0 resolve -> P1 target pre-hash -> P2 mutate.

        Content-agnostic: callers supply content already in memory (None for
        delete). Returns the classified result shape:

          success (write/append/edit): {"status":"success", "path",
                                        "bytes_written"}
          success (delete):            {"status":"success","action":"delete",
                                        "path", "bytes_deleted"}
          error:                       {"status":"error",
                                        "failure_class":"integrity"|"domain",
                                        "reason_code": <typed>, "error",
                                        "details"?}

        reason_code (path_validation / file_not_found / is_directory /
        operation_failed) is the typed discriminator the router maps to its
        _R_* vocabulary; failure_class is what the Hub maps to failed/<class>.
        """
        # P0: resolve the target against the validated current per-client root.
        resolved = resolve_path(current_client_root, path)
        if isinstance(resolved, PathResolutionError):
            return {
                "status": "error",
                "failure_class": "domain",
                "reason_code": "path_validation",
                "error": f"Path validation failed: {resolved.detail}",
                "details": {"path": path},
            }

        # P1: target pre-hash. None -> skip (auto path has no drift window).
        #   target absent at exec -> proceed (race tolerated, recorded);
        #   mismatch -> integrity failure BEFORE any mutation.
        # OSError/PermissionError on the hash read propagate.
        if target_pre_hash:
            abs_target = resolved.absolute
            if abs_target.exists():
                actual = self.file_ops.calculate_file_hash(abs_target)
                if actual != target_pre_hash:
                    return {
                        "status": "error",
                        "failure_class": "integrity",
                        "reason_code": "operation_failed",
                        "error": "Target file changed since request (retry with new request)",
                        "details": {
                            "expected": target_pre_hash,
                            "actual": actual,
                            "path": str(abs_target),
                        },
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
            elif action == "edit":
                # Hub/router materialize content_after; edit is mechanically an
                # overwrite with the post-edit text. Single mapping point.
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
