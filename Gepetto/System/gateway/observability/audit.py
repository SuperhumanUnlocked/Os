"""
---
Header_Standard: "V1.4"
Title: "Gateway Audit Writer (Epoptis v0.1)"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Gateway.Observability.Audit"
FilePath: "Gepetto/System/gateway/observability/audit.py"
Layer: "Observability"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Non-blocking audit writer with HTTP backend, JSONL fallback, queue (2048), drop-oldest policy"
DocID: "gw-audit-writer-v1"
Visibility: "Visible"
Calls: [
  "Gepetto.Gateway.Adapters.AuditClient",
  "Gepetto.Gateway.Observability.JSONLSink",
  "Gepetto.Gateway.Observability.Metrics"
]
DependsOn: []
---

Non-blocking audit writer with queue and background thread.
"""
from queue import Queue, Full, Empty
from threading import Thread, Event
from dataclasses import asdict
import time
import logging

from Gepetto.System.gateway.adapters.audit_client import CordisAuditClient, AuditMeta
from Gepetto.System.gateway.observability.jsonl_sink import JSONLSink
from Gepetto.System.gateway.observability.metrics import metrics

logger = logging.getLogger("gateway.audit")

class AuditWriter:
    """Non-blocking audit writer with queue and background thread."""
    
    def __init__(
        self,
        cordis_client: CordisAuditClient,
        jsonl_sink: JSONLSink,
        queue_size: int = 2048
    ):
        self.queue = Queue(maxsize=queue_size)
        self.stop_event = Event()
        self.cordis = cordis_client
        self.sink = jsonl_sink
        
        # Start background worker
        self.thread = Thread(target=self._run, daemon=True, name="audit-writer")
        self.thread.start()
        
        logger.info("AuditWriter started")
    
    def record(self, meta: AuditMeta) -> None:
        """Record audit entry (non-blocking).
        
        On queue full: drops oldest, adds new, spools dropped to JSONL.
        """
        try:
            self.queue.put_nowait(meta)
        except Full:
            # Queue full: drop oldest, add new
            try:
                dropped = self.queue.get_nowait()
                self.queue.put_nowait(meta)
                
                # Spool dropped item to JSONL
                self.sink.append(asdict(dropped))
                metrics.inc_counter("audit_writes_total", {"result": "spooled"})
                metrics.inc_counter("audit_drops_total", {"reason": "queue_full"})
                
                logger.warning(f"Audit queue full, dropped {dropped.request_id}")
            except Exception as e:
                # Fallback: spool current item
                logger.error(f"Failed to rotate queue, spooling current: {e}")
                self.sink.append(asdict(meta))
                metrics.inc_counter("audit_writes_total", {"result": "spooled"})
    
    def _run(self):
        """Background worker loop."""
        while not self.stop_event.is_set():
            try:
                meta = self.queue.get(timeout=0.25)
            except Empty:
                continue
            
            # Write to CORDIS
            t0 = time.perf_counter()
            result = self.cordis.write_trust_log(meta)
            dt_ms = int((time.perf_counter() - t0) * 1000)
            
            # Update metrics
            metrics.observe_latency("audit_write_latency_ms", dt_ms, {})
            metrics.set_gauge("audit_queue_depth", self.queue.qsize())
            metrics.inc_counter("audit_writes_total", {"result": result})
            
            if result != "ok":
                # Fallback to JSONL for spooled/fail
                self.sink.append(asdict(meta))
                logger.warning(
                    f"CORDIS write {result} for {meta.request_id}, spooled to JSONL"
                )
            
            # Track client errors (4xx) separately
            if result == "fail":
                metrics.inc_counter("audit_client_errors_total", {"code": "4xx"})
    
    def shutdown(self, timeout: float = 5.0):
        """Drain queue and stop background thread.
        
        Args:
            timeout: Max seconds to wait for queue drain
        """
        logger.info("Shutting down audit writer...")
        
        # Signal stop
        self.stop_event.set()
        
        # Drain remaining items
        deadline = time.time() + timeout
        while not self.queue.empty() and time.time() < deadline:
            time.sleep(0.1)
        
        # Wait for thread
        self.thread.join(timeout=1.0)
        
        # Close JSONL sink
        self.sink.close()
        
        remaining = self.queue.qsize()
        if remaining > 0:
            logger.warning(f"Audit writer stopped with {remaining} items in queue")
        else:
            logger.info("Audit writer stopped cleanly")


# Global instance (initialized in server.py startup)
audit_writer: AuditWriter = None

def init_audit_writer(cordis_url: str = None):
    """Initialize global audit writer."""
    global audit_writer
    audit_writer = AuditWriter(
        cordis_client=CordisAuditClient(cordis_url),
        jsonl_sink=JSONLSink()
    )

def record(meta: AuditMeta):
    """Record audit entry via global writer."""
    if audit_writer:
        audit_writer.record(meta)
    else:
        logger.warning("AuditWriter not initialized, cannot record")
