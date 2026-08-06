"""
---
Header_Standard: "V1.4"
Title: "Device Agent Bundle Builder"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/build.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Assembles a versioned device-agent bundle: pairing-gated staging tree
  (agent/ runtime payload + profiles/), release + profile manifests with
  sha256 file lists, and a deterministic tar.gz. Pure build, no remote I/O.
DocID: "da-build-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pyyaml"
---
"""

import datetime
import shutil
import tarfile
import tempfile
from pathlib import Path

import yaml

from Gepetto.EC.devtools.dep_surface import GitError, make_git_runner

from ..app import __version__ as AGENT_VERSION
from .manifests import (
    AgentInfo,
    ProfileEntry,
    ProfileManifest,
    ReleaseManifest,
    SourceProvenance,
    compute_hashes,
    validate_pairing,
)

# device_agents package root (deploy/ -> device_agents)
_DA_ROOT = Path(__file__).resolve().parents[1]
# device_agents -> EC -> Gepetto; var/ is gitignored, so a build never dirties
# the worktree.
_DIST_DIR = _DA_ROOT.parents[1] / "var" / "dist"
_REPO_ROOT = _DA_ROOT.parents[2]

RELEASE_MANIFEST_NAME = "release-manifest.json"
PROFILE_MANIFEST_NAME = "profile-manifest.json"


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
    return _DIST_DIR / f"bundle-{release_id}.tar.gz"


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


def _profile_entries(specs_dir: Path, scripts_dir: Path) -> list[ProfileEntry]:
    # Pairing already validated; derive entries from the same authoritative source
    # (spec.profile.id + exec_template.script_name; stop is family-level).
    entries: list[ProfileEntry] = []
    for spec_path in sorted(specs_dir.glob("*.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        start = spec["exec_template"]["script_name"]
        family = start.split("_")[0]
        entries.append(
            ProfileEntry(
                profile_id=spec["profile"]["id"],
                spec=spec_path.name,
                start_script=start,
                stop_script=f"{family}_stop.sh",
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


def build_bundle(
    target_type: str,
    output: Path | str | None = None,
    *,
    bundle_version: str | None = None,
    min_agent_version: str | None = None,
    agent_version: str = AGENT_VERSION,
    today: datetime.date | None = None,
    git_runner=None,
) -> dict:
    """Build a versioned bundle to `output` (tar.gz). Returns a summary dict.

    `output` defaults to Gepetto/var/dist/bundle-<release_id>.tar.gz. Raises
    BuildError if spec/script pairing is invalid (build refused).
    """
    targets = _DA_ROOT / "targets" / target_type
    specs_dir = targets / "specs"
    scripts_dir = targets / "scripts"

    # Gate: never build an inconsistent bundle.
    errors = validate_pairing(specs_dir, scripts_dir)
    if errors:
        raise BuildError(errors)

    if today is None:
        today = datetime.datetime.now(datetime.timezone.utc).date()
    bundle_version = bundle_version or _default_bundle_version(today)
    # min_agent floor defaults to the paired agent: profiles are built+tested
    # against exactly this agent version.
    min_agent_version = min_agent_version or agent_version
    release_id = f"agent-{agent_version}_profiles-{bundle_version}"
    output = Path(output) if output is not None else default_output_path(release_id)

    source = source_provenance(git_runner)
    if source is None:
        print("  [WARN] no git provenance recorded (not a checkout) - source block omitted")
    elif source.dirty:
        print(f"  [WARN] building from a DIRTY worktree ({source.branch}) - source.dirty=true")

    manifest = yaml.safe_load((targets / "manifest.yaml").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp)
        agent_dir = staging / "agent"
        profiles_dir = staging / "profiles"
        agent_dir.mkdir()
        profiles_dir.mkdir()

        # agent/ = runtime payload only. platform/ now lives INSIDE app/ (deployed
        # launch makes agent-root sys.path[0], so any root sibling would become a
        # top-level package and shadow stdlib / break relative imports — F3).
        # tests, targets, deploy, and __pycache__ are excluded.
        ignore = shutil.ignore_patterns("__pycache__")
        shutil.copytree(_DA_ROOT / "app", agent_dir / "app", ignore=ignore)
        shutil.copy2(_DA_ROOT / "pyproject.toml", agent_dir / "pyproject.toml")
        shutil.copy2(_DA_ROOT / "uv.lock", agent_dir / "uv.lock")
        shutil.copy2(_DA_ROOT / ".python-version", agent_dir / ".python-version")

        shutil.copytree(scripts_dir, profiles_dir / "scripts")
        shutil.copytree(specs_dir, profiles_dir / "specs")

        # On-target activation tooling ships at the BUNDLE ROOT (run before any
        # venv exists), alongside agent/ and profiles/ — not inside either part.
        remote = _DA_ROOT / "deploy" / "remote"
        shutil.copy2(remote / "activate.sh", staging / "activate.sh")
        shutil.copy2(remote / "bundle_verify.py", staging / "bundle_verify.py")

        # Hash each part BEFORE writing its manifest -> the manifest file is
        # excluded from its own file list.
        release = ReleaseManifest(
            release_id=release_id,
            agent=AgentInfo(
                version=agent_version,
                platform=manifest["platform"],
                target_type=manifest["target_type"],
            ),
            files=compute_hashes(agent_dir),
            source=source,
        )
        (agent_dir / RELEASE_MANIFEST_NAME).write_text(
            release.model_dump_json(indent=2), encoding="utf-8"
        )

        profile_manifest = ProfileManifest(
            bundle_version=bundle_version,
            min_agent_version=min_agent_version,
            entries=_profile_entries(specs_dir, scripts_dir),
            files=compute_hashes(profiles_dir),
        )
        (profiles_dir / PROFILE_MANIFEST_NAME).write_text(
            profile_manifest.model_dump_json(indent=2), encoding="utf-8"
        )

        _tar_deterministic(staging, output)

        return {
            "release_id": release_id,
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
