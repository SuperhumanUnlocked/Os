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

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol

import yaml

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


def resolve_field(row: Any, name: str) -> Any:
    """Read a required field, following a dotted path into a JSON column.

    ``port`` is a column; ``cli_flags.runtime.max_batch_size`` is a fact
    living inside one. Both are things an emitter cannot produce a correct
    artefact without, so both have to be expressible in ``required_fields``
    — otherwise a nested fact could only be checked by the emitter, and its
    absence would surface as a crash rather than a named refusal.
    """
    head, _, rest = name.partition(".")
    value = getattr(row, head, None)
    if not rest:
        return value
    if isinstance(value, str):
        try:
            value = json.loads(value or "{}")
        except ValueError:
            return None
    for key in rest.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
        if value is None:
            return None
    return value


def _missing_required(row: Any, required: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        name for name in required if resolve_field(row, name) is None
    )


def generate_client_release(
    rows: list[Any],
    out_dir: Path,
    *,
    client_id: str = "",
    dry_run: bool = False,
) -> ReleaseResult:
    """Generate Specs and lifecycle scripts for ``rows`` into ``out_dir``.

    ``rows`` are canonical ``RuntimeInstance`` rows. Each is dispatched to
    the emitter registered for its ``runtime``; a family with no emitter
    refuses rather than being skipped. A profile missing any of its
    emitter's ``required_fields`` refuses by name and field.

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
        emitter = _EMITTERS.get(row.runtime)
        if emitter is None:
            result.refusals.append(ProfileRefusal(
                runtime_profile_id=row.runtime_profile_id,
                code="UNSUPPORTED_RUNTIME",
                detail=(
                    f"no emitter registered for runtime '{row.runtime}'; "
                    f"registered: {sorted(_EMITTERS)}"
                ),
            ))
            continue

        missing = _missing_required(row, emitter.required_fields)
        if missing:
            result.refusals.append(ProfileRefusal(
                runtime_profile_id=row.runtime_profile_id,
                code="REQUIRED_FIELD_NULL",
                missing_fields=missing,
            ))
            continue

        try:
            emitted = emitter.emit(row)
        except GenerationError as error:
            result.refusals.append(ProfileRefusal(
                runtime_profile_id=row.runtime_profile_id,
                code="EMITTER_REFUSED",
                detail=str(error),
            ))
            continue

        files.extend(emitted)
        generated.append(row.runtime_profile_id)
        families.add(row.runtime)
        emit_notes = getattr(emitter, "notes", None)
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
