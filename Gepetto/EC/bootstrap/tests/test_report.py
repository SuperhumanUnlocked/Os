# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Final Report Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Report"
# FilePath: "Gepetto/EC/bootstrap/tests/test_report.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the final report (amended L4): rendering for every terminal
#   incl. DEGRADED_USABLE and partial FAILED, the classified-cause invariant,
#   the living-services block a failed campaign must print, and the D2
#   authority-vacuum statement.
# DocID: "ec-bootstrap-test-report-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Report"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.bootstrap.capture import TransitionRecord
from Gepetto.EC.bootstrap.planning import CampaignCause, CampaignVerdict
from Gepetto.EC.bootstrap.report import (
    AUTHORITY_VACUUM,
    STOP_HINT,
    CampaignReport,
    LivingService,
    living_from,
    render,
)

RUNNING = frozenset({"READY", "ALREADY_RUNNING"})
STARTED = frozenset({"READY"})


def record(identity, outcome, **overrides):
    payload = {
        "identity": identity,
        "display_name": identity.title(),
        "outcome": outcome,
        "detail": f"{identity} {outcome.lower()}",
    }
    payload.update(overrides)
    return TransitionRecord(**payload)


def report(verdict, cause=CampaignCause.NONE, **overrides):
    payload = {"verdict": verdict, "cause": cause, "detail": "detail line"}
    payload.update(overrides)
    return CampaignReport(**payload)


class TestClassifiedCauseInvariant:
    def test_failed_requires_a_cause(self):
        with pytest.raises(ValueError, match="classified cause"):
            report(CampaignVerdict.FAILED)

    @pytest.mark.parametrize(
        "verdict", [CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE]
    )
    def test_a_success_may_not_carry_a_cause(self, verdict):
        with pytest.raises(ValueError, match="classified cause"):
            report(verdict, CampaignCause.CONFLICT)

    def test_proceed_can_never_be_reported_as_an_outcome(self):
        # L4: PROCEED is an internal planner decision, never a campaign outcome.
        with pytest.raises(ValueError, match="not a campaign outcome"):
            report(CampaignVerdict.PROCEED)


class TestExitCode:
    def test_ready_exits_zero(self):
        assert report(CampaignVerdict.READY).exit_code == 0

    def test_degraded_usable_exits_three(self):
        # AC9: a degraded-but-usable system is still a success -- failing here
        # would recreate the behaviour the monitor abort was removed for -- but
        # it is not READY, and the ruled CLI contract gives it its own code so an
        # operator can tell the two apart without parsing the report.
        assert report(CampaignVerdict.DEGRADED_USABLE).exit_code == 3

    def test_degraded_usable_is_not_a_failure(self):
        assert report(CampaignVerdict.DEGRADED_USABLE).exit_code != (
            report(CampaignVerdict.FAILED, CampaignCause.BLOCKED).exit_code
        )

    def test_failed_exits_one(self):
        assert report(CampaignVerdict.FAILED, CampaignCause.BLOCKED).exit_code == 1

    def test_every_terminal_verdict_has_a_code(self):
        """No terminal may fall through to somebody's default."""
        terminals = {v for v in CampaignVerdict if v is not CampaignVerdict.PROCEED}
        for verdict in terminals:
            cause = CampaignCause.BLOCKED if verdict is CampaignVerdict.FAILED else CampaignCause.NONE
            assert report(verdict, cause).exit_code in (0, 1, 3)

    def test_two_is_never_a_campaign_answer(self):
        """`2` means the entry could not be used, which a report disproves."""
        terminals = {v for v in CampaignVerdict if v is not CampaignVerdict.PROCEED}
        for verdict in terminals:
            cause = CampaignCause.BLOCKED if verdict is CampaignVerdict.FAILED else CampaignCause.NONE
            assert report(verdict, cause).exit_code != 2


class TestRendering:
    def test_ready_headline(self):
        assert "READY" in render(report(CampaignVerdict.READY))

    def test_degraded_usable_headline(self):
        text = render(report(CampaignVerdict.DEGRADED_USABLE))
        assert "DEGRADED_USABLE" in text

    def test_failed_headline_carries_the_cause(self):
        text = render(report(CampaignVerdict.FAILED, CampaignCause.CONFLICT))
        assert "FAILED(cause=CONFLICT)" in text

    @pytest.mark.parametrize(
        "cause",
        [
            CampaignCause.CONFLICT,
            CampaignCause.BLOCKED,
            CampaignCause.STARTUP_FAILURE,
            CampaignCause.PREFLIGHT_FAILED,
        ],
    )
    def test_every_failure_cause_reaches_the_headline(self, cause):
        assert cause.value in render(report(CampaignVerdict.FAILED, cause))

    def test_every_terminal_states_the_authority_vacuum(self):
        # D2: stated in every report so no later AP quietly grows a monitor.
        for verdict, cause in (
            (CampaignVerdict.READY, CampaignCause.NONE),
            (CampaignVerdict.DEGRADED_USABLE, CampaignCause.NONE),
            (CampaignVerdict.FAILED, CampaignCause.BLOCKED),
        ):
            assert AUTHORITY_VACUUM in render(report(verdict, cause))

    def test_the_vacuum_statement_names_window_close_as_operator_destruction(self):
        assert "not a recorded lifecycle transition" in AUTHORITY_VACUUM
        assert "not supervised" in AUTHORITY_VACUUM

    def test_per_service_outcomes_are_listed_with_causes_and_logs(self):
        text = render(
            report(
                CampaignVerdict.FAILED,
                CampaignCause.STARTUP_FAILURE,
                transitions=(
                    record(
                        "access",
                        "STARTUP_FAILURE",
                        cause="STARTUP_FAILURE",
                        port=8100,
                        argv=("py", "-m", "pkg.access"),
                        log_path="D:/log/access.log",
                        output_tail=("OSError: bind refused",),
                    ),
                ),
            )
        )
        assert "[STARTUP_FAILURE] Access:8100" in text
        assert "py -m pkg.access" in text
        assert "D:/log/access.log" in text
        assert "OSError: bind refused" in text

    def test_an_observed_exit_code_is_printed_and_an_absent_one_is_not_faked(self):
        with_code = render(
            report(
                CampaignVerdict.FAILED,
                CampaignCause.STARTUP_FAILURE,
                transitions=(record("a", "STARTUP_FAILURE", exit_code=9),),
            )
        )
        without = render(
            report(
                CampaignVerdict.FAILED,
                CampaignCause.STARTUP_FAILURE,
                transitions=(record("a", "STARTUP_FAILURE"),),
            )
        )
        assert "exit code: 9" in with_code
        assert "exit code" not in without

    def test_warnings_are_surfaced(self):
        text = render(report(CampaignVerdict.READY, warnings=("cleared a stale lock",)))
        assert "cleared a stale lock" in text

    def test_the_campaign_record_path_is_named(self):
        text = render(report(CampaignVerdict.READY, campaign_path="D:/log/campaign.json"))
        assert "D:/log/campaign.json" in text


class TestLivingServices:
    def test_a_failed_campaign_names_what_it_left_running(self):
        # D2's declared behaviour change: no teardown, so the report must say
        # what is still up and how to stop it.
        text = render(
            report(
                CampaignVerdict.FAILED,
                CampaignCause.STARTUP_FAILURE,
                transitions=(record("caddy", "STARTUP_FAILURE"),),
                living=(LivingService("access", "Access", 8100, True),),
            )
        )
        assert "Still running" in text
        assert "Access:8100" in text
        assert STOP_HINT in text
        assert "NOT torn down" in text

    def test_the_report_distinguishes_started_here_from_already_running(self):
        text = render(
            report(
                CampaignVerdict.READY,
                living=(
                    LivingService("access", "Access", 8100, True),
                    LivingService("router", "Router", 8000, False),
                ),
            )
        )
        assert "started here" in text
        assert "already running" in text

    def test_a_successful_campaign_does_not_print_the_teardown_warning(self):
        text = render(
            report(
                CampaignVerdict.READY,
                living=(LivingService("access", "Access", 8100, True),),
            )
        )
        assert "NOT torn down" not in text
        assert STOP_HINT in text

    def test_living_from_selects_only_running_outcomes(self):
        living = living_from(
            (
                record("access", "READY", port=8100),
                record("router", "ALREADY_RUNNING", port=8000),
                record("caddy", "STARTUP_FAILURE", port=8080),
                record("m2", "BLOCKED"),
            ),
            RUNNING,
            STARTED,
        )
        assert [item.identity for item in living] == ["access", "router"]

    def test_living_from_marks_only_this_campaigns_starts(self):
        living = living_from(
            (record("access", "READY"), record("router", "ALREADY_RUNNING")),
            RUNNING,
            STARTED,
        )
        assert living[0].started_by_this_campaign is True
        assert living[1].started_by_this_campaign is False

    def test_no_living_services_prints_no_block(self):
        assert "Still running" not in render(report(CampaignVerdict.READY))


class TestSerialisation:
    def test_the_payload_carries_the_terminal_and_the_vacuum_statement(self):
        payload = report(
            CampaignVerdict.FAILED,
            CampaignCause.CONFLICT,
            transitions=(record("access", "CONFLICT", cause="FOREIGN_OWNER"),),
            living=(LivingService("router", "Router", 8000, False),),
        ).to_dict()
        assert payload["verdict"] == "FAILED"
        assert payload["cause"] == "CONFLICT"
        assert payload["authority_vacuum"] == AUTHORITY_VACUUM
        assert payload["transitions"][0]["cause"] == "FOREIGN_OWNER"
        assert payload["living"][0]["started_by_this_campaign"] is False
