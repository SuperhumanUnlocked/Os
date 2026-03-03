# ---
# Header_Standard: "V1.4"
# Title: "Config Loader Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Config.LoaderTests"
# FilePath: "Gepetto/config/tests/test_loader.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-03-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for the Gepetto config loader module."
# Version: "0.1.0"
# DocID: "a1b2c3d4e5f6789001config0test0001"
# Visibility: "Visible"
# Calls: ["Gepetto.Config.Loader"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---

"""
Purpose: Unit tests for Gepetto config loader.
Run: cd D:/ai/Gepetto && python -m pytest config/tests/test_loader.py -v
Dependencies: pytest
"""

import json
import os
import sys
from pathlib import Path

import pytest

# Ensure Gepetto package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from Gepetto.config.loader import (
    ENV_ABSOLUTE_ONLY,
    ENV_OVERRIDES,
    _deep_merge,
    _get_nested,
    _set_nested,
    load_config,
    print_resolved_config,
    resolve_bundle_root,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def bundle_root(tmp_path):
    """Create a minimal BundleRoot with marker file."""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    runtime = {
        "paths": {
            "logs_dir": "var/log",
            "data_dir": "var/data",
            "ui_root": "System/ui",
        },
        "services": {
            "access": {"host": "127.0.0.1", "port": 8100},
            "router": {"host": "127.0.0.1", "port": 8000},
            "caddy": {"host": "127.0.0.1", "port": 8080},
        },
        "spark": {
            "endpoint": "http://192.168.50.197:8000",
            "timeout_ms": 5000,
        },
        "workspace_root": "",
        "ui": {"open_browser": True},
    }
    (config_dir / "runtime.json").write_text(
        json.dumps(runtime, indent=2), encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def clean_env():
    """Remove all GEPETTO_ env vars for test isolation."""
    saved = {}
    for key in list(os.environ.keys()):
        if key.startswith("GEPETTO_"):
            saved[key] = os.environ.pop(key)
    yield
    # Restore
    for key in list(os.environ.keys()):
        if key.startswith("GEPETTO_"):
            del os.environ[key]
    os.environ.update(saved)


# ---------------------------------------------------------------------------
# BundleRoot Resolution
# ---------------------------------------------------------------------------
class TestBundleRootResolution:
    def test_resolve_from_marker(self, bundle_root, clean_env):
        """BundleRoot found by walking up from config dir."""
        start = bundle_root / "config"
        result = resolve_bundle_root(start_path=start)
        assert result == bundle_root.resolve()

    def test_resolve_via_env(self, bundle_root, clean_env):
        """GEPETTO_ROOT env var takes priority."""
        os.environ["GEPETTO_ROOT"] = str(bundle_root)
        result = resolve_bundle_root(start_path=Path("/nonexistent"))
        assert result == bundle_root.resolve()

    def test_resolve_env_invalid_path(self, tmp_path, clean_env):
        """GEPETTO_ROOT pointing to dir without marker -> error."""
        os.environ["GEPETTO_ROOT"] = str(tmp_path)
        with pytest.raises(FileNotFoundError, match="GEPETTO_ROOT"):
            resolve_bundle_root()

    def test_resolve_no_marker_found(self, tmp_path, clean_env):
        """No marker anywhere -> error."""
        with pytest.raises(FileNotFoundError, match="BundleRoot not found"):
            resolve_bundle_root(start_path=tmp_path)


# ---------------------------------------------------------------------------
# Deep Merge
# ---------------------------------------------------------------------------
class TestDeepMerge:
    def test_simple_override(self):
        base = {"a": 1, "b": 2}
        override = {"b": 99}
        result = _deep_merge(base, override)
        assert result == {"a": 1, "b": 99}

    def test_nested_merge(self):
        base = {"services": {"access": {"host": "127.0.0.1", "port": 8100}}}
        override = {"services": {"access": {"port": 9999}}}
        result = _deep_merge(base, override)
        assert result["services"]["access"]["host"] == "127.0.0.1"
        assert result["services"]["access"]["port"] == 9999

    def test_skip_comment_keys(self):
        base = {"a": 1}
        override = {"_comment": "should be ignored", "a": 2}
        result = _deep_merge(base, override)
        assert "_comment" not in result
        assert result["a"] == 2

    def test_does_not_mutate_base(self):
        base = {"nested": {"val": 1}}
        override = {"nested": {"val": 2}}
        _deep_merge(base, override)
        assert base["nested"]["val"] == 1


# ---------------------------------------------------------------------------
# Nested Dict Helpers
# ---------------------------------------------------------------------------
class TestNestedHelpers:
    def test_set_nested(self):
        d = {"services": {"access": {"port": 8100}}}
        _set_nested(d, "services.access.port", 9999)
        assert d["services"]["access"]["port"] == 9999

    def test_set_nested_creates_intermediate(self):
        d = {}
        _set_nested(d, "a.b.c", 42)
        assert d["a"]["b"]["c"] == 42

    def test_get_nested(self):
        d = {"services": {"access": {"port": 8100}}}
        assert _get_nested(d, "services.access.port") == 8100

    def test_get_nested_missing(self):
        d = {"a": 1}
        assert _get_nested(d, "a.b.c", default="nope") == "nope"


# ---------------------------------------------------------------------------
# Config Loading
# ---------------------------------------------------------------------------
class TestLoadConfig:
    def test_load_base_only(self, bundle_root, clean_env):
        """Load with only runtime.json present."""
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["port"] == 8100
        assert config["spark"]["endpoint"] == "http://192.168.50.197:8000"
        assert config["_bundle_root"] == str(bundle_root.resolve())

    def test_load_with_local_override(self, bundle_root, clean_env):
        """runtime.local.json overrides base values."""
        local = {"services": {"access": {"port": 9999}}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")

        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["port"] == 9999
        # Other values preserved
        assert config["services"]["router"]["port"] == 8000

    def test_env_override_port(self, bundle_root, clean_env):
        """ENV variable overrides config value."""
        os.environ["GEPETTO_ACCESS_PORT"] = "7777"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["port"] == 7777

    def test_env_override_string(self, bundle_root, clean_env):
        """ENV string override works."""
        os.environ["GEPETTO_SPARK_ENDPOINT"] = "http://10.0.0.1:9000"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["spark"]["endpoint"] == "http://10.0.0.1:9000"

    def test_env_override_invalid_type(self, bundle_root, clean_env):
        """Invalid ENV value type -> clear error."""
        os.environ["GEPETTO_ACCESS_PORT"] = "not_a_number"
        with pytest.raises(ValueError, match="GEPETTO_ACCESS_PORT"):
            load_config(bundle_root=bundle_root)

    def test_env_override_host(self, bundle_root, clean_env):
        """Host ENV override works."""
        os.environ["GEPETTO_ACCESS_HOST"] = "0.0.0.0"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["host"] == "0.0.0.0"

    def test_env_ui_root_absolute_only(self, bundle_root, clean_env):
        """GEPETTO_UI_ROOT must be absolute, relative -> error."""
        os.environ["GEPETTO_UI_ROOT"] = "relative/path"
        with pytest.raises(ValueError, match="absolute path"):
            load_config(bundle_root=bundle_root)

    def test_env_ui_root_absolute_accepted(self, bundle_root, clean_env):
        """GEPETTO_UI_ROOT with absolute path works."""
        abs_path = str(bundle_root / "custom" / "ui")
        os.environ["GEPETTO_UI_ROOT"] = abs_path
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["paths"]["ui_root"] == abs_path

    def test_missing_runtime_json(self, tmp_path, clean_env):
        """No runtime.json -> FileNotFoundError."""
        (tmp_path / "config").mkdir()
        with pytest.raises(FileNotFoundError, match="runtime.json"):
            load_config(bundle_root=tmp_path)

    def test_local_json_optional(self, bundle_root, clean_env):
        """No runtime.local.json -> no error, base config returned."""
        # bundle_root fixture has no local file by default
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["port"] == 8100

    def test_workspace_root_default(self, bundle_root, clean_env):
        """Empty workspace_root defaults to BundleRoot parent."""
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["workspace_root"] == str(bundle_root.resolve().parent)

    def test_workspace_root_explicit(self, bundle_root, clean_env):
        """Explicit workspace_root is preserved."""
        local = {"workspace_root": "/custom/workspace"}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["workspace_root"] == "/custom/workspace"

    def test_env_precedence_over_local(self, bundle_root, clean_env):
        """ENV beats runtime.local.json."""
        local = {"services": {"access": {"port": 9999}}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")

        os.environ["GEPETTO_ACCESS_PORT"] = "5555"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config["services"]["access"]["port"] == 5555


# ---------------------------------------------------------------------------
# Path Normalization
# ---------------------------------------------------------------------------
class TestPathNormalization:
    def test_paths_become_absolute(self, bundle_root, clean_env):
        """Relative paths in 'paths' section become absolute."""
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        logs_path = Path(config["paths"]["logs_dir"])
        assert logs_path.is_absolute()
        assert str(bundle_root.resolve()) in str(logs_path)

    def test_backslashes_normalized(self, bundle_root, clean_env):
        """Backslashes in config paths are handled correctly."""
        local = {"paths": {"logs_dir": "var\\log\\custom"}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        logs_path = Path(config["paths"]["logs_dir"])
        assert logs_path.is_absolute()
        assert "custom" in str(logs_path)

    def test_bundle_root_preserved(self, bundle_root, clean_env):
        """_bundle_root is set correctly after normalization."""
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        assert config["_bundle_root"] == str(bundle_root.resolve())


# ---------------------------------------------------------------------------
# Print / Debug
# ---------------------------------------------------------------------------
class TestPrintResolvedConfig:
    def test_print_returns_string(self, bundle_root, clean_env, capsys):
        """print_resolved_config returns formatted string."""
        config = load_config(bundle_root=bundle_root)
        output = print_resolved_config(config)
        assert "Gepetto Workbench" in output
        assert "access" in output

    def test_secrets_redacted(self, bundle_root, clean_env):
        """Keys matching sensitive patterns are redacted."""
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        config["secret_key"] = "super-secret-123"
        config["api_token"] = "tok-abc"
        output = print_resolved_config(config)
        assert "super-secret-123" not in output
        assert "tok-abc" not in output
        assert "***REDACTED***" in output
