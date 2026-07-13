# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Machine-Local Topology Loader"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.TopologyLocal"
# FilePath: "Gepetto/MK/governance/topology_local.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Parser for the machine-local client_topology.local.json (BL-062 AP-3.5b).
#   Reads the per-machine active roster + bindings + workspace_root as a typed
#   structure. Missing live file -> non-fatal template fallback (template_only
#   marker); malformed -> fail-loud. Structural validation only -- NOT a value
#   or kind gate (that is the writer / resolver). Applies nothing to the DB.
# DocID: "bca6510a0e0000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Machine-local client-topology loader.

Parses ``client_topology.local.json`` -- the gitignored, per-machine active
roster (client existence + kind + bindings + workspace_root). This module is a
**parser, not a gate**:

  * Missing live file is NON-FATAL: it falls back to the git-tracked
    bootstrap-only template and flags ``template_only=True`` so a later consumer
    (the apply step / status marker) can surface
    ``LOCAL_TOPOLOGY_TEMPLATE_ONLY``. Mirrors ``config/loader.py``'s
    optional-local-override semantics.
  * A present-but-corrupt file (bad JSON / wrong shape) RAISES
    ``TopologyFileError`` -- corruption is loud, distinct from absence.
  * Validation is STRUCTURAL ONLY (shape + types). Binding values are NOT
    validated here (``is_valid_binding_value`` is the writer's job) and
    ``client_kind`` <-> ``binding_kind`` is NOT checked (resolver concern).
    The loader parses; it does not decide admissibility.

Active-only: the file declares only active clients; there is
no client-level ``status`` field. A client absent from the file is *absent*,
not deactivated -- the loader never infers deactivation.

No DB access, no ``GovernanceTooling`` import: applying the parsed topology is
out of scope here.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# config dir holds the gitignored live file + its tracked template.
_MODULE_DIR = Path(__file__).resolve().parent
_CONFIG_DIR = _MODULE_DIR / "config"
DEFAULT_TOPOLOGY_PATH = _CONFIG_DIR / "client_topology.local.json"
TEMPLATE_TOPOLOGY_PATH = _CONFIG_DIR / "client_topology.local.template.json"


class TopologyFileError(ValueError):
    """Raised on a present-but-corrupt topology file (bad JSON or bad shape).

    Deliberately NOT raised for a missing live file -- absence is non-fatal
    (template fallback). Only corruption is loud.
    """


@dataclass(frozen=True)
class TopologyBinding:
    """One binding declaration from the topology file (structural mirror)."""

    binding_kind: str
    binding_value: str
    status: str


@dataclass(frozen=True)
class TopologyClient:
    """One active client declared in the topology file.

    ``visible_in_ui`` is the declared Governance-tab surfacing value (BL-079
    AP-2): reconstructed verbatim by apply. Absent in a file entry -> ``True``
    (the column default; a normal declared client is visible). ``internal_0``
    must declare it explicitly ``false`` -- bootstrap admin is active-but-hidden.

    ``display_name`` (BL-079 AP-3) and ``description`` are declared UI text.
    Absent / ``null`` -> no write (the column default stands); a declared string
    is reconstructed verbatim by apply.
    """

    client_id: str
    client_kind: str
    workspace_root: Optional[str]
    bindings: tuple[TopologyBinding, ...]
    visible_in_ui: bool = True
    display_name: Optional[str] = None
    description: Optional[str] = None


@dataclass(frozen=True)
class ClientTopology:
    """Parsed machine-local topology.

    ``template_only`` is True when the live file was absent and the bootstrap
    template was used instead -- the signal a fresh clone is reachable but not
    yet provisioned. ``source_path`` records which file was actually read.
    """

    version: int
    clients: tuple[TopologyClient, ...]
    template_only: bool
    source_path: Path


def load_client_topology(
    path: Path = DEFAULT_TOPOLOGY_PATH,
    *,
    template_path: Path = TEMPLATE_TOPOLOGY_PATH,
) -> ClientTopology:
    """Load and structurally validate the machine-local topology.

    Missing live ``path`` -> non-fatal fallback to ``template_path``
    (``template_only=True``). A present-but-corrupt file (either one) raises
    ``TopologyFileError``. If the live file is absent AND the tracked template
    is also missing, that is a broken repo, not a normal fresh clone, so it
    raises ``FileNotFoundError`` with a clear message.
    """
    path = Path(path)
    if path.is_file():
        return _parse(_read_json(path), source_path=path, template_only=False)

    template_path = Path(template_path)
    if template_path.is_file():
        return _parse(
            _read_json(template_path),
            source_path=template_path,
            template_only=True,
        )

    raise FileNotFoundError(
        f"neither the machine-local topology ({path}) nor its tracked template "
        f"({template_path}) was found; the template ships with the repo and "
        f"should always exist"
    )


def _read_json(path: Path) -> dict:
    """Read + json.load a topology file (UTF-8). Corruption -> TopologyFileError."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise TopologyFileError(f"cannot read topology file {path}: {e}") from e
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise TopologyFileError(
            f"malformed JSON in topology file {path}: {e}"
        ) from e


def _parse(raw: object, *, source_path: Path, template_only: bool) -> ClientTopology:
    """Validate shape + types and project to the frozen dataclasses."""
    if not isinstance(raw, dict):
        raise TopologyFileError(
            f"{source_path}: topology root must be a JSON object"
        )
    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        raise TopologyFileError(
            f"{source_path}: 'version' must be an integer"
        )
    raw_clients = raw.get("clients")
    if not isinstance(raw_clients, list):
        raise TopologyFileError(
            f"{source_path}: 'clients' must be a list"
        )

    clients = tuple(
        _parse_client(c, source_path=source_path, index=i)
        for i, c in enumerate(raw_clients)
    )
    return ClientTopology(
        version=version,
        clients=clients,
        template_only=template_only,
        source_path=source_path,
    )


def _parse_client(raw: object, *, source_path: Path, index: int) -> TopologyClient:
    where = f"{source_path}: clients[{index}]"
    if not isinstance(raw, dict):
        raise TopologyFileError(f"{where} must be an object")

    client_id = raw.get("client_id")
    if not isinstance(client_id, str) or not client_id:
        raise TopologyFileError(f"{where}.client_id must be a non-empty string")

    client_kind = raw.get("client_kind")
    if not isinstance(client_kind, str) or not client_kind:
        raise TopologyFileError(
            f"{where}.client_kind must be a non-empty string"
        )

    workspace_root = raw.get("workspace_root", None)
    if workspace_root is not None and not isinstance(workspace_root, str):
        raise TopologyFileError(
            f"{where}.workspace_root must be a string or null"
        )

    # Absent -> True (column default). bool is an int subclass, so reject ints
    # explicitly; only a real JSON boolean is admissible.
    visible_in_ui = raw.get("visible_in_ui", True)
    if not isinstance(visible_in_ui, bool):
        raise TopologyFileError(
            f"{where}.visible_in_ui must be a boolean"
        )

    # Absent / null -> no write (column default stands). A declared value must
    # be a non-empty string (empty is the ambiguous unset/typo the writer rejects).
    display_name = raw.get("display_name", None)
    if display_name is not None and (
        not isinstance(display_name, str) or not display_name
    ):
        raise TopologyFileError(
            f"{where}.display_name must be a non-empty string or null"
        )

    description = raw.get("description", None)
    if description is not None and (
        not isinstance(description, str) or not description
    ):
        raise TopologyFileError(
            f"{where}.description must be a non-empty string or null"
        )

    raw_bindings = raw.get("bindings")
    if not isinstance(raw_bindings, list):
        raise TopologyFileError(f"{where}.bindings must be a list")

    bindings = tuple(
        _parse_binding(b, where=f"{where}.bindings[{j}]")
        for j, b in enumerate(raw_bindings)
    )
    return TopologyClient(
        client_id=client_id,
        client_kind=client_kind,
        workspace_root=workspace_root,
        bindings=bindings,
        visible_in_ui=visible_in_ui,
        display_name=display_name,
        description=description,
    )


def _parse_binding(raw: object, *, where: str) -> TopologyBinding:
    if not isinstance(raw, dict):
        raise TopologyFileError(f"{where} must be an object")
    for field in ("binding_kind", "binding_value", "status"):
        value = raw.get(field)
        if not isinstance(value, str) or not value:
            raise TopologyFileError(
                f"{where}.{field} must be a non-empty string"
            )
    return TopologyBinding(
        binding_kind=raw["binding_kind"],
        binding_value=raw["binding_value"],
        status=raw["status"],
    )
