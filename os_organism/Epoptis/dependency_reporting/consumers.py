"""Where each dependency is actually used, observed from the repository.

The three path flags answer "what breaks if this is missing", which is the
question a dependency inventory exists to answer. They are deliberately
``observed | unknown`` rather than ``true | false``: this module greps a fixed
set of files, so a negative result means "not seen on that path by these
criteria", never "provably absent". Encoding that as ``false`` would be a
stronger claim than the evidence supports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

OBSERVED = "observed"
UNKNOWN = "unknown"

# --- path criteria -------------------------------------------------------
#
# ``{package}`` is the scanned tree's code package, the layout ``scan`` is given
# (``worlds.observed_package``); the other paths are relative to its root.
#
# BOOT PATH: files that run to bring the Workbench up on this host. Criterion:
#   the dependency is referenced by setup.ps1 (bootstrap) or by the
#   operator entry and the campaign behind it (service launch). The operator
#   entry is the release-level bin/os.cmd, which holds the start logic.
BOOT_PATH_FILES = (
    "{package}/setup.ps1",
    "bin/os.cmd",
    "{package}/EC/bootstrap/__main__.py",
)

# DEPLOY PATH: files that ship or activate a bundle on a device target.
#   Criterion: referenced by the device-agent deploy package or its on-target
#   activation script.
DEPLOY_PATH_FILES = (
    "{package}/EC/device_agents/deploy/ops.py",
    "{package}/EC/device_agents/deploy/__main__.py",
    "{package}/EC/device_agents/deploy/build.py",
    "{package}/EC/device_agents/deploy/remote/activate.sh",
    "{package}/EC/device_agents/deploy/remote/bundle_verify.py",
)

# PM-ACCESS PATH: the chain by which an external client reaches PM/engineering
#   files. Criterion: referenced by the MCP adapter. The tunnel wrappers that
#   spawn it live in the machine-local drop under the tools root, outside the
#   repository this scan walks, so they cannot be listed here.
PM_ACCESS_PATH_FILES = (
    "{package}/EC/file_service/adapters/mcp_adapter.py",
)

# Directories never scanned for call sites: build output, caches, vendored
# third-party trees and the excluded Spark/LLM surfaces (operator rulings
# R1/R2). Keeping this list here rather than inline makes the exclusion
# auditable from the report.
EXCLUDED_DIR_PARTS = (
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "var",
    "reports",
    ".upstream_cache",
)

#: The Reporter's own directory below the code package.
_SELF_DIR = ("Epoptis", "dependency_reporting")
#: Files that can consume a dependency: scripts, configs, Python and JavaScript
#: (the UI's Node tests), compared case-insensitively. Documentation (Markdown) is not one: a mention in prose
#: breaks nothing when the dependency is missing, and a document edit must not
#: change a consumer fact (BL-205 PL ruling 5).
SCANNED_SUFFIXES = (
    ".ps1", ".cmd", ".bat", ".sh", ".py", ".js", ".mjs", ".cjs", ".toml", ".yaml", ".yml", ".json", ".vbs",
)


@dataclass
class ConsumerFacts:
    consumer_count: int = 0
    consumer_edges: list[str] = field(default_factory=list)
    on_boot_path: str = UNKNOWN
    on_deploy_path: str = UNKNOWN
    on_pm_access_path: str = UNKNOWN


def _search_terms(row: dict) -> list[str]:
    """Literal tokens that identify this dependency in a call site.

    Aliases are included because a repo refers to a tool by whatever name the
    call site needed — ``wt.exe``, ``Microsoft.WindowsTerminal`` and ``wt`` are
    the same dependency, and counting only the id would undercount every row.
    """
    terms = {row["id"]}
    for alias in row.get("aliases", []):
        if isinstance(alias, str) and len(alias) >= 2:
            terms.add(alias)
    check = row.get("version_check", {})
    binary = check.get("bin")
    if isinstance(binary, str) and "/" not in binary and "\\" not in binary:
        terms.add(binary)
    return sorted(terms, key=len, reverse=True)


def _is_excluded(path: Path, repo_root: Path) -> bool:
    rel_parts = path.relative_to(repo_root).parts
    return any(part in EXCLUDED_DIR_PARTS for part in rel_parts)


def _bound(files: tuple[str, ...], package: str | None) -> set[str]:
    """The criteria of one tree; with no package, only those outside it."""
    return {path.format(package=package) for path in files if package is not None or "{package}" not in path}


def _own_dir(path: Path, repo_root: Path, package: str | None) -> Path:
    """The Reporter's directory a scanned ``path`` would lie in: below the
    package, or below its first-level directory when there is no package."""
    head = package if package is not None else path.relative_to(repo_root).parts[0]
    return repo_root.joinpath(head, *_SELF_DIR)


def scan(rows: tuple[dict, ...], repo_root: Path, package: str | None = None) -> dict[str, ConsumerFacts]:
    """Grep the repository once, attributing every hit to the rows it names.

    ``package`` is the observed tree's code package (its validated layout,
    BL-205); the Reporter's own directory below it is not a consumer, and the
    path criteria name files below it. ``None`` (no layout validates) is never
    replaced by a guess: criteria below the package are not bound, so a flag
    that rests only on them stays ``unknown``, while root-level criteria still
    apply; the Reporter's directory is recognised below any first-level
    directory of the tree.
    """
    patterns = {
        row["id"]: re.compile("|".join(re.escape(t) for t in _search_terms(row)), re.IGNORECASE)
        for row in rows
    }
    facts = {row["id"]: ConsumerFacts() for row in rows}
    boot, deploy, pm_access = (_bound(files, package)
                               for files in (BOOT_PATH_FILES, DEPLOY_PATH_FILES, PM_ACCESS_PATH_FILES))

    for path in repo_root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SCANNED_SUFFIXES:
            continue
        if _is_excluded(path, repo_root):
            continue
        # The reporter naming a dependency is not a consumer edge; excluding
        # itself keeps the count about the system rather than about this tool.
        self_dir = _own_dir(path, repo_root, package)
        if self_dir in path.parents or path == self_dir:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = path.relative_to(repo_root).as_posix()
        for row_id, pattern in patterns.items():
            if pattern.search(text):
                facts[row_id].consumer_count += 1
                facts[row_id].consumer_edges.append(rel)

    for row_id, f in facts.items():
        edges = set(f.consumer_edges)
        f.consumer_edges = sorted(edges)
        f.consumer_count = len(edges)
        f.on_boot_path = OBSERVED if edges & boot else UNKNOWN
        f.on_deploy_path = OBSERVED if edges & deploy else UNKNOWN
        f.on_pm_access_path = OBSERVED if edges & pm_access else UNKNOWN
    return facts
