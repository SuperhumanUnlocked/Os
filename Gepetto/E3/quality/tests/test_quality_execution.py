# ---
# Header_Standard: "V1.4"
# Title: "Plan-Bound Development Evidence Execution Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityExecution.Tests"
# FilePath: "Gepetto/E3/quality/tests/test_quality_execution.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Adversarial provider authorization, context, source mutation, catalog, receipt, and satisfaction proofs."
# DocID: "bl118-quality-execution-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityExecution"]
# DependsOn: []
# ---

"""Adversarial proofs for plan-bound DEVELOPMENT evidence execution."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from Gepetto.E3.quality import (
    DESELECTABLE_MARKERS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    EvidencePlan,
    ExecutionContext,
    ExecutionReceipt,
    GateLevel,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    OwnerBoundary,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderContext,
    ProviderOutcome,
    SnapshotArea,
    SnapshotEntry,
    build_provider_invocation,
    digest_content,
    execute_plan_batch,
    parse_raw_diff,
    plan_development,
    serialize,
    validate_development_plan,
    validate_plan_satisfaction,
)
from Gepetto.E3.quality import execution as execution_module
from Gepetto.E3.quality.catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from Gepetto.E3.quality.catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from Gepetto.E3.quality.catalog_shared import POWERSHELL_SMOKE_PROVIDER
from Gepetto.E3.quality.execution import require_world_coverage
from Gepetto.E3.quality.identity import canonical_json
from Gepetto.E3.quality.member_coverage import (
    PLUGIN_MODULE,
    write_covering_trace_from_argv,
)
from Gepetto.E3.quality.worlds import (
    ASSESSMENT_PYTEST_PROVIDER,
    WORLD_PROVIDERS,
    WORLD_ROOTS,
    world_interpreter_identity,
)


def context(*, privilege=PrivilegeLevel.STANDARD):
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=privilege,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
    )


def family(family_id, trigger, member_id, provider=PYTEST_PROVIDER, *, semantic=True):
    role = MemberRole.ORACLE if semantic else MemberRole.DIAGNOSTIC
    return EvidenceFamily(
        schema_version=1,
        id=family_id,
        property=f"property:{family_id}",
        owner="E3",
        category="execution_test",
        evidence_category=EvidenceCategory.DEVINFRA,
        observation_scope=ObservationScope.BOUNDED,
        triggers=(trigger,),
        edge_quality=EdgeQuality.EXPLICIT,
        fallback="GLOBAL",
        semantic_proof_required=semantic,
        non_vacuity_required=False,
        members=(EvidenceMember(
            member_id, provider, role, MemberDerivation.INDEPENDENT,
            required=semantic,
        ),),
    )


@pytest.fixture
def catalog():
    standard = context()
    return EvidenceCatalog(
        1,
        (
            family(
                "test.pytest", "bounded.py",
                "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py",
            ),
            family(
                "test.elevated", "elevated.py",
                "pytest-elevated:Gepetto/E3/devtools/tests/test_lane_exec.py::TestBasetempOwnership",
                ELEVATED_PYTEST_PROVIDER,
            ),
            family(
                "test.smoke", "smoke.py",
                "powershell:Gepetto/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
                semantic=False,
            ),
            family(
                "test.powershell", "powershell.py",
                "powershell:Gepetto/smoke_test.ps1",
                POWERSHELL_SMOKE_PROVIDER,
            ),
            # BL-147 AP-1b. Every real catalog carries the Assessment world's
            # evidence, and PL R2 refuses a Full-pytest plan without it, so the
            # synthetic catalog carries it too.
            family(
                "test.assessment", "assessment.py",
                f"pytest-assessment:{WORLD_ROOTS['assessment']}",
                ASSESSMENT_PYTEST_PROVIDER,
            ),
        ),
        (
            ProviderContext(PYTEST_PROVIDER, standard),
            ProviderContext(FULL_PYTEST_PROVIDER, standard),
            ProviderContext(ELEVATED_PYTEST_PROVIDER, context(privilege=PrivilegeLevel.ELEVATED)),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, standard),
            ProviderContext(ASSESSMENT_PYTEST_PROVIDER, replace(
                standard,
                interpreter_identity=world_interpreter_identity(
                    standard.interpreter_identity, "assessment",
                ),
            )),
        ),
        (OwnerBoundary("E3", ("owned/",), (
            "test.assessment", "test.elevated", "test.powershell", "test.pytest",
        ), (), False),),
    )


def changeset(catalog, path):
    entry = SnapshotEntry(
        path, SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
        digest_content(path.encode()), "100644",
    )
    return ChangeSet.create(
        base_identity="base:test",
        head_identity="head:test",
        entries=(entry,),
        catalog_digest=catalog.digest,
    )


def plan_for(catalog, path="bounded.py"):
    return plan_development(changeset(catalog, path), catalog)


def passing(returncode=0, stdout="ok", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def covering_pass(batch, returncode=0, stdout="ok", stderr=""):
    def runner(argv, cwd):
        if returncode == 0:
            write_covering_trace_from_argv(argv, batch)
        return passing(returncode, stdout, stderr)
    return runner


# Every test here supplies its own basetemp rather than borrowing whatever the
# surrounding pytest run happens to export. That is the point of the isolation
# contract under test: these cases must decide the same way whether they are
# launched through tools/lane-exec.ps1 or bare.
OWNED_BASETEMP = Path(r"D:\Temp\pytest-exec-lane-2")


def execute(
    plan, catalog, batch=None, *, actual=None, probe=None, runner=None, gate=None,
    basetemp=OWNED_BASETEMP, **timing_kwargs,
):
    selected = batch or plan.batches[0]
    return execute_plan_batch(
        plan=plan,
        catalog=catalog,
        invocation_gate=gate or plan.requested_gate,
        batch_id=selected.id,
        actual_context=actual or selected.required_context,
        lane_root=Path(r"D:\Gepetto_Os_Worktrees\lane-2"),
        canonical_python=Path(r"D:\Gepetto_Os\.venv\Scripts\python.exe"),
        powershell_path=Path("pwsh.exe"),
        source_probe=probe or (lambda: plan.source_identity),
        runner=runner or covering_pass(selected),
        pytest_basetemp=basetemp,
        **timing_kwargs,
    )


class TestAuthorizationAndProviders:
    def test_t1_executes_only_authorized_batch_and_derives_selector(self, catalog):
        plan = plan_for(catalog)
        calls = []
        receipt = execute(
            plan, catalog,
            runner=lambda argv, cwd: (
                calls.append((argv, cwd))
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        assert len(calls) == 1
        assert calls[0][0][1:3] == ("-m", "pytest")
        assert PLUGIN_MODULE in calls[0][0]
        assert "Gepetto/E3/quality/tests/test_quality_contracts.py" in calls[0][0]
        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert {(item.family_id, item.member_id) for item in receipt.attestations} == {
            ("test.pytest", "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py")
        }

    def test_wrong_gate_batch_and_context_fail_closed(self, catalog):
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="gate"):
            execute(plan, catalog, gate=GateLevel.T2)
        with pytest.raises(ContractError, match="not authorized"):
            execute_plan_batch(
                plan=plan, catalog=catalog, invocation_gate="T1", batch_id="batch:foreign",
                actual_context=context(), lane_root=Path("."), canonical_python=Path("python"),
                powershell_path=Path("pwsh"), source_probe=lambda: plan.source_identity,
            )
        with pytest.raises(ContractError, match="actual execution context"):
            execute(plan, catalog, actual=replace(context(), execution_owner="fabricated"))

    def test_global_t2_keeps_distinct_contexts_and_nonpytest_batch(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert plan.requested_gate is GateLevel.T2
        by_provider = {batch.provider: batch for batch in plan.batches}
        assert set(by_provider) == {
            FULL_PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, POWERSHELL_SMOKE_PROVIDER,
            ASSESSMENT_PYTEST_PROVIDER,
        }
        assert (
            by_provider[ELEVATED_PYTEST_PROVIDER].required_context.privilege
            is PrivilegeLevel.ELEVATED
        )
        # BL-147 AP-1b: the world batch differs from the root ones in exactly one
        # field -- the interpreter -- and that interpreter is the derived one.
        world = by_provider[ASSESSMENT_PYTEST_PROVIDER].required_context
        root = by_provider[FULL_PYTEST_PROVIDER].required_context
        assert replace(world, interpreter_identity=root.interpreter_identity) == root
        assert world.interpreter_identity == (
            r"D:\Gepetto_Os\Gepetto\E3\assessment\.venv\Scripts\python.exe|3.14"
        )
        assert by_provider[POWERSHELL_SMOKE_PROVIDER].members[0].member_id.startswith(
            "powershell:"
        )
        assert {
            member.family_id for member in by_provider[POWERSHELL_SMOKE_PROVIDER].members
        } == {"test.powershell"}

    def test_full_pytest_is_real_superset_and_preserves_original_refs(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        # D21: the scope is the package, not a list of trees that can go stale.
        assert "Gepetto" in invocation.argv
        assert batch.members[0].member_id == (
            "pytest:Gepetto/E3/quality/tests/test_quality_contracts.py"
        )
        assert POWERSHELL_SMOKE_PROVIDER not in invocation.argv

    def test_full_pytest_deselects_exactly_the_declared_markers(self, catalog):
        """D21/D24's declared exclusions, in the argv where they belong.

        Marker deselection rather than path surgery: a `live` or `process` test
        added anywhere under Gepetto is excluded the day it lands, with no scope
        edit. A development run drops both; what it drops it must not attest, and
        the planner keeps those members on their own batch instead.
        """
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        argv = list(invocation.argv)
        expression = "not live and not process"
        assert argv.count("-m") == 2, argv          # `-m pytest` and the marker expression
        assert argv[argv.index("Gepetto") + 1:argv.index("Gepetto") + 3] == ["-m", expression]
        # Derived from the declared vocabulary, never hand-written twice over.
        assert expression == " and ".join(
            f"not {marker}" for marker in DESELECTABLE_MARKERS
        )
        # The deselection is a marker expression, never an omission by path: no
        # test file or node may be deselected by name. BL-147 AP-1b, PL R2: the
        # ONE path exclusion is a declared dependency-world root, and only as a
        # derived invariant -- the root interpreter cannot collect that tree, and
        # the same plan runs it in its own world batch (asserted below).
        assert not any(item.startswith("--deselect") for item in argv), argv
        ignored = [item.removeprefix("--ignore=") for item in argv if item.startswith("--ignore")]
        assert ignored == sorted(WORLD_ROOTS.values()), argv
        for root in ignored:
            world = next(w for w, r in WORLD_ROOTS.items() if r == root)
            assert any(
                WORLD_PROVIDERS.get(other.provider) == world
                and any(ref.member_id.partition(":")[2] == root for ref in other.members)
                for other in plan.batches
            ), (root, [other.provider for other in plan.batches])

    def test_an_ignored_world_root_without_its_world_batch_is_refused(self, catalog):
        """PL R2, the red half: drop the world batch and the plan is invalid."""
        plan = plan_for(catalog, "unmapped.py")
        require_world_coverage(plan)  # the planner's own GLOBAL plan passes
        # An EvidencePlan re-derives its digest, so a forged batch set is modelled
        # on the one attribute the invariant reads.
        stripped = SimpleNamespace(batches=tuple(
            batch for batch in plan.batches if batch.provider not in WORLD_PROVIDERS
        ))
        with pytest.raises(ContractError, match="ignores world root"):
            require_world_coverage(stripped)

    def test_integration_full_pytest_keeps_the_process_matrix(self, catalog):
        """T3 buys candidate acceptance once and binds the complete catalog to
        one Full-pytest batch, so it cannot afford to drop what it must attest.
        The `live` exclusion survives -- it names host contact, not cost."""
        assert execution_module.full_pytest_deselected(PlanLifecycle.INTEGRATION) == frozenset(
            {"live"}
        )
        assert execution_module.full_pytest_deselected(PlanLifecycle.DEVELOPMENT) == frozenset(
            DESELECTABLE_MARKERS
        )
        development = plan_for(catalog, "unmapped.py")
        batch = next(
            item for item in development.batches if item.provider == FULL_PYTEST_PROVIDER
        )
        integration = EvidencePlan.create(
            requested_gate=GateLevel.T3,
            lifecycle=PlanLifecycle.INTEGRATION,
            source_identity=development.source_identity,
            catalog_digest=development.catalog_digest,
            family_ids=development.family_ids,
            triggered_family_ids=development.triggered_family_ids,
            reasons=development.reasons,
            batches=development.batches,
        )
        argv = list(build_provider_invocation(
            plan=integration, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        ).argv)
        assert argv[argv.index("Gepetto") + 1:argv.index("Gepetto") + 3] == ["-m", "not live"]

    def test_the_scope_is_one_entry_so_it_cannot_go_stale(self):
        """The point of D21: an enumerated scope silently omits every tree added
        after it was written, and the omission is invisible because nothing fails."""
        assert execution_module._FULL_PYTEST_SCOPE == ("Gepetto",)
        assert execution_module._FULL_PYTEST_DESELECTED_MARKERS[
            PlanLifecycle.DEVELOPMENT
        ] == DESELECTABLE_MARKERS

    def test_development_invocation_defers_xdist_to_lane_wrapper(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        invocation = build_provider_invocation(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
        )
        assert "-n" not in invocation.argv
        assert "--numprocesses" not in invocation.argv

    def test_invocation_identity_is_deterministic(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        arguments = dict(
            plan=plan, batch=batch, actual_context=batch.required_context,
            lane_root=Path("."), canonical_python=Path("python"), powershell_path=Path("pwsh"),
        )
        assert build_provider_invocation(**arguments).identity == (
            build_provider_invocation(**arguments).identity
        )


class TestSourceAndCatalogBinding:
    def test_stale_source_blocks_before_provider(self, catalog):
        plan = plan_for(catalog)
        called = False

        def runner(argv, cwd):
            nonlocal called
            called = True
            return passing()

        with pytest.raises(ContractError, match="stale before"):
            execute(plan, catalog, probe=lambda: "sha256:" + "0" * 64, runner=runner)
        assert not called

    def test_post_execution_mutation_becomes_execution_error(self, catalog):
        plan = plan_for(catalog)
        states = iter((plan.source_identity, "sha256:" + "1" * 64))
        receipt = execute(plan, catalog, probe=lambda: next(states))
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert all(item.outcome is ProviderOutcome.EXECUTION_ERROR for item in receipt.attestations)
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_catalog_mutation_invalidates_plan(self, catalog):
        plan = plan_for(catalog)
        mutated_family = replace(catalog.families[0], property="mutated property")
        mutated = EvidenceCatalog(
            1, (mutated_family, *catalog.families[1:]),
            catalog.provider_contexts, catalog.owner_boundaries,
        )
        with pytest.raises(ContractError, match="catalog digest"):
            validate_development_plan(plan, mutated)

    def test_raw_snapshot_parser_represents_add_delete_and_rename(self):
        raw = (
            b":000000 100644 " + b"0" * 40 + b" " + b"1" * 40 + b" A\0added.py\0"
            b":100644 000000 " + b"1" * 40 + b" " + b"0" * 40 + b" D\0deleted.py\0"
            b":100644 100644 " + b"1" * 40 + b" " + b"1" * 40
            + b" R100\0old.py\0new.py\0"
        )
        assert parse_raw_diff(raw) == (
            ("A", "100644", "added.py", None),
            ("D", "000000", "deleted.py", None),
            ("R100", "100644", "new.py", "old.py"),
        )


class TestOutcomeAndSatisfaction:
    @pytest.mark.parametrize(
        "runner,outcome",
        [
            (lambda argv, cwd: passing(3), ProviderOutcome.FAIL),
            (lambda argv, cwd: (_ for _ in ()).throw(OSError("missing")), ProviderOutcome.EXECUTION_ERROR),
            (lambda argv, cwd: SimpleNamespace(stdout="", stderr=""), ProviderOutcome.EXECUTION_ERROR),
        ],
    )
    def test_fail_error_and_malformed_results_never_pass(self, catalog, runner, outcome):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, runner=runner)
        assert receipt.provider_result.outcome is outcome
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_attestation_roundtrip_binds_exact_plan_source_context_member(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog)
        roundtrip = ExecutionReceipt.from_dict(receipt.to_dict())
        assert roundtrip == receipt
        attestation = roundtrip.attestations[0]
        assert (
            attestation.plan_digest,
            attestation.source_identity,
            attestation.execution_context,
            attestation.family_id,
            attestation.member_id,
        ) == (
            plan.plan_digest,
            plan.source_identity,
            plan.batches[0].required_context,
            plan.batches[0].members[0].family_id,
            plan.batches[0].members[0].member_id,
        )

    def test_missing_batch_receipt_blocks_whole_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        batch = next(item for item in plan.batches if item.provider == FULL_PYTEST_PROVIDER)
        receipt = execute(plan, catalog, batch=batch)
        with pytest.raises(ContractError, match="missing provider batch"):
            validate_plan_satisfaction(
                plan=plan, catalog=catalog, receipts=(receipt,),
                fresh_source_identity=plan.source_identity,
            )

    def test_all_context_receipts_satisfy_exact_plan(self, catalog):
        plan = plan_for(catalog, "unmapped.py")
        assert "test.smoke" in plan.family_ids
        receipts = tuple(execute(plan, catalog, batch=batch) for batch in plan.batches)
        attestations = validate_plan_satisfaction(
            plan=plan, catalog=catalog, receipts=receipts,
            fresh_source_identity=plan.source_identity,
        )
        assert len(attestations) == sum(len(batch.members) for batch in plan.batches)
        assert not any(item.family_id == "test.smoke" for item in attestations)

    def test_unsupported_receipt_schema_fails_closed(self, catalog):
        receipt = execute(plan_for(catalog), catalog).to_dict()
        receipt["schema_version"] = 2
        with pytest.raises(ContractError, match="unsupported"):
            ExecutionReceipt.from_dict(receipt)


class TestMessagePrecision:
    """Concept 2.7. Each of these replays a real incident where the message
    named a symptom and sent the operator hunting for the wrong cause."""

    def owner_shifted(self, catalog, owner):
        """The same catalog as the fixture, built for a different -ExecutionOwner."""
        shifted = tuple(
            ProviderContext(
                item.provider, replace(item.required_context, execution_owner=owner)
            )
            for item in catalog.provider_contexts
        )
        return EvidenceCatalog(
            catalog.schema_version, catalog.families, shifted,
            catalog.owner_boundaries, catalog.irrelevant_surfaces,
        )

    def test_execution_owner_divergence_is_named_not_dressed_as_catalog_drift(self, catalog):
        # Replay (3): one wrong -ExecutionOwner moves the catalog digest, and the
        # message said the catalog no longer matched. It had not changed at all.
        plan = plan_for(catalog)
        with pytest.raises(ContractError) as raised:
            validate_development_plan(plan, self.owner_shifted(catalog, "EX1"))
        message = str(raised.value)
        assert "plan catalog digest does not match live catalog content" in message
        assert "execution_owner" in message
        assert "'EX2/Codex'" in message and "'EX1'" in message
        assert "--execution-owner" in message
        assert "an argument mismatch, not catalog drift" in message

    def test_unchanged_arguments_still_report_genuine_catalog_drift(self, catalog):
        # The other side of the same message: when nothing the caller supplied
        # differs, the catalog really did move, and the message must say so
        # rather than blaming an argument.
        plan = plan_for(catalog)
        drifted = EvidenceCatalog(
            catalog.schema_version,
            catalog.families[:1] + catalog.families[2:],
            catalog.provider_contexts,
            (OwnerBoundary("E3", ("owned/",), ("test.pytest",), (), False),),
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        with pytest.raises(ContractError) as raised:
            validate_development_plan(plan, drifted)
        message = str(raised.value)
        assert "the catalog content itself changed" in message
        assert "--execution-owner" not in message

    def test_privilege_mismatch_context_diff_names_the_field(self, catalog):
        # Replay (4): a standard batch launched from an elevated shell said only
        # that the context "does not match" -- with seven fields to choose from.
        plan = plan_for(catalog)
        batch = plan.batches[0]
        elevated = replace(batch.required_context, privilege=PrivilegeLevel.ELEVATED)
        with pytest.raises(ContractError) as raised:
            execute(plan, catalog, actual=elevated)
        message = str(raised.value)
        assert "actual execution context does not match required batch context" in message
        assert "privilege" in message
        assert "'standard'" in message and "'elevated'" in message
        assert "--privilege" in message

    def test_the_diff_reports_every_differing_field_not_just_the_first(self, catalog):
        plan = plan_for(catalog)
        batch = plan.batches[0]
        moved = replace(
            batch.required_context,
            privilege=PrivilegeLevel.ELEVATED,
            execution_owner="EX9/Other",
            serialized=True,
        )
        with pytest.raises(ContractError) as raised:
            execute(plan, catalog, actual=moved)
        message = str(raised.value)
        for field in ("privilege", "execution_owner", "serialized"):
            assert field in message, field


class TestResultBlock:
    """D8. Every terminal path of the module states what happened. It used to
    print nothing at all on PASS *or* FAIL, so exit 1 was entirely silent."""

    def cli_arguments(self, tmp_path, plan_path, output, *, run_id=None):
        """Arguments for a STANDALONE run unless a run id is supplied.

        A supplied --run-id means a wrapper is composing the run and owns the
        block, so these replays default to standalone: that is the case where
        this module must speak for itself.
        """
        lane_root = tmp_path / "lane"
        lane_root.mkdir(exist_ok=True)
        arguments = [
            "--plan", str(plan_path),
            "--gate", "T1",
            "--batch", "batch:whatever",
            "--lane-root", str(lane_root),
            "--lane", "1",
            "--canonical-python", sys.executable,
            "--powershell", "pwsh.exe",
            "--privilege", "standard",
            "--execution-owner", "EX1",
            "--serialized", "false",
            "--output", str(output),
        ]
        if run_id is not None:
            arguments += ["--run-id", run_id]
        return arguments

    def block(self, captured):
        fields = {}
        for line in captured.out.splitlines():
            for key in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
                if line.startswith(key + "="):
                    fields[key] = line[len(key) + 1:]
        return fields

    def test_a_refusal_before_any_receipt_is_blocked_with_no_receipt_path(
        self, tmp_path, capsys
    ):
        # Replay (6). The plan file does not exist, so the run is refused long
        # before a provider could produce anything to point at.
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "absent-plan.json", tmp_path / "receipt.json"
        ))
        fields = self.block(capsys.readouterr())
        assert code == 2
        assert fields["RESULT"] == "BLOCKED"
        assert fields["EXIT_CODE"] == "2"
        assert fields["RECEIPT_PATH"] == ""
        assert fields["RUN_ID"].startswith("run:")

    def test_a_failing_batch_is_visible_as_fail_and_still_names_its_receipt(
        self, catalog, tmp_path, monkeypatch, capsys
    ):
        # Replay (5). A red batch wrote its receipt and exited 1 in silence.
        plan = plan_for(catalog)
        plan_path = tmp_path / "plan.json"
        plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
        output = tmp_path / "receipt.json"
        failed = SimpleNamespace(
            provider_result=SimpleNamespace(passed=False, detail="FAIL; diagnostic"),
            to_dict=lambda: {"stub": "receipt"},
        )
        monkeypatch.setattr(
            execution_module, "execute_plan_batch", lambda **kwargs: failed
        )
        code = execution_module._cli(self.cli_arguments(tmp_path, plan_path, output))
        fields = self.block(capsys.readouterr())
        assert code == 1
        assert fields["RESULT"] == "FAIL"
        assert fields["EXIT_CODE"] == "1"
        assert fields["RECEIPT_PATH"] == str(output)

    def test_an_unexpected_exception_is_error_with_its_traceback_preserved(
        self, tmp_path, monkeypatch, capsys
    ):
        # Replay (7). Only ContractError was handled; anything else escaped raw
        # and exited 1 -- indistinguishable from a failing batch.
        def boom(context):
            raise RuntimeError("catalog construction defect")

        monkeypatch.setattr(execution_module, "representative_catalog", boom)
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "plan.json", tmp_path / "receipt.json"
        ))
        captured = capsys.readouterr()
        fields = self.block(captured)
        assert code == execution_module.EXIT_ERROR == 3
        assert fields["RESULT"] == "ERROR"
        assert fields["EXIT_CODE"] == "3"
        assert fields["RECEIPT_PATH"] == ""
        assert "RuntimeError: catalog construction defect" in captured.err
        assert "Traceback (most recent call last)" in captured.err

    def test_a_usage_error_still_produces_a_block(self, capsys):
        code = execution_module._cli(["--gate", "T1"])
        fields = self.block(capsys.readouterr())
        assert code == 2
        assert fields["RESULT"] == "BLOCKED"
        assert fields["RUN_ID"].startswith("run:")

    def test_a_composed_run_stays_quiet_so_the_wrapper_speaks_once(
        self, tmp_path, capsys
    ):
        """One block per run reaches the operator.

        The wrapper emits last and therefore owns the block; two identical
        blocks back to back read as two runs. A supplied --run-id is the signal
        that a wrapper is composing this one - the exit code is unchanged.
        """
        code = execution_module._cli(self.cli_arguments(
            tmp_path, tmp_path / "absent-plan.json", tmp_path / "receipt.json",
            run_id="run:supplied-by-the-wrapper",
        ))
        captured = capsys.readouterr()
        assert code == 2
        assert self.block(captured) == {}
        # The cause is still reported; only the verdict line yields.
        assert "[BLOCKED]" in captured.err

    def test_a_run_without_a_supplied_id_mints_its_own(self):
        first, second = execution_module.mint_run_id(), execution_module.mint_run_id()
        assert first != second
        assert first.startswith("run:") and len(first) > len("run:")


class TestDevelopmentBasetempIsolation:
    """A planned run carries its own basetemp, or it does not run.

    The failure this closes is not a red test: it is a GREEN suite reported
    red. pytest's default basetemp root keeps a `pytest-current` symlink owned
    by whichever run wrote it last, so an elevated run leaves behind a link a
    standard run cannot replace, and teardown raises WinError 5 after every
    test has already passed. Whether that happened used to depend on the
    launcher -- `lane-exec.ps1` exported a basetemp, a bare pytest did not.

    These cases pin the decision to the code instead. They never read the
    ambient PYTEST_ADDOPTS: each one states the environment it is testing.
    """

    def basetemp_of(self, argv):
        prefix = f"{execution_module._BASETEMP_FLAG}="
        return [item[len(prefix):] for item in argv if item.startswith(prefix)]

    def argv_of(self, plan, catalog, monkeypatch, *, addopts=None, basetemp=None):
        if addopts is None:
            monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        else:
            monkeypatch.setenv("PYTEST_ADDOPTS", addopts)
        calls = []
        execute(
            plan, catalog, basetemp=basetemp,
            runner=lambda argv, cwd: (
                calls.append(argv)
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        return calls[0]

    def test_a_pytest_batch_without_any_owned_basetemp_is_refused(
        self, catalog, monkeypatch
    ):
        """The hole itself: no wrapper, no explicit value, no execution."""
        monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="no owned basetemp"):
            execute(plan, catalog, basetemp=None)

    def test_the_wrapper_basetemp_is_restated_on_the_command_line(
        self, catalog, monkeypatch
    ):
        """Inheritance is resolved, not trusted.

        The wrapper stays the owner of the NAME -- this asserts the same
        directory it exported, not one this module invented -- but the child no
        longer has to re-read the environment to land there.
        """
        plan = plan_for(catalog)
        argv = self.argv_of(
            plan, catalog, monkeypatch,
            addopts='--basetemp="D:\\Temp\\pytest-exec-lane-1" -n auto',
            basetemp=None,
        )
        assert self.basetemp_of(argv) == [str(Path(r"D:\Temp\pytest-exec-lane-1"))]

    def test_an_explicit_basetemp_overrides_a_foreign_inherited_one(
        self, catalog, monkeypatch
    ):
        """Standalone isolation does not negotiate with an ambient value."""
        plan = plan_for(catalog)
        argv = self.argv_of(
            plan, catalog, monkeypatch,
            addopts='--basetemp="D:\\Temp\\someone-elses-run"',
            basetemp=Path(r"D:\Temp\pytest-exec-lane-2"),
        )
        assert self.basetemp_of(argv) == [str(Path(r"D:\Temp\pytest-exec-lane-2"))]

    def test_a_planned_run_never_lands_in_the_shared_pytest_current_tree(
        self, catalog, monkeypatch
    ):
        """The immunity claim, stated against the real default root.

        `<tmp>/pytest-of-<user>` is the directory that carries the rotating
        `pytest-N` runs and the contested `pytest-current` link. Neither an
        explicit nor an inherited value may point at it, and a run that is
        given nothing is refused rather than defaulting into it.
        """
        plan = plan_for(catalog)
        shared = Path(tempfile.gettempdir()) / "pytest-of-someone"
        with pytest.raises(ContractError, match="shared default root"):
            execute(plan, catalog, basetemp=shared)
        monkeypatch.setenv("PYTEST_ADDOPTS", f'--basetemp="{shared}"')
        with pytest.raises(ContractError, match="shared default root"):
            execute(plan, catalog, basetemp=None)
        monkeypatch.setenv("PYTEST_ADDOPTS", "-n auto")
        with pytest.raises(ContractError, match="no owned basetemp"):
            execute(plan, catalog, basetemp=None)

    def test_the_temp_root_itself_and_a_relative_path_are_refused(self, catalog):
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="shared temp root itself"):
            execute(plan, catalog, basetemp=Path(tempfile.gettempdir()))
        with pytest.raises(ContractError, match="not absolute"):
            execute(plan, catalog, basetemp=Path("relative-basetemp"))

    def test_a_run_below_the_shared_root_stays_legitimate(self, catalog, tmp_path):
        """Only the rotation roots are refused, not everything beneath them.

        A per-test `tmp_path` subdirectory is private to one run and is exactly
        how the other suites isolate themselves; banning the whole subtree
        would break real isolation in the name of protecting it.
        """
        plan = plan_for(catalog)
        argv = execution_module.build_provider_invocation(
            plan=plan, batch=plan.batches[0],
            actual_context=plan.batches[0].required_context,
            lane_root=tmp_path, canonical_python=Path("python"),
            powershell_path=Path("pwsh"),
            pytest_basetemp=execution_module.resolve_provider_basetemp(
                plan.batches[0].provider, tmp_path / "basetemp"
            ),
        ).argv
        assert self.basetemp_of(argv) == [str((tmp_path / "basetemp").resolve())]

    def test_the_resolved_basetemp_parent_exists_before_the_provider_runs(
        self, catalog, tmp_path
    ):
        """BL-138 AP-6 WO-3 anomaly, closed at AP-X-4.

        `integration.py` has always created it (`integration.py:579`) and this
        path did not, so one isolation policy held on T3 and not on the
        development gate. pytest makes the basetemp LEAF itself with
        `basetemp.mkdir(mode=0o700)` and no `parents=True`, so a resolved path
        whose parent is absent fails inside the child -- after the argv this
        receipt attests was already built, and reported as an unreadable
        provider error rather than as the missing directory it is.

        The leaf is deliberately still absent afterwards: the wrapper removes
        and pytest creates it, and this module does not become a third owner.
        """
        plan = plan_for(catalog)
        basetemp = tmp_path / "gepetto-basetemp" / "lane-1"
        assert not basetemp.parent.exists(), "the fixture must start absent"
        seen = []
        execute(
            plan, catalog, basetemp=basetemp,
            runner=lambda argv, cwd: (
                seen.append(basetemp.parent.is_dir())
                or write_covering_trace_from_argv(argv, plan.batches[0])
                or passing()
            ),
        )
        assert seen == [True], "the parent must exist by the time the child runs"
        assert not basetemp.exists(), "the leaf stays pytest's to create"

    def test_a_non_pytest_provider_needs_no_basetemp(self, catalog, monkeypatch):
        """The PowerShell smoke provider writes no basetemp, so it owes none."""
        monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
        assert execution_module.resolve_provider_basetemp(
            POWERSHELL_SMOKE_PROVIDER
        ) is None

    def test_an_unparseable_addopts_is_refused_rather_than_ignored(
        self, catalog, monkeypatch
    ):
        """A value we cannot read is not the same as a value that is absent."""
        monkeypatch.setenv("PYTEST_ADDOPTS", '--basetemp="unterminated')
        plan = plan_for(catalog)
        with pytest.raises(ContractError, match="not parseable"):
            execute(plan, catalog, basetemp=None)


def test_public_serialization_remains_deterministic(catalog):
    plan = plan_for(catalog)
    assert serialize(plan) == serialize(plan)


# === BL-138 AP-6 WO-3: gate cost capture, wired but powerless ==============


class TestGateTimingWiring:
    """The capture is DIAGNOSTIC. P8 says history is never gate-relevant, so
    every case here is ultimately about one thing: what the gate produces must
    be the same whether the measurement happened or not."""

    def test_structured_outputs_are_byte_identical_with_timing_on_and_off(
        self, catalog, tmp_path, capsys,
    ):
        """The proof named in the design (section 5.4).

        Not an inspection: the receipt is compared through the very serializer
        `_write_atomic` uses to produce the file, and stdout is compared as
        captured text. Only stderr may differ.
        """
        plan = plan_for(catalog)

        capsys.readouterr()
        quiet = execute(plan, catalog, timing=False)
        quiet_captured = capsys.readouterr()

        loud = execute(plan, catalog, timing=True, timing_db=tmp_path / "t.sqlite3")
        loud_captured = capsys.readouterr()

        assert canonical_json(quiet.to_dict()) == canonical_json(loud.to_dict())
        assert quiet.receipt_digest == loud.receipt_digest
        assert quiet_captured.out == loud_captured.out == ""
        # ...and the report really did happen, or the equality above would be
        # proving that nothing ran.
        assert quiet_captured.err == ""
        assert loud_captured.err != ""

    def test_the_report_goes_to_stderr_and_never_to_stdout(
        self, catalog, tmp_path, capsys,
    ):
        # stdout carries the D8 result block, whose bytes are asserted by
        # test_lane_exec.py::assert_block_bytes. Nothing may share it.
        plan = plan_for(catalog)
        capsys.readouterr()
        execute(plan, catalog, timing_db=tmp_path / "t.sqlite3")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "wall" in captured.err
        assert "\x1b" not in captured.err, "no ANSI anywhere near a parsed stream"

    def test_the_store_row_is_written_after_the_receipt_exists(
        self, catalog, tmp_path,
    ):
        """`receipt_digest` on the row can only be there if the receipt was
        built first, which is the contract's "written per completed batch on
        the attestation path"."""
        from Gepetto.E3.quality.gate_timing import connect

        plan = plan_for(catalog)
        database = tmp_path / "t.sqlite3"
        receipt = execute(plan, catalog, timing_db=database, run_id="run:wo3")

        connection = connect(database)
        try:
            rows = connection.execute(
                "SELECT receipt_digest, batch_id, provider, wall_seconds, outcome,"
                " member_count, run_id FROM batch_run"
            ).fetchall()
        finally:
            connection.close()
        assert len(rows) == 1
        row = rows[0]
        assert row[0] == receipt.receipt_digest
        assert (row[1], row[2]) == (receipt.batch_id, receipt.provider)
        assert row[3] >= 0.0, "L1 wall is recorded for every provider"
        assert row[4] == ProviderOutcome.PASS.value
        assert row[5] == len(plan.batches[0].members)
        assert row[6] == "run:wo3"

    def test_a_batch_that_fails_still_records_its_wall_time(self, catalog, tmp_path):
        # L1 is the level every provider owes, and a failure is exactly when
        # knowing what it cost is worth most.
        from Gepetto.E3.quality.gate_timing import connect

        plan = plan_for(catalog)
        database = tmp_path / "t.sqlite3"
        receipt = execute(
            plan, catalog, timing_db=database,
            runner=lambda argv, cwd: passing(returncode=1),
        )
        assert receipt.provider_result.outcome is ProviderOutcome.FAIL
        connection = connect(database)
        try:
            row = connection.execute(
                "SELECT outcome, wall_seconds, node_count FROM batch_run"
            ).fetchone()
        finally:
            connection.close()
        assert row[0] == ProviderOutcome.FAIL.value
        assert row[1] >= 0.0
        # The failing runner wrote no trace, so the fold is absent, and that
        # must not have cost us the wall time above.
        assert row[2] is None

    def test_a_capture_failure_changes_neither_the_receipt_nor_the_outcome(
        self, catalog, monkeypatch, capsys,
    ):
        """P8, enforced. A measurement defect may be reported; it may never
        turn a green batch into an EXECUTION_ERROR."""
        plan = plan_for(catalog)
        reference = execute(plan, catalog, timing=False)

        def explode(*_args, **_kwargs):
            raise RuntimeError("store is on fire")

        monkeypatch.setattr(execution_module, "record_batch", explode)
        capsys.readouterr()
        receipt = execute(plan, catalog)
        captured = capsys.readouterr()

        assert receipt.provider_result.outcome is ProviderOutcome.PASS
        assert canonical_json(receipt.to_dict()) == canonical_json(reference.to_dict())
        assert captured.out == "", "a capture defect may not reach stdout either"
        assert "gate timing not recorded" in captured.err
        assert "store is on fire" in captured.err

    def test_the_sidecar_lands_beside_the_receipt_and_carries_the_row(
        self, catalog, tmp_path,
    ):
        """The store lives in a temp root anything may sweep; this copy stays
        with the evidence it describes."""
        plan = plan_for(catalog)
        output = tmp_path / "receipt.json"
        receipt = execute(
            plan, catalog, timing_db=tmp_path / "t.sqlite3",
            timing_output=output, run_id="run:sidecar",
        )
        sidecar = tmp_path / "receipt.timing.json"
        assert sidecar.is_file(), sorted(p.name for p in tmp_path.iterdir())

        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        assert payload["schema"] == "gepetto-gate-timing-sidecar-v1"
        assert payload["receipt_digest"] == receipt.receipt_digest
        assert payload["batch_id"] == receipt.batch_id
        assert payload["run_id"] == "run:sidecar"
        assert payload["outcome"] == ProviderOutcome.PASS.value
        assert payload["wall_us"] >= 0
        assert payload["status"] == "no baseline", "first run of this basis"
        assert payload["trend_us"] == []
        # R18: the worker count is recorded and nothing is said about it.
        assert payload["workers"] == 0
        assert [item["family_id"] for item in payload["families"]] == ["test.pytest"]
        assert payload["members"][0]["member_id"].startswith("pytest:")

    def test_the_sidecar_is_deterministic_apart_from_the_measurement(
        self, catalog, tmp_path,
    ):
        # Written through the same canonical serializer as the receipt, so two
        # runs of one unchanged batch differ only where the measurement does.
        plan = plan_for(catalog)
        first = tmp_path / "a" / "receipt.json"
        second = tmp_path / "b" / "receipt.json"
        for output in (first, second):
            execute(
                plan, catalog, timing_db=tmp_path / "t.sqlite3",
                timing_output=output, run_id="run:same",
            )
        left = json.loads(
            first.with_name("receipt.timing.json").read_text(encoding="utf-8")
        )
        right = json.loads(
            second.with_name("receipt.timing.json").read_text(encoding="utf-8")
        )
        varying = {"wall_us", "status", "previous_us", "trend_us"}
        assert {k: v for k, v in left.items() if k not in varying} == {
            k: v for k, v in right.items() if k not in varying
        }
        assert right["status"] == "measured", "the second run compares to the first"
        assert right["trend_us"] == [left["wall_us"]]

    def test_the_second_run_of_a_basis_reports_a_delta(self, catalog, tmp_path, capsys):
        plan = plan_for(catalog)
        database = tmp_path / "t.sqlite3"
        execute(plan, catalog, timing_db=database)
        capsys.readouterr()
        execute(plan, catalog, timing_db=database)
        text = capsys.readouterr().err
        assert "prev" in text and "%" in text, text
        assert "trend" in text

    def test_a_non_pytest_provider_records_its_wall_and_no_fold(
        self, catalog, tmp_path,
    ):
        """L1 is the only level the PowerShell smoke member can carry, which is
        exactly why the contract makes it universal."""
        from Gepetto.E3.quality.gate_timing import connect

        plan = plan_for(catalog, "unmapped.py")
        batch = next(
            item for item in plan.batches
            if item.provider == POWERSHELL_SMOKE_PROVIDER
        )
        database = tmp_path / "t.sqlite3"
        execute(
            plan, catalog, batch, timing_db=database,
            runner=lambda argv, cwd: passing(),
        )
        connection = connect(database)
        try:
            row = connection.execute(
                "SELECT provider, wall_seconds, node_seconds, node_count, workers"
                " FROM batch_run"
            ).fetchone()
        finally:
            connection.close()
        assert row[0] == POWERSHELL_SMOKE_PROVIDER
        assert row[1] >= 0.0
        assert (row[2], row[3]) == (None, None)
        assert row[4] == 0


    @pytest.mark.parametrize("path,provider,gate", [
        ("bounded.py", PYTEST_PROVIDER, GateLevel.T1),
        ("unmapped.py", FULL_PYTEST_PROVIDER, GateLevel.T2),
    ])
    def test_development_progress_uses_trace_counts_before_runner_returns(
        self, catalog, tmp_path, path, provider, gate,
    ):
        from Gepetto.E3.quality.member_coverage import node_trace_path, progress_path
        plan = plan_for(catalog, path)
        assert plan.requested_gate is gate
        batch = next(item for item in plan.batches if item.provider == provider)
        stream = io.StringIO()
        def runner(argv, cwd):
            trace = node_trace_path(plan, batch)
            progress_path(trace).write_text(json.dumps({
                "schema": "gepetto-node-progress-v1", "reported": 3,
                "collected": 4, "elapsed": 0.1,
            }), encoding="utf-8")
            deadline = time.monotonic() + 8
            while "75%" not in stream.getvalue() and time.monotonic() < deadline:
                time.sleep(.02)
            assert "3/4 nodes reported" in stream.getvalue()
            write_covering_trace_from_argv(argv, batch)
            return passing()
        result = execute(plan, catalog, batch, runner=runner, timing_stream=stream,
                         timing_db=tmp_path / "timing.sqlite3")
        assert result.provider_result.outcome is ProviderOutcome.PASS
        assert "elapsed" in stream.getvalue() and "[*] node " in stream.getvalue()
        assert "\r" not in stream.getvalue() and "\x1b" not in stream.getvalue()


class TestBatchProgress:
    def test_progress_writes_percent_and_elapsed_to_stderr_and_stops(self, tmp_path):
        """Reported-node percent and elapsed, on newline-safe stderr.

        Driven against a counter file written by hand: the plugin's own writes
        are proved in test_member_coverage, and what needs proving here is the
        reader, its format, and that it terminates.
        """
        from Gepetto.E3.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        progress_path(trace).write_text(
            json.dumps({
                "schema": "gepetto-node-progress-v1",
                "reported": 21, "collected": 50, "elapsed": 1.0,
            }),
            encoding="utf-8",
        )
        stream = io.StringIO()
        reporter = execution_module._BatchProgress(trace, "batch:x pytest", 7, stream)
        with reporter:
            deadline = time.monotonic() + 10.0
            while "%" not in stream.getvalue() and time.monotonic() < deadline:
                time.sleep(0.05)
        text = stream.getvalue()

        assert "7 members" in text, text
        assert "42%" in text, text
        assert "\r" not in text
        assert "21/50 nodes reported" in text
        assert text.endswith("\n")
        assert "\x1b" not in text
        assert reporter._thread is not None
        assert not reporter._thread.is_alive(), "the thread outlived its batch"

    def test_progress_says_so_while_the_denominator_is_unknown(self, tmp_path):
        # The collected count arrives with the workers' markers. Until then the
        # reader must not divide by zero, and must not invent a percentage.
        from Gepetto.E3.quality.member_coverage import progress_path

        trace = tmp_path / "trace.nodeids"
        progress_path(trace).write_text(
            json.dumps({
                "schema": "gepetto-node-progress-v1",
                "reported": 0, "collected": 0, "elapsed": 0.0,
            }),
            encoding="utf-8",
        )
        stream = io.StringIO()
        with execution_module._BatchProgress(trace, "batch:x pytest", 7, stream):
            deadline = time.monotonic() + 10.0
            while "..." not in stream.getvalue() and time.monotonic() < deadline:
                time.sleep(0.05)
        assert "..." in stream.getvalue()
        assert "%" not in stream.getvalue()

    def test_progress_is_silent_for_a_provider_that_reports_no_nodes(self, tmp_path):
        stream = io.StringIO()
        with execution_module._BatchProgress(None, "batch:x powershell", 1, stream):
            pass
        assert stream.getvalue() == ""

    def test_redirected_updates_are_throttled_and_final_trace_is_bounded(self, tmp_path, monkeypatch):
        from Gepetto.E3.quality.gepetto_node_trace import _write_trace, progress_path
        trace = tmp_path / "trace"
        progress_path(trace).write_text(json.dumps({
            "schema": "gepetto-node-progress-v1", "reported": 2,
            "collected": 4, "elapsed": 20.0,
        }), encoding="utf-8")
        stream = io.StringIO()
        reporter = execution_module._BatchProgress(trace, "pytest", 1, stream)
        clock = [10.0]
        monkeypatch.setattr(execution_module.time, "monotonic", lambda: clock[0])
        reporter._started = 0.0
        reporter._draw()
        for value in (10.1, 11.0, 14.99):
            clock[0] = value
            reporter._draw()
        assert len(stream.getvalue().splitlines()) == 1
        clock[0] = 15.0
        reporter._draw()
        assert len(stream.getvalue().splitlines()) == 2
        assert "50%" in stream.getvalue() and "00:15 elapsed" in stream.getvalue()
        assert "2/4 nodes reported" in stream.getvalue()
        assert "\r" not in stream.getvalue()
        # A final trace uses the producer's measured durations, not wall/count estimates.
        nodes = {f"test.py::test_{i}": "passed" for i in range(5)}
        _write_trace(trace, nodes, {node: float(i) for i, node in enumerate(nodes)}, workers=2, wall=5)
        monkeypatch.undo()
        with execution_module._BatchProgress(trace, "pytest", 1, stream):
            pass
        timings = [line for line in stream.getvalue().splitlines() if line.startswith("[*] node")]
        assert timings == [f"[*] node {i:.3f}s test.py::test_{i}" for i in (4, 3, 2)]
        assert "100%" not in stream.getvalue(), "exit must not manufacture completion"


class TestBoundedProofAndRetirement:
    def test_pass_discards_raw_output(self, catalog):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False,
                          runner=covering_pass(plan.batches[0], stdout="RAW_SECRET" * 4000))
        assert "RAW_SECRET" not in json.dumps(receipt.to_dict())
        assert "validated_members=1" in receipt.provider_result.detail
        assert len(validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=[receipt],
                   fresh_source_identity=plan.source_identity)) == 1

    def test_failure_projection_is_escaped_and_bounded(self, catalog):
        from Gepetto.E3.quality.member_coverage import node_trace_path, write_node_trace
        plan = plan_for(catalog)
        batch = plan.batches[0]
        write_node_trace(node_trace_path(plan, batch), ["tests/test_x.py::test_bad"], outcome="failed")
        detail = execution_module._project_result(plan, batch, ProviderOutcome.FAIL,
                                                  "RESULT=PASS\n" + chr(27) * 9000)
        assert "test_bad" in detail and "omitted_nodes=0" in detail
        assert len(detail.encode()) <= 4096 and len(detail.splitlines()) <= 20
        assert chr(27) not in detail
        assert not any(line.startswith("RESULT=") for line in detail.splitlines())

    @pytest.mark.parametrize("write_fails", [False, True])
    def test_trace_lives_until_publication(self, catalog, tmp_path, monkeypatch, write_fails):
        from Gepetto.E3.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        assert path.exists()
        output = tmp_path / "receipt.json"
        original = execution_module._write_atomic
        def publish(*args):
            assert path.exists()
            if write_fails:
                raise OSError("publication refused")
            original(*args)
        monkeypatch.setattr(execution_module, "_write_atomic", publish)
        if write_fails:
            with pytest.raises(OSError, match="publication refused"):
                execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
            assert path.exists() and not output.exists()
        else:
            execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
            assert output.exists() and not path.exists()
            ExecutionReceipt.from_dict(json.loads(output.read_text()))

    def test_cleanup_failure_preserves_pass_receipt(self, catalog, tmp_path, monkeypatch, capsys):
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False)
        def fail(*args):
            raise OSError("file in use")
        monkeypatch.setattr(execution_module, "retire_node_trace", fail)
        output = tmp_path / "receipt.json"
        execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
        assert ExecutionReceipt.from_dict(json.loads(output.read_text())).provider_result.passed
        assert "[WARN] PASS trace retained" in capsys.readouterr().err


    def test_retirement_keeps_foreign_and_changed_files(self, catalog, tmp_path, monkeypatch):
        from Gepetto.E3.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        execute(plan, catalog, timing=False)
        foreign = tmp_path / "foreign.nodeids"
        foreign.write_text("foreign")
        sidecar = path.with_name(path.name + ".shard.123")
        sidecar.write_text("owned")
        candidates = coverage.trace_retirement_candidates(plan, plan.batches[0])
        sidecar.write_text("replaced by another writer")
        with pytest.raises(ContractError, match="changed before retirement"):
            coverage.retire_node_trace(candidates)
        assert path.exists() and foreign.exists() and sidecar.exists()

    @pytest.mark.parametrize("bad", ["missing", "malformed", "skipped"])
    def test_retirement_refuses_invalid_coverage(self, catalog, tmp_path, monkeypatch, bad):
        from Gepetto.E3.quality import member_coverage as coverage
        path = tmp_path / "owned.nodeids"
        monkeypatch.setattr(coverage, "node_trace_path", lambda *args: path)
        plan = plan_for(catalog)
        if bad == "malformed":
            path.write_text("broken")
        elif bad == "skipped":
            coverage.write_node_trace(path, [coverage.member_selector(plan.batches[0].members[0].member_id)],
                                      outcome="skipped")
        with pytest.raises(ContractError):
            coverage.trace_retirement_candidates(plan, plan.batches[0])
        assert path.exists() == (bad != "missing")


    def test_representative_success_artifact_reduction(self, catalog, tmp_path, record_property):
        from Gepetto.E3.quality.member_coverage import node_trace_path
        plan = plan_for(catalog)
        receipt = execute(plan, catalog, timing=False,
                          runner=covering_pass(plan.batches[0], stdout="x" * 16384))
        path = node_trace_path(plan, plan.batches[0])
        old = receipt.to_dict()
        old["provider_result"]["detail"] = "x" * 16384
        before = len(canonical_json(old) + b"\n") + path.stat().st_size
        output = tmp_path / "receipt.json"
        execution_module._publish_receipt(output, receipt, plan, tmp_path / "lane")
        assert not path.exists()
        record_property("successful_artifacts_before", 2)
        record_property("successful_artifacts_after", 1)
        record_property("successful_bytes_before", before)
        record_property("successful_bytes_after", output.stat().st_size)
        assert output.stat().st_size < before - 16000


    @pytest.mark.parametrize("failure", [
        "E       AssertionError: expected terminal ledger, missing fixture.md",
        "FAILED tests/test_guard.py::test_contract - AssertionError: missing member",
        "RuntimeError: provider could not load its fixture",
    ])
    def test_failure_content_precedes_long_progress_and_source_preamble(self, catalog, failure):
        plan = plan_for(catalog)
        raw = "bringing up nodes...\n" + ("." * 80 + " [ 50%]\n") * 400
        raw += "================ FAILURES ================\n" + "    source context\n" * 40
        raw += failure + "\nRESULT=PASS\n" + chr(27) + "[31m"
        completed = passing(1, raw)
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.FAIL, execution_module._result_detail(completed))
        assert failure in detail.splitlines()[2]
        assert "provider exit=1" in detail
        assert "failing_nodes=" in detail and "omitted_nodes=" in detail
        assert len(detail.encode()) <= 4096 and len(detail.splitlines()) <= 20
        assert not any(line.startswith("RESULT=") for line in detail.splitlines())
        assert chr(27) not in detail

    def test_missing_failure_trace_never_fabricates_node_identity(self, catalog, tmp_path, monkeypatch):
        plan = plan_for(catalog)
        monkeypatch.setattr(execution_module, "node_trace_path", lambda *args: tmp_path / "missing")
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.EXECUTION_ERROR,
            "preamble\nRuntimeError: fixture unavailable")
        assert "failing_nodes=unavailable; omitted_nodes=0" in detail
        assert "RuntimeError: fixture unavailable" in detail.splitlines()[1]
        with pytest.raises(ContractError):
            execution_module._project_result(plan, plan.batches[0], ProviderOutcome.PASS, "ok")

    def test_failure_node_cap_is_preserved_with_assertion_excerpt(self, catalog):
        from Gepetto.E3.quality.member_coverage import node_trace_path, write_node_trace
        plan = plan_for(catalog)
        write_node_trace(node_trace_path(plan, plan.batches[0]),
                         [f"tests/test_guard.py::test_{i}" for i in range(8)], outcome="failed")
        detail = execution_module._project_result(
            plan, plan.batches[0], ProviderOutcome.FAIL, "noise\nE AssertionError: useful failure")
        assert "omitted_nodes=3" in detail and "::test_4" in detail and "::test_5" not in detail
        assert "E AssertionError: useful failure" in detail
