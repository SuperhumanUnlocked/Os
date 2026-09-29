# ---
# Header_Standard: "V1.4"
# Title: "File-Access ToolSet Input Constraints"
# DocType: "Code"
# CodeType: "Contract"
# System: "Gepetto"
# Component: "Gepetto.EC.Contracts.Domains.FileOps"
# FilePath: "Gepetto/EC/contracts/domains/fileops.py"
# Layer: "Contract"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Single authoritative declaration of the model-facing INPUT constraint
#   VALUES for the file_access ToolSet: MAX_DEPTH, MAX_RESULTS, CONTEXT_LINES,
#   PATHS_LEN, LINES. Relocated from file_service/bounds.py:35-39 (D5) --
#   bounds.py now re-exports these, so every existing consumer resolves the
#   identical value and S1 keeps enforcing them. Each constraint is declared in
#   facet-model terms (facet name + subject + inclusive min/max) so AP-3 can
#   reference it from the catalog. Values ONLY: the meta-model lives in
#   facet_model, which stays free of domain constants. stdlib-only leaf:
#   imports no Gepetto module -- contracts -> file_service is forbidden.
#   S1 OUTPUT/safety caps (byte ceilings, scan guards) are NOT here; they are
#   not model-facing input constraints and stay in bounds.py. Also declares the
#   typed refusal REASONS of the stale-safe edit surface (BL-084 AP-1) and of
#   the governed Move surface (AP-3), plus the exact data payload each may
#   carry and the two-endpoint vocabulary Move's reasons name. Declares the
#   ReductionEvent output vocabulary (BL-128) a reduced result carries.
# DocID: "bl122-domain-fileops-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Model-facing input constraints for the file_access ToolSet.

What belongs here
-----------------
A value is an INPUT CONSTRAINT if a caller can violate it by choosing a
parameter value, and the system answers by REJECTING the call. Those are
model-facing: the model needs them declared to stay inside them, so they are
contract truth and live here.

A value is an OUTPUT / SAFETY cap if it bounds what the system produces or
how much work it does, regardless of what the caller asked for. Those are
not model-facing and stay in ``file_service/bounds.py``:
``DEFAULT_BYTE_CEILING`` and ``BATCH_BYTE_CEILING`` (read-output budgets) and
``MAX_SCANNED_ENTRIES`` (an internal scan-explosion guard, not a request
parameter). Do not migrate them here.

Direction of dependency (D5)
----------------------------
``bounds.py`` imports from this module; this module imports nothing from
Gepetto at all. The declaration is the contract, the runtime consumes it --
never the reverse. Keeping this a stdlib-only leaf is what makes that
mechanical rather than a matter of discipline.

Facet association
-----------------
Each constraint names the ``facet_model`` facet that expresses it, as a
STRING. This module deliberately does not import ``facet_model``: the leaf
property above is worth more than a symbol reference, and the repo already
binds cross-module agreement in tests (as ``capability_manifest`` does against
the M2 action registry). ``test_domain_fileops`` asserts every name here
resolves in ``facet_model``.

Every constraint maps to a facet as of model v1.2: ``PATHS_LEN`` bounds the
LENGTH OF A LIST and now carries ``array_length_bounds``
(``minItems``/``maxItems``), the facet added for it in AP-3. AP-2 had recorded
it as ``UNMAPPED_FACET`` rather than mis-file it under the string-length
facet. The sentinel and ``unmapped_constraints()`` stay as the mechanism that
keeps the next such gap queryable instead of silent; they are simply empty
today, which the tests assert.

Value sets
----------
``FIND_TYPE`` declares the closed value domain for ``access_find.type``. Like
the constraints it is authoritative here and imported by the catalog, so the
enum has exactly one source. Its runtime counterpart (an imperative tuple in
``mcp_adapter.handle_find`` and a pydantic ``Literal`` in the HTTP model) is
NOT yet sourced from here -- AP-5 aligns it; the values are verified equal by
test in the meantime.
"""

from __future__ import annotations

from dataclasses import dataclass

# The ToolSet these constraints scope to (matches
# capability_manifest.TOOLSET_FILE_ACCESS; agreement is test-asserted, not
# imported -- this module stays a leaf).
TOOLSET = "file_access"

# What the min/max apply TO. Each maps to a different facet, because the
# dialect spells each differently (minimum / minLength / minItems).
VALUE_RANGE = "value_range"              # bounds the parameter's own value
STRING_LENGTH = "string_length"          # bounds a string's character count
COLLECTION_LENGTH = "collection_length"  # bounds how many elements it carries
SUBJECTS: frozenset[str] = frozenset({VALUE_RANGE, STRING_LENGTH, COLLECTION_LENGTH})

# An open-ended bound: declared on one side only. NOT the same as "no
# constraint" -- QUERY_LEN has a real, enforced lower bound and genuinely no
# upper one, and inventing a ceiling to fill the slot would be authoring a
# limit no runtime enforces.
UNBOUNDED: None = None

# No facet in the current meta-model expresses this constraint. Explicit, so
# the gap is queryable (see unmapped_constraints()) rather than silent.
UNMAPPED_FACET = ""


@dataclass(frozen=True, slots=True)
class InputConstraint:
    """One model-facing input constraint: inclusive [minimum, maximum].

    `name` is the constraint's contract name -- the same token
    capability_manifest._BOUNDS_KEYS references and bounds.py re-exports.
    `facet` is the facet_model facet name expressing it, or UNMAPPED_FACET.

    Either bound may be UNBOUNDED (None) for an open-ended constraint; a
    consumer must then emit/enforce only the side that is declared.
    """

    name: str
    parameter: str
    facet: str
    subject: str
    minimum: int | None
    maximum: int | None
    summary: str

    @property
    def as_range(self) -> tuple[int | None, int | None]:
        """The (low, high) pair, the shape every current consumer reads."""
        return (self.minimum, self.maximum)


# --- the declarations (single authoritative source) -------------------------
#
# Values relocated verbatim from file_service/bounds.py:35-39. Changing a
# number here is a deliberate contract change: it moves the reject/accept
# boundary the adapters enforce AND (from AP-3) the limit the catalog declares.
CONSTRAINTS: tuple[InputConstraint, ...] = (
    InputConstraint(
        name="MAX_DEPTH",
        parameter="max_depth",
        facet="numeric_bounds",
        subject=VALUE_RANGE,
        minimum=0,
        maximum=10,
        summary="Directory-tree recursion depth for access_tree.",
    ),
    InputConstraint(
        name="MAX_RESULTS",
        parameter="max_results",
        facet="numeric_bounds",
        subject=VALUE_RANGE,
        minimum=1,
        maximum=100,
        summary="Result cap for access_search_content and access_find.",
    ),
    InputConstraint(
        name="CONTEXT_LINES",
        parameter="context_lines",
        facet="numeric_bounds",
        subject=VALUE_RANGE,
        minimum=0,
        maximum=10,
        summary="Lines of context around each access_search_content hit.",
    ),
    InputConstraint(
        name="PATHS_LEN",
        parameter="paths",
        facet="array_length_bounds",
        subject=COLLECTION_LENGTH,
        minimum=1,
        maximum=50,
        summary="How many paths one access_read_multi batch may request.",
    ),
    InputConstraint(
        # PM ruling 2026-08-07 on the AP-3 finding: the min-1 rule HTTP was
        # enforcing locally is contract truth, so it is declared here and both
        # transports now enforce it. Open-ended above: no runtime caps query
        # length, and declaring a ceiling would invent an unenforced limit.
        name="QUERY_LEN",
        parameter="query",
        facet="string_length_bounds",
        subject=STRING_LENGTH,
        minimum=1,
        maximum=UNBOUNDED,
        summary="Length of the access_search_content query string.",
    ),
    InputConstraint(
        name="LINES",
        parameter="lines",
        facet="numeric_bounds",
        subject=VALUE_RANGE,
        minimum=1,
        maximum=500,
        summary="Line count for the preview/tail/read_multi read families.",
    ),
    InputConstraint(
        # BL-084 AP-1. access_edit_range's base token is a sha256 digest in
        # lowercase hex, so its LENGTH is exactly 64 -- both bounds, not a
        # range. Declared here so the 64 has one source that the catalog
        # schema, the MCP projection and file_ops' validator all resolve.
        #
        # The alphabet half of the rule ([0-9a-f]) is the `pattern` facet,
        # which the meta-model declares but no projection sources yet (see
        # capability_manifest._EMITTED_CONSTRAINT_KEYWORDS). It is enforced at
        # runtime -- a non-hex base is refused as stale_base -- and stated in
        # the parameter description. SHA256_HEX_PATTERN below is that rule's
        # single source; wiring it onto the wire as a facet is a separate change
        # to the projection layer.
        name="BASE_SHA256_LEN",
        parameter="base_sha256",
        facet="string_length_bounds",
        subject=STRING_LENGTH,
        minimum=64,
        maximum=64,
        summary="Length of the access_edit_range base_sha256 token (sha256 hex).",
    ),
)

# The admissibility rule for a base token, in JSON-Schema regex spelling.
# `re.compile(...).fullmatch(value)` is the Python reading: the anchors are
# redundant under fullmatch but keep the string valid as a `pattern` facet the
# day a projection sources one.
SHA256_HEX_PATTERN = "^[0-9a-f]{64}$"


def _build_index() -> dict[str, InputConstraint]:
    """Index CONSTRAINTS by name, asserting well-formedness at import."""
    index: dict[str, InputConstraint] = {}
    for c in CONSTRAINTS:
        if not c.name or not c.name.strip():
            raise ValueError(f"fileops domain: blank constraint name in {c!r}")
        if c.name in index:
            raise ValueError(f"fileops domain: duplicate constraint {c.name!r}")
        if not c.parameter or not c.parameter.strip():
            raise ValueError(f"fileops domain: {c.name!r} names no parameter")
        if c.subject not in SUBJECTS:
            raise ValueError(
                f"fileops domain: {c.name!r} subject {c.subject!r} not in {sorted(SUBJECTS)}"
            )
        if c.minimum is None and c.maximum is None:
            raise ValueError(f"fileops domain: {c.name!r} declares neither bound")
        if c.minimum is not None and c.maximum is not None and c.minimum > c.maximum:
            raise ValueError(
                f"fileops domain: {c.name!r} has an inverted range "
                f"({c.minimum} > {c.maximum})"
            )
        if not c.summary.strip():
            raise ValueError(f"fileops domain: {c.name!r} has no summary")
        index[c.name] = c
    return index


CONSTRAINT_BY_NAME: dict[str, InputConstraint] = _build_index()
CONSTRAINT_NAMES: tuple[str, ...] = tuple(c.name for c in CONSTRAINTS)


def constraint(name: str) -> InputConstraint:
    """The InputConstraint by contract name. Unknown name -> ValueError."""
    try:
        return CONSTRAINT_BY_NAME[name]
    except KeyError:
        raise ValueError(
            f"unknown input constraint {name!r}; the {TOOLSET} domain declares "
            f"{list(CONSTRAINT_NAMES)}"
        ) from None


def unmapped_constraints() -> tuple[InputConstraint, ...]:
    """Constraints with no facet in the current meta-model (AP-3 input)."""
    return tuple(c for c in CONSTRAINTS if c.facet == UNMAPPED_FACET)


@dataclass(frozen=True, slots=True)
class ValueSet:
    """One closed value domain -- the declaration behind an `enum` facet.

    `values` is ordered and is the exact object the catalog embeds, so there
    is one source for the set and no re-typed copy to drift.
    """

    name: str
    parameter: str
    facet: str
    values: tuple[str, ...]
    summary: str


FIND_TYPE = ValueSet(
    name="FIND_TYPE",
    parameter="type",
    facet="enum",
    values=("any", "file", "directory"),
    summary="Entry kinds access_find may filter its results to.",
)

VALUE_SETS: tuple[ValueSet, ...] = (FIND_TYPE,)


# --- entry-type vocabulary: the two roles, stated ---------------------------
#
# The file_access ToolSet uses one entry-type vocabulary in TWO roles, and the
# roles do NOT cover the same words:
#
#   INPUT (filter)  -- FIND_TYPE above. The closed enum access_find.type
#                      accepts: any | file | directory. `any` is a wildcard,
#                      meaningful only as a filter -- no entry is ever
#                      LABELLED "any".
#   OUTPUT (label)  -- what list/stat/tree put in an entry's `type` field:
#                      file | directory | ENTRY_TYPE_OTHER.
#
# ENTRY_TYPE_OTHER is therefore OUTPUT-ONLY and deliberately NOT a member of
# FIND_TYPE: stat emits it for an entry that is neither a regular file nor a
# directory (socket, device, dangling symlink), and no caller can filter for
# it -- access_find accepts only the three words above. It lives here, beside
# the enum, so the whole vocabulary has one home and file_ops holds no
# literal; it is kept OUT of FIND_TYPE.values so it can never leak into the
# projected `enum` facet and become falsely filterable.
#
# Promoting it to a filterable value would be a contract change: a new
# FIND_TYPE member, a MODEL_VERSION-visible enum widening, and matching
# runtime/HTTP acceptance. It is not one today.
ENTRY_TYPE_OTHER = "other"


# --- default traversal exclusions -------------------------------------------
#
# Directory names search, tree and find skip unless the caller says otherwise
# (only access_tree exposes exclude_patterns, and an explicit list replaces this
# one whole). Exact names, not patterns. One source: the Catalog default and all
# three walks derive from it (BL-128 AP-7 added `.venv`, the venv spelling the
# repo itself uses).
DEFAULT_EXCLUDED_DIRS: tuple[str, ...] = (
    "__pycache__", ".git", "node_modules", "venv", ".venv",
)


def _check_value_sets() -> dict[str, ValueSet]:
    """Index VALUE_SETS by name, asserting well-formedness at import."""
    index: dict[str, ValueSet] = {}
    for vs in VALUE_SETS:
        if not vs.name or not vs.name.strip():
            raise ValueError(f"fileops domain: blank value-set name in {vs!r}")
        if vs.name in index:
            raise ValueError(f"fileops domain: duplicate value set {vs.name!r}")
        if not vs.values:
            raise ValueError(f"fileops domain: value set {vs.name!r} is empty")
        if len(set(vs.values)) != len(vs.values):
            raise ValueError(f"fileops domain: value set {vs.name!r} repeats a value")
        for v in vs.values:
            if not v or not v.strip():
                raise ValueError(f"fileops domain: blank value in {vs.name!r}")
        index[vs.name] = vs
    return index


VALUE_SET_BY_NAME: dict[str, ValueSet] = _check_value_sets()


def value_set(name: str) -> ValueSet:
    """The ValueSet by name. Unknown name -> ValueError."""
    try:
        return VALUE_SET_BY_NAME[name]
    except KeyError:
        raise ValueError(
            f"unknown value set {name!r}; the {TOOLSET} domain declares "
            f"{list(VALUE_SET_BY_NAME)}"
        ) from None


# --- typed refusal reasons for the stale-safe edit surface -----------------
#
# BL-084 AP-1 M6. Three refusals the edit surface can answer with, declared here
# for the same reason the input constraints are: the token AND the data it may
# carry are contract truth, and a producer that invents a fourth field or a
# consumer that reads one that was never promised is then a test failure rather
# than a surprise on the wire.
#
# These are REASON tokens, not FailureClass members. FailureClass is a closed
# taxonomy whose every member must be covered by MK's worker_policy.yaml
# loop-control table (LoopControlState.from_policy enforces it), so promoting one
# of these to a class is a governance change, not an EC one. They sit exactly
# where `edit_invalid` / `edit_validation_failed` already sit: explicit tokens
# projected by tool_failure_contract._ISSUE_TAXONOMY, carried inside the existing
# typed ValueError family until a router wires them through.
#
# `data_fields` is exhaustive and ordered. An empty tuple means the reason
# carries NO data -- for `stale_base` that is load-bearing, not an omission: the
# whole point of a base-token check is that a caller must have OBSERVED the
# current state to act on it. Echoing the current sha in the refusal would hand
# back the one value the check exists to demand, turning a stale write into a
# two-call retry loop that never re-reads the file.


@dataclass(frozen=True, slots=True)
class FailureReason:
    """One typed refusal token and the exact data payload it may carry."""

    name: str
    data_fields: tuple[str, ...]
    summary: str


STALE_BASE = FailureReason(
    name="stale_base",
    data_fields=(),
    summary=(
        "The caller's base_sha256 is absent, malformed, or does not identify the "
        "file's current bytes. Carries no data: the current sha is deliberately "
        "withheld so the caller must re-read rather than re-assert."
    ),
)

INVALID_RANGE = FailureReason(
    name="invalid_range",
    data_fields=("line_count",),
    summary=(
        "The requested 1-based inclusive line range is not within the file. "
        "Carries line_count so the caller can correct the range without a second "
        "read; an empty file (line_count 0) has no addressable range at all."
    ),
)

MIXED_NEWLINES = FailureReason(
    name="mixed_newlines",
    data_fields=(),
    summary=(
        "The target mixes line-terminator conventions, so an edit cannot be "
        "re-emitted without guessing per line. The file is left untouched."
    ),
)

# --- typed refusal reasons for the governed Move surface -------------------
#
# BL-084 AP-3 (D7). Same kind of declaration as the three above and for the same
# reason: the token AND the data it may carry are contract truth. Move differs
# from the edit surface in one way that shapes this whole group -- it has TWO
# endpoints, so a refusal that does not say WHICH endpoint failed is not
# actionable. That is what `endpoint` exists for, and it is the only data field
# any of these carries.
#
# The drift group (source_changed / destination_changed / destination_appeared)
# carries NO data, for STALE_BASE's reason turned around: Move's fingerprints
# are taken by the system, never supplied by the caller, so there is nothing a
# caller could echo back -- and reporting the new fingerprint would invite a
# caller to re-assert it rather than re-observe the endpoints.

# The two endpoints of a Move, as the `endpoint` data field spells them. One
# source for producer and consumer; file_ops and the WriteExecutor hold no
# literal.
ENDPOINT_SOURCE = "source"
ENDPOINT_DESTINATION = "destination"
# A failure that could not be attributed to either endpoint. Honest third
# value, not a default: Windows reports a sharing/permission failure for the
# operation, not per handle, and a probe that reproduces neither must say so
# rather than blame an endpoint at random.
ENDPOINT_UNKNOWN = "unknown"

SOURCE_IS_DESTINATION = FailureReason(
    name="source_is_destination",
    data_fields=(),
    summary=(
        "Source and destination name the same filesystem object (a hardlink, or "
        "the same path twice), so the move has no effect to perform. A "
        "case-only rename is NOT this: it is the one same-object move that is "
        "carried out."
    ),
)

DESTINATION_PARENT_MISSING = FailureReason(
    name="destination_parent_missing",
    data_fields=(),
    summary=(
        "The destination's parent directory does not exist. Move never creates "
        "directories: doing so would make one refusable operation into two "
        "mutations, only one of which the operator approved."
    ),
)

DESTINATION_EXISTS = FailureReason(
    name="destination_exists",
    data_fields=(),
    summary=(
        "A file already exists at the destination and overwrite was not "
        "requested. The no-clobber default; the caller chooses another "
        "destination or asks for the replacement explicitly."
    ),
)

DESTINATION_APPEARED = FailureReason(
    name="destination_appeared",
    data_fields=(),
    summary=(
        "The destination was absent when the move was authorized and exists at "
        "execution. Refused before mutation, and again by os.rename's own "
        "no-clobber if the two observations straddle the remaining TOCTOU "
        "window."
    ),
)

DESTINATION_CHANGED = FailureReason(
    name="destination_changed",
    data_fields=(),
    summary=(
        "The destination approved for replacement is no longer the object that "
        "was approved -- a different fingerprint, or gone (which would turn an "
        "approved replace into an unapproved create)."
    ),
)

SOURCE_CHANGED = FailureReason(
    name="source_changed",
    data_fields=(),
    summary=(
        "The source is no longer the object the move was authorized for -- a "
        "different fingerprint, or gone. Refused before mutation so a move "
        "never carries a file nobody approved."
    ),
)

CROSS_DEVICE = FailureReason(
    name="cross_device",
    data_fields=(),
    summary=(
        "The endpoints are on different volumes, so no native rename can move "
        "the file. Refused rather than emulated: a copy-then-delete is a "
        "different operation with a different failure model, and Move does not "
        "silently become one."
    ),
)

SYMLINK_ENDPOINT = FailureReason(
    name="symlink_endpoint",
    data_fields=("endpoint",),
    summary=(
        "The named endpoint's own leaf is a symlink or a junction. Rejected "
        "before the path is followed, because moving a link and moving what it "
        "points at are different operations and the caller named only one. "
        "Other Windows reparse tags (cloud placeholders, dedup) are not this "
        "and stay allowed."
    ),
)

UNSUPPORTED_PLATFORM = FailureReason(
    name="unsupported_platform",
    data_fields=("platform",),
    summary=(
        "Move is implemented on the native Windows rename/replace primitives "
        "only and the host is not Windows. Carries the observed platform; "
        "refused before any mutation, never emulated."
    ),
)

ENDPOINT_PERMISSION_DENIED = FailureReason(
    name="endpoint_permission_denied",
    data_fields=("endpoint",),
    summary=(
        "The named endpoint refused the operation on permission grounds "
        "(read-only attribute, ACL, or a denied replace). Endpoint-specific "
        "because a generic permission error cannot tell a caller which of two "
        "paths to fix."
    ),
)

ENDPOINT_SHARING_VIOLATION = FailureReason(
    name="endpoint_sharing_violation",
    data_fields=("endpoint",),
    summary=(
        "The named endpoint is held open by another process with a sharing "
        "mode that forbids the rename. Distinct from a permission failure: "
        "nothing about the caller's rights is wrong and the same call may "
        "succeed once the handle closes."
    ),
)

MOVE_FAILURE_REASONS: tuple[FailureReason, ...] = (
    SOURCE_IS_DESTINATION,
    DESTINATION_PARENT_MISSING,
    DESTINATION_EXISTS,
    DESTINATION_APPEARED,
    DESTINATION_CHANGED,
    SOURCE_CHANGED,
    CROSS_DEVICE,
    SYMLINK_ENDPOINT,
    UNSUPPORTED_PLATFORM,
    ENDPOINT_PERMISSION_DENIED,
    ENDPOINT_SHARING_VIOLATION,
)

EDIT_FAILURE_REASONS: tuple[FailureReason, ...] = (
    STALE_BASE,
    INVALID_RANGE,
    MIXED_NEWLINES,
)

FAILURE_REASONS: tuple[FailureReason, ...] = (
    EDIT_FAILURE_REASONS + MOVE_FAILURE_REASONS
)


def _index_failure_reasons() -> dict[str, FailureReason]:
    """Index FAILURE_REASONS by token, asserting well-formedness at import."""
    index: dict[str, FailureReason] = {}
    for r in FAILURE_REASONS:
        if not r.name or not r.name.strip():
            raise ValueError(f"fileops domain: blank failure reason in {r!r}")
        if r.name in index:
            raise ValueError(f"fileops domain: duplicate failure reason {r.name!r}")
        if len(set(r.data_fields)) != len(r.data_fields):
            raise ValueError(f"fileops domain: {r.name!r} repeats a data field")
        for field_name in r.data_fields:
            if not field_name or not field_name.strip():
                raise ValueError(f"fileops domain: {r.name!r} has a blank data field")
        if not r.summary.strip():
            raise ValueError(f"fileops domain: {r.name!r} has no summary")
        index[r.name] = r
    return index


FAILURE_REASON_BY_NAME: dict[str, FailureReason] = _index_failure_reasons()
FAILURE_REASON_NAMES: tuple[str, ...] = tuple(r.name for r in FAILURE_REASONS)


def failure_reason(name: str) -> FailureReason:
    """The FailureReason by token. Unknown token -> ValueError."""
    try:
        return FAILURE_REASON_BY_NAME[name]
    except KeyError:
        raise ValueError(
            f"unknown failure reason {name!r}; the {TOOLSET} domain declares "
            f"{list(FAILURE_REASON_NAMES)}"
        ) from None


# --- reduction events: what a result factually lost (BL-128 AP-2, D1) -------
#
# A successful read or collection result carries `reduction: {"events": [...]}`
# ONLY when information was actually reduced, and each event states one cut:
# who made it (stage), why (reason), and -- where known without extra work --
# in what unit, against which limit, how much was delivered and how much there
# was. Facts only: no continuation strategy and no prose. Guidance is derived
# by the Worker from these facts, never parsed out of text.
#
# An event requires evidence of omitted eligible information (D8): a cap that
# was merely reached is not a cut. Unknown optional values are OMITTED, never
# serialized as null, and events are listed in the order the cuts occurred.
#
# Deliberately NOT in CONSTRAINTS (these are output facts, not caller inputs)
# and NOT in FAILURE_REASONS (a reduced result is a success, not a refusal).

REDUCTION_KEY = "reduction"
REDUCTION_EVENTS_KEY = "events"

STAGE_TOOL = "tool"
STAGE_WORKER = "worker"
REDUCTION_STAGES: tuple[str, ...] = (STAGE_TOOL, STAGE_WORKER)

REASON_LINE_WINDOW = "line_window"
REASON_BYTE_LIMIT = "byte_limit"
REASON_RESULT_LIMIT = "result_limit"
REASON_ENTRY_LIMIT = "entry_limit"
REASON_DEPTH_LIMIT = "depth_limit"
REASON_SCAN_CEILING = "scan_ceiling"
REASON_WORKER_CHAR_BUDGET = "worker_char_budget"
REASON_WORKER_STRUCTURAL_BUDGET = "worker_structural_budget"
REDUCTION_REASONS: tuple[str, ...] = (
    REASON_LINE_WINDOW,
    REASON_BYTE_LIMIT,
    REASON_RESULT_LIMIT,
    REASON_ENTRY_LIMIT,
    REASON_DEPTH_LIMIT,
    REASON_SCAN_CEILING,
    REASON_WORKER_CHAR_BUDGET,
    REASON_WORKER_STRUCTURAL_BUDGET,
)

UNIT_LINES = "lines"
UNIT_BYTES = "bytes"
UNIT_MATCHES = "matches"
UNIT_ENTRIES = "entries"
UNIT_DEPTH = "depth"
UNIT_CHARS = "chars"
REDUCTION_UNITS: tuple[str, ...] = (
    UNIT_LINES, UNIT_BYTES, UNIT_MATCHES, UNIT_ENTRIES, UNIT_DEPTH, UNIT_CHARS,
)

# Wire order of an event's fields. The optional measurements follow the three
# vocabulary fields and appear only when set.
REDUCTION_EVENT_FIELDS: tuple[str, ...] = (
    "stage", "reason", "unit", "limit", "delivered", "available",
)


@dataclass(frozen=True, slots=True)
class ReductionEvent:
    """One factual reduction of a result. Validated at construction, so a
    producer cannot emit a token outside the vocabulary or a non-integer
    measurement."""

    stage: str
    reason: str
    unit: str | None = None
    limit: int | None = None
    delivered: int | None = None
    available: int | None = None

    def __post_init__(self) -> None:
        if self.stage not in REDUCTION_STAGES:
            raise ValueError(f"unknown reduction stage {self.stage!r}")
        if self.reason not in REDUCTION_REASONS:
            raise ValueError(f"unknown reduction reason {self.reason!r}")
        if self.unit is not None and self.unit not in REDUCTION_UNITS:
            raise ValueError(f"unknown reduction unit {self.unit!r}")
        for name in ("limit", "delivered", "available"):
            value = getattr(self, name)
            if value is None:
                continue
            # bool is an int subclass; a flag is not a measurement.
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(
                    f"reduction {name} must be a non-negative int, got {value!r}"
                )

    def to_wire(self) -> dict[str, str | int]:
        """The event as its wire object: unset optionals omitted, never null."""
        wire: dict[str, str | int] = {}
        for name in REDUCTION_EVENT_FIELDS:
            value = getattr(self, name)
            if value is not None:
                wire[name] = value
        return wire


def reduction_body(
    events: tuple[ReductionEvent, ...] | list[ReductionEvent],
) -> dict[str, list[dict[str, str | int]]] | None:
    """The `reduction` wire value for `events` in occurrence order, or None when
    nothing was reduced -- an unreduced result carries no `reduction` key."""
    if not events:
        return None
    return {REDUCTION_EVENTS_KEY: [event.to_wire() for event in events]}


def facet_names() -> frozenset[str]:
    """Every facet name referenced here -- the set the tests resolve."""
    return frozenset(
        [c.facet for c in CONSTRAINTS if c.facet != UNMAPPED_FACET]
        + [vs.facet for vs in VALUE_SETS]
    )


# --- re-export surface ------------------------------------------------------
#
# Plain (low, high) tuples under the contract names, derived from the
# declarations above -- NOT independently written literals. file_service/
# bounds.py re-exports exactly these, so every existing consumer
# (BOUNDS.LINES[0], `low, high = BOUNDS.MAX_DEPTH`, ...) keeps working
# unchanged and resolves an identical value.
FIND_TYPE_VALUES: tuple[str, ...] = FIND_TYPE.values


def _closed_range(name: str) -> tuple[int, int]:
    """`as_range` of a constraint that declares both ends (all five below)."""
    low, high = CONSTRAINT_BY_NAME[name].as_range
    assert low is not None and high is not None
    return (low, high)


MAX_DEPTH: tuple[int, int] = _closed_range("MAX_DEPTH")
MAX_RESULTS: tuple[int, int] = _closed_range("MAX_RESULTS")
CONTEXT_LINES: tuple[int, int] = _closed_range("CONTEXT_LINES")
PATHS_LEN: tuple[int, int] = _closed_range("PATHS_LEN")
LINES: tuple[int, int] = _closed_range("LINES")
