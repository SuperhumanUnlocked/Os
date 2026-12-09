"""Evidence for `python -m os_organism.EC.bootstrap`.

Every case drives `main()` with injected `campaign` / `lifecycle` callables.
The productive composition observes ports and mutates processes; these tests
do not. `test_help_never_runs_a_campaign` proves help is not the start path.
"""

from __future__ import annotations

import io
import subprocess
import sys

import pytest

from os_organism.EC.bootstrap import __main__ as cli
from os_organism.EC.bootstrap import probes
from os_organism.EC.bootstrap.planning import CampaignCause, CampaignVerdict
from os_organism.EC.bootstrap.report import CampaignReport
from os_organism.EC.mainhost_lifecycle.models import LifecycleState, LifecycleVerb
from os_organism.EC.mainhost_lifecycle.operations import (
    ExitClass,
    OperationResult,
    ServiceOutcome,
)

pytestmark = pytest.mark.os_organism_proof("ec_mainhost_lifecycle.process_lifecycle_authority.wiring")

TERMINALS = [
    pytest.param(CampaignVerdict.READY, CampaignCause.NONE, cli.EXIT_READY, id="READY-0"),
    pytest.param(
        CampaignVerdict.DEGRADED_USABLE, CampaignCause.NONE,
        cli.EXIT_DEGRADED_USABLE, id="DEGRADED_USABLE-3",
    ),
    pytest.param(
        CampaignVerdict.FAILED, CampaignCause.STARTUP_FAILURE,
        cli.EXIT_FAILED, id="FAILED-startup-1",
    ),
    pytest.param(
        CampaignVerdict.FAILED, CampaignCause.CONFLICT, cli.EXIT_FAILED, id="FAILED-conflict-1",
    ),
    pytest.param(
        CampaignVerdict.FAILED, CampaignCause.PREFLIGHT_FAILED,
        cli.EXIT_FAILED, id="FAILED-preflight-1",
    ),
    pytest.param(
        CampaignVerdict.FAILED, CampaignCause.BLOCKED, cli.EXIT_FAILED, id="FAILED-blocked-1",
    ),
]


def report(verdict: CampaignVerdict, cause: CampaignCause = CampaignCause.NONE) -> CampaignReport:
    return CampaignReport(verdict=verdict, cause=cause, detail=f"synthetic {verdict.value}")


def operation(
    verb: str,
    scope=(),
    *,
    exit_class=ExitClass.SUCCESS,
    cause="",
    detail="",
    services=(),
) -> OperationResult:
    requested = tuple(scope) if scope else ("access",)
    return OperationResult(
        verb=LifecycleVerb(verb.upper()),
        scope=requested,
        exit_class=exit_class,
        cause=cause,
        detail=detail or f"synthetic {verb}",
        services=services,
    )


def run(*args: str, campaign=None, lifecycle=None, open_ui=None, opened=None):
    """Drive main() with captured streams and every side effect injected.

    `open_ui` is always stubbed. status/stop/restart default to a fake
    lifecycle so they cannot touch the live stack. start still uses the
    injected campaign seam.
    """
    out, err = io.StringIO(), io.StringIO()
    calls: list[int] = []
    opened = [] if opened is None else opened
    seen: list[tuple] = []

    def default_campaign() -> CampaignReport:
        calls.append(1)
        return report(CampaignVerdict.READY)

    def default_lifecycle(verb, scope=(), progress=None):
        calls.append(1)
        seen.append((verb, tuple(scope)))
        return operation(verb, scope)

    def default_open_ui() -> str:
        opened.append(1)
        return ""

    verb = args[0] if args else ""
    if lifecycle is None and campaign is None and verb in ("status", "stop", "restart"):
        lifecycle = default_lifecycle

    code = cli.main(
        list(args), stdout=out, stderr=err,
        campaign=campaign or default_campaign,
        lifecycle=lifecycle,
        open_ui=open_ui or default_open_ui,
    )
    return code, out.getvalue(), err.getvalue(), len(calls)


# --------------------------------------------------------------------------- #
# F1 -- exit-code mapping
# --------------------------------------------------------------------------- #

class TestExitCodeMapping:
    @pytest.mark.parametrize("verdict,cause,expected", TERMINALS)
    def test_every_terminal_maps_to_its_ruled_code(self, verdict, cause, expected):
        code, _, _, _ = run("start", campaign=lambda: report(verdict, cause))
        assert code == expected

    @pytest.mark.tier_b
    def test_usage_code_is_the_wrappers_entry_code(self):
        """One meaning, one code (F1): AC6(a) failure and usage failure agree."""
        assert cli.EXIT_USAGE == 2

    @pytest.mark.tier_b
    def test_the_entry_holds_no_verdict_mapping_of_its_own(self):
        """The CI-2 fix, pinned: two places must not answer one question."""
        source = open(cli.__file__, encoding="utf-8").read()
        assert "_EXIT_BY_VERDICT" not in source
        assert "exit_code_for" not in source
        assert "result.exit_code" in source



# --------------------------------------------------------------------------- #
# M1 -- help and the public verb set
# --------------------------------------------------------------------------- #

class TestHelpVerb:
    @pytest.mark.tier_b
    def test_help_prints_usage_to_stdout_and_exits_zero(self):
        code, out, err, _ = run("--help")
        assert code == 0
        assert "usage:" in out
        assert err == ""

    @pytest.mark.tier_b
    def test_help_stdout_is_the_only_stream_used(self):
        _, out, err, _ = run("--help")
        assert out.strip() != ""
        assert err == ""

    def test_help_never_runs_a_campaign(self):
        """Proven against the *productive* composition, not a stub.

        If `--help` ever fell through to `start`, this case would observe real
        ports and try to spawn panes. It passes because dispatch returns first.
        """
        out = io.StringIO()
        assert cli.main(["--help"], stdout=out, stderr=io.StringIO()) == 0
        assert "usage:" in out.getvalue()

    @pytest.mark.tier_b
    def test_help_documents_every_ruled_exit_code(self):
        _, out, _, _ = run("--help")
        for code in ("0", "1", "2", "3"):
            assert code in out
        for terminal in ("SUCCESS", "DEGRADED", "FAILED", "USAGE"):
            assert terminal in out
        for verb in ("start", "status", "stop", "restart"):
            assert verb in out


class TestStartVerb:
    def test_start_runs_exactly_one_campaign(self):
        _, _, _, calls = run("start")
        assert calls == 1

    @pytest.mark.tier_b
    def test_start_prints_the_final_report_to_stdout(self):
        """M2: the operation report surfaces on the console, not only in the log."""
        code, out, err, _ = run("start", campaign=lambda: report(CampaignVerdict.READY))
        assert code == 0
        assert "Gepetto Workbench" in out
        assert "START" in out
        assert "SUCCESS" in out
        assert err == ""

    def test_a_failed_campaign_still_reports_before_exiting(self):
        code, out, _, _ = run(
            "start",
            campaign=lambda: report(CampaignVerdict.FAILED, CampaignCause.CONFLICT),
        )
        assert code == 1
        assert "FAILED" in out
        assert "CONFLICT" in out
        assert "synthetic FAILED" in out

    @pytest.mark.parametrize(
        ("verb", "extra", "release"),
        [
            pytest.param("start", [], False, id="start-plain"),
            pytest.param("restart", ["--service", "router", "--release"], True, id="restart-service-first"),
        ],
    )
    def test_release_reaches_the_start_campaign(self, monkeypatch, verb, extra, release):
        """RESTART composes START under its guard, so both carry the flag; the
        operations double stands in for the real stop RESTART would run."""
        seen: list[bool] = []

        def campaign(progress=None, *, facts=None, lock=None, release=False):
            seen.append(release)
            return report(CampaignVerdict.READY)

        class Operations:
            def __init__(self, start_campaign):
                self.start_campaign = start_campaign

            def run(self, name, requested, progress=None):
                self.start_campaign(progress, facts=None, lock=None)
                return operation(name, requested)

        monkeypatch.setattr(cli, "MainHostOperations", Operations)
        code, _, err, _ = run(verb, *extra, campaign=campaign)
        assert code == 0, err
        assert seen == [release]

    def test_run_campaign_hands_release_to_the_runtime(self, monkeypatch):
        """The productive path: `--release` ends in the persistence argv."""
        handed: list[bool] = []

        class _Stop(Exception):
            pass

        def runtime(**kwargs):
            handed.append(kwargs["release"])
            raise _Stop

        monkeypatch.setattr(cli.probes, "load_config_safely", lambda: (None, "boom"))
        monkeypatch.setattr(
            cli.probes, "observe_environment",
            lambda _config: type("Env", (), {"interpreter_path": "py", "bundle_root": ""})(),
        )
        monkeypatch.setattr(cli.probes, "collect_persistence_dry_run", lambda: None)
        monkeypatch.setattr(cli.probes, "spark_warning", lambda: None)
        monkeypatch.setattr(
            cli, "run_preflight", lambda **_k: type("Pre", (), {"context": {}})(),
        )
        monkeypatch.setattr(cli, "plan", lambda **_k: None)
        monkeypatch.setattr(cli, "default_runtime", runtime)
        for release in (False, True):
            with pytest.raises(_Stop):
                cli.run_campaign(release=release)
        assert handed == [False, True]


@pytest.mark.tier_b
class TestBrowserDispatch:
    @pytest.mark.parametrize(("exit_class", "opened_expected"), [
        pytest.param(ExitClass.SUCCESS, [1], id="success"),
        pytest.param(ExitClass.DEGRADED, [1], id="degraded"),
        pytest.param(ExitClass.FAILED, [], id="failed"),
    ])
    def test_an_operation_start_opens_the_ui_unless_it_failed(self, exit_class, opened_expected):
        """Zero new processes still opens: a converged stack is a success."""
        opened: list[int] = []
        already = (
            ServiceOutcome(
                service_id="caddy", state=LifecycleState.READY, started_here=False,
            ),
        ) if exit_class is not ExitClass.FAILED else ()
        run(
            "start",
            lifecycle=lambda name, scope=(), progress=None: operation(
                name, scope, exit_class=exit_class, services=already
            ),
            opened=opened,
        )
        assert opened == opened_expected

    @pytest.mark.parametrize("verb", ["status", "stop", "restart"])
    def test_status_stop_restart_do_not_open_the_ui(self, verb):
        opened: list[int] = []
        run(verb, opened=opened)
        assert opened == []


class TestLifecycleVerbs:
    @pytest.mark.parametrize("verb", ["status", "stop", "restart"])
    def test_each_lifecycle_verb_is_dispatched(self, verb):
        seen: list[tuple] = []

        def lifecycle(name, scope=(), progress=None):
            seen.append((name, tuple(scope)))
            return operation(name, scope)

        code, out, err, _ = run(verb, lifecycle=lifecycle)
        assert code == 0
        assert seen == [(verb, ())]
        assert verb.upper() in out
        assert err == ""

    def test_service_flag_is_forwarded_and_not_redecided(self):
        seen: list[tuple] = []

        def lifecycle(name, scope=(), progress=None):
            seen.append((name, tuple(scope)))
            return operation(name, scope)

        code, _, err, _ = run("status", "--service", "router", lifecycle=lifecycle)
        assert code == 0
        assert seen == [("status", ("router",))]
        assert err == ""

    def test_unknown_service_id_uses_operation_usage_code(self):
        def lifecycle(name, scope=(), progress=None):
            return operation(
                name, scope, exit_class=ExitClass.USAGE, cause="USAGE", detail="unknown"
            )

        code, out, err, _ = run("stop", "--service", "heavy", lifecycle=lifecycle)
        assert code == cli.EXIT_USAGE
        assert "unknown" in out
        assert err == ""


class TestUsageErrors:
    # One row per usage error: argv and the text stderr must carry. Every row:
    # code 2, nothing on stdout, no campaign run.
    @pytest.mark.tier_b
    @pytest.mark.parametrize(("args", "text"), [
        pytest.param(["bogus"], "unknown verb 'bogus'", id="unknown-verb"),
        pytest.param([], "no verb given", id="missing-verb"),
        pytest.param(["start", "--help"], "usage:", id="verb-then-help"),
        pytest.param(["start", "now"], "usage:", id="verb-with-extra"),
        pytest.param(["stop", "--force"], "no --force", id="force"),
        pytest.param(["status", "--service"], "--service requires a service identity", id="service-without-identity"),
        pytest.param(["-h"], "usage:", id="argparse-habit"),
        pytest.param(["START"], "usage:", id="verb-case"),
    ])
    def test_a_usage_error_exits_two_on_stderr_only(self, args, text):
        code, out, err, calls = run(*args)
        assert code == cli.EXIT_USAGE
        assert text in err
        assert out == "", f"{args} wrote to stdout: {out!r}"
        assert calls == 0

    @pytest.mark.parametrize(
        "args",
        [
            pytest.param(["stop", "--release"], id="stop"),
            pytest.param(["status", "--release"], id="status"),
            pytest.param(["start", "--release", "--release"], id="twice"),
            pytest.param(["--help", "--release"], id="help"),
        ],
    )
    def test_release_belongs_to_start_and_restart_only(self, args):
        code, out, err, calls = run(*args)
        assert code == cli.EXIT_USAGE
        assert out == ""
        assert calls == 0
        assert "usage:" in err

# --------------------------------------------------------------------------- #
# lane-provision is forwarded, not a lifecycle verb
# --------------------------------------------------------------------------- #

_DRY_RUN = ("lane-provision", "--machine-config", "X", "--dry-run")


class TestLaneProvisionForwarder:
    # One row per dispatch: argv, the child's exit, and whether the child (not
    # the lifecycle) runs. The child is the persistence CLI, started at the
    # package's subprocess seam; its code comes back unchanged.
    @pytest.mark.parametrize(("args", "child_exit", "forwarded"), [
        pytest.param(_DRY_RUN, 0, True, id="child-0"),
        pytest.param(_DRY_RUN, 1, True, id="child-1"),
        pytest.param(_DRY_RUN, 2, True, id="child-2"),
        pytest.param(("status",), None, False, id="status-reaches-the-verb-parser"),
    ])
    def test_lane_provision_runs_only_the_child(self, monkeypatch, args, child_exit, forwarded):
        children: list[tuple] = []
        steps: list[str] = []

        def child(argv, **kwargs):
            children.append((list(argv), kwargs.get("cwd")))
            return subprocess.CompletedProcess(argv, child_exit)

        def lifecycle(verb, scope=(), progress=None):
            steps.append(verb)
            return operation(verb, scope)

        def campaign():
            steps.append("campaign")
            return report(CampaignVerdict.READY)

        monkeypatch.setattr(cli.subprocess, "run", child)
        code, _, _, _ = run(*args, lifecycle=lifecycle, campaign=campaign)
        if forwarded:
            assert children == [([sys.executable, "-m", "os_organism.persistence", *args],
                                 probes._code_root())]
            assert code == child_exit
            assert steps == []
        else:
            assert children == []
            assert steps == ["status"]


# --------------------------------------------------------------------------- #
# M2 / D2 -- what the entry must never do
# --------------------------------------------------------------------------- #

class TestEntryDiscipline:
    def test_the_entry_never_prompts(self):
        """No Read-Host and no input(): nobody may be watching this process."""
        source = (cli.__file__ and open(cli.__file__, encoding="utf-8").read()) or ""
        assert "input(" not in source
        assert "Read-Host" not in source

    @pytest.mark.tier_b
    def test_main_returns_a_code_and_does_not_exit(self):
        """`sys.exit` belongs to the `__main__` guard, not to dispatch.

        A `main()` that exits cannot be tested and cannot be composed.
        """
        assert isinstance(cli.main(["--help"], stdout=io.StringIO()), int)

    @pytest.mark.tier_b
    def test_the_entry_adds_no_service_knowledge(self):
        """Cap-B: the CLI transports verdicts, it does not form them.

        A service name appearing here would mean the entry had started making a
        decision that `facts.py` owns.
        """
        source = open(cli.__file__, encoding="utf-8").read()
        for service in ("workerbee", "caddy", "uvicorn", "8080"):
            assert service not in source, f"the entry knows about {service!r}"

    @pytest.mark.tier_b
    def test_the_entry_does_not_reimplement_lifecycle(self):
        source = open(cli.__file__, encoding="utf-8").read()
        assert "MainHostOperations" in source
        assert "result.exit_code" in source
        assert "stop_leaf" not in source
        assert "decide_mutation" not in source
        assert "resolve_scope" not in source
