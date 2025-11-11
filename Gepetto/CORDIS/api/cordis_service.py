"""
CORDIS Flask API Service - Phase 2
Handles query requests with optional URL for auto-ingest
"""
from flask import Flask, request, jsonify
from flask_cors import CORS
import sys
import os
import logging
from datetime import datetime

# Add planner to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'planner'))
from query_orchestrator import handle_query

# Add src to path for trust_log_writer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from trust_log_writer import TrustLogWriter

# Setup logging
log_dir = os.path.join(os.path.dirname(__file__), '..', 'data', 'logs')
os.makedirs(log_dir, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(os.path.join(log_dir, 'api.log')),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Initialize trust log writer
writer = TrustLogWriter()

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({
        "status": "ok",
        "service": "CORDIS Phase 2",
        "timestamp": datetime.now().isoformat(),
        "version": "2.0"
    })

@app.route('/query', methods=['POST'])
def query():
    """
    Query endpoint - Phase 2 with auto-ingest
    
    Request body:
    {
        "question": "What is Kabbalah?",
        "url": "https://holofeeling.online/kabbalah"  // Optional
    }
    
    Response:
    {
        "status": "ok" | "error",
        "answer": "...",
        "from": "cache" | "stale" | "fresh" | "miss",
        "node_id": "...",
        "source_id": "...",  // For fresh
        "metadata": {...}     // For fresh
    }
    """
    try:
        data = request.json
        
        if not data:
            return jsonify({
                "status": "error",
                "error": "No JSON body provided"
            }), 400
        
        question = data.get('question')
        url = data.get('url', None)  # Phase 2: Optional URL
        
        if not question:
            return jsonify({
                "status": "error",
                "error": "Missing 'question' field"
            }), 400
        
        logger.info(f"Query received: '{question}'" + (f" with URL: {url}" if url else ""))
        
        # Call orchestrator
        result = handle_query(question, url)
        
        logger.info(f"Query result: {result['status']}, from: {result.get('from', 'unknown')}")
        
        return jsonify(result)
        
    except Exception as e:
        logger.error(f"Query error: {str(e)}", exc_info=True)
        return jsonify({
            "status": "error",
            "error": str(e)
        }), 500

@app.route('/stats', methods=['GET'])
def stats():
    """
    Statistics endpoint
    Returns DB stats: node count, source count, etc.
    """
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
        from database import CordisDB
        
        with CordisDB() as db:
            cursor = db.conn.cursor()
            
            # Count nodes
            cursor.execute("SELECT COUNT(*) FROM nodes")
            node_count = cursor.fetchone()[0]
            
            # Count sources
            cursor.execute("SELECT COUNT(*) FROM sources")
            source_count = cursor.fetchone()[0]
            
            # Count by domain
            cursor.execute("SELECT domain, COUNT(*) FROM nodes GROUP BY domain")
            domains = {row[0]: row[1] for row in cursor.fetchall()}
            
            return jsonify({
                "status": "ok",
                "nodes": node_count,
                "sources": source_count,
                "domains": domains,
                "timestamp": datetime.now().isoformat()
            })
            
    except Exception as e:
        logger.error(f"Stats error: {str(e)}", exc_info=True)
        return jsonify({
            "status": "error",
            "error": str(e)
        }), 500

@app.route('/trust_log', methods=['POST'])
def write_trust_log():
    """Write audit entry to trust_log (idempotent).
    
    Accepts JSON: {request_id, client_id, trust_level, worker, status, duration_ms, task_id?, error_code?}
    Returns: 200 on success/duplicate, 500 on DB error
    """
    data = request.get_json(silent=True) or {}
    
    # Minimal validation (Gateway pre-validated)
    required = ["request_id", "client_id", "trust_level", "worker", "status", "duration_ms"]
    missing = [k for k in required if k not in data]
    if missing:
        logger.warning(f"trust_log missing fields: {missing}")
        # For MVP: Accept anyway, log warning
    
    ok = writer.write(
        request_id=str(data.get("request_id", "")),
        task_id=data.get("task_id"),
        client_id=str(data.get("client_id", "unknown")),
        trust_level=int(data.get("trust_level", 0)),
        worker=str(data.get("worker", "unknown")),
        status=str(data.get("status", "unknown")),
        duration_ms=int(data.get("duration_ms", 0)),
        error_code=data.get("error_code")
    )
    
    if not ok:
        logger.error(f"Database error writing trust_log for {data.get('request_id')}")
        return jsonify({"status": "DATABASE_ERROR"}), 500
    
    return jsonify({"status": "ok", "request_id": data.get("request_id")}), 200


if __name__ == '__main__':
    logger.info("Starting CORDIS API Service (Phase 2)...")
    logger.info("Listening on http://127.0.0.1:8081")
    app.run(host='127.0.0.1', port=8081, debug=True)



# ---
# Header_Standard: "V1.3"
# Title: "cordis_service"
# DocType: "Code"
# CodeType: "API"
# System: "CORDIS"
# Component: "CORDIS.API.Service"
# FilePath: "Gepetto/CORDIS/api/cordis_service.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "22d1fd2d3e86a66d57f34577a5a13aac"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---