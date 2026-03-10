"""
CORDIS Phase 1 - Practical Test
Test with Holofeeling content
"""
from database import CordisDB
from source_handler import SourceHandler
from knowledge_node import KnowledgeNode

def test_holofeeling():
    """Test complete flow with Holofeeling example"""
    
    print("\n" + "="*60)
    print("CORDIS Phase 1 - Holofeeling Test")
    print("="*60 + "\n")
    
    # 1. Initialize database
    print("1️⃣ Initializing database...")
    with CordisDB() as db:
        db.init_schema()
        
        source_handler = SourceHandler(db)
        node_handler = KnowledgeNode(db)
        
        # 2. Save source
        print("\n2️⃣ Saving source document...")
        holofeeling_content = """
        Gematrie im Holofeeling
        
        Gematrie ist ein System der hebräischen Numerologie, bei dem jedem 
        hebräischen Buchstaben ein Zahlenwert zugeordnet ist. Im Holofeeling 
        wird Gematrie verwendet, um Verbindungen zwischen Wörtern mit demselben 
        Zahlenwert zu finden und so verborgene Bedeutungen und Beziehungen in 
        der Sprache zu enthüllen.
        
        Die hebräischen Buchstaben haben folgende Werte:
        Aleph (א) = 1, Beth (ב) = 2, Gimel (ג) = 3, usw.
        
        Wenn zwei Wörter denselben Gematrie-Wert haben, werden sie als 
        semantisch verbunden betrachtet. Dies eröffnet eine Ebene des 
        Sprachverständnisses, die über die reine Wortbedeutung hinausgeht.
        """
        
        source_id = source_handler.save_source(
            url="https://holofeeling.online/gematrie",
            content=holofeeling_content,
            title="Gematrie Grundlagen - Holofeeling"
        )
        
        # 3. Create knowledge node
        print("\n3️⃣ Creating knowledge node...")
        node_id = node_handler.create_node(
            title="What is Gematrie in Holofeeling?",
            domain="philosophy",
            answer="Gematrie is a Hebrew numerology system where each Hebrew letter has a numerical value. In Holofeeling, it's used to find connections between words with the same numerical sum, revealing hidden meanings and relationships in language.",
            source_ids=[source_id],
            confidence=1.0,
            ttl_days=365
        )
        
        # 4. Search test
        print("\n4️⃣ Testing search...")
        results = node_handler.search_nodes(query="Gematrie")
        
        print(f"\nFound {len(results)} result(s):")
        for node in results:
            print(f"\n📚 Node: {node['id'][:8]}...")
            print(f"   Title: {node['title']}")
            print(f"   Domain: {node['domain']}")
            print(f"   Answer: {node['answer'][:100]}...")
            print(f"   Confidence: {node['confidence']*100:.0f}%")
            print(f"   Created: {node['created_at'][:10]}")
            print(f"   Sources: {len(node['sources'])}")
            
            for src in node['sources']:
                print(f"      • {src['url']} ({src['relevance']})")
        
        # 5. Retrieve full node
        print("\n5️⃣ Retrieving full node with sources...")
        full_node = node_handler.get_node(node_id)
        
        if full_node:
            print(f"\n✅ Complete Node Data:")
            print(f"   ID: {full_node['id']}")
            print(f"   Title: {full_node['title']}")
            print(f"   Domain: {full_node['domain']}")
            print(f"   Schema Version: {full_node['schema_version']}")
            print(f"   Expires: {full_node['expires_at'][:10]}")
            print(f"\n   Answer:")
            print(f"   {full_node['answer']}")
            print(f"\n   Sources ({len(full_node['sources'])}):")
            for src in full_node['sources']:
                print(f"      📄 {src['title']}")
                print(f"         URL: {src['url']}")
                print(f"         Domain: {src['domain']}")
                print(f"         Fetched: {src['fetched_at'][:10]}")
                print(f"         Relevance: {src['relevance']}")
        
        # 6. Test source content retrieval
        print("\n6️⃣ Retrieving source content...")
        content = source_handler.get_source_content(source_id)
        if content:
            print(f"\n📖 Source Content (first 200 chars):")
            print(f"   {content[:200]}...")
        
        print("\n" + "="*60)
        print("✅ Test completed successfully!")
        print("="*60 + "\n")
        
        # Statistics
        print("📊 Database Statistics:")
        cursor = db.execute("SELECT COUNT(*) as count FROM sources")
        print(f"   Sources: {cursor.fetchone()['count']}")
        
        cursor = db.execute("SELECT COUNT(*) as count FROM nodes")
        print(f"   Nodes: {cursor.fetchone()['count']}")
        
        cursor = db.execute("SELECT COUNT(*) as count FROM node_sources")
        print(f"   Links: {cursor.fetchone()['count']}")
        
        print("\n💾 Database location:")
        print(f"   {db.db_path}")
        
        print("\n📁 Source files location:")
        from config import SOURCES_DIR
        print(f"   {SOURCES_DIR}")

if __name__ == "__main__":
    test_holofeeling()



# ---
# Header_Standard: "V1.3"
# Title: "test_holofeeling"
# DocType: "Test"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.src.test_holofeeling"
# FilePath: "Gepetto/CORDIS/src/test_holofeeling.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "2b66b4e4a4fccfdbeb68aa4e7113a300"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---