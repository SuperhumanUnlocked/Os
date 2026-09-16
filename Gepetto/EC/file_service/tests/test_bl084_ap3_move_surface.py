# ---
# Header_Standard: "V1.4"
# Title: "Governed Move - Operator Surface Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.GovernedMoveSurface"
# FilePath: "Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   BL-084 AP-3 WO-3-B: what the operator is shown before approving. The
#   /ops/pending list and detail bodies carry both Move endpoints and the
#   replace intent, the staged preview says whether it was cut, and a
#   write/append row is byte-for-byte what it was.
# DocID: "bl084-ap3-move-surface-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpEndpointsOpsPending"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""BL-084 AP-3 (WO-3-B): the pre-approval operator surface for a Move.

Driven through the real app via `create_app`, because the claim being tested
is about a JSON body an operator screen consumes, and a DTO constructed in
isolation cannot show that the endpoint actually fills it.

There is no `/access_move` route yet -- channel exposure is WO-3-C -- so the
pending row is staged through the ConfirmationHub, which is the same object
the Router calls.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.file_ops import MoveFingerprint
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)

OPS_CLIENT = "internal_0"
REQUESTER = "internal_1"


def _fingerprint(path) -> tuple[str, str, int, int]:
    """The endpoint fingerprint as plain scalars, via the one producer."""
    observed = MoveFingerprint.of(path)
    return (observed.dev, observed.ino, observed.size, observed.mtime_ns)


@pytest.fixture
def surface(tmp_path):
    """App + client + a staged Move and a staged write, side by side.

    Both rows exist in every test so "the Move row gained fields" and "the
    write row did not change" are answered from ONE list body rather than
    from two runs that could differ for other reasons.
    """
    config_dir = tmp_path / "config_ops"
    config_dir.mkdir()
    (tmp_path / "data").mkdir(exist_ok=True)
    apply_access_migrations(tmp_path / "data" / "access.db")

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=tmp_path,
        activate=[
            SlotActivation(
                slot=OPS_CLIENT, read_auto_approve=True, write_auto_approve=True,
            ),
            SlotActivation(
                slot=REQUESTER,
                display_name="Local",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
        filename="governance_move_surface.db",
    )
    seed_ip_bindings(governance_db, {
        OPS_CLIENT: ["127.0.0.1"], REQUESTER: ["127.0.0.1"],
    })

    app = create_app(config_dir, mk_db_path=governance_db)
    client = TestClient(app, client=TESTCLIENT_ADDR)
    hub = app.state.access_service.confirmation_hub

    (tmp_path / "notes.md").write_text("# Draft\n")
    (tmp_path / "final.md").write_text("the file being replaced\n")

    # Fingerprints taken from the real files, exactly as the gate takes them.
    # Fabricated values would make every approval below refuse as drift and
    # the tests would be asserting the drift path by accident.
    move_id = hub.create_move_request(
        REQUESTER,
        source_path="notes.md",
        destination_path="final.md",
        overwrite=True,
        destination_was_present=True,
        source_fingerprint=_fingerprint(tmp_path / "notes.md"),
        destination_fingerprint=_fingerprint(tmp_path / "final.md"),
        client_root_at_request=str(tmp_path),
    )
    write_response = client.post(
        "/access_write",
        headers={"X-Access-Client-Id": REQUESTER},
        json={"path": "draft.md", "content": "Test content"},
    )
    assert write_response.status_code == 202
    return {
        "client": client,
        "hub": hub,
        "move_id": move_id,
        "write_id": write_response.json()["request_id"],
        "root": tmp_path,
    }


def _rows(surface) -> dict:
    response = surface["client"].get(
        "/ops/pending", headers={"X-Access-Client-Id": OPS_CLIENT}
    )
    assert response.status_code == 200
    return {
        row["request_id"]: row
        for row in response.json()["pending_requests"]
    }


def _detail(surface, request_id: str) -> dict:
    response = surface["client"].get(
        f"/ops/pending/{request_id}", headers={"X-Access-Client-Id": OPS_CLIENT}
    )
    assert response.status_code == 200
    return response.json()["request"]


class TestPendingListBody:
    def test_the_move_row_shows_both_endpoints(self, surface):
        row = _rows(surface)[surface["move_id"]]
        assert row["action"] == "move"
        assert row["path"] == "notes.md"
        assert row["destination_path"] == "final.md"

    def test_the_move_row_shows_the_replace_intent(self, surface):
        """The one irreversible thing a Move can do. An operator approving
        without seeing it is approving a different operation."""
        row = _rows(surface)[surface["move_id"]]
        assert row["overwrite"] is True
        assert row["destination_was_present"] is True

    def test_a_write_row_is_unchanged_apart_from_nulls(self, surface):
        """The new keys are present on every row -- one shape to read -- but a
        write says "no second endpoint" by leaving them null, and every field
        it had before still says what it said."""
        row = _rows(surface)[surface["write_id"]]
        assert row["action"] == "write"
        assert row["path"] == "draft.md"
        assert row["preview"] == "Test content"
        assert row["destination_path"] is None
        assert row["overwrite"] is None
        assert row["destination_was_present"] is None

    def test_a_staged_write_reports_whether_its_preview_was_cut(self, surface):
        row = _rows(surface)[surface["write_id"]]
        assert row["preview_truncated"] is False

    def test_both_rows_carry_the_same_key_set(self, surface):
        """A consumer reads ONE shape and asks whether destination_path is
        set, rather than whether a key exists."""
        rows = _rows(surface)
        assert set(rows[surface["move_id"]]) == set(rows[surface["write_id"]])


class TestPendingDetailBody:
    def test_the_move_detail_shows_both_endpoints_and_the_replace_intent(
        self, surface
    ):
        detail = _detail(surface, surface["move_id"])
        assert detail["path"] == "notes.md"
        assert detail["destination_path"] == "final.md"
        assert detail["overwrite"] is True
        assert detail["destination_was_present"] is True

    def test_a_move_detail_carries_no_hashes(self, surface):
        """A Move moves bytes it never reads. Both hash fields are present on
        the wire and null -- the forensic slots exist, the operation simply
        has nothing to put in them."""
        detail = _detail(surface, surface["move_id"])
        assert detail["payload_hash"] is None
        assert detail["target_pre_hash"] is None
        assert detail["payload_bytes"] == 0

    def test_the_detail_now_carries_the_preview_and_its_truncation_flag(
        self, surface
    ):
        """The reversal of the old "preview is List-only" split: this is the
        body an operator decides from."""
        detail = _detail(surface, surface["write_id"])
        assert detail["preview"] == "Test content"
        assert detail["preview_truncated"] is False

    def test_the_detail_still_carries_the_forensic_fields(self, surface):
        detail = _detail(surface, surface["write_id"])
        assert detail["payload_hash"]
        assert detail["payload_bytes"] == len("Test content")

    def test_an_unknown_request_is_still_a_404(self, surface):
        response = surface["client"].get(
            "/ops/pending/req_nope", headers={"X-Access-Client-Id": OPS_CLIENT}
        )
        assert response.status_code == 404


class TestApprovalThroughTheOpsSurface:
    def test_approving_a_move_executes_it(self, surface):
        root = surface["root"]
        response = surface["client"].post(
            f"/ops/pending/{surface['move_id']}/approve",
            headers={"X-Access-Client-Id": OPS_CLIENT},
        )
        assert response.status_code == 200, response.json()
        assert response.json()["outcome"] == "executed"
        assert (root / "final.md").read_text() == "# Draft\n"
        assert not (root / "notes.md").exists()

    def test_approving_a_drifted_move_refuses_typed_and_moves_nothing(self, surface):
        """Approval can land long after authorization. What the operator was
        shown has to still be what is on disk."""
        root = surface["root"]
        (root / "notes.md").write_text("# Draft, edited since\n")
        response = surface["client"].post(
            f"/ops/pending/{surface['move_id']}/approve",
            headers={"X-Access-Client-Id": OPS_CLIENT},
        )
        body = response.json()
        assert body["outcome"] == "failed"
        assert body["reason"] == "source_changed"
        assert (root / "notes.md").exists()
        assert (root / "final.md").read_text() == "the file being replaced\n"

    def test_rejecting_a_move_leaves_both_endpoints_alone(self, surface):
        root = surface["root"]
        response = surface["client"].post(
            f"/ops/pending/{surface['move_id']}/reject",
            headers={"X-Access-Client-Id": OPS_CLIENT},
            json={"reason": "not this one"},
        )
        assert response.json()["outcome"] == "rejected"
        assert (root / "notes.md").exists()
        assert (root / "final.md").read_text() == "the file being replaced\n"
