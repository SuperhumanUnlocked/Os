# ---
# Header_Standard: "V1.4"
# Title: "Whole-file Multi-read Batch Pre-flight Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationRouter.Tests.WholeReadMultiBatch"
# FilePath: "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   BL-082 AP-4: fail-fast batch pre-flight for whole-file access_read_multi.
#   Covers OperationRouter.preflight_whole_read_multi (allow_full_file gate,
#   per-file cap, aggregate vs BATCH_BYTE_CEILING, missing-file sizing) and the
#   shared batch_preflight_body rejection-shape helper.
# DocID: "bl082-ap4-batch-preflight-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
#   - "Gepetto.M2.Flow.RoutedResults"
# DependsOn:
#   - "pip:pytest"
# ---

"""Whole-file multi-read fail-fast batch pre-flight (AP-4)."""

from __future__ import annotations

from unittest.mock import MagicMock

from Gepetto.EC.file_service import bounds
from Gepetto.EC.file_service.file_ops import ClientLimits
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.M2.flow.routed_results import RoutedReadResult, batch_preflight_body


def _router(limits):
    access = MagicMock()
    access.get_client_limits.return_value = limits
    return OperationRouter(access, MagicMock(), MagicMock(), MagicMock())


def _stat_result(size):
    """A routed stat result: size=None models a missing / non-file path."""
    if size is None:
        return RoutedReadResult(
            outcome="success",
            data={"exists": False, "type": None, "size_bytes": None},
        )
    return RoutedReadResult(
        outcome="success",
        data={"exists": True, "type": "file", "size_bytes": size},
    )


def _wire_stat(router, sizes):
    """Stub route_read so each StatParams(path) yields sizes[path]."""
    def fake(_cid, action, params):
        assert action == "stat"
        return _stat_result(sizes[params.path])

    router.route_read = MagicMock(side_effect=fake)


# --- OperationRouter.preflight_whole_read_multi -----------------------------


def test_gate_blocks_when_allow_full_file_false():
    """allow_full_file=False -> allowed False, and NO stat work is done."""
    router = _router(ClientLimits(max_lines=0, max_bytes=0, allow_full_file=False))
    router.route_read = MagicMock()  # must not be called
    pre = router.preflight_whole_read_multi("c1", ["a.txt", "b.txt"])
    assert pre["allowed"] is False
    assert router.route_read.call_count == 0


def test_gate_blocks_when_client_unknown():
    """Unknown client (get_client_limits -> None) -> allowed False."""
    router = _router(None)
    pre = router.preflight_whole_read_multi("ghost", ["a.txt"])
    assert pre["allowed"] is False


def test_within_ceiling_fits_and_sums_sizes():
    router = _router(ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True))
    _wire_stat(router, {"a.txt": 100, "b.txt": 200})
    pre = router.preflight_whole_read_multi("c1", ["a.txt", "b.txt"])
    assert pre["allowed"] is True
    assert pre["fits"] is True
    assert pre["requested_bytes_total"] == 300
    assert pre["files"] == [
        {"path": "a.txt", "size_bytes": 100, "counted_bytes": 100},
        {"path": "b.txt", "size_bytes": 200, "counted_bytes": 200},
    ]


def test_over_ceiling_does_not_fit(monkeypatch):
    monkeypatch.setattr(bounds, "BATCH_BYTE_CEILING", 5)
    router = _router(ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True))
    _wire_stat(router, {"a.txt": 10})
    pre = router.preflight_whole_read_multi("c1", ["a.txt"])
    assert pre["fits"] is False
    assert pre["requested_bytes_total"] == 10
    assert pre["batch_byte_ceiling"] == 5


def test_per_file_cap_bounds_the_count():
    """counted_bytes is min(file_size, effective_per_file_cap)."""
    router = _router(ClientLimits(max_lines=0, max_bytes=10, allow_full_file=True))
    _wire_stat(router, {"big.txt": 1000})
    pre = router.preflight_whole_read_multi("c1", ["big.txt"])
    assert pre["files"][0]["counted_bytes"] == 10  # capped, not 1000
    assert pre["requested_bytes_total"] == 10


def test_missing_file_counts_zero():
    router = _router(ClientLimits(max_lines=0, max_bytes=0, allow_full_file=True))
    _wire_stat(router, {"gone.txt": None})
    pre = router.preflight_whole_read_multi("c1", ["gone.txt"])
    assert pre["files"][0]["size_bytes"] is None
    assert pre["files"][0]["counted_bytes"] == 0
    assert pre["requested_bytes_total"] == 0


# --- batch_preflight_body (shared rejection-shape helper) --------------------


def _verdict(allowed=True, fits=True):
    return {
        "allowed": allowed,
        "fits": fits,
        "files": [{"path": "a.txt", "size_bytes": 10, "counted_bytes": 10}],
        "requested_bytes_total": 10,
        "batch_byte_ceiling": 5,
    }


def test_body_none_when_batch_proceeds():
    assert batch_preflight_body(_verdict(allowed=True, fits=True)) is None


def test_body_denied_when_gate_not_held():
    body = batch_preflight_body(_verdict(allowed=False))
    assert body["status"] == "denied"
    assert body["reason"] == "full_read_not_permitted"


def test_body_error_when_ceiling_exceeded():
    body = batch_preflight_body(_verdict(allowed=True, fits=False))
    assert body["status"] == "error"
    assert body["reason"] == "batch_byte_ceiling_exceeded"
    # Per-file sizes + totals so the caller can re-request a subset.
    assert body["files"][0]["size_bytes"] == 10
    assert body["requested_bytes_total"] == 10
    assert body["batch_byte_ceiling"] == 5
