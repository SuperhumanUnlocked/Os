"""
CORDIS Query Orchestrator - Phase 2
DB lookup + auto-crawl/summarize on miss
"""
from datetime import datetime
from typing import Dict, Optional
import sys
import os

# Add src to path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
from database import CordisDB
from knowledge_node import KnowledgeNode

# Add adapters to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'adapters'))
from crawler import get_crawler
from summarizer import get_summarizer
from persister import get_persister
from relevance import is_relevant

def handle_query(question: str, url: Optional[str] = None) -> Dict:
    """
    Phase 2: DB lookup + auto-ingest on miss
    
    Args:
        question: User question
        url: Optional source URL (for miss handling)
        
    Returns:
        {
            "status": "ok" | "error",
            "answer": str | None,
            "node_id": str | None,
            "from": "cache" | "stale" | "fresh" | "miss",
            "source_id": str | None (for fresh),
            "metadata": dict | None (for fresh)
        }
    """
    try:
        with CordisDB() as db:
            node_handler = KnowledgeNode(db)
            
            # ========================================
            # STEP 1: Search existing nodes
            # ========================================
            results = node_handler.search_nodes(query=question, limit=1)
            
            if results:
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
            
            # ========================================
            # STEP 2: Miss - Auto-ingest if URL provided
            # ========================================
            if not url:
                # No URL provided, can't fetch
                return {
                    "status": "ok",
                    "answer": None,
                    "node_id": None,
                    "from": "miss",
                    "message": "No knowledge found. Provide a URL to ingest."
                }
            
            # ========================================
            # STEP 3: Crawl the URL
            # ========================================
            try:
                crawler = get_crawler()
                crawl_result = crawler.fetch(url)
                
                print(f"✅ Crawled: {url}")
                print(f"   Title: {crawl_result.title}")
                print(f"   Text length: {len(crawl_result.text)} chars")
                
            except ValueError as e:
                # Domain not allowed or invalid URL
                return {
                    "status": "ok",
                    "from": "miss",
                    "reason": "domain_not_allowed",
                    "error": str(e)
                }
            except RuntimeError as e:
                # Fetch failed
                return {
                    "status": "error",
                    "from": "error",
                    "reason": "fetch_failed",
                    "error": str(e)
                }
            
            # ========================================
            # STEP 4: Check for empty extraction
            # ========================================
            if not crawl_result.text or len(crawl_result.text) < 50:
                return {
                    "status": "error",
                    "from": "error",
                    "reason": "extraction_empty",
                    "error": "Extracted text too short or empty"
                }
            
            # ========================================
            # STEP 5: Generate summary with Ollama
            # ========================================
            try:
                summarizer = get_summarizer()
                summary_result = summarizer.summarize(
                    text=crawl_result.text,
                    query=question
                )
                
                print(f"✅ Summary generated:")
                print(f"   Length: {len(summary_result.summary)} chars")
                print(f"   Tokens: {summary_result.tokens_used}")
                print(f"   Latency: {summary_result.latency_ms}ms")
                
            except RuntimeError as e:
                return {
                    "status": "error",
                    "from": "error",
                    "reason": "summarizer_failed",
                    "error": str(e)
                }
            
            # ========================================
            # STEP 6: Check if summary is empty
            # ========================================
            if not summary_result.summary or len(summary_result.summary) < 10:
                return {
                    "status": "error",
                    "from": "error",
                    "reason": "summarizer_empty",
                    "error": "Summary generation produced empty result"
                }
            
            # ========================================
            # STEP 7: Relevance Gate
            # ========================================
            gate_result = is_relevant(
                query=question,
                summary=summary_result.summary,
                title=crawl_result.title
            )
            
            print(f"🔍 Relevance Gate:")
            print(f"   Passed: {gate_result['passed']}")
            print(f"   Jaccard: {gate_result['jaccard']}")
            print(f"   Title hit: {gate_result['title_hit']}")
            
            if not gate_result["passed"]:
                return {
                    "status": "ok",
                    "from": "miss",
                    "reason": "no_relevant_content",
                    "message": "Content not relevant to query",
                    "gate_result": gate_result
                }
            
            # ========================================
            # STEP 8: Persist node
            # ========================================
            # Get source_id - the crawler already saved it
            # We need to find it by URL
            from source_handler import SourceHandler
            with CordisDB() as db2:
                handler = SourceHandler(db2)
                # Get source by searching all sources and matching URL
                cursor = db2.conn.cursor()
                cursor.execute("SELECT source_id FROM sources WHERE url = ?", (url,))
                result = cursor.fetchone()
                if result:
                    source_id = result[0]
                else:
                    raise RuntimeError("Source not found after crawl")
            
            persister = get_persister()
            persist_result = persister.create_node(
                question=question,
                answer=summary_result.summary,
                source_id=source_id,
                source_url=url,
                source_content=crawl_result.text,
                domain="philosophy",
                confidence=0.6,  # Single source
                relevance_gate=gate_result,
                summarizer_info={
                    "model": summary_result.model,
                    "tokens_used": summary_result.tokens_used,
                    "latency_ms": summary_result.latency_ms
                }
            )
            
            print(f"✅ Node created:")
            print(f"   Node ID: {persist_result.node_id}")
            print(f"   Source ID: {persist_result.source_id}")
            
            # ========================================
            # STEP 9: Return fresh result
            # ========================================
            return {
                "status": "ok",
                "answer": summary_result.summary,
                "node_id": persist_result.node_id,
                "source_id": persist_result.source_id,
                "from": "fresh",
                "metadata": {
                    "source_count": 1,
                    "cross_validated": False,
                    "relevance_gate": gate_result,
                    "summarizer": {
                        "model": summary_result.model,
                        "tokens_used": summary_result.tokens_used,
                        "latency_ms": summary_result.latency_ms
                    }
                }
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
    # Quick test - cache hit
    print("Test 1: Cache hit (Gematrie)")
    result = handle_query("Gematrie")  # Simple query should match
    print(f"Status: {result['from']}")
    if result.get('answer'):
        print(f"Answer: {result['answer'][:100]}...")
    
    print("\n" + "="*60 + "\n")
    
    # Test 2: Miss without URL
    print("Test 2: Miss without URL")
    result = handle_query("What is Kabbalah?")
    print(f"Status: {result['from']}")
    print(f"Message: {result.get('message')}")



# ---
# Header_Standard: "V1.3"
# Title: "query_orchestrator"
# DocType: "Code"
# CodeType: "Service"
# System: "CORDIS"
# Component: "CORDIS.Orchestration.ILE"
# FilePath: "Gepetto/CORDIS/planner/query_orchestrator.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "23b7f845b7aaf490dc3f01d249f44a7f"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---