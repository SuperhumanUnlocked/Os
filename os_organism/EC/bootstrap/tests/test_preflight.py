from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from os_organism.config.env_registry import CONFIG_FINGERPRINT_ENV
from os_organism.config.loader import ENV_OVERRIDES
from os_organism.EC.bootstrap import probes
from os_organism.EC.bootstrap.facts import SERVICE_FACTS
from os_organism.EC.bootstrap.observations import (
    EnvironmentObservation,
    PersistenceDryRun,
)
from os_organism.EC.bootstrap.preflight import (
    CheckStatus,
    required_env_keys,
    run_preflight,
)
from os_organism.EC.bootstrap.spawn import resolve_terminal
from os_organism.EC.bootstrap.tests.support import make_config

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="App Execution Aliases are Windows"
)

GOOD_ENV = EnvironmentObservation(
    bundle_marker_present=True,
    interpreter_path=r"D:\repo\.venv\Scripts\python.exe",
    interpreter_present=True,
    interpreter_version="3.14.7",
    caddy_bin_present=True,
    caddyfile_present=True,
    windows_terminal_present=True,
    repo_root=r"D:\repo",
    bundle_root=r"D:\repo\os_organism",
)
DRY_RUN_OK = PersistenceDryRun(exit_code=0, report=("DRY-RUN | 3 DB(s) checked, 1 observed | exit=0",))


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


@pytest.mark.tier_b
class TestHappyPath:
    def test_complete_environment_passes(self):
        result = preflight()
        assert result.ok
        assert result.failures == ()

    def test_passing_preflight_carries_the_env_map_and_context(self):
        result = preflight()
        assert set(result.env_map) == {*required_env_keys(), CONFIG_FINGERPRINT_ENV}
        assert result.context["_repo_root"] == r"D:\repo"
        assert result.context["_interpreter"].endswith("python.exe")

    def test_env_map_values_come_from_loader_output(self):
        result = preflight()
        assert result.env_map["OS_ORGANISM_CADDY_PORT"] == "8080"
        assert result.env_map["OS_ORGANISM_ACCESS_HOST"] == "127.0.0.1"
        assert result.env_map["OS_ORGANISM_UI_ROOT"].endswith("ui")
        assert len(result.env_map[CONFIG_FINGERPRINT_ENV]) == 64

    def test_result_mappings_are_read_only(self):
        result = preflight()
        with pytest.raises(TypeError):
            result.env_map["OS_ORGANISM_CADDY_PORT"] = "9"  # type: ignore[index]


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


@pytest.mark.tier_b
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

    def test_unknown_required_key_is_reported_as_having_no_override_entry(self):
        from dataclasses import replace

        caddy = next(item for item in SERVICE_FACTS if item.identity == "caddy")
        facts = tuple(
            replace(item, env_requirements=("OS_ORGANISM_INVENTED",)) if item is caddy else item
            for item in SERVICE_FACTS
        )
        result = preflight(facts=facts)
        assert not result.ok
        assert "no ENV_OVERRIDES entry" in check(result, "env_derivable").detail

    def test_retired_spark_host_is_not_a_campaign_env_requirement(self):
        assert "OS_ORGANISM_SPARK_HOST" not in required_env_keys()


class TestFactResolvability:
    def test_complete_config_resolves_every_placeholder(self):
        assert check(preflight(), "facts_resolvable").status is CheckStatus.PASSED


@pytest.mark.tier_b
class TestSparkWarning:
    def test_spark_warning_is_recorded_without_failing_the_campaign(self):
        result = preflight(spark_warning="SPARK_ENDPOINT_DEFAULTED: running on 127.0.0.1")
        assert result.ok
        assert "SPARK_ENDPOINT_DEFAULTED" in check(result, "spark_provisioning").detail

    def test_absent_warning_adds_no_check(self):
        assert all(item.name != "spark_provisioning" for item in preflight().checks)


# ---------------------------------------------------------------------------
# S5 -- the observation preflight consumes, taken rather than constructed
# ---------------------------------------------------------------------------

@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.oracle.environment_presence")
class TestEnvironmentPresenceMeansLaunchable:
    """Every prerequisite above is asserted against a hand-built
    `EnvironmentObservation`. That is right for the verdict -- it is a pure
    function -- but it left `observe_environment` itself, the only thing that
    ever asks the machine, called from `__main__` and from nowhere else in the
    suite.

    So these read the observation the campaign would actually get. The flags
    must be *measured*: an observation that returned constants would satisfy
    every prerequisite test in this file and fail all four below.
    """

    def test_the_observation_is_taken_from_the_live_interpreter(self):
        observed = probes.observe_environment(make_config())
        assert observed.interpreter_path == sys.executable
        assert observed.interpreter_present is True
        assert observed.interpreter_version == sys.version.split()[0]

    def test_an_interpreter_that_is_not_there_is_reported_absent(self, tmp_path):
        absent = tmp_path / "no-such" / "python.exe"
        observed = probes.observe_environment(make_config(), interpreter=str(absent))
        assert observed.interpreter_path == str(absent)
        assert observed.interpreter_present is False
        # Only the live interpreter can be asked for its version; an injected
        # path is a claim about a file, not about a running build.
        assert observed.interpreter_version == ""

    def test_the_path_flags_follow_the_disk_and_not_the_config(self, tmp_path):
        """Both halves in one observation, so a constant cannot pass either way."""
        present = tmp_path / "caddy.exe"
        present.write_bytes(b"MZ")
        missing = tmp_path / "Caddyfile"
        observed = probes.observe_environment(
            make_config(paths={"caddy_bin": str(present), "caddyfile": str(missing)})
        )
        assert observed.caddy_bin_present is True
        assert observed.caddyfile_present is False

    def test_a_directory_is_not_mistaken_for_the_binary_it_should_hold(self, tmp_path):
        # `is_file()`, not `exists()`: a path that resolves to a folder is the
        # shape a half-finished install leaves behind, and calling it present
        # turns a preflight failure into a spawn failure.
        directory = tmp_path / "caddy.exe"
        directory.mkdir()
        observed = probes.observe_environment(
            make_config(paths={"caddy_bin": str(directory)})
        )
        assert observed.caddy_bin_present is False


@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.non_vacuity.environment_presence")
class TestEnvironmentPresenceLive:
    """Present must mean launchable -- the BL-085 lesson as a contract.

    `windows_terminal_present` is `shutil.which("wt.exe") is not None`. Under an
    Explorer parent that call finds a zero-byte APPEXECLINK alias, so the flag
    reads True for a file `CreateProcess` cannot execute: preflight passes and
    the pane never runs. An API return value is not execution evidence, and this
    is the assertion that says so.
    """

    @WINDOWS_ONLY
    def test_a_terminal_reported_present_is_one_that_can_be_launched(self):
        if shutil.which("wt.exe") is None:
            pytest.skip("Windows Terminal is not installed on this host")
        observed = probes.observe_environment(make_config())
        assert observed.windows_terminal_present is True

        resolved = Path(resolve_terminal())
        assert resolved.is_file(), "reported present, but resolves to no file"
        assert resolved.stat().st_size > 0, "reported present, resolves to a stub"
        with resolved.open("rb") as handle:
            assert handle.read(2) == b"MZ", "reported present, not a PE image"


@pytest.mark.tier_b
class TestM2HealthEvidence:
    """BL-168 AP-2b-2: the campaign's startup evidence for M2 reads M2's
    `/health` over real HTTP. M2's two answers, as its FACT_SHEET states them:
    200 `healthy` (any count, 0 included) is ready; 503 `unhealthy` with a
    `registry_error` is not -- never a silent "ready" for an unreadable
    Registry. The real M2 fact, a local stub serving those exact answers
    (this package reaches M2 only over HTTP)."""

    @staticmethod
    def _serve(status: int, body: dict):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        payload = json.dumps(body).encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - http.server API
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    def _probe(self, status, body):
        m2 = next(fact for fact in SERVICE_FACTS if fact.identity == "m2")
        server = self._serve(status, body)
        try:
            context = {"services": {"m2": {
                "host": "127.0.0.1", "port": server.server_address[1]}}}
            return probes.probe_startup_evidence(m2, context, timeout=5.0)
        finally:
            server.shutdown()
            server.server_close()

    @pytest.mark.parametrize(("status", "body", "ready"), [
        pytest.param(200, {"status": "healthy", "worker_eligible_count": 0}, True, id="healthy-no-workers"),
        pytest.param(200, {"status": "healthy", "worker_eligible_count": 3}, True, id="healthy-workers"),
        *(pytest.param(503, {"status": "unhealthy", "worker_eligible_count": None, "registry_error": code},
                       False, id=f"registry-{code}")
          for code in ("REGISTRY_MISSING", "NOT_PRODUCTION_ROOT", "REGISTRY_UNAVAILABLE")),
    ])
    def test_m2_health_decides_readiness(self, status, body, ready):
        ok, detail = self._probe(status, body)
        assert ok is ready, detail
        if not ready:
            assert detail.endswith("/health -> HTTP 503")
