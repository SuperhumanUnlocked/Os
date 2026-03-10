"""
---
Header_Standard: "V1.4"
Title: "Gateway Audit Client (HTTP to CORDIS)"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Gateway.Adapters.AuditClient"
FilePath: "Gepetto/System/gateway/adapters/audit_client.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "HTTP client for CORDIS /trust_log with 1.5s timeout, no retry, result mapping (ok/spooled/fail)"
DocID: "gw-audit-client-v1"
Visibility: "Visible"
Calls: ["CORDIS.API.TrustLog"]
DependsOn: ["pip:requests@2.31.0"]
---

HTTP client for CORDIS trust_log writes. Maps responses to ok/spooled/fail.
"""
import os
import json
import requests
import logging
from typing import Optional
from dataclasses import dataclass

logger = logging.getLogger("gateway.audit_client")

@dataclass(frozen=True)
class AuditMeta:
    """Audit metadata for trust_log."""
    request_id: str
    client_id: str
    trust_level: int
    worker: str
    status: str  # ok|error|denied|timeout
    duration_ms: int
    task_id: Optional[str] = None
    error_code: Optional[str] = None
    metadata_json: Optional[str] = None  # Sprint-3: Structured audit metadata

class CordisAuditClient:
    """HTTP client for CORDIS trust_log writes."""
    
    def __init__(self, base_url: Optional[str] = None):
        self.base_url = base_url or os.getenv("CORDIS_URL", "http://127.0.0.1:8081")
        self.endpoint = f"{self.base_url}/trust_log"
        self.timeout = 1.5  # seconds, no retry
    
    def write_trust_log(self, meta: AuditMeta) -> str:
        """Write audit entry to CORDIS.
        
        Returns:
            'ok': Success (200)
            'spooled': Timeout, connection error, or 5xx
            'fail': 4xx client error (should not happen if Gateway validates)
        """
        try:
            payload = {
                "request_id": meta.request_id,
                "client_id": meta.client_id,
                "route": "local",  # Fixed for WP-4 local requests
                "provider": meta.worker or "workerbee",
                "model": "unknown",  # NOT NULL constraint - use placeholder
                "trust_level": meta.trust_level,
                "result_code": (meta.status or "unknown").upper(),
                "error_class": meta.error_code,
                "retry_count": 0,
                "metadata_json": json.dumps({
                    "worker": meta.worker,
                    "status": meta.status,
                    "duration_ms": meta.duration_ms,
                    "task_id": meta.task_id,
                    "error_code": meta.error_code,
                })
            }
            
            response = requests.post(
                self.endpoint,
                json=payload,
                timeout=self.timeout
            )
            
            if response.status_code == 200:
                return "ok"
            elif 400 <= response.status_code < 500:
                # Client error (should not happen with Gateway validation)
                logger.error(
                    f"Client error {response.status_code} for {meta.request_id}: {response.text}"
                )
                return "fail"
            else:
                # 5xx server error
                logger.warning(
                    f"Server error {response.status_code} for {meta.request_id}"
                )
                return "spooled"
                
        except requests.exceptions.Timeout:
            logger.warning(f"CORDIS timeout for {meta.request_id}")
            return "spooled"
        except requests.exceptions.ConnectionError:
            logger.warning(f"CORDIS connection error for {meta.request_id}")
            return "spooled"
        except Exception as e:
            logger.error(f"Unexpected error writing to CORDIS: {e}")
            return "spooled"
