"""Trial boundary checks and offline verification for Method-v2."""
from __future__ import annotations

import hashlib
import http.client
import re
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from . import observation
from .contracts import ContractError, canonical_json

PREFIX = "method-v2-trial-"


def require(ok, reason):
    if not ok:
        raise ContractError("Trial: " + reason)


def intent(path, subject, agent, endpoint, references):
    from .candidates import _candidate, load_launch_json

    require(agent is not None, "supply --agent-url and --workload")
    data = load_launch_json(Path(path).read_text(encoding="utf-8"))
    require(set(data) == {"candidate", "session_id", "bundle_id", "expected_launch", "instance_id"},
            "expected candidate and execution pins")
    candidate = data.pop("candidate")
    row, fields, image, placement, _ = _candidate(canonical_json(candidate))
    actual = subject.to_dict()
    require(canonical_json(fields) == canonical_json({k: actual[k] for k in fields}), "descriptor mismatch")
    require(image == subject.container_identity, "supply matching expected_image_id")
    require(agent.workload_name == placement["container_name"], "wrong workload")
    binding = dict(**data, agent=agent.agent_url.rstrip("/"), endpoint=endpoint,
                   client_id=placement["client_id"], container=agent.workload_name, port=placement["port"],
                   profile_revision=row["profile_revision"], subject_identity=subject.subject_identity)
    validate(binding, subject, references)
    return binding


def validate(b, subject, references):
    for key in ("instance_id", "session_id", "bundle_id", "expected_launch", "profile_revision"):
        require(re.fullmatch("[0-9a-f]{64}", b[key]), "invalid " + key)
    require(re.fullmatch("sha256:[0-9a-f]{64}", subject.container_identity), "expected Docker image ID")
    require(b["subject_identity"] == subject.subject_identity, "different Subject")
    require([r for r in references if r.startswith("profile_revision:")] ==
            ["profile_revision:" + b["profile_revision"]] and len(references) > 1, "readiness/revision mismatch")
    agent = urlsplit(b["agent"])
    ip_address(agent.hostname)
    require(agent.scheme == "http" and agent.port and agent.username is None
            and not agent.path and not agent.query and not agent.fragment, "use direct HTTP Agent IP and port")
    require(type(b["port"]) is int and 0 < b["port"] < 65536 and agent.port != b["port"]
            and b["endpoint"] == f"http://{agent.netloc.rsplit(':', 1)[0]}:{b['port']}/v1",
            "endpoint must use Agent IP and placed port")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,126}", b["client_id"]), "invalid client")
    require(re.fullmatch(r"(vllm|trt)_[A-Za-z0-9_.-]+", b["container"]), "invalid container")


def expected(b, subject):
    start = dict(namespace="trial", device_id=subject.hardware_provenance["device_id"], client_id=b["client_id"],
                 profile_id=subject.runtime_profile_id, profile_revision=b["profile_revision"],
                 expected_launch=b["expected_launch"], candidate_session_id=b["session_id"],
                 candidate_bundle_id=b["bundle_id"])
    return dict(start=start, device=subject.device, runtime=subject.runtime, runtime_version=subject.runtime_version,
                container=b["container"], port=b["port"], instance_id=b["instance_id"],
                model=subject.effective_launch_parameters.get("served_model_name") or subject.model_artifact)


def agent_read(base, path):
    from .candidates import load_launch_json

    agent = urlsplit(base)
    conn = http.client.HTTPConnection(agent.hostname, agent.port, timeout=15)
    try:
        conn.request("GET", path, headers={"Cache-Control": "no-cache"})
        response = conn.getresponse()
        raw = response.read(1048577)
        require(response.status == 200 and len(raw) <= 1048576, "unavailable " + path)
        return load_launch_json(raw.decode())
    finally:
        conn.close()


def observe(b, subject, run_id):
    """Validate the complete assignment and live workload at one run boundary."""
    detail = expected(b, subject)
    base = b["agent"]
    start = detail["start"]
    info = agent_read(base, "/info")
    require(all(info[k] == start[k] for k in ("device_id", "client_id")), "wrong Device")
    state = agent_read(base, "/runtime/v2/state")
    trial = dict(state="ASSIGNED", profile_id=start["profile_id"], **{
        k: b[k] for k in ("session_id", "bundle_id", "profile_revision", "expected_launch")})
    live = dict(namespace="trial", container_name=b["container"], profile_id=start["profile_id"],
                **{k: b[k] for k in ("session_id", "bundle_id", "instance_id")})
    ops = state["operations"]
    require(type(state["version"]) is int and state["version"] == 2
            and state["occupancy"] == "TRIAL" and state["live_complete"] is True
            and state["ollama"] in ("INACTIVE", "ABSENT") and state["trial"] == trial and state["live"] == [live]
            and isinstance(ops["trial"], list) and "trial.describe" in ops["trial"]
            and isinstance(ops["workload"], list) and "workload.observe" in ops["workload"], "state mismatch")
    actual = agent_read(base, "/runtime/v2/trial")
    require(canonical_json(actual) == canonical_json(detail), "assignment or execution changed")
    path = observation.OBSERVATION_PATH.format(name=b["container"])
    payload = agent_read(base, path)
    require(payload["workload_name"] == b["container"], "workload mismatch")
    seen = observation.observe_container(
        agent_url=base, workload_name=b["container"], target_endpoint=b["endpoint"], run_binding=run_id,
        payload_reader=lambda **kw: (base + path, payload))
    lower, upper = observation.run_window(started_at=datetime.now(UTC).isoformat())
    observation.validate_pre_observation(seen, endpoint=b["endpoint"], run_binding=run_id,
                                         window_start=lower, window_end=upper)
    require(seen.container_id == b["instance_id"] and seen.image_id == subject.container_identity, "workload changed")
    return seen, payload


def digest(proof):
    return hashlib.sha256(canonical_json(proof)).hexdigest()


def verify(snapshot, subject, run_id, *, endpoint=None, seal=None):
    proof = snapshot["trial"]
    b = proof["binding"]
    conditions = snapshot["run_conditions"]
    require(isinstance(conditions["readiness_evidence"], list), "invalid readiness references")
    validate(b, subject, conditions["readiness_evidence"])
    require(conditions["frozen_confirmation"] is True or
            (conditions["calibration_completed"] is True and conditions["calibration_evidence"]),
            "missing calibration")
    require(run_id.startswith(PREFIX) and canonical_json(proof["detail"]) == canonical_json(expected(b, subject)),
            "assignment mismatch")
    if endpoint is not None:
        require(b["endpoint"] == endpoint and digest(proof) == seal, "summary mismatch")
    pair = [observation.ContainerObservation.from_dict(proof[k]) for k in ("pre", "post")]
    pre, post = pair
    route = b["agent"] + observation.OBSERVATION_PATH.format(name=b["container"])
    require(all(s.run_binding == run_id and s.target_endpoint == b["endpoint"] and s.source_route == route
                for s in pair) and pre.container_id == b["instance_id"] and pre.image_id == subject.container_identity
            and pre.moment <= post.moment and observation.evaluate_provenance(pre, post).qualifiable,
            "missing or inconsistent completion proof")
    for name, value, source in (("container_image_id", pre.image_id, route),
                                ("runtime_version", subject.runtime_version, b["endpoint"].removesuffix("/v1") + "/version")):
        fact = snapshot["subject"][name]
        require(fact["status"] == "OBSERVED" and fact["source"] == "GET " + source and fact["value"] == value
                and fact["declared"] == value and fact["equal_to_declared"] is True, "unverified " + name)
    return b

