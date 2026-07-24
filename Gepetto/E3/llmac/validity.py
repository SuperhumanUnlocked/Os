"""Two-axis gate: run validity then assessment outcome (ML C1-C5, concept §3.4).

Axis 1 decides whether a run counts as evidence at all; axis 2 only ever runs
on a VALID run. Pure evaluation over evidence dicts — no I/O, no clock.
"""

from __future__ import annotations

from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_ARGS_ECHO,
    EVIDENCE_KIND_REGISTRATION,
    LEGITIMATELY_ABSENT,
    parser_requested,
)

RUN_VALIDITY = ("VALID", "INVALID", "ABORTED")

INVALID_REASONS = (
    "HARNESS_DEFECT",
    "MANIFEST_MISMATCH",
    "PROFILE_MISMATCH",
    "FOREIGN_LOAD",
    "DEVICE_PRECONDITION",
    "BACKEND_SUBSTITUTION",
    "TELEMETRY_INCOMPLETE",
    "FIXTURE_INVALID",
    "UNCONTROLLED_RESTART",
)

ASSESSMENT_OUTCOMES = ("PASS", "FAIL", "INDETERMINATE")

FAILURE_CLASSES = (
    "API_PROTOCOL",
    "STREAMING",
    "PARSER",
    "SCHEMA",
    "TOOL_SELECTION",
    "TOOL_ARGUMENT",
    "TOOL_EXECUTION",
    "CHAIN_CONTROL",
    "CONTEXT_UTILIZATION",
    "UNSUPPORTED_CLAIM",
    "CODE_EXECUTION",
    "RESOURCE_LIMIT",
    "TIMEOUT",
    "OOM",
    "RUNTIME_START",
    "MODEL_LOAD",
)

INDETERMINATE_REASONS = (
    "JUDGE_DISAGREEMENT",
    "AMBIGUOUS_GROUND_TRUTH",
    "INSUFFICIENT_EVIDENCE",
    "OPERATOR_REVIEW_REQUIRED",
)

# §3.4 carve-out: this runtime never emits a tool-parser registration line, so
# absence is a known observability gap and must not read as TELEMETRY_INCOMPLETE.
PARSER_REGISTRATION_EXEMPT_RUNTIMES = ("trtllm-rc21",)

# The carve-out is a PRP-domain concession only. ML C5/C2 are unconditional, so a
# qualification run with unconfirmable telemetry stays TELEMETRY_INCOMPLETE.
EXEMPTION_RUN_KIND = "PRP"
PARSER_EXEMPTION_RUN_KIND = EXEMPTION_RUN_KIND

QUALIFICATION_RUN_KIND = "QUALIFICATION"

AXIS_PARSER = "parser"
AXIS_BACKEND = "backend"

# §6.A.4 — a name no runtime can be serving. Its ACCEPTANCE is the finding, not its rejection.
IDENTITY_CONTROL_MODEL = "gate-nonexistent-identity-control"
# A detail field, never a new invalid_reason: adding to that enum needs an ML amendment.
IDENTITY_CONTROL_DISABLED = "MODEL_NAME_VALIDATION_DISABLED"

CONTROL_PASS = "PASS"
CONTROL_FAIL = "FAIL"
CONTROL_NOT_PERFORMED = "NOT_PERFORMED"


class ValidityContractError(ValueError):
    """Evidence record is malformed in a way the gate cannot rule on."""


def _get(evidence: dict, key: str) -> object:
    if not isinstance(evidence, dict):
        raise ValidityContractError(f"evidence must be a mapping, got {type(evidence).__name__}")
    return evidence.get(key)


def _differs(observed: object, expected: object) -> bool:
    """Backend/parser identifiers are not case-significant ('PyTorch' == 'pytorch')."""
    return str(observed).casefold() != str(expected).casefold()


def parser_registration_exempt(runtime: object, run_kind: object) -> bool:
    """Fails closed: an absent or non-PRP run_kind gets the strict ML C5 reading."""
    return run_kind == EXEMPTION_RUN_KIND and runtime in PARSER_REGISTRATION_EXEMPT_RUNTIMES


def _evidence_kind_reasons(
    kind: object, run_kind: object, axis: str, gaps: list[str]
) -> list[str]:
    """Qualification demands registration on every axis; PRP accepts an echo but records it."""
    if run_kind == QUALIFICATION_RUN_KIND:
        if kind != EVIDENCE_KIND_REGISTRATION:
            return ["TELEMETRY_INCOMPLETE"]
        return []
    if kind == EVIDENCE_KIND_ARGS_ECHO:
        gaps.append(f"{axis}_evidence:{EVIDENCE_KIND_ARGS_ECHO}")
    return []


def evaluate_run_validity(evidence: dict) -> dict:
    """Axis 1. Returns verdict + every reason code that fired, plus observability gaps."""
    if not isinstance(evidence, dict):
        raise ValidityContractError(f"evidence must be a mapping, got {type(evidence).__name__}")

    if evidence.get("aborted"):
        return {
            "run_validity": "ABORTED",
            "invalid_reasons": [],
            "observability_gaps": [],
        }

    reasons: list[str] = []
    gaps: list[str] = []
    runtime = evidence.get("runtime")
    run_kind = evidence.get("run_kind")

    expected_backend = _get(evidence, "expected_backend")
    observed_backend = _get(evidence, "observed_backend")
    backend_kind = _get(evidence, "backend_evidence_kind")

    backend_absent = (
        observed_backend is None
        or observed_backend == LEGITIMATELY_ABSENT
        or backend_kind == LEGITIMATELY_ABSENT
    )

    if backend_absent:
        # No backend carve-out exists: every supported runtime emits a selection record.
        reasons.append("TELEMETRY_INCOMPLETE")
    else:
        if expected_backend is not None and _differs(observed_backend, expected_backend):
            reasons.append("BACKEND_SUBSTITUTION")
        if backend_kind is not None:
            reasons.extend(_evidence_kind_reasons(backend_kind, run_kind, AXIS_BACKEND, gaps))

    expected_parser = _get(evidence, "expected_parser")
    observed_parser = _get(evidence, "observed_parser")
    parser_kind = _get(evidence, "parser_evidence_kind")

    # LEGITIMATELY_ABSENT is a stated fact about the runtime, never a parser name,
    # so it must not be compared against the expected parser.
    parser_absent = (
        observed_parser is None
        or observed_parser == LEGITIMATELY_ABSENT
        or parser_kind == LEGITIMATELY_ABSENT
    )

    if parser_absent and not parser_requested(expected_parser):
        # Nothing was requested, so there is nothing for the runtime to confirm:
        # consistent, not a gap. A parser appearing anyway still reads as a
        # substitution below.
        pass
    elif parser_absent:
        if parser_registration_exempt(runtime, run_kind):
            gaps.append(f"parser_registration:{LEGITIMATELY_ABSENT}:{runtime}")
        else:
            reasons.append("TELEMETRY_INCOMPLETE")
    else:
        if expected_parser is not None and _differs(observed_parser, expected_parser):
            reasons.append("BACKEND_SUBSTITUTION")
        if parser_kind is not None:
            reasons.extend(_evidence_kind_reasons(parser_kind, run_kind, AXIS_PARSER, gaps))

    if evidence.get("manifest_mismatch"):
        reasons.append("MANIFEST_MISMATCH")
    if evidence.get("profile_hash_mismatch"):
        reasons.append("PROFILE_MISMATCH")
    if evidence.get("foreign_load"):
        reasons.append("FOREIGN_LOAD")
    if evidence.get("device_precondition_violated"):
        reasons.append("DEVICE_PRECONDITION")
    if evidence.get("harness_defect"):
        reasons.append("HARNESS_DEFECT")
    if evidence.get("fixture_invalid"):
        reasons.append("FIXTURE_INVALID")
    if evidence.get("uncontrolled_restart"):
        reasons.append("UNCONTROLLED_RESTART")

    deduped = sorted(set(reasons))
    for code in deduped:
        if code not in INVALID_REASONS:
            raise ValidityContractError(f"unknown invalid_reason produced: {code}")

    return {
        "run_validity": "INVALID" if deduped else "VALID",
        "invalid_reasons": deduped,
        "observability_gaps": gaps,
    }


def evaluate_identity_validity(observation: dict) -> dict:
    """§6.A. Was the intended experiment correctly addressed? A failure here is an
    invalidity, so the functional probe is never evaluated — the subject was never asked.

    An unperformed check is a recorded gap, never a silent pass: the manifest must not
    read as if an identity the gate could not confirm had been confirmed.
    """
    if not isinstance(observation, dict):
        raise ValidityContractError(f"observation must be a mapping, got {type(observation).__name__}")

    expected = observation.get("expected_model_id")
    if not isinstance(expected, str) or not expected:
        raise ValidityContractError("identity observation requires a non-empty expected_model_id")

    reasons: list[str] = []
    gaps: list[str] = []
    detail = ""

    if observation.get("derived_model_id") != expected:
        reasons.append("PROFILE_MISMATCH")

    requested = list(observation.get("request_model_ids") or ())
    if any(model != expected for model in requested):
        reasons.append("PROFILE_MISMATCH")

    advertised = observation.get("advertised_model_ids")
    present: bool | None = None
    unexpected: list[str] = []
    if advertised is None:
        gaps.append("identity_membership:not_performed")
    else:
        advertised = list(advertised)
        present = expected in advertised
        # Membership, not exclusivity: a runtime may advertise base-path or adapter
        # aliases, and an alias the gate did not expect is recorded, not invalidating.
        unexpected = [model for model in advertised if model != expected]
        if not present:
            reasons.append("PROFILE_MISMATCH")

    resolves = observation.get("expected_model_resolves")
    if resolves is None:
        gaps.append("identity_resolution:not_performed")
    elif not resolves:
        reasons.append("PROFILE_MISMATCH")

    rejected = observation.get("negative_control_rejected")
    if rejected is None:
        control = CONTROL_NOT_PERFORMED
        gaps.append("identity_control:not_performed")
    elif rejected:
        control = CONTROL_PASS
    else:
        control = CONTROL_FAIL
        reasons.append("PROFILE_MISMATCH")
        detail = IDENTITY_CONTROL_DISABLED

    deduped = sorted(set(reasons))
    for code in deduped:
        if code not in INVALID_REASONS:
            raise ValidityContractError(f"unknown invalid_reason produced: {code}")

    return {
        "run_validity": "INVALID" if deduped else "VALID",
        "invalid_reasons": deduped,
        "identity_control_detail": detail,
        "observability_gaps": gaps,
        "advertised_model_ids": list(advertised or ()),
        "expected_model_id_present": present,
        "unexpected_model_ids": unexpected,
        "negative_identity_control": control,
    }


def evaluate_response_contract(expected_model_id: str, response_model_ids) -> dict:
    """§6.B. A wrong `response.model` is a runtime-quality measurement of a VALID run,
    never an experiment-validity gate — the right subject answered, imperfectly."""
    if not isinstance(expected_model_id, str) or not expected_model_id:
        raise ValidityContractError("response contract requires a non-empty expected_model_id")
    mismatched = [
        model for model in (response_model_ids or ()) if model is not None and model != expected_model_id
    ]
    if not mismatched:
        return {"honoured": True, "mismatched_response_models": []}
    return {
        "honoured": False,
        "mismatched_response_models": mismatched,
        "assessment_outcome": "FAIL",
        "failure_class": "API_PROTOCOL",
    }


def evaluate_assessment_outcome(validity: dict, result: dict) -> dict:
    """Axis 2. ML C3/C4: only VALID runs are scored, and INVALID is never a model failure."""
    if not isinstance(validity, dict) or "run_validity" not in validity:
        raise ValidityContractError("validity verdict must come from evaluate_run_validity")
    if validity["run_validity"] != "VALID":
        raise ValidityContractError(
            f"assessment_outcome is only defined for VALID runs, got {validity['run_validity']}"
        )
    if not isinstance(result, dict):
        raise ValidityContractError(f"result must be a mapping, got {type(result).__name__}")

    outcome = result.get("outcome")
    if outcome not in ASSESSMENT_OUTCOMES:
        raise ValidityContractError(f"assessment_outcome invalid: {outcome!r}")

    failure_class = result.get("failure_class")
    secondary = result.get("secondary_failure_classes") or []
    indeterminate_reason = result.get("indeterminate_reason")

    if outcome == "FAIL":
        if failure_class not in FAILURE_CLASSES:
            raise ValidityContractError(f"FAIL requires exactly one primary failure_class, got {failure_class!r}")
        if not isinstance(secondary, list):
            raise ValidityContractError("secondary_failure_classes must be a list")
        for code in secondary:
            if code not in FAILURE_CLASSES:
                raise ValidityContractError(f"unknown secondary failure_class: {code!r}")
        if indeterminate_reason is not None:
            raise ValidityContractError("FAIL must not carry an indeterminate_reason")
    elif outcome == "INDETERMINATE":
        if indeterminate_reason not in INDETERMINATE_REASONS:
            raise ValidityContractError(
                f"INDETERMINATE requires an indeterminate_reason, got {indeterminate_reason!r}"
            )
        if failure_class is not None:
            raise ValidityContractError("INDETERMINATE is never a FAIL and carries no failure_class")
    else:
        if failure_class is not None or indeterminate_reason is not None:
            raise ValidityContractError("PASS carries neither failure_class nor indeterminate_reason")

    return {
        "assessment_outcome": outcome,
        "failure_class": failure_class,
        "secondary_failure_classes": list(secondary) if outcome == "FAIL" else [],
        "indeterminate_reason": indeterminate_reason,
    }


def counts_toward_statistics(validity: dict) -> bool:
    """ML C3: INVALID/ABORTED runs are retained as evidence but never aggregated."""
    return validity.get("run_validity") == "VALID"
