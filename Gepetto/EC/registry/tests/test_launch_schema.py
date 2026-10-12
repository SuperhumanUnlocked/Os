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
    FIELD_ORDERING_RULES,
    FIELD_UNITS,
    GENERATOR_RELEVANT_PROFILE_FIELDS,
    INTAKE_NOT_WRITABLE,
    INTAKE_WRITABLE_COLUMNS,
    OPTIONAL_GENERATOR_RELEVANT_FIELDS,
    PARSER_TOKENS,
    QUANTIZATION_INGEST_MAP,
    REVISION_SCHEMA_TAG,
    LaunchVocabularyError,
    canonical_quantization,
    canonical_runtime_family,
    chat_template_violations,
    intake_writable,
    profile_revision,
    resolve_field,
    validate_launch_fields,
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
# Parser tokens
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
# Quantization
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
        ("modelopt_mixed", "modelopt_mixed"),                  # BL-158 WO-7-B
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
# Runtime family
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
# Generator-relevant field set + revision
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
        # The five retained legacy UI columns used to be listed here. They
        # are not columns any more (migration 012), and
        # test_the_classification_names_no_column_that_does_not_exist below
        # already fails on a name this table does not have — asserting that
        # a non-column is not a launch field proves nothing twice.
        # Not in the REQUIRED digest set: since BL-157 AP-4-pre it is an
        # OPTIONAL_GENERATOR_RELEVANT_FIELDS member, digested only when
        # stated (a NULL template is the stock template, not a gap).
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
        ("worker_status", "paused"),
        ("worker_capable", True),
        ("warmup_prompt", "Yo"),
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
# Revision schema tag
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

    def _v3_revision(self, instance) -> str:
        """The v3 digest as it stood before BL-157 AP-4-pre: required set only."""
        payload = {name: getattr(instance, name) for name in GENERATOR_RELEVANT_PROFILE_FIELDS}
        document = {"schema": REVISION_SCHEMA_TAG, "fields": payload}
        encoded = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def test_a_null_chat_template_keeps_the_v3_digest(self):
        """BL-157 AP-4-pre: chat_template is digested only when stated, so a
        row without one -- every productive row -- keeps its v3 revision
        byte for byte, and no bundle anywhere goes stale."""
        inst = _instance(chat_template=None)
        assert profile_revision(inst) == self._v3_revision(inst)

    def test_a_stated_chat_template_moves_the_digest(self):
        """The vLLM emitter now renders --chat-template, so two rows
        differing only in it generate different artefacts and must not share
        a revision."""
        a = _instance()
        b = _instance(chat_template="/opt/vllm/vllm-src/examples/a.jinja")
        c = _instance(chat_template="/opt/vllm/vllm-src/examples/b.jinja")
        assert len({profile_revision(a), profile_revision(b), profile_revision(c)}) == 3
        assert OPTIONAL_GENERATOR_RELEVANT_FIELDS == {"chat_template"}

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

# =====================================================================
# Launch field units, ranges and ordering
# =====================================================================

def _codes(row) -> set[tuple[str, str]]:
    return {(v.field, v.code) for v in validate_launch_fields(row)}


class TestFieldUnitsTable:

    def test_it_covers_exactly_the_generator_relevant_columns(self):
        """A launch column is one the generator reads — that set is already
        decided once, and this table is keyed by it. Two hand-maintained
        lists would eventually disagree about whether a column is a launch
        fact, and the disagreement would show up as an intake accepting a
        value no emitter will ever look at (or refusing one it needs)."""
        columns = {name for name in FIELD_UNITS if "." not in name}
        assert columns == set(GENERATOR_RELEVANT_PROFILE_FIELDS)

    def test_the_nested_launch_facts_are_spelled_as_emitters_spell_them(self):
        """A dotted key here has to be the same string an emitter puts in
        `required_fields`, or the two tables are describing different
        things under one name."""
        assert "cli_flags.runtime.max_batch_size" in FIELD_UNITS

    def test_budgets_are_fractions_and_contexts_are_tokens(self):
        """The confusion this table exists to stop. Both read as 'the size
        of the cache' in operator speech, and neither column name says which
        scale it is on."""
        for name in ("kv_cache_budget_default", "kv_cache_budget_ui_max",
                     "kv_cache_budget_max_technical"):
            assert FIELD_UNITS[name].unit == "fraction"
            assert (FIELD_UNITS[name].minimum, FIELD_UNITS[name].maximum) == (0.0, 1.0)
            assert FIELD_UNITS[name].exclusive_minimum
        for name in ("context_ui_max", "context_max_technical"):
            assert FIELD_UNITS[name].unit == "tokens"
            assert FIELD_UNITS[name].python_type == (int,)
            assert FIELD_UNITS[name].minimum == 1

    def test_the_vocabulary_columns_point_at_the_canonical_sets(self):
        """Declared by reference, not by a copied list: a token added to
        PARSER_TOKENS is admissible here the same day."""
        assert FIELD_UNITS["tool_parser"].tokens is PARSER_TOKENS
        assert FIELD_UNITS["reasoning_parser"].tokens is PARSER_TOKENS
        assert FIELD_UNITS["quantization"].tokens is CANONICAL_QUANTIZATIONS

    def test_every_entry_declares_a_known_unit(self):
        """FieldUnit rejects an unknown unit at construction; this states
        the resulting invariant over the whole table."""
        assert all(spec.unit for spec in FIELD_UNITS.values())


class TestValidateLaunchFields:

    def test_a_good_row_has_no_violations(self):
        assert validate_launch_fields(_instance()) == []

    def test_absence_is_not_a_violation(self):
        """NULL is UNRECORDED (manifest rule L18). Whether an absence blocks
        anything is generator.check_generatable's question, and answering it
        here too would make an un-assessed row look malformed."""
        assert validate_launch_fields(_instance(
            dtype=None, port=None, context_ui_max=None,
            kv_cache_budget_default=None, tool_parser=None,
        )) == []

    def test_it_accepts_a_mapping_candidate(self):
        """An intake validates a row that is not a RuntimeInstance yet."""
        assert validate_launch_fields({"port": 8001, "runtime": "vllm"}) == []
        assert _codes({"port": 0}) == {("port", "OUT_OF_RANGE")}

    @pytest.mark.parametrize("value", [0, 0.0, -0.1, 1.01, 2])
    def test_a_fraction_outside_zero_to_one_is_out_of_range(self, value):
        """0 is not a share, it is 'no memory at all'; above 1 is more
        memory than the device has. Both reach --gpu-memory-utilization."""
        assert ("kv_cache_budget_default", "OUT_OF_RANGE") in _codes(
            _instance(kv_cache_budget_default=value, kv_cache_budget_ui_max=1.0)
        )

    def test_one_is_an_admissible_fraction(self):
        """The upper bound is inclusive: a profile may be given the whole
        device."""
        assert validate_launch_fields(_instance(
            kv_cache_budget_default=1, kv_cache_budget_ui_max=1,
            kv_cache_budget_max_technical=1,
        )) == []

    def test_a_context_in_fraction_scale_is_caught(self):
        """The exact mix-up: 0.85 written into a token column. Wrong type
        before it is out of range — a context length is counted, not
        shared."""
        assert ("context_ui_max", "WRONG_TYPE") in _codes(
            _instance(context_ui_max=0.85)
        )

    def test_a_budget_in_token_scale_is_caught(self):
        """And the mirror image: 40960 written into a fraction column."""
        assert ("kv_cache_budget_default", "OUT_OF_RANGE") in _codes(
            _instance(kv_cache_budget_default=40960)
        )

    @pytest.mark.parametrize("value", [0, -1])
    def test_a_token_count_below_one_is_out_of_range(self, value):
        assert ("context_ui_max", "OUT_OF_RANGE") in _codes(
            _instance(context_ui_max=value)
        )

    def test_a_bool_in_a_numeric_column_is_a_wrong_type(self):
        """isinstance(True, int) is True, so without an explicit guard a
        True in `port` validates as the port 1."""
        assert ("port", "WRONG_TYPE") in _codes(_instance(port=True))

    @pytest.mark.parametrize("value", [0, 65536, 70000])
    def test_a_port_outside_the_tcp_range_is_out_of_range(self, value):
        assert ("port", "OUT_OF_RANGE") in _codes(_instance(port=value))

    def test_a_non_canonical_parser_token_is_named(self):
        assert ("tool_parser", "NOT_CANONICAL") in _codes(
            _instance(tool_parser="Hermes")
        )

    def test_a_non_canonical_quantization_is_named(self):
        """The manifest spelling is not the canonical one; ingest maps it,
        and a row that skipped ingest must not pass silently."""
        assert ("quantization", "NOT_CANONICAL") in _codes(
            _instance(quantization="ModelOpt_NVFP4")
        )

    def test_an_unknown_runtime_family_is_named(self):
        assert ("runtime", "NOT_CANONICAL") in _codes(_instance(runtime="vLLM"))

    def test_malformed_json_columns_are_named(self):
        assert ("quirks", "MALFORMED_JSON") in _codes(_instance(quirks="{"))
        assert ("kv_cache_dtype_allowed", "MALFORMED_JSON") in _codes(
            _instance(kv_cache_dtype_allowed='{"a": 1}')
        )

    def test_cli_flags_is_delegated_to_its_own_authority(self):
        """validate_cli_flags owns the two-namespace contract; restating any
        part of it here would be a second spelling of one rule."""
        assert ("cli_flags", "CLI_FLAGS_SHAPE") in _codes(
            _instance(cli_flags='{"nonsense": {"a": 1}}')
        )

    def test_a_nested_batch_size_below_one_is_out_of_range(self):
        flags = json.dumps({"runtime": {"max_batch_size": 0}})
        assert ("cli_flags.runtime.max_batch_size", "OUT_OF_RANGE") in _codes(
            _instance(cli_flags=flags)
        )

    def test_every_violation_is_reported_not_just_the_first(self):
        """An intake shows an operator everything wrong with the row they
        submitted; stopping at the first turns one fix into one round trip
        each."""
        assert _codes(_instance(port=0, tool_parser="Hermes", quirks="{")) == {
            ("port", "OUT_OF_RANGE"),
            ("tool_parser", "NOT_CANONICAL"),
            ("quirks", "MALFORMED_JSON"),
        }

    def test_the_order_is_stable(self):
        row = _instance(port=0, tool_parser="Hermes", quirks="{")
        assert validate_launch_fields(row) == validate_launch_fields(row)


class TestOrderingRules:

    def test_the_declared_rules_are_the_two_the_schema_states(self):
        assert FIELD_ORDERING_RULES == (
            ("kv_cache_budget_default", "kv_cache_budget_ui_max"),
            ("kv_cache_budget_ui_max", "kv_cache_budget_max_technical"),
            ("context_ui_max", "context_max_technical"),
        )

    def test_a_default_above_its_ui_ceiling_is_named(self):
        assert ("kv_cache_budget_default", "ORDER_VIOLATION") in _codes(
            _instance(kv_cache_budget_default=0.9, kv_cache_budget_ui_max=0.85)
        )

    def test_a_ui_ceiling_above_the_technical_ceiling_is_named(self):
        assert ("kv_cache_budget_ui_max", "ORDER_VIOLATION") in _codes(
            _instance(kv_cache_budget_ui_max=0.95,
                      kv_cache_budget_max_technical=0.9,
                      kv_cache_budget_default=0.5)
        )

    def test_a_context_ceiling_above_the_technical_ceiling_is_named(self):
        assert ("context_ui_max", "ORDER_VIOLATION") in _codes(
            _instance(context_ui_max=131072, context_max_technical=40960)
        )

    def test_equal_sides_are_admissible(self):
        """The rule is <=, not <: the six tracked profiles run with the
        default at the ceiling."""
        assert validate_launch_fields(_instance(
            kv_cache_budget_default=0.8, kv_cache_budget_ui_max=0.8,
            kv_cache_budget_max_technical=0.8,
            context_ui_max=40960, context_max_technical=40960,
        )) == []

    @pytest.mark.parametrize("absent", [
        "kv_cache_budget_ui_max", "kv_cache_budget_max_technical",
        "context_max_technical",
    ])
    def test_a_rule_is_skipped_when_either_side_is_absent(self, absent):
        """A missing ceiling is UNRECORDED, not zero. Treating it as zero
        would refuse every row that has not been fully assessed — which is
        most of them."""
        assert validate_launch_fields(_instance(**{absent: None})) == []

    def test_an_ordering_rule_is_not_applied_over_an_invalid_value(self):
        """The operator is already being told the value is out of range; a
        second, derived complaint about the same number is noise."""
        codes = _codes(_instance(kv_cache_budget_default=40960))
        assert ("kv_cache_budget_default", "OUT_OF_RANGE") in codes
        assert ("kv_cache_budget_default", "ORDER_VIOLATION") not in codes


class TestResolveField:
    """One accessor, shared with the generator — the emitters import it
    from here through generator.core."""

    def test_it_reads_a_column(self):
        assert resolve_field(_instance(), "port") == 8001

    def test_it_reads_a_nested_fact_out_of_a_json_column(self):
        row = _instance(cli_flags=json.dumps({"runtime": {"max_batch_size": 4}}))
        assert resolve_field(row, "cli_flags.runtime.max_batch_size") == 4

    def test_it_reads_a_mapping_candidate(self):
        assert resolve_field({"port": 1}, "port") == 1

    @pytest.mark.parametrize("row, name", [
        (_instance(), "no_such_column"),
        (_instance(), "cli_flags.runtime.max_batch_size"),
        (_instance(cli_flags="not json"), "cli_flags.runtime.max_batch_size"),
        (_instance(cli_flags='{"runtime": 3}'), "cli_flags.runtime.max_batch_size"),
    ])
    def test_everything_unreadable_reads_as_unrecorded(self, row, name):
        """An absent name, an unparseable column and a path that runs off
        the end of the document are the same fact at this level: the row
        does not state it. Deciding whether that is acceptable belongs to
        the caller."""
        assert resolve_field(row, name) is None


# =====================================================================
# Intake writability
# =====================================================================

class TestIntakeClassification:

    def test_every_column_is_classified(self):
        """The coupling to the live column list. launch_schema is a leaf
        module and does not import the store, so this test is what makes a
        new column a failure here rather than a silent default."""
        classified = INTAKE_WRITABLE_COLUMNS | set(INTAKE_NOT_WRITABLE)
        unclassified = [c for c in _INSTANCE_COLUMNS if c not in classified]
        assert unclassified == [], (
            f"unclassified runtime_instances column(s): {unclassified}. A new "
            "column needs an explicit intake ruling, not a default."
        )

    def test_the_classification_names_no_column_that_does_not_exist(self):
        """The other direction: a dropped column left behind in the
        allowlist is a ruling about nothing."""
        columns = set(_INSTANCE_COLUMNS)
        stale = sorted((INTAKE_WRITABLE_COLUMNS | set(INTAKE_NOT_WRITABLE)) - columns)
        assert stale == []

    def test_no_column_is_both_writable_and_not(self):
        assert INTAKE_WRITABLE_COLUMNS & set(INTAKE_NOT_WRITABLE) == frozenset()

    @pytest.mark.parametrize("column", [
        "runtime_status", "runtime_status_since", "registered_at",
        "last_updated", "created_via", "created_by", "created_at",
    ])
    def test_the_closed_columns_are_closed(self, column):
        assert intake_writable(column) is False
        assert INTAKE_NOT_WRITABLE[column], "a refusal has to say why"

    @pytest.mark.parametrize("column", [
        "runtime_profile_id", "model_id", "runtime", "device", "client_id",
        "port", "dtype", "tool_parser", "reasoning_parser",
        "context_ui_max", "kv_cache_budget_default", "cli_flags", "chat_template",
    ])
    def test_the_open_columns_are_open(self, column):
        assert intake_writable(column) is True

    def test_an_unclassified_column_raises_rather_than_defaulting(self):
        """An unknown column is a schema change nobody has ruled on.
        Returning False would let that change land looking deliberate."""
        with pytest.raises(LaunchVocabularyError):
            intake_writable("a_column_nobody_declared")

    def test_every_launch_column_an_emitter_needs_is_writable(self):
        """An intake that cannot set a generator-required column cannot
        produce a generatable row, which would make the whole chain
        pointless. The nested facts arrive through cli_flags, which is
        open."""
        closed = sorted(
            name for name in GENERATOR_RELEVANT_PROFILE_FIELDS
            if not intake_writable(name)
        )
        assert closed == []


# =====================================================================
# chat_template rule (F152-11 opened, BL-157 AP-4-pre)
# =====================================================================

class TestChatTemplateRule:
    PINNED = "nvcr.io/nvidia/vllm@sha256:" + "5" * 64
    IN_IMAGE = "/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja"

    def _codes(self, **row):
        return [v.code for v in chat_template_violations(row)]

    def test_no_template_is_the_stock_template(self):
        assert self._codes(container_image="any:tag") == []

    def test_an_in_image_path_of_a_pinned_image_is_admitted(self):
        assert self._codes(container_image=self.PINNED, chat_template=self.IN_IMAGE) == []

    @pytest.mark.parametrize("image", [
        "nvcr.io/nvidia/vllm:26.09-py3", "nvcr.io/nvidia/vllm@sha256:abc",
        "nvcr.io/nvidia/vllm@sha256:" + "A" * 64, None,
    ])
    def test_only_a_digest_pinned_image_identifies_the_file(self, image):
        assert self._codes(container_image=image, chat_template=self.IN_IMAGE) == [
            "CHAT_TEMPLATE_IMAGE_NOT_PINNED"]

    @pytest.mark.parametrize("mounts,template", [
        ({"t": "/srv/templates:/templates:ro"}, "/templates/llama4.jinja"),
        ({"t": "/srv/llama4.jinja:" + IN_IMAGE + ":ro"}, IN_IMAGE),
    ])
    def test_a_path_under_a_mount_target_is_refused(self, mounts, template):
        row = {"container_image": self.PINNED, "chat_template": template,
               "cli_flags": json.dumps({"container": {"mounts": mounts}})}
        assert self._codes(**row) == ["CHAT_TEMPLATE_MOUNTED"]

    def test_validate_launch_fields_carries_the_rule(self):
        row = {"container_image": "x:tag", "chat_template": "rel.jinja"}
        assert ("chat_template", "CHAT_TEMPLATE_NOT_IN_IMAGE") in _codes(row)
