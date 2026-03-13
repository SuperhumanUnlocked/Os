"""
---
Header_Standard: "V1.4"
Title: "Metrics Module Unit Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Gateway.Tests.Metrics"
FilePath: "Gepetto/System/gateway/tests/test_metrics.py"
Layer: "Testing"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Unit tests for Sprint-3 Metrics module: collection, Prometheus export, JSON export"
DocID: "wp4s3-metrics-tests"
Visibility: "Visible"
Calls:
  - "Gepetto.Gateway.Observability.Metrics"
DependsOn:
  - "pip:pytest@7.4.3"
---
"""

"""Unit tests for Metrics module (Sprint-3).

Tests cover:
- Counter increment and retrieval
- Histogram observation and quantile calculation
- Gauge set/get operations
- Prometheus text format export
- JSON format export
- Thread-safety (basic validation)
"""

import pytest
import threading
import time
from Gepetto.System.gateway.observability.metrics import (
    MetricsCollector,
    Counter,
    Gauge,
    Histogram,
    inc_requests,
    inc_errors,
    observe_latency,
    inc_policy_denied,
    set_worker_latency,
    set_cordis_latency,
    metrics
)


def test_counter_basic():
    """Test counter increment and retrieval."""
    counter = Counter()
    assert counter.get() == 0
    
    counter.inc()
    assert counter.get() == 1
    
    counter.inc(5)
    assert counter.get() == 6


def test_gauge_basic():
    """Test gauge set and get."""
    gauge = Gauge()
    assert gauge.get() == 0.0
    
    gauge.set(42.5)
    assert gauge.get() == 42.5
    
    gauge.set(100.0)
    assert gauge.get() == 100.0


def test_histogram_quantiles():
    """Test histogram quantile calculations."""
    hist = Histogram()
    
    # Add samples: 1, 2, 3, ..., 100
    for i in range(1, 101):
        hist.observe(float(i))
    
    assert hist.count() == 100
    
    # p50 should be around 50
    p50 = hist.p50()
    assert 45 <= p50 <= 55, f"p50 = {p50}"
    
    # p95 should be around 95
    p95 = hist.p95()
    assert 90 <= p95 <= 100, f"p95 = {p95}"
    
    # p99 should be around 99
    p99 = hist.p99()
    assert 95 <= p99 <= 100, f"p99 = {p99}"


def test_histogram_rolling_window():
    """Test histogram keeps only recent samples."""
    hist = Histogram(max_samples=10)
    
    # Add 20 samples
    for i in range(20):
        hist.observe(float(i))
    
    # Should only keep last 10
    assert len(hist.samples) == 10
    assert hist.count() == 20  # Total count (not sample length)


def test_metrics_collector_counters():
    """Test MetricsCollector counter operations."""
    collector = MetricsCollector()
    
    # Increment with different labels
    collector.inc_counter("test_requests", {"route": "/query", "code": "200"})
    collector.inc_counter("test_requests", {"route": "/query", "code": "200"})
    collector.inc_counter("test_requests", {"route": "/query", "code": "500"})
    
    # Check values
    assert collector.get_counter("test_requests", {"route": "/query", "code": "200"}) == 2
    assert collector.get_counter("test_requests", {"route": "/query", "code": "500"}) == 1


def test_metrics_collector_histograms():
    """Test MetricsCollector histogram operations."""
    collector = MetricsCollector()
    
    # Record latencies
    for i in range(10):
        collector.observe_latency("test_latency", float(i * 10), {"route": "/query"})
    
    hist = collector.get_histogram("test_latency", {"route": "/query"})
    assert hist.count() == 10
    assert hist.p50() > 0


def test_metrics_collector_gauges():
    """Test MetricsCollector gauge operations."""
    collector = MetricsCollector()
    
    collector.set_gauge("worker_latency", 123.45)
    assert collector.get_gauge("worker_latency") == 123.45
    
    collector.set_gauge("worker_latency", 678.9)
    assert collector.get_gauge("worker_latency") == 678.9


def test_prometheus_export():
    """Test Prometheus text format export."""
    collector = MetricsCollector()
    
    # Add some metrics
    collector.inc_counter("test_counter", {"label": "value"}, 5)
    collector.observe_latency("test_latency", 100.0, {"route": "/test"})
    collector.set_gauge("test_gauge", 42.0)
    
    prom_text = collector.export_prometheus()
    
    # Check format
    assert "# TYPE test_counter counter" in prom_text
    assert 'test_counter{label="value"} 5' in prom_text
    
    assert "# TYPE test_latency summary" in prom_text
    assert "test_latency{" in prom_text  # Should have quantile labels
    
    assert "# TYPE test_gauge gauge" in prom_text
    assert "test_gauge 42.00" in prom_text


def test_json_export():
    """Test JSON format export."""
    collector = MetricsCollector()
    
    # Use unique metric names to avoid interference from other tests
    collector.inc_counter("json_test_counter", {"label": "value"}, 3)
    collector.observe_latency("json_test_latency", 50.0, {"route": "/test"})
    collector.set_gauge("json_test_gauge", 99.9)
    
    json_data = collector.export_json()
    
    # Check structure
    assert "timestamp" in json_data
    assert "counters" in json_data
    assert "summaries" in json_data
    assert "gauges" in json_data
    
    # Check counter
    assert "json_test_counter" in json_data["counters"]
    assert json_data["counters"]["json_test_counter"][0]["value"] == 3
    
    # Check summary
    assert "json_test_latency" in json_data["summaries"]
    assert "p50" in json_data["summaries"]["json_test_latency"][0]
    
    # Check gauge
    assert "json_test_gauge" in json_data["gauges"]
    assert json_data["gauges"]["json_test_gauge"][0]["value"] == 99.9


def test_convenience_functions():
    """Test convenience wrapper functions."""
    # Clear any existing metrics
    collector = MetricsCollector()
    
    # Test request tracking
    inc_requests("/query", "POST", 200)
    assert collector.get_counter("gateway_requests_total", {
        "route": "/query",
        "method": "POST",
        "code": "200"
    }) >= 1
    
    # Test error tracking
    inc_errors("/query", "TIMEOUT")
    assert collector.get_counter("gateway_errors_total", {
        "route": "/query",
        "code": "TIMEOUT"
    }) >= 1
    
    # Test latency observation
    observe_latency("/query", 123.45)
    hist = collector.get_histogram("gateway_latency_ms", {"route": "/query"})
    assert hist.count() >= 1
    
    # Test policy denial
    inc_policy_denied("BUDGET_EXCEEDED")
    assert collector.get_counter("policy_denied_total", {
        "reason": "BUDGET_EXCEEDED"
    }) >= 1
    
    # Test health gauges
    set_worker_latency(42.0)
    assert collector.get_gauge("worker_latency_ms") == 42.0
    
    set_cordis_latency(33.0)
    assert collector.get_gauge("cordis_latency_ms") == 33.0


def test_thread_safety_counters():
    """Test counter thread-safety with concurrent increments."""
    collector = MetricsCollector()
    metric_name = "concurrent_counter"
    iterations = 100
    
    def increment_counter():
        for _ in range(iterations):
            collector.inc_counter(metric_name, {"thread": "test"})
    
    # Run 10 threads concurrently
    threads = [threading.Thread(target=increment_counter) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    
    # Should have exactly 10 * 100 = 1000 increments
    assert collector.get_counter(metric_name, {"thread": "test"}) == 1000


def test_thread_safety_histograms():
    """Test histogram thread-safety with concurrent observations."""
    collector = MetricsCollector()
    metric_name = "concurrent_latency"
    iterations = 50
    
    def observe_values():
        for i in range(iterations):
            collector.observe_latency(metric_name, float(i), {"thread": "test"})
    
    # Run 5 threads concurrently
    threads = [threading.Thread(target=observe_values) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    
    # Should have 5 * 50 = 250 samples (or 1000 max due to rolling window)
    hist = collector.get_histogram(metric_name, {"thread": "test"})
    assert hist.count() >= 250


def test_singleton_pattern():
    """Test MetricsCollector singleton behavior."""
    collector1 = MetricsCollector()
    collector2 = MetricsCollector()
    
    # Should be same instance
    assert collector1 is collector2
    
    # Changes in one should affect the other
    collector1.inc_counter("singleton_test", {})
    assert collector2.get_counter("singleton_test", {}) == 1


def test_label_ordering_consistency():
    """Test that label ordering doesn't affect metric identity."""
    collector = MetricsCollector()
    
    # Increment with different label orders
    collector.inc_counter("test", {"a": "1", "b": "2"})
    collector.inc_counter("test", {"b": "2", "a": "1"})
    
    # Should be same metric (labels sorted internally)
    assert collector.get_counter("test", {"a": "1", "b": "2"}) == 2
    assert collector.get_counter("test", {"b": "2", "a": "1"}) == 2
