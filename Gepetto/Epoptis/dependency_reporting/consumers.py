# ---
# Header_Standard: "V1.4"
# Title: "Consumer Edge Discovery"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Epoptis.DependencyReporting.Consumers"
# FilePath: "Gepetto/Epoptis/dependency_reporting/consumers.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Counts repo call sites per dependency and observes whether each sits on the boot, deploy or PM-access path, with the criteria for each flag documented beside the code that applies them."
# DocID: "de08d09f2c2c7f58685794d7ea3ba16e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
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
# BOOT PATH: files that run to bring the Workbench up on this host. Criterion:
#   the dependency is referenced by setup.ps1 (bootstrap) or by the
#   operator entry and the campaign behind it (service launch).
BOOT_PATH_FILES = (
    "Gepetto/setup.ps1",
    "Gepetto/bin/gepetto.cmd",
    "Gepetto/EC/bootstrap/__main__.py",
)

# DEPLOY PATH: files that ship or activate a bundle on a device target.
#   Criterion: referenced by the device-agent deploy package or its on-target
#   activation script.
DEPLOY_PATH_FILES = (
    "Gepetto/EC/device_agents/deploy/ops.py",
    "Gepetto/EC/device_agents/deploy/__main__.py",
    "Gepetto/EC/device_agents/deploy/build.py",
    "Gepetto/EC/device_agents/deploy/remote/activate.sh",
    "Gepetto/EC/device_agents/deploy/remote/bundle_verify.py",
)

# PM-ACCESS PATH: the chain by which an external client reaches PM/engineering
#   files. Criterion: referenced by the MCP adapter or the tunnel wrappers that
#   spawn it.
PM_ACCESS_PATH_FILES = (
    "Gepetto/EC/file_service/adapters/mcp_adapter.py",
    "Gepetto/EC/Tools/OpenAITunnelclient/start_chatgpt_mcp.cmd",
    "Gepetto/EC/Tools/OpenAITunnelclient/start_tunnel.cmd",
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

SCANNED_SUFFIXES = (".ps1", ".cmd", ".bat", ".sh", ".py", ".toml", ".yaml", ".yml", ".json", ".md", ".vbs")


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


def scan(rows: tuple[dict, ...], repo_root: Path) -> dict[str, ConsumerFacts]:
    """Grep the repository once, attributing every hit to the rows it names."""
    patterns = {
        row["id"]: re.compile("|".join(re.escape(t) for t in _search_terms(row)), re.IGNORECASE)
        for row in rows
    }
    facts = {row["id"]: ConsumerFacts() for row in rows}
    self_dir = repo_root / "Gepetto" / "Epoptis" / "dependency_reporting"

    for path in repo_root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SCANNED_SUFFIXES:
            continue
        if _is_excluded(path, repo_root):
            continue
        # The reporter naming a dependency is not a consumer edge; excluding
        # itself keeps the count about the system rather than about this tool.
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
        f.on_boot_path = OBSERVED if edges & set(BOOT_PATH_FILES) else UNKNOWN
        f.on_deploy_path = OBSERVED if edges & set(DEPLOY_PATH_FILES) else UNKNOWN
        f.on_pm_access_path = OBSERVED if edges & set(PM_ACCESS_PATH_FILES) else UNKNOWN
    return facts
