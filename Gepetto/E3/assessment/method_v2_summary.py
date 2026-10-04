"""Assessment-only Method-v2 handoff; no Registry or baseline persistence."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .contracts import AssessmentSubject, canonical_json

SUMMARY_NAME = "assessment_summary_v2.json"
#: The run-start provenance snapshot payload, kept beside the summary as evidence
#: so every publish of the scope binds the snapshot the run was taken under.
SNAPSHOT_NAME = "instrument_snapshot.json"


def deployable_config(subject: AssessmentSubject) -> dict:
    """Validate shared facts with EC's own pure validator, without writing EC.

    Launch flags with no established Registry meaning remain Assessment-only.
    An observed launch length is not a tested technical/UI ceiling.
    """
    from Gepetto.EC.registry.launch_schema import CANONICAL_QUANTIZATIONS
    from Gepetto.EC.registry.tooling import InstanceWriteModel
    value = subject.to_dict()
    shared = {key: value[key] for key in (
        "runtime_profile_id", "runtime", "runtime_version", "device",
        "model_revision",
    )}
    # Assessment descriptions have no implied Registry launch semantics.
    quantization = value["quantization"]
    if quantization is None or quantization in CANONICAL_QUANTIZATIONS:
        shared["quantization"] = quantization
    for key in ("tool_parser", "reasoning_parser"):
        parser = value[key]
        if parser is None or "name" in parser:
            shared[key] = None if parser is None else parser["name"]
    # Only exactly named, established configuration semantics are projected.
    known_launch = {"dtype", "chat_template", "served_model_name", "kv_cache_dtype", "cli_flags"}
    launch = value["effective_launch_parameters"]
    shared.update({key: launch[key] for key in known_launch & launch.keys()})
    validated = InstanceWriteModel.model_validate(shared, strict=True)
    return {"ec_shared": validated.model_dump(include=set(shared)),
            "assessment_only": value}


def atomic_json(path: Path, payload: dict) -> None:
    """Publish complete canonical bytes or leave the previous file untouched."""
    data = canonical_json(payload)
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_summary(scope: str | Path) -> dict:
    return json.loads((Path(scope) / SUMMARY_NAME).read_text(encoding="utf-8"))


def render_summary(scope: str | Path) -> str:
    """Human output is a projection of the authoritative file, never parallel truth."""
    summary = read_summary(scope)
    return (f"{summary['method']} {summary['run_id']}: {summary['termination']['reason']}; "
            f"workload={summary['workload_suitability']}, role={summary['role_qualification']}")
