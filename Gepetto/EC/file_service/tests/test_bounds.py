"""Per-call sanity bounds — constants guard + MCP/HTTP symmetric rejection.

bounds.py is the single source for the five adapter-level per-call bounds;
these tests lock the constants and assert per-bound MCP/HTTP parity.
"""

import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

import pydantic
import pytest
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

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).
    # config_dir still anchors the ephemeral data dir holding access.db.

    governance_db = provision_test_governance_db(
        workspace,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
        filename="governance.db",
    )
    # resolver reads IP bindings from governance.db, not service.yaml.
    seed_ip_bindings(governance_db, {"internal_2": ["127.0.0.1"]})

    app = create_app(config_dir, mk_db_path=governance_db, data_dir=workspace / "data")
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

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("MAX_DEPTH", (0, 10)),
            ("MAX_RESULTS", (1, 100)),
            ("CONTEXT_LINES", (0, 10)),
            ("PATHS_LEN", (1, 50)),
            ("LINES", (1, 500)),
        ],
        ids=["max_depth", "max_results", "context_lines", "paths_len", "lines"],
    )
    def test_max_depth(self, name, expected):
        assert getattr(BOUNDS, name) == expected

    @pytest.mark.tier_b
    def test_input_limits_are_the_contract_declarations(self):
        """bounds.py re-exports; it does not carry a second copy of the value."""
        from Gepetto.EC.contracts.domains import fileops

        for name in ("MAX_DEPTH", "MAX_RESULTS", "CONTEXT_LINES", "PATHS_LEN", "LINES"):
            assert getattr(BOUNDS, name) is getattr(fileops, name)
            assert getattr(BOUNDS, name) == fileops.constraint(name).as_range

    @pytest.mark.tier_b
    def test_output_safety_caps_stay_defined_in_bounds(self):
        """The non-model-facing caps did NOT move to the contracts layer."""
        from Gepetto.EC.contracts.domains import fileops

        for name in ("DEFAULT_BYTE_CEILING", "BATCH_BYTE_CEILING", "MAX_SCANNED_ENTRIES"):
            assert isinstance(getattr(BOUNDS, name), int)
            assert not hasattr(fileops, name)


def _assert_rejected(call, field):
    """The call is refused by the MCP argument validation, naming ``field``.

    Since BL-165 AP-5 every MCP handler validates through the synthetic
    signature FastMCP validates with (the declared bounds ride on it), so a
    direct call raises exactly the ValidationError a wire call is refused
    with -- the handler-local `{status: 'error', message}` bound checks were
    dead on the wire and are retired.
    """
    with pytest.raises(pydantic.ValidationError) as excinfo:
        call()
    assert any(field in err["loc"] for err in excinfo.value.errors()), excinfo.value


_TOO_MANY_PATHS = [f"f{i}.txt" for i in range(BOUNDS.PATHS_LEN[1] + 1)]


class TestMCPBounds:
    """The MCP adapter rejects out-of-bound inputs at the boundary, before
    routing — so no session is required to observe the rejection. Reject,
    do not clamp: the argument validation refuses the call.
    """

    @pytest.mark.parametrize(
        ("call", "field"),
        [
            # read_multi: paths length + lines
            (lambda a: a.handle_read_multi(_TOO_MANY_PATHS), 'paths'),
            (lambda a: a.handle_read_multi([]), 'paths'),
            (lambda a: a.handle_read_multi(["test.txt"], lines=0), 'lines'),
            (lambda a: a.handle_read_multi(["test.txt"], lines=BOUNDS.LINES[1] + 1), 'lines'),
            # read_preview / read_tail: lines
            (lambda a: a.handle_read_preview("test.txt", lines=0), 'lines'),
            (lambda a: a.handle_read_preview("test.txt", lines=BOUNDS.LINES[1] + 1), 'lines'),
            (lambda a: a.handle_read_tail("test.txt", lines=0), 'lines'),
            (lambda a: a.handle_read_tail("test.txt", lines=BOUNDS.LINES[1] + 1), 'lines'),
            # tree: max_depth
            (lambda a: a.handle_tree(".", max_depth=BOUNDS.MAX_DEPTH[0] - 1), 'max_depth'),
            (lambda a: a.handle_tree(".", max_depth=BOUNDS.MAX_DEPTH[1] + 1), 'max_depth'),
            # search_content: max_results + context_lines
            (lambda a: a.handle_search_content("q", max_results=0), 'max_results'),
            (lambda a: a.handle_search_content(
                "q", max_results=BOUNDS.MAX_RESULTS[1] + 1), 'max_results'),
            (lambda a: a.handle_search_content(
                "q", context_lines=BOUNDS.CONTEXT_LINES[0] - 1), 'context_lines'),
            (lambda a: a.handle_search_content(
                "q", context_lines=BOUNDS.CONTEXT_LINES[1] + 1), 'context_lines'),
        ],
        ids=[
            "read_multi_paths_over_max",
            "read_multi_paths_under_min",
            "read_multi_lines_under_min",
            "read_multi_lines_over_max",
            "read_preview_lines_under_min",
            "read_preview_lines_over_max",
            "read_tail_lines_under_min",
            "read_tail_lines_over_max",
            "tree_max_depth_under_min",
            "tree_max_depth_over_max",
            "search_max_results_under_min",
            "search_max_results_over_max",
            "search_context_lines_under_min",
            "search_context_lines_over_max",
        ],
    )
    def test_read_multi_paths_over_max(self, mcp_adapter, call, field):
        _assert_rejected(lambda: call(mcp_adapter), field)


class TestQueryMinLength:
    """BL-122 AP-5 / T3: the min-1 query rule is contract truth (QUERY_LEN),
    enforced on BOTH transports.

    Before AP-5 only HTTP enforced it -- MCP accepted an empty query and ran a
    match-everything search. Each transport rejects in its own canonical
    bound-rejection shape (see the report: adapter-level bound rejections
    carry no failure_class on either side; MCP refuses at argument validation
    (BL-165 AP-5) and HTTP answers 422); what AP-5 guarantees is that both
    REJECT, from one declaration.
    """

    def test_mcp_rejects_empty_query(self, mcp_adapter, http_client):
        """The point of T3: one declaration, no transport-specific hole."""
        _assert_rejected(lambda: mcp_adapter.handle_search_content(""), "query")
        resp = http_client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "", "path": "."},
        )
        assert resp.status_code == 422

    @patch('time.sleep')  # prevent real fast-path delay
    def test_mcp_accepts_the_minimum_length_query(self, mock_sleep, mcp_adapter):
        result = mcp_adapter.handle_search_content("q")
        assert result["status"] != "error" or "query" not in result.get("message", "")

    def test_rejection_boundary_is_the_declared_value(self):
        from Gepetto.EC.contracts.domains import fileops

        assert fileops.constraint("QUERY_LEN").minimum == 1


CLIENT = "internal_2"


class TestHTTPBounds:
    """HTTP rejects the same out-of-bound inputs with 422 (Pydantic Field
    bounds)."""

    @pytest.mark.parametrize(
        ("endpoint", "body"),
        [
            ("/access_read_preview",
             {"path": "test.txt", "lines": BOUNDS.LINES[1] + 1}),
            ("/access_read_preview",
             {"path": "test.txt", "lines": 0}),
            ("/access_read_tail",
             {"path": "test.txt", "lines": BOUNDS.LINES[1] + 1}),
            ("/access_tree",
             {"path": ".", "max_depth": BOUNDS.MAX_DEPTH[1] + 1}),
            ("/access_tree",
             {"path": ".", "max_depth": BOUNDS.MAX_DEPTH[0] - 1}),
            ("/access_search_content",
             {"query": "q", "path": ".", "max_results": BOUNDS.MAX_RESULTS[1] + 1}),
            ("/access_search_content",
             {"query": "q", "path": ".", "max_results": 0}),
            ("/access_search_content",
             {"query": "q", "path": ".", "context_lines": BOUNDS.CONTEXT_LINES[1] + 1}),
            ("/access_search_content",
             {"query": "q", "path": ".", "context_lines": BOUNDS.CONTEXT_LINES[0] - 1}),
            ("/access_read_multi",
             {"paths": _TOO_MANY_PATHS, "lines": 10}),
            ("/access_read_multi",
             {"paths": [], "lines": 10}),
            ("/access_read_multi",
             {"paths": ["test.txt"], "lines": BOUNDS.LINES[1] + 1}),
        ],
        ids=[
            "http_read_preview_lines_over_max_422",
            "http_read_preview_lines_under_min_422",
            "http_read_tail_lines_over_max_422",
            "http_tree_max_depth_over_max_422",
            "http_tree_max_depth_under_min_422",
            "http_search_max_results_over_max_422",
            "http_search_max_results_under_min_422",
            "http_search_context_lines_over_max_422",
            "http_search_context_lines_under_min_422",
            "http_read_multi_paths_over_max_422",
            "http_read_multi_paths_under_min_422",
            "http_read_multi_lines_over_max_422",
        ],
    )
    def test_http_read_preview_lines_over_max_422(self, http_client, endpoint, body):
        resp = http_client.post(endpoint, json={"client_id": CLIENT, **body})
        assert resp.status_code == 422


class TestBoundsParity:
    """Each bound is rejected by BOTH transports for the same out-of-bound
    value: MCP refuses the call at argument validation, HTTP returns 422."""

    @pytest.mark.parametrize(
        ("call", "endpoint", "body"),
        [
            (lambda a: a.handle_read_preview("test.txt", lines=BOUNDS.LINES[1] + 1),
             "/access_read_preview",
             {"path": "test.txt", "lines": BOUNDS.LINES[1] + 1}),
            (lambda a: a.handle_tree(".", max_depth=BOUNDS.MAX_DEPTH[1] + 1),
             "/access_tree",
             {"path": ".", "max_depth": BOUNDS.MAX_DEPTH[1] + 1}),
            (lambda a: a.handle_search_content("q", max_results=BOUNDS.MAX_RESULTS[1] + 1),
             "/access_search_content",
             {"query": "q", "path": ".", "max_results": BOUNDS.MAX_RESULTS[1] + 1}),
            (lambda a: a.handle_search_content("q", context_lines=BOUNDS.CONTEXT_LINES[1] + 1),
             "/access_search_content",
             {"query": "q", "path": ".", "context_lines": BOUNDS.CONTEXT_LINES[1] + 1}),
            (lambda a: a.handle_read_multi(_TOO_MANY_PATHS),
             "/access_read_multi",
             {"paths": _TOO_MANY_PATHS, "lines": 10}),
        ],
        ids=[
            "parity_lines_over_max",
            "parity_max_depth_over_max",
            "parity_max_results_over_max",
            "parity_context_lines_over_max",
            "parity_paths_over_max",
        ],
    )
    def test_parity_lines_over_max(self, mcp_adapter, http_client, call, endpoint, body):
        with pytest.raises(pydantic.ValidationError):
            call(mcp_adapter)
        http = http_client.post(endpoint, json={"client_id": CLIENT, **body})
        assert http.status_code == 422
