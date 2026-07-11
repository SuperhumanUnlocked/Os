# ---
# Header_Standard: "V1.4"
# Title: "Info Endpoint Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_info.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Tests for GET /info three-source inventory: all-present exact contract, each source absent (incl. agent_version dev fallback), malformed tolerance, env-unset, and /health left untouched."
# DocID: "da-test-info-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---
import json
from pathlib import Path

from fastapi.testclient import TestClient

from Gepetto.EC.device_agents.app import __version__ as APP_PKG_VERSION
from Gepetto.EC.device_agents.app.core import agent_info
from Gepetto.EC.device_agents.app.main import app

client = TestClient(app)

EXPECTED_KEYS = {
    "agent_version", "profile_bundle_version", "release_id", "platform",
    "target_type", "client_id", "agent_id", "device_id", "device_name",
}


def _setup_all(tmp_path, monkeypatch):
    rel = tmp_path / "release-manifest.json"
    rel.write_text(json.dumps({
        "release_id": "rel-xyz",
        "agent": {"version": "9.9.9", "platform": "linux", "target_type": "dgx_spark"},
    }), encoding="utf-8")
    monkeypatch.setattr(agent_info, "_RELEASE_MANIFEST", rel)

    scripts = tmp_path / "profiles" / "current" / "scripts"
    scripts.mkdir(parents=True)
    (tmp_path / "profiles" / "current" / "profile-manifest.json").write_text(
        json.dumps({"bundle_version": "2026.07.11.1", "min_agent_version": "1.0.0",
                    "entries": [], "files": []}), encoding="utf-8")
    monkeypatch.setenv("GEPETTO_SCRIPTS_DIR", str(scripts))

    ident = tmp_path / "identity.json"
    ident.write_text(json.dumps({
        "client_id": "internal_2", "agent_id": "a1",
        "device_id": "d1", "device_name": "spark-01",
    }), encoding="utf-8")
    monkeypatch.setenv("GEPETTO_IDENTITY_FILE", str(ident))
    return rel, scripts, ident


def test_info_all_sources(tmp_path, monkeypatch):
    _setup_all(tmp_path, monkeypatch)
    r = client.get("/info")
    assert r.status_code == 200
    d = r.json()
    assert set(d.keys()) == EXPECTED_KEYS
    assert "status" not in d
    assert d["agent_version"] == "9.9.9"
    assert d["release_id"] == "rel-xyz"
    assert d["platform"] == "linux"
    assert d["target_type"] == "dgx_spark"
    assert d["profile_bundle_version"] == "2026.07.11.1"
    assert d["client_id"] == "internal_2"
    assert d["agent_id"] == "a1"
    assert d["device_id"] == "d1"
    assert d["device_name"] == "spark-01"


def test_info_release_absent_uses_version_fallback(tmp_path, monkeypatch):
    _setup_all(tmp_path, monkeypatch)
    monkeypatch.setattr(agent_info, "_RELEASE_MANIFEST", tmp_path / "nope.json")
    d = client.get("/info").json()
    # dev fallback: code always knows its own version
    assert d["agent_version"] == APP_PKG_VERSION
    assert d["release_id"] is None
    assert d["platform"] is None
    assert d["target_type"] is None
    # other sources intact
    assert d["profile_bundle_version"] == "2026.07.11.1"
    assert d["client_id"] == "internal_2"


def test_info_profile_absent(tmp_path, monkeypatch):
    _setup_all(tmp_path, monkeypatch)
    monkeypatch.delenv("GEPETTO_SCRIPTS_DIR", raising=False)
    d = client.get("/info").json()
    assert d["profile_bundle_version"] is None
    assert d["agent_version"] == "9.9.9"        # release intact
    assert d["client_id"] == "internal_2"       # identity intact


def test_info_identity_absent(tmp_path, monkeypatch):
    _setup_all(tmp_path, monkeypatch)
    monkeypatch.delenv("GEPETTO_IDENTITY_FILE", raising=False)
    d = client.get("/info").json()
    assert d["client_id"] is None
    assert d["agent_id"] is None
    assert d["device_id"] is None
    assert d["device_name"] is None
    assert d["agent_version"] == "9.9.9"
    assert d["profile_bundle_version"] == "2026.07.11.1"


def test_info_malformed_source_yields_nulls(tmp_path, monkeypatch):
    _setup_all(tmp_path, monkeypatch)
    (tmp_path / "identity.json").write_text("{ not json", encoding="utf-8")
    r = client.get("/info")
    assert r.status_code == 200          # tolerant: no 500
    d = r.json()
    assert d["client_id"] is None        # malformed identity -> nulls
    assert d["agent_version"] == "9.9.9"  # other sources intact


def test_info_env_unset_no_500(tmp_path, monkeypatch):
    monkeypatch.delenv("GEPETTO_SCRIPTS_DIR", raising=False)
    monkeypatch.delenv("GEPETTO_IDENTITY_FILE", raising=False)
    monkeypatch.setattr(agent_info, "_RELEASE_MANIFEST", tmp_path / "absent.json")
    r = client.get("/info")
    assert r.status_code == 200
    d = r.json()
    assert d["profile_bundle_version"] is None
    assert d["client_id"] is None
    assert d["agent_version"] == APP_PKG_VERSION  # fallback still present


def test_health_unchanged():
    r = client.get("/health")
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "healthy"
    assert set(d.keys()) == {"status", "version", "specs_path", "specs_count"}
