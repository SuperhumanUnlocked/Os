# ---
# Header_Standard: "V1.4"
# Title: "Spark-Endpoint Defaulted-Warning Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Config.Tests"
# FilePath: "Gepetto/config/tests/test_spark_defaulted.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for BL-062 AP-3.5d-warn spark-endpoint defaulted detection:
#   provenance-based (override present -> quiet; no override + loopback base ->
#   warn), so a legitimately loopback-local Spark override is not flagged.
# DocID: "a1b2c3d4e5f6789001config0spark001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Config.Loader"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``loader.spark_endpoint_is_defaulted`` / ``spark_defaulted_warning``."""
from __future__ import annotations

import json

import pytest

from Gepetto.config.loader import (
    SPARK_DEFAULTED_WARNING,
    _spark_endpoint_host,
    spark_defaulted_warning,
    spark_endpoint_is_defaulted,
    warn_if_spark_defaulted,
)


@pytest.fixture(autouse=True)
def _clear_spark_env(monkeypatch):
    """Every test starts with no Spark ENV override unless it sets one."""
    monkeypatch.delenv("GEPETTO_SPARK_ENDPOINT", raising=False)
    monkeypatch.delenv("GEPETTO_SPARK_HOST", raising=False)


def _bundle(tmp_path, *, base_endpoint="http://127.0.0.1:8000", local=None):
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    (cfg_dir / "runtime.json").write_text(
        json.dumps({"spark": {"endpoint": base_endpoint}}), encoding="utf-8"
    )
    if local is not None:
        (cfg_dir / "runtime.local.json").write_text(
            json.dumps(local), encoding="utf-8"
        )
    return tmp_path


class TestHostParse:
    @pytest.mark.parametrize("url,host", [
        ("http://127.0.0.1:8000", "127.0.0.1"),
        ("http://[::1]:8000", "::1"),
        ("http://localhost:8000", "localhost"),
        ("http://192.168.50.151:8000", "192.168.50.151"),
        ("garbage", ""),
        ("", ""),
    ])
    def test_host_extraction(self, url, host):
        assert _spark_endpoint_host(url) == host


class TestDefaultedDetection:
    def test_loopback_base_no_override_is_defaulted(self, tmp_path):
        b = _bundle(tmp_path)  # 127.0.0.1 base, no local, no ENV
        assert spark_endpoint_is_defaulted(b) is True

    def test_env_endpoint_override_is_quiet(self, tmp_path, monkeypatch):
        b = _bundle(tmp_path)
        monkeypatch.setenv("GEPETTO_SPARK_ENDPOINT", "http://192.168.50.151:8000")
        assert spark_endpoint_is_defaulted(b) is False

    def test_env_host_override_is_quiet(self, tmp_path, monkeypatch):
        b = _bundle(tmp_path)
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        assert spark_endpoint_is_defaulted(b) is False

    def test_local_endpoint_override_is_quiet(self, tmp_path):
        b = _bundle(tmp_path, local={"spark": {"endpoint": "http://10.0.0.9:8000"}})
        assert spark_endpoint_is_defaulted(b) is False

    def test_local_loopback_override_is_quiet(self, tmp_path):
        """A deliberate local-Spark override to loopback must NOT warn."""
        b = _bundle(tmp_path, local={"spark": {"endpoint": "http://127.0.0.1:8000"}})
        assert spark_endpoint_is_defaulted(b) is False

    def test_local_host_key_override_is_quiet(self, tmp_path):
        b = _bundle(tmp_path, local={"spark": {"host": "192.168.50.151"}})
        assert spark_endpoint_is_defaulted(b) is False

    def test_local_without_spark_still_defaulted(self, tmp_path):
        b = _bundle(tmp_path, local={"services": {"router": {"port": 8000}}})
        assert spark_endpoint_is_defaulted(b) is True

    def test_non_loopback_base_not_defaulted(self, tmp_path):
        """A future non-loopback committed default must not falsely warn."""
        b = _bundle(tmp_path, base_endpoint="http://192.168.50.151:8000")
        assert spark_endpoint_is_defaulted(b) is False

    def test_ipv6_loopback_base_is_defaulted(self, tmp_path):
        b = _bundle(tmp_path, base_endpoint="http://[::1]:8000")
        assert spark_endpoint_is_defaulted(b) is True


class TestWarningSurface:
    def test_warning_returned_when_defaulted(self, tmp_path):
        b = _bundle(tmp_path)
        assert spark_defaulted_warning(b) == SPARK_DEFAULTED_WARNING
        assert "SPARK_ENDPOINT_DEFAULTED" in SPARK_DEFAULTED_WARNING

    def test_no_warning_when_provisioned(self, tmp_path):
        b = _bundle(tmp_path, local={"spark": {"endpoint": "http://10.0.0.9:8000"}})
        assert spark_defaulted_warning(b) is None

    def test_warn_if_defaulted_logs(self, tmp_path, caplog):
        b = _bundle(tmp_path)
        with caplog.at_level("WARNING"):
            msg = warn_if_spark_defaulted(b)
        assert msg == SPARK_DEFAULTED_WARNING
        assert any("SPARK_ENDPOINT_DEFAULTED" in r.message for r in caplog.records)

    def test_warning_is_ascii(self):
        SPARK_DEFAULTED_WARNING.encode("ascii")  # raises if non-ASCII
