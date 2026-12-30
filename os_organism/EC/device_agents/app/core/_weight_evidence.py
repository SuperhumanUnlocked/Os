"""Device-private D12 provenance. Only deployment under the slot locks uses this file."""

import hashlib
import os
import tempfile
from pathlib import Path

from . import profile_inventory as inventory
from .installed_assets import _local_path


def _pair(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino, info.st_mtime_ns]


def _read(slot, pair):
    path = slot.root / ".weights"
    if pair is None or not os.path.lexists(path):
        return {}
    raw = inventory._regular(path, 32 << 20)
    checksum, body = raw.split(b"\n", 1)
    if checksum != hashlib.sha256(body).hexdigest().encode():
        raise ValueError("corrupt Device weight evidence")
    doc = inventory._document(body, {"version", "device", "root", "pair", "entries"})
    if (type(doc["version"]) is not int or doc["version"] != 1 or doc["device"] != slot.device
            or doc["root"] != str(slot.root) or type(doc["entries"]) is not dict):
        raise ValueError("foreign Device weight evidence")
    # An old writer can replace v1 without maintaining this file. Never
    # resurrect its predecessor's provenance, even on a byte-identical rewrite.
    if doc["pair"] != pair:
        return {}
    for key, row in doc["entries"].items():
        inventory._hex(key)
        if (not isinstance(row, dict) or row.keys() != {"origin", "state", "digest", "stamp"}
                or row["state"] not in ("source", "baseline", "verified")
                or not isinstance(row["origin"], str) or not row["origin"].strip()
                or not isinstance(row["digest"], str) or not row["digest"].startswith("sha256:")):
            raise ValueError("invalid Device weight evidence")
        inventory._hex(row["digest"][7:])
        source, target, dev, ino, size, mtime, ctime = row["stamp"]
        if not ino or any(type(n) is not int for n in (dev, ino, size, mtime, ctime)):
            raise ValueError("invalid Device target evidence")
        _local_path(Path(source))
        _local_path(Path(target))
    return doc["entries"]


class Coverage(dict):
    """Only the dictionary itself is serialized to the unchanged legacy index."""

    def __init__(self, slot, legacy, check, changed=()):
        super().__init__(legacy)
        self.slot = slot
        self.approval = None
        self.check = check
        path = slot.root / ".installed"
        pair = _pair(path) if os.path.lexists(path) else None
        if changed:
            # Revoke the legacy reader first. An interrupted withdrawal
            # leaves no selectable pair, even when alias resolution fails.
            check()
            path.unlink(missing_ok=True)
        self.weights = _read(slot, pair)
        if changed:
            self.withdraw(changed)

    def revoke(self):
        self.check()
        (self.slot.root / ".installed").unlink(missing_ok=True)
        (self.slot.root / ".weights").unlink(missing_ok=True)

    def withdraw(self, paths):
        self.revoke()
        names, identities, missing = set(), set(), set()
        for path in paths:
            _local_path(path)
            names.update((path, path.resolve()))
            try:
                info = path.stat()
                identities.add((info.st_dev, info.st_ino))
            except FileNotFoundError:
                missing.add(path)
        # Follow both old and current names, including replacement of a
        # shared target. An alias may itself have acquired a new identity.
        by_node = {}
        by_name = {}
        for group in [*self.values(), self.weights]:
            for key, value in group.items():
                stamp = value["stamp"] if group is self.weights else value
                source, target, dev, ino = stamp[:4]
                paths = Path(source), Path(target)
                node = dev, ino
                by_node.setdefault(node, []).append((group, key, paths))
                for path in paths:
                    by_name.setdefault(path, set()).add(node)
                    if path in names or any(parent in names for parent in path.parents):
                        identities.add(node)
                        missing.difference_update((path, *path.parents))
        if missing:
            # No saved identity for a disappeared alias. The affected set
            # cannot be bounded, so forfeit reuse in both formats.
            self.clear()
            self.weights.clear()
            return
        while identities:
            for group, key, paths in by_node.pop(identities.pop(), ()):
                del group[key]
                names.update(paths)
                for path in paths:
                    identities.update(by_name.pop(path, ()))
        return names

    def publish(self, staged):
        path = self.slot.root / ".weights"
        if not self.weights:
            path.unlink(missing_ok=True)
            return
        body = inventory._canonical(dict(version=1, device=self.slot.device, root=str(self.slot.root),
                                         pair=_pair(staged), entries=self.weights))
        raw = hashlib.sha256(body).hexdigest().encode() + b"\n" + body
        if len(raw) > 32 << 20:
            raise ValueError("weight evidence exceeds private record limit")
        handle = tempfile.NamedTemporaryFile(dir=self.slot.root, delete=False)
        temp = Path(handle.name)
        try:
            with handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            if temp.read_bytes() != raw:
                raise ValueError("weight staging changed")
            self.check()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
