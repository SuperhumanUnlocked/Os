"""Calls, bases, overrides, fixtures and patches by the Python language adapter
with the installed ty (BL-207 AP-3, evidence cases C04-C08 and C22).

Every case runs the adapter as the Observer does, as a program with one job
file, and the ty of this environment answers: nothing is replaced. An upgrade
of ty selects these cases. They fail when ty is missing, is not started, or
its answers no longer mean what the adapter takes them for. Then the depth
of the source analysis is gone, or its links are wrong, without an error.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "python"
TY = Path(sys.prefix) / "Scripts" / "ty.exe"
RELATIONS = ["CALLS", "CONTAINS", "DEFINES", "IMPORTS", "INHERITS", "OVERRIDES", "PATCHES", "USES_FIXTURE"]
BOTH, TOOL, SOURCE = ("ast", "ty definition"), ("ty definition",), ("ast",)


@pytest.fixture(scope="module")
def installed_ty() -> str:
    """The version of the ty beside this interpreter."""
    answer = subprocess.run([TY, "--version"], capture_output=True, text=True, timeout=60, check=True)
    return answer.stdout.split()[1]


@pytest.fixture
def analyze(tmp_path, installed_ty):
    """Run the adapter for `files`, all in one context; `installed` are the
    packages of its environment."""
    def run(files: dict[str, str], installed: dict[str, str] | None = None, **tool) -> dict:
        prefix = tmp_path / "world"
        packages = prefix / "Lib" / "site-packages"
        for name, text in (installed or {}).items():
            (packages / name).parent.mkdir(parents=True, exist_ok=True)
            (packages / name).write_text(text, encoding="utf-8")
        world = {
            "prefix": str(prefix), "base": str(tmp_path / "base"), "builtins": ["builtins", "sys"],
            "python": ".".join(map(str, sys.version_info[:3])),
            "roots": [{"name": "site-packages", "place": str(packages), "files": sorted(installed or {})}],
        }
        content, entries = b"", []
        for path, text in files.items():
            own = text.encode()
            entries.append({
                "path": path, "mode": "100644", "content": None, "namespace": "Python", "context": "Python",
                "at": [len(content), len(own)],
            })
            content += own
        package = json.loads((PACKAGE / "adapter.json").read_bytes())
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        (scratch / "sources.bin").write_bytes(content)
        (scratch / "job.json").write_text(json.dumps({
            "protocol_version": package["protocol_version"], "request_id": "r", "candidate": "c", "profile": "default",
            "depth": "L4", "roots": [str(scratch)], "sources": str(scratch / "sources.bin"), "entries": entries,
            "contexts": [
                {"name": "Python", "namespace": "Python", "rule": "PROJECT", "roots": [""], "environment": "Root"},
            ],
            "environments": [{"name": "Root", "identity": "i", "open": None, "installed": world}],
            "tool": {
                "id": "ty", "path": str(TY), "sha256": "", "version": installed_ty,
                "settings": package["tool"]["settings"], **tool,
            },
            "reference_origins": {"relations": RELATIONS, "origins": []},
        }), encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", PACKAGE / "adapter.py", scratch / "job.json"],
            env={"SystemRoot": os.environ["SystemRoot"], "TEMP": str(scratch), "TMP": str(scratch)},
            capture_output=True, timeout=120, check=False,
        )
        assert done.returncode == 0, done.stderr.decode()
        return json.loads(done.stdout)
    return run


def links(answer: dict, relation: str) -> dict[tuple[str, str], set[tuple]]:
    """Who has the relation at which expression: targets, how they are known
    and under what condition."""
    found: dict[tuple[str, str], set[tuple]] = {}
    for result in answer["results"]:
        facts = result["facts"]
        for edge in facts["edges"]:
            if edge["relation"] == relation:
                methods = tuple(facts["evidence"][at]["method"] for at in edge["evidence"])
                place = short(edge["source"]), edge["expression"]
                found.setdefault(place, set()).add((short(edge["target"]), methods, *edge["conditions"]))
    return found


def gaps(answer: dict, relation: str) -> dict[tuple[str, str], tuple[str, str]]:
    return {
        (result["path"], gap["expression"]): (gap["code"], gap["detail"])
        for result in answer["results"] for gap in result["facts"]["gaps"] if gap.get("relation") == relation
    }


def short(key: str) -> str:
    return key.removeprefix("Os:").removeprefix("a.py#")


CODE = {
    "b.py": "class Base:\n    def go(self): return 0\n",
    "a.py": """
import b
class Same:
    def one(self): return 1
class Same:
    def two(self): return 2
class Child(b.Base):
    def own(self): return self.go()
class Nearer(b.Base):
    def go(self): return 1
def helper(): return Child()
def use(untyped, known: b.Base):
    helper().go()
    known.go()
    (untyped or known).go()
    untyped.go()
    helper()
""",
}
PARTLY, OPEN = "its type is known only in part", "its type is not known"


def test_the_installed_ty_is_started_and_gives_the_targets_the_source_does_not_name(analyze, installed_ty):
    answer = analyze(CODE)

    assert answer["tool"] == {"id": "ty", "version": installed_ty, "sessions": 1}
    calls, missing = links(answer, "CALLS"), gaps(answer, "CALLS")
    # Inherited, through a helper without an annotation.
    assert calls["use", "helper().go"] == {("b.py#Base.go", TOOL)}
    assert calls["use", "known.go"] == {("b.py#Base.go", TOOL)}
    assert calls["use", "helper"] == {("helper", BOTH)}
    assert calls["Child.own", "self.go"] == {("b.py#Base.go", TOOL)}
    # A target beside Unknown is a conditional link and a gap.
    assert calls["use", "(untyped or known).go"] == {("b.py#Base.go", TOOL, "one of several targets")}
    assert missing["a.py", "(untyped or known).go"] == ("PARTIAL_TARGET", PARTLY)
    # An unknown receiver is a gap alone.
    assert ("use", "untyped.go") not in calls
    assert missing["a.py", "untyped.go"] == ("UNRESOLVED", OPEN)
    assert links(answer, "INHERITS")["Child", "b.Base"] == {("b.py#Base", BOTH)}
    assert [target for found in links(answer, "OVERRIDES").values() for target, *_ in found] == ["b.py#Base.go"]
    # A name defined twice in one file is two things.
    names = [short(node["key"]) for result in answer["results"] for node in result["facts"]["nodes"]]
    assert {"Same", "Same.one", "Same@2", "Same@2.two"} <= set(names)
    assert len(names) == len(set(names))


@pytest.mark.parametrize("rival,target", [("httpx2.py", "httpx2.py#get"), (None, None)], ids=["candidate", "installed"])
def test_a_module_of_the_candidate_hides_the_installed_package_of_its_name(analyze, rival, target):
    files = {"a.py": "import httpx2\nhttpx2.get()\n"} | ({rival: "def get(): return 1\n"} if rival else {})

    answer = analyze(files, {"httpx2/__init__.py": "def get(): return 2\n"})

    place = ("a.py", "httpx2.get")
    (origins,) = [found["alternatives"] for found in answer["results"][0]["reference_origins"]
                  if found["relation"] == "CALLS"]
    if target:
        assert links(answer, "CALLS")[place] == {(target, BOTH)}
        assert [origin["origin"] for origin in origins] == ["INTERNAL"]
    else:
        assert links(answer, "CALLS") == {}
        assert gaps(answer, "CALLS")[place] == ("UNRESOLVED", "no declaration of the candidate")
        assert [(origin["origin"], origin["module"]) for origin in origins] == [("EXTERNAL", "httpx2")]


def test_a_ty_that_ends_costs_its_facts_and_not_those_of_the_source(analyze):
    answer = analyze(CODE, path=str(Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"))

    assert answer["tool"]["sessions"] == 0
    assert links(answer, "CALLS")["use", "helper"] == {("helper", SOURCE)}
    assert links(answer, "INHERITS")["Child", "b.Base"] == {("b.py#Base", SOURCE)}
    missing = gaps(answer, "CALLS")
    assert missing["a.py", "helper"] == ("PARTIAL_TARGET", "ty ended")
    assert missing["a.py", "helper().go"] == ("UNRESOLVED", "ty ended")
    # Marked in every file: the Observer asks again on unchanged sources.
    marks = [(gap["code"], gap["detail"]) for result in answer["results"] for gap in result["facts"]["gaps"]
             if "relation" not in gap]
    assert marks == [("ADAPTER_FAILED", "ty ended")] * len(CODE)


def test_two_targets_for_one_name_are_a_gap_with_both_and_no_link(analyze):
    # The source reads the module, ty the stub beside it that names another one.
    go = "def go(): return 1\n"
    answer = analyze({"b.py": go, "c.py": go, "b.pyi": "from c import go as go\n", "a.py": "from b import go\ngo()\n"})

    assert links(answer, "CALLS") == {}
    found = {result["path"]: result for result in answer["results"]}["a.py"]
    (gap,) = [gap for gap in found["facts"]["gaps"] if gap["relation"] == "CALLS"]
    assert (gap["code"], gap["detail"]) == ("UNRESOLVED", "the source and ty name different targets")
    assert gap["candidates"] == ["b.py", "c.py"]
    (origin,) = [one for one in found["reference_origins"] if one["relation"] == "CALLS"]
    assert {one["target"] for one in origin["alternatives"]} == {"Os:b.py#go", "Os:c.py#go"}


TESTS = {
    "t/__init__.py": "",
    "t/lib.py": "def go(): ...\ndef alias(): ...\n",
    "t/user.py": "from t.lib import go\n",
    "t/conftest.py": """
import pytest
@pytest.fixture
def data(): return 1
@pytest.fixture
def both(data, tmp_path): return data
@pytest.fixture(autouse=True)
def always(): ...
""",
    "t/sub/__init__.py": "",
    "t/sub/conftest.py": "import pytest\n@pytest.fixture\ndef data(): return 2\n",
    "t/sub/test_far.py": "def test_far(data): ...\n",
    "test_out.py": "def test_out(data): ...\n",
    "t/test_x.py": """
import pytest
import t.user as user
import t.lib as lib
class TestX:
    @pytest.fixture
    def data(self, data): return data
    def test_near(self, data): ...
def test_plain(both): ...
@pytest.mark.parametrize("data", [1])
def test_direct(data): ...
@pytest.mark.parametrize("data", [1], indirect=True)
def test_indirect(data): ...
@pytest.mark.parametrize("name", ["data", "gone"])
def test_table(request, name): request.getfixturevalue(name)
def test_patch(monkeypatch, thing):
    monkeypatch.setattr(user, "go", lambda: lib.go())
    monkeypatch.setattr("t.lib.alias", test_plain)
    monkeypatch.setattr(thing, "go", None)
""",
}
X = "t/test_x.py"
NO_FIXTURE = "no fixture of the candidate is visible under this name"


def test_a_fixture_is_the_nearest_one_its_test_can_see(analyze):
    answer = analyze(TESTS)

    used: dict[str, set[str]] = {}
    for (user, _), found in links(answer, "USES_FIXTURE").items():
        used.setdefault(user.removeprefix(f"{X}#"), set()).update(target for target, *_ in found)
    always, near, far = "t/conftest.py#always", "t/conftest.py#data", "t/sub/conftest.py#data"
    assert used["TestX.test_near"] == {f"{X}#TestX.data", always}
    assert used["TestX.data"] == {near}
    assert used["test_plain"] == {"t/conftest.py#both", always}
    assert used["test_direct"] == {always}
    assert used["test_indirect"] == used["test_table"] == {near, always}
    assert used["t/sub/test_far.py#test_far"] == {far, always}
    assert "test_out" not in used
    missing = gaps(answer, "USES_FIXTURE")
    assert missing["test_out.py", "data"] == ("UNRESOLVED", NO_FIXTURE)
    # Of a plugin, not of the candidate.
    assert missing["t/conftest.py", "tmp_path"] == ("UNRESOLVED", NO_FIXTURE)
    (table,) = [detail for (path, name), (_, detail) in missing.items() if path == X and "getfixturevalue" in name]
    assert table.startswith(NO_FIXTURE) and "gone" in table


def test_a_patch_names_the_place_of_the_lookup_and_not_a_call(analyze):
    answer = analyze(TESTS)

    source = f"{X}#test_patch"
    patched = {place: found for place, found in links(answer, "PATCHES").items() if place[0] == source}
    methods = ("patch target", "patch replacement")
    # Looked up in `t.user`, which only has the name; the original is elsewhere.
    assert patched == {
        (source, "user.go"): {("t/user.py", methods, "the name is Os:t/lib.py#go")},
        (source, "t.lib.alias"): {("t/lib.py#alias", methods)},
    }
    assert [place for place in gaps(answer, "PATCHES") if place[0] == X] == [(X, "thing.go")]
    # Only what the replacement does is a call of the original.
    called = {target for (user, _), found in links(answer, "CALLS").items() if user == source for target, *_ in found}
    assert called == {"t/lib.py#go"}
