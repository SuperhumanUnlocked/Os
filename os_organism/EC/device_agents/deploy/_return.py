"""Verify a pinned full distribution without importing or running its tools."""

import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from ..app.core import _productive
from . import _trial_ssh
from ._window_device import document, require, standalone
from .manifests import content_id
from .remote.bundle_verify import version_ge


def match_host(host, release):
    from os_organism.persistence.state_root import release_identity

    identity = release_identity(root=host)
    require(identity and not identity.rehearsal and host == host.resolve(strict=True), "unverified Host")
    version = release["agent"]["version"]
    root = host / identity.layout.package / "EC/device_agents"
    if version != "1.0.29":
        # The legacy pair is bound by the explicitly approved payload and
        # archive pins. A retained Host may carry the prior release's Agent.
        paths = [root / name for name in ("uv.lock", "pyproject.toml", ".python-version")]
        paths.extend(p for p in (root / "app").rglob("*") if "__pycache__" not in p.parts and p.is_file())
        actual = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
        require(actual == {row["path"]: row["sha256"] for row in release["files"]}, "Host payload drift")
    else:
        require('__version__ = "1.0.29"' in (root / "app/__init__.py").read_text(encoding="utf-8")
                and not (root / "deploy/_return.py").exists(), "legacy exception on incompatible Host")
    return identity


def members(raw):
    remaining = 32 << 20
    files = {}
    folded = set()
    require(0 < len(raw) <= remaining, "archive size")
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for item in archive:
            name = item.name
            path = PurePosixPath(name)
            require(item.isfile() and not item.issparse() and not path.is_absolute()
                    and path.as_posix() == name and ".." not in path.parts
                    and re.fullmatch(r"[\w./-]+", name, re.ASCII) and name.casefold() not in folded
                    and 0 <= item.size <= remaining and len(files) < 4096, "unsafe member")
            folded.add(name.casefold())
            remaining -= item.size
            files[name] = archive.extractfile(item).read()
    return files


def verify_contents(raw, digest, client, payload, bundle):
    require(hashlib.sha256(raw).hexdigest() == digest, "changed archive")
    files = members(raw)
    release = document(files.pop("agent/release-manifest.json"))
    profiles = document(files.pop("profiles/profile-manifest.json"))
    version = release["agent"]["version"]
    floor = profiles["min_agent_version"]
    require(all(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) for v in (version, floor))
            and version_ge(version, floor) and version_ge(version, "1.0.29")
            and (version == "1.0.29" or version == floor)
            and release["agent"] == dict(version=version, platform="linux", target_type="dgx_spark")
            and release["release_id"] == "agent-" + version + "-" + payload[:12]
            and release["agent_payload_id"] == payload and profiles["profile_bundle_id"] == bundle
            and profiles["client_id"] == client, "wrong release or client")
    code, flat = {}, {}
    for prefix, manifest in (("agent/", release), ("profiles/", profiles)):
        for item in manifest["files"]:
            name = item["path"]
            data = files.pop(prefix + name)
            require(hashlib.sha256(data).hexdigest() == item["sha256"], "changed archive member")
            if prefix == "agent/":
                require(name.startswith("app/") or name in {"pyproject.toml", "uv.lock", ".python-version"},
                        "unexpected Agent member")
                if name == "app/__init__.py":
                    require(re.findall(rb'^__version__ = "([^"]+)"\r?$', data, re.M) == [version.encode()],
                            "Agent version disagrees with payload")
                code[name] = item["sha256"].encode()
            else:
                part, leaf = name.split("/")
                require(part in ("scripts", "specs") and leaf not in flat, "ambiguous profile")
                flat[leaf] = data
    require({"app/__init__.py", "uv.lock", "pyproject.toml", ".python-version"} <= code.keys()
            and content_id(code.items()) == payload and content_id(flat.items()) == bundle
            and set(files) in ({"activate.sh", "bundle_verify.py"},
                               {"activate.sh", "bundle_verify.py", "_window_device.py"}), "incomplete full archive")
    return release, profiles, flat, files


def verify(raw, digest, client, payload, bundle):
    release, profiles, flat, _ = verify_contents(raw, digest, client, payload, bundle)
    _productive.validate(flat)
    refs = {}
    for entry in profiles["entries"]:
        key = entry["profile_id"]
        spec = _productive.load_trial_spec(flat[entry["spec"]])
        profile, meta = spec["profile"], spec["metadata"]
        require(key not in refs and key == profile["id"] and entry["spec"] == key + ".yaml"
                and entry["start_script"] in flat and entry["stop_script"] in flat
                and (not entry.get("config") or entry["config"] in flat), "wrong entry")
        refs[key] = dict(model=profile["model"], image=profile["image"], revision=meta["profile_revision"],
                         assets=meta.get("composition", {}).get("assets", []))
    require({key + ".yaml" for key in refs} == {name for name in flat if name.endswith(".yaml")
                                                and not name.endswith(".llmargs.yaml")}, "incomplete return inventory")
    return release, profiles, refs


def retain(dist, generation, raw, digest):
    """Keep the original distribution bytes even when default build names rotate."""
    require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", generation)
            and hashlib.sha256(raw).hexdigest() == digest, "wrong retention identity")
    path = dist / f"{generation}-{digest}.full.tar.gz"
    require(dist.resolve(strict=True) == dist, "aliased dist")
    if not os.path.lexists(path):
        with tempfile.NamedTemporaryFile(dir=dist, delete=False) as out:
            tmp = Path(out.name)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        try:
            os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    require(path.resolve(strict=True) == path and path.stat().st_nlink == 1 and path.read_bytes() == raw,
            "retained archive changed")
    return path


def legacy_distribution(raw, machine, release, profiles):
    """Keep the retained archive intact. Legacy deploy invokes this release's
    supervisor with the approved binding, even for an equal profile directory.
    """
    require(release["agent"]["version"] == "1.0.29" and profiles["min_agent_version"] == "1.0.29",
            "unexpected legacy release")
    files = members(raw)
    target = dict(identity={k: getattr(machine, k) for k in ("agent_id", "device_id", "device_name", "client_id")},
                  account=machine.service_user, group=machine.service_group, payload=release["agent_payload_id"],
                  version=release["agent"]["version"])
    root = Path(__file__).parent
    files["_window_device.py"] = standalone(root)
    for path in (root / "remote/bundle_verify.py", root / "remote/activate.sh"):
        files[path.name] = path.read_bytes()
    files["activate.sh"] = files["activate.sh"].replace(
        b'TARGET="" OUTER=""', b'TARGET=' + json.dumps(target).encode().hex().encode() + b' OUTER=""', 1)
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o755 if name.endswith(".sh") else 0o644
            archive.addfile(member, io.BytesIO(data))
    return output.getvalue()


def inspect(machine, release, profiles):
    """Stream trusted supervisor source, never archive members, over the pinned SSH route."""
    root = Path(__file__).parent
    target = dict(identity={k: getattr(machine, k) for k in ("agent_id", "device_id", "device_name", "client_id")},
                  account=machine.service_user, group=machine.service_group, payload=release["agent_payload_id"],
                  version=release["agent"]["version"], profiles=profiles)
    args = ["inspect", ".", "/opt/os_organism/device-agent", "/opt/os_organism/profiles",
            release["release_id"], profiles["profile_bundle_id"], "os-device-agent", "8000", "",
            json.dumps(target).encode().hex(), "", "", "0", "http://127.0.0.1:8000/resolve"]
    source = "import types,sys\nw=types.ModuleType('_window_device')\nsys.modules[w.__name__]=w\n"
    source += "exec(" + repr(standalone(root)) + ",w.__dict__)\n"
    source += "v=types.ModuleType('verifier')\nexec(" + repr((root / "remote/bundle_verify.py").read_bytes())
    source += ",v.__dict__)\nsys.exit(v.transition(" + repr(args) + "))\n"
    argv = _trial_ssh._argv(machine)
    argv[-1] = "exec /usr/bin/python3 -I -B -"
    result = subprocess.run(argv, input=source.encode(), capture_output=True, timeout=180, check=True)
    require(result.stdout.strip() == b"VERIFIED", "unverified return")
