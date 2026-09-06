# ---
# Header_Standard: "V1.4"
# Title: "Device Agent Bundle Build Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.DeviceAgents"
# FilePath: "Gepetto/EC/device_agents/tests/test_build.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Review"
# Status: "Active"
# Summary: "Tests for the deploy build subcommand: real-target build + hash verification, pairing-gate refusal (fake target), version defaults/overrides, manifest determinism, and AP-5 stub refusal."
# DocID: "da-test-build-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.DeviceAgents"
# DependsOn:
#   - "pip:pytest"
# ---
import datetime
import json
import tarfile
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.device_agents.deploy import build
from Gepetto.EC.device_agents.deploy.__main__ import main as deploy_main
from Gepetto.EC.device_agents.deploy.manifests import (
    ProfileManifest,
    ReleaseManifest,
    verify_hashes,
)

FIXED_DAY = datetime.date(2026, 7, 11)
DEVICE_AGENT_ROOT = Path(__file__).resolve().parents[1]


def _extract(bundle_path, dest):
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle_path, "r:gz") as tar:
        tar.extractall(dest)
    return dest


def _load_manifests(dest):
    rel = ReleaseManifest(**json.loads((dest / "agent" / "release-manifest.json").read_text(encoding="utf-8")))
    pm = ProfileManifest(**json.loads((dest / "profiles" / "profile-manifest.json").read_text(encoding="utf-8")))
    return rel, pm


def _target_profile_truth(target_type):
    """Derive expected entries and files from checked-in target inputs."""
    target = DEVICE_AGENT_ROOT / "targets" / target_type
    entries = []
    for spec_path in sorted((target / "specs").glob("*.yaml")):
        spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        start_script = spec["exec_template"]["script_name"]
        runtime_family = start_script.split("_", maxsplit=1)[0]
        entries.append(
            {
                "profile_id": spec["profile"]["id"],
                "spec": spec_path.name,
                "start_script": start_script,
                "stop_script": f"{runtime_family}_stop.sh",
            }
        )
    files = {
        path.relative_to(target).as_posix()
        for directory in (target / "specs", target / "scripts")
        for path in directory.rglob("*")
        if path.is_file()
    }
    return sorted(entries, key=lambda entry: entry["profile_id"]), files


def _fake_broken_target(root):
    # spec references a start script that does not exist -> pairing error.
    tt = root / "targets" / "dgx_spark"
    (tt / "specs").mkdir(parents=True)
    (tt / "scripts").mkdir(parents=True)
    (tt / "specs" / "vllm-x.yaml").write_text(
        "profile:\n  id: vllm-x\nexec_template:\n  script_name: vllm_x_start.sh\n",
        encoding="utf-8",
    )
    (tt / "manifest.yaml").write_text("platform: linux\ntarget_type: dgx_spark\n", encoding="utf-8")


# === Real-target build + verification ===

def test_build_and_verify(tmp_path):
    out = tmp_path / "bundle.tar.gz"
    summary = build.build_bundle("dgx_spark", out, today=FIXED_DAY)
    assert out.exists()

    dest = _extract(out, tmp_path / "x")
    rel, pm = _load_manifests(dest)

    assert rel.release_id == summary["release_id"] == "agent-1.0.7_profiles-2026.07.11.1"
    assert rel.agent.platform == "linux"
    assert rel.agent.target_type == "dgx_spark"

    expected_entries, expected_files = _target_profile_truth("dgx_spark")
    manifest_entries = [entry.model_dump() for entry in pm.entries]
    manifest_files = {entry.path for entry in pm.files}
    packaged_files = {
        path.relative_to(dest / "profiles").as_posix()
        for path in (dest / "profiles").rglob("*")
        if path.is_file() and path.name != "profile-manifest.json"
    }
    assert manifest_entries == expected_entries
    assert manifest_files == expected_files
    assert packaged_files == expected_files
    assert summary["file_counts"]["profiles"] == len(expected_files)

    # Both manifests verify against their extracted parts.
    assert verify_hashes(rel, dest / "agent") == []
    assert verify_hashes(pm, dest / "profiles") == []

    # Deployed-context guard (F3): agent/ top-level is EXACTLY the runtime payload.
    # On device the agent root is sys.path[0], so ANY extra root sibling becomes a
    # top-level package (shadows stdlib / breaks relative imports). platform/ now
    # travels inside app/, so it must NOT appear here.
    assert {p.name for p in (dest / "agent").iterdir()} == {
        "app", "pyproject.toml", "uv.lock", ".python-version", "release-manifest.json"
    }
    assert (dest / "agent" / "app" / "platform" / "linux").is_dir()  # seam rode inside app/
    assert not list((dest / "agent").rglob("__pycache__"))

    # AP-4b: activation tooling shipped at the bundle root, .sh exec bit set.
    assert (dest / "activate.sh").is_file()
    assert (dest / "bundle_verify.py").is_file()
    with tarfile.open(out, "r:gz") as tar:
        assert tar.getmember("activate.sh").mode == 0o755


# === Pairing gate refusal ===

def test_build_refuses_on_pairing_failure(tmp_path, monkeypatch):
    root = tmp_path / "fakeroot"
    _fake_broken_target(root)
    monkeypatch.setattr(build, "_DA_ROOT", root)

    out = tmp_path / "out.tar.gz"
    with pytest.raises(build.BuildError) as ei:
        build.build_bundle("dgx_spark", out)
    assert any("missing start script" in e for e in ei.value.errors)
    assert not out.exists()  # refused before any archive is written


def test_cli_build_refusal_exit_code(tmp_path, monkeypatch):
    root = tmp_path / "fakeroot"
    _fake_broken_target(root)
    monkeypatch.setattr(build, "_DA_ROOT", root)

    rc = deploy_main(["build", "--target-type", "dgx_spark", "--output", str(tmp_path / "o.tar.gz")])
    assert rc == 1


# === Version sources ===

def test_version_defaults(tmp_path):
    summary = build.build_bundle("dgx_spark", tmp_path / "b.tar.gz", today=FIXED_DAY)
    assert summary["bundle_version"] == "2026.07.11.1"
    assert summary["agent_version"] == "1.0.7"
    assert summary["min_agent_version"] == "1.0.7"  # floor defaults to paired agent


def test_version_overrides(tmp_path):
    summary = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz",
        bundle_version="9.9.9", min_agent_version="2.0.0", today=FIXED_DAY,
    )
    assert summary["bundle_version"] == "9.9.9"
    assert summary["min_agent_version"] == "2.0.0"
    assert summary["release_id"] == "agent-1.0.7_profiles-9.9.9"


# === Determinism (manifest file lists, not archive bytes) ===

def test_determinism_manifest_files(tmp_path):
    o1, o2 = tmp_path / "b1.tar.gz", tmp_path / "b2.tar.gz"
    build.build_bundle("dgx_spark", o1, today=FIXED_DAY)
    build.build_bundle("dgx_spark", o2, today=FIXED_DAY)
    rel1, pm1 = _load_manifests(_extract(o1, tmp_path / "d1"))
    rel2, pm2 = _load_manifests(_extract(o2, tmp_path / "d2"))

    assert [f.model_dump() for f in pm1.files] == [f.model_dump() for f in pm2.files]
    assert [f.model_dump() for f in rel1.files] == [f.model_dump() for f in rel2.files]
