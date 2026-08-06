# ---
# Header_Standard: "V1.4"
# Title: "Lane Executor Shell Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DevTools.Tests.LaneExec"
# FilePath: "Gepetto/EC/devtools/tests/test_lane_exec.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Status: "Active"
# Summary: >
#   Proves tools/lane-exec.ps1 runs -Command under one explicitly resolved
#   PowerShell 7, identically whatever edition launched the wrapper, blocks
#   fail-closed when no 7 is available, and leaves the canonical-Python PATH
#   binding and child exit codes intact. Driven against disposable lane roots.
# DocID: "devtools-tests-lane-exec-001"
# Visibility: "Visible"
# ---

"""Shell-resolution guards for the lane executor wrapper."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[4]
_TOOL = _REPO_ROOT / "tools" / "lane-exec.ps1"

# The wrapper must stay runnable under 5.1 while starting a 7 child, so both
# editions are used as LAUNCHERS here. That is a different axis from the child:
# the child is always 7, and proving it is the point of this module.
_LAUNCHER_EDITIONS = ("powershell", "pwsh")


def _installed(names):
    """Resolved absolute paths for the named commands, deduplicated."""
    found, seen = [], set()
    for name in names:
        path = shutil.which(name)
        if path is None:
            continue
        path = str(Path(path).resolve())
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        found.append((name, path))
    return found


_LAUNCHERS = _installed(_LAUNCHER_EDITIONS)
_PWSH = next((path for name, path in _installed(("pwsh",))), None)
_WINDOWS_POWERSHELL = next((path for name, path in _installed(("powershell",))), None)

_LAUNCHER_PARAMS = [pytest.param(p, id=n) for n, p in _LAUNCHERS] \
    or [pytest.param(None, id="no-powershell")]

pytestmark = [
    pytest.mark.skipif(not _LAUNCHERS, reason="no PowerShell edition available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/lane-exec.ps1 missing"),
]

# The wrapper shells out to `python -m Gepetto.EC.devtools.provenance` with
# PYTHONPATH pinned to the lane root, so a disposable lane needs a real (tiny)
# copy of that package to be a genuine lane at all.
_MIRRORED = (
    "Gepetto/__init__.py",
    "Gepetto/EC/__init__.py",
    "Gepetto/EC/devtools/__init__.py",
    "Gepetto/EC/devtools/dep_surface.py",
    "Gepetto/EC/devtools/provenance.py",
    "Gepetto/EC/devtools/env_guard.py",
)

EXIT_OK, EXIT_PROVENANCE, EXIT_FATAL = 0, 1, 2


@pytest.fixture
def lane(tmp_path):
    """A disposable lane root that passes provenance."""
    root = tmp_path / "lane"
    for rel in _MIRRORED:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_REPO_ROOT / rel, dst)
    (root / "pyproject.toml").write_text("[project]\nname='disposable'\n", encoding="utf-8")
    return root


@pytest.fixture(params=_LAUNCHER_PARAMS)
def launcher(request):
    """The edition used to START the wrapper - never the one it must run under."""
    return request.param


def run_tool(launcher, lane, command, *extra, env=None):
    # sys.executable IS the canonical interpreter under pytest; using it keeps the
    # test honest about which python the wrapper is asked to bind.
    return subprocess.run(
        [launcher, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
         "-LaneRoot", str(lane), "-CanonicalPython", sys.executable,
         "-Command", command, *extra],
        capture_output=True, text=True, env=env,
    )


def shell_line(result):
    """The wrapper's reported shell line, or None if it never got that far."""
    for line in result.stdout.splitlines():
        if line.startswith("[*] Shell:"):
            return line
    return None


def sentinel_command(path):
    """A -Command that leaves proof on disk that the child really ran."""
    return "Set-Content -LiteralPath '%s' -Value ran" % path


# === the child is always PowerShell 7 ===

class TestChildEdition:
    def test_child_reports_psedition_core(self, launcher, lane):
        r = run_tool(launcher, lane, "$PSVersionTable.PSEdition")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "Core" in r.stdout

    def test_child_major_version_is_seven_or_higher(self, launcher, lane):
        r = run_tool(launcher, lane, "$PSVersionTable.PSVersion.Major")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        reported = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().isdigit()]
        assert reported, r.stdout
        assert int(reported[-1]) >= 7

    def test_resolved_shell_path_and_version_are_reported(self, launcher, lane):
        r = run_tool(launcher, lane, "$PSVersionTable.PSEdition")
        line = shell_line(r)
        assert line is not None, r.stdout + r.stderr
        assert "pwsh" in line.lower()
        assert "(PowerShell 7" in line
        # An absolute path, not a bare command name resolved at spawn time.
        quoted = line[len("[*] Shell:"):].split("(PowerShell")[0].strip()
        assert Path(quoted).is_absolute()
        assert Path(quoted).is_file()


@pytest.mark.skipif(len(_LAUNCHERS) < 2, reason="needs both PowerShell editions installed")
def test_every_launcher_selects_the_same_shell(lane):
    """The wrapper must not inherit the caller's edition: the same work order has
    to run under the same interpreter from 5.1 and from 7."""
    selected = []
    for _name, path in _LAUNCHERS:
        r = run_tool(path, lane, "$PSVersionTable.PSEdition")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        line = shell_line(r)
        assert line is not None, r.stdout + r.stderr
        selected.append(line)
    assert len(set(selected)) == 1, selected


# === fail-closed: no silent downgrade to Windows PowerShell ===

class TestNoFallback:
    def test_missing_pwsh_blocks_before_the_command(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        stripped = os.pathsep.join(
            p for p in os.environ.get("PATH", "").split(os.pathsep)
            if p and not (Path(p) / "pwsh.exe").exists()
        )
        env = dict(os.environ)
        env["PATH"] = stripped
        # Launch with an absolute path so removing pwsh from PATH cannot also
        # remove the launcher itself.
        r = run_tool(_WINDOWS_POWERSHELL or _PWSH, lane,
                     sentinel_command(sentinel), env=env)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists(), "the command ran despite no PowerShell 7"
        assert "(pwsh) not found" in r.stdout
        assert "fallback to Windows PowerShell" in r.stdout
        assert shell_line(r) is None

    @pytest.mark.skipif(_WINDOWS_POWERSHELL is None, reason="Windows PowerShell not installed")
    def test_override_pointing_at_windows_powershell_is_refused(self, launcher, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(launcher, lane, sentinel_command(sentinel),
                     "-PowerShellPath", _WINDOWS_POWERSHELL)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists(), "5.1 ran the command through the override"
        assert "Not a usable PowerShell 7" in r.stdout

    def test_override_with_a_missing_file_blocks(self, launcher, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(launcher, lane, sentinel_command(sentinel),
                     "-PowerShellPath", str(tmp_path / "nowhere" / "pwsh.exe"))
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-PowerShellPath not found" in r.stdout


@pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 not installed")
def test_override_selects_the_given_executable(lane):
    r = run_tool(_LAUNCHERS[0][1], lane, "$PSVersionTable.PSEdition",
                 "-PowerShellPath", _PWSH)
    assert r.returncode == EXIT_OK, r.stdout + r.stderr
    line = shell_line(r)
    assert line is not None and _PWSH in line, line


# === the wrapper's existing contract is untouched ===

class TestWrapperContract:
    def test_canonical_python_still_precedes_path_for_the_child(self, launcher, lane):
        r = run_tool(launcher, lane, "(Get-Command python).Source")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert os.path.normcase(sys.executable) in os.path.normcase(r.stdout)

    def test_lane_binding_reaches_the_child(self, launcher, lane):
        r = run_tool(launcher, lane, "$env:PYTHONPATH")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert os.path.normcase(str(lane.resolve())) in os.path.normcase(r.stdout)

    @pytest.mark.parametrize("code", [0, 1, 3, 7])
    def test_child_exit_code_propagates_unchanged(self, launcher, lane, code):
        r = run_tool(launcher, lane, "exit %d" % code)
        assert r.returncode == code, r.stdout + r.stderr

    def test_provenance_failure_blocks_before_shell_resolution(self, launcher, lane, tmp_path):
        """Ordering is the contract: provenance gate, PATH binding, shell, child.
        A lane that fails provenance must never reach the shell resolution."""
        (lane / ".venv").mkdir()          # forbidden for a non-primary lane (D23)
        sentinel = tmp_path / "ran.txt"
        r = run_tool(launcher, lane, sentinel_command(sentinel), "-NonPrimary")
        assert r.returncode == EXIT_PROVENANCE, r.stdout + r.stderr
        assert not sentinel.exists()
        assert shell_line(r) is None, "shell was resolved despite a provenance FAIL"
        assert "BLOCKED" in r.stdout
