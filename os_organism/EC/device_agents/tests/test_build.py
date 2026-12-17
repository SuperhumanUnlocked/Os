import datetime
import json
import tarfile
from pathlib import Path

import pytest
import yaml

from os_organism.EC.device_agents.app import __version__
from os_organism.EC.device_agents.deploy import build, ops
from os_organism.EC.device_agents.deploy.__main__ import main as deploy_main
from os_organism.EC.device_agents.deploy.manifests import (
    DEFAULT_MIN_AGENT_VERSION,
    ProfileManifest,
    ReleaseManifest,
    verify_hashes,
)

from ._release_fixture import CLIENT_ID, write_release

FIXED_DAY = datetime.date(2026, 7, 11)


@pytest.fixture
def release_dir(tmp_path):
    """A generated release directory: the build input for both bundle kinds."""
    return write_release(tmp_path / "release")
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


def _release_truth(release_dir):
    """Expected entries and packaged paths for a generated release.

    Derived from the release itself, so this states the specs->bundle mapping
    (flat in, specs/ + scripts/ out; llmargs travels with the scripts) rather
    than restating build.py's implementation.
    """
    entries = []
    files = set()
    for path in sorted(Path(release_dir).iterdir()):
        name = path.name
        if name.endswith(".llmargs.yaml") or name.endswith(".sh"):
            files.add(f"scripts/{name}")
            continue
        files.add(f"specs/{name}")
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        start_script = spec["exec_template"]["script_name"]
        container = start_script[: -len("_start.sh")]
        family = container.split("_")[0]
        config = f"{container}.llmargs.yaml"
        entries.append(
            {
                "profile_id": spec["profile"]["id"],
                "spec": name,
                "start_script": start_script,
                "stop_script": f"{family}_stop.sh",
                "config": config if (Path(release_dir) / config).is_file() else None,
            }
        )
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

def test_build_and_verify(tmp_path, release_dir):
    out = tmp_path / "bundle.tar.gz"
    summary = build.build_bundle(
        "dgx_spark", out, profiles_dir=release_dir, client_id=CLIENT_ID,
        today=FIXED_DAY,
    )
    assert out.exists()

    dest = _extract(out, tmp_path / "x")
    rel, pm = _load_manifests(dest)

    # release_id names the AGENT alone: version + agent_payload_id prefix, and
    # nothing about profiles. That is the whole point of the split.
    assert rel.release_id == summary["release_id"]
    assert rel.release_id == f"agent-{__version__}-{rel.agent_payload_id[:12]}"
    assert "profiles" not in rel.release_id
    assert rel.agent.platform == "linux"
    assert rel.agent.target_type == "dgx_spark"

    # The profile manifest carries its own identity and the client it is for.
    assert pm.profile_bundle_id == summary["profile_bundle_id"]
    assert len(pm.profile_bundle_id) == 64
    assert pm.client_id == CLIENT_ID

    expected_entries, expected_files = _release_truth(release_dir)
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

def _broken_release(root):
    """A release whose spec references a start script that does not exist."""
    root.mkdir(parents=True)
    (root / "vllm-x.yaml").write_text(
        "profile:\n  id: vllm-x\nexec_template:\n  script_name: vllm_x_start.sh\n",
        encoding="utf-8",
    )
    return root


def test_build_refuses_on_pairing_failure(tmp_path):
    out = tmp_path / "out.tar.gz"
    with pytest.raises(build.BuildError) as ei:
        build.build_bundle(
            "dgx_spark", out,
            profiles_dir=_broken_release(tmp_path / "rel"), client_id=CLIENT_ID,
        )
    assert any("missing start script" in e for e in ei.value.errors)
    assert not out.exists()  # refused before any archive is written


def test_build_refuses_an_unrecognised_release_artefact(tmp_path, release_dir):
    (release_dir / "notes.txt").write_text("stray", encoding="utf-8")
    with pytest.raises(build.BuildError) as ei:
        build.build_bundle(
            "dgx_spark", tmp_path / "o.tar.gz",
            profiles_dir=release_dir, client_id=CLIENT_ID,
        )
    assert any("notes.txt" in e for e in ei.value.errors)


def test_cli_build_refusal_exit_code(tmp_path):
    rc = deploy_main([
        "build", "--target-type", "dgx_spark",
        "--profiles-dir", str(_broken_release(tmp_path / "rel")),
        "--client-id", CLIENT_ID,
        "--output", str(tmp_path / "o.tar.gz"),
    ])
    assert rc == 1


# === Version sources ===

def test_version_defaults(tmp_path, release_dir):
    summary = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz", profiles_dir=release_dir,
        client_id=CLIENT_ID, today=FIXED_DAY,
    )
    assert summary["bundle_version"] == "2026.07.11.1"
    assert summary["agent_version"] == __version__
    # A FULL bundle ships the agent it was built with, so its floor is that
    # agent (build.py:286) — self-consistent, and it moves with __version__.
    # The DEFAULT_MIN_AGENT_VERSION floor is the profiles-only one, and it is
    # deliberately NOT the paired agent: see test_profiles_bundle_round_trip,
    # which still asserts 1.0.8 because profiles do not require a 1.0.9 agent.
    assert summary["min_agent_version"] == __version__
    assert DEFAULT_MIN_AGENT_VERSION == "1.0.8"


def test_version_overrides(tmp_path, release_dir):
    summary = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz", profiles_dir=release_dir,
        client_id=CLIENT_ID,
        bundle_version="9.9.9", min_agent_version="2.0.0", today=FIXED_DAY,
    )
    assert summary["bundle_version"] == "9.9.9"
    assert summary["min_agent_version"] == "2.0.0"


# === Split identity (BL-050 AP-4) ===

def test_bundle_version_does_not_move_either_identity(tmp_path, release_dir):
    """bundle_version is metadata. A rebuild on another day, or with an
    explicit override, must leave both content identities exactly where they
    were — otherwise the calendar would forge a profile change."""
    common = dict(profiles_dir=release_dir, client_id=CLIENT_ID)
    a = build.build_bundle("dgx_spark", tmp_path / "a.tar.gz", today=FIXED_DAY, **common)
    b = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz", bundle_version="9.9.9",
        today=datetime.date(2027, 1, 1), **common,
    )
    assert a["bundle_version"] != b["bundle_version"]
    assert a["profile_bundle_id"] == b["profile_bundle_id"]
    assert a["agent_payload_id"] == b["agent_payload_id"]
    assert a["release_id"] == b["release_id"]


def test_one_changed_byte_moves_the_profile_identity(tmp_path, release_dir):
    common = dict(client_id=CLIENT_ID, today=FIXED_DAY)
    before = build.build_bundle(
        "dgx_spark", tmp_path / "a.tar.gz", profiles_dir=release_dir, **common,
    )
    start = next(release_dir.glob("*_start.sh"))
    start.write_text(
        start.read_text(encoding="utf-8") + "#\n", encoding="utf-8", newline="\n",
    )
    after = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz", profiles_dir=release_dir, **common,
    )
    assert before["profile_bundle_id"] != after["profile_bundle_id"]
    # The agent payload did not change, so its identity must not move either.
    assert before["agent_payload_id"] == after["agent_payload_id"]
    assert before["release_id"] == after["release_id"]


def test_identical_releases_produce_identical_identities(tmp_path):
    common = dict(client_id=CLIENT_ID, today=FIXED_DAY)
    one = build.build_bundle(
        "dgx_spark", tmp_path / "a.tar.gz",
        profiles_dir=write_release(tmp_path / "r1"), **common,
    )
    two = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz",
        profiles_dir=write_release(tmp_path / "r2"), **common,
    )
    assert one["profile_bundle_id"] == two["profile_bundle_id"]
    assert one["agent_payload_id"] == two["agent_payload_id"]


def test_generator_and_builder_agree_on_the_profile_identity(tmp_path, release_dir):
    """The id the generator reports for a release is the id the builder stamps
    into the manifest. If these ever diverge, nothing downstream can tell which
    profile set is deployed."""
    from os_organism.EC.device_agents.deploy.manifests import compute_profile_bundle_id

    summary = build.build_bundle(
        "dgx_spark", tmp_path / "b.tar.gz", profiles_dir=release_dir,
        client_id=CLIENT_ID, today=FIXED_DAY,
    )
    assert summary["profile_bundle_id"] == compute_profile_bundle_id(release_dir)


# === Profiles-only bundle ===

def test_profiles_bundle_round_trip(tmp_path, release_dir):
    out = build.build_profiles_bundle(
        release_dir, CLIENT_ID, tmp_path / "p.tar.gz", today=FIXED_DAY,
    )
    dest = _extract(out, tmp_path / "x")

    # No agent part at all — that is what makes it profiles-only.
    assert not (dest / "agent").exists()
    assert {p.name for p in dest.iterdir()} == {
        "profiles", "activate.sh", "bundle_verify.py"
    }

    pm = ProfileManifest(
        **json.loads((dest / "profiles" / "profile-manifest.json").read_text(encoding="utf-8"))
    )
    expected_entries, expected_files = _release_truth(release_dir)
    packaged = {
        path.relative_to(dest / "profiles").as_posix()
        for path in (dest / "profiles").rglob("*")
        if path.is_file() and path.name != "profile-manifest.json"
    }
    assert [e.model_dump() for e in pm.entries] == expected_entries
    assert {e.path for e in pm.files} == expected_files == packaged
    assert verify_hashes(pm, dest / "profiles") == []
    assert pm.client_id == CLIENT_ID
    assert pm.min_agent_version == "1.0.8"


def test_profiles_bundle_shares_the_full_bundle_identity(tmp_path, release_dir):
    """Same release, either bundle kind, same profile_bundle_id — so a
    profiles-only deploy is recognisably the same profile set as the full one."""
    full = build.build_bundle(
        "dgx_spark", tmp_path / "f.tar.gz", profiles_dir=release_dir,
        client_id=CLIENT_ID, today=FIXED_DAY,
    )
    out = build.build_profiles_bundle(
        release_dir, CLIENT_ID, tmp_path / "p.tar.gz", today=FIXED_DAY,
    )
    assert ops.read_bundle_ids(out) == (None, full["profile_bundle_id"])
    assert ops.read_bundle_ids(tmp_path / "f.tar.gz") == (
        full["release_id"], full["profile_bundle_id"],
    )


def test_cli_builds_a_profiles_bundle(tmp_path, release_dir, capsys):
    out = tmp_path / "p.tar.gz"
    rc = deploy_main([
        "build", "--kind", "profiles",
        "--profiles-dir", str(release_dir),
        "--client-id", CLIENT_ID,
        "--output", str(out),
    ])
    assert rc == 0
    assert out.is_file()
    assert json.loads(capsys.readouterr().out)["kind"] == "profiles"


# === Determinism (manifest file lists, not archive bytes) ===

def test_determinism_manifest_files(tmp_path, release_dir):
    o1, o2 = tmp_path / "b1.tar.gz", tmp_path / "b2.tar.gz"
    common = dict(profiles_dir=release_dir, client_id=CLIENT_ID, today=FIXED_DAY)
    build.build_bundle("dgx_spark", o1, **common)
    build.build_bundle("dgx_spark", o2, **common)
    rel1, pm1 = _load_manifests(_extract(o1, tmp_path / "d1"))
    rel2, pm2 = _load_manifests(_extract(o2, tmp_path / "d2"))

    assert [f.model_dump() for f in pm1.files] == [f.model_dump() for f in pm2.files]
    assert [f.model_dump() for f in rel1.files] == [f.model_dump() for f in rel2.files]


_CRLF = b"\x0d\x0a"


def test_bundled_shell_scripts_are_lf(tmp_path, release_dir):
    """Every .sh in a bundle must use LF.

    .gitattributes forces LF on checkout, but the build copies WORKING-COPY
    bytes: any tool that rewrites a script with CRLF between checkout and build
    ships it, and the device's bash fails on the CR with a syntax error that
    names the wrong line. Cheap to assert here, expensive to diagnose there.
    """
    out = tmp_path / "b.tar.gz"
    build.build_bundle(
        "dgx_spark", out, profiles_dir=release_dir, client_id=CLIENT_ID,
        today=FIXED_DAY,
    )
    with tarfile.open(out, "r:gz") as tar:
        scripts = [n for n in tar.getnames() if n.endswith(".sh")]
        assert scripts, "a bundle with no shell scripts would make this vacuous"
        offenders = [
            name for name in scripts
            if _CRLF in tar.extractfile(name).read()
        ]
    assert offenders == []


# === BL-149 AP-3: the target manifest is read strictly ===

def test_build_refuses_a_duplicate_key_in_the_target_manifest(tmp_path, monkeypatch):
    """Owner semantics: raise, before anything is staged or written.

    `platform` and `target_type` are copied straight into the emitted
    `ReleaseManifest`, so a silently overridden value would leave the repository
    inside a release artefact.
    """
    from yaml.constructor import ConstructorError

    tt = tmp_path / "targets" / "dgx_spark"
    tt.mkdir(parents=True)
    (tt / "manifest.yaml").write_text(
        "platform: linux\nplatform: windows\ntarget_type: dgx_spark\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(build, "_DA_ROOT", tmp_path)

    out = tmp_path / "bundle.tar.gz"
    with pytest.raises(ConstructorError, match="duplicate key 'platform'"):
        build.build_bundle(
            "dgx_spark", out,
            profiles_dir=tmp_path / "rel", client_id=CLIENT_ID, today=FIXED_DAY,
        )
    assert not out.exists()  # refused before any archive is written


@pytest.mark.parametrize("metadata", ["composition: null", "composition: {}", "composition: 0",
                                      "composition: []", "composition: false", "composition: 1\n  composition: null"])
def test_both_builders_refuse_markerless_composition(tmp_path, release_dir, metadata):
    spec = release_dir / "vllm-beta.yaml"
    with spec.open("a", encoding="utf8") as stream:
        stream.write("metadata:\n  " + metadata + "\n")
    out = tmp_path / "refused.tar.gz"
    with pytest.raises(build.BuildError, match="composition"):
        build.build_profiles_bundle(release_dir, CLIENT_ID, out)
    with pytest.raises(build.BuildError, match="composition"):
        build.build_bundle("dgx_spark", out, profiles_dir=release_dir, client_id=CLIENT_ID)
    assert not out.exists()
