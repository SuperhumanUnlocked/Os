# ---
# Header_Standard: "V1.4"
# Title: "EC Launch Import Law"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Launch.Tests.ImportLaw"
# FilePath: "Gepetto/EC/launch/tests/test_import_law.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "The instrument imports stdlib and itself, nothing else — checked statically over every module in the package."
# DocID: "ec-launch-import-law-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""An organ import would make this instrument that organ's private code, so the whitelist is
positive: a name that is neither stdlib nor a sibling of this package fails, unread.
"""

import ast
import pathlib
import sys

import pytest

PACKAGE = pathlib.Path(__file__).resolve().parents[1]
PACKAGE_NAME = "Gepetto.EC.launch"

# Everything the instrument is allowed to reach. Sibling modules arrive as relative imports
# and are checked separately, so no Gepetto name belongs in here — ever.
ALLOWED_TOP_LEVEL = frozenset(sys.stdlib_module_names)

# Names that may not appear anywhere in the source text, headers included. The package's own
# dotted name is legitimately in every header, so the organs are named individually.
FORBIDDEN_ROOTS = (
    "Gepetto.E3",
    "Gepetto.EC.registry",
    "Gepetto.M2",
    "Gepetto.MK",
    "Gepetto.persistence",
    "pydantic",
    "fastapi",
    "httpx",
)


def modules():
    return sorted(p for p in PACKAGE.glob("*.py"))


def imported_names(path):
    """(absolute_name, level) for every import form, function-local ones included."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level))
    return found


class TestTheInstrumentImportsStdlibOnly:
    def test_the_package_has_modules_to_check(self):
        assert [p.name for p in modules()] == [
            "__init__.py",
            "docker_bash_projector.py",
            "plan.py",
            "renderer.py",
            "script_plan.py",
            "strategy_vllm.py",
        ]

    @pytest.mark.parametrize("path", modules(), ids=lambda p: p.name)
    def test_no_module_imports_outside_the_whitelist(self, path):
        offenders = [
            name
            for name, level in imported_names(path)
            if level == 0 and name.split(".", 1)[0] not in ALLOWED_TOP_LEVEL
        ]
        assert offenders == [], f"{path.name} reaches {offenders}"

    @pytest.mark.parametrize("path", modules(), ids=lambda p: p.name)
    @pytest.mark.parametrize("root", FORBIDDEN_ROOTS)
    def test_no_module_names_a_forbidden_root_anywhere_in_its_text(self, path, root):
        # Text, not AST: a string used to reach an organ dynamically is the same breach.
        assert root not in path.read_text(encoding="utf-8"), f"{path.name} names {root}"

    @pytest.mark.parametrize("path", modules(), ids=lambda p: p.name)
    def test_every_sibling_import_is_relative(self, path):
        siblings = {p.stem for p in modules()} - {"__init__"}
        for name, level in imported_names(path):
            if name in siblings:
                assert level > 0, f"{path.name} imports {name} absolutely"

    def test_the_loaded_modules_carry_no_organ_reference(self):
        from Gepetto.EC.launch import (
            docker_bash_projector,
            plan,
            renderer,
            script_plan,
            strategy_vllm,
        )

        for module in (docker_bash_projector, plan, renderer, script_plan, strategy_vllm):
            assert module.__name__.startswith(PACKAGE_NAME)
            for name in dir(module):
                attribute = getattr(module, name)
                origin = getattr(attribute, "__module__", "") or ""
                assert not origin.startswith("Gepetto.E3"), f"{module.__name__}.{name}"

    def test_the_projector_cannot_reach_a_serializer_for_the_payload(self):
        """Opacity is an import-law question too: json is stdlib, so the whitelist admits it —
        the payload's schema owner stays the only owner because this module never imports it."""
        projector = PACKAGE / "docker_bash_projector.py"
        # `from . import plan` reports an empty module name; the sibling itself is checked by
        # the relative-import test above.
        reached = {name for name, _level in imported_names(projector)} - {""}
        assert "json" not in reached
        assert reached <= {"base64", "__future__"}
