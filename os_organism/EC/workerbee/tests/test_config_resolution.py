"""S5 config resolution — the Worker's own selection from the resolved config.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""

import json
import os

import pytest

from os_organism.config.errors import ConfigSourceError
from os_organism.EC.workerbee.http_adapter import (
    _listen_port,
    _load_urls_from_config,
)

pytestmark = pytest.mark.tier_b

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
        "endpoint": "http://127.0.0.1:8000",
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
    """Isolated bundle root wired in via OS_ORGANISM_ROOT, with no OS_ORGANISM_* leakage."""
    for key in [k for k in os.environ if k.startswith("OS_ORGANISM_")]:
        monkeypatch.delenv(key, raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "runtime.json").write_text(json.dumps(_BASE), encoding="utf-8")
    monkeypatch.setenv("OS_ORGANISM_ROOT", str(tmp_path))
    return tmp_path


class TestDefaults:
    @pytest.mark.parametrize("read,expected", [
        pytest.param(_listen_port, 8300, id="listen_port_is_todays_value"),
        pytest.param(lambda: _load_urls_from_config()[0], "http://127.0.0.1:8100",
                     id="s1_url_is_todays_value"),
        pytest.param(lambda: _load_urls_from_config()[1], "http://127.0.0.1:8001/v1",
                     id="vllm_url_follows_runtime_target_endpoint"),
    ])
    def test_listen_port_is_todays_value(self, bundle, read, expected):
        assert read() == expected

    def test_unreadable_bundle_fails_with_named_source_error(self, bundle, monkeypatch):
        monkeypatch.setenv("OS_ORGANISM_ROOT", str(bundle / "nope"))
        with pytest.raises(ConfigSourceError):
            _listen_port()
