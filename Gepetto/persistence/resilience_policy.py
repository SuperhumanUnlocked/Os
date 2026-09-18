# ---
# Header_Standard: "V1.4"
# Title: "Resilience Policy Loader"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/resilience_policy.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Typed loader for the MK resilience policy with a hardcoded fail-closed fallback; persistence reads MK directly, pre-M2."
# DocID: "a1b2c3d4e5f67890123456789abc0009"
# Visibility: "Visible"
# Calls: ["Gepetto.MK.Policies.ResiliencePolicy"]
# DependsOn: []
# ---
"""
Resilience policy loader.

MK owns the policy (severity gradient, circuit-breaker thresholds,
classification vocabulary); persistence reads it directly at bootstrap,
before M2 is up — NOT via M2's runtime governance bundle.

The immunity system must not die before it checks a single DB. If
``resilience_policy.yaml`` is missing, unreadable, invalid YAML, or fails
schema validation, ``load_resilience_policy`` returns a hardcoded
fail-closed fallback (only ``ok`` and ``missing_empty`` boot; every other
class fails closed) and records the load failure as a fault. The fallback
is built through the *same* parse/validation path as the file, so there is
one policy type model, never a second format for the panic button.

``load_resilience_policy`` never raises on a bad policy file: it always
returns a ``PolicyLoadResult`` whose ``source`` (``"file"`` vs
``"fallback"``) and ``faults`` make the degraded state visible. Callers
(the ``resilience-policy-check`` CLI now; AP-5/AP-6 at boot) decide what a
fallback means — it is safe, but never silently green.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml

from Gepetto.config.yaml_strict import strict_safe_load

logger = logging.getLogger(__name__)

# Canonical MK policy location (Gepetto/MK/policies/resilience_policy.yaml).
_DEFAULT_POLICY_PATH = (
    Path(__file__).resolve().parent.parent
    / "MK" / "policies" / "resilience_policy.yaml"
)

_TOP_LEVEL_KEY = "resilience_policy"

# Export validate-before-overwrite default. MK-owned; a policy file's
# `validation.min_row_fraction_default` overrides it. Applied when the
# `validation` section is absent so older files and the fallback stay valid
# through the one parse path.
_DEFAULT_MIN_ROW_FRACTION = 0.8

# Failure classes the severity gradient must cover. A policy missing any of
# these fails validation and engages the fallback.
_REQUIRED_FAILURE_CLASSES = frozenset({
    "ok",
    "missing_empty",
    "file_header_corruption",
    "schema_drift",
    "cross_db_fk_inconsistency",
    "data_drift",
    "semantic_validation_unavailable",
    "non_authoritative_db",
})


class BootDecision(StrEnum):
    """Tri-state boot outcome for a failure class."""
    YES = "yes"
    NO = "no"
    CONDITIONAL = "conditional"


class PolicyLoadFault(StrEnum):
    """Why the policy file could not be used (fallback engaged)."""
    MISSING_FILE = "missing_file"
    UNREADABLE = "unreadable"
    INVALID_YAML = "invalid_yaml"
    VALIDATION_ERROR = "validation_error"


class PolicyValidationError(ValueError):
    """The raw policy mapping does not satisfy the schema."""


@dataclass(frozen=True)
class FailureSeverityRule:
    """Boot/degrade/fail-closed outcome for one failure class."""
    failure_class: str
    boot: BootDecision
    degraded: bool
    fail_closed: bool


@dataclass(frozen=True)
class CircuitBreakerPolicy:
    """Bounds on automatic recovery attempts."""
    max_attempts: int
    window_minutes: int
    stabilization_minutes: int


@dataclass(frozen=True)
class ClassificationVocabulary:
    """Approved table/column class names."""
    table_classes: tuple[str, ...]
    column_classes: tuple[str, ...]


@dataclass(frozen=True)
class ValidationPolicy:
    """Export validate-before-overwrite thresholds.

    Per-table overrides are deferred until a real multi-table divergence
    exists; today every managed DB has a single durable-curated table.
    """
    min_row_fraction_default: float


@dataclass(frozen=True)
class ResiliencePolicy:
    """The full MK resilience policy, validated."""
    policy_version: int
    severity_gradient: Mapping[str, FailureSeverityRule]
    circuit_breaker: CircuitBreakerPolicy
    classification_vocabulary: ClassificationVocabulary
    validation: ValidationPolicy


@dataclass(frozen=True)
class PolicyLoadResult:
    """Outcome of a policy load.

    ``source`` is ``"file"`` if the YAML loaded and validated, else
    ``"fallback"``; ``faults`` is empty on a clean load and populated when the
    fallback engaged. ``path`` is the path attempted.
    """
    policy: ResiliencePolicy
    source: Literal["file", "fallback"]
    path: Path
    faults: tuple[PolicyLoadFault, ...]


# ==========================================================================
# Parsing / validation
# ==========================================================================


def _parse_boot(value: object) -> BootDecision:
    """Map a YAML ``boot`` value (bool or ``"conditional"``) to BootDecision."""
    if value is True:
        return BootDecision.YES
    if value is False:
        return BootDecision.NO
    if isinstance(value, str) and value.strip().lower() == "conditional":
        return BootDecision.CONDITIONAL
    raise PolicyValidationError(
        f"boot must be true, false, or 'conditional'; got {value!r}"
    )


def _parse_severity_rule(name: str, raw: object) -> FailureSeverityRule:
    if not isinstance(raw, Mapping):
        raise PolicyValidationError(
            f"severity_gradient[{name!r}] must be a mapping; got {type(raw)}"
        )
    for key in ("boot", "degraded", "fail_closed"):
        if key not in raw:
            raise PolicyValidationError(
                f"severity_gradient[{name!r}] missing {key!r}"
            )
    degraded = raw["degraded"]
    fail_closed = raw["fail_closed"]
    if not isinstance(degraded, bool) or not isinstance(fail_closed, bool):
        raise PolicyValidationError(
            f"severity_gradient[{name!r}] degraded/fail_closed must be bool"
        )
    return FailureSeverityRule(
        failure_class=name,
        boot=_parse_boot(raw["boot"]),
        degraded=degraded,
        fail_closed=fail_closed,
    )


def _parse_int(section: Mapping, key: str, where: str) -> int:
    if key not in section:
        raise PolicyValidationError(f"{where} missing {key!r}")
    value = section[key]
    # bool is an int subclass; reject it explicitly.
    if not isinstance(value, int) or isinstance(value, bool):
        raise PolicyValidationError(f"{where}.{key} must be an int; got {value!r}")
    return value


def _parse_str_list(section: Mapping, key: str, where: str) -> tuple[str, ...]:
    if key not in section:
        raise PolicyValidationError(f"{where} missing {key!r}")
    value = section[key]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise PolicyValidationError(f"{where}.{key} must be a list of strings")
    return tuple(value)


def _parse_validation(raw: Mapping) -> ValidationPolicy:
    """Parse the optional ``validation`` section (safe default if absent)."""
    section = raw.get("validation")
    if section is None:
        return ValidationPolicy(
            min_row_fraction_default=_DEFAULT_MIN_ROW_FRACTION
        )
    if not isinstance(section, Mapping):
        raise PolicyValidationError("validation must be a mapping")
    frac = section.get("min_row_fraction_default", _DEFAULT_MIN_ROW_FRACTION)
    if isinstance(frac, bool) or not isinstance(frac, (int, float)):
        raise PolicyValidationError(
            "validation.min_row_fraction_default must be a number"
        )
    frac = float(frac)
    if not 0.0 <= frac <= 1.0:
        raise PolicyValidationError(
            "validation.min_row_fraction_default must be in [0.0, 1.0]"
        )
    return ValidationPolicy(min_row_fraction_default=frac)


def parse_policy(raw: object) -> ResiliencePolicy:
    """Validate a raw ``resilience_policy`` mapping into a ResiliencePolicy.

    Raises ``PolicyValidationError`` on any structural problem. Used for both
    the file and the hardcoded fallback — one validation path, no bypass.
    """
    if not isinstance(raw, Mapping):
        raise PolicyValidationError(
            f"{_TOP_LEVEL_KEY!r} section must be a mapping; got {type(raw)}"
        )

    version = _parse_int(raw, "policy_version", _TOP_LEVEL_KEY)

    gradient_raw = raw.get("severity_gradient")
    if not isinstance(gradient_raw, Mapping):
        raise PolicyValidationError("severity_gradient must be a mapping")
    gradient = {
        name: _parse_severity_rule(name, rule)
        for name, rule in gradient_raw.items()
    }
    missing = _REQUIRED_FAILURE_CLASSES - set(gradient)
    if missing:
        raise PolicyValidationError(
            f"severity_gradient missing required classes: {sorted(missing)}"
        )

    cb_raw = raw.get("circuit_breaker")
    if not isinstance(cb_raw, Mapping):
        raise PolicyValidationError("circuit_breaker must be a mapping")
    circuit_breaker = CircuitBreakerPolicy(
        max_attempts=_parse_int(cb_raw, "max_attempts", "circuit_breaker"),
        window_minutes=_parse_int(cb_raw, "window_minutes", "circuit_breaker"),
        stabilization_minutes=_parse_int(
            cb_raw, "stabilization_minutes", "circuit_breaker"
        ),
    )

    vocab_raw = raw.get("classification_vocabulary")
    if not isinstance(vocab_raw, Mapping):
        raise PolicyValidationError("classification_vocabulary must be a mapping")
    vocabulary = ClassificationVocabulary(
        table_classes=_parse_str_list(
            vocab_raw, "table_classes", "classification_vocabulary"
        ),
        column_classes=_parse_str_list(
            vocab_raw, "column_classes", "classification_vocabulary"
        ),
    )

    validation = _parse_validation(raw)

    return ResiliencePolicy(
        policy_version=version,
        severity_gradient=gradient,
        circuit_breaker=circuit_breaker,
        classification_vocabulary=vocabulary,
        validation=validation,
    )


# ==========================================================================
# Hardcoded fail-closed fallback
# ==========================================================================

# Safest defaults: only `ok` and `missing_empty` boot; every other class
# fails closed. Built through the same parse path as the file so it cannot
# drift from the policy type model.
_FALLBACK_RAW: dict = {
    "policy_version": 0,
    "severity_gradient": {
        "ok": {"boot": True, "degraded": False, "fail_closed": False},
        "missing_empty": {"boot": True, "degraded": False, "fail_closed": False},
        "file_header_corruption":
            {"boot": False, "degraded": False, "fail_closed": True},
        "schema_drift": {"boot": False, "degraded": False, "fail_closed": True},
        "cross_db_fk_inconsistency":
            {"boot": False, "degraded": False, "fail_closed": True},
        "data_drift": {"boot": False, "degraded": False, "fail_closed": True},
        "semantic_validation_unavailable":
            {"boot": False, "degraded": False, "fail_closed": True},
        "non_authoritative_db":
            {"boot": False, "degraded": False, "fail_closed": True},
    },
    "circuit_breaker": {
        "max_attempts": 1,
        "window_minutes": 30,
        "stabilization_minutes": 10,
    },
    "classification_vocabulary": {
        "table_classes": ["durable-curated", "transient-runtime"],
        "column_classes": [
            "seedable-public",
            "seedable-local",
            "secret-never-seed",
            "runtime-never-seed",
        ],
    },
    "validation": {"min_row_fraction_default": 0.8},
}

# Validated at import so a broken fallback is a build-time failure, not a
# silent panic-button bug.
DEFAULT_FAIL_CLOSED_POLICY: ResiliencePolicy = parse_policy(_FALLBACK_RAW)


# ==========================================================================
# Loader
# ==========================================================================


def load_resilience_policy(path: Path | None = None) -> PolicyLoadResult:
    """Load the MK resilience policy, falling back to fail-closed defaults.

    Never raises on a bad policy file. Any of missing / unreadable / invalid
    YAML / failed validation engages ``DEFAULT_FAIL_CLOSED_POLICY`` and is
    recorded in ``faults`` with ``source="fallback"``. ``path`` defaults to the
    canonical MK location.

    A mapping that declares one key twice counts as invalid YAML and takes the
    ``INVALID_YAML`` fallback. Previously the duplicate resolved silently and a
    dropped policy field never reached this fallback at all.
    """
    path = Path(path) if path is not None else _DEFAULT_POLICY_PATH

    def _fallback(fault: PolicyLoadFault, detail: str) -> PolicyLoadResult:
        logger.warning(
            "resilience policy fallback engaged (%s): %s", fault.value, detail
        )
        return PolicyLoadResult(
            policy=DEFAULT_FAIL_CLOSED_POLICY,
            source="fallback",
            path=path,
            faults=(fault,),
        )

    if not path.exists():
        return _fallback(PolicyLoadFault.MISSING_FILE, f"not found: {path}")

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return _fallback(PolicyLoadFault.UNREADABLE, str(e))

    try:
        raw = strict_safe_load(text)
    except yaml.YAMLError as e:
        return _fallback(PolicyLoadFault.INVALID_YAML, str(e))

    if not isinstance(raw, Mapping) or _TOP_LEVEL_KEY not in raw:
        return _fallback(
            PolicyLoadFault.VALIDATION_ERROR,
            f"top-level {_TOP_LEVEL_KEY!r} key missing",
        )

    try:
        policy = parse_policy(raw[_TOP_LEVEL_KEY])
    except PolicyValidationError as e:
        return _fallback(PolicyLoadFault.VALIDATION_ERROR, str(e))

    return PolicyLoadResult(
        policy=policy,
        source="file",
        path=path,
        faults=(),
    )
