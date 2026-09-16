# ---
# Header_Standard: "V1.4"
# Title: "Governed Move - Channel Exposure and Cross-Channel Parity Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.GovernedMoveChannels"
# FilePath: "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   BL-084 AP-3 WO-3-C: access_move served on MCP, HTTP and Worker under the
#   PL R7 grant; the registration seam honouring channel membership (the F1
#   defect); and MCP/HTTP wire bodies byte-compared for one success and two
#   typed refusals, so a Move means the same thing on every channel.
# DocID: "bl084-ap3-move-channels-tests-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Adapters.McpAdapter"
#   - "Gepetto.EC.FileService.Adapters.HttpEndpointsFileops"
#   - "Gepetto.EC.Contracts.ToolCatalog"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""BL-084 AP-3 (WO-3-C): the channels, and that they agree.

Parity here is asserted by COMPARING BODIES, not by checking that both channels
answered. Two adapters can each be individually correct and still disagree
about a field name, and a model that learns one channel's shape then meets the
other is exactly the caller this BL exists to serve.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fastmcp import FastMCP

from Gepetto.EC.contracts import tool_catalog
from Gepetto.EC.contracts.capability_manifest import MANIFEST
from Gepetto.EC.contracts.domains import fileops as domain
from Gepetto.EC.contracts.tool_failure_contract import canonical_remediation
from Gepetto.EC.file_service.adapters.http_adapter import create_app
from Gepetto.EC.file_service.adapters.mcp_adapter import _DISPATCH, register_tools
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.EC.workerbee.tool_schema import (
    CANONICAL_TOOLS,
    WRITE_TOOL_NAMES,
    format_openai_tools,
)
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

WINDOWS_ONLY = pytest.mark.skipif(
    os.name != "nt", reason="Move is implemented on the native Windows primitives"
)

BL084_VERBS = ("access_edit_range", "access_move")


# ============================================================================
# M1 -- declaration and the registration seam
# ============================================================================


class TestChannelDeclaration:
    @pytest.mark.parametrize("tool", BL084_VERBS)
    def test_the_tool_is_declared_on_every_channel(self, tool):
        spec = tool_catalog._CATALOG[tool]
        assert spec["channels"] == (tool_catalog.WORKER, tool_catalog.MCP)
        assert spec["http_endpoint"] == f"/{tool}"
        assert spec["worker_description"]

    def test_access_move_is_no_longer_staged_outside_the_catalog(self):
        """WO-3-A parked this entry in a side table because catalog membership
        WAS exposure. The seam honours `channels` now, so the staging table has
        no reason to exist and is gone -- an empty one would be a place for the
        next tool to be forgotten in.

        Sole guard for the staging table's absence: it asserts catalog
        membership alongside, so it proves the seam rather than only the
        removal."""
        assert "access_move" in tool_catalog.catalog_tool_names()
        assert not hasattr(tool_catalog, "_DECLARED_UNEXPOSED")

    @pytest.mark.parametrize("tool", BL084_VERBS)
    def test_the_manifest_reports_it_first_class_everywhere(self, tool):
        assert MANIFEST[tool].exposure_kind == {
            "mcp": "tool", "http": "tool", "worker": "tool",
        }

    def test_the_move_action_maps_to_one_tool(self):
        assert MANIFEST["access_move"].actions == ("move",)


class TestRegistrationSeamHonoursChannels:
    """The F1 defect, closed. `register_tools` walked the whole manifest, so a
    tool's `channels` tuple was a declaration nothing enforced."""

    class _Stub:
        def __getattr__(self, _name):
            return lambda *a, **k: {}

    def _registered(self) -> set[str]:
        return {
            t.name
            for t in register_tools(FastMCP("parity"), self._Stub())
        }

    def test_registration_matches_the_declared_mcp_channel(self):
        assert self._registered() == set(tool_catalog.mcp_tool_names())

    def test_a_channel_limited_entry_is_skipped_not_raised(self, monkeypatch):
        """The exact shape that used to raise: an entry with no MCP channel and
        no `_DISPATCH` handler. Before the filter it reached
        `_DISPATCH[name]` and came out as KeyError -- so declaring a tool for
        HTTP alone crashed the MCP server on startup.
        """
        spec = dict(tool_catalog._CATALOG["access_stat"])
        spec["channels"] = ()
        monkeypatch.setitem(tool_catalog._CATALOG, "http_only_probe", spec)
        assert "http_only_probe" not in _DISPATCH

        import Gepetto.EC.contracts.capability_manifest as manifest_module
        from Gepetto.EC.contracts.capability_manifest import build_manifest

        monkeypatch.setattr(manifest_module, "MANIFEST", build_manifest())
        import Gepetto.EC.file_service.adapters.mcp_adapter as adapter_module

        monkeypatch.setattr(adapter_module, "MANIFEST", manifest_module.MANIFEST)

        registered = self._registered()
        assert "http_only_probe" not in registered
        assert "access_move" in registered

    def test_every_registered_tool_still_has_a_handler(self):
        """The filter must not become a way to leave a served tool unwired."""
        for name in tool_catalog.mcp_tool_names():
            assert name in _DISPATCH, name


# ============================================================================
# M3 -- the Worker surface
# ============================================================================


class TestWorkerSurface:
    @pytest.mark.parametrize("tool", BL084_VERBS)
    def test_the_tool_reaches_the_worker_projection(self, tool):
        assert tool in CANONICAL_TOOLS
        assert CANONICAL_TOOLS[tool]["http_endpoint"] == f"/{tool}"

    @pytest.mark.parametrize("tool", BL084_VERBS)
    def test_mk_granted_it_in_its_own_file(self, tool):
        """The catalog cannot widen a governed surface on its own. Both halves
        are asserted together, because either alone is a half-grant: a catalog
        channel with no policy entry advertises a tool the worker may not call,
        and a policy entry with no channel grants a tool it cannot see."""
        from Gepetto.M2.service import load_worker_policy

        granted = load_worker_policy()["tool_permissions"]["internal_2"]["allowed_tools"]
        assert tool in granted

    @pytest.mark.parametrize("tool", BL084_VERBS)
    def test_it_counts_against_the_write_ops_budget(self, tool):
        """Both are `destructive`. A governed mutation the per-task write
        counter cannot see would be a budget with a hole in it."""
        assert tool in WRITE_TOOL_NAMES

    def test_the_worker_schema_advertises_the_move_parameters(self):
        emitted = {
            t["function"]["name"]: t["function"]["parameters"]
            for t in format_openai_tools()
        }["access_move"]
        assert set(emitted["properties"]) == {
            "source_path", "destination_path", "overwrite", "dry_run",
        }
        assert emitted["required"] == ["source_path", "destination_path"]

    def test_the_worker_schema_carries_no_single_path(self):
        """A two-endpoint operation must not advertise a field that invites a
        caller to name one target."""
        emitted = {
            t["function"]["name"]: t["function"]["parameters"]["properties"]
            for t in format_openai_tools()
        }
        assert "path" not in emitted["access_move"]

    def test_the_declared_defaults_reach_the_worker_wire(self):
        emitted = {
            t["function"]["name"]: t["function"]["parameters"]["properties"]
            for t in format_openai_tools()
        }["access_move"]
        assert emitted["overwrite"]["default"] is tool_catalog.param_default(
            "access_move", "overwrite"
        )
        assert emitted["dry_run"]["default"] is tool_catalog.param_default(
            "access_move", "dry_run"
        )

    def test_every_governed_reason_decodes_to_a_class_with_a_budget(self):
        """The coupling the grant creates, asserted where it actually bites.

        The tokens are not FailureClass members and the worker never sees one:
        `tool_decode` collapses the wire value to a class BEFORE the loop reads
        it, so a token with no mapping arrives as the `unknown` sentinel --
        n=1, stop. Ending a task on the first destination_exists, which a
        caller fixes by choosing another name, would make the tool unusable.

        `unsupported_platform` is the deliberate exception: no member fits a
        host that cannot perform the operation at all, and stopping after one
        occurrence is the right answer, so it is left to the sentinel.
        """
        from Gepetto.EC.workerbee.tool_decode import decode_tool_failure
        from Gepetto.M2.service import load_worker_policy

        policy = load_worker_policy()["loop_policy"]
        reason_map = policy["reason_map"]
        actions = policy["failure_class_actions"]
        deliberate_sentinel = {domain.UNSUPPORTED_PLATFORM.name}

        for reason in domain.FAILURE_REASONS:
            decoded = decode_tool_failure(
                422, {"status": "error", "failure_class": reason.name}, reason_map
            )
            if reason.name in deliberate_sentinel:
                assert decoded.failure_class == "unknown", reason.name
            else:
                assert decoded.failure_class != "unknown", reason.name
            assert decoded.failure_class in actions, reason.name
            assert decoded.remediation, reason.name

    def test_the_denied_branch_tokens_are_mapped_too(self):
        """reason_map reaches the denied branch, _FAILURE_CLASS_MAP the error
        branch. The gate refuses on the denied one, so it needs the first."""
        from Gepetto.EC.workerbee.tool_decode import decode_tool_failure
        from Gepetto.M2.service import load_worker_policy

        reason_map = load_worker_policy()["loop_policy"]["reason_map"]
        for token in (
            domain.DESTINATION_EXISTS.name,
            domain.SOURCE_IS_DESTINATION.name,
            domain.DESTINATION_PARENT_MISSING.name,
            domain.SYMLINK_ENDPOINT.name,
        ):
            decoded = decode_tool_failure(
                403, {"status": "denied", "reason": token}, reason_map
            )
            assert decoded.failure_class != "unknown", token
            assert decoded.remediation

    def test_a_prefixed_reason_still_decodes(self):
        """S1 emits some reasons as `<token>: <detail>`; the map is keyed on
        the prefix, so the detail must not defeat it."""
        from Gepetto.EC.workerbee.tool_decode import decode_tool_failure
        from Gepetto.M2.service import load_worker_policy

        reason_map = load_worker_policy()["loop_policy"]["reason_map"]
        detail = domain.SYMLINK_ENDPOINT.name + ": endpoint leaf is a junction"
        decoded = decode_tool_failure(
            403, {"status": "denied", "reason": detail}, reason_map
        )
        assert decoded.failure_class != "unknown"

    def test_every_granted_reason_also_has_its_own_remediation(self):
        """Two halves of one answer: the decode says how often the worker may
        try again, the contract says what to change. On MCP the token's OWN
        text is projected (see TestChannelParity); this pins that every token
        has one to project."""
        sentinel = canonical_remediation("unknown")
        for reason in domain.FAILURE_REASONS:
            assert canonical_remediation(reason.name) != sentinel, reason.name


# ============================================================================
# M2 / M5 -- MCP and HTTP answer with the same body
# ============================================================================


@WINDOWS_ONLY
class TestChannelParity:
    """internal_0 is read+write auto-approve, so both channels take the AUTO
    path and the comparison is of finished bodies rather than of two pendings."""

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

    def _http(self, **body) -> dict:
        response = self.client.post(
            "/access_move", json={"client_id": "internal_0", **body}
        )
        return response.json()

    def _mcp(self, **kwargs) -> dict:
        """The same operation through the MCP adapter, on the same service."""
        from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter

        adapter = MCPAdapter.__new__(MCPAdapter)
        adapter.client_id = "internal_0"
        adapter.access_service = self.app.state.access_service
        adapter.router = self.app.state.operation_router
        adapter._include_audit = False
        return adapter.handle_move(**kwargs)

    # Fields the MCP emission policy adds and HTTP deliberately does not. HTTP
    # is the worker's transport, and the worker composes its own remediation
    # from the decode -- emitting it twice would be two sources for one string.
    MCP_ONLY = {"remediation", "issue_code"}

    @classmethod
    def _comparable(cls, body: dict) -> dict:
        """Both bodies minus the per-channel envelope and the declared
        per-channel emission.

        HTTP and MCP legitimately differ in how they say "this succeeded" (a
        status code and a `status` key) and in what a failure carries (the
        emission policy). The comparison is of the RESULT -- the part a model
        reads the same way on both.
        """
        return {
            k: v for k, v in body.items()
            if k != "status" and k not in cls.MCP_ONLY
        }

    def test_the_route_is_live_not_just_declared(self):
        """FastAPI wraps included routers, so the flat route list is not proof.
        The honest probe is a request that is not answered with 404."""
        response = self.client.post(
            "/access_move",
            json={"client_id": "internal_0",
                  "source_path": "missing.txt", "destination_path": "b.txt"},
        )
        assert response.status_code != 404

    def test_success_bodies_are_identical(self):
        (self.workspace / "a.txt").write_text("payload")
        http = self._http(source_path="a.txt", destination_path="b.txt")

        (self.workspace / "c.txt").write_text("payload")
        mcp = self._mcp(source_path="c.txt", destination_path="d.txt")

        assert self._comparable(http) == {
            "source": "a.txt", "destination": "b.txt",
            "replaced": False, "case_only": False,
        }
        assert self._comparable(mcp) == {
            "source": "c.txt", "destination": "d.txt",
            "replaced": False, "case_only": False,
        }
        assert set(self._comparable(http)) == set(self._comparable(mcp))

    def test_the_success_body_carries_nothing_beyond_the_shaped_result(self):
        """surface_projection adds the envelope and nothing else: no resolved
        absolute paths, no executor internals, no fingerprints."""
        (self.workspace / "a.txt").write_text("payload")
        body = self._http(source_path="a.txt", destination_path="b.txt")
        assert set(body) == {
            "status", "source", "destination", "replaced", "case_only",
        }

    def test_dry_run_bodies_are_identical_and_move_nothing(self):
        (self.workspace / "a.txt").write_text("payload")
        http = self._http(
            source_path="a.txt", destination_path="b.txt", dry_run=True
        )
        mcp = self._mcp(
            source_path="a.txt", destination_path="b.txt", dry_run=True
        )
        assert self._comparable(http) == self._comparable(mcp)
        assert http["dry_run"] is True
        assert (self.workspace / "a.txt").exists()
        assert not (self.workspace / "b.txt").exists()

    def test_overwrite_is_reported_the_same_way_on_both(self):
        (self.workspace / "a.txt").write_text("new")
        (self.workspace / "b.txt").write_text("old")
        http = self._http(
            source_path="a.txt", destination_path="b.txt", overwrite=True
        )
        (self.workspace / "c.txt").write_text("new")
        (self.workspace / "d.txt").write_text("old")
        mcp = self._mcp(
            source_path="c.txt", destination_path="d.txt", overwrite=True
        )
        assert http["replaced"] is True and mcp["replaced"] is True
        assert set(self._comparable(http)) == set(self._comparable(mcp))

    def test_destination_exists_is_the_same_refusal_on_both(self):
        """Typed failure #1: a declared reason, carried as itself."""
        (self.workspace / "a.txt").write_text("x")
        (self.workspace / "b.txt").write_text("y")
        http = self._http(source_path="a.txt", destination_path="b.txt")
        mcp = self._mcp(source_path="a.txt", destination_path="b.txt")

        assert http["reason"] == domain.DESTINATION_EXISTS.name
        assert mcp["reason"] == domain.DESTINATION_EXISTS.name
        assert self._comparable(http) == self._comparable(mcp)
        # The only difference is the one the emission policy declares.
        assert set(mcp) - set(http) == self.MCP_ONLY

    def test_a_boundary_escape_is_the_same_refusal_on_both(self):
        """Typed failure #2, and the one that names an endpoint: the refusal
        has to say WHICH of the two paths escaped, on both channels."""
        (self.workspace / "a.txt").write_text("x")
        http = self._http(source_path="a.txt", destination_path="../out.txt")
        mcp = self._mcp(source_path="a.txt", destination_path="../out.txt")

        for body in (http, mcp):
            assert body["reason"].startswith("workspace_boundary_violation")
            assert body["endpoint"] == domain.ENDPOINT_DESTINATION
        assert self._comparable(http) == self._comparable(mcp)

    def test_a_refusal_carries_its_remediation_to_the_model(self):
        """The MCP projection emits remediation; a declared Move reason must
        resolve to its own, not to the UNKNOWN sentinel."""
        (self.workspace / "a.txt").write_text("x")
        (self.workspace / "b.txt").write_text("y")
        mcp = self._mcp(source_path="a.txt", destination_path="b.txt")
        assert mcp["remediation"] == canonical_remediation(
            domain.DESTINATION_EXISTS.name
        )
        assert mcp["issue_code"] == "file.destination_exists"
        # The token stands in as the PROJECTION key only. Promoting it to a
        # failure_class on the wire would make a non-member of the closed
        # taxonomy look like one to every consumer that branches on that field.
        assert "failure_class" not in mcp

    def test_a_case_only_rename_reports_itself_on_both_channels(self):
        (self.workspace / "notes.md").write_text("x")
        http = self._http(source_path="notes.md", destination_path="Notes.MD")
        assert http["case_only"] is True
        assert http["destination"] == "Notes.MD"

        (self.workspace / "other.md").write_text("x")
        mcp = self._mcp(source_path="other.md", destination_path="Other.MD")
        assert mcp["case_only"] is True
        assert set(self._comparable(http)) == set(self._comparable(mcp))

    def test_http_rejects_a_body_carrying_a_single_path(self):
        """The request model has no `path`, deliberately: accepting one would
        let a caller send a request the Router cannot route."""
        response = self.client.post(
            "/access_move",
            json={"client_id": "internal_0", "path": "a.txt"},
        )
        assert response.status_code == 422
