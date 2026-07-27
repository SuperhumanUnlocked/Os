# ---
# Header_Standard: "V1.4"
# Title: "LLMAC v1/v2 Bridge Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.BridgeTestSupport"
# FilePath: "tests/e3/bridge_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Schema-v1 record and sealed-manifest fixtures for the bridge tests, plus an on-disk
#   candidate directory writer. Not collected by pytest; no test classes or functions.
# Version: "0.1.0"
# DocID: "9a94e35a1b2fa0d2c58ba7a9a94b8fa5d24e6fa0ce3e2c1b5d7c0f2b4a6e8d13"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Bridge", "E3.Llmac.Harvest", "E3.Llmac.Identity"]
# DependsOn: []
# ---

"""Imported relatively so no test depends on sys.path shape; not named test_* so pytest
does not collect it as a module of its own.
"""

import hashlib
import json

from Gepetto.E3.llmac import bridge, harvest
from Gepetto.E3.llmac.identity import sha256_id

DROP = object()

REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"
IMAGE_DIGEST = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"

V1_BASE = {
    "record_schema_version": 1,
    "applicability": {
        "model": "nvidia/Gemma-4-31B-IT-NVFP4",
        "runtime": "vllm",
        "platform": "dgx_spark",
    },
    "source_class": "model_card",
    "source_locator": {
        "locator_type": "hf_repo",
        "repo_id": "nvidia/Gemma-4-31B-IT-NVFP4",
        "revision": REVISION,
    },
    "source_digest": "sha256:11ee6c6c0b2a4d2f9b1c8e7a5d3f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f",
    "retrieved_at": "2026-07-25T10:00:00Z",
    "status": "FOUND",
    "excerpt": "Recommended --gpu-memory-utilization is 0.9 for this checkpoint.",
    "target": "kv_budget",
    "provenance_kind": "GUIDANCE_FACT",
    "evidence_tier": "OFFICIAL_DOC",
    "confidence": "HIGH",
    "supersedes": None,
}

SEALED_AT = "2026-07-26T12:00:00Z"
APPENDED_AT = "2026-07-26T11:00:00Z"
BATCH = "w5-wave-1"


def v1_record(**overrides):
    """A valid schema-v1 record unless an override breaks it; record_id is sealed last."""
    record = dict(V1_BASE)
    record.update(overrides)
    record = {key: value for key, value in record.items() if value is not DROP}
    if "record_id" not in overrides:
        record["record_id"] = harvest.compute_record_id(record)
    return record


def encode(record):
    """The bytes a manifest entry commits to; the same spelling the harvest tree uses."""
    return json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")


def v1_package(records, *, candidate="gemma-4-31b", state=bridge.V1_STATE_SEALED, names=None):
    """A sealed v1 manifest plus the exact source bytes it commits to."""
    chosen = list(names) if names is not None else [f"{index:02d}-record.json" for index in range(1, len(records) + 1)]
    sources = {name: encode(record) for name, record in zip(chosen, records)}
    entries = [
        {
            "seq": index,
            "file": name,
            "sha256": hashlib.sha256(sources[name]).hexdigest(),
            "record_id": record[harvest.RECORD_ID_FIELD],
            "batch": BATCH,
            "appended_at": APPENDED_AT,
        }
        for index, (name, record) in enumerate(zip(chosen, records), start=1)
    ]
    manifest = {
        "manifest_schema_version": bridge.V1_MANIFEST_SCHEMA_VERSION,
        "candidate": candidate,
        "state": state,
        "entries": entries,
        "sealed_at": SEALED_AT,
    }
    manifest[bridge.V1_DIGEST_FIELD] = sha256_id(manifest)
    return manifest, sources


def write_package(directory, manifest, sources, *, sidecars=()):
    """Materialize a candidate directory exactly as the harvest tree stores one."""
    directory.mkdir(parents=True, exist_ok=True)
    for name, raw in sources.items():
        (directory / name).write_bytes(raw)
    for name in sidecars:
        (directory / name).write_text("{}", encoding="utf-8")
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8"
    )
    return directory


def write_v2_package(directory, manifest, records):
    directory.mkdir(parents=True, exist_ok=True)
    for index, record in enumerate(records, start=1):
        (directory / f"{index:02d}-record.json").write_text(
            json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8"
        )
    (directory / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8"
    )
    return directory


def tree_digests(directory):
    """Name to content digest for every file, so a mutation anywhere shows up as a diff."""
    return {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }
