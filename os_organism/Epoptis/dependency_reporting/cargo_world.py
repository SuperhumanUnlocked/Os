"""Declared state of a Cargo world, read off its three declaration files.

A Cargo world is a directory holding ``Cargo.toml``, ``Cargo.lock`` and
``rust-toolchain.toml``. :func:`observe` reads those three files and returns
what they *declare*: the toolchain request, the direct dependency declarations
and the locked package set, each with the digest of the bytes it was read from.

**Read-only by construction.** This module reads three files with
:meth:`pathlib.Path.read_bytes` and parses them with the standard library's
:mod:`tomllib`. It imports no subprocess, socket or Cargo machinery, and opens
nothing for writing: there is no Cargo command here to guard, because there is
no command at all. The uv observer needs :func:`worlds.assert_noninterfering`
because it spawns uv; this one has nothing to spawn.

**Declarations, not conclusions.** Nothing here decides whether the lock is
current for the manifest, which part of the lock a target would select, or what
is built, fetched or installed. Those need Cargo's own resolver; answering them
from the files would make a second resolver, and a second source of truth.

**Verbatim.** Versions and requirements are kept as the strings the files hold.
``1.2.1+spec-1.1.0`` stays exactly that: SemVer build metadata is part of the
locked identity, and PEP 440 parsing would reject or rewrite it.

**A broken world is a fault, never an empty one.** A missing file, bytes that
are not UTF-8 TOML, or a value of the wrong shape raises
:class:`CargoWorldError` naming the file and the reason. An empty dependency
list therefore always means the files declare none.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

CARGO_MANIFEST = "Cargo.toml"
CARGO_LOCK = "Cargo.lock"
RUST_TOOLCHAIN = "rust-toolchain.toml"

# Dependency kinds, in Cargo's own words for them (``cargo metadata`` reports
# ``null`` / "dev" / "build"; "normal" names the null so it can be a string).
KIND_NORMAL = "normal"
KIND_DEV = "dev"
KIND_BUILD = "build"

# Manifest tables per kind. Cargo still accepts the underscore spellings
# (with a deprecation warning), so a world using them declares real dependencies.
_DEPENDENCY_TABLES = (
    ("dependencies", KIND_NORMAL),
    ("dev-dependencies", KIND_DEV),
    ("dev_dependencies", KIND_DEV),
    ("build-dependencies", KIND_BUILD),
    ("build_dependencies", KIND_BUILD),
)

# Where a direct dependency comes from, as its declaration says.
SOURCE_REGISTRY = "registry"
SOURCE_PATH = "path"
SOURCE_GIT = "git"
SOURCE_WORKSPACE = "workspace"

# Where a locked package comes from, as its ``source`` string says. A lock entry
# without a source is the root package or a path dependency: Cargo writes no
# source and no checksum for either, so the lock cannot tell them apart.
LOCKED_REGISTRY = "registry"
LOCKED_GIT = "git"
LOCKED_LOCAL = "local"
_LOCKED_SOURCE_PREFIXES = (
    ("registry+", LOCKED_REGISTRY),
    ("sparse+", LOCKED_REGISTRY),
    ("git+", LOCKED_GIT),
)


class CargoWorldError(Exception):
    """A declaration file is missing, unreadable or of the wrong shape.

    Always raised, never degraded to an empty world: an observation that read
    nothing must not look like a world that declares nothing. ``file`` is the
    file name within the world root; ``reason`` says what is wrong with it.
    """

    def __init__(self, file: str, reason: str) -> None:
        super().__init__(f"[{file}] {reason}")
        self.file = file
        self.reason = reason


# --------------------------------------------------------------------------
# result types
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class CargoOrigin:
    """How the observed world came to be on disk, as the caller evidenced it.

    Carried through unchanged; this module classifies nothing. ``evidence`` is
    frozen on construction, so the state cannot change after it is returned.
    """

    kind: str
    evidence: Mapping[str, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not self.kind:
            raise ValueError(f"origin kind must be a non-empty string, got {self.kind!r}")
        if not isinstance(self.evidence, Mapping):
            raise ValueError(f"origin evidence must be a mapping, got {type(self.evidence).__name__}")
        object.__setattr__(self, "evidence", _freeze(self.evidence))


@dataclass(frozen=True)
class ToolchainDeclaration:
    """The ``[toolchain]`` table of ``rust-toolchain.toml``; ``None`` where absent."""

    channel: str | None
    profile: str | None
    components: tuple[str, ...]
    targets: tuple[str, ...]


@dataclass(frozen=True)
class DirectDependency:
    """One dependency declaration of ``Cargo.toml``.

    ``name`` is the package depended on; ``alias`` is the key it is declared
    under when that differs (``alias = { package = "name" }``), else ``None``.
    ``requirement`` is the version requirement verbatim, ``None`` when the
    declaration has none (a path, git or workspace dependency without
    ``version``). ``target`` is the ``[target.<spec>]`` key, ``None`` for
    dependencies that apply to every target. ``default_features`` is Cargo's
    meaning: ``True`` unless the declaration turns them off.
    """

    name: str
    alias: str | None
    requirement: str | None
    kind: str
    features: tuple[str, ...]
    default_features: bool
    optional: bool
    target: str | None
    source_kind: str
    source_location: str | None
    git_reference: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class LockedPackage:
    """One ``[[package]]`` of ``Cargo.lock``.

    The identity is the whole tuple ``(name, version, source, checksum)``. The
    same name in two versions or from two sources is two packages. ``source``
    and ``checksum`` are ``None`` for the root package and path dependencies,
    and ``source_kind`` is then ``"local"``; a git package has a source and no
    checksum.
    """

    name: str
    version: str
    source: str | None
    checksum: str | None
    source_kind: str

    @property
    def identity(self) -> tuple[str, str, str | None, str | None]:
        return (self.name, self.version, self.source, self.checksum)


@dataclass(frozen=True)
class CargoWorldState:
    """Everything the three declaration files say, and the digests they were read from."""

    root: str
    origin: CargoOrigin
    package_name: str
    toolchain_declared: ToolchainDeclaration
    toolchain_sha256: str
    manifest_sha256: str
    lock_sha256: str
    lock_version: int
    direct: tuple[DirectDependency, ...]
    locked: tuple[LockedPackage, ...]

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON-ready form; tuples become lists, mappings become dicts."""
        return _thaw(
            {
                "root": self.root,
                "origin": {"kind": self.origin.kind, "evidence": self.origin.evidence},
                "package_name": self.package_name,
                "toolchain": {
                    "declared": _fields(self.toolchain_declared),
                    "sha256": self.toolchain_sha256,
                },
                "manifest_sha256": self.manifest_sha256,
                "lock": {"sha256": self.lock_sha256, "version": self.lock_version},
                "direct": [_fields(d) for d in self.direct],
                "locked": [_fields(p) for p in self.locked],
            }
        )


@dataclass(frozen=True)
class LockSnapshot:
    """One read of ``Cargo.lock``: its packages, digest and original references.

    ``references[i]`` is the ``dependencies`` value of ``packages[i]`` verbatim
    and unvalidated (``None`` when the entry has none). It stays outside
    :class:`LockedPackage`, every field of which is serialized into the report.
    """

    sha256: str
    version: int
    packages: tuple[LockedPackage, ...]
    references: tuple[Any, ...]


# --------------------------------------------------------------------------
# observation
# --------------------------------------------------------------------------


def read_lock_snapshot(root: Path) -> LockSnapshot:
    """Read ``Cargo.lock`` once. Raises :class:`CargoWorldError` like :func:`observe`."""
    return _lock_snapshot(*_read_toml(Path(root), CARGO_LOCK))


def _lock_snapshot(lock: dict[str, Any], digest: str) -> LockSnapshot:
    version, packages = _locked_packages(lock)
    return LockSnapshot(digest, version, packages,
                        tuple(entry.get("dependencies") for entry in lock.get("package", [])))


def observe(root: Path, origin: CargoOrigin) -> CargoWorldState:
    """Read the world's three declaration files and return what they declare.

    Raises :class:`CargoWorldError` for the first file that is missing,
    unreadable or malformed, in the order manifest, lock, toolchain.
    """
    if not isinstance(origin, CargoOrigin):
        raise TypeError(f"origin must be a CargoOrigin, got {type(origin).__name__}")
    root = Path(root)

    manifest, manifest_sha = _read_toml(root, CARGO_MANIFEST)
    lock, lock_sha = _read_toml(root, CARGO_LOCK)
    toolchain, toolchain_sha = _read_toml(root, RUST_TOOLCHAIN)

    package_name = _package_name(manifest)
    direct = _direct_dependencies(manifest)
    snapshot = _lock_snapshot(lock, lock_sha)

    return CargoWorldState(
        root=str(root),
        origin=origin,
        package_name=package_name,
        toolchain_declared=_toolchain(toolchain),
        toolchain_sha256=toolchain_sha,
        manifest_sha256=manifest_sha,
        lock_sha256=snapshot.sha256,
        lock_version=snapshot.version,
        direct=direct,
        locked=snapshot.packages,
    )


def _read_toml(root: Path, name: str) -> tuple[dict[str, Any], str]:
    """One read of the file's bytes; the digest and the parse come from the same bytes."""
    path = root / name
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise CargoWorldError(name, f"file not found: {path}") from None
    except OSError as exc:
        raise CargoWorldError(name, f"file unreadable: {exc}") from None
    digest = hashlib.sha256(data).hexdigest()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CargoWorldError(name, f"not UTF-8: {exc}") from None
    try:
        return tomllib.loads(text), digest
    except tomllib.TOMLDecodeError as exc:
        raise CargoWorldError(name, f"invalid TOML: {exc}") from None


# --------------------------------------------------------------------------
# Cargo.toml
# --------------------------------------------------------------------------


def _package_name(manifest: dict[str, Any]) -> str:
    package = manifest.get("package")
    if not isinstance(package, dict):
        raise CargoWorldError(CARGO_MANIFEST, "no [package] table (a workspace-only manifest is not an observable project)")
    name = package.get("name")
    if not isinstance(name, str) or not name:
        raise CargoWorldError(CARGO_MANIFEST, "[package] name must be a non-empty string")
    return name


def _direct_dependencies(manifest: dict[str, Any]) -> tuple[DirectDependency, ...]:
    found: list[DirectDependency] = []
    found += _dependency_tables(manifest, None, "")
    targets = manifest.get("target", {})
    if not isinstance(targets, dict):
        raise CargoWorldError(CARGO_MANIFEST, "[target] must be a table")
    for spec, table in targets.items():
        if not isinstance(table, dict):
            raise CargoWorldError(CARGO_MANIFEST, f"[target.{spec}] must be a table")
        found += _dependency_tables(table, spec, f"target.{spec}.")
    return tuple(found)


def _dependency_tables(container: dict[str, Any], target: str | None, prefix: str) -> list[DirectDependency]:
    found: list[DirectDependency] = []
    for table_name, kind in _DEPENDENCY_TABLES:
        if table_name not in container:
            continue
        table = container[table_name]
        where = f"[{prefix}{table_name}]"
        if not isinstance(table, dict):
            raise CargoWorldError(CARGO_MANIFEST, f"{where} must be a table")
        for key, spec in table.items():
            found.append(_dependency(key, spec, kind, target, where))
    return found


def _dependency(key: str, spec: Any, kind: str, target: str | None, where: str) -> DirectDependency:
    at = f"{where} {key}"
    if isinstance(spec, str):
        return DirectDependency(
            name=key, alias=None, requirement=spec, kind=kind, features=(), default_features=True,
            optional=False, target=target, source_kind=SOURCE_REGISTRY, source_location=None, git_reference=(),
        )
    if not isinstance(spec, dict):
        raise CargoWorldError(CARGO_MANIFEST, f"{at}: must be a version string or a table")

    package = _optional_str(spec, "package", at)
    requirement = _optional_str(spec, "version", at)
    features = _str_list(spec, "features", at)
    default_features = _bool(spec, ("default-features", "default_features"), True, at)
    optional = _bool(spec, ("optional",), False, at)

    git = _optional_str(spec, "git", at)
    path = _optional_str(spec, "path", at)
    workspace = _bool(spec, ("workspace",), False, at)
    if sum((git is not None, path is not None, workspace)) > 1:
        raise CargoWorldError(CARGO_MANIFEST, f"{at}: more than one of git, path, workspace")
    reference = tuple((k, v) for k in ("branch", "tag", "rev") if (v := _optional_str(spec, k, at)) is not None)
    if reference and git is None:
        raise CargoWorldError(CARGO_MANIFEST, f"{at}: branch/tag/rev without git")

    if git is not None:
        source_kind, location = SOURCE_GIT, git
    elif path is not None:
        source_kind, location = SOURCE_PATH, path
    elif workspace:
        source_kind, location = SOURCE_WORKSPACE, None
    else:
        source_kind, location = SOURCE_REGISTRY, _optional_str(spec, "registry", at)
        if requirement is None:
            raise CargoWorldError(CARGO_MANIFEST, f"{at}: registry dependency without version")

    return DirectDependency(
        name=package if package is not None else key,
        alias=key if package is not None and package != key else None,
        requirement=requirement,
        kind=kind,
        features=features,
        default_features=default_features,
        optional=optional,
        target=target,
        source_kind=source_kind,
        source_location=location,
        git_reference=reference,
    )


# --------------------------------------------------------------------------
# Cargo.lock
# --------------------------------------------------------------------------


def _locked_packages(lock: dict[str, Any]) -> tuple[int, tuple[LockedPackage, ...]]:
    version = lock.get("version")
    if type(version) is not int:
        raise CargoWorldError(CARGO_LOCK, "top-level version must be an integer (pre-v3 locks are not read)")
    packages = lock.get("package", [])
    if not isinstance(packages, list):
        raise CargoWorldError(CARGO_LOCK, "package must be an array of tables")
    locked: list[LockedPackage] = []
    seen: set[tuple[str, str, str | None, str | None]] = set()
    for index, entry in enumerate(packages):
        at = f"package[{index}]"
        if not isinstance(entry, dict):
            raise CargoWorldError(CARGO_LOCK, f"{at}: must be a table")
        name = entry.get("name")
        pkg_version = entry.get("version")
        if not isinstance(name, str) or not name:
            raise CargoWorldError(CARGO_LOCK, f"{at}: name must be a non-empty string")
        if not isinstance(pkg_version, str) or not pkg_version:
            raise CargoWorldError(CARGO_LOCK, f"{at} {name}: version must be a non-empty string")
        source = _optional_str(entry, "source", f"{at} {name}", CARGO_LOCK)
        checksum = _optional_str(entry, "checksum", f"{at} {name}", CARGO_LOCK)
        if source is None:
            if checksum is not None:
                raise CargoWorldError(CARGO_LOCK, f"{at} {name}: checksum without source")
            source_kind = LOCKED_LOCAL
        else:
            kinds = [k for prefix, k in _LOCKED_SOURCE_PREFIXES if source.startswith(prefix)]
            if not kinds:
                raise CargoWorldError(CARGO_LOCK, f"{at} {name}: unknown source kind {source!r}")
            source_kind = kinds[0]
        package = LockedPackage(name, pkg_version, source, checksum, source_kind)
        if package.identity in seen:
            raise CargoWorldError(CARGO_LOCK, f"{at} {name} {pkg_version}: duplicate package entry")
        seen.add(package.identity)
        locked.append(package)
    return version, tuple(locked)


# --------------------------------------------------------------------------
# rust-toolchain.toml
# --------------------------------------------------------------------------


def _toolchain(data: dict[str, Any]) -> ToolchainDeclaration:
    table = data.get("toolchain")
    if not isinstance(table, dict):
        raise CargoWorldError(RUST_TOOLCHAIN, "no [toolchain] table")
    at = "[toolchain]"
    return ToolchainDeclaration(
        channel=_optional_str(table, "channel", at, RUST_TOOLCHAIN),
        profile=_optional_str(table, "profile", at, RUST_TOOLCHAIN),
        components=_str_list(table, "components", at, RUST_TOOLCHAIN),
        targets=_str_list(table, "targets", at, RUST_TOOLCHAIN),
    )


# --------------------------------------------------------------------------
# shape helpers
# --------------------------------------------------------------------------


def _optional_str(table: dict[str, Any], key: str, at: str, file: str = CARGO_MANIFEST) -> str | None:
    value = table.get(key)
    if value is not None and not isinstance(value, str):
        raise CargoWorldError(file, f"{at}: {key} must be a string")
    return value


def _str_list(table: dict[str, Any], key: str, at: str, file: str = CARGO_MANIFEST) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CargoWorldError(file, f"{at}: {key} must be an array of strings")
    return tuple(value)


def _bool(table: dict[str, Any], keys: tuple[str, ...], default: bool, at: str) -> bool:
    present = [k for k in keys if k in table]
    if len(present) > 1:
        raise CargoWorldError(CARGO_MANIFEST, f"{at}: both {present[0]} and {present[1]}")
    if not present:
        return default
    value = table[present[0]]
    if not isinstance(value, bool):
        raise CargoWorldError(CARGO_MANIFEST, f"{at}: {present[0]} must be true or false")
    return value


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw(v) for v in value]
    return value


def _fields(item: Any) -> dict[str, Any]:
    return {name: getattr(item, name) for name in item.__dataclass_fields__}
