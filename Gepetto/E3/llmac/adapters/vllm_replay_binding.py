# ---
# Header_Standard: "V1.4"
# Title: "LLMAC vLLM Replay Binding"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "E3.LlmacAdapters.VllmReplayBinding"
# FilePath: "Gepetto/E3/llmac/adapters/vllm_replay_binding.py"
# Layer: "Adapter"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The first production consumer of Profile Record v1 and Resolved Launch Descriptor v1:
#   binds a current start configuration to an immutable historical observation bundle and
#   emits runtime-neutral FC observations. W6 seed for the live vLLM binding.
# Version: "0.1.0"
# DocID: "1f83b25d0a9e746c3b81df205ea6479c8d13b0e5a72f4c9068bd13ea705c2f8a"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ProfileV1", "E3.LlmacContracts.ResolvedLaunchV1", "E3.LlmacContracts.FcObservationV1", "E3.LlmacContracts.SubjectPrimitives", "E3.Llmac.D21", "E3.Llmac.ProbeSpecs"]
# DependsOn: []
# ---

"""Three truths kept apart: the Profile and Resolved Launch describe what *would* start,
the bundle records what *did* happen, and the replay binding is the explicit, stated claim
that the two belong together. Nothing here starts a runtime or reads a device.
"""

from __future__ import annotations

from Gepetto.E3.llmac import d21
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts import resolved_launch_v1 as rl
from Gepetto.E3.llmac.contracts.subject_primitives import parse_artifact_identity
from Gepetto.E3.llmac.probe_specs import ProbeSpecError, fc_expectation

VLLM_FAMILY = "vllm"

BINDING_FIELDS = ("binding_kind", "run_event_id", "probe_version", "rationale")
BINDING_REPLAY = "HISTORICAL_REPLAY"
BINDING_KINDS = (BINDING_REPLAY,)

# Two questions, two axis sets. Mechanism asks "would this configuration exercise the same
# launch path"; identity asks "is this the same subject on the same machine". A different
# device does not change the mechanism, so it belongs only to the second set.
MECHANISM_AXES = (
    "runtime_family",
    "model_repository",
    "model_revision",
    "runtime_image_digest",
    "tool_parser",
    "backend",
    "probe_version",
)
IDENTITY_AXES = MECHANISM_AXES + ("device",)
COMPARED_AXES = IDENTITY_AXES

AXIS_MATCHED = "MATCHED"
AXIS_NOT_MATCHED = "NOT_MATCHED"
AXIS_UNPROVABLE = "UNPROVABLE"
AXIS_VERDICTS = (AXIS_MATCHED, AXIS_NOT_MATCHED, AXIS_UNPROVABLE)

NOT_ASSERTED = "NOT_ASSERTED"
ASSERTED = "ASSERTED"
SCOPE_MECHANISM_REPLAY = "MECHANISM_REPLAY_COMPATIBLE"
SCOPE_UNPROVEN = "MECHANISM_REPLAY_UNPROVEN"
SCOPE_INCOMPATIBLE = "MECHANISM_REPLAY_INCOMPATIBLE"
REPLAY_SCOPES = (SCOPE_INCOMPATIBLE, SCOPE_MECHANISM_REPLAY, SCOPE_UNPROVEN)


class ReplayBindingError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReplayBindingError(message)


def _require_mapping(value: object, label: str) -> dict:
    _require(isinstance(value, dict), f"{label} must be a mapping, got {type(value).__name__}")
    return value  # type: ignore[return-value]


def validate_binding(value: object, label: str = "replay_binding") -> dict:
    """The claim itself is a record: which run this configuration is being replayed against."""
    block = _require_mapping(value, label)
    unknown = sorted(set(block) - set(BINDING_FIELDS))
    _require(not unknown, f"{label} has unknown field(s): {', '.join(unknown)}")
    missing = [name for name in BINDING_FIELDS if name not in block]
    _require(not missing, f"{label} missing required field(s): {', '.join(missing)}")
    _require(
        block["binding_kind"] in BINDING_KINDS,
        f"{label}.binding_kind must be one of {BINDING_KINDS}, got {block['binding_kind']!r}",
    )
    for name in ("run_event_id", "probe_version", "rationale"):
        _require(
            isinstance(block[name], str) and bool(block[name].strip()),
            f"{label}.{name} must be a non-empty string, got {block[name]!r}",
        )
    return block


def launch_facts(profile, descriptor, evidence_records=()) -> dict:
    """The exact start facts this binding consumes, after both records certify themselves.

    The corpus is threaded through because a Profile whose decisions cite evidence cannot
    certify without it — a seed profile is validated the same way its author validated it.
    """
    record = pf.validate_profile(profile, evidence_records)
    _require(
        record["technical_config"]["runtime"]["family"] == VLLM_FAMILY,
        f"this binding is {VLLM_FAMILY}-only; the profile runtime family is "
        f"{record['technical_config']['runtime']['family']!r}",
    )
    try:
        launch = rl.validate_resolved_launch(descriptor, record)
    except rl.ResolvedLaunchError as exc:
        raise ReplayBindingError(f"resolved launch does not certify against the profile: {exc}") from exc

    config = record["technical_config"]
    axis = config["parser_config"]["tool_call_parser"]
    return {
        "profile_record_id": record["profile_record_id"],
        "startup_profile_hash": record["startup_profile_hash"],
        "resolved_launch_hash": launch[rl.RESOLVED_LAUNCH_HASH_FIELD],
        "runtime_family": config["runtime"]["family"],
        "image_digest": config["runtime"]["image_digest"],
        "image_tag": launch["runtime_identity"]["image_tag"],
        "launch_mode": config["runtime"]["launch_mode"],
        "execution_mode": config["execution_mode"],
        "tool_call_parser_mode": axis["mode"],
        "tool_call_parser_id": axis["parser_id"],
        "automatic_tool_choice": axis["automatic_tool_choice"],
        "backend": config["backend"],
        "served_model_name": launch["derived_api_identity"]["served_model_name"],
        "endpoint": launch["endpoint"],
        "device_id": launch["device_binding"]["device_id"],
    }


def _bundle_axes(manifest: dict) -> dict:
    """What the bundle itself recorded. Absent stays absent — nothing is reconstructed."""
    expected = manifest.get("_expected") or {}
    launch = manifest.get("_launch") or {}
    sources = launch.get("identity_sources") or {}
    confirmed = manifest.get("confirmed_backend_parser") or {}
    return {
        "runtime_family": sources.get("runtime_family") or launch.get("runtime_family"),
        "model_repository": sources.get("model_repo"),
        "model_revision": expected.get("model_revision"),
        "runtime_image_digest": expected.get("runtime_image_digest"),
        "tool_parser": confirmed.get("parser") or expected.get("expected_parser"),
        "backend": confirmed.get("backend") or expected.get("expected_backend"),
        # The one place a run recorded which machine it ran on. Never reconstructed from a
        # path, a subject id or a hostname — an absent capture stays absent.
        "device": (manifest.get("device_state_at_start") or {}).get("device_id"),
        "probe_version": (manifest.get("request_params") or {}).get("probe_version"),
    }


def _profile_axes(profile: dict, launch: dict, claim: dict) -> dict:
    config = profile["technical_config"]
    # The grammar's owner splits it; a second hand-rolled partition here was the one place
    # two parsers could disagree about what a repository is.
    parts = parse_artifact_identity(config["model_binding"]["artifact_identity"])
    repository, revision = parts["location"], parts["revision"]
    axis = config["parser_config"]["tool_call_parser"]
    return {
        "runtime_family": config["runtime"]["family"],
        "model_repository": repository,
        "model_revision": revision,
        "runtime_image_digest": config["runtime"]["image_digest"],
        "tool_parser": axis["parser_id"],
        "backend": config["backend"],
        "device": launch["device_binding"]["device_id"],
        "probe_version": claim["probe_version"],
    }


def _compare(current, historical) -> dict:
    """Case-insensitive on tokens the two records spell differently (MARLIN vs marlin)."""
    comparison = {}
    for axis in COMPARED_AXES:
        mine, theirs = current.get(axis), historical.get(axis)
        if theirs is None or mine is None:
            verdict = AXIS_UNPROVABLE
        elif str(mine).casefold() == str(theirs).casefold():
            verdict = AXIS_MATCHED
        else:
            verdict = AXIS_NOT_MATCHED
        comparison[axis] = {"verdict": verdict, "current": mine, "historical": theirs}
    return comparison


def compare_axes(profile, descriptor, bundle, binding, evidence_records=()) -> dict:
    """The structural claim: which axes are proven equal, which contradicted, which unknown."""
    record = pf.validate_profile(profile, evidence_records)
    launch = rl.validate_resolved_launch(descriptor, record)
    claim = validate_binding(binding)
    manifest = _require_mapping(bundle, "bundle")

    comparison = _compare(_profile_axes(record, launch, claim), _bundle_axes(manifest))

    def axes_with(verdict, axes):
        return tuple(a for a in axes if comparison[a]["verdict"] == verdict)

    mechanism_contradicted = axes_with(AXIS_NOT_MATCHED, MECHANISM_AXES)
    mechanism_unprovable = axes_with(AXIS_UNPROVABLE, MECHANISM_AXES)
    if mechanism_contradicted:
        scope = SCOPE_INCOMPATIBLE
    elif mechanism_unprovable:
        # Not compatible and not contradicted: the record simply cannot say.
        scope = SCOPE_UNPROVEN
    else:
        scope = SCOPE_MECHANISM_REPLAY

    identity_proven = not axes_with(AXIS_NOT_MATCHED, IDENTITY_AXES) and not axes_with(
        AXIS_UNPROVABLE, IDENTITY_AXES
    )
    return {
        "axes": comparison,
        "mechanism_axes": MECHANISM_AXES,
        "identity_axes": IDENTITY_AXES,
        "matched_axes": axes_with(AXIS_MATCHED, COMPARED_AXES),
        "not_matched_axes": axes_with(AXIS_NOT_MATCHED, COMPARED_AXES),
        "unprovable_axes": axes_with(AXIS_UNPROVABLE, COMPARED_AXES),
        "mechanism_contradicted_axes": mechanism_contradicted,
        "mechanism_unprovable_axes": mechanism_unprovable,
        "replay_scope": scope,
        # Both stay NOT_ASSERTED unless every identity axis is provably equal. A rationale
        # is documentation, never a substitute for a proven axis.
        "historical_equivalence": ASSERTED if identity_proven else NOT_ASSERTED,
        "current_profile_assessment": ASSERTED if identity_proven else NOT_ASSERTED,
    }


def bind_replay(profile, descriptor, bundle, binding, evidence_records=()) -> dict:
    """Current configuration + immutable bundle + the stated claim joining them.

    The bundle is read, never edited: no field is filled in, no hash recomputed, and a run
    that is not VALID is refused rather than scored.
    """
    facts = launch_facts(profile, descriptor, evidence_records)
    claim = validate_binding(binding)
    manifest = _require_mapping(bundle, "bundle")

    for name in ("run_event_id", "run_validity", "probe_results"):
        _require(name in manifest, f"bundle missing required field: {name}")
    _require(
        manifest["run_event_id"] == claim["run_event_id"],
        f"replay_binding names run {claim['run_event_id']!r} but the bundle is "
        f"{manifest['run_event_id']!r}",
    )
    _require(
        manifest["run_validity"] == "VALID",
        f"only a VALID run may be replayed; run {manifest['run_event_id']} is "
        f"{manifest['run_validity']!r}",
    )
    stated = (manifest.get("request_params") or {}).get("probe_version")
    _require(
        stated == claim["probe_version"],
        f"replay_binding names probe {claim['probe_version']!r} but the bundle recorded "
        f"{stated!r}",
    )

    try:
        seen = fc.observations(manifest["probe_results"])
    except fc.FcObservationError as exc:
        raise ReplayBindingError(f"bundle {manifest['run_event_id']} probe results are invalid: {exc}") from exc

    attribution = compare_axes(profile, descriptor, bundle, binding, evidence_records)
    scope = attribution["replay_scope"]
    _require(
        scope != SCOPE_INCOMPATIBLE,
        f"the profile contradicts the bundle on "
        f"{', '.join(attribution['mechanism_contradicted_axes'])}; this configuration is not "
        f"a replay of run {manifest['run_event_id']}",
    )
    _require(
        scope == SCOPE_MECHANISM_REPLAY,
        f"run {manifest['run_event_id']} records nothing about "
        f"{', '.join(attribution['mechanism_unprovable_axes'])}; mechanism replay is unproven, "
        f"not compatible",
    )
    return {
        "launch_facts": facts,
        "replay_binding": claim,
        "attribution": attribution,
        "run_event_id": manifest["run_event_id"],
        "run_validity": manifest["run_validity"],
        "observations": seen,
    }


def assess_replay(profile, descriptor, bundle, binding, evidence_records=()) -> dict:
    """The whole slice in one production call: configuration + history + claim -> D21 result.

    There is no expectation parameter by design: the probe version named in the binding
    selects the canonical specification, so no caller can assess against a laxer one.
    """
    bound = bind_replay(profile, descriptor, bundle, binding, evidence_records)
    version = bound["replay_binding"]["probe_version"]
    try:
        expectation = fc_expectation(version)
    except ProbeSpecError as exc:
        raise ReplayBindingError(
            f"run {bound['run_event_id']} names probe version {version!r}, which this "
            f"harness cannot assess: {exc}"
        ) from exc
    try:
        assessment = d21.evaluate_probe_set(bound["observations"], expectation)
    except d21.D21ContractError as exc:
        raise ReplayBindingError(
            f"run {bound['run_event_id']} does not carry a complete D21 pair: {exc}"
        ) from exc
    return {**bound, "expectation": expectation, "assessment": assessment}
