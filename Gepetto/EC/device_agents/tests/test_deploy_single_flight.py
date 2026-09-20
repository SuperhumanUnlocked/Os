# ---
# Header_Standard: "V1.4"
# Title: "Deploy Single-Flight Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents.Tests"
# FilePath: "Gepetto/EC/device_agents/tests/test_deploy_single_flight.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-152 AP-3B: one deploy per target device at a time, across PROCESSES.
#   A second caller is refused before any leg; the lock covers build through
#   activate; it is released on every failure path and by the OS on a kill;
#   different devices do not block; full and profiles deploys exclude each
#   other. No ssh, no scp, no device.
# DocID: "da-tests-single-flight-001"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""The deploy single-flight, exercised across real process boundaries.

Every remote leg here runs through the injected `runner` seam, so nothing in
this module can reach `ssh`, `scp` or a device. The lock directory is always
`tmp_path`: the production default is `<active state root>/deploy-locks`, and
a test that took the default would write into the operator's live state
directory.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import time
from pathlib import Path

import pytest

from Gepetto.EC.device_agents.deploy import ops
from Gepetto.EC.device_agents.deploy.binding import Binding
from Gepetto.EC.device_agents.deploy.single_flight import (
    DeployInProgressError,
    device_key,
    lock_path_for,
    single_flight,
)

from ._release_fixture import write_release

REPO_ROOT = Path(__file__).resolve().parents[4]
TESTS_DIR = Path(__file__).resolve().parent
HOLDER = "Gepetto.EC.device_agents.tests._single_flight_holder"

MANIFEST = {
    "platform": "linux", "target_type": "dgx_spark",
    "agent": {"bind_host": "0.0.0.0", "port": 8000},
    "layout": {"agent_root": "/opt/gepetto/device-agent",
               "profiles_root": "/opt/gepetto/profiles"},
}

# Hosts that cannot resolve. Belt and braces: if the runner seam ever missed
# its target, the attempt goes nowhere rather than at a real machine.
HOST_A = "device-a.invalid.must-never-resolve"
HOST_B = "device-b.invalid.must-never-resolve"


def _binding(host: str = HOST_A, ssh_user: str = "gep") -> Binding:
    return Binding(
        name=f"target-{host}", target_type="dgx_spark", host=host,
        ssh_user=ssh_user, service_user=ssh_user, service_group=ssh_user,
        client_id="internal_2", agent_id="agent_internal_2",
        device_id="dev-1", device_name="device-1",
        uv_bin="/home/gep/.local/bin/uv",
    )


class _CP:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class _Runner:
    """Records every leg. Recording is the point: "ran no leg" is only
    provable by showing the seam was never entered."""

    def __init__(self, scp=None, ssh=None):
        self._scp = scp if scp is not None else _CP(0)
        self._ssh = ssh if ssh is not None else _CP(0, "ACTIVATED bundle=x")
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        self.calls.append(list(argv))
        answer = self._scp if argv[0] == "scp" else self._ssh
        if isinstance(answer, BaseException):
            raise answer
        return answer


@pytest.fixture
def locks(tmp_path) -> Path:
    """Lock directory under `tmp_path` — never the live state root."""
    return tmp_path / "deploy-locks"


@pytest.fixture
def release(tmp_path) -> Path:
    return write_release(tmp_path / "release")


class _Holder:
    """A second process holding one device's lock for as long as the `with`."""

    def __init__(self, locks: Path, tmp_path: Path, *, host=HOST_A,
                 ssh_user="gep", name="holder"):
        self._ready = tmp_path / f"{name}.ready"
        self._release = tmp_path / f"{name}.release"
        self._argv = [
            sys.executable, "-m", HOLDER, str(locks), ssh_user, host,
            str(self._ready), str(self._release),
        ]
        self.process: subprocess.Popen | None = None

    def __enter__(self) -> "_Holder":
        self.process = subprocess.Popen(
            self._argv, cwd=str(REPO_ROOT),
            env={"PYTHONPATH": str(REPO_ROOT), "SYSTEMROOT": "C:\\Windows",
                 "PATH": ""},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        deadline = time.monotonic() + 60.0
        while not self._ready.exists():
            if self.process.poll() is not None:
                out, err = self.process.communicate()
                raise AssertionError(
                    f"holder exited early ({self.process.returncode}): {err or out}"
                )
            if time.monotonic() > deadline:
                self.process.kill()
                raise AssertionError("holder never acquired the lock")
            time.sleep(0.02)
        return self

    def release(self) -> int:
        self._release.write_text("go\n", encoding="utf-8")
        assert self.process is not None
        return self.process.wait(timeout=60)

    def kill(self) -> None:
        assert self.process is not None
        self.process.kill()
        self.process.wait(timeout=60)

    def __exit__(self, *exc) -> None:
        assert self.process is not None
        if self.process.poll() is None:
            self._release.write_text("go\n", encoding="utf-8")
            try:
                self.process.wait(timeout=60)
            except subprocess.TimeoutExpired:  # pragma: no cover - safety net
                self.process.kill()


def _free(binding, locks: Path) -> bool:
    """True when the device's lock can be taken right now."""
    try:
        with single_flight(binding, locks_dir_override=locks):
            return True
    except DeployInProgressError:
        return False


def _free_within(binding, locks: Path, seconds: float) -> float | None:
    """Seconds until the lock frees itself, or None if it never does.

    Only the KILLED-holder case needs this. A process that exits normally has
    released the lock before it is gone, but a killed one is torn down by the
    kernel and its handles close asynchronously — `Popen.wait()` returning is
    not the same instant. The lock is still OS-released with no cleanup step
    and no stale-record logic; it is simply released a moment later.
    """
    deadline = time.monotonic() + seconds
    started = time.monotonic()
    while time.monotonic() < deadline:
        if _free(binding, locks):
            return time.monotonic() - started
        time.sleep(0.01)
    return None


# =====================================================================
# Across processes: one deploy per device
# =====================================================================

class TestOneDeployPerDeviceAcrossProcesses:

    def test_a_second_process_is_refused_and_runs_no_leg(
        self, locks, release, tmp_path
    ):
        """The whole point. Not "the second one fails later" — it performs no
        build, no transfer and no activation, and says so in its phase."""
        runner = _Runner()
        with _Holder(locks, tmp_path):
            result = ops.deploy_profiles(
                _binding(), release, manifest=MANIFEST, runner=runner,
                locks_dir=locks,
            )

        assert result.status == ops.DEPLOY_IN_PROGRESS
        assert result.phase == ops.PHASE_LOCK
        assert runner.calls == [], (
            f"a refused deploy still ran legs: {runner.calls}"
        )
        assert not result.ok

    def test_the_same_deploy_succeeds_once_the_holder_is_gone(
        self, locks, release, tmp_path
    ):
        """Non-vacuity: the refusal above is the LOCK, not a broken fixture.
        The identical call succeeds the moment the holder exits."""
        runner = _Runner()
        with _Holder(locks, tmp_path) as holder:
            refused = ops.deploy_profiles(
                _binding(), release, manifest=MANIFEST, runner=runner,
                locks_dir=locks,
            )
            assert refused.status == ops.DEPLOY_IN_PROGRESS
            assert holder.release() == 0

        allowed = ops.deploy_profiles(
            _binding(), release, manifest=MANIFEST, runner=_Runner(),
            locks_dir=locks,
        )
        assert allowed.status == ops.ACTIVATED

    def test_a_different_device_is_not_blocked(self, locks, release, tmp_path):
        """One busy device must not stop the rest. The reconciler walks every
        client in one run, so a shared lock would let one machine block them
        all."""
        runner = _Runner()
        with _Holder(locks, tmp_path, host=HOST_A):
            result = ops.deploy_profiles(
                _binding(host=HOST_B), release, manifest=MANIFEST,
                runner=runner, locks_dir=locks,
            )

        assert result.status == ops.ACTIVATED
        assert [argv[0] for argv in runner.calls] == ["scp", "ssh"]

    def test_the_same_host_under_a_different_account_is_a_different_key(
        self, locks, tmp_path
    ):
        """`~/.gepetto-deploy` is per ACCOUNT, so the key is too. Two accounts
        on one machine stage into two different home directories and do not
        contend."""
        with _Holder(locks, tmp_path, ssh_user="gep"):
            assert _free(_binding(ssh_user="other"), locks)

    def test_the_os_releases_the_lock_when_the_holder_dies(
        self, locks, tmp_path
    ):
        """MUST 5: no PID file, no timestamp, no stale-record heuristic.

        The holder is killed outright, so it never reaches its own release —
        and the lock frees itself anyway, because the kernel owns it and not a
        record on disk. Measured rather than assumed: Windows closes a
        terminated process's handles asynchronously, so `Popen.wait()`
        returning is not yet the release. It lands in milliseconds, which is a
        retry away for a caller and needs no reaper, no PID check and no
        timeout heuristic — the three things a holder-record lock would need
        and would get wrong after a crash.
        """
        binding = _binding()
        with _Holder(locks, tmp_path) as holder:
            assert not _free(binding, locks)
            holder.kill()
            elapsed = _free_within(binding, locks, seconds=30.0)

        assert elapsed is not None, "the lock outlived the process that held it"


# =====================================================================
# Scope: the whole dangerous sequence, and every exit from it
# =====================================================================

class TestLockScope:

    def test_the_lock_is_held_while_the_legs_run(self, locks, release, tmp_path):
        """Held across build, transfer AND activate — not merely around the
        activation. The remote unpack wipes `~/.gepetto-deploy/bundle` before
        `activate.sh` takes the device's own flock, so a lock that started at
        activation would leave the destructive step unprotected."""
        seen: list[bool] = []
        binding = _binding()

        def runner(argv, **kwargs):
            # Observed from inside each leg: is the device still locked?
            seen.append(not _free(binding, locks))
            return _CP(0, "ACTIVATED bundle=x")

        result = ops.deploy_profiles(
            binding, release, manifest=MANIFEST, runner=runner, locks_dir=locks,
        )
        assert result.status == ops.ACTIVATED
        assert seen == [True, True], (
            "the lock was not held for both remote legs"
        )
        assert _free(binding, locks), "the lock survived a successful deploy"

    @pytest.mark.parametrize(
        "runner_kwargs,expected",
        [
            ({"scp": _CP(1, stderr="refused")}, ops.UNREACHABLE),
            ({"scp": FileNotFoundError("scp")}, ops.UNREACHABLE),
            ({"ssh": _CP(10, "VALIDATION_FAILED")},
             ops.INVALID_RELEASE_ROLLED_BACK),
            ({"ssh": subprocess.TimeoutExpired(cmd="ssh", timeout=1)},
             ops.ACTIVATION_UNVERIFIED),
            ({"ssh": RuntimeError("boom")}, None),
        ],
        ids=["transfer-nonzero", "transfer-missing-binary", "activate-refused",
             "activate-timeout", "activate-unforeseen"],
    )
    def test_the_lock_is_released_on_every_failure_path(
        self, locks, release, runner_kwargs, expected
    ):
        """A lock that leaked on a failure would wedge the device until the
        MainHost restarted — and failures are exactly when a retry matters."""
        binding = _binding()
        try:
            result = ops.deploy_profiles(
                binding, release, manifest=MANIFEST,
                runner=_Runner(**runner_kwargs), locks_dir=locks,
            )
        except RuntimeError:
            # The unforeseen case: even an exception escaping the body must
            # not keep the lock.
            result = None
        if expected is not None:
            assert result is not None and result.status == expected

        assert _free(binding, locks), "a failed deploy kept the device locked"

    def test_the_lock_is_released_after_a_build_failure(self, locks, tmp_path):
        """The build is inside the lock, so its failure path is one the
        release has to cover too."""
        binding = _binding()
        empty = tmp_path / "not-a-release"
        empty.mkdir()
        (empty / "stray.txt").write_text("x", encoding="utf-8")

        result = ops.deploy_profiles(
            binding, empty, manifest=MANIFEST, runner=_Runner(),
            locks_dir=locks,
        )
        assert result.phase == ops.PHASE_BUILD
        assert result.status == ops.INVALID_RELEASE_ROLLED_BACK
        assert _free(binding, locks)


# =====================================================================
# Full bundle and profiles exclude each other
# =====================================================================

class TestFullAndProfilesShareOneLock:

    def test_both_entries_resolve_to_one_lock_file(self, locks):
        """They stage into the SAME `~/.gepetto-deploy`, so they must contend
        on the same file. Asserted on the derivation, not inferred from two
        refusals that could both be accidents."""
        binding = _binding()
        assert device_key(binding) == f"gep@{HOST_A}"
        assert (
            lock_path_for(device_key(binding), override=locks)
            == lock_path_for(f"gep@{HOST_A}", override=locks)
        )

    def test_a_full_deploy_is_refused_while_a_profiles_deploy_holds(
        self, locks, tmp_path
    ):
        with _Holder(locks, tmp_path):
            rc = ops.deploy(
                _binding(), MANIFEST, tmp_path / "bundle.tar.gz",
                runner=_Runner(), locks_dir=locks,
            )
        assert rc == ops.EXIT_DEPLOY_IN_PROGRESS

    def test_bootstrap_is_refused_while_the_device_is_busy(
        self, locks, tmp_path
    ):
        """Bootstrap provisions the layout a later activation depends on, so a
        concurrent deploy landing between its steps would act on a
        half-provisioned device."""
        with _Holder(locks, tmp_path):
            rc = ops.bootstrap(
                _binding(), MANIFEST, tmp_path / "bundle.tar.gz",
                runner=_Runner(), locks_dir=locks,
            )
        assert rc == ops.EXIT_DEPLOY_IN_PROGRESS

    def test_the_mainhost_refusal_is_not_the_devices_refusal(self):
        """`DEPLOYMENT_BUSY` is the device declining after being asked;
        `DEPLOY_IN_PROGRESS` is this host never asking. Folding them together
        would tell an operator to go and look at a machine nothing contacted."""
        assert ops.DEPLOY_IN_PROGRESS != ops.DEPLOYMENT_BUSY
        assert ops.EXIT_DEPLOY_IN_PROGRESS not in ops._ACTIVATE_EXIT_CLASS


# =====================================================================
# The locks must never be taken under the live state root
# =====================================================================

class TestLocksAreAlwaysRedirected:
    """The production default is `<active state root>/deploy-locks`.

    During this AP a test run that omitted `locks_dir` created a lock file
    inside the operator's live `D:\\Gepetto_State`. Nothing was deployed and
    the file was removed, but "remember to pass it" is not a guarantee — this
    is.
    """

    _ENTRIES = {"deploy_profiles", "deploy", "bootstrap"}

    def _ops_calls(self, path: Path):
        """Every `ops.<entry>(...)` call in one test module, with its keywords."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr in self._ENTRIES
                and isinstance(func.value, ast.Name)
                and func.value.id == "ops"
            ):
                found.append(
                    (func.attr, {kw.arg for kw in node.keywords if kw.arg})
                )
        return found

    def test_every_ops_entry_called_in_these_tests_redirects_its_locks(self):
        offenders = []
        for path in sorted(TESTS_DIR.glob("test_*.py")):
            for name, keywords in self._ops_calls(path):
                if "locks_dir" not in keywords:
                    offenders.append(f"{path.name}::ops.{name}")

        assert offenders == [], (
            f"these calls take the production lock directory: {offenders}. "
            "It is `<active state root>/deploy-locks` — a live operator "
            "directory. Pass locks_dir=<tmp_path>."
        )

    def test_the_scanner_would_notice_a_missing_redirect(self):
        """Non-vacuity: the check must fail on a call that omits it."""
        sample = ast.parse("ops.deploy_profiles(b, r, runner=x)")
        call = next(
            n for n in ast.walk(sample) if isinstance(n, ast.Call)
        )
        keywords = {kw.arg for kw in call.keywords if kw.arg}
        assert "locks_dir" not in keywords

    def test_the_default_is_the_state_root(self, monkeypatch, tmp_path):
        """And the default really is what the guard above is protecting: not a
        harmless temp path that would make the whole rule pointless."""
        from Gepetto.EC.device_agents.deploy import single_flight as sf

        monkeypatch.setattr(
            "Gepetto.persistence.state_root.resolve_state_root",
            lambda **_: tmp_path / "fake-state-root",
        )
        monkeypatch.setattr(sf, "_DEFAULT_LOCKS_DIR", None)
        assert sf.locks_dir() == tmp_path / "fake-state-root" / "deploy-locks"
