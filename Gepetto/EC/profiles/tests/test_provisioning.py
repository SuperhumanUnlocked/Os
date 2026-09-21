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

"""The line between "not provisioned yet" and "not evidenced".

Both are a refused release and neither reaches a device, so on the wire they
look identical. What differs is what the operator must do, and therefore
whether a boot may continue:

    PROVISIONING_REQUIRED   set a port, choose a KV budget. Every fresh
                            MainHost is in this state by construction, so
                            exit 3 would fail the first boot of every host
                            on the one condition a first boot is guaranteed
                            to have.
    REFUSED                 the Registry does not know what to launch. No
                            amount of host setup supplies it, and a boot
                            that continued would serve nothing.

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

    def test_one_non_provisionable_field_refuses_the_whole_client(self):
        """`dtype` is a fact about the model. Setting a port will not supply
        it, so the client is REFUSED even though two thirds of it is only
        unprovisioned."""
        status, lines = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "port"),
            _Refusal("vllm-b", "REQUIRED_FIELD_NULL", "kv_cache_budget_default"),
            _Refusal("vllm-c", "REQUIRED_FIELD_NULL", "dtype"),
        ])
        assert status is ClientSyncStatus.REFUSED
        # The full diagnostic returns, code included: this one is a defect
        # report, not a provisioning worklist.
        assert lines[2] == "vllm-c: REQUIRED_FIELD_NULL (dtype)"

    def test_a_mixed_field_set_on_one_profile_still_refuses(self):
        status, _ = classify_refusals([
            _Refusal("vllm-a", "REQUIRED_FIELD_NULL", "port", "dtype"),
        ])
        assert status is ClientSyncStatus.REFUSED

    @pytest.mark.parametrize(
        "code", ["UNSUPPORTED_RUNTIME", "NAME_COLLISION", "INVALID_QUANTIZATION"],
    )
    def test_any_other_refusal_code_refuses(self, code):
        """An unsupported runtime or a name collision is a defect, not a
        missing host fact -- and neither carries missing fields to inspect."""
        status, _ = classify_refusals([_Refusal("vllm-a", code)])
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

    def test_a_null_script_plus_an_evidence_gap_is_still_refused(self, store):
        """Mixed: the all-or-nothing rule is unchanged by the new code. One
        row short a host fact, one row short real launch evidence — the
        client deploys nothing and says so as a refusal, not as provisioning.
        """
        store.add_instance(_row("vllm-a", client_id="internal_2",
                                start_script=None))
        store.add_instance(_row("vllm-b", client_id="internal_2", dtype=None))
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

    def test_one_unevidenced_profile_takes_the_client_back_to_refused(
        self, store
    ):
        store.add_instance(_row("vllm-a", client_id="internal_2", port=None,
                                endpoint=None, health_url=None))
        store.add_instance(_row("vllm-b", client_id="internal_2", dtype=None))
        deploy = _FakeDeploy()
        result = reconcile_all(
            store=store, bindings={"internal_2": _Binding("internal_2")},
            deploy=deploy, is_external_root=_external,
        )
        assert result.per_client["internal_2"] is ClientSyncStatus.REFUSED
        assert result.status is ProfileSyncStatus.FAILED
        assert deploy.calls == []

    def test_a_provisioning_client_does_not_mask_a_refusing_one(self, store):
        """Precedence still holds across clients: one real evidence gap makes
        the RUN a failure, while the provisioning client keeps its own,
        actionable status."""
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
