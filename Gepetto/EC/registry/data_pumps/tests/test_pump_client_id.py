# ---
# Header_Standard: "V1.4"
# Title: "Tests for Pump: client_id"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.DataPumps.Tests.PumpClientId"
# FilePath: "Gepetto/EC/registry/data_pumps/tests/test_pump_client_id.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for pump_client_id: correct mapping, anomaly detection, idempotency.
#   Registry side uses minimal inline schema (only 3 columns the pump touches).
#   MK side uses the canonical make_test_governance_db helper so we exercise
#   the real MK schema and avoid drift.
# DocID: "bcb046090101010000000000000000a1"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""Tests for ``pump_client_id`` (Phase 1.1)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from Gepetto.EC.registry.data_pumps import pump_client_id
from Gepetto.MK.governance.testing import (
    SlotActivation,
    make_test_governance_db,
)


# Minimal registry schema — only the columns the pump reads/writes.
_REGISTRY_SCHEMA = """
CREATE TABLE runtime_instances (
    runtime_profile_id TEXT PRIMARY KEY,
    device             TEXT NOT NULL,
    client_id          TEXT
);
"""


def _make_registry(path: Path, rows: list[tuple[str, str, str | None]]) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(_REGISTRY_SCHEMA)
    conn.executemany(
        "INSERT INTO runtime_instances (runtime_profile_id, device, client_id) "
        "VALUES (?, ?, ?)",
        rows,
    )
    conn.commit()
    conn.close()


def _read_rows(path: Path) -> dict[str, str | None]:
    """Return profile_id -> client_id mapping from the registry."""
    conn = sqlite3.connect(str(path))
    rows = conn.execute(
        "SELECT runtime_profile_id, client_id FROM runtime_instances"
    ).fetchall()
    conn.close()
    return {r[0]: r[1] for r in rows}


def _mk_with_spark(tmp_path: Path) -> Path:
    """MK DB with internal_2 activated as 'Spark'."""
    return make_test_governance_db(
        tmp_path,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                policy_role="local_remote",
            ),
        ],
        filename="mk_spark.db",
    )


def _mk_with_proart(tmp_path: Path) -> Path:
    """MK DB with internal_1 activated as 'ProArt'."""
    return make_test_governance_db(
        tmp_path,
        activate=[
            SlotActivation(
                slot="internal_1",
                display_name="ProArt",
                policy_role="local_remote",
            ),
        ],
        filename="mk_proart.db",
    )


def _mk_seed_only(tmp_path: Path) -> Path:
    """MK DB with seeded slots only — no activations.

    All 7 slots exist as rows after seeding (Seed 001), but most have
    NULL ``display_name``. ``MKStore.get_client`` will still return a row.
    """
    return make_test_governance_db(tmp_path, filename="mk_seed.db")


# ----------------------------------------------------------------------
# Happy path
# ----------------------------------------------------------------------

def test_spark_rows_get_internal_2(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [
        ("vllm-qwen32b", "spark", None),
        ("trt-qwen32b", "spark", None),
    ])
    mk = _mk_with_spark(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_total == 2
    assert report.rows_updated == 2
    assert report.rows_already_set == 0
    assert report.rows_skipped_anomaly == 0
    assert report.is_clean

    rows = _read_rows(registry)
    assert rows["vllm-qwen32b"] == "internal_2"
    assert rows["trt-qwen32b"] == "internal_2"


def test_proart_rows_get_internal_1(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [
        ("vllm-localmodel", "proart", None),
    ])
    mk = _mk_with_proart(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_updated == 1
    assert report.is_clean
    assert _read_rows(registry)["vllm-localmodel"] == "internal_1"


def test_already_set_rows_are_left_alone(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [
        ("a", "spark", "internal_2"),  # already set
        ("b", "spark", None),          # to be filled
    ])
    mk = _mk_with_spark(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_total == 2
    assert report.rows_already_set == 1
    assert report.rows_updated == 1
    assert report.rows_skipped_anomaly == 0


# ----------------------------------------------------------------------
# Idempotency
# ----------------------------------------------------------------------

def test_second_run_is_noop(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("a", "spark", None)])
    mk = _mk_with_spark(tmp_path)

    first = pump_client_id.run(registry, mk)
    assert first.rows_updated == 1

    second = pump_client_id.run(registry, mk)
    assert second.rows_total == 1
    assert second.rows_already_set == 1
    assert second.rows_updated == 0
    assert second.is_clean


# ----------------------------------------------------------------------
# Anomaly detection
# ----------------------------------------------------------------------

def test_unknown_device_is_anomaly(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [
        ("x", "atari", None),  # not in DEVICE_TO_SLOT
    ])
    mk = _mk_with_spark(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_updated == 0
    assert report.rows_skipped_anomaly == 1
    assert not report.is_clean
    assert report.anomalies[0]["profile_id"] == "x"
    assert "atari" in report.anomalies[0]["reason"]
    assert _read_rows(registry)["x"] is None


def test_target_slot_missing_in_mk_is_anomaly(
    tmp_path: Path, monkeypatch
) -> None:
    """If the device→slot mapping points at a slot the MK DB doesn't return
    (simulated by mapping to a non-slot string), the pump must skip the row.
    """
    # Use a custom mapping that points spark at a non-existent slot.
    monkeypatch.setitem(
        pump_client_id.DEVICE_TO_SLOT, "spark", "internal_99"
    )
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("a", "spark", None)])
    mk = _mk_seed_only(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_updated == 0
    assert report.rows_skipped_anomaly == 1
    # The 7-slot universe check fires before the MK lookup.
    assert "7-slot universe" in report.anomalies[0]["reason"]
    assert _read_rows(registry)["a"] is None


# ----------------------------------------------------------------------
# Forbidden-slot guard
# ----------------------------------------------------------------------

def test_forbidden_slot_internal_0_is_rejected(
    tmp_path: Path, monkeypatch
) -> None:
    """If the mapping ever pointed at internal_0, the pump must refuse."""
    monkeypatch.setitem(
        pump_client_id.DEVICE_TO_SLOT, "rogue_device", "internal_0"
    )
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("p", "rogue_device", None)])
    mk = _mk_seed_only(tmp_path)

    report = pump_client_id.run(registry, mk)

    assert report.rows_updated == 0
    assert report.rows_skipped_anomaly == 1
    assert "operator slot" in report.anomalies[0]["reason"]


# ----------------------------------------------------------------------
# Infrastructure errors
# ----------------------------------------------------------------------

def test_missing_registry_raises(tmp_path: Path) -> None:
    mk = _mk_with_spark(tmp_path)
    with pytest.raises(FileNotFoundError, match="Registry DB"):
        pump_client_id.run(tmp_path / "does_not_exist.db", mk)


def test_missing_mk_raises(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("a", "spark", None)])
    with pytest.raises(FileNotFoundError, match="MK governance"):
        pump_client_id.run(registry, tmp_path / "no_mk.db")


# ----------------------------------------------------------------------
# Report writing
# ----------------------------------------------------------------------

def test_write_report_creates_markdown(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("a", "spark", None)])
    mk = _mk_with_spark(tmp_path)

    report = pump_client_id.run(registry, mk)
    report_dir = tmp_path / "reports"
    out = pump_client_id.write_report(report, report_dir)

    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "Pump Report: client_id Backfill" in text
    assert "Total rows scanned: **1**" in text
    assert "Rows updated this run: **1**" in text
    assert "CLEAN" in text


def test_write_report_includes_anomalies(tmp_path: Path) -> None:
    registry = tmp_path / "registry.db"
    _make_registry(registry, [("x", "atari", None)])
    mk = _mk_with_spark(tmp_path)

    report = pump_client_id.run(registry, mk)
    out = pump_client_id.write_report(report, tmp_path / "reports")
    text = out.read_text(encoding="utf-8")

    assert "ANOMALIES" in text
    assert "atari" in text
