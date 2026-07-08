"""
---
Header_Standard: "V1.4"
Title: "Config Loader Tests"
DocType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.ConfigLoaderTests"
FilePath: "Gepetto/EC/router/tests/test_config_loader.py"
Layer: "Validation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Tests for configuration loader. Validates Env > YAML > Default precedence,
  JSON parsing for whitelisted keys, and error handling.
DocID: "def1234567890a1b2c3d4e5f67890abcd"
Visibility: "Visible"
Calls:
  - "Gepetto.EC.Router.ConfigLoader"
  - "Gepetto.EC.Router.ConfigSchema"
DependsOn:
  - "pip:pytest@7.4.0"
---
"""

import os
import pytest
from Gepetto.EC.router.config.loader import load_config
from Gepetto.EC.router.config.schema import RouterConfig


@pytest.fixture
def test_config_path(tmp_path):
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
    for key in list(os.environ.keys()):
        if key.startswith("ROUTER_"):
            monkeypatch.delenv(key, raising=False)


# Env > YAML > Default precedence

def test_env_overrides_yaml_over_defaults(test_config_path, monkeypatch, clean_env):
    """ROUTER_RUNTIME_PORT env overrides YAML value — Env > YAML > Default precedence."""
    monkeypatch.setenv("ROUTER_RUNTIME_PORT", "9999")
    
    config = load_config(test_config_path)
    
    assert config.runtime.port == 9999, "Env var must override YAML value"
    
    assert config.runtime.host == "127.0.0.1"
    assert config.runtime.default_engine == "test-engine"


# JSON parsing: whitelisted keys only

def test_cors_origins_json_parsed_only_when_whitelisted(test_config_path, monkeypatch, clean_env):
    """cors_origins (whitelisted) env parsed as JSON list, not string."""
    origins_json = '["http://example.com", "http://test.com"]'
    monkeypatch.setenv("ROUTER_RUNTIME_CORS_ORIGINS", origins_json)
    
    config = load_config(test_config_path)
    
    assert isinstance(config.runtime.cors_origins, list), "cors_origins must be a list"
    assert len(config.runtime.cors_origins) == 2
    assert "http://example.com" in config.runtime.cors_origins
    assert "http://test.com" in config.runtime.cors_origins


def test_non_whitelisted_env_not_json_parsed(test_config_path, monkeypatch, clean_env):
    """Non-whitelisted env vars stay literal strings — not JSON-parsed."""
    json_like_string = '["invalid", "json"]'
    monkeypatch.setenv("ROUTER_RUNTIME_HOST", json_like_string)
    
    config = load_config(test_config_path)
    
    assert config.runtime.host == json_like_string, "Non-whitelisted keys must NOT be JSON parsed"


def test_config_loads_from_yaml(test_config_path, clean_env):
    config = load_config(test_config_path)
    
    assert isinstance(config, RouterConfig)
    
    # backends
    assert len(config.backends) == 1
    assert config.backends[0].id == "test-backend"
    assert config.backends[0].base_url == "http://127.0.0.1:11434"
    
    # engines
    assert len(config.engines) == 1
    assert config.engines[0].id == "test-engine"
    assert config.engines[0].model == "test-model:7b"
    
    # runtime
    assert config.runtime.host == "127.0.0.1"
    assert config.runtime.port == 8000
    assert config.runtime.default_engine == "test-engine"


def test_config_raises_on_missing_file(clean_env):
    with pytest.raises(FileNotFoundError):
        load_config("nonexistent.yaml")


def test_config_raises_on_invalid_yaml(tmp_path, clean_env):
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("backends: [invalid: yaml: syntax")
    
    with pytest.raises(Exception):  # Could be yaml.YAMLError or similar
        load_config(str(bad_yaml))


def test_config_validates_required_fields(tmp_path, clean_env):
    incomplete_yaml = tmp_path / "incomplete.yaml"
    incomplete_yaml.write_text("""
backends: []
engines: []
# Missing runtime section entirely
""")
    
    with pytest.raises(Exception):  # Pydantic ValidationError
        load_config(str(incomplete_yaml))


@pytest.fixture
def spark_config_path(tmp_path):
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
