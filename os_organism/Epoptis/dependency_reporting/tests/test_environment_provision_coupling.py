"""The environment provisioner's observer block, run against the real observer.

``tools/Invoke-EnvironmentProvision.ps1`` judges a world by one
``UvWorldObserver(origin_root=...).observe(world_id, world_root)`` call. It
compares every check's verdict with ``worlds.CONFORMS``, and it refuses a world
whose environment check carries ``evidence["projection_duplicates"]`` even when
that verdict is ``conforms``. The observer marks duplicates only in that evidence
key and never in the verdict, so the refusal exists only in the script. If the
key, the call shape or the verdict constant were renamed here, the script would
not fail: ``.get()`` would return nothing and the duplicate refusal would be gone
without anyone noticing.

This test runs the script's own observer block, cut from the script file,
against the real observer and the real environment comparison. uv's projection
is answered in-process, so no uv runs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from os_organism.Epoptis.dependency_reporting import worlds as w

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT = REPO_ROOT / "tools" / "Invoke-EnvironmentProvision.ps1"
_OPEN = "$OBSERVER_PY = @'"
_CLOSE = "'@"


def _observer_block() -> dict:
    text = SCRIPT.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index(_OPEN + "\n") + len(_OPEN) + 1
    end = text.index("\n" + _CLOSE + "\n", start)
    namespace: dict = {"__name__": "provision_observer_block"}
    exec(compile(text[start:end], str(SCRIPT), "exec"), namespace)
    return namespace


def _conforming(check: str) -> w.WorldCheck:
    return w.WorldCheck(check, w.CONFORMS, "ok", "stubbed")


@pytest.mark.parametrize(
    ("installed", "duplicates", "refusal"),
    [
        ("0.1.0", [], None),
        ("0.1.0", ["fastapi: 0.1.0 and 0.2.0"], "projection_duplicates: fastapi: 0.1.0 and 0.2.0"),
        ("0.0.9", [], "environment violates"),
    ],
    ids=["conforms", "duplicates-refused-while-conforming", "violates-refused"],
)
def test_the_observer_block_refuses_what_the_observer_reports(tmp_path, monkeypatch, installed, duplicates, refusal):
    world = tmp_path / "world"
    dist = world / ".venv" / "Lib" / "site-packages" / f"fastapi-{installed}.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(f"Name: fastapi\nVersion: {installed}\n\n", encoding="utf-8")
    projection = w.Projection({"fastapi": "0.1.0"}, ["dev"], None, ["uv", "tree"], duplicates=duplicates)
    monkeypatch.setattr(w, "project_expected", lambda *_args, **_kw: projection)
    monkeypatch.setattr(w, "check_lock_currency", lambda *_args: _conforming(w.CHECK_LOCK_CURRENCY))
    monkeypatch.setattr(w, "check_interpreter_conformity", lambda *_args: _conforming(w.CHECK_INTERPRETER))

    answer = _observer_block()["observe_world"](str(REPO_ROOT), "Fixture", str(world), str(tmp_path / "cache"))

    assert answer["installed"] == (w.CONFORMS if refusal != "environment violates" else w.VIOLATES)
    if refusal is None:
        assert answer["refusal"] is None
    else:
        assert answer["refusal"].startswith(refusal)
