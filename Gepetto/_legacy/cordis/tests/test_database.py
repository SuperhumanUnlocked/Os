"""
CORDIS Database Check
Quick test to verify database contents
"""
from src.database import CordisDB
from src.knowledge_node import KnowledgeNode

def main():
    print("="*60)
    print("CORDIS DATABASE CHECK")
    print("="*60)
    
    with CordisDB() as db:
        kn = KnowledgeNode(db)
        
        # Get ALL nodes
        print("\nAll nodes in database:")
        cursor = db.conn.cursor()
        cursor.execute("SELECT id, title, domain FROM nodes")
        all_nodes = cursor.fetchall()
        
        print(f"Total nodes: {len(all_nodes)}")
        for node in all_nodes:
            print(f"  - {node[1]} (Domain: {node[2]})")
        
        # Get ALL sources
        print("\nAll sources in database:")
        cursor.execute("SELECT source_id, url, title FROM sources")
        all_sources = cursor.fetchall()
        
        print(f"Total sources: {len(all_sources)}")
        for source in all_sources:
            print(f"  - {source[2] or 'No title'} ({source[1]})")
        
        print("\n" + "="*60)
        print("✓ Database check complete!")

if __name__ == "__main__":
    main()
