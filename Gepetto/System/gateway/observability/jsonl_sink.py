"""
---
Header_Standard: "V1.4"
Title: "JSONL Audit Fallback Sink"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Gateway.Observability.JSONLSink"
FilePath: "Gepetto/System/gateway/observability/jsonl_sink.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Daily-rotated JSONL writer for audit fallback with buffered I/O and file handle caching"
DocID: "gw-jsonl-sink-v1"
Visibility: "Visible"
Calls: []
DependsOn: []
---

Thread-safe JSONL writer with daily rotation and buffered I/O.
"""
import json
import os
import threading
from datetime import datetime
from typing import Any, Dict

class JSONLSink:
    """Thread-safe JSONL writer with daily rotation."""
    
    def __init__(self, base_dir: str = None):
        self.base_dir = base_dir or os.getenv(
            "GEPETTO_AUDIT_DIR",
            r"D:\ai\logs\audit"
        )
        self._lock = threading.Lock()
        self._file = None
        self._current_date = None
        
        os.makedirs(self.base_dir, exist_ok=True)
    
    def _get_path(self) -> str:
        """Get current log file path (daily rotation)."""
        date_str = datetime.utcnow().strftime("%Y%m%d")
        return os.path.join(self.base_dir, f"gateway_audit-{date_str}.jsonl")
    
    def append(self, obj: Dict[str, Any]) -> None:
        """Append JSON line to daily log file.
        
        Thread-safe with daily rotation and buffered I/O.
        """
        with self._lock:
            current_date = datetime.utcnow().date()
            
            # Rotate if date changed
            if current_date != self._current_date:
                if self._file:
                    self._file.close()
                self._current_date = current_date
                self._file = None
            
            # Open file if needed (keep handle open)
            if not self._file:
                path = self._get_path()
                self._file = open(
                    path, 
                    "a", 
                    encoding="utf-8", 
                    buffering=8192  # 8KB buffer
                )
            
            # Write line with timestamp
            obj_with_ts = {
                "ts": datetime.utcnow().isoformat() + "Z",
                **obj
            }
            line = json.dumps(obj_with_ts, separators=(",", ":"), ensure_ascii=False)
            self._file.write(line + "\n")
            self._file.flush()  # Ensure durability, but no fsync
    
    def close(self):
        """Close current file handle."""
        with self._lock:
            if self._file:
                self._file.close()
                self._file = None
