# ---
# Header_Standard: "V1.4"
# Title: "Per-Call Sanity Bounds Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_bounds.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests adapter-level per-call sanity bounds (bounds.py) and their
#   symmetric enforcement across the MCP and HTTP adapters: MCP rejects
#   out-of-bound inputs at the boundary, HTTP yields 422, and both reject
#   the same value per bound (parity).
# Version: "0.1.0"
# DocID: "a1b2c3d4e5f60718293a4b5c6d7e8f90"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""Per-call sanity bounds — constants guard + MCP/HTTP symmetric rejection.

bounds.py is the single source for the five adapter-level per-call bounds;
these tests lock the constants and assert per-bound MCP/HTTP parity.
"""

import shutil
import tempfile
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db

from .. import bounds as BOUNDS
from ..adapters.http_adapter import create_app


@pytest.fixture
def http_client():
    """Standalone HTTP TestClient on slot internal_2 (read auto-approve).

    Mirrors test_http_adapter's create_app() setup but as a self-contained
    fixture, so this module's HTTP/parity classes do not re-run the
    inherited TestHTTPAdapter test methods. Pydantic Field validation (422)
    fires before the endpoint body, so the referenced files need not exist.
    """
    temp_dir = tempfile.mkdtemp()
    workspace = Path(temp_dir)
    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    config_dir = workspace / "config"
    config_dir.mkdir()
    (workspace / "data").mkdir()
    apply_access_migrations(workspace / "data" / "access.db")

    service_config = {
        "service": {"name": "Test Access Service", "version": "1.0.0"},
        "http": {
            "enabled": True,
            "host": "0.0.0.0",
            "port": 8100,
        },
        "logging": {"level": "INFO"},
        "sessions": {"timeout_minutes": 240},
        "confirmations": {"default_timeout_minutes": 60},
    }
    with open(config_dir / "service.yaml", "w") as f:
        yaml.dump(service_config, f)

    governance_db = provision_test_governance_db(
        workspace,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
        filename="governance.db",
    )
    # resolver reads IP bindings from governance.db, not service.yaml.
    seed_ip_bindings(governance_db, {"internal_2": ["127.0.0.1"]})

    app = create_app(config_dir, mk_db_path=governance_db)
    client = TestClient(app, client=TESTCLIENT_ADDR)
    try:
        yield client
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


class TestBoundsConstants:
    """Guard: the bounds constants equal the values the HTTP models were
    built with. A change here is a deliberate contract change, not a typo.

    These five are now DECLARED in Gepetto.EC.contracts.domains.fileops and
    re-exported by bounds.py (BL-122 AP-2, D5). The assertions below are
    unchanged from before the relocation on purpose: they are the pre/post
    equality proof for every consumer that reads `bounds.<NAME>`.
    """

    def test_max_depth(self):
        assert BOUNDS.MAX_DEPTH == (0, 10)

    def test_max_results(self):
        assert BOUNDS.MAX_RESULTS == (1, 100)

    def test_context_lines(self):
        assert BOUNDS.CONTEXT_LINES == (0, 10)

    def test_paths_len(self):
        assert BOUNDS.PATHS_LEN == (1, 50)

    def test_lines(self):
        assert BOUNDS.LINES == (1, 500)

    def test_input_limits_are_the_contract_declarations(self):
        """bounds.py re-exports; it does not carry a second copy of the value."""
        from Gepetto.EC.contracts.domains import fileops

        for name in ("MAX_DEPTH", "MAX_RESULTS", "CONTEXT_LINES", "PATHS_LEN", "LINES"):
            assert getattr(BOUNDS, name) is getattr(fileops, name)
            assert getattr(BOUNDS, name) == fileops.constraint(name).as_range

    def test_output_safety_caps_stay_defined_in_bounds(self):
        """The non-model-facing caps did NOT move to the contracts layer."""
        from Gepetto.EC.contracts.domains import fileops

        for name in ("DEFAULT_BYTE_CEILING", "BATCH_BYTE_CEILING", "MAX_SCANNED_ENTRIES"):
            assert isinstance(getattr(BOUNDS, name), int)
            assert not hasattr(fileops, name)


class TestMCPBounds:
    """The MCP adapter rejects out-of-bound inputs at the boundary, before
    routing — so no session is required to observe the rejection. Reject,
    do not clamp: the response is the structured error shape
    {status: 'error', message: ...}.
    """

    # read_multi: paths length + lines

    def test_read_multi_paths_over_max(self, mcp_adapter):
        too_many = [f"f{i}.txt" for i in range(BOUNDS.PATHS_LEN[1] + 1)]
        result = mcp_adapter.handle_read_multi(too_many)
        assert result['status'] == 'error'
        assert 'paths' in result['message']

    def test_read_multi_paths_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_read_multi([])
        assert result['status'] == 'error'
        assert 'paths' in result['message']

    def test_read_multi_lines_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_read_multi(["test.txt"], lines=0)
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    def test_read_multi_lines_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_read_multi(
            ["test.txt"], lines=BOUNDS.LINES[1] + 1
        )
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    # read_preview / read_tail: lines

    def test_read_preview_lines_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_read_preview("test.txt", lines=0)
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    def test_read_preview_lines_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_read_preview(
            "test.txt", lines=BOUNDS.LINES[1] + 1
        )
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    def test_read_tail_lines_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_read_tail("test.txt", lines=0)
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    def test_read_tail_lines_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_read_tail(
            "test.txt", lines=BOUNDS.LINES[1] + 1
        )
        assert result['status'] == 'error'
        assert 'lines' in result['message']

    # tree: max_depth

    def test_tree_max_depth_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_tree(".", max_depth=BOUNDS.MAX_DEPTH[0] - 1)
        assert result['status'] == 'error'
        assert 'max_depth' in result['message']

    def test_tree_max_depth_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_tree(".", max_depth=BOUNDS.MAX_DEPTH[1] + 1)
        assert result['status'] == 'error'
        assert 'max_depth' in result['message']

    # search_content: max_results + context_lines

    def test_search_max_results_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_search_content("q", max_results=0)
        assert result['status'] == 'error'
        assert 'max_results' in result['message']

    def test_search_max_results_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_search_content(
            "q", max_results=BOUNDS.MAX_RESULTS[1] + 1
        )
        assert result['status'] == 'error'
        assert 'max_results' in result['message']

    def test_search_context_lines_under_min(self, mcp_adapter):
        result = mcp_adapter.handle_search_content(
            "q", context_lines=BOUNDS.CONTEXT_LINES[0] - 1
        )
        assert result['status'] == 'error'
        assert 'context_lines' in result['message']

    def test_search_context_lines_over_max(self, mcp_adapter):
        result = mcp_adapter.handle_search_content(
            "q", context_lines=BOUNDS.CONTEXT_LINES[1] + 1
        )
        assert result['status'] == 'error'
        assert 'context_lines' in result['message']


class TestQueryMinLength:
    """BL-122 AP-5 / T3: the min-1 query rule is contract truth (QUERY_LEN),
    enforced on BOTH transports.

    Before AP-5 only HTTP enforced it -- MCP accepted an empty query and ran a
    match-everything search. Each transport rejects in its own canonical
    bound-rejection shape (see the report: adapter-level bound rejections
    carry no failure_class on either side, MCP answering in-band and HTTP with
    a 422); what AP-5 guarantees is that both REJECT, from one declaration.
    """

    def test_mcp_rejects_empty_query(self, mcp_adapter):
        result = mcp_adapter.handle_search_content("")
        assert result["status"] == "error"
        assert "query" in result["message"]

    def test_mcp_accepts_the_minimum_length_query(self, mcp_adapter):
        result = mcp_adapter.handle_search_content("q")
        assert result["status"] != "error" or "query" not in result.get("message", "")

    def test_http_rejects_empty_query_422(self, http_client):
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "", "path": "."},
        )
        assert resp.status_code == 422

    def test_both_transports_reject_the_same_input(self, mcp_adapter, http_client):
        """The point of T3: one declaration, no transport-specific hole."""
        assert mcp_adapter.handle_search_content("")["status"] == "error"
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "", "path": "."},
        )
        assert resp.status_code == 422

    def test_rejection_boundary_is_the_declared_value(self):
        from Gepetto.EC.contracts.domains import fileops

        assert fileops.constraint("QUERY_LEN").minimum == 1


CLIENT = "internal_2"


class TestHTTPBounds:
    """HTTP rejects the same out-of-bound inputs with 422 (Pydantic Field
    bounds)."""

    def test_http_read_preview_lines_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_read_preview",
            json={"client_id": CLIENT, "path": "test.txt",
                  "lines": BOUNDS.LINES[1] + 1},
        )
        assert resp.status_code == 422

    def test_http_read_preview_lines_under_min_422(self, http_client):
        resp = http_client.post(
            "/access_read_preview",
            json={"client_id": CLIENT, "path": "test.txt", "lines": 0},
        )
        assert resp.status_code == 422

    def test_http_read_tail_lines_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_read_tail",
            json={"client_id": CLIENT, "path": "test.txt",
                  "lines": BOUNDS.LINES[1] + 1},
        )
        assert resp.status_code == 422

    def test_http_tree_max_depth_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_tree",
            json={"client_id": CLIENT, "path": ".",
                  "max_depth": BOUNDS.MAX_DEPTH[1] + 1},
        )
        assert resp.status_code == 422

    def test_http_tree_max_depth_under_min_422(self, http_client):
        resp = http_client.post(
            "/access_tree",
            json={"client_id": CLIENT, "path": ".",
                  "max_depth": BOUNDS.MAX_DEPTH[0] - 1},
        )
        assert resp.status_code == 422

    def test_http_search_max_results_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "max_results": BOUNDS.MAX_RESULTS[1] + 1},
        )
        assert resp.status_code == 422

    def test_http_search_max_results_under_min_422(self, http_client):
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "max_results": 0},
        )
        assert resp.status_code == 422

    def test_http_search_context_lines_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "context_lines": BOUNDS.CONTEXT_LINES[1] + 1},
        )
        assert resp.status_code == 422

    def test_http_search_context_lines_under_min_422(self, http_client):
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "context_lines": BOUNDS.CONTEXT_LINES[0] - 1},
        )
        assert resp.status_code == 422

    def test_http_read_multi_paths_over_max_422(self, http_client):
        too_many = [f"f{i}.txt" for i in range(BOUNDS.PATHS_LEN[1] + 1)]
        resp = http_client.post(
            "/access_read_multi",
            json={"client_id": CLIENT, "paths": too_many, "lines": 10},
        )
        assert resp.status_code == 422

    def test_http_read_multi_paths_under_min_422(self, http_client):
        resp = http_client.post(
            "/access_read_multi",
            json={"client_id": CLIENT, "paths": [], "lines": 10},
        )
        assert resp.status_code == 422

    def test_http_read_multi_lines_over_max_422(self, http_client):
        resp = http_client.post(
            "/access_read_multi",
            json={"client_id": CLIENT, "paths": ["test.txt"],
                  "lines": BOUNDS.LINES[1] + 1},
        )
        assert resp.status_code == 422


class TestBoundsParity:
    """Each bound is rejected by BOTH transports for the same out-of-bound
    value: MCP returns the structured error, HTTP returns 422."""

    def test_parity_lines_over_max(self, mcp_adapter, http_client):
        bad = BOUNDS.LINES[1] + 1
        mcp = mcp_adapter.handle_read_preview("test.txt", lines=bad)
        http = http_client.post(
            "/access_read_preview",
            json={"client_id": CLIENT, "path": "test.txt", "lines": bad},
        )
        assert mcp['status'] == 'error'
        assert http.status_code == 422

    def test_parity_max_depth_over_max(self, mcp_adapter, http_client):
        bad = BOUNDS.MAX_DEPTH[1] + 1
        mcp = mcp_adapter.handle_tree(".", max_depth=bad)
        http = http_client.post(
            "/access_tree",
            json={"client_id": CLIENT, "path": ".", "max_depth": bad},
        )
        assert mcp['status'] == 'error'
        assert http.status_code == 422

    def test_parity_max_results_over_max(self, mcp_adapter, http_client):
        bad = BOUNDS.MAX_RESULTS[1] + 1
        mcp = mcp_adapter.handle_search_content("q", max_results=bad)
        http = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "max_results": bad},
        )
        assert mcp['status'] == 'error'
        assert http.status_code == 422

    def test_parity_context_lines_over_max(self, mcp_adapter, http_client):
        bad = BOUNDS.CONTEXT_LINES[1] + 1
        mcp = mcp_adapter.handle_search_content("q", context_lines=bad)
        http = http_client.post(
            "/access_search_content",
            json={"client_id": CLIENT, "query": "q", "path": ".",
                  "context_lines": bad},
        )
        assert mcp['status'] == 'error'
        assert http.status_code == 422

    def test_parity_paths_over_max(self, mcp_adapter, http_client):
        too_many = [f"f{i}.txt" for i in range(BOUNDS.PATHS_LEN[1] + 1)]
        mcp = mcp_adapter.handle_read_multi(too_many)
        http = http_client.post(
            "/access_read_multi",
            json={"client_id": CLIENT, "paths": too_many, "lines": 10},
        )
        assert mcp['status'] == 'error'
        assert http.status_code == 422
