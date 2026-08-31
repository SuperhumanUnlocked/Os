# ---
# Header_Standard: "V1.4"
# Title: "M2 config resolution"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.ServiceConfig"
# FilePath: "Gepetto/M2/tests/test_service_config.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   M2 resolves listen port, peer URLs and Spark host through the config loader
#   only. Covers the three-layer precedence: committed defaults, runtime.local.json,
#   ENV. No sockets are opened.
# DocID: "m2-tests-service-config-001"
# Visibility: "Visible"
# ---

"""M2 config resolution — defaults, runtime.local.json, and ENV precedence."""

import json
import os

import pytest

from Gepetto.config.errors import ConfigSourceError

from Gepetto.M2.service import (
    _get_spark_host,
    _listen_port,
    _load_service_urls,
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
        assert _listen_port() == 8200

    def test_peer_urls_are_todays_values(self, bundle):
        s5, s2, _ = _load_service_urls()
        assert (s5, s2) == ("http://127.0.0.1:8300", "http://127.0.0.1:8000")

    def test_agent_url_from_spark_endpoint(self, bundle):
        assert _load_service_urls()[2] == "http://127.0.0.1:8000"

    def test_spark_host_is_loopback(self, bundle):
        assert _get_spark_host() == "127.0.0.1"

    def test_unreadable_bundle_fails_with_named_source_error(self, bundle, monkeypatch):
        monkeypatch.setenv("GEPETTO_ROOT", str(bundle / "nope"))
        with pytest.raises(ConfigSourceError):
            _listen_port()


class TestLocalFileOverride:
    def test_local_wins_over_default_port(self, bundle):
        _write_local(bundle, {"services": {"m2": {"port": 9200}}})
        assert _listen_port() == 9200

    def test_local_wins_over_default_peer_urls(self, bundle):
        _write_local(bundle, {"services": {
            "workerbee": {"host": "127.0.0.1", "port": 9300},
            "router": {"host": "127.0.0.1", "port": 9000},
        }})
        s5, s2, _ = _load_service_urls()
        assert s5 == "http://127.0.0.1:9300"
        assert s2 == "http://127.0.0.1:9000"

    def test_endpoint_only_override_is_not_shadowed_by_default_host(self, bundle):
        """spark.host keeps its loopback default; the real host must still win."""
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        assert _get_spark_host() == "192.168.50.151"


class TestEnvOverride:
    def test_env_wins_over_local_port(self, bundle, monkeypatch):
        _write_local(bundle, {"services": {"m2": {"port": 9200}}})
        monkeypatch.setenv("GEPETTO_M2_PORT", "9999")
        assert _listen_port() == 9999

    def test_env_wins_over_local_peer_url(self, bundle, monkeypatch):
        _write_local(bundle, {"services": {"workerbee": {"host": "127.0.0.1", "port": 9300}}})
        monkeypatch.setenv("GEPETTO_WORKERBEE_HOST", "10.5.5.5")
        monkeypatch.setenv("GEPETTO_WORKERBEE_PORT", "9301")
        assert _load_service_urls()[0] == "http://10.5.5.5:9301"

    def test_env_wins_over_local_spark_endpoint(self, bundle, monkeypatch):
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.1")
        assert _get_spark_host() == "10.0.0.1"

    def test_env_spark_endpoint_reaches_agent_url(self, bundle, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_ENDPOINT", "http://10.0.0.1:8000/")
        assert _load_service_urls()[2] == "http://10.0.0.1:8000"
