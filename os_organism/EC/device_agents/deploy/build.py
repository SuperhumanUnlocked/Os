"""Assembles the full and the profiles-only device-agent bundles from a
generated profile release, deterministically and without remote I/O.
"""

import datetime
import shutil
import tarfile
import tempfile
from pathlib import Path

import yaml

from os_organism.config.yaml_strict import strict_safe_load

from ..app import __version__ as AGENT_VERSION
from .git_read import GitError, make_git_runner
from .manifests import (
    DEFAULT_MIN_AGENT_VERSION,
    AgentInfo,
    ProfileEntry,
    ProfileManifest,
    ReleaseManifest,
    SourceProvenance,
    compute_agent_payload_id,
    compute_hashes,
    compute_profile_bundle_id,
    make_release_id,
    validate_pairing,
)

# device_agents package root (deploy/ -> device_agents)
_DA_ROOT = Path(__file__).resolve().parents[1]
# Default bundle destination: `dist_dir()` on the state root (BL-162), never
# inside the checkout -- a sealed release root must not receive build output.
# `_DIST_DIR` is an override seam only (tests point it at tmp); None resolves
# the state root at call time. An explicit `--output` bypasses both.
_DIST_DIR: Path | None = None
_REPO_ROOT = _DA_ROOT.parents[2]


def _dist_dir() -> Path:
    if _DIST_DIR is not None:
        return _DIST_DIR
    from os_organism.persistence.state_root import dist_dir

    return dist_dir()

RELEASE_MANIFEST_NAME = "release-manifest.json"
PROFILE_MANIFEST_NAME = "profile-manifest.json"

# A generated release is FLAT. The bundle is not: the device unit points at
# <profiles_root>/current/specs and .../scripts, so the build splits the flat
# set into those two directories. A TensorRT profile's derived LlmArgs config
# travels with the scripts -- the start script reads it from beside itself.
_LLMARGS_SUFFIX = ".llmargs.yaml"
_START_SUFFIX = "_start.sh"


class BuildError(Exception):
    """Bundle build refused. `errors` carries the pairing failure list."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _default_bundle_version(today: datetime.date) -> str:
    # Date-based bundle version; the trailing .1 is the intra-day build ordinal.
    return today.strftime("%Y.%m.%d") + ".1"


def default_output_path(release_id: str) -> Path:
    """Bundle destination when --output is omitted."""
    return _dist_dir() / f"bundle-{release_id}.tar.gz"


def source_provenance(runner=None, *, now: datetime.datetime | None = None) -> SourceProvenance | None:
    """Record branch/commit/dirty for the tree being built.

    Returns None outside a git checkout — the field is additive-optional, so a
    build from an exported tree still produces a valid manifest.
    """
    run = runner or make_git_runner(_REPO_ROOT)
    try:
        branch = run(["rev-parse", "--abbrev-ref", "HEAD"]).strip()
        commit = run(["rev-parse", "HEAD"]).strip()
        dirty = bool(run(["status", "--porcelain"]).strip())
    except (GitError, OSError):
        return None
    stamp = now or datetime.datetime.now(datetime.timezone.utc)
    return SourceProvenance(
        branch=branch,
        commit=commit,
        dirty=dirty,
        built_at=stamp.isoformat(),
    )


def _check_release_yaml(path: Path) -> None:
    doc = strict_safe_load(path.read_text(encoding="utf8"))
    if not isinstance(doc, dict) or not doc:
        raise ValueError("expected a mapping")
    metadata = doc.get("metadata", {})
    if not isinstance(metadata, dict):
        raise ValueError("invalid metadata")
    if "composition" in doc or "composition" in metadata or "activation" in metadata:
        raise ValueError("composition is not admitted")
    if path.name.endswith(_LLMARGS_SUFFIX):
        if "profile" in doc or "exec_template" in doc:
            raise ValueError("Spec disguised as config")
        return
    profile, template = doc.get("profile"), doc.get("exec_template")
    if not isinstance(profile, dict) or not isinstance(template, dict):
        raise ValueError("missing profile or exec_template")
    start = template.get("script_name")
    if not isinstance(profile.get("id"), str) or not profile["id"].strip():
        raise ValueError("invalid profile id")
    if (not isinstance(start, str) or not start.endswith(_START_SUFFIX)
            or "/" in start or "\\" in start or ":" in start):
        raise ValueError("invalid exec_template.script_name")


def classify_release(profiles_dir: Path | str) -> tuple[list[Path], list[Path]]:
    """Split a flat generated release into (spec files, script files).

    Specs are ``*.yaml`` except ``*.llmargs.yaml``; scripts are ``*.sh`` plus
    the ``*.llmargs.yaml`` configs. An unrecognised file is refused rather than
    skipped: a generated artefact the bundle silently dropped would surface as
    a missing file on the device, long after the build that lost it.
    """
    profiles_dir = Path(profiles_dir)
    if not profiles_dir.is_dir():
        raise BuildError([f"profiles dir does not exist: {profiles_dir}"])
    specs: list[Path] = []
    scripts: list[Path] = []
    unknown: list[str] = []
    for path in sorted(profiles_dir.iterdir()):
        if path.is_symlink() or not path.is_file():
            unknown.append(f"not a file: {path.name}")
            continue
        try:
            if path.name.endswith(".yaml"):
                _check_release_yaml(path)
                (scripts if path.name.endswith(_LLMARGS_SUFFIX) else specs).append(path)
            elif path.name.endswith((_START_SUFFIX, "_stop.sh")):
                script = path.read_text(encoding="utf8")
                if not script.startswith("#!") or "COMPOSED_LAUNCH_NOT_ADMITTED" in script:
                    raise ValueError("invalid or guarded composition script")
                scripts.append(path)
            else:
                unknown.append(f"unrecognised release artefact: {path.name}")
        except (OSError, ValueError, TypeError, yaml.YAMLError, RecursionError) as exc:
            unknown.append(f"{path.name}: {exc}")
    if unknown:
        raise BuildError(sorted(unknown))
    return specs, scripts


def _stage_release(profiles_dir: Path | str, dest: Path) -> tuple[Path, Path]:
    """Copy a flat release into dest/specs + dest/scripts. Returns both dirs."""
    specs, scripts = classify_release(profiles_dir)
    specs_dir = dest / "specs"
    scripts_dir = dest / "scripts"
    specs_dir.mkdir(parents=True)
    scripts_dir.mkdir(parents=True)
    for path in specs:
        shutil.copy2(path, specs_dir / path.name)
    for path in scripts:
        shutil.copy2(path, scripts_dir / path.name)
    return specs_dir, scripts_dir


def _profile_entries(specs_dir: Path, scripts_dir: Path) -> list[ProfileEntry]:
    # Pairing already validated; derive entries from the same authoritative source
    # (spec.profile.id + exec_template.script_name; stop is family-level).
    entries: list[ProfileEntry] = []
    for spec_path in sorted(specs_dir.glob("*.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        start = spec["exec_template"]["script_name"]
        family = start.split("_")[0]
        # The derived config is named for the container, exactly as the start
        # script is; a family that emits none simply has no such file.
        config = f"{start[: -len(_START_SUFFIX)]}{_LLMARGS_SUFFIX}"
        entries.append(
            ProfileEntry(
                profile_id=spec["profile"]["id"],
                spec=spec_path.name,
                start_script=start,
                stop_script=f"{family}_stop.sh",
                config=config if (scripts_dir / config).is_file() else None,
            )
        )
    return sorted(entries, key=lambda e: e.profile_id)


def _tar_deterministic(staging: Path, output: Path) -> None:
    # Sorted arcnames = stable member order across builds. .sh gets 0o755 as a
    # best-effort hint; the remote chmod (AP-4b) remains the mandatory mechanism.
    files = sorted(
        (p for p in staging.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(staging).as_posix(),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as tar:
        for path in files:
            arcname = path.relative_to(staging).as_posix()
            info = tar.gettarinfo(str(path), arcname=arcname)
            if arcname.endswith(".sh"):
                info.mode = 0o755
            with path.open("rb") as fh:
                tar.addfile(info, fh)


def default_profiles_output_path(client_id: str, profile_bundle_id: str) -> Path:
    """Profiles-bundle destination when --output is omitted. Content-addressed:
    the same profile set always lands on the same filename."""
    return _dist_dir() / f"profiles-{client_id}-{profile_bundle_id[:12]}.tar.gz"


def _copy_activation_tooling(staging: Path) -> None:
    """On-target activation tooling ships at the BUNDLE ROOT (it runs before any
    venv exists), alongside the parts — never inside one of them."""
    remote = _DA_ROOT / "deploy" / "remote"
    shutil.copy2(remote / "activate.sh", staging / "activate.sh")
    shutil.copy2(remote / "bundle_verify.py", staging / "bundle_verify.py")


def _build_profile_manifest(
    profiles_root: Path,
    source_release: Path | str,
    *,
    client_id: str,
    bundle_version: str,
    min_agent_version: str,
) -> ProfileManifest:
    """Manifest for a staged profiles/ tree.

    profile_bundle_id is taken over the FLAT generated release, not the staged
    specs/scripts split, so the builder reports the same id the generator
    already reported for that release. The split is packaging; the identity is
    of the artefacts.
    """
    specs_dir = profiles_root / "specs"
    scripts_dir = profiles_root / "scripts"
    errors = validate_pairing(specs_dir, scripts_dir)
    if errors:
        raise BuildError(errors)
    entries = _profile_entries(specs_dir, scripts_dir)
    allowed = {name for e in entries for name in (e.start_script, e.stop_script, e.config)}
    extra = sorted(p.name for p in scripts_dir.iterdir() if p.name not in allowed)
    if extra:
        raise BuildError([f"unreferenced release artefacts: {extra}"])
    return ProfileManifest(
        bundle_version=bundle_version,
        min_agent_version=min_agent_version,
        entries=entries,
        files=compute_hashes(profiles_root),
        profile_bundle_id=compute_profile_bundle_id(source_release),
        client_id=client_id,
    )


def build_profiles_bundle(
    profiles_dir: Path | str,
    client_id: str,
    output: Path | str | None = None,
    *,
    bundle_version: str | None = None,
    min_agent_version: str = DEFAULT_MIN_AGENT_VERSION,
    today: datetime.date | None = None,
) -> Path:
    """Build a profiles-only bundle from a generated release. Returns its path.

    Carries profiles/ + its manifest and the activation tooling — no agent
    payload, no agent version, no release_id. Raises BuildError if spec/script
    pairing is invalid or the release holds an unrecognised artefact.
    """
    if today is None:
        today = datetime.datetime.now(datetime.timezone.utc).date()
    bundle_version = bundle_version or _default_bundle_version(today)

    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        profiles_root = staging / "profiles"
        _stage_release(profiles_dir, profiles_root)
        _copy_activation_tooling(staging)

        # Hash BEFORE writing the manifest -> it is excluded from its own list.
        manifest = _build_profile_manifest(
            profiles_root, profiles_dir,
            client_id=client_id,
            bundle_version=bundle_version,
            min_agent_version=min_agent_version,
        )
        (profiles_root / PROFILE_MANIFEST_NAME).write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )

        output = (
            Path(output) if output is not None
            else default_profiles_output_path(client_id, manifest.profile_bundle_id)
        )
        _tar_deterministic(staging, output)
        return output


def build_bundle(
    target_type: str,
    output: Path | str | None = None,
    *,
    profiles_dir: Path | str,
    client_id: str,
    bundle_version: str | None = None,
    min_agent_version: str | None = None,
    agent_version: str = AGENT_VERSION,
    today: datetime.date | None = None,
    git_runner=None,
) -> dict:
    """Build a full bundle (agent + profiles) to `output` (tar.gz).

    `profiles_dir` is a generated release directory; the checked-in
    targets/<type>/{specs,scripts} are no longer a build input. `output`
    defaults to <data_dir>\\dist\\bundle-<release_id>.tar.gz (`_dist_dir()`,
    the state root). Raises BuildError if spec/script pairing is invalid
    (build refused).

    release_id names the AGENT alone (version + agent_payload_id prefix), so a
    profile-only change no longer mints a new agent release directory.
    """
    targets = _DA_ROOT / "targets" / target_type

    if today is None:
        today = datetime.datetime.now(datetime.timezone.utc).date()
    bundle_version = bundle_version or _default_bundle_version(today)
    # min_agent floor defaults to the paired agent: profiles are built+tested
    # against exactly this agent version.
    min_agent_version = min_agent_version or agent_version

    source = source_provenance(git_runner)
    if source is None:
        print("  [WARN] no git provenance recorded (not a checkout) - source block omitted")
    elif source.dirty:
        print(f"  [WARN] building from a DIRTY worktree ({source.branch}) - source.dirty=true")

    manifest = strict_safe_load((targets / "manifest.yaml").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        agent_dir = staging / "agent"
        profiles_root = staging / "profiles"
        agent_dir.mkdir()

        # agent/ = runtime payload only. platform/ now lives INSIDE app/ (deployed
        # launch makes agent-root sys.path[0], so any root sibling would become a
        # top-level package and shadow stdlib / break relative imports — F3).
        # tests, targets, deploy, and __pycache__ are excluded.
        ignore = shutil.ignore_patterns("__pycache__")
        shutil.copytree(_DA_ROOT / "app", agent_dir / "app", ignore=ignore)
        shutil.copy2(_DA_ROOT / "pyproject.toml", agent_dir / "pyproject.toml")
        shutil.copy2(_DA_ROOT / "uv.lock", agent_dir / "uv.lock")
        shutil.copy2(_DA_ROOT / ".python-version", agent_dir / ".python-version")

        _stage_release(profiles_dir, profiles_root)
        _copy_activation_tooling(staging)

        # Hash each part BEFORE writing its manifest -> the manifest file is
        # excluded from its own file list.
        agent_files = compute_hashes(agent_dir)
        agent_payload_id = compute_agent_payload_id(agent_files)
        release_id = make_release_id(agent_version, agent_payload_id)
        release = ReleaseManifest(
            release_id=release_id,
            agent=AgentInfo(
                version=agent_version,
                platform=manifest["platform"],
                target_type=manifest["target_type"],
            ),
            files=agent_files,
            source=source,
            agent_payload_id=agent_payload_id,
        )
        (agent_dir / RELEASE_MANIFEST_NAME).write_text(
            release.model_dump_json(indent=2), encoding="utf-8"
        )

        profile_manifest = _build_profile_manifest(
            profiles_root, profiles_dir,
            client_id=client_id,
            bundle_version=bundle_version,
            min_agent_version=min_agent_version,
        )
        (profiles_root / PROFILE_MANIFEST_NAME).write_text(
            profile_manifest.model_dump_json(indent=2), encoding="utf-8"
        )

        output = Path(output) if output is not None else default_output_path(release_id)
        _tar_deterministic(staging, output)

        return {
            "release_id": release_id,
            "agent_payload_id": agent_payload_id,
            "profile_bundle_id": profile_manifest.profile_bundle_id,
            "client_id": client_id,
            "bundle_path": str(output),
            "agent_version": agent_version,
            "bundle_version": bundle_version,
            "min_agent_version": min_agent_version,
            "source": source.model_dump() if source else None,
            "file_counts": {
                "agent": len(release.files),
                "profiles": len(profile_manifest.files),
            },
        }
