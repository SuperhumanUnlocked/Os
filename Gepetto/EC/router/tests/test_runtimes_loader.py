"""
---
Header_Standard: "V1.4"
Title: "Runtimes Loader Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Services.Router.Config.RuntimesLoaderTests"
FilePath: "Gepetto/services/router/tests/test_runtimes_loader.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Tests for runtimes configuration loader. Validates GEPETTO_SPARK_HOST
  ENV Bridge override for Spark host, Ollama endpoints, and Heavy profiles.
  Phase 2.10.5, Triangle Review Decision #17.
DocID: "runtimes-loader-tests-2105-001"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.Config.RuntimesLoader"
DependsOn:
  - "pip:pytest@7.4.0"
---
"""

import os
import pytest
from pathlib import Path
from Gepetto.services.router.config.runtimes_loader import load_runtimes


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def test_runtimes_path():
    """Path to test_runtimes.yaml fixture."""
    return str(Path(__file__).parent / "fixtures" / "test_runtimes.yaml")


@pytest.fixture
def clean_spark_env(monkeypatch):
    """Remove GEPETTO_SPARK_HOST for clean testing."""
    monkeypatch.delenv("GEPETTO_SPARK_HOST", raising=False)


# ============================================================================
# Baseline: No ENV Override
# ============================================================================

def test_spark_host_not_set_defaults_unchanged(test_runtimes_path, clean_spark_env):
    """
    Without GEPETTO_SPARK_HOST, all values stay at YAML defaults (127.0.0.1).
    """
    config = load_runtimes(test_runtimes_path)

    assert config.spark.host == "127.0.0.1"
    assert "127.0.0.1" in config.runtimes.ollama.endpoint
    assert "127.0.0.1" in config.runtimes.ollama.health_url
    for profile in config.runtimes.heavy.profiles:
        assert "127.0.0.1" in profile.endpoint
        assert "127.0.0.1" in profile.health_url


# ============================================================================
# GEPETTO_SPARK_HOST ENV Bridge Tests (Phase 2.10.5, Decision #17)
# ============================================================================

def test_spark_host_overrides_spark_host_field(test_runtimes_path, monkeypatch, clean_spark_env):
    """
    GEPETTO_SPARK_HOST overrides spark.host direct field.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.5")

    config = load_runtimes(test_runtimes_path)

    assert config.spark.host == "10.0.0.5"


def test_spark_host_overrides_ollama_endpoint(test_runtimes_path, monkeypatch, clean_spark_env):
    """
    GEPETTO_SPARK_HOST overrides Ollama endpoint host, preserving port.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.5")

    config = load_runtimes(test_runtimes_path)

    assert config.runtimes.ollama.endpoint == "http://10.0.0.5:11434"


def test_spark_host_overrides_ollama_health_url(test_runtimes_path, monkeypatch, clean_spark_env):
    """
    GEPETTO_SPARK_HOST overrides Ollama health_url host, preserving port and path.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.5")

    config = load_runtimes(test_runtimes_path)

    assert config.runtimes.ollama.health_url == "http://10.0.0.5:11434/api/tags"


def test_spark_host_overrides_heavy_profile_endpoints(test_runtimes_path, monkeypatch, clean_spark_env):
    """
    GEPETTO_SPARK_HOST overrides all Heavy profile endpoints.
    Ports preserved: vLLM=8001, TensorRT=8002.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.5")

    config = load_runtimes(test_runtimes_path)

    profiles = config.runtimes.heavy.profiles
    assert len(profiles) == 2

    vllm = [p for p in profiles if p.id == "vllm-test-8b"][0]
    assert vllm.endpoint == "http://10.0.0.5:8001"

    trt = [p for p in profiles if p.id == "trt-test-70b"][0]
    assert trt.endpoint == "http://10.0.0.5:8002"


def test_spark_host_overrides_heavy_profile_health_urls(test_runtimes_path, monkeypatch, clean_spark_env):
    """
    GEPETTO_SPARK_HOST overrides all Heavy profile health_urls.
    Ports and paths preserved.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.5")

    config = load_runtimes(test_runtimes_path)

    profiles = config.runtimes.heavy.profiles
    assert len(profiles) == 2

    vllm = [p for p in profiles if p.id == "vllm-test-8b"][0]
    assert vllm.health_url == "http://10.0.0.5:8001/v1/models"

    trt = [p for p in profiles if p.id == "trt-test-70b"][0]
    assert trt.health_url == "http://10.0.0.5:8002/v1/models"
