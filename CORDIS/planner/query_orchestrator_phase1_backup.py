"""
CORDIS Query Orchestrator - Phase 1
Simple DB lookup only (no crawling yet)
Matches Claude's database.py schema: title, answer, expires_at
"""
from datetime import datetime
from typing import Dict
import sys
import os

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from database import CordisDB
from knowledge_node import KnowledgeNode

def handle_query(question: str) -> Dict:
    """
    Phase 1: Simple DB lookup only
    
    Args:
        question: User question
        
    Returns:
        {
            "status": "ok" | "error",
            "answer": str | None,
            "node_id": str | None,
            "from": "cache" | "stale" | "miss"
        }
    """
    try:
        with CordisDB() as db:
            node_handler = KnowledgeNode(db)
            
            # Search for matching node (searches title + answer fields)
            results = node_handler.search_nodes(query=question, limit=1)
            
            if not results:
                return {
                    "status": "ok",
                    "answer": None,
                    "node_id": None,
                    "from": "miss"
                }
            
            node = results[0]
            
            # Check if expired
            if node.get('expires_at'):
                expires_at = datetime.fromisoformat(node['expires_at'])
                now = datetime.now()
                
                if expires_at < now:
                    return {
                        "status": "ok",
                        "answer": node['answer'],
                        "node_id": node['id'],
                        "from": "stale",
                        "warning": "Knowledge expired"
                    }
            
            # Fresh node
            return {
                "status": "ok",
                "answer": node['answer'],
                "node_id": node['id'],
                "from": "cache"
            }
            
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "answer": None,
            "node_id": None,
            "from": "error"
        }

if __name__ == "__main__":
    # Quick test
    result = handle_query("What is Gematrie?")
    print(f"Status: {result['from']}")
    if result['answer']:
        print(f"Answer: {result['answer'][:100]}...")