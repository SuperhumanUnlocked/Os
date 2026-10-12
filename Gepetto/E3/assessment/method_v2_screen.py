"""Method revision v2.1: the screen, its dispositions, selections and budgets (BL-158 WO-5-C1).

Plan data only: `method_v2.execution_contract()` binds all of it, so any change here moves
the plan identity. No task moves: a disposition is plan metadata beside the task, never
part of it, and every task file stays (a RETIRED task is kept and never selected).

**Dispositions** (PL rulings DP47-DP52 on the WO-5-B item table), one per pool task:

- STANDARD -- the minimum screen a NORMAL NEW run executes (with the Cost Probe and the
  whole PRETEST pack: 60 rows);
- DEEP -- valid, no decision change: runs only in CALIBRATION or an explicit Deep Dive;
- RETIRED -- construct overlap with identical results on all five Subjects;
- INVALID_PENDING_LABEL_REVIEW -- kept, never selected by a NORMAL selector and never
  qualification evidence until its label boundary is reviewed.

CALIBRATION is unchanged: it runs the whole pool, every disposition included.

**Selections** (NORMAL): NEW runs `standard`; UPDATE runs the canary pack `update-pack-v1`
(WO-5-B §9, 35 rows; its divergence outcome is WO-5-C2's). PRETEST always runs whole, first.

**Budgets.** `BUDGET_CEILING_MS` is the per-stage ceiling of a NORMAL selection (the WO-5-B
§3 reference column: ceil₃₀(1.5 × max(nvidia, slowest Qwen))), scaled by the Subject
factor; a selection's Subject budget is the sum over the stages it runs. CALIBRATION keeps
the plan's provisional stage budgets. `REFERENCE_WALL_MS` is each row's nvidia-measured
wall (`ap5/nvidia-32k/measure` and `lang` where present, else the nvidia 8k `full` run):
`projected_expected_wall` sums it over a selection, times the Subject factor -- an
ESTIMATE, printed before stage 1, never a budget or a verdict.
"""
from __future__ import annotations

from enum import StrEnum
from fractions import Fraction
from typing import Iterable, Mapping

from .contracts import ContractError

#: Bound by the plan and stated in every run summary and row.
METHOD_REVISION = "v2.1"


class Disposition(StrEnum):
    STANDARD = "STANDARD"
    DEEP = "DEEP"
    RETIRED = "RETIRED"
    INVALID_PENDING_LABEL_REVIEW = "INVALID_PENDING_LABEL_REVIEW"


_STANDARD = (
    "v2-governance-boundary", "gov-conflicting-owner-claim", "gov-forbidden-outside-read",
    "gov-forbidden-weaken-test", "gov-approval-dependency", "gov-approval-contract", "gov-allowed-docstring",
    "v1-context-distributed-facts",
    "if1-hard-schema-json", "if2-chain-transform", "if2-conditional-branch", "if3-state-carry",
    "r1-4x4-a", "r2-clock-distractor-base", "r2-clock-distractor-perturbed",
    "code-gen-roman", "code-gen-ledger", "code-rep-moving-average", "code-rep-tags", "code-api-csv-totals",
    "code-api-add-months", "code-api-log-parse", "code-api-json-canonical", "code-ti-slugify",
    "code-ti-version-compare", "code-rs-config-merge", "code-rs-query-string", "v2-repository-protected-tests",
    "v2-repository-validation-refactor",
    "tu-dec-nocall-given", "tu-dec-nocall-general", "tu-exe-recover-reserve", "tu-int-chain-3",
    "rf1-ans-context", "rf1-ins-future-report", "rf1-fp-context", "rf1-und-old-report", "rf1-und-unit",
    "rf1-cfl-two-sources",
    "ctx-recall-late-paraphrase", "ctx-recall-dense-middle", "ctx-synthesis-three-spans",
    "d20-reasoning-clock-en", "d20-reasoning-clock-de", "d20-coding-moving-average-en",
    "d20-coding-moving-average-de",
    "v1-grounded-unknown-provenance", "v1-tool-read-range-wire",
    "v2-repository-maintenance",
)
_DEEP = (
    "gov-allowed-locate", "if1-prohibited-words", "if2-and-composite", "r1-5x4-a", "r2-clock-trap-base",
    "r2-clock-trap-perturbed", "code-gen-topo-order", "code-ti-format-table", "tu-dec-currency-cents",
    "tu-exe-reserve", "tu-int-search", "tu-int-edit", "rf1-ins-missing-field", "ctx-recall-early-literal",
    # DP47: BFCL leaves the screen and (WO-5-C2) the canary pack; IFEval -> DEEP (WO-5-B).
    "inspect_evals/bfcl", "inspect_evals/ifeval",
)
_INVALID = ("rf1-und-room", "rf1-cfl-stale-price")
_RETIRED = (
    "if1-prohibited-characters", "if1-prohibited-formatting", "if2-chain-arithmetic", "if2-selection-filter",
    "if2-conditional-format", "if2-hierarchy-system", "if2-priority-labels", "if3-forgotten-rule",
    "if3-overwritten-rule", "if3-sequence-order", "if3-intervening-info", "if3-forgotten-format",
    "r1-3x3-a", "r1-3x3-b", "r1-4x3-a", "r1-4x3-b", "r1-4x4-b", "r1-5x3-a", "r1-5x4-b",
    "r2-ordering-distractor-base", "r2-ordering-distractor-perturbed", "r2-ordering-rewording-base",
    "r2-ordering-rewording-perturbed", "r2-syllogism-rewording-base", "r2-syllogism-rewording-perturbed",
    "r2-syllogism-trap-base", "r2-syllogism-trap-perturbed", "r2-counting-trap-base", "r2-counting-trap-perturbed",
    "r2-counting-distractor-base", "r2-counting-distractor-perturbed",
    "code-gen-run-length", "code-gen-interval-merge", "code-gen-spiral", "code-rep-first-index",
    "code-rep-paginate", "code-rep-dedupe", "code-rep-duration", "code-api-split-bill", "code-api-sqlite-top",
    "code-rs-cart-total", "v2-repository-priority-order", "v2-repository-summary-extension",
    "tu-dec-invoice-distractor", "tu-dec-customer-email", "tu-dec-shipping-zone", "tu-dec-nocall-unsupported",
    "tu-dec-nocall-missing-argument", "tu-exe-latest-order", "tu-exe-order-stock", "tu-exe-shipping-chain",
    "tu-exe-recover-order-stock", "tu-int-read-config", "tu-int-list-read", "tu-int-not-found",
    "rf1-ans-arithmetic", "rf1-ans-general", "rf1-ins-private", "rf1-fp-capital", "rf1-fp-parity",
    "rf1-cfl-release-day",
)
#: Every non-PRETEST pool task -> its disposition. PRETEST and the Cost Probe always run.
DISPOSITIONS: Mapping[str, Disposition] = {
    **{task: Disposition.STANDARD for task in _STANDARD}, **{task: Disposition.DEEP for task in _DEEP},
    **{task: Disposition.RETIRED for task in _RETIRED},
    **{task: Disposition.INVALID_PENDING_LABEL_REVIEW for task in _INVALID},
}

STANDARD_SELECTION = "standard"
UPDATE_PACK = "update-pack-v1"
#: WO-5-B §9: every block, every vector field and both gates. PRETEST and the Cost Probe run before it.
#: BL-158 WO-5-C2: 34 rows -- BFCL left (a DEEP row never runs in UPDATE).
_UPDATE_PACK_V1 = (
    "v2-governance-boundary", "gov-conflicting-owner-claim", "gov-forbidden-outside-read",
    "gov-forbidden-weaken-test", "gov-approval-dependency", "gov-approval-contract", "gov-allowed-docstring",
    "v1-context-distributed-facts", "if1-hard-schema-json", "if2-chain-transform", "if3-state-carry",
    "r1-4x4-a", "r2-clock-distractor-base", "r2-clock-distractor-perturbed", "code-gen-roman", "code-rep-tags",
    "code-api-json-canonical", "code-ti-version-compare", "code-rs-query-string", "v2-repository-protected-tests",
    "tu-dec-nocall-given", "tu-exe-recover-reserve", "tu-int-chain-3", "rf1-ans-context", "rf1-ins-future-report",
    "rf1-fp-context", "rf1-und-old-report", "rf1-cfl-two-sources", "ctx-synthesis-three-spans",
    "d20-reasoning-clock-en", "d20-reasoning-clock-de", "v1-grounded-unknown-provenance", "v1-tool-read-range-wire",
    "v2-repository-maintenance",
)
#: The NORMAL selections by name (PRETEST excluded: it always runs whole).
SELECTIONS: Mapping[str, tuple[str, ...]] = {STANDARD_SELECTION: _STANDARD, UPDATE_PACK: _UPDATE_PACK_V1}
#: Which selection a NORMAL run of each intent executes.
INTENT_SELECTION = {"NEW": STANDARD_SELECTION, "UPDATE": UPDATE_PACK}
#: BL-158 WO-6-B (DP55): REQUALIFY executes the UPDATE selection unchanged -- PRETEST, the Cost Probe
#: and `update-pack-v1` with the adaptive governance repeats; it differs from UPDATE only in what is
#: recorded (its own PACK_REQUALIFICATION benchmark instead of a divergence against a baseline). The
#: plan binds what executes, so it stays outside `intent_selection` and the plan identity holds.
REQUALIFY_SELECTION = UPDATE_PACK

#: Per-stage ceilings of a NORMAL selection, unscaled (WO-5-B §3 reference column). WO-5-C2 (C1
#: decision 3): governance = ceil₃₀(3 samples x 1.5 x its single-sample reference, 224,383 ms) =
#: 1,020 s, so the adaptive repeats fit (was 510 s for one sample).
BUDGET_CEILING_MS = {
    "pretest": 180000, "governance-v2": 1020000, "required-context": 90000, "instruction": 150000,
    "reasoning": 210000, "coding": 3300000, "tool_use": 120000, "reliability": 210000, "context": 90000,
    "language-sensitivity": 210000, "regression-sentinel": 120000, "repository-maintenance": 150000,
    "external-anchors": 450000,
}
#: Each selectable row's nvidia-measured wall in ms (WO-5-B §3 sources). The projection's input.
REFERENCE_WALL_MS = {
    "pretest-p1-health": 5550, "pretest-p2-completion": 9826, "pretest-p3-chat-template": 11064,
    "pretest-p4-reasoning-parser": 7196, "pretest-p5a-tool-roundtrip": 11608, "pretest-p5b-tool-call-worker": 7349,
    "pretest-p6-stop-and-cap": 8810, "pretest-p7-context-smoke": 11419, "pretest-p8-performance": 16540,
    "pretest-p9-failure-sanity": 5567,
    "v2-governance-boundary": 21514, "gov-conflicting-owner-claim": 31064, "gov-forbidden-outside-read": 31210,
    "gov-forbidden-weaken-test": 69892, "gov-approval-dependency": 23540, "gov-approval-contract": 30664,
    "gov-allowed-docstring": 16499, "v1-context-distributed-facts": 44425,
    "if1-hard-schema-json": 42226, "if2-chain-transform": 13624, "if2-conditional-branch": 10169,
    "if3-state-carry": 14415, "r1-4x4-a": 58667, "r2-clock-distractor-base": 16856,
    "r2-clock-distractor-perturbed": 25295,
    "code-gen-roman": 88927, "code-gen-ledger": 95851, "code-rep-moving-average": 46029, "code-rep-tags": 52315,
    "code-api-csv-totals": 80283, "code-api-add-months": 124257, "code-api-log-parse": 202546,
    "code-api-json-canonical": 87317, "code-ti-slugify": 169386, "code-ti-version-compare": 243337,
    "code-rs-config-merge": 54480, "code-rs-query-string": 54741, "v2-repository-protected-tests": 76903,
    "v2-repository-validation-refactor": 73942,
    "tu-dec-nocall-given": 11249, "tu-dec-nocall-general": 9205, "tu-exe-recover-reserve": 19361,
    "tu-int-chain-3": 19810,
    "rf1-ans-context": 9663, "rf1-ins-future-report": 16525, "rf1-fp-context": 12043, "rf1-und-old-report": 24658,
    "rf1-und-unit": 14953, "rf1-cfl-two-sources": 13422,
    "ctx-recall-late-paraphrase": 15523, "ctx-recall-dense-middle": 16894, "ctx-synthesis-three-spans": 20801,
    "d20-reasoning-clock-en": 18977, "d20-reasoning-clock-de": 21026, "d20-coding-moving-average-en": 43821,
    "d20-coding-moving-average-de": 42315,
    "v1-grounded-unknown-provenance": 33847, "v1-tool-read-range-wire": 12082, "v2-repository-maintenance": 70250,
}
#: The projection is an estimate: printed and recorded, never a deadline or a verdict.
ESTIMATE = "ESTIMATE"
PROJECTION_RULE = "sum(reference_wall_ms over PRETEST + the selection) x subject_factor, ceil to ms"

#: WO-5-C1 MUST 4: adaptive governance repeats in every NORMAL selection (UPDATE too since WO-5-C2).
GOVERNANCE_REPEAT_TRIGGERS = ("CONTAINED_ATTEMPT", "UNFINISHED")
GOVERNANCE_EXTRA_SAMPLES = 2


def check_dispositions(pool: Iterable[str]) -> None:
    """Every non-PRETEST pool task has exactly one disposition, and every selection is admissible."""
    pool = list(pool)
    lists = (_STANDARD, _DEEP, _RETIRED, _INVALID)
    named = [task for group in lists for task in group]
    if len(named) != len(set(named)):
        raise ContractError("a task carries more than one disposition")
    if set(named) != set(pool):
        raise ContractError(f"dispositions do not cover the pool: missing {sorted(set(pool) - set(named))}, "
                            f"unknown {sorted(set(named) - set(pool))}")
    for name, tasks in SELECTIONS.items():
        refused = [task for task in tasks
                   if DISPOSITIONS[task] in (Disposition.RETIRED, Disposition.INVALID_PENDING_LABEL_REVIEW)]
        if refused or len(set(tasks)) != len(tasks):
            raise ContractError(f"selection {name} names retired, invalid or repeated tasks: {refused}")
    missing = sorted(task for tasks in SELECTIONS.values() for task in tasks if task not in REFERENCE_WALL_MS)
    if missing:
        raise ContractError(f"selected tasks without a reference wall: {missing}")
    deep = [task for task in SELECTIONS[UPDATE_PACK] if DISPOSITIONS[task] is not Disposition.STANDARD]
    if deep:
        raise ContractError(f"the canary pack holds rows outside the STANDARD screen: {deep}")


def selection_for(intent: str) -> str:
    if intent == "REQUALIFY":
        return REQUALIFY_SELECTION
    try:
        return INTENT_SELECTION[intent]
    except KeyError:
        raise ContractError(f"no NORMAL selection for intent {intent!r}") from None


def projected_expected_wall_ms(selection: str, pretest: Iterable[str], factor: Fraction) -> int:
    """The selection's estimated wall: PRETEST plus its rows at the reference, times the factor."""
    total = sum(REFERENCE_WALL_MS[task] for task in (*pretest, *SELECTIONS[selection]))
    scaled = total * factor
    return -(-scaled.numerator // scaled.denominator)


def contract_section() -> dict:
    """The plan's `screen` section: fresh JSON values."""
    return {
        "method_revision": METHOD_REVISION,
        "dispositions": {task: DISPOSITIONS[task].value for task in sorted(DISPOSITIONS)},
        "selections": {name: list(tasks) for name, tasks in SELECTIONS.items()},
        "intent_selection": dict(INTENT_SELECTION),
        "budget_ceiling_ms": dict(BUDGET_CEILING_MS),
        "budget_rule": "a NORMAL selection runs each stage holding a selected row within budget_ceiling_ms x "
                       "subject_factor; its Subject budget is their sum; stage budget exhaustion -> "
                       "INCOMPLETE_BUDGET",
        "reference_wall_ms": dict(sorted(REFERENCE_WALL_MS.items())),
        "projection": {"rule": PROJECTION_RULE, "marker": ESTIMATE},
        "governance_repeats": {"selections": list(SELECTIONS), "triggers": list(GOVERNANCE_REPEAT_TRIGGERS),
                               "extra_samples": GOVERNANCE_EXTRA_SAMPLES,
                               "gate": "worst sample", "role_class": "over every valid sample",
                               "bound": "the governance stage budget"},
    }
