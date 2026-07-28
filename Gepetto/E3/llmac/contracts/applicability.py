# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Applicability Selectors"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.Applicability"
# FilePath: "Gepetto/E3/llmac/contracts/applicability.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Applicability selectors: what an assertion applies to. Subject, runtime family and
#   version, and platform, plus range membership schemes and authority-id grammar.
#   Reports authorization capability; it never authorizes or rejects.
# Version: "0.1.0"
# DocID: "714208be833348dcd663e7dcfe3c637080d07d3933281c5316ce9e0aeb382910"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.SubjectPrimitives", "E3.LlmacContracts.Vocabulary", "E3.Llmac.Identity", "E3.Llmac.RuntimeEvidence"]
# DependsOn: ["pip:packaging"]
# ---

"""Never inferred from the source locator — where a fact was obtained and what it governs
are two questions. Pure validation; authorization itself is not implemented here.
"""

from __future__ import annotations

import re

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from Gepetto.E3.llmac.contracts.subject_primitives import (
    PrimitiveValidationError,
    canonical_artifact_identity,
)
from Gepetto.E3.llmac.contracts.vocabulary import PLATFORMS
from Gepetto.E3.llmac.identity import IdValidationError, validate_id
from Gepetto.E3.llmac.ports.runtime_evidence import RUNTIME_FAMILIES


class ApplicabilityError(ValueError):
    pass


SUBJECT_SCOPES = ("EXACT", "FAMILY", "ALL")
VERSION_SCOPES = ("EXACT", "RANGE", "ALL", "UNSPECIFIED")
RUNTIME_FAMILY_ALL = "ALL"
RUNTIME_FAMILY_SELECTORS = RUNTIME_FAMILIES + (RUNTIME_FAMILY_ALL,)
DEVICE_CLASS_ALL = "ALL"
DEVICE_CLASSES = PLATFORMS + (DEVICE_CLASS_ALL,)

SUBJECT_FIELDS = ("scope", "artifact_identity", "model_family")
RUNTIME_FIELDS = ("family", "version", "image_digest")
VERSION_FIELDS = ("scope", "exact", "range", "scheme")
PLATFORM_FIELDS = ("device_class", "hardware_profile_hash", "device_descriptor_digest")
APPLICABILITY_FIELDS = ("subject", "runtime", "platform")

AUTHORITY_NAMESPACES = ("org", "project", "github", "device", "operator", "rule")

# Authorization capability, not authorization. A consumer decides; this only reports which
# selectors are disqualified from deciding alone.
AUTHORIZATION_CAPABLE = "AUTHORIZATION_CAPABLE"
REQUIRES_DERIVATION = "REQUIRES_DERIVATION"

DIGEST_PREFIX = "sha256:"

# The existing safe reference characters minus ':' — the colon is the authority-ID separator,
# so allowing it in the value would make `org:a:b` two readings.
_AUTHORITY_VALUE_RE = re.compile(r"\A[A-Za-z0-9._@/-]+\Z")
_MODEL_FAMILY_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._/-]*\Z")
_VERSION_TOKEN_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+-]*\Z")

# Longest first, so '>=' is never read as '>' followed by a stray '='.
_RANGE_OPERATORS = (">=", "<=", "==", "!=", ">", "<")

# Each scheme owns its version-token shape; a token from another scheme is a mismatch, not a
# looser spelling of the same thing.
_SCHEME_TOKENS = {
    "semver": re.compile(r"\A\d+\.\d+\.\d+(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?(?:\+[0-9A-Za-z][0-9A-Za-z.-]*)?\Z"),
    "ngc_yy_mm": re.compile(r"\A\d{2}\.\d{2}(?:-py\d+)?\Z"),
    "trtllm_rc": re.compile(r"\A\d+\.\d+\.\d+rc\d+\Z"),
}
_RANGE_SCHEMES = ("semver", "pep440", "ngc_yy_mm", "trtllm_rc")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ApplicabilityError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _reject_unknown(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")


def _forbid(block: dict, names: tuple[str, ...], label: str, because: str) -> None:
    present = sorted(name for name in names if name in block)
    _require(not present, f"{label} {because} forbids field(s): {', '.join(present)}")


def _require_present(block: dict, name: str, label: str, because: str) -> object:
    _require(name in block, f"{label} {because} requires field: {name}")
    return block[name]


def validate_sha256_digest(value: object, label: str) -> str:
    """Strict `sha256:<64 lowercase hex>` — the prefix is part of the contract, not decoration."""
    _require(isinstance(value, str), f"{label} must be str, got {type(value).__name__}")
    _require(
        value.startswith(DIGEST_PREFIX),  # type: ignore[union-attr]
        f"{label} must start with {DIGEST_PREFIX!r}, got {value!r}",
    )
    try:
        validate_id(value[len(DIGEST_PREFIX):])  # type: ignore[index]
    except IdValidationError as exc:
        raise ApplicabilityError(f"{label} is not a sha256 digest: {value!r} ({exc})") from exc
    return value  # type: ignore[return-value]


def validate_bare_hash(value: object, label: str) -> str:
    """Bare 64-hex, matching the startup_profile_hash spelling used elsewhere in the gate."""
    _require(isinstance(value, str), f"{label} must be str, got {type(value).__name__}")
    try:
        return validate_id(value)
    except IdValidationError as exc:
        raise ApplicabilityError(f"{label} is not a 64-char lowercase hex hash: {value!r} ({exc})") from exc


def validate_subject_selector(value: object) -> dict:
    block = _require_mapping(value, "subject")
    _reject_unknown(block, SUBJECT_FIELDS, "subject")
    scope = _require_present(block, "scope", "subject", "selector")
    _require(scope in SUBJECT_SCOPES, f"subject.scope must be one of {SUBJECT_SCOPES}, got {scope!r}")

    if scope == "EXACT":
        _forbid(block, ("model_family",), "subject", "scope=EXACT")
        raw = _require_present(block, "artifact_identity", "subject", "scope=EXACT")
        _require(isinstance(raw, str), f"subject.artifact_identity must be str, got {type(raw).__name__}")
        try:
            canonical = canonical_artifact_identity(raw)
        except PrimitiveValidationError as exc:
            raise ApplicabilityError(f"subject.artifact_identity is not a valid artifact identity: {raw!r} ({exc})") from exc
        _require(
            raw == canonical,
            f"subject.artifact_identity must already be canonical: got {raw!r}, canonical is {canonical!r}",
        )
    elif scope == "FAMILY":
        _forbid(block, ("artifact_identity",), "subject", "scope=FAMILY")
        family = _require_present(block, "model_family", "subject", "scope=FAMILY")
        _require(
            isinstance(family, str) and bool(_MODEL_FAMILY_RE.fullmatch(family)),
            f"subject.model_family must be a reference token, got {family!r}",
        )
    else:
        _forbid(block, ("artifact_identity", "model_family"), "subject", "scope=ALL")
    return block


def _split_clause(clause: str) -> tuple[str, str]:
    for operator in _RANGE_OPERATORS:
        if clause.startswith(operator):
            return operator, clause[len(operator):]
    raise ApplicabilityError(
        f"runtime.version.range clause must start with one of {_RANGE_OPERATORS}, got {clause!r}"
    )


def validate_range(spec: object, scheme: object) -> str:
    """Each clause is parsed under its declared scheme; no generic permissive spelling.

    Public entry point, so the scheme is checked here too — a caller reaching it directly
    must get a typed failure, not a KeyError from the token table.
    """
    _require(
        scheme in _RANGE_SCHEMES,
        f"runtime.version.scheme must be one of {_RANGE_SCHEMES}, got {scheme!r}",
    )
    _require(isinstance(spec, str), f"runtime.version.range must be str, got {type(spec).__name__}")
    _require(bool(spec.strip()), "runtime.version.range must not be empty")  # type: ignore[union-attr]

    if scheme == "pep440":
        for clause in spec.split(","):  # type: ignore[union-attr]
            _require(bool(clause.strip()), f"runtime.version.range has an empty clause: {spec!r}")
        try:
            SpecifierSet(spec)  # type: ignore[arg-type]
        except InvalidSpecifier as exc:
            raise ApplicabilityError(f"runtime.version.range is not a valid pep440 specifier: {spec!r} ({exc})") from exc
        return spec  # type: ignore[return-value]

    token = _SCHEME_TOKENS[scheme]
    for clause in spec.split(","):  # type: ignore[union-attr]
        stripped = clause.strip()
        _require(bool(stripped), f"runtime.version.range has an empty clause: {spec!r}")
        _, version = _split_clause(stripped)
        _require(
            bool(token.fullmatch(version)),
            f"runtime.version.range clause {stripped!r} is not a {scheme} version token",
        )
    return spec  # type: ignore[return-value]


def _validate_version(value: object) -> dict:
    block = _require_mapping(value, "runtime.version")
    _reject_unknown(block, VERSION_FIELDS, "runtime.version")
    scope = _require_present(block, "scope", "runtime.version", "selector")
    _require(scope in VERSION_SCOPES, f"runtime.version.scope must be one of {VERSION_SCOPES}, got {scope!r}")

    if scope == "EXACT":
        _forbid(block, ("range", "scheme"), "runtime.version", "scope=EXACT")
        exact = _require_present(block, "exact", "runtime.version", "scope=EXACT")
        _require(
            isinstance(exact, str) and bool(_VERSION_TOKEN_RE.fullmatch(exact)),
            f"runtime.version.exact must be a version token, got {exact!r}",
        )
    elif scope == "RANGE":
        _forbid(block, ("exact",), "runtime.version", "scope=RANGE")
        spec = _require_present(block, "range", "runtime.version", "scope=RANGE")
        scheme = _require_present(block, "scheme", "runtime.version", "scope=RANGE")
        _require(
            scheme in _RANGE_SCHEMES,
            f"runtime.version.scheme must be one of {_RANGE_SCHEMES}, got {scheme!r}",
        )
        validate_range(spec, scheme)  # type: ignore[arg-type]
    else:
        _forbid(block, ("exact", "range", "scheme"), "runtime.version", f"scope={scope}")
    return block


def validate_runtime_selector(value: object) -> dict:
    block = _require_mapping(value, "runtime")
    _reject_unknown(block, RUNTIME_FIELDS, "runtime")
    family = _require_present(block, "family", "runtime", "selector")
    _require(
        family in RUNTIME_FAMILY_SELECTORS,
        f"runtime.family must be one of {RUNTIME_FAMILY_SELECTORS}, got {family!r}",
    )
    version = _validate_version(_require_present(block, "version", "runtime", "selector"))
    if block.get("image_digest") is not None:
        validate_sha256_digest(block["image_digest"], "runtime.image_digest")

    # A family-independent assertion cannot simultaneously pin one family's build.
    if family == RUNTIME_FAMILY_ALL:
        _require(
            version["scope"] not in ("EXACT", "RANGE"),
            f"runtime.family=ALL contradicts version.scope={version['scope']}: a version that "
            "spans every runtime cannot also name one runtime's build",
        )
        _require(
            block.get("image_digest") is None,
            "runtime.family=ALL contradicts an image_digest: one image belongs to one family",
        )
    return block


def validate_platform_selector(value: object) -> dict:
    block = _require_mapping(value, "platform")
    _reject_unknown(block, PLATFORM_FIELDS, "platform")
    device_class = _require_present(block, "device_class", "platform", "selector")
    _require(
        device_class in DEVICE_CLASSES,
        f"platform.device_class must be one of {DEVICE_CLASSES}, got {device_class!r}",
    )
    if block.get("hardware_profile_hash") is not None:
        validate_bare_hash(block["hardware_profile_hash"], "platform.hardware_profile_hash")
    if block.get("device_descriptor_digest") is not None:
        validate_sha256_digest(block["device_descriptor_digest"], "platform.device_descriptor_digest")

    # A platform-independent assertion cannot carry one machine's descriptor.
    if device_class == DEVICE_CLASS_ALL:
        narrowing = sorted(
            name
            for name in ("hardware_profile_hash", "device_descriptor_digest")
            if block.get(name) is not None
        )
        _require(
            not narrowing,
            f"platform.device_class=ALL contradicts field(s): {', '.join(narrowing)}; a digest "
            "describes one machine class, not every one",
        )
    return block


def validate_applicability(value: object) -> dict:
    block = _require_mapping(value, "applicability")
    missing = [name for name in APPLICABILITY_FIELDS if name not in block]
    _require(not missing, f"applicability missing required selector(s): {', '.join(missing)}")
    _reject_unknown(block, APPLICABILITY_FIELDS, "applicability")
    validate_subject_selector(block["subject"])
    validate_runtime_selector(block["runtime"])
    validate_platform_selector(block["platform"])
    return block


def matches_device_class(value: object, device_class: object) -> bool:
    """Does this selector reach that concrete machine class? Reach only — never authority.

    The question is asked against one real class, so `ALL` is not admissible on the asking
    side: a caller holding no platform cannot be told that every record applies to it.
    """
    block = validate_applicability(value)
    _require(
        device_class in PLATFORMS,
        f"device_class must be one concrete class from {PLATFORMS}, got {device_class!r}",
    )
    selector = block["platform"]["device_class"]
    return selector in (device_class, DEVICE_CLASS_ALL)


def classify_authorization(value: object) -> str:
    """Reports capability only: an UNSPECIFIED runtime version names no build, so it cannot
    authorize a profile, reject a cell, or prove version-specific incompatibility alone."""
    block = validate_applicability(value)
    if block["runtime"]["version"]["scope"] == "UNSPECIFIED":
        return REQUIRES_DERIVATION
    return AUTHORIZATION_CAPABLE


def validate_authority_id(value: object) -> str:
    """`<namespace>:<canonical-value>` — the value keeps the provider's own spelling."""
    _require(isinstance(value, str), f"authority id must be str, got {type(value).__name__}")
    namespace, separator, actor = value.partition(":")  # type: ignore[union-attr]
    _require(bool(separator), f"authority id must be <namespace>:<value>, got {value!r}")
    _require(
        namespace in AUTHORITY_NAMESPACES,
        f"authority id namespace must be one of {AUTHORITY_NAMESPACES}, got {namespace!r}",
    )
    _require(bool(actor), f"authority id value must be non-empty: {value!r}")
    _require(
        bool(_AUTHORITY_VALUE_RE.fullmatch(actor)),
        f"authority id value contains disallowed characters: {actor!r}",
    )
    return value  # type: ignore[return-value]
