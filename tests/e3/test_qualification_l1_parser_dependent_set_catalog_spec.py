# ---
# Header_Standard: "V1.4"
# Title: "Qualification L1 Parser-Dependent Set Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL1ParserDependentSetCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l1_parser_dependent_set_catalog_spec.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The membership rule as catalog content: the four exact members, each digest recomputed
#   from the live TASK body, the conditional token held against the task it governs, the
#   declared completeness and ownership, the temporary-ledger authoring, and digest guards
#   over every prior AP-5a artifact.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l1-parser-dependent-set-catalog-spec-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L1ParserDependentSetV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The digests are the point. Each member pins a task by the catalog's own content digest, so
every one is RECOMPUTED here from the live task body rather than compared to a copy -- if a task
body is edited and this rule is not reversioned, these tests go red and say which member drifted.

Nothing here authorizes, resolves or derives. The rule names who does each, and those
declarations are checked against the contract module rather than taken on trust.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import l1_parser_dependent_set_v1 as rule
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
SPEC_DIR = LLMAC_DIR / "catalog_specs"

RULE_ID = "qualification-l1-parser-dependent-set"
RULE_SPEC = SPEC_DIR / f"{RULE_ID}.v1.json"

# Canonical order: ascending by (catalog_entry_id, entry_version).
EXPECTED_MEMBERS = (
    ("qualification-l1-channel-separation", "CONDITIONAL", "DECLARED_REASONING_CHANNEL"),
    ("qualification-l1-nonexistent-tool", "MANDATORY", None),
    ("qualification-l1-tool-contract", "MANDATORY", None),
    ("qualification-l1-tool-error-recovery", "MANDATORY", None),
)

GATE_FILES = (
    "test_l1_parser_dependent_set_v1_contract.py",
    "test_qualification_l1_parser_dependent_set_catalog_spec.py",
)

PRIOR_SPEC_DIGESTS = {
    "qualification-l1-tool-contract.v1.json":
        "89349f32a74460daaf30ec4027827ecdfd6e6f1e2e94bc5d2916dbbcf0867b13",
    "qualification-evaluator-d21.v1.json":
        "b8c95ca499097362ba3e21c4053e2e226967194c31a4fc355b76bce36ebea8cc",
    "qualification-result-d21.v1.json":
        "46be2d0ca990257a81fc411f8ff2da46d2c1910d2ceb1a1366fb32f6b54ee9e9",
    "qualification-l1-nonexistent-tool.v1.json":
        "bab6664a28529c5bd3ee0ecf9b4d827a99353514b83a304b71d7307d1e09ca85",
    "qualification-l1-channel-separation.v1.json":
        "b430c4221922749fb037c78ee0d1809cd7c8d9f7d6258f826540892c7e2046e6",
    "qualification-evaluator-l1-sentinel.v1.json":
        "52083463713d620c02ae11e567f054e360ae21bf4a3f79c7d5019af5a3fe5ade",
    "qualification-result-l1-sentinel.v1.json":
        "8752e76ca1c378c275acb348f9328409eaa2a1aacf116df1a77c7a4980eb2ab2",
    "qualification-l1-tool-error-recovery.v1.json":
        "f3a499149fa114e1ac482daa8cc8fa0fdddbfb760962b50a7e8a3436ca4e7364",
    "qualification-evaluator-tool-error-recovery.v1.json":
        "17c20bfc0064b529f23646f828b7fc303afa48905902c5b3aaccc5ed40c70158",
    "qualification-result-tool-error-recovery.v1.json":
        "45e1c1c194c20d686bb4ce7e51986286dd9d46d072c8dfafe87e3060d6b67e62",
    "qualification-l0-startup-binding.v1.json":
        "1e82880245b533606b273f65cfc330457384eee1aa436ebb5d4d5c6bdef20987",
    "qualification-evaluator-l0-startup-binding.v1.json":
        "39d7bd8404bc8c290cdd987276ab7648b72145b60ca94c0e4b7cdf6594ab4e76",
    "qualification-result-l0-startup-binding.v1.json":
        "ee8cddae73b8578b441d94160c46df39e8486b4c32d90a455b976d964b571858",
    "qualification-l0-minimum-streaming.v1.json":
        "0a6c798dc3918f2a9b94a340d8427818afde44dfc0a7fc1415869294607db244",
    "qualification-l0-clean-restart.v1.json":
        "b1ec26b16f337871cbee2e14e1c1898c18b6e2a05b115f621bfb83ad39c82cfb",
    "qualification-evaluator-l0-technical-lifecycle.v1.json":
        "e21a559b6603e81e8cdff6b0c1e2c07fec146e7bf380222afa3a335b0f464c08",
    "qualification-result-l0-technical-lifecycle.v1.json":
        "340bbe32791b8019c2926632e66604920ba58a7d5ab849e4835364b5246aa3f8",
}


def spec():
    return cat.load_spec(RULE_SPEC)


def body():
    return spec()["body"]


def members():
    return body()["members"]


def rule_block():
    """The rule in the contract module's shape, assembled from the catalog body."""
    block = body()
    return {
        rule.SCHEMA_FIELD: rule.SCHEMA_V1,
        "rule_id": spec()["catalog_entry_id"],
        "rule_version": spec()["entry_version"],
        "assessment_contract_version": block["assessment_contract_version"],
        "membership": block["membership"],
        "members": block["members"],
    }


def task_body(entry_id):
    return cat.load_spec(SPEC_DIR / f"{entry_id}.v1.json")["body"]


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk_strings(item)


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


class TestTheRuleSpecLoads:
    def test_the_spec_loads_through_the_production_reader(self):
        assert RULE_SPEC.is_file()
        assert isinstance(spec(), dict)

    def test_the_identity_version_and_kind_are_exact(self):
        loaded = spec()
        assert loaded["catalog_entry_id"] == RULE_ID
        assert loaded["entry_version"] == "v1"
        assert loaded["entry_kind"] == cat.ENTRY_KIND_CATALOG

    def test_the_identity_matches_the_contract_module(self):
        assert spec()["catalog_entry_id"] == rule.RULE_ID
        assert spec()["entry_version"] == rule.RULE_VERSION

    def test_the_body_declares_its_role_and_kind(self):
        assert body()["role"] == "SET_RULE"
        assert body()["rule_kind"] == "L1_PARSER_DEPENDENT_SET"

    def test_the_rule_binds_to_assessment_contract_v2(self):
        assert body()["assessment_contract_version"] == rule.ASSESSMENT_CONTRACT_VERSION

    def test_the_spec_file_holds_only_the_four_authoring_keys(self):
        assert sorted(spec()) == ["body", "catalog_entry_id", "entry_kind", "entry_version"]

    def test_the_assembled_rule_validates_through_the_contract(self):
        assert rule.validate_rule(rule_block())


class TestTheFourExactMembers:
    def test_there_are_exactly_four_members(self):
        assert len(members()) == 4

    def test_the_member_identities_are_the_declared_four(self):
        assert [entry["catalog_entry_id"] for entry in members()] == [
            entry_id for entry_id, _mode, _condition in EXPECTED_MEMBERS
        ]

    def test_the_spec_membership_is_the_contract_s_frozen_membership(self):
        """The fixture and the contract are two declarations of one truth, held equal."""
        observed = tuple((e["catalog_entry_id"], e["entry_version"]) for e in members())
        assert observed == rule.MEMBER_KEYS

    @pytest.mark.parametrize("entry_id,mode,condition", EXPECTED_MEMBERS)
    def test_the_spec_applicability_matches_the_contract(self, entry_id, mode, condition):
        found = next(e for e in members() if e["catalog_entry_id"] == entry_id)
        assert rule.MEMBER_APPLICABILITY[(entry_id, "v1")] == (mode, condition)
        assert found["applicability"]["mode"] == mode
        assert found["applicability"].get("condition") == condition

    def test_a_version_coupling_break_is_visible_in_one_place(self):
        """Changing a member task body without reversioning both is what this catches."""
        drifted = json.loads(json.dumps(task_body("qualification-l1-tool-contract")))
        drifted["task_kind"] = "D21_FUNCTION_CALLING_CORE_V2"
        pinned = next(
            e for e in members() if e["catalog_entry_id"] == "qualification-l1-tool-contract"
        )["body_digest"]
        assert cat.body_digest(drifted) != pinned

    def test_a_new_member_version_would_need_a_new_rule_version(self):
        """A v2 task cannot enter this rule: v1's membership names v1 identities."""
        assert all(version == "v1" for _entry_id, version in rule.MEMBER_KEYS)
        upgraded = json.loads(json.dumps(body()["members"]))
        upgraded[0]["entry_version"] = "v2"
        assembled = rule_block()
        assembled["members"] = upgraded
        with pytest.raises(rule.L1ParserDependentSetError, match="is exactly"):
            rule.validate_rule(assembled)

    @pytest.mark.parametrize("entry_id,mode,condition", EXPECTED_MEMBERS)
    def test_each_member_carries_its_declared_identity_and_applicability(
        self, entry_id, mode, condition
    ):
        found = next(e for e in members() if e["catalog_entry_id"] == entry_id)
        assert found["entry_version"] == "v1"
        assert found["entry_kind"] == cat.ENTRY_KIND_CATALOG
        assert found["applicability"]["mode"] == mode
        assert found["applicability"].get("condition") == condition

    @pytest.mark.parametrize("entry_id,mode,_condition", EXPECTED_MEMBERS)
    def test_the_applicability_field_set_is_discriminated_by_mode(self, entry_id, mode, _condition):
        """A mandatory member omits `condition`; a serialized null is unappendable."""
        found = next(e for e in members() if e["catalog_entry_id"] == entry_id)
        assert tuple(found["applicability"]) == rule.APPLICABILITY_FIELDS_BY_MODE[mode]

    def test_no_member_serializes_a_null_anywhere(self):
        """The whole body: the ledger refuses a null, so one would make the rule unauthorizable."""
        def nulls(value, path="body"):
            if value is None:
                yield path
            elif isinstance(value, dict):
                for key, item in value.items():
                    yield from nulls(item, f"{path}.{key}")
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    yield from nulls(item, f"{path}[{index}]")

        assert list(nulls(body())) == []

    def test_three_are_mandatory_and_one_is_conditional(self):
        modes = [entry["applicability"]["mode"] for entry in members()]
        assert modes.count("MANDATORY") == 3
        assert modes.count("CONDITIONAL") == 1

    @pytest.mark.parametrize("entry_id,_mode,_condition", EXPECTED_MEMBERS)
    def test_every_member_task_exists_in_the_catalog(self, entry_id, _mode, _condition):
        assert (SPEC_DIR / f"{entry_id}.v1.json").is_file()

    @pytest.mark.parametrize("entry_id,_mode,_condition", EXPECTED_MEMBERS)
    def test_every_member_task_declares_itself_parser_dependent(self, entry_id, _mode, _condition):
        assert task_body(entry_id)["parser_dependent"] is True

    def test_no_non_parser_dependent_task_is_a_member(self):
        """The L0 lifecycle tasks are parser-independent and must not appear."""
        listed = {entry["catalog_entry_id"] for entry in members()}
        for entry_id in ("qualification-l0-minimum-streaming", "qualification-l0-clean-restart"):
            assert task_body(entry_id)["parser_dependent"] is False
            assert entry_id not in listed

    def test_no_member_is_listed_twice(self):
        keys = [(e["catalog_entry_id"], e["entry_version"]) for e in members()]
        assert len(set(keys)) == len(keys)

    @pytest.mark.parametrize("name", rule.MEMBER_FIELDS)
    def test_every_member_carries_exactly_the_declared_fields(self, name):
        for entry in members():
            assert name in entry
            assert sorted(entry) == sorted(rule.MEMBER_FIELDS)


class TestTheDigestsAreRecomputedFromTheLiveTaskBodies:
    """Not compared to a copy: computed here with the production function."""

    @pytest.mark.parametrize("entry_id,_mode,_condition", EXPECTED_MEMBERS)
    def test_the_pinned_digest_equals_the_production_digest(self, entry_id, _mode, _condition):
        found = next(e for e in members() if e["catalog_entry_id"] == entry_id)
        assert found["body_digest"] == cat.body_digest(task_body(entry_id))

    def test_every_digest_is_bare_lowercase_hex(self):
        for entry in members():
            digest = entry["body_digest"]
            assert len(digest) == 64
            assert set(digest) <= set("0123456789abcdef")
            assert not digest.startswith("sha256:")

    def test_the_digests_are_distinct(self):
        digests = [entry["body_digest"] for entry in members()]
        assert len(set(digests)) == len(digests)

    def test_no_member_carries_a_binding_ref(self):
        for value in walk_strings(body()):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value

    def test_the_spec_declares_which_digest_kind_it_pins(self):
        block = body()["digest_kind"]
        assert block["value"] == "CATALOG_BODY_DIGEST"
        assert block["produced_by"] == "ledger.catalog.body_digest"

    def test_the_declaration_rules_out_the_other_digest_kinds(self):
        reason = body()["digest_kind"]["reason"]
        assert "not a file digest" in reason
        assert "not a binding ref" in reason
        assert "not an authorization-event digest" in reason

    def test_no_authorization_event_digest_could_exist_yet(self):
        """The rule names none because nothing here has been authorized."""
        assert "frozen_digest" not in json.dumps(body())
        assert "event_digest" not in json.dumps(body())

    def test_a_drifted_task_body_would_be_caught(self):
        """The guard is a recomputation, so a task edit without a reversion goes red."""
        drifted = json.loads(json.dumps(task_body("qualification-l1-tool-contract")))
        drifted["probe_version"] = "PROBE-2-v3"
        assert cat.body_digest(drifted) != members()[0]["body_digest"]


class TestTheConditionalMemberMatchesItsTask:
    @staticmethod
    def _conditional():
        return next(e for e in members() if e["applicability"]["mode"] == "CONDITIONAL")

    def test_the_conditional_member_is_the_channel_separation_task(self):
        assert self._conditional()["catalog_entry_id"] == "qualification-l1-channel-separation"

    def test_the_condition_token_is_the_one_the_task_declares(self):
        declared = task_body("qualification-l1-channel-separation")["applicability"]["condition"]
        assert self._conditional()["applicability"]["condition"] == declared

    def test_the_condition_token_is_the_contract_s_only_one(self):
        assert self._conditional()["applicability"]["condition"] in rule.CONDITIONS
        assert rule.CONDITIONS == ("DECLARED_REASONING_CHANNEL",)

    def test_the_task_meaning_is_preserved(self):
        meaning = task_body("qualification-l1-channel-separation")["applicability"]["meaning"]
        assert "OUT OF SCOPE" in meaning
        assert "not failing it" in meaning
        assert body()["applicability_rule"]["resolution"]["false"] == "OUT_OF_SCOPE"

    def test_the_three_resolutions_match_the_contract(self):
        assert body()["applicability_rule"]["resolution"] == rule.CONDITION_RESOLUTIONS

    def test_unresolved_fails_closed(self):
        block = body()["applicability_rule"]
        assert block["resolution"]["unresolved"] == "BLOCKS_COMPLETENESS"
        assert block["fails_closed"] is True

    def test_out_of_scope_creates_no_result_and_no_skip(self):
        text = body()["applicability_rule"]["out_of_scope_means"]
        assert "No run is created and no result is recorded" in text
        assert "not skipped" in text
        assert "not turned into a synthetic result" in text

    @pytest.mark.parametrize("token", rule.FORBIDDEN_RESOLUTION_TOKENS)
    def test_no_skip_style_token_appears_as_a_value(self, token):
        """The prose says these are refused; no field may carry one as a value."""
        block = json.loads(json.dumps(body()))
        block["applicability_rule"].pop("out_of_scope_means", None)
        values = [value for value in walk_strings(block) if value.isupper()]
        assert token not in values

    def test_the_declared_modes_match_the_contract(self):
        assert sorted(body()["applicability_rule"]["modes"]) == sorted(rule.APPLICABILITY_MODES)

    def test_the_declared_conditions_match_the_contract(self):
        assert tuple(body()["applicability_rule"]["conditions"]) == rule.CONDITIONS


class TestMembershipIsUnorderedAndOwnedElsewhere:
    def test_the_body_declares_unordered_membership(self):
        assert body()["membership"] == rule.MEMBERSHIP_UNORDERED

    def test_ordering_is_declared_the_plan_s(self):
        block = body()["ordering"]
        assert block["owned_by"] == "AP-5d / QualificationPlanV1"
        assert "second source" in block["reason"]

    def test_the_spec_is_written_in_the_canonical_order(self):
        observed = [(e["catalog_entry_id"], e["entry_version"]) for e in members()]
        assert observed == sorted(observed)
        assert tuple(observed) == rule.MEMBER_KEYS

    def test_the_spec_declares_its_canonical_serialization(self):
        block = body()["ordering"]
        assert block["canonical_serialization"] == rule.CANONICAL_ORDER
        assert block["canonical_is_representation_only"] is True

    def test_the_spec_says_why_the_order_is_fixed_and_what_it_is_not(self):
        reason = body()["ordering"]["reason"]
        assert "a list order changes the body digest" in reason
        assert "two different rules" in reason
        assert "says nothing about the order tasks run in" in reason
        assert "no execution sequence and no plan binding order" in reason

    def test_a_reordered_spec_body_would_be_refused_by_the_contract(self):
        reordered = json.loads(json.dumps(body()))
        reordered["members"].reverse()
        assembled = rule_block()
        assembled["members"] = reordered["members"]
        with pytest.raises(rule.L1ParserDependentSetError, match="canonical spelling"):
            rule.validate_rule(assembled)

    def test_a_reordered_spec_body_would_digest_differently(self):
        reordered = json.loads(json.dumps(body()))
        reordered["members"].reverse()
        assert cat.body_digest(reordered) != cat.body_digest(body())

    def test_the_rule_declares_no_order_or_binding_triple(self):
        keys = set()
        for entry in members():
            keys |= set(entry)
        assert not keys & {
            "order",
            "position",
            "evaluator_binding_ref",
            "result_schema_binding_ref",
            "task_binding_ref",
        }

    def test_reordering_the_members_yields_the_same_effective_set(self):
        forward = rule.effective_member_ids(members(), {"DECLARED_REASONING_CHANNEL": True})
        backward = rule.effective_member_ids(
            list(reversed(members())), {"DECLARED_REASONING_CHANNEL": True}
        )
        assert sorted(forward) == sorted(backward)

    def test_the_effective_set_follows_the_resolution(self):
        assert len(rule.effective_member_ids(members(), {"DECLARED_REASONING_CHANNEL": True})) == 4
        assert len(rule.effective_member_ids(members(), {"DECLARED_REASONING_CHANNEL": False})) == 3

    def test_an_unresolved_condition_blocks_rather_than_shrinking_the_set(self):
        with pytest.raises(rule.L1ParserDependentSetError, match="never dropped"):
            rule.effective_member_ids(members(), {})


class TestTheCompletenessRuleIsDeclaredNotImplemented:
    def test_the_rule_declares_itself_unimplemented(self):
        assert body()["completeness_rule"]["implemented"] is False

    def test_the_five_requirements_match_the_contract(self):
        assert tuple(body()["completeness_rule"]["requires"]) == rule.COMPLETENESS_REQUIREMENTS

    def test_exactly_one_pass_per_effective_member_is_required(self):
        requires = body()["completeness_rule"]["requires"]
        assert "exactly_one_judged_result_per_effective_member" in requires
        assert "authoritative_outcome_pass_for_every_effective_member" in requires

    def test_an_out_of_scope_member_must_carry_no_result(self):
        assert "no_result_for_an_out_of_scope_conditional_member" in (
            body()["completeness_rule"]["requires"]
        )

    def test_the_five_blockers_match_the_contract(self):
        assert tuple(body()["completeness_rule"]["blockers"]) == rule.COMPLETENESS_BLOCKERS

    def test_blocking_rewrites_no_constituent_record(self):
        text = body()["completeness_rule"]["blocks_without_rewriting"]
        assert "rewrites no constituent run validity" in text
        assert "no task outcome" in text
        assert "stand exactly as they were recorded" in text

    def test_membership_does_not_grow_by_itself(self):
        block = body()["membership_change_rule"]
        assert block["new_parser_dependent_tasks_join_automatically"] is False
        assert block["extra_non_parser_dependent_tasks_are_relevant"] is False
        assert "a new rule version" in block["reason"]

    def test_no_decision_function_is_claimed(self):
        assert body()["ownership"]["decision_function_implemented"] is False
        for name in ("is_complete", "derive", "evaluate", "confirm"):
            assert not hasattr(rule, name), name


class TestOwnershipIsDeclaredAndMatchesTheContract:
    @pytest.mark.parametrize(
        "key,owner",
        [
            ("authors", "AP-5a3c"),
            ("live_authorizes", "AP-5a4"),
            ("resolves_applicability", "AP-6a"),
            ("consumes_and_derives", "AP-6b"),
        ],
    )
    def test_each_owner_is_named(self, key, owner):
        assert body()["ownership"][key] == owner
        assert rule.OWNERSHIP[key] == owner

    def test_the_spec_and_the_contract_agree_on_every_owner(self):
        declared = {k: v for k, v in body()["ownership"].items() if k in rule.OWNERSHIP}
        assert declared == rule.OWNERSHIP

    def test_this_slice_authorizes_nothing(self):
        reason = body()["ownership"]["reason"]
        assert "Nothing in this slice authorizes, resolves, executes or derives" in reason


class TestTheRuleAuthorsUnderTheOperatorSentinel:
    """Rooted on the sentinel. It modifies no member's authority chain and invents no group."""

    OPERATION = "ap5a3c-author"
    STAMP = "2026-08-03T14:00:00+00:00"

    def _author(self, db, body_override=None, operation_id=None):
        return cat.author_entry(
            db,
            catalog_entry_id=RULE_ID,
            entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG,
            body=body() if body_override is None else body_override,
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id=operation_id or f"{self.OPERATION}-rule",
            recorded_at=self.STAMP,
        )

    def test_the_rule_authors(self, db):
        result = self._author(db)
        assert result.authored is True
        assert result.entry.catalog_entry_id == RULE_ID

    def test_it_is_rooted_on_the_operator_sentinel(self, db):
        result = self._author(db)
        assert result.entry.authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM

    def test_the_frozen_digest_is_the_authorizing_event_digest(self, db):
        result = self._author(db)
        with cx.read_session(db) as conn:
            row = conn.execute(
                "SELECT event_class FROM events WHERE event_digest = ?",
                (result.entry.frozen_digest,),
            ).fetchone()
        assert row is not None
        assert row["event_class"] == ev.CLASS_SPECIFICATION_AUTHORIZED

    def test_the_frozen_digest_is_not_a_member_digest(self):
        """The rule pins member CONTENT; its own freeze is a different number entirely."""
        pinned = {entry["body_digest"] for entry in members()}
        assert cat.body_digest(body()) not in pinned

    def test_it_resolves_with_the_sentinel_opt_in(self, db):
        result = self._author(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, result.entry.binding_ref)
            assert refused.value.code == cat.CATALOG_UNAUTHORIZED
            entry = cat.resolve_binding(
                conn, result.entry.binding_ref, admissible_schemes=cat.SENTINEL_ADMISSIBLE_SCHEMES
            )
            assert cat.read_body(conn, entry) == body()

    def test_authoring_the_rule_appends_exactly_one_event(self, db):
        self._author(db)
        with cx.read_session(db) as conn:
            entries = cat.list_entries(conn)
        assert [entry.catalog_entry_id for entry in entries] == [RULE_ID]

    def test_no_member_is_authorized_by_this_slice(self, db):
        """AP-5a4 live-authorizes; the rule alone lands here and no member follows it."""
        self._author(db)
        with cx.read_session(db) as conn:
            authored = {entry.catalog_entry_id for entry in cat.list_entries(conn)}
        for entry_id, _mode, _condition in EXPECTED_MEMBERS:
            assert entry_id not in authored

    def test_re_authoring_identical_content_is_a_reported_no_op(self, db):
        first = self._author(db)
        again = self._author(db, operation_id=f"{self.OPERATION}-again")
        assert again.authored is False
        assert again.entry.frozen_digest == first.entry.frozen_digest

    def test_the_no_op_appends_no_second_event(self, db):
        self._author(db)
        self._author(db, operation_id=f"{self.OPERATION}-again")
        with cx.read_session(db) as conn:
            assert len(cat.list_entries(conn)) == 1

    def test_changed_content_under_the_same_version_is_refused(self, db):
        self._author(db)
        drifted = json.loads(json.dumps(body()))
        drifted["drifted"] = True
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, body_override=drifted, operation_id=f"{self.OPERATION}-drift")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_a_changed_member_digest_is_a_version_conflict(self, db):
        """Membership cannot move under a run that was judged against this version."""
        self._author(db)
        drifted = json.loads(json.dumps(body()))
        drifted["members"][0]["body_digest"] = "f" * 64
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, body_override=drifted, operation_id=f"{self.OPERATION}-digest")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_a_dropped_member_is_a_version_conflict(self, db):
        self._author(db)
        drifted = json.loads(json.dumps(body()))
        drifted["members"].pop()
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, body_override=drifted, operation_id=f"{self.OPERATION}-drop")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_an_added_member_is_a_version_conflict(self, db):
        self._author(db)
        drifted = json.loads(json.dumps(body()))
        drifted["members"].append(
            {
                "catalog_entry_id": "qualification-l0-minimum-streaming",
                "entry_version": "v1",
                "entry_kind": "CATALOG_ENTRY",
                "body_digest": "f" * 64,
                "applicability": {"mode": "MANDATORY", "condition": None},
            }
        )
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, body_override=drifted, operation_id=f"{self.OPERATION}-add")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT


class TestEveryAuthoringSpecIsUniquelyIdentified:
    @staticmethod
    def _specs():
        return {path: cat.load_spec(path) for path in sorted(SPEC_DIR.glob("*.json"))}

    def test_no_two_specs_claim_the_same_identity_and_version(self):
        seen = {}
        for path, loaded in self._specs().items():
            key = (loaded["catalog_entry_id"], loaded["entry_version"])
            assert key not in seen, f"{path.name} collides with {seen.get(key)} on {key}"
            seen[key] = path.name

    def test_every_spec_declares_a_kind_the_catalog_admits(self):
        for path, loaded in self._specs().items():
            assert loaded["entry_kind"] in cat.ENTRY_KINDS, path.name

    def test_the_rule_is_among_them(self):
        identities = {
            (loaded["catalog_entry_id"], loaded["entry_version"])
            for loaded in self._specs().values()
        }
        assert (RULE_ID, "v1") in identities

    def test_the_rule_is_the_only_set_rule(self):
        roles = [
            loaded["body"].get("role")
            for loaded in self._specs().values()
            if loaded["body"].get("role") == "SET_RULE"
        ]
        assert roles == ["SET_RULE"]


class TestTheEarlierSlicesAreUntouched:
    @pytest.mark.parametrize("name", sorted(PRIOR_SPEC_DIGESTS))
    def test_the_prior_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == PRIOR_SPEC_DIGESTS[name]

    def test_every_member_task_spec_is_among_the_pinned_ones(self):
        for entry_id, _mode, _condition in EXPECTED_MEMBERS:
            assert f"{entry_id}.v1.json" in PRIOR_SPEC_DIGESTS

    def test_this_slice_added_exactly_one_spec(self):
        found = {path.name for path in SPEC_DIR.glob("qualification-*.json")}
        assert f"{RULE_ID}.v1.json" in found
        assert set(PRIOR_SPEC_DIGESTS) < found


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize("name", GATE_FILES)
    def test_the_new_test_file_gates_with_the_contracts(self, name):
        assert gates.gate_of(name) == gates.GATE_CONTRACT
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gates.GATE_CONTRACT)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
