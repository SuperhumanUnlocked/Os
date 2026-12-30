"""Local launch bindings shared by deploy intake and the isolated Agent."""

import json
import re
import stat
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VerifiedMount:
    mount_key: str
    kind: str
    manifest_sha256: str
    manifest: bytes
    path: Path


def _local_path(path):
    if (not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\")
            or any(":" in part or part.endswith((" ", ".")) for part in path.parts[1:])):
        raise ValueError(f"expected absolute local path {path}")


def _bind_path(path):
    return (isinstance(path, str) and re.fullmatch(r"/[A-Za-z0-9._+/-]+", path)
            and all(part not in ("", ".", "..") for part in path[1:].split("/")))


def _serve_locator(composition):
    invocation = composition["invocation"]
    locator = invocation["serve_locator"]
    if (type(composition["version"]) is not int or composition["version"] != 1
            or invocation.keys() != {"mode", "serve_locator", "revision_flag"}
            or invocation["mode"] not in ("image_entrypoint", "explicit_serve")
            or invocation["revision_flag"] != ("include" if locator is None else "omit")
            or (locator is not None and not _bind_path(locator))):
        raise ValueError("invalid composed invocation")
    return locator


CACHE_REDIRECTS = {"HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "TRANSFORMERS_CACHE",
                   "PYTORCH_TRANSFORMERS_CACHE", "PYTORCH_PRETRAINED_BERT_CACHE"}


def _serving_mount(composition, container, inputs):
    """Resolve the validated launch's container destination, never a key convention."""
    locator = _serve_locator(composition)
    assets = composition["assets"]
    mounts = container.get("mounts", {})
    kinds = {item["mount_key"]: item["kind"] for item in assets}
    if (not kinds or len({key.lower() for key in kinds}) != len(assets)
            or kinds.keys() != inputs.keys() or kinds.keys() != mounts.keys()):
        raise ValueError("expected exact composition mount set")

    targets = {}
    for key, binding in mounts.items():
        parts = binding.split(":")
        if len(parts) != 3 or parts[2] != "ro" or not all(_bind_path(p) for p in parts[:2]):
            raise ValueError("invalid read-only mount")
        target = parts[1]
        if any(target == old or target.startswith(old + "/") or old.startswith(target + "/")
               for old in targets):
            raise ValueError("ambiguous mount destinations")
        targets[target] = key

    views = [key for key, kind in kinds.items() if kind == "model_view"]
    if locator is not None:
        if views != [targets.get(locator)]:
            raise ValueError("model view must match serve locator")
        return views[0]

    return _cache_mount(container, targets, kinds, views)


def _cache_mount(container, targets, kinds, views):
    # The upstream launch must explicitly select its cache. Never infer a
    # default from an image or accept a competing/inherited cache redirect.
    env = container.get("env", {})
    key = targets.get(env.get("HF_HOME"))
    if (views or kinds.get(key) != "cache" or CACHE_REDIRECTS.intersection(env)
            or (CACHE_REDIRECTS | {"HF_HOME"}).intersection(container.get("env_names", []))):
        raise ValueError("upstream invocation requires an unambiguous HF_HOME cache mount")
    return key


@dataclass(frozen=True)
class InstalledBinding:
    """Trusted caller's coverage of one approved component at one location."""
    mount: VerifiedMount
    directory: bool
    roots: tuple[Path, ...]


@dataclass(frozen=True)
class InstalledEvidence(InstalledBinding):
    covered: frozenset[str]


@dataclass(frozen=True)
class InstalledLaunch:
    evidence: tuple[InstalledEvidence, ...]
    settings: bytes
    launch_id: str


def _settings(upstream, image, configuration, composition, container):
    if (not isinstance(upstream, tuple) or len(upstream) != 2
            or not all(isinstance(v, str) and v for v in upstream)
            or not isinstance(image, str) or not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", image)
            or container.get("image", image) != image
            or not isinstance(configuration, bytes) or not configuration):
        raise ValueError("missing installed launch binding")
    header = json.dumps([upstream, image, composition, container], sort_keys=True,
                        allow_nan=False, separators=(",", ":")).encode()
    return header + b"\0" + configuration


def _installed_target(path, roots, directory):
    try:
        target = path.resolve(strict=True)
        _local_path(target)
        info = target.stat()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"unavailable installed asset {path}") from exc
    if (not any(target.is_relative_to(root) for root in roots)
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)):
        raise ValueError(f"invalid installed target {path}")
    return target, info


def _installed_root(mount, directory, roots, container):
    # Represent local drive paths as /D/... for portable local binding checks.
    path = mount.path
    host = path.as_posix()
    if path.drive:
        host = "/" + path.drive.rstrip(":") + host[len(path.drive):]
    if (container["mounts"][mount.mount_key].split(":")[0] != host
            or not any(path.is_relative_to(root) for root in roots)):
        raise ValueError("installed mount source mismatch")
    target, _ = _installed_target(path, roots, directory)
    if mount.kind in ("cache", "model_view") and target.parts != path.parts:
        raise ValueError("redirected model mount root")


def check_installed_start(approved: InstalledLaunch, *, upstream, image, configuration,
                          composition, container):
    """Compare to the independently qualified launch. Only probe mount roots."""
    if approved.settings != _settings(upstream, image, configuration, composition, container):
        raise ValueError("installed launch requires requalification")
    return check_installed_mounts(approved.evidence, composition, container)


def check_installed_mounts(evidence, composition, container):
    mounts = {entry.mount.mount_key: entry for entry in evidence}
    _serving_mount(composition, container, mounts)
    if len(mounts) != len(evidence):
        raise ValueError("duplicate installed binding")
    for item in composition["assets"]:
        entry = mounts[item["mount_key"]]
        mount = entry.mount
        if (mount.kind != item["kind"] or mount.manifest_sha256 != item["manifest_sha256"]):
            raise ValueError("conflicting installed binding")
        _installed_root(mount, entry.directory, entry.roots, container)
    return tuple(entry.mount for entry in evidence)
