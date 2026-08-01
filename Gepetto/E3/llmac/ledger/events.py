# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Event Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/events.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The event contract: one registry declaring every admitted class, the two-digest identity,
#   and the operation-id, authority, block and projection matrices derived from that registry.
#   Pure validation and hashing, no I/O and no SQL.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-events-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Identity", "E3.Llmac.Manifest"]
# DependsOn: []
# ---

"""Identity is what makes this a ledger rather than a log, so it is computed in exactly one
place and from exactly one field list. Two digests, strictly separated: `payload_digest` over
the canonical payload, `event_digest` over the semantic envelope. Recording metadata --
`recorded_at`, `ledger_seq` -- is never an input to either, which is why re-ingesting the same
fact reproduces the same identity instead of minting a second event.

Canonicalization is not re-implemented here. `identity.canonical_bytes` is the one pinned
function in E3 and stays it; this module adds the omit-absent rule on top: a payload carrying
an explicit null is refused rather than serialized, because `{"a": null}` and `{}` must not be
two spellings of the same fact.

`operation_id` is always caller-supplied. Nothing in this package generates one -- a retry that
minted a fresh id would turn one decision into two events.

EVERY PER-CLASS PROPERTY IS DECLARED ONCE, in `EVENT_SPECS`. The matrices below it are derived,
including the ones the projector routes on, so a new class cannot arrive in some of them and be
missing from others. What the registry cannot own -- the stored `event_class` CHECK, the
projection table list, the contract modules -- stays independently asserted, because a check
whose both sides came from one source would only be restating it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from Gepetto.E3.llmac.identity import CanonicalizationError, canonical_bytes
from Gepetto.E3.llmac.manifest import RUN_STATES

EVENT_SCHEMA_VERSION = 1


class EventContractError(ValueError):
    """An event violates the ledger's event contract."""


CLASS_SPECIFICATION_AUTHORIZED = "SPECIFICATION_AUTHORIZED"
CLASS_SOURCE_FACT_INGESTED = "SOURCE_FACT_INGESTED"
CLASS_RUN_RECORDED = "RUN_RECORDED"
CLASS_EXTRACTION_CORRECTED = "EXTRACTION_CORRECTED"
CLASS_INTERPRETATION_ADDED = "INTERPRETATION_ADDED"
CLASS_RECLASSIFICATION_AUTHORIZED = "RECLASSIFICATION_AUTHORIZED"
CLASS_RETENTION_RECORDED = "RETENTION_RECORDED"

# Campaign records. Each carries one sealed contract record verbatim; the contract's own
# record_digest is re-verified at projection time, never re-derived from the payload.
CLASS_CAMPAIGN_COLUMN_SEALED = "CAMPAIGN_COLUMN_SEALED"
CLASS_CANDIDATE_DECISION_SEALED = "CANDIDATE_DECISION_SEALED"
CLASS_CAMPAIGN_CELL_SEALED = "CAMPAIGN_CELL_SEALED"
CLASS_HYPOTHESIS_SEALED = "HYPOTHESIS_SEALED"
CLASS_HYPOTHESIS_AUTHORIZATION_SEALED = "HYPOTHESIS_AUTHORIZATION_SEALED"
CLASS_HYPOTHESIS_ATTEMPT_SEALED = "HYPOTHESIS_ATTEMPT_SEALED"
CLASS_WINDOW_HANDOFF_SEALED = "WINDOW_HANDOFF_SEALED"
CLASS_LAUNCH_ADMISSION_SEALED = "LAUNCH_ADMISSION_SEALED"

# Work-intent is a ledger fact too: the accepted event is the persisted intent plus the
# precondition snapshot a resume checks against, the terminated event is the replay anchor.
CLASS_CAMPAIGN_COMMAND_ACCEPTED = "CAMPAIGN_COMMAND_ACCEPTED"
CLASS_CAMPAIGN_COMMAND_TERMINATED = "CAMPAIGN_COMMAND_TERMINATED"

DIGEST_LENGTH = 64

# The envelope field list. The digest is defined by this tuple and nothing else;
# recorded_at and ledger_seq are absent by construction, not by omission.
EVENT_ENVELOPE_FIELDS = (
    "event_class",
    "event_schema_version",
    "authority_ref",
    "supersedes_event_ref",
    "operation_id",
    "payload_digest",
)

# ==========================================================================
# Authority
# ==========================================================================

AUTHORITY_OPERATOR_INTERIM = "OPERATOR_INTERIM"

SCHEME_CATALOG = "catalog"
SCHEME_IMPORTER = "importer"
SCHEME_RUN_SPEC = "run-spec"
SCHEME_OPERATOR = "operator"
SCHEME_TRIANGLE = "triangle"
SCHEME_MK = "mk"
# Pre-ledger evidence authorizes itself by being the recorded artifact: the ref
# names that artifact, never a person the record does not mention.
SCHEME_LEGACY = "legacy"

AUTHORITY_SCHEMES = (
    SCHEME_CATALOG,
    SCHEME_IMPORTER,
    SCHEME_RUN_SPEC,
    SCHEME_OPERATOR,
    SCHEME_TRIANGLE,
    SCHEME_MK,
    SCHEME_LEGACY,
)

_HEX64 = r"[0-9a-f]{64}"
_LABEL = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_TOKEN = r"[A-Za-z0-9][A-Za-z0-9._:/-]*"

_AUTHORITY_BODY = {
    # An I9 chain ref names the entry, its version, and the digest that froze it.
    SCHEME_CATALOG: re.compile(rf"\A{_LABEL}@{_LABEL}#{_HEX64}\Z"),
    SCHEME_IMPORTER: re.compile(rf"\A{_LABEL}@{_LABEL}\Z"),
    SCHEME_RUN_SPEC: re.compile(rf"\A{_HEX64}\Z"),
    SCHEME_OPERATOR: re.compile(rf"\A{_TOKEN}\Z"),
    SCHEME_TRIANGLE: re.compile(rf"\A{_TOKEN}\Z"),
    SCHEME_MK: re.compile(rf"\A{_TOKEN}\Z"),
    # <artifact-kind>[@<schema-version>]#<content digest>; the version is present
    # only where the artifact itself declares one.
    SCHEME_LEGACY: re.compile(rf"\A{_LABEL}(@{_LABEL})?#{_HEX64}\Z"),
}

CAMPAIGN_SEAL_AUTHORITY = "importer:llmac-campaign-seal@1"

# ==========================================================================
# Reserved projection blocks
# ==========================================================================

BLOCK_SUBJECT = "subject"
BLOCK_SUBJECT_SNAPSHOT = "subject_snapshot"
BLOCK_CAMPAIGN = "campaign"
BLOCK_RUN = "run"
BLOCK_OBSERVATIONS = "observations"
BLOCK_SOURCE_ARTIFACTS = "source_artifacts"
BLOCK_DEVICE = "device"
BLOCK_OVERLAY = "overlay"

PROJECTION_BLOCKS = (
    BLOCK_SUBJECT,
    BLOCK_SUBJECT_SNAPSHOT,
    BLOCK_CAMPAIGN,
    BLOCK_RUN,
    BLOCK_OBSERVATIONS,
    BLOCK_SOURCE_ARTIFACTS,
    BLOCK_DEVICE,
    BLOCK_OVERLAY,
)

# Blocks that carry many rows; the rest carry exactly one.
LIST_BLOCKS = frozenset({BLOCK_OBSERVATIONS, BLOCK_SOURCE_ARTIFACTS})

# ==========================================================================
# Dispositions
# ==========================================================================

PROVENANCE_SEALED = "SEALED"
PROVENANCE_UNMANIFESTED = "UNMANIFESTED"
PROVENANCE_RAW_REGISTERED = "RAW_REGISTERED"
PROVENANCE_STATUSES = (
    PROVENANCE_SEALED,
    PROVENANCE_UNMANIFESTED,
    PROVENANCE_RAW_REGISTERED,
)

DISPOSITION_FACT_ACCEPTED = "FACT_ACCEPTED"
DISPOSITION_REGISTER_ONLY = "REGISTER_ONLY"
INGEST_DISPOSITIONS = (DISPOSITION_FACT_ACCEPTED, DISPOSITION_REGISTER_ONLY)

ARTIFACT_KINDS = (
    "RECORD",
    "MANIFEST",
    "SIDECAR",
    "INVENTORY_MANIFEST",
    "RAW_TREE",
    "RAW_FILE",
    "EVIDENCE_BUNDLE",
    "OVERLAY_RECORD",
    # A normalized platform observation: kept outside both transport roots, so it is
    # claimed by neither reconciliation sweep.
    "DEVICE_OBSERVATION",
    # The two W6 specification records a window is opened from. Registered for provenance and
    # as a tamper anchor, never as evidence: a specification says what was asked for, and an
    # assessment that treated it as a finding would be reading its own inputs back.
    "PROFILE_RECORD",
    "RESOLVED_LAUNCH",
)

OVERLAY_RECLASSIFICATION = "RECLASSIFICATION"
OVERLAY_IDENTITY_MIGRATION = "IDENTITY_MIGRATION"
OVERLAY_RETENTION = "RETENTION"
OVERLAY_KINDS = (
    OVERLAY_RECLASSIFICATION,
    OVERLAY_IDENTITY_MIGRATION,
    OVERLAY_RETENTION,
)

OVERLAY_TARGET_KINDS = ("RUN", "SUBJECT", "CAMPAIGN", "ARTIFACT")

VALUE_KIND_TEXT = "TEXT"
VALUE_KIND_INTEGER = "INTEGER"
VALUE_KIND_REAL = "REAL"
VALUE_KIND_BOOLEAN = "BOOLEAN"
VALUE_KIND_JSON = "JSON"
VALUE_KINDS = (
    VALUE_KIND_TEXT,
    VALUE_KIND_INTEGER,
    VALUE_KIND_REAL,
    VALUE_KIND_BOOLEAN,
    VALUE_KIND_JSON,
)
NUMERIC_VALUE_KINDS = frozenset(
    {VALUE_KIND_INTEGER, VALUE_KIND_REAL, VALUE_KIND_BOOLEAN}
)

# The run-state vocabulary has an owner already; this module reads it rather than
# restating it, so a new state never needs a ledger migration.
RUN_STATE_VOCABULARY = RUN_STATES


# ==========================================================================
# The class registry
# ==========================================================================
# One declaration per class; every matrix below it is derived. Where derivation already
# existed -- the operation-id complement, the campaign comprehensions -- it never drifted,
# and where it did not, four packages of this slice went to failures of the form
# "someone must remember site N".

FAMILY_BASE = "BASE"
FAMILY_CAMPAIGN_RECORD = "CAMPAIGN_RECORD"
FAMILY_CAMPAIGN_COMMAND = "CAMPAIGN_COMMAND"
FAMILIES = (FAMILY_BASE, FAMILY_CAMPAIGN_RECORD, FAMILY_CAMPAIGN_COMMAND)

# Content-identified classes REFUSE an operation_id: the payload's own digests are the
# identity, so one would make two ingests of one fact two events. Decision classes REQUIRE
# one: two content-equal decisions are two decisions, and only a caller-supplied id can say
# so without reaching for the clock.
OPERATION_ID_REQUIRED = "REQUIRED"
OPERATION_ID_REFUSED = "REFUSED"
OPERATION_ID_POLICIES = (OPERATION_ID_REQUIRED, OPERATION_ID_REFUSED)

# When producing no projection row is correct, and when it is an invisible event. The
# projector routes on these and re-exports them; they are declared here because they are a
# property of the class, and the class is declared once.
MODE_BLOCK_PROJECTION = "BLOCK_PROJECTION"
MODE_SEALED_RECORD = "SEALED_RECORD"
MODE_COMMAND = "COMMAND"
MODE_DIRECT_EVENT_VIEW = "DIRECT_EVENT_VIEW"

PROJECTION_MODES = (
    MODE_BLOCK_PROJECTION,
    MODE_SEALED_RECORD,
    MODE_COMMAND,
    MODE_DIRECT_EVENT_VIEW,
)

# These two carry their whole fact in the row. No row means the fact is unreachable.
ROW_BEARING_MODES = frozenset({MODE_SEALED_RECORD, MODE_COMMAND})

# Recorded, never acted on: a class nothing appends is still fully admitted. Retiring one is
# a schema decision, taken in the same commit on both sides -- see RESERVED_EVENT_CLASSES.
PRODUCER_PRESENT = "PRESENT"
PRODUCER_ABSENT = "ABSENT"
PRODUCERS = (PRODUCER_PRESENT, PRODUCER_ABSENT)

# Named, documented, and not admitted. Both were fully specified and never appended, and
# `RETENTION_RECORDED` also carried a hole the fail-closed dispatch could not close: it
# permitted two blocks and required neither, so an append carrying neither projected nothing.
# The constants stay because the semantics are still the design; the database refuses them.
RESERVED_EVENT_CLASSES = (
    CLASS_EXTRACTION_CORRECTED,
    CLASS_RETENTION_RECORDED,
)


@dataclass(frozen=True)
class EventClassSpec:
    """Everything the ledger knows about one event class, stated once."""

    name: str
    family: str
    operation_id: str
    authority_schemes: tuple[str, ...]
    projection_mode: str
    permitted_blocks: tuple[str, ...] = ()
    required_blocks: tuple[str, ...] = ()
    overlay_kinds: tuple[str, ...] = ()
    sentinel_authorized: bool = False
    # Projection layout. A projectionless mode says so by naming no table rather than by
    # being absent from a map somewhere else.
    projection_table: str | None = None
    contract_module: str | None = None
    projection_fields: tuple[str, ...] = ()
    read_views: tuple[str, ...] = ()
    producer: str = PRODUCER_PRESENT

    def __post_init__(self) -> None:
        """Every field value against its own vocabulary, at declaration.

        A mistyped policy silently lands the class in neither half of a derived partition,
        which no downstream check can distinguish from a class that was never declared.
        Cross-field policy -- which mode a family may take, required within permitted -- is
        deliberately NOT checked here: those are relationships between two declarations, and
        a test that compares them is only worth running while they stay independent.
        """
        for field, value, vocabulary in (
            ("family", self.family, FAMILIES),
            ("operation_id", self.operation_id, OPERATION_ID_POLICIES),
            ("projection_mode", self.projection_mode, PROJECTION_MODES),
            ("producer", self.producer, PRODUCERS),
        ):
            if value not in vocabulary:
                raise EventContractError(
                    f"{self.name}: {field} {value!r} is not one of {vocabulary}"
                )
        if not self.authority_schemes:
            raise EventContractError(f"{self.name}: names no authority scheme")
        for field, values, vocabulary in (
            ("authority_schemes", self.authority_schemes, AUTHORITY_SCHEMES),
            ("permitted_blocks", self.permitted_blocks, PROJECTION_BLOCKS),
            ("required_blocks", self.required_blocks, PROJECTION_BLOCKS),
            ("overlay_kinds", self.overlay_kinds, OVERLAY_KINDS),
        ):
            unknown = sorted(set(values) - set(vocabulary))
            if unknown:
                raise EventContractError(
                    f"{self.name}: {field} names unknown {', '.join(unknown)}; "
                    f"known are {vocabulary}"
                )


_CAMPAIGN_RECORD = dict(
    family=FAMILY_CAMPAIGN_RECORD,
    operation_id=OPERATION_ID_REQUIRED,
    # The envelope names the deterministic producer that sealed the record, never the
    # operator: the human decision is already carried inside the record's own authority block.
    authority_schemes=(SCHEME_IMPORTER,),
    projection_mode=MODE_SEALED_RECORD,
)

_CAMPAIGN_COMMAND = dict(
    family=FAMILY_CAMPAIGN_COMMAND,
    operation_id=OPERATION_ID_REQUIRED,
    authority_schemes=(SCHEME_IMPORTER,),
    projection_mode=MODE_COMMAND,
)

# Declaration order IS the order of every derived tuple, `EVENT_CLASSES` included.
EVENT_SPECS: tuple[EventClassSpec, ...] = (
    EventClassSpec(
        name=CLASS_SPECIFICATION_AUTHORIZED,
        family=FAMILY_BASE,
        operation_id=OPERATION_ID_REQUIRED,
        authority_schemes=(SCHEME_CATALOG,),
        # A catalog entry projects no row; `catalog_entries` reads it off the spine.
        projection_mode=MODE_DIRECT_EVENT_VIEW,
        permitted_blocks=(BLOCK_SUBJECT, BLOCK_CAMPAIGN, BLOCK_DEVICE),
        # The interim sentinel exists for the descriptor chain, where the operator is the
        # authority until a catalog entry owns the specification.
        sentinel_authorized=True,
        read_views=("catalog_entries",),
    ),
    EventClassSpec(
        name=CLASS_SOURCE_FACT_INGESTED,
        family=FAMILY_BASE,
        operation_id=OPERATION_ID_REFUSED,
        authority_schemes=(SCHEME_IMPORTER,),
        projection_mode=MODE_BLOCK_PROJECTION,
        permitted_blocks=(BLOCK_SOURCE_ARTIFACTS,),
        required_blocks=(BLOCK_SOURCE_ARTIFACTS,),
    ),
    EventClassSpec(
        name=CLASS_RUN_RECORDED,
        family=FAMILY_BASE,
        operation_id=OPERATION_ID_REFUSED,
        authority_schemes=(SCHEME_RUN_SPEC,),
        projection_mode=MODE_BLOCK_PROJECTION,
        permitted_blocks=(
            BLOCK_RUN,
            BLOCK_SUBJECT,
            BLOCK_SUBJECT_SNAPSHOT,
            BLOCK_CAMPAIGN,
            BLOCK_OBSERVATIONS,
            BLOCK_DEVICE,
        ),
        required_blocks=(BLOCK_RUN,),
    ),
    EventClassSpec(
        name=CLASS_INTERPRETATION_ADDED,
        family=FAMILY_BASE,
        operation_id=OPERATION_ID_REQUIRED,
        authority_schemes=(SCHEME_OPERATOR, SCHEME_TRIANGLE, SCHEME_MK, SCHEME_LEGACY),
        projection_mode=MODE_BLOCK_PROJECTION,
        permitted_blocks=(BLOCK_OVERLAY,),
        required_blocks=(BLOCK_OVERLAY,),
        # An identity migration is an additional reading of the same historical identity,
        # which is why it rides here and does not supersede what it reinterprets.
        overlay_kinds=(OVERLAY_IDENTITY_MIGRATION,),
    ),
    EventClassSpec(
        name=CLASS_RECLASSIFICATION_AUTHORIZED,
        family=FAMILY_BASE,
        operation_id=OPERATION_ID_REQUIRED,
        authority_schemes=(SCHEME_TRIANGLE, SCHEME_OPERATOR, SCHEME_MK, SCHEME_LEGACY),
        projection_mode=MODE_BLOCK_PROJECTION,
        permitted_blocks=(BLOCK_OVERLAY,),
        required_blocks=(BLOCK_OVERLAY,),
        overlay_kinds=(OVERLAY_RECLASSIFICATION,),
    ),
    EventClassSpec(
        name=CLASS_CAMPAIGN_COLUMN_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="campaign_preparation_v1",
        projection_table="campaign_columns",
        projection_fields=(
            "column_id", "record_digest", "column_schema_version", "supersedes", "pass_kind",
            "parent_column_id", "platform_class", "runtime_family", "baseline_runtime_version",
            "baseline_image_digest", "column_verdict", "opened_at",
        ),
    ),
    EventClassSpec(
        name=CLASS_CANDIDATE_DECISION_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="campaign_preparation_v1",
        projection_table="campaign_candidate_decisions",
        projection_fields=(
            "candidate_decision_id", "record_digest", "candidate_decision_schema_version",
            "supersedes", "column_id", "platform_class", "profile_variant", "decision",
        ),
    ),
    EventClassSpec(
        name=CLASS_CAMPAIGN_CELL_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="campaign_cell_v1",
        projection_table="campaign_cells",
        projection_fields=(
            "cell_id", "record_digest", "cell_schema_version", "supersedes", "column_id",
            "candidate_decision_id", "runtime_target", "profile_variant", "verdict",
        ),
    ),
    EventClassSpec(
        name=CLASS_HYPOTHESIS_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="hypothesis_v1",
        projection_table="campaign_hypotheses",
        projection_fields=(
            "hypothesis_id", "record_digest", "hypothesis_schema_version", "supersedes",
            "cell_id", "ordinal", "failure_class", "startup_profile_hash",
        ),
    ),
    EventClassSpec(
        name=CLASS_HYPOTHESIS_AUTHORIZATION_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="hypothesis_v1",
        projection_table="campaign_hypothesis_authorizations",
        projection_fields=(
            "hypothesis_authorization_id", "record_digest", "authorization_schema_version",
            "supersedes",
            "hypothesis_id", "hypothesis_ref", "cell_id", "startup_profile_hash",
            "authorized_at",
        ),
    ),
    EventClassSpec(
        name=CLASS_HYPOTHESIS_ATTEMPT_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="hypothesis_attempt_v1",
        projection_table="campaign_attempts",
        projection_fields=(
            "attempt_event_id", "record_digest", "attempt_event_schema_version", "cell_id",
            "run_event_id", "hypothesis_id", "profile_record_id", "startup_profile_hash",
            "ordinal", "disposition", "failure_class", "occurred_at",
        ),
    ),
    EventClassSpec(
        name=CLASS_WINDOW_HANDOFF_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="window_handoff_v1",
        projection_table="campaign_handoffs",
        projection_fields=(
            "record_digest", "handoff_id", "handoff_schema_version", "column_id", "cell_id",
            "candidate_decision_id", "active_hypothesis_id", "profile_record_id",
            "startup_profile_hash", "catalog_binding_ref", "device_descriptor_ref", "visit",
        ),
    ),
    EventClassSpec(
        name=CLASS_LAUNCH_ADMISSION_SEALED,
        **_CAMPAIGN_RECORD,
        contract_module="launch_admission_v1",
        projection_table="campaign_launch_admissions",
        projection_fields=(
            "window_handoff_record_digest", "record_digest", "admission_schema_version",
            "cell_id", "visit", "catalog_resolution_event_ref", "descriptor_event_ref",
            "observation_event_ref", "requested_by_authority_ref", "computed_by",
            "artifact_generation_admissible", "live_start_admissible", "refusal_reasons",
            "computed_at",
        ),
    ),
    EventClassSpec(
        name=CLASS_CAMPAIGN_COMMAND_ACCEPTED,
        **_CAMPAIGN_COMMAND,
        projection_table="campaign_commands_accepted",
        projection_fields=(
            "command_id", "command_digest", "command_schema_version", "command_type",
            "target_kind", "target_id", "authority_ref", "preconditions", "accepted_at",
        ),
    ),
    EventClassSpec(
        name=CLASS_CAMPAIGN_COMMAND_TERMINATED,
        **_CAMPAIGN_COMMAND,
        projection_table="campaign_commands_terminated",
        projection_fields=(
            "command_id", "accepted_event_ref", "outcome", "refusal_reason", "produced",
            "terminated_at",
        ),
    ),
)


def _index_specs(specs: tuple[EventClassSpec, ...]) -> dict[str, EventClassSpec]:
    """A repeated name would make one class two declarations, which nothing downstream
    could detect: the derived dict would silently keep the last."""
    index: dict[str, EventClassSpec] = {}
    for spec in specs:
        if spec.name in index:
            raise EventContractError(f"{spec.name} is declared twice in EVENT_SPECS")
        index[spec.name] = spec
    return index


SPEC_BY_CLASS = _index_specs(EVENT_SPECS)


def _names(**match) -> tuple[str, ...]:
    return tuple(
        spec.name
        for spec in EVENT_SPECS
        if all(getattr(spec, field) == value for field, value in match.items())
    )


EVENT_CLASSES = tuple(spec.name for spec in EVENT_SPECS)
CAMPAIGN_RECORD_CLASSES = _names(family=FAMILY_CAMPAIGN_RECORD)
CAMPAIGN_COMMAND_CLASSES = _names(family=FAMILY_CAMPAIGN_COMMAND)
CAMPAIGN_CLASSES = CAMPAIGN_RECORD_CLASSES + CAMPAIGN_COMMAND_CLASSES

OPERATION_ID_FORBIDDEN = frozenset(_names(operation_id=OPERATION_ID_REFUSED))
OPERATION_ID_MANDATORY = frozenset(_names(operation_id=OPERATION_ID_REQUIRED))

AUTHORITY_MATRIX: dict[str, tuple[str, ...]] = {
    spec.name: spec.authority_schemes for spec in EVENT_SPECS
}
SENTINEL_AUTHORIZED_CLASSES = frozenset(_names(sentinel_authorized=True))

PERMITTED_BLOCKS: dict[str, tuple[str, ...]] = {
    spec.name: spec.permitted_blocks for spec in EVENT_SPECS
}
# Absent, not empty: `validate_payload` reads this with `.get`, and a class with nothing
# required must not be a key that says it requires nothing.
REQUIRED_BLOCKS: dict[str, tuple[str, ...]] = {
    spec.name: spec.required_blocks for spec in EVENT_SPECS if spec.required_blocks
}
OVERLAY_KINDS_BY_CLASS: dict[str, tuple[str, ...]] = {
    spec.name: spec.overlay_kinds for spec in EVENT_SPECS if spec.overlay_kinds
}

# Recorded for the AP that will decide what to do about it. Nothing reads this to gate.
CLASSES_WITHOUT_PRODUCER = frozenset(_names(producer=PRODUCER_ABSENT))

_HEX_DIGEST_RE = re.compile(rf"\A{_HEX64}\Z")
_OPERATION_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")


# ==========================================================================
# Canonicalization
# ==========================================================================


def reject_nulls(value: object, path: str = "$") -> None:
    """Omit-absent: an absent field is absent, never a null placeholder."""
    if value is None:
        raise EventContractError(
            f"{path} is null; an absent field is omitted, never serialized as null"
        )
    if isinstance(value, dict):
        for key, item in value.items():
            reject_nulls(item, f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            reject_nulls(item, f"{path}[{index}]")


def payload_admits_nulls(event_class: str | None) -> bool:
    """A sealed campaign record has a closed field set in which null is a stated value --
    `supersedes: None` says "this is a root" -- so its own contract owns the null rule."""
    return event_class in CAMPAIGN_CLASSES


def canonical_payload_bytes(payload: object, event_class: str | None = None) -> bytes:
    """The one canonical form: `identity.canonical_bytes` plus the omit-absent rule."""
    if not isinstance(payload, dict):
        raise EventContractError(
            f"payload must be a mapping, got {type(payload).__name__}"
        )
    if not payload_admits_nulls(event_class):
        reject_nulls(payload, "payload")
    try:
        return canonical_bytes(payload)
    except CanonicalizationError as exc:
        raise EventContractError(f"payload is not canonicalizable: {exc}") from exc


def compute_payload_digest(payload: object, event_class: str | None = None) -> str:
    return hashlib.sha256(canonical_payload_bytes(payload, event_class)).hexdigest()


def compute_event_digest(
    *,
    event_class: str,
    event_schema_version: int,
    authority_ref: str,
    payload_digest: str,
    supersedes_event_ref: str | None = None,
    operation_id: str | None = None,
) -> str:
    """The semantic envelope digest. Absent optional fields are omitted, not nulled."""
    envelope: dict[str, Any] = {
        "event_class": event_class,
        "event_schema_version": event_schema_version,
        "authority_ref": authority_ref,
        "payload_digest": payload_digest,
    }
    if supersedes_event_ref is not None:
        envelope["supersedes_event_ref"] = supersedes_event_ref
    if operation_id is not None:
        envelope["operation_id"] = operation_id
    return hashlib.sha256(canonical_bytes(envelope)).hexdigest()


# ==========================================================================
# Field validation
# ==========================================================================


def validate_event_class(value: object) -> str:
    if value not in EVENT_CLASSES:
        raise EventContractError(
            f"unknown event_class {value!r}; the ledger knows {EVENT_CLASSES}"
        )
    return str(value)


def validate_event_schema_version(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise EventContractError(
            f"event_schema_version must be an int >= 1, got {value!r}"
        )
    return value


def validate_digest_ref(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not _HEX_DIGEST_RE.fullmatch(value):
        raise EventContractError(
            f"{label} must be {DIGEST_LENGTH} lowercase hex chars, got {value!r}"
        )
    return value


def normalize_authority_ref(value: object) -> str:
    """Fold surrounding whitespace and the scheme's case; everything else is validated
    to a single accepted spelling rather than transformed into one."""
    if not isinstance(value, str):
        raise EventContractError(
            f"authority_ref must be str, got {type(value).__name__}"
        )
    raw = value.strip()
    if not raw:
        raise EventContractError("authority_ref must not be empty")
    if raw.upper() == AUTHORITY_OPERATOR_INTERIM:
        return AUTHORITY_OPERATOR_INTERIM
    scheme, separator, body = raw.partition(":")
    if not separator:
        raise EventContractError(
            f"authority_ref must be '<scheme>:<ref>' or {AUTHORITY_OPERATOR_INTERIM}, "
            f"got {value!r}"
        )
    scheme = scheme.lower()
    if scheme not in _AUTHORITY_BODY:
        raise EventContractError(
            f"unknown authority scheme {scheme!r}; known schemes are {AUTHORITY_SCHEMES}"
        )
    # A body that only repeats its scheme names no authority at all.
    if body.strip().lower() == scheme:
        raise EventContractError(
            f"authority_ref {value!r} is a placeholder: the body repeats the scheme "
            f"instead of naming who or what authorized this"
        )
    if not _AUTHORITY_BODY[scheme].fullmatch(body):
        raise EventContractError(
            f"malformed {scheme} authority_ref body {body!r}"
        )
    return f"{scheme}:{body}"


def authority_scheme(normalized: str) -> str:
    """The scheme of an already-normalized ref; the sentinel is its own scheme."""
    if normalized == AUTHORITY_OPERATOR_INTERIM:
        return AUTHORITY_OPERATOR_INTERIM
    return normalized.partition(":")[0]


def validate_authority_ref(event_class: str, value: object) -> str:
    """Normalize, then check the class may be authorized by that authority."""
    normalized = normalize_authority_ref(value)
    scheme = authority_scheme(normalized)
    if scheme == AUTHORITY_OPERATOR_INTERIM:
        if event_class not in SENTINEL_AUTHORIZED_CLASSES:
            raise EventContractError(
                f"{event_class} may not be authorized by {AUTHORITY_OPERATOR_INTERIM}; "
                f"allowed schemes: {AUTHORITY_MATRIX[event_class]}"
            )
        return normalized
    allowed = AUTHORITY_MATRIX[event_class]
    if scheme not in allowed:
        raise EventContractError(
            f"{event_class} may not be authorized by a {scheme!r} ref; "
            f"allowed schemes: {allowed}"
        )
    return normalized


def validate_operation_id(event_class: str, value: object) -> str | None:
    """The identity matrix: forbidden for content-identified classes, mandatory for
    decision classes, and never generated here."""
    if event_class in OPERATION_ID_FORBIDDEN:
        if value is not None:
            raise EventContractError(
                f"{event_class} must not carry an operation_id: its identity is the "
                f"payload's own digests, so a re-ingest has to reproduce it"
            )
        return None
    if value is None:
        raise EventContractError(
            f"{event_class} requires a caller-supplied operation_id: two content-equal "
            f"decisions are two decisions"
        )
    if not isinstance(value, str) or not _OPERATION_ID_RE.fullmatch(value):
        raise EventContractError(f"malformed operation_id {value!r}")
    return value


def validate_payload(event_class: str, payload: object) -> dict:
    """Reserved block keys must be permitted for the class and required ones present.
    Every other key is class payload this module deliberately does not police."""
    if not isinstance(payload, dict):
        raise EventContractError(
            f"payload must be a mapping, got {type(payload).__name__}"
        )
    if not payload_admits_nulls(event_class):
        reject_nulls(payload, "payload")

    permitted = PERMITTED_BLOCKS[event_class]
    present = [name for name in PROJECTION_BLOCKS if name in payload]
    forbidden = [name for name in present if name not in permitted]
    if forbidden:
        raise EventContractError(
            f"{event_class} may not carry projection block(s) {', '.join(forbidden)}; "
            f"permitted: {permitted or '(none)'}"
        )
    missing = [name for name in REQUIRED_BLOCKS.get(event_class, ()) if name not in payload]
    if missing:
        raise EventContractError(
            f"{event_class} requires projection block(s) {', '.join(missing)}"
        )

    for name in present:
        block = payload[name]
        if name in LIST_BLOCKS:
            if not isinstance(block, list) or not block:
                raise EventContractError(
                    f"payload.{name} must be a non-empty list of mappings"
                )
            for index, entry in enumerate(block):
                if not isinstance(entry, dict):
                    raise EventContractError(
                        f"payload.{name}[{index}] must be a mapping, "
                        f"got {type(entry).__name__}"
                    )
        elif not isinstance(block, dict) or not block:
            raise EventContractError(f"payload.{name} must be a non-empty mapping")
    return payload


# ==========================================================================
# The event
# ==========================================================================


@dataclass(frozen=True)
class LedgerEvent:
    """A validated, identity-bearing event. Carries no recording metadata: `recorded_at`
    and `ledger_seq` are assigned at append and are not part of what this object is."""

    event_class: str
    event_schema_version: int
    authority_ref: str
    payload: dict
    payload_digest: str
    event_digest: str
    supersedes_event_ref: str | None = None
    operation_id: str | None = None

    @property
    def canonical_payload(self) -> bytes:
        return canonical_payload_bytes(self.payload, self.event_class)

    def blocks(self) -> dict[str, Any]:
        """The reserved projection blocks this event carries, in declaration order."""
        return {name: self.payload[name] for name in PROJECTION_BLOCKS if name in self.payload}


def build_event(
    *,
    event_class: str,
    authority_ref: object,
    payload: object,
    event_schema_version: int = EVENT_SCHEMA_VERSION,
    supersedes_event_ref: object | None = None,
    operation_id: object | None = None,
) -> LedgerEvent:
    """Validate every field, then derive both digests. The only way to make an event."""
    event_class = validate_event_class(event_class)
    version = validate_event_schema_version(event_schema_version)
    authority = validate_authority_ref(event_class, authority_ref)
    operation = validate_operation_id(event_class, operation_id)
    supersedes = (
        None
        if supersedes_event_ref is None
        else validate_digest_ref(supersedes_event_ref, label="supersedes_event_ref")
    )
    body = validate_payload(event_class, payload)

    payload_digest = compute_payload_digest(body, event_class)
    event_digest = compute_event_digest(
        event_class=event_class,
        event_schema_version=version,
        authority_ref=authority,
        payload_digest=payload_digest,
        supersedes_event_ref=supersedes,
        operation_id=operation,
    )
    return LedgerEvent(
        event_class=event_class,
        event_schema_version=version,
        authority_ref=authority,
        payload=body,
        payload_digest=payload_digest,
        event_digest=event_digest,
        supersedes_event_ref=supersedes,
        operation_id=operation,
    )


@dataclass(frozen=True)
class StoredEvent:
    """An event as the ledger holds it, recording metadata included."""

    ledger_seq: int
    event_digest: str
    payload_digest: str
    event_class: str
    event_schema_version: int
    authority_ref: str
    supersedes_event_ref: str | None
    operation_id: str | None
    payload: dict
    recorded_at: str


def verify_stored_identity(stored: StoredEvent) -> None:
    """Recompute both digests from the stored fields. A stored row whose identity does not
    reproduce is corruption, not a stale reading."""
    payload_digest = compute_payload_digest(stored.payload, stored.event_class)
    if payload_digest != stored.payload_digest:
        raise EventContractError(
            f"ledger_seq {stored.ledger_seq}: payload_digest {stored.payload_digest} "
            f"does not reproduce from the stored payload (got {payload_digest})"
        )
    event_digest = compute_event_digest(
        event_class=stored.event_class,
        event_schema_version=stored.event_schema_version,
        authority_ref=stored.authority_ref,
        payload_digest=payload_digest,
        supersedes_event_ref=stored.supersedes_event_ref,
        operation_id=stored.operation_id,
    )
    if event_digest != stored.event_digest:
        raise EventContractError(
            f"ledger_seq {stored.ledger_seq}: event_digest {stored.event_digest} "
            f"does not reproduce from the stored envelope (got {event_digest})"
        )
