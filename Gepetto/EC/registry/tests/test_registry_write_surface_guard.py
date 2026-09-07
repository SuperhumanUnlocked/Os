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
  - update_runtime_bounds is self-validating for its own field set, but the
    Assessment-Center-owned bounds it writes are all generator-relevant, so
    it gained a RegistryTooling facade in BL-050 AP-3 (merged-row validation,
    pre-backup, snapshot + reconcile hooks). The facade is its only origin.

The guard flags any call to a raw method, ON A RECEIVER THAT RESOLVES TO A
`RegistryStore`, from a file outside that method's origin set. Receiver
resolution (BL-050 AP-X) is what separates `store.update_instance(...)` from
`tooling.update_instance(...)`: the two carry the same method name and opposite
contracts, and while the scan matched names alone every facade caller had to be
allowlisted -- which sanctioned its future raw calls too.

Resolution is positive and small: a parameter annotated `RegistryStore`, a
direct `RegistryStore(...)`, and `self.<attr>` assigned from either. Anything
that resolves to neither a store nor a known facade is reported as UNRESOLVED
and fails the guard, so the rule stays fail-closed rather than quietly ignoring
what it cannot read. SSOT for the method names is RAW_WRITE_METHODS in store.py;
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
_LIFECYCLE = _REGISTRY / "runtime_lifecycle_store.py"
# BL-050 AP-X: `manifest_ingest.py` and `cli.py` are NO LONGER listed.
# Neither ever held a RegistryStore -- both read via `tooling.get_instance`
# and write via `tooling.update_instance` -- but while the scan matched on
# the method name alone, a facade call was indistinguishable from a raw one
# and the files had to be allowlisted to keep the guard green. Allowlisting
# a file that makes no raw write is the failure mode this guard exists to
# prevent, applied to the guard itself: it silently sanctioned every future
# raw call from those files too. The scan now resolves the receiver, so the
# entries could go, and the surface the guard actually protects got smaller.

_SANCTIONED_WRITE_ORIGINS: dict[str, set[Path]] = {
    # Facade-backed: validated CRUD via RegistryTooling.
    "add_instance": {_TOOLING},
    "update_instance": {_TOOLING},
    "delete_instance": {_TOOLING},
    # Facade-backed: S2 lifecycle via RuntimeLifecycleStore.
    "update_status": {_LIFECYCLE},
    "reconcile_dead_runtime_to_off": {_LIFECYCLE},
    "reconcile_alive_runtime_to_running": {_LIFECYCLE},
    # BL-050 AP-3 WO-3-B1b: the tripwire fired as designed and is now a real
    # rule. `RegistryTooling.update_runtime_bounds` is the sanctioned origin
    # and the only one: all five bounds columns are generator-relevant, so a
    # direct call bypasses the merged-row validation, the pre-backup and --
    # the reason this WO exists -- the reconcile trigger, leaving a device
    # serving a profile whose ceilings moved underneath it. The raw writer
    # stays self-validating for its own field set; that was never the part
    # the facade adds.
    "update_runtime_bounds": {_TOOLING},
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


_STORE_TYPE = "RegistryStore"


def _annotation_names(node) -> set[str]:
    """Every bare name mentioned in an annotation, incl. string annotations.

    `Optional[RegistryStore]`, `"RegistryStore"` and `RegistryStore | None`
    must all resolve, so the annotation is flattened to the set of identifiers
    it mentions rather than pattern-matched shape by shape.
    """
    if node is None:
        return set()
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return set()
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _is_store_expr(node) -> bool:
    """`RegistryStore(...)` — a store produced right here."""
    return (
        isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == _STORE_TYPE)
            or (isinstance(node.func, ast.Attribute) and node.func.attr == _STORE_TYPE)
        )
    )


def _store_bindings(tree: ast.AST) -> tuple[set[str], set[str]]:
    """Names and `self.<attr>` slots that provably hold a `RegistryStore`.

    Three sources, which is what the live code actually uses:
      * a parameter annotated `RegistryStore` (tooling and the lifecycle store
        both take one),
      * `<name> = RegistryStore(...)` — direct construction,
      * `self.<attr> = <one of the above>` — the store kept on an instance.

    Deliberately *positive*: a receiver is only called raw if it resolves to a
    store. Unresolved receivers are handled by the caller, which reports them
    rather than assuming either way.
    """
    names: set[str] = set()
    attrs: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs]:
                if _STORE_TYPE in _annotation_names(arg.annotation):
                    names.add(arg.arg)
        elif isinstance(node, ast.AnnAssign):
            if _STORE_TYPE in _annotation_names(node.annotation):
                if isinstance(node.target, ast.Name):
                    names.add(node.target.id)
                elif _is_self_attr(node.target):
                    attrs.add(node.target.attr)

    # Two passes over assignments so `self._store = store` resolves regardless
    # of whether the parameter was seen first.
    for _ in range(2):
        for node in ast.walk(tree):
            if not isinstance(node, ast.Assign):
                continue
            rhs_is_store = (
                _is_store_expr(node.value)
                or (isinstance(node.value, ast.Name) and node.value.id in names)
                or (_is_self_attr(node.value) and node.value.attr in attrs)
            )
            if not rhs_is_store:
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
                elif _is_self_attr(target):
                    attrs.add(target.attr)

    return names, attrs


def _is_self_attr(node) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _raw_write_calls(py_file: Path) -> list[tuple[str, int]]:
    """Return (method, lineno) for each call that is a RAW store write.

    Matches ``<receiver>.<name>(...)`` where <name> is in RAW_WRITE_METHODS
    **and the receiver resolves to a `RegistryStore`**. A facade call —
    `tooling.update_instance(...)` — carries the same method name and is not a
    raw write; before BL-050 AP-X this scan could not tell the two apart and
    had to allowlist whole files that never touch a `RegistryStore` at all.
    """
    calls, _ = _classify_write_calls(py_file)
    return calls


def _classify_write_calls(py_file: Path) -> tuple[list[tuple[str, int]], list[str]]:
    """(raw calls, unresolved receivers) for one file.

    The second half is what keeps the positive rule fail-closed: a receiver
    that resolves to neither a store nor a known facade is *reported*, never
    assumed benign. A guard that silently ignored what it could not classify
    would weaken every time the code got harder to read.
    """
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    names, attrs = _store_bindings(tree)
    facades = _facade_bindings(tree)

    raw: list[tuple[str, int]] = []
    unresolved: list[str] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in RAW_WRITE_METHODS
        ):
            continue
        recv = node.func.value
        if (isinstance(recv, ast.Name) and recv.id in names) or (
            _is_self_attr(recv) and recv.attr in attrs
        ):
            raw.append((node.func.attr, node.lineno))
        elif (isinstance(recv, ast.Name) and recv.id in facades) or (
            _is_self_attr(recv) and recv.attr in facades
        ):
            continue  # facade call: RegistryTooling / RuntimeLifecycleStore
        else:
            unresolved.append(
                f"{py_file.name}:{node.lineno}: "
                f"{ast.unparse(recv)}.{node.func.attr}()"
            )
    return raw, unresolved


_FACADE_TYPES = {"RegistryTooling", "RuntimeLifecycleStore"}
# Factories whose return value is a facade. `cli._write_tooling` builds a
# RegistryTooling with the hooks wired; naming it here is narrower than
# exempting the file, which is what the name-based scan had to do.
_FACADE_FACTORIES = {"_write_tooling"}


def _facade_bindings(tree: ast.AST) -> set[str]:
    """Names / `self.<attr>` slots holding a validated facade, not a store."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs]:
                if _annotation_names(arg.annotation) & _FACADE_TYPES:
                    out.add(arg.arg)
                # `tooling: Any` in manifest_ingest: the name states the role
                # where the annotation cannot. Accepted only for a parameter
                # literally named `tooling`, so it cannot spread to a store.
                elif arg.arg == "tooling":
                    out.add(arg.arg)
        elif isinstance(node, ast.Assign):
            value = node.value
            is_facade = (
                isinstance(value, ast.Call)
                and (
                    (isinstance(value.func, ast.Name)
                     and (value.func.id in _FACADE_TYPES
                          or value.func.id in _FACADE_FACTORIES))
                    or (isinstance(value.func, ast.Attribute)
                        and (value.func.attr in _FACADE_TYPES
                             or value.func.attr in _FACADE_FACTORIES))
                )
            )
            if not is_facade:
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out.add(target.id)
                elif _is_self_attr(target):
                    out.add(target.attr)
    return out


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

    def test_bounds_facade_really_calls_the_raw_writer(self):
        """Positive half. `update_runtime_bounds: {_TOOLING}` is only a rule
        if tooling.py actually makes the call -- a facade that stopped
        delegating would leave a guard passing over a method with no
        production caller at all, which is what the old empty set meant."""
        hits = _raw_write_calls(_TOOLING)
        assert any(method == "update_runtime_bounds" for method, _ in hits), (
            f"{_TOOLING.name} is the sanctioned origin for update_runtime_bounds "
            "but never calls it -- the guard would then be vacuous."
        )

    def test_every_receiver_in_the_scan_resolves(self):
        """Fail-closed half of receiver resolution.

        A raw-method call whose receiver resolves to neither a store nor a
        known facade is not benign-by-default -- it is a receiver this guard
        cannot read, and a guard that ignored those would weaken silently every
        time the code got harder to follow. If this fires, either annotate the
        receiver or teach `_facade_bindings` the new shape; do not delete the
        assertion.
        """
        unresolved: list[str] = []
        for root in _SCAN_ROOTS:
            if not root.is_dir():
                continue
            for py in _iter_production_files(root):
                if py == _DEFINITION_HOME:
                    continue
                unresolved.extend(_classify_write_calls(py)[1])
        assert not unresolved, (
            "Raw-write method called on a receiver whose type this guard "
            "cannot resolve:\n" + "\n".join(f"  {u}" for u in unresolved)
        )

    def test_the_scan_still_sees_the_known_raw_writes(self):
        """Non-vacuity. Receiver resolution is the load-bearing part now, so a
        silent regression in it would empty the scan and leave every test in
        this class passing over nothing. The two production files that DO hold
        a `RegistryStore` must keep showing up."""
        assert _raw_write_calls(_TOOLING), (
            "tooling.py holds the store and writes through it; an empty scan "
            "means receiver resolution broke, not that the calls went away."
        )
        assert _raw_write_calls(_LIFECYCLE), (
            "runtime_lifecycle_store.py holds the store and writes through it."
        )

    def test_a_planted_raw_call_is_caught_despite_the_facade_name(self, tmp_path):
        """The case F2 named: same method name, opposite contract.

        Both modules below call `.update_instance(...)`. One receiver is a
        `RegistryStore` and bypasses every validation the facade adds; the
        other is a `RegistryTooling`. A name-based scan cannot tell them apart
        and had to allowlist the file — which is exactly how a real raw call
        would have slipped through afterwards.
        """
        raw = tmp_path / "planted_raw.py"
        raw.write_text(
            "from Gepetto.EC.registry.store import RegistryStore\n"
            "def go():\n"
            # named like a facade, is a store
            "    tooling = RegistryStore()\n"
            "    tooling.update_instance('x', {})\n",
            encoding="utf-8",
        )
        calls, unresolved = _classify_write_calls(raw)
        assert ("update_instance", 4) in calls, (
            "a RegistryStore call must be caught even when the variable is "
            f"named `tooling` (calls={calls}, unresolved={unresolved})"
        )

        facade = tmp_path / "planted_facade.py"
        facade.write_text(
            "from Gepetto.EC.registry.tooling import RegistryTooling\n"
            "def go(store):\n"
            # named like a store, is a facade
            "    store = RegistryTooling(store)\n"
            "    store.update_instance('x', {})\n",
            encoding="utf-8",
        )
        calls, unresolved = _classify_write_calls(facade)
        assert calls == [] and unresolved == [], (
            "a RegistryTooling call is not a raw write even when the variable "
            f"is named `store` (calls={calls}, unresolved={unresolved})"
        )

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
        """A resolvable store receiver is a raw write."""
        f = tmp_path / "victim.py"
        f.write_text(
            "def go(store: RegistryStore):\n"
            "    store.add_instance(inst)\n",
            encoding="utf-8",
        )
        assert _raw_write_calls(f) == [("add_instance", 2)]

    def test_detects_distinctive_mutator(self, tmp_path):
        f = tmp_path / "victim.py"
        f.write_text(
            "def go():\n"
            "    s = RegistryStore()\n"
            "    s.update_runtime_bounds(pid, context_ui_max=1)\n",
            encoding="utf-8",
        )
        assert _raw_write_calls(f) == [("update_runtime_bounds", 3)]

    def test_a_bare_receiver_is_unresolved_not_ignored(self, tmp_path):
        """The fail-closed edge. `s.add_instance(...)` with no binding in
        sight is not a raw write and not a facade call -- it is a receiver the
        guard cannot read, and it must surface as such rather than vanish."""
        f = tmp_path / "victim.py"
        f.write_text("s.add_instance(inst)\n", encoding="utf-8")
        calls, unresolved = _classify_write_calls(f)
        assert calls == []
        assert len(unresolved) == 1 and "add_instance" in unresolved[0]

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
_RUNTIME_MANAGER = (
    _REPO_ROOT / "Gepetto" / "EC" / "router" / "core" / "runtime_manager.py"
)

_SANCTIONED_FACADE_CALLERS: dict[str, set[Path]] = {
    "mark_dead_runtime_off": {_RECONCILER},
    # BL-143 AP-2B WO-6a: the startup attach path in RuntimeManager is the one
    # sanctioned caller. It asserts verified ALIVE + MATCH from the startup
    # reconciliation results before it writes, and commits before it publishes.
    # A second caller would be a second writer to RUNNING on facts nobody
    # cross-checked, which is exactly what this pin exists to stop.
    "mark_alive_runtime_running": {_RUNTIME_MANAGER},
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

    def test_runtime_manager_is_the_only_alive_attach_caller(self):
        """Positive half: the sanctioned attach path really does make the call,
        so the origin guard above cannot pass vacuously."""
        hits = _facade_calls(_RUNTIME_MANAGER, {"mark_alive_runtime_running"})
        assert hits, (
            f"{_RUNTIME_MANAGER.name} is sanctioned for mark_alive_runtime_running "
            "but never calls it -- the guard would then be vacuous."
        )

    @pytest.mark.parametrize("method", ["mark_runtime_off"])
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
