"""Lane reference: the validated, in-memory provisioning input of a dev lane.

Nothing is returned on a refusal. Why it lives in ``persistence``: it is technical orchestration over MK and EC
sources. MK and EC keep every rule; this module only
calls their public validators, and EC never imports MK through it.

Read-only by contract: it opens no store, writes no file and reads no
environment variable of its own (``OS_ORGANISM_INSTANCE_DIR`` reaches it only
through ``config.loader.instance_dir_override``, via ``resolve_topology_path``).
Only ``lane_provision``, ``lane_reset``, ``reference_intake`` and Epoptis
``database_reporting`` import it, so ``import os_organism.persistence`` never pulls MK
or EC in through this file. ``authz_role_columns`` re-exports MK's C2
expectation for that reader, which imports persistence but not MK. The
baseline and authz loaders are public for ``reference_intake``, which points
them at another release tree, and so are the per-entry topology and placement
rules (``compose_topology_client``, ``check_placement_entry``,
``compose_registry_row``, ``check_row_generatable``) and the two file readers,
which the lane composition runs for every entry and ``reference_intake`` for
the introduced ones only.
"""
from __future__ import annotations

import dataclasses
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from pydantic import ValidationError

from os_organism.config.errors import ConfigSourceError
from os_organism.EC.registry.generator.core import check_generatable
from os_organism.EC.registry.launch_schema import (
    CONTAINER_NAME_COLLISION,
    container_name_collisions,
)
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.tooling import InstanceWriteModel
from os_organism.MK.governance.authz_manifest import ManifestError
from os_organism.MK.governance.authz_manifest import (
    load_manifest as load_authz_manifest,
)
from os_organism.MK.governance.authz_manifest import role_columns as authz_role_columns
from os_organism.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    LifecycleStatus,
    check_atomic_create_invariant,
    is_valid_binding_value,
)
from os_organism.MK.governance.topology_local import (
    ClientTopology,
    TopologyBinding,
    TopologyClient,
    resolve_topology_path,
)
from os_organism.MK.governance.topology_plan import TopologyPlan, build_topology_plan
from os_organism.persistence.classification import (
    DbClassificationManifest,
    ManifestParseError,
)
from os_organism.persistence.classification import load_manifest as load_classification
from os_organism.persistence.db_registry import DbSpec, expected_version
from os_organism.persistence.runner import MigrationError
from os_organism.persistence.state_root import (
    ReleaseManifestError,
    dev_checkout_refusal,
    is_production_root,
    productive_marker,
    release_manifest_path,
    tree_layout,
)

TOPOLOGY_FILE = "client_topology.local.json"
PLACEMENT_FILE = "registry_placement.local.json"

_PUBLIC = "seedable-public"
_LOCAL = "seedable-local"

# Slim-topology keys the machine owns, and the roster keys it may only echo.
_MACHINE_CLIENT_KEYS = frozenset({"client_id", "workspace_root", "bindings"})
_ROSTER_ECHO_KEYS = ("client_kind", "display_name", "description", "visible_in_ui")
_BINDING_KEYS = frozenset({"binding_kind", "binding_value", "status"})
_TOPOLOGY_ROOT_KEYS = frozenset({"version", "clients"})
_PLACEMENT_ROOT_KEYS = frozenset({"version", "profiles"})


class LaneRefusal(StrEnum):
    """Why a lane reference was refused. One code per refusal class."""

    SOURCE_NOT_READY = "SOURCE_NOT_READY"
    LANE_ROOT_MISMATCH = "LANE_ROOT_MISMATCH"
    TOPOLOGY_TARGET_OUTSIDE_LANE = "TOPOLOGY_TARGET_OUTSIDE_LANE"
    MACHINE_CONFIG_NOT_ABSOLUTE = "MACHINE_CONFIG_NOT_ABSOLUTE"
    MACHINE_CONFIG_MISSING = "MACHINE_CONFIG_MISSING"
    MACHINE_CONFIG_INSIDE_LANE = "MACHINE_CONFIG_INSIDE_LANE"
    MACHINE_CONFIG_IN_GIT_WORKTREE = "MACHINE_CONFIG_IN_GIT_WORKTREE"
    MACHINE_CONFIG_PRODUCTION_ROOT = "MACHINE_CONFIG_PRODUCTION_ROOT"
    MACHINE_CONFIG_STATE_ROOT = "MACHINE_CONFIG_STATE_ROOT"
    MACHINE_INPUT_MALFORMED = "MACHINE_INPUT_MALFORMED"
    TOPOLOGY_CLIENT_SET_MISMATCH = "TOPOLOGY_CLIENT_SET_MISMATCH"
    TOPOLOGY_INVALID_BINDING = "TOPOLOGY_INVALID_BINDING"
    TOPOLOGY_UNKNOWN_KEY = "TOPOLOGY_UNKNOWN_KEY"
    TOPOLOGY_ROSTER_CONFLICT = "TOPOLOGY_ROSTER_CONFLICT"
    PLACEMENT_UNKNOWN_PROFILE = "PLACEMENT_UNKNOWN_PROFILE"
    PLACEMENT_MISSING_PROFILE = "PLACEMENT_MISSING_PROFILE"
    PLACEMENT_UNKNOWN_KEY = "PLACEMENT_UNKNOWN_KEY"
    PLACEMENT_MISSING_KEY = "PLACEMENT_MISSING_KEY"
    AUTHZ_CONFLICT = "AUTHZ_CONFLICT"
    AUTHZ_FLAG_WITHOUT_ROLE = "AUTHZ_FLAG_WITHOUT_ROLE"
    AUTHZ_REQUIRED_CLIENT_MISSING = "AUTHZ_REQUIRED_CLIENT_MISSING"
    PROFILE_CLIENT_NOT_ACTIVE = "PROFILE_CLIENT_NOT_ACTIVE"
    REGISTRY_ROW_INVALID = "REGISTRY_ROW_INVALID"
    CONTAINER_NAME_COLLISION = CONTAINER_NAME_COLLISION
    NOT_GENERATABLE = "NOT_GENERATABLE"


class LaneReferenceRefused(Exception):
    """A refusal: ``code`` names the class, ``subject`` the offending id or field."""

    def __init__(self, code: LaneRefusal, subject: str, detail: str) -> None:
        super().__init__(f"{code.value}: {subject}: {detail}")
        self.code = code
        self.subject = subject
        self.detail = detail


@dataclass(frozen=True)
class LaneReference:
    """The validated composition. Every container is immutable."""

    governance_schema_version: int
    registry_schema_version: int
    client_ids: tuple[str, ...]
    profile_ids: tuple[str, ...]
    topology: ClientTopology
    topology_plan: TopologyPlan
    registry_rows: tuple[RuntimeInstance, ...]
    authz_manifest: Mapping[str, Any]
    topology_target: Path


@dataclass(frozen=True)
class ReferenceSource:
    """Where one role's tracked reference artifact lives in a release tree."""

    db_role: str
    schema_owner: str
    table: str
    key: str
    package: tuple[str, ...]

    def relative_dir(self, package: str) -> PurePosixPath:
        """The owner directory inside a tree whose code lives in ``package``."""
        return PurePosixPath(package, *self.package)

    def dir(self, repo_root: Path) -> Path:
        """The owner directory in the tree at ``repo_root``, through that tree's
        own layout (``state_root.tree_layout``), never the reading code's: a
        candidate reads an outgoing release of the other layout (BL-205
        WO-2-E). An invalid manifest refuses ``SOURCE_NOT_READY``."""
        repo_root = Path(repo_root)
        try:
            package = tree_layout(repo_root).package
        except ReleaseManifestError as error:
            raise _refuse(LaneRefusal.SOURCE_NOT_READY, error.path, error.detail) from error
        return repo_root.joinpath(*self.relative_dir(package).parts)

    def relative_baseline(self, package: str) -> PurePosixPath:
        """The baseline's path inside a tree whose code lives in ``package``."""
        return self.relative_dir(package) / "seeds" / f"{self.db_role}_baseline.json"

    def baseline_path(self, repo_root: Path) -> Path:
        return self.dir(repo_root) / "seeds" / f"{self.db_role}_baseline.json"


GOVERNANCE_SOURCE = ReferenceSource(
    "governance", "MK", "clients", "client_id", ("MK", "governance")
)
REGISTRY_SOURCE = ReferenceSource(
    "registry", "EC", "runtime_instances", "runtime_profile_id", ("EC", "registry")
)


@dataclass(frozen=True)
class ReferenceBaseline:
    """A baseline validated against its own tree's migrations and manifest.

    ``column_classes`` is the full class map of the ID table (every classified
    column, not only public and local); ``classification`` the tree's parsed
    manifest, for a projection under that tree's contract.
    """

    schema_version: int
    rows: tuple[dict[str, Any], ...]
    columns_by_class: Mapping[str, tuple[str, ...]]
    column_classes: Mapping[str, str]
    classification: DbClassificationManifest


def _refuse(code: LaneRefusal, subject: object, detail: str) -> LaneReferenceRefused:
    return LaneReferenceRefused(code, str(subject), detail)


def _code_root() -> Path:
    return release_manifest_path().parent




def _check_lane_roots(repo_root: Path, lane_root: Path) -> Path:
    code_root = _code_root()
    for name, value in (("repo_root", repo_root), ("lane_root", lane_root)):
        if not Path(value).is_absolute():
            raise _refuse(LaneRefusal.LANE_ROOT_MISMATCH, name, f"not absolute: {value}")
        if Path(value).resolve() != code_root:
            raise _refuse(
                LaneRefusal.LANE_ROOT_MISMATCH, name,
                f"{value} is not the executing code root {code_root}",
            )
    return code_root


def _check_topology_target(lane: Path) -> Path:
    try:
        target = resolve_topology_path()
    except ConfigSourceError as error:
        raise _refuse(
            LaneRefusal.TOPOLOGY_TARGET_OUTSIDE_LANE, "OS_ORGANISM_INSTANCE_DIR", str(error)
        ) from error
    if not target.resolve().is_relative_to(lane):
        raise _refuse(
            LaneRefusal.TOPOLOGY_TARGET_OUTSIDE_LANE, target,
            f"MK topology path lies outside the lane {lane}",
        )
    return target


def _check_machine_config_root(machine_config_root: Path, lane: Path) -> Path:
    given = Path(machine_config_root)
    if not given.is_absolute():
        raise _refuse(LaneRefusal.MACHINE_CONFIG_NOT_ABSOLUTE, given, "must be absolute")
    if not given.is_dir():
        raise _refuse(LaneRefusal.MACHINE_CONFIG_MISSING, given, "no such directory")
    root = given.resolve()
    if root.is_relative_to(lane):
        raise _refuse(
            LaneRefusal.MACHINE_CONFIG_INSIDE_LANE, root, f"lies inside the lane {lane}"
        )
    # None means: a .git at or above it and no release.json -- a checkout.
    if dev_checkout_refusal(root=root) is None:
        raise _refuse(
            LaneRefusal.MACHINE_CONFIG_IN_GIT_WORKTREE, root, "lies inside a Git worktree"
        )
    for candidate in (root, *root.parents):
        if is_production_root(root=candidate):
            raise _refuse(
                LaneRefusal.MACHINE_CONFIG_PRODUCTION_ROOT, candidate,
                "machine input inside a production root",
            )
    # productive_marker walks ancestors only: probe a child so the root's own
    # marker counts too.
    marker = productive_marker(root / "lane-reference-probe")
    if marker is not None:
        raise _refuse(
            LaneRefusal.MACHINE_CONFIG_STATE_ROOT, marker.path,
            "machine input inside a marked productive state root",
        )
    return root




def _read_json(path: Path, code: LaneRefusal) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise _refuse(code, path, f"unreadable or not JSON: {error}") from error


def load_reference_baseline(repo_root: Path, source: ReferenceSource) -> ReferenceBaseline:
    """Read and validate ``source``'s baseline of the tree at ``repo_root``.

    File reads only: the tree's migrations are listed, its classification
    manifest and baseline parsed; no code of that tree is imported or run.
    Refuses ``SOURCE_NOT_READY`` on any unreadable or invalid input.
    """
    not_ready = LaneRefusal.SOURCE_NOT_READY
    owner_dir = source.dir(repo_root)
    path = source.baseline_path(repo_root)
    spec = DbSpec(
        name=source.db_role,
        db_path=Path(os.devnull),  # never opened: only migrations_dir is listed
        migrations_dir=owner_dir / "migrations",
        seeds_dir=None,
        db_role=source.db_role,
        schema_owner=source.schema_owner,
    )
    try:
        expected = expected_version(spec)
    except MigrationError as error:
        raise _refuse(not_ready, spec.migrations_dir, str(error)) from error
    try:
        manifest = load_classification(owner_dir / "classification_manifest.yaml")
    except (ManifestParseError, OSError) as error:
        raise _refuse(not_ready, owner_dir / "classification_manifest.yaml", str(error)) from error

    data = _read_json(path, not_ready)
    if not isinstance(data, dict):
        raise _refuse(not_ready, path, "baseline is not a JSON object")
    if (data.get("db_role"), data.get("schema_owner")) != (source.db_role, source.schema_owner):
        raise _refuse(
            not_ready, path,
            f"not a {source.db_role}/{source.schema_owner} baseline "
            f"(db_role={data.get('db_role')!r}, schema_owner={data.get('schema_owner')!r})",
        )
    version = data.get("schema_version")
    if version != expected or type(version) is not int:
        raise _refuse(
            not_ready, f"{path}:schema_version",
            f"baseline {version!r}, code expects {expected}",
        )

    by_table = {t.table: t for t in manifest.tables}
    tables = data.get("tables")
    if not isinstance(tables, dict) or source.table not in tables:
        raise _refuse(not_ready, path, f"missing table {source.table!r}")
    for name, table in tables.items():
        classified = by_table.get(name)
        if classified is None:
            raise _refuse(not_ready, f"{path}:{name}", "table not in the classification manifest")
        public = {c.column for c in classified.columns if c.column_class == _PUBLIC}
        columns = table.get("columns") if isinstance(table, dict) else None
        rows = table.get("rows") if isinstance(table, dict) else None
        if not isinstance(columns, list) or not isinstance(rows, list):
            raise _refuse(not_ready, f"{path}:{name}", "table needs 'columns' and 'rows' lists")
        unknown = sorted(set(columns) - public)
        missing = sorted(public - set(columns))
        if unknown or missing or len(columns) != len(set(columns)):
            raise _refuse(
                not_ready, f"{path}:{name}",
                f"columns differ from the seedable-public set: unknown={unknown}, "
                f"missing={missing}",
            )
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or set(row) != set(columns):
                raise _refuse(
                    not_ready, f"{path}:{name}.rows[{index}]",
                    "row keys differ from the declared columns",
                )

    rows = tuple(tables[source.table]["rows"])
    keys = [row[source.key] for row in rows]
    if len(keys) != len(set(keys)):
        raise _refuse(not_ready, f"{path}:{source.table}", f"repeated {source.key}")
    classified = by_table[source.table]
    columns_by_class = MappingProxyType({
        cls: tuple(c.column for c in classified.columns if c.column_class == cls)
        for cls in (_PUBLIC, _LOCAL)
    })
    column_classes = MappingProxyType({c.column: c.column_class for c in classified.columns})
    return ReferenceBaseline(version, rows, columns_by_class, column_classes, manifest)


def authz_manifest_path(repo_root: Path) -> Path:
    return GOVERNANCE_SOURCE.dir(repo_root) / "authz_manifest.json"


def load_reference_manifest(repo_root: Path) -> dict:
    """The tree's authz manifest, shape-checked by MK; ``SOURCE_NOT_READY`` if not."""
    path = authz_manifest_path(repo_root)
    try:
        return load_authz_manifest(path)
    except ManifestError as error:
        raise _refuse(LaneRefusal.SOURCE_NOT_READY, path, str(error)) from error




def _read_machine_file(root: Path, name: str, root_keys: frozenset[str],
                       unknown_code: LaneRefusal) -> dict:
    path = root / name
    if not path.is_file():
        raise _refuse(LaneRefusal.MACHINE_CONFIG_MISSING, path, "no such file")
    data = _read_json(path, LaneRefusal.MACHINE_INPUT_MALFORMED)
    if not isinstance(data, dict):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, path, "not a JSON object")
    extra = sorted(set(data) - root_keys)
    if extra:
        raise _refuse(unknown_code, f"{name}:{extra[0]}", "unknown key")
    version = data.get("version")
    if type(version) is not int:
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, f"{name}:version", "must be an integer")
    return data


def read_topology_file(root: Path) -> dict:
    """``<root>/client_topology.local.json``: an object of ``version`` (int) and
    ``clients`` only. ``MACHINE_CONFIG_MISSING``, ``MACHINE_INPUT_MALFORMED`` or
    ``TOPOLOGY_UNKNOWN_KEY`` otherwise; the entries are not judged here."""
    return _read_machine_file(
        root, TOPOLOGY_FILE, _TOPOLOGY_ROOT_KEYS, LaneRefusal.TOPOLOGY_UNKNOWN_KEY
    )


def read_placement_file(root: Path) -> dict:
    """``<root>/registry_placement.local.json``: an object of ``version`` (int)
    and ``profiles`` only, refused like ``read_topology_file``
    (``PLACEMENT_UNKNOWN_KEY`` for an unknown root key)."""
    return _read_machine_file(
        root, PLACEMENT_FILE, _PLACEMENT_ROOT_KEYS, LaneRefusal.PLACEMENT_UNKNOWN_KEY
    )


def _roster_value(row: Mapping[str, Any], key: str) -> Any:
    return bool(row[key]) if key == "visible_in_ui" else row[key]


def _compose_bindings(client_id: str, kind: ClientKind, raw: Any
                      ) -> tuple[tuple[TopologyBinding, ...], tuple[BindingSpec, ...]]:
    where = f"{TOPOLOGY_FILE}:{client_id}.bindings"
    if not isinstance(raw, list):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, where, "must be a list")
    bindings: list[TopologyBinding] = []
    specs: list[BindingSpec] = []
    for index, entry in enumerate(raw):
        at = f"{where}[{index}]"
        if not isinstance(entry, dict):
            raise _refuse(LaneRefusal.TOPOLOGY_INVALID_BINDING, at, "must be an object")
        extra = sorted(set(entry) - _BINDING_KEYS)
        if extra:
            raise _refuse(LaneRefusal.TOPOLOGY_UNKNOWN_KEY, f"{at}.{extra[0]}", "unknown key")
        values = {key: entry.get(key) for key in sorted(_BINDING_KEYS)}
        bad = [k for k, v in values.items() if not isinstance(v, str) or not v]
        if bad:
            raise _refuse(LaneRefusal.TOPOLOGY_INVALID_BINDING, f"{at}.{bad[0]}",
                          "must be a non-empty string")
        try:
            binding_kind = BindingKind(values["binding_kind"])
            status = LifecycleStatus(values["status"])
        except ValueError as error:
            raise _refuse(LaneRefusal.TOPOLOGY_INVALID_BINDING, at, str(error)) from error
        if not is_valid_binding_value(binding_kind, values["binding_value"]):
            raise _refuse(
                LaneRefusal.TOPOLOGY_INVALID_BINDING, f"{at}.binding_value",
                f"{values['binding_value']!r} is not a valid {binding_kind.value}",
            )
        bindings.append(TopologyBinding(
            values["binding_kind"], values["binding_value"], values["status"]
        ))
        specs.append(BindingSpec(binding_kind, values["binding_value"], status))
    failure = check_atomic_create_invariant(client_id, kind, specs)
    if failure is not None:
        raise _refuse(LaneRefusal.TOPOLOGY_INVALID_BINDING, where, failure.value)
    return tuple(bindings), tuple(specs)


def compose_topology_client(entry: Mapping[str, Any], row: Mapping[str, Any]
                            ) -> tuple[TopologyClient, ClientKind, tuple[BindingSpec, ...]]:
    """Judge one topology entry against its roster row (a governance baseline row).

    The per-entry rules of a lane topology: only the machine keys and the
    roster echo keys; an echoed display field equals the row (type
    included); ``workspace_root`` a string or null; every binding valid and
    the atomic-create invariant held. Returns the ``TopologyClient``, the
    row's ``ClientKind`` and the bindings as MK ``BindingSpec``s. Raises
    ``LaneReferenceRefused``.
    """
    client_id = row["client_id"]
    extra = sorted(set(entry) - _MACHINE_CLIENT_KEYS - set(_ROSTER_ECHO_KEYS))
    if extra:
        raise _refuse(LaneRefusal.TOPOLOGY_UNKNOWN_KEY, f"{client_id}.{extra[0]}",
                      "unknown key")
    for key in _ROSTER_ECHO_KEYS:
        if key not in entry:
            continue
        expected = _roster_value(row, key)
        value = entry[key]
        if value != expected or type(value) is not type(expected):
            raise _refuse(
                LaneRefusal.TOPOLOGY_ROSTER_CONFLICT, f"{client_id}.{key}",
                f"machine file says {value!r}, roster says {expected!r}",
            )
    workspace_root = entry.get("workspace_root")
    if workspace_root is not None and not isinstance(workspace_root, str):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, f"{client_id}.workspace_root",
                      "must be a string or null")
    try:
        kind = ClientKind(row["client_kind"])
    except ValueError as error:
        raise _refuse(LaneRefusal.SOURCE_NOT_READY, f"{client_id}.client_kind",
                      str(error)) from error
    bindings, specs = _compose_bindings(client_id, kind, entry.get("bindings"))
    return TopologyClient(
        client_id=client_id,
        client_kind=row["client_kind"],
        workspace_root=workspace_root,
        bindings=bindings,
        visible_in_ui=bool(row["visible_in_ui"]),
        display_name=row["display_name"],
        description=row["description"],
    ), kind, specs


def _compose_topology(root: Path, roster: tuple[dict[str, Any], ...]) -> ClientTopology:
    data = read_topology_file(root)
    raw_clients = data.get("clients")
    if not isinstance(raw_clients, list):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, f"{TOPOLOGY_FILE}:clients",
                      "must be a list")
    declared: dict[str, dict[str, Any]] = {}
    for index, entry in enumerate(raw_clients):
        client_id = entry.get("client_id") if isinstance(entry, dict) else None
        if not isinstance(client_id, str) or not client_id:
            raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED,
                          f"{TOPOLOGY_FILE}:clients[{index}]", "needs a client_id")
        if client_id in declared:
            raise _refuse(LaneRefusal.TOPOLOGY_CLIENT_SET_MISMATCH, client_id, "declared twice")
        declared[client_id] = entry

    active = [row for row in roster if row["status"] == LifecycleStatus.ACTIVE.value]
    active_ids = {row["client_id"] for row in active}
    if set(declared) != active_ids:
        raise _refuse(
            LaneRefusal.TOPOLOGY_CLIENT_SET_MISMATCH,
            ",".join(sorted(set(declared) ^ active_ids)),
            f"not in the active roster: {sorted(set(declared) - active_ids)}; "
            f"missing: {sorted(active_ids - set(declared))}",
        )

    clients = [compose_topology_client(declared[row["client_id"]], row)[0] for row in active]
    return ClientTopology(
        version=data["version"],
        clients=tuple(clients),
        template_only=False,
        source_path=root / TOPOLOGY_FILE,
    )


def _check_authz(roster: tuple[dict[str, Any], ...], plan: TopologyPlan) -> None:
    """Roster authz flags against the plan's grant intents (MK's own projection).

    The authz columns are the ones the plan writes; a client the plan writes
    nothing for has no role, so every such flag must be unset. A column the
    plan omits for a role client (a refused bootstrap strip) is not compared:
    apply leaves it as the roster has it.
    """
    intents: dict[str, dict[str, bool]] = {}
    for grant in plan.grants:
        intents.setdefault(grant.client_id, {})[grant.column] = grant.value
    columns = sorted({grant.column for grant in plan.grants})
    for row in roster:
        client_id = row["client_id"]
        for column in columns:
            if column not in row:
                raise _refuse(LaneRefusal.AUTHZ_CONFLICT, f"{client_id}.{column}",
                              "the plan writes a column the roster does not carry")
            value = bool(row[column])
            role = intents.get(client_id)
            if role is None:
                if value:
                    raise _refuse(LaneRefusal.AUTHZ_FLAG_WITHOUT_ROLE, f"{client_id}.{column}",
                                  "set, but the manifest has no role for this client")
            elif column in role and role[column] != value:
                raise _refuse(
                    LaneRefusal.AUTHZ_CONFLICT, f"{client_id}.{column}",
                    f"roster {value}, manifest role {role[column]}",
                )


def _check_required_clients(manifest: Mapping[str, Any], client_ids: tuple[str, ...]) -> None:
    """Every manifest role marked ``required`` needs an active roster client;
    ``apply_topology`` would otherwise refuse only after writing earlier clients."""
    for client_id, role in manifest["roles"].items():
        if role["required"] and client_id not in client_ids:
            raise _refuse(LaneRefusal.AUTHZ_REQUIRED_CLIENT_MISSING, client_id,
                          "required by the authz manifest, not an active roster client")


def check_placement_entry(pid: str, entry: Any, local: frozenset[str] | set[str]) -> None:
    """One placement entry: an object holding exactly the seedable-local keys."""
    if not isinstance(entry, dict):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, pid, "must be an object")
    extra = sorted(set(entry) - local)
    if extra:
        raise _refuse(LaneRefusal.PLACEMENT_UNKNOWN_KEY, f"{pid}.{extra[0]}", "unknown key")
    absent = sorted(local - set(entry))
    if absent:
        raise _refuse(LaneRefusal.PLACEMENT_MISSING_KEY, f"{pid}.{absent[0]}", "missing key")


def compose_registry_row(row: Mapping[str, Any], placement: Mapping[str, Any],
                         now: str) -> RuntimeInstance:
    """Baseline row + placement + ``now`` for both required timestamps, judged
    by the EC write model (``REGISTRY_ROW_INVALID`` naming ``<id>.<field>``)."""
    pid = row[REGISTRY_SOURCE.key]
    try:
        instance = RuntimeInstance(
            **row, **placement, last_updated=now, registered_at=now
        )
        InstanceWriteModel.model_validate(dataclasses.asdict(instance))
    except TypeError as error:
        raise _refuse(LaneRefusal.REGISTRY_ROW_INVALID, pid, str(error)) from error
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        raise _refuse(LaneRefusal.REGISTRY_ROW_INVALID, f"{pid}.{field}",
                      first["msg"]) from error
    return instance


def prove_registry_row(row: Mapping[str, Any], rows: Any) -> list[str]:
    """EC's own proof that a stored registry row is valid under current code:
    the write model, ``check_generatable`` and the container-name check against
    ``rows`` (every stored row). Returns the failed checks (empty = proven);
    reads and writes nothing itself."""
    fields = {f.name for f in dataclasses.fields(RuntimeInstance)}
    try:
        instance = RuntimeInstance(**{k: v for k, v in row.items() if k in fields})
        others = [RuntimeInstance(**{k: v for k, v in r.items() if k in fields}) for r in rows]
    except TypeError as error:
        return [f"{LaneRefusal.REGISTRY_ROW_INVALID.value}: {error}"]
    problems: list[str] = []
    try:
        InstanceWriteModel.model_validate(dataclasses.asdict(instance))
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        problems.append(f"{LaneRefusal.REGISTRY_ROW_INVALID.value}: {field}: {first['msg']}")
    for refusal in check_generatable(instance):
        problems.append(f"{LaneRefusal.NOT_GENERATABLE.value}: {refusal.code} {list(refusal.missing_fields)}")
    if container_name_collisions(instance.runtime_profile_id, instance.container_name, others):
        problems.append(CONTAINER_NAME_COLLISION)
    return problems


def check_row_generatable(instance: RuntimeInstance) -> None:
    """EC ``check_generatable``: ``NOT_GENERATABLE`` with every refusal."""
    refusals = check_generatable(instance)
    if refusals:
        raise _refuse(
            LaneRefusal.NOT_GENERATABLE, instance.runtime_profile_id,
            "; ".join(f"{r.code} {list(r.missing_fields)} {r.detail or ''}".strip()
                      for r in refusals),
        )


def _compose_rows(root: Path, baseline: ReferenceBaseline, active_ids: frozenset[str]
                  ) -> tuple[RuntimeInstance, ...]:
    data = read_placement_file(root)
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        raise _refuse(LaneRefusal.MACHINE_INPUT_MALFORMED, f"{PLACEMENT_FILE}:profiles",
                      "must be an object")
    ids = [row[REGISTRY_SOURCE.key] for row in baseline.rows]
    unknown = sorted(set(profiles) - set(ids))
    if unknown:
        raise _refuse(LaneRefusal.PLACEMENT_UNKNOWN_PROFILE, unknown[0], "not a baseline profile")
    missing = [pid for pid in ids if pid not in profiles]
    if missing:
        raise _refuse(LaneRefusal.PLACEMENT_MISSING_PROFILE, missing[0], "no placement")
    local = set(baseline.columns_by_class[_LOCAL])
    for pid in ids:
        check_placement_entry(pid, profiles[pid], local)

    # One UTC value for both required runtime-never-seed timestamps, as the
    # registry baseline restore synthesizes them (EC/registry/cli.py).
    now = datetime.now(timezone.utc).isoformat()
    instances: list[RuntimeInstance] = []
    for row in baseline.rows:
        pid = row[REGISTRY_SOURCE.key]
        if row["client_id"] not in active_ids:
            raise _refuse(LaneRefusal.PROFILE_CLIENT_NOT_ACTIVE, f"{pid}.client_id",
                          f"{row['client_id']!r} is not an active roster client")
        instances.append(compose_registry_row(row, profiles[pid], now))

    for instance in instances:
        others = container_name_collisions(
            instance.runtime_profile_id, instance.container_name, instances
        )
        if others:
            raise _refuse(
                LaneRefusal.CONTAINER_NAME_COLLISION,
                f"{instance.runtime_profile_id}.container_name",
                f"{instance.container_name!r} also used by {list(others)}",
            )
    for instance in instances:
        check_row_generatable(instance)
    return tuple(instances)


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value




def load_lane_reference(
    repo_root: Path, machine_config_root: Path, lane_root: Path
) -> LaneReference:
    """``repo_root``, ``lane_root`` and the executing code root must be one
    canonical directory, so the validators that judge the sources are the
    sources' own code. The first refusal stops it."""
    lane = _check_lane_roots(Path(repo_root), Path(lane_root))
    target = _check_topology_target(lane)
    machine_root = _check_machine_config_root(Path(machine_config_root), lane)

    governance = load_reference_baseline(lane, GOVERNANCE_SOURCE)
    registry = load_reference_baseline(lane, REGISTRY_SOURCE)
    manifest = load_reference_manifest(lane)

    topology = _compose_topology(machine_root, governance.rows)
    client_ids = tuple(client.client_id for client in topology.clients)
    _check_required_clients(manifest, client_ids)
    try:
        plan = build_topology_plan(topology, manifest)
    except ValueError as error:  # unreachable after _compose_bindings; kept loud
        raise _refuse(LaneRefusal.TOPOLOGY_INVALID_BINDING, TOPOLOGY_FILE, str(error)) from error
    _check_authz(governance.rows, plan)

    rows = _compose_rows(machine_root, registry, frozenset(client_ids))
    return LaneReference(
        governance_schema_version=governance.schema_version,
        registry_schema_version=registry.schema_version,
        client_ids=client_ids,
        profile_ids=tuple(row.runtime_profile_id for row in rows),
        topology=topology,
        topology_plan=plan,
        registry_rows=rows,
        authz_manifest=_freeze(manifest),
        topology_target=target,
    )


__all__ = [
    "GOVERNANCE_SOURCE",
    "REGISTRY_SOURCE",
    "LaneReference",
    "LaneReferenceRefused",
    "LaneRefusal",
    "PLACEMENT_FILE",
    "ReferenceBaseline",
    "ReferenceSource",
    "TOPOLOGY_FILE",
    "authz_manifest_path",
    "authz_role_columns",
    "check_placement_entry",
    "check_row_generatable",
    "compose_registry_row",
    "compose_topology_client",
    "load_lane_reference",
    "load_reference_baseline",
    "load_reference_manifest",
    "prove_registry_row",
    "read_placement_file",
    "read_topology_file",
]
