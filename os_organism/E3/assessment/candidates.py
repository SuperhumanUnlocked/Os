"""Local Trial intentions for display and the private read-only EC projection."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from os_organism.EC.bootstrap.spawn import instance_window_name
from os_organism.EC.registry.intake import plan_intake
from os_organism.EC.registry.launch_schema import (
    is_secret_name,
    load_launch_json,
    profile_revision,
)
from os_organism.persistence.state_root import logs_dir

from . import assessment_db as db
from .contracts import AssessmentSubject, canonical_json
from .method_v2 import plan_identity
from .method_v2_screen import METHOD_REVISION
from .method_v2_summary import atomic_json, project_launch
from .provenance_snapshot import InstrumentSnapshot

_MAX_FILES = 64
_MAX_BYTES = 65536
_NAME = r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,126}"
_IMAGE = r"[a-z0-9]+(?:[._-][a-z0-9]+)*(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+(?::[\w][\w.-]{0,127})?@sha256:[a-f0-9]{64}"
_UNKNOWN = "unqualified"


def _require(condition: object) -> None:
    if not condition:
        raise ValueError("invalid Trial candidate set")


def _check_path(path: Path) -> None:
    _require(not path.is_symlink() and not path.is_junction() and path.resolve() == path.absolute())
    if path.exists() and not path.is_dir():
        _require(path.is_file() and path.stat().st_nlink == 1)


def _inputs(folder: Path) -> dict[Path, bytes]:
    _check_path(folder)
    files = []
    if folder.exists():
        for path in folder.iterdir():
            _require(len(files) < _MAX_FILES and path.suffix == ".json")
            _check_path(path)
            _require(path.is_file())
            files.append(path)
    db.require_release_source(files)
    db.admit_paths(files)
    inputs = {}
    for path in files:
        with path.open("rb") as stream:
            data = stream.read(_MAX_BYTES + 1)
        _require(len(data) <= _MAX_BYTES)
        inputs[path] = data
    return inputs


def _nonsecret(value, depth=0):
    _require(depth <= 16)
    if isinstance(value, dict):
        for key, item in value.items():
            _require(key == "mount_key" or not is_secret_name(key))
            _require(key.lower() not in {"command", "argv", "entrypoint", "authorization", "auth"})
            _nonsecret(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _nonsecret(item, depth + 1)
    elif isinstance(value, str):
        _require(value.isprintable() and not re.search(r"(?:\bhf_[a-z0-9]{12}|\bsk-|Bearer\s|://[^/]*@)", value, re.I))


def _candidate(data: bytes) -> tuple[dict, dict, str, dict, str]:
    item = load_launch_json(data.decode("utf-8"))
    _nonsecret(item)
    canonical_json(item)  # also refuses overflow to infinity
    required = {"descriptor", "expected_image", "placement"}
    _require(isinstance(item, dict) and required <= item.keys() <= required | {"expected_image_id"})
    fields, image, placement = item["descriptor"], item["expected_image"], item["placement"]
    _require(isinstance(fields, dict) and fields.keys() == set(AssessmentSubject._FIELDS) - {
        "subject_identity", "schema_version", "container_identity"})
    for name in ("device", "runtime_profile_id", "runtime"):
        _require(re.fullmatch(_NAME, fields[name]))
    _require(re.fullmatch(r"v?\d+(?:\.\d+)+(?:[-+._]?[A-Za-z0-9][A-Za-z0-9_.+-]*)?", fields["runtime_version"]))
    _require(re.fullmatch(f"{_NAME}/{_NAME}", fields["model_artifact"]))
    _require(re.fullmatch("[a-f0-9]{40}|[a-f0-9]{64}", fields["model_revision"]))
    _require(re.fullmatch(_IMAGE, image, re.ASCII))
    observed_pin = item.get("expected_image_id", image)
    if "expected_image_id" in item:
        _require(re.fullmatch("sha256:[a-f0-9]{64}", observed_pin))
    hardware = fields["hardware_provenance"]
    _require(isinstance(hardware, dict) and re.fullmatch(_NAME, hardware["device_id"]))
    launch = fields["effective_launch_parameters"]
    _require(isinstance(launch, dict) and isinstance(fields["sampling_parameters"], dict))
    for key in ("container_name", "host"):
        if key in launch:
            _require(re.fullmatch(_NAME, launch[key]))
    if "port" in launch:
        _require(type(launch["port"]) is int and 0 < launch["port"] <= 65535)
    _require(isinstance(placement, dict) and "container" not in placement)
    _require(not {"health_url", "endpoint"} & placement.keys())
    for key in ("client_id", "container_name", "start_script", "stop_script"):
        _require(re.fullmatch(_NAME, placement[key]))
    _require(type(placement["port"]) is int and 0 < placement["port"] <= 65535)
    for path in placement.get("mount_sources", {}).values():
        _require(re.fullmatch(r"/[A-Za-z0-9_./+-]+", path)
                 and all(part not in {"", ".", ".."} for part in path.split("/")[1:]))
    payload = project_launch(fields, image, placement)
    plan = plan_intake(payload, created_via="assessment", now="1970-01-01T00:00:00+00:00")
    _require(plan.ok)
    row = {key: fields[key] for key in ("device", "runtime", "runtime_profile_id", "runtime_version")}
    row.update(display_name=payload["model_display_name"], profile_revision=profile_revision(plan.candidate),
               status=_UNKNOWN)
    return row, fields, observed_pin, payload, image


def _verdict(run, fields: dict, image: str, revision: str) -> str:
    if (run["disposition"] == "DELETE" or run["assessment_intent"] not in {"NEW", "REQUALIFY"}
            or run["method_revision"] != METHOD_REVISION or run["method_plan_identity"] != plan_identity()):
        return _UNKNOWN
    subject = AssessmentSubject.from_dict(load_launch_json(run["subject_json"]))
    if subject.subject_identity != run["subject_identity"] or subject.container_identity != image:
        return _UNKNOWN
    actual = subject.to_dict()
    if canonical_json({key: actual[key] for key in fields}) != canonical_json(fields):
        return _UNKNOWN
    snapshot = InstrumentSnapshot.from_payload(load_launch_json(run["payload_json"]))
    conditions = snapshot.payload.get("run_conditions") or {}
    # The Subject does not bind host placement. Its readiness references must
    # identify the exact generated profile as well as the observed Subject.
    if (snapshot.snapshot_id != run["snapshot_id"] or conditions.get("runner_mode") != "NORMAL"
            or not isinstance(conditions.get("readiness_evidence"), list)
            or not (conditions.get("frozen_confirmation") is True or (
                conditions.get("calibration_completed") is True and conditions.get("calibration_evidence")))
            or f"profile_revision:{revision}" not in conditions.get("readiness_evidence", [])
            or conditions.get("overrides")):
        return _UNKNOWN
    for key, expected in (("container_image_id", image), ("runtime_version", fields["runtime_version"])):
        fact = snapshot.payload.get("subject", {}).get(key, {})
        if (fact.get("status") != "OBSERVED" or not fact.get("source") or fact.get("value") != expected
                or fact.get("declared") != expected or fact.get("equal_to_declared") is not True):
            return _UNKNOWN
    if all(run[key] == value for key, value in db.QUALIFYING_OUTCOME.items()):
        return "qualified"
    if run["role_qualification"] == "NOT_QUALIFIED" and run["termination_reason"] in {
            "COMPLETE", "WORKLOAD_SUITABILITY_FAIL", "PRETEST_FAIL"}:
        return "failed"
    return _UNKNOWN


def _outcomes(store: Path, candidates: dict) -> None:
    if not candidates or not store.exists():
        return
    _require(db.status(store).ok)
    # One consistent read. Never fall back to an earlier success after a later
    # inconclusive or superseding run of the same profile.
    pending = candidates.copy()
    with closing(db.connect_read(store)) as conn:
        conn.row_factory = sqlite3.Row
        for run in conn.execute(
            "SELECT r.*, s.subject_json, i.payload_json, d.disposition, "
            "count(*) OVER (PARTITION BY lower(json_extract(s.subject_json, '$.runtime_profile_id')), "
            "r.recorded_at) AS peers FROM qualification_runs r "
            "JOIN subjects s USING(subject_identity) JOIN instrument_snapshots i USING(snapshot_id) "
            "LEFT JOIN run_dispositions d USING(run_identity) ORDER BY r.recorded_at DESC, r.run_identity DESC"
        ):
            key = load_launch_json(run["subject_json"])["runtime_profile_id"].casefold()
            candidate = pending.pop(key, None)
            if candidate and run["peers"] == 1:
                row, fields, image = candidate
                row["status"] = _verdict(run, fields, image, row["profile_revision"])
            if not pending:
                break


def _validated(inputs):
    candidates = {}
    projections = {}
    names = set()
    for data in inputs.values():
        row, fields, image, payload, expected = _candidate(data)
        key = row["runtime_profile_id"].casefold()
        label = (row["device"].casefold(), row["runtime"], row["display_name"].casefold())
        _require(key not in candidates and label not in names)
        candidates[key] = row, fields, image
        projections[row["runtime_profile_id"]] = dict(
            payload=payload, image=expected, revision=row["profile_revision"],
            device_id=fields["hardware_provenance"]["device_id"])
        names.add(label)
    return candidates, projections


def _select(profile: str, expected_root: Path) -> bytes:
    """Read the complete canonical set without opening the DB or the display."""
    from .assessment_db_cli import candidate_paths, canonical_db_path

    store = canonical_db_path()
    folder, _ = candidate_paths(store)
    _require(store.parent == expected_root)
    targets = [store, folder]
    db.require_release_source(targets)
    db.admit_paths(targets)
    _check_path(store.parent)
    _check_path(store)
    inputs = _inputs(folder)
    _, projections = _validated(inputs)
    selected = projections[profile]
    # A different sibling can invalidate uniqueness. Bind the entire set,
    # including fields outside the generator's revision.
    selected["set_digest"] = hashlib.sha256(canonical_json({
        path.name: hashlib.sha256(raw).hexdigest() for path, raw in inputs.items()
    })).hexdigest()
    result = canonical_json(selected)
    _require(len(result) <= 256 * 1024 and _inputs(folder) == inputs)
    return result


def refresh(store: Path) -> None:
    from .assessment_db_cli import candidate_paths

    folder, output = candidate_paths(store)
    targets = [store, folder, output]
    db.require_release_source(targets)
    db.admit_paths(targets)
    for path in (store.parent, store, output):
        _check_path(path)
    try:
        inputs = _inputs(folder)
        candidates, _ = _validated(inputs)
        _outcomes(store, candidates)
        result = {"schema_version": 1, "instance": instance_window_name(logs_dir()),
                  "candidates": [candidates[key][0] for key in sorted(candidates)]}
        _require(_inputs(folder) == inputs)
        output.parent.mkdir(parents=True, exist_ok=True)
        atomic_json(output, result)
    except (db.SourceOriginError, *db.PRODUCTIVE_REFUSALS):
        raise
    except (Exception, KeyboardInterrupt):
        # A failed rebuild must not leave a previous verdict looking current.
        output.unlink(missing_ok=True)
        raise
