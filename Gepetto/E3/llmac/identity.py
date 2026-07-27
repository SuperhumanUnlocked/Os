"""Canonical hashing + subject/campaign/run-spec IDs (concept §3.1, ML A1-A6).

Canonical form is the hash contract: two descriptors that differ in any
semantically meaningful way must not collide, and re-serializing an
already-canonical descriptor must be a fixed point.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections.abc import Iterable

HEX_ID_LENGTH = 64

_HEX_ID_RE = re.compile(r"\A[0-9a-f]+\Z")

SERVED_MODEL_NAME_RULE = "gate-served-model-name@v1"
SERVED_MODEL_NAME_SOURCE_FIELDS = ("model_repo", "quantization_build", "runtime_family")
READABLE_SLUG_MAX = 48
SERVED_MODEL_NAME_MAX = 80
SUBJECT_ID_PREFIX_WIDTH = 12

_SERVED_MODEL_NAME_RE = re.compile(r"\Agate-[a-z0-9][a-z0-9-]*-[a-f0-9]{12}\Z")
_SLUG_SEPARATOR_RE = re.compile(r"[^a-z0-9]+")

# The model axis is provenance-qualified: a bare revision is repo-unqualified, so two
# checkpoints sharing a commit string would be one subject.
SUBJECT_DESCRIPTOR_FIELDS = (
    "artifact_identity",
    "artifact_quant",
    "runtime_image_digest",
    "execution_mode",
    "parser_backend",
    "startup_profile_hash",
    "device_id",
)

CAMPAIGN_DESCRIPTOR_FIELDS = (
    "subject_id",
    "suite_version",
    "capability_pack",
    "sampling_regime",
)

RUN_SPEC_DESCRIPTOR_FIELDS = (
    "campaign_id",
    "task_id_version",
    "trial_index",
    "seed",
    "controlled_runtime_params",
)


class CanonicalizationError(ValueError):
    """Descriptor cannot be reduced to a single unambiguous byte form."""


class IdValidationError(ValueError):
    """Identifier failed strict validation."""


def _check_canonicalizable(obj: object, path: str = "$") -> None:
    if isinstance(obj, (set, frozenset)):
        raise CanonicalizationError(
            f"{path}: {type(obj).__name__} has no canonical order; "
            "caller must sort it into a list before serialization"
        )
    if isinstance(obj, dict):
        for key, value in obj.items():
            if not isinstance(key, str):
                raise CanonicalizationError(f"{path}: non-string key {key!r}")
            _check_canonicalizable(value, f"{path}.{key}")
        return
    if isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            _check_canonicalizable(value, f"{path}[{index}]")
        return
    if isinstance(obj, bool) or obj is None or isinstance(obj, (str, int)):
        return
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            raise CanonicalizationError(f"{path}: NaN/Infinity has no canonical JSON form")
        return
    raise CanonicalizationError(f"{path}: unsupported type {type(obj).__name__}")


def canonical_bytes(obj: object) -> bytes:
    """UTF-8, lexicographically sorted keys, no insignificant whitespace."""
    _check_canonicalizable(obj)
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_id(obj: object) -> str:
    return hashlib.sha256(canonical_bytes(obj)).hexdigest()


def _require_fields(descriptor: object, fields: tuple[str, ...], kind: str) -> None:
    if not isinstance(descriptor, dict):
        raise CanonicalizationError(f"{kind} descriptor must be a mapping, got {type(descriptor).__name__}")
    # Absent key and present-but-null are different states; only absence is a contract breach here.
    missing = [name for name in fields if name not in descriptor]
    if missing:
        raise CanonicalizationError(f"{kind} descriptor missing required field(s): {', '.join(missing)}")


def subject_id(descriptor: dict) -> str:
    _require_fields(descriptor, SUBJECT_DESCRIPTOR_FIELDS, "subject")
    return sha256_id(descriptor)


def normalize_slug(raw: str) -> str:
    """Lowercase, one dash per run of non-alphanumerics — and a fixed point on itself."""
    return _SLUG_SEPARATOR_RE.sub("-", str(raw).lower()).strip("-")


def _trim_to_budget(slug: str, budget: int) -> str:
    """Cut at a dash where one is reachable, so a truncated repo reads as whole words."""
    if budget <= 0:
        return ""
    if len(slug) <= budget:
        return slug
    cut = slug[:budget]
    if slug[budget] != "-" and "-" in cut:
        cut = cut[: cut.rindex("-")]
    return cut.strip("-")


def _readable_slug(subject_descriptor: dict) -> str:
    """Quant and family carry the §4 legibility purpose, so only the repo absorbs the cap."""
    quant_slug = normalize_slug(subject_descriptor["quantization_build"])
    family_slug = normalize_slug(subject_descriptor["runtime_family"])
    repo_slug = normalize_slug(str(subject_descriptor["model_repo"]).rsplit("/", 1)[-1])

    # Exact equality only: a repo tail of "nvfp4" under quant "nvfp4" is one assertion said
    # twice, but under quant "mixed-precision" the two say different things and both stay.
    head, _, tail = repo_slug.rpartition("-")
    if head and tail == quant_slug:
        repo_slug = head

    budget = READABLE_SLUG_MAX - len(quant_slug) - len(family_slug) - 2
    parts = (_trim_to_budget(repo_slug, budget), quant_slug, family_slug)
    return "-".join(part for part in parts if part)


def _reject_prefix_collision(subject_id: str, prefix: str, catalog: Iterable[str]) -> None:
    """12 hex is a legibility choice, so a real clash stops the run rather than aliasing two subjects."""
    clash = sorted(
        other
        for other in catalog
        if other != subject_id and other[:SUBJECT_ID_PREFIX_WIDTH] == prefix
    )
    if clash:
        raise IdValidationError(
            f"served_model_name prefix {prefix!r} of subject {subject_id} collides with "
            f"{', '.join(clash)}; a wider prefix is a new rule version, not a longer name here"
        )


def derive_served_model_name(
    subject_descriptor: dict,
    subject_id: str,
    *,
    rule: str = SERVED_MODEL_NAME_RULE,
    catalog: Iterable[str] = (),
) -> str:
    """The API projection of an already-fixed identity — derived from it, never an input to it."""
    if rule != SERVED_MODEL_NAME_RULE:
        raise IdValidationError(f"unknown served_model_name rule: {rule!r}")
    if not isinstance(subject_descriptor, dict):
        raise IdValidationError(
            f"subject_descriptor must be a mapping, got {type(subject_descriptor).__name__}"
        )
    missing = [name for name in SERVED_MODEL_NAME_SOURCE_FIELDS if name not in subject_descriptor]
    if missing:
        raise IdValidationError(
            f"subject_descriptor missing served_model_name source field(s): {', '.join(missing)}"
        )
    validate_id(subject_id)
    prefix = subject_id[:SUBJECT_ID_PREFIX_WIDTH]
    _reject_prefix_collision(subject_id, prefix, catalog)

    name = f"gate-{_readable_slug(subject_descriptor)}-{prefix}"
    return validate_served_model_name(name, label="derived served_model_name")


def validate_served_model_name(value: object, *, label: str = "served_model_name") -> str:
    """Shape only: a materialized projection is checkable without re-deriving its subject."""
    if not isinstance(value, str):
        raise IdValidationError(f"{label} must be str, got {type(value).__name__}")
    if not _SERVED_MODEL_NAME_RE.fullmatch(value):
        raise IdValidationError(f"{label} violates the name contract: {value!r}")
    if len(value) > SERVED_MODEL_NAME_MAX:
        raise IdValidationError(
            f"{label} is {len(value)} chars, over the {SERVED_MODEL_NAME_MAX} cap: {value!r}"
        )
    return value


def campaign_id(descriptor: dict) -> str:
    _require_fields(descriptor, CAMPAIGN_DESCRIPTOR_FIELDS, "campaign")
    return sha256_id(descriptor)


def run_spec_id(descriptor: dict) -> str:
    _require_fields(descriptor, RUN_SPEC_DESCRIPTOR_FIELDS, "run_spec")
    return sha256_id(descriptor)


def run_event_id() -> str:
    """ML A4: one spec may carry many events; time-ordered UUIDv7 keeps them sortable."""
    return str(uuid.uuid7())


def validate_id(value: object, *, length: int = HEX_ID_LENGTH) -> str:
    """Strict lowercase-hex check; must run before any identifier reaches a path."""
    if not isinstance(value, str):
        raise IdValidationError(f"id must be str, got {type(value).__name__}")
    if not value:
        raise IdValidationError("id must not be empty")
    if len(value) != length:
        raise IdValidationError(f"id must be exactly {length} chars, got {len(value)}")
    if not _HEX_ID_RE.fullmatch(value):
        raise IdValidationError(f"id must be lowercase hex, got {value!r}")
    return value


def validate_run_event_id(value: object) -> str:
    if not isinstance(value, str):
        raise IdValidationError(f"run_event_id must be str, got {type(value).__name__}")
    try:
        parsed = uuid.UUID(value)
    except ValueError as exc:
        raise IdValidationError(f"run_event_id is not a UUID: {value!r}") from exc
    if str(parsed) != value:
        raise IdValidationError(f"run_event_id must be canonical lowercase UUID form, got {value!r}")
    return value
