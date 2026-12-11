from __future__ import annotations

import ast
import dataclasses
import functools
import inspect
from pathlib import Path

import pytest

from os_organism.EC.bootstrap.facts import (
    INSTALLATION_KEY,
    CwdAnchor,
    EvidenceKind,
    LaunchKind,
    LaunchSpec,
    ServiceFact,
    StartupEvidence,
)
from os_organism.EC.bootstrap.observations import Installation
from os_organism.EC.mainhost_lifecycle.win_process import (
    _CTRL_BREAK_HELPER,
    BreakResult,
    BreakStatus,
    DiscoveryVerdict,
    ProcessIncarnation,
    ResourceProof,
    StopHooks,
    StopKind,
    TerminateResult,
    TerminateStatus,
    discover_leaf,
    discover_service_leaf,
    mutation_allowed,
    prove_incarnation,
    retire_pane,
    same_incarnation,
    send_ctrl_break,
    signature_matches,
    stop_leaf,
    stop_with_command,
    terminate_if_same,
)

pytestmark = pytest.mark.os_organism_proof("ec_bootstrap.start_decision_core.wiring")

PORT = 59999
SIG = "-m uvicorn disposable.app:app"

# BL-205 E-18/E-21: every synthetic chain below lives in the lane `C:\lane`:
# the launcher's real image is its venv interpreter, a known lane image.
INSTALLATION = Installation(kind="lane", anchor=r"C:\lane", code_root=r"C:\lane")
discover_leaf = functools.partial(discover_leaf, installation=INSTALLATION)
prove_incarnation = functools.partial(prove_incarnation, installation=INSTALLATION)
signature_matches = functools.partial(signature_matches, installation=INSTALLATION)
stop_leaf = functools.partial(stop_leaf, installation=INSTALLATION)
stop_with_command = functools.partial(stop_with_command, installation=INSTALLATION)
terminate_if_same = functools.partial(terminate_if_same, installation=INSTALLATION)


def _inc(
    pid: int,
    exe: str,
    cmdline: str,
    *,
    create: str = "100.0",
    parent: int = 0,
    complete: bool = True,
) -> ProcessIncarnation:
    return ProcessIncarnation(
        pid=pid,
        create_time=create,
        executable=exe,
        command_line=cmdline,
        name=Path(exe).name,
        parent_pid=parent,
        identity_complete=complete,
    )


LEAF = _inc(
    30,
    r"C:\Python\python.exe",
    r"C:\lane\.venv\Scripts\python.exe -m uvicorn disposable.app:app --port 59999",
    parent=20,
)
LAUNCHER = _inc(
    20,
    r"C:\lane\.venv\Scripts\python.exe",
    r"C:\lane\.venv\Scripts\python.exe -m uvicorn disposable.app:app --port 59999",
    parent=10,
)
PWSH = _inc(10, r"C:\Program Files\PowerShell\7\pwsh.exe", "pwsh -File pane.ps1", parent=5)
WT = _inc(5, r"C:\Program Files\WindowsApps\WindowsTerminal.exe", "WindowsTerminal.exe")
FOREIGN = _inc(90, r"C:\other\python.exe", r"C:\other\python.exe -m not.us", parent=10)


def _hooks(
    processes: dict[int, ProcessIncarnation],
    listeners: tuple[int, ...],
    *,
    children: dict[int, tuple[int, ...]] | None = None,
    live: set[int] | None = None,
    reuse: bool = True,
    break_status: BreakStatus = BreakStatus.SENT,
    terminate_fail: bool = False,
) -> StopHooks:
    child_map = children or {
        5: (10,),
        10: (20,),
        20: (30,),
        30: (),
    }
    live_pids = set(processes) if live is None else live

    def list_listeners(_port: int) -> tuple[int, ...]:
        return tuple(pid for pid in listeners if pid in live_pids)

    def read_snapshot(pid: int) -> ProcessIncarnation | None:
        if pid not in live_pids:
            return None
        return processes.get(pid)

    def children_of(pid: int) -> tuple[ProcessIncarnation, ...]:
        out = []
        for child_pid in child_map.get(pid, ()):
            if child_pid in live_pids and child_pid in processes:
                out.append(processes[child_pid])
        return tuple(out)

    def send_break(leaf: ProcessIncarnation) -> BreakResult:
        return BreakResult(break_status, f"fake-break {leaf.pid}")

    def terminate(leaf: ProcessIncarnation) -> TerminateResult:
        if terminate_fail:
            return TerminateResult(TerminateStatus.FAILED, "access denied", leaf)
        live_pids.discard(leaf.pid)
        return TerminateResult(TerminateStatus.TERMINATED, f"killed {leaf.pid}", leaf)

    def prove_reuse(port: int, _host: str) -> ResourceProof:
        still = bool(list_listeners(port))
        ok = reuse and not still
        return ResourceProof(port, ok, "reusable" if ok else "held")

    def is_live(pid: int) -> bool:
        return pid in live_pids

    return StopHooks(
        list_listeners=list_listeners,
        read_snapshot=read_snapshot,
        children=children_of,
        send_break=send_break,
        terminate=terminate,
        prove_reuse=prove_reuse,
        is_live=is_live,
        sleep=lambda _s: None,
    )


def _owned_tree() -> dict[int, ProcessIncarnation]:
    return {5: WT, 10: PWSH, 20: LAUNCHER, 30: LEAF}


class TestIdentity:
    def test_same_incarnation_requires_pid_create_time_and_exe(self):
        assert same_incarnation(LEAF, LEAF)
        assert not same_incarnation(LEAF, _inc(30, LEAF.executable, LEAF.command_line, create="99.0"))
        assert not same_incarnation(LEAF, _inc(31, LEAF.executable, LEAF.command_line))
        assert not same_incarnation(LEAF, _inc(30, LAUNCHER.executable, LEAF.command_line))

    def test_launcher_and_leaf_share_argv_but_not_exe(self):
        assert LEAF.command_line == LAUNCHER.command_line
        assert not same_incarnation(LEAF, LAUNCHER)
        discovery = discover_leaf(PORT, SIG, hooks=_hooks(_owned_tree(), (30,)))
        assert discovery.verdict is DiscoveryVerdict.EXPECTED
        assert discovery.leaf is not None
        assert discovery.leaf.pid == 30
        assert discovery.launcher is not None
        assert discovery.launcher.pid == 20
        assert discovery.pane is not None
        assert discovery.pane.pid == 10

    def test_listener_on_the_launcher_descends_to_the_leaf(self):
        hooks = _hooks(_owned_tree(), (20, 30), children={20: (30,), 30: (), 10: (20,), 5: (10,)})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.EXPECTED
        assert discovery.leaf is not None
        assert discovery.leaf.pid == 30

    def test_non_listener_with_the_same_argv_is_not_the_leaf(self):
        hooks = _hooks(_owned_tree(), (30,), children={20: (30,), 10: (20,), 5: (10,), 30: ()})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.leaf is not None
        assert discovery.leaf.pid == 30
        assert discovery.launcher is not None
        assert discovery.launcher.pid == 20


class TestRefusal:
    def test_foreign_listener_is_not_mutable(self):
        hooks = _hooks({90: FOREIGN, 10: PWSH}, (90,), children={10: (90,), 90: ()})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.FOREIGN
        assert not mutation_allowed(discovery)
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert not result.ok
        assert result.kind is StopKind.REFUSED
        assert result.force_result is None

    def test_unverified_incomplete_identity_is_not_mutable(self):
        incomplete = _inc(30, "", SIG, complete=False)
        processes = {30: incomplete}
        hooks = _hooks(processes, (30,), children={30: ()})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.UNVERIFIED
        assert not mutation_allowed(discovery)
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert result.kind is StopKind.REFUSED

    def test_indeterminate_mixed_listeners_refuse(self):
        processes = {30: LEAF, 20: LAUNCHER, 10: PWSH, 5: WT, 90: FOREIGN}
        hooks = _hooks(processes, (30, 90), children={10: (20, 90), 20: (30,), 5: (10,), 30: (), 90: ()})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.INDETERMINATE
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert result.kind is StopKind.REFUSED

    def test_missing_signature_is_indeterminate(self):
        discovery = discover_leaf(PORT, "", hooks=_hooks(_owned_tree(), (30,)))
        assert discovery.verdict is DiscoveryVerdict.INDETERMINATE

    def test_pid_reuse_refuses_terminate(self):
        reused = _inc(30, LEAF.executable, LEAF.command_line, create="999.0", parent=20)
        processes = {5: WT, 10: PWSH, 20: LAUNCHER, 30: reused}
        hooks = _hooks(processes, (30,))
        result = terminate_if_same(LEAF, owner_signature=SIG, ancestry=(LAUNCHER, PWSH, WT), hooks=hooks)
        assert result.status is TerminateStatus.REFUSED
        assert "reuse" in result.detail.lower() or "incarnation" in result.detail.lower()
        assert 30 in processes

    def test_identity_change_refuses_terminate(self):
        changed = _inc(30, r"C:\other\python.exe", LEAF.command_line, parent=20)
        processes = {5: WT, 10: PWSH, 20: LAUNCHER, 30: changed}
        hooks = _hooks(processes, (30,))
        result = terminate_if_same(LEAF, owner_signature=SIG, ancestry=(LAUNCHER, PWSH, WT), hooks=hooks)
        assert result.status is TerminateStatus.REFUSED
        assert 30 in processes

    def test_permission_failure_does_not_report_success(self):
        hooks = _hooks(_owned_tree(), (30,), terminate_fail=True, break_status=BreakStatus.FAILED)
        result = stop_leaf(PORT, SIG, graceful_timeout=0, force_timeout=0, hooks=hooks)
        assert not result.ok
        assert result.kind in {StopKind.FAILED, StopKind.REFUSED}

    def test_windows_terminal_is_never_a_terminate_target(self):
        hooks = _hooks(_owned_tree(), (5,), children={5: (10,)})
        result = terminate_if_same(WT, hooks=hooks)
        assert result.status is TerminateStatus.REFUSED
        retired, detail = retire_pane(WT, hooks=hooks)
        assert not retired
        assert "Windows Terminal" in detail

    def test_pwsh_listener_is_not_a_mutation_target(self):
        pwsh_listener = _inc(10, PWSH.executable, SIG, parent=5)
        processes = {5: WT, 10: pwsh_listener, 20: LAUNCHER, 30: LEAF}
        hooks = _hooks(processes, (10,), children={10: (20,), 20: (30,), 5: (10,), 30: ()})
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.leaf is not None
        assert discovery.leaf.pid == 10
        assert not mutation_allowed(discovery)


class TestResourceAndPane:
    def test_absent_without_reuse_is_not_success(self):
        hooks = _hooks({}, (), reuse=False, live=set())
        result = stop_leaf(PORT, SIG, resource_timeout=0, hooks=hooks)
        assert not result.ok
        assert result.kind is StopKind.FAILED
        assert result.resource is not None
        assert not result.resource.reusable

    def test_absent_with_reuse_is_convergent(self):
        hooks = _hooks({}, (), reuse=True, live=set())
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert result.ok
        assert result.kind is StopKind.ALREADY_ABSENT

    def test_reuse_gates_success_after_leaf_exit(self):
        hooks = _hooks(_owned_tree(), (30,), reuse=False, break_status=BreakStatus.FAILED)
        result = stop_leaf(
            PORT, SIG, graceful_timeout=0, force_timeout=0, resource_timeout=0, hooks=hooks
        )
        assert not result.ok
        assert result.kind is StopKind.FAILED
        assert result.resource is not None
        assert not result.resource.reusable

    def test_pane_retirement_requires_childless_pwsh(self):
        hooks = _hooks(_owned_tree(), (30,))
        retired, detail = retire_pane(PWSH, hooks=hooks)
        assert not retired
        assert "children" in detail

    def test_childless_pwsh_is_retired_after_leaf_absence(self):
        live = {5, 10}
        processes = _owned_tree()
        hooks = _hooks(processes, (), children={5: (10,), 10: ()}, live=live)
        retired, _detail = retire_pane(PWSH, hooks=hooks)
        assert retired
        assert 10 not in live

    def test_stop_retires_matching_pwsh_only_after_leaf_gone(self):
        live = {5, 10, 20, 30}
        processes = _owned_tree()
        child_map = {5: (10,), 10: (20,), 20: (30,), 30: ()}
        hooks = _hooks(
            processes,
            (30,),
            children=child_map,
            live=live,
            break_status=BreakStatus.SENT,
        )

        def send_break(leaf: ProcessIncarnation) -> BreakResult:
            live.discard(30)
            live.discard(20)
            child_map[10] = ()
            return BreakResult(BreakStatus.SENT, f"broke {leaf.pid}")

        hooks = StopHooks(
            list_listeners=hooks.list_listeners,
            read_snapshot=hooks.read_snapshot,
            children=hooks.children,
            send_break=send_break,
            terminate=hooks.terminate,
            prove_reuse=hooks.prove_reuse,
            is_live=hooks.is_live,
            sleep=lambda _s: None,
        )
        result = stop_leaf(PORT, SIG, graceful_timeout=0, hooks=hooks)
        assert result.ok
        assert result.kind is StopKind.GRACEFUL
        assert result.pane_retired
        assert 10 not in live
        assert 5 in live


class TestHelperShape:
    def test_helper_sends_ctrl_break_not_ctrl_c(self):
        tree = ast.parse(_CTRL_BREAK_HELPER)
        calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]
        names = {node.func.attr for node in calls}
        assert "AttachConsole" in names
        assert "GenerateConsoleCtrlEvent" in names
        assert "SetConsoleCtrlHandler" in names
        assigned = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "CTRL_BREAK_EVENT":
                        assigned.append(node)
        assert assigned
        helper = _CTRL_BREAK_HELPER
        assert "CTRL_C_EVENT" not in helper
        assert "CTRL_BREAK_EVENT" in helper

    @pytest.mark.tier_b
    def test_send_ctrl_break_is_a_subprocess_not_in_process(self):
        source = inspect.getsource(send_ctrl_break)
        assert "subprocess.run" in source
        assert "GenerateConsoleCtrlEvent" not in source
        assert "AttachConsole" not in source

    def test_module_does_not_use_forbidden_kill_paths(self):
        path = Path(__file__).resolve().parents[1] / "win_process.py"
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        called: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    called.add(node.func.attr)
                elif isinstance(node.func, ast.Name):
                    called.add(node.func.id)
        assert "taskkill" not in source.casefold()
        assert "os.kill" not in source
        # GenerateConsoleCtrlEvent exists only inside the helper string.
        module_fn_sources = "\n".join(
            inspect.getsource(getattr(fn, "func", fn))
            for fn in (send_ctrl_break, terminate_if_same, stop_leaf, discover_leaf)
        )
        assert "GenerateConsoleCtrlEvent" not in module_fn_sources
        assert "TerminateProcess" in called or "terminate_if_same" in source

    @pytest.mark.tier_b
    def test_controller_is_not_wired_to_productive_stop(self):
        from os_organism.EC.mainhost_lifecycle import controller

        source = Path(controller.__file__).read_text(encoding="utf-8")
        assert "win_process" not in source
        assert "GenerateConsoleCtrlEvent" not in source


class TestServiceFactDiscovery:
    def test_discover_service_leaf_uses_declared_port_and_signature(self):
        fact = ServiceFact(
            identity="probe",
            launch=LaunchSpec(
                kind=LaunchKind.PYTHON_MODULE,
                target="disposable.app",
                owner_signature="-m uvicorn disposable.app:app",
            ),
            cwd=CwdAnchor.REPO_ROOT,
            port="services.probe.port",
            startup_evidence=StartupEvidence(
                kind=EvidenceKind.URL,
                target="http://127.0.0.1:{services.probe.port}/health",
            ),
            bootstrap_required=False,
        )
        context = {"services": {"probe": {"port": PORT}}, INSTALLATION_KEY: INSTALLATION}
        discovery = discover_service_leaf(fact, context, hooks=_hooks(_owned_tree(), (30,)))
        assert discovery.port == PORT
        assert discovery.verdict is DiscoveryVerdict.EXPECTED
        assert discovery.owner_signature == SIG


class TestProveIncarnation:
    def test_gone_pid_is_not_the_captured_leaf(self):
        hooks = _hooks(_owned_tree(), (30,), live={5, 10, 20})
        assert prove_incarnation(LEAF, owner_signature=SIG, ancestry=(LAUNCHER,), hooks=hooks) is None


# --- BL-192 AP-8 WO-8-D: STOP through a declared stop command ---------------
#
# Failure mechanism: a kill without identity. With no listener nothing may
# ever be forced (M2); with a verified leaf the force is the fallback only
# after the identity recheck and only while that leaf still listens (M1);
# foreign evidence never reaches the command; absence counts as STOPPED only
# after an orderly exit (M3).

COMMAND = ("Invoke-Observer.ps1", "stop", str(PORT))

# On the command: "exit" = the leaf ends; "leave" = it closes its listener but
# stays alive; "reuse" = its pid now names another incarnation; None = no effect.
_COMMAND_ROWS = {
    # id: (listener pids, exit code, effect, ok, kind, command runs, terminations, pane retired)
    "no-listener-exit-4": ((), 4, None, True, StopKind.ALREADY_ABSENT, 1, 0, False),
    "no-listener-exit-0": ((), 0, None, True, StopKind.GRACEFUL, 1, 0, False),
    "no-listener-exit-5-never-forces": ((), 5, None, False, StopKind.FAILED, 1, 0, False),
    "no-listener-no-answer-never-forces": ((), None, None, False, StopKind.FAILED, 1, 0, False),
    "leaf-exit-0-ends": ((30,), 0, "exit", True, StopKind.GRACEFUL, 1, 0, True),
    "leaf-exit-0-lingers-is-forced": ((30,), 0, None, True, StopKind.FORCED, 1, 1, True),
    "leaf-exit-5-forced-is-not-stopped": ((30,), 5, None, False, StopKind.FAILED, 1, 1, True),
    "leaf-left-its-listener-is-not-forced": ((30,), 5, "leave", False, StopKind.FAILED, 1, 0, False),
    "leaf-pid-reused-is-not-forced": ((30,), 5, "reuse", False, StopKind.FAILED, 1, 0, False),
    "foreign-listener-never-runs-command": ((90,), 0, None, False, StopKind.REFUSED, 0, 0, False),
}


class TestStopCommand:
    @pytest.mark.parametrize("row", list(_COMMAND_ROWS), ids=list(_COMMAND_ROWS))
    def test_stop_command_is_the_graceful_step_and_force_needs_identity(self, row):
        listeners, code, effect, ok, kind, runs, kills, retired = _COMMAND_ROWS[row]
        processes = {**_owned_tree(), 90: FOREIGN}
        live = set(processes)
        listening = set(listeners)
        child_map = {5: (10,), 10: (20,), 20: (30,), 30: ()}
        base = _hooks(processes, (30, 90), children=child_map, live=live)
        commands: list[tuple[str, ...]] = []
        terminated: list[int] = []

        def run_command(argv, _timeout):
            commands.append(tuple(argv))
            if effect == "exit":
                live.difference_update({30, 20})
                child_map[10] = ()
            elif effect == "leave":
                listening.discard(30)
            elif effect == "reuse":
                processes[30] = _inc(30, LEAF.executable, LEAF.command_line, create="999.0", parent=20)
            return code, "fake stop command"

        def list_listeners(_port):
            return tuple(pid for pid in sorted(listening) if pid in live)

        def terminate(leaf):
            terminated.append(leaf.pid)
            live.difference_update({leaf.pid, 20})
            child_map[10] = ()
            return TerminateResult(TerminateStatus.TERMINATED, f"killed {leaf.pid}", leaf)

        def prove_reuse(port, _host):
            free = not list_listeners(port)
            return ResourceProof(port, free, "reusable" if free else "held")

        hooks = dataclasses.replace(
            base,
            list_listeners=list_listeners,
            terminate=terminate,
            prove_reuse=prove_reuse,
            run_command=run_command,
        )
        result = stop_with_command(
            PORT, SIG, COMMAND,
            settle_timeout=0, force_timeout=0, resource_timeout=0, hooks=hooks,
        )
        assert result.ok is ok
        assert result.kind is kind
        assert commands == [COMMAND] * runs
        # pid 10 is the pane, retired by the generic rule after the leaf is gone.
        assert [pid for pid in terminated if pid != 10] == [30] * kills
        assert result.pane_retired is retired
        assert 90 in live and 5 in live
        if runs:
            assert result.command_exit == code


@pytest.mark.parametrize("package", ["os_organism", "Gepetto"])
def test_signature_matches_a_module_of_either_package_layout(package):
    """D-24 (BL-205): stop and adoption accept a service a release of either layout started."""
    command = rf"C:\lane\.venv\Scripts\python.exe -m {package}.M2.service"
    leaf = _inc(31, r"C:\Python\python.exe", command, parent=20)
    launcher = _inc(20, r"C:\lane\.venv\Scripts\python.exe", command, parent=10)
    assert signature_matches(leaf, "-m os_organism.M2.service", (launcher,))
    assert not signature_matches(leaf, "-m os_organism.EC.workerbee.http_adapter", (launcher,))
    assert not signature_matches(leaf, "", (launcher,))


# --- BL-205 E-18/E-19: STOP ends only what this installation owns ------------
#
# Failure mechanism (WO-4-A): a look-alike `-m <module>` started from a foreign
# folder was rated EXPECTED and stop could end it. Ownership is proven on the
# port holder or its direct parent only, and re-proven on live facts (pid,
# start time, executable, parent incarnation) right before the mutation.

LOOK_ALIKE_LAUNCHER = _inc(
    20, r"C:\other\.venv\Scripts\python.exe",
    r"C:\other\.venv\Scripts\python.exe -m uvicorn disposable.app:app --port 59999", parent=10,
)
LOOK_ALIKE_LEAF = _inc(
    30, r"C:\Python\python.exe",
    r"C:\other\.venv\Scripts\python.exe -m uvicorn disposable.app:app --port 59999", parent=20,
)
# The module sits two links above the holder: never proof for the holder.
FAR_CARRIER = _inc(20, r"C:\Python\python.exe", r"C:\Python\python.exe shim.py", parent=10)
FAR_LEAF = _inc(30, r"C:\Python\python.exe", r"C:\Python\python.exe worker.py", parent=20)
FAR_TOP = _inc(10, r"C:\lane\.venv\Scripts\python.exe", rf"C:\lane\.venv\Scripts\python.exe {SIG}", parent=5)


class TestInstallationStop:
    @pytest.mark.parametrize(("processes", "why"), [
        ({5: WT, 10: PWSH, 20: LOOK_ALIKE_LAUNCHER, 30: LOOK_ALIKE_LEAF}, "not a known image"),
        ({5: WT, 10: FAR_TOP, 20: FAR_CARRIER, 30: FAR_LEAF}, "direct parent"),
    ], ids=["look-alike-from-a-foreign-folder", "carrier-not-in-the-holders-chain"])
    def test_stop_refuses_a_process_it_does_not_own(self, processes, why):
        hooks = _hooks(processes, (30,))
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.FOREIGN
        assert why in discovery.detail
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert result.kind is StopKind.REFUSED
        assert result.force_result is None
        assert hooks.is_live(30)

    def test_an_unprovable_image_is_unverified_and_refused(self):
        leaf = _inc(30, "", "python -m uvicorn disposable.app:app", parent=20)
        hooks = _hooks({5: WT, 10: PWSH, 20: _inc(20, "", "python", parent=10), 30: leaf}, (30,))
        assert discover_leaf(PORT, SIG, hooks=hooks).verdict is DiscoveryVerdict.UNVERIFIED
        assert stop_leaf(PORT, SIG, hooks=hooks).kind is StopKind.REFUSED

    @pytest.mark.parametrize("change", [
        "leaf-start-time", "leaf-executable", "leaf-reparented", "parent-reincarnated",
    ])
    def test_an_identity_change_between_decision_and_stop_refuses(self, change):
        leaf, launcher = LEAF, LAUNCHER
        if change == "leaf-start-time":
            leaf = dataclasses.replace(LEAF, create_time="999.0")
        elif change == "leaf-executable":
            leaf = dataclasses.replace(LEAF, executable=r"C:\other\python.exe")
        elif change == "leaf-reparented":
            leaf = dataclasses.replace(LEAF, parent_pid=10)
        else:
            launcher = dataclasses.replace(LAUNCHER, create_time="999.0")
        hooks = _hooks({5: WT, 10: PWSH, 20: launcher, 30: leaf}, (30,))
        assert prove_incarnation(LEAF, owner_signature=SIG, ancestry=(LAUNCHER, PWSH), hooks=hooks) is None
        result = terminate_if_same(LEAF, owner_signature=SIG, ancestry=(LAUNCHER, PWSH, WT), hooks=hooks)
        assert result.status is TerminateStatus.REFUSED
        assert hooks.is_live(30)

    def test_the_unchanged_owned_leaf_is_still_proven(self):
        hooks = _hooks(_owned_tree(), (30,))
        assert prove_incarnation(LEAF, owner_signature=SIG, ancestry=(LAUNCHER, PWSH), hooks=hooks) == LEAF


class TestRealExecutableStop:
    """BL-205 E-21 on the stop path: the real executable at a known place,
    the parent only with a proven relation; otherwise stop refuses."""

    @pytest.mark.parametrize("processes", [
        # argv0 names the lane interpreter, but no process really runs it.
        {5: WT, 10: PWSH,
         20: _inc(20, r"C:\other\python.exe", LAUNCHER.command_line, parent=10),
         30: _inc(30, r"C:\Python\python.exe", LEAF.command_line, parent=20)},
        # The "parent" pid names a process started after the holder: a reused pid.
        {5: WT, 10: PWSH, 20: dataclasses.replace(LAUNCHER, create_time="200.0"), 30: LEAF},
        # The interpreter lies in the lane, but not at its known place.
        {5: WT, 10: PWSH,
         20: _inc(20, r"C:\lane\tools\python.exe", LAUNCHER.command_line, parent=10),
         30: LEAF},
    ], ids=["argv0-inside-real-exe-outside", "parent-relation-broken", "not-a-known-place"])
    def test_stop_refuses_without_a_known_real_image_in_a_proven_chain(self, processes):
        hooks = _hooks(processes, (30,))
        discovery = discover_leaf(PORT, SIG, hooks=hooks)
        assert discovery.verdict is DiscoveryVerdict.FOREIGN
        result = stop_leaf(PORT, SIG, hooks=hooks)
        assert result.kind is StopKind.REFUSED
        assert result.force_result is None
        assert hooks.is_live(30)
