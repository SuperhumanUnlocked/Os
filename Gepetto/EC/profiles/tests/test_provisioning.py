# ---
# Header_Standard: "V1.4"
# Title: "Provisioning Classification Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Profiles.Tests"
# FilePath: "Gepetto/EC/profiles/tests/test_provisioning.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   PROVISIONING_REQUIRED (BL-050 AP-3 WO-3-B2b): a fresh host missing only
#   per-host facts degrades (exit 2) instead of failing startup, while any real
#   evidence gap stays REFUSED (exit 3). Neither reaches a device.
# DocID: "2eaf0b1c2d3e456789012345678ef2ea"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Profiles", "Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest", "Gepetto.EC.Profiles", "Gepetto.EC.Registry"]
# ---

"""The line between an ABSENCE and a DEFECT, and who fixes which.

All three outcomes are a refused release and none reaches a device, so on the
wire they look identical. What differs is what the operator must do, and
therefore whether a boot may continue:

    PROVISIONING_REQUIRED   set a port, choose a KV budget. Every fresh
                            MainHost is in this state by construction, so
                            exit 3 would fail the first boot of every host
                            on the one condition a first boot is guaranteed
                            to have.
    PROFILE_COMPLETION_     the same kind of absence, on a column of the row
    REQUIRED                rather than of the host: a row staged by
                            `add-instance` and not yet finished. Also the
                            normal intermediate state of a two-step write,
                            and as exit 3 it stopped the next boot of the
                            whole MainHost over work nobody had started
                            (BL-152 F152-22).
    REFUSED                 something is WRONG, not merely absent — an
                            unsupported runtime, a name collision, a script
                            column naming a file that will not exist. No
                            amount of waiting or host setup supplies it.

So the CODE decides degrade-or-refuse, and the FIELDS decide only which of the
two degrading statuses gives the right advice.

The classification is all-or-nothing per CLIENT, which mirrors the release it
describes: a release is complete or it is not, and a client two thirds
provisioned still deploys nothing.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.profiles.contracts import (
    PROVISIONABLE_FIELDS,
    ClientSyncStatus,
    ProfileSyncStatus,
)
from Gepetto.EC.profiles.reconcile import (
    classify_refusals,
    reconcile_all,
    reconcile_client,
)
from Gepetto.EC.profiles.tests.support import _Binding, _external, _FakeDeploy, _row

# The `store` fixture, loaded as a plugin module. Not a `conftest.py`:
# the planner classifies any file with that name as global test infra and
# would plan a GLOBAL sweep for every edit to it (see `_fixtures.py`).
pytest_plugins = ("Gepetto.EC.profiles.tests._fixtures",)


class _Refusal:
    """The generator's `ProfileRefusal` shape, as the classifier reads it."""

    def __init__(self, profile_id: str, code: str, *fields: str) -> None:
        self.runtime_profile_id = profile_id
        self.code = code
        self.missing_fields = fields


class TestClassification:
    """`classify_refusals` as a pure function, so every combination is cheap."""

    def test_only_provisionable_fields_is_provisioning(self):
        status, lines = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "port"),
            _Refusal("vllm-b", "REQUIRED_FIELD_NULL", "kv_cache_budget_default"),
        ])
        assert status is ClientSyncStatus.PROVISIONING_REQUIRED
        # The status already says the fields were NULL; the lines carry the one
        # thing the operator has to go and set.
        assert lines == ("vllm-a: port", "vllm-b: kv_cache_budget_default")

    def test_both_provisionable_fields_on_one_profile(self):
        status, lines = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL",
                     "port", "kv_cache_budget_default"),
        ])
        assert status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert lines == ("vllm-a: port, kv_cache_budget_default",)

    def test_one_non_provisionable_field_moves_the_whole_client(self):
        """`dtype` is a fact about the model. Setting a port will not supply
        it, so "provision this host" is the wrong advice for the whole client
        — but nothing here is WRONG, so it degrades rather than refusing.

        Before BL-152 AP-7 this answered REFUSED, exit 3, and one such row
        stopped the next `gepetto start` of the entire MainHost.
        """
        status, lines = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "port"),
            _Refusal("vllm-b", "REQUIRED_FIELD_NULL", "kv_cache_budget_default"),
            _Refusal("vllm-c", "REQUIRED_FIELD_NULL", "dtype"),
        ])
        assert status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        # Same worklist shape as the provisioning lines: the row and the
        # columns, because that is what the operator goes and fills in.
        assert lines == (
            "vllm-a: port",
            "vllm-b: kv_cache_budget_default",
            "vllm-c: dtype",
        )

    def test_a_mixed_field_set_on_one_profile_needs_completion(self):
        """One host column and one model column on the same row: the row is
        what has to be finished, so completion is the advice."""
        status, lines = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "port", "dtype"),
        ])
        assert status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        assert lines == ("vllm-a: port, dtype",)

    def test_the_two_degrading_statuses_are_decided_by_the_fields_alone(self):
        """Same code, same shape, one column apart — and that column is the
        whole difference between "go provision the host" and "go finish the
        row"."""
        host, _ = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "container_name"),
        ])
        row, _ = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "kv_cache_dtype"),
        ])
        assert host is ClientSyncStatus.PROVISIONING_REQUIRED
        assert row is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED

    @pytest.mark.parametrize(
        "code", ["UNSUPPORTED_RUNTIME", "NAME_COLLISION", "INVALID_QUANTIZATION"],
    )
    def test_any_other_refusal_code_refuses(self, code):
        """An unsupported runtime or a name collision is a defect, not a
        missing host fact -- and neither carries missing fields to inspect."""
        status, _ = classify_refusals([_Refusal("vllm-a", code)])
        assert status is ClientSyncStatus.REFUSED

    def test_a_filled_and_wrong_script_column_still_refuses(self):
        """The F152-14 split survives AP-7. `SCRIPT_NAME_NULL` is an absence
        and degrades; `SCRIPT_NAME_MISMATCH` is a column filled with a name
        that will not exist, which is a defect however few of them there are.
        """
        status, _ = classify_refusals([
            _Refusal("vllm-a", "SCRIPT_NAME_MISMATCH", "start_script"),
        ])
        assert status is ClientSyncStatus.REFUSED

    @pytest.mark.parametrize("absence", [
        ("REQUIRED_FIELD_NULL", "port"),                 # provisionable
        ("REQUIRED_FIELD_NULL", "dtype"),                # needs completion
        ("SCRIPT_NAME_NULL", "start_script"),            # provisionable
    ])
    def test_one_defect_refuses_however_many_absences_stand_beside_it(
        self, absence,
    ):
        """Mixed is REFUSED, in every combination. A release containing a
        defect will not improve on its own, so the milder advice would send
        the operator away to wait for something that never happens."""
        status, _ = classify_refusals([
            _Refusal("vllm-a", *absence),
            _Refusal("vllm-b", "SCRIPT_NAME_MISMATCH", "stop_script"),
        ])
        assert status is ClientSyncStatus.REFUSED

    def test_a_null_field_refusal_with_no_named_fields_refuses(self):
        """Defensive: the code says fields are missing and names none. Nothing
        can be provisioned from that, so it must not pass as provisioning."""
        status, _ = classify_refusals([_Refusal("vllm-a", "REQUIRED_FIELD_NULL")])
        assert status is ClientSyncStatus.REFUSED

    def test_the_constant_is_a_closed_enumeration(self):
        """A new required field is a deliberate decision about which side of
        this line it falls on, so the set is enumerated rather than derived."""
        assert PROVISIONABLE_FIELDS == {
            "port", "kv_cache_budget_default", "container_name",
            "start_script", "stop_script",
        }


#: The columns a `seedable-public` baseline restore does NOT supply, so a row
#: built from the seed alone has them NULL. Measured against
#: `EC/registry/seeds/registry_baseline.json` in WO-5-B1's fresh-host replay:
#: `port` and `container_name` are absent from its column list, while
#: `kv_cache_budget_default` is present and comes back populated.
_SEED_ONLY_NULLS = {
    "port": None,
    "container_name": None,
    # Absent from the seed's column list for the same reason `container_name`
    # is, and NULL on a restored row (BL-152 F152-14). They are provisionable.
    "start_script": None,
    "stop_script": None,
    # Not classified seedable-public either, and NULL on a restored row for the
    # same reason. They are not provisionable and not required, so they do not
    # change the classification -- included so the fixture is the real shape.
    "endpoint": None,
    "health_url": None,
}


class TestThroughTheReconciler:
    def test_a_fresh_host_degrades_rather_than_failing(self, store):
        """The seed-only case, in the shape a baseline restore actually leaves.

        WO-5-B1 replayed this against a real scratch state root and the
        reconciler answered `REFUSED` (exit 3), not `PROVISIONING_REQUIRED`:
        the fixture here used to null `port` alone, while a restore nulls
        `container_name` with it, and one non-provisionable field takes the
        whole client back to REFUSED. Exit 3 stops a startup campaign, so the
        degrade did nothing on the one state first boot is guaranteed to be in.
        Ruling A (WO-5-B2) put `container_name` in the set; this fixture is now
        the restore's real column shape rather than a subset of it.
        """
        for i in range(3):
            store.add_instance(_row(f"vllm-{i}", client_id="internal_2",
                                    **_SEED_ONLY_NULLS))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert result.per_client["internal_2"] is (
            ClientSyncStatus.PROVISIONING_REQUIRED
        )
        # Degraded, not failed: the boot continues and says what is outstanding.
        assert result.status is ProfileSyncStatus.DEGRADED
        # Exit 2, which is the whole point -- exit 3 would fail the boot.
        from Gepetto.EC.profiles import __main__ as cli

        assert cli.exit_code_for(result.status) == 2
        # And nothing was sent anywhere.
        assert deploy.calls == []

    def test_container_name_alone_still_degrades(self, store):
        """The narrowest form of ruling A: every other host fact provisioned,
        only the docker name outstanding. Before the ruling this one field was
        enough to refuse the client."""
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                container_name=None))
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert set(leg.refusals) == {"vllm-a: container_name"}

    def test_a_null_start_script_degrades_and_names_the_file_to_write(
        self, store
    ):
        """F152-14 / D1, the half that must NOT fail a first boot.

        This is the state a restored host reaches after `port` and
        `container_name` have been provisioned: the two script columns are
        still NULL, because the public baseline does not carry them either.
        Before this ruling the client answered REFUSED (exit 3) and stopped
        the campaign. The operator is not choosing a name here — the
        generator already derived it — so the line hands it to them.
        """
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script=None))
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert set(leg.refusals) == {
            "vllm-a: start_script (expected 'vllm_a_start.sh')"
        }

    def test_a_null_stop_script_degrades_on_both_families(self, store):
        """The same for the family artefact, and for TensorRT — the rule is
        the emitter's, not vLLM's."""
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                stop_script=None))
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert set(leg.refusals) == {
            "vllm-a: stop_script (expected 'vllm_stop.sh')"
        }

    def test_a_stale_script_name_stays_refused(self, store):
        """The other half, and the reason the two are different codes: the
        column is FILLED, nothing about the host is missing, and "provision
        the host" would be the wrong advice. A defect stays a defect."""
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        deploy = _FakeDeploy()
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.REFUSED
        assert set(leg.refusals) == {"vllm-a: SCRIPT_NAME_MISMATCH (start_script)"}
        assert deploy.calls == []

    def test_a_null_script_plus_a_model_column_needs_completion(self, store):
        """Mixed ABSENCES: one row short a host fact, one short a model fact.
        Neither is wrong, so the client degrades — and the advice follows the
        column that is not the host's, which is completion."""
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script=None))
        store.add_instance(_row("vllm-b", client_id="internal_2", dtype=None))
        deploy = _FakeDeploy()
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        assert deploy.calls == []

    def test_a_null_script_plus_a_wrong_one_is_still_refused(self, store):
        """And mixed ABSENCE + DEFECT is not. The all-or-nothing rule is
        unchanged: one row short a host fact, one row naming a file the
        generator will not write. The defect decides the client."""
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script=None))
        store.add_instance(_row("vllm-b", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        deploy = _FakeDeploy()
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.REFUSED
        assert deploy.calls == []

    def test_the_report_names_every_profile_and_its_missing_fields(self, store):
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        store.add_instance(_row("vllm-b", client_id="internal_2",
                                kv_cache_budget_default=None))
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert leg.status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert set(leg.refusals) == {
            "vllm-a: port", "vllm-b: kv_cache_budget_default",
        }
        assert "awaiting per-host provisioning" in leg.detail
        # No release generated, so no identity to report -- same as REFUSED.
        assert leg.profile_bundle_id == ""

    def test_one_defective_profile_takes_the_client_back_to_refused(
        self, store
    ):
        """A host absence beside a genuine defect: still exit 3, because the
        defect is still there when the host has been provisioned."""
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        store.add_instance(_row("vllm-b", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert result.per_client["internal_2"] is ClientSyncStatus.REFUSED
        assert result.status is ProfileSyncStatus.FAILED
        assert deploy.calls == []

    def test_an_unfinished_row_does_not_fail_the_run(self, store):
        """The F152-22 case end to end: one client waiting on host facts, one
        holding a row nobody has finished. Both degrade, so the RUN degrades —
        exit 2 — and a boot carrying either of them still spawns its services.
        """
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        store.add_instance(_row("vllm-b", client_id="internal_0", dtype=None))
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.per_client["internal_2"] is (
            ClientSyncStatus.PROVISIONING_REQUIRED
        )
        assert result.per_client["internal_0"] is (
            ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        )
        assert result.status is ProfileSyncStatus.DEGRADED

    def test_a_degrading_client_does_not_mask_a_refusing_one(self, store):
        """Precedence still holds across clients: one real defect makes the
        RUN a failure, while the degrading client keeps its own, actionable
        status."""
        store.add_instance(_row("vllm-a", client_id="internal_2", dtype=None))
        store.add_instance(_row("vllm-b", client_id="internal_0",
                                start_script="vllm_former_name_start.sh"))
        result = reconcile_all(
            store=store,
            bindings={
                "internal_2": _Binding("internal_2"),
                "internal_0": _Binding("internal_0"),
            },
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.per_client["internal_2"] is (
            ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        )
        assert result.per_client["internal_0"] is ClientSyncStatus.REFUSED
        assert result.status is ProfileSyncStatus.FAILED

    def test_provisioning_never_reaches_the_root_guard_or_a_device(self, store):
        """The refusal is decided before the binding and the root guard, so a
        dev lane and a production host report the same actionable thing."""
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        deploy = _FakeDeploy()
        leg = reconcile_client(
            "internal_2", store=store,
            bindings={"internal_2": _Binding("internal_2")},
            allow_dev_root=True, deploy=deploy, is_external_root=lambda: False,
        )
        assert leg.status is ClientSyncStatus.PROVISIONING_REQUIRED
        assert deploy.calls == []


class TestExitClass:
    def test_provisioning_required_is_exit_two(self):
        """R17: retry-able-after-operator-action, and startup continues. Exit 3
        would fail the first boot of every host that has not been set up yet,
        which is every host, once."""
        from Gepetto.EC.profiles import __main__ as cli

        assert cli.exit_code_for(ProfileSyncStatus.DEGRADED) == 2

    def test_an_unfinished_row_reaches_the_launcher_as_exit_two(self, store):
        """The whole F152-22c chain, end to end and in one place.

        A staged row → the classifier → the aggregate → the process exit code
        the launcher branches on. Every hop is a real call; the claim is only
        useful if the number the launcher actually sees is 2.
        """
        from Gepetto.EC.bootstrap.campaign import EXIT_RECONCILE_DEGRADED
        from Gepetto.EC.profiles import __main__ as cli

        store.add_instance(_row("vllm-a", client_id="internal_2", dtype=None))
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.per_client["internal_2"] is (
            ClientSyncStatus.PROFILE_COMPLETION_REQUIRED
        )
        assert result.status is ProfileSyncStatus.DEGRADED
        assert cli.exit_code_for(result.status) == cli.EXIT_DEGRADED
        # And that is the code `campaign._run` continues on. Asserted against
        # the campaign's own constant rather than the literal 2, which is what
        # keeps the two packages from drifting apart silently.
        assert cli.exit_code_for(result.status) == EXIT_RECONCILE_DEGRADED

    def test_a_defect_still_reaches_the_launcher_as_exit_three(self, store):
        """The other side of the same chain: a boot must still refuse to come
        up against a release that will not improve on its own."""
        from Gepetto.EC.profiles import __main__ as cli

        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script="vllm_former_name_start.sh"))
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        assert result.per_client["internal_2"] is ClientSyncStatus.REFUSED
        assert cli.exit_code_for(result.status) == cli.EXIT_PRECONDITION

    def test_the_hook_carries_the_status_to_the_writer(self, store):
        """A curated write on an unprovisioned host must report it, not hide
        it: the row committed, and the device did not get it."""
        from Gepetto.EC.profiles.contracts import ProfileChange, ProfileWriteOp
        from Gepetto.EC.profiles.reconcile import make_reconcile_hook

        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        hook = make_reconcile_hook(
            store=store,
            bindings_loader=lambda: {"internal_2": _Binding("internal_2")},
            deploy=_FakeDeploy(), is_external_root=_external,
        )
        result = hook(ProfileChange(
            op=ProfileWriteOp.UPDATE, profile_ids=("vllm-a",),
            old_clients=frozenset({"internal_2"}),
            new_clients=frozenset({"internal_2"}),
            written_fields=frozenset({"dtype"}),
        ))
        assert result.status is ProfileSyncStatus.DEGRADED
        assert result.per_client["internal_2"] is (
            ClientSyncStatus.PROVISIONING_REQUIRED
        )
