# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L4 Warm Measurement v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.L4WarmMeasurementV1"
# FilePath: "Gepetto/E3/llmac/contracts/l4_warm_measurement_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed warm-measurement record: one measurement-device identity, warm-up trials kept
#   in their own list, and measured trials carrying raw timing, token and memory readings in
#   named units. Shape only -- it resolves no binding and derives no rate.
# Version: "0.1.0"
# DocID: "e3-llmac-l4-warm-measurement-v1-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Warm-up is excluded by structure, not by a flag. The two lists never merge, so no reader can
average a warm-up into a measured aggregate by forgetting to check a boolean, and a record with
no warm-up at all is refused -- a measurement with nothing before it is a cold one mislabelled.

The phase is closed to WARM for the same reason. Admitting a cold-start value here would put two
incomparable measurements in one schema, and the first consumer to iterate the list would merge
them.

The device is a property of the measurement, not of a trial, so it is declared once and cannot
disagree with itself. Agreement with the real descriptor and observation artifacts is checked
where those artifacts are available; this module carries the shape and the binding grammar only,
and resolves nothing -- the same split `qualification_plan_v1` draws.

Telemetry is present or explained, never merely missing. A trial either carries every reading
or carries a visible error and nothing else; there is no third state in which a number is absent
because the harness forgot it.

Units live in the field names. A duration is `_s`, a byte count is `_bytes`; a value cannot
arrive in another unit without arriving in another field, so no separate unit declaration can
drift away from the data.
"""

from __future__ import annotations

import math
import re

SCHEMA_FIELD = "l4_warm_measurement_schema_version"
SCHEMA_V1 = 1

# Closed to one value on purpose: see the module docstring.
MEASUREMENT_PHASE_WARM = "WARM"
MEASUREMENT_PHASES = (MEASUREMENT_PHASE_WARM,)

DEVICE_FIELDS = (
    "device_id",
    "device_descriptor_binding_ref",
    "descriptor_digest",
    "observation_digest",
)

# Raw readings only. Inter-token latency and every rate are deterministic functions of these
# and are derived by the evaluator, so a record cannot carry a rate that disagrees with them.
MEASURED_FIELDS = (
    "ttft_s",
    "end_to_end_s",
    "input_tokens",
    "output_tokens",
    "peak_accelerator_memory_bytes",
    "steady_accelerator_memory_bytes",
    "host_memory_bytes",
    "finish_reason",
)

TRIAL_FIELDS = ("trial_index",) + MEASURED_FIELDS + ("visible_error",)

DURATION_FIELDS = ("ttft_s", "end_to_end_s")
COUNT_FIELDS = (
    "input_tokens",
    "output_tokens",
    "peak_accelerator_memory_bytes",
    "steady_accelerator_memory_bytes",
    "host_memory_bytes",
)

RECORD_FIELDS = (
    SCHEMA_FIELD,
    "task_kind",
    "measurement_phase",
    "measurement_device",
    "warmup_trials",
    "measured_trials",
)

_LABEL = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_HEX64 = r"[0-9a-f]{64}"
_ID_RE = re.compile(rf"\A{_LABEL}\Z")
_DIGEST_RE = re.compile(rf"\A{_HEX64}\Z")

BINDING_SCHEME = "catalog"

# Declared independently of the ledger's grammar and proven interoperable with
# `ledger.catalog.BINDING_RE` by test: a record that read its own grammar off the resolver
# would inverse the direction it exists to constrain.
BINDING_RE = re.compile(
    rf"\A{BINDING_SCHEME}:(?P<entry>{_LABEL})/(?P<version>{_LABEL})/(?P<frozen>{_HEX64})\Z"
)


class L4WarmMeasurementError(ValueError):
    """A warm-measurement record was refused. Never a statement about the candidate."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise L4WarmMeasurementError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _require_exact_fields(block: dict, fields: tuple, label: str) -> None:
    missing = sorted(set(fields) - set(block))
    unknown = sorted(set(block) - set(fields))
    _require(not missing, f"{label} is missing {', '.join(missing)}")
    _require(not unknown, f"{label} carries unknown field(s) {', '.join(unknown)}")


def _require_positive_duration(value: object, label: str) -> float:
    _require(
        isinstance(value, (int, float)) and not isinstance(value, bool),
        f"{label} must be a number of seconds, got {value!r}",
    )
    _require(math.isfinite(value), f"{label} must be finite, got {value!r}")  # type: ignore[arg-type]
    _require(value > 0, f"{label} must be greater than zero, got {value!r}")  # type: ignore[operator]
    return float(value)  # type: ignore[arg-type]


def _require_positive_count(value: object, label: str) -> int:
    _require(
        type(value) is int, f"{label} must be an integer, got {type(value).__name__}"
    )
    _require(value > 0, f"{label} must be greater than zero, got {value!r}")  # type: ignore[operator]
    return value  # type: ignore[return-value]


def validate_device(value: object, label: str = "measurement_device") -> dict:
    """The four identities every attributable measurement binds. Checked, never resolved."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, DEVICE_FIELDS, label)
    _require(
        isinstance(block["device_id"], str) and _ID_RE.fullmatch(block["device_id"]),
        f"{label}.device_id is malformed: {block['device_id']!r}",
    )
    _require(
        isinstance(block["device_descriptor_binding_ref"], str)
        and BINDING_RE.fullmatch(block["device_descriptor_binding_ref"]),
        f"{label}.device_descriptor_binding_ref must be "
        f"'{BINDING_SCHEME}:<entry_id>/<version>/<64-hex frozen digest>', "
        f"got {block['device_descriptor_binding_ref']!r}",
    )
    for name in ("descriptor_digest", "observation_digest"):
        _require(
            isinstance(block[name], str) and _DIGEST_RE.fullmatch(block[name]),
            f"{label}.{name} must be a 64-hex digest, got {block[name]!r}",
        )
    return block


def parse_device_binding_ref(value: object) -> tuple[str, str, str]:
    """Entry id, version and frozen digest. A read of the reference, never a lookup.

    The frozen digest is the catalog's authorizing-event digest and is a different number
    from `descriptor_digest`, which is taken over the descriptor's expectation. Only the
    catalog can check the first; this module never pretends to.
    """
    _require(
        isinstance(value, str), f"a binding ref must be a string, got {type(value).__name__}"
    )
    match = BINDING_RE.fullmatch(value)  # type: ignore[arg-type]
    _require(match is not None, f"malformed device_descriptor_binding_ref {value!r}")
    return match.group("entry"), match.group("version"), match.group("frozen")  # type: ignore[union-attr]


def validate_trial(value: object, position: int, label: str) -> dict:
    """One trial: every reading, or a visible error and no readings at all."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, TRIAL_FIELDS, label)
    _require(
        block["trial_index"] == position,
        f"{label}.trial_index must be {position}, got {block['trial_index']!r}; trial order "
        f"is the record's and a trial cannot number itself out of its own place",
    )

    error = block["visible_error"]
    _require(
        error is None or (isinstance(error, str) and bool(error.strip())),
        f"{label}.visible_error must be null or a non-empty string, got {error!r}",
    )
    if error is not None:
        # The error explains the absence. Without this rule a forgotten reading and a failed
        # request would look the same, and only one of them says anything about the candidate.
        present = sorted(name for name in MEASURED_FIELDS if block[name] is not None)
        _require(
            not present,
            f"{label} carries a visible error and still reports {', '.join(present)}; a trial "
            f"that visibly failed measured nothing",
        )
        return block

    absent = sorted(name for name in MEASURED_FIELDS if block[name] is None)
    _require(
        not absent,
        f"{label} is missing {', '.join(absent)} and names no visible error; mandatory "
        f"telemetry is refused when absent, never read as a zero",
    )
    for name in DURATION_FIELDS:
        _require_positive_duration(block[name], f"{label}.{name}")
    for name in COUNT_FIELDS:
        _require_positive_count(block[name], f"{label}.{name}")
    _require(
        isinstance(block["finish_reason"], str) and bool(block["finish_reason"].strip()),
        f"{label}.finish_reason must be a non-empty string, got {block['finish_reason']!r}",
    )
    _require(
        block["steady_accelerator_memory_bytes"] <= block["peak_accelerator_memory_bytes"],
        f"{label} reports steady memory above peak, which is not a state a device can be in",
    )
    _require(
        block["end_to_end_s"] >= block["ttft_s"],
        f"{label} ends before its first token arrived: end_to_end_s "
        f"{block['end_to_end_s']!r} < ttft_s {block['ttft_s']!r}",
    )
    if block["output_tokens"] > 1:
        _require(
            block["end_to_end_s"] > block["ttft_s"],
            f"{label} reports {block['output_tokens']} output tokens with no decode window; "
            f"tokens after the first cannot arrive at the first one's timestamp",
        )
    return block


def validate_trials(value: object, label: str, *, allow_empty: bool) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    if not allow_empty:
        _require(bool(value), f"{label} must carry at least one trial")  # type: ignore[arg-type]
    return [
        validate_trial(entry, position, f"{label}[{position}]")
        for position, entry in enumerate(value)  # type: ignore[arg-type]
    ]


def validate(value: object, label: str = "l4_warm_measurement") -> dict:
    """Closed: an unknown field is a producer defect, never something to ignore."""
    block = _require_mapping(value, label)
    _require_exact_fields(block, RECORD_FIELDS, label)
    stated = block[SCHEMA_FIELD]
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    _require(
        isinstance(block["task_kind"], str) and bool(block["task_kind"].strip()),
        f"{label}.task_kind must be a non-empty string, got {block['task_kind']!r}",
    )
    _require(
        block["measurement_phase"] in MEASUREMENT_PHASES,
        f"{label}.measurement_phase must be one of {MEASUREMENT_PHASES}, got "
        f"{block['measurement_phase']!r}; a cold-start measurement is a different task and "
        f"admitting it here would let the two aggregate together",
    )
    validate_device(block["measurement_device"], f"{label}.measurement_device")
    validate_trials(block["warmup_trials"], f"{label}.warmup_trials", allow_empty=False)
    validate_trials(block["measured_trials"], f"{label}.measured_trials", allow_empty=False)
    return block


def build_trial(
    *,
    trial_index: int,
    ttft_s=None,
    end_to_end_s=None,
    input_tokens=None,
    output_tokens=None,
    peak_accelerator_memory_bytes=None,
    steady_accelerator_memory_bytes=None,
    host_memory_bytes=None,
    finish_reason=None,
    visible_error=None,
) -> dict:
    """Authoring helper so a producer and a test build the one shape."""
    return {
        "trial_index": trial_index,
        "ttft_s": ttft_s,
        "end_to_end_s": end_to_end_s,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "peak_accelerator_memory_bytes": peak_accelerator_memory_bytes,
        "steady_accelerator_memory_bytes": steady_accelerator_memory_bytes,
        "host_memory_bytes": host_memory_bytes,
        "finish_reason": finish_reason,
        "visible_error": visible_error,
    }


def build(*, task_kind: str, measurement_device: dict, warmup_trials, measured_trials) -> dict:
    return {
        SCHEMA_FIELD: SCHEMA_V1,
        "task_kind": task_kind,
        "measurement_phase": MEASUREMENT_PHASE_WARM,
        "measurement_device": dict(measurement_device),
        "warmup_trials": [dict(trial) for trial in warmup_trials],
        "measured_trials": [dict(trial) for trial in measured_trials],
    }
