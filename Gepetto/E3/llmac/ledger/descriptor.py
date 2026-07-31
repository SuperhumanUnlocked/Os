# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Device Descriptor and Observation Chain"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/descriptor.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The five-step platform chain: read-only capture commands, the normalized observation
#   schema and its digest, the operator-authored descriptor schema, a draft derivation that
#   never authorizes, and the pre-launch gate check that compares the two axis by axis.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-descriptor-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Measurement must not authorize itself, and every seam here exists to keep that true.

Capture reads the device and writes files. Normalization turns those bytes into one
schema-versioned observation whose digest is reproducible from the readings alone -- no
timestamps, no host paths, no command output that varies between two identical machines.
Derivation proposes a descriptor and stops: what it emits is a DRAFT, and nothing in this
module can turn a draft into an authorization. Only an operator, through the catalog's own
authoring path, does that.

The gate check is therefore a comparison between two things that came from different places.
It refuses on any axis that disagrees, on any axis the descriptor names and the observation
lacks, and on an observation whose digest is not the one the descriptor was bound to. A gate
that passed on a partial match would be worse than no gate.

The capture commands are read-only by construction and listed in one place, so what the device
was asked is auditable without reading the shell that ran it.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import catalog
from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

OBSERVATION_SCHEMA_VERSION = 1
DESCRIPTOR_SCHEMA_VERSION = 1

OBSERVATION_ARTIFACT_KIND = "DEVICE_OBSERVATION"
IMPORTER_AUTHORITY = "importer:llmac-observe@1"

CAPTURE_CHANNEL_SSH = "ssh-batch"

# The axes a platform is judged on. A descriptor may name any subset; it may never
# name a field the observation does not supply, so both schemas draw from this list.
PLATFORM_AXES = (
    "os_name",
    "os_version",
    "kernel_release",
    "platform_mode",
    "gpu_driver_version",
    "host_cuda_version",
    "firmware_version",
    "product_name",
    "container_runtime",
    "container_runtime_version",
)

# Recording metadata: real, retained, and deliberately outside the digest -- two captures
# of one unchanged machine must produce one observation_digest.
OBSERVATION_METADATA_FIELDS = ("device_id", "captured_at", "capture_channel")

OBSERVATION_FIELDS = ("observation_schema_version",) + OBSERVATION_METADATA_FIELDS + ("readings",)

DESCRIPTOR_FIELDS = (
    "descriptor_schema_version",
    "device_descriptor_id",
    "entry_version",
    "device_id",
    "expected",
)

PLATFORM_MODE_NATIVE = "native"
PLATFORM_MODE_WSL2 = "wsl2"
PLATFORM_MODES = (PLATFORM_MODE_NATIVE, PLATFORM_MODE_WSL2)

# Every command reads. None starts, stops, writes or configures anything, and none
# touches a model or a runtime container.
CAPTURE_COMMANDS = (
    ("os_release", "cat /etc/os-release"),
    ("kernel", "uname -sr"),
    ("proc_version", "cat /proc/version"),
    ("wsl_marker", "[ -e /run/WSL ] && echo present || echo absent"),
    ("gpu_driver", "nvidia-smi --query-gpu=driver_version --format=csv,noheader"),
    ("nvidia_smi_version", "nvidia-smi --version"),
    ("firmware", "cat /sys/class/dmi/id/bios_version"),
    ("product_name", "cat /sys/class/dmi/id/product_name"),
    ("container_runtime", "docker version --format {{.Server.Version}}"),
)

RAW_CAPTURE_DIR_NAME = "_device-observation"

_ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]*\Z")


class DescriptorError(RuntimeError):
    """An observation or descriptor was refused."""


# ==========================================================================
# Normalization
# ==========================================================================


def _first_line(text: str) -> str:
    return (text or "").strip().splitlines()[0].strip() if (text or "").strip() else ""


def _os_release(raw: str) -> tuple[str, str]:
    fields = {}
    for line in (raw or "").splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip('"')
    return fields.get("NAME", ""), fields.get("VERSION_ID", "")


def _kernel_release(raw: str) -> str:
    """`uname -sr` is '<sysname> <release>'; the release is the axis."""
    parts = _first_line(raw).split()
    return parts[-1] if parts else ""


def _platform_mode(proc_version: str, wsl_marker: str) -> str:
    haystack = f"{proc_version} {wsl_marker}".lower()
    if "microsoft" in haystack or "wsl" in haystack or "present" in _first_line(wsl_marker).lower():
        return PLATFORM_MODE_WSL2
    return PLATFORM_MODE_NATIVE


def _cuda_version(raw: str) -> str:
    for line in (raw or "").splitlines():
        if line.strip().upper().startswith("CUDA VERSION"):
            return line.partition(":")[2].strip()
    return ""


def normalize_readings(raw: dict) -> dict:
    """Raw command outputs to the ten platform axes. Deterministic in the outputs alone."""
    if not isinstance(raw, dict):
        raise DescriptorError(f"raw capture must be a mapping, got {type(raw).__name__}")
    os_name, os_version = _os_release(raw.get("os_release", ""))
    readings = {
        "os_name": os_name,
        "os_version": os_version,
        "kernel_release": _kernel_release(raw.get("kernel", "")),
        "platform_mode": _platform_mode(
            raw.get("proc_version", ""), raw.get("wsl_marker", "")
        ),
        "gpu_driver_version": _first_line(raw.get("gpu_driver", "")),
        "host_cuda_version": _cuda_version(raw.get("nvidia_smi_version", "")),
        "firmware_version": _first_line(raw.get("firmware", "")),
        "product_name": _first_line(raw.get("product_name", "")),
        "container_runtime": "docker",
        "container_runtime_version": _first_line(raw.get("container_runtime", "")),
    }
    missing = [axis for axis in PLATFORM_AXES if not readings.get(axis)]
    if missing:
        raise DescriptorError(
            f"the capture supplied no value for {', '.join(missing)}; a partial observation "
            f"is not normalized into a whole one"
        )
    return {axis: readings[axis] for axis in PLATFORM_AXES}


def build_observation(
    *, device_id: str, captured_at: str, capture_channel: str, raw: dict
) -> dict:
    if not isinstance(device_id, str) or not _ID_RE.fullmatch(device_id):
        raise DescriptorError(f"malformed device_id {device_id!r}")
    if not isinstance(captured_at, str) or not captured_at:
        raise DescriptorError("captured_at must be a non-empty string")
    return {
        "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
        "device_id": device_id,
        "captured_at": captured_at,
        "capture_channel": capture_channel,
        "readings": normalize_readings(raw),
    }


def validate_observation(observation: object) -> dict:
    if not isinstance(observation, dict):
        raise DescriptorError("an observation must be a mapping")
    version = observation.get("observation_schema_version")
    if version != OBSERVATION_SCHEMA_VERSION:
        raise DescriptorError(
            f"observation_schema_version must be {OBSERVATION_SCHEMA_VERSION}, got {version!r}"
        )
    missing = [name for name in OBSERVATION_FIELDS if name not in observation]
    if missing:
        raise DescriptorError(f"observation is missing {', '.join(missing)}")
    readings = observation["readings"]
    if not isinstance(readings, dict):
        raise DescriptorError("observation.readings must be a mapping")
    unknown = sorted(set(readings) - set(PLATFORM_AXES))
    if unknown:
        raise DescriptorError(f"observation.readings names unknown axis/axes: {', '.join(unknown)}")
    absent = [axis for axis in PLATFORM_AXES if not readings.get(axis)]
    if absent:
        raise DescriptorError(f"observation.readings has no value for {', '.join(absent)}")
    if readings["platform_mode"] not in PLATFORM_MODES:
        raise DescriptorError(
            f"platform_mode must be one of {PLATFORM_MODES}, got {readings['platform_mode']!r}"
        )
    return observation


def observation_digest(observation: dict) -> str:
    """Over the readings and the schema version only.

    The capture stamp and the channel are recording metadata: the same machine captured
    twice, or captured over a different channel, is the same platform.
    """
    validate_observation(observation)
    return hashlib.sha256(
        canonical_bytes(
            {
                "observation_schema_version": observation["observation_schema_version"],
                "readings": observation["readings"],
            }
        )
    ).hexdigest()


# ==========================================================================
# Descriptor
# ==========================================================================


def validate_descriptor(descriptor: object) -> dict:
    if not isinstance(descriptor, dict):
        raise DescriptorError("a descriptor must be a mapping")
    version = descriptor.get("descriptor_schema_version")
    if version != DESCRIPTOR_SCHEMA_VERSION:
        raise DescriptorError(
            f"descriptor_schema_version must be {DESCRIPTOR_SCHEMA_VERSION}, got {version!r}"
        )
    missing = [name for name in DESCRIPTOR_FIELDS if name not in descriptor]
    if missing:
        raise DescriptorError(f"descriptor is missing {', '.join(missing)}")
    for name in ("device_descriptor_id", "entry_version", "device_id"):
        value = descriptor[name]
        if not isinstance(value, str) or not _ID_RE.fullmatch(value):
            raise DescriptorError(f"malformed {name} {value!r}")
    expected = descriptor["expected"]
    if not isinstance(expected, dict) or not expected:
        raise DescriptorError("descriptor.expected must be a non-empty mapping")
    unknown = sorted(set(expected) - set(PLATFORM_AXES))
    if unknown:
        # The rule the WO states as "no field the observation cannot supply".
        raise DescriptorError(
            f"descriptor.expected names axis/axes no observation supplies: {', '.join(unknown)}"
        )
    empty = sorted(axis for axis, value in expected.items() if not isinstance(value, str) or not value)
    if empty:
        raise DescriptorError(f"descriptor.expected has no value for {', '.join(empty)}")
    return descriptor


def descriptor_digest(descriptor: dict) -> str:
    """Over the authorized expectation only, never over who wrote it or when."""
    validate_descriptor(descriptor)
    return hashlib.sha256(
        canonical_bytes(
            {
                "descriptor_schema_version": descriptor["descriptor_schema_version"],
                "device_descriptor_id": descriptor["device_descriptor_id"],
                "entry_version": descriptor["entry_version"],
                "device_id": descriptor["device_id"],
                "expected": descriptor["expected"],
            }
        )
    ).hexdigest()


def derive_draft(
    observation: dict, *, device_descriptor_id: str, entry_version: str = "v1"
) -> dict:
    """Propose a descriptor from an observation. Emits a DRAFT and authorizes nothing.

    The draft carries the observation it was derived from so a reviewer can see what it
    was proposed against -- and so `authorize_descriptor` can refuse a draft derived from
    an observation the ledger never accepted.
    """
    validate_observation(observation)
    draft = {
        "descriptor_schema_version": DESCRIPTOR_SCHEMA_VERSION,
        "device_descriptor_id": device_descriptor_id,
        "entry_version": entry_version,
        "device_id": observation["device_id"],
        "expected": dict(observation["readings"]),
        "derived_from_observation_digest": observation_digest(observation),
        "draft": True,
        "review_note": (
            "DRAFT. Derivation proposes; it never authorizes. Review every axis, delete "
            "the draft/review_note keys, then authorize through the catalog path."
        ),
    }
    validate_descriptor({k: v for k, v in draft.items() if k in DESCRIPTOR_FIELDS})
    return draft


def strip_draft_markers(descriptor: dict) -> dict:
    return {key: value for key, value in descriptor.items() if key in DESCRIPTOR_FIELDS}


# ==========================================================================
# The gate check (step 4)
# ==========================================================================


@dataclass(frozen=True)
class AxisMismatch:
    axis: str
    expected: str
    observed: str | None


@dataclass(frozen=True)
class GateResult:
    passed: bool
    descriptor_digest: str
    observation_digest: str
    mismatches: tuple[AxisMismatch, ...] = ()
    refusal: str | None = None

    @property
    def mismatch_axes(self) -> tuple[str, ...]:
        return tuple(m.axis for m in self.mismatches)


def gate_check(
    descriptor: dict, observation: dict, *, expected_observation_digest: str | None = None
) -> GateResult:
    """Compare an authorized descriptor against a concretely bound observation.

    Pure: no ledger, no clock, no I/O. Any disagreement refuses, and the refusal names
    every axis that disagreed rather than the first.
    """
    validate_descriptor(descriptor)
    validate_observation(observation)
    desc_digest = descriptor_digest(descriptor)
    obs_digest = observation_digest(observation)

    bound = expected_observation_digest or descriptor.get("derived_from_observation_digest")
    if bound is not None and bound != obs_digest:
        return GateResult(
            passed=False,
            descriptor_digest=desc_digest,
            observation_digest=obs_digest,
            refusal=(
                f"the descriptor is bound to observation {bound[:12]}, the supplied "
                f"observation is {obs_digest[:12]}"
            ),
        )

    readings = observation["readings"]
    mismatches = []
    for axis in PLATFORM_AXES:
        if axis not in descriptor["expected"]:
            continue
        observed = readings.get(axis)
        if observed != descriptor["expected"][axis]:
            mismatches.append(
                AxisMismatch(axis=axis, expected=descriptor["expected"][axis], observed=observed)
            )
    if mismatches:
        return GateResult(
            passed=False,
            descriptor_digest=desc_digest,
            observation_digest=obs_digest,
            mismatches=tuple(mismatches),
            refusal=f"{len(mismatches)} axis/axes disagree with the authorized descriptor",
        )
    return GateResult(
        passed=True, descriptor_digest=desc_digest, observation_digest=obs_digest
    )


# ==========================================================================
# Ledger paths (steps 1-3)
# ==========================================================================


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ingest_observation(
    db_path: str | Path,
    observation: dict,
    *,
    artifact_ref: str,
    byte_size: int | None = None,
    content_digest: str | None = None,
    recorded_at: str | None = None,
):
    """Step 2: the normalized observation as an accepted source fact.

    This is the class's canonical non-run-bound role: a fact about a platform, accepted on
    its own, with no run attached to it. No `devices` row is written here -- SOURCE_FACT_INGESTED
    projects source artifacts and nothing else, and a run is what binds a device to a digest.
    """
    validate_observation(observation)
    digest = observation_digest(observation)
    artifact = {
        "artifact_ref": artifact_ref,
        "artifact_kind": OBSERVATION_ARTIFACT_KIND,
        "provenance_status": ev.PROVENANCE_SEALED,
        "evidence_eligible": True,
        "ingest_disposition": ev.DISPOSITION_FACT_ACCEPTED,
    }
    if content_digest is not None:
        artifact["content_digest"] = content_digest
    if byte_size is not None:
        artifact["byte_size"] = byte_size
    payload = {
        "observation_kind": OBSERVATION_ARTIFACT_KIND,
        "observation_schema_version": observation["observation_schema_version"],
        "observation_digest": digest,
        "device_id": observation["device_id"],
        "captured_at": observation["captured_at"],
        "capture_channel": observation["capture_channel"],
        "readings": observation["readings"],
        "source_artifacts": [artifact],
    }
    return writer.append_event(
        db_path,
        event_class=ev.CLASS_SOURCE_FACT_INGESTED,
        authority_ref=IMPORTER_AUTHORITY,
        payload=payload,
        recorded_at=recorded_at,
    )


def find_accepted_observation(conn, digest: str) -> dict | None:
    """An observation the ledger accepted as a fact. REGISTER_ONLY does not count."""
    row = conn.execute(
        "SELECT e.payload FROM events e "
        "WHERE e.event_class = ? "
        "  AND json_extract(e.payload, '$.observation_digest') = ? "
        "  AND json_extract(e.payload, '$.source_artifacts[0].ingest_disposition') = ? "
        "ORDER BY e.ledger_seq LIMIT 1",
        (ev.CLASS_SOURCE_FACT_INGESTED, digest, ev.DISPOSITION_FACT_ACCEPTED),
    ).fetchone()
    return None if row is None else json.loads(row["payload"])


def authorize_descriptor(
    db_path: str | Path,
    descriptor: dict,
    *,
    operation_id: str,
    authority_ref: str = ev.AUTHORITY_OPERATOR_INTERIM,
    recorded_at: str | None = None,
):
    """Step 3: the operator's authorization, through the catalog's own authoring path.

    Refuses a descriptor whose bound observation the ledger has not accepted -- the chain
    is observe-then-authorize, and an authorization resting on nothing is the one thing
    step 3 exists to prevent.
    """
    body = strip_draft_markers(validate_descriptor(descriptor))
    bound = descriptor.get("derived_from_observation_digest")
    if bound is not None:
        with conn_mod.read_session(Path(db_path)) as conn:
            if find_accepted_observation(conn, bound) is None:
                raise DescriptorError(
                    f"the descriptor is bound to observation {bound[:12]}, which this ledger "
                    f"has not accepted as a fact. Ingest the observation first."
                )
        body = {**body, "derived_from_observation_digest": bound}
    return catalog.author_entry(
        db_path,
        catalog_entry_id=descriptor["device_descriptor_id"],
        entry_version=descriptor["entry_version"],
        entry_kind=catalog.ENTRY_KIND_DEVICE_DESCRIPTOR,
        body=body,
        authority_ref=authority_ref,
        operation_id=operation_id,
        recorded_at=recorded_at,
    )


def load_authorized_descriptor(conn, binding: str) -> dict:
    """Resolve a catalog binding to the descriptor body it froze."""
    # Descriptors are still sentinel-rooted, so this path opts in where the read default
    # refuses. BL-106 retires the sentinel and owns the removal of this argument.
    entry = catalog.resolve_binding(
        conn, binding, admissible_schemes=catalog.SENTINEL_ADMISSIBLE_SCHEMES
    )
    if entry.entry_kind != catalog.ENTRY_KIND_DEVICE_DESCRIPTOR:
        raise DescriptorError(
            f"{entry.catalog_entry_id}@{entry.entry_version} is a {entry.entry_kind}, "
            f"not a device descriptor"
        )
    return catalog.read_body(conn, entry)


# ==========================================================================
# Capture (read-only)
# ==========================================================================


@dataclass
class CaptureResult:
    device_id: str
    captured_at: str
    capture_channel: str
    raw_dir: Path
    raw_files: list[Path] = field(default_factory=list)
    observation: dict = field(default_factory=dict)


def capture_script() -> str:
    """One read-only shell program, echoed so the operator can audit what ran."""
    lines = []
    for name, command in CAPTURE_COMMANDS:
        lines.append(f"echo '### {name}'")
        lines.append(f"{command} 2>&1 || true")
    return "\n".join(lines)


def parse_capture(text: str) -> dict:
    """Split the capture script's output back into its named sections."""
    sections: dict[str, list[str]] = {}
    current = None
    for line in (text or "").splitlines():
        if line.startswith("### "):
            current = line[4:].strip()
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    return {name: "\n".join(body).strip() for name, body in sections.items()}


def write_capture(out_dir: Path, raw: dict) -> list[Path]:
    """The raw bytes, new files only: a capture never overwrites an earlier one.

    The normalized observation is deliberately NOT written here. Raw outputs are registered
    wholesale as a raw tree; the observation is an accepted fact. One file cannot be both,
    so they do not share a directory.
    """
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise DescriptorError(
            f"{out_dir} already holds a capture; a capture directory is written once"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, _ in CAPTURE_COMMANDS:
        target = out_dir / f"{name}.txt"
        target.write_text(raw.get(name, "") + "\n", encoding="utf-8")
        written.append(target)
    script = out_dir / "capture-commands.txt"
    script.write_text(capture_script() + "\n", encoding="utf-8")
    written.append(script)
    return written


def write_json(path: Path, payload: dict) -> Path:
    """Written once. An observation or a draft is never silently replaced."""
    path = Path(path)
    if path.exists():
        raise DescriptorError(f"{path} already exists; it is not overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
