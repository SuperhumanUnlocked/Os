"""
Unit Tests for HTTP Adapter — exercises the real http_adapter via the
create_app() factory (no inline FastAPI apps): IP allowlist, IP→client-ID
binding, header-first identity, read/write governance, policy enforcement.
"""

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

# Import the factory from the real adapter
try:
    from ..adapters.http_adapter import create_app
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.http_adapter import create_app

# Test governance.db factory
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.M2.flow.operation_result import OperationResult
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db


def _setup_http_adapter_case(case):
    """The internal_2 / internal_0 workspace + app shared by TestHTTPAdapter and
    TestHttpDefaultOmitsDiagnostics (read grant auto, write grant confirmation)."""
    case.temp_dir = tempfile.mkdtemp()
    case.workspace = Path(case.temp_dir)
    
    # Create test structure
    (case.workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    (case.workspace / "subdir").mkdir()
    
    # Create config directory
    case.config_dir = case.workspace / "config"
    case.config_dir.mkdir()
    
    # Create data directory
    (case.workspace / "data").mkdir()

    # Prepare access.db schema via persistence framework
    # before AccessService instantiates the M² stores (which no longer
    # create their schema in _init_db()).
    apply_access_migrations(case.workspace / "data" / "access.db")
    
    # Create minimal configs
    
    # Build ephemeral governance.db.
    # Legacy-ID → slot mapping:
    #   spark_llm   → internal_2 (local_remote, read auto)
    #   gepetto_ui  → internal_0 (admin, both auto)
    # Bodies/headers send slot IDs directly (internal_2 / internal_0);
    # legacy display names preserved for traceability.
    case.governance_db = provision_test_governance_db(
        case.workspace,
        default_workspace_root=case.workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
            # internal_0 is already seeded with display_name='Gepetto_UI'
            # (Seed 001 + Migration 002). We
            # only need to toggle auto-approve flags for test behaviour.
            SlotActivation(
                slot="internal_0",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
        ],
        filename="governance.db",
    )
    
    # resolver reads IP bindings from governance.db, not service.yaml.
    seed_ip_bindings(
        case.governance_db,
        {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]},
    )
    # Create app using the REAL adapter factory (with DI for governance DB).
    case.app = create_app(
        case.config_dir,
        mk_db_path=case.governance_db,
        data_dir=case.workspace / "data",
    )
    case.client = TestClient(case.app, client=TESTCLIENT_ADDR)


def _teardown_http_adapter_case(case):
    shutil.rmtree(case.temp_dir)


@pytest.mark.gepetto_proof("s1.workspace_root_isolation.wiring")
@pytest.mark.gepetto_proof("cross.adapter_parity.oracle")
class TestHTTPAdapter:

    def setup_method(self):
        _setup_http_adapter_case(self)

    def teardown_method(self):
        _teardown_http_adapter_case(self)

    # ============================================
    # Tests
    # ============================================
    
    @pytest.mark.tier_b
    def test_read_preview_returns_content(self):
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data
        assert "Line 1" in data["content"]

    @pytest.mark.tier_b
    def test_access_read_returns_full_content(self):
        """/access_read returns the whole file (route_read('read'))."""
        response = self.client.post(
            "/access_read",
            json={"client_id": "internal_2", "path": "test.txt"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data
        assert "Line 1" in data["content"]
    
    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "path,exists,kind,size_is_int,has_mtime",
        [
            # Missing path INSIDE the root -> 200 success, exists=false (not
            # denied, not 404 — stat is not a boundary prober).
            ("does_not_exist.txt", False, None, False, False),
            # A file: exists + type=file + size + mtime.
            ("test.txt", True, "file", True, True),
            # A directory: type=directory, size_bytes null.
            ("subdir", True, "directory", False, False),
        ],
        ids=[
            "test_stat_missing_inside_root_is_exists_false",
            "stat_file_returns_metadata",
            "stat_directory_has_null_size",
        ],
    )
    def test_stat_missing_inside_root_is_exists_false(
        self, path, exists, kind, size_is_int, has_mtime
    ):
        """/access_stat shape per target: exists, type, size_bytes (int for a
        file, null otherwise), modified_at for a file."""
        response = self.client.post(
            "/access_stat",
            json={"client_id": "internal_2", "path": path},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["exists"] is exists
        if kind is None:
            assert data["type"] is None
        else:
            assert data["type"] == kind
        if size_is_int:
            assert isinstance(data["size_bytes"], int)
        else:
            assert data["size_bytes"] is None
        if has_mtime:
            assert data["modified_at"] is not None

    @pytest.mark.parametrize(
        "endpoint,body,allowed_codes,denied_body,absent_keys",
        [
            # A path escaping the client root -> governed denied (403), never
            # exists=false — otherwise stat leaks whether outside files exist.
            ("/access_stat", {"path": "../../etc/passwd"},
             (403,), True, ("exists",)),
            # A search root escaping the client jail -> governed denied (403).
            ("/access_find", {"path": "../..", "pattern": "*", "type": "any"},
             (403,), True, ()),
            # Path traversal is caught by workspace boundary check → denied (403)
            ("/access_read_preview", {"path": "../../../etc/passwd", "lines": 10},
             (403,), True, ()),
            ("/access_search_content", {"query": "test", "path": "../../etc"},
             (400, 403), False, ()),
        ],
        ids=[
            "test_stat_outside_root_is_denied",
            "find_outside_root_is_denied",
            "path_traversal_returns_400",
            "access_search_content_path_traversal_blocked",
        ],
    )
    def test_stat_outside_root_is_denied(
        self, endpoint, body, allowed_codes, denied_body, absent_keys
    ):
        """A path escaping the client root is refused on every endpoint."""
        response = self.client.post(
            endpoint,
            json={"client_id": "internal_2", **body},
        )
        assert response.status_code in allowed_codes, response.json()
        data = response.json()
        if denied_body:
            assert data["status"] == "denied"
        for key in absent_keys:
            assert key not in data

    @pytest.mark.tier_b
    def test_find_by_pattern_returns_matches(self):
        """/access_find with a glob returns matching relative paths."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": ".",
                  "pattern": "*.txt", "type": "any"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "test.txt" in data["matches"]
        assert "reduction" not in data
        assert "scanned_entries" in data

    @pytest.mark.tier_b
    def test_find_type_directory(self):
        """type=directory returns only directory entries."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": ".",
                  "pattern": "subdir", "type": "directory"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["matches"] == ["subdir"]

    @pytest.mark.tier_b
    def test_reduction_reaches_the_http_body_unchanged(self):
        """BL-128 AP-2 seam parity: the producer's `reduction` crosses M2 and
        the HTTP projection unchanged, beside the merged status-body names."""
        response = self.client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "Line", "max_results": 2},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["reduction"] == {"events": [{
            "stage": "tool", "reason": "result_limit", "unit": "matches",
            "limit": 2, "delivered": 2,
        }]}
        for merged in ("signals", "meta", "reason", "failure_class"):
            assert merged not in data
            assert merged not in data["reduction"]

    @pytest.mark.tier_b
    def test_an_unreduced_http_read_has_no_reduction_key(self):
        response = self.client.post(
            "/access_read_range",
            json={"client_id": "internal_2", "path": "test.txt",
                  "start": 2, "end": 50},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        # D10 end to end: past EOF, every existing line returned.
        assert data["lines_returned"] == 2
        assert "reduction" not in data

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "endpoint,body",
        [
            # An out-of-enum type is rejected by the DTO with 422 (parity with
            # the MCP structured-error rejection).
            ("/access_find", {"path": ".", "pattern": "*", "type": "bogus"}),
            # The max_depth constraint is enforced by Pydantic.
            ("/access_tree", {"path": ".", "max_depth": 99}),
        ],
        ids=[
            "test_find_invalid_type_is_422",
            "access_tree_constraint_max_depth",
        ],
    )
    def test_find_invalid_type_is_422(self, endpoint, body):
        """An out-of-contract DTO value is rejected with 422 (Pydantic)."""
        response = self.client.post(
            endpoint,
            json={"client_id": "internal_2", **body},
        )
        assert response.status_code == 422

    @pytest.mark.tier_b
    def test_read_multi_full_returns_whole_files(self):
        """full=true reads complete files (relational per-file shape)."""
        (self.workspace / "a.txt").write_text("AAA\nBBB\nCCC\n")
        (self.workspace / "b.txt").write_text("hello world\n")
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["a.txt", "b.txt"],
                  "full": True},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 2
        contents = {r["path"]: r.get("content", "") for r in data["results"]}
        assert "CCC" in contents["a.txt"]           # whole file, not first-N
        assert "hello world" in contents["b.txt"]

    def test_read_multi_full_batch_ceiling_rejected(self, monkeypatch):
        """Aggregate over BATCH_BYTE_CEILING -> atomic whole-call rejection with
        per-file sizes; no file content is read (no 'results')."""
        (self.workspace / "a.txt").write_text("some content here\n")
        monkeypatch.setattr(
            "Gepetto.EC.file_service.bounds.BATCH_BYTE_CEILING", 2
        )
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["a.txt"], "full": True},
        )
        assert response.status_code == 413, response.json()
        data = response.json()
        assert data["status"] == "error"
        assert data["reason"] == "batch_byte_ceiling_exceeded"
        assert data["batch_byte_ceiling"] == 2
        assert data["requested_bytes_total"] >= 1
        assert data["files"][0]["path"] == "a.txt"
        assert "results" not in data  # nothing was read

    @pytest.mark.tier_b
    def test_read_multi_full_missing_file_is_relational_not_batch(self):
        """A single missing file stays a per-file failure (relational shape),
        NOT a whole-call batch rejection; the present file still reads whole."""
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2",
                  "paths": ["test.txt", "does_not_exist.txt"], "full": True},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 1  # test.txt ok, missing one failed
        by_path = {r["path"]: r for r in data["results"]}
        assert by_path["test.txt"]["status"] == "success"
        assert by_path["does_not_exist.txt"]["status"] != "success"

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "lines",
        [2, 10],
        ids=[
            "test_read_multi_preview_mode_unchanged",
            "access_read_multi_returns_results",
        ],
    )
    def test_read_multi_preview_mode_unchanged(self, lines):
        """Default (full absent/false) still returns first-N-lines per file."""
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["test.txt"], "lines": lines},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert len(data["results"]) == 1
        assert data["results"][0]["status"] == "success"
        assert data["results"][0]["content"].startswith("Line 1")
        # per-file entries omit audit diagnostics on the default body.
        assert "resolved_path" not in data["results"][0]
        assert "approval_mode" not in data["results"][0]
        assert data["total_success"] == 1

    def test_write_returns_pending_not_executed(self):
        """Test that write operation returns 202 pending, never executes directly"""
        target_path = "http_write_test.txt"
        
        response = self.client.post(
            "/access_write",
            json={
                "client_id": "internal_2",
                "path": target_path,
                "content": "Test content"
            }
        )
        
        # Debug: print response on failure
        if response.status_code != 202:
            print(f"DEBUG WRITE: {response.status_code} - {response.json()}")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "pending_confirmation"
        assert "request_id" in data
        
        # Verify file was NOT written
        assert not (self.workspace / target_path).exists()
    
    @pytest.mark.parametrize(
        "endpoint,body,check_body",
        [
            ("/access_read_preview",
             {"client_id": "internal_9", "path": "test.txt", "lines": 10}, True),
            ("/access_tree", {"client_id": "unknown_client", "path": "."}, False),
        ],
        ids=[
            "test_wrong_client_id_for_ip_returns_403",
            "access_tree_wrong_client_rejected",
        ],
    )
    def test_wrong_client_id_for_ip_returns_403(self, endpoint, body, check_body):
        response = self.client.post(endpoint, json=body)

        assert response.status_code == 403
        if check_body:
            data = response.json()
            assert data["status"] == "denied"
            assert "not resolved" in data["reason"]
    
    def test_client_id_mismatch_returns_403(self):
        response = self.client.post(
            "/access_read_preview",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"client_id": "internal_0", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "Identity mismatch" in data["reason"]
    
    def test_header_only_client_id_works(self):
        response = self.client.post(
            "/access_read_preview",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    
    @pytest.mark.tier_b
    def test_list_directory(self):
        response = self.client.post(
            "/access_list",
            json={"client_id": "internal_2", "path": ""}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    


    @pytest.mark.tier_b
    def test_access_tree_returns_tree(self):
        response = self.client.post(
            "/access_tree",
            json={"client_id": "internal_2", "path": "."}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "tree" in data
        assert "entry_count" in data

    @pytest.mark.tier_b
    def test_access_search_content_finds_text(self):
        response = self.client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "Line 1", "path": "."}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["match_count"] >= 1

    @pytest.mark.tier_b
    def test_access_read_multi_partial_failure(self):
        response = self.client.post(
            "/access_read_multi",
            json={
                "client_id": "internal_2",
                "paths": ["test.txt", "nonexistent.txt"],
                "lines": 10
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 1
        failed = [r for r in data["results"] if r["status"] != "success"][0]
        assert failed["path"] == "nonexistent.txt"
        assert failed["status"] == "denied"
        assert failed["failure_class"] == "file_not_found"
        assert failed["reason"] == "file_not_found"
        # resolved_path is audit-only, omitted from the default body.
        assert "resolved_path" not in failed


class TestOpsEndpointsStubs:

    @pytest.fixture
    def config_with_ops_enabled(self, tmp_path):
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        # Ephemeral governance.db.
        # Legacy-ID → slot mapping (bodies use slot IDs directly):
        #   gepetto_ui     → internal_0 (admin, both auto)
        #   claude_desktop → external_1 (external, no auto)
        #   hidden_client  → external_2 (external, no auto) — defensive
        #                    activation to match ip_client_binding above;
        #                    unused by test_ops_routes_mounted_when_enabled,
        #                    but keeps the fixture reusable.
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    grants={"file_access": {"read": "auto", "write": "auto"}},
                ),
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                    grants={"file_access": {"read": "session", "write": "confirmation"}},
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    grants={"file_access": {"read": "session", "write": "confirmation"}},
                ),
            ],
            filename="governance_ops_enabled.db",
        )
        seed_ip_bindings(governance_db, {"internal_0": ["127.0.0.1"]})

        return config_dir, governance_db
    
    def test_ops_routes_mounted(self, config_with_ops_enabled):
        """[SEMANTIC] All 4 Ops routes are mounted.

        Mounting is unconditional (BL-132 AP-2A): the retired service.yaml
        http.ops.enabled flag never gated the production app, which always
        mounted them. Authorization stays per-request from governance.db.
        """
        config_dir, governance_db = config_with_ops_enabled

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
            # the fixture prepared access.db in tmp_path / "data"
            data_dir=config_dir.parent / "data",
        )
        
        # Included routes no longer appear flat in app.routes (FastAPI 0.138 wraps
        # them), so verify mounting functionally. raise_server_exceptions=False so a
        # handler-level error still yields a response: only 404 means "not mounted".
        client = TestClient(app, raise_server_exceptions=False, client=TESTCLIENT_ADDR)
        assert client.get("/health").status_code != 404
        assert client.get("/ops/pending").status_code != 404, "/ops/pending not mounted when enabled"
    

@pytest.mark.gepetto_proof("s1.pending_write_integrity.wiring")
class TestOpsReadEndpoints:
    """
    Tests for Ops Read endpoints.
    
    GET /ops/pending (list)
    GET /ops/pending/{request_id} (detail)
    """
    
    @pytest.fixture
    def app_with_pending(self, tmp_path):
        # Setup config
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        # Ephemeral governance.db.
        # Slot mapping for this fixture:
        #   internal_0 (admin, auto)    -- Ops caller (governance_authorized=1 by seed)
        #   internal_2 (local_remote)   -- second pending source (write require_confirmation)
        #   internal_1 (external)       -- first pending source (write require_confirmation)
        #   external_2 (external)       -- hidden client for visibility tests
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    grants={"file_access": {"read": "auto", "write": "auto"}},
                ),
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    grants={"file_access": {"read": "auto", "write": "confirmation"}},
                    # seed used to grant internal_2 worker_authorized;
                    # set it explicitly now that the roster is create_client'd.
                    worker_authorized=True,
                ),
                SlotActivation(
                    slot="internal_1",
                    display_name="Local",
                    grants={"file_access": {"read": "auto", "write": "confirmation"}},
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    grants={"file_access": {"read": "auto", "write": "confirmation"}},
                ),
            ],
            filename="governance_ops_read.db",
        )
        # resolver reads IP bindings from governance.db, not service.yaml.
        # internal_1 replaces external_1 as the first pending source (externals
        # cannot authenticate over HTTP).
        seed_ip_bindings(governance_db, {
            "internal_0": ["127.0.0.1"], "internal_1": ["127.0.0.1"],
            "internal_2": ["127.0.0.1"],
        })

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
            data_dir=tmp_path / "data",
        )
        client = TestClient(app, client=TESTCLIENT_ADDR)
        
        # Create test file for append (append requires existing file)
        (tmp_path / "test2.txt").write_text("Existing content\n")
        
        # Create some pending requests
        # Request 1: from internal_1 (visible, external, write require_confirmation)
        response1 = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "internal_1"},
            json={"path": "test1.txt", "content": "Test content 1"}
        )
        assert response1.status_code == 202
        request_id_1 = response1.json()["request_id"]
        
        # Request 2: from internal_2 (visible, local_remote, append require_confirmation).
        # NOTE: internal_0 (admin) cannot be used as second source -- admin
        # zone policy is 'allow', which would auto-execute the append (200)
        # instead of yielding pending (202). Local_remote slot keeps the
        # require_confirmation path active.
        response2 = client.post(
            "/access_append",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "test2.txt", "content": "Test content 2"}
        )
        assert response2.status_code == 202
        request_id_2 = response2.json()["request_id"]
        
        return app, client, [request_id_1, request_id_2]
    
    @pytest.mark.tier_b
    def test_ops_pending_list_returns_request_metadata(self, app_with_pending):
        """GET /ops/pending returns metadata for all pending requests (no payload)."""
        app, client, request_ids = app_with_pending
        
        response = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["count"] == 2
        assert len(data["pending_requests"]) == 2
        
        # Check that requests have expected fields (no payload)
        for req in data["pending_requests"]:
            assert "request_id" in req
            assert "client_id" in req
            assert "action" in req
            assert "path" in req
            assert "created_at" in req
            assert "expires_at" in req
            assert "status" in req
            # List form carries `preview` (Detail form does not).
            assert "preview" in req
            # MUST NOT have payload content
            assert "content" not in req
            assert "payload" not in req
    
    @pytest.mark.tier_b
    def test_ops_pending_list_empty_when_no_requests(self, tmp_path):
        # Setup minimal config (no requests created)
        config_dir = tmp_path / "config_empty"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        # Ephemeral governance.db.
        # This test verifies /ops/pending returns empty list; gepetto_ui
        # (→ internal_0) is the admin slot issuing the ops call.
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    grants={"file_access": {"read": "auto", "write": "auto"}},
                ),
            ],
            filename="governance_ops_empty.db",
        )
        seed_ip_bindings(governance_db, {"internal_0": ["127.0.0.1"]})

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
            data_dir=tmp_path / "data",
        )
        client = TestClient(app, client=TESTCLIENT_ADDR)
        
        response = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["count"] == 0
        assert data["pending_requests"] == []

    @pytest.mark.tier_b
    def test_ops_pending_list_caps_limit_at_100(self, app_with_pending):
        """A caller-supplied limit above the cap still yields at most 100 rows."""
        app, client, _ = app_with_pending
        hub = app.state.access_service.confirmation_hub
        for i in range(99):
            hub.create_request(
                client_id="internal_1", action="write", path=f"bulk_{i}.txt",
                content="x", client_root_at_request="/seed/root",
            )

        response = client.get(
            "/ops/pending",
            params={"limit": 500},
            headers={"X-Access-Client-Id": "internal_0"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["count"] == 100
        assert len(data["pending_requests"]) == 100

    @pytest.mark.tier_b
    def test_pending_path_normaliser_refuses_traversal(self):
        """'..' anywhere in the path is refused, so the operator list shows such
        a path verbatim instead of a canonicalised spelling of it."""
        from Gepetto.EC.file_service.adapters.http_common import normalize_path

        assert normalize_path("a/./b") == "a/b"
        with pytest.raises(ValueError, match="traversal"):
            normalize_path("a/../b")

    @pytest.mark.tier_b
    def test_ops_pending_detail_returns_metadata(self, app_with_pending):
        """GET /ops/pending/{id} returns metadata without payload."""
        app, client, request_ids = app_with_pending
        
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        
        req = data["request"]
        assert req["request_id"] == request_ids[0]
        assert req["client_id"] == "internal_1"
        assert req["action"] == "write"
        assert "path" in req
        assert "created_at" in req
        assert "expires_at" in req
        assert "current_status" in req
        # Pending phase — outcome is terminal-only (Option 2): the Hub returns
        # outcome=None for pending records, the operation has no outcome yet.
        # Required-nullable wire discipline: all fields
        # always present, null when not populated.
        assert req["outcome"] is None
        assert req["failure_class"] is None
        assert req["reason"] is None
        assert req["resolved_by"] is None
        assert req["resolved_at"] is None
        # Detail form has hash + bytes fields (List form does not).
        assert isinstance(req["payload_hash"], str)
        assert req["payload_hash"]  # non-empty
        assert "target_pre_hash" in req  # required-nullable, may be None
        assert isinstance(req["payload_bytes"], int)
        # Detail form carries `preview` + `preview_truncated` since BL-084
        # AP-3: this is the body an operator approves from, and the old
        # "preview is List-form only" split made them read two shapes to see
        # the thing they were approving. A preview is a bounded projection,
        # NOT payload content -- the two assertions below are the governance
        # guarantee and are unchanged.
        assert "preview" in req
        assert "preview_truncated" in req
        # MUST NOT have payload content
        assert "content" not in req
        assert "payload" not in req

    @pytest.mark.tier_b
    def test_ops_pending_detail_terminal_rejected_carries_outcome(self, app_with_pending):
        """Rejected request's detail-poll returns outcome + reason +
        resolved_by/_at fields.
        """
        app, client, request_ids = app_with_pending
        # Reject the first pending request.
        reject_response = client.post(
            f"/ops/pending/{request_ids[0]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"reason": "operator declined"},
        )
        assert reject_response.status_code == 200

        # Poll detail.
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response.status_code == 200
        req = response.json()["request"]
        assert req["current_status"] == "rejected"
        assert req["outcome"] == "rejected"
        assert req["reason"] == "operator declined"
        assert req["resolved_by"] == "internal_0"
        assert req["resolved_at"] is not None
        # failure_class stays null for rejected (only set on failed).
        assert req["failure_class"] is None

    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "fixture_name,method,url",
        [
            ("app_with_pending", "get", "/ops/pending/REQ-nonexistent"),
            ("app_with_pending_actions", "post",
             "/ops/pending/REQ-nonexistent/approve"),
            ("app_with_pending_actions", "post",
             "/ops/pending/REQ-nonexistent/reject"),
        ],
        ids=[
            "test_ops_pending_detail_not_found_returns_404",
            "ops_approve_request_not_found",
            "ops_reject_request_not_found",
        ],
    )
    def test_ops_pending_detail_not_found_returns_404(
        self, request, fixture_name, method, url
    ):
        app, client, request_ids = request.getfixturevalue(fixture_name)

        response = getattr(client, method)(
            url,
            headers={"X-Access-Client-Id": "internal_0"}
        )

        assert response.status_code == 404
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "NotFound"

    # ------------------------------------------------------------------
    # Worker-Self-Read on GET /ops/pending/{id}
    # Fixture capabilities (canonical seed): internal_2 = pure worker
    # (worker=1, gov=0, owns request_ids[1]); internal_1 = non-cap
    # (owns request_ids[0]); internal_0 = gov-only (worker=0, gov=1).
    # ------------------------------------------------------------------

    def test_worker_reads_own_request_returns_200(self, app_with_pending):
        """(a) Pure worker (internal_2) reads its OWN request via the
        worker-self-read path, without governance."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[1]}",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 200
        req = response.json()["request"]
        assert req["request_id"] == request_ids[1]
        assert req["client_id"] == "internal_2"

    def test_worker_poll_after_grant_revocation_returns_403(self, app_with_pending):
        """BL-165 TOCTOU (request -> Worker poll): the worker's own pending
        request becomes unreadable on the worker path once the operator revokes
        the originating write grant -- the poll re-enters the gate
        (authorize(PollRef)) and falls back to the governance gate, which
        answers exactly as for a foreign id (anti-IDOR)."""
        app, client, request_ids = app_with_pending
        own = f"/ops/pending/{request_ids[1]}"
        worker = {"X-Access-Client-Id": "internal_2"}
        assert client.get(own, headers=worker).status_code == 200
        revoked = client.delete(
            "/ops/clients/internal_2/grants/file_access/write",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert revoked.status_code == 200 and revoked.json()["revoked"] is True
        after = client.get(own, headers=worker)
        foreign = client.get(f"/ops/pending/{request_ids[0]}", headers=worker)
        assert after.status_code == 403
        assert after.json() == foreign.json()

    def test_worker_reads_foreign_request_returns_403(self, app_with_pending):
        """(b) Pure worker reads a foreign request → 403 (owner-match fails,
        governance fallback denies)."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 403

        # (c) Anti-IDOR: a pure worker reading an unknown id gets a response
        # identical to reading a foreign id — no existence leak, never 404.
        unknown = client.get(
            "/ops/pending/REQ-nonexistent",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert unknown.status_code == response.status_code
        assert unknown.json() == response.json()

    def test_non_worker_non_gov_returns_403(self, app_with_pending):
        """(d) A non-worker, non-governance client (internal_1) is denied
        regardless of ownership."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[1]}",
            headers={"X-Access-Client-Id": "internal_1"},
        )
        assert response.status_code == 403

    def test_governance_reads_foreign_via_fallback(self, app_with_pending):
        """(e) A governance-only client (internal_0: worker=0, gov=1) is not
        eligible for worker-self-read, so it reads a foreign request (owned
        by internal_1) via the governance fallback → 200."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert response.status_code == 200
        assert response.json()["request"]["client_id"] == "internal_1"

    def test_worker_cannot_approve_returns_403(self, app_with_pending):
        """(f) Worker-self-read does not extend to approval: a worker
        (internal_2) attempting to approve is denied by the governance gate.
        Self-approval stays impossible."""
        app, client, request_ids = app_with_pending
        response = client.post(
            f"/ops/pending/{request_ids[1]}/approve",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 403


def _make_app_with_pending_actions(tmp_path):
    """App with pre-created pending requests. Returns
    (app, client, request_ids) where request_ids is [write, append]."""
# Setup workspace
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    
    # Setup config
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    apply_access_migrations(data_dir / "access.db")
    
    # Ephemeral governance.db.
    # Slot mapping for this fixture (Action endpoints):
    #   internal_0 (admin, auto, governance_authorized=1 by seed)
    #     -- Ops caller (approve/reject) and same-actor self-test source
    #   internal_2 (local_remote, write pending, governance_authorized=1)
    #     -- pending request source for both pending [write, append]
    #     -- governance_authorized=1 enables Actor!=Actor self-tests
    #        without colliding with admin's auto-approve zone policy.
    #   external_2 (external) -- hidden client for visibility tests
    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_0",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
                governance_authorized=True,
            ),
            SlotActivation(
                slot="external_2",
                display_name="Hidden",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
            # internal_1: occupied but NOT governance_authorized -- the
            # replacement for the external_2 non-governance approve/reject
            # caller (externals cannot authenticate over HTTP).
            SlotActivation(
                slot="internal_1",
                display_name="Local Non-Gov",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
        filename="governance_ops_action.db",
    )
    # resolver reads IP bindings from governance.db, not service.yaml.
    seed_ip_bindings(governance_db, {
        "internal_0": ["127.0.0.1"], "internal_1": ["127.0.0.1"],
        "internal_2": ["127.0.0.1"],
    })

    # Create app
    app = create_app(
        config_dir,
        mk_db_path=governance_db,
        data_dir=data_dir,
    )
    client = TestClient(app, client=TESTCLIENT_ADDR)
    
    # Create test file for append (append requires existing file)
    (workspace / "pending_append.txt").write_text("Existing content\n")

    # Create 2 pending requests
    request_ids = []

    # Request 1: Write from internal_2 (local_remote, write require_confirmation)
    response1 = client.post(
        "/access_write",
        headers={"X-Access-Client-Id": "internal_2"},
        json={"path": "pending_write.txt", "content": "Test write content"}
        )
    assert response1.status_code == 202
    request_ids.append(response1.json()["request_id"])

    # Request 2: Append from internal_2 (file must exist)
    response2 = client.post(
        "/access_append",
        headers={"X-Access-Client-Id": "internal_2"},
        json={"path": "pending_append.txt", "content": "Test append content"}
    )
    assert response2.status_code == 202
    request_ids.append(response2.json()["request_id"])

    return app, client, request_ids


@pytest.fixture
def app_with_pending(tmp_path):
    """App with pre-created pending requests (Action endpoints)."""
    return _make_app_with_pending_actions(tmp_path)


@pytest.fixture
def app_with_pending_actions(tmp_path):
    """The Action-endpoint app under a name TestOpsReadEndpoints' own
    `app_with_pending` fixture does not shadow."""
    return _make_app_with_pending_actions(tmp_path)


class TestOpsActionEndpoints:

    # ========================================
    # APPROVE TESTS
    # ========================================
    
    @pytest.mark.tier_b
    @pytest.mark.parametrize(
        "operation,index,outcome",
        [
            # Approve first pending request (internal_2 write).
            ("approve", 0, "executed"),
            # Reject second pending request (internal_2 append).
            ("reject", 1, "rejected"),
        ],
        ids=["test_ops_approve_success", "ops_reject_success"],
    )
    def test_ops_approve_success(self, app_with_pending, operation, index, outcome):
        """Approve executes / reject removes the request; 200 with
        OperationResult shape."""
        app, client, request_ids = app_with_pending

        response = client.post(
            f"/ops/pending/{request_ids[index]}/{operation}",
            headers={"X-Access-Client-Id": "internal_0"}
        )

        assert response.status_code == 200
        data = response.json()
        # Wire shape: OperationResult mirror
        assert data["outcome"] == outcome
        assert data["operation"] == operation
        assert data["request_id"] == request_ids[index]
        # resolved_by reflects actual approver/rejecter, not hardcoded "admin"
        assert data["resolved_by"] == "internal_0"
        # correlation_id moved from body to X-Request-ID response header
        assert "X-Request-ID" in response.headers
        assert "correlation_id" not in data
    
    @pytest.mark.parametrize(
        "operation", ["approve", "reject"],
        ids=["test_ops_approve_unauthorized_client", "ops_reject_unauthorized_client"],
    )
    def test_ops_approve_unauthorized_client(self, app_with_pending, operation):
        """Client without governance_authorized returns 403 (Layer 3 authz)."""
        app, client, request_ids = app_with_pending

        # internal_1 is occupied but not governance_authorized (externals
        # cannot authenticate over HTTP, so the non-gov caller is an internal).
        response = client.post(
            f"/ops/pending/{request_ids[0]}/{operation}",
            headers={"X-Access-Client-Id": "internal_1"}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["reason"] == "not_governance_authorized"

    @pytest.mark.parametrize(
        "operation", ["approve", "reject"],
        ids=["test_ops_approve_same_actor_denied", "ops_reject_same_actor_denied"],
    )
    def test_ops_approve_same_actor_denied(self, app_with_pending, operation):
        """Client cannot approve/reject own request (Actor!=Actor invariant).

        Uses internal_2 (governance_authorized=True, local_remote) as both
        request source and Ops caller. internal_0 (admin) cannot serve as
        self-actor because admin zone policy 'allow' would auto-execute
        the write (200) instead of yielding pending (202).
        """
        app, client, request_ids = app_with_pending
        
        # Create request from internal_2 (governance_authorized)
        response_create = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "self.txt", "content": "Self-created"}
        )
        assert response_create.status_code == 202
        self_request_id = response_create.json()["request_id"]
        
        # Try to approve/reject own request as internal_2
        response = client.post(
            f"/ops/pending/{self_request_id}/{operation}",
            headers={"X-Access-Client-Id": "internal_2"}
        )
        
        # MUST return 403 (Actor!=Actor)
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["error"] == "Forbidden"
        assert "Actor\u2260Actor" in data["reason"]
    
    def test_ops_approve_writes_file(self, app_with_pending, tmp_path):
        app, client, request_ids = app_with_pending
        
        # Get path of first pending request
        response_detail = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_detail.status_code == 200
        pending_path = response_detail.json()["request"]["path"]
        
        # Approve
        response_approve = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_approve.status_code == 200
        
        # Verify file exists
        workspace_root = tmp_path / "workspace"
        full_path = Path(workspace_root) / pending_path.lstrip('/')
        assert full_path.exists(), f"File should exist after approve: {full_path}"
        assert full_path.read_text() == "Test write content"

    @pytest.mark.parametrize(
        "hub_result, status",
        [
            (dict(outcome="not_pending", current_status="executed"), 409),
            (dict(outcome="failed", current_status="failed", failure_class="integrity"), 422),
            (OSError("disk full"), 500),
            # A domain failure is a completed decision, not a transport error.
            (dict(outcome="failed", current_status="failed", failure_class="domain"), 200),
        ],
        ids=["race_lost_409", "integrity_422", "hub_raises_500", "domain_failure_200"],
    )
    def test_ops_approve_maps_hub_outcome_to_status(
        self, app_with_pending, monkeypatch, hub_result, status,
    ):
        """The real route must surface what the Hub decided; only the Hub's
        verdict is injected, so lookup, ops auth and Actor!=Actor stay real."""
        app, client, request_ids = app_with_pending
        request_id = request_ids[0]
        calls = []

        def approve_request(rid, *, approved_by):
            calls.append((rid, approved_by))
            if isinstance(hub_result, Exception):
                raise hub_result
            return OperationResult(
                operation="approve", request_id=rid, resolved_by=approved_by,
                **hub_result,
            )

        monkeypatch.setattr(
            app.state.access_service.confirmation_hub, "approve_request", approve_request,
        )
        response = client.post(
            f"/ops/pending/{request_id}/approve",
            headers={"X-Access-Client-Id": "internal_0"},
        )

        assert calls == [(request_id, "internal_0")]
        assert response.status_code == status
        data = response.json()
        if isinstance(hub_result, Exception):
            assert data == {
                "status": "error", "error": "ExecutionFailed", "message": "disk full",
            }
            return
        assert data["request_id"] == request_id
        assert data["operation"] == "approve"
        assert data["outcome"] == hub_result["outcome"]
        assert data.get("failure_class") == hub_result.get("failure_class")

    # ========================================
    # REJECT TESTS
    # ========================================
    
    @pytest.mark.tier_b
    def test_ops_reject_with_reason_body_propagates(self, app_with_pending):
        """Reject with structured reason body propagates reason through to result.

        The reject endpoint accepts an optional PendingRejectRequest body so
        operators (UI / Worker Bee) can attach a structured rejection reason.
        """
        app, client, request_ids = app_with_pending

        response = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"reason": "Stale draft, superseded by req X"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["outcome"] == "rejected"
        # The operator's reason propagates end-to-end through the result.
        assert data["reason"] == "Stale draft, superseded by req X"
        assert data["resolved_by"] == "internal_0"

    @pytest.mark.tier_b
    def test_ops_reject_without_body_defaults_reason(self, app_with_pending):
        """Reject without a body still works and now carries a default reason.

        PendingRejectRequest body stays optional on the endpoint (bodyless
        POST → 200, the backwards-compat the UI relies on). With no operator
        text supplied, the Hub fills in OPERATOR_REJECT_REASON so the consumer
        never sees a null reason; a body-supplied reason still wins.
        """
        app, client, request_ids = app_with_pending

        # POST with no body at all
        response = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["outcome"] == "rejected"
        # Bodyless reject → Hub-supplied default reason (a human declined via
        # the UI), never null.
        assert data["reason"] == "operator_rejected"


    def test_ops_reject_removes_request(self, app_with_pending):
        app, client, request_ids = app_with_pending
        
        # Reject
        response_reject = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_reject.status_code == 200
        
        # Verify request is gone
        response_list = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_list.status_code == 200
        data = response_list.json()
        
        # Should only have 1 request left (we rejected request_ids[1])
        assert data["count"] == 1
        remaining_ids = [r["request_id"] for r in data["pending_requests"]]
        assert request_ids[1] not in remaining_ids
        assert request_ids[0] in remaining_ids  # First one still pending


# ============================================
# TestHttpResponseDiagnostics
# HTTP responses carry the 5 diagnostic fields
# (resolved_path, client_workspace_root, requested_path_kind,
# approval_mode, approval_outcome) on success AND non-success paths.
# ============================================


# Audit diagnostic keys suppressed from the default requester body,
# sourced from the EC/contracts SSoT: now 7 = the 6 S1 wrapper fields +
# race_after_access_check. race is absent on the success/pending bodies asserted
# below, so asserting it absent is vacuously true (behaviour-neutral).
from Gepetto.EC.contracts.governance_diagnostics import (  # noqa: E402
    AUDIT_DIAGNOSTIC_KEYS as _AUDIT_DIAGNOSTIC_KEYS,
)

pytestmark = pytest.mark.gepetto_proof("s1.http_projection.oracle")


@pytest.mark.tier_b
class TestHttpDefaultOmitsDiagnostics:
    """The default HTTP requester body OMITS the audit diagnostic fields
    (HTTP has no debug surface). The functional `meta` poll/pending contract
    STAYS. Uses TestHTTPAdapter's internal_2 setup (read grant auto,
    write grant confirmation) without inheriting its tests.
    """

    def setup_method(self):
        _setup_http_adapter_case(self)

    def teardown_method(self):
        _teardown_http_adapter_case(self)

    def test_read_success_omits_diagnostics(self):
        """A successful read (200) carries its data but none of the 6 audit
        diagnostic keys."""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "test.txt", "lines": 10},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data  # functional payload retained
        for key in _AUDIT_DIAGNOSTIC_KEYS:
            assert key not in data, f"{key} must be suppressed on default body"

    def test_pending_write_omits_diagnostics_but_keeps_functional_meta(self):
        """A pending write (202) omits the 6 audit keys but RETAINS the
        functional contract: top-level request_id + meta.expires_in_minutes
        (the meta-stays invariant)."""
        response = self.client.post(
            "/access_write",
            json={
                "client_id": "internal_2",
                "path": "new_file.md",
                "content": "hello",
            },
        )
        assert response.status_code == 202, response.json()
        data = response.json()
        assert data["status"] == "pending_confirmation"
        # Functional fields stay.
        assert "request_id" in data
        assert "meta" in data
        assert "expires_in_minutes" in data["meta"]
        # Audit diagnostics gone.
        for key in _AUDIT_DIAGNOSTIC_KEYS:
            assert key not in data, f"{key} must be suppressed on default body"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# ==============================================================================
# BL-149 AP-1: an unresolvable peer is denied before the allowlist is asked.
#
# `request.client` is `Address | None` -- Starlette leaves it None when the
# transport reports no peer. `ip_allowlisted(mk_store, client_ip: str)` takes a
# `str`, so the peer has to be resolved and refused BEFORE that call, on both
# middleware paths: the module-level `app` and the one `create_app` wires.
# ==============================================================================

# The module object the app was actually built from, so the patch below lands on
# the same globals the middleware reads (this file imports create_app through a
# try/except that can resolve either spelling).
_adapter = sys.modules[create_app.__module__]


class TestNoPeerFailsClosed:

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        (self.workspace / "data").mkdir()
        apply_access_migrations(self.workspace / "data" / "access.db")
        self.governance_db = provision_test_governance_db(
            self.workspace,
            default_workspace_root=self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    grants={"file_access": {"read": "auto", "write": "auto"}},
                ),
            ],
            filename="governance_no_peer.db",
        )
        seed_ip_bindings(self.governance_db, {"internal_0": ["127.0.0.1"]})
        self.app = create_app(self.config_dir, mk_db_path=self.governance_db, data_dir=self.workspace / "data")

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _peerless_request(self):
        """A request whose transport reported no peer: the scope has no `client`."""
        return Request({
            "type": "http",
            "method": "GET",
            "path": "/files",
            "headers": [],
            "query_string": b"",
            "app": self.app,
        })

    def _wired_dispatch(self, name):
        """The real closure `create_app` registered, taken off the built app."""
        return next(
            mw.kwargs["dispatch"]
            for mw in self.app.user_middleware
            if getattr(mw.kwargs.get("dispatch"), "__name__", None) == name
        )

    @pytest.mark.parametrize("path", ["global_app", "create_app"])
    def test_a_request_with_no_peer_is_denied_before_the_allowlist(
        self, path, monkeypatch
    ):
        reached = {"allowlist": False, "downstream": False}

        def never_asked(mk_store, client_ip):
            reached["allowlist"] = True
            raise AssertionError(
                "ip_allowlisted must not be reached without a resolved peer"
            )

        async def never_called(_request):
            reached["downstream"] = True
            raise AssertionError(
                "the route behind the middleware must not be reached"
            )

        monkeypatch.setattr(_adapter, "ip_allowlisted", never_asked)

        middleware = (
            _adapter.ip_allowlist_middleware if path == "global_app"
            else self._wired_dispatch("_ip_allowlist")
        )

        request = self._peerless_request()
        assert request.client is None

        response = asyncio.run(middleware(request, never_called))

        assert response.status_code == 403
        assert json.loads(bytes(response.body)) == {
            "status": "denied",
            "reason": "client address unavailable",
        }
        assert reached == {"allowlist": False, "downstream": False}


# ============================================
# BL-194 B0-2b: Host guard (DNS rebinding)
# ============================================

_ALLOWED_HOSTS = ["127.0.0.1", "localhost", "[::1]"]


class TestHostGuard:
    """Only the local names 127.0.0.1 / localhost / [::1] reach the Access
    app: a page that rebinds its own name to 127.0.0.1 is refused before the
    identity check."""

    def setup_method(self):
        _setup_http_adapter_case(self)

    def teardown_method(self):
        _teardown_http_adapter_case(self)

    def _asgi(self, host_headers):
        """One raw request to the app with exactly ``host_headers`` (the
        TestClient always adds a Host, so missing/repeated go in raw)."""
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/ops/observer/request-scan",
            "raw_path": b"/ops/observer/request-scan", "query_string": b"",
            "root_path": "", "client": TESTCLIENT_ADDR, "server": ("127.0.0.1", 18100),
            "headers": [(b"host", h.encode("latin-1")) for h in host_headers] + [
                (b"content-type", b"application/json"),
                (b"x-access-client-id", b"internal_0")],
        }
        asyncio.run(self.app(scope, receive, send))
        start = next(m for m in sent if m["type"] == "http.response.start")
        body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
        return start["status"], json.loads(body)

    # (Host header values, HTTP status, refusal reason or None = admitted)
    @pytest.mark.parametrize("hosts, status, reason", [
        (["127.0.0.1"], 200, None),
        (["127.0.0.1:18100"], 200, None),
        (["LOCALHOST:18080"], 200, None),
        (["localhost"], 200, None),
        (["[::1]"], 200, None),
        (["[::1]:18080"], 200, None),
        (["evil.example:18080"], 421, "host_not_allowed"),
        (["192.168.50.104:18100"], 421, "host_not_allowed"),
        (["MAINHOST"], 421, "host_not_allowed"),
        (["127.0.0.1.evil.example"], 421, "host_not_allowed"),
        (["localhost.evil.example:18080"], 421, "host_not_allowed"),
        (["127.0.0.2"], 421, "host_not_allowed"),
        (["[::2]"], 421, "host_not_allowed"),
        ([], 400, "host_invalid"),
        ([""], 400, "host_invalid"),
        (["localhost:"], 400, "host_invalid"),
        (["::1"], 400, "host_invalid"),
        (["127.0.0.1", "evil.example"], 400, "host_invalid"),
    ])
    def test_only_a_local_host_name_reaches_the_app(self, hosts, status, reason):
        got, body = self._asgi(hosts)
        assert got == status, body
        if reason is None:
            # Admitted: the operator check, the gate and the executor ran (the
            # body {} is refused by the executor, nothing is executed).
            assert (body["status"], body["failure"]) == ("refused", "observer_request_invalid")
        else:
            assert body == {
                "status": "denied", "reason": reason,
                "host": hosts[0] if len(hosts) == 1 else None,
                "allowed_hosts": _ALLOWED_HOSTS,
            }

    @pytest.mark.parametrize("host", _ALLOWED_HOSTS)
    def test_an_allowed_host_reaches_a_normal_route_as_before(self, host):
        client = TestClient(self.app, client=TESTCLIENT_ADDR, base_url=f"http://{host}:18100")
        response = client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "test.txt", "lines": 10},
        )
        assert response.status_code == 200, response.text
        assert "Line 1" in response.json()["content"]

    def test_the_production_app_admits_no_test_host(self):
        from Gepetto.EC.file_service.adapters import http_adapter as _adapter

        guards = [m for m in _adapter.app.user_middleware if m.cls is _adapter.LocalHostGuard]
        assert len(guards) == 1 and guards[0].kwargs == {}
        assert _adapter.ALLOWED_HOST_NAMES == tuple(_ALLOWED_HOSTS)
        # Outermost: added last, so first in Starlette's middleware list.
        assert _adapter.app.user_middleware[0].cls is _adapter.LocalHostGuard
        # The production guard refuses the TestClient's host.
        reached = []

        async def inner(scope, receive, send):
            reached.append(scope)

        client = TestClient(_adapter.LocalHostGuard(inner))
        response = client.get("/health")
        assert (response.status_code, response.json()["host"]) == (421, "testserver")
        assert reached == []
