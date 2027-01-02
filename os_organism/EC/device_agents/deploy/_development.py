"""Development side of the window bridge. Only the host builds the archive."""

import hashlib
import io
import json
import re
import stat
import subprocess
import tarfile
import time
from pathlib import Path, PurePosixPath

if __package__:
    from ..app.core._asset_intake import content_id
    from . import _window_device as w
else:
    # Resolve the installed helper only after the Production installation check.
    import __main__ as w

    def content_id(entries):
        from app.core._asset_intake import content_id as installed_id

        return installed_id(entries)


ROOT = Path("/opt/os_organism-dev")
TOOLS = ("activate.sh", "bundle_verify.py", "_window_device.py")
EMPTY = hashlib.sha256(b"").hexdigest()
LIMIT = 32 << 20


def require(condition, reason):
    w.require(condition, reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def archive(raw, candidate):
    """Inspect every member in memory. Extraction never delegates path handling to tar."""
    require(0 < len(raw) <= LIMIT and sha(raw) == candidate["archive"], "partial or changed archive")
    files = {}
    remaining = LIMIT
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as bundle:
        for member in bundle:
            name = member.name
            path = PurePosixPath(name)
            require(member.isfile() and not member.issparse() and not path.is_absolute()
                    and path.as_posix() == name and ".." not in path.parts and "\\" not in name
                    and ":" not in name and name not in files and 0 <= member.size <= remaining
                    and len(files) < 4096, "unsafe archive member")
            remaining -= member.size
            files[name] = bundle.extractfile(member).read()
    agent = files["agent/release-manifest.json"]
    profiles = files["profiles/profile-manifest.json"]
    release, profile = w.document(agent), w.document(profiles)
    require(release_shape(release) == candidate["shape"], "changed release contract")
    require(sha(agent) == candidate["code"] and sha(profiles) == candidate["profiles"]
            and all(sha(files[name]) == candidate[name] for name in TOOLS), "changed manifests or tooling")
    require(release["source"]["commit"] == candidate["source"] and release["source"]["dirty"] is False
            and release["source"]["branch"] == candidate["branch"]
            and release["agent"] == dict(version=candidate["version"], target_type="dgx_spark", platform="linux")
            and release["release_id"] == candidate["release"] == "agent-" + candidate["version"] + "-" + candidate["payload"][:12]
            and re.fullmatch(r"agent-\d+\.\d+\.\d+-[a-f0-9]{12}", candidate["release"])
            and release["agent_payload_id"] == candidate["payload"], "wrong candidate identity")
    bundle_id = candidate.get("bundle", EMPTY)
    mixed = bundle_id != EMPTY
    require(profile["client_id"] == "internal_2" and profile["profile_bundle_id"] == bundle_id
            and profile["min_agent_version"] == candidate["version"]
            and len(profile["entries"]) == candidate.get("count", 0)
            and (len(profile["entries"]) >= 2 if mixed else not profile["entries"])
            and profile["bundle_version"] == candidate["bundle_version"], "wrong Development profiles")
    flat = {}
    members = set()
    for entry in profile["files"]:
        path = PurePosixPath(entry["path"])
        name = "profiles/" + entry["path"]
        require(len(path.parts) == 2 and path.parts[0] in ("specs", "scripts")
                and path.name.casefold() not in members and sha(files[name]) == entry["sha256"],
                "changed Development member")
        members.add(path.name.casefold())
        flat[path.name] = files[name]
    require(content_id(flat.items()) == bundle_id, "changed profile identity")
    declared = {}
    for entry in release["files"]:
        name = entry["path"]
        require(name not in declared and (name.startswith("app/") or name in ("uv.lock", "pyproject.toml", ".python-version"))
                and sha(files["agent/" + name]) == entry["sha256"], "invalid declared file")
        declared[name] = entry["sha256"].encode()
    require(set(files) == {"agent/" + name for name in declared} | set(TOOLS)
            | {"profiles/" + e["path"] for e in profile["files"]}
            | {"agent/release-manifest.json", "profiles/profile-manifest.json"}
            and content_id(declared.items()) == candidate["payload"]
            and sha(files["agent/uv.lock"]) == candidate["lock"]
            and files["agent/.python-version"].decode().strip() == candidate["python"], "wrong payload or pins")
    return files


def release_shape(release):
    # Keep every manifest field except the two per-build provenance values.
    source = dict(release["source"])
    source.pop("commit")
    source.pop("built_at")
    return sha(json.dumps(dict(release, source=source), sort_keys=True).encode())


def equivalent(item, candidate):
    fields = ("branch", "release", "version", "payload", "shape", "profiles", "bundle_version",
              "python", "lock", "unit", *TOOLS)
    return (all(item[key] == candidate[key] for key in fields)
            and item.get("v2") == candidate.get("v2") and item.get("bundle", EMPTY) == candidate.get("bundle", EMPTY))


def prepare(auth):
    """No caller-selected archive, profile directory, pin or build tool."""
    import tempfile

    from . import _trial, build, ops
    from ._window_admission import _BRANCH

    root = Path(__file__).parent
    with tempfile.TemporaryDirectory(dir=auth.home) as scratch:
        path = Path(scratch) / "candidate.tar.gz"
        empty = path.parent / "empty"
        empty.mkdir()
        from ._window_trial import mixed_release

        mode = mixed_release(auth, empty)
        built = build.build_bundle("dgx_spark", path, profiles_dir=empty, client_id="internal_2", scratch=path.parent,
                                   bundle_version="window-mixed-v1" if mode else "window-empty-v1",
                                   min_agent_version=build.AGENT_VERSION)

        def capture(path, raw, digest):
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as bundle:
                manifest = bundle.extractfile("agent/release-manifest.json").read()
                code = sha(manifest)
                profiles = sha(bundle.extractfile("profiles/profile-manifest.json").read())
            candidate = dict(source=auth.approval["source"], branch=_BRANCH, archive=digest,
                             shape=release_shape(w.document(manifest)), unit=unit_hash(auth.machine),
                             payload=_trial._payload(), version=build.AGENT_VERSION, release=built["release_id"],
                             bundle_version=built["bundle_version"], code=code, profiles=profiles,
                             lock=w.digest(root.parent / "uv.lock"),
                             python=(root.parent / ".python-version").read_text().strip(),
                             **{name: sha(w.standalone(root)) if name == "_window_device.py" else w.digest(root / "remote" / name)
                                for name in TOOLS})
            if mode:
                candidate.update(mode)
            archive(raw, candidate)
            return candidate, raw

        return ops.full_transfer(path, built["release_id"], built["profile_bundle_id"], capture)


def unit_hash(machine):
    template = Path(__file__).parent / "templates/os-device-agent-dev.service.template"
    return sha(template.read_text(encoding="utf-8").format(
        service_user=machine.service_user, service_group=machine.service_group).encode())


def clean_tree():
    """Only the two pointer pairs and private interpreter links may be links."""
    require(ROOT.resolve(strict=True) == ROOT and ROOT.is_dir(), "unsafe Development root")
    for parent, dirs, names in ROOT.walk(on_error=raise_walk):
        for name in dirs + names:
            path = parent / name
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                if parent in (ROOT / "device-agent", ROOT / "profiles") and name in ("current", "previous"):
                    continue
                target = path.resolve(strict=True)
                cache = ROOT / "device-agent/cache"
                private = (path.is_relative_to(ROOT / "python") or parent == ROOT / "bin"
                           or (path.is_relative_to(ROOT / "device-agent/releases")
                               and path.relative_to(ROOT).parts[3:4] == ("venv",)))
                require((private and target.is_relative_to(ROOT))
                        or (path.is_relative_to(cache) and target.is_relative_to(cache)), "foreign Development link")
            else:
                require(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
                        "unsafe Development entry")


def raise_walk(error):
    raise error


def seal(directory):
    result = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            result.update(path.relative_to(directory).as_posix().encode() + b"\0")
            result.update(w.digest(path).encode())
    return result.hexdigest()


def native_environment():
    return dict(PATH="/usr/local/bin:/usr/bin:/bin", HOME=str(ROOT / "home"), TMPDIR=str(ROOT / "tmp"),
                XDG_CACHE_HOME=str(ROOT / "home/.cache"), UV_PYTHON_INSTALL_DIR=str(ROOT / "python"),
                UV_PYTHON_BIN_DIR=str(ROOT / "bin"), UV_CACHE_DIR=str(ROOT / "cache"),
                UV_LINK_MODE="copy", UV_NO_CONFIG="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")


def native(request, item, mode, outer):
    # Share the shipped Production verifier, native managed install and atomic
    # pointer engine. The observer owns service control and live postconditions.
    scratch = ROOT / "transfers" / item["archive"]
    require(all(w.digest(scratch / name) == item[name] for name in TOOLS), "tooling changed")
    environment = native_environment()
    environment["UV_PYTHON"] = item["python"]
    w.connected()
    subprocess.run(["/bin/bash", str(scratch / "activate.sh"), "--mode", "window-" + mode,
                    "--bundle", str(scratch), "--agent-root", str(ROOT / "device-agent"),
                    "--profiles-root", str(ROOT / "profiles"), "--service", w.DEV_UNIT, "--port", "8001",
                    "--uv-bin", request["uv"], "--release-id", item["release"], "--bundle-id", item.get("bundle", EMPTY)],
                   cwd=scratch, env=environment, stdin=outer, stdout=subprocess.DEVNULL,
                   check=True, timeout=900, pass_fds=(outer,))


def interpreter(base, item):
    python = base / "venv/bin/python"
    require(python.resolve(strict=True).is_relative_to(ROOT / "python")
            and (base / "venv/bin/uvicorn").is_file(), "foreign interpreter")
    version = subprocess.check_output([str(python), "-I", "-B", "-S", "-c",
                                       "import sys;print('.'.join(map(str,sys.version_info[:3])))"],
                                      env=native_environment(), text=True, timeout=10)
    require(version.strip() == item["python"], "wrong installed Python")


def installed(item):
    scratch = ROOT / "transfers" / item["archive"]
    files = archive((scratch / "bundle.tar.gz").read_bytes(), item)
    require({p.relative_to(scratch).as_posix() for p in scratch.rglob("*") if p.is_file()}
            == set(files) | {"bundle.tar.gz"}, "unexpected transfer scratch")
    base = ROOT / "device-agent/releases" / item["release"]
    profiles = ROOT / "profiles/releases" / item.get("bundle", EMPTY)
    for name, raw in files.items():
        require((scratch / name).read_bytes() == raw, "staging corruption")
        if name.startswith("agent/"):
            require((base / name[6:]).read_bytes() == raw, "installed candidate changed")
    require({p.relative_to(base).as_posix() for p in base.rglob("*")
             if p.is_file() and not p.is_relative_to(base / "venv")}
            == {name[6:] for name in files if name.startswith("agent/")}, "unexpected installed file")
    require({p.name for p in profiles.iterdir()} == {"specs", "scripts", "profile-manifest.json"}
            and {p.relative_to(profiles).as_posix(): p.read_bytes() for p in profiles.rglob("*") if p.is_file()}
            == {name[9:]: data for name, data in files.items() if name.startswith("profiles/")}
            and w.digest(profiles / "profile-manifest.json") == item["profiles"], "Development profiles changed")
    if "venv" in item:
        require(seal(base / "venv") == item["venv"], "environment changed")
    interpreter(base, item)


def selected(store, key="selected"):
    return store["items"][store[key]]


def points_to(link, target):
    return link.is_symlink() and link.readlink() == target and link.resolve(strict=True) == target


def audit(request):
    store = request.get("store")
    if not store:
        if not w.no_development():
            clean_tree()
            require(all(p.name in ("device-agent", "profiles") and p.is_dir() and not any(p.iterdir())
                        for p in ROOT.iterdir()), "unbound Development files")
        return
    clean_tree()
    agent = ROOT / "device-agent"
    profiles = ROOT / "profiles"
    require((agent / ".deploy.lock").stat().st_size == 0, "invalid Development lock")
    require(store["selected"] in store["items"] and all(
        re.fullmatch(r"agent-\d+\.\d+\.\d+-[0-9a-f]{12}", key) and key == item["release"]
        and re.fullmatch("[0-9a-f]{64}", item["archive"]) and re.fullmatch("[0-9a-f]{64}", item["venv"])
        for key, item in store["items"].items()), "invalid generation evidence")
    require({p.name for p in ROOT.iterdir()} <= {"device-agent", "profiles", "home", "tmp", "bin", "cache",
                                                "logs", "python", "transfers"}, "untracked Development work")
    config = agent / "config"
    allowed = {"identity.json", "agent.env"}
    if store.get("current") and selected(store, "current").get("v2"):
        allowed.update(("heavy", ".trial-guard.json"))
    require({p.name for p in config.iterdir()} <= allowed
            and not (config / "heavy/.writer").exists()
            and w.document((agent / "config/identity.json").read_bytes()) == request["identity"],
            "Development identity or F3 evidence unresolved")
    require(not any((ROOT / "tmp").iterdir())
            and all(p.name == ".cache" for p in (ROOT / "home").iterdir())
            and all(p.name == "agent.log" and p.is_file() for p in (ROOT / "logs").iterdir()),
            "pending Development work or unexpected configuration")
    require({p.name for p in (agent / "releases").iterdir()} == set(store["items"])
            and {p.name for p in (profiles / "releases").iterdir()}
            == {i.get("bundle", EMPTY) for i in store["items"].values()}
            and {p.name for p in (ROOT / "transfers").iterdir()} == {i["archive"] for i in store["items"].values()},
            "unexpected generation")
    for base in (agent, profiles):
        names = {"releases"} | ({"config", ".deploy.lock", "cache"} if base == agent else set())
        for key in ("current", "previous"):
            if store.get(key):
                names.add(key)
                link = base / key
                target = base / "releases" / (store[key] if base == agent else selected(store, key).get("bundle", EMPTY))
                require(points_to(link, target), "changed Development pointer")
        require({p.name for p in base.iterdir()} <= names, "unresolved Development writer")
    for item in store["items"].values():
        require(item["unit"] == request["unit"], "changed Development unit")
        installed(item)


def stage(request, item, raw, outer):
    files = archive(raw, item)
    require(item["source"] == request["source"] and item["unit"] == request["unit"]
            and item["release"] not in request.get("store", {}).get("items", {}),
            "wrong source or existing generation")
    clean_tree()
    for sub in ("profiles", "device-agent/config", "home", "tmp", "logs", "bin", "cache", "python"):
        (ROOT / sub).mkdir(parents=True, exist_ok=True)
    if not request.get("store"):
        with (ROOT / "device-agent/config/identity.json").open("x") as out:
            json.dump(request["identity"], out)
    scratch = ROOT / "transfers" / item["archive"]
    scratch.mkdir(parents=True)
    for name, data in dict(files, **{"bundle.tar.gz": raw}).items():
        target = scratch / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(data)
        require(target.read_bytes() == data, "partial transfer")
    for sub in ("specs", "scripts"):
        (scratch / "profiles" / sub).mkdir(exist_ok=True)
    native(request, item, "stage", outer)
    clean_tree()
    installed(item)
    item["venv"] = seal(ROOT / "device-agent/releases" / item["release"] / "venv")
    store = request.setdefault("store", {"items": {}})
    store["items"][item["release"]] = item
    store["selected"] = item["release"]
    audit(request)


def drained(item):
    # The Production bridge must never import the Development app into its interpreter.
    program = (
        "import sys;sys.path.insert(0,'.');"
        "from app.platform.linux import _trial_guard as g;"
        "g.require_recovery(persist=False)"
    )
    current = ROOT / "device-agent/current"
    subprocess.run([str(current / "venv/bin/python"), "-I", "-B", "-c", program],
                   env=native_environment(), cwd=current, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, timeout=10, check=True)
    port = str(item["port"])
    require(not any(line.split()[3].endswith(":" + port) and line.split()[0] != "TIME-WAIT"
                    for line in w.command("/usr/bin/ss", "-Hant").splitlines()), "residual model client or listener")


def live(request):
    item = selected(request["store"], "current")
    expected = dict(request["identity"], platform="linux", target_type="dgx_spark",
                    agent_version=item["version"], release_id=item["release"],
                    profile_bundle_version=item["bundle_version"], profile_bundle_id=item.get("bundle", EMPTY))
    require(w.get("/info", development=True) == expected, "wrong Development responder")
    w.check_jobs(development=True)
    state = w.get("/runtime/v2/state", development=True)
    w.vacant(state, development=True, mixed=bool(item.get("v2")))
    if item.get("v2"):
        drained(item)
    health = w.get("/health", development=True)
    require(health["status"] == "healthy" and health["version"] == item["version"]
            and health["specs_count"] == item.get("count", 0), "candidate health failed")


def inspect(request, units):
    audit(request)
    if not units:
        return "UNBOUND"
    dev = units[1]
    require(dev[2][0] == request["unit"] and dev[2][-1] == 8001, "wrong Development unit")
    store = request.get("store")
    if dev[0]:
        require(store and store.get("current") and request.get("process") == list(dev[:2])
                and request["attempt"] == request.get("owner") and request["boot"] == boot_id(),
                "unbound Development process")
        live(request)
        return "BOUND"
    require(not request.get("process"), "Development exit unresolved")
    return "INACTIVE" if store else "ABSENT"


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def guard(request, before, expected=None, failed=None):
    units = w.services(request["account"], failed)
    require(not units[0][0] and list(units[1][:2]) == (expected or [0, ""])
            and boot_id() == before["boot"] and w.installation(request, units) == before["original"],
            "window predecessor changed")
    audit(request)
    return units


def stable(request, before, failed=None):
    facts = w.observe(request, failed)
    require(not facts["blockers"] and facts["original"] == before["original"]
            and facts["boot"] == before["boot"] and facts["state"] != "PRODUCTION", "window evidence changed")
    return facts


def control(request, before, verb, outer, failed=None):
    with w.activation_lock():
        guard(request, before, request.get("process"), failed)
        since = time.monotonic_ns() // 1000
        w.service(verb, w.DEV_UNIT, outer, failed=bool(failed))
        return since


def stop(request, before, outer):
    require(request["process"] and request["owner"] == request["attempt"], "missing Development owner")
    live(request)
    control(request, before, "stop", outer)
    request.pop("process")
    # Includes inactive/dead, cgroup, listener, workers, pending jobs and a
    # fresh Production survey after the nested lock has been released.
    result = stable(request, before)
    require(result["state"] == "DOWN", "Development exit unverified")
    return result


def start(request, before, outer, failed=None):
    since = control(request, before, "start", outer, failed)
    identity = None
    for _ in range(30):
        identity, exited = w.launch(since, identity)
        if exited:
            # This exception to inactive/dead is local to this acknowledged
            # start, never inferred from a failed service on reconnect.
            require(not failed and stable(request, before, identity)["state"] == "DOWN",
                    "unverified Development failure")
            return None, identity
        try:
            units = w.services(request["account"])
            require(tuple(units[1][:2]) == identity[:2], "Development invocation replaced")
            break
        except w.Refusal as exc:
            if str(exc) != "Development listener pending":
                raise
        time.sleep(1)
    else:
        raise w.Refusal("Development startup unresolved")
    request.update(process=list(units[1][:2]), owner=request["attempt"], boot=before["boot"])
    guard(request, before, request["process"])
    result = w.observe(request)
    require(not result["blockers"] and result["state"] == "DEVELOPMENT"
            and result["process"] == request["process"] and result["boot"] == before["boot"]
            and result["original"] == before["original"], "unresolved Development launch")
    return result, None


def change(request, before, action, outer, raw=None):
    require(not before["blockers"] and before["state"] != "PRODUCTION"
            and stable(request, before) == before, "stale Development predecessor")
    store = request.get("store", {})
    if action == "stage":
        require(before["state"] == "DOWN", "stage requires both down")
        with w.activation_lock():
            guard(request, before)
            w.connected()
            stage(request, request["candidate"], raw, outer)
        result = stable(request, before)
    elif action == "drain":
        require(before["state"] == "DEVELOPMENT", "no identified Development process")
        result = stop(request, before, outer)
    else:
        require(action == "activate" and request["candidate"]["source"] == request["source"]
                and equivalent(selected(store), request["candidate"]),
                "unapproved generation")
        previous = store.get("current")
        if before["state"] == "DEVELOPMENT":
            require(previous == store["selected"], "different active generation")
            return before
        item = selected(store)
        if previous != store["selected"]:
            with w.activation_lock():
                guard(request, before)
                native(request, item, "current", outer)
                store["current"] = item["release"]
        stable(request, before)
        result, failed = start(request, before, outer)
        if failed:
            require(previous and previous != item["release"], "first activation failed")
            with w.activation_lock():
                guard(request, before, failed=failed)
                native(request, store["items"][previous], "current", outer)
                store["current"] = store["selected"] = previous
            stable(request, before, failed)
            result, _ = start(request, before, outer, failed)
            result["rolled_back"] = True
        elif previous and previous != item["release"]:
            with w.activation_lock():
                guard(request, before, request["process"])
                native(request, store["items"][previous], "previous", outer)
                store["previous"] = previous
            result = stable(request, before)
    return dict(result, store=request["store"])
