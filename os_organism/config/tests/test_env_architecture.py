"""Architecture guard for direct production runtime-ENV access."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from os_organism.config import env_registry
from os_organism.config.env_registry import (
    DIRECT_ENV_REGISTRY,
    SOURCE_OVERRIDES,
    EnvReason,
)

ROOT = Path(__file__).resolve().parents[3]
EXCLUDED = ("/tests/", "/E3/", "/.venv/", "/Z_Archiv/", "/__pycache__/")
LOADER = "os_organism/config/loader.py"
# The loader's public resolvers of the bundle root and the instance directory.
# Every ENV read they reach is a source LOCATION and must be a registry row of
# reason SOURCE_OVERRIDE; the names come from their code, not from this test.
LOCATION_RESOLVERS = ("resolve_bundle_root", "resolve_instance_dir")


def _production_python() -> list[Path]:
    return [
        path
        for path in (ROOT / "os_organism").rglob("*.py")
        if not any(part in path.as_posix() for part in EXCLUDED)
    ]


def _is_os_environ(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
        and node.attr == "environ"
    )


def _is_direct_get(node: ast.AST) -> bool:
    """`os.getenv(...)` or `os.environ.get(...)`."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return False
    base = node.func.value
    if node.func.attr == "getenv":
        return isinstance(base, ast.Name) and base.id == "os"
    return node.func.attr == "get" and _is_os_environ(base)


def _direct_reads(path: Path) -> set[tuple[str, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    relative = path.relative_to(ROOT).as_posix()
    found: set[tuple[str, str]] = set()

    for node in ast.walk(tree):
        if _is_direct_get(node):
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                found.add((relative, node.args[0].value))
            else:
                raise AssertionError(f"dynamic ENV read outside canonical source assembly: {relative}:{node.lineno}")

        if isinstance(node, ast.Subscript):
            if (
                _is_os_environ(node.value)
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
            ):
                found.add((relative, node.slice.value))

        if _is_os_environ(node):
            parent = parents.get(node)
            if isinstance(parent, (ast.Attribute, ast.Subscript)):
                if isinstance(parent, ast.Attribute) and parent.attr == "items":
                    found.add((relative, "ROUTER_*"))
                continue
            found.add((relative, "*"))
    return found


def _loader_reads(path: Path) -> tuple[set[str], set[str]]:
    """`(names the loader reads, names its location resolvers reach)`.

    The loader reads the process ENV through a funnel: a function whose own
    parameter is the key of its one direct read. A funnel call resolves to its
    literal argument, to a module-level string constant (the loader's own, or
    one imported from `env_registry`), or -- as the target of a loop over
    `SOURCE_OVERRIDES` -- to every SOURCE_OVERRIDES name. Any other direct read
    in the loader, and any funnel call that does not resolve, fails.
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    constants: dict[str, str] = {}
    registry_names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == env_registry.__name__.rsplit(".", 1)[-1]:
            for alias in node.names:
                registry_names.add(alias.asname or alias.name)
                value = getattr(env_registry, alias.name, None)
                if isinstance(value, str):
                    constants[alias.asname or alias.name] = value
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
    overrides_name = "SOURCE_OVERRIDES" if "SOURCE_OVERRIDES" in registry_names else None

    def params(fn: ast.FunctionDef) -> set[str]:
        args = fn.args
        return {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}

    funnels: set[str] = set()
    sanctioned: set[ast.AST] = set()
    for name, fn in functions.items():
        for node in ast.walk(fn):
            if _is_direct_get(node) and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in params(fn):
                funnels.add(name)
                sanctioned.update((node, node.func.value))
    assert funnels, f"{LOADER}: no ENV funnel found"

    for node in ast.walk(tree):
        if node in sanctioned:
            continue
        if _is_os_environ(node) or (_is_direct_get(node) and node.func.attr == "getenv"):
            raise AssertionError(f"ENV read not resolved through the funnel: {LOADER}:{node.lineno}")

    def enclosing(node: ast.AST) -> ast.FunctionDef | None:
        while node in parents:
            node = parents[node]
            if isinstance(node, ast.FunctionDef) and node.name in functions and functions[node.name] is node:
                return node
        return None

    def local_names(fn: ast.FunctionDef | None) -> set[str]:
        if fn is None:
            return set()
        stored = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        return stored | params(fn)

    def iterates_overrides(loop: ast.For) -> bool:
        it = loop.iter
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr in ("items", "keys"):
            it = it.func.value
        return overrides_name is not None and isinstance(it, ast.Name) and it.id == overrides_name

    def loop_key(loop: ast.For) -> str | None:
        target = loop.target
        if isinstance(target, ast.Tuple) and target.elts:
            target = target.elts[0]
        return target.id if isinstance(target, ast.Name) else None

    def resolve(call: ast.Call) -> set[str]:
        arg = call.args[0] if len(call.args) == 1 and not call.keywords else None
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return {arg.value}
        if isinstance(arg, ast.Name):
            node: ast.AST = call
            while node in parents:
                node = parents[node]
                if isinstance(node, ast.For) and loop_key(node) == arg.id:
                    if iterates_overrides(node):
                        return set(SOURCE_OVERRIDES)
                    break
            if arg.id in constants and arg.id not in local_names(enclosing(call)):
                return {constants[arg.id]}
        raise AssertionError(f"unresolved ENV read: {LOADER}:{call.lineno}")

    reads: set[str] = set()
    by_function: dict[str, set[str]] = {name: set() for name in functions}
    calls: dict[str, set[str]] = {name: set() for name in functions}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        owner = enclosing(node)
        if node.func.id in funnels:
            names = resolve(node)
            reads |= names
            if owner is not None:
                by_function[owner.name] |= names
        elif owner is not None and node.func.id in functions:
            calls[owner.name].add(node.func.id)

    missing = [name for name in LOCATION_RESOLVERS if name not in functions]
    assert not missing, f"{LOADER}: location resolvers not found: {missing}"
    reached, frontier = set(), list(LOCATION_RESOLVERS)
    while frontier:
        name = frontier.pop()
        if name not in reached:
            reached.add(name)
            frontier.extend(calls[name])
    location = set().union(*(by_function[name] for name in reached))
    return reads, location


@pytest.mark.os_organism_proof("config.direct_env_registration.oracle")
def test_every_direct_production_env_read_is_registered() -> None:
    discovered: set[tuple[str, str]] = set()
    loader_path = ROOT / LOADER
    for path in _production_python():
        if path == loader_path:
            continue
        discovered.update(_direct_reads(path))

    loader_reads, location_reads = _loader_reads(loader_path)
    discovered.update((LOADER, name) for name in loader_reads)
    registered = set(DIRECT_ENV_REGISTRY) | {(LOADER, name) for name in SOURCE_OVERRIDES}
    assert discovered == registered

    # The bundle root and the instance directory are source LOCATIONS: a
    # SOURCE_OVERRIDES entry does not back them, only a SOURCE_OVERRIDE row.
    unbacked = {
        name for name in location_reads
        if DIRECT_ENV_REGISTRY.get((LOADER, name)) is not EnvReason.SOURCE_OVERRIDE
    }
    assert not unbacked, f"location reads without a SOURCE_OVERRIDE registry row: {sorted(unbacked)}"


def test_source_override_reason_is_confined_to_canonical_assembly() -> None:
    assert SOURCE_OVERRIDES
    for (path, _name), reason in DIRECT_ENV_REGISTRY.items():
        if reason is EnvReason.SOURCE_OVERRIDE:
            assert path == "os_organism/config/loader.py"
