"""The Python language adapter of the source analysis (BL-207 AP-3).

One run answers one job file of the Observer's Guard: what the target files
declare, import, inherit, call, override, request as fixtures and patch, and
where every name comes from (its origin). The syntax and every site come from
`ast`; from L3 on the analyzer the job names (ty) is asked about the same bytes
in one session per context. Every source byte comes from the job; nothing of
the candidate is imported or executed, and no test is collected. The package
contract, the rules and their limits are in the Observer FACT_SHEET, *Python
adapter*.

Usage: adapter.py <job file> | adapter.py --version
"""

import ast
import builtins
import contextlib
import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

ID = "python"
VERSION = "6"
PROTOCOL_VERSION = 4
METHOD = "ast"
MARKER = "__init__.py"
# What makes a name a module of an environment, in the finder's order.
SUFFIXES = (".pyd", ".py", ".pyw", ".pyc")


class Installed(NamedTuple):
    """The file of an environment a module name ends at."""

    root: str
    path: str


@dataclass(frozen=True)
class Environment:
    """What the Guard read of the environment a context runs in: the files of
    each lookup root, in order. `open`: why no external origin follows."""

    name: str
    open: str | None = None
    builtins: frozenset[str] = frozenset()
    roots: Sequence[tuple[str, frozenset[str]]] = ()
    # Its own directories of installed packages, and its Python: what ty gets.
    places: Sequence[str] = ()
    python: str | None = None

    def provider(self, module: str) -> Installed | str:
        """Where `module` is found when the candidate does not have it, or why
        that is not established. The first root with a regular module of the
        outermost name decides."""
        if self.open is not None:
            return f"the {self.name} environment: {self.open}"
        path = module.replace(".", "/")
        outermost = path.partition("/")[0]
        for root, files in self.roots:
            if entry(files, outermost) is None:
                continue
            found = entry(files, path)
            if found is None:
                return "only a stub, which proves no module" if stub(files, path) else "its package has no such file"
            packages = [path[:at] for at, letter in enumerate(path) if letter == "/"]
            if all((entry(files, package) or "").startswith(f"{package}/__init__") for package in packages):
                return Installed(root, found)
            return "a part of its package has no marker"
        if any(stub(files, outermost) for _, files in self.roots):
            return "only a stub, which proves no module"
        return "no module of the environment has this name"


def entry(files: frozenset[str], path: str) -> str | None:
    named = [f"{path}{place}{suffix}" for place in ("/__init__", "") for suffix in SUFFIXES]
    return next((name for name in named if name in files), None)


def stub(files: frozenset[str], path: str) -> bool:
    return f"{path}/__init__.pyi" in files or f"{path}.pyi" in files


@dataclass(frozen=True)
class Context:
    """What the names of one resolution context are looked up in: the Python
    files it can see (of most only the name is known) and the lookup roots.
    `launch`: they are those of a known command, in its order."""

    sources: Mapping[str, bytes | None]
    roots: Sequence[str] = ("",)
    launch: bool = False
    environment: Environment | None = None

    def found(self, root: str, parts: list[str]) -> list[str]:
        """The files `parts` can name below `root`; none below a plain module."""
        base = root
        for part in parts[:-1]:
            base = joined(base, part)
            if f"{base}.py" in self.sources and f"{base}/{MARKER}" not in self.sources:
                return []
        base = joined(base, parts[-1])
        return [path for path in (f"{base}/{MARKER}", f"{base}.py") if path in self.sources]

    def lookup_roots(self, path: str) -> list[str]:
        """Where an absolute import of `path` can start: the context's roots
        and, unless a command fixes them, the first directory above the file
        that is no package."""
        if self.launch:
            return list(self.roots)
        directory = parent(path)
        while directory and f"{directory}/{MARKER}" in self.sources:
            directory = parent(directory)
        return sorted({*self.roots, directory})

    def located(self, path: str, parts: list[str]) -> list[str]:
        """The files an absolute `parts` in `path` can name. Where the order of
        the roots is known, the first that has the outermost name decides; a
        directory without a marker only when none has."""
        found = [self.found(root, parts) for root in self.lookup_roots(path)]
        if self.launch:
            own = [self.found(root, parts[:1]) for root in self.roots]
            decided = [inside for inside, outer in zip(found, own, strict=True) if outer]
            return decided[0] if decided else next(filter(None, found), [])
        return [name for names in found for name in names]

    def outside(self, path: str, module: str) -> dict:
        """The origin of an absolute `module` the candidate does not have."""
        if any(self.found(root, module.split(".")[:1]) for root in self.lookup_roots(path)):
            return uncertain("the candidate has its outermost module, and not this one")
        if self.environment is None:
            return uncertain("its context has no environment")
        if self.environment.open is None and module in self.environment.builtins:
            return {"origin": "EXTERNAL", "proof": {"builtin": {"environment": self.environment.name}}}
        found = self.environment.provider(module)
        if isinstance(found, str):
            return uncertain(found)
        proof = {"environment": self.environment.name, "root": found.root, "path": found.path}
        return {"origin": "EXTERNAL", "proof": {"external": proof}}


def uncertain(reason: str) -> dict:
    return {"origin": "UNKNOWN", "proof": {"uncertain": {"reason": reason}}}


def internal(path: str, target: str | None = None) -> dict:
    return {"origin": "INTERNAL", "target": target or key(path), "proof": {"candidate": {"path": path}}}


@dataclass(frozen=True)
class Source:
    """One parsed target. The tree is dropped with it."""

    path: str
    tree: ast.Module
    context: Context


@dataclass
class Facts:
    edges: list[dict] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    gaps: list[dict] = field(default_factory=list)
    origins: list[dict] = field(default_factory=list)
    nodes: list[dict] = field(default_factory=list)
    # How many references each place has of a relation.
    places: dict[tuple, int] = field(default_factory=dict)

    def refer(self, source: Source, site: "Site", alternatives: Sequence[dict]) -> None:
        """State where the target of one reference comes from."""
        place = (site.relation, *site.span.values())
        known = self.places.get(place, 0)
        self.places[place] = known + 1
        self.origins.append({
            "source": site.source or key(source.path),
            "relation": site.relation,
            "span": site.span,
            "discriminator": known,
            "alternatives": [
                {
                    "condition": None,
                    "expression": site.expression,
                    "module": site.module,
                    "target": None,
                    "rule": "module lookup" if site.module else site.rule,
                    **alternative,
                }
                for alternative in alternatives
            ],
        })

    def record(self, span: dict[str, int], method: str, exact: bool = False) -> int:
        self.evidence.append({
            "span": span,
            "analyzer": ID,
            "analyzer_version": VERSION,
            "confidence": "EXACT" if exact else "INFERRED",
            "method": method,
        })
        return len(self.evidence) - 1

    def edge(
        self, source: Source, site: "Site", target: str, path: str, evidence: Sequence[int], under: Sequence[str] = ()
    ) -> None:
        """A link to the node `target` of the file `path`; its origin is stated
        apart."""
        self.edges.append({
            "source": site.source or key(source.path),
            "relation": site.relation,
            "target": target,
            "target_path": path,
            "conditions": [*site.conditions, *under],
            "expression": site.expression,
            "evidence": list(evidence),
        })

    def link(self, source: Source, target: str, site: "Site", exact: bool) -> None:
        self.refer(source, site, [internal(target)])
        self.edge(source, site, key(target), target, [self.record(site.span, METHOD, exact)])

    def gap(self, source: Source, site: "Site", why: str, candidates: Iterable[str] = (), partial: bool = False) -> None:
        self.gaps.append({
            "code": "PARTIAL_TARGET" if partial else "UNRESOLVED",
            "path": source.path,
            "detail": why,
            "analyzer": ID,
            "candidates": sorted(set(candidates)),
            "expression": site.expression,
            "relation": site.relation,
            "span": site.span,
        })

    def open_end(
        self, source: Source, site: "Site", why: str, candidates: Sequence[str] = (), origins: Sequence[dict] = ()
    ) -> None:
        """A reference without one target. Without `origins` of its own it is
        one of the `candidates`, or as open as its target."""
        self.refer(source, site, origins or [internal(path) for path in candidates] or [uncertain(why)])
        self.gap(source, site, why, candidates)


@dataclass(frozen=True)
class Site:
    expression: str
    span: dict[str, int]
    conditions: tuple[str, ...]
    # The absolute name it is looked up by; none of a relative one.
    module: str | None = None
    relation: str = "IMPORTS"
    # The node it is in; none for the file itself.
    source: str | None = None
    rule: str = "relative import"


def key(path: str) -> str:
    return f"Os:{path}"


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def joined(base: str, name: str) -> str:
    return f"{base}/{name}" if base else name


def span(node: ast.stmt | ast.alias | ast.expr | ast.arg) -> dict[str, int]:
    """Lines and columns from 1, the end exclusive; a column counts UTF-8 bytes."""
    end_line, end_column = node.end_lineno, node.end_col_offset
    assert end_line is not None and end_column is not None, "parsed nodes have an end"
    return {
        "start_line": node.lineno,
        "start_column": node.col_offset + 1,
        "end_line": end_line,
        "end_column": end_column + 1,
    }


# --- the import extractor ----------------------------------------------------


def import_sites(tree: ast.Module) -> Iterator[tuple[ast.Import | ast.ImportFrom, tuple[str, ...]]]:
    """Every import statement with the conditions written around it."""
    pending: list[tuple[ast.AST, tuple[str, ...]]] = [(tree, ())]
    while pending:
        node, around = pending.pop()
        if isinstance(node, ast.Import | ast.ImportFrom):
            yield node, around
            continue
        for name, value in ast.iter_fields(node):
            inner = around + condition(node, name)
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.stmt | ast.excepthandler | ast.match_case):
                    pending.append((child, inner))


def condition(node: ast.AST, part: str) -> tuple[str, ...]:
    """What must happen for the statements in `part` of `node` to run."""
    match node, part:
        case ast.If(), "body":
            return (f"if {ast.unparse(node.test)}",)
        case ast.If(), "orelse":
            return (f"if not ({ast.unparse(node.test)})",)
        case ast.Try() | ast.TryStar(), "body" | "orelse":
            return ("try",)
        case ast.ExceptHandler(), "body":
            return (f"except {ast.unparse(node.type)}" if node.type else "except",)
        case ast.FunctionDef() | ast.AsyncFunctionDef(), "body":
            return (f"call {node.name}",)
        case (ast.For() | ast.AsyncFor() | ast.While() | ast.match_case()), "body" | "orelse":
            return (type(node).__name__.lower(),)
    return ()


NOWHERE = "no module of the candidate at the lookup roots"
STAR = "`*` of a package can load submodules"
RIVAL = "the standard library has a module of this name too"


def imports(source: Source, facts: Facts) -> None:
    for node, conditions in import_sites(source.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                site = Site(f"import {ast.unparse(alias)}", span(alias), conditions, alias.name)
                absolute(source, facts, site, alias.name.split("."))
        else:
            from_import(source, facts, node, conditions)


def absolute(source: Source, facts: Facts, site: Site, parts: list[str]) -> str | None:
    """Link an absolute module name if exactly one file can be meant."""
    found = source.context.located(source.path, parts)
    if not found:
        outside = source.context.outside(source.path, ".".join(parts))
        facts.open_end(source, site, NOWHERE, origins=[outside])
    elif len(found) > 1:
        facts.open_end(source, site, "more than one module of the candidate has this name", sorted(found))
    elif parts[0] in sys.stdlib_module_names:
        facts.open_end(source, site, RIVAL, found, [uncertain(RIVAL)])
    else:
        facts.link(source, found[0], site, exact=False)
        return found[0]
    return None


def from_import(source: Source, facts: Facts, node: ast.ImportFrom, conditions: tuple[str, ...]) -> None:
    """Link the module after `from`, and each name that can only be a submodule."""
    context, relative = source.context, bool(node.level)
    site = Site(ast.unparse(node), span(node), conditions, None if relative else node.module)
    parts = node.module.split(".") if node.module else []
    base = parent(source.path)
    for _ in range(node.level - 1):
        if not base:
            facts.open_end(source, site, "the relative import leaves the repository")
            return
        base = parent(base)

    def named_in(package: list[str]) -> list[str]:
        return context.found(base, package) if relative else context.located(source.path, package)

    def submodules(inside: Callable[[str], list[str]]) -> Iterator[tuple[Site, str, list[str]]]:
        for alias in node.names:
            if alias.name != "*":
                expression = f"from {'.' * node.level}{node.module or ''} import {ast.unparse(alias)}"
                module = None if relative else f"{node.module}.{alias.name}"
                named = Site(expression, span(alias), conditions, module)
                yield named, alias.name, inside(alias.name)

    if parts:
        found = named_in(parts)
    else:
        found = [path for path in [joined(base, MARKER)] if path in context.sources]
    if len(found) > 1:
        facts.open_end(source, site, "more than one module of the candidate has this name", sorted(found))
    elif found and not relative and parts[0] in sys.stdlib_module_names:
        facts.open_end(source, site, RIVAL, found, [uncertain(RIVAL)])
    elif found:
        provider = found[0]
        facts.link(source, provider, site, exact=relative)
        if provider.rpartition("/")[2] != MARKER:
            return
        if any(alias.name == "*" for alias in node.names):
            facts.open_end(source, site, STAR)
        for named, name, inside in submodules(lambda name: context.found(parent(provider), [name])):
            if len(inside) == 1 and not may_define(context.sources[provider] or b"", name):
                facts.link(source, inside[0], named, exact=relative)
            elif inside:
                either = [{**internal(provider), "module": site.module}, *map(internal, inside)]
                why = "a submodule, or a name the package defines"
                facts.open_end(source, named, why, sorted({provider, *inside}), either)
    else:
        # A directory without a marker is a namespace package: it has no file
        # of its own, and its names can only be submodules.
        inside = list(submodules(lambda name: named_in([*parts, name])))
        known = relative or parts[0] not in sys.stdlib_module_names
        if known and len(inside) == len(node.names) and all(len(paths) == 1 for _, _, paths in inside):
            for named, _, paths in inside:
                facts.link(source, paths[0], named, exact=relative)
        else:
            outside = [] if relative else [context.outside(source.path, ".".join(parts))]
            facts.open_end(source, site, NOWHERE, origins=outside)


def may_define(marker: bytes, name: str) -> bool:
    """Whether a package's own code could bind `name`, which then hides the
    submodule: it mentions the name, imports `*` or answers unknown names."""
    text = marker.decode("utf-8", "replace")
    return bool(re.search(rf"\b(?:{re.escape(name)}|__getattr__|globals|setattr)\b|import\s*\*", text))


# --- what a source declares and where it refers to something -------------------


Names = dict[str, list["Binding"]]
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)
# Calls that can patch or request by name: their arguments are kept.
PATCHERS = {"setattr", "delattr", "setitem", "delitem", "patch", "object", "dict", "multiple"}


class Binding(NamedTuple):
    """One way a name gets its value: a `Declared`, a module (`import`), a
    name of one (`from`), or anything else (`other`)."""

    kind: str
    value: object = None


@dataclass(eq=False)
class Scope:
    """The names of a file, a class or a function."""

    parent: "Scope | None" = None
    of_class: bool = False
    names: Names = field(default_factory=dict)
    outer: set[str] = field(default_factory=set)
    # `pytestmark` of a file or a class.
    marks: list[ast.expr] = field(default_factory=list)
    # Variables that hold pytest's MonkeyPatch.
    patchers: set[str] = field(default_factory=set)

    def bind(self, name: str, binding: Binding) -> None:
        known = self.names.setdefault(name, [])
        if binding not in known:
            known.append(binding)


@dataclass(eq=False)
class Declared:
    """A class or a function of a file."""

    path: str
    name: str
    kind: str
    native: str
    key: str
    # Of its name: the line from 1, the column in bytes from 0.
    at: tuple[int, int]
    parent: "Declared | None"
    scope: Scope
    decorators: Sequence[ast.expr]
    bases: Sequence[ast.expr] = ()
    # Parameters by name, and whether each has a default.
    arguments: Sequence[tuple[ast.arg, bool]] = ()
    # Calls whose callee is a parameter, and what `return` names.
    handed: list[ast.Call] = field(default_factory=list)
    returned: list[ast.expr | None] = field(default_factory=list)
    assigned: dict[str, list[ast.expr]] = field(default_factory=dict)
    # What a loop variable runs over.
    loops: dict[str, list[ast.expr]] = field(default_factory=dict)

    def node(self) -> dict:
        return {"key": self.key, "kind": self.kind, "name": self.name, "native_kind": self.native}

    def member(self, name: str) -> "Declared | None":
        return last([known.value for known in self.scope.names.get(name, []) if isinstance(known.value, Declared)])

    @property
    def is_class(self) -> bool:
        return self.kind == "CLASS"


class Spot(NamedTuple):
    """One place in a file that refers to something."""

    owner: Declared | None
    scope: Scope
    conditions: tuple[str, ...]
    expression: ast.expr
    # The whole call, where its arguments matter.
    call: ast.Call | None = None


@dataclass
class Module:
    """What the bytes of one file say. No tree is kept but the expressions
    some rule reads again."""

    path: str
    lines: list[bytes]
    scope: Scope = field(default_factory=Scope)
    declared: list[Declared] = field(default_factory=list)
    calls: list[Spot] = field(default_factory=list)
    # `getfixturevalue(...)`.
    requests: list[Spot] = field(default_factory=list)
    patches: list[Spot] = field(default_factory=list)
    # Modules of `from m import *`, and `pytest_plugins`.
    stars: list[tuple[int, str | None]] = field(default_factory=list)
    plugins: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.places: dict[tuple[int, int], Declared] = {}

    def text(self, node: ast.expr | ast.arg) -> str:
        first, start, end = node.lineno - 1, node.col_offset, node.end_col_offset
        lines = self.lines[first : node.end_lineno]
        if len(lines) == 1:
            found = lines[0][start:end]
        else:
            found = b" ".join([lines[0][start:], *lines[1:-1], lines[-1][:end]])
        return " ".join(found.decode("utf-8", "replace").split())


def last(found: Sequence[Declared]) -> Declared | None:
    """The one of several definitions of a name that counts: the one an
    `@overload` is written for, else none."""
    real = [known for known in found if not overloaded(known)] or list(found)
    return real[0] if len(real) == 1 else None


def overloaded(declared: Declared) -> bool:
    return any(ast.unparse(one).rpartition(".")[2] == "overload" for one in declared.decorators)


def name_place(lines: list[bytes], node: ast.stmt) -> tuple[int, int]:
    line = lines[node.lineno - 1]
    found = re.compile(rb"(?:async\s+def|def|class)\s+").match(line, node.col_offset)
    return node.lineno, found.end() if found else node.col_offset


def survey(path: str, content: bytes, tree: ast.Module) -> Module:
    """Everything the rules below need of `tree`, in source order."""
    module = Module(path, content.removeprefix(b"\xef\xbb\xbf").split(b"\n"))
    counted: dict[str, int] = {}
    pending: list[tuple[ast.AST, Declared | None, Scope, tuple[str, ...]]] = [(tree, None, module.scope, ())]
    while pending:
        node, owner, scope, around = pending.pop()
        inner: list[tuple[ast.AST, Declared | None, Scope, tuple[str, ...]]] = []
        match node:
            case ast.ClassDef() | ast.FunctionDef() | ast.AsyncFunctionDef():
                declared = declare(module, node, owner, scope, counted)
                for decorator in node.decorator_list:
                    if not isinstance(decorator, ast.Call):
                        module.calls.append(Spot(owner, scope, around, decorator))
                    inner.append((decorator, owner, scope, around))
                if isinstance(node, ast.ClassDef):
                    outside = [*node.bases, *(keyword.value for keyword in node.keywords)]
                else:
                    defaults = node.args.defaults + [one for one in node.args.kw_defaults if one]
                    given = [one.annotation for one, _ in declared.arguments if one.annotation]
                    outside = [*defaults, *given, *([node.returns] if node.returns else [])]
                inner += [(one, owner, scope, around) for one in outside]
                inner += [(one, declared, declared.scope, ()) for one in node.body]
            case ast.Lambda():
                for one in ast.walk(node.args):
                    if isinstance(one, ast.arg):
                        scope.bind(one.arg, Binding("other"))
                defaults = node.args.defaults + [one for one in node.args.kw_defaults if one]
                inner += [(one, owner, scope, around) for one in defaults]
                inner.append((node.body, owner, scope, (*around, "lambda")))
            case ast.Import():
                for alias in node.names:
                    named = alias.asname or alias.name.partition(".")[0]
                    scope.bind(named, Binding("import", alias.name if alias.asname else named))
            case ast.ImportFrom():
                for alias in node.names:
                    if alias.name == "*":
                        module.stars.append((node.level, node.module))
                    else:
                        whole = Binding("from", (node.level, node.module, alias.name))
                        scope.bind(alias.asname or alias.name, whole)
            case ast.Global() | ast.Nonlocal():
                scope.outer.update(node.names)
            case ast.Call():
                call(module, node, owner, scope, around)
                inner += [(one, owner, scope, around) for one in ast.iter_child_nodes(node)]
            case ast.Name(ctx=ast.Store() | ast.Del()):
                bind_other(scope, node.id)
            case ast.ExceptHandler(name=str(named)) | ast.MatchAs(name=str(named)) | ast.MatchStar(name=str(named)):
                bind_other(scope, named)
                inner += parts(node, owner, scope, around)
            case ast.MatchMapping(rest=str(named)):
                bind_other(scope, named)
                inner += parts(node, owner, scope, around)
            case ast.Assign() | ast.AnnAssign():
                assigned(module, node, owner, scope)
                inner += parts(node, owner, scope, around)
            case ast.comprehension(target=ast.Name(id=named)) | ast.For(target=ast.Name(id=named)):
                if owner is not None:
                    owner.loops.setdefault(named, []).append(node.iter)
                inner += parts(node, owner, scope, around)
            case ast.Return():
                if owner is not None:
                    owner.returned.append(node.value)
                inner += parts(node, owner, scope, around)
            case ast.withitem(context_expr=ast.Call(func=func), optional_vars=ast.Name(id=named)):
                if isinstance(func, ast.Attribute) and func.attr == "context":
                    holder = ast.unparse(func.value)
                    if holder.endswith("MonkeyPatch") or patches(scope, func.value):
                        scope.patchers.add(named)
                inner += parts(node, owner, scope, around)
            case _:
                inner += parts(node, owner, scope, around)
        pending.extend(reversed(inner))
    return module


def bind_other(scope: Scope, name: str) -> None:
    """`name` gets a value nothing here follows, in the scope it belongs to."""
    while name in scope.outer and scope.parent is not None:
        scope = scope.parent
    scope.bind(name, Binding("other"))


def parts(
    node: ast.AST, owner: Declared | None, scope: Scope, around: tuple[str, ...]
) -> Iterator[tuple[ast.AST, Declared | None, Scope, tuple[str, ...]]]:
    for name, value in ast.iter_fields(node):
        children = [one for one in (value if isinstance(value, list) else [value]) if isinstance(one, ast.AST)]
        if children:
            under = around + condition(node, name) if isinstance(node, ast.stmt | ast.excepthandler) else around
            yield from ((one, owner, scope, under) for one in children)


def declare(
    module: Module, node: ast.stmt, owner: Declared | None, scope: Scope, counted: dict[str, int]
) -> Declared:
    """The node of one definition. Its key counts the definitions of one
    qualified name in source order, so a second one is a node of its own."""
    assert isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
    qualified = f"{owner.key.partition('#')[2]}.{node.name}" if owner else node.name
    counted[qualified] = counted.get(qualified, 0) + 1
    if counted[qualified] > 1:
        qualified = f"{qualified}@{counted[qualified]}"
    kind, native, arguments = "CLASS", "class", []
    if isinstance(node, FUNCTION):
        kind = "METHOD" if scope.of_class else "FUNCTION"
        native = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        plain = [*node.args.posonlyargs, *node.args.args]
        bare = len(plain) - len(node.args.defaults)
        arguments = [(one, at >= bare) for at, one in enumerate(plain)]
        arguments += [(one, value is not None) for one, value in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True)]
    declared = Declared(
        path=module.path, name=node.name, kind=kind, native=native, key=f"{key(module.path)}#{qualified}",
        at=name_place(module.lines, node), parent=owner, scope=Scope(scope, kind == "CLASS"),
        decorators=node.decorator_list, bases=node.bases if isinstance(node, ast.ClassDef) else (), arguments=arguments,
    )
    if isinstance(node, FUNCTION):
        for one in ast.walk(node.args):
            if isinstance(one, ast.arg):
                declared.scope.bind(one.arg, Binding("other"))
        for one, _ in arguments:
            if one.arg == "monkeypatch" or (one.annotation and "MonkeyPatch" in ast.unparse(one.annotation)):
                declared.scope.patchers.add(one.arg)
    target = scope
    while node.name in target.outer and target.parent is not None:
        target = target.parent
    target.bind(node.name, Binding("def", declared))
    module.declared.append(declared)
    module.places[declared.at] = declared
    return declared


def patches(scope: Scope, receiver: ast.expr) -> bool:
    """Whether `receiver` is known to be pytest's MonkeyPatch."""
    known: Scope | None = scope
    while isinstance(receiver, ast.Name) and known is not None:
        if receiver.id in known.patchers:
            return True
        if receiver.id in known.names:
            return False
        known = known.parent
    return False


def call(module: Module, node: ast.Call, owner: Declared | None, scope: Scope, around: tuple[str, ...]) -> None:
    spot = Spot(owner, scope, around, node.func)
    module.calls.append(spot)
    named = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
    if named == "getfixturevalue" and node.args:
        module.requests.append(spot._replace(call=node))
    elif named in PATCHERS:
        module.patches.append(spot._replace(call=node))
    if isinstance(node.func, ast.Name) and owner is not None:
        if any(node.func.id == one.arg for one, _ in owner.arguments):
            owner.handed.append(node)


def assigned(module: Module, node: ast.Assign | ast.AnnAssign, owner: Declared | None, scope: Scope) -> None:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    for target in targets:
        if not isinstance(target, ast.Name) or node.value is None:
            continue
        if owner is not None:
            owner.assigned.setdefault(target.id, []).append(node.value)
        if target.id == "pytestmark" and (owner is None or owner.is_class):
            scope.marks += listed(node.value) or [node.value]
        if target.id == "pytest_plugins" and owner is None:
            given = listed(node.value) or [node.value]
            module.plugins += [one.value for one in given if isinstance(one, ast.Constant) and isinstance(one.value, str)]
        if isinstance(node.value, ast.Call) and ast.unparse(node.value.func).endswith("MonkeyPatch"):
            scope.patchers.add(target.id)


def listed(value: ast.expr) -> list[ast.expr] | None:
    """The elements of a literal sequence."""
    if isinstance(value, ast.List | ast.Tuple) and not any(isinstance(one, ast.Starred) for one in value.elts):
        return value.elts
    return None


# --- what a name means, by the source alone -------------------------------------


class File(NamedTuple):
    """A module of the candidate."""

    path: str


class Outside(NamedTuple):
    """A dotted name the candidate does not have."""

    name: str


Meaning = Declared | File | Outside


class Program:
    """The files one context can see, each read once, and the static meaning
    of the names in them. What it cannot decide is None."""

    def __init__(self, context: Context, modules: dict[str, Module | None]):
        self.context = context
        self.modules = modules
        self.found: dict[tuple[str, str], Meaning | None] = {}

    def module(self, path: str) -> Module | None:
        if path not in self.modules:
            content = self.context.sources.get(path)
            try:
                self.modules[path] = None if content is None else survey(path, content, parsed(path, content))
            except UNREADABLE:
                self.modules[path] = None
        return self.modules[path]

    def named(self, path: str, dotted: str) -> Meaning | None:
        """The module `dotted`, looked up from the file `path`."""
        at = (parent(path), dotted)
        if at not in self.found:
            parts = dotted.split(".")
            files = self.context.located(path, parts)
            if files and parts[0] in sys.stdlib_module_names or len(files) > 1:
                self.found[at] = None
            else:
                self.found[at] = File(files[0]) if files else Outside(dotted)
        return self.found[at]

    def bound(self, module: Module, known: Sequence[Binding], depth: int) -> Meaning | None:
        if len(known) != 1:
            defined = [one.value for one in known if isinstance(one.value, Declared)]
            return last(defined) if len(defined) == len(known) else None
        kind, value = known[0]
        if isinstance(value, Declared):
            return value
        if kind == "import":
            return self.named(module.path, str(value))
        if kind != "from" or depth > 10:
            return None
        level, name, member = value  # type: ignore[misc]
        source = self.source(module.path, level, name)
        return source and self.member(module.path, source, member, depth + 1)

    def source(self, path: str, level: int, name: str | None) -> Meaning | None:
        """The module after `from`."""
        if not level:
            return self.named(path, name or "")
        base = parent(path)
        for _ in range(level - 1):
            if not base:
                return None
            base = parent(base)
        if name is None:
            marker = joined(base, MARKER)
            return File(marker) if marker in self.context.sources else None
        files = self.context.found(base, name.split("."))
        return File(files[0]) if len(files) == 1 else None

    def member(self, path: str, holder: Meaning, name: str, depth: int = 0) -> Meaning | None:
        """`holder.name`, as the code of `path` reads it."""
        if isinstance(holder, Outside):
            return self.named(path, f"{holder.name}.{name}")
        if isinstance(holder, Declared):
            return holder.member(name) if holder.is_class else None
        module = self.module(holder.path)
        if module is None or depth > 10:
            return None
        if name in module.scope.names:
            return self.bound(module, module.scope.names[name], depth)
        for level, star in module.stars:
            source = self.source(module.path, level, star)
            found = source and self.member(module.path, source, name, depth + 1)
            if found and not isinstance(found, Outside):
                return found
        if module.path.rpartition("/")[2] == MARKER:
            files = self.context.found(parent(module.path), [name])
            return File(files[0]) if len(files) == 1 else None
        return None

    def meaning(self, module: Module, scope: Scope, expression: ast.expr) -> Meaning | None:
        if isinstance(expression, ast.Attribute):
            holder = self.meaning(module, scope, expression.value)
            return holder and self.member(module.path, holder, expression.attr)
        if not isinstance(expression, ast.Name):
            return None
        known: Scope | None = scope
        while known is not None:
            if expression.id in known.names and (known is scope or not known.of_class):
                return self.bound(module, known.names[expression.id], 0)
            known = known.parent
        if hasattr(builtins, expression.id) and not module.stars:
            return Outside(f"builtins.{expression.id}")
        return self.member(module.path, File(module.path), expression.id) if module.stars else None

    def dotted(self, module: Module, scope: Scope, expression: ast.expr) -> str | None:
        """The name of something outside the candidate, or None."""
        found = self.meaning(module, scope, expression)
        return found.name if isinstance(found, Outside) else None


class Bases:
    """The classes behind a class, as far as both analyzers name them."""

    def __init__(self, program: Program):
        self.program = program
        # What ty adds: the key of a class → per base, its declaration.
        self.asked: dict[str, list[Declared | None]] = {}
        self.orders: dict[str, tuple[list[Declared], bool]] = {}

    def direct(self, declared: Declared) -> list[Declared | None]:
        if declared.key in self.asked:
            return self.asked[declared.key]
        module = self.program.module(declared.path)
        assert module is not None, "it declares the class"
        found = []
        for base in declared.bases:
            plain = base.value if isinstance(base, ast.Subscript) else base
            meaning = self.program.meaning(module, declared.scope.parent or module.scope, plain)
            if isinstance(meaning, Outside) and meaning.name in ("builtins.object", "typing.Generic"):
                continue
            found.append(meaning if isinstance(meaning, Declared) and meaning.is_class else None)
        return found

    def order(self, declared: Declared, inside: tuple[str, ...] = ()) -> tuple[list[Declared], bool]:
        """The method resolution order of the known classes, and whether a
        class nobody knows can be among them."""
        if declared.key in inside:
            return [], True
        if declared.key not in self.orders:
            direct = self.direct(declared)
            known = [one for one in direct if one is not None]
            lines = [self.order(one, (*inside, declared.key)) for one in known]
            unknown = len(known) < len(direct) or any(incomplete for _, incomplete in lines)
            merged, waiting = [declared], [list(line) for line, _ in lines] + [list(known)]
            while waiting := [line for line in waiting if line]:
                heads = (line[0] for line in waiting if all(line[0] not in other[1:] for other in waiting))
                following = next(heads, waiting[0][0])
                merged.append(following)
                waiting = [[one for one in line if one is not following] for line in waiting]
            self.orders[declared.key] = merged, unknown
        return self.orders[declared.key]


# --- the types: one ty session --------------------------------------------------


# Of the adapter's 300 s, what the sessions may take together.
SESSIONS_SECONDS = 240.0
# Requests sent ahead of their answers.
AHEAD = 256
OPEN_TYPES = re.compile(r"^(?:class\s+)?(?:Any|Unknown|Todo\w*|Divergent)\b")


class Place(NamedTuple):
    """A definition ty names: a file of the candidate, an installed module, or
    a type that stands for everything."""

    path: str | None
    at: tuple[int, int]
    module: str | None = None
    anything: bool = False


class Broken(Exception):
    """ty gives no further answer."""


class Session:
    """One `ty server` over the scratch copy of a namespace, which sees the
    packages of one environment and nothing else that is installed."""

    def __init__(self, tool: dict, base: str, tree: str, context: "Deep", end: float):
        self.tree, self.end = tree, end
        self.home = os.path.join(base, "home")
        self.packages = context.places
        self.stubs: dict[str, list[str]] = {}
        self.count = 0
        world = os.path.join(base, "world")
        packages = os.path.join(world, "Lib", "site-packages")
        for directory in (self.home, packages):
            os.makedirs(directory, exist_ok=True)
        # As search paths of an environment they come after the candidate's
        # roots; `extra-paths` would come before them, and without an
        # environment ty looks for one on the machine.
        with open(os.path.join(packages, "world.pth"), "w", encoding="utf-8", newline="\n") as stream:
            stream.write("".join(f"{place}\n" for place in self.packages))
        with open(os.path.join(tree, "ty.toml"), "w", encoding="utf-8", newline="\n") as stream:
            stream.write(settings(tool["settings"], world, context))
        known = {name: os.environ[name] for name in ("SystemRoot", "TEMP", "TMP") if name in os.environ}
        own = dict.fromkeys(("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME"), self.home)
        self.log = open(os.path.join(base, "ty.log"), "wb")  # noqa: SIM115 - closed with the session
        try:
            self.process = subprocess.Popen(
                [tool["path"], "server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                cwd=tree, env=known | own,
            )
        except OSError as error:
            self.log.close()
            raise Broken(f"ty could not be started: {error.strerror}") from None
        self.answers: queue.SimpleQueue[dict | None] = queue.SimpleQueue()
        self.writing = threading.Lock()
        threading.Thread(target=self.read, daemon=True).start()
        try:
            document = {"definition": {}, "typeDefinition": {}, "diagnostic": {}}
            root = self.address("")
            started = self.request("initialize", {
                "processId": os.getpid(),
                "rootUri": root,
                "workspaceFolders": [{"uri": root, "name": "candidate"}],
                "capabilities": {
                    "general": {"positionEncodings": ["utf-8"]},
                    "workspace": {"configuration": True, "workspaceFolders": True},
                    "textDocument": document,
                },
            })
            version = str((started.get("serverInfo") or {}).get("version")).split(" ")[0]
            if version != tool["version"]:
                raise SystemExit(f"{tool['id']} {version} answers for {tool['version']}")
            if started["capabilities"].get("positionEncoding") != "utf-8":
                raise Broken("ty does not count bytes")
            self.send({"method": "initialized", "params": {}})
        except BaseException:
            self.close()
            raise

    def address(self, path: str) -> str:
        whole = self.tree.replace("\\", "/") + (f"/{path}" if path else "")
        return "file:///" + urllib.parse.quote(whole, safe="/:")

    def send(self, message: dict) -> None:
        body = json.dumps({"jsonrpc": "2.0", **message}).encode()
        stream = self.process.stdin
        assert stream is not None, "piped"
        try:
            with self.writing:
                stream.write(b"Content-Length: %d\r\n\r\n%b" % (len(body), body))
                stream.flush()
        except OSError:
            raise Broken("ty ended") from None

    def read(self) -> None:
        """Pass answers on, and answer what ty itself asks."""
        stream = self.process.stdout
        assert stream is not None, "piped"
        try:
            while True:
                size = 0
                while (line := stream.readline()) != b"\r\n":
                    if not line:
                        return
                    name, _, value = line.partition(b":")
                    if name.lower() == b"content-length":
                        size = int(value)
                message = json.loads(stream.read(size))
                if "method" not in message:
                    self.answers.put(message)
                elif "id" in message:
                    asked = message.get("params") or {}
                    empty = [None] * len(asked.get("items", ())) if "configuration" in message["method"] else None
                    self.send({"id": message["id"], "result": empty})
        except (Broken, ValueError, OSError):
            pass
        finally:
            self.answers.put(None)

    def answer(self) -> dict:
        try:
            message = self.answers.get(timeout=max(0.0, self.end - time.perf_counter()))
        except queue.Empty:
            raise Broken("ty did not answer in time") from None
        if message is None:
            raise Broken("ty ended")
        return message

    def request(self, method: str, parameters: dict | None) -> dict:
        self.count += 1
        self.send({"id": self.count, "method": method, "params": parameters})
        while (message := self.answer()).get("id") != self.count:
            pass
        return message.get("result") or {}

    def open(self, path: str, text: str) -> None:
        document = {"uri": self.address(path), "languageId": "python", "version": 1, "text": text}
        self.send({"method": "textDocument/didOpen", "params": {"textDocument": document}})

    def ask(self, wanted: Sequence[tuple[str, tuple[int, int]]]) -> Iterator[tuple[int, list[Place], list[Place]]]:
        """For the number of each wanted name: its definitions, and those of
        its type. As many as were answered before ty broke off.

        ty writes a stub file at its first use, and leaves that place out of
        every other answer it gives meanwhile: an Unknown beside a target would
        be lost. The file can also be read before it is whole. So only answers
        from a pass that wrote no stub count, and no place is read earlier."""
        while True:
            known, found, broken = self.written(), [], None
            try:
                found.extend(self.once(wanted))
            except Broken as error:
                broken = error
            settled = self.written() == known
            if settled:
                for at, *both in found:
                    definitions, types = ([self.place(one) for one in given] for given in both)
                    yield at, definitions, types
            if broken is not None:
                raise broken
            if settled:
                return

    def written(self) -> tuple[int, int]:
        """How many stub files ty has put into its cache, and their bytes."""
        known = os.walk(os.path.join(self.home, "ty", "cache", "vendored"))
        sizes = [os.path.getsize(os.path.join(directory, name)) for directory, _, names in known for name in names]
        return len(sizes), sum(sizes)

    def once(self, wanted: Sequence[tuple[str, tuple[int, int]]]) -> Iterator[tuple[int, list[dict], list[dict]]]:
        """One pass over all questions: the locations as ty gives them."""
        waiting: dict[int, tuple[int, str]] = {}
        halves: dict[int, dict[str, list[dict]]] = {}
        pending = iter([(at, method) for at in range(len(wanted)) for method in ("definition", "typeDefinition")])
        while True:
            while len(waiting) < AHEAD and (following := next(pending, None)):
                at, method = following
                path, (line, column) = wanted[at]
                self.count += 1
                waiting[self.count] = following
                place = {"textDocument": {"uri": self.address(path)}, "position": {"line": line - 1, "character": column}}
                self.send({"id": self.count, "method": f"textDocument/{method}", "params": place})
            if not waiting:
                return
            message = self.answer()
            at, method = waiting.pop(message.get("id", 0), (-1, ""))
            if at < 0 or "error" in message:
                continue
            given = message.get("result") or []
            halves.setdefault(at, {})[method] = given if isinstance(given, list) else [given]
            if len(halves[at]) == 2:
                both = halves.pop(at)
                yield at, both["definition"], both["typeDefinition"]

    def place(self, given: dict) -> Place:
        """A location as ty gives it, as what it is a location of."""
        address = given.get("targetUri") or given["uri"]
        start = (given.get("targetSelectionRange") or given["range"])["start"]
        at = start["line"] + 1, start["character"]
        path = os.path.normpath(urllib.parse.unquote(address.removeprefix("file:///")))
        inside = below(path, self.tree)
        if inside is not None:
            return Place(inside, at)
        for place in self.packages:
            inside = below(path, place)
            if inside is not None:
                return Place(None, at, module_of(inside))
        inside = below(path, os.path.join(self.home, "ty", "cache", "vendored", "typeshed"))
        if inside is None:
            raise SystemExit(f"ty read outside its environment: {path}")
        module = module_of(inside.partition("/stdlib/")[2])
        if module in ("typing", "ty_extensions._internal", "ty_extensions"):
            if path not in self.stubs:
                with open(path, encoding="utf-8") as stream:
                    self.stubs[path] = stream.read().split("\n")
            line = self.stubs[path][at[0] - 1]
            return Place(None, at, module, bool(OPEN_TYPES.match(line[at[1]:])))
        return Place(None, at, module)

    def close(self) -> None:
        """End it, politely while it answers."""
        try:
            if self.process.poll() is None:
                self.end = min(self.end, time.perf_counter() + 5)
                self.request("shutdown", None)
                self.send({"method": "exit"})
                self.process.wait(5)
        except (Broken, subprocess.TimeoutExpired):
            pass
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait()
            self.log.close()
            with contextlib.suppress(OSError):
                # What an ended process never took.
                self.process.stdin.close()  # type: ignore[union-attr]


def below(path: str, directory: str) -> str | None:
    base = os.path.normpath(directory)
    if os.path.normcase(path).startswith(os.path.normcase(base) + os.sep):
        return path[len(base) + 1 :].replace("\\", "/")
    return None


def module_of(path: str) -> str:
    """The module a file below a lookup root is."""
    parts = re.sub(r"(?:\.cp\d+[^/.]*)?\.\w+$", "", path).split("/")
    if parts[0].endswith("-stubs"):
        parts[0] = parts[0].removesuffix("-stubs")
    return ".".join(parts[:-1] if parts[-1] == "__init__" and len(parts) > 1 else parts)


def settings(chosen: Mapping[str, str], world: str, context: "Deep") -> str:
    """The one configuration ty finds: everything it would else look up."""
    quote = json.dumps
    tables: dict[str, list[str]] = {
        "environment": [
            f"python = {quote(world)}",
            f"python-version = {quote(context.python)}",
            f'python-platform = "{sys.platform}"',
            f"root = {quote([root or '.' for root in context.roots])}",
        ],
    }
    for name, value in chosen.items():
        table, _, option = name.rpartition(".")
        tables.setdefault(table, []).append(f"{option} = {quote(value)}")
    return "".join(f"[{table}]\n" + "".join(f"{line}\n" for line in lines) for table, lines in tables.items())


# --- pytest's rules -------------------------------------------------------------


class Request(NamedTuple):
    """One place that asks for a fixture by its name."""

    path: str
    source: str
    span: tuple[int, int, int, int]
    expression: str
    # None: which name it asks for is not known.
    name: str | None
    method: str
    conditions: tuple[str, ...] = ()


class Fixture(NamedTuple):
    name: str
    function: Declared
    autouse: bool


Holder = dict[str, list[Fixture]]


@dataclass
class Test:
    """One collected test: its function, and what it finds fixtures in, the
    nearest first."""

    module: Module
    classes: list[Declared]
    function: Declared
    unittest: bool
    holders: list[Holder]

    @property
    def consumer(self) -> str:
        return self.classes[0].key if self.classes else key(self.module.path)


class Pytest:
    """Which fixture each request of the collected tests means. Nothing is
    collected: the rules are read off the source (AP-3 §5.5)."""

    def __init__(self, program: Program, bases: Bases):
        self.program, self.bases = program, bases
        self.known: dict[str, Fixture | None] = {}
        self.held: dict[str, Holder] = {}
        # Request → provider (none: not found) → who consumes it.
        self.requests: dict[Request, dict[tuple[str, ...], set[str]]] = {}
        self.functions: dict[str, Declared] = {}
        self.inner: dict[str, list[tuple[Module, Spot]]] = {}
        # The fixtures some collected test uses.
        self.used: set[str] = set()

    def run(self) -> None:
        paths = sorted(self.program.context.sources)
        for path in paths:
            module = self.program.module(path)
            for spot in module.requests if module else ():
                outermost = spot.owner
                while outermost and outermost.parent and not outermost.parent.is_class:
                    outermost = outermost.parent
                if outermost:
                    self.inner.setdefault(outermost.key, []).append((module, spot))
        for path in paths:
            name = path.rpartition("/")[2]
            if name.startswith("test_") or name.endswith("_test.py"):
                module = self.program.module(path)
                if module is not None:
                    for test in self.collected(module):
                        self.follow(test)
        # A fixture no collected test uses asks from where it stands.
        for path in paths:
            module = self.program.module(path)
            for declared in module.declared if module else ():
                fixture = self.fixture(declared)
                if fixture and declared.key not in self.used:
                    holders = self.holders(module, [declared.parent] if declared.parent else [])
                    self.closure(Test(module, [], declared, False, holders), [declared], frozenset(), {})

    # What is a fixture, and where it is seen.

    def fixture(self, declared: Declared) -> Fixture | None:
        if declared.key not in self.known:
            self.known[declared.key] = None
            module = self.program.module(declared.path)
            for decorator in declared.decorators if module else ():
                named = decorator.func if isinstance(decorator, ast.Call) else decorator
                if self.program.dotted(module, declared.scope.parent, named) not in FIXTURES:
                    continue
                options = {one.arg: one.value for one in getattr(decorator, "keywords", ())}
                name = constant(options.get("name")) or declared.name
                self.known[declared.key] = Fixture(str(name), declared, constant(options.get("autouse")) is True)
        return self.known[declared.key]

    def holder(self, names: Names, module: Module) -> Holder:
        found: Holder = {}
        for name, known in names.items():
            defined = [one.value for one in known if isinstance(one.value, Declared)]
            if len(defined) < len(known) or len(defined) == 1:
                meaning = self.program.bound(module, known, 0)
                defined = [meaning] if isinstance(meaning, Declared) else []
            for declared in defined:
                fixture = self.fixture(declared)
                if fixture:
                    # By the marker's name, else by the name it is bound to.
                    seen = name if fixture.name == declared.name else fixture.name
                    found.setdefault(seen, []).append(fixture._replace(name=seen))
        return found

    def of_file(self, path: str, inside: tuple[str, ...] = ()) -> Holder:
        if path not in self.held:
            module = self.program.module(path)
            found = self.holder(module.scope.names, module) if module else {}
            for level, star in module.stars if module else ():
                source = self.program.source(path, level, star)
                if isinstance(source, File) and source.path not in inside:
                    for name, fixtures in self.of_file(source.path, (*inside, path)).items():
                        if not name.startswith("_"):
                            found.setdefault(name, fixtures)
            self.held[path] = found
        return self.held[path]

    def holders(self, module: Module, classes: Sequence[Declared]) -> list[Holder]:
        """Class, file, each `conftest.py` above it, then the plugins."""
        found: list[Holder] = []
        for declared in classes:
            seen: Holder = {}
            for one in self.bases.order(declared)[0]:
                own = self.program.module(one.path)
                for name, fixtures in (self.holder(one.scope.names, own) if own else {}).items():
                    seen.setdefault(name, fixtures)
            found.append(seen)
        files = [module.path]
        directory = parent(module.path)
        while True:
            conftest = joined(directory, "conftest.py")
            if conftest in self.program.context.sources and conftest not in files:
                files.append(conftest)
            if not directory:
                break
            directory = parent(directory)
        plugins = [name for path in files for name in getattr(self.program.module(path), "plugins", ())]
        for name in plugins:
            meaning = self.program.named(module.path, name)
            if isinstance(meaning, File) and meaning.path not in files:
                files.append(meaning.path)
        return found + [self.of_file(path) for path in files]

    # Which functions are tests.

    def collected(self, module: Module) -> Iterator[Test]:
        plain = self.holders(module, [])
        for name in module.scope.names:
            meaning = self.program.bound(module, module.scope.names[name], 0)
            if not isinstance(meaning, Declared):
                continue
            if meaning.is_class:
                yield from self.of_class(module, name, [meaning])
            elif name.startswith("test") and not self.fixture(meaning):
                yield Test(module, [], meaning, False, plain)

    def of_class(self, module: Module, name: str, classes: list[Declared]) -> Iterator[Test]:
        order, _ = self.bases.order(classes[0])
        unittest = any(self.is_case(one) for one in order)
        members: dict[str, Declared] = {}
        for one in order:
            for own in one.scope.names:
                found = one.member(own)
                if found:
                    members.setdefault(own, found)
        if not unittest and (not name.startswith("Test") or "__init__" in members or "__new__" in members):
            return
        holders = self.holders(module, classes)
        for own, found in members.items():
            if found.is_class:
                yield from self.of_class(module, own, [found, *classes])
            elif own.startswith("test") and not self.fixture(found):
                yield Test(module, classes, found, unittest, holders)

    def is_case(self, declared: Declared) -> bool:
        module = self.program.module(declared.path)
        outer = declared.scope.parent
        names = [self.program.dotted(module, outer, base) for base in declared.bases] if module and outer else []
        return any(name and name.startswith("unittest.") and name.endswith("TestCase") for name in names)

    # What a function asks for.

    def marks(self, module: Module, scope: Scope | None, given: Sequence[ast.expr], name: str) -> Iterator[ast.Call]:
        for one in given:
            if isinstance(one, ast.Call) and self.program.dotted(module, scope or module.scope, one.func) == f"pytest.mark.{name}":
                yield one

    def asked(self, function: Declared, unittest: bool) -> list[Request]:
        """The names in the signature of a test or a fixture."""
        module = self.program.module(function.path)
        if unittest or module is None:
            return []
        arguments = [one for one, default in function.arguments if not default]
        fixed = any(ast.unparse(one) == "staticmethod" for one in function.decorators)
        if function.kind == "METHOD" and not fixed:
            arguments = arguments[1:]
        # `mock.patch` without a replacement hands its mock over by position.
        for one in function.decorators:
            mocked = self.mocked(module, function.scope.parent, one.func) if isinstance(one, ast.Call) else None
            if isinstance(one, ast.Call) and mocked in ("", "object"):
                given = len(one.args) > (2 if mocked else 1) or any(word.arg == "new" for word in one.keywords)
                arguments = arguments if given else arguments[1:]
        self.functions[function.key] = function
        return [
            Request(function.path, function.key, placed(one), one.arg, one.arg, "pytest request") for one in arguments
        ]

    def mocked(self, module: Module, scope: Scope | None, func: ast.expr) -> str | None:
        """Which form of `mock.patch` a callee is: `""`, `object`, `dict`, …"""
        name = self.program.dotted(module, scope or module.scope, func) or ""
        found = re.fullmatch(r"(?:unittest\.)?mock\.patch(?:\.(\w+))?", name)
        return found and (found[1] or "")

    def direct(self, test: Test) -> tuple[frozenset[str], dict[str, list[ast.expr] | None]]:
        """Parameters that get a value and no fixture, with their values as far
        as they are written out."""
        taken: dict[str, list[ast.expr] | None] = {}
        given = [(self.program.module(test.function.path), test.function.scope.parent, test.function.decorators)]
        for one in test.classes:
            own = self.program.module(one.path)
            given.append((own, one.scope.parent, [*one.decorators, *one.scope.marks]))
        given.append((test.module, test.module.scope, test.module.scope.marks))
        for module, scope, decorators in given:
            for mark in self.marks(module, scope, decorators, "parametrize") if module else ():
                options = {one.arg: one.value for one in mark.keywords}
                named = mark.args[0] if mark.args else options.get("argnames")
                values = mark.args[1] if len(mark.args) > 1 else options.get("argvalues")
                text = constant(named)
                if isinstance(text, str):
                    names = [name.strip() for name in text.split(",") if name.strip()]
                else:
                    names = [str(constant(one)) for one in (listed(named) or [] if named else [])]
                indirect = options.get("indirect")
                through = {str(constant(one)) for one in (listed(indirect) or [] if indirect else [])}
                if indirect is not None and constant(indirect) is True:
                    through = set(names)
                rows = listed(values) if values else None
                for at, name in enumerate(names):
                    if name not in through:
                        taken[name] = column(rows, at, len(names))
        return frozenset(taken), taken

    # Following them.

    def follow(self, test: Test) -> None:
        blocked, values = self.direct(test)
        requests = self.asked(test.function, test.unittest)
        for module, declared, marks in [
            (self.program.module(test.function.path), test.function, test.function.decorators),
            *((self.program.module(one.path), one, [*one.decorators, *one.scope.marks]) for one in test.classes),
            (test.module, None, test.module.scope.marks),
        ]:
            scope = declared.scope.parent if declared else None
            for mark in self.marks(module, scope, marks, "usefixtures") if module else ():
                source = declared.key if declared else key(module.path)
                requests += [
                    Request(module.path, source, placed(one), module.text(one), name if isinstance(name, str) else None, "pytest mark")
                    for one in mark.args for name in [constant(one)]
                ]
        line, column_at = test.function.at
        here = line, column_at + 1, line, column_at + 1 + len(test.function.name.encode())
        seen: set[str] = set()
        for holder in test.holders:
            for name, fixtures in holder.items():
                if name not in seen and fixtures[-1].autouse:
                    requests.append(Request(test.function.path, test.function.key, here, f"autouse {name}", name, "pytest autouse"))
                seen.add(name)
        self.closure(test, requests, blocked, values)

    def closure(
        self, test: Test, start: Sequence[Request | Declared], blocked: frozenset[str], values: dict[str, list[ast.expr] | None]
    ) -> None:
        """Resolve `start` and all that the fixtures found ask for, as `test`
        sees them."""
        pending: list[tuple[Request, Declared | None]] = []

        def enter(function: Declared, unittest: bool = False) -> None:
            pending.extend((one, function) for one in [*self.asked(function, unittest), *self.named_in(test, function, values)])

        for one in start:
            if isinstance(one, Declared):
                enter(one)
            else:
                pending.append((one, test.function))
        if not any(isinstance(one, Declared) for one in start):
            pending.extend((one, test.function) for one in self.named_in(test, test.function, values))
        entered: set[str] = set()
        while pending:
            request, asking = pending.pop()
            if request.name in blocked and request.method != "pytest mark":
                continue
            found = self.lookup(test.holders, request.name, asking) if request.name else []
            providers = tuple(sorted(one.function.key for one in found))
            for one in found:
                self.functions[one.function.key] = one.function
                if len(found) == 1 and one.function.key not in entered:
                    entered.add(one.function.key)
                    self.used.add(one.function.key)
                    enter(one.function)
            self.requests.setdefault(request, {}).setdefault(providers, set()).add(test.consumer)

    def lookup(self, holders: Sequence[Holder], name: str, asking: Declared | None) -> list[Fixture]:
        """The nearest fixture `name`; for one that asks for its own name, the
        next one behind it."""
        seen = [holder[name] for holder in holders if name in holder]
        for at, fixtures in enumerate(seen):
            if asking is not None and any(one.function is asking for one in fixtures):
                return next((one for one in seen[at + 1 :] if all(two.function is not asking for two in one)), [])
        return seen[0] if seen else []

    def named_in(self, test: Test, function: Declared, values: dict[str, list[ast.expr] | None]) -> Iterator[Request]:
        """What the body of `function` asks for with `getfixturevalue`."""
        for module, spot in self.inner.get(function.key, ()):
            call = spot.call
            assert call is not None and spot.owner is not None, "kept for its argument"
            wanted, name = call.args[0], constant(call.args[0])
            asked = Request(
                module.path, spot.owner.key, placed(call.func), module.text(call), name if isinstance(name, str) else None,
                "pytest lookup", spot.conditions,
            )
            if name is not None or not isinstance(wanted, ast.Name):
                yield asked
                continue
            own = values.get(wanted.id) if function is test.function else None
            literal = [constant(one) for one in own or ()]
            if literal and all(isinstance(one, str) for one in literal):
                for one in dict.fromkeys(literal):
                    under = (*asked.conditions, f"{wanted.id} is {one!r}")
                    yield asked._replace(name=one, method="pytest table", conditions=under)
                continue
            rows = self.table(test, function, spot, wanted.id, values)
            if not rows:
                yield asked
            for row in rows:
                for one in self.asked(row, False):
                    under = (*asked.conditions, f"row {row.key}")
                    yield asked._replace(name=one.name, method="pytest table", conditions=under)

    def table(
        self, test: Test, fixture: Declared, spot: Spot, wanted: str, values: dict[str, list[ast.expr] | None]
    ) -> list[Declared]:
        """The functions whose signature `spot` asks for, once all is proven:
        `fixture` returns the inner function of `spot`, which reads the
        parameter names of its own argument; the test calls it with a
        parameter; and every value of that is one function."""
        helper = spot.owner
        module = self.program.module(fixture.path)
        if helper is None or module is None or helper.parent is not fixture:
            return []
        if [getattr(one, "id", None) for one in fixture.returned] != [helper.name] or fixture.member(helper.name) is not helper:
            return []
        argument = self.signature(module, helper, wanted)
        passed = [one for one in test.function.handed if self.means(test, one.func, fixture)]
        if argument != 0 or len(helper.arguments) != 1 or not passed:
            return []
        found: list[Declared] = []
        source = self.program.module(test.function.path)
        for one in passed:
            named = one.args[0] if len(one.args) == 1 and not one.keywords else None
            rows = values.get(named.id) if isinstance(named, ast.Name) else None
            for row in rows or [None]:
                meaning = self.program.meaning(source, source.scope, row) if source and row else None
                if not isinstance(meaning, Declared) or meaning.is_class:
                    return []
                found.append(meaning)
        return found

    def means(self, test: Test, func: ast.expr, fixture: Declared) -> bool:
        found = self.lookup(test.holders, getattr(func, "id", ""), None)
        return len(found) == 1 and found[0].function is fixture

    def signature(self, module: Module, helper: Declared, wanted: str) -> int | None:
        """Which argument of `helper` has the parameters `wanted` runs over."""
        runs = helper.loops.get(wanted, [])
        source = runs[0] if len(runs) == 1 else None
        if isinstance(source, ast.Name):
            given = helper.assigned.get(source.id, [])
            bound = helper.scope.names.get(source.id, [])
            source = given[0] if len(given) == 1 and len(bound) == 1 else None
        match source:
            case ast.Attribute(attr="parameters", value=ast.Call(func=func, args=[ast.Name(id=argument)], keywords=[])):
                if self.program.dotted(module, helper.scope, func) == "inspect.signature":
                    names = [one.arg for one, _ in helper.arguments]
                    return names.index(argument) if argument in names else None
        return None


FIXTURES = ("pytest.fixture", "pytest_asyncio.fixture")


def constant(node: ast.expr | None) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def column(rows: list[ast.expr] | None, at: int, width: int) -> list[ast.expr] | None:
    """The values of one of `width` parameters, if every row is written out."""
    found = []
    for row in rows or ():
        if isinstance(row, ast.Call) and ast.unparse(row.func).rpartition(".")[2] == "param":
            cells: list[ast.expr] | None = row.args
        else:
            cells = [row] if width == 1 else listed(row)
        if cells is None or len(cells) != width:
            return None
        found.append(cells[at])
    return found if rows else None


def placed(node: ast.expr | ast.arg) -> tuple[int, int, int, int]:
    return tuple(span(node).values())  # type: ignore[return-value]


def spanned(place: tuple[int, int, int, int]) -> dict[str, int]:
    return dict(zip(("start_line", "start_column", "end_line", "end_column"), place, strict=True))


# --- both together --------------------------------------------------------------

DEFINITION = "ty definition"
OPEN = "its type is not known"
PARTLY = "its type is known only in part"
ABROAD = "no declaration of the candidate"
UNNAMED = "the callee has no name to ask about"
DISAGREE = "the source and ty name different targets"
UNCONFIRMED = "ty does not confirm it"
SEVERAL = "one of several targets"
BASES = "a base class whose members are not known"

Answer = tuple[list[Place], list[Place]]


def token(expression: ast.expr) -> tuple[int, int] | None:
    """Where the name of a callee or a base stands."""
    match expression:
        case ast.Name():
            return expression.lineno, expression.col_offset
        case ast.Attribute(end_lineno=int(line), end_col_offset=int(end)):
            return line, end - len(expression.attr.encode())
        case ast.Subscript():
            return token(expression.value)
    return None


class Deep:
    """The targets of one context at L3 and above."""

    def __init__(
        self, context: Context, targets: Sequence[tuple[str, bytes]], relations: set[str], modules: dict[str, Module | None]
    ):
        self.context, self.targets, self.relations = context, targets, relations
        self.roots = context.roots
        known = context.environment
        self.places = known.places if known else ()
        self.python = (known and known.python) or ".".join(map(str, sys.version_info[:2]))
        self.program = Program(context, modules)
        self.bases = Bases(self.program)
        self.facts: dict[str, Facts] = {}
        self.sources: dict[str, Source] = {}
        self.answers: dict[tuple[str, tuple[int, int]], Answer] = {}
        # Why ty left names unanswered. The Observer asks again then.
        self.broken: str | None = None
        self.linked: dict[str, Declared] = {}

    def run(self, start: Callable[["Deep"], Session]) -> None:
        for path, content in self.targets:
            try:
                tree = parsed(path, content)
                self.sources[path] = source = Source(path, tree, self.context)
                self.program.modules[path] = survey(path, content, tree)
                self.facts[path] = Facts()
                imports(source, self.facts[path])
                # Only the survey goes on.
                self.sources[path] = Source(path, ast.Module([], []), self.context)
            except UNREADABLE as error:
                self.program.modules[path] = None
                self.sources.pop(path, None)
                self.facts[path] = unread(path, error)
        self.ask(start)
        own = [(source, self.program.module(path), self.facts[path]) for path, source in self.sources.items()]
        for source, module, facts in own:
            self.confirm(source, module, facts)
            self.declare(source, module, facts)
            self.inherit(source, module, facts)
        for source, module, facts in own:
            if "OVERRIDES" in self.relations:
                self.override(source, module, facts)
            if "CALLS" in self.relations:
                for spot in module.calls:
                    self.settle(source, module, facts, self.site(module, spot, "CALLS"), spot.scope, spot.expression)
            if "PATCHES" in self.relations:
                for spot in module.patches:
                    self.patch(source, module, facts, spot)
        if "USES_FIXTURE" in self.relations:
            self.fixtures()
        if self.broken:
            # In every file: each can depend on the answer of another one.
            for path, facts in self.facts.items():
                facts.gaps.append({"code": "ADAPTER_FAILED", "path": path, "detail": self.broken, "analyzer": ID})

    # Asking ty.

    def ask(self, start: Callable[["Deep"], Session]) -> None:
        wanted: dict[tuple[str, tuple[int, int]], None] = {}
        for path in self.sources:
            module = self.program.module(path)
            expressions = [base for declared in module.declared for base in declared.bases]
            if "CALLS" in self.relations:
                expressions += [spot.expression for spot in module.calls]
            if "PATCHES" in self.relations:
                expressions += [spot.call.args[0] for spot in module.patches if spot.call and spot.call.args]
            places = [token(expression) for expression in expressions]
            places += [named_module(module, edge, self.facts[path]) for edge in self.facts[path].edges]
            wanted.update(((path, place), None) for place in places if place)
        names = list(wanted)
        if not names:
            return
        session = None
        try:
            session = start(self)
            asked = {path for path, _ in names}
            for path, content in self.targets:
                if path in asked:
                    session.open(path, content.decode("utf-8", "replace"))
            for at, definitions, types in session.ask(names):
                self.answers[names[at]] = definitions, types
            if len(self.answers) < len(names):
                self.broken = "ty failed a question"
        except Broken as error:
            self.broken = str(error)
        finally:
            if session is not None:
                session.close()

    def answer(self, path: str, place: tuple[int, int] | None) -> Answer | None:
        return self.answers.get((path, place)) if place else None

    def declarations(self, places: Sequence[Place]) -> list[Declared]:
        """The classes and functions of the candidate among `places`."""
        found: dict[str, Declared] = {}
        for place in places:
            module = self.program.module(place.path) if place.path else None
            declared = module.places.get(place.at) if module else None
            if declared is None:
                continue
            if declared.name in ("__init__", "__new__") and declared.parent and declared.parent.is_class:
                declared = declared.parent
            found[declared.key] = declared
        plain = [one for one in found.values() if not overloaded(one)]
        return sorted(plain or found.values(), key=lambda one: one.key)

    # Stating what both say.

    def site(self, module: Module, spot: Spot, relation: str, expression: ast.expr | None = None) -> Site:
        shown = expression or spot.expression
        return Site(
            module.text(shown), span(shown), spot.conditions, None, relation,
            spot.owner.key if spot.owner else None, "definition",
        )

    def to(self, declared: Declared) -> dict:
        self.linked[declared.key] = declared
        return internal(declared.path, declared.key)

    def outside(self, path: str, name: str) -> dict:
        """The origin of something the candidate does not have: the longest
        module in its dotted name that the environment has."""
        parts = name.split(".")
        first = None
        for end in range(len(parts), 0, -1):
            module = ".".join(parts[:end])
            found = self.context.outside(path, module)
            if found["origin"] == "EXTERNAL":
                return {**found, "module": module, "rule": "module lookup"}
            first = first or found
        return first or uncertain(ABROAD)

    def settle(
        self, source: Source, module: Module, facts: Facts, site: Site, scope: Scope, expression: ast.expr
    ) -> list[Declared]:
        """State the target of one site as far as the source and ty support
        it, and return the targets that are linked."""
        plain = expression.value if site.relation == "INHERITS" and isinstance(expression, ast.Subscript) else expression
        meaning = self.program.meaning(module, scope, plain)
        written = meaning if isinstance(meaning, Declared) else None
        if written and written.name == "__init__" and written.parent:
            written = written.parent
        place = token(plain)
        answer = self.answer(source.path, place)
        if answer is None:
            why = UNNAMED if place is None else self.broken or UNCONFIRMED
            if written:
                return self.state(source, facts, site, [written], [METHOD], why, [uncertain(why)])
            origin = self.outside(source.path, meaning.name) if isinstance(meaning, Outside) else uncertain(why)
            facts.open_end(source, site, why, origins=[origin])
            return []
        definitions, types = answer
        found = self.declarations(definitions)
        abroad = sorted({one.module for one in definitions if one.module and not one.anything})
        anything = any(one.anything for one in types)
        others = [self.outside(source.path, name) for name in abroad]
        foreign = isinstance(meaning, Outside) and not meaning.name.startswith("builtins.")
        if (written and (found or abroad) and written not in found) or (foreign and found):
            named = [*found, *([written] if written else [])]
            origins = [self.to(one) for one in named] + others
            if foreign:
                origins.append(self.outside(source.path, meaning.name))
            facts.open_end(source, site, DISAGREE, sorted({one.path for one in named}), origins)
            return []
        if found:
            methods = [METHOD, DEFINITION] if written else [DEFINITION]
            why = PARTLY if anything or others else None
            return self.state(source, facts, site, found, methods, why, others + [uncertain(OPEN)] * anything)
        if written:
            return self.state(source, facts, site, [written], [METHOD], UNCONFIRMED, [uncertain(UNCONFIRMED)])
        if not others and isinstance(meaning, Outside):
            # ty has no type for it, and the source says whose it is.
            others, anything = [self.outside(source.path, meaning.name)], False
        why = (PARTLY if anything else ABROAD) if others else OPEN
        facts.open_end(source, site, why, origins=others + [uncertain(OPEN)] * (anything or not others))
        return []

    def state(
        self, source: Source, facts: Facts, site: Site, found: Sequence[Declared], methods: Sequence[str], why: str | None,
        others: Sequence[dict],
    ) -> list[Declared]:
        """Links to `found`. With `why` the site has a gap too, and where
        another target is possible each link holds for its own case only."""
        under = [SEVERAL] if why in (PARTLY, BASES) or len(found) > 1 else []
        facts.refer(source, site, [{**self.to(one), "condition": under[0] if under else None} for one in found] + list(others))
        evidence = [facts.record(site.span, method) for method in methods]
        for one in found:
            facts.edge(source, site, one.key, one.path, evidence, under)
        if why:
            facts.gap(source, site, why, partial=True)
        return list(found)

    # The relations.

    def confirm(self, source: Source, module: Module, facts: Facts) -> None:
        """Hold the links of the imports against what ty finds."""
        kept = []
        for edge in facts.edges:
            answer = self.answer(source.path, named_module(module, edge, facts))
            files = {one.path for one in answer[0] if one.path} if answer else set()
            abroad = sorted({one.module for one in answer[0] if one.module}) if answer else []
            place = facts.evidence[edge["evidence"][0]]["span"]
            if edge["target_path"] in files:
                edge["evidence"].append(facts.record(place, DEFINITION))
            elif files or abroad:
                site = Site(edge["expression"], place, tuple(edge["conditions"]))
                either = sorted({edge["target_path"], *files})
                facts.gap(source, site, DISAGREE, either)
                facts.refer(source, site, [*map(internal, either), *(self.outside(source.path, name) for name in abroad)])
                continue
            kept.append(edge)
        facts.edges = kept

    def declare(self, source: Source, module: Module, facts: Facts) -> None:
        for declared in module.declared:
            facts.nodes.append(declared.node())
            relation = "CONTAINS" if declared.parent else "DEFINES"
            line, start = declared.at
            place = spanned((line, start + 1, line, start + 1 + len(declared.name.encode())))
            site = Site(
                f"{declared.native} {declared.name}", place, (), None, relation,
                declared.parent.key if declared.parent else None, "declaration",
            )
            if relation in self.relations:
                facts.refer(source, site, [internal(declared.path, declared.key)])
                facts.edge(source, site, declared.key, declared.path, [facts.record(place, METHOD, exact=True)])

    def inherit(self, source: Source, module: Module, facts: Facts) -> None:
        for declared in module.declared:
            known: list[Declared | None] = []
            for base in declared.bases:
                site = Site(module.text(base), span(base), (), None, "INHERITS", declared.key, "definition")
                scope = declared.scope.parent or module.scope
                found = self.settle(source, module, facts, site, scope, base)
                plain = base.value if isinstance(base, ast.Subscript) else base
                name = self.program.dotted(module, scope, plain)
                if name not in ("builtins.object", "typing.Generic", "typing.Protocol"):
                    known.append(found[0] if len(found) == 1 and found[0].is_class else None)
            if declared.is_class:
                self.bases.asked[declared.key] = known

    def override(self, source: Source, module: Module, facts: Facts) -> None:
        for declared in module.declared:
            if not declared.is_class or not declared.bases:
                continue
            order, unknown = self.bases.order(declared)
            missing = False
            for own in module.declared:
                if own.parent is not declared or own.is_class:
                    continue
                line, start = own.at
                place = spanned((line, start + 1, line, start + 1 + len(own.name.encode())))
                site = Site(f"{own.native} {own.name}", place, (), None, "OVERRIDES", own.key, "declared bases")
                hidden = next((found for one in order[1:] if (found := one.member(own.name)) and not found.is_class), None)
                if hidden:
                    others = [uncertain(BASES)] if unknown else []
                    self.state(source, facts, site, [hidden], ["declared bases"], BASES if unknown else None, others)
                missing = missing or not hidden
            if unknown and missing:
                first = declared.bases[0]
                site = Site(module.text(first), span(first), (), None, "OVERRIDES", declared.key, "declared bases")
                facts.open_end(source, site, BASES)

    def patch(self, source: Source, module: Module, facts: Facts, spot: Spot) -> None:
        """`monkeypatch.setattr` and its kin, and every form of `mock.patch`."""
        call = spot.call
        assert call is not None, "kept for its arguments"
        form = self.form(module, spot)
        if form is None:
            return
        site = self.site(module, spot, "PATCHES")
        words = {one.arg: one.value for one in call.keywords}
        values = list(call.args)
        if form in ("mapping", "receiver") or not values:
            why = {"mapping": "it changes an item of a mapping"}.get(form, "its receiver is not known to patch")
            facts.open_end(source, site, why)
            return
        target = values.pop(0)
        path = constant(target)
        holder: Meaning | None
        if isinstance(path, str):
            owner, _, name = path.rpartition(".")
            holder, shown = self.program.named(source.path, owner) if owner else None, path
            if isinstance(holder, Outside):
                holder = self.walked(source.path, owner)
        else:
            given = constant(values.pop(0)) if values else constant(words.get("name", words.get("attribute")))
            if not isinstance(given, str):
                facts.open_end(source, site, "the patched name is not written out")
                return
            name, shown = given, f"{module.text(target)}.{given}"
            holder = self.program.meaning(module, spot.scope, target) or self.typed(source.path, target)
        site = Site(shown, site.span, site.conditions, None, "PATCHES", site.source, "patched name")
        replacement = values[0] if values else words.get("value", words.get("new"))
        if form == "delete":
            replacement = None
        if holder is None or (isinstance(holder, Declared) and not holder.is_class):
            facts.open_end(source, site, "the object it changes is not known")
            return
        if isinstance(holder, Outside):
            facts.open_end(source, site, ABROAD, origins=[self.outside(source.path, holder.name)])
            return
        file, changed, original = self.changed(source.path, holder, name)
        if file is None:
            facts.open_end(source, site, "the object has no such name", [holder.path])
            return
        if isinstance(changed, Declared):
            origin, node = self.to(changed), changed.key
        else:
            origin, node = internal(file), key(file)
        under = [f"the name is {original}"] if original and original != node else []
        facts.refer(source, site, [origin])
        evidence = [facts.record(site.span, "patch target")]
        if replacement is not None:
            new = Site(module.text(replacement), span(replacement), (), None, "PATCHES", site.source, "replacement")
            facts.refer(source, new, [self.replaced(source.path, module, spot, replacement)])
            evidence.append(facts.record(new.span, "patch replacement"))
        facts.edge(source, site, node, file, evidence, under)

    def form(self, module: Module, spot: Spot) -> str | None:
        """What kind of patch a callee is; None for something else."""
        func = spot.expression
        name = self.program.dotted(module, spot.scope, func) or ""
        found = re.fullmatch(r"(?:unittest\.)?mock\.patch(?:\.(\w+))?", name)
        if found:
            return {None: "mock", "object": "mock"}.get(found[1], "mapping")
        if not isinstance(func, ast.Attribute) or func.attr not in ("setattr", "delattr", "setitem", "delitem"):
            return None
        if not patches(spot.scope, func.value):
            return "receiver"
        return {"setattr": "set", "delattr": "delete"}.get(func.attr, "mapping")

    def walked(self, path: str, dotted: str) -> Meaning | None:
        """What a dotted text names: the longest module, then its members."""
        parts = dotted.split(".")
        for end in range(len(parts) - 1, 0, -1):
            found = self.program.named(path, ".".join(parts[:end]))
            if isinstance(found, File):
                meaning: Meaning | None = found
                for name in parts[end:]:
                    meaning = meaning and self.program.member(path, meaning, name)
                return meaning
        return Outside(dotted)

    def typed(self, path: str, expression: ast.expr) -> Meaning | None:
        """The class or module an expression is, by ty."""
        answer = self.answer(path, token(expression))
        if answer is None or any(one.anything for one in answer[1]):
            return None
        found = self.declarations(answer[0])
        if len(found) == 1 and len(answer[0]) == 1 and found[0].is_class:
            return found[0]
        modules = [one for one in answer[0] if one.path and one.at == (1, 0)]
        return File(modules[0].path) if len(modules) == len(answer[0]) == 1 and modules[0].path else None

    def changed(self, path: str, holder: File | Declared, name: str) -> tuple[str | None, Declared | None, str | None]:
        """The file whose binding `name` a patch of `holder` changes, its node
        if it has one, and what the name meant before."""
        if isinstance(holder, Declared):
            for one in self.bases.order(holder)[0]:
                if name in one.scope.names:
                    found = one.member(name)
                    own = found if one is holder and found else holder
                    return holder.path, own, found.key if found else None
            return None, None, None
        module = self.program.module(holder.path)
        meaning = self.program.member(path, holder, name)
        if module is None or (name not in module.scope.names and meaning is None):
            return None, None, None
        if isinstance(meaning, Declared):
            own = meaning if meaning.path == holder.path else None
            return holder.path, own, meaning.key
        return holder.path, None, key(meaning.path) if isinstance(meaning, File) else None

    def replaced(self, path: str, module: Module, spot: Spot, value: ast.expr) -> dict:
        """Where the replacement comes from."""
        if isinstance(value, ast.Lambda):
            return self.to(spot.owner) if spot.owner else internal(path)
        meaning = self.program.meaning(module, spot.scope, value)
        if isinstance(meaning, Declared):
            return self.to(meaning)
        if isinstance(meaning, File):
            return internal(meaning.path)
        return self.outside(path, meaning.name) if isinstance(meaning, Outside) else uncertain("a value made at run time")

    def fixtures(self) -> None:
        tests = Pytest(self.program, self.bases)
        tests.run()
        for request, found in sorted(tests.requests.items(), key=lambda one: repr(one[0])):
            source = self.sources.get(request.path)
            if source is None:
                continue
            facts = self.facts[request.path]
            site = Site(
                request.expression, spanned(request.span), request.conditions, None, "USES_FIXTURE", request.source,
                "fixture visibility",
            )
            # The link, and where it holds when it does not hold everywhere.
            links = {(keys[0], where) for keys, used in found.items() if len(keys) == 1 for where in (used if len(found) > 1 else [""])}
            open_keys = sorted({one for keys in found if len(keys) != 1 for one in keys})
            incomplete = any(len(keys) != 1 for keys in found)
            origins = [
                {**self.to(tests.functions[one]), "condition": f"used in {where}" if where else None} for one, where in sorted(links)
            ]
            why = "the requested name is not written out"
            if request.name is not None:
                why = "more than one fixture has this name" if open_keys else "no fixture of the candidate is visible under this name"
            if request.method == "pytest table":
                # The expression is the same for every row.
                why = ", ".join([f"{why}: {request.name}", *request.conditions[-1:]])
            if incomplete:
                origins += [self.to(tests.functions[one]) for one in open_keys] or [uncertain(why)]
            facts.refer(source, site, origins)
            if links:
                evidence = [facts.record(site.span, request.method)]
                for one, where in sorted(links):
                    facts.edge(source, site, one, tests.functions[one].path, evidence, [f"used in {where}"] if where else [])
            if incomplete:
                facts.gap(source, site, why, {tests.functions[one].path for one in open_keys}, partial=bool(links))


def named_module(module: Module, edge: dict, facts: Facts) -> tuple[int, int] | None:
    """Where the last part of the module an import names stands."""
    place = facts.evidence[edge["evidence"][0]]["span"]
    line, start = place["start_line"], place["start_column"] - 1
    text = module.lines[line - 1]
    found = re.compile(rb"from\s+[.\s]*(?:\w+\.)*(?!import\b)(\w+)\s+import\b").match(text, start)
    if found is None and text[start : start + 5] != b"from ":
        found = re.compile(rb"(?:\w+\.)*(\w+)").match(text, start)
    return (line, found.start(1)) if found else None


# --- one run ------------------------------------------------------------------

UNREADABLE = (SyntaxError, ValueError, RecursionError, MemoryError)


def parsed(path: str, content: bytes) -> ast.Module:
    if content.count(b"\r") != content.count(b"\r\n"):
        raise ValueError("a lone carriage return: its lines are not the file's")
    return ast.parse(content, filename=path)


def unread(path: str, error: BaseException) -> Facts:
    """One unreadable file costs its own facts, not the others'."""
    why = error.msg if isinstance(error, SyntaxError) else str(error) or type(error).__name__
    return Facts(gaps=[{"code": "PARSE_FAILED", "path": path, "detail": why, "analyzer": ID}])


def observe(path: str, content: bytes, context: Context) -> Facts:
    """The imports of one file, by its source alone."""
    try:
        facts = Facts()
        imports(Source(path, parsed(path, content), context), facts)
        return facts
    except UNREADABLE as error:
        return unread(path, error)


def environment(given: dict) -> Environment:
    known = given["installed"]
    if known is None:
        return Environment(given["name"], given["open"])
    roots = [(root["name"], frozenset(root["files"])) for root in known["roots"]]
    # Not the library of the base interpreter: ty has the stubs of its own.
    places = [root["place"] for root in known["roots"] if below(root["place"], known["prefix"]) is not None]
    python = ".".join(known["python"].split(".")[:2])
    return Environment(given["name"], given["open"], frozenset(known["builtins"]), roots, places, python)


@dataclass
class Sessions:
    """The ty sessions of one run, one after the other."""

    tool: dict
    scratch: str
    end: float
    started: int = 0
    trees: dict[str, str] = field(default_factory=dict)

    def start(self, namespace: str, deep: Deep) -> Session:
        base = os.path.join(self.scratch, "ty")
        new = namespace not in self.trees
        tree = self.trees.setdefault(namespace, os.path.join(base, str(len(self.trees))))
        # No lookup finds a program nobody imports: it is only a target.
        wanted = dict(deep.targets) | (deep.context.sources if new else {})
        try:
            for path, content in wanted.items():
                if content is not None:
                    # A path of the scratch directory can be a long one.
                    file = "\\\\?\\" + os.path.abspath(os.path.join(tree, path))
                    os.makedirs(os.path.dirname(file), exist_ok=True)
                    with open(file, "wb") as stream:
                        stream.write(content)
        except OSError as error:
            raise Broken(f"its copy of the sources was not written: {error.strerror}") from None
        session = Session(self.tool, base, tree, deep, self.end)
        self.started += 1
        return session


def answer(job_file: str) -> dict:
    started = time.perf_counter()
    with open(job_file, "rb") as stream:
        job = json.loads(stream.read())
    if job["protocol_version"] != PROTOCOL_VERSION:
        raise SystemExit(f"protocol {job['protocol_version']} is not {PROTOCOL_VERSION}")
    with open(job["sources"], "rb") as stream:
        content = stream.read()
    spaces: dict[str, dict[str, bytes | None]] = {}
    targets: dict[str, list[tuple[str, bytes]]] = {}
    for entry in job["entries"]:
        own = None
        if entry["at"] is not None:
            start, size = entry["at"]
            own = content[start : start + size]
        if entry["namespace"] is not None:
            spaces.setdefault(entry["namespace"], {})[entry["path"]] = own
        if entry["context"] is not None:
            assert own is not None, "a target has its bytes"
            targets.setdefault(entry["context"], []).append((entry["path"], own))
    environments = {given["name"]: environment(given) for given in job["environments"]}
    read = time.perf_counter()
    relations = set(job["reference_origins"]["relations"])
    sessions = Sessions(job["tool"], job["roots"][0], started + SESSIONS_SECONDS)
    modules: dict[str, dict[str, Module | None]] = {}
    results: list[dict] = []
    linked: dict[str, Declared] = {}
    for given in job["contexts"]:
        namespace = given["namespace"]
        context = Context(
            spaces.get(namespace, {}), given["roots"], given["rule"] == "LAUNCH", environments.get(given["environment"])
        )
        wanted = targets.get(given["name"], [])
        if relations <= {"IMPORTS"}:
            facts = {path: observe(path, own, context) for path, own in wanted}
        else:
            deep = Deep(context, wanted, relations, modules.setdefault(namespace, {}))
            deep.run(lambda deep, namespace=namespace: sessions.start(namespace, deep))
            facts = deep.facts
            linked |= deep.linked
        results += [
            {
                "path": path,
                "sha256": digest(own),
                "facts": {
                    "edges": facts[path].edges, "evidence": facts[path].evidence, "gaps": facts[path].gaps,
                    "nodes": facts[path].nodes,
                },
                "reference_origins": facts[path].origins,
            }
            for path, own in wanted
        ]
    # A link can end in a file nobody asked about: its nodes go with it.
    asked = {result["path"] for result in results}
    defined: dict[str, list[dict]] = {}
    for _, declared in sorted(linked.items()):
        if declared.path not in asked:
            defined.setdefault(declared.path, []).append(declared.node())
    known = {path: own for space in spaces.values() for path, own in space.items() if own is not None}
    done = time.perf_counter()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "id": ID,
        "version": VERSION,
        "request_id": job["request_id"],
        "candidate": job["candidate"],
        "results": results,
        "definitions": [{"path": path, "sha256": digest(known[path]), "nodes": nodes} for path, nodes in defined.items()],
        "host": host(),
        "tool": {"id": job["tool"]["id"], "version": job["tool"]["version"], "sessions": sessions.started},
        "measured": {"read_ms": round((read - started) * 1000), "analysis_ms": round((done - read) * 1000)},
    }


def host() -> dict:
    """The interpreter this runs on, as its receipt names it."""
    return {"id": "python", "version": ".".join(map(str, sys.version_info[:3]))}


def digest(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def main(arguments: list[str]) -> int:
    if arguments == ["--version"]:
        print(json.dumps({"id": ID, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "host": host()}))
        return 0
    if len(arguments) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    text = json.dumps(answer(arguments[0]), ensure_ascii=False, separators=(",", ":"))
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
