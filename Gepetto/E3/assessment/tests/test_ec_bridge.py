# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment EC Bridge Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentEcBridgeTests"
# FilePath: "Gepetto/E3/assessment/tests/test_ec_bridge.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Operator input, constitutive completeness, the write sheet, and the never-writes proof."
# DocID: "bl134-assessment-ec-bridge-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentEcBridge"]
# DependsOn: ["pip:pytest"]
# ---

"""Operator input, constitutive completeness, the write sheet, and that
Assessment cannot reach a Registry write API at all.
"""

from __future__ import annotations

import ast
import pathlib
from types import SimpleNamespace

import pytest

from Gepetto.E3.assessment.ec_bridge import (
    EC_FIELD_MAP,
    EC_OPTIONAL_FIELD_MAP,
    PROVISIONING_REQUIRED,
    RECORD_ONLY_FIELDS,
    REGISTRY_CLI,
    AssessmentEcBridgeError,
    RegistryReader,
    ec_optional_projection,
    ec_projection,
    emit_ec_write_sheet,
    verify_ec_write,
)
from Gepetto.E3.assessment.records import (
    CANDIDATE_READINESS_CRITERIA,
    CONSTITUTIVE_FIELDS,
    OPERATOR_FORBIDDEN_VALUES,
    AdoptionRuling,
    BandOutcome,
    BandResult,
    ContextSweepObservation,
    ContractError,
    DimensionOutcome,
    OperatorInput,
    OperatorValue,
    QualificationRecord,
    TestDepth,
    TestDepthDecision,
    Tier,
    Verdict,
    constitutive_values,
    is_qualified,
    unrecorded_constitutive_fields,
)

SUBJECT = "sha256:" + "1" * 64
PROFILE = "vllm-qwen32b-fp4"
ENTERED_AT = "2026-09-12T12:00:00+00:00"

# The bound runtime's `max_model_len`, in TOKENS. Deliberately nothing like the
# sweep's widest band below (1000 rendered CHARACTERS): if the two numbers were
# close, a test asserting the right one would still pass while reading the wrong
# one. They are the same field name in two different units, which is exactly the
# confusion AP-10-P exists to end.
BOUND_MAX_MODEL_LEN = 131072

# The sweep's usable band: 1000 rendered characters, measured at 250 tokens.
# Three numbers that cannot be confused for one another.
SWEEP_USABLE_TOKENS = 250


# Tokens are a quarter of the characters here, so a test that read the wrong
# size would produce the wrong number rather than the same one.
def band(
    scale_id: str,
    outcome: BandOutcome,
    characters: int,
    tokens: int | None = None,
) -> BandResult:
    return BandResult(
        scale_id=scale_id,
        distractor_repetitions=characters // 10,
        rendered_characters=characters,
        outcome=outcome,
        ceiling=False,
        prompt_tokens=characters // 4 if tokens is None else tokens,
    )


def sweep(usable: bool = True, tokens: int | None = None) -> ContextSweepObservation:
    bands = (
        band(
            "b0",
            BandOutcome.PASS if usable else BandOutcome.FAIL,
            1000,
            tokens=tokens,
        ),
        band("b1", BandOutcome.FAIL, 32000),
    )
    return ContextSweepObservation(
        subject_identity=SUBJECT,
        bands=bands,
        usable_band=bands[0] if usable else None,
        findings=(),
        non_monotonic_bands=(),
        sweep_identity="sha256:" + "9" * 64,
    )


def operator_value(**overrides) -> OperatorValue:
    values = {
        "name": "kv_cache_budget_max_technical",
        "value": 0.85,
        "unit": "fraction",
        "minimum": 0.1,
        "maximum": 0.95,
        "entered_at": ENTERED_AT,
    }
    values.update(overrides)
    return OperatorValue(**values)


def operator_input(**overrides) -> OperatorInput:
    value = operator_value(**overrides)
    return OperatorInput(values={value.name: value})


def ruling(subject_identity: str = SUBJECT) -> AdoptionRuling:
    return AdoptionRuling.create(
        subject_identity=subject_identity,
        ruled_on="2026-09-12T09:30:00+00:00",
        ruled_by="Mirko Kubin",
        rationale="clears every dimension and the readiness block",
    )


def record(**overrides) -> QualificationRecord:
    values = {
        "subject_identity": SUBJECT,
        "model_artifact": "ocicek/Qwen3.6-27B-NVFP4",
        "dimension_outcomes": (
            DimensionOutcome(
                dimension="capability_quality",
                output_mode="structured",
                verdict=Verdict.PASS,
                metrics={"pass_rate": 1.0},
                rationale="all tasks passed",
            ),
        ),
        "container_image_ref": "registry/vllm:0.11.0",
        "observed_image_id": "sha256:the-image-actually-running",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "tool_parser": {"name": "hermes"},
        "reasoning_parser": {"name": "deepseek_r1"},
        "container_id": "ocicek",
        "run_id": "run:abc123def456",
        "scratch_dir_name": "abc123def456",
        "purge_status": "retained",
        "candidate_readiness": {
            name: Verdict.PASS for name in CANDIDATE_READINESS_CRITERIA
        },
        "test_depth": TestDepthDecision(TestDepth.FULL, (), "no predecessor"),
        "spec_fingerprints": {"assessment_spec": "sha256:spec"},
        "tier": Tier.SECONDARY,
        "context_max_technical": BOUND_MAX_MODEL_LEN,
        "context_sweep": sweep(),
        "operator_input": operator_input(),
    }
    values.update(overrides)
    return QualificationRecord.create(**values)


class FakeRegistry:
    """Stands in for `RegistryStore`, exposing only its read method."""

    def __init__(self, instance=None):
        self.instance = instance
        self.calls: list[str] = []

    def get_instance(self, runtime_profile_id: str):
        self.calls.append(runtime_profile_id)
        return self.instance


def instance(**overrides):
    values = {
        "context_max_technical": BOUND_MAX_MODEL_LEN,
        "context_ui_max": SWEEP_USABLE_TOKENS,
        "kv_cache_budget_max_technical": 0.85,
        "tool_parser": "hermes",
        "reasoning_parser": "deepseek_r1",
        "model_revision": "sha256:model-artifact-revision",
        "container_image": "registry/vllm:0.11.0",
        "quantization": "NVFP4",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


# --- OperatorInput ---------------------------------------------------------------


def test_an_operator_value_carries_its_type_range_unit_source_and_time():
    value = operator_value()
    assert value.source == "operator"
    assert value.unit == "fraction"
    assert (value.minimum, value.maximum) == (0.1, 0.95)
    assert value.entered_at == ENTERED_AT
    assert set(value.to_dict()) == set(OperatorValue._FIELDS)


@pytest.mark.parametrize("value", [0.05, 0.99, -1.0, 100.0])
def test_a_value_outside_its_range_is_refused_not_clamped(value):
    with pytest.raises(ContractError, match="refused, not clamped"):
        operator_value(value=value)


def test_the_range_boundaries_are_inclusive():
    assert operator_value(value=0.1).value == 0.1
    assert operator_value(value=0.95).value == 0.95


def test_an_inverted_range_is_refused():
    with pytest.raises(ContractError, match="range is inverted"):
        operator_value(minimum=0.9, maximum=0.1)


def test_a_non_numeric_or_boolean_value_is_refused():
    with pytest.raises(ContractError, match="finite number"):
        operator_value(value="0.85")
    with pytest.raises(ContractError, match="finite number"):
        operator_value(value=True)


def test_the_source_is_always_the_operator():
    with pytest.raises(ContractError, match="must be 'operator'"):
        operator_value(source="sweep")


def test_entered_at_must_be_an_iso_utc_instant():
    with pytest.raises(ContractError, match="ISO-8601"):
        operator_value(entered_at="12.09.2026")


@pytest.mark.parametrize("name", ["context_max_technical", "context_ui_max"])
def test_a_measured_value_can_never_be_entered_by_hand(name):
    """Both ceilings are measured, never chosen -- MUST 6."""
    assert OPERATOR_FORBIDDEN_VALUES == frozenset(
        {"context_max_technical", "context_ui_max"}
    )
    with pytest.raises(ContractError, match="may not be entered by hand"):
        operator_value(name=name, value=32000, unit="tokens",
                       minimum=0, maximum=1_000_000)


def test_operator_input_is_keyed_by_the_value_it_holds():
    with pytest.raises(ContractError, match="is keyed"):
        OperatorInput(values={"other_name": operator_value()})


def test_operator_input_round_trips():
    built = operator_input()
    assert OperatorInput.from_dict(built.to_dict()).to_dict() == built.to_dict()


def test_the_operator_values_are_validated_before_the_record_is_frozen():
    """The refusal happens at entry, not at persistence."""
    with pytest.raises(ContractError, match="refused, not clamped"):
        record(operator_input=operator_input(value=2.0))


# --- constitutive completeness ---------------------------------------------------


def test_the_constitutive_set_is_exactly_the_declared_eight():
    assert CONSTITUTIVE_FIELDS == (
        "context_max_technical",
        "kv_cache_budget_max_technical",
        "tool_parser",
        "reasoning_parser",
        "model_revision",
        "container_image_ref",
        "quantization",
        "observed_image_id",
    )


def test_a_complete_record_is_qualified():
    assert unrecorded_constitutive_fields(record()) == ()
    assert is_qualified(record()) is True


# --- AP-10-P: context_max_technical comes from the bound runtime -----------------


def test_context_max_technical_resolves_from_the_bound_value():
    """The record's own field, in tokens, and never the sweep's character count."""
    built = record()
    assert built.context_sweep.context_ui_max == SWEEP_USABLE_TOKENS
    assert constitutive_values(built)["context_max_technical"] == BOUND_MAX_MODEL_LEN
    assert unrecorded_constitutive_fields(built) == ()
    assert is_qualified(built) is True

    # The sweep is evidence and moves nothing: widen its usable band and the
    # constitutive value does not budge.
    assert constitutive_values(
        record(context_sweep=sweep(usable=False))
    )["context_max_technical"] == BOUND_MAX_MODEL_LEN


def test_a_record_with_a_sweep_and_no_bound_value_is_refused():
    """The old record shape -- sweep present, value derived -- cannot be built."""
    with pytest.raises(ContractError, match="never derived from the sweep"):
        record(context_max_technical=None)


def test_no_sweep_derived_number_reaches_the_ec_projection():
    """A character count must not appear in the token column, by any route."""
    characters = record().context_sweep.usable_band.rendered_characters
    projected = ec_projection(record())
    assert projected["context_max_technical"] == BOUND_MAX_MODEL_LEN
    assert characters not in projected.values()
    for usable in (True, False):
        built = record(context_sweep=sweep(usable=usable))
        assert ec_projection(built)["context_max_technical"] == BOUND_MAX_MODEL_LEN
    # And the map itself is untouched: no unit conversion was smuggled in as a
    # renamed column.
    assert EC_FIELD_MAP["context_max_technical"] == "context_max_technical"


@pytest.mark.parametrize("value", [0, -1, 1.5, True, "131072"])
def test_the_bound_value_must_be_a_positive_integer(value):
    with pytest.raises(ContractError, match="positive integer token count"):
        record(context_max_technical=value)


def test_the_field_is_unrecorded_when_nothing_bound_it():
    """No sweep and no bound value: named as unrecorded, not defaulted to one."""
    built = record(context_max_technical=None, context_sweep=None)
    assert built.context_max_technical is None
    assert "context_max_technical" in unrecorded_constitutive_fields(built)
    assert is_qualified(built) is False


@pytest.mark.parametrize(
    "override,missing",
    [
        (
            {"context_max_technical": None, "context_sweep": None},
            "context_max_technical",
        ),
        ({"operator_input": None}, "kv_cache_budget_max_technical"),
        ({"tool_parser": None}, "tool_parser"),
        ({"reasoning_parser": None}, "reasoning_parser"),
        ({"quantization": None}, "quantization"),
    ],
)
def test_each_missing_constitutive_field_is_named(override, missing):
    assert unrecorded_constitutive_fields(record(**override)) == (missing,)


# --- AP-10-P WO-9: context_ui_max is recorded, optional, and never blocking ------


def test_context_ui_max_is_the_sweeps_measured_tokens_not_its_characters():
    built = record()
    assert built.context_ui_max == SWEEP_USABLE_TOKENS
    assert built.context_sweep.usable_band.rendered_characters == 1000
    assert built.context_ui_max != 1000


def test_context_ui_max_is_recorded_but_never_constitutive():
    """MUST 4: every band failing leaves no ceiling, and the record still qualifies."""
    assert "context_ui_max" not in CONSTITUTIVE_FIELDS
    assert "context_ui_max" not in EC_FIELD_MAP

    dark = record(context_sweep=sweep(usable=False))
    assert dark.context_ui_max is None
    assert unrecorded_constitutive_fields(dark) == ()
    assert is_qualified(dark) is True

    # A record with no sweep at all answers the same way.
    assert record(context_sweep=None).context_ui_max is None


def test_the_optional_projection_omits_what_was_never_measured():
    assert ec_optional_projection(record()) == {"context_ui_max": SWEEP_USABLE_TOKENS}
    assert ec_optional_projection(record(context_sweep=sweep(usable=False))) == {}
    assert EC_OPTIONAL_FIELD_MAP == {"context_ui_max": "context_ui_max"}


def test_observed_image_id_is_recorded_and_is_not_an_ec_field():
    assert "observed_image_id" in CONSTITUTIVE_FIELDS
    assert "observed_image_id" not in EC_FIELD_MAP
    assert RECORD_ONLY_FIELDS == ("observed_image_id",)


# --- the write sheet -------------------------------------------------------------


def qualified(**overrides) -> QualificationRecord:
    values = {"adoption_ruling": ruling()}
    values.update(overrides)
    return record(**values)


def test_a_complete_ruled_record_renders_one_update_command():
    sheet = emit_ec_write_sheet(qualified(), runtime_profile_id=PROFILE)
    assert sheet.blocked is False
    assert len(sheet.commands) == 1
    command = sheet.commands[0]
    assert command.startswith(f"{REGISTRY_CLI} update-instance {PROFILE} ")
    for column in EC_FIELD_MAP.values():
        assert f"--{column.replace('_', '-')} " in command
    assert f"--context-max-technical {BOUND_MAX_MODEL_LEN}" in command
    assert "--container-image registry/vllm:0.11.0" in command


@pytest.mark.parametrize(
    "override,missing",
    [
        (
            {"context_max_technical": None, "context_sweep": None},
            "context_max_technical",
        ),
        ({"operator_input": None}, "kv_cache_budget_max_technical"),
        ({"tool_parser": None}, "tool_parser"),
    ],
)
def test_an_unrecorded_field_blocks_the_sheet_entirely(override, missing):
    sheet = emit_ec_write_sheet(qualified(**override), runtime_profile_id=PROFILE)
    assert sheet.blocked is True
    assert missing in sheet.blocked_on
    assert sheet.commands == ()
    rendered = sheet.render()
    assert f"BLOCKED: UNRECORDED {missing}" in rendered


def test_a_blocked_sheet_renders_no_command_no_placeholder_no_comment():
    """Not a partial list, not a placeholder, not a commented-out line."""
    rendered = emit_ec_write_sheet(
        qualified(context_max_technical=None, context_sweep=None),
        runtime_profile_id=PROFILE,
    ).render()
    assert REGISTRY_CLI not in rendered
    assert "update-instance" not in rendered
    assert "TODO" not in rendered
    assert "<" not in rendered


def test_the_sheet_writes_context_ui_max_when_it_was_measured():
    command = emit_ec_write_sheet(qualified(), runtime_profile_id=PROFILE).commands[0]
    assert f"--context-ui-max {SWEEP_USABLE_TOKENS}" in command
    # Beside the technical ceiling, in the same unit, and not equal to it.
    assert f"--context-max-technical {BOUND_MAX_MODEL_LEN}" in command


def test_the_sheet_omits_context_ui_max_silently_when_it_is_absent():
    """MUST 5: an unmeasured optional column omits a flag; it never blocks."""
    sheet = emit_ec_write_sheet(
        qualified(context_sweep=sweep(usable=False)), runtime_profile_id=PROFILE
    )
    assert sheet.blocked is False
    assert "context_ui_max" not in sheet.blocked_on
    assert "--context-ui-max" not in sheet.commands[0]
    rendered = sheet.render()
    assert "context_ui_max" not in rendered
    assert "BLOCKED" not in rendered


def test_a_ui_max_above_the_technical_ceiling_is_refused_never_clamped():
    above = record(
        adoption_ruling=ruling(),
        context_sweep=sweep(tokens=BOUND_MAX_MODEL_LEN + 1),
    )
    with pytest.raises(AssessmentEcBridgeError, match="not a value to clamp"):
        emit_ec_write_sheet(above, runtime_profile_id=PROFILE)
    with pytest.raises(AssessmentEcBridgeError, match="exceeds context_max_technical"):
        verify_ec_write(above, runtime_profile_id=PROFILE, reader=FakeRegistry())


def test_a_ui_max_equal_to_the_technical_ceiling_is_admitted():
    """The EC invariant is `<=`, and the boundary is inside it."""
    exact = record(
        adoption_ruling=ruling(), context_sweep=sweep(tokens=BOUND_MAX_MODEL_LEN)
    )
    command = emit_ec_write_sheet(exact, runtime_profile_id=PROFILE).commands[0]
    assert f"--context-ui-max {BOUND_MAX_MODEL_LEN}" in command


def test_a_sheet_before_the_ruling_is_an_error_not_a_convenience():
    sheet = emit_ec_write_sheet(record(), runtime_profile_id=PROFILE)
    assert sheet.blocked is True
    assert "adoption_ruling" in sheet.blocked_on
    assert sheet.commands == ()


def test_the_provisioning_values_are_listed_and_never_invented():
    sheet = emit_ec_write_sheet(qualified(), runtime_profile_id=PROFILE)
    assert PROVISIONING_REQUIRED == ("port", "container_name", "kv_cache_budget_default")
    rendered = sheet.render()
    for field in PROVISIONING_REQUIRED:
        assert f"PROVISIONING_REQUIRED: {field}" in rendered
        assert f"--{field.replace('_', '-')} " not in sheet.commands[0]


def test_the_sheet_never_writes_observed_image_id_to_ec():
    command = emit_ec_write_sheet(qualified(), runtime_profile_id=PROFILE).commands[0]
    assert "observed-image-id" not in command
    assert "sha256:the-image-actually-running" not in command


def test_a_sheet_needs_a_record_and_a_profile_id():
    with pytest.raises(AssessmentEcBridgeError, match="QualificationRecord"):
        emit_ec_write_sheet({"not": "a record"}, runtime_profile_id=PROFILE)
    with pytest.raises(AssessmentEcBridgeError, match="runtime_profile_id"):
        emit_ec_write_sheet(qualified(), runtime_profile_id="  ")


# --- verify ----------------------------------------------------------------------


def test_verification_reports_field_by_field_equality():
    registry = FakeRegistry(instance())
    verification = verify_ec_write(
        qualified(), runtime_profile_id=PROFILE, reader=registry
    )
    assert registry.calls == [PROFILE]
    assert verification.verified is True
    assert {item.field for item in verification.comparisons} == (
        set(EC_FIELD_MAP) | {"context_ui_max"}
    )
    assert verification.mismatches == ()


def test_verification_names_every_field_that_differs():
    registry = FakeRegistry(instance(quantization="FP8", tool_parser="other"))
    verification = verify_ec_write(
        qualified(), runtime_profile_id=PROFILE, reader=registry
    )
    assert verification.verified is False
    assert {item.field for item in verification.mismatches} == {
        "quantization",
        "tool_parser",
    }


def test_a_missing_profile_is_reported_not_created():
    verification = verify_ec_write(
        qualified(), runtime_profile_id=PROFILE, reader=FakeRegistry(None)
    )
    assert verification.found is False
    assert verification.verified is False


def test_there_is_nothing_to_verify_while_the_sheet_is_blocked():
    with pytest.raises(AssessmentEcBridgeError, match="sheet is blocked"):
        verify_ec_write(record(), runtime_profile_id=PROFILE, reader=FakeRegistry())


def test_a_reader_without_the_read_method_is_refused():
    with pytest.raises(AssessmentEcBridgeError, match="get_instance"):
        verify_ec_write(
            qualified(), runtime_profile_id=PROFILE, reader=SimpleNamespace()
        )


def test_the_registry_store_satisfies_the_reader_port():
    """The port names one method, and the Registry's one read surface has it."""
    from Gepetto.EC.registry.store import RegistryStore

    assert hasattr(RegistryStore, "get_instance")
    assert isinstance(FakeRegistry(), RegistryReader)


# --- Assessment never writes to the Registry -------------------------------------


ASSESSMENT_PACKAGE = pathlib.Path(__file__).resolve().parents[1]
WRITE_SURFACE_CLASSES = frozenset({"RegistryTooling", "RuntimeLifecycleStore"})


def _names_called(tree: ast.AST) -> set[str]:
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                called.add(func.attr)
            elif isinstance(func, ast.Name):
                called.add(func.id)
    return called


def _imported_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def test_no_assessment_module_calls_a_raw_registry_write():
    """The Registry publishes its raw writers; this reads that list as SSOT.

    A writer added to `RAW_WRITE_METHODS` later is picked up here automatically,
    which is the point of reading the Registry's own list rather than copying it.
    """
    from Gepetto.EC.registry.store import RAW_WRITE_METHODS

    offenders: list[str] = []
    for path in ASSESSMENT_PACKAGE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        hits = _names_called(tree) & set(RAW_WRITE_METHODS)
        if hits:
            offenders.append(f"{path.name}: {sorted(hits)}")
    assert offenders == [], f"assessment reaches a raw registry writer: {offenders}"


def test_the_bridge_imports_no_registry_write_surface():
    """No write path, not even an unused one."""
    tree = ast.parse((ASSESSMENT_PACKAGE / "ec_bridge.py").read_text(encoding="utf-8"))
    imported = _imported_names(tree)
    assert not imported & WRITE_SURFACE_CLASSES
    assert not any("registry" in name for name in imported)


def test_no_assessment_module_imports_a_registry_write_surface():
    for path in ASSESSMENT_PACKAGE.rglob("*.py"):
        if "tests" in path.parts:
            continue
        imported = _imported_names(ast.parse(path.read_text(encoding="utf-8")))
        assert not imported & WRITE_SURFACE_CLASSES, path.name
