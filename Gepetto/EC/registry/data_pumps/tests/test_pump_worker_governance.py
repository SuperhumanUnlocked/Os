# ---
# Header_Standard: "V1.4"
# Title: "Tests for Pump: Worker Governance"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.Tests.PumpWorkerGovernance"
# FilePath: "Gepetto/EC/registry/data_pumps/tests/test_pump_worker_governance.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for pump_worker_governance: validate_entry purity, run() match
#   logic, multi-row match, no-entry skip, idempotency, malformed entry
#   handling, YAML-level errors, orphan detection, report writing.
# DocID: "bcb046090104010000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Tests for ``pump_worker_governance`` (Phase 1.4)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.registry.data_pumps import pump_worker_governance


# ----------------------------------------------------------------------
# Schema + fixture builders
# ----------------------------------------------------------------------

# Minimal schema: rerun indicator + 4 worker target columns + worker_capable
# + (PK, model_id).
_REGISTRY_SCHEMA = """
CREATE TABLE runtime_instances (
    runtime_profile_id    TEXT PRIMARY KEY,
    model_id              TEXT NOT NULL,
    worker_status         TEXT,
    default_max_tokens    INTEGER,
    default_temperature   REAL,
    worker_context_limit  INTEGER,
    worker_capable        BOOLEAN DEFAULT 0
);
"""


def _make_db(path: Path, rows: list[tuple]) -> None:
    """Build a fresh test registry with given rows.

    Each row is ``(profile_id, model_id)``. All target columns start NULL
    (worker_capable starts at default 0).
    """
    conn = sqlite3.connect(str(path))
    conn.executescript(_REGISTRY_SCHEMA)
    conn.executemany(
        "INSERT INTO runtime_instances (runtime_profile_id, model_id) VALUES (?,?)",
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


def _write_yaml(path: Path, governance: dict) -> Path:
    path.write_text(
        yaml.safe_dump({"worker_governance": governance}, sort_keys=False),
        encoding="utf-8",
    )
    return path


def _full_entry(status: str = "supported") -> dict:
    return {
        "status": status,
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    }


# ======================================================================
# validate_entry — pure function
# ======================================================================

def test_validate_entry_full_valid() -> None:
    assert pump_worker_governance.validate_entry(_full_entry()) == []


def test_validate_entry_all_four_statuses_valid() -> None:
    for status in ("recommended", "supported", "experimental", "paused"):
        assert pump_worker_governance.validate_entry(_full_entry(status)) == [], status


def test_validate_entry_unknown_status_fails() -> None:
    issues = pump_worker_governance.validate_entry(_full_entry("paased"))  # typo
    assert any("not in allowed set" in i for i in issues)


def test_validate_entry_missing_field_fails() -> None:
    entry = _full_entry()
    del entry["context_limit"]
    issues = pump_worker_governance.validate_entry(entry)
    assert any("missing required field 'context_limit'" in i for i in issues)


def test_validate_entry_wrong_type_max_tokens_fails() -> None:
    entry = _full_entry()
    entry["max_tokens"] = "not-an-int"
    issues = pump_worker_governance.validate_entry(entry)
    assert any("max_tokens not int" in i for i in issues)


def test_validate_entry_temperature_int_is_ok() -> None:
    """temperature=0 (int) must pass even though we store REAL."""
    entry = _full_entry()
    entry["temperature"] = 0
    assert pump_worker_governance.validate_entry(entry) == []


def test_validate_entry_temperature_float_is_ok() -> None:
    entry = _full_entry()
    entry["temperature"] = 0.7
    assert pump_worker_governance.validate_entry(entry) == []


def test_validate_entry_non_dict_fails() -> None:
    issues = pump_worker_governance.validate_entry("not a dict")  # type: ignore[arg-type]
    assert any("not a dict" in i for i in issues)


def test_validate_entry_collects_multiple_issues() -> None:
    bad = {"status": "wrong", "max_tokens": "x"}  # missing temperature, context_limit
    issues = pump_worker_governance.validate_entry(bad)
    assert len(issues) >= 3  # at least: bad status, bad max_tokens, missing temp+ctx


# ======================================================================
# load_yaml
# ======================================================================

def test_load_yaml_happy_path(tmp_path: Path) -> None:
    p = _write_yaml(tmp_path / "wg.yaml", {"model-1": _full_entry()})
    out = pump_worker_governance.load_yaml(p)
    assert "model-1" in out
    assert out["model-1"]["status"] == "supported"


def test_load_yaml_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="YAML file not found"):
        pump_worker_governance.load_yaml(tmp_path / "missing.yaml")


def test_load_yaml_malformed_raises(tmp_path: Path) -> None:
    p = tmp_path / "bad.yaml"
    p.write_text("key: : : not yaml", encoding="utf-8")
    with pytest.raises(RuntimeError, match="YAML parse error"):
        pump_worker_governance.load_yaml(p)


def test_load_yaml_missing_top_key_raises(tmp_path: Path) -> None:
    p = tmp_path / "wrong.yaml"
    p.write_text("some_other_key: foo", encoding="utf-8")
    with pytest.raises(RuntimeError, match="missing 'worker_governance' top-level key"):
        pump_worker_governance.load_yaml(p)


def test_load_yaml_top_level_not_a_mapping_raises(tmp_path: Path) -> None:
    p = tmp_path / "list.yaml"
    p.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="not a mapping"):
        pump_worker_governance.load_yaml(p)


# ======================================================================
# run() — DB + YAML integration
# ======================================================================

def test_run_happy_path_single_match(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(
        tmp_path / "wg.yaml",
        {"model-A": _full_entry("recommended")},
    )
    _make_db(db, [("p1", "model-A")])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_total == 1
    assert report.rows_updated == 1
    assert report.rows_no_governance_entry == 0
    assert report.rows_already_set == 0
    assert report.rows_skipped_anomaly == 0
    assert report.yaml_orphans == []
    assert report.is_clean

    row = _read_row(db, "p1")
    assert row["worker_status"] == "recommended"
    assert row["default_max_tokens"] == 4096
    assert row["default_temperature"] == pytest.approx(0.0)
    assert row["worker_context_limit"] == 32768
    assert row["worker_capable"] == 1


def test_run_one_yaml_entry_matches_two_rows(tmp_path: Path) -> None:
    """Same model_id deployed as vllm AND tensorrt: both rows get the overlay."""
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(
        tmp_path / "wg.yaml",
        {"shared-model": _full_entry("supported")},
    )
    _make_db(db, [
        ("vllm-shared", "shared-model"),
        ("trt-shared", "shared-model"),
    ])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_updated == 2
    assert report.is_clean

    a = _read_row(db, "vllm-shared")
    b = _read_row(db, "trt-shared")
    assert a["worker_status"] == "supported"
    assert b["worker_status"] == "supported"
    assert a["worker_capable"] == 1
    assert b["worker_capable"] == 1


def test_run_rows_without_yaml_entry_are_left_alone(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"covered": _full_entry()})
    _make_db(db, [
        ("p-covered", "covered"),
        ("p-uncovered", "some-ollama-model"),
    ])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_total == 2
    assert report.rows_updated == 1
    assert report.rows_no_governance_entry == 1

    uncovered = _read_row(db, "p-uncovered")
    assert uncovered["worker_status"] is None
    assert uncovered["default_max_tokens"] is None
    # And worker_capable remains at default 0 — not touched.
    assert uncovered["worker_capable"] == 0


def test_run_idempotent_second_run_is_noop(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})
    _make_db(db, [("p", "m")])

    first = pump_worker_governance.run(db, yaml_path)
    assert first.rows_updated == 1

    second = pump_worker_governance.run(db, yaml_path)
    assert second.rows_total == 1
    assert second.rows_already_set == 1
    assert second.rows_updated == 0
    assert second.is_clean


def test_run_already_set_row_is_left_alone(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(
        tmp_path / "wg.yaml",
        {"m": _full_entry("recommended")},
    )
    _make_db(db, [("p", "m")])

    # Operator pre-set a different status before pump runs.
    conn = sqlite3.connect(str(db))
    conn.execute(
        "UPDATE runtime_instances SET worker_status = 'paused' WHERE runtime_profile_id = 'p'"
    )
    conn.commit()
    conn.close()

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_already_set == 1
    assert report.rows_updated == 0
    # Operator value preserved.
    row = _read_row(db, "p")
    assert row["worker_status"] == "paused"
    # And worker_capable stays at default 0 (pump never touched the row).
    assert row["worker_capable"] == 0


def test_run_already_set_row_with_yaml_entry_is_not_orphan(tmp_path: Path) -> None:
    """If a row is already set, its YAML entry must NOT be flagged as orphan."""
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})
    _make_db(db, [("p", "m")])
    conn = sqlite3.connect(str(db))
    conn.execute(
        "UPDATE runtime_instances SET worker_status = 'paused' WHERE runtime_profile_id = 'p'"
    )
    conn.commit()
    conn.close()

    report = pump_worker_governance.run(db, yaml_path)
    assert report.yaml_orphans == []
    assert report.is_clean


def test_run_yaml_orphan_reported(tmp_path: Path) -> None:
    """A YAML key that matches no DB row is reported as orphan."""
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(
        tmp_path / "wg.yaml",
        {
            "matched-model": _full_entry(),
            "ghost-model": _full_entry(),  # has no row in DB
        },
    )
    _make_db(db, [("p", "matched-model")])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_updated == 1
    assert report.yaml_orphans == ["ghost-model"]
    assert not report.is_clean  # orphan flips status


def test_run_malformed_entry_is_anomaly_row_skipped(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    bad_entry = {"status": "fictional", "max_tokens": 4096, "temperature": 0, "context_limit": 32768}
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": bad_entry})
    _make_db(db, [("p", "m")])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_skipped_anomaly == 1
    assert report.rows_updated == 0
    assert any("not in allowed set" in a["reason"] for a in report.anomalies)
    # Row stays unchanged.
    row = _read_row(db, "p")
    assert row["worker_status"] is None
    assert row["worker_capable"] == 0


def test_run_temperature_is_coerced_to_float(tmp_path: Path) -> None:
    """YAML 0 (int) must end up as REAL 0.0 in DB."""
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})
    _make_db(db, [("p", "m")])

    pump_worker_governance.run(db, yaml_path)
    row = _read_row(db, "p")
    assert row["default_temperature"] == pytest.approx(0.0)
    assert isinstance(row["default_temperature"], float)


def test_run_full_realistic_six_entries(tmp_path: Path) -> None:
    """Mirror the live YAML shape: 6 entries, 6 matched rows, 0 orphans."""
    db = tmp_path / "registry.db"
    governance = {
        "nvidia/Qwen3-8B-NVFP4": _full_entry("recommended"),
        "nvidia/Qwen3-8B-FP8": _full_entry("supported"),
        "nvidia/Qwen3-14B-NVFP4": _full_entry("supported"),
        "nvidia/Qwen3-32B-NVFP4": _full_entry("supported"),
        "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8": _full_entry("experimental"),
        "qwen2.5:32b": {**_full_entry("supported"), "temperature": 0.7},
    }
    yaml_path = _write_yaml(tmp_path / "wg.yaml", governance)
    _make_db(db, [
        ("vllm-qwen8b-fp4", "nvidia/Qwen3-8B-NVFP4"),
        ("vllm-qwen8b-fp8", "nvidia/Qwen3-8B-FP8"),
        ("vllm-qwen14b-fp4", "nvidia/Qwen3-14B-NVFP4"),
        ("vllm-qwen32b-fp4", "nvidia/Qwen3-32B-NVFP4"),
        ("vllm-nemotron-nano30b", "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8"),
        ("ollama-qwen2.5:32b", "qwen2.5:32b"),
        # Plus an extra DB row not covered by YAML.
        ("trt-something", "some-other-model"),
    ])

    report = pump_worker_governance.run(db, yaml_path)

    assert report.rows_total == 7
    assert report.rows_updated == 6
    assert report.rows_no_governance_entry == 1
    assert report.yaml_orphans == []
    assert report.is_clean

    rec = _read_row(db, "vllm-qwen8b-fp4")
    assert rec["worker_status"] == "recommended"
    chat = _read_row(db, "ollama-qwen2.5:32b")
    assert chat["default_temperature"] == pytest.approx(0.7)
    uncovered = _read_row(db, "trt-something")
    assert uncovered["worker_status"] is None
    assert uncovered["worker_capable"] == 0


# ======================================================================
# Infrastructure
# ======================================================================

def test_run_missing_db_raises(tmp_path: Path) -> None:
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})
    with pytest.raises(FileNotFoundError, match="Registry DB"):
        pump_worker_governance.run(tmp_path / "missing.db", yaml_path)


def test_run_missing_yaml_raises(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    _make_db(db, [])
    with pytest.raises(FileNotFoundError, match="YAML file not found"):
        pump_worker_governance.run(db, tmp_path / "missing.yaml")


def test_run_missing_runtime_instances_table_raises(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.commit()
    conn.close()
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})

    with pytest.raises(RuntimeError, match="runtime_instances table missing"):
        pump_worker_governance.run(db, yaml_path)


# ======================================================================
# Report writing
# ======================================================================

def test_write_report_clean(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(tmp_path / "wg.yaml", {"m": _full_entry()})
    _make_db(db, [("p", "m")])
    report = pump_worker_governance.run(db, yaml_path)

    out = pump_worker_governance.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "Pump Report: Worker Governance Backfill" in text
    assert "YAML entries total: **1**" in text
    assert "Rows updated this run: **1**" in text
    assert "CLEAN" in text
    # Out-of-scope section must mention fc_parser explicitly — closes 1.3 deviation.
    assert "fc_parser" in text


def test_write_report_with_orphan_and_anomaly(tmp_path: Path) -> None:
    db = tmp_path / "registry.db"
    yaml_path = _write_yaml(
        tmp_path / "wg.yaml",
        {
            "valid-match": _full_entry(),
            "ghost": _full_entry(),  # orphan
            "broken": {"status": "wrong", "max_tokens": 4096, "temperature": 0, "context_limit": 32768},
        },
    )
    _make_db(db, [
        ("p1", "valid-match"),
        ("p2", "broken"),
    ])
    report = pump_worker_governance.run(db, yaml_path)

    out = pump_worker_governance.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "ANOMALIES" in text
    assert "ghost" in text  # orphan listed
    assert "not in allowed set" in text  # malformed entry reason
