"""The campaign's one profile step, and the boundary that keeps it one step.

Two properties, and the second is the reason the step is a subprocess at all:

  ORDER    preflight → reconcile → ENV export → spawn. Each edge is a real
           constraint. The reconcile reads the Registry, so running it before
           the DB preflight would report a fault that is really the
           preflight's; and it must precede every spawn, because a service
           coming up against profiles the devices do not have is exactly the
           divergence the step exists to close.

  ISOLATION the campaign holds no `RegistryStore`, no binding and no deploy
           code (D5/R17). Asserted against the import graph rather than
           trusted: a process boundary is only a guarantee while nobody
           imports across it for convenience.

Order is measured from recorded calls on one shared list, not from three
separate spies. Separate spies prove each thing happened; one list is what
proves they happened in a sequence.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from os_organism.EC.bootstrap.campaign import (
    _reconcile_details,
    _reconcile_summary,
    apply,
    default_profile_reconcile,
)
from os_organism.EC.bootstrap.planning import CampaignCause
from os_organism.EC.bootstrap.report import CampaignVerdict, render
from os_organism.EC.bootstrap.tests.test_campaign import (
    RecordingSpawner,
    runtime_for,
    start_plan,
)

CAMPAIGN_SOURCE = Path(__file__).resolve().parents[1] / "campaign.py"


def _ordered_runtime(tmp_path, calls, *, persistence_code=0, reconcile_code=0,
                     reconcile_lines=("{}",)):
    """A runtime whose seams, ENV export and spawner all write to one log.

    One list rather than three spies: separate spies prove each thing happened,
    a shared list is what proves they happened in a sequence.
    """

    class _Watcher(RecordingSpawner):
        def spawn(self, launches):
            calls.append("spawn")
            return super().spawn(launches)

    class _RecordingEnviron(dict):
        def __setitem__(self, key, value):
            if "env-export" not in calls:
                calls.append("env-export")
            super().__setitem__(key, value)

    spawner = _Watcher()
    runtime = runtime_for(tmp_path, spawner=spawner, environ=_RecordingEnviron())

    def persistence():
        calls.append("preflight")
        return persistence_code, ("db line",)

    def reconcile():
        calls.append("reconcile")
        return reconcile_code, tuple(reconcile_lines)

    runtime.persistence = persistence
    runtime.profile_reconcile = reconcile
    return runtime, spawner


class _JsonDoc:
    """The reconcile CLI's `--json` document, as the campaign receives it."""

    @staticmethod
    def lines(status="DEGRADED", message="DEGRADED: internal_2=NOT_PRODUCTION_ROOT",
              clients=()):
        return tuple(json.dumps({
            "status": status,
            "message": message,
            "exit_code": 2,
            "clients": list(clients),
        }, indent=2).splitlines())


class TestOrdering:
    def test_the_reconcile_runs_between_the_preflight_and_the_spawns(self, tmp_path):
        calls: list[str] = []
        runtime, spawner = _ordered_runtime(tmp_path, calls)

        report = apply(start_plan(), runtime)

        assert report.verdict is not CampaignVerdict.FAILED
        assert calls.index("preflight") < calls.index("reconcile")
        assert calls.index("reconcile") < calls.index("env-export")
        assert calls.index("reconcile") < len(calls) - 1  # something spawned after

    def test_a_failed_preflight_never_reaches_the_reconcile(self, tmp_path):
        """Ordering is a constraint in both directions: the reconcile reads the
        Registry, so running it against databases that just failed their
        preflight would report a fault that is really the preflight's."""
        calls: list[str] = []
        runtime, _ = _ordered_runtime(tmp_path, calls, persistence_code=1)

        report = apply(start_plan(), runtime)

        assert report.cause is CampaignCause.PREFLIGHT_FAILED
        assert "reconcile" not in calls

    def test_the_step_announces_itself(self, tmp_path):
        """A boot that goes quiet for up to ten minutes is indistinguishable
        from one that hung."""
        marks: list[str] = []
        runtime, _ = _ordered_runtime(tmp_path, [])
        runtime.progress = lambda message, **_: marks.append(message)

        apply(start_plan(), runtime)
        assert "reconciling device profiles" in marks


class TestOutcomes:
    def test_exit_zero_continues_silently(self, tmp_path):
        runtime, spawner = _ordered_runtime(tmp_path, [], reconcile_code=0)
        report = apply(start_plan(), runtime)
        assert report.verdict is not CampaignVerdict.FAILED
        assert not [w for w in report.warnings if "profile reconcile" in w]

    def test_unknown_activation_blocks_spawn_even_alongside_offline(self, tmp_path):
        lines = _JsonDoc.lines(clients=[
            {"client_id": "internal_1", "status": "UNREACHABLE"},
            {"client_id": "internal_2", "status": "ACTIVATION_UNVERIFIED"},
        ])
        runtime, spawner = _ordered_runtime(tmp_path, [], reconcile_code=2, reconcile_lines=lines)
        assert apply(start_plan(), runtime).verdict is CampaignVerdict.FAILED
        assert not spawner.identities

    def test_exit_two_continues_and_warns(self, tmp_path):
        """R17: a device offline, or a host not provisioned yet, must not stop a
        MainHost from starting. It must also not pass unmentioned."""
        lines = _JsonDoc.lines(clients=[{
            "client_id": "internal_2",
            "status": "PROVISIONING_REQUIRED",
            "refusals": ["vllm-gptoss120b: port"],
            "detail": "awaiting per-host provisioning",
        }])
        runtime, spawner = _ordered_runtime(
            tmp_path, [], reconcile_code=2, reconcile_lines=lines,
        )

        report = apply(start_plan(), runtime)

        assert report.verdict is not CampaignVerdict.FAILED
        assert spawner.identities, "a degraded reconcile must not stop the spawns"
        joined = "\n".join(report.warnings)
        assert "profile reconcile DEGRADED" in joined
        assert "internal_2 PROVISIONING_REQUIRED" in joined
        # The per-client line carries the exact operator action.
        assert "vllm-gptoss120b: port" in joined

    def test_a_lane_boot_tolerates_the_d1_refusal_end_to_end(self, tmp_path, monkeypatch):
        """BL-168 AC2 / MUST 2: the campaign's real reconcile seam -- a real
        `python -m os_organism.EC.profiles reconcile --all --json` process from this
        dev checkout -- is refused by D1 before it reads anything, exits 2, and
        the boot carries on to its spawns with the refusal as a warning: the
        outcome a lane or rehearsal boot had before the gate moved first."""
        import sys

        # A scratch instance: the child resolves its state root here, never from
        # the ambient configuration, so its safety does not rest on D1 alone.
        state = tmp_path / "state"
        instance = tmp_path / "instance"
        instance.mkdir()
        (instance / "runtime.local.json").write_text(
            '{"paths": {"data_dir": "%s"}}' % state.as_posix(), encoding="utf-8")
        monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(instance))

        code, lines = default_profile_reconcile(sys.executable, timeout=120)()
        assert code == 2, lines
        assert "NOT_PRODUCTION_ROOT" in "\n".join(lines)
        assert not state.exists(), "the refused reconcile created state"

        runtime, spawner = _ordered_runtime(
            tmp_path, [], reconcile_code=code, reconcile_lines=lines,
        )
        report = apply(start_plan(), runtime)

        assert report.verdict is not CampaignVerdict.FAILED
        assert spawner.identities, "the D1 refusal must not stop the spawns"
        assert "NOT_PRODUCTION_ROOT" in "\n".join(report.warnings)

    @pytest.mark.parametrize("code", [3, -1])
    def test_a_refusal_or_an_unrunnable_step_fails_the_campaign(self, tmp_path, code):
        """3 is "the desired state cannot be produced"; -1 is "the step could
        not be run or did not answer". A timeout is FAILED and not degraded on
        purpose: a step that never answered is not evidence that the devices
        are merely stale."""
        runtime, spawner = _ordered_runtime(
            tmp_path, [], reconcile_code=code,
            reconcile_lines=_JsonDoc.lines(status="FAILED", message="FAILED: x=REFUSED"),
        )

        report = apply(start_plan(), runtime)

        assert report.verdict is CampaignVerdict.FAILED
        assert report.cause is CampaignCause.PROFILE_RECONCILE_FAILED
        assert f"exit {code}" in report.detail
        assert not spawner.identities, "a failed reconcile must spawn nothing"

    def test_a_failed_reconcile_reports_every_service_as_not_started(self, tmp_path):
        runtime, _ = _ordered_runtime(tmp_path, [], reconcile_code=3)
        report = apply(start_plan(), runtime)
        assert len(report.transitions) == len(start_plan().services)
        assert all("profile reconcile failed" in t.detail for t in report.transitions)

    def test_the_failure_is_distinguishable_from_a_preflight_failure(self, tmp_path):
        """Same verdict, different thing to go and fix -- so the cause must
        differ, not just the wording."""
        failed = apply(
            start_plan(), _ordered_runtime(tmp_path / "a", [], reconcile_code=3)[0],
        )
        preflight = apply(
            start_plan(), _ordered_runtime(tmp_path / "b", [], persistence_code=1)[0],
        )
        assert failed.cause is not preflight.cause


@pytest.mark.tier_b
class TestRendering:
    def test_the_warning_block_reaches_the_operator(self, tmp_path):
        lines = _JsonDoc.lines(clients=[{
            "client_id": "internal_2",
            "status": "NOT_PRODUCTION_ROOT",
            "refusals": [],
            "detail": "not a production root",
        }])
        runtime, _ = _ordered_runtime(
            tmp_path, [], reconcile_code=2, reconcile_lines=lines,
        )
        report = apply(start_plan(), runtime)
        text = render(report)
        assert "profile reconcile DEGRADED" in text
        assert "internal_2 NOT_PRODUCTION_ROOT" in text


@pytest.mark.tier_b
class TestSummaryParsing:
    """M4: the campaign reads the document for a sentence, never for a decision.

    The exit code is the contract. A JSON shape that moved is not worth failing
    a startup over, so every one of these degrades to something readable rather
    than raising.
    """

    # (reconcile output, its summary, its client details); None = not checked.
    # The status prefix is stripped: every caller already states the class it
    # reports, and `profile reconcile DEGRADED: DEGRADED: ...` reads as two verdicts.
    @pytest.mark.parametrize(("lines", "summary", "details"), [
        pytest.param(_JsonDoc.lines(message="DEGRADED: internal_2=UNREACHABLE"), "internal_2=UNREACHABLE", None,
                     id="aggregate-message"),
        pytest.param(_JsonDoc.lines(message="internal_2 offline since 09:14"), "internal_2 offline since 09:14", None,
                     id="message-without-status"),
        pytest.param(tuple(json.dumps({"status": "DEGRADED"}).splitlines()), "DEGRADED", (),
                     id="no-message-no-clients"),
        pytest.param(("{", '"status": "DEGRADED"'), '"status": "DEGRADED"', (), id="truncated-document"),
        pytest.param(("[1, 2, 3]",), "[1, 2, 3]", None, id="valid-json-wrong-shape"),
        pytest.param((), "", (), id="no-output"),
        # A deploy attempt prints its progress before the document on the same
        # stdout (BL-205 M1.2: the summary read only `}`).
        pytest.param(("deploy profiles e3b0c44298fc -> m@t.invalid (client external_9)",
                      "+ scp -o BatchMode=yes profiles.tar.gz m@t.invalid:profiles.tar.gz",
                      *json.dumps({"status": "DEGRADED", "message": "DEGRADED: external_9=UNREACHABLE",
                                   "clients": [{"client_id": "external_9", "status": "UNREACHABLE",
                                                "detail": "scp failed (exit 255)"}]}, indent=2).splitlines()),
                     "external_9=UNREACHABLE", ("external_9 UNREACHABLE: scp failed (exit 255)",),
                     id="progress-lines-before-the-document"),
        pytest.param(tuple(json.dumps({
            "clients": [{"client_id": "a", "status": "UNCHANGED"}, {"nonsense": 1}],
        }).splitlines()), None, ("a UNCHANGED",), id="client-missing-a-field"),
    ])
    def test_the_document_degrades_to_something_readable(self, lines, summary, details):
        if summary is not None:
            assert _reconcile_summary(lines) == summary
        if details is not None:
            assert _reconcile_details(lines) == details


@pytest.mark.os_organism_proof("ec_profiles.desired_release_convergence.wiring.bootstrap")
class TestIsolation:
    """D5/R17: the campaign imports no Registry, binding or deploy code."""

    FORBIDDEN = (
        "os_organism.EC.registry",
        "os_organism.EC.device_agents",
        "os_organism.EC.profiles",
        "os_organism.persistence",
    )

    def _imports(self) -> set[str]:
        tree = ast.parse(CAMPAIGN_SOURCE.read_text(encoding="utf-8"))
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module)
        return found

    @pytest.mark.parametrize("forbidden", FORBIDDEN)
    def test_campaign_does_not_import_it(self, forbidden):
        offenders = [name for name in self._imports() if name.startswith(forbidden)]
        assert offenders == [], (
            f"campaign.py imports {offenders}; the startup reconcile is an "
            "out-of-process step precisely so the campaign holds none of this "
            "code. A process boundary is only a guarantee while nobody imports "
            "across it for convenience."
        )

    def test_the_scan_would_catch_an_import(self, tmp_path):
        """Without this the guard passes whether or not the parser works."""
        planted = tmp_path / "victim.py"
        planted.write_text(
            "from os_organism.EC.registry.store import RegistryStore\n", encoding="utf-8"
        )
        tree = ast.parse(planted.read_text(encoding="utf-8"))
        modules = {
            node.module for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        assert any(m.startswith("os_organism.EC.registry") for m in modules)

    def test_the_reconcile_argv_names_the_module_not_an_import(self):
        """The seam builder is where the boundary is actually kept: a module
        name in an argv list, never a symbol in this file's namespace."""
        run = default_profile_reconcile(r"C:\python.exe")
        assert callable(run)
        source = CAMPAIGN_SOURCE.read_text(encoding="utf-8")
        assert '"-m", "os_organism.EC.profiles", "reconcile", "--all", "--json"' in source

    def test_the_exit_codes_match_the_cli_they_describe(self):
        """`campaign.py` copies two integers rather than importing them, to keep
        the boundary above. Copies drift; this reads both and refuses."""
        from os_organism.EC.bootstrap import campaign as campaign_module
        from os_organism.EC.profiles import __main__ as profiles_cli

        assert campaign_module.EXIT_RECONCILE_OK == profiles_cli.EXIT_OK
        assert campaign_module.EXIT_RECONCILE_DEGRADED == profiles_cli.EXIT_DEGRADED
