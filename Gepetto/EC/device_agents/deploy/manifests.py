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
  Deploy-side manifest models (ReleaseManifest, ProfileManifest), the split
  release identities (profile_bundle_id / agent_payload_id / release_id), and
  pure validators: spec/start-script pairing, sha256 compute/verify over a
  root, and a min-agent-version gate. No side effects beyond reading paths.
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


DEFAULT_MIN_AGENT_VERSION = "1.0.8"

# How much of agent_payload_id goes into the human-facing release_id. The full
# digest always travels in the manifest; this prefix exists only so a directory
# name stays readable. Never compare on the prefix.
RELEASE_ID_DIGEST_CHARS = 12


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
    # Full digest of the agent payload (BL-050 AP-4). release_id carries only
    # its first RELEASE_ID_DIGEST_CHARS, so the manifest is the only place the
    # comparable value exists. Additive-optional for the same reason as
    # `source`: a manifest already installed on a device predates this field
    # and must keep parsing.
    agent_payload_id: str | None = None


class ProfileEntry(BaseModel):
    profile_id: str
    spec: str
    start_script: str
    stop_script: str
    # TensorRT profiles carry a derived LlmArgs config alongside the start
    # script; vLLM profiles carry none, so this stays optional rather than
    # forcing an empty string onto the families that have no such file.
    config: str | None = None


class ProfileManifest(BaseModel):
    # Metadata, not identity: a rebuild on a later day moves bundle_version
    # while identical content leaves profile_bundle_id where it was.
    bundle_version: str
    min_agent_version: str = DEFAULT_MIN_AGENT_VERSION
    entries: list[ProfileEntry]
    files: list[FileEntry]
    # Identity of exactly this profile set (BL-050 AP-4). Additive-optional so
    # a profile manifest already on a device keeps parsing; every manifest this
    # module's builders emit carries both.
    profile_bundle_id: str | None = None
    client_id: str | None = None


# === Release identity (BL-050 AP-4) ===
#
# Two independent identities, so a profile change and an agent change move
# different values:
#
#   profile_bundle_id  content of the generated profile release (paths + bytes)
#   agent_payload_id   content of the agent part (paths + their sha256 entries)
#
# Both are FULL sha256 hex. release_id embeds only a prefix of agent_payload_id
# and exists to name a directory; identity comparisons use the full digest from
# the manifest, never the prefix and never release_id.
#
# Framing: each element contributes its length as an 8-byte big-endian prefix
# before its bytes. Without that, ("ab", "c") and ("a", "bc") would hash alike,
# and a path/content boundary would be forgeable by renaming a file.


def _frame(hasher, path: str, payload: bytes) -> None:
    encoded = path.encode("utf-8")
    hasher.update(len(encoded).to_bytes(8, "big"))
    hasher.update(encoded)
    hasher.update(len(payload).to_bytes(8, "big"))
    hasher.update(payload)


def content_id(entries) -> str:
    """Full sha256 over (path, payload) pairs, order-independent by sorting.

    ``entries`` is any iterable of ``(relative_posix_path, bytes)``. An empty
    iterable yields the sha256 of empty input -- a real, comparable digest, so
    an empty release has an identity rather than a null.
    """
    hasher = hashlib.sha256()
    for path, payload in sorted(entries, key=lambda item: item[0]):
        _frame(hasher, path, payload)
    return hasher.hexdigest()


def compute_profile_bundle_id(root) -> str:
    """Identity of a generated profile release: every file under ``root``, by
    relative posix path and exact bytes.

    Reads bytes rather than reusing compute_hashes so the digest cannot be
    spoofed by a manifest that lists the wrong hash for a file.
    """
    root = Path(root)
    return content_id(
        (path.relative_to(root).as_posix(), path.read_bytes())
        for path in root.rglob("*")
        if path.is_file()
    )


def compute_agent_payload_id(files) -> str:
    """Identity of an agent part, over its already-hashed manifest entries.

    Takes ``list[FileEntry]`` rather than a directory: the entries are the
    authoritative record of what the part contains, and they are computed once
    at build time over exactly the files that ship.
    """
    return content_id((entry.path, entry.sha256.encode("ascii")) for entry in files)


def make_release_id(agent_version: str, agent_payload_id: str) -> str:
    """Directory / display name for an agent release. Carries the agent version
    and a short digest prefix -- and, deliberately, nothing about profiles."""
    return f"agent-{agent_version}-{agent_payload_id[:RELEASE_ID_DIGEST_CHARS]}"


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
