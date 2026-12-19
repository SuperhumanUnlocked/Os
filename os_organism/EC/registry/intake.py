"""
Profile intake — a launch-parameter file becomes a Registry row, or nothing.

Everything here happens BEFORE the database is touched. The file is read,
every key is checked for admissibility, every stated value is checked
against its declared unit, a candidate ``RuntimeInstance`` is built in
memory, and the generator is asked whether that candidate would actually
produce artefacts. Only if all four pass does the caller write.

The ordering is the point. Persisting first and checking
afterwards would leave the Registry holding rows that cannot generate,
which is the state BL-052 spent a campaign draining: a row that looks
registered, passes every schema constraint, and refuses the moment someone
asks for a release. A row reaches the table only once the emitter that
will have to read it has already agreed it can.

One pass, every problem:
  A refusal names EVERY offending field, not the first. An operator
  correcting a hand-written launch file otherwise pays one round trip per
  mistake, and the file is exactly the kind of artefact that arrives with
  four mistakes in it.

Intake never rewrites a value (Campaign P19):
  A non-canonical token is refused with its canonical spelling named, not
  silently mapped. ``canonical_quantization`` exists for the manifest
  ingest path, which is translating an external document; intake is
  recording what an operator claims is true, and an intake that quietly
  corrected `ModelOpt_NVFP4` to `modelopt_nvfp4` would also quietly
  correct the cases where the operator meant something else.

This module holds no store. It answers "is this file a row?" and hands
back the candidate; opening a transaction, checking for a duplicate id and
firing the post-commit hook belong to the command, which is where the
database already is.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Optional

import yaml

# The generator package registers its own emitters, so this one
# import is the whole dependency. It used to be three, with intake naming the
# concrete families: against an empty emitter table `check_generatable` answers
# UNSUPPORTED_RUNTIME for every row, so a forgotten import here would have
# refused every vLLM profile in the name of a check that never ran. That risk
# now belongs to the package that owns the emitters.
from os_organism.EC.registry.generator import check_generatable
from os_organism.EC.registry.launch_schema import (
    CONTAINER_NAME_COLLISION,
    INTAKE_NOT_WRITABLE,
    INTAKE_WRITABLE_COLUMNS,
    container_name_collisions,
    intake_writable,
    load_launch_json,
    load_launch_yaml,
    validate_composition_update,
    validate_launch_fields,
)
from os_organism.EC.registry.models import RuntimeInstance

# The provenance markers intake may claim. `admin_hotfix` and `migration`
# are deliberately absent: a hotfix is a correction to a row that already
# exists, and a migration is the schema's own writer. Neither describes a
# file an operator hands to this command.
INTAKE_CREATED_VIA: tuple[str, ...] = ("assessment", "admin_bootstrap")

# Columns the file states structurally and the Registry stores as a
# serialized string. The file says `cli_flags: {runtime: {...}}` because
# that is the shape the fact actually has; making the operator hand-embed
# a JSON string inside YAML would put quoting mistakes between them and a
# correct row.
JSON_OBJECT_COLUMNS: frozenset[str] = frozenset({
    "cli_flags", "quirks",
})
JSON_ARRAY_COLUMNS: frozenset[str] = frozenset({
    "kv_cache_dtype_allowed", "strengths",
})

# The columns a RuntimeInstance cannot be built without — they have no
# dataclass default. Named here so their absence is reported as a complete
# list beside every other problem, rather than as the single TypeError the
# constructor would raise on whichever one it noticed first.
#
# `last_updated`, `registered_at` and `created_at` are also defaultless but
# are NOT here: they are stamped, and they are closed to intake, so a file
# that named one is a non-writable-key refusal rather than a missing key.
REQUIRED_FILE_KEYS: tuple[str, ...] = (
    "runtime_profile_id", "model_id", "runtime", "device", "client_id",
)

_STAMPED_AT_INSERT: tuple[str, ...] = (
    "last_updated", "registered_at", "created_at",
)

_COLUMNS: frozenset[str] = frozenset(f.name for f in fields(RuntimeInstance))


class IntakeFileError(ValueError):
    """Named sanitized failure for a file that is not one mapping."""


@dataclass(frozen=True)
class IntakeRefusal:
    """One reason this file is not a row. ``field`` is '' when the problem
    is the file rather than a column."""

    field: str
    code: str
    detail: str

    def __str__(self) -> str:
        where = f"{self.field}: " if self.field else ""
        return f"{where}{self.code} — {self.detail}"


@dataclass(frozen=True)
class IntakePlan:
    """What intake decided, before anything was written."""

    candidate: Optional[RuntimeInstance]
    refusals: tuple[IntakeRefusal, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.refusals and self.candidate is not None


# ======================================================================
# Reading the file
# ======================================================================

def load_intake_file(path: Path) -> dict[str, Any]:
    """Parse one launch-parameter file into a mapping.

    YAML is the default parser because it is a superset of JSON, so a
    `.json` suffix is honoured for a precise error message rather than out
    of necessity. A document that is not a single mapping is refused here:
    a list of rows would be a batch import, which has its own command, its
    own all-or-nothing semantics and its own pre-backup.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise IntakeFileError(f"cannot read {path}: {error}") from None

    try:
        if path.suffix.lower() == ".json":
            parsed = load_launch_json(text)
        else:
            parsed = load_launch_yaml(text)
    except (ValueError, yaml.YAMLError) as error:
        raise IntakeFileError(f"{path} is not parseable: {error}") from None

    if parsed is None:
        raise IntakeFileError(f"{path} is empty")
    if not isinstance(parsed, dict):
        raise IntakeFileError(
            f"{path} must hold one object whose keys are Registry column "
            f"names; got {type(parsed).__name__}"
        )
    if not all(isinstance(key, str) for key in parsed):
        raise IntakeFileError(f"{path} has a non-string key")
    return parsed


# ======================================================================
# The four checks, in order
# ======================================================================

def _check_keys(payload: dict[str, Any]) -> list[IntakeRefusal]:
    """Every key must name a column, and that column must be open to intake.

    ``intake_writable`` is allowed to raise here. A key that is not a
    column at all is an operator typo and is refused by name; a key that IS
    a column but which ``launch_schema`` has not classified is a schema
    change nobody made an intake ruling on, and that is not the operator's
    mistake to be told about — it surfaces as ``LaunchVocabularyError``.
    """
    refusals: list[IntakeRefusal] = []
    for key in sorted(payload):
        if key not in _COLUMNS:
            refusals.append(IntakeRefusal(
                key, "UNKNOWN_KEY",
                "not a runtime_instances column",
            ))
            continue
        if not intake_writable(key):
            refusals.append(IntakeRefusal(
                key, "NOT_WRITABLE", INTAKE_NOT_WRITABLE[key],
            ))
    return refusals


def _serialize_json_columns(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], list[IntakeRefusal]]:
    """Render the structural columns as the strings the table holds.

    Sorted keys, so the same facts written in a different order produce the
    same column and therefore the same ``profile_revision``. A file that
    already states one of these as a string is accepted unchanged — the
    round trip through a Registry export produces exactly that — and its
    shape is then checked by ``validate_launch_fields`` like any other.
    """
    out = dict(payload)
    refusals: list[IntakeRefusal] = []
    for key in sorted(JSON_OBJECT_COLUMNS | JSON_ARRAY_COLUMNS):
        if key not in out or out[key] is None:
            continue
        value = out[key]
        if isinstance(value, str):
            continue
        wanted = dict if key in JSON_OBJECT_COLUMNS else list
        if not isinstance(value, wanted):
            refusals.append(IntakeRefusal(
                key, "WRONG_TYPE",
                f"must be a JSON {wanted.__name__} or its string form, got "
                f"{type(value).__name__}",
            ))
            continue
        out[key] = json.dumps(value, sort_keys=True)
    return out, refusals


def _check_required_keys(payload: dict[str, Any]) -> list[IntakeRefusal]:
    return [
        IntakeRefusal(
            key, "MISSING_REQUIRED_KEY",
            "a row cannot be built without it",
        )
        for key in REQUIRED_FILE_KEYS
        if payload.get(key) is None
    ]


def plan_intake(
    payload: dict[str, Any],
    *,
    created_via: str,
    now: str,
    created_by: Optional[str] = None,
) -> IntakePlan:
    """Decide whether ``payload`` is a row, without touching a database.

    The four checks run in the order a wrong answer would otherwise be
    hidden by the next one:

      1. **Keys.** An unknown or closed key is refused before its value is
         read, so a typo'd column name is not silently dropped and a
         closed one is not silently honoured.
      2. **Values.** ``validate_launch_fields`` judges every stated launch
         value against its declared unit and the ordering rules.
      3. **Candidate.** The row is built in memory.
      4. **Generatability.** ``check_generatable`` asks the emitter that
         will actually have to read this row.

    All four run whenever they can, so one invocation reports everything
    wrong with the file. Step 4 needs a candidate, and a candidate needs
    the identity columns, so it is the one step that can be skipped —
    reported as its own refusals rather than silently.

    The candidate is assembled from the ADMISSIBLE keys only. A file with
    a typo'd column name is then told both things at once: that `prt` is
    not a column, and that `port` — which the emitter needs and the typo
    failed to supply — is missing. Building from the raw payload instead
    would make the second half unsayable.

    ``created_via`` comes from the caller, never the file. The file states
    what the profile IS; provenance is a statement about who is doing the
    recording, and letting a file claim its own provenance would make the
    marker unfalsifiable.
    """
    return _decide(payload, payload, fixed={
        **{key: now for key in _STAMPED_AT_INSERT},
        "created_via": created_via,
        "created_by": created_by,
    })


# The columns that make a row the same logical profile. The primary key, and
# the two facts the Registry already refuses to rewrite: `RegistryStore.
# update_instance` forbids `model_id` (with the PK), and the manifest ingest
# refuses a profile whose artefact or runtime family disagrees with the row
# "rather than rewrite an identity". `device` joins them by PL ruling
# (BL-157 AP-3B, O-1): the same model on another device is another qualified
# deployment. A change to any of them is a different profile, which is a
# CREATE under a new id, never an UPDATE. (`update-instance --device` stays
# available as an admin correction; it is not a qualified-data path.)
IDENTITY_COLUMNS: tuple[str, ...] = ("runtime_profile_id", "model_id", "runtime", "device")


def plan_update(
    existing: RuntimeInstance,
    payload: dict[str, Any],
    *,
    now: str,
) -> IntakePlan:
    """Decide whether ``payload`` may update ``existing``, without a database.

    The payload states the columns it changes: a value replaces the row's, an
    explicit ``null`` clears it, an omitted key keeps it. The merged row is a
    COMPLETE candidate, and it goes through exactly the checks a CREATE does
    (``_decide``): admissible keys, units and ordering, and the emitter's own
    generatability verdict. There is no second validator.

    Refused before those checks are read: a payload that names an identity
    column (``IDENTITY_COLUMNS``) with a different value. Columns intake may
    not write keep the row's values, so lifecycle state and provenance
    (``registered_at``, ``created_via``, ``created_by``, ``created_at``) are
    untouched; only ``last_updated`` moves, to ``now``.
    """
    identity = [
        IntakeRefusal(
            column, "IDENTITY_CHANGE",
            f"{payload[column]!r} != row {getattr(existing, column)!r}; a "
            "different identity is a new profile, not an update",
        )
        for column in IDENTITY_COLUMNS
        if column in payload and payload[column] != getattr(existing, column)
    ]
    try:
        validate_composition_update(existing, payload)
    except (ValueError, TypeError) as error:
        identity.append(IntakeRefusal("cli_flags", "COMPOSITION_UPDATE_REFUSED", str(error)))
    merged = {
        **{column: getattr(existing, column) for column in sorted(INTAKE_WRITABLE_COLUMNS)},
        **payload,
    }
    fixed = {
        column: getattr(existing, column)
        for column in sorted(_COLUMNS) if not intake_writable(column)
    } | {"last_updated": now}
    return _decide(payload, merged, fixed=fixed, refusals=identity)


def container_name_refusals(
    candidate: RuntimeInstance, rows: Any,
) -> list[IntakeRefusal]:
    """The collision refusal for ``candidate`` against the Registry's ``rows``.

    Set-level, so it needs the rows the command already holds; the rule
    itself is ``launch_schema.container_name_collisions``, shared with the
    tooling writers.
    """
    others = container_name_collisions(
        candidate.runtime_profile_id, candidate.container_name, rows,
    )
    if not others:
        return []
    return [IntakeRefusal(
        "container_name", CONTAINER_NAME_COLLISION,
        f"{candidate.container_name!r} is already used by {list(others)}",
    )]


def _decide(
    stated: dict[str, Any],
    row: dict[str, Any],
    *,
    fixed: dict[str, Any],
    refusals: list[IntakeRefusal] | tuple[IntakeRefusal, ...] = (),
) -> IntakePlan:
    """The one decision procedure for CREATE and UPDATE.

    ``stated`` is what the caller wrote (its keys are checked for
    admissibility); ``row`` is the complete candidate's writable columns;
    ``fixed`` are the columns intake does not write (stamps, provenance,
    lifecycle).
    """
    refusals = list(refusals)
    refusals.extend(_check_keys(stated))

    normalised, shape_refusals = _serialize_json_columns(row)
    refusals.extend(shape_refusals)

    invalid_shapes = {refusal.field for refusal in shape_refusals}
    refusals.extend(
        IntakeRefusal(violation.field, violation.code, violation.detail)
        for violation in validate_launch_fields(normalised)
        if violation.field not in invalid_shapes
    )

    missing_identity = _check_required_keys(normalised)
    refusals.extend(missing_identity)
    if missing_identity:
        return IntakePlan(candidate=None, refusals=tuple(refusals))

    candidate = RuntimeInstance(**{
        **{
            key: value for key, value in normalised.items()
            if value is not None and key in _COLUMNS and intake_writable(key)
        },
        **fixed,
    })

    invalid_launch_flags = any(item.field == "cli_flags" for item in refusals)
    for refusal in check_generatable(candidate):
        if refusal.code == "CLI_FLAGS_SHAPE" and invalid_launch_flags:
            continue
        if refusal.missing_fields:
            # One refusal per field, not one naming all of them: the
            # operator fixes them field by field and the report is read
            # the same way.
            #
            # `detail` when the generator wrote one, because a refusal that
            # is ABOUT a value — a script name that does not match what the
            # emitter produces — carries the expected value there.
            # "required by the emitter" would be both wrong and useless for
            # it: the field is present, and the operator needs the name.
            refusals.extend(
                IntakeRefusal(
                    name, refusal.code,
                    refusal.detail
                    or f"required by the '{candidate.runtime}' emitter",
                )
                for name in refusal.missing_fields
            )
        else:
            refusals.append(IntakeRefusal("", refusal.code, refusal.detail))

    if refusals:
        return IntakePlan(candidate=None, refusals=tuple(refusals))
    return IntakePlan(candidate=candidate)
