# ---
# Header_Standard: "V1.4"
# Title: "L1 Parser-Dependent Set Rule V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L1ParserDependentSetContractTests"
# FilePath: "tests/e3/test_l1_parser_dependent_set_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The membership rule: closed member and applicability shapes, the bare content digest,
#   unordered set semantics, and the fail-closed resolution that refuses an unresolved
#   condition rather than dropping the member it governs.
# Version: "0.1.0"
# DocID: "e3-llmac-l1-parser-dependent-set-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L1ParserDependentSetV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The rule decides nothing, so the tests are about what it refuses to let a later decision
assume. The sharpest is the unresolved conditional: dropping it would turn a blocked derivation
into a complete-looking one, which is exactly how a parser binding could come to rest on a
guess. There is no SKIP token here and no third resolution value.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import l1_parser_dependent_set_v1 as rule
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import catalog as cat

MODULE_PATH = pathlib.Path(rule.__file__)

DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64
DIGEST_D = "d" * 64

CHANNEL = rule.CONDITION_DECLARED_REASONING_CHANNEL


# A sentinel, not `None`: a test needs to force `mode=None` and `mode=""` through the helper,
# and an `or` default would quietly turn either back into MANDATORY.
_UNSET = object()


def member(entry_id="qualification-l1-tool-contract", digest=DIGEST_A, mode=_UNSET,
           condition=_UNSET, **overrides):
    """A mandatory member OMITS `condition`; only a conditional one carries it."""
    applicability = {"mode": rule.APPLICABILITY_MANDATORY if mode is _UNSET else mode}
    if condition is not _UNSET:
        applicability["condition"] = condition
    elif applicability["mode"] == rule.APPLICABILITY_CONDITIONAL:
        applicability["condition"] = CHANNEL
    block = {
        "catalog_entry_id": entry_id,
        "entry_version": "v1",
        "entry_kind": cat.ENTRY_KIND_CATALOG,
        "body_digest": digest,
        "applicability": applicability,
    }
    block.update(overrides)
    return block


def members():
    """The exact v1 set, in the one canonical order: ascending by (id, version)."""
    return [
        member(
            "qualification-l1-channel-separation",
            DIGEST_C,
            mode=rule.APPLICABILITY_CONDITIONAL,
            condition=CHANNEL,
        ),
        member("qualification-l1-nonexistent-tool", DIGEST_B),
        member("qualification-l1-tool-contract", DIGEST_A),
        member("qualification-l1-tool-error-recovery", DIGEST_D),
    ]


def block(**overrides):
    body = {
        rule.SCHEMA_FIELD: rule.SCHEMA_V1,
        "rule_id": rule.RULE_ID,
        "rule_version": rule.RULE_VERSION,
        "assessment_contract_version": rule.ASSESSMENT_CONTRACT_VERSION,
        "membership": rule.MEMBERSHIP_UNORDERED,
        "members": members(),
    }
    body.update(overrides)
    return body


class TestTheRuleShapeIsClosed:
    def test_the_canonical_rule_validates(self):
        assert rule.validate_rule(block()) == block()

    def test_the_field_set_is_the_declared_one(self):
        assert sorted(block()) == sorted(rule.RULE_FIELDS)

    def test_the_rule_canonicalizes(self):
        validated = rule.validate_rule(block())
        assert json.loads(canonical_bytes(validated).decode("utf-8")) == validated

    @pytest.mark.parametrize("name", rule.RULE_FIELDS)
    def test_a_missing_rule_field_is_refused(self, name):
        body = block()
        body.pop(name)
        with pytest.raises(rule.L1ParserDependentSetError, match="missing required field"):
            rule.validate_rule(body)

    def test_an_unknown_rule_field_is_refused(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="unknown field"):
            rule.validate_rule(block(order=["a", "b"]))

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="must be a mapping"):
            rule.validate_rule(["not", "a", "rule"])

    @pytest.mark.parametrize("bad", [2, 0, "1", 1.0, True, None])
    def test_any_other_schema_version_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match=rule.SCHEMA_FIELD):
            rule.validate_rule(block(**{rule.SCHEMA_FIELD: bad}))

    @pytest.mark.parametrize("bad", ["qualification-l1-set", "", None])
    def test_a_wrong_rule_id_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="rule_id"):
            rule.validate_rule(block(rule_id=bad))

    @pytest.mark.parametrize("bad", ["v2", "1", "", None])
    def test_a_wrong_rule_version_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="rule_version"):
            rule.validate_rule(block(rule_version=bad))

    @pytest.mark.parametrize("bad", ["assessment-contract@v1", "", None])
    def test_a_contract_version_other_than_v2_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="assessment_contract_version"):
            rule.validate_rule(block(assessment_contract_version=bad))

    def test_the_rule_binds_to_the_v2_contract(self):
        assert rule.ASSESSMENT_CONTRACT_VERSION == "assessment-contract@v2"


class TestTheExactMembershipIsContractEnforced:
    """v1's meaning lives in the contract, not only in the catalog fixture."""

    def test_the_frozen_membership_is_the_four_pairs(self):
        assert rule.MEMBER_KEYS == (
            ("qualification-l1-channel-separation", "v1"),
            ("qualification-l1-nonexistent-tool", "v1"),
            ("qualification-l1-tool-contract", "v1"),
            ("qualification-l1-tool-error-recovery", "v1"),
        )

    def test_the_frozen_applicability_is_three_mandatory_and_one_conditional(self):
        modes = [mode for mode, _condition in rule.MEMBER_APPLICABILITY.values()]
        assert modes.count(rule.APPLICABILITY_MANDATORY) == 3
        assert modes.count(rule.APPLICABILITY_CONDITIONAL) == 1

    def test_only_channel_separation_may_carry_the_condition(self):
        conditioned = [
            key for key, (_mode, condition) in rule.MEMBER_APPLICABILITY.items() if condition
        ]
        assert conditioned == [("qualification-l1-channel-separation", "v1")]
        assert rule.MEMBER_APPLICABILITY[conditioned[0]][1] == CHANNEL

    def test_the_frozen_map_carries_no_digest(self):
        """Identity and applicability only -- a digest table here would be a second source."""
        for value in rule.MEMBER_APPLICABILITY.values():
            for item in value:
                assert item is None or len(str(item)) != 64

    def test_the_module_hard_codes_no_digest_anywhere(self):
        """Member digests are derived from the live task bodies, never restated here."""
        import re

        source = MODULE_PATH.read_text(encoding="utf-8")
        assert re.search(r"\b[0-9a-f]{64}\b", source) is None

    def test_the_module_exposes_no_digest_table(self):
        for name in ("MEMBER_DIGESTS", "DIGESTS", "MEMBER_BODY_DIGESTS", "EXPECTED_DIGESTS"):
            assert not hasattr(rule, name), name

    def test_the_only_digest_source_is_the_production_function(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "body_digest" in source
        assert "hashlib" not in source

    def test_the_per_member_condition_guard_is_unreachable_while_one_token_exists(self):
        """Recorded, not pretended: `validate_applicability` already restricts `condition` to
        the single admitted token, so a conditional member cannot reach the per-member check
        with a wrong one. The guard is kept because it becomes load-bearing at a second token."""
        assert len(rule.CONDITIONS) == 1
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert 'applicability.get("condition") == condition' in source

    def test_a_missing_member_is_refused(self):
        short = members()[:-1]
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(block(members=short))

    def test_an_added_member_is_refused(self):
        extra = members() + [member("qualification-l0-minimum-streaming", "f" * 64)]
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(block(members=extra))

    def test_a_substituted_member_is_refused(self):
        swapped = members()
        swapped[1] = member("qualification-l0-clean-restart", DIGEST_B)
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(block(members=swapped))

    def test_a_second_version_of_a_member_is_refused(self):
        other = member("qualification-l1-tool-contract", DIGEST_B)
        other["entry_version"] = "v2"
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(block(members=members() + [other]))

    def test_a_member_at_the_wrong_version_is_refused(self):
        wrong = members()
        wrong[2]["entry_version"] = "v2"
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(block(members=wrong))

    def test_a_mandatory_member_declared_conditional_is_refused(self):
        drifted = members()
        drifted[2]["applicability"] = {"mode": "CONDITIONAL", "condition": CHANNEL}
        with pytest.raises(rule.L1ParserDependentSetError, match="fixes it as MANDATORY"):
            rule.validate_rule(block(members=drifted))

    def test_the_conditional_member_declared_mandatory_is_refused(self):
        drifted = members()
        drifted[0]["applicability"] = {"mode": "MANDATORY"}
        with pytest.raises(rule.L1ParserDependentSetError, match="fixes it as CONDITIONAL"):
            rule.validate_rule(block(members=drifted))

    def test_a_duplicate_member_is_refused(self):
        doubled = members() + [member("qualification-l1-tool-contract", DIGEST_A)]
        with pytest.raises(rule.L1ParserDependentSetError, match="twice; membership is a set"):
            rule.validate_rule(block(members=doubled))

    @pytest.mark.parametrize("bad", [[], "members", None, {}])
    def test_an_empty_or_non_list_membership_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="members must be a non-empty"):
            rule.validate_rule(block(members=bad))


class TestMembershipIsUnorderedButCanonicallySerialized:
    def test_the_membership_marker_is_unordered(self):
        assert rule.MEMBERSHIP_UNORDERED == "UNORDERED"
        assert block()["membership"] == rule.MEMBERSHIP_UNORDERED

    @pytest.mark.parametrize("bad", ["ORDERED", "SEQUENCE", "", None])
    def test_any_other_membership_marker_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="order belongs to"):
            rule.validate_rule(block(membership=bad))

    def test_the_canonical_order_is_id_then_version_ascending(self):
        assert rule.CANONICAL_ORDER == "CATALOG_ENTRY_ID_THEN_ENTRY_VERSION_ASCENDING"
        assert rule.MEMBER_KEYS == tuple(sorted(rule.MEMBER_APPLICABILITY))

    def test_the_canonical_order_validates(self):
        assert rule.validate_rule(block())
        observed = [(e["catalog_entry_id"], e["entry_version"]) for e in members()]
        assert observed == list(rule.MEMBER_KEYS)

    def test_a_reversed_member_list_is_refused(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="canonical spelling"):
            rule.validate_rule(block(members=list(reversed(members()))))

    def test_a_swapped_pair_is_refused(self):
        swapped = members()
        swapped[0], swapped[1] = swapped[1], swapped[0]
        with pytest.raises(rule.L1ParserDependentSetError, match="canonical spelling"):
            rule.validate_rule(block(members=swapped))

    def test_every_non_canonical_permutation_is_refused(self):
        import itertools

        canonical = members()
        for permuted in itertools.permutations(range(len(canonical))):
            if list(permuted) == list(range(len(canonical))):
                continue
            shuffled = [canonical[index] for index in permuted]
            with pytest.raises(rule.L1ParserDependentSetError):
                rule.validate_rule(block(members=shuffled))

    def test_a_reordering_really_would_change_the_digest(self):
        """Why the order is fixed: `canonical_bytes` sorts keys but not list items."""
        assert cat.body_digest({"members": members()}) != cat.body_digest(
            {"members": list(reversed(members()))}
        )

    def test_object_key_order_is_already_normalized(self):
        """The member list is the only representation freedom; keys are sorted for us."""
        assert cat.body_digest({"a": 1, "b": 2}) == cat.body_digest({"b": 2, "a": 1})

    def test_canonical_order_is_representation_only(self):
        """It fixes one spelling; it says nothing about the order tasks run in."""
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "no execution sequence and no plan binding order live here" in source
        for name in ("execution_order", "run_order", "sequence"):
            assert name not in rule.RULE_FIELDS
            assert name not in rule.MEMBER_FIELDS

    def test_the_effective_set_is_still_order_free_in_meaning(self):
        """The refusal is about serialization; the arithmetic itself has no order."""
        forward = rule.effective_member_ids(members(), {CHANNEL: True})
        backward = rule.effective_member_ids(list(reversed(members())), {CHANNEL: True})
        assert sorted(forward) == sorted(backward)

    def test_the_rule_declares_no_ordering_field(self):
        for name in ("order", "ordered_members", "position"):
            assert name not in rule.RULE_FIELDS
            assert name not in rule.MEMBER_FIELDS

    def test_the_rule_declares_no_binding_triple(self):
        """Task/evaluator/result-schema binding belongs to the plan, not to a set rule."""
        for name in ("evaluator_binding_ref", "result_schema_binding_ref", "task_binding_ref"):
            assert name not in rule.MEMBER_FIELDS


class TestTheMemberShapeIsPinned:
    @pytest.mark.parametrize("name", rule.MEMBER_FIELDS)
    def test_a_missing_member_field_is_refused(self, name):
        entry = member()
        entry.pop(name)
        with pytest.raises(rule.L1ParserDependentSetError, match="missing required field"):
            rule.validate_member(entry)

    def test_an_unknown_member_field_is_refused(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="unknown field"):
            rule.validate_member(member(binding_ref="catalog:x/v1/" + DIGEST_A))

    @pytest.mark.parametrize("bad", ["", "   ", None, 7])
    def test_a_blank_identity_or_version_is_refused(self, bad):
        for name in ("catalog_entry_id", "entry_version"):
            with pytest.raises(rule.L1ParserDependentSetError, match=name):
                rule.validate_member(member(**{name: bad}))

    @pytest.mark.parametrize("bad", ["RESULT_SCHEMA", "DEVICE_DESCRIPTOR", "", None])
    def test_a_member_that_is_not_a_task_entry_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="entry_kind"):
            rule.validate_member(member(entry_kind=bad))

    @pytest.mark.parametrize(
        "bad",
        ["", "abc", "A" * 64, "a" * 63, "a" * 65, None, 7, "sha256:" + "a" * 64],
    )
    def test_a_malformed_digest_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="body_digest"):
            rule.validate_member(member(digest=bad))

    def test_a_binding_ref_is_not_a_digest(self):
        ref = f"catalog:qualification-l1-tool-contract/v1/{DIGEST_A}"
        with pytest.raises(rule.L1ParserDependentSetError, match="body_digest"):
            rule.validate_member(member(digest=ref))

    def test_the_digest_is_the_catalog_content_digest(self):
        """Produced by the production function, over a body -- nothing else has this shape."""
        produced = cat.body_digest({"role": "TASK"})
        assert len(produced) == 64 and produced.islower()
        assert rule.validate_member(member(digest=produced))

    def test_the_module_names_no_event_or_file_digest_source(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        for token in ("frozen_digest", "event_digest", "read_bytes", "sha256(", "file_digest"):
            assert token not in source, token


class TestApplicabilityIsClosedAndFailsClosed:
    def test_the_two_modes_are_the_only_ones(self):
        assert sorted(rule.APPLICABILITY_MODES) == sorted(["MANDATORY", "CONDITIONAL"])

    def test_the_one_condition_token_is_the_reasoning_channel(self):
        assert rule.CONDITIONS == ("DECLARED_REASONING_CHANNEL",)

    def test_the_applicability_field_set_is_discriminated_by_mode(self):
        assert rule.APPLICABILITY_FIELDS_BY_MODE == {
            "MANDATORY": ("mode",),
            "CONDITIONAL": ("mode", "condition"),
        }

    def test_a_missing_mode_is_refused(self):
        entry = member()
        entry["applicability"].pop("mode")
        with pytest.raises(rule.L1ParserDependentSetError, match="mode must be one of"):
            rule.validate_member(entry)

    def test_a_conditional_missing_its_condition_is_refused(self):
        entry = member(mode=rule.APPLICABILITY_CONDITIONAL)
        entry["applicability"].pop("condition")
        with pytest.raises(rule.L1ParserDependentSetError, match="missing required field"):
            rule.validate_member(entry)

    def test_an_unknown_applicability_field_is_refused(self):
        entry = member()
        entry["applicability"]["default"] = True
        with pytest.raises(rule.L1ParserDependentSetError, match="unknown field"):
            rule.validate_member(entry)

    @pytest.mark.parametrize("bad", ["OPTIONAL", "SKIP", "", None, "mandatory"])
    def test_an_unknown_mode_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="mode must be one of"):
            rule.validate_member(member(mode=bad))

    def test_a_mandatory_member_carries_no_condition(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="conditional on nothing"):
            rule.validate_member(member(condition=CHANNEL))

    def test_a_mandatory_member_may_not_carry_a_null_condition_either(self):
        """The correction: a serialized null cannot be appended to the ledger at all."""
        with pytest.raises(rule.L1ParserDependentSetError, match="OMITTED rather than"):
            rule.validate_member(member(condition=None))

    def test_a_mandatory_member_omits_the_field_entirely(self):
        assert member()["applicability"] == {"mode": "MANDATORY"}
        assert "condition" not in member()["applicability"]

    @pytest.mark.parametrize("bad", [None, "", "HAS_REASONING", "DECLARED_TOOL_PARSER"])
    def test_a_conditional_member_needs_the_known_token(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="condition must be one of"):
            rule.validate_member(member(mode=rule.APPLICABILITY_CONDITIONAL, condition=bad))

    def test_the_three_resolutions_are_declared(self):
        assert rule.CONDITION_RESOLUTIONS == {
            "true": "REQUIRED",
            "false": "OUT_OF_SCOPE",
            "unresolved": "BLOCKS_COMPLETENESS",
        }

    @pytest.mark.parametrize("token", rule.FORBIDDEN_RESOLUTION_TOKENS)
    def test_no_skip_style_token_exists_anywhere(self, token):
        assert token not in rule.CONDITION_RESOLUTIONS.values()
        assert token not in rule.APPLICABILITY_MODES

    def test_the_module_declares_the_forbidden_vocabulary_explicitly(self):
        assert "SKIP" in rule.FORBIDDEN_RESOLUTION_TOKENS
        assert "NOT_APPLICABLE" in rule.FORBIDDEN_RESOLUTION_TOKENS


class TestTheEffectiveSetArithmetic:
    def test_a_true_condition_includes_the_conditional_member(self):
        effective = rule.effective_member_ids(members(), {CHANNEL: True})
        assert "qualification-l1-channel-separation@v1" in effective
        assert len(effective) == 4

    def test_a_false_condition_leaves_it_out_of_scope(self):
        effective = rule.effective_member_ids(members(), {CHANNEL: False})
        assert "qualification-l1-channel-separation@v1" not in effective
        assert len(effective) == 3

    def test_the_mandatory_members_are_always_effective(self):
        for resolved in (True, False):
            effective = rule.effective_member_ids(members(), {CHANNEL: resolved})
            for entry_id in (
                "qualification-l1-tool-contract@v1",
                "qualification-l1-nonexistent-tool@v1",
                "qualification-l1-tool-error-recovery@v1",
            ):
                assert entry_id in effective

    def test_an_unresolved_condition_is_refused_not_dropped(self):
        """Dropping it would turn a blocked derivation into a complete-looking one."""
        with pytest.raises(rule.L1ParserDependentSetError, match="never dropped"):
            rule.effective_member_ids(members(), {})

    @pytest.mark.parametrize("bad", ["SKIP", "true", 1, 0, None, "UNRESOLVED"])
    def test_a_non_bool_resolution_is_refused(self, bad):
        with pytest.raises(rule.L1ParserDependentSetError, match="must be a bool"):
            rule.effective_member_ids(members(), {CHANNEL: bad})

    def test_the_refusal_names_the_absent_skip_token(self):
        with pytest.raises(rule.L1ParserDependentSetError) as refused:
            rule.effective_member_ids(members(), {CHANNEL: "SKIP"})
        assert "no SKIP token" in str(refused.value)

    def test_a_resolution_for_an_unused_condition_is_harmless(self):
        effective = rule.effective_member_ids(members(), {CHANNEL: True, "OTHER": False})
        assert len(effective) == 4

    def test_the_arithmetic_is_order_independent(self):
        forward = rule.effective_member_ids(members(), {CHANNEL: True})
        backward = rule.effective_member_ids(list(reversed(members())), {CHANNEL: True})
        assert sorted(forward) == sorted(backward)

    def test_a_non_mapping_resolution_set_is_refused(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="must be a mapping"):
            rule.effective_member_ids(members(), ["DECLARED_REASONING_CHANNEL"])


class TestTheCompletenessRuleIsDeclaredNotImplemented:
    def test_the_five_requirements_are_declared(self):
        assert rule.COMPLETENESS_REQUIREMENTS == (
            "every_mandatory_and_applicable_conditional_member_present",
            "exact_authorized_identity_version_and_body_digest",
            "exactly_one_judged_result_per_effective_member",
            "authoritative_outcome_pass_for_every_effective_member",
            "no_result_for_an_out_of_scope_conditional_member",
        )

    def test_exactly_one_pass_per_effective_member_is_among_them(self):
        joined = " ".join(rule.COMPLETENESS_REQUIREMENTS)
        assert "exactly_one_judged_result_per_effective_member" in joined
        assert "authoritative_outcome_pass_for_every_effective_member" in joined

    def test_an_out_of_scope_member_must_carry_no_result(self):
        assert "no_result_for_an_out_of_scope_conditional_member" in rule.COMPLETENESS_REQUIREMENTS

    def test_the_five_blockers_are_declared(self):
        assert sorted(rule.COMPLETENESS_BLOCKERS) == sorted(
            ["MISSING", "DUPLICATE", "DIVERGENT", "UNAUTHORIZED", "NOT_PASS"]
        )

    def test_the_module_states_that_blocking_rewrites_nothing(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "operational_binding_confirmed" in source
        assert "NO DECISION FUNCTION LIVES HERE" in source

    def test_no_completeness_function_exists(self):
        for name in ("is_complete", "derive", "evaluate", "check_completeness", "confirm"):
            assert not hasattr(rule, name), name

    def test_the_module_exports_only_validators_and_pure_views(self):
        functions = sorted(
            name
            for name, value in vars(rule).items()
            if not name.startswith("_")
            and callable(value)
            and not isinstance(value, type)
            and getattr(value, "__module__", "") == rule.__name__
        )
        assert functions == [
            "effective_member_ids",
            "member_digests",
            "validate_applicability",
            "validate_member",
            "validate_rule",
        ]

    def test_the_only_exported_type_is_the_refusal(self):
        types = sorted(
            name
            for name, value in vars(rule).items()
            if not name.startswith("_")
            and isinstance(value, type)
            and getattr(value, "__module__", "") == rule.__name__
        )
        assert types == ["L1ParserDependentSetError"]

    def test_the_rule_states_no_run_validity_or_outcome_vocabulary(self):
        for name in ("RUN_VALIDITY", "INVALID_REASONS", "OUTCOMES", "FAILURE_CLASSES"):
            assert not hasattr(rule, name), name


class TestOwnershipIsDeclared:
    def test_the_four_owners_are_named(self):
        assert rule.OWNERSHIP == {
            "authors": "AP-5a3c",
            "live_authorizes": "AP-5a4",
            "resolves_applicability": "AP-6a",
            "consumes_and_derives": "AP-6b",
        }

    def test_applicability_resolution_is_ap6a_s(self):
        assert rule.OWNERSHIP["resolves_applicability"] == "AP-6a"

    def test_derivation_is_ap6b_s(self):
        assert rule.OWNERSHIP["consumes_and_derives"] == "AP-6b"

    def test_this_slice_only_authors(self):
        assert rule.OWNERSHIP["authors"] == "AP-5a3c"
        assert rule.OWNERSHIP["live_authorizes"] != rule.OWNERSHIP["authors"]


class TestTheRuleIsRuntimeNeutralAndSelfContained:
    @pytest.mark.parametrize("token", ["vllm", "sglang", "trtllm", "ollama", "127.0.0.1", "spark"])
    def test_no_runtime_or_host_token_appears(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    @pytest.mark.parametrize(
        "module", ["driver", "client", "evidence", "manifest", "d21", "probe_specs", "validity"]
    )
    def test_the_module_reaches_no_run_machinery(self, module):
        assert f"llmac.{module}" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_only_llmac_import_is_the_catalog_digest_and_kind(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        imports = [line.strip() for line in source.splitlines() if "Gepetto.E3.llmac" in line]
        assert imports == [
            "from Gepetto.E3.llmac.ledger.catalog import ENTRY_KIND_CATALOG, body_digest"
        ]

    def test_the_module_invents_no_second_catalog_or_registry(self):
        source = MODULE_PATH.read_text(encoding="utf-8").casefold()
        for token in ("registry", "grouping", "second catalog", "sqlite", "insert into"):
            assert token not in source, token
