from __future__ import annotations

import pytest

from os_organism.EC.file_service.adapters.http_common import (
    routed_read_multi_entry_to_http,
    routed_read_to_http,
)
from os_organism.M2.flow.routed_results import RoutedReadResult

pytestmark = [
    pytest.mark.os_organism_proof("governance.ops_authorization.oracle.refusal"),
    pytest.mark.os_organism_proof("m2.result_wire_contracts.wiring.file_service"),
]


def test_routed_read_to_http_denied_forwards_failure_class() -> None:
    """A mapped denied read result carries failure_class on the 403 body;
    status and reason are unchanged."""
    routed = RoutedReadResult(
        outcome="denied",
        failure_class="file_not_found",
        reason="file_not_found",
        diagnostics={"resolved_path": "/abs/x"},
    )
    status, body = routed_read_to_http(routed)

    assert status == 403
    assert body["failure_class"] == "file_not_found"
    assert body["reason"] == "file_not_found"
    assert body["status"] == "denied"


@pytest.mark.tier_b
def test_routed_read_to_http_denied_without_failure_class_omits_field() -> None:
    """An unmapped denied read result (failure_class None) renders the
    pre-Addendum-C shape: no failure_class key, 403/reason unchanged."""
    routed = RoutedReadResult(
        outcome="denied",
        reason="unknown_action",
    )
    status, body = routed_read_to_http(routed)

    assert status == 403
    assert "failure_class" not in body
    assert body["reason"] == "unknown_action"
    assert body["status"] == "denied"


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("routed_kwargs", "path", "expected", "absent"),
    [
        # the default requester body keeps data, omits audit diagnostics.
        (
            {
                "outcome": "success",
                "data": {
                    "content": "abc",
                    "lines_returned": 1,
                    "total_lines": 3,
                    "extra_data": "kept",
                },
                "diagnostics": {"client_id": "internal_2", "resolved_path": "/abs/x"},
            },
            "x.txt",
            {"status": "success", "content": "abc", "extra_data": "kept"},
            ("client_id", "resolved_path"),
        ),
        # failure_class/reason are top-level (kept); diagnostics omitted.
        (
            {
                "outcome": "denied",
                "failure_class": "file_not_found",
                "reason": "file_not_found",
                "diagnostics": {"race_after_access_check": True, "resolved_path": "/abs/missing"},
            },
            "missing.txt",
            {"status": "denied", "failure_class": "file_not_found", "reason": "file_not_found"},
            ("race_after_access_check", "resolved_path"),
        ),
        # data + failure_class + reason kept; diagnostics omitted.
        (
            {
                "outcome": "error",
                "data": {"partial": True},
                "failure_class": "operation_failed",
                "reason": "read_failed",
                "diagnostics": {"client_id": "external_1"},
            },
            "x.txt",
            {"status": "error", "partial": True, "failure_class": "operation_failed",
             "reason": "read_failed"},
            ("client_id",),
        ),
    ],
    ids=[
        "routed_read_multi_entry_preserves_full_success_data_omits_diagnostics",
        "routed_read_multi_entry_preserves_denied_failure_class_omits_diagnostics",
        "routed_read_multi_entry_preserves_error_data_failure_class_omits_diagnostics",
    ],
)
def test_routed_read_multi_entry_preserves_full_success_data_omits_diagnostics(
    routed_kwargs, path, expected, absent,
) -> None:
    routed = RoutedReadResult(**routed_kwargs)

    body = routed_read_multi_entry_to_http(routed, path)

    assert body["path"] == path
    for key, value in expected.items():
        assert body[key] == value, key
        assert type(body[key]) is type(value), key
    for key in absent:
        assert key not in body
