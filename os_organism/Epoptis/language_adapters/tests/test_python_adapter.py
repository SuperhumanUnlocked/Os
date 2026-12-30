"""Which file an import names, by the Python language adapter (BL-207 AP-3).

The adapter (``language_adapters/python/adapter.py``) states a link or says why
it cannot. A link to the wrong file would be read as a fact about the
architecture, and nothing behind the adapter could notice: the Observer checks
who answered and for which bytes, not what the answer means. Here the adapter
gets the candidate's bytes only; that it runs contained is tested in the
Observer crate.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ADAPTER = Path(__file__).resolve().parents[2] / "language_adapters" / "python" / "adapter.py"

# A package with a submodule its marker does not mention (`leaf`) and one it
# may define itself (`face`); a directory without a marker; a file two lookup
# roots know; a module named like one of the standard library.
TREE = {
    "pkg/__init__.py": "from .face import face\n",
    "pkg/face.py": "",
    "pkg/leaf.py": "",
    "pkg/sub/__init__.py": "",
    "pkg/sub/user.py": "",
    "space/one.py": "",
    "tools/twice.py": "",
    "twice.py": "",
    "tools/json.py": "",
    "tools/near.py": "",
}
NOWHERE = "no module of the candidate at the lookup roots"
TWO = "more than one module of the candidate has this name"
EXACT, INFERRED = "EXACT", "INFERRED"


@pytest.fixture(scope="module")
def adapter():
    spec = importlib.util.spec_from_file_location("language_adapter_python", ADAPTER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    try:
        spec.loader.exec_module(module)
        yield module
    finally:
        del sys.modules[spec.name]


def observed(adapter, path: str, text: str | bytes) -> dict:
    content = text if isinstance(text, bytes) else text.encode()
    sources = {name: known.encode() for name, known in TREE.items()} | {path: content}
    return vars(adapter.observe(path, content, adapter.Context(sources)))


@pytest.mark.parametrize("path,text,links,gaps", [
    pytest.param("a.py", "import pkg.leaf as x, pkg", [("pkg/leaf.py", INFERRED), ("pkg/__init__.py", INFERRED)], [],
                 id="absolute-with-alias"),
    pytest.param("tools/a.py", "import near", [("tools/near.py", INFERRED)], [], id="beside-the-script"),
    pytest.param("pkg/sub/user.py", "from ..leaf import x", [("pkg/leaf.py", EXACT)], [], id="relative-module"),
    pytest.param("pkg/sub/user.py", "from .. import leaf as y",
                 [("pkg/__init__.py", EXACT), ("pkg/leaf.py", EXACT)], [], id="relative-submodule"),
    pytest.param("a.py", "from space import one", [("space/one.py", INFERRED)], [], id="package-without-a-marker"),
    pytest.param("a.py", "from pkg import face", [("pkg/__init__.py", INFERRED)],
                 [("a submodule, or a name the package defines", ["pkg/__init__.py", "pkg/face.py"])],
                 id="submodule-or-name"),
    pytest.param("a.py", "from pkg import *", [("pkg/__init__.py", INFERRED)],
                 [("`*` of a package can load submodules", [])], id="star"),
    pytest.param("tools/a.py", "import twice", [], [(TWO, ["tools/twice.py", "twice.py"])], id="two-lookup-roots"),
    pytest.param("tools/a.py", "import json", [],
                 [("the standard library has a module of this name too", ["tools/json.py"])], id="named-like-stdlib"),
    pytest.param("a.py", "import os, pkg.leaf.deeper", [], [(NOWHERE, []), (NOWHERE, [])], id="not-of-the-candidate"),
    pytest.param("tools/a.py", "from ... import pkg", [], [("the relative import leaves the repository", [])],
                 id="above-the-root"),
])
def test_an_import_is_linked_to_one_file_or_a_stated_gap(adapter, path, text, links, gaps):
    facts = observed(adapter, path, text)

    found = [(edge["target_path"], facts["evidence"][edge["evidence"][0]]["confidence"]) for edge in facts["edges"]]
    assert found == links
    assert [(gap["detail"], gap["candidates"]) for gap in facts["gaps"]] == gaps
    assert {gap["code"] for gap in facts["gaps"]} <= {"UNRESOLVED"}


def test_a_site_carries_its_conditions_and_its_place_in_the_bytes(adapter):
    text = "def load():\n    if DEEP:\n        'ü'; import pkg.leaf as x\n"

    facts = observed(adapter, "a.py", text)

    (edge,) = facts["edges"]
    assert edge["conditions"] == ["call load", "if DEEP"]
    assert edge["expression"] == "import pkg.leaf as x"
    span = facts["evidence"][0]["span"]
    assert (span["start_line"], span["end_line"]) == (3, 3)
    line = text.encode().split(b"\n")[2]
    assert line[span["start_column"] - 1:span["end_column"] - 1] == b"pkg.leaf as x"


@pytest.mark.parametrize("content", [
    pytest.param("import pkg\ndef broken(:\n", id="syntax"),
    pytest.param(b"import pkg\n\xff\n", id="encoding"),
    pytest.param(b"import pkg\n\0", id="nul-byte"),
    pytest.param(b"x = 1\rimport pkg\n", id="lines-of-another-count"),
])
def test_an_unreadable_file_is_one_gap_and_no_link(adapter, content):
    facts = observed(adapter, "a.py", content)

    assert facts["edges"] == []
    assert [(gap["code"], gap["path"]) for gap in facts["gaps"]] == [("PARSE_FAILED", "a.py")]


# A coding case: the public command looks in `tests` first and in the
# workspace second, the hidden program in the workspace alone.
CASE = {
    "case/repository/solution.py": None,
    "case/repository/helper.py": None,
    "case/repository/tests/checks.py": None,
    "case/repository/tests/helper.py": None,
    "case/repository/space/one.py": None,
}
WORKSPACE = "case/repository"
PUBLIC, HIDDEN = (f"{WORKSPACE}/tests", WORKSPACE), (WORKSPACE,)


@pytest.mark.parametrize("path,roots,text,links,gaps", [
    pytest.param(f"{WORKSPACE}/tests/checks.py", PUBLIC, "import solution, helper",
                 [f"{WORKSPACE}/solution.py", f"{WORKSPACE}/tests/helper.py"], [], id="the-first-root-counts"),
    pytest.param("case/hidden/program.py", HIDDEN, "from solution import add\nimport helper",
                 [f"{WORKSPACE}/solution.py", f"{WORKSPACE}/helper.py"], [], id="the-program-sees-the-workspace"),
    pytest.param("case/hidden/program.py", HIDDEN, "from space import one\nimport space.one",
                 [f"{WORKSPACE}/space/one.py"] * 2, [], id="a-directory-without-a-marker"),
    pytest.param(f"{WORKSPACE}/tests/checks.py", PUBLIC, "import helper.solution", [], [NOWHERE],
                 id="a-module-hides-what-lies-behind-it"),
    pytest.param("case/hidden/program.py", HIDDEN, "import checks\nfrom . import solution", [], [NOWHERE] * 2,
                 id="neither-beside-the-program-nor-in-another-root"),
])
def test_a_launched_context_looks_in_the_roots_of_its_command_in_order(adapter, path, roots, text, links, gaps):
    facts = vars(adapter.observe(path, text.encode(), adapter.Context(CASE, roots, launch=True)))

    assert sorted(edge["target_path"] for edge in facts["edges"]) == sorted(links)
    assert [gap["detail"] for gap in facts["gaps"]] == gaps


def test_a_nested_project_looks_below_its_own_root(adapter):
    tree = {"fix/pkg/__init__.py": b"", "fix/pkg/core.py": None, "fix/tests/checks.py": None}

    facts = vars(adapter.observe("fix/tests/checks.py", b"import pkg.core\nimport twice\n", adapter.Context(tree, ["fix"])))

    assert [edge["target_path"] for edge in facts["edges"]] == ["fix/pkg/core.py"]
    assert [gap["detail"] for gap in facts["gaps"]] == [NOWHERE]
