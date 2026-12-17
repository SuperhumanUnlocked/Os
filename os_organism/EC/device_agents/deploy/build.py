"""Build device-agent bundles and provision separate local asset generations."""

import datetime
import hashlib
import json
import ntpath
import os
import re
import shutil
import stat
import tarfile
import tempfile
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, replace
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
    canonical_asset_manifest,
    compute_agent_payload_id,
    compute_hashes,
    compute_profile_bundle_id,
    content_id,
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


@dataclass(frozen=True)
class LocalAsset:
    manifest: bytes
    source: Path
    sources: dict[str, str]
    recipe: bytes | None
    directory: bool


@dataclass(frozen=True)
class VerifiedMount:
    mount_key: str
    kind: str
    manifest_sha256: str
    manifest: bytes
    path: Path


def _node(path, directory):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if (not check(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not directory and info.st_nlink != 1)):
        raise ValueError(f"unsafe asset node {path}")
    return info


def _identity(info):
    return info.st_dev, info.st_ino


def _local_path(path):
    if (not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\")
            or any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:])):
        raise ValueError(f"expected absolute local path {path}")


def _anchor(path, directory=True):
    _local_path(path)
    chain = [_identity(_node(p, True)) for p in reversed(path.parents)]
    chain.append(_identity(_node(path, directory)))
    if path.resolve(strict=True).parts != path.parts:
        raise ValueError(f"aliased asset root {path}")
    return chain


def _stamp(path):
    info = _node(path, False)
    return _identity(info), info.st_size, info.st_mtime_ns


def _snapshot(root, files):
    """Walk only declared directories. Include empty/unexpected directories in equality."""
    children = {}
    for name in files:
        path = Path(name)
        for parent in path.parents:
            children.setdefault(parent, set()).add(path.relative_to(parent).parts[0])
    snapshot = {}
    for directory in sorted(children, key=lambda p: len(p.parts)):
        here = root / directory
        snapshot[directory] = _identity(_node(here, True))
        if {p.name for p in here.iterdir()} != children[directory]:
            raise ValueError(f"asset membership mismatch at {here}")
    for name in files:
        snapshot[Path(name)] = _stamp(root / name)
    return snapshot


def _stream(path, member, stamp, output=None, *, installed=False):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    digest = hashlib.sha256()
    length = 0
    with os.fdopen(os.open(path, flags), "rb") as reader:
        info = os.fstat(reader.fileno())
        if (not stat.S_ISREG(info.st_mode) or (not installed and info.st_nlink != 1)
                or (_identity(info), info.st_size, info.st_mtime_ns) != stamp or info.st_size != member["length"]):
            raise ValueError(f"changed asset {path}")
        while chunk := reader.read(1024 * 1024):
            length += len(chunk)
            if length > member["length"]:
                raise ValueError(f"oversized asset {path}")
            if output is not None:
                output.write(chunk)
            digest.update(chunk)
    if length != member["length"] or "sha256:" + digest.hexdigest() != member["sha256"]:
        raise ValueError(f"asset bytes mismatch {path}")


def _verify_generation(root, files):
    _anchor(root)
    before = _snapshot(root, files)
    for name, member in files.items():
        _stream(root / name, member, before[Path(name)])
    if before != _snapshot(root, files):
        raise ValueError("generation changed during verification")
    return before


def _publish(stage, final):
    # POSIX rename can silently replace an empty directory. Fail closed on
    # platforms/filesystems without a no-replace directory operation.
    if os.name == "nt":
        stage.rename(final)
    else:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        if not hasattr(libc, "renameat2"):
            raise OSError("atomic no-replace publication unavailable")
        if libc.renameat2(-100, os.fsencode(stage), -100, os.fsencode(final), 1):
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), final)


@dataclass(frozen=True)
class _ProtectionBinding:
    # The canonical manifest commits to every byte, source pin and recipe.
    mount: VerifiedMount
    directory: bool
    root: str
    ancestry: tuple
    snapshot: dict


def _protection(path):
    """Deploy-only boundary. A provider must exclude mutation and rebinding
    through context exit and supply a live reader of independent evidence.
    No Device or cache authority is installed.
    """
    return nullcontext(None)


def _bind_path(path):
    return (isinstance(path, str) and re.fullmatch(r"/[A-Za-z0-9._+/-]+", path)
            and all(part not in ("", ".", "..") for part in path[1:].split("/")))


def _serve_locator(composition):
    invocation = composition["invocation"]
    locator = invocation["serve_locator"]
    if (type(composition["version"]) is not int or composition["version"] != 1
            or invocation.keys() != {"mode", "serve_locator", "revision_flag"}
            or invocation["mode"] not in ("image_entrypoint", "explicit_serve")
            or invocation["revision_flag"] != ("include" if locator is None else "omit")
            or (locator is not None and not _bind_path(locator))):
        raise ValueError("invalid composed invocation")
    return locator


def _serving_mount(composition, container, inputs):
    """Resolve the validated launch's container destination, never a key convention."""
    locator = _serve_locator(composition)
    assets = composition["assets"]
    mounts = container.get("mounts", {})
    kinds = {item["mount_key"]: item["kind"] for item in assets}
    if (not kinds or len({key.lower() for key in kinds}) != len(assets)
            or kinds.keys() != inputs.keys() or kinds.keys() != mounts.keys()):
        raise ValueError("expected exact composition mount set")

    targets = {}
    for key, binding in mounts.items():
        parts = binding.split(":")
        if len(parts) != 3 or parts[2] != "ro" or not all(_bind_path(p) for p in parts[:2]):
            raise ValueError("invalid read-only mount")
        target = parts[1]
        if any(target == old or target.startswith(old + "/") or old.startswith(target + "/")
               for old in targets):
            raise ValueError("ambiguous mount destinations")
        targets[target] = key

    views = [key for key, kind in kinds.items() if kind == "model_view"]
    if locator is not None:
        if views != [targets.get(locator)]:
            raise ValueError("model view must match serve locator")
        return views[0]

    # The upstream launch must explicitly select its cache. Never infer a
    # default from an image or accept a competing/inherited cache redirect.
    env = container.get("env", {})
    redirects = {"HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE",
                 "PYTORCH_TRANSFORMERS_CACHE", "PYTORCH_PRETRAINED_BERT_CACHE"}
    key = targets.get(env.get("HF_HOME"))
    if (views or kinds.get(key) != "cache" or redirects.intersection(env)
            or (redirects | {"HF_HOME"}).intersection(container.get("env_names", []))):
        raise ValueError("upstream invocation requires an unambiguous HF_HOME cache mount")
    return key


def _expected(item, local, upstream, serving):
    key = item["mount_key"]
    value = json.loads(local.manifest.decode("utf-8"))
    digest, canonical = canonical_asset_manifest(value)
    kind = value["kind"]
    if (canonical.encode() != local.manifest or item != {
            "mount_key": value["mount_key"], "kind": kind, "manifest_sha256": digest}):
        raise ValueError(f"manifest binding mismatch for {key}")
    recipe = local.recipe
    if (local.sources != value["sources"]
            or (key == serving and upstream not in value["sources"].items())
            or (upstream[0] in value["sources"] and value["sources"][upstream[0]] != upstream[1])
            or (recipe is not None and not recipe)
            or ("sha256:" + hashlib.sha256(recipe).hexdigest() if recipe else None)
            != value["recipe_sha256"]):
        raise ValueError(f"missing or inconsistent source evidence for {key}")

    members = {m["path"]: m for m in value["members"]}
    _local_path(local.source)
    if type(local.directory) is not bool or (not local.directory and (
            kind not in ("overlay", "config") or set(members) != {local.source.name})):
        raise ValueError("single file must match its sole declared member")
    return VerifiedMount(key, kind, digest, canonical.encode(), local.source), local.directory, members


@dataclass(frozen=True)
class InstalledEvidence:
    """Trusted caller's coverage of one approved component at one location."""
    mount: VerifiedMount
    directory: bool
    roots: tuple[Path, ...]
    covered: frozenset[str]


@dataclass(frozen=True)
class InstalledLaunch:
    evidence: tuple[InstalledEvidence, ...]
    settings: bytes
    launch_id: str


def _settings(upstream, image, configuration, composition, container):
    if (not isinstance(upstream, tuple) or len(upstream) != 2
            or not all(isinstance(v, str) and v for v in upstream)
            or not isinstance(image, str) or not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", image)
            or container.get("image", image) != image
            or not isinstance(configuration, bytes) or not configuration):
        raise ValueError("missing installed launch binding")
    header = json.dumps([upstream, image, composition, container], sort_keys=True,
                        allow_nan=False, separators=(",", ":")).encode()
    return header + b"\0" + configuration


def _installed_target(path, roots, directory):
    try:
        target = path.resolve(strict=True)
        _local_path(target)
        info = target.stat()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"unavailable installed asset {path}") from exc
    if (not any(target.is_relative_to(root) for root in roots)
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)):
        raise ValueError(f"invalid installed target {path}")
    return target, info


def _installed_root(mount, directory, roots, container):
    # Represent local drive paths as /D/... for portable local binding checks.
    path = mount.path
    host = path.as_posix()
    if path.drive:
        host = "/" + path.drive.rstrip(":") + host[len(path.drive):]
    if (container["mounts"][mount.mount_key].split(":")[0] != host
            or not any(path.is_relative_to(root) for root in roots)):
        raise ValueError("installed mount source mismatch")
    _installed_target(path, roots, directory)


def intake_installed_assets(composition, inputs, *, container, upstream, image, configuration,
                            approved_roots, trusted=None):
    """Explicit local reuse. Pins, recipe and manifest expectations must be
    independently approved. Pass only still-valid trusted coverage, omitting
    affected members on declared change. No publication or fallback.
    """
    settings = _settings(upstream, image, configuration, composition, container)
    serving = _serving_mount(composition, container, inputs)
    if approved_roots.keys() != inputs.keys():
        raise ValueError("expected approved roots for every mount")
    expected = [_expected(item, inputs[item["mount_key"]], upstream, serving)
                for item in composition["assets"]]
    result = []
    for mount, directory, members in expected:
        key = mount.mount_key
        roots = tuple(approved_roots[key])
        for root in roots:
            _anchor(root)
        _installed_root(mount, directory, roots, container)
        prior = trusted.get(key) if trusted else None
        covered = frozenset()
        if (isinstance(prior, InstalledEvidence) and prior.mount == mount
                and prior.directory is directory and prior.roots == roots
                and isinstance(prior.covered, frozenset) and prior.covered <= members.keys()):
            covered = prior.covered
        for name, member in members.items():
            if name in covered:
                continue
            path = mount.path / name if directory else mount.path
            target, info = _installed_target(path, roots, False)
            stamp = _identity(info), info.st_size, info.st_mtime_ns
            _stream(target, member, stamp, installed=True)
        result.append(InstalledEvidence(mount, directory, roots, frozenset(members)))
    return InstalledLaunch(tuple(result), settings, content_id([("launch", settings)]))


def check_installed_start(approved: InstalledLaunch, *, upstream, image, configuration,
                          composition, container):
    """Compare to the independently qualified launch. Only probe mount roots."""
    if approved.settings != _settings(upstream, image, configuration, composition, container):
        raise ValueError("installed launch requires requalification")
    mounts = {entry.mount.mount_key: entry for entry in approved.evidence}
    _serving_mount(composition, container, mounts)
    if len(mounts) != len(approved.evidence):
        raise ValueError("duplicate installed binding")
    for item in composition["assets"]:
        entry = mounts[item["mount_key"]]
        mount = entry.mount
        if (mount.kind != item["kind"] or mount.manifest_sha256 != item["manifest_sha256"]):
            raise ValueError("conflicting installed binding")
        _installed_root(mount, entry.directory, entry.roots, container)
    return tuple(entry.mount for entry in approved.evidence)


def _materialize(store, final, mount, files, members, directory, source_state, check_source):
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=store))
    owner = _anchor(stage)
    try:
        with (stage / "manifest.json").open("xb") as writer:
            writer.write(mount.manifest)
        for relative, member in members.items():
            path = mount.path / relative if directory else mount.path
            target = stage / "payload" / relative if directory else stage / "payload"
            stamp = source_state[Path(relative)] if directory else source_state
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as writer:
                _stream(path, member, stamp, writer)
        verified = _verify_generation(stage, files)
        check_source()
        if _anchor(stage) != owner:
            raise ValueError("asset staging path changed")
        try:
            _publish(stage, final)
        except FileExistsError:
            return _verify_generation(final, files)
        stage = None
        return verified
    finally:
        if stage is not None and os.path.lexists(stage) and _anchor(stage) == owner:
            shutil.rmtree(stage)


def _state(root, directory, files):
    return _snapshot(root, files) if directory else _stamp(root)


def _guard(checks, mount, directory, root, files, tree, before, evidence):
    ancestry = tuple(_anchor(root, tree))
    binding = _ProtectionBinding(mount, directory, str(root), ancestry, before)

    def check():
        if (tuple(_anchor(root, tree)) != ancestry or _state(root, tree, files) != before):
            raise ValueError(f"changed asset binding {root}")
        if evidence is not None and binding != evidence():
            raise ValueError(f"stale or mismatched protection for {root}")

    check()
    checks.append(check)


def _acquire(mount, directory, members, store, roots, leases, checks):
    shape = "directory" if directory else "file"
    final = store / content_id([(shape, mount.manifest_sha256.encode())])
    stored = replace(mount, path=final / "payload")
    files = {f"payload/{name}" if directory else "payload": member for name, member in members.items()}
    files["manifest.json"] = {"length": len(mount.manifest), "sha256": mount.manifest_sha256}

    if os.path.lexists(final):
        _anchor(final)
        evidence = leases.enter_context(_protection(stored.path))
        before = _verify_generation(final, files) if evidence is None else _snapshot(final, files)
        _guard(checks, stored, directory, final, files, True, before, evidence)
        return stored

    source = mount.path
    chain = _anchor(source, directory)
    if any(other[-1] in chain or chain[-1] in other for other in roots):
        raise ValueError("asset source overlaps store or release layout")
    evidence = leases.enter_context(_protection(source))
    if _anchor(source, directory) != chain:
        raise ValueError("source changed during protection acquisition")
    before = _state(source, directory, members)
    if evidence is not None:
        _guard(checks, mount, directory, source, members, directory, before, evidence)
        return mount

    # A private copy only needs the original through publication.
    def check_source():
        if _anchor(source, directory) != chain or _state(source, directory, members) != before:
            raise ValueError(f"asset source changed {source}")

    verified = _materialize(store, final, mount, files, members, directory, before, check_source)
    _guard(checks, stored, directory, final, files, True, verified, None)
    return stored


@contextmanager
def provision_local_assets(composition: dict, inputs: dict[str, LocalAsset], *, container: dict,
                           upstream: tuple[str, str], store: Path,
                           agent_root: Path, profiles_root: Path):
    """Yield only a complete set. Protected references expire at context exit.

    The store and ancestors are publisher-controlled. Independent immutable
    objects may survive a failed set, but no directory constitutes admission.
    """
    paths = store, agent_root, profiles_root
    roots = [_anchor(path) for path in paths]
    if any(roots[0][-1] in other or other[-1] in roots[0] for other in roots[1:]):
        raise ValueError("asset store overlaps release layout")

    if not isinstance(upstream, tuple) or len(upstream) != 2 or not all(isinstance(v, str) for v in upstream):
        raise ValueError("expected independent model ID and revision")
    serving = _serving_mount(composition, container, inputs)
    expected = [_expected(item, inputs[item["mount_key"]], upstream, serving)
                for item in composition["assets"]]
    with ExitStack() as leases:
        checks = []
        mounts = tuple(_acquire(*spec, store, roots, leases, checks) for spec in expected)

        def validate():
            if [_anchor(path) for path in paths] != roots:
                raise ValueError("asset layout changed")
            for check in checks:
                check()

        validate()
        try:
            yield mounts
        finally:
            validate()


def build_trial_bundle(source: Path, *, expected_launch: str) -> bytes:
    """Package one flat candidate. The independent pin is content_id of approved
    exact (filename, bytes) pairs, never a digest inferred from this directory.
    """
    anchor = _anchor(source)
    names = [p.name for p in source.iterdir()]
    if not names or len(names) > 128 or len(set(n.lower() for n in names)) != len(names):
        raise ValueError("ambiguous Trial members")
    for name in names:
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or ntpath.isreserved(name)
                or name.endswith(".")):
            raise ValueError("unsafe Trial member")
    before = _snapshot(source, names)
    files = {}
    remaining = 4 * 1024 * 1024
    for name in names:
        path = source / name
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags | getattr(os, "O_NONBLOCK", 0)), "rb") as stream:
            info = os.fstat(stream.fileno())
            if _identity(info) != before[Path(name)][0] or info.st_size > remaining:
                raise ValueError("changed or oversized Trial member")
            raw = stream.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0 or not raw.strip() or b"\0" in raw:
            raise ValueError("invalid Trial payload")
        files[name] = raw.decode("utf-8")
    if (_anchor(source) != anchor or _snapshot(source, names) != before
            or content_id((n, text.encode()) for n, text in files.items()) != expected_launch):
        raise ValueError("Trial launch identity mismatch")

    specs = [n for n in names if n.endswith(".yaml") and not n.endswith(_LLMARGS_SUFFIX)]
    if len(specs) != 1:
        raise ValueError("expected one Trial Spec")
    spec = strict_safe_load(files[specs[0]])
    profile, meta = spec["profile"], spec["metadata"]
    family = {"vllm": "vllm", "tensorrt": "trt"}[profile["runtime"]]
    qualified = spec["qualified"]
    container = qualified["container_name"]
    last = "kv_cache_dtype" if family == "vllm" else "batch_size"
    if (not {"max_context", "dtype", "quantization", "parser", last} <= qualified.keys()
            or type(qualified["max_context"]) is not int or qualified["max_context"] < 1
            or set(spec["defaults"]) != {"kv_cache_budget"} or spec["overridables"] != ["kv_cache_budget"]
            or set(spec["exec_template"]) != {"script_name", "argv"}
            or spec["exec_template"]["argv"] != ["{kv_cache_budget}", "{max_context}", "{" + last + "}"]):
        raise ValueError("incomplete Trial launch")
    entry = ProfileEntry(profile_id=profile["id"], spec=specs[0],
                         start_script=spec["exec_template"]["script_name"],
                         stop_script=family + "_stop.sh",
                         config=container + _LLMARGS_SUFFIX if family == "trt" else None)
    if (not entry.profile_id.strip() or entry.start_script != container + _START_SUFFIX
            or not re.fullmatch(r"[^@\s]+@sha256:[a-f0-9]{64}", profile["image"])
            or not re.fullmatch("[a-f0-9]{64}", meta["profile_revision"])):
        raise ValueError("incomplete Trial identity")
    required = {entry.spec, entry.start_script, entry.stop_script}
    if entry.config:
        required.add(entry.config)
        if not isinstance(strict_safe_load(files[entry.config]), dict):
            raise ValueError("invalid Trial config")
    if "composition" in meta:
        composition = meta["composition"]
        if (family != "vllm"
                or composition.keys() != {"version", "invocation", "assets", "resource_policy"}
                or meta.get("activation") != "refused_pending_device_admission"
                or "COMPOSED_LAUNCH_NOT_ADMITTED" not in files[entry.start_script]):
            raise ValueError("invalid Trial preview")
        locator = _serve_locator(composition)
        policy = composition["resource_policy"]
        if (policy.keys() != {"version", "memory"} or type(policy["version"]) is not int
                or policy["version"] != 1 or not composition["assets"]):
            raise ValueError("incomplete Trial composition")
        required.add("COMPOSITION_PREVIEW.txt")
        seen = set()
        for asset in composition["assets"]:
            name = f'asset-{asset["manifest_sha256"][7:]}.json'
            value = json.loads(files[name])
            digest, canonical = canonical_asset_manifest(value)
            key = value["mount_key"]
            if (canonical != files[name] or key.lower() in seen or asset != {
                    "mount_key": key, "kind": value["kind"], "manifest_sha256": digest}):
                raise ValueError("Trial asset mismatch")
            seen.add(key.lower())
            required.add(name)
        if sum(a["kind"] == "model_view" for a in composition["assets"]) != int(locator is not None):
            raise ValueError("Trial model view does not match locator")
    if set(files) != required or not all(files[n].startswith("#!") for n in (entry.start_script, entry.stop_script)):
        raise ValueError("invalid Trial membership")
    return json.dumps({
        "entry": entry.model_dump(), "files": files, "expected_launch": expected_launch,
        "image": profile["image"], "revision": meta["profile_revision"], "floor": AGENT_VERSION,
    }, sort_keys=True, separators=(",", ":")).encode()
