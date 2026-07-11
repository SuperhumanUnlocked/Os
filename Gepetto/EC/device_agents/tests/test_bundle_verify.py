# ---
# Header_Standard: "V1.4"
# Title: "Bundle Verifier Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_bundle_verify.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Windows-runnable tests for the stdlib-only bundle verifier: sha256 pass/tamper/missing, minimal-SemVer compare (incl. 1.10.0>1.9.0) + malformed, and mocked health polling."
# DocID: "da-test-bundle-verify-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
import hashlib
import json

import pytest

from Gepetto.EC.device_agents.deploy.remote import bundle_verify as bv


def _write(path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _make_bundle(root):
    agent, profiles = root / "agent", root / "profiles"
    ha = _write(agent / "app" / "main.py", b"print('hi')\n")
    hp = _write(profiles / "scripts" / "x_start.sh", b"#!/bin/bash\n")
    (agent / "release-manifest.json").write_text(json.dumps({
        "release_id": "agent-1.0.0_profiles-2026.07.11.1",
        "agent": {"version": "1.0.0", "platform": "linux", "target_type": "dgx_spark"},
        "files": [{"path": "app/main.py", "sha256": ha}],
    }), encoding="utf-8")
    (profiles / "profile-manifest.json").write_text(json.dumps({
        "bundle_version": "2026.07.11.1", "min_agent_version": "1.0.0",
        "entries": [], "files": [{"path": "scripts/x_start.sh", "sha256": hp}],
    }), encoding="utf-8")
    return root


# === sha256 verification ===

def test_verify_pass(tmp_path):
    assert bv.verify_bundle(_make_bundle(tmp_path / "b")) == []


def test_verify_detects_tamper(tmp_path):
    b = _make_bundle(tmp_path / "b")
    (b / "agent" / "app" / "main.py").write_bytes(b"tampered\n")
    assert any("sha256 mismatch" in e for e in bv.verify_bundle(b))


def test_verify_detects_missing(tmp_path):
    b = _make_bundle(tmp_path / "b")
    (b / "profiles" / "scripts" / "x_start.sh").unlink()
    assert any("missing file" in e for e in bv.verify_bundle(b))


def test_cli_verify_exit_codes(tmp_path):
    b = _make_bundle(tmp_path / "b")
    assert bv.main(["verify", "--bundle", str(b)]) == 0
    (b / "agent" / "app" / "main.py").write_bytes(b"x")
    assert bv.main(["verify", "--bundle", str(b)]) == 1


# === minimal SemVer ===

def test_version_ten_beats_nine():
    assert bv.version_ge("1.10.0", "1.9.0") is True


def test_version_equal_passes():
    assert bv.version_ge("1.0.0", "1.0.0") is True


def test_version_below_min_rejected():
    assert bv.version_ge("1.8.0", "1.9.0") is False


def test_version_malformed_raises():
    with pytest.raises(ValueError):
        bv.parse_version("1.x.0")


def test_check_version_reads_manifest(tmp_path):
    b = _make_bundle(tmp_path / "b")  # min_agent_version = 1.0.0
    assert bv.check_version(b, "1.10.0") is True
    assert bv.check_version(b, "0.9.0") is False


def test_cli_check_version_exit_codes(tmp_path):
    b = _make_bundle(tmp_path / "b")
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "1.0.0"]) == 0
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "0.1.0"]) == 1
    assert bv.main(["check-version", "--bundle", str(b), "--agent-version", "bad"]) == 2


# === health polling (mocked opener; zero real I/O) ===

class _FakeResp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_wait_health_success():
    def opener(url, timeout=5):
        return _FakeResp(200)

    assert bv.wait_health("http://x", timeout=1.0, opener=opener) is True


def test_wait_health_timeout():
    def opener(url, timeout=5):
        raise OSError("connection refused")

    assert bv.wait_health("http://x", timeout=0.0, interval=0.01, opener=opener) is False
