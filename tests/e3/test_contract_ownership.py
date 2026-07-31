# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Contract Primitive Ownership"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.OwnershipProof"
# FilePath: "tests/e3/test_contract_ownership.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Static proof that no module under contracts/ obtains a shared token or primitive from
#   the v1 schema modules, plus the value, hash, acceptance and refusal sentinels that pin
#   the move as behaviour-neutral.
# Version: "0.1.0"
# DocID: "5b0f21a5992b87aaed464f97488393f5b8345d9410ae993f9a8057163392795f"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""The move is only safe if nothing observable moved with it. Ownership is proven from the
import graph rather than from a convention, and every sentinel below is a value that was
already committed before the move — none is regenerated from the code it is checking.
"""

import ast
import json
import pathlib

import pytest

from Gepetto.E3.llmac import harvest, subjects
from Gepetto.E3.llmac.contracts import subject_primitives as sp
from Gepetto.E3.llmac.contracts import vocabulary as vocab

from . import gates
from .prp_reproducers import gemma_vendor_launch_descriptor, nemotron_vendor_launch_descriptor

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
CONTRACTS_DIR = LLMAC_DIR / "contracts"
SNAPSHOT_DIR = LLMAC_DIR / "snapshots" / "prp"

LEGACY_MODULES = ("Gepetto.E3.llmac.harvest", "Gepetto.E3.llmac.subjects")

# Either stage can be the first to consume a projection: W11 projects it onto a device, W8
# observes a start through it, and whichever arrives first is the one that owed the consumer.
DUE_W8_OR_W11 = "W8_OR_W11"
# W6B_PROJECTOR is gone rather than unused: rendered_launch_v1's consumer arrived with
# project-launch, and a stage token nothing is due at would read as an obligation still
# open. FIRST_RUNTIME_COLUMN_OPEN went the same way when the harvest trio closed, and
# S2_S3 when the window consumer closed the last of the campaign cluster.
DUE_STAGES = (DUE_W8_OR_W11,)

# The workflow contracts authorized to exist without a production consumer, and the stage
# each one's consumer is due at. Meaning is Framework §3b.6; this only fences the set.
CONSUMER_PENDING = (
    ("launch_script_projection_v1", DUE_W8_OR_W11),
)

# Every declared module's contract test gates with the contracts. This was a carve-out while
# the WORKFLOW gate existed; that gate retired when S2b gave its last contract a consumer, so
# the tuple now names the whole pending set and the rule below is a completeness check.
CONTRACT_GATED_PENDING = ("launch_script_projection_v1",)

# The contract whose consumer arrived, and the production command that is it. Kept as a
# positive assertion rather than only as a deletion: removing a pending entry proves that
# nobody declared an obligation, not that anybody discharged one.
# Closure asserts that a consumer EXISTS, never that the contract's full substance is
# exercised: the harvest trio closes because a cell seal certifies a harvest completion
# through it, not because anything here authors harvests. That stays column-open/W8.
CLOSED_BY_CONSUMER = (
    ("campaign_cell_content_v1", "campaign"),
    ("campaign_cell_v1", "campaign"),
    ("campaign_preparation_v1", "campaign"),
    ("harvest_preparation_v1", "campaign"),
    ("harvest_step_v1", "campaign"),
    ("hypothesis_attempt_v1", "campaign"),
    ("hypothesis_history_v1", "campaign"),
    ("hypothesis_v1", "campaign"),
    ("issue_sweep_v1", "campaign"),
    ("launch_admission_v1", "campaign"),
    ("rendered_launch_v1", "project-launch"),
    ("window_handoff_v1", "campaign"),
)

# What a probe specification must never reach: the run lifecycle and everything it owns.
RUN_MACHINERY = (
    "Gepetto.E3.llmac.driver",
    "Gepetto.E3.llmac.evidence",
    "Gepetto.E3.llmac.client",
    "Gepetto.E3.llmac.ports.lifecycle",
    "Gepetto.E3.llmac.ports.audit",
)

VOCABULARY_NAMES = (
    "CONFIDENCES",
    "EVIDENCE_TIERS",
    "PLATFORMS",
    "PROVENANCE_DERIVED",
    "PROVENANCE_KINDS",
    "SOURCE_CLASSES",
)
PRIMITIVE_CONSTANTS = (
    "CONTEXT_CAP_MODEL_DEFAULT",
    "KV_BUDGET_BLANKET_MAX",
    "KV_BUDGET_PHYSICAL_MAX",
    "TRT_DUAL_IDENTITY_FIELDS",
)
# Wrapped, not re-exported: the legacy module keeps its own exception type, so these five
# translate the type and nothing else.
WRAPPED_VALIDATORS = (
    "canonical_artifact_identity",
    "parse_artifact_identity",
    "validate_context_cap",
    "validate_device_id",
    "validate_environment_names",
)

# One refusing input per wrapped validator, and one accepting input, so both directions are
# compared across the two paths rather than asserted only where an error happens to occur.
WRAPPED_CASES = (
    ("canonical_artifact_identity", "hf:../etc@abc123", "HF:nvidia/Model@abc123"),
    ("parse_artifact_identity", "hf:nvidia/Model", "hf:nvidia/Model@abc123"),
    ("validate_context_cap", 0, 262144),
    ("validate_device_id", "192.168.50.151", "spark-509a"),
    ("validate_environment_names", ["HF_TOKEN=secret"], ["HF_HUB_OFFLINE", "HF_TOKEN"]),
)


def contract_modules():
    return sorted(p for p in CONTRACTS_DIR.glob("*.py") if p.name != "__init__.py")


def reached_modules(path, wanted):
    """Which of `wanted` a file reaches, in any ordinary static form — deferred ones included.

    `ast.walk` does not care about nesting, so an import inside a function body is seen
    exactly like a top-level one; a deferred import is still a dependency.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in wanted:
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            if node.module in wanted:
                found.add(node.module)
            elif node.module and node.module.count(".") >= 2:
                for alias in node.names:
                    if f"{node.module}.{alias.name}" in wanted:
                        found.add(f"{node.module}.{alias.name}")
    return sorted(found)


def legacy_imports(path):
    """Every v1 schema module a contract file reaches."""
    return reached_modules(path, LEGACY_MODULES)


class TestNoContractReachesTheV1Schemas:
    """The reason the two owner modules exist, enforced rather than done once."""

    @pytest.mark.parametrize("path", contract_modules(), ids=lambda p: p.name)
    def test_a_contract_module_does_not_import_harvest_or_subjects(self, path):
        assert legacy_imports(path) == []

    def test_the_guard_would_catch_each_import_form(self, tmp_path):
        for source in (
            "from Gepetto.E3.llmac.harvest import PLATFORMS",
            "from Gepetto.E3.llmac import subjects",
            "import Gepetto.E3.llmac.subjects",
        ):
            probe = tmp_path / "probe.py"
            probe.write_text(source, encoding="utf-8")
            assert legacy_imports(probe), source

    def test_an_ordinary_import_is_not_an_offender(self, tmp_path):
        probe = tmp_path / "clean.py"
        probe.write_text(
            "from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS\n"
            "from Gepetto.E3.llmac.identity import validate_id\n",
            encoding="utf-8",
        )
        assert legacy_imports(probe) == []

    def test_the_owner_modules_import_no_llmac_schema(self):
        for module in (CONTRACTS_DIR / "vocabulary.py", CONTRACTS_DIR / "subject_primitives.py"):
            assert legacy_imports(module) == []


class TestTheLegacyModulesReExportTheSameObjects:
    """Identity, not equality: a copy would drift on the first edit and nothing would say so."""

    @pytest.mark.parametrize("name", VOCABULARY_NAMES)
    def test_harvest_resolves_to_the_vocabulary_owner(self, name):
        assert getattr(harvest, name) is getattr(vocab, name)

    @pytest.mark.parametrize("name", PRIMITIVE_CONSTANTS)
    def test_subjects_resolves_to_the_primitive_owner(self, name):
        assert getattr(subjects, name) is getattr(sp, name)

    @pytest.mark.parametrize("name", WRAPPED_VALIDATORS)
    def test_a_wrapped_validator_is_not_the_owned_function(self, name):
        assert getattr(subjects, name) is not getattr(sp, name)


class TestTheTwoExceptionTypesStayDistinct:
    """The owner needs its own error; the legacy module's callers are pinned to theirs."""

    def test_the_legacy_type_is_not_the_primitive_type(self):
        assert subjects.SubjectValidationError is not sp.PrimitiveValidationError

    def test_neither_is_a_subclass_of_the_other(self):
        assert not issubclass(subjects.SubjectValidationError, sp.PrimitiveValidationError)
        assert not issubclass(sp.PrimitiveValidationError, subjects.SubjectValidationError)

    @pytest.mark.parametrize("error", [subjects.SubjectValidationError, sp.PrimitiveValidationError])
    def test_both_are_value_errors(self, error):
        assert issubclass(error, ValueError)

    @pytest.mark.parametrize("name,bad,_good", WRAPPED_CASES, ids=[c[0] for c in WRAPPED_CASES])
    def test_the_owned_path_raises_the_primitive_error(self, name, bad, _good):
        with pytest.raises(sp.PrimitiveValidationError):
            getattr(sp, name)(bad)

    @pytest.mark.parametrize("name,bad,_good", WRAPPED_CASES, ids=[c[0] for c in WRAPPED_CASES])
    def test_the_legacy_path_raises_the_subject_error(self, name, bad, _good):
        with pytest.raises(subjects.SubjectValidationError) as caught:
            getattr(subjects, name)(bad)
        assert type(caught.value).__name__ == "SubjectValidationError"

    @pytest.mark.parametrize("name,bad,_good", WRAPPED_CASES, ids=[c[0] for c in WRAPPED_CASES])
    def test_the_message_survives_the_translation(self, name, bad, _good):
        with pytest.raises(sp.PrimitiveValidationError) as owned:
            getattr(sp, name)(bad)
        with pytest.raises(subjects.SubjectValidationError) as legacy:
            getattr(subjects, name)(bad)
        assert str(legacy.value) == str(owned.value)

    @pytest.mark.parametrize("name,bad,_good", WRAPPED_CASES, ids=[c[0] for c in WRAPPED_CASES])
    def test_the_primitive_error_stays_the_cause(self, name, bad, _good):
        with pytest.raises(subjects.SubjectValidationError) as legacy:
            getattr(subjects, name)(bad)
        assert isinstance(legacy.value.__cause__, sp.PrimitiveValidationError)

    @pytest.mark.parametrize("name,_bad,good", WRAPPED_CASES, ids=[c[0] for c in WRAPPED_CASES])
    def test_an_accepted_value_returns_the_same_result(self, name, _bad, good):
        assert getattr(subjects, name)(good) == getattr(sp, name)(good)

    def test_a_moved_primitive_still_raises_under_the_legacy_name(self):
        with pytest.raises(subjects.SubjectValidationError, match="never an IP address"):
            subjects.validate_device_id("192.168.50.151")

    def test_a_snapshot_refusal_reaching_a_wrapper_stays_a_subject_error(self):
        with pytest.raises(subjects.SubjectValidationError, match="never an IP address"):
            subjects.validate_launch_descriptor(
                {
                    **{name: "x" for name in subjects.LAUNCH_DESCRIPTOR_FIELDS},
                    "environment_names": [],
                    "context_cap": "model_default",
                    "device_id": "192.168.50.151",
                    "endpoint_reference": "endpoint:127.0.0.1:8001",
                }
            )


class TestTheTokenValuesAreUnchanged:
    """Serialized tokens. A record already written cannot survive a re-spelling here."""

    def test_platforms(self):
        assert vocab.PLATFORMS == ("dgx_spark", "proart_p16")

    def test_source_classes(self):
        assert vocab.SOURCE_CLASSES == (
            "model_card",
            "vendor_playbook",
            "container_docs",
            "known_issues",
        )

    def test_provenance_kinds_and_the_derived_member(self):
        assert vocab.PROVENANCE_DERIVED == "DERIVED_CONSTRAINT"
        assert vocab.PROVENANCE_KINDS == (
            "GUIDANCE_FACT",
            "DERIVED_CONSTRAINT",
            "EMPIRICAL_OBSERVATION",
            "OPERATOR_OVERRIDE",
            "CONTRACT_DEFAULT",
        )

    def test_evidence_tiers_keep_their_order(self):
        assert vocab.EVIDENCE_TIERS == (
            "OFFICIAL_DOC",
            "REPRODUCIBLE_ISSUE",
            "INDEPENDENT_EVAL",
            "COMMUNITY_REPORT",
            "FORUM_LEAD",
        )
        assert harvest.tier_rank("OFFICIAL_DOC") == 0
        assert harvest.tier_rank("FORUM_LEAD") == 4

    def test_confidences(self):
        assert vocab.CONFIDENCES == ("HIGH", "MEDIUM", "LOW")

    def test_the_uma_ceilings_and_context_default(self):
        assert sp.KV_BUDGET_BLANKET_MAX == 0.85
        assert sp.KV_BUDGET_PHYSICAL_MAX == 0.95
        assert sp.CONTEXT_CAP_MODEL_DEFAULT == "model_default"
        assert sp.TRT_DUAL_IDENTITY_FIELDS == ("container_release", "trtllm_version")


class TestStoredHashesStillReproduce:
    """The hashes were committed before the move; the reproducers run the moved validators."""

    GEMMA = "65a64781d0d811750c8ec692a2cd61c0e2da69dbde47eac60751e44b0b77692d"
    NEMOTRON = "50785fa8571af04f855a960b2b4866f05200c443483c731b3d5ce9c1e2abc77a"

    @staticmethod
    def stored(name):
        return json.loads((SNAPSHOT_DIR / name).read_text(encoding="utf-8"))

    def test_the_gemma_recipe_reproduces_its_stored_hash(self):
        assert subjects.startup_profile_hash(gemma_vendor_launch_descriptor()) == self.GEMMA
        assert self.stored("p3c-gemma-vendor.json")["startup_profile_hash"] == self.GEMMA

    def test_the_nemotron_recipe_reproduces_its_stored_hash(self):
        assert subjects.startup_profile_hash(nemotron_vendor_launch_descriptor()) == self.NEMOTRON
        assert self.stored("p5-nemotron-vendor.json")["startup_profile_hash"] == self.NEMOTRON

    @pytest.mark.parametrize(
        "name",
        ["p3c-gemma-vendor.json", "p5-nemotron-vendor.json", "h1-qwen332b-trtllm-toolparser-qwen3.json"],
    )
    def test_a_stored_artifact_identity_is_already_canonical(self, name):
        stored = self.stored(name)["subject_descriptor"]["artifact_identity"]
        assert sp.canonical_artifact_identity(stored) == stored


class TestAcceptanceAndRefusalAreUnchanged:
    """One accepting and one refusing case per moved validator, on the pinned message."""

    def test_device_id_accepts_the_campaign_device(self):
        assert sp.validate_device_id("spark-509a") == "spark-509a"

    def test_device_id_refuses_a_dotted_quad(self):
        with pytest.raises(sp.PrimitiveValidationError, match="never an IP address"):
            sp.validate_device_id("192.168.50.151")

    def test_device_id_refuses_a_shell_active_character(self):
        with pytest.raises(sp.PrimitiveValidationError, match="disallowed characters"):
            sp.validate_device_id("spark;rm")

    def test_environment_names_accept_a_sorted_name_list(self):
        assert sp.validate_environment_names(["HF_HUB_OFFLINE", "HF_TOKEN"]) == [
            "HF_HUB_OFFLINE",
            "HF_TOKEN",
        ]

    def test_environment_names_refuse_a_value_bearing_entry(self):
        with pytest.raises(sp.PrimitiveValidationError, match="value-bearing"):
            sp.validate_environment_names(["HF_TOKEN=secret"])

    def test_environment_names_refuse_an_unsorted_list(self):
        with pytest.raises(sp.PrimitiveValidationError, match="must be sorted"):
            sp.validate_environment_names(["HF_TOKEN", "HF_HUB_OFFLINE"])

    def test_context_cap_accepts_the_explicit_default_and_a_positive_int(self):
        assert sp.validate_context_cap("model_default") == "model_default"
        assert sp.validate_context_cap(262144) == 262144

    def test_context_cap_refuses_a_bool_that_equals_one(self):
        with pytest.raises(sp.PrimitiveValidationError, match="context_cap"):
            sp.validate_context_cap(True)

    def test_artifact_identity_round_trips_and_lowercases_the_scheme(self):
        assert sp.canonical_artifact_identity("HF:nvidia/Model@abc123") == "hf:nvidia/Model@abc123"

    def test_artifact_identity_refuses_a_second_separator(self):
        with pytest.raises(sp.PrimitiveValidationError, match="exactly one ':'"):
            sp.canonical_artifact_identity("hf:local:nvidia/Model@abc123")

    def test_artifact_identity_refuses_a_traversal(self):
        with pytest.raises(sp.PrimitiveValidationError, match="must not contain '\\.\\.'"):
            sp.canonical_artifact_identity("hf:../etc@abc123")


class TestTheProbeSpecificationSeam:
    """The R4 consumer needs the canonical expectation, not the historical run driver."""

    def test_probe_specs_reaches_no_run_machinery(self):
        assert reached_modules(LLMAC_DIR / "probe_specs.py", RUN_MACHINERY) == []

    def test_the_replay_adapter_reaches_no_driver(self):
        assert reached_modules(LLMAC_DIR / "adapters" / "vllm_replay_binding.py", RUN_MACHINERY) == []

    def test_d21_reaches_no_driver(self):
        assert reached_modules(LLMAC_DIR / "d21.py", RUN_MACHINERY) == []

    def test_the_guard_would_see_a_deferred_import(self, tmp_path):
        probe = tmp_path / "deferred.py"
        probe.write_text(
            "def f():\n    from Gepetto.E3.llmac.driver import fc_expectation\n    return fc_expectation\n",
            encoding="utf-8",
        )
        assert reached_modules(probe, RUN_MACHINERY) == ["Gepetto.E3.llmac.driver"]

    def test_the_driver_is_the_one_that_depends_on_the_specification(self):
        assert reached_modules(LLMAC_DIR / "driver.py", ("Gepetto.E3.llmac.probe_specs",)) == [
            "Gepetto.E3.llmac.probe_specs"
        ]

    def test_the_moved_scorers_no_longer_hang_off_the_driver(self):
        from Gepetto.E3.llmac import driver

        for name in ("score_fc_probe", "score_prefill_probe", "pseudo_call_in_content", "_SCORERS"):
            assert not hasattr(driver, name), name


class TestTheConsumerPendingSetIsClosed:
    """A contract may wait for its consumer, but only if someone wrote down that it is.

    The declaration says which modules are authorized to have none yet and when one is due;
    what that obligation means stays in Framework §3b.6. Nothing here re-describes a schema.
    """

    @staticmethod
    def _declared():
        return dict(CONSUMER_PENDING)

    @staticmethod
    def _contract_gated_modules():
        """The module each CONTRACT-mapped contract test is about, by the estate's naming."""
        return {
            name[len("test_") : -len("_contract.py")]
            for name in (path.rsplit("/", 1)[1] for path in gates.files("CONTRACT"))
            if name.startswith("test_") and name.endswith("_contract.py")
        }

    @pytest.mark.parametrize("module,_due", CONSUMER_PENDING, ids=[m for m, _ in CONSUMER_PENDING])
    def test_every_declared_module_exists(self, module, _due):
        assert (CONTRACTS_DIR / f"{module}.py").is_file()

    @pytest.mark.parametrize("module,due", CONSUMER_PENDING, ids=[m for m, _ in CONSUMER_PENDING])
    def test_every_due_stage_is_a_known_token(self, module, due):
        assert due in DUE_STAGES

    def test_no_module_is_declared_twice(self):
        names = [module for module, _ in CONSUMER_PENDING]
        assert len(names) == len(set(names))

    def test_every_declared_module_gates_with_the_contracts(self):
        """A pending contract must be reachable by a gate, or nothing runs its test."""
        assert set(self._declared()) <= self._contract_gated_modules()

    def test_every_declared_module_is_contract_gated(self):
        assert set(self._declared()) == set(CONTRACT_GATED_PENDING)

    @pytest.mark.parametrize("module", CONTRACT_GATED_PENDING)
    def test_a_contract_gated_pending_module_is_declared(self, module):
        assert module in self._declared()
        assert module in self._contract_gated_modules()

    @pytest.mark.parametrize("module", CONTRACT_GATED_PENDING)
    def test_a_contract_gated_pending_module_is_mapped_to_the_contract_gate(self, module):
        names = {path.rsplit("/", 1)[1] for path in gates.files("CONTRACT")}
        assert f"test_{module}_contract.py" in names

    def test_no_closed_module_is_still_declared(self):
        assert not {m for m, _c in CLOSED_BY_CONSUMER} & set(self._declared())

    def test_a_declared_module_has_no_production_consumer_outside_the_set(self):
        """The reason the declaration exists: these are reachable from no entry point."""
        pending = {f"Gepetto.E3.llmac.contracts.{module}" for module, _ in CONSUMER_PENDING}
        for path in contract_modules():
            if path.stem in dict(CONSUMER_PENDING):
                continue
            assert reached_modules(path, tuple(pending)) == [], path.name

    @pytest.mark.parametrize("module,command", CLOSED_BY_CONSUMER)
    def test_a_closed_module_is_no_longer_declared_pending(self, module, command):
        assert module not in self._declared()
        assert module not in CONTRACT_GATED_PENDING

    @pytest.mark.parametrize("module,command", CLOSED_BY_CONSUMER)
    def test_a_closed_module_is_reached_from_the_production_cli(self, module, command):
        assert reached_modules(
            LLMAC_DIR / "cli.py", (f"Gepetto.E3.llmac.contracts.{module}",)
        ) == [f"Gepetto.E3.llmac.contracts.{module}"]

    @pytest.mark.parametrize("module,command", CLOSED_BY_CONSUMER)
    def test_the_command_that_closed_it_is_a_production_subcommand(self, module, command):
        # Reachability alone was already true at W6-A, when generate-launch only produced the
        # artifact. What closes the fence is a command that takes one as an input.
        from Gepetto.E3.llmac import cli

        parser = cli.build_parser()
        subcommands = [
            name
            for action in parser._subparsers._group_actions
            for name in action.choices
        ]
        assert command in subcommands

    def test_no_stage_token_is_declared_that_nothing_is_due_at(self):
        # A stage nothing waits for reads as an obligation still open.
        assert set(DUE_STAGES) == {due for _module, due in CONSUMER_PENDING}
