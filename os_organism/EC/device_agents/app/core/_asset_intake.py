"""Deployment intake shared by the installed app and the offline builder."""

import hashlib
import json
import ntpath
import os
import re
import stat
import tempfile
from contextlib import contextmanager
from copy import copy
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from ._weight_evidence import Coverage
from .installed_assets import (
    InstalledEvidence,
    InstalledLaunch,
    VerifiedMount,
    _bind_path,
    _cache_mount,
    _installed_root,
    _installed_target,
    _local_path,
    _serving_mount,
    _settings,
)


def _asset_path(path: str) -> list[str]:
    if not isinstance(path, str):
        raise ValueError("expected relative asset path")
    parts = path.split("/")
    for part in parts:
        if (not re.fullmatch(r"[a-zA-Z0-9_.-]+", part)
                or part.endswith(".") or ntpath.isreserved(part)):
            raise ValueError(f"unsafe asset path {path!r}")
    return parts


def canonical_asset_manifest(value: dict) -> tuple[str, str]:
    """Return digest and canonical JSON for expected inputs only, excluding self identity."""
    _validate_manifest(value)
    content = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(content.encode()).hexdigest(), content


def _validate_manifest(value, *, gaps=()):
    def closed(obj, *keys):
        if not isinstance(obj, dict) or obj.keys() != set(keys):
            raise ValueError(f"expected exactly {keys}")

    closed(value, "version", "mount_key", "kind", "sources", "recipe_sha256", "members")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("unsupported asset manifest version")
    if len(_asset_path(value["mount_key"])) != 1 or value["kind"] not in (
        "model_view", "overlay", "ple", "mtp", "config", "cache",
    ):
        raise ValueError("invalid asset binding")
    sources = value["sources"]
    if not isinstance(sources, dict) or not sources:
        raise ValueError("missing asset sources")
    for name, revision in sources.items():
        _asset_path(name)
        if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{40}", revision) or revision == "0" * 40:
            raise ValueError("expected pinned source commit")
    digest = re.compile("sha256:[0-9a-f]{64}")
    recipe = value["recipe_sha256"]
    if recipe is None:
        if len(sources) != 1:
            raise ValueError("multi-source derivation requires recipe")
    elif not isinstance(recipe, str) or not digest.fullmatch(recipe):
        raise ValueError("expected pinned recipe")

    members = value["members"]
    if not isinstance(members, list) or not members:
        raise ValueError("missing asset members")
    prefixes = {}
    files = set()
    previous = ""
    for member in members:
        closed(member, "path", "length", "sha256")
        path = member["path"]
        parts = _asset_path(path)
        if path <= previous:
            raise ValueError("expected strictly sorted asset members")
        previous = path
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            if prefixes.setdefault(prefix.lower(), prefix) != prefix or prefix in files:
                raise ValueError("aliased or overlapping asset members")
        files.add(path)
        if type(member["length"]) is not int or member["length"] < 0:
            raise ValueError("invalid member length")
        if path in gaps and member["sha256"] is None:
            continue
        if not isinstance(member["sha256"], str) or not digest.fullmatch(member["sha256"]):
            raise ValueError("invalid member digest")


def _frame(hasher, path: str, payload: bytes) -> None:
    encoded = path.encode("utf-8")
    hasher.update(len(encoded).to_bytes(8, "big"))
    hasher.update(encoded)
    hasher.update(len(payload).to_bytes(8, "big"))
    hasher.update(payload)


def content_id(entries) -> str:
    """Full sha256 over (path, payload) pairs, order-independent by sorting.

    ``entries`` is any iterable of ``(relative_posix_path, bytes)``. An empty
    iterable yields the sha256 of empty input -- a real, comparable digest, so
    an empty release has an identity rather than a null.
    """
    hasher = hashlib.sha256()
    for path, payload in sorted(entries, key=lambda item: item[0]):
        _frame(hasher, path, payload)
    return hasher.hexdigest()


@dataclass(frozen=True)
class LocalAsset:
    manifest: bytes
    source: Path
    sources: dict[str, str]
    recipe: bytes | None
    directory: bool


def _node(path, directory):
    info = path.lstat()
    check = stat.S_ISDIR if directory else stat.S_ISREG
    if (not check(info.st_mode) or not info.st_ino
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not directory and info.st_nlink != 1)):
        raise ValueError(f"unsafe asset node {path}")
    return info


def _identity(info):
    return info.st_dev, info.st_ino


def _anchor(path, directory=True):
    _local_path(path)
    chain = [_identity(_node(p, True)) for p in reversed(path.parents)]
    chain.append(_identity(_node(path, directory)))
    if path.resolve(strict=True).parts != path.parts:
        raise ValueError(f"aliased asset root {path}")
    return chain


def _stream(path, member, stamp, output=None, *, installed=False, baseline=False):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_NONBLOCK", 0)
    digest = hashlib.sha256()
    length = 0
    with os.fdopen(os.open(path, flags), "rb") as reader:
        info = os.fstat(reader.fileno())
        if (not stat.S_ISREG(info.st_mode) or (not installed and info.st_nlink != 1)
                or (_identity(info), info.st_size, info.st_mtime_ns) != stamp or info.st_size != member["length"]):
            raise ValueError(f"changed asset {path}")
        while chunk := reader.read(1024 * 1024):
            length += len(chunk)
            if length > member["length"]:
                raise ValueError(f"oversized asset {path}")
            if output is not None:
                output.write(chunk)
            digest.update(chunk)
    actual = "sha256:" + digest.hexdigest()
    if length != member["length"] or (not baseline and actual != member["sha256"]):
        raise ValueError(f"asset bytes mismatch {path}")
    return actual


def _snapshot_prefix(upstream):
    model, revision = upstream
    parts = _asset_path(model)
    if len(parts) > 2 or any("--" in part or part.startswith("-") for part in parts):
        raise ValueError("ambiguous HF repository")
    return f"hub/models--{'--'.join(parts)}/snapshots/{revision}"


def _model_inventory(mount, members, upstream):
    """Check the selected tree only. Do not walk other revisions or repositories."""
    prefix = _snapshot_prefix(upstream) if mount.kind == "cache" else ""
    root = mount.path / prefix
    if root.parent.name == "snapshots" and root.parent.parent.name.startswith("models--"):
        expected_repo = "models--" + upstream[0].replace("/", "--")
        if root.name != upstream[1] or root.parent.parent.name != expected_repo:
            raise ValueError("conflicting model snapshot")
    try:
        _anchor(root)
        expected = {mount.path / name for name in members}
        directories = [root]
        while directories:
            for path in directories.pop().iterdir():
                info = path.lstat()
                if stat.S_ISDIR(info.st_mode):
                    _node(path, True)
                    directories.append(path)
                elif path not in expected:
                    raise ValueError("unexpected model member")
                else:
                    expected.remove(path)
        if expected:
            raise ValueError("missing model member")
    except OSError as exc:
        raise ValueError("unavailable model inventory") from exc


def _model_target(mount, path, roots, container):
    """A host-visible target is insufficient. Follow the link as Docker sees it."""
    target, info = _installed_target(path, roots, False)
    if path == target:
        return target, info
    # Model directories were checked without following links. A file link
    # must reach its regular target directly, without another redirect.
    if not path.is_symlink():
        raise ValueError("redirected model member")
    link = path.readlink()
    if link.is_absolute():
        # An absolute host link only survives at an identical container path.
        if not any(link.is_relative_to(Path(source)) and source == destination
                   for source, destination, _ in (v.split(":") for v in container["mounts"].values())):
            raise ValueError("unmounted absolute model target")
        candidate = link
    else:
        candidate = path.parent
        for index, part in enumerate(link.parts):
            candidate = candidate.parent if part == ".." else candidate / part
            if not candidate.is_relative_to(mount.path):
                raise ValueError("model link escapes its mount")
            if index < len(link.parts) - 1:
                _node(candidate, True)
    if mount.kind == "cache":
        repository = mount.path.joinpath(*path.relative_to(mount.path).parts[:2])
        if target.parent != repository / "blobs":
            raise ValueError("snapshot link must select a repository blob")
    if candidate.parts != target.parts:
        raise ValueError("redirected model target")
    return target, info


def _expected(item, local, upstream, serving):
    key = item["mount_key"]
    value = json.loads(local.manifest.decode("utf-8"))
    digest, canonical = canonical_asset_manifest(value)
    kind = value["kind"]
    if (canonical.encode() != local.manifest or item != {
            "mount_key": value["mount_key"], "kind": kind, "manifest_sha256": digest}):
        raise ValueError(f"manifest binding mismatch for {key}")
    recipe = local.recipe
    if (local.sources != value["sources"]
            or (key == serving and upstream not in value["sources"].items())
            or (upstream[0] in value["sources"] and value["sources"][upstream[0]] != upstream[1])
            or (recipe is not None and not recipe)
            or ("sha256:" + hashlib.sha256(recipe).hexdigest() if recipe else None)
            != value["recipe_sha256"]):
        raise ValueError(f"missing or inconsistent source evidence for {key}")

    members = {m["path"]: m for m in value["members"]}
    if key == serving and kind == "cache":
        snapshot = _snapshot_prefix(upstream)
        if not all(name.startswith(snapshot + "/") for name in members):
            raise ValueError("expected members of the pinned HF snapshot")
    _local_path(local.source)
    if type(local.directory) is not bool or (not local.directory and (
            kind not in ("overlay", "config") or set(members) != {local.source.name})):
        raise ValueError("single file must match its sole declared member")
    return VerifiedMount(key, kind, digest, canonical.encode(), local.source), local.directory, members


@dataclass(frozen=True)
class InventoryMember:
    """Independent operator input, never populated by a package or Trial order."""

    path: str
    length: int
    target: Path
    data_only_weight: bool
    sha256: str | None


def _weight_key(key, kind, upstream, sources, recipe, source, roots, name):
    # Auxiliary identity comes from the complete source map and recipe.
    # Retain the original key for an independently provisioned single pin.
    if kind in ("ple", "mtp"):
        upstream = next(iter(sources.items())) if len(sources) == 1 else None
    return hashlib.sha256(_encoded([
        key, kind, upstream, sources, recipe, str(source), list(map(str, roots)), name,
    ])).hexdigest()


def _stamp(path, target, info):
    return [str(path), str(target), *_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def _provision(index, prior_weights, *, origin, upstream, sources, recipe, mount_key, kind, source, roots,
               container, inventory, review, verify=False):
    """Provision one independently inventoried directory before sealing its v1 manifest."""
    if (type(origin) is not str or not origin.strip() or type(verify) is not bool
            or kind not in ("model_view", "cache", "ple", "mtp")
            or not isinstance(upstream, tuple) or len(upstream) != 2
            or not isinstance(upstream[0], str) or not upstream[0]
            or not isinstance(upstream[1], str) or not re.fullmatch("[0-9a-f]{40}", upstream[1])
            or upstream[1] == "0" * 40
            or ((kind in ("cache", "model_view") or upstream[0] in sources) and upstream not in sources.items())
            or (recipe is not None and (not isinstance(recipe, bytes) or not recipe))
            or not roots or container["mounts"].keys() != {mount_key}):
        raise ValueError("invalid weight inventory binding")
    roots, inventory = tuple(roots), tuple(inventory)
    sources = dict(sources)
    container = json.loads(_encoded(container))
    if any(not isinstance(m, InventoryMember) or type(m.data_only_weight) is not bool for m in inventory):
        raise ValueError("expected administrative inventory")
    value = dict(version=1, mount_key=mount_key, kind=kind, sources=dict(sources),
                 recipe_sha256="sha256:" + hashlib.sha256(recipe).hexdigest() if recipe else None,
                 members=[dict(path=m.path, length=m.length, sha256=m.sha256) for m in inventory])
    weights = {m.path for m in inventory if m.data_only_weight}
    _validate_manifest(value, gaps=weights)
    if not weights:
        raise ValueError("no approved weights")
    mount = VerifiedMount(mount_key, kind, "", b"", source)
    parts = container["mounts"][mount_key].split(":")
    if len(parts) != 3 or parts[-1] != "ro" or not _bind_path(parts[1]):
        raise ValueError("expected read-only weight mount")
    if kind == "cache":
        _cache_mount(container, {parts[1]: mount_key}, {mount_key: kind}, ())
    members = {m["path"]: m for m in value["members"]}
    if kind == "cache" and not all(n.startswith(_snapshot_prefix(upstream) + "/") for n in members):
        raise ValueError("expected members of the pinned HF snapshot")

    def observe():
        for root in roots:
            _anchor(root)
            if root.is_relative_to(index.slot.root) or index.slot.root.is_relative_to(root):
                raise ValueError("inventory overlaps private slot")
        _installed_root(mount, True, roots, container)
        _model_inventory(mount, members, upstream)
        stamps = {}
        for entry in inventory:
            path = source / entry.path
            target, info = _model_target(mount, path, roots, container)
            if target.parts != entry.target.parts or info.st_size != entry.length:
                raise ValueError("weight inventory target or length mismatch")
            stamps[entry.path] = _stamp(path, target, info)
        return stamps

    before = observe()
    known = {}
    for row in prior_weights.values():
        stamp = row["stamp"]
        known[tuple(stamp[2:4])] = row["digest"]
    reads, missing, pending = [], [], {}
    for name, member in members.items():
        token = _weight_key(mount_key, kind, upstream, sources, value["recipe_sha256"], source, roots, name)
        prior = prior_weights.get(token)
        if prior:
            if (name not in weights or prior["origin"] != origin or prior["stamp"] != before[name]
                    or member["sha256"] not in (None, prior["digest"])):
                raise ValueError("conflicting Device weight evidence")
        node = tuple(before[name][2:4])
        if member["sha256"] is not None and known.setdefault(node, member["sha256"]) != member["sha256"]:
            raise ValueError("conflicting weight alias digest")
        if name not in weights:
            continue
        independent = member["sha256"] is not None
        if prior:
            member["sha256"] = prior["digest"]
            independent |= prior["state"] != "baseline"
        if member["sha256"] is None:
            missing.append(name)
        if verify or member["sha256"] is None:
            reads.append(name)
        if verify:
            state = "verified" if independent else "baseline"
        elif prior:
            state = prior["state"]
        else:
            state = "source" if independent else "baseline"
        pending[token] = (name, state)

    # Hardlinked members still have separate provenance and expectations.
    # One observed stream suffices for the same actual regular file.
    distinct = {}
    for name in reads:
        distinct.setdefault(tuple(before[name][2:4]), name)
    report = dict(missing=tuple(missing), reads=tuple(str(source / n) for n in distinct.values()),
                  bytes=sum(members[n]["length"] for n in distinct.values()))
    if review(report) is not True:
        raise PermissionError("weight provisioning declined")
    index.check()
    if observe() != before:
        raise ValueError("changed weight inventory")
    for name in reads:
        _, target, dev, ino, length, mtime, _ = before[name]
        member = members[name]
        first = distinct[dev, ino]
        if first == name:
            member["sha256"] = _stream(Path(target), member, ((dev, ino), length, mtime),
                                       installed=True, baseline=member["sha256"] is None)
        else:
            member["sha256"] = members[first]["sha256"]
        if known.setdefault((dev, ino), member["sha256"]) != member["sha256"]:
            raise ValueError("conflicting weight alias digest")
    if observe() != before:
        raise ValueError("changed weight inventory")
    for token, (name, state) in pending.items():
        index.weights[token] = dict(origin=origin, state=state, digest=members[name]["sha256"], stamp=before[name])
    return canonical_asset_manifest(value)


def intake_installed_assets(composition, inputs, *, container, upstream, image, configuration,
                            approved_roots, trusted=None, slot=None):
    """Explicit local reuse. Pins, recipe and manifest expectations must be
    independently approved. Pass only still-valid trusted coverage, omitting
    affected members on declared change. Alternatively consult the Device
    isolated slot under exclusion. This grants no launch approval or publication.
    """
    if slot is not None:
        if trusted is not None:
            raise ValueError("ambiguous coverage authority")
        with slot._exclusive() as check:
            slot._require_free(check)
            if os.path.lexists(slot.root / ".writer"):
                raise ValueError("unresolved Trial transition")
            index = Coverage(slot, slot._installed_index(), check)
            return _intake(composition, inputs, container, upstream, image, configuration,
                           approved_roots, None, index)
    return _intake(composition, inputs, container, upstream, image, configuration, approved_roots, trusted, None)


def _scope(kind, source, upstream):
    return source / _snapshot_prefix(upstream) if kind == "cache" else source


def _prior_facts(index, scopes):
    """Collect expectations once, using the approved generation instead of the proposal."""
    stamps = {}
    for group in index.values():
        for stamp in group.values():
            stamps.setdefault(Path(stamp[0]), []).append(stamp)
    for row in index.weights.values():
        stamp = row["stamp"]
        stamps.setdefault(Path(stamp[0]), []).append(stamp)

    # Legacy stamps do not include lengths. Use the approved generation's
    # pinned manifests even if the separate weight file is unavailable.
    lengths = {}
    models = []
    records = [(entry, None) for entry in index.productive.values()]
    records.extend((entry, generation) for generation, entry in (index.approval or {}).get("approvals", {}).items())
    for entry, generation in records:
        assets = entry["assets"]
        if not assets:
            continue
        data = index.slot._load(generation)[1] if generation else entry
        for key, kind, digest, source, directory, roots, _ in assets["bindings"]:
            root = Path(source)
            if not any(root.is_relative_to(scope) or scope.is_relative_to(root) for scope in scopes):
                continue
            raw = data["files"][f"asset-{digest[7:]}.json"]
            members = json.loads(raw)["members"]
            for member in members:
                path = root / member["path"] if directory else root
                lengths[path] = member["length"]
            if kind == "model_view" or (kind == "cache" and not any(
                    binding[1] == "model_view" for binding in assets["bindings"])):
                mount = VerifiedMount(key, kind, digest, raw.encode(), root)
                models.append((mount, tuple(map(Path, roots)), assets, [m["path"] for m in members]))

    paths = {path: (stamps.get(path, ()), lengths.get(path)) for path in stamps.keys() | lengths.keys()
             if any(path.is_relative_to(scope) for scope in scopes)}
    return paths, models


def _saved_drift(index, paths, models):
    damaged = set()

    def revoke(path):
        # Retire both readers at the first observation, before probing
        # further names or doing any fallible alias resolution.
        if not damaged:
            index.revoke()
        damaged.add(path)

    for path, (stamps, length) in paths.items():
        try:
            target = path.resolve(strict=True)
            info = target.stat()
            observed = _stamp(path, target, info)
        except (OSError, RuntimeError):
            revoke(path)
            continue
        if (not stat.S_ISREG(info.st_mode) or (length is not None and info.st_size != length)
                or any(observed[:len(stamp)] != stamp for stamp in stamps)):
            revoke(path)
    for mount, roots, assets, names in models:
        if any(path.is_relative_to(mount.path) for path in damaged):
            continue
        try:
            _model_inventory(mount, names, assets["upstream"])
            for name in names:
                _model_target(mount, mount.path / name, roots, assets["container"])
        except (OSError, ValueError, RuntimeError):
            # Unexpected entries or unsafe links can invalidate the tree
            # even if the old regular file still resolves on the host.
            revoke(mount.path)
    return damaged


@contextmanager
def _observe_assets(index, scopes):
    """Reconcile before reuse and on every exit, including early inventory failures."""
    if not isinstance(index, Coverage):
        yield
        return
    # Never publish partial intake results while revoking an old approval.
    previous = copy(index)
    previous.weights = index.weights.copy()
    for key, group in index.items():
        previous[key] = group.copy()

    paths, models = _prior_facts(previous, scopes)

    def reconcile(failed=False):
        damaged = _saved_drift(previous, paths, models if failed else ())
        if damaged:
            affected = previous.withdraw(damaged)
            approval = previous.approval
            if approval:
                # Keep a current independent approval only if none of its
                # mounts participates in the withdrawn alias closure.
                for generation, entry in list(approval["approvals"].items()):
                    assets = entry["assets"]
                    if assets and (not affected or any(
                            path.is_relative_to(binding[3]) for binding in assets["bindings"] for path in affected)):
                        del approval["approvals"][generation]
            _save_installed(previous.slot, previous, approval, previous.check)
            raise ValueError("observed installed asset drift")

    reconcile()
    try:
        yield
    except BaseException:
        reconcile(failed=True)
        raise
    reconcile()


def _intake(composition, inputs, container, upstream, image, configuration, approved_roots, trusted, index):
    scopes = tuple(_scope(item["kind"], inputs[item["mount_key"]].source, upstream)
                   for item in composition["assets"] if item["mount_key"] in inputs) if isinstance(index, Coverage) else ()
    with _observe_assets(index, scopes):
        return _check_assets(composition, inputs, container, upstream, image, configuration,
                             approved_roots, trusted, index)


class MissingCoverage(ValueError):
    """A handoff must not fill missing intake evidence."""


def _check_assets(composition, inputs, container, upstream, image, configuration, approved_roots, trusted, index):
    settings = _settings(upstream, image, configuration, composition, container)
    serving = _serving_mount(composition, container, inputs)
    if approved_roots.keys() != inputs.keys():
        raise ValueError("expected approved roots for every mount")
    expected = [_expected(item, inputs[item["mount_key"]], upstream, serving)
                for item in composition["assets"]]
    result = []
    reused = []
    for mount, directory, members in expected:
        key = mount.mount_key
        roots = tuple(approved_roots[key])
        for root in roots:
            _anchor(root)
        _installed_root(mount, directory, roots, container)
        if key == serving:
            _model_inventory(mount, members, upstream)
        prior = trusted.get(key) if trusted else None
        covered = frozenset()
        if (isinstance(prior, InstalledEvidence) and prior.mount == mount
                and prior.directory is directory and prior.roots == roots
                and isinstance(prior.covered, frozenset) and prior.covered <= members.keys()):
            covered = prior.covered
        if index is not None:
            component = hashlib.sha256(_encoded([
                mount.manifest_sha256, str(mount.path), directory, list(map(str, roots)),
            ])).hexdigest()
            saved = index.setdefault(component, {})
            covered = saved.keys()
        recipe = json.loads(mount.manifest)["recipe_sha256"]
        for name, member in members.items():
            path = mount.path / name if directory else mount.path
            weight = None
            if isinstance(index, Coverage) and index.weights:
                token = _weight_key(key, mount.kind, upstream, inputs[key].sources, recipe, mount.path, roots, name)
                weight = index.weights.get(token)
            if weight and (key == serving or mount.kind in ("ple", "mtp")):
                reused.append((mount, roots, path, member, weight))
                continue
            if key == serving:
                target, info = _model_target(mount, path, roots, container)
                if info.st_size != member["length"]:
                    raise ValueError("model member length mismatch")
                if name in covered:
                    if index is not None and saved[name] != [str(path), str(target), *_identity(info)]:
                        raise ValueError("changed covered model target")
                    continue
            elif name in covered:
                continue
            else:
                target, info = _installed_target(path, roots, False)
            if getattr(index, "covered_only", False):
                raise MissingCoverage(f"{key}/{name} requires separate intake")
            stamp = _identity(info), info.st_size, info.st_mtime_ns
            _stream(target, member, stamp, installed=True)
            after, observed = (_model_target(mount, path, roots, container) if key == serving
                               else _installed_target(path, roots, False))
            if after != target or (_identity(observed), observed.st_size, observed.st_mtime_ns) != stamp:
                raise ValueError("changed installed member")
            if index is not None:
                saved[name] = [str(path), str(target), *_identity(info)]
        # Return only local content coverage to callers of the legacy in-memory API.
        local = frozenset(members if index is None else saved)
        result.append(InstalledEvidence(mount, directory, roots, local))
    # Recheck after potentially slow content reads, before publishing approval.
    for mount, roots, path, member, weight in reused:
        target, info = _model_target(mount, path, roots, container)
        if weight["digest"] != member["sha256"] or weight["stamp"] != _stamp(path, target, info):
            raise ValueError("conflicting installed weight evidence")
    return InstalledLaunch(tuple(result), settings, content_id([("launch", settings)]))


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _save_installed(slot, index, approval, check):
    header = dict(version=1, device=slot.device, root=str(slot.root), approval=approval)
    body = _encoded(header) + b"\n" + _encoded(index)
    raw = hashlib.sha256(body).hexdigest().encode() + b"\n" + body
    if len(raw) > 32 * 1024 * 1024:
        raise ValueError("installed evidence exceeds private record limit")
    handle = tempfile.NamedTemporaryFile(dir=slot.root, delete=False)
    stage = Path(handle.name)
    try:
        with handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if stage.read_bytes() != raw:
            raise ValueError("installed staging changed")
        check()
        if isinstance(index, Coverage):
            index.publish(stage)
            check()
        os.replace(stage, slot.root / ".installed")
        return raw
    finally:
        stage.unlink(missing_ok=True)


def approve_trial_assets(slot, assignment, *, argv, upstream, image, configuration, composition,
                         container, inputs, approved_roots, qualified_launch, changed=()):
    """Deploy-only. All expectations and qualification come from independent
    administration for this assignment. Never forward request or preview data
    as authority. Declare changed local paths before allowing further use.
    """
    with slot._exclusive() as check:
        slot._require_free(check)
        if (slot.root / ".writer").exists():
            raise ValueError("unresolved Trial transition")
        index = Coverage(slot, slot._installed_index(), check, changed)
        _save_installed(slot, index, None, check)
        current, data = slot._snapshot()
        installed, approval = _verify_assets(
            slot, current, data, assignment, index, argv=argv, upstream=upstream, image=image,
            configuration=configuration, composition=composition, container=container,
            inputs=inputs, approved_roots=approved_roots, qualified_launch=qualified_launch)
        _save_installed(slot, index, approval, check)
        return installed


def _verify_assets(slot, current, data, assignment, index, *, argv, upstream, image, configuration,
                   composition, container, inputs, approved_roots, qualified_launch):
    if (data is None or current != assignment or current.image != image
            or type(argv) is not tuple or not all(isinstance(arg, str) for arg in argv)
            or data["files"][data["entry"]["spec"]].encode() != configuration):
        raise ValueError("wrong Trial assignment")
    spec = yaml.safe_load(configuration)
    if (composition != spec["metadata"].get("composition") or upstream[0] != spec["profile"]["model"]
            or qualified_launch != content_id([
                ("launch", _settings(upstream, image, configuration, composition, container))])):
        raise ValueError("installed launch requires requalification")
    for local in inputs.values():
        _local_path(local.source)
        for path in (local.source, local.source.resolve()):
            if path.is_relative_to(slot.root) or slot.root.is_relative_to(path):
                raise ValueError("installed asset overlaps private Trial layout")
    installed = _intake(composition, inputs, container, upstream, image, configuration,
                        approved_roots, None, index)
    bindings = []
    for entry in installed.evidence:
        mount = entry.mount
        name = f"asset-{mount.manifest_sha256[7:]}.json"
        if data["files"][name].encode() != mount.manifest:
            raise ValueError("wrong Trial manifest")
        bindings.append([mount.mount_key, mount.kind, mount.manifest_sha256, str(mount.path),
                         entry.directory, list(map(str, entry.roots)), len(json.loads(mount.manifest)["members"])])
    approval = dict(assignment=asdict(current), upstream=upstream, container=container,
                    argv=argv, launch_id=installed.launch_id, bindings=bindings)
    return installed, approval
