"""Run manifest construction + state machine (ML H2, concept §3.3).

Pure construction and transition validation; atomic persistence is AP-4.
"""

from __future__ import annotations

from Gepetto.E3.llmac.identity import validate_id, validate_run_event_id

MANIFEST_SCHEMA_VERSION = 1

RUN_KINDS = ("PRP", "QUALIFICATION")
QUALIFICATION_LAYERS = ("L0", "L1", "L2", "L3", "L4", "L5")

RUN_STATES = (
    "PLANNED",
    "AWAITING_MANUAL_LAUNCH",
    "AWAITING_EVIDENCE",
    "READY",
    "RUNNING",
    "COMPLETED",
    "ABORTED",
    "INVALID",
)

TERMINAL_STATES = ("COMPLETED", "ABORTED", "INVALID")

# INVALID is reachable from every evidence/execution step, but not from PLANNED:
# nothing has been observed yet, so there is no evidence to invalidate.
LEGAL_TRANSITIONS = {
    "PLANNED": ("AWAITING_MANUAL_LAUNCH", "ABORTED"),
    "AWAITING_MANUAL_LAUNCH": ("AWAITING_EVIDENCE", "ABORTED", "INVALID"),
    "AWAITING_EVIDENCE": ("READY", "ABORTED", "INVALID"),
    "READY": ("RUNNING", "ABORTED", "INVALID"),
    "RUNNING": ("COMPLETED", "ABORTED", "INVALID"),
    "COMPLETED": ("INVALID",),
    "ABORTED": (),
    "INVALID": (),
}

RUNTIME_HINT_CLASSES = ("a", "b", "c", "d")

H2_FIELDS = (
    "expanded_subject_id",
    "device_state_at_start",
    "request_params",
    "task_reference",
    "layer",
    "run_spec_id",
    "run_event_id",
    "attempt",
    "seed",
    "timestamps",
    "confirmed_backend_parser",
    "run_validity",
    "invalid_reasons",
    "assessment_outcome",
    "measured_metrics",
    "judged_results",
    "evidence_refs",
    "harness_commit",
    "assessment_code_version",
    "qualification_id",
)

TIMESTAMP_FIELDS = ("queued_at", "started_at", "first_token_at", "ended_at")


class ManifestContractError(ValueError):
    """Manifest violates H2 minimum fields or the §3.3 state machine."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestContractError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_layer(run_kind: object, qualification_layer: object) -> None:
    _require(run_kind in RUN_KINDS, f"run_kind invalid: {run_kind!r}")
    if run_kind == "PRP":
        _require(
            qualification_layer is None,
            f"PRP runs carry no qualification_layer, got {qualification_layer!r}",
        )
    else:
        _require(
            qualification_layer in QUALIFICATION_LAYERS,
            f"QUALIFICATION runs require a layer in {QUALIFICATION_LAYERS}, got {qualification_layer!r}",
        )


def validate_runtime_hints(value: object) -> list[dict]:
    _require(isinstance(value, list), "runtime_hints must be a list")
    for entry in value:  # type: ignore[union-attr]
        hint = _require_mapping(entry, "runtime_hints entry")
        for field in ("hint_class", "future_break", "note"):
            _require(field in hint, f"runtime_hints entry missing field: {field}")
        _require(
            hint["hint_class"] in RUNTIME_HINT_CLASSES,
            f"runtime_hints.hint_class invalid: {hint['hint_class']!r}",
        )
        _require(
            isinstance(hint["future_break"], bool),
            "runtime_hints.future_break must be a bool",
        )
    return list(value)  # type: ignore[arg-type]


def validate_effective_config_diff(value: object) -> dict:
    diff = _require_mapping(value, "effective_config_diff")
    for field in ("requested", "effective", "divergences"):
        _require(field in diff, f"effective_config_diff missing field: {field}")
    _require_mapping(diff["requested"], "effective_config_diff.requested")
    _require_mapping(diff["effective"], "effective_config_diff.effective")
    _require(isinstance(diff["divergences"], list), "effective_config_diff.divergences must be a list")
    return diff


def validate_probe_results(value: object) -> list[dict]:
    _require(isinstance(value, list), "probe_results must be a list")
    for entry in value:  # type: ignore[union-attr]
        probe = _require_mapping(entry, "probe_results entry")
        for field in ("probe_id", "carried_by", "finish_reason"):
            _require(field in probe, f"probe_results entry missing field: {field}")
        _require(
            isinstance(probe["carried_by"], str) and bool(probe["carried_by"]),
            "probe_results.carried_by must be a non-empty string",
        )
    return list(value)  # type: ignore[arg-type]


def validate_transition(current: object, target: object) -> None:
    _require(current in RUN_STATES, f"unknown current state: {current!r}")
    _require(target in RUN_STATES, f"unknown target state: {target!r}")
    allowed = LEGAL_TRANSITIONS[current]  # type: ignore[index]
    _require(
        target in allowed,
        f"illegal transition {current} -> {target}; legal targets: {allowed or '(terminal)'}",
    )


def transition(manifest: dict, target: str) -> dict:
    """Returns a new manifest; the input is never mutated (manifests are immutable, ML J3)."""
    current = _require_mapping(manifest, "manifest").get("run_state")
    validate_transition(current, target)
    return {**manifest, "run_state": target}


def create_manifest(
    *,
    run_kind: str,
    qualification_layer: object,
    run_spec_id: str,
    run_event_id: str,
    attempt: int,
    fields: dict,
) -> dict:
    """Builds a PLANNED manifest with the H2 minimum set present and typed."""
    validate_layer(run_kind, qualification_layer)
    validate_id(run_spec_id)
    validate_run_event_id(run_event_id)
    _require(
        isinstance(attempt, int) and not isinstance(attempt, bool) and attempt >= 1,
        f"attempt must be an int >= 1, got {attempt!r}",
    )
    supplied = _require_mapping(fields, "fields")

    manifest = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "run_kind": run_kind,
        "qualification_layer": qualification_layer,
        "run_state": "PLANNED",
        "run_spec_id": run_spec_id,
        "run_event_id": run_event_id,
        "attempt": attempt,
        "effective_config_diff": validate_effective_config_diff(
            supplied.get("effective_config_diff", {"requested": {}, "effective": {}, "divergences": []})
        ),
        "runtime_hints": validate_runtime_hints(supplied.get("runtime_hints", [])),
        "observability_gaps": list(supplied.get("observability_gaps", [])),
        "probe_results": validate_probe_results(supplied.get("probe_results", [])),
    }

    for field in H2_FIELDS:
        if field in manifest:
            continue
        _require(field in supplied, f"manifest missing H2 minimum field: {field}")
        manifest[field] = supplied[field]

    validate_id(manifest["expanded_subject_id"])
    timestamps = _require_mapping(manifest["timestamps"], "timestamps")
    for field in TIMESTAMP_FIELDS:
        _require(field in timestamps, f"timestamps missing field: {field}")

    if run_kind == "PRP":
        _require(
            manifest["qualification_id"] is None,
            "PRP runs carry no qualification_id",
        )
    return manifest
