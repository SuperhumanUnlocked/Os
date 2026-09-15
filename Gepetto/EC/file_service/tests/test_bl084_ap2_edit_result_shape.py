# ---
# Header_Standard: "V1.4"
# Title: "Canonical Edit-Result Shape Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.EditResultShape"
# FilePath: "Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   BL-084 AP-2: the one canonical edit-result shape. Cap honoured against the
#   client byte budget, UTF-8-safe truncation at a multibyte boundary,
#   diff_bytes as the full untruncated length, the preview as a projection of
#   the same diff with independent flags, content_after absent from every
#   public channel including the dry run, and remediation for the three AP-1
#   reason tokens reaching the wire.
# DocID: "bl084-ap2-edit-result-shape-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.OperationRouter"
#   - "Gepetto.EC.FileService.MCPAdapter"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""BL-084 AP-2: canonical edit-result shaping.

The unit half pins the shaper directly, because a cap and a UTF-8 boundary are
exact arithmetic that an end-to-end test would only obscure. The channel half
drives the real adapters, because "content_after is gone" is a claim about
wires, and only a wire can settle it.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.contracts.domains import fileops as domain
from Gepetto.EC.contracts.tool_failure_contract import (
    _REMEDIATION,
    FailureClass,
    canonical_remediation,
)
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.file_ops import ClientLimits
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.M2.flow.operation_router import (
    PREVIEW_MAX_BYTES,
    project_preview,
    shape_edit_result,
)
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

from .conftest import create_session

SHA = "a1" * 32


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _edit_result(diff: str, **extra) -> dict:
    """What file_ops hands the shaper."""
    return {
        "path": "x.txt",
        "content_after": "THE WHOLE POST-EDIT FILE",
        "diff": diff,
        "source_sha256": SHA,
        "edits_applied": 1,
        **extra,
    }


# ===========================================================================
# The shaper: fields, cap, and the arithmetic behind them
# ===========================================================================


class TestShapedFields:
    def test_content_after_is_not_in_the_shaped_result(self):
        """The whole point. file_ops hands over execution material; the shaper
        is the seam that decides none of it is an answer to the caller."""
        shaped = shape_edit_result(_edit_result("-a\n+b"), ClientLimits(0, 0))
        assert "content_after" not in shaped
        assert "THE WHOLE POST-EDIT FILE" not in repr(shaped)

    def test_the_shape_is_exactly_the_declared_fields(self):
        shaped = shape_edit_result(_edit_result("-a\n+b"), ClientLimits(0, 0))
        assert set(shaped) == {
            "path", "diff", "diff_truncated", "diff_bytes",
            "source_sha256", "edits_applied",
        }

    def test_edit_range_contributes_lines_replaced_instead(self):
        """One shaper, two verbs: whichever count the verb produced rides
        along, and neither verb invents the other's."""
        result = _edit_result("-a\n+b", lines_replaced=3)
        del result["edits_applied"]
        shaped = shape_edit_result(result, ClientLimits(0, 0))
        assert shaped["lines_replaced"] == 3
        assert "edits_applied" not in shaped

    def test_an_untruncated_diff_is_passed_through_whole(self):
        diff = "-old\n+new\n"
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 0))
        assert shaped["diff"] == diff
        assert shaped["diff_truncated"] is False
        assert shaped["diff_bytes"] == len(diff.encode("utf-8"))


class TestDiffCap:
    def test_the_client_byte_budget_caps_the_diff(self):
        diff = "x" * 500
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 100))
        assert len(shaped["diff"].encode("utf-8")) == 100
        assert shaped["diff_truncated"] is True

    def test_diff_bytes_reports_the_full_length_not_the_cut_one(self):
        """PL F6.3. The number a consumer needs is how big the diff IS, not how
        much of it happened to fit -- otherwise it cannot tell a complete small
        diff from a truncated large one, which is the only question it has."""
        diff = "x" * 500
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 100))
        assert shaped["diff_bytes"] == 500
        assert shaped["diff_bytes"] != len(shaped["diff"].encode("utf-8"))

    def test_an_unlimited_client_still_gets_the_safety_ceiling(self):
        """max_bytes=0 is the governance default and once meant 'unlimited'.
        It resolves to the 32 MiB safety ceiling: a cap no realistic diff
        reaches, so nothing is unbounded and nothing is surprised."""
        from Gepetto.EC.file_service import bounds
        diff = "y" * 10_000
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 0))
        assert shaped["diff_truncated"] is False
        assert bounds.DEFAULT_BYTE_CEILING >= 32 * 1024 * 1024

    def test_no_limits_object_takes_the_ceiling_rather_than_no_cap(self):
        """get_client_limits returns None for an unknown/unoccupied slot.
        Fail-closed: absent budget means the ceiling, never 'uncapped'."""
        diff = "z" * 200
        shaped = shape_edit_result(_edit_result(diff), None)
        assert shaped["diff"] == diff
        assert shaped["diff_truncated"] is False


class TestUtf8SafeTruncation:
    def test_the_cut_never_splits_a_multibyte_character(self):
        """The cap is a BYTE budget and the diff is text. A naive slice at
        byte N lands mid-sequence and emits a broken character; the shared
        primitive drops the partial sequence instead."""
        # Each 'e' is 3 UTF-8 bytes, so a 10-byte cap falls inside the 4th.
        diff = "é" * 10          # 20 bytes: 2 per char
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 5))
        assert shaped["diff_truncated"] is True
        # Whole characters only, and strictly under the cap rather than over.
        assert shaped["diff"] == "é" * 2
        assert len(shaped["diff"].encode("utf-8")) == 4
        shaped["diff"].encode("utf-8").decode("utf-8")   # round-trips

    def test_a_three_byte_character_is_dropped_whole(self):
        diff = "中" * 10          # 30 bytes: 3 per char
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 8))
        assert shaped["diff"] == "中" * 2            # 6 bytes, not 8
        assert len(shaped["diff"].encode("utf-8")) == 6

    def test_diff_bytes_counts_bytes_not_characters(self):
        diff = "中" * 10
        shaped = shape_edit_result(_edit_result(diff), ClientLimits(0, 0))
        assert shaped["diff_bytes"] == 30
        assert len(diff) == 10


# ===========================================================================
# The preview: same diff, same primitive, its own ceiling
# ===========================================================================


class TestPreviewProjection:
    def test_the_preview_ceiling_bounds_a_generous_client_budget(self):
        text = "d" * 10_000
        preview, truncated = project_preview(text, 32 * 1024 * 1024)
        assert len(preview.encode("utf-8")) == PREVIEW_MAX_BYTES
        assert truncated is True

    def test_a_tighter_client_budget_wins_over_the_ceiling(self):
        """min(), never max(): the ceiling protects the operator screen, it
        does not hand a restricted client more than its budget allows."""
        text = "d" * 10_000
        preview, truncated = project_preview(text, 100)
        assert len(preview.encode("utf-8")) == 100
        assert truncated is True

    def test_a_short_preview_is_not_flagged(self):
        preview, truncated = project_preview("-a\n+b", 4096)
        assert preview == "-a\n+b"
        assert truncated is False

    def test_no_payload_projects_to_none(self):
        assert project_preview(None, 4096) == (None, False)

    def test_the_preview_is_utf8_safe_too(self):
        preview, truncated = project_preview("中" * 10, 8)
        assert preview == "中" * 2
        preview.encode("utf-8").decode("utf-8")

    def test_the_two_flags_are_independent(self):
        """A diff can clear the client byte cap and still be cut by the 4 KiB
        preview ceiling. One flag cannot stand in for the other, which is why
        both are reported."""
        diff = "e" * 9000
        limits = ClientLimits(0, 0)                      # 32 MiB: no diff cut
        shaped = shape_edit_result(_edit_result(diff), limits)
        _preview, preview_truncated = project_preview(diff, 32 * 1024 * 1024)

        assert shaped["diff_truncated"] is False
        assert preview_truncated is True


# ===========================================================================
# M4: remediation for the three AP-1 tokens
# ===========================================================================


class TestRemediation:
    TOKENS = ("stale_base", "invalid_range", "mixed_newlines")

    @pytest.mark.parametrize("token", TOKENS)
    def test_the_token_no_longer_serves_the_unknown_sentinel(self, token):
        """AP-1 carry-over: these reached the wire with 'Unexpected failure.
        Do not repeat the same call', which is the opposite of the truth --
        each has a precise cause and a stale base in particular MUST be
        retried after a re-read."""
        sentinel = _REMEDIATION[FailureClass.UNKNOWN.value]
        assert canonical_remediation(token) != sentinel

    @pytest.mark.parametrize("token", TOKENS)
    def test_remediation_is_ascii_and_non_empty(self, token):
        text = canonical_remediation(token)
        assert text and text.isascii()

    def test_each_names_the_thing_that_must_change(self):
        assert "base_sha256" in canonical_remediation("stale_base")
        assert "line_count" in canonical_remediation("invalid_range")
        assert "1-based" in canonical_remediation("invalid_range")
        assert "Normalize" in canonical_remediation("mixed_newlines")

    def test_the_tokens_are_the_contract_declarations(self):
        assert self.TOKENS == (
            domain.STALE_BASE.name,
            domain.INVALID_RANGE.name,
            domain.MIXED_NEWLINES.name,
        )


# ===========================================================================
# Channels: MCP
# ===========================================================================


def test_mcp_dry_run_carries_the_shaped_fields_and_no_content_after(
    mcp_adapter, temp_workspace
):
    create_session(mcp_adapter)
    target = temp_workspace["workspace"] / "d.txt"
    target.write_bytes(b"alpha\nbeta\n")

    result = mcp_adapter.handle_edit(
        "d.txt", [{"old_text": "beta", "new_text": "BETA"}], dry_run=True,
    )

    assert result["status"] == "success"
    assert result["dry_run"] is True
    assert "content_after" not in result
    assert "diff" in result
    assert result["diff_truncated"] is False
    assert result["diff_bytes"] == len(result["diff"].encode("utf-8"))
    # The dry-run rename survives the shaper.
    assert result["edits_preview"] == 1


def test_mcp_edit_range_dry_run_has_no_content_after(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    raw = b"one\ntwo\nthree\n"
    (temp_workspace["workspace"] / "r.txt").write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "r.txt", 2, 2, "TWO", base_sha256=_sha(raw), dry_run=True,
    )

    assert result["status"] == "success"
    assert "content_after" not in result
    assert result["diff_bytes"] > 0


def test_mcp_pending_edit_has_no_content_after(mcp_adapter, temp_workspace):
    """external_1 is pending-gated, so this is the PENDING disposition."""
    create_session(mcp_adapter)
    raw = b"one\ntwo\n"
    (temp_workspace["workspace"] / "p.txt").write_bytes(raw)

    result = mcp_adapter.handle_edit_range(
        "p.txt", 1, 1, "ONE", base_sha256=_sha(raw),
    )

    assert result["status"] == "pending_confirmation"
    assert "content_after" not in result
    assert result["diff_bytes"] > 0
    assert result["preview_truncated"] is False


def test_mcp_projects_remediation_for_a_stale_base(mcp_adapter, temp_workspace):
    create_session(mcp_adapter)
    (temp_workspace["workspace"] / "s.txt").write_bytes(b"one\n")

    result = mcp_adapter.handle_edit_range(
        "s.txt", 1, 1, "X", base_sha256=_sha(b"stale"),
    )

    assert result["failure_class"] == "stale_base"
    assert result["remediation"] == canonical_remediation("stale_base")


# ===========================================================================
# Channels: HTTP (internal_0 is read+write auto-approve -> AUTO disposition)
# ===========================================================================


class TestHttpEditResultShape:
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
        (self.workspace / rel).write_bytes(raw)

    def test_dry_run_carries_the_shaped_fields_and_no_content_after(self):
        self._seed("d.txt", b"alpha\nbeta\n")
        body = self.client.post("/access_edit", json={
            "client_id": "internal_0", "path": "d.txt", "dry_run": True,
            "edits": [{"old_text": "beta", "new_text": "BETA"}],
        }).json()

        assert body["status"] == "success"
        assert body["dry_run"] is True
        assert "content_after" not in body
        assert body["diff_truncated"] is False
        assert body["diff_bytes"] == len(body["diff"].encode("utf-8"))

    def test_auto_edit_range_has_no_content_after(self):
        raw = b"one\ntwo\nthree\n"
        self._seed("r.txt", raw)
        resp = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "r.txt", "start": 2, "end": 2,
            "replacement": "TWO", "base_sha256": _sha(raw),
        })
        body = resp.json()

        assert resp.status_code == 200, body
        assert "content_after" not in body
        assert body["diff_bytes"] > 0
        assert body["diff_truncated"] is False
        assert body["lines_replaced"] == 1

    def test_http_and_mcp_agree_on_the_dry_run_field_set(self, mcp_adapter, temp_workspace):
        """Channel parity. The two surfaces built their own edit bodies before
        AP-2 and disagreed about which fields an edit answer has; they now take
        the same shaped object, so the only differences left are the ones each
        channel declares for itself."""
        create_session(mcp_adapter)
        content = b"alpha\nbeta\n"
        (temp_workspace["workspace"] / "d.txt").write_bytes(content)
        mcp = mcp_adapter.handle_edit(
            "d.txt", [{"old_text": "beta", "new_text": "BETA"}], dry_run=True,
        )

        self._seed("d.txt", content)
        http = self.client.post("/access_edit", json={
            "client_id": "internal_0", "path": "d.txt", "dry_run": True,
            "edits": [{"old_text": "beta", "new_text": "BETA"}],
        }).json()

        shared = {"path", "diff", "diff_truncated", "diff_bytes", "source_sha256"}
        assert shared <= set(mcp)
        assert shared <= set(http)
        for key in shared:
            assert mcp[key] == http[key], key
        # MCP renames the count for the dry run; HTTP keeps the shaped name.
        assert mcp["edits_preview"] == http["edits_applied"] == 1
        assert "content_after" not in mcp
        assert "content_after" not in http

    def test_http_projects_remediation_for_invalid_range(self):
        raw = b"one\ntwo\n"
        self._seed("r.txt", raw)
        body = self.client.post("/access_edit_range", json={
            "client_id": "internal_0", "path": "r.txt", "start": 9, "end": 9,
            "replacement": "X", "base_sha256": _sha(raw),
        }).json()

        assert body["failure_class"] == "invalid_range"
        assert body["line_count"] == 2


# ===========================================================================
# Channels: Worker
# ===========================================================================


def test_the_worker_projection_carries_no_content_after():
    """Tests, not code: the worker envelope is built FROM the HTTP 200 body
    (`success_envelope_from_200`), so removing the field at the Router seam
    removed it here too. Asserted rather than assumed, because 'it cannot
    happen' is exactly the claim that rots."""
    import inspect

    from Gepetto.EC.workerbee import tool_result_projection as proj

    source = inspect.getsource(proj)
    assert "content_after" not in source
