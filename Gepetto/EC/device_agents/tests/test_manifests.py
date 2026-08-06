# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Deploy Manifest Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_manifests.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Unit tests for deploy manifest models and validators (pairing, sha256, min-agent SemVer), plus a real-target pairing check against targets/dgx_spark."
# DocID: "da-test-manifests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
from pathlib import Path

import pytest

from Gepetto.EC.device_agents.deploy.manifests import (
    ManifestValidationError,
    ProfileManifest,
    ReleaseManifest,
    check_min_agent_version,
    compute_hashes,
    validate_pairing,
    verify_hashes,
)

# device_agents package root (tests/ -> device_agents)
DA_ROOT = Path(__file__).resolve().parents[1]


# === Fixtures / helpers ===

def _make_spec(specs_dir: Path, name: str, script_name: str) -> None:
    specs_dir.mkdir(parents=True, exist_ok=True)
    (specs_dir / f"{name}.yaml").write_text(
        f"profile:\n  id: {name}\nexec_template:\n  script_name: {script_name}\n",
        encoding="utf-8",
    )


def _make_script(scripts_dir: Path, name: str) -> None:
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (scripts_dir / name).write_text("#!/bin/bash\n", encoding="utf-8")


def _pair_dirs(tmp_path: Path):
    return tmp_path / "specs", tmp_path / "scripts"


# === Model round-trips ===

def test_release_manifest_roundtrip():
    d = {
        "release_id": "rel-2026-07-11",
        "agent": {"version": "1.2.0", "platform": "linux", "target_type": "dgx_spark"},
        "files": [{"path": "app/main.py", "sha256": "ab" * 32}],
    }
    # source is additive-optional (AP-6): absent in the input, None in the model.
    assert ReleaseManifest(**d).model_dump() == {**d, "source": None}


def test_profile_manifest_roundtrip():
    d = {
        "bundle_version": "3.1.0",
        "min_agent_version": "1.2.0",
        "entries": [
            {
                "profile_id": "vllm-qwen32b-fp4",
                "spec": "vllm-qwen32b-fp4.yaml",
                "start_script": "vllm_qwen32b_start.sh",
                "stop_script": "vllm_stop.sh",
            }
        ],
        "files": [{"path": "specs/vllm-qwen32b-fp4.yaml", "sha256": "cd" * 32}],
    }
    assert ProfileManifest(**d).model_dump() == d


# === Pairing ===

def test_pairing_happy_path(tmp_path):
    specs, scripts = _pair_dirs(tmp_path)
    _make_spec(specs, "vllm-a", "vllm_a_start.sh")
    _make_spec(specs, "trt-b", "trt_b_start.sh")
    _make_script(scripts, "vllm_a_start.sh")
    _make_script(scripts, "trt_b_start.sh")
    _make_script(scripts, "vllm_stop.sh")
    _make_script(scripts, "trt_stop.sh")
    assert validate_pairing(specs, scripts) == []


def test_pairing_orphan_spec(tmp_path):
    specs, scripts = _pair_dirs(tmp_path)
    _make_spec(specs, "vllm-a", "vllm_a_start.sh")  # start script never created
    _make_script(scripts, "vllm_stop.sh")
    errors = validate_pairing(specs, scripts)
    assert any("references missing start script" in e for e in errors)


def test_pairing_orphan_script(tmp_path):
    specs, scripts = _pair_dirs(tmp_path)
    _make_spec(specs, "vllm-a", "vllm_a_start.sh")
    _make_script(scripts, "vllm_a_start.sh")
    _make_script(scripts, "vllm_b_start.sh")  # unreferenced
    _make_script(scripts, "vllm_stop.sh")
    errors = validate_pairing(specs, scripts)
    assert any("not referenced by any spec" in e and "vllm_b_start.sh" in e for e in errors)


def test_pairing_missing_family_stop(tmp_path):
    specs, scripts = _pair_dirs(tmp_path)
    _make_spec(specs, "vllm-a", "vllm_a_start.sh")
    _make_script(scripts, "vllm_a_start.sh")  # no vllm_stop.sh
    errors = validate_pairing(specs, scripts)
    assert any("vllm_stop.sh" in e for e in errors)


def test_pairing_real_target():
    # IST anchor: the shipped dgx_spark bundle must be internally consistent.
    specs = DA_ROOT / "targets" / "dgx_spark" / "specs"
    scripts = DA_ROOT / "targets" / "dgx_spark" / "scripts"
    assert validate_pairing(specs, scripts) == []


# === Hashes ===

def _release(entries):
    return ReleaseManifest(
        release_id="r", agent={"version": "1.0.0", "platform": "linux", "target_type": "dgx_spark"}, files=entries
    )


def test_hashes_verify_match(tmp_path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("beta", encoding="utf-8")
    entries = compute_hashes(tmp_path)
    assert {e.path for e in entries} == {"a.txt", "sub/b.txt"}
    assert verify_hashes(_release(entries), tmp_path) == []


def test_hashes_detect_mismatch(tmp_path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    manifest = _release(compute_hashes(tmp_path))
    (tmp_path / "a.txt").write_text("tampered", encoding="utf-8")
    errors = verify_hashes(manifest, tmp_path)
    assert any("sha256 mismatch" in e and "a.txt" in e for e in errors)


def test_hashes_detect_missing(tmp_path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    manifest = _release(compute_hashes(tmp_path))
    (tmp_path / "a.txt").unlink()
    errors = verify_hashes(manifest, tmp_path)
    assert any("missing file" in e and "a.txt" in e for e in errors)


# === Min agent version (SemVer, parsed) ===

def _pm(min_version):
    return ProfileManifest(bundle_version="1.0.0", min_agent_version=min_version, entries=[], files=[])


def test_version_ten_beats_nine():
    # lexicographic compare would wrongly rank "1.10.0" < "1.9.0"
    assert check_min_agent_version(_pm("1.9.0"), "1.10.0") is True


def test_version_equal_passes():
    assert check_min_agent_version(_pm("1.9.0"), "1.9.0") is True


def test_version_below_min_rejected():
    assert check_min_agent_version(_pm("2.0.0"), "1.9.0") is False


def test_version_non_semver_raises():
    with pytest.raises(ManifestValidationError):
        check_min_agent_version(_pm("1.0.0"), "not-a-version")
    with pytest.raises(ManifestValidationError):
        check_min_agent_version(_pm("bogus"), "1.0.0")
