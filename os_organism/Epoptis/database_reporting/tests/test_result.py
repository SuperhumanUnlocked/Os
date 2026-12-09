"""The result contract and the ``python -m`` entry, on synthetic lanes only.

``main`` runs in process (the synthetic lane is bound through the
persistence seam as in the other tests); every document is read back from
the output directory, as the Observer reads it.
"""
# ruff: noqa: F811 -- pytest fixtures imported from the sibling test modules are redefined as parameters.

from __future__ import annotations

import dataclasses
import json
import sqlite3
from pathlib import Path

import pytest

from os_organism.Epoptis.database_reporting import __main__ as entry
from os_organism.Epoptis.database_reporting import acquisition as acq
from os_organism.Epoptis.database_reporting import inventory as inv
from os_organism.Epoptis.database_reporting import result
from os_organism.persistence import db_registry

from .test_conformity import referenced, scratch, stores  # noqa: F401 (fixtures)
from .test_inventory import lane  # noqa: F401 (fixture)

FIXTURE = Path(inv.__file__).resolve().parents[1] / "observer" / "src" / "collector" / "fixtures" / "database-result.json"


def run(instance, tmp_path, environment="lane_1"):
    out = tmp_path / "out"
    code = entry.main(["--environment", environment, "--machine-config", str(instance.machine),
                       "--output-dir", str(out)])
    files = sorted(p.name for p in out.iterdir())
    assert files == [result.RESULT_FILE_NAME], files          # atomic: no temporary left behind
    data = (out / result.RESULT_FILE_NAME).read_bytes()
    assert len(data) <= result.MAX_RESULT_BYTES
    return code, json.loads(data)


def shape(value):
    """The key structure of a document (lists by their first element)."""
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return None


class TestEntry:
    def test_an_evaluated_lane_writes_every_store_with_its_typed_observation(self, referenced, tmp_path):
        referenced.stores["access"].write_bytes(b"not a database " * 64)       # unreadable: an error
        referenced.stores["assessment"].unlink()                                  # missing: a fact

        code, document = run(referenced, tmp_path)

        assert code == result.EXIT.EVALUATED
        assert (document["schema"], document["schema_version"], document["guard"], document["status"]) == (
            result.RESULT_SCHEMA, result.RESULT_SCHEMA_VERSION, "database", result.EVALUATED)
        assert document["binding"]["environment_id"] == "lane_1" and document["refusal"] is None
        stores = {store["role"]: store for store in document["stores"]}
        assert sorted(stores) == ["access", "assessment", "governance", "registry"]
        assert (stores["governance"]["conformity"], stores["governance"]["error"]) == ("CONFORMS", None)
        assert stores["governance"]["reference"]["status"] == "conforms"
        assert (stores["access"]["conformity"], stores["access"]["error"]["code"]) == ("UNKNOWN",
                                                                                      "acquisition_failed")
        assert (stores["assessment"]["presence"], stores["assessment"]["error"]) == ("expected_missing", None)
        assert all(document["started_at"] <= s["observed_at"] <= document["finished_at"] for s in stores.values())

    @pytest.mark.parametrize("fault, status, code", [
        ("unbound-environment", result.REFUSED, result.EXIT.REFUSED),
        ("seam-failure", result.FAILED, result.EXIT.FAILED),
    ])
    def test_a_refused_binding_or_a_failure_is_a_typed_document_without_stores(
            self, referenced, tmp_path, monkeypatch, fault, status, code):
        environment = "lane_1"
        if fault == "unbound-environment":
            environment = "lane_9"
        else:
            def broken(*args, **kwargs):
                raise inv.InventoryFailure("the persistence seam could not be imported")
            monkeypatch.setattr(inv, "take_inventory", broken)

        exit_code, document = run(referenced, tmp_path, environment)

        assert (exit_code, document["status"], document["stores"], document["binding"]) == (code, status, [], None)
        problem = document["refusal"] if status == result.REFUSED else document["failure"]
        assert problem["code"] in ("UNKNOWN_ENVIRONMENT", "InventoryFailure")

    def test_an_oversized_document_is_never_written_and_fails(self, referenced, tmp_path, monkeypatch):
        monkeypatch.setattr(result, "MAX_RESULT_BYTES", 2048)

        code, document = run(referenced, tmp_path)

        assert (code, document["status"], document["failure"]["code"]) == (
            result.EXIT.FAILED, result.FAILED, "ResultTooLarge")
        with pytest.raises(result.ResultTooLarge):
            result.encode({"padding": "x" * 4096})

    def test_the_observer_fixture_has_the_shape_the_collector_writes(self, referenced, tmp_path):
        """The Observer's reader is tested on a committed document; this keeps that
        document the collector's (a key added, dropped or renamed on either side)."""
        referenced.stores["access"].write_bytes(b"not a database " * 64)
        _, document = run(referenced, tmp_path)

        assert shape(document) == shape(json.loads(FIXTURE.read_text(encoding="utf-8")))


# --- the binding once more before publication -----------------------------------------


def _redeclare(monkeypatch, role):
    """Every check still passes, but ``role`` is now declared at another file."""
    resolve, build = db_registry._SPEC_SOURCES[role]
    moved = lambda path: dataclasses.replace(build(path), db_path=path.with_name("moved.db"))  # noqa: E731
    monkeypatch.setitem(db_registry._SPEC_SOURCES, role, (resolve, moved))
    monkeypatch.setattr(db_registry, "_SPEC_CACHE", {})


def _comparable(store, when=None):
    """A published store without its times (and with the refusal's moment named alike)."""
    text = json.dumps({**store, "observed_at": None,
                       "backup": store["backup"] and {**store["backup"], "observed_at": None}}, sort_keys=True)
    if when is not None:
        text = text.replace(when, "<when>")
    return json.loads(text)


class TestRecheckBeforePublication:
    def test_a_store_redeclared_after_its_close_is_published_as_an_after_close_refusal(
            self, referenced, tmp_path):
        """Between the last close and the write the registry is redeclared: its facts are
        discarded exactly as the acquisition's check after the close discards them; the
        other stores are published as without the change. The recheck opens no database."""
        _, unchanged = run(referenced, tmp_path / "unchanged")

        recheck, connect, opened = result._recheck, sqlite3.connect, []

        def watched_connect(*args, **kwargs):
            opened.append(args)
            return connect(*args, **kwargs)

        with pytest.MonkeyPatch.context() as scenario:
            def changed_then_recheck(inventory, observations):
                _redeclare(scenario, "registry")
                scenario.setattr(sqlite3, "connect", watched_connect)
                try:
                    return recheck(inventory, observations)
                finally:
                    scenario.setattr(sqlite3, "connect", connect)

            scenario.setattr(result, "_recheck", changed_then_recheck)
            code, document = run(referenced, tmp_path / "changed")
        assert opened == [], "the recheck opened a database"

        assert (code, document["status"]) == (result.EXIT.EVALUATED, result.EVALUATED)
        before = {s["role"]: s for s in unchanged["stores"]}
        after = {s["role"]: s for s in document["stores"]}
        registry = after["registry"]
        assert before["registry"]["conformity"] == "CONFORMS" and before["registry"]["error"] is None
        assert (registry["conformity"], registry["error"]["code"], registry["schema"]["unknown"],
                registry["schema"]["observed_version"], registry["health"]["readable"],
                registry["reference"]["status"], registry["reference"]["unknown"]) == (
            "UNKNOWN", "acquisition_failed", "acquisition_failed", None, False, "unknown", "not_observed")
        assert registry["error"]["detail"].startswith("binding_changed: before publication: BINDING_CHANGED: ")
        assert registry["error"]["detail"].endswith("declared path of registry")
        assert registry["backup"]["detail"].startswith("binding changed; nothing read")
        assert registry["identity"] == before["registry"]["identity"], "the inventory's file facts stay"
        for role in ("access", "assessment", "governance"):
            assert _comparable(after[role]) == _comparable(before[role]), role

        # The same store, refused by the acquisition's own check after the close.
        acquire = acq.acquire
        with pytest.MonkeyPatch.context() as scenario:
            def redeclared_during_the_read(inventory, role, reader, **kwargs):
                def read(connection):
                    answer = reader(connection)
                    if role == "registry":
                        _redeclare(scenario, "registry")
                    return answer
                return acquire(inventory, role, read, **kwargs)

            scenario.setattr(acq, "acquire", redeclared_during_the_read)
            _, after_close = run(referenced, tmp_path / "after-close")
        refused = {s["role"]: s for s in after_close["stores"]}["registry"]
        assert refused["error"]["detail"].startswith("binding_changed: after the close: ")
        assert _comparable(registry, "before publication") == _comparable(refused, "after the close")

    def test_an_unchanged_binding_publishes_what_was_observed(self, referenced, tmp_path, monkeypatch):
        """The recheck passes: the document equals one written without the recheck."""
        _, rechecked = run(referenced, tmp_path / "rechecked")
        monkeypatch.setattr(result, "_recheck", lambda inventory, observations: observations)
        _, plain = run(referenced, tmp_path / "plain")
        assert [_comparable(s) for s in rechecked["stores"]] == [_comparable(s) for s in plain["stores"]]
        assert rechecked["binding"] == plain["binding"]
