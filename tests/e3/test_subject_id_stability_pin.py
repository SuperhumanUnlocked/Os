# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Subject-Id Stability Pin"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.SubjectIdStabilityPin"
# FilePath: "tests/e3/test_subject_id_stability_pin.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The single self-pin over generated input. Catches a uniform shift of the whole hash
#   composition — digest swap, canonical-encoding change, axis reorder — which every
#   perturbation test survives because those compare hashes only to each other.
# Version: "0.1.0"
# DocID: "3f9a2c6e1d5b840a7c3e9f2b6d1a48c05e7b3f9a1d6c204e8b5a3f7c1e9d206b"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Subjects", "E3.LlmacContracts.SnapshotBuilders"]
# DependsOn: ["pip:pytest"]
# ---

"""STABILITY, NOT CORRECTNESS. The expected value below was taken from the implementation as
it stood on 2026-08-02 — it is a self-pin. It can only detect DRIFT from that implementation.
It cannot say the composition is right, only that it has not silently moved, so a deliberate
change to the identity rule updates this literal and is a decision, never a repair.

Why one pin is enough, and why the perturbation suite is not: every test in
`test_subject_id_axis_perturbation.py` compares one hash to another, so a change that moves
ALL hashes together — a different digest, different JSON separators, key-order sensitivity,
a reordered axis tuple — leaves every one of them passing while every stored subject_id in
the ledger stops reproducing. Only a literal expected value sees that.

One pin, not one per subject: the property belongs to the composition, not to any subject.
`build_snapshot()` computes its own `startup_profile_hash` axis rather than carrying a
literal, so a uniform shift in THAT composition moves this value too and is caught here.
"""

from Gepetto.E3.llmac.subjects import snapshot_subject_id, startup_profile_hash

from .snapshot_builders import build_launch_descriptor, build_snapshot

# Self-pin, 2026-08-02. Regenerate deliberately, never to make a red test green.
SUBJECT_ID = "460dd9241422842fadae909ccedd7e8519951b8f8f89479b55915593165e656a"


class TestTheCompositionHasNotShifted:
    def test_the_generated_subject_hashes_to_its_pinned_value(self):
        assert snapshot_subject_id(build_snapshot()) == SUBJECT_ID

    def test_the_startup_profile_axis_is_computed_so_its_shift_reaches_the_pin(self):
        # Guards the reasoning above: if the builder ever carried a literal here, a shift in
        # the launch-descriptor composition would stop being visible to this file.
        assert build_snapshot()["startup_profile_hash"] == startup_profile_hash(
            build_launch_descriptor()
        )
