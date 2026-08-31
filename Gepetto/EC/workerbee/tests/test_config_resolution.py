# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker Bee config resolution"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ConfigResolution"
# FilePath: "Gepetto/EC/workerbee/tests/test_config_resolution.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   S5 resolves listen port and S1/vLLM base URLs through the config loader only.
#   Covers the three-layer precedence: committed defaults, runtime.local.json, ENV.
#   No sockets are opened.
# DocID: "wb-tests-config-resolution-001"
# Visibility: "Visible"
# ---

"""S5 config resolution — defaults, runtime.local.json, and ENV precedence."""

import json
import os

import pytest

from Gepetto.config.errors import ConfigSourceError

from Gepetto.EC.workerbee.http_adapter import (
    _listen_port,
    _load_urls_from_config,
)

# Mirrors the committed config/runtime.json values so a drift in either surfaces
# as a failure here rather than at service start.
_BASE = {
    "paths": {
        "logs_dir": "var/log", "data_dir": "var/data",
        "caddy_bin": "EC/caddy/caddy.exe", "caddyfile": "EC/caddy/Caddyfile",
        "ui_root": "EC/ui",
    },
    "services": {
        "access": {"host": "127.0.0.1", "port": 8100},
        "router": {"host": "127.0.0.1", "port": 8000},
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
}


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """Isolated bundle root wired in via GEPETTO_ROOT, with no GEPETTO_* leakage."""
    for key in [k for k in os.environ if k.startswith("GEPETTO_")]:
        monkeypatch.delenv(key, raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "runtime.json").write_text(json.dumps(_BASE), encoding="utf-8")
    monkeypatch.setenv("GEPETTO_ROOT", str(tmp_path))
    return tmp_path


def _write_local(bundle, payload):
    (bundle / "config" / "runtime.local.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


class TestDefaults:
    def test_listen_port_is_todays_value(self, bundle):
        assert _listen_port() == 8300

    def test_s1_url_is_todays_value(self, bundle):
        assert _load_urls_from_config()[0] == "http://127.0.0.1:8100"

    def test_vllm_url_follows_spark_host(self, bundle):
        assert _load_urls_from_config()[1] == "http://127.0.0.1:8001/v1"

    def test_unreadable_bundle_fails_with_named_source_error(self, bundle, monkeypatch):
        monkeypatch.setenv("GEPETTO_ROOT", str(bundle / "nope"))
        with pytest.raises(ConfigSourceError):
            _listen_port()


class TestLocalFileOverride:
    def test_local_wins_over_default_port(self, bundle):
        _write_local(bundle, {"services": {"workerbee": {"port": 9300}}})
        assert _listen_port() == 9300

    def test_local_wins_over_default_s1_url(self, bundle):
        _write_local(bundle, {"services": {"access": {"host": "127.0.0.1", "port": 9100}}})
        assert _load_urls_from_config()[0] == "http://127.0.0.1:9100"

    def test_local_spark_endpoint_moves_vllm_url(self, bundle):
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        assert _load_urls_from_config()[1] == "http://192.168.50.151:8001/v1"


class TestEnvOverride:
    def test_env_wins_over_local_port(self, bundle, monkeypatch):
        _write_local(bundle, {"services": {"workerbee": {"port": 9300}}})
        monkeypatch.setenv("GEPETTO_WORKERBEE_PORT", "9999")
        assert _listen_port() == 9999

    def test_env_wins_over_local_s1_url(self, bundle, monkeypatch):
        _write_local(bundle, {"services": {"access": {"host": "127.0.0.1", "port": 9100}}})
        monkeypatch.setenv("GEPETTO_ACCESS_HOST", "10.4.4.4")
        monkeypatch.setenv("GEPETTO_ACCESS_PORT", "9101")
        assert _load_urls_from_config()[0] == "http://10.4.4.4:9101"

    def test_env_spark_endpoint_moves_vllm_url(self, bundle, monkeypatch):
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        monkeypatch.setenv("GEPETTO_SPARK_ENDPOINT", "http://10.0.0.1:8000")
        assert _load_urls_from_config()[1] == "http://10.0.0.1:8001/v1"
