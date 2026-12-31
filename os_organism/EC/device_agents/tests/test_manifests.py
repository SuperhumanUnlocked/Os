from pathlib import Path

import pytest

from os_organism.EC.device_agents.app import __version__
from os_organism.EC.device_agents.deploy.manifests import (
    DEFAULT_MIN_AGENT_VERSION,
    ManifestValidationError,
    ProfileManifest,
    ReleaseManifest,
    check_min_agent_version,
    compute_hashes,
    content_id,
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

@pytest.mark.tier_b
def test_release_manifest_roundtrip():
    d = {
        "release_id": "rel-2026-07-11",
        "agent": {"version": "1.2.0", "platform": "linux", "target_type": "dgx_spark"},
        "files": [{"path": "app/main.py", "sha256": "ab" * 32}],
    }
    # source (AP-6) and agent_payload_id (BL-050 AP-4) are additive-optional:
    # absent in the input, None in the model, so a manifest already installed on
    # a device keeps parsing after either field was introduced.
    assert ReleaseManifest(**d).model_dump() == {
        **d, "source": None, "agent_payload_id": None,
    }


@pytest.mark.tier_b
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
    # config / profile_bundle_id / client_id are additive-optional for the same
    # reason: a profile manifest written before BL-050 AP-4 must keep parsing.
    dumped = ProfileManifest(**d).model_dump()
    assert dumped == {
        **d,
        "entries": [{**d["entries"][0], "config": None}],
        "profile_bundle_id": None,
        "client_id": None,
    }


def test_profile_manifest_defaults_min_agent_version():
    pm = ProfileManifest(bundle_version="3.1.0", entries=[], files=[])
    assert pm.min_agent_version == DEFAULT_MIN_AGENT_VERSION == __version__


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


def test_pairing_accepts_a_generated_release(tmp_path):
    """IST anchor, moved to its new source.

    There is no checked-in target bundle to anchor against any more (BL-050
    AP-4): what must be internally consistent is whatever the generator emits,
    so the anchor is a staged generated release rather than a hand-maintained
    directory that could only drift from the Registry rows behind it.
    """
    from os_organism.EC.device_agents.deploy.build import _stage_release

    from ._release_fixture import write_release

    specs, scripts = _stage_release(
        write_release(tmp_path / "release"), tmp_path / "staged"
    )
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


def test_content_id_ignores_entry_order_but_not_bytes():
    """Bundle identity is compared across machines whose file walks differ in
    order; only the (path, bytes) set may move it."""
    entries = [("b.txt", b"beta"), ("a.txt", b"alpha"), ("sub/c.txt", b"gamma")]
    assert content_id(entries) == content_id(list(reversed(entries)))
    assert content_id(entries) != content_id(
        [("b.txt", b"beta"), ("a.txt", b"alphA"), ("sub/c.txt", b"gamma")]
    )


def test_hashes_detect_missing(tmp_path):
    (tmp_path / "a.txt").write_text("alpha", encoding="utf-8")
    manifest = _release(compute_hashes(tmp_path))
    (tmp_path / "a.txt").unlink()
    errors = verify_hashes(manifest, tmp_path)
    assert any("missing file" in e and "a.txt" in e for e in errors)


# === Min agent version (SemVer, parsed) ===

def _pm(min_version):
    return ProfileManifest(bundle_version="1.0.0", min_agent_version=min_version, entries=[], files=[])


# A lexicographic compare would wrongly rank "1.10.0" < "1.9.0".
@pytest.mark.parametrize("minimum, agent, expected", [
    ("1.9.0", "1.10.0", True),
    ("1.9.0", "1.9.0", True),
    ("2.0.0", "1.9.0", False),
], ids=["ten-beats-nine", "equal", "below"])
def test_version_ten_beats_nine(minimum, agent, expected):
    assert check_min_agent_version(_pm(minimum), agent) is expected


def test_version_non_semver_raises():
    with pytest.raises(ManifestValidationError):
        check_min_agent_version(_pm("1.0.0"), "not-a-version")
    with pytest.raises(ManifestValidationError):
        check_min_agent_version(_pm("bogus"), "1.0.0")


@pytest.mark.parametrize("paths", [
    ["../escape"], ["/root"], ["a//b"], ["a/./b"], ["a\\b"], ["C:stream"], ["NUL.txt"],
    ["a."], ["A/x", "a/y"], ["A", "a"], ["a", "a"], ["a", "a/b"], ["b", "a"], [],
])
def test_external_member_set_must_be_portable_and_exact(paths):
    from os_organism.EC.device_agents.deploy.manifests import canonical_asset_manifest

    with pytest.raises(ValueError):
        canonical_asset_manifest({
            "version": 1, "mount_key": "model", "kind": "model_view",
            "sources": {"fixture": "a" * 40}, "recipe_sha256": None,
            "members": [{"path": path, "length": 1, "sha256": "sha256:" + "a" * 64} for path in paths],
        })
