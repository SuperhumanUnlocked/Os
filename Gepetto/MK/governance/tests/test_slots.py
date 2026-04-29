# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Slot Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_slots.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for MK governance slot constants. Originally scoped to A-1
#   in Concept §10; moved to A-2 via Concept v0.5.1 correction (A-1
#   delivered compilable stubs; tests ship with the test-heavy persistence
#   AP). Verifies the 7-slot universe, is_valid_slot() membership, and
#   rejection of legacy client IDs.
# DocID: "bca6510a060000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Slots"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.MK.governance.slots`` (BL-046 Slice 1 A-2)."""

from Gepetto.MK.governance.slots import (
    ALL_SLOTS,
    EXTERNAL_SLOTS,
    INTERNAL_SLOTS,
    is_valid_slot,
)


class TestSlotConstants:
    """The 7-slot universe: structure and content."""

    def test_external_slots_exact_content(self):
        assert EXTERNAL_SLOTS == ("external_1", "external_2", "external_3")

    def test_internal_slots_exact_content(self):
        assert INTERNAL_SLOTS == (
            "internal_0",
            "internal_1",
            "internal_2",
            "internal_3",
        )

    def test_all_slots_is_frozenset(self):
        assert isinstance(ALL_SLOTS, frozenset)

    def test_all_slots_size_seven(self):
        assert len(ALL_SLOTS) == 7

    def test_all_slots_is_union_of_external_and_internal(self):
        assert ALL_SLOTS == frozenset(EXTERNAL_SLOTS) | frozenset(INTERNAL_SLOTS)

    def test_external_and_internal_are_disjoint(self):
        """No slot appears in both external and internal tuples."""
        assert frozenset(EXTERNAL_SLOTS).isdisjoint(frozenset(INTERNAL_SLOTS))


class TestIsValidSlot:
    """Membership test — accepts the 7 slots, rejects everything else."""

    def test_accepts_all_external_slots(self):
        for slot in EXTERNAL_SLOTS:
            assert is_valid_slot(slot), f"{slot!r} should be valid"

    def test_accepts_all_internal_slots(self):
        for slot in INTERNAL_SLOTS:
            assert is_valid_slot(slot), f"{slot!r} should be valid"

    def test_rejects_legacy_client_ids(self):
        """The legacy names replaced by Slice 1 must not validate."""
        legacy = ("claude_desktop", "chatgpt_desktop", "spark_llm", "gepetto_ui")
        for name in legacy:
            assert not is_valid_slot(name), f"{name!r} must not be valid"

    def test_rejects_empty_string(self):
        assert not is_valid_slot("")

    def test_rejects_out_of_range_indices(self):
        """Indices outside the defined range are not valid."""
        for bogus in ("external_0", "external_4", "internal_4", "internal_-1"):
            assert not is_valid_slot(bogus), f"{bogus!r} must not be valid"

    def test_rejects_case_variants(self):
        """Slot IDs are lowercase; case variants are not valid."""
        for variant in ("External_1", "EXTERNAL_1", "Internal_0", "INTERNAL_0"):
            assert not is_valid_slot(variant), f"{variant!r} must not be valid"

    def test_rejects_whitespace_padding(self):
        """Leading/trailing whitespace is not tolerated."""
        assert not is_valid_slot(" external_1")
        assert not is_valid_slot("external_1 ")
        assert not is_valid_slot("\texternal_1")
