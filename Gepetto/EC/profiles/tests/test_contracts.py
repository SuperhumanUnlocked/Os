# ---
# Header_Standard: "V1.4"
# Title: "Profile Contract Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles.Tests"
# FilePath: "Gepetto/EC/profiles/tests/test_contracts.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The trigger seam's vocabulary: ClientSyncStatus stays in step with the
#   deploy port's D8 classes, the aggregate and leg vocabularies stay apart,
#   and a returned report cannot be edited after the fact.
# DocID: "0c8d9e0f1a2b345678901234567cd0c8"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Profiles", "Gepetto.EC.DeviceAgents"]
# DependsOn: ["pip:pytest", "Gepetto.EC.Profiles"]
# ---

"""The vocabulary, and the one drift that would break the reconciler silently.

`reconcile_client` converts the deploy port's status **verbatim**:
`ClientSyncStatus(outcome.status)`. That is a deliberate refusal to re-judge
what only the port witnessed — and it means a class added to `deploy.ops`
without a matching member here raises `ValueError` deep inside a
reconciliation, on the one path that is hardest to reach in a test: a real
device in an unusual state. The first test below is that guard, and it is the
reason this file exists.
"""
from __future__ import annotations

import dataclasses

import pytest

from Gepetto.EC.device_agents.deploy import ops
from Gepetto.EC.profiles.contracts import (
    ClientSyncResult,
    ClientSyncStatus,
    ProfileSyncResult,
    ProfileSyncStatus,
)

# The D8 primitive result classes, named on the port itself (F2). Read off the
# module rather than restated, so this list cannot drift from the source.
_DEPLOY_CLASSES = (
    ops.ACTIVATED,
    ops.UNCHANGED,
    ops.UNREACHABLE,
    ops.DEPLOYMENT_BUSY,
    # BL-152 AP-3B. A port class even though no remote call is made: the port
    # is what holds the device lock, so it is the only layer that can know it
    # was already held.
    ops.DEPLOY_IN_PROGRESS,
    ops.INVALID_RELEASE_ROLLED_BACK,
    ops.ROLLBACK_FAILED,
    ops.ACTIVATION_UNVERIFIED,
)


class TestVocabularyStaysInStepWithTheDeployPort:
    @pytest.mark.parametrize("deploy_class", _DEPLOY_CLASSES)
    def test_every_deploy_class_is_a_client_status(self, deploy_class):
        """A class the port can return and this enum cannot hold becomes a
        ValueError inside a live reconciliation, against a real device, in the
        state that is hardest to reproduce. Caught here instead."""
        assert ClientSyncStatus(deploy_class)

    def test_the_reconcilers_own_classes_are_not_deploy_classes(self):
        """These are decided BEFORE the port is entered at all — the
        reconciler has not called it and will not. If one of them ever came
        back from the port it would mean the port had answered a question it
        was never asked.

        The line is who decides, not whether a remote call happened:
        `DEPLOY_IN_PROGRESS` also means no call was made, and it is a port
        class because the port is what holds the lock and therefore the only
        layer that can observe it held.
        """
        local = {
            ClientSyncStatus.UNBOUND,
            ClientSyncStatus.REFUSED,
            ClientSyncStatus.PROVISIONING_REQUIRED,
            ClientSyncStatus.PROFILE_COMPLETION_REQUIRED,
            ClientSyncStatus.ROOT_NOT_EXTERNAL,
            ClientSyncStatus.NOT_STATE_ROOT_REGISTRY,
            ClientSyncStatus.FAILED,
        }
        assert not {s.value for s in local} & set(_DEPLOY_CLASSES)

    def test_the_two_sets_together_are_the_whole_enum(self):
        """No third category can appear unnoticed: every member is either a
        deploy class carried through, or one decided by the reconciler."""
        accounted = set(_DEPLOY_CLASSES) | {
            ClientSyncStatus.UNBOUND.value,
            ClientSyncStatus.REFUSED.value,
            ClientSyncStatus.PROVISIONING_REQUIRED.value,
            ClientSyncStatus.PROFILE_COMPLETION_REQUIRED.value,
            ClientSyncStatus.ROOT_NOT_EXTERNAL.value,
            ClientSyncStatus.NOT_STATE_ROOT_REGISTRY.value,
            ClientSyncStatus.FAILED.value,
        }
        assert {s.value for s in ClientSyncStatus} == accounted


class TestAggregateAndLegVocabulariesStayApart:
    def test_degraded_is_not_a_leg_result(self):
        """D8 in one assertion: "DEGRADED is an AP-3 aggregate, never a leg
        result". A single enum spanning both would let a reconciler write
        DEGRADED against one client, which reads as a fact about that device
        when it is really a fact about the run."""
        assert "DEGRADED" not in {s.value for s in ClientSyncStatus}
        assert ProfileSyncStatus.DEGRADED.value == "DEGRADED"

    def test_synced_is_not_a_leg_result_either(self):
        """The aggregate says the run converged something; a leg says what
        happened to one device, and ACTIVATED is the specific fact."""
        assert "SYNCED" not in {s.value for s in ClientSyncStatus}

    def test_the_combined_failure_is_aggregate_only(self):
        """`REGISTRY_COMMITTED_PROFILE_SYNC_FAILED` says two things at once --
        the row is committed AND the sync did not complete. Neither half is a
        property of a single client."""
        assert "REGISTRY_COMMITTED_PROFILE_SYNC_FAILED" not in {
            s.value for s in ClientSyncStatus
        }


class TestConverged:
    @pytest.mark.parametrize(
        "status, converged",
        [
            (ClientSyncStatus.ACTIVATED, True),
            (ClientSyncStatus.UNCHANGED, True),
            # Not converged and not a failure: there is no device to be in any
            # state. The aggregate counts it as acceptable; that is a different
            # question, answered elsewhere.
            (ClientSyncStatus.UNBOUND, False),
            (ClientSyncStatus.REFUSED, False),
            (ClientSyncStatus.PROVISIONING_REQUIRED, False),
            # Degrading, and still not converged: nothing was generated, so
            # the device holds whatever it held before.
            (ClientSyncStatus.PROFILE_COMPLETION_REQUIRED, False),
            (ClientSyncStatus.ROOT_NOT_EXTERNAL, False),
            (ClientSyncStatus.UNREACHABLE, False),
            (ClientSyncStatus.DEPLOYMENT_BUSY, False),
            (ClientSyncStatus.ACTIVATION_UNVERIFIED, False),
            (ClientSyncStatus.INVALID_RELEASE_ROLLED_BACK, False),
            (ClientSyncStatus.ROLLBACK_FAILED, False),
            (ClientSyncStatus.FAILED, False),
        ],
    )
    def test_only_a_device_in_the_declared_state_counts(self, status, converged):
        assert status.converged is converged

    def test_an_unverified_activation_is_never_converged(self):
        """Treating it as success is how an unverified activation becomes an
        unnoticed one (R25)."""
        assert ClientSyncStatus.ACTIVATION_UNVERIFIED.converged is False


class TestClientSyncResult:
    def test_a_leg_that_never_reached_a_device_reports_no_phase(self):
        leg = ClientSyncResult("internal_2", ClientSyncStatus.UNBOUND)
        assert leg.deployed is False

    def test_a_leg_that_reached_one_names_the_phase_it_got_to(self):
        leg = ClientSyncResult(
            "internal_2", ClientSyncStatus.UNREACHABLE, phase="transfer",
        )
        assert leg.deployed is True

    def test_a_leg_is_frozen(self):
        """A leg is a report of what happened, not a mutable accumulator: a
        caller that could edit one could rewrite a device's outcome after the
        fact and the aggregate would no longer follow from its parts."""
        leg = ClientSyncResult("internal_2", ClientSyncStatus.UNBOUND)
        with pytest.raises(dataclasses.FrozenInstanceError):
            leg.status = ClientSyncStatus.ACTIVATED

    def test_the_defaults_describe_a_leg_that_did_nothing(self):
        leg = ClientSyncResult("internal_2", ClientSyncStatus.UNBOUND)
        assert leg.profile_bundle_id == ""
        assert leg.profile_ids == ()
        assert leg.refusals == ()
        assert leg.detail == ""


class TestProfileSyncResult:
    def test_per_client_cannot_be_edited_after_the_reconciler_returned_it(self):
        result = ProfileSyncResult(
            ProfileSyncStatus.DEGRADED,
            {"internal_2": ClientSyncStatus.UNREACHABLE},
        )
        with pytest.raises(TypeError):
            result.per_client["internal_0"] = ClientSyncStatus.ACTIVATED

    def test_the_clients_detail_is_optional_and_empty_by_default(self):
        """The write path builds a result without running a reconciliation --
        a raising hook has legs to report statuses for but no evidence behind
        them."""
        assert ProfileSyncResult(ProfileSyncStatus.UNCHANGED).clients == ()

    def test_ok_is_true_only_for_a_converged_run(self):
        assert ProfileSyncResult(ProfileSyncStatus.SYNCED).ok is True
        assert ProfileSyncResult(ProfileSyncStatus.UNCHANGED).ok is True
        assert ProfileSyncResult(ProfileSyncStatus.DEGRADED).ok is False
        assert ProfileSyncResult(ProfileSyncStatus.FAILED).ok is False

    def test_a_status_is_comparable_against_its_wire_value(self):
        """`str`-valued so a log line, a JSON report and a literal comparison
        all agree without a caller remembering to take `.value`."""
        assert ClientSyncStatus.UNBOUND == "UNBOUND"
        assert ProfileSyncStatus.DEGRADED == "DEGRADED"
