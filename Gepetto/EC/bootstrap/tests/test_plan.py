# ---
# Header_Standard: "V1.4"
# Title: "Bootstrap Start Plan Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap.Tests.Plan"
# FilePath: "Gepetto/EC/bootstrap/tests/test_plan.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for pure plan generation (M4): port class to plan action for every
#   class, the L2 owner/evidence gates, convergence, evidence_requires gating,
#   depends_on to BLOCKED, required vs non-required outcomes, and the complete L4
#   campaign-verdict mapping. Purity is asserted, not assumed.
# DocID: "ec-bootstrap-test-plan-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Bootstrap.Plan"
# DependsOn:
#   - "pip:pytest"
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.bootstrap.facts import (
    SERVICE_FACTS,
    CwdAnchor,
    EvidenceKind,
    LaunchKind,
    LaunchSpec,
    ServiceFact,
    StartupEvidence,
)
from Gepetto.EC.bootstrap.observations import CampaignObservations
from Gepetto.EC.bootstrap.planning import (
    BlockReason,
    CampaignCause,
    CampaignVerdict,
    PlanAction,
    StartPlan,
    plan,
)
from Gepetto.EC.bootstrap.ports import PortClass
from Gepetto.EC.bootstrap.tests.support import (
    ACCESS_CMD,
    ACCESS_PORT,
    CADDY_CMD,
    CADDY_PORT,
    M2_CMD,
    M2_PORT,
    ROUTER_CMD,
    ROUTER_PORT,
    WORKERBEE_CMD,
    WORKERBEE_PORT,
    all_free_observations,
    all_running_observations,
    evidence,
    failing_preflight,
    free,
    listening,
    make_config,
    make_context,
    passing_preflight,
    proof,
    time_wait,
)

ALL_PORTS = (ACCESS_PORT, ROUTER_PORT, WORKERBEE_PORT, M2_PORT, CADDY_PORT)
CMD = {
    "access": ACCESS_CMD,
    "router": ROUTER_CMD,
    "workerbee": WORKERBEE_CMD,
    "m2": M2_CMD,
    "caddy": CADDY_CMD,
}
PORT = {
    "access": ACCESS_PORT,
    "router": ROUTER_PORT,
    "workerbee": WORKERBEE_PORT,
    "m2": M2_PORT,
    "caddy": CADDY_PORT,
}


def observations_with(**per_service) -> CampaignObservations:
    """Cold machine, then override named services with (observation, evidence)."""
    ports = {port: free(port) for port in ALL_PORTS}
    evidences: dict[str, object] = {}
    proofs: dict[int, object] = {}
    for name, spec in per_service.items():
        observation, ev, pr = spec
        if observation is not None:
            ports[PORT[name]] = observation
        if ev is not None:
            evidences[name] = ev
        if pr is not None:
            proofs[PORT[name]] = pr
    return CampaignObservations(ports=ports, evidence=evidences, port_proofs=proofs)


def running(name: str, *, healthy: bool = True):
    return (listening(PORT[name], CMD[name]), evidence(name, healthy), None)


def foreign(name: str):
    return (listening(PORT[name], r'"C:\other.exe" --serve'), None, None)


def waiting(name: str):
    return (time_wait(PORT[name]), None, None)


def unusable(name: str):
    return (time_wait(PORT[name]), None, proof(PORT[name], usable=False))


def reusable(name: str):
    return (time_wait(PORT[name]), None, proof(PORT[name], usable=True))


# ---------------------------------------------------------------------------
# Port class -> plan action, for every class (M3 x M4 joint)
# ---------------------------------------------------------------------------


class TestPortClassToAction:
    def test_free_port_plans_a_start(self):
        result = plan(preflight=passing_preflight(), observations=all_free_observations())
        assert all(item.action is PlanAction.START for item in result.services)
        assert result.verdict is CampaignVerdict.PROCEED

    def test_transient_candidate_plans_wait_port(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(m2=waiting("m2"))
        )
        entry = result.for_service("m2")
        assert entry.action is PlanAction.WAIT_PORT
        assert entry.port_class is PortClass.TRANSIENT_CANDIDATE

    def test_proven_reusable_candidate_plans_a_start(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(m2=reusable("m2"))
        )
        assert result.for_service("m2").action is PlanAction.START
        assert result.for_service("m2").port_class is PortClass.FREE

    def test_proven_unusable_candidate_is_blocked(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(m2=unusable("m2"))
        )
        entry = result.for_service("m2")
        assert entry.action is PlanAction.BLOCKED
        assert entry.reason is BlockReason.PORT_STILL_UNAVAILABLE

    def test_foreign_owner_is_conflict(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(m2=foreign("m2"))
        )
        entry = result.for_service("m2")
        assert entry.action is PlanAction.CONFLICT
        assert entry.reason is BlockReason.FOREIGN_OWNER

    def test_unobserved_port_is_blocked_not_started(self):
        observations = CampaignObservations(
            ports={port: free(port) for port in ALL_PORTS if port != M2_PORT}
        )
        entry = plan(preflight=passing_preflight(), observations=observations).for_service("m2")
        assert entry.action is PlanAction.BLOCKED
        assert entry.reason is BlockReason.PORT_UNOBSERVED

    def test_wait_port_is_never_a_terminal_verdict(self):
        # L4: WAIT_PORT is a plan action, never a terminal state.
        result = plan(
            preflight=passing_preflight(), observations=observations_with(access=waiting("access"))
        )
        assert result.for_service("access").action is PlanAction.WAIT_PORT
        assert result.verdict is CampaignVerdict.PROCEED
        assert not result.is_terminal


# ---------------------------------------------------------------------------
# L2: owner match + evidence gate
# ---------------------------------------------------------------------------


class TestOwnerAndEvidenceGate:
    def test_owned_and_healthy_converges(self):
        result = plan(preflight=passing_preflight(), observations=all_running_observations())
        assert all(item.action is PlanAction.ALREADY_RUNNING for item in result.services)
        assert result.verdict is CampaignVerdict.READY
        assert result.spawns == ()

    def test_owned_but_evidence_failed_is_blocked_never_a_second_spawn(self):
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(m2=running("m2", healthy=False)),
        )
        entry = result.for_service("m2")
        assert entry.action is PlanAction.BLOCKED
        assert entry.reason is BlockReason.OWNED_BUT_EVIDENCE_FAILED
        assert entry.port_class is PortClass.OWNED_BY_EXPECTED
        assert entry not in result.spawns

    def test_owned_with_no_evidence_observation_is_not_convergent(self):
        # Absent evidence is not success. Claiming ALREADY_RUNNING here would
        # report a possibly-dead process as healthy.
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(m2=(listening(M2_PORT, M2_CMD), None, None)),
        )
        entry = result.for_service("m2")
        assert entry.action is PlanAction.BLOCKED
        assert entry.reason is BlockReason.OWNED_BUT_EVIDENCE_FAILED

    def test_evidence_success_on_a_foreign_port_does_not_rescue_it(self):
        # Someone else's healthy service on our port is still a conflict.
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(
                m2=(listening(M2_PORT, r'"C:\other.exe"'), evidence("m2", True), None)
            ),
        )
        assert result.for_service("m2").action is PlanAction.CONFLICT

    def test_evidence_is_ignored_for_a_free_port(self):
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(m2=(free(M2_PORT), evidence("m2", False), None)),
        )
        assert result.for_service("m2").action is PlanAction.START


# ---------------------------------------------------------------------------
# evidence_requires gating (Caddy's proxied evidence)
# ---------------------------------------------------------------------------


class TestEvidenceRequiresGating:
    def test_running_caddy_converges_when_its_backend_is_evaluable(self):
        result = plan(preflight=passing_preflight(), observations=all_running_observations())
        assert result.for_service("caddy").action is PlanAction.ALREADY_RUNNING

    def test_running_caddy_is_blocked_when_its_backend_is_not_running(self):
        # Proxied evidence through a dead backend proves nothing about Caddy,
        # and a held port must not be spawned onto anyway.
        observations = observations_with(
            router=running("router"),
            workerbee=running("workerbee"),
            m2=running("m2"),
            caddy=running("caddy"),
        )
        result = plan(preflight=passing_preflight(), observations=observations)
        entry = result.for_service("caddy")
        assert entry.action is PlanAction.BLOCKED
        assert entry.reason is BlockReason.EVIDENCE_NOT_EVALUABLE
        assert "access" in entry.detail

    def test_running_caddy_is_blocked_when_its_backend_evidence_failed(self):
        observations = observations_with(
            access=running("access", healthy=False),
            router=running("router"),
            workerbee=running("workerbee"),
            m2=running("m2"),
            caddy=running("caddy"),
        )
        entry = plan(
            preflight=passing_preflight(), observations=observations
        ).for_service("caddy")
        assert entry.reason is BlockReason.EVIDENCE_NOT_EVALUABLE

    def test_evidence_requires_does_not_gate_a_caddy_that_is_being_started(self):
        # The gate exists to qualify convergence, not to block a fresh start:
        # Caddy's start depends only on the prior ENV export (P5).
        observations = observations_with(caddy=(free(CADDY_PORT), None, None))
        assert (
            plan(preflight=passing_preflight(), observations=observations)
            .for_service("caddy")
            .action
            is PlanAction.START
        )


# ---------------------------------------------------------------------------
# depends_on gating
# ---------------------------------------------------------------------------


def _linked_facts() -> tuple[ServiceFact, ...]:
    """Two services where `leaf` declares a start dependency on `root`."""

    def build(identity: str, port_key: str, depends_on=(), required=True) -> ServiceFact:
        return ServiceFact(
            identity=identity,
            launch=LaunchSpec(
                kind=LaunchKind.PYTHON_MODULE,
                target=f"pkg.{identity}",
                owner_signature=f"-m pkg.{identity}",
            ),
            cwd=CwdAnchor.REPO_ROOT,
            port=port_key,
            startup_evidence=StartupEvidence(
                kind=EvidenceKind.URL, target="http://{services.access.host}/health"
            ),
            bootstrap_required=required,
            depends_on=depends_on,
        )

    return (
        build("root", "services.access.port"),
        build("leaf", "services.m2.port", depends_on=("root",)),
    )


class TestDependsOnGating:
    def _plan(self, root_spec, leaf_free=True):
        ports = {ACCESS_PORT: root_spec[0], M2_PORT: free(M2_PORT) if leaf_free else None}
        evidences = {"root": root_spec[1]} if root_spec[1] else {}
        proofs = {ACCESS_PORT: root_spec[2]} if root_spec[2] else {}
        observations = CampaignObservations(
            ports={k: v for k, v in ports.items() if v is not None},
            evidence=evidences,
            port_proofs=proofs,
        )
        return plan(
            preflight=passing_preflight(), observations=observations, facts=_linked_facts()
        )

    def test_dependency_starting_leaves_the_dependent_eligible(self):
        result = self._plan((free(ACCESS_PORT), None, None))
        assert result.for_service("root").action is PlanAction.START
        assert result.for_service("leaf").action is PlanAction.START

    def test_dependency_already_running_leaves_the_dependent_eligible(self):
        result = self._plan((listening(ACCESS_PORT, "-m pkg.root"), evidence("root"), None))
        assert result.for_service("root").action is PlanAction.ALREADY_RUNNING
        assert result.for_service("leaf").action is PlanAction.START

    def test_blocked_dependency_blocks_the_dependent(self):
        result = self._plan((time_wait(ACCESS_PORT), None, proof(ACCESS_PORT, usable=False)))
        assert result.for_service("root").action is PlanAction.BLOCKED
        leaf = result.for_service("leaf")
        assert leaf.action is PlanAction.BLOCKED
        assert leaf.reason is BlockReason.DEPENDENCY_NOT_SATISFIED
        assert "root" in leaf.detail

    def test_conflicted_dependency_blocks_the_dependent(self):
        result = self._plan((listening(ACCESS_PORT, "foreign"), None, None))
        assert result.for_service("root").action is PlanAction.CONFLICT
        assert result.for_service("leaf").reason is BlockReason.DEPENDENCY_NOT_SATISFIED

    def test_waiting_dependency_blocks_the_dependent(self):
        # WAIT_PORT is not READY and not ALREADY_RUNNING: nothing may be
        # sequenced behind a port that has not been proven usable.
        result = self._plan((time_wait(ACCESS_PORT), None, None))
        assert result.for_service("root").action is PlanAction.WAIT_PORT
        assert result.for_service("leaf").reason is BlockReason.DEPENDENCY_NOT_SATISFIED

    def test_a_dependents_own_conflict_outranks_its_dependency_verdict(self):
        observations = CampaignObservations(
            ports={
                ACCESS_PORT: free(ACCESS_PORT),
                M2_PORT: listening(M2_PORT, "someone else"),
            }
        )
        result = plan(
            preflight=passing_preflight(), observations=observations, facts=_linked_facts()
        )
        assert result.for_service("leaf").action is PlanAction.CONFLICT

    def test_dependency_cycle_is_blocked_not_recursed(self):
        facts = _linked_facts()
        cyclic = (
            ServiceFact(
                identity="root",
                launch=LaunchSpec(
                    kind=LaunchKind.PYTHON_MODULE, target="pkg.root", owner_signature="-m pkg.root"
                ),
                cwd=CwdAnchor.REPO_ROOT,
                port="services.access.port",
                startup_evidence=facts[0].startup_evidence,
                bootstrap_required=True,
                depends_on=("leaf",),
            ),
            facts[1],
        )
        observations = CampaignObservations(
            ports={ACCESS_PORT: free(ACCESS_PORT), M2_PORT: free(M2_PORT)}
        )
        result = plan(preflight=passing_preflight(), observations=observations, facts=cyclic)
        reasons = {item.reason for item in result.services}
        assert BlockReason.DEPENDENCY_CYCLE in reasons


# ---------------------------------------------------------------------------
# L4 campaign verdict mapping
# ---------------------------------------------------------------------------


class TestCampaignVerdict:
    def test_preflight_failure_fails_the_campaign_with_a_classified_cause(self):
        result = plan(preflight=failing_preflight(), observations=all_free_observations())
        assert result.verdict is CampaignVerdict.FAILED
        assert result.cause is CampaignCause.PREFLIGHT_FAILED
        assert all(item.action is PlanAction.BLOCKED for item in result.services)
        assert all(item.reason is BlockReason.PREFLIGHT_FAILED for item in result.services)
        assert result.spawns == ()
        assert "caddy_binary" in result.detail

    def test_all_running_is_ready(self):
        result = plan(preflight=passing_preflight(), observations=all_running_observations())
        assert result.verdict is CampaignVerdict.READY
        assert result.cause is CampaignCause.NONE
        assert result.is_terminal

    def test_required_running_and_optional_down_is_degraded_usable(self):
        observations = observations_with(
            access=running("access"),
            router=running("router"),
            caddy=running("caddy"),
            m2=(listening(M2_PORT, M2_CMD), evidence("m2", False), None),
            workerbee=(listening(WORKERBEE_PORT, WORKERBEE_CMD), evidence("workerbee", False), None),
        )
        result = plan(preflight=passing_preflight(), observations=observations)
        assert result.verdict is CampaignVerdict.DEGRADED_USABLE
        assert result.cause is CampaignCause.NONE
        assert result.is_terminal
        assert "m2" in result.detail and "workerbee" in result.detail

    def test_non_required_failure_does_not_fail_the_campaign(self):
        # AC9/G10: the legacy monitor tore the stack down for exactly this case.
        observations = observations_with(
            access=running("access"),
            router=running("router"),
            caddy=running("caddy"),
            m2=foreign("m2"),
            workerbee=unusable("workerbee"),
        )
        result = plan(preflight=passing_preflight(), observations=observations)
        assert result.verdict is CampaignVerdict.DEGRADED_USABLE
        # A non-required service in CONFLICT does not lift to the campaign.
        assert result.for_service("m2").action is PlanAction.CONFLICT
        assert result.cause is CampaignCause.NONE

    def test_required_conflict_is_failed_with_cause_conflict(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(access=foreign("access"))
        )
        assert result.verdict is CampaignVerdict.FAILED
        assert result.cause is CampaignCause.CONFLICT
        assert "access" in result.detail

    def test_required_blocked_is_failed_with_cause_blocked(self):
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(access=unusable("access")),
        )
        assert result.verdict is CampaignVerdict.FAILED
        assert result.cause is CampaignCause.BLOCKED

    def test_conflict_outranks_blocked_when_both_required_services_fail(self):
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(access=unusable("access"), router=foreign("router")),
        )
        assert result.verdict is CampaignVerdict.FAILED
        assert result.cause is CampaignCause.CONFLICT

    def test_pending_work_outranks_optional_degradation(self):
        observations = observations_with(
            access=running("access"),
            router=running("router"),
            m2=foreign("m2"),
        )
        result = plan(preflight=passing_preflight(), observations=observations)
        assert result.verdict is CampaignVerdict.PROCEED
        assert "caddy" in result.detail

    def test_campaign_terminals_are_exactly_ready_degraded_usable_failed(self):
        # L4 (concept v1.2): the terminal set is closed. PROCEED is internal and
        # is asserted separately to be non-terminal.
        terminals = {
            member for member in CampaignVerdict if member is not CampaignVerdict.PROCEED
        }
        assert terminals == {
            CampaignVerdict.READY,
            CampaignVerdict.DEGRADED_USABLE,
            CampaignVerdict.FAILED,
        }

    def test_no_campaign_level_conflict_or_blocked_member_exists(self):
        # The pre-v1.2 dialect must not survive anywhere in the enum.
        names = {member.name for member in CampaignVerdict}
        assert "CONFLICT" not in names
        assert "BLOCKED" not in names
        assert "DEGRADED" not in names  # renamed to DEGRADED_USABLE

    def test_verdict_covers_every_member_across_the_suite(self):
        seen = {
            plan(preflight=failing_preflight(), observations=all_free_observations()).verdict,
            plan(preflight=passing_preflight(), observations=all_free_observations()).verdict,
            plan(preflight=passing_preflight(), observations=all_running_observations()).verdict,
            plan(
                preflight=passing_preflight(),
                observations=observations_with(
                    access=running("access"),
                    router=running("router"),
                    caddy=running("caddy"),
                    m2=foreign("m2"),
                    # Also non-convergent, otherwise workerbee is a free port,
                    # the campaign still has work, and PROCEED outranks.
                    workerbee=unusable("workerbee"),
                ),
            ).verdict,
        }
        assert seen == set(CampaignVerdict)

    def test_every_reachable_cause_is_produced_by_some_case(self):
        seen = {
            plan(preflight=failing_preflight(), observations=all_free_observations()).cause,
            plan(preflight=passing_preflight(), observations=all_free_observations()).cause,
            plan(
                preflight=passing_preflight(),
                observations=observations_with(access=foreign("access")),
            ).cause,
            plan(
                preflight=passing_preflight(),
                observations=observations_with(access=unusable("access")),
            ).cause,
        }
        assert seen == {
            CampaignCause.NONE,
            CampaignCause.PREFLIGHT_FAILED,
            CampaignCause.CONFLICT,
            CampaignCause.BLOCKED,
        }
        # STARTUP_FAILURE is declared for AP-2 apply and is unreachable here.
        assert CampaignCause.STARTUP_FAILURE not in seen


class TestClassifiedCauseInvariant:
    """P10: a FAILED campaign is never generic, and only FAILED carries a cause."""

    def test_failed_without_a_cause_is_rejected(self):
        with pytest.raises(ValueError, match="classified cause"):
            StartPlan(services=(), verdict=CampaignVerdict.FAILED, detail="x")

    @pytest.mark.parametrize(
        "verdict",
        [CampaignVerdict.READY, CampaignVerdict.DEGRADED_USABLE, CampaignVerdict.PROCEED],
    )
    def test_non_failed_carrying_a_cause_is_rejected(self, verdict):
        with pytest.raises(ValueError, match="classified cause"):
            StartPlan(
                services=(), verdict=verdict, detail="x", cause=CampaignCause.CONFLICT
            )

    def test_every_plan_the_planner_produces_satisfies_the_invariant(self):
        for result in (
            plan(preflight=failing_preflight(), observations=all_free_observations()),
            plan(preflight=passing_preflight(), observations=all_free_observations()),
            plan(preflight=passing_preflight(), observations=all_running_observations()),
            plan(
                preflight=passing_preflight(),
                observations=observations_with(access=foreign("access")),
            ),
            plan(
                preflight=passing_preflight(),
                observations=observations_with(access=unusable("access")),
            ),
        ):
            assert (result.verdict is CampaignVerdict.FAILED) == (
                result.cause is not CampaignCause.NONE
            )

    def test_the_fine_grained_reason_survives_the_coarser_campaign_cause(self):
        # F2/P10: no information is lost against the pre-v1.2 implementation.
        # FAILED(cause=BLOCKED) still resolves to the exact port verdict.
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(access=unusable("access")),
        )
        assert result.cause is CampaignCause.BLOCKED
        assert result.for_service("access").reason is BlockReason.PORT_STILL_UNAVAILABLE
        assert "not bindable" in result.for_service("access").detail

    def test_conflict_cause_still_names_the_foreign_owner(self):
        result = plan(
            preflight=passing_preflight(), observations=observations_with(access=foreign("access"))
        )
        assert result.cause is CampaignCause.CONFLICT
        assert result.for_service("access").reason is BlockReason.FOREIGN_OWNER


class TestProceedFence:
    """PROCEED is an internal planner decision only (L4, concept v1.2)."""

    def test_proceed_is_the_only_non_terminal_verdict(self):
        for member in CampaignVerdict:
            cause = (
                CampaignCause.BLOCKED
                if member is CampaignVerdict.FAILED
                else CampaignCause.NONE
            )
            probe = StartPlan(services=(), verdict=member, detail="x", cause=cause)
            assert probe.is_terminal is (member is not CampaignVerdict.PROCEED)

    def test_proceed_never_appears_on_a_terminal_plan(self):
        terminal = plan(preflight=passing_preflight(), observations=all_running_observations())
        assert terminal.is_terminal
        assert terminal.verdict is not CampaignVerdict.PROCEED

    def test_proceed_carries_no_cause(self):
        result = plan(preflight=passing_preflight(), observations=all_free_observations())
        assert result.verdict is CampaignVerdict.PROCEED
        assert result.cause is CampaignCause.NONE


# ---------------------------------------------------------------------------
# Structural guarantees the concept asks for by name
# ---------------------------------------------------------------------------


class TestPlanProperties:
    def test_plan_is_pure_and_repeatable(self):
        observations = all_running_observations()
        preflight = passing_preflight()
        first = plan(preflight=preflight, observations=observations)
        second = plan(preflight=preflight, observations=observations)
        assert first.actions == second.actions
        assert first.verdict is second.verdict

    def test_plan_reports_every_managed_service_in_declared_order(self):
        result = plan(preflight=passing_preflight(), observations=all_free_observations())
        assert [item.identity for item in result.services] == [
            item.identity for item in SERVICE_FACTS
        ]

    def test_every_non_start_entry_carries_a_reason_and_a_detail(self):
        # AC5/AC4: no unexplained outcome anywhere in the plan.
        result = plan(
            preflight=passing_preflight(),
            observations=observations_with(
                access=foreign("access"), m2=unusable("m2"), router=waiting("router")
            ),
        )
        for item in result.services:
            assert item.detail.strip()
            if item.action in (PlanAction.BLOCKED, PlanAction.CONFLICT):
                assert item.reason is not BlockReason.NONE

    def test_the_decision_core_imports_nothing_that_touches_the_machine(self):
        # Purity is a contract, not a habit: the four core modules must stay
        # free of OS access so plan generation can be evidence-covered (AC7).
        # `probes` is the single sanctioned impure edge and is excluded.
        import ast
        import pathlib

        core = pathlib.Path(__file__).resolve().parent.parent
        forbidden = {"os", "socket", "subprocess", "shutil", "pathlib", "time", "requests"}
        offenders: list[str] = []
        for name in ("facts.py", "ports.py", "planning.py", "observations.py", "preflight.py"):
            tree = ast.parse((core / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    modules = [(node.module or "").split(".")[0]]
                else:
                    continue
                offenders += [f"{name}: {mod}" for mod in modules if mod in forbidden]
        assert offenders == []

    def test_plan_never_calls_exit(self):
        # A planner that exits cannot be evidence-covered (AC7, G8).
        try:
            plan(preflight=failing_preflight(), observations=all_free_observations())
        except SystemExit:  # pragma: no cover - the assertion is the point
            pytest.fail("plan() must return a result, never exit")

    def test_env_map_is_carried_only_on_a_passing_preflight(self):
        assert plan(
            preflight=passing_preflight(), observations=all_free_observations()
        ).env_map
        assert not plan(
            preflight=failing_preflight(), observations=all_free_observations()
        ).env_map

    def test_for_service_rejects_an_unknown_identity(self):
        result = plan(preflight=passing_preflight(), observations=all_free_observations())
        with pytest.raises(KeyError):
            result.for_service("tunnel")

    def test_unresolvable_facts_block_rather_than_raise(self):
        from Gepetto.EC.bootstrap.preflight import (
            CheckStatus,
            PreflightCheck,
            PreflightResult,
        )

        broken = PreflightResult(
            checks=(PreflightCheck("all", CheckStatus.PASSED, "synthetic"),),
            context={"services": {}},
        )
        result = plan(preflight=broken, observations=all_free_observations())
        assert all(item.reason is BlockReason.UNRESOLVABLE_FACT for item in result.services)
        assert result.verdict is CampaignVerdict.FAILED
        assert result.cause is CampaignCause.BLOCKED

    def test_config_shape_used_by_the_suite_matches_the_declared_facts(self):
        context = make_context(make_config())
        for fact in SERVICE_FACTS:
            assert fact.port.split(".")[1] in context["services"]
