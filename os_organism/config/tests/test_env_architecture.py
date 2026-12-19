"""Architecture guard for direct production runtime-ENV access."""

from __future__ import annotations

import ast
import builtins
from collections import Counter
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
# The ENV reads they reach are source LOCATIONS and must equal the loader's
# registry rows of reason SOURCE_OVERRIDE; the names come from their code.
LOCATION_RESOLVERS = ("resolve_bundle_root", "resolve_instance_dir")
# Builtins that reach code or names the scan cannot follow; never admitted as a callee.
DYNAMIC_BUILTINS = frozenset({"getattr", "globals", "locals", "vars", "eval", "exec", "compile", "__import__"})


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

    No general analyzer: the known access forms are admitted exactly, every
    other form fails.

    * One read function: the only function holding a direct ENV access, and its
      body is (a docstring and) `return os.environ.get(<own parameter>)` or
      `return os.getenv(<own parameter>)`. It is referenced only as a direct call.
      `os` is imported only as itself; `getenv`/`environ` never bare from `os`.
    * `SOURCE_OVERRIDES` is bound once, by the import from `env_registry`.
    * A read call's single argument is a string literal; a module-level string
      constant bound once (the loader's own, or imported from `env_registry`)
      and not rebound in the calling function; or the key of a loop over
      `SOURCE_OVERRIDES` (bare, `.items()` or `.keys()`) whose body never
      rebinds it -- then every SOURCE_OVERRIDES name.
    * On the location resolvers' path every call is a direct call of a loader
      function (followed), of the read function, of an imported name or of a
      static builtin, or a method call. A loader function referenced any other
      way, and any other callee, fails.
    """
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    def fail(message: str, node: ast.AST) -> AssertionError:
        return AssertionError(f"{message}: {LOADER}:{getattr(node, 'lineno', '?')}")

    def enclosing(node: ast.AST) -> ast.FunctionDef | None:
        while node in parents:
            node = parents[node]
            if isinstance(node, ast.FunctionDef) and functions.get(node.name) is node:
                return node
        return None

    def params(fn: ast.FunctionDef) -> set[str]:
        args = fn.args
        return {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}

    def local_names(fn: ast.FunctionDef | None) -> set[str]:
        if fn is None:
            return set()
        stored = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        return stored | params(fn)

    imported: set[str] = set()
    constants: dict[str, str] = {}
    registry_names: set[str] = set()
    bindings: Counter[str] = Counter(
        n.id for n in ast.walk(tree)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and enclosing(n) is None
    )
    for node in ast.walk(tree):
        # B6a-05: `os` only as itself; its ENV names never imported bare -- in any scope.
        if isinstance(node, ast.Import) and any(a.name == "os" and a.asname for a in node.names):
            raise fail("alias for os", node)
        if isinstance(node, ast.ImportFrom) and node.module == "os" and node.level == 0:
            if any(a.name in ("getenv", "environ") for a in node.names):
                raise fail("ENV name imported from os", node)
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound = (alias.asname or alias.name).split(".")[0]
                imported.add(bound)
                bindings[bound] += 1
        if (
            isinstance(node, ast.ImportFrom)
            and node.level == 1
            and node.module == env_registry.__name__.rsplit(".", 1)[-1]
        ):
            for alias in node.names:
                bound = alias.asname or alias.name
                registry_names.add(bound)
                value = getattr(env_registry, alias.name, None)
                if isinstance(value, str):
                    constants[bound] = value
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    constants[target.id] = node.value.value
    declared = {name for n in ast.walk(tree) if isinstance(n, (ast.Global, ast.Nonlocal)) for name in n.names}
    constants = {k: v for k, v in constants.items() if bindings[k] == 1 and k not in declared}
    overrides_name = "SOURCE_OVERRIDES" if "SOURCE_OVERRIDES" in registry_names else None
    # B6a-06: the loop's SOURCE_OVERRIDES is the registry's, never rebound here.
    if overrides_name is not None:
        rebinds = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Name) and n.id == overrides_name and not isinstance(n.ctx, ast.Load)
        ]
        if rebinds:
            raise fail("SOURCE_OVERRIDES rebound in the loader", rebinds[0])
        if bindings[overrides_name] != 1 or overrides_name in declared:
            raise AssertionError(f"SOURCE_OVERRIDES bound other than once, from the registry: {LOADER}")

    # B6a-01: exactly one read function, holding exactly one direct access.
    holders: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if _is_os_environ(node) or (_is_direct_get(node) and node.func.attr == "getenv"):
            owner = enclosing(node)
            if owner is None:
                raise fail("ENV read outside a function", node)
            holders.setdefault(owner.name, []).append(node)
    if len(holders) != 1:
        lines = sorted(f"{name}:{nodes[0].lineno}" for name, nodes in holders.items())
        raise AssertionError(f"ENV read in {len(holders)} functions, exactly one admitted: {LOADER} {lines}")
    ((reader, sites),) = holders.items()
    if len(sites) != 1:
        raise fail("more than one ENV access in the read function", sites[1])
    site = sites[0]
    call = site if isinstance(site, ast.Call) else parents.get(parents.get(site))
    if not (
        isinstance(call, ast.Call)
        and _is_direct_get(call)
        and len(call.args) == 1
        and not call.keywords
        and isinstance(call.args[0], ast.Name)
        and call.args[0].id in params(functions[reader])
    ):
        raise fail("the read function's ENV access is not keyed by its own parameter", site)
    # B6a-04: its body is (docstring and) the immediate return of that read.
    body = functions[reader].body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        body = body[1:]
    if not (len(body) == 1 and isinstance(body[0], ast.Return) and body[0].value is call):
        raise fail("the read function is not the immediate return of its ENV read", functions[reader])

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == reader and isinstance(node.ctx, ast.Load):
            parent = parents.get(node)
            if not (isinstance(parent, ast.Call) and parent.func is node):
                raise fail("read function referenced other than by a direct call", node)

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

    def resolve(read: ast.Call) -> set[str]:
        arg = read.args[0] if len(read.args) == 1 and not read.keywords else None
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return {arg.value}
        if isinstance(arg, ast.Name):
            node: ast.AST = read
            while node in parents:
                node = parents[node]
                if isinstance(node, ast.For) and loop_key(node) == arg.id:
                    if not iterates_overrides(node):
                        break
                    # B6a-03: the key must reach the read as the loop bound it.
                    for stmt in node.body + node.orelse:
                        for n in ast.walk(stmt):
                            if isinstance(n, ast.Name) and n.id == arg.id and not isinstance(n.ctx, ast.Load):
                                raise fail("SOURCE_OVERRIDES loop key rebound inside the loop", n)
                    return set(SOURCE_OVERRIDES)
            if arg.id in constants and arg.id not in local_names(enclosing(read)):
                return {constants[arg.id]}
        raise fail("unresolved ENV read", read)

    reads: set[str] = set()
    by_function: dict[str, set[str]] = {name: set() for name in functions}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == reader:
            names = resolve(node)
            reads |= names
            owner = enclosing(node)
            if owner is not None:
                by_function[owner.name] |= names

    # B6a-02: follow the resolvers' path; a callee that cannot be followed fails.
    static_builtins = set(dir(builtins)) - DYNAMIC_BUILTINS
    missing = [name for name in LOCATION_RESOLVERS if name not in functions]
    assert not missing, f"{LOADER}: location resolvers not found: {missing}"
    reached: set[str] = set()
    frontier = list(LOCATION_RESOLVERS)
    while frontier:
        name = frontier.pop()
        if name in reached:
            continue
        reached.add(name)
        fn = functions[name]
        local = local_names(fn)
        for node in ast.walk(fn):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in functions:
                parent = parents.get(node)
                if not (isinstance(parent, ast.Call) and parent.func is node):
                    raise fail("loader function referenced other than by a direct call", node)
            if not isinstance(node, ast.Call):
                continue
            callee = node.func
            if isinstance(callee, ast.Name):
                if callee.id in functions and callee.id not in local:
                    frontier.append(callee.id)
                elif callee.id in local:
                    raise fail("call of a local name on the location path", node)
                elif callee.id not in imported and callee.id not in static_builtins:
                    raise fail("unresolved call on the location path", node)
            elif isinstance(callee, ast.Attribute):
                if callee.attr in functions:
                    raise fail("loader function called through an attribute", node)
            else:
                raise fail("unresolved call on the location path", node)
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

    # The bundle root and the instance directory are source LOCATIONS: exactly
    # the loader's SOURCE_OVERRIDE rows back them, a SOURCE_OVERRIDES entry does not.
    source_override_rows = {
        name for (path, name), reason in DIRECT_ENV_REGISTRY.items()
        if path == LOADER and reason is EnvReason.SOURCE_OVERRIDE
    }
    assert location_reads == source_override_rows, (
        f"location reads {sorted(location_reads)} != SOURCE_OVERRIDE rows {sorted(source_override_rows)}"
    )


def test_source_override_reason_is_confined_to_canonical_assembly() -> None:
    assert SOURCE_OVERRIDES
    for (path, _name), reason in DIRECT_ENV_REGISTRY.items():
        if reason is EnvReason.SOURCE_OVERRIDE:
            assert path == "os_organism/config/loader.py"
