"""Regression evidence for the double-click spawn failure.

Operator evidence: double-click and Run-box starts produced UAC prompts, an
`Microsoft.WindowsTerminal_8wekyb3d8bbwe!App` activation error, and five
`STARTUP_FAILURE`s whose transition logs were empty — the panes never existed.
The same command from a console worked.

**The measured cause, which is not where it first looked.** Both
`wt.exe` and `pwsh` on `PATH` are zero-byte App Execution Aliases, and *which*
PATH a process sees depends on its parent: a console parent finds the real
executables, an Explorer-launched parent finds the aliases. Handing an alias to
a pane makes the pane activate a packaged app, and that activation is refused
from an Explorer parent.

Measured from a real `explorer.exe <lnk>` parent, production dispatch unchanged:

    pane shell = pwsh alias     -> wt.exe rc=0, pane NEVER ran
    pane shell = resolved pwsh  -> wt.exe rc=0, pane ran

Same terminal, same argv, same CreateProcess. The terminal *dispatch* was never
at fault; the pane's own shell was. Both ends are resolved now, because an alias
at either end reproduces the failure.

Three guards, because any one alone would have let this ship:

* **terminal** — resolve `wt.exe` to the packaged executable (`TestTerminalResolution`);
* **shell** — resolve `pwsh` the same way (`TestPaneShellIsNeverAnAlias`), which
  is the half that actually caused the double-click failure;
* **diagnosis** — if a pane never runs anyway, say so, instead of handing the
  operator five timeouts for a cause two steps upstream (`TestMissingPaneDetail`).

Nothing here launches Windows Terminal into a productive state. The resolvers
are exercised against real filesystem objects; the campaign cases use the
injected seams.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from os_organism.EC.bootstrap import spawn as spawn_module
from os_organism.EC.bootstrap.campaign import (
    _explain_missing_pane,
    _last_service_line,
    apply,
)
from os_organism.EC.bootstrap.capture import CaptureStore
from os_organism.EC.bootstrap.facts import SERVICE_FACTS, fact_for
from os_organism.EC.bootstrap.planning import (
    CampaignVerdict,
    PlanAction,
    ServicePlan,
    StartPlan,
)
from os_organism.EC.bootstrap.spawn import (
    PANE_MARKER,
    ServiceLaunch,
    SpawnResult,
    appexeclink_target,
    resolve_terminal,
    windows_terminal_argv,
)
from os_organism.EC.bootstrap.tests.test_campaign import (
    ENV_MAP,
    EPOPTIS_PORT,
    PORTS,
    RecordingSpawner,
    passing_preflight,
    runtime_for,
    start_plan,
)

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="App Execution Aliases are Windows")


# --------------------------------------------------------------------------- #
# F1/F2 -- the alias is resolved before launch
# --------------------------------------------------------------------------- #

@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.oracle.path_alias_resolution")
class TestTerminalResolution:
    """The resolver's contract, provable on any host.

    The three nodes that need a real App Execution Alias moved to
    `TestTerminalResolutionLive` (BL-138 AP-7b): they are the non-vacuity half,
    and a member made only of them refuses on a host that cannot answer instead
    of passing quietly. What stays here is what must hold everywhere.
    """

    def test_a_zero_byte_file_is_not_an_alias(self, tmp_path):
        """Size is a symptom, the reparse tag is the fact.

        Every alias this resolver exists for is zero bytes, which makes `size ==
        0` a tempting shortcut -- and a wrong one: it would resolve away any
        empty file that happened to be on PATH, and it would stop resolving the
        day Microsoft ships a non-empty stub. `appexeclink_target` reads
        `FSCTL_GET_REPARSE_POINT`; this is the node that notices if it ever
        stops.
        """
        empty = tmp_path / "wt.exe"
        empty.write_bytes(b"")
        assert appexeclink_target(empty) is None

    def test_an_explicit_terminal_still_wins(self):
        """Injection must survive the resolver, or every test double breaks."""
        assert resolve_terminal("fake-wt.exe") == "fake-wt.exe"

    def test_a_plain_executable_is_not_mistaken_for_an_alias(self, tmp_path):
        ordinary = tmp_path / "notanalias.exe"
        ordinary.write_bytes(b"MZ")
        assert appexeclink_target(ordinary) is None

    def test_a_missing_path_resolves_to_none(self, tmp_path):
        assert appexeclink_target(tmp_path / "absent.exe") is None

    def test_resolution_never_raises(self, monkeypatch):
        """Best-effort by contract: a host this does not understand must start
        exactly as it did before, not fail to start."""
        monkeypatch.setattr(spawn_module.shutil, "which", lambda name: None)
        assert resolve_terminal() == "wt.exe"

    def test_the_resolver_swallows_its_own_failures(self, monkeypatch, tmp_path):
        """`appexeclink_target` promises never to raise. Proven by making the
        Win32 layer it depends on unavailable, not by stubbing the function
        itself -- stubbing would only test the stub."""
        alias = tmp_path / "wt.exe"
        alias.write_bytes(b"")

        import builtins

        real_import = builtins.__import__

        def refuse_ctypes(name, *args, **kwargs):
            if name == "ctypes":
                raise ImportError("no ctypes here")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", refuse_ctypes)
        assert appexeclink_target(alias) is None

        monkeypatch.setattr(spawn_module.shutil, "which", lambda name: str(alias))
        assert resolve_terminal() == str(alias), "must fall back to the alias"


@pytest.mark.os_organism_proof("ec_bootstrap.real_observation_contract.non_vacuity.path_alias_resolution")
class TestTerminalResolutionLive:
    """The alias, read off this machine.

    This is the substitute evidence for a seam no automated test can reach.
    Explorer-parent activation cannot be synthesised from a console: a test runs
    under the parent it was given, and manufacturing the other one means
    `explorer.exe <lnk>` -- a detached, window-owning spawn with no in-band
    result. What *can* be read is the thing the activation turns on: the alias
    is a zero-byte APPEXECLINK reparse point, the resolved target is an ordinary
    PE image, and only the second is what `CreateProcess` accepts from any
    parent.

    Each node skips with its reason rather than passing on a host with no
    Windows Terminal, so an all-skipped run says so instead of reading green.
    """

    @WINDOWS_ONLY
    def test_the_alias_on_path_is_not_an_executable(self):
        """The premise. If this ever stops holding, the fix is moot -- and the
        test should be the thing that notices, not a failed campaign."""
        alias = shutil.which("wt.exe")
        if alias is None:
            pytest.skip("Windows Terminal is not installed on this host")
        assert Path(alias).stat().st_size == 0, "wt.exe on PATH is a real file here"

    @WINDOWS_ONLY
    def test_resolution_yields_a_real_executable(self):
        alias = shutil.which("wt.exe")
        if alias is None:
            pytest.skip("Windows Terminal is not installed on this host")
        resolved = resolve_terminal()
        assert resolved != alias, "still pointing at the alias"
        assert Path(resolved).is_file()
        assert Path(resolved).stat().st_size > 0

    @WINDOWS_ONLY
    def test_the_resolved_executable_is_launchable_from_a_shell_less_parent(self):
        """The property that made the double-click start work, read not run.

        What actually distinguishes the two paths is *what the file is*. The
        alias is a zero-byte APPEXECLINK reparse point: `CreateProcess` on it
        does not execute anything, it asks Windows to activate a packaged app,
        and that activation is what an Explorer parent is refused. The resolved
        target is an ordinary PE image, which `CreateProcess` accepts from any
        parent because no activation is involved.

        Verified structurally rather than by launching. `wt.exe` is a
        GUI-subsystem program, so `--help` does not print usage to a pipe -- it
        opens a window, every time, `DEVNULL` or not. A suite that pops windows
        at whoever runs it is not paying for the extra confidence: the reparse
        read below distinguishes the two files exactly, which is the whole
        claim, and the launch only ever re-confirmed it more expensively.
        """
        alias = shutil.which("wt.exe")
        if alias is None:
            pytest.skip("Windows Terminal is not installed on this host")

        # The alias half: it IS an activation stub, so this is not vacuous.
        assert appexeclink_target(alias) is not None, "wt.exe on PATH is not an alias here"

        resolved = Path(resolve_terminal())
        assert resolved.is_file()
        assert resolved.stat().st_size > 0, "resolution yielded another zero-byte stub"
        assert appexeclink_target(resolved) is None, "the resolved target is still an alias"
        with resolved.open("rb") as handle:
            assert handle.read(2) == b"MZ", "the resolved target is not a PE image"


# --------------------------------------------------------------------------- #
# F2 -- the fix must not reintroduce the quoting class
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestArgvStaysAList:
    def launch(self, identity="access"):
        return ServiceLaunch(
            identity=identity,
            display_name="Access Service",
            argv=("C:\\Program Files\\py\\python.exe", "-m", "x"),
            cwd="D:\\Gepetto_Os",
            log_path="D:\\logs\\a b\\access.log",
        )

    def test_the_resolved_path_travels_as_one_argument(self, tmp_path):
        """The resolved executable lives under `C:\\Program Files\\WindowsApps`,
        which contains a space. If it were ever concatenated into a command
        string this would split, which is the genesis defect returning."""
        scripts = (tmp_path / "pane-access.ps1",)
        argv = windows_terminal_argv(
            scripts, (self.launch(),),
            shell="pwsh.exe",
            window="os-organism-test",
            terminal="C:\\Program Files\\WindowsApps\\Microsoft.WindowsTerminal_x\\wt.exe",
        )
        assert isinstance(argv, tuple)
        assert argv[0] == "C:\\Program Files\\WindowsApps\\Microsoft.WindowsTerminal_x\\wt.exe"
        assert all(isinstance(item, str) for item in argv)

    def test_the_spawner_passes_a_list_to_the_runner(self, tmp_path):
        seen = {}

        def runner(argv, **kwargs):
            seen["argv"] = argv
            seen["kwargs"] = kwargs
            return subprocess.CompletedProcess(argv, 0, "", "")

        spawner = spawn_module.WindowsTerminalSpawner(
            tmp_path, shell="pwsh.exe", runner=runner, terminal="fake-wt.exe"
        )
        spawner.spawn([self.launch()])

        assert isinstance(seen["argv"], (list, tuple))
        assert "shell" not in seen["kwargs"], "a shell would reinstate the quoting layer"


# --------------------------------------------------------------------------- #
# F3 -- a pane that never ran is reported as such
# --------------------------------------------------------------------------- #

@pytest.mark.tier_b
class TestMissingPaneDetail:
    def test_an_empty_log_becomes_a_pane_that_never_ran(self, tmp_path):
        capture = CaptureStore(tmp_path)
        capture.begin("access")
        detail = _explain_missing_pane(capture, fact_for("access"), "not satisfied within 15s")

        assert "pane never ran its script" in detail
        assert "wrote nothing to its transition log" in detail
        assert "not satisfied within 15s" in detail, "the probe result must survive"

    def test_a_log_with_service_output_is_left_alone(self, tmp_path):
        """A real startup failure must not be relabelled as a missing window.

        Written raw, the way the pane script's tee writes it — `note()` stamps
        `[bootstrap]` and is by definition not service output.
        """
        capture = CaptureStore(tmp_path)
        path = capture.begin("access")
        path.write_text("Traceback: port already in use\n", encoding="utf-8")
        detail = _explain_missing_pane(capture, fact_for("access"), "not satisfied within 15s")

        assert detail == "not satisfied within 15s"
        assert "pane never ran its script" not in detail

    def test_bootstrap_notes_alone_do_not_count_as_a_pane(self, tmp_path):
        """The exact shape of the operator's evidence: "bootstrap lines only".

        The campaign always notes its own `spawn:` line before the evidence
        wait, so a check for "is the file non-empty" would never fire.
        """
        capture = CaptureStore(tmp_path)
        capture.begin("access")
        capture.note("access", "spawn: pane started; output tees to <log>")
        assert capture.tail("access"), "precondition: the file is not empty"

        detail = _explain_missing_pane(capture, fact_for("access"), "not satisfied within 15s")
        assert "pane never ran its script" in detail

    def test_the_campaign_reports_it(self, tmp_path):
        """End to end on the injected seams: a spawner that claims success while
        producing no pane is exactly the observed failure."""
        class SilentSpawner:
            def spawn(self, launches):
                return tuple(
                    SpawnResult(item.identity, True, "pane started; output tees to <log>")
                    for item in launches
                )

        report = apply(
            start_plan({"access": PlanAction.START}),
            runtime_for(tmp_path, spawner=SilentSpawner(), evidence=False),
        )

        assert report.verdict is CampaignVerdict.FAILED
        assert "pane never ran its script" in report.transitions[0].detail

    def test_a_converged_campaign_never_reaches_the_explanation(self, tmp_path):
        report = apply(
            start_plan(dict.fromkeys(PORTS, PlanAction.ALREADY_RUNNING)),
            runtime_for(tmp_path),
        )
        assert report.verdict is CampaignVerdict.READY
        assert not any("pane never ran its script" in item.detail for item in report.transitions)


# --------------------------------------------------------------------------- #
# The measured cause: the PANE SHELL, not the terminal dispatch
# --------------------------------------------------------------------------- #

class TestPaneShellIsNeverAnAlias:
    """Measured from a real Explorer-launched parent (`explorer.exe <lnk>`):

        pane shell = pwsh alias      -> wt.exe rc=0, pane NEVER ran
        pane shell = resolved pwsh   -> wt.exe rc=0, pane ran

    Identical dispatch, identical argv shape, identical terminal. The only
    variable is which pwsh path reaches the pane. `shutil.which` finds the alias
    under an Explorer parent and the real executable under a console parent,
    because the two see different PATHs — which is exactly why this failed only
    on double-click.
    """

    @WINDOWS_ONLY
    def test_the_resolved_shell_is_a_real_executable(self):
        from os_organism.EC.bootstrap.spawn import resolve_shell

        if shutil.which("pwsh") is None:
            pytest.skip("PowerShell 7 is not installed on this host")
        resolved = resolve_shell()
        assert Path(resolved).is_file()
        assert Path(resolved).stat().st_size > 0, "the pane shell is an App Execution Alias"

    def test_an_alias_shell_is_resolved_away(self, monkeypatch, tmp_path):
        from os_organism.EC.bootstrap import spawn as module

        alias = tmp_path / "pwsh.exe"
        alias.write_bytes(b"")
        real = tmp_path / "real" / "pwsh.exe"
        real.parent.mkdir()
        real.write_bytes(b"MZ")

        monkeypatch.setattr(module.shutil, "which", lambda name: str(alias))
        monkeypatch.setattr(module, "appexeclink_target", lambda path: str(real))

        assert module.resolve_shell() == str(real)

    def test_a_shell_that_is_not_an_alias_is_left_alone(self, monkeypatch, tmp_path):
        from os_organism.EC.bootstrap import spawn as module

        ordinary = tmp_path / "pwsh.exe"
        ordinary.write_bytes(b"MZ")
        monkeypatch.setattr(module.shutil, "which", lambda name: str(ordinary))
        monkeypatch.setattr(module, "appexeclink_target", lambda path: None)

        assert module.resolve_shell() == str(ordinary)

    def test_an_explicit_shell_still_wins(self):
        from os_organism.EC.bootstrap.spawn import resolve_shell

        assert resolve_shell("pwsh.exe") == "pwsh.exe"

    def test_a_missing_shell_still_fails_closed(self, monkeypatch):
        from os_organism.EC.bootstrap import spawn as module

        monkeypatch.setattr(module.shutil, "which", lambda name: None)
        with pytest.raises(FileNotFoundError, match="PowerShell 7"):
            module.resolve_shell()

    @WINDOWS_ONLY
    def test_neither_end_of_the_pane_command_is_an_alias(self):
        """Both halves matter: an alias at either end reproduces the failure."""
        from os_organism.EC.bootstrap.spawn import resolve_shell, resolve_terminal

        if shutil.which("pwsh") is None or shutil.which("wt.exe") is None:
            pytest.skip("Windows Terminal or PowerShell 7 is not installed")
        for role, path in (("terminal", resolve_terminal()), ("shell", resolve_shell())):
            assert Path(path).stat().st_size > 0, f"the {role} resolves to an alias"


# --------------------------------------------------------------------------- #
# BL-192 AP-8 WO-8-G -- every pane Windows Terminal is asked for, it can create
# --------------------------------------------------------------------------- #


def _wt_commands(argv):
    """(verb, -s value, pane identity) per `;`-separated wt subcommand."""
    commands, current = [], []
    for item in argv[3:]:
        if item == ";":
            commands.append(current)
            current = []
        else:
            current.append(item)
    commands.append(current)
    out = []
    for command in commands:
        size = command[command.index("-s") + 1] if "-s" in command else None
        script = command[command.index("-File") + 1] if "-File" in command else None
        identity = Path(script).stem.removeprefix("pane-") if script else None
        out.append((command[0], size, identity))
    return out


_ALL = [fact.identity for fact in SERVICE_FACTS]
_LAYOUT_ROWS = {
    # id: (services started, expected wt subcommands)
    "full-start-two-tabs-first-focused": (
        _ALL,
        [
            ("new-tab", None, "router"),
            ("split-pane", "0.6667", "workerbee"),
            ("split-pane", "0.5000", "m2"),
            ("new-tab", None, "access"),
            ("split-pane", "0.6667", "caddy"),
            ("split-pane", "0.5000", "epoptis"),
            ("focus-tab", None, None),
        ],
    ),
    "one-group-one-tab-no-focus": (
        ["access", "caddy", "epoptis"],
        [
            ("new-tab", None, "access"),
            ("split-pane", "0.6667", "caddy"),
            ("split-pane", "0.5000", "epoptis"),
        ],
    ),
    "one-per-group": (
        ["router", "epoptis"],
        [("new-tab", None, "router"), ("new-tab", None, "epoptis"), ("focus-tab", None, None)],
    ),
    "targeted-single-service": (["epoptis"], [("new-tab", None, "epoptis")]),
}


class TestPaneLayout:
    """Failure mechanism: a pane Windows Terminal drops is invisible to `wt`
    (it still exits 0, WO-8-F), so the layout itself must never ask for a
    split it cannot fit. Halving splits, a lost tab, a service in the wrong
    tab or a window left on the second tab all show here, from the declared
    facts through the campaign's real launch wiring."""

    @pytest.mark.parametrize("row", list(_LAYOUT_ROWS), ids=list(_LAYOUT_ROWS))
    def test_tabs_follow_the_declared_groups_with_equal_splits(self, tmp_path, row):
        started, expected = _LAYOUT_ROWS[row]
        ports = {**PORTS, "epoptis": EPOPTIS_PORT}
        plan = StartPlan(
            services=tuple(
                ServicePlan(
                    identity=identity,
                    action=PlanAction.START,
                    bootstrap_required=fact_for(identity).bootstrap_required,
                    detail="free",
                    port=ports[identity],
                )
                for identity in started
            ),
            verdict=CampaignVerdict.PROCEED,
            detail="d",
            preflight=passing_preflight(),
            env_map=ENV_MAP,
        )
        spawner = RecordingSpawner()
        apply(plan, runtime_for(tmp_path, spawner=spawner))
        launches = spawner.calls[0]
        argv = windows_terminal_argv(
            [Path(f"pane-{item.identity}.ps1") for item in launches],
            launches,
            shell="pwsh.exe",
            window="os-organism-test",
            label="DEV",
        )
        commands = _wt_commands(argv)
        assert commands == expected
        assert commands[-1] != ("focus-tab", None, None) or argv[-1] == "--previous"
        titles = [argv[i + 1] for i, item in enumerate(argv) if item == "--title"]
        assert all(title.startswith("DEV [") for title in titles)


_MARKER = f"{PANE_MARKER} running access in pwsh 4242"
_MARKER_ROWS = {
    # id: (raw log lines after the bootstrap notes, explanation, last service line)
    "no-marker-pane-never-ran": ((), "pane never ran its script", ""),
    "marker-only-service-silent": ((_MARKER,), "the pane ran", ""),
    "marker-and-output-ordinary-failure": ((_MARKER, "Traceback: boom"), None, "Traceback: boom"),
}


class TestPaneMarker:
    """Failure mechanism: the pane's own marker read as service output would
    hide a silent service behind "an ordinary startup failure" and become the
    `last output:` line; read as nothing, every silent service would be
    misreported as a pane that never ran."""

    @pytest.mark.parametrize("row", list(_MARKER_ROWS), ids=list(_MARKER_ROWS))
    def test_the_marker_tells_a_missing_pane_from_a_silent_service(self, tmp_path, row):
        lines, phrase, last = _MARKER_ROWS[row]
        capture = CaptureStore(tmp_path)
        path = capture.begin("access")
        capture.note("access", "spawn: pane started; output tees to <log>")
        with path.open("a", encoding="utf-8") as stream:
            stream.writelines(line + "\n" for line in lines)
        detail = _explain_missing_pane(capture, fact_for("access"), "not satisfied within 15s")
        if phrase is None:
            assert detail == "not satisfied within 15s"
        else:
            assert phrase in detail
            assert ("App Execution Alias" in detail) is (row == "no-marker-pane-never-ran")
        assert _last_service_line(capture, fact_for("access")) == last
