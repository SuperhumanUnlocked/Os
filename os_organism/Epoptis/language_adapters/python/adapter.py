"""The Python language adapter of the source analysis (BL-207 AP-3).

One run answers one job file of the Observer's Guard: which file each `import`
of the target files names, and where every name comes from (its origin). Every
byte and every installed file name comes from the job; nothing is imported,
executed or looked up on disk, and the analyzer the job names is not started. The package contract, the resolution rule and
its limits are in the Observer FACT_SHEET, *Python adapter*.

Usage: adapter.py <job file> | adapter.py --version
"""

import ast
import hashlib
import json
import re
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

ID = "python"
VERSION = "3"
PROTOCOL_VERSION = 3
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


def internal(path: str) -> dict:
    return {"origin": "INTERNAL", "target": key(path), "proof": {"candidate": {"path": path}}}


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

    def refer(self, source: Source, site: "Site", alternatives: Sequence[dict]) -> None:
        """State where the target of one reference comes from."""
        same = [known for known in self.origins if known["span"] == site.span]
        self.origins.append({
            "source": key(source.path),
            "relation": "IMPORTS",
            "span": site.span,
            "discriminator": len(same),
            "alternatives": [
                {
                    "condition": None,
                    "expression": site.expression,
                    "module": site.module,
                    "target": None,
                    "rule": "module lookup" if site.module else "relative import",
                    **alternative,
                }
                for alternative in alternatives
            ],
        })

    def link(self, source: Source, target: str, site: "Site", exact: bool) -> None:
        self.refer(source, site, [internal(target)])
        self.edges.append({
            "source": key(source.path),
            "relation": "IMPORTS",
            "target": key(target),
            "target_path": target,
            "conditions": list(site.conditions),
            "expression": site.expression,
            "evidence": [len(self.evidence)],
        })
        self.evidence.append({
            "span": site.span,
            "analyzer": ID,
            "analyzer_version": VERSION,
            "confidence": "EXACT" if exact else "INFERRED",
            "method": METHOD,
        })

    def open_end(
        self, source: Source, site: "Site", why: str, candidates: Sequence[str] = (), origins: Sequence[dict] = ()
    ) -> None:
        """A reference without one target. Without `origins` of its own it is
        one of the `candidates`, or as open as its target."""
        self.refer(source, site, origins or [internal(path) for path in candidates] or [uncertain(why)])
        self.gaps.append({
            "code": "UNRESOLVED",
            "path": source.path,
            "detail": why,
            "analyzer": ID,
            "candidates": list(candidates),
            "expression": site.expression,
            "relation": "IMPORTS",
            "span": site.span,
        })


@dataclass(frozen=True)
class Site:
    expression: str
    span: dict[str, int]
    conditions: tuple[str, ...]
    # The absolute name it is looked up by; none of a relative one.
    module: str | None = None


def key(path: str) -> str:
    return f"Os:{path}"


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def joined(base: str, name: str) -> str:
    return f"{base}/{name}" if base else name


def span(node: ast.stmt | ast.alias) -> dict[str, int]:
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


# --- one run ------------------------------------------------------------------

# Each reads the tree of one file; no file is parsed twice.
EXTRACTORS: list[Callable[[Source, Facts], None]] = [imports]


def observe(path: str, content: bytes, context: Context) -> Facts:
    try:
        if content.count(b"\r") != content.count(b"\r\n"):
            raise ValueError("a lone carriage return: its lines are not the file's")
        source = Source(path, ast.parse(content, filename=path), context)
        facts = Facts()
        for extract in EXTRACTORS:
            extract(source, facts)
        return facts
    except (SyntaxError, ValueError, RecursionError, MemoryError) as error:
        # One unreadable file costs its own facts, not the others'.
        why = error.msg if isinstance(error, SyntaxError) else str(error) or type(error).__name__
        return Facts(gaps=[{"code": "PARSE_FAILED", "path": path, "detail": why, "analyzer": ID}])


def environment(given: dict) -> Environment:
    known = given["installed"]
    if known is None:
        return Environment(given["name"], given["open"])
    roots = [(root["name"], frozenset(root["files"])) for root in known["roots"]]
    return Environment(given["name"], given["open"], frozenset(known["builtins"]), roots)


def answer(job_file: str) -> dict:
    started = time.perf_counter()
    with open(job_file, "rb") as stream:
        job = json.loads(stream.read())
    if job["protocol_version"] != PROTOCOL_VERSION:
        raise SystemExit(f"protocol {job['protocol_version']} is not {PROTOCOL_VERSION}")
    with open(job["sources"], "rb") as stream:
        content = stream.read()
    spaces: dict[str, dict[str, bytes | None]] = {}
    targets: list[tuple[str, bytes, str]] = []
    for entry in job["entries"]:
        own = None
        if entry["at"] is not None:
            start, size = entry["at"]
            own = content[start : start + size]
        if entry["namespace"] is not None:
            spaces.setdefault(entry["namespace"], {})[entry["path"]] = own
        if entry["context"] is not None:
            assert own is not None, "a target has its bytes"
            targets.append((entry["path"], own, entry["context"]))
    environments = {given["name"]: environment(given) for given in job["environments"]}
    contexts = {
        given["name"]: Context(
            spaces.get(given["namespace"], {}),
            given["roots"],
            given["rule"] == "LAUNCH",
            environments.get(given["environment"]),
        )
        for given in job["contexts"]
    }
    read = time.perf_counter()
    results = []
    for path, own, name in targets:
        found = observe(path, own, contexts[name])
        results.append({
            "path": path,
            "sha256": "sha256:" + hashlib.sha256(own).hexdigest(),
            "facts": {"edges": found.edges, "evidence": found.evidence, "gaps": found.gaps, "nodes": []},
            "reference_origins": found.origins,
        })
    done = time.perf_counter()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "id": ID,
        "version": VERSION,
        "request_id": job["request_id"],
        "candidate": job["candidate"],
        "results": results,
        "definitions": [],
        "tool": {"id": job["tool"]["id"], "version": job["tool"]["version"], "sessions": 0},
        "measured": {"read_ms": round((read - started) * 1000), "analysis_ms": round((done - read) * 1000)},
    }


def main(arguments: list[str]) -> int:
    if arguments == ["--version"]:
        python = ".".join(map(str, sys.version_info[:3]))
        print(json.dumps({"id": ID, "version": VERSION, "protocol_version": PROTOCOL_VERSION, "python": python}))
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
