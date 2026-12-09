"""Capability store: the start-up purge of false attention-backend entries.

Entries use the shape /report-failure writes. A false entry is one recorded on
vLLM's INFO line "Using … attention backend …"; the genuine ones carry the
specific needle of a real failure and must survive every purge.
"""

import json
import logging

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.device_agents.app import main as main_module
from os_organism.EC.device_agents.app.core.capability_store import (
    PURGE_BACKUP_SUFFIX,
    CapabilityStore,
)


def _entry(profile, matched_pattern, error_line, kv_cache_dtype="auto"):
    return {
        "profile": profile,
        "runtime": {
            "image": "nvcr.io/nvidia/vllm:26.09-py3",
            "image_digest": "sha256:" + "a" * 64,
        },
        "model": "nvidia/Test-NVFP4",
        "effective_params": {
            "kv_cache_dtype": kv_cache_dtype, "dtype": "bfloat16",
            "quantization": "modelopt_fp4", "max_model_len": 32768,
        },
        "failure": {
            "signature": "NO_ATTENTION_BACKEND",
            "severity": "HARD",
            "message": error_line,
            "first_seen": "2026-09-16T15:33:40Z",
            "last_seen": "2026-09-16T15:33:40Z",
            "count": 1,
        },
        "evidence": {
            "exit_code": 1,
            "oom_killed": False,
            "reason": "HEALTH_TIMEOUT",
            "error_line": error_line,
            "classified_from": "head",
            "matched_pattern": matched_pattern,
            "finished_at": "2026-09-16T15:33:40Z",
        },
        "match_fields": ["kv_cache_dtype", "dtype", "quantization"],
    }


FALSE = [
    _entry("vllm-a", "attention backend",
           "(EngineCore_DP0 pid=188) INFO 03-15 15:54:29 [cuda.py:364] Using TRITON_ATTN "
           "attention backend out of potential backends: ('TRITON_ATTN',)"),
    _entry("vllm-b", "attention backend",
           "(EngineCore_DP0 pid=183) INFO 04-08 22:06:30 [cuda.py:364] Using FLASHINFER "
           "attention backend out of potential backends: ('FLASHINFER', 'TRITON_ATTN')"),
    _entry("vllm-c", "attention backend",
           "(EngineCore pid=344) INFO 09-16 15:33:19 [cuda.py:480] Using FLASHINFER attention "
           "backend out of potential backends: ['FLASHINFER', 'TRITON_ATTN']."),
]
GENUINE = _entry(
    "vllm-d", "no valid attention backend",
    "ValueError: No valid attention backend found for cuda with head_size: 128, "
    "dtype: torch.bfloat16, kv_cache_dtype: bfloat16", kv_cache_dtype="bfloat16",
)
KV_CACHE = _entry(
    "vllm-e", "not supported with fp8 checkpoints",
    'ERROR 02-04 22:19:11 [core.py:843]     raise ValueError("fp8_e5m2 kv-cache is not '
    'supported with fp8 checkpoints.")', kv_cache_dtype="fp8_e5m2",
)


def _write(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(
        {"version": 1, "updated_at": "2026-10-31T09:00:00Z", "entries": entries},
        indent=2,
    ).encode("utf-8"))


def _backup(path):
    return path.with_name(path.name + PURGE_BACKUP_SUFFIX)


@pytest.mark.parametrize(
    "content,expected",
    [
        pytest.param(
            [*FALSE[:1], GENUINE, FALSE[1], KV_CACHE, FALSE[2]],
            {"removed": 3, "kept": ["vllm-d", "vllm-e"], "rewritten": True},
            id="three-false-removed-genuine-kept",
        ),
        pytest.param(
            [GENUINE, KV_CACHE],
            {"removed": 0, "kept": ["vllm-d", "vllm-e"], "rewritten": False},
            id="no-false-entry-no-write",
        ),
        pytest.param(
            b'{"version": 1, "entries": [', {"removed": 0, "rewritten": False},
            id="invalid-json-left-untouched",
        ),
        pytest.param(
            b'{"version": 2, "entries": []}', {"removed": 0, "rewritten": False},
            id="other-version-left-untouched",
        ),
        pytest.param(None, {"removed": 0}, id="missing-file"),
    ],
)
def test_purge(tmp_path, content, expected):
    path = tmp_path / "capabilities" / "capability_store.json"
    if isinstance(content, list):
        _write(path, content)
    elif isinstance(content, bytes):
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
    original = path.read_bytes() if path.exists() else None
    store = CapabilityStore(store_path=path)

    assert store.purge_false_attention_entries() == expected["removed"]

    if original is None:
        assert not path.exists()
        assert not _backup(path).exists()
        return
    if not expected["rewritten"]:
        assert path.read_bytes() == original
        assert not _backup(path).exists()
    else:
        assert _backup(path).read_bytes() == original
    if "kept" in expected:
        entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
        assert [e["profile"] for e in entries] == expected["kept"]
        assert entries == [e for e in json.loads(original)["entries"]
                           if e["profile"] in expected["kept"]]


def test_a_second_purge_changes_nothing(tmp_path):
    path = tmp_path / "capability_store.json"
    _write(path, [*FALSE, GENUINE, KV_CACHE])
    original = path.read_bytes()
    store = CapabilityStore(store_path=path)
    assert store.purge_false_attention_entries() == 3
    after_first = path.read_bytes()

    assert store.purge_false_attention_entries() == 0
    assert path.read_bytes() == after_first
    assert _backup(path).read_bytes() == original


def test_an_existing_backup_is_never_overwritten(tmp_path):
    """The backup keeps the bytes before the FIRST rewrite, whatever happens
    to the store afterwards."""
    path = tmp_path / "capability_store.json"
    _backup(path).write_bytes(b"first original")
    _write(path, [*FALSE, GENUINE])

    assert CapabilityStore(store_path=path).purge_false_attention_entries() == 3
    assert _backup(path).read_bytes() == b"first original"


# --- the failure memory itself: what a stored entry does to the next launch ---

DIGEST = "sha256:" + "a" * 64
KEY = {"profile": "vllm-d", "runtime_digest": DIGEST, "model": "nvidia/Test-NVFP4"}


def _upsert(store, severity, signature="NO_ATTENTION_BACKEND", profile="vllm-d",
            kv_cache_dtype="bfloat16"):
    from os_organism.EC.device_agents.app.core.capability_store import RuntimeIdentity
    store.upsert_failure(
        profile=profile, runtime=RuntimeIdentity(image="img", image_digest=DIGEST),
        model="nvidia/Test-NVFP4",
        effective_params={"kv_cache_dtype": kv_cache_dtype, "dtype": "bfloat16"},
        signature=signature, severity=severity, message=f"{severity} failure",
        evidence={}, match_fields=["kv_cache_dtype", "dtype"],
    )


def _hard_check(store, path):
    _upsert(store, "HARD")
    return store.check_before_launch(
        **KEY, effective_params={"kv_cache_dtype": "bfloat16", "dtype": "bfloat16"},
    ).blocked


def _soft_after_hard(store, path):
    _upsert(store, "HARD")
    _upsert(store, "SOFT", signature="OOM_KILLED")
    entries = store.load()["entries"]
    return [(e["failure"]["signature"], e["failure"]["count"]) for e in entries]


def _bounded(store, path):
    store.max_entries = 2
    for profile in ("p1", "p2", "p3"):
        _upsert(store, "HARD", profile=profile)
    return len(store.load()["entries"])


def _dropdown(store, path):
    _upsert(store, "HARD", kv_cache_dtype="fp8")
    _upsert(store, "SOFT", signature="OOM_KILLED", kv_cache_dtype="auto")
    return store.get_hard_blocked_values(**KEY, field="kv_cache_dtype")


def _corrupt(store, path):
    path.write_text("{not json", encoding="utf-8")
    return store.load()["entries"]


@pytest.mark.parametrize(
    "scenario,expected",
    [
        pytest.param(_hard_check, True, id="hard-entry-blocks-the-launch"),
        pytest.param(_soft_after_hard, [("NO_ATTENTION_BACKEND", 2)],
                     id="soft-never-shadows-hard"),
        pytest.param(_bounded, 2, id="store-is-bounded"),
        pytest.param(_dropdown, {"fp8"}, id="dropdown-filters-hard-values-only"),
        pytest.param(_corrupt, [], id="corrupt-file-starts-fresh"),
    ],
)
def test_failure_memory(tmp_path, scenario, expected):
    path = tmp_path / "capability_store.json"
    store = CapabilityStore(store_path=path)
    assert scenario(store, path) == expected


def test_a_stored_hard_failure_blocks_resolve(tmp_path, tmp_path_factory, monkeypatch):
    """The launch preflight is where a HARD entry takes effect: resolve refuses
    the exact parameters that failed before, naming the signature."""
    from os_organism.EC.device_agents.app.core import resolver as resolver_module
    from os_organism.EC.device_agents.app.core.models import ResolveRequest

    from ._release_fixture import bind_generated_specs

    bind_generated_specs(tmp_path_factory, monkeypatch)
    profile_id = "vllm-nemotron-nano30b"
    monkeypatch.setattr(resolver_module.DockerInspector, "image_identity",
                        lambda self, tag: None)
    clean = resolver_module.resolve(ResolveRequest(profile_id=profile_id))
    assert clean.validated is True
    effective = clean.effective_launch.preview.effective
    field = "max_context"
    assert field in effective

    path = tmp_path / "capability_store.json"
    store = CapabilityStore(store_path=path)
    from os_organism.EC.device_agents.app.core.capability_store import RuntimeIdentity
    store.upsert_failure(
        profile=profile_id, runtime=RuntimeIdentity(image="img", image_digest=DIGEST),
        model=resolver_module.load_spec(profile_id)["profile"]["model"],
        effective_params=dict(effective), signature="NO_ATTENTION_BACKEND",
        severity="HARD", message="no backend", evidence={}, match_fields=[field],
    )
    monkeypatch.setattr(resolver_module.DockerInspector, "image_identity",
                        lambda self, tag: DIGEST)
    monkeypatch.setattr(resolver_module, "CapabilityStore", lambda: store)

    blocked = resolver_module.resolve(ResolveRequest(profile_id=profile_id))

    assert blocked.validated is False
    assert [(e.code, e.field) for e in blocked.errors] == [
        ("KNOWN_FAILURE_RUNTIME", "NO_ATTENTION_BACKEND"),
    ]


def test_the_agent_purges_once_at_startup(tmp_path, monkeypatch, caplog):
    path = tmp_path / "capability_store.json"
    _write(path, [*FALSE, GENUINE])
    monkeypatch.setattr(CapabilityStore, "_default_path", staticmethod(lambda: path))
    monkeypatch.setattr(main_module.host_facts, "start_reading", lambda: None)

    with caplog.at_level(logging.INFO, logger="spark-agent"), TestClient(main_module.app):
        pass

    entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
    assert [e["profile"] for e in entries] == ["vllm-d"]
    assert "3 false attention-backend entries purged" in caplog.text
