# ---
# Header_Standard: "V1.4"
# Title: "Profiles Deploy Result Classification Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/test_deploy_profiles.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   deploy_profiles(): every D8 result class is reachable, each remote leg is
#   bounded, and a failure is classified by the PHASE it happened in rather than
#   escaping as a traceback.
# DocID: "da-deploy-profiles-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""Phase-aware classification of a profiles-only deploy.

The distinction these tests exist to pin: the SAME failure (a timeout) means
different things depending on which leg it hit. During transfer, activate.sh
provably never ran, so the device is untouched -- UNREACHABLE. One leg later it
provably did run, so the outcome is genuinely unknown -- ACTIVATION_UNVERIFIED.
Collapsing the two would either send an operator looking at an untouched device
or let a half-finished activation pass as a clean failure.
"""
from __future__ import annotations

import subprocess

import pytest

from Gepetto.EC.device_agents.deploy import ops
from Gepetto.EC.device_agents.deploy.binding import Binding

from ._release_fixture import write_release

MANIFEST = {
    "platform": "linux", "target_type": "dgx_spark",
    "agent": {"bind_host": "0.0.0.0", "port": 8000},
    "layout": {"agent_root": "/opt/gepetto/device-agent",
               "profiles_root": "/opt/gepetto/profiles"},
}


def _binding():
    return Binding(
        name="spark", target_type="dgx_spark", host="spark-1", ssh_user="gep",
        service_user="gep", service_group="gep", client_id="internal_2",
        agent_id="agent_internal_2", device_id="dev-1", device_name="spark-1",
        uv_bin="/home/gep/.local/bin/uv",
    )


class _CP:
    """Minimal CompletedProcess stand-in."""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class _Runner:
    """Fake subprocess.run that answers per leg.

    `scp` and `ssh` are answered separately so a test can fail exactly one leg;
    an entry may be a _CP to return or an exception to raise.
    """

    def __init__(self, scp=None, ssh=None):
        self._scp = scp if scp is not None else _CP(0)
        self._ssh = ssh if ssh is not None else _CP(0, "ACTIVATED bundle=x")
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        answer = self._scp if argv[0] == "scp" else self._ssh
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def timeout_for(self, tool):
        for argv, kwargs in self.calls:
            if argv[0] == tool:
                return kwargs.get("timeout")
        return None


@pytest.fixture
def release(tmp_path):
    return write_release(tmp_path / "release")


@pytest.fixture
def locks(tmp_path):
    """Device deploy-lock directory under `tmp_path`.

    Passed EXPLICITLY to every `ops` entry these tests call. The production
    default is `<active state root>/deploy-locks`, so a call that omits it
    writes a lock file into the operator's live state directory -- which is
    exactly what happened once during BL-152 AP-3B before this fixture
    existed. `TestLocksAreAlwaysRedirected` makes omitting it a test failure.
    """
    return tmp_path / "deploy-locks"


def _deploy(release, runner, locks, budget=None):
    return ops.deploy_profiles(
        _binding(), release, manifest=MANIFEST, budget=budget, runner=runner,
        locks_dir=locks,
    )


# =====================================================================
# Happy paths
# =====================================================================


def test_activated(release, locks):
    runner = _Runner(ssh=_CP(0, "ACTIVATED bundle=abc"))
    result = _deploy(release, runner, locks)
    assert result.status == ops.ACTIVATED
    assert result.phase == ops.PHASE_ACTIVATE
    assert result.ok
    assert len(result.profile_bundle_id) == 64


def test_unchanged_is_read_from_the_stdout_token(release, locks):
    result = _deploy(release, _Runner(ssh=_CP(0, "UNCHANGED")), locks)
    assert result.status == ops.UNCHANGED
    assert result.ok


def test_the_bundle_id_deployed_is_the_one_reported(release, locks):
    from Gepetto.EC.device_agents.deploy.manifests import compute_profile_bundle_id

    result = _deploy(release, _Runner(), locks)
    assert result.profile_bundle_id == compute_profile_bundle_id(release)


def test_activate_argv_is_profiles_mode_without_a_release_id(release, locks):
    runner = _Runner()
    _deploy(release, runner, locks)
    remote = next(argv[-1] for argv, _ in runner.calls if argv[0] == "ssh")
    assert "--mode profiles" in remote
    assert "--release-id" not in remote
    assert "--bundle-id" in remote


# =====================================================================
# Every leg is bounded
# =====================================================================


def test_both_legs_carry_a_finite_timeout(release, locks):
    runner = _Runner()
    _deploy(release, runner, locks, budget=ops.RemoteBudget(transfer_s=7, activate_s=11))
    assert runner.timeout_for("scp") == 7
    assert runner.timeout_for("ssh") == 11


def test_default_budget_is_finite():
    budget = ops.RemoteBudget()
    assert 0 < budget.transfer_s < float("inf")
    assert 0 < budget.activate_s < float("inf")
    # A profiles activation runs no uv sync, so it must be well under the full
    # deploy's ceiling; a shared number would hide a hung flip for 15 minutes.
    assert budget.activate_s < ops.DEFAULT_TIMEOUT


# =====================================================================
# Failure classification, by phase
# =====================================================================


def test_transfer_timeout_is_unreachable(release, locks):
    """activate.sh provably never started: the device is untouched."""
    runner = _Runner(scp=subprocess.TimeoutExpired(cmd="scp", timeout=60))
    result = _deploy(release, runner, locks)
    assert result.status == ops.UNREACHABLE
    assert result.phase == ops.PHASE_TRANSFER
    assert not result.ok
    # The activate leg was never attempted.
    assert not any(argv[0] == "ssh" for argv, _ in runner.calls)


def test_transfer_nonzero_exit_is_unreachable(release, locks):
    result = _deploy(release, _Runner(scp=_CP(1, stderr="ssh: connect: timed out")), locks)
    assert result.status == ops.UNREACHABLE
    assert result.phase == ops.PHASE_TRANSFER
    assert "connect" in result.stdout_tail


def test_missing_scp_binary_is_unreachable(release, locks):
    result = _deploy(release, _Runner(scp=FileNotFoundError("scp")), locks)
    assert result.status == ops.UNREACHABLE
    assert result.phase == ops.PHASE_TRANSFER


def test_activate_timeout_is_unverified_not_unreachable(release, locks):
    """The script had started, so silence is not evidence of failure."""
    runner = _Runner(ssh=subprocess.TimeoutExpired(cmd="ssh", timeout=180))
    result = _deploy(release, runner, locks)
    assert result.status == ops.ACTIVATION_UNVERIFIED
    assert result.phase == ops.PHASE_ACTIVATE
    assert "budget" in result.detail


@pytest.mark.parametrize("rc,expected", [
    (10, ops.INVALID_RELEASE_ROLLED_BACK),   # VALIDATION_FAILED
    (11, ops.INVALID_RELEASE_ROLLED_BACK),   # INTEGRITY_CONFLICT
    (12, ops.DEPLOYMENT_BUSY),
    (13, ops.ROLLBACK_FAILED),               # FIRST_ACTIVATION_FAILED
    (14, ops.INVALID_RELEASE_ROLLED_BACK),
    (15, ops.ROLLBACK_FAILED),
    (16, ops.ACTIVATION_UNVERIFIED),
])
def test_every_declared_activate_exit_code_maps_to_a_class(release, rc, expected, locks):
    result = _deploy(release, _Runner(ssh=_CP(rc, "TOKEN")), locks)
    assert result.status == expected
    assert result.phase == ops.PHASE_ACTIVATE
    assert result.returncode == rc


def test_undeclared_exit_code_is_unverified_and_says_so(release, locks):
    """A code activate.sh's header does not declare. Guessing a class here would
    either hide a live rollback failure or invent one."""
    result = _deploy(release, _Runner(ssh=_CP(99, "")), locks)
    assert result.status == ops.ACTIVATION_UNVERIFIED
    assert "undeclared exit 99" in result.detail


def test_every_activate_exit_code_in_status_map_has_a_class():
    """STATUS_MAP is the script's contract; each non-zero code in it must be
    classifiable, or the deploy has an outcome it cannot describe."""
    unmapped = [
        rc for rc in ops.STATUS_MAP
        if rc != 0 and rc not in ops._ACTIVATE_EXIT_CLASS
    ]
    assert unmapped == []


def test_a_release_the_builder_refuses_is_a_result_not_a_crash(release, locks):
    (release / "stray.txt").write_text("x", encoding="utf-8")
    result = _deploy(release, _Runner(), locks)
    assert result.status == ops.INVALID_RELEASE_ROLLED_BACK
    assert result.phase == ops.PHASE_BUILD
    assert "refused" in result.detail


def test_nothing_escapes_as_an_exception(release, locks):
    """Whatever the runner throws, the caller gets a result."""
    for boom in (
        subprocess.TimeoutExpired(cmd="ssh", timeout=1),
        OSError("device is full"),
        FileNotFoundError("ssh"),
    ):
        result = _deploy(release, _Runner(ssh=boom), locks)
        assert isinstance(result, ops.ProfileDeployResult)
        assert not result.ok


# =====================================================================
# Bootstrap fails closed (M2)
# =====================================================================


class TestBootstrapFailsClosed:

    def test_a_failed_leg_stops_the_run(self, tmp_path, locks):
        """Each later step assumes the state an earlier one was to establish, so
        continuing over a failure is how a device ends up half-provisioned."""
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            # Fail the very first leg (the preflight ssh).
            return _CP(1 if len(calls) == 1 else 0)

        rc = ops.bootstrap(_binding(), MANIFEST, tmp_path / "b.tar.gz",
                           runner=runner, locks_dir=locks)
        assert rc == 4
        assert len(calls) == 1   # nothing ran after the failure

    def test_a_timed_out_leg_stops_the_run(self, tmp_path, locks):
        def runner(argv, **kwargs):
            raise subprocess.TimeoutExpired(cmd="ssh", timeout=60)

        assert ops.bootstrap(
            _binding(), MANIFEST, tmp_path / "b.tar.gz", runner=runner,
            locks_dir=locks) == 4

    def test_provisioning_scp_is_bounded(self, tmp_path, locks):
        seen = []

        def runner(argv, **kwargs):
            seen.append((argv[0], kwargs.get("timeout")))
            return _CP(0)

        # Runs until read_bundle_ids needs a real bundle; the scp legs before
        # that are what this asserts.
        try:
            ops.bootstrap(_binding(), MANIFEST, tmp_path / "missing.tar.gz",
                          runner=runner, locks_dir=locks)
        except Exception:  # noqa: BLE001 - the bundle read is out of scope here
            pass
        scp_timeouts = [t for tool, t in seen if tool == "scp"]
        assert scp_timeouts, "no scp leg ran"
        assert all(t is not None for t in scp_timeouts)
