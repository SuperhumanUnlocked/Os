import asyncio
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Barrier

import pytest
import yaml

from os_organism.EC.device_agents.app import __version__
from os_organism.EC.device_agents.app.core import profile_inventory, spec_loader
from os_organism.EC.device_agents.app.core import resolver as hs
from os_organism.EC.device_agents.app.platform.linux import container_inspector
from os_organism.EC.device_agents.deploy import build, ops
from os_organism.EC.device_agents.deploy.__main__ import main as deploy_main
from os_organism.EC.device_agents.deploy.manifests import (
    DEFAULT_MIN_AGENT_VERSION,
    ProfileManifest,
    ReleaseManifest,
    canonical_asset_manifest,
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
    assert summary["min_agent_version"] == DEFAULT_MIN_AGENT_VERSION == __version__


def test_host_return_archive(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from os_organism.E3.devtools import release_return
    from os_organism.EC.device_agents.deploy import _return
    from os_organism.EC.registry.generator import generate_client_release

    from ._release_fixture import baseline_instances

    dist = tmp_path / "dist"
    dist.mkdir()
    archive = dist / "initial.tar.gz"
    generated = tmp_path / "generated"
    assert generate_client_release(baseline_instances(), generated, client_id=CLIENT_ID).ok
    info = build.build_bundle("dgx_spark", archive, profiles_dir=generated, client_id=CLIENT_ID)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    payload, bundle = info["agent_payload_id"], info["profile_bundle_id"]
    machine = SimpleNamespace(client_id=CLIENT_ID)
    root = DEVICE_AGENT_ROOT.parents[2]
    identity = SimpleNamespace(layout=SimpleNamespace(package="os_organism"), commit="1" * 40, rehearsal=False)
    monkeypatch.setattr("os_organism.persistence.state_root.release_identity", lambda root: identity)
    proof = release_return.prove(root, tmp_path, machine, archive, digest, payload, bundle)
    assert all(entry["model"] and entry["image"] for entry in proof["dependencies"].values())
    assert set(proof["dependencies"]) == {r.runtime_profile_id for r in baseline_instances()
                                          if r.client_id == CLIENT_ID and r.runtime != "ollama"}
    kept = _return.retain(dist, "host-v1", archive.read_bytes(), digest)
    archive.write_bytes(b"rotated")
    original = kept.read_bytes()
    for bad in ((digest, "0" * 64, bundle), (digest, payload, "0" * 64), ("0" * 64, payload, bundle)):
        with pytest.raises(ValueError):
            _return.verify(original, bad[0], CLIENT_ID, *bad[1:])
    # A legacy archive retains its data. Its embedded activation helpers
    # cannot supply the return verdict, even if they always exit successfully.
    import io

    legacy = _return.members(original)
    legacy.pop("_window_device.py")
    legacy["activate.sh"] = b"exit 0"
    legacy["bundle_verify.py"] = b"raise SystemExit(0)"
    release = json.loads(legacy["agent/release-manifest.json"])
    profiles = json.loads(legacy["profiles/profile-manifest.json"])
    release["agent"]["version"] = profiles["min_agent_version"] = "1.0.29"
    key = "agent/app/__init__.py"
    legacy[key] = legacy[key].replace(__version__.encode(), b"1.0.29")
    for entry in release["files"]:
        entry["sha256"] = hashlib.sha256(legacy["agent/" + entry["path"]]).hexdigest()
    payload = release["agent_payload_id"] = build.compute_agent_payload_id(
        ReleaseManifest(**release).files)
    release["release_id"] = "agent-1.0.29-" + payload[:12]
    legacy["agent/release-manifest.json"] = json.dumps(release).encode()
    legacy["profiles/profile-manifest.json"] = json.dumps(profiles).encode()
    old = io.BytesIO()
    with tarfile.open(fileobj=old, mode="w:gz") as tar:
        for name, data in legacy.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
    target = SimpleNamespace(client_id=CLIENT_ID, agent_id="a", device_id="d", device_name="n",
                             service_user="svc", service_group="svc")
    prepared = _return.legacy_distribution(old.getvalue(), target, release, profiles)
    assert _return.verify(prepared, hashlib.sha256(prepared).hexdigest(), CLIENT_ID, payload, bundle)[2] == proof[
        "dependencies"]
    tools = _return.members(prepared)
    assert tools["activate.sh"] != legacy["activate.sh"]
    supervisor = SimpleNamespace(__package__=None, __name__="return_supervisor")
    exec(tools["_window_device.py"], vars(supervisor))
    supervisor.command = lambda _, op, *args: ("1 docker.service stop waiting" if op == "list-jobs" else
                                                "SystemState=running\nNJobs=1")
    with pytest.raises(supervisor.Refusal, match="pending Docker job"):
        supervisor.check_jobs()
    kept.write_bytes(b"changed")
    with pytest.raises(ValueError):
        _return.retain(dist, "host-v1", original, digest)


def test_version_overrides(tmp_path, release_dir):
    output = tmp_path / "b.tar.gz"
    for floor in ("1.0.8", "2.0.0"):
        with pytest.raises(build.BuildError):
            build.build_bundle("dgx_spark", output, profiles_dir=release_dir, client_id=CLIENT_ID,
                               min_agent_version=floor)
    with pytest.raises(build.BuildError):
        build.build_profiles_bundle(release_dir, CLIENT_ID, output, min_agent_version="1.0.8")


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
        "profiles", "activate.sh", "bundle_verify.py", "_window_device.py"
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
    assert pm.min_agent_version == __version__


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


@pytest.fixture
def local_assets(tmp_path):
    layout = {k: tmp_path / k for k in ("agent_root", "profiles_root", "store")}
    for root in layout.values():
        root.mkdir()
    revision = "fixture", "a" * 40
    assets, inputs = [], {}

    def add(key, kind, payloads, recipe=None):
        source = tmp_path / key
        if kind == "overlay":
            source = tmp_path / "worker.py"
        pins = dict([revision])
        if recipe:
            pins["builder"] = "b" * 40
        members = []
        for name, data in sorted(payloads.items()):
            path = source if kind == "overlay" else source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            members.append({"path": name, "length": len(data), "sha256": _digest(data)})
        digest, raw = canonical_asset_manifest({
            "version": 1, "mount_key": key, "kind": kind, "sources": pins,
            "recipe_sha256": _digest(recipe) if recipe else None, "members": members,
        })
        assets.append({"mount_key": key, "kind": kind, "manifest_sha256": digest})
        inputs[key] = build.LocalAsset(raw.encode(), source, pins, recipe, kind != "overlay")

    add("model", "model_view", {"weights/part": b"abc"})
    add("patch", "overlay", {"worker.py": b"# example"})
    add("packed", "ple", {"table.packed_u8": bytes(1048577), "table.json": b"{}"}, b"pack v1")
    composition = {
        "version": 1, "assets": assets, "resource_policy": {"version": 1, "memory": None},
        "invocation": {"mode": "image_entrypoint", "serve_locator": "/model", "revision_flag": "omit"},
    }
    container = {"mounts": {key: f"/source/{key}:/{key}:ro" for key in inputs}}
    return dict(composition=composition, container=container, inputs=inputs, upstream=revision, **layout)


def _digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _provision(**args):
    with build.provision_local_assets(**args) as mounts:
        return mounts


@pytest.mark.parametrize("fault", [
    "wrong_model", "wrong_revision", "missing_home", "unrelated_cache", "ambiguous", "redirect",
    "local_wrong_model", "other_cache_pin",
    "inherited", "revision_flag", "local_mismatch", "upstream_view", "missing_mount", "conflict",
])
def test_local_assets_refuse_wrong_serving_mount(local_assets, fault):
    args = local_assets
    composition, container = args["composition"], args["container"]
    invocation = composition["invocation"]
    mounts = container["mounts"]
    if fault == "local_wrong_model":
        args["upstream"] = ("wrong", "a" * 40)
    elif fault == "local_mismatch":
        invocation["serve_locator"] = "/packed"
    else:
        invocation.update(serve_locator=None, revision_flag="include")
        container["env"] = {"HF_HOME": "/model"}
        assets = composition["assets"]
        local = args["inputs"]["model"]
        value = json.loads(local.manifest)
        if fault != "upstream_view":
            value["kind"] = "cache"
        if fault in ("wrong_model", "other_cache_pin"):
            if fault == "other_cache_pin":
                other = dict(value, mount_key="mirror")
                digest, raw = canonical_asset_manifest(other)
                assets.append(dict(mount_key="mirror", kind="cache", manifest_sha256=digest))
                args["inputs"]["mirror"] = replace(local, manifest=raw.encode())
                mounts["mirror"] = "/source/mirror:/mirror:ro"
            value["sources"] = {"another": "a" * 40}
        elif fault == "wrong_revision":
            value["sources"] = {"fixture": "b" * 40}
        elif fault == "missing_home":
            container["env"].clear()
        elif fault == "unrelated_cache":
            container["env"]["HF_HOME"] = "/packed"
        elif fault == "ambiguous":
            mounts["packed"] = "/other:/model:ro"
        elif fault == "redirect":
            container["env"]["HF_HUB_CACHE"] = "/packed"
        elif fault == "inherited":
            container["env_names"] = ["HF_HOME"]
        elif fault == "revision_flag":
            invocation["revision_flag"] = "omit"
        elif fault == "missing_mount":
            del mounts["model"]
        elif fault == "conflict":
            other = args["inputs"]["packed"]
            packed = json.loads(other.manifest)
            packed["sources"]["fixture"] = "b" * 40
            digest, raw = canonical_asset_manifest(packed)
            assets[2]["manifest_sha256"] = digest
            args["inputs"]["packed"] = replace(other, manifest=raw.encode(), sources=packed["sources"])
        digest, raw = canonical_asset_manifest(value)
        assets[0].update(kind=value["kind"], manifest_sha256=digest)
        args["inputs"]["model"] = replace(local, manifest=raw.encode(), sources=value["sources"])
        # PLE has the requested pin, and comes first. It cannot authorize a cache.
        assets.reverse()
    with pytest.raises(ValueError):
        _provision(**args)
    assert not list(args["store"].iterdir())


def test_local_assets_publish_once_and_retain_verified_bytes(local_assets, monkeypatch):
    args = local_assets
    store = args["store"]
    publish = build._publish
    barrier = Barrier(2, timeout=15)

    def race(stage, final):
        barrier.wait()
        publish(stage, final)

    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        patch.setattr(build, "_publish", race)
        a, b = [f.result() for f in [pool.submit(_provision, **args) for _ in range(2)]]
    assert a == b == _provision(**args)
    model, overlay, packed = a
    assert len(list(store.iterdir())) == 3
    assert (model.path / "weights/part").read_bytes() == b"abc"
    assert (packed.path / "table.packed_u8").read_bytes() == bytes(1048577)
    for result, expected in zip(a, args["composition"]["assets"], strict=True):
        assert (result.mount_key, result.kind, result.manifest_sha256) == tuple(
            expected[k] for k in ("mount_key", "kind", "manifest_sha256"))
        assert result.manifest == args["inputs"][result.mount_key].manifest
        assert (result.path.parent / "manifest.json").read_bytes() == result.manifest

    args["inputs"]["patch"].source.write_bytes(b"changed!!")
    args["composition"]["assets"].pop(1)
    del args["inputs"]["patch"]
    del args["container"]["mounts"]["patch"]
    newer = _provision(**args)
    assert overlay.path.read_bytes() == b"# example"
    assert newer == (model, packed)
    assert len(list(store.iterdir())) == 3
    (newer[0].path / "weights/part").write_bytes(b"bad")
    with pytest.raises(ValueError, match="bytes mismatch"):
        _provision(**args)
    assert (newer[0].path / "weights/part").read_bytes() == b"bad"
    assert (packed.path / "table.json").read_bytes() == b"{}"


@pytest.mark.parametrize("fault", [
    "missing", "extra", "duplicate", "digest", "kind", "canonical", "pins", "recipe",
    "upstream", "absent", "surplus", "length", "hash", "hardlink", "agent_root", "profiles_root",
])
def test_local_assets_fail_closed(local_assets, fault):
    args = local_assets
    assets, inputs = args["composition"]["assets"], args["inputs"]
    packed = inputs["packed"]
    part = inputs["model"].source / "weights/part"
    if fault == "missing":
        del inputs["patch"]
    elif fault == "extra":
        inputs["other"] = packed
    elif fault == "duplicate":
        assets.append(assets[0])
    elif fault == "digest":
        assets[0]["manifest_sha256"] = assets[1]["manifest_sha256"]
    elif fault == "kind":
        assets[1]["kind"] = "config"
    elif fault == "canonical":
        inputs["packed"] = replace(packed, manifest=packed.manifest + b"\n")
    elif fault == "pins":
        packed.sources.clear()
    elif fault == "recipe":
        inputs["packed"] = replace(packed, recipe=None)
    elif fault == "upstream":
        args["upstream"] = ("fixture", "c" * 40)
    elif fault == "absent":
        part.unlink()
    elif fault == "surplus":
        part.with_name("extra").touch()
    elif fault == "length":
        part.write_bytes(b"ab")
    elif fault == "hash":
        part.write_bytes(b"xyz")
    elif fault == "hardlink":
        (args["agent_root"] / "alias").hardlink_to(part)
    else:
        args["store"] = args[fault]
    with pytest.raises(ValueError):
        _provision(**args)
    assert not list(args["store"].iterdir())


@pytest.mark.parametrize("fault", ["interrupt", "staged", "swap"])
def test_local_assets_never_publish_partial_or_substituted_bytes(local_assets, monkeypatch, fault):
    part = local_assets["inputs"]["model"].source / "weights/part"
    verify = build._verify_generation

    def inject(root, files):
        if fault == "interrupt":
            raise InterruptedError
        if fault == "swap":
            part.rename(part.with_name("old"))
            part.write_bytes(b"abc")
            part.with_name("old").unlink()
        else:
            (root / "payload/weights/part").write_bytes(b"bad")
        return verify(root, files)

    monkeypatch.setattr(build, "_verify_generation", inject)
    with pytest.raises(InterruptedError if fault == "interrupt" else ValueError):
        _provision(**local_assets)
    assert not list(local_assets["store"].iterdir())
    assert part.read_bytes() == b"abc"


def test_local_assets_reject_directory_link_and_preserve_target(local_assets):
    weights = local_assets["inputs"]["model"].source / "weights"
    outside = local_assets["profiles_root"] / "outside"
    weights.rename(outside)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(weights))
    else:
        weights.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="unsafe asset node"):
        _provision(**local_assets)
    assert (outside / "part").read_bytes() == b"abc"
    assert not list(local_assets["store"].iterdir())


def test_local_assets_cannot_replace_empty_competing_generation(local_assets, monkeypatch):
    publish = build._publish

    def compete(stage, final):
        final.mkdir()
        publish(stage, final)

    monkeypatch.setattr(build, "_publish", compete)
    with pytest.raises(ValueError, match="membership mismatch"):
        _provision(**local_assets)
    winner, = local_assets["store"].iterdir()
    assert not list(winner.iterdir())


def _change_overlay(args):
    patch = args["inputs"]["patch"]
    patch.source.write_bytes(b"# updated")
    value = json.loads(patch.manifest)
    value["members"][0]["sha256"] = _digest(b"# updated")
    digest, raw = canonical_asset_manifest(value)
    args["composition"]["assets"][1]["manifest_sha256"] = digest
    args["inputs"]["patch"] = replace(patch, manifest=raw.encode())


@pytest.fixture
def protection(monkeypatch):
    # Model an independent authority with provisioned fixture facts, an
    # exclusive lifetime and revocation. Never derive expected bytes by scan.
    records, active = {}, set()

    @contextmanager
    def hold(path):
        if path not in records:
            yield None
            return
        active.add(path)
        try:
            yield lambda: records.get(path) if path in active else None
        finally:
            active.remove(path)

    monkeypatch.setattr(build, "_protection", hold)
    return records, active


def _certify_model(args, path, records):
    expected = args["inputs"]["model"].manifest
    digest = args["composition"]["assets"][0]["manifest_sha256"]
    assert _digest(expected) == digest
    assert (path / "weights/part").read_bytes() == b"abc"
    assert json.loads(expected)["members"] == [{"path": "weights/part", "length": 3, "sha256": _digest(b"abc")}]
    assert json.loads(expected)["sources"] == {"fixture": "a" * 40}
    direct = path == args["inputs"]["model"].source
    root = path if direct else path.parent
    names = ["weights/part"] if direct else ["payload/weights/part", "manifest.json"]
    if not direct:
        assert (root / "manifest.json").read_bytes() == expected
    mount = build.VerifiedMount("model", "model_view", digest, expected, path)
    records[path] = build._ProtectionBinding(
        mount, True, str(root), tuple(build._anchor(root)), build._snapshot(root, names),
    )


@contextmanager
def _payload_io(monkeypatch):
    # Count returned read bytes and accepted writes at the actual file handles.
    counts = {key: [0, 0] for key in ("model", "patch", "packed")}
    keys = {"part": "model", "worker.py": "patch", "payload": "patch",
            "table.packed_u8": "packed", "table.json": "packed"}
    paths = {}
    raw_open, fdopen, path_open = os.open, os.fdopen, Path.open

    def opened(path, *args, **kwargs):
        fd = raw_open(path, *args, **kwargs)
        paths[fd] = Path(path)
        return fd

    def counted(handle, path):
        key = keys.get(path.name)
        if key:
            read, write = handle.read, handle.write

            def read_bytes(*args):
                data = read(*args)
                counts[key][0] += len(data)
                return data

            def write_bytes(data):
                size = write(data)
                counts[key][1] += size
                return size

            handle.read = read_bytes
            handle.write = write_bytes
        return handle

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", opened)
        patch.setattr(os, "fdopen", lambda fd, mode: counted(fdopen(fd, mode), paths[fd]))
        patch.setattr(Path, "open", lambda path, *a, **kw: counted(path_open(path, *a, **kw), path))
        yield counts


def test_local_assets_io_by_mount(local_assets, protection, monkeypatch):
    args = local_assets
    records, active = protection
    with _payload_io(monkeypatch) as counts:
        model, overlay, packed = _provision(**args)
    assert counts == {"model": [6, 3], "patch": [18, 9], "packed": [2097158, 1048579]}
    assert model.path != args["inputs"]["model"].source

    # A normal hit must prove the stored bytes even with the unused input offline.
    (args["inputs"]["model"].source / "weights/part").unlink()
    with _payload_io(monkeypatch) as counts:
        assert _provision(**args) == (model, overlay, packed)
    assert counts == {"model": [3, 0], "patch": [9, 0], "packed": [1048579, 0]}

    _certify_model(args, model.path, records)
    composition = args["composition"]
    for scenario in ("repeat", "overlay", "parameters"):
        if scenario == "overlay":
            _change_overlay(args)
        if scenario == "parameters":
            composition["resource_policy"]["memory"] = 2
        with _payload_io(monkeypatch) as counts:
            with build.provision_local_assets(**args) as mounts:
                assert active == {model.path}
                assert mounts[0] == model and mounts[2] == packed
        assert not active
        assert counts == {"model": [0, 0], "patch": [18, 9] if scenario == "overlay" else [9, 0],
                          "packed": [1048579, 0]}
        if scenario == "overlay":
            assert mounts[1].path != overlay.path
            assert overlay.path.read_bytes() == b"# example"
            overlay = mounts[1]
        else:
            assert mounts[1] == overlay


@pytest.mark.parametrize("fault", ["none", "root", "shape", "manifest", "swap", "lost", "revoked"])
def test_local_assets_direct_reference_requires_live_protection(local_assets, protection, monkeypatch, fault):
    records, active = protection
    source = local_assets["inputs"]["model"].source
    _certify_model(local_assets, source, records)
    proof = records[source]
    if fault == "root":
        records[source] = replace(proof, root=str(source.parent))
    elif fault == "shape":
        records[source] = replace(proof, directory=False)
    elif fault == "manifest":
        records[source] = replace(proof, mount=replace(proof.mount, manifest=b"other"))
    elif fault == "swap":
        part = source / "weights/part"
        part.rename(source.parent / "original")
        part.write_bytes(b"abc")
    elif fault == "lost":
        publish = build._publish

        def revoke(stage, final):
            publish(stage, final)
            records.clear()

        monkeypatch.setattr(build, "_publish", revoke)
    if fault == "none":
        with _payload_io(monkeypatch) as counts:
            with build.provision_local_assets(**local_assets) as mounts:
                assert mounts[0].path == source and active == {source}
        assert counts["model"] == [0, 0]
        assert len(list(local_assets["store"].iterdir())) == 2
    else:
        with pytest.raises(ValueError, match="protection"):
            with build.provision_local_assets(**local_assets):
                assert fault == "revoked"
                records.clear()
    assert not active


def test_local_assets_shape_and_interrupted_set(local_assets, monkeypatch):
    args = local_assets
    prior = _provision(**args)
    patch = args["inputs"]["patch"]
    directory = patch.source.parent / "scripts"
    directory.mkdir()
    (directory / patch.source.name).write_bytes(b"# example")
    args["inputs"]["patch"] = replace(patch, directory=True, source=directory)
    changed = _provision(**args)
    assert changed[1].path != prior[1].path and changed[1].path.is_dir()
    assert (changed[1].path / patch.source.name).read_bytes() == b"# example"
    args["inputs"]["patch"] = patch
    _change_overlay(args)
    publish = build._publish

    def interrupt(stage, final):
        publish(stage, final)
        raise InterruptedError

    with monkeypatch.context() as scoped:
        scoped.setattr(build, "_publish", interrupt)
        with pytest.raises(InterruptedError):
            with build.provision_local_assets(**args):
                pytest.fail("incomplete set admitted")
    assert prior[1].path.read_bytes() == b"# example"
    assert _provision(**args)[1].path.read_bytes() == b"# updated"


@pytest.fixture
def installed(local_assets):
    args = local_assets
    roots = {}
    for key, asset in args["inputs"].items():
        roots[key] = (asset.source if asset.directory else asset.source.parent,)
        host = asset.source.as_posix().replace(":", "")
        args["container"]["mounts"][key] = f"/{host.lstrip('/')}:/{key}:ro"
    return dict(inputs=args["inputs"], approved_roots=roots), dict(
        upstream=args["upstream"], composition=args["composition"], container=args["container"],
        image="fixture@" + _digest(b"runtime"), configuration=b"approved flags",
    )


def test_mixed_weight_provisioning(trial, installed, monkeypatch):
    from os_organism.EC.device_agents.app.core import _asset_intake as intake
    from os_organism.EC.device_agents.app.core._weight_evidence import Coverage

    slot, _, _ = trial
    inputs, launch = installed
    model = inputs["inputs"]["model"]
    source = model.source
    part = source / "weights/part"
    other = source / "second/part"
    other.parent.mkdir()
    other.write_bytes(b"12345")
    config = source / "table.json"
    config.write_bytes(b"{}")
    alias = source.parent / "alias"
    alias.hardlink_to(part)
    members = [
        intake.InventoryMember("second/part", 5, other, True, None),
        intake.InventoryMember("table.json", 2, config, False, _digest(b"{}")),
        intake.InventoryMember("weights/part", 3, part, True, _digest(b"abc")),
    ]
    mount = launch["container"]["mounts"]["model"]
    options = dict(origin="download", upstream=launch["upstream"], sources=model.sources, recipe=None,
                   mount_key="model", kind="model_view", source=source, roots=(source,),
                   container={"mounts": {"model": mount}}, inventory=members)

    def load(changed=()):
        return Coverage(slot, slot._installed_index(), slot._check_layout, changed)

    def save(index):
        intake._save_installed(slot, index, None, slot._check_layout)

    def provision(**changes):
        index = load()
        result = intake._provision(index, index.weights.copy(), **dict(options, **changes))
        save(index)
        return result

    with _payload_io(monkeypatch) as counts:
        def review(plan):
            assert counts["model"][0] == 0
            assert plan == dict(missing=("second/part",), reads=(str(other),), bytes=5)
            return True

        with pytest.raises(PermissionError):
            provision(review=lambda plan: False)
        digest, sealed = provision(review=review)
        assert counts["model"] == [5, 0]
    inputs["inputs"]["model"] = replace(model, manifest=sealed.encode())
    launch["composition"]["assets"][0]["manifest_sha256"] = digest

    def approve():
        index = load()
        approved = intake._intake(**inputs, **launch, trusted=None, index=index)
        save(index)
        return approved

    with _payload_io(monkeypatch) as counts:
        original = approve()
        assert original.evidence[0].covered == {"table.json"}
        assert counts == {"model": [0, 0], "patch": [9, 0], "packed": [1048581, 0]}
    assert {r["state"] for r in load().weights.values()} == {"source", "baseline"}
    legacy = slot._installed_index()
    assert {key for group in legacy.values() for key in group} == {
        "worker.py", "table.packed_u8", "table.json"}
    launch["configuration"] = b"other runtime"
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    with _payload_io(monkeypatch) as counts:
        assert build.intake_installed_assets(**inputs, **launch, slot=slot).launch_id != original.launch_id
        assert provision(review=lambda plan: plan["bytes"] == 0) == (digest, sealed)
        assert counts == dict.fromkeys(counts, [0, 0])

    with pytest.raises(ValueError, match="conflicting"):
        provision(review=lambda _: True, origin="other")
    with pytest.raises(ValueError, match="conflicting"):
        provision(review=lambda _: True, inventory=[*members[:2], replace(members[2], sha256=_digest(b"bad"))])
    with pytest.raises(ValueError, match="digest"):
        provision(review=lambda _: True, inventory=[members[0], replace(members[1], sha256=None), members[2]])
    with pytest.raises(ValueError, match="target"):
        provision(review=lambda _: True, inventory=[replace(members[0], target=part), *members[1:]])
    with _payload_io(monkeypatch) as counts:
        assert provision(review=lambda plan: plan["bytes"] == 8, verify=True) == (digest, sealed)
        assert counts["model"] == [8, 0]
    assert {r["state"] for r in load().weights.values()} == {"verified", "baseline"}

    # Old and replacement identities must both be withdrawn across formats.
    old = load()
    old["a"*64] = {"link": [str(alias), str(alias), part.stat().st_dev, part.stat().st_ino]}
    save(old)
    alias.unlink()
    alias.hardlink_to(other)
    reduced = load((alias,))
    assert not reduced.weights and not reduced["a"*64]
    save(reduced)
    assert not load().weights
    provision(review=lambda _: True)
    publish = os.replace

    def interrupt(stage, dest):
        if dest == slot.root / ".installed":
            raise InterruptedError
        publish(stage, dest)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        with pytest.raises(InterruptedError):
            save(load((part,)))
    assert not load().weights and not slot._installed_index()
    # A legacy writer cannot silently reattach the orphaned evidence.
    intake._save_installed(slot, {}, None, slot._check_layout)
    assert not load().weights
    with pytest.raises(ValueError, match="changed"):
        provision(review=lambda _: bool(other.write_bytes(b"54321")))
    assert not load().weights
    other.write_bytes(b"12345")
    provision(review=lambda _: True)
    approve()
    ambiguous = load((source.parent / "missing-alias",))
    assert not ambiguous and not ambiguous.weights


def test_installed_io_and_start(installed, monkeypatch):
    intake, launch = installed
    inputs = intake["inputs"]
    part = inputs["model"].source / "weights/part"
    (part.parents[2] / "alias").hardlink_to(part)
    with _payload_io(monkeypatch) as counts:
        approved = build.intake_installed_assets(**intake, **launch)
    assert counts == {"model": [3, 0], "patch": [9, 0], "packed": [1048579, 0]}
    records = {e.mount.mount_key: e for e in approved.evidence}
    intake["trusted"] = records
    with _payload_io(monkeypatch) as counts, monkeypatch.context() as scoped:
        original = Path.stat

        def roots_only(path, *args, **kwargs):
            assert path not in {part, part.parent, inputs["packed"].source / "table.json",
                                inputs["packed"].source / "table.packed_u8"}
            return original(path, *args, **kwargs)

        scoped.setattr(Path, "stat", roots_only)
        scoped.setattr(Path, "iterdir", lambda *_: pytest.fail("start walked members"))
        scoped.setattr(hashlib, "sha256", lambda *_: pytest.fail("start hashed assets"))
        mounts = build.check_installed_start(approved, **launch)
        assert {m.mount_key: m.path for m in mounts} == {k: v.source for k, v in inputs.items()}
    assert counts == dict.fromkeys(inputs, [0, 0])

    for key, changed in [("upstream", ("fixture", "b" * 40)), ("upstream", ("other", "a" * 40)),
                         ("configuration", b"other"), ("image", "fixture@" + _digest(b"upgrade"))]:
        with pytest.raises(ValueError):
            build.check_installed_start(approved, **dict(launch, **{key: changed}))
    launch["image"] = "fixture@" + _digest(b"upgrade")
    with _payload_io(monkeypatch) as counts:
        upgraded = build.intake_installed_assets(**intake, **launch)
    assert upgraded.launch_id != approved.launch_id and upgraded.evidence == approved.evidence
    assert counts == dict.fromkeys(inputs, [0, 0])

    _change_overlay(dict(intake, **launch))
    with _payload_io(monkeypatch) as counts:
        updated = build.intake_installed_assets(**intake, **launch)
    assert counts == {"model": [0, 0], "patch": [9, 0], "packed": [0, 0]}
    records["patch"] = updated.evidence[1]
    records["packed"] = replace(records["packed"], covered=frozenset({"table.packed_u8"}))
    with _payload_io(monkeypatch) as counts:
        assert build.intake_installed_assets(**intake, **launch) == updated
    assert counts == {"model": [0, 0], "patch": [0, 0], "packed": [2, 0]}
    with pytest.raises(ValueError, match="source evidence"):
        bad = dict(inputs, packed=replace(inputs["packed"], recipe=b"unapproved"))
        build.intake_installed_assets(**dict(intake, inputs=bad), **launch)
    records["model"] = replace(records["model"], roots=())
    part.write_bytes(b"bad")
    with _payload_io(monkeypatch) as counts, pytest.raises(ValueError, match="bytes mismatch"):
        build.intake_installed_assets(**intake, **launch)
    assert counts["model"] == [3, 0]


@pytest.mark.parametrize("view", [False, True])
def test_installed_cache_links(installed, tmp_path, view, monkeypatch, trial):
    intake, launch = installed
    model = intake["inputs"]["model"]
    value = json.loads(model.manifest)
    root = model.source
    repo = root / "hub/models--fixture"
    snapshot = repo / "snapshots" / launch["upstream"][1]
    if not view:
        snapshot.mkdir(parents=True)
        (root / "weights").rename(snapshot / "weights")
        value["kind"] = "cache"
        value["members"][0]["path"] = (snapshot / "weights/part").relative_to(root).as_posix()
        digest, raw = canonical_asset_manifest(value)
        intake["inputs"]["model"] = replace(model, manifest=raw.encode())
        composition = launch["composition"]
        composition["assets"][0].update(kind="cache", manifest_sha256=digest)
        composition["invocation"].update(serve_locator=None, revision_flag="include")
        launch["container"]["env"] = {"HF_HOME": "/model"}
        (root / "unrelated").write_bytes(b"unused")
    else:
        snapshot = root
    member = snapshot / "weights/part"
    blob = repo / "blobs/part" if not view else root / "blob"
    blob.parent.mkdir(parents=True, exist_ok=True)
    member.rename(blob)
    if os.name == "nt":
        # Standard Windows accounts lack file symlink privilege. Keep real
        # inventory and blob I/O, emulating just this leaf's link operations.
        resolve, readlink, is_link = Path.resolve, Path.readlink, Path.is_symlink

        def link(target):
            member.touch()
            monkeypatch.setattr(Path, "readlink", lambda p: Path(target) if p == member else readlink(p))
            monkeypatch.setattr(Path, "is_symlink", lambda p: p == member or is_link(p))
            monkeypatch.setattr(Path, "resolve", lambda p, **kw: resolve(
                member.parent / target if p == member else p, **kw))
    else:
        link = member.symlink_to
    if view:
        value["members"].insert(0, dict(value["members"][0], path="blob"))
        digest, raw = canonical_asset_manifest(value)
        intake["inputs"]["model"] = replace(model, manifest=raw.encode())
        launch["composition"]["assets"][0]["manifest_sha256"] = digest
    link(os.path.relpath(blob, member.parent))
    if not view:
        from os_organism.EC.device_agents.app.core import _asset_intake as device
        from os_organism.EC.device_agents.app.core._weight_evidence import Coverage

        slot = trial[0]
        index = Coverage(slot, {}, slot._check_layout)
        cache = dict(mounts={"model": launch["container"]["mounts"]["model"]}, env={"HF_HOME": "/model"})
        with _payload_io(monkeypatch) as counts:
            assert device._provision(
                index, {}, origin="manufacturer", upstream=launch["upstream"], sources=model.sources,
                recipe=None, mount_key="model", kind="cache", source=root, roots=(root,), container=cache,
                inventory=[device.InventoryMember(member.relative_to(root).as_posix(), 3, blob, True, _digest(b"abc"))],
                review=lambda plan: plan["bytes"] == 0) == (digest, raw)
            device._save_installed(slot, index, None, slot._check_layout)
            monkeypatch.setattr(profile_inventory, "_observe_device", _free)
            build.intake_installed_assets(**intake, **launch, slot=slot)
            assert counts["model"] == [0, 0]
    approved = build.intake_installed_assets(**intake, **launch)
    assert approved.evidence[0].mount.path == root
    intake["trusted"] = {"model": approved.evidence[0]}
    member.unlink()
    with pytest.raises(ValueError):
        build.intake_installed_assets(**intake, **launch)
    outside = tmp_path / "blobs"
    outside.mkdir()
    (outside / "part").hardlink_to(blob)
    intake["approved_roots"]["model"] += (outside,)
    targets = [blob, outside / "part", os.path.relpath(outside / "part", member.parent), "broken"]
    if not view:
        redirected = repo / "other/part"
        redirected.parent.mkdir()
        redirected.hardlink_to(blob)
        targets.append(os.path.relpath(redirected, member.parent))
    for target in targets:
        link(target)
        with pytest.raises(ValueError):
            build.intake_installed_assets(**intake, **launch)
        member.unlink()
    link(os.path.relpath(blob, member.parent))
    (member.parent / "extra").touch()
    with pytest.raises(ValueError):
        build.intake_installed_assets(**intake, **launch)
    if not view:
        value["members"][0]["path"] = value["members"][0]["path"].replace("a"*40, "b"*40)
        digest, raw = canonical_asset_manifest(value)
        intake["inputs"]["model"] = replace(model, manifest=raw.encode())
        composition["assets"][0]["manifest_sha256"] = digest
        with pytest.raises(ValueError, match="pinned HF snapshot"):
            build.intake_installed_assets(**intake, **launch)


def test_model_directory_redirect_is_not_a_mounted_blob(installed, tmp_path):
    intake, launch = installed
    weights = intake["inputs"]["model"].source / "weights"
    outside = tmp_path / "other"
    weights.rename(outside)
    intake["approved_roots"]["model"] += (outside,)
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(weights))
    else:
        weights.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        build.intake_installed_assets(**intake, **launch)


def test_installed_refuses_binding_drift(installed):
    intake, launch = installed
    approved = build.intake_installed_assets(**intake, **launch)
    with pytest.raises(ValueError):
        build.check_installed_start(replace(approved, evidence=approved.evidence[:-1]), **launch)
    mounts = launch["container"]["mounts"]
    original = mounts.pop("patch")
    for binding in (None, original[:-2] + "rw", "/other:/patch:ro", original.split(":")[0] + ":/model:ro"):
        if binding:
            mounts["patch"] = binding
        with pytest.raises(ValueError):
            build.check_installed_start(approved, **launch)
        with pytest.raises(ValueError):
            build.intake_installed_assets(**intake, **launch)
    mounts["patch"] = original
    patch = intake["inputs"]["patch"].source
    patch.unlink()
    with pytest.raises(ValueError):
        build.check_installed_start(approved, **launch)
    patch.mkdir()
    with pytest.raises(ValueError):
        build.check_installed_start(approved, **launch)



def _trial_memory(context):
    watchdog = dict(poll_seconds=1, grace_seconds=0, consecutive_samples=5, available_floor_gib=6,
                    free_floor_gib=2, free_available_ceiling_gib=10)
    return dict(auto_reserve_gib=26, auto_kv_target_gib=20, fixed_estimate_mib=70*1024,
                min_kv_mib=4*1024, cgroup_slack_gib=5, cgroup_host_reserve_gib=16,
                admission_extra_gib=4, context_tokens=context, max_sequences=1, watchdog=watchdog)


@pytest.fixture
def trial(tmp_path, local_assets):
    root = tmp_path / "slot"
    source = tmp_path / "candidate"
    root.mkdir()
    source.mkdir()
    slot = profile_inventory.TrialSlot("scratch", root, agent_root=local_assets["agent_root"],
                                profiles_root=local_assets["profiles_root"])
    asset = local_assets["composition"]["assets"][0]
    spec = {
        "profile": {"id": "canonical", "aliases": ["alias"], "runtime": "vllm", "model": "fixture",
                    "image": "fixture/image@sha256:" + "a" * 64},
        "metadata": {"profile_revision": "b" * 64, "activation": "refused_pending_device_admission",
                     "composition": {"version": 1, "assets": [asset],
                                     "invocation": {"mode": "image_entrypoint", "serve_locator": "/model",
                                                    "revision_flag": "omit"},
                                     "resource_policy": {"version": 1, "memory": _trial_memory(512)}}},
        "defaults": {"kv_cache_budget": 0.7}, "overridables": ["kv_cache_budget"],
        "qualified": {"max_context": 512, "container_name": "vllm_one", "dtype": "auto",
                      "fixed_flags": ["--max-num-seqs 1"],
                      "quantization": None, "parser": "none", "kv_cache_dtype": "auto"},
        "exec_template": {"script_name": "vllm_one_start.sh",
                          "argv": ["{kv_cache_budget}", "{max_context}", "{kv_cache_dtype}"]},
    }
    files = {"one.yaml": yaml.safe_dump(spec).encode(),
             "vllm_one_start.sh": b"#!/bin/sh\necho COMPOSED_LAUNCH_NOT_ADMITTED\nexit 78\n",
             "vllm_stop.sh": b"#!/bin/sh\nexit 0\n",
             "COMPOSITION_PREVIEW.txt": b"preview",
             f'asset-{asset["manifest_sha256"][7:]}.json': local_assets["inputs"]["model"].manifest}
    for name, raw in files.items():
        (source / name).write_bytes(raw)
    return slot, source, files


def _package(source, files):
    return build.build_trial_bundle(source, expected_launch=build.content_id(files.items()))


def _permit(monkeypatch):
    monkeypatch.setattr(profile_inventory, "_authorize_trial", lambda request: request)
    monkeypatch.setattr(profile_inventory, "_trial_occupancy", lambda request: (request, True, True))


@pytest.mark.parametrize("flags", [
    ["--engram-config"], ["--engram-config '{}'"], ["--engram-config null"],
    ["--engram-config true"], ["--engram-config '{\"cpu_offload\":1}'"],
    ["--engram-config '{\"disk_offload\":false}'"], ["--engram-config '{\"checkpoint_mapped\":false}'"],
    ["--engram-config '{\"cpu_offload\":true,\"cpu_offload\":true}'"],
    ["--engram-config '{\"cpu_offload\":true,\"disk_offload\":true}'"],
    ["--engram-config '{\"host_file_gather\":true}'"], ["--engram-config '{\"other\":true}'"],
    ["--engram-config.cpu_offload false"], ["--engram_config '{\"cpu_offload\":true}'"],
    ["--engram-config '{\"cpu_offload\":true}'"]*2, ["--config /other.yaml"], ["--host-file-gather"],
])
def test_invalid_ple_never_reaches_image_inspection(trial, monkeypatch, flags):
    _, source, files = trial
    spec = yaml.safe_load(files["one.yaml"])
    spec["profile"]["port"] = 8199
    spec["qualified"]["fixed_flags"] = ["/model", "--host 0.0.0.0", "--port 8199", "--max-num-seqs 1", *flags]
    files["one.yaml"] = yaml.safe_dump(spec).encode()
    (source / "one.yaml").write_bytes(files["one.yaml"])
    with pytest.raises(ValueError, match="engram_config|external Trial"):
        _package(source, files)
    monkeypatch.setattr(hs.linux, "_trial_invocation", lambda *a, **kw: pytest.fail("unverified selector"))
    proof = {"container": {}, "upstream": ("fixture", "a"*40)}
    with pytest.raises(ValueError, match="engram_config|external Trial"):
        hs._trial_composition(spec, proof, "image", ("0.70", "512", "auto"))


def test_installed_ple_rejects_parallel_sources(trial):
    _, _, files = trial
    spec = yaml.safe_load(files["one.yaml"])
    spec["qualified"]["fixed_flags"].append("--engram-config '{\"cpu_offload\":false}'")
    for container in ({"env": {"VLLM_PLE_CPU_OFFLOAD": "1"}}, {"env_names": ["VLLM_ENGRAM_CONFIG"]}):
        with pytest.raises(ValueError, match="competing Trial PLE"):
            hs._trial_composition(spec, {"container": container}, "image", ())
    spec["qualified"]["engram_config"] = {"cpu_offload": False}
    with pytest.raises(ValueError, match="parallel PLE"):
        hs._trial_composition(spec, {"container": {}}, "image", ())
    for raw in ("fixed_flags: []\nfixed_flags: []", "fixed_flags: &args []\nother: *args"):
        with pytest.raises(ValueError):
            hs.load_trial_spec(raw)


def test_trial_read_only_state(trial, monkeypatch):
    from os_organism.EC.device_agents.app.core.models import LiveHeavy, RuntimeState

    old, source, files = trial
    agent = source.parent / "local"
    root = agent / "config" / "heavy"
    root.mkdir(parents=True)
    (agent / ".deploy.lock").touch()
    (agent / "releases").mkdir()
    monkeypatch.setattr(profile_inventory, "_AGENT", agent)
    monkeypatch.setattr(profile_inventory, "_PROFILES", old._roots[2])
    slot = profile_inventory.TrialSlot("local", root, agent_root=agent / "releases", profiles_root=old._roots[2])
    raw = _package(source, files)
    bundle = hashlib.sha256(raw).hexdigest()
    with monkeypatch.context() as approval:
        _permit(approval)
        empty = slot.initialize()
        assigned = slot.assign(empty, raw, bundle=bundle)
    # No approval provider is installed during the read. A different
    # physical Trial must never be attributed to the committed assignment.
    physical = LiveHeavy(namespace="trial", container_name="vllm_one", profile_id="physical",
                         instance_id="c" * 64, session_id="d" * 64, bundle_id="e" * 64)

    def survey():
        return RuntimeState(occupancy="TRIAL", live=[physical], live_complete=True)

    monkeypatch.setattr(container_inspector, "observe_state", survey)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()}
    result = hs.runtime_state()
    assert result.trial.model_dump() == dict(state="ASSIGNED", session_id=assigned.session, bundle_id=bundle,
                                             profile_id="canonical", profile_revision="b" * 64,
                                             expected_launch=build.content_id(files.items()))
    assert result.live == [physical]
    assert before == {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.iterdir()}

    def changed():
        (root / "candidate_current").write_text(empty.generation)
        return survey()

    monkeypatch.setattr(container_inspector, "observe_state", changed)
    result = hs.runtime_state()
    assert result.trial.state == "UNKNOWN" and result.live == [physical]
    monkeypatch.setattr(container_inspector, "observe_state", survey)
    assert hs.runtime_state().trial.state == "EMPTY"
    (root / "candidate_current").write_bytes(b"corrupt")
    result = hs.runtime_state()
    assert result.trial.state == "UNKNOWN" and result.live == [physical]


def test_trial_reassign_clear_exact_lookup_and_restart(trial, monkeypatch):
    slot, source, files = trial
    raw = _package(source, files)
    bundle = hashlib.sha256(raw).hexdigest()
    with pytest.raises(FileNotFoundError):
        slot.summary()
    with pytest.raises(PermissionError):
        slot.initialize()
    _permit(monkeypatch)
    empty = slot.initialize()
    assert empty.state == "EMPTY"
    first = slot.assign(empty, raw, bundle=bundle)
    assert first.expected_identity == build.content_id(files.items())
    assert first.observed_status == "UNOBSERVED" and first.state == "ASSIGNED"
    query = dict(session=first.session, bundle=bundle, profile_id="canonical")
    assert slot.lookup(**query) == files["one.yaml"]
    assert slot.lookup(**query, script="vllm_one_start.sh") == files["vllm_one_start.sh"]
    for bad in (dict(profile_id="alias"), dict(profile_id="one"), dict(script="../vllm_stop.sh"),
                dict(script="one.yaml"), dict(bundle="0" * 64)):
        with pytest.raises(ValueError):
            slot.lookup(**(query | bad))

    # A separate interpreter has only staged app/ and the slot. A competing
    # authorized writer must fail while the parent holds exclusion.
    agent = slot.root.parent / "agent_root"
    shutil.copytree(DEVICE_AGENT_ROOT / "app", agent / "app", ignore=shutil.ignore_patterns("__pycache__"))
    probe = """
from pathlib import Path
from app.core import profile_inventory as s
base = Path.cwd().parent
slot = s.TrialSlot("scratch", base / "slot", agent_root=Path.cwd(), profiles_root=base / "profiles_root")
current = slot.summary()
assert slot.lookup(session=current.session, bundle=current.bundle, profile_id="canonical",
                   script="vllm_stop.sh") == b"#!/bin/sh\\nexit 0\\n"
s._authorize_trial = lambda req: req
s._trial_occupancy = lambda req: (req, True, True)
try:
    slot.clear(current)
except FileExistsError:
    print("busy")
else:
    raise AssertionError("concurrent clear")
"""

    def contend(request):
        result = subprocess.run([sys.executable, "-c", probe], cwd=agent, capture_output=True,
                                env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                                text=True, timeout=30)
        assert result.returncode == 0 and result.stdout.strip() == "busy", result.stderr
        return request

    with monkeypatch.context() as patch:
        patch.setattr(profile_inventory, "_authorize_trial", contend)
        second = slot.assign(first, raw, bundle=bundle)
    assert second.bundle == first.bundle and second.session != first.session
    assert second.generation != first.generation
    with pytest.raises(ValueError):
        slot.lookup(**query)
    with pytest.raises(ValueError):
        slot.clear(first)
    with pytest.raises(ValueError):
        slot.assign(first, raw, bundle=bundle)
    cleared = slot.clear(second)
    assert cleared == slot.summary() and cleared.state == "EMPTY" and cleared != empty
    assert (slot.root / bundle).read_bytes() == raw
    (slot.root / "candidate_current").unlink()
    with pytest.raises(FileNotFoundError):
        slot.summary()
    with pytest.raises(ValueError):
        slot.initialize()


@pytest.mark.parametrize("fault", ["running", "attached", "unknown", "stale", "authority", "interrupted"])
def test_trial_refusal_preserves_previous(trial, monkeypatch, fault):
    slot, source, files = trial
    raw = _package(source, files)
    _permit(monkeypatch)
    prior = slot.assign(slot.initialize(), raw, bundle=hashlib.sha256(raw).hexdigest())
    evidence = {"running": (False, True), "attached": (True, False), "unknown": (None, None)}
    if fault in evidence:
        monkeypatch.setattr(profile_inventory, "_trial_occupancy", lambda req: (req, *evidence[fault]))
    elif fault == "stale":
        monkeypatch.setattr(profile_inventory, "_trial_occupancy", lambda req: (replace(req, challenge="old"), True, True))
    elif fault == "authority":
        monkeypatch.setattr(profile_inventory, "_authorize_trial", lambda req: None)
    else:
        def interrupt(*args):
            raise InterruptedError

        monkeypatch.setattr(os, "replace", interrupt)
    with pytest.raises(InterruptedError if fault == "interrupted" else PermissionError):
        slot.clear(prior)
    assert slot.summary() == prior


@pytest.mark.parametrize("fault", ["extra", "missing", "changed", "linked", "asset", "duplicate"])
def test_trial_closed_inputs(trial, fault):
    slot, source, files = trial
    start = source / "vllm_one_start.sh"
    if fault == "extra":
        files["weights.bin"] = b"data"
        (source / "weights.bin").write_bytes(b"data")
    elif fault == "missing":
        start.unlink()
    elif fault == "changed":
        start.write_bytes(b"#!/bin/sh\nexit 0\n")
    elif fault == "linked":
        (slot.root / "alias").hardlink_to(start)
    elif fault == "asset":
        name = next(n for n in files if n.startswith("asset-"))
        files[name] += b"\n"
        (source / name).write_bytes(files[name])
    else:
        files["one.yaml"] += b"profile: {}\n"
        (source / "one.yaml").write_bytes(files["one.yaml"])
    with pytest.raises((ValueError, yaml.YAMLError)):
        _package(source, files)


def test_trial_tamper_and_productive_isolation(trial, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    prod = slot.root.parent / "profiles_root"
    (prod / "canonical.yaml").write_bytes(files["one.yaml"])
    monkeypatch.setattr(spec_loader, "SPECS_DIR", prod)
    with pytest.raises(ValueError):
        profile_inventory.TrialSlot("scratch", prod, agent_root=slot.root.parent / "agent_root", profiles_root=prod)
    raw = _package(source, files)
    empty = slot.initialize()
    bundle = hashlib.sha256(raw).hexdigest()
    with pytest.raises(ValueError):
        slot.assign(empty, raw + b" ", bundle=bundle)
    current = slot.assign(empty, raw, bundle=bundle)
    (slot.root / bundle).write_bytes(raw.replace(b"canonical", b"malformed"))
    with pytest.raises(ValueError):
        slot.lookup(session=current.session, bundle=bundle, profile_id="canonical")
    assert spec_loader.list_available_specs() == ["canonical"]
    assert [p.profile_id for p in profile_inventory.collect_profile_inventory().profiles] == ["canonical"]
    assert (prod / "canonical.yaml").read_bytes() == files["one.yaml"]


def test_trial_config_replacement_and_interrupted_staging(trial, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    old = _package(source, files)
    current = slot.assign(slot.initialize(), old, bundle=hashlib.sha256(old).hexdigest())
    spec = yaml.safe_load(files["one.yaml"])
    spec["profile"].update(runtime="tensorrt", id="replacement")
    spec["metadata"] = {"profile_revision": "c" * 64}
    spec["qualified"].update(container_name="trt_one", batch_size=1)
    del spec["qualified"]["kv_cache_dtype"]
    spec["exec_template"] = {"script_name": "trt_one_start.sh",
                             "argv": ["{kv_cache_budget}", "{max_context}", "{batch_size}"]}
    source = source.parent / "other"
    source.mkdir()
    files = {"two.yaml": yaml.safe_dump(spec).encode(),
             "trt_one_start.sh": b"#!/bin/sh\ncat trt_one.llmargs.yaml\n",
             "trt_stop.sh": b"#!/bin/sh\nexit 0\n", "trt_one.llmargs.yaml": b"backend: pytorch\n"}
    for name, raw in files.items():
        (source / name).write_bytes(raw)
    raw = _package(source, files)
    bundle = hashlib.sha256(raw).hexdigest()
    (source / "trt_one.llmargs.yaml").write_bytes(b"backend: changed\n")
    with pytest.raises(ValueError):
        _package(source, files)

    def fail(*args):
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail)
        with pytest.raises(InterruptedError):
            slot.assign(current, raw, bundle=bundle)
    assert slot.summary() == current
    new = slot.assign(current, raw, bundle=bundle)
    assert new.revision == "c" * 64 and new.expected_identity != current.expected_identity
    with pytest.raises(ValueError):
        slot.lookup(session=new.session, bundle=bundle, profile_id="replacement", script="vllm_stop.sh")
    assert (slot.root / current.bundle).read_bytes() == old


def test_trial_floor_and_corrupt_record_are_not_empty(trial, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    empty = slot.initialize()
    raw = _package(source, files)
    future = raw.replace(f'"floor":"{__version__}"'.encode(), b'"floor":"999.0.0"')
    with pytest.raises(ValueError, match="floor"):
        slot.assign(empty, future, bundle=hashlib.sha256(future).hexdigest())
    (slot.root / empty.generation).write_bytes(b"{}")
    with pytest.raises(ValueError, match="record mismatch"):
        slot.summary()


@pytest.fixture
def heavy(trial, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    spec = yaml.safe_load(files["one.yaml"])
    spec["metadata"] = {"profile_revision": "b" * 64}
    files = {"one.yaml": yaml.safe_dump(spec).encode(), "vllm_stop.sh": files["vllm_stop.sh"],
             "vllm_one_start.sh": b"#!/bin/sh\n# trial\n"}
    plain = source.parent / "plain"
    plain.mkdir()
    for name, raw in files.items():
        (plain / name).write_bytes(raw)
    raw = _package(plain, files)
    current = slot.assign(slot.initialize(), raw, bundle=hashlib.sha256(raw).hexdigest())
    candidate = hs.Intent("trial", "canonical", current.revision, current.bundle, "vllm_one_start.sh",
                          ("0.80", "512", "auto"), current.session, 0.8)
    prod = source.parent / "profiles_root" / "current"
    files["vllm_one_start.sh"] = b"#!/bin/sh\n# productive\n"
    (plain / candidate.script).write_bytes(files[candidate.script])
    specs, scripts = build._stage_release(plain, prod)
    productive = replace(candidate, namespace="productive", session=None, bundle=build.content_id(files.items()))
    manifest = dict(profile_bundle_id=productive.bundle, entries=[json.loads(raw)["entry"]])
    (prod / "profile-manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(spec_loader, "SPECS_DIR", specs)
    monkeypatch.setenv("OS_ORGANISM_SPECS_DIR", str(specs))
    monkeypatch.setenv("OS_ORGANISM_SCRIPTS_DIR", str(scripts))
    return slot, candidate, productive


def _free(survey):
    return profile_inventory._Occupancy(survey, True, False, False, False)


@contextmanager
def _protected(launch):
    yield hs.Protection(launch, launch.image, "verified", "verified")


@pytest.mark.parametrize("namespace", ["productive", "trial"])
def test_heavy_fresh_local_survey(heavy, monkeypatch, namespace):
    slot, trial_start, productive = heavy
    start = trial_start if namespace == "trial" else productive
    dispatched = []
    calls = []
    identity = "3" * 64
    listing = f"{identity}|running\n"
    service = f"{identity}|running|true|false|false|42|false|always|runc|false|isolated|labels\n"
    inactive = "LoadState=loaded\nActiveState=inactive\nSubState=dead\nJob=\n"

    def probe(argv, *, timeout):
        calls.append(argv)
        assert 0 < timeout <= 8
        if argv[0] == "docker":
            assert argv[1:3] == ["--host", "unix:///var/run/docker.sock"]
            if argv[3] == "ps":
                assert "--all" in argv and "--no-trunc" in argv
                text = listing
            else:
                assert argv[3] == "inspect" and argv[-1] == identity
                template = argv[argv.index("--format") + 1]
                assert "DeviceRequests" in template and "RestartPolicy" in template
                assert "gepetto.profile_id" in template and ".Env" not in template
                text = inspected
        elif argv[0] == "systemctl":
            text = inactive
        else:
            assert argv[0] == "nvidia-smi"
            text = "pid\n"
        return subprocess.CompletedProcess(argv, 0, text.encode(), b"")

    monkeypatch.setattr(container_inspector, "_survey_run", probe)
    monkeypatch.setattr(hs, "_authorize", lambda launch: launch)
    monkeypatch.setattr(hs, "_protect", _protected)
    monkeypatch.setattr(hs, "_run", dispatched.append)

    # A productive or Trial label, an unowned GPU request, or a missing
    # inspection must each prevent dispatch.
    for inspected, count in ((service.replace("labels", "labels++"), 5),
                             (service.replace("isolated", "exposed"), 5), ("", 2)):
        calls.clear()
        with pytest.raises(PermissionError, match="Heavy"):
            hs.start_heavy(slot, start)
        assert not dispatched and len(calls) == count

    listing = f"{identity}|exited\n"
    inspected = f"{identity}|exited|false|false|false|0|false|always|runc|false|exposed|labels\n"
    calls.clear()
    with pytest.raises(PermissionError, match="Heavy"):
        hs.start_heavy(slot, start)
    assert len(calls) == 5 and not dispatched

    listing = f"{identity}|running\n" if namespace == "productive" else ""
    inspected = service
    calls.clear()
    hs.start_heavy(slot, start)
    assert len(calls) == (5 if listing else 4) and len(dispatched) == 1
    assert dispatched[0].device == slot.device
    listing = ""
    calls.clear()
    hs.start_heavy(slot, productive if namespace == "trial" else trial_start)
    assert len(calls) == 4 and len(dispatched) == 2
    assert dispatched[0].challenge != dispatched[1].challenge
    assert slot.clear(slot.summary()).state == "EMPTY"


def test_heavy_exact_authority_and_resolution(heavy, monkeypatch):
    slot, candidate, productive = heavy
    effects = []
    monkeypatch.setattr(hs, "_run", effects.append)
    with pytest.raises(PermissionError, match="authority"):
        hs.start_heavy(slot, candidate)
    monkeypatch.setattr(hs, "_authorize", lambda launch: launch)
    with pytest.raises(PermissionError, match="protection"):
        hs.start_heavy(slot, productive)
    monkeypatch.setattr(hs, "_protect", _protected)
    monkeypatch.setattr(container_inspector, "_survey_run", lambda *args, **kwargs: None)
    with pytest.raises(PermissionError, match="Heavy"):
        hs.start_heavy(slot, candidate)
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    for intent in (candidate, productive):
        for bad in (dict(namespace="other"), dict(profile="alias"), dict(bundle="0" * 64),
                    dict(revision="0" * 64), dict(session="old"), dict(script="vllm_stop.sh"),
                    dict(argv=("0.70", "512", "auto"))):
            with pytest.raises(ValueError):
                hs.start_heavy(slot, replace(intent, **bad))
    assert not effects
    script = spec_loader.SPECS_DIR.parent / "scripts" / productive.script
    script.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        hs.start_heavy(slot, productive)
    assert not effects


def test_heavy_preview_refused(trial, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    raw = _package(source, files)
    state = slot.assign(slot.initialize(), raw, bundle=hashlib.sha256(raw).hexdigest())
    intent = hs.Intent("trial", "canonical", state.revision, state.bundle, "vllm_one_start.sh",
                       ("0.70", "512", "auto"), state.session)
    with pytest.raises(PermissionError, match="Trial asset evidence refused"):
        hs.start_heavy(slot, intent)


def test_trial_durable_alias_withdrawal(trial, local_assets, monkeypatch):
    slot, source, files = trial
    _permit(monkeypatch)
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    spec = yaml.safe_load(files["one.yaml"])
    spec["profile"]["model"] = "fixture"
    files["one.yaml"] = yaml.safe_dump(spec).encode()
    (source / "one.yaml").write_bytes(files["one.yaml"])
    raw = _package(source, files)
    bundle = hashlib.sha256(raw).hexdigest()
    state = slot.assign(slot.initialize(), raw, bundle=bundle)
    original = local_assets["inputs"]["model"]
    part = original.source / "weights/part"
    other = part.parents[2] / "other"
    (other / "weights").mkdir(parents=True)
    alias = other / "weights/part"
    alias.hardlink_to(part)
    argv = ("0.70", "512", "auto")

    def approve(path, *, approved_argv=argv, **kwargs):
        host = "/" + path.as_posix().replace(":", "").lstrip("/")
        container = {"mounts": {"model": host + ":/model:ro"}}
        composition = spec["metadata"]["composition"]
        image = spec["profile"]["image"]
        upstream = local_assets["upstream"]
        settings = build._settings(upstream, image, files["one.yaml"], composition, container)
        return build.approve_trial_assets(
            slot, state, argv=approved_argv, upstream=upstream, image=image, configuration=files["one.yaml"],
            composition=composition, container=container, inputs={"model": replace(original, source=path)},
            approved_roots={"model": (path,)}, qualified_launch=build.content_id([("launch", settings)]), **kwargs,
        )

    def refused(reason):
        request = hs.Intent("trial", "canonical", state.revision, state.bundle, "vllm_one_start.sh",
                            argv, state.session)
        with pytest.raises(PermissionError, match=reason):
            hs.start_heavy(slot, request)

    record = slot.root / ".installed"
    approve(original.source, approved_argv=("0.71", "512", "auto"))
    refused("asset evidence refused")
    approve(original.source)
    refused("preview refused")
    old = record.read_bytes()
    state = slot.assign(state, raw, bundle=bundle)
    refused("asset evidence refused")
    approve(other)
    current = record.read_bytes()
    for invalid in (old, current[:-1], b"bad"):
        record.write_bytes(invalid)
        refused("asset evidence refused")
    record.write_bytes(current)
    # Mutation through a different name affects both saved components.
    alias.write_bytes(b"bad")
    with pytest.raises(ValueError, match="bytes mismatch"):
        approve(other, changed=(alias,))
    refused("asset evidence refused")
    with pytest.raises(ValueError, match="bytes mismatch"):
        approve(original.source)
    alias.write_bytes(b"abc")
    with _payload_io(monkeypatch) as counts:
        approve(original.source)
        approve(other)
        approve(original.source)
    assert counts["model"] == [6, 0]
    # Process loss after withdrawal and before final atomic publication.
    with monkeypatch.context() as patch:
        publish = os.replace

        def interrupt(stage, target):
            if target == record and record.exists():
                raise InterruptedError
            publish(stage, target)

        patch.setattr(os, "replace", interrupt)
        with pytest.raises(InterruptedError):
            approve(other, changed=(part,))
    refused("asset evidence refused")
    with _payload_io(monkeypatch) as counts:
        approve(other)
        approve(original.source)
    assert counts["model"] == [6, 0]


def test_heavy_protection_and_device_evidence(heavy, monkeypatch):
    slot, candidate, productive = heavy
    monkeypatch.setattr(hs, "_authorize", lambda launch: launch)
    monkeypatch.setattr(hs, "_run", lambda launch: pytest.fail("unsafe dispatch"))
    monkeypatch.setattr(hs, "_protect", _protected)
    for fault in (dict(complete=False), dict(active=True), dict(conflicting=True),
                  dict(restartable=True), dict(active=None), dict(survey=None)):
        monkeypatch.setattr(profile_inventory, "_observe_device", lambda survey: replace(_free(survey), **fault))
        with pytest.raises(PermissionError, match="Heavy"):
            hs.start_heavy(slot, productive)
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    for fault in (dict(verified_image="other"), dict(assets=None), dict(resources=None), dict(launch=None)):
        @contextmanager
        def invalid(launch):
            with _protected(launch) as proof:
                yield replace(proof, **fault)

        monkeypatch.setattr(hs, "_protect", invalid)
        with pytest.raises(PermissionError, match="unverified"):
            hs.start_heavy(slot, candidate)


# Run only the staged app in an independent interpreter, with the same trusted
# Device root. A forced exit after recording bypasses all Python cleanup.
_HEAVY_PROCESS = """
import json, os, sys
from pathlib import Path
from contextlib import nullcontext
from app.core import resolver as h, profile_inventory as s
base = Path.cwd().parent
slot = s.TrialSlot("scratch", base / "slot", agent_root=Path.cwd(), profiles_root=base / "profiles_root")
values = json.loads(sys.argv[1])
values["argv"] = tuple(values["argv"])
intent = h.Intent(**values)
mode = sys.argv[2]
s._authorize_trial = lambda q: q
s._trial_occupancy = lambda q: (q, True, True)
h._authorize = lambda q: q
h._protect = lambda q: nullcontext(h.Protection(q, q.image, "verified", "verified"))
s._observe_device = lambda q: s._Occupancy(q, mode != "unknown", False, False, False)
def record(q):
    assert q.intent == intent and q.intent.namespace.encode() in q.script_bytes
    with (base / "effects").open("a") as out:
        print(q.challenge, file=out)
    if mode == "crash":
        os._exit(19)
h._run = record
if mode == "busy":
    current = slot.summary()
    for operation in (lambda: h.start_heavy(slot, intent), lambda: slot.clear(current),
                      lambda: slot.assign(current, (slot.root / current.bundle).read_bytes(), bundle=current.bundle)):
        try:
            operation()
        except FileExistsError:
            continue
        raise AssertionError("concurrent Device mutation")
elif mode == "unknown":
    try:
        h.start_heavy(slot, intent)
    except PermissionError as exc:
        assert "unresolved" in str(exc)
    else:
        raise AssertionError("unobserved retry")
else:
    h.start_heavy(slot, intent)
"""


def test_heavy_process_exclusion_and_recovery(heavy, monkeypatch):
    slot, candidate, productive = heavy
    agent = slot.root.parent / "agent_root"
    shutil.copytree(DEVICE_AGENT_ROOT / "app", agent / "app", ignore=shutil.ignore_patterns("__pycache__"))
    effects = agent.parent / "effects"

    def child(intent, mode):
        result = subprocess.run([sys.executable, "-c", _HEAVY_PROCESS, json.dumps(vars(intent)), mode],
                                cwd=agent, capture_output=True, text=True, timeout=30,
                                env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
        assert result.returncode == (19 if mode == "crash" else 0), result.stderr

    def approve(launch):
        child(productive, "busy")
        return launch

    def timeout(launch):
        child(productive, "busy")
        assert launch.intent == candidate and b"trial" in launch.script_bytes
        effects.write_text(launch.challenge + "\n")
        raise subprocess.TimeoutExpired(launch.intent.script, 1)

    monkeypatch.setattr(hs, "_authorize", approve)
    monkeypatch.setattr(hs, "_protect", _protected)
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    monkeypatch.setattr(hs, "_run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        hs.start_heavy(slot, candidate)
    child(productive, "unknown")
    assert len(effects.read_text().splitlines()) == 1
    child(productive, "crash")
    child(candidate, "unknown")
    recorded = effects.read_text().splitlines()
    assert len(recorded) == 2
    child(candidate, "free")
    assert len(set(effects.read_text().splitlines())) == 3


def test_heavy_cancellation_releases_only_after_dispatch(heavy, monkeypatch):
    slot, candidate, productive = heavy
    other = slot.root.parent / "other"
    other.mkdir()
    device = profile_inventory.TrialSlot("other", other, agent_root=slot.root.parent / "agent_root",
                                         profiles_root=slot.root.parent / "profiles_root")
    device.initialize()
    recorded = []

    def dispatch(launch):
        recorded.append(launch.device)
        if launch.device == slot.device:
            with pytest.raises(FileExistsError):
                slot.clear(slot.summary())
            hs.start_heavy(device, productive)
            raise asyncio.CancelledError

    monkeypatch.setattr(hs, "_authorize", lambda launch: launch)
    monkeypatch.setattr(hs, "_protect", _protected)
    monkeypatch.setattr(profile_inventory, "_observe_device", _free)
    monkeypatch.setattr(hs, "_run", dispatch)
    with pytest.raises(asyncio.CancelledError):
        hs.start_heavy(slot, candidate)
    assert recorded == ["scratch", "other"]
    current = slot.summary()
    assert slot.clear(current).state == "EMPTY"


@pytest.fixture
def productive_install(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from os_organism.EC.device_agents.app.main import app

    from ._release_fixture import generate_baseline_release

    flat = tmp_path / "flat"
    generate_baseline_release(flat, tmp_path / "stage")
    tar = tmp_path / "full.tar.gz"
    build.build_bundle("dgx_spark", tar, profiles_dir=flat, client_id=CLIENT_ID, today=FIXED_DAY)
    unpacked = _extract(tar, tmp_path / "productive_install")
    release, manifest = _load_manifests(unpacked)
    agent, profiles = tmp_path / "agent", tmp_path / "profiles"
    for base, identity in ((agent, release.release_id), (profiles, manifest.profile_bundle_id)):
        target = base / "releases" / identity
        target.parent.mkdir(parents=True)
        (unpacked / base.name).rename(target)
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(base / "current"))
        else:
            (base / "current").symlink_to(target, target_is_directory=True)
    (agent / ".deploy.lock").touch()
    (agent / "config").mkdir()
    monkeypatch.setattr(profile_inventory, "_AGENT", agent)
    monkeypatch.setattr(profile_inventory, "_PROFILES", profiles)
    monkeypatch.setattr(profile_inventory.agent_info, "_RELEASE_MANIFEST",
                        (agent / "current").resolve() / "release-manifest.json")
    monkeypatch.setattr(spec_loader, "SPECS_DIR", profiles / "current" / "specs")
    scripts = profiles / "current" / "scripts"
    monkeypatch.setenv("OS_ORGANISM_SPECS_DIR", str(spec_loader.SPECS_DIR))
    monkeypatch.setenv("OS_ORGANISM_SCRIPTS_DIR", str(scripts))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    state = agent / "config" / "heavy"
    image = "sha256:" + "c" * 64
    cid = "d" * 64
    calls = []
    external = dict(cid="", unit="ActiveState=inactive\nSubState=dead\nJob=", timeout=False, removed=[], surveys=0)

    def probe(cmd, *, timeout, pass_fds=()):
        if cmd[0] == "docker":
            assert cmd[:3] == ["docker", "--host", "unix:///var/run/docker.sock"]
            if cmd[3] in ("stop", "rm"):
                assert len(set(pass_fds)) == 2 and cmd[4:] == [cid] and external["cid"] == cid
                if external.get("trial_stop"):
                    calls.append(cmd)
        if cmd[0] == "systemctl":
            text = f"LoadState=loaded\n{external['unit']}\n"
        elif cmd[0] == "nvidia-smi":
            text = "pid\n"
        elif cmd[3] == "image":
            if external.get("missing_image"):
                return subprocess.CompletedProcess(cmd, 1, b"", b"image unavailable")
            ref = cmd[-1]
            text = external.get("image", image) + "|" + external.get("repo", ref if "@" in ref else "") + "\n"
        elif cmd[3] == "ps":
            if ".Names" not in cmd[-1]:
                external["surveys"] += 1
            value = external["name"] if ".Names" in cmd[-1] else external.get("status", "running")
            text = external["cid"] + "|" + value + "\n" if external["cid"] else ""
        elif cmd[3] == "stop":
            external["status"] = "exited"
            text = cid + "\n"
        elif cmd[3] == "rm":
            assert len(set(pass_fds)) == 2
            assert cmd[4:] == [cid] and external["status"] in {"created", "dead", "exited"}
            if external.get("failed_cleanup"):
                return subprocess.CompletedProcess(cmd, 1, b"", b"private-host-token")
            text = cid + "\n"
            external["removed"].append((cid, external["surveys"]))
            external.update(cid="", status="running")
        else:
            assert cmd[3] == "inspect"
            status = external.get("status", "running")
            running = "false" if status in {"created", "dead", "exited"} else "true"
            pid = "0" if running == "false" else "42"
            dead = str(status == "dead").lower()
            if "RestartPolicy" in cmd[-2] and "DeviceRequests" in cmd[-2]:
                text = f"{cmd[-1]}|{status}|{running}|false|false|{pid}|{dead}|no|runc|false|exposed|labels++\n"
            else:
                if cmd[-1] != external["cid"]:
                    return subprocess.CompletedProcess(cmd, 1, b"", b"private-host-token")
                owner = external.get("owner", {})
                fields = {
                    "{{.Id}}": owner.get("id", ""),
                    "{{.Name}}": "/" + owner.get("name", ""),
                    "{{.Image}}": owner.get("image", ""),
                    "{{.HostConfig.Memory}}": external.get("cap", ""),
                    "{{.HostConfig.MemorySwap}}": external.get("swap", ""),
                    '{{index .Config.Labels "gepetto.profile_id"}}': owner.get("profile", ""),
                    '{{index .Config.Labels "gepetto.profile_revision"}}': owner.get("revision", ""),
                    "{{.HostConfig.RestartPolicy.Name}}": owner.get("policy", "no"),
                    "{{.State.Status}}": status,
                    "{{.State.Running}}": running,
                    "{{.State.Pid}}": pid,
                    "{{.State.Dead}}": dead,
                    "{{.State.Paused}}": owner.get("paused", "false"),
                    "{{.State.Restarting}}": str(status == "restarting").lower(),
                }
                for key in ("candidate_session_id", "candidate_bundle_id"):
                    fields['{{json (index .Config.Labels "gepetto.' + key + '")}}'] = json.dumps(owner.get(key, ""))
                parts = cmd[-2].split("|")
                for key in parts:
                    if key.startswith("productive{{range"):
                        trial = owner.get("trial")
                        count = sum(k in owner for k in ("candidate_session_id", "candidate_bundle_id") if k in key)
                        fields[key] = "productive" + "+" * (count + int(bool(trial and trial in key)))
                text = "|".join(fields[key] for key in parts) + "\n"
        return subprocess.CompletedProcess(cmd, 0, text.encode(), b"")

    def process(cmd, **kwargs):
        calls.append(cmd)
        assert len(set(kwargs.pop("pass_fds"))) == 2
        assert kwargs == dict(timeout=120, capture_output=True)
        code, script = cmd[4], Path(cmd[5])
        assert script.parent == external.get("scripts", scripts).resolve()
        if script.name.endswith("_stop.sh"):
            assert f"readonly owned={cid}\n" in code and 'stop "$owned" || exit' in code
            assert external["cid"] == cid
            external["cid"] = ""
        else:
            assert "--pull=never" in code and f"readonly pinned={image}\n" in code
            assert cmd[6:] == external["argv"]
            if external["timeout"]:
                raise subprocess.TimeoutExpired(cmd, 120)
            external.update(cid=cid, status="running", name=external["launch_name"])
            external["owner"] = dict(id=cid, name=external["name"], profile=external["profile"],
                                     image=image, revision=external["revision"])
        return subprocess.CompletedProcess(cmd, 0, (cid + "\n").encode(), b"private-host-token")

    monkeypatch.setattr(container_inspector, "_survey_run", probe)
    monkeypatch.setattr(hs, "_PROCESS", process)
    client = TestClient(app)

    def post(action, body):
        return client.post("/runtime/v2/heavy/" + action, json=body)

    def select(entry):
        spec = spec_loader.load_spec(entry.profile_id)
        budget = spec["constraints"]["kv_cache_budget"]["base_range"]["min"]
        result = hs._resolve_spec(hs.ResolveRequest(profile_id=entry.profile_id, overrides={"kv_cache_budget": budget}),
                                  spec, inspect_runtime=False)
        argv = result.effective_launch.exec.argv
        name = spec["qualified"]["container_name"]
        external.update(name=name, launch_name=name, profile=entry.profile_id,
                        revision=spec["metadata"]["profile_revision"], argv=argv)
        common = dict(namespace="productive", profile_id=entry.profile_id)
        start = dict(common, profile_revision=external["revision"], profile_bundle_id=manifest.profile_bundle_id,
                     overrides={"kv_cache_budget": budget}, effective=result.effective_launch.preview.effective)
        return ("start", start), ("stop", dict(common, expected_instance_id=cid))

    return manifest.entries, select, post, state, external, calls


def test_installed_trial_stop(productive_install, trial, monkeypatch):
    _, _, post, state, external, calls = productive_install
    _, source, files = trial
    state.mkdir()
    slot = profile_inventory.TrialSlot("local", state, agent_root=profile_inventory._AGENT / "releases",
                                       profiles_root=profile_inventory._PROFILES)
    raw = _package(source, files)
    bundle = hashlib.sha256(raw).hexdigest()
    with monkeypatch.context() as approval:
        _permit(approval)
        first = slot.assign(slot.initialize(), raw, bundle=bundle)
        second = slot.assign(first, raw, bundle=bundle)
    cid = "d" * 64
    labels = dict(candidate_session_id=first.session, candidate_bundle_id=bundle)
    body = dict(namespace="trial", profile_id="canonical", expected_instance_id=cid, **labels)
    request = hs.TrialStop(**body)
    owner = dict(id=cid, name="vllm_one", profile="canonical", **labels)
    external.update(trial_stop=True, cid=cid, name="vllm_one", owner=owner, missing_image=True)
    for fault in (dict(candidate_session_id="A" * 64), dict(candidate_bundle_id=None),
                  dict(namespace="productive"), dict(expected_instance_id="d"), dict(preview=True)):
        with pytest.raises(ValueError):
            hs.stop_trial(request.model_copy(update=fault))
    with profile_inventory._activation():
        assert post("stop", body).status_code == 409
    with slot._guard():
        with pytest.raises(FileExistsError):
            hs.stop_trial(request)
    with monkeypatch.context() as preview:
        preview.setenv("OS_ORGANISM_SPECS_DIR", str(source))
        assert post("stop", body).status_code == 424
    external.update(name="other", owner=dict(owner, name="other"))
    assert post("stop", body).status_code == 409
    external.update(name=owner["name"], owner=owner, status="restarting")
    assert post("stop", body).status_code == 409
    external["status"] = "running"
    assert post("stop", dict(body, candidate_session_id=second.session)).status_code == 409
    for fault in (dict(candidate_session_id=""), dict(candidate_bundle_id="e" * 64),
                  dict(profile="other"), dict(policy="always"), dict(id="f" * 64), dict(name="trt_other")):
        external["owner"] = {**owner, **fault}
        assert post("stop", body).status_code == 409
    for missing in ({"candidate_session_id"}, {"candidate_bundle_id"}, set(labels)):
        external["owner"] = {k: v for k, v in owner.items() if k not in missing}
        assert post("stop", body).status_code == 409
    external["owner"] = dict(owner, paused="true")
    assert post("stop", body).status_code == 424
    external["owner"] = owner
    assert not calls
    assert post("stop", body).json() == dict(outcome="OFF", instance_id=cid)
    assert [cmd[3:] for cmd in calls] == [["stop", cid], ["rm", cid]]
    assert slot.summary() == second

    (state / "candidate_current").write_bytes(b"damaged")
    (state / ".writer").touch()
    external.update(cid=cid, status="exited")
    assert hs.stop_trial(request).instance_id == cid
    assert calls[-1][3:] == ["rm", cid] and len(calls) == 3
    external["cid"] = "e" * 64
    assert post("stop", body).json() == dict(outcome="OFF", instance_id=cid)
    assert external["cid"] == "e" * 64 and len(calls) == 3


def test_trial_stop_races(productive_install, monkeypatch):
    _, _, post, _, external, calls = productive_install
    cid = "d" * 64
    labels = dict(candidate_session_id="a" * 64, candidate_bundle_id="b" * 64)
    body = dict(namespace="trial", profile_id="canonical", expected_instance_id=cid, **labels)
    owner = dict(id=cid, name="trt_test", profile="canonical", **labels)
    external.update(trial_stop=True, cid=cid, name="trt_test", owner=owner)
    probe = container_inspector._survey_run

    def race(cmd, **options):
        result = probe(cmd, **options)
        if cmd[3] == change:
            external["cid"] = cid if change == "rm" else "e" * 64
        return result

    monkeypatch.setattr(container_inspector, "_survey_run", race)
    change = "inspect"
    assert post("stop", body).status_code == 409 and not calls
    external["cid"] = cid
    change = "rm"
    assert post("stop", body).status_code == 424
    assert [cmd[3:] for cmd in calls] == [["stop", cid], ["rm", cid]]
    calls.clear()
    external["status"] = "running"
    change = "stop"
    assert post("stop", body).json() == dict(outcome="OFF", instance_id=cid)
    assert [cmd[3:] for cmd in calls] == [["stop", cid]] and external["cid"] == "e" * 64


def test_installed_productive_lifecycle(productive_install, monkeypatch):
    entries, select, post, state, external, calls = productive_install
    assert len(entries) == 6
    for index, entry in enumerate(entries):
        start, stop = select(entry)
        assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
        assert post(*start).status_code == 409
        assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
        if index == 0:
            _permit(monkeypatch)
            slot = profile_inventory.TrialSlot("local", state, agent_root=profile_inventory._AGENT / "releases",
                                               profiles_root=profile_inventory._PROFILES)
            assert slot.initialize().state == "EMPTY"
        assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
        assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert len(calls) == 24


def test_installed_precreation_retry(productive_install, monkeypatch, tmp_path):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(next(e for e in entries if e.config is None))
    bash = Path("C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "/bin/bash")
    assert bash.is_file(), "generated launch ID proof requires local Bash"
    runner = hs._PROCESS
    fake = tmp_path / "docker"
    fake.write_bytes(b'#!/bin/bash\nprintf "%s\\n" "$3" >> operations\n'
                     b'if [[ $3 == run ]]; then printf "%s\\n" "$@" > launch; printf "%s" "$RECEIPT"; fi\n'
                     b'if [[ $3 == stop || $3 == rm ]]; then printf "%s\\n" "$4" >> targets; fi\n')
    fake.chmod(0o755)
    env = {"HOME": tmp_path.as_posix(), "PATH": ".", "MSYS2_ARG_CONV_EXCL": "*"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]

    def process(cmd, **kwargs):
        # Redirect only the generated /tmp provenance write to scratch.
        # Keep PATH confined to the fake Docker for both attempts and stop.
        script = Path(cmd[5])
        copy = tmp_path / script.name
        copy.write_bytes(script.read_bytes().replace(b'MANIFEST_PATH="/tmp/', b'MANIFEST_PATH="./'))
        helpers = "cat() { /usr/bin/cat; }\ngrep() { /usr/bin/grep \"$@\"; }\n"
        result = subprocess.run([str(bash), *cmd[1:4], helpers + cmd[4], copy.name, *cmd[6:]],
                                env=env, cwd=tmp_path,
                                **{k: v for k, v in kwargs.items() if os.name != "nt" or k != "pass_fds"})
        if result.returncode == 0:
            runner(cmd, **kwargs)  # supply simulated daemon state for inspection
        return result

    monkeypatch.setattr(hs, "_PROCESS", process)
    result = post(*start)
    assert result.status_code == 424 and "secrets" not in result.text
    assert not calls
    operations = tmp_path / "operations"
    assert not operations.exists()
    env["HF_TOKEN"] = "fixture"
    env["RECEIPT"] = "d" * 64 + "\n"
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert operations.read_text().splitlines() == ["run", "stop", "rm"]
    launch = (tmp_path / "launch").read_text().splitlines()
    assert "--detach" in launch and "sha256:" + "c" * 64 in launch
    assert "gepetto.profile_id=" + external["profile"] in launch
    assert "gepetto.profile_revision=" + external["revision"] in launch
    assert (tmp_path / "targets").read_text().splitlines() == ["d" * 64] * 2
    assert len(calls) == 2
    # Even a matching namesake and a zero script exit cannot supply a missing
    # Docker receipt. Each independent simulation starts with a vacant daemon.
    for receipt in ("", "d" * 12 + "\n", env["RECEIPT"] * 2, "e" * 64 + "\n"):
        external["cid"] = ""
        env["RECEIPT"] = receipt
        response = post(*start)
        assert response.status_code == 424 and response.json() == {"detail": "Heavy outcome unverified"}
    assert operations.read_text().splitlines() == ["run", "stop", "rm"] + ["run"] * 4
    # Reuse the same generated bytes under Trial mediation, with the
    # intercepted Docker as the only executable on PATH.
    env["RECEIPT"] = "e"*64 + "\n"
    launch_cmd = calls[0]
    trial_cmd = container_inspector.mediated_command(
        launch_cmd[5], launch_cmd[6:], external["name"],
        reference=spec_loader.load_spec(external["profile"])["profile"]["image"],
        pinned="sha256:"+"c"*64, trial=("a"*64, "b"*64))
    result = subprocess.run([str(bash), *trial_cmd[1:4], 'cat() { /usr/bin/cat; }\n' + trial_cmd[4],
                             Path(trial_cmd[5]).name, *trial_cmd[6:]], env=env, cwd=tmp_path, capture_output=True)
    assert result.stdout == env["RECEIPT"].encode() and result.returncode == 0
    labeled = (tmp_path / "launch").read_text().splitlines()
    assert "gepetto.candidate_session_id="+"a"*64 in labeled
    assert "gepetto.candidate_bundle_id="+"b"*64 in labeled


def test_installed_off_without_stop(productive_install):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    inactive = external["unit"]
    external["unit"] = "ActiveState=active\nSubState=running\nJob="
    response = post(*start)
    assert response.status_code == 424 and response.json() == {"detail": "Heavy occupancy unresolved"}
    assert not calls
    external["unit"] = inactive
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    external["status"] = "exited"
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    external["status"] = "exited"
    other, _ = select(entries[1])
    external["name"] = external["owner"]["name"]
    assert post(*other).json() == dict(outcome="STARTED", instance_id="d" * 64)
    external["cid"] = ""
    select(entries[0])
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    assert len(calls) == 4


def test_installed_reattach_replacement(productive_install, monkeypatch):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    # A BL-143 attach need not have originated from this Agent.
    cid = "d" * 64
    external.update(cid=cid, owner=dict(id=cid, name=external["name"], profile=external["profile"]))
    # Valid same-name, same-profile replacement before selection.
    other = "e" * 64
    external.update(cid=other, owner={**external["owner"], "id": other})
    assert post(*stop).status_code == 409 and not calls
    external.update(cid=cid, owner={**external["owner"], "id": cid})
    runner = hs._PROCESS

    def replaced(cmd, **kwargs):
        result = runner(cmd, **kwargs)
        external["cid"] = "e" * 64
        return result

    monkeypatch.setattr(hs, "_PROCESS", replaced)
    assert post(*stop).status_code == 424
    assert len(calls) == 1 and external["cid"] == "e" * 64
    external["status"] = "exited"
    assert post(*start).status_code == 409
    assert len(calls) == 1


def test_installed_launch_evidence(productive_install, monkeypatch):
    entries, select, post, _, external, calls = productive_install
    start, stop = select(entries[0])
    runner = hs._PROCESS

    def substituted(cmd, **kwargs):
        result = runner(cmd, **kwargs)
        external["owner"].update(fault)
        return result

    monkeypatch.setattr(hs, "_PROCESS", substituted)
    for fault in (dict(id="a" * 64), dict(profile="other"), dict(name="other"), dict(policy="always"),
                  dict(image="sha256:" + "b" * 64), dict(revision="f" * 64),
                  dict(trial="gepetto.candidate_session_id"), dict(trial="gepetto.candidate_bundle_id")):
        external["cid"] = ""
        before = len(calls)
        response = post(*start)
        assert response.status_code == 424 and response.json() == {"detail": "Heavy outcome unverified"}
        assert len(calls) == before + 1
    # A replacement between the two name reads must never receive a stop.
    external["owner"].pop("trial")
    lookup = container_inspector.named_container
    seen = []

    def replace_after_select(name):
        selected = lookup(name)
        seen.append(selected)
        external["cid"] = "e" * 64
        return selected

    monkeypatch.setattr(container_inspector, "named_container", replace_after_select)
    before = len(calls)
    assert post(*stop).status_code == 424
    assert seen == ["d" * 64] and len(calls) == before


def test_installed_direct_start(productive_install):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    with profile_inventory._deployment() as (slot, _, _):
        intent = hs.Intent("productive", external["profile"], external["revision"], start[1]["profile_bundle_id"],
                           entries[0].start_script, tuple(external["argv"]))
    with pytest.raises(PermissionError):
        hs.start_heavy(slot, intent)
    with pytest.raises(PermissionError, match="installed start"):
        hs.start_heavy(slot, replace(intent, namespace="trial", session="a" * 64))
    with pytest.raises(PermissionError):
        hs.start_heavy(None, intent)
    with pytest.raises(hs.HeavyConflict):
        hs.mutate_productive(intent)
    request = hs.HeavyStart(**start[1])
    with pytest.raises(hs.HeavyConflict):
        hs.mutate_productive(request.model_copy(update={"profile_revision": "f" * 64}))
    assert not calls
    inactive = external["unit"]
    external["unit"] = "ActiveState=active\nSubState=running\nJob="
    with pytest.raises(PermissionError):
        hs.mutate_productive(request)
    external["unit"] = inactive
    assert hs.mutate_productive(request).instance_id == "d" * 64
    with pytest.raises(PermissionError, match="Heavy active"):
        hs.start_ollama()
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)


def test_installed_refusals(productive_install, caplog):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    for invalid in (dict(profile_id="other"), dict(profile_bundle_id="e" * 64),
                    dict(profile_revision="f" * 64), dict(effective={}),
                    dict(overrides={"kv_cache_budget": 0.0})):
        assert post("start", {**start[1], **invalid}).status_code == 409
    with profile_inventory._deployment():
        assert post(*start).status_code == 409
    inactive = external["unit"]
    external["unit"] = "private-host-token"
    assert post(*start).json() == {"detail": "Heavy occupancy unresolved"}
    assert "Heavy occupancy unresolved" in caplog.text and "private-host-token" not in caplog.text
    for unit in ("ActiveState=inactive\nSubState=dead\nJob=23", "ActiveState=inactive\nSubState=dead", ""):
        external["unit"] = unit
        assert post(*start).status_code == 424
    external.update(unit=inactive, cid="e" * 64)
    assert post(*stop).status_code == 409
    external["cid"] = ""
    assert not calls
    external["timeout"] = True
    assert post(*start).status_code == 424
    external["timeout"] = False
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    assert len(calls) == 2


def test_installed_image_binding(productive_install):
    entries, select, post, state, external, calls = productive_install
    tagged = pinned = None
    for entry in entries:
        if "@" in spec_loader.load_spec(entry.profile_id)["profile"]["image"]:
            pinned = entry
        else:
            tagged = entry
    start, _ = select(pinned)
    external["repo"] = "repo@sha256:" + "e" * 64
    assert post(*start).status_code == 424
    start, _ = select(tagged)
    external.update(image="tag-only", repo="")
    assert post(*start).status_code == 424
    assert not calls


@pytest.mark.parametrize(("revision_changed", "image_changed"), [(True, False), (False, True), (True, True)])
def test_installed_stop_across_updates(productive_install, revision_changed, image_changed):
    entries, select, post, _, external, calls = productive_install
    start, stop = select(entries[0])
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    if revision_changed:
        external["owner"]["revision"] = "a" * 64
    if image_changed:
        external["owner"]["image"] = "sha256:" + "b" * 64
    external["missing_image"] = revision_changed and image_changed
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert not external["cid"] and len(calls) == 2
    if external["missing_image"]:
        assert post(*start).status_code == 424
        assert len(calls) == 2


@pytest.mark.parametrize("inactive", ["created", "dead", "exited"])
def test_installed_reclaim_after_update(productive_install, inactive):
    entries, select, post, _, external, calls = productive_install
    start, _ = select(entries[0])
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    external["status"] = inactive
    external["owner"].update(image="sha256:" + "b" * 64, revision="a" * 64)
    external["missing_image"] = True
    assert post(*start).status_code == 424
    assert not external["removed"]
    external["missing_image"] = False
    external["failed_cleanup"] = True
    assert post(*start).status_code == 424
    assert len(calls) == 1 and not external["removed"]
    external["failed_cleanup"] = False
    assert post(*start).json() == dict(outcome="STARTED", instance_id="d" * 64)
    (removed, before), = external["removed"]
    # One absence check and a second pair of occupancy snapshots after removal.
    assert removed == "d" * 64 and external["surveys"] >= before + 3
    assert len(calls) == 2 and external["owner"]["revision"] == external["revision"]


def test_installed_substitution(productive_install, caplog):
    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    root = profile_inventory._PROFILES / "current"
    for path in (root / "scripts" / entries[0].start_script, root / "specs" / entries[0].spec,
                 root / "profile-manifest.json", profile_inventory._AGENT / "current/app/__init__.py"):
        raw = path.read_bytes()
        path.write_bytes(raw + b"x")
        assert post(*start).status_code == 424
        path.write_bytes(raw)
    assert not calls
    assert post(*start).status_code == 200
    external["cid"] = "e" * 64
    assert post(*stop).status_code == 409
    external["cid"] = "d" * 64
    original = external["owner"]
    for fault in (dict(trial="gepetto.candidate_session_id"), dict(trial="gepetto.candidate_bundle_id"),
                  dict(profile="private-foreign-profile"), dict(profile=""), dict(name="other"),
                  dict(policy="always"), dict(paused="true")):
        external["owner"] = {**original, **fault}
        for command, status in ((stop, "running"), (start, "exited")):
            external["status"] = status
            response = post(*command)
            assert response.status_code == (424 if "paused" in fault else 409)
            assert "private-foreign-profile" not in response.text
    assert "private-foreign-profile" not in caplog.text
    assert len(calls) == 1 and not external["removed"]


def test_installed_competing_calls_and_recovery(productive_install, monkeypatch):
    from threading import Event

    entries, select, post, state, external, calls = productive_install
    start, stop = select(entries[0])
    arrived, resume = Event(), Event()
    runner = hs._PROCESS

    def interrupted(*args, **kwargs):
        result = runner(*args, **kwargs)
        arrived.set()
        assert resume.wait(15)
        raise subprocess.TimeoutExpired(result.args, 120)

    monkeypatch.setattr(hs, "_PROCESS", interrupted)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(post, *start)
        try:
            assert arrived.wait(15)
            assert post(*start).status_code == post(*stop).status_code == 409
            with pytest.raises(FileExistsError):
                hs.start_ollama()
        finally:
            resume.set()
        assert first.result().status_code == 424
    assert len(calls) == 1
    assert post(*start).json()["detail"] == "Heavy active"
    # Even if the daemon already removed it, the timed-out stop cannot report OFF.
    response = post(*stop)
    assert response.status_code == 424 and response.json() == {"detail": "Heavy outcome unverified"}
    assert len(calls) == 2 and not external["cid"]
    monkeypatch.setattr(hs, "_PROCESS", runner)
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert not external["cid"]


def test_installed_refuses_alias_and_uncertain_slot(productive_install):
    entries, select, post, state, external, calls = productive_install
    entry = next(e for e in entries if e.config)
    start, stop = select(entry)
    scripts = profile_inventory._PROFILES / "current" / "scripts"
    alias = scripts / "other_start.sh"
    alias.write_bytes((scripts / entry.start_script).read_bytes())
    assert post(*start).status_code == 424
    alias.unlink()
    config = scripts / entry.config
    saved = config.read_bytes()
    config.write_bytes(saved + b"x")
    assert post(*start).status_code == 424
    config.write_bytes(saved)
    state.mkdir(exist_ok=True)
    assert not calls
    assert post(*start).status_code == 200
    (state / "candidate_current").write_bytes(b"broken")
    assert post(*start).status_code == 424
    external["missing_image"] = True
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert post(*stop).json() == dict(outcome="OFF", instance_id="d" * 64)
    assert len(calls) == 2


# Exercise the actual release in a fresh interpreter. Only EC, survey commands
# and the simulated filesystem failure are external to the installed operation.
_TRIAL_SETUP = r"""
import hashlib
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app.core import profile_inventory as inv
from app.core._trial_deploy import _readback, _receive
from app.platform.linux import container_inspector

agent = Path.cwd().parents[1]
inv._AGENT = agent
inv._PROFILES = agent.parent / "profiles"
root = agent / "config/heavy"
pointer = root / "candidate_current"
record = root / ".installed"
target, release, candidates = json.load(sys.stdin)
encode = inv._canonical
busy = False
"""

_TRIAL_SURVEY = r"""
def survey(cmd, **kwargs):
    if cmd[0] == "systemctl":
        unit = "active\nSubState=running" if busy else "inactive\nSubState=dead"
        text = f"LoadState=loaded\nActiveState={unit}\nJob=\n"
    elif cmd[0] == "nvidia-smi":
        text = "pid\n"
    else:
        assert cmd[3] == "ps"
        text = ""
    return subprocess.CompletedProcess(cmd, 0, text.encode(), b"")

container_inspector._survey_run = survey
"""

_TRIAL_DRIVER = _TRIAL_SETUP + _TRIAL_SURVEY + r"""
from app.core import resolver
from unittest.mock import MagicMock

store = MagicMock()
store.check_before_launch.return_value.blocked = False
resolver.CapabilityStore = lambda: store
image = "sha256:" + "f"*64
reference = candidates["A"]["launch"]["image"]
def inspect(cmd, **kwargs):
    if cmd[0] == "docker" and cmd[3] == "image":
        assert cmd[1:3] == ["--host", "unix:///var/run/docker.sock"]
        if cmd[-1] in (image, "sha256:"+"e"*64):
            text = json.dumps(cmd[-1]) + '\n{"Entrypoint":["vllm","serve"]}\n'
        else:
            assert cmd[-1] == reference
            text = image + "|" + reference + "\n"
        return subprocess.CompletedProcess(cmd, 0, text.encode(), b"")
    return survey(cmd, **kwargs)
container_inspector._survey_run = inspect
container_inspector._trial_memory_facts = lambda: dict(total_mib=120*1024, available_mib=100*1024)

def precheck(state, refused=False, **extra):
    source = Path(candidates["A"]["launch"]["assets"]["inputs"]["model"]["source"])
    def audit(event, args):
        if event in ("open", "os.listdir", "os.scandir") and isinstance(args[0], str):
            if Path(args[0]).is_relative_to(source):
                raise AssertionError("asset payload access")
        if event == "subprocess.Popen":
            raise AssertionError("unexpected dispatch")
    watching = True
    sys.addaudithook(lambda event, args: watching and audit(event, args))
    try:
        plan = resolver._precheck_trial(profile=state["display_name"], revision=state["revision"],
                                        session=state["session"], bundle=state["bundle"], **extra)
        if state["bundle"] == hashlib.sha256(candidates["plain"]["raw"].encode()).hexdigest():
            assert plan is None
        else:
            assert plan["memory_bytes"] == plan["memory_swap_bytes"] == 89 << 30
    except (PermissionError, ValueError, TypeError):
        if not refused:
            raise
    else:
        assert not refused
    finally:
        watching = False

def drive(previous, key=None, fault="", changed=()):
    global busy
    raw, launch, bundle = None, None, None
    if key:
        candidate = candidates[key]
        raw = candidate["raw"].encode()
        launch = candidate["launch"].copy()
        bundle = hashlib.sha256(raw).hexdigest()
    order = dict(target=target, release=release, previous=previous, changed=changed,
                 operation="assign" if key else "clear" if previous else "initialize",
                 launch=launch, bundle=bundle)
    if fault == "target":
        order["target"] = dict(target, device_id="other")
    if fault == "release":
        order["release"] = "1"*64
    if fault == "launch":
        launch["revision"] = "1"*64
    if fault == "override":
        launch.update(budget=0.8, argv=["0.80", "512", "auto"])
    with closing(_receive(encode(target), encode(order), raw)) as exchange:
        challenge = next(exchange)
        for phase in ("prepare", "commit"):
            request = json.loads(challenge)
            assert request["phase"] == phase and request["previous"] == previous
            assert request["deployment"]["order"] == hashlib.sha256(encode(order)).hexdigest()
            former = None
            if previous and previous["session"]:
                former = dict(session=previous["session"], generation=previous["generation"])
            if fault == "legacy-" + phase:
                former.update(runtime="STOPPED", router="DETACHED")
            if fault == "wrong-" + phase:
                former["session"] = "0" * 64
            if phase == "prepare":
                prepared = request
            if phase == "commit":
                if fault == "replay":
                    request = prepared
                if fault == "missing":
                    former = None
                if fault == "stale":
                    request["nonce"] = "stale"
                if fault == "changed":
                    record.write_bytes(b"corrupt")
                if fault == "occupied":
                    busy = True
            if fault == "expired":
                with patch("time.monotonic", return_value=10**12):
                    exchange.send(encode(dict(authorize=request, former=former)))
                raise AssertionError("expired approval accepted")
            if fault == "contention":
                with inv._deployment():
                    raise AssertionError("lost deployment exclusion")
            try:
                challenge = exchange.send(encode(dict(authorize=request, former=former)))
            except StopIteration as done:
                result = json.loads(done.value)
                assert phase == "commit" and result == request["proposed"]
                assert result["generation"] == pointer.read_text()
                assert _readback(encode(target), release) == done.value
                assert result["observed_status"] == "UNOBSERVED"
                return result
    raise AssertionError("unexpected exchange")

def refuse(previous, key, fault, error=PermissionError, changed=()):
    global busy
    before = pointer.read_bytes() if pointer.exists() else None
    try:
        drive(previous, key, fault, changed)
    except error:
        pass
    else:
        raise AssertionError(fault)
    busy = False
    assert (pointer.read_bytes() if pointer.exists() else None) == before
    assert not (root / ".writer").exists()

"""

_TRIAL_RECEIVER = _TRIAL_DRIVER + r"""
empty = drive(None)
refuse(empty, "plain", "override", ValueError)
plain = drive(empty, "plain")
precheck(plain)
backup = record.read_bytes()
record.unlink()
precheck(plain, True)
record.write_bytes(backup)
with patch.object(inv, "_installed_profiles", wraps=inv._installed_profiles) as profiles:
    installed = profiles()
    profiles.return_value = (*installed[:3], encode(dict(client_id="foreign")))
    precheck(plain, True)
empty = drive(plain)
os.environ["TIKTOKEN_RS_CACHE_DIR"] = "/cache"
runner = resolver._trial_runner
for fault in ("absent", "null", "partial", "grace"):
    legacy = drive(empty, fault)
    with patch.object(container_inspector, "named_container", return_value=None), \
         patch.object(runner, "dispatch") as launch:
        historical = resolver.describe_trial()
        assert historical["start"]["candidate_bundle_id"] == legacy["bundle"]
        precheck(legacy, True)
        try:
            resolver.start_trial(resolver.TrialStart(**historical["start"]))
        except resolver.HeavyConflict:
            pass
        else:
            raise AssertionError("historical read authorized a restart")
        launch.assert_not_called()
    empty = drive(legacy)
refuse(empty, "A", "target", ValueError)
refuse(empty, "A", "release")
refuse(empty, "A", "expired")
refuse(empty, "A", "contention", FileExistsError)
refuse(empty, "A", "launch")
busy = True
refuse(empty, "A", "busy")
refuse(empty, "A", "occupied")
first = drive(empty, "A")
assert first["state"] == "ASSIGNED"
variable = "TIKTOKEN_RS_CACHE_DIR"
os.environ.pop(variable, None)
precheck(first, True)
os.environ[variable] = ""
precheck(first, True)
os.environ[variable] = "/cache"
observe = inv._observe_device
def change_variable(q):
    result = observe(q)
    os.environ[variable] = "/changed"
    return result
with patch.object(inv, "_observe_device", change_variable):
    precheck(first, True)
assert os.environ[variable] == "/changed"
precheck(first)
identity = "9"*64
with patch.object(container_inspector, "named_container", side_effect=[None, None, None, identity]), \
     patch.object(container_inspector, "verify_owned"), patch.object(runner, "subprocess") as process, \
     patch.object(runner, "_guarded", return_value=identity) as guard, \
     patch.object(runner.guard, "require_progress") as verify, \
     patch.object(runner, "dispatch", wraps=runner.dispatch) as launch:
    start = resolver.TrialStart(**resolver.describe_trial()["start"])
    assert resolver.start_trial(start).instance_id == identity
    slot, material, limits, check = launch.call_args.args
    guard.assert_called_once()
    verify.assert_called_once_with(identity, (first["session"], first["bundle"]), limits["watchdog"])
    assert limits["watchdog"]["grace_seconds"] == 0
    guard.reset_mock()
    for bad in (None, {}, dict(limits, watchdog={}), dict(limits, memory_swap_bytes=0),
                {k:v for k,v in limits.items() if k != "memory_bytes"}):
        try:
            runner.dispatch(slot, material, bad, MagicMock())
        except ValueError:
            pass
        else:
            raise AssertionError("incomplete limits reached dispatch")
    guard.assert_not_called()
    process.run.assert_not_called()
    process.Popen.assert_not_called()
precheck(first, True, argv=[])
precheck(first, True, overrides={})
precheck(dict(first, revision="0"*64), True)
busy = True
precheck(first, True)
busy = False
store.check_before_launch.return_value.blocked = True
precheck(first, True)
store.check_before_launch.return_value.blocked = False
with patch.object(container_inspector, "local_image", return_value=(image, ("other@" + reference.split("@")[1],))):
    precheck(first, True)
with patch.object(container_inspector, "local_image", side_effect=[
        (image, (reference,)), ("sha256:"+"e"*64, (reference,))]) as lookup:
    precheck(first, True)
    assert lookup.call_count == 2
def drift(q):
    result = observe(q)
    record.unlink()
    return result
saved = record.read_bytes()
with patch.object(inv, "_observe_device", drift):
    precheck(first, True)
assert not record.exists()
record.write_bytes(saved)
(root / ".writer").mkdir()
precheck(first, True)
(root / ".writer").rmdir()
refuse(empty, "B", "old")
refuse(first, "B", "stale")
for phase in ("prepare", "commit"):
    refuse(first, None, "legacy-" + phase)
    refuse(first, None, "wrong-" + phase)
refuse(first, None, "replay")
refuse(first, None, "missing")
publish = os.replace
def interrupt(src, dest):
    if dest == pointer:
        raise InterruptedError
    publish(src, dest)
with patch.object(os, "replace", interrupt):
    refuse(first, "B", "interrupted", InterruptedError)
assert inv._trial_deployment(inv.TrialSummary(**first), root)["assignment"] == first
saved = record.read_bytes()
refuse(first, "B", "changed", ValueError)
record.write_bytes(saved[:-1])
refuse(first, None, "corrupt", ValueError)
record.write_bytes(saved)
second = drive(first, "B")
# Undeclared byte drift is intentionally invisible under D5. A repeat scan
# would fail here. Declaring it must invalidate the same covered file.
member = Path(candidates["A"]["launch"]["assets"]["inputs"]["model"]["source"]) / "weights/part"
member.write_bytes(b"bad")
again = drive(second, "A")
assert first["bundle"] == again["bundle"] and first["session"] != again["session"]
precheck(first, True)
precheck(again)
refuse(again, "A", "withdraw", ValueError, [str(member)])
precheck(again, True)
assert inv._trial_deployment(inv.TrialSummary(**again), root) is None
member.write_bytes(b"abc")
last = drive(again, "A")
assert last["session"] != again["session"]
cleared = drive(last)
assert cleared["state"] == "EMPTY" and cleared["session"] is None
assert inv._trial_deployment(inv.TrialSummary(**last), root) is None
# An administrative baseline is reusable across assignments, but can
# neither populate legacy coverage nor approve a changed launch.
from app.core._asset_intake import InventoryMember
from app.core._trial_deploy import provision_weights
assets = candidates["A"]["launch"]["assets"]
source = member.parents[1]
opened = []
def track(event, args):
    if event == "open" and args[0] == str(member):
        opened.append(args[0])
sys.addaudithook(track)
def review(plan):
    assert not opened
    assert plan == dict(missing=("weights/part",), reads=(str(member),), bytes=3)
    return True
digest, sealed = provision_weights(
    encode(target), release, changed=[str(member)], origin="fixture download",
    upstream=("fixture", "a"*40), sources={"fixture": "a"*40}, recipe=None,
    mount_key="model", kind="model_view", source=source, roots=(source,),
    container=assets["container"], inventory=[InventoryMember("weights/part", 3, member, True, None)],
    review=review)
assert sealed == assets["inputs"]["model"]["manifest"] and opened == [str(member)]
opened.clear()
assert inv._trial_deployment(inv.TrialSummary(**last), root) is None
fresh = drive(cleared, "A")
precheck(fresh)
other = candidates["B"]["launch"]["assets"]
with patch.dict(other, qualified_launch=assets["qualified_launch"]):
    refuse(fresh, "B", "stale-qualification", ValueError)
updated = drive(fresh, "B")
assert updated["generation"] != fresh["generation"]
precheck(fresh, True)
precheck(updated)
assert not opened
assert not any(json.loads(inv._asset_record("local", root)[1]).values())
cleared = drive(updated)
assert not any(name.startswith("os_organism") for name in sys.modules)
"""


@pytest.fixture
def installed_trial(productive_install, trial, local_assets, monkeypatch, request):
    # The in-process daemon has no Linux memory source or supervisor process.
    # Keep its exact label, ownership, caps and progress checks on the real path.
    runner = hs._trial_runner
    daemon = productive_install[4]
    monkeypatch.setattr(container_inspector, "_trial_memory_facts",
                        lambda: dict(total_mib=120*1024, available_mib=100*1024))
    monkeypatch.setattr(runner.guard, "memory", lambda: (100 << 20, 30 << 20))
    monkeypatch.setattr(runner.guard, "_alive", lambda record, *, proof=False: (
        daemon["cid"] == record.instance_id and daemon.get("status", "running") == "running"))

    read = runner.guard.read

    def simulated_progress():
        # The fake daemon has no background thread. Project complete ticks
        # from its initial sample only while this exact instance is running.
        record = read()
        if record and record.phase == "guarded" and runner.guard._alive(record):
            interval = record.poll_seconds * 1000
            ticks = (runner.guard.now() - record.sampled_ms) // interval
            record.samples += ticks
            record.sampled_ms += ticks * interval
            record.updated_ms = record.sampled_ms
        return record

    monkeypatch.setattr(runner.guard, "read", simulated_progress)

    def simulated_guard(cmd, locks, limits, owned, *, expected):
        if runner.subprocess is subprocess:
            pytest.fail("missing simulated Docker")
        watch = runner._Watch(limits, owned, "1"*32, runner.guard.now() + 120000)
        watch.sample()
        daemon.update(cap=cmd[cmd.index("--memory")+1], swap=cmd[cmd.index("--memory-swap")+1])
        identity = runner._receipt(runner.subprocess.run(cmd, pass_fds=locks).stdout)
        watch.record.instance_id = identity
        watch.record.phase = runner._observe(identity, owned, limits)
        watch.sample()
        watch.publish()
        return identity

    monkeypatch.setattr(runner, "_guarded", simulated_guard)
    _, source, files = trial
    agent = profile_inventory._AGENT
    active = (agent / "current").resolve()
    release = json.loads((active / "release-manifest.json").read_bytes())["agent_payload_id"]
    spec = yaml.safe_load(files["one.yaml"])
    spec["profile"]["model"] = "fixture"
    spec["profile"].update(port=8199, runtime_version="1.2.3")
    spec["qualified"]["fixed_flags"] = ["/model", "--host 0.0.0.0", "--port 8199", "--max-num-seqs 1"]
    image = spec["profile"]["image"]
    model = local_assets["inputs"]["model"]
    host = "/" + model.source.as_posix().replace(":", "").lstrip("/")
    container = {"mounts": {"model": host + ":/model:ro"}, "env_names": ["TIKTOKEN_RS_CACHE_DIR"]}
    upstream = local_assets["upstream"]
    inputs = dict(model=dict(manifest=model.manifest.decode(), source=str(model.source), sources=model.sources,
                             recipe_hex=None, directory=True, roots=[str(model.source)]))
    kind = getattr(request, "param", None)
    if kind in ("ple", "mtp"):
        directory = source.parent / kind
        directory.mkdir()
        pins = {"other/weights": "b"*40}
        members = []
        for name, data in (("META.json", b"{}"), ("one", b"abc"), ("two", b"data")):
            (directory / name).write_bytes(data)
            members.append(dict(path=name, length=len(data), sha256=_digest(data)))
        digest, sealed = canonical_asset_manifest(dict(
            version=1, kind=kind, mount_key=kind, sources=pins, recipe_sha256=None, members=members))
        spec["metadata"]["composition"]["assets"].append(dict(mount_key=kind, kind=kind, manifest_sha256=digest))
        manifest = f"asset-{digest[7:]}.json"
        files[manifest] = sealed.encode()
        (source / manifest).write_bytes(files[manifest])
        inputs[kind] = dict(manifest=sealed, source=str(directory), sources=pins, recipe_hex=None,
                            directory=True, roots=[str(directory)])
        host = "/" + directory.as_posix().replace(":", "").lstrip("/")
        container["mounts"][kind] = f"{host}:/{kind}:ro"
    candidates = {}
    for key, revision in (("A", "b" * 64), ("B", "c" * 64)):
        spec["metadata"]["profile_revision"] = revision
        files["one.yaml"] = yaml.safe_dump(spec).encode()
        (source / "one.yaml").write_bytes(files["one.yaml"])
        settings = build._settings(upstream, image, files["one.yaml"], spec["metadata"]["composition"], container)
        assets = dict(inputs=inputs, upstream=upstream, container=container,
                      qualified_launch=build.content_id([("launch", settings)]))
        launch = dict(profile="canonical", device="spark", revision=revision, expected_launch=build.content_id(files.items()),
                      image=image, argv=["0.70", "512", "auto"], budget=None, assets=assets)
        candidates[key] = dict(raw=_package(source, files).decode(), launch=launch)
    plain = source.parent / "plain"
    plain.mkdir()
    spec["metadata"] = {"profile_revision": revision}
    spec["qualified"]["fixed_flags"] = ["--host=0.0.0.0", "--port=8199"]
    files = {"one.yaml": yaml.safe_dump(spec).encode(), "vllm_stop.sh": files["vllm_stop.sh"],
             "vllm_one_start.sh": b"#!/bin/sh\nexit 0\n"}
    for name, raw in files.items():
        (plain / name).write_bytes(raw)
    candidates["plain"] = dict(raw=_package(plain, files).decode(),
                               launch=dict(launch, assets=None, expected_launch=build.content_id(files.items())))
    target = dict(device_id="fixture-device", client_id=CLIENT_ID)
    return agent, active, target, release, candidates


def test_trial_variable_selection(monkeypatch):
    from types import SimpleNamespace

    class Environment:
        def get(self, name):
            assert name in {"FIRST", "SECOND"}
            return name.lower()

    monkeypatch.setattr(hs, "os", SimpleNamespace(environ=Environment()))
    assert hs._trial_variables([]) == ()
    assert hs._trial_variables(["SECOND", "FIRST"]) == ("second", "first")


_DRIFT = r"""
from app.core._asset_intake import InventoryMember
from app.core._trial_deploy import provision_weights
from app.core._weight_evidence import Coverage
os.environ["TIKTOKEN_RS_CACHE_DIR"] = "/cache"
state = drive(drive(None), "A")
assets = candidates["A"]["launch"]["assets"]
source = Path(assets["inputs"]["model"]["source"])
part = source / "weights/part"
def provision(length=3, review=lambda plan: not plan["bytes"]):
    return provision_weights(
        encode(target), release, origin="manufacturer", upstream=("fixture", "a"*40),
        sources={"fixture": "a"*40}, recipe=None, mount_key="model", kind="model_view",
        source=source, roots=(source,), container=assets["container"],
        inventory=[InventoryMember("weights/part", length, part, True, "sha256:"+hashlib.sha256(b"abc").hexdigest())],
        review=review)
if operation != "legacy":
    alias = source.parent / "auxiliary"
    alias.mkdir()
    (alias / "link").hardlink_to(part)
    (alias / "spare").write_bytes(b"abc")
    host = "/" + alias.as_posix().replace(":", "").lstrip("/")
    provision_weights(
        encode(target), release, origin="manufacturer", upstream=("fixture", "a"*40),
        sources={"fixture": "a"*40}, recipe=None, mount_key="extra", kind="ple",
        source=alias, roots=(alias,), container={"mounts": {"extra": host + ":/extra:ro"}},
        inventory=[InventoryMember(n, 3, alias/n, True, "sha256:"+hashlib.sha256(b"abc").hexdigest())
                   for n in ("link", "spare")], review=lambda plan: not plan["bytes"])
    provision()
precheck(state)
try:
    provision(4)
except ValueError:
    pass
else:
    raise AssertionError("invalid proposal")
precheck(state)
if operation in ("truncate", "legacy", "during"):
    if operation != "during":
        part.write_bytes(b"x")
    try:
        provision(review=lambda plan: part.write_bytes(b"x") == 1)
    except ValueError:
        pass
    else:
        raise AssertionError("truncated")
elif operation == "interrupt":
    replacement = part.with_suffix(".new")
    replacement.write_bytes(b"abc")
    os.replace(replacement, part)
    publish = os.replace
    def interrupt(stage, dest):
        if dest == record:
            raise InterruptedError
        publish(stage, dest)
    with patch.object(os, "replace", interrupt):
        try:
            provision()
        except InterruptedError:
            pass
        else:
            raise AssertionError("withdrawal did not republish")
else:
    part.unlink()
    refuse(state, "B", "missing-weight", ValueError)
assert source.is_dir()
precheck(state, True)
assert inv._trial_deployment(inv.TrialSummary(**state), root) is None
assert not any(json.loads(inv._asset_record("local", root)[1]).values())
with inv._deployment() as (slot, _, check):
    remaining = Coverage(slot, {}, check).weights.values()
    assert [Path(row["stamp"][0]).name for row in remaining] == (
        [] if operation in ("legacy", "interrupt") else ["spare"])
"""

_AUXILIARY = r"""
from app.core._asset_intake import InventoryMember
from app.core._trial_deploy import provision_weights
os.environ["TIKTOKEN_RS_CACHE_DIR"] = "/cache"
state = drive(None)
assets = candidates["A"]["launch"]["assets"]
item = assets["inputs"][operation]
source = Path(item["source"])
reads = []
opened = {}
real_open, real_fdopen = os.open, os.fdopen
def tracked(path, *args, **kwargs):
    fd = real_open(path, *args, **kwargs)
    opened[fd] = Path(path)
    return fd
def counted(fd, *args, **kwargs):
    handle = real_fdopen(fd, *args, **kwargs)
    path = opened.get(fd)
    if path and path.parent == source:
        read = handle.read
        def observe(*args):
            data = read(*args)
            if data:
                reads.append((path.name, len(data)))
            return data
        handle.read = observe
    return handle
def provision(pin, cost, verify=False):
    digest = lambda data: "sha256:" + hashlib.sha256(data).hexdigest()
    _, sealed = provision_weights(
        encode(target), release, origin="independent", upstream=pin, sources={"other/weights": "b"*40},
        recipe=None, mount_key=operation, kind=operation, source=source, roots=(source,),
        container={"mounts": {operation: assets["container"]["mounts"][operation]}},
        inventory=[InventoryMember("META.json", 2, source/"META.json", False, digest(b"{}")),
                   InventoryMember("one", 3, source/"one", True, None),
                   InventoryMember("two", 4, source/"two", True, digest(b"data"))],
        review=lambda plan: plan["bytes"] == cost, verify=verify)
    assert sealed == item["manifest"]
with patch.object(os, "open", tracked), patch.object(os, "fdopen", counted):
    provision(("other/weights", "b"*40), 3)
    assert reads == [("one", 3)]
    reads.clear()
    first = drive(state, "A")
    assert reads == [("META.json", 2)], reads
    reads.clear()
    second = drive(first, "B")
    precheck(first, True)
    precheck(second)
    assert not reads
    provision(("fixture", "a"*40), 0)
    try:
        provision(("other/weights", "c"*40), 0)
    except ValueError:
        pass
    else:
        raise AssertionError("conflicting pin")
    precheck(second)
    provision(("fixture", "a"*40), 7, verify=True)
    assert reads == [("one", 3), ("two", 4)]
    precheck(second, True)
"""


@pytest.mark.parametrize("installed_trial", [
    "truncate", "missing", "legacy", "during", "interrupt", "ple", "mtp",
], indirect=True)
def test_installed_weight_evidence(installed_trial, request):
    _, active, target, release, candidates = installed_trial
    operation = request.node.callspec.params["installed_trial"]
    case = _AUXILIARY if operation in ("ple", "mtp") else _DRIFT
    script = _TRIAL_DRIVER + f"\noperation = {operation!r}\n" + case
    result = subprocess.run(
        [sys.executable, "-B", "-c", script], cwd=active, text=True,
        input=json.dumps([target, release, candidates]), timeout=90, capture_output=True,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    assert result.returncode == 0, result.stderr
    if case == _DRIFT:
        restart = _TRIAL_DRIVER + r"""
os.environ["TIKTOKEN_RS_CACHE_DIR"] = "/cache"
state = json.loads(_readback(encode(target), release))
assert state["state"] == "ASSIGNED"
precheck(state, True)
proof, legacy = inv._asset_record("local", root)
assert not proof or not proof["approvals"]
assert not any(json.loads(legacy).values())
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", restart], cwd=active, text=True,
            input=json.dumps([target, release, candidates]), timeout=90, capture_output=True,
            env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
        assert result.returncode == 0, result.stderr


def test_installed_trial_exchange(installed_trial):
    agent, active, target, release, candidates = installed_trial
    profiles = profile_inventory._PROFILES
    productive = (profiles / "current").resolve()
    # Recreate a pre-D10 envelope with matching hashes, without relaxing the current builder.
    for fault in ("absent", "null", "partial", "grace"):
        legacy = candidates[fault] = json.loads(json.dumps(candidates["A"]))
        package = json.loads(legacy["raw"])
        files = package["files"]
        spec = yaml.safe_load(files["one.yaml"])
        composition = spec["metadata"]["composition"]
        if fault == "absent":
            del composition["resource_policy"]
        elif fault == "null":
            composition["resource_policy"]["memory"] = None
        elif fault == "partial":
            del composition["resource_policy"]["memory"]["watchdog"]["poll_seconds"]
        else:
            composition["resource_policy"]["memory"]["watchdog"]["grace_seconds"] = 1
        files["one.yaml"] = yaml.safe_dump(spec)
        launch = legacy["launch"]
        package["floor"] = "1.0.31"
        package["expected_launch"] = launch["expected_launch"] = build.content_id(
            (key, value.encode()) for key, value in files.items())
        assets = launch["assets"]
        settings = build._settings(tuple(assets["upstream"]), launch["image"], files["one.yaml"].encode(),
                                   composition, assets["container"])
        assets["qualified_launch"] = build.content_id([("launch", settings)])
        legacy["raw"] = json.dumps(package, sort_keys=True, separators=(",", ":"))
    result = subprocess.run(
        [sys.executable, "-B", "-c", _TRIAL_RECEIVER], cwd=active, text=True,
        input=json.dumps([target, release, candidates]), timeout=90, capture_output=True,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    assert result.returncode == 0, result.stderr
    # No process-local coverage survives. The empty slot must retain
    # the baseline without issuing any new generation approval.
    restart = _TRIAL_SETUP + _TRIAL_SURVEY + r"""
from app.core._asset_intake import InventoryMember
from app.core._trial_deploy import provision_weights
assets = candidates["A"]["launch"]["assets"]
source = Path(assets["inputs"]["model"]["source"])
part = source / "weights/part"
def no_read(event, args):
    if event == "open" and args[0] == str(part):
        raise AssertionError("weight reread on restart")
sys.addaudithook(no_read)
_, sealed = provision_weights(
    encode(target), release, origin="fixture download",
    upstream=("fixture", "a"*40), sources={"fixture": "a"*40}, recipe=None,
    mount_key="model", kind="model_view", source=source, roots=(source,),
    container=assets["container"], inventory=[InventoryMember("weights/part", 3, part, True, None)],
    review=lambda plan: plan == dict(missing=(), reads=(), bytes=0))
assert sealed == assets["inputs"]["model"]["manifest"]
assert inv._asset_record("local", root)[0]["approvals"] == {}
"""
    restarted = subprocess.run(
        [sys.executable, "-B", "-c", restart], cwd=active, text=True,
        input=json.dumps([target, release, candidates]), timeout=90, capture_output=True,
        env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
    assert restarted.returncode == 0, restarted.stderr
    assert (agent / "current").resolve() == active and (profiles / "current").resolve() == productive


def test_trial_resource_thresholds():
    from os_organism.EC.device_agents.app.core._trial_memory import _plan

    memory = _trial_memory(262144)
    watchdog = memory["watchdog"]

    def plan(gmu, available=100*1024, **changes):
        return _plan(dict(version=1, memory=dict(memory, **changes)), total_mib=100*1024,
                     available_mib=available, explicit_gmu_millis=gmu)

    auto = plan(None)
    assert auto == plan(740) and not auto["explicit_reserve_warning"]
    assert auto["estimated_kv_mib"] == memory["min_kv_mib"] and auto["watchdog"] == watchdog
    assert plan(790, 88*1024)["memory_bytes"] == 84 << 30
    for gmu, available in [(739, 100*1024), (790, 88*1024-1), (800, 100*1024), (790, 100*1024+1)]:
        with pytest.raises(ValueError):
            plan(gmu, available)
    for change in (dict(auto_reserve_gib=25), dict(cgroup_host_reserve_gib=15),
                   dict(admission_extra_gib=3), dict(watchdog=dict(watchdog, poll_seconds=False))):
        with pytest.raises(ValueError):
            plan(740, **change)


def test_trial_client_installed(installed_trial, monkeypatch, tmp_path):
    """Run the real framing and installed writer. Replace SSH and Linux probes."""
    from os_organism.EC.device_agents.deploy import _trial as ec
    from os_organism.EC.device_agents.deploy import _trial_ssh as wire

    agent, active, target, release, candidates = installed_trial
    encode = profile_inventory._canonical
    (agent / "config/identity.json").write_bytes(encode(target))
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh/known_hosts").write_text("fixture host key")
    monkeypatch.setattr(ec.binding, "production_refusal", lambda: None)
    monkeypatch.setenv("OS_ORGANISM_SPARK_ENDPOINT", "http://spark-509a.local:8000")
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(tmp_path))
    monkeypatch.setattr(ec.single_flight, "_DEFAULT_LOCKS_DIR", tmp_path / "locks")
    machine = ec.binding.Binding("fixture", "dgx_spark", "spark-509a.local", "operator",
                                 "operator", "operator", CLIENT_ID, "agent", target["device_id"], "test", "/uv")
    monkeypatch.setattr(ec.binding, "list_bindings", lambda: {CLIENT_ID: machine})
    spawn = asyncio.create_subprocess_exec
    calls = []
    setup = r"""
import os, sys, subprocess
from pathlib import Path
from types import SimpleNamespace
from app.core import profile_inventory as inv
from app.platform.linux import container_inspector
base = inv._AGENT = Path.cwd().parents[1]
inv._PROFILES = base.parent / "profiles"
pwd = SimpleNamespace(getpwuid=lambda uid: SimpleNamespace(pw_name="operator"))
os.geteuid = lambda: 1
signal = SimpleNamespace(alarm=lambda seconds: None)
busy = False
""" + _TRIAL_SURVEY
    bridge = setup + "\nimport json\nfrom contextlib import closing\n" + wire._EXCHANGE

    async def local(*args, **kwargs):
        calls.append(args)
        assert args[-1] == wire._COMMAND and args[-2] == machine.host
        assert "-oBatchMode=yes" in args and "-oStrictHostKeyChecking=yes" in args
        with pytest.raises(ec.single_flight.DeployInProgressError):
            with ec.single_flight.single_flight(machine):
                pytest.fail("missing host exclusion")
        kwargs["stderr"] = None
        return await spawn(sys.executable, "-B", "-c", bridge, cwd=active,
                           env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", local)
    package = candidates["A"]["raw"].encode()
    launch = candidates["A"]["launch"]

    def order(previous, operation="assign"):
        assign = operation == "assign"
        return encode(dict(target=target, release=release, operation=operation, previous=previous, changed=[],
                           bundle=hashlib.sha256(package).hexdigest() if assign else None,
                           launch=launch if assign else None))

    pristine = order(None, "initialize")
    with pytest.raises((OSError, EOFError)):
        ec.readback()
    empty = ec.transition(pristine)
    first = ec.transition(order(empty), package)
    second = ec.transition(order(first), package)
    assert first["bundle"] == second["bundle"] and first["session"] != second["session"]
    before = len(calls)
    with pytest.raises(PermissionError, match="predecessor"):
        ec.transition(order(first), package)
    assert len(calls) == before + 1

    receive = wire._Channel.receive
    lost = False

    async def lose_result(stream, *args):
        nonlocal lost
        raw = await receive(stream, *args)
        if lost or json.loads(raw).get("state") == "EMPTY":
            lost = True
            raise TimeoutError("reply lost")
        return raw

    monkeypatch.setattr(wire._Channel, "receive", lose_result)
    before = len(calls)
    with pytest.raises(ec.OutcomeUnknown):
        ec.transition(order(second, "clear"))
    assert lost and len(calls) == before + 3  # read, mutate once, recover once
    with pytest.raises(ec.OutcomeUnknown):
        ec.transition(pristine)
    monkeypatch.setattr(wire._Channel, "receive", receive)
    machine.ssh_user = machine.service_user = "another"
    with pytest.raises(ec.OutcomeUnknown):
        ec.readback()
    assert len(calls) == before + 3
    machine.ssh_user = machine.service_user = "operator"
    final = ec.readback()
    assert final["state"] == "EMPTY" and final["generation"] != empty["generation"]
    assert not list((tmp_path / "locks").glob("*.pending"))


def test_mixed_productive_guard(installed_trial, productive_install, monkeypatch, tmp_path):
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from os_organism.EC.device_agents.app.core import _productive, _trial_deploy
    from os_organism.EC.device_agents.app.main import app
    from os_organism.EC.device_agents.deploy.remote import bundle_verify

    _, _, target, release, candidates = installed_trial
    _, _, post, state, daemon, calls = productive_install
    launch = json.loads(json.dumps(candidates["A"]["launch"]))
    files = json.loads(candidates["A"]["raw"])["files"]
    flat = tmp_path / "flat"
    for name, value in files.items():
        if name.endswith(".json") or name == "one.yaml":
            (flat / ("canonical.yaml" if name == "one.yaml" else name)).write_bytes(value.encode())
    script = flat / "vllm_one_start.sh"
    script.write_bytes(files[script.name].encode())
    with pytest.raises(build.BuildError):
        build.classify_release(flat)
    script.write_bytes(_productive.STUB)
    bundle = build.build_profiles_bundle(flat, CLIENT_ID, tmp_path / "mixed.tar.gz", today=FIXED_DAY)
    unpacked = _extract(bundle, tmp_path / "mixed")
    full = tmp_path / "mixed-full.tar.gz"
    build.build_bundle("dgx_spark", full, profiles_dir=flat, client_id=CLIENT_ID, today=FIXED_DAY)
    complete = _extract(full, tmp_path / "complete")
    assert not bundle_verify.verify_bundle(complete)
    assert not bundle_verify.verify_bundle(unpacked, profiles_only=True)
    manifest = _load_manifests(complete)[1]
    assert len(manifest.entries) == 7
    bundle_id = manifest.profile_bundle_id
    extra = unpacked / "profiles/specs/extra.json"
    extra.write_bytes(b"{}")
    assert bundle_verify.verify_bundle(unpacked, profiles_only=True)
    extra.unlink()
    profiles = tmp_path / "mixed-profiles"
    root = profiles / "releases" / bundle_id
    root.parent.mkdir(parents=True)
    (unpacked / "profiles").rename(root)
    current = profiles / "current"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(root), str(current))
    else:
        current.symlink_to(root, target_is_directory=True)
    monkeypatch.setattr(profile_inventory, "_PROFILES", profiles)
    monkeypatch.setattr(spec_loader, "SPECS_DIR", current / "specs")
    monkeypatch.setenv("OS_ORGANISM_SPECS_DIR", str(current / "specs"))
    monkeypatch.setenv("OS_ORGANISM_SCRIPTS_DIR", str(current / "scripts"))
    monkeypatch.setenv("TIKTOKEN_RS_CACHE_DIR", "/cache")
    monkeypatch.setattr(hs.DockerInspector, "image_identity", lambda *a: "sha256:"+"c"*64)
    monkeypatch.setattr(container_inspector, "_trial_invocation", lambda *a, **k: (["vllm", "serve"], None))
    client = TestClient(app)
    report = client.get("/profiles").json()
    expected = {p["profile_id"]: p["profile_revision"] for p in report["profiles"]}
    assert len(expected) == 7 and expected["canonical"] == launch["revision"]
    preview = client.post("/resolve", json=dict(profile_id="canonical")).json()
    assert preview["validated"] and not preview["ui_schema"]["overridables"]
    override = dict(kv_cache_budget=0.7)
    assert not client.post("/resolve", json=dict(profile_id="canonical", overrides=override)).json()["validated"]
    body = dict(namespace="productive", profile_id="canonical", profile_revision=launch["revision"],
                profile_bundle_id=bundle_id, effective=preview["effective_launch"]["preview"]["effective"])
    daemon.update(name="vllm_one", scripts=current / "scripts")
    assert post("start", body).status_code != 200
    binding = profile_inventory._canonical(target)
    args = dict(target=target, image=launch["image"], served="/model")

    def approve(**changes):
        return _productive.approve(binding, release, body, assets=launch["assets"], **(args | changes))

    with pytest.raises(PermissionError):
        approve(served="wrong")
    identity = approve()
    assert post("start", dict(body, overrides=override)).status_code != 200
    assert post("start", dict(body, effective={})).status_code != 200

    def verify():
        return _productive.verify(body, expected_profiles=expected, **args)

    def contents():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in state.rglob("*") if p.is_file()}

    before = contents()
    assert verify()[0] == identity
    assert contents() == before
    with monkeypatch.context() as patch:
        from dataclasses import asdict

        from os_organism.EC.device_agents.app.core import _window

        patch.setattr(profile_inventory, "DEVELOPMENT", True)
        patch.setattr(profile_inventory, "_DEV_ROOT", tmp_path)
        proof = dict(target=target, item=dict(payload=release))
        plan = dict(request=body, expected_profiles=expected, binding=asdict(identity), assets=launch["assets"])
        assert _window._v2(proof, plan, approve=True) == asdict(identity)
        before = contents()
        for wrong in (dict(expected_profiles={}), dict(binding=asdict(identity) | dict(local_image="changed")),
                      dict(request=body | dict(overrides=override))):
            with pytest.raises((ValueError, PermissionError)):
                _window._v2(proof, plan | wrong)
        assert _window._v2(proof, plan) == asdict(identity)
        assert verify()[0] == identity and contents() == before
        assert post("start", body).status_code != 200
    with monkeypatch.context() as patch:
        patch.setitem(daemon, "cid", "d"*64)
        patch.setitem(daemon, "status", "exited")
        patch.setitem(daemon, "owner", dict(id="d"*64, name="vllm_one", profile="other"))
        with pytest.raises((ValueError, PermissionError)):
            verify()
        assert not daemon["removed"] and not calls and contents() == before
    store = hs.CapabilityStore().store_path
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_bytes(b"broken")
    with pytest.raises(ValueError):
        verify()
    assert store.read_bytes() == b"broken" and list(store.parent.iterdir()) == [store]
    store.unlink()
    asset = next((root / "specs").glob("asset-*.json"))
    original = asset.read_bytes()
    asset.write_bytes(original+b" ")
    with pytest.raises(ValueError):
        verify()
    asset.write_bytes(original)
    daemon["image"] = "sha256:"+"a"*64
    assert post("start", body).status_code != 200
    del daemon["image"]
    assert not calls

    def transition(previous=None, item=None):
        raw = candidates[item]["raw"].encode() if item else None
        order = dict(target=target, release=release, previous=previous, changed=[],
                     operation="assign" if item else "initialize", bundle=profile_inventory._sha(raw) if raw else None,
                     launch=candidates[item]["launch"] if item else None)
        flow = _trial_deploy._receive(binding, profile_inventory._canonical(order), raw)
        challenge = next(flow)
        former = None if not previous or not previous["session"] else dict(
            session=previous["session"], generation=previous["generation"])
        with pytest.raises(StopIteration) as done:
            for _ in range(2):
                challenge = flow.send(profile_inventory._canonical(dict(authorize=json.loads(challenge), former=former)))
        return json.loads(done.value.value)

    transition(transition(transition(), "A"), "B")
    assert verify()[0] == identity
    from os_organism.EC.device_agents.app.core import _handoff
    from os_organism.EC.device_agents.app.core.models import RuntimeState

    # Exercise the installed readback on the actual mixed archive with a different Trial.
    proposal = dict(request=body, expected_profiles=expected, local_image=identity.local_image, **args)
    mixed, _ = _handoff.proposal(bundle.read_bytes(), proposal)
    report = dict(target, device_name="fixture", agent_id="fixture")
    order = dict(expected=proposal, identity=report, account="fixture", group="fixture",
                 payload=release, assets=launch["assets"])
    with monkeypatch.context() as patch:
        patch.setattr(_handoff, "account_name", lambda: "fixture")
        path = profile_inventory._AGENT / "config/identity.json"
        path.write_bytes(profile_inventory._canonical(report))
        info = dict(report, agent_version=__version__, platform="linux", target_type="dgx_spark",
                    release_id=json.loads(profile_inventory._agent_release())["release_id"],
                    profile_bundle_id=bundle_id, profile_bundle_version=manifest.bundle_version)
        live = RuntimeState(occupancy="FREE", live_complete=True, ollama="INACTIVE",
                            trial=profile_inventory._read_trial(state, True)[1]).model_dump()
        answers = {"/health": dict(status="healthy", version=__version__), "/info": info, "/runtime/v2/state": live}
        remote = SimpleNamespace(check_jobs=lambda: None, PROD_UNIT="prod", document=json.loads, get=answers.get,
                                 unit=lambda *_: (42, "invocation", ["unit", "fixture", 8000]),
                                 check_workers=lambda *_: None, command=lambda name, *args: {
                                     "ctl": "", "/usr/bin/ss": "LISTEN 0 1 0.0.0.0:8000 *:* pid=42",
                                     "/usr/bin/cat": "a" * 32}[name])
        before = contents()
        assert _handoff.survey(remote, order, mixed)["approved"] and contents() == before
        answers["/info"] = dict(info, device_id="other")
        with pytest.raises(PermissionError):
            _handoff.survey(remote, order, mixed)
        answers["/info"] = info
        live["operations"]["productive"] = []
        with pytest.raises(PermissionError):
            _handoff.survey(remote, order, mixed)
        assert contents() == before
    with monkeypatch.context() as patch:
        replace_file = os.replace

        def interrupt(src, dst):
            if dst == state / ".installed":
                raise OSError("interrupted publication")
            replace_file(src, dst)

        patch.setattr(os, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            approve()
    assert verify()[0] == identity
    with monkeypatch.context() as patch:
        patch.setenv("TIKTOKEN_RS_CACHE_DIR", "/different")
        with pytest.raises(PermissionError):
            verify()
        patch.setattr(profile_inventory, "DEVELOPMENT", True)
        assert post("start", body).status_code != 200
    cid = "d"*64

    def fake_run(cmd, pass_fds):
        assert len(set(pass_fds)) == 2 and "--memory" in cmd and "--memory-swap" in cmd
        assert not any("candidate_" in arg or "gepetto.trial" in arg for arg in cmd)
        assert cmd[cmd.index(identity.local_image)+1] == "/model"
        calls.append(cmd)
        daemon.update(cid=cid, owner=dict(id=cid, name=daemon["name"], profile="canonical",
                                         image=identity.local_image, revision=identity.revision))
        return subprocess.CompletedProcess(cmd, 0, (cid+"\n").encode())

    monkeypatch.setattr(hs._trial_runner, "subprocess", SimpleNamespace(run=fake_run))
    result = post("start", body)
    assert result.json()["outcome"] == "STARTED", result.text
    assert len(calls) == 1 and daemon["cap"] == daemon["swap"]
    (state / ".productive").unlink()
    stop = dict(namespace="productive", profile_id="canonical", expected_instance_id=cid)
    daemon["owner"]["profile"] = "other"
    assert post("stop", stop).status_code != 200
    daemon["owner"]["profile"] = "canonical"
    assert post("stop", stop).json()["outcome"] == "OFF"
    assert post("start", body).status_code != 200 and len(calls) == 2
    approve()
    part = Path(launch["assets"]["inputs"]["model"]["source"]) / "weights/part"
    part.write_bytes(b"x")
    with pytest.raises(ValueError):
        approve()
    part.write_bytes(b"abc")
    assert not (state / ".productive").exists()
    assert not profile_inventory._asset_record("local", state)[0]["approvals"]
    assert post("start", body).status_code != 200 and len(calls) == 2
