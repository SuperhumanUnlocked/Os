# ---
# Header_Standard: "V1.4"
# Title: "Tests for Pump: agent_spec Unpack"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.Tests.PumpAgentSpec"
# FilePath: "Gepetto/EC/registry/data_pumps/tests/test_pump_agent_spec.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for pump_agent_spec: JSON path extraction (vllm + tensorrt
#   shapes), runtime_overrides priority, plausibility anomalies, NULL
#   propagation, idempotency, no-spec skip (Ollama), JSON-parse
#   robustness, missing-table guard, report writing.
# DocID: "bcb046090103010000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Tests for ``pump_agent_spec`` (Phase 1.3)."""
from __future__ import annotations

import json
import sqlite3
from copy import deepcopy
from pathlib import Path

import pytest

from Gepetto.EC.registry.data_pumps import pump_agent_spec


# ----------------------------------------------------------------------
# Schema + fixture builders
# ----------------------------------------------------------------------

# Minimal registry schema that exposes every column the pump needs:
# rerun indicator + 6 target columns + (PK, runtime, agent_spec).
_REGISTRY_SCHEMA = """
CREATE TABLE runtime_instances (
    runtime_profile_id            TEXT PRIMARY KEY,
    runtime                       TEXT NOT NULL,
    agent_spec                    TEXT,
    context_ui_max                INTEGER,
    context_max_technical         INTEGER,
    kv_cache_budget_ui_max        REAL,
    kv_cache_budget_max_technical REAL,
    kv_cache_dtype                TEXT,
    kv_cache_dtype_allowed        TEXT
);
"""


def _make_db(path: Path, rows: list[tuple]) -> None:
    """Build a fresh test registry with given rows.

    Each row is ``(profile_id, runtime, agent_spec_json_str_or_None)``.
    All target columns start NULL.
    """
    conn = sqlite3.connect(str(path))
    conn.executescript(_REGISTRY_SCHEMA)
    conn.executemany(
        "INSERT INTO runtime_instances "
        "(runtime_profile_id, runtime, agent_spec) VALUES (?,?,?)",
        rows,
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


# Realistic vllm spec (mirrors live shape).
def _vllm_spec() -> dict:
    return {
        "schema_version": "1.1",
        "defaults": {
            "kv_cache_budget": 0.85,
            "max_context": 32768,
            "kv_cache_dtype": "fp8",
        },
        "constraints": {
            "kv_cache_budget": {
                "type": "numeric",
                "base_range": {"min": 0.5, "max": 0.95},
                "step": 0.05,
                "runtime_overrides": {
                    "vllm": {"max": 0.85, "warning_above": 0.75},
                },
            },
            "max_context": {
                "type": "values",
                "allowed": [2048, 4096, 8192, 16384, 32768],
            },
            "kv_cache_dtype": {
                "type": "enum",
                "allowed": ["auto", "bfloat16", "fp8", "fp8_e4m3", "fp8_e5m2", "fp8_inc"],
            },
        },
    }


# Realistic tensorrt spec (no kv_cache_dtype, no runtime_overrides).
def _trt_spec() -> dict:
    return {
        "schema_version": "1.1",
        "defaults": {
            "kv_cache_budget": 0.25,
            "max_context": 32768,
            "batch_size": 1,
        },
        "constraints": {
            "kv_cache_budget": {
                "type": "numeric",
                "base_range": {"min": 0.1, "max": 0.9},
                "step": 0.1,
                "warning_above": 0.5,
            },
            "max_context": {
                "type": "values",
                "allowed": [2048, 4096, 8192, 16384, 32768],
            },
            "batch_size": {
                "type": "values",
                "allowed": [1, 2, 4],
            },
        },
    }


# ======================================================================
# extract_targets — pure function, no DB needed
# ======================================================================

def test_extract_vllm_full_spec_all_six_targets_set() -> None:
    values, anomalies = pump_agent_spec.extract_targets(_vllm_spec(), "vllm")

    assert anomalies == []
    assert values["context_ui_max"] == 32768
    assert values["context_max_technical"] == 32768
    assert values["kv_cache_budget_ui_max"] == pytest.approx(0.85)
    # vllm runtime_overrides.vllm.max wins over base_range.max=0.95
    assert values["kv_cache_budget_max_technical"] == pytest.approx(0.85)
    assert values["kv_cache_dtype"] == "fp8"
    assert json.loads(values["kv_cache_dtype_allowed"]) == [
        "auto", "bfloat16", "fp8", "fp8_e4m3", "fp8_e5m2", "fp8_inc",
    ]


def test_extract_trt_full_spec_dtype_fields_stay_none() -> None:
    values, anomalies = pump_agent_spec.extract_targets(_trt_spec(), "tensorrt")

    assert anomalies == []
    assert values["context_ui_max"] == 32768
    assert values["context_max_technical"] == 32768
    assert values["kv_cache_budget_ui_max"] == pytest.approx(0.25)
    # No runtime_overrides → fall back to base_range.max=0.9
    assert values["kv_cache_budget_max_technical"] == pytest.approx(0.9)
    # TRT specs have no kv_cache_dtype block by design.
    assert values["kv_cache_dtype"] is None
    assert values["kv_cache_dtype_allowed"] is None


def test_runtime_overrides_take_priority_over_base_range() -> None:
    spec = _vllm_spec()
    # base_range.max=0.95, but vllm override says 0.85 → expect 0.85.
    values, _ = pump_agent_spec.extract_targets(spec, "vllm")
    assert values["kv_cache_budget_max_technical"] == pytest.approx(0.85)


def test_runtime_overrides_only_applied_for_matching_runtime() -> None:
    """An override block keyed under 'vllm' must NOT apply when runtime='tensorrt'."""
    spec = deepcopy(_vllm_spec())
    # spec has runtime_overrides.vllm.max=0.85, base_range.max=0.95
    values, _ = pump_agent_spec.extract_targets(spec, "tensorrt")
    # tensorrt doesn't match the override → fall through to base_range.max
    assert values["kv_cache_budget_max_technical"] == pytest.approx(0.95)


def test_missing_defaults_block_leaves_fields_none() -> None:
    spec = {"constraints": {"max_context": {"allowed": [1024, 2048]}}}
    values, anomalies = pump_agent_spec.extract_targets(spec, "vllm")
    assert values["context_ui_max"] is None
    assert values["context_max_technical"] == 2048
    assert values["kv_cache_budget_ui_max"] is None
    assert values["kv_cache_budget_max_technical"] is None
    assert values["kv_cache_dtype"] is None
    assert anomalies == []  # missing data is not an anomaly, just NULL


def test_completely_empty_spec_yields_all_none_no_anomalies() -> None:
    values, anomalies = pump_agent_spec.extract_targets({}, "vllm")
    assert all(v is None for v in values.values())
    assert anomalies == []


# ----------------------------------------------------------------------
# Plausibility anomalies (pump still writes the values)
# ----------------------------------------------------------------------

def test_anomaly_when_default_max_context_not_in_allowed_list() -> None:
    spec = _vllm_spec()
    spec["defaults"]["max_context"] = 99999  # not in allowed list
    values, anomalies = pump_agent_spec.extract_targets(spec, "vllm")

    # Per design: value still written, anomaly is raised separately.
    assert values["context_ui_max"] == 99999
    assert any("not in constraints.max_context.allowed" in a for a in anomalies)


def test_anomaly_when_ui_budget_above_max_technical() -> None:
    spec = _vllm_spec()
    spec["defaults"]["kv_cache_budget"] = 0.99      # higher than override 0.85
    values, anomalies = pump_agent_spec.extract_targets(spec, "vllm")

    assert values["kv_cache_budget_ui_max"] == pytest.approx(0.99)
    assert values["kv_cache_budget_max_technical"] == pytest.approx(0.85)
    assert any("> effective max" in a for a in anomalies)


def test_anomaly_when_default_dtype_not_in_allowed() -> None:
    spec = _vllm_spec()
    spec["defaults"]["kv_cache_dtype"] = "fp16_invented"
    values, anomalies = pump_agent_spec.extract_targets(spec, "vllm")

    assert values["kv_cache_dtype"] == "fp16_invented"
    assert any(
        "not in constraints.kv_cache_dtype.allowed" in a for a in anomalies
    )


def test_type_mismatch_yields_anomaly_and_none_value() -> None:
    spec = {"defaults": {"max_context": "not-an-int"}}
    values, anomalies = pump_agent_spec.extract_targets(spec, "vllm")
    assert values["context_ui_max"] is None
    assert any("defaults.max_context is not int" in a for a in anomalies)


# ======================================================================
# run() — DB-side pump
# ======================================================================

def test_run_happy_path_vllm_and_trt(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("vllm-qwen8b", "vllm", json.dumps(_vllm_spec())),
        ("trt-qwen32b", "tensorrt", json.dumps(_trt_spec())),
    ])

    report = pump_agent_spec.run(db)

    assert report.rows_total == 2
    assert report.rows_updated == 2
    assert report.rows_no_spec == 0
    assert report.rows_already_set == 0
    assert report.rows_skipped_anomaly == 0
    assert report.is_clean

    vllm_row = _read_row(db, "vllm-qwen8b")
    assert vllm_row["context_ui_max"] == 32768
    assert vllm_row["context_max_technical"] == 32768
    assert vllm_row["kv_cache_budget_ui_max"] == pytest.approx(0.85)
    assert vllm_row["kv_cache_budget_max_technical"] == pytest.approx(0.85)
    assert vllm_row["kv_cache_dtype"] == "fp8"
    assert json.loads(vllm_row["kv_cache_dtype_allowed"])[0] == "auto"

    trt_row = _read_row(db, "trt-qwen32b")
    assert trt_row["context_ui_max"] == 32768
    assert trt_row["kv_cache_budget_max_technical"] == pytest.approx(0.9)
    assert trt_row["kv_cache_dtype"] is None
    assert trt_row["kv_cache_dtype_allowed"] is None


def test_run_skips_rows_with_null_agent_spec(tmp_path: Path) -> None:
    """Ollama rows have agent_spec IS NULL by Charter §8 — must be skipped silently."""
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("ollama-qwen32b", "ollama", None),
        ("vllm-qwen8b", "vllm", json.dumps(_vllm_spec())),
    ])

    report = pump_agent_spec.run(db)

    assert report.rows_total == 2
    assert report.rows_no_spec == 1
    assert report.rows_updated == 1
    assert report.rows_skipped_anomaly == 0
    assert report.is_clean

    ollama_row = _read_row(db, "ollama-qwen32b")
    # Skipped → all targets stay NULL.
    for col in pump_agent_spec.TARGET_COLUMNS:
        assert ollama_row[col] is None


def test_run_records_null_target_counts_per_column(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("trt-1", "tensorrt", json.dumps(_trt_spec())),
        ("trt-2", "tensorrt", json.dumps(_trt_spec())),
    ])

    report = pump_agent_spec.run(db)

    # TRT specs have no kv_cache_dtype block → both rows miss those two fields.
    assert report.fields_left_null["kv_cache_dtype"] == 2
    assert report.fields_left_null["kv_cache_dtype_allowed"] == 2
    # Other targets ARE set → null counter zero.
    assert report.fields_left_null["context_ui_max"] == 0
    assert report.fields_left_null["kv_cache_budget_ui_max"] == 0


def test_run_idempotent_second_run_is_noop(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [("vllm-qwen8b", "vllm", json.dumps(_vllm_spec()))])

    first = pump_agent_spec.run(db)
    assert first.rows_updated == 1

    second = pump_agent_spec.run(db)
    assert second.rows_total == 1
    assert second.rows_already_set == 1
    assert second.rows_updated == 0
    assert second.rows_no_spec == 0
    assert second.is_clean


def test_run_already_set_row_is_left_alone(tmp_path: Path) -> None:
    """If kv_cache_budget_ui_max is already non-NULL, row is treated as 'already pumped'."""
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("p1", "vllm", json.dumps(_vllm_spec())),
        ("p2", "vllm", json.dumps(_vllm_spec())),
    ])
    # Manually pre-set p1's indicator with a different value.
    conn = sqlite3.connect(str(db))
    conn.execute(
        "UPDATE runtime_instances SET kv_cache_budget_ui_max = 0.5 "
        "WHERE runtime_profile_id = 'p1'"
    )
    conn.commit()
    conn.close()

    report = pump_agent_spec.run(db)

    assert report.rows_already_set == 1
    assert report.rows_updated == 1

    # p1 must still have the operator-set 0.5, not 0.85 from spec.
    p1 = _read_row(db, "p1")
    assert p1["kv_cache_budget_ui_max"] == pytest.approx(0.5)
    # And the other p1 fields stay NULL — pump must NOT have touched them.
    assert p1["context_ui_max"] is None
    assert p1["kv_cache_dtype"] is None


def test_run_invalid_json_is_anomaly(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("broken", "vllm", "{not valid json"),
        ("ok", "vllm", json.dumps(_vllm_spec())),
    ])

    report = pump_agent_spec.run(db)

    assert report.rows_skipped_anomaly == 1
    assert report.rows_updated == 1
    assert not report.is_clean
    assert report.anomalies[0]["profile_id"] == "broken"
    assert "JSON parse error" in report.anomalies[0]["reason"]
    # Broken row stays untouched.
    broken = _read_row(db, "broken")
    assert broken["kv_cache_budget_ui_max"] is None


def test_run_non_dict_json_is_anomaly(tmp_path: Path) -> None:
    """A JSON list at the top level is valid JSON but not a spec object."""
    db = tmp_path / "registry.db"
    _make_db(db, [("weird", "vllm", json.dumps(["not", "a", "dict"]))])

    report = pump_agent_spec.run(db)

    assert report.rows_skipped_anomaly == 1
    assert report.rows_updated == 0
    assert any("not a JSON object" in a["reason"] for a in report.anomalies)


def test_run_plausibility_anomaly_still_writes_values(tmp_path: Path) -> None:
    """A plausibility anomaly is reported but the row is still updated."""
    db = tmp_path / "registry.db"
    spec = _vllm_spec()
    spec["defaults"]["kv_cache_budget"] = 0.99  # > effective max 0.85
    _make_db(db, [("p", "vllm", json.dumps(spec))])

    report = pump_agent_spec.run(db)

    assert report.rows_updated == 1
    assert report.rows_skipped_anomaly == 0   # row was NOT skipped
    assert not report.is_clean                # but anomaly was logged
    assert any("> effective max" in a["reason"] for a in report.anomalies)

    row = _read_row(db, "p")
    assert row["kv_cache_budget_ui_max"] == pytest.approx(0.99)
    assert row["kv_cache_budget_max_technical"] == pytest.approx(0.85)


# ======================================================================
# Infrastructure
# ======================================================================

def test_missing_db_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Registry DB"):
        pump_agent_spec.run(tmp_path / "missing.db")


def test_missing_runtime_instances_table_raises(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="runtime_instances table missing"):
        pump_agent_spec.run(db)


# ======================================================================
# Report writing
# ======================================================================

def test_write_report_clean(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [("p", "vllm", json.dumps(_vllm_spec()))])
    report = pump_agent_spec.run(db)

    out = pump_agent_spec.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "Pump Report: agent_spec Unpack" in text
    assert "Total rows scanned: **1**" in text
    assert "Rows updated this run: **1**" in text
    assert "CLEAN" in text
    # Out-of-scope section must surface so reviewers see the deviation.
    assert "Out-of-Scope Columns" in text
    assert "`cli_flags`" in text
    assert "`fc_parser`" in text


def test_write_report_with_anomaly_and_no_spec(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [
        ("ollama", "ollama", None),
        ("broken", "vllm", "{bad json"),
        ("trt-only", "tensorrt", json.dumps(_trt_spec())),
    ])
    report = pump_agent_spec.run(db)
    out = pump_agent_spec.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "ANOMALIES" in text
    assert "JSON parse error" in text
    assert "Rows skipped (agent_spec IS NULL" in text
    # TRT row contributes to NULL counter for the dtype fields.
    assert "`kv_cache_dtype`" in text
