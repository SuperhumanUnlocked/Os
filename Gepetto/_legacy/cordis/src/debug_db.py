"""
Debug helper to check database contents
Run from project root: python -m src.debug_db
"""
if __name__ == "__main__":
    # For standalone execution, add parent to path
    import sys
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.database import CordisDB
from src.knowledge_node import KnowledgeNode

def check_database():
    """Check what's in the database"""
    with CordisDB() as db:
        kn = KnowledgeNode(db)
        
        print("="*60)
        print("DATABASE CONTENTS CHECK")
        print("="*60)
        
        # Check for Gematrie
        print("\n1. Searching for 'Gematrie':")
        results = kn.search_nodes('Gematrie', limit=5)
        print(f"   Found: {len(results)} results")
        for r in results:
            print(f"   - ID: {r['id']}")
            print(f"     Title: {r['title']}")
            print(f"     Answer: {r['answer'][:100]}...")
            print()
        
        # Check for 'gematrie' (lowercase)
        print("\n2. Searching for 'gematrie' (lowercase):")
        results2 = kn.search_nodes('gematrie', limit=5)
        print(f"   Found: {len(results2)} results")
        for r in results2:
            print(f"   - Title: {r['title']}")
        
        # Get ALL nodes
        print("\n3. All nodes in database:")
        cursor = db.conn.cursor()
        cursor.execute("SELECT id, title FROM nodes LIMIT 10")
        all_nodes = cursor.fetchall()
        print(f"   Total nodes: {len(all_nodes)}")
        for node in all_nodes:
            print(f"   - {node[1]} (ID: {node[0]})")

if __name__ == "__main__":
    check_database()


# ---
# Header_Standard: "V1.3"
# Title: "debug_db"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.src.debug_db"
# FilePath: "Gepetto/CORDIS/src/debug_db.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "64d34874fb901294cecf2bccc3579997"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
