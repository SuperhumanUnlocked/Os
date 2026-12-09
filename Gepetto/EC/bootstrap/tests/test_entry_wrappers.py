"""Evidence for the stable entry wrappers.

**Why these tests are unmarked.** `catalog_bootstrap.py` states that the
EC.Bootstrap member carries no marker deselection because the suite is pure
unit evidence, and that adding a `live`/`process` case obliges a catalog
declaration -- otherwise a substituting full-pytest run silently deselects it
and attests it as passed. These cases spawn subprocesses, so they would be
exactly that kind of case *if they were marked*. They are left unmarked on
purpose: an unmarked test is executed by every batch that selects this Family,
which keeps the claim and the execution the same set without a catalog edit.
Cataloguing `Gepetto/bin/` is routed to BL-138; nothing here anticipates it.

**Why no conftest.py.** Same reason `support.py` gives: a conftest is global
test infrastructure to the evidence planner (`GLOBAL_TEST_INFRA_CHANGE`) and
would broaden every future plan that touches it.

**What is deliberately not asserted.** Verb semantics of
`-m Gepetto.EC.bootstrap` are owned by the lifecycle CLI tests. This suite
proves the wrapper contract: resolve, check, exec, return the child exit.
The MCP adapter supplies a real, non-productive exec target for passthrough.

**Two addresses, one logic (BL-205).** The start logic lives in the
release-level entries `bin/os.cmd` and `bin/os-mcp.cmd`; `Gepetto/bin/gepetto.cmd`
and `gepetto-mcp.cmd` pass through to them and name themselves, so a refusal
reads the same as before. Every behavioural case runs through both addresses;
a synthetic root therefore carries all four files (`_install_entries`).
"""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

from Gepetto.EC.bootstrap.spawn import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[4]
BIN_DIR = REPO_ROOT / "Gepetto" / "bin"
OPERATOR_WRAPPER = BIN_DIR / "gepetto.cmd"
MCP_WRAPPER = BIN_DIR / "gepetto-mcp.cmd"
# BL-205: the release-level entries that hold the start logic.
RELEASE_BIN = REPO_ROOT / "bin"
OPERATOR_ENTRY = RELEASE_BIN / "os.cmd"
MCP_ENTRY = RELEASE_BIN / "os-mcp.cmd"
ENTRY_OF = {OPERATOR_WRAPPER: OPERATOR_ENTRY, MCP_WRAPPER: MCP_ENTRY,
            OPERATOR_ENTRY: OPERATOR_ENTRY, MCP_ENTRY: MCP_ENTRY}
ALL_LAUNCHERS = (OPERATOR_WRAPPER, MCP_WRAPPER, OPERATOR_ENTRY, MCP_ENTRY)

# The interpreter binding this AP is about. Written as a fragment and joined at
# runtime so that this evidence file does not itself become a second tracked
# place that spells out the productive interpreter path (M4/D1).
INTERPRETER_FRAGMENT = str(Path(".venv") / "Scripts" / "python.exe")
_LOCAL_INTERPRETER = REPO_ROOT / INTERPRETER_FRAGMENT
requires_local_interpreter = pytest.mark.skipif(
    not _LOCAL_INTERPRETER.is_file(),
    reason=(
        "NonPrimary worktrees have no local .venv; the real wrapper's AC6(a) "
        "check cannot succeed here"
    ),
)

# AC6(a) failures are the wrapper's own verdict and share one exit code, chosen
# so an operator can tell "the entry is unusable" from "the program ran and
# failed".
ENTRY_CHECK_EXIT = 2

pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="the .cmd entry boundary is a Windows address by construction (D1)",
)


# --------------------------------------------------------------------------- #
# invocation helpers -- one per shell, so the matrix is data, not duplication
# --------------------------------------------------------------------------- #

# SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX.
QUIET_ERROR_MODE = 0x0001 | 0x8000
CREATE_DEFAULT_ERROR_MODE = 0x04000000


@contextmanager
def _quiet_error_mode():
    """Hard errors fail the call instead of opening a modal box (WO-X-4).

    The sandbox's fake `python.exe` is not a PE image, so starting it raises
    "Unsupported 16-Bit Application". Whether that is a dialog or an error code
    depends on the error mode, which every child inherits at CreateProcess: a
    Claude Code session runs with it set, an operator shell does not -- there the
    dialog was modal and the case sat out its whole timeout (T3 run 9737a83e).
    Set here, the wrappers' children inherit it whoever started pytest.
    """
    kernel32 = ctypes.windll.kernel32
    previous = kernel32.SetErrorMode(kernel32.GetErrorMode() | QUIET_ERROR_MODE)
    try:
        yield
    finally:
        kernel32.SetErrorMode(previous)


def _run(argv: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    with _quiet_error_mode():
        return subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=120,
            # A clean slate: the adapter's identity must come from the caller, never
            # from whatever the developer happened to export (see stdio tests).
            env={k: v for k, v in os.environ.items() if k != "ACCESS_CLIENT_ID"},
            # The whole matrix is console programs. Run from a parent that has no
            # console -- a GUI test runner -- each one allocates its own window and
            # the suite flashes at whoever started it. The pipes are unaffected:
            # `capture_output` decides where the bytes go, this decides whether a
            # console is created to go with them.
            creationflags=NO_WINDOW,
        )


def via_cmd(wrapper: Path, *args: str, cwd: Path | None = None):
    return _run(["cmd.exe", "/c", str(wrapper), *args], cwd=cwd)


def _via_powershell(exe: str, wrapper: Path, *args: str, cwd: Path | None = None):
    quoted = " ".join(f"'{arg}'" for arg in args)
    script = f"& '{wrapper}' {quoted}; exit $LASTEXITCODE"
    return _run([exe, "-NoProfile", "-NonInteractive", "-Command", script], cwd=cwd)


def via_pwsh(wrapper: Path, *args: str, cwd: Path | None = None):
    return _via_powershell("pwsh.exe", wrapper, *args, cwd=cwd)


def via_windows_powershell(wrapper: Path, *args: str, cwd: Path | None = None):
    return _via_powershell("powershell.exe", wrapper, *args, cwd=cwd)


def _available(exe: str) -> bool:
    return shutil.which(exe) is not None


# The shell matrix. cmd.exe is the double-click path too: double-clicking a
# .cmd is `cmd /c <file>` with the CWD set to the file's own directory, which
# `test_cwd_independence` covers explicitly.
SHELLS = [
    pytest.param(via_cmd, id="cmd"),
    pytest.param(
        via_pwsh, id="pwsh",
        marks=pytest.mark.skipif(not _available("pwsh.exe"), reason="pwsh absent"),
    ),
    pytest.param(
        via_windows_powershell, id="powershell-5.1",
        marks=pytest.mark.skipif(
            not _available("powershell.exe"), reason="Windows PowerShell absent"
        ),
    ),
]

WRAPPERS = [
    pytest.param(OPERATOR_WRAPPER, "gepetto", id="operator"),
    pytest.param(MCP_WRAPPER, "gepetto-mcp", id="mcp"),
    pytest.param(OPERATOR_ENTRY, "os", id="os"),
    pytest.param(MCP_ENTRY, "os-mcp", id="os-mcp"),
]
# The two that hold the logic, and the two MCP addresses.
RELEASE_ENTRIES = [
    pytest.param(OPERATOR_ENTRY, "os", id="os"),
    pytest.param(MCP_ENTRY, "os-mcp", id="os-mcp"),
]
MCP_ADDRESSES = [pytest.param(MCP_WRAPPER, id="mcp"), pytest.param(MCP_ENTRY, id="os-mcp")]


def _install_entries(root: Path) -> None:
    """All four launchers at their places below a synthetic root."""
    for launcher in ALL_LAUNCHERS:
        target = root / launcher.relative_to(REPO_ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(launcher, target)


def _mark_foreign_checkout(root: Path) -> None:
    """Make a synthetic root provably not anyone's ProdRoot (F190-05).

    The release fence (`Get-RunningWriters` in tools/release/release-common.ps1)
    reads the real process table, and this module's wrapper processes carry
    adapter-shaped command lines (`gepetto-mcp.cmd`, `...mcp_adapter`) that name
    these roots. A root with neither a `.git` entry nor a foreign `release.json`
    is `unknown` to the fence, so a release test in the same xdist session saw
    one of them as a running writer of its own ProdRoot and refused. Production
    roots never carry `.git`, so an empty one makes the root `other`. The
    wrappers never look at it.
    """
    (root / ".git").mkdir(parents=True, exist_ok=True)


@pytest.fixture
def sandbox(tmp_path: Path):
    """A wrapper transplanted into a synthetic root, for the failure branches.

    Returns a builder so each test states exactly which AC6(a) precondition it
    breaks. The sandbox never contains a real interpreter, so no test in this
    file can reach a productive campaign even if a check regressed.
    """
    def build(wrapper: Path, *, root_marker: bool, interpreter: str | None) -> Path:
        root = tmp_path / "sandbox root"          # the space is the point
        _install_entries(root)
        _mark_foreign_checkout(root)
        if root_marker:
            (root / "pyproject.toml").write_text("[project]\nname='sandbox'\n")
        target = root / wrapper.relative_to(REPO_ROOT)
        if interpreter == "file":
            scripts = root / ".venv" / "Scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (scripts / "python.exe").write_bytes(b"not a real interpreter")
        elif interpreter == "directory":
            (root / ".venv" / "Scripts" / "python.exe").mkdir(parents=True)
        return target
    return build


_OPERATOR_MODULE = ("Gepetto", "EC", "bootstrap", "__main__.py")
_MCP_MODULE = ("Gepetto", "EC", "file_service", "adapters", "mcp_adapter.py")
_STUB_EXIT = 7
_RELEASE_STUB = (
    "import sys\n"
    "print('IMPORTED ' + __file__, file=sys.stderr)\n"
    "print(repr(sys.argv[1:]), file=sys.stderr)\n"
    f"sys.exit({_STUB_EXIT})\n"
)
_SHADOW_STUB = "import sys\nprint('SHADOW ' + __file__, file=sys.stderr)\nsys.exit(99)\n"


def _plant(root: Path, body: str) -> None:
    for module in (_OPERATOR_MODULE, _MCP_MODULE):
        target = root.joinpath(*module)
        target.parent.mkdir(parents=True, exist_ok=True)
        for package in target.relative_to(root).parents:
            if package != Path("."):
                (root / package / "__init__.py").touch()
        target.write_text(body, encoding="utf-8")


@pytest.fixture(scope="class")
def shadowed(tmp_path_factory):
    """(release root, foreign cwd), both holding stub entry modules.

    The release carries both real wrappers and a copy of the local venv
    launcher, which needs only its `pyvenv.cfg`; the stubs are stdlib-only,
    so nothing productive can be imported, let alone started. No space in
    the root: `cmd /c` strips the outer quotes of a line that also carries a
    quoted argument, and the spaced-path cases live in `TestShellMatrix`.
    """
    base = tmp_path_factory.mktemp("shadowed")
    release = base / "release"
    _install_entries(release)
    (release / "pyproject.toml").write_text("[project]\nname='release'\n")
    _mark_foreign_checkout(release)
    scripts = release / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    shutil.copyfile(_LOCAL_INTERPRETER, scripts / "python.exe")
    shutil.copyfile(_LOCAL_INTERPRETER.parents[1] / "pyvenv.cfg", release / ".venv" / "pyvenv.cfg")
    _plant(release, _RELEASE_STUB)
    cwd = base / "foreign"
    cwd.mkdir()
    _mark_foreign_checkout(cwd)
    _plant(cwd, _SHADOW_STUB)
    return release, cwd


# --------------------------------------------------------------------------- #
# D1 / M4 -- the wrappers ARE the single tracked place
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestSingleTrackedPlace:
    def test_both_wrappers_exist_at_the_stable_address(self):
        for launcher in ALL_LAUNCHERS:
            assert launcher.is_file(), launcher

    def test_the_address_is_the_repo_root_bin_not_a_module_subdirectory(self):
        # D1: the address is layout-independent, so it hangs off the package
        # root and not off whatever directory currently owns the code. The
        # release-level entries hang off the release root itself (BL-205).
        assert OPERATOR_WRAPPER.parent == REPO_ROOT / "Gepetto" / "bin"
        assert MCP_WRAPPER.parent == REPO_ROOT / "Gepetto" / "bin"
        assert OPERATOR_ENTRY.parent == MCP_ENTRY.parent == REPO_ROOT / "bin"

    @pytest.mark.parametrize("wrapper,_name", RELEASE_ENTRIES)
    def test_wrapper_binds_the_interpreter(self, wrapper: Path, _name: str):
        assert INTERPRETER_FRAGMENT in wrapper.read_text()

    @pytest.mark.parametrize("wrapper", [OPERATOR_WRAPPER, MCP_WRAPPER], ids=["operator", "mcp"])
    def test_the_old_address_only_passes_through_to_its_release_entry(self, wrapper: Path):
        """BL-205: Gepetto/bin binds no interpreter and names no module; it hands
        everything to bin/<entry> by its own location, without `call`."""
        text = wrapper.read_text()
        assert INTERPRETER_FRAGMENT not in text
        assert " -m " not in text and "PYTHONPATH" not in text
        entry = ENTRY_OF[wrapper].name
        assert f'"%~dp0..\\..\\bin\\{entry}"' in text
        assert not [line for line in text.splitlines()
                    if line.strip().lower().startswith("call ")], "call doubles carets and percent signs"

    @pytest.mark.parametrize("wrapper,_name", WRAPPERS)
    def test_wrapper_hardcodes_no_absolute_repo_root(self, wrapper: Path, _name: str):
        """The defect D1 exists to end.

        The untracked precedent wrapper pins `D:\\Gepetto_Os`, which is why it
        cannot survive a lane, a worktree or a second machine. A wrapper that
        derives its root from `%~dp0` has no drive letter in it at all.
        """
        text = wrapper.read_text()
        assert ":\\" not in text, "wrapper pins an absolute path; it must derive its root"
        assert "%~dp0" in text, "wrapper must resolve its root from its own location"

    def test_no_other_tracked_launcher_binds_the_interpreter(self):
        """Exactly these two tracked launchers, and no third (M4).

        Measured against git rather than the filesystem: an untracked operator
        scratch file is not a surface this invariant is about. The existing
        tracked `.ps1` dev tooling under `tools/` is a different class -- it
        binds the interpreter to *run the test harness*, not to start Gepetto --
        so the assertion is scoped to launcher-class files.
        """
        tracked = subprocess.run(
            ["git", "ls-files", "-z", "*.cmd", "*.bat"],
            cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
            creationflags=NO_WINDOW,
        ).stdout
        launchers = {item for item in tracked.split("\0") if item}
        binding = {
            path for path in launchers
            if INTERPRETER_FRAGMENT in (REPO_ROOT / path).read_text(errors="ignore")
        }
        expected = {"bin/os.cmd", "bin/os-mcp.cmd"}
        # BL-205: the release-level entries bind it; the Gepetto/bin wrappers
        # only pass through. Before the entries are committed the tracked set
        # is empty; after it, it is exactly the two. Never a third.
        assert binding <= expected, f"a third tracked launcher binds the interpreter: {binding - expected}"

    @pytest.mark.parametrize("wrapper,_name", WRAPPERS)
    def test_wrapper_is_not_gitignored(self, wrapper: Path, _name: str):
        """The precedent is invisible to git; these must not be.

        The former in-repo tunnel directory was ignored wholesale, which is
        how the interpreter binding escaped tracking in the first place.
        """
        ignored = subprocess.run(
            ["git", "check-ignore", str(wrapper)],
            cwd=str(REPO_ROOT), capture_output=True, text=True,
            creationflags=NO_WINDOW,
        )
        assert ignored.returncode != 0, f"{wrapper.name} is gitignored and could never be the tracked place"


# --------------------------------------------------------------------------- #
# AC6(a) -- the only decision the wrapper owns
# --------------------------------------------------------------------------- #

# One row per AC6(a) failure branch: what the sandbox lacks, and the text the
# refusal must carry (`{name}` is the wrapper's name).
_ENTRY_CHECK_BRANCHES = [
    pytest.param(False, None, ("{name}: cannot resolve the Gepetto repository root", "pyproject.toml", "{entry}"),
                 id="missing-root-marker"),
    pytest.param(True, None, ("{name}: the Gepetto interpreter is missing", INTERPRETER_FRAGMENT),
                 id="missing-interpreter"),
    # `if exist` answers yes for a directory; "executable" means a file.
    pytest.param(True, "directory", ("is a directory, not an executable",), id="interpreter-is-a-directory"),
]


class TestEntryCheckFailureModes:
    @pytest.mark.parametrize("root_marker,interpreter,expected", _ENTRY_CHECK_BRANCHES)
    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    def test_an_entry_check_failure_is_explicit_quiet_and_mechanical(
        self, sandbox, wrapper, name, root_marker, interpreter, expected
    ):
        """One launch per branch. The refusal names what was looked for and where
        (explicit); it never writes to stdout -- a hard requirement for the MCP
        entry (F3), simply correct for the operator entry; and AC6(a) stays
        mechanical (F2): no lifecycle, no config policy in its text."""
        target = sandbox(wrapper, root_marker=root_marker, interpreter=interpreter)
        entry = target.parents[len(wrapper.relative_to(REPO_ROOT).parts) - 1] / ENTRY_OF[wrapper].relative_to(REPO_ROOT)
        result = via_cmd(target)
        assert result.returncode == ENTRY_CHECK_EXIT
        for text in expected:
            assert text.format(name=name, entry=entry) in result.stderr
        assert result.stdout == "", f"wrote to stdout on an AC6(a) failure: {result.stdout!r}"
        stderr = result.stderr.lower()
        for forbidden in ("port", "service", "campaign", "already running", "config value"):
            assert forbidden not in stderr

    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    @pytest.mark.parametrize("interpreter", ["file", "directory"])
    def test_the_directory_check_holds_through_a_junction(
        self, sandbox, tmp_path, wrapper, name, interpreter
    ):
        """BL-162 AP-3: a release is started through `<ProdRoot>\\current`, a
        junction. `if exist "<file>\\"` answers yes for a FILE reached through a
        junction, so the old idiom refused every such start; the attribute
        check must pass a file and still refuse a directory."""
        sandbox(wrapper, root_marker=True, interpreter=interpreter)
        link = tmp_path / "current"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "sandbox root")],
                       check=True, capture_output=True, creationflags=NO_WINDOW)
        try:
            result = via_cmd(link / wrapper.relative_to(REPO_ROOT))
        finally:
            os.rmdir(link)  # the junction only, never the sandbox behind it
        refused = f"{name}: the Gepetto interpreter path is a directory" in result.stderr
        assert refused is (interpreter == "directory"), result.stderr
        if interpreter == "file":
            # Past every AC6(a) check: the fake interpreter itself is what fails.
            assert f"{name}:" not in result.stderr

    def test_the_fake_interpreter_fails_fast_from_an_operator_shell(self, sandbox, tmp_path):
        """The `[file-operator]` junction case, called the way an operator calls it.

        The caller is a fresh interpreter started with CREATE_DEFAULT_ERROR_MODE,
        so it does not inherit this session's error mode -- the state of an
        operator's T3 shell. It runs the case through this module's own `via_cmd`;
        without `_quiet_error_mode` its grandchild opens a modal hard-error box and
        the budget below runs out.
        """
        sandbox(OPERATOR_WRAPPER, root_marker=True, interpreter="file")
        link = tmp_path / "current"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "sandbox root")],
                       check=True, capture_output=True, creationflags=NO_WINDOW)
        caller = (
            "import ctypes, sys\n"
            "from pathlib import Path\n"
            "from Gepetto.EC.bootstrap.tests import test_entry_wrappers as cases\n"
            "inherited = ctypes.windll.kernel32.GetErrorMode()\n"
            "result = cases.via_cmd(Path(sys.argv[1]))\n"
            "print(inherited, result.returncode)\n"
        )
        env = {k: v for k, v in os.environ.items() if k != "ACCESS_CLIENT_ID"}
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        started = time.monotonic()
        process = subprocess.Popen(
            [sys.executable, "-c", caller, str(link / "Gepetto" / "bin" / OPERATOR_WRAPPER.name)],
            cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, creationflags=NO_WINDOW | CREATE_DEFAULT_ERROR_MODE,
        )
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            # Our own tree only, by the PID we started -- never by image name.
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                           capture_output=True, creationflags=NO_WINDOW)
            process.communicate()
            pytest.fail("the stub case blocked for 10 s: a hard-error box is waiting")
        finally:
            os.rmdir(link)  # the junction only, never the sandbox behind it
        elapsed = time.monotonic() - started
        assert process.returncode == 0, stderr
        inherited, code = (int(field) for field in stdout.split())
        assert inherited & QUIET_ERROR_MODE == 0, "the caller did not start from the default error mode"
        assert code not in (0, ENTRY_CHECK_EXIT), "the fake interpreter must be reached and must fail"
        assert elapsed < 10


# --------------------------------------------------------------------------- #
# F3 -- the MCP wrapper's stdout belongs to the protocol
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestMcpStdioDiscipline:
    @requires_local_interpreter
    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_no_banner_or_echo_on_the_success_path(self, address):
        """The real adapter, on its documented no-op surface.

        `ACCESS_CLIENT_ID` unset makes the adapter print its own guidance to
        stderr and exit 1 without starting a server or touching the file
        service. That is a real end-to-end wrapper execution -- root resolved,
        interpreter found, module imported and run -- with nothing productive
        started, and it is stable regardless of what AP-4 does to the entry.
        """
        result = via_cmd(address)
        assert result.stdout == "", f"stdout must carry only JSON-RPC, got {result.stdout!r}"
        assert "ACCESS_CLIENT_ID" in result.stderr

    @requires_local_interpreter
    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_the_wrapper_itself_contributes_nothing_to_stdout(self, address):
        """Everything on stdout came from the adapter, never from the wrapper.

        Proven by difference: invoking the module directly and through the
        wrapper must produce byte-identical stdout.
        """
        interpreter = REPO_ROOT / INTERPRETER_FRAGMENT
        direct = _run(
            [str(interpreter), "-m", "Gepetto.EC.file_service.adapters.mcp_adapter"],
            cwd=REPO_ROOT,
        )
        through = via_cmd(address)
        assert through.stdout == direct.stdout == ""
        assert through.returncode == direct.returncode

    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_wrapper_does_not_bind_a_client_identity(self, address):
        """ACCESS_CLIENT_ID is the client's config, not the shared address's.

        The precedent wrapper bakes in `external_2`; that is correct for a
        single client's private launcher and wrong for the one stable address
        every client binds to. Baking it here would also be a config-policy
        decision, which AC6(a) forbids.
        """
        # Scanned over executable lines only: the file *documents* this choice
        # in a `rem` block, and the documentation is not the binding.
        executable = [
            line for line in address.read_text().splitlines()
            if not line.strip().lower().startswith("rem")
        ]
        assigned = [line for line in executable if "ACCESS_CLIENT_ID" in line]
        assert not assigned, f"wrapper binds a client identity: {assigned}"

    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_echo_is_off_so_no_command_text_can_leak(self, address):
        text = address.read_text()
        assert text.lstrip().startswith("@echo off")
        # Every diagnostic redirects before it prints.
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("echo ") or stripped == "echo":
                pytest.fail(f"unredirected echo would reach stdout: {line!r}")


# --------------------------------------------------------------------------- #
# M2/M3 -- same behaviour from every shell and every CWD
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestShellMatrix:
    @pytest.mark.parametrize("invoke", SHELLS)
    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    def test_entry_check_verdict_is_identical_in_every_shell(
        self, sandbox, invoke, wrapper, name
    ):
        target = sandbox(wrapper, root_marker=True, interpreter=None)
        result = invoke(target)
        assert result.returncode == ENTRY_CHECK_EXIT
        assert f"{name}: the Gepetto interpreter is missing" in result.stderr

    @pytest.mark.parametrize("invoke", SHELLS)
    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    @requires_local_interpreter
    def test_exit_code_passes_through_the_shell_unchanged(self, invoke, address):
        """The adapter exits 1; every shell must report 1, not its own code.

        PowerShell in particular will happily report success for a failed native
        child unless the exit code is propagated deliberately.
        """
        assert invoke(address).returncode == 1

    @pytest.mark.parametrize("invoke", SHELLS)
    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_spaced_path_survives_every_shell(self, sandbox, invoke, address):
        target = sandbox(address, root_marker=True, interpreter=None)
        assert " " in str(target), "the sandbox must actually exercise a spaced path"
        result = invoke(target)
        assert result.returncode == ENTRY_CHECK_EXIT
        # The resolved root is reported with its space intact and unsplit.
        assert "sandbox root" in result.stderr


class TestCwdIndependence:
    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    def test_verdict_does_not_depend_on_the_working_directory(
        self, sandbox, tmp_path, wrapper, name
    ):
        target = sandbox(wrapper, root_marker=True, interpreter=None)
        elsewhere = tmp_path / "unrelated"
        elsewhere.mkdir()
        results = [
            via_cmd(target, cwd=REPO_ROOT),
            via_cmd(target, cwd=elsewhere),
            via_cmd(target, cwd=target.parent),   # the double-click CWD
            via_cmd(target, cwd=Path(os.environ.get("SystemRoot", "C:\\Windows"))),
        ]
        codes = {result.returncode for result in results}
        assert codes == {ENTRY_CHECK_EXIT}, f"CWD changed the verdict: {codes}"
        roots = {
            line for result in results
            for line in result.stderr.splitlines() if "expected:" in line
        }
        assert len(roots) == 1, f"CWD changed the resolved root: {roots}"

    @requires_local_interpreter
    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_real_wrapper_resolves_the_real_root_from_anywhere(self, tmp_path, address):
        """The productive address, exercised for real from a foreign CWD.

        Uses the MCP no-op surface so nothing productive starts.
        """
        result = via_cmd(address, cwd=tmp_path)
        assert result.returncode == 1
        assert result.stdout == ""
        assert "ACCESS_CLIENT_ID" in result.stderr

    @requires_local_interpreter
    @pytest.mark.parametrize(
        ("wrapper", "module", "argv"),
        [
            pytest.param(OPERATOR_WRAPPER, _OPERATOR_MODULE, ["start"], id="start"),
            pytest.param(OPERATOR_WRAPPER, _OPERATOR_MODULE, ["stop"], id="stop"),
            pytest.param(
                OPERATOR_WRAPPER, _OPERATOR_MODULE, ["status", "--service", "a b"], id="status",
            ),
            pytest.param(MCP_WRAPPER, _MCP_MODULE, [], id="mcp"),
            pytest.param(
                OPERATOR_ENTRY, _OPERATOR_MODULE, ["status", "--service", "a b"], id="os-status",
            ),
            pytest.param(MCP_ENTRY, _MCP_MODULE, [], id="os-mcp"),
        ],
    )
    def test_a_shadowing_cwd_never_replaces_the_release_code(
        self, shadowed, wrapper, module, argv
    ):
        """A stand-in release whose entry modules report where they were
        imported from, run from a cwd holding a `Gepetto` package of its own."""
        release, cwd = shadowed
        target = release / wrapper.relative_to(REPO_ROOT)
        result = via_cmd(target, *argv, cwd=cwd)
        assert "SHADOW" not in result.stderr
        assert result.returncode == _STUB_EXIT, result.stderr
        imported, forwarded = result.stderr.splitlines()
        assert (
            Path(imported.removeprefix("IMPORTED ")).resolve()
            == release.joinpath(*module).resolve()
        )
        assert forwarded == repr(argv)
        assert result.stdout == ""

    @requires_local_interpreter
    def test_the_shadow_is_real_without_the_wrapper(self, shadowed):
        """Non-vacuity: the same interpreter, PYTHONPATH and cwd, but a plain
        `-m`, does import the cwd's package."""
        release, cwd = shadowed
        env = {k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"}
        env["PYTHONPATH"] = str(release)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        dotted = ".".join(_OPERATOR_MODULE[:-1])
        with _quiet_error_mode():
            result = subprocess.run(
                [str(release / INTERPRETER_FRAGMENT), "-m", dotted],
                cwd=str(cwd), env=env, capture_output=True, text=True, timeout=60,
                creationflags=NO_WINDOW,
            )
        assert result.stderr.startswith("SHADOW"), result.stderr

    @requires_local_interpreter
    @pytest.mark.parametrize(
        ("wrapper", "argv", "code", "stream", "expected"),
        [
            pytest.param(OPERATOR_WRAPPER, ["--help"], 0, "stdout", "usage:", id="operator"),
            pytest.param(MCP_WRAPPER, [], 1, "stderr", "ACCESS_CLIENT_ID", id="mcp"),
            pytest.param(OPERATOR_ENTRY, ["--help"], 0, "stdout", "usage:", id="os"),
            pytest.param(MCP_ENTRY, [], 1, "stderr", "ACCESS_CLIENT_ID", id="os-mcp"),
        ],
    )
    def test_the_real_wrappers_ignore_a_shadowing_cwd(
        self, shadowed, wrapper, argv, code, stream, expected
    ):
        _release, cwd = shadowed
        result = via_cmd(wrapper, *argv, cwd=cwd)
        assert "SHADOW" not in result.stderr
        assert result.returncode == code
        assert expected in getattr(result, stream)


class TestOperatorWrapperReachesTheInterpreter:
    """Entry-agnostic proof for the operator wrapper.

    What the bootstrap module entry *does* is not this AP's business. What is
    provable and permanent is that the wrapper clears AC6(a) against the real
    repository and hands control to the real interpreter, adding nothing and
    losing nothing on the way.

    Written this way while the module entry did not yet exist (AP-3), and left
    exactly as it was when AP-4 delivered it: the cases below passed unchanged
    across that landing, which is the property the design was for.
    """

    @requires_local_interpreter
    def test_ac6a_passes_against_the_real_repository(self):
        result = via_cmd(OPERATOR_WRAPPER, "--help")
        assert "cannot resolve the Gepetto repository root" not in result.stderr
        assert "the Gepetto interpreter is missing" not in result.stderr
        assert result.returncode != ENTRY_CHECK_EXIT

    # Only `--help`-class argv is compared: calls the entry answers by printing
    # and returning. `start` is deliberately absent -- it runs a real campaign,
    # and the differential proof does not need one to show that argv, streams
    # and exit code cross the wrapper untouched.
    @pytest.mark.tier_b
    @pytest.mark.parametrize("address", [OPERATOR_WRAPPER, OPERATOR_ENTRY], ids=["operator", "os"])
    @pytest.mark.parametrize(
        "argv",
        [
            pytest.param([], id="no-args"),
            pytest.param(["--help"], id="help"),
            pytest.param(["start", "--help"], id="start-help"),
            pytest.param(["bogus"], id="unknown-verb"),
        ],
    )
    @requires_local_interpreter
    def test_control_reaches_the_configured_interpreter(self, argv: list[str], address: Path):
        """Whatever the module entry answers, the answer comes from our venv.

        Compared against a direct interpreter invocation of the same module
        spec: identical exit code and identical streams means the wrapper added
        nothing and lost nothing -- including for argv it forwards verbatim.
        """
        interpreter = REPO_ROOT / INTERPRETER_FRAGMENT
        direct = _run(
            [str(interpreter), "-m", "Gepetto.EC.bootstrap", *argv], cwd=REPO_ROOT
        )
        through = via_cmd(address, *argv)
        assert through.returncode == direct.returncode
        assert through.stdout == direct.stdout
        assert through.stderr == direct.stderr

    @requires_local_interpreter
    def test_the_wrapper_forwards_argv_rather_than_interpreting_it(self):
        """The wrapper adds no verb of its own (AP-3 F4, AP-4 F3).

        Proven by consequence: an argument the *entry* rejects comes back as the
        entry's usage error, not as anything the wrapper invented.
        """
        result = via_cmd(OPERATOR_WRAPPER, "bogus")
        assert result.returncode == 2
        assert "unknown verb 'bogus'" in result.stderr
        assert "cannot resolve" not in result.stderr

    def test_pythonpath_and_root_are_exported_to_the_child(self):
        """The wrapper's other job: make `Gepetto.*` importable without cwd luck.

        `PYTHONPATH` is the repo root because imports are `Gepetto.<sub>`.
        `GEPETTO_ROOT` is a *different* directory -- the BundleRoot -- and
        conflating the two broke the AP-4 smoke; `test_smoke_regression.py`
        owns that contract in detail.
        """
        text = OPERATOR_ENTRY.read_text()
        assert 'set "PYTHONPATH=%GEPETTO_REPO%"' in text
        assert 'set "GEPETTO_ROOT=' in text
        # The release's values, literally (BL-205): the evidence derivation
        # reads `-m Gepetto.X` from release-level bin/* and nothing assembled.
        assert '-P -m Gepetto.EC.bootstrap %*' in text
        assert '-P -m Gepetto.EC.file_service.adapters.mcp_adapter %*' in MCP_ENTRY.read_text()


# --------------------------------------------------------------------------- #
# A started process runs from its physical release tree
# --------------------------------------------------------------------------- #

RELEASE_COMMON = REPO_ROOT / "tools" / "release" / "release-common.ps1"
_PERSISTENCE = REPO_ROOT / "Gepetto" / "persistence"

# A stand-in entry module: stdlib only until released, so nothing of the tree
# is imported before the pointer moves. It reports what the wrapper handed it,
# waits for `go`, then makes its FIRST marked store access through the real
# `state_root` of whichever tree its imports reach. The configured state root
# is seeded (`_CACHE`), so no config is read: the binding is the subject.
_BINDING_PROBE = r'''
import ctypes, json, os, sys, time
from pathlib import Path
probe = Path(os.environ["PROBE_DIR"])
kernel32 = ctypes.windll.kernel32
kernel32.GetCommandLineW.restype = ctypes.c_wchar_p
info = {
    "pid": os.getpid(), "ppid": os.getppid(), "executable": sys.executable,
    "command_line": kernel32.GetCommandLineW(),
    "env": {key: os.environ.get(key) for key in ("GEPETTO_PYTHON", "PYTHONPATH", "GEPETTO_ROOT")},
}
staged = probe / f"{os.getpid()}.tmp"
staged.write_text(json.dumps(info), encoding="utf-8")
os.replace(staged, probe / f"{os.getpid()}.json")
deadline = time.monotonic() + 60
while not (probe / "go").exists():
    if time.monotonic() > deadline:
        sys.exit(98)
    time.sleep(0.05)
from Gepetto.persistence import state_root as sr
sr._CACHE[None] = Path(os.environ["PROBE_STATE"])
store = Path(os.environ["PROBE_STATE"]) / "registry" / "registry.db"
try:
    sr.admit_state_path(store)
    verdict = "ADMITTED"
except sr.MarkedStateRefused as refused:
    verdict = f"{refused.code} {refused.reason.value}"
print(f"CODE {sr.__file__}", file=sys.stderr)
print(f"VERDICT {verdict}", file=sys.stderr)
'''


def _junction(link: Path, target: Path) -> None:
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                   check=True, capture_output=True, creationflags=NO_WINDOW)


def _segments(text: str) -> set[str]:
    return {part.lower() for part in text.replace("/", "\\").replace('"', "\\").split("\\")}


@pytest.fixture
def prod_root(tmp_path: Path):
    """A scratch ProdRoot: releases r1 and r2, `current` -> r1, a marked state root.

    Each release is production-shaped for the real `state_root`: a valid,
    non-rehearsal manifest, no `.git` above it, the state root outside it.
    The manifest's tag names this root, so its digest is no other case's and
    the release fence of a concurrent case calls these roots `other`.
    """
    prod = tmp_path / "prod"
    for release_id in ("r1", "r2"):
        root = prod / "releases" / release_id
        _install_entries(root)
        (root / "pyproject.toml").write_text("[project]\nname='release'\n")
        scripts = root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(_LOCAL_INTERPRETER, scripts / "python.exe")
        shutil.copyfile(_LOCAL_INTERPRETER.parents[1] / "pyvenv.cfg", root / ".venv" / "pyvenv.cfg")
        _plant(root, _BINDING_PROBE)
        persistence = root / "Gepetto" / "persistence"
        persistence.mkdir()
        (persistence / "__init__.py").touch()
        for module in ("state_root.py", "release_manifest.py", "store_generation.py"):
            shutil.copyfile(_PERSISTENCE / module, persistence / module)
        manifest = {
            "schema_version": 1, "tag": f"bl195-binding {tmp_path.name}", "commit": "0" * 40,
            "source_digest": "sha256:" + "a" * 64, "tree_digest": "sha256:" + "b" * 64,
            "lock_digest": "sha256:" + "c" * 64, "python": "3.14", "uv_version": "0",
            "materializer_version": "1", "caddy": {"version": "0", "sha256": "d" * 64},
            "venv_digest": "sha256:" + "e" * 64, "rehearsal": False,
            "materialized_at": "2026-11-25T00:00:00Z",
        }
        (root / "release.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert not any((p / ".git").exists() for p in (prod, *prod.parents)), "basetemp under a VCS tree"
    state = tmp_path / "state"
    state.mkdir()
    (state / "gepetto-productive-state-root.json").write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
    probe = tmp_path / "probe"
    probe.mkdir()
    current = prod / "current"
    _junction(current, prod / "releases" / "r1")
    try:
        yield prod, state, probe
    finally:
        os.rmdir(current)  # the junction only, never the release behind it


def _start(wrapper: Path, state: Path, probe: Path) -> subprocess.Popen:
    env = {k: v for k, v in os.environ.items() if k != "ACCESS_CLIENT_ID"}
    env.update(PROBE_DIR=str(probe), PROBE_STATE=str(state))
    with _quiet_error_mode():
        return subprocess.Popen(
            ["cmd.exe", "/c", str(wrapper)], env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, creationflags=NO_WINDOW,
        )


def _reported(process: subprocess.Popen, probe: Path) -> dict:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and process.poll() is None:
        reports = list(probe.glob("*.json"))
        if reports:
            return json.loads(reports[0].read_text(encoding="utf-8"))
        time.sleep(0.05)
    raise AssertionError(f"the probe never reported (exit {process.poll()})")


@contextmanager
def _bound_process(wrapper: Path, state: Path, probe: Path):
    """A probe started through `wrapper`, released on exit; a hung one is
    ended by its own PID tree, never by image name."""
    for stale in probe.iterdir():
        stale.unlink()
    process = _start(wrapper, state, probe)
    try:
        yield process, _reported(process, probe)
    finally:
        if process.returncode is None:
            (probe / "go").touch()
            try:
                process.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                               capture_output=True, creationflags=NO_WINDOW)
                process.communicate()


def _released(process: subprocess.Popen, probe: Path) -> str:
    (probe / "go").touch()
    stdout, stderr = process.communicate(timeout=60)
    assert process.returncode == 0, stderr
    assert stdout == "", f"stdout belongs to the MCP client: {stdout!r}"
    return stderr


def _repoint(prod: Path, release_id: str) -> None:
    current = prod / "current"
    os.rmdir(current)
    _junction(current, prod / "releases" / release_id)


@requires_local_interpreter
class TestReleaseTreeBinding:
    """A process started through `<ProdRoot>\\current` runs from the release that
    `current` named at its start, whatever the pointer names later."""

    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    def test_a_start_through_current_is_bound_to_its_physical_tree(self, prod_root, wrapper, name):
        """Its environment and command line name r1, never `current`; after the
        pointer moves to r2 its first marked store access is refused, because
        every import comes from r1. Non-vacuity: the same probe started from
        r2 by its releases path (no junction: values exactly as textual) is
        admitted, so r2 is a valid production tree for the same probe."""
        prod, state, probe = prod_root
        r1, r2 = prod / "releases" / "r1", prod / "releases" / "r2"
        with _bound_process(prod / "current" / wrapper.relative_to(REPO_ROOT), state, probe) as (process, info):
            assert info["env"] == {
                "GEPETTO_PYTHON": str(r1 / INTERPRETER_FRAGMENT),
                "PYTHONPATH": str(r1), "GEPETTO_ROOT": str(r1 / "Gepetto"),
            }
            for text in (info["executable"], info["command_line"], *info["env"].values()):
                assert "current" not in _segments(text), text
            _repoint(prod, "r2")
            stderr = _released(process, probe)
        assert f"CODE {r1 / 'Gepetto' / 'persistence' / 'state_root.py'}" in stderr
        assert "VERDICT NOT_PRODUCTION_ROOT not_production" in stderr
        with _bound_process(r2 / wrapper.relative_to(REPO_ROOT), state, probe) as (control, info):
            assert info["env"]["PYTHONPATH"] == str(r2)
            stderr = _released(control, probe)
        assert "VERDICT ADMITTED" in stderr

    @pytest.mark.parametrize("wrapper,name", WRAPPERS)
    def test_an_unresolvable_link_refuses_and_never_falls_back(self, prod_root, wrapper, name):
        """The resolving query cannot run (`for /f` starts it through COMSPEC,
        which names no shell): exit 2, the reason on stderr, nothing on stdout,
        nothing started. Not SystemRoot: without it cmd runs no batch at all."""
        prod, state, probe = prod_root
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("ACCESS_CLIENT_ID", "COMSPEC")}
        env.update(PROBE_DIR=str(probe), PROBE_STATE=str(state), COMSPEC=str(prod / "no-shell.exe"))
        with _quiet_error_mode():
            result = subprocess.run(
                ["cmd.exe", "/c", str(prod / "current" / wrapper.relative_to(REPO_ROOT))],
                env=env, capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW,
            )
        assert result.returncode == ENTRY_CHECK_EXIT
        assert f"{name}: cannot resolve the physical directory of this entry" in result.stderr
        assert result.stdout == ""
        assert not list(probe.glob("*.json")), "the entry module was started"

    @pytest.mark.parametrize("address", MCP_ADDRESSES)
    def test_the_release_fence_sees_both_spellings_after_a_switch(self, prod_root, address):
        """The fence's process attribution (release-common.ps1): the wrapper's
        `cmd.exe` names `current`, the interpreter it starts names
        `releases\\r1`. After `current` moves to r2, all three are writers of
        this ProdRoot, and the emergency observation for r2 sees the r1 ones."""
        prod, state, probe = prod_root
        with _bound_process(prod / "current" / address.relative_to(REPO_ROOT), state, probe) as (process, info):
            _repoint(prod, "r2")
            pids = [process.pid, info["ppid"], info["pid"]]
            script = (
                f". '{RELEASE_COMMON}'\n"
                f"$pids = @({', '.join(map(str, pids))})\n"
                "$launcher = Get-CimInstance Win32_Process -Filter \"ProcessId=$($pids[1])\"\n"
                f"$writers = @(Get-RunningWriters '{prod}' | Where-Object {{ $pids -contains [int]$_.Pid }})\n"
                f"$binding = @{{ services = @{{}}; lifecycle_lock = '{probe / 'no.lock'}'; stores = @{{}} }}\n"
                f"$seen = Get-EmergencyObservation $binding '{prod / 'releases' / 'r2'}' '{prod / 'current'}'\n"
                "[ordered]@{ launcher = \"$($launcher.ExecutablePath) $($launcher.CommandLine)\"\n"
                "  writers = @($writers | ForEach-Object { [int]$_.Pid })\n"
                "  seen = @($seen.Processes | Where-Object Kind -eq 'release' | ForEach-Object { [int]$_.Pid })\n"
                "} | ConvertTo-Json -Compress\n"
            )
            fence = _run(["pwsh.exe", "-NoProfile", "-NonInteractive", "-Command", script])
            assert fence.returncode == 0, fence.stderr
            _released(process, probe)
        verdict = json.loads(fence.stdout)
        assert "current" not in _segments(verdict["launcher"]), verdict["launcher"]
        assert str(prod / "releases" / "r1") in verdict["launcher"]
        assert sorted(verdict["writers"]) == sorted(pids)
        assert set(pids[1:]) <= set(verdict["seen"])
