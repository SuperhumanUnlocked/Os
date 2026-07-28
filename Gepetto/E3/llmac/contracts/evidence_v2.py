# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Evidence Record v2"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.EvidenceV2"
# FilePath: "Gepetto/E3/llmac/contracts/evidence_v2.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Evidence Record v2 as a discriminated union of source, derived and coverage
#   assertions. Validates claims, authority, source locators, captures and structured
#   search, and computes the content-addressed record_id.
# Version: "0.1.0"
# DocID: "2745c02320d8584afabbcd1f384a23de956c313f493810ae14a1c8034df09d44"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Applicability", "E3.LlmacContracts.Targets", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Pure validation plus a reproducible record_id. Relations are hashed but only checked
for canonicalizability here; their shape and the graph belong to a later slice.
"""

from __future__ import annotations

import re
from datetime import datetime
from types import MappingProxyType

from Gepetto.E3.llmac.contracts.applicability import (
    ApplicabilityError,
    validate_applicability,
    validate_authority_id,
    validate_sha256_digest,
)
from Gepetto.E3.llmac.contracts.targets import TargetContractError
from Gepetto.E3.llmac.contracts.targets import definition as target_definition
from Gepetto.E3.llmac.contracts.vocabulary import (
    CONFIDENCES,
    EVIDENCE_TIERS,
    PROVENANCE_DERIVED,
    PROVENANCE_KINDS,
    SOURCE_CLASSES,
)
from Gepetto.E3.llmac.identity import CanonicalizationError, canonical_bytes, sha256_id, validate_id


class EvidenceContractError(ValueError):
    pass


RECORD_SCHEMA_VERSION = 2
RECORD_ID_FIELD = "record_id"

SOURCE_ASSERTION = "SOURCE_ASSERTION"
DERIVED_ASSERTION = "DERIVED_ASSERTION"
COVERAGE_REFERENCE = "COVERAGE_REFERENCE"
RECORD_KINDS = (SOURCE_ASSERTION, DERIVED_ASSERTION, COVERAGE_REFERENCE)

STATUS_FOUND = "FOUND"
STATUS_ABSENT_VERIFIED = "ABSENT_VERIFIED"
STATUS_SOURCE_NOT_APPLICABLE = "SOURCE_NOT_APPLICABLE"
STATUSES = (STATUS_FOUND, STATUS_ABSENT_VERIFIED, STATUS_SOURCE_NOT_APPLICABLE)

CLAIM_KINDS = ("FACT", "RECOMMENDATION", "REQUIREMENT", "PROHIBITION", "OBSERVATION", "DEFAULT")

# Every target value contract this module knows how to check a claim against. A new entry in
# the target registry must be added here too, or claims carrying it are refused.
HANDLED_VALUE_CONTRACTS = (
    "FRACTION",
    "POSITIVE_INT",
    "IDENTIFIER",
    "IDENTIFIER_SET",
    "BOOLEAN",
    "STRUCTURED",
)

# A derived constraint is variant B's whole purpose, so it cannot also be how a source
# assertion describes its own observation.
OBSERVATION_KINDS = tuple(kind for kind in PROVENANCE_KINDS if kind != PROVENANCE_DERIVED)

AUTHORITY_KINDS = (
    "PUBLISHER",
    "VENDOR",
    "PROJECT_MAINTAINER",
    "COMMUNITY_AUTHOR",
    "ISSUE_REPORTER",
    "LOCAL_OBSERVATION",
    "OPERATOR",
    "DERIVATION_RULE",
)

# Which ID namespace each actor kind may use. A maintainer identified by `device:` would be
# claiming an authority the namespace cannot carry.
AUTHORITY_NAMESPACES_BY_KIND = MappingProxyType({
    "PUBLISHER": ("org",),
    "VENDOR": ("org",),
    "PROJECT_MAINTAINER": ("project", "github"),
    "COMMUNITY_AUTHOR": ("github",),
    "ISSUE_REPORTER": ("github",),
    "LOCAL_OBSERVATION": ("device",),
    "OPERATOR": ("operator",),
    "DERIVATION_RULE": ("rule",),
})
AUTHORITY_FIELDS = ("kind", "id")

LOCATOR_TYPE_FIELD = "locator_type"
SPAN_FIELD = "span"
LOCATOR_VARIANTS = MappingProxyType({
    "hf_repo": MappingProxyType({"required": ("repo_id", "revision"), "optional": ("path_in_repo",)}),
    "container_image": MappingProxyType({"required": ("image_digest",), "optional": ("path_in_image",)}),
    "url_capture": MappingProxyType({"required": ("url", "source_version"), "optional": ()}),
    "generated_output": MappingProxyType(
        {"required": ("producer_image_digest", "argv", "stream"), "optional": ()}
    ),
})
_LOCATOR_OWNER = MappingProxyType({
    key: name
    for name, shape in LOCATOR_VARIANTS.items()
    for key in shape["required"] + shape["optional"]
})

SOURCE_VERSION_KINDS = ("COMMIT", "ETAG", "LAST_MODIFIED", "ISSUE_UPDATED_AT", "CAPTURE_ONLY")
SOURCE_VERSION_FIELDS = ("kind", "value")
OUTPUT_STREAMS = ("stdout", "stderr")

SPAN_KINDS = ("LINES", "TEXT_ANCHOR", "JSON_POINTER")
SPAN_FIELDS = ("kind", "start", "end", "value")

CAPTURE_FIELDS = ("sha256", "byte_length", "media_type", "captured_at", "raw_artifact_ref")

SEARCH_METHODS = ("EXACT_GREP", "REPOSITORY_SEARCH", "ISSUE_SEARCH", "DOC_TREE_SCAN", "INDEX_SCAN")
BOUNDARY_KINDS = (
    "HF_REPO",
    "GITHUB_REPOSITORY",
    "GITHUB_ISSUES",
    "CONTAINER_IMAGE",
    "DOC_TREE",
    "INDEX",
)
BOUNDARY_FIELDS = ("kind", "value")

# A method may only name a boundary it can actually search. EXACT_GREP is the one method
# that runs against any declared surface.
BOUNDARY_KINDS_BY_METHOD = MappingProxyType({
    "REPOSITORY_SEARCH": ("HF_REPO", "GITHUB_REPOSITORY"),
    "ISSUE_SEARCH": ("GITHUB_ISSUES",),
    "DOC_TREE_SCAN": ("CONTAINER_IMAGE", "DOC_TREE"),
    "INDEX_SCAN": ("INDEX",),
    "EXACT_GREP": BOUNDARY_KINDS,
})
SEARCH_FIELDS = (
    "method",
    "boundary",
    "queries",
    "searched_fields",
    "candidate_hit_count",
    "inspected_hit_count",
    "exclusions",
    "searched_at",
)
SEARCH_REQUIRED = tuple(name for name in SEARCH_FIELDS if name != "exclusions")

_ENVELOPE = ("record_schema_version", "record_kind", RECORD_ID_FIELD, "applicability", "relations")
_SOURCE_REQUIRED = _ENVELOPE + (
    "source_class",
    "source_locator",
    "source_capture",
    "authority",
    "status",
    "target_key",
    "observation_kind",
    "evidence_tier",
    "confidence",
)
_SOURCE_CONDITIONAL = ("claim", "excerpt", "search_scope", "reason")
_DERIVED_REQUIRED = _ENVELOPE + (
    "target_key",
    "claim",
    "derivation_rule",
    "rule_version",
    "input_record_ids",
    "confidence",
)
_COVERAGE_REQUIRED = _ENVELOPE + (
    "source_class",
    "covered_by_record_ids",
    "rationale",
    "transfer_claim",
)

_STATUS_DEMANDS = MappingProxyType({
    STATUS_FOUND: ("claim", "excerpt"),
    STATUS_ABSENT_VERIFIED: ("search_scope",),
    STATUS_SOURCE_NOT_APPLICABLE: ("reason",),
})

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+/-]*\Z")
_REPO_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_OWNER_REPO_RE = _REPO_ID_RE
_PINNED_REPO_RE = re.compile(
    r"\A[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*@[0-9a-f]{40}\Z"
)
_GIT_SHA_RE = re.compile(r"\A[0-9a-f]{40}\Z")
_HEX64_RE = re.compile(r"\A[0-9a-f]{64}\Z")
_MEDIA_TYPE_RE = re.compile(r"\A[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*\Z")
_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_URL_RE = re.compile(r"\Ahttps?://[A-Za-z0-9][A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*\Z")
# Leading underscore is legitimate: the evidence tree carries `_device-capture`. A leading
# dot is not, which keeps '.' and '..' unreachable by spelling as well as by segment check.
_PATH_SEGMENT_RE = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9._-]*\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise EvidenceContractError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_text(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_token(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value)),
        f"{label} must be a strict reference token, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_choice(value: object, allowed: tuple[str, ...], label: str) -> str:
    _require(value in allowed, f"{label} must be one of {allowed}, got {value!r}")
    return value  # type: ignore[return-value]


def _require_int(value: object, label: str) -> int:
    # bool is an int subclass; True as a count would canonicalize to a different byte form.
    _require(
        isinstance(value, int) and not isinstance(value, bool),
        f"{label} must be an int, got {type(value).__name__}",
    )
    return value  # type: ignore[return-value]


def _reject_unknown(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")


def _require_present(block: dict, names: tuple[str, ...], label: str) -> None:
    missing = [name for name in names if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_canonicalizable(value: object, label: str) -> object:
    try:
        canonical_bytes(value)
    except CanonicalizationError as exc:
        raise EvidenceContractError(f"{label} is not canonicalizable: {exc}") from exc
    return value


def _require_utc_timestamp(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise EvidenceContractError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
    return value  # type: ignore[return-value]


def _require_sorted_unique_ids(value: object, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        try:
            validate_id(entry)
        except Exception as exc:
            raise EvidenceContractError(f"{label}[{index}] is not a record id: {entry!r} ({exc})") from exc
    _require(len(set(value)) == len(value), f"{label} must not repeat a record id: {value!r}")  # type: ignore[arg-type]
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_ordered_strings(value: object, label: str, *, unique: bool, token: bool) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    _require(bool(value), f"{label} must not be empty")
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        if token:
            _require_token(entry, f"{label}[{index}]")
        else:
            _require_text(entry, f"{label}[{index}]")
    if unique:
        _require(len(set(value)) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _validate_relative_posix_path(value: object, label: str) -> str:
    """Shared shape check. Ownership stays with each caller; only the grammar is common."""
    _require_text(value, label)
    text = value  # type: ignore[assignment]
    _require("\\" not in text, f"{label} must use POSIX separators, got {text!r}")
    _require(not text.startswith("/"), f"{label} must be evidence-root-relative, got {text!r}")
    _require(
        not re.match(r"\A[A-Za-z]:", text),
        f"{label} must not carry a drive letter, got {text!r}",
    )
    segments = text.split("/")
    for segment in segments:
        _require(segment not in (".", ".."), f"{label} must not contain a '.' or '..' segment: {text!r}")
        _require(bool(segment), f"{label} must not contain an empty path segment: {text!r}")
        _require(
            bool(_PATH_SEGMENT_RE.fullmatch(segment)),
            f"{label} segment {segment!r} contains disallowed characters",
        )
    return text


def validate_raw_artifact_ref(value: object, label: str = "source_capture.raw_artifact_ref") -> str:
    """Evidence-root-relative POSIX reference. Traversal and drive-absolute forms are refused."""
    return _validate_relative_posix_path(value, label)


def validate_claim(value: object, target_key: object) -> dict:
    """The claim is the agent-consumable reading; its shape is fixed by the target."""
    block = _require_mapping(value, "claim")
    _reject_unknown(block, ("kind", "value", "unit"), "claim")
    _require_present(block, ("kind", "value"), "claim")
    _require_choice(block["kind"], CLAIM_KINDS, "claim.kind")
    if "unit" in block:
        _require_token(block["unit"], "claim.unit")

    try:
        definition = target_definition(target_key)
    except TargetContractError as exc:
        raise EvidenceContractError(f"target_key is not a registered target: {target_key!r} ({exc})") from exc

    contract = definition.value_contract
    claim_value = block["value"]
    if contract == "FRACTION":
        _require(
            isinstance(claim_value, (int, float)) and not isinstance(claim_value, bool),
            f"claim.value for {definition.key} must be numeric, got {type(claim_value).__name__}",
        )
        _require(
            0 <= claim_value <= 1,  # type: ignore[operator]
            f"claim.value for {definition.key} must be within 0..1, got {claim_value!r}",
        )
    elif contract == "POSITIVE_INT":
        _require_int(claim_value, f"claim.value for {definition.key}")
        _require(
            claim_value > 0,  # type: ignore[operator]
            f"claim.value for {definition.key} must be greater than 0, got {claim_value!r}",
        )
    elif contract == "IDENTIFIER":
        _require_token(claim_value, f"claim.value for {definition.key}")
    elif contract == "IDENTIFIER_SET":
        _require_ordered_strings(claim_value, f"claim.value for {definition.key}", unique=True, token=True)
        _require(
            list(claim_value) == sorted(claim_value),  # type: ignore[arg-type]
            f"claim.value for {definition.key} must be sorted, got {claim_value!r}",
        )
    elif contract == "BOOLEAN":
        _require(
            isinstance(claim_value, bool),
            f"claim.value for {definition.key} must be a bool, got {type(claim_value).__name__}",
        )
    elif contract == "STRUCTURED":
        _require(
            isinstance(claim_value, (dict, list)),
            f"claim.value for {definition.key} must be a dict or list, got {type(claim_value).__name__}",
        )
        _require_canonicalizable(claim_value, f"claim.value for {definition.key}")
    else:
        # Fail closed: a value contract added to the target registry must be taught here
        # before any claim can carry it, rather than silently defaulting to STRUCTURED.
        raise EvidenceContractError(
            f"value_contract {contract!r} on target {definition.key} is not handled by "
            f"Evidence v2; handled contracts are {HANDLED_VALUE_CONTRACTS}"
        )
    return block


def validate_authority(value: object) -> dict:
    """Kind and namespace must agree; an actor cannot borrow a namespace it has no claim to."""
    block = _require_mapping(value, "authority")
    _reject_unknown(block, AUTHORITY_FIELDS, "authority")
    _require_present(block, AUTHORITY_FIELDS, "authority")
    kind = _require_choice(block["kind"], AUTHORITY_KINDS, "authority.kind")
    try:
        actor = validate_authority_id(block["id"])
    except ApplicabilityError as exc:
        raise EvidenceContractError(f"authority.id is invalid: {block['id']!r} ({exc})") from exc

    permitted = AUTHORITY_NAMESPACES_BY_KIND[kind]
    namespace = actor.split(":", 1)[0]
    _require(
        namespace in permitted,
        f"authority.kind {kind} requires an id namespace in {permitted}, got {namespace!r}",
    )
    return block


def _validate_span(value: object) -> dict:
    block = _require_mapping(value, "span")
    _reject_unknown(block, SPAN_FIELDS, "span")
    _require_present(block, ("kind",), "span")
    kind = _require_choice(block["kind"], SPAN_KINDS, "span.kind")

    if kind == "LINES":
        _require_present(block, ("start", "end"), "span[LINES]")
        for name in ("start", "end"):
            _require_int(block[name], f"span.{name}")
            _require(block[name] > 0, f"span.{name} must be greater than 0, got {block[name]!r}")
        _require(
            block["start"] <= block["end"],
            f"span.start must not exceed span.end, got {block['start']} > {block['end']}",
        )
        _require("value" not in block, "span[LINES] forbids field: value")
    else:
        _require_present(block, ("value",), f"span[{kind}]")
        _require_text(block["value"], "span.value")
        if kind == "JSON_POINTER":
            _require(
                block["value"].startswith("/"),
                f"span.value for JSON_POINTER must start with '/', got {block['value']!r}",
            )
        for name in ("start", "end"):
            _require(name not in block, f"span[{kind}] forbids field: {name}")
    return block


def _validate_source_version(value: object) -> dict:
    """A version kind that names a shape must carry that shape, not an arbitrary token."""
    block = _require_mapping(value, "source_locator.source_version")
    _reject_unknown(block, SOURCE_VERSION_FIELDS, "source_locator.source_version")
    _require_present(block, SOURCE_VERSION_FIELDS, "source_locator.source_version")
    kind = _require_choice(
        block["kind"], SOURCE_VERSION_KINDS, "source_locator.source_version.kind"
    )
    label = "source_locator.source_version.value"
    _require_text(block["value"], label)
    if kind == "COMMIT":
        _require(
            bool(_GIT_SHA_RE.fullmatch(block["value"])),
            f"{label} for COMMIT must be a 40-char lowercase commit sha, got {block['value']!r}",
        )
    elif kind == "ISSUE_UPDATED_AT":
        _require_utc_timestamp(block["value"], f"{label} for ISSUE_UPDATED_AT")
    return block


def validate_source_locator(value: object) -> str:
    """Discriminated union: the type selects the shape and both must agree."""
    block = _require_mapping(value, "source_locator")
    _require(
        LOCATOR_TYPE_FIELD in block,
        f"source_locator missing required field: {LOCATOR_TYPE_FIELD}",
    )
    locator_type = _require_choice(
        block[LOCATOR_TYPE_FIELD], tuple(LOCATOR_VARIANTS), f"source_locator.{LOCATOR_TYPE_FIELD}"
    )
    shape = LOCATOR_VARIANTS[locator_type]

    missing = [name for name in shape["required"] if name not in block]
    _require(
        not missing,
        f"source_locator[{locator_type}] missing required field(s): {', '.join(missing)}",
    )

    permitted = {LOCATOR_TYPE_FIELD, SPAN_FIELD, *shape["required"], *shape["optional"]}
    for key in sorted(set(block) - permitted):
        owner = _LOCATOR_OWNER.get(key)
        if owner is not None:
            raise EvidenceContractError(
                f"source_locator[{locator_type}] carries {key!r}, which belongs to "
                f"locator_type {owner!r} — the discriminator and the shape disagree"
            )
        raise EvidenceContractError(f"source_locator[{locator_type}] has unknown field: {key!r}")

    if locator_type == "hf_repo":
        _require(
            isinstance(block["repo_id"], str) and bool(_REPO_ID_RE.fullmatch(block["repo_id"])),
            f"source_locator.repo_id must be <owner>/<name>, got {block['repo_id']!r}",
        )
        _require(
            isinstance(block["revision"], str) and bool(_GIT_SHA_RE.fullmatch(block["revision"])),
            f"source_locator.revision must be an immutable 40-char commit sha, got {block['revision']!r}",
        )
        if "path_in_repo" in block:
            _validate_relative_posix_path(block["path_in_repo"], "source_locator.path_in_repo")
    elif locator_type == "container_image":
        _wrap_digest(block["image_digest"], "source_locator.image_digest")
        if "path_in_image" in block:
            _validate_relative_posix_path(block["path_in_image"], "source_locator.path_in_image")
    elif locator_type == "url_capture":
        _require(
            isinstance(block["url"], str) and bool(_URL_RE.fullmatch(block["url"])),
            f"source_locator.url must be an http(s) URL, got {block['url']!r}",
        )
        _validate_source_version(block["source_version"])
    else:
        _wrap_digest(block["producer_image_digest"], "source_locator.producer_image_digest")
        # argv is captured data, never executed; it is validated for shape only.
        _require_ordered_strings(block["argv"], "source_locator.argv", unique=False, token=False)
        _require_choice(block["stream"], OUTPUT_STREAMS, "source_locator.stream")

    if SPAN_FIELD in block:
        _validate_span(block[SPAN_FIELD])
    return locator_type


def _wrap_digest(value: object, label: str) -> str:
    try:
        return validate_sha256_digest(value, label)
    except ApplicabilityError as exc:
        raise EvidenceContractError(str(exc)) from exc


def validate_source_capture(value: object) -> dict:
    """The digest covers the exact captured bytes; nothing here reserializes them."""
    block = _require_mapping(value, "source_capture")
    _reject_unknown(block, CAPTURE_FIELDS, "source_capture")
    _require_present(block, CAPTURE_FIELDS, "source_capture")
    _require(
        isinstance(block["sha256"], str) and bool(_HEX64_RE.fullmatch(block["sha256"])),
        f"source_capture.sha256 must be bare lowercase 64-hex, got {block['sha256']!r}",
    )
    _require_int(block["byte_length"], "source_capture.byte_length")
    _require(
        block["byte_length"] >= 0,
        f"source_capture.byte_length must not be negative, got {block['byte_length']!r}",
    )
    _require(
        isinstance(block["media_type"], str) and bool(_MEDIA_TYPE_RE.fullmatch(block["media_type"])),
        f"source_capture.media_type must be a MIME media type, got {block['media_type']!r}",
    )
    _require_utc_timestamp(block["captured_at"], "source_capture.captured_at")
    validate_raw_artifact_ref(block["raw_artifact_ref"])
    return block


def _validate_boundary(value: object, method: str) -> dict:
    """The boundary must be searchable by the declared method and shaped like what it names."""
    block = _require_mapping(value, "search_scope.boundary")
    _reject_unknown(block, BOUNDARY_FIELDS, "search_scope.boundary")
    _require_present(block, BOUNDARY_FIELDS, "search_scope.boundary")
    kind = _require_choice(block["kind"], BOUNDARY_KINDS, "search_scope.boundary.kind")
    label = "search_scope.boundary.value"
    _require_text(block["value"], label)

    permitted = BOUNDARY_KINDS_BY_METHOD[method]
    _require(
        kind in permitted,
        f"search_scope.method {method} cannot search boundary kind {kind!r}; "
        f"permitted kinds are {permitted}",
    )

    if kind in ("HF_REPO", "GITHUB_REPOSITORY"):
        _require(
            bool(_PINNED_REPO_RE.fullmatch(block["value"])),
            f"{label} for {kind} must be <owner>/<repo>@<40-lowercase-hex>, got {block['value']!r}",
        )
    elif kind == "GITHUB_ISSUES":
        _require(
            bool(_OWNER_REPO_RE.fullmatch(block["value"])),
            f"{label} for GITHUB_ISSUES must be <owner>/<repo>, got {block['value']!r}",
        )
    elif kind == "CONTAINER_IMAGE":
        _wrap_digest(block["value"], label)
    else:
        _validate_relative_posix_path(block["value"], label)
    return block


def validate_search_scope(value: object) -> dict:
    """Structured only: a stranger must be able to re-run exactly this search."""
    block = _require_mapping(value, "search_scope")
    _reject_unknown(block, SEARCH_FIELDS, "search_scope")
    _require_present(block, SEARCH_REQUIRED, "search_scope")
    method = _require_choice(block["method"], SEARCH_METHODS, "search_scope.method")
    _validate_boundary(block["boundary"], method)
    _require_ordered_strings(block["queries"], "search_scope.queries", unique=False, token=False)
    _require_ordered_strings(
        block["searched_fields"], "search_scope.searched_fields", unique=True, token=True
    )
    candidate = _require_int(block["candidate_hit_count"], "search_scope.candidate_hit_count")
    inspected = _require_int(block["inspected_hit_count"], "search_scope.inspected_hit_count")
    _require(candidate >= 0, f"search_scope.candidate_hit_count must not be negative, got {candidate}")
    _require(inspected >= 0, f"search_scope.inspected_hit_count must not be negative, got {inspected}")
    _require(
        inspected <= candidate,
        f"search_scope.inspected_hit_count {inspected} exceeds candidate_hit_count {candidate}",
    )
    if "exclusions" in block:
        _require_ordered_strings(block["exclusions"], "search_scope.exclusions", unique=True, token=False)
    _require_utc_timestamp(block["searched_at"], "search_scope.searched_at")
    return block


def content_of(record: dict) -> dict:
    """Everything the id commits to. record_id is excluded — it cannot contain itself."""
    return {key: value for key, value in record.items() if key != RECORD_ID_FIELD}


def compute_record_id(record: dict) -> str:
    return sha256_id(content_of(record))


def _validate_envelope(value: object) -> dict:
    block = _require_mapping(value, "record")
    version = block.get("record_schema_version")
    _require(
        type(version) is int and version == RECORD_SCHEMA_VERSION,
        f"unsupported record_schema_version: {version!r}",
    )
    _require_choice(block.get("record_kind"), RECORD_KINDS, "record_kind")
    # Opaque here by design: shape, targets and graph semantics belong to a later slice.
    _require(
        isinstance(block.get("relations"), list),
        f"relations must be a list, got {type(block.get('relations')).__name__}",
    )
    _require_canonicalizable(block["relations"], "relations")
    try:
        validate_applicability(block.get("applicability"))
    except ApplicabilityError as exc:
        raise EvidenceContractError(f"applicability is invalid: {exc}") from exc
    return block


def _validate_source_assertion(block: dict) -> None:
    _require_present(block, _SOURCE_REQUIRED, "SOURCE_ASSERTION")
    _reject_unknown(block, _SOURCE_REQUIRED + _SOURCE_CONDITIONAL, "SOURCE_ASSERTION")

    _require_choice(block["source_class"], SOURCE_CLASSES, "source_class")
    _require_choice(block["status"], STATUSES, "status")
    _require_choice(block["observation_kind"], OBSERVATION_KINDS, "observation_kind")
    _require_choice(block["evidence_tier"], EVIDENCE_TIERS, "evidence_tier")
    _require_choice(block["confidence"], CONFIDENCES, "confidence")
    try:
        target_definition(block["target_key"])
    except TargetContractError as exc:
        raise EvidenceContractError(f"target_key is not a registered target: {block['target_key']!r} ({exc})") from exc

    validate_source_locator(block["source_locator"])
    validate_source_capture(block["source_capture"])
    validate_authority(block["authority"])

    demanded = set(_STATUS_DEMANDS[block["status"]])
    for name in _SOURCE_CONDITIONAL:
        present = name in block
        if name in demanded:
            _require(present, f"status={block['status']} requires {name!r}")
        else:
            _require(not present, f"{name!r} is not permitted for status={block['status']}")

    if "claim" in block:
        validate_claim(block["claim"], block["target_key"])
    if "excerpt" in block:
        _require_text(block["excerpt"], "excerpt")
    if "search_scope" in block:
        validate_search_scope(block["search_scope"])
    if "reason" in block:
        _require_text(block["reason"], "reason")


def _validate_derived_assertion(block: dict) -> None:
    _require_present(block, _DERIVED_REQUIRED, "DERIVED_ASSERTION")
    _reject_unknown(block, _DERIVED_REQUIRED, "DERIVED_ASSERTION")

    _require_choice(block["confidence"], CONFIDENCES, "confidence")
    validate_claim(block["claim"], block["target_key"])
    try:
        rule = validate_authority_id(block["derivation_rule"])
    except ApplicabilityError as exc:
        raise EvidenceContractError(f"derivation_rule is invalid: {block['derivation_rule']!r} ({exc})") from exc
    _require(
        rule.startswith("rule:"),
        f"derivation_rule must use the 'rule' namespace, got {rule!r}",
    )
    _require_token(block["rule_version"], "rule_version")
    _require_sorted_unique_ids(block["input_record_ids"], "input_record_ids")


def _validate_coverage_reference(block: dict) -> None:
    _require_present(block, _COVERAGE_REQUIRED, "COVERAGE_REFERENCE")
    _reject_unknown(block, _COVERAGE_REQUIRED, "COVERAGE_REFERENCE")

    _require_choice(block["source_class"], SOURCE_CLASSES, "source_class")
    _require_sorted_unique_ids(block["covered_by_record_ids"], "covered_by_record_ids")
    _require_text(block["rationale"], "rationale")
    # Identity, not equality: 0 == False, and a coverage record that transfers is variant B.
    _require(
        block["transfer_claim"] is False,
        f"transfer_claim must be exactly false, got {block['transfer_claim']!r}",
    )


_VARIANTS = MappingProxyType({
    SOURCE_ASSERTION: _validate_source_assertion,
    DERIVED_ASSERTION: _validate_derived_assertion,
    COVERAGE_REFERENCE: _validate_coverage_reference,
})


def validate_record(record: object) -> dict:
    """Structural validation of one v2 record. Raises on the first breach."""
    block = _validate_envelope(record)
    _VARIANTS[block["record_kind"]](block)

    stated = block.get(RECORD_ID_FIELD)
    try:
        validate_id(stated)
    except Exception as exc:
        raise EvidenceContractError(f"{RECORD_ID_FIELD} is not a valid id: {stated!r} ({exc})") from exc
    computed = compute_record_id(block)
    _require(
        stated == computed,
        f"record_id does not reproduce from the record content: "
        f"stated {stated!r}, computed {computed!r}",
    )
    return block
