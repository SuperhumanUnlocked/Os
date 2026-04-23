# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Slot Constants"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Slots"
# FilePath: "Gepetto/MK/governance/slots.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Fixed 7-slot universe (external_1..3, internal_0..3) for MK client
#   identifiers. Python-enforced membership (SQLite cannot ALTER CHECK
#   constraints, Concept §3.4). Leaf module — no internal dependencies.
# DocID: "bca6510a010000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Slot constants for the MK governance client universe (BL-046 Slice 1).

The slot universe is a schema-level invariant per Charter v0.7 §3.3. Adding
or renaming slots requires a migration, not a runtime change. Real-world
names live in the mutable ``display_name`` DB field; the slot IDs below are
the only permitted hardcodes in service-layer code (KR-13).
"""

EXTERNAL_SLOTS: tuple[str, ...] = ("external_1", "external_2", "external_3")
INTERNAL_SLOTS: tuple[str, ...] = ("internal_0", "internal_1", "internal_2", "internal_3")
ALL_SLOTS: frozenset[str] = frozenset(EXTERNAL_SLOTS + INTERNAL_SLOTS)


def is_valid_slot(client_id: str) -> bool:
    """Return True if ``client_id`` is a member of the 7-slot universe."""
    return client_id in ALL_SLOTS
