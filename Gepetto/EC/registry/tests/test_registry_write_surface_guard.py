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
#   write-surface guard: each raw RegistryStore write method may be
#   called in production only from its sanctioned origin(s); the registry write
#   modules stay decoupled from seed-export (seed-refresh contract).
# DocID: "28d9e0f1234567890123456789012cde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""Write-surface guard for RegistryStore raw mutators.

Static AST drift-sensor with *per-method* sanctioned origins, because the raw
raw write methods do not share one write contract:

  - Facade-backed CRUD/status (add/update/delete_instance, update_status) carry
    RegistryTooling's heavy validation (Pydantic write model, cross-DB client_id
    FK, auto-backup) or the lifecycle transition rules. A direct call elsewhere
    bypasses that validation -> only RegistryTooling / RuntimeLifecycleStore (and
    the operator CLI, which drives them) may originate these.
  - The self-validating update_runtime_bounds writer has no facade. The
    Assessment Center owns those bounds, with no live writer yet.

The guard flags any call to a raw method from a file outside that method's
origin set. It is a drift sensor over a small, enumerable surface, not a formal
type proof: a foreign object with a like-named method could in principle
false-positive, which is why the scan is scoped (EC / M2 / MK) and per-method
allowlisted. SSOT for the method names is RAW_WRITE_METHODS in store.py;
_SANCTIONED_WRITE_ORIGINS must cover exactly those names.

Distinct from test_import_guard.py, which guards the cross-domain *import* axis
(MK / S1 must not import RuntimeLifecycleStore). This guards the *write-call*
axis. Two axes, two tests.

Seed-refresh contract: the git baseline is a deployment artefact, not a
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

# Repo root: tests/ -> registry/ -> EC/ -> Gepetto/ -> repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_REGISTRY = _REPO_ROOT / "Gepetto" / "EC" / "registry"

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

_SANCTIONED_WRITE_ORIGINS: dict[str, set[Path]] = {
    # Facade-backed: validated CRUD via RegistryTooling (the CLI drives it).
    "add_instance": {_TOOLING, _CLI},
    "update_instance": {_TOOLING, _CLI},
    "delete_instance": {_TOOLING, _CLI},
    # Facade-backed: S2 lifecycle via RuntimeLifecycleStore.
    "update_status": {_LIFECYCLE},
    "reconcile_dead_runtime_to_off": {_LIFECYCLE},
    "reconcile_alive_runtime_to_running": {_LIFECYCLE},
    # Self-validating direct writer: Assessment-Center-owned bounds. No live
    # production writer yet; the empty set is a tripwire -- the first one must
    # be classified here deliberately.
    "update_runtime_bounds": set(),
}

# Registry write modules that must stay decoupled from the seed-export machinery
# so a curated write can never auto-refresh the git baseline.
_WRITE_MODULES = [_REGISTRY / "store.py", _TOOLING, _LIFECYCLE]
_SEED_EXPORT_IMPORT_MARKERS = ("persistence.baseline", "export_baseline")


# Helpers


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


# Write-call guard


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
            "the self-validating bounds writer only from its owner. "
            "Route the write correctly, or — if this is a deliberately new "
            "sanctioned origin — add it to _SANCTIONED_WRITE_ORIGINS with a "
            "comment. Offenders:\n" + "\n".join(f"  {v}" for v in violations)
        )


# Seed-refresh contract (structural)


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


# Self-check (the scanners must actually fire)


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


# Lifecycle facade caller guard (BL-143 AP-2A)


# The facade's own module defines these methods; it is never a "caller".
_FACADE_DEFINITION_HOME = _LIFECYCLE

# Which production files may invoke each RuntimeLifecycleStore write method.
# One sanctioned Heavy reconciler, named here, is the whole point of AP-2A: a
# second caller is a second writer, and two writers cannot agree on when a row
# is dead.
_RECONCILER = _REPO_ROOT / "Gepetto" / "EC" / "router" / "core" / "_reconciler.py"

_SANCTIONED_FACADE_CALLERS: dict[str, set[Path]] = {
    "mark_dead_runtime_off": {_RECONCILER},
    # BL-143 AP-2B ships the contract without a consumer: the attach path that
    # may assert verified ALIVE + MATCH arrives in AP-2B WO-5 and must be named
    # here when it does. An empty set is a tripwire, not an oversight -- a write
    # to RUNNING on an unverified fact is exactly what this pin exists to stop.
    "mark_alive_runtime_running": set(),
    # No production caller. The convenience helper exists for a direct OFF
    # write; the dead-runtime path goes through mark_dead_runtime_off, which
    # traverses the edges atomically. An empty set is a tripwire — the first
    # production caller must be classified here deliberately.
    "mark_runtime_off": set(),
}


def _facade_calls(py_file: Path, names: set[str]) -> list[tuple[str, int]]:
    """Return (method, lineno) for each ``<expr>.<name>(...)`` call."""
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    return [
        (node.func.attr, node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in names
    ]


class TestSingleSanctionedLifecycleCaller:
    """Exactly one production reconciler writes dead-runtime status."""

    def test_sanctioned_caller_files_exist(self):
        # A caller path that rots to a nonexistent file silently widens the guard.
        for files in _SANCTIONED_FACADE_CALLERS.values():
            for f in files:
                assert f.is_file(), f"Sanctioned facade caller missing: {f}"

    def test_facade_defines_every_guarded_method(self):
        # Guarding a method the facade does not define is a dead rule.
        source = _FACADE_DEFINITION_HOME.read_text(encoding="utf-8")
        for name in _SANCTIONED_FACADE_CALLERS:
            assert f"def {name}(" in source, (
                f"{name} is guarded but not defined in {_FACADE_DEFINITION_HOME.name}"
            )

    def test_no_lifecycle_facade_call_outside_sanctioned_callers(self):
        guarded = set(_SANCTIONED_FACADE_CALLERS)
        violations: list[str] = []
        for root in _SCAN_ROOTS:
            if not root.is_dir():
                continue
            for py in _iter_production_files(root):
                if py == _FACADE_DEFINITION_HOME:
                    continue
                for method, lineno in _facade_calls(py, guarded):
                    if py not in _SANCTIONED_FACADE_CALLERS.get(method, set()):
                        rel = py.relative_to(_REPO_ROOT)
                        violations.append(f"{rel}:{lineno}: .{method}()")

        assert not violations, (
            "RuntimeLifecycleStore write called outside its sanctioned caller. "
            "BL-143 AP-2A: exactly one Heavy reconciler converges dead runtimes "
            "to OFF. Route the call through it, or -- if this is a deliberately "
            "new sanctioned caller -- add it to _SANCTIONED_FACADE_CALLERS with "
            "a comment. Offenders:\n" + "\n".join(f"  {v}" for v in violations)
        )

    def test_reconciler_is_the_only_dead_runtime_caller(self):
        """Positive half: the sanctioned caller really does make the call, so
        the guard above cannot pass by the method having no caller at all."""
        hits = _facade_calls(_RECONCILER, {"mark_dead_runtime_off"})
        assert hits, (
            f"{_RECONCILER.name} is sanctioned for mark_dead_runtime_off but "
            "never calls it — the guard would then be vacuous."
        )

    def test_mark_runtime_off_has_no_production_caller(self):
        """Pinned explicitly: the direct-OFF helper must not become a second
        dead-runtime path beside the atomic one."""
        callers: list[str] = []
        for root in _SCAN_ROOTS:
            if not root.is_dir():
                continue
            for py in _iter_production_files(root):
                if py == _FACADE_DEFINITION_HOME:
                    continue
                for _, lineno in _facade_calls(py, {"mark_runtime_off"}):
                    callers.append(f"{py.relative_to(_REPO_ROOT)}:{lineno}")
        assert not callers, (
            "mark_runtime_off gained a production caller: " + ", ".join(callers)
        )

    def test_mark_alive_runtime_running_has_no_production_caller(self):
        """BL-143 AP-2B ships the alive-attach contract WITHOUT a consumer.

        A write to RUNNING is only as trustworthy as the caller's assertion that
        the runtime was observed ALIVE and that the incarnation MATCHES the row.
        Until a caller that establishes both exists, zero is the correct number
        of callers -- and it has to be pinned, or the first careless one lands
        unnoticed.
        """
        callers: list[str] = []
        for root in _SCAN_ROOTS:
            if not root.is_dir():
                continue
            for py in _iter_production_files(root):
                if py == _FACADE_DEFINITION_HOME:
                    continue
                for _, lineno in _facade_calls(py, {"mark_alive_runtime_running"}):
                    callers.append(f"{py.relative_to(_REPO_ROOT)}:{lineno}")
        assert not callers, (
            "mark_alive_runtime_running gained a production caller before its "
            "sanctioned one was declared: " + ", ".join(callers)
        )

    @pytest.mark.parametrize(
        "method", ["mark_alive_runtime_running", "mark_runtime_off"]
    )
    def test_zero_caller_guards_are_not_vacuous(self, tmp_path, method):
        """A "no callers" assertion is worthless if the detector cannot see a
        caller. Plant one and prove it is found."""
        planted = tmp_path / "planted_caller.py"
        planted.write_text(
            f"def go(lifecycle):\n    return lifecycle.{method}('p1')\n",
            encoding="utf-8",
        )
        assert _facade_calls(planted, {method}) == [(method, 2)]

    def test_guarded_methods_cover_both_reconciliation_contracts(self):
        """Both mirror contracts are pinned; neither may drift out of the guard."""
        assert {"mark_dead_runtime_off", "mark_alive_runtime_running"} <= set(
            _SANCTIONED_FACADE_CALLERS
        )
