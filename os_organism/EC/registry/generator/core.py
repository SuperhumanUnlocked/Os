"""
Generator core — orchestration, refusal, and verification.

Refusal over invention:
  An emitter declares the fields it cannot produce a correct artefact
  without. A NULL among them refuses that profile by name and field. It does
  not fall back to a legacy default, a runtime default, or a plausible
  number: every one of those would produce a file that looks launchable and
  is not, which is the failure mode BL-052 spent a campaign correcting.

  The same rule reaches the row's own claims about the artefacts: a
  `start_script` / `stop_script` that does not name the file this emitter
  produces refuses too. A row may not both generate and describe
  a launch that cannot be executed. An EMPTY such column is a per-host
  provisioning gap and says so with its own code; a WRONG one is a defect.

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
import shutil
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Protocol

import yaml

# ``resolve_field`` is imported, never redefined here. It reads a launch
# fact off a row by its declared name, and the name is launch_schema's
# vocabulary — the same dotted spelling an emitter's ``required_fields``
# uses and that ``FIELD_UNITS`` is keyed by. Two traversals would be two
# chances for "cli_flags.runtime.max_batch_size" to mean something
# slightly different depending on who asked.
from os_organism.EC.registry.launch_schema import (
    CliFlagsShapeError,
    composition_for_row,
    resolve_field,
)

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


#: The two refusals a lifecycle-script column can earn.
#:
#: SPLIT, not one code with a flag, because the two are different operator
#: situations and the difference decides a CLASSIFICATION, not only a message:
#:
#:   SCRIPT_NAME_NULL      the column is empty. On a host whose Registry was
#:                         just restored from the public baseline that is the
#:                         NORMAL state — the column is `seedable-local`, like
#:                         `port` and `container_name` — so it is a per-host
#:                         provisioning gap and `EC.profiles.reconcile` may
#:                         read it as PROVISIONING_REQUIRED.
#:   SCRIPT_NAME_MISMATCH  the column is filled and names a file that will not
#:                         exist. Nothing about the host is missing; a value
#:                         is wrong. That is an evidence defect and stays
#:                         REFUSED, because "provision the host" is the wrong
#:                         advice for it.
#:
#: A consumer that does not care about the difference branches on neither: both
#: are refusals and both keep the row NOT_GENERATABLE.
SCRIPT_NAME_NULL = "SCRIPT_NAME_NULL"
SCRIPT_NAME_MISMATCH = "SCRIPT_NAME_MISMATCH"


@dataclass(frozen=True)
class ProfileRefusal:
    """A profile deliberately not generated, and why.

    ``missing_fields`` is the NAMING channel, not only the NULL one: every
    consumer that reports which column an operator must fix reads it
    (`intake.plan_intake`, `router.core.deploy_state._first_field`,
    `EC.profiles.reconcile.classify_refusals`). A refusal that named its
    field only in prose would be a refusal those three could not act on, so
    a code that is about one column states it here and explains itself in
    ``detail``.
    """

    runtime_profile_id: str
    code: str
    missing_fields: tuple[str, ...] = ()
    detail: str = ""
    #: The value the named column must hold, when the refusal knows it.
    #: Structured rather than left inside ``detail``: `EC.profiles` prints the
    #: expected filename in its provisioning list and must not scrape it back
    #: out of a sentence — the message-prefix convention this package removed
    #: from `NOT_STATE_ROOT_REGISTRY` for exactly that reason. Empty wherever
    #: the refusal is about absence rather than about a specific value.
    expected: str = ""

    def __str__(self) -> str:
        if self.missing_fields and self.detail:
            return (
                f"{self.runtime_profile_id}: {self.code} — "
                f"{', '.join(self.missing_fields)}: {self.detail}"
            )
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
    # Identity of exactly this artefact set: full sha256 over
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

    def lifecycle_scripts(self, row: Any) -> dict[str, str]:
        """Registry column -> the artefact name this emitter derives for it.

        The emitter answers because the emitter is where the name is
        derived; a second derivation anywhere else would be a second
        authority on what a generated file is called.
        Called only after ``required_fields`` are known non-NULL, so an
        implementation may read `container_name` without guarding it.
        """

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


def _missing_required(row: Any, required: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        name for name in required if resolve_field(row, name) is None
    )


def _script_name_refusals(emitter: Emitter, row: Any) -> list[ProfileRefusal]:
    """Refuse every lifecycle-script column that does not name what is emitted.

    Why this is a generatability question and not a Router one:
    the Router aborts a start when the Agent-resolved ``script_name`` differs
    from the Registry's ``start_script`` (`router/core/runtime_manager.py`),
    and it projects a NULL column as ``""``. So a row with a NULL or stale
    script name generates, deploys, reports DEPLOYED — and then refuses to
    start, at the one moment the operator has no move left. Asking here makes
    that row NOT_GENERATABLE instead: refused by intake before it is written,
    and named with its field in the listing if it is already in the table.

    NULL and a wrong name are both refusals, and both are fixed by writing the
    expected name — but they are not the same fact about the host, so they
    carry different codes (see ``SCRIPT_NAME_NULL`` / ``SCRIPT_NAME_MISMATCH``
    above). An empty column on a freshly restored Registry is a provisioning
    gap; a filled column naming a file that will not exist is a defect.

    One refusal PER column, so each carries its own expected name in
    ``expected``: intake renders one line per offending field, and
    `EC.profiles` puts the filename straight into its provisioning list.
    """
    refusals: list[ProfileRefusal] = []
    for column, expected in sorted(emitter.lifecycle_scripts(row).items()):
        stated = resolve_field(row, column)
        if stated == expected:
            continue
        refusals.append(ProfileRefusal(
            runtime_profile_id=row.runtime_profile_id,
            code=SCRIPT_NAME_NULL if stated is None else SCRIPT_NAME_MISMATCH,
            missing_fields=(column,),
            detail=(
                f"must name the generated artefact: expected "
                f"'{expected}', row states {stated!r}"
            ),
            expected=expected,
        ))
    return refusals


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
    its required fields can be named, the fields must be present before the
    artefact names can be derived from them, and the names must be right
    before ``emit()`` is worth calling).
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

    mismatched = _script_name_refusals(emitter, row)
    if mismatched:
        return mismatched, []

    try:
        composition_for_row(row)
        emitted = emitter.emit(row)
    except CliFlagsShapeError as error:
        return [ProfileRefusal(
            runtime_profile_id=row.runtime_profile_id,
            code="CLI_FLAGS_SHAPE",
            detail=str(error),
        )], []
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


def _asset_files(expected: set[tuple[str, str, str]], inputs: tuple[str, ...]) -> list[GeneratedFile]:
    from os_organism.EC.device_agents.deploy.manifests import canonical_asset_manifest
    from os_organism.EC.registry.launch_schema import load_launch_json

    pending = expected.copy()
    files = []
    for raw in inputs:
        try:
            manifest = load_launch_json(raw)
            digest, content = canonical_asset_manifest(manifest)
        except (ValueError, RecursionError) as exc:
            raise GenerationError(f"invalid asset manifest: {exc}") from exc
        binding = manifest["mount_key"], manifest["kind"], digest
        if binding not in pending:
            raise GenerationError(f"unexpected or changed asset manifest: {binding}")
        pending.remove(binding)
        files.append(GeneratedFile(path=f"asset-{digest[7:]}.json", content=content, executable=False))
    if pending:
        raise GenerationError(f"missing asset manifests: {sorted(pending)}")
    return files


def generate_client_release(
    rows: list[Any],
    out_dir: Path,
    *,
    client_id: str = "",
    dry_run: bool = False,
    local_composition: bool = False,
    productive_composition: bool = False,
    asset_manifests: tuple[str, ...] = (),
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
    expected = set()
    if local_composition and productive_composition:
        raise GenerationError("choose preview or productive release")
    names = set()

    for row in sorted(rows, key=lambda r: r.runtime_profile_id):
        refusals, emitted = _evaluate(row)
        if refusals:
            result.refusals.extend(refusals)
            continue

        composition = composition_for_row(row)
        if composition is not None and not (local_composition or productive_composition):
            result.refusals.append(ProfileRefusal(
                runtime_profile_id=row.runtime_profile_id,
                code="COMPOSITION_REQUIRES_DEVICE_ADMISSION",
                detail="composed artifacts are available only for local inspection",
            ))
            continue
        if composition is not None:
            expected.update((a["mount_key"], a["kind"], a["manifest_sha256"]) for a in composition["assets"])
        if productive_composition:
            if composition is not None:
                emitted = [
                    GeneratedFile(path=item.path, content="#!/bin/sh\nexit 126 # DEVICE_GUARD_REQUIRED\n",
                                  executable=False) if item.path.endswith("_start.sh") else item
                    for item in emitted
                ]
            for item in emitted:
                if item.path.casefold() in names:
                    raise GenerationError("derived-name collision in productive release")
                names.add(item.path.casefold())
        files.extend(emitted)
        generated.append(row.runtime_profile_id)
        families.add(row.runtime)
        emit_notes = getattr(_EMITTERS[row.runtime], "notes", None)
        if emit_notes is not None:
            result.notes.extend(emit_notes(row))

    # Family-level artefacts (one stop script per family actually generated).
    for runtime in sorted(families):
        files.extend(_EMITTERS[runtime].family_files())

    files.extend(_asset_files(expected, asset_manifests))
    if expected:
        from os_organism.EC.device_agents.app.core.spec_loader import (
            SpecParseError,
            _validate_spec,
        )

        for item in files:
            if item.path.endswith(".yaml") and not item.path.endswith(NON_SPEC_YAML_SUFFIXES):
                spec = yaml.safe_load(item.content)
                try:
                    _validate_spec(spec, spec["profile"]["id"])
                except SpecParseError as exc:
                    raise GenerationError(str(exc)) from exc
        if result.refusals:
            raise GenerationError("cannot preview a partially refused release")
        if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
            raise GenerationError("composed preview requires an empty output directory")
    if expected and local_composition:
        # The existing deployment classifier refuses unknown files. Keep the
        # complete local preview out of both agent and profiles-only bundles.
        files.append(GeneratedFile(
            path="COMPOSITION_PREVIEW.txt",
            content="Local inspection only. Device admission and protected assets are pending.\n",
            executable=False,
        ))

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
    from os_organism.EC.device_agents.deploy.manifests import content_id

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
    from OS_ORGANISM_SPECS_DIR). Swapping it is how the real loader is made to
    read the release under test — the alternative, re-implementing the load,
    would verify the generator against a copy of the rules instead of the
    rules themselves.
    """
    from os_organism.EC.device_agents.app.core import spec_loader

    original = spec_loader.SPECS_DIR
    spec_loader.SPECS_DIR = Path(path)
    try:
        yield
    finally:
        spec_loader.SPECS_DIR = original


#: The one message a run without a docker CLI logs (F157-07). Module-level so
#: a test can assert the exact text an operator reads.
DOCKER_CLI_UNAVAILABLE = (
    "generator: docker CLI %r is not available on this host; the resolver's "
    "local image-digest lookup (capability filter) is skipped for every Spec "
    "in this run. Generated profiles do not depend on it."
)


@contextmanager
def _local_image_probe():
    """Run the Agent resolver with or without its local docker image lookup.

    ``resolve`` asks ``DockerInspector.image_identity`` for the local digest of
    each Spec's image (Step 8.5, the capability filter). On a host without a
    docker CLI -- the MainHost, where docker lives inside WSL -- every image
    then logged "docker command could not be executed" and "Cannot resolve
    digest ... (not pulled?)": one CLI fact reported as N image facts, and the
    second message wrong about its cause.

    The CLI is probed ONCE here. Absent, the run logs ``DOCKER_CLI_UNAVAILABLE``
    once and the resolver gets an inspector that answers "no digest" without
    shelling out -- the answer it already reached, minus the misleading
    per-image noise. Present, nothing is swapped, and an image that is not
    pulled is still reported per image by the inspector itself, which is the
    right granularity for that fact. Swapped the same way ``_specs_dir`` swaps
    the loader's directory: the real resolver runs, not a copy of it.
    """
    from os_organism.EC.device_agents.app.core import resolver

    inspector_cls = resolver.DockerInspector
    docker_bin = inspector_cls().docker_bin
    if shutil.which(docker_bin) is not None:
        yield True
        return

    logger.warning(DOCKER_CLI_UNAVAILABLE, docker_bin)

    class _NoDockerCli(inspector_cls):
        def image_identity(self, image_tag: str) -> Optional[str]:
            return None

    resolver.DockerInspector = _NoDockerCli
    try:
        yield False
    finally:
        resolver.DockerInspector = inspector_cls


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
    from os_organism.EC.device_agents.app.core.models import ResolveRequest
    from os_organism.EC.device_agents.app.core.resolver import resolve
    from os_organism.EC.device_agents.app.core.spec_loader import _validate_spec

    out_dir = Path(out_dir)
    results: list[SpecVerification] = []
    with _local_image_probe():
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
