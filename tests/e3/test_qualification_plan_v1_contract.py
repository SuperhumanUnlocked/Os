# ---
# Header_Standard: "V1.4"
# Title: "Qualification Plan V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationPlanContractTests"
# FilePath: "tests/e3/test_qualification_plan_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The plan schema: closed plan and task field sets, the four placement vocabularies, the
#   binding grammar proven interoperable with the ledger's, ordered non-duplicate tasks,
#   the pointed alias refusals, and a per-field perturbation guard over every task field.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-plan-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.QualificationPlanV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The plan describes what must be measured; every refusal here is about a claim it must not
make. It may not resolve a binding, name a campaign, carry an identity of its own, or reach
Visit B -- and the perturbation guard exists so a task field added later cannot arrive unchecked.
"""

import ast
import pathlib

import pytest

from Gepetto.E3.llmac import manifest
from Gepetto.E3.llmac.contracts import qualification_plan_v1 as qp
from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import catalog

DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64

CONTRACT_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "Gepetto" / "E3" / "llmac" / "contracts" / "qualification_plan_v1.py"
)


def ref(entry="l1-tool-selection", version="v1", digest=DIGEST_A):
    return f"catalog:{entry}/{version}/{digest}"


def task(**overrides):
    block = {
        "task_binding_ref": ref("l1-tool-selection", "v1", DIGEST_A),
        "evaluator_binding_ref": ref("d21-fc", "v1", DIGEST_B),
        "result_schema_binding_ref": ref("fc-result", "v1", DIGEST_C),
        "layer": "L1",
        "partition": "Evaluation",
        "capability_pack": "tool-use",
        "sampling_regime": "canonical",
    }
    block.update(overrides)
    return block


RULE_REF = f"catalog:qualification-l1-parser-dependent-set/v1/{DIGEST_B}"


def plan(**overrides):
    body = {
        "plan_schema_version": qp.PLAN_SCHEMA_VERSION,
        "qualification_plan_version": "visit-a-pilot@v1",
        "assessment_contract_version": "assessment-contract@v1",
        "visit": qp.VISIT_A,
        "applicability_rule_binding_ref": RULE_REF,
        "tasks": [task()],
    }
    body.update(overrides)
    return body


def imported_modules(path):
    """Every dotted module name the file reaches, nesting and deferred imports included."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


class TestAValidPlanIsAccepted:
    def test_a_one_task_plan_validates(self):
        assert qp.validate_plan(plan()) is not None

    def test_validation_returns_the_supplied_mapping_itself(self):
        supplied = plan()
        assert qp.validate_plan(supplied) is supplied

    def test_a_multi_layer_plan_validates(self):
        tasks = [
            task(task_binding_ref=ref("l0-feasibility", "v1", DIGEST_A), layer="L0",
                 partition="Boot", capability_pack="none"),
            task(),
            task(task_binding_ref=ref("l2-core-pack", "v1", DIGEST_B), layer="L2",
                 capability_pack="reasoning"),
            task(task_binding_ref=ref("l4-warm-steady", "v1", DIGEST_C), layer="L4",
                 partition="Calibration", sampling_regime="production"),
        ]
        assert qp.validate_plan(plan(tasks=tasks))["tasks"] == tasks

    def test_the_declared_task_order_is_preserved(self):
        first = task(layer="L4")
        second = task(layer="L0")
        validated = qp.validate_plan(plan(tasks=[first, second]))
        assert [entry["layer"] for entry in validated["tasks"]] == ["L4", "L0"]

    def test_the_plan_carries_no_identity_field(self):
        assert not {"plan_id", "record_digest", "body_digest"} & set(qp.PLAN_FIELDS)
        assert not hasattr(qp, "seal_plan")


class TestTheFieldSetsAreExact:
    def test_the_plan_field_set(self):
        assert qp.PLAN_FIELDS == (
            "plan_schema_version",
            "qualification_plan_version",
            "assessment_contract_version",
            "visit",
            "applicability_rule_binding_ref",
            "tasks",
        )

    def test_the_task_field_set(self):
        assert qp.TASK_FIELDS == (
            "task_binding_ref",
            "evaluator_binding_ref",
            "result_schema_binding_ref",
            "layer",
            "partition",
            "capability_pack",
            "sampling_regime",
        )

    @pytest.mark.parametrize("name", qp.PLAN_FIELDS)
    def test_a_missing_plan_field_refuses(self, name):
        body = plan()
        del body[name]
        with pytest.raises(qp.QualificationPlanError, match=f"is missing {name}"):
            qp.validate_plan(body)

    @pytest.mark.parametrize("name", qp.TASK_FIELDS)
    def test_a_missing_task_field_refuses(self, name):
        block = task()
        del block[name]
        with pytest.raises(qp.QualificationPlanError, match=f"is missing {name}"):
            qp.validate_plan(plan(tasks=[block]))

    def test_an_unknown_plan_field_refuses(self):
        with pytest.raises(qp.QualificationPlanError, match="unknown field\\(s\\) notes"):
            qp.validate_plan(plan(notes="a helpful remark"))

    def test_an_unknown_task_field_refuses(self):
        with pytest.raises(qp.QualificationPlanError, match="unknown field\\(s\\) trial_count"):
            qp.validate_plan(plan(tasks=[task(trial_count=3)]))

    def test_the_plan_must_be_a_mapping(self):
        with pytest.raises(qp.QualificationPlanError, match="must be a mapping"):
            qp.validate_plan([("visit", qp.VISIT_A)])

    def test_a_task_must_be_a_mapping(self):
        with pytest.raises(qp.QualificationPlanError, match=r"tasks\[0\] must be a mapping"):
            qp.validate_plan(plan(tasks=["l1-tool-selection@v1"]))


class TestTheVocabularies:
    def test_the_layer_vocabulary_equals_the_manifest_declaration(self):
        assert qp.PLAN_LAYERS == manifest.QUALIFICATION_LAYERS

    def test_the_contract_declares_the_layers_without_importing_the_manifest(self):
        """Equality is proven, not obtained: an import here would make the test tautological."""
        reached = imported_modules(CONTRACT_PATH)
        assert "Gepetto.E3.llmac.manifest" not in reached
        assert not {name for name in reached if name.startswith("Gepetto.E3.llmac.ledger")}

    @pytest.mark.parametrize("layer", qp.PLAN_LAYERS)
    def test_every_declared_layer_is_accepted(self, layer):
        assert qp.validate_plan(plan(tasks=[task(layer=layer)]))["tasks"][0]["layer"] == layer

    @pytest.mark.parametrize("value", ["L6", "l1", "L1 ", 1, None, "L"])
    def test_a_layer_outside_the_vocabulary_refuses(self, value):
        with pytest.raises(qp.QualificationPlanError, match="layer must be one of"):
            qp.validate_plan(plan(tasks=[task(layer=value)]))

    def test_the_partition_vocabulary_is_the_frozen_five(self):
        assert qp.PARTITIONS == (
            "Boot",
            "Calibration",
            "Evaluation",
            "Holdout",
            "Regression Sentinels",
        )

    @pytest.mark.parametrize("partition", qp.PARTITIONS)
    def test_every_declared_partition_is_accepted(self, partition):
        validated = qp.validate_plan(plan(tasks=[task(partition=partition)]))
        assert validated["tasks"][0]["partition"] == partition

    @pytest.mark.parametrize("value", ["Bootstrap", "boot", "regression sentinels", "", None])
    def test_a_partition_outside_the_vocabulary_refuses(self, value):
        with pytest.raises(qp.QualificationPlanError, match="partition must be one of"):
            qp.validate_plan(plan(tasks=[task(partition=value)]))

    def test_the_admitted_visit_set_is_visit_a_alone(self):
        assert qp.PLAN_VISITS == (qp.VISIT_A,)

    @pytest.mark.parametrize("name", ["capability_pack", "sampling_regime"])
    @pytest.mark.parametrize("value", ["core", "none", "tool-use", "canonical", "v1.2", "a"])
    def test_a_token_field_accepts_a_strict_token(self, name, value):
        assert qp.validate_plan(plan(tasks=[task(**{name: value})]))["tasks"][0][name] == value

    @pytest.mark.parametrize("name", ["capability_pack", "sampling_regime"])
    @pytest.mark.parametrize(
        "value", ["", " ", "core pack", "-core", "core/pack", "core;rm", None, 1, ["core"]]
    )
    def test_a_token_field_refuses_a_loose_value(self, name, value):
        with pytest.raises(qp.QualificationPlanError, match=name):
            qp.validate_plan(plan(tasks=[task(**{name: value})]))


class TestTheTaskList:
    def test_tasks_must_be_a_list_not_a_tuple(self):
        with pytest.raises(qp.QualificationPlanError, match="tasks must be a list, got tuple"):
            qp.validate_plan(plan(tasks=(task(),)))

    @pytest.mark.parametrize("value", [None, {}, "l1-tool-selection", 1])
    def test_tasks_must_be_a_list(self, value):
        with pytest.raises(qp.QualificationPlanError, match="tasks must be a list"):
            qp.validate_plan(plan(tasks=value))

    def test_an_empty_task_list_refuses(self):
        with pytest.raises(qp.QualificationPlanError, match="must name at least one task"):
            qp.validate_plan(plan(tasks=[]))

    def test_two_byte_identical_tasks_refuse(self):
        with pytest.raises(qp.QualificationPlanError, match=r"tasks\[1\] is byte-identical"):
            qp.validate_plan(plan(tasks=[task(), task()]))

    def test_a_duplicate_is_caught_across_key_order(self):
        reordered = dict(reversed(list(task().items())))
        with pytest.raises(qp.QualificationPlanError, match="byte-identical"):
            qp.validate_plan(plan(tasks=[task(), reordered]))

    def test_a_duplicate_is_caught_at_a_distance(self):
        with pytest.raises(qp.QualificationPlanError, match=r"tasks\[2\] is byte-identical"):
            qp.validate_plan(plan(tasks=[task(), task(layer="L0"), task()]))

    def test_tasks_differing_in_one_field_are_two_tasks(self):
        assert len(qp.validate_plan(plan(tasks=[task(), task(layer="L2")]))["tasks"]) == 2


class TestTheBindingGrammar:
    @pytest.mark.parametrize("name", qp.TASK_BINDING_FIELDS)
    def test_a_binding_field_accepts_a_well_formed_reference(self, name):
        value = ref("some-entry.v2", "v3", DIGEST_C)
        assert qp.validate_plan(plan(tasks=[task(**{name: value})]))["tasks"][0][name] == value

    @pytest.mark.parametrize("name", qp.TASK_BINDING_FIELDS)
    @pytest.mark.parametrize(
        "value",
        [
            "the L1 tool-selection task, version 1",
            "l1-tool-selection@v1",
            "catalog:l1/v1/abc123",
            "catalog:l1/v1/" + "A" * 64,
            "catalog:l1/v1/" + "a" * 63,
            "catalog:l1/v1/" + "a" * 65,
            "catalog:l1/v1",
            "catalog:/v1/" + DIGEST_A,
            "catalog:l1//" + DIGEST_A,
            "specification:l1/v1/" + DIGEST_A,
            "catalog:../etc/v1/" + DIGEST_A,
            "catalog:l1/v1/" + DIGEST_A + " ",
            "catalog:l1/v1/" + DIGEST_A + "; rm -rf /",
            "$(catalog:l1/v1/" + DIGEST_A + ")",
            DIGEST_A,
            None,
            1,
            ["catalog:l1/v1/" + DIGEST_A],
        ],
    )
    def test_a_binding_field_refuses_anything_else(self, name, value):
        with pytest.raises(qp.QualificationPlanError, match=name):
            qp.validate_plan(plan(tasks=[task(**{name: value})]))

    def test_a_reference_produced_by_the_ledger_is_accepted(self):
        """Interop, not a copy: the plan must admit exactly what the catalog hands out."""
        produced = catalog.binding_ref("l1-tool-selection", "v1", DIGEST_A)
        assert qp.validate_binding_ref(produced, "ref") == produced

    @pytest.mark.parametrize(
        "entry,version",
        [
            ("l1-tool-selection", "v1"),
            ("s2a-acceptance-demo", "v1"),
            ("scenario-demo-fc", "v12"),
            ("a", "b"),
            ("entry.with.dots", "v1.2.3"),
            ("entry-with-dashes", "V1"),
            ("entry_with_underscores", "v_1"),
        ],
    )
    def test_the_two_grammars_agree_on_what_they_admit(self, entry, version):
        produced = catalog.binding_ref(entry, version, DIGEST_B)
        assert catalog.BINDING_RE.fullmatch(produced)
        assert qp.BINDING_RE.fullmatch(produced)

    @pytest.mark.parametrize(
        "value",
        [
            "catalog:l1/v1/" + "A" * 64,
            "catalog:-l1/v1/" + DIGEST_A,
            "catalog:l1/v1/xyz",
            "catalog:l1 /v1/" + DIGEST_A,
            "catalog:l1/v1/" + DIGEST_A + "x",
        ],
    )
    def test_the_two_grammars_agree_on_what_they_refuse(self, value):
        assert catalog.BINDING_RE.fullmatch(value) is None
        assert qp.BINDING_RE.fullmatch(value) is None

    def test_the_plan_resolves_nothing(self):
        """Existence, authority and divergence stay the ledger's three refusals."""
        for name in ("resolve_binding", "read_body", "find_entry", "author_entry"):
            assert not hasattr(qp, name), name


class TestTheApplicabilityRuleBinding:
    """The plan binds the authorized set rule and restates nothing from it. Everything the rule
    owns -- who is a member, under what condition, in what mode, resolved which way -- stays
    there, because a copy could disagree with the rule a run was judged against."""

    # Tokens the set rule owns. None may appear in the contract that binds it.
    RULE_TOKENS = (
        "DECLARED_REASONING_CHANNEL",
        "L1_PARSER_DEPENDENT_SET",
        "OUT_OF_SCOPE",
        "BLOCKS_COMPLETENESS",
        "qualification-l1-channel-separation",
        "qualification-l1-nonexistent-tool",
        "qualification-l1-tool-contract",
        "qualification-l1-tool-error-recovery",
    )

    def test_the_field_is_declared_plan_level(self):
        assert qp.PLAN_BINDING_FIELDS == ("applicability_rule_binding_ref",)
        assert set(qp.PLAN_BINDING_FIELDS) <= set(qp.PLAN_FIELDS)
        assert not set(qp.PLAN_BINDING_FIELDS) & set(qp.TASK_FIELDS)

    def test_the_field_is_required(self):
        body = plan()
        del body["applicability_rule_binding_ref"]
        with pytest.raises(
            qp.QualificationPlanError, match="is missing applicability_rule_binding_ref"
        ):
            qp.validate_plan(body)

    def test_a_well_formed_reference_is_accepted(self):
        assert qp.validate_plan(plan())["applicability_rule_binding_ref"] == RULE_REF

    def test_a_reference_produced_by_the_ledger_is_accepted(self):
        produced = catalog.binding_ref("qualification-l1-parser-dependent-set", "v1", DIGEST_C)
        assert qp.validate_plan(plan(applicability_rule_binding_ref=produced)) is not None

    @pytest.mark.parametrize(
        "value",
        [
            "qualification-l1-parser-dependent-set@v1",
            "catalog:qualification-l1-parser-dependent-set/v1/abc123",
            "catalog:qualification-l1-parser-dependent-set/v1/" + "A" * 64,
            "catalog:qualification-l1-parser-dependent-set/v1/" + "b" * 63,
            "catalog:/v1/" + DIGEST_B,
            "specification:rule/v1/" + DIGEST_B,
            "catalog:../etc/v1/" + DIGEST_B,
            "catalog:rule/v1/" + DIGEST_B + "; rm -rf /",
            DIGEST_B,
            "",
            None,
            1,
            [f"catalog:rule/v1/{DIGEST_B}"],
            {"ref": f"catalog:rule/v1/{DIGEST_B}"},
        ],
    )
    def test_a_malformed_reference_refuses(self, value):
        with pytest.raises(qp.QualificationPlanError, match="applicability_rule_binding_ref"):
            qp.validate_plan(plan(applicability_rule_binding_ref=value))

    def test_exactly_one_rule_is_bound(self):
        """A list of refs would leave the consumer choosing which rule a run was judged against."""
        with pytest.raises(qp.QualificationPlanError, match="applicability_rule_binding_ref"):
            qp.validate_plan(plan(applicability_rule_binding_ref=[RULE_REF, RULE_REF]))

    @pytest.mark.parametrize(
        "name",
        [
            "applicability",
            "applicability_conditions",
            "applicability_modes",
            "applicability_resolution",
            "applicability_rule",
            "conditional_tasks",
            "effective_tasks",
            "mandatory_tasks",
            "members",
            "resolved_tasks",
            "skipped_tasks",
        ],
    )
    def test_restating_the_rule_at_plan_level_refuses_by_name(self, name):
        assert name in qp.FORBIDDEN_PLAN_FIELDS
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(**{name: "x"}))

    @pytest.mark.parametrize(
        "name",
        ["applicability", "applicability_mode", "condition", "conditional", "mandatory"],
    )
    def test_a_task_carrying_its_own_applicability_refuses_by_name(self, name):
        assert name in qp.FORBIDDEN_TASK_FIELDS
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(tasks=[task(**{name: "x"})]))

    @pytest.mark.parametrize("name", ["skip", "skipped"])
    def test_a_task_cannot_represent_itself_as_skipped(self, name):
        """An omitted conditional is an absence. A SKIP would be a result standing in for one."""
        assert name in qp.FORBIDDEN_TASK_FIELDS
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(tasks=[task(**{name: True})]))

    def test_the_binding_field_is_not_a_task_field(self):
        with pytest.raises(qp.QualificationPlanError, match="unknown field"):
            qp.validate_plan(plan(tasks=[task(applicability_rule_binding_ref=RULE_REF)]))

    @pytest.mark.parametrize("token", RULE_TOKENS)
    def test_the_contract_copies_no_condition_mode_or_member(self, token):
        assert token not in CONTRACT_PATH.read_text(encoding="utf-8")

    def test_the_contract_still_resolves_nothing(self):
        reached = imported_modules(CONTRACT_PATH)
        assert not {name for name in reached if name.startswith("Gepetto.E3.llmac.ledger")}
        for name in ("resolve_binding", "read_body", "find_entry", "resolve_applicability"):
            assert not hasattr(qp, name), name

    def test_the_bound_ref_is_in_the_canonical_bytes(self):
        moved = plan(
            applicability_rule_binding_ref=(
                f"catalog:qualification-l1-parser-dependent-set/v1/{DIGEST_C}"
            )
        )
        qp.validate_plan(moved)
        assert canonical_bytes(moved) != canonical_bytes(plan())
        assert DIGEST_C.encode() in canonical_bytes(moved)

    def test_the_task_universe_and_its_order_are_untouched_by_the_binding(self):
        first = task(layer="L4")
        second = task(layer="L0")
        third = task(layer="L2")
        validated = qp.validate_plan(plan(tasks=[first, second, third]))
        assert validated["tasks"] == [first, second, third]
        assert [entry["layer"] for entry in validated["tasks"]] == ["L4", "L0", "L2"]

    def test_two_plans_differing_only_in_the_bound_rule_are_two_plans(self):
        other = f"catalog:qualification-l1-parser-dependent-set/v2/{DIGEST_B}"
        assert canonical_bytes(plan(applicability_rule_binding_ref=other)) != canonical_bytes(plan())


class TestTheVersionAxes:
    @pytest.mark.parametrize(
        "name", ["qualification_plan_version", "assessment_contract_version"]
    )
    @pytest.mark.parametrize(
        "value", ["visit-a-pilot@v1", "assessment-contract@v1", "v1", "plan.v1+2026"]
    )
    def test_a_version_token_is_accepted(self, name, value):
        assert qp.validate_plan(plan(**{name: value}))[name] == value

    @pytest.mark.parametrize(
        "name", ["qualification_plan_version", "assessment_contract_version"]
    )
    @pytest.mark.parametrize("value", ["", " ", "v 1", "@v1", None, 1, 1.0, ["v1"], {"v": 1}])
    def test_a_loose_version_refuses(self, name, value):
        with pytest.raises(qp.QualificationPlanError, match=name):
            qp.validate_plan(plan(**{name: value}))

    def test_the_schema_version_is_one(self):
        assert qp.PLAN_SCHEMA_VERSION == 1

    @pytest.mark.parametrize("value", [0, 2, "1", 1.0, None, True])
    def test_an_unsupported_schema_version_refuses(self, value):
        with pytest.raises(qp.QualificationPlanError, match="plan_schema_version must be 1"):
            qp.validate_plan(plan(plan_schema_version=value))


class TestVisitBIsRefused:
    def test_visit_b_is_not_an_admitted_value(self):
        with pytest.raises(qp.QualificationPlanError, match="visit must be one of"):
            qp.validate_plan(plan(visit="VISIT_B"))

    @pytest.mark.parametrize("value", ["VISIT_B", "visit_a", "A", "", None])
    def test_any_other_visit_refuses(self, value):
        with pytest.raises(qp.QualificationPlanError, match="visit must be one of"):
            qp.validate_plan(plan(visit=value))

    @pytest.mark.parametrize("name", ["visit_b", "visit_b_tasks", "survivor_tasks"])
    def test_a_visit_b_field_refuses_by_name(self, name):
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(**{name: [task()]}))


class TestThePointedAliasRefusals:
    @pytest.mark.parametrize("name", qp.FORBIDDEN_PLAN_FIELDS)
    def test_a_forbidden_plan_field_refuses_by_name(self, name):
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(**{name: "x"}))

    @pytest.mark.parametrize("name", qp.FORBIDDEN_TASK_FIELDS)
    def test_a_forbidden_task_field_refuses_by_name(self, name):
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(tasks=[task(**{name: "x"})]))

    def test_the_layer_alias_is_named_outright(self):
        """The manifest carries both spellings and only one of them is validated there."""
        assert "qualification_layer" in qp.FORBIDDEN_PLAN_FIELDS
        assert "qualification_layer" in qp.FORBIDDEN_TASK_FIELDS
        assert "layer" in qp.TASK_FIELDS

    @pytest.mark.parametrize(
        "name",
        ["catalog_version", "campaign_id", "campaign_ids", "required_campaign_set",
         "required_campaigns", "completeness_rule", "qualification_status",
         "qualification_evidence_complete", "qualification_id"],
    )
    def test_the_deferred_axes_are_named_rather_than_merely_unknown(self, name):
        assert name in qp.FORBIDDEN_PLAN_FIELDS

    @pytest.mark.parametrize("name", ["plan_id", "record_digest", "body_digest", "frozen_digest"])
    def test_an_identity_field_refuses(self, name):
        assert name in qp.FORBIDDEN_PLAN_FIELDS
        with pytest.raises(qp.QualificationPlanError, match=f"must not carry {name}"):
            qp.validate_plan(plan(**{name: DIGEST_A}))


# One perturbation per task field, each moving that field alone to a value the contract must
# refuse. The guard below fails when a field is added without one.
TASK_PERTURBATIONS = (
    ("task_binding_ref", "l1-tool-selection@v1"),
    ("evaluator_binding_ref", "d21"),
    ("result_schema_binding_ref", "catalog:fc-result/v1/short"),
    ("layer", "L6"),
    ("partition", "Bootstrap"),
    ("capability_pack", "core pack"),
    ("sampling_regime", ""),
)


class TestEveryTaskFieldIsObserved:
    @pytest.mark.parametrize("name,value", TASK_PERTURBATIONS, ids=[n for n, _ in TASK_PERTURBATIONS])
    def test_perturbing_one_task_field_is_observed(self, name, value):
        assert qp.validate_plan(plan()) is not None
        with pytest.raises(qp.QualificationPlanError, match=name):
            qp.validate_plan(plan(tasks=[task(**{name: value})]))

    def test_every_task_field_has_a_perturbation(self):
        assert {name for name, _ in TASK_PERTURBATIONS} == set(qp.TASK_FIELDS)

    def test_a_perturbation_in_a_later_task_is_observed(self):
        with pytest.raises(qp.QualificationPlanError, match=r"tasks\[1\].layer"):
            qp.validate_plan(plan(tasks=[task(), task(layer="L6")]))


class TestCanonicalReplay:
    def test_a_validated_plan_canonicalizes(self):
        assert canonical_bytes(qp.validate_plan(plan()))

    def test_validation_does_not_move_the_bytes(self):
        body = plan()
        before = canonical_bytes(body)
        qp.validate_plan(body)
        assert canonical_bytes(body) == before

    def test_two_plans_differing_only_in_key_order_canonicalize_alike(self):
        reordered = dict(reversed(list(plan().items())))
        qp.validate_plan(reordered)
        assert canonical_bytes(reordered) == canonical_bytes(plan())

    def test_an_uncanonicalizable_value_becomes_a_plan_refusal(self):
        """The plan-level call is fail-closed cover: today every leaf validator implies it."""
        with pytest.raises(qp.QualificationPlanError, match="not canonicalizable"):
            qp.canonical({"packs": {"core"}}, "probe")

    def test_a_second_validation_returns_the_same_bytes(self):
        body = plan()
        first = canonical_bytes(qp.validate_plan(body))
        second = canonical_bytes(qp.validate_plan(body))
        assert first == second
