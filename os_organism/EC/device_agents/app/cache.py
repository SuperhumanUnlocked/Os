"""Local installed Agent cache inventory and explicit inactive reset."""

import argparse
import json
import stat
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

from .core import _runtime_cache as cache
from .core import profile_inventory as inv
from .core._trial_ple import load_trial_spec
from .platform.linux import _trial_guard, container_inspector


def _references(slot):
    base = inv._PROFILES
    inv._directory(base / "releases")
    if {p.name for p in base.iterdir()} - {"current", "previous", "releases"}:
        raise ValueError("unresolved profile activation")
    links = {"current": inv._current(base)}
    previous = base / "previous"
    if inv._existing(previous) is not None:
        target = previous.resolve(strict=True)
        if (target.parent != base / "releases" or not (previous.is_junction() or previous.is_symlink())
                or previous.is_symlink() and previous.readlink() != target):
            raise ValueError("unsafe rollback pointer")
        inv._directory(target)
        links["previous"] = target
    refs = {}
    releases = []
    for path in sorted((base / "releases").iterdir()):
        _, entries, files, raw = inv._profile_bundle(path)
        releases.append((path.name, inv._sha(raw)))
        roles = [k for k, v in links.items() if v == path] or ["retained"]
        for entry in entries:
            spec = load_trial_spec(files[entry["spec"]])
            if "composition" in spec["metadata"]:
                digest = inv._hex(spec["profile"]["image"].split("@sha256:")[1])
                refs.setdefault(("productive", digest), []).append(
                    [roles, path.name, entry["profile_id"]])
    stamp, assignment = inv._read_trial(slot.root, True)
    if assignment.state == "ASSIGNED":
        summary, data = slot._snapshot()
        if "asset_counts" in data:
            digest = inv._hex(summary.image.split("@sha256:")[1])
            refs["trial", digest] = [[["assigned"], summary.bundle, summary.display_name]]
    return refs, [releases, {k: v.name for k, v in links.items()}, stamp]


def _measure(path):
    """Metadata only. No links, devices, shared inodes or mount crossings."""
    todo = [path]
    entries = []
    size = 0
    while todo:
        child = todo.pop()
        info = child.lstat()
        cache._owned(info)
        if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or child.name == ".agent-write"):
            raise ValueError("unsafe or interrupted cache write")
        if stat.S_ISDIR(info.st_mode):
            cache.directory(child)
            todo.extend(sorted(child.iterdir()))
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            size += info.st_size
        else:
            raise ValueError("unsafe cache member")
        entries.append((str(child), inv._stamp(info)))
    return size, inv._sha(inv._canonical(entries))


def _snapshot(slot):
    settings = cache.limits()
    refs, state = _references(slot)
    rows = {}
    root = cache.root()
    cache.layout()
    if inv._existing(root.parent) is not None:
        cache.directory(root.parent)
        if inv._existing(root) is not None:
            cache.directory(root)
            for path in sorted(root.iterdir()):
                key = path.name.removeprefix("reset-").split(".")[0]
                match = cache.KEY.fullmatch(key)
                retired = path.name.startswith("reset-")
                if not match or (not retired and key != path.name):
                    raise ValueError("unknown runtime cache")
                if retired:
                    inv._hex(path.name.removeprefix("reset-" + key + "."))
                namespace, digest = match.groups()
                cache.directory(path)
                if {p.name for p in path.iterdir()} != {"entries"}:
                    raise ValueError("incomplete runtime cache")
                cache.directory(path / "entries")
                size, fingerprint = _measure(path)
                # A retained release need not still have its launch approval.
                # Protect every possible overlay of its namespace and image.
                rows[path.name] = dict(bytes=size, fingerprint=fingerprint, reset=retired,
                                       profiles=refs.get((namespace, digest), []))
    return dict(root=str(root), limits=settings, caches=rows), state


def _vacant(slot, check):
    slot._require_free(check)
    if inv._existing(_trial_guard._path().with_suffix(".pending")) is not None:
        raise PermissionError("pending guard publication")
    _trial_guard.require_recovery(persist=False)
    # Include stopped containers that could still be started with the bind.
    names = container_inspector._container_names()
    for cid in names:
        raw = container_inspector._local("inspect", "--type", "container", "--format", "{{json .Mounts}}", cid)
        mounts = json.loads(raw)
        if not isinstance(mounts, list):
            raise ValueError("unknown container mounts")
        for mount in mounts:
            if mount["Type"] == "bind":
                source = Path(mount["Source"])
                if not source.is_absolute() or cache.overlap(source.resolve(strict=False), cache.root()):
                    raise PermissionError("container retains cache access")
    if names != container_inspector._container_names():
        raise PermissionError("container inventory changed")
    check()


def maintain(key=None, apply=None):
    with ExitStack() as stack:
        if inv.DEVELOPMENT:
            from .core import _window

            # Same physical window lock as the Development exchange.
            stack.enter_context(_window._exclusive(SimpleNamespace(ROOT=Path("/opt/os_organism"))))
        slot, _, check = stack.enter_context(inv._deployment())
        snapshot, state = _snapshot(slot)
        try:
            _vacant(slot, check)
        except (OSError, ValueError):
            if key is not None:
                raise
            return dict(snapshot, candidates=[], status="busy or unresolved")
        check()
        if (snapshot, state) != _snapshot(slot):
            raise PermissionError("cache or installation changed")
        candidates = [name for name, row in snapshot["caches"].items()
                      if not row["profiles"] and not row["reset"]]
        if key is None:
            return dict(snapshot, candidates=candidates)
        if key not in candidates:
            raise PermissionError("unknown, referenced or retired cache")
        token = inv._sha(inv._canonical([key, snapshot, state, inv._sha(check.agent_manifest)]))
        if apply is None:
            return dict(snapshot, preview=key, token=token)
        if token != apply:
            raise PermissionError("stale reset preview")
        path = cache.root() / key
        destination = path.with_name(f"reset-{key}.{token}")
        if inv._existing(destination) is not None:
            raise FileExistsError("prior reset retained")
        _vacant(slot, check)
        if (snapshot, state) != _snapshot(slot):
            raise PermissionError("reset target changed")
        check()
        # One rename is the commit point. No recursive deletion or automatic
        # recovery. A lost receipt can be resolved with list.
        path.rename(destination)
        return dict(reset=key, retained=str(destination), limits=snapshot["limits"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True)
    actions.add_parser("list").set_defaults(key=None, apply=None)
    reset = actions.add_parser("reset")
    reset.add_argument("key")
    reset.add_argument("--apply", metavar="PREVIEW_TOKEN")
    args = parser.parse_args()
    try:
        print(json.dumps(maintain(args.key, args.apply), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.exit(1, f"cache operation refused: {exc}\n")


if __name__ == "__main__":
    main()
