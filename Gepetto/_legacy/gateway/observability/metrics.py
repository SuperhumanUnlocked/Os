"""
---
Header_Standard: "V1.4"
Title: "Gateway Metrics Collector (Epoptis v0.1)"
DocType: "Code"
System: "Gepetto"
Component: "Gepetto.Gateway.Observability.Metrics"
FilePath: "Gepetto/System/gateway/observability/metrics.py"
Layer: "Observability"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Thread-safe metrics collector with Prometheus Summary and JSON export for Gateway telemetry. Supports counters, summaries (with quantiles), and gauges with labels."
DocID: "4f3a7aa3-5d3f-4a7a-9a0b-4b5e1a2f7c90"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

"""Gateway Metrics Collector (Epoptis v0.1).

Provides thread-safe metrics collection with dual export formats:
- Prometheus text format (text/plain) with proper Summary support
- JSON format (application/json)

Metrics tracked:
- Counters: requests, errors, policy denials (with labels)
- Summaries: latency with quantiles (p50/p95/p99), _sum, _count
- Gauges: worker/cordis health latency, policy revision (with labels)

Prometheus compliance:
- Summary type with quantile labels
- Proper label escaping (backslash, quotes, newlines)
- Gauges support labels for Info metrics (e.g., policy_version_info{version="2.2.0"})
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
    """Thread-safe summary for latency tracking (Prometheus Summary type).
    
    Tracks rolling window of samples plus cumulative _sum and _count.
    """
    samples: List[float] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    max_samples: int = 1000  # Rolling window for quantiles
    _sum: float = 0.0  # Cumulative sum (never reset)
    _count: int = 0  # Cumulative count (never reset)
    
    def observe(self, value: float) -> None:
        """Record a sample value."""
        with self._lock:
            self.samples.append(value)
            self._sum += value
            self._count += 1
            # Keep only last N samples for quantile calculation
            # But _sum and _count remain cumulative
            if len(self.samples) > self.max_samples:
                self.samples = self.samples[-self.max_samples:]
    
    def quantile(self, q: float) -> float:
        """Calculate quantile (0.0-1.0) from rolling window."""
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
        """Get cumulative sample count."""
        with self._lock:
            return self._count
    
    def total(self) -> float:
        """Get cumulative sum."""
        with self._lock:
            return self._sum


class MetricsCollector:
    """Central metrics collector for Gateway telemetry.
    
    Thread-safe singleton for collecting and exporting metrics.
    Prometheus-compliant Summary and Gauge with labels.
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
        
        # Histograms (Prometheus Summary type)
        self._histograms: Dict[str, Dict[tuple, Histogram]] = defaultdict(lambda: defaultdict(Histogram))
        
        # Gauges with labels (for Info metrics like policy_version_info{version="2.2.0"})
        self._gauges: Dict[str, Dict[tuple, Gauge]] = defaultdict(dict)
        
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
    
    # Histogram operations (Prometheus Summary)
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
    
    # Gauge operations (with labels for Info metrics)
    def set_gauge(self, name: str, value: float, labels: Optional[Dict[str, str]] = None) -> None:
        """Set gauge value.
        
        Args:
            name: Metric name (e.g., 'worker_latency_ms', 'policy_version_info')
            value: Gauge value
            labels: Label dict (e.g., {'version': '2.2.0'} for Info metrics)
        """
        label_tuple = tuple(sorted((labels or {}).items()))
        if label_tuple not in self._gauges[name]:
            self._gauges[name][label_tuple] = Gauge()
        self._gauges[name][label_tuple].set(value)
    
    def get_gauge(self, name: str, labels: Optional[Dict[str, str]] = None) -> float:
        """Get gauge value."""
        label_tuple = tuple(sorted((labels or {}).items()))
        gauge = self._gauges.get(name, {}).get(label_tuple)
        return gauge.get() if gauge else 0.0
    
    # Export formats
    def export_prometheus(self) -> str:
        """Export metrics in Prometheus text format.
        
        Returns:
            Prometheus-formatted metrics string with proper Summary type
        """
        lines = []
        
        # Counters
        for metric_name, label_dict in self._counters.items():
            lines.append(f"# TYPE {metric_name} counter")
            for label_tuple, counter in label_dict.items():
                labels_str = self._format_labels(label_tuple)
                lines.append(f"{metric_name}{labels_str} {counter.get()}")
        
        # Summaries (with quantiles, _sum, _count)
        for metric_name, label_dict in self._histograms.items():
            lines.append(f"# TYPE {metric_name} summary")
            for label_tuple, histogram in label_dict.items():
                base_labels = dict(label_tuple)
                
                # Quantiles
                for q_val, q_str in [(0.5, "0.5"), (0.95, "0.95"), (0.99, "0.99")]:
                    q_labels = {**base_labels, "quantile": q_str}
                    q_value = histogram.quantile(q_val)
                    lines.append(f"{metric_name}{self._format_labels(q_labels)} {q_value:.2f}")
                
                # _sum and _count (cumulative, no quantile label)
                lines.append(f"{metric_name}_sum{self._format_labels(base_labels)} {histogram.total():.2f}")
                lines.append(f"{metric_name}_count{self._format_labels(base_labels)} {histogram.count()}")
        
        # Gauges
        for metric_name, label_dict in self._gauges.items():
            lines.append(f"# TYPE {metric_name} gauge")
            for label_tuple, gauge in label_dict.items():
                labels_str = self._format_labels(label_tuple)
                lines.append(f"{metric_name}{labels_str} {gauge.get():.2f}")
        
        return "\n".join(lines) + "\n"
    
    def export_json(self) -> dict:
        """Export metrics as JSON structure.
        
        Returns:
            Dict with metrics organized by type
        """
        result = {
            "timestamp": time.time(),
            "counters": {},
            "summaries": {},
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
        
        # Summaries
        for metric_name, label_dict in self._histograms.items():
            result["summaries"][metric_name] = []
            for label_tuple, histogram in label_dict.items():
                result["summaries"][metric_name].append({
                    "labels": dict(label_tuple),
                    "p50": histogram.p50(),
                    "p95": histogram.p95(),
                    "p99": histogram.p99(),
                    "sum": histogram.total(),
                    "count": histogram.count()
                })
        
        # Gauges
        for metric_name, label_dict in self._gauges.items():
            result["gauges"][metric_name] = []
            for label_tuple, gauge in label_dict.items():
                result["gauges"][metric_name].append({
                    "labels": dict(label_tuple),
                    "value": gauge.get()
                })
        
        return result
    
    def _escape_label_value(self, s: str) -> str:
        """Escape special characters in label values for Prometheus format.
        
        Args:
            s: Label value string
            
        Returns:
            Escaped string safe for Prometheus format
        """
        return s.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')
    
    def _format_labels(self, labels: any) -> str:
        """Format labels for Prometheus format with proper escaping.
        
        Args:
            labels: Either tuple of (key,val) pairs or dict
        
        Returns:
            Formatted label string like '{key="val",key2="val2"}'
        """
        if isinstance(labels, tuple):
            labels = dict(labels)
        
        if not labels:
            return ""
        
        label_parts = [
            f'{k}="{self._escape_label_value(str(v))}"' 
            for k, v in sorted(labels.items())
        ]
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


# Policy Hot-Reload Metrics (WP-4 Sprint-4)

def set_policy_revision(revision: int) -> None:
    """Set current policy revision number."""
    metrics.set_gauge("policy_revision", revision)


def set_policy_version(version: str) -> None:
    """Set current policy version (SemVer).
    
    Info metric pattern: gauge with version label, value=1.0
    Example: policy_version_info{version="2.2.0"} 1.0
    """
    metrics.set_gauge("policy_version_info", 1.0, {"version": version})


def inc_policy_reload(result: str) -> None:
    """Increment policy reload counter.
    
    Args:
        result: One of: ok, validation_error, json_error, io_error,
                unknown_error, skip_revision, revision_not_bumped,
                downgrade_blocked
    """
    metrics.inc_counter("policy_reload_total", {"result": result})


def inc_policy_deprecation(key: str) -> None:
    """Increment deprecated policy field usage counter.
    
    Args:
        key: Deprecated field name (e.g., 'external_clients')
    """
    metrics.inc_counter("policy_deprecations_total", {"key": key})
