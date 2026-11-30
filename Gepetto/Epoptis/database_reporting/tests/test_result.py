"""The result contract and the ``python -m`` entry, on synthetic lanes only.

``main`` runs in process (the synthetic lane is bound through the
persistence seam as in the other tests); every document is read back from
the output directory, as the Observer reads it.
"""
# ruff: noqa: F811 -- pytest fixtures imported from the sibling test modules are redefined as parameters.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from Gepetto.Epoptis.database_reporting import __main__ as entry
from Gepetto.Epoptis.database_reporting import inventory as inv
from Gepetto.Epoptis.database_reporting import result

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
