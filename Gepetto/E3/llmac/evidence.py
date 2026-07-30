"""Evidence bundle storage: external root, atomic finalization, CORRUPT scan (§3.5).

Storage semantics only — manifest content is built by manifest.py. The
finalization chain is ordered so that a crash at any point leaves a bundle a
scan can classify, never a bundle that looks finalized but is not.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from Gepetto.E3.llmac.identity import validate_id, validate_run_event_id

EVIDENCE_ROOT_ENV_KEY = "GEPETTO_LLMAC_EVIDENCE_ROOT"
EVIDENCE_ROOT_CONFIG_PATH = "paths.llmac_evidence_root"

STATE_WORKING = "working"
STATE_COMPLETED = "completed"
STATE_ABORTED = "aborted"

BUNDLE_STATES = (STATE_WORKING, STATE_COMPLETED, STATE_ABORTED)
RECLASSIFICATION_DIR = "reclassifications"
# Rule-replacement records (subject-identity cutover), distinct from run reinterpretation.
IDENTITY_MIGRATION_DIR = "identity_migrations"

# `indexes` is gone: nothing ever produced one, and the ledger answers what it was
# meant to index. Retired at the read cutover.
LAYOUT_DIRS = (
    STATE_WORKING,
    STATE_COMPLETED,
    STATE_ABORTED,
    "outbox",
    RECLASSIFICATION_DIR,
    IDENTITY_MIGRATION_DIR,
)

MANIFEST_NAME = "manifest.json"
HASH_INDEX_NAME = "hash_index.json"
RAW_DIR_NAME = "raw"
RECLASSIFICATION_INDEX_NAME = "hash_index.json"

RECLASSIFICATION_FIELDS = (
    "target_run_event_id",
    "superseding",
    "reason",
    "superseded_by_run_event_id",
    "recorded_at",
    "recorded_by",
)

# Staging must share a volume with its target for os.replace to be atomic, so
# every temp name is a sibling of the file it will become.
TEMP_SUFFIX = ".tmp"

SCAN_WORKING = "WORKING"
SCAN_COMPLETED = "COMPLETED"
SCAN_ABORTED = "ABORTED"
SCAN_CORRUPT = "CORRUPT"

FINALIZED_STATES = ("COMPLETED", "ABORTED")


class EvidenceRootError(RuntimeError):
    """Evidence root is unresolvable or unusable."""


class EvidenceImmutableError(RuntimeError):
    """Attempted write against a finalized bundle."""


def _resolve_from_config(config: dict | None) -> str | None:
    if not config:
        return None
    section = config.get("paths") or {}
    value = section.get("llmac_evidence_root")
    if isinstance(value, str) and value.strip():
        return value
    return None


def resolve_root(config: dict | None = None, env: dict | None = None) -> Path:
    """Config layer first, then the ENV key; absent means a startup error, never a default."""
    env = os.environ if env is None else env

    raw = _resolve_from_config(config)
    if raw is None:
        candidate = env.get(EVIDENCE_ROOT_ENV_KEY)
        raw = candidate if isinstance(candidate, str) and candidate.strip() else None

    if raw is None:
        raise EvidenceRootError(
            f"Evidence root is not configured. Set {EVIDENCE_ROOT_ENV_KEY} to an absolute "
            f"path (or {EVIDENCE_ROOT_CONFIG_PATH} in the config layer). "
            "The gate has no default location."
        )

    path = Path(raw)
    if not path.is_absolute():
        raise EvidenceRootError(
            f"{EVIDENCE_ROOT_ENV_KEY} must be an absolute path, got relative: {raw!r}"
        )

    normalized = Path(os.path.normpath(str(path)))
    if any(part == ".." for part in normalized.parts):
        raise EvidenceRootError(
            f"{EVIDENCE_ROOT_ENV_KEY} must not contain traversal segments: {raw!r}"
        )
    return normalized


def ensure_layout(root: Path) -> Path:
    """Idempotent: safe to call on every startup."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name in LAYOUT_DIRS:
        (root / name).mkdir(exist_ok=True)
    return root


def bundle_path(root: Path, state: str, subject_id: str, campaign_id: str, run_event_id: str) -> Path:
    """Every component is validated before it is joined — never build a path from raw input."""
    if state not in BUNDLE_STATES:
        raise ValueError(f"unknown bundle state: {state!r}")
    validate_id(subject_id)
    validate_id(campaign_id)
    validate_run_event_id(run_event_id)
    return Path(root) / state / subject_id / campaign_id / run_event_id


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    tmp = target.with_name(target.name + TEMP_SUFFIX)
    with open(tmp, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, target)


def _atomic_write_json(target: Path, payload: object) -> None:
    _atomic_write_bytes(
        target,
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8"),
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _guard_mutable(path: Path) -> None:
    """Completed bundles are immutable to the gate; aborted ones are terminal too."""
    for part in Path(path).parts:
        if part == STATE_COMPLETED:
            raise EvidenceImmutableError(f"completed bundles are never modified: {path}")
        if part == STATE_ABORTED:
            raise EvidenceImmutableError(f"aborted bundles are never modified: {path}")


def create_working_bundle(
    root: Path, subject_id: str, campaign_id: str, run_event_id: str, manifest: dict
) -> Path:
    """Step 1: the event dir is born with its manifest already present."""
    path = bundle_path(root, STATE_WORKING, subject_id, campaign_id, run_event_id)
    _guard_mutable(path)
    path.mkdir(parents=True, exist_ok=False)
    (path / RAW_DIR_NAME).mkdir()
    _atomic_write_json(path / MANIFEST_NAME, manifest)
    return path


def write_raw_artifact(bundle: Path, name: str, payload: bytes) -> Path:
    """Step 2: raw artifacts are written and closed before any index exists."""
    bundle = Path(bundle)
    _guard_mutable(bundle)
    if not name or name != Path(name).name or name.startswith("."):
        raise ValueError(f"raw artifact name must be a plain filename: {name!r}")
    target = bundle / RAW_DIR_NAME / name
    _atomic_write_bytes(target, payload)
    return target


def write_hash_index(bundle: Path) -> Path:
    """Step 3: written LAST, so its presence means the artifact set is closed."""
    bundle = Path(bundle)
    _guard_mutable(bundle)
    raw_dir = bundle / RAW_DIR_NAME
    entries = {}
    if raw_dir.is_dir():
        for item in sorted(raw_dir.iterdir()):
            if item.is_file() and not item.name.endswith(TEMP_SUFFIX):
                entries[f"{RAW_DIR_NAME}/{item.name}"] = _sha256_file(item)
    target = bundle / HASH_INDEX_NAME
    _atomic_write_json(target, {"algorithm": "sha256", "files": entries})
    return target


def update_manifest(bundle: Path, manifest: dict) -> Path:
    """Step 4: temp file in the target's own directory, then replace."""
    bundle = Path(bundle)
    _guard_mutable(bundle)
    target = bundle / MANIFEST_NAME
    _atomic_write_json(target, manifest)
    return target


class ReclassificationError(ValueError):
    """Reclassification record is malformed or contradicts an existing one."""


def reclassification_path(root: Path, run_event_id: str) -> Path:
    """A sibling of the bundle trees, never under one: _guard_mutable is path-based, so a
    record inside completed/ could not be written at all. Keyed by run_event_id because
    subject_id and campaign_id are derived values that a re-identification can move."""
    validate_run_event_id(run_event_id)
    return Path(root) / RECLASSIFICATION_DIR / f"{run_event_id}.json"


def write_reclassification(root: Path, record: dict) -> Path:
    """Supersede, never overwrite: the target bundle is not touched, and re-recording the
    same run replaces only its own record, which is hashed like any other artifact."""
    if not isinstance(record, dict):
        raise ReclassificationError(f"record must be a mapping, got {type(record).__name__}")
    missing = [name for name in RECLASSIFICATION_FIELDS if name not in record]
    if missing:
        raise ReclassificationError(
            f"reclassification missing required field(s): {', '.join(missing)}"
        )
    for name in ("subject_id", "campaign_id"):
        if name in record:
            raise ReclassificationError(
                f"reclassification must address the run by run_event_id alone; "
                f"{name} is derived from the live bundle and would go stale"
            )
    target = reclassification_path(root, record["target_run_event_id"])
    superseded_by = record["superseded_by_run_event_id"]
    if superseded_by is not None:
        validate_run_event_id(superseded_by)
        if superseded_by == record["target_run_event_id"]:
            raise ReclassificationError("a run cannot supersede itself")
    if not isinstance(record["superseding"], dict) or not record["superseding"]:
        raise ReclassificationError("superseding must be a non-empty mapping")
    if not str(record.get("reason") or "").strip():
        raise ReclassificationError("a reclassification requires a non-empty reason")

    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(target, record)
    write_reclassification_index(root)
    return target


def write_reclassification_index(root: Path) -> Path:
    """Same convention as a bundle's hash index — one hashing path in this module, not two."""
    directory = Path(root) / RECLASSIFICATION_DIR
    directory.mkdir(parents=True, exist_ok=True)
    entries = {
        item.name: _sha256_file(item)
        for item in sorted(directory.iterdir())
        if item.is_file() and item.name != RECLASSIFICATION_INDEX_NAME
        and not item.name.endswith(TEMP_SUFFIX)
    }
    target = directory / RECLASSIFICATION_INDEX_NAME
    _atomic_write_json(target, {"algorithm": "sha256", "files": entries})
    return target


def read_reclassification(root: Path, run_event_id: str) -> dict | None:
    path = reclassification_path(root, run_event_id)
    if not path.is_file():
        return None
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def effective_verdict(root: Path, bundle: Path, run_event_id: str) -> dict:
    """What the run means now: the reclassification if one exists, else what the bundle
    recorded. The raw verdict is always carried alongside, never replaced."""
    manifest = read_manifest(bundle)
    recorded = {
        "run_validity": manifest.get("run_validity") or manifest.get("run_state", ""),
        "invalid_reasons": list(manifest.get("invalid_reasons") or ()),
        "fc": (manifest.get("measured_metrics") or {}).get("fc_verdict"),
    }
    record = read_reclassification(root, run_event_id)
    if record is None:
        return {"superseded": False, "recorded": recorded, "effective": recorded}
    superseding = dict(record["superseding"])
    reason = superseding.pop("invalid_reason", None)
    effective = {
        "run_validity": superseding.pop("run_validity", recorded["run_validity"]),
        "invalid_reasons": [reason] if reason else recorded["invalid_reasons"],
        "fc": superseding.pop("fc", recorded["fc"]),
        **superseding,
    }
    return {
        "superseded": True,
        "recorded": recorded,
        "effective": effective,
        "superseded_by_run_event_id": record["superseded_by_run_event_id"],
        "reason": record["reason"],
    }


def _move_bundle(root: Path, bundle: Path, target_state: str) -> Path:
    bundle = Path(bundle)
    # Addressing comes from the path itself, re-validated, so a move can never
    # be redirected by manifest content.
    subject_id, campaign_id, run_event_id = bundle.parts[-3:]
    destination = bundle_path(root, target_state, subject_id, campaign_id, run_event_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise EvidenceImmutableError(f"destination bundle already exists: {destination}")
    os.replace(bundle, destination)
    return destination


def finalize_bundle(root: Path, bundle: Path) -> Path:
    """Step 5: same-volume move; the rename is the commit point."""
    _guard_mutable(bundle)
    return _move_bundle(root, bundle, STATE_COMPLETED)


def abort_bundle(root: Path, bundle: Path, manifest: dict) -> Path:
    """Manifest state is updated first so the moved bundle is already consistent."""
    _guard_mutable(bundle)
    update_manifest(bundle, manifest)
    return _move_bundle(root, bundle, STATE_ABORTED)


def read_manifest(bundle: Path) -> dict:
    with open(Path(bundle) / MANIFEST_NAME, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _classify(bundle: Path, state: str) -> str:
    manifest_path = bundle / MANIFEST_NAME
    index_path = bundle / HASH_INDEX_NAME

    if any(item.name.endswith(TEMP_SUFFIX) for item in bundle.rglob("*") if item.is_file()):
        return SCAN_CORRUPT
    if not manifest_path.is_file():
        return SCAN_CORRUPT

    try:
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError):
        return SCAN_CORRUPT

    if index_path.is_file():
        try:
            with open(index_path, "r", encoding="utf-8") as handle:
                index = json.load(handle)
        except (OSError, ValueError):
            return SCAN_CORRUPT
        for relative, expected in (index.get("files") or {}).items():
            candidate = bundle / relative
            if not candidate.is_file() or _sha256_file(candidate) != expected:
                return SCAN_CORRUPT
    elif state != STATE_WORKING or manifest.get("run_state") in FINALIZED_STATES:
        return SCAN_CORRUPT

    if state == STATE_WORKING:
        return SCAN_WORKING
    return SCAN_COMPLETED if state == STATE_COMPLETED else SCAN_ABORTED


def scan(root: Path) -> list[dict]:
    """Read-only classification. Labels bundles; never repairs, never deletes."""
    root = Path(root)
    findings: list[dict] = []
    for state in BUNDLE_STATES:
        state_dir = root / state
        if not state_dir.is_dir():
            continue
        for subject in sorted(p for p in state_dir.iterdir() if p.is_dir()):
            for campaign in sorted(p for p in subject.iterdir() if p.is_dir()):
                for bundle in sorted(p for p in campaign.iterdir() if p.is_dir()):
                    findings.append(
                        {
                            "path": str(bundle),
                            "state_dir": state,
                            "classification": _classify(bundle, state),
                        }
                    )
    return findings
