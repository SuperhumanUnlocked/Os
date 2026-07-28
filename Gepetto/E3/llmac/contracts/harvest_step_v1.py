# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Harvest Step v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.HarvestStepV1"
# FilePath: "Gepetto/E3/llmac/contracts/harvest_step_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Acquisition-step telemetry: the closed surface-to-search-stage mapping, sequence-free
#   step identity, rerun invariants, and the referenced-set validator that enforces plan
#   ordering and one linear append-only lineage per business ID.
# Version: "0.1.0"
# DocID: "02091ff346c80a619d6e82483d0b9e5b50e27b075182884d930dba1b7f3a8238"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""A step records one search. `sequence` is where it sat in a plan, so it is outside the
identity: the same search reached at a different point is still that search. What running it
produced — outcome, results, blocker, timing — moves the reading, never the identity.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import MappingProxyType

from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts.vocabulary import SOURCE_CLASSES
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)


class HarvestStepError(ValueError):
    pass


HARVEST_STEP_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
HARVEST_STEP_ID_FIELD = "harvest_step_id"
HARVEST_STEP_ID_RULE = "llmac-harvest-step-id@v1"

HARVEST_STEP_FIELDS = (
    "harvest_step_schema_version",
    HARVEST_STEP_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "sequence",
    "knowledge_domain",
    "acquisition_surface",
    "search_stage",
    "source_class",
    "targets_sought",
    "selector",
    "queries_or_argv",
    "outcome",
    "resulting_record_ids",
    "blocker",
    "started_at",
    "completed_at",
)

HARVEST_STEP_IDENTITY_FIELDS = (
    "knowledge_domain",
    "acquisition_surface",
    "source_class",
    "targets_sought",
    "selector",
    "queries_or_argv",
    "harvest_step_schema_version",
)

# What a rerun of one search must hold still; everything else is its result.
STEP_RERUN_INVARIANT_FIELDS = (
    HARVEST_STEP_ID_FIELD,
    "sequence",
    "search_stage",
) + HARVEST_STEP_IDENTITY_FIELDS

DOMAIN_INTERACTION = "RUNTIME_MODEL_INTERACTION"
KNOWLEDGE_DOMAINS = ("MODEL_ARTIFACT", "RUNTIME", DOMAIN_INTERACTION)

ACQUISITION_SURFACES = (
    "COMMUNITY_ARTIFACT_CARD",
    "COMMUNITY_ISSUE_OR_REPORT",
    "FORUM_OR_SOCIAL_LEAD",
    "GENERATED_RUNTIME_HELP",
    "IMAGE_EMBEDDED_DOC",
    "INDEPENDENT_EVALUATION",
    "LOCAL_OBSERVATION",
    "OFFICIAL_ARTIFACT_CARD",
    "OFFICIAL_ISSUE_OR_PR",
    "OFFICIAL_RELEASE_NOTE",
    "OFFICIAL_SOURCE_REPOSITORY",
    "OFFICIAL_WEB_DOCUMENTATION",
)

# Which ordered search stage each surface belongs to. Closed and total: the stage follows
# from where the agent looked, never from how good the source turned out to be.
SEARCH_STAGE_BY_SURFACE = MappingProxyType({
    "IMAGE_EMBEDDED_DOC": 0,
    "GENERATED_RUNTIME_HELP": 0,
    "LOCAL_OBSERVATION": 0,
    "OFFICIAL_SOURCE_REPOSITORY": 1,
    "OFFICIAL_ARTIFACT_CARD": 1,
    "OFFICIAL_WEB_DOCUMENTATION": 1,
    "OFFICIAL_RELEASE_NOTE": 1,
    "OFFICIAL_ISSUE_OR_PR": 2,
    "COMMUNITY_ARTIFACT_CARD": 3,
    "COMMUNITY_ISSUE_OR_REPORT": 3,
    "INDEPENDENT_EVALUATION": 3,
    "FORUM_OR_SOCIAL_LEAD": 4,
})
SEARCH_STAGES = (0, 1, 2, 3, 4)
STAGE_DISCOVERY_LEAD = 4
STAGE_ISSUE_TRACKER = 2

OUTCOME_BLOCKED = "BLOCKED"
STEP_OUTCOMES = ("BLOCKED", "HIT", "MISS", "PARTIAL")

_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise HarvestStepError(message)


def _assert_every_surface_has_a_stage() -> None:
    """Fail at import, not at the first unmapped surface: a new surface with no stage would
    otherwise be silently unorderable."""
    unmapped = sorted(set(ACQUISITION_SURFACES) - set(SEARCH_STAGE_BY_SURFACE))
    unknown = sorted(set(SEARCH_STAGE_BY_SURFACE) - set(ACQUISITION_SURFACES))
    _require(
        not unmapped and not unknown,
        f"SEARCH_STAGE_BY_SURFACE must cover exactly ACQUISITION_SURFACES; "
        f"unmapped: {unmapped}, unknown: {unknown}",
    )


_assert_every_surface_has_a_stage()


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise HarvestStepError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise HarvestStepError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise HarvestStepError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
    return value  # type: ignore[return-value]


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_bare_id(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_strings(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        _require_text(entry, f"{label}[{index}]")
    _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def search_stage_for_surface(surface: object) -> int:
    """The one place a stage comes from. Never derived from authority, tier or confidence."""
    stage = SEARCH_STAGE_BY_SURFACE.get(surface)  # type: ignore[arg-type]
    _require(stage is not None, f"no search stage for acquisition_surface {surface!r}")
    return stage  # type: ignore[return-value]


def is_discovery_lead(step: dict) -> bool:
    return step["search_stage"] == STAGE_DISCOVERY_LEAD


def harvest_step_identity_content(step: dict) -> dict:
    """Rule llmac-harvest-step-id@v1: the search, not what running it produced."""
    block = _require_mapping(step, "harvest_step")
    missing = [name for name in HARVEST_STEP_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"harvest_step missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in HARVEST_STEP_IDENTITY_FIELDS}


def compute_harvest_step_id(step: dict) -> str:
    return sha256_id(harvest_step_identity_content(step))


def _validate_harvest_step_body(block: dict) -> dict:
    _require_exact_fields(block, HARVEST_STEP_FIELDS, "harvest_step")
    _require_canonical(block, "harvest_step")
    _require(
        type(block["harvest_step_schema_version"]) is int
        and block["harvest_step_schema_version"] == HARVEST_STEP_SCHEMA_VERSION,
        f"harvest_step_schema_version must be {HARVEST_STEP_SCHEMA_VERSION}, got "
        f"{block['harvest_step_schema_version']!r}",
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")
    _require(
        type(block["sequence"]) is int and block["sequence"] >= 1,
        f"sequence must be an int >= 1, got {block['sequence']!r}",
    )
    _require_choice(block["knowledge_domain"], KNOWLEDGE_DOMAINS, "knowledge_domain")
    surface = _require_choice(
        block["acquisition_surface"], ACQUISITION_SURFACES, "acquisition_surface"
    )
    expected_stage = search_stage_for_surface(surface)
    _require(
        block["search_stage"] == expected_stage,
        f"search_stage must be {expected_stage} for acquisition_surface {surface!r}, got "
        f"{block['search_stage']!r}",
    )
    _require_choice(block["source_class"], SOURCE_CLASSES, "source_class")
    _require_sorted_unique_strings(block["targets_sought"], "targets_sought", allow_empty=False)
    try:
        cprep.validate_subject_selectors(block["selector"], "selector", allow_empty=False)
    except cprep.CampaignPreparationError as exc:
        raise HarvestStepError(f"selector is invalid: {exc}") from exc
    _require_sorted_unique_strings(block["queries_or_argv"], "queries_or_argv", allow_empty=False)

    outcome = _require_choice(block["outcome"], STEP_OUTCOMES, "outcome")
    _require_sorted_unique_ids(block["resulting_record_ids"], "resulting_record_ids")
    if outcome == OUTCOME_BLOCKED:
        _require_text(block["blocker"], "blocker")
    else:
        _require(
            block["blocker"] is None,
            f"outcome {outcome} forbids a blocker, got {block['blocker']!r}",
        )

    started = _require_utc_timestamp(block["started_at"], "started_at")
    completed = _require_utc_timestamp(block["completed_at"], "completed_at")
    _require(
        completed >= started,
        f"completed_at must not precede started_at, got {completed!r} < {started!r}",
    )
    return block


def validate_harvest_step(value: object) -> dict:
    """Structural validation of one Harvest Step. Raises on the first breach."""
    block = _require_mapping(value, "harvest_step")
    _validate_harvest_step_body(block)

    stated_id = block[HARVEST_STEP_ID_FIELD]
    _require_bare_id(stated_id, HARVEST_STEP_ID_FIELD)
    computed = compute_harvest_step_id(block)
    _require(
        stated_id == computed,
        f"{HARVEST_STEP_ID_FIELD} does not reproduce from its identity inputs: "
        f"stated {stated_id!r}, computed {computed!r}",
    )
    stated_digest = block[RECORD_DIGEST_FIELD]
    _require_bare_id(stated_digest, RECORD_DIGEST_FIELD)
    computed_digest = compute_record_digest(block)
    _require(
        stated_digest == computed_digest,
        f"{RECORD_DIGEST_FIELD} does not reproduce from the record content: "
        f"stated {stated_digest!r}, computed {computed_digest!r}",
    )
    return block


def seal_harvest_step(draft: object) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "harvest_step")
    sealed = dict(block)
    sealed[HARVEST_STEP_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_harvest_step_body(sealed)
    sealed[HARVEST_STEP_ID_FIELD] = compute_harvest_step_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_harvest_step(sealed)


# ----------------------------------------------------------------- referenced sets
def _check_rerun_pair(successor: dict, predecessor: dict) -> None:
    """A rerun holds the search still and moves only what running it produced."""
    for field in STEP_RERUN_INVARIANT_FIELDS:
        _require(
            successor[field] == predecessor[field],
            f"harvest step {successor[RECORD_DIGEST_FIELD]} supersedes "
            f"{predecessor[RECORD_DIGEST_FIELD]} but changes {field}: "
            f"{predecessor[field]!r} -> {successor[field]!r}",
        )
    _require(
        successor["completed_at"] >= predecessor["completed_at"],
        f"harvest step {successor[RECORD_DIGEST_FIELD]} supersedes "
        f"{predecessor[RECORD_DIGEST_FIELD]} but completed earlier: "
        f"{successor['completed_at']!r} < {predecessor['completed_at']!r}",
    )


def _terminal_reading(business_id: str, readings: list) -> dict:
    """One business ID may hold only one linear append-only chain.

    Sequence sits outside the step id, so two readings of one search are indistinguishable
    by identity alone; without a chain the set could carry two disagreeing 'current' answers.
    """
    by_digest = {reading[RECORD_DIGEST_FIELD]: reading for reading in readings}
    if len(readings) == 1:
        return readings[0]

    # Exactly one reading may open the chain; a second unlinked reading is an independent
    # duplicate, which is the shape append-only lineage exists to refuse.
    predecessors = {}
    roots = []
    for digest in sorted(by_digest):
        target = by_digest[digest]["supersedes"]
        if target in by_digest:
            predecessors[digest] = target
        else:
            roots.append(digest)
    _require(
        len(roots) == 1,
        f"harvest_step_id {business_id} has {len(readings)} supplied readings with "
        f"{len(roots)} unlinked: {', '.join(roots)}; independent duplicate readings of one "
        "search are refused",
    )

    successors: dict[str, list] = {}
    for digest, target in sorted(predecessors.items()):
        successors.setdefault(target, []).append(digest)
    forked = sorted(target for target, heirs in successors.items() if len(heirs) > 1)
    _require(
        not forked,
        f"harvest_step_id {business_id} forks: reading(s) {', '.join(forked)} are superseded "
        "more than once",
    )

    superseded = set(predecessors.values())
    terminals = sorted(set(by_digest) - superseded)
    _require(
        len(terminals) == 1,
        f"harvest_step_id {business_id} has {len(terminals)} terminal reading(s): "
        f"{', '.join(terminals)}; a lineage must end in exactly one",
    )
    for digest in sorted(predecessors):
        _check_rerun_pair(by_digest[digest], by_digest[predecessors[digest]])
    return by_digest[terminals[0]]


def validate_referenced_steps(refs: object, steps: object, label: str = "harvest_step_refs") -> dict:
    """Resolve step readings by digest, then check plan ordering and lineage.

    Returns the supplied readings by digest. Uniqueness and stage ordering apply to what is
    referenced; lineage applies to every supplied reading of one business ID.
    """
    _require(isinstance(refs, (list, tuple)), f"{label} must be a list, got {type(refs).__name__}")
    _require(isinstance(steps, (list, tuple)), f"steps must be a list, got {type(steps).__name__}")
    supplied: dict[str, dict] = {}
    for step in steps:  # type: ignore[union-attr]
        validated = validate_harvest_step(step)
        digest = validated[RECORD_DIGEST_FIELD]
        _require(digest not in supplied, f"steps supplies duplicate {RECORD_DIGEST_FIELD} {digest}")
        supplied[digest] = validated

    missing = sorted(set(refs) - set(supplied))
    _require(
        not missing,
        f"{label} names step reading(s) that were not supplied: {', '.join(missing)}",
    )

    # Supersession is a lineage edge, so it may only join two readings of the same search.
    for digest in sorted(supplied):
        target = supplied[digest]["supersedes"]
        if target is not None and target in supplied:
            _require(
                supplied[target][HARVEST_STEP_ID_FIELD] == supplied[digest][HARVEST_STEP_ID_FIELD],
                f"harvest step {digest} supersedes {target}, which is a different search: "
                f"harvest_step_id {supplied[digest][HARVEST_STEP_ID_FIELD]} vs "
                f"{supplied[target][HARVEST_STEP_ID_FIELD]}",
            )

    lineages: dict[str, list] = {}
    for digest in sorted(supplied):
        lineages.setdefault(supplied[digest][HARVEST_STEP_ID_FIELD], []).append(supplied[digest])
    terminals = {
        business_id: _terminal_reading(business_id, readings)
        for business_id, readings in sorted(lineages.items())
    }
    for digest in sorted(set(refs)):
        reading = supplied[digest]
        terminal = terminals[reading[HARVEST_STEP_ID_FIELD]]
        _require(
            terminal[RECORD_DIGEST_FIELD] == digest,
            f"{label} names superseded reading {digest}; only the terminal reading "
            f"{terminal[RECORD_DIGEST_FIELD]} of harvest_step_id "
            f"{reading[HARVEST_STEP_ID_FIELD]} may be referenced",
        )

    referenced = [supplied[digest] for digest in sorted(set(refs))]
    sequences = [step["sequence"] for step in referenced]
    _require(
        len(set(sequences)) == len(sequences),
        f"{label} must not reference two readings at the same sequence: {sorted(sequences)}",
    )
    ordered = sorted(referenced, key=lambda step: step["sequence"])
    for earlier, later in zip(ordered, ordered[1:]):
        _require(
            earlier["search_stage"] <= later["search_stage"],
            f"{label} runs stage {earlier['search_stage']} at sequence {earlier['sequence']} "
            f"before stage {later['search_stage']} at sequence {later['sequence']}; ordering "
            "by sequence must be nondecreasing by stage",
        )
    return supplied
