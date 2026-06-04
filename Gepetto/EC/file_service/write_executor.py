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
#   Executes approved write/append/edit/delete operations. Workspace-
#   stateless: resolves the target against the request-time per-client root
#   carried in the event, verifies target pre-hash, then mutates. Holds no
#   workspace_root and no payload base (payload_file arrives absolute).
# DocID: "d5e6f7a8b901234567890abcdef12345"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.FileOps"
#   - "Gepetto.EC.FileService.PathResolver"
# DependsOn: []
# ---

"""
Write Executor - Approved Operation Execution

Executes write/append/edit/delete operations after approval. Pipeline
(BL-060 AP-4b): resolve -> verify target pre-hash -> mutate. The target
pre-hash check moved here from ConfirmationHub so it sits adjacent to the
mutation (closing the former Hub-step-4 -> executor TOCTOU window); the
payload-hash check stays in the Hub (it owns the payload).

Stateless: the constructor takes only file_ops. The target path is resolved
via PathResolver against `current_client_root` from the event (the
request-time per-client root the Hub drift-gate just confirmed); the payload
file arrives as an absolute path in the event.
"""

from pathlib import Path
from typing import Dict

from Gepetto.EC.file_service.file_ops import FileOperations
from Gepetto.EC.file_service.path_resolver import (
    PathResolutionError,
    resolve as resolve_path,
)


class WriteExecutor:
    """
    Executes approved write/append/edit/delete operations.

    Separated from ConfirmationHub for clean architecture. The Hub verifies
    what it holds (payload integrity); this executor verifies what it touches
    (target pre-hash) and performs the mutation.
    """

    def __init__(self, file_ops: FileOperations):
        """
        Initialize WriteExecutor.

        Args:
            file_ops: stateless FileOperations instance.
        """
        self.file_ops = file_ops

    def execute(self, request: Dict) -> Dict:
        """
        Execute approved write/append/edit/delete operation.

        Args:
            request: created-event dict with:
                - action: "write" | "append" | "edit" | "delete"
                - path: target path (per-client-relative)
                - current_client_root: request-time per-client root (carrier;
                  the Hub drift-gate confirmed it equals the snapshot)
                - payload_file: absolute temp-file path (None for delete)
                - payload_hash: expected payload hash (already verified by Hub)
                - target_pre_hash: optional expected target hash (verified here)

        Returns on success:
            {"status": "success", "bytes_written": int}            (write/append/edit)
            {"status": "success", "action": "delete", "bytes_deleted": int}

        Returns on failure (classified so the Hub maps to failed/<class>):
            {"status": "error", "failure_class": "integrity"|"domain",
             "error": str, "details": {...}?}

        Pipeline:
            P0. resolve target against current_client_root (PathResolver).
                Resolution failure -> domain (mirrors the retired Hub
                _verify_target_pre_hash path_invalid -> domain arm).
            P1. target pre-hash (if recorded): target absent -> proceed
                (race window tolerated, recorded behaviour); mismatch ->
                integrity failure BEFORE any mutation.
            P2. mutate (delete / write / append / edit).

        Note:
            Payload-hash verification happens in ConfirmationHub (it owns the
            payload). System errors from the pre-hash read (OSError/
            PermissionError) propagate per concept §5.1.
        """
        action = request["action"]
        path = request["path"]
        current_client_root = request.get("current_client_root")

        # P0: resolve the target against the validated current per-client root.
        resolved = resolve_path(current_client_root, path)
        if isinstance(resolved, PathResolutionError):
            return {
                "status": "error",
                "failure_class": "domain",
                "error": f"Path validation failed: {resolved.detail}",
                "details": {"path": path},
            }

        # P1: target pre-hash (moved from Hub). Sub-cases preserved:
        #   - no target_pre_hash      -> skip
        #   - target absent at exec   -> proceed (race window tolerated)
        #   - mismatch                -> integrity failure, no mutation
        # OSError/PermissionError on the hash read propagate (per §5.1).
        target_pre_hash = request.get("target_pre_hash")
        if target_pre_hash:
            abs_target = resolved.absolute
            if abs_target.exists():
                actual = self.file_ops.calculate_file_hash(abs_target)
                if actual != target_pre_hash:
                    return {
                        "status": "error",
                        "failure_class": "integrity",
                        "error": "Target file changed since request (retry with new request)",
                        "details": {
                            "expected": target_pre_hash,
                            "actual": actual,
                            "path": str(abs_target),
                        },
                    }

        # P2: mutate.
        try:
            # DELETE: delegate to file_ops (checks existence + file-type).
            if action == "delete":
                try:
                    result = self.file_ops.delete_file(resolved)
                except FileNotFoundError:
                    return {
                        "status": "error",
                        "failure_class": "domain",
                        "error": f"File no longer exists: {path}",
                    }
                except IsADirectoryError:
                    return {
                        "status": "error",
                        "failure_class": "domain",
                        "error": f"Not a file: {path}",
                    }
                return {
                    "status": "success",
                    "action": "delete",
                    "bytes_deleted": result["bytes_deleted"],
                }

            # WRITE/APPEND/EDIT: require payload file (R4 defensive assertion).
            if request.get("payload_file") is None:
                return {
                    "status": "error",
                    "failure_class": "domain",
                    "error": f"Action '{action}' requires payload but payload_file is None",
                }

            # payload_file arrives absolute (the Hub owns the payload dir).
            payload_file = Path(request["payload_file"])
            content = payload_file.read_text(encoding='utf-8')

            if action == "write":
                self.file_ops.write_file(resolved, content)
            elif action == "append":
                self.file_ops.append_file(resolved, content)
            elif action == "edit":
                # Hub stores edit payloads with the materialized
                # content_after (BL-058 AP-3.3). Apply as a write of the
                # final content; semantically an edit, mechanically an
                # overwrite with the post-edit text.
                self.file_ops.write_file(resolved, content)
            else:
                return {
                    "status": "error",
                    "failure_class": "domain",
                    "error": f"Unknown action: {action}",
                }

            return {
                "status": "success",
                "bytes_written": len(content.encode('utf-8')),
            }

        except Exception as e:
            return {
                "status": "error",
                "failure_class": "domain",
                "error": str(e),
            }
