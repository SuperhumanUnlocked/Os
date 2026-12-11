from __future__ import annotations

import hashlib
import importlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from os_organism.EC.bootstrap import campaign as campaign_module
from os_organism.EC.bootstrap import probes
from os_organism.EC.bootstrap.spawn import (
    NO_WINDOW,
    DirectSpawner,
    ServiceLaunch,
    SpawnResult,
    WindowsTerminalSpawner,
    instance_window_name,
    pane_script,
    pane_title,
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
        "env": {"OS_ORGANISM_ACCESS_PORT": "8100"},
        "log_path": log,
    }
    payload.update(overrides)
    return ServiceLaunch(**payload)


@pytest.mark.tier_b
class TestPaneScript:
    def test_the_argv_appears_in_full(self):
        script = pane_script(launch())
        assert "python.exe" in script
        assert "-m" in script and "pkg.access" in script

    def test_env_is_written_into_the_pane(self):
        assert "$env:OS_ORGANISM_ACCESS_PORT = '8100'" in pane_script(launch())

    def test_the_working_directory_is_set(self):
        assert "Set-Location -LiteralPath 'D:\\repo'" in pane_script(launch())

    def test_output_tees_rather_than_redirects(self):
        # P2 + AC5 together: a plain redirect would satisfy the file minimum
        # and silently destroy the operator's live pane.
        script = pane_script(launch(log=r"D:\logs\access.log"))
        assert "Tee-Object" in script
        assert "*>&1" in script
        assert ">" not in script.replace("*>&1", "")
        # The pane marker (WO-8-G) is written before the service runs.
        assert 0 <= script.index("[pane] running access") < script.index("& 'D:\\repo")

    def test_without_a_log_path_there_is_no_tee(self):
        assert "Tee-Object" not in pane_script(launch())
        assert "[pane]" not in pane_script(launch())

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
        return (
            windows_terminal_argv(scripts, launches, shell=r"C:\pwsh.exe", window="os-organism-test"),
            launches,
        )

    def test_it_is_an_argv_list_not_a_command_string(self):
        argv, _ = self._argv()
        assert isinstance(argv, tuple)
        assert all(isinstance(item, str) for item in argv)

    def test_no_shell_sits_between_the_bootstrap_and_wt(self):
        # The legacy `cmd /c wt.exe "...long string..."` is where the genesis
        # quoting fragility lived.
        argv, _ = self._argv()
        assert "cmd" not in {item.lower() for item in argv}
        assert "/c" not in argv
        assert argv[0] == "wt.exe"

    @pytest.mark.tier_b
    def test_the_first_service_opens_a_tab_and_the_rest_split(self):
        argv, _ = self._argv(3)
        assert argv.count("new-tab") == 1
        assert argv.count("split-pane") == 2

    @pytest.mark.tier_b
    def test_separators_are_their_own_arguments(self):
        argv, _ = self._argv(3)
        assert argv.count(";") == 2

    @pytest.mark.tier_b
    def test_every_pane_runs_the_resolved_shell_not_a_bare_name(self):
        argv, launches = self._argv(2)
        # The genesis defect was the literal "powershell.exe", which silently
        # meant 5.1 no matter who launched the tool.
        assert argv.count(r"C:\pwsh.exe") == len(launches)
        assert "powershell.exe" not in argv

    @pytest.mark.tier_b
    def test_every_pane_gets_its_own_script(self):
        argv, launches = self._argv(3)
        files = [item for item in argv if item.endswith(".ps1")]
        assert len(files) == len(launches)
        assert len(set(files)) == len(launches)

    @pytest.mark.tier_b
    def test_single_service_needs_no_separator(self):
        argv, _ = self._argv(1)
        assert ";" not in argv
        assert "split-pane" not in argv

    @pytest.mark.tier_b
    def test_mismatched_inputs_are_refused(self):
        with pytest.raises(ValueError, match="exactly one pane script"):
            windows_terminal_argv([Path("a.ps1")], [launch(), launch("b")], shell="p", window="w")

    @pytest.mark.tier_b
    def test_an_empty_campaign_is_refused(self):
        with pytest.raises(ValueError, match="at least one service"):
            windows_terminal_argv([], [], shell="p", window="w")

    @pytest.mark.tier_b
    @pytest.mark.parametrize("target", ["", "0", " NEW "])
    def test_a_positional_window_target_is_refused(self, target):
        # F162-29: window 0 (the most recently used one) put a rehearsal tab into
        # the productive window. Only a name isolates an instance.
        with pytest.raises(ValueError, match="named window"):
            windows_terminal_argv([Path("a.ps1")], [launch()], shell="p", window=target)

    @pytest.mark.tier_b
    def test_titles_carry_label_service_and_port(self):
        launches = [launch("access", port=8100), launch("router", port=8000)]
        argv = windows_terminal_argv(
            [Path("a.ps1"), Path("b.ps1")], launches, shell="p", window="w", label="PROD"
        )
        titles = [argv[i + 1] for i, item in enumerate(argv) if item == "--title"]
        assert titles == ["PROD Access Service :8100", "PROD Router Service :8000"]


class TestInstanceWindow:
    """F162-29: one WT window per instance root, never a positional target."""

    def _spawn_argv(self, script_dir, instance_root=None):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        WindowsTerminalSpawner(
            script_dir, instance_root=instance_root, shell="pwsh.exe", terminal="wt.exe",
            runner=runner,
        ).spawn([launch()])
        return calls[0]

    def test_the_argv_names_the_instance_window_and_never_the_mru_window(self, tmp_path):
        logs = tmp_path / "log"
        argv = self._spawn_argv(logs / "bootstrap" / "panes", logs)
        assert argv[1:3] == ("-w", instance_window_name(logs))
        assert re.fullmatch(r"os-organism-[0-9a-f]{12}", argv[2])
        assert argv[argv.index("-w") + 1] != "0"
        assert argv.count("-w") == 1

    @pytest.mark.tier_b
    def test_the_name_is_twelve_hex_of_the_sha256_of_the_normalised_root(self, tmp_path):
        expected = hashlib.sha256(
            os.path.normcase(os.path.abspath(tmp_path)).encode("utf-8")
        ).hexdigest()[:12]
        assert instance_window_name(tmp_path) == f"os-organism-{expected}"

    @pytest.mark.tier_b
    def test_one_root_names_one_window_across_spawner_instances(self, tmp_path):
        logs = tmp_path / "log"
        first = WindowsTerminalSpawner(logs / "bootstrap" / "panes", instance_root=logs)
        second = WindowsTerminalSpawner(tmp_path / "elsewhere", instance_root=str(logs) + os.sep)
        assert first.window_name == second.window_name
        assert self._spawn_argv(tmp_path / "a", logs)[2] == self._spawn_argv(tmp_path / "b", logs)[2]

    @pytest.mark.tier_b
    @pytest.mark.skipif(sys.platform != "win32", reason="Windows path comparison is case-insensitive")
    def test_spellings_of_one_windows_root_name_one_window(self):
        assert instance_window_name(r"D:\Gepetto_State\log") == instance_window_name(
            "d:/gepetto_state/LOG/"
        )

    @pytest.mark.tier_b
    def test_different_roots_name_different_windows(self, tmp_path):
        prod = instance_window_name(tmp_path / "Gepetto_State" / "log")
        rehearsal = instance_window_name(tmp_path / "Gepetto_State_Rehearsal" / "log")
        lane = instance_window_name(tmp_path / "lane-2" / "os_organism" / "var" / "log")
        assert len({prod, rehearsal, lane}) == 3

    @pytest.mark.tier_b
    def test_the_release_does_not_take_part(self, tmp_path):
        # Two releases of one instance share its logs root and so its window.
        logs = tmp_path / "state" / "log"
        argv_r1 = self._spawn_argv(tmp_path / "releases" / "r1" / "panes", logs)
        argv_r2 = self._spawn_argv(tmp_path / "releases" / "r2" / "panes", logs)
        assert argv_r1[2] == argv_r2[2]

    @pytest.mark.tier_b
    def test_without_an_instance_root_the_script_dir_names_the_window(self, tmp_path):
        assert WindowsTerminalSpawner(tmp_path).window_name == instance_window_name(tmp_path)

    @pytest.mark.tier_b
    def test_the_productive_runtime_binds_the_window_to_the_logs_root(self, tmp_path):
        runtime = campaign_module.default_runtime(
            logs_dir=tmp_path / "log", interpreter="py", evidence_probe=lambda f, c: (True, "")
        )
        assert runtime.spawner.window_name == instance_window_name(tmp_path / "log")


@pytest.mark.tier_b
class TestPaneTitles:
    def test_the_title_format_is_label_service_port(self):
        assert pane_title(launch(port=8100), "PROD") == "PROD Access Service :8100"
        assert pane_title(launch(port=18100), "REHEARSAL") == "REHEARSAL Access Service :18100"
        assert pane_title(launch(port=8100), "DEV lane-2") == "DEV lane-2 Access Service :8100"

    def test_unknown_parts_are_left_out_not_invented(self):
        assert pane_title(launch()) == "Access Service"
        assert pane_title(launch(display_name=""), "PROD") == "PROD access"

    def test_the_pane_script_shows_the_same_title(self):
        script = pane_script(launch(port=8100), label="REHEARSAL")
        assert "WindowTitle = 'REHEARSAL Access Service :8100'" in script
        assert "Write-Host 'REHEARSAL Access Service :8100' -ForegroundColor Cyan" in script

    def test_the_label_is_resolved_once_per_spawn_and_only_with_work(self, tmp_path):
        asked = []

        def label():
            asked.append(1)
            return "DEV x"

        calls = []
        spawner = WindowsTerminalSpawner(
            tmp_path, instance_label=label, shell="pwsh.exe", terminal="wt.exe",
            runner=lambda argv, **kw: calls.append(argv)
            or subprocess.CompletedProcess(argv, 0, "", ""),
        )
        assert spawner.spawn([]) == ()
        assert asked == []
        spawner.spawn([launch("a", port=1), launch("b", port=2)])
        assert asked == [1]
        assert "DEV x A Service :1" in calls[0]
        assert "WindowTitle = 'DEV x B Service :2'" in (tmp_path / "pane-b.ps1").read_text(
            encoding="utf-8"
        )


def _ok_line(*, rehearsal: bool, production: bool) -> str:
    return (
        f"{campaign_module.RELEASE_OK_MARKER} tag=t | commit=c | rehearsal={rehearsal} "
        f"| root=r | production={production}"
    )


@pytest.mark.tier_b
class TestInstanceLabel:
    """MUST 2 truth table: PROD iff is_production_root(), REHEARSAL, else DEV <root>."""

    @pytest.mark.parametrize(
        ("manifest", "lines", "expected"),
        [
            (True, [_ok_line(rehearsal=False, production=True)], "PROD"),
            (True, [_ok_line(rehearsal=True, production=False)], "REHEARSAL"),
            # A non-rehearsal release that is not production: state inside it, or
            # not the release its ProdRoot's `current` names (BL-168 D1).
            (True, [_ok_line(rehearsal=False, production=False)], "DEV Gepetto_Os"),
            (False, [_ok_line(rehearsal=False, production=True)], "DEV Gepetto_Os"),
        ],
    )
    def test_the_truth_table(self, manifest, lines, expected):
        assert campaign_module.instance_label_from(manifest, lines, "Gepetto_Os") == expected

    def test_the_protocol_is_spelled_as_the_r3_probe_spells_it(self):
        assert campaign_module.RELEASE_OK_MARKER == probes.RELEASE_OK_MARKER
        assert campaign_module.RELEASE_MANIFEST_NAME == probes.RELEASE_MANIFEST_NAME

    def test_a_dev_checkout_is_labelled_by_its_folder_without_a_process(
        self, tmp_path, monkeypatch
    ):
        root = tmp_path / "lane-2"
        root.mkdir()
        monkeypatch.setattr(
            campaign_module.subprocess, "run",
            lambda *a, **k: pytest.fail("no process may run without a manifest"),
        )
        assert campaign_module.default_instance_label("py", root=root)() == "DEV lane-2"

    @pytest.mark.parametrize(
        ("completed", "expected"),
        [
            (subprocess.CompletedProcess([], 0, _ok_line(rehearsal=False, production=True) + "\n", ""), "PROD"),
            (OSError("no interpreter"), "DEV r1"),
        ],
    )
    def test_a_release_root_asks_persistence_once(self, tmp_path, monkeypatch, completed, expected):
        root = tmp_path / "r1"
        root.mkdir()
        (root / "release.json").write_text("{}", encoding="utf-8")
        seen = []

        def run(argv, **kwargs):
            seen.append(argv)
            if isinstance(completed, Exception):
                raise completed
            return completed

        monkeypatch.setattr(campaign_module.subprocess, "run", run)
        assert campaign_module.default_instance_label("py", root=root)() == expected
        assert seen == [["py", "-m", "os_organism.persistence", "release-identity"]]


@pytest.mark.tier_b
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
        import os_organism.EC.bootstrap.spawn as module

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


@pytest.mark.tier_b
class TestResolveShell:
    def test_an_explicit_shell_is_returned_unchanged(self):
        assert resolve_shell(r"C:\custom\pwsh.exe") == r"C:\custom\pwsh.exe"

    def test_a_missing_pwsh_raises_with_no_silent_downgrade(self, monkeypatch):
        monkeypatch.setattr(shutil, "which", lambda name: None)
        with pytest.raises(FileNotFoundError, match="no fallback"):
            resolve_shell()


@pytest.mark.tier_b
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


@pytest.mark.tier_b
class TestServiceLaunchContract:
    def test_an_empty_argv_is_refused(self):
        with pytest.raises(ValueError, match="non-empty argv"):
            ServiceLaunch(identity="x", display_name="X", argv=(), cwd="D:/")

    def test_spawn_results_are_frozen(self):
        from dataclasses import FrozenInstanceError

        result = SpawnResult("a", True, "ok")
        with pytest.raises(FrozenInstanceError):
            result.started = False  # type: ignore[misc]


@pytest.mark.tier_b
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
        env={"OS_ORGANISM_PROBE": "1"},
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

    @pytest.mark.tier_b
    def test_the_flag_is_real_on_windows(self):
        """Otherwise every assertion below passes against zero and proves nothing."""
        if os.name != "nt":
            pytest.skip("CREATE_NO_WINDOW is a Win32 flag")
        assert NO_WINDOW == subprocess.CREATE_NO_WINDOW
        assert NO_WINDOW != 0

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda: probes.collect_persistence_dry_run("py"), id="persistence"),
            # The recorded run answers nothing readable, which _tcp_rows reports
            # as an observation not made; only the spawn flags are under test.
            pytest.param(lambda: probes.observe_ports([1]), id="netstat"),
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

    @pytest.mark.tier_b
    def test_the_mutating_persistence_step_suppresses_its_console(self, monkeypatch):
        recorded: list[dict] = []
        monkeypatch.setattr(campaign_module.subprocess, "run", self._recording(recorded))
        campaign_module.default_persistence("py")()
        assert recorded
        assert recorded[0].get("creationflags", 0) & NO_WINDOW == NO_WINDOW

    @pytest.mark.parametrize(
        "call",
        [
            pytest.param(lambda _r: probes.collect_persistence_dry_run("py"), id="dry-run"),
            pytest.param(lambda r: probes.check_release_identity("py", root=r), id="identity"),
            pytest.param(lambda _r: campaign_module.default_persistence("py")(), id="preflight"),
            pytest.param(
                lambda _r: campaign_module.default_profile_reconcile("py")(), id="reconcile",
            ),
            pytest.param(
                lambda r: campaign_module.default_instance_label("py", root=r)(), id="label",
            ),
        ],
    )
    def test_every_python_child_runs_from_the_code_root(self, tmp_path, monkeypatch, call):
        """`python -m` puts its cwd first on sys.path; the operator's cwd must
        never pick the code a boot helper runs. The code root, not the
        test seam `root`: that one only says where a manifest is looked for."""
        release_root = tmp_path / "release"
        release_root.mkdir()
        (release_root / "release.json").write_text("{}", encoding="utf-8")
        recorded: list[dict] = []
        monkeypatch.setattr(campaign_module.subprocess, "run", self._recording(recorded))
        monkeypatch.chdir(tmp_path)
        call(release_root)
        assert recorded, "the helper did not spawn at all; the pin is vacuous"
        code_root = Path(campaign_module.__file__).resolve().parents[3]
        assert [kwargs.get("cwd") for kwargs in recorded] == [code_root]

    @pytest.mark.tier_b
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

@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.oracle.dry_run_argv")
class TestPersistenceDryRunArgvIsReal:
    """The argv is built once and never checked against the thing it calls.

    `collect_persistence_dry_run` spawns `<python> -m os_organism.persistence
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
        cli = importlib.import_module("os_organism.persistence.cli")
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
        assert importlib.import_module("os_organism.persistence") is not None

    def test_the_parser_accepts_the_exact_argv_the_probe_builds(self, monkeypatch):
        argv = self._spawned_argv(monkeypatch)
        assert argv[1:3] == ["-m", "os_organism.persistence"]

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

    @pytest.mark.parametrize("release", [False, True])
    def test_the_parser_accepts_the_mutating_preflight_argv(self, monkeypatch, release):
        """The campaign's own preflight, plain and in release mode."""
        recorded: list[list[str]] = []

        def capture(argv, **kwargs):
            recorded.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, "", "")

        monkeypatch.setattr(campaign_module.subprocess, "run", capture)
        campaign_module.default_persistence("py", release=release)()
        assert recorded[0][1:3] == ["-m", "os_organism.persistence"]
        verb_args = recorded[0][3:]
        assert verb_args == (["preflight", "--release"] if release else ["preflight"])
        parsed = self._parser().parse_args(verb_args)
        assert (parsed.release, parsed.dry_run) == (release, False)


@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.non_vacuity.dry_run_argv")
class TestPersistenceDryRunArgvLive:
    """The same argv, resolved by the interpreter that will actually run it.

    Building the parser in-process proves the verb exists in *this* import of
    the package. The child runs `-m os_organism.persistence` under whichever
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
                "import importlib; importlib.import_module('os_organism.persistence');"
                " print('resolved')",
            ],
            capture_output=True,
            text=True,
            check=False,
            creationflags=NO_WINDOW,
        )
        assert completed.returncode == 0, completed.stderr[-2000:]
        assert "resolved" in completed.stdout


class TestBootPreflightOnAMarkedStateRoot:
    """BL-168 V1, end to end: a dev lane whose instance configuration names a
    marked productive state root boots into a refusal, not into recovery.

    The campaign's own seams spawn the real `python -m os_organism.persistence
    preflight [--dry-run]` from this checkout (dev code). The state root is
    scratch; its DBs are stores at rest with a stale `-wal`. The diagnosis
    reads such a store from a byte copy, so neither a changed nor an unchanged
    tree tells whether a spawn reached the stores: the proof of reach is the
    report (a verdict per store, or none), and the tree is asserted unchanged
    on both roots.
    """

    _MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'

    @staticmethod
    def _stale_wal_db(state: Path, role: str) -> None:
        import sqlite3

        db = state / role / f"{role}.db"
        db.parent.mkdir(parents=True)
        conn = sqlite3.connect(str(db))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("CREATE TABLE t (x)")
        conn.execute("INSERT INTO t VALUES (1)")
        conn.commit()
        wal = db.with_name(db.name + "-wal")
        held = db.with_name(db.name + ".held")
        shutil.copy2(wal, held)
        conn.close()
        held.replace(wal)

    @staticmethod
    def _tree(root: Path) -> dict[str, tuple[int, int]]:
        return {
            p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()
        }

    @pytest.fixture
    def state(self, tmp_path, monkeypatch) -> Path:
        state = tmp_path / "prod-state"
        # `access` is the first DB preflight visits (sorted), so the control
        # below reaches a stale WAL before anything else can stop the run.
        for role in ("access", "registry"):
            self._stale_wal_db(state, role)
        instance = tmp_path / "instance"
        instance.mkdir()
        (instance / "runtime.local.json").write_text(
            '{"paths": {"data_dir": "%s"}}' % state.as_posix(), encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(instance))
        monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[4]))
        return state

    _STORES = ("access", "registry")

    def _runs(self):
        dry = probes.collect_persistence_dry_run(sys.executable)
        live = campaign_module.default_persistence(sys.executable)()
        return [(dry.exit_code, dry.report), live]

    @staticmethod
    def _verdicts(report, name: str) -> list[tuple[str, str]]:
        """Each block the report gives store ``name``: its `<name> | …` line
        and the line under it (the reason or detail)."""
        lines = [line.strip() for line in report]
        return [(line, lines[i + 1] if i + 1 < len(lines) else "")
                for i, line in enumerate(lines) if line.startswith(f"{name} | ")]

    def test_both_preflight_calls_refuse_and_touch_nothing(self, state):
        """The refusal comes first: exit 1, the NOT_PRODUCTION_ROOT line, no
        verdict for any store, the tree unchanged."""
        (state / "gepetto-productive-state-root.json").write_text(
            self._MARKER, encoding="utf-8")
        before = self._tree(state)
        for code, report in self._runs():
            assert code == 1, report
            assert any("| REFUSED | NOT_PRODUCTION_ROOT |" in line for line in report)
            for name in self._STORES:
                assert self._verdicts(report, name) == [], report
        assert self._tree(state) == before

    def test_unmarked_both_calls_diagnose_each_store_and_leave_it_at_rest(self, state):
        """Non-vacuity by the report: without the marker the very same spawns
        give access and registry a verdict -- tables without the framework,
        `needs_adoption`, so no arm and no boot -- and no refusal. The stores
        at rest are diagnosed on a copy: their files stay as they were. The
        missing governance store gets its own verdict in both reports: the
        dry run finds no restore source and reports it not bootable, the live
        run finds nothing to restore from and fails closed (its directory made
        for the breaker) -- no traceback, so registry after it is still
        reached."""
        before = {k: v for k, v in self._tree(state).items() if k.startswith(self._STORES)}
        (_, dry), (_, live) = self._runs()
        for report in (dry, live):
            assert not any("NOT_PRODUCTION_ROOT" in line for line in report), report
            assert not any("Traceback" in line for line in report), report
        reason = "operator setup required (needs_adoption); not auto-recoverable."
        for name in self._STORES:
            assert self._verdicts(dry, name) == [
                (f"{name} | DRY-RUN | action=fail_closed | boots=False", f"reason: {reason}")], dry
            assert self._verdicts(live, name) == [
                (f"{name} | recovery fail_closed | success=False", f"detail: {reason}")], live
        assert self._verdicts(dry, "governance") == [(
            "governance | DRY-RUN | action=restore_snapshot | boots=False",
            "reason: no valid snapshot and no seed fallback")], dry
        assert self._verdicts(live, "governance") == [(
            "governance | recovery fail_closed | success=False",
            "detail: no valid snapshot and no seed fallback; manual recovery required.")], live
        after = {k: v for k, v in self._tree(state).items() if k.startswith(self._STORES)}
        assert after == before
