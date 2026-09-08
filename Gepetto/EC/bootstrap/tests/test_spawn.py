# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Pane Spawn Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Spawn"
# FilePath: "Gepetto/EC/bootstrap/tests/test_spawn.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for pane spawn: script generation (tee to the transition log,
#   pane holds open, no interactive read in the bootstrap), the argv-list
#   wt.exe invocation with no shell, quoting, and the honest exit-code gap of
#   the pane seam. One end-to-end check runs a generated script under pwsh.
#   Plus the live contract for the persistence dry-run argv (S15): the verb the
#   probe spawns is one the persistence CLI actually accepts, read from the real
#   parser rather than by running it.
# DocID: "ec-bootstrap-test-spawn-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Spawn"
#   - "Gepetto.EC.Bootstrap.Probes"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from Gepetto.EC.bootstrap import campaign as campaign_module
from Gepetto.EC.bootstrap import probes
from Gepetto.EC.bootstrap.spawn import (
    NO_WINDOW,
    DirectSpawner,
    ServiceLaunch,
    SpawnResult,
    WindowsTerminalSpawner,
    pane_script,
    quote_ps,
    resolve_shell,
    windows_terminal_argv,
    write_pane_scripts,
)


def launch(identity="access", log="", **overrides) -> ServiceLaunch:
    payload = {
        "identity": identity,
        "display_name": f"{identity.title()} Service",
        "argv": (r"D:\repo\.venv\Scripts\python.exe", "-m", f"pkg.{identity}"),
        "cwd": r"D:\repo",
        "env": {"GEPETTO_ACCESS_PORT": "8100"},
        "log_path": log,
    }
    payload.update(overrides)
    return ServiceLaunch(**payload)


class TestPaneScript:
    def test_the_argv_appears_in_full(self):
        script = pane_script(launch())
        assert "python.exe" in script
        assert "-m" in script and "pkg.access" in script

    def test_env_is_written_into_the_pane(self):
        assert "$env:GEPETTO_ACCESS_PORT = '8100'" in pane_script(launch())

    def test_the_working_directory_is_set(self):
        assert "Set-Location -LiteralPath 'D:\\repo'" in pane_script(launch())

    def test_output_tees_rather_than_redirects(self):
        # P2 + AC5 together: a plain redirect would satisfy the file minimum
        # and silently destroy the operator's live pane.
        script = pane_script(launch(log=r"D:\logs\access.log"))
        assert "Tee-Object" in script
        assert "*>&1" in script
        assert ">" not in script.replace("*>&1", "")

    def test_without_a_log_path_there_is_no_tee(self):
        assert "Tee-Object" not in pane_script(launch())

    def test_the_pane_holds_open_after_the_service_exits(self):
        # Pane stays visible for diagnosis. Lifecycle stop is gepetto stop.
        script = pane_script(launch())
        assert "Start-Sleep" in script
        assert "stays open for diagnosis" in script
        assert "close the window" not in script

    def test_the_pane_never_asks_for_input(self):
        # Legacy panes ended in Read-Host. The pane holds itself open with a
        # sleep instead, so nothing waits on a keystroke.
        assert "Read-Host" not in pane_script(launch())

    def test_the_exit_code_is_echoed_for_the_operator(self):
        assert "$LASTEXITCODE" in pane_script(launch())

    def test_the_window_title_is_the_display_name(self):
        assert "WindowTitle = 'Access Service'" in pane_script(launch())

    def test_identity_is_used_when_no_display_name_exists(self):
        assert "WindowTitle = 'access'" in pane_script(launch(display_name=""))


class TestQuoting:
    @pytest.mark.parametrize(
        ("raw", "quoted"),
        [
            ("plain", "'plain'"),
            (r"D:\path with space\x", r"'D:\path with space\x'"),
            ("it's", "'it''s'"),
            ("", "''"),
        ],
    )
    def test_values_are_single_quoted_and_escaped(self, raw, quoted):
        assert quote_ps(raw) == quoted

    def test_a_path_with_a_quote_cannot_break_out_of_the_script(self):
        script = pane_script(launch(cwd="D:\\a'; Remove-Item C:\\ ;'"))
        # The injected quote is doubled, so it stays inside the string literal.
        assert "''" in script
        assert "Remove-Item" in script  # present as data...
        assert "\n Remove-Item" not in script  # ...never as a statement


class TestWindowsTerminalArgv:
    def _argv(self, count=3):
        launches = [launch(f"svc{i}") for i in range(count)]
        scripts = [Path(f"D:/logs/pane-svc{i}.ps1") for i in range(count)]
        return windows_terminal_argv(scripts, launches, shell=r"C:\pwsh.exe"), launches

    def test_it_is_an_argv_list_not_a_command_string(self):
        argv, _ = self._argv()
        assert isinstance(argv, tuple)
        assert all(isinstance(item, str) for item in argv)

    def test_no_shell_sits_between_the_bootstrap_and_wt(self):
        # The legacy `cmd /c wt.exe "...long string..."` is where the genesis
        # quoting fragility lived.
        argv, _ = self._argv()
        assert "cmd" not in argv
        assert "/c" not in argv
        assert argv[0] == "wt.exe"

    def test_the_first_service_opens_a_tab_and_the_rest_split(self):
        argv, _ = self._argv(3)
        assert argv.count("new-tab") == 1
        assert argv.count("split-pane") == 2

    def test_separators_are_their_own_arguments(self):
        argv, _ = self._argv(3)
        assert argv.count(";") == 2

    def test_every_pane_runs_the_resolved_shell_not_a_bare_name(self):
        argv, launches = self._argv(2)
        # The genesis defect was the literal "powershell.exe", which silently
        # meant 5.1 no matter who launched the tool.
        assert argv.count(r"C:\pwsh.exe") == len(launches)
        assert "powershell.exe" not in argv

    def test_every_pane_gets_its_own_script(self):
        argv, launches = self._argv(3)
        files = [item for item in argv if item.endswith(".ps1")]
        assert len(files) == len(launches)
        assert len(set(files)) == len(launches)

    def test_single_service_needs_no_separator(self):
        argv, _ = self._argv(1)
        assert ";" not in argv
        assert "split-pane" not in argv

    def test_mismatched_inputs_are_refused(self):
        with pytest.raises(ValueError, match="exactly one pane script"):
            windows_terminal_argv([Path("a.ps1")], [launch(), launch("b")], shell="p")

    def test_an_empty_campaign_is_refused(self):
        with pytest.raises(ValueError, match="at least one service"):
            windows_terminal_argv([], [], shell="p")


class TestWriteScripts:
    def test_one_script_per_service_named_by_identity(self, tmp_path):
        written = write_pane_scripts([launch("access"), launch("router")], tmp_path)
        assert {path.name for path in written} == {"pane-access.ps1", "pane-router.ps1"}
        assert all(path.read_text(encoding="utf-8") for path in written)

    def test_the_directory_is_created(self, tmp_path):
        write_pane_scripts([launch()], tmp_path / "deep" / "nested")
        assert (tmp_path / "deep" / "nested" / "pane-access.ps1").is_file()


class TestWindowsTerminalSpawner:
    def test_a_successful_launch_reports_every_service_started(self, tmp_path):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        spawner = WindowsTerminalSpawner(tmp_path, shell="pwsh.exe", runner=runner)
        results = spawner.spawn([launch("a", log="a.log"), launch("b", log="b.log")])
        assert [item.identity for item in results] == ["a", "b"]
        assert all(item.started for item in results)
        assert len(calls) == 1  # one window, all panes

    def test_the_pane_seam_cannot_observe_a_service_exit_code(self, tmp_path):
        # Honest by construction: wt.exe returns as soon as the panes exist.
        spawner = WindowsTerminalSpawner(
            tmp_path,
            shell="pwsh.exe",
            runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""),
        )
        assert all(item.exit_code is None for item in spawner.spawn([launch()]))

    def test_a_failing_wt_marks_every_service_not_started(self, tmp_path):
        spawner = WindowsTerminalSpawner(
            tmp_path,
            shell="pwsh.exe",
            runner=lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "boom"),
        )
        results = spawner.spawn([launch("a"), launch("b")])
        assert not any(item.started for item in results)
        assert all("boom" in item.detail for item in results)

    def test_an_os_error_is_classified_not_raised(self, tmp_path):
        def runner(argv, **kwargs):
            raise OSError("wt.exe missing")

        spawner = WindowsTerminalSpawner(tmp_path, shell="pwsh.exe", runner=runner)
        results = spawner.spawn([launch()])
        assert not results[0].started
        assert "wt.exe missing" in results[0].detail

    def test_a_missing_shell_fails_every_service_with_a_named_cause(self, tmp_path):
        spawner = WindowsTerminalSpawner(
            tmp_path, shell=None, runner=lambda *a, **k: None, terminal="wt.exe"
        )
        spawner._shell = None  # force resolution
        import Gepetto.EC.bootstrap.spawn as module

        original = module.shutil.which
        module.shutil.which = lambda name: None
        try:
            results = spawner.spawn([launch()])
        finally:
            module.shutil.which = original
        assert not results[0].started
        assert "PowerShell 7" in results[0].detail

    def test_no_services_means_no_invocation(self, tmp_path):
        called = []
        spawner = WindowsTerminalSpawner(
            tmp_path, shell="pwsh.exe", runner=lambda *a, **k: called.append(a)
        )
        assert spawner.spawn([]) == ()
        assert called == []


class TestResolveShell:
    def test_an_explicit_shell_is_returned_unchanged(self):
        assert resolve_shell(r"C:\custom\pwsh.exe") == r"C:\custom\pwsh.exe"

    def test_a_missing_pwsh_raises_with_no_silent_downgrade(self, monkeypatch):
        monkeypatch.setattr(shutil, "which", lambda name: None)
        with pytest.raises(FileNotFoundError, match="no fallback"):
            resolve_shell()


class TestDirectSpawner:
    def test_it_reports_a_pid_and_can_observe_an_exit_code(self, tmp_path):
        class Handle:
            pid = 4242

            def poll(self):
                return None

        spawner = DirectSpawner(runner=lambda *a, **k: Handle())
        result = spawner.spawn([launch()])[0]
        assert result.started
        assert result.pid == 4242

    def test_a_failed_spawn_is_classified(self, tmp_path):
        def runner(*args, **kwargs):
            raise OSError("no such file")

        result = DirectSpawner(runner=runner).spawn([launch()])[0]
        assert not result.started
        assert "no such file" in result.detail


class TestServiceLaunchContract:
    def test_an_empty_argv_is_refused(self):
        with pytest.raises(ValueError, match="non-empty argv"):
            ServiceLaunch(identity="x", display_name="X", argv=(), cwd="D:/")

    def test_spawn_results_are_frozen(self):
        from dataclasses import FrozenInstanceError

        result = SpawnResult("a", True, "ok")
        with pytest.raises(FrozenInstanceError):
            result.started = False  # type: ignore[misc]


@pytest.mark.skipif(
    shutil.which("pwsh") is None, reason="PowerShell 7 is required for the pane script"
)
def test_a_generated_pane_script_really_tees_to_the_transition_log(tmp_path):
    """The AC5 file-capture minimum, proven rather than asserted.

    Runs a generated pane script for real -- no Windows Terminal, no ports, a
    trivial inner command -- and checks the output reached the log file. The
    pane tail is stripped first so the script terminates.
    """
    log = tmp_path / "svc.log"
    spec = ServiceLaunch(
        identity="svc",
        display_name="Probe Service",
        argv=("cmd.exe", "/c", "echo", "hello-from-service"),
        cwd=str(tmp_path),
        env={"GEPETTO_PROBE": "1"},
        log_path=str(log),
    )
    body = pane_script(spec).split("Write-Host '[exit] '")[0]
    script = tmp_path / "pane.ps1"
    script.write_text(body, encoding="utf-8")

    subprocess.run(
        [shutil.which("pwsh"), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True, text=True, timeout=60, check=False,
        # The pane script runs for real -- it just does not need a window to do
        # it. The tee assertion below is what this test proves, and it reads the
        # file, not a screen.
        creationflags=NO_WINDOW,
    )
    assert log.is_file()
    assert "hello-from-service" in log.read_text(encoding="utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# M2b -- helper processes create no console; the pane still does
# --------------------------------------------------------------------------- #

class TestHelperProcessesCreateNoWindow:
    """Pinned by the kwargs each spawn actually passes, not by watching a screen.

    A console child inherits its parent's console when there is one and
    allocates its own window when there is not. A double-clicked shortcut has no
    console, so every helper the campaign runs during `observe` flashed a window
    at the operator -- on precisely the path the D1 wrapper exists to serve.
    `capture_output` does not prevent it: pipes decide where the bytes go, the
    flag decides whether a console is created alongside them.
    """

    @staticmethod
    def _recording(recorder):
        def run(argv, **kwargs):
            recorder.append(kwargs)
            return subprocess.CompletedProcess(argv, 0, "", "")
        return run

    def test_the_flag_is_real_on_windows(self):
        """Otherwise every assertion below passes against zero and proves nothing."""
        if os.name != "nt":
            pytest.skip("CREATE_NO_WINDOW is a Win32 flag")
        assert NO_WINDOW == subprocess.CREATE_NO_WINDOW
        assert NO_WINDOW != 0

    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda: probes.collect_persistence_dry_run("py"), id="persistence"),
            pytest.param(lambda: probes._tcp_rows(), id="netstat"),
            pytest.param(lambda: probes._process_table.__wrapped__(), id="cim"),
        ],
    )
    def test_every_probe_spawn_suppresses_its_console(self, monkeypatch, call):
        recorded: list[dict] = []
        monkeypatch.setattr(probes.subprocess, "run", self._recording(recorded))
        monkeypatch.setattr(probes.shutil, "which", lambda name: "pwsh")
        call()
        assert recorded, "the probe did not spawn at all; the pin is vacuous"
        for kwargs in recorded:
            assert kwargs.get("creationflags", 0) & NO_WINDOW == NO_WINDOW

    def test_the_mutating_persistence_step_suppresses_its_console(self, monkeypatch):
        recorded: list[dict] = []
        monkeypatch.setattr(campaign_module.subprocess, "run", self._recording(recorded))
        campaign_module.default_persistence("py")()
        assert recorded
        assert recorded[0].get("creationflags", 0) & NO_WINDOW == NO_WINDOW

    def test_the_pane_spawn_keeps_its_window(self, tmp_path):
        """The one place the window IS the product (P2). Suppressing it here
        would start five invisible services the operator cannot read or close."""
        recorded: list[dict] = []
        spawner = WindowsTerminalSpawner(
            tmp_path,
            shell="pwsh.exe",
            terminal="wt.exe",
            runner=self._recording(recorded),
        )
        spawner.spawn([
            ServiceLaunch(
                identity="svc",
                display_name="Svc",
                argv=("py", "-m", "svc"),
                cwd=str(tmp_path),
                log_path=str(tmp_path / "svc.log"),
            )
        ])
        assert recorded
        assert recorded[0].get("creationflags", 0) & NO_WINDOW == 0


# --------------------------------------------------------------------------- #
# S15 -- the dry-run argv names a verb the persistence CLI actually has
# --------------------------------------------------------------------------- #

class TestPersistenceDryRunArgvIsReal:
    """The argv is built once and never checked against the thing it calls.

    `collect_persistence_dry_run` spawns `<python> -m Gepetto.persistence
    preflight --dry-run` and reads the child's streams. Every test that reaches
    it monkeypatches `probes.subprocess.run` -- including the console-suppression
    pin above -- so the only property anything holds is *that* it spawned. The
    argv could name a verb renamed three BLs ago and the campaign would report
    `executed=True, exit_code=2` with an argparse usage message as its "report":
    a preflight that never ran, presented as one that did.

    Read, not run. The parser is built and asked, so no database is opened and
    nothing is classified -- which is also why this can live in a unit suite.
    """

    @staticmethod
    def _parser():
        cli = importlib.import_module("Gepetto.persistence.cli")
        # The same registry `main()` falls back to when a caller injects none.
        return cli._build_parser(cli._DEFAULT_DB_REGISTRY)

    @staticmethod
    def _spawned_argv(monkeypatch) -> list[str]:
        recorded: list[list[str]] = []

        def capture(argv, **kwargs):
            recorded.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(probes.subprocess, "run", capture)
        probes.collect_persistence_dry_run("py")
        assert recorded, "the probe did not spawn at all; the pin is vacuous"
        return recorded[0]

    def test_the_module_the_argv_names_is_importable(self):
        assert importlib.import_module("Gepetto.persistence") is not None

    def test_the_parser_accepts_the_exact_argv_the_probe_builds(self, monkeypatch):
        argv = self._spawned_argv(monkeypatch)
        assert argv[1:3] == ["-m", "Gepetto.persistence"]

        verb_args = argv[3:]
        assert verb_args == ["preflight", "--dry-run"]

        # The real CLI, asked whether it would accept that -- without running it.
        parsed = self._parser().parse_args(verb_args)
        assert parsed.dry_run is True

    def test_a_verb_the_cli_does_not_have_is_refused(self):
        """Non-vacuity for the check above: the parser must be able to say no,
        or accepting the real verb proves only that argparse exists."""
        with pytest.raises(SystemExit):
            self._parser().parse_args(["preflght", "--dry-run"])


class TestPersistenceDryRunArgvLive:
    """The same argv, resolved by the interpreter that will actually run it.

    Building the parser in-process proves the verb exists in *this* import of
    the package. The child runs `-m Gepetto.persistence` under whichever
    interpreter the campaign hands it, and that is the part which can differ --
    a bundle missing the package, or a PYTHONPATH the pane does not inherit.
    An import under `-c` is enough to prove it resolves there too, and it starts
    no database work.
    """

    def test_the_argv_module_resolves_under_the_interpreter_that_will_run_it(self):
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import importlib; importlib.import_module('Gepetto.persistence');"
                " print('resolved')",
            ],
            capture_output=True,
            text=True,
            check=False,
            creationflags=NO_WINDOW,
        )
        assert completed.returncode == 0, completed.stderr[-2000:]
        assert "resolved" in completed.stdout
