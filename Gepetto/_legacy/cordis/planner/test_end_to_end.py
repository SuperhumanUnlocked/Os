"""
End-to-End Test for Phase 2 Orchestrator
Uses mock data to test the complete flow without real crawling
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from datetime import datetime

# Mock the crawler to avoid 403
class MockCrawler:
    def fetch(self, url):
        from adapters.contracts import CrawlerResult
        
        # Return mock data
        mock_text = """
        Kabbalah (Hebrew: קַבָּלָה) is an esoteric method, discipline and school of thought
        in Jewish mysticism. It is a set of esoteric teachings meant to explain the relationship
        between the unchanging, eternal God and the mortal, finite universe. Kabbalah seeks to
        define the nature of the universe and the human being, the nature and purpose of existence,
        and various other ontological questions. It also presents methods to aid understanding of
        these concepts and to thereby attain spiritual realisation.
        
        Kabbalah originally developed within the realm of Jewish thought, and kabbalists often use
        classical Jewish sources to explain and demonstrate its esoteric teachings. These teachings
        are held by followers in Judaism to define the inner meaning of both the Hebrew Bible and
        traditional rabbinic literature and their formerly concealed transmitted dimension, as well
        as to explain the significance of Jewish religious observances.
        """
        
        return CrawlerResult(
            text=mock_text,
            title="Kabbalah - Jewish Mystical Tradition",
            url=url,
            fetched_at=datetime.now()
        )

# Patch the adapter
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'adapters'))
import crawler
original_get_crawler = crawler.get_crawler
crawler.get_crawler = lambda: MockCrawler()

# Also need to mock the source lookup
from database import CordisDB
from source_handler import SourceHandler

def mock_ingest_and_get_source_id(url, text, title):
    """Save mock source and return ID"""
    with CordisDB() as db:
        handler = SourceHandler(db)
        source_id = handler.save_source(
            url=url,
            content=text,
            title=title,
            status="valid",
            content_type="text/html"
        )
    return source_id

# Now test the orchestrator
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'planner'))

def test_full_flow():
    """Test complete Phase 2 flow with mock data"""
    
    # First, we need to manually create the source since our mock crawler 
    # doesn't actually call ingest_url()
    mock_url = "https://holofeeling.online/kabbalah"
    mock_text = """
    Kabbalah (Hebrew: קַבָּלָה) is an esoteric method, discipline and school of thought
    in Jewish mysticism. It is a set of esoteric teachings meant to explain the relationship
    between the unchanging, eternal God and the mortal, finite universe.
    """
    
    # Save mock source first
    source_id = mock_ingest_and_get_source_id(mock_url, mock_text, "Kabbalah Guide")
    print(f"✅ Mock source created: {source_id}")
    
    # Now test orchestrator
    from query_orchestrator import handle_query
    
    print("\n" + "="*60)
    print("END-TO-END TEST: Fresh Ingest Flow")
    print("="*60)
    
    result = handle_query(
        question="What is Kabbalah in Jewish mysticism?",
        url=mock_url
    )
    
    print("\n📊 RESULT:")
    print(f"  Status: {result['status']}")
    print(f"  From: {result['from']}")
    
    if result['status'] == 'ok' and result['from'] == 'fresh':
        print(f"  Node ID: {result['node_id']}")
        print(f"  Source ID: {result['source_id']}")
        print(f"\n  Answer:")
        print(f"  {result['answer']}")
        print(f"\n  Metadata:")
        print(f"    Source count: {result['metadata']['source_count']}")
        print(f"    Cross-validated: {result['metadata']['cross_validated']}")
        print(f"    Relevance gate passed: {result['metadata']['relevance_gate']['passed']}")
        print(f"    Jaccard: {result['metadata']['relevance_gate']['jaccard']}")
        print(f"    Summarizer model: {result['metadata']['summarizer']['model']}")
        print(f"    Tokens used: {result['metadata']['summarizer']['tokens_used']}")
        print(f"    Latency: {result['metadata']['summarizer']['latency_ms']}ms")
        
        print("\n✅ END-TO-END TEST PASSED!")
        return True
    else:
        print(f"\n❌ TEST FAILED:")
        print(f"  Error: {result.get('error')}")
        print(f"  Reason: {result.get('reason')}")
        return False

if __name__ == "__main__":
    success = test_full_flow()
    sys.exit(0 if success else 1)



# ---
# Header_Standard: "V1.3"
# Title: "test_end_to_end"
# DocType: "Test"
# CodeType: "Service"
# System: "CORDIS"
# Component: "CORDIS.planner.test_end_to_end"
# FilePath: "Gepetto/CORDIS/planner/test_end_to_end.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "768bd0150ab95fd3fd4b1800539cc3c3"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---