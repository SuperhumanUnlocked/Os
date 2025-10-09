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

if __name__ == '__main__':
    logger.info("Starting CORDIS API Service (Phase 2)...")
    logger.info("Listening on http://127.0.0.1:8081")
    app.run(host='127.0.0.1', port=8081, debug=True)