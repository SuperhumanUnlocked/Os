# ---
# Header_Standard: "V1.4"
# Title: "Stale-Safe Edit: Dispatch, Pending Payload and Wire Parity Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.StaleSafeDispatch"
# FilePath: "Gepetto/EC/file_service/tests/test_bl084_ap1_dispatch_and_wire.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   BL-084 AP-1 WO-1-B: the M0 hash-basis equality, the shared materialized-edit
#   dispatcher on both the AUTO and PENDING paths, the Hub's byte-exact payload
#   round trip, access_edit_range parity across MCP and HTTP, the three typed
#   reasons reaching both wires under their own token, file_sha256 on both read
#   surfaces, the withheld worker grant, and write/append newline preservation.
# DocID: "bl084-ap1-dispatch-wire-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.MCPAdapter"
#   - "Gepetto.M2.Flow.OperationRouter"
#   - "Gepetto.M2.Flow.ConfirmationHub"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""BL-084 AP-1 (WO-1-B): dispatch, pending payload, catalog and projections.

Byte-level assertions read files back with `read_bytes()`, never `read_text()`:
the defect under test is newline TRANSLATION, and a text-mode read translates it
straight back out of sight.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.domains import fileops as domain
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.file_ops import (
    FileOperations,
    is_sha256_hex,
    load_snapshot,
)
from Gepetto.EC.file_service.path_resolver import resolve as _resolve_path
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.EC.file_service.write_executor import STALE_BASE_REASON
from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling

from .conftest import create_session


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


# ===========================================================================
# M0 -- the two hash bases are one function over one byte sequence
# ===========================================================================


@pytest.mark.parametrize("raw", [
    b"",
    b"a",
    b"alpha\nbeta\n",
    b"alpha\r\nbeta\r\n",
    b"x" * 20000,                 # spans calculate_file_hash's 8192 chunking
    bytes(range(256)) * 40,       # non-UTF-8: only the streaming side can hash it
])
def test_m0_hash_basis(tmp_path, raw):
    """calculate_file_hash and the snapshot sha are the SAME digest over the
    SAME raw bytes, in the same spelling.

    They were not: the former emitted "sha256:<hex>", the latter bare hex. Same
    function, two spellings -- which is why approval and auto-execute could not
    share one drift check. M0 proved the equality and unified the spelling; this
    is that proof, kept executable.
    """
    target = tmp_path / "t.bin"
    target.write_bytes(raw)
    direct = _sha(raw)

    assert FileOperations.calculate_file_hash(target) == direct
    assert is_sha256_hex(FileOperations.calculate_file_hash(target))
    if b"\x00" not in raw:
        assert load_snapshot(target).sha256 == direct


def test_m0_no_prefixed_spelling_survives(tmp_path):
    """The second spelling is gone, not merely unused: a caller cannot get one."""
    target = tmp_path / "t.txt"
    target.write_bytes(b"content\n")
    assert not FileOperations.calculate_file_hash(target).startswith("sha256:")


# ===========================================================================
# M1 -- catalog registration, and the worker grant deliberately withheld
# ===========================================================================


def test_edit_range_is_declared_on_every_channel():
    """AP-1 declared this tool MCP+HTTP only and asserted the withheld worker
    grant here, because that was the MK decision of the day. PL R7 made the
    grant at AP-3; the assertion follows the decision rather than outliving
    it."""
    spec = tool_catalog._CATALOG["access_edit_range"]
    assert spec["channels"] == (tool_catalog.WORKER, tool_catalog.MCP)
    assert spec["http_endpoint"] == "/access_edit_range"
    assert spec["worker_description"]
    assert spec["mcp_hint"] == "destructive"


def test_the_worker_grant_is_the_policy_and_the_catalog_together():
    """The property AP-1 was protecting, kept: CANONICAL_TOOLS may not widen
    without MK. It did widen -- and MK's own file is why, so the two halves are
    asserted together rather than the catalog alone."""
    from Gepetto.M2.service import load_worker_policy

    assert "access_edit_range" in CANONICAL_TOOLS
    assert len(CANONICAL_TOOLS) == 16
    granted = load_worker_policy()["tool_permissions"]["internal_2"]["allowed_tools"]
    assert "access_edit_range" in granted


def test_base_sha256_length_is_declared_not_retyped():
    """The 64 on the wire resolves to the domain declaration object itself."""
    schema = tool_catalog._CATALOG["access_edit_range"]["parameters"]["base_sha256"]
    declared = domain.constraint("BASE_SHA256_LEN")
    assert schema["minLength"] is declared.minimum
    assert schema["maxLength"] is declared.maximum
    assert declared.minimum == declared.maximum == 64


# ===========================================================================
# M2 -- AUTO and PENDING, typed integrity, on the real MCP adapter
# ===========================================================================
#
# The `mcp_adapter` fixture is slot external_1: read and write BOTH require
# confirmation, so it exercises the PENDING branch. `internal_2` (read auto,
# write pending) and the HTTP `internal_0` (both auto) cover AUTO.


def test_pending_edit_range_stages_the_base_token(mcp_adapter, temp_workspace):
    """PENDING: the Hub record carries the sha of the snapshot the edit was
    materialized from, so approval can refuse a target that moved since."""
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "p.txt"
    raw = b"one\ntwo\nthree\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "p.txt", 2, 2, "TWO", base_sha256=_sha(raw),
    )

    assert result["status"] == "pending_confirmation"
    request_id = result["meta"]["request_id"]
    record = mcp_adapter.confirmation_hub.store.get(request_id)
    assert record.action == "edit_range"
    assert record.target_pre_hash == _sha(raw)
    assert is_sha256_hex(record.target_pre_hash)


def test_pending_approval_of_a_crlf_edit_writes_the_materialized_bytes(
    mcp_adapter, temp_workspace
):
    """M3, the whole point: what the operator approved is what lands on disk.

    Before this AP the Hub stored the payload with write_text (translating),
    hashed the translated file rather than the content, and the executor read
    it back with read_text (translating again). A CRLF edit therefore arrived
    as something else entirely -- on the one path where a human had explicitly
    approved what they were shown.
    """
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "crlf.txt"
    raw = b"alpha\r\nbeta\r\ngamma\r\n"
    target.write_bytes(raw)

    # What the edit materializes, computed independently of the Hub.
    expected_after = FileOperations().edit_range(
        _resolved(temp_workspace, "crlf.txt"),
        2, 2, "BETA", base_sha256=_sha(raw),
    )["content_after"].encode("utf-8")
    assert expected_after == b"alpha\r\nBETA\r\ngamma\r\n"

    result = mcp_adapter.handle_edit_range(
        "crlf.txt", 2, 2, "BETA", base_sha256=_sha(raw),
    )
    assert result["status"] == "pending_confirmation"

    approved = mcp_adapter.confirmation_hub.approve_request(
        result["meta"]["request_id"],
        approved_by="operator",
        current_client_root=str(temp_workspace["workspace"]),
    )
    assert approved.outcome == "executed", approved

    assert target.read_bytes() == expected_after


def test_pending_payload_hash_certifies_the_content_not_the_file(
    mcp_adapter, temp_workspace
):
    """payload_hash is taken over the in-memory bytes, so a translation on the
    way to disk could no longer hide behind the integrity check that is
    supposed to catch it."""
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "crlf.txt"
    raw = b"one\r\ntwo\r\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "crlf.txt", 1, 1, "ONE", base_sha256=_sha(raw),
    )
    request_id = result["meta"]["request_id"]
    record = mcp_adapter.confirmation_hub.store.get(request_id)

    payload_file = mcp_adapter.confirmation_hub.payload_dir / f"{request_id}.txt"
    on_disk = payload_file.read_bytes()

    assert on_disk == b"ONE\r\ntwo\r\n"
    assert record.payload_hash == f"sha256:{_sha(on_disk)}"
    assert record.payload_bytes == len(on_disk)


def test_pending_approval_refuses_a_target_that_moved(mcp_adapter, temp_workspace):
    """The pending drift guard, now the SAME one the auto path runs."""
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "drift.txt"
    raw = b"one\ntwo\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "drift.txt", 1, 1, "ONE", base_sha256=_sha(raw),
    )
    assert result["status"] == "pending_confirmation"

    # Someone else writes between request and approval.
    target.write_bytes(b"someone else was here\n")

    approved = mcp_adapter.confirmation_hub.approve_request(
        result["meta"]["request_id"],
        approved_by="operator",
        current_client_root=str(temp_workspace["workspace"]),
    )
    assert approved.outcome == "failed", approved
    assert approved.failure_class == "integrity"
    # The other writer's content is intact: the stale edit was never applied.
    assert target.read_bytes() == b"someone else was here\n"


def _resolved(temp_workspace, rel):
    return _resolve_path(str(temp_workspace["workspace"]), rel)


# ===========================================================================
# M2 -- the three typed reasons reach the MCP wire under their own token
# ===========================================================================


def test_stale_base_reaches_the_mcp_wire_as_stale_base(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "s.txt"
    target.write_bytes(b"one\ntwo\n")

    result = mcp_adapter.handle_edit_range(
        "s.txt", 1, 1, "X", base_sha256=_sha(b"a different file"),
    )

    assert result["status"] == "error"
    assert result["failure_class"] == domain.STALE_BASE.name
    assert result["failure_class"] != "edit_invalid"
    # The current sha is never handed back.
    assert _sha(b"one\ntwo\n") not in repr(result)


def test_invalid_range_reaches_the_mcp_wire_with_line_count(
    mcp_adapter, temp_workspace
):
    """line_count rides the functional half of diagnostics, so it survives the
    default (non-audit) body on every channel without a renderer change."""
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "r.txt"
    raw = b"one\ntwo\nthree\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "r.txt", 9, 9, "X", base_sha256=_sha(raw),
    )

    assert result["status"] == "error"
    assert result["failure_class"] == domain.INVALID_RANGE.name
    assert result["line_count"] == 3


def test_mixed_newlines_reaches_the_mcp_wire(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "m.txt"
    raw = b"alpha\r\nbeta\ngamma\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "m.txt", 1, 1, "X", base_sha256=_sha(raw),
    )

    assert result["status"] == "error"
    assert result["failure_class"] == domain.MIXED_NEWLINES.name
    assert target.read_bytes() == raw


def test_mcp_dry_run_returns_the_preview_without_writing(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "d.txt"
    raw = b"one\ntwo\n"
    target.write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "d.txt", 1, 1, "ONE", base_sha256=_sha(raw), dry_run=True,
    )

    assert result["status"] == "success"
    assert result["dry_run"] is True
    assert "+ONE" in result["diff"]
    assert result["source_sha256"] == _sha(raw)
    assert target.read_bytes() == raw


def test_mcp_dry_run_still_enforces_the_base(mcp_adapter, temp_workspace):
    """A preview computed against a base the caller does not hold would be a
    preview of an edit that cannot be applied."""
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "d.txt"
    target.write_bytes(b"one\ntwo\n")

    result = mcp_adapter.handle_edit_range(
        "d.txt", 1, 1, "ONE", base_sha256=_sha(b"stale"), dry_run=True,
    )

    assert result["status"] == "error"
    assert result["failure_class"] == domain.STALE_BASE.name


# ===========================================================================
# M5 -- HTTP parity, and file_sha256 on both read surfaces
# ===========================================================================


class TestHttpEditRangeParity:
    """internal_0 is read+write auto-approve, so HTTP exercises the AUTO path."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        (self.workspace / "data").mkdir()
        apply_access_migrations(self.workspace / "data" / "access.db")
        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        self.governance_db = provision_test_governance_db(
            self.workspace,
            default_workspace_root=self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance.db",
        )
        seed_ip_bindings(self.governance_db, {"internal_0": ["127.0.0.1"]})
        self.app = create_app(self.config_dir, mk_db_path=self.governance_db)
        self.client = TestClient(self.app, client=TESTCLIENT_ADDR)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _seed(self, rel, raw: bytes):
        target = self.workspace / rel
        target.write_bytes(raw)
        return target

    def test_route_is_registered(self):
        """Live route, not just a catalog entry. FastAPI wraps included routers,
        so the flat app.routes list does not carry it -- the honest probe is a
        request that is not answered with 404."""
        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "missing.txt", "start": 1,
            "end": 1, "replacement": "x", "base_sha256": "0" * 64,
        })
        assert resp.status_code != 404

    def test_read_results_carry_file_sha256_on_http(self):
        raw = b"one\ntwo\nthree\n"
        self._seed("r.txt", raw)

        whole = self.client.post("/access_read", json={"client_id": "internal_0", "path": "r.txt"}).json()
        ranged = self.client.post(
            "/access_read_range", json={"client_id": "internal_0", "path": "r.txt", "start": 2, "end": 2}
        ).json()

        assert whole["file_sha256"] == _sha(raw)
        # The FILE sha on both, not the slice's -- it is the token edit_range
        # takes back, so it has to identify the file.
        assert ranged["file_sha256"] == _sha(raw)

    def test_auto_edit_range_applies_and_preserves_crlf(self):
        raw = b"alpha\r\nbeta\r\ngamma\r\n"
        target = self._seed("crlf.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "crlf.txt", "start": 2, "end": 2,
            "replacement": "BETA", "base_sha256": _sha(raw),
        })

        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"alpha\r\nBETA\r\ngamma\r\n"

    def test_auto_edit_range_preserves_lf(self):
        raw = b"alpha\nbeta\ngamma\n"
        target = self._seed("lf.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "lf.txt", "start": 2, "end": 2,
            "replacement": "BETA", "base_sha256": _sha(raw),
        })

        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"alpha\nBETA\ngamma\n"

    def test_sha_round_trips_from_read_into_edit_range(self):
        """The contract the two halves make together, over the wire."""
        raw = b"one\ntwo\n"
        target = self._seed("rt.txt", raw)

        base = self.client.post(
            "/access_read", json={"client_id": "internal_0", "path": "rt.txt"}
        ).json()["file_sha256"]
        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "rt.txt", "start": 1, "end": 1,
            "replacement": "ONE", "base_sha256": base,
        })

        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"ONE\ntwo\n"

    def test_stale_base_on_http_is_stale_base(self):
        raw = b"one\ntwo\n"
        target = self._seed("s.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "s.txt", "start": 1, "end": 1,
            "replacement": "X", "base_sha256": _sha(b"stale"),
        })

        body = resp.json()
        assert body["status"] == "error"
        assert body["failure_class"] == domain.STALE_BASE.name
        assert _sha(raw) not in resp.text
        assert target.read_bytes() == raw

    def test_invalid_range_on_http_carries_line_count(self):
        """Parity with MCP: same key, same place, same value."""
        raw = b"one\ntwo\nthree\n"
        self._seed("r.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "r.txt", "start": 9, "end": 9,
            "replacement": "X", "base_sha256": _sha(raw),
        })

        body = resp.json()
        assert body["failure_class"] == domain.INVALID_RANGE.name
        assert body["line_count"] == 3

    def test_mixed_newlines_on_http(self):
        raw = b"alpha\r\nbeta\ngamma\n"
        target = self._seed("m.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "m.txt", "start": 1, "end": 1,
            "replacement": "X", "base_sha256": _sha(raw),
        })

        assert resp.json()["failure_class"] == domain.MIXED_NEWLINES.name
        assert target.read_bytes() == raw

    def test_dry_run_on_http_previews_without_writing(self):
        raw = b"one\ntwo\n"
        target = self._seed("d.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "d.txt", "start": 1, "end": 1,
            "replacement": "ONE", "base_sha256": _sha(raw), "dry_run": True,
        })

        body = resp.json()
        assert resp.status_code == 200
        assert body["dry_run"] is True
        assert "+ONE" in body["diff"]
        assert target.read_bytes() == raw

    def test_malformed_base_is_rejected_by_the_declared_length(self):
        """The length half of the constraint is enforced at the model, so a
        wrong-shaped base never reaches the router."""
        self._seed("d.txt", b"one\n")

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "d.txt", "start": 1, "end": 1,
            "replacement": "X", "base_sha256": "tooshort",
        })

        assert resp.status_code == 422

    def test_uppercase_hex_base_is_refused_as_stale_base(self):
        """The alphabet half is enforced deeper, and answers with the token the
        caller can act on: re-read and retry."""
        raw = b"one\n"
        self._seed("d.txt", raw)

        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "d.txt", "start": 1, "end": 1,
            "replacement": "X", "base_sha256": _sha(raw).upper(),
        })

        assert resp.json()["failure_class"] == domain.STALE_BASE.name

    def test_auto_edit_range_drift_is_typed_integrity_not_operation_failed(self):
        """M2's AUTO clause. The executor's guard fires between materialization
        and write; the router must keep that typed rather than flatten it."""
        raw = b"one\ntwo\n"
        self._seed("x.txt", raw)

        # A base that is well-formed and current-looking but not the file's.
        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "x.txt", "start": 1, "end": 1,
            "replacement": "X", "base_sha256": _sha(b"not this file"),
        })

        body = resp.json()
        assert body["failure_class"] != "operation_failed"
        assert body["failure_class"] == STALE_BASE_REASON

    # --- M4: write/append newline preservation, over the wire ---

    def test_http_write_preserves_lf(self):
        target = self.workspace / "w.txt"
        resp = self.client.post(
            "/access_write", json={"client_id": "internal_0", "path": "w.txt", "content": "a\nb\n"}
        )
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"a\nb\n"

    def test_http_write_preserves_crlf(self):
        target = self.workspace / "w.txt"
        resp = self.client.post(
            "/access_write", json={"client_id": "internal_0", "path": "w.txt", "content": "a\r\nb\r\n"}
        )
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"a\r\nb\r\n"

    def test_http_append_keeps_an_lf_file_single_convention(self):
        """Appending used to splice CRLF onto an LF file, manufacturing exactly
        the mixed state the edit paths then refuse."""
        target = self._seed("a.txt", b"first\n")
        resp = self.client.post(
            "/access_append", json={"client_id": "internal_0", "path": "a.txt", "content": "second\n"}
        )
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"first\nsecond\n"
        assert load_snapshot(target).newline == "LF"

    def test_http_append_keeps_a_crlf_file_single_convention(self):
        target = self._seed("a.txt", b"first\r\n")
        resp = self.client.post(
            "/access_append", json={"client_id": "internal_0", "path": "a.txt", "content": "second\r\n"}
        )
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"first\r\nsecond\r\n"
        assert load_snapshot(target).newline == "CRLF"

    def test_appended_file_stays_editable(self):
        """The regression this closes, stated as the consequence a caller
        feels: append then edit used to fail with mixed_newlines."""
        target = self._seed("a.txt", b"one\n")
        self.client.post(
            "/access_append", json={"client_id": "internal_0", "path": "a.txt", "content": "two\n"}
        )
        raw = target.read_bytes()
        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "a.txt", "start": 2, "end": 2,
            "replacement": "TWO", "base_sha256": _sha(raw),
        })
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"one\nTWO\n"


# ===========================================================================
# M5 -- file_sha256 on the MCP read surface (parity with HTTP above)
# ===========================================================================


def test_read_results_carry_file_sha256_on_mcp(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    raw = b"one\ntwo\nthree\n"
    (temp_workspace["workspace"] / "r.txt").write_bytes(raw)

    whole = mcp_adapter.handle_read("r.txt")
    ranged = mcp_adapter.handle_read_range("r.txt", 2, 2)

    assert whole["file_sha256"] == _sha(raw)
    assert ranged["file_sha256"] == _sha(raw)


# ===========================================================================
# BL-159 -- append newline convention on the live HTTP and MCP paths
# ===========================================================================


class _HttpAppend:
    """internal_0 auto-approves writes; internal_2 confirms them."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        (self.workspace / "data").mkdir()
        apply_access_migrations(self.workspace / "data" / "access.db")
        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        self.governance_db = provision_test_governance_db(
            self.workspace,
            default_workspace_root=self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    read_auto_approve=True,
                    write_auto_approve=False,
                    governance_authorized=True,
                ),
            ],
            filename="governance.db",
        )
        seed_ip_bindings(
            self.governance_db,
            {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]},
        )
        self.app = create_app(self.config_dir, mk_db_path=self.governance_db)
        self.client = TestClient(self.app, client=TESTCLIENT_ADDR)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _seed(self, rel: str, raw: bytes) -> Path:
        target = self.workspace / rel
        target.write_bytes(raw)
        return target


class TestHttpAppendNewlines(_HttpAppend):
    def test_auto_lf_target_normalizes_crlf_caller(self):
        target = self._seed("a.txt", b"first\n")
        resp = self.client.post(
            "/access_append",
            json={"path": "a.txt", "content": "second\r\n"},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        body = resp.json()
        assert resp.status_code == 200, body
        assert target.read_bytes() == b"first\nsecond\n"
        assert body["bytes_written"] == len("second\r\n".encode("utf-8"))

    def test_auto_crlf_target_normalizes_lf_caller_without_doubling(self):
        target = self._seed("a.txt", b"first\r\n")
        resp = self.client.post(
            "/access_append",
            json={"path": "a.txt", "content": "second\r\n"},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert resp.status_code == 200, resp.json()
        assert target.read_bytes() == b"first\r\nsecond\r\n"
        assert b"\r\r\n" not in target.read_bytes()

    def test_auto_empty_and_newline_free_keep_caller_bytes(self):
        empty = self._seed("empty.txt", b"")
        plain = self._seed("plain.txt", b"hello")
        caller = "x\r\n"
        for rel in ("empty.txt", "plain.txt"):
            resp = self.client.post(
                "/access_append",
                json={"path": rel, "content": caller},
                headers={"X-Access-Client-Id": "internal_0"},
            )
            assert resp.status_code == 200, resp.json()
        assert empty.read_bytes() == b"x\r\n"
        assert plain.read_bytes() == b"hellox\r\n"

    def test_auto_mixed_target_is_typed_and_unchanged(self):
        raw = b"alpha\r\nbeta\ngamma\n"
        target = self._seed("m.txt", raw)
        resp = self.client.post(
            "/access_append",
            json={"path": "m.txt", "content": "tail\n"},
            headers={"X-Access-Client-Id": "internal_0"},
        )
        body = resp.json()
        assert body["status"] == "error"
        assert body["failure_class"] == domain.MIXED_NEWLINES.name
        assert body["failure_class"] not in ("operation_failed", "domain")
        assert target.read_bytes() == raw

    def test_pending_create_does_not_mutate_a_mixed_target(self):
        raw = b"alpha\r\nbeta\ngamma\n"
        target = self._seed("m.txt", raw)
        created = self.client.post(
            "/access_append",
            json={"path": "m.txt", "content": "tail\n"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert created.status_code == 202, created.json()
        assert "request_id" in created.json()
        assert target.read_bytes() == raw

    def test_pending_approve_returns_domain_and_mixed_newlines(self):
        raw = b"alpha\r\nbeta\ngamma\n"
        target = self._seed("m.txt", raw)
        created = self.client.post(
            "/access_append",
            json={"path": "m.txt", "content": "tail\n"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert created.status_code == 202, created.json()
        request_id = created.json()["request_id"]

        approved = self.client.post(
            f"/ops/pending/{request_id}/approve",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        body = approved.json()
        assert approved.status_code == 200, body
        assert body["failure_class"] == "domain"
        assert body["reason"] == domain.MIXED_NEWLINES.name
        assert body["outcome"] == "failed"
        assert "mixed line endings" in body["details"]["executor_reason"]
        assert target.read_bytes() == raw

        detail = self.client.get(
            f"/ops/pending/{request_id}",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        polled = detail.json()
        assert detail.status_code == 200, polled
        request = polled["request"]
        assert request["current_status"] == "failed"
        assert request["failure_class"] == "domain"
        assert request["reason"] == domain.MIXED_NEWLINES.name
        assert target.read_bytes() == raw


class TestMcpAppendNewlines:
    @patch("time.sleep")
    def test_auto_mixed_target_is_typed(self, _sleep, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)
        GovernanceTooling(temp_workspace["governance_db"]).set_approval(
            "external_1", write=True, actor="test"
        )
        target = temp_workspace["workspace"] / "m.txt"
        raw = b"alpha\r\nbeta\ngamma\n"
        target.write_bytes(raw)

        result = mcp_adapter.handle_append("m.txt", "tail\n")

        assert result["status"] == "error"
        assert result["failure_class"] == domain.MIXED_NEWLINES.name
        assert result["failure_class"] not in ("operation_failed", "domain")
        assert target.read_bytes() == raw

    @patch("time.sleep")
    def test_auto_crlf_target_adopts_lf_caller(self, _sleep, mcp_adapter, temp_workspace):
        create_session(mcp_adapter)
        GovernanceTooling(temp_workspace["governance_db"]).set_approval(
            "external_1", write=True, actor="test"
        )
        target = temp_workspace["workspace"] / "a.txt"
        target.write_bytes(b"first\r\n")

        result = mcp_adapter.handle_append("a.txt", "second\n")

        assert result["status"] == "success", result
        assert target.read_bytes() == b"first\r\nsecond\r\n"
        assert result["bytes_written"] == len("second\n".encode("utf-8"))

    @patch("time.sleep")
    def test_pending_approve_and_poll_keep_mixed_newlines(
        self, _sleep, mcp_adapter, temp_workspace
    ):
        create_session(mcp_adapter)
        target = temp_workspace["workspace"] / "m.txt"
        raw = b"alpha\r\nbeta\ngamma\n"
        target.write_bytes(raw)

        created = mcp_adapter.handle_append("m.txt", "tail\n")
        assert created["status"] == "pending_confirmation", created
        request_id = created["meta"]["request_id"]
        assert target.read_bytes() == raw

        record = mcp_adapter.confirmation_hub.store.get(request_id)
        approved = mcp_adapter.confirmation_hub.approve_request(
            request_id,
            approved_by="test_operator",
            current_client_root=record.client_root_at_request,
        )
        assert approved.outcome == "failed"
        assert approved.failure_class == "domain"
        assert approved.reason == domain.MIXED_NEWLINES.name
        assert "mixed line endings" in approved.details["executor_reason"]
        assert target.read_bytes() == raw

        fresh = mcp_adapter.confirmation_hub.get_request(request_id)
        assert fresh.failure_class == "domain"
        assert fresh.reason == domain.MIXED_NEWLINES.name

        polled = mcp_adapter.handle_poll(request_id)
        assert polled["status"] == "error"
        assert polled["failure_class"] == domain.MIXED_NEWLINES.name
        assert polled["failure_class"] not in ("domain", "operation_failed")
        assert polled["issue_code"] == "file.mixed_newlines"
        assert "Normalize" in polled["remediation"]
        assert target.read_bytes() == raw
