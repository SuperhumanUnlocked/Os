# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Generator Core"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/generator/core.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Release orchestration: emitter dispatch, required-field refusal, collision guard, deterministic write, verification."
# DocID: "c6d7e8f9a0b1234567890123456cdef4"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pyyaml"]
# ---
"""
Generator core — orchestration, refusal, and verification.

Refusal over invention:
  An emitter declares the fields it cannot produce a correct artefact
  without. A NULL among them refuses that profile by name and field. It does
  not fall back to a legacy default, a runtime default, or a plausible
  number: every one of those would produce a file that looks launchable and
  is not, which is the failure mode BL-052 spent a campaign correcting.

Determinism:
  Same rows in, same bytes out. Profiles are emitted in sorted order,
  mappings are written in a fixed key order, and nothing carries a
  timestamp, a hostname or a run id. The only thing that moves the bytes is
  the row — which is exactly what ``profile_revision`` claims, so the claim
  becomes testable.

All-or-nothing write:
  Files reach disk only after every selected profile has emitted and the
  derived-name collision check has passed. A refusal excludes its profile
  from the set; it never leaves a half-written file behind.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol

import yaml

from Gepetto.EC.registry.launch_schema import resolve_field

logger = logging.getLogger(__name__)


# A release directory holds YAML that is NOT an Agent Spec: the
# TensorRT-LLM emitter writes a derived `<container>.llmargs.yaml`
# alongside each Spec. Verification excludes them by suffix rather than by
# "has no profile section", so a genuinely broken Spec still fails loudly
# instead of being quietly reclassified as not-a-Spec.
NON_SPEC_YAML_SUFFIXES: tuple[str, ...] = (".llmargs.yaml",)


class GenerationError(ValueError):
    """Named sanitized failure for a release that cannot be generated."""


@dataclass(frozen=True)
class GeneratedFile:
    """One artefact. ``path`` is relative to the release directory."""

    path: str
    content: str
    executable: bool = False


@dataclass(frozen=True)
class ProfileRefusal:
    """A profile deliberately not generated, and why."""

    runtime_profile_id: str
    code: str
    missing_fields: tuple[str, ...] = ()
    detail: str = ""

    def __str__(self) -> str:
        if self.missing_fields:
            return (
                f"{self.runtime_profile_id}: {self.code} — required field(s) "
                f"NULL: {', '.join(self.missing_fields)}"
            )
        return f"{self.runtime_profile_id}: {self.code} — {self.detail}"


@dataclass
class ReleaseResult:
    """Outcome of one release generation."""

    client_id: str
    files: list[GeneratedFile] = field(default_factory=list)
    refusals: list[ProfileRefusal] = field(default_factory=list)
    generated_profiles: tuple[str, ...] = ()
    written: tuple[str, ...] = ()
    dry_run: bool = False
    # Facts an emitter deliberately projected NOWHERE, with the reason. A
    # dropped fact must be visible: silence here would be the generator
    # quietly deciding a row carries something no artefact needs.
    notes: list[str] = field(default_factory=list)
    # Identity of exactly this artefact set (BL-050 AP-4): full sha256 over
    # every generated path and its bytes. Computed from `files`, so a dry run
    # reports the same id the written release would carry -- the operator can
    # see whether a release would change before anything touches disk. An empty
    # set still gets a digest, never None.
    profile_bundle_id: str = ""

    @property
    def ok(self) -> bool:
        """True when every selected profile produced artefacts.

        A refusal is not an error the caller may ignore: it means the
        Registry does not yet hold enough evidence to launch that profile.
        """
        return not self.refusals


class Emitter(Protocol):
    """A runtime family's artefact producer."""

    runtime: str
    required_fields: tuple[str, ...]

    def emit(self, row: Any) -> list[GeneratedFile]:
        ...

    def family_files(self) -> list[GeneratedFile]:
        """Artefacts shared by every profile of the family (stop script)."""

    def notes(self, row: Any) -> list[str]:
        """Optional: facts deliberately projected nowhere, and why."""


_EMITTERS: dict[str, Emitter] = {}


def register_emitter(emitter: Emitter) -> None:
    """Bind an emitter to its ``runtime`` value.

    Registration is explicit rather than discovered: a family without an
    emitter must refuse loudly, not be silently skipped by a scan that found
    no plugin.
    """
    _EMITTERS[emitter.runtime] = emitter


# ``resolve_field`` is re-exported, not redefined. It reads a launch fact
# off a row by its declared name, and the name is launch_schema's
# vocabulary — the same dotted spelling that an emitter's
# ``required_fields`` uses and that ``FIELD_UNITS`` is keyed by. Two
# traversals would be two chances for "cli_flags.runtime.max_batch_size" to
# mean something slightly different depending on who asked. Imported here
# because this is where the emitters already reach for it.


def _missing_required(row: Any, required: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        name for name in required if resolve_field(row, name) is None
    )


def _evaluate(row: Any) -> tuple[list[ProfileRefusal], list[GeneratedFile]]:
    """The single decision procedure: may this row be generated, and if so,
    what does it produce?

    Both questions are answered here because they are one question asked
    twice. ``EMITTER_REFUSED`` is only discoverable by running ``emit()``,
    so any "can this be generated?" check that did not run the emitter
    would be a different, weaker predicate wearing the same name — and the
    two would diverge the first time an emitter grew a refusal. Returning
    the artefacts alongside the refusals is what lets
    ``generate_client_release`` reuse this verdict instead of re-deriving
    it, so there is exactly one place where a refusal is decided.

    Refusal is terminal per row: the first failing check returns, matching
    the order a release has to apply them in (an emitter must exist before
    its required fields can be named, and the fields must be present before
    ``emit()`` may be called on them).
    """
    emitter = _EMITTERS.get(row.runtime)
    if emitter is None:
        return [ProfileRefusal(
            runtime_profile_id=row.runtime_profile_id,
            code="UNSUPPORTED_RUNTIME",
            detail=(
                f"no emitter registered for runtime '{row.runtime}'; "
                f"registered: {sorted(_EMITTERS)}"
            ),
        )], []

    missing = _missing_required(row, emitter.required_fields)
    if missing:
        return [ProfileRefusal(
            runtime_profile_id=row.runtime_profile_id,
            code="REQUIRED_FIELD_NULL",
            missing_fields=missing,
        )], []

    try:
        emitted = emitter.emit(row)
    except GenerationError as error:
        return [ProfileRefusal(
            runtime_profile_id=row.runtime_profile_id,
            code="EMITTER_REFUSED",
            detail=str(error),
        )], []

    return [], emitted


def check_generatable(row: Any) -> list[ProfileRefusal]:
    """Would ``row`` generate? Returns the refusals, empty when it would.

    THE callable authority on the question. Before this existed the answer
    lived inside ``generate_client_release`` as three inline checks, so
    asking it meant generating a release — which is why every caller that
    only wanted to know (an intake validating a candidate, an operator
    checking a row before committing to it) either wrote a private copy of
    the rules or wrote a file it did not want. A private copy is the worse
    of the two: it agrees on the day it is written and drifts silently
    afterwards, and its disagreement shows up as a release that refuses a
    row something else just promised was fine.

    PURE. No filesystem, no network, no device, no Registry. The row is the
    only input and it is not mutated. This holds because ``emit()`` is pure
    in memory — it builds strings and returns them, and ``_write`` is the
    only thing in this module that touches disk. The purity is therefore
    inherited, not enforced, and the tests assert it on both halves so that
    an emitter that later reaches for a file fails here rather than turning
    every caller of this function into an I/O path.

    Scope is ONE ROW. The derived-name collision guard is a property of a
    SET of rows — two rows whose containers derive the same script name —
    so it cannot be answered here and is not attempted; it stays in
    ``generate_client_release``, where the set exists, and raises rather
    than refusing because a collision invalidates the whole release rather
    than excusing one profile from it.

    The return is a list, though a row refuses for at most one reason
    today: the checks are ordered and terminal (an absent emitter has no
    required fields to name). A list keeps the shape honest if that ever
    stops being true, and keeps the caller writing the same code either
    way.
    """
    refusals, _files = _evaluate(row)
    return refusals


def generate_client_release(
    rows: list[Any],
    out_dir: Path,
    *,
    client_id: str = "",
    dry_run: bool = False,
) -> ReleaseResult:
    """Generate Specs and lifecycle scripts for ``rows`` into ``out_dir``.

    ``rows`` are canonical ``RuntimeInstance`` rows. Whether each may be
    generated is decided by ``check_generatable`` — literally the same
    ``_evaluate`` call, not a parallel copy of it — so a row this function
    refuses is exactly a row that function refuses, by construction rather
    than by two implementations being kept in step.

    Two derived names colliding fails the WHOLE set, not just the pair: a
    release in which one profile's script silently overwrites another's is
    not partially correct, it is wrong everywhere, and the operator has no
    way to see which half survived.

    ``dry_run`` performs every check and produces every byte in memory but
    writes nothing.
    """
    result = ReleaseResult(client_id=client_id, dry_run=dry_run)
    files: list[GeneratedFile] = []
    generated: list[str] = []
    families: set[str] = set()

    for row in sorted(rows, key=lambda r: r.runtime_profile_id):
        refusals, emitted = _evaluate(row)
        if refusals:
            result.refusals.extend(refusals)
            continue

        files.extend(emitted)
        generated.append(row.runtime_profile_id)
        families.add(row.runtime)
        emit_notes = getattr(_EMITTERS[row.runtime], "notes", None)
        if emit_notes is not None:
            result.notes.extend(emit_notes(row))

    # Family-level artefacts (one stop script per family actually generated).
    for runtime in sorted(families):
        files.extend(_EMITTERS[runtime].family_files())

    # Collision guard, across the complete set including family artefacts.
    seen: dict[str, str] = {}
    for item in files:
        if item.path in seen and seen[item.path] != item.content:
            raise GenerationError(
                f"derived-name collision on '{item.path}': two profiles emit "
                "the same filename with different content; the release is "
                "refused whole rather than letting one silently win"
            )
        seen[item.path] = item.content

    # De-duplicate identical family artefacts emitted once per family.
    unique: dict[str, GeneratedFile] = {}
    for item in files:
        unique[item.path] = item
    result.files = [unique[path] for path in sorted(unique)]
    result.generated_profiles = tuple(generated)
    result.profile_bundle_id = _profile_bundle_id(result.files)

    if not dry_run:
        result.written = _write(result.files, out_dir)
        logger.info(
            "generator: wrote %d file(s) for %d profile(s) into %s",
            len(result.written), len(generated), out_dir,
        )
    return result


def _profile_bundle_id(files: list[GeneratedFile]) -> str:
    """Identity of the artefact set, computed before it reaches disk.

    Must agree byte-for-byte with ``compute_profile_bundle_id`` run over the
    written directory. It does, because ``_write`` writes exactly
    ``content.encode("utf-8")`` with LF newlines and adds no other file.

    Imported lazily, matching ``verify_specs``: the digest contract lives with
    the manifests that carry it, and the generator must not take a module-level
    dependency on the device-agent deploy package to hold a value.
    """
    from Gepetto.EC.device_agents.deploy.manifests import content_id

    return content_id((item.path, item.content.encode("utf-8")) for item in files)


def _write(files: list[GeneratedFile], out_dir: Path) -> tuple[str, ...]:
    """Write the release. Newlines are LF regardless of host platform.

    The scripts run on a Linux device; a CRLF written by a Windows executor
    would make the shebang line unparseable there, and the failure would
    surface on the device rather than here.
    """
    out_dir = Path(out_dir)
    written: list[str] = []
    for item in files:
        target = out_dir / item.path
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(item.content)
        if item.executable:
            target.chmod(0o755)
        written.append(item.path)
    return tuple(written)


# ======================================================================
# Verification
# ======================================================================

@dataclass
class SpecVerification:
    """Verification outcome for one generated Spec."""

    filename: str
    profile_id: str
    valid: bool
    error: Optional[str] = None
    argv: tuple[str, ...] = ()
    script_name: str = ""


@contextmanager
def _specs_dir(path: Path):
    """Point the Device Agent's spec loader at ``path`` for the duration.

    ``load_spec`` resolves against the module-level ``SPECS_DIR`` (normally
    from GEPETTO_SPECS_DIR). Swapping it is how the real loader is made to
    read the release under test — the alternative, re-implementing the load,
    would verify the generator against a copy of the rules instead of the
    rules themselves.
    """
    from Gepetto.EC.device_agents.app.core import spec_loader

    original = spec_loader.SPECS_DIR
    spec_loader.SPECS_DIR = Path(path)
    try:
        yield
    finally:
        spec_loader.SPECS_DIR = original


def verify_specs(out_dir: Path) -> list[SpecVerification]:
    """Validate every generated Spec against the REAL Device-Agent contract.

    Not a re-implementation of the rules: this calls the Device Agent's own
    ``_validate_spec`` and its ``resolve``, so a Spec that passes here is one
    the Agent accepts. A local copy of the rules would drift, and would prove
    only that the generator agrees with itself.

    The resolver dry-run additionally proves the Spec is *resolvable* on its
    own default budget: that ``exec_template.argv`` references only facts the
    Spec states, and that ``defaults.kv_cache_budget`` survives the
    constraints the same Spec declares.
    """
    from Gepetto.EC.device_agents.app.core.models import ResolveRequest
    from Gepetto.EC.device_agents.app.core.resolver import resolve
    from Gepetto.EC.device_agents.app.core.spec_loader import _validate_spec

    out_dir = Path(out_dir)
    results: list[SpecVerification] = []
    for path in sorted(out_dir.glob("*.yaml")):
        if path.name.endswith(NON_SPEC_YAML_SUFFIXES):
            continue
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        profile_id = ((raw or {}).get("profile") or {}).get("id", path.stem)
        try:
            _validate_spec(raw, profile_id)
        except Exception as error:  # noqa: BLE001 - reported, never swallowed
            results.append(SpecVerification(
                filename=path.name, profile_id=profile_id, valid=False,
                error=f"{type(error).__name__}: {error}",
            ))
            continue

        with _specs_dir(out_dir):
            response = resolve(ResolveRequest(profile_id=profile_id, overrides={}))

        if not response.validated or response.effective_launch is None:
            detail = "; ".join(
                f"{e.code}[{e.field}]: {e.message}" for e in response.errors
            ) or "resolver returned no effective launch"
            results.append(SpecVerification(
                filename=path.name, profile_id=profile_id, valid=False,
                error=f"resolver rejected: {detail}",
            ))
            continue

        exec_block = response.effective_launch.exec
        results.append(SpecVerification(
            filename=path.name, profile_id=profile_id, valid=True,
            argv=tuple(exec_block.argv),
            script_name=exec_block.script_name,
        ))
    return results
