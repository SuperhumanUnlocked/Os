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
  - "pip:pytest"
---
"""

import json
import os

import pytest

from Gepetto.config.errors import ConfigSourceError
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
  cors_origins: ["http://127.0.0.1:8100"]
  log_level: "info"
"""
    config_file = tmp_path / "router.yaml"
    config_file.write_text(config_content)
    return str(config_file)


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for key in list(os.environ.keys()):
        if key.startswith("ROUTER_") or key.startswith("GEPETTO_"):
            monkeypatch.delenv(key, raising=False)
    # The loader now sources runtime.port / the Access CORS origin from the
    # Gepetto config layer; pin it to a bundle carrying the committed defaults
    # so these tests never depend on the machine's runtime.local.json.
    monkeypatch.setenv("GEPETTO_ROOT", str(_gepetto_bundle(tmp_path)))


def _gepetto_bundle(tmp_path, router_port=8000, access_port=8100, access_host="127.0.0.1"):
    """Valid typed MainHost bundle with caller-selected topology facts."""
    root = tmp_path / f"bundle-{router_port}-{access_host}-{access_port}"
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "runtime.json").write_text(
        json.dumps({
            "paths": {
                "logs_dir": "var/log", "data_dir": "var/data",
                "caddy_bin": "EC/caddy/caddy.exe",
                "caddyfile": "EC/caddy/Caddyfile", "ui_root": "EC/ui",
            },
            "services": {
                "access": {"host": access_host, "port": access_port},
                "router": {"host": "127.0.0.1", "port": router_port},
                "m2": {"host": "127.0.0.1", "port": 8200},
                "workerbee": {"host": "127.0.0.1", "port": 8300},
                "caddy": {"host": "127.0.0.1", "port": 8080},
            },
            "spark": {
                "endpoint": "http://127.0.0.1:8000", "host": "127.0.0.1",
                "timeout_ms": 5000, "agent_port": 8000,
                "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 30},
            },
            "ollama": {
                "endpoint": "http://127.0.0.1:11434",
                "health_url": "http://127.0.0.1:11434/api/tags",
            },
            "ui": {"open_browser": True},
        }),
        encoding="utf-8",
    )
    return root


# Env > YAML > Default precedence

def test_env_overrides_yaml_over_defaults(test_config_path, monkeypatch, clean_env):
    """ROUTER_RUNTIME_PORT env overrides YAML value — Env > YAML > Default precedence."""
    monkeypatch.setenv("ROUTER_RUNTIME_PORT", "9999")
    
    config = load_config(test_config_path)
    
    assert config.runtime.port == 9999, "Env var must override YAML value"

    assert config.runtime.host == "127.0.0.1"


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


def test_config_raises_on_missing_file(clean_env):
    with pytest.raises(FileNotFoundError):
        load_config("nonexistent.yaml")


def test_config_raises_on_invalid_yaml(tmp_path, clean_env):
    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("backends: [invalid: yaml: syntax")
    
    with pytest.raises(ValueError):
        load_config(str(bad_yaml))


def test_config_validates_required_fields(tmp_path, clean_env):
    incomplete_yaml = tmp_path / "incomplete.yaml"
    incomplete_yaml.write_text("""
backends: []
engines: []
# Missing runtime section entirely
""")
    
    with pytest.raises(ValueError):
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

  - id: other-ollama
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
    GEPETTO_SPARK_HOST must NOT affect non-spark backends (explicit ID match).
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.197")

    config = load_config(spark_config_path)

    other_backend = [b for b in config.backends if b.id == "other-ollama"][0]
    assert other_backend.base_url == "http://127.0.0.1:11434"


def test_spark_host_preserves_port(spark_config_path, monkeypatch, clean_env):
    """
    Port from YAML must survive host override.
    """
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.1")
    
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert ":11434" in spark_backend.base_url
    assert spark_backend.base_url == "http://10.0.0.1:11434"


# Port / CORS SSOT: config/runtime.json owns both, router.yaml carries neither.


def test_port_comes_from_gepetto_config_not_yaml(tmp_path, clean_env, monkeypatch):
    """A router.yaml port literal is ignored; the config layer decides."""
    monkeypatch.setenv("GEPETTO_ROOT", str(_gepetto_bundle(tmp_path, router_port=9001)))
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra="  port: 8000\n"))
    assert load_config(str(yaml_file)).runtime.port == 9001


def test_unreachable_config_layer_is_a_named_failure(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("GEPETTO_ROOT", str(tmp_path / "no-bundle"))
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    with pytest.raises(ConfigSourceError):
        load_config(str(yaml_file))


def test_local_override_moves_router_port(tmp_path, clean_env, monkeypatch):
    bundle = _gepetto_bundle(tmp_path)
    (bundle / "config" / "runtime.local.json").write_text(
        json.dumps({"services": {"router": {"port": 9002}}}), encoding="utf-8"
    )
    monkeypatch.setenv("GEPETTO_ROOT", str(bundle))
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.port == 9002


def test_gepetto_env_override_moves_router_port(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("GEPETTO_ROUTER_PORT", "9003")
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.port == 9003


def test_router_env_still_wins_over_config_layer(tmp_path, clean_env, monkeypatch):
    """Documented precedence: ROUTER_* env beats every config source."""
    monkeypatch.setenv("GEPETTO_ROUTER_PORT", "9003")
    monkeypatch.setenv("ROUTER_RUNTIME_PORT", "9004")
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.port == 9004


def test_cors_origin_derived_from_access_service(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv(
        "GEPETTO_ROOT",
        str(_gepetto_bundle(tmp_path, access_host="10.0.0.5", access_port=9100)),
    )
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.cors_origins == ["http://10.0.0.5:9100"]


def test_cors_does_not_mask_an_unreachable_config_layer(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("GEPETTO_ROOT", str(tmp_path / "no-bundle"))
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    with pytest.raises(ConfigSourceError):
        load_config(str(yaml_file))


def test_yaml_cors_entries_kept_as_extras(tmp_path, clean_env):
    """router.yaml may still list EXTRA origins; the derived one leads."""
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(
        _MINIMAL_YAML.format(extra='  cors_origins: ["http://extra.test"]\n')
    )
    origins = load_config(str(yaml_file)).runtime.cors_origins
    assert origins == ["http://127.0.0.1:8100", "http://extra.test"]


def test_shipped_router_yaml_carries_no_port_or_cors_literal():
    """The tracked YAML must not re-introduce a second port source."""
    from pathlib import Path

    shipped = (
        Path(__file__).resolve().parent.parent / "config" / "router.yaml"
    ).read_text(encoding="utf-8")
    runtime_block = shipped.split("runtime:", 1)[1].split("\nhealth:", 1)[0]
    assert "port:" not in runtime_block
    assert "cors_origins" not in runtime_block


_MINIMAL_YAML = """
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
  log_level: "info"
{extra}"""
