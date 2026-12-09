"""Architecture guard for direct production runtime-ENV access."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from os_organism.config.env_registry import (
    DIRECT_ENV_REGISTRY,
    SOURCE_OVERRIDES,
    EnvReason,
)

ROOT = Path(__file__).resolve().parents[3]
EXCLUDED = ("/tests/", "/E3/", "/.venv/", "/Z_Archiv/", "/__pycache__/")


def _production_python() -> list[Path]:
    return [
        path
        for path in (ROOT / "os_organism").rglob("*.py")
        if not any(part in path.as_posix() for part in EXCLUDED)
    ]


def _direct_reads(path: Path) -> set[tuple[str, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    relative = path.relative_to(ROOT).as_posix()
    found: set[tuple[str, str]] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            base = node.func.value
            is_getenv = node.func.attr == "getenv" and isinstance(base, ast.Name) and base.id == "os"
            is_environ_get = (
                node.func.attr == "get"
                and isinstance(base, ast.Attribute)
                and isinstance(base.value, ast.Name)
                and base.value.id == "os"
                and base.attr == "environ"
            )
            if is_getenv or is_environ_get:
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.add((relative, node.args[0].value))
                else:
                    assert relative == "os_organism/config/loader.py", (
                        f"dynamic ENV read outside canonical source assembly: {relative}:{node.lineno}"
                    )

        if isinstance(node, ast.Subscript):
            value = node.value
            if (
                isinstance(value, ast.Attribute)
                and isinstance(value.value, ast.Name)
                and value.value.id == "os"
                and value.attr == "environ"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
            ):
                found.add((relative, node.slice.value))

        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id != "os" or node.attr != "environ":
                continue
            parent = parents.get(node)
            if isinstance(parent, (ast.Attribute, ast.Subscript)):
                if isinstance(parent, ast.Attribute) and parent.attr == "items":
                    found.add((relative, "ROUTER_*"))
                continue
            found.add((relative, "*"))
    return found


@pytest.mark.os_organism_proof("config.direct_env_registration.oracle")
def test_every_direct_production_env_read_is_registered() -> None:
    discovered: set[tuple[str, str]] = set()
    for path in _production_python():
        discovered.update(_direct_reads(path))

    registered = {
        key for key in DIRECT_ENV_REGISTRY if key[0] != "os_organism/config/loader.py"
    }
    assert discovered == registered


def test_source_override_reason_is_confined_to_canonical_assembly() -> None:
    assert SOURCE_OVERRIDES
    for (path, _name), reason in DIRECT_ENV_REGISTRY.items():
        if reason is EnvReason.SOURCE_OVERRIDE:
            assert path == "os_organism/config/loader.py"
