"""
CORDIS Service API - Phase 1
Flask endpoint for query handling
"""
from flask import Flask, request, jsonify
from flask_cors import CORS
import sys
import os
import logging

# Add paths
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'planner'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

# Setup logging
LOG_DIR = os.path.join(os.path.dirname(__file__), '..', 'data', 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, 'api.log')
logging.basicConfig(
    filename=LOG_FILE, 
    level=logging.INFO,
    format='%(asctime)s %(levelname)s %(message)s'
)

# Import orchestrator
try:
    from query_orchestrator import handle_query
except ImportError as e:
    logging.error(f"Failed to import orchestrator: {e}")
    def handle_query(q):
        return {"status": "error", "error": "Orchestrator not available"}

app = Flask(__name__)
CORS(app)
PORT = 8081

@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint"""
    return jsonify({
        "status": "ok",
        "service": "CORDIS",
        "version": "1.0"
    })

@app.route('/query', methods=['POST'])
def query():
    """
    Main query endpoint
    
    Request:
        {"question": "What is Gematrie?"}
    
    Response:
        {
            "status": "ok" | "error",
            "answer": "...",
            "node_id": "...",
            "from": "cache" | "stale" | "miss"
        }
    """
    try:
        data = request.get_json()
        
        if not data or 'question' not in data:
            return jsonify({
                "status": "error",
                "error": "Missing 'question' field"
            }), 400
        
        question = data['question']
        
        # Call orchestrator
        result = handle_query(question)
        
        logging.info(f"Query: {question} -> {result['from']}")
        
        return jsonify(result)
        
    except Exception as e:
        logging.exception("Query failed")
        return jsonify({
            "status": "error",
            "error": str(e)
        }), 500

@app.route('/stats', methods=['GET'])
def stats():
    """Get database statistics"""
    try:
        from database import CordisDB
        
        with CordisDB() as db:
            sources_count = db.execute("SELECT COUNT(*) as c FROM sources").fetchone()['c']
            nodes_count = db.execute("SELECT COUNT(*) as c FROM nodes").fetchone()['c']
            
            return jsonify({
                "status": "ok",
                "sources": sources_count,
                "nodes": nodes_count
            })
    except Exception as e:
        return jsonify({
            "status": "error",
            "error": str(e)
        }), 500

if __name__ == '__main__':
    print(f"""
╔══════════════════════════════════════════╗
║      CORDIS Service API v1.0             ║
║      Phase 1: Query Handler              ║
╚══════════════════════════════════════════╝

Starting on http://127.0.0.1:{PORT}

Endpoints:
  GET  /health     - Health check
  POST /query      - Main query endpoint
  GET  /stats      - Database statistics

Press Ctrl+C to stop
""")
    
    app.run(
        host='127.0.0.1',
        port=PORT,
        debug=True
    )