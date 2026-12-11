"""Read-only observation of the product tree: test set, collection, import map, test subjects.

Nothing here writes. Git is asked only read verbs, with optional locks off so
`status` cannot refresh the index; pytest only collects, with bytecode and the
cache provider off, from the product root so its own `pytest.ini` applies.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

# Subject classes, in the order a tie is spelled.
PRODUCT_CODE = "Produktcode"
ENGINE = "Engine"
TEST_CODE = "Testcode"
CATALOG = "Katalog"
SUBJECTS = (PRODUCT_CODE, ENGINE, TEST_CODE, CATALOG)

# The gate/controller code a product test can name: hooks, the lane controller
# and wrapper, and the hygiene checkers the gates call. Release tooling is
# product (it ships), so it stays Produktcode.
ENGINE_PREFIXES = (".githooks/", "tools/dev-lanes")
ENGINE_FILES = frozenset({
    "tools/lane-exec.ps1", "tools/check_import_boundaries.py", "tools/check-gitattributes.py",
    ".gitattributes", "pytest.ini",
})
# Declarations the gate engine reads: the import map and the ownership inventory.
CATALOG_PREFIXES = ("os_organism/E3/quality/",)
CATALOG_FILES = frozenset({"os_organism/E3/devtools/ownership_inventory.json"})

CONSUMER_MAP = "os_organism/E3/quality/catalog_consumers.json"
ASSESSMENT_ROOT = "os_organism/E3/assessment"
NODE_TEST_SUFFIXES = (".test.js", ".test.cjs", ".test.mjs")
_DOTTED = re.compile(r"os_organism(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
_JS_IMPORT = re.compile(r"""(?:from\s+|require\(\s*|import\(\s*)['"]([^'"]+)['"]""")
GIT_TIMEOUT = 120.0


class ObservationError(RuntimeError):
    """The observed root cannot be read the way the report needs."""


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ("git", "--no-optional-locks", "-C", str(root), *args),
        capture_output=True, timeout=GIT_TIMEOUT, check=False,
    )
    if result.returncode != 0:
        raise ObservationError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', 'replace').strip()}")
    return result.stdout.decode("utf-8", "replace")


def tracked_files(root: Path) -> list[str]:
    return sorted(p for p in git(root, "ls-files", "-z").split("\0") if p)


def worktree_state(root: Path) -> dict[str, object]:
    status = git(root, "status", "--porcelain", "--untracked-files=all")
    return {
        "head": git(root, "rev-parse", "HEAD").strip(),
        "branch": git(root, "branch", "--show-current").strip() or None,
        "porcelain": status,
        "dirty_entries": len([line for line in status.splitlines() if line.strip()]),
    }


def dirty_paths(porcelain: str) -> frozenset[str]:
    """Paths `git status --porcelain` names, both sides of a rename included."""
    out = set()
    for line in porcelain.splitlines():
        if len(line) > 3:
            out.update(p.strip().strip('"') for p in line[3:].split(" -> "))
    return frozenset(out)


def git_common_dir(root: Path) -> Path:
    return Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())


def is_ignored(root: Path, path: Path) -> bool:
    result = subprocess.run(
        ("git", "--no-optional-locks", "-C", str(root), "check-ignore", "-q", "--no-index", str(path)),
        capture_output=True, timeout=GIT_TIMEOUT, check=False,
    )
    return result.returncode == 0


# --- the counting universe ----------------------------------------------------

def is_venv(path: str) -> bool:
    return any(part in (".venv", "venv") for part in path.split("/"))


def in_test_tree(path: str) -> bool:
    """A `tests` or `live_tests` folder between `os_organism/` and the file name."""
    return any(part in ("tests", "live_tests") for part in path.split("/")[1:-1])


def is_node_test(path: str) -> bool:
    return path.endswith(NODE_TEST_SUFFIXES)


def test_code(tracked: list[str], collected_modules: set[str]) -> set[str]:
    """Test code under `os_organism/`: test trees, collected modules, every conftest, node tests.

    This is the Baseline's file rule restated without the gate catalog: there a
    file was test code when a member selector named it, when it was a collected
    module or conftest under a directory selector, or when it sat in a tests
    tree, and the Epoptis `live_tests/` folder was ruled test code on top. Every
    file selector that lies outside a tests tree is a collected module or a node
    test, so the two readings select the same files.
    """
    return {
        p for p in tracked
        if p.startswith("os_organism/") and not is_venv(p)
        and (in_test_tree(p) or p in collected_modules or p.rsplit("/", 1)[-1] == "conftest.py" or is_node_test(p))
    }


def production_code(tracked: list[str], tests: set[str]) -> set[str]:
    return {p for p in tracked if p.startswith("os_organism/") and p.endswith(".py") and p not in tests and not is_venv(p)}


def world_of(path: str) -> str:
    """`os_organism/<X>/...` -> X; a file directly under `os_organism/` -> os_organism; outside -> (repository)."""
    parts = path.split("/")
    if parts[0] != "os_organism":
        return "(repository)"
    return parts[1] if len(parts) > 2 else "os_organism"


def owner_folder(path: str) -> str:
    """The folder that owns a test: `<world>/<package>` unless the test sits in the world's own tests."""
    parts = path.split("/")
    if parts[0] != "os_organism" or len(parts) < 3:
        return world_of(path)
    if len(parts) > 3 and parts[2] not in ("tests", "live_tests"):
        return f"{parts[1]}/{parts[2]}"
    return parts[1]


# --- collection ---------------------------------------------------------------

@dataclass(frozen=True)
class World:
    name: str
    interpreter: Path
    targets: tuple[str, ...]


def product_worlds(root: Path, root_python: Path | None = None) -> tuple[World, ...]:
    """The two pytest worlds: root (everything but assessment) and assessment (its own venv)."""
    python = root_python or root / ".venv/Scripts/python.exe"
    return (
        World("root", python, ("os_organism", f"--ignore={ASSESSMENT_ROOT}")),
        World("assessment", root / ASSESSMENT_ROOT / ".venv/Scripts/python.exe", (ASSESSMENT_ROOT,)),
    )


@dataclass
class Collection:
    world: str
    argv: list[str]
    nodes: set[str] = field(default_factory=set)
    exit_code: int | None = None
    seconds: float | None = None
    unknown: str | None = None


def parse_collection(text: str) -> set[str]:
    nodes = set()
    for line in text.splitlines():
        node = line.strip().replace("\\", "/")
        if node.startswith("os_organism/") and "::" in node:
            nodes.add(node)
    return nodes


def collect(root: Path, world: World, timeout: float) -> Collection:
    import time

    argv = [str(world.interpreter), "-B", "-m", "pytest", "--collect-only", "-q", "--no-header",
            "-p", "no:cacheprovider", *world.targets]
    out = Collection(world.name, argv)
    if not world.interpreter.is_file():
        out.unknown = f"interpreter missing: {world.interpreter}"
        return out
    started = time.perf_counter()
    try:
        result = subprocess.run(argv, cwd=root, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        out.unknown = f"collection exceeded {timeout:.0f} s"
        return out
    out.seconds = round(time.perf_counter() - started, 3)
    out.exit_code = result.returncode
    out.nodes = parse_collection(result.stdout.decode("utf-8", "replace"))
    # 0 = collected, 5 = nothing collected; anything else means part of the tree
    # did not import, so the count would silently miss its modules.
    if result.returncode not in (0, 5):
        tail = result.stdout.decode("utf-8", "replace").strip().splitlines()[-3:]
        out.unknown = f"pytest --collect-only exit {result.returncode}: {' | '.join(tail)}"
    return out


# --- import map ---------------------------------------------------------------

def load_consumer_map(raw: bytes | None) -> tuple[dict[str, set[str]] | None, str | None]:
    """test module -> production modules it reaches, inverted from the committed map."""
    if raw is None:
        return None, f"{CONSUMER_MAP} absent"
    try:
        data = json.loads(raw.decode("utf-8"))
        modules = data["modules"]
        if data.get("schema_version") != 1 or not isinstance(modules, dict):
            raise ValueError("unrecognised shape")
        reach: dict[str, set[str]] = {}
        for target, consumers in modules.items():
            for test in consumers["tests"]:
                reach.setdefault(test, set()).add(target)
        return reach, None
    except (ValueError, KeyError, TypeError, UnicodeDecodeError) as error:
        return None, f"{CONSUMER_MAP} not readable as schema 1: {error}"


# --- what a test is about -----------------------------------------------------

def subject_class(target: str, tests: set[str]) -> str:
    if target in ENGINE_FILES or target.startswith(ENGINE_PREFIXES):
        return ENGINE
    if target in CATALOG_FILES or target.startswith(CATALOG_PREFIXES):
        return CATALOG
    if target in tests:
        return TEST_CODE
    return PRODUCT_CODE


def _module_files(dotted: str, tracked: set[str]) -> list[str]:
    base = dotted.replace(".", "/")
    return [p for p in (base + ".py", base + "/__init__.py") if p in tracked]


def _resolve_import(module: str, names: list[str], tracked: set[str]) -> list[str]:
    found = []
    for name in names:
        hit = _module_files(f"{module}.{name}", tracked) if module else _module_files(name, tracked)
        found.extend(hit)
    return found or (_module_files(module, tracked) if module else [])


def _package_of(path: str, level: int) -> str:
    parts = path.split("/")[:-1]
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    return ".".join(parts)


def _resolve_literal(value: str, here: str, tracked: set[str], by_suffix: dict[str, list[str]]) -> list[str]:
    text = value.strip().replace("\\", "/").partition("::")[0]
    if text.startswith("./"):
        text = text[2:]
    if not text or len(text) > 300 or "\n" in text or text.endswith("/"):
        return []
    if text in tracked:
        return [text]
    if "/" in text:
        return list(by_suffix.get(text, ()))[:5]
    if "." not in text.strip("."):
        return []
    folder = PurePosixPath(here).parent
    candidates = [folder / text, folder.parent / text, folder.parent.parent / text, PurePosixPath(text)]
    return [c.as_posix() for c in candidates if c.as_posix() in tracked][:1]


def _joined_path(node: ast.AST) -> str | None:
    """`root / "a" / "b"` or `Path(root, "a", "b")` -> "a/b": the constant tail of a path join."""
    leaves: list[ast.AST] = []
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        stack = [node]
        while stack:
            item = stack.pop()
            if isinstance(item, ast.BinOp) and isinstance(item.op, ast.Div):
                stack.extend((item.right, item.left))
            else:
                leaves.append(item)
    elif isinstance(node, ast.Call) and len(node.args) > 1:
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name in ("Path", "PurePath", "PurePosixPath", "joinpath", "join"):
            leaves = list(node.args)
    tail: list[str] = []
    for leaf in reversed(leaves):
        if not (isinstance(leaf, ast.Constant) and isinstance(leaf.value, str)):
            break
        tail.insert(0, leaf.value.strip("/\\"))
    return "/".join(tail) if len(tail) > 1 else None


def suffix_index(tracked: list[str]) -> dict[str, list[str]]:
    """Every proper path suffix with at least two components -> the tracked paths ending in it."""
    index: dict[str, list[str]] = {}
    for path in tracked:
        parts = path.split("/")
        for i in range(1, len(parts) - 1):
            index.setdefault("/".join(parts[i:]), []).append(path)
    return index


@dataclass
class Subject:
    value: str | None
    breakdown: dict[str, int]
    targets: dict[str, list[str]]
    support_imports: int
    unknown: str | None = None


def references(path: str, raw: bytes, tracked: set[str], by_suffix: dict[str, list[str]], tests: set[str]) -> Subject:
    """What one test module imports and names, classified by subject.

    Imports of test code (conftest, fixtures, helpers borrowed from another test
    module) are how a test is built, not what it is about, so they are counted
    aside. A test that names another test file by path is about test code.
    Strings and constant path joins are read as paths only when they resolve to
    a tracked file, so prose and node ids that name nothing stay out.
    """
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return Subject(None, {}, {}, 0, "not UTF-8")
    found: set[str] = set()
    support = 0
    if is_node_test(path):
        folder = PurePosixPath(path).parent
        for spec in _JS_IMPORT.findall(text):
            if spec.startswith("."):
                target = PurePosixPath(*(folder / spec).parts).as_posix()
                parts: list[str] = []
                for part in target.split("/"):
                    if part == "..":
                        parts = parts[:-1]
                    elif part != ".":
                        parts.append(part)
                target = "/".join(parts)
                found.update(p for p in (target, target + ".js") if p in tracked)
    else:
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            return Subject(None, {}, {}, 0, f"not parseable: {error.msg}")
        # Prose that names a file is not an assertion target.
        prose = {id(n.value) for n in ast.walk(tree)
                 if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
        for node in ast.walk(tree):
            if id(node) in prose:
                continue
            hits: list[str] = []
            if isinstance(node, ast.Import):
                for alias in node.names:
                    hits.extend(_module_files(alias.name, tracked))
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:
                    package = _package_of(path, node.level)
                    module = f"{package}.{module}" if module else package
                hits.extend(_resolve_import(module, [a.name for a in node.names], tracked))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _DOTTED.fullmatch(node.value):
                    hits.extend(_resolve_import(node.value, [], tracked))
                else:
                    found.update(_resolve_literal(node.value, path, tracked, by_suffix))
                continue
            else:
                joined = _joined_path(node)
                if joined:
                    found.update(_resolve_literal(joined, path, tracked, by_suffix))
                continue
            for hit in hits:
                if hit in tests:
                    support += 1
                else:
                    found.add(hit)
    found.discard(path)
    targets: dict[str, list[str]] = {}
    for target in sorted(found):
        targets.setdefault(subject_class(target, tests), []).append(target)
    breakdown = {name: len(targets.get(name, ())) for name in SUBJECTS}
    top = max(breakdown.values(), default=0)
    if top == 0:
        return Subject(None, breakdown, targets, support, "no import or path reference resolves to a tracked file")
    return Subject("+".join(name for name in SUBJECTS if breakdown[name] == top), breakdown, targets, support)
