# ---
# Header_Standard: "V1.4"
# Title: "Canonical Launch Schema Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_launch_schema.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the canonical launch vocabulary (parser/quantization/runtime family) and profile_revision."
# DocID: "e6f7a8b9c0d1234567890123456ef014"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
Canonical launch vocabulary + profile revision tests.

The vocabulary tests pin the two properties that make the token sets
worth having: an unmapped token is rejected rather than passed through,
and nothing is case-folded — a spelling that differs only in case is a
different token, so a drift cannot be silently absorbed.

The revision tests pin determinism, sensitivity across exactly the
generator-relevant field set, and insensitivity to everything else.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace

import pytest

from Gepetto.EC.registry.launch_schema import (
    CANONICAL_QUANTIZATIONS,
    GENERATOR_RELEVANT_PROFILE_FIELDS,
    QUANTIZATION_INGEST_MAP,
    REVISION_SCHEMA_TAG,
    LaunchVocabularyError,
    canonical_quantization,
    canonical_runtime_family,
    profile_revision,
    validate_parser_token,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import _INSTANCE_COLUMNS

TS = "2026-09-06T00:00:00+00:00"


def _instance(**kw) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="vllm-qwen32b-fp4",
        model_id="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        container_image="bl052/vllm:26.07-xgrammar0.2.1",
        container_name="vllm_qwen32b",
        runtime_version="26.07",
        port=8001,
        start_script="vllm_qwen32b_start.sh",
        stop_script="vllm_stop.sh",
        model_revision="16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
        dtype="bfloat16",
        tool_parser="hermes",
        reasoning_parser="qwen3",
        context_max_technical=40960,
        context_ui_max=40960,
        kv_cache_budget_max_technical=0.9,
        kv_cache_budget_ui_max=0.85,
        kv_cache_budget_default=0.85,
        kv_cache_dtype="fp8",
    )
    base.update(kw)
    return RuntimeInstance(**base)


# =====================================================================
# Parser tokens (M2)
# =====================================================================

class TestParserTokens:

    def test_none_passes_through_as_unrecorded(self):
        assert validate_parser_token("tool_parser", None) is None

    def test_explicit_absence_token_is_admitted(self):
        """'none' is a positive statement — evidenced to use no parser —
        and is deliberately distinct from NULL/UNRECORDED."""
        assert validate_parser_token("tool_parser", "none") == "none"

    def test_runtime_native_harmony_is_retained(self):
        """GPT-OSS handles reasoning/tools natively; the manifest forbids
        inventing an external parser flag for it, so the token has to be
        expressible."""
        assert validate_parser_token(
            "reasoning_parser", "runtime_native_harmony"
        ) == "runtime_native_harmony"

    @pytest.mark.parametrize("token", [
        "openai", "openai_gptoss", "hermes", "llama3_json",
        "llama4_pythonic", "qwen3", "qwen3_coder", "nemotron_v3",
    ])
    def test_every_manifest_token_is_admitted(self, token):
        assert validate_parser_token("tool_parser", token) == token

    @pytest.mark.parametrize("token", ["hermes", "qwen3_xml", "llama3_json",
                                       "mistral", "pythonic"])
    def test_retired_fc_parser_tokens_remain_spellable(self, token):
        """Dropping fc_parser must not make a historic operator value
        unspellable in the column that replaces it."""
        assert validate_parser_token("tool_parser", token) == token

    def test_unknown_token_is_rejected(self):
        with pytest.raises(LaunchVocabularyError):
            validate_parser_token("tool_parser", "totally_invalid_parser")

    def test_case_variant_is_rejected_not_folded(self):
        with pytest.raises(LaunchVocabularyError):
            validate_parser_token("tool_parser", "Hermes")

    def test_one_allowlist_serves_both_columns(self):
        """Same set, both slots: 'qwen3' is one profile's reasoning parser
        and another's tool parser."""
        assert validate_parser_token("tool_parser", "qwen3") == "qwen3"
        assert validate_parser_token("reasoning_parser", "qwen3") == "qwen3"

    def test_error_names_the_field(self):
        with pytest.raises(LaunchVocabularyError, match="reasoning_parser"):
            validate_parser_token("reasoning_parser", "nope")

    def test_empty_string_is_not_a_token(self):
        """'' is neither UNRECORDED nor explicit absence."""
        with pytest.raises(LaunchVocabularyError):
            validate_parser_token("tool_parser", "")


# =====================================================================
# Quantization (M3)
# =====================================================================

class TestQuantizationTokens:

    def test_none_passes_through(self):
        assert canonical_quantization(None) is None

    @pytest.mark.parametrize("raw,canonical", [
        ("MXFP4", "mxfp4"),
        ("ModelOpt_NVFP4", "modelopt_nvfp4"),
        ("modelopt_nvfp4", "modelopt_nvfp4"),
        ("modelopt_fp4", "modelopt_fp4"),
        ("FP8_checkpoint", "fp8_checkpoint"),
        ("compressed_tensors_NVFP4", "compressed_tensors_nvfp4"),
    ])
    def test_every_manifest_token_maps(self, raw, canonical):
        assert canonical_quantization(raw) == canonical

    def test_mapping_is_onto_the_canonical_set(self):
        assert set(QUANTIZATION_INGEST_MAP.values()) == set(CANONICAL_QUANTIZATIONS)

    def test_mapping_is_lossless_on_the_two_nvfp4_spellings(self):
        """ModelOpt_NVFP4 and modelopt_fp4 are different schemes and must not
        collapse onto one canonical token."""
        assert canonical_quantization("ModelOpt_NVFP4") != canonical_quantization(
            "modelopt_fp4"
        )

    @pytest.mark.parametrize("ambiguous", ["FP4", "NVFP4", "FP8", "modelopt", "nvfp4"])
    def test_legacy_ambiguous_tokens_are_rejected(self, ambiguous):
        """These are the live Registry and hand-written Agent Spec spellings.
        'FP4' alone cannot decide between modelopt_fp4 and modelopt_nvfp4, so
        mapping it would be inference, not translation."""
        with pytest.raises(LaunchVocabularyError):
            canonical_quantization(ambiguous)

    def test_no_case_folding(self):
        with pytest.raises(LaunchVocabularyError):
            canonical_quantization("mxfp4_")
        with pytest.raises(LaunchVocabularyError):
            canonical_quantization("MODELOPT_FP4")


# =====================================================================
# Runtime family (M8)
# =====================================================================

class TestRuntimeFamily:

    def test_manifest_spelling_maps_to_the_column_spelling(self):
        assert canonical_runtime_family("tensorrt_llm") == "tensorrt"

    def test_column_spelling_is_unchanged(self):
        """The Registry keeps 'tensorrt'; only the ingest side translates."""
        assert canonical_runtime_family("tensorrt") == "tensorrt"
        assert canonical_runtime_family("vllm") == "vllm"

    def test_none_passes_through(self):
        assert canonical_runtime_family(None) is None

    def test_unknown_family_is_rejected(self):
        with pytest.raises(LaunchVocabularyError):
            canonical_runtime_family("tensorrtllm")


# =====================================================================
# Generator-relevant field set + revision (M4)
# =====================================================================

class TestGeneratorRelevantFields:

    def test_every_field_is_a_real_column(self):
        """The guard: the set may only name columns that exist, so a rename
        cannot leave the digest silently reading a stale attribute."""
        assert GENERATOR_RELEVANT_PROFILE_FIELDS <= set(_INSTANCE_COLUMNS)

    @pytest.mark.parametrize("excluded", [
        # lifecycle / status
        "runtime_status", "runtime_status_since", "last_updated", "registered_at",
        # provenance
        "created_via", "created_by", "created_at",
        # sedcard
        "model_display_name", "model_family", "parameter_count",
        "notes", "work_quality",
        # retained legacy UI columns
        "max_context_ui_value", "max_context_ui_min",
        "kv_cache_budget_ui_value", "kv_cache_budget_ui_min",
        "kv_cache_dtype_ui_value",
        # superseded context source
        "max_seq_len",
        # BL-050 AP-5 WO-5-B0 M4: a launch fact no emitter projects. The
        # column stays; digesting it would move every revision on a change
        # that alters no generated byte.
        "chat_template",
    ])
    def test_non_launch_fields_are_excluded(self, excluded):
        assert excluded not in GENERATOR_RELEVANT_PROFILE_FIELDS

    def test_chat_template_is_still_a_real_column(self):
        """Excluded from the digest, NOT dropped from the schema: the column
        remains a dormant launch fact and the ingest still writes it."""
        assert "chat_template" in _INSTANCE_COLUMNS

    @pytest.mark.parametrize("included", [
        "model_revision", "dtype", "tool_parser", "reasoning_parser",
        "served_model_name", "kv_cache_budget_default",
        "context_ui_max", "container_image", "start_script", "quantization",
    ])
    def test_launch_fields_are_included(self, included):
        assert included in GENERATOR_RELEVANT_PROFILE_FIELDS


class TestProfileRevision:

    def test_is_deterministic_across_calls(self):
        inst = _instance()
        assert profile_revision(inst) == profile_revision(inst)

    def test_equal_instances_agree(self):
        assert profile_revision(_instance()) == profile_revision(_instance())

    def test_is_a_sha256_hex_digest(self):
        digest = profile_revision(_instance())
        assert len(digest) == 64
        assert set(digest) <= set("0123456789abcdef")

    @pytest.mark.parametrize("field,value", [
        ("model_revision", "0" * 40),
        ("dtype", "float16"),
        ("quantization", "modelopt_nvfp4"),
        ("tool_parser", "qwen3_coder"),
        ("reasoning_parser", "none"),
        ("served_model_name", "renamed"),
        ("kv_cache_budget_default", 0.75),
        ("context_ui_max", 32768),
        ("context_max_technical", 32768),
        ("container_image", "nvcr.io/nvidia/vllm:26.07-py3"),
        ("container_name", "vllm_other"),
        ("runtime_version", "26.03.post1"),
        ("port", 8101),
        ("start_script", "other_start.sh"),
        ("stop_script", "other_stop.sh"),
        ("kv_cache_dtype", "auto"),
        ("kv_cache_dtype_allowed", '["auto"]'),
        ("kv_cache_budget_max_technical", 0.8),
        ("kv_cache_budget_ui_max", 0.8),
        ("cli_flags", '{"a": 1}'),
        ("quirks", '{"b": 2}'),
        ("model_id", "nvidia/Other"),
        ("runtime", "tensorrt"),
        ("device", "proart"),
        ("runtime_profile_id", "vllm-other"),
    ])
    def test_changing_a_generator_relevant_field_moves_the_digest(self, field, value):
        before = profile_revision(_instance())
        after = profile_revision(_instance(**{field: value}))
        assert before != after

    @pytest.mark.parametrize("field,value", [
        ("runtime_status", "RUNNING"),
        ("runtime_status_since", "2026-09-06T01:00:00+00:00"),
        ("last_updated", "2027-01-01T00:00:00+00:00"),
        ("created_by", "someone"),
        ("created_via", "admin_hotfix"),
        ("model_display_name", "Renamed For The UI"),
        ("notes", "an operator note"),
        ("max_seq_len", 1),
        ("max_context_ui_value", 999),
        ("kv_cache_budget_ui_value", 0.1),
        ("kv_cache_dtype_ui_value", "auto"),
        ("worker_status", "paused"),
        ("worker_capable", True),
        ("warmup_prompt", "Yo"),
        # M4: a launch fact, but one no emitter projects -- so it cannot
        # change a generated byte and must not change the digest.
        ("chat_template", "/opt/other.jinja"),
    ])
    def test_changing_a_non_launch_field_leaves_the_digest(self, field, value):
        """The revision answers 'would the generated artefacts differ?', not
        'was the row touched?'."""
        before = profile_revision(_instance())
        after = profile_revision(_instance(**{field: value}))
        assert before == after

    def test_covers_every_generator_relevant_field(self):
        """Sensitivity, exhaustively: no field in the set may be inert.
        Written against the set itself so adding a field without a
        sensitivity case still fails here."""
        base = _instance()
        baseline = profile_revision(base)
        for field in sorted(GENERATOR_RELEVANT_PROFILE_FIELDS):
            current = getattr(base, field)
            mutated = "__probe__" if not isinstance(current, (int, float)) or (
                isinstance(current, bool)
            ) else (current or 0) + 1
            assert profile_revision(replace(base, **{field: mutated})) != baseline, (
                f"{field} is in GENERATOR_RELEVANT_PROFILE_FIELDS but does not "
                "move the digest"
            )

    def test_unset_optional_fields_still_digest(self):
        """A row where every canonical launch fact is UNRECORDED is a valid
        row; the digest must not require them to be populated."""
        bare = RuntimeInstance(
            runtime_profile_id="bare",
            model_id="m",
            runtime="vllm",
            device="spark",
            last_updated=TS,
            registered_at=TS,
            client_id="internal_2",
        )
        assert len(profile_revision(bare)) == 64


# =====================================================================
# Revision schema tag (BL-050 AP-2 WO-2-B1b)
# =====================================================================

class TestRevisionSchemaTag:
    """The tag is inside the digested document precisely so that changing
    the field set invalidates every revision computed under the old one.
    These tests prove that mechanism actually fires for the v1 -> v2 and
    v2 -> v3 moves, rather than trusting that it would."""

    # What v1 was: the current set, plus chat_template (dropped at v3),
    # minus quantization (added at v2).
    _V1_TAG = "bl050.ap2.v1"
    _V1_FIELDS = (
        GENERATOR_RELEVANT_PROFILE_FIELDS | {"chat_template"}
    ) - {"quantization"}

    # What v2 was: the current set plus chat_template.
    _V2_TAG = "bl050.ap2.v2"
    _V2_FIELDS = GENERATOR_RELEVANT_PROFILE_FIELDS | {"chat_template"}

    def _v1_revision(self, instance) -> str:
        """Reconstruct the pre-B1b digest exactly as v1 computed it."""
        payload = {name: getattr(instance, name) for name in self._V1_FIELDS}
        document = {"schema": self._V1_TAG, "fields": payload}
        encoded = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _v2_revision(self, instance) -> str:
        """Reconstruct the pre-B0 digest exactly as v2 computed it."""
        payload = {name: getattr(instance, name) for name in self._V2_FIELDS}
        document = {"schema": self._V2_TAG, "fields": payload}
        encoded = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def test_tag_is_v3(self):
        assert REVISION_SCHEMA_TAG == "bl050.ap2.v3"

    def test_v2_and_v3_disagree_on_the_same_row(self):
        """Narrowing the set invalidates just as widening it does: a device
        holding a bundle keyed on a v2 revision must not read as current."""
        inst = _instance()
        assert self._v2_revision(inst) != profile_revision(inst)

    def test_they_disagree_even_when_chat_template_is_null(self):
        """The tag alone carries the invalidation -- true for every one of the
        six live rows, all of which have chat_template NULL, and therefore the
        case that actually ships."""
        inst = _instance(chat_template=None)
        assert self._v2_revision(inst) != profile_revision(inst)

    def test_v3_is_blind_to_chat_template(self):
        """v2 saw it; v3 does not. Asserted against v2's own reconstruction so
        the two contracts are compared, not merely the new one to itself."""
        a, b = _instance(), _instance(chat_template="/opt/other.jinja")
        assert self._v2_revision(a) != self._v2_revision(b)
        assert profile_revision(a) == profile_revision(b)

    def test_v1_and_v2_disagree_on_the_same_row(self):
        """Same row, same values, different contract -> different digest. A
        cached artefact keyed on a v1 revision must not be mistaken for
        current."""
        inst = _instance()
        assert self._v1_revision(inst) != profile_revision(inst)

    def test_they_disagree_even_when_quantization_is_unrecorded(self):
        """The tag alone carries the invalidation, so the digests differ even
        for a row where the newly included field is NULL and contributes no
        value of its own."""
        inst = _instance(quantization=None)
        assert self._v1_revision(inst) != profile_revision(inst)

    def test_v1_was_blind_to_quantization(self):
        """States the defect the bump repairs: under v1 two rows differing
        only in quantization — a value that reaches the vLLM command line —
        produced the same revision."""
        one = _instance(quantization="modelopt_nvfp4")
        other = _instance(quantization="mxfp4")
        assert self._v1_revision(one) == self._v1_revision(other)
        assert profile_revision(one) != profile_revision(other)
