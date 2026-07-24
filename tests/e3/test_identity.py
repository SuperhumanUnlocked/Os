import uuid

import pytest

from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    campaign_id,
    canonical_bytes,
    run_event_id,
    run_spec_id,
    sha256_id,
    subject_id,
    validate_id,
    validate_run_event_id,
)


class TestCanonicalBytes:
    def test_keys_are_sorted_regardless_of_insertion_order(self):
        assert canonical_bytes({"b": 1, "a": 2}) == canonical_bytes({"a": 2, "b": 1})

    def test_no_insignificant_whitespace(self):
        assert canonical_bytes({"a": 1, "b": [1, 2]}) == b'{"a":1,"b":[1,2]}'

    def test_float_is_normalized_via_repr_round_trip(self):
        assert canonical_bytes(0.80) == b"0.8"

    def test_float_and_int_are_different_canonical_values(self):
        assert canonical_bytes(1.0) == b"1.0"
        assert canonical_bytes(1) == b"1"
        assert sha256_id(1.0) != sha256_id(1)

    def test_null_is_not_equal_to_omitted(self):
        assert sha256_id({"a": 1, "b": None}) != sha256_id({"a": 1})

    def test_booleans_use_json_form_and_are_distinct_from_ints(self):
        assert canonical_bytes({"x": True, "y": False, "z": None}) == b'{"x":true,"y":false,"z":null}'
        assert sha256_id(True) != sha256_id(1)

    def test_unicode_is_emitted_verbatim_not_escaped(self):
        assert canonical_bytes({"k": "grüße-日本"}) == '{"k":"grüße-日本"}'.encode("utf-8")

    def test_arrays_keep_semantic_order(self):
        assert sha256_id([1, 2]) != sha256_id([2, 1])

    def test_nested_structures_are_stable_and_idempotent(self):
        obj = {"z": {"b": [3, {"d": 4, "c": 5}], "a": None}, "y": 0.5}
        assert canonical_bytes(obj) == canonical_bytes(obj)
        assert canonical_bytes(obj) == b'{"y":0.5,"z":{"a":null,"b":[3,{"c":5,"d":4}]}}'

    def test_set_is_rejected_because_it_has_no_canonical_order(self):
        with pytest.raises(CanonicalizationError, match="no canonical order"):
            canonical_bytes({"tags": {"b", "a"}})

    def test_presorted_list_stands_in_for_a_set(self):
        assert canonical_bytes({"tags": ["a", "b"]}) == b'{"tags":["a","b"]}'

    def test_nan_and_infinity_are_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with pytest.raises(CanonicalizationError, match="NaN/Infinity"):
                canonical_bytes({"v": bad})

    def test_non_string_key_is_rejected(self):
        with pytest.raises(CanonicalizationError, match="non-string key"):
            canonical_bytes({1: "a"})

    def test_unsupported_type_is_rejected(self):
        with pytest.raises(CanonicalizationError, match="unsupported type"):
            canonical_bytes({"when": object()})


class TestKnownVectors:
    def test_empty_object_hash_is_stable(self):
        assert sha256_id({}) == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"

    def test_simple_object_hash_is_stable(self):
        assert sha256_id({"a": 1}) == "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"

    def test_hash_is_insertion_order_independent(self):
        assert sha256_id({"a": 1, "b": 2}) == sha256_id({"b": 2, "a": 1})


class TestDescriptorIds:
    SUBJECT = {
        "artifact_identity": "hf:nvidia/Qwen3-32B-NVFP4@abc123",
        "artifact_quant": "NVFP4",
        "runtime_image_digest": "sha256:deadbeef",
        "execution_mode": "served",
        "parser_backend": "qwen3_coder/flashinfer",
        "startup_profile_hash": "a" * 64,
        "device_id": "spark-node",
    }

    def test_subject_id_is_deterministic_hex(self):
        first = subject_id(self.SUBJECT)
        assert first == subject_id(dict(reversed(list(self.SUBJECT.items()))))
        assert validate_id(first) == first

    def test_subject_id_changes_when_any_axis_changes(self):
        altered = {**self.SUBJECT, "execution_mode": "offline"}
        assert subject_id(altered) != subject_id(self.SUBJECT)

    def test_subject_id_rejects_missing_field(self):
        incomplete = {k: v for k, v in self.SUBJECT.items() if k != "device_id"}
        with pytest.raises(CanonicalizationError, match="missing required field"):
            subject_id(incomplete)

    def test_campaign_and_run_spec_ids_validate_their_own_shape(self):
        campaign = campaign_id(
            {
                "subject_id": subject_id(self.SUBJECT),
                "suite_version": "v1",
                "capability_pack": "core",
                "sampling_regime": "canonical",
            }
        )
        assert validate_id(campaign) == campaign
        spec = run_spec_id(
            {
                "campaign_id": campaign,
                "task_id_version": "t1@v1",
                "trial_index": 0,
                "seed": 7,
                "controlled_runtime_params": {"temperature": 0.0},
            }
        )
        assert validate_id(spec) == spec

    def test_campaign_id_rejects_missing_field(self):
        with pytest.raises(CanonicalizationError, match="missing required field"):
            campaign_id({"subject_id": "x", "suite_version": "v1"})


class TestRunEventId:
    def test_run_event_id_is_uuid7_and_unique(self):
        first, second = run_event_id(), run_event_id()
        assert first != second
        assert uuid.UUID(first).version == 7

    def test_run_event_id_round_trips_validation(self):
        value = run_event_id()
        assert validate_run_event_id(value) == value

    def test_uppercase_uuid_is_rejected_as_non_canonical(self):
        with pytest.raises(IdValidationError, match="canonical lowercase"):
            validate_run_event_id(run_event_id().upper())

    def test_non_uuid_is_rejected(self):
        with pytest.raises(IdValidationError, match="not a UUID"):
            validate_run_event_id("not-a-uuid")


class TestValidateId:
    VALID = "a" * 64

    def test_accepts_lowercase_hex_of_exact_length(self):
        assert validate_id(self.VALID) == self.VALID

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "abc",
            "a" * 63,
            "a" * 65,
            "A" * 64,
            "../" + "a" * 61,
            ".." + "a" * 62,
            "a" * 62 + "/b",
            "a" * 62 + "\\b",
            "a" * 63 + "g",
            "a" * 63 + "\x00",
            "a" * 63 + "\n",
        ],
    )
    def test_rejects_traversal_case_and_length_violations(self, bad):
        with pytest.raises(IdValidationError):
            validate_id(bad)

    def test_rejects_non_string(self):
        with pytest.raises(IdValidationError, match="must be str"):
            validate_id(12345)
