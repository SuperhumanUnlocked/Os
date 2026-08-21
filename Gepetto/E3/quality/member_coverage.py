# ---
# Header_Standard: "V1.4"
# Title: "Pytest Member Coverage Trace"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityMemberCoverage"
# FilePath: "Gepetto/E3/quality/member_coverage.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Repo-owned pytest plugin and the single production authority that binds pytest-family ProviderBatch members to reported node ids."
# DocID: "bl136-quality-member-coverage-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityCatalog", "Gepetto.E3.QualityContracts", "Gepetto.E3.QualityIdentity"]
# DependsOn: []
# ---

"""Bind pytest-family batch members to one invocation's reported node ids.

The pytest plugin itself is the stdlib module ``gepetto_node_trace``, loaded by
explicit ``-p`` after the quality directory is placed on PYTHONPATH.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from .catalog import FULL_PYTEST_PROVIDER, PYTEST_PROVIDER
from .catalog_devinfra import ELEVATED_PYTEST_PROVIDER
from .contracts import EvidencePlan, ProviderBatch, ProviderOutcome
from .gepetto_node_trace import PLUGIN_MODULE, TRACE_OPTION, TRACE_SCHEMA
from .identity import ContractError

PLUGIN_DIR = Path(__file__).resolve().parent
PYTEST_FAMILY_PROVIDERS = frozenset({
    PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, FULL_PYTEST_PROVIDER,
})
_ELEVATED_PREFIX = "pytest-elevated:"
_PYTEST_PREFIX = "pytest:"


def node_trace_path(plan: EvidencePlan, batch: ProviderBatch) -> Path:
    """External trace path derived from plan digest and batch identity.

    The same identities already travel with an elevated T3 run (plan file +
    batch id in control state). Nothing extra is transcribed across shells.
    """
    token = batch.id.partition(":")[2]
    if not token:
        raise ContractError(f"provider batch {batch.id!r} has no deterministic identity token")
    return (
        Path(tempfile.gettempdir())
        / "gepetto-node-trace"
        / f"{plan.plan_digest[-16:]}-{token}.nodeids"
    )


def trace_plugin_argv(plan: EvidencePlan, batch: ProviderBatch) -> tuple[str, ...]:
    """Explicit plugin load + trace path, placed immediately after ``-m pytest``."""
    return (
        "-p", PLUGIN_MODULE,
        f"{TRACE_OPTION}={node_trace_path(plan, batch)}",
    )


def prepare_node_trace(plan: EvidencePlan, batch: ProviderBatch) -> Path | None:
    """Drop a stale trace so a previous PASS cannot cover this invocation."""
    if batch.provider not in PYTEST_FAMILY_PROVIDERS:
        return None
    path = node_trace_path(plan, batch)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        path.unlink()
    for shard in path.parent.glob(path.name + ".shard.*"):
        shard.unlink()
    return path


def trace_path_from_argv(argv: Sequence[str]) -> Path | None:
    prefix = TRACE_OPTION + "="
    for item in argv:
        if item.startswith(prefix):
            return Path(item[len(prefix):])
    return None


def member_selector(member_id: str) -> str:
    """Strip the provider prefix. Elevated must be tested before ``pytest:``."""
    if member_id.startswith(_ELEVATED_PREFIX):
        selector = member_id[len(_ELEVATED_PREFIX):]
    elif member_id.startswith(_PYTEST_PREFIX):
        selector = member_id[len(_PYTEST_PREFIX):]
    else:
        raise ContractError(
            f"member {member_id!r} is not a pytest-family selector"
        )
    if not selector:
        raise ContractError(f"member {member_id!r} has an empty selector")
    return selector.replace("\\", "/")


def selector_matches_nodeid(selector: str, nodeid: str) -> bool:
    """Whether a catalog selector picks up one reported node id.

    The four shapes a member may take -- a directory, a file, a ``file::Class``,
    and a ``file::[Class::]test`` with or without a parametrise suffix -- and
    nothing looser: the separator is always required, so ``TestX`` cannot
    swallow ``TestXY`` and ``Gepetto/E3/tests`` cannot swallow
    ``Gepetto/E3/testsuite``.
    """
    node = nodeid.replace("\\", "/")
    target = selector.replace("\\", "/")
    return (
        node == target
        or node.startswith(target + "::")
        or node.startswith(target + "[")
        or node.startswith(target + "/")
    )


def member_selectors(batch: ProviderBatch) -> tuple[str, ...]:
    return tuple(
        member_selector(item.member_id)
        for item in batch.members
        if item.member_id.startswith(_ELEVATED_PREFIX)
        or item.member_id.startswith(_PYTEST_PREFIX)
    )


def write_node_trace(path: Path, nodeids: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        {"nodeids": sorted(set(nodeids)), "schema": TRACE_SCHEMA},
        separators=(",", ":"),
    ).encode("utf-8")
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_covering_trace_from_argv(argv: Sequence[str], batch: ProviderBatch) -> None:
    """Test/fixture helper: write selectors as node ids for a mocked PASS run."""
    path = trace_path_from_argv(argv)
    if path is None:
        return
    write_node_trace(path, member_selectors(batch))


def load_reported_nodeids(path: Path) -> tuple[str, ...]:
    if not path.is_file():
        raise ContractError(f"pytest node trace is missing: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ContractError(f"pytest node trace is unreadable: {error}") from error
    if not isinstance(raw, dict) or raw.get("schema") != TRACE_SCHEMA:
        raise ContractError("pytest node trace is malformed")
    nodeids = raw.get("nodeids")
    if not isinstance(nodeids, list) or not all(
        isinstance(item, str) and item for item in nodeids
    ):
        raise ContractError("pytest node trace nodeids are malformed")
    return tuple(nodeids)


def require_bound_member_coverage(plan: EvidencePlan, batch: ProviderBatch) -> None:
    """Refuse PASS when any bound pytest-family member reported zero nodes."""
    if batch.provider not in PYTEST_FAMILY_PROVIDERS:
        return
    reported = load_reported_nodeids(node_trace_path(plan, batch))
    uncovered = [
        reference.member_id
        for reference in batch.members
        if not any(
            selector_matches_nodeid(member_selector(reference.member_id), node)
            for node in reported
        )
    ]
    if uncovered:
        raise ContractError(
            "bound pytest-family members reported no pytest node: "
            + ", ".join(uncovered)
        )


def enforce_bound_member_coverage(
    plan: EvidencePlan, batch: ProviderBatch, outcome: ProviderOutcome,
) -> None:
    if outcome is not ProviderOutcome.PASS:
        return
    require_bound_member_coverage(plan, batch)


def plant_member_stubs(lane_root: Path) -> None:
    """Write collectable stub tests for catalog members missing from a fixture tree.

    Disposable T3 repos mirror the quality package but not the suite. Production
    Full pytest still binds the complete catalog, so a stub tree must report a
    node for every bound selector or coverage refuses PASS. Existing files are
    left untouched.
    """
    from .catalog import representative_catalog
    from .contracts import ExecutionContext, PrivilegeLevel

    context = ExecutionContext(
        lane_id="fixture",
        worktree_identity=str(lane_root.resolve()),
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="fixture|0",
        execution_owner="fixture",
        serialized=False,
    )
    planted: dict[str, tuple[set[str], dict[str, set[str]]]] = {}
    for family in representative_catalog(context).families:
        for member in family.members:
            if not member.required:
                continue
            member_id = member.id
            if not (
                member_id.startswith(_ELEVATED_PREFIX)
                or member_id.startswith(_PYTEST_PREFIX)
            ):
                continue
            selector = member_selector(member_id)
            path_part, _, rest = selector.partition("::")
            path_part = path_part.replace("\\", "/").rstrip("/")
            if not path_part.endswith(".py"):
                path_part = path_part + "/test_coverage_stub.py"
            functions, classes = planted.setdefault(path_part, (set(), {}))
            if not rest:
                functions.add("test_coverage_stub")
                continue
            head, _, tail = rest.partition("::")
            head = head.split("[", 1)[0]
            if tail or head.startswith("Test"):
                methods = classes.setdefault(head, set())
                method = tail.split("[", 1)[0] if tail else "test_coverage_stub"
                methods.add(method or "test_coverage_stub")
            else:
                functions.add(head)
    root = lane_root.resolve()
    for relative, (functions, classes) in planted.items():
        target = root / relative
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        current = target.parent
        while current != root and root in current.parents:
            init = current / "__init__.py"
            if not init.exists():
                init.write_text("", encoding="utf-8")
            current = current.parent
        gepetto_init = root / "Gepetto" / "__init__.py"
        if gepetto_init.parent.is_dir() and not gepetto_init.exists():
            gepetto_init.write_text("", encoding="utf-8")
        lines = [
            "# Disposable-repo coverage stub. Not production evidence.\n",
        ]
        for name in sorted(functions):
            lines.append(f"def {name}() -> None:\n    assert True\n")
        for class_name, methods in sorted(classes.items()):
            body = "\n".join(
                f"    def {method}(self) -> None:\n        assert True\n"
                for method in sorted(methods)
            )
            lines.append(f"class {class_name}:\n{body}")
        if not functions and not classes:
            lines.append("def test_coverage_stub() -> None:\n    assert True\n")
        target.write_text("\n".join(lines), encoding="utf-8")


def provider_pythonpath(cwd: Path) -> str:
    """Quality dir first so ``-p gepetto_node_trace`` imports the stdlib plugin."""
    parts = [str(PLUGIN_DIR), str(Path(cwd).resolve())]
    existing = os.environ.get("PYTHONPATH", "")
    if existing:
        parts.append(existing)
    return os.pathsep.join(parts)


def provider_environment(cwd: Path, *, inherit_addopts: bool) -> dict[str, str]:
    """Env for a pytest-family child. Never inherit an outer xdist worker id."""
    environment = dict(os.environ)
    if not inherit_addopts:
        environment.pop("PYTEST_ADDOPTS", None)
    for key in list(environment):
        if key.startswith("PYTEST_XDIST_"):
            environment.pop(key, None)
    environment["PYTHONPATH"] = provider_pythonpath(cwd)
    return environment
