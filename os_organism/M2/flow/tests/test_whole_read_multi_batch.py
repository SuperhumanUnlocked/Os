from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from os_organism.EC.file_service import bounds
from os_organism.EC.file_service.file_ops import ClientLimits
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.flow.routed_results import RoutedReadResult, batch_preflight_body

pytestmark = [
    pytest.mark.os_organism_proof("m2.batch_preflight.oracle"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring"),
]


def _router(limits):
    """The per-file cap comes from the client snapshot the capability gate's
    identity check returns (BL-165: limits are the gate's, not a second
    MK read)."""
    gate = MagicMock()
    gate.identity.return_value = SimpleNamespace(
        max_lines=limits.max_lines, max_bytes=limits.max_bytes,
    )
    return OperationRouter(
        gate=gate, executor_registry=MagicMock(), confirmation_hub=MagicMock(),
        session_request_store=MagicMock(), channel="mcp",
    )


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


# OperationRouter.preflight_whole_read_multi


@pytest.mark.tier_b
def test_within_ceiling_fits_and_sums_sizes():
    router = _router(ClientLimits(max_lines=0, max_bytes=0))
    _wire_stat(router, {"a.txt": 100, "b.txt": 200})
    pre = router.preflight_whole_read_multi("c1", ["a.txt", "b.txt"])
    assert pre["fits"] is True
    assert pre["requested_bytes_total"] == 300
    assert pre["files"] == [
        {"path": "a.txt", "size_bytes": 100, "counted_bytes": 100},
        {"path": "b.txt", "size_bytes": 200, "counted_bytes": 200},
    ]


def test_over_ceiling_does_not_fit(monkeypatch):
    monkeypatch.setattr(bounds, "BATCH_BYTE_CEILING", 5)
    router = _router(ClientLimits(max_lines=0, max_bytes=0))
    _wire_stat(router, {"a.txt": 10})
    pre = router.preflight_whole_read_multi("c1", ["a.txt"])
    assert pre["fits"] is False
    assert pre["requested_bytes_total"] == 10
    assert pre["batch_byte_ceiling"] == 5


def test_per_file_cap_bounds_the_count():
    """counted_bytes is min(file_size, effective_per_file_cap)."""
    router = _router(ClientLimits(max_lines=0, max_bytes=10))
    _wire_stat(router, {"big.txt": 1000})
    pre = router.preflight_whole_read_multi("c1", ["big.txt"])
    assert pre["files"][0]["counted_bytes"] == 10  # capped, not 1000
    assert pre["requested_bytes_total"] == 10


@pytest.mark.tier_b
def test_missing_file_counts_zero():
    router = _router(ClientLimits(max_lines=0, max_bytes=0))
    _wire_stat(router, {"gone.txt": None})
    pre = router.preflight_whole_read_multi("c1", ["gone.txt"])
    assert pre["files"][0]["size_bytes"] is None
    assert pre["files"][0]["counted_bytes"] == 0
    assert pre["requested_bytes_total"] == 0


@pytest.mark.tier_b
def test_identity_denial_sizes_against_the_default_cap():
    """An unknown/unoccupied client is not a batch rejection: the pre-flight
    sizes against the default per-file cap, the per-file reads deny."""
    from os_organism.M2.policy.capability_gate import GateDenial, GateReason

    router = _router(ClientLimits(max_lines=0, max_bytes=0))
    router.gate.identity.return_value = GateDenial(GateReason.UNKNOWN_CLIENT, "c1")
    _wire_stat(router, {"a.txt": 100})
    pre = router.preflight_whole_read_multi("c1", ["a.txt"])
    assert pre["fits"] is True
    assert pre["files"][0]["counted_bytes"] == min(100, bounds.DEFAULT_BYTE_CEILING)


@pytest.mark.tier_b
def test_no_allow_full_file_gate():
    """Whole-read has no permission gate, only the byte ceiling; the verdict
    carries no 'allowed' key."""
    router = _router(ClientLimits(max_lines=0, max_bytes=0))
    _wire_stat(router, {"a.txt": 100})
    pre = router.preflight_whole_read_multi("c1", ["a.txt"])
    assert "allowed" not in pre
    assert pre["fits"] is True
    assert pre["requested_bytes_total"] == 100


# batch_preflight_body (shared rejection-shape helper)


def _verdict(fits=True):
    return {
        "fits": fits,
        "files": [{"path": "a.txt", "size_bytes": 10, "counted_bytes": 10}],
        "requested_bytes_total": 10,
        "batch_byte_ceiling": 5,
    }


@pytest.mark.tier_b
def test_body_none_when_batch_proceeds():
    assert batch_preflight_body(_verdict(fits=True)) is None


def test_body_error_when_ceiling_exceeded():
    body = batch_preflight_body(_verdict(fits=False))
    assert body["status"] == "error"
    assert body["reason"] == "batch_byte_ceiling_exceeded"
    # Per-file sizes + totals so the caller can re-request a subset.
    assert body["files"][0]["size_bytes"] == 10
    assert body["requested_bytes_total"] == 10
    assert body["batch_byte_ceiling"] == 5
