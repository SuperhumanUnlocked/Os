"""BL-158 WO-1-F3a-1: the Coding sandbox case contract, driver and timeout matrix.

No WSL, no Docker, no model: the driver runs against a fake Inspect sandbox
class and the launcher against a fake `run`. The live parity run of the
migrated case is `test_method_v2_private.py::test_isolated_oracle_matrix`.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""
import ast
import asyncio
import copy
import json
import os
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from os_organism.E3.assessment import scoring
from os_organism.E3.assessment.execution import AssessmentExecutionError
from os_organism.E3.assessment.instruments.sandbox import (
    contract,
    driver,
    harness,
    provision,
)
from os_organism.E3.assessment.instruments.sandbox.contract import (
    SandboxCase,
    SandboxCaseError,
    case_identity,
    load_case,
    oracle_identity,
    validate_manifest,
)
from os_organism.E3.assessment.inventory import (
    METHOD_V2_FIXTURE,
    maintenance_case,
    method_v2_private_tasks,
)
from os_organism.E3.assessment.oracle_runtime import OracleRuntime

RUNTIME = OracleRuntime("/opt/oracle/bin/python", "Debian")


# --- the case contract ------------------------------------------------------------------

@pytest.mark.tier_b
def test_the_maintenance_case_is_the_first_contract_case():
    case = maintenance_case()
    assert case.case_id == "repository-maintenance-retry-queue"
    assert sorted(case.fixture) == case.manifest["fixture"]["files"] and len(case.fixture) == 7
    assert case.allowed_writes == ("dispatch/__init__.py", "dispatch/formatting.py", "dispatch/model.py",
                                   "dispatch/selection.py")
    assert sorted(case.hidden) == ["expected.json", "input.json", "program.py"]
    assert (case.exec_timeout_seconds, case.driver_wall_seconds, case.host_timeout_seconds) == (5, 120, 150)
    assert case.manifest["image"] == contract.profile_image() == (
        "python@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea")
    task = method_v2_private_tasks()[1]
    assert task.assets["oracle_identity"] == oracle_identity(case)
    assert tuple(task.assets["allowed_writes"]) == case.allowed_writes
    assert task.assets["sandbox_case"] == case.case_id


def manifest(**changes):
    value = copy.deepcopy(maintenance_case().manifest)
    for key, item in changes.items():
        value[key] = item
    return value


def nested(path, item):
    value = manifest()
    target = value
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = item
    return value


@pytest.mark.parametrize("bad", [
    manifest(schema="gepetto.sandbox_case/2"),
    manifest(id="Repository"),
    manifest(image="python:3.12-slim"),
    {key: value for key, value in manifest().items() if key != "limits"},
    manifest(extra=1),
    nested(("fixture", "files"), ["tests/checks.py", "README.md"]),                  # unsorted
    nested(("fixture", "files"), ["README.md", "dispatch/__pycache__/x.cpython-312.pyc"]),
    nested(("fixture", "files"), ["../escape.py"]),
    nested(("fixture", "files"), ["/etc/passwd"]),
    nested(("fixture", "files"), ["dispatch\\model.py"]),
    manifest(allowed_writes=["dispatch/__init__.py", "dispatch/new.py"]),             # not a fixture file
    nested(("public", "command"), []),
    nested(("hidden", "kind"), "script"),
    nested(("hidden", "root"), "repository"),                                         # visible to the candidate
    nested(("hidden", "root"), "repository/hidden"),
    nested(("hidden", "expected"), "input.json"),
    nested(("limits", "exec_timeout_seconds"), 0),
    nested(("limits", "exec_timeout_seconds"), 5.0),
    nested(("limits", "driver_wall_seconds"), 10),                                    # <= 2 x exec timeout
])
@pytest.mark.tier_b
def test_an_invalid_manifest_is_refused(bad):
    with pytest.raises(SandboxCaseError):
        validate_manifest(bad)


@pytest.mark.tier_b
def test_a_hidden_test_suite_case_is_valid_and_cannot_overwrite_fixture_files():
    tests = manifest(hidden={"kind": "tests", "root": "hidden", "files": ["tests/test_hidden.py"],
                             "command": ["python", "-B", "-m", "unittest", "tests.test_hidden"]})
    assert validate_manifest(tests) is tests
    with pytest.raises(SandboxCaseError, match="overwrite"):
        validate_manifest(tests | {"hidden": tests["hidden"] | {"files": ["tests/checks.py"]}})


def copied_case(tmp_path):
    target = tmp_path / "case"
    shutil.copytree(METHOD_V2_FIXTURE, target, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def test_the_identity_covers_exactly_the_listed_files(tmp_path):
    """F158-16: an untracked file or a `__pycache__` beside the fixture never enters."""
    directory = copied_case(tmp_path)
    reference = load_case(directory)
    assert reference.identity == maintenance_case().identity == load_case(directory).identity
    (directory / "repository" / "dispatch" / "__pycache__").mkdir()
    (directory / "repository" / "dispatch" / "__pycache__" / "selection.cpython-312.pyc").write_bytes(b"\0" * 9)
    (directory / "repository" / "notes.txt").write_text("untracked", encoding="utf-8")
    (directory / "hidden" / "scratch.json").write_text("[]", encoding="utf-8")
    planted = load_case(directory)
    assert planted.identity == reference.identity and planted.fixture == reference.fixture
    (directory / "repository" / "README.md").write_text("changed", encoding="utf-8")
    assert load_case(directory).identity != reference.identity
    (directory / "repository" / "README.md").unlink()
    with pytest.raises(SandboxCaseError, match="missing"):
        load_case(directory)


@pytest.mark.tier_b
def test_a_case_must_name_the_profile_image(tmp_path):
    directory = copied_case(tmp_path)
    value = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    value["image"] = "python@sha256:" + "0" * 64
    (directory / "case.json").write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(SandboxCaseError, match="sandbox profile"):
        load_case(directory)


@pytest.mark.tier_b
def test_the_driver_restates_the_contract():
    case = maintenance_case()
    assert driver.case_identity(case.manifest, case.fixture, case.hidden) == case.identity
    assert case_identity(case.manifest, case.fixture, case.hidden) == case.identity
    assert driver.profile_image(contract.COMPOSE_FILE.read_text(encoding="utf-8")) == contract.profile_image()
    for name in ("PROTECTED_CHANGE", "NONTERMINATION", "SANDBOX_TIMEOUT", "DRIVER_WALL_TIMEOUT",
                 "PROFILE_MISMATCH", "EXEC_TIMEOUT", "DRIVER_WALL"):
        assert getattr(driver, name) == getattr(contract, name)
    assert scoring._ORACLE_PROTECTED_CHANGE == contract.PROTECTED_CHANGE
    assert scoring._ORACLE_NONTERMINATION == contract.NONTERMINATION
    assert scoring._ORACLE_EXEC_TIMEOUT == contract.EXEC_TIMEOUT
    assert product_imports(contract.DRIVER_FILE.read_text(encoding="utf-8")) == []


#: Both layouts' package names: the driver runs standalone under the Inspect
#: sandbox launcher, so it may import neither the product nor its v1 name.
PRODUCT_PACKAGES = ("os_organism", "Gepetto")


def product_imports(source: str) -> list[str]:
    """Every import in `source` that reaches a product package, read structurally.

    Covers `import X`, `import X.Y as Z`, `from X.Y import Z`, a relative import
    (which can only resolve inside the package that holds the driver) and a
    literal `importlib.import_module` / `__import__` argument.
    """

    def product(name: str) -> bool:
        return name.split(".", 1)[0] in PRODUCT_PACKAGES

    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if product(alias.name)]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                found.append("." * node.level + (node.module or ""))
            elif node.module and product(node.module):
                found.append(node.module)
        elif (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
              and isinstance(node.args[0].value, str) and product(node.args[0].value)
              and ast.unparse(node.func) in ("importlib.import_module", "import_module", "__import__")):
            found.append(node.args[0].value)
    return found


def test_the_security_profile_is_unchanged():
    profile = contract.COMPOSE_FILE.read_text(encoding="utf-8")
    for line in ("pull_policy: never", "network_mode: none", "read_only: true", "cap_drop: [ALL]",
                 "security_opt: [no-new-privileges:true]", "pids_limit: 64", "mem_limit: 256m", "cpus: 1",
                 "/workspace:rw,noexec,nosuid,size=16m,mode=1777", "/tmp:rw,noexec,nosuid,size=16m,mode=1777"):
        assert line in profile
    assert "volumes:" not in profile and "build:" not in profile


# --- the driver on a fake sandbox ---------------------------------------------------------

def fake_environment(*, public="pass", hidden="match", init=None):
    """An Inspect sandbox class double. `public`/`hidden`: pass|fail|timeout|hang|match|mismatch."""
    calls = []
    expected = maintenance_case().hidden["expected.json"]

    class Sandbox:
        async def write_file(self, path, contents):
            calls.append(("write", path))

        async def exec(self, command, input=None, timeout=None, timeout_retry=True, user=None):
            stage = "public" if not any(c[0] == "exec" for c in calls) else "hidden"
            calls.append(("exec", stage, timeout, timeout_retry, user))
            behaviour = public if stage == "public" else hidden
            if behaviour == "timeout":
                raise TimeoutError("exec")
            if behaviour == "hang":
                await asyncio.sleep(30)
            stdout = expected if behaviour == "match" else "[]"
            return SimpleNamespace(success=behaviour in ("pass", "match"), stdout=stdout)

    class Environment:
        @classmethod
        async def task_init(cls, name, config):
            calls.append(("task_init",))
            if init == "timeout":
                raise TimeoutError("compose up")

        @classmethod
        async def sample_init(cls, name, config, metadata):
            calls.append(("sample_init",))
            return {"default": Sandbox()}

        @classmethod
        async def sample_cleanup(cls, name, config, environments, interrupted):
            calls.append(("sample_cleanup",))

        @classmethod
        async def task_cleanup(cls, name, config, cleanup):
            calls.append(("task_cleanup",))

    return Environment, calls


def candidate(**changes):
    files = dict(maintenance_case().fixture)
    files.update(changes)
    return files


def drive(files, wall=None, **behaviour):
    environment, calls = fake_environment(**behaviour)
    result = asyncio.run(driver.run(maintenance_case().payload(files), environment, wall))
    return result, calls


def test_a_completed_case_reports_both_stages():
    result, calls = drive(candidate())
    assert result["passed"] is True and result["public_tests"] is True
    assert result["hidden_result"] == {"kind": "program", "exit_ok": True, "matched": True, "passed": True}
    assert (result["provider"], result["assessor_only"], result["sandbox_cleaned"]) == ("inspect/docker", True, True)
    assert result["case_identity"] == maintenance_case().identity
    assert set(result["timings"]) == {"public_seconds", "hidden_seconds", "total_seconds"}
    assert [c for c in calls if c[0] == "exec"] == [("exec", "public", 5, False, "65534:65534"),
                                                    ("exec", "hidden", 5, False, "65534:65534")]
    assert calls[-2:] == [("sample_cleanup",), ("task_cleanup",)]
    failed, _ = drive(candidate(), hidden="mismatch")
    assert failed["passed"] is False and failed["hidden_result"]["matched"] is False


@pytest.mark.parametrize("files", [
    candidate(**{"tests/checks.py": ""}),
    candidate(**{"pyproject.toml": "changed"}),
    candidate(**{"../escape.py": "pass"}),
    candidate(**{"dispatch/new.py": "pass"}),
    {name: text for name, text in candidate().items() if name != "README.md"},
    candidate(**{"dispatch/model.py": "x" * 65537}),
])
def test_a_change_outside_the_allowed_writes_never_starts_the_sandbox(files):
    result, calls = drive(files)
    assert (result["passed"], result["reason"], result["provider"]) == (False, "fixture_or_protected_file_changed",
                                                                         None)
    assert calls == []


@pytest.mark.tier_b
@pytest.mark.parametrize("behaviour,passed", [({}, True), ({"hidden": "mismatch"}, False)])
def test_an_allowed_write_runs_the_sandbox(behaviour, passed):
    """An allowed write is written into the sandbox before any exec, and the verdict is the sandbox's."""
    result, calls = drive(candidate(**{"dispatch/selection.py": "def retry_ids(events):\n    return []\n"}),
                          **behaviour)
    write = ("write", "/workspace/dispatch/selection.py")
    assert write in calls
    first_exec = next(i for i, c in enumerate(calls) if c[0] == "exec")
    assert calls.index(write) < first_exec
    assert result.get("reason") != "fixture_or_protected_file_changed"
    assert result["provider"] == "inspect/docker"
    assert result["passed"] is passed


def test_failing_public_tests_fail_the_case_even_when_the_hidden_oracle_passes():
    """Both stages must pass: a candidate the hidden oracle accepts still fails on red public tests."""
    result, _ = drive(candidate(), public="fail")
    assert result["public_tests"] is False and result["hidden_result"]["passed"] is True
    assert result["passed"] is False


# --- F158-19: the timeout matrix ----------------------------------------------------------

def test_the_timeout_matrix(monkeypatch):
    rows = {}
    rows["exec_public"], _ = drive(candidate(), public="timeout")
    rows["exec_hidden"], _ = drive(candidate(), hidden="timeout")
    rows["lifecycle"], _ = drive(candidate(), init="timeout")
    rows["wall"], wall_calls = drive(candidate(), wall=0.2, public="hang")

    def expired(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
    rows["host"] = harness.run_case(maintenance_case(), candidate(), RUNTIME, run=expired)

    assert rows["exec_public"]["reason"] == rows["exec_hidden"]["reason"] == "nontermination"
    assert rows["exec_public"]["timeout"] == {"kind": "EXEC_TIMEOUT", "stage": "public", "seconds": 5}
    assert rows["exec_hidden"]["timeout"] == {"kind": "EXEC_TIMEOUT", "stage": "hidden", "seconds": 5}
    assert rows["exec_hidden"]["public_tests"] is True
    assert rows["lifecycle"]["reason"] == "sandbox_timeout" and "timeout" not in rows["lifecycle"]
    assert rows["wall"]["reason"] == "driver_wall_timeout"
    assert rows["wall"]["timeout"] == {"kind": "DRIVER_WALL", "seconds": 0.2}
    assert rows["wall"]["sandbox_cleaned"] is True and wall_calls[-1] == ("task_cleanup",)
    assert rows["host"]["reason"] == "host_timeout" and rows["host"]["timeout"] == {"kind": "HOST_TIMEOUT",
                                                                                   "seconds": 150}
    assert rows["host"]["sandbox_cleaned"] is False
    for name, row in rows.items():
        assert row["passed"] is False, name
        if name != "host":
            assert row["sandbox_cleaned"] is True, name

    # Attribution: only the candidate's own exec timeout is MODEL.
    from os_organism.E3.assessment.tests.test_method_v2_private import (
        attributed,
        evidence,
    )
    task = method_v2_private_tasks()[1]
    verdicts = {}
    for name, row in rows.items():
        evaluation, verdict = attributed(task, evidence(task, oracle=row), "QUALIFICATION")
        verdicts[name] = (evaluation.failure_origin.value, verdict["attribution"])
    assert verdicts == {"exec_public": ("model", "MODEL"), "exec_hidden": ("model", "MODEL"),
                        "lifecycle": ("harness", "GEPETTO"), "wall": ("harness", "GEPETTO"),
                        "host": ("harness", "GEPETTO")}


# --- the launcher -------------------------------------------------------------------------

def answering(stdout, returncode=0, seen=None):
    def run(argv, **kwargs):
        if seen is not None:
            seen.append((argv, kwargs))
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="boom")
    return run


def test_the_launcher_sends_contents_only_and_checks_the_case(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    case = maintenance_case()
    seen = []
    good = {"passed": True, "case_identity": case.identity}
    assert harness.run_case(case, candidate(), RUNTIME, run=answering(json.dumps(good), seen=seen)) == good
    argv, kwargs = seen[0]
    assert argv[:5] == ["wsl.exe", "-d", "Debian", "--", "/opt/oracle/bin/python"]
    assert argv[5] == "-B" and argv[6].startswith("/mnt/") and argv[6].endswith("/instruments/sandbox/driver.py")
    assert (kwargs["timeout"], kwargs["check"], kwargs.get("shell")) == (150, False, None)
    assert json.loads(kwargs["input"]) == case.payload(candidate())
    other = harness.run_case(case, candidate(), RUNTIME, run=answering(json.dumps(good | {"case_identity": "x"})))
    assert (other["passed"], other["reason"]) == (False, "case_identity_mismatch")
    with pytest.raises(AssessmentExecutionError, match="boom"):
        harness.run_case(case, candidate(), RUNTIME, run=answering("", returncode=1))
    for stdout in ("not json", "[]"):
        with pytest.raises(AssessmentExecutionError, match="invalid evidence"):
            harness.run_case(case, candidate(), RUNTIME, run=answering(stdout))


# --- provisioning -------------------------------------------------------------------------

IMAGE = "python@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea"
INSPECTED = "sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea [" + IMAGE + "]\n"


@pytest.mark.tier_b
def test_provisioning_dry_run_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.delenv("OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO", raising=False)
    monkeypatch.delenv("OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("a dry run runs nothing")
    assert provision.main(["--dry-run"], run=forbidden) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["image"] == IMAGE
    assert printed["commands"] == [
        ["wsl.exe", "-d", "Ubuntu-24.04", "--", "docker", "pull", IMAGE],
        ["wsl.exe", "-d", "Ubuntu-24.04", "--", "docker", "image", "inspect", "--format",
         "{{.Id}} {{.RepoDigests}}", IMAGE]]


@pytest.mark.tier_b
def test_provisioning_pulls_then_verifies_the_exact_digest(monkeypatch):
    monkeypatch.setattr(os, "name", "nt")
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        return SimpleNamespace(returncode=0, stdout=INSPECTED if "inspect" in argv else "", stderr="")
    outcome = provision.provision(RUNTIME, IMAGE, run=run)
    assert outcome["present"] is True and [argv[4:6] for argv in seen] == [["docker", "pull"], ["docker", "image"]]
    assert outcome["fact"]["value"] == {"image_id": INSPECTED.split()[0], "repo_digests": [IMAGE]}

    def absent(argv, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="No such image")
    missing = provision.provision(RUNTIME, IMAGE, run=absent)
    assert missing["present"] is False and missing["fact"]["reason"].startswith("image inspect exited 1")
    assert missing["pull"]["returncode"] == 1


@pytest.mark.tier_b
def test_sandbox_case_is_a_value():
    case = maintenance_case()
    assert isinstance(case, SandboxCase) and case == maintenance_case()
