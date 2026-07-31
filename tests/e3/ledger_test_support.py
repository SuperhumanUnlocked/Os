# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerTestSupport"
# FilePath: "tests/e3/ledger_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Ledger fixtures shared by the identity, enforcement, projector and view estates: a
#   migrated database factory and one payload builder per event class. Not collected by
#   pytest; contains no test classes or functions.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-test-support-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""Every builder returns a fresh mutable structure, so a test that edits one payload cannot
change what the next test appends. Recording stamps are always passed explicitly: a test that
let the clock in would be asserting on something identity deliberately excludes.
"""

import hashlib
import json
import uuid
from pathlib import Path

from Gepetto.E3.llmac.identity import canonical_bytes
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import writer

SUBJECT_A = "a" * 64
SUBJECT_B = "b" * 64
CAMPAIGN_A = "c" * 64
RUN_SPEC_A = "d" * 64
DIGEST_A = "e" * 64
DIGEST_B = "f" * 64
CATALOG_DIGEST = "1" * 64

IMPORTER_AUTHORITY = "importer:w5-transport@1.0.0"
RUN_AUTHORITY = f"run-spec:{RUN_SPEC_A}"
CATALOG_AUTHORITY = f"catalog:vllm-throughput@v1#{CATALOG_DIGEST}"
TRIANGLE_AUTHORITY = "triangle:round-4"
OPERATOR_AUTHORITY = "operator:mirko"

DEVICE_ID = "spark-509a"

# One authority that each class accepts, so a test about something else does not have to
# know the authority matrix to build a valid event.
AUTHORITY_BY_CLASS = {
    ev.CLASS_SPECIFICATION_AUTHORIZED: CATALOG_AUTHORITY,
    ev.CLASS_SOURCE_FACT_INGESTED: IMPORTER_AUTHORITY,
    ev.CLASS_RUN_RECORDED: RUN_AUTHORITY,
    ev.CLASS_EXTRACTION_CORRECTED: OPERATOR_AUTHORITY,
    ev.CLASS_INTERPRETATION_ADDED: OPERATOR_AUTHORITY,
    ev.CLASS_RECLASSIFICATION_AUTHORIZED: TRIANGLE_AUTHORITY,
    ev.CLASS_RETENTION_RECORDED: OPERATOR_AUTHORITY,
}


def new_run_id():
    return str(uuid.uuid7())


def ledger_db(tmp_path, name="llmac.db"):
    """A migrated, empty ledger database."""
    path = tmp_path / name
    cx.apply_migrations(path)
    return path


def source_fact_payload(
    artifact_ref="bl-052-w5/vllm/record-1.json",
    *,
    kind="RECORD",
    provenance=ev.PROVENANCE_SEALED,
    eligible=True,
    disposition=ev.DISPOSITION_FACT_ACCEPTED,
    extra=None,
):
    artifact = {
        "artifact_ref": artifact_ref,
        "artifact_kind": kind,
        "content_digest": DIGEST_A,
        "byte_size": 4096,
        "provenance_status": provenance,
        "evidence_eligible": eligible,
        "ingest_disposition": disposition,
    }
    if extra:
        artifact.update(extra)
    return {"manifest_ref": "bl-052-w5/manifest.json", "source_artifacts": [artifact]}


def sidecar_payload(artifact_ref="bl-052-w5/vllm/path-log-vllm.json"):
    """The unmanifested sidecar shape: registered, accounted, never evidence."""
    return source_fact_payload(
        artifact_ref,
        kind="SIDECAR",
        provenance=ev.PROVENANCE_UNMANIFESTED,
        eligible=False,
        disposition=ev.DISPOSITION_REGISTER_ONLY,
    )


def run_payload(
    run_event_id,
    *,
    run_state="COMPLETED",
    run_validity="VALID",
    with_subject=True,
    with_campaign=True,
    with_observations=True,
    with_device=True,
):
    run = {
        "run_event_id": run_event_id,
        "run_state": run_state,
        "device_id": DEVICE_ID,
        "attempt": 1,
        "started_at": "2026-07-30T10:00:00+00:00",
        "completed_at": "2026-07-30T10:04:00+00:00",
        "evidence_bundle_ref": "completed/019fb/bundle",
    }
    # A run names only the identities the same event states, so a payload built
    # without a campaign block does not claim a campaign either.
    if with_subject:
        run["subject_id"] = SUBJECT_A
    if with_campaign:
        run["campaign_id"] = CAMPAIGN_A
    if run_validity is not None:
        run["run_validity"] = run_validity
    payload = {"run_event_id": run_event_id, "run": run}
    if with_subject:
        payload["subject"] = {
            "subject_id": SUBJECT_A,
            "subject_descriptor": {"artifact_identity": "hf:nvidia/x@abc", "device_id": DEVICE_ID},
            "device_id": DEVICE_ID,
        }
    if with_campaign:
        payload["campaign"] = {
            "campaign_id": CAMPAIGN_A,
            "subject_id": SUBJECT_A,
            "suite_version": "v1",
            "campaign_descriptor": {"subject_id": SUBJECT_A, "suite_version": "v1"},
        }
    if with_observations:
        payload["observations"] = [
            {"observation_key": "tokens_per_second", "value": 41.5, "unit": "tok/s"},
            {"observation_key": "fc_verdict", "value": "PASS"},
            {"observation_key": "context_cap_respected", "value": True},
            {"observation_key": "prompt_tokens", "value": 1024},
            {"observation_key": "parser_detail", "value": {"backend": "hermes", "hits": 3}},
        ]
    if with_device:
        payload["device"] = {
            "device_id": DEVICE_ID,
            "device_class": "dgx_spark",
            "hardware_profile_hash": "hp-1",
        }
    return payload


def overlay_payload(
    target_ref,
    *,
    target_kind="RUN",
    overlay_kind=None,
    new_reading=None,
    prior_reading=None,
    rationale="parser backend drift",
):
    payload = {
        "overlay": {
            "target_kind": target_kind,
            "target_ref": target_ref,
            "new_reading": new_reading if new_reading is not None else {"run_validity": "INVALID"},
            "rationale": rationale,
        }
    }
    if overlay_kind is not None:
        payload["overlay"]["overlay_kind"] = overlay_kind
    if prior_reading is not None:
        payload["overlay"]["prior_reading"] = prior_reading
    return payload


def correction_payload(run_event_id, *, key="tokens_per_second", value=39.0):
    return {
        "run_event_id": run_event_id,
        "correction_reason": "re-extraction under a fixed parser",
        "observations": [{"observation_key": key, "value": value, "unit": "tok/s"}],
    }


def specification_payload(*, with_device=True):
    payload = {
        "specification_kind": "DEVICE_DESCRIPTOR",
        "specification": {"device_class": "dgx_spark", "memory_gib": 128},
    }
    if with_device:
        payload["device"] = {
            "device_id": DEVICE_ID,
            "device_class": "dgx_spark",
            "device_descriptor_digest": DIGEST_B,
        }
    return payload


def retention_payload(artifact_ref="bl-052-w5/vllm/record-1.json"):
    return {
        "retention_class": "RAW_CAPTURE",
        "overlay": {
            "target_kind": "ARTIFACT",
            "target_ref": artifact_ref,
            "new_reading": {"retention": "ELIGIBLE_FOR_PURGE"},
        },
    }


def append(db_path, event_class, payload, *, stamp="2026-07-30T10:00:00+00:00", **kwargs):
    """Append with the class's default authority and a pinned recording stamp."""
    kwargs.setdefault("authority_ref", AUTHORITY_BY_CLASS[event_class])
    if event_class in ev.OPERATION_ID_MANDATORY:
        kwargs.setdefault("operation_id", f"op-{event_class.lower()}-1")
    return writer.append_event(
        db_path,
        event_class=event_class,
        payload=payload,
        recorded_at=stamp,
        **kwargs,
    )


def seed_multi_class_ledger(db_path):
    """One event of every class, including a supersession and both overlay kinds.

    Returned so a parity or view test can assert against the exact spine it seeded.
    """
    run_id = new_run_id()
    other_run = new_run_id()
    results = {}

    results["specification"] = append(
        db_path, ev.CLASS_SPECIFICATION_AUTHORIZED, specification_payload(),
        stamp="2026-07-30T09:00:00+00:00",
    )
    results["record"] = append(
        db_path, ev.CLASS_SOURCE_FACT_INGESTED, source_fact_payload(),
        stamp="2026-07-30T09:01:00+00:00",
    )
    results["sidecar"] = append(
        db_path, ev.CLASS_SOURCE_FACT_INGESTED, sidecar_payload(),
        stamp="2026-07-30T09:02:00+00:00",
    )
    results["run_running"] = append(
        db_path, ev.CLASS_RUN_RECORDED,
        run_payload(run_id, run_state="RUNNING", run_validity=None),
        stamp="2026-07-30T09:03:00+00:00",
    )
    # A superseding restatement of the same run: the earlier reading stays in the table.
    results["run_completed"] = append(
        db_path, ev.CLASS_RUN_RECORDED, run_payload(run_id),
        supersedes_event_ref=results["run_running"].event_digest,
        stamp="2026-07-30T09:04:00+00:00",
    )
    results["run_other"] = append(
        db_path, ev.CLASS_RUN_RECORDED,
        run_payload(other_run, with_subject=False, with_campaign=False),
        stamp="2026-07-30T09:05:00+00:00",
    )
    results["correction"] = append(
        db_path, ev.CLASS_EXTRACTION_CORRECTED, correction_payload(run_id),
        operation_id="corr-0001", stamp="2026-07-30T09:06:00+00:00",
    )
    results["reclassification"] = append(
        db_path, ev.CLASS_RECLASSIFICATION_AUTHORIZED, overlay_payload(run_id),
        operation_id="recl-0001", stamp="2026-07-30T09:07:00+00:00",
    )
    results["identity_migration"] = append(
        db_path, ev.CLASS_INTERPRETATION_ADDED,
        overlay_payload(
            run_id,
            new_reading={"subject_id": SUBJECT_B, "rule": "gate-subject-id@v2"},
            prior_reading={"subject_id": SUBJECT_A},
            rationale="subject-identity cutover",
        ),
        operation_id="idmig-0001", stamp="2026-07-30T09:08:00+00:00",
    )
    results["retention"] = append(
        db_path, ev.CLASS_RETENTION_RECORDED, retention_payload(),
        operation_id="ret-0001", stamp="2026-07-30T09:09:00+00:00",
    )
    results["run_id"] = run_id
    results["other_run_id"] = other_run
    return results


# ==========================================================================
# Synthetic harvest transports
# ==========================================================================
# Shaped like the real waves -- a v1 candidate with per-file hashes, a v2 candidate
# that depends on it, an unlisted sidecar, a raw tree and a file beside the
# candidates -- so a reader test exercises the classification, not a happy path.

def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seal(manifest):
    """Attach the digest a sealed manifest carries: sha256 over its own canonical body."""
    body = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    return {**body, "manifest_digest": hashlib.sha256(canonical_bytes(body)).hexdigest()}


def synthetic_record(index, version=1, record_id=None):
    rid = record_id or hashlib.sha256(f"record-{version}-{index}".encode()).hexdigest()
    return {
        "record_id": rid,
        "record_schema_version": version,
        "source_class": "model_card",
        "target": f"knob_{index}",
    }


def build_harvest(root, *, v2_dependency=True, sidecars=1, tree_files=2):
    """A complete synthetic harvest root. Returns the paths a test needs to perturb."""
    root = Path(root)
    v1_dir = root / "wave-a" / "cand-1"
    v2_dir = root / "wave-b" / "cand-1"

    v1_records = []
    entries = []
    for index in (1, 2, 3):
        record = synthetic_record(index, version=1)
        path = _write_json(v1_dir / f"{index:02d}-rec.json", record)
        entries.append(
            {
                "seq": index,
                "file": path.name,
                "record_id": record["record_id"],
                "sha256": _sha(path),
            }
        )
        v1_records.append(path)
    v1_manifest = seal(
        {
            "manifest_schema_version": 1,
            "candidate": "cand-1",
            "state": "SEALED",
            "entries": entries,
            "sealed_at": "2026-07-30T09:00:00Z",
        }
    )
    v1_manifest_path = _write_json(v1_dir / "manifest.json", v1_manifest)

    sidecar_paths = []
    for index in range(sidecars):
        sidecar_paths.append(
            _write_json(v1_dir / f"path-log-{index}.json", {"steps": [index], "runtime": "vllm"})
        )

    v2_records = []
    record_ids = []
    for index in (1, 2):
        record = synthetic_record(index, version=2)
        v2_records.append(_write_json(v2_dir / f"{index:02d}-rec.json", record))
        record_ids.append(record["record_id"])
    v2_body = {
        "manifest_schema_version": 2,
        "manifest_state": "SEALED",
        "record_ids": sorted(record_ids),
        "sealed_at": "2026-07-30T09:30:00Z",
    }
    if v2_dependency:
        v2_body["dependency_manifests"] = [v1_manifest["manifest_digest"]]
    v2_manifest = seal(v2_body)
    v2_manifest_path = _write_json(v2_dir / "manifest.json", v2_manifest)

    tree = root / "wave-a" / "_raw"
    tree_paths = []
    for index in range(tree_files):
        target = tree / ("sub" if index % 2 else ".") / f"file-{index}.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"raw payload {index}\n", encoding="utf-8")
        tree_paths.append(target)

    standalone = root / "wave-a" / "notes.md"
    standalone.write_text("# operator notes\n", encoding="utf-8")

    return {
        "root": root,
        "v1_dir": v1_dir,
        "v2_dir": v2_dir,
        "v1_manifest": v1_manifest_path,
        "v2_manifest": v2_manifest_path,
        "v1_manifest_digest": v1_manifest["manifest_digest"],
        "v2_manifest_digest": v2_manifest["manifest_digest"],
        "v1_records": v1_records,
        "v2_records": v2_records,
        "sidecars": sidecar_paths,
        "tree": tree,
        "tree_files": tree_paths,
        "standalone": standalone,
    }


# ==========================================================================
# Synthetic gate store
# ==========================================================================
# A miniature of the real gate: a completed run, an aborted one, an INVALID one
# filed under aborted/, a reclassification that supersedes the completed run, and
# an identity migration with one applicable entry and one that names no run here.

GATE_SUBJECT = "1" * 64
GATE_SUBJECT_MIGRATED = "2" * 64
GATE_CAMPAIGN = "3" * 64
GATE_RUN_SPEC = "4" * 64


def gate_manifest(run_event_id, *, run_state="COMPLETED", run_validity="VALID",
                  metrics=True, device=True, invalid_reasons=()):
    manifest = {
        "manifest_schema_version": 1,
        "run_kind": "PRP",
        "run_event_id": run_event_id,
        "run_spec_id": GATE_RUN_SPEC,
        "expanded_subject_id": GATE_SUBJECT,
        "run_state": run_state,
        "run_validity": run_validity,
        "invalid_reasons": list(invalid_reasons),
        "attempt": 1,
        "timestamps": {"started_at": "2026-07-22T14:00:00+00:00",
                       "ended_at": "2026-07-22T14:05:00+00:00",
                       "queued_at": "", "first_token_at": ""},
        "_expected": {"runtime": "vllm", "expected_parser": "qwen3_coder"},
        "measured_metrics": ({"fc_verdict": "PASS", "fc_requests": 2, "probe_latency_s": 0.5}
                             if metrics else {}),
        "device_state_at_start": ({"device_id": "spark", "captured_at": "2026-07-22T13:59:00Z",
                                   "readings": {}} if device else {}),
        "effective_config_diff": {"requested": {}, "effective": {"container_release": None},
                                  "divergences": []},
    }
    return manifest


def add_working_bundle(root, *, run_state="RUNNING", run_event_id=None):
    """A bundle mid-write: manifest and raw artifact present, hash index deliberately absent."""
    from Gepetto.E3.llmac import evidence as store

    run_event_id = run_event_id or new_run_id()
    bundle = store.create_working_bundle(
        Path(root), GATE_SUBJECT, GATE_CAMPAIGN, run_event_id,
        gate_manifest(run_event_id, run_state=run_state, run_validity="",
                      metrics=False, device=False),
    )
    store.write_raw_artifact(bundle, "runtime-init.log", b"log\n")
    return {"run_event_id": run_event_id, "path": bundle}


def build_gate(root, *, with_reclassification=True, with_migration=True):
    """A synthetic evidence root shaped like the real one. Returns what a test perturbs."""
    from Gepetto.E3.llmac import evidence as store

    root = Path(root)
    store.ensure_layout(root)
    runs = {}
    plan = (
        ("completed", "completed-run", {"run_state": "COMPLETED", "run_validity": "VALID"}),
        ("aborted", "aborted-run", {"run_state": "ABORTED", "run_validity": "",
                                    "metrics": False, "device": False}),
        ("aborted", "invalid-run", {"run_state": "INVALID", "run_validity": "INVALID",
                                    "metrics": False, "device": False,
                                    "invalid_reasons": ("TELEMETRY_INCOMPLETE",)}),
    )
    for state_dir, label, kwargs in plan:
        run_event_id = new_run_id()
        bundle = root / state_dir / GATE_SUBJECT / GATE_CAMPAIGN / run_event_id
        (bundle / store.RAW_DIR_NAME).mkdir(parents=True, exist_ok=True)
        _write_json(bundle / store.MANIFEST_NAME, gate_manifest(run_event_id, **kwargs))
        (bundle / store.RAW_DIR_NAME / "runtime-init.log").write_text("log\n", encoding="utf-8")
        _write_json(bundle / store.HASH_INDEX_NAME, {"algorithm": "sha256", "files": {}})
        runs[label] = {"run_event_id": run_event_id, "path": bundle, "state_dir": state_dir}

    reclassification = None
    if with_reclassification:
        target = runs["completed-run"]["run_event_id"]
        reclassification = _write_json(
            root / store.RECLASSIFICATION_DIR / f"{target}.json",
            {
                "target_run_event_id": target,
                "superseded_by_run_event_id": runs["aborted-run"]["run_event_id"],
                "superseding": {"run_validity": "INVALID", "invalid_reason": "PROFILE_MISMATCH",
                                "fc": "NOT_EVALUATED"},
                "reason": "synthetic supersession",
                "recorded_at": "2026-07-22T21:00:00+00:00",
                "recorded_by": "operator",
            },
        )
        _write_json(root / store.RECLASSIFICATION_DIR / store.HASH_INDEX_NAME,
                    {"algorithm": "sha256", "files": {}})

    migration = None
    if with_migration:
        migration_id = hashlib.sha256(b"synthetic-migration").hexdigest()
        migration = _write_json(
            root / store.IDENTITY_MIGRATION_DIR / f"{migration_id}.json",
            {
                "migration_id": migration_id,
                "schema": "gate-identity-migration@v1",
                "old_identity_rule": "gate-subject-identity@v1",
                "new_identity_rule": "gate-subject-identity@v2",
                "reason": "synthetic identity cutover",
                "effective_from": {"commit": "a" * 40, "timestamp": "2026-07-22T16:00:00-06:00"},
                "subjects": [
                    {
                        "old_subject_id": GATE_SUBJECT,
                        "new_subject_id": GATE_SUBJECT_MIGRATED,
                        "old_campaign_id": GATE_CAMPAIGN,
                        "new_campaign_id": "5" * 64,
                        "old_served_model_name": "gate-old-111111111111",
                        "new_served_model_name": "gate-new-222222222222",
                        "snapshot_reference": "applied.json",
                        "affected_run_event_ids": [runs["completed-run"]["run_event_id"]],
                    },
                    {
                        "old_subject_id": "6" * 64,
                        "new_subject_id": "7" * 64,
                        "old_campaign_id": "8" * 64,
                        "new_campaign_id": "9" * 64,
                        "old_served_model_name": "gate-old-333333333333",
                        "new_served_model_name": "gate-new-444444444444",
                        "snapshot_reference": "deferred.json",
                        "affected_run_event_ids": [],
                    },
                ],
            },
        )
        _write_json(root / store.IDENTITY_MIGRATION_DIR / store.HASH_INDEX_NAME,
                    {"algorithm": "sha256", "files": {}})

    (root / "outbox" / "audit-events.jsonl").write_text('{"event":"synthetic"}\n', encoding="utf-8")

    return {
        "root": root,
        "runs": runs,
        "reclassification": reclassification,
        "migration": migration,
        "subject_id": GATE_SUBJECT,
        "migrated_subject_id": GATE_SUBJECT_MIGRATED,
    }


# The normalized platform observation the descriptor chain accepts as a fact.
DEVICE_OBSERVATION_RAW = {
    "os_release": 'NAME="Ubuntu"\nVERSION_ID="24.04"',
    "kernel": "Linux 6.17.0-1029-nvidia",
    "proc_version": "Linux version 6.17.0-1029-nvidia",
    "wsl_marker": "absent",
    "gpu_driver": "580.173.02",
    "nvidia_smi_version": "CUDA Version        : 13.0",
    "firmware": "5.36_0ACUM018",
    "product_name": "NVIDIA_DGX_Spark",
    "container_runtime": "29.2.1",
}


def device_observation(device_id="spark-509a-d001"):
    from Gepetto.E3.llmac.ledger import descriptor as desc

    return desc.build_observation(
        device_id=device_id,
        captured_at="2026-07-30T12:00:00+00:00",
        capture_channel=desc.CAPTURE_CHANNEL_SSH,
        raw=DEVICE_OBSERVATION_RAW,
    )
