# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Gate Mapping Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.GateMappingTests"
# FilePath: "tests/e3/test_gate_mapping.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Cross-estate integrity for the gate mapping: every collected file mapped exactly once,
#   no stale or unmapped path, deterministic ordering, fail-closed affected-gate selection,
#   and no collected test module importing another.
# Version: "0.1.0"
# DocID: "5c1a83f0d7b24e69a0c5f83b1d76e402a9c4b7d0e35f18a6c2b90d4f7e1a3856"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.GateMapping"]
# DependsOn: ["pip:pytest"]
# ---

"""The mapping is the only selection list, so its integrity is checked here rather than
trusted. Nothing in this module imports a collected test module — that is one of the
invariants it proves.
"""

import ast
import pathlib

import pytest

from . import gates

TEST_DIR = pathlib.Path(gates.TEST_DIR)


class TestTheGateVocabulary:
    def test_the_six_gates_are_closed_and_ordered(self):
        assert gates.GATE_ORDER == (
            "CORE",
            "RUNTIME",
            "CONTRACT",
            "WORKFLOW",
            "LEGACY",
            "STAGE_CLOSE",
        )

    def test_every_mapped_gate_is_a_declared_gate(self):
        assert set(gates.MAPPING.values()) <= set(gates.GATE_ORDER)

    def test_every_gate_owns_at_least_one_file(self):
        for gate in gates.GATE_ORDER:
            assert any(g == gate for g in gates.MAPPING.values()), gate


class TestEveryCollectedFileIsMappedOnce:
    def test_the_mapping_validates_against_the_filesystem(self):
        assert gates.validate() is True

    def test_the_mapped_set_equals_the_collected_set(self):
        assert sorted(gates.MAPPING) == list(gates.collected_files())

    @pytest.mark.parametrize("name", sorted(gates.MAPPING))
    def test_every_mapped_file_exists(self, name):
        assert (TEST_DIR / name).is_file(), name

    @pytest.mark.parametrize("name", gates.collected_files())
    def test_every_collected_file_has_exactly_one_gate(self, name):
        assert gates.gate_of(name) in gates.GATE_ORDER

    def test_a_mapping_is_a_dict_so_one_file_cannot_hold_two_gates(self):
        assert len(gates.MAPPING) == len(set(gates.MAPPING))

    def test_the_union_of_the_gates_is_the_whole_estate(self):
        union = [p.rsplit("/", 1)[1] for p in gates.files()]
        assert sorted(union) == list(gates.collected_files())
        assert len(union) == len(set(union))


class TestUnmappedAndStalePathsFailLoudly:
    def test_a_new_test_file_cannot_enter_collection_silently(self, monkeypatch):
        arrived = tuple(sorted(set(gates.MAPPING) | {"test_brand_new.py"}))
        monkeypatch.setattr(gates, "collected_files", lambda: arrived)
        with pytest.raises(gates.GateMappingError, match="missing from the mapping"):
            gates.validate()

    def test_the_unmapped_error_names_the_file_and_where_to_fix_it(self, monkeypatch):
        arrived = tuple(sorted(set(gates.MAPPING) | {"test_brand_new.py"}))
        monkeypatch.setattr(gates, "collected_files", lambda: arrived)
        with pytest.raises(gates.GateMappingError) as exc:
            gates.validate()
        assert "test_brand_new.py" in str(exc.value)
        assert "tests/e3/gates.py" in str(exc.value)

    def test_a_deleted_file_left_in_the_mapping_fails(self, monkeypatch):
        monkeypatch.setitem(gates.MAPPING, "test_removed_yesterday.py", "CORE")
        with pytest.raises(gates.GateMappingError, match="no longer exist"):
            gates.validate()

    def test_an_unknown_gate_name_in_the_mapping_fails(self, monkeypatch):
        monkeypatch.setitem(gates.MAPPING, "test_gate_mapping.py", "SMOKE")
        with pytest.raises(gates.GateMappingError, match="unknown gate"):
            gates.validate()

    def test_an_ambiguity_marker_for_an_unmapped_file_fails(self, monkeypatch):
        monkeypatch.setattr(gates, "AMBIGUOUS", frozenset({"test_not_here.py"}))
        with pytest.raises(gates.GateMappingError, match=gates.AMBIGUOUS_MARKER):
            gates.validate()

    def test_an_unmapped_file_has_no_gate(self):
        with pytest.raises(gates.GateMappingError, match="no gate"):
            gates.gate_of("test_not_in_the_mapping.py")

    def test_an_unknown_gate_cannot_be_requested(self):
        with pytest.raises(gates.GateMappingError, match="unknown gate"):
            gates.files("SMOKE")


class TestAmbiguityIsEnumerable:
    def test_the_marker_is_named(self):
        assert gates.AMBIGUOUS_MARKER == "AMBIGUOUS_PENDING_R5"

    def test_every_ambiguous_file_is_enumerated_with_its_default(self):
        assert gates.ambiguous() == (("test_cli.py", "CORE"), ("test_manifest.py", "CORE"))

    def test_an_ambiguous_file_defaults_to_core(self):
        for name, gate in gates.ambiguous():
            assert gate == gates.GATE_CORE, name

    def test_ambiguity_is_a_subset_of_the_mapping(self):
        assert gates.AMBIGUOUS <= set(gates.MAPPING)


class TestOutputIsDeterministic:
    def test_repeat_calls_return_the_same_tuple(self):
        assert gates.files() == gates.files()
        assert gates.files("CONTRACT") == gates.files("CONTRACT")

    def test_gates_come_out_in_declaration_order(self):
        ordered = [gates.MAPPING[p.rsplit("/", 1)[1]] for p in gates.files()]
        positions = [gates.GATE_ORDER.index(g) for g in ordered]
        assert positions == sorted(positions)

    def test_request_order_does_not_change_output_order(self):
        assert gates.files("WORKFLOW", "CORE") == gates.files("CORE", "WORKFLOW")

    def test_a_repeated_gate_is_not_emitted_twice(self):
        assert gates.files("CORE", "CORE") == gates.files("CORE")

    def test_files_within_a_gate_are_sorted(self):
        names = [p.rsplit("/", 1)[1] for p in gates.files("CONTRACT")]
        assert names == sorted(names)

    def test_paths_are_repo_relative_posix(self):
        for path in gates.files():
            assert path.startswith("tests/e3/")
            assert "\\" not in path

    def test_no_gate_argument_means_every_gate(self):
        assert gates.files() == gates.files(*gates.GATE_ORDER)


class TestAffectedGateSelection:
    def test_a_mapped_test_file_selects_its_own_gate(self):
        assert gates.gates_for_changed(["tests/e3/test_profile_v1_contract.py"]) == ("CONTRACT",)

    def test_several_files_select_the_union_in_declaration_order(self):
        chosen = gates.gates_for_changed([
            "tests/e3/test_window_handoff_v1_contract.py",
            "tests/e3/test_validity.py",
        ])
        assert chosen == ("CORE", "WORKFLOW")

    def test_windows_separators_resolve_the_same(self):
        assert gates.gates_for_changed([r"tests\e3\test_parsers.py"]) == ("RUNTIME",)

    def test_a_production_change_fails_closed_to_all_six(self):
        assert gates.gates_for_changed(
            ["Gepetto/E3/llmac/contracts/profile_v1.py"]
        ) == gates.GATE_ORDER

    def test_an_unmapped_test_path_fails_closed_to_all_six(self):
        assert gates.gates_for_changed(["tests/e3/test_invented.py"]) == gates.GATE_ORDER

    def test_a_support_module_fails_closed_to_all_six(self):
        """A support module can feed any gate, so it cannot narrow the selection."""
        assert gates.gates_for_changed(
            ["tests/e3/profile_v1_test_support.py"]
        ) == gates.GATE_ORDER

    def test_a_fixture_file_fails_closed_to_all_six(self):
        assert gates.gates_for_changed(
            ["tests/e3/fixtures/prp_init_logs/vllm-26.06-marlin.log"]
        ) == gates.GATE_ORDER

    def test_a_path_outside_llmac_selects_nothing(self):
        assert gates.gates_for_changed(["Gepetto/M2/service.py", "workspace/master.md"]) == ()

    def test_an_empty_change_list_selects_nothing(self):
        assert gates.gates_for_changed([]) == ()

    def test_a_mixed_list_still_fails_closed(self):
        assert gates.gates_for_changed([
            "tests/e3/test_validity.py",
            "Gepetto/E3/llmac/identity.py",
        ]) == gates.GATE_ORDER


class TestNoCollectedModuleImportsAnother:
    """The correction R2 was asked to make, kept enforced rather than done once."""

    @staticmethod
    def _relative_imports(path):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level and node.module:
                found.add(node.module.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                if node.module.startswith("tests.e3."):
                    found.add(node.module.split(".")[2])
        return found

    @pytest.mark.parametrize("name", gates.collected_files())
    def test_a_collected_module_imports_no_collected_module(self, name):
        offenders = sorted(
            m for m in self._relative_imports(TEST_DIR / name) if m.startswith("test_")
        )
        assert not offenders, f"{name} imports collected module(s): {', '.join(offenders)}"

    @pytest.mark.parametrize(
        "name",
        sorted(p.name for p in TEST_DIR.glob("*.py") if not p.name.startswith("test_")),
    )
    def test_a_support_module_imports_no_collected_module(self, name):
        offenders = sorted(
            m for m in self._relative_imports(TEST_DIR / name) if m.startswith("test_")
        )
        assert not offenders, f"{name} imports collected module(s): {', '.join(offenders)}"

    def test_the_mapping_module_imports_nothing_from_the_package(self):
        assert self._relative_imports(TEST_DIR / "gates.py") == set()


class TestTheCommandSurfaceUsesThisMapping:
    RUNNER = pathlib.Path(gates.REPO_ROOT) / "tools" / "e3-gates.ps1"

    def test_the_runner_exists(self):
        assert self.RUNNER.is_file()

    def test_the_runner_holds_no_mapping_of_its_own(self):
        text = self.RUNNER.read_text(encoding="utf-8")
        for name in gates.MAPPING:
            assert name not in text, f"{name} is hard-coded in the runner"

    def test_the_runner_calls_the_mapping_module(self):
        text = self.RUNNER.read_text(encoding="utf-8")
        assert "tests\\e3\\gates.py" in text or "tests/e3/gates.py" in text

    def test_the_runner_defaults_to_an_executor_basetemp(self):
        """The elevated basetemp is never the default; it must be passed deliberately."""
        text = self.RUNNER.read_text(encoding="utf-8")
        assert "[string] $BaseTemp = 'D:\\Temp\\pytest-scoped'" in text
        assert "$BaseTemp = 'D:\\Temp\\pytest-gepetto'" not in text

    def test_the_runner_validates_its_gate_argument(self):
        text = self.RUNNER.read_text(encoding="utf-8")
        for gate in gates.GATE_ORDER:
            assert f"'{gate}'" in text
