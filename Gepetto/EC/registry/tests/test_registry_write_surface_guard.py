# ---
# Header_Standard: "V1.4"
# Title: "EC Registry Write-Surface Guard Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_registry_write_surface_guard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-054 A2 write-surface guard: each raw RegistryStore write method may be
#   called in production only from its sanctioned origin(s); the registry write
#   modules stay decoupled from seed-export (seed-refresh contract).
# DocID: "28d9e0f1234567890123456789012cde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Write-surface guard for RegistryStore raw mutators (BL-054 A2).

Static AST drift-sensor with *per-method* sanctioned origins, because the six
raw write methods do not share one write contract:

  - Facade-backed CRUD/status (add/update/delete_instance, update_status) carry
    RegistryTooling's heavy validation (Pydantic write model, cross-DB client_id
    FK, auto-backup) or the lifecycle transition rules. A direct call elsewhere
    bypasses that validation -> only RegistryTooling / RuntimeLifecycleStore (and
    the operator CLI, which drives them) may originate these.
  - Self-validating direct writers (update_runtime_ui_values,
    update_runtime_bounds) validate inside the store method itself (forbidden
    fields, dtype-allowed list, worker-context cap). They have no facade by
    design and are called directly by their owner: the S2 profiles API writes
    UI values; the Assessment Center writes bounds (no live writer yet).

The guard flags any call to a raw method from a file outside that method's
origin set. It is a drift sensor over a small, enumerable surface, not a formal
type proof: a foreign object with a like-named method could in principle
false-positive, which is why the scan is scoped (EC / M2 / MK) and per-method
allowlisted. SSOT for the method names is RAW_WRITE_METHODS in store.py;
_SANCTIONED_WRITE_ORIGINS must cover exactly those names.

Distinct from test_import_guard.py, which guards the cross-domain *import* axis
(MK / S1 must not import RuntimeLifecycleStore). This guards the *write-call*
axis. Two axes, two tests.

Seed-refresh contract (BL-054): the git baseline is a deployment artefact, not a
live mirror. A curated write must never auto-refresh it; refresh is an explicit
operator `export-baseline`. Pinned here structurally -- the registry write
modules do not import the seed-export machinery, so no write path can touch the
baseline.

Method: static AST scan. No DB fixtures.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from Gepetto.EC.registry.store import RAW_WRITE_METHODS

# Repo root: tests/ -> registry/ -> EC/ -> Gepetto/ -> D:\Lab.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_REGISTRY = _REPO_ROOT / "Gepetto" / "EC" / "registry"
_ROUTER_API = _REPO_ROOT / "Gepetto" / "EC" / "router" / "api"

# Scan the registry's consumers: the EC tree (incl. router/S2), M2, and MK.
_SCAN_ROOTS = [
    _REPO_ROOT / "Gepetto" / "EC",
    _REPO_ROOT / "Gepetto" / "M2",
    _REPO_ROOT / "Gepetto" / "MK",
]

# store.py is the definition home (and any internal self-use); always exempt.
_DEFINITION_HOME = _REGISTRY / "store.py"

# Per-method sanctioned production origins. A raw call from anywhere else is a
# write-surface violation. store.py and test files are globally exempt.
_TOOLING = _REGISTRY / "tooling.py"
_CLI = _REGISTRY / "cli.py"
_LIFECYCLE = _REGISTRY / "runtime_lifecycle_store.py"
_PROFILES_API = _ROUTER_API / "profiles.py"

_SANCTIONED_WRITE_ORIGINS: dict[str, set[Path]] = {
    # Facade-backed: validated CRUD via RegistryTooling (the CLI drives it).
    "add_instance": {_TOOLING, _CLI},
    "update_instance": {_TOOLING, _CLI},
    "delete_instance": {_TOOLING, _CLI},
    # Facade-backed: S2 lifecycle via RuntimeLifecycleStore.
    "update_status": {_LIFECYCLE},
    # Self-validating direct writer: the S2 profiles API patches UI values.
    "update_runtime_ui_values": {_PROFILES_API},
    # Self-validating direct writer: Assessment-Center-owned bounds. No live
    # production writer yet; the empty set is a tripwire -- the first one must
    # be classified here deliberately.
    "update_runtime_bounds": set(),
}

# Registry write modules that must stay decoupled from the seed-export machinery
# so a curated write can never auto-refresh the git baseline.
_WRITE_MODULES = [_REGISTRY / "store.py", _TOOLING, _LIFECYCLE]
_SEED_EXPORT_IMPORT_MARKERS = ("persistence.baseline", "export_baseline")


# ==========================================================================
# Helpers
# ==========================================================================


def _is_test_file(p: Path) -> bool:
    return "tests" in p.parts or p.name.startswith("test_")


def _iter_production_files(root: Path) -> list[Path]:
    """Every .py under root, skipping __pycache__ and test files."""
    return sorted(
        p for p in root.rglob("*.py")
        if "__pycache__" not in p.parts and not _is_test_file(p)
    )


def _raw_write_calls(py_file: Path) -> list[tuple[str, int]]:
    """Return (method, lineno) for each raw-mutator attribute-call.

    Matches ``<expr>.<name>(...)`` where <name> is in RAW_WRITE_METHODS. A
    name-based scan, deliberately not resolving the receiver type.
    """
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    hits: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in RAW_WRITE_METHODS
        ):
            hits.append((node.func.attr, node.lineno))
    return hits


def _imported_modules(py_file: Path) -> set[str]:
    """Return imported module / symbol paths (dotted) for py_file."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mods.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            mods.add(base)
            for alias in node.names:
                mods.add(f"{base}.{alias.name}" if base else alias.name)
    return mods


# ==========================================================================
# Write-call guard
# ==========================================================================


class TestNoRawWriteOutsideOrigins:
    """Each raw RegistryStore write is called only from its sanctioned origin."""

    def test_origins_cover_exactly_raw_write_methods(self):
        # SSOT consistency: every raw method has an origin entry and vice versa,
        # so a new raw method can't silently escape the guard.
        assert set(_SANCTIONED_WRITE_ORIGINS) == set(RAW_WRITE_METHODS)

    def test_origin_files_exist(self):
        # An origin that rots to a nonexistent path silently widens the guard.
        for files in _SANCTIONED_WRITE_ORIGINS.values():
            for f in files:
                assert f.is_file(), f"Sanctioned-origin file missing: {f}"

    def test_no_raw_registry_write_outside_origins(self):
        violations: list[str] = []
        for root in _SCAN_ROOTS:
            if not root.is_dir():
                continue
            for py in _iter_production_files(root):
                if py == _DEFINITION_HOME:
                    continue
                for method, lineno in _raw_write_calls(py):
                    if py not in _SANCTIONED_WRITE_ORIGINS.get(method, set()):
                        rel = py.relative_to(_REPO_ROOT)
                        violations.append(f"{rel}:{lineno}: .{method}()")

        assert not violations, (
            "Raw RegistryStore write(s) outside their sanctioned origin. "
            "Facade-backed writes (add/update/delete_instance, update_status) "
            "must go through RegistryTooling / RuntimeLifecycleStore; "
            "self-validating writers (ui_values, bounds) only from their owner. "
            "Route the write correctly, or — if this is a deliberately new "
            "sanctioned origin — add it to _SANCTIONED_WRITE_ORIGINS with a "
            "comment. Offenders:\n" + "\n".join(f"  {v}" for v in violations)
        )


# ==========================================================================
# Seed-refresh contract (structural)
# ==========================================================================


class TestSeedRefreshContract:
    """A curated write can never auto-refresh the git baseline.

    The registry write modules do not import the seed-export machinery, so no
    write path can mirror live state into the committed seed. Refresh stays an
    explicit, validated operator `export-baseline`.
    """

    def test_write_modules_do_not_import_seed_export(self):
        offenders: list[str] = []
        for mod in _WRITE_MODULES:
            for imp in _imported_modules(mod):
                if any(m in imp for m in _SEED_EXPORT_IMPORT_MARKERS):
                    rel = mod.relative_to(_REPO_ROOT)
                    offenders.append(f"{rel}: imports {imp}")
        assert not offenders, (
            "A registry write module imports the seed-export machinery; a "
            "write could auto-mirror into the git baseline. The seed must stay "
            "an explicit operator export. Offenders:\n"
            + "\n".join(f"  {o}" for o in offenders)
        )


# ==========================================================================
# Self-check (the scanners must actually fire)
# ==========================================================================


class TestGuardSelfCheck:
    """Without this, a regression that always returns [] passes vacuously."""

    def test_detects_raw_write_call(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text("store.add_instance(inst)\n", encoding="utf-8")
        assert _raw_write_calls(f) == [("add_instance", 1)]

    def test_detects_distinctive_mutator(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "s.update_runtime_bounds(pid, context_ui_max=1)\n", encoding="utf-8"
        )
        assert _raw_write_calls(f) == [("update_runtime_bounds", 1)]

    def test_ignores_read_and_unrelated_calls(self, tmp_path):
        f = tmp_path / "ok.py"
        f.write_text(
            "store.get_instance('x')\n"
            "store.list_instances()\n"
            "other.update_thing()\n",
            encoding="utf-8",
        )
        assert _raw_write_calls(f) == []

    def test_import_scan_detects_seed_export(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "from Gepetto.persistence.baseline import export_baseline\n",
            encoding="utf-8",
        )
        mods = _imported_modules(f)
        assert any(
            m in imp for imp in mods for m in _SEED_EXPORT_IMPORT_MARKERS
        )

    def test_syntax_error_re_raises(self, tmp_path):
        f = tmp_path / "broken.py"
        f.write_text("def oops(\n", encoding="utf-8")
        with pytest.raises(SyntaxError):
            _raw_write_calls(f)
