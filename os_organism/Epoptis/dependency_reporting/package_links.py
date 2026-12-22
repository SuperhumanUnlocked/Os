"""Direct and transitive package links, rebuilt offline (BL-207 AP-1e, D3).

The regular report flattens each environment to a package set. This module
keeps what that projection drops: which package asks for which, under what
condition, and which file said so. :func:`collect_package_links` returns
``nodes``, ``links`` and ``gaps`` for the offline inventory; nothing here
reaches ``latest.json``.

**Four sources, never merged into one claim.** Every link names its ``layer``:

* ``projection`` -- uv's own ``uv tree`` answer for the environment's
  interpreter and groups. What uv pruned is not in it.
* ``lock`` -- the original references of ``uv.lock`` / ``Cargo.lock``: every
  *possible* edge, on every platform. A lock link is no installation.
* ``declaration`` -- a line a human wrote, joined to the lock entry it selects.
* ``installed`` -- metadata of an installation: the guest's captured
  ``Requires-Dist``, the global npm tree's ``package.json`` files.

**No resolver.** A reference is followed only when exactly one recorded package
answers it. None, or several, leaves the link without a target, with its
candidates and a gap; no version is ever preferred. Version requirements of
Cargo and npm are kept verbatim and not evaluated.

**Read-only and offline.** The one child is the guarded ``uv tree``
(``worlds.run_uv``) with its cwd and cache under ``scratch``, which must lie
outside every observed tree. A repository world is read below the observed root
only; the npm tree only below the one global ``node_modules`` its manifest row
binds, links resolved first. No registry, package script or import.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.markers import Marker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion

from .adapters import CARGO_WORLD_CLASS
from .cargo_world import (
    CARGO_LOCK,
    CARGO_MANIFEST,
    SOURCE_WORKSPACE,
    CargoWorldError,
    read_lock_snapshot,
)
from .probes import child_envelope, resolve_tokens
from .worlds import ORIGIN_UNKNOWN, UV_WORLD_CLASS, read_tree_payload, read_uv_lock

LAYER_PROJECTION = "projection"
LAYER_LOCK = "lock"
LAYER_DECLARATION = "declaration"
LAYER_INSTALLED = "installed"

# What is known about a link's condition.
UNCONDITIONAL = "unconditional"
CONDITIONAL = "conditional"  # stated and not evaluated, or it depends on something unrecorded
APPLIES = "applies"
EXCLUDED = "excluded"
NOT_RECORDED = "not-recorded"  # the source keeps no condition (Cargo.lock)

# Whether a link's reference leads to one recorded package.
UNIQUE = "unique"
MISSING = "missing"
AMBIGUOUS = "ambiguous"
REFUSED = "refused"
UNRESOLVED = (MISSING, AMBIGUOUS, REFUSED)

UV_LOCK_SCHEMAS = (1,)
UV_TREE_SCHEMAS = ("preview",)
CARGO_LOCK_SCHEMAS = (3, 4)
NPM_ACQUISITION = "npm-global"
#: The largest package.json read at all.
PACKAGE_JSON_CAP = 8 * 1024 * 1024

_CREDENTIAL = re.compile(r"(://)[^/@\s]*:[^/@\s]*@")
_LOCAL_SOURCES = ("virtual", "editable", "directory", "path")


@dataclass(frozen=True)
class Observations:
    """What the inventory already observed, as this collector's only input.

    ``subjects`` are its subjects by id. ``checkout_sources`` is the DevInfra
    checkout's :func:`read_uv_sources` answer from its owner capture; ``None``
    when that capture carries none.
    """

    rows: list[dict[str, Any]]
    roots: dict[str, str]
    subjects: dict[str, dict[str, Any]]
    checkout_sources: dict[str, Any] | None = None


def _clean(text: Any) -> str:
    """A location or requirement without embedded credentials."""
    return _CREDENTIAL.sub(r"\1***@", str(text))


@dataclass
class _Graph:
    """One environment's nodes, links and gaps; merged into the answer only when whole."""

    subject: str
    environment: str
    scope: str
    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    links: list[dict[str, Any]] = field(default_factory=list)
    gaps: list[dict[str, Any]] = field(default_factory=list)

    def gap(self, code: str, reason: str) -> None:
        entry = {"code": code, "reason": _clean(reason), "subject": self.subject, "scope": self.environment}
        if entry not in self.gaps:
            self.gaps.append(entry)

    def node(self, ecosystem: str, native: str, layer: str, **facts: Any) -> str:
        node_id = f"pkg:{ecosystem}:{self.scope}:{native}"
        known = self.nodes.setdefault(node_id, {"id": node_id, "ecosystem": ecosystem, "native_id": native,
                                                "subject": self.subject, "environment": self.environment,
                                                "layers": [], **facts})
        known["layers"] = sorted({*known["layers"], layer})
        return node_id

    def link(self, start: str, targets: list[str], kind: str, layer: str, source: str, evidence: dict[str, Any],
             reference: Any, *, condition: str | None = None, state: str | None = None,
             resolution: str | None = None, **attributes: Any) -> None:
        """One link. Without exactly one target it keeps its reference and candidates instead."""
        found = resolution or (UNIQUE if len(targets) == 1 else AMBIGUOUS if targets else MISSING)
        self.links.append({
            "from": start, "to": targets[0] if found == UNIQUE else None, "kind": kind, "layer": layer,
            "source": source, "reference": _clean(reference), "resolution": found,
            "candidates": [] if found == UNIQUE else sorted(targets), "condition": condition,
            "condition_state": state or (CONDITIONAL if condition else UNCONDITIONAL),
            "attributes": attributes, "evidence": evidence,
        })

    def root(self, target: str, source: str, evidence: dict[str, Any], layer: str) -> None:
        self.link(self.subject, [target], "package-root", layer, source, evidence, target)


# ==========================================================================
# uv worlds
# ==========================================================================


def read_uv_sources(world_root: Path, venv_python: str | None, origin: Mapping[str, Any] | None) -> dict[str, Any]:
    """The raw link sources of one uv world, as JSON-ready data.

    Taken here for the Product worlds, and by the DevInfra checkout's own owner
    capture, so one builder reads both. Artifact URLs and hashes are dropped.
    """
    document, digest, lock_error = read_uv_lock(world_root)
    keys = ("name", "version", "source", "dependencies", "optional-dependencies", "dev-dependencies")
    lock = None if document is None else {
        "version": document.get("version"),
        "package": [{k: entry[k] for k in keys if k in entry} for entry in document.get("package", [])],
    }
    tree: dict[str, Any] = {"document": None, "command": [], "error": None}
    kind = (origin or {}).get("kind", ORIGIN_UNKNOWN)
    if kind == ORIGIN_UNKNOWN:
        tree["error"] = f"no projection: the environment's origin is unknown ({(origin or {}).get('reason')})"
    elif venv_python is None:
        tree["error"] = "no projection: the world has no environment, so no interpreter selects one"
    else:
        answer = read_tree_payload(world_root, Path(venv_python), tuple((origin or {}).get("projection_flags") or ()))
        tree["command"], tree["error"] = answer.command, answer.error
        if answer.document is not None:
            resolution = answer.document["resolution"]
            tree["document"] = {
                "schema": answer.document.get("schema"), "roots": answer.document.get("roots"),
                "resolution": {key: {k: v for k, v in entry.items() if k not in ("wheels", "sdist")}
                               if isinstance(entry, dict) else entry for key, entry in resolution.items()}
                if isinstance(resolution, dict) else resolution,
            }
    try:
        declared = hashlib.sha256((world_root / "pyproject.toml").read_bytes()).hexdigest()
    except OSError:
        declared = None
    return {"lock": {"document": lock, "sha256": digest, "error": lock_error}, "tree": tree,
            "pyproject_sha256": declared}


def _uv_source(source: Any, world_root: str) -> tuple[str, str]:
    """``(kind, location)`` of a lock or tree source; local paths relative to the world."""
    if not isinstance(source, dict) or len(source) == 0:
        raise ValueError(f"package source {source!r} is not readable")
    kind = next(iter(source))
    value = source[kind]
    if isinstance(value, dict):
        value = value.get("url") or value.get("path")
    if not isinstance(value, str):
        raise ValueError(f"package source {source!r} states no location")
    if kind in _LOCAL_SOURCES:
        try:
            value = os.path.relpath(os.path.join(world_root, value), world_root)
        except ValueError:  # another drive: the absolute path is the only name it has
            pass
        value = value.replace("\\", "/")
    return kind, _clean(value)


def _uv_node(graph: _Graph, layer: str, entry: Mapping[str, Any], world_root: str, *, extra: str | None = None,
             group: str | None = None) -> str:
    name, version = canonicalize_name(entry["name"]), entry.get("version")
    kind, location = _uv_source(entry.get("source"), world_root)
    label = f"{name}[{extra}]" if extra else f"{name}:{group}" if group else name
    return graph.node("uv", f"{label}=={version}@{kind}+{location}", layer, name=name, version=version,
                      kind="extra" if extra else "group" if group else "project" if kind in _LOCAL_SOURCES
                      else "package", extra=extra, group=group, source={"kind": kind, "location": location})


def _uv_projection(graph: _Graph, tree: Mapping[str, Any], world_root: str) -> set[str] | None:
    """uv's projection by its own ids; returns the selected roots, ``None`` without a projection."""
    if tree["document"] is None:
        graph.gap("package-projection-unavailable", str(tree["error"]))
        return None
    schema = (tree["document"].get("schema") or {}).get("version")
    if schema not in UV_TREE_SCHEMAS:
        graph.gap("package-schema-unsupported", f"uv tree schema {schema!r} is not one of {list(UV_TREE_SCHEMAS)}")
        return None
    resolution = tree["document"]["resolution"]
    evidence = {"locator": "uv tree --frozen", "command": tree["command"],
                "sha256": hashlib.sha256(json.dumps(tree["document"], sort_keys=True).encode("utf-8")).hexdigest()}
    ids: dict[str, str] = {}
    for native, entry in resolution.items():
        kind = entry.get("kind", "package")
        if kind == "workspace":
            ids[native] = graph.node("uv", "workspace", LAYER_PROJECTION, name=None, version=None, kind="workspace",
                                     extra=None, group=None, source={"kind": "workspace", "location": "."})
            continue
        variant = kind if isinstance(kind, dict) and len(kind) == 1 and set(kind) <= {"extra", "group"} else None
        if variant is None and kind != "package":
            graph.gap("package-schema-unsupported", f"uv tree node {native} has the unknown kind {kind!r}")
            continue
        ids[native] = _uv_node(graph, LAYER_PROJECTION, entry, world_root, **(variant or {}))
    selected: set[str] = set()
    for root in tree["document"]["roots"]:
        if root["id"] in ids:
            selected.add(ids[root["id"]])
            graph.root(ids[root["id"]], "uv tree roots", evidence, LAYER_PROJECTION)
        else:
            graph.gap("package-endpoint-missing", f"uv tree root {root['id']} is not in its resolution")
    for native, start in ids.items():
        for reference in resolution[native].get("dependencies", []):
            target = ids.get(reference["id"])
            if target is None:
                graph.gap("package-endpoint-missing", f"uv tree: {native} references {reference['id']}, which its "
                                                      "resolution does not hold")
            marker = reference.get("marker")
            graph.link(start, [target] if target else [], "requires", LAYER_PROJECTION, "uv tree dependencies",
                       evidence, reference["id"], condition=marker, state=APPLIES if marker else None)
    return selected


def _uv_lock(graph: _Graph, lock: Mapping[str, Any], pyproject: Mapping[str, Any], world_root: str,
             declarations: Iterable[Mapping[str, Any]], selected: set[str] | None) -> None:
    """The lock's original references, and the declarations joined to them."""
    if lock["document"] is None:
        graph.gap("package-lock-unreadable", str(lock["error"]))
        return
    if lock["document"]["version"] not in UV_LOCK_SCHEMAS:
        graph.gap("package-schema-unsupported", f"uv.lock version {lock['document']['version']!r} is not one of "
                                                f"{list(UV_LOCK_SCHEMAS)}")
        return
    packages = lock["document"]["package"]
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in packages:
        by_name[canonicalize_name(entry["name"])].append(entry)
        _uv_node(graph, LAYER_LOCK, entry, world_root)

    def candidates(reference: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [entry for entry in by_name[canonicalize_name(reference["name"])]
                if all(key not in reference or entry.get(key) == reference[key] for key in ("version", "source"))]

    def nodes(found: list[dict[str, Any]], extra: str | None) -> tuple[list[str], str | None]:
        """The target nodes, and why an existing package still does not answer the extra."""
        if extra is None:
            return [_uv_node(graph, LAYER_LOCK, entry, world_root) for entry in found], None
        having = [e for e in found if extra in {canonicalize_name(x) for x in e.get("optional-dependencies", {})}]
        problem = f"the locked package has no extra {extra!r}" if found and not having else None
        return [_uv_node(graph, LAYER_LOCK, entry, world_root, extra=extra) for entry in having], problem

    def follow(start: str, reference: Mapping[str, Any], kind: str, layer: str, source: str,
               evidence: dict[str, Any], condition: str | None, **attributes: Any) -> None:
        found = candidates(reference)
        for extra in [canonicalize_name(e) for e in reference.get("extra", [])] or [None]:
            targets, problem = nodes(found, extra)
            if len(targets) != 1:
                graph.gap("package-endpoint-missing" if not targets else "package-endpoint-ambiguous",
                          f"{source}: {start} references {dict(reference)}: "
                          + (problem or f"{len(targets)} locked packages answer it"))
            graph.link(start, targets, kind, layer, source, evidence, json.dumps(dict(reference), sort_keys=True),
                       condition=condition, extra=extra, **attributes)

    projects = [e for e in packages if _uv_source(e.get("source"), world_root)[0] in _LOCAL_SOURCES
                and _uv_source(e.get("source"), world_root)[1] == "."]
    for index, entry in enumerate(packages):
        evidence = {"locator": f"uv.lock package[{index}] {entry['name']}", "sha256": lock["sha256"]}
        base = _uv_node(graph, LAYER_LOCK, entry, world_root)
        for reference in entry.get("dependencies", []):
            follow(base, reference, "requires", LAYER_LOCK, "uv.lock dependencies", evidence,
                   reference.get("marker"))
        for extra, references in entry.get("optional-dependencies", {}).items():
            start = _uv_node(graph, LAYER_LOCK, entry, world_root, extra=canonicalize_name(extra))
            graph.link(start, [base], "extra-of", LAYER_LOCK, "uv.lock optional-dependencies", evidence, extra)
            for reference in references:
                follow(start, reference, "requires", LAYER_LOCK, "uv.lock optional-dependencies", evidence,
                       reference.get("marker"))
        for group, references in entry.get("dev-dependencies", {}).items():
            start = _uv_node(graph, LAYER_LOCK, entry, world_root, group=canonicalize_name(group))
            for reference in references:
                follow(start, reference, "requires", LAYER_LOCK, "uv.lock dev-dependencies", evidence,
                       reference.get("marker"))

    if len(projects) != 1:
        graph.gap("package-endpoint-missing" if not projects else "package-endpoint-ambiguous",
                  f"uv.lock holds {len(projects)} packages for the world's own project")
        return
    project = projects[0]
    graph.root(_uv_node(graph, LAYER_LOCK, project, world_root), "uv.lock project entry",
               {"locator": "uv.lock", "sha256": lock["sha256"]}, LAYER_LOCK)
    groups = {canonicalize_name(name): held for name, held in project.get("dev-dependencies", {}).items()}
    for declaration in declarations:
        group = canonicalize_name(declaration["group"]) if declaration["group"] else None
        start = _uv_node(graph, LAYER_LOCK, project, world_root, group=group)
        references = groups.get(group, []) if group else project.get("dependencies", [])
        named = [r for r in references if canonicalize_name(r["name"]) == canonicalize_name(declaration["name"])]
        evidence = {"locator": f"pyproject.toml {declaration['section']}", "sha256": pyproject["sha256"]}
        facts = {"specifier": declaration["specifier"], "group": group, "declared_marker": declaration["marker"],
                 "declared_extras": declaration["extras"],
                 "selected": None if selected is None else start in selected}
        if not named:
            graph.gap("package-endpoint-missing", f"pyproject.toml {declaration['section']}: {declaration['raw']!r} "
                                                  "has no reference in the lock's project entry")
            graph.link(start, [], "declares", LAYER_DECLARATION, "pyproject.toml", evidence, declaration["raw"],
                       condition=declaration["marker"], **facts)
        # Several references are uv's own split of one declaration by marker; each is kept with its condition.
        for reference in named:
            follow(start, reference, "declares", LAYER_DECLARATION, "pyproject.toml joined to uv.lock", evidence,
                   reference.get("marker") or declaration["marker"], **facts)


def _uv_world(graph: _Graph, subject: Mapping[str, Any], sources: Mapping[str, Any], world_root: str) -> None:
    observed = (subject.get("lock") or {}).get("sha256")
    if sources["lock"]["sha256"] is not None and observed != sources["lock"]["sha256"]:
        graph.gap("package-evidence-moved", "uv.lock changed between the world observation and its link reading")
        return
    selected = _uv_projection(graph, sources["tree"], world_root)
    _uv_lock(graph, sources["lock"], {"sha256": sources["pyproject_sha256"]}, world_root,
             (subject.get("declaration") or {}).get("entries") or [], selected)


# ==========================================================================
# Cargo worlds
# ==========================================================================

_CARGO_REFERENCE = re.compile(r"(\S+)(?: ([^\s(]\S*))?(?: \((\S+)\))?")


def _cargo_world(graph: _Graph, subject: Mapping[str, Any], world_root: Path) -> None:
    declared, observed = subject.get("declaration"), subject.get("lock")
    if declared is None or observed is None:
        graph.gap("package-lock-unreadable", "the Cargo world could not be observed, so it has no links")
        return
    try:
        lock = read_lock_snapshot(world_root)
    except CargoWorldError as exc:
        graph.gap("package-lock-unreadable", str(exc))
        return
    if lock.sha256 != observed["sha256"]:
        graph.gap("package-evidence-moved", "Cargo.lock changed between the world observation and its link reading")
        return
    if lock.version not in CARGO_LOCK_SCHEMAS:
        graph.gap("package-schema-unsupported", f"Cargo.lock version {lock.version} is not one of "
                                                f"{list(CARGO_LOCK_SCHEMAS)}")
        return
    ids = [graph.node("cargo", f"{p.name}@{p.version}@{_clean(p.source or 'local')}", LAYER_LOCK, name=p.name,
                      version=p.version, kind="project" if p.source is None else "package",
                      source={"kind": p.source_kind, "location": None if p.source is None else _clean(p.source)},
                      checksum=p.checksum) for p in lock.packages]

    def answering(reference: str) -> list[int]:
        match = _CARGO_REFERENCE.fullmatch(reference)
        if match is None:
            raise ValueError(f"Cargo.lock reference {reference!r} is not readable")
        name, version, source = match.groups()
        # A git reference may omit the locked commit its package's source carries.
        return [i for i, p in enumerate(lock.packages) if p.name == name and version in (None, p.version)
                and (source is None or source in (p.source, (p.source or "").partition("#")[0]))]

    projects = [i for i, p in enumerate(lock.packages) if p.source is None and p.name == declared["package_name"]]
    direct: list[int] = []
    for index, references in enumerate(lock.references):
        package = lock.packages[index]
        evidence = {"locator": f"{CARGO_LOCK} package[{index}] {package.name} {package.version}",
                    "sha256": lock.sha256}
        for reference in references or []:
            found = answering(reference)
            if len(found) != 1:
                graph.gap("package-endpoint-missing" if not found else "package-endpoint-ambiguous",
                          f"{evidence['locator']}: {reference!r} is answered by {len(found)} locked packages")
            graph.link(ids[index], [ids[i] for i in found], "requires", LAYER_LOCK, "Cargo.lock dependencies",
                       evidence, reference, state=NOT_RECORDED)
            if index in projects and len(found) == 1:
                direct.append(found[0])
    if len(projects) != 1:
        graph.gap("package-endpoint-missing" if not projects else "package-endpoint-ambiguous",
                  f"Cargo.lock holds {len(projects)} local packages named {declared['package_name']!r}")
        return
    project = ids[projects[0]]
    graph.root(project, "Cargo.lock project entry", {"locator": CARGO_LOCK, "sha256": lock.sha256}, LAYER_LOCK)
    for dependency in declared["direct"]:
        wanted = {"registry": "registry", "git": "git", "path": "local"}.get(dependency["source_kind"])
        found = [i for i in dict.fromkeys(direct) if lock.packages[i].name == dependency["name"]
                 and (dependency["source_kind"] == SOURCE_WORKSPACE or lock.packages[i].source_kind == wanted)]
        table = "".join((f"target.{dependency['target']}." if dependency["target"] else "",
                         "" if dependency["kind"] == "normal" else f"{dependency['kind']}-", "dependencies"))
        locator = f"{CARGO_MANIFEST} [{table}] {dependency['alias'] or dependency['name']}"
        if len(found) != 1:
            graph.gap("package-endpoint-missing" if not found else "package-endpoint-ambiguous",
                      f"{locator}: {len(found)} packages the lock's project entry references answer it")
        graph.link(project, [ids[i] for i in found], "declares", LAYER_DECLARATION, "Cargo.toml joined to Cargo.lock",
                   {"locator": locator, "sha256": declared["manifest_sha256"]}, dependency["name"],
                   condition=dependency["target"], dependency_kind=dependency["kind"], alias=dependency["alias"],
                   requirement=dependency["requirement"], optional=dependency["optional"],
                   features=dependency["features"], default_features=dependency["default_features"])


# ==========================================================================
# WSL Python: the guest's captured Requires-Dist
# ==========================================================================

_ORACLE_INTERPRETER = "oracle:interpreter"
_ORACLE_DIST = "oracle:dist:"
_QUOTED = re.compile(r"\"([^\"]*)\"|'([^']*)'")


def evaluate_marker(marker: Marker, environment: Mapping[str, Any]) -> tuple[str, list[str], str | None]:
    """``(condition_state, activating extras, reason)`` of a marker in a captured environment.

    ``Marker.evaluate`` fills every value it is not given from the interpreter
    it runs under, here Windows. So the marker is evaluated only when the
    captured environment holds every variable it names. Which extras of an
    installed distribution were asked for is not recorded, so a link that needs
    one stays conditional and names it.
    """
    text = str(marker)
    names = set(re.findall(r"[a-z_]+", _QUOTED.sub(" ", text))) - {"and", "or", "not", "in"}
    missing = sorted(n for n in names - {"extra"} if not isinstance(environment.get(n), str))
    if missing:
        return CONDITIONAL, [], f"the captured environment holds no {', '.join(missing)}"
    given = {name: environment[name] for name in names - {"extra"}}
    try:
        if marker.evaluate({**given, "extra": ""}):
            return APPLIES, [], None
        literals = sorted({a or b for a, b in _QUOTED.findall(text)}) if "extra" in names else []
        extras = [literal for literal in literals if marker.evaluate({**given, "extra": literal})]
    except (ValueError, KeyError) as exc:  # packaging's marker and version errors are ValueErrors
        return CONDITIONAL, [], f"not evaluable: {type(exc).__name__}: {exc}"
    if extras:
        return CONDITIONAL, extras, "whether the extra was requested is not recorded"
    return EXCLUDED, [], None


def _satisfied(requirement: Requirement, version: Any) -> bool | None:
    if requirement.url is not None or not isinstance(version, str):
        return None
    try:
        return requirement.specifier.contains(version, prereleases=True)
    except InvalidVersion:
        return None


def _oracle(graph: _Graph, subjects: Mapping[str, dict[str, Any]]) -> None:
    identity = subjects[_ORACLE_INTERPRETER]["installation"].get("identity") or {}
    environment = identity.get("marker_environment")
    if not isinstance(environment, dict):
        graph.gap("package-evidence-malformed", "the guest capture holds no marker environment; every marker stays "
                                                "conditional")
        environment = {}
    held = {name.removeprefix(_ORACLE_DIST): s for name, s in subjects.items() if name.startswith(_ORACLE_DIST)}
    source = "importlib.metadata Requires-Dist (guest capture)"
    for name, subject in sorted(held.items()):
        start = _ORACLE_DIST + name
        evidence = {"locator": f"{name} {subject['installation']['version']} METADATA Requires-Dist",
                    "sha256": subject["evidence"]["payload_sha256"]}
        if subject["declaration"] is not None:
            graph.root(start, str(subject["declaration"]["source"]), evidence, LAYER_DECLARATION)
        for raw in subject["installation"]["requires_dist"] or []:
            try:
                requirement = Requirement(raw)
            except (InvalidRequirement, TypeError) as exc:
                graph.gap("package-requirement-unreadable", f"{start}: {raw!r}: {exc}")
                graph.link(start, [], "requires", LAYER_INSTALLED, source, evidence, raw, state=CONDITIONAL,
                           resolution=REFUSED)
                continue
            state, extras, reason = (UNCONDITIONAL, [], None) if requirement.marker is None \
                else evaluate_marker(requirement.marker, environment)
            target = canonicalize_name(requirement.name)
            present = target in held
            if not present and state in (UNCONDITIONAL, APPLIES):
                graph.gap("package-endpoint-missing", f"{start} requires {raw!r}, which the guest does not hold")
            graph.link(start, [_ORACLE_DIST + target] if present else [], "requires", LAYER_INSTALLED, source,
                       evidence, raw, condition=None if requirement.marker is None else str(requirement.marker),
                       state=state, specifier=str(requirement.specifier), requested_extras=sorted(requirement.extras),
                       activating_extras=extras, condition_reason=reason,
                       satisfied=_satisfied(requirement, held[target]["installation"]["version"]) if present
                       else None)


# ==========================================================================
# host npm: the global installation a manifest row binds
# ==========================================================================

_NPM_NAME = re.compile(r"(?:@[A-Za-z0-9~_-][A-Za-z0-9._~-]*/)?[A-Za-z0-9~_-][A-Za-z0-9._~-]*")
_NPM_ALIAS = re.compile(r"npm:((?:@[^/@]+/)?[^@]+)(?:@.*)?")


def _package_json(directory: Path, authorized: Path) -> tuple[dict[str, Any], str]:
    path = (directory / "package.json").resolve()
    if not path.is_relative_to(authorized):
        raise ValueError(f"{directory / 'package.json'} leads outside the authorized npm root")
    if path.stat().st_size > PACKAGE_JSON_CAP:
        raise ValueError(f"{path} exceeds {PACKAGE_JSON_CAP} bytes")
    raw = path.read_bytes()
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not isinstance(data.get("version"), str):
        raise ValueError(f"{path} names no package and version")
    return data, hashlib.sha256(raw).hexdigest()


def _npm_requirements(data: Mapping[str, Any]) -> Iterable[tuple[str, str, str, bool]]:
    """``(name, requirement, kind, optional)``; an optional entry overrides the plain one, as npm reads it."""
    optional = data.get("optionalDependencies") or {}
    peers = data.get("peerDependencies") or {}
    meta = data.get("peerDependenciesMeta") or {}
    for name, wanted in (data.get("dependencies") or {}).items():
        if name not in optional:
            yield name, wanted, "requires", False
    for name, wanted in optional.items():
        yield name, wanted, "requires", True
    for name, wanted in peers.items():
        yield name, wanted, "requires-peer", (meta.get(name) or {}).get("optional") is True


def _npm_lookup(start: Path, name: str, authorized: Path) -> tuple[Path | None, str | None]:
    """Node's upward ``node_modules`` search, ended at the authorized root. Returns ``(directory, escape)``."""
    for above in (start, *start.parents):
        candidate = (above if above == authorized else above / "node_modules") / name
        if os.path.lexists(candidate):
            resolved = candidate.resolve()
            if not resolved.is_relative_to(authorized):
                return None, f"{candidate} leads to {resolved}, outside the authorized npm root {authorized}"
            if resolved.is_dir():
                return resolved, None
        if above == authorized:
            break
    return None, None


def _npm(graph: _Graph, row: Mapping[str, Any], subject: Mapping[str, Any], roots: dict[str, str]) -> None:
    package = str(row["latest_source"]).removeprefix("npm:")
    prefix = resolve_tokens(row.get("install_location"), roots)
    if not prefix or "%" in prefix or not Path(prefix).is_absolute():
        graph.gap("npm-root-unauthorized", f"the row binds no global npm directory on this run ({prefix}); no npm "
                                           "tree is read")
        return
    modules = Path(prefix) / "node_modules"
    if not modules.is_dir():
        graph.gap("npm-root-missing", f"no node_modules under the bound global npm directory {prefix}")
        return
    authorized = modules.resolve()
    first, escape = _npm_lookup(authorized, package, authorized)
    if first is None:
        graph.gap("npm-path-escape" if escape else "package-endpoint-missing",
                  escape or f"{package} is not installed under {authorized}")
        return

    ids: dict[Path, str] = {}
    queue: deque[tuple[Path, dict[str, Any], str]] = deque()

    def visit(directory: Path) -> tuple[str | None, str | None]:
        """The node of an installed package, queued once: a cycle ends at its known node."""
        if directory not in ids:
            try:
                data, digest = _package_json(directory, authorized)
            except (OSError, ValueError) as exc:
                return None, f"{directory}: package.json unreadable: {type(exc).__name__}: {exc}"
            native = "node_modules/" + directory.relative_to(authorized).as_posix()
            ids[directory] = graph.node("npm", native, LAYER_INSTALLED, name=data["name"], version=data["version"],
                                        kind="package", source={"kind": "installed", "location": native},
                                        package_json_sha256=digest)
            queue.append((directory, data, digest))
        return ids[directory], None

    root, problem = visit(first)
    if root is None:
        graph.gap("package-evidence-malformed", str(problem))
        return
    listed = subject["installation"]["version"]
    if (queue[0][1]["name"], queue[0][1]["version"]) != (package, listed):
        graph.gap("npm-root-contradicted", f"{first} holds {queue[0][1]['name']} {queue[0][1]['version']}, npm lists "
                                           f"{package} {listed}: the bound directory is not the installation npm reads")
        graph.nodes.clear()
        return
    graph.root(root, "npm global installation", {"locator": f"{graph.nodes[root]['native_id']}/package.json",
                                                 "sha256": queue[0][2]}, LAYER_INSTALLED)
    while queue:
        directory, data, digest = queue.popleft()
        start = ids[directory]
        evidence = {"locator": f"{graph.nodes[start]['native_id']}/package.json", "sha256": digest}
        bundled = data.get("bundleDependencies", data.get("bundledDependencies")) or []
        for name, wanted, kind, optional in _npm_requirements(data):
            alias = _NPM_ALIAS.fullmatch(wanted)
            expected = alias.group(1) if alias else name
            target: str | None = None
            resolution: str | None = None
            if _NPM_NAME.fullmatch(name) is None:
                resolution, problem = REFUSED, f"{name!r} is no package name"
                graph.gap("npm-path-escape", f"{start}: {problem}")
            else:
                found, escape = _npm_lookup(directory, name, authorized)
                target, problem = (None, escape) if found is None else visit(found)
                if escape:
                    resolution = REFUSED
                    graph.gap("npm-path-escape", f"{start} -> {name}: {escape}")
                elif problem:
                    resolution = REFUSED
                    graph.gap("package-evidence-malformed", f"{start} -> {name}: {problem}")
                elif target is None and not optional:
                    graph.gap("package-endpoint-missing", f"{start} requires {name}@{wanted}, which no node_modules "
                                                          "directory on its path holds")
                elif target is not None and graph.nodes[target]["name"] != expected:
                    resolution = AMBIGUOUS
                    problem = f"the directory {name} holds {graph.nodes[target]['name']}, not {expected}"
                    graph.gap("package-endpoint-ambiguous", f"{start} -> {name}: {problem}")
            graph.link(start, [target] if target else [], kind, LAYER_INSTALLED, "package.json", evidence,
                       f"{name}@{wanted}", condition="optional" if optional else None, resolution=resolution,
                       requirement=_clean(wanted), alias=name if alias else None,
                       bundled=bundled is True or name in (bundled or []), optional=optional, reason=problem)


# ==========================================================================
# the collector
# ==========================================================================


def _scratch_problem(scratch: Path, observed: Iterable[Path]) -> str | None:
    target = scratch.resolve()
    for root in observed:
        if target.is_relative_to(root.resolve()):
            return f"the scratch directory {target} lies inside the observed tree {root}"
    return None


def collect_package_links(scope: Mapping[str, Any], observations: Observations, scratch: Path) -> dict[str, Any]:
    """Every environment's package graph, each built from its own evidence.

    Node ids carry the environment, its revision and the ecosystem, so equal
    packages of two environments stay two nodes. A malformed source discards
    that environment's graph and leaves a gap; its peers are unaffected.
    Identical inputs give an identical answer.
    """
    subjects = observations.subjects
    repository = Path(scope["repository"]["root"])
    revision = scope["repository"]["revision"]
    npm_rows = [r for r in observations.rows if r["acquisition_kind"] == NPM_ACQUISITION
                and str(r["latest_source"]).startswith("npm:")]
    bound = [resolve_tokens(r.get("install_location"), observations.roots) for r in npm_rows]
    refused = _scratch_problem(scratch, [repository, *(Path(b) for b in bound if b and "%" not in b)])
    graphs: list[_Graph] = []

    def build(subject_id: str, environment: str, scope_id: str, step: Callable[[_Graph], None]) -> None:
        graph = _Graph(subject_id, environment, scope_id)
        try:
            step(graph)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError) as exc:
            graph = _Graph(subject_id, environment, scope_id)
            graph.gap("package-evidence-malformed", f"link evidence unreadable: {type(exc).__name__}: {exc}")
        graphs.append(graph)

    def uv_step(subject: dict[str, Any], root: Path) -> Callable[[_Graph], None]:
        def step(graph: _Graph) -> None:
            installation = subject["installation"]
            with child_envelope(scratch):
                sources = read_uv_sources(root, installation["venv_python"], installation["origin"])
            _uv_world(graph, subject, sources, str(root))
        return step

    for subject_id, subject in subjects.items():
        if subject["kind"] not in (UV_WORLD_CLASS, CARGO_WORLD_CLASS) or not subject_id.startswith("world:"):
            continue
        if subject["applicability"] == "absent-in-observed-root":
            continue
        environment = subject["environment"] or "repository"
        world = subject_id.removeprefix("world:")
        if subject["applicability"] == "unbound":
            build(subject_id, environment, world, lambda graph: graph.gap(
                "package-layout-missing", "the world's root is not bound on this run, so its links are unread"))
            continue
        root = Path(subject["consumer"]["world_root"])
        if not root.resolve().is_relative_to(repository.resolve()):
            build(subject_id, environment, world, lambda graph, at=root: graph.gap(
                "package-world-escape", f"{at} leads outside the observed root {repository}"))
        elif subject["kind"] == CARGO_WORLD_CLASS:
            build(subject_id, environment, f"{world}@{revision}",
                  lambda graph, s=subject, at=root: _cargo_world(graph, s, at))
        elif refused is not None:
            build(subject_id, environment, world, lambda graph: graph.gap("package-scratch-refused", str(refused)))
        else:
            build(subject_id, environment, f"{world}@{revision}", uv_step(subject, root))

    checkout = subjects.get("devinfra-checkout:world")
    if checkout is not None and checkout.get("consumer"):
        sources = observations.checkout_sources

        def checkout_step(graph: _Graph) -> None:
            if sources is None:
                graph.gap("package-evidence-absent", "the checkout capture carries no link sources; capture it again")
            else:
                _uv_world(graph, checkout, sources, checkout["consumer"]["root"])
        build("devinfra-checkout:world", checkout["environment"], checkout["environment"], checkout_step)

    oracle = subjects.get(_ORACLE_INTERPRETER)
    if oracle is not None and oracle["installation"]["status"] == "present":
        build(_ORACLE_INTERPRETER, oracle["environment"], oracle["environment"],
              lambda graph: _oracle(graph, subjects))

    for row in npm_rows:
        subject = subjects[f"row:{row['id']}"]
        if subject["installation"]["status"] == "present" or subject["applicability"] == "unbound":
            build(f"row:{row['id']}", "host", f"host-npm-global:{row['id']}",
                  lambda graph, r=row, s=subject: _npm(graph, r, s, observations.roots))

    def order(link: dict[str, Any]) -> str:
        return json.dumps([link[k] for k in ("from", "layer", "kind", "to", "reference", "condition")]
                          + [link["evidence"]["locator"], link["attributes"]], sort_keys=True)

    return {
        "nodes": sorted((n for g in graphs for n in g.nodes.values()), key=lambda n: n["id"]),
        "links": sorted((link for g in graphs for link in g.links), key=order),
        "gaps": [gap for g in graphs for gap in g.gaps],
    }
