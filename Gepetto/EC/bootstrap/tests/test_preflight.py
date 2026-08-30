# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Preflight Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Preflight"
# FilePath: "Gepetto/EC/bootstrap/tests/test_preflight.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the pure preflight verdict (AC6b): each prerequisite fails
#   distinguishably, the persistence dry-run is consumed as an input, and the L3
#   ENV mapping is derived solely from loader output with no defaulting -- a
#   non-derivable required key fails preflight.
# DocID: "ec-bootstrap-test-preflight-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Preflight"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import copy

import pytest

from Gepetto.config.loader import ENV_OVERRIDES
from Gepetto.EC.bootstrap.facts import SERVICE_FACTS
from Gepetto.EC.bootstrap.observations import EnvironmentObservation, PersistenceDryRun
from Gepetto.EC.bootstrap.preflight import (
    CheckStatus,
    required_env_keys,
    run_preflight,
)
from Gepetto.EC.bootstrap.tests.support import make_config

GOOD_ENV = EnvironmentObservation(
    bundle_marker_present=True,
    interpreter_path=r"D:\repo\.venv\Scripts\python.exe",
    interpreter_present=True,
    interpreter_version="3.14.7",
    caddy_bin_present=True,
    caddyfile_present=True,
    windows_terminal_present=True,
    repo_root=r"D:\repo",
    bundle_root=r"D:\repo\Gepetto",
)
DRY_RUN_OK = PersistenceDryRun(exit_code=0, report=("DRY-RUN | 3 DB(s) checked | exit=0",))


def preflight(**overrides):
    kwargs = {
        "environment": GOOD_ENV,
        "config": make_config(),
        "persistence": DRY_RUN_OK,
    }
    kwargs.update(overrides)
    return run_preflight(**kwargs)


def check(result, name):
    return next(item for item in result.checks if item.name == name)


class TestHappyPath:
    def test_complete_environment_passes(self):
        result = preflight()
        assert result.ok
        assert result.failures == ()

    def test_passing_preflight_carries_the_env_map_and_context(self):
        result = preflight()
        assert set(result.env_map) == set(required_env_keys())
        assert result.context["_repo_root"] == r"D:\repo"
        assert result.context["_interpreter"].endswith("python.exe")

    def test_env_map_values_come_from_loader_output(self):
        result = preflight()
        assert result.env_map["GEPETTO_CADDY_PORT"] == "8080"
        assert result.env_map["GEPETTO_ACCESS_HOST"] == "127.0.0.1"
        assert result.env_map["GEPETTO_UI_ROOT"].endswith("ui")

    def test_result_mappings_are_read_only(self):
        result = preflight()
        with pytest.raises(TypeError):
            result.env_map["GEPETTO_CADDY_PORT"] = "9"  # type: ignore[index]


class TestPrerequisitesFailDistinguishably:
    @pytest.mark.parametrize(
        ("field", "check_name"),
        [
            ("bundle_marker_present", "bundle_marker"),
            ("interpreter_present", "interpreter"),
            ("caddy_bin_present", "caddy_binary"),
            ("caddyfile_present", "caddyfile"),
            ("windows_terminal_present", "windows_terminal"),
        ],
    )
    def test_each_missing_prerequisite_names_itself(self, field, check_name):
        from dataclasses import replace

        result = preflight(environment=replace(GOOD_ENV, **{field: False}))
        assert not result.ok
        assert [item.name for item in result.failures] == [check_name]

    def test_windows_terminal_is_a_prerequisite_not_an_assumption(self):
        from dataclasses import replace

        result = preflight(environment=replace(GOOD_ENV, windows_terminal_present=False))
        assert not result.ok
        assert "pane entry model" in check(result, "windows_terminal").detail

    def test_unloadable_config_fails_and_does_not_blame_the_env_mapping(self):
        result = preflight(config=None, config_error="JSONDecodeError: bad runtime.json")
        assert not result.ok
        assert check(result, "config_loadable").status is CheckStatus.FAILED
        assert "bad runtime.json" in check(result, "config_loadable").detail
        assert "skipped" in check(result, "env_derivable").detail

    def test_failed_preflight_hands_back_no_env_map_and_no_context(self):
        # Nothing downstream may act on half-derived launch facts.
        result = preflight(config=None, config_error="boom")
        assert result.env_map == {}
        assert result.context == {}


class TestPersistenceDryRunConsumption:
    def test_clean_dry_run_passes(self):
        assert check(preflight(), "persistence_dry_run").status is CheckStatus.PASSED

    def test_unrecoverable_dry_run_refuses_the_campaign(self):
        result = preflight(
            persistence=PersistenceDryRun(exit_code=1, report=("governance | not bootable",))
        )
        assert not result.ok
        assert "governance | not bootable" in check(result, "persistence_dry_run").detail

    def test_policy_fallback_exit_three_is_reported_as_such(self):
        result = preflight(persistence=PersistenceDryRun(exit_code=3, report=("policy fallback",)))
        assert not result.ok
        assert "exit 3" in check(result, "persistence_dry_run").detail

    def test_dry_run_that_never_ran_is_not_treated_as_success(self):
        result = preflight(
            persistence=PersistenceDryRun(exit_code=-1, report=("OSError",), executed=False)
        )
        assert not result.ok
        assert "not executed" in check(result, "persistence_dry_run").detail


class TestEnvMappingL3:
    def test_required_keys_come_from_the_declared_facts(self):
        declared: set[str] = set()
        for item in SERVICE_FACTS:
            declared.update(item.env_requirements)
        assert set(required_env_keys()) == declared

    def test_every_required_key_is_known_to_the_loader(self):
        # L3: the mapping is derived solely from loader output. A required key
        # the loader cannot override has no legitimate source.
        for key in required_env_keys():
            assert key in ENV_OVERRIDES

    def test_missing_config_path_makes_a_key_non_derivable_and_fails_preflight(self):
        config = copy.deepcopy(make_config())
        del config["services"]["caddy"]["port"]
        result = preflight(config=config)
        assert not result.ok
        detail = check(result, "env_derivable").detail
        assert "GEPETTO_CADDY_PORT" in detail
        assert "services.caddy.port" in detail

    def test_no_defaulting_happens_for_a_missing_value(self):
        config = copy.deepcopy(make_config())
        del config["paths"]["ui_root"]
        result = preflight(config=config)
        assert "GEPETTO_UI_ROOT" not in result.env_map
        assert not result.ok

    def test_unknown_required_key_is_reported_as_having_no_override_entry(self):
        from dataclasses import replace

        caddy = next(item for item in SERVICE_FACTS if item.identity == "caddy")
        facts = tuple(
            replace(item, env_requirements=("GEPETTO_INVENTED",)) if item is caddy else item
            for item in SERVICE_FACTS
        )
        result = preflight(facts=facts)
        assert not result.ok
        assert "no ENV_OVERRIDES entry" in check(result, "env_derivable").detail

    def test_spark_host_is_required_and_derived_like_every_other_key(self):
        # AP-4 WO-3 corrected the earlier reading: the Router reads this key
        # directly from `os.environ` in three places, so it IS a requirement.
        # D-8's "no consumer" finding surveyed loader-mediated consumers only.
        assert "GEPETTO_SPARK_HOST" in required_env_keys()

    def test_spark_host_comes_from_its_loader_path_and_not_from_the_endpoint(self):
        """Pins the derivation -- and with it a KNOWN HAZARD (Addendum E).

        The fence is about the derivation, not the key: the legacy launcher
        re-parsed the Spark endpoint URL in PowerShell, a second ENV-semantics
        authority (AC8, BL-139). So the value comes from the `spark.host` path
        the loader declares, and a config whose host and endpoint disagree
        resolves to the host.

        That is correct behaviour for this module and a live defect for the
        system: `runtime.local.json` provisions only `spark.endpoint`, so
        `spark.host` stays on its `127.0.0.1` default and the Router is pointed
        at loopback. The disagreement asserted below is exactly the shape that
        broke the Runtime Launcher. Resolving it means making one of the two
        declarations derived, which is config's call, not this module's -- so
        this test documents the trap rather than pretending it is closed.
        """
        config = copy.deepcopy(make_config())
        config["spark"] = {"host": "10.9.9.9", "endpoint": "http://192.168.0.1:8000"}
        result = preflight(config=config)
        assert result.ok
        assert result.env_map["GEPETTO_SPARK_HOST"] == "10.9.9.9"


class TestFactResolvability:
    def test_config_missing_a_service_section_fails_facts_resolvable(self):
        config = copy.deepcopy(make_config())
        del config["services"]["workerbee"]
        result = preflight(config=config)
        assert not result.ok
        assert "services.workerbee.port" in check(result, "facts_resolvable").detail

    def test_complete_config_resolves_every_placeholder(self):
        assert check(preflight(), "facts_resolvable").status is CheckStatus.PASSED


class TestSparkWarning:
    def test_spark_warning_is_recorded_without_failing_the_campaign(self):
        result = preflight(spark_warning="SPARK_ENDPOINT_DEFAULTED: running on 127.0.0.1")
        assert result.ok
        assert "SPARK_ENDPOINT_DEFAULTED" in check(result, "spark_provisioning").detail

    def test_absent_warning_adds_no_check(self):
        assert all(item.name != "spark_provisioning" for item in preflight().checks)
