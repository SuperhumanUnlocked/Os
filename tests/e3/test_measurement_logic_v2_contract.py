# ---
# Header_Standard: "V1.4"
# Title: "Measurement Logic V2 Amendment Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.MeasurementLogicV2ContractTests"
# FilePath: "tests/e3/test_measurement_logic_v2_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Static proof over the assessment-contract@v2 amendment: its identity and base, that it
#   replaces C5 and H2 and nothing else, both parser evidence paths with every
#   operational-binding prerequisite and the claim boundary, unchanged backend strictness,
#   explicit validity/outcome separation, the run-manifest/qualification-bundle field and
#   ownership split with its one-way lifecycle, the immutable v1 base, and the gate mapping.
# Version: "0.1.0"
# DocID: "e3-llmac-measurement-logic-v2-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Ports.RuntimeEvidence", "E3.Llmac.Validity"]
# DependsOn: ["pip:pytest"]
# ---

"""The amendment is a delta, so the proof is about what it does NOT say as much as what it
does: a rule table copied from v1 would make the base document stop being the single text of
its own rules, and a parser path beyond the declared two would reopen exactly the semantics
this version exists to close. The sharpest of those negatives is the derived path -- a run
manifest that could name it would have to be rewritten after the set completed, and run
manifests are immutable. Checks read structured headings and table rows -- never a whole
paragraph, which would pin wording instead of meaning.
"""

import hashlib
import pathlib
import re

import pytest

from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.ports.runtime_evidence import EVIDENCE_KIND_REGISTRATION

from . import gates

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
V1_PATH = LLMAC_DIR / "MEASUREMENT_LOGIC.md"
V2_PATH = LLMAC_DIR / "MEASUREMENT_LOGIC_V2.md"

GATE_FILE = "test_measurement_logic_v2_contract.py"

V2_IDENTITY = "assessment-contract@v2"
V1_IDENTITY = "assessment-contract@v1"

# Newline-normalized so a checkout's line-ending policy cannot read as a v1 edit.
V1_SHA256 = "41132489ddb73f8395435462020dd5d96bf7987612793cdd0c092053aa5af13f"

REGISTRATION_PATH = "registration_confirmed"
OPERATIONAL_PATH = "operational_binding_confirmed"
NONE_REACHED_PATH = "none_reached"

# What a single immutable run may name, against what only a completed set can derive.
RUN_MANIFEST_PATHS = (REGISTRATION_PATH, NONE_REACHED_PATH)

FIELD_GROUPS = ("BASE_UNCHANGED", "V2_RUN_MANIFEST", "V2_QUALIFICATION_BUNDLE")

BUNDLE_OBLIGATION_TOKENS = (
    "CONSTITUENT_RUN_EVENT_IDS",
    "SHARED_IDENTITY_BINDING",
    "READINESS_PROVEN",
    "NO_KNOWN_MISMATCH_PROVEN",
    "AUTHORIZED_SET_COMPLETE",
    "REQUIRED_RESULT_CONDITION",
    "PATH_NAMED",
)

# The sentence the first cut carried. It denied additions the same section made, so its
# absence is proven rather than left to the rule set happening not to contain it.
RETIRED_NO_ADDED_FIELD_CLAIM = "No other field is removed, added or reordered."

PREREQUISITE_TOKENS = (
    "IMAGE_DIGEST_EXACT",
    "STARTUP_PROFILE_HASH",
    "RENDERED_LAUNCH_BINDING",
    "REQUESTED_PARSER_ID",
    "PLUGIN_ARTIFACT_DIGEST_AND_LOAD_PATH",
    "READINESS_REACHED",
    "L1_PARSER_DEPENDENT_SET_COMPLETE",
    "NO_KNOWN_MISMATCH",
)

MISMATCH_DOMAINS = ("manifest", "profile", "artifact", "plugin", "capture", "identity")

AMENDMENT_RULE_IDS = (
    "V1", "V2", "V3", "V4", "V5", "V6", "V7",
    "C5-B1", "C5-B2",
    "C5-P1", "C5-P2", "C5-P3",
    "C5-P4.1", "C5-P4.2", "C5-P4.3", "C5-P4.4",
    "C5-P4.5", "C5-P4.6", "C5-P4.7", "C5-P4.8",
    "C5-P5",
    "C5-V1", "C5-V2", "C5-V3", "C5-V4", "C5-V5",
    "C5-R1", "C5-R2", "C5-R3", "C5-R4",
    "H2-1", "H2-2",
    "H2-2.1", "H2-2.2", "H2-2.3",
    "H2-3", "H2-4", "H2-5", "H2-6", "H2-7", "H2-8",
    "H2-9", "H2-10", "H2-11", "H2-12", "H2-13",
    "H2-13.1", "H2-13.2", "H2-13.3", "H2-13.4",
    "H2-13.5", "H2-13.6", "H2-13.7",
    "H2-14", "H2-15",
)

# Every rule the base contract owns and this amendment must therefore not restate. C5 and H2
# are absent because they are the two it replaces.
V1_RULE_IDS = (
    "A1", "A2", "A3", "A4", "A5", "A6", "A7",
    "B1", "B2", "B3",
    "C1", "C2", "C3", "C4",
    "D-L1", "D-L2", "D-L3", "D-L4", "D-L5",
    "E1", "E2", "E3", "E4", "E5", "E6",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9",
    "G1", "G2", "G3", "G4",
    "H1", "H3",
    "J1", "J2", "J3", "J4",
)

# The base contract's own section headings. Their presence here would mean the delta grew a
# copy of the document it defers to.
V1_SECTION_HEADINGS = (
    "## A — Identities",
    "## B — Two Cycles",
    "## D — Qualification Layers",
    "## E — Test Sets, Provenance, Refresh, Qualification Status",
    "## F — Scoring",
    "## G — Statistics & Reporting",
    "## J — Freeze & Versioning",
)

BACKTICKED = re.compile(r"`([^`]+)`")


def normalized_bytes(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


V2_TEXT = V2_PATH.read_text(encoding="utf-8")


def table_rows(text):
    """Every markdown table row that carries content, as stripped cells.

    Separator rows and the `ID` header row are dropped, so what remains is exactly the rows
    that declare something.
    """
    rows = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        if cells[0] == "ID":
            continue
        rows.append(cells)
    return rows


ROWS = table_rows(V2_TEXT)
RULES = {cells[0]: cells for cells in ROWS}


def rule(rule_id):
    assert rule_id in RULES, f"{rule_id} is not declared in {V2_PATH.name}"
    return RULES[rule_id]


def body(rule_id):
    """The rule text: the last cell, so the two- and three-column tables read the same."""
    return rule(rule_id)[-1]


def headings(text, level="## "):
    return tuple(
        line.strip() for line in text.splitlines() if line.strip().startswith(level)
    )


def field(label):
    match = re.search(rf"^\*\*{re.escape(label)}:\*\* +`([^`]+)`", V2_TEXT, re.MULTILINE)
    assert match, f"the header declares no `{label}` field"
    return match.group(1)


class TestIdentityAndBase:
    """A delta that cannot say which contract it is, or which it amends, is not usable."""

    def test_the_contract_identity_is_v2(self):
        assert field("Contract identity") == V2_IDENTITY

    def test_the_base_contract_is_v1(self):
        assert field("Base contract") == V1_IDENTITY

    def test_the_base_document_is_the_frozen_v1_file(self):
        declared = field("Base document")
        assert declared == "Gepetto/E3/llmac/MEASUREMENT_LOGIC.md"
        assert (REPO_ROOT / declared).is_file()

    def test_v1_names_the_base_identity_and_names_it_frozen(self):
        v1 = V1_PATH.read_text(encoding="utf-8")
        assert f"FROZEN as `{V1_IDENTITY}`" in v1

    def test_the_rule_that_carries_the_identity_names_both_versions(self):
        assert set(BACKTICKED.findall(body("V1"))) >= {V2_IDENTITY, V1_IDENTITY}


class TestV1IsTheImmutableBase:
    """The whole amendment rests on v1 being unchanged; that is asserted, not assumed."""

    def test_the_v1_document_is_byte_for_byte_unchanged(self):
        assert hashlib.sha256(normalized_bytes(V1_PATH)).hexdigest() == V1_SHA256

    def test_the_amendment_declares_v1_frozen_and_immutable(self):
        text = body("V4").lower()
        assert "frozen" in text and "immutable" in text

    def test_the_amendment_declares_that_it_edits_no_line_of_the_base(self):
        assert "edits no line" in body("V4")

    def test_v1_evidence_keeps_v1_semantics(self):
        assert "keeps v1's semantics" in body("V4")

    def test_v2_evidence_binds_explicitly_to_v2(self):
        assert V2_IDENTITY in body("V5")
        assert "assessment_contract_version" in body("V5")

    def test_the_two_versions_are_never_mixed(self):
        text = body("V5").lower()
        assert "never mixed" in text
        for surface in ("aggregation", "rate", "comparison", "qualification bundle"):
            assert surface in text, surface

    def test_the_freeze_is_the_operator_commit(self):
        text = body("V7").lower()
        assert "frozen" in text and "operator commit" in text


class TestOnlyC5AndH2AreReplaced:
    """The scope claim is the contract's own load-bearing promise."""

    def test_the_scope_rule_names_exactly_c5_and_h2(self):
        assert BACKTICKED.findall(body("V3")) == ["C5", "H2"]

    def test_no_other_rule_is_replaced_added_retired_or_reinterpreted(self):
        text = body("V3").lower()
        for verb in ("replaced", "added", "retired", "reinterpreted"):
            assert verb in text, verb

    def test_unnamed_base_rules_hold_unchanged_and_are_not_reproduced(self):
        text = body("V2").lower()
        assert "holds unchanged" in text
        assert "does not reproduce them" in text

    def test_exactly_two_sections_declare_a_replacement(self):
        replacing = [h for h in headings(V2_TEXT) if "replaces" in h]
        assert len(replacing) == 2

    def test_the_replacing_sections_are_c5_and_h2(self):
        replacing = [h for h in headings(V2_TEXT) if "replaces" in h]
        assert [h[len("## ") :].split(" ", 1)[0] for h in replacing] == ["C5", "H2"]

    def test_every_replacing_section_names_the_base_contract_it_replaces_in(self):
        for heading in (h for h in headings(V2_TEXT) if "replaces" in h):
            assert V1_IDENTITY in heading, heading

    def test_the_declared_rule_set_is_exactly_the_amendment_set(self):
        assert sorted(RULES) == sorted(AMENDMENT_RULE_IDS)

    @pytest.mark.parametrize("rule_id", V1_RULE_IDS)
    def test_no_base_rule_is_copied_into_the_amendment(self, rule_id):
        assert rule_id not in RULES

    @pytest.mark.parametrize("heading", V1_SECTION_HEADINGS)
    def test_no_base_rule_table_section_is_copied(self, heading):
        assert heading not in V2_TEXT

    @pytest.mark.parametrize("layer", ["L0", "L1", "L2", "L3", "L4", "L5"])
    def test_the_layer_table_is_not_copied(self, layer):
        """The base D table keys on the layer name, not on a rule ID, so it needs its own check."""
        first_cells = {cells[0].strip("* ").split(" ")[0] for cells in ROWS}
        assert layer not in first_cells

    def test_the_guard_would_notice_a_copied_rule(self):
        """A row lifted verbatim from the base contract fails the same check, not by luck."""
        smuggled = table_rows("| ID | Rule |\n|---|---|\n| A1 | `subject_id` = ... |\n")
        assert [cells[0] for cells in smuggled] == ["A1"]
        assert "A1" in V1_RULE_IDS


class TestNoNewMachineryIsCreated:
    """A measurement amendment that quietly needs a store is not a measurement amendment."""

    @pytest.mark.parametrize(
        "artefact",
        [
            "database",
            "store",
            "research pipeline",
            "event class",
            "projection",
            "catalog content",
            "task",
            "evaluator",
            "result schema",
            "invalid reason",
        ],
    )
    def test_the_amendment_disclaims_the_artefact(self, artefact):
        assert f"no {artefact}" in body("V6")

    def test_the_amendment_calls_itself_a_semantic_correction(self):
        assert "semantic correction" in body("V6")


class TestBackendStrictnessRemains:
    """The parser axis relaxes; the backend axis must be seen not to."""

    def test_the_backend_requires_runtime_originated_selection_evidence(self):
        text = body("C5-B1")
        assert "runtime-originated selection evidence" in text
        assert "the selection it made" in text

    def test_api_metadata_alone_does_not_confirm_the_backend(self):
        assert "API metadata alone does not confirm it" in body("C5-B1")

    def test_a_requested_argument_echo_does_not_confirm_the_backend(self):
        assert "requested-argument echo" in body("C5-B1")

    def test_the_backend_axis_admits_no_derived_path(self):
        assert "no derived path" in body("C5-B2")

    def test_absent_backend_evidence_is_never_upgraded(self):
        text = body("C5-B2")
        assert "invalid reason" in text
        assert "no operational argument upgrades it" in text.lower()

    @pytest.mark.parametrize("rule_id", ["C5-B1", "C5-B2"])
    def test_no_backend_rule_offers_a_parser_evidence_path(self, rule_id):
        text = body(rule_id)
        assert REGISTRATION_PATH not in text
        assert OPERATIONAL_PATH not in text


class TestBothParserPathsAreNamed:
    """Two paths, named, closed. Anything else reopens what v2 exists to close."""

    def test_the_axis_declares_exactly_two_paths(self):
        text = body("C5-P1")
        assert "exactly one of two paths" in text
        assert set(BACKTICKED.findall(text)) == {REGISTRATION_PATH, OPERATIONAL_PATH}

    def test_there_is_no_third_path_and_no_partial_credit(self):
        text = body("C5-P1")
        assert "no third path" in text
        assert "no partial credit" in text

    def test_the_registration_path_is_the_direct_one(self):
        text = body("C5-P2")
        assert REGISTRATION_PATH in text
        assert "runtime-originated evidence identifies the selected parser implementation" in text
        assert "direct confirmation" in text

    def test_the_registration_path_token_is_the_one_the_evidence_port_already_uses(self):
        assert EVIDENCE_KIND_REGISTRATION == REGISTRATION_PATH

    def test_the_operational_path_is_derived_and_gated_on_every_prerequisite(self):
        text = body("C5-P3")
        assert OPERATIONAL_PATH in text
        assert "derived qualification evidence" in text
        assert "every prerequisite in C5-P4" in text

    def test_a_missing_prerequisite_refuses_rather_than_weakens(self):
        text = body("C5-P3")
        assert "refuses the path outright" in text
        assert "never weakens it" in text

    def test_the_derived_path_is_owned_by_the_bundle_already_on_the_c5_side(self):
        """C5 and H2 must not disagree about who may assert the path."""
        text = body("C5-P3")
        assert "derived by the qualification evidence bundle (H2.3)" in text
        assert "no run manifest asserts it" in text


class TestOperationalBindingPrerequisites:
    """Each prerequisite is a row of its own, so none can be lost in a sentence."""

    @staticmethod
    def _prerequisite_rows():
        return {cells[1].strip("`"): cells for cells in ROWS if cells[0].startswith("C5-P4.")}

    def test_the_prerequisite_token_set_is_exactly_the_declared_one(self):
        assert sorted(self._prerequisite_rows()) == sorted(PREREQUISITE_TOKENS)

    @pytest.mark.parametrize("token", PREREQUISITE_TOKENS)
    def test_every_prerequisite_carries_a_requirement(self, token):
        assert self._prerequisite_rows()[token][-1].strip()

    def test_the_image_digest_must_be_exact(self):
        text = body("C5-P4.1")
        assert "exact runtime image digest" in text
        for weaker in ("tag", "floating reference", "truncated digest"):
            assert weaker in text, weaker

    def test_the_startup_profile_hash_is_the_one_actually_started_from(self):
        assert "startup-profile hash" in body("C5-P4.2")
        assert "actually started from" in body("C5-P4.2")

    def test_the_rendered_launch_artifact_is_bound(self):
        assert "rendered launch artifact" in body("C5-P4.3")

    def test_the_requested_parser_id_is_the_id_the_path_claims(self):
        text = body("C5-P4.4")
        assert "parser ID requested at launch" in text
        assert "the ID this path claims" in text

    def test_a_plugin_path_binds_the_artifact_digest_and_its_load_path(self):
        text = body("C5-P4.5")
        assert "plugin artifact digest" in text
        assert "load/mount path" in text

    def test_the_plugin_prerequisite_is_conditional_and_fails_closed(self):
        text = body("C5-P4.5")
        assert "Not applicable to a built-in parser" in text
        assert "unproven on a plugin path is a refusal" in text

    def test_readiness_must_be_reached_in_this_run(self):
        text = body("C5-P4.6")
        assert "reached readiness successfully" in text
        assert "this run's own startup" in text

    def test_the_l1_set_must_be_complete_authorized_positive_and_negative(self):
        text = body("C5-P4.7").lower()
        for term in ("complete", "authorized", "positive", "negative"):
            assert term in text, term

    def test_an_incomplete_or_failing_l1_set_refuses_the_path(self):
        text = body("C5-P4.7")
        for condition in ("incomplete set", "unauthorized substitute set", "one failing case"):
            assert condition in text, condition
        assert "refuses the path" in text

    @pytest.mark.parametrize("domain", MISMATCH_DOMAINS)
    def test_every_mismatch_domain_is_named(self, domain):
        assert domain in BACKTICKED.findall(body("C5-P4.8"))

    def test_a_known_mismatch_refuses_regardless_of_results(self):
        assert "whatever the results say" in body("C5-P4.8")


class TestTheClaimBoundary:
    """What the derived path proves, and the sentence that stops it proving more."""

    def test_the_operational_path_proves_the_named_configuration(self):
        assert "named parser configuration was operationally in force" in body("C5-P5")

    def test_it_is_not_an_observation_of_the_internal_parser_class(self):
        text = body("C5-P5")
        assert "not a direct observation" in text
        assert "internal parser class" in text

    def test_it_is_never_reported_or_aggregated_as_one(self):
        text = body("C5-P5")
        assert "never reported, aggregated or cited as one" in text


class TestValidityAndOutcomeStaySeparate:
    """The relaxation must not become a back door from results into validity."""

    def test_the_outcome_never_determines_validity(self):
        text = body("C5-V1")
        assert "never determines its run validity" in text
        assert "decides first and alone" in text

    def test_an_l1_pass_cannot_make_an_invalid_run_valid(self):
        assert body("C5-V2") == "An L1 PASS cannot make an INVALID run VALID."

    def test_an_l1_fail_cannot_make_a_valid_run_invalid(self):
        assert body("C5-V3") == "An L1 FAIL cannot make a VALID run INVALID."

    def test_the_derived_path_needs_the_complete_set_and_never_one_run(self):
        text = body("C5-V4")
        assert "only after the complete authorized L1 parser-dependent set" in text
        assert "never asserted from a single run" in text

    def test_deriving_the_path_rewrites_no_constituent_run(self):
        assert "rewrites no constituent run's validity or outcome" in body("C5-V4")

    def test_a_constituent_run_is_judged_on_its_own_binding_readiness_and_mismatch(self):
        text = body("C5-V5")
        for term in ("exact effective binding", "readiness", "absence of a known mismatch"):
            assert term in text, term

    def test_a_constituent_run_is_never_judged_from_the_path_the_set_reaches(self):
        assert "never from the parser evidence path" in body("C5-V5")

    @pytest.mark.parametrize("token", ["VALID", "INVALID", "PASS", "FAIL"])
    def test_the_separation_rules_use_the_base_contract_vocabulary(self, token):
        separation = " ".join(body(f"C5-V{n}") for n in range(1, 6))
        assert token in separation
        assert token in validity.RUN_VALIDITY + validity.ASSESSMENT_OUTCOMES


class TestInvalidReasonsAreUnchanged:
    """No new reason, and every reason named is one the gate already knows."""

    REASON_RULES = ("C5-R1", "C5-R2", "C5-R3", "C5-R4")

    @staticmethod
    def _tokens(rule_id):
        return [t for t in BACKTICKED.findall(body(rule_id)) if t.isupper()]

    def test_the_reason_set_is_declared_unchanged(self):
        text = body("C5-R1")
        assert "unchanged" in text
        assert "adds no reason, retires none and renames none" in text

    def test_parser_and_plugin_preparation_faults_map_to_existing_reasons(self):
        assert set(self._tokens("C5-R2")) == {
            "PROFILE_MISMATCH",
            "MANIFEST_MISMATCH",
            "HARNESS_DEFECT",
        }

    def test_a_preparation_fault_is_never_attributed_to_the_candidate(self):
        assert "never attributed to the candidate" in body("C5-R2")

    def test_missing_required_path_evidence_maps_to_telemetry_incomplete(self):
        assert self._tokens("C5-R3") == ["TELEMETRY_INCOMPLETE"]

    def test_runtime_unsupported_needs_proven_exact_preparation_first(self):
        text = body("C5-R4")
        assert "Runtime unsupported is attributable only after" in text
        assert "neither native support nor an applicable plugin path" in text

    def test_runtime_unsupported_is_then_a_valid_run_with_a_failure_class(self):
        assert set(self._tokens("C5-R4")) == {"VALID", "RUNTIME_START", "PARSER"}
        assert "by observed phase" in body("C5-R4")

    def test_an_unproven_cause_stays_invalid_rather_than_attributable(self):
        text = body("C5-R4")
        assert "the cause stays unresolved" in text
        assert "invalid per C5-R2 or C5-R3" in text

    @pytest.mark.parametrize("rule_id", REASON_RULES)
    def test_no_mapping_rule_invents_a_token(self, rule_id):
        known = (
            validity.INVALID_REASONS
            + validity.FAILURE_CLASSES
            + validity.RUN_VALIDITY
            + validity.ASSESSMENT_OUTCOMES
        )
        for token in self._tokens(rule_id):
            assert token in known, token


class TestFieldOwnershipIsSplitNotDenied:
    """The first cut denied adding fields in the same section that added three of them."""

    @staticmethod
    def _group_rows():
        return {cells[1].strip("`"): cells for cells in ROWS if cells[0].startswith("H2-2.")}

    def test_the_retired_no_added_field_claim_is_gone(self):
        assert RETIRED_NO_ADDED_FIELD_CLAIM not in V2_TEXT

    def test_the_base_field_set_holds_except_the_one_replaced_field(self):
        text = body("H2-1")
        assert "holds unchanged" in text
        assert "confirmed-active-backend-and-parser field" in text

    def test_only_removal_and_reordering_are_disclaimed(self):
        assert "No base field is removed or reordered." in body("H2-1")

    def test_the_additions_are_admitted_and_declared(self):
        text = body("H2-1")
        assert "does add fields" in text
        assert "declared in H2-2" in text
        assert "never left implicit" in text

    def test_the_field_groups_are_exactly_the_three_declared(self):
        assert sorted(self._group_rows()) == sorted(FIELD_GROUPS)

    @pytest.mark.parametrize(
        "group,owner",
        [
            ("BASE_UNCHANGED", "constituent run manifest"),
            ("V2_RUN_MANIFEST", "constituent run manifest"),
            ("V2_QUALIFICATION_BUNDLE", "qualification evidence bundle"),
        ],
    )
    def test_every_group_names_its_owner(self, group, owner):
        assert self._group_rows()[group][2] == owner

    def test_the_two_owners_do_not_leak_into_each_other(self):
        text = body("H2-2")
        assert "never appears in a run manifest" in text
        assert "never carries a bundle-level derivation" in text

    def test_the_bundle_group_holds_the_derived_path(self):
        text = self._group_rows()["V2_QUALIFICATION_BUNDLE"][-1]
        assert OPERATIONAL_PATH in text
        assert "No run manifest carries one." in text

    def test_the_base_group_is_unchanged_in_meaning_type_and_position(self):
        assert "Unchanged in meaning, type and position." in self._group_rows()["BASE_UNCHANGED"][-1]


class TestTheConstituentRunManifest:
    """What one immutable run may say about itself, and what it may never say."""

    RUN_RULES = ("H2-3", "H2-4", "H2-5", "H2-6", "H2-7", "H2-8", "H2-9", "H2-10", "H2-11")

    def test_the_run_manifest_binds_the_v2_contract_version(self):
        text = body("H2-3")
        assert "assessment_contract_version" in text
        assert V2_IDENTITY in BACKTICKED.findall(text)

    @pytest.mark.parametrize(
        "ref",
        [
            "image digest",
            "startup-profile hash",
            "rendered launch ref",
            "requested parser ID",
            "plugin artifact digest",
            "load/mount path",
        ],
    )
    def test_the_effective_binding_and_its_supporting_refs_are_recorded(self, ref):
        assert ref in body("H2-4")

    def test_the_plugin_refs_stay_conditional(self):
        assert "where the parser is plugin-based" in body("H2-4")

    def test_the_run_records_its_own_readiness_validity_and_outcome(self):
        text = body("H2-5")
        for own in ("own readiness evidence", "own run validity", "own assessment outcome"):
            assert own in text, own

    def test_a_run_manifest_admits_exactly_two_path_values(self):
        text = body("H2-6")
        assert "exactly one parser evidence path" in text
        assert "exactly two admissible values" in text
        assert set(BACKTICKED.findall(text)) == set(RUN_MANIFEST_PATHS)

    def test_registration_is_used_when_directly_available_and_none_reached_otherwise(self):
        text = body("H2-6")
        assert f"`{REGISTRATION_PATH}` where runtime-originated registration evidence" in text
        assert "directly available" in text
        assert f"otherwise `{NONE_REACHED_PATH}`" in text

    def test_the_run_level_path_is_named_never_inferred(self):
        assert "never inferred by a reader" in body("H2-6")

    def test_a_run_manifest_never_carries_the_derived_path(self):
        text = body("H2-7")
        assert f"never carries `{OPERATIONAL_PATH}`" in text
        assert "property of a completed set, not of a run" in text
        assert "under any condition" in text

    @pytest.mark.parametrize("rule_id", RUN_RULES)
    def test_no_run_manifest_rule_offers_the_derived_path_as_a_value(self, rule_id):
        """H2-7 names it only to forbid it; no other run-side rule may name it at all."""
        if rule_id == "H2-7":
            return
        assert OPERATIONAL_PATH not in body(rule_id), rule_id

    def test_a_run_manifest_is_immutable_once_emitted(self):
        text = body("H2-8")
        assert "immutable" in text
        assert "never rewritten" in text
        assert "no later derivation edits, supersedes or reinterprets it" in text

    def test_the_backend_field_stays_runtime_originated(self):
        text = body("H2-9")
        assert "unchanged" in text
        assert "runtime-originated selection evidence per C5-B1" in text

    def test_none_reached_alone_never_makes_a_run_invalid(self):
        text = body("H2-10")
        assert f"`{NONE_REACHED_PATH}` alone never makes a constituent run INVALID" in text
        assert "decided by C5-V5" in text

    def test_none_reached_leaves_the_run_outcome_immutable(self):
        assert "own outcome stands immutable" in body("H2-10")

    def test_none_reached_blocks_parser_dependent_attribution(self):
        text = body("H2-11")
        assert f"path is `{NONE_REACHED_PATH}`" in text
        assert "cannot support a parser-dependent qualification or candidate attribution" in text

    def test_the_block_lifts_only_when_the_bundle_reaches_an_admissible_path(self):
        text = body("H2-11")
        assert "until the qualification evidence bundle reaches an admissible parser path" in text
        assert "The run's own record is complete; the attribution built on it is not." in text


class TestTheQualificationEvidenceBundle:
    """One owner for the derived path, and it owns it after the set, not during it."""

    @staticmethod
    def _obligation_rows():
        return {cells[1].strip("`"): cells for cells in ROWS if cells[0].startswith("H2-13.")}

    def test_the_bundle_is_the_sole_owner_of_the_derived_path(self):
        text = body("H2-12")
        assert f"sole owner of `{OPERATIONAL_PATH}`" in text
        assert "Only the bundle derives that path" in text

    def test_the_bundle_derives_only_after_the_complete_authorized_set(self):
        assert "only after the complete authorized L1 parser-dependent set has completed" in body(
            "H2-12"
        )

    def test_one_unproven_obligation_refuses_the_derivation(self):
        text = body("H2-13")
        assert "only when it proves every obligation" in text
        assert "One unproven obligation refuses the derivation." in text

    def test_the_obligation_token_set_is_exactly_the_declared_one(self):
        assert sorted(self._obligation_rows()) == sorted(BUNDLE_OBLIGATION_TOKENS)

    @pytest.mark.parametrize("token", BUNDLE_OBLIGATION_TOKENS)
    def test_every_obligation_carries_a_requirement(self, token):
        assert self._obligation_rows()[token][-1].strip()

    def test_the_bundle_references_immutable_run_event_ids_and_never_rewrites_them(self):
        text = body("H2-13.1")
        assert "immutable constituent `run_event_id`s" in text
        assert "it never rewrites them" in text

    @pytest.mark.parametrize(
        "identity",
        [
            "image digest",
            "startup-profile hash",
            "rendered launch",
            "requested parser ID",
            "plugin artifact digest with load/mount path",
        ],
    )
    def test_the_shared_identities_are_bound(self, identity):
        assert identity in body("H2-13.2")

    def test_readiness_is_proven_across_the_referenced_runs(self):
        assert "every referenced run reached readiness" in body("H2-13.3")

    @pytest.mark.parametrize("domain", MISMATCH_DOMAINS)
    def test_every_mismatch_domain_is_proven_absent(self, domain):
        assert domain in BACKTICKED.findall(body("H2-13.4"))

    def test_the_authorized_set_must_be_complete_and_two_sided(self):
        text = body("H2-13.5")
        assert "complete authorized L1 parser-dependent set" in text
        assert "positive and its negative cases both" in text
        assert "no unauthorized substitute" in text

    def test_the_required_result_condition_is_stated(self):
        text = body("H2-13.6")
        assert "required result condition" in text
        assert "every case of that set passed" in text

    def test_the_resulting_path_is_named_explicitly(self):
        text = body("H2-13.7")
        assert "Names the resulting parser evidence path explicitly" in text
        assert "An unnamed path is not a derived path." in text

    def test_a_failed_derivation_leaves_evidence_incomplete_and_rewrites_nothing(self):
        text = body("H2-14")
        assert "leaves the qualification evidence incomplete" in text
        assert "rewrites no constituent run" in text
        assert "changes no run's validity or outcome" in text

    def test_a_failed_derivation_is_never_pushed_down_to_the_run(self):
        assert "never recorded as a run-level fact" in body("H2-14")


class TestTheLifecycleRunsOneWay:
    """Run → complete set → bundle. Anything reaching backwards edits an immutable record."""

    def test_the_three_stages_are_named_in_order(self):
        text = body("H2-15")
        stages = (
            "run manifest emitted",
            "complete authorized L1 parser-dependent set completed",
            "bundle derives the path",
        )
        positions = [text.find(stage) for stage in stages]
        assert all(p >= 0 for p in positions), positions
        assert positions == sorted(positions)

    def test_no_step_reaches_backwards(self):
        text = body("H2-15")
        assert "one direction" in text
        assert "No step reaches backwards" in text

    def test_the_section_states_why_two_records_exist(self):
        assert "Two records, not one." in V2_TEXT
        assert "no single run knows about" in V2_TEXT

    def test_the_three_h2_subsections_exist(self):
        subsections = headings(V2_TEXT, "### ")
        for expected in ("### H2.1", "### H2.2", "### H2.3"):
            assert any(h.startswith(expected) for h in subsections), expected


class TestTheGateMappingStaysComplete:
    """A contract proof nothing runs is not a proof."""

    def test_this_file_is_mapped_to_the_contract_gate(self):
        assert gates.gate_of(GATE_FILE) == gates.GATE_CONTRACT

    def test_this_file_is_selected_by_the_contract_gate(self):
        assert f"{gates.TEST_ROOT}/{GATE_FILE}" in gates.files(gates.GATE_CONTRACT)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True

    def test_a_change_to_the_amendment_selects_every_gate(self):
        """The amendment lives under the production root, which has no file-level narrowing."""
        changed = ["Gepetto/E3/llmac/MEASUREMENT_LOGIC_V2.md"]
        assert gates.gates_for_changed(changed) == gates.GATE_ORDER
