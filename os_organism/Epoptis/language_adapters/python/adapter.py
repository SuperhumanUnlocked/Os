"""The Python language adapter of the source analysis (BL-207 AP-3).

One run answers one job file of the Observer's Guard: which file each `import`
of the target files names. Every byte comes from the job; nothing is imported,
executed or looked up on disk. The package contract, the resolution rule and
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

ID = "python"
VERSION = "2"
PROTOCOL_VERSION = 2
METHOD = "ast"
MARKER = "__init__.py"


@dataclass(frozen=True)
class Context:
    """What the names of one resolution context are looked up in: the Python
    files it can see (of most only the name is known) and the lookup roots.
    `launch`: they are those of a known command, in its order."""

    sources: Mapping[str, bytes | None]
    roots: Sequence[str] = ("",)
    launch: bool = False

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

    def link(self, source: Source, target: str, site: "Site", exact: bool) -> None:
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

    def open_end(self, source: Source, site: "Site", why: str, candidates: Sequence[str] = ()) -> None:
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


def imports(source: Source, facts: Facts) -> None:
    for node, conditions in import_sites(source.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                site = Site(f"import {ast.unparse(alias)}", span(alias), conditions)
                absolute(source, facts, site, alias.name.split("."))
        else:
            from_import(source, facts, node, conditions)


def absolute(source: Source, facts: Facts, site: Site, parts: list[str]) -> str | None:
    """Link an absolute module name if exactly one file can be meant."""
    found = source.context.located(source.path, parts)
    if not found:
        facts.open_end(source, site, "no module of the candidate at the lookup roots")
    elif len(found) > 1:
        facts.open_end(source, site, "more than one module of the candidate has this name", sorted(found))
    elif parts[0] in sys.stdlib_module_names:
        facts.open_end(source, site, "the standard library has a module of this name too", found)
    else:
        facts.link(source, found[0], site, exact=False)
        return found[0]
    return None


def from_import(source: Source, facts: Facts, node: ast.ImportFrom, conditions: tuple[str, ...]) -> None:
    """Link the module after `from`, and each name that can only be a submodule."""
    context, relative = source.context, bool(node.level)
    site = Site(ast.unparse(node), span(node), conditions)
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
                named = Site(expression, span(alias), conditions)
                yield named, alias.name, inside(alias.name)

    if parts:
        found = named_in(parts)
    else:
        found = [path for path in [joined(base, MARKER)] if path in context.sources]
    if len(found) > 1:
        facts.open_end(source, site, "more than one module of the candidate has this name", sorted(found))
    elif found and not relative and parts[0] in sys.stdlib_module_names:
        facts.open_end(source, site, "the standard library has a module of this name too", found)
    elif found:
        provider = found[0]
        facts.link(source, provider, site, exact=relative)
        if provider.rpartition("/")[2] != MARKER:
            return
        if any(alias.name == "*" for alias in node.names):
            facts.open_end(source, site, "`*` of a package can load submodules")
        for named, name, inside in submodules(lambda name: context.found(parent(provider), [name])):
            if len(inside) == 1 and not may_define(context.sources[provider] or b"", name):
                facts.link(source, inside[0], named, exact=relative)
            elif inside:
                facts.open_end(source, named, "a submodule, or a name the package defines", sorted({provider, *inside}))
    else:
        # A directory without a marker is a namespace package: it has no file
        # of its own, and its names can only be submodules.
        inside = list(submodules(lambda name: named_in([*parts, name])))
        known = relative or parts[0] not in sys.stdlib_module_names
        if known and len(inside) == len(node.names) and all(len(paths) == 1 for _, _, paths in inside):
            for named, _, paths in inside:
                facts.link(source, paths[0], named, exact=relative)
        else:
            facts.open_end(source, site, "no module of the candidate at the lookup roots")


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
    contexts = {
        given["name"]: Context(spaces.get(given["namespace"], {}), given["roots"], given["rule"] == "LAUNCH")
        for given in job["contexts"]
    }
    read = time.perf_counter()
    results = [
        {
            "path": path,
            "sha256": "sha256:" + hashlib.sha256(own).hexdigest(),
            "facts": {**vars(observe(path, own, contexts[name])), "nodes": []},
        }
        for path, own, name in targets
    ]
    done = time.perf_counter()
    return {
        "protocol_version": PROTOCOL_VERSION,
        "id": ID,
        "version": VERSION,
        "request_id": job["request_id"],
        "candidate": job["candidate"],
        "results": results,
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
