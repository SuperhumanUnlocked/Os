# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L0 Startup and Binding Contract v1"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacContracts.L0StartupBindingV1"
# FilePath: "Gepetto/E3/llmac/contracts/l0_startup_binding_v1.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Three closed shapes for L0 startup under assessment-contract@v2: the raw startup
#   observation, the manifest-owned expectation, and the startup result. Validators and
#   vocabularies only -- the decision that turns the first two into the third is AP-6a's.
# Version: "0.1.0"
# DocID: "e3-llmac-l0-startup-binding-v1-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.RuntimeEvidence", "E3.Llmac.Validity"]
# DependsOn: []
# ---

"""What a startup has to show before anything measured on it means something: it became ready,
it is serving the model the manifest named, and the backend and parser it bound are the ones
the manifest asked for.

EVIDENCE, NOT VERDICTS. The observation records the image digest, profile hash, rendered launch,
parser mode and plugin binding this startup actually had; the expectation records what the
manifest said they would be. They stay two separate inputs and no field in either says whether
they agree. There is deliberately no domain-to-invalid-reason table here: under
assessment-contract@v2 C5-R2 the reason follows from the concrete cause a comparison proves, so
a fixed mapping would decide in advance what only the comparison can know.

Two rules carry the v2 correction. The BACKEND still needs runtime-originated registration
evidence -- an argument echo is the runtime repeating the request, not a statement about what
it selected. The PARSER, at RUN level, reaches either `registration_confirmed` or
`none_reached`, and `none_reached` alone does not invalidate the run; the derived path that
does depend on a completed set belongs to a qualification bundle and is not expressible here.

NO DECISION FUNCTION LIVES HERE. `validity.evaluate_run_validity` is not the v2 evaluator
either: its QUALIFICATION branch still turns absent parser registration into
TELEMETRY_INCOMPLETE, which is exactly what v2 stopped requiring at run level. Nothing in this
module scores; everything in it refuses a record that could not be scored honestly.
"""

from __future__ import annotations

from Gepetto.E3.llmac.ports.runtime_evidence import (
    EVIDENCE_KIND_ARGS_ECHO,
    EVIDENCE_KIND_REGISTRATION,
    LEGITIMATELY_ABSENT,
)
from Gepetto.E3.llmac.validity import (
    IDENTITY_CONTROL_DISABLED,
    INVALID_REASONS,
    RUN_VALIDITY,
)

SCHEMA_FIELD = "l0_startup_observation_schema_version"
SCHEMA_V1 = 1

ASSESSMENT_CONTRACT_VERSION = "assessment-contract@v2"
RUN_KIND_QUALIFICATION = "QUALIFICATION"

# Run level only. The derived third path is a qualification-bundle assertion over a completed
# set, so a single startup record has no shape in which to express it.
PARSER_PATH_REGISTRATION = EVIDENCE_KIND_REGISTRATION
PARSER_PATH_NONE_REACHED = "none_reached"
PARSER_RUN_LEVEL_PATHS = (PARSER_PATH_NONE_REACHED, PARSER_PATH_REGISTRATION)

# A path that says "no direct evidence yet" is not a defect of the run.
PATHS_THAT_DO_NOT_INVALIDATE = (PARSER_PATH_NONE_REACHED,)

# Backend admits no derived path: registration or nothing.
BACKEND_CONFIRMING_EVIDENCE_KINDS = (EVIDENCE_KIND_REGISTRATION,)
BACKEND_INSUFFICIENT_EVIDENCE_KINDS = (EVIDENCE_KIND_ARGS_ECHO, LEGITIMATELY_ABSENT)
EVIDENCE_KINDS = (EVIDENCE_KIND_REGISTRATION, EVIDENCE_KIND_ARGS_ECHO, LEGITIMATELY_ABSENT)

CHECK_READINESS = "readiness"
CHECK_IDENTITY = "identity"
CHECK_BACKEND_BINDING = "backend_binding"
CHECK_PARSER_BINDING = "parser_binding"
STARTUP_CHECKS = (CHECK_BACKEND_BINDING, CHECK_IDENTITY, CHECK_PARSER_BINDING, CHECK_READINESS)

PARSER_MODE_BUILT_IN = "BUILT_IN"
PARSER_MODE_PLUGIN = "PLUGIN"
PARSER_MODES = (PARSER_MODE_BUILT_IN, PARSER_MODE_PLUGIN)

# What this startup actually bound. Values, not verdicts: no field here says whether the
# binding matched, because that comparison needs the manifest expectation and is AP-6a's.
EFFECTIVE_BINDING_FIELDS = (
    "image_digest",
    "startup_profile_hash",
    "rendered_launch_ref",
    "parser_mode",
    "plugin_artifact_digest",
    "plugin_load_path",
    "capture_complete",
)

OBSERVATION_FIELDS = (
    SCHEMA_FIELD,
    "readiness",
    "identity",
    "backend",
    "parser",
    "effective_binding",
)
READINESS_FIELDS = ("reached", "polls", "elapsed_s", "last_status")
IDENTITY_FIELDS = (
    "derived_model_id",
    "request_model_ids",
    "advertised_model_ids",
    "expected_model_resolves",
    "negative_control_rejected",
)
BINDING_FIELDS = ("observed", "evidence_kind")

EXPECTATION_FIELDS = (
    "assessment_contract_version",
    "run_kind",
    "expected_model_id",
    "expected_backend",
    "expected_parser",
    "expected_parser_mode",
    "expected_plugin_artifact_digest",
    "expected_plugin_load_path",
    "image_digest",
    "startup_profile_hash",
    "rendered_launch_ref",
)

# The manifest names these; the observation records what the startup bound. Two inputs, kept
# apart on purpose -- comparing them is the decision AP-6a owns.
EXPECTATION_REQUIRED_STRINGS = (
    "expected_model_id",
    "expected_backend",
    "expected_parser",
    "image_digest",
    "startup_profile_hash",
    "rendered_launch_ref",
)

RESULT_FIELDS = (
    "assessment_contract_version",
    "run_kind",
    "run_validity",
    "invalid_reasons",
    "observability_gaps",
    "readiness_metrics",
    "identity_control_detail",
    "parser_evidence_path",
    "backend_confirmed",
)

# Named so a refusal can say WHICH boundary was crossed rather than only "unknown field".
FORBIDDEN_RESULT_FIELDS = (
    "assessment_outcome",
    "outcome",
    "failure_class",
    "indeterminate_reason",
    "operational_binding_confirmed",
    "qualification_evidence_complete",
    "qualification_status",
    "candidate_attribution",
    "verdict",
    "score",
)

ABORTED = "ABORTED"

# Closed. A control that did not run is recorded as an observability gap, not as a third token
# here -- inventing one would let a manifest read as if the gate had ruled on it.
IDENTITY_CONTROL_DETAILS = ("", IDENTITY_CONTROL_DISABLED)


class L0StartupBindingError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise L0StartupBindingError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def _closed(block: dict, permitted: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(block) - set(permitted))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in permitted if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")


def _non_empty_string(value: object, label: str) -> str:
    _require(
        isinstance(value, str) and bool(value.strip()),
        f"{label} must be a non-empty string, got {value!r}",
    )
    return value  # type: ignore[return-value]


def _string_list(value: object, label: str) -> list:
    _require(isinstance(value, list), f"{label} must be a list, got {type(value).__name__}")
    for index, item in enumerate(value):
        _non_empty_string(item, f"{label}[{index}]")
    return value  # type: ignore[return-value]


def _optional_bool(value: object, label: str) -> None:
    _require(
        value is None or type(value) is bool,
        f"{label} must be a bool or null, got {value!r}",
    )


def _validate_readiness(block: dict, label: str) -> dict:
    _closed(block, READINESS_FIELDS, label)
    _require(
        type(block["reached"]) is bool, f"{label}.reached must be a bool, got {block['reached']!r}"
    )
    polls = block["polls"]
    _require(
        type(polls) is int and polls >= 0,
        f"{label}.polls must be a non-negative int, got {polls!r}",
    )
    elapsed = block["elapsed_s"]
    _require(
        type(elapsed) in (int, float) and type(elapsed) is not bool and elapsed >= 0,
        f"{label}.elapsed_s must be a non-negative number, got {elapsed!r}",
    )
    status = block["last_status"]
    _require(
        status is None or (type(status) is int and 100 <= status <= 599),
        f"{label}.last_status must be an HTTP status or null, got {status!r}",
    )
    # Readiness is observed by polling: reaching it without a single poll, or reaching it with
    # no status at all, describes a check that did not happen.
    _require(
        not block["reached"] or polls > 0,
        f"{label} says readiness was reached after {polls} poll(s); a reached readiness was "
        f"observed at least once",
    )
    _require(
        not block["reached"] or status is not None,
        f"{label} says readiness was reached but records no last_status",
    )
    return block


def _validate_identity(block: dict, label: str) -> dict:
    """Enough for the base contract's §6.A rules; this module decides none of them."""
    _closed(block, IDENTITY_FIELDS, label)
    _non_empty_string(block["derived_model_id"], f"{label}.derived_model_id")
    _string_list(block["request_model_ids"], f"{label}.request_model_ids")
    advertised = block["advertised_model_ids"]
    if advertised is not None:
        _string_list(advertised, f"{label}.advertised_model_ids")
    _optional_bool(block["expected_model_resolves"], f"{label}.expected_model_resolves")
    _optional_bool(block["negative_control_rejected"], f"{label}.negative_control_rejected")
    return block


def _validate_binding(block: dict, label: str) -> dict:
    _closed(block, BINDING_FIELDS, label)
    kind = block["evidence_kind"]
    _require(
        kind in EVIDENCE_KINDS,
        f"{label}.evidence_kind must be one of {EVIDENCE_KINDS}, got {kind!r}",
    )
    observed = block["observed"]
    _require(
        observed is None or isinstance(observed, str),
        f"{label}.observed must be a string or null, got {observed!r}",
    )
    named = isinstance(observed, str) and bool(observed.strip()) and observed != LEGITIMATELY_ABSENT
    # Registration evidence identifies what was selected. Claiming it while naming nothing --
    # or while naming the stated-absence token -- is a record contradicting itself.
    _require(
        kind != EVIDENCE_KIND_REGISTRATION or named,
        f"{label}.evidence_kind is {EVIDENCE_KIND_REGISTRATION} but observed is {observed!r}; "
        f"registration evidence identifies the selection it confirms",
    )
    _require(
        kind != LEGITIMATELY_ABSENT or not named,
        f"{label}.evidence_kind is {LEGITIMATELY_ABSENT} but observed names {observed!r}; "
        f"a runtime that emits nothing cannot also have emitted a selection",
    )
    return block


def _validate_parser_mode(block: dict, label: str, mode_field: str, digest_field: str,
                          path_field: str) -> None:
    """A mode and its plugin evidence are one statement; either half alone contradicts it."""
    mode = block[mode_field]
    _require(
        mode in PARSER_MODES,
        f"{label}.{mode_field} must be one of {PARSER_MODES}, got {mode!r}",
    )
    digest, path = block[digest_field], block[path_field]
    if mode == PARSER_MODE_BUILT_IN:
        for name, value in ((digest_field, digest), (path_field, path)):
            _require(
                value is None,
                f"{label}.{name} must be null for a {PARSER_MODE_BUILT_IN} parser, got "
                f"{value!r}; a built-in parser is loaded from no artifact",
            )
        return
    for name, value in ((digest_field, digest), (path_field, path)):
        _require(
            isinstance(value, str) and bool(value.strip()),
            f"{label}.{name} must be a non-empty string for a {PARSER_MODE_PLUGIN} parser, "
            f"got {value!r}; a plugin path is only bound when its artifact and mount are known",
        )


def _validate_effective_binding(block: dict, label: str) -> dict:
    """What the startup bound. Every value, no verdict."""
    _closed(block, EFFECTIVE_BINDING_FIELDS, label)
    for name in ("image_digest", "startup_profile_hash", "rendered_launch_ref"):
        _non_empty_string(block[name], f"{label}.{name}")
    _validate_parser_mode(
        block, label, "parser_mode", "plugin_artifact_digest", "plugin_load_path"
    )
    _require(
        type(block["capture_complete"]) is bool,
        f"{label}.capture_complete must be a bool, got {block['capture_complete']!r}",
    )
    return block


def validate_observation(value: object, label: str = "l0_startup_observation") -> dict:
    """The raw record. Closed, and refused wherever it contradicts itself."""
    block = _require_mapping(value, label)
    _closed(block, OBSERVATION_FIELDS, label)
    stated = block[SCHEMA_FIELD]
    # Exact int: 1.0 and True both compare equal to 1 and would canonicalize differently.
    _require(
        type(stated) is int and stated == SCHEMA_V1,
        f"{label}.{SCHEMA_FIELD} must be {SCHEMA_V1}, got {stated!r}",
    )
    _validate_readiness(_require_mapping(block["readiness"], f"{label}.readiness"), f"{label}.readiness")
    _validate_identity(_require_mapping(block["identity"], f"{label}.identity"), f"{label}.identity")
    _validate_binding(_require_mapping(block["backend"], f"{label}.backend"), f"{label}.backend")
    _validate_binding(_require_mapping(block["parser"], f"{label}.parser"), f"{label}.parser")
    _validate_effective_binding(
        _require_mapping(block["effective_binding"], f"{label}.effective_binding"),
        f"{label}.effective_binding",
    )
    return block


def validate_expectation(value: object, label: str = "expectation") -> dict:
    """Manifest-owned. The reusable task declares which checks run; these are the values."""
    block = _require_mapping(value, label)
    _closed(block, EXPECTATION_FIELDS, label)
    _require(
        block["assessment_contract_version"] == ASSESSMENT_CONTRACT_VERSION,
        f"{label}.assessment_contract_version must be {ASSESSMENT_CONTRACT_VERSION!r}, "
        f"got {block['assessment_contract_version']!r}",
    )
    _require(
        block["run_kind"] == RUN_KIND_QUALIFICATION,
        f"{label}.run_kind must be {RUN_KIND_QUALIFICATION!r}, got {block['run_kind']!r}",
    )
    for name in EXPECTATION_REQUIRED_STRINGS:
        _non_empty_string(block[name], f"{label}.{name}")
    _validate_parser_mode(
        block,
        label,
        "expected_parser_mode",
        "expected_plugin_artifact_digest",
        "expected_plugin_load_path",
    )
    return block


def validate_result(value: object, label: str = "l0_startup_result") -> dict:
    """The shape AP-6a will emit. Carries validity, never an assessment."""
    block = _require_mapping(value, label)
    smuggled = sorted(set(block) & set(FORBIDDEN_RESULT_FIELDS))
    _require(
        not smuggled,
        f"{label} carries field(s) an L0 startup result may never state: "
        f"{', '.join(smuggled)}; startup decides run validity, never an assessment outcome, "
        f"an operational binding or a qualification claim",
    )
    _closed(block, RESULT_FIELDS, label)
    _require(
        block["assessment_contract_version"] == ASSESSMENT_CONTRACT_VERSION,
        f"{label}.assessment_contract_version must be {ASSESSMENT_CONTRACT_VERSION!r}, "
        f"got {block['assessment_contract_version']!r}",
    )
    _require(
        block["run_kind"] == RUN_KIND_QUALIFICATION,
        f"{label}.run_kind must be {RUN_KIND_QUALIFICATION!r}, got {block['run_kind']!r}",
    )

    verdict = block["run_validity"]
    _require(
        verdict in RUN_VALIDITY,
        f"{label}.run_validity must be one of {RUN_VALIDITY}, got {verdict!r}",
    )
    reasons = block["invalid_reasons"]
    _require(isinstance(reasons, list), f"{label}.invalid_reasons must be a list")
    unknown = [code for code in reasons if code not in INVALID_REASONS]
    _require(
        not unknown,
        f"{label}.invalid_reasons may only draw on the frozen enum; got {unknown!r}",
    )
    _require(
        len(set(reasons)) == len(reasons),
        f"{label}.invalid_reasons lists a reason twice: {reasons!r}",
    )
    _require(
        verdict != "VALID" or not reasons,
        f"{label} is VALID and lists invalid reason(s) {reasons!r}",
    )
    _require(
        verdict != "INVALID" or bool(reasons),
        f"{label} is INVALID and names no reason",
    )
    _require(
        verdict != ABORTED or not reasons,
        f"{label} is {ABORTED} and lists invalid reason(s) {reasons!r}; an aborted run was "
        f"never judged",
    )

    _string_list(block["observability_gaps"], f"{label}.observability_gaps")
    metrics = _validate_readiness(
        _require_mapping(block["readiness_metrics"], f"{label}.readiness_metrics"),
        f"{label}.readiness_metrics",
    )
    detail = block["identity_control_detail"]
    _require(
        detail in IDENTITY_CONTROL_DETAILS,
        f"{label}.identity_control_detail must be one of {IDENTITY_CONTROL_DETAILS}, got "
        f"{detail!r}; a control that did not run is recorded in observability_gaps",
    )
    path = block["parser_evidence_path"]
    _require(
        path in PARSER_RUN_LEVEL_PATHS,
        f"{label}.parser_evidence_path must be one of {PARSER_RUN_LEVEL_PATHS}, got {path!r}; "
        f"the derived path is a qualification-bundle claim and is never a run-level value",
    )
    _require(
        type(block["backend_confirmed"]) is bool,
        f"{label}.backend_confirmed must be a bool, got {block['backend_confirmed']!r}",
    )

    # One direction only. A VALID startup must have become ready and must have confirmed its
    # backend, because nothing measured on it means anything otherwise. The converse is NOT
    # enforced: an INVALID run may have reached readiness and confirmed its backend and still
    # be invalid for an independent reason, and guessing which reason that was is a decision
    # this contract does not make.
    _require(
        verdict != "VALID" or metrics["reached"] is True,
        f"{label} is VALID but readiness was never reached; a startup that did not answer "
        f"carries no measurement",
    )
    _require(
        verdict != "VALID" or block["backend_confirmed"] is True,
        f"{label} is VALID but the backend was not confirmed; the backend axis admits no "
        f"derived path, so an unconfirmed backend leaves the run unusable as evidence",
    )
    _require(
        verdict != "VALID" or detail == "",
        f"{label} is VALID but states {IDENTITY_CONTROL_DISABLED}; the runtime accepted a "
        f"model name that exists nowhere, so the identity contract of this startup did not "
        f"hold and the experiment was never addressed to a confirmed subject",
    )
    return block
