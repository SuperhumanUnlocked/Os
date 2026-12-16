"""BL-158 WO-1-D2: the QUALIFICATION oracle runtime is configuration and a snapshot fact.

No WSL and no model: `wsl.exe` is never started, the probe's `run` is faked --
except `test_live_oracle_readiness_*` (BL-168 WO-4-B), a read-only probe of the real oracle.
Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import inspect_adapter, oracle_runtime
from os_organism.E3.assessment.contracts import ContractError
from os_organism.E3.assessment.execution import AssessmentExecutionError
from os_organism.E3.assessment.oracle_runtime import (
    DEFAULT_ORACLE_DISTRO,
    DEFAULT_ORACLE_PYTHON,
    OracleCheck,
    OracleConfigError,
    OracleNotReady,
    OracleRuntime,
    check_oracle_readiness,
    probe_oracle_runtime,
    resolve_oracle_runtime,
    version_mismatch,
)
from os_organism.E3.assessment.provenance_snapshot import (
    capture_instrument_snapshot,
    oracle_runtime_fact,
)

VALUE = {"interpreter": DEFAULT_ORACLE_PYTHON, "python_version": "3.12.3", "inspect_ai_version": "0.3.297"}
IMAGE = "python@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea"
IMAGE_ID = "sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea"
INSPECTED = f"{IMAGE_ID} [{IMAGE}]\n"


# --- the resolver ---------------------------------------------------------------------

@pytest.mark.tier_b
def test_the_defaults_are_the_version_matched_venv_in_ubuntu():
    assert resolve_oracle_runtime({}) == OracleRuntime(
        "/home/gepetto/.local/share/gepetto-assessment/bl167-inspect-0.3.297/bin/python", "Ubuntu-24.04")
    assert resolve_oracle_runtime({oracle_runtime.ORACLE_PYTHON_VARIABLE: ""}).python == DEFAULT_ORACLE_PYTHON


@pytest.mark.tier_b
def test_the_environment_overrides_both_values():
    runtime = resolve_oracle_runtime({"OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON": "/opt/oracle/bin/python3.12",
                                      "OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO": "Debian"})
    assert runtime.to_dict() == {"python": "/opt/oracle/bin/python3.12", "distro": "Debian"}
    assert OracleRuntime(**runtime.to_dict()) == runtime


@pytest.mark.parametrize("variable,value", [
    ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "bin/python"),
    ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "/opt/oracle/bin/"),
    ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "/opt/my oracle/python"),
    ("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", "C:\\oracle\\python.exe"),
    ("OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO", "-d Ubuntu"),
    ("OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO", "Ubuntu;id"),
])
@pytest.mark.tier_b
def test_an_invalid_value_is_a_config_error(variable, value):
    with pytest.raises(OracleConfigError, match=variable):
        resolve_oracle_runtime({variable: value})


@pytest.mark.tier_b
def test_the_command_runs_the_configured_interpreter(monkeypatch):
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    assert OracleRuntime("/opt/oracle/bin/python", "Debian").command("-B", "/mnt/d/driver.py") == [
        "wsl.exe", "-d", "Debian", "--", "/opt/oracle/bin/python", "-B", "/mnt/d/driver.py"]


@pytest.mark.tier_b
def test_no_oracle_location_literal_is_left_in_the_adapter():
    source = Path(inspect_adapter.__file__).read_text(encoding="utf-8")
    assert "/home/gepetto" not in source and "gepetto-assessment/" not in source
    assert "Ubuntu-24.04" not in source


# --- the probe and its fact shapes ----------------------------------------------------

def fake_run(seen, *, stdout="", returncode=0, stderr="", raises=None):
    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        if raises is not None:
            raise raises
        return SimpleNamespace(stdout=stdout, returncode=returncode, stderr=stderr)
    return run


def per_command(seen, *, interpreter="", image=INSPECTED, image_returncode=0):
    """The interpreter probe and the `docker image inspect` answer differently."""
    def run(argv, **kwargs):
        seen.append((argv, kwargs))
        if "docker" in argv:
            return SimpleNamespace(stdout=image, returncode=image_returncode, stderr="No such image")
        return SimpleNamespace(stdout=interpreter, returncode=0, stderr="")
    return run


@pytest.mark.tier_b
def test_one_probe_call_answers_the_observed_value(monkeypatch):
    """One interpreter probe plus one `docker image inspect` (WO-1-F3a-1)."""
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    seen = []
    fact = probe_oracle_runtime(resolve_oracle_runtime({}), run=per_command(seen, interpreter=json.dumps(VALUE) + "\n"))
    assert len(seen) == 2
    argv, kwargs = seen[0]
    assert argv == ["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", DEFAULT_ORACLE_PYTHON, "-c",
                    oracle_runtime.PROBE_PROGRAM]
    assert (kwargs["check"], kwargs["timeout"]) == (False, 30)
    inspect = ["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", "docker", "image", "inspect", "--format",
               "{{.Id}} {{.RepoDigests}}", IMAGE]
    assert seen[1][0] == inspect and (seen[1][1]["check"], seen[1][1]["timeout"]) == (False, 30)
    assert fact == {"value": VALUE, "declared": DEFAULT_ORACLE_PYTHON,
                    "source": f"wsl.exe -d Ubuntu-24.04 -- {DEFAULT_ORACLE_PYTHON} -c <probe>",
                    "sandbox_image_digest": {"value": {"image_id": IMAGE_ID, "repo_digests": [IMAGE]},
                                             "source": " ".join(inspect), "declared": IMAGE}}


@pytest.mark.parametrize("image,returncode,reason", [
    ("", 1, "image inspect exited 1: No such image"),
    ("garbage\n", 0, "image inspect answered 'garbage'"),
])
@pytest.mark.tier_b
def test_an_absent_sandbox_image_is_a_reason(monkeypatch, image, returncode, reason):
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    fact = probe_oracle_runtime(resolve_oracle_runtime({}), run=per_command(
        [], interpreter=json.dumps(VALUE), image=image, image_returncode=returncode))
    assert fact["value"] == VALUE and fact["sandbox_image_digest"] == {"reason": reason}


@pytest.mark.parametrize("behaviour,reason", [
    ({"raises": FileNotFoundError("wsl.exe")}, "oracle probe failed: FileNotFoundError: wsl.exe"),
    ({"raises": subprocess.TimeoutExpired("wsl.exe", 30)}, "oracle probe failed: TimeoutExpired"),
    ({"returncode": 1, "stderr": "No module named inspect_ai"}, "oracle probe exited 1: No module named inspect_ai"),
    ({"stdout": "not json"}, "oracle probe answered without JSON"),
    ({"stdout": json.dumps({"interpreter": "/x"})}, "oracle probe answered ['interpreter']"),
])
@pytest.mark.tier_b
def test_a_failed_probe_is_a_reason(behaviour, reason):
    fact = probe_oracle_runtime(resolve_oracle_runtime({}), run=fake_run([], **behaviour))
    assert set(fact) == {"reason", "sandbox_image_digest"} and fact["reason"].startswith(reason)
    assert set(fact["sandbox_image_digest"]) == {"reason"}


@pytest.mark.tier_b
def test_the_probe_program_is_deterministic_for_one_interpreter():
    """The `-c` program itself, run on this world's interpreter twice (no WSL)."""
    answers = [json.loads(subprocess.run([sys.executable, "-c", oracle_runtime.PROBE_PROGRAM], capture_output=True,
                                         text=True, check=True).stdout) for _ in range(2)]
    assert answers[0] == answers[1]
    assert set(answers[0]) == set(VALUE) and answers[0]["inspect_ai_version"] == version("inspect_ai")


@pytest.mark.tier_b
def test_the_snapshot_fact_is_observed_or_unknown():
    supplied = {"value": VALUE, "source": "wsl.exe -d D -- P -c <probe>", "declared": DEFAULT_ORACLE_PYTHON}
    assert oracle_runtime_fact(supplied) == {
        "status": "OBSERVED", "value": VALUE, "source": "wsl.exe -d D -- P -c <probe>",
        "declared": DEFAULT_ORACLE_PYTHON, "equal_to_declared": True}
    moved = supplied | {"value": VALUE | {"interpreter": "/usr/bin/python3.12"}}
    assert oracle_runtime_fact(moved)["equal_to_declared"] is False
    assert oracle_runtime_fact({"reason": "wsl.exe missing"}) == {"status": "UNKNOWN", "reason": "wsl.exe missing"}
    for bad in ({}, {"reason": " "}, {"value": VALUE}, supplied | {"extra": 1},
                supplied | {"value": {"interpreter": "/x"}},
                supplied | {"sandbox_image_digest": {}},
                supplied | {"sandbox_image_digest": {"value": {"image_id": IMAGE_ID}, "source": "s",
                                                     "declared": IMAGE}}):
        with pytest.raises(ContractError, match="oracle_runtime"):
            oracle_runtime_fact(bad)
    # WO-1-F3a-1: the sandbox image digest, in either shape of the fact.
    image = {"value": {"image_id": IMAGE_ID, "repo_digests": [IMAGE]}, "source": "docker image inspect",
             "declared": IMAGE}
    assert oracle_runtime_fact(supplied | {"sandbox_image_digest": image})["sandbox_image_digest"] == {
        "status": "OBSERVED", "value": {"image_id": IMAGE_ID, "repo_digests": [IMAGE]},
        "source": "docker image inspect", "declared": IMAGE, "equal_to_declared": True}
    other = image | {"value": {"image_id": IMAGE_ID, "repo_digests": ["python@sha256:" + "1" * 64]}}
    assert oracle_runtime_fact(supplied | {"sandbox_image_digest": other})["sandbox_image_digest"][
        "equal_to_declared"] is False
    assert oracle_runtime_fact({"reason": "offline", "sandbox_image_digest": {"reason": "no daemon"}}) == {
        "status": "UNKNOWN", "reason": "offline",
        "sandbox_image_digest": {"status": "UNKNOWN", "reason": "no daemon"}}


@pytest.mark.tier_b
def test_the_fact_enters_only_a_snapshot_that_is_given_one():
    plain = capture_instrument_snapshot()
    assert "oracle_runtime" not in plain.payload
    probed = capture_instrument_snapshot(oracle_runtime={"reason": "offline"})
    assert probed.payload["oracle_runtime"] == {"status": "UNKNOWN", "reason": "offline"}
    assert probed.snapshot_id != plain.snapshot_id


def test_only_an_observed_foreign_inspect_is_a_mismatch():
    observed = {"value": VALUE, "source": "s", "declared": DEFAULT_ORACLE_PYTHON}
    assert version_mismatch(observed, "0.3.297") is None
    assert version_mismatch(observed, "0.3.280") == (
        "oracle inspect_ai 0.3.297 differs from the assessment world's 0.3.280")
    assert version_mismatch({"reason": "offline"}, "0.3.280") is None
    assert version_mismatch(None, "0.3.280") is None


# --- F158-09 at the adapter seam --------------------------------------------------------

@pytest.mark.parametrize("endpoint", ["http://user:pw@spark:8000/v1", "https://token@spark/v1",
                                      "http://:pw@spark:8000/v1"])
@pytest.mark.tier_b
def test_the_models_url_refuses_userinfo(endpoint):
    with pytest.raises(AssessmentExecutionError, match="must not contain userinfo"):
        inspect_adapter._models_url(endpoint)
    assert inspect_adapter._models_url("http://spark:8000/v1/") == "http://spark:8000/v1/models"


# --- readiness before a run that needs the oracle (BL-168 WO-4-B, F168-10) -------------

READY = {"python_version": "3.12.3", "inspect_ai_version": "0.3.297"}
NO_INSPECT = "ModuleNotFoundError: No module named 'inspect_ai'"


def readiness_run(seen, *, answer=READY, returncode=0, raises=None, image=INSPECTED, image_returncode=0,
                  image_raises=None):
    """The readiness probe and the `docker image inspect` answer independently."""
    def run(argv, **kwargs):
        seen.append(list(argv))
        if "docker" in argv:
            if image_raises is not None:
                raise image_raises
            return SimpleNamespace(stdout=image, returncode=image_returncode, stderr="No such image")
        if raises is not None:
            raise raises
        stdout = answer if isinstance(answer, str) else json.dumps(answer)
        return SimpleNamespace(stdout=stdout, returncode=returncode, stderr="execvpe(/x/python) failed")
    return run


@pytest.mark.tier_b
def test_a_ready_oracle_passes_with_two_read_only_calls(monkeypatch):
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    seen = []
    assert check_oracle_readiness(resolve_oracle_runtime({}), run=readiness_run(seen)) is None
    assert seen == [["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", DEFAULT_ORACLE_PYTHON, "-c",
                     oracle_runtime.READINESS_PROGRAM],
                    ["wsl.exe", "-d", DEFAULT_ORACLE_DISTRO, "--", "docker", "image", "inspect", "--format",
                     "{{.Id}} {{.RepoDigests}}", IMAGE]]


@pytest.mark.parametrize("behaviour,checks", [
    ({"returncode": 1, "answer": ""}, ["INTERPRETER_UNREACHABLE"]),
    ({"raises": FileNotFoundError("wsl.exe")}, ["INTERPRETER_UNREACHABLE"]),
    ({"answer": READY | {"python_version": "3.14.4"}}, ["PYTHON_VERSION_MISMATCH"]),
    ({"answer": {"python_version": "3.12.3", "inspect_ai_error": NO_INSPECT}}, ["INSPECT_AI_MISSING"]),
    ({"answer": READY | {"inspect_ai_version": "0.3.263"}}, ["INSPECT_AI_VERSION_MISMATCH"]),
    ({"image": "", "image_returncode": 1}, ["SANDBOX_IMAGE_MISSING"]),
    ({"image": f"{IMAGE_ID} [python@sha256:{'1' * 64}]\n"}, ["SANDBOX_IMAGE_MISSING"]),
    # Unknown is never ready.
    ({"raises": subprocess.TimeoutExpired("wsl.exe", 30)}, ["ORACLE_UNOBSERVED"]),
    ({"answer": "not json"}, ["ORACLE_UNOBSERVED"]),
    ({"answer": {"python_version": "3.12.3"}}, ["ORACLE_UNOBSERVED"]),
    ({"answer": READY | {"inspect_ai_error": NO_INSPECT}}, ["ORACLE_UNOBSERVED"]),
    ({"answer": READY | {"python_version": None}}, ["ORACLE_UNOBSERVED"]),
    ({"image": "garbage\n"}, ["ORACLE_UNOBSERVED"]),
    ({"image_raises": subprocess.TimeoutExpired("wsl.exe", 30)}, ["ORACLE_UNOBSERVED"]),
    # Every failed check is named, not only the first.
    ({"answer": {"python_version": "3.14.4", "inspect_ai_error": NO_INSPECT}, "image": "", "image_returncode": 1},
     ["PYTHON_VERSION_MISMATCH", "INSPECT_AI_MISSING", "SANDBOX_IMAGE_MISSING"]),
])
def test_each_failed_or_unobserved_check_refuses_typed(monkeypatch, behaviour, checks):
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    seen = []
    with pytest.raises(OracleNotReady) as refused:
        check_oracle_readiness(resolve_oracle_runtime({}), run=readiness_run(seen, **behaviour))
    assert [check.value for check in refused.value.checks] == checks
    assert str(refused.value).startswith("ORACLE_NOT_READY: " + checks[0])
    assert len(seen) == 2 and not any("pull" in argv or "install" in argv for argv in seen), "nothing is repaired"


@pytest.mark.tier_b
def test_only_the_run_start_asks_for_readiness():
    """MUST 2: no other production module calls the gate, so no other command can be blocked."""
    root = Path(oracle_runtime.__file__).parent
    callers = sorted(path.relative_to(root).as_posix() for path in root.rglob("*.py")
                     if ".venv" not in path.parts and "tests" not in path.parts
                     and "check_oracle_readiness(" in path.read_text(encoding="utf-8"))
    assert callers == ["method_v2_runner.py", "oracle_runtime.py"]


def test_the_expectation_is_the_pin_not_the_observation(monkeypatch):
    """The same observed answer refuses once the pin it is held against moves."""
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    monkeypatch.setattr(oracle_runtime, "EXPECTED_PYTHON_VERSION", "3.12.4")
    with pytest.raises(OracleNotReady) as refused:
        check_oracle_readiness(resolve_oracle_runtime({}), run=readiness_run([]))
    assert refused.value.checks == (OracleCheck.PYTHON_VERSION_MISMATCH,)


@pytest.mark.parametrize("isolate,checks", [
    ([], [OracleCheck.PYTHON_VERSION_MISMATCH]),
    (["-S"], [OracleCheck.PYTHON_VERSION_MISMATCH, OracleCheck.INSPECT_AI_MISSING]),
])
@pytest.mark.tier_b
def test_the_readiness_program_really_imports_inspect_ai(monkeypatch, isolate, checks):
    """The `-c` program on this world's interpreter (Python 3.14, no WSL): it imports this world's
    inspect_ai; without site-packages (`-S`) the import fails and is told apart."""
    # Before the patch: `oracle_runtime.os` is the global `os`, and a metadata lookup under a
    # patched os.name caches PosixPath objects that break every later version() on this worker.
    assert version("inspect_ai") == oracle_runtime.EXPECTED_INSPECT_AI_VERSION
    monkeypatch.setattr(oracle_runtime.os, "name", "posix")

    def run(argv, **kwargs):
        if "docker" in argv:
            return SimpleNamespace(stdout=INSPECTED, returncode=0, stderr="")
        return subprocess.run([argv[0], "-I", *isolate, *argv[1:]], **kwargs)

    with pytest.raises(OracleNotReady) as refused:
        check_oracle_readiness(resolve_oracle_runtime({}), run=run, image=IMAGE)
    assert list(refused.value.checks) == checks


@pytest.mark.tier_b
def test_live_oracle_readiness_on_the_configured_wsl_oracle(monkeypatch):
    """Read-only, against the real oracle: the version reads, the import and one `docker image
    inspect`. It is ready; an absent image and a moved pin refuse. Nothing is repaired or pulled."""
    runtime = resolve_oracle_runtime()
    seen = []

    def recording(argv, **kwargs):
        seen.append(list(argv))
        return subprocess.run(argv, **kwargs)

    check_oracle_readiness(runtime, run=recording)
    with pytest.raises(OracleNotReady) as absent:
        check_oracle_readiness(runtime, run=recording, image="python@sha256:" + "0" * 64)
    assert absent.value.checks == (OracleCheck.SANDBOX_IMAGE_MISSING,)
    monkeypatch.setattr(oracle_runtime, "EXPECTED_INSPECT_AI_VERSION", "0.3.278")
    with pytest.raises(OracleNotReady) as moved:
        check_oracle_readiness(runtime, run=recording)
    assert moved.value.checks == (OracleCheck.INSPECT_AI_VERSION_MISMATCH,)
    assert len(seen) == 6
    assert all(argv[-2:] == ["-c", oracle_runtime.READINESS_PROGRAM]
               or argv[-6:-1] == ["docker", "image", "inspect", "--format", "{{.Id}} {{.RepoDigests}}"]
               for argv in seen)
    assert not any("pull" in argv for argv in seen)
