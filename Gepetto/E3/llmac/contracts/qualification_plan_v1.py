# ---
# Header_Standard: "V1.4"
# Title: "Qualification Plan V1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.QualificationPlanV1"
# FilePath: "Gepetto/E3/llmac/contracts/qualification_plan_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The Visit-A qualification plan: its two version axes, the applicability rule it binds, and
#   an ordered task list whose every entry names a task, an evaluator and a result schema by
#   catalog binding and places itself on exactly one layer, partition, pack and sampling regime.
# Version: "0.2.0"
# DocID: "e3-llmac-qualification-plan-v1-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Shape only. A binding is checked as a reference and never resolved, so this module cannot
say whether an entry exists, is authorized, or still hashes to the digest named -- those are
the ledger's three refusals and a schema answering them would be a second answer.

The plan carries no identity: once authored it is a catalog entry, whose body and frozen
digests already say which plan this is, so a plan id here would be free to disagree with them.

`tasks` is the ordered authorized task universe, and `applicability_rule_binding_ref` binds the
one authorized rule that says which of them a concrete subject actually owes. The plan binds
that rule and restates nothing from it: no member identity, no condition, no mode, no resolved
outcome. A copy here could disagree with the rule it copied, and the rule is what a run was
judged against.

Resolution is the consumer's, not this module's. AP-6a resolves the bound rule before any run
exists and derives the effective order as a stable subsequence of the plan order -- keeping what
the rule requires, omitting what it resolves out, refusing what it cannot resolve. An omission
is an absence: no run, no result, and never a SKIP standing in for one.

`plan_schema_version` stays 1. No plan has been authored and no consumer reads one, so this is a
correction to a shape nothing has used yet rather than a migration of a shape in service.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.identity import CanonicalizationError, canonical_bytes

PLAN_SCHEMA_VERSION = 1

# Visit B stays outside the pilot contract until Pilot 1 and the corrected
# same-combination rerun provide evidence for its content and authorization.
VISIT_A = "VISIT_A"
PLAN_VISITS = (VISIT_A,)

# Declared independently of the manifest's copy and held equal to it by test: a plan that
# read its layer vocabulary off the runner would invert the direction it exists to constrain.
PLAN_LAYERS = ("L0", "L1", "L2", "L3", "L4", "L5")

# The frozen five, spelled as the measurement contract spells them, spaces included.
PARTITIONS = (
    "Boot",
    "Calibration",
    "Evaluation",
    "Holdout",
    "Regression Sentinels",
)

BINDING_SCHEME = "catalog"

PLAN_FIELDS = (
    "plan_schema_version",
    "qualification_plan_version",
    "assessment_contract_version",
    "visit",
    "applicability_rule_binding_ref",
    "tasks",
)

# Plan-level because applicability is a property of the set, not of a task read alone: a task
# cannot say whether it applies without the rule, and the rule is one entry for the whole plan.
PLAN_BINDING_FIELDS = ("applicability_rule_binding_ref",)

TASK_BINDING_FIELDS = (
    "task_binding_ref",
    "evaluator_binding_ref",
    "result_schema_binding_ref",
)

TASK_FIELDS = TASK_BINDING_FIELDS + (
    "layer",
    "partition",
    "capability_pack",
    "sampling_regime",
)

# Named for a pointed error; the exact field set would reject them anyway. Each is either a
# name this plan deliberately does not carry, or state another owner derives. The applicability
# names are here because the bound rule owns every one of them, and the effective ones because
# they are the consumer's derivation over a resolution this plan has not performed.
FORBIDDEN_PLAN_FIELDS = (
    "applicability",
    "applicability_conditions",
    "applicability_modes",
    "applicability_resolution",
    "applicability_rule",
    "body_digest",
    "campaign_id",
    "campaign_ids",
    "catalog_version",
    "completeness",
    "completeness_rule",
    "conditional_tasks",
    "effective_tasks",
    "frozen_digest",
    "mandatory_tasks",
    "members",
    "plan_id",
    "qualification_evidence_complete",
    "qualification_id",
    "qualification_layer",
    "qualification_status",
    "record_digest",
    "required_campaign_set",
    "required_campaigns",
    "resolved_tasks",
    "skipped_tasks",
    "survivor_tasks",
    "visit_b",
    "visit_b_tasks",
)

FORBIDDEN_TASK_FIELDS = (
    # A task cannot carry its own applicability: the bound rule states it once for the set, and
    # a per-task copy could disagree with the rule the run was judged against. `skip` and
    # `skipped` are named outright because an omitted conditional is an absence, not a verdict.
    "applicability",
    "applicability_mode",
    # One undifferentiated binding is what the handoff carries; a plan needs three, so a task
    # that names one has not said which of the three it means.
    "catalog_binding_ref",
    "condition",
    "conditional",
    "mandatory",
    "qualification_layer",
    "skip",
    "skipped",
    "task_id",
    "visit",
)

_LABEL = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_HEX64 = r"[0-9a-f]{64}"

# The binding grammar declared independently of the ledger's, and proven interoperable with
# `ledger.catalog.binding_ref` by test. Slash-separated, closed: no traversal, no whitespace.
BINDING_RE = re.compile(rf"\A{BINDING_SCHEME}:{_LABEL}/{_LABEL}/{_HEX64}\Z")

# `@` is admitted here and nowhere else in this module: it is the estate's version separator.
_VERSION_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+@-]*\Z")
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")


class QualificationPlanError(ValueError):
    """A qualification plan or one of its task blocks was refused."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise QualificationPlanError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    missing = sorted(set(fields) - set(block))
    unknown = sorted(set(block) - set(fields))
    _require(not missing, f"{label} is missing {', '.join(missing)}")
    _require(not unknown, f"{label} carries unknown field(s) {', '.join(unknown)}")


def _reject_forbidden(block: dict, forbidden: tuple, label: str, because: str) -> None:
    present = sorted(set(forbidden) & set(block))
    _require(not present, f"{label} must not carry {', '.join(present)}: {because}")


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_pattern(value: object, pattern: re.Pattern, label: str, shape: str) -> str:
    _require(isinstance(value, str), f"{label} must be a string, got {type(value).__name__}")
    _require(pattern.fullmatch(value), f"{label} must be {shape}, got {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def canonical(value: object, label: str) -> bytes:
    try:
        return canonical_bytes(value)
    except CanonicalizationError as exc:
        raise QualificationPlanError(f"{label} is not canonicalizable: {exc}") from exc


def validate_binding_ref(value: object, label: str) -> str:
    """A reference, never a lookup: the shape that survives to the resolver, nothing more."""
    return _require_pattern(
        value,
        BINDING_RE,
        label,
        f"'{BINDING_SCHEME}:<entry_id>/<version>/<64-hex frozen digest>'",
    )


def validate_version(value: object, label: str) -> str:
    return _require_pattern(value, _VERSION_RE, label, "a version token")


def validate_task(value: object, label: str = "task") -> dict:
    """One task's whole placement: what it runs, what judges it, and where the result lands."""
    block = _require_mapping(value, label)
    _reject_forbidden(
        block, FORBIDDEN_TASK_FIELDS, label,
        "a task names its three bindings and its own placement, and nothing else",
    )
    _require_exact_fields(block, TASK_FIELDS, label)
    for name in TASK_BINDING_FIELDS:
        validate_binding_ref(block[name], f"{label}.{name}")
    _require_choice(block["layer"], PLAN_LAYERS, f"{label}.layer")
    _require_choice(block["partition"], PARTITIONS, f"{label}.partition")
    for name in ("capability_pack", "sampling_regime"):
        _require_pattern(block[name], _TOKEN_RE, f"{label}.{name}", "a non-empty token")
    return block


def validate_tasks(value: object, label: str = "tasks") -> list:
    """Order is the plan's, so nothing is sorted; two identical blocks are one task said twice."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    _require(value, f"{label} must name at least one task")  # type: ignore[arg-type]
    seen: dict[bytes, int] = {}
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        task = validate_task(entry, f"{label}[{index}]")
        key = canonical(task, f"{label}[{index}]")
        first = seen.get(key)
        _require(
            first is None,
            f"{label}[{index}] is byte-identical to {label}[{first}]; a repeated trial is a "
            f"run-spec trial_index, never a second entry in the plan",
        )
        seen[key] = index
    return list(value)  # type: ignore[arg-type]


def validate_plan(value: object, label: str = "qualification plan") -> dict:
    """Every field of the plan and of every task. Returns the supplied mapping unchanged."""
    block = _require_mapping(value, label)
    _reject_forbidden(
        block, FORBIDDEN_PLAN_FIELDS, label,
        "the plan states what must be measured; identity, campaign coverage, applicability "
        "semantics and derived qualification state each belong to another owner",
    )
    _require_exact_fields(block, PLAN_FIELDS, label)
    version = block["plan_schema_version"]
    _require(
        isinstance(version, int)
        and not isinstance(version, bool)
        and version == PLAN_SCHEMA_VERSION,
        f"{label}.plan_schema_version must be {PLAN_SCHEMA_VERSION}, got {version!r}",
    )
    validate_version(block["qualification_plan_version"], f"{label}.qualification_plan_version")
    validate_version(block["assessment_contract_version"], f"{label}.assessment_contract_version")
    _require_choice(block["visit"], PLAN_VISITS, f"{label}.visit")
    validate_binding_ref(
        block["applicability_rule_binding_ref"], f"{label}.applicability_rule_binding_ref"
    )
    validate_tasks(block["tasks"], f"{label}.tasks")
    canonical(block, label)
    return block
