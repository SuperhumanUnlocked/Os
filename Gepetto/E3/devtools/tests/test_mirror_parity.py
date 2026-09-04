# ---
# Header_Standard: "V1.4"
# Title: "Mirror-List Parity"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.DevTools.Tests.MirrorParity"
# FilePath: "Gepetto/E3/devtools/tests/test_mirror_parity.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Asserts the three hand-maintained mirror lists agree with the collected Gepetto/E3/quality module set and that every mirrored module's intra-package imports close within the list, so a disposable lane root can never be built missing a module it will import."
# DocID: "bl138-e3-mirror-parity-v1"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["pip:pytest"]
# ---

"""The three mirror lists must not drift from the package they mirror.

Lives beside the harnesses it guards rather than in `Gepetto/E3/tests/`: that
directory is bound by `pytest:Gepetto/E3/tests`, whose declared
`deselected_markers=('process',)` covers every node under it, and a member whose
cases are split -- some marked, some not -- is refused by the catalog's own
marker invariant. Marking a 0.2-second AST check `process` would be a false
declaration and would drop it out of the ordinary Full-pytest batch, which is the
run where mirror drift needs catching.

`drill_harness.MIRRORED_MODULES`, `dev_lanes_harness._MIRRORED` and
`test_lane_exec._MIRRORED` each hand-list the production modules copied into a
disposable lane root. Provenance and plan-bound execution import `Gepetto` from
that root, so a module missing from a list is not a cosmetic gap — the child
process fails on import.

Three incidents, none caught by a test:

  * BL-085 AP-1b: a missing entry killed every drill on import, ~76 unrelated
    failures whose cause was nowhere near the message.
  * `catalog_bootstrap.py` was omitted and blocked a T3.
  * `catalog_capabilities.py` was omitted in BL-138 AP-3.2 WO-2 and surfaced
    only when the acceptance sweep ran the plan-bound cases.

The import closure was verified by hand once, years of edits ago, and asserted
nowhere. This file asserts both halves:

  * **parity** — the `Gepetto/E3/quality/*.py` subset of each list equals what is
    actually on disk, so adding a module to the package without adding it to the
    lists fails here rather than three commits later;
  * **closure** — every module a mirrored module imports from inside `Gepetto` is
    itself mirrored, measured by AST rather than by reading, so an import added
    to an already-listed module is caught too.

Closure is the half that matters most: parity alone passes a list that mirrors
every quality module and still omits `devtools/dep_surface.py`, which
`catalog_devinfra` imports.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
QUALITY_DIR = "Gepetto/E3/quality"


def _list_from(module_path: str, name: str) -> tuple[str, ...]:
    """Read a mirror list out of its module by AST, without importing it.

    `test_lane_exec` imports pytest fixtures and resolves PowerShell at import
    time; parsing keeps this guard independent of whether that module can be
    imported in the current environment.
    """
    tree = ast.parse((REPO_ROOT / module_path).read_text(encoding="utf-8"))
    for node in tree.body:
        # Both spellings: `_MIRRORED = (...)` and the annotated
        # `MIRRORED_MODULES: tuple[str, ...] = (...)`.
        if isinstance(node, ast.AnnAssign):
            targets = [node.target]
        elif isinstance(node, ast.Assign):
            targets = node.targets
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id == name and node.value is not None:
                return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"{module_path} has no top-level {name}")


MIRROR_LISTS = {
    "drill_harness.MIRRORED_MODULES": ("Gepetto/E3/tests/drill_harness.py", "MIRRORED_MODULES"),
    "dev_lanes_harness._MIRRORED": ("Gepetto/E3/devtools/tests/dev_lanes_harness.py", "_MIRRORED"),
    "test_lane_exec._MIRRORED": ("Gepetto/E3/devtools/tests/test_lane_exec.py", "_MIRRORED"),
}
LIST_NAMES = sorted(MIRROR_LISTS)


@pytest.fixture(scope="module")
def quality_modules() -> set[str]:
    """Every module actually in the quality package, from disk."""
    found = {
        f"{QUALITY_DIR}/{path.name}"
        for path in (REPO_ROOT / QUALITY_DIR).glob("*.py")
    }
    assert len(found) > 10, f"only {len(found)} quality modules found; the proof would be vacuous"
    return found


@pytest.fixture(scope="module")
def mirror_lists() -> dict[str, tuple[str, ...]]:
    return {name: _list_from(*spec) for name, spec in MIRROR_LISTS.items()}


def _intra_package_imports(module_path: str) -> set[str]:
    """Repo-relative paths this module imports from inside `Gepetto`, by AST.

    Handles both the relative form (`from .catalog import`, `from ..devtools.x
    import`) and the absolute one (`from Gepetto.E3.quality.x import`). A package
    import resolves to that package's `__init__.py`.
    """
    path = REPO_ROOT / module_path
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = module_path.rsplit("/", 1)[0].split("/")      # e.g. Gepetto,E3,quality
    out: set[str] = set()
    for node in ast.walk(tree):
        parts: list[str] | None = None
        if isinstance(node, ast.ImportFrom):
            if node.level:                                   # relative
                base = package[: len(package) - (node.level - 1)] if node.level > 1 else package
                parts = list(base) + (node.module.split(".") if node.module else [])
            elif node.module and node.module.split(".")[0] == "Gepetto":
                parts = node.module.split(".")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "Gepetto":
                    out |= _resolve(alias.name.split("."))
            continue
        if parts:
            out |= _resolve(parts)
    return out


def _resolve(parts: list[str]) -> set[str]:
    """A dotted path -> the repo-relative file(s) that import needs present."""
    candidate = "/".join(parts) + ".py"
    package_init = "/".join(parts) + "/__init__.py"
    resolved = set()
    if (REPO_ROOT / candidate).is_file():
        resolved.add(candidate)
    if (REPO_ROOT / package_init).is_file():
        resolved.add(package_init)
    return resolved


class TestMirrorParity:
    @pytest.mark.parametrize("name", LIST_NAMES)
    def test_list_mirrors_every_quality_module(self, name, mirror_lists, quality_modules):
        listed = {entry for entry in mirror_lists[name] if entry.startswith(QUALITY_DIR + "/")}
        missing = sorted(quality_modules - listed)
        stale = sorted(listed - quality_modules)
        assert missing == [], (
            f"{name} does not mirror {len(missing)} quality module(s); a disposable "
            f"lane root built from it fails on import: {missing}"
        )
        assert stale == [], (
            f"{name} mirrors {len(stale)} module(s) that no longer exist: {stale}"
        )

    @pytest.mark.parametrize("name", LIST_NAMES)
    def test_every_mirrored_module_closes_its_imports(self, name, mirror_lists):
        """The half parity cannot see: an import added to an already-listed module."""
        listed = set(mirror_lists[name])
        unmirrored: dict[str, set[str]] = {}
        for entry in sorted(listed):
            if not entry.endswith(".py") or not (REPO_ROOT / entry).is_file():
                continue
            needed = _intra_package_imports(entry) - listed
            if needed:
                unmirrored[entry] = needed
        assert unmirrored == {}, (
            f"{name} mirrors modules whose own imports are not mirrored, so the "
            f"lane root imports something it does not have: "
            + "; ".join(f"{k} -> {sorted(v)}" for k, v in sorted(unmirrored.items()))
        )

    def test_the_three_lists_agree_with_each_other(self, mirror_lists):
        """They mirror the same tree for the same reason; divergence is a defect
        in whichever one was edited alone."""
        quality = {
            name: {e for e in entries if e.startswith(QUALITY_DIR + "/")}
            for name, entries in mirror_lists.items()
        }
        reference = quality[LIST_NAMES[0]]
        for name in LIST_NAMES[1:]:
            assert quality[name] == reference, (
                f"{name} and {LIST_NAMES[0]} mirror different quality module sets: "
                f"only in {name}: {sorted(quality[name] - reference)}; "
                f"only in {LIST_NAMES[0]}: {sorted(reference - quality[name])}"
            )

    def test_the_closure_check_can_see_a_real_import(self):
        """Non-vacuity: the AST walker must actually find the cross-package import
        that parity alone would miss."""
        needed = _intra_package_imports(f"{QUALITY_DIR}/catalog_devinfra.py")
        assert "Gepetto/E3/devtools/dep_surface.py" in needed, needed
        assert f"{QUALITY_DIR}/contracts.py" in needed, needed
