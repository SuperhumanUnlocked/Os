"""
---
Header_Standard: "V1.4"
Title: "Config Loader Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.Services.Router.ConfigLoaderTests"
FilePath: "Gepetto/services/router/tests/test_config_loader.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Draft"
Summary: >
  Tests for configuration loader. Validates Env > YAML > Default precedence,
  JSON parsing for whitelisted keys, and error handling.
DocID: "def1234567890a1b2c3d4e5f67890abcd"
Visibility: "Visible"
Calls:
  - "Gepetto.Services.Router.ConfigLoader"
  - "Gepetto.Services.Router.ConfigSchema"
DependsOn:
  - "pip:pytest@7.4.0"
---
"""

import os
import pytest
import json
from pathlib import Path
from Gepetto.services.router.config.loader import load_config
from Gepetto.services.router.config.schema import RouterConfig


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def test_config_path(tmp_path):
    """Create temporary router.yaml for testing."""
    config_content = """
backends:
  - id: test-backend
    type: ollama
    base_url: "http://127.0.0.1:11434"
    health_endpoint: "/api/tags"

engines:
  - id: test-engine
    display_name: "Test Engine"
    backend: test-backend
    model: "test-model:7b"

runtime:
  host: "127.0.0.1"
  port: 8000
  default_engine: "test-engine"
  cors_origins: ["http://127.0.0.1:8100"]
  log_level: "info"
"""
    config_file = tmp_path / "router.yaml"
    config_file.write_text(config_content)
    return str(config_file)


@pytest.fixture
def clean_env(monkeypatch):
    """Remove all ROUTER_* env vars for clean testing."""
    for key in list(os.environ.keys()):
        if key.startswith("ROUTER_"):
            monkeypatch.delenv(key, raising=False)


# ============================================================================
# CRITICAL TEST 1: Env > YAML > Default Precedence
# ============================================================================

def test_env_overrides_yaml_over_defaults(test_config_path, monkeypatch, clean_env):
    """
    Test that ROUTER_RUNTIME_PORT env var overrides YAML value.
    
    This is the CRITICAL precedence test: Env > YAML > Default
    
    Setup:
    - YAML has port: 8000
    - Env sets ROUTER_RUNTIME_PORT=9999
    
    Expected:
    - config.runtime.port == 9999 (not 8000 from YAML)
    """
    # Set environment override
    monkeypatch.setenv("ROUTER_RUNTIME_PORT", "9999")
    
    # Load config
    config = load_config(test_config_path)
    
    # Assert env value takes precedence
    assert config.runtime.port == 9999, "Env var must override YAML value"
    
    # Assert other YAML values still loaded
    assert config.runtime.host == "127.0.0.1"
    assert config.runtime.default_engine == "test-engine"


# ============================================================================
# CRITICAL TEST 2: JSON Parsing for Whitelisted Keys Only
# ============================================================================

def test_cors_origins_json_parsed_only_when_whitelisted(test_config_path, monkeypatch, clean_env):
    """
    Test that cors_origins env var is parsed as JSON (whitelisted key).
    
    V1 Behavioral Rule: JSON parsing ONLY for whitelisted keys.
    
    Setup:
    - YAML has cors_origins: ["http://127.0.0.1:8100"]
    - Env sets ROUTER_RUNTIME_CORS_ORIGINS='["http://example.com", "http://test.com"]'
    
    Expected:
    - config.runtime.cors_origins == ["http://example.com", "http://test.com"]
    - Must be parsed as JSON list, not string
    """
    # Set environment override with JSON
    origins_json = '["http://example.com", "http://test.com"]'
    monkeypatch.setenv("ROUTER_RUNTIME_CORS_ORIGINS", origins_json)
    
    # Load config
    config = load_config(test_config_path)
    
    # Assert JSON was parsed correctly
    assert isinstance(config.runtime.cors_origins, list), "cors_origins must be a list"
    assert len(config.runtime.cors_origins) == 2
    assert "http://example.com" in config.runtime.cors_origins
    assert "http://test.com" in config.runtime.cors_origins


def test_non_whitelisted_env_not_json_parsed(test_config_path, monkeypatch, clean_env):
    """
    Test that non-whitelisted env vars are NOT parsed as JSON.
    
    Setup:
    - Env sets ROUTER_RUNTIME_HOST='["invalid", "json"]'
    
    Expected:
    - String is treated as LITERAL (not parsed as JSON)
    - config.runtime.host == '["invalid", "json"]' (the actual string)
    
    This test ensures we DON'T accidentally parse non-whitelisted keys as JSON.
    """
    # Set host as JSON-like string (should NOT be parsed)
    json_like_string = '["invalid", "json"]'
    monkeypatch.setenv("ROUTER_RUNTIME_HOST", json_like_string)
    
    # Load config - should treat as literal string
    config = load_config(test_config_path)
    
    # Assert the string was NOT parsed as JSON (it's still the literal string)
    assert config.runtime.host == json_like_string, "Non-whitelisted keys must NOT be JSON parsed"


# ============================================================================
# Config Loading Tests
# ============================================================================

def test_config_loads_from_yaml(test_config_path, clean_env):
    """Test that config loads successfully from YAML file."""
    config = load_config(test_config_path)
    
    # Verify config loaded
    assert isinstance(config, RouterConfig)
    
    # Verify backends
    assert len(config.backends) == 1
    assert config.backends[0].id == "test-backend"
    assert config.backends[0].base_url == "http://127.0.0.1:11434"
    
    # Verify engines
    assert len(config.engines) == 1
    assert config.engines[0].id == "test-engine"
    assert config.engines[0].model == "test-model:7b"
    
    # Verify runtime
    assert config.runtime.host == "127.0.0.1"
    assert config.runtime.port == 8000
    assert config.runtime.default_engine == "test-engine"


# ============================================================================
# Error Handling Tests
# ============================================================================

def test_config_raises_on_missing_file(clean_env):
    """Test that load_config raises FileNotFoundError for missing file."""
    with pytest.raises(FileNotFoundError):
        load_config("nonexistent.yaml")


def test_config_raises_on_invalid_yaml(tmp_path, clean_env):
    """Test that load_config raises error for malformed YAML."""
    # Create file with invalid YAML syntax
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("backends: [invalid: yaml: syntax")
    
    with pytest.raises(Exception):  # Could be yaml.YAMLError or similar
        load_config(str(bad_yaml))


def test_config_validates_required_fields(tmp_path, clean_env):
    """Test that Pydantic validation catches missing required fields."""
    # Create YAML with missing required fields
    incomplete_yaml = tmp_path / "incomplete.yaml"
    incomplete_yaml.write_text("""
backends: []
engines: []
# Missing runtime section entirely
""")
    
    with pytest.raises(Exception):  # Pydantic ValidationError
        load_config(str(incomplete_yaml))


# ============================================================================
# GEPETTO_SPARK_HOST ENV Bridge Tests (Phase 2.10.5, Decision #17)
# ============================================================================

@pytest.fixture
def spark_config_path(tmp_path):
    """Create temporary router.yaml with spark-ollama and windows-ollama backends."""
    config_content = """
backends:
  - id: spark-ollama
    type: ollama
    base_url: "http://127.0.0.1:11434"
    health_endpoint: "/api/tags"
    required: true

  - id: windows-ollama
    type: ollama
    base_url: "http://127.0.0.1:11434"
    health_endpoint: "/api/tags"
    required: false

engines:
  - id: test-engine
    display_name: "Test Engine"
    backend: spark-ollama
    model: "test-model:7b"

runtime:
  host: "127.0.0.1"
  port: 8000
  default_engine: "test-engine"
  cors_origins: ["http://127.0.0.1:8100"]
  log_level: "info"
"""
    config_file = tmp_path / "router.yaml"
    config_file.write_text(config_content)
    return str(config_file)


@pytest.fixture
def clean_spark_env(monkeypatch):
    """Remove GEPETTO_SPARK_HOST for clean testing."""
    monkeypatch.delenv("GEPETTO_SPARK_HOST", raising=False)


def test_spark_host_not_set_no_override(spark_config_path, clean_env, clean_spark_env):
    """
    Without GEPETTO_SPARK_HOST, spark-ollama base_url stays at YAML default.
    """
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert spark_backend.base_url == "http://127.0.0.1:11434"


def test_spark_host_overrides_spark_backend(spark_config_path, monkeypatch, clean_env):
    """
    GEPETTO_SPARK_HOST overrides spark-ollama base_url host.
    Port and scheme preserved.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.197")
    
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert spark_backend.base_url == "http://192.168.50.197:11434"


def test_spark_host_ignores_non_spark_backend(spark_config_path, monkeypatch, clean_env):
    """
    GEPETTO_SPARK_HOST must NOT affect windows-ollama (explicit ID match).
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.197")
    
    config = load_config(spark_config_path)
    
    windows_backend = [b for b in config.backends if b.id == "windows-ollama"][0]
    assert windows_backend.base_url == "http://127.0.0.1:11434"


def test_spark_host_preserves_port(spark_config_path, monkeypatch, clean_env):
    """
    Port from YAML must survive host override.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.1")
    
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert ":11434" in spark_backend.base_url
    assert spark_backend.base_url == "http://10.0.0.1:11434"
