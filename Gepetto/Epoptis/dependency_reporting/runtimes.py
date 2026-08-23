# ---
# Header_Standard: "V1.4"
# Title: "Governed Runtime and Host Inventory Observation"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Runtimes"
# FilePath: "Gepetto/Epoptis/dependency_reporting/runtimes.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Separates the interpreters that actually run Gepetto — one per uv world, with key-addressed declaration provenance — from host interpreters, which are inventory only and are categorised against the governed set rather than by assertion."
# DocID: "678edbb24763e7312459d4bf4ebeed3b"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Which Python is the system's Python.

BL-132 AP-4 settled the question and this module makes the report say it: the
uv-managed interpreter of each world is the authoritative Gepetto runtime, and
the Winget/system interpreter is at most bootstrap inventory — the thing that
existed before uv could create anything, not the thing the code runs under.

The report used to blur that. It carried one ``python`` row, probed with a bare
``python`` on PATH, and nothing anywhere said that the number in it is not the
number Gepetto runs. The difference is not academic: a host interpreter can
report the same Python version as the governed ones and still bundle a
*different* SQLite build — which is the state of this machine — so a reader
comparing a capability floor against the host row would compare against the wrong
runtime and get a confident wrong answer.

So two things are observed, and they are kept apart by construction.

**Governed runtimes.** One per uv world, identified from the world's own
environment and asked directly what it is. Each carries its declaration
provenance as ``(source, key, value)`` triples — ``.python-version`` as a whole
file, ``[project] requires-python`` and ``[tool.uv] required-version`` as TOML key
paths. No line numbers: a key path survives an edit above it, and a line number
is a claim about a file's shape that goes stale silently. No hardcoded versions
either — every value printed here was read from the file on this run.

**Host inventory.** The manifest rows that inventory a host-installed
interpreter, marked as inventory and *checked* rather than asserted: the row's
own probe binary is resolved and compared against every governed interpreter. If
a row named here turned out to be a governed interpreter, the categorisation
would be wrong, and the contradiction is reported instead of being hidden by the
label.
"""

from __future__ import annotations

import json
import shutil
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .adapters import STATUS_OK, STATUS_PARSE_FAILED, STATUS_SOURCE_UNAVAILABLE
from .probes import resolve_tokens, run_argv
from .worlds import UV_WORLD_CLASS, read_pin, read_pyvenv_version, venv_python

GOVERNED_RUNTIME_KIND = "uv-world-interpreter"
HOST_INVENTORY_CATEGORY = "host-bootstrap-inventory"

# The manifest rows that inventory an interpreter installed on the host rather
# than one that runs a world.
#
# Named here rather than derived from the manifest because the manifest carries
# no field that distinguishes bootstrap inventory from governed runtime, and this
# AP does not edit the manifest. The naming is not trusted on its own: every entry
# is verified against the governed set in :func:`observe_host_inventory`, and a
# row that turns out to BE a governed interpreter is reported as a contradiction
# rather than silently mislabelled.
HOST_INTERPRETER_ROW_IDS: tuple[str, ...] = ("python",)

RUNTIME_TIMEOUT_SEC = 120

SENTINEL = "@@EPOPTIS-RUNTIME@@"

# What the interpreter is asked about itself. Identity only — nothing here reads
# packages, and nothing here can write.
IDENTITY_SOURCE = (
    "import json, platform, sys\n"
    "payload = {\n"
    "    'version': platform.python_version(),\n"
    "    'implementation': sys.implementation.name,\n"
    "    'executable': sys.executable,\n"
    "    'prefix': sys.prefix,\n"
    "    'base_prefix': sys.base_prefix,\n"
    "    'is_virtual_environment': sys.prefix != sys.base_prefix,\n"
    "    'platform': platform.platform(),\n"
    "}\n"
    f"print({SENTINEL!r} + json.dumps(payload))"
)


def _rel(path: Path, repo_root: Path) -> str:
    try:
        return path.relative_to(repo_root).as_posix()
    except ValueError:
        return path.as_posix()


def _provenance(source: str, key: str, value: Any, resolved: bool, note: str | None = None) -> dict[str, Any]:
    """One declaration, addressed by key rather than by line.

    ``key`` is a TOML key path or the literal ``file-contents`` for a
    single-value file. Both survive edits elsewhere in the file, which a line
    number does not.
    """
    return {"source": source, "key": key, "value": value, "resolved": resolved, "note": note}


def read_declared_provenance(world_root: Path, repo_root: Path) -> list[dict[str, Any]]:
    """Everything this world declares about the interpreter it expects.

    Read live, every run. A value that cannot be read is present and unresolved
    with the reason, never omitted — an omission would read as "this world
    declares nothing", which is a much stronger claim than "the file was not
    there".
    """
    out: list[dict[str, Any]] = []

    pin_path = world_root / ".python-version"
    pin = read_pin(world_root)
    out.append(
        _provenance(
            _rel(pin_path, repo_root),
            "file-contents",
            pin,
            pin is not None,
            None if pin is not None else "no .python-version in this world root",
        )
    )

    pyproject_path = world_root / "pyproject.toml"
    source = _rel(pyproject_path, repo_root)
    try:
        document = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except OSError as exc:
        for key in ("project.requires-python", "tool.uv.required-version"):
            out.append(_provenance(source, key, None, False, f"{type(exc).__name__}: {exc}"))
    except tomllib.TOMLDecodeError as exc:
        for key in ("project.requires-python", "tool.uv.required-version"):
            out.append(_provenance(source, key, None, False, f"unparsable TOML: {exc}"))
    else:
        for key, note in (
            ("project.requires-python", "interpreter range this world's own contract accepts"),
            ("tool.uv.required-version", "uv version this world requires of the tool that builds it"),
        ):
            value: Any = document
            for part in key.split("."):
                value = value.get(part) if isinstance(value, dict) else None
            out.append(_provenance(source, key, value, value is not None, note if value is not None else "key absent"))

    cfg_path = world_root / ".venv" / "pyvenv.cfg"
    cfg_version = read_pyvenv_version(world_root / ".venv")
    out.append(
        _provenance(
            _rel(cfg_path, repo_root),
            "version",
            cfg_version,
            cfg_version is not None,
            "corroboration: what the environment was created with, not what it runs today",
        )
    )
    return out


def read_identity(interpreter: Path) -> tuple[dict[str, Any] | None, str, str | None]:
    """Ask the interpreter what it is. Returns ``(identity, status, error)``."""
    ran, text, rc = run_argv([str(interpreter), "-c", IDENTITY_SOURCE], timeout=RUNTIME_TIMEOUT_SEC)
    if not ran:
        return None, STATUS_SOURCE_UNAVAILABLE, text.strip()
    marked = [line for line in text.splitlines() if SENTINEL in line]
    if not marked:
        detail = text.strip().splitlines()[-1] if text.strip() else "no output"
        status = STATUS_SOURCE_UNAVAILABLE if rc != 0 else STATUS_PARSE_FAILED
        return None, status, f"the interpreter produced no identity line (exit {rc}): {detail}"
    try:
        return json.loads(marked[-1].split(SENTINEL, 1)[1]), STATUS_OK, None
    except json.JSONDecodeError as exc:
        return None, STATUS_PARSE_FAILED, f"unreadable identity line: {exc}"


def observe_governed_runtimes(
    rows: tuple[dict[str, Any], ...], roots: dict[str, str], repo_root: Path, identity_reader: Any = read_identity
) -> list[dict[str, Any]]:
    """One entry per uv world, in manifest order.

    A world whose environment cannot be asked still gets an entry. It carries its
    declared provenance — which is readable from files and is a fact about the
    world regardless — and a null interpreter with the reason. Dropping it would
    make an unobservable world indistinguishable from one that does not exist.
    """
    observed_at = datetime.now(UTC).isoformat()
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.get("class") != UV_WORLD_CLASS:
            continue
        world_root_str = resolve_tokens(row.get("install_location"), roots)
        world_root = Path(world_root_str) if world_root_str else None
        world_id = row.get("world_id") or row["id"]

        entry: dict[str, Any] = {
            "world_id": world_id,
            "row_id": row["id"],
            "runtime_kind": GOVERNED_RUNTIME_KIND,
            "authority": (
                "authoritative Gepetto runtime for this world (BL-132 AP-4): what code in this world actually "
                "runs under, and the only context a runtime-bundled capability is read from"
            ),
            "world_root": str(world_root) if world_root else None,
            "interpreter_path": None,
            "interpreter_source": None,
            "interpreter_version": None,
            "implementation": None,
            "executable": None,
            "base_prefix": None,
            "is_virtual_environment": None,
            "platform": None,
            "declared_provenance": [],
            "observation_status": STATUS_SOURCE_UNAVAILABLE,
            "observation_error": None,
            "observed_at": observed_at,
        }

        if world_root is None or not world_root.is_dir():
            entry["observation_error"] = f"world root does not exist: {world_root}"
            out.append(entry)
            continue

        entry["declared_provenance"] = read_declared_provenance(world_root, repo_root)
        interpreter = venv_python(world_root / ".venv")
        if interpreter is None:
            entry["observation_error"] = (
                f"no interpreter under {world_root / '.venv'}: this world cannot be asked what it runs"
            )
            out.append(entry)
            continue

        entry["interpreter_path"] = str(interpreter)
        entry["interpreter_source"] = f"{_rel(world_root, repo_root)}/.venv (world-owned environment)"
        identity, status, error = identity_reader(interpreter)
        entry["observation_status"] = status
        entry["observation_error"] = error
        if identity:
            entry.update(
                {
                    "interpreter_version": identity.get("version"),
                    "implementation": identity.get("implementation"),
                    "executable": identity.get("executable"),
                    "base_prefix": identity.get("base_prefix"),
                    "is_virtual_environment": identity.get("is_virtual_environment"),
                    "platform": identity.get("platform"),
                }
            )
        out.append(entry)
    return out


def observe_host_inventory(
    rows: tuple[dict[str, Any], ...],
    observations: list[dict[str, Any]],
    governed: list[dict[str, Any]],
    roots: dict[str, str],
    row_ids: tuple[str, ...] = HOST_INTERPRETER_ROW_IDS,
) -> list[dict[str, Any]]:
    """Manifest interpreter rows, restated as inventory and checked against the governed set.

    No probe is run here. The installed version is taken from the row's own
    observation, so this block cannot disagree with the table above it; what it
    adds is the category and the check behind it.
    """
    by_id = {o["id"]: o for o in observations}
    row_by_id = {r["id"]: r for r in rows}
    governed_paths = {
        Path(g["interpreter_path"]).resolve() for g in governed if g.get("interpreter_path")
    }

    out: list[dict[str, Any]] = []
    for row_id in row_ids:
        row = row_by_id.get(row_id)
        observation = by_id.get(row_id)
        if row is None or observation is None:
            continue

        declared_bin = row.get("version_check", {}).get("bin")
        resolved_bin = resolve_tokens(declared_bin, roots) if declared_bin else None
        located = shutil.which(resolved_bin) if resolved_bin else None
        conflicts: list[str] = []

        # A bare name is resolved through PATH, by this block and by the row's own
        # probe alike — so WHICH interpreter the row observed depends on the
        # environment the reporter was launched from. That is a property of the
        # declaration, not of this block, and it is stated rather than smoothed
        # over: a reader who does not know it could take the row's version for a
        # fact about the host when it is a fact about a PATH.
        path_dependent = bool(resolved_bin) and "/" not in resolved_bin and "\\" not in resolved_bin
        resolution = (
            "PATH lookup: the declaration names a bare binary, so the interpreter this row observed is "
            "whichever one led PATH in the launching environment"
            if path_dependent
            else "absolute path from the declaration"
        )

        is_governed = False
        if located:
            try:
                is_governed = Path(located).resolve() in governed_paths
            except OSError:  # pragma: no cover - resolution of a path that exists
                is_governed = False
        if is_governed:
            conflicts.append(
                f"row {row_id!r} is categorised as {HOST_INVENTORY_CATEGORY} but its probe binary resolves to "
                f"{located}, which is a governed world interpreter; the row's installed_version is therefore not "
                f"host truth on this run ({resolution})"
            )

        out.append(
            {
                "row_id": row_id,
                "category": HOST_INVENTORY_CATEGORY,
                "is_governed_runtime": is_governed,
                "installed_version": observation.get("installed_version"),
                "installed_version_source": f"observations[id={row_id}].installed_version",
                "declared_constraints_ref": f"observations[id={row_id}].declared_constraints",
                "probe_binary": declared_bin,
                "resolved_probe_binary": located,
                "probe_binary_resolution": resolution,
                "governed_interpreter_paths": sorted(str(p) for p in governed_paths),
                "why": (
                    "Bootstrap inventory, not the Gepetto runtime. BL-132 AP-4 made the uv-managed project "
                    "interpreters authoritative; a host interpreter is what existed before uv could create one. "
                    "Runtime-bundled capabilities are never read from this row — on this host it can report the "
                    "same Python version as a governed runtime while bundling a different SQLite."
                ),
                "conflicting_sources": conflicts,
            }
        )
    return out
