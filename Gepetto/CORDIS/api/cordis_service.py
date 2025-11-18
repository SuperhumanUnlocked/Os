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
    """Write audit entry to trust_log table.
    
    Accepts JSON matching trust_log schema:
    {request_id, client_id, route, provider, model, trust_level, 
     result_code, error_class, retry_count, *_tokens, metadata_json}
    
    Returns: 200 {status: ok} on success, 500 on DB error
    """
    try:
        data = request.get_json(silent=True) or {}
        
        # Minimal validation
        if not data.get("request_id"):
            return jsonify({"status": "error", "detail": "request_id required"}), 400
        
        # Direct SQL INSERT to trust_log table
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
        import sqlite3
        
        db_path = os.path.join(os.path.dirname(__file__), '..', 'data', 'cordis_v2.db')
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        
        cursor.execute(
            """
            INSERT INTO trust_log (
                request_id, client_id, route, provider, model, trust_level,
                result_code, error_class, retry_count,
                prompt_tokens, completion_tokens, total_tokens, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                data.get("request_id"),
                data.get("client_id"),
                data.get("route"),
                data.get("provider"),
                data.get("model"),
                data.get("trust_level"),
                data.get("result_code"),
                data.get("error_class"),
                data.get("retry_count", 0),
                data.get("prompt_tokens"),
                data.get("completion_tokens"),
                data.get("total_tokens"),
                data.get("metadata_json")
            )
        )
        
        conn.commit()
        conn.close()
        
        logger.info(f"trust_log written: {data.get('request_id')}")
        return jsonify({"status": "ok"}), 200
        
    except sqlite3.IntegrityError as e:
        logger.warning(f"Duplicate request_id: {data.get('request_id')}")
        return jsonify({"status": "ok"}), 200  # Idempotent
    except Exception as e:
        logger.error(f"trust_log error: {e}", exc_info=True)
        return jsonify({"status": "error", "detail": str(e)}), 500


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