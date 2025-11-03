# ---
# Header_Standard: "V1.3"
# Title: "CORDIS Search API v2"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.API.Search"
# FilePath: "Gepetto/CORDIS/api/search_v2.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Phase 2B search endpoint POST /v2/search. Flask Blueprint with BM25-based full-text search, filter support, and validation. Spec §5.2 compliant."
# Version: "2.0.0"
# Created_Date: "2025-11-03"
# LastReviewed: "2025-11-03"
# DocID: "cordis-search-api-v2"
# Visibility: "Visible"
# Calls: ["CORDIS.Storage.Database"]
# DependsOn: ["db_v2.py"]
# ---

"""
CORDIS Search API v2 - Flask Blueprint

Provides POST /v2/search endpoint for full-text search over CORDIS knowledge base.
Implements Spec §5.2 request/response format with BM25 ranking.

Features:
- JSON request validation
- Query length validation (min 2 chars)
- Filter support (system, kind, status)
- Error handling (400, 500)
- Performance measurement

Request Format:
    POST /v2/search
    {
        "q": "gateway trust policy",
        "top_k": 3,
        "filters": {
            "system": "Gepetto",
            "kind": ["Component", "Doc"],
            "status": "active"
        }
    }

Response Format (200 OK):
    {
        "took_ms": 42,
        "endpoint_ms": 48,
        "hits": [
            {
                "node_id": "e3a97bfa-...",
                "title": "Security Gateway",
                "kind": "Component",
                "score": -2.34,
                "snippet": "The Security Gateway controls...",
                "file_path": "Gepetto/System/gateway/security_gateway.py",
                "sha1": "b6adf12c...",
                "mtime_utc": "2025-11-02T10:44:44Z"
            }
        ]
    }

Error Codes:
- 400 BAD_INPUT: Invalid JSON, missing query, query too short, invalid filters
- 500 INTERNAL: Database error

Usage (Flask app registration):
    from CORDIS.api.search_v2 import bp as search_v2_bp
    app.register_blueprint(search_v2_bp)
"""

from flask import Blueprint, request, jsonify
import time
import sys
from pathlib import Path

# TODO(WP-9): Fix import path strategy
#   Current: sys.path.insert workaround (fragile, depends on execution context)
#   WP-9 Options:
#     A) Add Gepetto/ to PYTHONPATH in environment
#     B) Install CORDIS as package (pip install -e .)
#     C) Use relative imports (from ..src.db_v2 import CordisDB)
#   Decision: Option B preferred (proper Python package structure)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from CORDIS.src.db_v2 import CordisDB

# Blueprint configuration
bp = Blueprint("cordis_search_v2", __name__)

# Initialize database (singleton for process)
DB = CordisDB()
try:
    DB.init_schema()
except Exception as e:
    print(f"⚠️ Schema init failed: {e}")
    # Continue anyway - may already be initialized


@bp.route("/v2/search", methods=["POST"])
def search_v2():
    """
    POST /v2/search - Full-text search endpoint
    
    Returns:
        JSON response with search results or error
        Status codes: 200 (OK), 400 (Bad Input), 500 (Internal Error)
    """
    t0 = time.perf_counter()
    
    # Parse JSON request
    try:
        payload = request.get_json(force=True, silent=False)
    except Exception as e:
        return jsonify({
            "error": "BAD_INPUT",
            "message": "Invalid JSON in request body"
        }), 400
    
    # Extract parameters
    q = (payload or {}).get("q", "")
    top_k = int((payload or {}).get("top_k", 3))
    filters = (payload or {}).get("filters", {})
    
    # Validate filters
    if not isinstance(filters, dict):
        return jsonify({
            "error": "BAD_INPUT",
            "message": "filters must be object"
        }), 400
    
    # Validate query
    if not q or not isinstance(q, str) or len(q.strip()) < 2:
        return jsonify({
            "error": "BAD_INPUT",
            "message": "query too short (minimum 2 characters)"
        }), 400
    
    # Execute search
    try:
        result = DB.search(q=q.strip(), top_k=top_k, filters=filters)
    except Exception as e:
        return jsonify({
            "error": "INTERNAL",
            "message": f"Search failed: {str(e)}"
        }), 500
    
    # Build response
    endpoint_ms = int((time.perf_counter() - t0) * 1000)
    resp = {
        "took_ms": result["took_ms"],      # DB query time
        "endpoint_ms": endpoint_ms,         # Total endpoint time
        "hits": result["hits"]
    }
    
    return jsonify(resp), 200
