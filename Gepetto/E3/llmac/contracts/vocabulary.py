# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Shared Contract Vocabulary"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.Vocabulary"
# FilePath: "Gepetto/E3/llmac/contracts/vocabulary.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Closed semantic tokens more than one schema must spell identically: platform class,
#   source class, provenance kind, evidence tier and confidence. Values are unchanged
#   from harvest schema v1, which now re-exports them.
# Version: "0.1.0"
# DocID: "f9a99e5c34635f798a6f0c75f1a4e0552b1ebc705c9704e36c8955d85374ff59"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Tokens, not a schema. They live outside every schema module so a newer contract never
imports an older one merely to learn what a platform or an evidence tier is. Nothing here
is versioned by a record: adding a value is a decision about the system, not about a file.
"""

from __future__ import annotations

# The machine CLASS, spelled as the device-agent `target_type` so the repo carries one
# spelling per machine. Not a device instance, not a governance slot.
PLATFORMS = ("dgx_spark", "proart_p16")

# The four mandatory classes. Deliberately NOT subjects.PROVENANCE_SOURCES: that tuple
# answers "where did this launch parameter's value come from", a different axis, and only
# `vendor_playbook` is common to both.
SOURCE_CLASSES = ("model_card", "vendor_playbook", "container_docs", "known_issues")

# Named `provenance_kind`, not `parameter_provenance`: subjects.py already owns that name
# for a {parameters, deliberately_unset} BLOCK over the same domain. Two modules
# disambiguate in code; a serialized record has no module. Never re-unify these.
PROVENANCE_DERIVED = "DERIVED_CONSTRAINT"
PROVENANCE_KINDS = (
    "GUIDANCE_FACT",
    PROVENANCE_DERIVED,
    "EMPIRICAL_OBSERVATION",
    "OPERATOR_OVERRIDE",
    "CONTRACT_DEFAULT",
)

# Framework I8's hierarchy verbatim, strongest first: official docs/releases >
# reproducible issues/PRs > independent evals > reproducible community reports > forums as
# leads only. Ordinal only — the position IS the rank, there is no numeric score.
EVIDENCE_TIERS = (
    "OFFICIAL_DOC",
    "REPRODUCIBLE_ISSUE",
    "INDEPENDENT_EVAL",
    "COMMUNITY_REPORT",
    "FORUM_LEAD",
)

# How strongly THIS claim applies to the bound candidate/runtime/platform — not how good
# the source is, which is `evidence_tier`. The two vary independently: an official model
# card stating TP=4 for a single-GPU platform is OFFICIAL_DOC + LOW, and one reproducible
# observation can be decisive for one image at REPRODUCIBLE_ISSUE + HIGH. This REFINES I8
# rather than diverging from it: I8 calls its hierarchy "confidence" and thereby merges two
# questions; the schema keeps them apart and answers each once.
CONFIDENCES = ("HIGH", "MEDIUM", "LOW")
