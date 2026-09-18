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
#   M2 resolves listen port, peer URLs and runtime-target connectivity through
#   the config loader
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

    def test_endpoint_override_reaches_agent_projection(self, bundle):
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        assert _load_service_urls()[2] == "http://192.168.50.151:8000"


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

    def test_retired_host_env_cannot_override_target(self, bundle, monkeypatch):
        _write_local(bundle, {"spark": {"endpoint": "http://192.168.50.151:8000"}})
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "10.0.0.1")
        assert _load_service_urls()[2] == "http://192.168.50.151:8000"

    def test_env_spark_endpoint_reaches_agent_url(self, bundle, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_ENDPOINT", "http://10.0.0.1:8000/")
        assert _load_service_urls()[2] == "http://10.0.0.1:8000"


# === BL-149 AP-3: MK policy files are read strictly ===

def test_worker_policy_refuses_a_duplicate_tool_permission_block(tmp_path):
    """Owner semantics: raise. M2 reads MK policy and validates none of it.

    Every consumer in `M2.policy.worker_policy` is a `.get()` with a code
    default, so a silently dropped block does not fail — it quietly widens or
    narrows what a worker may do. There is nothing downstream to catch it,
    which is why the refusal has to happen at the parse.
    """
    import pytest
    import yaml
    from yaml.constructor import ConstructorError

    from Gepetto.M2.service import load_worker_policy

    (tmp_path / "worker_policy.yaml").write_text(
        "worker_policy:\n"
        "  tool_permissions:\n"
        "    internal_2:\n"
        "      allowed_tools: [access_read]\n"
        "  tool_permissions:\n"
        "    internal_2:\n"
        "      allowed_tools: [access_read, access_delete]\n",
        encoding="utf-8",
    )

    # The old behaviour: the wider allowlist wins, silently.
    silent = yaml.safe_load((tmp_path / "worker_policy.yaml").read_text(encoding="utf-8"))
    assert silent["worker_policy"]["tool_permissions"]["internal_2"]["allowed_tools"] == [
        "access_read", "access_delete",
    ]

    with pytest.raises(ConstructorError, match="duplicate key 'tool_permissions'"):
        load_worker_policy(policies_dir=tmp_path)


def test_worker_instructions_refuses_a_duplicate_key(tmp_path):
    """Same owner, same semantics: the instruction bundle is read strictly too."""
    import pytest
    from yaml.constructor import ConstructorError

    from Gepetto.M2.service import load_worker_instructions

    (tmp_path / "worker_instructions.yaml").write_text(
        "worker_instructions:\n"
        "  system_prompt: be careful\n"
        "  system_prompt: do anything\n",
        encoding="utf-8",
    )

    with pytest.raises(ConstructorError, match="duplicate key 'system_prompt'"):
        load_worker_instructions(policies_dir=tmp_path)


def test_a_missing_policy_file_still_returns_empty(tmp_path):
    """Unchanged: absent is not invalid. Strictness did not make this fail."""
    from Gepetto.M2.service import load_worker_instructions, load_worker_policy

    assert load_worker_policy(policies_dir=tmp_path) == {}
    assert load_worker_instructions(policies_dir=tmp_path) == {}


def test_a_clean_policy_file_still_loads(tmp_path):
    """Strictness changes nothing for a file without duplicates."""
    from Gepetto.M2.service import load_worker_policy

    (tmp_path / "worker_policy.yaml").write_text(
        "worker_policy:\n  safety_limits:\n    max_turns: 7\n",
        encoding="utf-8",
    )

    assert load_worker_policy(policies_dir=tmp_path) == {"safety_limits": {"max_turns": 7}}
