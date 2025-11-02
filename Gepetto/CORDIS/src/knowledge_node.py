"""
CORDIS Knowledge Node
Manages knowledge units (validated answers)
"""
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, List

from config import VALID_DOMAINS, DEFAULT_TTL_DAYS, DEFAULT_CONFIDENCE, CURRENT_SCHEMA_VERSION, RELEVANCE_LEVELS
from database import CordisDB

class KnowledgeNode:
    """Handles knowledge node CRUD operations"""
    
    def __init__(self, db: CordisDB):
        self.db = db
    
    @staticmethod
    def generate_node_id() -> str:
        """Generate UUID v4 for node"""
        return str(uuid.uuid4())
    
    def create_node(
        self,
        title: str,
        domain: str,
        answer: str,
        source_ids: List[str],
        confidence: float = DEFAULT_CONFIDENCE,
        ttl_days: int = DEFAULT_TTL_DAYS,
        relevance: str = "primary"
    ) -> str:
        """
        Create a new knowledge node
        
        Args:
            title: Question or topic
            domain: Domain category (philosophy, science, etc.)
            answer: Condensed answer
            source_ids: List of source_id references
            confidence: Confidence score (0.0-1.0)
            ttl_days: Time-to-live in days
            relevance: Relevance level for sources
            
        Returns:
            node_id
        """
        # Validate domain
        if domain not in VALID_DOMAINS:
            raise ValueError(f"Invalid domain: {domain}. Must be one of {VALID_DOMAINS}")
        
        # Validate confidence
        if not 0.0 <= confidence <= 1.0:
            raise ValueError(f"Confidence must be between 0.0 and 1.0, got {confidence}")
        
        # Validate relevance
        if relevance not in RELEVANCE_LEVELS:
            raise ValueError(f"Invalid relevance: {relevance}")
        
        # Validate sources exist
        for source_id in source_ids:
            cursor = self.db.execute(
                "SELECT source_id FROM sources WHERE source_id = ?",
                (source_id,)
            )
            if not cursor.fetchone():
                raise ValueError(f"Source not found: {source_id}")
        
        # Generate node data
        node_id = self.generate_node_id()
        created_at = datetime.now().isoformat()
        expires_at = (datetime.now() + timedelta(days=ttl_days)).isoformat()
        
        # Insert node
        self.db.execute("""
            INSERT INTO nodes 
            (id, title, domain, answer, created_at, expires_at, confidence, schema_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (node_id, title, domain, answer, created_at, expires_at, confidence, CURRENT_SCHEMA_VERSION))
        
        # Link sources
        for source_id in source_ids:
            self.db.execute("""
                INSERT INTO node_sources (node_id, source_id, relevance)
                VALUES (?, ?, ?)
            """, (node_id, source_id, relevance))
        
        self.db.commit()
        
        print(f"✅ Node created: {node_id}")
        print(f"   Title: {title}")
        print(f"   Domain: {domain}")
        print(f"   Sources: {len(source_ids)}")
        
        return node_id
    
    def get_node(self, node_id: str) -> Optional[Dict]:
        """
        Retrieve a knowledge node with its sources
        
        Args:
            node_id: Node identifier
            
        Returns:
            Dict with node data and sources, or None
        """
        # Get node data
        cursor = self.db.execute(
            "SELECT * FROM nodes WHERE id = ?",
            (node_id,)
        )
        node_row = cursor.fetchone()
        
        if not node_row:
            return None
        
        node = dict(node_row)
        
        # Get linked sources
        cursor = self.db.execute("""
            SELECT s.*, ns.relevance
            FROM sources s
            JOIN node_sources ns ON s.source_id = ns.source_id
            WHERE ns.node_id = ?
        """, (node_id,))
        
        node['sources'] = [dict(row) for row in cursor.fetchall()]
        
        return node
    
    def search_nodes(
        self,
        query: Optional[str] = None,
        domain: Optional[str] = None,
        limit: int = 10
    ) -> List[Dict]:
        """
        Search knowledge nodes
        
        Args:
            query: Search term (searches title and answer, case-insensitive)
            domain: Optional domain filter
            limit: Maximum results
            
        Returns:
            List of node dicts with sources
        """
        sql = "SELECT * FROM nodes WHERE 1=1"
        params = []
        
        if query:
            # Case-insensitive search
            sql += " AND (title LIKE ? OR answer LIKE ?)"
            search_term = f"%{query}%"
            params.extend([search_term, search_term])
        
        if domain:
            sql += " AND domain = ?"
            params.append(domain)
        
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        
        cursor = self.db.execute(sql, tuple(params))
        nodes = []
        
        for row in cursor.fetchall():
            node = dict(row)
            
            # Get sources for each node
            sources_cursor = self.db.execute("""
                SELECT s.*, ns.relevance
                FROM sources s
                JOIN node_sources ns ON s.source_id = ns.source_id
                WHERE ns.node_id = ?
            """, (node['id'],))
            
            node['sources'] = [dict(s) for s in sources_cursor.fetchall()]
            nodes.append(node)
        
        return nodes
    
    def update_node(
        self,
        node_id: str,
        title: Optional[str] = None,
        answer: Optional[str] = None,
        confidence: Optional[float] = None
    ) -> bool:
        """
        Update node fields
        
        Args:
            node_id: Node identifier
            title: New title (optional)
            answer: New answer (optional)
            confidence: New confidence (optional)
            
        Returns:
            True if updated, False if not found
        """
        # Check if exists
        if not self.get_node(node_id):
            return False
        
        updates = []
        params = []
        
        if title is not None:
            updates.append("title = ?")
            params.append(title)
        
        if answer is not None:
            updates.append("answer = ?")
            params.append(answer)
        
        if confidence is not None:
            if not 0.0 <= confidence <= 1.0:
                raise ValueError(f"Confidence must be between 0.0 and 1.0")
            updates.append("confidence = ?")
            params.append(confidence)
        
        if not updates:
            return False
        
        params.append(node_id)
        sql = f"UPDATE nodes SET {', '.join(updates)} WHERE id = ?"
        
        self.db.execute(sql, tuple(params))
        self.db.commit()
        
        print(f"✅ Node updated: {node_id}")
        return True
    
    def delete_node(self, node_id: str) -> bool:
        """
        Delete a knowledge node
        
        Args:
            node_id: Node identifier
            
        Returns:
            True if deleted, False if not found
        """
        # Check if exists
        if not self.get_node(node_id):
            return False
        
        # Delete node-source links first
        self.db.execute("DELETE FROM node_sources WHERE node_id = ?", (node_id,))
        
        # Delete node
        self.db.execute("DELETE FROM nodes WHERE id = ?", (node_id,))
        self.db.commit()
        
        print(f"✅ Node deleted: {node_id}")
        return True
    
    def get_expired_nodes(self) -> List[Dict]:
        """
        Find all nodes past their TTL
        
        Returns:
            List of expired node dicts
        """
        now = datetime.now().isoformat()
        cursor = self.db.execute(
            "SELECT * FROM nodes WHERE expires_at < ?",
            (now,)
        )
        
        return [dict(row) for row in cursor.fetchall()]



# ---
# Header_Standard: "V1.3"
# Title: "knowledge_node"
# DocType: "Code"
# CodeType: "Module"
# System: "CORDIS"
# Component: "CORDIS.Data.KnowledgeNode"
# FilePath: "Gepetto/CORDIS/src/knowledge_node.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "404bd528f86e420ed741789bc3e283f3"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---