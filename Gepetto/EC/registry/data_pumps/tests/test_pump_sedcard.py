# ---
# Header_Standard: "V1.4"
# Title: "Tests for Pump: Sedcard"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.Tests.PumpSedcard"
# FilePath: "Gepetto/EC/registry/data_pumps/tests/test_pump_sedcard.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for pump_sedcard: 10-column denormalisation, NULL propagation,
#   orphan handling, idempotency, missing-source-table guard.
# DocID: "bcb046090102010000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Tests for ``pump_sedcard`` (Phase 1.2)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from Gepetto.EC.registry.data_pumps import pump_sedcard


# Minimal registry schema with the 11 columns the pump touches:
# the rerun indicator + 10 target columns + (PK + model_id for the join).
_REGISTRY_SCHEMA = """
CREATE TABLE runtime_instances (
    runtime_profile_id TEXT PRIMARY KEY,
    model_id           TEXT NOT NULL,
    model_display_name TEXT,
    model_family       TEXT,
    parameter_count    TEXT,
    quantization       TEXT,
    training_language  TEXT,
    strengths          TEXT,
    response_time_avg  REAL,
    work_quality       REAL,
    reasoning_depth    TEXT,
    notes              TEXT
);

CREATE TABLE models (
    model_id           TEXT PRIMARY KEY,
    display_name       TEXT,
    model_family       TEXT,
    parameter_count    TEXT,
    quantization       TEXT,
    training_language  TEXT,
    strengths          TEXT,
    response_time_avg  REAL,
    work_quality       REAL,
    reasoning_depth    TEXT,
    notes              TEXT
);
"""


def _make_db(
    path: Path,
    instances: list[tuple],
    models: list[tuple],
) -> None:
    """Build a fresh test registry with given instance + model rows."""
    conn = sqlite3.connect(str(path))
    conn.executescript(_REGISTRY_SCHEMA)
    conn.executemany(
        "INSERT INTO runtime_instances "
        "(runtime_profile_id, model_id, model_display_name, model_family, "
        " parameter_count, quantization, training_language, strengths, "
        " response_time_avg, work_quality, reasoning_depth, notes) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        instances,
    )
    conn.executemany(
        "INSERT INTO models "
        "(model_id, display_name, model_family, parameter_count, quantization, "
        " training_language, strengths, response_time_avg, work_quality, "
        " reasoning_depth, notes) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        models,
    )
    conn.commit()
    conn.close()


def _read_row(path: Path, profile_id: str) -> dict:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM runtime_instances WHERE runtime_profile_id = ?",
        (profile_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else {}


# Convenience: a fully-populated model row for happy-path tests.
def _full_model(model_id: str = "qwen3-32b") -> tuple:
    return (
        model_id,                       # model_id
        "Qwen3-32B (NVFP4)",            # display_name
        "Qwen3",                        # model_family
        "32B",                          # parameter_count
        "NVFP4",                        # quantization
        "en,zh",                        # training_language
        '["coding","reasoning"]',       # strengths (JSON-string)
        12.5,                           # response_time_avg
        0.85,                           # work_quality
        "deep",                         # reasoning_depth
        "Production-ready.",            # notes
    )


# A nullable instance row: only PK + model_id set, all sedcard fields NULL.
def _empty_instance(profile_id: str, model_id: str) -> tuple:
    return (profile_id, model_id) + (None,) * 10


# ----------------------------------------------------------------------
# Happy path
# ----------------------------------------------------------------------

def test_sedcard_full_backfill(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(
        db,
        instances=[_empty_instance("vllm-qwen32b", "qwen3-32b")],
        models=[_full_model("qwen3-32b")],
    )

    report = pump_sedcard.run(db)

    assert report.rows_total == 1
    assert report.rows_updated == 1
    assert report.rows_already_set == 0
    assert report.rows_skipped_anomaly == 0
    assert report.is_clean

    row = _read_row(db, "vllm-qwen32b")
    assert row["model_display_name"] == "Qwen3-32B (NVFP4)"
    assert row["model_family"] == "Qwen3"
    assert row["parameter_count"] == "32B"
    assert row["quantization"] == "NVFP4"
    assert row["training_language"] == "en,zh"
    assert row["strengths"] == '["coding","reasoning"]'
    assert row["response_time_avg"] == 12.5
    assert row["work_quality"] == 0.85
    assert row["reasoning_depth"] == "deep"
    assert row["notes"] == "Production-ready."


def test_two_instances_same_model_get_same_sedcard(tmp_path: Path) -> None:
    """One model row may back multiple instance rows (vLLM + TRT etc.)."""
    db = tmp_path / "registry.db"
    _make_db(
        db,
        instances=[
            _empty_instance("vllm-gptoss120b", "openai/gpt-oss-120b"),
            _empty_instance("trt-gptoss120b", "openai/gpt-oss-120b"),
        ],
        models=[_full_model("openai/gpt-oss-120b")],
    )

    report = pump_sedcard.run(db)
    assert report.rows_updated == 2
    assert report.is_clean

    a = _read_row(db, "vllm-gptoss120b")
    b = _read_row(db, "trt-gptoss120b")
    assert a["model_display_name"] == b["model_display_name"]
    assert a["model_family"] == b["model_family"]


# ----------------------------------------------------------------------
# NULL propagation
# ----------------------------------------------------------------------

def test_null_in_source_is_null_in_target(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    sparse_model = (
        "sparse-model",
        "Sparse Model",
        "SomeFamily",
        None,    # parameter_count missing
        None,    # quantization missing
        None,    # training_language missing
        None,    # strengths missing
        None,    # response_time_avg missing
        None,    # work_quality missing
        None,    # reasoning_depth missing
        None,    # notes missing
    )
    _make_db(
        db,
        instances=[_empty_instance("p1", "sparse-model")],
        models=[sparse_model],
    )

    report = pump_sedcard.run(db)

    assert report.rows_updated == 1
    assert report.is_clean  # NULLs are not anomalies
    assert report.fields_left_null["parameter_count"] == 1
    assert report.fields_left_null["notes"] == 1
    # display_name was set, so model_display_name should NOT be in null-counter > 0
    assert report.fields_left_null["model_display_name"] == 0

    row = _read_row(db, "p1")
    assert row["model_display_name"] == "Sparse Model"
    assert row["parameter_count"] is None
    assert row["notes"] is None


# ----------------------------------------------------------------------
# Already-set rows
# ----------------------------------------------------------------------

def test_already_set_rows_are_left_alone(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    # Pre-populated row: model_display_name already has a value.
    pre_set = ("p_set", "qwen3-32b") + (
        "Existing Name", None, None, None, None, None, None, None, None, None,
    )
    _make_db(
        db,
        instances=[
            pre_set,
            _empty_instance("p_unset", "qwen3-32b"),
        ],
        models=[_full_model("qwen3-32b")],
    )

    report = pump_sedcard.run(db)

    assert report.rows_total == 2
    assert report.rows_already_set == 1
    assert report.rows_updated == 1

    set_row = _read_row(db, "p_set")
    # Still the operator's value, not "Qwen3-32B (NVFP4)"
    assert set_row["model_display_name"] == "Existing Name"
    # And other fields stayed NULL — pump must NOT have touched them.
    assert set_row["model_family"] is None


# ----------------------------------------------------------------------
# Idempotency
# ----------------------------------------------------------------------

def test_second_run_is_noop(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(
        db,
        instances=[_empty_instance("p", "qwen3-32b")],
        models=[_full_model("qwen3-32b")],
    )

    first = pump_sedcard.run(db)
    assert first.rows_updated == 1

    second = pump_sedcard.run(db)
    assert second.rows_total == 1
    assert second.rows_already_set == 1
    assert second.rows_updated == 0
    assert second.is_clean


# ----------------------------------------------------------------------
# Anomalies
# ----------------------------------------------------------------------

def test_orphan_model_id_is_anomaly(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(
        db,
        instances=[_empty_instance("orphan-profile", "ghost-model")],
        models=[_full_model("qwen3-32b")],  # different model_id
    )

    report = pump_sedcard.run(db)

    assert report.rows_updated == 0
    assert report.rows_skipped_anomaly == 1
    assert not report.is_clean
    assert report.anomalies[0]["profile_id"] == "orphan-profile"
    assert "ghost-model" in report.anomalies[0]["reason"]
    # Row stays NULL.
    row = _read_row(db, "orphan-profile")
    assert row["model_display_name"] is None


# ----------------------------------------------------------------------
# Infrastructure
# ----------------------------------------------------------------------

def test_missing_db_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Registry DB"):
        pump_sedcard.run(tmp_path / "missing.db")


def test_missing_models_table_raises(tmp_path: Path) -> None:
    """If models table was dropped before the pump runs, fail loudly."""
    db = tmp_path / "registry.db"
    conn = sqlite3.connect(str(db))
    conn.executescript("""
        CREATE TABLE runtime_instances (
            runtime_profile_id TEXT PRIMARY KEY,
            model_id           TEXT,
            model_display_name TEXT,
            model_family       TEXT,
            parameter_count    TEXT,
            quantization       TEXT,
            training_language  TEXT,
            strengths          TEXT,
            response_time_avg  REAL,
            work_quality       REAL,
            reasoning_depth    TEXT,
            notes              TEXT
        );
    """)
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="models table missing"):
        pump_sedcard.run(db)


# ----------------------------------------------------------------------
# Report writing
# ----------------------------------------------------------------------

def test_write_report_clean(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(
        db,
        instances=[_empty_instance("p", "qwen3-32b")],
        models=[_full_model("qwen3-32b")],
    )
    report = pump_sedcard.run(db)
    out = pump_sedcard.write_report(report, tmp_path / "reports")

    text = out.read_text(encoding="utf-8")
    assert "Pump Report: Sedcard Backfill" in text
    assert "Total rows scanned: **1**" in text
    assert "Rows updated this run: **1**" in text
    assert "CLEAN" in text


def test_write_report_with_anomaly_and_nulls(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    sparse = ("m1", "Name", None, None, None, None, None, None, None, None, None)
    _make_db(
        db,
        instances=[
            _empty_instance("orphan", "ghost"),
            _empty_instance("ok", "m1"),
        ],
        models=[sparse],
    )
    report = pump_sedcard.run(db)
    out = pump_sedcard.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "ANOMALIES" in text
    assert "ghost" in text
    assert "Fields Left NULL" in text
    assert "`notes`" in text  # at least one null-counter entry
