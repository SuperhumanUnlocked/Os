# ---
# Header_Standard: "V1.4"
# Title: "Write Executor - Approved Operation Execution"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.WriteExecutor"
# FilePath: "Gepetto/services/access/write_executor.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Executes approved write/append operations with integrity checks.
#   Separated from ConfirmationHub for clean architecture and reusability.
# DocID: "d5e6f7a8b901234567890abcdef12345"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.FileOps"
# DependsOn: []
# ---

"""
Write Executor - Approved Operation Execution

Executes write/append operations after approval with:
- Payload integrity verification (handled by ConfirmationHub)
- Target integrity verification (handled by ConfirmationHub)
- Path validation via file_ops (CRITICAL!)
- Clean separation from governance logic
"""

from pathlib import Path
from typing import Dict


class WriteExecutor:
    """
    Executes approved write/append operations with integrity checks.
    
    Separated from ConfirmationHub for clean architecture.
    All integrity checks are assumed to be done by ConfirmationHub.
    This executor focuses purely on safe file operations.
    """
    
    def __init__(self,
                 workspace_root: Path,
                 file_ops,       # FileOperations instance
                 audit_logger):  # AuditLogger instance
        """
        Initialize WriteExecutor.
        
        Args:
            workspace_root: Workspace root path
            file_ops: FileOperations instance
            audit_logger: AuditLogger instance
        """
        self.workspace_root = workspace_root
        self.file_ops = file_ops
        self.audit = audit_logger
    
    def execute(self, request: Dict) -> Dict:
        """
        Execute approved write/append operation.
        
        Args:
            request: Created event dict with:
                - action: "write" or "append"
                - path: Target path (workspace-relative)
                - payload_file: Temp file with content
                - payload_hash: Expected hash (already verified by Hub)
                - target_pre_hash: Optional expected target hash (already verified by Hub)
        
        Returns:
            {
                "status": "success" | "error",
                "bytes_written": int (on success),
                "error": str (on error)
            }
        
        Process:
            1. Validate and resolve path (via file_ops - CRITICAL!)
            2. Read content from payload_file
            3. Execute file_ops.write_file() or append_file()
            4. Return result
        
        Note:
            Payload and target hash verification happen in ConfirmationHub.
            This executor assumes hashes are already verified.
        """
        action = request["action"]
        path = request["path"]
        payload_file = Path(request["payload_file"])
        
        # Make payload_file absolute if relative
        if not payload_file.is_absolute():
            payload_file = self.workspace_root.parent / payload_file
        
        try:
            # Validate path (CRITICAL - prevents path traversal!)
            # This call will raise ValueError if path is invalid/outside workspace
            target_path = self.file_ops.validate_and_resolve_path(path)
            
            # Read content from payload
            content = payload_file.read_text(encoding='utf-8')
            
            # Execute operation
            if action == "write":
                result = self.file_ops.write_file(path, content)
                bytes_written = len(content.encode('utf-8'))
            elif action == "append":
                result = self.file_ops.append_file(path, content)
                bytes_written = len(content.encode('utf-8'))
            else:
                return {
                    "status": "error",
                    "error": f"Unknown action: {action}"
                }
            
            return {
                "status": "success",
                "bytes_written": bytes_written
            }
        
        except Exception as e:
            return {
                "status": "error",
                "error": str(e)
            }
