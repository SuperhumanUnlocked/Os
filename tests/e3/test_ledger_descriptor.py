# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Descriptor and Observation Chain Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerDescriptorTests"
# FilePath: "tests/e3/test_ledger_descriptor.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Observation normalization determinism, schema-version enforcement, derivation that
#   never authorizes, the gate check passing and refusing per axis, authorization only via
#   the catalog path, and chain order: no descriptor on an observation the ledger rejected.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-descriptor-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The chain's whole point is that measurement does not authorize itself, so the tests that
matter most are the ones that try to short-circuit it: deriving and hoping the draft counts,
authorizing against an observation nobody accepted, and passing a gate on a partial match.

The raw fixture below is the shape the real Spark returned, so normalization is exercised
against real command output rather than against output invented to suit the parser.
"""

import json

import pytest

from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import descriptor as d
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts

DEVICE_ID = "spark-509a-d001"

# Verbatim in shape from the live read-only capture.
RAW = {
    "os_release": 'PRETTY_NAME="Ubuntu 24.04.4 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"',
    "kernel": "Linux 6.17.0-1029-nvidia",
    "proc_version": "Linux version 6.17.0-1029-nvidia (buildd@bos03-arm64-020)",
    "wsl_marker": "absent",
    "gpu_driver": "580.173.02",
    "nvidia_smi_version": (
        "NVIDIA-SMI version  : 580.173.02\nNVML version        : 580.173\n"
        "DRIVER version      : 580.173.02\nCUDA Version        : 13.0"
    ),
    "firmware": "5.36_0ACUM018",
    "product_name": "NVIDIA_DGX_Spark",
    "container_runtime": "29.2.1",
}

EXPECTED_READINGS = {
    "os_name": "Ubuntu",
    "os_version": "24.04",
    "kernel_release": "6.17.0-1029-nvidia",
    "platform_mode": "native",
    "gpu_driver_version": "580.173.02",
    "host_cuda_version": "13.0",
    "firmware_version": "5.36_0ACUM018",
    "product_name": "NVIDIA_DGX_Spark",
    "container_runtime": "docker",
    "container_runtime_version": "29.2.1",
}


def observation(raw=None, *, device_id=DEVICE_ID, captured_at="2026-07-30T12:00:00+00:00"):
    return d.build_observation(
        device_id=device_id,
        captured_at=captured_at,
        capture_channel=d.CAPTURE_CHANNEL_SSH,
        raw=RAW if raw is None else raw,
    )


def descriptor(obs=None, *, entry_id="spark-509a-platform", version="v1", bind=True):
    obs = observation() if obs is None else obs
    draft = d.derive_draft(obs, device_descriptor_id=entry_id, entry_version=version)
    body = d.strip_draft_markers(draft)
    if bind:
        body["derived_from_observation_digest"] = draft["derived_from_observation_digest"]
    return body


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


class TestNormalization:
    def test_the_ten_axes_come_out_of_real_command_output(self):
        assert observation()["readings"] == EXPECTED_READINGS

    def test_the_same_raw_capture_always_yields_the_same_digest(self):
        assert d.observation_digest(observation()) == d.observation_digest(observation())

    def test_the_capture_stamp_and_channel_are_outside_the_digest(self):
        first = observation(captured_at="2026-07-30T12:00:00+00:00")
        second = d.build_observation(
            device_id=DEVICE_ID,
            captured_at="2027-01-01T00:00:00+00:00",
            capture_channel="some-other-channel",
            raw=RAW,
        )
        assert d.observation_digest(first) == d.observation_digest(second)

    def test_a_changed_reading_moves_the_digest(self):
        drifted = {**RAW, "gpu_driver_version": "x"}
        drifted["gpu_driver"] = "999.99.99"
        assert d.observation_digest(observation(drifted)) != d.observation_digest(observation())

    def test_a_wsl_kernel_normalizes_to_wsl2(self):
        wsl = {**RAW, "proc_version": "Linux version 5.15.0-microsoft-standard-WSL2"}
        assert observation(wsl)["readings"]["platform_mode"] == "wsl2"

    def test_a_capture_missing_an_axis_is_refused_whole(self):
        for axis_source in ("gpu_driver", "firmware", "container_runtime", "product_name"):
            with pytest.raises(d.DescriptorError, match="no value for"):
                observation({**RAW, axis_source: ""})

    def test_every_declared_axis_is_produced(self):
        assert set(observation()["readings"]) == set(d.PLATFORM_AXES)


class TestSchemaVersions:
    def test_an_observation_carries_its_schema_version(self):
        assert observation()["observation_schema_version"] == d.OBSERVATION_SCHEMA_VERSION

    def test_a_foreign_observation_schema_version_is_refused(self):
        obs = {**observation(), "observation_schema_version": 99}
        with pytest.raises(d.DescriptorError, match="observation_schema_version"):
            d.validate_observation(obs)

    def test_a_foreign_descriptor_schema_version_is_refused(self):
        body = {**descriptor(), "descriptor_schema_version": 99}
        with pytest.raises(d.DescriptorError, match="descriptor_schema_version"):
            d.validate_descriptor(body)

    def test_an_observation_missing_a_field_is_refused(self):
        obs = observation()
        del obs["capture_channel"]
        with pytest.raises(d.DescriptorError, match="missing"):
            d.validate_observation(obs)

    def test_an_unknown_reading_axis_is_refused(self):
        obs = observation()
        obs["readings"] = {**obs["readings"], "invented_axis": "x"}
        with pytest.raises(d.DescriptorError, match="unknown axis"):
            d.validate_observation(obs)

    def test_a_descriptor_may_not_name_an_axis_no_observation_supplies(self):
        body = descriptor()
        body["expected"] = {**body["expected"], "bios_secret": "x"}
        with pytest.raises(d.DescriptorError, match="no observation supplies"):
            d.validate_descriptor(body)


class TestDerivationNeverAuthorizes:
    def test_a_draft_is_marked_as_one(self):
        draft = d.derive_draft(observation(), device_descriptor_id="spark-509a-platform")
        assert draft["draft"] is True
        assert "review" in draft["review_note"].lower()

    def test_a_draft_carries_no_authority_and_no_operation_id(self):
        draft = d.derive_draft(observation(), device_descriptor_id="spark-509a-platform")
        assert "authority_ref" not in draft
        assert "operation_id" not in draft

    def test_deriving_appends_nothing_to_the_ledger(self, db):
        d.derive_draft(observation(), device_descriptor_id="spark-509a-platform")
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0

    def test_a_draft_names_the_observation_it_came_from(self):
        obs = observation()
        draft = d.derive_draft(obs, device_descriptor_id="spark-509a-platform")
        assert draft["derived_from_observation_digest"] == d.observation_digest(obs)

    def test_the_draft_proposes_exactly_what_was_observed(self):
        obs = observation()
        draft = d.derive_draft(obs, device_descriptor_id="spark-509a-platform")
        assert draft["expected"] == obs["readings"]


class TestGateCheck:
    def test_a_full_match_passes_and_reports_both_digests(self):
        obs = observation()
        result = d.gate_check(descriptor(obs), obs)
        assert result.passed is True
        assert result.mismatches == ()
        assert len(result.descriptor_digest) == 64
        assert result.observation_digest == d.observation_digest(obs)

    @pytest.mark.parametrize("axis", d.PLATFORM_AXES)
    def test_a_single_axis_mismatch_refuses_and_names_that_axis(self, axis):
        obs = observation()
        body = descriptor(obs, bind=False)
        replacement = "wsl2" if axis == "platform_mode" else "drifted-value"
        drifted = {**obs, "readings": {**obs["readings"], axis: replacement}}
        result = d.gate_check(body, drifted)
        assert result.passed is False
        assert result.mismatch_axes == (axis,)
        assert result.mismatches[0].observed == replacement

    def test_several_mismatches_are_all_reported(self):
        obs = observation()
        body = descriptor(obs, bind=False)
        drifted = {
            **obs,
            "readings": {**obs["readings"], "os_version": "22.04", "host_cuda_version": "12.4"},
        }
        result = d.gate_check(body, drifted)
        assert set(result.mismatch_axes) == {"os_version", "host_cuda_version"}

    def test_an_observation_the_descriptor_is_not_bound_to_is_refused(self):
        obs = observation()
        body = descriptor(obs)
        other = observation({**RAW, "gpu_driver": "111.11"})
        result = d.gate_check(body, other)
        assert result.passed is False
        assert "bound to observation" in result.refusal

    def test_an_explicit_expected_digest_overrides_the_bound_one(self):
        obs = observation()
        body = descriptor(obs, bind=False)
        result = d.gate_check(body, obs, expected_observation_digest="c" * 64)
        assert result.passed is False
        assert "bound to observation" in result.refusal

    def test_a_descriptor_axis_the_observation_lacks_is_refused(self):
        obs = observation()
        body = descriptor(obs, bind=False)
        stripped = {**obs, "readings": {k: v for k, v in obs["readings"].items()}}
        del stripped["readings"]["firmware_version"]
        with pytest.raises(d.DescriptorError, match="no value for"):
            d.gate_check(body, stripped)

    def test_the_gate_is_pure(self, db):
        obs = observation()
        d.gate_check(descriptor(obs), obs)
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0

    def test_a_subset_descriptor_only_judges_the_axes_it_names(self):
        obs = observation()
        body = descriptor(obs, bind=False)
        body["expected"] = {"os_name": "Ubuntu", "platform_mode": "native"}
        drifted = {**obs, "readings": {**obs["readings"], "gpu_driver_version": "999"}}
        assert d.gate_check(body, drifted).passed is True


class TestObservationIngest:
    def test_an_observation_is_ingested_as_an_accepted_fact(self, db):
        result = d.ingest_observation(
            db, observation(), artifact_ref="observations/spark.json", recorded_at="t"
        )
        assert result.inserted is True
        with views.open_ledger(db) as conn:
            artifacts = views.effective_source_artifacts(conn, evidence_eligible=True)
        assert [a["ingest_disposition"] for a in artifacts] == [ev.DISPOSITION_FACT_ACCEPTED]

    def test_an_observation_ingest_writes_no_devices_row(self, db):
        """SOURCE_FACT_INGESTED projects source artifacts and nothing else. Binding a
        device to a digest is what a run does, so the observation only records the fact."""
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        with views.open_ledger(db) as conn:
            assert views.effective_devices(conn) == []
            assert views.effective_device(conn, DEVICE_ID) is None

    def test_re_ingesting_the_same_observation_is_a_no_op(self, db):
        obs = observation()
        first = d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        again = d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="later")
        assert again.inserted is False
        assert again.ledger_seq == first.ledger_seq

    def test_an_accepted_observation_is_findable_by_digest(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        with cx.read_session(db) as conn:
            found = d.find_accepted_observation(conn, d.observation_digest(obs))
        assert found["device_id"] == DEVICE_ID

    def test_a_register_only_artifact_does_not_count_as_accepted(self, db):
        obs = observation()
        lts.append(
            db,
            ev.CLASS_SOURCE_FACT_INGESTED,
            {
                "observation_digest": d.observation_digest(obs),
                "source_artifacts": [
                    {
                        "artifact_ref": "raw/spark.json",
                        "artifact_kind": "RAW_FILE",
                        "provenance_status": ev.PROVENANCE_RAW_REGISTERED,
                        "evidence_eligible": False,
                        "ingest_disposition": ev.DISPOSITION_REGISTER_ONLY,
                    }
                ],
            },
        )
        with cx.read_session(db) as conn:
            assert d.find_accepted_observation(conn, d.observation_digest(obs)) is None


class TestAuthorizationChain:
    def test_a_descriptor_is_authored_through_the_catalog_path(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        result = d.authorize_descriptor(
            db, descriptor(obs), operation_id="descriptor-decision-1", recorded_at="t2"
        )
        assert result.authored is True
        assert result.entry.entry_kind == cat.ENTRY_KIND_DEVICE_DESCRIPTOR
        with cx.read_session(db) as conn:
            assert cat.resolve_binding(
                conn, result.entry.binding_ref,
                admissible_schemes=cat.SENTINEL_ADMISSIBLE_SCHEMES,
            ) is not None

    def test_there_is_no_second_spec_store(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        d.authorize_descriptor(db, descriptor(obs), operation_id="op-1", recorded_at="t2")
        with cx.read_session(db) as conn:
            entries = cat.list_entries(conn)
        assert [e.entry_kind for e in entries] == [cat.ENTRY_KIND_DEVICE_DESCRIPTOR]

    def test_authorizing_before_the_observation_is_accepted_is_refused(self, db):
        with pytest.raises(d.DescriptorError, match="has not accepted as a fact"):
            d.authorize_descriptor(db, descriptor(), operation_id="op-1", recorded_at="t")

    def test_a_refused_authorization_appends_nothing(self, db):
        with pytest.raises(d.DescriptorError):
            d.authorize_descriptor(db, descriptor(), operation_id="op-1", recorded_at="t")
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == 0

    def test_an_observation_registered_but_not_accepted_does_not_unlock_authorization(self, db):
        obs = observation()
        lts.append(
            db,
            ev.CLASS_SOURCE_FACT_INGESTED,
            {
                "observation_digest": d.observation_digest(obs),
                "source_artifacts": [
                    {
                        "artifact_ref": "raw/spark.json",
                        "artifact_kind": "RAW_FILE",
                        "provenance_status": ev.PROVENANCE_RAW_REGISTERED,
                        "evidence_eligible": False,
                        "ingest_disposition": ev.DISPOSITION_REGISTER_ONLY,
                    }
                ],
            },
        )
        with pytest.raises(d.DescriptorError, match="has not accepted as a fact"):
            d.authorize_descriptor(db, descriptor(obs), operation_id="op-1", recorded_at="t")

    def test_the_operation_id_is_mandatory(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        with pytest.raises(ev.EventContractError, match="requires a caller-supplied"):
            d.authorize_descriptor(db, descriptor(obs), operation_id=None, recorded_at="t2")

    def test_an_authorized_descriptor_resolves_back_to_its_body(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        result = d.authorize_descriptor(db, descriptor(obs), operation_id="op-1", recorded_at="t2")
        with cx.read_session(db) as conn:
            body = d.load_authorized_descriptor(conn, result.entry.binding_ref)
        assert body["expected"] == obs["readings"]

    def test_a_non_descriptor_entry_is_refused_by_the_descriptor_loader(self, db):
        entry = cat.author_entry(
            db,
            catalog_entry_id="not-a-descriptor",
            entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG,
            body={"x": 1},
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id="op-x",
            recorded_at="t",
        )
        with cx.read_session(db) as conn:
            with pytest.raises(d.DescriptorError, match="not a device descriptor"):
                d.load_authorized_descriptor(conn, entry.entry.binding_ref)

    def test_the_full_chain_ends_in_a_passing_gate(self, db):
        obs = observation()
        d.ingest_observation(db, obs, artifact_ref="observations/spark.json", recorded_at="t")
        result = d.authorize_descriptor(db, descriptor(obs), operation_id="op-1", recorded_at="t2")
        with cx.read_session(db) as conn:
            body = d.load_authorized_descriptor(conn, result.entry.binding_ref)
        assert d.gate_check(body, obs).passed is True


class TestDeviceProjection:
    def test_the_devices_row_carries_both_the_ref_and_the_digest(self, db):
        obs = observation()
        digest = d.observation_digest(obs)
        lts.append(
            db,
            ev.CLASS_RUN_RECORDED,
            {
                "run": {"run_event_id": lts.new_run_id(), "run_state": "COMPLETED"},
                "device": {
                    "device_id": DEVICE_ID,
                    "device_descriptor_ref": "spark-509a-platform@v1",
                    "device_descriptor_digest": digest,
                    "device_observation_digest": digest,
                },
            },
        )
        with views.open_ledger(db) as conn:
            device = views.effective_device(conn, DEVICE_ID)
        assert device["device_descriptor_ref"] == "spark-509a-platform@v1"
        assert device["device_descriptor_digest"] == digest
        assert device["device_observation_digest"] == digest

    def test_the_reference_carries_no_foreign_key(self, db):
        with cx.read_session(db) as conn:
            keys = conn.execute("PRAGMA foreign_key_list(devices)").fetchall()
        assert all(row["to"] != "device_descriptor_ref" for row in keys)


class TestCaptureIsReadOnly:
    def test_no_capture_command_writes(self):
        forbidden = (
            "rm ", "mv ", "cp ", "touch", "mkdir", "tee", "systemctl", "docker run",
            "docker start", "docker stop", "docker rm", "install", "apt", ">",
        )
        for name, command in d.CAPTURE_COMMANDS:
            for token in forbidden:
                assert token not in command, f"{name}: {command}"

    def test_the_script_names_every_command(self):
        script = d.capture_script()
        for name, command in d.CAPTURE_COMMANDS:
            assert f"### {name}" in script
            assert command in script

    def test_the_script_output_round_trips_through_the_parser(self):
        text = "\n".join(f"### {name}\n{RAW[name]}" for name, _ in d.CAPTURE_COMMANDS)
        assert d.parse_capture(text) == {k: v.strip() for k, v in RAW.items()}

    def test_a_capture_directory_is_written_once(self, tmp_path):
        target = tmp_path / "capture"
        d.write_capture(target, RAW)
        with pytest.raises(d.DescriptorError, match="written once"):
            d.write_capture(target, RAW)

    def test_the_observation_is_not_written_into_the_raw_directory(self, tmp_path):
        target = tmp_path / "capture"
        written = d.write_capture(target, RAW)
        assert not any(p.name == "device-observation.json" for p in written)
        assert not (target / "device-observation.json").exists()

    def test_a_json_artifact_is_never_overwritten(self, tmp_path):
        target = tmp_path / "obs.json"
        d.write_json(target, observation())
        with pytest.raises(d.DescriptorError, match="not overwritten"):
            d.write_json(target, observation())
