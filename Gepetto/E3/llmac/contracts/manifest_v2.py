# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Manifest v2 and Seal Gate"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.ManifestV2"
# FilePath: "Gepetto/E3/llmac/contracts/manifest_v2.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Manifest v2: declared campaign Runtime Targets, applicability-to-cell matching over
#   four range schemes, and the seal gate. The expected cell count is derived from the
#   declared scope, never a campaign-wide constant.
# Version: "0.1.0"
# DocID: "b43167770f35a7dd6d51db1a375d71acd7af9080982d1c8fc05e215cbd4a576a"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.EffectiveView", "E3.LlmacContracts.EvidenceV2", "E3.LlmacContracts.Applicability", "E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: ["pip:packaging"]
# ---

"""Scope is a list of concrete targets, never a global Cartesian product, so the expected
cell count is derived from the declared scope and is never a fixed number.
"""

from __future__ import annotations

import re
from types import MappingProxyType

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from Gepetto.E3.llmac.contracts import effective_view as view
from Gepetto.E3.llmac.contracts import evidence_v2 as ev
from Gepetto.E3.llmac.contracts.applicability import (
    ApplicabilityError,
    DEVICE_CLASS_ALL,
    RUNTIME_FAMILY_ALL,
    validate_sha256_digest,
)
from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    canonical_artifact_identity,
)
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS, SOURCE_CLASSES
from Gepetto.E3.llmac.identity import IdValidationError, sha256_id, validate_id
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES


class ManifestContractError(ValueError):
    pass


MANIFEST_SCHEMA_VERSION = 2
STATE_OPEN = "OPEN"
STATE_SEALED = "SEALED"
MANIFEST_STATES = (STATE_OPEN, STATE_SEALED)

MANIFEST_FIELDS = (
    "manifest_schema_version",
    "manifest_state",
    "scope",
    "record_ids",
    "dependency_manifests",
    "sealed_at",
    "manifest_digest",
)
DIGEST_FIELD = "manifest_digest"
SCOPE_FIELDS = ("platform_class", "runtime_targets", "source_classes")
RUNTIME_TARGET_FIELDS = (
    "subject_ref",
    "runtime_family",
    "runtime_version",
    "image_digest",
    "profile_variant",
)
SUBJECT_REF_FIELDS = ("artifact_identity", "model_family")

_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")
_RFC3339_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestContractError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    unknown = sorted(set(block) - set(fields))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in fields if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _require_token(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(_TOKEN_RE.fullmatch(value)),
        f"{label} must be a strict token, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _require_sorted_unique(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must not be empty")
    _require(len(set(map(repr, value))) == len(value), f"{label} must not repeat an entry: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_sorted_unique_ids(value: object, label: str, *, allow_empty: bool = True) -> list:
    _require_sorted_unique(value, label, allow_empty=allow_empty)
    for index, entry in enumerate(value):  # type: ignore[arg-type]
        try:
            validate_id(entry)
        except IdValidationError as exc:
            raise ManifestContractError(f"{label}[{index}] is not a valid id: {entry!r} ({exc})") from exc
    _require(list(value) == sorted(value), f"{label} must be sorted: {value!r}")  # type: ignore[arg-type]
    return value  # type: ignore[return-value]


def _require_utc_timestamp(value: object, label: str) -> str:
    from datetime import datetime

    _require(
        isinstance(value, str) and bool(_RFC3339_RE.fullmatch(value)),
        f"{label} must be UTC RFC3339 at second precision ending in Z, got {value!r}",
    )
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")  # type: ignore[arg-type]
    except ValueError as exc:
        raise ManifestContractError(f"{label} is not a real UTC instant: {value!r} ({exc})") from exc
    return value  # type: ignore[return-value]


def validate_runtime_target(value: object, label: str = "runtime_target") -> dict:
    """A concrete campaign cell axis: one subject on one runtime build on one image."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, RUNTIME_TARGET_FIELDS, label)

    subject = _require_mapping(block["subject_ref"], f"{label}.subject_ref")
    _require_exact_fields(subject, SUBJECT_REF_FIELDS, f"{label}.subject_ref")
    try:
        canonical = canonical_artifact_identity(subject["artifact_identity"])
    except PrimitiveValidationError as exc:
        raise ManifestContractError(
            f"{label}.subject_ref.artifact_identity is invalid: {subject['artifact_identity']!r} ({exc})"
        ) from exc
    _require(
        subject["artifact_identity"] == canonical,
        f"{label}.subject_ref.artifact_identity must already be canonical: "
        f"got {subject['artifact_identity']!r}, canonical is {canonical!r}",
    )
    _require_token(subject["model_family"], f"{label}.subject_ref.model_family")

    _require(
        block["runtime_family"] in RUNTIME_FAMILIES,
        f"{label}.runtime_family must be one of {RUNTIME_FAMILIES}, got {block['runtime_family']!r}",
    )
    _require_token(block["runtime_version"], f"{label}.runtime_version")
    try:
        validate_sha256_digest(block["image_digest"], f"{label}.image_digest")
    except ApplicabilityError as exc:
        raise ManifestContractError(str(exc)) from exc
    _require_token(block["profile_variant"], f"{label}.profile_variant")
    return block


def _target_order(target: dict) -> tuple:
    return (
        target["subject_ref"]["artifact_identity"],
        target["subject_ref"]["model_family"],
        target["runtime_family"],
        target["runtime_version"],
        target["image_digest"],
        target["profile_variant"],
    )


def validate_scope(value: object, label: str = "scope") -> dict:
    block = _require_mapping(value, label)
    _require_exact_fields(block, SCOPE_FIELDS, label)
    _require(
        block["platform_class"] in PLATFORMS,
        f"{label}.platform_class must be one of {PLATFORMS}, got {block['platform_class']!r}",
    )

    targets = block["runtime_targets"]
    _require(isinstance(targets, list), f"{label}.runtime_targets must be a list")
    _require(bool(targets), f"{label}.runtime_targets must not be empty")
    keys = []
    for index, target in enumerate(targets):
        validate_runtime_target(target, f"{label}.runtime_targets[{index}]")
        keys.append(_target_order(target))
    _require(len(set(keys)) == len(keys), f"{label}.runtime_targets must not repeat a target")
    _require(keys == sorted(keys), f"{label}.runtime_targets must be sorted")

    classes = block["source_classes"]
    _require_sorted_unique(classes, f"{label}.source_classes", allow_empty=False)
    for index, source_class in enumerate(classes):
        _require(
            source_class in SOURCE_CLASSES,
            f"{label}.source_classes[{index}] must be one of {SOURCE_CLASSES}, got {source_class!r}",
        )
    _require(list(classes) == sorted(classes), f"{label}.source_classes must be sorted: {classes!r}")
    return block


def expected_cell_count(manifest: dict) -> int:
    """Derived from the declared scope. Never a fixed campaign-wide constant."""
    scope = manifest["scope"]
    return len(scope["runtime_targets"]) * len(scope["source_classes"])


def declared_cells(manifest: dict) -> list:
    scope = manifest["scope"]
    return [
        (target, source_class)
        for target in scope["runtime_targets"]
        for source_class in scope["source_classes"]
    ]


def content_of(manifest: dict) -> dict:
    """Everything the digest commits to; the digest cannot contain itself."""
    return {key: value for key, value in manifest.items() if key != DIGEST_FIELD}


def compute_manifest_digest(manifest: dict) -> str:
    return sha256_id(content_of(manifest))


def validate_manifest(value: object) -> dict:
    """Envelope plus state-conditional fields. Ordering carries no semantics."""
    block = _require_mapping(value, "manifest")
    _require_exact_fields(block, MANIFEST_FIELDS, "manifest")
    _require(
        type(block["manifest_schema_version"]) is int
        and block["manifest_schema_version"] == MANIFEST_SCHEMA_VERSION,
        f"unsupported manifest_schema_version: {block['manifest_schema_version']!r}",
    )
    state = block["manifest_state"]
    _require(
        state in MANIFEST_STATES,
        f"manifest_state must be one of {MANIFEST_STATES}, got {state!r}",
    )
    validate_scope(block["scope"])
    _require_sorted_unique_ids(block["record_ids"], "manifest.record_ids")
    _require_sorted_unique_ids(block["dependency_manifests"], "manifest.dependency_manifests")

    if state == STATE_OPEN:
        _require(block["sealed_at"] is None, f"an OPEN manifest must carry sealed_at null, got {block['sealed_at']!r}")
        _require(
            block[DIGEST_FIELD] is None,
            f"an OPEN manifest must carry {DIGEST_FIELD} null, got {block[DIGEST_FIELD]!r}",
        )
    else:
        _require_utc_timestamp(block["sealed_at"], "manifest.sealed_at")
        try:
            validate_id(block[DIGEST_FIELD])
        except IdValidationError as exc:
            raise ManifestContractError(f"manifest.{DIGEST_FIELD} is invalid: {exc}") from exc
        computed = compute_manifest_digest(block)
        _require(
            block[DIGEST_FIELD] == computed,
            f"manifest_digest does not reproduce from the manifest content: "
            f"stated {block[DIGEST_FIELD]!r}, computed {computed!r}",
        )
    return block


# ----------------------------------------------------------------- range evaluation
def _semver_key(token: str):
    """SemVer precedence, not lexical order. Build metadata is ignored by contract."""
    core, _, _build = token.partition("+")
    core, hyphen, pre = core.partition("-")
    parts = core.split(".")
    if len(parts) != 3 or any(part == "" for part in parts):
        raise ValueError(f"not a semver core: {core!r}")
    numbers = tuple(int(part) for part in parts)
    # A trailing hyphen is a declared-but-empty prerelease, not a plain release.
    if hyphen and not pre:
        raise ValueError(f"empty prerelease in {token!r}")
    if not pre:
        # A release outranks every prerelease of the same core version.
        return (numbers, (1,))
    identifiers = []
    for segment in pre.split("."):
        if segment == "":
            raise ValueError(f"empty prerelease identifier in {token!r}")
        if segment.isdigit():
            # Numeric identifiers compare numerically and rank below alphanumeric ones.
            identifiers.append((0, int(segment), ""))
        else:
            identifiers.append((1, 0, segment))
    return (numbers, (0, tuple(identifiers)))


def _ngc_key(token: str):
    head, _, py = token.partition("-py")
    year, month = (int(part) for part in head.split("."))
    return (year, month, int(py) if py else 0)


def _trtllm_key(token: str):
    core, _, rc = token.partition("rc")
    major, minor, patch = (int(part) for part in core.split("."))
    return (major, minor, patch, int(rc))


_SCHEME_KEYS = MappingProxyType({
    "semver": _semver_key,
    "ngc_yy_mm": _ngc_key,
    "trtllm_rc": _trtllm_key,
})
_COMPARISONS = MappingProxyType({
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
})
# Longest first, so '>=' is never read as '>' followed by a stray '='.
_OPERATORS = tuple(sorted(_COMPARISONS, key=len, reverse=True))


def version_in_range(version: object, spec: object, scheme: object) -> bool:
    """Deterministic membership for every approved scheme. No network, no heuristics.

    A token the scheme cannot parse is a non-match, never an exception — the spec was
    already validated when the record was validated.
    """
    _require(
        scheme in _SCHEME_KEYS or scheme == "pep440",
        f"unknown range scheme: {scheme!r}",
    )
    if not isinstance(version, str) or not isinstance(spec, str):
        return False
    if scheme == "pep440":
        try:
            return Version(version) in SpecifierSet(spec)
        except (InvalidSpecifier, InvalidVersion):
            return False

    key = _SCHEME_KEYS[scheme]
    try:
        subject = key(version)
    except (ValueError, IndexError):
        return False
    for clause in spec.split(","):
        clause = clause.strip()
        operator = next((op for op in _OPERATORS if clause.startswith(op)), None)
        if operator is None:
            return False
        try:
            candidate = key(clause[len(operator):])
        except (ValueError, IndexError):
            return False
        if not _COMPARISONS[operator](subject, candidate):
            return False
    return True


# ----------------------------------------------------------------- cell matching
def _subject_matches(subject: dict, target: dict) -> bool:
    scope = subject["scope"]
    if scope == "ALL":
        return True
    if scope == "EXACT":
        return subject["artifact_identity"] == target["subject_ref"]["artifact_identity"]
    return subject["model_family"] == target["subject_ref"]["model_family"]


def _runtime_matches(runtime: dict, target: dict) -> bool:
    if runtime["family"] != RUNTIME_FAMILY_ALL and runtime["family"] != target["runtime_family"]:
        return False
    digest = runtime.get("image_digest")
    if digest is not None and digest != target["image_digest"]:
        return False

    version = runtime["version"]
    scope = version["scope"]
    if scope == "UNSPECIFIED":
        # Names no build, so it can never satisfy a declared cell on its own.
        return False
    if scope == "ALL":
        return True
    if scope == "EXACT":
        return version["exact"] == target["runtime_version"]
    return version_in_range(target["runtime_version"], version["range"], version["scheme"])


def _platform_matches(platform: dict, platform_class: str) -> bool:
    if platform.get("hardware_profile_hash") is not None:
        return False
    if platform.get("device_descriptor_digest") is not None:
        return False
    device_class = platform["device_class"]
    return device_class == DEVICE_CLASS_ALL or device_class == platform_class


def applicability_covers_target(applicability: dict, target: dict, platform_class: str) -> bool:
    """Whether a record's applicability reaches this declared cell axis."""
    return (
        _subject_matches(applicability["subject"], target)
        and _runtime_matches(applicability["runtime"], target)
        and _platform_matches(applicability["platform"], platform_class)
    )


def _covering_records(records: dict, active: list, target: dict, source_class: str, platform_class: str) -> list:
    """Active ids may name dependency records; only supplied local records cover a cell."""
    return sorted(
        record_id
        for record_id in active
        if record_id in records
        and records[record_id]["record_kind"] in view.COVERING_RECORD_KINDS
        and records[record_id]["source_class"] == source_class
        and applicability_covers_target(
            records[record_id]["applicability"], target, platform_class
        )
    )


def _shallow_digest(descriptor: object) -> str | None:
    """The index key only. Body validation waits until the closure actually reaches it."""
    if not isinstance(descriptor, dict):
        return None
    digest = descriptor.get(DIGEST_FIELD)
    try:
        return validate_id(digest)
    except IdValidationError:
        return None


def seal_manifest(open_manifest: object, records: object, dependency_catalog: object = (), sealed_at: object = None) -> dict:
    """Return a new SEALED manifest, or refuse. The input manifest is never mutated."""
    manifest = validate_manifest(open_manifest)
    _require(
        manifest["manifest_state"] == STATE_OPEN,
        f"seal_manifest expects an OPEN manifest, got {manifest['manifest_state']}",
    )
    _require_utc_timestamp(sealed_at, "sealed_at")

    _require(isinstance(records, (list, tuple)), f"records must be a list, got {type(records).__name__}")
    by_id: dict[str, dict] = {}
    for index, record in enumerate(records):  # type: ignore[arg-type]
        try:
            validated = ev.validate_record(record)
        except ev.EvidenceContractError as exc:
            raise ManifestContractError(f"records[{index}] is not a valid Evidence v2 record: {exc}") from exc
        # Checked before insertion: two byte-identical records would otherwise collapse into
        # one and a manifest could seal on fewer records than it was handed.
        _require(
            validated["record_id"] not in by_id,
            f"records supplies duplicate record_id {validated['record_id']}",
        )
        by_id[validated["record_id"]] = validated

    declared = set(manifest["record_ids"])
    missing = sorted(declared - set(by_id))
    _require(not missing, f"manifest lists record_id(s) that were not supplied: {', '.join(missing)}")
    unlisted = sorted(set(by_id) - declared)
    _require(not unlisted, f"records supplied that the manifest does not list: {', '.join(unlisted)}")

    # Shallow index first: a catalog entry is only validated once the declared closure
    # actually reaches it, so an unrelated broken descriptor cannot block this seal.
    catalog: dict[str, object] = {}
    for index, descriptor in enumerate(dependency_catalog):  # type: ignore[arg-type]
        digest = _shallow_digest(descriptor)
        if digest is None:
            continue  # unusable key; it can never satisfy a declared or reached digest
        _require(
            digest not in catalog,
            f"dependency_catalog supplies duplicate manifest_digest {digest}",
        )
        catalog[digest] = descriptor

    for digest in manifest["dependency_manifests"]:
        _require(
            digest in catalog,
            f"dependency manifest {digest} is not present in the dependency catalog",
        )

    closure: dict[str, dict] = {}
    pending = list(manifest["dependency_manifests"])
    while pending:
        digest = pending.pop()
        if digest in closure:
            continue
        raw = catalog.get(digest)
        if raw is None:
            continue  # reported as MISSING_DEPENDENCY by the view
        try:
            block = view.validate_dependency_descriptor(raw, f"dependency_catalog[{digest}]")
        except view.EffectiveViewError as exc:
            raise ManifestContractError(str(exc)) from exc
        closure[digest] = block
        pending.extend(block["dependency_manifest_digests"])
    descriptors = [closure[digest] for digest in sorted(closure)]

    try:
        projection = view.build_effective_view(list(by_id.values()), descriptors)
    except view.EffectiveViewError as exc:
        raise ManifestContractError(f"effective view refused this corpus: {exc}") from exc

    _require(
        not projection["dependency_errors"],
        "seal refused: "
        + "; ".join(
            f"{entry['kind']}: {entry['detail']}" for entry in projection["dependency_errors"]
        ),
    )
    _require(
        not projection["successor_forks"],
        "seal refused: successor fork(s) "
        + "; ".join(
            f"{entry['ancestor']} -> {', '.join(entry['successors'])}"
            for entry in projection["successor_forks"]
        ),
    )

    platform_class = manifest["scope"]["platform_class"]
    uncovered = []
    for target, source_class in declared_cells(manifest):
        covering = _covering_records(
            by_id, projection["active_records"], target, source_class, platform_class
        )
        if not covering:
            uncovered.append(
                f"{target['subject_ref']['artifact_identity']} / {target['runtime_family']} "
                f"{target['runtime_version']} / {source_class}"
            )
    _require(
        not uncovered,
        f"seal refused: {len(uncovered)} of {expected_cell_count(manifest)} declared cell(s) "
        f"have no active terminal SOURCE_ASSERTION or COVERAGE_REFERENCE: {'; '.join(sorted(uncovered))}",
    )

    sealed = dict(manifest)
    sealed["manifest_state"] = STATE_SEALED
    sealed["sealed_at"] = sealed_at
    sealed.pop(DIGEST_FIELD, None)
    sealed[DIGEST_FIELD] = compute_manifest_digest(sealed)
    return validate_manifest(sealed)
