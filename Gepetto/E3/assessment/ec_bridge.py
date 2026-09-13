# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment EC Write Sheet"
# DocType: "Code"
# CodeType: "Service"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentEcBridge"
# FilePath: "Gepetto/E3/assessment/ec_bridge.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Renders the operator's Registry write sheet and verifies it afterwards. Never writes."
# DocID: "bl134-assessment-ec-bridge-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""The bridge from a finished qualification to the Registry — one way only.

ASSESSMENT NEVER WRITES TO THE REGISTRY. This module renders commands for a
human to run and later reads back what that human did. There is no write path
here, not even an unused one: nothing in this file imports `RegistryTooling`,
`RuntimeLifecycleStore` or any of `store.RAW_WRITE_METHODS`, and
`test_ec_bridge.py` proves it by scanning this module's own AST against the
Registry's published list of raw writers.

Reading goes through the Registry's one read surface. `Gepetto/EC/registry/`'s
FACT_SHEET states it in those words -- "Three write surfaces, one read surface",
`RegistryStore`: "Reads everywhere; writes only via the wrappers below" -- so the
reader a caller passes in is a `RegistryStore`. It arrives as an argument rather
than an import so that the write half of that class is not reachable from here
at all; `RegistryReader` below names the one method this module calls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, runtime_checkable

from .records import (
    CONSTITUTIVE_FIELDS,
    QualificationRecord,
    constitutive_values,
    unrecorded_constitutive_fields,
)

REGISTRY_CLI = "python -m Gepetto.EC.registry.cli"

# The three values the Registry needs that a qualification does not contain. The
# sheet LISTS them and never guesses one: a port or a container name invented
# here would be a number the operator never chose, sitting in the row that says
# how the service is reached.
PROVISIONING_REQUIRED = (
    "port",
    "container_name",
    "kv_cache_budget_default",
)

# Constitutive record field -> the Registry column it is written to. A field
# absent from this map is recorded and NOT written: `observed_image_id` is the
# one, and it is deliberate -- it is evidence about the run that produced the
# qualification, not a property of the profile EC serves.
EC_FIELD_MAP: Mapping[str, str] = {
    "context_max_technical": "context_max_technical",
    "kv_cache_budget_max_technical": "kv_cache_budget_max_technical",
    "tool_parser": "tool_parser",
    "reasoning_parser": "reasoning_parser",
    "model_revision": "model_revision",
    "container_image_ref": "container_image",
    "quantization": "quantization",
}
RECORD_ONLY_FIELDS = tuple(
    field for field in CONSTITUTIVE_FIELDS if field not in EC_FIELD_MAP
)

# Recorded record value -> the Registry column it is written to, for values that
# are NOT constitutive. A SEPARATE map from `EC_FIELD_MAP` and not a flag on it,
# because membership in that map has one consequence this set must not inherit:
# a constitutive field that cannot be projected BLOCKS the whole sheet
# (`emit_ec_write_sheet` below). `context_ui_max` is a measurement that may
# legitimately not exist -- a sweep in which every band failed produced no
# ceiling, which is a band result and not a subject verdict -- so its absence
# must omit a column, never withhold the sheet. Two maps make that difference
# structural instead of a condition somebody has to remember.
EC_OPTIONAL_FIELD_MAP: Mapping[str, str] = {
    "context_ui_max": "context_ui_max",
}


class AssessmentEcBridgeError(RuntimeError):
    """A write sheet could not be rendered, or a verification could not run."""


@runtime_checkable
class RegistryReader(Protocol):
    """The one method this module calls on the Registry.

    A port, not a second facade: `RegistryStore` satisfies it as it stands. It
    exists so that the concrete class -- which also carries the raw writers --
    never has to be imported here, which is what makes "no write path, not even
    an unused one" a fact about the file rather than a promise.
    """

    def get_instance(self, runtime_profile_id: str) -> Any: ...


# The record keeps a parser as the JSON object the launch actually carried; the
# Registry column holds a single token from `launch_schema.PARSER_TOKENS`. The
# projection happens HERE, at the EC boundary, and nowhere else -- the record's
# own truth is the object, and flattening it earlier would lose the rest of it.
_PARSER_FIELDS = ("tool_parser", "reasoning_parser")


def ec_value(field: str, raw: Any) -> Any:
    """The value the Registry column takes, or None when it cannot be projected."""
    if field not in _PARSER_FIELDS:
        return raw
    if isinstance(raw, Mapping):
        token = raw.get("name")
        return token if isinstance(token, str) and token.strip() else None
    return raw if isinstance(raw, str) and raw.strip() else None


def ec_projection(record: QualificationRecord) -> dict[str, Any]:
    """Every constitutive field as EC would hold it."""
    resolved = constitutive_values(record)
    return {field: ec_value(field, resolved[field]) for field in EC_FIELD_MAP}


def ec_optional_projection(record: QualificationRecord) -> dict[str, Any]:
    """The recorded non-constitutive columns, omitting the ones with no value.

    A field missing from this mapping was never measured. That is the whole
    difference between it and `ec_projection`, which always names every field it
    knows about and reports `None` for the ones the record cannot answer.
    """
    projected = {
        field: getattr(record, field, None) for field in EC_OPTIONAL_FIELD_MAP
    }
    return {field: value for field, value in projected.items() if value is not None}


def _refuse_incoherent_ceiling(record: QualificationRecord) -> None:
    """A UI ceiling above the technical one is refused, never quietly lowered.

    The EC tooling invariant is `context_ui_max <= context_max_technical`, and
    the two numbers reach the record by different routes: one is measured by the
    sweep, the other is bound off the live runtime. When they contradict each
    other, one of the two measurements is wrong and clamping the sheet to the
    smaller would write a plausible number over the evidence that something is
    broken. The check lives HERE rather than on the record for the same reason
    the parser projection does: it is EC's invariant, about EC's columns, and the
    record is allowed to hold the contradiction that proves it.
    """
    technical = record.context_max_technical
    ui_max = record.context_ui_max
    if technical is None or ui_max is None:
        return
    if ui_max > technical:
        raise AssessmentEcBridgeError(
            f"context_ui_max {ui_max} exceeds context_max_technical {technical}; "
            "the sweep demonstrated a context the bound runtime does not admit, "
            "which is a contradiction to resolve and not a value to clamp"
        )


def _cli_option(column: str) -> str:
    return "--" + column.replace("_", "-")


def _render_value(value: Any) -> str:
    text = str(value)
    return text if text and " " not in text else f'"{text}"'


@dataclass(frozen=True, slots=True)
class EcWriteSheet:
    """What the operator should run, or why there is nothing to run.

    `blocked_on` and `commands` are mutually exclusive by construction. A sheet
    that is blocked carries NO commands -- not a partial list, not a placeholder,
    not a commented-out line. A half-rendered sheet is the thing most likely to
    be pasted anyway.
    """

    runtime_profile_id: str
    subject_identity: str
    blocked_on: tuple[str, ...]
    commands: tuple[str, ...]
    provisioning_required: tuple[str, ...]
    record_only: tuple[str, ...]

    @property
    def blocked(self) -> bool:
        return bool(self.blocked_on)

    def render(self) -> str:
        lines = [f"# EC write sheet for {self.runtime_profile_id}"]
        lines.append(f"# subject: {self.subject_identity}")
        if self.blocked:
            lines.extend(f"BLOCKED: UNRECORDED {field}" for field in self.blocked_on)
            lines.append("# no commands are rendered while any field is unrecorded")
            return "\n".join(lines) + "\n"
        lines.append("")
        lines.extend(self.commands)
        lines.append("")
        lines.extend(
            f"PROVISIONING_REQUIRED: {field}" for field in self.provisioning_required
        )
        lines.extend(
            f"# recorded, not written to EC: {field}" for field in self.record_only
        )
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocked": self.blocked,
            "blocked_on": list(self.blocked_on),
            "commands": list(self.commands),
            "provisioning_required": list(self.provisioning_required),
            "record_only": list(self.record_only),
            "runtime_profile_id": self.runtime_profile_id,
            "subject_identity": self.subject_identity,
        }


def emit_ec_write_sheet(
    record: QualificationRecord,
    *,
    runtime_profile_id: str,
) -> EcWriteSheet:
    """Render the Registry commands, or refuse and say which field is missing.

    THE ORDER THE SHEET ENFORCES:

        record complete -> adoption ruling persisted -> sheet rendered ->
        operator executes -> verify -> (purge only after that)

    A sheet before the ruling is an error, not a convenience: the sheet is what
    turns a measurement into a served profile, and nothing should be able to do
    that before a named human decided it should happen. So a missing ruling
    blocks the sheet exactly as a missing constitutive field does.
    """
    if not isinstance(record, QualificationRecord):
        raise AssessmentEcBridgeError("a write sheet needs a QualificationRecord")
    if not isinstance(runtime_profile_id, str) or not runtime_profile_id.strip():
        raise AssessmentEcBridgeError("a write sheet needs a runtime_profile_id")
    _refuse_incoherent_ceiling(record)

    blocked = list(unrecorded_constitutive_fields(record))
    # A parser recorded as an object with no name cannot become a Registry token.
    # It is recorded but not writable, which is a block for the same reason an
    # unrecorded field is: the sheet would otherwise have to invent the token.
    projected = ec_projection(record)
    blocked.extend(
        field
        for field in EC_FIELD_MAP
        if field not in blocked and projected[field] is None
    )
    if record.adoption_ruling is None:
        blocked.append("adoption_ruling")

    if blocked:
        return EcWriteSheet(
            runtime_profile_id=runtime_profile_id,
            subject_identity=record.subject_identity,
            blocked_on=tuple(blocked),
            commands=(),
            provisioning_required=PROVISIONING_REQUIRED,
            record_only=RECORD_ONLY_FIELDS,
        )

    # The optional columns follow the constitutive ones and simply are not there
    # when they were not measured. No placeholder, no explicit null: a column the
    # sheet does not name is a column the operator does not touch, which leaves
    # whatever EC already holds alone.
    optional = ec_optional_projection(record)
    options = " ".join(
        [
            f"{_cli_option(column)} {_render_value(projected[field])}"
            for field, column in EC_FIELD_MAP.items()
        ]
        + [
            f"{_cli_option(EC_OPTIONAL_FIELD_MAP[field])} {_render_value(value)}"
            for field, value in optional.items()
        ]
    )
    command = f"{REGISTRY_CLI} update-instance {runtime_profile_id} {options}"
    return EcWriteSheet(
        runtime_profile_id=runtime_profile_id,
        subject_identity=record.subject_identity,
        blocked_on=(),
        commands=(command,),
        provisioning_required=PROVISIONING_REQUIRED,
        record_only=RECORD_ONLY_FIELDS,
    )


@dataclass(frozen=True, slots=True)
class FieldComparison:
    """One field of the sheet against what the Registry actually holds."""

    field: str
    column: str
    expected: Any
    actual: Any

    @property
    def matches(self) -> bool:
        if self.expected is None or self.actual is None:
            return self.expected is None and self.actual is None
        if isinstance(self.expected, (int, float)) and isinstance(
            self.actual, (int, float)
        ):
            return float(self.expected) == float(self.actual)
        return str(self.expected) == str(self.actual)

    def to_dict(self) -> dict[str, Any]:
        return {
            "actual": self.actual,
            "column": self.column,
            "expected": self.expected,
            "field": self.field,
            "matches": self.matches,
        }


@dataclass(frozen=True, slots=True)
class EcVerification:
    """Field-by-field, what the Registry holds against what the sheet said."""

    runtime_profile_id: str
    subject_identity: str
    found: bool
    comparisons: tuple[FieldComparison, ...]

    @property
    def verified(self) -> bool:
        return self.found and all(item.matches for item in self.comparisons)

    @property
    def mismatches(self) -> tuple[FieldComparison, ...]:
        return tuple(item for item in self.comparisons if not item.matches)

    def to_dict(self) -> dict[str, Any]:
        return {
            "comparisons": [item.to_dict() for item in self.comparisons],
            "found": self.found,
            "mismatches": [item.field for item in self.mismatches],
            "runtime_profile_id": self.runtime_profile_id,
            "subject_identity": self.subject_identity,
            "verified": self.verified,
        }


def verify_ec_write(
    record: QualificationRecord,
    *,
    runtime_profile_id: str,
    reader: RegistryReader,
) -> EcVerification:
    """Read the profile back and report field-by-field equality against the sheet.

    Reports, never repairs. A mismatch here means the operator ran something
    other than the sheet, or something changed afterwards, and both are facts a
    human has to look at -- writing the "correct" value from here would erase the
    evidence of whichever it was, and this module has no write path to do it
    with anyway.
    """
    sheet = emit_ec_write_sheet(record, runtime_profile_id=runtime_profile_id)
    if sheet.blocked:
        raise AssessmentEcBridgeError(
            "there is nothing to verify: the write sheet is blocked on "
            f"{list(sheet.blocked_on)}"
        )
    if not hasattr(reader, "get_instance"):
        raise AssessmentEcBridgeError(
            "the registry reader must expose get_instance; assessment reads the "
            "registry through its read surface and nothing else"
        )
    instance = reader.get_instance(runtime_profile_id)
    projected = ec_projection(record)
    # Exactly the columns the sheet wrote, which is what this function claims to
    # check. An optional column the sheet omitted is not compared: the sheet
    # asked for no change there, so whatever EC holds is not a mismatch with it.
    optional = ec_optional_projection(record)
    written = [(field, column, projected[field]) for field, column in EC_FIELD_MAP.items()]
    written += [
        (field, EC_OPTIONAL_FIELD_MAP[field], value)
        for field, value in optional.items()
    ]
    comparisons = tuple(
        FieldComparison(
            field=field,
            column=column,
            expected=expected,
            actual=None if instance is None else getattr(instance, column, None),
        )
        for field, column, expected in written
    )
    return EcVerification(
        runtime_profile_id=runtime_profile_id,
        subject_identity=record.subject_identity,
        found=instance is not None,
        comparisons=comparisons,
    )
