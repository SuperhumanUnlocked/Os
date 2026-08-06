"""
---
Header_Standard: "V1.4"
Title: "Device Agent Deploy Manifests"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.EC.DeviceAgents"
FilePath: "Gepetto/EC/device_agents/deploy/manifests.py"
Layer: "Infrastructure"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Deploy-side manifest models (ReleaseManifest, ProfileManifest) and pure
  validators: spec/start-script pairing, sha256 compute/verify over a root,
  and a min-agent-version gate. No side effects beyond reading given paths.
DocID: "da-deploy-manifests-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "pip:pydantic"
  - "pip:pyyaml"
  - "pip:packaging"
---
"""

import hashlib
from pathlib import Path

import yaml
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel

# Start scripts follow "<family>_..._start.sh"; the stop script is family-level
# ("<family>_stop.sh"), shared by every start of that runtime family.
_START_SUFFIX = "_start.sh"


class ManifestValidationError(Exception):
    """Structured error for malformed manifest input (e.g. non-SemVer version)."""
    pass


# === Models ===

class FileEntry(BaseModel):
    path: str
    sha256: str


class AgentInfo(BaseModel):
    version: str
    platform: str
    target_type: str


class SourceProvenance(BaseModel):
    """Where a bundle came from. Metadata only — never part of file hashing."""

    branch: str
    commit: str
    dirty: bool
    built_at: str


class ReleaseManifest(BaseModel):
    release_id: str
    agent: AgentInfo
    files: list[FileEntry]
    # Additive-optional: bundles built before AP-6 carry no source block and
    # must keep parsing. None also covers a build outside a git checkout.
    source: SourceProvenance | None = None


class ProfileEntry(BaseModel):
    profile_id: str
    spec: str
    start_script: str
    stop_script: str


class ProfileManifest(BaseModel):
    bundle_version: str
    min_agent_version: str
    entries: list[ProfileEntry]
    files: list[FileEntry]


# === Validators (pure: read only the given paths, no writes) ===

def validate_pairing(specs_dir, scripts_dir) -> list[str]:
    """Check spec/script pairing against the real files. Returns an error list
    (empty == valid); never raises on data problems.

    Mapping is authoritative from each spec's exec_template.script_name, NOT
    derived from the spec filename (the quantization suffix is dropped
    inconsistently across profiles, so filename derivation is unsound).
    """
    specs_dir = Path(specs_dir)
    scripts_dir = Path(scripts_dir)
    errors: list[str] = []

    referenced: dict[str, list[str]] = {}  # start_script -> [spec files]
    for spec_path in sorted(specs_dir.glob("*.yaml")):
        try:
            spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            errors.append(f"spec '{spec_path.name}' failed to parse: {e}")
            continue
        script_name = (spec or {}).get("exec_template", {}).get("script_name")
        if not script_name:
            errors.append(f"spec '{spec_path.name}' has no exec_template.script_name")
            continue
        referenced.setdefault(script_name, []).append(spec_path.name)
        if not (scripts_dir / script_name).exists():
            errors.append(
                f"spec '{spec_path.name}' references missing start script '{script_name}'"
            )

    for script_name, specs in referenced.items():
        if len(specs) > 1:
            errors.append(
                f"start script '{script_name}' is referenced by multiple specs: {', '.join(sorted(specs))}"
            )

    for start_path in sorted(scripts_dir.glob(f"*{_START_SUFFIX}")):
        if start_path.name not in referenced:
            errors.append(f"start script '{start_path.name}' is not referenced by any spec")

    families = {name[: -len(_START_SUFFIX)].split("_")[0] for name in referenced}
    for family in sorted(families):
        stop = f"{family}_stop.sh"
        if not (scripts_dir / stop).exists():
            errors.append(f"family '{family}' has start scripts but no stop script '{stop}'")

    return sorted(errors)


def compute_hashes(root) -> list[FileEntry]:
    """sha256 every file under root; paths are posix-relative to root, sorted."""
    root = Path(root)
    entries = [
        FileEntry(path=p.relative_to(root).as_posix(), sha256=_sha256(p))
        for p in root.rglob("*")
        if p.is_file()
    ]
    return sorted(entries, key=lambda e: e.path)


def verify_hashes(manifest, root) -> list[str]:
    """Verify each manifest.files entry against root. Returns an error list."""
    root = Path(root)
    errors: list[str] = []
    for entry in manifest.files:
        target = root / entry.path
        if not target.is_file():
            errors.append(f"missing file: {entry.path}")
            continue
        actual = _sha256(target)
        if actual != entry.sha256:
            errors.append(
                f"sha256 mismatch for {entry.path}: expected {entry.sha256}, got {actual}"
            )
    return errors


def check_min_agent_version(profile_manifest, agent_version: str) -> bool:
    """True iff agent_version >= profile_manifest.min_agent_version.

    Parsed via packaging.version so 1.10.0 > 1.9.0 (lexicographic compare gets
    this wrong). Non-SemVer input raises ManifestValidationError.
    """
    minimum = _parse_version(profile_manifest.min_agent_version)
    current = _parse_version(agent_version)
    return current >= minimum


# === Helpers ===

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_version(value: str) -> Version:
    try:
        return Version(value)
    except InvalidVersion as e:
        raise ManifestValidationError(f"invalid version string: {value!r}") from e
