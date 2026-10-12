"""BL-158 WO-1-D2: the QUALIFICATION oracle runtime is configuration and a snapshot fact.

No WSL and no model: `wsl.exe` is never started, the probe's `run` is faked.
"""
import json
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace

import pytest

from Gepetto.E3.assessment import inspect_adapter, oracle_runtime
from Gepetto.E3.assessment.contracts import ContractError
from Gepetto.E3.assessment.execution import AssessmentExecutionError
from Gepetto.E3.assessment.oracle_runtime import (
    DEFAULT_ORACLE_DISTRO,
    DEFAULT_ORACLE_PYTHON,
    OracleConfigError,
    OracleRuntime,
    probe_oracle_runtime,
    resolve_oracle_runtime,
    version_mismatch,
)
from Gepetto.E3.assessment.provenance_snapshot import (
    capture_instrument_snapshot,
    oracle_runtime_fact,
)

VALUE = {"interpreter": DEFAULT_ORACLE_PYTHON, "python_version": "3.12.3", "inspect_ai_version": "0.3.277"}
IMAGE = "python@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea"
IMAGE_ID = "sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea"
INSPECTED = f"{IMAGE_ID} [{IMAGE}]\n"


# --- the resolver ---------------------------------------------------------------------

def test_the_defaults_are_the_version_matched_venv_in_ubuntu():
    assert resolve_oracle_runtime({}) == OracleRuntime(
        "/home/gepetto/.local/share/gepetto-assessment/bl158-inspect-0.3.277/bin/python", "Ubuntu-24.04")
    assert resolve_oracle_runtime({oracle_runtime.ORACLE_PYTHON_VARIABLE: ""}).python == DEFAULT_ORACLE_PYTHON


def test_the_environment_overrides_both_values():
    runtime = resolve_oracle_runtime({"GEPETTO_ASSESSMENT_ORACLE_PYTHON": "/opt/oracle/bin/python3.12",
                                      "GEPETTO_ASSESSMENT_ORACLE_DISTRO": "Debian"})
    assert runtime.to_dict() == {"python": "/opt/oracle/bin/python3.12", "distro": "Debian"}
    assert OracleRuntime(**runtime.to_dict()) == runtime


@pytest.mark.parametrize("variable,value", [
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "bin/python"),
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "/opt/oracle/bin/"),
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "/opt/my oracle/python"),
    ("GEPETTO_ASSESSMENT_ORACLE_PYTHON", "C:\\oracle\\python.exe"),
    ("GEPETTO_ASSESSMENT_ORACLE_DISTRO", "-d Ubuntu"),
    ("GEPETTO_ASSESSMENT_ORACLE_DISTRO", "Ubuntu;id"),
])
def test_an_invalid_value_is_a_config_error(variable, value):
    with pytest.raises(OracleConfigError, match=variable):
        resolve_oracle_runtime({variable: value})


def test_the_command_runs_the_configured_interpreter(monkeypatch):
    monkeypatch.setattr(oracle_runtime.os, "name", "nt")
    assert OracleRuntime("/opt/oracle/bin/python", "Debian").command("-B", "/mnt/d/driver.py") == [
        "wsl.exe", "-d", "Debian", "--", "/opt/oracle/bin/python", "-B", "/mnt/d/driver.py"]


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
def test_a_failed_probe_is_a_reason(behaviour, reason):
    fact = probe_oracle_runtime(resolve_oracle_runtime({}), run=fake_run([], **behaviour))
    assert set(fact) == {"reason", "sandbox_image_digest"} and fact["reason"].startswith(reason)
    assert set(fact["sandbox_image_digest"]) == {"reason"}


def test_the_probe_program_is_deterministic_for_one_interpreter():
    """The `-c` program itself, run on this world's interpreter twice (no WSL)."""
    answers = [json.loads(subprocess.run([sys.executable, "-c", oracle_runtime.PROBE_PROGRAM], capture_output=True,
                                         text=True, check=True).stdout) for _ in range(2)]
    assert answers[0] == answers[1]
    assert set(answers[0]) == set(VALUE) and answers[0]["inspect_ai_version"] == version("inspect_ai")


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


def test_the_fact_enters_only_a_snapshot_that_is_given_one():
    plain = capture_instrument_snapshot()
    assert "oracle_runtime" not in plain.payload
    probed = capture_instrument_snapshot(oracle_runtime={"reason": "offline"})
    assert probed.payload["oracle_runtime"] == {"status": "UNKNOWN", "reason": "offline"}
    assert probed.snapshot_id != plain.snapshot_id


def test_only_an_observed_foreign_inspect_is_a_mismatch():
    observed = {"value": VALUE, "source": "s", "declared": DEFAULT_ORACLE_PYTHON}
    assert version_mismatch(observed, "0.3.277") is None
    assert version_mismatch(observed, "0.3.280") == (
        "oracle inspect_ai 0.3.277 differs from the assessment world's 0.3.280")
    assert version_mismatch({"reason": "offline"}, "0.3.280") is None
    assert version_mismatch(None, "0.3.280") is None


# --- F158-09 at the adapter seam --------------------------------------------------------

@pytest.mark.parametrize("endpoint", ["http://user:pw@spark:8000/v1", "https://token@spark/v1",
                                      "http://:pw@spark:8000/v1"])
def test_the_models_url_refuses_userinfo(endpoint):
    with pytest.raises(AssessmentExecutionError, match="must not contain userinfo"):
        inspect_adapter._models_url(endpoint)
    assert inspect_adapter._models_url("http://spark:8000/v1/") == "http://spark:8000/v1/models"
