# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Window Handoff v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.WindowHandoffV1"
# FilePath: "Gepetto/E3/llmac/contracts/window_handoff_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The immutable maintenance-window handoff: one visit of one cell, bound to the reading
#   that cell may actually run next, the profile and launch that reading resolves to, and
#   the causal hashes already spent. Append-only, with one linear lineage per handoff id.
# Version: "0.1.0"
# DocID: "6f3b1c9a4d27e58b0a91c4f6d2e37b85a0c14e69f7d3b208c5a91e64d0f27b3c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HypothesisHistoryV1", "E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""What an operator is handed when a maintenance window opens: which cell, which visit, and
the one reading that cell may run next. The record derives nothing — every binding is re-read
from the owner that already certified it. A visit is part of the identity, so Visit A and B
are two records and two lineages; a correction is a successor, never an edit. `known_blockers`
names blockers without refusing: whether they stop the start is S2 policy, not record shape.
"""

from __future__ import annotations

import re

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_history_v1 as hh
from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.identity import (
    CanonicalizationError,
    IdValidationError,
    canonical_bytes,
    sha256_id,
    validate_id,
)


class WindowHandoffError(ValueError):
    pass


HANDOFF_SCHEMA_VERSION = 1

RECORD_DIGEST_FIELD = cprep.RECORD_DIGEST_FIELD
RECORD_DIGEST_RULE = cprep.RECORD_DIGEST_RULE
HANDOFF_ID_FIELD = "handoff_id"
HANDOFF_ID_RULE = "llmac-window-handoff-id@v1"

VISIT_A = "VISIT_A"
VISIT_B = "VISIT_B"
VISITS = (VISIT_A, VISIT_B)

HANDOFF_FIELDS = (
    "handoff_schema_version",
    HANDOFF_ID_FIELD,
    RECORD_DIGEST_FIELD,
    "supersedes",
    "column_id",
    "cell_id",
    "candidate_decision_id",
    "active_hypothesis_id",
    "hypothesis_authorization_ref",
    "profile_record_id",
    "startup_profile_hash",
    "resolved_launch_ref",
    "evidence_manifest_digests",
    "catalog_binding_ref",
    "device_descriptor_ref",
    "visit",
    "expected_observations",
    "known_blockers",
    "causal_attempt_hashes",
)

# One visit of one cell. Everything else is a reading of a record that already exists, so it
# is content the digest commits to; a re-read moves the digest and not the id.
HANDOFF_IDENTITY_FIELDS = ("cell_id", "visit", "handoff_schema_version")

# Named for a pointed error; the exact field set would reject them anyway. Each is either
# window lifecycle S2 owns as event truth, or a derived quantity that is never stored.
FORBIDDEN_HANDOFF_FIELDS = (
    "attempt_events",
    "attempts",
    "budget_consumed",
    "budget_remaining",
    "closed_at",
    "created_at",
    "decision",
    "handoff_state",
    "opened_at",
    "prepared_run",
    "run_event_id",
    "sealed_at",
    "state",
    "status",
    "updated_at",
    "verdict",
    "window_state",
)

# The eleven classes a cell's attempt history is derived from, plus the five the handoff
# reads its active binding off — sixteen in all. `attempt_events` is one of them: an absent
# history and an empty one are different claims, so it is required rather than defaulted.
HANDOFF_DEPENDENCY_KINDS = tuple(
    sorted(
        hh.HISTORY_DEPENDENCY_KINDS
        + ("attempt_events", "authorization", "hypothesis", "profile", "resolved_launch")
    )
)

# A bundle is one reading's sixteen classes, keyed by the exact reading they certify. A
# history of successive readings has no single current dependency set, so it takes these.
BUNDLE_REF_FIELD = "handoff_ref"
BUNDLE_FIELDS = (BUNDLE_REF_FIELD,) + HANDOFF_DEPENDENCY_KINDS

REFERENCE_LIST_FIELDS = ("expected_observations", "known_blockers")
HISTORY_SUMMARY_FIELDS = ("cell_id", "handoff_ids", "heads")

# Restricted opaque reference token; consumers must never execute or implicitly dereference it.
_REFERENCE_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WindowHandoffError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_sequence(value: object, label: str) -> list:
    _require(
        isinstance(value, (list, tuple)),
        f"{label} must be a list, got {type(value).__name__}",
    )
    return list(value)  # type: ignore[arg-type]


def _require_list(value: object, label: str) -> list:
    """Strict: a tuple canonicalizes to the same bytes as a list, so it would survive the
    digest and then fail an equality check somewhere far from the field that caused it."""
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _reject_forbidden(block: dict, forbidden: tuple, label: str, because: str) -> None:
    present = sorted(set(block) & set(forbidden))
    _require(not present, f"{label} must not carry {because}: {', '.join(present)}")


def _require_bare_id(value: object, label: str) -> str:
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise WindowHandoffError(f"{label} must be a bare sha256 id: {exc}") from exc


def _require_reference(value: object, label: str) -> str:
    """Also what keeps prose out: a sentence carries whitespace and never matches."""
    _require(
        isinstance(value, str) and bool(_REFERENCE_RE.fullmatch(value)),
        f"{label} must be a strict non-executable reference, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_canonical(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise WindowHandoffError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_choice(value: object, allowed: tuple, label: str) -> object:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    entries = _require_list(value, label)
    if not allow_empty:
        _require(bool(entries), f"{label} must not be empty")
    for index, entry in enumerate(entries):
        _require_bare_id(entry, f"{label}[{index}]")
    _require(len(set(entries)) == len(entries), f"{label} must not repeat an id: {value!r}")
    _require(entries == sorted(entries), f"{label} must be sorted: {value!r}")
    return entries


def _require_sorted_unique_references(value: object, label: str) -> list:
    entries = _require_list(value, label)
    for index, entry in enumerate(entries):
        _require_reference(entry, f"{label}[{index}]")
    _require(len(set(entries)) == len(entries), f"{label} must not repeat a reference: {value!r}")
    _require(entries == sorted(entries), f"{label} must be sorted: {value!r}")
    return entries


def _validate_causal_hashes(value: object) -> list:
    """Derivation order, never sorted order: the list says which configurations were spent
    and in what order, and re-sorting it would silently rewrite that history."""
    entries = _require_list(value, "causal_attempt_hashes")
    for index, entry in enumerate(entries):
        _require_bare_id(entry, f"causal_attempt_hashes[{index}]")
    _require(
        len(set(entries)) == len(entries),
        f"causal_attempt_hashes counts distinct configurations, so it must not repeat a hash: "
        f"{value!r}",
    )
    _require(
        len(entries) <= hh.MAX_CAUSAL_HASHES,
        f"causal_attempt_hashes carries {len(entries)} hashes, over the cell budget of "
        f"{hh.MAX_CAUSAL_HASHES}",
    )
    return entries


record_content = cprep.record_content
compute_record_digest = cprep.compute_record_digest


def handoff_identity_content(handoff: dict) -> dict:
    """Rule llmac-window-handoff-id@v1: one cell, one visit."""
    block = _require_mapping(handoff, "window_handoff")
    missing = [name for name in HANDOFF_IDENTITY_FIELDS if name not in block]
    _require(not missing, f"window_handoff missing identity input(s): {', '.join(missing)}")
    return {name: block[name] for name in HANDOFF_IDENTITY_FIELDS}


def compute_handoff_id(handoff: dict) -> str:
    return sha256_id(handoff_identity_content(handoff))


# ----------------------------------------------------------------- body
def _validate_handoff_body(block: dict) -> dict:
    _reject_forbidden(
        block, FORBIDDEN_HANDOFF_FIELDS, "window_handoff", "window lifecycle or derived field(s)"
    )
    _require_exact_fields(block, HANDOFF_FIELDS, "window_handoff")
    _require_canonical(block, "window_handoff")
    _require(
        type(block["handoff_schema_version"]) is int
        and block["handoff_schema_version"] == HANDOFF_SCHEMA_VERSION,
        f"handoff_schema_version must be {HANDOFF_SCHEMA_VERSION}, got "
        f"{block['handoff_schema_version']!r}",
    )
    if block["supersedes"] is not None:
        _require_bare_id(block["supersedes"], "supersedes")
    for field in (
        "column_id",
        "cell_id",
        "candidate_decision_id",
        "active_hypothesis_id",
        "hypothesis_authorization_ref",
        "profile_record_id",
        "startup_profile_hash",
        "resolved_launch_ref",
    ):
        _require_bare_id(block[field], field)
    _require_sorted_unique_ids(
        block["evidence_manifest_digests"], "evidence_manifest_digests", allow_empty=False
    )
    # Shape only. Naming a catalog binding is mandatory; certifying what it points at needs a
    # Catalog owner that does not exist yet, and inventing one here would be fiction.
    _require_reference(block["catalog_binding_ref"], "catalog_binding_ref")
    _require_reference(block["device_descriptor_ref"], "device_descriptor_ref")
    _require_choice(block["visit"], VISITS, "visit")
    for field in REFERENCE_LIST_FIELDS:
        _require_sorted_unique_references(block[field], field)
    _validate_causal_hashes(block["causal_attempt_hashes"])
    return block


# ----------------------------------------------------------------- dependencies
def _certify_active_reading(supplied: dict) -> dict:
    """The one question a handoff exists to answer, asked of the contract that owns it: may
    this authorized reading run next in this cell? Asking consumes nothing."""
    block = {name: supplied[name] for name in hh.HISTORY_DEPENDENCY_KINDS}
    try:
        return hh.validate_next_hypothesis(
            supplied["hypothesis"],
            supplied["authorization"],
            supplied["profile"],
            attempt_events=supplied["attempt_events"],
            **block,
        )
    except hh.HypothesisHistoryError as exc:
        raise WindowHandoffError(f"the active reading is not admissible: {exc}") from exc


def _certify_cell(supplied: dict) -> dict:
    try:
        cell = cc.validate_campaign_cell(
            supplied["cell"], **{name: supplied[name] for name in cc.CELL_DEPENDENCY_KINDS}
        )
    except cc.CampaignCellError as exc:
        raise WindowHandoffError(f"campaign_cell is invalid: {exc}") from exc
    _require(
        cell["verdict"] == cc.CELL_READY,
        f"a window opens on a {cc.CELL_READY} cell; the supplied cell is {cell['verdict']!r}",
    )
    return cell


def _certify_launch(supplied: dict) -> dict:
    try:
        return rl.validate_resolved_launch(supplied["resolved_launch"], supplied["profile"])
    except rl.ResolvedLaunchError as exc:
        raise WindowHandoffError(f"resolved_launch is invalid: {exc}") from exc


def _manifest_digests(supplied: dict) -> list:
    """Only a SEALED manifest may vouch for evidence, and only a SEALED manifest carries a
    digest at all, so the content owner's rule is what makes this list expressible."""
    manifests = supplied["manifests"]
    try:
        content.manifested_record_ids(manifests)
    except content.CampaignCellContentError as exc:
        raise WindowHandoffError(f"manifests is invalid: {exc}") from exc
    return sorted({manifest[mf.DIGEST_FIELD] for manifest in manifests})


def _bind_cell(block: dict, cell: dict) -> None:
    for field in ("cell_id", "column_id", "candidate_decision_id", "device_descriptor_ref"):
        _require(
            block[field] == cell[field],
            f"{field} does not match the supplied cell: handoff {block[field]!r}, cell "
            f"{cell[field]!r}",
        )


def _bind_active_reading(block: dict, authorization: object, summary: dict) -> None:
    """The handoff names a grant, and that grant must be the one covering the reading the
    cell may run next — not an earlier reading of it, and not a grant of some other one."""
    grant = _require_mapping(authorization, "hypothesis_authorization")
    _require(
        block["hypothesis_authorization_ref"] == grant[RECORD_DIGEST_FIELD],
        f"hypothesis_authorization_ref {block['hypothesis_authorization_ref']!r} does not match "
        f"the supplied authorization reading {grant[RECORD_DIGEST_FIELD]!r}",
    )
    _require(
        grant["hypothesis_ref"] == summary["eligible_hypothesis_ref"],
        f"the named authorization grants reading {grant['hypothesis_ref']!r}, but "
        f"{summary['eligible_hypothesis_ref']!r} is the reading this cell may run next",
    )
    _require(
        block["active_hypothesis_id"] == summary["eligible_hypothesis_id"],
        f"active_hypothesis_id {block['active_hypothesis_id']!r} is not the eligible hypothesis "
        f"{summary['eligible_hypothesis_id']!r}",
    )


def _bind_profile(block: dict, profile: object) -> None:
    record = _require_mapping(profile, "profile")
    for field in (pf.PROFILE_RECORD_ID_FIELD, pf.STARTUP_HASH_FIELD):
        _require(
            block[field] == record[field],
            f"{field} does not match the supplied Profile Record: handoff {block[field]!r}, "
            f"profile {record[field]!r}",
        )


def _bind_launch(block: dict, launch: dict) -> None:
    _require(
        block["resolved_launch_ref"] == launch[rl.RESOLVED_LAUNCH_HASH_FIELD],
        f"resolved_launch_ref {block['resolved_launch_ref']!r} does not match the supplied "
        f"descriptor {launch[rl.RESOLVED_LAUNCH_HASH_FIELD]!r}",
    )
    bound = launch["device_binding"]["device_descriptor_ref"]
    _require(
        block["device_descriptor_ref"] == bound,
        f"device_descriptor_ref {block['device_descriptor_ref']!r} does not match the device the "
        f"resolved launch binds {bound!r}",
    )


def _certify_handoff(block: dict, supplied: dict) -> None:
    summary = _certify_active_reading(supplied)
    _bind_cell(block, _certify_cell(supplied))
    _bind_active_reading(block, supplied["authorization"], summary)
    _bind_profile(block, supplied["profile"])
    _bind_launch(block, _certify_launch(supplied))
    digests = _manifest_digests(supplied)
    _require(
        block["evidence_manifest_digests"] == digests,
        f"evidence_manifest_digests {block['evidence_manifest_digests']!r} is not the set of "
        f"supplied SEALED manifests {digests!r}",
    )
    _require(
        block["causal_attempt_hashes"] == summary["causal_hashes"],
        f"causal_attempt_hashes {block['causal_attempt_hashes']!r} is not what the attempt "
        f"history derives, in that order: {summary['causal_hashes']!r}",
    )


def _supplied(dependencies: dict) -> dict:
    unknown = sorted(set(dependencies) - set(HANDOFF_DEPENDENCY_KINDS))
    _require(not unknown, f"unknown dependency class(es): {', '.join(unknown)}")
    supplied = {name: dependencies.get(name) for name in HANDOFF_DEPENDENCY_KINDS}
    absent = [name for name in HANDOFF_DEPENDENCY_KINDS if supplied[name] is None]
    _require(
        not absent,
        f"a window handoff cannot be certified without the dependency class(es): "
        f"{', '.join(absent)}",
    )
    return supplied


def validate_window_handoff(value: object, **dependencies) -> dict:
    """Structural validation, then certification against every record the handoff names.

    A handoff is always certified: it exists to authorize the opening of a window, and there
    is no reading of it that needs no dependencies.
    """
    block = _require_mapping(value, "window_handoff")
    _validate_handoff_body(block)

    stated_id = block[HANDOFF_ID_FIELD]
    _require_bare_id(stated_id, HANDOFF_ID_FIELD)
    computed = compute_handoff_id(block)
    _require(
        stated_id == computed,
        f"{HANDOFF_ID_FIELD} does not reproduce from its identity inputs: "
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

    # Cross-checks last: a record must be internally coherent before it is compared to
    # anything else, so tampering is reported as tampering and not as a mismatch.
    _certify_handoff(block, _supplied(dependencies))
    return block


def seal_window_handoff(draft: object, **dependencies) -> dict:
    """Return a new record carrying both stamps. The draft is never mutated."""
    block = _require_mapping(draft, "window_handoff")
    sealed = dict(block)
    sealed[HANDOFF_ID_FIELD] = None
    sealed[RECORD_DIGEST_FIELD] = None
    _validate_handoff_body(sealed)
    sealed[HANDOFF_ID_FIELD] = compute_handoff_id(sealed)
    sealed[RECORD_DIGEST_FIELD] = compute_record_digest(sealed)
    return validate_window_handoff(sealed, **dependencies)


# ----------------------------------------------------------------- history
def _lineage(records: list, label: str) -> list:
    """One append-only line of readings for one handoff id. A second root, a fork or a
    predecessor outside the group would leave two live handoffs and nothing able to say which
    one the window opens on.

    A `supersedes` that resolves nowhere in the group is refused rather than read as a root:
    treating it as one is how a cross-lineage or missing predecessor silently becomes a second
    head. A cycle cannot be authored — a record would have to commit to the digest of the
    record that supersedes it — and any forgery of one fails digest reproduction first.
    """
    by_digest = {record[RECORD_DIGEST_FIELD]: record for record in records}
    successor: dict = {}
    roots = []
    for record in records:
        reading = record[RECORD_DIGEST_FIELD]
        previous = record["supersedes"]
        if previous is None:
            roots.append(record)
            continue
        # Raised rather than _require'd: these messages read a key the guarded branch lacks.
        if previous not in by_digest:
            raise WindowHandoffError(
                f"{label} reading {reading!r} supersedes {previous!r}, which is not a supplied "
                "reading of the same lineage"
            )
        if previous in successor:
            raise WindowHandoffError(
                f"{label} forks: readings {successor[previous][RECORD_DIGEST_FIELD]!r} and "
                f"{reading!r} both supersede {previous!r}"
            )
        successor[previous] = record
    _require(
        len(roots) == 1,
        f"{label} carries {len(roots)} reading(s) that supersede nothing; a lineage has exactly "
        "one root",
    )
    chain = [roots[0]]
    while True:
        nxt = successor.get(chain[-1][RECORD_DIGEST_FIELD])
        if nxt is None:
            break
        chain.append(nxt)
    _require(
        len(chain) == len(records),
        f"{label} carries reading(s) outside its supersedes chain: "
        f"{sorted(set(by_digest) - {record[RECORD_DIGEST_FIELD] for record in chain})}",
    )
    return chain


def _index_bundles(bundles: object) -> dict:
    """Keyed by the reading each bundle certifies, so resolution never depends on position.

    Two bundles for one reading are refused rather than merged or last-wins: which set of
    records a historical handoff answered to is not something a validator may choose.
    """
    index: dict = {}
    for position, bundle in enumerate(_require_sequence(bundles, "bundles")):
        label = f"bundles[{position}]"
        block = _require_mapping(bundle, label)
        _require_exact_fields(block, BUNDLE_FIELDS, label)
        reading = _require_bare_id(block[BUNDLE_REF_FIELD], f"{label}.{BUNDLE_REF_FIELD}")
        _require(
            reading not in index,
            f"bundles carries more than one dependency bundle for reading {reading!r}",
        )
        index[reading] = {name: block[name] for name in HANDOFF_DEPENDENCY_KINDS}
    return index


def validate_handoff_history(handoffs: object, bundles: object) -> dict:
    """Every handoff of one cell, each certified against the records *it* answered to, then
    one linear lineage per handoff id, so each visit has exactly one head.

    A successor binds a later hypothesis, grant, profile, launch and attempt history than the
    reading it replaces, so one shared dependency set could never certify a real lineage. Each
    reading therefore names its own bundle, and a reading with none is refused rather than
    read against a neighbour's.

    Records of different visits are different lineages, never alternatives of one — which is
    why a `supersedes` reaching across visits is refused as an unsupplied predecessor.
    """
    index = _index_bundles(bundles)
    records = _require_sequence(handoffs, "handoffs")
    _require(
        bool(records),
        "a handoff history is one cell's readings; an empty collection names no cell",
    )

    certified = []
    resolved: set = set()
    for position, record in enumerate(records):
        label = f"handoffs[{position}]"
        block = _require_mapping(record, label)
        _require(
            RECORD_DIGEST_FIELD in block,
            f"{label} has no {RECORD_DIGEST_FIELD}, so no dependency bundle resolves for it",
        )
        # The stated digest is only a lookup key here; the bundle it resolves is what proves
        # the record reproduces it, so a forged key finds the wrong bundle or none at all.
        reading = _require_bare_id(block[RECORD_DIGEST_FIELD], f"{label}.{RECORD_DIGEST_FIELD}")
        _require(
            reading not in resolved,
            f"handoffs supplies {RECORD_DIGEST_FIELD} {reading!r} more than once; a reading "
            "resolves to one record or to none",
        )
        _require(
            reading in index,
            f"{label} names reading {reading!r}, for which no dependency bundle was supplied",
        )
        resolved.add(reading)
        try:
            certified.append(validate_window_handoff(block, **index[reading]))
        except WindowHandoffError as exc:
            raise WindowHandoffError(f"{label} is invalid: {exc}") from exc

    unused = sorted(set(index) - resolved)
    _require(
        not unused,
        f"bundles carries dependency bundle(s) for reading(s) no supplied handoff names: "
        f"{', '.join(unused)}",
    )
    cells = sorted({block[cc.CELL_ID_FIELD] for block in certified})
    _require(
        len(cells) == 1,
        f"a handoff history is one cell's readings; the supplied readings name {cells}",
    )

    groups: dict = {}
    for block in certified:
        groups.setdefault(block[HANDOFF_ID_FIELD], []).append(block)
    heads = {
        handoff_id: _lineage(members, f"handoff lineage {handoff_id}")[-1][RECORD_DIGEST_FIELD]
        for handoff_id, members in groups.items()
    }
    return {
        "cell_id": cells[0],
        "handoff_ids": sorted(groups),
        "heads": heads,
    }
