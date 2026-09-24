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
  Tests for the Router configuration loader. Pins the delivered contract:
  MainHost bind host/port and the Access CORS origin come from typed Gepetto
  config, retired ROUTER_* ENV and YAML runtime.host/runtime.port fail loud
  without leaking values, and the runtime target projects only the address.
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
import yaml

from Gepetto.config.errors import ConfigSourceError, ConfigValidationError
from Gepetto.EC.router.config.loader import RouterConfigError, load_config
from Gepetto.EC.router.config.schema import RouterConfig, RuntimeConfig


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


def _gepetto_bundle(
    tmp_path,
    router_port=8000,
    router_host="127.0.0.1",
    access_port=8100,
    access_host="127.0.0.1",
    runtime_target_host="127.0.0.1",
):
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
                "router": {"host": router_host, "port": router_port},
                "m2": {"host": "127.0.0.1", "port": 8200},
                "workerbee": {"host": "127.0.0.1", "port": 8300},
                "caddy": {"host": "127.0.0.1", "port": 8080},
            },
            "spark": {
                "endpoint": f"http://{runtime_target_host}:8000",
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


@pytest.mark.parametrize(
    "legacy_key",
    [
        "ROUTER_RUNTIME_PORT",
        "ROUTER_RUNTIME_HOST",
        "ROUTER_RUNTIME_CORS_ORIGINS",
        "ROUTER_UNKNOWN_SETTING",
    ],
)
def test_legacy_router_env_fails_loud_without_value_leak(
    test_config_path, monkeypatch, clean_env, legacy_key
):
    monkeypatch.setenv(legacy_key, "synthetic-secret-value")

    with pytest.raises(RouterConfigError) as raised:
        load_config(test_config_path)

    assert raised.value.source == "environment"
    assert legacy_key in str(raised.value)
    assert "synthetic-secret-value" not in str(raised.value)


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
  log_level: "info"
"""
    config_file = tmp_path / "router.yaml"
    config_file.write_text(config_content)
    return str(config_file)


def test_runtime_target_projects_backend(spark_config_path, clean_env):
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert spark_backend.base_url == "http://127.0.0.1:11434"


def test_runtime_target_endpoint_projects_backend(
    spark_config_path, monkeypatch, clean_env
):
    monkeypatch.setenv(
        "GEPETTO_SPARK_ENDPOINT", "http://192.168.50.197:8000"
    )
    
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert spark_backend.base_url == "http://192.168.50.197:11434"


def test_runtime_target_projection_ignores_other_backend(
    spark_config_path, monkeypatch, clean_env
):
    monkeypatch.setenv(
        "GEPETTO_SPARK_ENDPOINT", "http://192.168.50.197:8000"
    )

    config = load_config(spark_config_path)

    other_backend = [b for b in config.backends if b.id == "other-ollama"][0]
    assert other_backend.base_url == "http://127.0.0.1:11434"


def test_runtime_target_projection_preserves_backend_port(
    spark_config_path, monkeypatch, clean_env
):
    monkeypatch.setenv("GEPETTO_SPARK_ENDPOINT", "http://10.0.0.1:8000")
    
    config = load_config(spark_config_path)
    
    spark_backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert ":11434" in spark_backend.base_url
    assert spark_backend.base_url == "http://10.0.0.1:11434"


def test_retired_spark_host_env_cannot_change_backend(
    spark_config_path, monkeypatch, clean_env
):
    monkeypatch.setenv("GEPETTO_SPARK_HOST", "synthetic-secret-value")
    config = load_config(spark_config_path)
    backend = [b for b in config.backends if b.id == "spark-ollama"][0]
    assert backend.base_url == "http://127.0.0.1:11434"
    assert "synthetic-secret-value" not in repr(config)


# Port / CORS SSOT: config/runtime.json owns both, router.yaml carries neither.


@pytest.mark.parametrize(
    "yaml_topology",
    ['  host: "0.0.0.0"\n', "  port: 8000\n"],
)
def test_yaml_bind_topology_is_rejected(
    tmp_path, clean_env, yaml_topology
):
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=yaml_topology))
    with pytest.raises(RouterConfigError) as raised:
        load_config(str(yaml_file))
    assert raised.value.source == "router.yaml"
    assert "runtime.host" in str(raised.value) or "runtime.port" in str(raised.value)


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


def test_router_bind_host_comes_from_gepetto_config(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("GEPETTO_ROOT", str(_gepetto_bundle(tmp_path)))
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.host == "127.0.0.1"


def test_router_direct_entry_rejects_non_loopback_host(tmp_path, clean_env, monkeypatch):
    """BL-160 AC5: the Router entry reaches the typed MainHost validation."""
    monkeypatch.setenv(
        "GEPETTO_ROOT",
        str(_gepetto_bundle(tmp_path, router_host="0.0.0.0")),
    )
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    with pytest.raises(ConfigValidationError) as raised:
        load_config(str(yaml_file))
    assert [
        (issue.path, issue.kind) for issue in raised.value.issues
    ] == [("services.router.host", "value_error")]
    assert "GEPETTO_ROUTER_HOST" in raised.value.issues[0].message


def test_gepetto_env_override_moves_router_port(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("GEPETTO_ROUTER_PORT", "9003")
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(_MINIMAL_YAML.format(extra=""))
    assert load_config(str(yaml_file)).runtime.port == 9003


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


def test_invalid_yaml_cors_shape_is_not_reinterpreted(tmp_path, clean_env):
    yaml_file = tmp_path / "router.yaml"
    yaml_file.write_text(
        _MINIMAL_YAML.format(extra='  cors_origins: "http://not-a-list.test"\n')
    )
    with pytest.raises(RouterConfigError, match="must be a YAML list"):
        load_config(str(yaml_file))


def test_shipped_router_yaml_carries_no_bind_topology():
    """The tracked YAML cannot re-introduce MainHost bind truth."""
    from pathlib import Path

    shipped_path = Path(__file__).resolve().parent.parent / "config" / "router.yaml"
    shipped = yaml.safe_load(shipped_path.read_text(encoding="utf-8"))
    assert {"host", "port"}.isdisjoint(shipped["runtime"])


def test_runtime_schema_has_no_bind_defaults():
    assert RuntimeConfig.model_fields["host"].is_required()
    assert RuntimeConfig.model_fields["port"].is_required()


# --- Retired YAML runtimes-source shape ------------------------------------
#
# Before the Registry became profile authority, Router connectivity came from a
# `runtimes.yaml` that declared its own `spark:` block: host, SSH transport and
# scripts_dir. That source is retired, but its shape is spelled in YAML rather
# than in the dotted tokens the config-layer guard scans for, so it can survive
# untouched in a tracked file no test ever loads -- which is exactly how the
# `tests/fixtures/test_runtimes.yaml` fixture outlived the contract it encoded.

_ROUTER_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
_RETIRED_RUNTIMES_SOURCE_KEYS = ("spark", "runtimes")
_RETIRED_SPARK_TRANSPORT_KEYS = (
    "ssh", "scripts_dir", "host", "agent_port", "timeout_ms",
)


def _router_yaml_documents():
    for path in sorted(_ROUTER_ROOT.rglob("*.yaml")):
        yield path, yaml.safe_load(path.read_text(encoding="utf-8"))


def test_no_tracked_router_yaml_carries_the_retired_runtimes_source():
    """No Router YAML -- shipped config or fixture -- may re-declare it."""
    offenders = []
    for path, document in _router_yaml_documents():
        if not isinstance(document, dict):
            continue
        relative = path.relative_to(_ROUTER_ROOT.parents[2]).as_posix()
        for key in _RETIRED_RUNTIMES_SOURCE_KEYS:
            if key in document:
                offenders.append(f"{relative}: {key}")
        spark = document.get("spark")
        if isinstance(spark, dict):
            offenders.extend(
                f"{relative}: spark.{key}"
                for key in _RETIRED_SPARK_TRANSPORT_KEYS
                if key in spark
            )
    assert offenders == []


def test_every_tracked_router_yaml_is_a_loadable_router_config():
    """An orphan YAML nobody loads is where a retired contract hides.

    Every tracked Router YAML must be either the shipped router.yaml or a
    fixture the loader still accepts, so a stale source shape cannot sit in the
    tree unexercised.
    """
    for path, document in _router_yaml_documents():
        assert isinstance(document, dict), path
        assert set(document) <= {"backends", "engines", "runtime", "health"}, path
        assert "runtime" in document, path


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
  log_level: "info"
{extra}"""


# === BL-149 AP-3: a duplicate key reaches the router's own YAML translation ===

def test_duplicate_key_is_reported_as_invalid_yaml(tmp_path, clean_env):
    """Owner semantics unchanged: `yaml.YAMLError` still becomes `ValueError`.

    The duplicate used to slip past the `except yaml.YAMLError` clause entirely
    because `safe_load` never raised. It now arrives through that same clause
    and needs no new handler.
    """
    p = tmp_path / "router.yaml"
    p.write_text(
        "backends: []\n"
        "engines: []\n"
        "backends: [{name: sneaky}]\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Invalid YAML syntax") as excinfo:
        load_config(str(p))
    assert "duplicate key 'backends'" in str(excinfo.value)
