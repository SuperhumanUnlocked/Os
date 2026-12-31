"""
Purpose: Unit tests for Os config loader.
Run: cd D:\\Lab && .\\os_organism\\venv\\Scripts\\python.exe -m pytest os_organism\\config\\tests -v
Dependencies: pytest
"""

import json
import os
import sys
from pathlib import Path

import pytest

from os_organism.config.errors import ConfigSourceError, ConfigValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from os_organism.config.loader import (
    _assemble_config,
    _deep_merge,
    _hydrate_config,
    _set_nested,
    load_config,
    print_resolved_config,
    resolve_bundle_root,
)


@pytest.fixture
def bundle_root(tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    runtime = {
        "paths": {
            "logs_dir": "var/log",
            "data_dir": "var/data",
            "caddy_bin": "EC/caddy/caddy.exe",
            "caddyfile": "EC/caddy/Caddyfile",
            "ui_root": "System/ui",
        },
        "services": {
            "access": {"host": "127.0.0.1", "port": 8100},
            "router": {"host": "127.0.0.1", "port": 8000},
            "caddy": {"host": "127.0.0.1", "port": 8080},
            "m2": {"host": "127.0.0.1", "port": 8200},
            "workerbee": {"host": "127.0.0.1", "port": 8300},
        },
        "spark": {
            "endpoint": "http://192.168.50.197:8000",
            "health_defaults": {"backoff_sec": [1, 2], "timeout_sec": 30},
        },
        "ollama": {
            "endpoint": "http://127.0.0.1:11434",
            "health_url": "http://127.0.0.1:11434/api/tags",
        },
        "ui": {"open_browser": True},
    }
    (config_dir / "runtime.json").write_text(
        json.dumps(runtime, indent=2), encoding="utf-8"
    )
    return tmp_path


@pytest.fixture
def clean_env():
    """Remove all OS_ORGANISM_ env vars for test isolation."""
    saved = {}
    for key in list(os.environ.keys()):
        if key.startswith("OS_ORGANISM_"):
            saved[key] = os.environ.pop(key)
    yield
    # Restore
    for key in list(os.environ.keys()):
        if key.startswith("OS_ORGANISM_"):
            del os.environ[key]
    os.environ.update(saved)


class TestBundleRootResolution:
    def test_resolve_from_marker(self, bundle_root, clean_env):
        start = bundle_root / "config"
        result = resolve_bundle_root(start_path=start)
        assert result == bundle_root.resolve()

    def test_resolve_via_env(self, bundle_root, clean_env):
        """OS_ORGANISM_ROOT env var takes priority."""
        os.environ["OS_ORGANISM_ROOT"] = str(bundle_root)
        result = resolve_bundle_root(start_path=Path("/nonexistent"))
        assert result == bundle_root.resolve()

    def test_resolve_env_invalid_path(self, tmp_path, clean_env):
        """OS_ORGANISM_ROOT pointing to dir without marker -> error."""
        os.environ["OS_ORGANISM_ROOT"] = str(tmp_path)
        with pytest.raises(ConfigSourceError, match="OS_ORGANISM_ROOT"):
            resolve_bundle_root()

    def test_resolve_no_marker_found(self, tmp_path, clean_env):
        """No marker anywhere -> error."""
        with pytest.raises(ConfigSourceError, match="bundle_root"):
            resolve_bundle_root(start_path=tmp_path)


@pytest.mark.tier_b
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


@pytest.mark.tier_b
class TestNestedHelpers:
    def test_set_nested(self):
        d = {"services": {"access": {"port": 8100}}}
        _set_nested(d, "services.access.port", 9999)
        assert d["services"]["access"]["port"] == 9999

    def test_set_nested_creates_intermediate(self):
        d = {}
        _set_nested(d, "a.b.c", 42)
        assert d["a"]["b"]["c"] == 42


@pytest.mark.os_organism_proof("cross.runtime_config_surface.oracle")
class TestLoadConfig:
    def test_load_base_only(self, bundle_root, clean_env):
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.services.access.port == 8100
        assert config.runtime_target.endpoint == "http://192.168.50.197:8000"
        assert config.bundle_root == bundle_root.resolve()

    def test_load_with_local_override(self, bundle_root, clean_env):
        """runtime.local.json overrides base values."""
        local = {"services": {"access": {"port": 9999}}, "spark": {"health_defaults": {"timeout_sec": 73}}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")

        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.runtime_target.health_defaults.timeout_sec == 73
        assert config.services.access.port == 9999
        assert config.services.router.port == 8000

    def test_env_override_port(self, bundle_root, clean_env):
        """ENV variable overrides config value."""
        os.environ["OS_ORGANISM_ACCESS_PORT"] = "7777"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.services.access.port == 7777

    def test_env_override_string(self, bundle_root, clean_env):
        """ENV string override works."""
        os.environ["OS_ORGANISM_SPARK_ENDPOINT"] = "http://10.0.0.1:9000"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.runtime_target.endpoint == "http://10.0.0.1:9000"

    def test_env_override_invalid_type(self, bundle_root, clean_env):
        """Invalid ENV value type -> clear error."""
        os.environ["OS_ORGANISM_ACCESS_PORT"] = "not_a_number"
        with pytest.raises(ConfigSourceError, match="OS_ORGANISM_ACCESS_PORT"):
            load_config(bundle_root=bundle_root)

    def test_env_override_host(self, bundle_root, clean_env):
        """Host ENV override works."""
        os.environ["OS_ORGANISM_ACCESS_HOST"] = "0.0.0.0"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.services.access.host == "0.0.0.0"

    def test_env_ui_root_absolute_only(self, bundle_root, clean_env):
        """OS_ORGANISM_UI_ROOT must be absolute, relative -> error."""
        os.environ["OS_ORGANISM_UI_ROOT"] = "relative/path"
        with pytest.raises(ConfigSourceError, match="absolute path"):
            load_config(bundle_root=bundle_root)

    def test_env_ui_root_absolute_accepted(self, bundle_root, clean_env):
        """OS_ORGANISM_UI_ROOT with absolute path works."""
        abs_path = str(bundle_root / "custom" / "ui")
        os.environ["OS_ORGANISM_UI_ROOT"] = abs_path
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.paths.ui_root == Path(abs_path)

    def test_missing_runtime_json(self, tmp_path, clean_env):
        """No runtime.json -> FileNotFoundError."""
        (tmp_path / "config").mkdir()
        with pytest.raises(ConfigSourceError, match="runtime.json"):
            load_config(bundle_root=tmp_path)

    def test_local_json_optional(self, bundle_root, clean_env):
        """No runtime.local.json -> no error, base config returned."""
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.services.access.port == 8100

    def test_env_precedence_over_local(self, bundle_root, clean_env):
        """ENV beats runtime.local.json."""
        local = {"services": {"access": {"port": 9999}}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")

        os.environ["OS_ORGANISM_ACCESS_PORT"] = "5555"
        config = load_config(bundle_root=bundle_root, normalize_paths=False)
        assert config.services.access.port == 5555


class TestPathNormalization:
    def test_paths_become_absolute(self, bundle_root, clean_env):
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        logs_path = config.paths.logs_dir
        assert logs_path.is_absolute()
        assert str(bundle_root.resolve()) in str(logs_path)

    @pytest.mark.tier_b
    def test_backslashes_normalized(self, bundle_root, clean_env):
        local = {"paths": {"logs_dir": "var\\log\\custom"}}
        local_path = bundle_root / "config" / "runtime.local.json"
        local_path.write_text(json.dumps(local), encoding="utf-8")
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        logs_path = config.paths.logs_dir
        assert logs_path.is_absolute()
        assert "custom" in str(logs_path)

    @pytest.mark.tier_b
    def test_bundle_root_preserved(self, bundle_root, clean_env):
        config = load_config(bundle_root=bundle_root, normalize_paths=True)
        assert config.bundle_root == bundle_root.resolve()


class TestPrintResolvedConfig:
    @pytest.mark.tier_b
    def test_print_returns_string(self, bundle_root, clean_env, capsys):
        config = load_config(bundle_root=bundle_root)
        output = print_resolved_config(config)
        assert "Os — Resolved Configuration" in output
        assert "access" in output

    def test_secrets_redacted(self, bundle_root, clean_env):
        config = _assemble_config(bundle_root=bundle_root, normalize_paths=False)
        config["secret_key"] = "super-secret-123"
        config["api_token"] = "tok-abc"
        output = print_resolved_config(config)
        assert "super-secret-123" not in output
        assert "tok-abc" not in output
        assert "***REDACTED***" in output


@pytest.mark.os_organism_proof("cross.runtime_config_surface.oracle")
class TestServiceEnvOverrides:
    """The ENV keys the bootstrap campaign exports must all land in config."""

    def test_m2_host_and_port(self, bundle_root, clean_env):
        os.environ["OS_ORGANISM_M2_HOST"] = "10.1.1.1"
        os.environ["OS_ORGANISM_M2_PORT"] = "9200"
        config = load_config(bundle_root=bundle_root)
        assert config.services.m2.host == "10.1.1.1"
        assert config.services.m2.port == 9200

    def test_workerbee_host_and_port(self, bundle_root, clean_env):
        os.environ["OS_ORGANISM_WORKERBEE_HOST"] = "10.2.2.2"
        os.environ["OS_ORGANISM_WORKERBEE_PORT"] = "9300"
        config = load_config(bundle_root=bundle_root)
        assert config.services.workerbee.host == "10.2.2.2"
        assert config.services.workerbee.port == 9300

    def test_port_must_be_int(self, bundle_root, clean_env):
        os.environ["OS_ORGANISM_M2_PORT"] = "not-a-port"
        with pytest.raises(ConfigSourceError, match="OS_ORGANISM_M2_PORT"):
            load_config(bundle_root=bundle_root)

    def test_env_beats_local_file(self, bundle_root, clean_env):
        (bundle_root / "config" / "runtime.local.json").write_text(
            json.dumps({"services": {"m2": {"port": 9111}}}), encoding="utf-8"
        )
        os.environ["OS_ORGANISM_M2_PORT"] = "9222"
        config = load_config(bundle_root=bundle_root)
        assert config.services.m2.port == 9222


class TestControlSurfaceLoopback:
    """BL-160: effective Router/Caddy hosts must be the exact literal 127.0.0.1."""

    @staticmethod
    def _issue(raised, path):
        (issue,) = [i for i in raised.value.issues if i.path == path]
        return issue

    @pytest.mark.parametrize(
        ("service", "env_var"),
        [("router", "OS_ORGANISM_ROUTER_HOST"), ("caddy", "OS_ORGANISM_CADDY_HOST")],
    )
    @pytest.mark.tier_b
    def test_rejection_names_path_value_reason_and_hint(
        self, bundle_root, clean_env, service, env_var
    ):
        os.environ[env_var] = "0.0.0.0"
        with pytest.raises(ConfigValidationError) as raised:
            load_config(bundle_root=bundle_root)
        assert raised.value.domain == "mainhost"
        issue = self._issue(raised, f"services.{service}.host")
        assert issue.kind == "value_error"
        assert "'0.0.0.0'" in issue.message
        assert "unauthenticated" in issue.message
        assert "must stay local" in issue.message
        assert "runtime.local.json" in issue.message
        assert env_var in issue.message

    # The rule is the merged model's: each source proves no layer bypasses it,
    # and the three other spellings prove the literal is exact.
    @pytest.mark.parametrize(
        ("service", "source", "host"),
        [
            *(
                pytest.param(service, source, "0.0.0.0", id=f"{service}-{source}")
                for service in ("router", "caddy")
                for source in ("base", "local", "env")
            ),
            pytest.param("router", "base", "localhost", id="router-base-localhost"),
            pytest.param("router", "base", "::1", id="router-base-ipv6-loopback"),
            pytest.param("router", "base", "127.0.0.2", id="router-base-127.0.0.2"),
        ],
    )
    def test_every_source_is_rejected(self, bundle_root, clean_env, service, source, host):
        runtime_path = bundle_root / "config" / "runtime.json"
        if source == "base":
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
            runtime["services"][service]["host"] = host
            runtime_path.write_text(json.dumps(runtime), encoding="utf-8")
        elif source == "local":
            (bundle_root / "config" / "runtime.local.json").write_text(
                json.dumps({"services": {service: {"host": host}}}), encoding="utf-8"
            )
        else:
            os.environ[f"OS_ORGANISM_{service.upper()}_HOST"] = host
        with pytest.raises(ConfigValidationError) as raised:
            load_config(bundle_root=bundle_root)
        issue = self._issue(raised, f"services.{service}.host")
        assert issue.kind == "value_error"
        assert repr(host) in issue.message

    def test_env_restoring_loopback_wins_over_bad_local(self, bundle_root, clean_env):
        (bundle_root / "config" / "runtime.local.json").write_text(
            json.dumps({"services": {"router": {"host": "0.0.0.0"}}}), encoding="utf-8"
        )
        os.environ["OS_ORGANISM_ROUTER_HOST"] = "127.0.0.1"
        assert load_config(bundle_root=bundle_root).services.router.host == "127.0.0.1"

    def test_loopback_control_surface_with_non_loopback_neighbour_hydrates(
        self, bundle_root, clean_env
    ):
        os.environ["OS_ORGANISM_ACCESS_HOST"] = "10.3.3.3"
        config = load_config(bundle_root=bundle_root)
        assert config.services.router.host == "127.0.0.1"
        assert config.services.caddy.host == "127.0.0.1"
        assert config.services.access.host == "10.3.3.3"


# ---------------------------------------------------------------------------
# BL-162 WO-1b: the instance dir and the logs default
# ---------------------------------------------------------------------------


def _write_local(directory, payload):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "runtime.local.json").write_text(json.dumps(payload), encoding="utf-8")


class TestInstanceDir:
    def test_unset_means_the_bundle_config_dir(self, bundle_root, clean_env):
        from os_organism.config.loader import resolve_instance_dir

        assert resolve_instance_dir(bundle_root) == bundle_root.resolve() / "config"

    def test_the_env_names_an_instance_outside_the_bundle(
        self, bundle_root, clean_env, tmp_path_factory
    ):
        from os_organism.config.loader import resolve_instance_dir

        instance = tmp_path_factory.mktemp("instance")
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = str(instance)
        assert resolve_instance_dir(bundle_root) == instance

    def test_a_relative_instance_dir_is_refused_like_ui_root(self, bundle_root, clean_env):
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = "relative/instance"
        with pytest.raises(ConfigSourceError) as exc:
            load_config(bundle_root=bundle_root)
        assert "OS_ORGANISM_INSTANCE_DIR" in str(exc.value)
        assert "absolute" in str(exc.value)

    def test_load_config_reads_the_instance_file_not_the_bundle_one(
        self, bundle_root, clean_env, tmp_path_factory
    ):
        instance = tmp_path_factory.mktemp("instance")
        _write_local(instance, {"services": {"access": {"port": 9100}}})
        _write_local(bundle_root / "config", {"services": {"access": {"port": 9999}}})
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = str(instance)
        assert load_config(bundle_root=bundle_root).services.access.port == 9100

    @pytest.mark.parametrize("instance_has_endpoint", [True, False])
    def test_both_runtime_local_reads_agree_on_the_instance_dir(
        self, bundle_root, clean_env, tmp_path_factory, instance_has_endpoint
    ):
        """load_config and the spark provenance check read the SAME file: the
        bundle copy (with an endpoint) is ignored by both once an instance dir
        is named."""
        from os_organism.config.loader import spark_endpoint_is_defaulted

        base = json.loads((bundle_root / "config" / "runtime.json").read_text("utf-8"))
        base["spark"]["endpoint"] = "http://127.0.0.1:8000"     # committed loopback default
        (bundle_root / "config" / "runtime.json").write_text(json.dumps(base), encoding="utf-8")
        _write_local(bundle_root / "config", {"spark": {"endpoint": "http://10.9.9.9:8000"}})
        instance = tmp_path_factory.mktemp("instance")
        _write_local(instance, {"spark": {"endpoint": "http://10.1.1.1:8000"}}
                     if instance_has_endpoint else {})
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = str(instance)

        endpoint = load_config(bundle_root=bundle_root).runtime_target.endpoint
        defaulted = spark_endpoint_is_defaulted(bundle_root)
        if instance_has_endpoint:
            assert endpoint == "http://10.1.1.1:8000" and defaulted is False
        else:
            assert endpoint == "http://127.0.0.1:8000" and defaulted is True

    def test_the_fingerprint_includes_the_instance_dir(
        self, bundle_root, clean_env, tmp_path_factory
    ):
        a = tmp_path_factory.mktemp("instance-a")
        b = tmp_path_factory.mktemp("instance-b")
        for directory in (a, b):
            _write_local(directory, {"services": {"access": {"port": 9100}}})
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = str(a)
        first = load_config(bundle_root=bundle_root)
        os.environ["OS_ORGANISM_INSTANCE_DIR"] = str(b)
        second = load_config(bundle_root=bundle_root)
        assert first.mainhost == second.mainhost        # same values ...
        assert first.fingerprint != second.fingerprint  # ... different instance


class TestLogsDirDefault:
    @pytest.fixture(autouse=True)
    def _isolated_state_root_cache(self):
        from os_organism.persistence import state_root

        state_root.reset_state_root_cache()
        yield
        state_root.reset_state_root_cache()

    def test_no_instance_relocation_keeps_bundle_var_log(self, bundle_root, clean_env):
        config = load_config(bundle_root=bundle_root)
        assert config.paths.logs_dir == bundle_root.resolve() / "var" / "log"

    def test_a_relocated_data_dir_takes_the_logs_with_it(
        self, bundle_root, clean_env, tmp_path_factory
    ):
        from os_organism.persistence import state_root

        state = tmp_path_factory.mktemp("state")
        _write_local(bundle_root / "config", {"paths": {"data_dir": state.as_posix()}})
        config = load_config(bundle_root=bundle_root)
        assert config.paths.logs_dir == state / "log"
        assert config.paths.logs_dir == state_root.logs_dir(bundle_root=bundle_root)
        assert not (state / "log").exists()             # a default, never a mkdir

    @pytest.mark.tier_b
    def test_an_explicit_logs_dir_still_wins(self, bundle_root, clean_env, tmp_path_factory):
        state = tmp_path_factory.mktemp("state")
        logs = tmp_path_factory.mktemp("logs")
        _write_local(bundle_root / "config",
                     {"paths": {"data_dir": state.as_posix(), "logs_dir": logs.as_posix()}})
        assert load_config(bundle_root=bundle_root).paths.logs_dir == logs


# ---------------------------------------------------------------------------
# BL-203 AP-1a: paths.machine_config_dir
# ---------------------------------------------------------------------------

# The one vector list for the value rule: (id, value as JSON text or None for
# "key absent", verdict). JSON text on purpose: the lane command's PowerShell
# reader (AP-1b) holds itself to these same vectors and reads the same bytes.
MACHINE_CONFIG_DIR_VECTORS: tuple[tuple[str, str | None, str], ...] = (
    ("absent", None, "UNSET"),
    ("null", "null", "INVALID"),
    ("empty", '""', "INVALID"),
    ("whitespace", '"   "', "INVALID"),
    ("drive-relative", '"D:rel"', "INVALID"),
    ("root-relative", r'"\\rootrel"', "INVALID"),
    ("relative", '"rel/path"', "INVALID"),
    ("number", "123", "INVALID"),
    ("boolean", "true", "INVALID"),
    ("array", "[]", "INVALID"),
    ("wrong-leaf", r'"D:\\Gepetto_Local\\machine-conf"', "INVALID"),
    ("ligature-leaf", r'"D:\\Gepetto_Local\\machine-con\ufb01g"', "INVALID"),
    ("drive", r'"D:\\Gepetto_Local\\machine-config"', "SET"),
    ("unc", r'"\\\\server\\share\\machine-config"', "SET"),
)


class TestMachineConfigDir:
    """Failure mechanism: the value names the Observer's machine file, so
    which machine-local root and instances MainHost's Observer runs with. An
    invalid value read as unset would silently fall back to the default
    machine file; a relative one resolved against the bundle would point into
    the code tree; a value in the committed runtime.json would apply to every
    machine that checks the code out."""

    @pytest.mark.parametrize(
        ("raw", "verdict"),
        [pytest.param(raw, verdict, id=name) for name, raw, verdict in MACHINE_CONFIG_DIR_VECTORS],
    )
    def test_each_value_is_unset_set_or_refused_by_name(self, bundle_root, clean_env, raw, verdict):
        expected = None if verdict != "SET" else Path(json.loads(raw))
        # The model, for a mapping no loader assembled.
        mapping = _assemble_config(bundle_root=bundle_root)
        if raw is not None:
            mapping["paths"]["machine_config_dir"] = json.loads(raw)
        if verdict == "INVALID":
            with pytest.raises(ConfigValidationError) as invalid:
                _hydrate_config(mapping)
            assert [issue.path for issue in invalid.value.issues] == ["paths.machine_config_dir"]
        else:
            assert _hydrate_config(mapping).paths.machine_config_dir == expected
        # The loader, from the instance runtime.local.json.
        local = '{"paths": {}}' if raw is None else '{"paths": {"machine_config_dir": %s}}' % raw
        (bundle_root / "config" / "runtime.local.json").write_text(local, encoding="utf-8")
        if verdict == "INVALID":
            with pytest.raises(ConfigSourceError) as refused:
                load_config(bundle_root=bundle_root)
            assert (refused.value.source, refused.value.path) == (
                "runtime.local.json", "paths.machine_config_dir")
        else:
            assert load_config(bundle_root=bundle_root).paths.machine_config_dir == expected

    def test_the_committed_runtime_json_may_not_carry_it(self, bundle_root, clean_env):
        runtime = bundle_root / "config" / "runtime.json"
        base = json.loads(runtime.read_text(encoding="utf-8"))
        base["paths"]["machine_config_dir"] = r"D:\Gepetto_Local\machine-config"
        runtime.write_text(json.dumps(base), encoding="utf-8")
        with pytest.raises(ConfigSourceError) as refused:
            load_config(bundle_root=bundle_root)
        assert (refused.value.source, refused.value.path) == ("runtime.json", "paths.machine_config_dir")
