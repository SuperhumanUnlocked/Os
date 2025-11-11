"""
---
Header_Standard: "V1.4"
Title: "Gateway Metrics Collector (Epoptis v0.1)"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.Gateway.Observability.Metrics"
FilePath: "Gepetto/System/gateway/observability/metrics.py"
Layer: "Observability"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Thread-safe metrics collector with Prometheus and JSON export for Gateway telemetry."
DocID: "wp4-sprint3-metrics-v1"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""Gateway Metrics Collector (Epoptis v0.1).

Provides thread-safe metrics collection with dual export formats:
- Prometheus text format (text/plain)
- JSON format (application/json)

Metrics tracked:
- Counters: requests, errors, policy denials
- Histograms: latency with p50/p95/p99
- Gauges: worker/cordis health latency
"""

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class Counter:
    """Thread-safe counter metric."""
    value: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    
    def inc(self, amount: int = 1) -> None:
        """Increment counter by amount."""
        with self._lock:
            self.value += amount
    
    def get(self) -> int:
        """Get current value."""
        with self._lock:
            return self.value


@dataclass
class Gauge:
    """Thread-safe gauge metric."""
    value: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    
    def set(self, value: float) -> None:
        """Set gauge to value."""
        with self._lock:
            self.value = value
    
    def get(self) -> float:
        """Get current value."""
        with self._lock:
            return self.value


@dataclass
class Histogram:
    """Thread-safe histogram for latency tracking."""
    samples: List[float] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    max_samples: int = 1000  # Rolling window
    
    def observe(self, value: float) -> None:
        """Record a sample value."""
        with self._lock:
            self.samples.append(value)
            # Keep only last N samples (rolling window)
            if len(self.samples) > self.max_samples:
                self.samples = self.samples[-self.max_samples:]
    
    def quantile(self, q: float) -> float:
        """Calculate quantile (0.0-1.0)."""
        with self._lock:
            if not self.samples:
                return 0.0
            sorted_samples = sorted(self.samples)
            idx = int(len(sorted_samples) * q)
            return sorted_samples[min(idx, len(sorted_samples) - 1)]
    
    def p50(self) -> float:
        """Get p50 (median) latency."""
        return self.quantile(0.5)
    
    def p95(self) -> float:
        """Get p95 latency."""
        return self.quantile(0.95)
    
    def p99(self) -> float:
        """Get p99 latency."""
        return self.quantile(0.99)
    
    def count(self) -> int:
        """Get sample count."""
        with self._lock:
            return len(self.samples)


class MetricsCollector:
    """Central metrics collector for Gateway telemetry.
    
    Thread-safe singleton for collecting and exporting metrics.
    """
    
    _instance: Optional['MetricsCollector'] = None
    _lock = threading.Lock()
    
    def __new__(cls):
        """Ensure singleton instance."""
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialized = False
            return cls._instance
    
    def __init__(self):
        """Initialize metrics collector."""
        if self._initialized:
            return
        
        # Counters with labels
        self._counters: Dict[str, Dict[tuple, Counter]] = defaultdict(lambda: defaultdict(Counter))
        
        # Histograms
        self._histograms: Dict[str, Dict[tuple, Histogram]] = defaultdict(lambda: defaultdict(Histogram))
        
        # Gauges
        self._gauges: Dict[str, Gauge] = {}
        
        self._initialized = True
    
    # Counter operations
    def inc_counter(self, name: str, labels: Optional[Dict[str, str]] = None, amount: int = 1) -> None:
        """Increment a counter metric.
        
        Args:
            name: Metric name (e.g., 'gateway_requests_total')
            labels: Label dict (e.g., {'route': '/query', 'code': '200'})
            amount: Increment amount (default: 1)
        """
        label_tuple = tuple(sorted((labels or {}).items()))
        self._counters[name][label_tuple].inc(amount)
    
    def get_counter(self, name: str, labels: Optional[Dict[str, str]] = None) -> int:
        """Get counter value."""
        label_tuple = tuple(sorted((labels or {}).items()))
        return self._counters[name][label_tuple].get()
    
    # Histogram operations
    def observe_latency(self, name: str, value_ms: float, labels: Optional[Dict[str, str]] = None) -> None:
        """Record latency observation.
        
        Args:
            name: Metric name (e.g., 'gateway_latency_ms')
            value_ms: Latency value in milliseconds
            labels: Label dict (e.g., {'route': '/query'})
        """
        label_tuple = tuple(sorted((labels or {}).items()))
        self._histograms[name][label_tuple].observe(value_ms)
    
    def get_histogram(self, name: str, labels: Optional[Dict[str, str]] = None) -> Histogram:
        """Get histogram for metric."""
        label_tuple = tuple(sorted((labels or {}).items()))
        return self._histograms[name][label_tuple]
    
    # Gauge operations
    def set_gauge(self, name: str, value: float) -> None:
        """Set gauge value.
        
        Args:
            name: Metric name (e.g., 'worker_latency_ms')
            value: Gauge value
        """
        if name not in self._gauges:
            self._gauges[name] = Gauge()
        self._gauges[name].set(value)
    
    def get_gauge(self, name: str) -> float:
        """Get gauge value."""
        return self._gauges.get(name, Gauge()).get()
    
    # Export formats
    def export_prometheus(self) -> str:
        """Export metrics in Prometheus text format.
        
        Returns:
            Prometheus-formatted metrics string
        """
        lines = []
        
        # Counters
        for metric_name, label_dict in self._counters.items():
            lines.append(f"# TYPE {metric_name} counter")
            for label_tuple, counter in label_dict.items():
                labels_str = self._format_labels(label_tuple)
                lines.append(f"{metric_name}{labels_str} {counter.get()}")
        
        # Histograms (simplified - just p50/p95/p99)
        for metric_name, label_dict in self._histograms.items():
            lines.append(f"# TYPE {metric_name} histogram")
            for label_tuple, histogram in label_dict.items():
                base_labels = dict(label_tuple)
                
                # p50
                p50_labels = {**base_labels, 'quantile': '0.5'}
                lines.append(f"{metric_name}{self._format_labels(p50_labels)} {histogram.p50():.2f}")
                
                # p95
                p95_labels = {**base_labels, 'quantile': '0.95'}
                lines.append(f"{metric_name}{self._format_labels(p95_labels)} {histogram.p95():.2f}")
                
                # p99
                p99_labels = {**base_labels, 'quantile': '0.99'}
                lines.append(f"{metric_name}{self._format_labels(p99_labels)} {histogram.p99():.2f}")
                
                # Count
                count_labels = {**base_labels}
                lines.append(f"{metric_name}_count{self._format_labels(count_labels)} {histogram.count()}")
        
        # Gauges
        for metric_name, gauge in self._gauges.items():
            lines.append(f"# TYPE {metric_name} gauge")
            lines.append(f"{metric_name} {gauge.get():.2f}")
        
        return "\n".join(lines) + "\n"
    
    def export_json(self) -> dict:
        """Export metrics as JSON structure.
        
        Returns:
            Dict with metrics organized by type
        """
        result = {
            "timestamp": time.time(),
            "counters": {},
            "histograms": {},
            "gauges": {}
        }
        
        # Counters
        for metric_name, label_dict in self._counters.items():
            result["counters"][metric_name] = []
            for label_tuple, counter in label_dict.items():
                result["counters"][metric_name].append({
                    "labels": dict(label_tuple),
                    "value": counter.get()
                })
        
        # Histograms
        for metric_name, label_dict in self._histograms.items():
            result["histograms"][metric_name] = []
            for label_tuple, histogram in label_dict.items():
                result["histograms"][metric_name].append({
                    "labels": dict(label_tuple),
                    "p50": histogram.p50(),
                    "p95": histogram.p95(),
                    "p99": histogram.p99(),
                    "count": histogram.count()
                })
        
        # Gauges
        for metric_name, gauge in self._gauges.items():
            result["gauges"][metric_name] = gauge.get()
        
        return result
    
    def _format_labels(self, labels: any) -> str:
        """Format labels for Prometheus format.
        
        Args:
            labels: Either tuple of (key,val) pairs or dict
        
        Returns:
            Formatted label string like '{key="val",key2="val2"}'
        """
        if isinstance(labels, tuple):
            labels = dict(labels)
        
        if not labels:
            return ""
        
        label_parts = [f'{k}="{v}"' for k, v in sorted(labels.items())]
        return "{" + ",".join(label_parts) + "}"


# Global singleton instance
metrics = MetricsCollector()


# Convenience functions
def inc_requests(route: str, method: str, status_code: int) -> None:
    """Increment request counter."""
    metrics.inc_counter("gateway_requests_total", {
        "route": route,
        "method": method,
        "code": str(status_code)
    })


def inc_errors(route: str, error_code: str) -> None:
    """Increment error counter."""
    metrics.inc_counter("gateway_errors_total", {
        "route": route,
        "code": error_code
    })


def observe_latency(route: str, duration_ms: float) -> None:
    """Observe request latency."""
    metrics.observe_latency("gateway_latency_ms", duration_ms, {
        "route": route
    })


def inc_policy_denied(reason: str) -> None:
    """Increment policy denial counter."""
    metrics.inc_counter("policy_denied_total", {
        "reason": reason
    })


def set_worker_latency(latency_ms: float) -> None:
    """Set worker health probe latency."""
    metrics.set_gauge("worker_latency_ms", latency_ms)


def set_cordis_latency(latency_ms: float) -> None:
    """Set CORDIS health probe latency."""
    metrics.set_gauge("cordis_latency_ms", latency_ms)
